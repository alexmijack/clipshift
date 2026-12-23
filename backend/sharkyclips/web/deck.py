"""1.2.90 Swipe to pick: go through a project's clips one card at a time.

The deck (GET /api/deck/{project}) is every clip of the project that isn't shared anywhere yet (the
Share board's "not_shared" cards: nothing posted, planned or on its way), best score first. Each swipe
is one decision, stored at once in <project>/deck.json, so leaving half-way loses nothing and the
deck opens again where you stopped:

    pick  -> "to share": the summary's one Share button opens the normal share sheet with these clips
    skip  -> only a mark. Nothing is deleted, no file is touched; the Share board's "Skipped" filter
             lists them and "Bring back" takes the mark away

    {"v": 1, "decisions": {cid: {"d": "pick" | "skip", "at": iso}}, "log": [cid, ...]}

"log" is the order of the decisions: Undo (POST .../undo, Ctrl+Z, many steps) takes the last one back.

A swipe never starts a render or any other job: this module only reads the board and writes deck.json
(test_swipe_deck.py counts the render jobs). Clips are rendered when they are shared, by the normal
share path (web/share.py -> multipost), under the normal rules.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Body

from ..errors import ClipShiftError
from ..project import Project, read_json_shared, write_json_atomic

router = APIRouter()

FILE = "deck.json"
DECISIONS = ("pick", "skip")
LOG_MAX = 500

_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(project: Project) -> dict:
    d = read_json_shared(project.dir / FILE, default=None)
    if not isinstance(d, dict):
        d = {}
    dec = {str(k): v for k, v in (d.get("decisions") or {}).items()
           if isinstance(v, dict) and v.get("d") in DECISIONS}
    log = [str(c) for c in d.get("log") or [] if str(c) in dec]
    return {"v": 1, "decisions": dec, "log": log}


def _save(project: Project, d: dict) -> None:
    d["log"] = d["log"][-LOG_MAX:]
    write_json_atomic(project.dir / FILE, d)


def decisions(project: Project) -> dict[str, str]:
    """cid -> "pick" | "skip" (the Share board shows them: the "Skipped" filter)."""
    return {cid: v["d"] for cid, v in load(project)["decisions"].items()}


def _score(card: dict) -> tuple:
    s = card.get("viral_score")
    return (s is None, -(s or 0), card.get("rank") or 0)


def deck(project: Project) -> dict:
    """The cards to swipe: not shared anywhere yet, best score first, with each one's decision."""
    from . import share

    b = share.board(project)
    dec = decisions(project)
    cards = [{**c, "decision": dec.get(c["id"])} for c in b["clips"] if c["status"]["kind"] == "not_shared"]
    cards.sort(key=_score)
    log = [cid for cid in load(project)["log"] if any(c["id"] == cid for c in cards)]
    picked = sum(1 for c in cards if c["decision"] == "pick")
    skipped = sum(1 for c in cards if c["decision"] == "skip")
    nxt = next((i for i, c in enumerate(cards) if not c["decision"]), len(cards))
    return {"project_id": project.id, "title": b["title"], "cards": cards, "log": log,
            "picked": picked, "skipped": skipped, "position": nxt, "total": len(cards),
            "language": b.get("language")}


def decide(project: Project, cid: str, what: str) -> dict:
    if what not in DECISIONS:
        raise ClipShiftError("Swipe right to pick or left to skip.")
    _known(project, cid)
    with _lock:
        d = load(project)
        d["decisions"][cid] = {"d": what, "at": _now()}
        d["log"] = [c for c in d["log"] if c != cid] + [cid]
        _save(project, d)
    return _counts(project)


def check(project: Project, cids: list[str], on: bool) -> dict:
    """1.2.102: the Share board's tick boxes (one clip or "Select all / none"): tick = "pick", untick =
    "skip" (the same decisions Quick pick makes; a clip shows ticked or not, nothing is deleted)."""
    from . import state

    hl = state.load_highlights(project) or {}
    state.refuse_first_look(project, hl)
    known = {c.get("id") for c in hl.get("candidates") or []}
    cids = [c for c in dict.fromkeys(cids) if c in known]
    if not cids:
        raise ClipShiftError("This clip isn't there any more.", "Reload the page.")
    # 1.2.112: before anything is decided the best clip comes ticked by itself (share.mark_checked). The first
    # own tick keeps that one as a real pick: it used to lose its tick as soon as another clip was ticked, so
    # "Select all" was never all and the next click on the button did the opposite.
    best = None if load(project)["decisions"] else _ticked_by_default(project)
    with _lock:
        d = load(project)
        if best and best not in cids and not d["decisions"]:
            d["decisions"][best] = {"d": "pick", "at": _now()}
        for cid in cids:
            d["decisions"][cid] = {"d": "pick" if on else "skip", "at": _now()}
        d["log"] = [c for c in d["log"] if c not in cids] + cids
        _save(project, d)
    return _counts(project)


def _ticked_by_default(project: Project) -> str | None:
    """The one clip ticked only because nothing is decided yet (no high score at all); None: there is none."""
    from . import share

    cards = [c for c in share.board(project)["clips"] if c["status"]["kind"] == "not_shared"]
    on = [c for c in cards if c["checked"]]
    if len(on) != 1 or on[0]["manual"] or (on[0]["viral_score"] or 0) >= share.HIGH_SCORE:
        return None  # ticked by its own score: that tick stays whatever is decided for the others
    return on[0]["id"]


def undo(project: Project) -> dict:
    """Takes the last decision back; returns which clip it was (None: nothing to undo)."""
    with _lock:
        d = load(project)
        cid = d["log"].pop() if d["log"] else None
        if cid is not None:
            d["decisions"].pop(cid, None)
            _save(project, d)
    return {"undone": cid, **_counts(project)}


def restore(project: Project, cids: list[str]) -> dict:
    """"Bring back" on the Share board: the skip mark goes, the clip is back in the deck."""
    with _lock:
        d = load(project)
        for cid in cids:
            d["decisions"].pop(cid, None)
        d["log"] = [c for c in d["log"] if c not in cids]
        _save(project, d)
    return _counts(project)


def again(project: Project) -> dict:
    """"Go through again": every decision of the clips still in the deck is forgotten."""
    with _lock:
        _save(project, {"v": 1, "decisions": {}, "log": []})
    return _counts(project)


def _known(project: Project, cid: str) -> None:
    from . import state

    hl = state.load_highlights(project) or {}
    state.refuse_first_look(project, hl)
    if not any(c.get("id") == cid for c in hl.get("candidates") or []):
        raise ClipShiftError("This clip isn't there any more.", "Close the cards and open them again.")


def _counts(project: Project) -> dict:
    dec = decisions(project)
    return {"picked": sum(1 for v in dec.values() if v == "pick"),
            "skipped": sum(1 for v in dec.values() if v == "skip"), "log": load(project)["log"]}


def _project(pid: str) -> Project:
    from . import app as appmod

    return appmod.get_project(pid)


@router.get("/api/deck/{project_id}")
def api_deck(project_id: str) -> dict:
    return deck(_project(project_id))


@router.post("/api/deck/{project_id}/decide")
def api_decide(project_id: str, body: dict | None = Body(default=None)) -> dict:
    b = body or {}
    return decide(_project(project_id), str(b.get("clip_id") or ""), str(b.get("decision") or ""))


@router.post("/api/deck/{project_id}/check")
def api_check(project_id: str, body: dict | None = Body(default=None)) -> dict:
    b = body or {}
    cids = [str(c) for c in b.get("clips") or [] if isinstance(c, str | int)][:500]
    return check(_project(project_id), cids, b.get("on") is not False)


@router.post("/api/deck/{project_id}/undo")
def api_undo(project_id: str) -> dict:
    return undo(_project(project_id))


@router.post("/api/deck/{project_id}/restore")
def api_restore(project_id: str, body: dict | None = Body(default=None)) -> dict:
    cids = [str(c) for c in (body or {}).get("clips") or [] if isinstance(c, str | int)]
    return restore(_project(project_id), cids)


@router.post("/api/deck/{project_id}/again")
def api_again(project_id: str) -> dict:
    return again(_project(project_id))
