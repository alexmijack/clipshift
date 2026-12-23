"""Match files (lolive.py) -> the events of one imported video (1.2.89).

The game clock becomes video time through real time:

    video_t = (game_start_wall + EventTime) - video_start_wall

video_start_wall comes from the recording itself, from up to four independent clues:
  * the OBS file name ("2026-12-05 21-03-11.mkv", local time, 1 s steps)
  * the file's modification time minus its length (OBS writes until the recording ends)
  * the file's creation time (Windows: when OBS started writing it)
  * the recording start OBS reported while the match ran (match file "obs_record_start")

confidence "high": two clues agree within AGREE_S. "medium": the OBS-style name alone and every match
event lies inside the video. Anything else is "low": the events are NOT used and the analysis works as
before (a wrong main clip is worse than none). The result is kept in <project>/game_events.json.

Only the player's own events (or ones the player took part in) become clip events.
"""

from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from ..project import Project, read_json, write_json_atomic
from .events import MULTI_NAMES, STRENGTH

ATTACH_VERSION = 1
AGREE_S = 3.0
EDGE_S = 30.0  # a match may start this long before the video / end after it (still "inside")
NAME_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})[ _T](\d{2})[-.](\d{2})[-.](\d{2})(?!\d)")
ASSIST_WINDOW = 15.0  # an ace / objective counts as yours when you killed / assisted this recently
PRE = {"kill": 8.0, "multi": 8.0, "objective": 10.0, "death": 7.0, "ace": 8.0, "end": 4.0}


def events_path(project: Project) -> Path:
    return project.dir / "game_events.json"


# ===================================================================== when did the video start


def name_time(name: str) -> float | None:
    m = NAME_RE.search(name or "")
    if not m:
        return None
    try:
        return datetime(*map(int, m.groups())).timestamp()  # local time, like OBS writes it
    except ValueError:
        return None


def file_times(path: Path) -> dict:
    """mtime / creation time of the original recording (kept in the project at import)."""
    try:
        st = path.stat()
    except OSError:
        return {}
    born = getattr(st, "st_birthtime", None)
    if born is None and os.name == "nt":
        born = st.st_ctime
    return {"mtime": st.st_mtime, **({"created": float(born)} if born else {})}


def start_clues(meta: dict, duration: float) -> list[tuple[str, float]]:
    src = meta.get("source") or {}
    clues: list[tuple[str, float]] = []
    if src.get("type") not in (None, "file"):
        return clues
    name = Path(str(src.get("value") or "")).name or str(src.get("title") or "")
    t = name_time(name)
    if t is not None:
        clues.append(("file_name", t))
    ft = src.get("file_times") or {}
    if ft.get("mtime") and duration > 0:
        clues.append(("modified_minus_length", float(ft["mtime"]) - duration))
    if ft.get("created"):
        clues.append(("created", float(ft["created"])))
        if duration > 0:  # an MP4 that OBS remuxed right after the recording: created = recording end
            clues.append(("created_minus_length", float(ft["created"]) - duration))
    return clues


PRECISE = ("obs_record_start", "modified_minus_length", "created", "file_name", "created_minus_length")
# both come from the same later copy / remux of the file: together they prove nothing
SAME_ORIGIN = {"modified_minus_length", "created_minus_length"}


def video_start(clues: list[tuple[str, float]]) -> tuple[float | None, str, list[str]]:
    """(start wall time, confidence, the clues that agreed). high = two independent clues agree within
    AGREE_S; medium = the OBS-style file name is the only clue; low = anything else (also clues that
    disagree)."""
    if not clues:
        return None, "low", []
    best: set[str] = set()
    best_group: list[tuple[str, float]] = []
    for _k, v in clues:
        group = [c for c in clues if abs(c[1] - v) <= AGREE_S]
        kinds = {k for k, _ in group}
        if kinds <= SAME_ORIGIN:
            continue
        if len(kinds) > len(best):
            best, best_group = kinds, group
    if len(best) >= 2:
        for k in PRECISE:  # the most precise clue of the agreeing ones
            vals = [v for kk, v in best_group if kk == k]
            if vals:
                return vals[0], "high", sorted(best)
    kinds = {k for k, _ in clues}
    if kinds == {"file_name"}:
        return next(v for k, v in clues if k == "file_name"), "medium", ["file_name"]
    return None, "low", sorted(kinds)


# ===================================================================== the player's events


def _is_me(name, me: set[str]) -> bool:
    n = str(name or "").strip().casefold()
    return bool(n) and (n in me or n.split("#", 1)[0] in me)


def player_events(match: dict) -> list[dict]:
    """The match file's events that are the player's (game time t), in the "game" signal's format
    (code, strength, start / end span, champion)."""
    me = {str(x).casefold() for x in match.get("player_names") or [] if x}
    if match.get("player"):
        p = str(match["player"]).casefold()
        me |= {p, p.split("#", 1)[0]}
    champ = match.get("champion")
    team = str(match.get("team") or "").upper()
    raw = sorted((e for e in match.get("events") or [] if isinstance(e, dict)),
                 key=lambda e: float(e.get("EventTime") or 0))
    out: list[dict] = []
    my_kills: list[float] = []
    involved: list[float] = []  # my kills + assists (for ace / objectives)

    def ev(t: float, code: str, kind: str, start: float | None = None, value=None) -> None:
        e = {"t": round(t, 2), "code": code, "strength": STRENGTH[code],
             "start": round(start if start is not None else t, 2), "end": round(t, 2), "source": "live",
             "pre": PRE[kind], "post": 4.0 if kind != "end" else 3.0}
        if champ:
            e["champion"] = champ
        if value is not None:
            e["value"] = value
        out.append(e)

    if not me:
        return []
    for e in raw:
        name = e.get("EventName")
        t = float(e.get("EventTime") or 0)
        assisters = e.get("Assisters") or []
        if name == "ChampionKill":
            if _is_me(e.get("KillerName"), me):
                my_kills.append(t)
                involved.append(t)
                ev(t, "lol_kill", "kill")
            elif _is_me(e.get("VictimName"), me):
                ev(t, "lol_death", "death")
            elif any(_is_me(a, me) for a in assisters):
                involved.append(t)
                ev(t, "lol_assist", "kill")
        elif name == "Multikill" and _is_me(e.get("KillerName"), me):
            n = max(2, min(5, int(e.get("KillStreak") or 2)))
            mine = [k for k in my_kills if k <= t + 0.5]
            start = mine[-n] if len(mine) >= n else (mine[0] if mine else t)
            ev(t, MULTI_NAMES[n], "multi", start=start, value=str(n))
        elif name == "FirstBlood" and _is_me(e.get("Recipient"), me):
            ev(t, "lol_first_blood", "kill")
        elif name == "Ace":
            ours = (team and str(e.get("AcingTeam") or "").upper() == team)
            if ours and (_is_me(e.get("Acer"), me) or any(t - ASSIST_WINDOW <= x <= t + 0.5 for x in involved)):
                ev(t, "lol_ace", "ace")
        elif name in ("BaronKill", "DragonKill"):
            if _is_me(e.get("KillerName"), me) or any(_is_me(a, me) for a in assisters):
                code = "lol_baron" if name == "BaronKill" else "lol_dragon"
                if str(e.get("Stolen") or "").lower() == "true":
                    code += "_steal"
                ev(t, code, "objective")
        elif name == "GameEnd":
            res = str(e.get("Result") or "").lower()
            if res in ("win", "lose"):
                ev(t, "lol_victory" if res == "win" else "lol_defeat", "end")
    # a multikill holds its single kills (one event per moment, the strongest one)
    multis = [x for x in out if x["code"] in MULTI_NAMES.values()]
    keep_multi: list[dict] = []
    for x in sorted(multis, key=lambda x: (-x["strength"], x["t"])):
        if not any(x["start"] - 0.5 <= k["t"] <= x["end"] + 0.5 or k["start"] - 0.5 <= x["t"] <= k["end"] + 0.5
                   for k in keep_multi):
            keep_multi.append(x)
    rest = [x for x in out if x["code"] not in MULTI_NAMES.values()]
    for k in keep_multi:
        rest = [x for x in rest if not (x["code"] == "lol_kill" and k["start"] - 0.5 <= x["t"] <= k["end"] + 0.5)]
    return sorted(keep_multi + rest, key=lambda x: x["t"])


# ===================================================================== attach to a project


def _video_dirs(meta: dict) -> list[Path]:
    """The recording's folder: only to move old match files out of it (1.2.101), never read from."""
    src = meta.get("source") or {}
    if src.get("type") == "file" and src.get("value"):
        return [Path(str(src["value"])).parent]
    return []


MATCH_DATA = "match_data"  # <project>/match_data: the match files a deleted project took with it


def _match_dirs(meta: dict, project: Project | None = None) -> list[Path]:
    """Extra ClipShift folders with match files (beside <settings>/lol_matches)."""
    return [project.dir / MATCH_DATA] if project is not None else []


def used_files(project: Project) -> set[str]:
    p = events_path(project)
    try:
        d = read_json(p) if p.is_file() else {}
    except (OSError, ValueError):
        return set()
    return {str(m.get("file")) for m in (d.get("matches") or []) if m.get("file")}


def take_match_files(project: Project) -> list[str]:
    """1.2.101: a project going to the trash takes the match files only it used along
    (<project>/match_data), so emptying the trash removes them and Restore brings them back."""
    from . import lolive

    mine = used_files(project)
    if not mine:
        return []
    others: set[str] = set()
    try:
        from ..project import list_projects

        for pr in list_projects():
            if pr.id != project.id:
                others |= used_files(pr)
    except Exception:  # noqa: BLE001
        return []
    moved = []
    for name in sorted(mine - others):
        src = lolive.matches_dir() / name
        if not src.is_file():
            continue
        try:
            dest = project.dir / MATCH_DATA
            dest.mkdir(exist_ok=True)
            shutil.move(str(src), str(dest / name))
            moved.append(name)
        except OSError:
            continue
    return moved


def find(project: Project, matches: list[tuple[Path, dict]] | None = None) -> dict | None:
    """The match events of this project's video (video time), or a reason why not."""
    from . import lolive

    meta = project.load_meta()
    duration = float(meta.get("duration") or 0)
    if duration <= 0:
        return {"used": False, "why": "no_duration"}
    if (meta.get("source") or {}).get("type") != "file":
        return {"used": False, "why": "not_a_recording"}
    if matches is None:
        lolive.adopt_from(_video_dirs(meta))  # 1.2.101: old files next to the video -> data folder
        matches = lolive.list_matches(_match_dirs(meta, project))
    obs = [float(d["obs_record_start"]) for _p, d in matches if d.get("obs_record_start")]
    clues = start_clues(meta, duration)
    start, conf, agreed = video_start(clues)
    if conf != "high":  # OBS's own recording start (reported during a match) agreeing with a clue
        for o in obs:
            near = {k for k, v in clues if abs(v - o) <= AGREE_S} - SAME_ORIGIN
            if near:
                start, conf, agreed = o, "high", sorted(near | {"obs_record_start"})
                break
    if start is None or conf == "low":
        return {"used": False, "why": "low_confidence", "clues": [k for k, _ in clues]}
    end = start + duration
    used, files, every = [], [], []
    for p, d in matches:
        g0 = d.get("game_start_wall")
        if not g0:
            continue
        evs = d.get("events") or []
        if not evs:
            continue
        last = max(float(e.get("EventTime") or 0) for e in evs)
        m0, m1 = float(g0), float(g0) + last
        if m1 < start or m0 > end:
            continue  # another time
        inside = m0 >= start - EDGE_S and m1 <= end + EDGE_S
        if conf == "medium" and not inside:
            continue  # a name-only match must sit fully inside the video
        for e in player_events(d):
            vt = float(g0) + e["t"] - start
            if 0 <= vt <= duration:
                shift = vt - e["t"]
                used.append({**e, "t": round(vt, 2), "start": round(e["start"] + shift, 2),
                             "end": round(e["end"] + shift, 2), "game_time": e["t"], "match": p.name})
        from .loltimeline import match_events  # 1.2.93: the match timeline shows every event

        every += [{**x, "match": p.name} for x in match_events(d, start, duration)]
        files.append({"file": p.name, "champion": d.get("champion"), "mode": d.get("mode"),
                      "result": d.get("result"), "player": d.get("player"), "inside": inside})
    if not files:
        return {"used": False, "why": "no_match_in_time", "confidence": conf}
    return {"used": True, "confidence": conf, "clues": agreed, "video_start_wall": round(start, 3),
            "matches": files, "champion": next((f["champion"] for f in files if f.get("champion")), None),
            "events": sorted(used, key=lambda e: e["t"]), "timeline": sorted(every, key=lambda e: e["t"])}


def attach(project: Project, matches: list[tuple[Path, dict]] | None = None) -> dict:
    """Find + keep the result in <project>/game_events.json. Never raises."""
    try:
        res = find(project, matches) or {"used": False, "why": "none"}
    except Exception as exc:  # noqa: BLE001 - match data is a bonus, never breaks an import
        res = {"used": False, "why": f"error: {exc}"[:200]}
    res = {"version": ATTACH_VERSION, **res}
    try:
        write_json_atomic(events_path(project), res)
    except OSError:
        pass
    if res.get("used"):
        try:
            from ..ui import console

            console.print(f"LoL match data: {len(res['events'])} events matched to {project.id} "
                          f"({res['confidence']}: {', '.join(res.get('clues') or [])})", markup=False)
        except Exception:  # noqa: BLE001
            pass
    return res


def load(project: Project) -> dict | None:
    """The attached match events when they may be used (confidence medium / high), else None."""
    p = events_path(project)
    try:
        d = read_json(p) if p.is_file() else None
    except (OSError, ValueError):
        return None
    if not d or not d.get("used") or d.get("confidence") not in ("high", "medium"):
        return None
    return d


# 1.2.109: how long a death takes when nobody measured it (the respawn timer the game shows, seconds): by level,
# and later in the game longer. The level is guessed from the minute; the shorter end, so play is never cut away.
RESPAWN_BY_LEVEL = (10, 10, 12, 12, 14, 16, 20, 25, 28, 32.5, 35, 37.5, 40, 42.5, 45, 47.5, 50, 52.5)


def usual_respawn(game_t: float, mode: str | None = None) -> float:
    m = max(0.0, game_t / 60.0)
    if str(mode or "CLASSIC").upper() != "CLASSIC":  # ARAM and the like: short waits
        return min(30.0, 6.0 + m * 1.2)
    base = RESPAWN_BY_LEVEL[int(min(17, m * 0.55))]
    late = 0.0 if m < 15 else min(0.5, (m - 15) * 0.0085) if m < 30 else min(0.5, 0.1275 + (m - 30) * 0.006)
    return base * (1 + late) * 0.85


def match_frame(project: Project) -> dict | None:
    """1.2.109, for the long video: where the matches start and end in this video and every death of yours,
    in video seconds: {"spans": [[start, end]], "deaths": [{"t", "respawn", "known"}], "results": [...]}.
    Read from the match files themselves; None without match data that was matched to this video."""
    from . import lolive

    d = load(project)
    if not d or not d.get("video_start_wall"):
        return None
    start = float(d["video_start_wall"])
    duration = float(project.load_meta().get("duration") or 0)
    names = {m.get("file") for m in d.get("matches") or []}
    out: dict = {"spans": [], "deaths": [], "results": []}
    for p, md in lolive.list_matches(_match_dirs(project.load_meta(), project)):
        g0 = md.get("game_start_wall")
        if p.name not in names or not g0:
            continue
        evs = [e for e in md.get("events") or [] if isinstance(e, dict)]
        last = max((float(e.get("EventTime") or 0) for e in evs), default=0.0)
        shift = float(g0) - start
        a, b = shift, shift + last
        out["spans"].append([round(max(0.0, a), 2), round(min(duration, b), 2)])
        if b <= duration:
            out["results"].append({"t": round(b, 2), "result": md.get("result")})
        waits = {round(float(r.get("death") or 0)): float(r["respawn"]) for r in md.get("respawns") or []
                 if r.get("respawn")}
        me = {str(x).casefold() for x in md.get("player_names") or [] if x}
        if md.get("player"):
            me |= {str(md["player"]).casefold(), str(md["player"]).casefold().split("#", 1)[0]}
        for e in evs:
            if e.get("EventName") != "ChampionKill" or not _is_me(e.get("VictimName"), me):
                continue
            t = float(e.get("EventTime") or 0)
            known = waits.get(round(t))
            back = known if known is not None else t + usual_respawn(t, md.get("mode"))
            if 0 <= t + shift <= duration:
                out["deaths"].append({"t": round(t + shift, 2), "respawn": round(min(duration, back + shift), 2),
                                      "known": known is not None})
    if not out["spans"]:
        return None
    out["spans"].sort()
    out["deaths"].sort(key=lambda x: x["t"])
    return out


def ensure(project: Project) -> dict | None:
    """load(), attaching first when the project was never matched (imported before 1.2.89, or the
    match file arrived later)."""
    p = events_path(project)
    if not p.is_file():
        attach(project)
    else:
        try:
            d = read_json(p)
        except (OSError, ValueError):
            d = {}
        if not d.get("used") and d.get("why") in ("no_match_in_time",):
            attach(project)  # a match file may have been written since
    return load(project)
