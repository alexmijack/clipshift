"""Laughter / shouting / cheering via a small, free, pretrained audio-event model.

Model: CED-mini (AudioSet, 527 sound classes, Apache-2.0), run with sherpa-onnx,
which ships prebuilt wheels for Windows, macOS (Intel + Apple Silicon) and Linux
- no PyTorch needed. The int8 model is ~10 MB and runs at a few hundred times
realtime on a CPU, so it stays on the CPU and keeps the GPU free for Whisper/LLM.

If sherpa-onnx or the model is missing, the signal is skipped (doctor says why).

1.2.107: an analysis never waits for the model. start_download() fetches it in a background thread
(started with the first import, resumed on the next app start); until it is there the other signals
do the work, and the next analysis uses it. A broken connection continues where it stopped, also
after a restart. The UI shows download_state() (/api/laugh-model, components/LaughModel.tsx).
"""

from __future__ import annotations

import hashlib
import os
import tarfile
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from ... import audio as audio_mod
from ... import config, downloads
from ...errors import ClipShiftError
from .base import (ReasonEvent, Signal, SignalResult, SignalUnavailable, clip01, local_peaks,
                   register)

MODEL_NAME = "sherpa-onnx-ced-mini-audio-tagging-2024-04-19"
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
             f"audio-tagging-models/{MODEL_NAME}.tar.bz2")
MODEL_BYTES = 47_658_399  # the archive; about 10 MB stay on disk
MODEL_FILES = ("model.int8.onnx", "class_labels_indices.csv")
# 1.2.52: the download is checked before anything from it is used (supply chain)
MODEL_SHA256 = "bec8bfa0af2c20ec3a9e7c6dd6c92d0fb6e96d6b25370ebe7a48e7283a60a02c"
FILE_SHA256 = {"model.int8.onnx": "ff29f39f9fbe637f72535160e9d006d61d872fdab0fce838672265b9b38cf946",
               "class_labels_indices.csv": "cdd1049833c4b86127c2773ac0d14a2754b6a6d0d1798002ed5c66e699708429"}

WINDOW_S = 2.0
HOP_S = 2.0  # non-overlapping: 2 s resolution is plenty for laughter, and half the work
GROUPS = {
    "laughter": {"Laughter", "Baby laughter", "Giggle", "Snicker", "Belly laugh",
                 "Chuckle, chortle"},
    "shouting": {"Shout", "Yell", "Children shouting", "Battle cry", "Whoop", "Bellow"},
    "screaming": {"Screaming"},  # 1.2.77: its own reason ("Scream"), not just "Shouting"
    "cheering": {"Cheering", "Applause", "Crowd", "Clapping"},
}
GROUP_SCALE = {"laughter": 0.45, "shouting": 0.45, "screaming": 0.4, "cheering": 0.5}


def model_dir() -> Path:
    return config.config_dir() / "models" / "ced-mini"


def model_ready() -> bool:
    return all((model_dir() / f).is_file() for f in MODEL_FILES)


def sherpa_installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("sherpa_onnx") is not None


def _remote() -> downloads.Remote:
    return downloads.Remote(MODEL_URL, MODEL_SHA256, MODEL_BYTES, "download.tar.bz2")


def _archive() -> Path:
    return model_dir() / _remote().name  # written as download.tar.bz2.part until it is complete


def ensure_model(show_progress: bool = True, on_progress: Callable[[int, int], None] | None = None,
                 tries: int = 6) -> Path:
    """Download the ~47 MB archive once and keep only the two files we need. Blocks until it is
    done (doctor); an analysis uses start_download() instead."""
    d = model_dir()
    if model_ready():
        return d
    d.mkdir(parents=True, exist_ok=True)
    with _one_process(d):
        if model_ready():  # another ClipShift process (doctor, the CLI) got it meanwhile
            return d
        if show_progress:
            from ...ui import download_progress

            with download_progress() as prog:
                task = prog.add_task("Audio event model", total=MODEL_BYTES)
                archive = downloads.fetch(_remote(), _archive(), lambda n, _t: prog.update(task, completed=n),
                                          label="audio event model")
        else:
            archive = downloads.fetch(_remote(), _archive(), on_progress, label="audio event model",
                                      tries=tries)
        try:
            _extract(archive, d)
        except downloads.DamagedDownload:
            archive.unlink(missing_ok=True)
            raise
        except (tarfile.TarError, EOFError, OSError) as exc:
            if isinstance(exc, OSError) and exc.errno:
                raise  # the disk (full, locked), not the archive: keep it and unpack it later
            archive.unlink(missing_ok=True)
            raise downloads.DamagedDownload(f"the model download can't be unpacked: {exc}") from exc
    return d


class _one_process:
    """Two processes must not write the same .part file: the second one waits for the first."""

    def __init__(self, folder: Path):
        self.path = folder / "download.lock"

    def __enter__(self):
        from ... import instance

        self.f = open(self.path, "a+")  # noqa: SIM115 - held while downloading; the OS frees it after a crash
        while not instance._lock(self.f):
            time.sleep(0.5)
        return self

    def __exit__(self, *exc) -> None:
        self.f.close()


def _extract(archive: Path, d: Path) -> None:
    # Extract only known file names, by content: no paths from the archive are used. Each file gets its
    # name only when it is complete: an analysis may look for the model at any moment.
    with tarfile.open(archive, "r:bz2") as tar:
        for member in tar:
            base = member.name.rsplit("/", 1)[-1]
            if base in MODEL_FILES and member.isfile():
                src = tar.extractfile(member)
                if src is not None:
                    data = src.read()
                    if hashlib.sha256(data).hexdigest() != FILE_SHA256[base]:
                        raise downloads.DamagedDownload(f"{base} in the model download has the wrong checksum")
                    tmp = d / (base + ".tmp")
                    tmp.write_bytes(data)
                    os.replace(tmp, d / base)
    archive.unlink(missing_ok=True)
    if not model_ready():
        raise downloads.DamagedDownload("model archive did not contain the expected files")


# ------------------------------------------------------------------ in the background (1.2.107)

RETRY_S = (15, 30, 60, 120, 300)  # waits between tries while the connection is down
MAX_DAMAGED = 2  # a file that arrives wrong twice isn't fetched over and over

_dl_lock = threading.Lock()
_dl: dict = {"state": "idle", "done": 0}  # idle | downloading | waiting (no connection) | failed
_thread: threading.Thread | None = None


def downloads_off() -> bool:
    return bool(os.environ.get("SHARKYCLIPS_NO_DOWNLOADS") or os.environ.get("SHARKYCLIPS_NO_LAUGH_DOWNLOAD"))


def download_state() -> dict:
    """For the UI: state, bytes done / total."""
    if model_ready():
        return {"state": "ready", "done": MODEL_BYTES, "total": MODEL_BYTES}
    with _dl_lock:
        return {**_dl, "total": MODEL_BYTES}


def start_download() -> bool:
    """Fetch the model in the background. True while a download runs; returns at once."""
    global _thread
    if downloads_off() or not sherpa_installed() or model_ready():
        return False
    with _dl_lock:
        if _thread is not None and _thread.is_alive():
            return True
        _dl.update(state="downloading", done=downloads.partial_bytes(_archive()))
        _thread = threading.Thread(target=_download_loop, name="laughter-model-download", daemon=True)
        _thread.start()
    return True


def resume_download() -> bool:
    """On app start: a download the last run didn't finish goes on."""
    if model_ready():
        _archive().unlink(missing_ok=True)  # the app ended right after unpacking
        return False
    return downloads.partial_bytes(_archive()) > 0 and start_download()


def _download_loop() -> None:
    from ...ui import console

    def note(**kw) -> None:
        with _dl_lock:
            _dl.update(kw)

    tries = damaged = 0
    while True:
        before = downloads.partial_bytes(_archive())
        try:
            ensure_model(show_progress=False, on_progress=lambda n, _t: note(state="downloading", done=n), tries=2)
            console.print("[dim]Laughter detection is ready (used from the next analysis on).[/]")
            return
        except downloads.DamagedDownload as exc:
            damaged += 1
            console.print(f"[yellow]Laughter model: {exc}[/]")
            if damaged >= MAX_DAMAGED:
                note(state="failed", done=0)  # the next analysis or app start tries again
                return
            error: Exception = exc
        except Exception as exc:  # noqa: BLE001 - offline, disk full, server error: try again later
            error = exc
        have = downloads.partial_bytes(_archive())
        tries = 0 if have > before else tries + 1
        wait = RETRY_S[min(tries, len(RETRY_S) - 1)]
        note(state="waiting", done=have)
        reason = error.message if isinstance(error, ClipShiftError) else f"{type(error).__name__}: {error}"
        console.print(f"[dim]Laughter model: {reason} Trying again in {wait} s.[/]")
        time.sleep(wait)


@register
class LaughterSignal(Signal):
    name = "laughter"
    version = 4
    cacheable = True

    def check(self, ctx) -> None:
        if not sherpa_installed():
            raise SignalUnavailable("sherpa-onnx not installed (python -m pip install sherpa-onnx)")
        if not model_ready():  # never wait for it here (1.2.107)
            start_download()
            raise SignalUnavailable("the laughter model isn't downloaded yet; it is used from the next analysis on")

    def cache_key(self, ctx) -> str:
        return super().cache_key(ctx) + MODEL_NAME[-10:]

    def compute(self, ctx) -> SignalResult:
        from concurrent.futures import ThreadPoolExecutor

        import psutil
        import sherpa_onnx

        d = model_dir()
        # Several single-threaded taggers working on different windows scale much better
        # than one multi-threaded tagger (measured), and leave cores free on small CPUs.
        from ... import governor

        physical = psutil.cpu_count(logical=False) or 2
        budget = governor.cpu_threads(psutil.cpu_count() or 2) * physical // (psutil.cpu_count() or 2)
        workers = max(1, min(6, budget // 2))
        taggers = [sherpa_onnx.AudioTagging(sherpa_onnx.AudioTaggingConfig(
            model=sherpa_onnx.AudioTaggingModelConfig(
                ced=str(d / "model.int8.onnx"), num_threads=1, provider="cpu"),
            labels=str(d / "class_labels_indices.csv"), top_k=527)) for _ in range(workers)]

        sr = audio_mod.SAMPLE_RATE
        n = ctx.n
        win = int(WINDOW_S * sr)
        group_scores = {g: np.zeros(n) for g in GROUPS}

        def tag(worker: int, x: np.ndarray, offsets: list[int]) -> list[tuple[int, dict]]:
            tagger, out = taggers[worker], []
            for k in offsets[worker::workers]:
                governor.gate()
                seg = x[k:k + win]
                if len(seg) < sr // 2 or float(np.abs(seg).max(initial=0.0)) < 1e-3:
                    continue
                stream = tagger.create_stream()
                stream.accept_waveform(sr, seg)
                probs = {e.name: e.prob for e in tagger.compute(stream)}
                out.append((k, {g: max(probs.get(lbl, 0.0) for lbl in labels)
                                for g, labels in GROUPS.items()}))
            return out

        from ...ui import time_progress

        block_s = 600.0
        t = 0.0
        with time_progress() as prog, ThreadPoolExecutor(workers) as pool:
            task = prog.add_task("Listening for laughter", total=ctx.duration)
            while t < ctx.duration:
                x = audio_mod.read_wav_segment(ctx.audio_path, t, t + block_s)
                offsets = list(range(0, len(x), int(HOP_S * sr)))
                for part in pool.map(lambda w: tag(w, x, offsets), range(workers)):
                    for k, probs in part:
                        sec = int(t + k / sr)
                        for g, p in probs.items():
                            for s in range(sec, min(n, sec + int(WINDOW_S))):
                                group_scores[g][s] = max(group_scores[g][s], p)
                t += block_s
                prog.update(task, completed=min(t, ctx.duration))

        scaled = {g: clip01(v / GROUP_SCALE[g]) for g, v in group_scores.items()}
        scaled["cheering"] *= 0.8
        scores = np.maximum.reduce(list(scaled.values()))
        events = []
        for i in local_peaks(scores, 0.5, 4):
            g = max(scaled, key=lambda k: scaled[k][i])
            events.append(ReasonEvent(float(i), "scream" if g == "screaming" else g, None, float(scores[i])))
        return SignalResult(self.name, scores, events, {
            "provider": "cpu", "workers": workers,
            "seconds_with": {g: int((v >= 0.5).sum()) for g, v in scaled.items()},
        })
