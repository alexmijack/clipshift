"""What the long video's editor sees in the picture (1.2.109): a few numbers a moment, read fast and small.

  gray     how colourful the picture is. Many games (League of Legends, ...) take the colour out while you are
           dead: a sudden drop that lasts a few seconds to a minute = you wait to come back. Looked at in three
           places, the middle and both sides, and two of them must agree: an open shop or scoreboard covers the
           middle (dark when you live, colourful when you are dead), a camera at most one side.
  still    how much the picture changes. Champion select, loading screens and menus hardly move.

Two looks a second in the end, but first only the video's keyframes are read (a 42-minute recording: 10 s instead of
3 minutes), then the few seconds around every change. Kept in <project>/cache/long/vision.npz, so a video is looked
at once. Memory: a few hundred KB for an hour.
"""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import numpy as np

from . import governor, procs
from .errors import ClipShiftError
from .project import Project

VERSION = 2
FPS = 2.0
W, H = 160, 90
PART_S = 60.0  # one decoder call for a full look: a cancel / a share never waits longer than this takes
KEY_PART_S = 600.0  # ... for the keyframes only
KEY_MAX_S = 6.0  # keyframes further apart than this say too little: the whole video is read
# the middle of the game picture, and its two sides (no minimap, chat, item bar, corner camera)
ZONES = ((0.22, 0.12, 0.80, 0.68), (0.02, 0.26, 0.19, 0.62), (0.81, 0.22, 0.98, 0.64))

GRAY_DROP = 0.62  # gray = this much of the usual colour of the minutes around it, or less
GRAY_STAY = 0.78  # ... and it goes on below this
GRAY_MIN_S, GRAY_MAX_S = 4.0, 95.0
GRAY_GAP_S = 4.0  # a flash in between (a spell, a menu) doesn't end it
GRAY_EDGE_S = 2.0  # the colour goes away within this time (a dark map or a menu fades in slowly or stays)
STILL_MOVE = 0.9  # mean change of brightness (0-255) between two looks
STILL_MIN_S = 6.0


def _cache(project: Project) -> Path:
    return project.cache_dir / "long" / "vision.npz"


def _cmd(src: Path, start: float, length: float, cuda: bool, keys: bool) -> list[str]:
    head = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-skip_frame", "nokey" if keys else "noref"]
    first, last = ("", f",fps={FPS:g}") if keys else (f"fps={FPS:g},", "")
    if cuda:
        head += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
        vf = f"{first}scale_cuda={W}:{H}:format=nv12,hwdownload,format=nv12{last}"
    else:
        head += ["-threads", "2"]
        vf = f"{first}scale={W}:{H}:flags=fast_bilinear,format=nv12{last}"
    return head + ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src), "-an", "-sn", "-vf", vf,
                   "-f", "rawvideo", "-pix_fmt", "nv12", "-"]


def _read(src: Path, start: float, length: float, cuda: bool, keys: bool = False) -> np.ndarray:
    proc = subprocess.Popen(_cmd(src, start, length, cuda, keys), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            **procs.no_window())
    procs.track(proc)
    try:
        out, err = proc.communicate(timeout=300)
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    finally:
        procs.untrack(proc)
    size = W * H * 3 // 2
    n = len(out) // size
    if proc.returncode != 0 and n == 0:
        raise RuntimeError(err.decode("utf-8", "replace").strip()[-300:] or "ffmpeg failed")
    return np.frombuffer(out[: n * size], np.uint8).reshape(n, size)


def measure(raw: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """NV12 frames -> (colour of the three zones, brightness of the middle, change from the frame before)."""
    n = len(raw)
    if n == 0:
        z = np.zeros(0, np.float32)
        return np.zeros((0, 3), np.float32), z, z
    uv = raw[:, W * H:].reshape(n, H // 2, W // 2, 2)
    colour = np.zeros((n, 3), np.float32)
    for k, (x0, y0, x1, y1) in enumerate(ZONES):
        z = uv[:, int(y0 * H / 2): int(y1 * H / 2), int(x0 * W / 2): int(x1 * W / 2)].astype(np.float32) - 128.0
        colour[:, k] = np.sqrt((z ** 2).sum(axis=3)).mean(axis=(1, 2))
    x0, y0, x1, y1 = ZONES[0]
    y = raw[:, : W * H].reshape(n, H, W)[:, int(y0 * H): int(y1 * H), int(x0 * W): int(x1 * W)].astype(np.float32)
    move = np.zeros(n, np.float32)
    if n > 1:
        move[1:] = np.abs(np.diff(y, axis=0)).mean(axis=(1, 2))
        move[0] = move[1]
    return colour, y.mean(axis=(1, 2)), move


class _Scan:
    def __init__(self, src: Path, duration: float):
        from .game.frames import cuda_decode_available

        self.src, self.duration, self.cuda = src, duration, cuda_decode_available()
        self.n = int(np.ceil(duration * FPS))
        self.colour = np.zeros((self.n, 3), np.float32)
        self.luma, self.move = np.zeros(self.n, np.float32), np.zeros(self.n, np.float32)

    def look(self, a: float, n: float, keys: bool) -> None:
        try:
            raw = _read(self.src, a, n, self.cuda, keys)
        except RuntimeError:
            if not self.cuda:
                raise
            raw = _read(self.src, a, n, False, keys)  # a format the graphics card can't read
        c, y, m = measure(raw)
        i = int(round(a * FPS))
        k = min(len(c), self.n - i)
        self.colour[i:i + k], self.luma[i:i + k], self.move[i:i + k] = c[:k], y[:k], m[:k]

    def run(self, parts: list[tuple[float, float]], keys: bool, tell: Callable[[float], None]) -> None:
        g, job = governor.get(), governor.current_job()
        workers = 1 if g is not None and not g.full_speed() else 3 if self.cuda else 2

        def work(a: float, n: float) -> None:
            governor.set_current_job(job)  # (its thread: so a cancel also ends this decoder)
            self.look(a, n, keys)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i in range(0, len(parts), workers):  # a few at a time, a safe point in between (a share goes first)
                governor.checkpoint()
                for fut in [pool.submit(work, a, n) for a, n in parts[i:i + workers]]:
                    fut.result()
                tell(min(1.0, (i + workers) / len(parts)))

    def spread(self) -> float:
        """After the keyframe look every moment repeats the keyframe before it. Give each repeat that keyframe's own
        change, and say how far apart the keyframes are (the longest usual distance)."""
        new = np.flatnonzero(self.move > 0)
        if len(new) < 2:
            return 1e9 if self.n > KEY_MAX_S * FPS else 0.0
        at = np.maximum(0, np.searchsorted(new, np.arange(self.n), side="right") - 1)
        self.move = self.move[new[at]]
        return float(np.percentile(np.diff(new), 90)) / FPS

    def data(self) -> dict:
        return {"colour": self.colour, "luma": self.luma, "move": self.move}


def _grid(duration: float, step: float) -> list[tuple[float, float]]:
    return [(float(a), min(step, duration - a)) for a in np.arange(0.0, duration, step) if duration - a > 0.4]


def scan(project: Project, on_progress: Callable[[float], None] | None = None) -> dict:
    """{"colour", "luma", "move"} arrays at FPS looks a second (cached for the source file)."""
    src = project.source_path
    if src is None or not Path(src).is_file():
        raise ClipShiftError("The original video of this project is missing.")
    src = Path(src)
    duration = float(project.load_meta().get("duration") or 0)
    stamp = f"{VERSION}:{src.stat().st_size}:{duration:.2f}"
    p = _cache(project)
    if p.is_file():
        try:
            with np.load(p, allow_pickle=False) as d:
                if str(d["stamp"]) == stamp:
                    return {k: d[k] for k in ("colour", "luma", "move")}
        except Exception:  # noqa: BLE001 - a broken cache is made again
            pass
    tell = on_progress or (lambda _f: None)
    s = _Scan(src, duration)
    try:
        s.run(_grid(duration, KEY_PART_S), True, lambda f: tell(0.4 * f))
        far = s.spread()
    except RuntimeError:
        far = 1e9
    if far > KEY_MAX_S:
        s.run(_grid(duration, PART_S), False, lambda f: tell(0.4 + 0.6 * f))
    else:
        edges = sorted(t for run in _gray_runs(s.data()) for t in run)
        near: list[list[float]] = []
        for t in edges:
            a, b = max(0.0, np.floor(t - far - 1)), min(duration, t + 2.0)
            if near and a <= near[-1][1] + 1:
                near[-1][1] = max(near[-1][1], b)
            else:
                near.append([a, b])
        if near:
            s.run([(a, b - a) for a, b in near if b - a > 0.5], False, lambda f: tell(0.4 + 0.6 * f))
    governor.checkpoint()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("vision.part.npz")
    np.savez_compressed(tmp, stamp=stamp, **s.data())
    tmp.replace(p)
    return s.data()


def _spans(mask: np.ndarray, gap: int = 0) -> list[tuple[int, int]]:
    """Runs of True as [i, j); runs less than `gap` apart are one."""
    out: list[list[int]] = []
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    for a, b in zip(edges[::2], edges[1::2], strict=True):
        if out and a - out[-1][1] <= gap:
            out[-1][1] = int(b)
        else:
            out.append([int(a), int(b)])
    return [(a, b) for a, b in out]


def _ratio(v: dict, fps: float = FPS) -> np.ndarray:
    """How colourful each moment is against the minutes around it (1 = as usual): the middle one of the zones."""
    c = np.asarray(v["colour"])
    n = len(c)
    win, step = int(90 * fps), max(1, int(5 * fps))
    usual = np.empty_like(c)
    for i in range(0, n, step):  # (the upper part: the gray time itself must not pull it down)
        usual[i:i + step] = np.percentile(c[max(0, i - win): i + win], 65, axis=0)
    return np.median(c / np.maximum(usual, 1.0), axis=1)


def _gray_runs(v: dict, fps: float = FPS) -> list[tuple[float, float]]:
    """Runs without colour. They start with a clear drop and go on while the picture stays paler than usual: team
    fights and abilities bring colour into the gray picture for a moment."""
    n = len(v["colour"])
    if n < int(30 * fps):
        return []
    r = _ratio(v, fps)
    k = int(2 * fps)
    calm = np.array([np.median(r[max(0, i - k): i + k + 1]) for i in range(n)])
    out = []
    for a, b in _spans((calm < GRAY_STAY) & (v["luma"] > 8), gap=int(GRAY_GAP_S * fps)):  # (black isn't gray)
        low = np.flatnonzero(r[a:b] < GRAY_DROP)
        if len(low) < 0.4 * (b - a):
            continue
        i = a + int(low[0])
        while i > max(0, a - k) and r[i - 1] < GRAY_STAY:
            i -= 1
        j = b
        while j < min(n, b + k) and r[j] < GRAY_STAY:
            j += 1
        while j > i and r[j - 1] >= GRAY_STAY:
            j -= 1
        out.append((i / fps, j / fps))
    return out


def gray_spans(v: dict, fps: float = FPS) -> list[tuple[float, float]]:
    """The stretches where the picture lost its colour: you are dead and wait (video seconds)."""
    r = _ratio(v, fps) if len(v["colour"]) else np.zeros(0)
    out = []
    edge = int(GRAY_EDGE_S * fps)
    for a, b in _gray_runs(v, fps):
        if not GRAY_MIN_S <= b - a <= GRAY_MAX_S:
            continue
        i = int(a * fps)
        if i > edge and float(r[i - edge - 1: i + 1].max()) < 0.85:
            continue  # it faded slowly: a dark place, not a death
        out.append((round(a, 2), round(b, 2)))
    return out


def still_spans(v: dict, fps: float = FPS) -> list[tuple[float, float]]:
    """Menus, champion select, loading screens: hardly anything moves."""
    m = v["move"]
    if not len(m):
        return []
    return [(round(a / fps, 2), round(b / fps, 2)) for a, b in _spans(m < STILL_MOVE, gap=int(2 * fps))
            if (b - a) / fps >= STILL_MIN_S]
