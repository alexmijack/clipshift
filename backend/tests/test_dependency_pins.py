"""1.2.83 (Dependabot PR #33): OpenCV 5 removed ``cv2.CascadeClassifier`` and the bundled face
model, which broke facecam / cover detection. Keep the requirement below 5 and Dependabot away
from 5.x until that code uses another detector."""

from __future__ import annotations

import re
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]


def test_opencv_stays_below_5_in_requirements():
    req = (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    line = next(ln for ln in req.splitlines() if ln.startswith("opencv-python-headless"))
    assert re.search(r"<\s*5(\b|[,\s])", line), line


def test_dependabot_ignores_opencv_5():
    cfg = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert re.search(r"dependency-name:\s*opencv-python-headless\s*\n\s*versions:\s*\[\">=5\"\]", cfg)


def test_installed_opencv_has_the_face_detector():
    assert hasattr(cv2, "CascadeClassifier")
    face = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    assert face.is_file()
    assert not cv2.CascadeClassifier(str(face)).empty()
