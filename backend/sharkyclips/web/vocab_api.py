"""Caption words (1.2.78), see vocab.py.

  GET /api/vocab?game=<id>&lang=<code>   your lists, the games, the learned fixes, and the built-in words
                                         of one game / language (shown, not editable)
  PUT /api/vocab                         {game: "all" | <game id>, terms: [...]}  one list, replaced
  PUT /api/vocab/corrections             {corrections: {wrong: right}}  the learned fixes, replaced
"""

from __future__ import annotations

from fastapi import APIRouter

from .. import config, languages, vocab
from ..edit import proof
from ..errors import ClipShiftError

router = APIRouter()


def _games() -> list[dict]:
    from ..game import gameprofiles

    out = [{"id": gid, "name": p.get("name") or gid} for gid, p in gameprofiles.all_profiles().items()]
    return sorted(out, key=lambda g: g["name"].casefold())


def _view(game: str | None, lang: str | None) -> dict:
    lang = lang if lang and languages.get(lang) else languages.content_language()
    v = vocab.build(game if game and game != "all" else None, lang)
    return {"games": _games(), "lists": vocab.user_lists(), "corrections": proof.corrections(),
            "game": game or "all", "lang": lang,
            "builtin": {"names": v.names, "slang": v.slang, "fixes": len(v.fixes)},
            "hints": v.hint_text()}


@router.get("/api/vocab")
def api_get(game: str | None = None, lang: str | None = None) -> dict:
    return _view(game, lang)


@router.put("/api/vocab")
def api_put(body: dict) -> dict:
    body = body or {}
    game = str(body.get("game") or "all")
    if game != "all" and game not in {g["id"] for g in _games()}:
        raise ClipShiftError(f"Unknown game '{game}'.")
    terms = vocab.clean_terms(body.get("terms") if isinstance(body.get("terms"), list) else [])
    raw = config.get("caption_vocab") or {}
    raw = dict(raw) if isinstance(raw, dict) else {}
    if terms:
        raw[game] = terms
    else:
        raw.pop(game, None)
    config.update(caption_vocab=raw)
    return _view(game, body.get("lang"))


@router.put("/api/vocab/corrections")
def api_corrections(body: dict) -> dict:
    got = (body or {}).get("corrections")
    if not isinstance(got, dict):
        raise ClipShiftError("Send the fixes as {wrong: right}.")
    clean = {}
    for k, v in got.items():
        k, v = " ".join(str(k).split())[:40].lower(), " ".join(str(v).split())[:40]
        if k and v and k != v.lower():
            clean[k] = v
    config.update(caption_corrections=dict(list(clean.items())[-500:]))
    return _view((body or {}).get("game"), (body or {}).get("lang"))
