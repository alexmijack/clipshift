"""1.2.78: caption vocabulary per game (Whisper hints + auto-correction + learning), Turkish first."""

from __future__ import annotations

import pytest

from sharkyclips import config, vocab
from sharkyclips.edit import proof


@pytest.fixture(autouse=True)
def _clean():
    config.update(caption_vocab={}, caption_corrections={}, glossary=[])
    yield
    config.update(caption_vocab={}, caption_corrections={}, glossary=[])


def W(*words: str) -> list[dict]:
    return [{"start": i * 0.5, "end": i * 0.5 + 0.4, "word": w} for i, w in enumerate(words)]


@pytest.mark.parametrize("heard, right", [
    ("reina", "Reyna"),             # sounds the same (y / i)
    ("Reina'yı", "Reyna'yı"),       # the Turkish ending stays
    ("reynayı", "Reyna'yı"),        # ... and gets the apostrophe a name needs
    ("vandalla", "Vandal'la"),
    ("ascentte", "Ascent'te"),
    ("fantom", "Phantom"),          # ph = f
    ("fantomla", "Phantom'la"),
    ("kilcoy", "Killjoy"),
    ("brimston", "Brimstone"),      # one letter missing
    ("hedşot,", "headshot,"),       # built-in Turkish fix, punctuation kept
    ("kılaç!", "clutch!"),
    ("omen", "Omen"),
])
def test_turkish_valorant_words_are_fixed(heard, right):
    assert vocab.build("valorant", "tr").correct_word(heard) == right


@pytest.mark.parametrize("word", ["soba", "yapalım", "geliyor", "bindi", "sevgi", "kanka", "jet", "cet", "Breach'i"])
def test_normal_turkish_words_stay(word):
    """A real Turkish word is never bent into a game name ("soba" = stove, not Sova)."""
    assert vocab.build("valorant", "tr").correct_word(word) == word


def test_multi_word_names_keep_the_word_times():
    got = vocab.build("delta_force", "tr").correct(W("zero", "dem", "haritası"))
    assert [w["word"] for w in got] == ["Zero", "Dam", "haritası"]
    assert got[1]["orig"] == "dem" and got[1]["start"] == 0.5
    assert [w["word"] for w in vocab.build("delta_force", "tr").correct(W("bir", "ev", "var"))] == ["bir", "ev", "var"]


def test_no_game_no_names_but_slang_and_your_words():
    v = vocab.build(None, "tr")
    assert v.names == [] and "kanka" in v.slang and v.correct_word("reina") == "reina"
    config.update(caption_vocab={"all": ["Utkualsir", "Sharky"]})
    v = vocab.build(None, "tr")
    assert v.mine[:2] == ["Utkualsir", "Sharky"] and v.correct_word("utkualsır") == "Utkualsir"
    assert v.hint_text().startswith("Utkualsir, Sharky")


def test_hints_put_your_words_first_and_stay_short():
    config.update(caption_vocab={"valorant": ["KralJett"], "all": ["Utku"]})
    h = vocab.build("valorant", "tr").hint_text()
    assert h.startswith("KralJett, Utku, Jett") and len(h) <= vocab.HINT_CHARS
    # slang is never a Whisper hint: "EZ" as a hint made Whisper write "EZ" for a spoken "okay"
    assert "kanka" not in vocab.build("valorant", "tr").hint_text(5000)
    assert vocab.build(None, "en").hint_text(5000) == "Utku"  # your word, no "EZ" / "GG"


def test_fix_words_uses_the_vocab_but_your_own_fix_wins():
    words = W("reina", "ile", "fantom")
    v = vocab.build("valorant", "tr")
    got = proof.fix_words(words, "tr", {}, vocab=v)
    assert [w["word"] for w in got] == ["Reyna", "ile", "Phantom"] and got[0]["orig"] == "reina"
    mine = {proof.key(words[2]): "Vandal"}
    got = proof.fix_words(words, "tr", mine, vocab=v)
    assert got[2]["word"] == "Vandal" and got[2]["orig"] == "fantom"


def test_one_tap_fix_learns_into_the_games_list():
    r = proof.learn("cetin", "Jettin", "tr", game="valorant")
    assert r["vocab"] == "valorant" and r["glossary"] is False
    assert vocab.user_lists()["valorant"] == ["Jettin"]
    assert proof.corrections()["cetin"] == "Jettin"
    r = proof.learn("utkualsırr", "Utkualsir", "tr", game=None)  # no game: the glossary, as before
    assert r["glossary"] is True and r["vocab"] is None
    assert vocab.learn("Jettin", "valorant") is False  # not twice


def test_project_game_comes_from_choice_or_title(tmp_path):
    from sharkyclips.project import Project, write_json_atomic

    p = Project("vocab_game", tmp_path / "vocab_game")
    p.dir.mkdir(parents=True)
    write_json_atomic(p.dir / "meta.json", {"id": p.id, "title": "VALORANT ranked w/ kanka", "game": "auto"})
    assert vocab.project_game(p) == "valorant"
    write_json_atomic(p.dir / "meta.json", {"id": p.id, "title": "VALORANT", "game": "cs2"})
    assert vocab.project_game(p) == "cs2"
    write_json_atomic(p.dir / "meta.json", {"id": p.id, "title": "VALORANT", "game": "other"})
    assert vocab.project_game(p) is None


def test_whisper_gets_the_hints(monkeypatch, tmp_path):
    """transcribe_project hands the vocabulary to the engine (faster-whisper hotwords)."""
    import numpy as np

    from sharkyclips import transcribe
    from sharkyclips.hardware import BackendPlan
    from sharkyclips.project import Project, write_json_atomic

    seen = []

    class Engine:
        plan = BackendPlan(backend="faster-whisper", device="cpu", model="small", compute_type="int8",
                           device_index=0, batch_size=1, beam_size=1, cpu_threads=1, reason="test")

        def transcribe(self, samples, language, on_progress, hints=None):
            seen.append((language, hints))
            return transcribe.ChunkResult([{"start": 0.1, "end": 0.5, "text": "reina", "avg_logprob": -0.1,
                                            "no_speech_prob": 0.0, "words": [{"start": 0.1, "end": 0.5,
                                                                              "word": " reina", "probability": 0.9}]}],
                                          "tr", 0.99)

    p = Project("vocab_tx", tmp_path / "vocab_tx")
    p.dir.mkdir(parents=True)
    write_json_atomic(p.dir / "meta.json", {"id": p.id, "title": "Valorant", "game": "valorant"})
    import wave

    with wave.open(str(p.audio_path), "wb") as wf:  # 2 s of silence, 16 kHz mono
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(np.zeros(32000, dtype=np.int16).tobytes())
    monkeypatch.setattr(transcribe, "_load_from", lambda chain, i: (Engine(), 0))
    monkeypatch.setattr(transcribe, "_verify_gpu_once", lambda hw, plan: plan)
    # the plan itself is the hardware's business (macOS CI only offers its own models)
    monkeypatch.setattr(transcribe.hardware, "choose_plan", lambda *a, **k: Engine.plan)
    monkeypatch.setattr(transcribe, "apply_perf", lambda plan, hw, model="auto": plan)
    config.update(force_cpu=True)
    try:
        t = transcribe.transcribe_project(p, lang="tr", model="small", force=True)
    finally:
        config.update(force_cpu=False)
    assert seen and seen[0][0] == "tr" and seen[0][1].startswith("Jett, Phoenix") and "kanka" not in seen[0][1]
    assert t["request"]["vocab"]["game"] == "valorant"


def test_api_edit_lists_and_learned_fixes():
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    c = TestClient(app)
    r = c.get("/api/vocab", params={"game": "valorant", "lang": "tr"}).json()
    assert "Jett" in r["builtin"]["names"] and "kanka" in r["builtin"]["slang"] and r["lists"] == {}
    assert any(g["id"] == "valorant" for g in r["games"])
    r = c.put("/api/vocab", json={"game": "valorant", "terms": [" KralJett ", "KralJett", "", "Sharky"], "lang": "tr"}).json()
    assert r["lists"] == {"valorant": ["KralJett", "Sharky"]} and r["hints"].startswith("KralJett, Sharky")
    assert c.put("/api/vocab", json={"game": "pacman", "terms": ["x"]}).status_code == 400
    assert c.put("/api/vocab", json={"game": "valorant", "terms": []}).json()["lists"] == {}
    config.update(caption_corrections={"cetin": "Jettin", "rayna": "Reyna"})
    r = c.put("/api/vocab/corrections", json={"corrections": {"rayna": "Reyna"}}).json()
    assert r["corrections"] == {"rayna": "Reyna"}
