"""The long video (1.2.109): SharkyClips cuts a whole stream / match down to a watchable 10-14 minutes.

This module decides WHAT stays (no ffmpeg, no AI: the same input always gives the same cut); longfacts.py collects
what is known, longrender.py makes the file, web/longedit_api.py runs it and shows it.

  1 waiting  a death: the first 2.8 s (your reaction, to the end of the sentence) stay, then nothing until you
             are back - except a laugh, a shout or a big moment in between
  2 outside  champion select, loading, the end screen: only what is worth hearing
  3 quiet    nobody talks, laughs or shouts, nothing happens and the sound is low or just goes on evenly
  4 weak     still longer than the target? The weakest parts go first. Never: the start of the match, its turning
             points (ace, baron, multikills, first blood), the result
  5 opening  a 5-8 s look at the best moment comes first, then everything in order

Every cut sits between two words (a sentence end when one is near), in the quietest spot there.
What you change on the project page ("bring this back", "take this out") is kept apart from the plan and wins.

Times: src = seconds in the original, out = seconds in the long video. A finished plan works in whole frames.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import threading
from fractions import Fraction
from pathlib import Path

import numpy as np

from .longfacts import DT, Facts
from .project import Project, read_json, write_json_atomic

FILE = "long_edit.json"
LOCK = threading.RLock()  # around every read-change-write of that file
RULES = 1  # a change of the rules below: plans are made again (never for a video that is out)

KEEP_BEFORE, KEEP_AFTER = 1.5, 2.0  # room around a protected moment
REACTION_S = 2.8  # what stays after a death
REACTION_MORE_S = 2.5  # ... longer only to finish the sentence
BACK_EARLY_S = 0.6  # back in the picture just before the respawn
WAIT_MIN_S = 2.0  # a shorter wait is not worth a cut
EVENT_PRE, EVENT_POST = 6.0, 3.0
BEAT_S, BEAT_MIN, BEAT_MAX = 9.0, 5.0, 16.0
PIECE_MIN_S = 3.0  # a shorter piece between two cuts only flickers by
HOLE_MIN_S = 1.5  # a shorter cut is only a hiccup
JUMP_S = 60.0  # more than this left out: a short dip to black instead of a hard cut
DIP_S = 0.12
OPEN_MIN, OPEN_MAX, OPEN_S = 5.0, 8.0, 6.5
OPEN_DIP_S = 0.25
FLOW_S, FLOW_BONUS = 150.0, 12.0
ANCHOR_SHARE = 0.6  # the parts that may never go fill at most this much of the target

KINDS = ("quiet", "death", "outside", "weak", "yours")


# ===================================================================== ranges


def union(ranges, gap: float = 0.0) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted((float(a), float(b)) for a, b in ranges if b > a):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def subtract(ranges, holes) -> list[tuple[float, float]]:
    out = []
    holes = union(holes)
    for a, b in union(ranges):
        for x, y in holes:
            if y <= a or x >= b:
                continue
            if x > a:
                out.append((a, x))
            a = max(a, y)
        if b > a:
            out.append((a, b))
    return out


def total(ranges) -> float:
    return sum(b - a for a, b in ranges)


def overlap(a: float, b: float, x: float, y: float) -> float:
    return max(0.0, min(b, y) - max(a, x))


# ===================================================================== where a cut may sit


class Cutter:
    """Finds the safe place nearest to a wanted cut: never inside a word, at a sentence when one is near, in the
    quietest spot of the pause."""

    def __init__(self, f: Facts):
        self.f = f
        self.talk = union(f.words, gap=0.06)  # runs of words without a real pause between them
        self.starts = [a for a, _ in self.talk]
        self.line_starts = [a for a, _ in f.lines]
        self.line_ends = sorted(b for _, b in f.lines)

    def talking(self, t: float) -> bool:
        i = bisect.bisect_right(self.starts, t) - 1
        return i >= 0 and self.talk[i][0] < t < self.talk[i][1]

    def word_at(self, t: float) -> tuple[float, float] | None:
        i = bisect.bisect_right(self.f.words, (t, 1e9))
        return next(((a, b) for a, b in self.f.words[max(0, i - 4): i] if a < t < b), None)

    def gap(self, t: float) -> tuple[float, float]:
        """The pause around t (nobody talks at t)."""
        i = bisect.bisect_right(self.starts, t) - 1
        a = self.talk[i][1] if i >= 0 else 0.0
        b = self.talk[i + 1][0] if i + 1 < len(self.talk) else self.f.duration
        return a, b

    def quietest(self, a: float, b: float, want: float) -> float:
        """The softest spot of [a, b], at most half a second from `want`."""
        want = min(b, max(a, want))
        a, b = max(a, want - 0.5), min(b, want + 0.5)
        i, j = int(np.ceil(a / DT)), min(int(b / DT), len(self.f.db))
        if j - i < 2:
            return want
        seg = self.f.db[i:j] + 4.0 * np.abs((np.arange(i, j) + 0.5) * DT - want)
        return float((i + int(np.argmin(seg)) + 0.5) * DT)

    def _line(self, t: float) -> tuple[float, float] | None:
        i = bisect.bisect_right(self.line_starts, t)
        return next((x for x in self.f.lines[max(0, i - 2): i + 1] if x[0] < t < x[1]), None)

    def start(self, t: float, back: float = 1.5, fwd: float = 2.5) -> float:
        """Where a kept part begins: at a sentence (never in the middle of one when its start is near)."""
        t = min(max(0.0, t), self.f.duration)
        line = self._line(t)
        if line is None and not self.talking(t):
            return t
        want = None
        if line is not None and t - line[0] <= back and not self.talking(line[0] - 0.02):
            want = line[0]
        if want is None:
            i = bisect.bisect_left(self.line_starts, t)
            if i < len(self.line_starts) and self.line_starts[i] - t <= fwd and not self.talking(self.line_starts[i] - 0.02):
                want = self.line_starts[i]
        if want is None:
            want = self._pause(t, back, fwd, start=True)
        if self.talking(want - 0.02):
            return max(0.0, want)
        ga, gb = self.gap(want - 0.02)
        return max(0.0, min(want, max(ga, gb - 0.15)))

    def end(self, t: float, fwd: float = 2.5, back: float = 1.5) -> float:
        """Where a kept part ends: after the sentence that is being said."""
        t = min(max(0.0, t), self.f.duration)
        line = self._line(t)
        if line is None and not self.talking(t):
            return t
        want = None
        if line is not None and line[1] - t <= fwd and not self.talking(line[1] + 0.02):
            want = line[1]
        if want is None:
            i = bisect.bisect_right(self.line_ends, t) - 1
            if i >= 0 and t - self.line_ends[i] <= back and not self.talking(self.line_ends[i] + 0.02):
                want = self.line_ends[i]
        if want is None:
            want = self._pause(t, back, fwd, start=False)
        if self.talking(want + 0.02):
            return min(self.f.duration, want)
        ga, gb = self.gap(want + 0.02)
        return min(self.f.duration, max(want, min(gb, ga + 0.22)))

    def _pause(self, t: float, back: float, fwd: float, start: bool) -> float:
        """No sentence edge near: the longest pause between two words around t."""
        best, score = None, -1e9
        i = max(0, bisect.bisect_right(self.starts, t - back) - 2)
        for (_a0, b0), (a1, _b1) in zip(self.talk[i:], self.talk[i + 1:], strict=False):
            if b0 > t + fwd:
                break
            at = a1 if start else b0
            s = min(1.0, a1 - b0) * 3 - abs(at - t)
            if t - back <= at <= t + fwd and s > score:
                best, score = at, s
        if best is not None:
            return best
        w = self.word_at(t)  # one long run of words: at least between two of them
        if w is None:
            return t
        return w[0] if t - w[0] < w[1] - t else w[1]


# ===================================================================== 1-3: what goes


def fights(events: list[dict]) -> list[tuple[float, float]]:
    """Team fights: three or more kills (anybody's) within 15 s."""
    ts = sorted(e["t"] for e in events if e["kind"] in ("kill", "multikill", "death", "ace"))
    return union([(ts[i] - 4.0, ts[i + 2] + 1.0) for i in range(len(ts) - 2) if ts[i + 2] - ts[i] <= 15.0])


def span_of(e: dict) -> tuple[float, float]:
    """(first moment, moment): a multikill starts with its first kill."""
    return float(e["start"]) if e.get("start") is not None else float(e["t"]), float(e["t"])


def protected(f: Facts) -> list[tuple[float, float]]:
    """Moments that are never "quiet": talk, laughs, shouts, what happens in the game, the clips."""
    out = [(a - KEEP_BEFORE, b + KEEP_AFTER) for a, b in f.words]
    out += [(p["t"] - KEEP_BEFORE, p["t"] + KEEP_AFTER) for p in f.peaks if p.get("score", 0) >= 0.3]
    out += [(span_of(e)[0] - EVENT_PRE, e["t"] + EVENT_POST) for e in f.events if e["w"] >= 12]
    out += [(a - KEEP_BEFORE, b + KEEP_AFTER) for a, b in fights(f.events)]
    out += [(c["start"], c["end"]) for c in f.clips]
    out += [(t - EVENT_PRE, t + 8.0) for t in f.results]
    return union([(max(0.0, a), min(f.duration, b)) for a, b in out])


def quiet_parts(f: Facts, s: dict, even: bool = True) -> list[tuple[float, float]]:
    """Where nothing is worth watching: no protected moment, and the sound is under the limit or just goes on
    evenly (even: walking, farming, the shop) for at least quiet_s."""
    n = len(f.db)
    if not n:
        return []
    mask = np.ones(n, bool)
    for a, b in protected(f):
        mask[max(0, int(a / DT)): min(n, int(np.ceil(b / DT)))] = False
    k = 5  # half a second
    smooth = np.convolve(np.pad(f.db, (k // 2, k // 2), mode="edge"), np.ones(k) / k, mode="valid")[:n]
    win = int(20 / DT)
    usual = np.empty(n, np.float32)
    for i in range(0, n, 10):
        usual[i:i + 10] = np.median(f.db[max(0, i - win): i + win])
    # a burst over the usual level (a spell, gunfire, music coming in) is not "the same all the time"
    mask &= (smooth < s["quiet_db"]) | (even & (smooth < usual + 6.0))
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return [(a * DT, min(f.duration, b * DT)) for a, b in zip(edges[::2], edges[1::2], strict=True)
            if (b - a) * DT >= s["quiet_s"]]


def worth(f: Facts, a: float, b: float) -> list[tuple[float, float]]:
    """What is worth hearing inside a part that otherwise goes (a death, the loading screen): laughs, shouts,
    loud talk, a big moment of the team, a good clip."""
    out = []
    for p in f.peaks:
        need = 0.45 if p["kind"] in ("laugh", "shout") else 0.75
        if a <= p["t"] <= b and p.get("score", 0) >= need:
            out.append((p["t"] - 2.5, p["t"] + KEEP_AFTER))
    out += [(span_of(e)[0] - 2.5, e["t"] + 2.5) for e in f.events
            if a < e["t"] <= b and e["w"] >= 20 and e["kind"] != "death"]
    out += [(c["start"], c["end"]) for c in f.clips if c["score"] >= 45 and overlap(a, b, c["start"], c["end"]) > 2]
    return [(max(a, x), min(b, y)) for x, y in union(out, gap=1.5) if min(b, y) - max(a, x) >= 1.0]


def waits(f: Facts, cut: Cutter) -> list[tuple[float, float]]:
    """The waiting after each death: from the end of your reaction to just before you are back."""
    out = []
    for d in f.deaths:
        a = cut.end(d["t"] + REACTION_S, fwd=REACTION_MORE_S, back=0.0)
        b = d["respawn"] - BACK_EARLY_S
        if b - a >= WAIT_MIN_S:
            out.append((a, b))
    return out


def outside(f: Facts) -> list[tuple[float, float]]:
    """Before and after the matches (known), and long stretches where the picture stands still (menus, champion
    select, loading)."""
    if not f.spans:
        return [(a, b) for a, b in f.still if b - a >= 10.0]
    out = []
    t = 0.0
    for a, b in f.spans:
        out.append((t, a + 3.0))  # the first seconds in the fountain still belong to the loading
        t = b + 10.0  # the result, and what you say to it
    out.append((t, f.duration))
    out += subtract(f.still, [(a + 60, b) for a, b in f.spans])  # in a running match a still picture is no menu
    return [(max(0.0, a), min(f.duration, b)) for a, b in out if min(f.duration, b) - max(0.0, a) > 2.0]


# ===================================================================== 4: the length


def beats(keep: list[tuple[float, float]], cut: Cutter) -> list[list[float]]:
    """The kept parts in pieces of about 9 s, split between sentences: what can go when the video is too long."""
    out: list[list[float]] = []
    for a, b in keep:
        cur = a
        while b - cur > BEAT_MAX:
            want = cur + BEAT_S
            lo, hi = cur + BEAT_MIN, min(cur + BEAT_MAX, b - 1.0)
            best, score = None, -1e9
            for s in cut.line_starts[bisect.bisect_left(cut.line_starts, lo):]:
                if s > hi:
                    break
                if cut.talking(s - 0.02):
                    continue
                ga, gb = cut.gap(s - 0.02)
                v = 4 * min(0.8, gb - ga) - 0.35 * abs(s - want)
                if v > score:
                    best = max(ga, gb - 0.15) if gb - ga < 1.0 else cut.quietest(ga + 0.2, gb - 0.15, want)
                    score = v
            if best is None or not cur + 1.0 < best < b - 1.0:
                best = cut.start(want, back=3.0, fwd=3.0)
            if not cur + 1.0 < best < b - 1.0:
                w = cut.word_at(want)
                best = w[1] if w else want
                if not cur + 0.5 < best < b - 0.2:
                    break
            out.append([cur, best])
            cur = best
        out.append([cur, b])
    return out


def score_beats(f: Facts, parts: list[list[float]]) -> list[float]:
    """0-100+: how much a piece is worth."""
    ht, hv = np.array([t for t, _ in f.hype]), np.array([v for _, v in f.hype])
    word_at = np.array([a for a, _ in f.words])
    big = fights(f.events)
    out = []
    for a, b in parts:
        n = max(0.5, b - a)
        s = 0.0
        if len(ht):
            m = hv[(ht >= a - 1) & (ht <= b + 1)]
            if len(m):
                s += 0.35 * float(m.mean()) + 0.25 * float(m.max())
        ev = 0.0
        for e in f.events:
            if e["kind"] != "death":
                x, y = span_of(e)[0] - 4.0, e["t"] + 2.0
                ev += e["w"] * overlap(a, b, x, y) / min(n, y - x)
        s += min(110.0, ev)
        s += 14.0 * min(1.0, sum(overlap(a, b, x, y) for x, y in big) / n)
        for c in f.clips:
            s += (0.45 * c["score"] + (25 if c["manual"] else 0)) * overlap(a, b, c["start"], c["end"]) / n
        s += min(26.0, sum((7.0 if p["kind"] == "talk" else 14.0) * p.get("score", 0.5) for p in f.peaks if a <= p["t"] < b))
        if len(word_at):
            s += min(9.0, 3.0 * float(((word_at >= a) & (word_at < b)).sum()) / n)
        out.append(round(s, 2))
    return out


def anchors(f: Facts, parts: list[list[float]], limit: float) -> set[int]:
    """Pieces that always stay: the story's start, its end, its turning points (up to `limit` seconds)."""
    if not parts:
        return set()
    first = f.spans[0][0] if f.spans else 0.0
    must = {next((i for i, (a, b) in enumerate(parts) if b > first + 2.0), 0)}
    ends = f.results or ([f.spans[-1][1]] if f.spans else [])
    for t in ends:
        must |= {i for i, (a, b) in enumerate(parts) if overlap(a, b, t - 8.0, t + 3.0) > 0.5}
    if not ends:
        must.add(len(parts) - 1)
    used = sum(parts[i][1] - parts[i][0] for i in must)
    turning = [(e["w"], *span_of(e)) for e in f.events if e["w"] >= 20 and e["kind"] != "kill"]
    turning.sort(key=lambda x: -x[0])
    turning += [(c["score"], c["peak"] - 6.0, c["peak"])
                for c in sorted(f.clips, key=lambda c: (not c["manual"], -c["score"]))[:6]]
    for _w, x, y in turning:
        new = [i for i, (a, b) in enumerate(parts) if i not in must and overlap(a, b, x - 3.0, y + 2.0) > 0.3]
        size = sum(parts[i][1] - parts[i][0] for i in new)
        if used + size <= limit:
            must |= set(new)
            used += size
    return must


def fit(parts: list[list[float]], scores: list[float], must: set[int], lo: float, hi: float) -> set[int]:
    """The pieces that stay so the video fits [lo, hi] seconds: the weakest go first, until it is as long as the
    middle of that range. A piece next to strong ones is worth a little more (the lead-in of a good moment), so
    the cut doesn't flicker, and so is the best one of every two and a half minutes: the story has no holes."""
    n = len(parts)
    size = [b - a for a, b in parts]

    def side(i: int, j: int) -> float:
        near = 0 <= j < n and abs(parts[max(i, j)][0] - parts[min(i, j)][1]) < 0.01
        return scores[j] if near else 0.0

    soft = [0.7 * scores[i] + 0.15 * (side(i, i - 1) + side(i, i + 1)) for i in range(n)]
    best: dict[int, int] = {}
    for i, (a, _b) in enumerate(parts):
        k = int(a / FLOW_S)
        if k not in best or soft[i] > soft[best[k]]:
            best[k] = i
    for i in best.values():
        soft[i] += FLOW_BONUS
    stay, length = set(range(n)), sum(size)
    for i in sorted((i for i in range(n) if i not in must), key=lambda i: (soft[i], i)):
        if length <= hi and (length <= (lo + hi) / 2 or length - size[i] < lo):
            break
        stay.discard(i)
        length -= size[i]
    return stay


def tidy(keep, fixed) -> list[tuple[float, float]]:
    """No hiccups: tiny holes are closed, tiny pieces between two cuts go (never a protected one)."""
    return [(a, b) for a, b in union(keep, gap=HOLE_MIN_S)
            if b - a >= PIECE_MIN_S or any(overlap(a, b, x, y) > 0 for x, y in fixed)]


# ===================================================================== 5: the opening


def best_moment(f: Facts) -> dict | None:
    """The moment the cold open shows: the strongest clip, stronger with a big event in it."""
    best = None
    for c in f.clips:
        top = max((e for e in f.events if c["start"] <= e["t"] <= c["end"] and e["kind"] != "death"),
                  key=lambda e: e["w"], default=None)
        laugh = max((p.get("score", 0) for p in f.peaks if c["start"] <= p["t"] <= c["end"] and p["kind"] == "laugh"),
                    default=0.0)
        s = c["score"] + 0.6 * (top["w"] if top else 0) + 10 * laugh
        if best is None or s > best["score"]:
            best = {"score": round(s, 1), "t": top["t"] if top is not None and top["w"] >= 22 else c["peak"], "clip": c["id"]}
    for e in f.events:
        if e["kind"] != "death" and e.get("side", "me") == "me" and (best is None or e["w"] * 1.5 > best["score"]):
            best = {"score": round(e["w"] * 1.5, 1), "t": e["t"], "clip": None}
    if best is None and f.hype:
        t, v = max(f.hype, key=lambda x: x[1])
        best = {"score": v, "t": t, "clip": None}
    return best if best is not None and best["score"] >= 20 else None


def opening(f: Facts, cut: Cutter, moment: dict | None) -> tuple[float, float] | None:
    """5-8 s around the best moment, from a sentence start to a sentence end."""
    if moment is None or f.duration < 120:
        return None
    t = float(moment["t"])
    a = cut.start(max(0.0, t - (OPEN_S - 2.0)), back=1.5, fwd=1.5)
    ends = [cut.end(min(f.duration, t + x), fwd=2.0, back=0.5) for x in (2.0, 3.0, 1.2, 0.6)]
    b = next((x for x in ends if OPEN_MIN <= x - a <= OPEN_MAX), None)
    if b is None:  # talk without a pause: whole words at least
        b = min(f.duration, a + OPEN_S)
        w = cut.word_at(b)
        if w is not None:
            b = w[1] if w[1] - a <= OPEN_MAX else w[0]
    return (round(a, 3), round(b, 3)) if OPEN_MIN <= b - a <= OPEN_MAX else None


# ===================================================================== the automatic cut


def make(f: Facts, s: dict) -> dict:
    """{"keep", "gone": [[a, b, why]], "beats": [[a, b, score]], "open", "moment", ...} in source seconds."""
    cut = Cutter(f)
    D = f.duration
    gone: list[tuple[float, float, str]] = []
    good_all: list[tuple[float, float]] = []
    for kind, ranges in (("outside", outside(f)), ("death", waits(f, cut))):
        for a, b in ranges:
            good = [(max(a, cut.start(x)), min(b, cut.end(y))) for x, y in worth(f, a, b)]
            good = [(x, y) for x, y in good if y - x >= 1.5]
            good_all += good
            gone += [(x, y, kind) for x, y in subtract([(a, b)], good) if y - x >= WAIT_MIN_S]
    floor = min(s["target_min"] * 60, 0.95 * (D - sum(b - a for a, b, _k in gone)))
    for more in (0.0, 5.0, 10.0):  # a calm recording: only what is really dead goes, or too little would be left
        quiet = quiet_parts(f, {"quiet_db": s["quiet_db"] - more, "quiet_s": s["quiet_s"] + 0.6 * more}, more == 0)
        if D - total(union([*((a, b) for a, b, _k in gone), *quiet])) >= floor:
            break
    gone += [(a, b, "quiet") for a, b in quiet]
    fixed = good_all + [(d["t"] - 1.0, min(d["t"] + REACTION_S, d["respawn"])) for d in f.deaths]

    def snap(a: float, b: float) -> tuple[float, float]:
        x = 0.0 if a <= 0.01 else cut.start(a)
        y = D if b >= D - 0.01 else cut.end(b)
        return (x, y) if y > x else (a, b)

    keep = tidy([snap(a, b) for a, b in subtract([(0.0, D)], [(a, b) for a, b, _k in gone])], fixed)
    parts = beats(keep, cut)
    scores = score_beats(f, parts)
    moment = best_moment(f) if s["cold_open"] else None
    op = opening(f, cut, moment)
    teaser = op[1] - op[0] if op else 0.0
    lo, hi = s["target_min"] * 60 - teaser, s["target_max"] * 60 - teaser
    must = anchors(f, parts, ANCHOR_SHARE * hi)
    stay = fit(parts, scores, must, lo, hi)

    def joined() -> list[tuple[float, float]]:
        return tidy([tuple(parts[i]) for i in sorted(stay)], [tuple(parts[i]) for i in must])

    kept = joined()
    for i in sorted(stay - must, key=lambda i: scores[i]):  # closed holes can push it over the limit again
        if total(kept) <= hi:
            break
        stay.discard(i)
        kept = joined()
    return {"rules": RULES, "duration": round(D, 3), "keep": [[round(a, 3), round(b, 3)] for a, b in kept],
            "gone": [[round(a, 2), round(b, 2), k] for a, b, k in gone],
            "beats": [[round(a, 2), round(b, 2), sc] for (a, b), sc in zip(parts, scores, strict=True)],
            "open": list(op) if op else None, "moment": moment or best_moment(f), "match_data": f.match_data,
            "deaths": len(f.deaths), "settings": s}


def label_cuts(keep, gone: list[tuple[float, float, str]], duration: float, yours=()) -> list[dict]:
    """Every part that is out, with why: the reason that covers most of it ("weak" = it was among the least
    interesting parts), and the seconds of every reason inside ("of")."""
    out = []
    for a, b in subtract([(0.0, duration)], keep):
        if b - a < 0.02:
            continue
        of: dict[str, float] = {}
        left = [(a, b)]
        for kind in ("yours", "outside", "death", "quiet"):
            rest = subtract(left, yours if kind == "yours" else [(x, y) for x, y, k in gone if k == kind])
            of[kind] = round(total(left) - total(rest), 2)
            left = rest
        of["weak"] = round(total(left), 2)
        of = {k: v for k, v in of.items() if v > 0.05}
        out.append({"a": round(a, 3), "b": round(b, 3), "kind": max(of, key=of.get) if of else "weak", "of": of})
    return out


# ===================================================================== your changes + whole frames


def finish(auto: dict, user: dict | None, f: Facts) -> dict:
    """The plan that is rendered: the automatic one with your changes in their order, in whole frames.
    segments: [{fa, fb (source frames), out (first frame in the video), dip_in, dip_out (s), open?, jump?}]"""
    user = user or {}
    D = f.duration
    cutter = Cutter(f)
    keep = [(float(a), float(b)) for a, b in auto["keep"]]
    mine: list[tuple[float, float]] = []
    for e in user.get("edits") or []:
        a, b = max(0.0, float(e["a"])), min(D, float(e["b"]))
        wa, wb = cutter.word_at(a), cutter.word_at(b)  # whole words come back, whole words go
        a, b = max(0.0, wa[0] - 0.03) if wa else a, min(D, wb[1] + 0.03) if wb else b
        if e.get("do") == "restore":
            keep, mine = union([*keep, (a, b)], gap=0.05), subtract(mine, [(a, b)])
        elif e.get("do") == "cut":
            keep, mine = [r for r in subtract(keep, [(a, b)]) if r[1] - r[0] >= 0.3], union([*mine, (a, b)])
    op = auto.get("open") if user.get("cold_open") is not False else None
    fps, last = f.fps, int(D * f.fps)

    def fr(t: float) -> int:
        return min(last, max(0, round(Fraction(t).limit_denominator(100000) * fps)))

    segs: list[dict] = []
    out = 0
    if op and keep:
        segs.append({"fa": fr(op[0]), "fb": fr(op[1]), "out": 0, "open": True, "jump": 0.0})
        out = segs[0]["fb"] - segs[0]["fa"]
    prev = None  # the last source frame of the running part
    for a, b in keep:
        fa, fb = fr(a), fr(b)
        if prev is not None and fa <= prev:
            fa = prev
        if fb - fa < 2:
            continue
        segs.append({"fa": fa, "fb": fb, "out": out, "jump": round(float((fa - prev) / fps), 2) if prev is not None else 0.0})
        out += fb - fa
        prev = fb
    for i, sg in enumerate(segs):
        before, after = segs[i - 1] if i else None, segs[i + 1] if i + 1 < len(segs) else None
        sg["dip_in"] = 0.0 if before is None else OPEN_DIP_S if before.get("open") else DIP_S if sg["jump"] >= JUMP_S else 0.0
        sg["dip_out"] = 0.0 if after is None else OPEN_DIP_S if sg.get("open") else DIP_S if after["jump"] >= JUMP_S else 0.0
    kept = [(float(s["fa"] / fps), float(s["fb"] / fps)) for s in segs if not s.get("open")]
    cuts = label_cuts(kept, [tuple(g) for g in auto.get("gone") or []], D, yours=mine)
    return {"fps": [fps.numerator, fps.denominator], "frames": out, "duration": round(float(out / fps), 3),
            "source_duration": round(D, 3), "segments": segs, "cuts": cuts,
            "stats": {k: round(sum(c["of"].get(k, 0) for c in cuts), 1) for k in KINDS},
            "kept": round(total(kept), 1), "open": list(op) if op and keep else None, "moment": auto.get("moment")}


def to_out(plan: dict, t: float, after: bool = False) -> float | None:
    """Source time -> time in the long video (the running part, not the opening). after: a moment that was cut
    out counts as the next one that is in."""
    fps = plan["fps"][0] / plan["fps"][1]
    for s in plan["segments"]:
        if s.get("open"):
            continue
        a, b = s["fa"] / fps, s["fb"] / fps
        if a <= t < b:
            return s["out"] / fps + (t - a)
        if after and t < a:
            return s["out"] / fps
    return None


def digest(plan: dict) -> str:
    """Changes only when the video would look or sound different."""
    raw = [plan["fps"], [[s["fa"], s["fb"], s["dip_in"], s["dip_out"]] for s in plan["segments"]]]
    if plan.get("bleep") is False:  # 1.2.122: the same cut without bleeps sounds different (older digests stay)
        raw.append("no-bleep")
    return hashlib.sha1(json.dumps(raw).encode()).hexdigest()[:16]


# ===================================================================== the project's file


def path(project: Project) -> Path:
    return project.dir / FILE


def load(project: Project) -> dict:
    """{"auto", "user", "plan", "file": {...}, "status", ...} ({} = nothing planned yet)."""
    p = path(project)
    try:
        d = read_json(p) if p.is_file() else {}
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def save(project: Project, data: dict) -> dict:
    with LOCK:
        write_json_atomic(path(project), data)
        return data


def patch(project: Project, **changes) -> dict:
    with LOCK:
        return save(project, {**load(project), **changes})
