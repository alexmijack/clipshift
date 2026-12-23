"""1.2.68: every video is checked against the platform's short-video rules right before it goes
out (automatic upload and "Upload manually"), and fixed when it doesn't fit:

  shape     9:16 (YouTube: exactly 1080x1920), square pixels, no rotation flag; anything else is scaled into
            9:16 with bars (never stretched)
  length    YouTube Shorts <= 180 s to the frame, TikTok <= 600 s, Instagram Reels <= 900 s, >= 3 s
            (a clip a little too long is cut at the limit; much too long ones are refused, the
            publish check already leaves that platform out with the reason)
  codec     H.264 video (yuv420p, <= 60 fps) + AAC audio, MP4 with the index at the front
  size      under the platform's file limit

check() only reads (ffprobe); ensure() returns a file that fits: the same file when it already
does, else a fixed copy, checked again, in <project>/cache/shortsfix (made again only when the clip changes).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .errors import ClipShiftError, require_tool
from .procs import no_window
from .project import partial_path

RATIO = 9 / 16
RATIO_TOL = 0.02
RATIO_TOL_YT = 0.002  # a Short is exactly 9:16
OUT_W, OUT_H = 1080, 1920
MIN_S = 3.0  # the platforms' own shortest (the format check before a post)
# 1.2.85: the shortest clip you can CUT or TRIM yourself (manual clip, the trim timeline): a Short of
# under 5 s is never worth posting. With clip_max_s() the one place for the editor's limits.
CLIP_MIN_S = 5.0
CUT_SLACK_S = 20.0  # up to this much over the limit is cut; more is refused
RULES = {
    "youtube": {"max_s": 180.0, "max_bytes": 256 * 1024**3, "name": "YouTube Shorts"},
    "tiktok": {"max_s": 600.0, "max_bytes": 4 * 1024**3, "name": "TikTok"},
    "reels": {"max_s": 900.0, "max_bytes": 1024**3, "name": "Instagram Reels"},
    "facebook": {"max_s": 1200.0, "max_bytes": 1024**3, "name": "Facebook"},
}
OK_VIDEO = ("h264",)
OK_AUDIO = ("aac",)
OK_PIX = ("yuv420p", "yuvj420p")


# 1.2.82 (phase 11): THE one place for the platforms' length limits. Every path that makes or changes a
# clip (the automatic cut, the post-roll, the trim timeline, a clip made by hand, the one-tap nudges, the
# AI's boundary shift, the render itself) is capped by clip_max_s(): a clip always fits every platform.
def clip_max_s(platforms=None) -> float:
    """The longest a clip may be: the shortest limit of the given platforms (default: all of them)."""
    names = [p for p in (platforms or RULES) if p in RULES] or list(RULES)
    return min(float(RULES[p]["max_s"]) for p in names)


def clip_limits() -> dict:
    """What the UI shows: {"max_s", "min_s", "by": {platform: max_s}, "limited_by": platform}."""
    cap = clip_max_s()
    return {"max_s": cap, "min_s": CLIP_MIN_S, "by": {p: float(r["max_s"]) for p, r in RULES.items()},
            "limited_by": next(p for p, r in RULES.items() if float(r["max_s"]) == cap)}


def check_range(start, end, duration: float | None = None) -> tuple[float, float]:
    """1.2.85: THE server check of a range the user cut or trimmed (manual clip, the trim timeline;
    the UI stops at the same limits, but is never trusted). Returns (start, end) rounded to 0.01 s
    and inside the video; raises with a clear reason (code too_short / too_long / video_too_short /
    bad_range) for anything else. The ends are checked with a tiny tolerance so that 5.0 s and
    180.0 s pass while 4.9 s and 180.1 s are refused."""
    import math

    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError) as exc:
        raise ClipShiftError("Pick the start and the end of your clip first.", code="bad_range") from exc
    if not (math.isfinite(start) and math.isfinite(end)):
        raise ClipShiftError("Pick the start and the end of your clip first.", code="bad_range")
    if end < start:
        start, end = end, start
    dur = float(duration or 0)
    if dur and dur + 1e-6 < CLIP_MIN_S:
        raise ClipShiftError(f"This video is only {dur:.1f} seconds long. A clip needs at least {CLIP_MIN_S:g} seconds.",
                               "Use a longer video.", code="video_too_short")
    if dur:
        start, end = max(0.0, start), min(dur, end)
    else:
        start = max(0.0, start)
    start, end = round(start, 2), round(end, 2)
    if end - start < CLIP_MIN_S - 0.005:
        raise ClipShiftError(f"A clip needs at least {CLIP_MIN_S:g} seconds.",
                               "Set the start and the end further apart.", code="too_short")
    cap = clip_max_s()
    if end - start > cap + 0.005:
        name = RULES[clip_limits()["limited_by"]]["name"]
        raise ClipShiftError(f"A clip can be at most {fmt_len(cap)} long ({name}).",
                               "Move the start or the end in.", code="too_long")
    return start, end


def fmt_len(seconds: float) -> str:
    """180 -> "3 minutes", 90 -> "90 seconds" (for messages)."""
    s = int(round(seconds))
    return f"{s // 60} minutes" if s >= 120 and s % 60 == 0 else f"{s} seconds"


def cap_range(start: float, end: float, platforms=None) -> tuple[float, float]:
    """(start, end) with end pulled in so the clip never runs past the limit."""
    start, end = float(start), float(end)
    cap = clip_max_s(platforms)
    if end - start > cap:
        end = start + cap
    return start, end


def probe(path: Path) -> dict:
    """What the platforms look at: size, pixel shape (SAR), rotation flag, exact length, codecs, container.
    1.2.108: "duration" is the LONGEST of the file's own length and its picture / sound tracks (a clip of
    180.02 s used to count as 180), "shown" is the picture as a player shows it (SAR and rotation applied)."""
    from fractions import Fraction

    ffprobe = require_tool("ffprobe", "ffmpeg")
    p = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", **no_window())
    if p.returncode != 0:
        raise ClipShiftError(f"ffprobe could not read '{path.name}': {p.stderr.strip()[:200]}",
                               "Is the file a valid video file?")
    data = json.loads(p.stdout or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    def num(v) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    def ratio(v) -> float:
        try:
            return float(Fraction(str(v).replace(":", "/")))
        except (ValueError, ZeroDivisionError):
            return 0.0

    fmt = data.get("format") or {}
    v = video or {}
    rot = 0
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            rot = int(round(num(sd["rotation"]))) % 360
    if not rot and (v.get("tags") or {}).get("rotate"):
        rot = int(num(v["tags"]["rotate"])) % 360
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    sar = ratio(v.get("sample_aspect_ratio")) or 1.0  # 0:1 / missing = not said: square
    shown = (w * sar, float(h))
    if rot in (90, 270):
        shown = (shown[1], shown[0])
    return {"duration": round(max(num(fmt.get("duration")), num(v.get("duration")), num((audio or {}).get("duration"))), 4)
            or None, "width": w or None, "height": h or None, "sar": round(sar, 5), "rotation": rot,
            "shown": [round(shown[0], 2), round(shown[1], 2)],
            "fps": round(ratio(v.get("avg_frame_rate")) or ratio(v.get("r_frame_rate")), 3) or None,
            "video_codec": v.get("codec_name"), "audio_codec": (audio or {}).get("codec_name"),
            "has_video": video is not None, "has_audio": audio is not None, "pix_fmt": v.get("pix_fmt"),
            "container": fmt.get("format_name"), "size": path.stat().st_size}


def check(path: Path, platform: str, info: dict | None = None) -> dict:
    """{"ok", "problems": [codes], "fixable", "info"}. Codes: no_video, not_vertical, not_square (pixel shape),
    rotated, not_1080 (YouTube: exactly 1080x1920), too_long, too_short, video_codec, audio_codec, pix_fmt,
    container, fps, too_big."""
    rule = RULES.get(platform) or RULES["youtube"]
    info = info or probe(path)
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    dur = float(info.get("duration") or 0)
    probs = []
    if not info.get("has_video") or not w or not h:
        return {"ok": False, "problems": ["no_video"], "fixable": False, "info": info}
    sar, rot = float(info.get("sar") or 1.0), int(info.get("rotation") or 0)
    if rot:
        probs.append("rotated")
    if abs(sar - 1.0) > 0.001:
        probs.append("not_square")
    if abs(w / h - RATIO) > (RATIO_TOL_YT if platform == "youtube" else RATIO_TOL):
        probs.append("not_vertical")
    elif platform == "youtube" and (w, h) != (OUT_W, OUT_H):
        probs.append("not_1080")
    # YouTube: never a frame over 3:00 (a longer video is a normal video there)
    if dur > rule["max_s"] + (0.0005 if platform == "youtube" else 0.05):
        probs.append("too_long")
    if dur < MIN_S:
        probs.append("too_short")
    if (info.get("video_codec") or "") not in OK_VIDEO:
        probs.append("video_codec")
    elif info.get("pix_fmt") and info["pix_fmt"] not in OK_PIX:
        probs.append("pix_fmt")
    if info.get("has_audio") and (info.get("audio_codec") or "") not in OK_AUDIO:
        probs.append("audio_codec")
    if info.get("container") and "mp4" not in str(info["container"]).split(","):
        probs.append("container")
    if (info.get("fps") or 0) > 60.5:
        probs.append("fps")
    if info.get("size", 0) > rule["max_bytes"]:
        probs.append("too_big")
    fixable = "too_short" not in probs and not ("too_long" in probs and dur > rule["max_s"] + CUT_SLACK_S)
    return {"ok": not probs, "problems": probs, "fixable": fixable, "info": info}


def _fixed_path(path: Path, platform: str, folder: Path) -> Path:
    st = path.stat()
    return folder / f"{path.stem[:60]}-{platform}-{st.st_size}-{int(st.st_mtime)}.v2.mp4"


def _filters(info: dict, problems: list[str]) -> str:
    """Into 1080x1920 with square pixels. ffmpeg applies a rotation flag itself while it decodes. A frame that
    has exactly 9:16 pixels and only a wrong pixel-shape flag keeps its picture (ClipShift' own frames are
    square); any other shape is shown as a player would show it, with bars, never stretched."""
    w, h = int(info["width"]), int(info["height"])
    sar = float(info.get("sar") or 1.0)
    if int(info.get("rotation") or 0) in (90, 270):
        w, h, sar = h, w, 1.0 / sar
    out = []
    if abs(sar - 1.0) > 0.001 and abs(w / h - RATIO) > RATIO_TOL:
        out.append("scale=trunc(iw*sar/2)*2:ih")
    out += ["setsar=1", f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease:flags=lanczos",
            f"pad={OUT_W}:{OUT_H}:(ow-iw)/2:(oh-ih)/2:color=black", "setsar=1"]
    if "fps" in problems:
        out.append("fps=60")
    return ",".join([*out, "format=yuv420p"])


def ensure(path: Path, platform: str, folder: Path, on_progress=None) -> tuple[Path, list[str]]:
    """(file that fits the platform, what was fixed). Raises ClipShiftError with the reason when it can't be
    made to fit: such a file is never sent (1.2.108: an unreadable one used to go out as it was)."""
    rule = RULES.get(platform) or RULES["youtube"]
    try:
        res = check(path, platform)
    except ClipShiftError as exc:
        raise ClipShiftError(f"This video file can't be read, so it was not shared to {rule['name']}.",
                               "Make the clip again, then share it.", code="bad_file") from exc
    if res["ok"]:
        return path, []
    if not res["fixable"]:
        dur = float(res["info"].get("duration") or 0)
        if "no_video" in res["problems"]:
            raise ClipShiftError("This file has no video picture.", "Make the clip again, then share it.",
                                   code="bad_file")
        if "too_short" in res["problems"]:
            raise ClipShiftError(f"This clip is too short for {rule['name']} (at least {int(MIN_S)} s).",
                                   "Make the clip a little longer, then share it again.")
        raise ClipShiftError(f"This clip is too long for {rule['name']} ({int(dur)} s, at most {int(rule['max_s'])} s).",
                               "Trim the clip, or leave this platform out for it.")
    out = _fixed_path(path, platform, folder)
    if out.is_file() and _fits(out, platform):
        return out, res["problems"]
    folder.mkdir(parents=True, exist_ok=True)
    tmp = partial_path(out)
    ffmpeg = require_tool("ffmpeg", "ffmpeg")
    # the picture is fine: keep it as it is; if the copy doesn't fit to the frame, encode it after all
    copy_first = set(res["problems"]) <= {"audio_codec", "too_long", "container"}
    err = ""
    for copy in ([True, False] if copy_first else [False]):
        cmd = [ffmpeg, "-y", "-v", "error", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?"]
        if "too_long" in res["problems"]:
            cmd += ["-t", f"{rule['max_s'] - 0.1:.2f}"]
        cmd += ["-c:v", "copy"] if copy else ["-vf", _filters(res["info"], res["problems"]), "-c:v", "libx264",
                                               "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(tmp)]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **no_window())
        if p.returncode == 0 and tmp.is_file() and _fits(tmp, platform):
            tmp.replace(out)
            if on_progress:
                on_progress(1.0)
            return out, res["problems"]
        err = (p.stderr or "").strip()[:200] or "the fixed file still doesn't fit"
    tmp.unlink(missing_ok=True)
    raise ClipShiftError(f"Couldn't fix the video for {rule['name']}: {err}", "Make the clip again, then share it.")


SHRINK_MIN_BPS = 4_000_000  # below this a 1080p picture gets visibly worse: not sent smaller
SHRINK_MAX_BPS = 20_000_000


def shrink(path: Path, max_bytes: int, folder: Path, on_progress=None, check=None) -> Path | None:
    """1.2.119: the same video small enough for a service's file limit, with no loss the eye sees: quality 18, and a
    bitrate as high as the limit allows (a 3-minute clip under 300 MB still gets about 12 Mbit/s). The file itself when
    it already fits, None when it could only fit by looking worse. Kept, so a retry doesn't make it again."""
    st = path.stat()
    if st.st_size <= max_bytes:
        return path
    info = probe(path)
    dur = float(info.get("duration") or 0)
    rate = int(min(SHRINK_MAX_BPS, max_bytes * 8 * 0.94 / max(1.0, dur) - 192_000))
    if not dur or rate < SHRINK_MIN_BPS:
        return None
    out = folder / f"{path.stem[:60]}-small{max_bytes // 1_000_000}-{st.st_size}-{int(st.st_mtime)}.mp4"
    if out.is_file() and out.stat().st_size <= max_bytes:
        return out
    folder.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".partial.mp4")
    ffmpeg = require_tool("ffmpeg", "ffmpeg")
    for r in (rate, int(rate * 0.85)):
        cmd = [ffmpeg, "-y", "-v", "error", "-progress", "pipe:1", "-nostats", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-maxrate", str(r), "-bufsize", str(r * 2),
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(tmp)]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                             errors="replace", **no_window())
        try:
            for line in p.stdout or []:
                if check:
                    check()
                if on_progress and line.startswith("out_time_us=") and line[12:].strip().isdigit():
                    on_progress(min(1.0, int(line[12:]) / 1e6 / dur))
            p.wait()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        if p.returncode == 0 and tmp.is_file() and tmp.stat().st_size <= max_bytes:
            tmp.replace(out)
            return out
    tmp.unlink(missing_ok=True)
    return None


def _fits(path: Path, platform: str) -> bool:
    """The fixed file is checked like any other one."""
    try:
        return bool(check(path, platform)["ok"])
    except ClipShiftError:
        return False
