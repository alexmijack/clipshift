"""One "Publish" button, three platforms (1.2.36): YouTube + Instagram Reels + TikTok.

Same clip, same idea everywhere, adapted per platform:
  youtube  title + description + tags (the 1.2.7 publish plan does the upload, with publishAt)
  reels    caption = title (hook line) + short description + hashtags (channel tag first, max 30)
           + the socials block where it fits, through the Instagram API with Instagram Login
  tiktok   the same caption through the Content Posting API (Direct Post), with TikTok's
           required post screen: creator info, privacy picked by the user (no default),
           comments / Duet / Stitch off until switched on, commercial-content disclosure and
           the Music Usage Confirmation line. Until TikTok audits the app, posts are "Only me".

Posting engine (TikTok / Instagram): one "post" job per platform in the network lane (each
platform has its own worker, so they run side by side). Every step is written down before
the next one starts (<project>/platform_uploads.json): the TikTok publish_id, the Instagram
container id, "bytes sent", "publish sent", the final post id. A job that dies halfway
(crash, power cut, restart) continues from the last step it wrote: it asks the platform
where that post stands instead of posting again, and an Instagram publish whose answer got
lost is found among the account's newest posts. A failure stays on its platform: the others
carry on, and Retry only redoes the failed one.

Planned posts: YouTube gets publishAt; TikTok / Instagram are posted by this app at that time
(the PC must be on; a time missed while it was off is caught up at the next start).

1.2.42: TikTok "automatic" = TikTok Studio in ClipShift' own browser (tiktok_browser.py, mode
"browser"): a planned time inside TikTok's window (20 min .. ~10 days) goes into TikTok's own
planner, so the PC needn't be on then; other times are posted by the publish loop at that time.
No daily cap of its own (removed in 1.2.81). A stop (CAPTCHA,
verification, login wall, unknown screen) falls back to "by hand" for that clip.

1.2.50: Meta restricted the account for automation, so Instagram is Manual mode only
(platforms.META_AUTOMATION off): the file is made and kept in Downloads/ClipShift, and at the
planned time ClipShift reminds you (Windows notice + the in-app bar) with the title, the
description and the hashtags ready to copy and the folder one click away; you post from the
Instagram app. Earlier automatic Instagram posts are "paused" (never sent by themselves; "Prepare
by hand" turns one into a Manual-mode reminder). TikTok / YouTube: at most PF.AUTO_RETRY_MAX
automatic retry after a failure.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from .. import config, easy as E, gpugate, memory, platforms as PF, publishing as P
from ..errors import ClipShiftError
from ..project import Project, write_json_atomic
from . import igpace, state
from .jobs import ACTIVE, Job, JobCancelled

router = APIRouter()

PLATFORMS = ("youtube", "tiktok", "reels", "facebook")
SOCIAL = ("tiktok", "reels", "facebook")
NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "reels": "Instagram", "facebook": "Facebook"}
LIMITS = {
    "youtube": {"title": 100, "description": 5000, "tags": 500, "max_seconds": 180, "min_seconds": 1},
    "tiktok": {"caption": PF.CAPTION_MAX["tiktok"], "max_seconds": 600, "min_seconds": 3},
    # 1.2.68: at most 5 hashtags on Instagram (its own advice; more look like spam)
    "reels": {"caption": PF.CAPTION_MAX["reels"], "hashtags": igpace.HASHTAGS, "max_seconds": 900, "min_seconds": 3},
    "facebook": {"caption": PF.CAPTION_MAX["facebook"], "max_seconds": 1200, "min_seconds": 3},
}
LEAD_S = 120  # a planned TikTok / Instagram time must be at least this far ahead
POLL_S = 3.0
PROCESS_WAIT_S = 600  # wait this long inside the job; after that the publish loop checks back
# 1.2.70: posts the user finishes (semi = by hand, assist = filled in their browser, they click Post)
HAND_MODES = ("semi", "assist")
# 1.2.119 "service": by itself, with the user's own Zernio / Upload-Post key (servicepost.py). Like the hand modes it
# never holds up another platform: what it can't share goes the helped way
OWN_WAY = (*HAND_MODES, "service")
WATCHDOG_S = 60.0  # a by-hand post "preparing" with no job behind it this long: a clear error + Retry
MAX_TRIES = 1 + PF.AUTO_RETRY_MAX  # 1.2.50: the first try + one automatic retry (was 6)
STATS_EVERY_S = 6 * 3600
TIKTOK_PRIVACY = ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY")
TIKTOK_DEFAULTS = {"privacy": None, "allow_comment": False, "allow_duet": False, "allow_stitch": False,
                   "disclose": False, "brand_organic": False, "brand_content": False}
MUSIC_URL = "https://www.tiktok.com/legal/page/global/music-usage-confirmation/en"
BRANDED_URL = "https://www.tiktok.com/legal/page/global/bc-policy/en"
TIKTOK_STUDIO = "https://www.tiktok.com/tiktokstudio/content"

_start_lock = threading.Lock()
_stats_at = {"t": 0.0}


def _app():
    from . import app as appmod  # lazy: app.py imports this module

    return appmod


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return P.iso(dt)


# ===================================================================== stored choices


DEFAULT_TARGETS = ("youtube", "tiktok")  # 1.2.62: Instagram is off until you switch it on


def targets() -> list[str]:
    """The platform switches, remembered (YouTube + TikTok until changed; Instagram only when you
    switch it on: 1.2.62 paused it once, igpace.pause_once)."""
    igpace.pause_once()
    t = config.get("publish_targets")
    if not isinstance(t, list):
        return list(DEFAULT_TARGETS)
    return [p for p in PLATFORMS if p in t]


def set_targets(value: list[str]) -> list[str]:
    config.update(publish_targets=[p for p in PLATFORMS if p in (value or [])])
    return targets()


def _store_path(project: Project) -> Path:
    return project.dir / "multipost.json"


_slock = threading.RLock()


def _store(project: Project) -> dict:
    from ..project import read_json_shared

    data = read_json_shared(_store_path(project), {})
    return data if isinstance(data, dict) else {}


def clip_store(project: Project, cid: str) -> dict:
    d = _store(project).get(cid) or {}
    return {"drafts": dict(d.get("drafts") or {}), "tiktok": {**TIKTOK_DEFAULTS, **(d.get("tiktok") or {})}}


def take_clip_store(project: Project, cids: list[str]) -> dict:
    """1.2.85: a deleted clip takes its texts / TikTok choices along (to the trash, back on Restore)."""
    with _slock:
        all_ = _store(project)
        out = {c: all_.pop(c) for c in cids if c in all_}
        if out:
            write_json_atomic(_store_path(project), all_)
        return out


def put_clip_store(project: Project, entries: dict) -> None:
    with _slock:
        all_ = _store(project)
        for c, v in (entries or {}).items():
            all_.setdefault(c, v)
        write_json_atomic(_store_path(project), all_)


def save_clip_store(project: Project, cid: str, drafts: dict | None = None, tiktok: dict | None = None) -> dict:
    with _slock:
        all_ = _store(project)
        cur = all_.get(cid) or {}
        if drafts is not None:
            d = dict(cur.get("drafts") or {})
            for plat, v in drafts.items():
                if plat in PLATFORMS and isinstance(v, dict):
                    keep = {k: x for k, x in {**(d.get(plat) or {}), **v}.items() if x is not None}
                    d[plat] = keep
            cur["drafts"] = d
        if tiktok is not None:
            t = {**TIKTOK_DEFAULTS, **(cur.get("tiktok") or {})}
            for k in TIKTOK_DEFAULTS:
                if k in tiktok:
                    t[k] = tiktok[k] if k == "privacy" else bool(tiktok[k])
            if t["privacy"] not in TIKTOK_PRIVACY:
                t["privacy"] = None
            cur["tiktok"] = t
        all_[cid] = cur
        write_json_atomic(_store_path(project), all_)
    return clip_store(project, cid)


# ===================================================================== content per platform


def _lang(project: Project, cand: dict, meta: dict) -> str | None:
    return meta.get("language") or (cand.get("publish") or {}).get("language")


def _youtube_meta(project: Project, cand: dict) -> dict:
    """The YouTube meta the upload uses: a Library setup if the user made one, else the prefill
    (Easy: with the card's chosen title)."""
    from . import publishing as pub

    item = P.get(P.key_of(project.id, cand["id"]))
    meta = dict((item or {}).get("meta") or pub.prefill(project, cand))
    prefs = E.clip_prefs(E.load(project), cand["id"])
    if prefs.get("title") and not item:
        from .. import youtube

        meta["title"] = youtube.clean_text(prefs["title"], 100)
    return meta


def _hashtags_first(tags: list[str]) -> list[str]:
    """The channel's own hashtags (e.g. #mychannel) lead every social caption."""
    from ..edit import brand

    chan = [h.lstrip("#") for h in brand.channel_hashtags()]
    seen = {c.casefold() for c in chan}
    return chan + [h.lstrip("#") for h in tags if h.lstrip("#").casefold() not in seen]


def ai_voice(project: Project, cid: str) -> dict:
    from .platforms_api import ai_flags, ai_voice_for

    return ai_voice_for(state.file_dub(project, cid, ""), ai_flags(None))


def social_caption(project: Project, cand: dict, platform: str, meta: dict | None = None) -> str:
    from ..edit import brand

    meta = meta or _youtube_meta(project, cand)
    ai = ai_voice(project, cand["id"])
    tags = _hashtags_first(meta.get("hashtags") or [])
    last = None
    if platform == "reels":  # 1.2.62 safe pace: few, varied hashtags; never the last post's caption
        last = igpace.last_before(igpace.events(_app()), (project.id, cand["id"]))
        tags = igpace.pick_hashtags(tags, len(brand.channel_hashtags()),
                                    igpace.tags_of(last["caption"]) if last else set())
    socials = brand.socials_block(_lang(project, cand, meta))
    from ..titles import guide as guide_mod

    g = guide_mod.on(_lang(project, cand, meta))
    if g is not None and g.get("socials"):  # 1.2.123: the guide's social block, the same one YouTube shows
        socials = str(g["socials"])

    def build(title: str) -> str:
        return PF.caption(platform, title, meta.get("description") or "", tags,
                          ai["line"] if ai["note"] else None, socials=socials, lang=_lang(project, cand, meta),
                          natural=cand.get("kind") != "slideshow", whole=cand.get("kind") == "slideshow")

    text = build(meta.get("title") or "")
    if last is not None and igpace.norm(text) == igpace.norm(last["caption"]):
        for alt in (cand.get("publish") or {}).get("titles") or []:
            other = build(str(alt or ""))
            if alt and igpace.norm(other) != igpace.norm(last["caption"]):
                return other
    return text


def drafts(project: Project, cand: dict) -> dict:
    """What each platform gets: generated, or the user's edit (kept per clip)."""
    from .. import youtube

    meta = _youtube_meta(project, cand)
    saved = clip_store(project, cand["id"])["drafts"]
    yt = saved.get("youtube") or {}
    desc = yt.get("description") if yt.get("description") is not None else meta.get("description") or ""
    lang = _lang(project, cand, meta)
    # 1.2.68: generated titles are made for views (ALL CAPS, emojis, #Shorts); typed ones stay as typed
    from ..titles import shortform

    moment = (cand.get("llm") or {}).get("moment_type")
    from ..titles import guide as guide_mod

    # 1.2.123: a text written in the creator's guide is already in its form: only "#shorts" at the end, on YouTube
    guided = ((cand.get("publish") or {}).get("title_checks") or {}).get("style") == "guide" \
        and guide_mod.on(lang) is not None
    if yt.get("title") is not None:
        title = social_title = yt["title"]
    elif guided:
        title = guide_mod.youtube_title(meta.get("title") or "")
        social_title = guide_mod.plain_title(meta.get("title") or "")
    else:
        title = shortform.views_title(meta.get("title") or "", lang, "youtube", moment)
        social_title = shortform.views_title(meta.get("title") or "", lang, "social", moment)
    # 1.2.66: the hashtags can be edited per clip too ("Edit per clip" of Share clips)
    typed_tags = isinstance(yt.get("hashtags"), list)
    tags = [str(h).lstrip("#") for h in yt["hashtags"] if str(h).strip("# ")] if typed_tags else meta.get("hashtags") or []
    if not typed_tags and tags and guided:  # 1.2.123: the guide's 10-11 (the 3 most important first)
        tags = [str(h).lstrip("#") for h in tags][:15]
    elif not typed_tags and tags:  # 1.2.104 (no AI hashtags = none: a manual clip without the AI stays empty): channel tag + 2-4 of the clip + #Shorts, never over 15 (titles.platformtext)
        from ..edit import brand
        from ..titles import platformtext

        tags = platformtext.youtube_hashtags(tags, lang, brand.channel_hashtags())
    full = P.compose_description(desc, tags, None, lang=lang, short=True)
    # 1.2.85: the YouTube tags can be edited per clip too (typed ones stay as typed, swears masked)
    ytags = [youtube.censor_text(str(x).strip(), lang) for x in yt["tags"] if str(x).strip()]         if isinstance(yt.get("tags"), list) else list(meta.get("tags") or [])
    out = {"youtube": {"title": youtube.censor_text(title, lang), "description": desc,
                       "full_description": youtube.censor_text(full, lang),
                       "hashtags": tags, "tags": ytags, "tags_typed": isinstance(yt.get("tags"), list),
                       "edited": bool(yt)}}
    for p in SOCIAL:
        mine = (saved.get(p) or {}).get("caption")
        out[p] = {"caption": youtube.censor_text(mine, lang) if mine is not None
                  else social_caption(project, cand, "reels" if p == "facebook" else p, {**meta, "title": social_title, "description": desc, "hashtags": tags}),
                  "edited": mine is not None}
    return out


def tags_length(tags: list[str]) -> int:
    """How YouTube counts its 500-character tag limit: the tags joined by commas, a tag with a
    space counted with its quotes."""
    parts = [str(x).strip() for x in tags if str(x).strip()]
    return sum(len(x) + (2 if " " in x else 0) for x in parts) + max(0, len(parts) - 1)


def hashtag_count(text: str) -> int:
    return len(re.findall(r"(?<![\w#])#[^\s#]+", text or ""))


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: max(0, limit - 1)]
    if " " in cut[-20:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,.;:-–") + "…"


def _shorten_caption(text: str, limit: int) -> str:
    """Keeps the hashtag line and the AI-voice line, shortens the body, drops socials first."""
    if len(text) <= limit:
        return text
    parts = text.split("\n\n")
    tags = [x for x in parts if x.strip().startswith("#")]
    body = [x for x in parts if not x.strip().startswith("#")]
    while body and len("\n\n".join(body + tags)) > limit and len(body) > 1:
        body.pop()
    head = "\n\n".join(body)
    tail = ("\n\n" + "\n\n".join(tags)) if tags else ""
    return (_shorten(head, max(10, limit - len(tail))) + tail)[:limit]


def _trim_hashtags(text: str, keep: int) -> str:
    seen = 0

    def one(m):
        nonlocal seen
        seen += 1
        return m.group(0) if seen <= keep else ""

    out = re.sub(r"(?<![\w#])#[^\s#]+", one, text or "")
    return re.sub(r"[ \t]{2,}", " ", out).replace(" \n", "\n").strip()


# ===================================================================== state per platform


def _rec(project: Project, cid: str, platform: str) -> dict:
    return (PF.records(project).get(cid) or {}).get(platform) or {}


def active_job(project_id: str, cid: str, platform: str) -> Job | None:
    for j in _app().jobs.for_project(project_id):
        if j.status in ACTIVE and j.params.get("clip_id") == cid and (
                (j.kind == "post" and j.params.get("platform") == platform)
                or (j.kind in ("platform_export", "platform_upload") and j.params.get("platform") == platform)):
            return j
    return None


def _social_state(project: Project, cid: str, platform: str) -> dict:
    rec = _rec(project, cid, platform)
    if platform == "tiktok":  # 1.2.106: numbers an older version read (no permission to refresh them) don't show
        rec = {k: v for k, v in rec.items() if k not in PF.STAT_FIELDS}
    j = active_job(project.id, cid, platform)
    st = rec.get("status")
    status = {"error": "failed", "exported": "idle", None: "idle"}.get(st, st)
    if j is not None:
        status = {"exporting": "preparing", "preparing": "preparing"}.get(j.stage or "", None) or (
            "uploading" if j.status == "running" and j.kind != "platform_export" else
            "preparing" if j.kind == "platform_export" else status if status in ("processing",) else "uploading")
        if rec.get("mode") == "semi":  # by hand: the job only makes the file
            status = "preparing"
    return {"platform": platform, "status": status, "progress": j.progress if j is not None and j.status == "running" else None,
            "url": rec.get("url"), "privacy": rec.get("privacy"), "publish_at": rec.get("publish_at"),
            "connection": rec.get("connection"), "posted_at": rec.get("posted_at"), "late": bool(rec.get("late")), "error": rec.get("error") if status == "failed" else None,
            "views": rec.get("views"), "likes": rec.get("likes"), "stats_at": rec.get("stats_at"),
            "next_try_at": rec.get("next_try_at") if status == "failed" else None,
            "make_public_url": TIKTOK_STUDIO if platform == "tiktok" and rec.get("privacy") == "self_only"
            and status in ("published", "processing") else None,
            "job": j.id if j is not None else None, "mode": rec.get("mode"), "manual": bool(rec.get("manual")),
            "remind_at": rec.get("remind_at") if status == "ready" else None,
            "remote": bool(rec.get("remote")), "fallback": rec.get("fallback"),
            "assist": rec.get("assist") if rec.get("mode") == "assist" or rec.get("assist_fallback") else None,
            "service_note": rec.get("service_note"),
            "shot": (rec.get("fallback") or {}).get("shot") or (rec.get("auto_error") or {}).get("shot")}


def _prep_progress(project_id: str, cid: str, js: list) -> float | None:
    """1.2.108: the card's bar also moves while the clip is made ready (its render, export or cover)."""
    from . import easy

    r = easy._render_jobs(project_id).get(cid)
    run = next((j for j in [*js, *([r] if r is not None else [])] if j.status == "running"), None)
    return run.progress if run is not None else None


def _youtube_state(project: Project, cid: str) -> dict:
    from .. import youtube
    from . import publishing as pub

    key = P.key_of(project.id, cid)
    item = P.get(key)
    live = state.live_upload(project, cid)
    js = pub._plan_jobs().get(key, [])
    st = pub.row_status(item, live, js, youtube.lock_state()["state"], P.now_utc())
    up = next((j for j in js if j.kind == "upload"), None)
    mapping = {"draft": "idle", "published": "published", "locked": "published", "failed": "failed"}
    status = mapping.get(st["status"], "scheduled")
    if st["status"] == "scheduled":
        step = st.get("step") or ""
        if "uploading" in step:
            status = "uploading"
        elif item and item.get("now") and item.get("after") and not js and                 (P.parse(item.get("next_try_at")) or _now()) > _now():
            status = "scheduled"  # 1.2.68: "tomorrow" / a picked day: uploads when that time comes
        elif item and item.get("now"):
            status = "preparing"
        elif step == "uploaded":
            status = "scheduled"
    wait = None  # 1.2.68: why a clip that should go now is still waiting (never silent)
    if status == "preparing" and item and not (live or {}).get("video_id"):
        why = (item.get("waiting") or {}).get("reason")
        if why == "bleep_check" or state.bleep_hold(project, cid):  # 1.2.70: never a silent "Sharing..."
            m, h = pub.WAIT_TEXT["bleep_check"]
            wait = {"code": "bleep_check", "message": m, "hint": h}
        elif why == "paused":
            wait = {"code": "paused", "message": "Waiting: ClipShift is paused while you play or the PC is busy."}
        elif why == "render":
            wait = {"code": "render", "message": pub.WAIT_TEXT["render"][0]}
        elif why == "reconnect":  # 1.2.103: Google signed us out: queued, one-click reconnect
            m, h = pub.WAIT_TEXT["reconnect"]
            wait = {"code": "reconnect", "message": m, "hint": h}
        elif item.get("error"):
            wait = {"code": (item["error"] or {}).get("fix") or "retry", "message": item["error"].get("message"),
                    "hint": item["error"].get("hint"), "next_try_at": item.get("next_try_at")}
        else:  # 1.2.80: its export / upload waits in line behind other work (was a silent "Preparing")
            queued = next((j for j in js if j.status == "queued"), None)
            if queued is not None:
                from . import app as A

                order = [j.id for j in A.jobs.lane_order(queued.lane)]
                ahead = order.index(queued.id) if queued.id in order else 0
                wait = {"code": "queued", "ahead": ahead,
                        "message": f"Waiting for its turn: ClipShift finishes {ahead} other task(s) first."}
    vid = (live or {}).get("video_id")
    private = bool(live) and (live or {}).get("privacy") == "private" and         (live or {}).get("requested_privacy") in ("public", "unlisted") and not (live or {}).get("publish_at")
    return {"platform": "youtube", "status": status, "wait": wait,
            "private_notice": {"studio_url": youtube.STUDIO_URL.format(id=vid)} if private or st["status"] == "locked" else None,
            "studio_url": youtube.STUDIO_URL.format(id=vid) if vid else None,
            "progress": up.progress if up is not None and up.status == "running" else
            _prep_progress(project.id, cid, js) if status == "preparing" else None,
            "url": (live or {}).get("url"), "privacy": "private" if st["status"] == "locked" else (live or {}).get("privacy"),
            "publish_at": (item or {}).get("publish_at") or (live or {}).get("publish_at")
            or ((item or {}).get("after") if status == "scheduled" else None),
            "posted_at": (live or {}).get("uploaded_at"), "late": False,
            "error": (item or {}).get("error") if status == "failed" else None,
            "views": (live or {}).get("views"), "likes": (live or {}).get("likes"),
            "stats_at": (live or {}).get("stats_at"), "next_try_at": (item or {}).get("next_try_at"),
            "locked": st["status"] == "locked", "make_public_url": None, "job": up.id if up else None}


def _history_overlay(project: Project, cid: str, states: dict) -> dict:
    """polish-1: a clip shared before counts as shared, also when it was shared from an older
    project of the same video or before the clip was re-made (history.shared_clips): the board shows
    "Shared" and "Share all" never uploads it twice."""
    from .. import history

    try:
        got = history.shared_clips(project).get(cid) or {}
    except Exception:  # noqa: BLE001 - the history is extra, never breaks the board
        return states
    # 1.2.105: an upload taken back (unscheduled / deleted) before the history knew how to forget it
    gone = {u.get("video_id") for u in state.load_uploads(project).get(cid, [])
            if u.get("cancelled") or u.get("deleted_at")} if (got.get("youtube") or {}).get("video_id") else set()
    for p, post in got.items():
        if p == "youtube" and post.get("video_id") and post["video_id"] in gone:
            continue
        cur = states.get(p)
        if not isinstance(cur, dict) or cur.get("status") not in ("idle", "failed", "cancelled", "paused"):
            continue
        states[p] = {**cur, "status": "published", "url": post.get("url") or cur.get("url"),
                     "posted_at": cur.get("posted_at") or post.get("at"), "error": None, "wait": None,
                     "from_history": True, "manual": bool(post.get("manual"))}
    return states


def clip_states(project: Project, cid: str) -> dict:
    """{"youtube": {...}, "tiktok": {...}, "reels": {...}, "total_views", "everywhere"}"""
    out = {"youtube": _youtube_state(project, cid)}
    for p in SOCIAL:
        out[p] = _social_state(project, cid, p)
    from . import manual  # 1.2.68: prepared / posted by hand ("Upload manually")

    out = manual.overlay(project, cid, out)
    out = _history_overlay(project, cid, out)
    views = [s.get("views") for s in (out[p] for p in PLATFORMS) if isinstance(s.get("views"), int)]
    want = targets()
    return {**out, "total_views": sum(views) if views else None,
            "everywhere": bool(want) and all(out[p]["status"] == "published" for p in want)}


# ===================================================================== accounts + quotas


def accounts() -> dict:
    from .. import youtube

    st = youtube.status()
    so = st.get("signed_out")
    tok_channels = st.get("channels") or []
    yt_pill = "ok" if st["connected"] and st.get("channel") else (
        "attention" if st["connected"] else "signed_out")
    reason = None if yt_pill == "ok" else ("no_channel" if st["connected"] else "signed_out" if so else "not_connected")
    if st["connected"] and not st.get("manage"):
        yt_pill, reason = "attention", "scope"
    ch = st.get("channel") if isinstance(st.get("channel"), dict) else {}
    yt = {"platform": "youtube", "connected": st["connected"], "handle": ch.get("title"), "name": ch.get("title"),
          "avatar": bool(ch.get("thumbnail") or next((c.get("thumbnail") for c in tok_channels if c.get("thumbnail")), None)),
          "health": {"pill": yt_pill, "reason": reason, "message": (so or {}).get("reason") if so else None},
          "audited": True, "has_app": bool(st.get("ready")), "connected_at": st.get("connected_at"),
          "encrypted": True, "stats": st["connected"], "mode": "api"}
    # 1.2.82: the Instagram card hides Meta's development-mode note / App Review box / post counter while
    # Meta automation is off (Instagram is posted by hand or assisted)
    return {"youtube": yt, "tiktok": PF.account("tiktok"), "reels": {**PF.account("reels"), "meta_off": not PF.meta_on()},
            "facebook": PF.account("facebook")}


def _posts_last_day(platform: str) -> int:
    since = time.time() - 86400
    n = 0
    for project in _app().list_projects():
        for plats in PF.records(project).values():
            r = (plats or {}).get(platform) or {}
            if (r.get("publish_id") or r.get("media_id") or r.get("post_id")) and float(r.get("init_at") or 0) > since:
                n += 1
    return n


def quotas(fetch: bool = True) -> dict:
    from .. import youtube

    q = youtube.quota_view()
    ig = PF.ig_quota() if fetch and PF.connected("reels") else None
    return {"youtube": {"used": q["used"], "total": q["limit"], "uploads_left": q["uploads_left"],
                        "resets_at": q["resets_at"], "mode": q["mode"], "exact": q["exact"],
                        "mine_today": q["mine_today"], "exhausted": q["exhausted"]},
            "facebook": None,
            "tiktok": None,  # polish-1: no daily cap of our own for TikTok
            "reels": ig and {"used": ig["used"], "total": ig["total"]} or {"used": _posts_last_day("reels"),
                                                                           "total": 50, "approx": True}}


# ===================================================================== checks + one-tap fixes


def _problem(platform: str, code: str, fix: str | None = None, **params) -> dict:
    return {"platform": platform, "code": code, "fix": fix, "params": params}


def _tiktok_view(settings: dict, fresh: bool = False, conn: str | None = None) -> dict:
    """creator info + the rules the post screen needs (or why it isn't available)."""
    if not PF.connected("tiktok", conn):
        return {"ok": False, "audited": False}
    audited = bool((PF.load_app("tiktok") or {}).get("audited"))
    try:
        info = PF.tiktok_creator_info(fresh=fresh, conn=conn)  # fresh: the post screen opens (TikTok's rule)
    except ClipShiftError as exc:
        return {"ok": False, "audited": audited, "error": {"message": exc.message, "hint": exc.hint,
                                                            "code": getattr(exc, "code", None)}}
    opts = info["privacy_options"] if audited else ["SELF_ONLY"]
    return {"ok": True, "audited": audited, "creator": {k: info[k] for k in ("username", "nickname")},
            "privacy_options": opts, "comment_disabled": info["comment_disabled"],
            "duet_disabled": info["duet_disabled"], "stitch_disabled": info["stitch_disabled"],
            "max_seconds": info["max_seconds"], "settings": settings,
            "privacy": settings.get("privacy") if audited else "SELF_ONLY",
            "music_url": MUSIC_URL, "branded_url": BRANDED_URL}


def problems(project: Project, cand: dict, want: list[str], d: dict, tt: dict | None, acc: dict,
             duration: float, quota: dict | None = None, modes: dict | None = None) -> list[dict]:
    out: list[dict] = []
    for p in want:
        a = acc[p]
        semi = (modes or {}).get(p) in ("browser", *OWN_WAY)  # by hand / browser: no API account,
        # no API quota, no API post screen (the browser lane keeps its own daily limit)
        if semi:
            pass
        elif p == "youtube" and a["health"].get("reason") == "signed_out":
            pass  # 1.2.103: queued until the one-click reconnect, then it goes by itself
        elif not a["connected"]:  # (the content checks still run: fix everything in one go)
            out.append(_problem(p, "not_connected", "connect"))
        elif a["health"]["pill"] == "signed_out":
            out.append(_problem(p, "signed_out", "connect"))
        lim = LIMITS[p]
        top = (tt or {}).get("max_seconds") if p == "tiktok" and (tt or {}).get("ok") else lim["max_seconds"]
        if duration > (top or lim["max_seconds"]) + 0.05:
            out.append(_problem(p, "too_long", "turn_off", max=int(top or lim["max_seconds"]), dur=round(duration)))
        if duration < lim["min_seconds"]:
            out.append(_problem(p, "too_short", "turn_off", min=lim["min_seconds"]))
        if p == "youtube":
            t = d["youtube"]["title"].strip()
            if not t:
                out.append(_problem(p, "title_empty", "edit"))
            elif len(t) > lim["title"]:
                out.append(_problem(p, "title_too_long", "shorten_title", n=len(t), max=lim["title"]))
            # 1.2.85: tags you typed are told, never cut quietly; the written ones are fitted at upload
            # (youtube.clean_tags), as always: blocking those stopped every share of a clip with many tags
            if d["youtube"].get("tags_typed") and tags_length(d["youtube"].get("tags") or []) > lim["tags"]:
                out.append(_problem(p, "tags_too_long", "edit", n=tags_length(d["youtube"]["tags"]), max=lim["tags"]))
            if len(d["youtube"]["full_description"]) > lim["description"]:
                out.append(_problem(p, "description_too_long", "shorten_description",
                                    n=len(d["youtube"]["full_description"]), max=lim["description"]))
            continue
        cap = d[p]["caption"]
        if len(cap) > lim["caption"]:
            out.append(_problem(p, "caption_too_long", "shorten_caption", n=len(cap), max=lim["caption"]))
        if p == "reels" and hashtag_count(cap) > lim["hashtags"]:
            out.append(_problem(p, "too_many_hashtags", "trim_hashtags", n=hashtag_count(cap), max=lim["hashtags"]))
        if p == "reels" and _same_as_last_ig(project, cand["id"], cap):  # 1.2.62: no identical captions in a row
            out.append(_problem(p, "same_caption", "vary_caption"))
        if semi:
            continue
        q = (quota or {}).get(p) or {}
        if q.get("total") and q.get("used", 0) >= q["total"]:
            out.append(_problem(p, "quota_full", "plan", used=q["used"], total=q["total"]))
        if p == "tiktok" and tt is not None:
            if not tt.get("ok"):
                if tt.get("error"):
                    out.append(_problem(p, "cannot_post", None, message=tt["error"]["message"]))
                continue
            s = tt["settings"]
            if tt["audited"] and not s.get("privacy"):
                out.append(_problem(p, "privacy_missing", "choose_privacy"))
            elif tt["audited"] and s.get("privacy") not in tt["privacy_options"]:
                out.append(_problem(p, "privacy_missing", "choose_privacy"))
            if s.get("disclose") and not (s.get("brand_organic") or s.get("brand_content")):
                out.append(_problem(p, "disclosure_incomplete", "choose_disclosure"))
            if s.get("disclose") and s.get("brand_content") and tt["privacy"] == "SELF_ONLY":
                out.append(_problem(p, "branded_private", "fix_branded" if tt["audited"] else "no_branded"))
    held = state.bleep_hold(project, cand["id"])
    if held and want:
        out.insert(0, _problem("all", "bleep_hold", "bleep_check", n=held))
    return out


AUTO_FIXES = ("shorten_caption", "trim_hashtags", "vary_caption")


def problem_text(x: dict) -> str:
    """A problem in plain words (for a platform held back on its own, 1.2.70)."""
    name = NAMES.get(x["platform"], x["platform"])
    pr = x.get("params") or {}
    return {"too_long": f"This clip is too long for {name} (at most {pr.get('max')} s).",
            "too_short": f"This clip is too short for {name} (at least {pr.get('min')} s).",
            "bleep_hold": "A swear in this clip is still heard: listen to it once and press \"I checked it\".",
            "title_empty": "This clip has no title yet.", "consent": "TikTok wants you to choose who can see the video: use \"Choose\" for it.",
            "privacy_missing": "TikTok wants you to choose who can see the video: use \"Choose\" for it.",
            "not_connected": f"{name} isn't connected.", "signed_out": f"{name} needs you to connect again.",
            "quota_full": f"{name} takes no more posts today.", "cannot_post": str(pr.get("message") or f"{name} can't take posts now."),
            }.get(x["code"], f"{name}: fix the marked problem first.")


def apply_fix(project: Project, cid: str, platform: str, code: str) -> dict:
    """The one-tap fixes the server can make (the rest are buttons in the UI)."""
    A = _app()
    cand = state.effective_cand(A._cand(project, cid), state.load_review(project))
    d = drafts(project, cand)
    if code == "shorten_title":
        save_clip_store(project, cid, drafts={"youtube": {"title": _shorten(d["youtube"]["title"], LIMITS["youtube"]["title"])}})
    elif code == "shorten_description":
        room = LIMITS["youtube"]["description"] - (len(d["youtube"]["full_description"]) - len(d["youtube"]["description"]))
        save_clip_store(project, cid, drafts={"youtube": {"description": _shorten(d["youtube"]["description"], max(50, room))}})
    elif code == "shorten_caption" and platform in SOCIAL:
        save_clip_store(project, cid, drafts={platform: {"caption": _shorten_caption(d[platform]["caption"], LIMITS[platform]["caption"])}})
    elif code == "trim_hashtags" and platform == "reels":
        save_clip_store(project, cid, drafts={"reels": {"caption": _trim_hashtags(d["reels"]["caption"], LIMITS["reels"]["hashtags"])}})
    elif code == "vary_caption" and platform == "reels":
        save_clip_store(project, cid, drafts={"reels": {"caption": _varied_caption(project, cand, d["reels"]["caption"])}})
    elif code == "no_branded":
        save_clip_store(project, cid, tiktok={"brand_content": False})
    elif code == "fix_branded":
        tt = clip_store(project, cid)["tiktok"]
        if tt.get("privacy") == "SELF_ONLY":
            save_clip_store(project, cid, tiktok={"privacy": None})
    else:
        raise ClipShiftError("This fix isn't available here.")
    return view(project, cid)


def _same_as_last_ig(project: Project, cid: str, caption: str) -> bool:
    if _rec(project, cid, "reels").get("status") in ("published", "processing"):
        return False  # this one is out already
    last = igpace.last_before(igpace.events(_app()), (project.id, cid))
    return last is not None and bool(caption.strip()) and igpace.norm(caption) == igpace.norm(last["caption"])


def _varied_caption(project: Project, cand: dict, caption: str) -> str:
    """The Instagram caption made different from the last post's: the generated one (other title,
    rotated hashtags), else the same text with the hashtag line rotated, else a short closing line."""
    last = igpace.last_before(igpace.events(_app(), fresh=True), (project.id, cand["id"]))
    if last is None:
        return caption
    gen = social_caption(project, cand, "reels")
    if igpace.norm(gen) != igpace.norm(last["caption"]):
        return gen
    blocks = caption.split("\n\n")
    for i, b in enumerate(blocks):
        tags = b.split()
        if len(tags) > 1 and all(t.startswith("#") for t in tags):
            blocks[i] = " ".join(tags[1:] + tags[:1])
            out = "\n\n".join(blocks)
            if igpace.norm(out) != igpace.norm(last["caption"]):
                return out
    return caption.rstrip() + "\n\n" + _now().strftime("%d.%m.")


def _source_info(project: Project, cid: str) -> dict:
    """Which file TikTok / Instagram get: the rendered 9:16 clip (ready / still rendering) or an
    export with the platform preset made first (clips that were never rendered)."""
    from .easy import _render_jobs

    j = _render_jobs(project.id).get(cid)
    clip = state.load_clips(project).get(cid)
    if j is not None and j.status in ACTIVE:
        return {"kind": "rendering", "file": None}
    if clip and (project.dir / "clips" / clip["file"]).is_file() and not _clip_outdated(project, cid, clip):
        return {"kind": "clip", "file": str(project.dir / "clips" / clip["file"]), "stamp": clip.get("rendered_at")}
    return {"kind": "export", "file": None}


def _clip_outdated(project: Project, cid: str, clip: dict) -> bool:
    """1.2.45: the rendered clip no longer matches your edits (a bleep moved / added / switched
    off, a cut, a caption fix) -> the post makes a fresh export from the edited clip instead
    (never the old file). Judged with the options the clip was rendered with."""
    try:
        from .easy import bleep_stale

        if bleep_stale(project, cid, clip):
            return True  # 1.2.122: made with the other "Bleep swears" choice: a fresh one, never this file
    except Exception:  # noqa: BLE001 - can't tell: a fresh export, never a file that may have the wrong sound
        return True
    if "edit_fp" not in clip and "bleep_fp" not in clip:
        return False  # not a render of this app's render job (nothing to compare with)
    try:
        from ..clips import ClipOptions
        from ..edit import bleepcheck

        A = _app()
        review = state.load_review(project)
        cand = A._cand(project, cid)
        opts = {**ClipOptions().to_dict(), **(clip.get("options") or {})}
        if (clip.get("edit_fp") or "") != state.edit_fingerprint(cand, review, opts):
            return True
        # 1.2.87: this clip's own bleep inputs only (another clip's swear check never sends it to a fresh export)
        if clip.get("bleep_fp") and not bleepcheck.bleeps_current(project, clip, state.effective_cand(cand, review), opts):
            return True
    except Exception:  # noqa: BLE001 - can't tell: the rendered clip, as before
        return False
    return False


def cover_ms(cand: dict) -> int:
    """The frame TikTok / Instagram show as the cover: the clip's peak moment."""
    peak = cand.get("peak")
    start, dur = float(cand.get("start") or 0), float(cand.get("duration") or 0)
    if peak is None:
        return 0
    return int(max(0.0, min(dur - 0.2, float(peak) - start)) * 1000)


def view(project: Project, cid: str, want: list[str] | None = None, fresh: bool = False, by_hand=()) -> dict:
    """Everything the publish preview shows for one clip."""
    A = _app()
    review = state.load_review(project)
    cand = state.effective_cand(A._cand(project, cid), review)
    want = [p for p in (want if want is not None else targets()) if p in PLATFORMS]
    d = drafts(project, cand)
    acc = accounts()
    store = clip_store(project, cid)
    modes = {**modes_now(), **dict.fromkeys(by_hand, "semi")}  # 1.2.117: you finish these yourself this time
    tt = _tiktok_view(store["tiktok"], fresh) if modes["tiktok"] == "api" and "tiktok" in want else None
    q = quotas(fetch="reels" in want)  # 1.2.116: YouTube alone never waits for an answer from Meta
    states = clip_states(project, cid)
    todo = [p for p in want if states[p]["status"] in ("idle", "failed", "cancelled")]
    probs = problems(project, cand, todo, d, tt, acc, float(cand["duration"]), q, modes)
    src = _source_info(project, cid)
    from . import publishing as pub

    return {"project_id": project.id, "clip_id": cid, "targets": want, "drafts": d, "accounts": acc,
            "states": states, "problems": probs, "tiktok": tt, "quota": q, "limits": LIMITS,
            "duration": float(cand["duration"]), "cover_ms": cover_ms(cand), "source": src["kind"],
            "ai_voice": ai_voice(project, cid), "cover_kind": pub.default_cover_kind(project, cid, review),
            "bleep_hold": state.bleep_hold(project, cid), "lead_s": LEAD_S,
            "ready": src["kind"] != "rendering", "modes": modes,
            "title_choice": _title_choice(project, A._cand(project, cid))}


def _title_choice(project: Project, cand: dict) -> dict:
    from .share import title_choice

    try:
        return title_choice(project, cand)
    except Exception:  # noqa: BLE001 - the options are a help, never break the preview
        return {"options": [], "pick": None}


def modes_now() -> dict:
    """semi (default): ClipShift makes the file, copies the caption and opens the upload page,
    you paste and post; api: posted by itself (automatic posting on + a working token)."""
    return {"youtube": "api", **{p: PF.mode(p) for p in SOCIAL}}


# ===================================================================== start


def _youtube_start(project: Project, cand: dict, when: datetime | None, d: dict,
                   after: datetime | None = None) -> dict:
    """Through the 1.2.7 publish plan: publishAt for a planned time, now = upload right away.
    1.2.68 `after`: upload (public at once) when that time has come: "put the rest on tomorrow"
    (today's YouTube uploads are used up, so the upload itself has to wait for Google's reset)."""
    from .. import youtube
    from . import easy as WE, publishing as pub

    A = _app()
    key = P.key_of(project.id, cand["id"])
    if state.live_upload(project, cand["id"]):
        return {"status": "published"}
    if any(j.kind == "upload" for j in pub._plan_jobs().get(key, [])):
        return {"status": "uploading"}
    item = P.get(key)
    if item is None:
        # a photo slideshow's one video is always sent as it is (it has no recording to cut it from again)
        ready = E.load(project)["easy"] or project.load_meta().get("kind") == "slideshow"
        easy = ready and _source_info(project, cand["id"])["kind"] != "export"
        item = WE._plan_meta(project, cand, E.clip_prefs(E.load(project), cand["id"])) if easy \
            else pub._item_for(project, cand["id"])
    meta = {**item["meta"], "title": youtube.clean_text(d["youtube"]["title"], 100),
            "description": d["youtube"]["description"], "hashtags": d["youtube"]["hashtags"],
            "tags": d["youtube"].get("tags") or []}
    pub._restart_clip(project.id, cand["id"])
    if after is not None:
        P.put({**P.unschedule(item), "meta": meta, "prep": item.get("prep") or {}, "now": True,
               "next_try_at": _iso(after), "after": _iso(after)})
        pub.scheduler.poke()
        return {"status": "scheduled", "publish_at": _iso(after), "after": True}
    if when is None:
        P.put({**P.unschedule(item), "meta": meta, "prep": item.get("prep") or {}, "now": True})
        if not youtube.connected() and youtube.signed_out() is not None:  # 1.2.103: waits for the reconnect
            P.patch(key, waiting={"reason": "reconnect", "since": _iso(_now())})
            pub.scheduler.poke()
            return {"status": "preparing", "waits_reconnect": True}
        it = P.get(key)
        step, info = pub.next_step(project, A._cand(project, cand["id"]), it)
        if step == "upload":
            body = pub.upload_body(project, A._cand(project, cand["id"]), it, info["source"], info.get("ab"))
            if info["source"] == "clip":
                body["thumbnail"] = "cover"
            A.submit_upload(project.id, cand["id"], body)
            return {"status": "uploading"}
        if step == "export":
            pub.submit_export_for(key, info)
        elif step == "burn":
            pub.submit_cover_burn(key, info)
        pub.scheduler.poke()
        return {"status": "preparing"}
    P.put({**item, "meta": meta})
    res = pub.schedule([{"project_id": project.id, "clip_id": cand["id"], "publish_at": _iso(when)}], "manual")
    if not res["planned"]:
        raise ClipShiftError("Couldn't plan this clip on YouTube.", (res["skipped"] or [{}])[0].get("reason"))
    return {"status": "scheduled", "publish_at": res["planned"][0]["publish_at"], "moved": res["planned"][0]["moved"]}


def start(project: Project, cid: str, body: dict) -> dict:
    """POST /api/publish/{project}/{clip}. body: {platforms, when: "now" | ISO time, consent (TikTok),
    drafts?: {youtube: {title, description}, tiktok: {caption}, reels: {caption}}, tiktok?: {...}}."""
    from .. import sample

    sample.refuse_publish(project)
    A = _app()
    want = [p for p in (body.get("platforms") or []) if p in PLATFORMS]
    if not want:
        raise ClipShiftError("Switch on at least one platform.")
    if body.get("remember", True):
        set_targets(want)
    if isinstance(body.get("drafts"), dict) or isinstance(body.get("tiktok"), dict):
        save_clip_store(project, cid, drafts=body.get("drafts") if isinstance(body.get("drafts"), dict) else None,
                        tiktok=body.get("tiktok") if isinstance(body.get("tiktok"), dict) else None)
    when_raw = body.get("when") or "now"
    if when_raw == "auto":  # 1.2.68: no automatic spreading over the next days: "auto" is "now"
        when_raw = "now"
    when = None if when_raw == "now" else P.parse(when_raw)
    if when_raw != "now" and when is None:
        raise ClipShiftError("Pick a date and time for the plan.")
    if when is not None and when < _now() + timedelta(seconds=LEAD_S - 5):
        raise ClipShiftError("The planned time has to be a few minutes ahead.", "Pick a later time, or post now.")
    hands = [p for p in (body.get("by_hand") or []) if p in SOCIAL]
    with _start_lock:
        def look() -> dict:
            got = view(project, cid, want, by_hand=hands)
            if got["modes"]["tiktok"] == "service" and not body.get("consent"):
                got["modes"]["tiktok"] = PF.hand_mode("tiktok")  # 1.2.119: never posted without the line about TikTok's rules
            return got

        v = look()
        todo = [p for p in want if v["states"][p]["status"] in ("idle", "failed", "cancelled")]
        if "tiktok" in todo and v["modes"]["tiktok"] == "api" and not body.get("consent"):
            raise ClipShiftError("Confirm TikTok's Music Usage Confirmation first.")
        # 1.2.70: a platform you finish by hand (semi / assist) never holds up the automatic ones:
        # its own problems are fixed where ClipShift can, else only that platform stays back
        hand = {p for p in todo if v["modes"].get(p) in OWN_WAY}
        blocking = [x for x in v["problems"] if x["platform"] not in hand]
        if blocking:
            e = ClipShiftError("Fix the marked problems first.", None)
            e.code = "problems"  # type: ignore[attr-defined]
            e.problems = blocking  # type: ignore[attr-defined]
            raise e
        held_back: dict[str, dict] = {}
        for x in (x for x in v["problems"] if x["platform"] in hand):
            if x["fix"] in AUTO_FIXES:
                try:
                    apply_fix(project, cid, x["platform"], x["fix"])
                    continue
                except ClipShiftError:
                    pass
            if x["fix"] == "turn_off":
                held_back[x["platform"]] = {"status": "failed", "error": {"message": problem_text(x), "hint": None}}
        if held_back or any(x["platform"] in hand for x in v["problems"]):
            todo = [p for p in todo if p not in held_back]
            v = look()
        if not v["ready"] and any(p in todo for p in SOCIAL):
            pass  # still rendering: the post job waits for the clip (status "preparing")
        cand = state.effective_cand(A._cand(project, cid), state.load_review(project))
        results: dict[str, dict] = {p: {"status": v["states"][p]["status"], "skipped": True}
                                    for p in want if p not in todo}
        results.update(held_back)
        # YouTube first: a full day moves its time, and TikTok / Instagram follow that time
        if "youtube" in todo:
            try:
                after = P.parse(body.get("youtube_after")) if body.get("youtube_after") else None
                results["youtube"] = _youtube_start(project, cand, when, v["drafts"], after)
                if results["youtube"].get("publish_at") and after is None:  # TikTok / Instagram follow a planned time
                    when = P.parse(results["youtube"]["publish_at"]) or when
            except ClipShiftError as exc:
                results["youtube"] = {"status": "failed", "error": {"message": exc.message, "hint": exc.hint}}
        for p in (x for x in todo if x in SOCIAL):
            try:
                results[p] = _social_start(project, cand, p, when, v, (body.get("accounts") or {}).get(p)
                                           if isinstance(body.get("accounts"), dict) else None)
            except ClipShiftError as exc:
                PF.record(project, cid, p, status="failed", error={"message": exc.message, "hint": exc.hint,
                                                                   "kind": "fatal"})
                results[p] = {"status": "failed", "error": {"message": exc.message, "hint": exc.hint}}
    return {"results": results, "view": view(project, cid, want)}


def _social_start(project: Project, cand: dict, platform: str, when: datetime | None, v: dict,
                  account: str | None = None) -> dict:
    cid = cand["id"]
    rec = _rec(project, cid, platform)
    if rec.get("status") in ("published", "processing") or rec.get("media_id") or rec.get("publish_sent") or \
            (rec.get("publish_id") and rec.get("status") not in ("failed", "cancelled")):
        return {"status": rec.get("status") or "processing", "skipped": True}  # never twice
    if rec.get("status") == "scheduled" and (rec.get("via") == "chrome" or rec.get("remote")):
        return {"status": "scheduled", "skipped": True}  # planned on the platform already
    from . import servicepost

    if (rec.get("error") or {}).get("code") == "check_first":  # 1.2.119: it may be out: only this platform's own "Retry" posts it again
        return {"status": "failed", "skipped": True, "error": rec["error"]}
    if servicepost.in_flight(rec):  # sent: only followed
        PF.record(project, cid, platform, mode="service", status="processing", error=None)
        submit(project.id, cid, platform)
        return {"status": "processing", "skipped": True}
    if rec.get("submitted_at") and rec.get("status") not in ("cancelled",) and not rec.get("cleared"):
        return {"status": rec.get("status") or "processing", "skipped": True}  # pressed "Post" once: look it up
    try:  # polish-1: shared before (another project of this video, the old publish queue): not again
        from .. import history

        live = "published" if (history.shared_clips(project).get(cid) or {}).get(platform) else None
    except Exception:  # noqa: BLE001
        live = None
    if live:
        return {"status": live, "skipped": True}
    if active_job(project.id, cid, platform) is not None:
        return {"status": "uploading", "skipped": True}
    ai = v["ai_voice"]
    caption = v["drafts"][platform]["caption"]
    paced = None
    if platform == "reels":  # 1.2.68: the 4-hour pace is only a warning now (Share shows it), never a delay
        igpace.forget_cache()
    if rec.get("service") or rec.get("service_note"):
        PF.record(project, cid, platform, service_note=None, service=servicepost._clean(rec.get("service") or {}))
    if v["modes"][platform] == "service":
        PF.record(project, cid, platform, mode="service", caption=caption, ai_voice=ai if ai["dub"] else None,
                  ai_label=bool(ai["label"]), error=None, attempts=0, next_try_at=None, late=False, cover_ms=v["cover_ms"],
                  settings=clip_store(project, cid)["tiktok"] if platform == "tiktok" else None,
                  consent_at=time.time() if platform == "tiktok" else None, privacy=None,
                  status="scheduled" if when else "preparing", publish_at=_iso(when) if when else None, remind_at=None,
                  file=None, folder=None, shared_at=None, manual=None, url=None, assist=None, assist_fallback=None,
                  fallback=None, publish_id=None, container_id=None, video_id=None, submitted_at=None)
        if when:
            return {"status": "scheduled", "publish_at": _iso(when), "mode": "service"}
        submit(project.id, cid, platform)
        return {"status": "preparing", "mode": "service"}
    if v["modes"][platform] == "assist":  # 1.2.70: filled in in your browser, you click Post
        # 1.2.117: a planned post goes out by itself through the platform's browser (TikTok Studio
        # / instagram.com) when ClipShift is logged in there; "now" stays assisted (you press Post)
        if when is not None and _browser_mod(platform).ready():
            return _browser_start(project, cand, when, v, caption, platform)
        PF.record(project, cid, platform, mode="assist", caption=caption, ai_voice=ai if ai["dub"] else None,
                  ai_label=bool(ai["label"]), error=None, attempts=0, next_try_at=None, late=False,
                  status="scheduled" if when else "preparing", publish_at=_iso(when) if when else None,
                  remind_at=None, file=None, folder=None, shared_at=None, manual=None, url=None, assist=None,
                  assist_fallback=None, fallback=None)
        if when:  # at that time the page opens filled in (the publish loop starts it)
            return {"status": "scheduled", "publish_at": _iso(when), "mode": "assist"}
        submit(project.id, cid, platform)
        return {"status": "preparing", "mode": "assist", "upload_page": PF.UPLOAD_PAGE[platform]}
    if v["modes"][platform] == "semi":  # by hand: make the file now, whatever the planned time
        PF.record(project, cid, platform, mode="semi", caption=caption, ai_voice=ai if ai["dub"] else None,
                  error=None, attempts=0, next_try_at=None, late=False, status="preparing",
                  publish_at=None, remind_at=_iso(when) if when else None, file=None, folder=None,
                  shared_at=None, manual=None, url=None, notified_at=None if when else time.time(),
                  assist=None, assist_fallback=None, fallback=None)
        submit(project.id, cid, platform)
        out = {"status": "preparing", "mode": "semi", "upload_page": PF.UPLOAD_PAGE[platform]}
        if paced is not None:
            out.update(paced_to=_iso(paced), pace_hours=igpace.MIN_GAP_HOURS)
        return out
    if v["modes"][platform] == "browser":
        return _browser_start(project, cand, when, v, caption, platform)
    if platform == "reels" and not PF.meta_on():  # 1.2.50: never through Meta's API
        raise ClipShiftError("Automatic Instagram posting is switched off.", "Instagram is in Manual mode.")
    conn = PF.pick_account(platform, account)  # 1.2.112: per-post account (empty = the active one)
    if not conn:
        raise ClipShiftError("Connect the account first.", "Connect it in Settings → Accounts.")
    settings = dict(v["tiktok"]["settings"]) if platform == "tiktok" and v.get("tiktok") else None
    if platform == "tiktok" and settings is not None and not v["tiktok"]["audited"]:
        settings["privacy"] = "SELF_ONLY"
    PF.record(project, cid, platform, mode="api", caption=caption, settings=settings, ai_label=bool(ai["label"]),
              connection=conn,
              error=None, attempts=0, next_try_at=None, late=False, cover_ms=v["cover_ms"],
              intent=f"{int(time.time() * 1000)}", consent_at=time.time() if platform == "tiktok" else None,
              status="scheduled" if when else "preparing", publish_at=_iso(when) if when else None,
              file=None if rec.get("status") != "failed" and not rec.get("file_fixed") else rec.get("file"))
    if when:
        return {"status": "scheduled", "publish_at": _iso(when),
                **({"paced_to": _iso(paced), "pace_hours": igpace.MIN_GAP_HOURS} if paced is not None else {})}
    submit(project.id, cid, platform)
    return {"status": "uploading"}


# ===================================================================== the post job


def submit(project_id: str, cid: str, platform: str, job_id: str | None = None, attempt: int = 1) -> Job:
    A = _app()
    project = A.get_project(project_id)
    cand = A._cand(project, cid)
    title = ((cand.get("publish") or {}).get("titles") or [None])[0] or (cand.get("text") or "")[:90]

    def run(job: Job):
        return run_post(project_id, cid, platform, job)

    return A.jobs.submit("post", "net", project_id,
                         {"clip_id": cid, "platform": platform, "rank": cand.get("rank"), "title": title,
                          "project_title": project.load_meta().get("title") or project_id},
                         run, key=f"post:{project_id}:{cid}:{platform}", persist=True, job_id=job_id, attempt=attempt)


def rebuild(d: dict, keep_id: str | None, attempt: int):
    p = d.get("params") or {}
    return submit(d["project_id"], p["clip_id"], p["platform"], job_id=keep_id, attempt=attempt)


def _check_cancel(job: Job | None) -> None:
    if job is not None and job.cancel_requested:
        raise JobCancelled()


def _wait(job: Job | None, seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        _check_cancel(job)
        time.sleep(min(0.25, max(0.0, end - time.time())))


_making_lock = threading.Lock()
_making: set[tuple] = set()  # (project, clip, preset) being exported for a post right now
_made: dict[tuple, tuple[str, Path, tuple]] = {}  # ... -> (what it was made from, the file, its size and time)


def _one_export(key: tuple, what: str, job: Job | None, make) -> Path:
    """1.2.119: Instagram and Facebook take the same export. Two posts of one clip run at the same time: both wrote
    the same file and one of them failed. Now the first makes it, the other waits and sends the same video."""
    def same() -> Path | None:
        was, path, stamp = _made.get(key) or ("", None, ())
        return path if path and was == what and path.is_file() and _stamp(path) == stamp else None

    while True:
        with _making_lock:
            if got := same():
                return got
            if key not in _making:
                _making.add(key)
                break
        _wait(job, 0.5)  # no lock is held here: the one that makes it may need the GPU
    try:
        path = make()
        with _making_lock:
            if len(_made) > 200:
                _made.clear()
            _made[key] = (what, path, _stamp(path))
        return path
    finally:
        with _making_lock:
            _making.discard(key)


def _stamp(path: Path) -> tuple:
    st = path.stat()
    return st.st_size, st.st_mtime_ns


def _file_for(project: Project, cid: str, platform: str, rec: dict, job: Job | None) -> Path:
    """The video this post sends: the one an earlier step of this post used, else the rendered
    clip, else a fresh export with the platform preset (made here, in the job)."""
    if rec.get("file") and Path(rec["file"]).is_file() and (rec.get("publish_id") or rec.get("container_id")
                                                             or rec.get("submitted_at") or rec.get("remote")
                                                             or rec.get("file_fixed")):
        # resuming: exactly the bytes TikTok / Instagram already got; 1.2.47 file_fixed: the project
        # was deleted with "keep the posts", this is the video kept for this post
        return Path(rec["file"])
    A = _app()
    src = _source_info(project, cid)
    while src["kind"] == "rendering":
        A.jobs.hurry_clip(project.id, cid)  # 1.2.108: before any analysis
        if job is not None:
            A.jobs.update(job, stage="waiting_render", progress=None)
        _wait(job, 3.0)
        src = _source_info(project, cid)
    if state.bleep_hold(project, cid):
        raise ClipShiftError("A swear in this clip is still heard.",
                               "Listen to the clip (Bleep report), then press \"I checked it\".")
    if src["kind"] == "clip":
        return Path(src["file"])
    from .. import export
    from ..clips import ClipOptions, Facecam
    from .platforms_api import _render_options

    review = state.load_review(project)
    c = state.effective_cand(A._cand(project, cid), review)
    opts, hook = _render_options(project, c)
    req = export.ExportRequest.from_dict({"format": "mp4_h264", "preset": PF.PRESET[platform]})
    if job is not None:
        A.jobs.update(job, stage="exporting", progress=0.0)

    def make() -> Path:
        gpugate.room()
        try:
            entry = export.run_export(project, c, ClipOptions.from_dict({**opts, "hook_text": hook}),
                                      Facecam.from_dict(review.get("facecam")), req,
                                      lambda _s, f: job is not None and A.jobs.update(job, stage="exporting", progress=f))
        finally:
            if job is not None:  # the rest of this post (upload, the browser) needs no GPU: the analysis goes on
                memory.release_current()
                gpugate.done(job)
        return export.exports_root(project) / next(f["name"] for f in entry["files"] if f.get("role") == "media")

    from ..edit import bleepcheck

    what = json.dumps([opts, hook, review.get("facecam"), c, bleepcheck.clip_fingerprint(project, c)], sort_keys=True, default=str)
    return _one_export((project.id, cid, PF.PRESET[platform]), what, job, make)


def _fit(project: Project, cid: str, platform: str, file: Path) -> Path:
    """1.2.68: 9:16, length, H.264 + AAC, size - fixed before it goes out."""
    from .. import shortsfmt, slideshow

    if slideshow.is_wide(project, cid):  # a wide video from photos goes out as it is, 1.2.118
        return file
    return shortsfmt.ensure(file, platform, project.cache_dir / "shortsfix")[0]


def run_post(project_id: str, cid: str, platform: str, job: Job | None = None) -> dict:
    A = _app()
    project = A.get_project(project_id)
    rec = _rec(project, cid, platform)
    if rec.get("status") == "published":
        return {"status": "published", "url": rec.get("url")}
    if platform == "reels" and rec.get("mode") not in OWN_WAY and not PF.meta_on():
        return pause_meta(project, cid, rec)  # 1.2.50: an automatic Instagram post never goes out
    try:
        if rec.get("mode") == "browser" and (rec.get("remote") or rec.get("submitted_at")):
            return _browser_verify(project, cid, rec)  # sent before: look it up, never post twice
        from . import servicepost

        if rec.get("mode") == "service" and servicepost.in_flight(rec):  # 1.2.119: it may be out: only asked about, whatever the clip is doing
            return servicepost.run(project, cid, platform, lambda: _fit(project, cid, platform, _file_for(project, cid, platform, rec, job)), rec, job)
        file = _file_for(project, cid, platform, rec, job)
        if not (rec.get("publish_id") or rec.get("container_id") or rec.get("submitted_at") or rec.get("video_id")):
            file = _fit(project, cid, platform, file)
        if rec.get("mode") == "semi":
            return _run_semi(project, cid, platform, file, rec)
        if rec.get("mode") == "assist":  # 1.2.70: the by-hand file first (instant fallback), then the browser
            from . import assist_api

            if job is not None:
                A.jobs.update(job, stage="assist", progress=None)
            dest, folder = _hand_file(project, cid, platform, file, rec)
            rec = PF.record(project, cid, platform, file=str(dest), folder=str(folder), error=None)
            return assist_api.run(project, cid, platform, dest, folder, rec, job)
        if rec.get("mode") == "browser":
            return _run_browser(project, cid, file, rec, job)
        if rec.get("mode") == "service":  # 1.2.119
            return servicepost.run(project, cid, platform, file, rec, job)
        rec = PF.record(project, cid, platform, status="uploading", file=str(file), error=None)
        if job is not None:
            A.jobs.update(job, stage="uploading", progress=0.0)
        try:
            return {"tiktok": _run_tiktok, "reels": _run_reels, "facebook": _run_facebook}[platform](project, cid, file, rec, job)
        except PF.PlatformError as exc:
            if not _service_instead(project, cid, platform, exc):
                raise
            return servicepost.run(project, cid, platform, file, PF.record(project, cid, platform, mode="service"), job)
    except JobCancelled:
        if servicepost.in_flight(now := _rec(project, cid, platform)) and now.get("mode") == "service":
            servicepost._check_first(project, cid, platform)  # 1.2.119: too late to stop it: never called "cancelled"
        else:
            PF.record(project, cid, platform, status="cancelled", error=None)
        raise
    except ClipShiftError as exc:
        _failed(project, cid, platform, exc)
        raise
    except Exception as exc:  # noqa: BLE001 - network trouble: a transient failure, tried again
        import requests

        if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
            e = PF.PlatformError("The connection dropped.", "ClipShift tries again by itself.", platform,
                                 "network", "transient", 60.0)
            _failed(project, cid, platform, e)
            raise e from exc
        if rec.get("mode") in HAND_MODES:  # by hand: say so on the clip (Retry), never stuck "preparing"
            _failed(project, cid, platform, ClipShiftError(f"{type(exc).__name__}: {exc}", None))
        raise


def _service_instead(project: Project, cid: str, platform: str, exc: PF.PlatformError) -> bool:
    """1.2.119: the platform's own connection said no (signed out, today's limit) before anything was sent, and the
    user's own key works: the post goes that way. Never after a platform stopped the account or when something is out."""
    from .. import services

    r = _rec(project, cid, platform)
    return exc.kind in ("auth", "quota") and services.ready(platform) and \
        not (r.get("publish_id") or r.get("publish_sent") or r.get("media_id") or r.get("video_id")) and \
        (platform != "tiktok" or (bool(r.get("consent_at")) and
                                  # the key's TikTok connections post for everyone only: never a private post
                                  (r.get("settings") or {}).get("privacy") == "PUBLIC_TO_EVERYONE"))


def _run_semi(project: Project, cid: str, platform: str, file: Path, rec: dict) -> dict:
    """By hand: the file goes to Downloads/ClipShift/<stream> with the caption next to it
    (.txt); the UI copies the caption, opens the upload page and shows the file."""
    dest, folder = _hand_file(project, cid, platform, file, rec)
    PF.record(project, cid, platform, status="ready", file=str(dest), folder=str(folder), error=None,
              ready_at=time.time())
    return {"status": "ready", "file": str(dest), "folder": str(folder), "mode": "semi"}


def _hand_file(project: Project, cid: str, platform: str, file: Path, rec: dict) -> tuple[Path, Path]:
    """The by-hand copy: Downloads/ClipShift/<stream>/<rank> <title> - <Platform>.mp4 + its .txt."""
    import shutil

    A = _app()
    c = A._cand(project, cid)
    folder = E.downloads_root() / E.safe_name(project.load_meta().get("title") or project.id, 80)
    folder.mkdir(parents=True, exist_ok=True)
    title = (clip_store(project, cid)["drafts"].get("youtube") or {}).get("title") or \
        ((c.get("publish") or {}).get("titles") or [None])[0] or (c.get("text") or "")[:60] or cid
    rank = f"{int(c.get('rank') or 0):02d}"
    dest = folder / f"{rank} {E.safe_name(title, 60)} - {NAMES[platform]}.mp4"
    for n in (40, 20):  # Windows paths stop at 260 characters (the .txt next to it is as long)
        if len(str(dest)) <= 240:
            break
        dest = folder / f"{rank} {E.safe_name(title, n)} - {NAMES[platform]}.mp4"
    if len(str(dest)) > 240:
        folder = E.downloads_root()
        folder.mkdir(parents=True, exist_ok=True)
        import hashlib

        tag = hashlib.sha1(project.id.encode()).hexdigest()[:6]  # short, still one per stream
        dest = folder / f"{rank} {NAMES[platform]} {tag}.mp4"
    try:
        shutil.copyfile(file, dest)
    except OSError as exc:
        raise ClipShiftError(f"Couldn't save the {NAMES[platform]} file in {folder}.",
                               "Check that the Downloads folder exists and there's free space, then press Retry.") from exc
    caption = rec.get("caption") or ""
    (folder / f"{dest.stem}.txt").write_text(caption + "\n", encoding="utf-8")
    return dest, folder


def shared(project: Project, cid: str, platform: str, url: str | None = None) -> dict:
    """By hand: "I shared it" (the post is out; ClipShift didn't post it, so no link unless given)."""
    if platform not in SOCIAL:
        raise ClipShiftError("Unknown platform.")
    rec = _rec(project, cid, platform)
    if rec.get("mode") not in HAND_MODES or rec.get("status") not in ("ready", "published"):
        raise ClipShiftError("This post isn't waiting for you.", "Press Publish first.")
    u = (url or "").strip()
    PF.record(project, cid, platform, status="published", manual=True, posted_at=_iso(_now()),
              shared_at=time.time(), url=u if u.startswith("https://") else rec.get("url"))
    return clip_states(project, cid)


def bleep_changed(project: Project, cid: str) -> list[str]:
    """1.2.122: the clip's "Bleep swears" choice changed. A file made for posting by hand / with the Helper under the
    old choice is never offered again: a post not yet made goes back to "not started" (the next Share makes a new
    file) and its open Helper task is cancelled. Posts already made stay as they are."""
    reset = []
    for p in SOCIAL:
        rec = _rec(project, cid, p)
        if rec.get("status") in ("ready", "exported") and (rec.get("mode") in HAND_MODES or rec.get("file")):
            PF.record(project, cid, p, status="idle", file=None, folder=None)
            reset.append(p)
    try:
        from . import assist_api as AA

        with AA._lock:
            AA._load()
            hit = False
            for t in AA.TASKS.values():
                if t["project_id"] == project.id and t["clip_id"] == cid and t["state"] in AA.ACTIVE:
                    t["state"], hit = "cancelled", True
            if hit:
                AA._persist()
    except Exception:  # noqa: BLE001 - no Helper tasks at all
        pass
    return reset


def handoff(project: Project, cid: str, platforms: list[str] | None = None) -> dict:
    """What the "post it yourself" steps need: per platform its state, the file, the caption to
    copy (the newest edit) and the upload page."""
    A = _app()
    cand = state.effective_cand(A._cand(project, cid), state.load_review(project))
    d = drafts(project, cand)
    ai = ai_voice(project, cid)
    out = {}
    for p in [x for x in (platforms or list(SOCIAL)) if x in SOCIAL]:
        rec = _rec(project, cid, p)
        caption = rec.get("caption") if rec.get("mode") == "semi" and rec.get("caption") else d[p]["caption"]
        out[p] = {**_social_state(project, cid, p),
                  "file": rec.get("file") if rec.get("status") in ("ready", "published") else None,
                  "folder": rec.get("folder") if rec.get("status") in ("ready", "published") else None,
                  "caption": caption, "upload_page": PF.UPLOAD_PAGE[p],
                  "ai_label": bool(ai["dub"]) and bool(ai["label"])}
        if p == "reels":  # 1.2.50 Manual mode: title, description and hashtags to copy one by one
            out[p]["parts"] = caption_parts(caption)
            out[p]["manual_mode"] = False  # 1.2.116: the same helped steps as every other platform
    return {"project_id": project.id, "clip_id": cid, "platforms": out}


def _failed(project: Project, cid: str, platform: str, exc: ClipShiftError) -> None:
    rec = _rec(project, cid, platform)
    kind = getattr(exc, "kind", "fatal")
    tries = int(rec.get("attempts") or 0) + 1
    retry = getattr(exc, "retry_after", None)
    nxt = None
    if kind in ("transient", "rate_limit", "quota") and tries < MAX_TRIES and retry:
        nxt = time.time() + float(retry) * (1 if kind == "quota" else min(8, 2 ** (tries - 1)))
    if kind == "account":  # 1.2.62: restricted / suspended / no permission: say so, never retry by itself
        msg, hint = igpace.ACCOUNT_MESSAGE.get(platform, (exc.message, exc.hint))
        PF.note_problem(platform, "attention", msg, conn=rec.get("connection") or None)
        PF.record(project, cid, platform, status="failed", attempts=tries, next_try_at=None,
                  error={"message": msg, "hint": hint, "detail": exc.message, "code": getattr(exc, "code", None),
                         "kind": kind})
        if platform == "reels":
            igpace.pause_after_block(_app())
        return
    if kind == "auth":  # Meta's 190: the token was revoked (or the password changed): connect again
        revoked = platform in PF.META and str(getattr(exc, "code", "")).split(":")[0] == "190"
        PF.note_problem(platform, "signed_out" if revoked else "attention", exc.message)
    PF.record(project, cid, platform, status="failed", attempts=tries, next_try_at=nxt,
              error={"message": exc.message, "hint": exc.hint, "code": getattr(exc, "code", None), "kind": kind})


def _progress(job: Job | None, lo: float, hi: float):
    A = _app()
    return lambda f: job is not None and A.jobs.update(job, stage="uploading", progress=lo + (hi - lo) * f)


def _run_tiktok(project: Project, cid: str, file: Path, rec: dict, job: Job | None) -> dict:
    A = _app()
    conn = rec.get("connection") or None  # 1.2.112: the account this post was planned for
    pid = rec.get("publish_id")
    if pid:  # resuming: where does this post stand?
        st = PF.tiktok_status(pid, conn=conn)
        if st["status"] in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
            return _tiktok_done(project, cid, rec, st)
        if st["status"] == "FAILED":  # that attempt is dead on TikTok's side: a new one is safe
            rec = PF.record(project, cid, "tiktok", publish_id=None, upload=None, upload_done=False,
                            last_fail=st.get("fail_reason"))
            pid = None
        elif not rec.get("upload_done") and rec.get("upload") and time.time() - float(rec.get("init_at") or 0) < 3000:
            PF.tiktok_send(file, rec["upload"], _progress(job, 0.05, 0.9))
            rec = PF.record(project, cid, "tiktok", upload_done=True)
    if not pid:
        info = PF.tiktok_creator_info(fresh=True, conn=conn)
        dur = float(state.effective_cand(A._cand(project, cid), state.load_review(project))["duration"])
        if dur > info["max_seconds"]:
            raise PF.PlatformError(f"TikTok takes videos up to {info['max_seconds']} s on this account.", None,
                                   "tiktok", "too_long", "fatal")
        audited = bool((PF.load_app("tiktok") or {}).get("audited"))
        post_info = PF.tiktok_post_info(rec.get("caption") or "", rec.get("settings") or {}, audited, info,
                                        bool(rec.get("ai_label")), rec.get("cover_ms"))
        _check_cancel(job)
        up = PF.tiktok_init(file, post_info, conn=conn)
        _check_cancel(job)  # (the init is written down before anything else can stop us)
        rec = PF.record(project, cid, "tiktok", publish_id=up["publish_id"], upload=up, init_at=time.time(),
                        upload_done=False, privacy=post_info["privacy_level"].lower(),
                        handle=info.get("username"))
        PF.tiktok_send(file, up, _progress(job, 0.05, 0.9))
        rec = PF.record(project, cid, "tiktok", upload_done=True)
    return _tiktok_poll(project, cid, rec, job)


def _tiktok_poll(project: Project, cid: str, rec: dict, job: Job | None) -> dict:
    A = _app()
    if job is not None:
        A.jobs.update(job, stage="processing", progress=0.95)
    end = time.time() + PROCESS_WAIT_S
    conn = rec.get("connection") or None
    while True:
        st = PF.tiktok_status(rec["publish_id"], conn=conn)
        if st["status"] in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
            return _tiktok_done(project, cid, rec, st)
        if st["status"] == "FAILED":
            reason = st.get("fail_reason") or "unknown"
            PF.record(project, cid, "tiktok", publish_id=None, upload=None, upload_done=False, last_fail=reason)
            raise PF.PlatformError(f"TikTok couldn't publish the video ({reason}).", PF._tiktok_hint(reason),
                                   "tiktok", reason, "transient" if reason in ("internal_error", "file_format_check_failed") else "fatal", 60.0)
        if time.time() > end:
            PF.record(project, cid, "tiktok", status="processing", checked_at=time.time())
            return {"status": "processing"}
        _wait(job, POLL_S)


def _tiktok_done(project: Project, cid: str, rec: dict, st: dict) -> dict:
    handle = rec.get("handle") or (PF.load_token("tiktok", rec.get("connection") or None) or {}).get("handle")
    ids = st.get("post_ids") or []
    url = f"https://www.tiktok.com/@{handle}/video/{ids[0]}" if ids and handle else (
        f"https://www.tiktok.com/@{handle}" if handle else "https://www.tiktok.com/")
    out = PF.record(project, cid, "tiktok", status="published", url=url, post_id=ids[0] if ids else None,
                    posted_at=rec.get("posted_at") or _iso(_now()), error=None, next_try_at=None)
    return {"status": "published", "url": out.get("url"), "privacy": out.get("privacy")}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().casefold()[:80]


def _find_published(rec: dict) -> dict | None:
    """An Instagram post of this caption made after the container (a lost publish answer)."""
    since = float(rec.get("container_at") or 0) - 120
    want = _norm(rec.get("caption") or "")
    for m in PF.ig_recent(conn=rec.get("connection") or None):
        try:
            ts = datetime.fromisoformat(str(m.get("timestamp")).replace("+0000", "+00:00").replace("Z", "+00:00")).timestamp()
        except ValueError:
            ts = 0
        if ts >= since and _norm(m.get("caption") or "") == want:
            return m
    return None


def _run_reels(project: Project, cid: str, file: Path, rec: dict, job: Job | None) -> dict:
    A = _app()
    conn = rec.get("connection") or None  # 1.2.112: the account this post was planned for
    if rec.get("media_id"):
        return _reels_done(project, cid, rec, rec["media_id"], rec.get("url"))
    container = rec.get("container_id")
    st = None
    if container:
        st = PF.ig_container_status(container, conn=conn)
        if st in ("ERROR", "EXPIRED"):
            rec = PF.record(project, cid, "reels", container_id=None, bytes_sent=False, publish_sent=False)
            container, st = None, None
        elif st == "PUBLISHED" or (rec.get("publish_sent") and st == "FINISHED"):
            m = _find_published(rec)
            if m:
                return _reels_done(project, cid, rec, str(m["id"]), m.get("permalink"))
    if not container:
        _check_cancel(job)
        container = PF.ig_container(rec.get("caption") or "", bool(rec.get("ai_label")), rec.get("cover_ms"), conn=conn)
        rec = PF.record(project, cid, "reels", container_id=container, container_at=time.time(), init_at=time.time(),
                        bytes_sent=False, publish_sent=False)
    if not rec.get("bytes_sent") and st != "FINISHED":
        _progress(job, 0, 1)(0.05)
        for attempt in (1, 2):
            try:
                PF.ig_send(file, container, conn=conn)
                break
            except PF.PlatformError as exc:
                if exc.code != PF.IG_PROCESSING_FAILED:
                    raise
                # 1.2.45: that container is spoilt; the retry (now, then the engine's later ones) starts fresh
                rec = PF.record(project, cid, "reels", container_id=None, bytes_sent=False, publish_sent=False)
                if attempt == 2:
                    raise
                _check_cancel(job)
                container = PF.ig_container(rec.get("caption") or "", bool(rec.get("ai_label")), rec.get("cover_ms"),
                                            conn=conn)
                rec = PF.record(project, cid, "reels", container_id=container, container_at=time.time(),
                                init_at=time.time(), bytes_sent=False, publish_sent=False)
        rec = PF.record(project, cid, "reels", bytes_sent=True)
    if job is not None:
        A.jobs.update(job, stage="processing", progress=0.85)
    end = time.time() + PROCESS_WAIT_S
    while True:
        st = PF.ig_container_status(container, conn=conn)
        if st == "FINISHED":
            break
        if st == "PUBLISHED":
            m = _find_published(rec)
            if m:
                return _reels_done(project, cid, rec, str(m["id"]), m.get("permalink"))
            break
        if st in ("ERROR", "EXPIRED"):
            PF.record(project, cid, "reels", container_id=None, bytes_sent=False, publish_sent=False)
            raise PF.PlatformError("Instagram couldn't process the video.",
                                   "Reels need MP4 H.264, 3 s to 15 min. ClipShift tries again with a fresh upload.",
                                   "reels", st, "transient", 60.0)
        if time.time() > end:
            PF.record(project, cid, "reels", status="processing", checked_at=time.time())
            return {"status": "processing"}
        _wait(job, POLL_S)
    if rec.get("publish_sent"):
        m = _find_published(rec)
        if m:
            return _reels_done(project, cid, rec, str(m["id"]), m.get("permalink"))
    rec = PF.record(project, cid, "reels", publish_sent=True)
    media = PF.ig_publish(container, conn=conn)
    return _reels_done(project, cid, rec, media, None)


def _run_facebook(project: Project, cid: str, file: Path, rec: dict, job: Job | None) -> dict:
    """1.2.116: a Reel on the connected Facebook Page (over 90 s: a video), each step written down first."""
    from .. import fbpage

    A = _app()
    vid = rec.get("video_id")
    if rec.get("publish_sent") and not vid:  # a long one whose answer got lost: is it on the Page?
        since = float(rec.get("init_at") or 0) - 120
        for v in fbpage.recent():
            at = P.parse(str(v.get("created_time") or "").replace("+0000", "+00:00"))
            if at is not None and at.timestamp() >= since and _norm(v.get("description") or "") == _norm(rec.get("caption") or ""):
                vid = str(v["id"])
                rec = PF.record(project, cid, "facebook", video_id=vid)
                break
        else:
            PF.record(project, cid, "facebook", publish_sent=False)
            raise ClipShiftError("Facebook didn't answer, and the clip isn't on your Page.", "Press Retry to share it again.")
    if vid and not rec.get("publish_sent") and fbpage.state(vid)["failed"]:
        vid, rec = None, PF.record(project, cid, "facebook", video_id=None, bytes_sent=False)
    if not vid:
        _check_cancel(job)
        from .. import shortsfmt, slideshow

        if slideshow.is_wide(project, cid) or float(shortsfmt.probe(file).get("duration") or 0) > fbpage.REEL_MAX_S:
            rec = PF.record(project, cid, "facebook", publish_sent=True, init_at=time.time())
            try:
                vid = fbpage.post_video(file, rec.get("caption") or "")
            except PF.PlatformError:  # Facebook said no: nothing is out
                PF.record(project, cid, "facebook", publish_sent=False)
                raise
            rec = PF.record(project, cid, "facebook", video_id=vid)
        else:
            vid = fbpage.start_reel()
            rec = PF.record(project, cid, "facebook", video_id=vid, init_at=time.time(), bytes_sent=False, publish_sent=False)
    if not rec.get("publish_sent"):
        _progress(job, 0, 1)(0.1)
        if not rec.get("bytes_sent"):
            fbpage.send_reel(file, vid)
            rec = PF.record(project, cid, "facebook", bytes_sent=True)
        _check_cancel(job)
        fbpage.finish_reel(vid, rec.get("caption") or "", bool(rec.get("ai_label")))  # the same id again is no second post
        rec = PF.record(project, cid, "facebook", publish_sent=True)
    if job is not None:
        A.jobs.update(job, stage="processing", progress=0.9)
    end = time.time() + PROCESS_WAIT_S
    while True:
        st = fbpage.state(vid)
        if st["out"]:
            PF.record(project, cid, "facebook", status="published", post_id=vid, url=st["url"], privacy="public",
                      posted_at=rec.get("posted_at") or _iso(_now()), error=None, next_try_at=None)
            return {"status": "published", "url": st["url"]}
        if st["failed"]:
            PF.record(project, cid, "facebook", video_id=None, bytes_sent=False, publish_sent=False)
            raise PF.PlatformError(f"Facebook couldn't process the video: {st['failed']}.", "Press Retry to send it again.",
                                   "facebook", "processing", "fatal")
        if time.time() > end:
            PF.record(project, cid, "facebook", status="processing", checked_at=time.time())
            return {"status": "processing"}
        _wait(job, POLL_S)


def _reels_done(project: Project, cid: str, rec: dict, media: str, url: str | None) -> dict:
    url = url or PF.ig_permalink(media, conn=rec.get("connection") or None)
    PF.record(project, cid, "reels", status="published", media_id=media, url=url, privacy="public",
              posted_at=rec.get("posted_at") or _iso(_now()), error=None, next_try_at=None)
    return {"status": "published", "url": url, "media_id": media}



# ===================================================================== 1.2.42: browser lane (TikTok Studio; 1.2.117 Instagram)


def _browser_mod(platform: str):
    """The browser module of a platform: TikTok Studio (1.2.42) or instagram.com (1.2.117)."""
    if platform == "reels":
        from .. import instagram_browser

        return instagram_browser
    from .. import tiktok_browser

    return tiktok_browser


def _post_url(platform: str, handle: str | None) -> str | None:
    if not handle:
        return None
    return f"https://www.tiktok.com/@{handle}" if platform == "tiktok" else f"https://www.instagram.com/{handle}"


def _clip_title(project: Project, cid: str, rec: dict | None = None, platform: str = "tiktok") -> str:
    """The first caption line (what the platform's content list shows)."""
    B = _browser_mod(platform)

    body, _ = B.split_caption((rec or _rec(project, cid, platform)).get("caption") or "")
    return (body.split("\n")[0] if body else "").strip() or cid


def _log(project: Project, cid: str, platform: str, step: str, message: str, shot: str | None = None) -> None:
    rec = _rec(project, cid, platform)
    log = list(rec.get("auto_log") or [])[-19:]
    log.append({"at": _iso(_now()), "step": step, "message": message[:300], "shot": shot})
    PF.record(project, cid, platform, auto_log=log)


def _browser_start(project: Project, cand: dict, when: datetime | None, v: dict, caption: str,
                   platform: str = "tiktok") -> dict:
    cid = cand["id"]
    ai = v["ai_voice"]
    at = when  # polish-1: no own daily cap, never moved to another day
    PF.record(project, cid, platform, mode="browser", caption=caption,
              ai_label=bool(ai["dub"]) and bool(ai["label"]),
              error=None, attempts=0, next_try_at=None, late=False, status="scheduled" if at else "preparing",
              publish_at=_iso(at) if at else None, remote=False, native=None, submitted_at=None, cleared=None,
              verify_tries=0, fallback=None, auto_error=None, url=None, remind_at=None, manual=None, via=None,
              file=None, scheduled_text=None)
    B = _browser_mod(platform)

    if at is None or B.in_window(at) or at <= _now():
        submit(project.id, cid, platform)
    out = {"status": "scheduled" if at else "uploading", "mode": "browser"}
    if at:
        out.update(publish_at=_iso(at), moved=bool(when is None or at != when))
    return out


def _run_browser(project: Project, cid: str, file: Path, rec: dict, job: Job | None,
                 platform: str = "tiktok") -> dict:
    B = _browser_mod(platform)

    A = _app()
    now = _now()
    at = P.parse(rec.get("publish_at"))
    native = at is not None and rec.get("native") is not False and B.in_window(at, now)
    if at is not None and not native and at > now + timedelta(seconds=30):
        PF.record(project, cid, platform, status="scheduled")  # the publish loop posts it at that time
        return {"status": "scheduled", "publish_at": rec.get("publish_at")}
    title = _clip_title(project, cid, rec, platform)

    def step(name: str, frac: float) -> None:
        if job is not None:
            A.jobs.update(job, stage=name if name in ("uploading", "processing") else "uploading", progress=frac)
        _check_cancel(job)

    PF.record(project, cid, platform, status="uploading", file=str(file), auto_started_at=time.time(), error=None)
    try:
        res = B.post(file, rec.get("caption") or "", when=at if native else None, ai_label=bool(rec.get("ai_label")),
                     title=title, shots_dir=project.dir / "logs" / platform, tag=cid, on_step=step,
                     on_submit=lambda: PF.record(project, cid, platform, submitted_at=time.time()))
    except B.ScheduleUnavailable as exc:
        _log(project, cid, platform, "schedule", exc.message)
        PF.record(project, cid, platform, status="scheduled", native=False)
        if at is not None and at <= _now() + timedelta(minutes=1):
            return _run_browser(project, cid, file, _rec(project, cid, platform), job, platform)
        return {"status": "scheduled", "publish_at": rec.get("publish_at")}
    except B.Blocked as exc:
        return _browser_blocked(project, cid, file, exc, title, platform)
    except JobCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - browser trouble (closed, timed out): stop, never loop
        sent = bool(_rec(project, cid, platform).get("submitted_at"))
        return _browser_blocked(project, cid, file, B.Blocked(
            "error", f"{NAMES[platform]}: {type(exc).__name__}: {str(exc).splitlines()[0][:160] if str(exc) else ''}",
            "The clip is ready for you to post by hand.", None, sent, "browser"), title, platform)
    handle = res.get("username") or (B.status().get("username"))
    if res["status"] == "scheduled":
        PF.record(project, cid, platform, status="scheduled", remote=True, scheduled_text=res.get("row"),
                  confirmed=res.get("confirmed"), handle=handle, privacy="public", error=None, checked_at=time.time(),
                  init_at=time.time())
        _log(project, cid, platform, "scheduled",
             res.get("row") or ("planned in TikTok Studio" if platform == "tiktok" else "planned"))
        return {"status": "scheduled", "publish_at": rec.get("publish_at"), "row": res.get("row")}
    url = res.get("url") or _post_url(platform, handle)
    PF.record(project, cid, platform, status="published", url=url, posted_at=_iso(_now()), handle=handle,
              privacy="public", error=None, next_try_at=None, init_at=time.time(),
              verify_tries=0 if res.get("url") else 1)
    _log(project, cid, platform, "published", res.get("row") or "posted")
    return {"status": "published", "url": url}


def _browser_blocked(project: Project, cid: str, file: Path, exc, title: str, platform: str = "tiktok") -> dict:
    B = _browser_mod(platform)

    B.note_block(exc.reason, exc.message, exc.shot)
    _log(project, cid, platform, exc.step or exc.reason, exc.message, exc.shot)
    err = {"reason": exc.reason, "message": exc.message, "hint": exc.hint, "shot": exc.shot, "at": time.time()}
    B.notify(exc.reason, title)
    if exc.submitted:  # "Post" was pressed: never again by itself; the publish loop looks it up
        PF.record(project, cid, platform, status="processing", checked_at=time.time(), auto_error=err)
        return {"status": "processing"}
    rec = PF.record(project, cid, platform, mode="semi", fallback=err, status="preparing", error=None,
                    remind_at=_rec(project, cid, platform).get("publish_at"), publish_at=None, remote=False)
    return _run_semi(project, cid, platform, file, rec)


def _browser_verify(project: Project, cid: str, rec: dict, platform: str = "tiktok") -> dict:
    """A post sent through the browser before: is it planned / live? (never posts again)"""
    B = _browser_mod(platform)
    place = "TikTok Studio" if platform == "tiktok" else "Instagram"

    at = P.parse(rec.get("publish_at"))
    if rec.get("remote") and at is not None and at > _now():
        PF.record(project, cid, platform, status="scheduled")
        return {"status": "scheduled"}
    title = _clip_title(project, cid, rec, platform)
    try:
        row = B.find_posts([title])[0]
    except B.Blocked as exc:
        _log(project, cid, platform, "check", exc.message)
        PF.record(project, cid, platform, checked_at=time.time())
        return {"status": rec.get("status")}
    tries = int(rec.get("verify_tries") or 0) + 1
    handle = rec.get("handle") or B.status().get("username")
    if row.get("found") and row.get("scheduled") and (at is None or at > _now() - timedelta(hours=1)):
        PF.record(project, cid, platform, status="scheduled", remote=True, checked_at=time.time(), verify_tries=tries,
                  scheduled_text=row.get("text", "")[:300])
        return {"status": "scheduled"}
    if row.get("found"):
        url = row.get("href") or rec.get("url") or _post_url(platform, handle)
        PF.record(project, cid, platform, status="published", url=url, verify_tries=tries, checked_at=time.time(),
                  posted_at=rec.get("posted_at") or _iso(at or _now()), remote=False, error=None)
        return {"status": "published", "url": url}
    if tries < 3:
        PF.record(project, cid, platform, verify_tries=tries, checked_at=time.time(),
                  status="scheduled" if rec.get("remote") else "processing")
        return {"status": "processing"}
    if rec.get("remote"):  # the platform showed it as planned: it went out (the list didn't show it yet)
        url = rec.get("url") or _post_url(platform, handle)
        PF.record(project, cid, platform, status="published", url=url, unverified=True, verify_tries=tries,
                  posted_at=rec.get("posted_at") or _iso(at or _now()), remote=False)
        return {"status": "published", "url": url}
    PF.record(project, cid, platform, status="failed", verify_tries=tries, error={
        "message": f"{place} didn't show this post after \"Post\" was pressed.",
        "hint": f"Look in {place}. If it isn't there, press Retry to post it again.", "kind": "fatal",
        "code": "not_found"})
    return {"status": "failed"}


def _browser_tick(project: Project, cid: str, platform: str, r: dict, now: datetime) -> str | None:
    """What the publish loop does for a browser post (None: nothing now)."""
    B = _browser_mod(platform)

    st = r.get("status")
    t = now.timestamp()
    at = P.parse(r.get("publish_at"))
    if st == "scheduled" and r.get("remote"):
        if at is not None and at <= now - timedelta(minutes=5) and t - float(r.get("checked_at") or 0) > 600:
            return "check"
        return None
    if st == "scheduled":
        if at is None or at <= now:
            if at is not None and (now - at).total_seconds() > 600:
                PF.record(project, cid, platform, late=True)
            return "due" if B.ready() else None
        if r.get("native") is not False and B.in_window(at, now) and B.ready():
            return "plan"
        return None
    if st == "processing" and t - float(r.get("checked_at") or 0) > 600:
        return "check"
    if st in ("uploading", "preparing"):
        return "resume"
    if st == "failed" and r.get("next_try_at") and float(r["next_try_at"]) <= t             and int(r.get("attempts") or 0) < MAX_TRIES:
        return "retry"
    return None

# ===================================================================== retry / cancel


def retry(project: Project, cid: str, platform: str) -> dict:
    if platform == "youtube":
        from . import publishing as pub

        return pub.api_retry(project.id, cid)
    rec = _rec(project, cid, platform)
    if rec.get("status") == "published":
        raise ClipShiftError("This clip is already out there.")
    if active_job(project.id, cid, platform) is not None:
        return {"status": "uploading"}
    if not rec:
        raise ClipShiftError("Nothing to try again here.", "Press Publish.")
    if platform == "reels" and rec.get("mode") not in OWN_WAY and not PF.meta_on():
        return prepare_manual(project, cid)  # 1.2.50: by hand from the Instagram app
    if rec.get("mode") == "browser":  # your Retry: post again (also after "not found")
        PF.record(project, cid, platform, submitted_at=None, remote=False, verify_tries=0, cleared=True)
    if rec.get("mode") == "service" and (rec.get("error") or {}).get("code") == "check_first":
        from . import servicepost  # 1.2.119: you looked, it isn't there: a new post

        PF.record(project, cid, platform, service=servicepost._clean(rec.get("service") or {}))
    if rec.get("assist_fallback") and PF.mode(platform) == "assist":  # 1.2.70: fell back once: assisted again
        rec = PF.record(project, cid, platform, mode="assist", assist_fallback=None, fallback=None)
    if rec.get("mode") == "assist":  # 1.2.70: a fresh assisted upload (the old tab / answer is done)
        PF.record(project, cid, platform, assist=None)
    PF.record(project, cid, platform, status="preparing", error=None, next_try_at=None, fallback=None)
    # 1.2.70: your Retry overrides an earlier Cancel of this post (a cancelled job never comes back
    # by itself), and it always answers with a real job or a clear error
    _app().jobs.clear_tombstones(project.id, ("post",), clip_id=cid)
    job = submit(project.id, cid, platform)
    if job.status == "cancelled" or getattr(job, "blocked", False):
        PF.record(project, cid, platform, status="failed",
                  error={"message": "This post couldn't be started again.", "hint": "Press Share once more.",
                         "kind": "fatal"})
        raise ClipShiftError("This post couldn't be started again.", "Press Share once more.")
    return {"status": "uploading", "job": job.id}


def unplan(project: Project, cid: str, platform: str) -> dict:
    """Take a planned TikTok / Instagram post off the plan (YouTube: the Library's Cancel)."""
    rec = _rec(project, cid, platform)
    if rec.get("status") != "scheduled":
        raise ClipShiftError("This post isn't planned.")
    if rec.get("remote"):
        place = "TikTok Studio" if platform == "tiktok" else "Instagram"
        hint = (f"Delete it there ({place} > Posts > Scheduled); ClipShift sees it at the next check."
                if platform == "tiktok" else "Delete it there; ClipShift sees it at the next check.")
        raise ClipShiftError(f"This post is planned in {place}.", hint)
    PF.record(project, cid, platform, status="idle", publish_at=None)
    return clip_states(project, cid)


# ===================================================================== 1.2.50: Instagram Manual mode

PAUSABLE = ("scheduled", "preparing", "uploading", "processing")
MANUAL_NOTE = {
    "en": ("Time to post on Instagram", "\"{title}\" is ready: copy the caption and post it from the Instagram app."),
    "tr": ("Instagram'da paylaşma zamanı", "\"{title}\" hazır: açıklamayı kopyala ve Instagram uygulamasından paylaş."),
    "de": ("Zeit für Instagram", "\"{title}\" ist bereit: Text kopieren und in der Instagram-App posten."),
    "hu": ("Ideje posztolni az Instagramra", "\"{title}\" kész: másold ki a szöveget, és posztold az Instagram appból."), "pl": ("Czas na post na Instagramie", "\"{title}\" jest gotowy: skopiuj tekst i opublikuj go w aplikacji Instagram."),
    "ru": ("Пора публиковать в Instagram", "«{title}» готов: скопируйте подпись и опубликуйте из приложения Instagram."),
    "ar": ("حان وقت النشر على Instagram", "\"{title}\" جاهز: انسخ الوصف وانشره من تطبيق Instagram."),
    "zh": ("该发 Instagram 了", "“{title}”已准备好：复制文案，在 Instagram 应用中发布。"),
}


def _pausable(r: dict) -> bool:
    st = r.get("status")
    if r.get("media_id"):
        return False
    return st in PAUSABLE or (st == "failed" and bool(r.get("next_try_at")))


def pause_meta(project: Project, cid: str, rec: dict | None = None) -> dict:
    """An automatic Instagram post that hasn't gone out: paused (kept, never sent by itself)."""
    rec = rec if rec is not None else _rec(project, cid, "reels")
    PF.record(project, cid, "reels", status="paused", paused_from=rec.get("status"), paused_mode=rec.get("mode"),
              paused_at=time.time(), next_try_at=None)
    return {"status": "paused", "publish_at": rec.get("publish_at")}


def caption_parts(caption: str) -> dict:
    """The caption cut into what Instagram's app asks for: the title line, the description and
    the hashtags (and the whole caption)."""
    blocks = [b.strip() for b in (caption or "").split("\n\n") if b.strip()]
    tags = [b for b in blocks if b.startswith("#")]
    body = [b for b in blocks if not b.startswith("#")]
    return {"title": body[0] if body else "", "description": "\n\n".join(body[1:]),
            "hashtags": " ".join(tags), "caption": caption or ""}


def _manual_title(project: Project, cid: str, rec: dict) -> str:
    return caption_parts(rec.get("caption") or "")["title"].split("\n")[0].strip() or cid


def manual_notify(project: Project, cid: str, rec: dict) -> None:
    lang = str(config.get("ui_language") or "en")
    head, body = MANUAL_NOTE.get(lang, MANUAL_NOTE["en"])
    try:
        E.push_notice("instagram_manual", head, body.format(title=_manual_title(project, cid, rec)[:70]), None)
    except Exception:  # noqa: BLE001 - a reminder never breaks the loop
        pass
    _manual_cache["at"] = 0.0


def manual_tick(project: Project, cid: str, r: dict, now: datetime) -> bool:
    """A Manual-mode Instagram post whose time has come: one reminder (True when sent)."""
    if r.get("status") != "ready" or r.get("notified_at") or r.get("shared_at"):
        return False
    at = P.parse(r.get("remind_at"))
    if at is not None and at > now:
        return False
    PF.record(project, cid, "reels", notified_at=time.time())
    manual_notify(project, cid, r)
    return True


def prepare_manual(project: Project, cid: str) -> dict:
    """A paused (or failed) automatic Instagram post -> Manual mode: the file goes to
    Downloads/ClipShift, and at its planned time (now, if that passed) ClipShift reminds you."""
    rec = _rec(project, cid, "reels")
    if not rec:
        raise ClipShiftError("Nothing planned for Instagram here.", "Press Publish.")
    if rec.get("status") == "published" or rec.get("media_id"):
        raise ClipShiftError("This clip is already on Instagram.")
    if rec.get("mode") == "semi" and rec.get("status") in ("preparing", "ready"):
        return clip_states(project, cid)
    if active_job(project.id, cid, "reels") is not None:
        return clip_states(project, cid)
    at = P.parse(rec.get("publish_at"))
    future = at is not None and at > _now()
    caption = rec.get("caption")
    if not caption:
        A = _app()
        caption = drafts(project, state.effective_cand(A._cand(project, cid), state.load_review(project)))["reels"]["caption"]
    PF.record(project, cid, "reels", mode="semi", caption=caption, status="preparing", error=None, attempts=0,
              next_try_at=None, late=False, remind_at=_iso(at) if future else None, folder=None, shared_at=None,
              manual=None, url=None, notified_at=None if future else time.time(), was_paused=rec.get("status") == "paused",
              container_id=None, bytes_sent=False, publish_sent=False)
    submit(project.id, cid, "reels")
    _manual_cache["at"] = 0.0
    return clip_states(project, cid)


def snooze_manual(project: Project, cid: str, minutes: int = 60) -> dict:
    rec = _rec(project, cid, "reels")
    if rec.get("mode") != "semi" or rec.get("status") != "ready":
        raise ClipShiftError("This post isn't waiting for you.")
    PF.record(project, cid, "reels", remind_at=_iso(_now() + timedelta(minutes=max(5, min(int(minutes), 24 * 60)))),
              notified_at=None)
    _manual_cache["at"] = 0.0
    return clip_states(project, cid)


_manual_cache: dict = {"at": 0.0, "data": None}


def manual_list() -> dict:
    """Every Instagram post that waits for you: due (its time came), upcoming (Manual mode,
    later), paused (automatic posts stopped in 1.2.50)."""
    A = _app()
    now = _now()
    out: dict = {"due": [], "upcoming": [], "paused": [], "preparing": []}
    for project in A.list_projects():
        try:
            recs = PF.records(project)
        except Exception:  # noqa: BLE001
            continue
        ptitle = None
        for cid, plats in recs.items():
            r = (plats or {}).get("reels") or {}
            st = r.get("status")
            if st not in ("paused", "ready", "preparing") or (st != "paused" and r.get("mode") != "semi"):
                continue
            if ptitle is None:
                ptitle = project.load_meta().get("title") or project.id
            when = r.get("publish_at") if st == "paused" else r.get("remind_at")
            row = {"project_id": project.id, "clip_id": cid, "project_title": ptitle,
                   "title": _manual_title(project, cid, r), "status": st, "when": when,
                   "file": r.get("file") if st == "ready" else None, "folder": r.get("folder") if st == "ready" else None}
            at = P.parse(when)
            if st == "paused":
                out["paused"].append(row)
            elif st == "preparing":
                out["preparing"].append(row)
            elif at is None or at <= now or r.get("notified_at"):  # its time came (or you were reminded)
                out["due"].append(row)
            else:
                out["upcoming"].append(row)
    for k in out:
        out[k].sort(key=lambda x: x.get("when") or "")
    return out


def manual_summary() -> dict:
    """For the app shell (polled): counts only, cached 20 s."""
    c = _manual_cache
    if c["data"] is None or time.time() - c["at"] > 20:
        d = manual_list()
        c["data"] = {"due": len(d["due"]), "paused": len(d["paused"]), "upcoming": len(d["upcoming"]),
                     "next": (d["upcoming"][0]["when"] if d["upcoming"] else None)}
        c["at"] = time.time()
    return c["data"]


# ===================================================================== the publish loop's part


_purged = {"at": 0.0}


def tick(now: datetime | None = None) -> list[str]:
    """Called every minute by the publish loop (inside jobs.automatic()): planned posts whose time
    has come (caught up if the PC was off), posts interrupted by a crash, posts still processing
    on the platform, failures that may be retried, token refresh, views / likes."""
    A = _app()
    now = now or _now()
    acts = PF.keep_fresh()
    from .. import services

    services.keep_fresh_soon()  # 1.2.119: your own keys: do they still work? In its own thread: a planned post never waits for it
    try:  # 1.2.103: the YouTube sign-in too (a sign-out is noticed before a share, not during it)
        from .. import ytaccounts, youtube

        for conn in (c["id"] for c in ytaccounts.list_connections() if c.get("connected")):
            yt = youtube.keep_fresh(conn=conn)  # 1.2.110: every connected channel, one by one
            if yt:
                acts.append(f"youtube:{yt}")
    except Exception:  # noqa: BLE001 - never stops the publish loop
        pass
    if time.time() - _purged["at"] > 86400:  # 1.2.103: TikTok / Instagram numbers older than 30 days go
        _purged["at"] = time.time()
        for p in SOCIAL:
            try:
                PF.purge_stats(p)
            except Exception:  # noqa: BLE001
                pass
    t = now.timestamp()
    meta = PF.meta_on()
    for project in A.list_projects():
        recs = PF.records(project)
        for cid, plats in recs.items():
            for p in SOCIAL:
                r = (plats or {}).get(p) or {}
                st = r.get("status")
                if st in ("preparing", "uploading") and r.get("mode") in HAND_MODES                         and active_job(project.id, cid, p) is None and t - float(r.get("at") or t) >= WATCHDOG_S:
                    # 1.2.70 watchdog: making the file stopped without a word (crash, a lost job):
                    # a clear error with Retry instead of "Sharing..." forever
                    _failed(project, cid, p, ClipShiftError("Preparing this post stopped.",
                                                              "Press Retry to make it again."))
                    acts.append(f"watchdog:{p}:{project.id}:{cid}")
                    continue
                if p == "reels" and st and (r.get("mode") == "semi" or (not meta and r.get("mode") not in OWN_WAY)):  # 1.2.50
                    if r.get("mode") == "semi":
                        if manual_tick(project, cid, r, now):
                            acts.append(f"remind:reels:{project.id}:{cid}")
                    elif _pausable(r) and active_job(project.id, cid, p) is None:
                        pause_meta(project, cid, r)
                        acts.append(f"paused:reels:{project.id}:{cid}")
                    continue
                if st == "published" and r.get("mode") == "service":
                    from . import servicepost

                    if servicepost.find_link(project, cid, p, r):
                        acts.append(f"link:{p}:{project.id}:{cid}")
                    continue
                if r.get("mode") == "assist" and st == "scheduled" and active_job(project.id, cid, p) is None:
                    at = P.parse(r.get("publish_at"))
                    if at is not None and at <= now:  # 1.2.70: the page opens filled in at the planned time
                        PF.record(project, cid, p, status="preparing", late=(now - at).total_seconds() > 600)
                        try:
                            submit(project.id, cid, p)
                            acts.append(f"assist:{p}:{project.id}:{cid}")
                        except Exception:  # noqa: BLE001
                            pass
                    continue
                if not st or r.get("mode") in HAND_MODES or active_job(project.id, cid, p) is not None:
                    continue
                go = None
                if r.get("mode") == "browser":
                    go = _browser_tick(project, cid, p, r, now)
                    if go in ("due", "plan"):
                        PF.record(project, cid, p, status="preparing" if go == "due" else "scheduled")
                elif st == "scheduled":
                    at = P.parse(r.get("publish_at"))
                    if at is not None and at <= now:
                        late = (now - at).total_seconds() > 600
                        PF.record(project, cid, p, status="preparing", late=late)
                        go = "late" if late else "due"
                elif st in ("uploading", "preparing"):
                    go = "resume"
                elif st == "processing" and t - float(r.get("checked_at") or 0) > 90:
                    go = "check"
                elif st == "failed" and r.get("next_try_at") and float(r["next_try_at"]) <= t \
                        and int(r.get("attempts") or 0) < MAX_TRIES:
                    go = "retry"
                if go:
                    try:
                        job = submit(project.id, cid, p)
                        if job.status == "cancelled":  # the user cancelled it: final
                            PF.record(project, cid, p, status="cancelled")
                            continue
                        acts.append(f"{go}:{p}:{project.id}:{cid}")
                    except Exception:  # noqa: BLE001 - a gone project / clip
                        continue
    try:
        from .. import trash

        if trash.purge_soon():  # 1.2.41: trash items older than the keep days
            acts.append("trash:purged")
        if trash.finish_rests():  # 1.2.47: "posts only" rests whose last post went out
            acts.append("trash:rest")
    except Exception:  # noqa: BLE001
        pass
    if time.time() - _stats_at["t"] > STATS_EVERY_S:
        _stats_at["t"] = time.time()
        if PF.meta_on() and any(c.get("connected") for c in PF.connections("reels")):
            submit_stats()
            acts.append("stats:social")
    return acts


# ===================================================================== views / likes


def submit_stats() -> Job:
    A = _app()

    def run(job: Job):
        return sync_stats()

    return A.jobs.submit("social_stats", "net", None, {"platform": "stats"}, run, key="social_stats")


def sync_stats() -> dict:
    """Views / likes from Instagram (insights) -> the records, the Library, and calibration (the views
    a clip got on YouTube + Instagram). TikTok: none, ClipShift doesn't ask for that permission."""
    from .. import calibration

    A = _app()
    got = {"reels": 0}
    for project in A.list_projects():
        recs = PF.records(project)
        for cid, plats in recs.items():
            changed = False
            r = (plats or {}).get("reels") or {}
            conn = r.get("connection") or None  # 1.2.112: the account that posted it
            if r.get("status") == "published" and r.get("media_id") and PF.connected("reels", conn) and PF.meta_on():
                try:
                    s = PF.ig_stats(r["media_id"], conn=conn)
                    PF.record(project, cid, "reels", views=s.get("views"), likes=s.get("likes"), stats_at=time.time(),
                              url=r.get("url") or s.get("url"))
                    got["reels"] += 1
                    changed = True
                except ClipShiftError:
                    continue
            if changed:
                try:
                    _calibrate(project, cid, calibration)
                except Exception:  # noqa: BLE001
                    pass
    return got


def _calibrate(project: Project, cid: str, calibration) -> None:
    """Calibration learns from the views a clip got on YouTube + Instagram,
    once the oldest post is 48 h old."""
    A = _app()
    cand = A._cand(project, cid)
    sts = clip_states(project, cid)
    total = sum(int(sts[p]["views"]) for p in PLATFORMS if isinstance(sts[p].get("views"), int))
    first = min((P.parse(sts[p].get("posted_at")) for p in PLATFORMS if sts[p].get("posted_at")
                 and P.parse(sts[p].get("posted_at"))), default=None)
    if first is None or _now() - first < timedelta(hours=48) or total <= 0:
        return
    likes = sum(int(sts[p]["likes"]) for p in PLATFORMS if isinstance(sts[p].get("likes"), int))
    yt = sts["youtube"]
    calibration.set_entry(project, cand, total, likes, _iso(first), video_id=None)
    data = calibration.load()
    e = data["entries"].get(calibration.entry_key(project.id, cid))
    if e is not None:
        e["platforms"] = {p: {"views": sts[p].get("views"), "likes": sts[p].get("likes")} for p in PLATFORMS}
        e["source"] = "platforms" if not yt.get("views") else "youtube+"
        calibration._save(data)


# ===================================================================== library extras


def library_extras(rows: list[dict]) -> None:
    """Adds per-platform badges to the Library rows (in place)."""
    A = _app()
    cache: dict[str, Project] = {}
    for r in rows:
        try:
            project = cache.get(r["project_id"]) or A.get_project(r["project_id"])
            cache[r["project_id"]] = project
            r["platforms"] = clip_states(project, r["clip_id"])
        except Exception:  # noqa: BLE001
            r["platforms"] = None


# ===================================================================== routes


def _project(pid: str) -> Project:
    return _app().get_project(pid)


@router.get("/api/publish/targets")
def api_targets() -> dict:
    return {"targets": targets()}


@router.put("/api/publish/targets")
def api_targets_put(body: dict) -> dict:
    return {"targets": set_targets(list(body.get("targets") or []))}


@router.get("/api/publish/{project_id}/{cid}")
def api_view(project_id: str, cid: str, platforms: str | None = None) -> dict:
    want = [p for p in platforms.split(",") if p] if platforms is not None else None
    return view(_project(project_id), cid, want, fresh=True)  # opening the post screen: new creator_info


@router.put("/api/publish/{project_id}/{cid}")
def api_save(project_id: str, cid: str, body: dict, platforms: str | None = None) -> dict:
    project = _project(project_id)
    dr = body.get("drafts") if isinstance(body.get("drafts"), dict) else None
    if dr and dr.get("reset"):
        with _slock:
            all_ = _store(project)
            (all_.get(cid) or {}).pop("drafts", None)
            write_json_atomic(_store_path(project), all_)
        dr = None
    save_clip_store(project, cid, drafts=dr, tiktok=body.get("tiktok") if isinstance(body.get("tiktok"), dict) else None)
    want = [p for p in platforms.split(",") if p] if platforms is not None else None
    return view(project, cid, want)


@router.post("/api/publish/{project_id}/{cid}/fix")
def api_fix(project_id: str, cid: str, body: dict) -> dict:
    return apply_fix(_project(project_id), cid, str(body.get("platform") or ""), str(body.get("code") or ""))


@router.post("/api/publish/{project_id}/{cid}")
def api_start(project_id: str, cid: str, body: dict | None = Body(default=None)) -> dict:
    return start(_project(project_id), cid, body or {})


@router.post("/api/publish/{project_id}/{cid}/retry/{platform}")
def api_retry(project_id: str, cid: str, platform: str) -> dict:
    if platform not in PLATFORMS:
        raise ClipShiftError("Unknown platform.")
    project = _project(project_id)
    started = retry(project, cid, platform)  # 1.2.70: a real job (its id) or a clear error
    return {**view(project, cid), "retry": started, "job": started.get("job")}


@router.get("/api/publish/{project_id}/{cid}/handoff")
def api_handoff(project_id: str, cid: str, platforms: str | None = None) -> dict:
    want = [p for p in platforms.split(",") if p] if platforms else None
    return handoff(_project(project_id), cid, want)


@router.post("/api/publish/{project_id}/{cid}/shared/{platform}")
def api_shared(project_id: str, cid: str, platform: str, body: dict | None = Body(default=None)) -> dict:
    project = _project(project_id)
    shared(project, cid, platform, str((body or {}).get("url") or "") or None)
    return handoff(project, cid)


@router.get("/api/instagram/manual")
def api_ig_manual() -> dict:
    return {**manual_list(), "meta_off": not PF.meta_on()}


@router.post("/api/instagram/manual/{project_id}/{cid}/prepare")
def api_ig_manual_prepare(project_id: str, cid: str) -> dict:
    return prepare_manual(_project(project_id), cid)


@router.post("/api/instagram/manual/prepare-all")
def api_ig_manual_prepare_all() -> dict:
    done, failed = [], []
    for row in manual_list()["paused"]:
        try:
            prepare_manual(_project(row["project_id"]), row["clip_id"])
            done.append(row)
        except ClipShiftError as exc:
            failed.append({**row, "error": exc.message})
    return {"prepared": len(done), "failed": failed}


@router.post("/api/instagram/manual/{project_id}/{cid}/snooze")
def api_ig_manual_snooze(project_id: str, cid: str, body: dict | None = Body(default=None)) -> dict:
    return snooze_manual(_project(project_id), cid, int((body or {}).get("minutes") or 60))


@router.post("/api/publish/{project_id}/{cid}/unplan/{platform}")
def api_unplan(project_id: str, cid: str, platform: str) -> dict:
    if platform not in SOCIAL:
        raise ClipShiftError("Use the Library's Cancel for YouTube.")
    project = _project(project_id)
    unplan(project, cid, platform)
    return view(project, cid)


@router.get("/api/accounts")
def api_accounts(fresh: bool = False) -> dict:
    out = accounts()
    out["quota"] = quotas(fetch=fresh or True)
    return out


@router.get("/api/accounts/{platform}/avatar")
def api_avatar(platform: str, conn: str | None = None):
    if platform == "youtube":
        from .. import youtube

        st = youtube.status()
        picked = st.get("channel") if isinstance(st.get("channel"), dict) else {}
        url = picked.get("thumbnail") or next(
            (c.get("thumbnail") for c in (st.get("channels") or []) if c.get("thumbnail")), None)
        p = PF.avatar_path("youtube")
        if url and not p.is_file():
            PF.save_avatar("youtube", url)
    elif platform not in SOCIAL:
        raise ClipShiftError("Unknown platform.")
    p = PF.avatar_path(platform, conn)
    if not p.is_file():
        return Response(status_code=204)  # 1.2.105: no picture (offline): the first letter shows instead, no error
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post("/api/accounts/{platform}/check")
def api_account_check(platform: str, conn: str | None = None) -> dict:
    """Reconnect test: refresh the token now and read the profile again."""
    if platform not in SOCIAL:
        raise ClipShiftError("Unknown platform.")
    cid = PF.pick_account(platform, conn)
    if cid and platform == "tiktok":
        PF.refresh_tiktok(cid)
        PF.tiktok_creator_info(fresh=True, conn=cid)
    elif cid and platform == "reels":
        PF.refresh_ig(cid)
    return accounts()


@router.post("/api/accounts/{platform}/active")
def api_account_active(platform: str, body: dict) -> dict:
    """Make another connected account the one new posts use by default (1.2.112)."""
    if platform not in SOCIAL:
        raise ClipShiftError("Switch YouTube channels in its own card.")
    try:
        PF.set_active(platform, str(body.get("id") or ""))
    except KeyError:
        raise ClipShiftError("That account isn't connected.", "Connect it in Settings → Accounts.") from None
    return accounts()


@router.delete("/api/accounts/{platform}")
def api_account_disconnect(platform: str, conn: str | None = None) -> dict:
    if platform not in SOCIAL:
        raise ClipShiftError("Disconnect YouTube in its own card.")
    cid = conn or PF.active_conn(platform)
    PF.forget(platform, everything=False, conn=cid)
    PF.note_problem(platform, None, conn=cid)
    return accounts()


@router.post("/api/platforms/reels/oauth")
def api_ig_oauth(body: dict, request: Request) -> dict:
    if not _app()._is_local(request):
        raise ClipShiftError("Connect Instagram on the computer running ClipShift.")
    port = request.url.port or 8000
    url = PF.ig_start(str(body.get("app_id") or ""), str(body.get("app_secret") or ""), port,
                      str(body.get("redirect") or "") or None)
    return {"url": url, "redirect_uri": (PF.load_app("reels") or {}).get("redirect")}


@router.post("/api/platforms/reels/oauth/finish")
def api_ig_oauth_finish(body: dict) -> dict:
    PF.ig_finish(str(body.get("code") or body.get("url") or ""), body.get("state"))
    return accounts()


@router.get("/api/platforms/reels/redirect")
def api_ig_redirect(request: Request) -> dict:
    return {"redirect_uri": (PF.load_app("reels") or {}).get("redirect") or PF.ig_redirect(request.url.port or 8000)}


@router.get("/api/platforms/reels/callback", response_class=HTMLResponse)
def api_ig_callback(code: str = "", state: str = "", error: str = "", error_description: str = "") -> HTMLResponse:
    """Only reached when the redirect address is plain http (Meta usually wants https)."""
    if error == "access_denied":  # Cancel on Meta's page (it says "Permissions error")
        PF.connect_failed(denied=True)
        msg, ok = "Not connected: access wasn't allowed. Press Connect again to try once more.", False
    elif error or not code:
        exc = PF.connect_failed()
        msg, ok = f"{exc.message} {exc.hint or ''}" if exc else (error_description or error or "Instagram didn't connect."), False
    elif not state:  # 1.2.52: a redirect from anywhere else (login CSRF) has no / a wrong state
        msg, ok = "This Instagram sign-in expired. Start the connection again.", False
    else:
        try:
            PF.ig_finish(code, state, require_state=True)
            both = [NAMES[p] for p in PF.META if PF.official_connected(p)] or [NAMES["reels"]]
            msg, ok = f"{' and '.join(both)} {'are' if len(both) > 1 else 'is'} connected. You can close this tab.", True
        except ClipShiftError as exc:
            exc = PF.connect_failed(exc) or exc
            msg, ok = f"{exc.message} {exc.hint or ''}", False
    from .. import welcome as W

    return HTMLResponse(W.result_page(msg, ok))


# ===================================================================== 1.2.42: TikTok Studio login


def _tb():
    from .. import tiktok_browser

    return tiktok_browser


def _after_login(d: dict) -> None:
    """The first TikTok Studio login turns automatic TikTok on (unless you chose by hand before)."""
    modes = dict(config.get("platform_modes") or {})
    if "tiktok" not in modes:
        modes["tiktok"] = "browser"
        config.update(platform_modes=modes)


def _local_only(request: Request, name: str = "TikTok") -> None:
    if not _app()._is_local(request):
        raise ClipShiftError(f"Only the computer running ClipShift can open the {name} window.")


@router.get("/api/accounts/tiktok/browser")
def api_tb_status() -> dict:
    return _tb().status()


@router.post("/api/accounts/tiktok/browser/login")
def api_tb_login(request: Request) -> dict:
    _local_only(request)
    _tb().on_login(_after_login)
    return _tb().login_start()


@router.post("/api/accounts/tiktok/browser/login/cancel")
def api_tb_login_cancel() -> dict:
    return _tb().login_cancel()


@router.post("/api/accounts/tiktok/browser/check")
def api_tb_check() -> dict:
    TB = _tb()
    if TB.status()["busy"]:
        return TB.status()  # a post (or the login window) has the browser now
    if not TB.status()["login_at"] and not TB.status()["profile"]:  # profile: a login window closed after a restart
        raise ClipShiftError("Log in to TikTok first.")
    TB.clear_block()
    return TB.check()


@router.post("/api/accounts/tiktok/browser/logout")
def api_tb_logout() -> dict:
    modes = dict(config.get("platform_modes") or {})
    if modes.get("tiktok") == "browser":
        modes["tiktok"] = "semi"
        config.update(platform_modes=modes)
    return _tb().logout()


@router.put("/api/accounts/tiktok/browser/settings")
def api_tb_settings(body: dict) -> dict:
    TB = _tb()
    if body.get("auto") is not None:
        PF.set_mode("tiktok", "browser" if body["auto"] else "semi")
    return TB.status()


# ===================================================================== 1.2.117: instagram.com login


def _ib():
    from .. import instagram_browser

    return instagram_browser


def _after_ig_login(d: dict) -> None:
    """The first instagram.com login turns automatic Instagram on (unless you chose by hand before)."""
    modes = dict(config.get("platform_modes") or {})
    if "reels" not in modes:
        modes["reels"] = "browser"
        config.update(platform_modes=modes)


@router.get("/api/accounts/reels/browser")
def api_ib_status() -> dict:
    return _ib().status()


@router.post("/api/accounts/reels/browser/login")
def api_ib_login(request: Request) -> dict:
    _local_only(request, "Instagram")
    _ib().on_login(_after_ig_login)
    return _ib().login_start()


@router.post("/api/accounts/reels/browser/login/cancel")
def api_ib_login_cancel() -> dict:
    return _ib().login_cancel()


@router.post("/api/accounts/reels/browser/check")
def api_ib_check() -> dict:
    IB = _ib()
    if IB.status()["busy"]:
        return IB.status()  # a post (or the login window) has the browser now
    if not IB.status()["login_at"] and not IB.status()["profile"]:  # profile: a login window closed after a restart
        raise ClipShiftError("Log in to Instagram first.")
    IB.clear_block()
    return IB.check()


@router.post("/api/accounts/reels/browser/logout")
def api_ib_logout() -> dict:
    modes = dict(config.get("platform_modes") or {})
    if modes.get("reels") == "browser":
        modes["reels"] = "semi"
        config.update(platform_modes=modes)
    return _ib().logout()


@router.put("/api/accounts/reels/browser/settings")
def api_ib_settings(body: dict) -> dict:
    IB = _ib()
    if body.get("auto") is not None:
        PF.set_mode("reels", "browser" if body["auto"] else "semi")
    return IB.status()


# ------------------------------------------------------------------ warm-up (Pro, 1.2.116)


def _warmup_view() -> dict:
    """Pro gate + the running / last warm-up job, for the TikTok account box."""
    from .. import license as lic

    A = _app()
    active: dict | None = None
    last: dict | None = None
    for j in A.jobs.jobs():
        if j.kind != "warmup":
            continue
        d = j.to_dict()
        if j.status in ACTIVE:
            active = d
        elif last is None or (j.finished or 0) > (last.get("finished") or 0):
            last = d
    return {"pro": lic.get_license()["tier"] == lic.TIER_PRO, "active": active, "last": last}


@router.get("/api/accounts/tiktok/browser/warmup")
def api_tb_warmup_status() -> dict:
    return _warmup_view()


def _start_warmup(minutes: int) -> Job:
    """Start one warm-up job (Pro, logged in, the browser free). One at a time: the dedupe key
    returns the running job instead of making a second one. Raises ClipShiftError when it can't."""
    from .. import license as lic

    if lic.get_license()["tier"] != lic.TIER_PRO:
        raise ClipShiftError("TikTok warm-up is a Pro feature.",
                             "Activate Pro to warm up your account.", code="license_tier")
    TB = _tb()
    st = TB.status()
    if not st["available"]:
        raise ClipShiftError("Playwright is not installed.", "Run ClipShift doctor to install it.")
    if not st["logged_in"]:
        raise ClipShiftError("Log in to TikTok first.")
    if st["busy"]:
        raise ClipShiftError("The TikTok browser is busy right now.",
                             "Wait for the current post or check to finish, then try again.")
    A = _app()
    total = float(minutes) * 60.0
    t0 = time.time()

    def run(job: Job) -> dict:
        from .. import tiktok_browser as TBmod

        def on_progress(counts: dict) -> None:
            A.jobs.update(job, stage="warmup", progress=(time.time() - t0) / total,
                          detail={"actions": counts})

        # 1.2.116: natural activity (like / repost / save), sound off. Comments / follows stay off.
        TBmod.warmup_account(minutes=minutes, headless=False, mute=True, like_ratio=0.1,
                             share_ratio=0.05, save_ratio=0.03, on_progress=on_progress)
        return {"minutes": minutes}

    return A.jobs.submit("warmup", "net", None, {"minutes": minutes}, run, key="tiktok_warmup")


@router.post("/api/accounts/tiktok/browser/warmup")
def api_tb_warmup(body: dict, request: Request) -> dict:
    """Warm up the logged-in TikTok account with natural activity (scroll / watch / like / repost /
    save, sound off). Pro feature; one at a time (dedupe key). Stops by itself on a CAPTCHA /
    verification / login wall, like every TikTok automation here."""
    _local_only(request)
    minutes = max(1, min(120, int(body.get("minutes") or 15)))
    return _start_warmup(minutes).to_dict()


# ------------------------------------------------- the daily warm-up schedule (a separate setting)


def _warmup_schedule_view() -> dict:
    """The warm-up schedule setting + the Pro gate / login state / running-last job, for the card."""
    TB = _tb()
    st = TB.status()
    sch = config.get("tiktok_warmup_schedule") or {}
    view = _warmup_view()
    return {"pro": view["pro"], "logged_in": st["logged_in"], "available": st["available"],
            "busy": st["busy"],
            "schedule": {"enabled": bool(sch.get("enabled")), "at": str(sch.get("at") or "18:00"),
                         "minutes": int(sch.get("minutes") or 15)},
            "active": view["active"], "last": view["last"]}


@router.get("/api/tiktok/warmup-schedule")
def api_warmup_schedule_get(request: Request) -> dict:
    _local_only(request)
    return _warmup_schedule_view()


@router.post("/api/tiktok/warmup-schedule")
def api_warmup_schedule_set(body: dict, request: Request) -> dict:
    """Switch the daily warm-up on / off and set its time (+- a 15-minute spread) and its length."""
    _local_only(request)
    from .. import license as lic

    if lic.get_license()["tier"] != lic.TIER_PRO:
        raise ClipShiftError("TikTok warm-up is a Pro feature.",
                             "Activate Pro to warm up your account.", code="license_tier")
    at = str(body.get("at") or "18:00").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{1,2})", at)  # "9:5" is as valid as "09:05"
    if not m or not (0 <= int(m.group(1)) <= 23 and 0 <= int(m.group(2)) <= 59):
        raise ClipShiftError("That time is not valid.", "Pick a time like 18:30 (24-hour clock).")
    at = f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"
    minutes = max(1, min(120, int(body.get("minutes") or 15)))
    sch = config.get("tiktok_warmup_schedule") or {}
    config.update(tiktok_warmup_schedule={"enabled": bool(body.get("enabled")), "at": at,
                                          "minutes": minutes, "last_done": sch.get("last_done")})
    return _warmup_schedule_view()


def warmup_tick(now: datetime | None = None) -> list[str]:
    """Called every minute by the publish loop: the daily warm-up. Once a day, around the set time
    (+- 15 minutes, a different spread each day), it starts one warm-up job when the account is
    logged in, Pro is on and nothing else holds the TikTok browser. It never interrupts a job."""
    sch = config.get("tiktok_warmup_schedule") or {}
    if not sch.get("enabled"):
        return []
    from .. import license as lic

    if lic.get_license()["tier"] != lic.TIER_PRO:
        return []
    TB = _tb()
    st = TB.status()
    if not st["logged_in"] or not st["available"] or st["busy"]:
        return []
    now_local = (now or _now()).astimezone()
    today = now_local.date().isoformat()
    if sch.get("last_done") == today:
        return []
    try:
        hh, mm = (int(x) for x in str(sch.get("at") or "18:00").split(":"))
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            return []
    except Exception:  # noqa: BLE001 - a broken time in the config: wait for a valid one
        return []
    # a stable spread per day (+- 15 minutes): the same all day, a different one each day
    spread = (now_local.toordinal() * 2654435761) % 31 - 15
    target = now_local.replace(hour=hh, minute=mm, second=0, microsecond=0) + timedelta(minutes=spread)
    if now_local < target:
        return []
    A = _app()
    if any(j.kind == "warmup" and j.status in ACTIVE for j in A.jobs.jobs()):
        return []
    minutes = max(1, min(120, int(sch.get("minutes") or 15)))
    try:
        _start_warmup(minutes)
    except Exception:  # noqa: BLE001 - busy / logged out / not Pro: try again next minute
        return []
    config.update(tiktok_warmup_schedule={**sch, "last_done": today})
    return [f"warmup:{today}"]
