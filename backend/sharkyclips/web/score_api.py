"""1.2.94 "Why this score?" (scorewhy.py): the score badge's panel.

GET  /api/projects/{pid}/clips/{cid}/score   the parts, the one-line summary, where the signals came from
     and at most one suggestion (a trim / extend button that really raises the score). Asked only when the
     panel opens: the cards carry just the number.
POST /api/projects/{pid}/clips/{cid}/score   "Score it" for a clip made by hand: the same parts. When the
     clip has no AI ratings yet, its analysis runs once (the same job as for the found clips).
The suggestion is applied by the card's own button (POST /api/easy/clips/{pid}/{cid}/nudge {action}).
"""

from __future__ import annotations

from fastapi import APIRouter

from .. import easy as E
from .. import scorewhy
from ..errors import ClipShiftError
from . import state

router = APIRouter()


def _app():
    from . import app as appmod  # lazy: app.py imports this module

    return appmod


def view(project, cid: str) -> dict:
    A = _app()
    cand = A._cand(project, cid)
    hl = state.load_highlights(project) or {}
    review = state.load_review(project, hl)
    data = E.load(project)
    mode = hl.get("mode") or project.load_meta().get("mode") or "gaming"
    eff = state.effective_cand(cand, review)
    manual = bool(cand.get("manual"))
    scored = scorewhy.scored_by_hand(data, cid)
    out = {"clip_id": cid, "manual": manual, "scored": scored, "mode": mode,
           "start": eff["start"], "end": eff["end"], "duration": eff["duration"]}
    if manual and not scored:
        return {**out, "available": False, "reason": "manual"}
    ex = scorewhy.explain(cand, mode, float(eff["duration"]), hl)
    if ex is None:
        return {**out, "available": False, "reason": "no_ai", "ai": A.llm_available()}
    return {**out, "available": True, **ex, "sources": scorewhy.sources(cand, hl),
            "suggestion": scorewhy.suggestion(project, cand, hl, review, mode, data, ex)}


@router.get("/api/projects/{project_id}/clips/{cid}/score")
def api_score(project_id: str, cid: str) -> dict:
    return view(_app()._project(project_id), cid)


@router.post("/api/projects/{project_id}/clips/{cid}/score")
def api_score_it(project_id: str, cid: str) -> dict:
    A = _app()
    project = A._project(project_id)
    cand = A._cand(project, cid)
    if not cand.get("manual"):
        return {**view(project, cid), "job": None}
    E.set_clip_prefs(project, cid, scored=True)
    hl = state.load_highlights(project) or {}
    if scorewhy.inputs(cand, hl) is not None:
        return {**view(project, cid), "job": None}
    if not A.llm_available():
        E.set_clip_prefs(project, cid, scored=False)
        raise ClipShiftError("The AI isn't available right now, so this clip can't be scored.",
                               "Start the AI in Settings, then tap \"Score it\" again.")
    lang = None  # 1.2.99: the project's language now, never the old analysis' one
    job = A.submit_analyze(project.id, lang=lang, ranks=[cand["rank"]]).to_dict()
    return {**view(project, cid), "job": job}
