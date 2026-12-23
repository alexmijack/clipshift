"""1.2.94 "Why this score?": the clip's viral score taken apart, from the numbers the score is made of.

Nothing here asks the AI anything. The parts are the ones analyze.viral_score adds up
(analyze.SCORE_WEIGHTS + analyze.score_from_parts, the same function): the signals' part from the hype
curve, the AI's four ratings that the analysis stored (hook, keeps watching, funny / exciting / useful,
trend), the length fit and the "needs context" penalty. The points shown per part are rounded so they
add up to the score exactly (largest remainder), and the score is the one the cards show.

The length part follows the clip as it is cut now (your trims, the automatic shaping), the way
length_fit was meant to: before 1.2.94 the score kept the length of the first cut after a trim.

Manual clips (made by hand) show "Manual" until you tap "Score it": the same parts then, with the
signals' part measured on the hype curve the same way as for the found clips (relative to the best
found clip + absolute), and the AI's ratings from the clip's analysis (run once when it has none).
"""

from __future__ import annotations

from typing import Any

import numpy as np

from . import analyze as A
from .project import Project

STRONG = 65  # a part this high counts as a strength (same steps as viral_label: high >= 65)
WEAK = 40  # below this it is a weakness (viral_label: medium >= 40)
SOURCES_MAX = 3
SUGGEST_ACTIONS = ("short", "end_sooner", "start_later", "long", "later", "earlier")


def _num(x: Any, default: float | None = None) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _largest_remainder(values: list[float], total: int) -> list[int]:
    """Round each value so the rounded ones add up to total (values may be negative)."""
    floors = [int(np.floor(v)) for v in values]
    left = total - sum(floors)
    order = sorted(range(len(values)), key=lambda i: -(values[i] - floors[i]))
    for i in order[: max(0, left)]:
        floors[i] += 1
    return floors


def manual_signal(hl: dict, start: float, end: float) -> tuple[float, float] | None:
    """(hype_score, hype_raw) of a range, measured like pick_candidates does for a found clip: the raw
    hype is the curve's highest point in the clip; the relative score puts it between the video's median
    and its best found clip (1..100)."""
    vals = ((hl.get("curve") or {}).get("values")) or []
    if not vals:
        return None
    res = float((hl.get("curve") or {}).get("resolution_s") or 1.0)
    a, b = int(start / res), max(int(start / res) + 1, int(np.ceil(end / res)))
    part = vals[a:b]
    if not part:
        return None
    raw = float(max(part))
    floor = float(np.median(vals))
    tops = [float(c["hype_raw"]) for c in hl.get("candidates") or [] if not c.get("manual") and c.get("hype_raw") is not None]
    top_raw = max([raw] + tops)
    rel = (raw - floor) / (top_raw - floor) if top_raw > floor else 1.0
    return float(int(np.clip(round(100 * rel), 1, 100))), raw


def inputs(cand: dict, hl: dict | None = None) -> dict | None:
    """The stored numbers the score is made of, or None when the clip has no AI ratings yet."""
    pub = cand.get("publish") or {}
    sub = pub.get("sub_scores") or {}
    llm = cand.get("llm") or {}
    need = [sub.get("hook"), sub.get("retention"), sub.get("trend_fit"), llm.get("funny"), llm.get("exciting"),
            llm.get("useful")]
    if pub.get("viral_score") is None or any(_num(x) is None for x in need):
        return None
    hype_score, hype_raw = _num(cand.get("hype_score"), 0.0), _num(cand.get("hype_raw"), 0.0)
    if cand.get("manual") and hl is not None:
        m = manual_signal(hl, float(cand["start"]), float(cand["end"]))
        if m is not None:
            hype_score, hype_raw = m
    q = {"funny": _num(llm["funny"]), "exciting": _num(llm["exciting"]), "useful": _num(llm["useful"])}
    best = max(q, key=lambda k: (q[k], k == "exciting", k == "funny"))  # ties: exciting > funny > useful
    return {"hype_score": hype_score, "hype_raw": hype_raw, "hook": _num(sub["hook"]),
            "retention": _num(sub["retention"]), "trend": _num(sub["trend_fit"]), "quality_kind": best,
            "quality_raw": q[best], "self_contained": llm.get("self_contained", True) is not False}


def explain(cand: dict, mode: str, duration: float | None = None, hl: dict | None = None) -> dict | None:
    """The score and its parts for one clip (duration: the clip as it is cut now)."""
    x = inputs(cand, hl)
    if x is None:
        return None
    dur = float(duration if duration is not None else cand.get("duration") or 0)
    lo, hi = A.SWEET_SPOT.get(mode, (18, 45))
    values = {"moment": A.signal_value(x["hype_score"], x["hype_raw"]), "hook": x["hook"],
              "retention": x["retention"], "trend": x["trend"], "length": A.length_fit(dur, mode),
              "quality": A.calibrate_quality(x["quality_raw"])}
    score, exact = A.score_from_parts(values, x["self_contained"])
    mult = 1.0 if x["self_contained"] else A.NOT_SELF_CONTAINED
    keys = list(A.SCORE_WEIGHTS)
    raw_pts = [A.SCORE_WEIGHTS[k] * values[k] for k in keys]
    penalty = sum(raw_pts) * (mult - 1.0)  # <= 0
    pts = _largest_remainder(raw_pts + ([penalty] if penalty else []), score)
    parts = []
    for i, k in enumerate(keys):
        p = {"key": k, "value": round(float(values[k]), 1), "weight": A.SCORE_WEIGHTS[k],
             "max": round(100 * A.SCORE_WEIGHTS[k]), "points": pts[i],
             "level": "strong" if values[k] >= STRONG else "weak" if values[k] < WEAK else "ok"}
        if k == "quality":
            p["kind"] = x["quality_kind"]
        if k == "length":
            p["range"] = [lo, hi]
            p["duration"] = round(dur, 1)
        parts.append(p)
    if penalty:
        parts.append({"key": "standalone", "value": 0.0, "weight": None, "max": 0, "points": pts[-1],
                      "level": "weak", "factor": A.NOT_SELF_CONTAINED})
    return {"score": score, "exact": round(exact, 4), "parts": parts, "summary": summary(parts),
            "hype": {"score": x["hype_score"], "raw": round(x["hype_raw"], 4)}}


def summary(parts: list[dict]) -> dict:
    """What the one-line summary says: the strongest parts and the weakest one, from the same levels the
    bars show (a part is never called strong and weak at once)."""
    ranked = [p for p in parts if p["key"] != "standalone"]
    strong = sorted((p for p in ranked if p["level"] == "strong"), key=lambda p: -p["weight"] * p["value"])
    weak = sorted((p for p in ranked if p["level"] == "weak"), key=lambda p: (p["value"] - 100 * p["weight"]))
    weak_keys = [p["key"] for p in weak[:1]]
    if any(p["key"] == "standalone" for p in parts):  # "needs context" first: it costs the most
        weak_keys = ["standalone"] + weak_keys
    return {"strong": [p["key"] for p in strong[:2]], "weak": weak_keys}


def sources(cand: dict, hl: dict) -> list[dict]:
    """Where the signals' part came from: the strongest signals inside the clip (their peak x their share
    of the mix). Not added up (the hype curve is smoothed and boosted when signals agree), shown as a hint."""
    sig = cand.get("signal_scores") or {}
    shares = {k: _num((v or {}).get("share"), 0.0) for k, v in (hl.get("signals") or {}).items()}
    rows = [(k, float(v) * shares.get(k, 0.0), float(v)) for k, v in sig.items() if _num(v, 0.0) >= 0.3]
    rows.sort(key=lambda r: -r[1])
    return [{"signal": k, "peak": round(v, 2)} for k, _w, v in rows[:SOURCES_MAX] if _w > 0]


def suggestion(project: Project, cand: dict, hl: dict, review: dict, mode: str, data: dict,
               current: dict) -> dict | None:
    """One tap that really raises the score: the card's own trim / extend buttons (shaping.nudge, the same
    code the buttons run), tried without saving. Only the length part can change by a trim (the AI's
    ratings belong to the clip it watched), so it is offered only when the new length scores higher.
    None when no button raises the score by at least one point."""
    from . import shaping
    from .web import state

    eff = state.effective_cand(cand, review)
    duration = float(project.load_meta().get("duration") or eff["end"])
    try:
        lo, hi = shaping.limits(project, cand, hl, duration)
        ar = shaping.around(project, cand, eff["start"], eff["end"], mode)
    except Exception:  # noqa: BLE001 - no transcript / audio around the clip: no suggestion
        return None
    from .web.easy import shape_of

    sh = shape_of(data, cand["id"]) or {}
    tgt = sh.get("target") or shaping.target(mode, cand)
    best = None
    for action in SUGGEST_ACTIONS:
        try:
            s, e = shaping.nudge(ar, cand, eff["start"], eff["end"], action, tgt, lo, hi)
        except Exception:  # noqa: BLE001
            continue
        if abs(s - eff["start"]) < 0.05 and abs(e - eff["end"]) < 0.05:
            continue
        after = explain(cand, mode, e - s, hl)
        if after is None:
            continue
        gain = after["score"] - current["score"]
        moved = abs(s - eff["start"]) + abs(e - eff["end"])
        if gain >= 1 and (best is None or (gain, -moved) > (best["gain"], -best["_moved"])):
            best = {"action": action, "start": s, "end": e, "duration": round(e - s, 1), "gain": gain,
                    "score_after": after["score"], "_moved": moved,
                    "trim_start": round(max(0.0, s - eff["start"]), 1), "trim_end": round(max(0.0, eff["end"] - e), 1),
                    "add_start": round(max(0.0, eff["start"] - s), 1), "add_end": round(max(0.0, e - eff["end"]), 1)}
    if best:
        best.pop("_moved")
    return best


def scored_by_hand(data: dict, cid: str) -> bool:
    return bool((data.get("clips") or {}).get(cid, {}).get("scored"))


def card_score(cand: dict, review: dict, mode: str, hl: dict | None, data: dict | None) -> int | None:
    """The score a card shows: the parts' sum for the clip as it is cut now. Manual clips: None until
    "Score it" was tapped. Clips without AI ratings (an older analysis): the stored score."""
    from .web import state

    if cand.get("manual") and not (data is not None and scored_by_hand(data, cand["id"])):
        return None
    eff = state.effective_cand(cand, review)
    ex = explain(cand, mode, float(eff["duration"]), hl)
    if ex is not None:
        return ex["score"]
    v = (cand.get("publish") or {}).get("viral_score")
    return None if cand.get("manual") else v
