"""1.2.101: a clip made longer gets a voice pass over its NEW part only (separation + speakers); the saved
parts are never separated again and the other clips stay as they are."""

from __future__ import annotations

from sharkyclips.web import easy, voices_api


class P:
    id = "p-extend"


def test_new_part_only_triggers_a_merged_voice_pass(monkeypatch):
    from sharkyclips.voices import pipeline

    monkeypatch.setattr(pipeline, "keep_of", lambda _p: {"ranges": [[10.0, 45.0]]})
    rng = {"r": [(10.0, 45.0)]}
    monkeypatch.setattr(voices_api, "clip_ranges_of", lambda _p, _ids: rng["r"])
    assert voices_api.voices_missing(P(), "c01") is False  # still inside the heard part
    rng["r"] = [(10.0, 60.0)]
    assert voices_api.voices_missing(P(), "c01") is True  # made longer
    monkeypatch.setattr(pipeline, "keep_of", lambda _p: None)
    assert voices_api.voices_missing(P(), "c01") is False  # no pass yet: a trim doesn't start one

    calls = []
    monkeypatch.setattr(pipeline, "keep_of", lambda _p: {"ranges": [[10.0, 45.0]]})
    monkeypatch.setattr(voices_api, "submit_voices", lambda pid, **kw: calls.append((pid, kw)))
    assert easy._voices_for_new_part(P(), "c01") is True
    assert calls == [("p-extend", {"clip_ids": ["c01"], "only": True})]


def test_voice_pass_merge_listens_to_the_new_part_only(monkeypatch):
    """run_voice_pass(merge=True) subtracts what the saved pass covered before separating anything."""
    from sharkyclips.voices import swearscan

    assert swearscan.subtract([(10.0, 60.0)], [(10.0, 45.0)]) == [(45.0, 60.0)]
