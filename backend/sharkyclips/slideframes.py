"""The picture of a video from photos (1.2.117, 1.2.118, see slideshow.py).

  compose()   one photo as a finished frame, upright or wide: cropped or whole over its blurred copy (photovision.seat), a
              light, careful correction of light and color, sharpened a little after the resize
  overlays()  every text on it: "Step 3", the date, before / after, the user's own words, the first text, the logo in the
              corner. It stays away from the apps' own buttons and from faces
  Painter     any frame of the video: two pictures, the slow zoom, the transition, the divider between before and after, the
              texts, the closing card. frontend/src/slideplay.ts draws the same thing in the browser with the same numbers
              (change both together; the golden path compares them)
  render()    the frames go to ffmpeg (NVENC / QSV / AMF / VideoToolbox, else x264 on the CPU). The sound is silent: the
              user picks the music on Instagram or TikTok
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import numpy as np

from . import slideshow as S
from .errors import ClipShiftError, require_tool
from .procs import no_window
from .project import Project, replace_retry

OVER = 1.0667  # the stills are this much bigger than the video: zoomed in they are still sharp
PREVIEW = 3  # render(preview=True): a third of the size and fast, for checks
FADE = 8  # frames a text needs to come and go (short ones: a quarter of their time)
SPRITE = {"w": 360, "h": 640, "cols": 9}  # the logo at the end, all frames on one picture, for the live preview
ZOOM_OUT = 0.22  # "zoom" transition: how much closer the old photo comes while it leaves


# ===================================================================== one photo


def _correct(a: np.ndarray) -> np.ndarray:
    """Light and color, carefully: a flat or dark photo gets a bit more range, a good one stays as it is."""
    luma = (a[::4, ::4, :3] @ np.array([0.299, 0.587, 0.114], np.float32)).ravel()
    if luma.size < 16:
        return a
    lo, mid, hi = (float(v) for v in np.percentile(luma, (0.6, 50, 99.4)))
    if hi - lo < 24:  # a plain surface: nothing to correct
        return a
    mean = a[::4, ::4, :3].reshape(-1, 3).mean(axis=0) + 1.0
    tint = np.clip((mean.mean() / mean) ** 0.22, 0.965, 1.035)  # a yellow lamp, a blue shadow: a little less of it
    black = min(lo, 14.0) * 0.8
    gain = min(1.14, 250.0 / max(1.0, hi - black)) if hi < 250 else 1.0
    gamma = 1.0
    if mid < 84:
        gamma = max(0.82, 1 - (84 - mid) / 260)
    elif mid > 190:
        gamma = min(1.1, 1 + (mid - 190) / 400)
    if black < 1 and gain < 1.01 and gamma == 1.0 and abs(tint - 1).max() < 0.008:
        return a
    x = np.clip((np.arange(256, dtype=np.float32) - black) * gain, 0, 255) / 255
    curve = np.power(x, gamma) * 255
    return _through(a, [curve * t for t in tint])


def _through(a: np.ndarray, curves: list[np.ndarray]) -> np.ndarray:
    import cv2

    lut = np.clip(np.stack(curves, axis=1) + 0.5, 0, 255).astype(np.uint8).reshape(256, 1, 3)
    return cv2.LUT(np.ascontiguousarray(a), lut)


def _warm(a: np.ndarray) -> np.ndarray:
    """Memories: a little sun in it (warmer light, softer shadows)."""
    x = np.arange(256, dtype=np.float32)
    soft = 9 + x * (246 / 255)
    return _through(a, [soft * 1.035, soft * 1.008, soft * 0.945])


def _resize(a: np.ndarray, w: int, h: int) -> np.ndarray:
    import cv2

    ih, iw = a.shape[:2]
    if (iw, ih) == (w, h):
        return a
    small = w < iw
    if small and iw / w > 2.2:
        a = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA)
    else:
        a = cv2.resize(a, (w, h), interpolation=cv2.INTER_LANCZOS4)
    amount = 0.25 if small else 0.55
    soft = cv2.GaussianBlur(a, (0, 0), 1.0 if small else min(2.4, 1.0 * w / iw))
    return cv2.addWeighted(a, 1 + amount, soft, -amount, 0)


def compose(img, seat: dict, w: int, h: int, warm: bool = False) -> np.ndarray:
    """One finished frame (RGB array). Never stretched, never a black bar."""
    out = _compose(img, seat, w, h)
    return _warm(out) if warm else out


def _compose(img, look: dict, w: int, h: int) -> np.ndarray:
    import cv2

    a = np.asarray(img)
    ih, iw = a.shape[:2]
    c, p = look["crop"], look["place"]
    x0, y0, x1, y1 = round(c[0] * iw), round(c[1] * ih), round(c[2] * iw), round(c[3] * ih)
    cut = _correct(np.ascontiguousarray(a[y0:max(y0 + 1, y1), x0:max(x0 + 1, x1)]))
    if look["mode"] == "fill":
        return _resize(cut, w, h)
    # the blurred copy: the middle of the photo, big and dark
    ch, cw = cut.shape[:2]
    s = max(w / cw, h / ch)
    bw, bh = min(cw, max(1, round(w / s))), min(ch, max(1, round(h / s)))
    mid = np.ascontiguousarray(cut[(ch - bh) // 2:(ch - bh) // 2 + bh, (cw - bw) // 2:(cw - bw) // 2 + bw])
    tiny = cv2.resize(mid, (max(9, round(w / 12)), max(9, round(h / 12))), interpolation=cv2.INTER_AREA)
    tiny = cv2.GaussianBlur(tiny, (0, 0), 3.2)
    frame = cv2.GaussianBlur(cv2.resize(tiny, (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), min(w, h) / 110)
    frame = np.clip(frame.astype(np.float32) * 0.5, 0, 255)
    fw, fh = min(w, max(1, round(p[2] * w))), min(h, max(1, round(p[3] * h)))
    x, y = (w - fw) // 2, (h - fh) // 2
    shade = np.zeros((h, w), np.float32)  # a soft shadow lifts the photo off the blurred copy
    pad = max(2, min(w, h) // 90)
    shade[max(0, y - pad // 2):min(h, y + fh + 2 * pad), max(0, x - pad):min(w, x + fw + pad)] = 0.55
    shade = cv2.GaussianBlur(shade, (0, 0), pad * 1.4)
    frame = (frame * (1 - shade[:, :, None]) + 0.5).astype(np.uint8)
    frame[y:y + fh, x:x + fw] = _resize(cut, fw, fh)
    return frame


def _save_jpg(a: np.ndarray, dest: Path, quality: int) -> None:
    from PIL import Image

    tmp = dest.with_name(f"{dest.stem}.{threading.get_ident()}.part.jpg")
    Image.fromarray(a).save(tmp, "JPEG", quality=quality, subsampling=0 if quality > 92 else 2)
    replace_retry(tmp, dest)


def write_small(img, dest: Path) -> None:
    """The thumbnail: the whole photo."""
    small = img.copy()
    small.thumbnail((S.THUMB, S.THUMB))
    _save_jpg(np.asarray(small), dest, 84)


def view_size(shape: str) -> tuple[int, int]:
    w, h = S.size(shape)
    return round(w / 1.5), round(h / 1.5)


def seat_sig(seat: dict, w: int, h: int, warm: bool) -> str:
    return hashlib.sha1(repr((4, seat["crop"], seat["place"], w, h, warm)).encode()).hexdigest()[:8]


def view_file(project: Project, p: dict, seat: dict, shape: str, warm: bool, img=None) -> Path:
    """The photo as the live preview shows it (kept; made when it isn't there yet)."""
    w, h = view_size(shape)
    d = project.cache_dir / "slideshow" / "view"
    dest = d / f"{p['id']}_{seat_sig(seat, w, h, warm)}.jpg"
    if not dest.is_file():
        d.mkdir(parents=True, exist_ok=True)
        _save_jpg(compose(img if img is not None else S.open_image(S.photos_dir(project) / p["file"], 2200), seat, w, h, warm), dest, 88)
    return dest


# ===================================================================== the logo at the end


def _outro_dir(w: int, h: int) -> Path:
    from . import config

    return config.config_dir() / "cache" / "slideshow" / f"outro2_{w}x{h}"


_outro_lock = threading.Lock()


def outro_frames(w: int, h: int) -> list[Path]:
    """The logo's frames in this size: drawn once per computer, then kept."""
    n = int(round(S.OUTRO_S * S.FPS))
    d = _outro_dir(w, h)
    files = [d / f"o{i:03d}.png" for i in range(n)]
    with _outro_lock:
        missing = [i for i in range(n) if not files[i].is_file()]
        if missing:
            d.mkdir(parents=True, exist_ok=True)

            def one(i: int) -> None:
                tmp = d / f"o{i:03d}.part.png"
                S.outro_frame(i / S.FPS, w, h).save(tmp, compress_level=1)
                replace_retry(tmp, files[i])

            one(missing[0])  # the background is drawn once and shared
            with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
                list(pool.map(one, missing[1:]))
    return files


def sprite(shape: str) -> dict:
    return SPRITE if shape == "tall" else {"w": SPRITE["h"], "h": SPRITE["w"], "cols": 5}


def outro_sprite(shape: str = "tall") -> Path:
    """All frames of the logo on one picture (the live preview shows one after the other)."""
    from PIL import Image

    w, h, cols = (sprite(shape)[k] for k in ("w", "h", "cols"))
    dest = _outro_dir(w, h) / "all.jpg"
    if not dest.is_file():
        files = outro_frames(w, h)
        sheet = Image.new("RGB", (w * cols, h * math.ceil(len(files) / cols)))
        for i, f in enumerate(files):
            with Image.open(f) as im:
                sheet.paste(im, (i % cols * w, i // cols * h))
        _save_jpg(np.asarray(sheet), dest, 90)
    return dest


# ===================================================================== the texts


def font_for(lang: str) -> str:
    """The app's font for Latin scripts; scripts it has no letters for use a system font
    (libass shapes Arabic and joins it right to left)."""
    import platform

    system = platform.system()
    if lang == "zh":
        return {"Windows": "Microsoft YaHei", "Darwin": "PingFang SC"}.get(system, "Noto Sans CJK SC")
    if lang == "ja":
        return {"Windows": "Yu Gothic", "Darwin": "Hiragino Sans"}.get(system, "Noto Sans CJK JP")
    if lang == "ar":
        return {"Darwin": "Geeza Pro"}.get(system, "Arial")
    if lang == "ru":
        return {"Windows": "Arial", "Darwin": "Helvetica Neue"}.get(system, "DejaVu Sans")
    return S.FONT_NAME


def geo(shape: str) -> dict:
    """Where texts may be: `side` left and right (they are centred, so both sides keep the wider margin), one at the top
    starts at `top`, one further down ends at `low`."""
    if shape == "wide":
        return {"w": S.H, "h": S.W, "side": 220, "top": S.SAFE_WIDE["top"], "low": S.W - S.SAFE_WIDE["bottom"], "big": 0.86,
                "mark": (48, 48, 200, 130)}
    return {"w": S.W, "h": S.H, "side": S.SAFE["right"], "top": S.SAFE["top"] + 10, "low": S.H - S.SAFE["bottom"] - 20, "big": 1.0,
            "mark": (48, S.SAFE["top"] + 6, 160, 140)}


READ = int(2.2 * S.FPS)  # frames the user's own words stay at least, when nothing else comes
TAG_H = 172  # the sign with "Step 3" and the space under it


LETTERS = 54  # px: no text in the video is smaller (people read it on a phone)


def _px(size: float, lang: str) -> int:
    """The ASS font size whose letters are `size` px high (an ASS size counts the whole line: Archivo's letters are 2/3 of it)."""
    part = {S.FONT_NAME: 0.662, "Arial": 0.895, "Helvetica Neue": 0.86, "DejaVu Sans": 0.86}.get(font_for(lang), 0.76)
    return math.ceil(size / part)


def _units(text: str, lang: str) -> float:
    return len(text) * (1.7 if lang in ("zh", "ja") else 1.0)


def _hook_size(text: str, lang: str, g: dict) -> tuple[int, int]:
    """(font size, lines) of the text at the start."""
    n = _units(text, lang)
    size = int((150 if n <= 14 else 124 if n <= 30 else 98) * g["big"])
    return size, max(1, math.ceil(n * size * 0.42 / (g["w"] - 2 * g["side"])))


def _note_size(text: str, lang: str, g: dict) -> tuple[int, int]:
    """The user's own words on a photo: big, two lines at most as a rule."""
    n = _units(text, lang)
    px = max(LETTERS, (76 if n <= 16 else 68 if n <= 36 else 60) * g["big"])
    return _px(px, lang), max(1, math.ceil(n * px * 0.71 / (g["w"] - 2 * g["side"])))


def _covers(seat: dict, g: dict, y0: float, y1: float) -> float:
    """How much of the people (a face counts fully, a body or a thing a third) a text between y0 and y1 would cover."""
    part = whole = 0.0
    a, b = g["side"] / g["w"], 1 - g["side"] / g["w"]
    for x0, t, x1, u, kind in seat.get("boxes") or []:
        k = 1.0 if kind == "face" else 0.33
        area = max(1e-6, (x1 - x0) * (u - t))
        over = max(0.0, min(x1, b) - max(x0, a)) * max(0.0, min(u, y1 / g["h"]) - max(t, y0 / g["h"]))
        part += k * over / area
        whole += 1.0 if kind == "face" else 0.33
    return part / whole if whole else 0.0


def overlays(data: dict, tl: dict, lang: str, shape: str = "tall", seats: list[dict] | None = None) -> list[dict]:
    """Every text of the video: {"key", "kind", "text", "place", "y", "start", "end", "fade", "side"} (frames).

    kind  tag   the sign: "Step 3", "The work", a date; photos in a row with the same one share it
          side  "Before" / "After", each only on its own side of the divider
          note  the user's own words on a photo (under the sign)
          hook  the text at the start
          mark  the logo of the business in the corner"""
    from . import slidebiz, slidekinds

    live, segs, g = S.active(data), tl["segments"], geo(shape)
    if not segs:
        return []
    seats = seats or S.seats(live, data, shape)
    kind = S.kind_of(data)
    last = tl["outro_at"] or tl["frames"]
    tags = [S.upper(t, lang) for t in slidekinds.tags(data, kind, lang)]
    notes = [S.clean_text(p.get("text")) for p in live]
    out: list[dict] = []

    def span(a: int, b: int) -> dict:
        s, e = segs[a], segs[b]
        return {"start": s["start"] + (tl["xfade"] // 2 if a else 5), "end": min(last, e["start"] + e["len"] + e["tail"] // 3)}

    def place(photos: list[int], tall: float, hook: bool) -> str:
        top = max(_covers(seats[k], g, g["top"], g["top"] + tall) for k in photos)
        low = max(_covers(seats[k], g, g["low"] - tall, g["low"]) for k in photos)
        return "low" if top > 0.08 and low < top * 0.6 and not hook else "top"

    hook = S.hook_of(data)
    first_text = False
    k = 0
    while k < len(segs):
        s = segs[k]
        if s["from"] is not None:
            out += [{"kind": "side", "side": which, "text": tags[ph], "place": "top", "y": 0, "start": 0, "end": s["len"]}
                    for which, ph in (("before", s["from"]), ("after", s["photo"]))]
            first_text = True
            k += 1
            continue
        tag, e = tags[s["photo"]], k
        while tag and e + 1 < len(segs) and segs[e + 1]["from"] is None and tags[segs[e + 1]["photo"]] == tag:
            e += 1
        run = list(range(k, e + 1))
        words = [notes[segs[j]["photo"]] for j in run]
        under = [_note_size(t, lang, g) if t else (0, 0) for t in words]
        tall = (TAG_H if tag else 0) + max(a * 1.2 * b for a, b in under)
        where = place([segs[j]["photo"] for j in run], tall, bool(hook) and k == 0) if tall else "top"
        if tag:
            out.append({"kind": "tag", "text": tag, "place": where, "y": max(a * b for a, b in under) if where == "low" else 0, **span(k, e)})
        out += [{"kind": "note", "text": t, "place": where, "y": TAG_H if tag else 0, **span(j, j)}
                for j, t in zip(run, words, strict=True) if t]
        first_text = first_text or k == 0 and bool(tag or words[0])
        k = e + 1
    own = [o for o in out if o["kind"] == "note"]
    for o, then in zip(own, [*own[1:], None], strict=False):  # many fast photos: the words stay long enough to read them
        o["end"] = max(o["end"], min(o["start"] + READ, last, then["start"] - 1 if then else last))
    if hook:
        size, lines = _hook_size(hook, lang, g)
        tall = size * 1.15 * lines
        p0 = segs[0]["photo"]
        low, top = _covers(seats[p0], g, g["low"] - tall, g["low"]), _covers(seats[p0], g, g["top"], g["top"] + tall)
        out.append({"kind": "hook", "text": hook, "place": "top" if low > 0.08 and top < low * 0.6 and not first_text else "low",
                    "y": 0, "start": 9, "end": min(96, last - 4)})
    if slidebiz.mark_on():
        out.append({"kind": "mark", "text": "", "place": "top", "y": 0, "start": 0, "end": last})
    out = [o for o in out if o["end"] - o["start"] >= 4]
    for o in out:
        o.setdefault("side", None)
        o["fade"] = max(1, min(FADE, (o["end"] - o["start"]) // 4)) if o["kind"] not in ("mark", "side") else 1
        extra = slidebiz.load()["logo"] if o["kind"] == "mark" else slidebiz.mark_on()
        o["key"] = hashlib.sha1(json.dumps([10, o["kind"], o["text"], o["place"], o["y"], o["side"], lang, shape, g, extra]).encode()).hexdigest()[:16]
    return out


WHITE = "&H00FFFFFF,&H00FFFFFF,&H00201008,&H00000000,1,0,0,0,100,100,0,0,1,3,0"
SIGN = "&H00302A0E,&H00302A0E,&H003FD2FF,&H64000000,1,0,0,0,100,100,{gap},0,3,20,0"  # dark letters on a sign-yellow box (Arabic letters join: no gap)


def _ass(styles: list[str], lines: list[str], w: int, h: int) -> str:
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
        "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        *styles, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *lines]) + "\n"


def _event(style: str, text: str, layer: int = 0) -> str:
    return f"Dialogue: {layer},0:00:00.00,0:00:05.00,{style},,0,0,0,,{text}"


def _glow(style: str, text: str, tags: str = "") -> list[str]:
    """White letters with a soft dark glow: readable on any photo."""
    return [_event(style, f"{{{tags}\\bord14\\blur16\\1a&HFF&\\3a&H40&}}{text}"), _event(style, f"{{{tags}\\blur0.8}}{text}", 1)]


def _sign_size(text: str, room: float, lang: str, most: int = 92) -> int:
    return min(most, max(_px(LETTERS, lang), int(room / max(1, len(text) * (1.0 if lang in ("zh", "ja") else 0.62)))))


def _text_ass(o: dict, lang: str, shape: str) -> str:
    from . import slidebiz
    from .clips import _ass_escape

    g, font, text = geo(shape), font_for(lang), _ass_escape(o["text"])
    w, h, side = g["w"], g["h"], g["side"]
    if o["kind"] in ("tag", "side"):
        left = right = side
        room = w - 2 * side - (100 if slidebiz.mark_on() and shape == "tall" else 40)
        y = g["top"] + 20
        if o["kind"] == "side":  # in the middle of its own half
            half = (w - side - 40) // 2 if shape == "tall" else w // 2
            if o["side"] == "before":
                left, right = 40, w - half
            else:
                left, right = half, side if shape == "tall" else 0
            room = w - left - right - 60
            y += 150 if slidebiz.mark_on() else 0
        size = _sign_size(o["text"], room * 1.1, lang, int((108 if o["kind"] == "tag" else 92) * g["big"]))
        sign = SIGN.format(gap=0 if lang == "ar" else 2)
        align, at = (8, y) if o["place"] == "top" else (2, h - g["low"] + 20 + (0 if o["kind"] == "side" else max(LOW_TAG, o["y"] + 30)))
        return _ass([f"Style: T,{font},{size},{sign},{align},{left},{right},{at},-1"], [_event("T", text)], w, h)
    size = (_hook_size if o["kind"] == "hook" else _note_size)(o["text"], lang, g)[0]
    if lang in ("zh", "ja"):  # no spaces to break a line at: every line gets as many signs as fit
        k = max(1, int((w - 2 * side) / (size * 0.8)))
        text = "\\N".join(_ass_escape(o["text"][i:i + k]) for i in range(0, len(o["text"]), k))
    if o["place"] == "top":
        shift = 130 if slidebiz.mark_on() and not o["y"] and shape == "tall" else 0  # not over the logo in the corner
        align, at = 8, g["top"] + (o["y"] or 20) + shift
    else:
        align, at = 2, h - g["low"]
    return _ass([f"Style: T,{font},{size},{WHITE},{align},{side},{side},{at},-1"], _glow("T", text), w, h)


LOW_TAG = 180  # further down the sign is over the user's own words


def _draw_ass(text: str, w: int, h: int, dest: Path) -> None:
    """A see-through picture of the texts (libass writes every script of the app right)."""
    work = Path(tempfile.mkdtemp(prefix="sharkyclips-slidetext-"))
    try:
        (work / "t.ass").write_text(text, encoding="utf-8", newline="\n")
        (work / "fonts").mkdir()
        shutil.copyfile(S.FONT_FILE, work / "fonts" / S.FONT_FILE.name)
        r = subprocess.run([require_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"color=c=black@0.0:s={w}x{h}:d=1:r=1,format=rgba", "-vf", "ass=t.ass:alpha=1:fontsdir=fonts",
                            "-frames:v", "1", "-update", "1", "t.png"], cwd=work, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, **no_window())
        if r.returncode != 0 or not (work / "t.png").is_file():
            raise ClipShiftError("The text couldn't be drawn.", (r.stderr or "").strip()[-300:] or None)
        tmp = dest.with_name(f"{dest.stem}.{threading.get_ident()}.part.png")
        shutil.copyfile(work / "t.png", tmp)
        replace_retry(tmp, dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)  # our own mkdtemp folder


def overlay_png(project: Project, o: dict, lang: str, shape: str = "tall") -> Path:
    """One text (or the logo in the corner) as a see-through picture of the whole frame."""
    d = project.cache_dir / "slideshow" / "texts"
    dest = d / f"{o['key']}.png"
    if dest.is_file():
        return dest
    d.mkdir(parents=True, exist_ok=True)
    w, h = S.size(shape)
    if o["kind"] == "mark":
        from PIL import Image

        from . import slidebiz

        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        x, y, mw, mh = geo(shape)["mark"]
        slidebiz.paste_logo(img, x, y, mw, mh, left=True)
        tmp = d / f"{o['key']}.{threading.get_ident()}.part.png"
        img.save(tmp, compress_level=3)
        replace_retry(tmp, dest)
    else:
        _draw_ass(_text_ass(o, lang, shape), w, h, dest)
    return dest


# ===================================================================== the closing card


def card_key(data: dict, lang: str, shape: str) -> str:
    from . import slidebiz

    live = S.active(data)
    at = live[S.cover_photo(data)]["id"] if live else None
    return hashlib.sha1(repr((2, slidebiz.digest(S.kind_of(data), lang), at, shape, S.size(shape))).encode()).hexdigest()[:14]


def card_file(project: Project, data: dict, lang: str, shape: str = "tall") -> Path:
    """Logo, name, "For information: 05xx ...", over a dark, blurred copy of the best photo."""
    import cv2
    from PIL import Image

    from . import slidebiz
    from .clips import _ass_escape

    d = project.cache_dir / "slideshow"
    dest = d / f"card_{card_key(data, lang, shape)}.jpg"
    if dest.is_file():
        return dest
    d.mkdir(parents=True, exist_ok=True)
    w, h = S.size(shape)
    live = S.active(data)
    img = np.asarray(S.open_image(S.photos_dir(project) / live[S.cover_photo(data)]["file"], 1200))
    ih, iw = img.shape[:2]
    s = max(w / iw, h / ih)
    bw, bh = min(iw, round(w / s)), min(ih, round(h / s))
    mid = np.ascontiguousarray(img[(ih - bh) // 2:(ih - bh) // 2 + bh, (iw - bw) // 2:(iw - bw) // 2 + bw])
    tiny = cv2.GaussianBlur(cv2.resize(mid, (w // 16, h // 16), interpolation=cv2.INTER_AREA), (0, 0), 2.6)
    back = cv2.GaussianBlur(cv2.resize(tiny, (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), min(w, h) / 80).astype(np.float32)
    back = np.clip(back * 0.3 + np.array([6, 14, 22], np.float32), 0, 92).astype(np.uint8)  # dark enough for white letters, always
    base = Image.fromarray(back).convert("RGBA")
    texts, logo = slidebiz.card_lines(S.kind_of(data), lang, w, h)
    if logo:
        slidebiz.paste_logo(base, *logo)
    room = w - 2 * (90 if shape == "tall" else 260)
    most = {"name": 132, "ask": 74, "phone": 132, "foot": 66}
    styles, lines = [], []
    for t in texts:
        latin = t["what"] in ("phone", "foot")
        font = font_for(lang)
        size = _sign_size(t["text"], room * 1.1 - (60 if t["what"] == "phone" else 0), "en" if latin else lang, int(most[t["what"]] * geo(shape)["big"]))
        look = SIGN.format(gap=2) if t["what"] == "phone" else WHITE
        styles.append(f"Style: {t['what']},{font},{size},{look},5,40,40,0,-1")
        at = f"\\pos({t['x']:.0f},{t['y']:.0f})"
        words = _ass_escape(t["text"])
        lines += [_event(t["what"], f"{{{at}}}{words}")] if t["what"] == "phone" else _glow(t["what"], words, at)
    over = d / f"card_{threading.get_ident()}.part.png"
    _draw_ass(_ass(styles, lines, w, h), w, h, over)
    with Image.open(over) as im:
        base.alpha_composite(im.convert("RGBA"))
    over.unlink(missing_ok=True)  # our own part file
    _save_jpg(np.asarray(base.convert("RGB")), dest, 95)
    return dest


# ===================================================================== any frame of the video


def smooth(a: float) -> float:
    a = min(1.0, max(0.0, a))
    return a * a * (3 - 2 * a)


def moment(tl: dict, i: int) -> dict:
    """What frame i shows: {"a": photo, "ap": its zoom progress, "b": the part coming in, "bp", "mix": 0..1, "logo": frame of the end}. "a" and "b" are parts (segments), not photos."""
    segs = tl["segments"]
    k = 0
    while k + 1 < len(segs) and segs[k + 1]["start"] <= i:
        k += 1

    def progress(j: int) -> float:
        s = segs[j]
        return (i - s["start"]) / max(1, s["len"] + s["tail"] - 1)

    out = {"a": k, "ap": progress(k), "b": None, "bp": 0.0, "mix": 0.0, "logo": None}
    x = tl["xfade"]
    if k > 0 and i - segs[k]["start"] < x:
        out = {"a": k - 1, "ap": progress(k - 1), "b": k, "bp": progress(k), "mix": (i - segs[k]["start"] + 1) / (x + 1), "logo": None}
    if tl["outro_at"] is not None and i >= tl["outro_at"]:
        out["logo"] = i - tl["outro_at"]
        out["mix"] = min(1.0, (out["logo"] + 1) / (tl["outro_xfade"] + 1))
        out["b"] = None
    return out


class Painter:
    """Draws the frames. `still(k)` gives the still of photo k (BGR, OVER times the size), `logo` the frames of the end
    (one = the closing card)."""

    def __init__(self, data: dict, tl: dict, w: int, h: int, still: Callable[[int], np.ndarray], texts: list[tuple[dict, Path]],
                 logo: list[Path], seats: list[dict]):
        self.tl, self.w, self.h, self.still = tl, w, h, still
        self.ends = [_read(logo[0])] if len(logo) == 1 else []
        if self.ends and self.ends[0].shape[1] != w:
            import cv2

            self.ends = [cv2.resize(self.ends[0], (w, h), interpolation=cv2.INTER_AREA)]
        self.logo = logo
        self.kind = S.look_of(data)["style"]
        self.zoom = [s["zoom"] for s in seats]
        self.texts = [(o, *self._text(p)) for o, p in texts]

    def _text(self, path: Path) -> tuple[int, int, np.ndarray, np.ndarray]:
        """The part of the picture that has letters: x, y, colour (premultiplied), what stays of the photo."""
        import cv2
        from PIL import Image

        with Image.open(path) as im:
            a = np.asarray(im.convert("RGBA")).astype(np.float32)
        if a.shape[1] != self.w:
            a[:, :, :3] *= a[:, :, 3:] / 255
            a = cv2.resize(a, (self.w, self.h), interpolation=cv2.INTER_AREA)
        else:
            a[:, :, :3] *= a[:, :, 3:] / 255
        ys, xs = np.where(a[:, :, 3] > 0.5)
        if not len(ys):
            return 0, 0, np.zeros((1, 1, 3), np.float32), np.zeros((1, 1, 1), np.float32)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        a = a[y0:y1, x0:x1]
        return int(x0), int(y0), a[:, :, 2::-1].copy(), a[:, :, 3:] / 255

    def photo(self, k: int, p: float, extra: float = 1.0, still: bool = False) -> np.ndarray:
        import cv2

        im = self.still(k)
        m = self.zoom[k]
        z = 1.0 if still else S.zoom_at(k, p, m["z"])
        s = self.w / im.shape[1]
        # still -> frame: to the frame's size, the slow zoom around its point, the transition's zoom around the middle
        fx, fy = m["fx"] * self.w, m["fy"] * self.h
        sc = s * z * extra
        tx = (fx - z * fx) * extra + (1 - extra) * self.w / 2
        ty = (fy - z * fy) * extra + (1 - extra) * self.h / 2
        # pixel centres: +0.5 before, -0.5 after
        mat = np.array([[sc, 0, 0.5 * sc + tx - 0.5], [0, sc, 0.5 * sc + ty - 0.5]], np.float64)
        return cv2.warpAffine(im, mat, (self.w, self.h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

    def part(self, j: int, p: float, extra: float = 1.0) -> np.ndarray:
        """Part j of the video: a photo, or before and after with the divider between them."""
        import cv2

        s = self.tl["segments"][j]
        if s["from"] is None:
            return self.photo(s["photo"], p, extra)
        out, after = self.photo(s["from"], 0.0, extra, still=True), self.photo(s["photo"], 0.0, extra, still=True)
        x = self.divider(s, p)
        cut = min(self.w, max(0, int(round(x))))
        out[:, cut:] = after[:, cut:]
        k = min(self.w, self.h) / 1080
        if 0 < x < self.w:
            cv2.rectangle(out, (int(round(x - 4 * k)), 0), (int(round(x + 4 * k)), self.h), (255, 255, 255), -1)
            y, f = self.h * 0.52, 16  # sub-pixel places: no shaking

            def at(dx: float, dy: float) -> list[int]:
                return [int(round((x + dx * k) * f)), int(round((y + dy * k) * f))]

            cv2.circle(out, at(0, 0), int(round(50 * k * f)), (255, 255, 255), -1, cv2.LINE_AA, 4)
            for d in (-1, 1):
                tri = np.array([at(d * 34, 0), at(d * 12, -17), at(d * 12, 17)], np.int32)
                cv2.fillPoly(out, [tri], (48, 42, 14), cv2.LINE_AA, 4)
        return out

    def divider(self, s: dict, p: float) -> float:
        """Before is left of it, after right of it."""
        return self.w * (1 - S.reveal(p * (s["len"] + s["tail"] - 1) / max(1, s["len"])))

    def frame(self, i: int) -> np.ndarray:
        import cv2

        m = moment(self.tl, i)
        s = smooth(m["mix"])
        if m["logo"] is not None:
            logo = self.ends[0] if self.ends else _read(self.logo[m["logo"]])
            out = logo if s >= 1 else cv2.addWeighted(self.part(m["a"], m["ap"]), 1 - s, logo, s, 0)
        elif m["b"] is None:
            out = self.part(m["a"], m["ap"])
        elif self.kind == "slide":
            dx = int(round(s * self.w))
            a, b = self.part(m["a"], m["ap"]), self.part(m["b"], m["bp"])
            out = np.concatenate([a[:, dx:], b[:, :dx]], axis=1)
        elif self.kind == "dip":
            out = self.part(m["a"], m["ap"]) if m["mix"] < 0.5 else self.part(m["b"], m["bp"])
            out = cv2.convertScaleAbs(out, alpha=abs(1 - 2 * s))
        else:
            extra = 1 + ZOOM_OUT * s if self.kind == "zoom" else 1.0
            out = cv2.addWeighted(self.part(m["a"], m["ap"], extra), 1 - s, self.part(m["b"], m["bp"]), s, 0)
        for o, x, y, col, alpha in self.texts:
            if o["start"] <= i < o["end"]:
                v = min(1.0, (i - o["start"] + 1) / o["fade"], (o["end"] - i) / o["fade"])
                if not out.flags.writeable or self.ends and out is self.ends[0]:
                    out = out.copy()
                h, w = col.shape[:2]
                a, b = 0, w
                if o["side"]:  # only on its own side of the divider
                    seg = self.tl["segments"][0]
                    cut = int(round(self.divider(seg, i / max(1, seg["len"] + seg["tail"] - 1)))) - x
                    a, b = (0, min(w, cut)) if o["side"] == "before" else (max(0, cut), w)
                    if b <= a:
                        continue
                part = out[y:y + h, x + a:x + b]
                part[:] = np.clip(part * (1 - alpha[:, a:b] * v) + col[:, a:b] * v + 0.5, 0, 255).astype(np.uint8)
        return out


def _read(path: Path) -> np.ndarray:
    """An image as BGR (OpenCV can't open a path with Turkish letters on Windows)."""
    import cv2

    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ClipShiftError(f"{path.name} can't be read.")
    return img


# ===================================================================== the video


def fingerprint(data: dict, lang: str, shape: str = "tall", w: int | None = None) -> str:
    """Changes whenever the finished video would look different."""
    tl = S.timeline_of(data)
    live = S.active(data)
    look = S.look_of(data)
    seats = S.seats(live, data, shape)
    end = card_key(data, lang, shape) if tl["end"] == "card" else tl["end"]
    parts = [4, w or S.size(shape)[0], shape, tl["frames"], tl["segments"], look["style"], look["warm"], end, lang,
             [(o["key"], o["start"], o["end"]) for o in overlays(data, tl, lang, shape, seats)],
             [(p["id"], p["file"], s["crop"], s["place"], s["zoom"]) for p, s in zip(live, seats, strict=True)]]
    return hashlib.sha1(repr(parts).encode()).hexdigest()[:12]


# Better quality than the clip preset: photos are full of fine detail (faces, leaves, hair).
QUALITY = {
    "h264_nvenc": ("-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "19", "-b:v", "0",
                   "-maxrate", "20M", "-bufsize", "40M", "-spatial-aq", "1", "-profile:v", "high"),
    "h264_videotoolbox": ("-b:v", "14M", "-allow_sw", "0", "-profile:v", "high"),
    "h264_qsv": ("-preset", "medium", "-global_quality", "20", "-profile:v", "high"),
    "h264_amf": ("-quality", "balanced", "-rc", "cqp", "-qp_i", "20", "-qp_p", "20", "-profile:v", "high"),
    "libx264": ("-preset", "veryfast", "-crf", "19", "-profile:v", "high"),
}


def _encoder_args(enc, preview: bool) -> tuple[str, ...]:
    if preview:
        return ("-c:v", "libx264", "-preset", "ultrafast", "-crf", "24")
    args = QUALITY.get(enc.name, enc.args)
    if enc.name == "libx264":
        from . import perf

        if perf.light():  # a slow CPU: the faster preset (a bit bigger file, same look)
            args = ("-preset", "superfast", "-crf", "20", "-profile:v", "high")
    return ("-c:v", enc.name, *args)


def _still(project: Project, p: dict, seat: dict, w: int, h: int, warm: bool) -> Path:
    """The photo as a finished picture in this size (kept: an order or a length change needs no new one)."""
    d = project.cache_dir / "slideshow"
    dest = d / f"{p['id']}_{seat_sig(seat, w, h, warm)}.jpg"
    if not dest.is_file():
        src = S.photos_dir(project) / p["file"]
        if not src.is_file():
            raise ClipShiftError("A photo of this video is missing.", "Remove it and add it again.")
        d.mkdir(parents=True, exist_ok=True)
        _save_jpg(compose(S.open_image(src, 3000), seat, w, h, warm), dest, 96)
    return dest


def _run(cmd: list[str], painter: Painter, frames: int, on_frame: Callable[[int], None]) -> tuple[int, str]:
    """The frames into ffmpeg's stdin, drawn a few ahead on several threads. Cancel and a pause (a game starts) work
    like in render.run_ffmpeg: ffmpeg is tracked, so a paused ffmpeg stops taking frames."""
    from . import governor, procs
    from .render import CPU_ENCODERS, _drop_partial, _stop_if_cancelled

    if any(e in cmd for e in CPU_ENCODERS):
        cmd = [*cmd[:-1], "-threads", str(governor.cpu_threads()), cmd[-1]]
    _stop_if_cancelled(cmd)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **no_window())
    procs.track(proc)
    err: list[bytes] = []
    reader = threading.Thread(target=lambda: err.append(proc.stderr.read() if proc.stderr else b""), daemon=True)
    reader.start()
    workers = max(2, min(8, governor.cpu_threads()))
    pool = ThreadPoolExecutor(workers)
    try:
        ahead: deque = deque()
        nxt = 0
        for i in range(frames):
            while nxt < frames and len(ahead) < workers * 2:
                ahead.append(pool.submit(painter.frame, nxt))
                nxt += 1
            if i % 15 == 0:
                _stop_if_cancelled(cmd)
            f = ahead.popleft().result()
            try:
                proc.stdin.write(f if f.flags.c_contiguous else np.ascontiguousarray(f))
            except OSError:  # ffmpeg is gone: its message says why
                break
            on_frame(i + 1)
        with_close = proc.stdin
        try:
            with_close.close()
        except OSError:
            pass
        code = proc.wait()
    except BaseException:
        proc.kill()
        proc.wait()
        _drop_partial(cmd)
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        procs.untrack(proc)
        reader.join(5)
    _stop_if_cancelled(cmd)
    return code, b"".join(err).decode("utf-8", "replace")


def render(project: Project, dest: Path, *, shape: str = "tall", preview: bool = False,
           on_progress: Callable[[str, float], None] | None = None, encoder=None) -> dict:
    """Make the video. preview: a third of the size, on the CPU (the same picture, for checks)."""
    from .render import ENCODERS, pick_encoder

    data = S.complete(project)
    if not S.active(data):
        raise ClipShiftError("Add at least one photo.", code="no_photos")
    lang = S.language_of(project, data)
    w, h = S.size(shape)
    if preview:
        w, h = w // PREVIEW, h // PREVIEW
    tl = S.timeline_of(data)
    look = S.look_of(data)

    def stage(frac: float) -> None:
        if on_progress:
            on_progress("slideshow_rendering", min(1.0, max(0.0, frac)))

    t0 = time.time()
    stage(0.0)
    folder = project.cache_dir / "slideshow"
    folder.mkdir(parents=True, exist_ok=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    mark = fingerprint(data, lang, shape, w)
    live = S.active(data)
    seats = S.seats(live, data, shape)
    sw, sh = round(w * OVER / 2) * 2, round(h * OVER / 2) * 2
    done = 0
    cpu = max(2, min(8, (os.cpu_count() or 4) // 2))
    with ThreadPoolExecutor(cpu) as pool:
        stills = []
        for f in [pool.submit(_still, project, p, seat, sw, sh, look["warm"]) for p, seat in zip(live, seats, strict=True)]:
            stills.append(f.result())
            done += 1
            stage(0.12 * done / len(live))
        over = overlays(data, tl, lang, shape, seats)
        texts = list(zip(over, pool.map(lambda o: overlay_png(project, o, lang, shape), over), strict=True))
    logo = [card_file(project, data, lang, shape)] if tl["end"] == "card" else outro_frames(w, h) if tl["end"] else []
    kept_stills: dict[int, np.ndarray] = {}  # the last few, newest last
    guard = threading.Lock()

    def still(k: int) -> np.ndarray:
        with guard:
            im = kept_stills.pop(k, None)
            if im is None:
                im = _read(stills[k])
            kept_stills[k] = im
            while len(kept_stills) > 7:
                del kept_stills[next(iter(kept_stills))]
            return im

    painter = Painter(data, tl, w, h, still, texts, logo, seats)
    ff = require_tool("ffmpeg")
    tmp = dest.with_name(dest.stem + ".partial" + dest.suffix)
    total = tl["frames"] / S.FPS

    def build(enc) -> list[str]:
        return [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
                "-r", str(S.FPS), "-i", "pipe:0", "-f", "lavfi", "-t", f"{total - 0.03:.3f}", "-i",
                "anullsrc=channel_layout=stereo:sample_rate=48000", "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "96k", "-vf",
                "scale=out_color_matrix=bt709:out_range=tv:flags=bicubic+accurate_rnd,format=yuv420p,setsar=1",
                *_encoder_args(enc, preview), "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-g", str(S.FPS * 2), "-movflags", "+faststart",
                str(tmp)]

    enc = ENCODERS["libx264"] if preview else (encoder or pick_encoder()[0])
    on = lambda i: stage(0.12 + 0.86 * i / tl["frames"]) if i % 6 == 0 else None  # noqa: E731
    code, err = _run(build(enc), painter, tl["frames"], on)
    if code != 0 and enc.hardware:
        from .ui import console

        console.print(f"[yellow]{enc.label} failed for the slideshow, using the CPU: {err.strip()[-200:]}[/]")
        enc = ENCODERS["libx264"]
        code, err = _run(build(enc), painter, tl["frames"], on)
    if code != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)  # our own half-written file
        raise ClipShiftError("The video couldn't be made.", (err or "").strip()[-400:] or None)
    replace_retry(tmp, dest)
    stage(1.0)
    return {"file": dest.name, "path": str(dest), "duration": round(total, 3), "width": w, "height": h, "shape": shape,
            "photos": len(live), "encoder": enc.label, "seconds": round(time.time() - t0, 1),
            "size_bytes": dest.stat().st_size, "fingerprint": mark}


def wide_cover(project: Project, data: dict) -> Path | None:
    """The small picture YouTube shows for the wide video: the cover photo."""
    live = S.active(data)
    if not live:
        return None
    k = S.cover_photo(data)
    seat = S.seats(live, data, "wide")[k]
    a = compose(S.open_image(S.photos_dir(project) / live[k]["file"], 2200), seat, 1280, 720, S.look_of(data)["warm"])
    dest = project.cache_dir / "thumbnails" / f"{S.CIDS['wide']}.jpg"
    dest.parent.mkdir(parents=True, exist_ok=True)
    _save_jpg(a, dest, 90)
    return dest
