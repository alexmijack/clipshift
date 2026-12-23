"""1.2.119: a post through the user's own Zernio / Upload-Post key (services.py), inside multipost's post job.

Every step is written down in the post's record ("service") before the next one starts, so a restart goes on
where it was and the same video never goes out twice:

  account, text, options   what is sent (fixed with the first try)
  video {url, sign, at}    the finished upload: never sent again (the service keeps it for 7 days)
  idem                     one number for this post; sending it again gives the same post, never a second one
  sent                     the post may be out there: from now on it is only followed, never made by hand
  post                     its number at the service

What can't go this way goes the helped way by itself (video, cover and text ready, the last step is yours), and
the result screen says why in plain words (`service_note`). That only happens when it is certain that nothing is out.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Body, Request

from .. import platforms as PF, services as SV, shortsfmt
from ..errors import ClipShiftError
from ..project import Project
from .jobs import Job, JobCancelled

log = logging.getLogger("sharkyclips")

router = APIRouter()

POLL_S = 4.0
WAIT_S = 480  # this long inside the job; after that the publish loop asks again
LINK_WAIT_S = 45  # TikTok tells the address of a post a little later
GIVE_UP_S = 20 * 3600  # an answer that never came (the services remember a number for 24 hours)
KEEP_VIDEO_S = 6 * 86400
RESEND_MAX = 3


def _m():
    from . import multipost

    return multipost


def _put(project: Project, cid: str, platform: str, s: dict, **more) -> dict:
    """The steps so far, on disk."""
    return PF.record(project, cid, platform, service=dict(s), **more)


def _clean(s: dict) -> dict:
    """The steps of a try that is certainly over: only the finished upload is kept."""
    return {k: s[k] for k in ("name", "video") if k in s}


def in_flight(rec: dict) -> bool:
    """The post may be out there: it is followed, never started again."""
    return bool((rec.get("service") or {}).get("sent")) and rec.get("status") != "published"


Video = Path | Callable[[], Path]


def _path(file: Video) -> Path:
    return file if isinstance(file, Path) else file()


def run(project: Project, cid: str, platform: str, file: Video, rec: dict, job: Job | None) -> dict:
    """`file` may be a function: a post that is out there already is followed without making the video again."""
    M = _m()
    s = dict(rec.get("service") or {})
    s["name"] = SV.OF[platform]
    try:
        if not s.get("sent"):
            s = _prepare(project, cid, platform, _path(file), rec, s, job)
        return _follow(project, cid, platform, file, rec, s, job)
    except JobCancelled:
        s = dict(M._rec(project, cid, platform).get("service") or {})
        back = bool(s.get("post")) and s.get("name") == "zernio" and _waits(s["post"], platform) and \
            SV.z_take_back(s["post"])
        # sent and too late to stop it: it stays "sent", so it is followed and never sent a second time
        _put(project, cid, platform, s if s.get("sent") and not back else _clean(s))
        raise
    except SV.ServiceError as exc:
        s = dict(M._rec(project, cid, platform).get("service") or s)
        if exc.code == "check_first":
            return _check_first(project, cid, platform, exc.detail)
        if not exc.sure and s.get("sent"):
            return _later(project, cid, platform, s)
        SV.note_problem(platform, exc.code)
        return by_hand(project, cid, platform, file, _clean(s), exc.code, job)


def _waits(post: str, platform: str) -> bool:
    """1.2.121: a cancel takes a post back only while it certainly waits at Zernio (held for later), never
    while it may be on its way to the platform (deleting it then could still leave it out there)."""
    try:
        return SV.z_state(post, platform)["state"] == "held"
    except Exception:  # noqa: BLE001 - no answer: it is followed, never deleted blind
        return False


def _check_first(project: Project, cid: str, platform: str, detail: str | None = None) -> dict:
    """Nobody can tell whether it is out: the user looks, SharkyClips never posts it again by itself."""
    e = SV.ServiceError("check_first", detail)
    PF.record(project, cid, platform, status="failed", next_try_at=None,
              error={"message": e.message, "hint": e.hint, "code": "check_first", "kind": "fatal", "detail": e.detail})
    return {"status": "failed"}


def _later(project: Project, cid: str, platform: str, s: dict, code: str | None = None) -> dict:
    """No clear answer yet: the publish loop asks again. `code`: the key doesn't work any more, Settings says so."""
    if code:
        SV.note_problem(platform, code)
    if time.time() - float(s.get("sent") or 0) > GIVE_UP_S:
        return _check_first(project, cid, platform)
    PF.record(project, cid, platform, status="processing", checked_at=time.time(), error=None)
    return {"status": "processing"}


def by_hand(project: Project, cid: str, platform: str, file: Video, s: dict, code: str, job: Job | None) -> dict:
    """The same post the helped way, with the reason for the result screen."""
    M = _m()
    _put(project, cid, platform, s)  # this try is over for certain, whatever happens to the file below
    file = _path(file)
    mode = PF.hand_mode(platform)
    if mode == "api":  # its own connection: that way has its own steps and its own error texts
        mode = "semi"
    name = SV.SERVICES[s.get("name") or SV.OF[platform]]["name"]
    rec = _put(project, cid, platform, s, mode=mode, status="preparing", error=None, next_try_at=None,
               service_note={"code": code, "service": name, "at": time.time()})
    print(f"  {M.NAMES[platform]}: {name} couldn't share this clip ({code}), going on the helped way")
    if mode == "assist":
        from . import assist_api

        dest, folder = M._hand_file(project, cid, platform, file, rec)
        rec = PF.record(project, cid, platform, file=str(dest), folder=str(folder))
        return assist_api.run(project, cid, platform, dest, folder, rec, job)
    if mode == "browser":
        rec = PF.record(project, cid, platform, remote=False, native=None, submitted_at=None, verify_tries=0)
        return M._run_browser(project, cid, file, rec, job)
    return M._run_semi(project, cid, platform, file, rec)


# ===================================================================== before the post


def _stage(job: Job | None, stage: str, progress: float | None) -> None:
    if job is not None:
        _m()._app().jobs.update(job, stage=stage, progress=progress)


def _cover(project: Project, cid: str) -> Path | None:
    """The cover picture SharkyClips shows for this clip (none: the platform takes the clip's best second)."""
    from .. import slideshow
    from . import state

    try:
        A = _m()._app()
        small = project.cache_dir / "thumbnails" / f"{cid}.jpg"
        if project.load_meta().get("kind") == "slideshow":
            return small if slideshow.is_wide(project, cid) and small.is_file() else None
        cand = state.effective_cand(A._cand(project, cid), state.load_review(project))
        img = Path(A._thumbnail_file(project, cid, cand, "cover"))
        return img if img.is_file() and img.suffix.lower() in (".jpg", ".jpeg") and img.stat().st_size <= SV.COVER_MAX else None
    except Exception:  # noqa: BLE001 - a cover is extra: the post never waits for it
        return None


def _cover_words(project: Project, cid: str) -> str | None:
    from . import state
    from .share import cover_words

    try:
        if project.load_meta().get("kind") == "slideshow":
            return None  # its cover is a photo without words
        return cover_words(project, state.effective_cand(_m()._app()._cand(project, cid), state.load_review(project)))
    except Exception:  # noqa: BLE001 - only a note
        return None


def _prepare(project: Project, cid: str, platform: str, file: Path, rec: dict, s: dict, job: Job | None) -> dict:
    """Account, limits, file, cover: everything up to the moment of posting."""
    M = _m()
    acc = SV.account(platform)
    if not SV.ready(platform) or not acc:
        raise SV.ServiceError("no_account")
    s.update(account=acc["id"], handle=acc["name"])
    zernio = s["name"] == "zernio"
    _stage(job, "uploading", 0.0)
    for n in range(3):  # a short hiccup is no reason to give up
        try:
            rules = SV.z_rules(platform, acc["id"]) if zernio else SV.u_room()
            break
        except SV.ServiceError as exc:
            if not exc.transient or n == 2:
                raise
            M._wait(job, min(10.0, exc.retry_after or POLL_S * (n + 1)))
    if rules and float(shortsfmt.probe(file).get("duration") or 0) > rules["max_s"] + 0.5:
        raise SV.ServiceError("too_long")
    send = shortsfmt.shrink(file, SV.MAX_BYTES[platform], project.cache_dir / "shortsfix",
                            lambda f: _stage(job, "exporting", f), lambda: M._check_cancel(job))
    if send is None:
        raise SV.ServiceError("too_big")
    cover = _cover(project, cid)
    s["cover_words"] = _cover_words(project, cid) if cover else None  # what the cover says (the title right now)
    s["idem"] = str(uuid.uuid4())
    if not zernio:
        s.update(file=str(send), cover=str(cover) if cover else None)
        _put(project, cid, platform, s)
        return s

    st = send.stat()
    sign = f"{send.name}-{st.st_size}-{int(st.st_mtime)}"
    v = s.get("video") or {}
    if v.get("sign") != sign or time.time() - float(v.get("at") or 0) > KEEP_VIDEO_S:
        _stage(job, "uploading", 0.0)
        url = SV.z_upload(send, "video/mp4", lambda f: _stage(job, "uploading", 0.9 * f), lambda: M._check_cancel(job),
                          wait=lambda x: M._wait(job, x))
        s["video"] = {"url": url, "sign": sign, "at": time.time()}
        _put(project, cid, platform, s)
    cover_url = None
    if cover:
        try:
            cover_url = SV.z_upload(cover, "image/jpeg", None, lambda: M._check_cancel(job), tries=1)
        except SV.ServiceError:
            pass  # the clip's best second instead
    s["options"] = SV.z_options(platform, cover_url=cover_url, cover_ms=rec.get("cover_ms"), ai=bool(rec.get("ai_label")),
                                settings=rec.get("settings"), rules=rules, consent=bool(rec.get("consent_at")))
    s["text"] = rec.get("caption") or ""
    M._check_cancel(job)
    _put(project, cid, platform, s)
    return s


# ===================================================================== the post itself, and what became of it


def _send(project: Project, cid: str, platform: str, file: Video, rec: dict, s: dict, job: Job | None, again: bool) -> None:
    """Posts with the number written down before; `again`: the first answer was lost, so it may be there already."""
    M = _m()
    if s["name"] == "zernio":  # the same number gives the same post
        s["post"] = SV.z_post(platform, s["account"], s["text"], s["video"]["url"], s["options"], s["idem"])
    else:
        if not again or SV.u_state(s["idem"])["state"] == "missing":
            s["tries"] = int(s.get("tries") or 0) + 1
            _put(project, cid, platform, s)
            if s["tries"] > RESEND_MAX:
                raise SV.ServiceError("check_first")  # taken every time, but never seen again: nobody can tell
            kept, cover = Path(s.get("file") or ""), s.get("cover")
            SV.u_post(s["account"], kept if kept.is_file() else _path(file), rec.get("caption") or "", Path(cover) if cover else None,
                      bool(rec.get("ai_label")), s["idem"], lambda f: _stage(job, "uploading", 0.9 * f),
                      lambda: M._check_cancel(job))
        s["post"] = s["idem"]
    _put(project, cid, platform, s)


def _follow(project: Project, cid: str, platform: str, file: Video, rec: dict, s: dict, job: Job | None) -> dict:
    M = _m()
    zernio, again, end = s["name"] == "zernio", bool(s.get("sent")), time.time() + WAIT_S
    if not again:  # written down BEFORE it goes out
        s["sent"] = time.time()
        _put(project, cid, platform, s, privacy="public")
    fails, unsure, link_by = 0, again, None
    while True:
        if again and not s.get("post") and time.time() - float(s["sent"]) > GIVE_UP_S:
            return _check_first(project, cid, platform)  # the service has forgotten the number: never sent again
        try:
            if not s.get("post"):
                _send(project, cid, platform, file, rec, s, job, again)
            _stage(job, "processing", 0.95)
            st = SV.z_state(s["post"], platform) if zernio else SV.u_state(s["post"])
            fails = 0
        except SV.ServiceError as exc:
            again, fails, unsure = True, fails + 1, unsure or not exc.sure
            if not s.get("post") and exc.sure and not unsure and (not exc.transient or fails >= RESEND_MAX):
                raise  # a clear "no", and no earlier try whose answer got lost: nothing is out
            if not s.get("post") and exc.sure and not exc.transient:
                if exc.code in ("bad_key", "payment", "down", "offline", "reconnect", "no_account"):  # it says nothing about the earlier try
                    return _later(project, cid, platform, s, exc.code)
                # 1.2.121: an earlier answer was lost, so it may be out: the user looks, never the helped way too
                return _check_first(project, cid, platform, exc.detail)
            if exc.code == "bad_key" or fails > 8 or time.time() > end:
                return _later(project, cid, platform, s, exc.code)
            M._wait(job, min(30.0, exc.retry_after or POLL_S * fails))
            continue
        if st["state"] == "out":
            if zernio and "cover_check" not in s:  # 1.2.120: Zernio's own answer says if our cover is on the post
                s["cover_check"] = SV.cover_check(s.get("options"), st.get("options"))
                _put(project, cid, platform, s)
                if s["cover_check"] in ("missing", "unknown"):
                    log.warning("%s: Zernio post %s: cover %s (sent %s)", platform, s.get("post"), s["cover_check"],
                                "a picture" if (s.get("options") or {}).get("thumbnailUrl") else "a frame")
            if st["url"] is None and zernio and platform == "tiktok":
                link_by = link_by or time.time() + LINK_WAIT_S
                if time.time() < link_by:
                    M._wait(job, POLL_S)
                    continue
            return _done(project, cid, platform, s, st["url"])
        if st["state"] == "failed":
            if st["code"] == "check_first":  # it may still show up: never a second one by itself
                return _check_first(project, cid, platform, st["detail"])
            _over(project, cid, platform, s)
            raise SV.ServiceError(st["code"], st["detail"])
        if st["state"] == "held":  # it would go out tomorrow: taken back there, shared now with your help
            if not SV.z_take_back(s["post"]):
                return _later(project, cid, platform, s)
            _over(project, cid, platform, s)
            raise SV.ServiceError(st["code"])
        if st["state"] == "missing":  # asked too early, or it never arrived: looked up again, then sent again
            if fails_missing(s) > 5:
                s.pop("post", None)
                s["missed"], again = 0, True
            _put(project, cid, platform, s)
        if time.time() > end:
            return _later(project, cid, platform, s)
        M._wait(job, POLL_S)


def fails_missing(s: dict) -> int:
    s["missed"] = int(s.get("missed") or 0) + 1
    return s["missed"]


def _over(project: Project, cid: str, platform: str, s: dict) -> None:
    """This try is certainly over: from here on the clip may go another way."""
    s.pop("sent", None)
    _put(project, cid, platform, s)


def _home(platform: str, handle: str | None) -> str | None:
    h = str(handle or "").lstrip("@")
    if not h or platform == "facebook" or " " in h:
        return None
    return f"https://www.tiktok.com/@{h}" if platform == "tiktok" else f"https://www.instagram.com/{h}/"


def _done(project: Project, cid: str, platform: str, s: dict, url: str | None) -> dict:
    M = _m()
    s = {k: v for k, v in s.items() if k not in ("options", "file", "cover", "text", "missed", "tries")}
    s["link"] = bool(url)  # False: the account's page for now, the publish loop fetches the real address
    out = _put(project, cid, platform, s, status="published", url=url or _home(platform, s.get("handle")), error=None,
               handle=s.get("handle"), posted_at=M._iso(M._now()), next_try_at=None, checked_at=time.time())
    return {"status": "published", "url": out.get("url")}


def find_link(project: Project, cid: str, platform: str, rec: dict) -> bool:
    """TikTok's own address of a post that went out (asked a few times, five minutes apart)."""
    s = dict(rec.get("service") or {})
    if rec.get("status") != "published" or s.get("name") != "zernio" or s.get("link") is not False or not s.get("post") \
            or time.time() - float(rec.get("checked_at") or 0) < 300 or int(s.get("asked") or 0) >= 8:
        return False
    s["asked"] = int(s.get("asked") or 0) + 1
    try:
        url = SV.z_state(s["post"], platform)["url"]
    except ClipShiftError:
        url = None
    s["link"] = bool(url)
    _put(project, cid, platform, s, checked_at=time.time(), **({"url": url} if url else {}))
    if url:
        from .. import history

        history.note_post(project, cid, platform, url=url)
    return bool(url)


# ===================================================================== routes (Settings > Accounts)


def _local(request: Request) -> None:
    if not _m()._app()._is_local(request):
        raise ClipShiftError("Connect the account on the computer running SharkyClips.")


@router.get("/api/services")
def api_services() -> dict:
    return {s: SV.view(s) for s in SV.SERVICES}


@router.post("/api/services/{service}/check")
def api_check(service: str, request: Request, body: dict | None = Body(default=None)) -> dict:
    """"Try the connection": with a key (a new one) or without (the kept one)."""
    _local(request)
    if service not in SV.SERVICES:
        raise ClipShiftError("Unknown service.")
    key = (body or {}).get("key")
    return SV.check(service, str(key) if key is not None else None)


@router.post("/api/services/{service}/pick")
def api_pick(service: str, request: Request, body: dict = Body()) -> dict:
    _local(request)
    return SV.pick(service, str(body.get("platform") or ""), str(body.get("account") or ""))


@router.delete("/api/services/{service}")
def api_forget(service: str, request: Request) -> dict:
    _local(request)
    SV.forget(service)
    return SV.view(service)
