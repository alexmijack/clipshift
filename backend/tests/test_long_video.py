"""The long video (1.2.109): what stays (longedit), the file (longrender / longsound), its chapters."""

from __future__ import annotations

import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from sharkyclips import config, longchapters, longedit, longfacts, longrender, longsound, longvision
from sharkyclips.errors import ClipShiftError
from sharkyclips.longfacts import DT, Facts
from sharkyclips.project import Project, write_json_atomic

S = {"target_min": 10.0, "target_max": 14.0, "quiet_db": -35.0, "quiet_s": 3.5, "cold_open": True}


# ===================================================================== a made-up match


def _facts(minutes: float = 40, talk_every: float = 20.0, deaths: bool = True) -> Facts:
    """Somebody talks 8 s of every 20, kills and deaths in between, -50 dB of nothing else."""
    rng = np.random.default_rng(4)
    D = minutes * 60
    f = Facts(duration=D, fps=Fraction(60))
    f.db = np.full(int(D / DT), -50, np.float32)
    t = 70.0
    while t < D - 20:
        a = t + float(rng.uniform(0, 6))
        for _s in range(2):  # two sentences of 8 words
            s0 = a
            for _w in range(8):
                f.words.append((round(a, 3), round(a + 0.3, 3)))
                f.db[int(a / DT): int((a + 0.3) / DT) + 1] = -18
                a += 0.36
            f.lines.append((round(s0, 3), round(a - 0.06, 3)))
            a += 0.7
        t += talk_every
    f.spans, f.results = [(60.0, D - 30)], [D - 30]
    f.events = [{"t": 300.0, "kind": "first_blood", "side": "me", "w": 22}, {"t": 610.0, "kind": "kill", "side": "me", "w": 22},
                {"t": D * 0.6, "start": D * 0.6 - 14, "kind": "multikill", "n": 5, "side": "me", "w": 95},
                {"t": D * 0.8, "kind": "baron", "side": "me", "w": 36}]
    if deaths:
        f.deaths = [{"t": x, "respawn": x + w, "known": True} for x, w in ((400.0, 16.0), (900.0, 25.0), (1500.0, 40.0)) if x < D - 100]
    f.match_data = True
    f.hype = [(float(i), 30 + 10 * np.sin(i / 40)) for i in range(int(D))]
    f.clips = [{"id": "c01", "start": D * 0.6 - 20, "end": D * 0.6 + 8, "peak": D * 0.6, "score": 90.0, "manual": False}]
    f.peaks = [{"t": 905.0, "kind": "shout", "score": 0.2}, {"t": 1515.0, "kind": "laugh", "score": 0.9}]
    return f


def _plan(f: Facts, user: dict | None = None, **s) -> tuple[dict, dict]:
    auto = longedit.make(f, {**S, **s})
    return auto, longedit.finish(auto, user, f)


def _kept(plan: dict) -> list[tuple[float, float]]:
    fps = plan["fps"][0] / plan["fps"][1]
    return [(s["fa"] / fps, s["fb"] / fps) for s in plan["segments"] if not s.get("open")]


def test_a_forty_minute_match_becomes_ten_to_fourteen_minutes():
    f = _facts()
    auto, plan = _plan(f)
    assert 600 <= plan["duration"] <= 840
    fps = plan["fps"][0] / plan["fps"][1]
    assert sum(s["fb"] - s["fa"] for s in plan["segments"]) == plan["frames"] == round(plan["duration"] * fps)
    assert json.loads(json.dumps(auto)) == auto  # (it is saved as it is)
    assert longedit.make(f, S) == auto  # the same input, the same cut
    kept = _kept(plan)
    assert all(b0 <= a1 for (_a0, b0), (a1, _b1) in zip(kept, kept[1:]))  # in order, never twice
    assert kept[0][0] <= f.lines[0][0] and kept[-1][1] >= f.results[0]  # the start and the result stay
    assert abs(sum(plan["stats"].values()) + plan["kept"] - f.duration) < 1.0  # every second is accounted for


def test_no_cut_inside_a_word():
    f = _facts()
    cut = longedit.Cutter(f)
    _auto, plan = _plan(f)
    edges = [x for a, b in _kept(plan) for x in (a, b)] + plan["open"]
    bad = [x for x in edges if (w := cut.word_at(x)) and min(x - w[0], w[1] - x) > 1.5 / 60]
    assert len(edges) > 20 and not bad
    starts = sum(1 for a, _b in _kept(plan) if any(0 <= s - a < 1.7 for s, _e in f.lines))
    assert starts > 0.6 * len(_kept(plan))  # most parts begin with a sentence


def test_death_waits_go_the_reaction_stays():
    f = _facts()
    for d in f.deaths:
        f.events.append({"t": d["t"], "kind": "death", "side": "me", "w": 12})
        f.clips.append({"id": f"x{d['t']}", "start": d["t"] - 15, "end": d["t"] + 1, "peak": d["t"] - 4, "score": 80, "manual": True})
    auto, _ = _plan(f, target_min=20.0, target_max=30.0)
    plan = longedit.finish(auto, None, f)
    kept = _kept(plan)

    def stays(a, b):
        return sum(longedit.overlap(a, b, x, y) for x, y in kept)

    for d in f.deaths:
        t, back = d["t"], d["respawn"]
        assert stays(t - 1, t + 2.5) > 3.3, t  # the death and the first 2.5 s
        if t != 1500.0:
            assert stays(t + 5.8, back - 0.7) < 0.1, t  # then nothing until you are back
    assert stays(1513.5, 1516.5) > 2.9  # ... except the big laugh 15 s into the third one
    assert stays(1520, 1539) < 0.1
    assert plan["stats"]["death"] > 35


def test_quiet_goes_but_not_around_talk_or_a_kill():
    f = _facts(minutes=12, deaths=False)  # short enough: nothing has to go for the length
    _auto, plan = _plan(f, target_min=4.0)
    kept = _kept(plan)
    for a, b in f.lines:
        if 64 < a < f.duration - 30:
            assert any(x <= a - 0.1 and b + 0.1 <= y for x, y in kept)
    assert any(x <= 610 - 5.5 and y >= 612.5 for x, y in kept)  # 6 s before a kill, 3 s after, quiet or not
    assert plan["stats"]["quiet"] > 60 and plan["stats"]["outside"] > 40  # (60 s of champion select + loading)


def test_a_calm_recording_is_not_cut_to_pieces():
    f = _facts(minutes=14, talk_every=60.0, deaths=False)
    f.db[:] = np.maximum(f.db, -30)  # the game's even sound, never really silent
    _auto, plan = _plan(f)
    assert plan["duration"] >= 600 - 60  # the target's lower end also holds for a quiet one


def test_cold_open_is_the_best_moment_and_can_be_switched_off():
    f = _facts()
    auto, plan = _plan(f)
    a, b = plan["open"]
    assert 5.0 <= b - a <= 8.0 and a < 1440 < b and plan["segments"][0]["open"]
    assert plan["segments"][0]["dip_out"] and plan["segments"][1]["dip_in"] and plan["segments"][1]["fa"] < f.lines[0][0] * 60
    off = longedit.finish(auto, {"cold_open": False}, f)
    assert off["open"] is None and off["frames"] == plan["frames"] - (plan["segments"][0]["fb"] - plan["segments"][0]["fa"])
    assert _plan(f, cold_open=False)[1]["open"] is None


def test_only_big_jumps_dip_the_rest_are_plain_cuts():
    _auto, plan = _plan(_facts())
    for a, b in zip(plan["segments"][1:], plan["segments"][2:]):
        assert (b["dip_in"] > 0) == (b["jump"] >= longedit.JUMP_S) == (a["dip_out"] > 0)
        assert b["dip_in"] <= 0.12


def test_bring_a_cut_back_take_a_part_out_and_undo():
    f = _facts()
    auto, plan = _plan(f)
    c = max(plan["cuts"], key=lambda c: c["b"] - c["a"])
    more = longedit.finish(auto, {"edits": [{"do": "restore", "a": c["a"], "b": c["b"]}]}, f)
    assert abs(more["duration"] - plan["duration"] - (c["b"] - c["a"])) < 0.1
    assert len(more["cuts"]) == len(plan["cuts"]) - 1
    a, b = _kept(plan)[3]
    less = longedit.finish(auto, {"edits": [{"do": "cut", "a": a, "b": b}]}, f)
    assert less["duration"] < plan["duration"] - (b - a) + 0.1 and less["stats"]["yours"] >= b - a - 0.5
    both = longedit.finish(auto, {"edits": [{"do": "cut", "a": a, "b": b}, {"do": "restore", "a": a, "b": b}]}, f)
    assert longedit.digest(both) == longedit.digest(plan) != longedit.digest(less)
    w = f.words[200]
    half = longedit.finish(auto, {"edits": [{"do": "cut", "a": w[0] + 0.1, "b": w[0] + 3}]}, f)
    assert not any(x < w[0] + 0.1 < y and abs(y - (w[0] + 0.1)) < 0.05 for x, y in _kept(half))  # whole words


def test_source_time_to_video_time():
    _auto, plan = _plan(_facts())
    a, b = _kept(plan)[4]
    seg = [s for s in plan["segments"] if not s.get("open")][4]
    assert abs(longedit.to_out(plan, a + 1) - (seg["out"] / 60 + 1)) < 1e-6
    assert longedit.to_out(plan, b + 0.5) is None and longedit.to_out(plan, b + 0.5, after=True) >= seg["out"] / 60


# ===================================================================== the gray screen


def test_the_gray_screen_says_when_you_were_dead():
    n = 2 * 1200
    rng = np.random.default_rng(1)
    c = np.full((n, 3), 20, np.float32) * rng.uniform(0.9, 1.1, (n, 3)).astype(np.float32)
    for a, b in ((200, 216), (600, 640), (900, 960)):
        c[2 * a: 2 * b] *= 0.4
    c[2 * 610: 2 * 620, 0] = 45  # the shop is open while you wait: the middle is colourful
    c[2 * 300: 2 * 310, 0] *= 0.3  # the scoreboard while you live: only the middle is dark
    c[2 * 1000: 2 * 1003] *= 0.4  # a flash
    v = {"colour": c, "luma": np.full(n, 90, np.float32), "move": np.full(n, 9, np.float32)}
    assert longvision.gray_spans(v) == [(200.0, 216.0), (600.0, 640.0), (900.0, 960.0)]
    v["colour"][2 * 400: 2 * 430] *= np.linspace(1, 0.4, 60)[:, None]  # slowly darker: a cave, no death
    assert len(longvision.gray_spans(v)) == 3


# ===================================================================== settings


def test_settings_default_and_limits():
    assert longfacts.mode() == "edited"
    assert longfacts.settings() == S
    got = longfacts.save_settings({"mode": "raw", "target_min": 5, "target_max": 3, "quiet_db": -200, "cold_open": False})
    assert got == {"mode": "raw", "target_min": 5.0, "target_max": 6.0, "quiet_db": -60.0, "quiet_s": 3.5, "cold_open": False,
                   "time": "20:00"}
    assert longfacts.save_settings({"time": "18:30"})["time"] == "18:30"
    with pytest.raises(ClipShiftError):
        longfacts.save_settings({"time": "25:00"})
    longfacts.save_settings({"mode": "off"})
    assert config.get("full_upload_default") is False
    config.update(long_video=None, full_upload_default=None, long_target_min=None, long_target_max=None, long_quiet_db=None,
                  long_cold_open=None, full_upload_time=None)
    assert longfacts.mode() == "edited"


# ===================================================================== chapters


def _lines(text: str) -> list[tuple[int, str]]:
    out = []
    for ln in text.splitlines():
        m = re.match(r"^(?:(\d+):)?(\d{1,2}):(\d\d) (.+)$", ln)
        if m:
            out.append((int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]), m[4]))
    return out


@pytest.mark.parametrize("lang", sorted(longchapters.HEAD))
def test_chapters_follow_youtubes_rules_in_every_language(lang):
    f = _facts()
    _auto, plan = _plan(f)
    chaps = longchapters.place(f, plan, longchapters.points(f, plan, result="Win"))
    names = longchapters.plain_names(chaps, lang)
    text = longchapters.text([{"t": c["t"], "label": n} for c, n in zip(chaps, names)], lang)
    rows = _lines(text)
    assert text.splitlines()[0].startswith("⏱️ " + longchapters.HEAD[lang])
    assert len(rows) == len(chaps) >= 3 and rows[0][0] == 0
    times = [t for t, _ in rows] + [int(plan["duration"])]
    assert all(b - a >= 10 for a, b in zip(times, times[1:]))
    assert len({n for _, n in rows}) == len(rows)
    assert longchapters.name("multi5", lang) in names and longchapters.name("win", lang) in names
    assert all(longchapters.check_name(longchapters.name(k, lang, 2), lang, set()) is None for k in longchapters.KEYS), lang


def test_chapters_move_with_a_cut_and_short_ones_join():
    f = _facts()
    auto, plan = _plan(f)
    chaps = [{"t": c["t"], "src": c["src"], "at": longchapters._source(plan, c["t"] + 0.001), "label": str(i)}
             for i, c in enumerate(longchapters.place(f, plan, longchapters.points(f, plan)))]
    assert [round(c["t"]) for c in longchapters.moved(plan, chaps)] == [round(c["t"]) for c in chaps]
    a, b = longedit.subtract([(0, f.duration)], [(c["a"], c["b"]) for c in plan["cuts"]])[1]
    less = longedit.finish(auto, {"edits": [{"do": "cut", "a": a, "b": b}]}, f)
    new = longchapters.moved(less, chaps)
    assert len(new) >= 3 and new[0]["t"] == 0 and new[-1]["t"] < chaps[-1]["t"]
    assert all(y["t"] - x["t"] >= 10 for x, y in zip(new, new[1:]))


def _lol(events, peaks=(), parts=((0.0, 600.0),), result=None, results=()):
    from sharkyclips.titles import chapternames

    return chapternames.happened([{"w": 20, **e} for e in events], list(peaks), longedit.fights(events), list(parts), result, list(results))


@pytest.mark.parametrize("lang", sorted(longchapters.HEAD))
def test_every_hand_written_name_is_a_good_name(lang):
    from sharkyclips.titles import chapterbook

    book = chapterbook.BOOK[lang]
    names = [x for row in book.values() for x in row]
    assert tuple(book) == chapterbook.SITUATIONS and len({x.casefold() for x in names}) == len(names), lang
    for t in (chapterbook.WITH, chapterbook.OURS, chapterbook.THEIRS):
        names += [chapterbook.event(t, lang, longchapters.name(k, lang), "Aurelion Sol") for k in ("multi2", "multi5")]
    assert [(x, why) for x in names if (why := longchapters.check_name(x, lang, set()))] == []


def test_a_chapter_is_only_called_what_happened():
    kill, death = {"kind": "kill", "side": "me"}, {"kind": "death", "side": "me"}
    laugh = [{"t": 5.0 + 4 * i, "kind": "laugh", "score": 0.8} for i in range(9)]
    chaps = [
        {"t": 0.0, "key": "intro", "h": _lol([])},
        {"t": 60.0, "h": _lol([{"t": 10, "kind": "first_blood", "side": "me"}, {**kill, "t": 10}], laugh)},
        {"t": 120.0, "key": "multi3", "side": "enemy", "h": _lol([{"t": 9, "kind": "multikill", "n": 3, "side": "enemy"}, {**death, "t": 9}])},
        {"t": 180.0, "key": "multi2", "side": "me", "h": _lol([{"t": 9, "kind": "multikill", "n": 2, "side": "me"}, {**death, "t": 50}])},
        {"t": 240.0, "h": _lol([{"t": 30, "kind": "dragon", "side": "enemy"}])},
        {"t": 300.0, "key": "kill", "side": "me", "h": _lol([{**kill, "t": 5}])},
        {"t": 360.0, "key": "win", "h": _lol([], result="Win", results=[599.0])},
    ]
    got = longchapters.names_for(chaps, "tr", "Viktor")
    assert got[0][0] == "Giriş"
    assert got[1][0] == "İlk kan ve kahkahalar" and "İlk kan bizden" in got[1]
    assert got[2][0] == "Rakipten triple kill" and "Zor dakikalar" in got[2]
    assert got[3] == ["Viktor ile double kill", "Double kill"]  # a big moment is what it is called
    assert got[4] == ["Ejderhayı kaptırıyoruz", "Ejderha onlara gidiyor"]
    assert "Bir skor daha" in got[5] and "Güzel bir skor" in got[5]  # (a kill before it: "another" is true)
    assert got[6][0] == "Zafer bizim"
    names = longchapters.plain_names(chaps, "tr", "Viktor")
    assert len({n.casefold() for n in names}) == len(names)
    # no kill before: nobody says "another one"
    assert "Bir skor daha" not in longchapters.names_for([chaps[0], chaps[5]], "tr")[1]


def test_the_ai_feels_which_true_name_fits_and_writes_only_where_nothing_is_known():
    f = _facts()
    _auto, plan = _plan(f)
    fight = [{"t": 1 + i, "kind": "kill", "side": "ally"} for i in range(3)]
    chaps = [{"t": 0.0, "src": 0.0, "key": "intro"}, {"t": 100.0, "src": 100.0, "h": _lol(fight)}, {"t": 200.0, "src": 200.0},
             {"t": 300.0, "src": 300.0, "mine": "Benim adım"}]

    class M:
        def __init__(self, pick, free):
            self.pick, self.free, self.asked = pick, list(free), []

        def json(self, system, prompt, schema, **kw):
            if "chapters" in schema["properties"]:
                if self.pick is None:
                    raise RuntimeError("no answer")
                self.asked.append(prompt)
                return {"chapters": [{"chapter": n, "feeling": "tense", "name": k} for n, k in self.pick.items()]}
            return {"names": [self.free.pop(0)]}

        def yes_prob(self, *a):
            return 0.9

    words = [{"start": s + i * 0.3, "end": s + i * 0.3 + 0.2, "word": "bugün okulda neler oldu"} for s in range(0, 2400, 20) for i in range(20)]
    m = M({1: 1, 2: 2, 4: 1, 9: 1}, ["🔥 ŞOK OLACAKSIN 🔥", "Okulda bir gün"])
    got = longchapters.write_names(m, chaps, plan, words, "tr")
    assert got == ["Giriş", longchapters.names_for(chaps, "tr")[1][1], "Okulda bir gün", "Benim adım"]
    assert "CHAPTER 4" not in m.asked[0]  # your own name is not up for a vote
    # a claim nobody talked about never gets in; no answer at all: the plain names
    got = longchapters.write_names(M(None, ["Pentakill geldi", "Baron bizim"]), chaps, plan, words, "tr")
    assert got == longchapters.plain_names(chaps, "tr")
    # written again: not the old names
    old = longchapters.write_names(M(None, ["Pentakill", "Pentakill"]), chaps, plan, words, "tr", avoid=got[:2])
    assert not {x for x in old} & set(got[:2]) and old[3] == "Benim adım"


# ===================================================================== the file


FPS = {"60": Fraction(60), "59.94": Fraction(60000, 1001), "30": Fraction(30)}


def _clap_video(path: Path, rate: str, seconds: int, size: str = "640x360") -> None:
    """Every second on the dot one white frame and a 1 kHz blip of 20 ms; a quiet hum all the time."""
    r = FPS[rate]
    vf = f"color=c=0x203040:s={size}:r={r.numerator}/{r.denominator}:d={seconds},drawbox=t=fill:c=white:enable='lt(mod(t+0.0005,1),{float(1 / r):.6f})'"
    af = f"aevalsrc='0.02*sin(2*PI*110*t)+0.5*sin(2*PI*1000*t)*lt(mod(t,1),0.02)':s=48000:d={seconds}"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", vf, "-f", "lavfi", "-i", af, "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "90", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(path)], check=True, timeout=120)


def _project(pid: str, rate: str = "60", seconds: int = 40, words=()) -> Project:
    d = config.workspace_dir() / pid
    d.mkdir(parents=True, exist_ok=True)
    _clap_video(d / "source.mp4", rate, seconds)
    write_json_atomic(d / "meta.json", {"id": pid, "title": pid, "mode": "gaming", "duration": float(seconds), "width": 640,
                                        "height": 360, "fps": float(FPS[rate]), "audio_codec": "aac",
                                        "source": {"type": "file", "value": str(d / "source.mp4")}, "source_file": "source.mp4"})
    segs = [{"start": a, "end": b, "text": w, "words": [{"start": a, "end": b, "word": w, "probability": 0.9}]} for a, b, w in words]
    write_json_atomic(d / "transcript.json", {"language": "en", "segments": segs})
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(d / "source.mp4"), "-ac", "1", "-ar", "16000", str(d / "audio.wav")], check=True)
    return Project(pid, d)


def _cut_plan(fps: Fraction, seconds: float, keep, opening=None) -> dict:
    f = Facts(duration=seconds, fps=fps)
    auto = {"keep": [list(k) for k in keep], "open": opening, "gone": [], "moment": None}
    return longedit.finish(auto, None, f)


def claps(path: Path, size=(64, 36)) -> tuple[list[float], list[float]]:
    """(seconds of every white frame, seconds of every blip) of a finished file."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={size[0]}:{size[1]},format=gray", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    lum = np.frombuffer(raw, np.uint8).reshape(-1, size[0] * size[1]).mean(axis=1)
    pts = [float(x) for x in subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
                                             str(path)], capture_output=True, text=True, check=True).stdout.replace(",", " ").split()]
    assert len(pts) == len(lum)
    y = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                                     capture_output=True, check=True).stdout, "<f4")
    t = np.arange(len(y)) / 48000
    hp = np.abs(np.convolve(y * np.exp(-2j * np.pi * 1000 * t), np.ones(96) / 96, mode="same"))
    on = hp > 0.5 * np.percentile(hp, 99.5)
    edges = np.flatnonzero(on[1:] & ~on[:-1]) / 48000
    blips = [float(e) for i, e in enumerate(edges) if i == 0 or e - edges[i - 1] > 0.3]
    return [pts[i] for i in range(len(lum)) if lum[i] > 150], blips


@pytest.mark.parametrize("rate", list(FPS))
def test_picture_and_sound_stay_together_over_many_cuts(rate):
    p = _project(f"long-sync-{rate.replace('.', '')}", rate)
    keep = [(0.0, 3.61), (4.37, 6.83), (7.51, 7.96), (9.4, 13.33), (15.2, 19.71), (21.15, 22.4), (24.3, 29.9), (31.07, 33.58), (35.4, 39.9)]
    plan = _cut_plan(FPS[rate], 40.0, keep, [9.5, 14.6])
    res = longrender.render(p, plan, "d1")
    out = longrender.out_path(p, "d1")
    assert res["width"] == 1280 and res["height"] == 720 and abs(res["duration"] - plan["duration"]) < 0.02
    white, blips = claps(out)
    assert len(white) >= 30 and abs(len(white) - len(blips)) <= 1
    off = [min(blips, key=lambda b: abs(b - w)) - w for w in white]
    near = [x for x in off if abs(x) < 0.2]
    assert len(near) >= len(white) - 1
    frame = 1 / float(FPS[rate])
    assert max(abs(x) for x in near) <= frame + 0.004, (rate, near)  # never more than the frame a blip falls into
    assert abs(np.mean(near[:8]) - np.mean(near[-8:])) < 0.006  # no drift from the start to the end
    # every frame is the right one: the flashes are where the plan says they are
    want = sorted(x for s in plan["segments"] for t in range(40)
                  if s["fa"] <= (k := round(t * FPS[rate])) < s["fb"] and not _dipped(s, k, FPS[rate])
                  for x in [float((s["out"] + k - s["fa"]) / FPS[rate])])
    assert all(min(abs(w - x) for x in white) <= frame + 0.002 for w in want)
    assert abs(res["lufs"] + 14) < 3.0  # (blips over a faint hum: the peak ceiling holds it back; real streams reach -14)


def _dipped(s: dict, k: int, fps: Fraction) -> bool:
    return (k - s["fa"]) / fps < s["dip_in"] + 0.05 or (s["fb"] - k) / fps < s["dip_out"] + 0.05


def test_one_change_encodes_only_what_is_new():
    p = _project("long-parts", "30")
    keep = [(0.0, 5.0), (8.0, 14.0), (20.0, 26.0)]
    a = longrender.render(p, _cut_plan(FPS["30"], 40.0, keep), "a")
    assert a["encoded"] == 3 and a["reused"] == 0
    b = longrender.render(p, _cut_plan(FPS["30"], 40.0, [*keep, (30.0, 34.0)]), "b")
    assert b["encoded"] == 1 and b["reused"] == 3
    c = longrender.render(p, _cut_plan(FPS["30"], 40.0, keep[:2]), "c")
    assert c["encoded"] == 0 and c["reused"] == 2 and abs(c["duration"] - 11) < 0.05


def test_the_job_steps_back_and_keeps_its_parts():
    p = _project("long-yield", "30")
    plan = _cut_plan(FPS["30"], 40.0, [(0.0, 5.0), (8.0, 14.0), (20.0, 26.0)])
    n = []
    with pytest.raises(longrender.Yielded):
        longrender.render(p, plan, "a", should_yield=lambda: n.append(1) or len(n) > 2)
    assert longrender.render(p, plan, "a")["reused"] == 2


def test_no_click_at_a_cut():
    """A loud 110 Hz tone cut in the middle of a wave: the join is a crossfade, never a jump."""
    p = _project("long-click", "30")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=s=640x360:r=30:d=40", "-f", "lavfi", "-i",
                    "sine=f=110:d=40:r=48000", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "256k",
                    str(p.dir / "source.mp4")], check=True)
    plan = _cut_plan(FPS["30"], 40.0, [(0.0, 5.033), (8.1, 14.0), (20.0, 26.0)])
    y = np.concatenate(list(longsound.joined(Path(p.source_path), plan, longsound.Bleeper([], "off", "classic", 0.1))))
    assert len(y) == longsound.sample_of(plan["frames"], FPS["30"])
    usual = float(np.abs(np.diff(y[48000: 2 * 48000, 0])).max())
    for s in plan["segments"][1:]:
        i = round(s["out"] / 30 * 48000)
        assert float(np.abs(np.diff(y[i - 2000: i + 2000, 0])).max()) < 1.6 * usual


def test_swears_are_bleeped_in_the_long_video_also_across_parts():
    words = [(3.2, 3.6, "hello"), (10.0, 10.5, "fuck"), (12.0, 12.4, "shit"), (30.0, 30.4, "fuck")]
    p = _project("long-bleep", "30", words=words)
    kept = [(2.0, 11.0), (11.5, 20.0)]
    ranges, mode, _sound = longsound.bleeps(p, kept)
    assert mode == "bleep" and len(ranges) == 2  # (the third one is cut out)
    assert ranges[0][0] <= 10.0 and ranges[0][1] >= 10.5 and ranges[1][0] <= 12.0 and ranges[1][1] >= 12.4
    # your own choice for one clip counts here too
    write_json_atomic(p.dir / "highlights.json", {"created_at": "x", "candidates": [
        {"id": "c01", "start": 9.0, "end": 14.0, "peak": 10.0, "rank": 1, "reasons": [], "hype_score": 50}]})
    write_json_atomic(p.dir / "review.json", {"edits": {"c01": {"unbleep": [[12.0, 12.4]], "bleep": [[3.2, 3.6]]}}})
    ranges, _m, _s = longsound.bleeps(p, kept)
    assert [round(a) for a, _b in ranges] == [3, 10]
    b = longsound.Bleeper([(9.95, 10.6)], "bleep", "classic", 0.2)
    whole = b.apply(np.zeros((48000 * 4, 2), np.float32), 8.0)
    split = np.concatenate([b.apply(np.zeros((n, 2), np.float32), 8.0 + at / 48000) for at, n in ((0, 99000), (99000, 93000))])
    assert np.abs(whole - split).max() < 1e-4  # the same bleep, however the sound was read
    assert np.abs(whole[: 93000]).max() == 0 and np.abs(whole[94500: 124000]).max() > 0.25


# ===================================================================== in the app: make, change, share


from test_channel_style import yt  # noqa: E402, F401 - the fake YouTube, signed in


def _until(ok, seconds: float = 90.0):
    import time

    end = time.time() + seconds
    while time.time() < end:
        got = ok()
        if got:
            return got
        time.sleep(0.15)
    raise AssertionError("timed out")


@pytest.fixture
def app_project(monkeypatch):
    from fastapi.testclient import TestClient

    from sharkyclips import fullvideo
    from sharkyclips.web import app as A, longedit_api

    monkeypatch.setattr(A, "llm_available", lambda: False)
    monkeypatch.setattr(longedit_api, "SETTLE_S", 0.0)
    monkeypatch.setattr(longedit_api, "AUTO_MIN_S", 120.0)  # (the test recording has 170 s)
    from sharkyclips.voices import swearscan

    heard: list = []  # the swear check's parts (no speech model in a test)

    def listen(project, ranges=None, merge=False, on_progress=None, **kw):
        assert merge
        heard.extend(ranges)
        had = swearscan.keep_of(project) or {}
        data = {"items": [], "seconds": 0, "ranges": [*(had.get("ranges") or []), *[list(r) for r in ranges]]}
        seen[project.id] = data
        return data

    seen: dict = {}
    monkeypatch.setattr(swearscan, "run_scan", listen)
    monkeypatch.setattr(swearscan, "keep_of", lambda project: seen.get(project.id))
    monkeypatch.setattr(longedit_api, "SCAN_BATCH_S", 60.0)
    old = {k: config.load().get(k) for k in ("long_video", "long_target_min", "long_target_max", "full_upload_default")}
    config.update(long_video="edited", long_target_min=1.0, long_target_max=2.0)
    words = [(a + i * 0.4, a + i * 0.4 + 0.3, "word") for a in (4.0, 40.0, 75.0, 110.0, 150.0) for i in range(12)]
    p = _project("2026-12-13-10-00-00-10aa0001", seconds=170, words=words)
    fullvideo.request(p, True)
    c = TestClient(A.app, base_url="http://127.0.0.1")
    longedit_api.install(A.jobs)  # (the server's start does this)
    c.heard = heard  # type: ignore[attr-defined]
    yield p, c, A
    for j in A.jobs.for_project(p.id):
        A.jobs.cancel(j.id)
    _until(lambda: not [j for j in A.jobs.for_project(p.id) if j.status in ("queued", "running")])  # (nothing writes any more)
    A.jobs.on_finished.remove(longedit_api.on_job_finished)
    cfg = config.load()
    for k, v in old.items():
        cfg.pop(k, None) if v is None else cfg.__setitem__(k, v)
    config.save(cfg)
    from safe_delete import safe_rmtree

    safe_rmtree(p.dir)


def _view(c, p) -> dict:
    r = c.get(f"/api/projects/{p.id}/long")
    assert r.status_code == 200, r.text
    return r.json()


def _ready(c, p) -> dict:
    return _until(lambda: (v := _view(c, p))["job"] is None and v.get("file") and v.get("texts") and v)


def test_made_changed_and_shared_as_a_normal_video(app_project, yt):  # noqa: F811
    p, c, A = app_project
    v = _view(c, p)
    assert v["possible"] and v["picked"] and v["connected"] and not v.get("plan")
    assert c.post(f"/api/projects/{p.id}/long/make", json={}).status_code == 200
    v = _ready(c, p)
    cuts = [x for x in v["plan"]["cuts"] if x["b"] - x["a"] > 3]
    assert cuts and v["plan"]["duration"] < 165
    first = v["file"]["url"]
    # every second that stays was listened to for swears, a minute at a time
    assert len({round(a) for a, b in c.heard}) >= 2
    for k in v["plan"]["kept"]:
        assert not [1 for a, b in longedit.subtract([(k["a"], k["b"])], sorted(c.heard)) if b - a > 0.9], (k, c.heard)
    # what the card plays is the file on the disk, to the byte
    played = c.get(first).content

    # bring one cut back: a longer, other video; undo: the one before, at once
    r = c.post(f"/api/projects/{p.id}/long/edit", json={"do": "restore", "a": cuts[0]["a"], "b": cuts[0]["b"]}).json()
    assert r["plan"]["duration"] > v["plan"]["duration"] + 1 and r["file"] is None and r["plan"]["edits"] == 1
    assert c.get(f"/api/projects/{p.id}/long/video.mp4").status_code >= 400  # never an old cut as the new one
    w = _ready(c, p)
    assert w["file"]["url"] != first and abs(w["file"]["duration"] - r["plan"]["duration"]) < 0.1

    c.post(f"/api/projects/{p.id}/long/edit", json={"do": "undo"})
    v = _ready(c, p)
    assert v["plan"]["edits"] == 0 and v["file"]["url"] == first

    # Share: scheduled, a normal video (never a Short), exactly the file the card played
    played = c.get(first).content
    assert c.post(f"/api/projects/{p.id}/long/share", json={}).status_code == 200
    v = _until(lambda: (x := _view(c, p))["upload"]["status"] == "scheduled" and x)
    vid = v["upload"]["url"].rsplit("/", 1)[1]
    up = yt.videos[vid]
    assert "#shorts" not in (up["snippet"]["title"] + up["snippet"]["description"]).casefold()
    assert up["status"]["privacyStatus"] == "private" and up["status"]["publishAt"]
    from sharkyclips.web import longedit_api

    f = longedit_api.ready_file(p)
    assert f is not None and f.read_bytes() == played
    assert not list(longrender.folder(p).glob("seg_*.mp4"))  # the working parts are gone
    assert not v["picked"]
    assert c.post(f"/api/projects/{p.id}/long/edit", json={"do": "reset"}).status_code >= 400
    assert c.post(f"/api/projects/{p.id}/long/share", json={}).status_code >= 400


def test_share_before_it_is_ready_goes_up_by_itself(app_project, yt):  # noqa: F811
    p, c, A = app_project
    v = c.post(f"/api/projects/{p.id}/long/share", json={}).json()
    assert v["upload"]["share"] and v["upload"]["status"] == "wanted"
    _until(lambda: _view(c, p)["upload"]["status"] == "scheduled", 120)


def test_undo_and_the_tick(app_project, yt):  # noqa: F811
    p, c, A = app_project
    before = len(yt.videos)
    c.post(f"/api/projects/{p.id}/long/make", json={})
    _ready(c, p)
    v = c.post(f"/api/projects/{p.id}/long/share", json={"undo_s": 3}).json()
    assert v["upload"]["share"] and v["upload"]["status"] == "review"
    v = c.post(f"/api/projects/{p.id}/long/unshare").json()
    assert not v["upload"]["share"]
    import time

    time.sleep(3.8)
    assert _view(c, p)["upload"]["status"] == "review" and len(yt.videos) == before
    assert c.post(f"/api/projects/{p.id}/long/pick", json={"on": False}).json()["picked"] is False
    assert _view(c, p)["picked"] is False
    # signed out: nothing is lost, the publish loop sends it after the next sign-in
    from sharkyclips import fullvideo, youtube
    from sharkyclips.web import fullvideo_api, longedit_api

    fullvideo.patch(p, share=True, share_at=0)
    real = youtube.connected
    youtube.connected = lambda: False
    try:
        assert longedit_api.upload_when_ready(p) is False and fullvideo.load(p)["share"]
    finally:
        youtube.connected = real
    assert f"full_share:{p.id}" in fullvideo_api.tick()
    _until(lambda: _view(c, p)["upload"]["status"] == "scheduled")


def test_goes_on_after_a_restart_unless_you_stopped_it(app_project, monkeypatch):
    """The swear check is no saved job: a restart in the middle of it once left the card on "rendering" for good."""
    from sharkyclips.web import longedit_api

    p, c, A = app_project
    asked = []
    monkeypatch.setattr(A, "list_projects", lambda: [p])
    monkeypatch.setattr(longedit_api, "submit_long", lambda pid, **kw: asked.append(pid))
    for status, goes in (("rendering", True), ("planning", True), ("stopped", False), ("failed", False), ("ready", False)):
        longedit_api.patch(p, status=status)
        asked.clear()
        assert longedit_api.go_on() == asked == ([p.id] if goes else []), status
    monkeypatch.undo()

    class Stopped:
        kind, status, project_id, params = "swearscan", "cancelled", p.id, {"long": True}

    longedit_api.patch(p, status="rendering")
    longedit_api.on_job_finished(Stopped)
    assert longedit.load(p)["status"] == "stopped"


def test_an_old_project_is_never_ticked_by_itself(app_project):
    from sharkyclips import fullvideo
    from sharkyclips.web import longedit_api

    p, c, A = app_project
    old = {"status": "wanted", "requested_at": "2026-09-01T10:00:00Z"}
    assert not longedit_api.picked(p, old, False) and longedit_api.picked(p, old, True)
    assert not longedit_api.picked(p, {"status": "skipped"}, True) and not longedit_api.picked(p, {}, False)
    new = {"status": "wanted", "requested_at": fullvideo._iso(fullvideo._now())}
    meta = p.load_meta()
    for seconds, on in ((104.0, False), (2500.0, True)):  # a short recording gets none by itself, so no tick either
        write_json_atomic(p.dir / "meta.json", {**meta, "duration": seconds})
        assert longedit_api.picked(p, new, False) is on
        fullvideo.save(p, new)
        assert _view(c, p)["upload"]["status"] == ("wanted" if on else None)  # short: the card offers "Make it"
    write_json_atomic(p.dir / "meta.json", meta)
    fullvideo.save(p, {"status": "skipped"})
    assert c.post(f"/api/projects/{p.id}/long/pick", json={"on": True}).json()["picked"] is True


def test_it_waits_for_everything_else_in_the_lane(app_project):
    """The clips of another video come first: the long one steps back at once and goes on afterwards."""
    import threading

    from sharkyclips.web import longedit_api

    p, c, A = app_project
    order: list[str] = []
    hold = threading.Event()
    real = longrender.render

    def slow(project, plan, digest, on_progress=None, should_yield=None):
        order.append("long")
        if "clip" not in order:
            A.jobs.submit("render", "gpu", "another", {}, lambda job: order.append("clip"), key="t:another")
            assert should_yield()
            raise longrender.Yielded()
        hold.set()
        return real(project, plan, digest, on_progress=on_progress, should_yield=should_yield)

    longedit_api.longrender.render = slow
    try:
        c.post(f"/api/projects/{p.id}/long/make", json={})
        _until(hold.is_set)
        assert order == ["long", "clip", "long"]
        _ready(c, p)
    finally:
        longedit_api.longrender.render = real


def test_its_swear_check_steps_back_too(app_project, monkeypatch):
    """One part of the deep swear check takes minutes: a new video's clips never wait for the rest of it."""
    from sharkyclips.voices import swearscan

    p, c, A = app_project
    order: list[str] = []
    fake = swearscan.run_scan

    def scan(project, ranges=None, merge=False, on_progress=None, **kw):
        order.append("check")
        if "clip" not in order:
            A.jobs.submit("render", "gpu", "another", {}, lambda job: order.append("clip"), key="t:another2")
        on_progress("rechecking", 0.2)
        order.append("heard")
        return fake(project, ranges=ranges, merge=merge)

    monkeypatch.setattr(swearscan, "run_scan", scan)
    c.post(f"/api/projects/{p.id}/long/make", json={})
    _ready(c, p)
    assert order[:4] == ["check", "clip", "check", "heard"], order


def test_chapter_names_can_be_changed_and_written_again(app_project, yt):  # noqa: F811
    from sharkyclips import fullvideo

    p, c, A = app_project
    c.post(f"/api/projects/{p.id}/long/make", json={})
    v = _ready(c, p)
    ch = v["chapters"]
    assert len(ch) >= 3 and ch[0]["t"] == 0
    url = f"/api/projects/{p.id}/long/chapters"
    v = c.post(url, json={"t": ch[1]["t"], "label": "  Benim   <b>adım "}).json()
    assert v["chapters"][1]["label"] == "Benim badım" and v["chapters"][1]["mine"]
    assert "Benim badım" in fullvideo.load(p)["draft"]["description"]
    assert c.post(url, json={"t": ch[1]["t"], "label": " "}).status_code >= 400
    assert c.post(url, json={"t": 9999, "label": "x"}).status_code >= 400
    assert c.post(url, json={"rewrite": True}).status_code == 200
    v = _ready(c, p)
    assert [x["t"] for x in v["chapters"]] == [x["t"] for x in ch] and v["chapters"][1]["label"] == "Benim badım"
    text = fullvideo.load(p)["draft"]["description"]
    assert all(x["label"] in text for x in v["chapters"]) and len({x["label"] for x in v["chapters"]}) == len(ch)


def test_the_same_recording_never_goes_up_twice_unasked(app_project, yt):  # noqa: F811
    from sharkyclips import fullvideo

    p, c, A = app_project
    c.post(f"/api/projects/{p.id}/long/make", json={})
    assert _ready(c, p)["upload"]["again"] is None
    fullvideo._register({"project_id": "another-project", "source": fullvideo.source_key(p), "video_id": "abc", "title": "T",
                         "url": "https://youtu.be/abc", "uploaded_at": "2026-12-01T10:00:00Z"})
    before = len(yt.videos)
    try:
        v = _view(c, p)
        assert v["upload"]["again"]["url"] == "https://youtu.be/abc" and not v["picked"]
        r = c.post(f"/api/projects/{p.id}/long/share", json={})
        assert r.status_code >= 400 and "already on YouTube" in r.text
        with pytest.raises(Exception, match="already on YouTube"):
            from sharkyclips.web.fullvideo_api import submit_upload

            submit_upload(p.id)
        assert len(yt.videos) == before
        assert c.post(f"/api/projects/{p.id}/long/share", json={"again": True}).status_code == 200  # you said yes
        _until(lambda: _view(c, p)["upload"]["status"] == "scheduled")
        assert len(yt.videos) == before + 1
        assert c.post(f"/api/projects/{p.id}/long/share", json={"again": True}).status_code >= 400  # never this one twice
    finally:
        fullvideo._register({"project_id": "another-project"})


def test_clips_go_up_before_the_long_video(app_project, yt, monkeypatch):  # noqa: F811
    from sharkyclips import fullvideo
    from sharkyclips.web import fullvideo_api

    p, c, A = app_project
    c.post(f"/api/projects/{p.id}/long/make", json={})
    _ready(c, p)
    busy = [1]
    monkeypatch.setattr(fullvideo_api, "clips_waiting", lambda: busy[0])
    monkeypatch.setattr(fullvideo_api, "CLIPS_POLL_S", 0.05)
    c.post(f"/api/projects/{p.id}/long/share", json={})
    _until(lambda: _view(c, p)["upload"]["waits"])
    assert _view(c, p)["upload"]["status"] == "uploading"
    busy[0] = 0
    _until(lambda: _view(c, p)["upload"]["status"] == "scheduled")
    # a restart that can't go on with it asks again later, instead of "uploading" for ever
    fullvideo.patch(p, status="uploading", upload=None, draft={**fullvideo.load(p)["draft"], "publish_at": "2020-01-01T10:00:00Z"})
    assert fullvideo_api.resume_upload(p.id, None, 2) is None
    d = fullvideo.load(p)
    assert d["status"] == "review" and d["share"]
    fullvideo.patch(p, share=False)
