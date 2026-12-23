"""1.2.82 (polish item 8): titles never carry Whisper's misheard / spoken Turkish forms, and a quote
with words that are not real words is no quote. The four bad titles are real ones from the owner's
viktor-penta project."""
from __future__ import annotations

import pytest

from sharkyclips.titles import lexicon
from sharkyclips.titles import style as S

pytestmark = pytest.mark.skipif(not lexicon.available(), reason="wordfreq not installed")

CLIP = ("lastikleri git ya noldu ki. erkek değil lan lan. ne denecek şimdi? baba geliyor. "
        "penta attım. dokuz on iki oldum penta'dan sonra. arkadaşım dalga geçti. nasıl öldüm lan?")


@pytest.mark.parametrize("title, word", [
    ('"LASTİKLERİ GİT YA NOLDUKI!" 💀😂 (VİKTOR)', "noldukı"),
    ('"ERKEK DEĞİL LAN LAN" DİYEREKSİN! 😂💀 (VİKTOR)', "diyereksin"),
    ("PENTAYI ATTIM AMA NE DENECEZ?! 😂💀", "denecez"),
    ("BUNU BİLİYOM ZATEN! 😂💀", "biliyom"),
])
def test_broken_turkish_is_rejected(title, word):
    errs = S.check_title(title, lang="tr", fmt="short", clip_text=CLIP)
    assert any("standard" in e and word in e for e in errs), errs


@pytest.mark.parametrize("title", [
    '"NASIL ÖLDÜM LAN?!" 😂💀 (VİKTOR)',
    "PENTA ATTIM, ARKADAŞIM DALGA GEÇTİ! 😂💀",
    "GELİYORUM DİYEREK KAÇTI! 😂💀",
    "MİLYON KERE DENEDİM, YAPACAĞIZ! 😂💀",
    "KAMYON GİBİ GELDİ, BİLİYORUM! 😂💀",
])
def test_good_turkish_passes(title):
    assert not [e for e in S.check_title(title, lang="tr", fmt="short", clip_text=CLIP)
                if "standard" in e or "unclear" in e]


def test_a_quote_with_a_misheard_word_is_no_quote():
    clip = "bu adam sıkıştırdı beni. vay vurgunlandık be."
    errs = S.check_title('"VURGUNLANDIK BE!" 😂💀', lang="tr", fmt="short", clip_text=clip)
    assert any("unclear" in e for e in errs), errs
    # the same line without quote marks is the writer's own sentence: no quote rule
    assert not any("unclear" in e for e in S.check_title("BU ADAM BENİ SIKIŞTIRDI! 😂💀", lang="tr", fmt="short",
                                                           clip_text=clip))


def test_allowed_names_are_not_unclear():
    clip = "viktor geldi yine. nasıl öldüm lan."
    errs = S.check_title('"VİKTOR GELDİ YİNE!" 😂💀', lang="tr", fmt="short", clip_text=clip, allowed={"viktor"})
    assert not any("unclear" in e for e in errs), errs


def test_misheard_lines_are_not_offered_as_quotes():
    lines = S._quotable("ne denecez şimdi! nasıl öldüm lan! lastikleri git ya nolduki!", "tr")
    assert "nasıl öldüm lan!" in lines
    assert not any("denecez" in x or "nolduki" in x for x in lines)


def test_the_prompts_ask_for_standard_turkish():
    task = S.title_task({"lang": "tr", "examples": [], "templates": {}}, fmt="short", gid=None, game_name="",
                        what_happens="x", facts="", clip_text=CLIP, lang_label="Turkish", n=4, game_names={},
                        liked=[], used=[], problems=[], terms=[], moment=None)
    assert "DİYEREK" in task and "misheard" in task
