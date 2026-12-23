"""Make the built-in sample project's video (1.2.78): the first two rounds of the synthetic demo stream.

Same rules as make_demo.py: nothing from a real stream, game or person (ffmpeg-drawn "game", the
operating system's speech synthesizer, the ClipShift logo as the facecam). Two rounds = 104 s
with two big moments, encoded small (854x480) because it ships inside the app:

    python docs/demo/make_sample.py <out-dir>
    -> <out-dir>/sharkyclips-sample.mp4

Then transcribe it once (CPU is fine) and save the transcript next to it:

    python docs/demo/make_sample.py --transcribe <out-dir>/sharkyclips-sample.mp4
    -> backend/sharkyclips/assets/sample/transcript.json (+ the video copied there)
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ASSET = REPO / "backend" / "sharkyclips" / "assets" / "sample"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "backend"))

import make_demo as md  # noqa: E402

ROUNDS = 2


def make(out: Path) -> Path:
    md.ROUNDS = md.ROUNDS[:ROUNDS]
    md.BOOM_AT = md.BOOM_AT[:ROUNDS]
    md.DUR = md.ROUND * ROUNDS
    md.SCRIPT = [(i * md.ROUND + t, text, hype) for i, r in enumerate(md.ROUNDS) for t, text, hype in r]
    md.BOOMS = sorted({i * md.ROUND + b + d for i, b in enumerate(md.BOOM_AT) for d in (0.0, 2.6)})
    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    md._audio(work, work / "mix.wav")
    md._video(work / "mix.wav", work / "full.mp4")
    final = out / "sharkyclips-sample.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(work / "full.mp4"), "-vf", "scale=854:480",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "30", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-b:a", "64k", "-ac", "1", "-movflags", "+faststart", str(final)], check=True)
    shutil.rmtree(work, ignore_errors=True)
    return final


def transcribe(video: Path) -> Path:
    """Whisper (small, CPU) on the sample; the transcript ships with the app, so the sample needs no AI."""
    import os
    import tempfile

    os.environ.setdefault("SHARKYCLIPS_HOME", tempfile.mkdtemp(prefix="sc-sample-home-"))
    os.environ["SHARKYCLIPS_NO_MIGRATE"] = "1"
    from sharkyclips import audio, config, transcribe as tx
    from sharkyclips.project import Project

    config.update(force_cpu=True, workspace=str(Path(os.environ["SHARKYCLIPS_HOME"]) / "ws"))
    p = Project("sample_tx", Path(os.environ["SHARKYCLIPS_HOME"]) / "ws" / "sample_tx")
    p.dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(video, p.dir / "source.mp4")
    audio.extract_audio(p.dir / "source.mp4", p.audio_path)
    t = tx.transcribe_project(p, lang="en", model="small", force=True)
    keep = {k: t[k] for k in ("version", "language", "language_name", "language_native_name", "language_supported",
                              "is_rtl", "duration", "stats", "segments")}
    keep["request"] = {"language": "auto", "model": "auto"}
    keep["model"], keep["backend"], keep["device"] = t.get("model"), t.get("backend"), "cpu"
    keep["created_at"] = "2026-11-28T00:00:00+00:00"
    keep["timing"] = {"compute_seconds": 0, "realtime_factor": None}
    ASSET.mkdir(parents=True, exist_ok=True)
    shutil.copy(video, ASSET / "sharkyclips-sample.mp4")
    dest = ASSET / "transcript.json"
    dest.write_text(json.dumps(keep, ensure_ascii=False, indent=None, separators=(",", ":")) + "\n", encoding="utf-8")
    return dest


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--transcribe":
        print(transcribe(Path(sys.argv[2]).resolve()))
    elif len(sys.argv) == 2:
        print(make(Path(sys.argv[1]).resolve()))
    else:
        raise SystemExit(__doc__)
