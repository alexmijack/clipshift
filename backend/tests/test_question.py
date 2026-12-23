"""The question at the end of a Short (1.2.109): off by default, when it shows, where it sits, what the AI may ask."""

from __future__ import annotations

import re

import pytest

from sharkyclips import clips, config, easy, question
from sharkyclips.clips import ClipOptions, Geometry, OutputSpec
from sharkyclips.project import Project, write_json_atomic


@pytest.fixture
def project(tmp_path):
    d = config.workspace_dir() / "question-test"
    d.mkdir(parents=True, exist_ok=True)
    write_json_atomic(d / "meta.json", {"id": "question-test", "title": "t", "duration": 100.0, "mode": "gaming"})
    old = {k: config.load().get(k) for k in ("comment_question", "content_language")}
    config.update(comment_question=False, content_language="tr")
    (config.config_dir() / question.FILE).unlink(missing_ok=True)
    yield Project("question-test", d)
    cfg = config.load()
    for k, v in old.items():
        cfg.pop(k, None) if v is None else cfg.__setitem__(k, v)
    config.save(cfg)
    from safe_delete import safe_rmtree

    safe_rmtree(d)
    (config.config_dir() / question.FILE).unlink(missing_ok=True)


def _lines(ass: str) -> list[tuple[float, float, str, str]]:
    def sec(x):
        h, m, s = x.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    out = []
    for ln in ass.splitlines():
        if ln.startswith("Dialogue:"):
            f = ln[10:].split(",", 9)
            out.append((sec(f[1]), sec(f[2]), f[3], f[9]))
    return out


def test_off_by_default_and_switched_on_for_one_clip(project):
    assert question.default_on() is False and ClipOptions().question == ""
    prefs = easy.clip_prefs(easy.load(project), "c01")
    assert prefs["question"] is None and question.text_for(project, "c01", prefs) == ""
    write_json_atomic(project.dir / question.FILE, {"c01": {"text": "Hangi eşyayı alırdın?", "lang": "tr"}})
    assert question.text_for(project, "c01", prefs) == ""  # a saved text alone switches nothing on
    prefs = easy.set_clip_prefs(project, "c01", question=True)
    assert question.text_for(project, "c01", prefs) == "Hangi eşyayı alırdın?"
    assert question.text_for(project, "c02", easy.clip_prefs(easy.load(project), "c02")) == ""  # only that clip
    prefs = easy.set_clip_prefs(project, "c01", question_text="Benim sorum?")
    assert question.text_for(project, "c01", prefs) == "Benim sorum?"
    config.update(content_language="en")  # an old text in another language is not shown
    assert question.text_for(project, "c01", easy.set_clip_prefs(project, "c01", question_text="")) == ""
    config.update(comment_question=True)
    assert question.is_on(easy.clip_prefs(easy.load(project), "c02"))
    assert not question.is_on(easy.set_clip_prefs(project, "c02", question=False))  # the clip's own switch wins


@pytest.mark.parametrize("layout", ["split", "crop", "fit"])
@pytest.mark.parametrize("banner", ["", "ÜÇÜNÜ BİRDEN ALDI"])
def test_last_seconds_and_never_on_the_hook_or_the_captions(layout, banner):
    opts = ClipOptions.from_dict({"question": "Hangi eşyayı alırdın?", "banner": banner, "hook": True})
    spec = clips.with_safe_zone(OutputSpec(), opts)
    fc = clips.Facecam(0.02, 0.6, 0.2, 0.3) if layout == "split" else None
    opts.layout = layout
    lay, geo = clips.render_geometry(spec, opts, fc)
    assert lay == layout
    words = [{"start": i * 0.5, "end": i * 0.5 + 0.4, "word": "kelime"} for i in range(40)]
    ev = _lines(clips.build_ass(words, 20.0, opts, layout, "tr", "Kanca yazısı", geo=geo))
    q = [e for e in ev if "eşyayı" in e[3]]
    assert len(q) == 1 and abs(q[0][0] - 17.5) < 0.02 and abs(q[0][1] - 20.0) < 0.02
    hook = [e for e in ev if e[2] == "hook" and "Kanca" in e[3]]
    assert all(h[1] <= q[0][0] for h in hook) and bool(hook) is not bool(banner)

    def y(e):
        return int(re.search(r"\\pos\(\d+,(\d+)\)", e[3]).group(1))

    top, bottom = y(q[0]), y(q[0]) + 190  # two lines of it
    cap = geo.cap_y if geo.cap_y is not None else (clips.SPLIT_TOP if layout == "split" else 1390)
    assert bottom < cap - 105 or top > cap + 105
    if banner:
        b = y(next(e for e in ev if e[2] == "banner"))
        assert top >= b + 180 or bottom <= b


def test_window_on_short_clips_and_with_a_lead():
    assert question.window(20) == (17.5, 20)
    assert question.window(5.0) == (3.5, 5.0)  # the hook is gone first
    assert question.window(4.5) is None and question.window(4.5, hook=False) == (2.0, 4.5)
    a, b = question.window(20, lead=3.0, intro=2.0)
    assert (a, b) == (20.5, 23.0)


def test_right_to_left_and_cjk_get_their_font():
    g = Geometry()
    ar = clips.question_line(ClipOptions(question="أي سلاح تختار؟"), g, "crop", 20, 0, 0, False)[0]
    assert "\u202b" in ar and "\\fn" in ar
    assert "\\fn" not in clips.question_line(ClipOptions(question="Which item?"), g, "crop", 20, 0, 0, False)[0]


@pytest.mark.parametrize("lang,good,stock", [
    ("en", "Baron first or the last tower?", "What would you do here?"),
    ("tr", "Baron mu, son kule mi önce?", "Sizce şans mıydı?"),
    ("es", "¿Primero el barón o la torre?", "¿Qué opinas de esta jugada?"),
    ("pt", "Primeiro o barão ou a torre?", "Você acha que foi sorte?"),
    ("de", "Zuerst der Baron oder der Turm?", "Was meint ihr dazu?"),
    ("fr", "D'abord le baron ou la tour ?", "Vous en pensez quoi ?"),
    ("hu", "Előbb a báró vagy a torony?", "Szerintetek szerencse volt?"),
    ("ru", "Сначала барон или башня?", "Как думаете, это удача?"),
    ("ar", "البارون أولا أم البرج؟", "ما رأيكم في هذه اللعبة؟"),
    ("zh", "先打大龙还是先推塔？", "你们觉得怎么样？"),
    ("ja", "先にバロン、それともタワー？", "みんなはどう思う？"),
    ("pl", "Najpierw baron czy wieża?", "Co myślicie o tej akcji?"),
])
def test_rules_in_every_language(lang, good, stock):
    assert question.problem(question.clean(good, lang), lang, set()) is None, good
    assert question.problem(question.clean(stock, lang), lang, set()) is not None
    assert question.problem(good, lang, {question.opening(good)}) == "starts like an earlier one"


class _Model:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def json(self, system, prompt, schema, **kw):
        self.prompts.append(prompt)
        if not self.answers:
            raise RuntimeError("no answer")
        return {"questions": self.answers.pop(0)}


def test_the_ai_is_checked_and_never_repeats_itself(project):
    cand = {"id": "c01", "text": "baronu aldık sonra kuleye koştuk", "llm": {"what_happens": "Baronu çalıp son kuleyi yıktı."}}
    en = ["Baron or the tower?"] * 5  # (first in English, then as people say it in the content language)
    m = _Model(en, ["Sizce şans mıydı?", "Sen olsan ne yapardın?", "Yorumlara yazın?", "🔥🔥"],
               en, ["Önce baron mu, kule mi?", "Kuleye neden tek koştum?", "Son vuruş kimindi?", "Baron kaç can kalmıştı?"])
    assert question.write(project, cand, m) == "Önce baron mu, kule mi?"
    assert len([x for x in m.prompts if x.startswith("The clip")]) == 2 and "Other ones than last time" in m.prompts[2]
    m = _Model(en, ["Önce baron mu alınmalıydı?", "Son vuruş kimindi?", "x", "y"])  # another clip: not the same opening
    assert question.write(project, {**cand, "id": "c02"}, m) == "Son vuruş kimindi?"
    assert question.write(project, {**cand, "id": "c03"}, _Model(en, ["Sizce?"] * 4, en, ["Sizce?"] * 4)) is None  # nothing good = none
    assert question.saved(project, "c03") is None
    assert question.write(project, {**cand, "id": "c03"}, _Model()) is None
    # only with the switch for all clips on, and once per clip
    asked = _Model(en, ["Kalkan neden erken bitti?"] * 4)
    question.after_texts(project, {**cand, "id": "c04"}, asked)
    assert not asked.prompts
    config.update(comment_question=True)
    question.after_texts(project, {**cand, "id": "c04"}, asked)
    question.after_texts(project, {**cand, "id": "c04"}, asked)
    assert len([x for x in asked.prompts if x.startswith("The clip")]) == 1 and question.saved(project, "c04")["text"] == "Kalkan neden erken bitti?"


def test_turkish_grammar_is_repaired_or_refused():
    for wrong, right in (("Oraya girerdin mi?", "Oraya girer miydin?"), ("Onu kovalarsın mı?", "Onu kovalar mısın?"),
                         ("Önce push yapmalıydık mı?", "Önce push yapmalı mıydık?"), ("Sen yapmazdın mı?", "Sen yapmaz mıydın?"),
                         ("Önce baron mu?", "Önce baron mu?")):
        assert question.fix_tr(wrong) == right and question._harmony_ok(right) and not question._ODD_TR.search(right)
    assert not question._harmony_ok("Kanka askerlik mı isterdin?")
    for odd in ("Flash attın mı?", "Bu komik anı kimin hatası yaptı?", "Orada yavaş kaldın ya?"):
        assert question._ODD_TR.search(odd), odd
