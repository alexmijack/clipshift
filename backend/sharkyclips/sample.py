"""The built-in sample project (1.2.78): new users see a result in under a minute, without a video of their own.

assets/sample/sharkyclips-sample.mp4 is 104 s of the synthetic demo stream (docs/demo/make_sample.py:
an ffmpeg-drawn game, the OS speech voice, the logo as facecam, no third-party content) and
transcript.json its Whisper transcript, made once when the sample was built. So the sample runs the
normal Easy pipeline (import -> highlights -> renders) but skips everything slow: no transcription,
no AI titles, no voice pass, no strict swear check (meta "sample": true).
"""

from __future__ import annotations

import json
from pathlib import Path

from .errors import ClipShiftError
from .project import Project, make_project_id, project_for_id

ASSET = Path(__file__).resolve().parent / "assets" / "sample"
VIDEO = ASSET / "sharkyclips-sample.mp4"
TRANSCRIPT = ASSET / "transcript.json"
TITLE = "ClipShift sample: Neon Drift"


def project_id() -> str:
    src = VIDEO.resolve()
    return make_project_id(src.stem, f"file:{src}:{src.stat().st_size}")


def is_sample(project: Project) -> bool:
    try:
        return bool(project.load_meta().get("sample"))
    except Exception:  # noqa: BLE001
        return False


def prepare() -> Project:
    """The sample's project folder with the shipped transcript in it (before the import job runs)."""
    if not VIDEO.is_file() or not TRANSCRIPT.is_file():
        raise ClipShiftError("The sample video is missing from this installation.",
                               "Reinstall ClipShift, or try it with a video of your own.")
    project = project_for_id(project_id())
    project.dir.mkdir(parents=True, exist_ok=True)
    if not project.transcript_path.is_file():
        data = json.loads(TRANSCRIPT.read_text(encoding="utf-8"))
        data["project_id"] = project.id
        project.transcript_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return project


def mark(project: Project) -> None:
    """After the import: a clear title and the flag that skips the slow steps."""
    meta = project.load_meta()
    meta.update(sample=True, title=TITLE, mode="gaming")
    project.save_meta(meta)


def refuse_publish(project: Project) -> None:
    """The sample is never uploaded anywhere (it isn't the user's content)."""
    if is_sample(project):
        raise ClipShiftError("This is the sample project: it can't be posted.",
                               "Try ClipShift with a video of your own to post clips.", code="sample")
