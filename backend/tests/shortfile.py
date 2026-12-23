"""A real 1080x1920 H.264 / AAC clip for tests that share one (1.2.108: a file that can't be read is never sent).
Made once per run, then copied; padded to `size` with an empty MP4 box. Without ffmpeg: a dummy file."""

from __future__ import annotations

import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

_made: dict[str, bytes] = {}


def make(path: Path, vf: str = "", seconds: float = 5.0, size: str = "1080x1920", args: tuple = (), audio: bool = True,
         before: tuple = ()) -> Path:
    """Any test clip with ffmpeg: `vf` extra filters, `args` extra output options."""
    cmd = [shutil.which("ffmpeg") or "ffmpeg", "-y", "-v", "error", *before, "-f", "lavfi", "-i",
           f"color=c=0x204060:size={size}:rate=10:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={seconds}"]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "32k",
            "-movflags", "+faststart", *args, str(path)]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


def data(size: int = 0, mark: str = "") -> bytes:
    """The bytes of a clip that fits every platform, at least `size` long; `mark` makes it a different file."""
    if not shutil.which("ffmpeg"):
        return (f"SHARKYCLIPS TEST CLIP {mark} ".encode() + b"\0" * size)[:max(size, 64)]
    if "clip" not in _made:
        with tempfile.TemporaryDirectory(prefix="sc-short-") as d:
            _made["clip"] = make(Path(d) / "c.mp4").read_bytes()
    out = _made["clip"]
    free = max(size - len(out), 64)
    return out + struct.pack(">I", free) + b"free" + mark.encode()[:free - 8].ljust(free - 8, b"\0")


def write(path: Path, size: int = 0, mark: str = "") -> Path:
    path.write_bytes(data(size, mark))
    return path
