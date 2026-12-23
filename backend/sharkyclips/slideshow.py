"""Video from photos (1.2.72, rebuilt in 1.2.117, for small businesses in 1.2.118): 1-100 photos -> one upright 1080x1920
MP4 for Shorts / Reels / TikTok, a wide 1920x1080 one for YouTube and Facebook, or both.
Made for somebody who can take photos with the phone and nothing more: pick photos, watch, share.

A slideshow is a small project of kind "slideshow" (workspace/<id>/):

  meta.json        title, kind "slideshow", duration of the last video
  slideshow.json   the photos (order, date, text, what is in them), the kind of video, length, style, shape, texts
  history.json     Undo / Redo (what the user could have changed, newest last)
  photos/          the photos as they are used (<pid>.<ext>) and a thumbnail (<pid>.thumb.jpg); a removed photo stays
                   (Undo), the whole project goes to the trash
  clips/           the finished MP4s: c01 the upright one, c02 the wide one (the normal Share flow posts them)
  highlights.json  those clips as candidates (title / description / hashtags)

The kind (slidekinds.py) decides about labels, pace and style by itself. Time: the whole video has ONE length (15-60 s by
itself, the user may change it), never longer than the strictest platform allows (shortsfmt.clip_max_s). The end is the
closing card of the user's business (slidebiz.py), else the animated logo. Everything is counted in frames (timeline()),
and the browser's live preview (frontend/src/slideplay.ts) uses the same numbers.

The picture (slideframes.py): photovision.py finds faces, people and things; the photo covers at least about two thirds of
the frame and nobody is cut. The words (slidewords.py): a free local model looks at the photos. The video has no sound:
the user picks the music on Instagram or TikTok while posting.
"""

from __future__ import annotations

import contextlib
import hashlib
import math
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import numpy as np

from . import config, shortsfmt
from .errors import ClipShiftError
from .project import Project, read_json, replace_retry, slugify, write_json_atomic

W, H, FPS = 1080, 1920, 30
SHAPES = ("tall", "wide")  # 9:16 for phones, 16:9 for computers and TVs
FORMATS = ("tall", "wide", "both")
MIN_PHOTOS, MAX_PHOTOS = 1, 100
SHORTEST_S = 5.0
AIM_S = (15.0, 60.0)  # by itself a video is this long (a few photos: at most MOST_PER_PHOTO_S each)
MOST_PER_PHOTO_S = 4.0
MIN_PER_PHOTO_S = 0.5  # shorter and nobody sees the photo
MANY = 30  # more photos than this: all of them fast, or the best BEST?
BEST = 20
TRANSITIONS = ("crossfade", "slide", "zoom", "dip")
XFADE_S = 0.6
OUTRO_S = 1.5
CARD_S = 3.0  # the closing card of the business
OUTRO_XFADE_S = 0.4
TEXT_MAX = 60
HOOK_MAX = 60
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif"}
MAX_PHOTO_BYTES = 200 * 1024 * 1024
MAX_PIXELS = 120_000_000  # Pillow refuses twice as much: a 200 MP phone photo opens, a "decompression bomb" doesn't
WORK_SIDE = 4096  # bigger photos are kept in this size (a 1080 x 1920 video never shows more)
WORK_PIXELS = 24_000_000
THUMB = 480
LOW_SCALE = 1.8  # a photo blown up more than this looks soft: a friendly note
BLOW_UP_MAX = 3.0  # and never more than this: a tiny photo stays smaller, over its blurred copy
CID = "c01"
CIDS = {"tall": "c01", "wide": "c02"}
FILES = {"tall": "slideshow.mp4", "wide": "slideshow-wide.mp4"}
ID_PREFIX = "slideshow_"  # the UI routes these ids to the slideshow editor (router.ts)
VERSION = 3
HISTORY_MAX = 60

# Shorts / Reels / TikTok cover these parts of a 1080 x 1920 video with their own buttons, the
# caption and the title: the text stays inside (left, top, right, bottom margins). A wide one: YouTube's bar below.
SAFE = {"left": 70, "top": 250, "right": 170, "bottom": 520}
SAFE_WIDE = {"left": 80, "top": 60, "right": 80, "bottom": 120}

FONT_FILE = Path(__file__).resolve().parent / "assets" / "fonts" / "ArchivoSC-ExtraBold.ttf"
FONT_NAME = "Archivo SC"  # Archivo (the UI font, OFL) as a static ExtraBold TTF: libass can't read WOFF2

# Logo colours and geometry: the same shapes as installer/make_icons.py (test_slideshow checks it).
# 1.2.115: the ClipShift "CS" monogram on an indigo -> violet -> pink gradient tile.
NAVY = "#0A1020"
MARK_A = "#6366F1"
MARK_B = "#A855F7"
MARK_C = "#EC4899"
MARK_INK = "#FFFFFF"
WHITE = MARK_INK
TILE_INSET = 2.0
TILE_R = 15.0
EDGE_W = 1.6
CS_C = (
    "M19.76 44.94Q15.71 44.94 12.89 43.53Q10.06 42.13 8.6 39.25Q7.15 36.37 7.15 31.96Q7.15 25.48 10.4"
    "1 22.25Q13.67 19.03 19.76 19.03Q23.14 19.03 25.77 20.17Q28.39 21.32 29.87 23.6Q31.34 25.88 31.34"
    " 29.27H24.97Q24.97 27.66 24.33 26.52Q23.69 25.37 22.54 24.75Q21.4 24.13 19.76 24.13Q17.71 24.13 "
    "16.4 24.97Q15.09 25.8 14.47 27.37Q13.85 28.94 13.85 31.16V32.8Q13.85 35.02 14.47 36.61Q15.09 38."
    "2 16.38 39.02Q17.68 39.84 19.72 39.84Q21.47 39.84 22.69 39.25Q23.91 38.67 24.55 37.52Q25.19 36.3"
    "7 25.19 34.77H31.34Q31.34 38.16 29.9 40.42Q28.47 42.68 25.86 43.81Q23.25 44.94 19.76 44.94Z"
)
CS_S = (
    "M46.03 44.94Q43.66 44.94 41.58 44.52Q39.51 44.1 37.92 43.15Q36.34 42.2 35.43 40.66Q34.51 39.11 3"
    "4.51 36.85Q34.51 36.7 34.51 36.52Q34.51 36.34 34.55 36.23H40.86Q40.86 36.34 40.84 36.5Q40.82 36."
    "66 40.82 36.77Q40.82 37.94 41.42 38.65Q42.02 39.36 43.12 39.67Q44.21 39.98 45.67 39.98Q46.47 39."
    "98 47.16 39.91Q47.85 39.84 48.4 39.65Q48.95 39.47 49.37 39.2Q49.78 38.92 49.98 38.54Q50.19 38.16"
    " 50.19 37.65Q50.19 36.81 49.55 36.26Q48.91 35.72 47.83 35.35Q46.76 34.99 45.41 34.66Q44.06 34.33"
    " 42.6 33.97Q41.15 33.6 39.8 33.06Q38.45 32.51 37.38 31.67Q36.3 30.83 35.66 29.58Q35.02 28.32 35."
    "02 26.53Q35.02 24.57 35.86 23.13Q36.7 21.69 38.18 20.78Q39.65 19.86 41.58 19.45Q43.52 19.03 45.7"
    " 19.03Q47.85 19.03 49.73 19.46Q51.61 19.9 53.06 20.83Q54.52 21.76 55.34 23.16Q56.16 24.57 56.2 2"
    "6.53V26.97H49.93V26.72Q49.93 25.88 49.47 25.24Q49.02 24.6 48.11 24.22Q47.2 23.84 45.85 23.84Q44."
    "5 23.84 43.57 24.09Q42.64 24.35 42.15 24.82Q41.66 25.29 41.66 25.95Q41.66 26.75 42.3 27.26Q42.93"
    " 27.77 44.03 28.14Q45.12 28.5 46.47 28.81Q47.82 29.12 49.26 29.47Q50.7 29.81 52.04 30.34Q53.39 3"
    "0.87 54.49 31.69Q55.58 32.51 56.22 33.71Q56.85 34.92 56.85 36.63Q56.85 39.62 55.45 41.44Q54.05 4"
    "3.26 51.59 44.1Q49.13 44.94 46.03 44.94Z"
)

LANGS = ("en", "tr", "es", "pt", "de", "fr", "hu", "pl", "ru", "ar", "zh", "ja")
NO_CAPS = ("ar", "zh", "ja")


# ===================================================================== settings + photos


def is_slideshow(project: Project) -> bool:
    try:
        return project.load_meta().get("kind") == "slideshow"
    except Exception:  # noqa: BLE001
        return False


def path_of(project: Project) -> Path:
    return project.dir / "slideshow.json"


def photos_dir(project: Project) -> Path:
    return project.dir / "photos"


def defaults() -> dict:
    return {"version": VERSION, "photos": [], "order_mode": "date", "kind": None, "pair": [None, None], "format": "tall", "length": None,
            "transition": None, "outro": True, "hook": True, "hook_text": None, "subject": "", "language": None,
            "cover": None, "step": "edit", "words": None, "guess": None, "pick": 0, "own": {}, "asked": [], "many": None}


def kind_of(data: dict) -> str:
    """The kind the user picked, else the one that fits."""
    from . import slidekinds

    return data["kind"] if data.get("kind") in slidekinds.KINDS else slidekinds.guess(data)


def look_of(data: dict) -> dict:
    """Pace, style, zoom and colours of this kind; the user's own style wins."""
    from . import slidekinds

    out = dict(slidekinds.LOOKS[kind_of(data)])
    if data.get("transition") in TRANSITIONS:
        out["style"] = data["transition"]
    return out


def shapes(data: dict) -> tuple[str, ...]:
    """The videos that are made: upright, wide, or both."""
    return SHAPES if data.get("format") == "both" else ("wide",) if data.get("format") == "wide" else ("tall",)


def size(shape: str) -> tuple[int, int]:
    return (H, W) if shape == "wide" else (W, H)


def pair_of(data: dict) -> tuple[int, int]:
    """The places of "before" and "after": the photos the user picked, else the first and the last one."""
    ids = [p["id"] for p in active(data)]
    a, b = (list(data.get("pair") or []) + [None, None])[:2]
    i = ids.index(a) if a in ids else 0
    j = ids.index(b) if b in ids else len(ids) - 1
    if i == j:
        i, j = (0, j) if j else (i, len(ids) - 1)
    return i, j


def end_of(data: dict) -> str | None:
    """How the video ends: "card" (the business), "logo" (SharkyClips) or nothing."""
    from . import slidebiz

    return "card" if slidebiz.card_on() else "logo" if data.get("outro") else None


def end_s(end: str | None) -> float:
    return CARD_S if end == "card" else OUTRO_S if end else 0.0


def max_length() -> float:
    """The strictest platform's limit (YouTube Shorts, 3 minutes): a slideshow always fits everywhere."""
    return float(shortsfmt.clip_max_s())


def min_length(n: int, end: str | None) -> float:
    return min(max_length(), max(SHORTEST_S, math.ceil(n * MIN_PER_PHOTO_S + end_s(end))))


def auto_length(n: int, kind: str, end: str | None) -> float:
    """15 to 60 seconds, as this kind needs it; three photos are not stretched to 15."""
    from . import slidekinds

    per = slidekinds.LOOKS[kind]["per"]
    s = n * per + max(0.0, end_s(end) - OUTRO_S) + (5.0 if kind == "beforeafter" and n > 1 else 0.0)
    s = max(s, min(AIM_S[0], n * MOST_PER_PHOTO_S))
    return float(round(min(AIM_S[1], max_length(), max(SHORTEST_S, s))))


def clean_length(v, n: int, end: str | None) -> float | None:
    """The user's length inside the limits (half seconds); None = by itself."""
    try:
        s = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(s):
        return None
    return round(min(max_length(), max(min_length(n, end), s)) * 2) / 2


def length_of(data: dict) -> float:
    n, end = len(active(data)), end_of(data)
    own = clean_length(data.get("length"), n, end) if data.get("length") is not None else None
    return own if own is not None else max(auto_length(n, kind_of(data), end), min_length(n, end))


def clean_text(v, limit: int = TEXT_MAX) -> str:
    text = re.sub(r"[\x00-\x1f\x7f{}\\]", " ", str(v or ""))  # no ASS override / line codes
    return " ".join(text.split())[:limit]


def load(project: Project) -> dict:
    p = path_of(project)
    raw = read_json(p) if p.is_file() else {}
    data = {**defaults(), **raw}
    data["photos"] = [x for x in data.get("photos") or [] if isinstance(x, dict) and x.get("id")]
    if raw and int(raw.get("version") or 1) < 2:  # made before 1.2.117: it keeps its length, gets no new text by itself
        old = float(raw.get("seconds") or 3.0)
        data["length"] = old * len(active(data)) + (OUTRO_S if data.get("outro") else 0.0)
        data["hook"] = False
        data.pop("seconds", None)
    if raw and int(raw.get("version") or 1) < 3:  # made before 1.2.118: the kind it was, no music any more
        data["kind"] = "beforeafter" if raw.get("labels") and len(active(data)) > 1 else "memory"
        data["many"] = "all"
        for k in ("labels", "music", "song"):
            data.pop(k, None)
    data["version"] = VERSION
    if data.get("transition") not in TRANSITIONS:
        data["transition"] = None
    if data.get("format") not in FORMATS:
        data["format"] = "tall"
    if not isinstance(data.get("own"), dict):
        data["own"] = {}
    return data


def save(project: Project, data: dict) -> dict:
    write_json_atomic(path_of(project), data)
    return data


_locks: dict[str, threading.RLock] = {}
_locks_lock = threading.Lock()


def lock(project: Project) -> threading.RLock:
    """Several photos arrive at once: one after the other may change the slideshow's file."""
    with _locks_lock:
        return _locks.setdefault(project.id, threading.RLock())


# ===================================================================== undo / redo

UNDO_KEYS = ("order_mode", "kind", "pair", "format", "length", "transition", "outro", "hook", "hook_text", "subject", "cover", "many")


def _shot(data: dict) -> dict:
    return {**{k: data.get(k) for k in UNDO_KEYS},
            "photos": [[p["id"], bool(p.get("removed")), p.get("text") or "", bool(p.get("whole"))] for p in data["photos"]]}


def _put_back(data: dict, shot: dict) -> None:
    by = {p["id"]: p for p in data["photos"]}
    for k in UNDO_KEYS:
        if k in shot:
            data[k] = shot[k]
    out = []
    for pid, removed, text, *more in shot.get("photos") or []:
        p = by.pop(pid, None)
        if p is None:
            continue
        p["text"] = text
        p["whole"] = bool(more and more[0])
        if removed:
            p.setdefault("removed", _now())
        else:
            p.pop("removed", None)
        out.append(p)
    for p in by.values():  # added after that moment
        p.setdefault("removed", _now())
        out.append(p)
    data["photos"] = out


def _history_path(project: Project) -> Path:
    return project.dir / "history.json"


def history(project: Project) -> dict:
    p = _history_path(project)
    h = read_json(p) if p.is_file() else {}
    return {"undo": list(h.get("undo") or []), "redo": list(h.get("redo") or [])}


@contextlib.contextmanager
def edit(project: Project, tag: str | None = None) -> Iterator[dict]:
    """Change the slideshow: loaded, changed in the block, saved, and one step for Undo. The same `tag` as the step
    before (the photos of one drop, the letters of one text) is the same step."""
    with lock(project):
        data = load(project)
        before = _shot(data)
        yield data
        save(project, data)
        if _shot(data) != before:
            h = history(project)
            last = h["undo"][-1] if h["undo"] else None
            if not (tag and last and last.get("tag") == tag and not h["redo"]):
                h["undo"] = (h["undo"] + [{**before, "tag": tag}])[-HISTORY_MAX:]
            h["redo"] = []
            write_json_atomic(_history_path(project), h)


def step_back(project: Project, redo: bool = False) -> bool:
    """Undo (or Redo) one step. False = there is nothing more."""
    a, b = ("redo", "undo") if redo else ("undo", "redo")
    with lock(project):
        h = history(project)
        if not h[a]:
            return False
        data = load(project)
        now = _shot(data)
        _put_back(data, h[a].pop())
        h[b].append({**now, "tag": None})
        save(project, data)
        write_json_atomic(_history_path(project), h)
    return True


def active(data: dict) -> list[dict]:
    """The photos in the video, in order (removed ones are kept for Undo, but not shown)."""
    return [p for p in data["photos"] if not p.get("removed")]


def sort_key(p: dict) -> tuple:
    """Photo date first (EXIF, else the file's date); photos without a date keep the upload order."""
    return (0, p["taken_at"], p.get("seq", 0)) if p.get("taken_at") else (1, "", p.get("seq", 0))


def by_date(photos: list[dict]) -> list[dict]:
    return sorted(photos, key=sort_key)


def apply_order(data: dict, order: list[str]) -> dict:
    """A drag-and-drop order (photo ids). Unknown ids are ignored, missing ones keep their place
    at the end, so a stale browser can't lose a photo."""
    pos = {pid: i for i, pid in enumerate(order)}
    live = active(data)
    known = [p for p in live if p["id"] in pos]
    rest = [p for p in live if p["id"] not in pos]
    known.sort(key=lambda p: pos[p["id"]])
    data["photos"] = known + rest + [p for p in data["photos"] if p.get("removed")]
    data["order_mode"] = "manual"
    return data


def sort_by_date(data: dict) -> dict:
    live = by_date(active(data))
    data["photos"] = live + [p for p in data["photos"] if p.get("removed")]
    data["order_mode"] = "date"
    return data


def upper(text: str, lang: str) -> str:
    if lang in NO_CAPS:
        return text
    if lang == "tr":
        text = text.replace("i", "İ").replace("ı", "I")
    return text.upper()


_seats: dict[str, dict] = {}


def seats(live: list[dict], data: dict, shape: str) -> list[dict]:
    """How every photo sits in the frame of this shape (photovision.seat). "Before" and "after" of the same shape get the
    same cut, so that the divider moves over one place, not over two."""
    from . import photovision as V

    def mean(a: dict, b: dict, key: str) -> list[float] | None:
        return [(x + y) / 2 for x, y in zip(a.get(key) or [], b.get(key) or [], strict=False)] or None

    zoom, (fw, fh) = look_of(data)["zoom"], size(shape)
    two = pair_of(data) if kind_of(data) == "beforeafter" and len(live) > 1 else ()
    out = []
    for k, p in enumerate(live):
        look, whole = p.get("look") or {}, bool(p.get("whole"))
        mate = live[two[1 - two.index(k)]] if k in two else None
        if mate and abs(p["width"] / p["height"] / (mate["width"] / mate["height"]) - 1) < 0.04:
            other = mate.get("look") or {}
            look = {"raw": [*(look.get("raw") or []), *(other.get("raw") or [])], "cols": mean(look, other, "cols"), "rows": mean(look, other, "rows")}
            whole = whole or bool(mate.get("whole"))
        key = repr((p["width"], p["height"], look.get("raw"), look.get("cols"), look.get("rows"), fw, fh, whole, zoom))
        seat = _seats.get(key)
        if seat is None:
            if len(_seats) > 2000:
                _seats.clear()
            seat = _seats[key] = V.seat(look, p["width"], p["height"], fw, fh, whole=whole, zoom=zoom)
        out.append(seat)
    return out


def hook_of(data: dict) -> str:
    """The short text at the start: the user's own, else the one written from the photos. "" = none."""
    if not data.get("hook"):
        return ""
    own, kept, written = data.get("hook_text"), data.get("hook_kept") or {}, (data.get("words") or {}).get("hook")
    if own is not None:
        return clean_text(own, HOOK_MAX)
    if kept.get("for") == hook_key(data):
        return clean_text(kept.get("text"), HOOK_MAX)
    return clean_text(written or kept.get("text"), HOOK_MAX)


def hook_key(data: dict) -> str:
    return f"{set_digest(data)}|{data.get('language') or ''}|{clean_text(data.get('subject'), 60)}"


def keep_hook(project: Project) -> None:
    """The video is being made: its first text stays as it is now (nothing written yet: no text). Texts that are written
    later change the titles, never a video that is ready. Other photos, another subject: a new text."""
    with lock(project):
        data = load(project)
        if data.get("hook") and data.get("hook_text") is None:
            data["hook_kept"] = {"for": hook_key(data), "text": hook_of(data)}
            save(project, data)


# ===================================================================== timing


def timeline(n: int, total: float, end: str | None, *, xfade: float = XFADE_S, pair: tuple[int, int] | None = None) -> dict:
    """Where every photo is in the video, in frames. Part k starts at `start` (its transition begins there) and stays for
    `len` frames + the next transition `tail`, while the next one comes in. Usually part k is photo k. With `pair`
    (before, after) the first part is both of them with a divider that moves ("photo" = after, "from" = before), then the
    other photos run by, and "after" is the last part once more."""
    frames = int(round(total * FPS))
    logo = int(round(end_s(end) * FPS))
    pics = frames - logo
    parts: list[tuple[int, int | None, float]]  # photo, from, frames
    if pair and n > 1:
        a, b = pair
        rest = [k for k in range(n) if k not in (a, b)]
        first = min(4.4 * FPS, pics * 0.38) if rest else pics * 0.62
        last = min(2.6 * FPS, pics * 0.24) if rest else pics - first
        mid = (pics - first - last) / len(rest) if rest else 0.0
        parts = [(b, a, first), *((k, None, mid) for k in rest), (b, None, last)]
    else:
        parts = [(k, None, pics / n) for k in range(n)]
    starts, at = [0], 0.0
    for p in parts:
        at += p[2]
        starts.append(int(round(at)))
    if parts:
        starts[-1] = pics
    x = int(round(min(xfade * FPS, min(p[2] for p in parts) / 3))) if parts else 0
    ox = int(OUTRO_XFADE_S * FPS) if end else 0
    segs = [{"photo": p[0], "from": p[1], "start": starts[k], "len": starts[k + 1] - starts[k], "tail": ox if k == len(parts) - 1 else x}
            for k, p in enumerate(parts)]
    return {"fps": FPS, "frames": frames, "total": round(frames / FPS, 3), "per_photo": round(pics / n / FPS, 2) if n else 0.0,
            "xfade": x, "segments": segs, "end": end, "outro_at": pics if end else None, "outro_frames": logo, "outro_xfade": ox}


def timeline_of(data: dict) -> dict:
    n = len(active(data))
    return timeline(n, length_of(data), end_of(data), xfade=look_of(data)["xfade"],
                    pair=pair_of(data) if kind_of(data) == "beforeafter" and n > 1 else None)


def reveal(p: float) -> float:
    """How much of "after" the divider shows at progress p (0..1) of the first part: it opens, goes back a little, opens all."""
    def go(a: float, b: float, x: float, y: float) -> float:
        q = min(1.0, max(0.0, (p - a) / (b - a)))
        return x + (y - x) * q * q * (3 - 2 * q)

    if p < 0.46:
        return go(0.2, 0.46, 0.0, 0.62)
    if p < 0.64:
        return go(0.46, 0.64, 0.62, 0.4)
    return go(0.64, 0.86, 0.4, 1.0)


def zoom_at(k: int, p: float, z: float) -> float:
    """The slow zoom of photo k at progress p (0..1): even photos come closer, odd ones move away."""
    p = min(1.0, max(0.0, p))
    return 1.0 + (z - 1.0) * (p if k % 2 == 0 else 1.0 - p)


# ===================================================================== photos


_HEIF: dict[str, bool] = {}


def _heif() -> bool:
    """HEIC / HEIF (iPhone photos), registered once. pi-heif = pillow-heif's decode-only build
    (LGPL libheif + libde265, no GPL x265 encoder in the installer); pillow-heif works the same.
    The decoder applies the HEIC's own rotation and resets the EXIF flag (never turned twice)."""
    if "ok" not in _HEIF:
        _HEIF["ok"] = False
        for name in ("pi_heif", "pillow_heif"):
            try:
                mod = __import__(name)
                mod.register_heif_opener()
                _HEIF["ok"] = True
                break
            except Exception:  # noqa: BLE001 - not installed yet: HEIC can't be read, everything else can
                continue
    return _HEIF["ok"]


def open_image(path: Path, max_side: int | None = None):
    """The photo the right way up (EXIF orientation), RGB, at most max_side on its long side."""
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    if not _heif() and path.suffix.lower() in (".heic", ".heif"):
        raise ClipShiftError("HEIC photos need an extra part that isn't installed yet.",
                               "Update ClipShift (it installs it), or save the photo as JPG.", code="photo_bad")
    try:
        img = Image.open(path)
        if max_side and img.format == "JPEG":
            img.draft("RGB", (max_side, max_side))  # decode big JPEGs at a smaller size: fast, little memory
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
            base = Image.new("RGB", img.size, (255, 255, 255))  # transparent PNG: on white
            img = img.convert("RGBA")
            base.paste(img, (0, 0), img)
            img = base
        else:
            img = img.convert("RGB")
    except Image.DecompressionBombError:
        raise ClipShiftError("This photo is too big to open.", "Use a photo under 200 megapixels.",
                               code="photo_big") from None
    except Exception as exc:  # noqa: BLE001
        raise ClipShiftError("This photo can't be opened.", f"Use JPG, PNG, HEIC, WebP or AVIF ({exc}).",
                               code="photo_bad") from None
    if max_side and max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return img


def _exif_date(img) -> str | None:
    try:
        exif = img.getexif()
        raw = exif.get_ifd(0x8769).get(36867) or exif.get_ifd(0x8769).get(36868) or exif.get(306)
    except Exception:  # noqa: BLE001
        return None
    if not raw:
        return None
    m = re.match(r"(\d{4})[:-](\d{2})[:-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})", str(raw).strip("\x00 "))
    if not m or m.group(1) == "0000":
        return None
    try:
        return datetime(*map(int, m.groups())).isoformat()
    except ValueError:
        return None


def inspect(path: Path) -> dict:
    """Size (the right way up), orientation and the date it was taken. Only the file's head is read."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    _heif()
    try:
        with Image.open(path) as img:
            w, h = img.size
            date = _exif_date(img)
            try:
                orient = int(img.getexif().get(274) or 1)
            except Exception:  # noqa: BLE001
                orient = 1
    except Image.DecompressionBombError:
        raise ClipShiftError("This photo is too big to open.", "Use a photo under 200 megapixels.",
                               code="photo_big") from None
    except Exception:  # noqa: BLE001
        raise ClipShiftError("This file isn't a photo ClipShift can read.", "Use JPG, PNG, HEIC, WebP or AVIF.",
                               code="photo_bad") from None
    if orient in (5, 6, 7, 8):
        w, h = h, w
    return {"width": w, "height": h, "orientation": orient, "exif_date": date}


# phones and WhatsApp write the day into the file's name: WhatsApp takes every other date out of a photo
_NAMED = re.compile(r"(?<!\d)(20[0-3]\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)"
                    r"(?:\D{1,9}([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d)(?!\d))?")


def name_date(name: str) -> str | None:
    """"IMG-20260915-WA0007.jpg", "20260915_101112.jpg", "WhatsApp Image 2026-09-15 at 10.11.12.jpeg" -> when it was taken."""
    m = _NAMED.search(Path(name).stem)
    if not m:
        return None
    try:
        t = datetime(*(int(x) if x else 0 for x in m.groups()))
    except ValueError:
        return None
    return t.isoformat() if t.date() <= datetime.now().date() else None


_big = threading.Semaphore(1)  # one very big photo in memory at a time


def check_name(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix not in EXTS:
        raise ClipShiftError(f"'{suffix or name}' isn't a supported photo type.", "Use JPG, PNG, HEIC, WebP or AVIF.",
                               code="photo_type")
    return suffix


def new_part(project: Project, name: str) -> Path:
    """Where an upload is written while it comes in."""
    suffix = check_name(name)
    d = photos_dir(project)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{uuid.uuid4().hex[:10]}.part{suffix}"


def _digest(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha1").hexdigest()[:20]


def _room_for(data: dict, digest: str, twice: bool) -> None:
    live = active(data)
    if not twice and any(p.get("digest") == digest for p in live):
        raise ClipShiftError("This photo is already in the video.", code="photo_twice")
    if len(live) >= MAX_PHOTOS:
        raise ClipShiftError(f"A video has at most {MAX_PHOTOS} photos.", "Remove a photo first.", code="photo_full")


def add_photo(project: Project, name: str, source: bytes | Path, modified_ms: float | None = None, *,
              batch: str | None = None, twice: bool = False) -> dict:
    """Store one photo (bytes, or the .part file an upload wrote) and put it into the order. A photo that is already in
    raises code "photo_twice" unless `twice`; one too many raises "photo_full"."""
    from . import photovision, slideframes

    suffix = check_name(name)
    if isinstance(source, Path):
        part = source
    else:
        part = new_part(project, name)
        part.write_bytes(source)
    pid = uuid.uuid4().hex[:10]
    d = photos_dir(project)
    made: list[Path] = []
    try:
        size = part.stat().st_size
        if not size:
            raise ClipShiftError("This photo file is empty.", code="photo_bad")
        if size > MAX_PHOTO_BYTES:
            raise ClipShiftError("This photo is too big.", "Use a photo under 200 MB.", code="photo_big")
        digest = _digest(part)
        _room_for(load(project), digest, twice)
        info = inspect(part)
        pixels = info["width"] * info["height"]
        rewrite = suffix in (".heic", ".heif", ".avif") or pixels > WORK_PIXELS or max(info["width"], info["height"]) > 6000
        with _big if pixels > WORK_PIXELS else contextlib.nullcontext():
            img = open_image(part, WORK_SIDE if rewrite else 2600)
        dest = d / (f"{pid}.jpg" if rewrite or suffix == ".jpeg" else f"{pid}{suffix}")
        askew = photovision.tilt(np.asarray(img))
        if askew:  # held askew: stored straight
            img, rewrite, dest = photovision.straighten(img, askew), True, d / f"{pid}.jpg"
        made = [dest, d / f"{pid}.thumb.jpg"]
        if rewrite:
            small = d / f"{pid}.part.jpg"
            made.append(small)
            img.save(small, "JPEG", quality=95, subsampling=0)
            replace_retry(small, dest)
            info.update(width=img.width, height=img.height)
        else:
            replace_retry(part, dest)
        look = photovision.look(img)
        slideframes.write_small(img, made[1])
        taken, how = info["exif_date"], "exif"
        if not taken and name_date(name):
            taken, how = name_date(name), "name"
        if not taken and modified_ms:
            try:
                taken = datetime.fromtimestamp(float(modified_ms) / 1000.0).replace(microsecond=0).isoformat()
                how = "file"
            except (OverflowError, OSError, ValueError):
                taken = None
        with edit(project, f"add:{batch}" if batch else None) as data:
            _room_for(data, digest, twice)
            seq = max([p.get("seq", 0) for p in data["photos"]] or [0]) + 1
            photo = {"id": pid, "file": dest.name, "name": Path(name).name[:120], "width": info["width"],
                     "height": info["height"], "taken_at": taken, "date_source": how if taken else None, "seq": seq,
                     "text": "", "whole": False, "added_at": _now(), "digest": digest, "look": look}
            data["photos"].append(photo)
            if data.get("order_mode") == "date":
                sort_by_date(data)
            shape, warm = shapes(data)[0], look_of(data)["warm"]
            seat = seats(active(data), data, shape)[next(i for i, p in enumerate(active(data)) if p["id"] == pid)]
        with contextlib.suppress(OSError, ClipShiftError):  # the picture of the live preview, at once
            slideframes.view_file(project, photo, seat, shape, warm, img)
        return photo
    except BaseException:
        for p in made:  # only what this upload wrote itself
            p.unlink(missing_ok=True)
        raise
    finally:
        part.unlink(missing_ok=True)


def complete(project: Project) -> dict:
    """The slideshow with everything the screen needs: photos of one made by an older version are looked at once more."""
    from . import photovision, slideframes

    data = load(project)
    d = photos_dir(project)

    def done(p: dict) -> bool:
        return bool((p.get("look") or {}).get("v") == photovision.LOOK and p.get("digest") and p.get("width"))

    if all(done(p) for p in data["photos"]):
        return data
    with lock(project):
        data = load(project)
        for p in data["photos"]:
            if done(p):
                continue
            try:
                img = open_image(d / p["file"], 2600)
                slideframes.write_small(img, d / f"{p['id']}.thumb.jpg")
                p.update(look=photovision.look(img), digest=p.get("digest") or _digest(d / p["file"]),
                         width=p.get("width") or img.width, height=p.get("height") or img.height)
            except (ClipShiftError, OSError):
                p.setdefault("removed", _now())  # its file is gone: never a hole in the video
                p.update(look={"v": photovision.LOOK}, digest=p.get("digest") or p["id"],
                         width=p.get("width") or 1, height=p.get("height") or 1)
        save(project, data)
    return data


def remove_photo(project: Project, pid: str, removed: bool = True) -> dict:
    """Take a photo out of the video (kept in the folder, so Undo brings it back)."""
    with edit(project) as data:
        for p in data["photos"]:
            if p["id"] == pid:
                if not removed and p.get("removed") and len(active(data)) >= MAX_PHOTOS:
                    raise ClipShiftError(f"A video has at most {MAX_PHOTOS} photos.", code="photo_full")
                if removed:
                    p["removed"] = _now()
                else:
                    p.pop("removed", None)
                break
        else:
            raise ClipShiftError("This photo isn't in the slideshow.")
        if not removed and data.get("order_mode") == "date":
            sort_by_date(data)
    return data


# ===================================================================== the same twice, blurred, dark; too many

_same: dict[tuple[str, str, str], bool] = {}


def _apart(a: dict, b: dict) -> float | None:
    """Seconds between two photos (None = nobody knows). Only a day in the name: 0 on the same day."""
    try:
        x, y = (datetime.fromisoformat(p["taken_at"]) for p in (a, b) if p.get("date_source") in ("exif", "name"))
    except (ValueError, TypeError):
        return None
    return abs((x - y).total_seconds())


def _same_photo(project: Project, a: dict, b: dict) -> bool:
    from . import photovision

    apart = _apart(a, b)
    if apart is not None and apart > 600:  # the same place later is the next step of the work, not the same photo
        return False

    key = (project.id, a["id"], b["id"])
    if key not in _same:
        if len(_same) > 4000:
            _same.clear()
        try:
            x, y = (np.asarray(open_image(photos_dir(project) / f"{p['id']}.thumb.jpg")) for p in (a, b))
            _same[key] = photovision.same_picture(x, y, loose=apart is not None and 0 < apart <= 6)
        except (ClipShiftError, OSError):
            _same[key] = False
    return _same[key]


def poor(project: Project, data: dict) -> dict[str, list[str]]:
    """{"similar", "blurry", "dark"}: photos the video is better without. Of photos of the same moment the sharpest stays."""
    from . import photovision as V

    live = active(data)
    q = {p["id"]: (p.get("look") or {}).get("q") or {} for p in live}
    sharp = sorted(x["sharp"] for x in q.values() if x)
    usual = sharp[len(sharp) // 2] if sharp else 0.0
    out: dict[str, list[str]] = {"similar": [], "blurry": [], "dark": []}
    for p in live:
        if V.is_dark(q[p["id"]]):
            out["dark"].append(p["id"])
        elif V.is_blurry(q[p["id"]], usual):
            out["blurry"].append(p["id"])
    bad = {*out["blurry"], *out["dark"]}
    keep: list[dict] = []
    for p in (p for p in live if p["id"] not in bad):
        twin = next((x for x in keep[-6:] if V.alike(q[x["id"]], q[p["id"]]) and _same_photo(project, x, p)), None)
        if twin is None:
            keep.append(p)
            continue
        worse, better = sorted((twin, p), key=lambda x: q[x["id"]]["sharp"])
        out["similar"].append(worse["id"])
        keep[keep.index(twin)] = better
    return out if keep else {k: [] for k in out}


def tidy(project: Project, yes: bool) -> int:
    """The answer to "take out the blurred photos and the ones you have twice?". How many are out now."""
    with edit(project) as data:
        bad = {x for ids in poor(project, data).values() for x in ids}
        data["asked"] = sorted({*(data.get("asked") or []), *bad})
        if yes:
            for p in data["photos"]:
                if p["id"] in bad:
                    p["removed"], p["why"] = _now(), "poor"
    return len(bad) if yes else 0


def advice(data: dict) -> str:
    """Many photos: a building site needs all of them; a party, and a lesson (1.2.119: nobody follows 60 steps), are better with
    the best ones."""
    return "best" if kind_of(data) in ("memory", "product", "steps") else "all"


def many(data: dict) -> dict:
    """What to do with many photos: "ask", or for a lesson "auto" (the best ones by themselves; one tap brings all of them back)."""
    n, steps = len(active(data)), kind_of(data) == "steps"
    open_ = data.get("many") is None
    return {"ask": open_ and not steps and n > MANY, "auto": open_ and steps and n > BEST and not data.get("many_once"), "best": BEST, "advice": advice(data), "how": data.get("many")}


def choose(project: Project, how: str) -> None:
    """ "best": the BEST best photos, spread over the whole story; "all": all of them."""
    with edit(project) as data:
        data["many"], data["many_once"] = how, True  # the second one stays after an undo: never picked by itself twice
        for p in data["photos"]:
            if p.get("why") == "best" and p.get("removed"):
                p.pop("removed", None)
                p.pop("why", None)
        if data.get("order_mode") == "date":
            sort_by_date(data)
        live = active(data)
        if how != "best" or len(live) <= BEST:
            return
        fixed = {live[0]["id"], live[-1]["id"]}
        if kind_of(data) == "beforeafter":
            fixed = {live[k]["id"] for k in pair_of(data)}

        def good(p: dict) -> float:
            look = p.get("look") or {}
            q = look.get("q") or {}
            people = any(b[4] == "face" for b in look.get("raw") or [])
            return math.log1p(q.get("sharp") or 0.0) + (0.8 if people else 0.0) - abs((q.get("light") or 110) - 118) / 90

        stay = set()
        for k in range(BEST):
            part = live[k * len(live) // BEST:(k + 1) * len(live) // BEST]
            stay.add(next((p["id"] for p in part if p["id"] in fixed), max(part, key=good)["id"]))
        for p in live:
            if p["id"] not in stay | fixed:
                p["removed"], p["why"] = _now(), "best"


def set_digest(data: dict) -> str:
    """The same photos (in any order) = the same value: the texts belong to them, the same video never goes out twice."""
    ids = sorted(p.get("digest") or p["id"] for p in active(data))
    return hashlib.sha1("|".join(ids).encode()).hexdigest()[:16] if ids else ""


def cover_photo(data: dict) -> int:
    """The photo of the cover (its place): the one the user picked, else "after", the finished work, the clearest faces."""
    live = active(data)
    for i, p in enumerate(live):
        if p["id"] == data.get("cover"):
            return i
    kind = kind_of(data)
    if kind == "beforeafter" and len(live) > 1:
        return pair_of(data)[1]
    if kind in ("steps", "progress") and live:
        return len(live) - 1

    def score(p: dict) -> float:
        look = p.get("look") or {}
        faces = [b for b in look.get("raw") or [] if b[4] == "face"]
        area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in faces)
        w, h = p.get("width") or 0, p.get("height") or 0
        return (1.0 if faces else 0.0) + min(0.5, area) + (0.15 if h > w else 0.0) - (0.6 if min(w, h) < 600 else 0.0)

    best = max(range(len(live)), key=lambda i: (round(score(live[i]), 2), -i), default=0)
    return best if live and score(live[best]) > 0.2 else 0


# ===================================================================== the outro


def path_points(d: str) -> list[tuple[float, float]]:
    """Flatten a simple SVG path (M / Q / H / V / Z) on the 64 grid into a polygon."""
    tok = re.findall(r"[MQHVZ]|-?\d+(?:\.\d+)?", d)
    pts: list[tuple[float, float]] = []
    cur = (0.0, 0.0)
    i = 0
    while i < len(tok):
        cmd = tok[i]
        i += 1
        if cmd == "M":
            cur = (float(tok[i]), float(tok[i + 1]))
            pts.append(cur)
            i += 2
        elif cmd == "Q":
            cx, cy, ex, ey = (float(v) for v in tok[i:i + 4])
            i += 4
            for k in range(1, 13):
                s = k / 12
                a, b, c = (1 - s) ** 2, 2 * (1 - s) * s, s ** 2
                pts.append((a * cur[0] + b * cx + c * ex, a * cur[1] + b * cy + c * ey))
            cur = (ex, ey)
        elif cmd == "H":
            cur = (float(tok[i]), cur[1])
            pts.append(cur)
            i += 1
        elif cmd == "V":
            cur = (cur[0], float(tok[i]))
            pts.append(cur)
            i += 1
        elif cmd == "Z":
            break
    return pts


def tile_points(inset: float = 0.0, n: int = 10) -> list[tuple[float, float]]:
    """The rounded square tile (make_icons: inset 2, TILE_R) as a polygon on the 64 grid."""
    lo, hi = TILE_INSET + inset, 64.0 - TILE_INSET - inset
    r = max(0.5, TILE_R - inset)
    pts: list[tuple[float, float]] = []
    for cx, cy, a0 in ((hi - r, lo + r, -90), (hi - r, hi - r, 0), (lo + r, hi - r, 90), (lo + r, lo + r, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _clamp01(x: float) -> float:
    return min(1.0, max(0.0, x))


def _seg(t: float, a: float, b: float) -> float:
    return _clamp01((t - a) / (b - a))


def ease_out_cubic(p: float) -> float:
    return 1 - (1 - p) ** 3


def ease_out_back(p: float, s: float = 1.6) -> float:
    p -= 1
    return 1 + (s + 1) * p ** 3 + s * p ** 2


_GRAD_CACHE: dict[int, object] = {}


def _brand_layers(big: int):
    """The gradient tile + top gloss at `big` px (cached; the same in every frame)."""
    from PIL import Image

    if big not in _GRAD_CACHE:
        # 3-stop diagonal gradient, made small and resized for smooth bands
        n = 97
        a, b, c = _rgb(MARK_A), _rgb(MARK_B), _rgb(MARK_C)
        small = Image.new("RGB", (n, n))
        px = small.load()
        for y in range(n):
            for x in range(n):
                s = (x + y) / (2 * (n - 1))
                if s < 0.5:
                    k = s * 2
                    px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * k) for i in range(3))
                else:
                    k = (s - 0.5) * 2
                    px[x, y] = tuple(round(b[i] + (c[i] - b[i]) * k) for i in range(3))
        grad = small.resize((big, big), Image.Resampling.BICUBIC)
        gloss = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        for y in range(big):
            s = y / big
            alpha = round(66 * max(0.0, 1 - s / 0.55) ** 1.6)
            if alpha:
                gloss.paste((255, 255, 255, alpha), (0, y, big, y + 1))
        _GRAD_CACHE.clear()
        _GRAD_CACHE[big] = (grad, gloss)
    return _GRAD_CACHE[big]


def outro_frame(t: float, w: int = W, h: int = H):
    """One frame of the logo outro at t seconds (0 .. OUTRO_S).

    0.05-0.45  the gradient tile springs in (scale with a small overshoot, a little turn)
    0.30-0.62  the white C settles on the tile
    0.42-0.74  the white S settles on the tile
    0.62-1.02  a pink ring pulses out behind the tile
    0.72-1.10  the "ClipShift" wordmark slides up
    0.98-1.30  a short pink accent rule sweeps in under the name
    1.10-1.50  hold (a slow breath), so the last frame is a clean logo
    """
    from PIL import Image, ImageChops, ImageDraw, ImageFont

    k = w / W
    bg = _outro_bg(w, h)
    frame = bg.copy()
    tile_px = 380 * k
    cx, cy = w / 2, h * 0.43
    # ---- the tile, drawn 2x for smooth edges in a box around the centre
    box = int(tile_px * 1.9)
    ss = 2
    big = box * ss
    layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    p_tile = _seg(t, 0.05, 0.45)
    breath = 1.0 + 0.018 * _seg(t, 1.1, 1.5)
    scale = (0.55 + 0.45 * ease_out_back(p_tile)) * breath if p_tile > 0 else 0.0
    angle = math.radians(-9.0 * (1 - ease_out_cubic(p_tile)))
    unit = tile_px * ss / 64 * scale
    mid = big / 2

    def tr(pts, dy: float = 0.0):
        """64-grid points -> layer pixels."""
        out = []
        ca, sa = math.cos(angle), math.sin(angle)
        for x, y in pts:
            gx, gy = (x - 32) * unit, (y + dy - 32) * unit
            out.append((mid + gx * ca - gy * sa, mid + gx * sa + gy * ca))
        return out

    if scale > 0:
        alpha = int(255 * _clamp01(p_tile * 2.2))
        tile_mask = Image.new("L", (big, big), 0)
        ImageDraw.Draw(tile_mask).polygon(tr(tile_points()), fill=255)
        shadow = Image.new("L", (big, big), 0)
        ImageDraw.Draw(shadow).polygon(tr([(x + 1.2, y + 2.2) for x, y in tile_points()]), fill=110)
        layer.paste((0, 0, 0, 255), (0, 0), shadow)
        grad, gloss = _brand_layers(big)
        # gradient is drawn flat and rotated with the mask's shape: build it in layer space
        gmask = tile_mask
        layer.paste(grad.convert("RGBA"), (0, 0), gmask)
        gl = gloss.copy()
        gl.putalpha(ImageChops.multiply(gloss.getchannel("A"), gmask))
        layer.alpha_composite(gl)
        edge = tr(tile_points(0.5))
        ImageDraw.Draw(layer).line(edge + [edge[0]], fill=(255, 255, 255, 46),
                                   width=max(1, round(EDGE_W * unit)))
        # the white C, then S, settle on the tile
        for path, t0, t1 in ((CS_C, 0.30, 0.62), (CS_S, 0.42, 0.74)):
            lp = _seg(t, t0, t1)
            if lp <= 0:
                continue
            rise = ease_out_cubic(lp)
            lm = Image.new("L", (big, big), 0)
            ImageDraw.Draw(lm).polygon(tr(path_points(path), dy=(1 - rise) * 7.0), fill=255)
            la = int(255 * _clamp01(lp * 2.0))
            if la < 255:
                lm = lm.point(lambda v: v * la // 255)
            layer.paste(_rgb(MARK_INK) + (255,), (0, 0), lm)
        if alpha < 255:
            a = layer.getchannel("A").point(lambda v: v * alpha // 255)
            layer.putalpha(a)
    # pink ring (behind the tile) as the mark settles
    rp = _seg(t, 0.62, 1.02)
    small = layer.resize((box, box), Image.Resampling.LANCZOS)
    if 0 < rp < 1:
        ring = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        rd = ImageDraw.Draw(ring)
        rad = tile_px * (0.64 + 0.50 * ease_out_cubic(rp))
        width = max(1, int(6 * k * (1 - rp) + 1))
        a = int(170 * (1 - rp))
        rd.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=_rgb(MARK_C) + (a,), width=width)
        frame.alpha_composite(ring)
    frame.alpha_composite(small, (int(cx - box / 2), int(cy - box / 2)))
    # ---- the wordmark
    wp = ease_out_cubic(_seg(t, 0.72, 1.10))
    if wp > 0:
        size = max(8, int(100 * k))
        font = ImageFont.truetype(str(FONT_FILE), size)
        txt = Image.new("RGBA", (w, int(size * 2.2)), (0, 0, 0, 0))
        td = ImageDraw.Draw(txt)
        text = "ClipShift"
        tw = td.textlength(text, font=font)
        x0 = (w - tw) / 2
        td.text((x0, size * 0.3), text, font=font, fill=_rgb(MARK_INK) + (255,))
        up = _seg(t, 0.98, 1.30)
        if up > 0:  # a short pink bar sweeps in under the name
            bw = tw * 0.28 * ease_out_cubic(up)
            by = size * 1.55
            td.rectangle([w / 2 - bw / 2, by, w / 2 + bw / 2, by + max(2, 7 * k)], fill=_rgb(MARK_C) + (255,))
        if wp < 1:
            txt.putalpha(txt.getchannel("A").point(lambda v: int(v * wp)))
        ty = int(cy + tile_px * 0.5 + 70 * k + (1 - wp) * 46 * k)
        frame.alpha_composite(txt, (0, ty))
    return frame.convert("RGB")


_BG_CACHE: dict[tuple[int, int], object] = {}


def _outro_bg(w: int, h: int):
    """Classic navy with a soft violet glow behind the logo (cached per size)."""
    from PIL import Image, ImageDraw, ImageFilter

    key = (w, h)
    if key not in _BG_CACHE:
        img = Image.new("RGBA", (w, h), _rgb(NAVY) + (255,))
        glow = Image.new("L", (w, h), 0)
        r = w * 0.55
        ImageDraw.Draw(glow).ellipse([w / 2 - r, h * 0.43 - r, w / 2 + r, h * 0.43 + r], fill=64)
        glow = glow.filter(ImageFilter.GaussianBlur(w / 6))
        img.paste((58, 36, 108, 255), (0, 0), glow)
        _BG_CACHE.clear()
        _BG_CACHE[key] = img
    return _BG_CACHE[key]


# ===================================================================== project + publish package


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def language_of(project: Project, data: dict | None = None) -> str:
    from . import languages

    data = data or load(project)
    lang = data.get("language") or languages.content_language(None, project)
    return lang if lang in LANGS else "en"


def create(title: str = "", language: str | None = None) -> Project:
    """A new, empty slideshow project."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    title = " ".join(str(title or "").split())[:80]
    # "slideshow_": slugify() never makes an underscore, so no stream project id can look like this
    pid = f"{ID_PREFIX}{slugify(title, 24) + '-' if title else ''}{uuid.uuid4().hex[:8]}"
    d = config.workspace_dir() / pid
    d.mkdir(parents=True, exist_ok=False)
    project = Project(pid, d)
    project.save_meta({"title": title or stamp, "kind": "slideshow", "mode": "slideshow", "named": bool(title),
                       "created_at": _now(), "duration": 0.0, "width": W, "height": H, "fps": FPS})
    save(project, {**defaults(), "language": language if language in LANGS else None})
    return project


def package(project: Project, data: dict | None = None) -> dict:
    """What gets posted: title, description, hashtags, YouTube tags (the user's own words win over the written ones)."""
    from . import slidewords

    t = slidewords.final(project, data or load(project))
    return {"available": True, "viral_score": None, "viral_label": None, "sub_scores": None,
            "titles": [t["title"], *[x for x in t["titles"] if x != t["title"]]][:4], "hashtags": t["hashtags"],
            "tags": t["tags"], "description": t["description"], "cover_prompt": None, "hook_text": None,
            "cover_text": t["title"], "language": t["language"]}


def cover_at(data: dict) -> float:
    """The second of the video that shows the cover photo, fully in and without a divider."""
    tl = timeline_of(data)
    segs = [s for s in tl["segments"] if s["photo"] == cover_photo(data) and s["from"] is None] or tl["segments"][:1]
    if not segs:
        return 0.0
    return round((segs[-1]["start"] + max(tl["xfade"], segs[-1]["len"] * 0.6)) / FPS, 2)


def candidate(project: Project, data: dict, total: float, shape: str = "tall") -> dict:
    pub = package(project, data)
    if shape == "wide":
        pub["hashtags"] = [h for h in pub["hashtags"] if h.lower() != "#shorts"]
    return {"id": CIDS[shape], "rank": SHAPES.index(shape) + 1, "start": 0.0, "end": total, "duration": total,
            "peak": min(total, cover_at(data)), "score": 1.0, "text": pub["titles"][0], "reasons": [], "kind": "slideshow",
            "shape": shape, "publish": pub}


def write_clips(project: Project, results: dict[str, dict]) -> None:
    """The finished videos (shape -> slideframes.render's answer) as the project's clips: the normal Share flow (YouTube,
    Facebook, by hand) and the Library work with them like with any rendered clip."""
    from .web import state

    data = load(project)
    created = _now()
    review_p = project.dir / "review.json"
    cands = [candidate(project, data, float(r["duration"]), shape) for shape, r in results.items()]
    ids = {c["id"] for c in cands}
    write_json_atomic(project.dir / "highlights.json", {"created_at": created, "kind": "slideshow", "candidates": cands})
    if not review_p.is_file():
        write_json_atomic(review_p, {"highlights_created_at": created, "accepted": sorted(ids)})
    else:
        rv = read_json(review_p)
        rv["highlights_created_at"] = created
        rv["accepted"] = sorted(set(rv.get("accepted") or []) | ids)
        write_json_atomic(review_p, rv)
    for shape, r in results.items():
        state.save_clip(project, CIDS[shape], {"file": r["file"], "rendered_at": datetime.now().timestamp(), "kind": "slideshow",
                                               "shape": shape, "width": r["width"], "height": r["height"],
                                               "duration": float(r["duration"]), "encoder": r.get("encoder"),
                                               "fingerprint": r.get("fingerprint")})
    first = next(iter(results.values()))
    meta = project.load_meta()
    meta.update({"duration": float(first["duration"]), "exported_at": created, "photos": first.get("photos")})
    project.save_meta(meta)
    sync_texts(project, data)


def write_clip(project: Project, result: dict) -> None:
    write_clips(project, {"tall": result})


def is_wide(project: Project, cid: str) -> bool:
    """A wide video from photos: a normal video on YouTube and Facebook, never a Short."""
    return cid == CIDS["wide"] and is_slideshow(project)


def sync_texts(project: Project, data: dict | None = None) -> None:
    """The finished clips get the texts as they are on the screen now, word for word (the share step never rewrites them)."""
    data = data or load(project)
    hl = project.dir / "highlights.json"
    if not hl.is_file() or not active(data):
        return
    from . import slideframes
    from .web import multipost

    doc = read_json(hl)
    out = []
    for c in doc.get("candidates") or []:
        cand = candidate(project, data, float(c.get("duration") or length_of(data)), c.get("shape") or "tall")
        out.append(cand)
        t = cand["publish"]
        multipost.save_clip_store(project, cand["id"], drafts={"youtube": {
            "title": t["titles"][0], "description": t["description"], "hashtags": [h.lstrip("#") for h in t["hashtags"]],
            "tags": t["tags"]}})
        if cand["shape"] == "wide":
            slideframes.wide_cover(project, data)
    write_json_atomic(hl, {**doc, "candidates": out})


def list_slideshows() -> list[Project]:
    from .project import list_projects

    return [p for p in list_projects() if is_slideshow(p) and not p.posts_only]


def twins(project: Project, data: dict | None = None) -> list[Project]:
    """Other slideshows made of exactly the same photos: what one of them shared never goes out a second time."""
    want = set_digest(data or load(project))
    out = []
    for p in list_slideshows() if want else []:
        if p.id != project.id and (p.dir / "highlights.json").is_file() and set_digest(load(p)) == want:
            out.append(p)
    return out


def file_url_safe(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+", name or "")) and ".." not in name
