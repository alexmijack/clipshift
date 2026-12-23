"""1.2.95 (#37, #45): the browsers on this PC and the sign-in (cookies) yt-dlp may read from them.

Detection lives in assist.py (BROWSERS / installed() / default_browser(): user and system install
folders, App Paths, StartMenuInternet, the https handler); this module adds what downloads need:

  * cookie_choice(): Settings > Downloads > "Browser sign-in for Kick / Twitch" (config
    "vod_cookies_browser"): "auto" (default) = the default browser, "none", or one browser.
  * cookie_opts(key): yt-dlp's cookiesfrombrowser for that browser (Opera GX = Opera's reader on the
    "Opera GX Stable" folder).
  * readable(key): can yt-dlp read that browser's cookies right now? (Chrome 127+ on Windows often
    can't: app-bound encryption; a running Chrome / Edge also locks its database.) Shown in Settings.

The cookies are read on this PC by yt-dlp and only sent to the site of the link; ClipShift never
stores or uploads them.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from . import assist, config

YTDLP_NAME = {"chrome": "chrome", "edge": "edge", "opera": "opera", "operagx": "opera", "brave": "brave",
              "vivaldi": "vivaldi", "firefox": "firefox"}


def _win_data(key: str) -> Path | None:
    local, roaming = os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")
    sub = {"chrome": (local, "Google/Chrome/User Data"), "edge": (local, "Microsoft/Edge/User Data"),
           "brave": (local, "BraveSoftware/Brave-Browser/User Data"), "vivaldi": (local, "Vivaldi/User Data"),
           "opera": (roaming, "Opera Software/Opera Stable"), "operagx": (roaming, "Opera Software/Opera GX Stable"),
           "firefox": (roaming, "Mozilla/Firefox/Profiles")}.get(key)
    if not sub or not sub[0]:
        return None
    return Path(sub[0]) / sub[1]


def data_dir(key: str) -> Path | None:
    """The browser's own profile folder (where its cookies are), if it exists."""
    if sys.platform == "win32":
        p = _win_data(key)
    elif sys.platform == "darwin":
        sup = Path.home() / "Library/Application Support"
        p = {"chrome": sup / "Google/Chrome", "edge": sup / "Microsoft Edge", "brave": sup / "BraveSoftware/Brave-Browser",
             "vivaldi": sup / "Vivaldi", "opera": sup / "com.operasoftware.Opera",
             "operagx": sup / "com.operasoftware.OperaGX", "firefox": sup / "Firefox/Profiles"}.get(key)
    else:
        cfg = Path.home() / ".config"
        p = {"chrome": cfg / "google-chrome", "edge": cfg / "microsoft-edge", "brave": cfg / "BraveSoftware/Brave-Browser",
             "vivaldi": cfg / "vivaldi", "opera": cfg / "opera", "firefox": Path.home() / ".mozilla/firefox"}.get(key)
    return p if p is not None and p.is_dir() else None


def cookie_order() -> list[str]:
    """Installed browsers that have a profile to read, default browser first."""
    if os.environ.get("SHARKYCLIPS_VOD_COOKIES") == "none":
        return []
    inst = assist.installed()
    keys = [k for k in assist.ORDER if k in inst and data_dir(k)]
    d = assist.default_browser()
    return sorted(keys, key=lambda k: k != d)


def setting() -> str:
    v = str(config.get("vod_cookies_browser") or "auto").strip().lower()
    return v if v in ("auto", "none") or v in assist.BROWSERS else "auto"


def cookie_choice() -> str:
    """The browser whose sign-in a Kick / Twitch download uses first: a key, or "none"."""
    env = os.environ.get("SHARKYCLIPS_VOD_COOKIES", "")
    if env == "none":
        return "none"
    v = env if env in assist.BROWSERS else setting()  # env: checks / tests pick one browser
    if v == "none":
        return "none"
    order = cookie_order()
    if v == "auto":
        return order[0] if order else "none"
    return v if v in order else "none"


def cookie_opts(key: str) -> dict:
    if key not in YTDLP_NAME or not data_dir(key):
        return {}
    if key == "operagx":
        return {"cookiesfrombrowser": ("opera", str(data_dir(key)))}
    return {"cookiesfrombrowser": (YTDLP_NAME[key],)}


_cache: dict[str, tuple[float, bool, str]] = {}


def readable(key: str, max_age: float = 600.0) -> tuple[bool, str]:
    """(can yt-dlp read this browser's cookies, why not). Cached for 10 minutes."""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit[1], hit[2]
    opts = cookie_opts(key)
    if not opts:
        res = (False, "no profile found")
    else:
        try:
            from yt_dlp.cookies import extract_cookies_from_browser

            class _Quiet:
                def debug(self, *a, **k): pass
                def info(self, *a, **k): pass
                def warning(self, *a, **k): pass
                def error(self, *a, **k): pass

            name, *rest = opts["cookiesfrombrowser"]
            jar = extract_cookies_from_browser(name, rest[0] if rest else None, _Quiet())
            res = (True, "") if len(jar) else (False, "no cookies (not signed in anywhere?)")
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
            low = text.lower()
            if "app-bound" in low or "dpapi" in low or "decrypt" in low:
                why = "the browser locks its sign-in (newer Chrome / Edge)"
            elif "copy" in low or "permission" in low or "locked" in low:
                why = "the browser is open and locks its sign-in: close it and try again"
            else:
                why = text[:120]
            res = (False, why)
    _cache[key] = (time.time(), res[0], res[1])
    return res


def view(check: bool = False) -> dict:
    """Settings: every supported browser found here, the default one, the choice, and (when asked) whether
    each one's sign-in can be read."""
    inst = assist.installed()
    d = assist.default_browser()
    items = []
    for k in assist.ORDER:
        if k not in inst:
            continue
        item = {"key": k, "name": assist.BROWSERS[k]["name"], "default": k == d, "profile": bool(data_dir(k))}
        if check:
            ok, why = readable(k)
            item.update(readable=ok, reason=why)
        items.append(item)
    return {"browsers": items, "setting": setting(), "using": cookie_choice(), "default": d}
