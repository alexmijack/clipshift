"""Kick (kick.com) links: recognise them, read a VOD / clip when yt-dlp can't, and chat replay.

yt-dlp reads Kick VODs and clips itself (kick:vod, kick:clip). This module only adds:

  * parse() / canonical(): every link shape people paste (kick.com/<channel>/videos/<id>,
    kick.com/video/<id>, kick.com/<channel>/clips/<id>, kick.com/<channel>?clip=<id>,
    kick.com/<channel>) -> one canonical URL yt-dlp understands, or a clear message
  * resolve(): the same info from Kick's public web endpoints (no login), used when yt-dlp's
    Kick extractor breaks after a site change
  * chat_rows(): the chat replay of a VOD or clip (Kick's public messages endpoint, which answers
    with ~5 s of chat per call)

Only public endpoints, never a login. Subscriber-only VODs stay unreadable on purpose.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import parse_qs, urlparse

from .errors import ClipShiftError

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36")
_UUID = r"[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}"
_RESERVED = {"video", "videos", "categories", "category", "search", "auth", "browse", "following",
             "clips", "dashboard", "settings", "terms-of-service", "privacy-policy", "community-guidelines"}
CHAT_WINDOW = 5.0  # seconds of chat one messages call returns
_EMOTE = re.compile(r"\[emote:\d+:([^\]]*)\]")  # "[emote:37226:KEKW]" -> "KEKW"


def _site() -> str:
    return os.environ.get("SHARKYCLIPS_KICK_ENDPOINT", "https://kick.com").rstrip("/")


def _web() -> str:
    return os.environ.get("SHARKYCLIPS_KICK_WEB_ENDPOINT", "https://web.kick.com").rstrip("/")


@dataclass(frozen=True)
class Link:
    kind: str  # "vod" | "clip" | "channel"
    id: str  # VOD uuid, clip id or channel slug
    channel: str | None = None


def is_kick(url: str) -> bool:
    host = (urlparse(url.strip()).hostname or "").lower()
    return host == "kick.com" or host.endswith(".kick.com")


def parse(url: str) -> Link | None:
    """The kind of Kick link, or None for anything that isn't one."""
    if not is_kick(url):
        return None
    u = urlparse(url.strip())
    parts = [p for p in u.path.split("/") if p]
    clip = (parse_qs(u.query).get("clip") or [None])[0]
    if clip and clip.startswith("clip_"):
        return Link("clip", clip, parts[0].lower() if parts and parts[0].lower() not in _RESERVED else None)
    for i, p in enumerate(parts):
        if re.fullmatch(_UUID, p, re.I) and i > 0 and parts[i - 1].lower() in ("video", "videos"):
            ch = parts[0].lower() if i >= 2 and parts[0].lower() not in _RESERVED else None
            return Link("vod", p.lower(), ch)
        if p.startswith("clip_") and i > 0 and parts[i - 1].lower() == "clips":
            ch = parts[0].lower() if i >= 2 and parts[0].lower() not in _RESERVED else None
            return Link("clip", p, ch)
    if len(parts) == 1 and parts[0].lower() not in _RESERVED and re.fullmatch(r"[\w-]+", parts[0]):
        return Link("channel", parts[0].lower())
    if len(parts) == 2 and parts[1].lower() in ("videos", "clips") and parts[0].lower() not in _RESERVED:
        return Link("channel", parts[0].lower())
    return None


# ------------------------------------------------------------------- HTTP


def _http():
    import requests

    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept": "application/json"})
    return s


def _json(http, method: str, url: str, **kw) -> dict:
    last = None
    for attempt in range(5):
        try:
            r = http.request(method, url, timeout=30, **kw)
            if r.status_code in (404, 405):  # 405: Kick closed GET /api/v1/video (Dec 2026, #37)
                return {}
            if r.status_code in (401, 403) and "json" in r.headers.get("content-type", ""):
                return r.json()  # 1.2.95: Kick says why (e.g. subscribers only); a Cloudflare page is retried
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}"
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except ValueError as exc:  # not JSON: a Cloudflare challenge page
            last = f"unexpected answer ({exc})"
            time.sleep(1.5 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001 - network hiccup: back off and retry
            last = str(exc)[:200]
            time.sleep(1.5 * (attempt + 1))
    raise ClipShiftError(f"Kick isn't answering right now ({last}).", "Try again in a few minutes.")


def _channel(http, slug: str) -> dict:
    data = _json(http, "GET", f"{_site()}/api/v2/channels/{slug}")
    if not data.get("id"):
        raise ClipShiftError(f"Kick has no channel called '{slug}'.", "Check the link.")
    return data


def _vod_entry(http, creator_id: str | int, vod_id: str) -> dict:
    videos = _json(http, "GET", f"{_web()}/api/v1/channels/{creator_id}/videos").get("data") or []
    return next((v for v in videos if str(v.get("id")) == vod_id), {})


def _video_v1(http, vod_id: str) -> dict:
    """kick.com/api/v1/video/<uuid> (1.2.57): the VOD, its public HLS "source" and its stream
    (title, start, duration, channel, category). {} when Kick doesn't know it."""
    data = _json(http, "GET", f"{_site()}/api/v1/video/{vod_id}")
    return data if isinstance(data, dict) and data.get("uuid") else {}


def _from_v1(v: dict, fallback_slug: str | None) -> dict:
    """resolve()'s answer from a v1 video (raises the clear messages)."""
    if v.get("deleted_at") or v.get("is_pruned"):
        raise ClipShiftError("Kick deleted this VOD.", "Kick keeps VODs for a limited time.")
    if v.get("is_private") or v.get("status") not in (None, "public") or not v.get("source"):
        raise ClipShiftError("This Kick VOD is for subscribers only.",
                               "ClipShift doesn't log in to sites. Download the video yourself and import the file.")
    ls = v.get("livestream") or {}
    ch = ls.get("channel") or {}
    slug = ch.get("slug") or fallback_slug
    cats = [c.get("name") for c in ls.get("categories") or [] if c.get("name")]
    return {"id": v["uuid"], "title": ls.get("session_title") or v["uuid"],
            "duration": (float(ls.get("duration") or 0) / 1000.0) or None,
            "uploader": (ch.get("user") or {}).get("username") or slug, "uploader_id": slug,
            "upload_date": _date(ls.get("start_time")), "extractor_key": "KickVOD",
            "webpage_url": f"https://kick.com/{slug}/videos/{v['uuid']}", "media_url": v["source"],
            "is_live": bool(ls.get("is_live")), "categories": cats, "start_time": ls.get("start_time")}


def _playback(http, vod_id: str) -> dict:
    return _json(http, "POST", f"{_web()}/api/v1/stream/{vod_id}/playback",
                 json={"video_player": {"player": {}}, "video_session": {},
                       "user_session": {"non_personalised_ads": True}})


def _clip(http, clip_id: str) -> dict:
    data = _json(http, "GET", f"{_site()}/api/v2/clips/{clip_id}")
    clip = data.get("clip") or {}
    if not clip.get("id"):
        raise ClipShiftError("Kick has no clip with that link (deleted or wrong link).", "Check the link.")
    return clip


def _date(iso: str | None) -> str | None:
    return iso[:10].replace("-", "") if iso else None


def _ts(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00").replace(" ", "T")).astimezone(timezone.utc)


# ------------------------------------------------------------------- links


def canonical(url: str, http=None) -> str:
    """A URL yt-dlp's Kick extractors accept. Raises with a clear message for channel links."""
    link = parse(url)
    if link is None:
        return url
    if link.kind == "channel":
        raise ClipShiftError(
            "That's a Kick channel, not a video.",
            f"Open kick.com/{link.id}/videos (or /clips), pick one, and paste that link. "
            "Live streams work once they've ended and the VOD is up.")
    if link.channel:
        kind = "videos" if link.kind == "vod" else "clips"
        return f"https://kick.com/{link.channel}/{kind}/{link.id}"
    # kick.com/video/<id>: yt-dlp needs the channel in the path
    http = http or _http()
    if link.kind == "vod":
        slug = (((_video_v1(http, link.id).get("livestream") or {}).get("channel")) or {}).get("slug")
        if not slug:
            creator = ((_playback(http, link.id).get("video_session") or {}).get("creator_id"))
            slug = ((_vod_entry(http, creator, link.id).get("channel") or {}).get("slug")) if creator else None
    else:
        slug = (_clip(http, link.id).get("channel") or {}).get("slug")
    if not slug:
        raise ClipShiftError("Kick has no video with that link (deleted, expired or wrong link).",
                               "Kick keeps VODs for a limited time. Check the link on kick.com.")
    return f"https://kick.com/{slug}/{'videos' if link.kind == 'vod' else 'clips'}/{link.id}"


def resolve(url: str, http=None) -> dict:
    """VOD / clip info from Kick's public endpoints (yt-dlp-like keys + "media_url": an HLS playlist)."""
    link = parse(canonical(url, http))
    assert link is not None and link.kind in ("vod", "clip")
    http = http or _http()
    if link.kind == "clip":
        c = _clip(http, link.id)
        ch = c.get("channel") or {}
        return {"id": c["id"], "title": c.get("title") or c["id"], "duration": c.get("duration"),
                "uploader": ch.get("username"), "uploader_id": ch.get("slug"),
                "upload_date": _date(c.get("created_at")), "extractor_key": "KickClip",
                "webpage_url": f"https://kick.com/{ch.get('slug')}/clips/{c['id']}",
                "media_url": c.get("video_url") or c.get("clip_url"),
                "categories": [(c.get("category") or {}).get("name")] if c.get("category") else []}
    # 1.2.57: kick.com/api/v1/video/<uuid> first (it has the public HLS "source"); the playback
    # endpoint answered NOT_FOUND for public VODs in Nov 2026 (and so did yt-dlp's kick:vod)
    v1 = _video_v1(http, link.id)
    if v1:
        return _from_v1(v1, link.channel)
    pb = _playback(http, link.id)
    err = pb.get("data") if isinstance(pb.get("data"), dict) else None
    creator = (pb.get("video_session") or {}).get("creator_id")
    if err or not creator:
        raise ClipShiftError("Kick won't play this VOD without an account (subscriber-only, deleted or expired).",
                               "ClipShift doesn't log in to sites. Download the video yourself and import the file.")
    v = _vod_entry(http, creator, link.id)
    ch = v.get("channel") or {}
    m3u8 = (pb.get("playback_url") or {}).get("vod")
    if not m3u8:
        raise ClipShiftError("This Kick VOD is for subscribers only.",
                               "ClipShift doesn't log in to sites. Download the video yourself and import the file.")
    return {"id": link.id, "title": v.get("title") or link.id, "duration": v.get("duration"),
            "uploader": ch.get("username"), "uploader_id": ch.get("slug") or link.channel,
            "upload_date": _date(v.get("start_time")), "extractor_key": "KickVOD",
            "webpage_url": f"https://kick.com/{ch.get('slug') or link.channel}/videos/{link.id}",
            "media_url": m3u8, "is_live": bool(v.get("is_live")),
            "categories": [(v.get("category") or {}).get("name")] if v.get("category") else []}


# ------------------------------------------------- 1.2.95: current VOD endpoints (#37)
# Dec 2026: VOD links carry new ids (UUIDv7, "01a2...-...-7..."), the old ids answer 404 and the
# list moved to web.kick.com/api/v1/channels/<id>/videos (length in seconds). The playback answer's
# "vod" playlist goes through an ad-insertion proxy (MediaTailor); the VOD page carries the source
# playlist (stream.kick.com/.../media/hls/master.m3u8, "recording_url"), which has no ads.

_SOURCE_RE = (re.compile(r'recording_url\\*"\s*:\s*\\*"(https?://[^"\\]+?\.m3u8)'),
              re.compile(r'<meta[^>]+property="og:video"[^>]+content="(https?://[^"]+?\.m3u8)"'),
              re.compile(r'"contentUrl"\s*:\s*"(https?://[^"]+?\.m3u8)"'))


def _videos(http, creator_id) -> list[dict]:
    data = _json(http, "GET", f"{_web()}/api/v1/channels/{creator_id}/videos")
    return (data.get("data") or []) if isinstance(data, dict) else []


def _old_to_new(http, slug: str, cid, old_id: str) -> str | None:
    """An old-style VOD id (before Dec 2026) -> today's id, matched by the stream's start time."""
    old = _json(http, "GET", f"{_site()}/api/v2/channels/{slug}/videos")
    entries = old if isinstance(old, list) else (old.get("data") or []) if isinstance(old, dict) else []
    start = next((e.get("start_time") for e in entries if ((e.get("video") or {}).get("uuid") or "") == old_id), None)
    if not start:
        return None
    key = start.replace(" ", "T")[:19]
    return next((v["id"] for v in _videos(http, cid) if str(v.get("start_time") or "")[:19] == key), None)


def vod(url: str, http=None) -> dict:
    """A VOD's facts (yt-dlp-like keys, "_playback" = Kick's playback answer), or a clear error."""
    link = parse(url)
    if link is not None and link.kind == "vod" and not link.channel:
        link = parse(canonical(url, http))
    if link is None or link.kind != "vod":
        raise ClipShiftError("That isn't a Kick VOD link.", "Open the VOD on kick.com and copy its address.")
    http = http or _http()
    pb = _playback(http, link.id)
    err = pb.get("data") if isinstance(pb.get("data"), dict) else {}
    if str(err.get("type", "")).upper() in ("FORBIDDEN", "UNAUTHORIZED", "SUBSCRIBERS_ONLY"):
        raise ClipShiftError("This Kick VOD is for subscribers only.",
                               "Sign in to Kick in your browser with a subscribed account and pick that browser in "
                               "Settings (Downloads), or download the video yourself and import the file.",
                               code="vod_subscriber_only")
    vs = pb.get("video_session") or {}
    slug = link.channel
    if not vs.get("video_id"):
        if slug:
            new = _old_to_new(http, slug, _channel(http, slug)["id"], link.id)
            if new and new != link.id:
                return vod(f"https://kick.com/{slug}/videos/{new}", http)
        raise ClipShiftError("Kick has no video with that link (deleted, expired or an old link).",
                               "Kick keeps VODs for a limited time. Open the VOD on kick.com again and copy its "
                               "address.", code="vod_gone")
    cid = vs.get("creator_id")
    entry = next((v for v in _videos(http, cid) if str(v.get("id")) == link.id), {}) if cid else {}
    if entry.get("status") not in (None, "public"):
        raise ClipShiftError("This Kick VOD is for subscribers only.",
                               "Sign in to Kick in your browser with a subscribed account and pick that browser in "
                               "Settings (Downloads), or download the video yourself and import the file.",
                               code="vod_subscriber_only")
    ch = entry.get("channel") or {}
    slug = slug or ch.get("slug")
    cat = (entry.get("category") or {}).get("name") or vs.get("video_content_type")
    return {"id": link.id, "title": entry.get("title") or vs.get("video_title") or link.id,
            "duration": float(entry.get("duration") or vs.get("video_duration") or 0) or None,
            "uploader": ch.get("username") or vs.get("video_series") or slug, "uploader_id": slug,
            "upload_date": _date((entry.get("start_time") or "")[:10] or None), "extractor_key": "KickVOD",
            "webpage_url": f"https://kick.com/{slug}/videos/{link.id}" if slug else url,
            "is_live": bool(entry.get("is_live")) or vs.get("video_stream_status") == "live",
            "categories": [cat] if cat else [], "start_time": entry.get("start_time"),
            "recording_url": entry.get("recording_url") or "", "_playback": pb}


def vod_playlists(info: dict, playback: dict, http=None) -> list[tuple[str, str]]:
    """[(name, playlist url)] best first: the source (no ads) from the list / VOD page / thumbnails
    folder, then the playback playlist (ad proxy: its ads are removed by vodfetch)."""
    http = http or _http()
    out: list[tuple[str, str]] = []

    def add(name: str, u: str | None) -> None:
        if u and u not in [x[1] for x in out]:
            out.append((name, u))

    add("kick-source", info.get("recording_url"))
    page = info.get("webpage_url") or ""
    if is_kick(page):
        try:
            r = http.get(page.replace("https://kick.com", _site()), timeout=30, headers={"Accept": "text/html"})
            text = r.text if r.status_code == 200 else ""
        except Exception:  # noqa: BLE001
            text = ""
        for rx in _SOURCE_RE:
            m = rx.search(text)
            if m:
                add("kick-source", m.group(1))
                break
    pu = playback.get("playback_url") or {}
    thumb = str(pu.get("thumbnail") or "")
    if "/media/thumbnails/" in thumb:
        add("kick-source", thumb.split("/media/thumbnails/")[0] + "/media/hls/master.m3u8")
    add("kick-playback", pu.get("vod"))
    return out


# --------------------------------------------------------------- chat replay


def chat_plan(url: str, duration: float, http=None) -> tuple[int, datetime, float] | None:
    """(chat id = channel id, wall-clock time of video second 0, length) or None when Kick has no replay."""
    link = parse(url)
    if link is None or link.kind == "channel":
        return None
    http = http or _http()
    if link.kind == "clip":
        c = _clip(http, link.id)
        start, length = c.get("started_at"), float(c.get("duration") or duration or 0)
        slug = (c.get("channel") or {}).get("slug") or link.channel
    else:
        slug = link.channel
        if not slug:
            slug = parse(canonical(url, http)).channel  # type: ignore[union-attr]
        ls = _video_v1(http, link.id).get("livestream") or {}
        if ls.get("start_time"):  # 1.2.57: the v1 video knows its stream's start
            start, length = ls["start_time"], float(duration or (float(ls.get("duration") or 0) / 1000) or 0)
        else:
            ch = _channel(http, slug)
            v = _vod_entry(http, ch["id"], link.id)
            start, length = v.get("start_time"), float(duration or v.get("duration") or 0)
    if not start or not slug:
        return None
    # 1.2.57: the messages endpoint answers for the CHANNEL id now (the chatroom id gets an empty
    # list since late 2026; checked on a public VOD)
    chat_id = _channel(http, slug).get("id")
    return (int(chat_id), _ts(start), length) if chat_id else None


def _window(http, chat_id: int, at: datetime) -> list[dict]:
    t = at.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    data = _json(http, "GET", f"{_site()}/api/v2/channels/{chat_id}/messages", params={"start_time": t})
    return ((data.get("data") or {}).get("messages")) or []


def chat_segment(chat_id: int, t0: datetime, a: float, b: float,
                 on_page: Callable[[float], None] = lambda t: None, http=None) -> list[tuple[float, str, str]]:
    """Messages with a <= t < b (video seconds). One call per ~5 s window, ids de-duplicated."""
    http = http or _http()
    rows: list[tuple[float, str, str]] = []
    seen: set[str] = set()
    t = a
    while t < b:
        for m in _window(http, chat_id, t0 + timedelta(seconds=t)):
            mid = str(m.get("id") or "")
            if mid in seen or m.get("type", "message") != "message" or not m.get("created_at"):
                continue
            off = (_ts(m["created_at"]) - t0).total_seconds()
            if not (a <= off < b):
                continue
            seen.add(mid)
            text = _EMOTE.sub(r"\1", str(m.get("content") or ""))
            rows.append((off, text, str((m.get("sender") or {}).get("slug") or "")))
        t += CHAT_WINDOW
        on_page(t)
    return rows
