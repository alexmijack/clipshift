"""1.2.109: title / description of a long video without a style of the creator's own (titles/longtext.py)."""

from __future__ import annotations

import pytest

from sharkyclips import config
from sharkyclips.analyze import too_similar
from sharkyclips.project import Project, write_json_atomic
from sharkyclips.titles import longtext, natural, profiles

M = {"champion": "Kayle", "result": "lose", "kills": 3, "deaths": 7, "assists": 8, "multi": ""}


class Model:
    def __init__(self, titles, body=""):
        self.titles, self.body, self.prompts = titles, body, []

    def json(self, system, prompt, schema, **kw):
        self.prompts.append(prompt)
        return {"titles": self.titles, "description": self.body}


def _write(model, lang="en", m=M, name="Kayle", event="", **kw):
    plain = longtext.plain_titles(m, "League of Legends", [name] if name else [], event, "my stream", lang)
    return longtext.write(model, system="", lang=lang, lang_label=lang, game_name="League of Legends", m=m, minutes=42.0,
                          moments=["A fight at the dragon"], allowed={"kayle", "league", "legends", "dragon"},
                          forbidden=lambda t: "Valorant" if "valorant" in t.lower() else None, rude=lambda t: "damn" in t,
                          too_similar=too_similar, plain=plain, name=name, event=event, **kw)


def test_only_right_and_natural_titles_stay():
    got = _write(Model(["I played Kayle and lost the game", "YOU WON'T BELIEVE THIS KAYLE GAME", "Is Kayle good, what do you think?",
                        "Kayle and a damn dragon fight", "The best Valorant game with Kayle", 'He said "go" and Kayle went in',
                        "I got 12 kills with Kayle today", "Kayle"],
                       "I played Kayle in a long match. We lost in the end. Watch for the dragon fight!"))
    assert got["titles"][0] == "I played Kayle and lost the game"
    assert not [t for t in got["titles"] if any(w in t.lower() for w in ("believe", "what do you think", "damn", "valorant", '"', "12 kills"))]
    assert got["body"] == "I played Kayle in a long match. We lost in the end."  # no "watch for ..."


def test_your_champion_and_the_big_moment_lead():
    got = _write(Model(["The other team played well today"]), event="Pentakill")
    assert got["titles"][0] == "Kayle, pentakill | League of Legends"
    got = _write(Model(["The other team played well today"]))
    assert "Kayle" in got["titles"][0] and "The other team played well today" in got["titles"]
    other = _write(Model(["I played Kayle and lost the game"], "I played Darius in this match. It was a long one."))
    assert "Darius" not in other["body"] and "Kayle" in other["body"]
    ev = [{"key": "lol_shutdown", "label": "Shutdown"}, {"key": "lol_pentakill", "label": "Pentakill"}]
    assert longtext.ranked(ev)[0]["key"] == "lol_pentakill"


@pytest.mark.parametrize("lang", sorted(longtext.PLAIN))
def test_never_empty_and_plain_in_every_language(lang):
    class Broken:
        def json(self, *a, **k):
            raise RuntimeError("no model")

    got = _write(Broken(), lang)
    assert len(got["titles"]) >= 2 and "Kayle" in got["body"] and got["titles"][0] == longtext.PLAIN[lang][0].format(n="Kayle")
    long_rules = {**profiles.rules(lang), "modern": False}  # 1.2.122: the Short title form is not for the long video
    for t in got["titles"]:
        assert len(t) <= 100 and not natural.problems(t, lang, rules=long_rules), t
    assert not natural.problems(got["body"], lang, kind="description")


def test_all_app_languages_have_their_own():
    langs = ("en", "tr", "es", "pt", "ru", "de", "fr", "ar", "zh", "ja", "hu", "pl")

    assert set(langs) <= set(longtext.PLAIN) and set(longtext.PLAIN) == set(longtext.PLAIN_BODY)


def test_match_facts_come_from_the_match_data():
    d = config.workspace_dir() / "longtext-test"
    d.mkdir(parents=True, exist_ok=True)
    p = Project("longtext-test", d)
    ev = [{"kind": "kill", "side": "me"}, {"kind": "kill", "side": "me", "assist": True}, {"kind": "death", "side": "me"},
          {"kind": "kill", "side": "enemy"}, {"kind": "multikill", "side": "me", "n": 4}, {"kind": "multikill", "side": "enemy", "n": 5}]
    one = {"champion": "Kayle", "result": "Win", "inside": True}
    try:
        assert longtext.match_facts(p) is None
        write_json_atomic(d / "game_events.json", {"used": True, "matches": [one], "timeline": ev})
        assert longtext.match_facts(p) == {"champion": "Kayle", "result": "win", "kills": 1, "assists": 1, "deaths": 1,
                                           "multi": "quadra kill"}
        write_json_atomic(d / "game_events.json", {"used": True, "matches": [one, one], "timeline": ev})
        assert longtext.match_facts(p) is None  # two matches: no one score
    finally:
        from safe_delete import safe_rmtree

        safe_rmtree(d)
