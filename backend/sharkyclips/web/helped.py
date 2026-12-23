"""Helped sharing (1.2.116): what happens for a platform SharkyClips can't post to by itself.

Never an empty browser tab: when the clip's file is ready, ONE call copies the text (with the hashtags) to the
clipboard, opens the platform's upload page in the user's own everyday browser (where they are logged in) and
shows the video selected in Explorer. The app then shows two steps: drag the video in, press Ctrl+V.
Without a file or a text nothing opens at all.
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Request

from .. import easy as E, platforms as PF
from ..errors import ClipShiftError
from ..procs import no_window

router = APIRouter()


def copy_text(text: str) -> bool:
    """The text on this computer's clipboard (the page may live in an app window without clipboard rights)."""
    try:
        if os.name == "nt":
            return _copy_windows(text)
        cmd = ["pbcopy"] if sys.platform == "darwin" else ["wl-copy"] if os.environ.get("WAYLAND_DISPLAY") \
            else ["xclip", "-selection", "clipboard"]
        return subprocess.run(cmd, input=text.encode("utf-8"), timeout=5, **no_window()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _copy_windows(text: str) -> bool:
    import ctypes
    from ctypes import wintypes

    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    k.GlobalAlloc.restype, k.GlobalAlloc.argtypes = wintypes.HGLOBAL, (wintypes.UINT, ctypes.c_size_t)
    k.GlobalLock.restype, k.GlobalLock.argtypes = wintypes.LPVOID, (wintypes.HGLOBAL,)
    k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    u.OpenClipboard.argtypes = (wintypes.HWND,)
    u.SetClipboardData.restype, u.SetClipboardData.argtypes = wintypes.HANDLE, (wintypes.UINT, wintypes.HANDLE)
    raw = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    for _ in range(20):  # another program may hold the clipboard for a moment
        if u.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        mem = k.GlobalAlloc(0x0002, len(raw))  # GMEM_MOVEABLE
        at = k.GlobalLock(mem) if mem else None
        if not at:
            return False
        ctypes.memmove(at, raw, len(raw))
        k.GlobalUnlock(mem)
        u.EmptyClipboard()
        if not u.SetClipboardData(13, mem):  # CF_UNICODETEXT; the clipboard owns the memory from here
            k.GlobalFree(mem)
            return False
        return True
    finally:
        u.CloseClipboard()


def open_page(url: str) -> bool:
    if os.environ.get("SHARKYCLIPS_NO_BROWSER"):
        return False
    try:
        return bool(webbrowser.open(url))
    except Exception:  # noqa: BLE001 - the step shows a link to the page
        return False


def page_stalls(url: str, seconds: float = 5.0) -> bool:
    """True when this computer's IPv6 connection starts to load the page but then hangs (the browser prefers IPv6 and
    shows an empty tab), while IPv4 loads it. Only then: no IPv6, no internet or a refusal is not this problem."""
    host = urlsplit(url).hostname or ""

    def load(family: int) -> str:
        end, got = time.monotonic() + seconds, 0
        try:
            at = socket.getaddrinfo(host, 443, family, socket.SOCK_STREAM)[0][4]
        except OSError:
            return "none"
        try:
            with socket.socket(family, socket.SOCK_STREAM) as raw:
                raw.settimeout(2.0)
                raw.connect(at)
                with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as s:
                    s.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\nUser-Agent: Mozilla/5.0\r\n"
                              "Accept: text/html\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n".encode())
                    while got < 4_000_000:
                        s.settimeout(max(0.05, end - time.monotonic()))
                        part = s.recv(65536)
                        if not part:
                            break
                        got += len(part)
                        if time.monotonic() > end:
                            return "hangs"
            return "loads"
        except TimeoutError:
            return "hangs" if got else "none"
        except OSError:
            return "none"

    # it comes and goes, and a page needs many connections: three at once, one that hangs is enough
    with ThreadPoolExecutor(3) as pool:
        six = list(pool.map(load, [socket.AF_INET6] * 3))
    return "hangs" in six and load(socket.AF_INET) == "loads"


def _folder_on_top(folder: str, seconds: float = 8.0) -> None:
    """Windows opens the folder behind the browser (a background program may not take the front). It goes on top,
    small, in the bottom left corner, so the middle of the page (where the video is dropped) stays free; once more when
    the page has loaded and the browser came up again. Never the focus."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.WinDLL("user32", use_last_error=True)
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows.argtypes = (proc, wintypes.LPARAM)
    u.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, *([ctypes.c_int] * 4), wintypes.UINT)
    found: list = []

    def look(hwnd, _):
        cls, title = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(400)
        u.GetClassNameW(hwnd, cls, 64)
        u.GetWindowTextW(hwnd, title, 400)
        if cls.value == "CabinetWClass" and title.value.startswith(folder) and u.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    end, times = time.time() + seconds, 0
    while time.time() < end and times < 2:
        found.clear()
        u.EnumWindows(proc(look), 0)
        if found:
            area = wintypes.RECT()
            u.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)  # the screen without the taskbar
            w, h = int((area.right - area.left) * 0.38), int((area.bottom - area.top) * 0.45)
            keep = 0x0010 | (0x0001 | 0x0002 if times else 0)  # no focus; the second time no size, no move either
            for after in (-1, -2):  # HWND_TOPMOST, then HWND_NOTOPMOST: on top now, not for ever
                u.SetWindowPos(found[0], after, area.left, area.bottom - h, w, h, keep)
            times += 1
            time.sleep(3.0)
        else:
            time.sleep(0.3)


def help_out(file: Path, text: str, page: str) -> dict:
    """Clipboard, page, then Explorer on top of it (so the video can be dragged over)."""
    log = os.environ.get("SHARKYCLIPS_HELP_LOG")
    if log:  # tests: written down instead of done on this computer
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"page": page, "file": str(file), "file_there": file.is_file(), "text": text}) + "\n")
        return {"copied": True, "opened": True, "shown": True, "stalls": False}
    stalls: list[bool] = []
    look = threading.Thread(target=lambda: stalls.append(page_stalls(page)), daemon=True, name="sharkyclips-page")
    look.start()
    copied = copy_text(text)
    opened = open_page(page)
    if opened:
        time.sleep(1.0)
    shown = bool(E.reveal_file(file))
    if shown and os.name == "nt":
        threading.Thread(target=_folder_on_top, args=(file.parent.name,), daemon=True, name="sharkyclips-folder").start()
    look.join(11.0)
    return {"copied": copied, "opened": opened, "shown": shown, "stalls": bool(stalls and stalls[0])}


@router.post("/api/publish/{project_id}/{cid}/help/{platform}")
def api_help(project_id: str, cid: str, platform: str, request: Request) -> dict:
    from . import multipost as M

    if not M._app()._is_local(request):
        raise ClipShiftError("Do this step on the computer running SharkyClips.")
    if platform not in M.SOCIAL:
        raise ClipShiftError("Unknown platform.")
    project = M._project(project_id)
    h = M.handoff(project, cid, [platform])["platforms"][platform]
    if h["status"] != "ready" or not h.get("file") or not Path(h["file"]).is_file():
        raise ClipShiftError("The video for this platform isn't ready yet.", "Press Retry to make it again.")
    out = help_out(Path(h["file"]), h["caption"] or "", PF.UPLOAD_PAGE[platform])
    PF.record(project, cid, platform, helped_at=time.time())
    return {**out, "file": h["file"], "page": PF.UPLOAD_PAGE[platform], "caption": h["caption"]}
