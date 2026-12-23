"""Run the highlight engine on a project and write highlights.json."""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timezone

import numpy as np

from .. import __version__
from ..errors import ClipShiftError
from ..project import Project, read_json_shared, write_json_atomic
from ..ui import console
from .candidates import pick_candidates
from .context import AnalysisContext
from .modes import detect_profile, get_mode, with_profile
from .scorer import compute_hype

HIGHLIGHTS_VERSION = 1
HYPE_MAP_MAX_POINTS = 1500  # plenty for a timeline, tiny to load even for 6 h streams


def _pool_max(values: np.ndarray, bucket: int) -> list[int]:
    """Max-pool into buckets (peaks survive downsampling), as ints 0..100."""
    n = len(values)
    m = -(-n // bucket)
    padded = np.pad(values, (0, m * bucket - n))
    return [int(round(v * 100)) for v in padded.reshape(m, bucket).max(axis=1)]


def hype_curve_json(project: Project, ctx: AnalysisContext, hype, result: dict) -> dict:
    """Small file for the UI's Hype Map: combined + per-signal curves + clip markers."""
    bucket = max(1, -(-ctx.n // HYPE_MAP_MAX_POINTS))
    return {
        "version": 1,
        "project_id": project.id,
        "mode": result["mode"],
        "duration": result["duration"],
        "resolution_s": bucket,  # seconds per point; point i covers [i*res, (i+1)*res)
        "scale": 100,  # values are 0..100
        "combined": _pool_max(hype.smoothed, bucket),
        "signals": {name: {"share": round(hype.shares[name], 3),
                           "values": _pool_max(res.scores, bucket)}
                    for name, res in hype.results.items()},
        "candidates": [{"rank": c["rank"], "start": c["start"], "end": c["end"],
                        "peak": c["peak"], "hype_score": c["hype_score"]}
                       for c in result["candidates"]],
    }


def run_highlights(project: Project, mode: str | None = None, top: int | None = None,
                   force: bool = False, fetch_chat: bool = True, first_look: bool = False) -> dict:
    """fetch_chat=False: don't download the chat replay here (the web UI does it in its
    downloads lane, so the GPU lane isn't blocked); an existing chat.json is still used.

    first_look (1.2.98, the app's first analysis of a video): while the slow game signal still reads
    the video, highlights.json already holds the clips of the quick signals, marked "preliminary"
    with ids p01, p02, ... (they can be watched, not shared or edited). The final result replaces
    it and is the same as without first_look."""
    meta = project.load_meta()
    mode_name = mode or meta.get("mode") or "gaming"
    preset = get_mode(mode_name)
    profile, profile_why = _profile(project, meta, preset)
    preset = with_profile(preset, profile)
    meta = project.load_meta()  # game detection may have saved what it found
    if not project.audio_path.is_file():
        raise ClipShiftError(f"Project '{project.id}' has no audio.wav.",
                               "Re-run: python cli.py ingest <url-or-path>")
    if force:
        shutil.rmtree(project.cache_dir / "signals", ignore_errors=True)

    if fetch_chat and "chat" in preset.weights:
        from ..chat import ensure_chat

        ensure_chat(project)  # once per project; no chat replay = signal skipped

    t0 = time.perf_counter()
    ctx = AnalysisContext(project, preset)
    path = project.dir / "highlights.json"
    on_partial = None
    if first_look and not path.is_file():
        def on_partial(partial) -> None:
            pre = pick_candidates(ctx, partial, top)
            first = _result(project, preset, profile, profile_why, ctx, partial, pre,
                            time.perf_counter() - t0, preliminary=True)
            if not path.is_file():  # never over a real result
                write_json_atomic(path, first)
                console.print(f"[dim]First look: {len(pre)} clips from the quick signals (the game signal still runs).[/]")
    hype = compute_hype(ctx, on_partial)
    cands = pick_candidates(ctx, hype, top)
    elapsed = time.perf_counter() - t0
    result = _result(project, preset, profile, profile_why, ctx, hype, cands, elapsed)
    if path.is_file() and (read_json_shared(path, {}) or {}).get("preliminary"):
        prev = read_json_shared(path, {}) or {}
        manual = [c for c in prev.get("candidates", []) if c.get("manual")]
        path.unlink(missing_ok=True)  # the first look never counts as an earlier run (AI carry-over)
        if manual:  # clips made by hand during the first look stay
            write_json_atomic(path, {**prev, "candidates": manual})
    carried = carry_over_ai(path, result)
    _keep_manual_clips(project, path, result)
    write_json_atomic(path, result)
    write_json_atomic(project.dir / "hype_curve.json", hype_curve_json(project, ctx, hype, result),
                      compact=True)
    meta["highlights"] = {"file": path.name, "mode": preset.name, "count": len(cands)}
    if carried:
        meta["analysis"] = {**(meta.get("analysis") or {}), "count": carried}
    else:
        meta.pop("analysis", None)  # the clips changed: the old AI results don't apply any more
    project.save_meta(meta)
    return result


def _result(project: Project, preset, profile: str, profile_why: str, ctx, hype, cands, elapsed: float,
            preliminary: bool = False) -> dict:
    pfx = "p" if preliminary else "c"

    return {
        "version": HIGHLIGHTS_VERSION,
        **({"preliminary": True} if preliminary else {}),
        "project_id": project.id,
        "mode": preset.name,
        **({"profile": {"name": profile, "why": profile_why}} if preset.name == "gaming" else {}),
        "language": ctx.language,
        "duration": round(ctx.duration, 3),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sharkyclips_version": __version__,
        "elapsed_seconds": round(elapsed, 2),
        "settings": {"clip_min": preset.clip_min, "clip_ideal": preset.clip_ideal,
                     "clip_max": preset.clip_max, "pre_roll": list(preset.pre_roll),
                     "min_gap": preset.min_gap, "weights": preset.weights},
        "signals": hype.status,
        "candidates": [
            {
                "rank": i + 1,
                "id": f"{pfx}{i + 1:02d}",
                "start": c.start,
                "end": c.end,
                "duration": round(c.duration, 2),
                "peak": c.peak,
                "hype_score": c.hype_score,
                **({"headline": c.headline} if c.headline else {}),
                "hype_raw": round(c.raw, 4),
                "hype_raw_unsmoothed": round(c.raw_unsmoothed, 4),
                "reasons": c.reasons,
                "signal_scores": c.signal_scores,
                "text": c.text,
                **({"post_roll": c.post_roll} if c.post_roll > 0 else {}),
                **({"marked": {"source": c.marker.get("source"), "by": c.marker.get("by"), "t": c.peak}}
                   if c.marker is not None else {}),
            }
            for i, c in enumerate(cands)
        ],
        # Whole-video hype curve (1 value per second) for the UI timeline / later calibration.
        "curve": {"resolution_s": 1.0, "values": [round(float(v), 3) for v in hype.smoothed]},
    }


def _profile(project: Project, meta: dict, preset) -> tuple[str, str]:
    """1.2.77: game or talk stream (Just Chatting / IRL) inside Gaming mode."""
    if preset.name != "gaming":
        return "game", "not gaming mode"
    game = None
    if (meta.get("profile") or "auto") == "auto":
        try:
            from ..game import resolve

            game = resolve(project).get("game")
        except Exception:  # noqa: BLE001 - no game detection here: the title decides
            game = None
    return detect_profile(meta, game)


AI_FIELDS = ("publish", "llm", "translations")


def _keep_manual_clips(project: Project, path, result: dict) -> None:
    """Clips the user marked by hand (manual.json) survive a re-run, with their AI results."""
    from ..edit import manual

    try:
        old = json.loads(path.read_text(encoding="utf-8")).get("candidates") if path.is_file() else None
    except (OSError, ValueError):
        old = None
    manual.merge_into(project, result, old)


def carry_over_ai(path, result: dict) -> int:
    """Re-running the highlights (new game scan, other mode, ...) used to drop every clip's AI
    results (titles, hashtags, description, cover prompt). A clip whose original cut is unchanged
    keeps them, including the AI-refined boundaries; the next analysis refreshes them (cached when
    nothing changed). Returns how many clips kept their results."""
    try:
        old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        return 0
    if old.get("mode") != result["mode"]:
        return 0
    by_cut = {}
    for c in old.get("candidates") or []:
        if not (c.get("publish") or {}).get("available"):
            continue
        orig = (c.get("llm") or {}).get("original") or {"start": c["start"], "end": c["end"]}
        by_cut[(round(orig["start"], 1), round(orig["end"], 1))] = c
    n = 0
    for c in result["candidates"]:
        prev = by_cut.get((round(c["start"], 1), round(c["end"], 1)))
        if prev is None:
            continue
        for k in AI_FIELDS:
            if k in prev:
                c[k] = prev[k]
        c["start"], c["end"], c["duration"] = prev["start"], prev["end"], prev["duration"]
        c["text"] = prev.get("text") or c["text"]
        n += 1
    if n and old.get("analysis"):
        result["analysis"] = old["analysis"]
    return n
