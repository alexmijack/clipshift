"""1.2.96 "Say clip it": the live microphone marker (voiceclip.py + live.py).

Real-model checks run on recorded test voices (backend/tests/data/voiceclip, CC0 synthetic speech) with the
real silero VAD + Whisper base. The models (~160 MB) come from SHARKYCLIPS_VOICECLIP_TEST_MODELS or
~/.cache/sharkyclips-test/voiceclip (downloaded once there; CI caches that folder).
"""

from __future__ import annotations

import builtins
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from sharkyclips import config, markers, voiceclip
from sharkyclips.voiceclip import RATE, ArraySource, EnergySegmenter, Listener, match

DATA = Path(__file__).parent / "data" / "voiceclip"
PHRASES = ["clip it", "klip al", "zrób klipa"]


# ============================================================================ matching (no model)


@pytest.mark.parametrize("text,phrase", [
    ("Clip it.", "clip it"), ("Oh my god, that was insane clip it.", "clip it"), ("CLIP IT!", "clip it"),
    ("Klipa", "klip al"), ("Tamam, klipaz.", "klip al"), ("Tamam Clipper", "klip al"), ("klip al", "klip al"),
    ("Zrób klipa.", "zrób klipa"), ("zrob klipa", "zrób klipa"),
])
def test_phrase_forms_whisper_writes_are_heard(text, phrase):
    got = match(text, PHRASES, "normal")
    assert got is not None and got[0] == phrase, (text, got)


@pytest.mark.parametrize("text", [
    "Flip it.", "Flick it.", "Keep it.", "Skip it", "clip art", "Cluck it!", "Gribbit", "Kitap A", "Kitapa",
    "Kilit A", "Klima", "Kupral", "Zrób kawa.", "Zropkawę", "eclipse it", "Okay guys, we are pushing B now",
    "Tamam arkadaşlar şimdi sol tarafa gidiyoruz", "",
])
def test_close_words_and_talk_are_not_heard(text):
    for sens in ("low", "normal", "high"):
        assert match(text, PHRASES, sens) is None, (text, sens)


def test_sensitivity_and_own_phrase():
    assert match("bunu kes", ["bunu kes"], "low") == ("bunu kes", 0.0)
    assert match("bunu kesss", ["bunu kes"], "low") == ("bunu kes", 0.0)  # double letters count once
    assert match("bunu kas", ["bunu kes"], "low") is None
    assert match("bunu kas", ["bunu kes"], "normal") is None
    assert match("bunu kas", ["bunu kes"], "high") is not None
    assert match("tamam şimdi klip al", ["klip al"])[1] == pytest.approx(0.5)  # where in the piece


# ============================================================================ listener with a fake recognizer


class FakeRec:
    """Says what was 'heard' by the loudness pattern: a 440 Hz tone = the phrase, other sound = talk."""

    def __init__(self):
        self.calls = 0

    def text(self, samples):
        self.calls += 1
        spec = np.abs(np.fft.rfft(samples[: RATE // 2]))
        f = np.fft.rfftfreq(len(samples[: RATE // 2]), 1 / RATE)[int(np.argmax(spec))]
        return "oh wow clip it" if abs(f - 440) < 15 else "nothing to see here"


def _tone(sec, freq=440.0, amp=0.3):
    t = np.arange(int(sec * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _quiet(sec):
    return np.zeros(int(sec * RATE), dtype=np.float32)


def _run(samples, rec=None, started_at=1_000_000.0):
    hits = []
    lis = Listener(lambda: ArraySource(samples, started_at=started_at), lambda: rec or FakeRec(), EnergySegmenter,
                   lambda at, ph: hits.append((at, ph)), lambda: PHRASES)
    lis.start()
    lis._thread.join(30)
    return hits, lis


def test_hits_land_at_the_right_time_and_ten_seconds_merge():
    # phrase at 2 s, again at 6 s (same moment: merged), talk at 9 s, phrase at 20 s (a new moment)
    a = np.concatenate([_quiet(2), _tone(1), _quiet(3), _tone(1), _quiet(2), _tone(1, 900), _quiet(10), _tone(1),
                        _quiet(1)])
    hits, lis = _run(a)
    assert [ph for _t, ph in hits] == ["clip it", "clip it"]
    assert hits[0][0] - 1_000_000.0 == pytest.approx(2 + 0.5, abs=0.6)  # "clip it" said in the 2nd half
    assert hits[1][0] - 1_000_000.0 == pytest.approx(20 + 0.5, abs=0.6)
    assert lis.status == "off" and lis.pieces == 4


def test_a_hit_is_a_live_marker_on_the_timeline(tmp_path):
    from sharkyclips.web.live import LiveService

    svc = LiveService()
    start = time.time() - 120
    svc._voice_heard(start + 42.0, "klip al")
    svc._voice_heard(start + 45.0, "klip al")  # 3 s later: the marker store's own dedupe keeps one
    got, _rec_start = markers.for_recording(start, start + 100)
    mine = [m for m in got if m["source"] == "voice"]
    assert [(m["t"], m["by"]) for m in mine] == [(42.0, "klip al")]
    for m in mine:
        markers.remove(m["id"])


def test_marker_from_voice_becomes_a_top_moment_with_its_phrase():
    from sharkyclips.highlights.candidates import Candidate, headline

    c = Candidate(peak=42, start=17, end=42, raw=0.5, raw_unsmoothed=0.5, marker={"source": "voice", "by": "klip al"})
    assert headline(c) == {"code": "said", "value": "klip al"}


# ============================================================================ privacy: off = no mic, no files


def test_off_never_opens_the_microphone(monkeypatch):
    from sharkyclips.web.live import LiveService

    opened = []
    monkeypatch.setattr(voiceclip, "MicSource", lambda *a, **k: opened.append(a) or (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(voiceclip, "download_models", lambda: opened.append("download"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: opened.append(a) or (_ for _ in ()).throw(AssertionError))
    config.update(voice_clip_enabled=False)
    svc = LiveService()
    svc._voice_apply()
    assert svc.voice is None and opened == []
    assert config.load().get("voice_clip_enabled") is False


def test_default_is_off():
    from sharkyclips.web.live import _voice_view

    config.update(voice_clip_enabled=None)

    assert _voice_view()["enabled"] is False


def test_no_sound_is_ever_written(monkeypatch, tmp_path):
    writes = []
    real_open = builtins.open

    def spy(file, mode="r", *a, **k):
        if any(ch in str(mode) for ch in "wax+"):
            writes.append(str(file))
        return real_open(file, mode, *a, **k)

    a = np.concatenate([_quiet(1), _tone(1), _quiet(2), _tone(1, 900), _quiet(1)])
    tmp_before = set(Path(os.environ.get("TEMP", "/tmp")).glob("*"))
    monkeypatch.setattr(builtins, "open", spy)
    hits, _lis = _run(a)
    monkeypatch.setattr(builtins, "open", real_open)
    assert hits and writes == []
    new = set(Path(os.environ.get("TEMP", "/tmp")).glob("*")) - tmp_before
    assert not [p for p in new if p.suffix.lower() in (".wav", ".pcm", ".raw", ".flac", ".mp3", ".ogg", ".opus")]
    src = (Path(voiceclip.__file__)).read_text(encoding="utf-8")
    for bad in ("wave.open", "soundfile", "write_bytes", ".tofile(", "np.save"):
        assert bad not in src, bad


def test_mic_is_read_through_a_pipe_from_one_input_device():
    cmd = voiceclip.capture_command("ffmpeg", "Mikrofon (USB)")
    assert cmd[-1] == "pipe:1" and cmd.count("-i") == 1
    if os.name == "nt":
        assert "audio=Mikrofon (USB)" in cmd and "dshow" in cmd


def test_loopback_devices_are_never_offered_or_used(monkeypatch):
    if os.name != "nt":
        pytest.skip("dshow device list is Windows only")
    out = ('[dshow @ 0] "Microphone (Realtek(R) Audio)" (audio)\n[dshow @ 0]   Alternative name "@device_cm_x"\n'
           '[dshow @ 0] "Stereo Mix (Realtek(R) Audio)" (audio)\n[dshow @ 0] "Stereo Karışımı (Realtek)" (audio)\n'
           '[dshow @ 0] "CABLE Output (VB-Audio Virtual Cable)" (audio)\n[dshow @ 0] "HD Webcam" (video)\n')
    monkeypatch.setattr(voiceclip.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", out))
    monkeypatch.setattr("sharkyclips.errors.require_tool", lambda *a, **k: "ffmpeg")
    assert voiceclip.list_devices() == [{"name": "Microphone (Realtek(R) Audio)", "id": "Microphone (Realtek(R) Audio)"}]
    with pytest.raises(voiceclip.ClipShiftError):
        voiceclip.MicSource("Stereo Mix (Realtek(R) Audio)")


# ============================================================================ API


def test_settings_api(monkeypatch):
    from fastapi.testclient import TestClient

    from sharkyclips.web import live
    from sharkyclips.web.app import app

    monkeypatch.setattr(live._service, "_voice_apply", lambda: None)  # no real microphone in a test
    c = TestClient(app)
    v = c.get("/api/voiceclip").json()
    assert v["enabled"] is False and v["sensitivity"] == "normal" and v["sound"] is True
    assert v["phrases"] == PHRASES and v["download_mb"] > 100
    v = c.put("/api/voiceclip", json={"sensitivity": "high", "sound": False, "device": "Mic 1"}).json()
    assert (v["sensitivity"], v["sound"], v["device"]) == ("high", False, "Mic 1")
    assert c.put("/api/voiceclip", json={"device": "Stereo Mix (Realtek)"}).status_code == 400
    assert c.put("/api/voiceclip", json={"sensitivity": "max"}).status_code == 400
    monkeypatch.setattr(live._app(), "_is_local", lambda request: False)
    assert c.put("/api/voiceclip", json={"enabled": True}).status_code == 400  # the mic only from the PC itself
    config.update(voice_clip_sensitivity="normal", voice_clip_sound=True, voice_clip_device="")


# ============================================================================ real models on recorded voices


def _models() -> Path:
    d = Path(os.environ.get("SHARKYCLIPS_VOICECLIP_TEST_MODELS") or Path.home() / ".cache" / "sharkyclips-test" / "voiceclip")
    old = os.environ.get("SHARKYCLIPS_VOICECLIP_MODELS")
    os.environ["SHARKYCLIPS_VOICECLIP_MODELS"] = str(d)
    try:
        if not voiceclip.models_ready():
            try:
                voiceclip.download_models()
            except Exception as exc:  # noqa: BLE001
                if os.environ.get("CI"):
                    raise
                pytest.skip(f"speech model not available offline: {exc}")
    finally:
        if old is None:
            os.environ.pop("SHARKYCLIPS_VOICECLIP_MODELS", None)
        else:
            os.environ["SHARKYCLIPS_VOICECLIP_MODELS"] = old
    return d


@pytest.fixture(scope="module")
def models():
    if not voiceclip.sherpa_ok() or not shutil.which("ffmpeg"):
        pytest.skip("sherpa-onnx / ffmpeg missing")
    return _models()


def _load(p: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def _game_sound(sec: float, seed: int = 7) -> np.ndarray:
    """Shots, explosions, footsteps and music, made here (never stored)."""
    rng = np.random.default_rng(seed)
    n = int(sec * RATE)
    t = np.arange(n) / RATE
    out = 0.05 * (np.sin(2 * np.pi * 110 * t) + np.sin(2 * np.pi * 165 * t) + np.sin(2 * np.pi * 220 * t)) * \
        (0.6 + 0.4 * np.sin(2 * np.pi * 2 * t))  # music with a beat
    for at in rng.uniform(0, sec - 1, int(sec * 1.5)):  # gun shots
        i = int(at * RATE)
        k = np.arange(int(0.25 * RATE))
        out[i:i + len(k)] += (rng.normal(0, 0.5, len(k)) * np.exp(-k / (0.03 * RATE)))[: n - i]
    for at in rng.uniform(0, sec - 2, max(1, int(sec / 8))):  # explosions
        i = int(at * RATE)
        k = np.arange(int(1.2 * RATE))
        boom = np.convolve(rng.normal(0, 0.6, len(k)), np.ones(40) / 40, mode="same") * np.exp(-k / (0.35 * RATE))
        out[i:i + len(k)] += boom[: n - i]
    return np.clip(out, -1, 1).astype(np.float32)


def _real_listener(d: Path, samples: np.ndarray, lang: str):
    hits = []
    lis = Listener(lambda: ArraySource(samples, started_at=0.0), lambda: voiceclip.WhisperRecognizer(d, lang),
                   lambda: voiceclip.SileroSegmenter(d / "silero_vad.onnx"), lambda at, ph: hits.append((at, ph)),
                   lambda: PHRASES)
    lis.start()
    lis._thread.join(120)
    return hits, lis


@pytest.mark.parametrize("name", sorted(p.name for p in DATA.glob("*.flac")))
def test_recorded_voices(models, name):
    lang = name.split("_")[1]
    a = np.concatenate([_quiet(1), _load(DATA / name), _quiet(1.5)])
    hits, _lis = _real_listener(models, a, lang)
    if name.startswith("pos_"):
        want = {"en": "clip it", "tr": "klip al", "pl": "zrób klipa"}[lang]
        assert [ph for _t, ph in hits] == [want], (name, hits)
        assert 0.5 <= hits[0][0] <= len(a) / RATE
    else:
        assert hits == [], (name, hits)


@pytest.mark.parametrize("lang", ["en", "tr", "pl"])
def test_game_sound_never_makes_a_marker(models, lang):
    hits, lis = _real_listener(models, _game_sound(30), lang)
    assert hits == [], hits


def test_timing_merge_and_cpu_on_a_real_session(models):
    """Game sound, then "clip it" at 8 s, again at 12 s (one moment), and once more at 30 s."""
    say = _load(DATA / "pos_en_clip_it_2.flac")
    short = _load(DATA / "pos_en_clip_it_1.flac")
    parts = [_game_sound(8, 1) * 0.25, say, _quiet(1.5), short, _game_sound(14, 2) * 0.25]
    t_first = 8.0
    pad = 30 - sum(len(p) for p in parts) / RATE
    parts += [_quiet(pad), say, _quiet(2)]  # the clearer take: one OS' ffmpeg decode may blur the short one
    a = np.concatenate(parts)
    t0 = time.process_time()
    hits, lis = _real_listener(models, a, "en")
    cpu = time.process_time() - t0
    assert len(hits) == 2, hits
    assert t_first <= hits[0][0] <= t_first + len(say) / RATE + 0.5
    assert 30 <= hits[1][0] <= 30 + len(say) / RATE + 0.5
    audio_s = len(a) / RATE
    # the whole check (VAD + Whisper on every speech piece) costs a fraction of real time on one core
    print(f"\nvoiceclip CPU: {cpu:.2f} s for {audio_s:.0f} s of sound = {cpu / audio_s * 100:.1f} % of one core")
    assert cpu / audio_s < 0.6
