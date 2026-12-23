"""My style template API (1.2.63): Settings > My style (toggle, social block, channel tag, title
words, series numbers), Regenerate per field, and a project's episode number."""

from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException

from ..errors import ClipShiftError
from ..project import get_project
from ..titles import mytemplate

router = APIRouter()
FIELDS = ("title", "description", "hashtags")


def _project(project_id: str):
    import re

    if not re.fullmatch(r"[A-Za-z0-9_.-]+", project_id or ""):
        raise HTTPException(404, "No such project")
    try:
        project = get_project(project_id)
    except ClipShiftError:
        raise HTTPException(404, "No such project") from None
    if project.id != project_id:  # 1.2.123: the exact id, never a prefix (as in app._project)
        raise HTTPException(404, "No such project")
    return project


def _view() -> dict:
    t = mytemplate.load()
    return {"template": t, "exists": mytemplate.exists(), "strings": mytemplate.STRINGS.get(t["lang"]) or {},
            "games": [{"id": k, "name": v["name"], "story": bool(v.get("story"))} for k, v in mytemplate.GAMES.items()],
            "limits": {"title": mytemplate.TITLE_LIMIT, "options": mytemplate.TITLE_OPTIONS,
                       "hashtags": [mytemplate.HASHTAGS_MIN, mytemplate.HASHTAGS_MAX]}}


@router.get("/api/mystyle/template")
def api_template() -> dict:
    return _view()


@router.put("/api/mystyle/template")
def api_template_put(body: dict | None = Body(default=None)) -> dict:
    mytemplate.save(body or {})
    return _view()


# ------------------------------------------------------------------ 1.2.123: the creator's own style guide


def _guide_view() -> dict:
    from ..titles import guide

    g = guide.load()
    return {"exists": bool(g), "enabled": bool(g and g.get("enabled")), "summary": guide.summary(g) if g else None}


def _guide_text(body: dict) -> tuple[str, str]:
    from ..titles import guide

    text = body.get("text")
    if not isinstance(text, str):
        raise HTTPException(400, "No text")
    if len(text.encode("utf-8", errors="replace")) > guide.MAX_BYTES:
        raise ClipShiftError("This file is too big for a style guide.", "Use a .md or .txt file under 250 KB.")
    name = str(body.get("name") or "")[:120]
    if name and not name.lower().endswith((".md", ".txt", ".markdown")):
        raise ClipShiftError("Only .md or .txt files can be a style guide.")
    return text, name


@router.get("/api/mystyle/guide")
def api_guide() -> dict:
    return _guide_view()


@router.post("/api/mystyle/guide/preview")
def api_guide_preview(body: dict | None = Body(default=None)) -> dict:
    """What the app would read from this file (nothing is saved). The file is data only."""
    from ..titles import guide

    text, name = _guide_text(body or {})
    try:
        g = guide.parse(text, name)
    except ValueError as exc:
        raise _guide_error(exc) from None
    return {"summary": guide.summary(g)}


def _guide_error(exc: ValueError) -> ClipShiftError:
    if str(exc) == "not_turkish":  # 1.2.123: My style follows a guide written in Turkish (Turkish texts) for now
        return ClipShiftError("For now a style file has to be written in Turkish.",
                                "Your texts in other languages are written as before.")
    return ClipShiftError("Nothing usable was found in this file.", "Upload your style guide as a .md or .txt file.")


@router.post("/api/mystyle/guide")
def api_guide_save(body: dict | None = Body(default=None)) -> dict:
    """Saves the confirmed file (the style folder is backed up first) and switches My style on."""
    from ..titles import guide

    text, name = _guide_text(body or {})
    try:
        g = guide.parse(text, name)
    except ValueError as exc:
        raise _guide_error(exc) from None
    guide.save(g, enabled=body.get("enabled") is not False)
    return _guide_view()


@router.put("/api/mystyle/guide")
def api_guide_switch(body: dict | None = Body(default=None)) -> dict:
    from ..titles import guide

    v = (body or {}).get("enabled")
    if not isinstance(v, bool):
        raise HTTPException(400, "enabled must be true or false")
    if not guide.exists():
        raise ClipShiftError("Upload your style file first.")
    guide.set_enabled(v)
    return _guide_view()


# ------------------------------------------------------------------ 1.2.123: "What happened in this match?"


def _story_view(project) -> dict:
    from ..analyze import story_of
    from ..project import read_json

    meta = project.load_meta()
    conflicts: list[dict] = []
    hl_path = project.dir / "highlights.json"
    if hl_path.is_file():
        try:
            hl = read_json(hl_path)
        except Exception:  # noqa: BLE001 - no conflicts shown then
            hl = {}
        for c in hl.get("candidates") or []:
            for x in ((c.get("publish") or {}).get("title_checks") or {}).get("conflicts") or []:
                if x not in conflicts:
                    conflicts.append(x)
        for x in ((hl.get("long_metadata") or {}).get("checks") or {}).get("conflicts") or []:
            if x not in conflicts:
                conflicts.append(x)
    from ..titles import guidewrite

    note = story_of(meta)
    level = {"penta": 5, "quadra": 4, "triple": 3, "double": 2}

    def still(x: dict) -> bool:  # saved with the texts: shown only while the current note still says it
        if x.get("kind") == "multikill":
            return level.get(str(x.get("story"))) in guidewrite.levels(note)
        return str(x.get("story")) in guidewrite.result_of(note)

    return {"text": note, "conflicts": [x for x in conflicts if still(x)][:2] if note else []}


@router.get("/api/projects/{project_id}/story")
def api_story(project_id: str) -> dict:
    return _story_view(_project(project_id))


@router.put("/api/projects/{project_id}/story")
def api_story_put(project_id: str, body: dict | None = Body(default=None)) -> dict:
    """Saves the note; the texts use it the next time they are written ("Write again")."""
    project = _project(project_id)
    text = (body or {}).get("text")
    if not isinstance(text, str):
        raise HTTPException(400, "text must be a string")
    meta = project.load_meta()
    from ..titles import guide

    clean = " ".join(guide.CTRL_RE.sub("", text).split())[:200]
    if clean:
        meta["story"] = clean
    else:
        meta.pop("story", None)
    project.save_meta(meta)
    return _story_view(project)


@router.post("/api/projects/{project_id}/candidates/{cid}/regenerate/{field}")
def api_regenerate_field(project_id: str, cid: str, field: str) -> dict:
    """Write one field of a clip's publish package again: title (AI job), description (AI job)
    or hashtags (instant, from the clip's facts)."""
    from .. import analyze
    from . import jobs
    from .app import llm_available, submit_titles

    if field not in FIELDS:
        raise HTTPException(404, "No such field")
    project = _project(project_id)
    if field == "hashtags":
        pub = analyze.regenerate_hashtags(project, cid)
        return {"field": field, "hashtags": pub.get("hashtags") or [], "description": pub.get("description")}
    if not llm_available():
        raise ClipShiftError("The local LLM isn't installed.", "Run: python cli.py doctor")
    if field == "title":
        return {"field": field, "job": submit_titles(project.id, cid).to_dict()}

    def run(job):
        jobs.update(job, stage="writing_description", progress=None)
        pub = analyze.regenerate_description(get_project(project.id), cid)
        return {"description": pub.get("description"), "clip_id": cid}

    job = jobs.submit("description", "gpu", project.id, {"clip_id": cid}, run, front=True)
    return {"field": field, "job": job.to_dict()}


@router.get("/api/projects/{project_id}/episode")
def api_episode(project_id: str) -> dict:
    from ..titles import banks

    project = _project(project_id)
    game = banks.project_game(project)
    gid = game.get("id") if game.get("known") else None
    ep = mytemplate.episode(project, gid, assign=False)
    return {"story": mytemplate.is_story(gid), "episode": ep, "game": game.get("name") or "",
            "enabled": mytemplate.load()["enabled"]}


@router.put("/api/projects/{project_id}/episode")
def api_episode_put(project_id: str, body: dict | None = Body(default=None)) -> dict:
    """{"n": 9} sets the episode number (null removes it); the series continues from it."""
    from ..titles import banks

    project = _project(project_id)
    game = banks.project_game(project)
    gid = game.get("id") if game.get("known") else None
    n = (body or {}).get("n")
    try:
        n = int(n) if n not in (None, "", 0) else None
    except (TypeError, ValueError):
        raise ClipShiftError("The episode number must be a whole number.") from None
    ep = mytemplate.set_episode(project, n, gid)
    return {"story": mytemplate.is_story(gid), "episode": ep, "game": game.get("name") or "",
            "enabled": mytemplate.load()["enabled"]}
