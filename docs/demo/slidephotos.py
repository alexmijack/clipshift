"""Two sets of made-up "phone photos" for the video from photos (no real photos, no third-party content):

  pool(dest)      20 photos of a pool being built, over six weeks; the first and the last one from the same place
  knitting(dest)  50 photos of "how to knit a pair of trousers": 40 steps + photos taken twice + blurred and dark ones

    python docs/demo/slidephotos.py pool|knitting <folder>

The pool is a small ray tracer (a garden, a pit, concrete, tiles, water, sun and shade), the knitting real stitches as a
height map with light from the side. The dates are in EXIF, like a phone writes them; the files are named like a phone does.
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

# ===================================================================== noise


def _noise(size: int, seed: int, octaves: int = 6) -> np.ndarray:
    """Cloudy noise that can be laid side by side, 0..1."""
    import cv2

    rng = np.random.default_rng(seed)
    out = np.zeros((size, size), np.float32)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        n = 4 * 2 ** o
        g = rng.random((n, n)).astype(np.float32)
        g = np.pad(g, 2, mode="wrap")
        k = size // n
        big = cv2.resize(g, ((n + 4) * k, (n + 4) * k), interpolation=cv2.INTER_CUBIC)
        out += amp * big[2 * k:2 * k + size, 2 * k:2 * k + size]
        total += amp
        amp *= 0.55
    out /= total
    lo, hi = np.percentile(out, (1, 99))
    return np.clip((out - lo) / (hi - lo), 0, 1)


_N: dict[int, np.ndarray] = {}


def _at(u: np.ndarray, v: np.ndarray, scale: float, seed: int) -> np.ndarray:
    """Noise at world places (u, v); one tile is `scale` metres wide."""
    import cv2

    if seed not in _N:
        _N[seed] = _noise(1024, seed, 8)
    x = np.mod(u / scale * 1024, 1024).astype(np.float32)
    y = np.mod(v / scale * 1024, 1024).astype(np.float32)
    return cv2.remap(_N[seed], x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


def _mix(a, b, k):
    return np.asarray(a, np.float32) * (1 - k[..., None]) + np.asarray(b, np.float32) * k[..., None]


def _col(c, like: np.ndarray) -> np.ndarray:
    return np.broadcast_to(np.asarray(c, np.float32), (*like.shape, 3)).copy()


# ===================================================================== the pool

PX, PY = 2.3, 4.3  # half the pool's width and length in metres


def _grass(x, y):
    a, b, c = _at(x, y, 0.9, 1), _at(x, y, 5.0, 2), _at(x * 3, y * 0.7, 0.8, 3)
    out = _mix((58, 92, 34), (126, 158, 66), a * 0.6 + c * 0.4)
    return _mix(out, (150, 146, 84), np.clip(b - 0.62, 0, 1) * 1.6)


def _soil(x, y):
    a, b = _at(x, y, 1.6, 4), _at(x, y, 0.35, 5)
    out = _mix((98, 66, 42), (172, 128, 88), a * 0.7 + b * 0.3)
    return _mix(out, (196, 180, 156), np.clip(_at(x, y, 0.7, 6) - 0.84, 0, 1) * 5)


def _concrete(x, y, wet: float = 0.0):
    a, b = _at(x, y, 2.5, 7), _at(x, y, 0.3, 8)
    return _mix((138, 136, 130), (184, 182, 176), a * 0.6 + b * 0.4) * (1 - 0.3 * wet)


def _tiles(u, v, size: float = 0.25):
    iu, iv = np.floor(u / size), np.floor(v / size)
    fu, fv = u / size - iu, v / size - iv
    shade = np.mod(np.sin(iu * 12.9898 + iv * 78.233) * 43758.5453, 1.0).astype(np.float32)
    out = _mix((44, 136, 176), (104, 194, 216), shade)
    edge = np.minimum(np.minimum(fu, 1 - fu), np.minimum(fv, 1 - fv))
    return _mix(out, (226, 234, 234), (edge < 0.045).astype(np.float32))


def _stone(x, y):
    size = 0.6
    off = np.mod(np.floor(y / size), 2) * size / 2
    iu, iv = np.floor((x + off) / size), np.floor(y / size)
    fu, fv = (x + off) / size - iu, y / size - iv
    shade = np.mod(np.sin(iu * 91.7 + iv * 47.1) * 9631.7, 1.0).astype(np.float32)
    out = _mix((198, 182, 156), (228, 214, 190), shade * 0.6 + _at(x, y, 0.8, 9) * 0.4)
    edge = np.minimum(np.minimum(fu, 1 - fu), np.minimum(fv, 1 - fv))
    return _mix(out, (140, 128, 110), (edge < 0.016).astype(np.float32))


def _rebar(out, u, v, gap: float = 0.28):
    du, dv = np.abs(np.mod(u, gap) - gap / 2), np.abs(np.mod(v, gap) - gap / 2)
    d = np.minimum(du, dv)
    shade = np.mod(np.mod(u, gap) + gap / 2, gap) / gap * 3
    out = out * np.where(np.minimum(np.abs(du - 0.03), np.abs(dv - 0.03)) < 0.016, 0.6, 1.0)[..., None]
    return np.where((d < 0.015)[..., None], np.asarray((128, 76, 48), np.float32) * (0.8 + 0.12 * shade[..., None]), out)


def pool_photo(step: int, w: int, h: int, cam=(0.0, -8.6, 3.4), look=(0.0, 0.6, -0.9), fov: float = 64, seed: int = 0) -> np.ndarray:
    """Step 0 (a lawn) .. 19 (a finished pool) as an RGB picture."""
    import cv2

    ss = 1.5
    W, H = int(w * ss), int(h * ss)
    c, t = np.array(cam, float), np.array(look, float)
    fwd = (t - c) / np.linalg.norm(t - c)
    right = np.cross(fwd, (0, 0, 1.0))
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    f = 0.5 * max(W, H) / math.tan(math.radians(fov) / 2)
    px, py = np.meshgrid((np.arange(W) - W / 2 + 0.5) / f, (H / 2 - np.arange(H) - 0.5) / f)
    d = (fwd[None, None] + px[..., None] * right + py[..., None] * up).astype(np.float32)
    d /= np.linalg.norm(d, axis=2, keepdims=True)
    dx, dy, dz = d[..., 0], d[..., 1], d[..., 2]
    late = step >= 18
    sun = np.array((0.5, -0.35, 0.79) if not late else (-0.62, 0.1, 0.62))
    sun /= np.linalg.norm(sun)
    warm = np.array((1.06, 1.0, 0.9) if late else (1.0, 1.0, 1.0), np.float32)
    grey = step in (3, 8, 12)  # an overcast day

    # the sky, the trees and the wall behind the garden
    k = np.clip(dz * 2.4, 0, 1)
    sky = _mix((214, 226, 236), (92, 148, 208), k)
    cloud = np.clip(_at(dx / np.maximum(dz, 0.05) * 2 + step, dy / np.maximum(dz, 0.05) * 2, 18, 10) * 2 - 1.05 + 0.5 * grey, 0, 1)
    img = _mix(sky, (246, 247, 248), cloud * np.clip(dz * 8, 0, 1))
    yw = 9.5
    s = (yw - c[1]) / np.maximum(dy, 1e-4)
    xw, zw = c[0] + s * dx, c[2] + s * dz
    tree = 2.2 + 2.0 * _at(xw, xw * 0 + 3, 14, 11) + 0.7 * _at(xw, zw, 2.0, 12)
    leaf = _mix((30, 56, 26), (98, 132, 54), _at(xw, zw, 1.4, 13) * 0.55 + _at(xw, zw, 0.35, 14) * 0.45)
    behind = (dy > 0) & (zw > 0)
    img = np.where((behind & (zw < tree))[..., None], leaf, img)
    brick = _mix((206, 196, 178), (228, 220, 204), _at(xw, zw, 1.2, 15))
    cap = (zw > 1.5) & (zw < 1.62)
    img = np.where((behind & (zw < 1.62))[..., None], np.where(cap[..., None], (176, 112, 84), brick * np.clip(0.8 + zw / 8, 0, 1)[..., None]), img)

    # the ground
    s = -c[2] / np.minimum(dz, -1e-4)
    x, y = c[0] + s * dx, c[1] + s * dy
    ground = (dz < 0) & (~behind)
    inside = (np.abs(x) < PX) & (np.abs(y) < PY)
    g = _grass(x, y)
    mud = np.clip((2.6 + 1.4 * _at(x, y, 4, 16)) - np.maximum(np.abs(x) - PX, np.abs(y) - PY), 0, 1)
    if 2 <= step <= 15:
        g = _mix(g, (1, 1, 1), mud * 0) * (1 - mud[..., None]) + _soil(x, y) * mud[..., None]
    if step >= 16:
        deck = (np.abs(x) < PX + 1.5) & (np.abs(y) < PY + 1.5)
        g = np.where(deck[..., None], _stone(x, y), g)
        rim = (np.abs(x) < PX + 0.32) & (np.abs(y) < PY + 0.32)
        g = np.where(rim[..., None], _mix((236, 230, 218), (214, 206, 190), _at(x, y, 0.6, 17)), g)
    if step == 1:  # marked with lime and pegs
        e = np.maximum(np.abs(x) - PX, np.abs(y) - PY)
        g = np.where((np.abs(e) < 0.05 + 0.03 * _at(x, y, 0.5, 18))[..., None], (236, 236, 230), g)
        for qx in (-PX, PX):
            for qy in (-PY, PY):
                g = np.where((np.hypot(x - qx, y - qy) < 0.1)[..., None], (186, 60, 40), g)
    lit = np.ones_like(x)
    depth = {2: 0.35, 3: 0.75, 4: 1.15}.get(step, 1.6 if step >= 5 else 0.0)
    if step in (0, 1):
        inside[:] = False

    # inside the pit: the floor or one of the four walls
    sf = (-depth - c[2]) / np.minimum(dz, -1e-4)
    tx = np.where(dx > 0, (PX - c[0]) / np.where(np.abs(dx) < 1e-5, 1e-5, dx), (-PX - c[0]) / np.where(np.abs(dx) < 1e-5, -1e-5, dx))
    ty = np.where(dy > 0, (PY - c[1]) / np.where(np.abs(dy) < 1e-5, 1e-5, dy), (-PY - c[1]) / np.where(np.abs(dy) < 1e-5, -1e-5, dy))
    sw = np.minimum(sf, np.minimum(tx, ty))
    hx, hy, hz = c[0] + sw * dx, c[1] + sw * dy, c[2] + sw * dz
    wall = sw < sf - 1e-5
    side = wall & (tx <= ty)
    u = np.where(side, hy, hx)

    def surface(hx, hy, hz, wall, side, u):
        v = np.where(wall, hz, hy)
        uu = np.where(wall, u, hx)
        a = _soil(uu, v * 1.4)
        if step == 6:
            a = np.where(wall[..., None], a, _mix((150, 146, 138), (202, 198, 190), _at(uu, v, 0.35, 19)))
        if step in (7, 8):
            a = np.where(wall[..., None], a if step == 7 else _rebar(a, uu, v), _rebar(_mix((140, 136, 128), (190, 186, 178), _at(uu, v, 0.35, 19)), uu, v))
        if step == 9:
            plank = np.mod(v, 0.22) < 0.012
            wood = _mix((176, 132, 82), (214, 174, 120), _at(uu * 0.3, v * 4, 1.0, 20)) * np.where(plank, 0.55, 1.0)[..., None]
            a = np.where(wall[..., None], wood, _rebar(_concrete(uu, v) * 0.9, uu, v))
        if step == 10:
            a = np.where(wall[..., None], _rebar(_soil(uu, v), uu, v), _concrete(uu, v, 0.8))
        if step == 11:
            a = _concrete(uu, v) * np.where((np.mod(uu, 1.2) < 0.02) & wall, 0.75, 1.0)[..., None]
        if step == 12:
            a = _mix((206, 206, 202), (226, 226, 222), _at(uu, v, 2.2, 21))
        if step >= 13:
            base, tl = _mix((206, 206, 202), (226, 226, 222), _at(uu, v, 2.2, 21)), _tiles(uu, v)
            if step == 13:
                done = wall & (hz > -0.75)
            elif step == 14:
                done = wall
            else:
                done = np.ones_like(wall)
            a = np.where(done[..., None], tl, base)
        return a

    def shade(hx, hy, hz, wall, side):
        """Sun or shade inside the pit, and how steeply the light falls on it."""
        t0 = -hz / sun[2]
        ox, oy = hx + sun[0] * t0, hy + sun[1] * t0
        free = np.clip((PX - np.abs(ox)) * 9 + 0.5, 0, 1) * np.clip((PY - np.abs(oy)) * 9 + 0.5, 0, 1)
        n = np.where(wall, np.where(side, np.maximum(0, -np.sign(hx) * sun[0]), np.maximum(0, -np.sign(hy) * sun[1])), sun[2])
        corner = np.minimum(np.minimum(PX - np.abs(hx), PY - np.abs(hy)) + np.where(wall, 1, 0), hz + depth + np.where(wall, 0, 1))
        ao = 0.62 + 0.38 * np.clip(corner / 0.5, 0, 1)
        return (0.42 + 0.72 * free * n / sun[2] * (0.35 if grey else 1)) * ao + (0.2 if grey else 0)

    pit = surface(hx, hy, hz, wall, side, u) * shade(hx, hy, hz, wall, side)[..., None]
    water = {17: -0.85, 18: -0.14, 19: -0.14}.get(step)
    if water is not None:
        sa = (water - c[2]) / np.minimum(dz, -1e-4)
        ax, ay = c[0] + sa * dx, c[1] + sa * dy
        wet = inside & (np.abs(ax) < PX) & (np.abs(ay) < PY) & (sa <= sw + 1e-4)
        n1, n2 = _at(ax, ay, 2.4, 22) - 0.5, _at(ay + 5, ax, 1.7, 23) - 0.5
        rx, ry, rz = dx / 1.33 + n1 * 0.12, dy / 1.33 + n2 * 0.12, -np.sqrt(np.maximum(0.05, 1 - (1 - dz ** 2) / 1.77))
        s2 = np.minimum((-depth - water) / rz, np.minimum((np.sign(rx) * PX - ax) / np.where(np.abs(rx) < 1e-4, 1e-4, rx),
                                                          (np.sign(ry) * PY - ay) / np.where(np.abs(ry) < 1e-4, 1e-4, ry)))
        s2 = np.maximum(s2, 0)
        bx, by, bz = ax + s2 * rx, ay + s2 * ry, water + s2 * rz
        bw = bz > -depth + 0.01
        bs = bw & (np.abs(np.abs(bx) - PX) < 0.03)
        under = surface(bx, by, bz, bw, bs, np.where(bs, by, bx)) * (0.55 + 0.5 * shade(bx, by, bz, bw, bs))[..., None]
        web = np.abs(_at(bx, by, 1.5, 24) - 0.5) + np.abs(_at(by, bx, 1.1, 25) - 0.5)  # the bright net of light on the floor
        under = under * (1 + 0.55 * np.clip(0.16 - web, 0, 1) / 0.16)[..., None]
        under = under * np.exp(-s2[..., None] * np.array((0.42, 0.1, 0.06), np.float32))
        fres = np.clip(0.03 + 0.97 * (1 - np.abs(dz)) ** 5, 0, 1)
        refl = _mix((150, 186, 214), (226, 236, 244), np.clip(0.5 + n1 * 2, 0, 1))
        glint = np.clip((n1 + n2 - 0.62) * 8, 0, 1) * 0.7
        pit = np.where(wet[..., None], under * (1 - fres[..., None]) + refl * fres[..., None] + 255 * glint[..., None], pit)

    # shadows of things on the ground + the deck
    sh = np.clip(_at(x, y + step, 9, 26) * 1.5, 0.72 if grey else 0.86, 1)
    g = g * (sh * lit * (0.82 if grey else 1.0))[..., None]
    img = np.where(ground[..., None], np.where(inside[..., None], pit, g), img)
    fog = np.clip((np.hypot(x - c[0], y - c[1]) - 8) / 60, 0, 0.25) * ground
    img = _mix(img, (206, 216, 224), fog)
    img = np.clip(img * warm, 0, 255).astype(np.uint8).copy()

    # things standing around
    def scr(p):
        q = np.array(p, float) - c
        z = q @ fwd
        return (W / 2 + f * (q @ right) / z, H / 2 - f * (q @ up) / z) if z > 0.2 else None

    def quad(pts, col, shadow=False):
        q = [scr(p) for p in pts]
        if any(v is None for v in q):
            return
        poly = np.array([[round(a * 16), round(b * 16)] for a, b in q], np.int32)
        if shadow:
            m = np.zeros(img.shape[:2], np.uint8)
            cv2.fillPoly(m, [poly], 255, cv2.LINE_AA, 4)
            m = cv2.GaussianBlur(m, (0, 0), W / 400)
            img[:] = (img * (1 - 0.45 * m[..., None] / 255.0)).astype(np.uint8)
        else:
            cv2.fillPoly(img, [poly], col, cv2.LINE_AA, 4)

    def box(x0, y0, x1, y1, z0, z1, col):
        sx, sy = -sun[0] / sun[2] * (z1 - z0), -sun[1] / sun[2] * (z1 - z0)
        quad([(x0, y0, 0.01), (x1, y0, 0.01), (x1 + sx, y1 + sy, 0.01), (x0 + sx, y1 + sy, 0.01)], None, True)
        c0 = np.array(col, float)
        faces = [([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], 0.6), ([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], 0.75),
                 ([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], 0.8), ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], 0.9),
                 ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], 1.08)]
        for pts, b in faces:
            quad(pts, tuple(float(v) for v in np.clip(c0 * b, 0, 255)))

    if 3 <= step <= 6:  # the heap of earth
        for k in range(26):
            a = k * 2.399
            r = 1.1 * math.sqrt(k / 26)
            hh = 1.5 * (1 - r / 1.3)
            q = scr((4.9 + r * math.cos(a), 1.8 + 1.6 * r * math.sin(a), hh / 2))
            if q:
                rad = int(f * 0.55 / np.linalg.norm(np.array((4.9, 1.8, 0.5)) - c))
                tone = 112 + 34 * math.sin(k * 5.1)
                cv2.circle(img, (int(q[0]), int(q[1])), rad, (tone, tone * 0.72, tone * 0.48), -1, cv2.LINE_AA)
    if 6 <= step <= 12:  # cement bags, planks
        for k in range(3):
            box(-4.6, 0.6 + k * 0.9, -3.7, 1.3 + k * 0.9, 0, 0.34 + 0.16 * (k % 2), (192, 186, 172))
    if 7 <= step <= 9:
        for k in range(6):
            box(3.3, -2.0 + k * 0.16, 6.2, -1.94 + k * 0.16, 0, 0.05, (142, 84, 52))
    if 13 <= step <= 15:
        for k in range(4):
            box(3.2 + 0.5 * (k % 2), -1.0 + 0.5 * (k // 2), 3.62 + 0.5 * (k % 2), -0.58 + 0.5 * (k // 2), 0, 0.36, (214, 190, 150))
    if step >= 18:  # loungers, a parasol, plants
        for k in (0, 1):
            y0 = 0.2 + k * 1.5
            box(3.1, y0, 4.9, y0 + 0.7, 0.28, 0.36, (250, 248, 242))
            quad([(4.5, y0, 0.36), (4.5, y0 + 0.7, 0.36), (5.1, y0 + 0.7, 0.95), (5.1, y0, 0.95)], (246, 242, 234))
        for k in range(4):
            box(-4.9, -2.6 + k * 2.1, -4.4, -2.1 + k * 2.1, 0, 0.5, (196, 108, 72))
            for j in range(30):
                a = j * 2.4
                q = scr((-4.65 + 0.42 * math.cos(a) * (j % 5) / 5, -2.35 + k * 2.1 + 0.42 * math.sin(a) * (j % 5) / 5, 0.62 + 0.5 * (j % 7) / 7))
                if q:
                    g0 = 84 + (j * 37) % 70
                    cv2.circle(img, (int(q[0]), int(q[1])), int(f * 0.11 / 9 * 1.2), (int(g0 * 0.55), g0, int(g0 * 0.42)), -1, cv2.LINE_AA)
    img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    rng = np.random.default_rng(seed + step)
    img = cv2.GaussianBlur(img, (0, 0), 0.6).astype(np.float32) + rng.normal(0, 3.2, (h, w, 1)).astype(np.float32)
    yy, xx = np.mgrid[-1:1:h * 1j, -1:1:w * 1j]
    return np.clip(img * (1 - 0.16 * (xx ** 2 + yy ** 2)[..., None] / 2), 0, 255).astype(np.uint8)


def pool(dest: Path, scale: float = 1.0) -> list[Path]:
    out = []
    t = datetime(2026, 8, 3, 9, 12)
    for step in range(20):
        a = {0: None, 19: None}.get(step, (step * 2.1) % 6.28)
        up = step in (4, 8, 11, 14, 17)  # a few are held upright
        w, h = (1200, 1600) if up else (1600, 1200)
        w, h = int(w * scale), int(h * scale)
        kw = {} if a is None else {"cam": (3.4 * math.cos(a), -8.2 + 1.1 * math.sin(a * 1.7), 3.0 + 1.1 * abs(math.sin(a))),
                                   "look": (0.5 * math.sin(a), 0.2, -0.8), "fov": 58 + 10 * math.sin(a * 2.3)}
        if step in (15, 16):  # from close by
            kw["cam"] = (1.4, -6.0, 2.2)
        out.append(_save(pool_photo(step, w, h, seed=7, **kw), dest, t, f"IMG_{t:%Y%m%d_%H%M%S}.jpg"))
        t += timedelta(days=2 if step % 3 else 3, hours=(step * 5) % 7, minutes=(step * 17) % 50)
    return out


# ===================================================================== the knitting

CELL = (40, 30)  # a stitch in pixels: width, height


def _stitches(rows: int, cols: int, rib: int, pattern: int) -> tuple[np.ndarray, np.ndarray]:
    """(height 0..1, yarn tone) of a knitted piece: plain stitches as V's, ribs at the top, a band in another colour."""
    cw, ch = CELL
    y, x = np.mgrid[0:rows * ch, 0:cols * cw].astype(np.float32)
    row, col = np.floor(y / ch), np.floor(x / cw)
    u = x / cw - col  # 0..1 in a stitch
    height = np.zeros_like(x)
    tone = np.zeros_like(x)
    for k in (-1, 0, 1):  # a stitch reaches into its neighbours above and below
        v = y / ch - row - k
        for side in (-1, 1):
            cx = 0.5 + side * (0.12 + 0.2 * np.clip(v, -0.5, 1.6))  # the leg of the V leans outwards
            dist = np.abs(u - cx) / 0.2
            along = np.clip(1 - np.abs((v - 0.55) / 0.85) ** 4, 0, 1)
            hgt = np.sqrt(np.clip(1 - dist ** 2, 0, 1)) * along
            ply = 0.5 + 0.5 * np.sin((v * 2.6 + side * (u - cx) * 7) * 6.28)  # the twist of the yarn
            better = hgt > height
            height = np.where(better, hgt, height)
            tone = np.where(better, ply, tone)
    ribbed = (row < rib) & (np.mod(col, 4) >= 2)  # purl stitches of the rib lie deeper
    height = np.where(ribbed, height * 0.42, height)
    band = (pattern > 0) & (np.mod(row - rib, 24) >= 20) & (row > rib) & (np.mod(col + row, 2) < 1)
    return height, tone + band * 2


_FAB: dict[tuple, tuple] = {}


def knit_photo(step: int, w: int, h: int, *, shift=(0.0, 0.0), turn: float = 0.0, zoom: float = 1.0, light: float = 1.0, seed: int = 0) -> np.ndarray:
    """Step 0 (wool and needles) .. 39 (finished trousers) as an RGB picture, from above."""
    import cv2

    W, H = int(w * 1.3), int(h * 1.3)
    rng = np.random.default_rng(1000 + step)
    # the table
    ang = math.radians(turn)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    s = 1400 / min(W, H) / zoom
    X = ((xx - W / 2) * math.cos(ang) - (yy - H / 2) * math.sin(ang)) * s + shift[0]
    Y = ((xx - W / 2) * math.sin(ang) + (yy - H / 2) * math.cos(ang)) * s + shift[1]
    grain = _at(X * 0.22 + 60 * _at(X, Y, 1600, 30), Y * 3.4, 900, 31) * 0.6 + _at(X * 0.1, Y * 8, 700, 32) * 0.4
    img = _mix((128, 86, 54), (196, 150, 104), grain)
    img *= np.where(np.mod(Y + 330, 420) < 5, 0.5, 1.0)[..., None]
    wool, second = np.array((186, 62, 74), np.float32), np.array((240, 226, 204), np.float32)

    # the piece in stitches: waist 44 wide; then two legs
    rib, cols = 8, 44
    total = 78
    rows = 0 if step < 3 else int(min(total, 2 + (step - 3) * 2.45))
    cw, ch = CELL
    fs = 1.0 if rows < 20 else max(0.36, 20 / rows)  # further away as it grows
    if "f" not in _FAB:
        _FAB["f"] = _stitches(total, cols, rib, 1)
    hh, tt = _FAB["f"]
    px = (X / fs + cols * cw / 2).astype(np.float32)
    py = (Y / fs + min(rows, total) * ch / 2).astype(np.float32)
    wob = (_at(X, Y, 900, 33) - 0.5) * 14
    px, py = (px + wob).astype(np.float32), (py + wob * 0.6).astype(np.float32)
    r, cc = py / ch, px / cw
    mask = (r >= 0) & (r < rows) & (cc >= 0) & (cc < cols)
    gap = np.clip((r - 34) / 44, 0, 1) * 5 + 0.7  # the legs stand a little apart
    mask &= ~((r > 34) & (np.abs(cc - cols / 2) < gap))
    taper = np.clip((r - 34) / 44, 0, 1) * 4
    mask &= (cc > taper) & (cc < cols - taper)
    if rows:
        hgt = cv2.remap(hh, px, py, cv2.INTER_LINEAR, borderValue=0) * mask
        tone = cv2.remap(tt, px, py, cv2.INTER_LINEAR, borderValue=0)
        fuzz = _at(X, Y, 60, 34)
        soft = cv2.GaussianBlur(hgt, (0, 0), 0.9)
        gx, gy = cv2.Sobel(soft, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(soft, cv2.CV_32F, 0, 1, ksize=3)
        lam = np.clip(0.8 - 0.55 * gx - 0.45 * gy, 0.3, 1.35)
        yarn = np.where((tone >= 1.9)[..., None], second, wool)
        ply = np.mod(tone, 2)
        col = yarn * ((0.36 + 0.64 * np.clip(hgt, 0, 1)) * lam * (0.84 + 0.2 * ply) * (0.88 + 0.24 * fuzz))[..., None]
        m = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 1.1)
        shadow = cv2.GaussianBlur(np.roll(mask.astype(np.float32), (int(16 / s), int(14 / s)), (0, 1)), (0, 0), 14 / s)
        img *= (1 - 0.55 * shadow)[..., None]
        img = img * (1 - m[..., None]) + col * m[..., None]
    img = np.clip(img, 0, 255).astype(np.uint8).copy()

    def scr(x: float, y: float) -> tuple[float, float]:
        x, y = (x - shift[0]) / s, (y - shift[1]) / s
        return W / 2 + x * math.cos(ang) + y * math.sin(ang), H / 2 - x * math.sin(ang) + y * math.cos(ang)

    def stick(a, b, width: float, col) -> None:
        p, q = np.array(scr(*a)), np.array(scr(*b))
        wd = width / s
        m = np.zeros(img.shape[:2], np.uint8)
        off = np.array((10 / s, 14 / s))
        cv2.line(m, tuple(int(v) for v in p + off), tuple(int(v) for v in q + off), 255, int(wd), cv2.LINE_AA)
        m = cv2.GaussianBlur(m, (0, 0), 7 / s)
        img[:] = (img * (1 - 0.5 * m[..., None] / 255)).astype(np.uint8)
        n = np.array((-(q - p)[1], (q - p)[0])) / max(1e-3, np.linalg.norm(q - p))
        for k in np.linspace(-0.5, 0.5, 9):
            b0 = 0.62 + 0.6 * math.cos((k + 0.18) * 2.6)
            cv2.line(img, tuple(int(v) for v in p + n * k * wd), tuple(int(v) for v in q + n * k * wd),
                     tuple(float(min(255, v * b0)) for v in col), max(1, int(wd / 7)), cv2.LINE_AA)
        cv2.circle(img, tuple(int(v) for v in p), int(wd * 0.95), tuple(float(v * 0.9) for v in col), -1, cv2.LINE_AA)

    def ball(x: float, y: float, rad: float, col) -> None:
        bx, by = scr(x, y)
        R = rad / s
        m = np.zeros(img.shape[:2], np.uint8)
        cv2.circle(m, (int(bx + R * 0.16), int(by + R * 0.2)), int(R), 255, -1, cv2.LINE_AA)
        m = cv2.GaussianBlur(m, (0, 0), max(1, R / 9))
        img[:] = (img * (1 - 0.6 * m[..., None] / 255)).astype(np.uint8)
        dx, dy = (xx - bx) / R, (yy - by) / R
        rr = np.sqrt(dx ** 2 + dy ** 2)
        z = np.sqrt(np.clip(1 - rr ** 2, 0, 1))
        best = np.full_like(dx, 0.0)
        for j in range(5):  # the wool wound in a few directions, every layer over a part of the ball
            a = j * 1.25 + 0.4
            p = dx * math.cos(a) + dy * math.sin(a)
            q = -dx * math.sin(a) + dy * math.cos(a) + 0.25 * z * math.sin(j * 2.0)
            part = (q > -0.9 + j * 0.34) & (q < -0.1 + j * 0.36)
            thread = np.abs(np.sin((p + 0.35 * q * q) * 34))
            best = np.where(part, 0.45 + 0.55 * thread, best)
        light0 = np.clip(0.35 + 0.8 * (z * 0.75 - dx * 0.4 - dy * 0.4), 0.16, 1.25)
        c0 = np.asarray(col, np.float32) * (np.maximum(best, 0.4) * light0 * (0.86 + 0.28 * _at(xx * s, yy * s, 70, 35)))[..., None]
        a = np.clip((1 - rr) * R / 1.5, 0, 1)[..., None]
        img[:] = np.clip(img * (1 - a) + c0 * a, 0, 255).astype(np.uint8)

    def thread(pts, col) -> None:
        q = np.array([scr(*p) for p in pts], np.float32)
        t = np.linspace(0, 1, 60)
        k = len(q) - 1
        line = sum(math.comb(k, j) * ((1 - t) ** (k - j) * t ** j)[:, None] * q[j] for j in range(k + 1)).astype(np.int32)
        for off, c0, wd in (((5, 7), (70, 44, 28), 11), ((0, 0), col * 0.62, 12), ((-1, -1), col, 7)):
            cv2.polylines(img, [line + np.array(off, np.int32)], False, tuple(float(v) for v in np.asarray(c0, float)), max(1, int(wd / s)), cv2.LINE_AA)

    half = rows * ch / 2 * fs
    if step < 39:
        if step < 3:
            ball(-230, -60, 230, wool)
            if step != 1:
                ball(260, 170, 170, second)
            stick((330 - step * 120, -520), (120 + step * 60, 330), 24, (206, 178, 132))
            stick((450 - step * 120, -480), (240 + step * 60, 360), 24, (206, 178, 132))
        else:
            side = cols * cw / 2 * fs
            if step < 37:  # the live stitches on the needle, the other needle next to it
                stick((-side - 130, half + 4), (side + 110, half - 8), 22, (206, 178, 132))
                if step % 3:
                    stick((side + 170, half - 420), (side * 0.45, half + 40), 22, (206, 178, 132))
            ball(-side * 0.5 - 330, half + 330, 190 - min(90, step * 2.2), wool)
            thread([(-side * 0.5 - 200, half + 270), (-side * 0.2, half + 260), (side * 0.8, half + 300), (side * 0.98, half)], wool)
    img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    yy, xx = np.mgrid[-1:1:h * 1j, -1:1:w * 1j]
    img *= (light * (1.06 - 0.12 * xx - 0.14 * yy - 0.1 * (xx ** 2 + yy ** 2)))[..., None]
    img *= np.array((1.03, 1.0, 0.95), np.float32)  # a lamp in a living room
    return np.clip(img + rng.normal(0, 3.0, (h, w, 1)), 0, 255).astype(np.uint8)


def knitting(dest: Path, scale: float = 1.0) -> list[Path]:
    """40 steps, 6 of them taken twice, 3 blurred and 1 dark photo in between = 50."""
    import cv2

    out = []
    t = datetime(2026, 9, 12, 10, 4, 10)
    twice, blurred, dark = {4, 9, 15, 22, 28, 35}, {7, 19, 31}, {25}
    for step in range(40):
        wide = step % 5 == 3
        w, h = (int(1600 * scale), int(1200 * scale)) if wide else (int(1200 * scale), int(1600 * scale))
        kw = {"turn": 5 * math.sin(step * 2.2), "zoom": 0.92 + 0.1 * math.sin(step * 1.3) + min(0.55, max(0, step - 17) * 0.04),
              "shift": (34 * math.sin(step * 1.9), 46 * math.cos(step * 1.1)), "light": 0.97 + 0.07 * math.sin(step * 0.9)}
        a = knit_photo(step, w, h, **kw)
        out.append(_save(a, dest, t, f"IMG_{t:%Y%m%d_%H%M%S}.jpg"))
        if step in twice:  # once more, the hand moved a little and wasn't quite still
            t2 = t + timedelta(seconds=3)
            kw["shift"] = (kw["shift"][0] + 14, kw["shift"][1] - 9)
            b = cv2.GaussianBlur(knit_photo(step, w, h, **kw), (0, 0), 1.6 * scale)
            out.append(_save(b, dest, t2, f"IMG_{t2:%Y%m%d_%H%M%S}.jpg"))
        if step in blurred:
            t2 = t + timedelta(seconds=40)
            k = np.zeros((61, 61), np.float32)
            cv2.line(k, (6, 14), (54, 46), 1.0, 3)
            b = cv2.filter2D(cv2.GaussianBlur(knit_photo(step, w, h, **{**kw, "turn": 24, "zoom": 1.3}), (0, 0), 7 * scale), -1, k / k.sum())
            out.append(_save(b, dest, t2, f"IMG_{t2:%Y%m%d_%H%M%S}.jpg"))
        if step in dark:
            t2 = t + timedelta(seconds=55)
            out.append(_save((knit_photo(step, w, h, **{**kw, "turn": -30}) * 0.07).astype(np.uint8), dest, t2, f"IMG_{t2:%Y%m%d_%H%M%S}.jpg"))
        t += timedelta(minutes=7 + step % 4, seconds=13)
    return out


# ===================================================================== files


def _save(a: np.ndarray, dest: Path, when: datetime, name: str) -> Path:
    from PIL import Image

    dest.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = when.strftime("%Y:%m:%d %H:%M:%S")
    p = dest / name
    Image.fromarray(a).save(p, "JPEG", quality=91, exif=exif.tobytes())
    return p


def logo(dest: Path, text: str, color: tuple[int, int, int] = (13, 92, 128)) -> Path:
    """A simple made-up company logo (see-through PNG): waves in a circle."""
    from PIL import Image, ImageDraw, ImageFont

    font = Path(__file__).resolve().parents[2] / "backend" / "sharkyclips" / "assets" / "fonts"
    img = Image.new("RGBA", (1200, 1200), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((60, 60, 1140, 1140), fill=(*color, 255))
    d.ellipse((100, 100, 1100, 1100), outline=(255, 255, 255, 255), width=14)
    for j in range(3):
        pts = [(x, 640 + j * 110 + 34 * math.sin(x / 78 + j)) for x in range(250, 951, 6)]
        d.line(pts, fill=(255, 255, 255, 255), width=38, joint="curve")
    f = next(iter(sorted(font.glob("*.ttf"))), None)
    if f:
        face = ImageFont.truetype(str(f), 250)
        b = d.textbbox((0, 0), text, font=face)
        d.text((600 - (b[2] + b[0]) / 2, 400 - (b[3] + b[1]) / 2), text, font=face, fill=(255, 255, 255, 255))
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.resize((600, 600), Image.Resampling.LANCZOS).save(dest)
    return dest


if __name__ == "__main__":
    which, folder = sys.argv[1], Path(sys.argv[2])
    files = {"pool": pool, "knitting": knitting}[which](folder)
    print(f"{len(files)} photos in {folder}")
