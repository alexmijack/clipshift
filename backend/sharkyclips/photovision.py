"""Where the people (or the main thing) are in a photo, and how the photo goes into a 9:16 picture without ever
cutting them (1.2.117, photo slideshow 2.0). Two small free models that ship with the app (assets/vision, CPU,
about 50 ms a photo): YuNet finds faces (MIT), NanoDet finds people, animals and things (Apache-2.0).

  find()    the boxes to keep: [[x0, y0, x1, y1, kind], ...] in 0..1 of the photo, kind "face" | "body" | "thing"
  layout()  how the photo sits in the frame:
              fill  a photo of about the frame's shape is cropped to it, only as far as everything to keep stays inside
              fit   anything else is cropped until it covers about two thirds of the frame (nobody is cut for that); a
                    blurred, darker copy of it fills the rest (no black bars)
  motion()  the slow zoom: towards the faces, and only so far that nothing to keep leaves the frame

  quality() / same_picture() / tilt()   blurred, dark, taken twice, held askew

The user can always ask for the whole photo.
"""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

MODELS = Path(__file__).resolve().parent / "assets" / "vision"
YUNET = MODELS / "face_detection_yunet_2023mar.onnx"
NANODET = MODELS / "object_detection_nanodet_2022nov.onnx"
SIDE = 640  # the photo is looked at in this size

# COCO classes worth keeping whole: people and animals always, things only when nobody is in the photo
PERSON = 0
ANIMALS = frozenset(range(14, 24))
THINGS = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 25, 28, 33, 36, 37, 38, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 58, 74, 75, 77})

# About & licenses (web/app.py api_licenses); the licence texts are next to the models
_ZOO = "https://github.com/opencv/opencv_zoo"
LICENSES = [{"name": "YuNet", "by": "Shiqi Yu, OpenCV Zoo", "license": "MIT",
             "license_url": f"{_ZOO}/blob/main/models/face_detection_yunet/LICENSE",
             "source_url": f"{_ZOO}/tree/main/models/face_detection_yunet"},
            {"name": "NanoDet", "by": "RangiLyu, OpenCV Zoo", "license": "Apache-2.0",
             "license_url": f"{_ZOO}/blob/main/models/object_detection_nanodet/LICENSE",
             "source_url": f"{_ZOO}/tree/main/models/object_detection_nanodet"}]

LOOK = 3  # what look() keeps; photos looked at before that are looked at once more
ZOOM = 1.06  # the slow zoom at most
AREA = 0.655  # a photo of another shape covers at least this much of the frame
MIN_RATIO = 0.52  # taller than 9:17.3 (a long screenshot): shown whole

_lock = threading.Lock()
_nets: dict[str, object] = {}


def _faces(bgr: np.ndarray) -> list[list]:
    import cv2

    h, w = bgr.shape[:2]
    net = _nets.get("faces")
    if net is None:
        net = _nets["faces"] = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.72, 0.3, 200)
    net.setInputSize((w, h))
    _, found = net.detect(bgr)
    out = []
    for f in found if found is not None else []:
        x, y, fw, fh = (float(v) for v in f[:4])
        if fh >= h * 0.018 and fw >= 8:
            out.append([x / w, y / h, (x + fw) / w, (y + fh) / h, float(f[-1])])
    return out


def _objects(bgr: np.ndarray) -> list[list]:
    """NanoDet (416 x 416): [x0, y0, x1, y1, score, class] in 0..1."""
    import cv2

    net = _nets.get("things")
    if net is None:
        net = _nets["things"] = cv2.dnn.readNet(str(NANODET))
    h, w = bgr.shape[:2]
    s = 416 / max(h, w)
    nw, nh = max(1, round(w * s)), max(1, round(h * s))
    ox, oy = (416 - nw) // 2, (416 - nh) // 2
    pad = np.zeros((416, 416, 3), np.uint8)
    pad[oy:oy + nh, ox:ox + nw] = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    x = (pad.astype(np.float32) - (103.53, 116.28, 123.675)) / (57.375, 57.12, 58.395)
    net.setInput(cv2.dnn.blobFromImage(x.astype(np.float32)))
    outs = net.forward(net.getUnconnectedOutLayersNames())
    boxes, scores, classes = [], [], []
    for stride, cls, reg in zip((8, 16, 32, 64), outs[::2], outs[1::2]):
        cls, reg = cls.reshape(-1, 80), reg.reshape(-1, 8)
        best = cls.max(axis=1)
        keep = np.flatnonzero(best > 0.4)
        if not len(keep):
            continue
        n = 416 // stride
        e = np.exp(reg - reg.max(axis=1, keepdims=True))
        d = ((e / e.sum(axis=1, keepdims=True)) @ np.arange(8)).reshape(-1, 4) * stride
        for i in keep:
            cx, cy = (i % n) * stride + 0.5 * (stride - 1), (i // n) * stride + 0.5 * (stride - 1)
            boxes.append([cx - d[i, 0], cy - d[i, 1], cx + d[i, 2], cy + d[i, 3]])
            scores.append(float(best[i]))
            classes.append(int(cls[i].argmax()))
    if not boxes:
        return []
    keep = cv2.dnn.NMSBoxes([[b[0], b[1], b[2] - b[0], b[3] - b[1]] for b in boxes], scores, 0.4, 0.6)
    out = []
    for i in np.asarray(keep).reshape(-1):
        b = boxes[i]
        box = [(b[0] - ox) / nw, (b[1] - oy) / nh, (b[2] - ox) / nw, (b[3] - oy) / nh]
        box = [min(1.0, max(0.0, float(v))) for v in box]
        if box[2] - box[0] > 0.01 and box[3] - box[1] > 0.01:
            out.append([*box, scores[i], classes[i]])
    return out


def find(rgb: np.ndarray) -> list[list]:
    """The boxes that must stay in the picture (see the module text). Never raises: [] when nothing is sure."""
    import cv2

    try:
        h, w = rgb.shape[:2]
        s = min(1.0, SIDE / max(h, w))
        bgr = rgb[:, :, ::-1]
        if s < 1:
            bgr = cv2.resize(bgr, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
        bgr = np.ascontiguousarray(bgr)
        if min(bgr.shape[:2]) < 24:
            return []
        with _lock:  # OpenCV's nets aren't made for two threads at once
            faces, things = _faces(bgr), _objects(bgr)
    except Exception:  # noqa: BLE001 - the photo is shown whole then
        return []
    area = lambda b: (b[2] - b[0]) * (b[3] - b[1])  # noqa: E731
    out = []
    for f in faces:  # the whole head and the shoulders, not only the face
        fw, fh = f[2] - f[0], f[3] - f[1]
        out.append([max(0.0, f[0] - 0.32 * fw), max(0.0, f[1] - 0.55 * fh), min(1.0, f[2] + 0.32 * fw),
                    min(1.0, f[3] + 0.8 * fh), "face"])
    living = [b for b in things if b[5] == PERSON or b[5] in ANIMALS]
    big = max((area(b) for b in living), default=0.0)
    for b in living:
        if area(b) < max(0.01, 0.12 * big):
            continue
        x0, y0, x1, y1 = b[:4]
        if any(x0 <= (f[0] + f[2]) / 2 <= x1 and y0 <= (f[1] + f[3]) / 2 <= y1 for f in faces):
            trim = 0.14 * (x1 - x0)  # with its face safe, a sleeve or some hair may touch the edge
            x0, x1 = x0 + trim, x1 - trim
        out.append([x0, y0, x1, y1, "body"])
    if not out:
        rest = [b for b in things if b[5] in THINGS and area(b) >= 0.02]
        big = max((area(b) for b in rest), default=0.0)
        out = [[*b[:4], "thing"] for b in rest if area(b) >= 0.3 * big]
    return [[round(v, 4) for v in b[:4]] + [b[4]] for b in out[:40]]


def detail(rgb: np.ndarray) -> tuple[list[float], list[float]]:
    """Where the detail of a photo is, left to right and top to bottom, each as 32 shares that add up to 1 (used when no
    face or thing was found: the crop then keeps the part with most in it)."""
    import cv2

    small = cv2.cvtColor(cv2.resize(np.ascontiguousarray(rgb), (128, 128), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    small = cv2.GaussianBlur(small.astype(np.float32), (0, 0), 1.2)
    g = np.abs(cv2.Sobel(small, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(small, cv2.CV_32F, 0, 1))
    return tuple([round(float(v), 4) for v in x / x.sum()]  # type: ignore[return-value]
                 for x in (g.sum(axis=k).reshape(32, 4).sum(axis=1) + 1e-3 for k in (0, 1)))


def subject(rgb: np.ndarray) -> list | None:
    """[x0, y0, x1, y1, "subject"]: the thing that stands out from what is around it (knitting on a table, a cake, a pool in a
    garden), whatever it is: the models only know a few things by name. None = nothing stands out clearly (a view, a room)."""
    import cv2

    n = 128
    lab = cv2.cvtColor(cv2.resize(np.ascontiguousarray(rgb), (n, n), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2LAB).astype(np.float32)
    lab[:, :, 0] *= 0.6  # a shadow on the table is no thing
    lab = cv2.GaussianBlur(lab, (0, 0), 1.5)
    edge = np.ones((n, n), bool)
    edge[8:-8, 8:-8] = False
    rule = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    cv2.setRNGSeed(1)  # the same photo always gets the same answer
    _, mark, around = cv2.kmeans(lab[edge], 4, None, rule, 2, cv2.KMEANS_PP_CENTERS)
    around = around[np.bincount(mark.ravel(), minlength=4) > 0.14 * edge.sum()]  # (a thing that touches the edge is not the table)
    if not len(around):
        return None
    far = np.sqrt(((lab[:, :, None, :] - around[None, None]) ** 2).sum(axis=3)).min(axis=2)
    cut, _ = cv2.threshold(np.clip(far * 3, 0, 255).astype(np.uint8), 0, 255, cv2.THRESH_OTSU)
    on = far * 3 > cut
    if not 0.03 < on.mean() < 0.75 or far[on].mean() < 20 or far[~on].mean() > 0.4 * far[on].mean():
        return None
    blob = cv2.morphologyEx(cv2.morphologyEx(on.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(blob)
    if count < 2:
        return None
    parts = sorted((stats[k] for k in range(1, count)), key=lambda t: -t[4])
    parts = [t for t in parts if t[4] >= 0.5 * parts[0][4]]
    if len(parts) > 2 or parts[0][4] < 0.025 * n * n:  # many spots: no single thing
        return None
    box = [min(t[0] for t in parts) / n, min(t[1] for t in parts) / n, max(t[0] + t[2] for t in parts) / n, max(t[1] + t[3] for t in parts) / n]
    for lo, hi, a, b in ((0, 2, 1, 3), (1, 3, 0, 2)):
        if box[hi] - box[lo] > 0.97 and (box[a] < 0.03 or box[b] > 0.97):  # from side to side along an edge: the sky, a wall
            return None
    return [*(round(float(v), 4) for v in box), "subject"]


def _area(boxes: list[list]) -> float:
    u = _union(boxes)
    return (u[2] - u[0]) * (u[3] - u[1]) if u else 0.0


def matters(rgb: np.ndarray) -> list[list]:
    """Faces and things by name, and else (or when those are only something small next to it) what stands out."""
    boxes = find(rgb)
    if any(b[4] == "face" for b in boxes):
        return boxes
    main = subject(rgb)
    if main is None:
        return boxes
    big = [b for b in boxes if _area([b]) > 0.5 * _area([main])]
    return [*big, main]


# ===================================================================== good photo, bad photo, the same photo twice

BLURRY = 26.0  # how sharp the sharpest parts of a photo are (variance of its edges at 640 px): under this it looks blurred
DARK = 34.0  # the middle brightness (0..255) of a photo nobody can see anything in


def quality(rgb: np.ndarray) -> dict:
    """{"sharp", "light", "bright", "mini"}: how sharp its sharpest part is (a soft background is no fault), its middle and
    its bright end, and a 16 x 16 picture of it to find the same photo taken twice."""
    import base64

    import cv2

    h, w = rgb.shape[:2]
    s = min(1.0, 640 / max(h, w))
    gray = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2GRAY)
    if s < 1:
        gray = cv2.resize(gray, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
    lap = cv2.Laplacian(cv2.GaussianBlur(gray, (3, 3), 0), cv2.CV_32F)
    tiles = [float(t.var()) for row in np.array_split(lap, 5) for t in np.array_split(row, 5, axis=1) if t.size]
    mini = cv2.resize(cv2.GaussianBlur(gray, (0, 0), 2), (16, 16), interpolation=cv2.INTER_AREA)
    return {"sharp": round(float(np.percentile(tiles, 88)), 1), "light": round(float(np.median(gray)), 1),
            "bright": round(float(np.percentile(gray, 95)), 1), "mini": base64.b64encode(mini.tobytes()).decode()}


def is_dark(q: dict) -> bool:
    return bool(q) and q["light"] < DARK and q["bright"] < 120


def is_blurry(q: dict, usual: float) -> bool:
    """`usual` = how sharp the photos of this video are in general (soft wool is not a fault when all of them are soft)."""
    return bool(q) and not is_dark(q) and q["sharp"] < min(BLURRY, 0.3 * usual)


def alike(a: dict, b: dict) -> bool:
    """Quick look: may these two be the same picture (then same_picture() decides)?"""
    import base64

    if not a or not b or abs(a["light"] - b["light"]) > 28:
        return False
    x, y = (np.frombuffer(base64.b64decode(q["mini"]), np.uint8).astype(np.float32) for q in (a, b))
    x, y = x - x.mean(), y - y.mean()
    d = float(np.sqrt((x * x).sum() * (y * y).sum()))
    return d > 1 and float((x * y).sum()) / d > 0.93


def same_picture(a: np.ndarray, b: np.ndarray, loose: bool = False) -> bool:
    """The same moment taken twice (a small shake of the hand is allowed), not the next step of the same work: after
    moving them onto each other hardly any place differs. `loose`: taken within seconds, more shake is allowed."""
    import cv2

    if abs(a.shape[1] / a.shape[0] - b.shape[1] / b.shape[0]) > (0.06 if loose else 0.02):
        return False
    size = (160, max(8, round(160 * a.shape[0] / a.shape[1])))
    x, y = (cv2.resize(np.ascontiguousarray(i), size, interpolation=cv2.INTER_AREA).astype(np.float32) for i in (a, b))
    gx, gy = (cv2.GaussianBlur(cv2.cvtColor(i, cv2.COLOR_RGB2GRAY), (0, 0), 1.0) for i in (x, y))
    (dx, dy), _ = cv2.phaseCorrelate(gx, gy, cv2.createHanningWindow(size, cv2.CV_32F))
    if abs(dx) > size[0] * 0.08 or abs(dy) > size[1] * 0.08:
        dx = dy = 0.0
    y = cv2.warpAffine(y, np.float64([[1, 0, -dx], [0, 1, -dy]]), size, borderMode=cv2.BORDER_REPLICATE)
    x, y = cv2.GaussianBlur(x, (0, 0), 2.0), cv2.GaussianBlur(y, (0, 0), 2.0)
    y += x.mean(axis=(0, 1)) - y.mean(axis=(0, 1))  # the camera may have changed the light a little
    m = 10
    diff = np.abs(x - y).max(axis=2)[m:-m, m:-m]
    return float((diff > 26).mean()) < (0.09 if loose else 0.035)


def tilt(rgb: np.ndarray) -> float:
    """By how many degrees a photo was held askew (0.0 = straight, or not sure): only when several long lines agree."""
    import cv2

    try:
        h, w = rgb.shape[:2]
        s = min(1.0, 900 / max(h, w))
        gray = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2GRAY)
        gray = cv2.resize(gray, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
        side = min(gray.shape)
        found = cv2.HoughLinesP(cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 60, 160), 1, np.pi / 720, 90,
                                minLineLength=int(side * 0.35), maxLineGap=int(side * 0.02))
    except Exception:  # noqa: BLE001 - stays as it is
        return 0.0
    if found is None:
        return 0.0
    angles, longs = [], []
    for x0, y0, x1, y1 in found.reshape(-1, 4).astype(float):
        a = np.degrees(np.arctan2(y1 - y0, x1 - x0))
        a = (a + 45) % 90 - 45  # upright lines count like level ones
        if abs(a) <= 6:
            angles.append(a)
            longs.append(np.hypot(x1 - x0, y1 - y0))
    if len(angles) < 5 or len(angles) < 0.6 * len(found):
        return 0.0
    a, g = np.array(angles), np.array(longs)
    order = np.argsort(a)
    mid = float(a[order][np.searchsorted(np.cumsum(g[order]), g.sum() / 2)])
    agree = float(g[np.abs(a - mid) < 0.6].sum() / g.sum())
    return round(mid, 2) if agree > 0.75 and 0.8 <= abs(mid) <= 4.0 else 0.0


def straighten(img, degrees: float):
    """The photo turned straight, its empty corners cut off."""
    from PIL import Image

    w, h = img.size
    a = abs(np.radians(degrees))
    s = min(w / (w * np.cos(a) + h * np.sin(a)), h / (h * np.cos(a) + w * np.sin(a)))
    cw, ch = int(w * s) - 2, int(h * s) - 2
    out = img.rotate(degrees, Image.Resampling.BICUBIC)
    x, y = (w - cw) // 2, (h - ch) // 2
    return out.crop((x, y, x + cw, y + ch))


# ===================================================================== how the photo sits in the frame


def _union(boxes: list[list]) -> list[float] | None:
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _part(boxes: list[list], shares: list[float] | None, want: float, k: int) -> tuple[float, float]:
    """(start, size) of the part of the photo to show along one side (k = 0: left to right, 1: top to bottom): `want` of it,
    more when somebody would be cut."""
    keep = _union(boxes)
    if keep is None:
        c = np.concatenate([[0.0], np.cumsum(shares or [1 / 32] * 32)])
        xs = np.linspace(0.0, 1.0, len(c))
        best = (0.0, 0.5)
        for x in np.linspace(0.0, 1.0 - want, 33):
            inside = float(np.interp(x + want, xs, c) - np.interp(x, xs, c)) - 0.06 * abs(x + want / 2 - 0.5)
            best = max(best, (inside, float(x)))
        return best[1], want
    faces = _union([b for b in boxes if b[4] == "face"])
    if k and faces:  # top to bottom: the head and the shoulders are enough of a person
        keep = faces
    lo, hi = max(0.0, keep[k] - 0.015), min(1.0, keep[k + 2] + 0.015)
    tight = faces[k + 2] - faces[k] if faces else 0.0
    # an arm at the edge may go rather than leave a thin stripe above and below, a face never
    only = all(b[4] == "subject" for b in boxes)
    size = want if hi - lo <= want * (1.0 if only else 1.1) and tight <= want else max(want, hi - lo)
    if only:  # a thing from edge to edge may lose its ends before the photo gets small
        size = min(size, want * 1.2)
    faces = faces or keep
    at = (faces[k] + faces[k + 2]) / 2 - size / 2
    at = min(lo, max(hi - size, at)) if hi - lo <= size else (lo + hi - size) / 2
    if tight:
        at = min(faces[k], max(faces[k + 2] - size, at))
    return min(1.0 - size, max(0.0, at)), size


def layout(iw: int, ih: int, boxes: list[list], cols: list[float] | None, ratio: float = 9 / 16, rows: list[float] | None = None,
           whole: bool = False) -> dict:
    """{"mode", "crop": [x0, y0, x1, y1] of the photo, "place": [x, y, w, h] of the frame}, all in 0..1. A photo of about the
    frame's shape fills it; any other is cut until it covers AREA of the frame, over its blurred copy. Nobody is ever cut
    for that, and `whole` (the user's wish) cuts nothing."""
    r = iw / max(1, ih)
    crop = [0.0, 0.0, 1.0, 1.0]
    k = 0 if r > ratio else 1
    fill = ratio / r if r > ratio else r / ratio  # the share of that side a crop to the full frame keeps
    # a tall photo that is even taller than the phone (a long screenshot), a panorama: not cut to fill
    enough = 0.65 if (r > ratio) == (ratio < 1) else 0.8 if ratio > 1 else MIN_RATIO / ratio
    want = min(1.0, fill if fill >= enough else fill / AREA)
    if want < 0.995 and not whole:
        at, size = _part(boxes, cols if k == 0 else rows, want, k)
        if size < 0.97 or fill >= 0.9 and size <= fill * 1.02:
            if k == 0:
                crop, r = [at, 0.0, at + size, 1.0], r * size
            else:
                crop, r = [0.0, at, 1.0, at + size], r / size
    if abs(r / ratio - 1) < 0.008:
        return {"mode": "fill", "crop": [round(v, 5) for v in crop], "place": [0.0, 0.0, 1.0, 1.0]}
    w, h = (1.0, ratio / r) if r > ratio else (r / ratio, 1.0)
    return {"mode": "fit", "crop": [round(v, 5) for v in crop], "place": [round((1 - w) / 2, 5), round((1 - h) / 2, 5),
                                                                           round(w, 5), round(h, 5)]}


def in_frame(boxes: list[list], lay: dict) -> list[list]:
    """The boxes of the photo in the finished 9:16 frame."""
    c, p = lay["crop"], lay["place"]
    sx, sy = p[2] / max(1e-6, c[2] - c[0]), p[3] / max(1e-6, c[3] - c[1])
    out = []
    for b in boxes:
        x0, y0, x1, y1 = p[0] + (b[0] - c[0]) * sx, p[1] + (b[1] - c[1]) * sy, p[0] + (b[2] - c[0]) * sx, p[1] + (b[3] - c[1]) * sy
        out.append([max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1), b[4]])
    return out


def motion(boxes: list[list], most: float = ZOOM) -> dict:
    """{"z", "fx", "fy"}: the zoom's end size and the point of the frame it goes to. Scaling by z around (fx, fy) keeps
    every box inside the frame: the point moves away from a side a box is close to, and z shrinks when it must."""
    keep = _union(boxes)
    if keep is None:
        return {"z": most, "fx": 0.5, "fy": 0.5}
    faces = _union([b for b in boxes if b[4] == "face"]) or keep
    z, out = most, {}
    for lo, hi in ((keep[0], keep[2]), (keep[1], keep[3])):
        room = lo + (1 - hi)  # what is free on both sides together
        z = min(z, 1 / max(1e-6, 1 - room) if room < 1 - 1 / most else most)
    z = round(max(1.0, z - 0.0005), 4) if z < most else most
    k = 1 - 1 / z
    for name, lo, hi, mid in (("fx", keep[0], keep[2], (faces[0] + faces[2]) / 2),
                              ("fy", keep[1], keep[3], (faces[1] + faces[3]) / 2)):
        if k > 1e-6:  # what leaves at the low side is f * k, at the high side (1 - f) * k
            mid = min(lo / k, max(1 - (1 - hi) / k, mid))
        out[name] = round(min(1.0, max(0.0, mid)), 4)
    return {"z": z, **out}


def look(img) -> dict:
    """Everything the slideshow keeps about one photo (a PIL image of any size): what is in it, where its detail is, how good
    it is. How it sits in a frame is worked out from that (seat()), for an upright and for a wide video."""
    rgb = np.asarray(img)
    boxes = matters(rgb)
    cols, rows = detail(rgb)
    return {"v": LOOK, "raw": boxes, "cols": cols, "rows": rows, "q": quality(rgb)}


def seat(look: dict, width: int, height: int, fw: int, fh: int, *, whole: bool = False, zoom: float = ZOOM) -> dict:
    """The photo (`width` x `height`) in a frame of fw x fh: the layout, what to keep (in the frame), the zoom, and "low"
    when the photo is small for that video."""
    from . import slideshow as S

    boxes = look.get("raw") or []
    lay = layout(width, height, boxes, look.get("cols"), fw / fh, look.get("rows"), whole)
    scale = fw * lay["place"][2] / max(1.0, width * (lay["crop"][2] - lay["crop"][0]))
    if scale > S.BLOW_UP_MAX:  # a tiny photo: whole, smaller, over its blurred copy
        s = min(S.BLOW_UP_MAX, fw / width, fh / height)
        w, h = width * s / fw, height * s / fh
        lay = {"mode": "fit", "crop": [0.0, 0.0, 1.0, 1.0],
               "place": [round((1 - w) / 2, 5), round((1 - h) / 2, 5), round(w, 5), round(h, 5)]}
    framed = in_frame(boxes, lay)
    return {**lay, "boxes": [[round(v, 4) for v in b[:4]] + [b[4]] for b in framed], "zoom": motion(framed, zoom),
            "low": bool(scale > S.LOW_SCALE)}
