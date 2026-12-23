"""Issue #36 (1.2.96): which video did the app open, and why.

A user sees the same 19-second clip open for every project in the Library and it doesn't happen here.
So every project open and every video the player asks for is written down: the project id that was
ASKED for, the project it RESOLVED to, the file that was served and WHERE it came from:

  source      the project's own stream video (source.*)
  proxy       the browser copy of a video the browser can't play (cache/proxy.mp4)
  clips.json  a made clip, from the project's clip list (its "file" entry)
  export      a finished export (exports/)
  missing     nothing to serve (404)

plus the screen that asked (the page address the browser sends as Referer, path only). One log line
each ("Opened: ...") and the last OPEN_KEEP in memory; "Report a bug" adds them (bug_report). If the
player shows another project's clip but no line names that file, the browser played it from its own
cache, not from the server.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

OPEN_KEEP = 12
_lock = threading.Lock()
_recent: deque = deque(maxlen=OPEN_KEEP)


def _screen(referer: str | None) -> str:
    if not referer:
        return "-"
    try:
        parts = urlsplit(referer)
        return (parts.path or "/") + (f"#{parts.fragment}" if parts.fragment else "")
    except ValueError:
        return "-"


def record(kind: str, asked: str, project=None, file: Path | None = None, origin: str = "-",
           clip: str | None = None, referer: str | None = None) -> dict:
    resolved = getattr(project, "id", None)
    rel = "-"
    inside = None
    if file is not None and project is not None:
        try:
            rel = str(Path(file).resolve().relative_to(Path(project.dir).resolve())).replace("\\", "/")
            inside = True
        except (ValueError, OSError):
            rel, inside = Path(file).name, False  # outside its project folder: worth seeing
    size = None
    try:
        size = Path(file).stat().st_size if file is not None else None
    except OSError:
        pass
    row = {"at": round(time.time(), 1), "kind": kind, "asked": asked, "resolved": resolved, "clip": clip,
           "file": rel, "from": origin, "inside_project": inside, "size": size, "screen": _screen(referer)}
    with _lock:
        _recent.append(row)
    _log(line(row))
    return row


def line(r: dict) -> str:
    when = time.strftime("%H:%M:%S", time.localtime(r["at"]))
    same = "" if r["resolved"] in (None, r["asked"]) else f" -> project {r['resolved']}"
    clip = f" clip {r['clip']}" if r.get("clip") else ""
    where = "" if r.get("inside_project") in (None, True) else " (OUTSIDE its project folder)"
    size = f", {r['size']} bytes" if r.get("size") is not None else ""
    return (f"{when} {r['kind']}: asked project {r['asked']}{same}{clip}: file {r['file']}{where}{size} "
            f"(from {r['from']}; screen {r['screen']})")


def recent() -> list[dict]:
    with _lock:
        return list(_recent)


def lines() -> list[str]:
    return [line(r) for r in recent()]


def _log(text: str) -> None:
    try:
        from ..ui import console

        console.print(f"Opened: {text}", markup=False)
    except Exception:  # noqa: BLE001 - logging never breaks playback
        pass
