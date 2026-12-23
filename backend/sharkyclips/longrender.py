"""Makes the long video's file (1.2.109) from a finished plan (longedit.finish).

Picture: every kept part is encoded on its own, exactly its number of frames from exactly its first frame, its
clock starting at zero (setpts), then the parts are put behind each other without encoding again. The parts stay
in <project>/cache/long: bringing one cut back encodes only the seconds that are new. Long parts are split at
fixed places of the source (every 30 s), so a share never waits long and a moved edge re-uses the rest.

Sound: longsound.py, made in one go for the whole plan, sample for sample as long as the frames.

The picture keeps the recording's own 16:9 layout (the camera stays where it was); another shape gets bars.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Callable

from . import governor, longsound, procs
from .errors import ClipShiftError, require_tool
from .project import Project
from .render import ENCODERS, Encoder, pick_encoder, run_ffmpeg

VERSION = 1
GRID_S = 30
MAX_H = 1440
BITRATE = 12e6  # what a minute of 1080p60 game takes about (only to ask for enough free space)


class Yielded(Exception):
    """Something more urgent waits: stop here, what is done is kept."""


def folder(project: Project) -> Path:
    return project.cache_dir / "long"


def out_path(project: Project, digest: str) -> Path:
    from .montage import exports_dir

    return exports_dir(project) / f"long_{digest}.mp4"


def frame_size(meta: dict) -> tuple[int, int]:
    """16:9, as tall as the recording (720-1440 lines)."""
    w, h = int(meta.get("width") or 1920), int(meta.get("height") or 1080)
    tall = min(MAX_H, max(720, h if w >= h else 1080))
    return round(tall * 16 / 9 / 2) * 2, tall // 2 * 2


def pieces(plan: dict) -> list[dict]:
    """The plan's parts, split at the source's 30 s marks: [{fa, n, dip_in, dip_out}]."""
    fps = Fraction(*plan["fps"])
    grid = round(GRID_S * fps)
    out = []
    for s in plan["segments"]:
        fa, fb = int(s["fa"]), int(s["fb"])
        marks = [m for m in range((fa // grid + 1) * grid, fb, grid) if m - fa > grid // 4 and fb - m > grid // 4]
        edges = [fa, *marks, fb]
        for a, b in zip(edges, edges[1:], strict=False):
            out.append({"fa": a, "n": b - a, "dip_in": s["dip_in"] if a == fa else 0.0,
                        "dip_out": s["dip_out"] if b == fb else 0.0})
    return out


def _encoder_args(enc: Encoder) -> list[str]:
    if enc.name == "h264_nvenc":
        return ["-preset", "p4", "-tune", "hq", "-rc", "vbr", "-cq", "24", "-b:v", "0", "-maxrate", "24M", "-bufsize", "48M"]
    return list(enc.args)


def _key(project: Project, p: dict, enc: Encoder, size: tuple[int, int], fps: list[int]) -> str:
    st = Path(project.source_path).stat()
    raw = [VERSION, st.st_size, int(st.st_mtime), p["fa"], p["n"], p["dip_in"], p["dip_out"], enc.name,
           _encoder_args(enc), size, fps]
    return hashlib.sha1(json.dumps(raw).encode()).hexdigest()[:20]


def _encode(project: Project, p: dict, enc: Encoder, size: tuple[int, int], plan: dict, dest: Path,
            on_progress: Callable[[float], None] | None) -> str | None:
    """One piece -> dest. Returns ffmpeg's error (None = done)."""
    from .clips import seek_at
    from .game.frames import cuda_decode_available

    meta = project.load_meta()
    fps = Fraction(*plan["fps"])
    rate = f"{fps.numerator}/{fps.denominator}"
    start, dur = float(p["fa"] / fps), float(p["n"] / fps)
    w, h = size
    vf = [f"setpts=PTS-STARTPTS,fps={rate}:start_time=0"]
    if (int(meta.get("width") or 0), int(meta.get("height") or 0)) != size:
        vf.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=bicubic,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
    vf.append("setsar=1,format=yuv420p,tpad=stop=-1:stop_mode=clone")
    if p["dip_in"]:
        vf.append(f"fade=t=in:st=0:d={p['dip_in']:.3f}")
    if p["dip_out"]:
        vf.append(f"fade=t=out:st={max(0.0, dur - p['dip_out']):.3f}:d={p['dip_out']:.3f}")
    tmp = dest.with_name(dest.stem + ".partial.mp4")
    scale = fps.numerator if fps.numerator >= 10000 else fps.numerator * 256
    cmd = [require_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1"]
    if enc.name.endswith("_nvenc") and cuda_decode_available():
        cmd += ["-hwaccel", "cuda"]  # (ffmpeg reads formats the card can't on the CPU by itself)
    cmd += ["-ss", seek_at(start, float(meta.get("fps") or float(fps))), "-t", f"{dur + 1.0:.3f}",
            "-i", str(Path(project.source_path).resolve()), "-an", "-sn", "-map", "0:v:0", "-vf", ",".join(vf),
            "-frames:v", str(p["n"]), "-c:v", enc.name, *_encoder_args(enc), "-bf", "0", "-g", str(round(fps * 2)),
            "-video_track_timescale", str(scale), str(tmp)]
    code, err = run_ffmpeg(cmd, dur, on_progress)
    if code != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        return err.strip()[-400:] or f"ffmpeg ended with {code}"
    tmp.replace(dest)
    return None


def _probe(path: Path) -> dict:
    res = subprocess.run([require_tool("ffprobe"), "-v", "error", "-show_entries",
                          "stream=codec_type,nb_frames,duration,width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, **procs.no_window())
    return json.loads(res.stdout or "{}")


def check(path: Path, plan: dict) -> dict:
    """The finished file holds every frame, and picture and sound are equally long."""
    d = _probe(path)
    v = next((s for s in d.get("streams") or [] if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams") or [] if s.get("codec_type") == "audio"), {})
    frames, vd, ad = int(v.get("nb_frames") or 0), float(v.get("duration") or 0), float(a.get("duration") or 0)
    if frames != plan["frames"] or abs(vd - plan["duration"]) > 0.02 or abs(ad - vd) > 0.06:
        raise ClipShiftError(f"The long video came out wrong ({frames} of {plan['frames']} frames, picture {vd:.2f} s, "
                               f"sound {ad:.2f} s).", "Make it again; if it happens again, send the log.")
    return {"width": int(v["width"]), "height": int(v["height"]), "duration": round(vd, 3)}


def _room(project: Project, seconds: float, new_s: float) -> None:
    need = int((seconds + new_s) * BITRATE / 8 + seconds * longsound.SR * 16 + 500e6)
    free = shutil.disk_usage(project.dir).free
    if free < need:
        raise ClipShiftError(f"Not enough free space for the long video: about {need / 1e9:.1f} GB needed.",
                               "Free some space on this drive, then make the long video again.")


def render(project: Project, plan: dict, digest: str, *, on_progress: Callable[[str, float], None] | None = None,
           should_yield: Callable[[], bool] | None = None) -> dict:
    """The plan as one mp4: {"file", "width", "height", "duration", "lufs", "bleeps", "encoded", "reused", ...}."""
    if not plan["segments"]:
        raise ClipShiftError("Nothing is left in the long video.", "Bring at least one part back.")
    if project.source_path is None or not Path(project.source_path).is_file():
        raise ClipShiftError("The original video of this project is missing.")
    tell = on_progress or (lambda _s, _f: None)
    work = folder(project)
    work.mkdir(parents=True, exist_ok=True)
    size = frame_size(project.load_meta())
    enc = pick_encoder()[0]
    parts = pieces(plan)

    def stop_here() -> None:
        governor.checkpoint()
        if should_yield is not None and should_yield():
            raise Yielded()

    while True:  # (a second round only when the graphics card's encoder gave up: one encoder for the whole file)
        files = [work / f"seg_{_key(project, p, enc, size, plan['fps'])}.mp4" for p in parts]
        todo = [i for i, f in enumerate(files) if not f.is_file()]
        new_s = sum(parts[i]["n"] for i in todo) * plan["fps"][1] / plan["fps"][0]
        _room(project, plan["duration"], new_s)
        done_s, failed = 0.0, None
        for i in todo:
            stop_here()
            dur = parts[i]["n"] * plan["fps"][1] / plan["fps"][0]
            failed = _encode(project, parts[i], enc, size, plan, files[i],
                             lambda s, base=done_s: tell("long_render", 0.85 * (base + s) / max(0.1, new_s)))
            if failed:
                break
            done_s += dur
        if not failed:
            break
        governor.checkpoint()  # (a cancelled job's encoder also "fails")
        if not enc.hardware:
            raise ClipShiftError("The long video could not be made.", failed)
        enc = ENCODERS["libx264"]
    stop_here()
    sound = None
    dest = out_path(project, digest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + ".partial.mp4")
    lst = work / "parts.txt"
    try:
        sound = longsound.build(project, plan, work, lambda f: tell("long_render", 0.85 + 0.1 * f))
        governor.checkpoint()
        lst.write_text("ffconcat version 1.0\n" + "".join(f"file {f.name}\n" for f in files), encoding="utf-8", newline="\n")
        cmd = [require_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
               "-f", "concat", "-i", lst.name, "-f", "f32le", "-ar", str(longsound.SR), "-ac", "2",
               "-i", sound["path"].name, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", str(tmp.resolve())]
        code, err = run_ffmpeg(cmd, plan["duration"], lambda s: tell("long_render", 0.95 + 0.05 * s / plan["duration"]), cwd=work)
        if code != 0:
            raise ClipShiftError("The long video could not be put together.", err.strip()[-400:])
        info = check(tmp, plan)
        tmp.replace(dest)
    finally:
        if sound is not None:
            sound["path"].unlink(missing_ok=True)
        lst.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    keep_only(project, {f.name for f in files})
    return {"file": dest.name, "digest": digest, "size": dest.stat().st_size, "encoder": enc.name, **info,
            "lufs": sound["lufs"], "lufs_before": sound["lufs_before"], "bleeps": sound["bleeps"],
            "bleep_mode": sound["bleep_mode"], "encoded": len(todo), "reused": len(parts) - len(todo)}


def keep_only(project: Project, names: set[str]) -> None:
    """Parts no plan uses any more go (they are copies: the original is untouched)."""
    for f in folder(project).glob("seg_*.mp4"):
        if f.name not in names:
            f.unlink(missing_ok=True)
