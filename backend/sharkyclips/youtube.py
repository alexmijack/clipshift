"""Direct YouTube upload with the official, free YouTube Data API v3.

Everything stays on this computer. Two ways to sign in:

  shared ("easy")  a Google OAuth client of type "Desktop app" in the SETTINGS folder
                   (~/.sharkyclips/google_client.json, else 1.2.104: the official installer's
                   builtin_google_client.json from a CI secret; the repo only has
                   google_client.example.json, so a source build has none and shows the guide). Settings > YouTube >
                   "Reload Google client" re-reads it (a rotated secret keeps the sign-in).
  own ("advanced") the user makes their own free Google Cloud client and loads its JSON in
                   Settings (own quota, no shared limits). It wins over the shared one.

Files in ~/.sharkyclips/youtube/:

  client.json    client id + secret of the user's own OAuth client (advanced mode only)
  signed_out.json  Google signed us out (revoked / expired): the UI shows a reconnect banner
  token.enc      access + refresh token, encrypted (secretstore.py: DPAPI on Windows, the
                 Keychain on macOS); never leaves this PC
  playlists.json the channel's playlists (cached for the publish screen)
  quota.json     API units used today (resets at midnight Pacific Time, like Google's counter)
  sessions.json  resumable upload URLs, so a restart continues an upload instead of restarting it
  locked.json    set when Google keeps our uploads private (an unaudited API project: since 2020,
                 videos uploaded through such a project stay private until Google audits it)
  unlocked.json  set when an upload really went public / unlisted: the lock is gone

OAuth: authorization code + PKCE with a loopback redirect to a one-shot listener on a random
port (http://127.0.0.1:<port>/, see ytconnect.py), which Google allows for Desktop app clients.

Quota (1.2.68, Google's current rules: developers.google.com/youtube/v3/determine_quota_cost):
uploads (videos.insert) have their OWN bucket since 1 June 2026: 100 uploads a day per Google
Cloud project, 1 unit each (config youtube_daily_uploads if Google gave the project more or less).
Everything else shares 10,000 units a day: a thumbnail 50, changing / deleting a video or a
playlist 50, reading statistics 1 per 50 videos. A thumbnail that no longer fits never blocks an
upload (the video goes up without it). Both reset at midnight Pacific Time.

Private uploads: since 2 Nov 2026 Google no longer keeps uploads of unaudited API projects
private. A video that still comes back private although public was asked for (a channel
setting, a YouTube check) is marked locked and the app says so on the clip, with a button to open
it in YouTube Studio.

Tests (and the end-to-end check) can point every Google address at a local fake server with
SHARKYCLIPS_YT_ENDPOINT=http://127.0.0.1:<port> (loopback only, so a token can't leak).
"""

from __future__ import annotations

import base64
import codecs
import hashlib
import json
import os
import secrets
import threading
import time
import re
import urllib.parse
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import config, languages, secretstore, ytaccounts
from .errors import ClipShiftError
from .project import read_json, write_json_atomic

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3"
# "youtube" = upload + manage the user's own videos: scheduled publishing, changing a scheduled
# video, deleting a cancelled one, playlists. YouTube Analytics
# (yt-analytics.readonly, for the removed hook test) isn't asked for any more.
SCOPE_MANAGE = "https://www.googleapis.com/auth/youtube"
SCOPES = (SCOPE_MANAGE,)
# "upload" is counted in the separate Video Uploads bucket (1 per upload), the rest in the units bucket
COST = {"upload": 1, "thumbnail": 50, "list": 1, "update": 50, "delete": 50, "playlist": 50}
DEFAULT_DAILY_QUOTA = 10_000
DEFAULT_DAILY_UPLOADS = 100
STUDIO_URL = "https://studio.youtube.com/video/{id}/edit"
CHUNK = 8 * 1024 * 1024  # resumable upload chunk (multiple of 256 KiB)
PRIVACY = ("private", "unlisted", "public")
CATEGORY = {"gaming": "20", "study": "27", "music": "10", "slideshow": "22"}  # Gaming, Education, Music, People & Blogs
# Categories a video can be put in (the ones YouTube offers for uploads in every region).
CATEGORIES = ("1", "2", "10", "15", "17", "19", "20", "22", "23", "24", "25", "26", "27", "28", "29")
CONSOLE = "https://console.cloud.google.com"
SHARED_NAME = "google_client.json"  # 1.2.52: only in the settings folder, never in the repo
CREATE_CHANNEL_URL = "https://www.youtube.com/create_channel"

_lock = threading.RLock()
_pending: dict[str, dict] = {}  # OAuth state -> {verifier, redirect_uri, created}


def folder() -> Path:
    return config.config_dir() / "youtube"


# 1.2.110: a job that works for one channel runs inside `with youtube.use(connection):`. Every
# low-level call in that thread (tokens, sessions, playlists, thumbnails) then uses that
# connection, while the UI keeps showing the active one. Thread-local: two uploads to two
# channels can run at the same time.
_ctx = threading.local()


def use(conn: str | None = None) -> "_Connection":
    return _Connection(conn)


class _Connection:
    def __init__(self, conn: str | None):
        self.conn = conn or ytaccounts.active()
        self.prev: str | None = None

    def __enter__(self) -> str:
        self.prev = getattr(_ctx, "conn", None)
        _ctx.conn = self.conn
        return self.conn

    def __exit__(self, *exc: Any) -> None:
        _ctx.conn = self.prev


def _current(conn: str | None = None) -> str:
    return conn or getattr(_ctx, "conn", None) or ytaccounts.active()


def _dir(conn: str | None = None) -> Path:
    """This connection's folder for its plain state (quota stays global: the uploads bucket is
    counted per Google Cloud project, and the built-in client is shared)."""
    d = ytaccounts.runtime(_current(conn))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cread(name: str, conn: str | None = None) -> dict | None:
    path = _dir(conn) / name
    if not path.is_file():
        return None
    return read_json(path)


def _cwrite(name: str, data: dict, conn: str | None = None) -> None:
    write_json_atomic(_dir(conn) / name, data)


def _fake_base() -> str | None:
    base = (os.environ.get("SHARKYCLIPS_YT_ENDPOINT") or "").rstrip("/")
    if not base:
        return None
    host = urllib.parse.urlsplit(base).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        warnings.warn("SHARKYCLIPS_YT_ENDPOINT must be a loopback address; ignored.", stacklevel=2)
        return None
    return base


def url(real: str) -> str:
    """A Google address, or its counterpart on the local fake server (tests)."""
    fake = _fake_base()
    if not fake:
        return real
    parts = urllib.parse.urlsplit(real)
    return f"{fake}/{parts.netloc.split('.')[0]}{parts.path}"


def _read(name: str) -> dict | None:
    path = folder() / name
    try:
        return read_json(path) if path.is_file() else None
    except Exception:  # noqa: BLE001 - a broken file counts as missing
        return None


def _write(name: str, data: dict) -> None:
    write_json_atomic(folder() / name, data)
    if os.name != "nt":
        try:
            os.chmod(folder() / name, 0o600)
        except OSError:
            pass


def _http() -> Any:  # the `requests` module (tests swap in a fake)
    import requests

    return requests


# ------------------------------------------------------------------ Pacific time (quota day)


def _nth_sunday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def pacific_now(now: datetime | None = None) -> datetime:
    """US Pacific time without a tz database (Windows has none): DST from the 2nd Sunday of
    March 02:00 to the 1st Sunday of November 02:00 local time."""
    now = now or datetime.now(timezone.utc)
    utc = now.astimezone(timezone.utc).replace(tzinfo=None)
    y = utc.year
    dst_start = datetime.combine(_nth_sunday(y, 3, 2), datetime.min.time()) + timedelta(hours=10)  # 02:00 PST
    dst_end = datetime.combine(_nth_sunday(y, 11, 1), datetime.min.time()) + timedelta(hours=9)  # 02:00 PDT
    offset = 7 if dst_start <= utc < dst_end else 8
    return utc - timedelta(hours=offset)


def next_reset(now: datetime | None = None) -> datetime:
    """UTC time of the next quota reset (midnight Pacific)."""
    now = now or datetime.now(timezone.utc)
    pt = pacific_now(now)
    midnight = datetime.combine(pt.date() + timedelta(days=1), datetime.min.time())
    return now.astimezone(timezone.utc) + (midnight - pt)


# ------------------------------------------------------------------ quota


def daily_quota() -> int:
    try:
        return max(100, int(config.get("youtube_daily_quota") or DEFAULT_DAILY_QUOTA))
    except (TypeError, ValueError):
        return DEFAULT_DAILY_QUOTA


def daily_uploads() -> int:
    """Uploads Google allows this project a day (its own bucket; 100 by default)."""
    try:
        return max(1, int(config.get("youtube_daily_uploads") or DEFAULT_DAILY_UPLOADS))
    except (TypeError, ValueError):
        return DEFAULT_DAILY_UPLOADS


def _quota_today(now: datetime | None = None) -> dict:
    q = _read("quota.json") or {}
    return q if q.get("day") == pacific_now(now).date().isoformat() else {}


def quota_used(now: datetime | None = None) -> int:
    return int(_quota_today(now).get("used") or 0)


def uploads_used(now: datetime | None = None) -> int:
    """Uploads that count against today's bucket: the real count, or the whole bucket once Google
    answered quotaExceeded (1.2.75: "uploads_full", so the user's own count stays true)."""
    q = _quota_today(now)
    return daily_uploads() if q.get("uploads_full") else int(q.get("uploads") or 0)


def my_uploads_today(now: datetime | None = None) -> int:
    """1.2.75: what THIS install uploaded today (Pacific quota day), even after quotaExceeded."""
    return int(_quota_today(now).get("uploads") or 0)


def uploads_exhausted(now: datetime | None = None) -> bool:
    """Google said today's upload bucket is used up (quotaExceeded / uploadLimitExceeded)."""
    return bool(_quota_today(now).get("uploads_full"))


def uploads_left(now: datetime | None = None) -> int:
    return max(0, daily_uploads() - uploads_used(now))


def _bump(units: int = 0, uploads: int = 0, *, full_units: bool = False, full_uploads: bool = False) -> None:
    with _lock:
        day = pacific_now().date().isoformat()
        q = _read("quota.json") or {}
        same = q.get("day") == day
        used = int(q.get("used") or 0) if same else 0
        ups = int(q.get("uploads") or 0) if same else 0
        full = bool(q.get("uploads_full")) if same else False
        used = daily_quota() if full_units else used + units
        _write("quota.json", {"day": day, "used": used, "uploads": ups + uploads,
                              "uploads_full": full or full_uploads})


def spend(units: int) -> None:
    _bump(units=units)


def spend_upload() -> None:
    _bump(uploads=1)


DEFAULT_RESERVE = 300  # 1.2.52: units kept free for thumbnails, edits and deletes after the last upload


def quota_reserve() -> int:
    try:
        return max(0, min(5000, int(config.get("youtube_quota_reserve") if config.get("youtube_quota_reserve")
                                    is not None else DEFAULT_RESERVE)))
    except (TypeError, ValueError):
        return DEFAULT_RESERVE


def upload_room(now: datetime | None = None) -> int:
    """Units of the shared bucket still free today (thumbnails, edits, playlists; the reserve
    stays free for deletes). Uploads have their own bucket: uploads_left()."""
    return daily_quota() - quota_used(now) - quota_reserve()


def thumbnail_fits(now: datetime | None = None) -> bool:
    return upload_room(now) >= COST["thumbnail"]


def quota_view(now: datetime | None = None) -> dict:
    """Today's YouTube quota, honestly (1.2.75):

    mode "own"     the user's own Google project: its buckets are theirs alone, so
                   "uploads_left of uploads_limit" is exact (1 upload = 1 of 100 a day).
    mode "shared"  the built-in ClipShift client: one daily pool for EVERY user of it. This PC
                   only knows its own uploads ("mine_today"); "exact" is False and the UI says
                   "Shared daily pool" instead of a count ("pool" is always None since polish-1:
                   the prepared pool counter was removed)."""
    used = quota_used(now)
    limit = daily_quota()
    left = uploads_left(now)
    mode = client_mode()
    view = {"used": used, "limit": limit, "reserve": quota_reserve(),
            "uploads_left": left, "uploads_used": uploads_used(now), "uploads_limit": daily_uploads(),
            "uploads_left_with_thumbnail": min(left, max(0, upload_room(now)) // COST["thumbnail"]),
            "resets_at": next_reset(now).isoformat(timespec="seconds"),
            "deferred": len(deferred_list()),
            "mode": mode, "mine_today": my_uploads_today(now), "exhausted": uploads_exhausted(now),
            "cost_per_upload": COST["upload"], "exact": mode == "own", "pool": None}
    return view


def _reset_text() -> str:
    return next_reset().astimezone().strftime("%H:%M")


def quota_exceeded_text() -> tuple[str, str]:
    """The message for "no uploads left today", in the words of the client mode (1.2.75)."""
    if client_mode() == "shared":
        return ("Today's shared upload limit is used up.",
                f"It resets at {_reset_text()} (your time). Upload by hand now, or use your own Google "
                "client (Settings > YouTube > Advanced) for your own daily limit.")
    return (f"Today's YouTube uploads are used up ({daily_uploads()} a day).",
            f"Google resets them at midnight Pacific Time ({_reset_text()} here). Upload the rest by hand "
            "now, or put them on tomorrow.")


def check_upload_quota() -> None:
    if uploads_left() < 1:
        msg, hint = quota_exceeded_text()
        raise _err(msg, hint, reason="quotaExceeded")


def check_quota(units: int) -> None:
    if units > daily_quota() - quota_used():
        raise _err("Today's YouTube API quota is used up.",
                   f"Google's free API quota resets at midnight Pacific Time ({_reset_text()} here).",
                   reason="quotaExceeded")


# ------------------------------------------------------------------ deferred uploads (1.2.52)
# An upload asked for while today's quota is (nearly) used up waits in deferred.json and the
# publish scheduler starts it after Google's reset (midnight Pacific): "queued for tomorrow".


def deferred_list() -> list[dict]:
    data = _read("deferred.json") or {}
    items = data.get("items") if isinstance(data, dict) else None
    return [i for i in items or [] if isinstance(i, dict) and i.get("project_id") and i.get("clip_id")]


def defer_upload(project_id: str, clip_id: str, body: dict, now: datetime | None = None, soon: bool = False) -> dict:
    """soon (1.2.122): tried again at the next tick (its file is being made again), not after the next quota reset."""
    with _lock:
        items = [i for i in deferred_list() if (i["project_id"], i["clip_id"]) != (project_id, clip_id)]
        after = (now or datetime.now(timezone.utc)) if soon else next_reset(now)
        item = {"project_id": project_id, "clip_id": clip_id, "body": body,
                "after": after.isoformat(timespec="seconds"), "at": _now()}
        _write("deferred.json", {"items": (items + [item])[-200:]})
    return item


def take_due_deferred(now: datetime | None = None) -> list[dict]:
    """Deferred uploads whose day has come and that fit into today's room (removed from the file)."""
    now = now or datetime.now(timezone.utc)
    with _lock:
        items, due, keep = deferred_list(), [], []
        room = uploads_left(now)
        for i in items:
            try:
                after = datetime.fromisoformat(str(i.get("after")))
            except ValueError:
                after = now
            if after <= now and room >= 1:
                due.append(i)
                room -= 1
            else:
                keep.append(i)
        if due:
            _write("deferred.json", {"items": keep})
        return due


def cancel_deferred(project_id: str, clip_id: str) -> bool:
    with _lock:
        items = deferred_list()
        keep = [i for i in items if (i["project_id"], i["clip_id"]) != (project_id, clip_id)]
        if len(keep) != len(items):
            _write("deferred.json", {"items": keep})
        return len(keep) != len(items)


# ------------------------------------------------------------------ client + tokens


def load_client() -> dict | None:
    """The user's own OAuth client (advanced mode), or None."""
    return _read("client.json")


def _parse_client(data: Any) -> dict | None:
    """client_id / secret / project of an "installed" (Desktop app) client JSON, or of the flat
    form google_client.json uses. Google's Desktop clients list redirect_uris ["http://localhost"]
    (older ones also "urn:ietf:wg:oauth:2.0:oob"); that's fine: Desktop clients accept any
    loopback port on 127.0.0.1 / localhost, which is what the sign-in uses (ytconnect.py)."""
    if not isinstance(data, dict):
        return None
    body = data.get("installed") if isinstance(data.get("installed"), dict) else data
    cid = str(body.get("client_id") or "").strip()
    if not cid.endswith(".apps.googleusercontent.com"):
        return None
    pid = body.get("project_id")
    return {"client_id": cid, "client_secret": str(body.get("client_secret") or "").strip(),
            "project_id": str(pid) if isinstance(pid, (str, int)) and pid != "" else None}


# Google's state of the built-in client: testing (only invited test users, signed out after 7 days)
# | production (published, not verified: anyone after Google's warning screen, up to user_cap
# people) | in_review | verified. "unverified" (1.2.8 - 1.2.10) means production.
VERIFICATION = ("testing", "production", "in_review", "verified")


def shared_info() -> dict:
    """The built-in client's public facts: is it set up, Google's verification state, user cap.
    SHARKYCLIPS_SHARED_CLIENT may point at another JSON (tests, forks)."""
    path = shared_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        data = {}
    client = _parse_client(data)
    verification = data.get("verification")
    verification = verification if verification in VERIFICATION else "production"
    return {"available": client is not None, "client": client, "verification": verification,
            "user_cap": int(data.get("user_cap") or 100), "project_id": (client or {}).get("project_id")}


BUILTIN_NAME = "builtin_google_client.json"  # 1.2.104: written by the official installer build (CI secret)


def builtin_path() -> Path:
    """1.2.104: the official installer's own Google client (installer/windows/build_installer.py writes it
    from the CI secret SHARKYCLIPS_GOOGLE_CLIENT_JSON; the repo never has it). With it a normal user connects
    YouTube with one click: Connect -> Google sign-in -> Allow, no Google project of their own."""
    return Path(__file__).with_name(BUILTIN_NAME)


def shared_path() -> Path:
    """The built-in client: SHARKYCLIPS_SHARED_CLIENT (tests, forks), else a google_client.json in the settings
    folder (a dev PC / a rotated client wins), else the one the official installer ships."""
    env = os.environ.get("SHARKYCLIPS_SHARED_CLIENT")
    if env:
        return Path(env)
    mine = config.config_dir() / SHARED_NAME
    if mine.is_file() or not builtin_path().is_file():
        return mine
    return builtin_path()


def shared_client() -> dict | None:
    return shared_info()["client"]


def reload_shared() -> dict:
    """Settings > YouTube > "Reload Google client": read ~/.sharkyclips/google_client.json again
    (e.g. after rotating its secret) and say what that means for the current sign-in. Nothing is
    cached, so this only checks the file and reports; a broken file changes nothing."""
    path = shared_path()
    info = shared_info()
    tok = _token() or {}
    if path.is_file() and not info["available"]:
        raise _err("google_client.json in the settings folder isn't a valid Desktop app client.",
                   "Download the JSON of an OAuth client of type 'Desktop app' and save it as "
                   f"{path.name} in {path.parent}.", reason="bad_shared_client")
    want = tok.get("client_id")
    matches = bool(info["client"]) and (not want or info["client"]["client_id"] == want)
    return {"available": info["available"], "project_id": info["project_id"], "file": path.name,
            "connected": connected(),
            # the sign-in was made with this client (a new secret for the same client id keeps working)
            "token_ok": connected() and (matches or (load_client() or {}).get("client_id") == want),
            "needs_reconnect": connected() and bool(want) and not matches
                               and (load_client() or {}).get("client_id") != want}


def active_client() -> dict | None:
    """The client a new sign-in uses: the user's own one wins over the built-in one."""
    return load_client() or shared_client()


def client_mode() -> str | None:
    return "own" if load_client() else "shared" if shared_client() else None


def _client_for(tok: dict) -> dict:
    """The client a token was issued to (a refresh must use the same one)."""
    want = tok.get("client_id")
    for c in (load_client(), shared_client()):
        if c and (not want or c["client_id"] == want):
            return c
    return {}


def decode_client_bytes(raw: bytes) -> str:
    """A dropped / uploaded client file as text: UTF-8 with or without a BOM, or UTF-16 (what
    Windows Notepad saves as "Unicode"). Windows line endings are fine for JSON."""
    if raw[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def check_client_text(raw: str) -> dict:
    """Validate a pasted / dropped client_secret.json and explain any problem in plain words.
    Returns the parsed client (not saved)."""
    text = (raw or "").strip().lstrip("\ufeff")
    if not text:
        raise _err("That's empty.", "Drop the client_secret_....json file here, or paste its contents.",
                   reason="empty")
    if text.startswith("AIza"):
        raise _err("That's an API key, not an OAuth client.",
                   "ClipShift needs the OAuth client file: Google Auth Platform > Clients > your Desktop "
                   "app > Download JSON.", reason="api_key")
    if text.endswith(".apps.googleusercontent.com") and not any(c in text for c in " {\n"):
        raise _err("That's only the client ID.",
                   "Download the whole JSON file (it also holds the client secret): Clients > your "
                   "Desktop app > Download JSON.", reason="id_only")
    try:
        data = json.loads(text)
    except ValueError:
        raise _err("That isn't a JSON file.",
                   "Use the file Google downloads as client_secret_....json, unchanged.",
                   reason="not_json") from None
    if not isinstance(data, dict):
        raise _err("That isn't a Google OAuth client file.", reason="not_client")
    if data.get("type") == "service_account":
        raise _err("That's a service account key.",
                   "YouTube uploads need an OAuth client of type 'Desktop app' (Google Auth Platform > "
                   "Clients > Create client).", reason="service_account")
    if "web" in data and "installed" not in data:
        raise _err("This is a 'Web application' client.",
                   "Create an OAuth client of type 'Desktop app' instead (it allows the local "
                   "redirect ClipShift uses).", reason="web_client")
    client = _parse_client(data)
    if client is None:
        raise _err("That file has no Google OAuth client ID.",
                   "Download the JSON of an OAuth client of type 'Desktop app'.", reason="no_client_id")
    if not client["client_secret"]:
        raise _err("That file has no client secret.",
                   "Download the JSON again from Clients > your Desktop app > Download JSON.",
                   reason="no_secret")
    return client


def set_client(raw: str | bytes | dict) -> dict:
    """Store the user's own OAuth client (the JSON downloaded from Google Cloud Console)."""
    if isinstance(raw, dict):
        text = json.dumps(raw)
    elif isinstance(raw, bytes):
        text = decode_client_bytes(raw)
    else:
        text = str(raw)
    client = {**check_client_text(text), "saved_at": _now()}
    _write("client.json", client)
    _forget_token()  # a new client needs a new sign-in
    return client


def remove_client() -> None:
    """Back to the built-in client (easy mode): the own client's token goes too."""
    disconnect()
    (folder() / "client.json").unlink(missing_ok=True)


TOKEN_FILE = "token.enc"


def _token(conn: str | None = None) -> dict | None:
    cid = _current(conn)
    tok = ytaccounts.token(cid)
    if tok and not ytaccounts.token_path(cid).is_file():
        _write_token(tok, cid)  # 1.2.6 and older kept it as plain JSON: encrypt it now
    return tok


def _write_token(tok: dict, conn: str | None = None) -> None:
    ytaccounts.write_token(_current(conn), tok)


def _unlink_retry(path: Path, tries: int = 20) -> None:
    """Windows: a file another process has open for a moment (a reader thread, antivirus, the
    indexer) can't be deleted (WinError 32); wait a little and try again."""
    for i in range(tries):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.1)


def _forget_token(conn: str | None = None) -> None:
    cid = _current(conn)
    _unlink_retry(ytaccounts.token_path(cid))
    if cid == ytaccounts.DEFAULT:
        _unlink_retry(folder() / "token.json")
        secretstore.forget_key(folder())


def token_protection(conn: str | None = None) -> str | None:
    """How the stored token is protected: dpapi | keychain | file (None = no token)."""
    path = ytaccounts.token_path(_current(conn))
    return secretstore.protection(path) if path.is_file() else None


def connected(conn: str | None = None) -> bool:
    t = _token(conn)
    return bool(t and t.get("refresh_token"))


def status(conn: str | None = None) -> dict:
    cid = conn or ytaccounts.active()
    client = load_client()
    tok = _token(cid) or {}
    sh = shared_info()
    conn = connected(cid)
    return {"id": cid, "active": cid == ytaccounts.active(),
            "client": bool(client), "client_id": (client or {}).get("client_id"),
            "project_id": (client or {}).get("project_id"), "connected": conn,
            "mode": client_mode(), "ready": active_client() is not None,
            "shared": {k: sh[k] for k in ("available", "verification", "user_cap", "project_id")},
            "channel": tok.get("channel"), "channels": tok.get("channels") or [],
            "no_channel": conn and not tok.get("channel") and bool(tok.get("channel_checked")),
            "create_channel_url": CREATE_CHANNEL_URL, "signed_out": signed_out(cid),
            "connected_at": tok.get("connected_at"),
            "quota": quota_view(), "scopes": list(SCOPES),
            "manage": can_manage(cid), "uploads_locked": uploads_locked(cid), "lock": lock_state(cid),
            "token_protection": token_protection(cid) if conn else None,
            "connections": ytaccounts.list_connections()}


def signed_out(conn: str | None = None) -> dict | None:
    """Google signed ClipShift out (revoked / expired): {at, channel, reason} until reconnected."""
    if connected(conn):
        return None
    return _cread("signed_out.json", conn)


def dismiss_signed_out(conn: str | None = None) -> None:
    (_dir(conn) / "signed_out.json").unlink(missing_ok=True)


def can_manage(conn: str | None = None) -> bool:
    """The token may change / delete our videos and use playlists (connected with 1.2.7+)."""
    tok = _token(conn) or {}
    return connected(conn) and SCOPE_MANAGE in str(tok.get("scope") or "").split()


def uploads_locked(conn: str | None = None) -> dict | None:
    st = lock_state(conn)
    return {"at": st["at"], "video_id": st["video_id"]} if st["state"] == "locked" else None


def lock_state(conn: str | None = None) -> dict:
    """Are uploads forced to private? locked = seen it happen, unlocked = an upload really went
    public / unlisted, unknown = no upload told us yet (a new, unaudited project starts locked)."""
    lock, free = _cread("locked.json", conn), _cread("unlocked.json", conn)
    if lock and (not free or str(lock.get("at")) >= str(free.get("at"))):
        return {"state": "locked", "at": lock.get("at"), "video_id": lock.get("video_id")}
    if free:
        return {"state": "unlocked", "at": free.get("at"), "video_id": free.get("video_id")}
    return {"state": "unknown", "at": None, "video_id": None}


def mark_locked(video_id: str, conn: str | None = None) -> None:
    """A video we asked to be public / unlisted came back private: Google locks this project's uploads."""
    if lock_state(conn)["state"] != "locked":
        _cwrite("locked.json", {"at": _now(), "video_id": video_id}, conn)
        (_dir(conn) / "unlocked.json").unlink(missing_ok=True)


def mark_unlocked(video_id: str, conn: str | None = None) -> None:
    """One of our uploads is public / unlisted on YouTube: the project isn't locked (any more)."""
    if lock_state(conn)["state"] != "unlocked":
        _cwrite("unlocked.json", {"at": _now(), "video_id": video_id}, conn)
        (_dir(conn) / "locked.json").unlink(missing_ok=True)


def auth_url(redirect_uri: str, *, new: bool = False) -> str:
    """`new=True`: this sign-in becomes an ADDED channel (1.2.110), not a replacement of the
    active one. Google's account chooser is shown either way, so the user can pick the brand
    channel / Google account to connect."""
    client = active_client()
    if not client:
        raise _err("YouTube sign-in isn't set up in this build.",
                   "Use Settings > YouTube > Advanced to connect with your own Google project.",
                   reason="no_client")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    with _lock:
        for k in [k for k, v in _pending.items() if time.time() - v["created"] > 3600]:  # (ytconnect forgets it when its page closes)
            _pending.pop(k, None)
        _pending[state] = {"verifier": verifier, "redirect_uri": redirect_uri, "created": time.time(),
                           "client_id": client["client_id"], "new": bool(new)}
    # select_account: always show Google's account / channel chooser (wrong account, several
    # channels); consent: always get a refresh token.
    q = {"client_id": client["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
         "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "select_account consent",
         "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
         "include_granted_scopes": "true"}
    return url(AUTH_URL) + "?" + urllib.parse.urlencode(q)


def forget_pending(state: str | None) -> None:
    with _lock:
        _pending.pop(state or "", None)


def is_pending(state: str | None) -> bool:
    return bool(state) and state in _pending


def finish_auth(code: str, state: str) -> dict:
    with _lock:
        pend = _pending.pop(state, None)
    if pend is None:
        raise _err("This sign-in link has expired.", "Click Connect YouTube again.", reason="expired")
    client = next((c for c in (load_client(), shared_client())
                   if c and c["client_id"] == pend.get("client_id")), None) or active_client() or {}
    res = _http().post(url(TOKEN_URL), data={
        "code": code, "client_id": client.get("client_id"), "client_secret": client.get("client_secret"),
        "redirect_uri": pend["redirect_uri"], "grant_type": "authorization_code",
        "code_verifier": pend["verifier"]}, timeout=30)
    data = _json(res)
    if res.status_code != 200 or "refresh_token" not in data:
        hint = ("Check that your Google account is a test user of your OAuth app (Advanced, step 3)."
                if load_client() else "Try again in a minute.")
        raise _err("Google refused the sign-in: "
                   f"{data.get('error_description') or data.get('error') or res.status_code}", hint, reason="token")
    tok = {"access_token": data["access_token"], "refresh_token": data["refresh_token"],
           "expires_at": time.time() + int(data.get("expires_in") or 3600) - 60,
           "scope": data.get("scope"), "connected_at": _now(), "client_id": client.get("client_id")}
    if pend.get("new"):
        return _finish_new_connection(tok)
    cid = ytaccounts.active()
    _write_token(tok, cid)
    dismiss_signed_out(cid)
    (_dir(cid) / "playlists.json").unlink(missing_ok=True)
    _forget_picture()
    _refresh_channels(tok, cid)
    return status(cid)


def _finish_new_connection(tok: dict) -> dict:
    """A new channel: read its YouTube channel with a temporary connection, then store it under
    the channel id (signing the same channel in again replaces its token, never duplicates it)."""
    tmp = "_new-" + secrets.token_hex(6)
    _write_token(tok, tmp)
    try:
        _refresh_channels(tok, tmp)
        ready = _token(tmp) or tok
        found = list(ready.get("channels") or [])
    finally:
        ytaccounts.remove(tmp)
    if not found:
        raise _err("This Google account has no YouTube channel yet.",
                   "Create a channel on YouTube first, then connect it here.", reason="no_channel")
    cid = ytaccounts.add(ready, found[0], make_active=True)
    _forget_picture()
    return status(cid)


def _forget_picture() -> None:
    """Another account / channel: its picture is fetched again when it is shown."""
    from . import platforms

    platforms.avatar_path("youtube").unlink(missing_ok=True)


def _refresh_channels(tok: dict | None = None, conn: str | None = None) -> dict:
    """Ask YouTube which channel(s) this sign-in may upload to. An API error (e.g. the API is off
    in the user's own project) is raised; the token stays."""
    found = channels(conn)
    tok = _token(conn) or tok or {}  # channels() may have refreshed the access token meanwhile
    tok["channels"] = found
    tok["channel_checked"] = True
    keep = (tok.get("channel") or {}).get("id")
    tok["channel"] = next((c for c in found if c["id"] == keep), found[0] if found else None)
    _write_token(tok, conn)
    return tok


def recheck_channel(conn: str | None = None) -> dict:
    """After the user made a YouTube channel: look again."""
    if not connected(conn):
        raise _err("YouTube isn't connected.", reason="not_connected")
    _refresh_channels(conn=conn)
    return status(conn)


def select_channel(channel_id: str, conn: str | None = None) -> dict:
    """Several channels listed for the account: the one ClipShift shows."""
    tok = _token(conn) or {}
    pick = next((c for c in tok.get("channels") or [] if c["id"] == channel_id), None)
    if pick is None:
        raise _err("That channel isn't on this Google account.", reason="channel")
    tok["channel"] = pick
    tok["channel_picked"] = True
    _write_token(tok, conn)
    try:  # 1.2.110: the connections list shows the channel this sign-in now works for
        ytaccounts.update(_current(conn), channel=pick, label=pick.get("title") or "")
    except OSError:
        pass
    _forget_picture()
    return status(conn)


def disconnect(conn: str | None = None) -> None:
    cid = _current(conn)
    tok = _token(cid)
    if tok and tok.get("refresh_token"):
        try:
            _http().post(url(REVOKE_URL), params={"token": tok["refresh_token"]}, timeout=10)
        except Exception:  # noqa: BLE001 - offline: forget it locally anyway
            pass
    _forget_token(cid)
    dismiss_signed_out(cid)  # the user chose this: no "signed out" banner
    (_dir(cid) / "playlists.json").unlink(missing_ok=True)
    ytaccounts.remove(cid, strict=True)
    from . import ytdata

    # YouTube API policy: access revoked -> the fetched numbers go too. With other channels
    # still connected, the numbers of those stay (their tokens are still valid).
    if not any(c.get("connected") for c in ytaccounts.list_connections()):
        ytdata.purge(all_=True)


def access_token(conn: str | None = None) -> str:
    with _lock:
        tok = _token(conn)
        if not tok or not tok.get("refresh_token"):
            raise _err("YouTube isn't connected.", "Settings > YouTube > Connect YouTube.", reason="not_connected")
        if tok.get("access_token") and time.time() < float(tok.get("expires_at") or 0):
            return tok["access_token"]
        client = _client_for(tok)
        if not client:  # the client it was made with is gone
            _signed_out(tok, "client_removed", conn)
            raise _err("YouTube isn't connected.", "Connect YouTube again.", reason="signed_out")
        res = _http().post(url(TOKEN_URL), data={
            "client_id": client.get("client_id"), "client_secret": client.get("client_secret"),
            "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}, timeout=30)
        data = _json(res)
        if res.status_code != 200:
            if data.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client"):
                _signed_out(tok, str(data.get("error")), conn)
                why = "Google ends the sign-in when you remove access in your Google account"
                if load_client() and client.get("client_id") == load_client().get("client_id"):
                    why += ", and after 7 days if your own Google project is still in 'Testing'"
                raise _err("YouTube signed ClipShift out.", f"Click Reconnect: it takes a few seconds. ({why}.)",
                           reason="signed_out", status=res.status_code)
            raise _err(f"Could not refresh the YouTube sign-in ({data.get('error') or res.status_code}).",
                       reason="refresh_failed", status=res.status_code)
        tok["access_token"] = data["access_token"]
        tok["expires_at"] = time.time() + int(data.get("expires_in") or 3600) - 60
        _write_token(tok, conn)
        return tok["access_token"]


FRESH_EVERY_S = 6 * 3600
_fresh: dict[str, float] = {}


def keep_fresh(now: float | None = None, conn: str | None = None) -> str | None:
    """1.2.103 background: renew the access token every few hours (silently). If Google ended the
    sign-in (removed access, or 7 days passed while the Google app is in "Testing"), this notices it
    BEFORE a share: the app asks for the one-click reconnect, and shares wait in the queue meanwhile.
    Returns "refreshed" | "signed_out" | "failed" | None (nothing to do)."""
    cid = conn or ytaccounts.active()
    now = time.time() if now is None else now
    if not connected(cid) or now - _fresh.get(cid, 0.0) < FRESH_EVERY_S:
        return None
    _fresh[cid] = now
    _expire_access(cid)
    try:
        access_token(cid)
        return "refreshed"
    except ClipShiftError as exc:
        return "signed_out" if getattr(exc, "reason", None) == "signed_out" else "failed"


def _signed_out(tok: dict, reason: str, conn: str | None = None) -> None:
    """Forget a dead token but remember whose it was, for the one-click reconnect banner."""
    try:
        _forget_token(conn)
    except OSError:  # still locked after the retries: the sign-out is noted anyway (the
        pass  # caller raises the "connect again" error; the dead token is useless without access)
    _cwrite("signed_out.json", {"at": _now(), "channel": tok.get("channel"), "reason": reason}, conn)


def _expire_access(conn: str | None = None) -> None:
    with _lock:
        tok = _token(conn)
        if tok:
            tok["expires_at"] = 0
            _write_token(tok, conn)


def _err(message: str, hint: str | None = None, *, reason: str | None = None,
         status: int | None = None) -> ClipShiftError:
    """A user-facing error that also says why (the publish scheduler decides retry / fix by it)."""
    e = ClipShiftError(message, hint)
    e.reason = reason  # type: ignore[attr-defined]
    e.status = status  # type: ignore[attr-defined]
    return e


def _json(res: Any) -> dict:
    try:
        d = res.json()
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _api_error(res: Any, what: str) -> ClipShiftError:
    data = _json(res)
    err = data.get("error") or {}
    reason = ""
    if isinstance(err, dict):
        reason = ((err.get("errors") or [{}])[0]).get("reason") or err.get("status") or ""
        msg = err.get("message") or str(res.status_code)
    else:
        msg = str(err)
    hints = {
        "quotaExceeded": "Google's daily API quota is used up; it resets at midnight Pacific Time.",
        "uploadLimitExceeded": "YouTube's own daily upload limit for this channel is reached. Upload the rest by "
                               "hand in YouTube Studio, or put them on tomorrow.",
        "youtubeSignupRequired": "This Google account has no YouTube channel yet: create one on youtube.com.",
        "forbidden": "Is the YouTube Data API v3 enabled in your Google Cloud project (Advanced, step 2)?",
        "accessNotConfigured": "Enable the YouTube Data API v3 in your Google Cloud project (Advanced, step 2).",
        "SERVICE_DISABLED": "Enable the YouTube Data API v3 in your Google Cloud project (Advanced, step 2).",
        "PERMISSION_DENIED": "Is the YouTube Data API v3 enabled in your Google Cloud project (Advanced, step 2)?",
        "invalidPublishAt": "The scheduled time must be in the future.",
        "insufficientPermissions": "Reconnect YouTube in Settings so ClipShift may manage your scheduled videos.",
        "ACCESS_TOKEN_SCOPE_INSUFFICIENT": "Reconnect YouTube in Settings so ClipShift may manage your scheduled videos.",
        "videoNotFound": "The video isn't on YouTube any more.",
    }
    if reason in ("quotaExceeded", "uploadLimitExceeded") and what == "upload":
        _bump(full_uploads=True)  # Google says today's uploads are gone: show 0 left until the reset
        if reason == "quotaExceeded":
            msg, hint = quota_exceeded_text()
            return _err(msg, hint, reason=reason, status=getattr(res, "status_code", None))
    elif reason == "quotaExceeded":
        _bump(full_units=True)
    return _err(f"YouTube {what} failed: {msg}"[:400], hints.get(reason), reason=reason or None,
                status=getattr(res, "status_code", None))


def _get(path: str, params: dict, conn: str | None = None) -> dict:
    return _call("GET", path, params, cost=COST["list"], what="request", conn=conn)


def _call(method: str, path: str, params: dict, body: dict | None = None, *, cost: int, what: str,
          base: str = API, ok: tuple[int, ...] = (200,), conn: str | None = None) -> dict:
    """One Data API call; an expired access token is refreshed once and the call repeated."""
    if cost > 1:
        check_quota(cost)
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {access_token(conn)}"}
        kw: dict = {"params": params, "headers": headers, "timeout": 30}
        if body is not None:
            headers["Content-Type"] = "application/json; charset=UTF-8"
            kw["data"] = json.dumps(body)
        res = getattr(_http(), method.lower())(f"{url(base)}/{path}", **kw)
        if res.status_code == 401 and attempt == 1:
            _expire_access(conn)
            continue
        spend(cost)
        if res.status_code not in ok:
            raise _api_error(res, what)
        return _json(res)
    raise _err(f"YouTube {what} failed: signed out.", reason="signed_out", status=401)


def channels(conn: str | None = None) -> list[dict]:
    """The YouTube channel(s) of the signed-in account (empty: the account has no channel yet)."""
    items = _get("channels", {"part": "snippet", "mine": "true", "maxResults": 50}, conn=conn).get("items") or []
    out = []
    for it in items:
        sn = it.get("snippet") or {}
        out.append({"id": it.get("id"), "title": sn.get("title"),
                    "thumbnail": ((sn.get("thumbnails") or {}).get("default") or {}).get("url")})
    return out


def channel(conn: str | None = None) -> dict | None:
    found = channels(conn)
    return found[0] if found else None


# ------------------------------------------------------------------ upload


def clean_text(text: str, limit: int) -> str:
    """YouTube rejects < and > in titles / descriptions."""
    text = (text or "").replace("<", "‹").replace(">", "›").strip()
    return text[:limit]


def clean_tags(tags: list[str]) -> list[str]:
    out: list[str] = []
    total = 0
    for t in tags:
        t = clean_text(str(t).lstrip("#").strip(), 100).replace(",", " ")
        if not t or t.lower() in (x.lower() for x in out):
            continue
        cost = len(t) + (2 if " " in t else 0) + (1 if out else 0)
        if total + cost > 480:  # YouTube: 500 characters for all tags
            break
        out.append(t)
        total += cost
    return out


def with_shorts_tag(title: str, description: str, limit: int = 4900) -> str:
    """1.2.108: a Short says #Shorts once, in its title or its description (as the channel's style has it);
    when neither does, it ends the description (before the channel's socials block)."""
    from .edit import brand

    if re.search(r"#shorts(?!\w)", f"{title}\n{description}", re.I):
        return description
    body, block = brand.split_socials((description or "").strip())
    tail = f"\n\n{block}" if block else ""
    body = body.rstrip()
    last = body.rsplit("\n", 1)[-1].split()
    sep = "" if not body else " " if last and all(w.startswith("#") for w in last) else "\n\n"  # next to the hashtags
    return f"{body[:max(0, limit - len(tail) - 9)]}{sep}#Shorts{tail}"


def with_note(description: str, note: str | None, limit: int = 4900) -> str:
    """The description with `note` as its last paragraph (once; never cut off by the length limit),
    or just before the channel's socials block when the description ends with one."""
    from .edit import brand

    description = (description or "").strip()
    if not note or note in description:
        return description
    body, block = brand.split_socials(description)
    tail = f"\n\n{block}" if block else ""
    room = limit - len(note) - 2 - len(tail)
    return f"{body[:max(0, room)].rstrip()}\n\n{note}{tail}".strip()


def censor_text(text: str, lang: str | None) -> str:
    """1.2.31: every swear in an uploaded title / description / caption is censored ("S*KTİR"),
    whatever wrote it (the AI, the user, an old saved text). Links are left alone."""
    from .titles import style

    lang = lang or languages.content_language()
    out = []
    for part in re.split(r"(https?://\S+)", text or ""):
        out.append(part if part.startswith(("http://", "https://")) else style.clean_public_text(part, lang))
    return "".join(out)


def _has_swear(text: str, lang: str | None) -> bool:
    return censor_text(str(text), lang) != str(text)


def build_body(title: str, description: str, tags: list[str], privacy: str, publish_at: str | None,
               made_for_kids: bool, category: str = "20", language: str | None = None,
               synthetic: bool = False, audio_language: str | None = None) -> dict:
    """`synthetic`: tell YouTube the video has altered / synthetic content (status.containsSyntheticMedia)."""
    if privacy not in PRIVACY:
        raise ClipShiftError(f"Unknown privacy '{privacy}'.")
    title = clean_text(censor_text(title, language), 100)
    if not title:
        raise ClipShiftError("The video needs a title.")
    description = censor_text(description, language)
    tags = [t for t in tags if not _has_swear(t, language)]
    status: dict = {"privacyStatus": privacy, "selfDeclaredMadeForKids": bool(made_for_kids),
                    "embeddable": True}
    if synthetic:
        status["containsSyntheticMedia"] = True
    if publish_at:
        try:
            when = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        except ValueError:
            raise ClipShiftError("Unknown date format for the scheduled time.") from None
        if when.tzinfo is None:
            when = when.astimezone()  # the browser sends local time
        if when <= datetime.now(timezone.utc) + timedelta(minutes=2):
            raise _err("The scheduled time must be in the future.", reason="invalidPublishAt")
        status["privacyStatus"] = "private"  # YouTube: scheduled videos are private until publishAt
        status["publishAt"] = when.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    snippet = {"title": title, "description": clean_text(description, 4900), "tags": clean_tags(tags),
               "categoryId": category}
    # #1c / #5c: the metadata language is the content language (never a silent default);
    # the audio language is what is spoken in the video (the transcript), when known.
    language = language or languages.content_language()
    loc = languages.publish_locale(language)
    if loc:
        snippet["defaultLanguage"] = loc
    audio = languages.publish_locale(audio_language) if audio_language else None
    if audio or loc:
        snippet["defaultAudioLanguage"] = audio or loc
    return {"snippet": snippet, "status": status}


def _sessions() -> dict:
    return _cread("sessions.json") or {}


def _save_session(key: str, uri: str | None) -> None:
    with _lock:
        s = {k: v for k, v in _sessions().items() if time.time() - v.get("created", 0) < 6 * 86400}
        if uri:
            s[key] = {"uri": uri, "created": time.time()}
        else:
            s.pop(key, None)
        _cwrite("sessions.json", s)


def upload(path: Path, body: dict, key: str, on_progress: Callable[[float], None] | None = None,
           checkpoint: Callable[[], None] | None = None) -> dict:
    """Resumable upload. `key` identifies this upload (restart = continue). Returns the video."""
    requests = _http()
    size = path.stat().st_size
    mime = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}.get(path.suffix.lower(),
                                                                                      "video/*")
    saved = _sessions().get(key)
    uri = saved["uri"] if saved else None
    offset = 0
    if uri:  # ask how much arrived before the restart
        res = requests.put(uri, headers={"Authorization": f"Bearer {access_token()}", "Content-Length": "0",
                                         "Content-Range": f"bytes */{size}"}, timeout=60)
        if res.status_code in (200, 201):
            _save_session(key, None)
            return _json(res)
        if res.status_code == 308:
            rng = res.headers.get("Range")
            offset = int(rng.split("-")[1]) + 1 if rng else 0
        else:
            uri = None
    if not uri:
        check_upload_quota()
        for attempt in (1, 2):
            res = requests.post(f"{url(UPLOAD_API)}/videos", params={"uploadType": "resumable", "part": "snippet,status"},
                                headers={"Authorization": f"Bearer {access_token()}",
                                         "Content-Type": "application/json; charset=UTF-8",
                                         "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": mime},
                                data=json.dumps(body), timeout=60)
            if res.status_code != 401 or attempt == 2:
                break
            _expire_access()  # the access token ran out early: refresh it and ask again
        if res.status_code != 200 or not res.headers.get("Location"):
            raise _api_error(res, "upload")
        spend_upload()
        uri = res.headers["Location"]
        _save_session(key, uri)
    errors = 0
    with open(path, "rb") as f:
        while True:
            if checkpoint:
                checkpoint()
            f.seek(offset)
            chunk = f.read(CHUNK)
            end = offset + len(chunk) - 1
            try:
                res = requests.put(uri, data=chunk, timeout=300, headers={
                    "Authorization": f"Bearer {access_token()}", "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{size}"})
            except requests.RequestException:
                res = None
            if res is not None and res.status_code in (200, 201):
                _save_session(key, None)
                if on_progress:
                    on_progress(1.0)
                return _json(res)
            if res is not None and res.status_code == 308:
                rng = res.headers.get("Range")
                offset = int(rng.split("-")[1]) + 1 if rng else 0
                errors = 0
                if on_progress:
                    on_progress(offset / size)
                continue
            if res is not None and res.status_code in (400, 403, 404):
                _save_session(key, None)
                raise _api_error(res, "upload")
            if res is not None and res.status_code == 401:
                _expire_access()
            errors += 1  # 5xx / network / expired token: wait, ask where we are, go on
            if errors > 8:
                raise _err("The upload kept failing (network or YouTube trouble).",
                           "Retry it from the queue; it continues where it stopped.", reason="network")
            time.sleep(min(60, 2 ** errors))
            try:
                st = requests.put(uri, headers={"Authorization": f"Bearer {access_token()}", "Content-Length": "0",
                                                "Content-Range": f"bytes */{size}"}, timeout=60)
                if st.status_code in (200, 201):
                    _save_session(key, None)
                    return _json(st)
                if st.status_code == 308:
                    rng = st.headers.get("Range")
                    offset = int(rng.split("-")[1]) + 1 if rng else 0
            except requests.RequestException:
                pass


def set_thumbnail(video_id: str, image: Path) -> None:
    check_quota(COST["thumbnail"])
    mime = "image/png" if image.suffix.lower() == ".png" else "image/jpeg"
    res = _http().post(f"{url(UPLOAD_API)}/thumbnails/set", params={"videoId": video_id},
                       headers={"Authorization": f"Bearer {access_token()}", "Content-Type": mime},
                       data=image.read_bytes(), timeout=120)
    spend(COST["thumbnail"])
    if res.status_code != 200:
        err = _api_error(res, "thumbnail")
        raise ClipShiftError(err.message, err.hint or "Custom thumbnails need a verified channel "
                                                        "(youtube.com/verify, free).")


def video_stats(ids: list[str]) -> dict[str, dict]:
    """Views, likes, privacy and publish time of our own videos (1 unit per 50 videos)."""
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 50):
        data = _get("videos", {"part": "statistics,status,snippet", "id": ",".join(ids[i:i + 50]),
                               "maxResults": 50})
        for it in data.get("items") or []:
            st, stat, sn = it.get("status") or {}, it.get("statistics") or {}, it.get("snippet") or {}
            out[it["id"]] = {"views": int(stat.get("viewCount") or 0),
                             "likes": int(stat["likeCount"]) if "likeCount" in stat else None,
                             "privacy": st.get("privacyStatus"), "published_at": sn.get("publishedAt"),
                             "upload_status": st.get("uploadStatus")}
    return out


# ------------------------------------------------------------------ manage videos + playlists


def _need_manage() -> None:
    if not can_manage():
        raise _err("ClipShift may only upload to this channel so far.",
                   "Reconnect YouTube in Settings once: scheduling, cancelling and playlists need the "
                   "'manage your YouTube videos' permission.", reason="scope")


def update_video(video_id: str, snippet: dict | None = None, status: dict | None = None) -> dict:
    """Change an uploaded video: snippet (title, description, tags, category, language) and / or
    status (privacy, publishAt). YouTube replaces the whole part, so send complete parts."""
    _need_manage()
    parts = [p for p, v in (("snippet", snippet), ("status", status)) if v is not None]
    if not parts:
        return {}
    body: dict = {"id": video_id}
    if snippet is not None:
        body["snippet"] = snippet
    if status is not None:
        body["status"] = status
    return _call("PUT", "videos", {"part": ",".join(parts)}, body, cost=COST["update"], what="update")


def delete_video(video_id: str) -> bool:
    """Delete one of our videos (cancel a scheduled upload). False = it was already gone."""
    _need_manage()
    try:
        _call("DELETE", "videos", {"id": video_id}, cost=COST["delete"], what="delete", ok=(200, 204))
    except ClipShiftError as exc:
        if getattr(exc, "status", None) == 404:
            return False
        raise
    return True


def playlists(refresh: bool = False) -> list[dict]:
    """The channel's playlists (cached 10 minutes; 1 unit per 50)."""
    cached = _cread("playlists.json")
    if cached and not refresh and time.time() - float(cached.get("at") or 0) < 600:
        return cached.get("items") or []
    out: list[dict] = []
    page = None
    for _ in range(10):
        params = {"part": "snippet,status,contentDetails", "mine": "true", "maxResults": 50}
        if page:
            params["pageToken"] = page
        data = _get("playlists", params)
        for it in data.get("items") or []:
            sn = it.get("snippet") or {}
            out.append({"id": it.get("id"), "title": sn.get("title") or "",
                        "privacy": (it.get("status") or {}).get("privacyStatus"),
                        "count": (it.get("contentDetails") or {}).get("itemCount")})
        page = data.get("nextPageToken")
        if not page:
            break
    _cwrite("playlists.json", {"at": time.time(), "items": out})
    return out


def create_playlist(title: str, privacy: str = "public") -> dict:
    _need_manage()
    title = clean_text(title, 150)
    if not title:
        raise ClipShiftError("The playlist needs a name.")
    privacy = privacy if privacy in PRIVACY else "public"
    data = _call("POST", "playlists", {"part": "snippet,status"},
                 {"snippet": {"title": title}, "status": {"privacyStatus": privacy}},
                 cost=COST["playlist"], what="playlist")
    item = {"id": data.get("id"), "title": title, "privacy": privacy, "count": 0}
    cached = _cread("playlists.json") or {"at": time.time(), "items": []}
    cached["items"] = [i for i in cached.get("items") or [] if i.get("id") != item["id"]] + [item]
    _cwrite("playlists.json", cached)
    return item


def add_to_playlist(playlist_id: str, video_id: str) -> None:
    _need_manage()
    _call("POST", "playlistItems", {"part": "snippet"},
          {"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}},
          cost=COST["playlist"], what="playlist")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mark_synced() -> None:
    _cwrite("sync.json", {"at": time.time()})


def last_synced() -> float:
    return float((_read("sync.json") or {}).get("at") or 0)
