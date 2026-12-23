"""Issue #35 (1.2.83): in Easy mode a link import "did nothing". The job was running but the
resource governor paused it (default Silent mode: a video playing in another app, a game, a busy
PC), and Easy mode has no resource widget, so the progress card kept saying "Downloading the
video". The card must say that the work is paused and offer the same "Resume anyway" as Pro."""

from __future__ import annotations

import re
from pathlib import Path

from sharkyclips import governor

FRONT = Path(__file__).resolve().parents[2] / "frontend" / "src"


def test_silent_is_the_default_mode_so_pauses_are_common():
    assert governor.MODES[0] == "silent"


def test_easy_progress_card_shows_the_pause_and_resume_anyway():
    src = (FRONT / "components" / "Easy.tsx").read_text(encoding="utf-8")
    body = src[src.index("export function EasyProgress"):src.index("export function ModeChip")]
    assert "useJobs()" in body and "g?.paused" in body
    assert "governorLabel(g, t)" in body  # "Paused: video playing" (same words as Pro's widget)
    assert "api.resumeAnyway()" in body and 't("gov.resume")' in body
    assert re.search(r'className="ez-paused"\s+role="status"', body)  # read out by screen readers


def test_every_pause_reason_has_a_label_in_every_language():
    reasons = ("game", "streaming", "fullscreen", "video", "busy", "thermal", "idle_only", "paused")
    for f in sorted((FRONT / "i18n" / "locales").glob("*.ts")):
        text = f.read_text(encoding="utf-8")
        for r in reasons:
            assert f'"gov.paused.{r}"' in text, (f.name, r)
        assert '"gov.resume"' in text, f.name
