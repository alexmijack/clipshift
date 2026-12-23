"""Video from photos (1.2.72, 1.2.117, 1.2.118): order, undo / redo, EXIF rotation, HEIC / AVIF / huge photos, nobody is
cut off, blurred / dark / double photos, the five kinds, the length and its limit, the words without any AI, the business
and its closing card, upright and wide, the link to the phone and who can't use it, the render, the editor API down to
the Share flow, and that the same photos never go out twice. The browser part (and the live preview against the video)
is e2e/slideshow_check.py."""

from __future__ import annotations

import http.client
import importlib.util
import io
import itertools
import json
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from sharkyclips import config, phonelink as L, photovision as V, slidebiz as B, slideframes as F, slidekinds as K, slideshow as S, slidewords as W
from test_multipost import _client
from test_publishing import _idle, _wait, cfg  # noqa: F401 - fixture

ROOT = Path(__file__).resolve().parents[2]
FF = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(FF is None, reason="ffmpeg not installed")


_shade = itertools.count()


def _jpeg(w: int, h: int, color=None, *, orient: int | None = None, date: str | None = None,
          split: bool = False, fmt: str = "JPEG") -> bytes:
    if color is None:  # every photo another one: the same one twice is refused
        i = next(_shade)
        color = (60 + i * 7 % 180, 40 + i * 13 % 200, 30 + i * 29 % 210)
    img = Image.new("RGB", (w, h), color)
    if split:  # left half red, right half blue: shows which way up a photo was turned
        ImageDraw.Draw(img).rectangle([w // 2, 0, w, h], fill=(0, 0, 255))
        ImageDraw.Draw(img).rectangle([0, 0, w // 2 - 1, h], fill=(255, 0, 0))
    buf = io.BytesIO()
    if fmt == "JPEG":
        exif = Image.Exif()
        if orient:
            exif[274] = orient
        if date:
            exif.get_ifd(0x8769)[36867] = date
        img.save(buf, "JPEG", quality=92, exif=exif.tobytes())
    else:
        img.save(buf, fmt)
    return buf.getvalue()


@pytest.fixture
def show():
    p = S.create("Test slideshow")
    yield p
    config.update(**{B.KEY: None})
    shutil.rmtree(p.dir, ignore_errors=True)  # under the throwaway test workspace (conftest checks)


def _probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,profile,width,height,pix_fmt,r_frame_rate,sample_rate,channels"
                          ":format=duration", "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# ===================================================================== order, undo


def test_order_by_photo_date_then_upload_order(show):
    S.add_photo(show, "c.jpg", _jpeg(40, 30, date="2026:03:03 10:00:00"))
    S.add_photo(show, "nodate1.png", _jpeg(40, 30, fmt="PNG"))
    S.add_photo(show, "a.jpg", _jpeg(40, 30, date="2026:03:01 08:00:00"))
    S.add_photo(show, "nodate2.webp", _jpeg(40, 30, fmt="WEBP"))
    S.add_photo(show, "b.jpg", _jpeg(40, 30), modified_ms=datetime(2026, 3, 2, 12).timestamp() * 1000)
    names = [p["name"] for p in S.active(S.load(show))]
    # EXIF date, else the file's date; no date at all keeps the upload order, at the end
    assert names == ["a.jpg", "b.jpg", "c.jpg", "nodate1.png", "nodate2.webp"]
    data = S.load(show)
    sources = {p["name"]: p["date_source"] for p in S.active(data)}
    assert sources["a.jpg"] == "exif" and sources["b.jpg"] == "file" and sources["nodate1.png"] is None


def test_drag_order_keeps_every_photo_and_date_sort_comes_back(show):
    for i in range(4):
        S.add_photo(show, f"p{i}.jpg", _jpeg(40, 30, date=f"2026:01:0{i + 1} 10:00:00"))
    data = S.load(show)
    ids = [p["id"] for p in S.active(data)]
    # a stale browser: one id missing, one unknown -> nothing is lost, the missing one goes last
    S.apply_order(data, [ids[3], "nope", ids[1], ids[0]])
    assert [p["id"] for p in S.active(data)] == [ids[3], ids[1], ids[0], ids[2]] and data["order_mode"] == "manual"
    S.save(show, data)
    S.add_photo(show, "late.jpg", _jpeg(40, 30, date="2020:01:01 10:00:00"))  # manual order: added at the end
    assert S.active(S.load(show))[-1]["name"] == "late.jpg"
    data = S.sort_by_date(S.load(show))
    assert [p["name"] for p in S.active(data)][0] == "late.jpg" and data["order_mode"] == "date"


def test_undo_and_redo_bring_everything_back(show):
    for i in range(3):
        S.add_photo(show, f"p{i}.jpg", _jpeg(40, 30, date=f"2026:01:0{i + 1} 10:00:00"), batch="one")
    ids = [p["id"] for p in S.active(S.load(show))]
    S.remove_photo(show, ids[1])
    with S.edit(show) as data:
        data["length"] = 12.0
    with S.edit(show) as data:
        S.apply_order(data, [ids[2], ids[0]])
    assert S.step_back(show) and [p["id"] for p in S.active(S.load(show))] == [ids[0], ids[2]]
    assert S.step_back(show) and S.load(show)["length"] is None
    assert S.step_back(show) and [p["id"] for p in S.active(S.load(show))] == ids  # the photo is back in its place
    assert S.step_back(show, redo=True) and len(S.active(S.load(show))) == 2
    with S.edit(show) as data:
        data["outro"] = False
    assert not S.step_back(show, redo=True)  # something new: nothing to redo any more
    assert S.step_back(show) and S.load(show)["outro"] is True
    assert S.step_back(show) and S.step_back(show)  # photos chosen together are one step
    assert S.active(S.load(show)) == [] and not S.step_back(show)


def test_a_hundred_photos_and_not_one_more(show):
    assert S.MAX_PHOTOS == 100
    first = S.add_photo(show, "p.jpg", _jpeg(20, 20))
    data = S.load(show)
    data["photos"] += [{**first, "id": f"{i:010x}", "digest": f"d{i}"} for i in range(S.MAX_PHOTOS - 1)]
    S.save(show, data)
    with pytest.raises(S.ClipShiftError) as e:
        S.add_photo(show, "x.jpg", _jpeg(20, 20))
    assert e.value.code == "photo_full"
    S.remove_photo(show, first["id"])
    S.add_photo(show, "x.jpg", _jpeg(20, 20))
    with pytest.raises(S.ClipShiftError):  # Undo can't go over the limit either
        S.remove_photo(show, first["id"], removed=False)


def test_the_date_in_the_name_of_a_phone_photo():
    """WhatsApp and many phones take the date out of the photo: it is only in the name."""
    for name, want in (("IMG-20260812-WA0007.jpg", "2026-08-12"), ("20260405_181503.jpg", "2026-04-05"), ("Screenshot_2026-01-31-10-20-30.png", "2026-01-31"),
                       ("IMG_1234.jpg", None), ("99999999.jpg", None), ("20261345.jpg", None)):
        got = S.name_date(name)
        assert (got or "")[:10] == (want or ""), (name, got)


def _scene(i: int, w=640, h=480) -> Image.Image:
    rng = np.random.default_rng(i)
    img = Image.fromarray(rng.integers(0, 255, (6, 8, 3), np.uint8)).resize((w, h), Image.Resampling.BICUBIC)
    d = ImageDraw.Draw(img)
    for _ in range(60):
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        d.rectangle([x, y, x + 50, y + 34], fill=tuple(int(v) for v in rng.integers(0, 255, 3)))
    return img


def _put(show, name: str, img: Image.Image, at: str):
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = at
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, exif=exif.tobytes())
    return S.add_photo(show, name, buf.getvalue())["id"]


def test_blurred_dark_and_double_photos_are_found_and_come_back(show):
    ids = [_put(show, f"{i}.jpg", _scene(i), f"2026:05:01 10:{i:02d}:00") for i in range(8)]
    twin = _put(show, "twin.jpg", _scene(2).crop((4, 3, 637, 478)).resize((640, 480)), "2026:05:01 10:02:02")
    soft = _put(show, "soft.jpg", _scene(20).filter(ImageFilter.GaussianBlur(9)), "2026:05:01 10:20:00")
    dark = _put(show, "dark.jpg", _scene(21).point(lambda v: v // 14), "2026:05:01 10:21:00")
    p = S.poor(show, S.load(show))
    assert p["blurry"] == [soft] and p["dark"] == [dark] and len(p["similar"]) == 1 and p["similar"][0] in (twin, ids[2]), p
    assert S.tidy(show, True) == 3 and len(S.active(S.load(show))) == 8
    assert S.step_back(show) and len(S.active(S.load(show))) == 11  # one step brings all of them back


def test_the_best_twenty_keep_their_order_and_come_back(show):
    for i in range(34):
        _put(show, f"{i:02d}.jpg", _scene(i), f"2026:05:01 10:{i:02d}:00")
    before = [p["id"] for p in S.active(S.load(show))]
    S.choose(show, "best")
    got = [p["id"] for p in S.active(S.load(show))]
    assert len(got) == S.BEST == 20 and got == [x for x in before if x in got]
    assert before[0] in got and before[-1] in got  # the first and the last day stay
    assert S.step_back(show) and [p["id"] for p in S.active(S.load(show))] == before


def test_bad_files_and_twins_are_refused_clearly(show):
    for name, data, code in (("clip.mp4", b"12345", None), ("broken.jpg", b"not really a jpeg", "photo_bad"), ("empty.jpg", b"", "photo_bad")):
        with pytest.raises(S.ClipShiftError) as e:
            S.add_photo(show, name, data)
        assert code is None or e.value.code == code
    same = _jpeg(50, 50)
    S.add_photo(show, "a.jpg", same)
    with pytest.raises(S.ClipShiftError) as e:
        S.add_photo(show, "b.jpg", same)
    assert e.value.code == "photo_twice"
    assert S.add_photo(show, "b.jpg", same, twice=True)  # "Add anyway"
    assert not list(S.photos_dir(show).glob("*.part*")) and len(S.active(S.load(show))) == 2


# ===================================================================== picture


def _seat(show, photo, shape="tall", **more):
    w, h = S.size(shape)
    return V.seat(photo["look"], photo["width"], photo["height"], w, h, **more)


def _frame(show, photo, w=270, h=480, shape="tall"):
    return F.compose(S.open_image(S.photos_dir(show) / photo["file"]), _seat(show, photo, shape), w, h)


def test_exif_rotation_is_fixed(show):
    # stored landscape, orientation 6 = shown turned 90 degrees clockwise (a phone held upright)
    photo = S.add_photo(show, "phone.jpg", _jpeg(400, 200, orient=6, split=True))
    assert (photo["width"], photo["height"]) == (200, 400)
    frame = _frame(show, photo)
    top, bottom = frame[150, 135], frame[330, 135]
    assert top[0] > 150 and top[2] < 90, top  # the red left half is on top now
    assert bottom[2] > 150 and bottom[0] < 90, bottom


@pytest.mark.parametrize("size", [(1080, 1920), (1920, 1080), (1000, 1000), (3000, 4000), (1, 1), (7, 5000), (5000, 7),
                                  (37, 23), (1081, 1919), (4032, 3024)])
def test_every_shape_fits_without_stretching_or_black_bars(show, size):
    w, h = size
    photo = S.add_photo(show, f"p{w}x{h}.png", _jpeg(w, h, color=(250, 60, 60), fmt="PNG"))
    for shape, fw, fh in (("tall", 360, 640), ("wide", 640, 360)):
        seat = _seat(show, photo, shape)
        (x0, y0, x1, y1), (_, _, pw, ph) = seat["crop"], seat["place"]
        if min(w, h) > 30:  # same shape: the cut part of the photo has the shape of its place in the frame
            assert ((x1 - x0) * w) / ((y1 - y0) * h) == pytest.approx(pw * fw / (ph * fh), rel=0.02)
        frame = _frame(show, photo, fw, fh, shape)
        assert frame.shape == (fh, fw, 3)
        for y, x in ((8, fw // 2), (fh - 9, fw // 2), (fh // 2, 4), (fh // 2, fw - 5)):
            assert frame[y, x].max() > 15, (shape, y, x, frame[y, x])  # never a black bar


def test_a_photo_of_another_shape_is_still_big(show):
    """A wide photo in the upright video (and the other way round) covers at least about 65% of it; "show it whole" cuts nothing."""
    for (w, h), shape in (((1600, 1067), "tall"), ((1920, 1080), "tall"), ((1600, 1200), "tall"), ((1080, 1920), "wide"), ((1200, 1600), "wide")):
        photo = S.add_photo(show, f"{w}x{h}.jpg", _jpeg(w, h))
        _, _, pw, ph = _seat(show, photo, shape)["place"]
        assert pw * ph >= 0.6, (w, h, shape, pw * ph)
        assert _seat(show, photo, shape, whole=True)["crop"] == [0.0, 0.0, 1.0, 1.0]


def test_nobody_is_cut_off():
    """Faces anywhere in the photo, in every shape: they are whole in the frame, also at the end of the zoom."""
    rng = np.random.default_rng(7)
    for k in range(600):
        w, h = (int(rng.integers(600, 4000)) for _ in range(2))
        boxes = []
        for _ in range(int(rng.integers(1, 6))):
            fw, fh = rng.uniform(0.04, 0.3, 2)
            x, y = rng.uniform(0, 1 - fw), rng.uniform(0, 1 - fh)
            boxes.append([x, y, x + fw, y + fh, "face"])
        lay = V.layout(w, h, boxes, None, ratio=9 / 16 if k % 2 else 16 / 9)
        x0, y0, x1, y1 = lay["crop"]
        for b in boxes:
            assert b[0] >= x0 - 1e-4 and b[2] <= x1 + 1e-4 and b[1] >= y0 - 1e-4 and b[3] <= y1 + 1e-4, (w, h, b, lay)
        framed = V.in_frame(boxes, lay)
        m = V.motion(framed)
        assert 1.0 <= m["z"] <= V.ZOOM + 0.001
        for b in framed:
            for lo, hi, f in ((b[0], b[2], m["fx"]), (b[1], b[3], m["fy"])):
                assert f + (lo - f) * m["z"] >= -0.002 and f + (hi - f) * m["z"] <= 1.002, (b, m)


def test_the_thing_on_the_table_is_not_cut_off():
    """Knitting, a cake, a vase: no model knows it by name, but it stands out from the table (1.2.118)."""
    rng = np.random.default_rng(3)
    for x in (0.02, 0.25, 0.42):
        img = Image.fromarray((np.array([176, 128, 82]) + rng.integers(-9, 10, (800, 600, 1))).astype(np.uint8))
        ImageDraw.Draw(img).rectangle([int(x * 600), 300, int((x + 0.56) * 600), 620], fill=(150, 24, 44))
        look = V.look(img)
        box = next(b for b in look["raw"] if b[4] == "subject")
        assert abs(box[0] - x) < 0.04 and abs(box[2] - x - 0.56) < 0.04, (x, box)
        crop = V.seat(look, 600, 800, 1080, 1920)["crop"]
        assert crop[0] <= x + 0.005 and crop[2] >= x + 0.555, (x, crop)
    wall = Image.new("RGB", (800, 600), (70, 120, 40))
    ImageDraw.Draw(wall).rectangle([0, 0, 800, 170], fill=(200, 205, 215))  # the sky is no thing
    assert V.subject(np.asarray(wall)) is None


def test_heic_photos_open(show):
    """An iPhone-style HEIC (tests/data, made once with pillow-heif): read, dated, turned once."""
    if not S._heif():
        pytest.skip("no HEIC decoder installed (pi-heif)")
    data = (Path(__file__).parent / "data" / "slideshow-tiny.heic").read_bytes()
    photo = S.add_photo(show, "IMG_0001.HEIC", data)
    # stored 300 x 200 with "rotate 90": shown upright as 200 x 300, the red left half on top
    assert (photo["width"], photo["height"]) == (200, 300) and photo["file"].endswith(".jpg")
    assert photo["taken_at"] == "2026-04-05T06:07:08" and photo["date_source"] == "exif"
    assert _seat(show, photo)["low"] is True
    frame = _frame(show, photo, 180, 320)
    assert frame[110, 90][0] > 150 and frame[110, 90][1] < 110, frame[110, 90]
    assert frame[210, 90][1] > 130 and frame[210, 90][0] < 110, frame[210, 90]


def test_a_huge_photo_is_made_smaller_once(show):
    photo = S.add_photo(show, "big.jpg", _jpeg(8200, 6150))  # 50 million pixels
    stored = Image.open(S.photos_dir(show) / photo["file"])
    assert max(stored.size) <= S.WORK_SIDE and stored.size == (photo["width"], photo["height"])
    assert photo["width"] / photo["height"] == pytest.approx(8200 / 6150, abs=0.01)


# ===================================================================== length, texts


def test_by_itself_15_to_60_seconds_and_never_over_the_limit():
    assert S.max_length() <= 180
    for kind in K.KINDS:
        for end in (None, "logo", "card"):
            for n in (4, 5, 10, 20, 50, 100):
                assert 15 <= S.auto_length(n, kind, end) <= 60, (kind, end, n, S.auto_length(n, kind, end))
    for n in (1, 2, 3, 10, 29, 100):
        for end in (None, "logo", "card"):
            for total in (S.min_length(n, end), S.auto_length(n, "memory", end), 73.5, S.max_length()):
                tl = S.timeline(n, total, end)
                segs = tl["segments"]
                assert tl["frames"] == round(total * S.FPS) and len(segs) == n
                assert segs[0]["start"] == 0 and segs[-1]["start"] + segs[-1]["len"] + tl["outro_frames"] == tl["frames"]
                assert all(a["start"] + a["len"] == b["start"] for a, b in zip(segs, segs[1:], strict=False))
                assert max(s["len"] for s in segs) - min(s["len"] for s in segs) <= 1  # shared evenly
    assert S.clean_length(9999, 10, "logo") == S.max_length() and S.clean_length(0, 10, "logo") == S.min_length(10, "logo")
    assert S.clean_length("x", 3, None) is None and S.clean_length(float("nan"), 3, None) is None


def test_before_and_after_open_together_and_after_is_the_end():
    tl = S.timeline(20, 29.0, "card", pair=(0, 19))
    segs = tl["segments"]
    assert (segs[0]["photo"], segs[0]["from"]) == (19, 0) and segs[-1]["photo"] == 19 and segs[-1]["from"] is None
    assert [s["photo"] for s in segs[1:-1]] == list(range(1, 19)) and len(segs) == 20
    assert segs[0]["len"] > 3 * S.FPS and segs[-1]["len"] > 2 * S.FPS > segs[5]["len"]  # the ones in between are fast
    assert segs[-1]["start"] + segs[-1]["len"] == tl["outro_at"] == tl["frames"] - 3 * S.FPS
    assert S.reveal(0.0) < 0.5 < S.reveal(0.5) or S.reveal(0.0) != S.reveal(0.5)  # the divider moves
    two = S.timeline(2, 10.0, None, pair=(0, 1))["segments"]
    assert len(two) == 2 and two[0]["from"] == 0


def test_the_preview_and_the_video_agree_on_every_moment():
    for tl in (S.timeline(5, 14.0, "logo"), S.timeline(5, 14.0, None, pair=(1, 3))):
        for i in range(tl["frames"]):
            assert F.moment(tl, i) is not None
        starts = [s["start"] for s in tl["segments"]]
        assert F.moment(tl, 0)["a"] == 0 and F.moment(tl, starts[3] + tl["xfade"] + 1)["a"] == 3


def test_the_numbers_of_the_preview_are_the_numbers_of_the_video():
    """slideplay.ts is a copy of the Python side: the constants in it are the same (the frames: slideshow_check.py)."""
    ts = (ROOT / "frontend" / "src" / "slideplay.ts").read_text(encoding="utf-8")
    for want in ("0.38", "0.24", "0.62", "4.4", "2.6", str(F.ZOOM_OUT)):
        assert want in ts, want


def test_five_kinds_with_their_signs_in_every_language(show):
    for i in range(4):
        S.add_photo(show, f"{i}.jpg", _jpeg(30, 40, date=f"2026:05:0{i + 1} 10:00:00"))
    data = S.load(show)
    assert K.KINDS == ("steps", "beforeafter", "progress", "product", "memory") and set(K.LOOKS) == set(K.KINDS)
    assert set(K.STEP) == set(K.SIDES) == set(K.DAY) == set(S.LANGS)
    for lang in S.LANGS:
        steps = K.tags(data, "steps", lang)
        assert len(set(steps)) == 4 and "1" in steps[0] and "4" in steps[3], (lang, steps)
        b, *work, a = K.tags(data, "beforeafter", lang)
        assert b and a and len({b, a, *work}) == 3, (lang, b, work, a)
        assert len(set(K.tags(data, "progress", lang))) == 4
        assert not any(K.tags(data, "product", lang)) and not any(K.tags(data, "memory", lang))
        assert F.font_for(lang)
    assert K.tags(data, "steps", "tr")[2] == "Adım 3" and K.SIDES["tr"][0::2] == ("Önce", "Sonra")
    assert [S.upper(x, "tr") for x in ("Önce", "Sonra", "ilk")] == ["ÖNCE", "SONRA", "İLK"] and S.FONT_FILE.is_file()


def test_own_text_wins_and_is_cleaned(show):
    for i in range(2):
        S.add_photo(show, f"{i}.jpg", _jpeg(20, 20))
    with S.edit(show) as data:
        data["kind"] = "steps"
        data["photos"][0]["text"] = S.clean_text("  day {\\an8} 1\n ")
    data = S.load(show)
    out = F.overlays(data, S.timeline_of(data), "en")
    assert [o["text"] for o in out if o["kind"] == "tag"] == ["STEP 1", "STEP 2"]
    note = next(o["text"] for o in out if o["kind"] == "note")
    assert note and "{" not in note and "\\" not in note


def test_no_empty_words_at_the_start(show):
    """"Lovely memories" on everybody's video: without a real text there is none."""
    S.add_photo(show, "a.jpg", _jpeg(40, 30))
    assert S.hook_of(S.load(show)) == ""
    for text, lang in (("Güzel anılar", "tr"), ("Beautiful memories", "en"), ("Schöne Erinnerungen", "de")):
        assert W.generic_hook(text, lang), text
    assert not W.generic_hook("Çukurdan havuza 3 ayda", "tr")


def test_the_text_at_the_start_keeps_off_the_faces():
    tl = S.timeline(1, 5.0, None)

    def place(box):
        data = {**S.defaults(), "kind": "memory", "hook_text": "A lovely day out",
                "photos": [{"id": "a", "width": 1080, "height": 1920, "look": {"raw": [[*box, "face"]], "cols": None, "rows": None}}]}
        return next(o["place"] for o in F.overlays(data, tl, "en") if o["kind"] == "hook")

    assert place([0.3, 0.1, 0.6, 0.3]) == "low"
    assert place([0.3, 0.55, 0.7, 0.75]) == "top"


def _ink(show, o, lang, shape="tall"):
    o = {"place": "top", "y": 0, "side": None, "start": 0, "end": 60, **o}
    o["key"] = f"t{abs(hash((o['kind'], o['text'], o['place'], o['side'], lang, shape)))}"
    return Image.open(F.overlay_png(show, o, lang, shape)).convert("RGBA").getchannel("A").point(lambda a: 255 if a > 90 else 0)


@needs_ffmpeg
def test_text_stays_between_the_buttons_of_the_platforms(show):
    for lang, text in (("en", "The longest words that somebody could write at the very start"), ("ja", "家族みんなで過ごした楽しい夏の一日の思い出です"), ("ar", "يوم جميل مع العائلة")):
        for place in ("top", "low"):
            box = _ink(show, {"kind": "hook", "text": text[:S.HOOK_MAX], "place": place}, lang).getbbox()
            assert box and box[0] >= S.SAFE["left"] and box[2] <= S.W - S.SAFE["right"] + 30, (lang, place, box)
            assert box[1] >= S.SAFE["top"] and box[3] <= S.H - S.SAFE["bottom"] + 30, (lang, place, box)
    for lang in S.LANGS:
        for kind, text, side in (("tag", K.STEP[lang].format(n=100), None), ("side", K.SIDES[lang][0], "before"), ("side", K.SIDES[lang][2], "after")):
            for shape in S.SHAPES:
                w, h = S.size(shape)
                box = _ink(show, {"kind": kind, "text": S.upper(text, lang), "side": side}, lang, shape).getbbox()
                right = w - (S.SAFE["right"] - 30 if shape == "tall" else 0)
                assert box and box[0] >= 10 and box[2] <= right and box[1] >= 40 and box[3] < h * 0.6, (lang, kind, shape, box)


def test_no_letters_are_smaller_than_54_px():
    """1.2.119: people read the video on a phone. An ASS size is the whole line, the letters (em) are smaller."""
    TTFont = pytest.importorskip("fontTools.ttLib").TTFont
    f = TTFont(str(next(Path(S.__file__).parent.rglob("ArchivoSC-ExtraBold.ttf"))))
    part = f["head"].unitsPerEm / (f["OS/2"].usWinAscent + f["OS/2"].usWinDescent)
    for lang, shape in itertools.product(S.LANGS, S.SHAPES):
        g, k = F.geo(shape), part if F.font_for(lang) == S.FONT_NAME else F.LETTERS / F._px(F.LETTERS, lang)
        for text in ("Kol", "Ribbing in the round", "x" * S.TEXT_MAX):
            for size in (F._note_size(text, lang, g)[0], F._hook_size(text, lang, g)[0], F._sign_size(text, 300, lang)):
                assert size * k >= F.LETTERS - 1, (lang, shape, text, size * k)


@needs_ffmpeg
def test_the_longest_words_stay_in_the_safe_area(show):
    for lang, text in (("en", "Pick up the stitches around the collar and knit the last row"), ("de", "Die Maschen am Halsausschnitt aufnehmen und ringsum stricken"),
                       ("ru", "Набираем петли по вырезу горловины и вяжем последний ряд"), ("zh", "沿着领口挑针并完成最后一行的编织工作")):
        for place, y in (("top", F.TAG_H), ("low", 0)):
            box = _ink(show, {"kind": "note", "text": text, "place": place, "y": y}, lang).getbbox()
            assert box and box[0] >= S.SAFE["left"] and box[2] <= S.W - S.SAFE["right"] + 30, (lang, place, box)
            assert box[1] >= S.SAFE["top"] and box[3] <= S.H - S.SAFE["bottom"] + 30, (lang, place, box)


@needs_ffmpeg
def test_the_sign_stays_over_long_words_further_down(show):
    data = {**S.defaults(), "kind": "steps", "hook": False, "photos": [
        {"id": k, "width": 1080, "height": 1920, "text": "Pick up the stitches around the collar and knit the last row",
         "look": {"raw": [[0.2, 0.1, 0.8, 0.4, "face"]], "cols": None, "rows": None}} for k in "ab"]}
    two = [o for o in F.overlays(data, S.timeline(2, 8.0, None), "en") if o["start"] < 60 and o["kind"] in ("tag", "note")][:2]
    assert {o["place"] for o in two} == {"low"}
    tag, words = (_ink(show, next(o for o in two if o["kind"] == k), "en").getbbox() for k in ("tag", "note"))
    assert tag[3] <= words[1] and tag[1] >= S.SAFE["top"], (tag, words)


def test_a_lesson_takes_its_best_steps_by_itself(show):
    for i in range(26):
        S.add_photo(show, f"IMG_{i}.jpg", _jpeg(40, 30, date=f"2026:07:01 10:{i:02d}:00"))
    with S.edit(show) as data:
        data["kind"] = "steps"
    assert S.many(S.load(show)) == {"ask": False, "auto": True, "best": 20, "advice": "best", "how": None}
    first, last = (S.active(S.load(show))[k]["id"] for k in (0, -1))
    S.choose(show, "best")
    live = S.active(S.load(show))
    assert len(live) == 20 and live[0]["id"] == first and live[-1]["id"] == last and not S.many(S.load(show))["auto"]
    S.choose(show, "all")  # the way back stays, and nothing is taken out again
    assert len(S.active(S.load(show))) == 26 and not S.many(S.load(show))["auto"]
    assert S.step_back(show) and S.step_back(show)  # undo goes past it, and it is not done a second time
    assert len(S.active(S.load(show))) == 26 and not S.many(S.load(show))["auto"]
    with S.edit(show) as data:
        data["kind"], data["many"] = "beforeafter", None
    assert not S.many(S.load(show))["auto"] and S.advice(S.load(show)) == "all"


@pytest.mark.parametrize("gap", [False, True])
def test_words_on_every_step_or_on_none(show, monkeypatch, gap):
    """1.2.119: words on some steps only, or the same words twice, look like a mistake."""
    from contextlib import nullcontext

    from sharkyclips import llm

    said = ["Cast on the stitches", "Knit the ribbing", "Start the pattern band", "Shape the sleeves", "Sew the buttons on"]
    for i in range(len(said)):
        S.add_photo(show, f"IMG_{i}.jpg", _jpeg(40, 30, date=f"2026:07:01 10:{i:02d}:00"))
    with S.edit(show) as data:
        data["kind"] = "steps"

    class Model:
        asked = 0

        def json(self, system, ask, schema, **kw):
            if "photos" in schema["properties"]:
                return {"photos": [{"new": x} for x in said]}
            Model.asked += 1
            n = schema["properties"]["steps"]["minItems"]
            if Model.asked == 1:  # the third step gets the words of the second one
                return {"steps": [[x] * 3 for x in [said[0], said[1], said[1], said[3], said[4]]]}
            assert n == 1
            return {"steps": [[said[0] if gap else said[2]] * 3]}

        def yes_prob(self, *a):
            return 0.9

    monkeypatch.setattr(W, "_eyes_ready", lambda stage: "m")
    monkeypatch.setattr(W, "writer", lambda eye: "m")
    monkeypatch.setattr(llm, "session", lambda *a, **kw: nullcontext(Model()))
    monkeypatch.setattr(S, "language_of", lambda *a: "en")
    assert W.captions(show) == (0 if gap else 5)
    texts = [p.get("text") or "" for p in S.active(S.load(show))]
    assert texts == ([""] * 5 if gap else said)


@needs_ffmpeg
def test_arabic_letters_join_and_go_from_right_to_left(show):
    """A gap between the letters took the words apart and turned them around (1.2.118): the sign is one joined word."""
    ass = F._text_ass({"kind": "side", "text": "قبل", "place": "top", "y": 0, "side": "before"}, "ar", "tall")
    assert F.SIGN.format(gap=0) in ass and ",-1\n" in ass
    white = _ink(show, {"kind": "note", "text": "قبل"}, "ar")
    cols = np.asarray(white).max(axis=0) > 0
    assert int(np.diff(cols.astype(int)).clip(0).sum()) == 1, "the letters are apart"


def test_words_without_any_ai_in_every_language(show):
    from sharkyclips.titles import locales

    for i in range(3):
        S.add_photo(show, f"IMG_{i}.jpg", _jpeg(40, 30, date=f"2026:07:0{i + 1} 10:00:00"))
    for lang, kind in itertools.product(S.LANGS, K.KINDS):
        t = W.plain({**S.load(show), "kind": kind}, lang)
        assert len(set(t["titles"])) >= 3 and t["description"] and t["hashtags"] and t["tags"], (lang, kind, t)
        assert not any(locales.wrong_language(x, lang) for x in t["titles"]), (lang, kind, t["titles"])
        assert not any("IMG" in x for x in t["titles"])


def test_the_words_of_the_two_crafts_and_who_did_the_work():
    """The small model says "sewing" for knitting and "you knitted it" about the user's own work (1.2.118)."""
    for table in (W.CRAFTS, W.CRAFT_TAGS):
        for _, words in table:
            assert set(words) == set(S.LANGS) and all(v.strip() for v in words.values())
    assert "ilmek atmak" in W.craft_words("red knitted pants", "tr") and W.craft_words("a birthday cake", "tr") == ""
    assert W.craft_tags("building a swimming pool", "tr") == ["havuz", "havuzinşaatı"] and W.craft_tags("a cake", "en") == []
    assert W.craft_title("building a swimming pool", "tr", "beforeafter") == "Havuz yapımı: önce ve sonra"
    assert W.craft_title("red knitted pants", "tr", "steps") == "Adım adım örgü" and W.craft_title("a cake", "tr", "steps") == ""
    for lang, kind in itertools.product(S.LANGS, ("steps", "beforeafter", "progress")):
        assert W.craft_title("knitting a scarf", lang, kind) and W.craft_title("concrete work", lang, kind)
    assert W.title_problem("Kırmızı pantolonu adım adım ördün", "tr") and W.title_problem("Havuzu nasıl yaptınız", "tr")
    for good in ("Kırmızı pantolonu ilmek ilmek ördüm", "Bahçede havuz yaptık", "Bu işi yapan bir kadın"):
        assert not W.title_problem(good, "tr"), good


def test_the_users_words_stay_long_enough_to_read_them(show):
    for i in range(40):
        S.add_photo(show, f"{i}.jpg", _jpeg(30, 40))
    with S.edit(show) as data:
        data["kind"], data["length"] = "steps", 40.0
        S.active(data)[3]["text"], S.active(data)[20]["text"], S.active(data)[21]["text"] = "Beton döktük", "Sıva", "Seramik"
    data = S.load(show)
    a, b, c = (o for o in F.overlays(data, S.timeline_of(data), "tr") if o["kind"] == "note")
    assert a["end"] - a["start"] >= 2 * S.FPS and b["end"] < c["start"] and c["end"] - c["start"] >= 2 * S.FPS


def test_words_fall_back_when_the_model_fails(show, monkeypatch):
    S.add_photo(show, "a.jpg", _jpeg(40, 30))

    def broken(*_a, **_k):
        raise S.ClipShiftError("no model")

    monkeypatch.setattr(W, "eyes", broken)
    with pytest.raises(S.ClipShiftError):
        W.write(show)
    t = W.final(show, S.load(show))
    assert len(t["titles"]) >= 3 and t["title"]


def test_outro_uses_the_logo_geometry_of_the_app():
    spec = importlib.util.spec_from_file_location("make_icons", ROOT / "installer" / "make_icons.py")
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert (S.CS_C, S.CS_S) == (mi.CS_C, mi.CS_S)
    assert (S.TILE_INSET, S.TILE_R, S.EDGE_W) == (mi.TILE_INSET, mi.TILE_R, mi.EDGE_W)
    assert (S.MARK_A, S.MARK_B, S.MARK_C, S.MARK_INK, S.NAVY) == (
        mi.MARK_A, mi.MARK_B, mi.MARK_C, mi.MARK_INK, mi.NAVY)


def test_outro_animates_and_ends_on_a_clean_logo():
    first, mid, last = (S.outro_frame(t, 216, 384) for t in (0.0, 0.5, S.OUTRO_S - 1 / S.FPS))

    def white(img) -> int:  # the fin and the wordmark (the background is navy)
        return int((np.asarray(img).min(axis=2) > 235).sum())

    assert white(first) == 0 and white(last) > 1000 and 0 < white(mid)  # it moves, the logo lands
    assert first.getpixel((5, 5)) == last.getpixel((5, 5))  # same deep-water background


# ===================================================================== the business


def _logo(color=(20, 110, 190, 255)) -> Path:
    img = Image.new("RGBA", (500, 500), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((100, 100, 400, 400), fill=color)
    B.folder().mkdir(parents=True, exist_ok=True)
    part = B.folder() / f"upload_{next(_shade)}.part"
    img.save(part, "PNG")
    return part


def test_the_business_is_typed_once_and_cleaned(show):
    assert not B.card_on() and not B.mark_on() and B.line("tr") == ""
    b = B.save({"name": " Mavi  Havuz ", "phone": "0532 000 00 00 <b>", "instagram": "https://www.instagram.com/mavi.havuz/?igsh=x", "city": "Antalya"})
    assert (b["name"], b["phone"], b["instagram"], b["city"]) == ("Mavi Havuz", "0532 000 00 00", "mavi.havuz", "Antalya")
    assert B.card_on() and not B.mark_on()  # no logo yet
    B.set_logo(_logo())
    with Image.open(B.logo_file(B.load())) as im:
        assert im.size == (301, 301) and im.mode == "RGBA"  # the empty edges are gone
    S.add_photo(show, "a.jpg", _jpeg(40, 30))
    data = S.load(show)
    assert B.mark_on() and S.end_of(data) == "card" and S.timeline_of(data)["outro_frames"] == 3 * S.FPS
    assert any(o["kind"] == "mark" for o in F.overlays(data, S.timeline_of(data), "tr"))
    t = W.final(show, {**data, "language": "tr"})
    assert "arayın: 0532 000 00 00" in t["description"] and "@mavi.havuz" in t["description"] and "#antalya" in [h.lower() for h in t["hashtags"]]
    B.save({"card": False, "mark": False})
    assert S.end_of(data) == "logo" and not any(o["kind"] == "mark" for o in F.overlays(data, S.timeline_of(data), "tr"))
    B.save({"logo": None})
    assert B.load()["logo"] is None and B.load()["phone"] == "0532 000 00 00"


def test_a_field_and_the_logo_saved_at_the_same_moment_both_stay(show):
    """1.2.118: the answer with the last field came after the logo and took it away."""
    for k in range(12):
        B.save({"logo": None, "city": ""})
        part = _logo((k * 20, 90, 200, 255))
        jobs = [threading.Thread(target=B.set_logo, args=(part,)), *(threading.Thread(target=B.save, args=({"city": f"City {k}"},)) for _ in range(3))]
        [j.start() for j in jobs]
        [j.join() for j in jobs]
        part.unlink(missing_ok=True)
        assert B.load()["logo"] and B.load()["city"] == f"City {k}"


@needs_ffmpeg
def test_the_closing_card_is_readable(show):
    S.add_photo(show, "a.jpg", _jpeg(1200, 900, color=(255, 255, 255)))  # the worst photo behind white letters
    B.save({"name": "Örgü Atölyesi", "phone": "0532 000 00 00", "city": "İzmir"})
    B.set_logo(_logo())
    for shape in S.SHAPES:
        with Image.open(F.card_file(show, S.load(show), "tr", shape)) as im:
            assert im.size == S.size(shape)
            a = np.asarray(im.convert("L"), float)
        assert np.median(a) < 95 and (a > 225).mean() > 0.004, shape  # dark behind, white letters on it


# ===================================================================== the phone


def _ask(url: str, method="GET", path="", body=None, headers=None):
    host, _, rest = url.removeprefix("http://").partition("/")
    c = http.client.HTTPConnection(host, timeout=10)
    c.request(method, "/" + rest + path, body=body, headers=headers or {})
    r = c.getresponse()
    out = (r.status, r.read(), dict(r.getheaders()))
    c.close()
    return out


def _key(url: str) -> tuple[str, dict]:
    code, page, heads = _ask(url)
    assert code == 200
    cookie = heads["Set-Cookie"].split(";")[0]
    assert "HttpOnly" in heads["Set-Cookie"] and "SameSite=Strict" in heads["Set-Cookie"] and b"sharkyclips" in page.lower()
    return "/" + cookie.split("=", 1)[1], {"Cookie": cookie}


@pytest.fixture
def lan(monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_PHONE_LINK_IP", "127.0.0.1")


def test_the_phone_sends_photos_and_nobody_else(show, lan):
    v = L.start(show, "photos")
    try:
        assert v["open"] and v["qr"]["size"] > 25 and not v["seen"]
        assert _ask(v["url"][:-1] + "x")[0] == 404  # a guessed code
        assert _ask(v["url"], headers={"Host": "evil.example"})[0] == 403  # a page in the browser that points here
        base = v["url"].rsplit("/t/", 1)[0]
        for path in ("/", "/api/projects", "/t", "/api/config"):  # nothing of the app itself can be reached
            assert _ask(base + path)[0] == 404, path
        key, _ = _key(v["url"])
        csp = _ask(v["url"])[2]["Content-Security-Policy"]
        assert "default-src 'none'" in csp and "connect-src 'self'" in csp
        assert L.status(show)["seen"]
        good = _jpeg(60, 80, date="2026:02:01 10:00:00")
        code, body, _ = _ask(v["url"], "PUT", f"{key}/photo?name=IMG_1.jpg", good)
        assert code == 200 and json.loads(body)["ok"] and len(S.active(S.load(show))) == 1
        assert json.loads(_ask(v["url"], "PUT", f"{key}/photo?name=IMG_1.jpg", good)[1])["ok"]  # sent twice: one photo
        bad = json.loads(_ask(v["url"], "PUT", f"{key}/photo?name=../../x.jpg", b"no photo")[1])
        assert not bad["ok"] and L.status(show)["failed"][0]["name"] == "x.jpg" and len(S.active(S.load(show))) == 1
        assert _ask(v["url"], "PUT", "/another-key/photo?name=a.jpg", good)[0] == 410
        assert _ask(v["url"])[0] == 410  # a second phone with the same code
        assert _ask(v["url"], path=f"{key}/video.mp4")[0] == 404  # this link only takes photos
        assert not list(S.photos_dir(show).glob("*.part*"))
        again = L.start(show, "photos")
        with pytest.raises(OSError):  # a new code: the old one is over
            _ask(v["url"])
        assert again["url"] != v["url"] and L.status(show)["open"]
    finally:
        L.stop(show)
    assert L.status(show) == {"open": False}


def test_the_phone_gets_the_video_whole_or_in_parts(show, lan, tmp_path):
    video, cover = tmp_path / "v.mp4", tmp_path / "c.jpg"
    video.write_bytes(bytes(range(256)) * 900)
    cover.write_bytes(_jpeg(20, 20))
    v = L.start(show, "video", {"video": video, "cover": cover, "text": "Önce ve sonra </textarea><script>x</script>", "name": "Önce.mp4"})
    try:
        page = _ask(v["url"])[1].decode()
        assert "<script>x" not in page and "instagram" in page.lower() and "tiktok" in page.lower()
    finally:
        L.stop(show)
    v = L.start(show, "video", {"video": video, "cover": cover, "text": "x", "name": "Önce.mp4"})
    try:
        key, _ = _key(v["url"])
        code, body, heads = _ask(v["url"], path=f"{key}/video.mp4", headers={"Range": "bytes=100-199"})
        assert code == 206 and body == video.read_bytes()[100:200] and heads["Content-Range"] == f"bytes 100-199/{video.stat().st_size}"
        assert _ask(v["url"], path=f"{key}/video.mp4", headers={"Range": "bytes=99999999-"})[0] == 416 and not L.status(show)["saved"]
        code, body, heads = _ask(v["url"], path=f"{key}/video.mp4?save=1")
        assert code == 200 and body == video.read_bytes() and heads["Content-Disposition"].startswith("attachment") and L.status(show)["saved"]
        assert _ask(v["url"], "PUT", f"{key}/photo?name=a.jpg", _jpeg(20, 20))[0] == 413  # and takes nothing
    finally:
        L.stop(show)


def test_no_home_network_is_said_clearly(show, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_PHONE_LINK_IP", "")
    with pytest.raises(S.ClipShiftError) as e:
        L.start(show, "photos")
    assert e.value.code == "no_network" and L.status(show) == {"open": False}


def test_the_phone_pages_speak_every_language():
    for lang in S.LANGS:
        t = L.words(lang)
        assert set(t) >= set(L.KEYS) and all(str(t[k]).strip() for k in L.KEYS), lang


# ===================================================================== render


@needs_ffmpeg
@pytest.mark.parametrize("transition", S.TRANSITIONS)
def test_render_every_transition(show, tmp_path, transition):
    for i, size in enumerate(((600, 900), (900, 600), (700, 700))):
        S.add_photo(show, f"{i}.jpg", _jpeg(*size, color=[(230, 60, 60), (60, 200, 60), (60, 60, 230)][i], date=f"2026:01:0{i + 1} 10:00:00"))
    with S.edit(show) as data:
        data.update(transition=transition, hook_text="Hello", kind="memory")
    r = F.render(show, tmp_path / "out.mp4", preview=True)
    info = _probe(tmp_path / "out.mp4")
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert v["codec_name"] == "h264" and v["r_frame_rate"] == "30/1" and v["pix_fmt"] == "yuv420p"
    want = S.length_of(S.load(show))
    assert r["duration"] == want and float(info["format"]["duration"]) == pytest.approx(want, abs=0.06)


@needs_ffmpeg
def test_full_size_video_is_what_the_platforms_want(show, monkeypatch, tmp_path):
    from sharkyclips import render as R, shortsfmt

    monkeypatch.setattr(R, "pick_encoder", lambda: (R.ENCODERS["libx264"], []))
    S.add_photo(show, "a.jpg", _jpeg(1200, 1600))
    for shape in S.SHAPES:
        out = tmp_path / f"{shape}.mp4"
        F.render(show, out, shape=shape)
        info = {s["codec_type"]: s for s in _probe(out)["streams"]}
        assert (info["video"]["codec_name"], info["video"]["width"], info["video"]["height"]) == ("h264", *S.size(shape))
        assert info["audio"]["codec_name"] == "aac" and shortsfmt.probe(out)  # (silent: the music comes in the app)


def test_no_photo_is_a_clear_error(show, tmp_path):
    with pytest.raises(S.ClipShiftError) as e:
        F.render(show, tmp_path / "x.mp4")
    assert e.value.code == "no_photos"


# ===================================================================== API


def _up(c, pid: str, name: str, body: bytes, more: str = ""):
    return c.put(f"/api/slideshow/{pid}/photos?filename={name}{more}", content=body, headers={"Content-Type": "application/octet-stream"})


@needs_ffmpeg
def test_api_from_photos_to_the_share_board(cfg, monkeypatch):  # noqa: F811
    from sharkyclips import render as R
    from sharkyclips.project import get_project
    from sharkyclips.web import multipost as M, slideshow_api as SA

    monkeypatch.setattr(R, "pick_encoder", lambda: (R.ENCODERS["libx264"], []))
    monkeypatch.setattr(S, "W", 216)  # small pictures: this test is about the steps
    monkeypatch.setattr(S, "H", 384)
    monkeypatch.setattr(SA, "WAIT_FOR_WORDS_S", 1.0)
    config.update(llm_enabled=False)
    c = _client()
    pid = c.post("/api/slideshow", json={"title": "Kitchen"}).json()["id"]
    twin = c.post("/api/slideshow", json={}).json()["id"]
    assert pid.startswith(S.ID_PREFIX)
    for p in (pid, twin):  # other tests leave another content language set
        S.save(get_project(p), {**S.load(get_project(p)), "language": "en"})
    photos = [_jpeg(w, h, date=f"2026:02:0{3 - i} 10:00:00") for i, (w, h) in enumerate([(600, 800), (800, 600), (500, 500)])]
    try:
        for i, b in enumerate(photos):
            assert _up(c, pid, f"p{i}.jpg", b).status_code == 200
        assert _up(c, pid, "x.gif", b"GIF89a").status_code == 400
        assert _up(c, pid, "again.jpg", photos[0]).json()["code"] == "photo_twice"
        v = c.get(f"/api/slideshow/{pid}").json()
        assert [p["name"] for p in v["photos"]] == ["p2.jpg", "p1.jpg", "p0.jpg"]  # by date
        usual = v["length"]["total"]
        assert v["timeline"]["frames"] == usual * S.FPS and len(v["words"]["titles"]) >= 3 and "music" not in v
        assert c.put(f"/api/slideshow/{pid}/song?filename=a.mp3", content=b"x").status_code in (404, 405)  # no music to choose
        ids = [p["id"] for p in v["photos"]]
        for what in ("thumb", "view"):
            assert c.get(f"/api/slideshow/{pid}/photos/{ids[0]}/{what}").status_code == 200
        v = c.put(f"/api/slideshow/{pid}", json={"order": ids[::-1], "length": 500, "transition": "slide", "kind": "steps", "format": "both",
                                                  "texts": {ids[1]: "Day 3"}, "hook_text": "Our kitchen"}).json()
        assert [p["id"] for p in v["photos"]] == ids[::-1] and v["length"]["total"] == v["length"]["max"] <= 180
        assert set(v["frames"]) == {"tall", "wide"} and v["kind"]["value"] == "steps" and v["hook_text"] == "Our kitchen"
        for shape in v["frames"]:
            seen = v["frames"][shape]["overlays"]
            assert {"Day 3", "STEP 1"} <= {o["text"] for o in seen}
            assert all(c.get(f"/api/slideshow/{pid}/text/{o['key']}.png?shape={shape}").status_code == 200 for o in seen)
        v = c.post(f"/api/slideshow/{pid}/undo").json()
        assert v["length"]["total"] == usual and v["redo"] == 1 and [p["id"] for p in v["photos"]] == ids
        v = c.post(f"/api/slideshow/{pid}/photos/{ids[0]}/remove").json()
        assert len(v["photos"]) == 2
        v = c.post(f"/api/slideshow/{pid}/photos/{ids[0]}/restore").json()
        assert len(v["photos"]) == 3
        # a stream project's lists don't show slideshows (they have their own)
        assert pid not in [p["id"] for p in c.get("/api/projects").json()]
        assert pid not in [p["id"] for p in c.get("/api/easy/projects").json()]
        listed = c.get("/api/slideshow").json()
        assert pid in [r["id"] for r in listed["rows"]] and listed["guide"] is True
        assert c.post("/api/slideshow/guide", json={"hidden": True}).json() == {"guide": False}
        j = c.post(f"/api/slideshow/{pid}/export").json()
        assert j["kind"] == "slideshow_export" and j["lane"] == "share"
        _wait(_idle, 200)
        v = c.get(f"/api/slideshow/{pid}").json()
        assert v["exports"]["tall"]["fresh"] and v["exports"]["tall"]["duration"] == usual, v["jobs"]
        assert v["hook_text"] == ""  # nothing real to say: no empty words at the start
        whole = "We walked by the sea until the sun went down, and then we all sat together on the sand and talked until late. A lovely day."
        c.put(f"/api/slideshow/{pid}", json={"own": {"description": whole}})
        cand = S.read_json(get_project(pid).dir / "highlights.json")["candidates"][0]
        for platform in ("reels", "tiktok"):  # the sentences go out whole, never "until…"
            assert whole in M.social_caption(get_project(pid), cand, platform)
        c.put(f"/api/slideshow/{pid}", json={"own": {"description": None}})
        late = S.load(get_project(pid))  # texts that come after the video was made: new titles, the same video
        S.save(get_project(pid), {**late, "words": {"titles": ["A", "B", "C"], "hook": "Something else", "lang": "en"}})
        v = c.get(f"/api/slideshow/{pid}").json()
        assert v["hook_text"] == "" and v["exports"]["tall"]["fresh"]
        S.save(get_project(pid), late)
        title = v["words"]["titles"][1]
        v = c.put(f"/api/slideshow/{pid}", json={"pick": title}).json()
        assert v["words"]["title"] == title and v["exports"]["tall"]["fresh"]  # a title never makes the video again
        assert c.get(f"/api/slideshow/{pid}/video.mp4").status_code == 200
        # the normal Share board: one clip, the finished video, nothing shared yet
        b = c.get(f"/api/share/{pid}").json()
        assert [x["id"] for x in b["clips"]] == [S.CID] and b["clips"][0]["video"]["kind"] == "clip"
        assert b["clips"][0]["status"]["kind"] == "not_shared" and b["kind"] == "slideshow"
        assert c.get(f"/api/projects/{pid}/frame.jpg?t=1.0&w=640").status_code == 200  # the card's picture
        pv = c.get(f"/api/publish/{pid}/{S.CID}?platforms=youtube,tiktok,reels").json()
        assert pv["drafts"]["youtube"]["title"] == title and "#" in pv["drafts"]["tiktok"]["caption"]
        assert pv["source"] == "clip" and pv["ready"]
        # "I'll add music myself": these two wait for the user, whatever is connected
        body = {"clips": [S.CID], "platforms": [], "everywhere": True, "by_hand": ["reels", "tiktok"]}
        rows = {x["platform"]: x for x in c.post(f"/api/share/{pid}/plan", json=body).json()["rows"][0]["platforms"]}
        assert {"reels", "tiktok"} <= set(rows) and all(rows[p].get("by_hand") for p in ("reels", "tiktok")), rows
        # the same photos in another slideshow: not sent a second time where the first one is out
        for i, b in enumerate(photos[::-1]):
            assert _up(c, twin, f"q{i}.jpg", b).status_code == 200
        assert [p.id for p in S.twins(get_project(twin))] == [pid]
        c.post(f"/api/slideshow/{twin}/export")
        _wait(_idle, 200)
        real = M.clip_states
        monkeypatch.setattr(M, "clip_states", lambda p, cid: {**real(p, cid), "tiktok": {"status": "published", "url": "https://tt/1"}}
                            if p.id == pid else real(p, cid))
        row = c.post(f"/api/share/{twin}/plan", json=body).json()["rows"][0]
        assert [x["platform"] for x in row["already"] if x.get("twin")] == ["tiktok"]
        assert "tiktok" not in [x["platform"] for x in row["platforms"]]
        # 1.2.119: the first one went to the phone = the twin never goes to Instagram / TikTok by itself either
        assert c.get(f"/api/slideshow/{twin}").json()["phone_sent"] is None
        S.save(get_project(pid), {**S.load(get_project(pid)), "phone_sent": "2026-12-21T00:00:00+00:00"})
        assert c.get(f"/api/slideshow/{twin}").json()["phone_sent"] == "2026-12-21T00:00:00+00:00"
        assert pid not in [o["project_id"] for o in c.get("/api/queue/accepted").json()]  # never in "Render all accepted"
        # changing the video makes it "not up to date" until it's made again
        v = c.put(f"/api/slideshow/{pid}", json={"outro": False}).json()
        assert v["exports"]["tall"]["fresh"] is False and v["timeline"]["outro_at"] is None
        # Save + Open folder: into Downloads/ClipShift/<title>/ (the test home's)
        folder = Path(c.post(f"/api/slideshow/{pid}/save").json()["folder"])
        assert folder.is_dir() and str(folder).startswith(str(config.config_dir()))
        assert sorted(p.suffix for p in folder.iterdir()) == [".mp4", ".txt"]
        assert c.post(f"/api/slideshow/{pid}/open-folder").json()["opened"] is False  # never in tests
    finally:
        _wait(_idle, 120)
        config.update(slideshow_guide_hidden=False)
        for p in (pid, twin):
            shutil.rmtree(config.workspace_dir() / p, ignore_errors=True)


def test_api_refuses_unknown_and_non_slideshow_projects(cfg):  # noqa: F811
    from test_publishing import _project

    c = _client()
    assert c.get("/api/slideshow/nope-123").status_code == 404
    assert c.get("/api/slideshow/..%2F..%2Fetc").status_code == 404
    p = _project("pub-ss-stream", 1)
    try:
        assert c.get(f"/api/slideshow/{p.id}").status_code == 404  # a stream project isn't a slideshow
    finally:
        shutil.rmtree(p.dir, ignore_errors=True)


def test_a_slideshow_made_before_this_version_still_opens(show):
    """1.2.72-1.2.116 stored seconds per photo and no "look", 1.2.117 a song: it opens, with its photos, its order and its length."""
    ids = [S.add_photo(show, f"p{i}.jpg", _jpeg(60, 80))["id"] for i in range(4)]
    old = S.load(show)
    photos = [{k: v for k, v in p.items() if k not in ("look", "digest")} for p in old["photos"]]
    S.path_of(show).write_text(json.dumps({"version": 1, "photos": photos, "order_mode": "manual", "seconds": 3.0, "transition": "crossfade",
                                           "labels": True, "outro": True}), encoding="utf-8")
    data = S.complete(show)
    assert [p["id"] for p in S.active(data)] == ids and all("raw" in p["look"] for p in data["photos"]) and data["format"] == "tall"
    assert S.length_of(data) == pytest.approx(13.5)
