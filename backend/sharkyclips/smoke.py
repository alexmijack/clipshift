"""Real (tiny) transcription smoke test on 2 seconds of generated audio.

Always run through run_subprocess(): a broken CUDA/cuDNN install can kill the
process outright, and on Windows loaded DLLs can't be upgraded by pip.

    python -m sharkyclips.smoke --device cuda --compute-type float16
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from .procs import no_window

MARK = "SHARKYCLIPS_SMOKE_RESULT "
BACKEND_DIR = Path(__file__).resolve().parents[1]


def generate_audio(seconds: float = 2.0, sr: int = 16000) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    voice_like = 0.3 * np.sin(2 * np.pi * 180 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t))
    noise = 0.02 * np.random.default_rng(0).standard_normal(len(t))
    return (voice_like + noise).astype(np.float32)


def run(device: str, compute_type: str, device_index: int = 0, model_name: str = "tiny",
        cpu_threads: int = 0, load_only: bool = False) -> dict:
    result: dict = {"ok": False, "device": device, "compute_type": compute_type, "model": model_name}
    samples = generate_audio()
    t0 = time.perf_counter()
    try:
        if device == "mlx":
            import mlx_whisper

            from .hardware import MLX_REPOS
            from .models import mlx_model_path

            mlx_whisper.transcribe(samples, path_or_hf_repo=mlx_model_path(MLX_REPOS["tiny"]),
                                   word_timestamps=True, verbose=None)
        else:
            from . import hardware, memory

            if device == "cuda":
                hardware.setup_cuda_dlls()
            import ctranslate2

            result["ctranslate2"] = ctranslate2.__version__
            if device == "cuda":
                count = ctranslate2.get_cuda_device_count()
                result["cuda_devices"] = count
                if count == 0:
                    raise RuntimeError("ctranslate2 sees no CUDA device (driver too old or "
                                       "CUDA libraries not loadable)")
                result["compute_types"] = sorted(
                    ctranslate2.get_supported_compute_types("cuda", device_index))
            from faster_whisper import WhisperModel

            from .models import faster_whisper_model_path

            if os.environ.get("SHARKYCLIPS_SIMULATE_GPU_FAILURE") and device == "cuda":
                raise RuntimeError("simulated GPU failure (SHARKYCLIPS_SIMULATE_GPU_FAILURE)")
            crash = os.environ.get("SHARKYCLIPS_SIMULATE_CPU_CRASH", "")
            if device == "cpu" and model_name in crash.split(","):
                os._exit(3)  # tests: a native crash while loading (issue #29)
            model = WhisperModel(faster_whisper_model_path(model_name), device=device, device_index=device_index,
                                 compute_type=compute_type, cpu_threads=cpu_threads)
            if load_only:  # issue #29: the CPU check only needs the load (that is what crashed)
                memory.release_model(model)
                result["ok"] = True
                result["seconds"] = round(time.perf_counter() - t0, 2)
                return result
            # No VAD here: we want the encoder + decoder to really run on the device.
            segments, info = model.transcribe(samples, vad_filter=False, word_timestamps=True,
                                              beam_size=1)
            list(segments)
            result["detected_language"] = info.language
            memory.release_model(model)
        result["ok"] = True
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
    result["seconds"] = round(time.perf_counter() - t0, 2)
    return result


def run_subprocess(device: str, compute_type: str, device_index: int = 0,
                   timeout: float = 900, model_name: str = "tiny", cpu_threads: int = 0,
                   load_only: bool = False) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, "-m", "sharkyclips.smoke", "--device", device,
           "--compute-type", compute_type, "--device-index", str(device_index),
           "--model", model_name, "--cpu-threads", str(cpu_threads)] + (["--load-only"] if load_only else [])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, cwd=str(BACKEND_DIR), env=env,
                              **no_window())
    except subprocess.TimeoutExpired:
        return {"ok": False, "device": device, "error": f"timed out after {timeout:.0f}s"}
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith(MARK):
            return json.loads(line[len(MARK):])
    tail = " | ".join((proc.stderr or proc.stdout).strip().splitlines()[-4:])
    return {"ok": False, "device": device, "compute_type": compute_type, "crashed": True,
            "error": f"test process crashed (exit code {proc.returncode}): {tail[:600]}"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--compute-type", default="int8")
    ap.add_argument("--device-index", type=int, default=0)
    ap.add_argument("--model", default="tiny")
    ap.add_argument("--cpu-threads", type=int, default=0)
    ap.add_argument("--load-only", action="store_true")
    args = ap.parse_args()
    res = run(args.device, args.compute_type, args.device_index, args.model, args.cpu_threads, args.load_only)
    print(MARK + json.dumps(res), flush=True)


if __name__ == "__main__":
    main()
