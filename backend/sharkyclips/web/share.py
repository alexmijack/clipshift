"""1.2.66 "Share clips" board, 1.2.68 "share now": every clip of a project on one board, batch sharing.

Board (GET /api/share/{project}): all clip candidates (best first, discarded ones out) with a
thumbnail frame, something to play (the rendered 9:16 clip, else the source between its start and
end), duration, viral score, title and one status per clip:

  not_shared  nothing planned or posted anywhere
  scheduled   planned (tomorrow / a date you picked), or a file waiting for you to post by hand
  working     being made / sent right now
  shared      out on at least one platform (links to the live posts)
  failed      a platform failed (Retry redoes only that one)

1.2.68 rules (no own daily limit, no automatic spreading over the next days):
  * every picked clip goes NOW, up to what YouTube really allows today (its upload bucket:
    youtube.uploads_left(), 100 a day by default) - "X uploads left today"
  * more than that: the plan says how many don't fit and Publish needs a choice for them:
      overflow "manual"    YouTube by hand now for those (file saved, texts ready to copy)
      overflow "tomorrow"  uploaded by itself after Google's reset (public at once)
      overflow "date"      + overflow_date YYYY-MM-DD: uploaded that day (only when you pick it)
  * Instagram's 4-hour pace is a warning in the plan (ig_warning), never a delay
  * a platform a clip is already shared / planned on is skipped (never twice) and reported

Plan (POST .../plan) and Publish (POST .../publish) take the same body:
  {"clips": [cid, ...], "platforms": [...], "per_clip": {cid: {"platforms": [...]}},
   "overflow": "manual" | "tomorrow" | "date", "overflow_date": "YYYY-MM-DD",
   "everywhere": bool (1.2.116 "Share everywhere": all platforms, no question: what can be fixed is fixed, a
                 platform that can't take the clip is left out with the reason ("left"), the others go),
   "by_hand": [platforms] (1.2.117: you finish these yourself this time, e.g. to add music in the app),
   "consent": bool (TikTok's own post screen, only when TikTok posts through its API),
   "when": "now" | ISO time (1.2.79: every picked platform goes at that time instead of now),
   "undo_s": 0-30 (1.2.79, publish only: the batch waits that long first; POST .../batch/undo
             stops it before anything is sent, POST .../batch/go skips the wait)}

Publishing runs in a background thread, one clip after the other through multipost.start (the same
code as the single Publish button and Pro mode), and writes its progress to <project>/share_batch.json.
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body

from .. import easy as E, platforms as PF, publishing as P, services, slideshow
from ..errors import ClipShiftError
from ..project import Project, read_json_shared, write_json_atomic
from . import igpace, multipost as M, state

router = APIRouter()

PLATFORMS = M.PLATFORMS
DONE = ("published",)
PLANNED = ("scheduled", "ready")
BUSY = ("preparing", "uploading", "processing")
OPEN = ("idle", "failed", "cancelled", "paused")
MAX_CLIPS = 200
UNDO_MAX_S = 30  # 1.2.79: the share sheet's "You can undo for 10 seconds"

_batch_lock = threading.Lock()
_running: dict[str, threading.Thread] = {}


def _app():
    return M._app()


def _now() -> datetime:
    return P.now_utc()


# ===================================================================== what YouTube allows today


def _pending_youtube_now() -> int:
    """Clips that will upload today but haven't yet (they use today's room too)."""
    n = 0
    for it in P.load().values():
        if it.get("now") and not it.get("video_id") and not it.get("attention") and not it.get("after"):
            n += 1
    return n


def limit_view(now: datetime | None = None, events=None) -> dict:
    """{"limit", "used", "left", "resets_at", "connected"}: "X uploads left today" (YouTube's real quota)."""
    from .. import youtube

    q = youtube.quota_view(now)
    lim = youtube.daily_uploads()
    used = youtube.uploads_used(now) + _pending_youtube_now()
    left = max(0, lim - used)
    if q["pool"] is not None and not q["exhausted"]:  # 1.2.75: the real shared-pool number
        left = min(left, max(0, q["pool"]["left"] - _pending_youtube_now()))
    # 1.2.75: "mode" / "exact": with the shared client this PC can't know the pool, so the UI says
    # "Shared daily pool" (and "mine_today") instead of a made-up "X left"
    return {"limit": lim, "used": min(lim, used), "left": left, "max": lim,
            "resets_at": youtube.next_reset(now).isoformat(timespec="seconds"),
            "connected": youtube.connected(), "mode": q["mode"], "exact": q["exact"],
            "mine_today": q["mine_today"], "exhausted": q["exhausted"], "pool": q["pool"]}


# ===================================================================== the board


ASSIST_SHOWN = ("pause", "opening", "claimed", "uploading", "filling", "login", "captcha", "ready", "post_clicked",
                "confirm", "fallback")


def _status(posts: dict) -> dict:
    """One status for a clip from its three platform states."""
    rows = [posts[p] for p in PLATFORMS]
    shared = [{"platform": s["platform"], "url": s.get("url")} for s in rows if s["status"] in DONE]
    planned = [{"platform": s["platform"], "at": s.get("publish_at") or s.get("remind_at"),
                "by_hand": s.get("mode") == "semi" and s["status"] == "ready"} for s in rows if s["status"] in PLANNED]
    failed = [{"platform": s["platform"], "message": (s.get("error") or {}).get("message"),
               "hint": (s.get("error") or {}).get("hint")} for s in rows if s["status"] == "failed"]
    busy = [s["platform"] for s in rows if s["status"] in BUSY]
    # 1.2.68: never silent: why a clip waits, and a YouTube video that came back private
    waits = [{"platform": s["platform"], **s["wait"]} for s in rows if s.get("wait")]
    private = [{"platform": s["platform"], "studio_url": (s.get("private_notice") or {}).get("studio_url")}
               for s in rows if s.get("private_notice")]
    # 1.2.70: the assisted upload of a platform (filled in in your browser; you click Post)
    assist = [{"platform": s["platform"], **(s.get("assist") or {})} for s in rows
              if (s.get("assist") or {}).get("state") in ASSIST_SHOWN and s["status"] != "published"]
    notes = [{"platform": s["platform"], "code": s["service_note"]["code"], "service": s["service_note"]["service"]}
             for s in rows if s.get("service_note") and s["status"] != "published"]  # 1.2.119
    if failed:
        kind = "failed"
    elif busy:
        kind = "working"
    elif shared:
        kind = "shared"
    elif planned:
        kind = "scheduled"
    else:
        kind = "not_shared"
    times = sorted(x["at"] for x in planned if x["at"])
    return {"kind": kind, "shared": shared, "planned": planned, "failed": failed, "busy": busy,
            "waits": waits, "private": private, "assist": assist, "notes": notes,
            "next_at": times[0] if times else None,
            "progress": next((s.get("progress") for s in rows if s.get("progress") is not None), None)}


def _title(project: Project, cand: dict, data: dict, items: dict) -> str:
    prefs = E.clip_prefs(data, cand["id"])
    meta = (items.get(P.key_of(project.id, cand["id"])) or {}).get("meta") or {}
    pub = cand.get("publish") or {}
    typed = (M.clip_store(project, cand["id"])["drafts"].get("youtube") or {}).get("title")
    if cand.get("manual"):  # 1.2.85: what will be shared (typed or the AI's); "" = not written yet
        if typed is not None:
            return typed.strip()
        return (typed or prefs.get("title") or meta.get("title") or (pub.get("titles") or [""])[0] or "").strip()
    return (typed or prefs.get("title") or meta.get("title") or (pub.get("titles") or [None])[0]
            or (cand.get("text") or "").strip()[:90] or f"#{cand.get('rank')}")


def cover_words(project: Project, cand: dict, title: str | None = None, meta: dict | None = None) -> str:
    """1.2.120: the words on the clip's cover = the clip's title RIGHT NOW (typed by you, a tapped option,
    written again), never the cover words the AI wrote once next to its first titles. Only a cover text
    you typed yourself in the full tools' "Cover text" field (`cover.own`) wins over the title.
    `title`: the title this share sends (else the clip's current title); `meta`: its plan setup."""
    from .. import cover

    if meta is None:
        meta = (P.get(P.key_of(project.id, cand["id"])) or {}).get("meta") or {}
    cv = meta.get("cover") or {}
    if cv.get("own") and " ".join(str(cv.get("text") or "").split()):
        return cover.words_of(cv["text"], 80)
    if title is None or not str(title).strip():
        title = _title(project, cand, E.load(project), P.load())
    return cover.words_of(title)


def _platforms_view() -> dict:
    acc = M.accounts()
    modes = M.modes_now()
    out = {}
    for p in PLATFORMS:
        a = acc[p]
        by_hand = modes[p] == "semi"
        assisted = modes[p] == "assist"  # 1.2.70: filled in in your browser, you click Post (no account)
        # 1.2.103: YouTube signed out by Google still counts: the clip waits in the queue and goes
        # by itself after the one-click reconnect (a share never fails because of the sign-in)
        waits = p == "youtube" and not a["connected"] and a["health"].get("reason") == "signed_out"
        service = services.account(p) if modes[p] == "service" else None  # 1.2.119: your own Zernio / Upload-Post key
        usable = by_hand or assisted or waits or bool(service) or (a["connected"] and a["health"]["pill"] != "signed_out")
        out[p] = {"platform": p, "name": M.NAMES[p], "usable": bool(usable), "connected": bool(a["connected"]),
                  "mode": modes[p], "by_hand": by_hand, "manual": by_hand, "assist": assisted,
                  "service": services.SERVICES[services.OF[p]]["name"] if service else None,
                  "handle": service["name"] if service else a.get("handle"), "avatar": bool(a["connected"] and a.get("avatar")),
                  "connected_at": a.get("connected_at"), "pill": "ok" if service else a["health"]["pill"], "waits_reconnect": waits,
                  # 1.2.68, said honestly: automatic TikTok drives TikTok Studio and can stop at a
                  # TikTok check (CAPTCHA, login); Instagram has no automatic posting at all
                  "no_page": p == "facebook" and not a["connected"] and not service,
                  "auto_note": None if service else "assist" if assisted else "tiktok_beta" if p == "tiktok" and modes[p] == "browser" else
                  "tiktok_manual" if p == "tiktok" else "ig_manual" if p == "reels" and not PF.meta_on() else None}
    return out


def title_choice(project: Project, cand: dict, data: dict | None = None, items: dict | None = None) -> dict:
    """1.2.89: the clip's 3 title options and which one is its title now (None = your own title)."""
    from .. import youtube
    from ..titles import options

    pub = cand.get("publish") or {}
    if not pub.get("title_options"):
        return {"options": [], "pick": None}
    cur = _title(project, cand, data if data is not None else E.load(project), items if items is not None else P.load())
    # letters only: a saved preview title ("... 🔥 #Shorts", ALL CAPS) is still that option
    return options.view(pub, cur, norm=lambda x: options.key(youtube.clean_text(str(x or ""), 100)))


def board(project: Project) -> dict:
    from . import easy as WE

    hl = state.load_highlights(project) or {}
    review = state.load_review(project, hl)
    data = E.load(project)
    clips = state.load_clips(project)
    items = P.load()
    cards = []
    has_source = project.source_path is not None and project.source_path.is_file()
    from . import deck

    picks = deck.decisions(project)  # 1.2.90: swipe decisions ("skip" = the board's "Skipped" filter)
    from .. import scorewhy

    mode = hl.get("mode") or project.load_meta().get("mode") or "gaming"
    for c in WE.ranked(project, hl, review):
        eff = state.effective_cand(c, review)
        score = scorewhy.card_score(c, review, mode, hl, data)  # 1.2.94: the sum of the parts (Why this score?)
        posts = M.clip_states(project, c["id"])
        clip = clips.get(c["id"])
        rendered = bool(clip and (project.dir / "clips" / clip["file"]).is_file())
        if rendered and has_source and WE.bleep_stale(project, c["id"], clip):
            rendered = False  # 1.2.122: made with the other "Bleep swears" choice: the live preview shows the new one
        cards.append({
            "id": c["id"], "rank": c.get("rank"), "title": _title(project, c, data, items),
            "duration": float(eff["duration"]), "start": float(eff["start"]), "end": float(eff["end"]),
            "peak": float(c.get("peak") or eff["start"]),
            "viral_score": score, "viral_label": state.viral_label(score),
            "video": {"kind": "clip", "stamp": str(clip.get("rendered_at") or clip["file"])} if rendered
            else {"kind": "source"} if has_source else {"kind": "none"},
            "status": _status(posts), "posts": posts,
            "manual": bool(c.get("manual")),  # 1.2.85: made by hand (badge "Manual", no score until "Score it")
            "scored": scorewhy.scored_by_hand(data, c["id"]) if c.get("manual") else None,
            "title_choice": title_choice(project, c, data, items),  # 1.2.89: 3 options, one tap
            "deck": picks.get(c["id"]),  # 1.2.90: "pick" / "skip" from Swipe to pick, None = not swiped
            "bleep": E.bleep_on(data, c["id"]),  # 1.2.122 "Bleep swears" of this clip (clip > video > on)
        })
    mark_checked(cards)
    meta = project.load_meta()
    from .. import history, languages
    from . import space

    try:
        before = history.for_project(project)
    except Exception:  # noqa: BLE001 - the warning is extra, never breaks the board
        before = None
    return {"project_id": project.id, "title": meta.get("title") or project.id, "clips": cards,
            "limit": limit_view(), "platforms": _platforms_view(), "targets": M.targets(),
            "batch": batch_view(project), "ig_gap_hours": igpace.MIN_GAP_HOURS,
            "history": before, "space": space.view(project, cards),
            "language": languages.content_language(None, project),
            "language_set": bool(meta.get("content_language")), "has_source": has_source,
            "source_freed": bool(meta.get("space_freed_at")),
            "kind": meta.get("kind") or "stream"}


# 1.2.102 the ticks: a clip not shared anywhere yet comes ticked when its score is high (or you made it
# yourself); you untick what you don't want. Your own tick / untick and Quick pick's pick / skip are the
# same thing (deck.json "pick" / "skip"), so both always agree and survive a reload. Nothing ticked:
# Share is off (the old "nothing picked = every new clip" is gone).
HIGH_SCORE = 70


def mark_checked(cards: list[dict]) -> None:
    open_cards = [c for c in cards if c["status"]["kind"] == "not_shared"]
    for c in cards:
        c["checked"] = False
    for c in open_cards:
        if c["deck"] == "pick":
            c["checked"] = True
        elif c["deck"] is None:
            c["checked"] = bool(c["manual"]) or (c["viral_score"] is not None and c["viral_score"] >= HIGH_SCORE)
    # no high score at all and nothing decided yet: the best clip comes ticked (one clear start)
    if open_cards and not any(c["checked"] for c in open_cards) and not any(c["deck"] for c in open_cards):
        best = max(open_cards, key=lambda c: (c["viral_score"] is not None, c["viral_score"] or 0, -(c["rank"] or 0)))
        best["checked"] = True


# ===================================================================== the plan


def _wanted(body: dict, cid: str, default: list[str]) -> list[str]:
    per = ((body.get("per_clip") or {}).get(cid) or {}) if isinstance(body.get("per_clip"), dict) else {}
    raw = per.get("platforms") if isinstance(per.get("platforms"), list) else default
    return [p for p in PLATFORMS if p in raw]


def overflow_time(body: dict, now: datetime | None = None) -> datetime | None:
    """When the clips that don't fit today go up: after Google's reset ("tomorrow") or on the day
    the user picked (12:00 there, never before the reset)."""
    from .. import youtube

    now = now or _now()
    reset = youtube.next_reset(now) + timedelta(minutes=5)
    how = body.get("overflow")
    if how == "tomorrow":
        return reset
    if how == "date":
        try:
            day = date.fromisoformat(str(body.get("overflow_date") or ""))
        except ValueError:
            raise ClipShiftError("Pick a day for the rest.") from None
        if day <= P.local_day(now):
            raise ClipShiftError("Pick a day after today for the rest.")
        return max(reset, P.at_local(day, "12:00"))
    return None


def when_at(body: dict, now: datetime | None = None) -> datetime | None:
    """1.2.79: the time the user picked for the whole share ("More options" > When), or None for now."""
    raw = body.get("when")
    if not raw or raw in ("now", "auto"):
        return None
    at = P.parse(raw)
    if at is None:
        raise ClipShiftError("Pick a date and time.")
    if at < (now or _now()) + timedelta(seconds=M.LEAD_S - 5):
        raise ClipShiftError("Pick a time a few minutes from now.", "Or share it now.")
    return at


def _twin_posts(project: Project, cid: str) -> dict[str, dict]:
    """1.2.117: where another slideshow of exactly the same photos is out or on its way (the same video never goes twice)."""
    out: dict[str, dict] = {}
    for other in slideshow.twins(project) if slideshow.is_slideshow(project) else []:
        posts = M.clip_states(other, cid)
        out.update({p: posts[p] for p in PLATFORMS if p not in out and posts[p]["status"] not in (*OPEN, "ready")})
    return out


def plan(project: Project, body: dict, now: datetime | None = None) -> dict:
    """What goes where (nothing is changed): now, as far as today's YouTube uploads go."""

    A = _app()
    every = bool(body.get("everywhere"))
    if every:
        body = {**body, "platforms": list(PLATFORMS), "overflow": body.get("overflow") or "tomorrow"}
    now = now or _now()
    cids = [str(c) for c in (body.get("clips") or []) if isinstance(c, str | int)][:MAX_CLIPS]
    if not cids:
        raise ClipShiftError("Pick at least one clip.")
    plats = _platforms_view()
    hands = [p for p in (body.get("by_hand") or []) if p in M.SOCIAL]
    for p in hands:
        plats[p] = {**plats[p], "usable": True, "mode": "semi", "by_hand": True, "manual": True, "assist": False}
    default = [p for p in PLATFORMS if p in (body.get("platforms") or [])]
    lv = limit_view(now)
    yt_left = lv["left"]
    over_how = body.get("overflow") if body.get("overflow") in ("manual", "tomorrow", "date") else None
    over_at = overflow_time(body, now) if over_how in ("tomorrow", "date") else None
    at = when_at(body, now)
    ig = igpace.events(A, fresh=True)
    ig_batch: list[datetime] = []
    modes = {**M.modes_now(), **dict.fromkeys(hands, "semi")}
    review = state.load_review(project)
    acc = M.accounts()
    quota = M.quotas(fetch=False)
    data, items = E.load(project), P.load()
    rows, used_today, over = [], 0, 0
    for cid in cids:
        try:
            cand = state.effective_cand(A._cand(project, cid), review)
        except ClipShiftError:
            rows.append({"clip_id": cid, "skipped": "missing", "platforms": [], "already": []})
            continue
        posts = M.clip_states(project, cid)
        twin = _twin_posts(project, cid)
        want = _wanted(body, cid, default)
        if slideshow.is_wide(project, cid):  # 1.2.118: a wide video belongs on YouTube and Facebook
            want = [p for p in want if p in ("youtube", "facebook")]
        already = [{"platform": p, "status": posts[p]["status"], "url": posts[p].get("url"),
                    "at": posts[p].get("publish_at")} for p in want if posts[p]["status"] not in OPEN]
        already += [{"platform": p, "status": twin[p]["status"], "url": twin[p].get("url"), "at": twin[p].get("publish_at"),
                     "twin": True} for p in want if p in twin and posts[p]["status"] in OPEN]
        todo = [p for p in want if posts[p]["status"] in OPEN and p not in twin]
        blocked = [p for p in todo if not plats[p]["usable"]]
        todo = [p for p in todo if p not in blocked]
        row = {"clip_id": cid, "title": _title(project, cand, data, items),
               "duration": float(cand["duration"]), "already": already, "not_connected": blocked,
               "platforms": [], "skipped": None, "problems": [], "dropped": [], "warnings": [], "left": {}}
        if every:
            row["left"] = {p: {"message": f"{M.NAMES[p]} isn't connected.", "hint": "Settings > Accounts > Connect.",
                               "code": "not_connected", "params": {}} for p in blocked}
        if todo:
            d = M.drafts(project, cand)
            tt = M._tiktok_view(M.clip_store(project, cid)["tiktok"]) if "tiktok" in todo and modes["tiktok"] == "api" \
                else None
            probs = [x for x in M.problems(project, cand, todo, d, tt, acc, float(cand["duration"]), quota, modes)
                     if x["code"] not in ("quota_full", "not_connected", "signed_out")]
            # too long / too short for a platform: left out for this clip (with the reason)
            row["dropped"] = [x for x in probs if x["fix"] == "turn_off" and x["platform"] in todo]
            gone = {x["platform"] for x in row["dropped"]}
            todo = [p for p in todo if p not in gone]
            row["problems"] = [x for x in probs if x not in row["dropped"] and (x["platform"] in todo or x["platform"] == "all")]
            # 1.2.70: a platform you finish by hand never holds up the others: its problems are
            # fixed when it starts (shorter caption, fewer hashtags) and shown as notes only
            hand = [x for x in row["problems"] if modes.get(x["platform"]) in M.OWN_WAY]
            row["problems"] = [x for x in row["problems"] if x not in hand]
            row["warnings"] += [{"code": "hand_fix", "platform": x["platform"], "problem": x["code"]} for x in hand]
            if every:  # nobody is asked: what still can't go stays back alone
                if "tiktok" in todo and modes["tiktok"] == "api" and not body.get("consent"):
                    row["problems"].append({"platform": "tiktok", "code": "consent", "fix": None, "params": {}})
                for x in row["dropped"] + [x for x in row["problems"] if x["fix"] not in M.AUTO_FIXES + TITLE_FIXES]:
                    for p in (todo if x["platform"] == "all" else [x["platform"]]):
                        row["left"].setdefault(p, {"message": M.problem_text(x), "hint": None, "code": x["code"],
                                                   "params": x.get("params") or {}})
                row["problems"] = []
                todo = [p for p in todo if p not in row["left"]]
        if not todo:
            row["skipped"] = "already" if already else "cant" if row["dropped"] or row["left"] else "no_platform"
            row["problems"] = []
            rows.append(row)
            continue
        for p in todo:
            entry = {"platform": p, "when": "now", "moved": None, "mode": modes[p],
                     "by_hand": modes[p] in M.HAND_MODES, "manual": modes[p] == "semi", "over": None}
            if at is not None:  # 1.2.79: a time the user picked: everything goes then (the scheduler
                entry.update(when=P.iso(at), scheduled=True)  # checks YouTube's uploads on that day)
            elif p == "youtube":
                if yt_left > 0:
                    yt_left -= 1
                    used_today += 1
                else:
                    over += 1
                    entry["over"] = over_how or "ask"
                    if over_how == "manual":
                        entry.update(by_hand=True, manual=True, mode="semi", force_manual=True)
                    elif over_at is not None:
                        entry["when"] = P.iso(over_at)
            elif p == "reels":  # 1.2.68: a warning only, never a delay
                last = igpace.last_before(ig, (project.id, cid))
                last_t = datetime.fromtimestamp(last["at"]).astimezone() if last and last.get("at") else None
                close = (last_t is not None and abs((now - last_t).total_seconds()) < igpace.MIN_GAP_HOURS * 3600) \
                    or bool(ig_batch)
                if close:
                    row["warnings"].append({"code": "ig_pace", "hours": igpace.MIN_GAP_HOURS,
                                            "last_at": P.iso(last_t) if last_t else None})
                ig_batch.append(now)
            row["platforms"].append(entry)
        row["when"] = P.iso(at) if at is not None else "now"
        row["day"] = P.local_day(at or now).isoformat()
        row["rolled"] = False
        rows.append(row)
    going = [r for r in rows if r["platforms"]]
    needs_consent = any(p["platform"] == "tiktok" and p["mode"] == "api" for r in going for p in r["platforms"])
    # 1.2.119: TikTok through your own key: one line next to the button instead of TikTok's post screen
    line = any(p["platform"] == "tiktok" and p["mode"] == "service" for r in going for p in r["platforms"])
    return {"rows": rows, "tiktok_line": line, "limit": lv, "uses_today": used_today, "left_after": max(0, lv["left"] - used_today),
            "over": over, "overflow": over_how, "overflow_at": P.iso(over_at) if over_at else None,
            "days": [{"day": P.local_day(now).isoformat(), "count": len(going)}],
            "count": len(going), "skipped": len(rows) - len(going),
            "duplicates": sum(1 for r in rows if r["already"]), "problems": sum(len(r["problems"]) for r in going),
            "warnings": sum(len(r["warnings"]) for r in going),
            "needs_consent": needs_consent, "platforms": plats, "ig_gap_hours": igpace.MIN_GAP_HOURS,
            "when": P.iso(at) if at is not None else "now"}


# ===================================================================== publish (background)


def _batch_path(project: Project):
    return project.dir / "share_batch.json"


def load_batch(project: Project) -> dict | None:
    b = read_json_shared(_batch_path(project), None)
    return b if isinstance(b, dict) and b.get("id") else None


def batch_view(project: Project) -> dict | None:
    """The last batch; one that was still running when ClipShift stopped shows as "stopped"
    (its clips that were not started yet are simply not shared: share them again)."""
    b = load_batch(project)
    if b and b.get("state") in ("running", "waiting"):
        t = _running.get(project.id)
        if t is None or not t.is_alive():
            b = {**b, "state": "stopped"}
    return b


def _save_batch(project: Project, b: dict) -> None:
    write_json_atomic(_batch_path(project), b)


def _let_go(project: Project, body: dict, timeout: float = 20.0) -> None:
    """1.2.108: another clip is shared while the one before is still in its Undo seconds (or being handed over):
    that one goes now, the new one right after it. It used to be refused with "wait a moment"."""
    t = _running.get(project.id)
    if t is None or not t.is_alive():
        return
    new, b = set(_cids(body)), load_batch(project) or {}
    if not new or new & {r.get("clip_id") for r in b.get("rows") or []}:
        return  # the same clip again: its Undo seconds stay
    go_batch(project)
    t.join(timeout)


TITLE_FIXES = ("shorten_title", "shorten_description")


def _fix_all(project: Project, body: dict) -> None:
    """1.2.116 "Share everywhere": the one-tap fixes (too long texts, too many hashtags) without asking."""
    review, acc, modes = state.load_review(project), M.accounts(), M.modes_now()
    for cid in _cids(body)[:MAX_CLIPS]:
        try:
            cand = state.effective_cand(_app()._cand(project, cid), review)
            for x in M.problems(project, cand, list(PLATFORMS), M.drafts(project, cand), None, acc,
                                float(cand["duration"]), None, modes):
                if x["fix"] in M.AUTO_FIXES + TITLE_FIXES:
                    M.apply_fix(project, cid, x["platform"], x["fix"])
        except ClipShiftError:
            continue  # the plan says what is wrong with this clip


def publish(project: Project, body: dict) -> dict:
    """Start a batch: the plan is made again here, then each clip goes through multipost.start."""
    _let_go(project, body)
    with _batch_lock:
        cur = batch_view(project)
        if cur and cur.get("state") in ("running", "waiting"):
            raise ClipShiftError("Clips of this video are still being shared.", "Wait a moment until they are done.")
        from .. import sample

        sample.refuse_publish(project)  # the sample project is never shared (also checked per clip)
        state.refuse_first_look(project)  # 1.2.98: never a first-look clip (not checked, not final)
        try:
            undo_s = max(0.0, min(float(UNDO_MAX_S), float(body.get("undo_s") or 0)))
        except (TypeError, ValueError):
            undo_s = 0.0
        if body.get("everywhere"):
            _fix_all(project, body)
        p = plan(project, body)
        going = [r for r in p["rows"] if r["platforms"]]
        if not going:
            why = next((x for r in p["rows"] for x in r.get("left", {}).values()), None)
            if why:
                raise ClipShiftError(why["message"], why.get("hint"))
            raise ClipShiftError("Nothing to share: these clips are already shared or planned there.")
        if p["problems"]:
            e = ClipShiftError("Some clips need a fix first.", "Open \"Edit per clip\" to fix them.")
            e.code = "problems"  # type: ignore[attr-defined]
            raise e
        if p["over"] and not p["overflow"]:
            e = ClipShiftError(f"{p['over']} clip(s) don't fit in today's YouTube uploads.",
                                 "Choose: upload them by hand now, or put them on tomorrow.")
            e.code = "over_limit"  # type: ignore[attr-defined]
            raise e
        if p["needs_consent"] and not body.get("everywhere") and not body.get("consent"):
            raise ClipShiftError("Confirm TikTok's Music Usage Confirmation first.")
        chosen = [x for x in PLATFORMS if x in (body.get("platforms") or [])]
        if chosen and not body.get("everywhere"):
            M.set_targets(chosen)  # remembered for the next time
        b = {"id": uuid.uuid4().hex[:12], "started_at": time.time(), "finished_at": None,
             "by_hand": [x for x in body.get("by_hand") or [] if x in M.SOCIAL],
             "state": "waiting" if undo_s else "running", "go_at": time.time() + undo_s if undo_s else None,
             "rows": [{"clip_id": r["clip_id"], "title": r["title"], "when": r["when"], "state": "queued",
                       "platforms": [x["platform"] for x in r["platforms"]], "plan": r["platforms"],
                       "error": None, "results": {}, "left": r.get("left") or {}} for r in going],
             "skipped": [{"clip_id": r["clip_id"], "reason": r["skipped"]} for r in p["rows"] if not r["platforms"]]}
        _save_batch(project, b)
        th = threading.Thread(target=_run_batch, args=(project.id, b["id"], bool(body.get("consent"))),
                              name=f"share-{project.id}", daemon=True)
        _running[project.id] = th
        th.start()
    return {"batch": b, "plan": p}


def _run_batch(project_id: str, batch_id: str, consent: bool) -> None:
    """The batch runs on its own thread, which does not inherit the request's "asked for by the
    user" mark (jobs.explicit). A batch is always the user's Share press, so its jobs may start
    again after a cancel / Skip. 1.2.80: without this, sharing a clip again after Skip was
    blocked by the cancel and failed a minute later with "Preparing this post stopped"."""
    from .jobs import explicit

    with explicit():
        _run_batch_inner(project_id, batch_id, consent)


def _run_batch_inner(project_id: str, batch_id: str, consent: bool) -> None:
    A = _app()
    try:
        project = A.get_project(project_id)
    except Exception:  # noqa: BLE001
        return
    b = _wait_undo(project, batch_id)
    if b is None:  # undone (nothing was sent) or replaced
        _running.pop(project_id, None)
        return
    for row in b["rows"]:
        row["state"] = "starting"
        _save_batch(project, b)
        try:
            # by hand because of a platform's mode (TikTok / Instagram "semi"): multipost makes the
            # file + texts itself; force_manual = over today's limit: the manual-upload files
            now_plats = [x["platform"] for x in row["plan"] if x["when"] == "now" and not x.get("force_manual")]
            hand = [x["platform"] for x in row["plan"] if x.get("force_manual")]
            sched = [x for x in row["plan"] if x.get("scheduled")]  # 1.2.79: a time the user picked
            later = [x for x in row["plan"] if x["platform"] == "youtube" and x["when"] != "now"
                     and not x.get("scheduled")]
            for plat in now_plats:  # one by one (YouTube first): what stops one never stops the others
                try:
                    res = M.start(project, row["clip_id"], {"platforms": [plat], "when": "now", "consent": consent,
                                                            "remember": False, "by_hand": b.get("by_hand")})
                    row["results"].update(res.get("results") or {})
                except ClipShiftError as exc:
                    err = {"message": exc.message, "hint": exc.hint}
                    if getattr(exc, "problems", None):
                        err["message"] = M.problem_text(exc.problems[0])  # type: ignore[attr-defined]
                    row["results"][plat] = {"status": "failed", "error": err}
                except Exception as exc:  # noqa: BLE001
                    row["results"][plat] = {"status": "failed", "error": {"message": str(exc) or type(exc).__name__, "hint": None}}
            if sched:
                res = M.start(project, row["clip_id"], {"platforms": [x["platform"] for x in sched],
                                                        "when": sched[0]["when"], "consent": consent,
                                                        "remember": False})
                row["results"].update(res.get("results") or {})
            for x in later:  # "tomorrow" / a picked day: uploads after Google's reset, public at once
                res = M.start(project, row["clip_id"], {"platforms": ["youtube"], "when": "now",
                                                        "youtube_after": x["when"], "remember": False})
                row["results"].update(res.get("results") or {})
            for plat in hand:  # over today's limit: ready to upload by hand now
                from . import manual

                try:
                    m = manual.prepare(project, row["clip_id"], plat)
                    row["results"][plat] = {"status": "manual", "manual": m.get("status")}
                except ClipShiftError as exc:
                    row["results"][plat] = {"status": "failed", "error": {"message": exc.message, "hint": exc.hint}}
            bad = {k: v for k, v in row["results"].items() if v.get("status") == "failed"}
            for k, v in bad.items():  # told per platform on the result screen
                row["left"][k] = {**(v.get("error") or {}), "code": "failed"}
            row["state"] = "failed" if bad and len(bad) == len(row["results"]) else "done"
            if bad:
                row["error"] = next(iter(bad.values())).get("error")
        except ClipShiftError as exc:
            row["state"], row["error"] = "failed", {"message": exc.message, "hint": exc.hint}
        except Exception as exc:  # noqa: BLE001 - one clip never stops the batch
            row["state"], row["error"] = "failed", {"message": str(exc) or type(exc).__name__, "hint": None}
        _save_batch(project, b)
    b["state"], b["finished_at"] = "done", time.time()
    _save_batch(project, b)
    _running.pop(project_id, None)


def _wait_undo(project: Project, batch_id: str) -> dict | None:
    """1.2.79: a batch with an undo window waits until its go_at (or Undo / Share now). Returns the
    batch once it may start (state "running"), or None when it was undone or replaced."""
    while True:
        with _batch_lock:
            b = load_batch(project)
            if not b or b["id"] != batch_id or b.get("state") == "undone":
                return None
            if b.get("state") != "waiting":
                return b
            if time.time() >= float(b.get("go_at") or 0):
                b["state"] = "running"
                _save_batch(project, b)
                return b
        time.sleep(0.1)


def undo_batch(project: Project, batch_id: str | None = None) -> dict:
    """1.2.79: Undo in the share sheet: stops a waiting batch before anything is sent."""
    with _batch_lock:
        b = load_batch(project)
        if not b or (batch_id and b["id"] != batch_id):
            raise ClipShiftError("There is nothing to undo.")
        if b.get("state") == "undone":
            return {"batch": b}
        if b.get("state") != "waiting":
            raise ClipShiftError("Too late to undo: it's already on its way.",
                                   "You can still remove a post on the platform itself.")
        b.update(state="undone", finished_at=time.time(), dismissed=True)
        _save_batch(project, b)
    return {"batch": b}


def go_batch(project: Project, batch_id: str | None = None) -> dict:
    """1.2.79: "Share now" in the share sheet: skip the rest of the undo window."""
    with _batch_lock:
        b = load_batch(project)
        if b and (not batch_id or b["id"] == batch_id) and b.get("state") == "waiting":
            b["go_at"] = time.time()
            _save_batch(project, b)
    return {"batch": batch_view(project)}


def wait_batch(project_id: str, timeout: float = 30.0) -> None:
    """Tests: wait for the batch thread of a project."""
    t = _running.get(project_id)
    if t is not None:
        t.join(timeout)


# ===================================================================== unschedule / retry


def unschedule(project: Project, cids: list[str]) -> dict:
    """Take planned posts off the plan and stop posts that are still being made (the UI waits a
    few seconds with Undo before it calls this, so nothing is undone on the server)."""
    from . import publishing as pub

    A = _app()
    done: list[dict] = []
    errors: list[dict] = []
    for cid in cids[:MAX_CLIPS]:
        posts = M.clip_states(project, cid)
        for p in PLATFORMS:
            st = posts[p]["status"]
            try:
                if p == "youtube" and st in ("scheduled", "preparing", "uploading"):
                    pub.api_cancel(project.id, cid)
                    done.append({"clip_id": cid, "platform": p})
                elif p != "youtube" and st == "scheduled":
                    M.unplan(project, cid, p)
                    done.append({"clip_id": cid, "platform": p})
                elif p != "youtube" and st in ("preparing", "uploading", "ready"):
                    j = M.active_job(project.id, cid, p)
                    if j is not None:
                        A.jobs.cancel(j.id)
                    PF.record(project, cid, p, status="cancelled", publish_at=None, remind_at=None)
                    done.append({"clip_id": cid, "platform": p})
            except ClipShiftError as exc:
                errors.append({"clip_id": cid, "platform": p, "message": exc.message, "hint": exc.hint})
    igpace.forget_cache()
    return {"done": done, "errors": errors}


def retry(project: Project, cids: list[str]) -> dict:
    done, errors = [], []
    for cid in cids[:MAX_CLIPS]:
        posts = M.clip_states(project, cid)
        for p in PLATFORMS:
            if posts[p]["status"] != "failed" or (posts[p].get("error") or {}).get("code") == "check_first":
                continue  # 1.2.119: "look at your account first": only that platform's own Retry posts it again
            try:
                M.retry(project, cid, p)
                done.append({"clip_id": cid, "platform": p})
            except ClipShiftError as exc:
                errors.append({"clip_id": cid, "platform": p, "message": exc.message, "hint": exc.hint})
    return {"done": done, "errors": errors}


# ===================================================================== API


def _project(pid: str) -> Project:
    return _app()._project(pid)


def _cids(body: dict | None) -> list[str]:
    return [str(c) for c in ((body or {}).get("clips") or []) if isinstance(c, str | int)]


@router.get("/api/share/limit")
def api_limit() -> dict:
    return limit_view()


@router.get("/api/share/{project_id}")
def api_board(project_id: str) -> dict:
    return board(_project(project_id))


@router.post("/api/share/{project_id}/plan")
def api_plan(project_id: str, body: dict | None = Body(default=None)) -> dict:
    return plan(_project(project_id), body or {})


@router.post("/api/share/{project_id}/publish")
def api_publish(project_id: str, body: dict | None = Body(default=None)) -> dict:
    return publish(_project(project_id), body or {})


@router.post("/api/share/{project_id}/unschedule")
def api_unschedule(project_id: str, body: dict | None = Body(default=None)) -> dict:
    return unschedule(_project(project_id), _cids(body))


@router.post("/api/share/{project_id}/retry")
def api_retry(project_id: str, body: dict | None = Body(default=None)) -> dict:
    return retry(_project(project_id), _cids(body))


@router.post("/api/share/{project_id}/batch/undo")
def api_undo(project_id: str, body: dict | None = Body(default=None)) -> dict:
    return undo_batch(_project(project_id), (body or {}).get("batch_id"))


@router.post("/api/share/{project_id}/batch/go")
def api_go(project_id: str, body: dict | None = Body(default=None)) -> dict:
    return go_batch(_project(project_id), (body or {}).get("batch_id"))


@router.post("/api/share/{project_id}/batch/dismiss")
def api_dismiss(project_id: str) -> dict:
    project = _project(project_id)
    b = load_batch(project)
    if b and b.get("state") != "running":
        b["dismissed"] = True
        _save_batch(project, b)
    return {"batch": batch_view(project)}
