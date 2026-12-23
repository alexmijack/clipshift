"""Issue #36 (1.2.96): every project open and every video served is written down with where it came from."""

from __future__ import annotations

import json
import shutil

from fastapi.testclient import TestClient

from sharkyclips import config, feedback
from sharkyclips.web import opentrace
from sharkyclips.web.app import app


def _proj(pid: str) -> None:
    d = config.workspace_dir() / pid
    shutil.rmtree(d, ignore_errors=True)
    (d / "clips").mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"title": pid, "video_codec": "h264"}), encoding="utf-8")
    (d / "source.mp4").write_bytes(b"\0" * 1000)
    (d / "clips" / "c01.mp4").write_bytes(b"\0" * 19)
    (d / "clips.json").write_text(json.dumps({"version": 1, "clips": {"c01": {"file": "c01.mp4"}}}), encoding="utf-8")


def test_open_trace_names_project_file_origin_and_screen():
    for pid in ("otr-a", "otr-b"):
        _proj(pid)
    try:
        c = TestClient(app)
        ref = {"referer": "http://127.0.0.1:8000/easy/library?x=1"}
        assert c.get("/api/projects/otr-a", headers=ref).status_code == 200
        c.get("/api/projects/otr-b/clips/c01/video", headers={"referer": "http://127.0.0.1:8000/easy/p/otr-b"})
        c.get("/api/projects/otr-b/media/source")
        assert c.get("/api/projects/otr-zz", headers=ref).status_code == 404
        rows = opentrace.recent()[-4:]
        assert [(r["kind"], r["asked"], r["resolved"], r["file"], r["from"]) for r in rows] == [
            ("project", "otr-a", "otr-a", "source.mp4", "source"),
            ("clip", "otr-b", "otr-b", "clips/c01.mp4", "clips.json"),
            ("video", "otr-b", "otr-b", "source.mp4", "source"),
            ("project", "otr-zz", None, "-", "missing"),
        ]
        assert rows[0]["screen"] == "/easy/library" and rows[1]["screen"] == "/easy/p/otr-b"
        assert rows[1]["size"] == 19 and rows[1]["inside_project"] is True
        details = feedback.bug_report([])["details"]
        assert "Last opened" in details and "asked project otr-b clip c01: file clips/c01.mp4" in details
        assert "(from clips.json; screen /easy/p/otr-b)" in details
    finally:
        for pid in ("otr-a", "otr-b"):
            shutil.rmtree(config.workspace_dir() / pid, ignore_errors=True)
