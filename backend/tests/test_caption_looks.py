"""1.2.78: more caption styles, "Vary my style" (no same-looking batch) and translated captions."""

from __future__ import annotations

import colorsys
import shutil
import subprocess

import pytest

from sharkyclips import clips, config
from sharkyclips import easy as E
from sharkyclips.clips import ClipOptions, build_ass
from sharkyclips.edit import captionlook
from sharkyclips.errors import ClipShiftError
from sharkyclips.project import Project, write_json_atomic

WORDS = [{"start": 0.2 + i * 0.4, "end": 0.55 + i * 0.4, "word": w}
         for i, w in enumerate(["Bu", "nasıl", "bir", "clutch", "kanka", "inanmıyorum!", "Hadi", "gidelim"])]


def dialogues(ass: str, style: str) -> list[str]:
    return [ln for ln in ass.splitlines() if ln.startswith("Dialogue:") and f",{style}," in ln]


@pytest.mark.parametrize("style", ["pop", "neon", "typewriter", "boxed"])
def test_new_styles_are_valid_and_cover_every_word(style):
    ass = build_ass(WORDS, 4.0, ClipOptions.from_dict({"subtitles": style, "hook": False}), "fit", "tr", "")
    assert f"Style: {style}," in ass
    lines = dialogues(ass, style)
    assert lines
    text = " ".join(lines)
    for w in ("CLUTCH" if style in ("pop", "neon") else "clutch", "İNANMIYORUM!" if style in ("pop", "neon") else "inanmıyorum!"):
        assert w in text, (style, w)
    if style == "pop":
        assert len(lines) == len(WORDS) and all("\\fscx135" in ln for ln in lines)  # one word at a time, bouncing
    if style == "neon":
        assert any("\\blur" in ln and ln.startswith("Dialogue: 0,") for ln in lines)
        assert any(ln.startswith("Dialogue: 1,") for ln in lines)  # crisp text above the glow
    if style == "typewriter":
        assert "\\alpha&HFF&\\t(" in text  # words appear when spoken
    if style == "boxed":
        style_line = next(ln for ln in ass.splitlines() if ln.startswith("Style: boxed,"))
        assert style_line.split(",")[15] == "3"  # BorderStyle 3 = a box


def test_one_clips_font_and_colours_override_the_default():
    opts = ClipOptions.from_dict({"subtitles": "bold", "hook": False, "caption_font": "Anton",
                                  "caption_highlight": "#5CE1FF", "caption_color": "#FFFFFF"})
    ass = build_ass(WORDS, 4.0, opts, "fit", "tr", "")
    assert "Style: bold,Anton," in ass and "&H00FFE15C" in ass  # #5CE1FF as &HBBGGRR
    bad = ClipOptions.from_dict({"caption_highlight": "red; drop", "caption_font": "  A   b  "})
    assert bad.caption_highlight == "" and bad.caption_font == "A b"


def test_vary_rotates_so_neighbours_never_look_the_same():
    looks = [captionlook.look("stream_x", i, "tr") for i in range(12)]
    for a, b in zip(looks, looks[1:]):
        assert (a["subtitles"], a.get("caption_font"), a["caption_highlight"]) != \
               (b["subtitles"], b.get("caption_font"), b["caption_highlight"])
    assert len({x["subtitles"] for x in looks[:8]}) >= 5 and len({x.get("caption_font") for x in looks[:8]}) >= 3
    assert captionlook.look("stream_x", 3, "tr") == captionlook.look("stream_x", 3, "tr")  # same again on re-render
    assert all("caption_font" not in captionlook.look("p", i, "ru") for i in range(8))  # no Cyrillic in those fonts


def test_vary_stays_inside_the_brand():
    brand = {"caption_font": "Montserrat", "caption_highlight": "#2E7D32"}
    hue = colorsys.rgb_to_hls(*(int("2E7D32"[i:i + 2], 16) / 255 for i in (0, 2, 4)))[0]
    for i in range(8):
        lk = captionlook.look("p", i, "tr", brand)
        assert "caption_font" not in lk  # your brand font stays
        h = lk["caption_highlight"].lstrip("#")
        assert abs(colorsys.rgb_to_hls(*(int(h[j:j + 2], 16) / 255 for j in (0, 2, 4)))[0] - hue) < 0.02


def test_apply_uses_the_clip_order(tmp_path):
    d = tmp_path / "vary_p"
    d.mkdir()
    cands = [{"id": f"c0{i}", "start": s, "end": s + 20} for i, s in ((1, 300), (2, 10), (3, 150))]
    write_json_atomic(d / "meta.json", {"id": "vary_p", "title": "t"})
    write_json_atomic(d / "highlights.json", {"candidates": cands})
    p = Project("vary_p", d)
    base = ClipOptions.from_dict({"vary": True})
    got = {c["id"]: captionlook.apply(p, c, base) for c in cands}
    order = ["c02", "c03", "c01"]  # by start time
    for i, cid in enumerate(order):
        assert got[cid].subtitles == captionlook.look("vary_p", i, None)["subtitles"]
    assert captionlook.apply(p, cands[0], ClipOptions.from_dict({"vary": False})).subtitles == "bold"
    assert captionlook.apply(p, cands[0], ClipOptions.from_dict({"vary": True, "subtitles": "none"})).subtitles == "none"


def test_easy_switches_reach_the_render_options():
    try:
        E.save_settings({"caption_lang": "en", "vary_style": True})
        s = E.settings()
        assert s["caption_lang"] == "en" and s["vary_style"] is True
        opts, _hook = E.render_options({}, "text", False)
        assert opts["subtitle_lang"] == "en" and opts["vary"] is True
        with pytest.raises(ClipShiftError):
            E.save_settings({"caption_lang": "xx-klingon"})
    finally:
        E.save_settings({"caption_lang": "", "vary_style": False})
    opts, _hook = E.render_options({}, "text", False)
    assert opts["subtitle_lang"] == "" and "vary" not in opts  # off = the old options (no surprise re-renders)


def _project(tmp_path, pid="tr_cap"):
    d = config.workspace_dir() / pid
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    write_json_atomic(d / "meta.json", {"id": pid, "title": "Valorant", "duration": 6.0, "width": 1280,
                                        "height": 720, "fps": 30.0, "mode": "gaming"})
    write_json_atomic(d / "transcript.json", {"language": "tr", "created_at": "t", "segments": [
        {"start": 1, "end": 3, "text": "bu ne ya", "words": [
            {"start": 1.2, "end": 1.5, "word": " bu", "probability": 0.9},
            {"start": 1.6, "end": 2.0, "word": " ne", "probability": 0.9},
            {"start": 2.1, "end": 2.4, "word": " ya", "probability": 0.9}]}]})
    cand = {"id": "c01", "rank": 1, "start": 0.5, "end": 5.5, "duration": 5.0, "peak": 2.0, "text": "bu ne ya"}
    write_json_atomic(d / "highlights.json", {"candidates": [cand]})
    return Project(pid, d), cand, d


def test_translated_captions_are_used_and_swears_masked(tmp_path, monkeypatch):
    p, cand, d = _project(tmp_path)
    try:
        lines = [{"start": 1.0, "end": 3.0, "text": "What the fuck, man"}]
        monkeypatch.setattr("sharkyclips.analyze.translate_clip", lambda project, cid, lang: lines)
        opts = ClipOptions.from_dict({"subtitle_lang": "en", "hook": False})
        got, note = clips.prepare_translation(p, cand, opts)
        assert note is None and got["translations"]["en"] == lines
        words, lang, _h, _hl = clips.clip_text(p, got, opts)
        assert lang == "en" and [w["word"] for w in words][:2] == ["What", "the"]
        assert "fuck" not in " ".join(w["word"] for w in words) and any(w.get("censored") for w in words)
        # the original stays the default
        words, lang, _h, _hl = clips.clip_text(p, cand, ClipOptions.from_dict({"hook": False}))
        assert lang == "tr" and [w["word"] for w in words] == ["Bu", "ne", "ya"]
        # no local AI: the original captions and a note, never a failed render
        def boom(*a, **k):
            raise RuntimeError("Ollama isn't running")

        monkeypatch.setattr("sharkyclips.analyze.translate_clip", boom)
        same, note = clips.prepare_translation(p, cand, opts)
        assert same is cand and note == "translation_failed"
        # spoken = wanted: nothing to do
        assert clips.prepare_translation(p, cand, ClipOptions.from_dict({"subtitle_lang": "tr"})) == (cand, None)
    finally:
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.requires_ffmpeg
def test_varied_clip_renders_with_a_bundled_font(tmp_path, monkeypatch):
    """A real render: style "pop" in Anton from assets/fonts (fontsdir), English captions from the translation."""
    ffmpeg = shutil.which("ffmpeg")
    p, cand, d = _project(tmp_path, "vary_render")
    try:
        subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=6",
                        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=6", "-c:v", "libx264",
                        "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "source.mp4")],
                       check=True, capture_output=True)
        monkeypatch.setattr("sharkyclips.analyze.translate_clip",
                            lambda project, cid, lang: [{"start": 1.0, "end": 3.0, "text": "What is this"}])
        seen = {}
        real = clips.build_ass

        def spy(words, *a, **k):
            seen["words"] = [w["word"] for w in words]
            seen["opts"] = a[1]
            return real(words, *a, **k)

        monkeypatch.setattr(clips, "build_ass", spy)
        monkeypatch.setattr(captionlook, "look", lambda pid, i, lang, brand=None: {
            "subtitles": "pop", "caption_font": "Anton", "caption_highlight": "#5CE1FF", "look": 1})
        out = tmp_path / "v.mp4"
        res = clips.render_clip(p, cand, ClipOptions.from_dict({"vary": True, "subtitle_lang": "en", "hook": False}),
                                None, out)
        assert out.is_file() and out.stat().st_size > 1000 and "captions_note" not in res.info
        assert seen["opts"].subtitles == "pop" and seen["opts"].caption_font == "Anton"
        assert seen["words"] == ["What", "is", "this"]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_copy_fonts_puts_the_bundled_fonts_next_to_the_subtitles(tmp_path):
    assert captionlook.copy_fonts(tmp_path) == ":fontsdir=fonts"
    names = sorted(f.name for f in (tmp_path / "fonts").iterdir())
    assert names == sorted(captionlook.BUNDLED.values())
    for f in captionlook.BUNDLED.values():  # and each one carries its licence in the repo
        stem = {"Anton-Regular.ttf": "anton", "BebasNeue-Regular.ttf": "bebasneue", "Bangers-Regular.ttf": "bangers"}[f]
        assert (captionlook.FONT_DIR / f"OFL-{stem}.txt").is_file()
