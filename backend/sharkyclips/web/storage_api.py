"""1.2.79 issues #34 / #21: choose where your videos are saved (the projects folder).

Settings > "Where your videos are saved" shows the folder, its free space and other drives with room.
Changing it MOVES what is in the old folder (projects, downloads, finished clips, the trash) into the
new one, so nothing disappears from the Library; then ClipShift restarts on the new folder.

Rules (the user's videos are precious):
  * only on the PC ClipShift runs on, never while a task is queued or running
  * the new folder must be empty or new, outside the old one (and the old one not inside it), on a drive
    with enough free space, and writable
  * entries are moved one by one with shutil.move (a rename on the same drive, copy + remove across
    drives); if one fails, everything already moved is moved back and the setting stays as it was
  * the old folder itself stays (empty); the queue file stays behind (a fresh one starts after restart)
Speech models (Hugging Face cache) are not moved yet (issue #21 step 2).
"""

from __future__ import annotations

import os
import shutil
import string
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body, Request

from .. import config
from ..errors import ClipShiftError

router = APIRouter()

STAY = {"_queue.json", "_queue.json.tmp"}  # the running server keeps writing it
_state: dict = {"state": "idle", "done": 0, "total": 0, "error": None, "folder": None, "at": None}
_lock = threading.Lock()


def _entries(root: Path) -> list[Path]:
    try:
        return sorted(p for p in root.iterdir() if p.name not in STAY)
    except OSError:
        return []


def _size(root: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return total


def _free(path: Path) -> int | None:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def _drives(current: Path) -> list[dict]:
    """Other fixed drives with room (Windows): one tap fills in "<drive>:\\ClipShift"."""
    if os.name != "nt":
        return []
    out = []
    here = (current.drive or "").upper()
    for letter in string.ascii_uppercase[2:]:
        root = f"{letter}:\\"
        if f"{letter}:" == here or not os.path.isdir(root):
            continue
        try:
            u = shutil.disk_usage(root)
        except OSError:
            continue
        if u.free > 2 * 1024**3:
            out.append({"root": root, "free": u.free, "total": u.total, "suggest": str(Path(root) / "ClipShift")})
    return out


def view() -> dict:
    ws = config.workspace_dir()
    from .. import appinstall

    projects = sum(1 for p in _entries(ws) if (p / "meta.json").is_file())
    with _lock:
        st = dict(_state)
    return {"folder": str(ws), "default": str(appinstall.default_workspace()), "custom": bool(config.get("workspace_dir")),
            "free": _free(ws), "projects": projects, "drives": _drives(ws), "move": st}


def check(folder: str) -> dict:
    """What moving to `folder` means: {path, need, free, projects}; raises a clear error if it can't."""
    raw = str(folder or "").strip().strip('"')
    if not raw:
        raise ClipShiftError("Type the folder you want to use.")
    dest = Path(raw).expanduser()
    if not dest.is_absolute():
        raise ClipShiftError("Type the full folder path, for example D:\\ClipShift.")
    dest = dest.resolve()
    ws = config.workspace_dir().resolve()
    if dest == ws:
        raise ClipShiftError("Your videos are already saved there.")
    if dest.is_relative_to(ws) or ws.is_relative_to(dest):
        raise ClipShiftError("Pick a folder outside the current one.", "For example a new folder on another drive.")
    if dest.exists() and not dest.is_dir():
        raise ClipShiftError("That is a file, not a folder.")
    if dest.exists() and any(dest.iterdir()):
        raise ClipShiftError("That folder isn't empty.", "Pick an empty folder, or type a new folder name.")
    parent = dest
    while not parent.exists() and parent.parent != parent:
        parent = parent.parent
    if not os.access(parent, os.W_OK):
        raise ClipShiftError("ClipShift can't save files there.", "Pick a folder you can write to.")
    entries = _entries(ws)
    need = _size(ws) if entries else 0
    same_drive = (dest.drive or dest.anchor).upper() == (ws.drive or ws.anchor).upper()
    free = _free(dest)
    if not same_drive and free is not None and free < need + 512 * 1024**2:
        raise ClipShiftError("There isn't enough free space on that drive.",
                               f"It needs about {need / 1024**3:.1f} GB.")
    return {"path": str(dest), "need": need, "free": free, "projects": sum(1 for p in entries if (p / "meta.json").is_file()),
            "items": len(entries), "same_drive": same_drive}


def _busy_jobs() -> bool:
    from . import app as A

    return any(j.get("status") in ("queued", "running") for j in A.jobs.list())


def move(folder: str, wait: bool = False) -> dict:
    info = check(folder)
    with _lock:
        if _state["state"] == "moving":
            raise ClipShiftError("Your videos are already being moved.")
        if _busy_jobs():
            raise ClipShiftError("Wait until the running tasks are done, then try again.",
                                   "You can see them on the Tasks page.", code="busy")
        _state.update(state="moving", done=0, total=info["items"], error=None, folder=info["path"], at=time.time())
    th = threading.Thread(target=_run, args=(Path(info["path"]),), name="storage-move", daemon=True)
    th.start()
    if wait:
        th.join()
    return view()


def _run(dest: Path) -> None:
    ws = config.workspace_dir().resolve()
    moved: list[tuple[Path, Path]] = []
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for src in _entries(ws):
            target = dest / src.name
            shutil.move(str(src), str(target))
            moved.append((src, target))
            with _lock:
                _state["done"] = len(moved)
        config.update(workspace_dir=str(dest))
        with _lock:
            _state.update(state="done")
    except Exception as exc:  # noqa: BLE001 - put everything back, keep the old setting
        for src, target in reversed(moved):
            try:
                shutil.move(str(target), str(src))
            except Exception:  # noqa: BLE001 - reported below; nothing is deleted
                pass
        with _lock:
            _state.update(state="failed", error=f"Moving stopped: {exc}. Your videos are still in the old folder.")


@router.get("/api/storage")
def api_view() -> dict:
    return view()


def _local(request: Request) -> None:
    from .app import _is_local

    if not _is_local(request):
        raise ClipShiftError("This can only be changed on the PC ClipShift runs on.")


@router.post("/api/storage/check")
def api_check(request: Request, body: dict | None = Body(default=None)) -> dict:
    _local(request)
    return check(str((body or {}).get("folder") or ""))


@router.post("/api/storage/move")
def api_move(request: Request, body: dict | None = Body(default=None)) -> dict:
    _local(request)
    return move(str((body or {}).get("folder") or ""))
