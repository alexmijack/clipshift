"""What is known about a video before its long edit is planned (1.2.109), and the settings of that edit.

gather() reads what the analysis left behind (words, sound, peaks, hype curve, clips, LoL match data) and the
picture scan (longvision.py) into one Facts object; longedit.py plans from it. Reads only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import config
from .project import Project, read_json

DT = 0.1  # one step of the loudness curve

MODES = ("edited", "raw", "off")
DEFAULTS = {"target_min": 10.0, "target_max": 14.0, "quiet_db": -35.0, "quiet_s": 3.5, "cold_open": True}
LIMITS = {"target_min": (1.0, 120.0), "target_max": (2.0, 180.0), "quiet_db": (-60.0, -15.0), "quiet_s": (1.5, 15.0)}


# ===================================================================== settings


def mode() -> str:
    """Settings > "Long video": edited (default) | raw (the whole recording, as before 1.2.109) | off."""
    m = config.get("long_video")
    if m in MODES:
        return str(m)
    return "off" if config.get("full_upload_default") is False else "edited"


def settings() -> dict:
    s: dict = {}
    for k, (lo, hi) in LIMITS.items():
        try:
            s[k] = min(hi, max(lo, float(config.get(f"long_{k}"))))
        except (TypeError, ValueError):
            s[k] = DEFAULTS[k]
    s["target_max"] = max(s["target_max"], s["target_min"] + 1)
    s["cold_open"] = config.get("long_cold_open") is not False
    return s


def shown_settings() -> dict:
    """What Settings > Long video shows: also the mode and the time of day the video goes public."""
    return {"mode": mode(), "time": str(config.get("full_upload_time") or "20:00"), **settings()}


def save_settings(body: dict) -> dict:
    """The fields of Settings > Long video (only the ones sent)."""
    from .errors import ClipShiftError

    changes: dict = {}
    if "mode" in body:
        if body["mode"] not in MODES:
            raise ClipShiftError("Pick edited, raw or don't upload.")
        changes["long_video"] = body["mode"]
        changes["full_upload_default"] = body["mode"] != "off"  # (the import's switch follows)
    for k in LIMITS:
        if k in body:
            try:
                changes[f"long_{k}"] = float(body[k])
            except (TypeError, ValueError):
                raise ClipShiftError("Write a number.") from None
    if "cold_open" in body:
        changes["long_cold_open"] = bool(body["cold_open"])
    if "time" in body:
        t = str(body["time"] or "").strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
            raise ClipShiftError("Write the release time as HH:MM, e.g. 20:00.")
        changes["full_upload_time"] = t
    if changes:
        config.update(**changes)
    return shown_settings()


# ===================================================================== facts


@dataclass
class Facts:
    duration: float
    fps: Fraction = Fraction(60)
    words: list[tuple[float, float]] = field(default_factory=list)  # (start, end), in order
    lines: list[tuple[float, float]] = field(default_factory=list)  # sentences
    db: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))  # dBFS per DT
    events: list[dict] = field(default_factory=list)  # {t, kind, side, w (0-125), start?, n?, steal?}
    deaths: list[dict] = field(default_factory=list)  # {t, respawn, known}
    spans: list[tuple[float, float]] = field(default_factory=list)  # matches (start, end), when known
    results: list[float] = field(default_factory=list)  # where a match ended
    gray: list[tuple[float, float]] = field(default_factory=list)
    still: list[tuple[float, float]] = field(default_factory=list)
    peaks: list[dict] = field(default_factory=list)  # {t, kind: talk|laugh|shout, score 0-1}
    hype: list[tuple[float, float]] = field(default_factory=list)  # (t, 0-100)
    clips: list[dict] = field(default_factory=list)  # {id, start, end, peak, score, manual}
    match_data: bool = False


EVENT_W = {"death": 12, "ace": 42, "baron": 36, "dragon": 14, "first_blood": 22, "kill": 22}
MULTI_W = {2: 32, 3: 55, 4: 72, 5: 95}
SIDE_F = {"me": 1.0, "ally": 0.6, "enemy": 0.5, "other": 0.4}
CODE_EVENT = {"lol_kill": ("kill", 0), "lol_assist": ("kill", 0), "lol_death": ("death", 0), "lol_ace": ("ace", 0),
              "lol_first_blood": ("first_blood", 0), "lol_baron": ("baron", 0), "lol_baron_steal": ("baron", 0),
              "lol_dragon": ("dragon", 0), "lol_dragon_steal": ("dragon", 0), "lol_doublekill": ("multikill", 2),
              "lol_triplekill": ("multikill", 3), "lol_quadrakill": ("multikill", 4), "lol_pentakill": ("multikill", 5)}


def event_weight(e: dict) -> float:
    kind, side = e.get("kind"), str(e.get("side") or "me")
    if kind == "kill" and side != "me":
        return 7.0  # somebody else's kill: only a team fight makes it interesting
    w = MULTI_W[max(2, min(5, int(e.get("n") or 2)))] if kind == "multikill" else EVENT_W.get(str(kind), 10)
    return w * SIDE_F.get(side, 0.5) * (0.7 if e.get("assist") else 1.0) + (30 if e.get("steal") else 0)


def frame_rate(project: Project) -> Fraction:
    """The long video's frame rate: the recording's own, exactly (59.94 is 60000/1001), halved above 60."""
    fps = float(project.load_meta().get("fps") or 60)
    if not 5 <= fps <= 500:
        fps = 60.0
    ntsc = Fraction(round(fps * 1.001) * 1000, 1001)
    f = next((x for x in (Fraction(round(fps)), ntsc) if abs(float(x) - fps) < 0.006),
             Fraction(fps).limit_denominator(1001))
    while f > 61:
        f /= 2
    return f


def loudness_curve(path: Path, duration: float) -> np.ndarray:
    """dBFS per 0.1 s, read five minutes at a time (an hour of sound never sits in memory)."""
    from .audio import SAMPLE_RATE, read_wav_segment

    hop = int(SAMPLE_RATE * DT)
    out = []
    a = 0.0
    while a < duration:
        y = read_wav_segment(path, a, min(duration, a + 300.0))
        n = len(y) // hop
        if n == 0:
            break
        rms = np.sqrt(np.mean(y[: n * hop].reshape(n, hop) ** 2, axis=1))
        out.append((20 * np.log10(rms + 1e-6)).astype(np.float32))
        a += 300.0
    return np.concatenate(out) if out else np.zeros(0, np.float32)


def _screen_events(project: Project) -> tuple[list[dict], list[float]]:
    """Without match data: what was read from the game's screen (kills, objectives, deaths; other games too), and
    where a result screen came up."""
    from . import game

    try:
        raw = (game.game_events(project) or {}).get("events") or []
    except Exception:  # noqa: BLE001 - no game, or an old scan
        return [], []
    out, results = [], []
    for e in raw:
        code, t = str(e.get("code") or ""), float(e["t"])
        x = {"t": t, "side": "me"}
        if e.get("start") is not None and float(e["start"]) < t - 0.5:
            x["start"] = float(e["start"])
        if code in ("lol_victory", "lol_defeat"):
            results.append(t)
            x.update(kind="result", w=15.0)
        elif code in CODE_EVENT:
            x["kind"], n = CODE_EVENT[code]
            if n:
                x["n"] = n
            x["steal"] = code.endswith("_steal")
            x["assist"] = code == "lol_assist"
        else:  # another game, or something rarer: as strong as the analysis rates it
            x.update(kind="moment", w=60.0 * float(e.get("strength") or 0.3))
        out.append(x)
    return out, results


def spoken(transcript: dict, duration: float) -> list[tuple[float, float]]:
    """Every word's (start, end). A "word" that lasts seconds is a misread pause: only its start counts."""
    out = []
    for seg in transcript.get("segments") or []:
        for w in seg.get("words") or []:
            if not str(w.get("word") or "").strip():
                continue
            a = float(w["start"])
            b = min(float(w["end"]), a + 1.6, duration)
            if b > a:
                out.append((a, b))
    return sorted(out)


def needs_picture(project: Project) -> bool:
    """Is a look at the picture worth it? Not when the match data says it all (every wait measured)."""
    from .game import lolmatch

    frame = lolmatch.match_frame(project)
    return frame is None or any(not d["known"] for d in frame["deaths"])


def clips_stamp(project: Project) -> str:
    try:
        return str(read_json(project.dir / "highlights.json").get("created_at") or "")
    except (OSError, ValueError):
        return ""


def light(project: Project) -> Facts:
    """Only what your changes need: the length, the frames, the words."""
    duration = float(project.load_meta().get("duration") or 0)
    f = Facts(duration=duration, fps=frame_rate(project))
    if project.transcript_path.is_file():
        f.words = spoken(project.load_transcript(), duration)
    return f


def gather(project: Project, vision: dict | None = None) -> Facts:
    """Everything the plan needs (the picture scan is passed in: longvision.scan)."""
    from . import longvision
    from .game import lolmatch
    from .textutil import sentences
    from .web import state
    from .web.timeline_api import _lol_events, peaks

    duration = float(project.load_meta().get("duration") or 0)
    f = Facts(duration=duration, fps=frame_rate(project))
    if project.transcript_path.is_file():
        tr = project.load_transcript()
        f.words = spoken(tr, duration)
        f.lines = [(float(x["start"]), float(x["end"])) for x in sentences(tr, 0.0, duration, max_gap=0.8)
                   if float(x["end"]) > float(x["start"])]
    if project.audio_path.is_file():
        f.db = loudness_curve(project.audio_path, duration)
    hl = state.load_highlights(project) or {}
    review = state.load_review(project, hl)
    for c in hl.get("candidates") or []:
        eff = state.effective_cand(c, review)
        score, hyped = (c.get("publish") or {}).get("viral_score"), float(c.get("hype_score") or 0)
        f.clips.append({"id": c["id"], "start": float(eff["start"]), "end": float(eff["end"]),
                        "peak": float(c.get("peak") or (eff["start"] + eff["end"]) / 2),
                        "score": (0.5 * float(score) + 0.5 * hyped) if score is not None else hyped,
                        "manual": bool(c.get("manual"))})
    f.peaks = peaks(project)
    try:
        h = read_json(project.dir / "hype_curve.json")
        res = float(h.get("resolution_s") or 1)
        f.hype = [((i + 0.5) * res, float(v)) for i, v in enumerate(h.get("combined") or [])]
    except (OSError, ValueError):
        pass
    frame = lolmatch.match_frame(project)
    evs, _game = _lol_events(project, duration)
    if frame is not None:
        f.match_data = bool(evs)
        f.deaths = frame["deaths"]
        f.spans = [(float(a), float(b)) for a, b in frame["spans"]]
        f.results = [float(r["t"]) for r in frame["results"]]
    if evs:
        f.events = [dict(e) for e in evs]
    else:
        f.events, seen = _screen_events(project)
        f.results = f.results or seen[-1:]
    for e in f.events:
        e.setdefault("w", event_weight(e))
    f.events.sort(key=lambda e: e["t"])
    if vision is not None:
        f.gray = longvision.gray_spans(vision)
        f.still = longvision.still_spans(vision)
        f.deaths = (deaths_seen(f.deaths, f.gray) if f.match_data else
                    [{"t": a, "respawn": b, "known": True} for a, b in f.gray
                     if not any(abs(a - t) < 5 for t in f.results)])  # (the result screen is pale too)
    return f


def deaths_seen(deaths: list[dict], gray: list[tuple[float, float]]) -> list[dict]:
    """A death whose respawn nobody measured: the gray screen that starts with it says when you were back."""
    out = []
    for d in deaths:
        g = None if d.get("known") else next((g for g in gray if g[0] - 4.0 <= d["t"] <= g[0] + 3.0), None)
        out.append({**d, "respawn": g[1], "known": True} if g is not None and g[1] > d["t"] + 3 else d)
    return out
