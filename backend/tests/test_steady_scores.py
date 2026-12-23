"""1.2.100: the same video with the same settings gets the same scores every time.

The scores come from the AI judge (analyze.viral_score's parts): it now decodes greedily (temperature 0) with a
fixed seed on every attempt, retries included. Calls that score or check (swear judge, proofreading, the title
quality judge, the study signal) do the same; creative calls (titles, descriptions) keep their temperature.
Whisper's sampling (the swear check's 0.4 pass, the transcript's temperature fallback) is seeded too.
"""

from __future__ import annotations

import inspect
import json
import types

import numpy as np

from sharkyclips import analyze, llm, transcribe

SCHEMA = {"type": "object", "required": ["score"], "properties": {"score": {"type": "integer", "minimum": 1}}}


class _Resp:
    ok = True

    def __init__(self, content: str):
        self._d = {"message": {"content": content}, "done_reason": "stop", "eval_count": 5}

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


def _model(monkeypatch, answers):
    http = _Http(answers)
    monkeypatch.setattr(llm, "_http", lambda: http)
    m = llm.LLM("test-model", 2048)
    monkeypatch.setattr(m, "_safe_point", lambda: None)
    from sharkyclips import perf

    monkeypatch.setattr(perf, "light", lambda: False)  # light mode (CI runners) caps the retries at 1
    return m, http


def test_temperature_zero_stays_zero_with_a_fixed_seed_on_every_retry(monkeypatch):
    m, http = _model(monkeypatch, [_Resp('{"score": 0}'), _Resp('{"score": 0}'), _Resp(json.dumps({"score": 7}))])
    assert m.json("sys", "p", SCHEMA, temperature=0.0) == {"score": 7}
    assert len(http.bodies) == 3
    for body in http.bodies:
        assert body["options"]["temperature"] == 0.0
        assert body["options"]["seed"] == llm.STEADY_SEED


def test_creative_calls_keep_their_temperature_and_get_no_seed(monkeypatch):
    m, http = _model(monkeypatch, [_Resp('{"score": 0}'), _Resp(json.dumps({"score": 3}))])
    m.json("sys", "p", SCHEMA, temperature=0.75)
    assert [b["options"]["temperature"] for b in http.bodies] == [0.75, 0.6]
    assert all("seed" not in b["options"] for b in http.bodies)
    assert llm.steady_temperature(0.2, 5) == 0.1  # a creative call never goes below 0.1


def test_the_judge_and_the_checks_decode_greedily():
    assert analyze.JUDGE_TEMPERATURE == 0.0
    src = inspect.getsource(analyze.analyze_project)
    assert "temperature=JUDGE_TEMPERATURE" in src
    from sharkyclips.edit import proof
    from sharkyclips.highlights.signals import llm_study
    from sharkyclips.voices import swearscan

    assert "temperature=0.0" in inspect.getsource(swearscan._llm_judge)
    assert "temperature=0.0" in inspect.getsource(proof)
    assert "temperature=0.0" in inspect.getsource(llm_study)


def test_same_judgement_gives_the_same_score():
    cand = {"hype_score": 80.0, "hype_raw": 0.45}
    j = {"hook_score": 7, "retention_score": 6, "trend_fit_score": 5, "funny": 4, "exciting": 8, "useful": 2,
         "self_contained": True}
    assert len({analyze.viral_score(dict(cand), dict(j), 70) for _ in range(5)}) == 1


def test_whisper_sampling_is_seeded_before_every_check_pass(monkeypatch):
    seeds = []
    import ctranslate2

    monkeypatch.setattr(ctranslate2, "set_random_seed", lambda s: seeds.append(s))

    class _Model:
        def transcribe(self, samples, **kw):
            assert seeds, "seeded before decoding"
            return iter(()), None

    engine = types.SimpleNamespace(model=_Model())
    transcribe.transcribe_check(engine, np.zeros(16000, np.float32), "tr", "p", 0.4, None)
    transcribe.transcribe_short(engine, np.zeros(16000, np.float32), "tr")
    assert seeds == [transcribe.WHISPER_SEED, transcribe.WHISPER_SEED]


def test_render_loads_the_relisten_whisper_during_the_encode_only_when_it_will_listen(monkeypatch):
    """1.2.100: the bleep re-listen's Whisper loads while the clip is encoded, only when the render will
    listen to a bleep (Strict, a GPU, at least one bleep outside slow motion)."""
    from sharkyclips.edit import bleepcheck

    started = []

    class _Early:
        def __init__(self):
            started.append(1)

    opts, spec = types.SimpleNamespace(profanity="auto", swear_strict="auto"), types.SimpleNamespace(audio="aac")
    plan_for = lambda: (object(), 0.0, 0.0)  # noqa: E731
    monkeypatch.setattr(bleepcheck, "EarlyListener", _Early)
    assert bleepcheck.early_listener(opts, spec, plan_for) is None  # tests: the re-listen is off (conftest)
    monkeypatch.delenv("SHARKYCLIPS_NO_BLEEP_CHECK", raising=False)
    monkeypatch.setattr(bleepcheck, "listening_on", lambda o: True)
    monkeypatch.setattr(bleepcheck, "_gpu_whisper", lambda: True)
    monkeypatch.setattr(bleepcheck, "targets", lambda plan, f, fs: [{"where": "replay"}])
    assert bleepcheck.early_listener(opts, spec, plan_for) is None  # slow motion only: Whisper can't read it
    monkeypatch.setattr(bleepcheck, "targets", lambda plan, f, fs: [{"where": "main"}])
    assert isinstance(bleepcheck.early_listener(opts, spec, plan_for), _Early) and started == [1]
    monkeypatch.setattr(bleepcheck, "_gpu_whisper", lambda: False)
    assert bleepcheck.early_listener(opts, spec, plan_for) is None  # CPU: loading during the encode only competes
