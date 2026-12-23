"""Hook scoring (1.2.5, kept in polish-1 when the A/B hook test was removed): how strong the first
3 seconds of a clip are, from the source moments the opening shows: motion, loudness punch, face +
smile on the facecam (OpenCV), on-screen text, trigger words. Used by the Easy hook check (hooks.py)
and action tracking (edit/track.py). Nothing here talks to YouTube.

Hook styles:
  flash      the clip's peak moment for 1 s first, then the clip (+ the hook text)
  question   no flash; the hook text is a question
  statement  no flash; the AI's hook text as a statement
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np

from .procs import no_window

STYLES = ("flash", "question", "statement")
FIRST = 3.0  # seconds of the opening that the hook model looks at
QUESTION_FALLBACK = {"en": "What happens next?", "tr": "Sonra ne oluyor?", "de": "Was passiert als Nächstes?",
                     "hu": "Mi történik ezután?", "pl": "Co będzie dalej?", "ru": "Что будет дальше?", "ar": "ماذا سيحدث بعد ذلك؟",
                     "zh": "接下来会发生什么？"}


def style_of(opts: dict, hook_text: str) -> str:
    """The hook style of a plain rendered clip."""
    if opts.get("hook_flash"):
        return "flash"
    t = (hook_text or "").strip()
    if t.endswith(("?", "？", "؟")):
        return "question"
    return "statement"


def question_text(cand: dict, lang: str | None) -> str:
    """A question hook: one of the AI's question titles, else a neutral one."""
    pub = cand.get("publish") or {}
    for t, st in zip(pub.get("titles") or [], pub.get("title_styles") or []):
        t = " ".join(str(t).split())
        if st == "question" and len(t) <= 60:
            return t
    for t in pub.get("titles") or []:
        t = " ".join(str(t).split())
        if t.endswith(("?", "？", "؟")) and len(t) <= 60:
            return t
    return QUESTION_FALLBACK.get(lang or "en", QUESTION_FALLBACK["en"])


def _gray(path: Path, a: float, b: float | None, fps: int = 8, w: int = 27, h: int = 48) -> np.ndarray | None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return None
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats", "-ss", f"{a:.3f}"]
    if b is not None:
        cmd += ["-t", f"{b - a:.3f}"]
    cmd += ["-i", str(path), "-an", "-vf", f"fps={fps},scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "pipe:1"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=300, **no_window()).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    n = len(out) // (w * h)
    return np.frombuffer(out[: n * w * h], np.uint8).reshape(n, h, w).astype(np.float32) / 255 if n else None


def _frame(path: Path, t: float, box: tuple[float, float, float, float] | None, width: int = 320) -> np.ndarray | None:
    """One BGR frame of the source at t (optionally only the facecam box, normalized x y w h)."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return None
    vf = f"crop=iw*{box[2]:.4f}:ih*{box[3]:.4f}:iw*{box[0]:.4f}:ih*{box[1]:.4f}," if box else ""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1",
           "-vf", vf + f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "png", "pipe:1"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=60, **no_window()).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    import cv2

    return cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR)


def face_emotion(frames: list[np.ndarray]) -> dict | None:
    """Share of frames with a face, and with a smile on it (OpenCV's bundled Haar models)."""
    import cv2

    base = Path(cv2.data.haarcascades)
    face_m = cv2.CascadeClassifier(str(base / "haarcascade_frontalface_default.xml"))
    smile_m = cv2.CascadeClassifier(str(base / "haarcascade_smile.xml"))
    if face_m.empty() or not frames:
        return None
    faces = smiles = 0
    for img in frames:
        g = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        found = face_m.detectMultiScale(g, 1.15, 5, minSize=(max(24, g.shape[1] // 10),) * 2)
        if len(found):
            faces += 1
            x, y, w, h = max(found, key=lambda f: f[2] * f[3])
            mouth = g[y + h // 2: y + h, x: x + w]
            if len(smile_m.detectMultiScale(mouth, 1.7, 18, minSize=(max(12, w // 5), max(8, h // 10)))):
                smiles += 1
    return {"face": round(faces / len(frames), 2), "smile": round(smiles / len(frames), 2)}


def score(feats: dict, style: str = "statement", observations: list | None = None, judge: dict | None = None) -> dict:
    """0-100 and the reasons (each feature's points, biggest first)."""
    parts: list[dict] = []

    def add(code: str, pts: float, value=None) -> None:
        if abs(pts) >= 0.5:
            parts.append({"code": code, "points": round(pts, 1), "value": value})

    if feats.get("motion") is not None:
        add("motion", float(np.clip((feats["motion"] - 1.0) * 14, -10, 12)), feats["motion"])
    if feats.get("loudness") is not None:
        add("loudness", float(np.clip(feats["loudness"] * 1.6, -8, 10)), feats["loudness"])
    if feats.get("face") is not None:
        add("face", 6 * feats["face"], feats["face"])
        add("smile", 9 * feats.get("smile", 0.0), feats.get("smile"))
    t = feats.get("text") or {}
    if t.get("present"):
        add("text_length", 6.0 if 2 <= t["words"] <= 7 else (2.0 if t["words"] <= 10 else -3.0), t["words"])
        add("text_question", 3.0 if t.get("question") else 0.0)
        add("text_number", 2.0 if t.get("number") else 0.0)
    else:
        add("no_text", -6.0)
    if feats.get("triggers"):
        add("trigger_words", 8 * min(1.0, feats.get("trigger_weight") or 0.5), ", ".join(feats["triggers"]))
    if feats.get("emotion_events"):
        add("reaction", 4.0 + 2.0 * min(2, len(feats["emotion_events"]) - 1), ", ".join(feats["emotion_events"]))
    if judge is not None:
        add("ai_judgment", (float(judge["score"]) - 5.0) * 3.0, judge["score"])
    total = float(np.clip(50 + sum(p["points"] for p in parts), 0, 100))
    return {"score": round(total, 1), "reasons": sorted(parts, key=lambda p: -abs(p["points"]))}
