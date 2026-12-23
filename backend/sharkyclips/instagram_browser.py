"""Instagram (Reels) in a browser (1.2.117): automatic Instagram posts without Meta's API.

Meta restricted the account for automation (platforms.META_AUTOMATION is off), so the automatic
Instagram post goes the way the TikTok one does (tiktok_browser.py): ClipShift drives instagram.com
in its own browser profile, the way you would post by hand:

  profile   <settings>/browser/instagram-profile: a separate Chrome / Edge / Chromium profile just
            for ClipShift (never your own browser profile). You log in yourself once ("Log in to
            Instagram"); ClipShift keeps only that browser profile (its cookies), never your password.
  login     your INSTALLED Google Chrome, started as a plain program on that profile with the
            Instagram login page: no remote debugging, no automation attached (the same care as the
            TikTok login, 1.2.43). Once you close that window, ClipShift opens the profile with the
            automation (off the screen) and checks that Instagram knows you.
  window    always a real (headed) window, moved off the screen while it posts; one browser at a
            time on the profile (a lock), so two Instagram posts never run at once
  flow      the "New post" dialog: Create -> Post -> the video file -> "Video posts are now shared
            as reels" (OK) -> crop "Original" -> Next -> Next -> the caption typed -> Share.
            Instagram has no planner for organic Reels on the web, so a planned time is kept by
            ClipShift and the post goes out at that time (the publish loop); in_window() is always
            False for this module.
  pacing    a pause of 1-3 s between steps, typing with real key presses
  stop      a CAPTCHA, a verification, a login wall or a screen it doesn't know: it stops at once
            (never tries to solve anything), takes a screenshot, tells you (tray + Telegram) and
            the clip falls back to the semi-automatic flow (file + caption ready, you post it)

Instagram has no data-e2e attributes, so the buttons are found by their words / aria-labels in the
11 UI languages ClipShift speaks (the same word lists as assist_ext/instagram.js). Tests run the
same steps against a local fake Instagram page (backend/tests/fake_instagram.py).

NOTE: automatic posting through the website is a test feature and Meta may restrict the account
for it. It never bypasses a CAPTCHA / login wall: it stops and falls back to by hand.
"""

from __future__ import annotations

import json
import os
import random
import re
import shutil
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import psutil

from . import config, procs
from .errors import ClipShiftError
from .project import write_json_atomic

BLOCK_COOLDOWN_S = 6 * 3600  # after a CAPTCHA / verification: no automatic posts for a while
UPLOAD_TIMEOUT_S = 15 * 60
DIALOG_TIMEOUT_S = 60  # the steps of the "New post" dialog (upload / crop / edit can take a while)
LOGIN_TIMEOUT_S = 30 * 60  # waiting for you to close the login window
LOGIN_OPEN_S = 25  # the Chrome window must show up within this
LOCK_FILES = ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile")
CHANNELS = ("chrome", "msedge", "chromium")
NO_AUTOMATION_FLAG = ["--enable-automation"]  # Playwright's default "controlled by automated software" flag
WINDOW = (1280, 900)

# The button words in the 11 UI languages ClipShift speaks (assist_ext/instagram.js has the same
# lists; the browser automation never clicks anything but these).
WORDS = {
    "create": r"^(new post|create|yeni g\u00f6nderi|olu\u015ftur|neuer beitrag|erstellen|\u00faj bejegyz\u00e9s|l\u00e9trehoz\u00e1s|\u043d\u043e\u0432\u0430\u044f \u043f\u0443\u0431\u043b\u0438\u043a\u0430\u0446\u0438\u044f|\u0441\u043e\u0437\u0434\u0430\u0442\u044c|\u0645\u0646\u0634\u0648\u0631 \u062c\u062f\u064a\u062f|\u0625\u0646\u0634\u0627\u0621|\u65b0\u5e16\u5b50|\u521b\u5efa|nueva publicaci\u00f3n|crear|nova publica\u00e7\u00e3o|criar|nouvelle publication|cr\u00e9er|\u65b0\u898f\u6295\u7a3f|\u4f5c\u6210)$",
    "post": r"^(post|g\u00f6nderi|beitrag|bejegyz\u00e9s|\u043f\u0443\u0431\u043b\u0438\u043a\u0430\u0446\u0438\u044f|\u0645\u0646\u0634\u0648\u0631|\u5e16\u5b50|publicaci\u00f3n|publica\u00e7\u00e3o|publication|\u6295\u7a3f)$",
    "next": r"^(next|ileri|weiter|tov\u00e1bb|\u0434\u0430\u043b\u0435\u0435|\u0627\u0644\u062a\u0627\u0644\u064a|\u4e0b\u4e00\u6b65|siguiente|avan\u00e7ar|suivant|\u6b21\u3078)$",
    "ok": r"^(ok|tamam|okay|rendben|\u043e\u043a|\u062d\u0633\u0646\u0627\u064b|\u0645\u0648\u0627\u0641\u0642|\u597d|\u786e\u5b9a|aceptar|entendi|d'accord|ok\s*!)$",
    "share": r"^(share|payla\u015f|teilen|megoszt\u00e1s|\u043f\u043e\u0434\u0435\u043b\u0438\u0442\u044c\u0441\u044f|\u0645\u0634\u0627\u0631\u0643\u0629|\u5206\u4eab|compartir|compartilhar|partager|\u30b7\u30a7\u30a2)$",
    "crop": r"(select crop|crop|k\u0131rp|zuschneiden|v\u00e1g\u00e1s|\u043e\u0431\u0440\u0435\u0437|\u0627\u0642\u062a\u0635\u0627\u0635|\u88c1\u526a|recortar|rogner|\u5207\u308a\u53d6\u308c)",
    "original": r"^(original|orijinal|eredeti|\u043e\u0440\u0438\u0433\u0438\u043d\u0430\u043b|\u0627\u0644\u0623\u0635\u0644\u064a\u0629|\u539f\u59cb|\u30aa\u30ea\u30b8\u30ca\u30eb)$",
}
SHARED = re.compile(r"(shared|payla\u015f\u0131ld\u0131|geteilt|megosztva|\u043e\u043f\u0443\u0431\u043b\u0438\u043a\u043e\u0432\u0430\u043d|\u062a\u0645\u062a \u0645\u0634\u0627\u0631\u0643\u0629|\u5df2\u5206\u4eab|compartid|partag\u00e9|\u30b7\u30a7\u30a2\u3055\u308c\u307e\u3057\u305f)", re.I)
SHARED_DIALOG = re.compile(r"(reel|post|g\u00f6nderi|beitrag|bejegyz\u00e9s|\u043f\u0443\u0431\u043b\u0438\u043a\u0430\u0446\u0438\u044f|\u0645\u0646\u0634\u0648\u0631|\u5e16\u5b50|publicaci\u00f3n|publica\u00e7\u00e3o|publication|\u6295\u7a3f)", re.I)

_lock = threading.RLock()  # one browser on the profile at a time: posts, checks, the login window
_login = {"thread": None, "cancel": threading.Event(), "state": "idle", "error": None, "started_at": None,
          "reset": None}
_on_login: list[Callable[[dict], None]] = []


class Blocked(ClipShiftError):
    """The automation stopped on purpose. reason: captcha | verify | login | unknown | ui_changed |
    upload_failed | no_browser | in_use | error. submitted: the Share button was already pressed
    (never post again: look the post up instead)."""

    def __init__(self, reason: str, message: str, hint: str | None = None, shot: str | None = None,
                 submitted: bool = False, step: str | None = None):
        super().__init__(message, hint)
        self.reason, self.shot, self.submitted, self.step = reason, shot, submitted, step
        self.kind, self.code, self.platform = "blocked", reason, "reels"


class ScheduleUnavailable(ClipShiftError):
    """Not used by this module (Instagram's web has no planner for organic Reels: ClipShift keeps
    the plan and posts at the planned time), but the caller (multipost's browser lane) catches it
    like the TikTok one."""


# ===================================================================== places + settings


def base_url() -> str:
    return (os.environ.get("SHARKYCLIPS_IG_WEB") or "https://www.instagram.com").rstrip("/")


def _fake() -> bool:
    return bool(os.environ.get("SHARKYCLIPS_IG_WEB"))


def home_url() -> str:
    return base_url() + ("/fakeig/" if _fake() else "/")


def login_url() -> str:
    return base_url() + ("/fakeig/accounts/login" if _fake() else "/accounts/login")


def current_user_url() -> str:
    return base_url() + ("/fakeig/accounts/current_user/?pretty=1" if _fake() else "/accounts/current_user/?pretty=1")


def profile_url(username: str | None = None) -> str:
    username = username or _load().get("username")
    if not username:
        return home_url()
    return base_url() + (f"/fakeig/{username}" if _fake() else f"/{username}")


def root() -> Path:
    return config.config_dir() / "browser"


def profile_dir() -> Path:
    return root() / "instagram-profile"


def _state_path() -> Path:
    return root() / "instagram.json"


def _load() -> dict:
    try:
        d = json.loads(_state_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(**changes) -> dict:
    with _lock:
        d = {**_load(), **changes}
        root().mkdir(parents=True, exist_ok=True)
        write_json_atomic(_state_path(), d)
        return d


def available() -> tuple[bool, str | None]:
    try:
        import playwright.sync_api  # noqa: F401
    except Exception:  # noqa: BLE001
        return False, "playwright_missing"
    return True, None


def blocked() -> dict | None:
    b = _load().get("blocked")
    if isinstance(b, dict) and time.time() - float(b.get("at") or 0) < BLOCK_COOLDOWN_S:
        return b
    return None


def logged_in() -> bool:
    d = _load()
    return bool(d.get("logged_in")) and profile_dir().is_dir()


def ready() -> bool:
    """Automatic posting can run now: Playwright is there, logged in, not stopped by a CAPTCHA."""
    return available()[0] and logged_in() and blocked() is None


def in_window(when: datetime | None, now: datetime | None = None) -> bool:
    """Instagram's web has no planner for organic Reels: a planned time is never handed to the
    site, ClipShift's publish loop posts it at that time (multipost's browser lane)."""
    return False


def status() -> dict:
    d = _load()
    ok, why = available()
    b = blocked()
    if not d.get("login_at"):
        pill = "not_connected"
    elif not d.get("logged_in"):
        pill = "signed_out"
    elif b or not ok:
        pill = "attention"
    else:
        pill = "ok"
    return {"available": ok, "missing": why, "logged_in": bool(d.get("logged_in")), "username": d.get("username"),
            "login_at": d.get("login_at"), "checked_at": d.get("checked_at"), "pill": pill, "blocked": b,
            "login": {"state": _login["state"], "error": _login["error"], "started_at": _login["started_at"],
                      "reset": _login["reset"]},
            "channel": d.get("channel"), "busy": _is_busy(),
            "profile": profile_dir().is_dir(), "last_error": d.get("last_error")}


def _is_busy() -> bool:
    got = _lock.acquire(blocking=False)
    if got:
        _lock.release()
    return not got


def clear_block() -> dict:
    _save(blocked=None)
    return status()


def note_block(reason: str, message: str, shot: str | None = None) -> None:
    if reason in ("captcha", "verify", "login", "unknown"):
        _save(blocked={"reason": reason, "message": message, "shot": shot, "at": time.time()},
              **({"logged_in": False} if reason == "login" else {}))


def logout() -> dict:
    """Forget the Instagram login: the browser profile is removed (cookies and all)."""
    with _lock:
        _close_profile_browser()
        shutil.rmtree(profile_dir(), ignore_errors=True)
        _save(logged_in=False, username=None, login_at=None, checked_at=time.time(), blocked=None, channel=None)
    return status()


def on_login(fn: Callable[[dict], None]) -> None:
    if fn not in _on_login:
        _on_login.append(fn)


# ===================================================================== pacing


def _range(env: str, default: tuple[float, float]) -> tuple[float, float]:
    raw = os.environ.get(env)
    if raw:
        try:
            a, b = (float(x) for x in raw.split(","))
            return min(a, b), max(a, b)
        except ValueError:
            pass
    return default


def pause(scale: float = 1.0) -> None:
    """A human-like pause between steps: 1-3 s (SHARKYCLIPS_IG_PACE="lo,hi" for tests)."""
    lo, hi = _range("SHARKYCLIPS_IG_PACE", (1.0, 3.0))
    time.sleep(random.uniform(lo, hi) * scale)


def _key_delay() -> float:
    lo, hi = _range("SHARKYCLIPS_IG_TYPE_MS", (35.0, 90.0))
    return random.uniform(lo, hi)


def _scale_timeout(seconds: float) -> float:
    try:
        return seconds * float(os.environ.get("SHARKYCLIPS_IG_TIMEOUT_SCALE") or 1)
    except ValueError:
        return seconds


# ===================================================================== the profile folder


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path.strip().strip('"')))


def _profile_pids() -> list[int]:
    """Browser processes that have the ClipShift Instagram profile open now (the login window, a
    post): their command line holds --user-data-dir=<profile>."""
    want = _norm(str(profile_dir()))
    out = []
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            args = proc.info.get("cmdline") or []
        except (psutil.Error, OSError):
            continue
        for a in args:
            if isinstance(a, str) and a.startswith("--user-data-dir=") and _norm(a.split("=", 1)[1]) == want:
                out.append(proc.pid)
                break
    return out


def _close_profile_browser() -> int:
    """Close a browser still running on the profile (Cancel / Log out). Returns how many processes."""
    pids = _profile_pids()
    procs_ = []
    for pid in pids:
        try:
            procs_.append(psutil.Process(pid))
        except psutil.Error:
            pass
    for pr in procs_:
        try:
            pr.terminate()
        except psutil.Error:
            pass
    psutil.wait_procs(procs_, timeout=5)
    return len(procs_)


def _profile_automation_pids(since: float = 0.0) -> list[int]:
    """Processes on the ClipShift Instagram profile that belong to a Playwright automation session:
    next to --user-data-dir=<profile> their command line carries --remote-debugging-pipe (a plain
    login window started by procs.launch_app has neither). 'since': a timestamp - processes created
    at or after it belong to this server run and are not orphans of a previous one."""
    want = _norm(str(profile_dir()))
    out = []
    for proc in psutil.process_iter(["pid", "cmdline", "create_time"]):
        try:
            args = proc.info.get("cmdline") or []
            if not any(isinstance(a, str) and a.startswith("--user-data-dir=")
                       and _norm(a.split("=", 1)[1]) == want for a in args):
                continue
            if not any(isinstance(a, str) and a.startswith("--remote-debugging-pipe") for a in args):
                continue
            if since and proc.info.get("create_time", 0) >= since:
                continue  # this server run opened it: not an orphan
            out.append(proc.info["pid"])
        except (psutil.Error, OSError):
            continue
    return out


def close_orphan_automation(since: float = 0.0) -> int:
    """Close the Instagram browser a previous server run left behind (at start). A restart or a
    crash orphans the automation session: its Chrome processes keep the profile open, so every
    later post / check is refused with 'in_use' although no window is on screen. A plain login
    window (no --remote-debugging-pipe) is the user's and is left alone - the login flow waits for
    it. 'since': a timestamp, processes created before it are from the last run. How many
    processes."""
    if not _profile_pids():
        return 0
    if not _profile_automation_pids(since):
        return 0
    return _close_profile_browser()


def _json_ok(path: Path) -> bool:
    """A browser state file is fine when it is missing (not written yet) or valid JSON."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        json.loads(raw)
        return True
    except ValueError:
        return False


def _clear_locks(prof: Path) -> list[str]:
    """Lock files a crashed / killed browser left behind (only called when no browser has the
    profile open: then they are stale and make the next start fail or hand off)."""
    removed = []
    for name in LOCK_FILES:
        f = prof / name
        if f.exists() or f.is_symlink():
            try:
                f.unlink()
                removed.append(name)
            except OSError:
                pass
    return removed


def _writable(prof: Path) -> None:
    probe = prof / ".sharkyclips-write-test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise Blocked("no_browser", "ClipShift can't write to its Instagram browser folder.",
                      f"{prof}: {exc}") from exc


def prepare_profile(for_login: bool = False) -> dict:
    """Make the profile folder ready for a browser: there and writable, no stale lock files. For
    the login also a fresh start when the folder is corrupted (unreadable Local State /
    Preferences). Does nothing while a browser has the profile open."""
    prof = profile_dir()
    report: dict = {"reset": None, "removed_locks": [], "in_use": False}
    if _profile_pids():
        report["in_use"] = True
        return report
    if for_login and prof.exists():
        if not (_json_ok(prof / "Local State") and _json_ok(prof / "Default" / "Preferences")):
            shutil.rmtree(prof, ignore_errors=True)
            if prof.exists():
                raise Blocked("no_browser", "ClipShift couldn't clear its old Instagram browser folder.",
                              f"Close every Chrome window, then try again ({prof}).")
            _save(channel=None, logged_in=False)
            report["reset"] = "corrupted"
    prof.mkdir(parents=True, exist_ok=True)
    report["removed_locks"] = _clear_locks(prof)
    _writable(prof)
    return report


def _installed() -> list[tuple[str, str]]:
    """(channel, executable) of the installed Google Chrome, then Microsoft Edge."""
    found: list[tuple[str, str]] = []
    names = {"chrome": ("Google", "Chrome", "chrome.exe"), "msedge": ("Microsoft", "Edge", "msedge.exe")}
    for ch, (vendor, app, exe) in names.items():
        cands: list[str] = []
        if sys.platform == "win32":
            try:
                import winreg

                for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                    try:
                        with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                            cands.append(str(winreg.QueryValue(k, None)))
                    except OSError:
                        pass
            except ImportError:
                pass
            for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
                base = os.environ.get(env)
                if base:
                    cands.append(str(Path(base) / vendor / app / "Application" / exe))
        elif sys.platform == "darwin":
            bundle = "Google Chrome" if ch == "chrome" else "Microsoft Edge"
            for base in ("/Applications", str(Path.home() / "Applications")):
                cands.append(f"{base}/{bundle}.app/Contents/MacOS/{bundle}")
        else:
            for name in (("google-chrome-stable", "google-chrome") if ch == "chrome"
                         else ("microsoft-edge-stable", "microsoft-edge")):
                w = shutil.which(name)
                if w:
                    cands.append(w)
        for c in cands:
            c = c.strip().strip('"')
            if c and Path(c).is_file():
                found.append((ch, c))
                break
    return found


def find_browser() -> tuple[str | None, list[str]] | None:
    """(channel, command) for the plain login window: the installed Google Chrome (Edge when there
    is no Chrome). SHARKYCLIPS_IG_LOGIN_CMD (a JSON list, tests only) replaces it."""
    raw = os.environ.get("SHARKYCLIPS_IG_LOGIN_CMD")
    if raw:
        return None, [str(x) for x in json.loads(raw)]
    want = str(config.get("instagram_browser") or "auto")
    got = _installed()
    got.sort(key=lambda x: 0 if x[0] == want else 1)
    return (got[0][0], [got[0][1]]) if got else None


# ===================================================================== the browser


def _headless() -> bool:
    return os.environ.get("SHARKYCLIPS_IG_HEADLESS") == "1"  # tests / CI only: posting is always headed


class _Session:
    """One persistent-profile browser (context manager). visible: on screen (the login window);
    else moved off the screen while it works."""

    def __init__(self, visible: bool = False):
        self.visible = visible
        self.pw = None
        self.ctx = None
        self.page = None
        self.channel = None

    def __enter__(self) -> "_Session":
        ok, _ = available()
        if not ok:
            raise Blocked("no_browser", "Automatic Instagram posting needs Playwright.",
                          "Run `python cli.py doctor` (or pip install playwright), then try again.")
        from playwright.sync_api import sync_playwright

        prep = prepare_profile()
        if prep["in_use"]:
            raise Blocked("in_use", "The Instagram login window is still open.",
                          "Close the Chrome window with Instagram, then try again.")
        self.pw = sync_playwright().start()
        w, h = WINDOW
        args = [f"--window-size={w},{h}", "--no-first-run", "--no-default-browser-check"]
        if not self.visible:
            args.append("--window-position=-32000,-32000")  # off the screen (still a real window)
        pinned = _load().get("channel")
        order = [pinned] if pinned else []
        want = os.environ.get("SHARKYCLIPS_IG_CHANNEL") or str(config.get("instagram_browser") or "auto")
        order += [want] if want in CHANNELS else []
        order += [c for c in CHANNELS if c not in order]
        errors = []
        for ch in order:
            try:
                kw = {"channel": ch} if ch != "chromium" else {}
                self.ctx = self.pw.chromium.launch_persistent_context(
                    str(profile_dir()), headless=_headless(), args=args, no_viewport=True,
                    accept_downloads=False, ignore_default_args=NO_AUTOMATION_FLAG, **kw)
                self.channel = ch
                break
            except Exception as exc:  # noqa: BLE001 - that browser isn't installed: the next one
                errors.append(f"{ch}: {str(exc).splitlines()[0][:120]}")
                if pinned and ch == pinned:
                    continue
        if self.ctx is None:
            self.pw.stop()
            raise Blocked("no_browser", "No browser for Instagram was found.",
                          "Install Google Chrome or Microsoft Edge (or run `playwright install chromium`). "
                          + " / ".join(errors)[:300])
        if not pinned:
            _save(channel=self.channel)  # cookies of one browser can't be read by another
        self.ctx.set_default_timeout(_scale_timeout(30_000))
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        return self

    def __exit__(self, *exc) -> None:
        try:
            if self.ctx is not None:
                self.ctx.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.pw is not None:
                self.pw.stop()
        except Exception:  # noqa: BLE001
            pass

    def session_cookie(self) -> bool:
        try:
            for c in self.ctx.cookies(base_url()):
                if c.get("name") in ("sessionid", "ig_session") and c.get("value"):
                    return True
        except Exception:  # noqa: BLE001
            pass
        return False


GUARD_JS = r"""() => {
  const vis = (el) => { if (!el) return false; const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 4 && r.height > 4 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
  const any = (sel) => Array.from(document.querySelectorAll(sel)).some(vis);
  if (location.pathname.startsWith('/challenge') || location.pathname.startsWith('/auth_platform')) return 'login';
  if (any('iframe[src*="captcha" i], [id*="captcha" i], [class*="captcha" i]')) return 'captcha';
  if (any('input[name="username"]')) return 'login';
  if (any('[class*="verify-bar" i], [class*="verification-code" i]')) return 'verify';
  return '';
}"""

USERNAME_JS = r"""async (url) => {
  try { const r = await fetch(url, {credentials: 'include'}); const j = await r.json();
        const u = (j && j.user) || j || {}; const n = u.username || (j && j.username);
        if (n) return String(n); } catch (e) {}
  const known = /^(reels|reel|p|tv|explore|accounts|direct|about|help|privacy|terms|login|challenge|emails|graphql|api|static|web|stories|tags|location|s|sharer|share|emails|two_factor|reset|password)$/i;
  for (const a of document.querySelectorAll('a[href]')) {
    const m = (a.getAttribute('href') || '').replace(/^https?:\/\/[^/]+/, '').match(/^\/?([^\/\?#]+)\/?$/);
    if (m && m[1] && !known.test(m[1])) return m[1];
  }
  return null;
}"""

# Finds a button / link by its words or aria-label (the 11 UI languages), like the Helper does.
FIND_JS = r"""(word) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const re = new RegExp(word.re, 'i');
  const roots = Array.from(document.querySelectorAll('[role="dialog"]'));
  const root = roots.length ? roots[roots.length - 1] : document;
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 4 && r.height > 4 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
  const label = (el) => norm(el.getAttribute('aria-label') || el.innerText || el.textContent || '');
  const cands = Array.from(root.querySelectorAll('button, [role="button"], a[role="link"], a[href="#"], [role="menuitem"]')).filter(vis);
  let hit = cands.find((b) => re.test(label(b)));
  if (!hit) {
    for (const s of Array.from(root.querySelectorAll('svg[aria-label]')).filter((x) => re.test(x.getAttribute('aria-label') || ''))) {
      const b = s.closest('button, [role="button"], a, [role="link"]');
      if (b && vis(b)) { hit = b; break; }
    }
  }
  return hit || null;
}"""

ROWS_JS = r"""(titles) => {
  const norm = (s) => (s || '').normalize('NFKC').replace(/[\u200b\ufeff]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim().toLowerCase();
  const links = Array.from(document.querySelectorAll('a[href*="/reel/"], a[href*="/p/"], a[href*="/tv/"]'));
  const out = [];
  for (const title of titles) {
    const w = norm(title).slice(0, 32);
    let hit = null;
    if (w.length >= 6) {
      for (const a of links) {
        const row = a.closest('div') || a.parentElement || a;
        const t = norm(row.innerText || a.textContent);
        if (t.startsWith(w) || (t.length >= 16 && w.startsWith(t.slice(0, Math.min(t.length, 32))))) { hit = a; break; }
      }
    }
    if (!hit && links.length && titles.indexOf(title) === 0) hit = links[0];  // the profile is ClipShift' own: any Reel on it is ours
    out.push(hit ? {title, found: true, scheduled: false, href: hit.href,
                    text: ((hit.closest('div') || hit).innerText || '').slice(0, 300)} : {title, found: false});
  }
  return out;
}"""

DIALOGS_JS = r"""() => Array.from(document.querySelectorAll('[role=dialog], [role=alertdialog], [class*="popover" i]'))
  .map((e) => { const r = e.getBoundingClientRect();
    return `<!-- ${Math.round(r.x)},${Math.round(r.y)} ${Math.round(r.width)}x${Math.round(r.height)} -->\n` +
      e.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, '<svg/>'); })
  .join('\n\n').slice(0, 200000)"""


def _guard(page) -> str:
    """'' when the page is fine, else captcha | login | verify."""
    try:
        p = page.url or ""
        if "/accounts/login" in p or "/challenge" in p or "/auth_platform" in p:
            return "login"
        return page.evaluate(GUARD_JS) or ""
    except Exception:  # noqa: BLE001 - the page is navigating
        return ""


def _shot(page, shots_dir: Path | None, tag: str, reason: str) -> str | None:
    if page is None or shots_dir is None:
        return None
    try:
        shots_dir.mkdir(parents=True, exist_ok=True)
        dest = shots_dir / f"{tag}-{time.strftime('%Y%m%d-%H%M%S')}-{reason}.png"
        page.screenshot(path=str(dest), full_page=False)
        try:  # the dialogs on the page too, to see what covered it (no texts you typed: dialogs only)
            dialogs = page.evaluate(DIALOGS_JS)
            if dialogs:
                dest.with_suffix(".html").write_text(dialogs, encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        return str(dest)
    except Exception:  # noqa: BLE001
        return None


_WORDS = {
    "captcha": "Instagram asked for a CAPTCHA.",
    "verify": "Instagram asked for a verification.",
    "login": "Instagram logged ClipShift out.",
    "unknown": "Instagram showed a screen ClipShift doesn't know.",
    "ui_changed": "Instagram looks different than expected.",
    "upload_failed": "Instagram couldn't upload the video.",
    "error": "The Instagram window ran into a problem.",
}


def _stop(page, shots_dir, tag: str, reason: str, step: str, submitted: bool = False, detail: str = "") -> Blocked:
    shot = _shot(page, shots_dir, tag, reason)
    msg = _WORDS.get(reason, "Instagram stopped the post.") + (f" ({step})" if step else "")
    hint = {"captcha": "ClipShift never solves CAPTCHAs: the clip is ready for you to post by hand.",
            "verify": "Open Instagram in the ClipShift window (Settings > Accounts > Instagram) and finish the check.",
            "login": "Settings > Accounts > Instagram > Log in to Instagram.",
            }.get(reason, "The clip is ready for you to post by hand. Detail: " + detail[:160] if detail else
                  "The clip is ready for you to post by hand.")
    return Blocked(reason, msg, hint, shot, submitted, step)


def _check(page, shots_dir, tag: str, step: str, submitted: bool = False) -> None:
    g = _guard(page)
    if g:
        raise _stop(page, shots_dir, tag, g, step, submitted)


def _click(page, loc, timeout: float = 8000) -> None:
    try:
        loc.click(timeout=_scale_timeout(timeout))
    except Exception:  # noqa: BLE001
        raise


def _find_by_words(page, key: str, root_sel: str | None = None):
    """The button / link whose words or aria-label match key (the 11 UI languages), else None."""
    try:
        el = page.evaluate(FIND_JS, {"re": WORDS[key]})
    except Exception:  # noqa: BLE001 - the page is navigating
        return None
    return el  # an ElementHandle or None


def _click_words(page, shots_dir, tag: str, step: str, key: str, timeout: float = DIALOG_TIMEOUT_S):
    """Waits for the button and clicks it. Returns True when it was there and clicked."""
    end = time.time() + _scale_timeout(timeout)
    while time.time() < end:
        _check(page, shots_dir, tag, step)
        el = _find_by_words(page, key)
        if el is not None:
            try:
                _click(page, el)
                return True
            except Exception:  # noqa: BLE001 - covered / moved: one more look
                pass
        page.wait_for_timeout(500)
    return False


def _wait_for(page, selector: str, seconds: float, shots_dir, tag: str, step: str, state: str = "visible"):
    """The element, or a stop: CAPTCHA / login (checked while waiting) or ui_changed (not found)."""
    end = time.time() + _scale_timeout(seconds)
    loc = page.locator(selector).first
    while time.time() < end:
        _check(page, shots_dir, tag, step)
        try:
            loc.wait_for(state=state, timeout=1000)
            return loc
        except Exception:  # noqa: BLE001 - not there yet
            pass
    _check(page, shots_dir, tag, step)
    raise _stop(page, shots_dir, tag, "ui_changed", step, detail=f"missing {selector}")


# ===================================================================== login + check


def _read_username(page) -> str | None:
    try:
        u = page.evaluate(USERNAME_JS, current_user_url())
        return str(u).lstrip("@") if u else None
    except Exception:  # noqa: BLE001
        return None


def login_start() -> dict:
    """Opens your installed Google Chrome (a plain window, nothing attached) on Instagram's login
    page in the ClipShift profile; you log in yourself. When you close that window, ClipShift
    checks the login."""
    ok, why = available()
    if not ok:
        raise ClipShiftError("Automatic Instagram posting needs Playwright.",
                             "Run `python cli.py doctor` (or pip install playwright), then try again.")
    t = _login.get("thread")
    if t is not None and t.is_alive():
        return status()
    _login["cancel"] = threading.Event()
    _login.update(state="opening", error=None, started_at=time.time(), reset=None)
    th = threading.Thread(target=_login_run, name="instagram-login", daemon=True)
    _login["thread"] = th
    th.start()
    return status()


def login_cancel() -> dict:
    _login["cancel"].set()
    return status()


def _probe() -> tuple[str, str | None]:
    """Opens instagram.com with the automation (off the screen) on the profile.
    ('ok' | 'login' | captcha / verify, username)."""
    with _Session() as s:
        page = s.page
        page.goto(home_url(), wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=_scale_timeout(15_000))
        except Exception:  # noqa: BLE001
            pass
        g = _guard(page)
        if g == "login" or not s.session_cookie():
            return "login", None
        if g:
            return g, None
        return "ok", _read_username(page)


def _wait_closed(cancel: threading.Event) -> str:
    """Waits until the login window shows up and then until every window on the profile is closed.
    'closed' | 'cancelled' | 'timeout' | 'never_opened'."""
    t0 = time.time()
    seen = False
    while True:
        if cancel.is_set():
            return "cancelled"
        if _profile_pids():
            seen = True
        elif seen:
            return "closed"
        elif time.time() - t0 > _scale_timeout(LOGIN_OPEN_S):
            return "never_opened"
        if time.time() - t0 > LOGIN_TIMEOUT_S:
            return "timeout"
        cancel.wait(1.0)


def _login_run() -> None:
    cancel = _login["cancel"]
    try:
        with _lock:
            prep = prepare_profile(for_login=True)
            _login["reset"] = prep["reset"]
            if not prep["in_use"]:  # a login window from before (e.g. before a restart) is still open: wait for it
                found = find_browser()
                if found is None:
                    raise Blocked("no_browser", "Google Chrome was not found.",
                                  "Install Google Chrome (or Microsoft Edge), then try again.")
                channel, cmd = found
                procs.launch_app([*cmd, f"--user-data-dir={profile_dir()}", "--no-first-run",
                                  "--no-default-browser-check", "--new-window", login_url()])
                _save(**({"channel": channel} if channel else {}))
            _login["state"] = "waiting"  # "I'll continue once you close the login window"
            how = _wait_closed(cancel)
            if how == "cancelled":
                _close_profile_browser()
                _login["state"] = "cancelled"
                return
            if how == "timeout":
                _login["state"] = "cancelled"
                return
            if how == "never_opened":
                raise Blocked("no_browser", "The Chrome window for the Instagram login didn't open.",
                              "Try again; if it keeps happening, start Google Chrome once by hand.")
            _login["state"] = "checking"
            time.sleep(1.0)  # the browser finishes writing its cookies as it quits
            prepare_profile()  # stale locks if it was closed the hard way
            result, user = _probe()
            if result == "ok":
                d = _save(logged_in=True, username=user or _load().get("username"), login_at=time.time(),
                          checked_at=time.time(), blocked=None, last_error=None)
                _login["state"] = "done"
                for fn in list(_on_login):
                    try:
                        fn(d)
                    except Exception:  # noqa: BLE001
                        pass
            elif result == "login":
                _save(logged_in=False, checked_at=time.time())
                _login["state"] = "not_logged_in"
            else:
                note_block(result, _WORDS[result])
                _login.update(state="error", error=_WORDS[result])
    except Blocked as exc:
        _login.update(state="error", error=exc.message + (f" {exc.hint}" if exc.hint else ""))
    except Exception as exc:  # noqa: BLE001
        _login.update(state="error", error=f"{type(exc).__name__}: {str(exc)[:200]}")


def check() -> dict:
    """Is the saved login still good? (opens instagram.com off the screen, reads the username)"""
    with _lock:
        result, user = _probe()
        if result == "login":
            _save(logged_in=False, checked_at=time.time())
        elif result != "ok":
            note_block(result, _WORDS[result])
        else:
            d = _load()
            _save(logged_in=True, username=user or d.get("username"), checked_at=time.time(), blocked=None,
                  **({} if d.get("login_at") else {"login_at": time.time()}))
    return status()


# ===================================================================== caption


def split_caption(text: str) -> tuple[str, list[str]]:
    """(body, hashtags): lines made only of hashtags become the tag list (typed last); everything
    else (title, description, the AI-voice line, the socials block) stays in the body, in order."""
    body, tags = [], []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        words = line.split()
        if words and all(w.startswith("#") and len(w) > 1 for w in words):
            for w in words:
                if w.lower() not in (t.lower() for t in tags):
                    tags.append(w)
        else:
            body.append(line.rstrip())
    out = "\n".join(body).strip()
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out, tags


def _norm_text(s: str) -> str:
    s = (s or "").replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def expected_text(body: str, tags: list[str]) -> str:
    return _norm_text(body + ("\n\n" if body and tags else "") + " ".join(tags))


def _editor_text(ed) -> str:
    try:
        return ed.inner_text()
    except Exception:  # noqa: BLE001
        return ""


def _type_caption(page, ed, body: str, tags: list[str]) -> None:
    mod = "Meta" if sys.platform == "darwin" else "Control"
    ed.click(timeout=_scale_timeout(8000))
    pause(0.3)
    page.keyboard.press(f"{mod}+A")
    page.keyboard.press("Delete")
    pause(0.3)
    lines = body.split("\n") if body else []
    for i, line in enumerate(lines):
        if line:
            page.keyboard.type(line, delay=_key_delay())
        if "#" in line or "@" in line:  # a suggestion list may be open: Enter would pick from it
            page.keyboard.press("Escape")
            page.keyboard.press(f"{mod}+End")
        if i < len(lines) - 1:
            page.keyboard.press("Enter")
    if tags:
        if lines:
            page.keyboard.press("Enter")
            page.keyboard.press("Enter")
        for tag in tags:
            page.keyboard.type(tag, delay=_key_delay())
            page.keyboard.type(" ", delay=_key_delay())
            time.sleep(random.uniform(0.15, 0.5))
        page.keyboard.press("Escape")  # close the hashtag suggestions (never Enter after a hashtag)


def _set_caption(page, shots_dir, tag: str, body: str, tags: list[str]) -> str:
    ed = _wait_for(page, '[role="dialog"] [contenteditable="true"][role="textbox"], '
                         '[role="dialog"] [contenteditable="true"], [contenteditable="true"][role="textbox"]',
                   DIALOG_TIMEOUT_S, shots_dir, tag, "caption")
    want = expected_text(body, tags)
    got = ""
    for _ in range(2):
        _type_caption(page, ed, body, tags)
        pause(0.5)
        got = _norm_text(_editor_text(ed))
        if got == want or got.rstrip() == want.rstrip():
            return got
    raise _stop(page, shots_dir, tag, "ui_changed", "caption",
                detail=f"caption reads {len(got)} chars, expected {len(want)}")


# ===================================================================== posting


def _open_dialog(page, shots_dir, tag: str, step) -> None:
    """The "New post" dialog: the Create button (its aria-label or words), then "Post" in the menu
    (the newer menu), else the file box is already on the page."""
    step("opening", 0.05)
    if page.locator('[role="dialog"] input[type="file"], form input[type="file"]').count():
        return
    if not _click_words(page, shots_dir, tag, "open", "create", 20):
        raise _stop(page, shots_dir, tag, "ui_changed", "open", detail="no New post button")
    pause(0.6)
    if not page.locator('[role="dialog"] input[type="file"], form input[type="file"]').count():
        _click_words(page, shots_dir, tag, "open", "post", 10)  # the menu: Post / Live video / Ad
        pause(0.6)
    if not page.locator('[role="dialog"] input[type="file"], form input[type="file"]').count():
        _check(page, shots_dir, tag, "open")
        raise _stop(page, shots_dir, tag, "ui_changed", "open", detail="no file box")


def _crop_original(page, shots_dir, tag: str, step) -> bool:
    """"Original" keeps the 9:16 picture (best effort; the post still goes when the crop menu
    changed). Returns whether it was picked."""
    crop = _find_by_words(page, "crop")
    if crop is None:
        return False
    try:
        _click(page, crop)
    except Exception:  # noqa: BLE001
        return False
    pause(0.5)
    if _click_words(page, shots_dir, tag, "crop", "original", 5):
        pause(0.4)
        return True
    return False


def _wait_shared(page, shots_dir, tag: str) -> bool:
    """Instagram's "Your reel has been shared." screen, or the dialog gone after Share."""
    end = time.time() + _scale_timeout(120)
    while time.time() < end:
        _check(page, shots_dir, tag, "after share", submitted=True)
        try:
            dlg = page.locator('[role="dialog"]').last
            text = _norm_text(dlg.inner_text()) if dlg.count() else ""
            if text and SHARED.search(text):
                return True
            if not text and not page.locator('[contenteditable="true"]').count():
                return True  # the dialog closed right after Share
        except Exception:  # noqa: BLE001 - the page is navigating
            if "/accounts/" not in (page.url or ""):
                return True
        page.wait_for_timeout(800)
    return False


def post(file: Path, caption: str, when: datetime | None = None, ai_label: bool = False,
         title: str | None = None, shots_dir: Path | None = None, tag: str = "post",
         on_step: Callable[[str, float], None] | None = None,
         on_submit: Callable[[], None] | None = None) -> dict:
    """Posts one Reel through instagram.com's "New post" dialog. when / ai_label: Instagram's web
    has no planner for organic Reels and no AI switch ClipShift can trust, so they are accepted for
    the shared browser-lane signature and ignored (the caller keeps the plan and posts at the time).
    -> {"status": "published", "url", "confirmed", "username"}. Raises Blocked (stopped: fall back
    to by hand)."""
    body, tags = split_caption(caption)
    title = title or (body.split("\n")[0] if body else Path(file).stem)
    user_step = on_step or (lambda _s, _f: None)
    cur = {"step": "open", "sent": False}

    def step(name: str, frac: float) -> None:
        cur["step"] = name
        user_step(name, frac)

    def submit() -> None:
        cur["sent"] = True
        if on_submit:
            on_submit()

    with _lock:
        with _Session() as s:
            try:
                return _post_steps(s, file, body, tags, title, shots_dir, tag, step, submit)
            except Blocked:
                raise
            except Exception as exc:  # noqa: BLE001 - a click that timed out, a closed window: a stop
                if type(exc).__name__ == "JobCancelled":  # your Cancel (multipost's job): not a stop
                    raise
                first = (str(exc).splitlines() or [""])[0][:160]
                raise _stop(s.page, shots_dir, tag, "error", cur["step"], submitted=cur["sent"],
                            detail=f"{type(exc).__name__}: {first}") from exc


def _post_steps(s: "_Session", file: Path, body: str, tags: list[str], title: str, shots_dir: Path | None,
                tag: str, step: Callable[[str, float], None], submit: Callable[[], None]) -> dict:
    page = s.page
    step("opening", 0.02)
    page.goto(home_url(), wait_until="domcontentloaded")
    pause()
    _check(page, shots_dir, tag, "open")
    if not s.session_cookie():
        _save(logged_in=False, checked_at=time.time())
        raise _stop(page, shots_dir, tag, "login", "open")
    _open_dialog(page, shots_dir, tag, step)
    inp = page.locator('[role="dialog"] input[type="file"], form input[type="file"]').first
    try:
        inp.wait_for(state="attached", timeout=_scale_timeout(20_000))
    except Exception:  # noqa: BLE001
        _check(page, shots_dir, tag, "open")
        raise _stop(page, shots_dir, tag, "ui_changed", "open", detail="no file input") from None
    step("uploading", 0.15)
    inp.set_input_files(str(file))  # never the native file picker
    pause(1.5)
    # "Video posts are now shared as reels" (OK) - only when it shows up
    for _ in range(3):
        _check(page, shots_dir, tag, "upload")
        if _click_words(page, shots_dir, tag, "upload", "ok", 4):
            pause(0.6)
            break
        page.wait_for_timeout(400)
    step("crop", 0.4)
    _crop_original(page, shots_dir, tag, step)
    step("edit", 0.55)
    if not _click_words(page, shots_dir, tag, "crop", "next", DIALOG_TIMEOUT_S):
        raise _stop(page, shots_dir, tag, "ui_changed", "crop", detail="no Next button")
    pause(0.8)
    if not _click_words(page, shots_dir, tag, "edit", "next", DIALOG_TIMEOUT_S):
        raise _stop(page, shots_dir, tag, "ui_changed", "edit", detail="no Next button")
    step("caption", 0.65)
    pause()
    typed = _set_caption(page, shots_dir, tag, body, tags)
    pause()
    step("posting", 0.85)
    _check(page, shots_dir, tag, "post")
    if not _click_words(page, shots_dir, tag, "post", "share", 15):
        raise _stop(page, shots_dir, tag, "ui_changed", "post", detail="no Share button")
    submit()  # written down first: a crash after this point never posts twice
    step("checking", 0.92)
    if not _wait_shared(page, shots_dir, tag):
        raise _stop(page, shots_dir, tag, "unknown", "after share", submitted=True,
                    detail="no 'shared' screen within 2 min")
    step("checking", 0.96)
    user = _read_username(page) or _load().get("username")
    if user and user != _load().get("username"):
        _save(username=user)
    url = None
    if user:
        url = base_url() + (f"/fakeig/{user}" if _fake() else f"/{user}")
    return {"status": "published", "url": url, "row": None, "confirmed": True,
            "scheduled_for": None, "username": user, "typed": typed}


def find_posts(titles: list[str]) -> list[dict]:
    """Reads the profile's Reels grid: per title {found, scheduled, href, text}. The profile is
    ClipShift' own, so a Reel on it with no caption text match still counts as found (the real
    grid shows no captions; this is how a post whose answer got lost is looked up)."""
    with _lock:
        with _Session() as s:
            page = s.page
            page.goto(profile_url(), wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=_scale_timeout(15_000))
            except Exception:  # noqa: BLE001
                pass
            g = _guard(page)
            if g or not s.session_cookie():
                reason = g or "login"
                if reason == "login":
                    _save(logged_in=False, checked_at=time.time())
                else:
                    note_block(reason, _WORDS[reason])
                raise Blocked(reason, _WORDS[reason], None)
            page.wait_for_timeout(1500)
            return page.evaluate(ROWS_JS, titles)


# ===================================================================== tell the user


NOTE = {
    "en": ("Instagram post stopped", "{why} \"{title}\" is ready for you to post by hand."),
    "tr": ("Instagram payla\u015f\u0131m\u0131 durdu", "{why} \"{title}\" elle payla\u015fman\u0131z i\u00e7in haz\u0131r."),
    "de": ("Instagram-Post angehalten", "{why} \"{title}\" liegt bereit zum Posten von Hand."),
    "hu": ("Az Instagram-posztol\u00e1s le\u00e1llt", "{why} A(z) \u201e{title}\u201d k\u00e9zi posztol\u00e1sra k\u00e9sz."),
    "pl": ("Publikowanie na Instagramie zatrzymane", "{why} \u201e{title}\u201d jest gotowy do publikacji r\u0119cznej."),
    "ru": ("\u041f\u0443\u0431\u043b\u0438\u043a\u0430\u0446\u0438\u044f \u0432 Instagram \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u0430", "{why} \u00ab{title}\u00bb \u0433\u043e\u0442\u043e\u0432\u043e \u043a \u0440\u0443\u0447\u043d\u043e\u0439 \u043f\u0443\u0431\u043b\u0438\u043a\u0430\u0446\u0438\u0438."),
    "ar": ("\u062a\u0648\u0642\u0641 \u0627\u0644\u0646\u0634\u0631 \u0639\u0644\u0649 Instagram", "{why} \u201c{title}\u201d \u062c\u0627\u0647\u0632 \u0644\u062a\u0646\u0634\u0631\u0647 \u0628\u0646\u0641\u0633\u0643."),
    "zh": ("Instagram \u53d1\u5e03\u5df2\u505c\u6b62", "{why}\u201c{title}\u201d\u5df2\u51c6\u5907\u597d\uff0c\u8bf7\u624b\u52a8\u53d1\u5e03\u3002"),
}
WHY = {
    "tr": {"captcha": "Instagram CAPTCHA istedi.", "verify": "Instagram do\u011frulama istedi.",
           "login": "Instagram oturumu kapand\u0131.", "unknown": "Instagram bilinmeyen bir ekran g\u00f6sterdi.",
           "ui_changed": "Instagram beklenenden farkl\u0131 g\u00f6r\u00fcn\u00fcyor.", "upload_failed": "Video y\u00fcklenemedi.",
           "no_browser": "Taray\u0131c\u0131 bulunamad\u0131."},
}


def notify(reason: str, title: str, url: str | None = None) -> None:
    """Tray notice (the tray icon shows the server's notices) + Telegram, if a phone is paired."""
    lang = str(config.get("ui_language") or "en")
    head, body = NOTE.get(lang, NOTE["en"])
    why = (WHY.get(lang) or {}).get(reason) or _WORDS.get(reason, "")
    text = body.format(why=why, title=(title or "")[:70])
    try:
        from . import easy

        easy.push_notice("instagram_stopped", head, text, url)
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import phone

        phone.send_text(f"{head}\n{text}")
    except Exception:  # noqa: BLE001
        pass
