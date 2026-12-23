"""1.2.119 Free one-click sharing with the user's OWN key (an extra way, never needed).

  zernio      Instagram + TikTok   https://api.zernio.com/v2 (its first 2 accounts are free, unlimited posts)
  uploadpost  Facebook Page        https://api.upload-post.com (free: 10 uploads a month, no TikTok)

The user makes a free account there, connects the platforms there and pastes the key into Settings > Accounts.
No key of SharkyClips is in the app and nothing goes to these services without the user's own key. The key is
encrypted on this computer (secretstore.py: DPAPI on Windows), only ever sent in the Authorization header of
the service itself, and never shown, logged or put into a report (redact.py).

Every call below is in the services' own documentation (read 2026-12-20: docs.zernio.com, docs.upload-post.com).
Errors are ServiceError: `code` says what happened in one word (the UI has a plain sentence for each), `sure`
says whether it is certain that nothing was posted. Only then may the post go the helped way instead: the same
video never goes out twice.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, urlparse

from . import config, secretstore
from .errors import ClipShiftError

SERVICES = {
    "zernio": {"name": "Zernio", "platforms": ("reels", "tiktok"), "signup": "https://zernio.com/signup",
               "connect": "https://zernio.com/dashboard/connections", "keys": "https://zernio.com/dashboard/api-keys",
               "privacy": "https://zernio.com/privacy-policy", "terms": "https://zernio.com/tos"},
    "uploadpost": {"name": "Upload-Post", "platforms": ("facebook",), "signup": "https://app.upload-post.com/signup",
                   "connect": "https://app.upload-post.com/manage-users", "keys": "https://app.upload-post.com/api-keys",
                   "privacy": "https://www.upload-post.com/data-and-privacy-policy/",
                   "terms": "https://www.upload-post.com/terms-of-use/"},
}
OF = {p: s for s, d in SERVICES.items() for p in d["platforms"]}
ZERNIO_NAME = {"reels": "instagram", "tiktok": "tiktok"}
# what each service takes for one video (its own documentation); a bigger file is made smaller before it is sent
MAX_BYTES = {"reels": 300 * 1000**2, "tiktok": 4 * 1000**3, "facebook": 1000**3}
COVER_MAX = 8 * 1000**2
CHECK_EVERY_S = 6 * 3600
TIMEOUT = (10, 40)
ProgressFn = Callable[[float], None]

# message + hint in English; the UI shows its own sentence for the code (locales: svc.why_<code>)
TEXT = {
    "bad_key": ("This key doesn't work.", "Copy the key once more and paste it again."),
    "offline": ("There is no internet connection.", "Check the connection and try again."),
    "down": ("The service isn't answering right now.", "Try again in a few minutes."),
    "limit": ("The free posts are used up for now.", "They come back by themselves."),
    "payment": ("The service asks for a payment.", "Two accounts are free. Disconnect the extra ones there."),
    "personal": ("This Instagram account is a personal one.",
                 "Switch it to a business or creator account in the Instagram app (free, one minute)."),
    "reconnect": ("The account is signed out at the service.", "Connect it there once more."),
    "no_account": ("This platform isn't connected at the service yet.", "Connect it there, then try again."),
    "no_page": ("There is no Facebook Page on this account.", "Facebook only takes videos for a Page."),
    "too_big": ("The video is too big for the service.", None),
    "too_long": ("The video is too long for this account.", None),
    "check_first": ("The platform stopped this post.", "Look at your account first: it may still appear there."),
    "refused": ("The platform didn't take the video.", None),
    "upload": ("The video didn't arrive at the service.", "Check the connection and try again."),
    "unsure": ("No clear answer yet.", "SharkyClips keeps looking by itself."),
}


class ServiceError(ClipShiftError):
    """`sure`: nothing was posted for certain. `transient`: the same call may work in a moment."""

    def __init__(self, code: str, detail: str | None = None, sure: bool = True, transient: bool = False,
                 retry_after: float | None = None, http: int | None = None):
        msg, hint = TEXT.get(code, TEXT["refused"])
        super().__init__(msg, hint, code=code)
        from .redact import redact

        self.detail = redact(detail)[:300] if detail else None
        self.sure, self.transient, self.retry_after, self.http = sure, transient, retry_after, http
        self.kind = "fatal"
        self.data: dict = {}


# ===================================================================== the key


_keys = threading.Lock()  # held only while the small key file is read and written, never during a call


def _folder(service: str) -> Path:
    return config.config_dir() / "services" / service


def _path(service: str) -> Path:
    if service not in SERVICES:
        raise ClipShiftError("Unknown service.")
    return _folder(service) / "key.enc"


def load(service: str) -> dict:
    return secretstore.load(_path(service)) or {}


def _save(service: str, data: dict) -> None:
    _folder(service).mkdir(parents=True, exist_ok=True)
    secretstore.save(_path(service), data)


def forget(service: str) -> None:
    """Disconnect: the key and the accounts read with it leave this computer."""
    with _keys:
        _path(service).unlink(missing_ok=True)


def _change(service: str, key: str, fn: Callable[[dict], dict]) -> bool:
    """Write something about `key`, but only while it is still the stored one: a slow check must never bring a
    key back after Disconnect, nor put the old one over a new one."""
    with _keys:
        d = load(service)
        if d.get("key") != key:
            return False
        _save(service, fn(d))
        return True


def clean_key(key: str) -> str:
    """What people really paste: quotes, spaces, "Bearer ...", a line break at the end."""
    k = str(key or "").strip().strip("\"'`").strip()
    k = re.sub(r"(?i)^(authorization\s*:\s*)?(bearer|apikey)\s+", "", k).strip()
    if not k or len(k) > 4000 or re.search(r"\s", k) or not k.isascii() or not k.isprintable():
        raise ServiceError("bad_key")
    return k


# ===================================================================== calls


def _base(service: str) -> str:
    env, default = {"zernio": ("SHARKYCLIPS_ZERNIO_ENDPOINT", "https://api.zernio.com/v2"),
                    "uploadpost": ("SHARKYCLIPS_UPLOADPOST_ENDPOINT", "https://api.upload-post.com")}[service]
    url = os.environ.get(env)
    if not url:
        return default
    if (urlparse(url).hostname or "") not in ("127.0.0.1", "localhost", "::1"):
        raise ClipShiftError(f"{env} may only point at this computer.")
    return url.rstrip("/")


def _headers(service: str, key: str, **more: str) -> dict:
    word = "Bearer" if service == "zernio" else "Apikey"
    return {"Authorization": f"{word} {key}", "Accept": "application/json", "User-Agent": "SharkyClips", **more}


def _send(method: str, url: str, sure: bool = True, **kw):
    """One request; a broken connection becomes a ServiceError. `sure=False`: a post may have gone through."""
    import requests

    try:
        return requests.request(method, url, timeout=kw.pop("timeout", TIMEOUT), allow_redirects=False, **kw)
    except requests.exceptions.ConnectTimeout as exc:
        raise ServiceError("down", type(exc).__name__, transient=True) from exc
    except requests.ConnectionError as exc:
        # never reached the service (no name, refused): certain. Cut off while talking: only as certain as the caller is
        never = any(x in repr(exc) for x in ("NameResolution", "getaddrinfo", "NewConnection", "refused"))
        gone = any(x in repr(exc) for x in ("NameResolution", "getaddrinfo", "unreachable"))
        raise ServiceError("offline" if gone else "down", type(exc).__name__, sure=sure or never, transient=True) from exc
    except requests.RequestException as exc:
        raise ServiceError("down", type(exc).__name__, sure=sure, transient=True) from exc


def _json(r) -> dict:
    try:
        d = r.json()
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _after(r) -> float | None:
    try:
        return max(1.0, float(r.headers.get("Retry-After") or ""))
    except ValueError:
        return None


# ---- what a platform's own refusal means ------------------------------------------------------------

_PERSONAL = re.compile(r"personal (instagram )?account|not a (business|professional|creator)|(business|professional) (or creator )?account (is )?required"
                       r"|(requires|needs|must be|switch to) an? (instagram )?(business|professional|creator)|business or creator", re.I)
_SPAM = re.compile(r"spam|blocked publishing|temporarily blocked|2207051", re.I)
_LIMIT = re.compile(r"limit (for this account )?was reached|too many posts|daily (post|limit|cap)|monthly limit|at capacity|posting cap|quota"
                    r"|active user", re.I)
_SIGNED_OUT = re.compile(r"token (has )?expired|reconnect|revoked|session (has been|was) invalidated|missing required .* permission", re.I)
_PAGE = re.compile(r"no facebook page|page(s)? found|select a page", re.I)


def why(message: str | None, category: str | None = None) -> str:
    """One word for the sentence a platform or a service answered with."""
    m = f"{message or ''} {category or ''}"
    for rx, code in ((_PERSONAL, "personal"), (_SPAM, "check_first"), (_LIMIT, "limit"), (_SIGNED_OUT, "reconnect"),
                     (_PAGE, "no_page")):
        if rx.search(m):
            return code
    return "refused"


# ===================================================================== Zernio (Instagram, TikTok)


def _z_error(r, sure: bool) -> ServiceError:
    err = _json(r).get("error")
    err = err if isinstance(err, dict) else {"message": str(err or "")}
    code, msg, s = str(err.get("code") or ""), str(err.get("message") or ""), r.status_code
    det = f"{s} {code} {msg}".strip()
    if code in ("account_not_found", "account_not_enabled_for_posting"):
        out = "no_account"
    elif code in ("account_reconnect_required", "reconnect_required", "account_scope_missing", "account_parked"):
        out = "reconnect"
    elif s == 401:
        out = "reconnect" if "reconnect" in msg.lower() else "bad_key"
    elif s == 402:
        out = "payment"
    elif s == 429:
        out = "limit"
    elif s >= 500:
        return ServiceError("down", det, sure=sure, transient=True, retry_after=_after(r), http=s)
    elif s == 403 and code == "insufficient_permissions":
        out = "bad_key"  # a read-only key, or one without posting
    else:
        out = why(msg)
    # a 4xx answer is a clear "no": nothing was posted
    e = ServiceError(out, det, transient=s == 429, retry_after=_after(r), http=s)
    e.data = {"code": code, **(err.get("details") if isinstance(err.get("details"), dict) else {})}
    return e


def _z(method: str, path: str, key: str, body: dict | None = None, params: dict | None = None,
       idem: str | None = None, sure: bool = True) -> dict:
    h = _headers("zernio", key, **({"Idempotency-Key": idem} if idem else {}))
    r = _send(method, _base("zernio") + path, sure=sure, headers=h, json=body, params=params)
    if not 200 <= r.status_code < 300:
        raise _z_error(r, sure)
    return _json(r)


def _z_accounts(key: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {"reels": [], "tiktok": []}
    rows = _z("GET", "/accounts", key, params={"platforms": "instagram,tiktok", "limit": 100}).get("data")
    for a in rows if isinstance(rows, list) else []:
        p = next((k for k, v in ZERNIO_NAME.items() if v == a.get("platform")), None)
        if p and a.get("id") and a.get("isEnabled") is not False:
            out[p].append({"id": str(a["id"]), "name": str(a.get("username") or a.get("displayName") or ""),
                           "ok": a.get("status") == "connected" and not a.get("needsReconnection")})
    return out


def _safe_upload_url(url: str) -> str:
    """https and on the internet: an odd answer never sends the video to a machine in the home network."""
    from . import netguard

    u = urlparse(str(url or ""))
    if u.hostname in ("127.0.0.1", "localhost") and os.environ.get("SHARKYCLIPS_ZERNIO_ENDPOINT"):  # tests
        return url
    if u.scheme == "https":
        try:
            return netguard.check_public_url(url)
        except ClipShiftError:
            pass
    raise ServiceError("down", "unexpected upload address")


class _Counting:
    """A file that tells how much of it was read and can be stopped in the middle."""

    def __init__(self, file: Path, on_progress: ProgressFn | None, check: Callable[[], None] | None,
                 head: bytes = b"", tail: bytes = b""):
        self.size = file.stat().st_size
        self._f, self._head, self._tail = file.open("rb"), head, tail
        self._len, self._sent = len(head) + self.size + len(tail), 0
        self._on, self._check, self._told = on_progress, check, 0.0

    def __len__(self) -> int:
        return self._len

    def read(self, n: int = -1) -> bytes:
        if self._check:
            self._check()
        n = 1 << 20 if n is None or n < 0 else n
        if self._head:
            out, self._head = self._head[:n], self._head[n:]
        else:
            out = self._f.read(n)
            if not out:
                out, self._tail = self._tail[:n], self._tail[n:]
        self._sent += len(out)
        if self._on and (time.time() - self._told > 0.4 or self._sent >= self._len):
            self._told = time.time()
            self._on(min(1.0, self._sent / max(1, self._len)))
        return out

    def close(self) -> None:
        self._f.close()


def _put(url: str, file: Path, ctype: str, on_progress: ProgressFn | None, check: Callable[[], None] | None) -> None:
    """The file to the storage address Zernio gave out (no key goes there)."""
    body = _Counting(file, on_progress, check)
    try:
        r = _send("PUT", _safe_upload_url(url), headers={"Content-Type": ctype}, data=body, timeout=(10, 120))
    finally:
        body.close()
    if not 200 <= r.status_code < 300:
        raise ServiceError("upload", f"storage {r.status_code}", transient=r.status_code >= 500 or r.status_code in (403, 408))


def z_upload(file: Path, ctype: str, on_progress: ProgressFn | None = None, check: Callable[[], None] | None = None,
             tries: int = 3, wait: Callable[[float], None] = time.sleep) -> str:
    """The public address of the uploaded file. Zernio's storage takes a file in one piece, so a broken upload
    starts again by itself (up to `tries` times); a finished one is never sent twice (the caller keeps the address)."""
    key = _need("zernio")
    last: ServiceError | None = None
    for n in range(tries):
        if n:
            wait(min(30.0, (last.retry_after if last and last.retry_after else 0) or 3.0 * n))
        try:
            up = _z("POST", "/media/uploads", key, {"filename": f"video{file.suffix.lower()}", "contentType": ctype,
                                                    "size": file.stat().st_size}, idem=str(uuid.uuid4()))
            if not up.get("id") or not up.get("url"):
                raise ServiceError("down", "no upload address", transient=True)
            _put(up.get("uploadUrl"), file, ctype, on_progress, check)
            done = _z("POST", f"/media/uploads/{quote(str(up['id']), safe='')}/complete", key)
            return str(done.get("url") or up["url"])
        except ServiceError as exc:
            if not exc.transient:
                raise
            last = exc
    raise last if last and last.code == "offline" else ServiceError("upload", last.detail if last else None)


def z_rules(platform: str, account: str) -> dict:
    """{"privacy": what TikTok allows on this connection, "max_s"}: asked right before a post, as TikTok wants.
    Raises "limit" when the platform takes no more posts today (before the big upload)."""
    d = _z("GET", f"/accounts/{quote(account, safe='')}/publishing-limits", _need("zernio"),
           params={"mediaType": "video"} if platform == "tiktok" else None)
    if d.get("canPostMore") is False:
        raise ServiceError("limit", "canPostMore false")
    if platform != "tiktok":
        return {"max_s": 900.0}
    levels = [str(x.get("value")) for x in d.get("privacyLevels") or [] if isinstance(x, dict) and x.get("value")]
    lim = d.get("postingLimits") if isinstance(d.get("postingLimits"), dict) else {}
    return {"privacy": levels, "max_s": float(lim.get("maxVideoDurationSec") or 600),
            "comments_off": ((lim.get("interactionSettings") or {}).get("allow_comment") or {}).get("enabled") is False}


def z_options(platform: str, *, cover_url: str | None, cover_ms: int | None, ai: bool, settings: dict | None,
              rules: dict | None, consent: bool) -> dict:
    """The platform's own fields of a Zernio post."""
    if platform == "reels":
        out: dict = {"isAiGenerated": True} if ai else {}
        if cover_url:
            out["thumbnailUrl"] = cover_url
        elif cover_ms:
            out["thumbOffset"] = int(cover_ms)
        return out
    s, allowed = settings or {}, (rules or {}).get("privacy") or []
    # TikTok Business connections (all new ones) publish for everyone only; an older one keeps the user's own choice
    level = s.get("privacy") if s.get("privacy") in allowed else "PUBLIC_TO_EVERYONE"
    if allowed and level not in allowed:
        level = allowed[0]
    out = {"privacyLevel": level, "allowComment": not (rules or {}).get("comments_off"),
           "allowDuet": bool(s.get("allow_duet")), "allowStitch": bool(s.get("allow_stitch")),
           # the line "By sharing you agree to TikTok's ..." next to the Share button (never sent without it)
           "contentPreviewConfirmed": bool(consent), "expressConsentGiven": bool(consent)}
    if ai:
        out["videoMadeWithAi"] = True
    if s.get("disclose") and (s.get("brand_content") or s.get("brand_organic")):
        out["commercialContentType"] = "brand_content" if s.get("brand_content") else "brand_organic"
        if s.get("brand_content") and s.get("brand_organic"):
            out["isBrandOrganicPost"] = True
    if cover_url:
        out["thumbnailUrl"] = cover_url
    elif cover_ms:
        out["videoCoverTimestampMs"] = int(cover_ms)
    return out


def z_post(platform: str, account: str, text: str, video_url: str, options: dict, idem: str) -> str:
    """Publish now; returns the post's id at Zernio. The same `idem` again gives the same post, never a second one."""
    body = {"content": text, "publishNow": True, "mediaItems": [{"type": "video", "url": video_url}],
            "platforms": [{"platform": ZERNIO_NAME[platform], "accountId": account, "platformOptions": options}]}
    try:
        d = _z("POST", "/posts", _need("zernio"), body, idem=idem, sure=False)
    except ServiceError as exc:
        if exc.data.get("code") == "duplicate_content" and exc.data.get("existingPostId"):
            return str(exc.data["existingPostId"])  # this very video is already on its way there
        if exc.data.get("code") == "idempotency_conflict":  # the first request with this key is still at work
            raise ServiceError("unsure", exc.detail, sure=False, transient=True, retry_after=exc.retry_after) from exc
        raise
    if d.get("id"):
        return str(d["id"])
    raise ServiceError("unsure", "no post id", sure=False, transient=True)


def z_state(post: str, platform: str) -> dict:
    """{"state": working | out | failed | held, "url", "code", "detail", "options"} of a post at Zernio.
    1.2.120: asked with include=platformOptions, so "options" = the platform options Zernio really keeps for
    this post (None: not sent back), e.g. the cover's thumbnailUrl."""
    d = _z("GET", f"/posts/{quote(post, safe='')}", _need("zernio"), params={"include": "platformOptions"}, sure=False)
    legs = [x for x in d.get("platforms") or [] if isinstance(x, dict) and x.get("platform") == ZERNIO_NAME[platform]]
    leg = legs[0] if legs else {}
    st, url = leg.get("status"), leg.get("platformPostUrl")
    url = url if isinstance(url, str) and url.startswith("https://") else None
    echo = leg.get("platformOptions", leg.get("platformSpecificData"))
    echo = echo if isinstance(echo, dict) else None
    if st == "published":
        return {"state": "out", "url": url, "code": None, "detail": None, "options": echo}
    if st in ("failed", "cancelled"):
        err = leg.get("error") if isinstance(leg.get("error"), dict) else {}
        return {"state": "failed", "url": None, "code": why(err.get("message"), err.get("category")),
                "detail": str(err.get("message") or st)[:300]}
    if leg.get("deferral") or leg.get("hold"):  # TikTok's 15 a day is reached / signed out there: it would go out later
        return {"state": "held", "url": None, "code": "limit" if leg.get("deferral") else "reconnect", "detail": None}
    return {"state": "working", "url": None, "code": None, "detail": None}


def cover_check(sent: dict | None, echo: dict | None) -> str:
    """1.2.120: did Zernio keep the cover we sent? "applied" (its answer names our cover picture), "missing"
    (it names another / none), "unknown" (it sent no options back), "frame" (no picture sent: a frame of the clip)."""
    want = (sent or {}).get("thumbnailUrl")
    if not want:
        return "frame"
    if echo is None:
        return "unknown"
    got = echo.get("thumbnailUrl") or echo.get("instagramThumbnail") or echo.get("reelCover")
    return "applied" if got == want else "missing"


def z_take_back(post: str) -> bool:
    """A post that still waits at Zernio: taken back. True only when it is certain that it never goes out."""
    try:
        return _z("DELETE", f"/posts/{quote(post, safe='')}", _need("zernio")).get("deleted") is True
    except ServiceError as exc:
        return exc.http == 404


# ===================================================================== Upload-Post (Facebook Page)


def _u_error(r, sure: bool) -> ServiceError:
    d, s = _json(r), r.status_code
    msg = str(d.get("message") or d.get("error") or "")
    code = str(d.get("error_code") or d.get("code") or "")
    det = f"{s} {code} {msg}".strip()
    if "reconnect" in code:
        out = "reconnect"
    elif s == 401:
        out = "bad_key"
    elif s == 429 or code == "monthly_limit_reached":
        out = "limit"
    elif s >= 500:
        return ServiceError("down", det, sure=sure, transient=True, retry_after=_after(r), http=s)
    elif "not valid for profile" in msg or "None of the requested platforms" in msg:
        out = "no_account"
    else:
        out = why(msg)
    e = ServiceError(out, det, transient=s == 409, retry_after=_after(r), http=s)
    e.data = {"code": code}
    if code == "IDEMPOTENCY_KEY_IN_USE":  # the first request with this key is still at work
        e.sure = False
    return e


def _u(method: str, path: str, key: str, sure: bool = True, **kw) -> dict:
    r = _send(method, _base("uploadpost") + path, sure=sure, headers=_headers("uploadpost", key), **kw)
    if not 200 <= r.status_code < 300:
        raise _u_error(r, sure)
    return _json(r)


def _u_accounts(key: str) -> tuple[dict[str, list[dict]], dict | None]:
    me = _u("GET", "/api/uploadposts/me", key)
    use = me.get("api_usage") if isinstance(me.get("api_usage"), dict) else {}
    left = None if use.get("unlimited") or use.get("remaining") is None else \
        {"left": int(use["remaining"]), "total": use.get("limit"), "resets_at": use.get("resets_at")}
    rows: list[dict] = []
    for prof in _u("GET", "/api/uploadposts/users", key).get("profiles") or []:
        fb = (prof.get("social_accounts") or {}).get("facebook") if isinstance(prof, dict) else None
        if not isinstance(fb, dict) or not prof.get("username"):
            continue
        user, ok = str(prof["username"]), not fb.get("reauth_required")
        try:
            pages = _u("GET", "/api/uploadposts/facebook/pages", key, params={"profile": user}).get("pages") or []
        except ServiceError as exc:
            if exc.transient or exc.code == "bad_key":
                raise
            ok, pages = ok and exc.code != "reconnect", []
        rows += [{"id": f"{user}|{pg['id']}", "name": str(pg.get("name") or ""), "ok": ok}
                 for pg in pages if isinstance(pg, dict) and pg.get("id")]
        if not pages:  # connected, but there is no Page (or it has to be connected again)
            rows.append({"id": f"{user}|", "name": str(fb.get("display_name") or ""), "ok": False,
                         "why": "reconnect" if not ok else "no_page"})
    return {"facebook": sorted(rows, key=lambda x: not x["ok"])}, left


def u_room() -> None:
    """Asked before the big upload: is one of the free uploads of this month left?"""
    me = _u("GET", "/api/uploadposts/me", _need("uploadpost"))
    use = me.get("api_usage") if isinstance(me.get("api_usage"), dict) else {}
    if not use.get("unlimited") and use.get("remaining") is not None and int(use["remaining"]) <= 0:
        raise ServiceError("limit", "no uploads left this month")


def u_post(account: str, file: Path, text: str, cover: Path | None, ai: bool, idem: str,
           on_progress: ProgressFn | None = None, check: Callable[[], None] | None = None) -> None:
    """The video and its text in one request; `idem` is also the number the answer is asked with (u_state)."""
    key, (user, page) = _need("uploadpost"), account.split("|", 1)
    mark = f"sharkyclips{uuid.uuid4().hex}"
    fields = {"user": user, "platform[]": "facebook", "description": text, "facebook_page_id": page,
              "facebook_media_type": "REELS", "async_upload": "true", "request_id": idem}
    if ai:
        fields["facebook_is_ai_generated"] = "true"
    head = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items() if v)
    if cover and cover.is_file() and cover.stat().st_size <= COVER_MAX:
        head += (f'--{mark}\r\nContent-Disposition: form-data; name="facebook_thumbnail"; filename="cover.jpg"\r\n'
                 "Content-Type: image/jpeg\r\n\r\n").encode() + cover.read_bytes() + b"\r\n"
    head += (f'--{mark}\r\nContent-Disposition: form-data; name="video"; filename="video.mp4"\r\n'
             "Content-Type: video/mp4\r\n\r\n").encode()
    body = _Counting(file, on_progress, check, head, f"\r\n--{mark}--\r\n".encode())
    h = _headers("uploadpost", key, **{"Content-Type": f"multipart/form-data; boundary={mark}", "Idempotency-Key": idem})
    try:
        r = _send("POST", _base("uploadpost") + "/api/upload", sure=False, headers=h, data=body, timeout=(10, 180))
    except ServiceError as exc:
        exc.sure = exc.sure or body._sent < len(body)  # cut off before its end: half a video can't be posted
        raise
    finally:
        body.close()
    if not 200 <= r.status_code < 300:
        raise _u_error(r, sure=False)


def u_state(idem: str) -> dict:
    """Like z_state; "missing" = Upload-Post never got this upload."""
    try:
        d = _u("GET", "/api/uploadposts/status", _need("uploadpost"), sure=False, params={"request_id": idem})
    except ServiceError as exc:
        if exc.http == 404:
            return {"state": "missing", "url": None, "code": None, "detail": None}
        raise
    if d.get("status") == "not_found":
        return {"state": "missing", "url": None, "code": None, "detail": None}
    res = d.get("results")
    rows = list(res.values()) if isinstance(res, dict) else res if isinstance(res, list) else []
    row = next((x for x in rows if isinstance(x, dict) and x.get("platform") in (None, "facebook")), {})
    final = d.get("status") in ("completed", "failed")
    if row.get("success") is True and (final or row.get("post_url") or row.get("url")):
        url = row.get("post_url") or row.get("url")
        return {"state": "out", "url": url if isinstance(url, str) and url.startswith("https://") else None, "code": None,
                "detail": None}
    if final or (row and row.get("success") is False and row.get("status") in ("failed", "skipped")):
        msg = str(row.get("error_message") or row.get("error") or row.get("message") or d.get("message") or "")
        # "failed" without any result = it lost track of it for an hour: nobody knows
        known = bool(row) and row.get("success") is False
        code = "no_account" if row.get("skipped") else why(msg) if known else "check_first"
        return {"state": "failed", "url": None, "code": code, "detail": msg[:300]}
    return {"state": "working", "url": None, "code": None, "detail": None}


# ===================================================================== connect / status


def _need(service: str) -> str:
    key = load(service).get("key")
    if not key:
        raise ServiceError("bad_key", "no key")
    return str(key)


def check(service: str, key: str | None = None) -> dict:
    """"Try the connection": asks the service which accounts are connected there and remembers it. A new key is kept
    only when the service knows it. Raises ServiceError with the reason."""
    old = load(service)
    k = clean_key(key) if key is not None else str(old.get("key") or "")
    if not k:
        raise ServiceError("bad_key", "no key")
    left = None
    if service == "zernio":
        who = _z("GET", "/auth/verify", k)
        acc = who.get("access") if isinstance(who.get("access"), dict) else {}
        blocked = [*(acc.get("disabledResourceGroups") or []), *(acc.get("readOnlyResourceGroups") or [])]
        if acc.get("readOnly") or "publishing" in blocked:
            raise ServiceError("bad_key", "this key may not post")
        found = _z_accounts(k)
    else:
        found, left = _u_accounts(k)
    same = old.get("key") == k
    picked = {p: v for p, v in (old.get("picked") or {}).items() if same and any(a["id"] == v for a in found.get(p, []))}
    new = {"key": k, "accounts": found, "picked": picked, "left": left, "checked_at": time.time(),
           "saved_at": old.get("saved_at") if same else time.time(), "problem": None}
    if key is not None:
        with _keys:
            _save(service, new)
    else:  # 1.2.121: a pick made while the service answered is kept
        _change(service, k, lambda d: {**new, "picked": {
            p: v for p, v in (d.get("picked") or {}).items() if any(a["id"] == v for a in found.get(p, []))}})
    return view(service)


def pick(service: str, platform: str, account: str) -> dict:
    """More than one account of a platform is connected at the service: this one is used."""
    d = load(service)
    if not any(a["id"] == account for a in (d.get("accounts") or {}).get(platform) or []):
        raise ClipShiftError("Unknown account.")
    _change(service, str(d.get("key") or ""), lambda n: {**n, "picked": {**(n.get("picked") or {}), platform: account}})
    return view(service)


def account(platform: str) -> dict | None:
    """The account a post of this platform goes to (the picked one, else the first that works)."""
    service = OF.get(platform)
    if not service:
        return None
    d = load(service)
    rows = (d.get("accounts") or {}).get(platform) or []
    want = (d.get("picked") or {}).get(platform)
    return next((a for a in rows if a["id"] == want), None) or next((a for a in rows if a["ok"]), None) or (rows[0] if rows else None)


def ready(platform: str) -> bool:
    """This platform can be posted to by itself through the user's own key."""
    service = OF.get(platform)
    if not service or not _path(service).is_file():
        return False
    d, a = load(service), account(platform)
    return bool(d.get("key") and a and a["ok"]) and (d.get("problem") or {}).get("code") not in ("bad_key", "payment")


def note_problem(platform: str, code: str) -> None:
    """A post found out that the key or the account doesn't work any more: Settings says so and the next share goes
    the helped way at once, until "Try the connection" works again."""
    service = OF[platform]
    d = load(service)
    if not d.get("key") or code not in ("bad_key", "payment", "reconnect", "no_account", "personal"):
        return
    a = account(platform) if code not in ("bad_key", "payment") else None

    def mark(n: dict) -> dict:  # 1.2.121: on the copy read under the lock, never an older one
        if code in ("bad_key", "payment"):
            n["problem"] = {"code": code, "at": time.time()}
        for row in (n.get("accounts") or {}).get(platform) or []:
            if a and row["id"] == a["id"]:
                row.update(ok=False, why=code)
        return n

    _change(service, str(d["key"]), mark)


def view(service: str) -> dict:
    """For the settings page. Never the key, only that there is one."""
    d, meta = load(service), SERVICES[service]
    plats = {}
    for p in meta["platforms"]:
        a = account(p) if d.get("key") else None
        rows = (d.get("accounts") or {}).get(p) or []
        plats[p] = {"connected": bool(a and a["ok"]), "account": a["name"] if a else None, "id": a["id"] if a else None,
                    "why": None if a and a["ok"] else (a or {}).get("why") or ("reconnect" if a else "no_account"),
                    "choices": [{"id": x["id"], "name": x["name"]} for x in rows if x["ok"]] if len(rows) > 1 else []}
    return {"service": service, "name": meta["name"], "has_key": bool(d.get("key")), "platforms": plats,
            "left": d.get("left"), "checked_at": d.get("checked_at"), "problem": (d.get("problem") or {}).get("code"),
            "links": {k: meta[k] for k in ("signup", "connect", "keys", "privacy", "terms")}}


ASK_AGAIN_S = 1800  # after no answer
_asked: dict[str, float] = {}
_fresh = threading.Lock()


def keep_fresh(now: float | None = None) -> list[str]:
    """Every few hours: does the key still work, are the accounts still connected? Quiet when there is no internet."""
    out = []
    for s in SERVICES:
        if not _path(s).is_file():
            continue
        d, at = load(s), now or time.time()
        if not d.get("key") or at - float(d.get("checked_at") or 0) < CHECK_EVERY_S or at - _asked.get(s, 0.0) < ASK_AGAIN_S:
            continue
        _asked[s] = at
        try:
            check(s)
            out.append(f"service:{s}")
        except ServiceError as exc:
            if exc.transient:
                continue
            problem = {"checked_at": time.time(), "problem": {"code": exc.code, "at": time.time()}}
            _change(s, str(d["key"]), lambda n, more=problem: {**n, **more})
        except Exception:  # noqa: BLE001 - an odd answer: asked again later
            continue
    return out


def keep_fresh_soon() -> None:
    """keep_fresh in its own thread: a slow service never holds up the publish loop."""
    if not any(_path(s).is_file() for s in SERVICES) or not _fresh.acquire(blocking=False):
        return

    def go() -> None:
        try:
            keep_fresh()
        finally:
            _fresh.release()

    threading.Thread(target=go, name="service-keys", daemon=True).start()
