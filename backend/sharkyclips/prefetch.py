"""Start slow, transcript-free work early (1.2.98): the game HUD scan runs while Whisper transcribes.

The highlight analysis reads the game's HUD from the whole video (game.scan, ~2-3 minutes for a
40-minute 1080p60 recording: the video decoder's speed). It used to start only after the transcript,
because the transcript helps to recognize the game. Now, right after the import, the scan starts in a
background thread for the game this video most likely shows:

  * the game chosen for the project, or named in the title (game.detect on the title alone);
  * else the game of most of the user's recent projects (at least 3 of the last 8, 60 %+).

When the analysis later recognizes the same game, it uses that scan (same cache key: the result is
exactly what it would have read itself) or waits for the running one (game.scan's in-flight registry).
Another game, or none: the analysis does what it always did, the early scan was only wasted work.

Only on a PC where it costs Whisper nothing noticeable: NVIDIA decoding (NVDEC) for the video, Whisper
on the GPU, not the Light preset, OCR installed. The OCR workers are plain CPU processes (never THE
heavy model of memory.py, which would unload Whisper). SHARKYCLIPS_NO_PREFETCH=1 turns it off.
"""

from __future__ import annotations

import collections
import os
import threading

from . import config
from .project import Project
from .ui import console

_running: dict[str, threading.Thread] = {}
_lock = threading.Lock()


def allowed() -> bool:
    if os.environ.get("SHARKYCLIPS_NO_PREFETCH") == "1" or config.get("prefetch_scan") is False:
        return False
    try:
        from . import perf
        from .game import frames, ocr

        return (perf.device() == "gpu" and not perf.light() and ocr.installed()
                and frames.cuda_decode_available())
    except Exception:  # noqa: BLE001
        return False


def recent_game(exclude: str | None = None, last: int = 8) -> str | None:
    """The game most of the user's recent projects showed (as the analysis recognized it)."""
    from .project import list_projects

    metas = []
    for p in list_projects():
        if p.id == exclude:
            continue
        try:
            m = p.load_meta()
        except Exception:  # noqa: BLE001
            continue
        g = (m.get("game_detect") or {}).get("game")
        if m.get("game") not in (None, "auto"):
            g = m.get("game")
        metas.append((str(m.get("created_at") or ""), g))
    metas.sort(reverse=True)
    games = [g for _, g in metas[:last]]
    if not games:
        return None
    top, n = collections.Counter(games).most_common(1)[0]
    if top and n >= 3 and n / len(games) >= 0.6:
        return str(top)
    return None


def guess_game(project: Project) -> str | None:
    """The game to scan early, or None (no guess / match data makes the scan unnecessary)."""
    from . import game

    meta = project.load_meta()
    choice = meta.get("game") or "auto"
    if choice == "other":
        return None
    if choice != "auto":
        return choice if choice in game.SCANNABLE else None
    if game._has_match_data(project):
        return None  # LoL match data: the analysis uses the game's own events, no HUD reading
    hint = " ".join(t for t in (meta.get("title", ""), (meta.get("source") or {}).get("category") or "") if t)
    detected, _why = game.detect(hint, None)
    if detected:
        return detected if detected in game.SCANNABLE else None
    g = recent_game(exclude=project.id)
    return g if g in game.SCANNABLE else None


def start(project: Project) -> str | None:
    """Start the early HUD scan for this project (returns the game) or do nothing (None)."""
    if not allowed() or project.source_path is None:
        return None
    try:
        gid = guess_game(project)
    except Exception as exc:  # noqa: BLE001
        console.print(f"[dim]Early game scan: no guess ({exc}).[/]")
        return None
    if not gid:
        return None
    from . import game

    cached = game.load_scan(project)
    if cached and cached.get("key") == game.scan_key(project, gid):
        return gid
    with _lock:
        t = _running.get(project.id)
        if t is not None and t.is_alive():
            return gid

        def run() -> None:
            try:
                game.scan(project, gid, exclusive=False)
                console.print(f"[dim]Early game scan ({gid}) of {project.id} done.[/]")
            except Exception as exc:  # noqa: BLE001 - the analysis scans by itself then
                console.print(f"[dim]Early game scan of {project.id} stopped: {exc}[/]")
            finally:
                with _lock:
                    _running.pop(project.id, None)

        t = threading.Thread(target=run, name=f"sharkyclips-prefetch-{project.id}", daemon=True)
        _running[project.id] = t
        t.start()
    console.print(f"[dim]Early game scan started ({gid}): it runs while the speech is transcribed.[/]")
    return gid
