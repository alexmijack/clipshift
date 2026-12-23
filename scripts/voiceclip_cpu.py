"""How much CPU "Say clip it" uses while a game runs (1.2.96).

    .venv/Scripts/python scripts/voiceclip_cpu.py [--seconds 60] [--mic 30] [--models DIR]

1. --seconds: game sound with talk every few seconds (the test voices, ~50 % speech: worse than a
   real match), played at REAL speed through the same listener the app uses (VAD + Whisper base, CPU).
2. --mic: the real microphone for that long (nothing is saved: the sound stays in memory).
Prints the CPU of this process as % of the whole PC and % of one core. Hard limit: 10 minutes.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))


def measure(lis, seconds: float) -> dict:
    import psutil

    me = psutil.Process()
    me.cpu_percent(None)
    t0, c0 = time.monotonic(), sum(me.cpu_times()[:2])
    lis.start()
    end = t0 + seconds
    while time.monotonic() < end and lis.alive():
        time.sleep(0.5)
    wall, cpu = time.monotonic() - t0, sum(me.cpu_times()[:2]) - c0
    lis.stop()
    n = os.cpu_count() or 1
    return {"seconds": round(wall, 1), "cpu_s": round(cpu, 2), "one_core_pct": round(cpu / wall * 100, 2),
            "pc_pct": round(cpu / wall * 100 / n, 2), "cores": n, "pieces": lis.pieces, "status": lis.status}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--mic", type=float, default=0)
    ap.add_argument("--models", default=os.environ.get("SHARKYCLIPS_VOICECLIP_TEST_MODELS") or "")
    a = ap.parse_args()
    threading.Timer(600, lambda: os._exit(2)).start()  # hard stop
    if a.models:
        os.environ["SHARKYCLIPS_VOICECLIP_MODELS"] = a.models
    import numpy as np

    import test_voiceclip as T
    from sharkyclips import voiceclip as V

    d = V.model_dir()
    if not V.models_ready():
        print("models missing in", d, flush=True)
        return 1
    hits: list = []
    data = sorted(T.DATA.glob("*.flac"))
    parts, t = [], 0.0
    i = 0
    while t < a.seconds:
        g = T._game_sound(3, i) * 0.3
        s = T._load(data[i % len(data)])
        parts += [g, s]
        t += 3 + len(s) / V.RATE
        i += 1
    audio = np.concatenate(parts)[: int(a.seconds * V.RATE)]
    lang = "en"
    lis = V.Listener(lambda: V.ArraySource(audio, realtime=True), lambda: V.WhisperRecognizer(d, lang),
                     lambda: V.SileroSegmenter(d / "silero_vad.onnx"), lambda at, ph: hits.append(ph),
                     lambda: T.PHRASES)
    r = measure(lis, a.seconds + 2)
    print("talk + game sound, real time:", r, "hits:", len(hits), flush=True)
    if a.mic:
        lis = V.Listener(lambda: V.MicSource(None), lambda: V.WhisperRecognizer(d, lang),
                         lambda: V.SileroSegmenter(d / "silero_vad.onnx"), lambda at, ph: hits.append(ph),
                         lambda: T.PHRASES)
        r2 = measure(lis, a.mic)
        print("real microphone:", r2, flush=True)
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
