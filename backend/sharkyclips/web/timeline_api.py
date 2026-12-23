"""The match timeline (1.2.93): the whole video on one strip, to find a missed moment and clip it.

GET  /api/projects/{pid}/timeline         every mark of the video, in video seconds:
    events   LoL match events (game/loltimeline.py: kills, deaths, multikills, ace, baron, dragon,
             first blood; yours / your team's / the enemy's) - only when match data was matched to the
             video with enough confidence (lolmatch.load); else [] and "game" null: the layer hides
    clips    the clips of the project (found and made by hand) with their current ranges
    peaks    talk / laugh / shout peaks from the existing detection (the voice + laughter signals'
             own events when their cache is there, else the peaks of their hype-map curves)
    markers  the moments marked live (Ctrl+Alt+C, "!clip", spoken "clip it")
POST /api/projects/{pid}/timeline/range   {t, kind?, start?} -> the range "Clip from here" fills in:
    the build-up before the moment (per kind), a short aftermath, the end moved to where the talk
    stops (no cut mid-sentence), inside the platforms' length limits (shortsfmt.clip_limits).
    The clip itself is made by the normal manual-clip path (POST /api/easy/{pid}/clips).

Reads only: no job is started here.
"""

from __future__ import annotations

import json

import numpy as np
from fastapi import APIRouter, Body

from .. import markers as markers_mod
from .. import shortsfmt
from ..errors import ClipShiftError
from ..project import Project, read_json
from . import state

router = APIRouter()

# seconds of build-up before / aftermath after a moment, per kind (lolmatch.PRE for the game events)
PRE = {"kill": 8.0, "death": 7.0, "multikill": 8.0, "ace": 8.0, "baron": 10.0, "dragon": 10.0,
       "first_blood": 8.0, "talk": 8.0, "laugh": 8.0, "shout": 8.0, "marker": markers_mod.BUILD_UP_S, "seek": 10.0}
POST = {"marker": markers_mod.AFTER_S}
POST_DEFAULT = 4.0
TAIL_GAP_S = 0.7  # a pause this long after a word: the talk stopped
TAIL_MAX_S = 8.0  # the end follows the talk at most this much further
TAIL_BREATH_S = 0.35
PEAK_MIN = 55  # of 100: a hype-map curve peak at least this high is a peak
PEAK_GAP_S = 10.0
PEAKS_MAX = 400
CODE_KIND = {"scream": "shout", "voice_excited": "talk", "silence_break": "talk", "pause_then_burst": "talk",
             "fast_speech": "talk"}


def _project(pid: str) -> Project:
    from . import app as appmod

    return appmod.get_project(pid)


# ===================================================================== the LoL layer


def _lol_events(project: Project, duration: float) -> tuple[list[dict], dict | None]:
    from ..game import lolmatch

    d = lolmatch.load(project)
    if not d:
        return [], None
    evs = d.get("timeline")
    if evs is None and d.get("video_start_wall"):
        evs = _from_match_files(project, d, duration)  # matched before 1.2.93: from the match files
    if not evs:  # the clip events only (yours): better than nothing
        kinds = {"lol_kill": "kill", "lol_assist": "kill", "lol_death": "death", "lol_first_blood": "first_blood",
                 "lol_ace": "ace", "lol_baron": "baron", "lol_baron_steal": "baron", "lol_dragon": "dragon",
                 "lol_dragon_steal": "dragon", "lol_doublekill": "multikill", "lol_triplekill": "multikill",
                 "lol_quadrakill": "multikill", "lol_pentakill": "multikill"}
        evs = []
        for e in d.get("events") or []:
            k = kinds.get(e.get("code"))
            if not k:
                continue
            x = {"t": e["t"], "kind": k, "side": "me", "mine": True, "who": None, "champion": e.get("champion")}
            if k == "multikill":
                x.update(n=int(e.get("value") or 2), start=e.get("start"))
            if e.get("code", "").endswith("_steal"):
                x["steal"] = True
            evs.append(x)
    evs = [e for e in evs if 0 <= float(e.get("t") or -1) <= duration]
    sides = {e.get("side") for e in evs}
    return evs, {"kind": "lol", "champion": d.get("champion"), "teams": bool(sides & {"ally", "enemy"}),
                 "confidence": d.get("confidence")}


def _from_match_files(project: Project, d: dict, duration: float) -> list[dict]:
    from ..game import lolive, lolmatch
    from ..game.loltimeline import match_events

    names = {m.get("file") for m in d.get("matches") or []}
    out: list[dict] = []
    try:
        for p, md in lolive.list_matches(lolmatch._match_dirs(project.load_meta(), project)):
            if p.name in names:
                out += match_events(md, float(d["video_start_wall"]), duration)
    except Exception:  # noqa: BLE001 - the layer is a bonus
        return []
    return sorted(out, key=lambda e: e["t"])


# ===================================================================== peaks


def _signal_events(project: Project) -> list[dict] | None:
    """The voice / laughter signals' own reason events (their disk cache), None when not there."""
    folder = project.cache_dir / "signals"
    found = False
    out: list[dict] = []
    for name in ("voice", "laughter"):
        p = folder / f"{name}.npz"
        if not p.is_file():
            continue
        try:
            with np.load(p, allow_pickle=False) as data:
                evs = json.loads(str(data["events"]))
        except Exception:  # noqa: BLE001
            continue
        found = True
        for e in evs:
            code = str(e.get("code") or "")
            kind = CODE_KIND.get(code) or ("laugh" if name == "laughter" else None)
            if kind:
                out.append({"t": round(float(e["t"]), 2), "kind": kind, "score": round(float(e.get("strength") or 0.5), 3),
                            "code": code})
    return out if found else None


def _curve_peaks(project: Project) -> list[dict]:
    p = project.dir / "hype_curve.json"
    try:
        h = read_json(p) if p.is_file() else None
    except (OSError, ValueError):
        h = None
    if not h:
        return []
    res = float(h.get("resolution_s") or 1)
    out: list[dict] = []
    for name, kind in (("voice", "talk"), ("laughter", "laugh"), ("speech", "talk")):
        vals = ((h.get("signals") or {}).get(name) or {}).get("values") or []
        last = -1e9
        for i, v in enumerate(vals):
            if v < PEAK_MIN:
                continue
            if (i and vals[i - 1] > v) or (i + 1 < len(vals) and vals[i + 1] > v):
                continue  # not the top of its hill
            t = (i + 0.5) * res
            if t - last < PEAK_GAP_S:
                continue
            last = t
            out.append({"t": round(t, 2), "kind": kind, "score": round(v / 100, 3)})
    return out


def peaks(project: Project) -> list[dict]:
    got = _signal_events(project)
    raw = got if got else _curve_peaks(project)
    raw.sort(key=lambda p: -p["score"])
    kept: list[dict] = []
    for p in raw:  # one peak per moment (the strongest), the best PEAKS_MAX
        if any(abs(p["t"] - k["t"]) < 3.0 for k in kept):
            continue
        kept.append(p)
        if len(kept) >= PEAKS_MAX:
            break
    return sorted(kept, key=lambda p: p["t"])


# ===================================================================== the whole timeline


def _clips(project: Project) -> list[dict]:
    hl = state.load_highlights(project) or {}
    review = state.load_review(project, hl)
    from ..easy import clip_prefs, load as easy_load

    data = easy_load(project)
    out = []
    for c in hl.get("candidates") or []:
        eff = state.effective_cand(c, review)
        title = clip_prefs(data, c["id"]).get("title") or (c.get("publish") or {}).get("title") or c.get("headline") or ""
        out.append({"id": c["id"], "start": round(float(eff["start"]), 2), "end": round(float(eff["end"]), 2),
                    "rank": c.get("rank"), "manual": bool(c.get("manual")), "title": str(title)[:120]})
    return sorted(out, key=lambda c: c["start"])


def timeline(project: Project) -> dict:
    meta = project.load_meta()
    duration = float(meta.get("duration") or 0)
    events, game = _lol_events(project, duration) if duration > 0 else ([], None)
    events = sorted(events, key=lambda e: e["t"])
    for i, e in enumerate(events):
        e["id"] = f"e{i + 1}"
    marks = [{"t": round(float(m["t"]), 2), "source": m.get("source") or "hotkey"}
             for m in markers_mod.load_project(project) if m.get("t") is not None and 0 <= float(m["t"]) <= max(duration, 0)]
    return {"project_id": project.id, "duration": round(duration, 3), "game": game, "events": events,
            "clips": _clips(project), "peaks": peaks(project), "markers": marks,
            "limits": shortsfmt.clip_limits(), "has_source": project.source_path is not None}


# ===================================================================== "Clip from here"


def _words(project: Project, a: float, b: float) -> list[dict]:
    if not project.transcript_path.is_file():
        return []
    from ..edit.plan import transcript_words

    try:
        found, _lang = transcript_words(project, max(0.0, a), b)
    except Exception:  # noqa: BLE001
        return []
    return sorted(found, key=lambda w: w["start"])


def smart_end(words: list[dict], payoff: float, e: float, latest: float) -> float:
    """An end in the middle of talk moves on to where the talk stops (a pause or a sentence end),
    at most TAIL_MAX_S further and never past `latest`."""
    cur = e
    moved = False
    for w in words:
        if w["end"] <= cur:
            continue
        if w["start"] > cur + TAIL_GAP_S or w["start"] < payoff - 1:
            if w["start"] > cur + TAIL_GAP_S:
                break
            continue
        cur = max(cur, float(w["end"]))
        moved = True
        if cur >= min(latest, e + TAIL_MAX_S):
            return min(latest, e + TAIL_MAX_S)
        if str(w["word"]).rstrip().endswith((".", "!", "?", "…", "。", "！", "？")):
            break
    return min(latest, cur + TAIL_BREATH_S) if moved else e


def smart_start(words: list[dict], s: float) -> float:
    """A start in the middle of a word moves back to that word's beginning."""
    for w in words:
        if w["start"] < s < w["end"]:
            return max(0.0, float(w["start"]) - 0.1)
    return s


def clip_range(project: Project, t: float, kind: str = "seek", start: float | None = None) -> dict:
    duration = float(project.load_meta().get("duration") or 0)
    if duration <= 0:
        raise ClipShiftError("This video has no length yet.", "Wait until it is imported.")
    t = max(0.0, min(float(t), duration))
    lim = shortsfmt.clip_limits()
    lo, hi = float(lim["min_s"]), float(lim["max_s"])
    pre = PRE.get(kind, PRE["seek"])
    post = POST.get(kind, POST_DEFAULT)
    first = min(t, float(start)) if start is not None else t  # a multikill: its first kill
    s = max(0.0, first - pre)
    e = min(duration, t + post)
    words = _words(project, s - 2, e + TAIL_MAX_S + 2)
    e = smart_end(words, t, e, min(duration, s + hi))
    s = smart_start(words, s)
    if e - s < lo:  # never shorter than the shortest clip: more aftermath, else more build-up
        e = min(duration, s + lo)
        s = max(0.0, e - lo)
    if e - s > hi:
        s = e - hi
    return {"start": round(s, 2), "end": round(e, 2), "t": round(t, 2), "kind": kind,
            "pre": round(t - s, 2), "post": round(e - t, 2)}


# ===================================================================== API


@router.get("/api/projects/{project_id}/timeline")
def api_timeline(project_id: str) -> dict:
    return timeline(_project(project_id))


@router.post("/api/projects/{project_id}/timeline/range")
def api_range(project_id: str, body: dict | None = Body(default=None)) -> dict:
    body = body or {}
    try:
        t = float(body.get("t"))
    except (TypeError, ValueError):
        raise ClipShiftError("Pick a moment on the timeline first.") from None
    kind = str(body.get("kind") or "seek")
    start = body.get("start")
    try:
        start = float(start) if start is not None else None
    except (TypeError, ValueError):
        start = None
    return clip_range(_project(project_id), t, kind if kind in PRE else "seek", start)
