"""1.2.78: YouTube link imports that never fail silently.

YouTube changes often, and two kinds of failure look alike to a user ("the link doesn't work"):

  * the bot check ("Sign in to confirm you're not a bot", HTTP 429, PO token): YouTube wants a
    signed-in visitor from this connection. Fix: let yt-dlp read the sign-in cookies of the user's
    own browser (config "ytdlp_cookies_browser": firefox / chrome / edge / brave / opera / vivaldi
    / chromium, or "ytdlp_cookies_file": a cookies.txt), or download the video and drop the file in.
    The cookies are read on this PC by yt-dlp and only sent to YouTube; ClipShift never stores
    or uploads them. Only YouTube links use them.
  * an outdated download tool (YouTube's player changed: "n challenge" / signature failed,
    "Requested format is not available", HTTP 403 on the media): a newer yt-dlp fixes it.
    `update()` installs the newest one into the app's own Python and reloads it (no restart).

Everything else keeps its own message (login-only videos, Kick, generic errors). Every error
carries a `code` so the import screen can offer the matching button.
"""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
from pathlib import Path

from . import config
from .errors import ClipShiftError

BROWSERS = ("firefox", "chrome", "edge", "brave", "opera", "vivaldi", "chromium")

BOT_MARKERS = ("not a bot", "confirm you’re not a bot", "confirm you're not a bot", "sign in to confirm",
               "http error 429", "too many requests", "po token", "potoken")
TOOL_MARKERS = ("requested format is not available", "n challenge", "nsig extraction failed",
                "signature extraction failed", "unable to extract player", "http error 403",
                "only images are available", "challenge solving failed")
COOKIE_MARKERS = ("cookie database", "cookies database", "failed to decrypt", "dpapi", "could not find",
                  "unsupported browser", "cookies from browser", "app-bound", "permission denied")
LOGIN_MARKERS = ("your age", "age-restricted", "age restricted", "private video", "members-only", "members only",
                 "join this channel", "subscriber", "log in", "login required")


def is_youtube(url: str) -> bool:
    return bool(re.match(r"https?://([\w-]+\.)*(youtube\.com|youtu\.be|youtube-nocookie\.com)(/|$)", url.strip(), re.I))


def cookie_choice() -> dict:
    """What the user picked in Settings: {"browser": "firefox" | "", "file": "path" | ""}."""
    b = str(config.get("ytdlp_cookies_browser") or "").strip().lower()
    f = str(config.get("ytdlp_cookies_file") or "").strip()
    return {"browser": b if b in BROWSERS else "", "file": f}


def cookie_opts(url: str) -> dict:
    """yt-dlp options that use the user's sign-in for a YouTube link ({} for every other site / when off)."""
    if not is_youtube(url):
        return {}
    c = cookie_choice()
    if c["file"] and Path(c["file"]).expanduser().is_file():
        return {"cookiefile": str(Path(c["file"]).expanduser())}
    if c["browser"]:
        return {"cookiesfrombrowser": (c["browser"],)}
    return {}


def _has(text: str, markers: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(m in low for m in markers)


def classify(exc_text: str, url: str, used_cookies: bool) -> ClipShiftError | None:
    """The clear error for a YouTube failure, or None (not a YouTube-specific case)."""
    if not is_youtube(url):
        return None
    text = exc_text.replace("ERROR:", "").strip()
    first = re.split(r"\. Use --cookies|\. See +https?://", text)[0][:240]
    drop = "Or download the video yourself and drop the file into ClipShift."
    if used_cookies and _has(text, COOKIE_MARKERS):
        who = cookie_choice()["browser"] or "cookies.txt"
        return ClipShiftError(
            f"ClipShift couldn't read the YouTube sign-in from {who.title() if who != 'cookies.txt' else who}.",
            "Close that browser completely and try again (Chrome and Edge lock their sign-in while they run, "
            "and newer versions may block it: Firefox works best). " + drop,
            code="yt_cookies_failed")
    if _has(text, BOT_MARKERS) and not _has(text, LOGIN_MARKERS):  # "Sign in to confirm your age" = login
        if used_cookies:
            return ClipShiftError(
                "YouTube still asks to confirm you're not a bot, even with your browser's sign-in.",
                "Open YouTube in that browser, make sure you're signed in and can play the video, then try again. "
                + drop, code="yt_bot_check")
        return ClipShiftError(
            "YouTube asks to confirm you're not a bot, so it blocks the download from this connection.",
            "Fix: let ClipShift use the YouTube sign-in of your own browser (Settings, \"YouTube links\"). "
            + drop, code="yt_bot_check")
    if _has(text, LOGIN_MARKERS):
        return ClipShiftError(
            f"This video needs a signed-in account (age-restricted, private or members-only): {first}",
            "Use your browser's YouTube sign-in (Settings, \"YouTube links\"). " + drop, code="login_required")
    if _has(text, TOOL_MARKERS):
        return ClipShiftError(
            "YouTube changed something, and ClipShift' download tool can't read this video any more.",
            "Fix: update the download tool (one click, about a minute), then import the link again. " + drop,
            code="yt_tool_outdated")
    return None


# --------------------------------------------------------------------------- update yt-dlp


def version() -> str | None:
    try:
        from importlib.metadata import version as v

        return v("yt-dlp")
    except Exception:  # noqa: BLE001
        return None


def _reload() -> None:
    """Forget the loaded yt-dlp so the next import uses the new files (pure Python: no restart)."""
    for name in [m for m in sys.modules if m == "yt_dlp" or m.startswith(("yt_dlp.", "yt_dlp_ejs"))]:
        sys.modules.pop(name, None)
    importlib.invalidate_caches()


def update(timeout: float = 300.0, extras: str = "default,curl-cffi") -> dict:
    """pip-install the newest yt-dlp (+ its YouTube challenge solver, + curl_cffi for impersonation)
    into the app's own Python."""
    from . import procs

    before = version()
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", "--disable-pip-version-check",
           f"yt-dlp[{extras}]"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **procs.no_window())
    except subprocess.TimeoutExpired:
        raise ClipShiftError("Updating the download tool took too long.",
                               "Check the internet connection and try again.") from None
    if res.returncode != 0:
        tail = (res.stderr or res.stdout or "").strip().splitlines()[-1:] or [""]
        raise ClipShiftError("The download tool couldn't be updated.", f"pip said: {tail[0][:300]}")
    _reload()
    after = version()
    return {"before": before, "after": after, "changed": before != after}


# --------------------------------------------------------------------------- 1.2.95: quiet update on start


def auto_update(busy=lambda: False, now: float | None = None) -> dict | None:
    """Once a day, on server start: the newest yt-dlp (+ curl_cffi for impersonation, which Kick wants),
    quietly, never while a download runs. Sites change often; an old yt-dlp was one cause of #37."""
    import os
    import time

    from .ui import console

    if os.environ.get("SHARKYCLIPS_YTDLP_AUTOUPDATE") == "0" or busy():
        return None
    t = now if now is not None else time.time()
    try:
        last = float(config.get("ytdlp_checked_at") or 0)
    except (TypeError, ValueError):
        last = 0.0
    if t - last < 24 * 3600:
        return None
    config.update(ytdlp_checked_at=t)
    try:
        res = update(extras="default,curl-cffi")
    except Exception as exc:  # noqa: BLE001 - offline / no pip: the old one keeps working
        console.print(f"[dim]Download tool: no update ({str(exc)[:120]})[/]")
        return None
    console.print(f"Download tool (yt-dlp): {res['before']} -> {res['after']}" if res["changed"]
                  else f"Download tool (yt-dlp) is current: {res['after']}")
    return res
