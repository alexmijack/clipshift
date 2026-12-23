"""API of the retention features (1.2.5): story clips and the AI's polish of a seamless loop.
Included by app.py (before its /api 404). polish-1: the A/B hook variants + hook test are gone."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.responses import FileResponse

from .. import config
from .. import story as story_mod
from ..clips import ClipOptions, Facecam, first_sentence
from ..errors import ClipShiftError
from . import state
from .jobs import Job

router = APIRouter()


def _app():
    from . import app as appmod  # lazy: app.py imports this module

    return appmod


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ===================================================================== stories


def submit_story(project_id: str, lang: str | None = None) -> Job:
    A = _app()
    jobs = A.jobs

    def run(job: Job):
        from .. import llm

        project = A.get_project(project_id)
        jobs.update(job, stage="story_ideas", progress=None)

        def progress(stage: str) -> None:
            jobs.update(job, stage=stage, progress=None)

        if A.llm_available():
            with llm.lazy_session() as model:
                data = story_mod.propose(project, model, lang, on_progress=progress)
        else:
            data = story_mod.propose(project, None, lang, on_progress=progress)
        return {"stories": len(data["stories"]), "reason": data.get("reason")}

    return jobs.submit("story", "gpu", project_id, {"lang": lang}, run, key=f"story:{project_id}", front=True)


def submit_story_render(project_id: str, sid: str, job_id: str | None = None, attempt: int = 1) -> Job:
    A = _app()
    jobs = A.jobs
    project = A.get_project(project_id)
    st = story_mod.get(project, sid)

    def run(job: Job):
        project = A.get_project(project_id)
        st = story_mod.get(project, sid)
        review = state.load_review(project)
        opts = ClipOptions.from_dict(review["options"])
        facecam = Facecam.from_dict(review.get("facecam"))
        dest = project.dir / "stories" / f"{sid}.mp4"
        jobs.update(job, stage="rendering", progress=0.0)
        res = story_mod.render(project, st, opts, facecam, dest,
                               on_progress=lambda s: jobs.update(job, progress=min(1.0, s / max(st["duration"], 0.1))))
        data = story_mod.load(project)
        for s in data["stories"]:
            if s["id"] == sid:
                s["render"] = {"file": dest.name, "rendered_at": _now(), "size_bytes": res.size_bytes,
                               "encoder": res.encoder, "seconds": round(res.seconds, 1), "info": res.info}
        story_mod.save(project, data)
        return {"story": sid, "duration": res.info["duration"], "lufs": res.info["lufs"]}

    params = {"story_id": sid, "title": st.get("title") or sid, "duration": st["duration"],
              "project_title": project.load_meta().get("title") or project_id}
    return jobs.submit("story_render", "gpu", project_id, params, run, key=f"story_render:{project_id}:{sid}",
                       persist=True, job_id=job_id, attempt=attempt)


def _story_view(project, s: dict, lang: str | None) -> dict:
    out = {**s, "cut_text": story_mod.cut_text(project, s, lang)}
    r = s.get("render")
    if r and not (project.dir / "stories" / r["file"]).is_file():
        out["render"] = None
    return out


@router.get("/api/projects/{project_id}/stories")
def api_stories(project_id: str) -> dict:
    A = _app()
    project = A._project(project_id)
    data = story_mod.load(project)
    lang = project.load_meta().get("language")
    if project.transcript_path.is_file():

        lang = project.load_transcript().get("language") or lang
    active = next((j.to_dict() for j in A.jobs.for_project(project_id)
                   if j.kind in ("story", "story_render") and j.status in ("queued", "running")), None)
    return {**data, "stories": [_story_view(project, s, lang) for s in data["stories"]],
            "llm": A.llm_available(), "job": active, "limits": {"min": story_mod.MIN_TOTAL, "max": story_mod.MAX_TOTAL}}


@router.post("/api/projects/{project_id}/stories")
def api_story_propose(project_id: str, body: dict | None = None) -> dict:
    A = _app()
    project = A._project(project_id)
    if not (project.dir / "highlights.json").is_file():
        raise ClipShiftError("Find the highlights first; stories are built from them.")
    return submit_story(project_id, (body or {}).get("lang") or None).to_dict()


@router.put("/api/projects/{project_id}/stories/{sid}")
def api_story_update(project_id: str, sid: str, body: dict) -> dict:
    project = _app()._project(project_id)
    s = story_mod.update(project, sid, body or {})
    return _story_view(project, s, None)


@router.delete("/api/projects/{project_id}/stories/{sid}")
def api_story_delete(project_id: str, sid: str) -> dict:
    return {"removed": story_mod.delete(_app()._project(project_id), sid)}


@router.post("/api/projects/{project_id}/stories/{sid}/render")
def api_story_render(project_id: str, sid: str) -> dict:
    return submit_story_render(project_id, sid).to_dict()


@router.get("/api/projects/{project_id}/stories/{sid}/video")
def api_story_video(project_id: str, sid: str, download: bool = False):
    project = _app()._project(project_id)
    s = story_mod.get(project, sid)
    path = project.dir / "stories" / f"{sid}.mp4"
    if not s.get("render") or not path.is_file():
        raise ClipShiftError("Render this story first.")
    name = f"{project.id}_story_{sid}.mp4" if download else None
    return FileResponse(path, media_type="video/mp4", filename=name)


# ===================================================================== A/B hooks


# ===================================================================== seamless loop: the AI's polish


def polish_memes(project, cand: dict, opts: ClipOptions) -> None:
    """Before a render with meme effects: the local AI writes the short captions in the output
    language (cached per clip). Without the AI the built-in phrases are used."""
    if getattr(opts, "memes", "off") == "off" or config.get("llm_enabled") is False or not _app().llm_available():
        return
    from .. import llm
    from ..edit import fx

    if not fx.needs_captions(project, cand) or fx.cached_captions(project, cand):
        return
    try:
        with llm.lazy_session() as model:
            fx.write_captions(project, cand, model)
    except ClipShiftError:
        pass


def polish_loop(project, cand: dict, opts: ClipOptions, max_len: float | None = None) -> None:
    """Before a loop render: let the local AI pick the seam and write a loop hook (cached;
    without the AI, or when it fails, the signal-based seam is used)."""
    A = _app()
    if not opts.loop or config.get("llm_enabled") is False or not A.llm_available():
        return
    from .. import llm
    from ..edit import loop

    spoken = project.load_transcript().get("language") if project.transcript_path.is_file() else None
    pub = cand.get("publish") or {}
    hook = opts.hook_text or pub.get("hook_text") or first_sentence(cand.get("text") or "")
    deleted = [(float(a), float(b)) for a, b in (cand.get("edit") or {}).get("deleted") or []]
    try:
        with llm.lazy_session() as model:
            loop.ai_polish(project, float(cand["start"]), float(cand["end"]), model, lang=pub.get("language") or spoken or "en",
                           hook_text=hook, max_len=float(max_len or loop.DEFAULT_MAX_SECONDS), deleted=deleted)
    except ClipShiftError:
        pass
