"""YouTube link import settings (1.2.78), see ytdlp_tool.py.

  GET  /api/import/youtube               {browser, file, browsers, tool_version}
  PUT  /api/import/youtube               {browser: "" | "firefox" | ..., file: "" | "C:/path/cookies.txt"}
  POST /api/import/youtube/update-tool   install the newest download tool (yt-dlp) and reload it
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request

from .. import config, ytdlp_tool
from ..errors import ClipShiftError

router = APIRouter()


def _app():
    from . import app as appmod  # lazy: app.py imports this module

    return appmod


def _view() -> dict:
    c = ytdlp_tool.cookie_choice()
    return {**c, "browsers": list(ytdlp_tool.BROWSERS), "tool_version": ytdlp_tool.version()}


@router.get("/api/import/youtube")
def api_get() -> dict:
    return _view()


@router.put("/api/import/youtube")
def api_put(body: dict, request: Request) -> dict:
    body = body or {}
    changes: dict = {}
    if "browser" in body:
        b = str(body.get("browser") or "").strip().lower()
        if b and b not in ytdlp_tool.BROWSERS:
            raise ClipShiftError(f"Unknown browser '{b}'.", f"Use one of: {', '.join(ytdlp_tool.BROWSERS)}")
        changes["ytdlp_cookies_browser"] = b
    if "file" in body:
        f = str(body.get("file") or "").strip().strip('"')
        if f:
            if not _app()._is_local(request):
                raise ClipShiftError("A cookies file can only be chosen on the computer running ClipShift.")
            p = Path(f).expanduser()
            if not p.is_file() or p.stat().st_size > 5_000_000:
                raise ClipShiftError("That cookies file wasn't found.", "Export it from your browser as cookies.txt.")
            head = p.read_text(encoding="utf-8", errors="replace")[:4000]
            if "youtube.com" not in head and "# Netscape HTTP Cookie File" not in head and "# HTTP Cookie File" not in head:
                raise ClipShiftError("That doesn't look like a cookies.txt file.",
                                       "It must be in the Netscape format (what \"Get cookies.txt\" exports).")
            f = str(p.resolve())
        changes["ytdlp_cookies_file"] = f
    if changes:
        config.update(**changes)
    return _view()


@router.post("/api/import/youtube/update-tool")
def api_update_tool() -> dict:
    A = _app()
    if any(j.get("kind") == "import" and j.get("status") == "running" for j in A.jobs.list()):
        raise ClipShiftError("A video is downloading right now.", "Update the download tool after it finishes.")
    res = ytdlp_tool.update()
    return {**_view(), **res}


# ------------------------------------------------- 1.2.95 (#37): Kick / Twitch browser sign-in


@router.get("/api/import/vod")
def api_vod_get(check: bool = False) -> dict:
    """The supported browsers found on this PC, the default one, the choice ("auto" / "none" / a browser)
    and (check=true) whether each one's sign-in can be read right now."""
    from .. import browsers

    return browsers.view(check=check)


@router.put("/api/import/vod")
def api_vod_put(body: dict) -> dict:
    from .. import assist, browsers

    b = str((body or {}).get("browser") or "auto").strip().lower()
    if b not in ("auto", "none") and b not in assist.BROWSERS:
        raise ClipShiftError(f"Unknown browser '{b}'.", "Use auto, none or one of the browsers found on this PC.")
    config.update(vod_cookies_browser=b)
    return browsers.view()
