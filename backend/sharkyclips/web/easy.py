"""Easy mode API (1.2.16): drop a video -> the best clips, rendered with smart defaults ->
one click to YouTube or to the Downloads folder. Pro mode keeps every screen it had.

Everything here drives the jobs Pro mode uses (render, upload, the publish plan); the only
new state is <project>/easy.json (easy.py). Included by app.py (before its /api 404).
"""

from __future__ import annotations

import shutil
import threading
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, Request

from .. import config, easy as E, publishing as P, shaping, shortsfmt
from ..errors import ClipShiftError
from ..project import MODES, Project, write_json_atomic
from . import state
from .jobs import ACTIVE, Job, automatic

router = APIRouter()
# Jobs that belong to "finding the clips" (the grid renders once they are all done)
PIPE = {"import", "transcribe", "highlights", "facecam", "voices", "proofread", "analyze", "proxy", "swearscan",
        "shape"}


def _app():
    from . import app as appmod  # lazy: app.py imports this module

    return appmod


# ===================================================================== clips of a project


def _hl(project: Project) -> dict:
    return state.load_highlights(project) or {}


def ranked(project: Project, hl: dict | None = None, review: dict | None = None) -> list[dict]:
    """Candidates, best first (the AI's viral score, else the highlight rank); discarded ones out."""
    hl = hl if hl is not None else _hl(project)
    review = review if review is not None else state.load_review(project, hl)
    rejected = set(review.get("rejected") or [])
    out = [c for c in hl.get("candidates", []) if c["id"] not in rejected]
    # 1.2.34 Easy 2.0: the creator's taste (👍 / 👎 + real views) moves clips that aren't
    # rendered or voted yet (a clip already on the grid never jumps away)
    fixed: set[str] = set()
    tm = None
    if E.load(project)["v2"]:
        from .. import taste

        tm = taste.model()
        if tm["votes"] >= taste.MIN_VOTES:
            fixed = set(state.load_clips(project)) | set(taste.votes_for(project.id))
        else:
            tm = None
    mode = hl.get("mode") or "gaming"

    def key(c):  # the clips you marked live and the ones you made by hand (1.2.82, newest first) come first
        s = (c.get("publish") or {}).get("viral_score")
        if tm is not None and c["id"] not in fixed:
            from .. import taste

            s = taste.adjust(s, taste.taste(c, mode, tm))
        if c.get("manual"):
            return (False, 0.0, -float(c["rank"]))
        return (not c.get("marked"), -(s if s is not None else -1), c["rank"])

    return sorted(out, key=key)


def _top(project: Project, data: dict, hl: dict | None = None, review: dict | None = None) -> list[dict]:
    return ranked(project, hl, review)[: data["shown"]]


_style_cache: dict = {"at": 0.0, "style": "statement"}


def _hook_style() -> str:
    if time.time() - _style_cache["at"] > 600:
        _style_cache.update(at=time.time(), style=E.hook_style())
    return _style_cache["style"]


def _music_ok() -> bool:
    try:
        from ..edit import music

        return bool(music.library())
    except Exception:  # noqa: BLE001
        return False


def _lang(project: Project) -> str | None:
    try:

        return project.load_transcript().get("language") if project.transcript_path.is_file() else None
    except Exception:  # noqa: BLE001
        return None


def wanted(project: Project, cand: dict, data: dict, review: dict, style: str, music_ok: bool,
           lang: str | None) -> tuple[dict, str]:
    """(render options, hook text) Easy mode wants for this clip."""
    prefs = E.clip_prefs(data, cand["id"])
    opts, hk = E.render_options(prefs, style, music_ok, E.fx_options(data))
    opts.update(E.bleep_options(E.bleep_on(data, cand["id"])))  # 1.2.122: clip > video > on
    if data.get("v2"):  # Easy 2.0: pacing, the hook check, the banner, the Shorts safe zone
        from .. import hooks

        mode = project.load_meta().get("mode") or "gaming"
        sh = dict(shape_of(data, cand["id"]) or {})
        if E.v2_settings()["banner"] and prefs.get("banner") is None:  # follows new titles by itself
            sh["banner"] = hooks.banner_text(cand, (cand.get("publish") or {}).get("language") or lang)
        opts.update(E.v2_options(mode, sh, prefs, facecam=bool(review.get("facecam"))))
    from .. import question

    opts["question"] = question.text_for(project, cand["id"], prefs)
    if hk == "question":
        from .. import hookscore

        return opts, hookscore.question_text(cand, lang)
    return opts, review["hooks"].get(cand["id"], "")


def _render_jobs(project_id: str) -> dict[str, Job]:
    """Latest render job per clip of this project."""
    out: dict[str, Job] = {}
    for j in sorted(_app().jobs.for_project(project_id), key=lambda j: j.created):
        if j.kind == "render":
            out[j.params.get("clip_id")] = j
    return out


def pipeline_busy(project_id: str) -> bool:
    return any(j.kind in PIPE and j.status in ACTIVE for j in _app().jobs.for_project(project_id))


# ===================================================================== Easy 2.0: shaping


def shape_of(data: dict, cid: str) -> dict | None:
    return (data["clips"].get(cid) or {}).get("shape")


def apply_shapes(project: Project, clip_ids: list[str], on_progress=None) -> dict:
    """Context guard + length target (+ the hook check) for these clips: the trim goes into
    review.json (unless the user trimmed the clip), the reasons into easy.json."""
    hl = _hl(project)
    by = {c["id"]: c for c in hl.get("candidates") or []}
    mode = hl.get("mode") or project.load_meta().get("mode") or "gaming"
    data = E.load(project)
    review = state.load_review(project, hl)
    edits = dict(review["edits"])
    changed, shapes = 0, {}
    for k, cid in enumerate(clip_ids):
        cand = by.get(cid)
        if cand is None:
            continue
        old = shape_of(data, cid)
        auto = shaping.is_auto_trim(edits.get(cid), old, cand)
        try:
            info = shaping.shape_clip(project, cand, hl, mode)
        except Exception as exc:  # noqa: BLE001 - a clip that can't be shaped keeps its found cut
            info = {"v": shaping.SHAPE_VERSION, "base": shaping.base_of(cand), "start": cand["start"],
                    "end": cand["end"], "why": [], "target": shaping.target(mode, cand), "error": str(exc)[:200]}
        try:
            from .. import hooks as hookmod

            s, e = (info["start"], info["end"]) if auto else (state.effective_cand(cand, review)["start"],
                                                               state.effective_cand(cand, review)["end"])
            info.update(hookmod.check(project, cand, s, e, review, info, move=auto))
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001 - the hook check is a bonus
            info["hook_error"] = str(exc)[:200]
        if auto:
            ne = shaping.edit_for(cand, info["start"], info["end"], edits.get(cid))
            if state.clean_edit(ne) != state.clean_edit(edits.get(cid)):
                changed += 1
            edits[cid] = ne
        shapes[cid] = info
        if on_progress:
            on_progress((k + 1) / max(1, len(clip_ids)))
    if changed:
        state.save_review(project, {"edits": edits})
    with E._lock:
        data = E.load(project)
        for cid, info in shapes.items():
            data["clips"][cid] = {**(data["clips"].get(cid) or {}), "shape": info}
        E.save(project, clips=data["clips"])
    return {"shaped": len(shapes), "trimmed": changed}


def submit_shape(project_id: str, clip_ids: list[str]) -> Job:
    A = _app()

    def run(job: Job):
        project = A.get_project(project_id)
        A.jobs.update(job, stage="shaping", progress=0.0)
        return apply_shapes(project, clip_ids, lambda f: A.jobs.update(job, progress=f))

    with automatic():
        return A.jobs.submit("shape", "io", project_id, {"clip_ids": clip_ids}, run, key=f"shape:{project_id}")


def ensure_renders(project: Project, auto: bool = True, only: str | None = None,
                   explicit: bool = False, keep_existing: bool = False, front: bool = False) -> list[str]:
    """Queue a 9:16 render for every clip on the grid that isn't rendered with the Easy settings.
    auto=True (after a job ended) leaves clips whose last render failed alone (no retry loop).
    A clip whose render the user cancelled stays as it is (1.2.24) unless explicit=True (the
    user pressed Try again / edited that clip).
    keep_existing (polish-1): a clip that already has a video is never made again just because it is
    "outdated" (an update changed a default, the swear list changed...): opening an old project
    showed "Preparing clips" and re-made every clip. Sharing makes it fresh when needed (clip_step)."""
    if not explicit:
        with automatic():
            return _ensure_renders(project, auto, only, False, keep_existing, front)
    return _ensure_renders(project, auto, only, True, False, front)


def is_shared(project: Project, cid: str) -> bool:
    """1.2.87: the clip is out (or on its way) somewhere: uploaded to YouTube, posted / planned /
    being posted on any platform, or posted by hand. Its video file is then never re-made by itself."""
    if state.load_uploads(project).get(cid):
        return True
    if P.get(P.key_of(project.id, cid)):
        return True  # on the YouTube plan (scheduled / preparing / uploading)
    try:
        from . import multipost as M

        sts = M.clip_states(project, cid)
        return any((sts.get(p) or {}).get("status") not in (None, "idle", "failed", "cancelled") for p in M.PLATFORMS)
    except Exception:  # noqa: BLE001 - can't tell: treat it as shared (never re-made by itself)
        return True


def has_video(project: Project, clip: dict | None) -> bool:
    return bool(clip and clip.get("file") and (project.dir / "clips" / clip["file"]).is_file())


def _same_cut(project: Project, clip: dict | None, cand: dict, review: dict) -> bool:
    """The clip's video exists and shows the same moment (start / end): only its look or the swear
    inputs may be older. A new analysis or a trim always makes it again."""
    if not has_video(project, clip):
        return False
    eff = state.effective_cand(cand, review)
    try:
        return abs(float(clip["start"]) - float(eff["start"])) < 0.05 and abs(float(clip["end"]) - float(eff["end"])) < 0.05
    except (KeyError, TypeError, ValueError):
        return False


def _ensure_renders(project: Project, auto: bool, only: str | None, explicit: bool,
                    keep_existing: bool = False, front: bool = False) -> list[str]:
    A = _app()
    hl = _hl(project)
    if not hl.get("candidates") or hl.get("preliminary"):  # 1.2.98: a first look is never rendered
        return []
    review = state.load_review(project, hl)
    data = E.load(project)
    top = _top(project, data, hl, review)
    if data["v2"]:  # Easy 2.0: shape the clips first (the renders follow when that job ends)
        mode = hl.get("mode") or project.load_meta().get("mode") or "gaming"
        # a new length target (the channel's views) reshapes the clips that aren't shared yet
        # (1.2.87: not only YouTube uploads: a clip out anywhere keeps its cut and its video)
        # 1.2.82: a clip made by hand keeps exactly the range you picked (no smart reshaping)
        def reshape(c: dict) -> bool:
            if not shaping.needs_shape(shape_of(data, c["id"]), c, shaping.target(mode, c)):
                return False
            return not (has_video(project, clips0.get(c["id"])) and is_shared(project, c["id"]))

        clips0 = state.load_clips(project)

        todo = [c["id"] for c in top if (not only or c["id"] == only) and not c.get("manual") and reshape(c)]
        if todo:
            submit_shape(project.id, todo)
            return []
    clips = state.load_clips(project)
    rj = _render_jobs(project.id)
    style, music_ok, lang = _hook_style(), _music_ok(), _lang(project)
    out = []
    for c in top:
        if only and c["id"] != only:
            continue
        if keep_existing and _same_cut(project, clips.get(c["id"]), c, review):
            continue
        if not (explicit and only) and has_video(project, clips.get(c["id"])) and is_shared(project, c["id"]):
            continue  # 1.2.87: a shared clip's video is never made again by itself (only when you edit that clip)
        opts, hook = wanted(project, c, data, review, style, music_ok, lang)
        if A._render_is_current(clips.get(c["id"]), c, opts, hook, review, project):
            continue
        j = rj.get(c["id"])
        if j is not None and j.status in ACTIVE:
            continue  # it re-checks when this one ends
        if auto and j is not None and j.status == "error":
            continue
        if not explicit and A.jobs.is_cancelled("render", project.id, f"render:{project.id}:{c['id']}"):
            continue  # the user cancelled it: only they start it again
        job = A.submit_render_clip(project.id, c["id"], opts, hook, {"easy": True}, front=front)
        if not job.blocked:
            out.append(c["id"])
    return out


# 1.2.99: what must be over before the best clip may get its video ahead of the others: the clips are final,
# its speakers are known, its captions proofread and its deep swear check ran (the AI analysis, the proofreading
# and the swear check of the OTHER clips may still run)
FIRST_WAITS = {"import", "transcribe", "highlights", "voices", "shape"}


def best_clip(project: Project) -> str | None:
    """The clip that gets its video first: the best analysed one (else the highlight rank 1)."""
    hl = _hl(project)
    if not hl.get("candidates") or hl.get("preliminary"):
        return None
    top = _top(project, E.load(project), hl)
    best = next((c for c in top if (c.get("publish") or {}).get("available")), None)
    return (best or (top[0] if top else {})).get("id")


def shape_first(project: Project, data: dict) -> str | None:
    """1.2.99 Easy 2.0: shape the best clip (context guard + length) right after its analysis, BEFORE its swear
    check: shaping can move its start / end, and a check of the old range would have to run again."""
    if not data["v2"]:
        return None
    cid = best_clip(project)
    hl = _hl(project)
    c = next((x for x in hl.get("candidates") or [] if x["id"] == cid), None)
    if c is None or c.get("manual") or not (c.get("publish") or {}).get("available"):
        return None
    mode = hl.get("mode") or project.load_meta().get("mode") or "gaming"
    if not shaping.needs_shape(shape_of(data, cid), c, shaping.target(mode, c)):
        return None
    submit_shape(project.id, [cid])
    return cid


def _no_voices(project: Project, cand: dict) -> bool:
    """The voice pass never heard any part of this clip (it ran on other clips only)."""
    from ..voices import pipeline

    data = pipeline.load(project)
    return data is not None and not data.get("whole") and not pipeline.covered(data, float(cand["start"]),
                                                                              float(cand["end"]))


def _skips(job, cid: str) -> bool:
    """A voice pass of some clips that leaves clip cid out."""
    ids = job.params.get("clip_ids") or []
    return bool(ids) and cid not in ids


def _covers(job, cid: str, done_alone: bool) -> bool:
    """Does this proofread / swear check job still have to look at clip cid? (a job for every clip covers it
    unless that clip was already done alone)."""
    ids = job.params.get("clip_ids") or []
    return cid in ids if ids else not done_alone


def render_first(project: Project, data: dict) -> str | None:
    """The best clip's video while the other clips are still analysed (1.2.98 waited for every clip: the
    first video came after all of them). The share-safety chain stays the same for it: analysed (titles),
    the voice pass over, the strict swear check covering it (when on), its shape done. Returns its id when a
    render (or its shaping) was queued."""
    from .. import sample
    from .voices_api import unchecked

    hl = _hl(project)
    if not hl.get("candidates") or hl.get("preliminary"):
        return None
    active = [j for j in _app().jobs.for_project(project.id) if j.status in ACTIVE]
    best = next((c for c in _top(project, data, hl) if (c.get("publish") or {}).get("available")), None)
    # 1.2.100: the other clips' voice pass doesn't hold the best clip back (only a pass that covers it)
    if any(j.kind in FIRST_WAITS and not (j.kind == "voices" and best is not None and _skips(j, best["id"]))
           for j in active):
        return None
    if best is None:
        return None
    if _voices_ok() and not sample.is_sample(project) and _no_voices(project, best):
        from .voices_api import submit_voices  # 1.2.100: the analysis picked another best clip: its voices first

        submit_voices(project.id, clip_ids=[best["id"]], first=True)
        return None
    from ..edit import proof

    proofed = proof.cache_path(project, best["id"]).is_file()
    strict = E.extras_settings()["swear_strict"] == "auto" and not sample.is_sample(project)
    checked = not unchecked(project, best["id"])
    if any(j.kind == "proofread" and _covers(j, best["id"], proofed) for j in active):
        return None  # its captions are being proofread
    if any(j.kind == "swearscan" and _covers(j, best["id"], checked) for j in active):
        return None
    if strict and not checked:
        return None  # its deep swear check first (queued after the voice pass)
    return best["id"] if ensure_renders(project, only=best["id"], keep_existing=True, front=True) else None


def render_state(project: Project, cand: dict, data: dict, review: dict, clips: dict, rj: dict, style: str,
                 music_ok: bool, lang: str | None) -> dict:
    A = _app()
    j = rj.get(cand["id"])
    clip = clips.get(cand["id"])
    opts, hook = wanted(project, cand, data, review, style, music_ok, lang)
    current = A._render_is_current(clip, cand, opts, hook, review, project)
    video = has_video(project, clip)
    # polish-1: a clip with a video is ready to watch and share, also when an update made it "outdated"
    # (sharing makes it fresh when needed); it is never shown as "Preparing" again
    st = {"status": "ready" if current or video else "waiting", "progress": None,
          "stamp": (clip or {}).get("rendered_at"), "has_video": video, "outdated": video and not current, "error": None}
    if j is not None and j.status in ACTIVE:
        st.update(status="rendering" if j.status == "running" else "queued", progress=j.progress)
    elif cand["id"] in _own_pending.get(project.id, ()):
        st.update(status="queued")  # 1.2.87: its render waits for this clip's swear check
    elif not current and j is not None and j.status == "error":
        st.update(status="error", error=(j.error or {}).get("message"))
    st["bleeps"] = bleep_summary(clip)
    return st


def bleep_summary(clip: dict | None) -> dict | None:
    """1.2.31: the clip's bleep report in short (the "7 bleeps" badge), None before a check ran."""
    rep = ((clip or {}).get("edits") or {}).get("bleep_report")
    if not rep:
        return None
    audible = 0 if rep.get("error") else int(rep.get("audible") or 0)
    return {"expected": rep.get("expected"), "bleeped": rep.get("bleeped"), "audible": audible,
            "checked": (clip or {}).get("bleep_checked"), "hold": audible if not (clip or {}).get("bleep_checked") else 0,
            "error": bool(rep.get("error"))}


# ===================================================================== the upload side


def _plan_meta(project: Project, cand: dict, prefs: dict) -> dict:
    from .. import youtube
    from . import publishing as pub

    item = pub._item_for(project, cand["id"])
    review = state.load_review(project)
    meta = {**item["meta"], "source": "clip", "privacy": "public",
            "cover": {"kind": pub.default_cover_kind(project, cand["id"], review), "text": "", "burn": False}}
    if prefs.get("title"):
        meta["title"] = youtube.clean_text(prefs["title"], 100)
    return {**item, "meta": meta}


def bleep_stale(project: Project, cid: str, clip: dict | None) -> bool:
    """1.2.122: the clip's file was made with the other "Bleep swears" choice: it must never be shared (a new one is
    being made, or is made now). A file from before the switch counts as made with bleeps."""
    if not clip:
        return False
    made_on = (clip.get("options") or {}).get("bleep_audio") is not False
    return made_on != E.bleep_on(E.load(project), cid)


def clip_step(project: Project, cand: dict) -> tuple[str, dict]:
    """The publish loop's next step for an Easy clip: upload the rendered 9:16 clip itself."""
    # 1.2.108: what this clip still waits for (its swear check, its render) goes before any analysis
    A, cid = _app(), cand["id"]
    A.jobs.hurry_clip(project.id, cid)
    if cid in _own_pending.get(project.id, ()):  # edited / made by hand just now: never the old video
        if not any(x.kind in ("voices", "swearscan") and x.status in ACTIVE and cid in (x.params.get("clip_ids") or [])
                   for x in A.jobs.for_project(project.id)):
            with _own_lock:
                _own_pending.get(project.id, set()).discard(cid)
            ensure_renders(project, auto=False, only=cid, explicit=True)
            A.jobs.hurry_clip(project.id, cid)
        else:
            return "wait", {"reason": "render"}
    j = _render_jobs(project.id).get(cand["id"])
    if j is not None and j.status in ACTIVE:
        return "wait", {"reason": "render"}
    clip = state.load_clips(project).get(cand["id"])
    if clip and (project.dir / "clips" / clip["file"]).is_file() and bleep_stale(project, cid, clip):
        ensure_renders(project, auto=False, only=cid, explicit=True)  # 1.2.122: never the file with the old sound
        A.jobs.hurry_clip(project.id, cid)
        j = _render_jobs(project.id).get(cid)  # no render started -> the watchdog says so
        return "wait", {"reason": "render" if j is not None and j.status in ACTIVE else "render_missing"}
    if clip and (project.dir / "clips" / clip["file"]).is_file():
        if state.bleep_hold(project, cand["id"]):  # 1.2.31: a swear is still heard: the user checks first
            return "wait", {"reason": "bleep_check"}
        return "upload", {"source": "clip", "ab": None, "sig": "clip"}
    ensure_renders(project, auto=False, only=cand["id"])
    A.jobs.hurry_clip(project.id, cid)
    j = _render_jobs(project.id).get(cand["id"])  # 1.2.70: no render started -> the watchdog says so
    return "wait", {"reason": "render" if j is not None and j.status in ACTIVE else "render_missing"}


def _upload_state(project: Project, cid: str, item: dict | None, plan_jobs: dict, lock: str, now) -> dict:
    from . import publishing as pub

    key = P.key_of(project.id, cid)
    live = state.live_upload(project, cid)
    js = plan_jobs.get(key, [])
    st = pub.row_status(item, live, js, lock, now)
    up = next((j for j in js if j.kind == "upload"), None)
    return {**st, "url": (live or {}).get("url"), "views": (live or {}).get("views"),
            "publish_at": (item or {}).get("publish_at") or (live or {}).get("publish_at"),
            "progress": up.progress if up is not None and up.status == "running" else None,
            "error": (item or {}).get("error")}


def upload(project: Project, cid: str, when: str) -> dict:
    """One click: upload now (today's limit allowing) or put it on the automatic plan."""
    from .. import sample, youtube
    from . import publishing as pub

    sample.refuse_publish(project)

    A = _app()
    cand = A._cand(project, cid)
    key = P.key_of(project.id, cid)
    live = state.live_upload(project, cid)
    if live:
        return {"status": "published", "url": live.get("url")}
    if any(j.kind == "upload" for j in pub._plan_jobs().get(key, [])):
        return {"status": "uploading"}
    if not youtube.connected():
        e = ClipShiftError("Connect YouTube first.")
        e.code = "not_connected"  # type: ignore[attr-defined]
        raise e
    held = state.bleep_hold(project, cid)
    if held:
        e = ClipShiftError(f"{held} swear(s) in this clip could not be bleeped.",
                             "Listen to the clip (Bleep report), then press \"I checked it\" to upload.")
        e.code = "bleep_check"  # type: ignore[attr-defined]
        raise e
    prefs = E.clip_prefs(E.load(project), cid)
    item = _plan_meta(project, cand, prefs)
    # 1.2.68: always now (no automatic plan over the next days); a full day says so
    if youtube.uploads_left() < 1:
        e = ClipShiftError(f"Today's YouTube uploads are used up ({youtube.daily_uploads()} a day).",
                             "Upload it by hand now, or put it on tomorrow.")
        e.code = "over_limit"  # type: ignore[attr-defined]
        raise e
    step, info = clip_step(project, cand)
    if step != "upload":  # still rendering: it goes up by itself as soon as it's ready
        P.put({**P.unschedule(item), "meta": item["meta"], "prep": {}, "now": True})
        pub.scheduler.poke()
        return {"status": "uploading"}
    P.put({**P.unschedule(item), "meta": item["meta"], "prep": {}, "now": True})
    body = pub.upload_body(project, cand, P.get(key), "clip", None)
    body["thumbnail"] = "cover"
    A.submit_upload(project.id, cid, body)
    return {"status": "uploading"}


# ===================================================================== downloads


def download(project: Project, cid: str, folder: Path | None = None) -> dict:
    """MP4 + a .txt with title, description and hashtags + the cover as PNG."""
    from . import publishing as pub

    A = _app()
    cand = A._cand(project, cid)
    clip = state.load_clips(project).get(cid)
    src = project.dir / "clips" / clip["file"] if clip else None
    if src is None or not src.is_file() or bleep_stale(project, cid, clip):  # 1.2.122: never the old sound
        if src is not None and src.is_file():
            ensure_renders(project, auto=False, only=cid, explicit=True)
        raise ClipShiftError("This clip is still being prepared.", "Try again when its preview plays.")
    prefs = E.clip_prefs(E.load(project), cid)
    meta = pub.prefill(project, cand)
    from .share import _title as share_title

    # 1.2.120: the card's title (typed > tapped option > the AI's), as the cover and every share use it
    try:
        title = share_title(project, cand, E.load(project), P.load()) or prefs.get("title") or meta["title"]
    except Exception:  # noqa: BLE001 - a download never fails because of the title lookup
        title = prefs.get("title") or meta["title"]
    folder = folder or E.downloads_root() / E.safe_name(project.load_meta().get("title") or project.id, 80)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{cand['rank']:02d} {E.safe_name(title, 60)}"
    files = []
    mp4 = folder / f"{stem}.mp4"
    shutil.copyfile(src, mp4)
    files.append(mp4.name)
    txt = folder / f"{stem}.txt"
    from ..edit import brand

    socials = brand.socials_block(meta.get("language") or (cand.get("publish") or {}).get("language"))
    txt.write_text(E.post_text(title, meta.get("description") or "", meta.get("hashtags") or [], socials), encoding="utf-8")
    files.append(txt.name)
    note = None
    try:
        from .share import cover_words

        review = state.load_review(project)
        kind = pub.default_cover_kind(project, cid, review)
        words = cover_words(project, cand, title)  # 1.2.120: the title this download carries
        img = pub.make_cover_for(project, state.effective_cand(cand, review), review, kind,
                                 words, "tall", meta.get("language"))
        png = E.to_png(img, folder / f"{stem} - cover.png")
        files.append(png.name)
        from .. import aicovers

        if aicovers.has_chosen(project, cid, "wide"):  # the 16:9 version of the AI cover too
            wide = pub.make_cover_for(project, state.effective_cand(cand, review), review, "ai",
                                      words, "wide",
                                      meta.get("language"))
            files.append(E.to_png(wide, folder / f"{stem} - cover 16x9.png").name)
    except ClipShiftError as exc:
        note = exc.message
    return {"folder": str(folder), "files": files, "cover_error": note}


# ===================================================================== job listener


def _mark_import(job: Job) -> None:
    from ..project import get_project

    project = get_project(job.project_id)
    meta = project.load_meta()
    auto = bool(job.params.get("mode_auto"))
    if auto:
        src = meta.get("source") or {}
        mode = E.detect_mode(meta.get("title"), src.get("uploader"), src.get("description"))
        if mode != meta.get("mode"):
            meta["mode"] = mode
            project.save_meta(meta)
    if isinstance(job.params.get("story"), str) and job.params["story"].strip() and not meta.get("story"):
        meta["story"] = job.params["story"][:200]  # 1.2.123: the add-video screen's note
        project.save_meta(meta)
    # 1.2.122: the video's "Bleep swears" = the add-video screen's choice, else the Settings default right now
    bleep = job.params.get("bleep") if isinstance(job.params.get("bleep"), bool) else E.bleep_default()
    E.save(project, easy=True, mode_auto=auto, created_at=state.now_iso(), fx=True, v2=True, gfx=True, bleep=bleep)
    if job.params.get("sample"):
        from .. import sample

        sample.mark(project)
    from .live import on_imported

    on_imported(job, project)


def _voices_ok() -> bool:
    try:
        from .. import perf
        from ..voices import models as vmodels

        if not perf.knobs()["voices"]:  # 1.2.53 Light preset: voice separation off by default
            return False

        return bool(vmodels.sherpa_ok())
    except Exception:  # noqa: BLE001
        return False


def _voices_pending(pid: str) -> bool:
    """A voice pass of this project is queued or running (the other clips' pass, 1.2.100)."""
    return any(j.kind == "voices" and j.status in ACTIVE for j in _app().jobs.for_project(pid))


def on_job_finished(job: Job) -> None:
    """Keeps an Easy project moving: the voice pass after the highlights, then the renders of
    the best clips, then a "your clips are ready" notice (the tray shows it)."""
    pid = job.project_id
    if not pid:
        return
    from ..project import get_project

    if job.kind == "import" and job.status == "done" and job.params.get("easy"):
        _mark_import(job)
    try:
        project = get_project(pid)
    except ClipShiftError:
        return
    if job.kind == "highlights" and job.status == "done":
        _own_ai_now(project)  # 1.2.85: clips made by hand before the clips were found
    if job.kind in PIPE:
        _render_own_clips(project)  # 1.2.82: in Pro projects too
    data = E.load(project)
    if not data["easy"]:
        return
    from .. import sample

    quick = sample.is_sample(project)  # 1.2.78: the sample skips the voice pass and the strict swear check
    if job.kind == "highlights" and job.status == "done" and _voices_ok() and not quick:
        from .voices_api import submit_voices

        best = best_clip(project)
        if best:  # 1.2.100: the best clip's voices alone first (its swear check and video wait for them)
            submit_voices(pid, clip_ids=[best], first=True)
        else:
            submit_voices(pid)  # every speaker in the captions (only the clip ranges)
    first_voices = job.kind == "voices" and bool(job.params.get("first"))
    if first_voices and job.status in ("done", "failed") and not quick:
        from .voices_api import submit_voices

        others = [c["id"] for c in _hl(project).get("candidates") or [] if c["id"] not in job.params["clip_ids"]]
        if others:  # 1.2.100: the other clips' voices, added to the best clip's (after its chain is queued)
            submit_voices(pid, clip_ids=others)
    # 1.2.21 "Check swears strictly": the deep check on the clips Easy renders, before the renders
    deep = (job.kind == "voices" or (job.kind == "highlights" and not _voices_ok())) and job.status in ("done", "failed")
    if deep and E.extras_settings()["swear_strict"] == "auto" and not quick:
        from .voices_api import submit_swearscan, unchecked

        top = _top(project, data, _hl(project))
        best = best_clip(project)
        if job.kind == "voices" and job.params.get("clip_ids") and not first_voices:
            rest = [c["id"] for c in top if unchecked(project, c["id"])]  # 1.2.100: the other clips' voices are
            if rest:  # known now: their checks (after the best clip's)
                submit_swearscan(pid, clip_ids=rest)
        elif best:  # 1.2.99: the best clip alone, ahead of the other clips' AI analysis (its video waits for it);
            submit_swearscan(pid, clip_ids=[best], front=True)  # the other top clips follow when it is done
        elif top:
            submit_swearscan(pid, clip_ids=[c["id"] for c in top])
    if (job.kind == "swearscan" and job.status == "done" and E.extras_settings()["swear_strict"] == "auto"
            and not quick and not _voices_pending(pid)):  # 1.2.100: else the voice pass's end starts them
        from .voices_api import submit_swearscan, unchecked

        done_ids = set(job.params.get("clip_ids") or [])  # never the same clips again (no loop)
        rest = [c["id"] for c in _top(project, data, _hl(project))
                if c["id"] not in done_ids and unchecked(project, c["id"])]
        if not done_ids:
            rest = []  # a check of every clip just ran
        if rest:  # 1.2.99: the other clips Easy renders, after the best one (before any of their videos)
            submit_swearscan(pid, clip_ids=rest)
    if job.kind == "analyze" and job.status == "done" and job.params.get("first"):
        shape_first(project, data)  # 1.2.99: before its swear check (shaping may move its range)
    if job.kind in PIPE and job.status == "done" and pipeline_busy(pid):
        render_first(project, data)  # 1.2.99: the best clip's video while the others are analysed
    if job.kind == "render" and job.status == "done":
        # 1.2.122: the switch was flipped while this render was queued / running: it was made with the old choice,
        # so the promised background remake happens now (that clip only)
        rc = job.params.get("clip_id")
        if rc and bleep_stale(project, rc, state.load_clips(project).get(rc)):
            ensure_renders(project, auto=False, only=rc, explicit=True)
    if job.kind not in PIPE | {"render"} or pipeline_busy(pid):
        return
    # polish-1: a finished job never re-makes clips that already have a video.
    # 1.2.87: neither does a swear check / voice pass (1.2.85 re-made every clip after the check of ONE
    # clip made by hand: the bleep inputs were judged by the swear file as a whole, and that check
    # wrote the file with the new clip's results only). Now the check adds to the file and every clip
    # is judged on its own inputs (bleepcheck.clip_fingerprint): only clips without a video are made.
    ensure_renders(project, keep_existing=True)
    hl = _hl(project)
    if not hl.get("candidates"):
        return
    rj = _render_jobs(pid)
    top = _top(project, data, hl)
    if any(rj.get(c["id"]) is not None and rj[c["id"]].status in ACTIVE for c in top):
        return
    if data.get("notified_for") == hl.get("created_at"):
        return
    clips = state.load_clips(project)
    n = sum(1 for c in top if c["id"] in clips)
    if n:
        E.save(project, notified_for=hl.get("created_at"))
        if not quick:  # 1.2.109: every clip has its video: now, in the background, the long one
            from .longedit_api import after_clips

            after_clips(project)
        from .channels_api import on_clips_ready as channel_ready
        from .live import on_clips_ready
        from .phone_api import on_clips_ready as phone_cards

        if quick:  # the sample: a notice, never an upload / phone card / channel rule
            E.ready_notice(project.load_meta().get("title") or pid, n, f"/#/p/{pid}")
            return
        # 1.2.57: a channel's VOD has its own notice ("Your stream is over, 6 clips are ready")
        # and its channel's auto-publish rule
        if not channel_ready(project, top):
            E.ready_notice(project.load_meta().get("title") or pid, n, f"/#/p/{pid}")
            on_clips_ready(project, top)  # auto publish (auto clips)
        phone_cards(project, top)  # the paired phone gets the best ones


_installed: list = []

# 1.2.82: clips made by hand that wait for the project's running jobs (titles, swear check) before
# their render, by project id. In memory: after a restart, opening the project renders them.
_own_pending: dict[str, set[str]] = {}
_own_lock = threading.Lock()


_own_ai_later: dict[str, set[str]] = {}  # 1.2.85: "Let the AI write" asked before the clips were found


def _own_ai_now(project: Project) -> None:
    with _own_lock:
        todo = sorted(_own_ai_later.pop(project.id, set()))
    if not todo or not _app().llm_available():
        return
    hl = state.load_highlights(project) or {}
    ranks = [c["rank"] for c in hl.get("candidates", []) if c["id"] in todo]
    if ranks:
        _app().submit_analyze(project.id, lang=None, ranks=ranks)


def _render_own_clips(project: Project) -> None:
    if pipeline_busy(project.id):
        return
    with _own_lock:
        todo = sorted(_own_pending.pop(project.id, set()))
    for cid in todo:
        ensure_renders(project, auto=False, only=cid, explicit=True)


def install(jobs) -> None:
    if jobs in _installed:
        return
    _installed.append(jobs)
    jobs.on_finished.append(on_job_finished)


# ===================================================================== project view


STEP_KEYS = ("download", "transcribe", "find", "titles", "render")


def _steps(project: Project, hl: dict, top: list[dict], rstates: list[dict]) -> tuple[list[dict], float | None]:
    A = _app()
    js = [j for j in A.jobs.for_project(project.id) if j.status in ACTIVE]
    by = {}
    for j in js:
        by.setdefault(j.kind, j)
    has_t = project.transcript_path.is_file()
    has_h = bool(hl.get("candidates")) or (project.dir / "highlights.json").is_file()
    llm = A.llm_available()
    analyzed = not llm or any((c.get("publish") or {}).get("viral_score") is not None for c in hl.get("candidates", []))
    rendered = bool(top) and all(r["status"] in ("ready", "error") for r in rstates)

    def st(done: bool, *kinds: str) -> tuple[str, float | None]:
        j = next((by[k] for k in kinds if k in by), None)
        if j is not None:
            return "active", (j.progress if j.status == "running" else None)
        return ("done" if done else "todo"), None

    steps = []
    for key, done, kinds in (("download", True, ("import", "proxy")),
                             ("transcribe", has_t, ("transcribe",)),
                             ("find", has_h, ("highlights", "facecam", "voices", "proofread")),
                             ("titles", analyzed, ("analyze",)),
                             ("render", rendered, ("shape", "render"))):
        s, prog = st(done, *kinds)
        if key == "render" and s == "todo" and any(r["status"] in ("rendering", "queued") for r in rstates):
            s = "active"
        if key == "titles" and s == "todo" and has_h and not js:
            s = "done"  # the AI step ended without scores (it failed or was skipped): not blocking
        steps.append({"key": key, "status": s, "progress": prog})
    # a rough time estimate (whatever is left of each step), from this PC's measured speeds
    # (1.2.53 perf.estimate: GPU / Light / slow CPU defaults until real runs were measured)
    from .. import perf

    dur = float(project.load_meta().get("duration") or 0)
    speed = A.speeds.get("render")
    try:
        est = perf.estimate(dur, ["transcribe", "highlights", "analyze"])["steps"]
    except Exception:  # noqa: BLE001
        est = {"transcribe": dur * 0.12, "highlights": 40.0, "analyze": 25.0 * max(6, len(top))}
    left = 0.0
    for s in steps:
        if s["status"] == "done":
            continue
        frac = 1 - (s["progress"] or 0)
        if s["key"] == "transcribe":
            left += max(20.0, est["transcribe"]) * frac
        elif s["key"] == "find":  # + the voice pass: ~1.5x the clips' length on the CPU
            voices = _voices_ok() and not (project.dir / "voices.json").is_file()
            left += (max(30.0, est["highlights"]) + (1.5 * sum(float(c["duration"]) for c in top) if voices else 0)) * frac
        elif s["key"] == "titles":
            left += max(20.0, est["analyze"]) * frac
        elif s["key"] == "render":
            todo = [r for r in rstates if r["status"] != "ready"] or top
            left += sum(2.0 + 30 * speed for _ in todo)
    busy = any(s["status"] == "active" for s in steps)
    return steps, (round(left) if busy or not rendered else None)


def _platform_state(project: Project, cid: str, recs: dict) -> dict:
    """TikTok / Reels per clip: the last post and a running export / upload job."""
    from . import platforms_api

    out = {}
    for p in ("tiktok", "reels", "facebook"):
        j = platforms_api.active_job(project.id, cid, p)
        rec = recs.get(p) or {}
        out[p] = {"status": ("exporting" if j.kind == "platform_export" else "uploading") if j is not None
                  else rec.get("status"), "mode": rec.get("mode"), "file": rec.get("file"), "url": rec.get("url"),
                  "privacy": rec.get("privacy"), "error": rec.get("error"),
                  "progress": j.progress if j is not None and j.status == "running" else None,
                  "job": j.id if j is not None else None, "ai_voice": rec.get("ai_voice")}
    return out


def view(project: Project) -> dict:
    from .. import youtube
    from . import publishing as pub

    A = _app()
    hl = _hl(project)
    review = state.load_review(project, hl)
    data = E.load(project)
    meta = project.load_meta()
    clips = state.load_clips(project)
    rj = _render_jobs(project.id)
    style, music_ok, lang = _hook_style(), _music_ok(), _lang(project)
    allc = ranked(project, hl, review)
    top = allc[: data["shown"]]
    items = P.load()
    pj = pub._plan_jobs()
    lock = youtube.lock_state()["state"]
    now = P.now_utc()
    dur = float(meta.get("duration") or 0)
    from .. import platforms as PF
    from . import multipost

    precs = PF.records(project)
    from .. import taste as taste_mod

    votes = taste_mod.votes_for(project.id)
    tm = taste_mod.model()
    mode_name = hl.get("mode") or meta.get("mode") or "gaming"
    from .. import scorewhy

    cards = []
    rstates = []
    for c in top:
        rs = render_state(project, c, data, review, clips, rj, style, music_ok, lang)
        rstates.append(rs)
        eff = state.effective_cand(c, review)
        prefs = E.clip_prefs(data, c["id"])
        pubd = c.get("publish") or {}
        key = P.key_of(project.id, c["id"])
        cards.append({
            "id": c["id"], "rank": c["rank"],
            "title": prefs["title"] or ((items.get(key) or {}).get("meta") or {}).get("title")
            or (pubd.get("titles") or [None])[0] or (_tpl_titles(project, c, lang) or [(c.get("text") or "")[:90]])[0],
            "titles": [t for t in (pubd.get("titles") or [])][:6] or _tpl_titles(project, c, lang),
            "text": (c.get("text") or "")[:200],
            # 1.2.94: the sum of the score's parts for the clip as it is cut now (Why this score?)
            "viral_score": (vs := scorewhy.card_score(c, review, mode_name, hl, data)),
            "viral_label": state.viral_label(vs),
            "start": eff["start"], "end": eff["end"], "duration": eff["duration"],
            "found": {"start": c["start"], "end": c["end"]},
            "bounds": {"start": max(0.0, c["start"] - 15), "end": min(dur or c["end"] + 15, c["end"] + 15)},
            "vote": votes.get(c["id"], 0), "taste": taste_mod.taste(c, mode_name, tm) if tm else None,
            "chips": shaping.reason_chips(c, 2 if (rs.get("bleeps") or {}).get("bleeped") else 3),
            "headline": c.get("headline"),  # 1.2.77: the one reason first ("Big laugh")
            "prefs": prefs, "render": rs, "shape": shape_card(data, c, eff, review, hl.get("mode") or meta.get("mode") or "gaming"),
            "upload": _upload_state(project, c["id"], items.get(key), pj, lock, now),
            "platforms": _platform_state(project, c["id"], precs.get(c["id"]) or {}),
            "posts": multipost.clip_states(project, c["id"]),
        })
    steps, eta = _steps(project, hl, top, rstates)
    last = sorted(A.jobs.for_project(project.id), key=lambda j: j.created)
    settling = any(j.status == "done" and not j.settled and j.kind in PIPE for j in last)
    # read after `settling`: a step that settled before that line has its next one in this list (1.2.106)
    active = [j for j in A.jobs.for_project(project.id) if j.status in ACTIVE]
    err = None
    if not active and last and last[-1].status == "error" and last[-1].kind in PIPE:
        err = {"kind": last[-1].kind, **(last[-1].error or {})}
    # 1.2.100: a step that just finished frees the GPU and only then queues the next one; meanwhile nothing is
    # active, and the page said "no clips found" for a moment (the golden path caught it on the 1.2.100 tag)
    # 1.2.106: the next step was queued after `steps` was read: no clips yet, but not "no clips found" either
    working = (settling or any(s["status"] == "active" for s in steps)
               or (not top and any(j.kind in PIPE for j in active)))
    st = youtube.status()
    return {
        "id": project.id, "title": meta.get("title") or project.id, "mode": meta.get("mode") or "gaming",
        "mode_auto": data["mode_auto"], "duration": dur, "easy": data["easy"],
        "state": "working" if working else ("error" if err and not top else "ready" if top else "empty"),
        "steps": steps, "eta_seconds": eta, "error": err, "pc": _pc_note(),
        # 1.2.98: the clips are a first look (quick signals; the game signal still reads the video):
        # watch them, the final ones replace them (no share / pick / edit until then)
        "preliminary": bool(hl.get("preliminary")),
        "titled": sum(1 for c in top if (c.get("publish") or {}).get("titles")),
        "clips": cards, "total": len(allc), "shown": data["shown"], "music_available": music_ok,
        "youtube": {"connected": st["connected"], "lock": st["lock"]["state"], "channel": st["channel"]},
        "settings": E.settings(), "daily_limit": P.effective_limit(), "smart": data["v2"],
        "taste": taste_mod.status(),
        # 1.2.102: a game left open in the background that holds video memory (only said, never closed)
        "stuck_games": _stuck_games() if working else [],
    }


def _stuck_games() -> list[dict]:
    from ..game import stuckgame

    return [{"name": g["name"], "vram_mb": g["vram_mb"]} for g in stuckgame.current()]


def shape_card(data: dict, cand: dict, eff: dict, review: dict, mode: str) -> dict:
    """What the card says about the cut: why it moved, the length target, the hook check."""
    sh = shape_of(data, cand["id"]) or {}
    tgt = sh.get("target") or shaping.target(mode, cand)
    auto = shaping.is_auto_trim((review.get("edits") or {}).get(cand["id"]), sh or None, cand)
    out = {"why": list(sh.get("why") or []) if auto else [], "auto": auto, "target": tgt,
           "length": shaping.length_note(float(eff["duration"]), tgt), "shaped": bool(sh)}
    if sh.get("hook"):
        out["hook"] = sh["hook"]
    prefs = E.clip_prefs(data, cand["id"])
    if prefs.get("banner") is not None:
        out["banner"] = prefs["banner"]
    elif E.v2_settings()["banner"]:
        from .. import hooks

        out["banner"] = hooks.banner_text(cand, (cand.get("publish") or {}).get("language"))
    else:
        out["banner"] = ""
    return out


def _project(pid: str) -> Project:
    return _app()._project(pid)


# ===================================================================== API


@router.get("/api/easy/settings")
def api_settings() -> dict:
    return E.settings()


@router.put("/api/easy/settings")
def api_settings_put(body: dict) -> dict:
    body = body or {}
    if "auto_clip" in body:
        from .live import enable_auto

        enable_auto(bool(body["auto_clip"]))
    if "autopilot" in body:
        from .. import autopilot

        autopilot.enable(bool(body["autopilot"]))
    return E.save_settings(body)


@router.get("/api/easy/autopilot")
def api_autopilot() -> dict:
    from .. import autopilot

    return autopilot.view()


@router.get("/api/easy/health")
def api_health(probe: bool = False) -> dict:
    """The YouTube connection pill: green / amber / red, a plain message and a one-tap fix."""
    from .. import autopilot

    return autopilot.health(probe=probe)


@router.get("/api/notices")
def api_notices(after: int = 0) -> dict:
    return E.notices(after)


@router.post("/api/easy/projects")
def api_create(body: dict, request: Request) -> dict:
    """Paste a link (or a local path): the whole pipeline starts; mode "auto" = detect it."""
    A = _app()
    source = str(body.get("url") or body.get("path") or "").strip()
    mode = body.get("mode") or "auto"
    language = body.get("language") or "auto"
    if mode != "auto" and mode not in MODES:
        raise ClipShiftError(f"Unknown mode '{mode}'.")
    if not source:
        raise ClipShiftError("Paste a video link or drop a file.")
    from ..ingest import is_url
    from ..netguard import check_public_url

    if is_url(source):
        check_public_url(source)  # 1.2.52: SSRF (also checked again in ingest)
    if not is_url(source):
        if not A._is_local(request):
            raise ClipShiftError("Local file paths only work on the computer running ClipShift.",
                                   "Drop the file instead.")
        if not Path(source).expanduser().is_file():
            raise ClipShiftError(f"File not found: {source}")
    real = mode if mode != "auto" else (config.get("default_mode") or "gaming")
    title = source if is_url(source) else Path(source).name
    extra = {"easy": True, "mode_auto": mode == "auto"}
    if isinstance(body.get("bleep"), bool):  # 1.2.122: "Bleep swears" for this video
        extra["bleep"] = body["bleep"]
    if isinstance(body.get("story"), str) and body["story"].strip():  # 1.2.123: "What happened in this match?"
        extra["story"] = " ".join(body["story"].split())[:200]
    from .. import languages

    if languages.get(body.get("content_language")):  # 1.2.99: the language picked at the top
        extra["content_language"] = languages.get(body["content_language"]).code
    job = A.submit_import(source, real, language, title, extra=extra)
    return job.to_dict()


@router.post("/api/easy/sample")
def api_sample() -> dict:
    """1.2.78 "Try the sample": the built-in sample project (made once; afterwards it just opens)."""
    from .. import sample

    A = _app()
    project = sample.prepare()
    if (project.dir / "highlights.json").is_file() and project.source_path is not None:
        return {"project_id": project.id, "job": None}
    running = next((j for j in A.jobs.list() if j.get("kind") == "import" and j.get("status") in ("queued", "running")
                    and (j.get("params") or {}).get("sample")), None)
    if running:
        return {"project_id": None, "job": running}
    job = A.submit_import(str(sample.VIDEO.resolve()), "gaming", "auto", sample.TITLE,
                          extra={"easy": True, "mode_auto": False, "sample": True, "full_upload": False})
    return {"project_id": None, "job": job.to_dict()}


@router.get("/api/easy/projects")
def api_projects() -> list[dict]:
    A = _app()
    out = []
    for p in A.list_projects():
        if p.posts_only:
            continue
        meta = p.load_meta()
        if meta.get("kind") == "slideshow":  # 1.2.72: listed on the Photo slideshow screen
            continue
        data = E.load(p)
        hl = _hl(p)
        out.append({"id": p.id, "title": meta.get("title") or p.id, "created_at": meta.get("created_at"),
                    "duration": meta.get("duration"), "mode": meta.get("mode"), "easy": data["easy"],
                    "clips": len(hl.get("candidates") or []), "busy": pipeline_busy(p.id),
                    "channel": _channel_line(meta)})
    out.sort(key=lambda p: p.get("created_at") or "", reverse=True)
    return out


def _channel_line(meta: dict) -> dict | None:
    from .publishing import _channel_line as line

    return line(meta)


@router.get("/api/easy/projects/{project_id}")
def api_view(project_id: str) -> dict:
    return view(_project(project_id))


@router.post("/api/easy/projects/{project_id}/prepare")
def api_prepare(project_id: str) -> dict:
    """Open a project in Easy mode: it becomes an Easy project; missing renders of a project that
    Easy made itself are queued (it resumes its own work).
    polish-1: a project made in Pro mode or for a full video (no Easy `created_at`) makes nothing just
    because it was opened: opening 8 old projects queued ~50 renders. Its cards play the moment from
    the stream, and Share makes the video when it is needed."""
    project = _project(project_id)
    data = E.load(project)
    if not data["easy"]:
        E.save(project, easy=True, notified_for=_hl(project).get("created_at"))
    if _hl(project).get("preliminary") and not pipeline_busy(project.id):
        _app().submit_highlights(project.id)  # 1.2.98: a first look left by a restart: find them again
    own = bool(data["created_at"])
    queued = [] if pipeline_busy(project.id) or not own else ensure_renders(project, auto=False, keep_existing=True)
    return {"queued": queued, **view(project)}


@router.post("/api/easy/projects/{project_id}/more")
def api_more(project_id: str) -> dict:
    project = _project(project_id)
    data = E.load(project)
    E.save(project, shown=data["shown"] + E.SHOWN)
    if data["created_at"] and not pipeline_busy(project.id):  # only Easy's own projects (see api_prepare)
        ensure_renders(project, auto=False, keep_existing=True)
    return view(project)


@router.post("/api/easy/projects/{project_id}/mode")
def api_mode(project_id: str, body: dict) -> dict:
    """The content-type chip: find the clips again for gaming / study / music."""
    A = _app()
    project = _project(project_id)
    mode = body.get("mode")
    if mode not in MODES:
        raise ClipShiftError(f"Unknown mode '{mode}'.")
    E.save(project, mode_auto=False, easy=True)
    if project.transcript_path.is_file():
        A.submit_highlights(project.id, mode=mode, force=True)
    else:
        meta = project.load_meta()
        meta["mode"] = mode
        project.save_meta(meta)
    return view(project)


@router.post("/api/easy/projects/{project_id}/retry")
def api_retry(project_id: str) -> dict:
    A = _app()
    project = _project(project_id)
    if not project.transcript_path.is_file():
        A.submit_transcribe(project.id)
    elif not (project.dir / "highlights.json").is_file():
        A.submit_highlights(project.id)
    else:
        ensure_renders(project, auto=False, explicit=True)  # "Try again"
    return view(project)


@router.post("/api/easy/clips/{project_id}/{cid}/edit")
def api_edit(project_id: str, cid: str, body: dict) -> dict:
    """The simple edit sheet: title (from the AI's ideas or typed), trim, captions, music."""
    from .. import youtube

    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    cand = A._cand(project, cid)
    changes: dict = {}
    if "title" in body:
        t = youtube.clean_text(str(body.get("title") or ""), 100)
        changes["title"] = t or None
        item = P.get(P.key_of(project.id, cid))
        if item and t:
            P.put({**item, "meta": {**item["meta"], "title": t}})
    if "subtitles" in body:
        changes["subtitles"] = bool(body["subtitles"])
    if "music" in body:
        changes["music"] = bool(body["music"])
    if "banner" in body:  # 1.2.34: None = the AI's headline, "" = no banner, else own text
        b = body.get("banner")
        changes["banner"] = None if b is None else " ".join(str(b).split())[:80]
    if "replay" in body:  # 1.2.102: slow-motion replay of this clip only (None = back to the default)
        changes["replay"] = None if body["replay"] is None else bool(body["replay"])
    if "question" in body:  # 1.2.109: the question at the end of this clip (None = the switch for all clips)
        changes["question"] = None if body["question"] is None else bool(body["question"])
    if "question_text" in body:  # your own words ("" = the AI's)
        from .. import question

        changes["question_text"] = question.own(body["question_text"])
    bleep_before = None
    if "bleep" in body:  # 1.2.122 "Bleep swears" of this clip (None = the video's choice)
        if body["bleep"] is not None and not isinstance(body["bleep"], bool):
            raise ClipShiftError("Bleep must be on or off.")
        changes["bleep"] = body["bleep"]
        bleep_before = E.bleep_on(E.load(project), cid)
    if changes:
        E.set_clip_prefs(project, cid, **changes)
    if bleep_before is not None and E.bleep_on(E.load(project), cid) != bleep_before:
        from . import multipost

        multipost.bleep_changed(project, cid)  # a file made for posting by hand under the old choice: never offered
    if "start" in body or "end" in body:
        review = state.load_review(project)
        cur = dict(review["edits"].get(cid) or {})
        start = float(body.get("start", cur.get("start") or cand["start"]))
        end = float(body.get("end", cur.get("end") or cand["end"]))
        # 1.2.85: the one server check (5 s .. the platforms' limit, inside the video)
        start, end = shortsfmt.check_range(start, end, float(project.load_meta().get("duration") or 0))
        cur["start"] = None if abs(start - cand["start"]) < 0.05 else round(start, 2)
        cur["end"] = None if abs(end - cand["end"]) < 0.05 else round(end, 2)
        state.save_review(project, {"edits": {**review["edits"], cid: cur}})
        _voices_for_new_part(project, cid)  # 1.2.101: before the swear check (same GPU lane, in order)
        if _strict_check_for(project, cid):  # 1.2.87: the new part of THIS clip only, then its render
            return view(project)
    ensure_renders(project, auto=False, only=cid, explicit=True)  # the user changed this clip
    return view(project)


@router.post("/api/easy/projects/{project_id}/bleep")
def api_bleep_many(project_id: str, body: dict) -> dict:
    """1.2.122 the board's "Bleeps on / off" for the ticked clips: each clip's own choice is set and only the clips whose
    choice really changed get a new file (in the background; the picture is copied when only the sound changes). A clip
    that is already shared changes on this computer only: nothing is posted again."""
    project = _project(project_id)
    state.refuse_first_look(project)
    on = body.get("on")
    if not isinstance(on, bool):
        raise ClipShiftError("Bleep must be on or off.")
    hl = _hl(project)
    known = {c["id"] for c in hl.get("candidates") or []}
    ids = [str(x) for x in body.get("clip_ids") or [] if str(x) in known][:200]
    if not ids:
        raise ClipShiftError("Tick the clips first.")
    data = E.load(project)
    changed = [cid for cid in ids if E.bleep_on(data, cid) != on]
    from . import multipost

    for cid in ids:
        E.set_clip_prefs(project, cid, bleep=on)
    for cid in changed:  # a file made for posting by hand under the old choice is never offered again
        multipost.bleep_changed(project, cid)
    shared = [cid for cid in changed if is_shared(project, cid)]
    for cid in changed:
        ensure_renders(project, auto=False, only=cid, explicit=True)
    return {"changed": changed, "shared": shared}


def _voices_for_new_part(project: Project, cid: str) -> bool:
    """1.2.101: a clip made longer past the saved voice pass: the voices of the new part only (separation +
    who speaks), so its captions split speakers like the rest. Never blocks the edit."""
    try:
        from .. import sample
        from .voices_api import submit_voices, voices_missing

        if sample.is_sample(project) or not voices_missing(project, cid):
            return False
        submit_voices(project.id, clip_ids=[cid], only=True)
        return True
    except Exception:  # noqa: BLE001 - the clip still renders with the main transcript's words
        return False


def _strict_check_for(project: Project, cid: str) -> bool:
    """1.2.87 "Check swears strictly": a clip trimmed / made longer past what the deep check covered gets
    that part checked (only this clip, the other clips' results stay), and its render waits for it.
    False: nothing to check (the render can start now)."""
    from ..voices import swearscan
    from .voices_api import submit_swearscan, unchecked

    try:
        from .. import sample

        if sample.is_sample(project) or E.extras_settings()["swear_strict"] != "auto":
            return False
        if swearscan.keep_of(project) is None:
            return False  # the project's clips had no deep check (or an old one): the trim doesn't start one
        if not (project.dir / "highlights.json").is_file() or not project.transcript_path.is_file() or not unchecked(project, cid):
            return False
    except Exception:  # noqa: BLE001 - can't tell: the render goes on as before
        return False
    submit_swearscan(project.id, clip_ids=[cid])
    with _own_lock:
        _own_pending.setdefault(project.id, set()).add(cid)
    _render_own_clips(project)  # waits while the check runs (on_job_finished starts it)
    return True


@router.post("/api/easy/projects/{project_id}/clips")
def api_new_clip(project_id: str, body: dict) -> dict:
    """1.2.82 (phase 11): a clip made by hand from the full video (the range picked on the timeline).
    It goes through the same steps as the found clips: the strict swear check when it is on, then the
    9:16 render with captions, bleeps and the layout. Never shorter than 5 s or longer than the
    platforms' limit (shortsfmt.check_range, in manual.add).
    1.2.85 body: {start, end, texts: "ai" (default) | "own", nonce}. "ai": the 1.2.84 title system
    writes title / description / hashtags / tags from the clip's own words (when the AI is there;
    otherwise the fields stay empty and `ai` says why). "own": the fields start empty (you type
    them; "Let the AI write" can run later). Works in Easy and Pro mode, also while the video is
    still being worked on (the clip is made when the clips are found)."""
    from ..edit import manual

    A = _app()
    project = _project(project_id)
    body = body or {}
    texts = "own" if body.get("texts") == "own" else "ai"
    cand = manual.add(project, body.get("start"), body.get("end"), nonce=body.get("nonce"))
    cid = cand["id"]
    if cand.get("repeat"):  # a double click / a retried request: the clip made the first time
        return {"clip_id": cid, "job": None, "ai": None, "repeat": True, "view": view(project)}
    found = (project.dir / "highlights.json").is_file()
    review = state.load_review(project)
    if cid in (review.get("rejected") or []):
        state.save_review(project, {"rejected": [c for c in review["rejected"] if c != cid]})
    job = None
    quick = False
    try:
        from .. import sample

        quick = sample.is_sample(project)
    except Exception:  # noqa: BLE001
        pass
    if texts == "own":
        from . import multipost as M

        M.save_clip_store(project, cid, drafts=EMPTY_DRAFTS)  # your own words: nothing written for you
        ai = {"state": "off"}
    elif quick or not A.llm_available():
        ai = {"state": "unavailable", "message": "The AI isn't available right now, so the texts are empty.",
              "hint": "Type them yourself, or try \"Let the AI write\" again later."}
    elif not found:
        with _own_lock:
            _own_ai_later.setdefault(project.id, set()).add(cid)
        ai = {"state": "later"}  # written right after the clips are found (_own_ai_now)
    else:
        lang = None  # 1.2.99: the project's language now, never the old analysis' one
        job = A.submit_analyze(project.id, lang=lang, ranks=[cand["rank"]]).to_dict()  # the render follows it
        ai = {"state": "writing", "job": job["id"]}
    if found and not quick and E.extras_settings()["swear_strict"] == "auto":
        from .voices_api import submit_swearscan, unchecked

        if unchecked(project, cid):  # 1.2.87: a range checked before (another clip) isn't listened to again
            submit_swearscan(project.id, clip_ids=[cid])
    with _own_lock:
        _own_pending.setdefault(project.id, set()).add(cid)
    if found:
        _render_own_clips(project)  # now, or when the titles / swear check end (on_job_finished)
    from ..ui import console

    console.print(f"Clip made by hand: {project.id} {cid} {cand['start']:.1f}-{cand['end']:.1f} s ({texts})", markup=False)
    return {"clip_id": cid, "job": job, "ai": ai, "repeat": False, "view": view(project) if found else None}


# 1.2.85: "I'll write it myself": the texts start empty (saved as your edit, so no AI text replaces them)
EMPTY_DRAFTS = {"youtube": {"title": "", "description": "", "hashtags": [], "tags": []},
                "tiktok": {"caption": ""}, "reels": {"caption": ""}, "facebook": {"caption": ""}}


@router.post("/api/easy/clips/{project_id}/{cid}/write")
def api_write_texts(project_id: str, cid: str) -> dict:
    """1.2.85 "Let the AI write" / "Write again" for one clip: the 1.2.84 title system (titles with the
    editor's score, description, hashtags, YouTube tags) from the clip's own words. Your typed texts
    are cleared first so the new ones show. Never blocks: without the AI the answer says why and
    the texts stay as they are."""
    from . import multipost as M

    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    cand = A._cand(project, cid)
    try:
        from .. import sample

        if sample.is_sample(project):
            raise ClipShiftError("The sample project has its own texts.")
    except ImportError:
        pass
    if not A.llm_available():
        return {"ai": {"state": "unavailable", "message": "The AI isn't available right now.",
                       "hint": "Check that the AI is switched on in Settings, or type the texts yourself."}, "job": None}
    with M._slock:  # forget your typed texts: the AI's new ones show when they are ready
        allp = M._store(project)
        cur = allp.get(cid) or {}
        cur["drafts"] = {}
        allp[cid] = cur
        write_json_atomic(M._store_path(project), allp)
    opts = {" ".join(str(o.get("text") or "").split()) for o in (cand.get("publish") or {}).get("title_options") or []}
    prefs = E.clip_prefs(E.load(project), cid)
    if prefs.get("title") and " ".join(prefs["title"].split()) in opts:  # 1.2.89: a tapped option, not typed
        E.set_clip_prefs(project, cid, title=None)
    lang = None  # 1.2.99: the project's language now, never the old analysis' one
    job = A.submit_analyze(project.id, lang=lang, ranks=[cand["rank"]], force=True, meta_only=True).to_dict()
    return {"ai": {"state": "writing", "job": job["id"]}, "job": job}


@router.post("/api/easy/clips/{project_id}/{cid}/question")
def api_question(project_id: str, cid: str) -> dict:
    """1.2.109 "Write the question" / "Another one": the local AI's question for the end of this clip."""
    from .. import question

    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)
    A._cand(project, cid)
    if not A.llm_available():
        return {"ai": {"state": "unavailable", "message": "The AI isn't available right now.",
                       "hint": "Check that the AI is switched on in Settings, or type the question yourself."}, "job": None}

    def run(job: Job):
        from .. import llm

        A.jobs.update(job, stage="writing_titles", progress=None)
        p = A.get_project(project_id)
        with llm.session() as model:
            text = question.write(p, A._cand(p, cid), model)
        if text:
            E.set_clip_prefs(p, cid, question_text="")
        return {"clip_id": cid, "question": text}

    def then(job: Job):
        if (job.result or {}).get("question"):
            ensure_renders(A.get_project(project_id), auto=False, only=cid, explicit=True)  # you asked for it on this clip

    job = A.jobs.submit("titles", "gpu", project_id, {"clip_id": cid, "question": True}, run, then, front=True,
                        key=f"question:{project_id}:{cid}")
    return {"ai": {"state": "writing", "job": job.id}, "job": job.to_dict()}


@router.post("/api/easy/clips/{project_id}/{cid}/title-pick")
def api_title_pick(project_id: str, cid: str, body: dict) -> dict:
    """1.2.89: one tap on one of the clip's 3 title options: it becomes the clip's title (the card,
    the share preview and every share use it). It replaces a title you typed for this clip; typing
    again is always possible."""
    from .. import youtube
    from . import multipost as M
    from .share import title_choice

    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    cand = A._cand(project, cid)
    opts = (cand.get("publish") or {}).get("title_options") or []
    try:
        k = int((body or {}).get("pick"))
    except (TypeError, ValueError):
        k = -1
    if not 0 <= k < len(opts):
        raise ClipShiftError("This title option isn't there any more.", "Close the clip and open it again.")
    text = youtube.clean_text(str(opts[k].get("text") or ""), 100)
    E.set_clip_prefs(project, cid, title=text)
    item = P.get(P.key_of(project.id, cid))
    if item:
        P.put({**item, "meta": {**item["meta"], "title": text}})
    M.save_clip_store(project, cid, drafts={"youtube": {"title": None}})  # the tapped option, not the old typed one
    return {"title": text, "title_choice": title_choice(project, A._cand(project, cid))}


@router.post("/api/easy/clips/{project_id}/{cid}/titles-again")
def api_titles_again(project_id: str, cid: str, body: dict | None = None) -> dict:
    """1.2.89 "Write again" / 1.2.104 "Change titles": 3 new options, none of them shown on this clip before.
    {"description": true} writes a new description too. A title you typed stays (and keeps being the one
    shared); a tapped option is let go, so the new option 1 shows."""
    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    cand = A._cand(project, cid)
    pub = cand.get("publish") or {}
    if not pub.get("available"):
        raise ClipShiftError("This clip has no AI titles yet.", "Wait until its texts are written.")
    if not A.llm_available():
        return {"ai": {"state": "unavailable", "message": "The AI isn't available right now.",
                       "hint": "Check that the AI is switched on in Settings, or type the title yourself."}, "job": None}
    opts = {" ".join(str(o.get("text") or "").split()) for o in pub.get("title_options") or []}
    prefs = E.clip_prefs(E.load(project), cid)
    if is_shared(project, cid):
        # 1.2.122: a shared clip keeps the title it went out with; the new options are only offered
        if not prefs.get("title"):
            from . import share as SH

            now = SH._title(project, cand, E.load(project), P.load())  # what it went out with (plan / typed / AI)
            if now:
                E.set_clip_prefs(project, cid, title=str(now))
    elif prefs.get("title") and " ".join(prefs["title"].split()) in opts:
        E.set_clip_prefs(project, cid, title=None)
    want_desc = bool((body or {}).get("description"))
    if want_desc:  # the typed description goes too, so the new one shows (a typed title stays)
        from . import multipost as M

        M.save_clip_store(project, cid, drafts={"youtube": {"description": None}})
    job = A.submit_titles(project.id, cid, description=want_desc).to_dict()
    return {"ai": {"state": "writing", "job": job["id"]}, "job": job}


@router.post("/api/easy/clips/{project_id}/{cid}/nudge")
def api_nudge(project_id: str, cid: str, body: dict) -> dict:
    """One tap: start 3 s earlier / end 3 s later / short / long version / back to the smart cut."""
    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    cand = A._cand(project, cid)
    action = str((body or {}).get("action") or "")
    if action not in (*shaping.NUDGES, "auto"):
        raise ClipShiftError(f"Unknown change '{action}'.")
    hl = _hl(project)
    mode = hl.get("mode") or project.load_meta().get("mode") or "gaming"
    review = state.load_review(project, hl)
    data = E.load(project)
    sh = shape_of(data, cid)
    eff = state.effective_cand(cand, review)
    if action == "auto":
        s, e = (sh["start"], sh["end"]) if sh else (cand["start"], cand["end"])
    else:
        duration = float(project.load_meta().get("duration") or eff["end"])
        lo, hi = shaping.limits(project, cand, hl, duration)
        ar = shaping.around(project, cand, eff["start"], eff["end"], mode)
        tgt = (sh or {}).get("target") or shaping.target(mode, cand)
        s, e = shaping.nudge(ar, cand, eff["start"], eff["end"], action, tgt, lo, hi)
        if abs(s - eff["start"]) < 0.05 and abs(e - eff["end"]) < 0.05:
            raise ClipShiftError("This clip can't move further that way.",
                                   "It already touches the next clip or the end of the video.")
    edits = {**review["edits"], cid: shaping.edit_for(cand, s, e, review["edits"].get(cid))}
    state.save_review(project, {"edits": edits})
    ensure_renders(project, auto=False, only=cid, explicit=True)
    return view(project)


def caption_words(project: Project, cand: dict, review: dict) -> list[dict]:
    """The clip's caption words as the render shows them (AI + your fixes), swears masked."""
    from ..edit import profanity, proof
    from ..edit.plan import transcript_words

    eff = state.effective_cand(cand, review)
    words, lang = transcript_words(project, eff["start"], eff["end"])
    mine = dict(eff["edit"].get("captions") or {})
    fixed = proof.fix_words(words, lang, {**proof.cached_fixes(project, cand["id"]), **mine},
                            vocab=proof.project_vocab(project, lang))
    swear = set(profanity.find_words(words, lang))
    out = []
    for i, (w, f) in enumerate(zip(words, fixed)):
        k = proof.key(w)
        out.append({"key": k, "word": profanity.mask(f["word"]) if i in swear else f["word"],
                    "start": round(w["start"], 2), "mine": k in mine, "swear": i in swear})
    return out


@router.get("/api/easy/clips/{project_id}/{cid}/captions")
def api_captions(project_id: str, cid: str) -> dict:
    A = _app()
    project = _project(project_id)
    cand = A._cand(project, cid)
    return {"words": caption_words(project, cand, state.load_review(project))}


@router.post("/api/easy/clips/{project_id}/{cid}/captions")
def api_caption_fix(project_id: str, cid: str, body: dict) -> dict:
    """Tap a wrong caption word, type it right: this clip is fixed (and made again) and the
    mistake is learned for every later clip."""
    from ..edit import proof
    from ..edit.plan import transcript_words

    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    cand = A._cand(project, cid)
    key, new = str((body or {}).get("key") or ""), " ".join(str((body or {}).get("word") or "").split())
    if not new:
        raise ClipShiftError("Type the right word.", "To hide a word, cut it in Pro mode's transcript editor.")
    if len(new) > 40:
        raise ClipShiftError("That's too long for one caption word.")
    review = state.load_review(project)
    eff = state.effective_cand(cand, review)
    words, lang = transcript_words(project, eff["start"], eff["end"])
    orig = next((w for w in words if proof.key(w) == key), None)
    if orig is None:
        raise ClipShiftError("This word isn't in the clip any more.", "Close the sheet and open it again.")
    if next((x for x in caption_words(project, cand, review) if x["key"] == key), {}).get("swear"):
        raise ClipShiftError("Bleeped words can't be retyped here.", "Pro mode's swear list decides what gets bleeped.")
    cur = dict(review["edits"].get(cid) or {})
    caps = dict(cur.get("captions") or {})
    if new == orig["word"]:
        caps.pop(key, None)
        learned = None
    else:
        caps[key] = new
        from .. import vocab as vocab_mod

        learned = proof.learn(orig["word"], new, lang, vocab_mod.project_game(project))
    cur["captions"] = caps
    state.save_review(project, {"edits": {**review["edits"], cid: cur}})
    ensure_renders(project, auto=False, only=cid, explicit=True)
    return {"words": caption_words(project, cand, state.load_review(project)), "learned": learned}


@router.post("/api/easy/clips/{project_id}/{cid}/vote")
def api_vote(project_id: str, cid: str, body: dict) -> dict:
    """👍 / 👎 on a whole clip (0 = take it back): future picks learn the creator's taste."""
    from .. import taste

    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    cand = A._cand(project, cid)
    try:
        value = int((body or {}).get("value") or 0)
    except (TypeError, ValueError):
        raise ClipShiftError("A vote is 1, -1 or 0.") from None
    hl = _hl(project)
    taste.vote(project.id, cand, hl.get("mode") or project.load_meta().get("mode") or "gaming", value)
    return view(project)


@router.post("/api/easy/projects/{project_id}/smart")
def api_smart(project_id: str, body: dict | None = None) -> dict:
    """Older projects: switch Easy 2.0's smart cuts on (or off) for this project."""
    project = _project(project_id)
    E.save(project, v2=(body or {}).get("on") is not False, easy=True)
    if not pipeline_busy(project.id):
        ensure_renders(project, auto=False, explicit=True)
    return view(project)


@router.post("/api/easy/clips/{project_id}/{cid}/discard")
def api_discard(project_id: str, cid: str) -> dict:
    A = _app()
    project = _project(project_id)
    state.refuse_first_look(project)  # 1.2.98: a first-look clip is only watched
    A._cand(project, cid)
    review = state.load_review(project)
    state.save_review(project, {"rejected": list(dict.fromkeys([*review["rejected"], cid])),
                                "accepted": [c for c in review["accepted"] if c != cid]})
    if not pipeline_busy(project.id):
        ensure_renders(project, auto=False, keep_existing=True)  # the next best clip moves up into the grid
    return view(project)


@router.post("/api/easy/clips/{project_id}/{cid}/upload")
def api_upload(project_id: str, cid: str, body: dict | None = None) -> dict:
    when = (body or {}).get("when")
    when = when if when in E.WHEN else E.settings()["upload_when"]
    if (body or {}).get("remember") is not False:
        E.save_settings({"upload_when": when})
    return upload(_project(project_id), cid, when)


@router.post("/api/easy/upload")
def api_upload_many(body: dict) -> dict:
    """"Upload selected": now while today has room, the rest on the automatic plan."""
    when = body.get("when") if body.get("when") in E.WHEN else E.settings()["upload_when"]
    results = []
    for c in body.get("clips") or []:
        pid, cid = str(c.get("project_id") or ""), str(c.get("clip_id") or "")
        try:
            results.append({"project_id": pid, "clip_id": cid, **upload(_project(pid), cid, when)})
        except ClipShiftError as exc:
            if getattr(exc, "code", None) == "not_connected":
                raise
            results.append({"project_id": pid, "clip_id": cid, "status": "error", "error": exc.message})
    return {"results": results}


@router.post("/api/easy/clips/{project_id}/{cid}/download")
def api_download(project_id: str, cid: str, request: Request) -> dict:
    res = download(_project(project_id), cid)
    if E.settings()["open_folder"] and _app()._is_local(request):
        res["opened"] = E.open_folder(Path(res["folder"]))
    return res


@router.post("/api/easy/projects/{project_id}/download")
def api_download_all(project_id: str, request: Request, body: dict | None = None) -> dict:
    """"Download all": every ready clip on the grid (+ one .zip when asked)."""
    project = _project(project_id)
    data = E.load(project)
    clips = state.load_clips(project)
    folder = None
    files: list[str] = []
    done = 0
    for c in _top(project, data):
        if c["id"] not in clips:
            continue
        res = download(project, c["id"])
        folder = Path(res["folder"])
        files += res["files"]
        done += 1
    if not done or folder is None:
        raise ClipShiftError("No clip is ready yet.")
    zip_name = None
    if (body or {}).get("zip"):
        zp = folder / f"{E.safe_name(project.load_meta().get('title') or project.id, 60)}.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:  # MP4s don't compress
            for name in files:
                z.write(folder / name, name)
        zip_name = zp.name
    out = {"folder": str(folder), "files": files, "count": done, "zip": zip_name}
    if E.settings()["open_folder"] and _app()._is_local(request):
        out["opened"] = E.open_folder(folder)
    return out


@router.get("/api/easy/digest")
def api_digest() -> dict:
    """The weekly digest: published, views, the best one, what worked, one suggestion."""
    from .. import digest

    return digest.weekly()


@router.get("/api/easy/library")
def api_library() -> dict:
    """Three tabs: ready (rendered, not planned), planned, live (with views)."""
    from . import multipost as M, publishing as pub

    lib = pub.library_view()
    tabs: dict[str, list] = {"ready": [], "planned": [], "live": []}
    for r in lib["rows"]:
        row = {k: r.get(k) for k in ("key", "project_id", "project_title", "clip_id", "title", "duration",
                                     "viral_label", "status", "step", "date", "publish_at", "error", "channel")}
        row["url"] = (r.get("upload") or {}).get("url")
        row["views"] = (r.get("upload") or {}).get("views")
        row["job"] = r.get("job")
        posts = r.get("platforms") or {}
        row["posts"] = posts or None
        st = {(posts.get(p) or {}).get("status") for p in M.PLATFORMS} if posts else set()
        if r["status"] in ("published", "locked") or "published" in st:  # 1.2.36: out on any platform
            if "published" in st and not row["views"]:
                row["views"] = posts.get("total_views")
            tabs["live"].append(row)
        elif r["status"] in ("scheduled", "failed") or st & {"scheduled", "failed", "preparing", "uploading", "processing"}:
            tabs["planned"].append(row)
        elif r.get("rendered"):
            tabs["ready"].append(row)
    tabs["live"].sort(key=lambda r: r.get("date") or "", reverse=True)
    return {"tabs": tabs, "youtube": lib["youtube"]}


def _tpl_titles(project: Project, c: dict, lang: str | None) -> list[str]:
    """1.2.53: titles without the LLM (slow PC / LLM off / not analysed yet), never raw text only."""
    try:
        from .. import languages
        from ..titles import banks, templates

        game = banks.project_game(project)
        return templates.titles(c, game.get("name") if game.get("known") else None,
                                languages.content_language(None, project))
    except Exception:  # noqa: BLE001 - a title idea must never break the clip grid
        return []


def _pc_note() -> dict | None:
    """1.2.53: "This PC is a bit slow, clips will take longer." (+ is the Light preset on)."""
    try:
        from .. import perf

        m = perf.machine()
        if not perf.is_weak(m):
            return None
        return {"slow": True, "light": perf.light(m), "reasons": perf.weak_reasons(m)}
    except Exception:  # noqa: BLE001
        return None

