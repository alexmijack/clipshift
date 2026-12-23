"""The long video's sound (1.2.109): 48 kHz stereo, built piece by piece so an hour of it never sits in memory.

Every piece of the plan (longedit.finish) is whole frames; its sound is exactly as long: sample n of frame k is
round(k / fps * 48000), counted from the start of the video, so the sound can't drift from the picture however
many cuts there are. At a cut each side borrows 15 ms from the part that was left out and the two are crossfaded
(no click); at a dip to black the sound goes down and up with the picture.

Swears get the same bleeps as in a Short (edit/plan.py over every kept part: the deep check, your own bleep and
unbleep choices of every clip), one level in the whole video. At the end the whole sound is brought to -14 LUFS
(what YouTube plays at) with the peaks under -1 dB.
"""

from __future__ import annotations

import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from . import governor, procs
from .edit import audiomix, loudness
from .errors import ClipShiftError, require_tool
from .project import Project

SR = audiomix.SR
XFADE = 0.03
BLOCK = SR * 10  # what is read and worked on at a time
TARGET_LUFS, CEILING_DB = -14.0, -1.5
GAIN_MAX_DB = 24.0


def sample_of(frame: int, fps: Fraction) -> int:
    return round(Fraction(frame * SR) / fps)


# ===================================================================== what is bleeped


def merged_edit(project: Project) -> dict:
    """Your bleep choices of every clip (source times), as one edit."""
    from .web import state

    hl = state.load_highlights(project) or {}
    review = state.load_review(project, hl)
    out: dict[str, list] = {}
    for c in hl.get("candidates") or []:
        e = state.effective_cand(c, review)["edit"]
        for k in ("bleep", "unbleep", "bleep_set"):
            out.setdefault(k, []).extend(e.get(k) or [])
    return {k: v for k, v in out.items() if v}


def options(project: Project):
    """The project's clip options with everything off that isn't about swears."""
    from .clips import ClipOptions
    from .web import state

    o = dict((state.load_review(project).get("options") or {}))
    from . import easy as E

    if E.load(project).get("bleep") is False:  # 1.2.122: the video's "Bleep swears" switch (add-video screen)
        o.update(E.bleep_options(False))
    return ClipOptions.from_dict({**o, "cuts": "off", "zoom": "off", "music": False, "brand": False, "loop": False,
                                  "replay": "off", "memes": "off", "chat_bubbles": False, "dub": "",
                                  "hook_flash": False, "speedup": "off"})


def bleeps(project: Project, kept: list[tuple[float, float]]) -> tuple[list[tuple[float, float]], str, str]:
    """(source ranges, "bleep" | "mute" | "off", sound) for the kept parts: the same rules as a Short."""
    from .edit import plan as plan_mod
    from .longedit import subtract, union
    from .voices import swearscan

    opts, edit = options(project), merged_edit(project)
    scan = swearscan.load(project) or {}
    seen = union([(float(a), float(b)) for a, b in scan.get("ranges") or []])
    regions = []  # a part the deep check heard and one it didn't are looked at apart (it counts only where it ran)
    for a, b in union([(a - 0.3, b + 0.3) for a, b in kept]):
        a = max(0.0, a)
        rest = subtract([(a, b)], seen)
        regions += rest + subtract([(a, b)], rest)
    ranges: list[tuple[float, float]] = []
    mode, sound = "off", "classic"
    for a, b in sorted(regions):
        if b - a < 0.05:
            continue
        p = plan_mod.build(project, {"id": "long", "start": a, "end": b, "edit": edit}, opts, vertical=True, fps=1000.0)
        if p.bleep_mode != "off":
            mode, sound = p.bleep_mode, p.bleep_sound
        ranges += p.bleep_src
    for fixes in swearscan.load_fixes(project).values():  # widened after a clip's check heard a rest of the swear
        ranges += [(float(x), float(y)) for x, y in fixes if any(x < b + 0.2 and y > a - 0.2 for a, b in ranges)]
    return plan_mod.merge(ranges, plan_mod.BLEEP_MERGE_GAP), mode, sound


def voice_level(project: Project, kept: list[tuple[float, float]]) -> float:
    """One bleep level for the whole video: 3 dB under its speech (as audiomix.apply_bleeps does per clip)."""
    from .audio import read_wav_segment

    if not project.audio_path.is_file() or not kept:
        return 0.05
    step = max(1, int(sum(b - a for a, b in kept) // 300))  # five minutes of it say enough
    parts = [read_wav_segment(project.audio_path, t, t + 1.0)
             for a, b in kept for t in np.arange(a, b, 1.0)[::step]]
    y = np.concatenate(parts) if parts else np.zeros(0, np.float32)
    return min(0.25, max(0.02, audiomix.clip_voice_rms(y[:, None]) * 0.71)) if len(y) else 0.05


class Bleeper:
    """Puts the bleeps over any piece of the source sound (a bleep may start in one block and end in the next)."""

    def __init__(self, ranges: list[tuple[float, float]], mode: str, sound: str, level: float):
        self.mode, self.ranges = mode, (ranges if mode in ("bleep", "mute") else [])
        self.sound, self.level = sound, level
        self.custom = audiomix.load_custom_bleep() if sound == "custom" else None
        self._made: dict[int, tuple[np.ndarray, np.ndarray]] = {}

    def _tone(self, i: int) -> tuple[np.ndarray, np.ndarray]:
        if i not in self._made:
            a, b = self.ranges[i]
            n = max(2, round((b - a) * SR))
            env = np.ones(n, np.float32)
            r = min(round(audiomix.BLEEP_FADE * SR), n // 2)
            cos = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, r))).astype(np.float32)
            env[:r], env[-r:] = cos, cos[::-1]
            tone = np.zeros(n, np.float32) if self.mode == "mute" else \
                audiomix._bleep_tone(n, self.sound, self.custom) * self.level * env
            self._made = {i: (1 - env, tone)}  # (only the last one is kept)
        return self._made[i]

    def apply(self, y: np.ndarray, t0: float) -> np.ndarray:
        t1 = t0 + len(y) / SR
        for i, (a, b) in enumerate(self.ranges):
            if b <= t0 or a >= t1:
                continue
            keep, tone = self._tone(i)
            at = round((a - t0) * SR)
            ia, ib = max(0, at), min(len(y), at + len(keep))
            if ib > ia:
                y[ia:ib] = y[ia:ib] * keep[ia - at: ib - at, None] + tone[ia - at: ib - at, None]
        return y


# ===================================================================== reading + joining


def read(src: Path, start: float, n: int) -> Iterator[np.ndarray]:
    """n samples from source time `start`, in blocks; silence where the source has none."""
    pad = min(n, round(max(0.0, -start) * SR))
    if pad:
        yield np.zeros((pad, 2), np.float32)
        n, start = n - pad, 0.0
    if n <= 0:
        return
    cmd = [require_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{start:.6f}",
           "-t", f"{n / SR + 0.1:.3f}", "-i", str(src), "-vn", "-sn", "-map", "0:a:0?",
           "-af", f"aresample={SR}:async=1:first_pts=0,aformat=channel_layouts=stereo",
           "-f", "f32le", "-c:a", "pcm_f32le", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **procs.no_window())
    procs.track(proc)
    assert proc.stdout is not None
    try:
        left = n
        while left:
            raw = proc.stdout.read(min(left, BLOCK) * 8)
            y = np.frombuffer(raw[: len(raw) // 8 * 8], "<f4").reshape(-1, 2).astype(np.float32, copy=True)
            if not len(y):
                break
            left -= len(y)
            yield y
        while left:
            k = min(left, BLOCK)
            left -= k
            yield np.zeros((k, 2), np.float32)
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()
        procs.untrack(proc)


def _envelope(n: int, at: int, size: int, left: int, right: int, dip_in: int, dip_out: int) -> np.ndarray | None:
    """The gain of samples [at, at + size) of a piece of n samples: crossfade or dip at its two ends."""
    head, tail = left or dip_in, right or dip_out
    if at >= head and at + size <= n - tail:
        return None
    i = np.arange(at, at + size, dtype=np.float32)
    g = np.ones(size, np.float32)
    if head:
        g *= np.sin(np.clip((i + 0.5) / head, 0, 1) * np.pi / 2)
    if tail:
        g *= np.sin(np.clip((n - i - 0.5) / tail, 0, 1) * np.pi / 2)
    return g


def joined(src: Path, plan: dict, bleeper: Bleeper) -> Iterator[np.ndarray]:
    """The whole video's sound, in blocks."""
    fps = Fraction(*plan["fps"])
    h = round(XFADE / 2 * SR)
    segs = plan["segments"]
    carry = np.zeros((0, 2), np.float32)  # the end of the piece before, waiting for the next one
    for k, s in enumerate(segs):
        governor.checkpoint()
        n = sample_of(s["out"] + s["fb"] - s["fa"], fps) - sample_of(s["out"], fps)
        left = h if k and not s["dip_in"] else 0
        right = h if k + 1 < len(segs) and not s["dip_out"] else 0
        size = left + n + right
        t0 = float(s["fa"] / fps) - left / SR
        at = 0
        hold = np.zeros((0, 2), np.float32)
        for y in read(src, t0, size):
            y = bleeper.apply(y, t0 + at / SR)
            g = _envelope(size, at, len(y), 2 * left, 2 * right, round(s["dip_in"] * SR), round(s["dip_out"] * SR))
            if g is not None:
                y *= g[:, None]
            at += len(y)
            if len(carry):  # (the crossfade: both sides are added up)
                m = min(len(carry), len(y))
                y[:m] += carry[:m]
                carry = carry[m:]
            hold = np.concatenate([hold, y]) if len(hold) else y
            keep = 2 * right
            if len(hold) > keep:
                yield hold[: len(hold) - keep]
                hold = hold[len(hold) - keep:]
        carry = hold
    if len(carry):
        yield carry


# ===================================================================== loudness


def _blocks(path: Path, context: int = 0) -> Iterator[tuple[np.ndarray, int, int]]:
    """(samples with `context` more on both sides, first own sample, number of own samples)."""
    total = path.stat().st_size // 8
    with open(path, "rb") as fh:
        for a in range(0, total, BLOCK):
            b = min(total, a + BLOCK)
            x, z = max(0, a - context), min(total, b + context)
            fh.seek(x * 8)
            yield np.frombuffer(fh.read((z - x) * 8), "<f4").reshape(-1, 2), a - x, b - a


def level(raw: Path, dest: Path) -> tuple[float, float]:
    """raw (f32 stereo) -> dest at TARGET_LUFS, peaks under CEILING_DB. Returns (LUFS before, LUFS after)."""
    meter = loudness.Meter()
    for y, i, n in _blocks(raw):
        meter.add(y[i: i + n])
    before = meter.lufs()
    gain = 0.0 if before <= -69 else min(GAIN_MAX_DB, TARGET_LUFS - before)
    after = before
    for _ in range(6):  # the peak limiter takes a little loudness away: add it again
        governor.checkpoint()
        meter = loudness.Meter()
        with open(dest, "wb") as out:
            for y, i, n in _blocks(raw, context=SR // 50):
                z = loudness.limit(y * np.float32(10 ** (gain / 20)), CEILING_DB)[i: i + n].astype("<f4")
                meter.add(z)
                out.write(z.tobytes())
        after = meter.lufs()
        if before <= -69 or abs(after - TARGET_LUFS) < 0.15 or gain >= GAIN_MAX_DB:
            break
        gain = min(GAIN_MAX_DB, gain + TARGET_LUFS - after)
    return before, after


def build(project: Project, plan: dict, folder: Path, on_progress: Callable[[float], None] | None = None) -> dict:
    """<folder>/sound.f32 (48 kHz stereo floats) for this plan. {"path", "lufs", "lufs_before", "bleeps"}."""
    src = project.source_path
    if src is None:
        raise ClipShiftError("The original video of this project is missing.")
    fps = Fraction(*plan["fps"])
    kept = [(float(s["fa"] / fps), float(s["fb"] / fps)) for s in plan["segments"]]
    ranges, mode, sound = bleeps(project, kept)
    beeper = Bleeper(ranges, mode, sound, voice_level(project, kept))
    raw, dest = folder / "sound.raw.f32", folder / "sound.f32"
    want = sample_of(plan["frames"], fps)
    n = 0
    try:
        with open(raw, "wb") as fh:
            for y in joined(Path(src), plan, beeper):
                fh.write(y.astype("<f4").tobytes())
                n += len(y)
                if on_progress:
                    on_progress(0.7 * n / max(1, want))
        if n != want:
            raise ClipShiftError(f"The sound of the long video is {n - want} samples off.")
        before, after = level(raw, dest)
    finally:
        raw.unlink(missing_ok=True)
    if on_progress:
        on_progress(1.0)
    return {"path": dest, "lufs": round(after, 2), "lufs_before": round(before, 2),
            "bleeps": [[round(a, 3), round(b, 3)] for a, b in ranges], "bleep_mode": mode}
