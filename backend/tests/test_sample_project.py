"""1.2.78: the built-in sample project (a result without a video of your own) is quick and never posted."""

from __future__ import annotations

import json

import pytest

from sharkyclips import sample
from sharkyclips.errors import ClipShiftError


def test_sample_assets_ship_with_the_app():
    assert sample.VIDEO.is_file() and sample.VIDEO.stat().st_size < 4_000_000  # small: it is in the installer
    t = json.loads(sample.TRANSCRIPT.read_text(encoding="utf-8"))
    assert t["language"] == "en" and t["request"] == {"language": "auto", "model": "auto"}
    words = " ".join(s["text"] for s in t["segments"])
    assert "Clutch" in words and "EZ" not in words  # transcribed without slang hints (they made "okay" -> "EZ")
    assert 100 <= t["duration"] <= 110


def test_api_prepares_the_transcript_and_starts_a_quick_import(monkeypatch):
    from fastapi.testclient import TestClient

    from sharkyclips.web import app as A

    seen = {}

    class FakeJob:
        id = "j1"

        def to_dict(self):
            return {"id": "j1", "kind": "import"}

    def fake_submit(source, mode, language, title, cleanup=None, extra=None):
        seen.update(source=source, mode=mode, title=title, extra=extra)
        return FakeJob()

    monkeypatch.setattr(A, "submit_import", fake_submit)
    c = TestClient(A.app)
    r = c.post("/api/easy/sample").json()
    assert r["job"]["id"] == "j1" and r["project_id"] is None
    assert seen["extra"]["sample"] is True and seen["extra"]["full_upload"] is False  # never the full-video upload
    p = sample.prepare()
    assert p.transcript_path.is_file() and json.loads(p.transcript_path.read_text(encoding="utf-8"))["project_id"] == p.id
    # once it has clips it just opens
    (p.dir / "highlights.json").write_text("{}", encoding="utf-8")
    (p.dir / "source.mp4").write_bytes(b"x")
    assert c.post("/api/easy/sample").json() == {"project_id": p.id, "job": None}


def test_the_sample_is_never_posted():
    p = sample.prepare()
    meta = p.load_meta()
    p.save_meta({**meta, "title": "x"})
    sample.refuse_publish(p)  # not marked yet: fine
    sample.mark(p)
    assert p.load_meta()["title"] == sample.TITLE and sample.is_sample(p)
    with pytest.raises(ClipShiftError) as ei:
        sample.refuse_publish(p)
    assert ei.value.code == "sample"
    from sharkyclips.web import easy, multipost

    with pytest.raises(ClipShiftError):
        easy.upload(p, "c01", "now")
    with pytest.raises(ClipShiftError):
        multipost.start(p, "c01", {"platforms": ["youtube"]})
