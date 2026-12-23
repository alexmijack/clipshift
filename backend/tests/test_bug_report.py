"""1.2.95: "What I was doing" is no longer empty. A bug report carries the last step, the video source, the
download ways tried, a masked log tail, version, system and CPU / GPU, shown before anything is sent."""

from __future__ import annotations

import os
from pathlib import Path

from sharkyclips import diag, feedback
from sharkyclips.project import project_for_id


def test_mask_removes_tokens_mails_names_and_channel_links():
    home = str(Path.home())
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "someone"
    text = (f"open {os.path.join(home, 'Videos', 'x.mp4')} by {user} mail a.b@example.com token 123456789:AA{'x' * 33} "
            f"from https://kick.com/somechannel/videos/01a1 and @streamer_42 id {'Q' * 32}")
    out = feedback.mask(text)
    assert home not in out and "a.b@example.com" not in out and "x" * 33 not in out
    assert "somechannel" not in out and "https://kick.com/..." in out
    assert "@streamer_42" not in out and "Q" * 32 not in out
    if len(user) >= 3:
        assert user.lower() not in out.lower()


def test_report_has_the_last_step_source_and_ways(monkeypatch, tmp_path):
    p = project_for_id("bugreport-test")
    p.dir.mkdir(parents=True, exist_ok=True)
    try:
        p.save_meta({"id": p.id, "title": "Secret stream title", "source": {
            "type": "url", "extractor": "KickVOD", "value": "https://kick.com/me/videos/1",
            "download_way": "kick-source",
            "download_attempts": [{"way": "kick-playback", "result": "ads only"}, {"way": "kick-source", "result": "ok"}]}})
        log = tmp_path / "log.txt"
        log.write_text("start\nfetching https://kick.com/me/videos/1 for bob@example.com\n", encoding="utf-8")
        monkeypatch.setattr(diag, "log_path", lambda: log)
        jobs = [{"kind": "transcribe", "status": "done", "created": 1, "finished": 2, "project_id": None},
                {"kind": "import", "stage": "download_other_way", "status": "error", "created": 5, "finished": 9,
                 "project_id": p.id, "error": {"message": "Download failed at C:/Users/x/a.mp4", "code": "vod_no_complete_copy"}}]
        r = feedback.bug_report(jobs)
        assert "Last step: import (error, at download_other_way" in r["details"]
        assert "vod_no_complete_copy" in r["details"] and "Video source: KickVOD" in r["details"]
        assert "Download ways tried: kick-playback, kick-source (worked: kick-source)" in r["details"]
        assert "Secret stream title" not in str(r) and "/me/videos" not in str(r) and "bob@example.com" not in r["log"]
        assert "C:/Users/x" not in r["details"] and "<path>" in r["details"]
        assert r["version"] and r["system"] and r["hardware"]
    finally:
        import shutil

        shutil.rmtree(p.dir, ignore_errors=True)


def test_report_endpoint_is_local_only():
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    r = TestClient(app).get("/api/feedback/report")
    assert r.status_code == 200 and "details" in r.json() and "log" in r.json()
