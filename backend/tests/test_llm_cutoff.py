"""#44: an LLM answer cut off at the token limit ("Unterminated string") no longer ends the run.

Cut-off JSON is repaired when it can be; otherwise the retry gets twice the room and asks for short
texts (not the same long answer again). When the AI still can't answer, the clip gets safe titles.
"""

from __future__ import annotations

import json

from sharkyclips import analyze, llm
from sharkyclips.errors import ClipShiftError
from sharkyclips.jsonfix import repair_json

SCHEMA = {"type": "object", "required": ["title", "tags"],
          "properties": {"title": {"type": "string", "minLength": 3}, "tags": {"type": "array", "items": {"type": "string"}}}}


class _Resp:
    ok = True

    def __init__(self, content: str, reason: str = "stop"):
        self._d = {"message": {"content": content}, "done_reason": reason, "eval_count": 10}

    def json(self):
        return self._d


class _Http:
    exceptions = type("E", (), {"Timeout": TimeoutError})

    def __init__(self, answers):
        self.answers = list(answers)
        self.bodies = []

    def post(self, url, json=None, timeout=None):  # noqa: A002
        self.bodies.append(json)
        return self.answers.pop(0)


def _model(monkeypatch, answers) -> tuple[llm.LLM, _Http]:
    http = _Http(answers)
    monkeypatch.setattr(llm, "_http", lambda: http)
    m = llm.LLM("test-model", 2048)
    monkeypatch.setattr(m, "_safe_point", lambda: None)
    return m, http


def test_repair_closes_strings_lists_and_objects():
    assert repair_json('{"title": "Big win", "tags": ["a", "b') == {"title": "Big win", "tags": ["a", "b"]}
    assert repair_json('{"title": "x", "tags": [], "extra') == {"title": "x", "tags": []}
    assert repair_json('{"a": "q\\"x') == {"a": 'q"x'}
    assert repair_json("not json") is None


def test_cut_off_answer_is_repaired_without_a_second_call(monkeypatch):
    m, http = _model(monkeypatch, [_Resp('{"title": "Clutch round", "tags": ["fps", "clu', "length")])
    assert m.json("sys", "p", SCHEMA) == {"title": "Clutch round", "tags": ["fps", "clu"]}
    assert len(http.bodies) == 1


def test_unrepairable_cut_gets_more_room_and_a_short_answer(monkeypatch):
    m, http = _model(monkeypatch, [_Resp('{"title": "A', "length"),  # repaired, but too short for the schema
                                   _Resp(json.dumps({"title": "Clutch round", "tags": []}))])
    assert m.json("sys", "p", SCHEMA, num_predict=1800)["title"] == "Clutch round"
    assert http.bodies[1]["options"]["num_predict"] == 3600
    assert "cut off" in http.bodies[1]["messages"][-1]["content"]
    assert all(msg["role"] != "assistant" for msg in http.bodies[1]["messages"]), "the cut answer isn't sent back"


def test_the_clip_keeps_safe_titles_when_the_ai_never_answers(monkeypatch):
    def broken(*a, **k):
        raise ClipShiftError("The LLM kept giving invalid answers: not valid JSON (Unterminated string)")

    monkeypatch.setattr(analyze, "_write_titles", broken)
    c = {"rank": 1, "start": 0.0, "end": 20.0, "text": "what a clutch in the last round of the match"}
    j = analyze._neutral_judgement(c, {"id": None, "name": "Valorant"}, "gaming")
    assert j["game_or_topic"] == "Valorant" and len(j["what_happens"]) >= 10
    tw = analyze._safe_write_titles(None, {"title": "stream"}, "gaming", c, {"segments": []}, "en", j, None, [],
                                    game={"id": None, "name": "Valorant"}, facts={})
    assert tw["titles"], "safe titles instead of a skipped clip"
    assert tw["cover_text"] == "" and tw["checks"].get("fallback")
