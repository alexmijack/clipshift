"""In-app update check (1.2.97): at start and once a day, a calm "new version ready" notice.

  * `start_checker()` (server start): first check after a short delay, then every 24 h
    (config `update_last_check`). Off with Settings "Check for updates automatically"
    (config `update_auto_check`, default on) or SHARKYCLIPS_NO_UPDATE_CHECK=1 (tests).
  * "Later" hides the notice for the rest of that day (config `update_snoozed_day`). No nagging.
  * The notes of the new version in the UI language: the GitHub release body (= the CHANGELOG
    entry with its <!-- lang:xx --> blocks) for installed copies, the upstream CHANGELOG.md for
    git checkouts.
  * A failed install is noticed on the next start: `update_attempt.json` (written right before
    the installer runs) still names a version newer than the running one -> the UI says so
    clearly; the old version keeps working (the installer restores it, see ClipShift.iss).
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import date
from pathlib import Path

from . import __version__, config

ATTEMPT_FILE = "update_attempt.json"
DAY_S = 24 * 3600
_LOCK = threading.Lock()
_LAST: dict = {}  # the last check: {"at", "status", "notes"}
_STARTED = threading.Event()


def enabled() -> bool:
    return os.environ.get("SHARKYCLIPS_NO_UPDATE_CHECK") != "1" and config.get("update_auto_check") is not False


def _today() -> str:
    return date.today().isoformat()


# ------------------------------------------------------------------ notes of the new version

def notes_for(body: str, lang: str) -> dict:
    """{"lang", "summary", "markdown"} of one CHANGELOG entry body in `lang` (English fallback)."""
    from . import welcome

    blocks = welcome._blocks(body or "")
    chosen = lang if blocks.get(lang, "").strip() else "en"
    md = blocks.get(chosen, "").strip()
    return {"lang": chosen, "summary": welcome.parse_release(md)["summary"], "markdown": md}


def _upstream_notes(version: str) -> str:
    """git checkout: the new version's CHANGELOG section from the fetched upstream."""
    import re

    from . import updater

    try:
        text = updater.git("show", "@{u}:CHANGELOG.md")
    except Exception:  # noqa: BLE001
        return ""
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


def check_now() -> dict:
    """Ask GitHub (installed copy) or the git upstream; remembers the answer. Never raises."""
    from . import appinstall, updater

    status = updater.status(fetch=True)
    body = ""
    if status.get("available") and status.get("latest"):
        if appinstall.is_installer():
            try:
                body = updater.latest_release().get("notes") or ""
            except Exception:  # noqa: BLE001
                body = ""
        else:
            body = _upstream_notes(status["latest"])
    with _LOCK:
        _LAST.update(at=time.time(), status=status, body=body)
    config.update(update_last_check=time.time())
    return status


def notice(lang: str = "en") -> dict | None:
    """What the app shell shows: a new version (unless snoozed today / auto check off) and a
    failed install. None when there is nothing to say."""
    out: dict = {}
    failed = failed_attempt()
    if failed:
        out["failed"] = failed
    with _LOCK:
        st, body = dict(_LAST.get("status") or {}), _LAST.get("body") or ""
    if enabled() and st.get("available") and st.get("latest") and updater_newer(st["latest"]):
        snoozed = config.get("update_snoozed_day") == _today()
        out["available"] = {"version": st["latest"], "kind": st.get("kind") or "git", "size": st.get("size"),
                            "snoozed": snoozed, "releases_url": st.get("releases_url"),
                            "notes": notes_for(body, lang) if body else None}
    return out or None


def updater_newer(v: str) -> bool:
    from .updater import is_newer

    return is_newer(v, __version__)


def snooze() -> None:
    config.update(update_snoozed_day=_today())


# ------------------------------------------------------------------ the daily checker

def start_checker(first_delay: float | None = None) -> bool:
    if _STARTED.is_set():
        return False
    _STARTED.set()
    note_start()
    if os.environ.get("SHARKYCLIPS_NO_UPDATE_CHECK") == "1":
        return False
    delay = float(os.environ.get("SHARKYCLIPS_UPDATE_CHECK_DELAY") or (first_delay if first_delay is not None else 20))

    def loop() -> None:
        time.sleep(delay)
        while True:
            if enabled():
                try:
                    check_now()
                except Exception:  # noqa: BLE001 - offline etc.: try again tomorrow
                    pass
            # wake up every hour; check again once 24 h have passed since the last check
            while True:
                time.sleep(3600)
                last = float(config.get("update_last_check") or 0)
                if time.time() - last >= DAY_S:
                    break

    threading.Thread(target=loop, name="sharkyclips-update-check", daemon=True).start()
    return True


# ------------------------------------------------------------------ failed installs

def _attempt_path() -> Path:
    return config.config_dir() / ATTEMPT_FILE


def record_attempt(to_version: str, log: str | None = None) -> None:
    """Right before the installer runs (it closes this ClipShift)."""
    try:
        _attempt_path().write_text(json.dumps({"from": __version__, "to": to_version, "at": time.time(),
                                               "log": log, "pid_started": os.getpid()}), encoding="utf-8")
    except OSError:
        pass


def _read_attempt() -> dict | None:
    try:
        data = json.loads(_attempt_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("to") else None
    except (OSError, ValueError):
        return None


def note_start() -> None:
    """Server start: the attempt worked (we run that version or a newer one) -> forget it."""
    data = _read_attempt()
    if data and not updater_newer(str(data["to"])):
        _attempt_path().unlink(missing_ok=True)


def failed_attempt() -> dict | None:
    """The last update didn't arrive: {"to", "from", "at", "log"}; None when it worked / none."""
    data = _read_attempt()
    if not data or not updater_newer(str(data["to"])):
        return None
    if data.get("pid_started") == os.getpid() and time.time() - float(data.get("at") or 0) < 600:
        return None  # the installer was just started and is about to close us
    return {"to": data["to"], "from": data.get("from"), "at": data.get("at"), "log": data.get("log")}


def dismiss_failed() -> None:
    _attempt_path().unlink(missing_ok=True)
