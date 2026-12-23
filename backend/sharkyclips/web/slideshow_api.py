"""Video from photos API (1.2.72, rebuilt in 1.2.117, for small businesses in 1.2.118), see slideshow.py.

  GET    /api/slideshow                         {rows: the slideshows (newest first), guide: show the first-time help?}
  POST   /api/slideshow                         a new, empty one {title?}
  POST   /api/slideshow/guide                   {hidden: bool} "don't show again"
  GET    /api/slideshow/{id}                    everything the screens show (timeline, pictures, texts, questions, jobs)
  PUT    /api/slideshow/{id}                    {order, sort: "date", kind (null = the one that fits), before / after: photo,
                                                format: tall | wide | both, length (null = by itself), transition (null = by
                                                kind), outro, hook, hook_text, subject, title, texts: {photo: text}, whole:
                                                {photo: bool}, cover, step, pick: a title, own: {title, description, ...}}
  PUT    /api/slideshow/{id}/photos?filename=&modified=&batch=&twice=   one photo (raw body, written to disk as it comes)
  POST   /api/slideshow/{id}/photos/{pid}/remove | restore
  POST   /api/slideshow/{id}/tidy               {yes: bool} take out blurred, dark and double photos?
  POST   /api/slideshow/{id}/many               {how: "all" | "best"} many photos: all of them, or the best 20
  POST   /api/slideshow/{id}/undo | redo
  GET    /api/slideshow/{id}/photos/{pid}/thumb | view    the whole photo, small | its finished frame for the live preview
  GET    /api/slideshow/{id}/text/{key}.png     a text of the video (see-through, the whole frame)
  GET    /api/slideshow/{id}/outro.jpg | card.jpg   the logo's frames on one picture | the closing card of the business
  POST   /api/slideshow/{id}/words              job: look at the photos, write the texts {again: other titles}
  POST   /api/slideshow/{id}/captions           job: a few words on every step
  POST   /api/slideshow/{id}/export             job: make the video (or both)
  GET    /api/slideshow/{id}/video.mp4?shape=
  POST   /api/slideshow/{id}/save               MP4 + a .txt (title, description, hashtags) into Downloads/ClipShift/<title>/
  POST   /api/slideshow/{id}/open-folder        that folder in Explorer / Finder (this PC only)
  POST   /api/slideshow/{id}/phone              {what: photos | video} a QR code for the phone (phonelink.py); GET = how far
                                                it is, DELETE = over
  GET / PUT /api/slideshow-business             name, phone, instagram, city, mark, card; PUT .../logo, GET .../logo.png
"""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from .. import config, easy as E, phonelink, slidebiz as B, slideframes as F, slidekinds, slideshow as S, slidewords as W
from ..errors import ClipShiftError
from ..project import Project, get_project

router = APIRouter()

LOGO_MAX_BYTES = 30 * 1024 * 1024
KINDS = ("slideshow_texts", "slideshow_export")
WAIT_FOR_WORDS_S = 5.0  # the text at the start comes from the photos: the video waits this long for it, then has none


def _app():
    from . import app as appmod  # lazy: app.py imports this module

    return appmod


def _project(pid: str) -> Project:
    if not S.file_url_safe(pid):
        raise HTTPException(404, "No such slideshow")
    try:
        project = get_project(pid)
    except ClipShiftError:
        raise HTTPException(404, "No such slideshow") from None
    if project.id != pid or not S.is_slideshow(project):
        raise HTTPException(404, "No such slideshow")
    return project


def _jobs(project: Project) -> dict:
    A = _app()
    out = {}
    for j in sorted(A.jobs.list(), key=lambda j: j.get("created") or 0):
        if j.get("project_id") == project.id and j.get("kind") in KINDS:
            out["slideshow_captions" if (j.get("params") or {}).get("captions") else j["kind"]] = j  # the newest one of each kind
    return out


def _clip(project: Project, shape: str | None = None) -> dict | None:
    """The finished video of this shape (None = the first one there is)."""
    from . import state

    clips = state.load_clips(project)
    for sh in (shape,) if shape else S.shapes(S.load(project)):
        clip = clips.get(S.CIDS[sh])
        if clip and (project.dir / "clips" / clip["file"]).is_file():
            return clip
    return None


def _phone_sent(project: Project, data: dict) -> str | None:
    """1.2.119: a video of exactly the same photos already went to the phone = Instagram / TikTok are posted from the phone
    by the person: this one never goes there by itself either (the same video never goes out twice)."""
    if data.get("phone_sent"):
        return data["phone_sent"]
    return next((t for o in S.twins(project, data) if (t := S.load(o).get("phone_sent"))), None)


def _share_status(project: Project) -> dict | None:
    try:
        from . import multipost as M, share

        shapes = S.shapes(S.load(project))
        return {sh: share._status(M.clip_states(project, S.CIDS[sh])) for sh in shapes}
    except Exception:  # noqa: BLE001 - extra information only
        return None


_names_lock = threading.Lock()
_names: dict[tuple[str, str], tuple[dict, str, str]] = {}  # (project, key) -> (overlay, language, shape): text/<key>.png


def _texts(project: Project, data: dict, tl: dict, lang: str, shape: str, seats: list[dict]) -> list[dict]:
    out = F.overlays(data, tl, lang, shape, seats)
    with _names_lock:
        if len(_names) > 8000:
            _names.clear()
        for o in out:
            _names[(project.id, o["key"])] = (o, lang, shape)
    return [{k: o[k] for k in ("key", "kind", "text", "start", "end", "fade", "side")} for o in out]


def _frames(project: Project, data: dict, tl: dict, lang: str, shape: str) -> dict:
    """What the live preview needs for one shape."""
    live, warm = S.active(data), S.look_of(data)["warm"]
    seats = S.seats(live, data, shape)
    w, h = S.size(shape)
    vw, vh = F.view_size(shape)
    return {"w": w, "h": h, "overlays": _texts(project, data, tl, lang, shape, seats), "sprite": F.sprite(shape),
            "card": F.card_key(data, lang, shape) if tl["end"] == "card" else None,
            "photos": [{"sig": F.seat_sig(s, vw, vh, warm), "zoom": s["zoom"], "low": s["low"]} for s in seats]}


def view(project: Project) -> dict:
    data = S.complete(project)
    meta = project.load_meta()
    lang = S.language_of(project, data)
    live = S.active(data)
    n = len(live)
    tl = S.timeline_of(data)
    h = S.history(project)
    kind, end = S.kind_of(data), S.end_of(data)
    shapes = S.shapes(data)
    frames = {sh: _frames(project, data, tl, lang, sh) for sh in shapes}
    photos = [{"id": p["id"], "name": p.get("name"), "width": p.get("width"), "height": p.get("height"), "taken_at": p.get("taken_at"),
               "text": p.get("text") or "", "whole": bool(p.get("whole")), "low": frames[shapes[0]]["photos"][i]["low"]}
              for i, p in enumerate(live)]
    poor = S.poor(project, data)
    asked = set(data.get("asked") or [])
    ask = any(x not in asked for ids in poor.values() for x in ids)
    exports = {}
    for sh in shapes:
        clip = _clip(project, sh)
        if clip:
            exports[sh] = {"stamp": clip.get("rendered_at"), "size_bytes": (project.dir / "clips" / clip["file"]).stat().st_size,
                           "duration": clip.get("duration"), "fresh": clip.get("fingerprint") == F.fingerprint(data, lang, sh)}
    pair = S.pair_of(data) if n else (0, 0)
    first = next(iter(exports.values()), None)
    return {
        "id": project.id, "title": meta.get("title") or project.id, "created_at": meta.get("created_at"), "language": lang,
        "settings": {**{k: data.get(k) for k in ("transition", "outro", "hook", "order_mode", "subject", "step", "format")},
                     "style": S.look_of(data)["style"], "xfade": S.look_of(data)["xfade"]},
        "kind": {"value": kind, "own": data.get("kind"), "suggested": slidekinds.guess(data), "sure": bool(data.get("guess"))},
        "before": live[pair[0]]["id"] if n else None, "after": live[pair[1]]["id"] if n else None,
        "hook_text": S.hook_of(data), "photos": photos, "timeline": tl, "shapes": list(shapes), "frames": frames,
        "length": {"total": S.length_of(data), "auto": max(S.auto_length(n, kind, end), S.min_length(n, end)), "own": data.get("length") is not None,
                   "min": S.min_length(n, end), "max": S.max_length(), "per_photo": tl["per_photo"]},
        "limits": {"min_photos": S.MIN_PHOTOS, "max_photos": S.MAX_PHOTOS, "text_max": S.TEXT_MAX, "hook_max": S.HOOK_MAX,
                   "max_bytes": S.MAX_PHOTO_BYTES},
        "tidy": {**poor, "ask": ask},
        "many": {**(m := S.many(data)), "ask": m["ask"] and not ask, "auto": m["auto"] and not ask},
        "transitions": list(S.TRANSITIONS), "undo": len(h["undo"]), "redo": len(h["redo"]),
        "words": {**W.final(project, data), "cover": S.cover_photo(data), "fresh": W.fresh(project, data)},
        "business": B.load(), "exports": exports,
        "export": {**first, "fresh": len(exports) == len(shapes) and all(x["fresh"] for x in exports.values()),
                   "folder": meta.get("saved_folder")} if first else None,
        "share": _share_status(project) if first else None, "jobs": _jobs(project), "phone_sent": _phone_sent(project, data) if first else data.get("phone_sent"),
    }


def row(project: Project) -> dict:
    data = S.load(project)
    meta = project.load_meta()
    live = S.active(data)
    clip = _clip(project)
    title = meta.get("title") or project.id
    if not meta.get("named") and live:  # its name is a date and a time: the title of the video says more
        title = W.final(project, data)["title"]
    return {"id": project.id, "title": title, "created_at": meta.get("created_at"), "photos": len(live),
            "first": live[0]["id"] if live else None, "duration": S.timeline_of(data)["total"] if live else 0.0,
            "exported": bool(clip), "share": (_share_status(project) or {}).get(S.shapes(data)[0]) if clip else None}


# ===================================================================== list + guide


@router.get("/api/slideshow")
def api_list() -> dict:
    rows = [r for r in (row(p) for p in S.list_slideshows()) if r["photos"]]  # (one without a photo is nothing to go on with)
    rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    threading.Thread(target=_warm, name="slideshow-logo", daemon=True).start()
    return {"rows": rows, "guide": not config.get("slideshow_guide_hidden")}


def _warm() -> None:
    """The logo at the end is drawn once per computer: before anybody waits for it."""
    try:
        F.outro_sprite()
        F.outro_frames(S.W, S.H)
    except Exception:  # noqa: BLE001 - it is made later, when it is needed
        pass


@router.post("/api/slideshow/guide")
def api_guide(body: dict | None = Body(default=None)) -> dict:
    config.update(slideshow_guide_hidden=bool((body or {}).get("hidden")))
    return {"guide": not config.get("slideshow_guide_hidden")}


@router.post("/api/slideshow")
def api_create(body: dict | None = Body(default=None)) -> dict:
    return view(S.create(str((body or {}).get("title") or "")))


@router.get("/api/slideshow/{pid}")
def api_view(pid: str) -> dict:
    return view(_project(pid))


# ===================================================================== changes


def _own(data: dict, own: dict) -> None:
    mine = dict(data.get("own") or {})
    for k, limit in (("title", 100), ("description", 4000)):
        if k in own:
            v = own[k]
            text = (" ".join(str(v).split()) if k == "title" else str(v).strip())[:limit] if v is not None else None
            if text is None or (k == "title" and not text):
                mine.pop(k, None)
            else:
                mine[k] = text
    for k in ("hashtags", "tags"):
        if k in own:
            if isinstance(own[k], list):
                mine[k] = [x for x in (" ".join(str(v).lstrip("#").split())[:60] for v in own[k][:30]) if x]
            else:
                mine.pop(k, None)
    data["own"] = mine


@router.put("/api/slideshow/{pid}")
def api_settings(pid: str, body: dict | None = Body(default=None)) -> dict:
    project = _project(pid)
    body = body or {}
    tag = None
    if set(body) == {"texts"} and isinstance(body["texts"], dict) and len(body["texts"]) == 1:
        tag = "text:" + next(iter(body["texts"]))  # the letters of one text are one step for Undo
    elif set(body) == {"hook_text"}:
        tag = "hook"
    with S.edit(project, tag) as data:
        n = len(S.active(data))
        if isinstance(body.get("order"), list):
            S.apply_order(data, [str(x) for x in body["order"]])
        if body.get("sort") == "date":
            S.sort_by_date(data)
        if "kind" in body and body["kind"] in (None, *slidekinds.KINDS):
            data["kind"] = body["kind"]
        for k, i in (("before", 0), ("after", 1)):
            if body.get(k) in {p["id"] for p in S.active(data)}:
                a, b = S.pair_of(data)
                ids = [p["id"] for p in S.active(data)]
                now = [ids[a], ids[b]]
                if now[1 - i] == body[k]:  # the other one of the two: they change places
                    now[1 - i] = now[i]
                now[i] = body[k]
                data["pair"] = now
        if body.get("format") in S.FORMATS:
            data["format"] = body["format"]
        if "transition" in body and body["transition"] in (None, *S.TRANSITIONS):
            data["transition"] = body["transition"]
        for k in ("outro", "hook"):
            if k in body:
                data[k] = bool(body[k])
        if "length" in body:
            data["length"] = None if body["length"] is None else S.clean_length(body["length"], n, S.end_of(data))
        if "hook_text" in body:
            data["hook_text"] = None if body["hook_text"] is None else S.clean_text(body["hook_text"], S.HOOK_MAX)
        if "subject" in body:
            data["subject"] = S.clean_text(body["subject"], 60)
        if body.get("cover") in {p["id"] for p in S.active(data)}:
            data["cover"] = body["cover"]
        if body.get("step") in ("edit", "share"):
            data["step"] = body["step"]
        if isinstance(body.get("pick"), str):  # a tap on a title: it stays, also when other titles come later
            _own(data, {"title": body["pick"]})
        if isinstance(body.get("own"), dict):
            _own(data, body["own"])
        if isinstance(body.get("texts"), dict):
            for p in data["photos"]:
                if p["id"] in body["texts"]:
                    p["text"] = S.clean_text(body["texts"][p["id"]])
        if isinstance(body.get("whole"), dict):
            for p in data["photos"]:
                if p["id"] in body["whole"]:
                    p["whole"] = bool(body["whole"][p["id"]])
    if isinstance(body.get("title"), str) and body["title"].strip():
        meta = project.load_meta()
        meta.update(title=" ".join(body["title"].split())[:80], named=True)
        project.save_meta(meta)
    if {"pick", "own", "cover", "subject"} & set(body):
        S.sync_texts(project)
    return view(project)


async def _receive(request: Request, part: Path, limit: int, message: str, hint: str, code: str) -> None:
    """The upload goes to disk piece by piece: a big file never fills the memory."""
    size = 0
    with open(part, "wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise ClipShiftError(message, hint, code=code)
            await run_in_threadpool(f.write, chunk)


@router.put("/api/slideshow/{pid}/photos")
async def api_add_photo(pid: str, request: Request, filename: str = Query(...), modified: float | None = Query(None),
                        batch: str | None = Query(None), twice: bool = Query(False)) -> dict:
    project = await run_in_threadpool(_project, pid)
    part = S.new_part(project, filename)
    try:
        await _receive(request, part, S.MAX_PHOTO_BYTES, "This photo is too big.", "Use a photo under 200 MB.", "photo_big")
        photo = await run_in_threadpool(S.add_photo, project, filename, part, modified, batch=(batch or "")[:40] or None, twice=twice)
    finally:
        part.unlink(missing_ok=True)  # this upload's own part file
    return {"photo": photo["id"]}


@router.post("/api/slideshow/{pid}/photos/{photo}/remove")
def api_remove(pid: str, photo: str) -> dict:
    project = _project(pid)
    S.remove_photo(project, photo, True)
    return view(project)


@router.post("/api/slideshow/{pid}/photos/{photo}/restore")
def api_restore(pid: str, photo: str) -> dict:
    project = _project(pid)
    S.remove_photo(project, photo, False)
    return view(project)


@router.post("/api/slideshow/{pid}/tidy")
def api_tidy(pid: str, body: dict | None = Body(default=None)) -> dict:
    project = _project(pid)
    S.tidy(project, bool((body or {}).get("yes")))
    return view(project)


@router.post("/api/slideshow/{pid}/many")
def api_many(pid: str, body: dict | None = Body(default=None)) -> dict:
    project = _project(pid)
    S.choose(project, "best" if (body or {}).get("how") == "best" else "all")
    return view(project)


@router.post("/api/slideshow/{pid}/undo")
def api_undo(pid: str) -> dict:
    project = _project(pid)
    S.step_back(project)
    return view(project)


@router.post("/api/slideshow/{pid}/redo")
def api_redo(pid: str) -> dict:
    project = _project(pid)
    S.step_back(project, redo=True)
    return view(project)


# ===================================================================== pictures


def _picture(path: Path, media: str = "image/jpeg", seconds: int = 86400):
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type=media, headers={"Cache-Control": f"private, max-age={seconds}"})


def _shape(v: str) -> str:
    return v if v in S.SHAPES else "tall"


@router.get("/api/slideshow/{pid}/photos/{photo}/{what}")
def api_photo(pid: str, photo: str, what: str, shape: str = "tall"):
    if not S.file_url_safe(photo) or what not in ("thumb", "view"):
        raise HTTPException(404)
    project = _project(pid)
    if what == "thumb":
        return _picture(S.photos_dir(project) / f"{photo}.thumb.jpg")
    data = S.load(project)
    live = S.active(data)
    k = next((i for i, p in enumerate(live) if p["id"] == photo), None)
    if k is None:
        raise HTTPException(404)
    shape = _shape(shape)
    return _picture(F.view_file(project, live[k], S.seats(live, data, shape)[k], shape, S.look_of(data)["warm"]))


@router.get("/api/slideshow/{pid}/text/{key}.png")
def api_text(pid: str, key: str):
    project = _project(pid)
    with _names_lock:
        known = _names.get((project.id, key))
    if known is None:  # the app was started again in between
        data = S.load(project)
        for sh in S.SHAPES:
            _texts(project, data, S.timeline_of(data), S.language_of(project, data), sh, S.seats(S.active(data), data, sh))
        with _names_lock:
            known = _names.get((project.id, key))
    if known is None:
        raise HTTPException(404)
    return _picture(F.overlay_png(project, *known), "image/png")


@router.get("/api/slideshow/{pid}/outro.jpg")
def api_outro(pid: str, shape: str = "tall"):
    _project(pid)
    return _picture(F.outro_sprite(_shape(shape)))


@router.get("/api/slideshow/{pid}/card.jpg")
def api_card(pid: str, shape: str = "tall"):
    project = _project(pid)
    data = S.load(project)
    if not S.active(data):
        raise HTTPException(404)
    return _picture(F.card_file(project, data, S.language_of(project, data), _shape(shape)))


# ===================================================================== the business


@router.get("/api/slideshow-business")
def api_business() -> dict:
    return B.load()


@router.put("/api/slideshow-business")
def api_business_save(body: dict | None = Body(default=None)) -> dict:
    return B.save(body or {})


@router.put("/api/slideshow-business/logo")
async def api_business_logo(request: Request) -> dict:
    B.folder().mkdir(parents=True, exist_ok=True)
    part = B.folder() / f"upload_{time.time_ns()}.part"
    try:
        await _receive(request, part, LOGO_MAX_BYTES, "This picture is too big.", "Use a picture under 30 MB.", "logo_bad")
        return await run_in_threadpool(B.set_logo, part)
    finally:
        part.unlink(missing_ok=True)  # this upload's own part file


@router.get("/api/slideshow-business/logo.png")
def api_business_logo_file():
    path = B.logo_file(B.load())
    if not path:
        raise HTTPException(404)
    return _picture(path, "image/png")


# ===================================================================== the phone


@router.post("/api/slideshow/{pid}/phone")
def api_phone(pid: str, body: dict | None = Body(default=None)) -> dict:
    """The QR code: photos from the phone | the finished video to the phone."""
    project = _project(pid)
    if (body or {}).get("what") != "video":
        return phonelink.start(project, "photos")
    data = S.load(project)
    shape = S.shapes(data)[0]
    clip = _clip(project, shape)
    if not clip:
        raise ClipShiftError("Make the video first.")
    from . import multipost as M

    t = W.final(project, data)
    cand = S.candidate(project, data, float(clip.get("duration") or 0), shape)
    try:
        text = M.social_caption(project, cand, "reels")
    except Exception:  # noqa: BLE001 - the plain texts then
        text = E.post_text("", t["description"], [h.lstrip("#") for h in t["hashtags"]], "")
    live = S.active(data)
    k = S.cover_photo(data)
    cover = F.view_file(project, live[k], S.seats(live, data, shape)[k], shape, S.look_of(data)["warm"]) if live else None
    return phonelink.start(project, "video", {"video": project.dir / "clips" / clip["file"], "cover": cover, "text": text.strip(),
                                              "name": E.safe_name(t["title"], 60) + ".mp4"})


@router.get("/api/slideshow/{pid}/phone")
def api_phone_status(pid: str) -> dict:
    return phonelink.status(_project(pid))


@router.delete("/api/slideshow/{pid}/phone")
def api_phone_stop(pid: str) -> dict:
    return phonelink.stop(_project(pid))


# ===================================================================== the words


@router.post("/api/slideshow/{pid}/words")
def api_words(pid: str, body: dict | None = Body(default=None)) -> dict:
    """Start looking at the photos (nothing to do: no job). {again}: other titles, at once when some are left."""
    project = _project(pid)
    data = S.load(project)
    again = bool((body or {}).get("again"))
    if not S.active(data):
        raise ClipShiftError("Add at least one photo.", code="no_photos")
    fresh = W.fresh(project, data)
    if again and fresh and W.more_titles(project):
        S.sync_texts(project)
        return {"job": None, "view": view(project)}
    if fresh and not again:
        return {"job": None, "view": view(project)}
    if config.get("llm_enabled") is False:
        return {"job": None, "view": view(project)}
    A = _app()
    from .. import gpugate
    from . import jobs as J

    def run(job):
        project = get_project(pid)

        def prog(stage: str, frac: float | None) -> None:
            if getattr(job, "cancel_requested", False):
                from ..governor import JobCancelled

                raise JobCancelled()
            A.jobs.update(job, stage=stage, progress=frac)

        try:
            out = W.write(project, again=again, on_stage=prog)
            S.sync_texts(project)
            return {"titles": len(out["titles"])}
        except ClipShiftError as exc:  # no AI, no internet, a tired model: the plain texts are there, nothing is wrong
            return {"titles": 0, "reason": exc.message}
        finally:
            gpugate.done(job)

    with J.explicit():
        job = A.jobs.submit("slideshow_texts", "net", project.id, {"again": again}, run, key=f"slideshow_texts:{project.id}")
    return {"job": job.to_dict(), "view": view(project)}


@router.post("/api/slideshow/{pid}/captions")
def api_captions(pid: str) -> dict:
    """ "Write the steps for me"."""
    project = _project(pid)
    if not S.active(S.load(project)):
        raise ClipShiftError("Add at least one photo.", code="no_photos")
    if config.get("llm_enabled") is False:
        raise ClipShiftError("The free AI on this computer isn't set up.", code="no_ai")
    A = _app()
    from .. import gpugate
    from . import jobs as J

    def run(job):
        def prog(stage: str, frac: float | None) -> None:
            if getattr(job, "cancel_requested", False):
                from ..governor import JobCancelled

                raise JobCancelled()
            A.jobs.update(job, stage=stage, progress=frac)

        try:
            return {"written": W.captions(get_project(pid), prog)}
        finally:
            gpugate.done(job)

    with J.explicit():
        return A.jobs.submit("slideshow_texts", "net", project.id, {"captions": True}, run, key=f"slideshow_captions:{project.id}").to_dict()


# ===================================================================== the video


def _hook_open(data: dict) -> bool:
    """The text at the start is still to be written (not off, not the user's own, not in a video already)."""
    return bool(data.get("hook")) and data.get("hook_text") is None and (data.get("hook_kept") or {}).get("for") != S.hook_key(data)


@router.post("/api/slideshow/{pid}/export")
def api_export(pid: str) -> dict:
    project = _project(pid)
    A = _app()
    from . import jobs as J

    with S.lock(project):
        data = S.load(project)
        live = S.active(data)
        if live and data.get("kind") is None:  # what was seen is what is made, whatever the AI says later
            data["kind"] = S.kind_of(data)
            S.save(project, data)
    if not live:
        raise ClipShiftError("Add at least one photo.", code="no_photos")

    def words_running() -> bool:
        return any(j.get("project_id") == pid and j.get("kind") == "slideshow_texts" and not (j.get("params") or {}).get("captions") and j.get("status") in ("queued", "running")
                   and j.get("stage") != "slideshow_model" for j in A.jobs.list())

    def run(job):
        project = get_project(pid)
        from ..governor import JobCancelled

        def prog(stage: str, frac: float) -> None:
            A.jobs.update(job, stage=stage, progress=frac)

        end = time.monotonic() + WAIT_FOR_WORDS_S
        while _hook_open(S.load(project)) and words_running() and time.monotonic() < end:
            if getattr(job, "cancel_requested", False):
                raise JobCancelled()
            A.jobs.update(job, stage="slideshow_looking", progress=None)
            time.sleep(0.3)
        S.keep_hook(project)
        data = S.load(project)
        lang, shapes, out = S.language_of(project, data), S.shapes(data), {}
        for k, shape in enumerate(shapes):
            clip = _clip(project, shape)
            if clip and clip.get("fingerprint") == F.fingerprint(data, lang, shape):  # this one is ready
                out[shape] = {**clip, "photos": len(S.active(data)), "seconds": 0.0, "size_bytes": 0}
                continue
            out[shape] = F.render(project, project.dir / "clips" / S.FILES[shape], shape=shape,
                                  on_progress=lambda stage, f, k=k: prog(stage, (k + f) / len(shapes)))
        S.write_clips(project, out)
        return {**{k: next(iter(out.values())).get(k) for k in ("duration", "encoder")}, "seconds": round(sum(x["seconds"] for x in out.values()), 1),
                "size_bytes": sum(x["size_bytes"] for x in out.values())}

    with J.explicit():  # asked for by the user: a cancelled one may start again
        return A.jobs.submit("slideshow_export", "share", pid, {"photos": len(live)}, run,
                             key=f"slideshow_export:{pid}").to_dict()


@router.get("/api/slideshow/{pid}/video.mp4")
def api_video(pid: str, shape: str = ""):
    project = _project(pid)
    clip = _clip(project, shape if shape in S.SHAPES else None)
    if not clip:
        raise HTTPException(404)
    return FileResponse(project.dir / "clips" / clip["file"], media_type="video/mp4", headers={"Cache-Control": "no-store"})


def _folder(project: Project) -> Path:
    return E.downloads_root() / E.safe_name(project.load_meta().get("title") or project.id, 80)


def save_copy(project: Project) -> dict:
    """The MP4 + a .txt with the title, description and hashtags, in Downloads/ClipShift/<title>/."""
    clip = _clip(project)
    if not clip:
        raise ClipShiftError("Make the video first.")
    from ..edit import brand
    from ..project import replace_retry

    data = S.load(project)
    t = W.final(project, data)
    folder = _folder(project)
    folder.mkdir(parents=True, exist_ok=True)
    stem = E.safe_name(t["title"], 60)
    mp4 = folder / f"{stem}.mp4"
    shapes = [sh for sh in S.shapes(data) if _clip(project, sh)]
    files = []
    for sh in shapes:
        to = mp4 if sh == shapes[0] else mp4.with_name(f"{stem} (16x9).mp4")
        tmp = to.with_name(to.name + ".part")
        shutil.copyfile(project.dir / "clips" / _clip(project, sh)["file"], tmp)
        replace_retry(tmp, to)
        files.append(to.name)
    txt = folder / f"{stem}.txt"
    txt.write_text(E.post_text(t["title"], t["description"], [h.lstrip("#") for h in t["hashtags"]],
                               brand.socials_block(t["language"])), encoding="utf-8")
    meta = project.load_meta()
    meta["saved_folder"] = str(folder)
    project.save_meta(meta)
    return {"folder": str(folder), "files": [*files, txt.name]}


@router.post("/api/slideshow/{pid}/save")
def api_save(pid: str) -> dict:
    return save_copy(_project(pid))


@router.post("/api/slideshow/{pid}/open-folder")
def api_open_folder(pid: str, request: Request) -> dict:
    project = _project(pid)
    folder = _folder(project)
    if not folder.is_dir():
        folder = Path(save_copy(project)["folder"])
    opened = E.open_folder(folder) if _app()._is_local(request) else False
    return {"folder": str(folder), "opened": opened}
