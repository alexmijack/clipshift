"""Say "clip it" (1.2.96): mark the moment by voice while you play, no key press.

Off by default. When switched on, ClipShift listens to ONE input device, the microphone picked in
Settings (never the speakers, never a "Stereo Mix" / loopback device, so game sound and team
voice chat coming out of the speakers are not heard). A heard phrase becomes a live marker, exactly
like Ctrl+Alt+C (markers.add, source "voice"): it lands on the match timeline and the moment
becomes one of the first clips.

Privacy: the microphone sound only ever lives in memory. ffmpeg reads the device and pipes raw
samples to us (pipe:1, no file); a speech piece of at most a few seconds is kept until it has been
checked, then dropped. Nothing is recorded, saved or sent anywhere; only the time a phrase was heard
is kept (in the marker). test_voiceclip.py checks that no file is written.

How it hears (all local, free, CPU only, no GPU):
  * silero VAD (sherpa-onnx, 0.6 MB) finds the short pieces where someone speaks; silence costs
    almost nothing.
  * each speech piece (max SEG_MAX_S) goes to Whisper base (sherpa-onnx, int8, ONE CPU thread,
    below-normal priority), in the content language.
  * the words are matched against your phrases: exact forms first (Whisper writes short phrases in
    several ways: "klip al" comes out as "klipa", "clipper", "klip al" ...), and a strict sound-alike
    match by sensitivity (the first sound must be the same; "flip it" / "kitap al" never count).
Why not the sherpa-onnx keyword spotter: its models know only English and Chinese sounds; it
missed every Turkish "klip al" and took "flip it" for "clip it" (measured, 1.2.96).

Two hits within MERGE_S seconds are one moment.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
import subprocess
import tarfile
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Protocol

import numpy as np

from . import config
from .errors import ClipShiftError

RATE = 16000
MERGE_S = 10.0  # a second hit this soon after one is the same moment
SEG_MAX_S = 5.0  # a speech piece is cut here (a phrase at the end of a long talk is still heard)
SEG_MIN_S = 0.25
SENSITIVITY = {"low": 1.0, "normal": 0.9, "high": 0.84}  # how close a sound-alike must be (1.0 = exact)
DEFAULT_SENSITIVITY = "normal"

# What Whisper writes for each default phrase (measured on test voices; the exact phrase always counts).
VARIANTS: dict[str, tuple[str, ...]] = {
    "clip it": ("clipit", "klip it", "clip et", "klipit"),
    "klip al": ("klipal", "clip al", "klipa", "klipaz", "clipper", "klipper", "clip a", "klip a", "klibal",
                "klibi al", "kılıp al", "kilip al", "clip all"),
    "zrób klipa": ("zrob klipa", "zrób klip", "zrob klip", "zróbklipa", "zrób klipę", "zrób klipe"),
}

# Devices that carry what the PC plays (game, Discord) instead of a microphone: never listened to.
LOOPBACK = re.compile(r"stereo ?mix|stereomix|stereo-mix|what ?u ?hear|loopback|wave ?out|mixage st[eé]r[eé]o|"
                      r"mezcla est[eé]reo|stereo karışımı|mix(agem)? est[eé]reo|миксер|立体声混音|ステレオ ミキサー|"
                      r"cable output|voicemeeter out", re.I)


# ===================================================================== models

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"


@dataclass(frozen=True)
class ModelFile:
    file: str
    sha256: str
    size: int
    url: str
    member: str | None = None  # inside the archive


WHISPER_TAR = BASE + "sherpa-onnx-whisper-base.tar.bz2"
WHISPER_TAR_SIZE = 207_557_382
FILES: tuple[ModelFile, ...] = (
    ModelFile("silero_vad.onnx", "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6", 643_854,
              BASE + "silero_vad.onnx"),
    ModelFile("base-encoder.int8.onnx", "0b8fb1304b6109976038efff5ace81720e00386f3ff6b54ee8c75291ca0a1e11",
              29_120_534, WHISPER_TAR, "sherpa-onnx-whisper-base/base-encoder.int8.onnx"),
    ModelFile("base-decoder.int8.onnx", "9759d217388a01b3a4c7c15533201067b48ae819c4daafc8624e64b9409dc02d",
              130_672_026, WHISPER_TAR, "sherpa-onnx-whisper-base/base-decoder.int8.onnx"),
    ModelFile("base-tokens.txt", "b34b360dbb493e781e479794586d661700670d65564001f23024971d1f2fa126", 816_730,
              WHISPER_TAR, "sherpa-onnx-whisper-base/base-tokens.txt"),
)
# About & licenses (web/app.py api_licenses): the two models downloaded when "Say clip it" is switched on
LICENSES = [{"name": "Silero VAD", "by": "Silero Team", "license": "MIT",
             "license_url": "https://github.com/snakers4/silero-vad/blob/master/LICENSE",
             "source_url": "https://github.com/snakers4/silero-vad"},
            {"name": "Whisper base", "by": "OpenAI", "license": "MIT",
             "license_url": "https://github.com/openai/whisper/blob/main/LICENSE",
             "source_url": "https://github.com/openai/whisper",
             "changes": "onnx_int8", "chain": [{"by": "k2-fsa/sherpa-onnx", "url": "https://github.com/k2-fsa/sherpa-onnx"}]}]
DOWNLOAD_MB = round((WHISPER_TAR_SIZE + FILES[0].size) / 1e6)
DISK_MB = round(sum(f.size for f in FILES) / 1e6)

_dl_lock = threading.Lock()
_dl: dict = {"state": "idle", "done": 0, "total": 0, "error": None}


def model_dir() -> Path:
    env = os.environ.get("SHARKYCLIPS_VOICECLIP_MODELS")
    return Path(env) if env else config.config_dir() / "models" / "voiceclip"


def models_ready() -> bool:
    d = model_dir()
    return all((d / f.file).is_file() and (d / f.file).stat().st_size == f.size for f in FILES)


def sherpa_ok() -> bool:
    import importlib.util

    return importlib.util.find_spec("sherpa_onnx") is not None


def download_state() -> dict:
    with _dl_lock:
        return dict(_dl)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download_models() -> Path:
    """The VAD + Whisper base files, downloaded once (hash-checked) into model_dir()."""
    d = model_dir()
    if models_ready():
        return d
    if os.environ.get("SHARKYCLIPS_NO_DOWNLOADS"):
        raise ClipShiftError("The speech model for \"clip it\" isn't downloaded yet.")
    import requests

    d.mkdir(parents=True, exist_ok=True)
    with _dl_lock:
        _dl.update(state="downloading", done=0, total=WHISPER_TAR_SIZE + FILES[0].size, error=None)

    def fetch(url: str, dest: Path) -> None:
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
                    with _dl_lock:
                        _dl["done"] += len(block)

    try:
        vad = FILES[0]
        if not (d / vad.file).is_file():
            part = d / (vad.file + ".part")
            fetch(vad.url, part)
            if _sha(part) != vad.sha256:
                part.unlink(missing_ok=True)
                raise ClipShiftError("The downloaded speech model is damaged (hash mismatch).", "Try again later.")
            os.replace(part, d / vad.file)
        else:
            with _dl_lock:
                _dl["done"] += vad.size
        want = {f.member: f for f in FILES if f.member and not (d / f.file).is_file()}
        if want:
            tar_part = d / "whisper-base.tar.bz2.part"
            fetch(WHISPER_TAR, tar_part)
            try:
                with tarfile.open(tar_part, mode="r:bz2") as tar:
                    for m in tar:
                        f = want.get(m.name)
                        if f is None or not m.isfile():
                            continue  # read only the members we know: no paths from the archive
                        src = tar.extractfile(m)
                        if src is None:
                            continue
                        part = d / (f.file + ".part")
                        with open(part, "wb") as out:
                            for block in iter(lambda: src.read(1 << 20), b""):
                                out.write(block)
                        if _sha(part) != f.sha256:
                            part.unlink(missing_ok=True)
                            raise ClipShiftError("The downloaded speech model is damaged (hash mismatch).",
                                                   "Try again later.")
                        os.replace(part, d / f.file)
            finally:
                tar_part.unlink(missing_ok=True)
        if not models_ready():
            raise ClipShiftError("The speech model download was incomplete.", "Try again later.")
        with _dl_lock:
            _dl.update(state="done")
        return d
    except ClipShiftError as exc:
        with _dl_lock:
            _dl.update(state="failed", error=exc.message)
        raise
    except Exception as exc:  # noqa: BLE001
        with _dl_lock:
            _dl.update(state="failed", error=str(exc)[:200])
        raise ClipShiftError(f"Could not download the speech model ({exc}).",
                               "Check the internet connection; it's downloaded once.") from exc


# ===================================================================== matching


def _skeleton(text: str) -> list[str]:
    """Words reduced to how they sound: lower case, no accents, c/q/ck -> k, w -> v, no double letters."""
    s = str(text).casefold().replace("ı", "i").replace("ł", "l")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = s.replace("ck", "k").replace("q", "k").replace("c", "k").replace("w", "v").replace("ph", "f")
    s = re.sub(r"(.)\1+", r"\1", s)
    return s.split()


def forms_of(phrase: str) -> list[str]:
    key = " ".join(str(phrase).casefold().split())
    out = [phrase]
    for k, vs in VARIANTS.items():
        if k == key or "".join(_skeleton(k)) == "".join(_skeleton(phrase)):
            out += list(vs)
    return out


def match(text: str, phrases: list[str], sensitivity: str = DEFAULT_SENSITIVITY) -> tuple[str, float] | None:
    """(phrase, where in the text 0..1) for the first phrase heard in `text`, else None."""
    need = SENSITIVITY.get(sensitivity, SENSITIVITY[DEFAULT_SENSITIVITY])
    toks = _skeleton(text)
    if not toks:
        return None
    best: tuple[float, int, int, str] | None = None  # (score, length of the form, word index, phrase)
    for ph in phrases:
        for form in forms_of(ph):
            ftoks = _skeleton(form)
            target = "".join(ftoks)
            if not target:
                continue
            n = len(ftoks)
            for i in range(len(toks)):
                for k in {max(1, n - 1), n, n + 1}:
                    if i + k > len(toks):
                        continue
                    w = "".join(toks[i:i + k])
                    if w == target:
                        score = 1.0
                    elif need >= 1.0 or w[:1] != target[:1] or w[-1:] != target[-1:] or len(target) < 4:
                        # a sound-alike starts AND ends like the phrase ("clip" is not "klipa")
                        continue
                    else:
                        score = difflib.SequenceMatcher(None, w, target).ratio()
                    if score >= need and (best is None or (score, len(target)) > best[:2]):
                        best = (score, len(target), i, ph)  # the fullest form wins ("zrób klipa" over "klipa")
    if best is None:
        return None
    return best[3], best[2] / max(1, len(toks))


# ===================================================================== sound in


class Source(Protocol):
    started_at: float  # wall clock of the first sample

    def chunks(self) -> Iterator[np.ndarray]: ...

    def close(self) -> None: ...


def list_devices() -> list[dict]:
    """Microphones ffmpeg can open: [{"name", "id"}]. Loopback / Stereo Mix devices are left out."""
    from .procs import no_window

    try:
        from .errors import require_tool

        ffmpeg = require_tool("ffmpeg")
    except ClipShiftError:
        return []
    out: list[dict] = []
    try:
        if os.name == "nt":
            r = subprocess.run([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                               stdin=subprocess.DEVNULL, **no_window())
            for line in (r.stderr or "").splitlines():
                m = re.search(r'"([^"]+)"\s*\(audio\)', line)
                if m and not LOOPBACK.search(m.group(1)):
                    out.append({"name": m.group(1), "id": m.group(1)})
        elif os.uname().sysname == "Darwin":
            r = subprocess.run([ffmpeg, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                               capture_output=True, text=True, errors="replace", timeout=15, stdin=subprocess.DEVNULL,
                               **no_window())
            audio = False
            for line in (r.stderr or "").splitlines():
                if "audio devices" in line.lower():
                    audio = True
                    continue
                m = re.search(r"\[(\d+)\]\s+(.+)$", line)
                if audio and m and not LOOPBACK.search(m.group(2)):
                    out.append({"name": m.group(2).strip(), "id": m.group(1)})
        else:
            out.append({"name": "default", "id": "default"})
    except (OSError, subprocess.SubprocessError):
        return []
    return out


def capture_command(ffmpeg: str, device: str) -> list[str]:
    """ffmpeg reads ONE input device and writes raw 16 kHz mono samples to its stdout (pipe:1):
    no file is ever written."""
    if os.name == "nt":
        inp = ["-f", "dshow", "-audio_buffer_size", "50", "-i", f"audio={device}"]
    elif os.uname().sysname == "Darwin":
        inp = ["-f", "avfoundation", "-i", f":{device}"]
    else:
        inp = ["-f", "pulse", "-i", device or "default"]
    return [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", *inp, "-ac", "1", "-ar", str(RATE),
            "-f", "s16le", "pipe:1"]


class MicSource:
    """The picked microphone through ffmpeg (a pipe, never a file)."""

    def __init__(self, device: str | None):
        from .errors import require_tool

        devs = list_devices()
        name = (device or "").strip()
        if name and LOOPBACK.search(name):
            raise ClipShiftError("That device plays what the PC plays, it isn't a microphone.")
        if not name or (devs and name not in {d["id"] for d in devs}):
            if not devs:
                raise ClipShiftError("No microphone was found.", "Plug one in, then try again.")
            name = devs[0]["id"]
        self.device = name
        self.cmd = capture_command(require_tool("ffmpeg"), name)
        from .procs import no_window

        flags = 0x00004000 if os.name == "nt" else 0  # BELOW_NORMAL_PRIORITY_CLASS: never slows a game
        self.proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     stdin=subprocess.DEVNULL, bufsize=0, **no_window(flags))
        self.started_at = time.time()

    def chunks(self) -> Iterator[np.ndarray]:
        assert self.proc.stdout is not None
        need = RATE // 10 * 2  # 100 ms of s16le
        while True:
            data = self.proc.stdout.read(need)
            if not data:
                return
            if len(data) % 2:
                data = data[:-1]
            yield np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0

    def close(self) -> None:
        p = self.proc
        if p.poll() is None:
            try:
                p.terminate()  # our own child, by its handle (never by name)
                p.wait(3)
            except Exception:  # noqa: BLE001
                try:
                    p.kill()
                except Exception:  # noqa: BLE001
                    pass


class ArraySource:
    """Samples already in memory, played at real speed or as fast as possible (tests, the CPU check)."""

    def __init__(self, samples: np.ndarray, realtime: bool = False, started_at: float | None = None):
        self.samples = samples.astype(np.float32)
        self.realtime = realtime
        self.started_at = time.time() if started_at is None else started_at
        self._closed = False

    def chunks(self) -> Iterator[np.ndarray]:
        step = RATE // 10
        t0 = time.monotonic()
        for i in range(0, len(self.samples), step):
            if self._closed:
                return
            if self.realtime:
                wait = t0 + i / RATE - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
            yield self.samples[i:i + step]

    def close(self) -> None:
        self._closed = True


# ===================================================================== speech pieces + words


class Segmenter(Protocol):
    def feed(self, chunk: np.ndarray) -> list[tuple[int, np.ndarray]]: ...

    def flush(self) -> list[tuple[int, np.ndarray]]: ...


class SileroSegmenter:
    """Speech pieces from silero VAD: [(first sample index, samples)]."""

    def __init__(self, model: Path):
        import sherpa_onnx

        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = str(model)
        cfg.silero_vad.threshold = 0.5
        cfg.silero_vad.min_silence_duration = 0.35
        cfg.silero_vad.min_speech_duration = SEG_MIN_S
        cfg.silero_vad.max_speech_duration = SEG_MAX_S
        cfg.sample_rate = RATE
        cfg.num_threads = 1
        cfg.provider = "cpu"
        self.window = cfg.silero_vad.window_size
        self.vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=SEG_MAX_S * 4)
        self.buf = np.zeros(0, dtype=np.float32)

    def _drain(self) -> list[tuple[int, np.ndarray]]:
        out = []
        while not self.vad.empty():
            seg = self.vad.front
            out.append((int(seg.start), np.array(seg.samples, dtype=np.float32)))
            self.vad.pop()
        return out

    def feed(self, chunk: np.ndarray) -> list[tuple[int, np.ndarray]]:
        self.buf = np.concatenate([self.buf, chunk])
        while len(self.buf) >= self.window:
            self.vad.accept_waveform(self.buf[:self.window])
            self.buf = self.buf[self.window:]
        return self._drain()

    def flush(self) -> list[tuple[int, np.ndarray]]:
        self.vad.flush()
        return self._drain()


class EnergySegmenter:
    """A plain loudness gate (tests without the VAD model)."""

    def __init__(self, threshold: float = 0.02, gap_s: float = 0.35):
        self.threshold = threshold
        self.gap = int(gap_s * RATE)
        self.pos = 0
        self.cur: list[np.ndarray] = []
        self.start = 0
        self.quiet = 0

    def _emit(self) -> list[tuple[int, np.ndarray]]:
        if not self.cur:
            return []
        a = np.concatenate(self.cur)
        self.cur = []
        return [(self.start, a)] if len(a) >= SEG_MIN_S * RATE else []

    def feed(self, chunk: np.ndarray) -> list[tuple[int, np.ndarray]]:
        out = []
        loud = float(np.sqrt(np.mean(chunk ** 2))) if len(chunk) else 0.0
        if loud >= self.threshold:
            if not self.cur:
                self.start = self.pos
            self.cur.append(chunk)
            self.quiet = 0
        elif self.cur:
            self.cur.append(chunk)
            self.quiet += len(chunk)
            if self.quiet >= self.gap:
                out += self._emit()
        if self.cur and sum(len(c) for c in self.cur) >= SEG_MAX_S * RATE:
            out += self._emit()
        self.pos += len(chunk)
        return out

    def flush(self) -> list[tuple[int, np.ndarray]]:
        return self._emit()


class Recognizer(Protocol):
    def text(self, samples: np.ndarray) -> str: ...


class WhisperRecognizer:
    """Whisper base int8 through sherpa-onnx: CPU, one thread."""

    def __init__(self, model_dir: Path, language: str):
        import sherpa_onnx

        self.rec = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(model_dir / "base-encoder.int8.onnx"), decoder=str(model_dir / "base-decoder.int8.onnx"),
            tokens=str(model_dir / "base-tokens.txt"), language=language, task="transcribe", num_threads=1,
            provider="cpu")

    def text(self, samples: np.ndarray) -> str:
        pad = np.zeros(RATE // 4, dtype=np.float32)
        s = self.rec.create_stream()
        s.accept_waveform(RATE, np.concatenate([pad, samples, pad]))
        self.rec.decode_stream(s)
        return str(s.result.text or "")


def whisper_language(code: str | None = None) -> str:
    from . import languages

    c = (code or languages.content_language() or "en").split("-")[0].lower()
    return c if re.fullmatch(r"[a-z]{2,3}", c) else "en"


# ===================================================================== the listener


def _below_normal() -> None:
    if os.name == "nt":
        try:
            import ctypes

            k32 = ctypes.windll.kernel32
            k32.SetThreadPriority(k32.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
        except Exception:  # noqa: BLE001
            pass


class Listener:
    """Hears phrases from a Source on a thread of its own. on_hit(wall_time, phrase) per moment.

    status: off | starting | listening | no_mic | error"""

    def __init__(self, source_factory: Callable[[], Source], recognizer_factory: Callable[[], Recognizer],
                 segmenter_factory: Callable[[], Segmenter], on_hit: Callable[[float, str], None],
                 phrases: Callable[[], list[str]], sensitivity: Callable[[], str] = lambda: DEFAULT_SENSITIVITY,
                 retry_s: float = 10.0):
        self.source_factory = source_factory
        self.recognizer_factory = recognizer_factory
        self.segmenter_factory = segmenter_factory
        self.on_hit = on_hit
        self.phrases = phrases
        self.sensitivity = sensitivity
        self.retry_s = retry_s
        self.status = "off"
        self.error: str | None = None
        self.device: str | None = None
        self.last_hit: float | None = None
        self.heard: deque = deque(maxlen=5)  # (time, phrase): no words of what was said, only hits
        self.cpu_s = 0.0
        self.started = None
        self.pieces = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._source: Source | None = None

    def start(self) -> Listener:
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self.status = "starting"
        self._thread = threading.Thread(target=self._run, name="sharkyclips-voiceclip", daemon=True)
        self._thread.start()
        return self

    def stop(self, wait: float = 3.0) -> None:
        self._stop.set()
        src = self._source
        if src is not None:
            src.close()
        if self._thread is not None:
            self._thread.join(wait)
        self._thread = None
        self.status = "off"

    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        _below_normal()
        try:
            recognizer = self.recognizer_factory()
        except Exception as exc:  # noqa: BLE001
            self.status, self.error = "error", str(getattr(exc, "message", exc))[:200]
            return
        self.started = time.time()
        cpu0 = time.thread_time()
        while not self._stop.is_set():
            try:
                src = self.source_factory()
            except Exception as exc:  # noqa: BLE001 - no microphone: try again later
                self.status, self.error = "no_mic", str(getattr(exc, "message", exc))[:200]
                if self._stop.wait(self.retry_s):
                    break
                continue
            self._source = src
            self.device = getattr(src, "device", None)
            self.status, self.error = "listening", None
            seg = self.segmenter_factory()
            try:
                for chunk in src.chunks():
                    if self._stop.is_set():
                        break
                    for start, samples in seg.feed(chunk):
                        self._piece(recognizer, src.started_at, start, samples)
                    self.cpu_s = time.thread_time() - cpu0
                else:
                    for start, samples in seg.flush():
                        self._piece(recognizer, src.started_at, start, samples)
            except Exception as exc:  # noqa: BLE001
                self.error = str(exc)[:200]
            finally:
                src.close()
                self._source = None
                self.cpu_s = time.thread_time() - cpu0
            if self._stop.is_set() or getattr(src, "proc", None) is None:
                self.status = "off"
                break  # an in-memory source ends; a microphone that stopped is opened again
            self.status = "no_mic"
            if self._stop.wait(self.retry_s):
                break
        if self.status != "error":
            self.status = "off" if self._stop.is_set() else self.status

    def _piece(self, recognizer: Recognizer, started_at: float, start: int, samples: np.ndarray) -> None:
        self.pieces += 1
        phrases = self.phrases()
        if not phrases or len(samples) < SEG_MIN_S * RATE:
            return
        n = len(samples)
        text = recognizer.text(samples)
        got = match(text, phrases, self.sensitivity())
        del samples  # the sound is dropped right here; only the hit time is kept
        if got is None:
            return
        phrase, where = got
        at = started_at + (start + where * n) / RATE  # where the phrase starts inside the piece (by its words)
        if self.last_hit is not None and abs(at - self.last_hit) < MERGE_S:
            return  # the same moment, said twice
        self.last_hit = at
        self.heard.append((round(at, 2), phrase))
        try:
            self.on_hit(at, phrase)
        except Exception:  # noqa: BLE001 - a marker problem never stops listening
            pass

    def view(self) -> dict:
        up = (time.time() - self.started) if self.started else 0.0
        ncpu = os.cpu_count() or 1
        one_core = (self.cpu_s / up * 100) if up > 1 else None
        return {"status": self.status, "error": self.error, "device": self.device,
                "cpu_one_core_pct": None if one_core is None else round(one_core, 2),
                "cpu_pct": None if one_core is None else round(one_core / ncpu, 3),
                "pieces": self.pieces, "last_hit": self.last_hit}
