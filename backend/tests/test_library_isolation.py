"""#36: every project opened from the Library plays its OWN video and clips (several Twitch projects
with the same clip ids c01 / c02, the case of the report). Checked on 1.2.95 in the real UI too
(Easy Library and the project grid, three Twitch projects); this keeps the server side honest."""

from __future__ import annotations

import json

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from sharkyclips import config  # noqa: E402
from sharkyclips.web.app import app  # noqa: E402

client = TestClient(app)


def _project(ws, n: int) -> str:
    pid = f"twitch-stream-{n}-0000000{n}"
    d = ws / pid
    (d / "clips").mkdir(parents=True)
    (d / "source.mp4").write_bytes(f"source of project {n}".encode() * 50)
    (d / "clips" / "c01.mp4").write_bytes(f"clip c01 of project {n}".encode() * 20)
    (d / "meta.json").write_text(json.dumps({
        "id": pid, "title": f"Twitch stream {n}", "mode": "gaming", "duration": 60.0, "video_codec": "h264",
        "files": {"source": "source.mp4"}, "source": {"type": "url", "value": f"https://www.twitch.tv/videos/{n}",
                                                      "extractor": "TwitchVod", "video_id": f"v{n}"}}), encoding="utf-8")
    (d / "clips.json").write_text(json.dumps({"version": 1, "clips": {"c01": {"file": "c01.mp4", "rendered_at": 1}}}),
                                  encoding="utf-8")
    return pid


def test_each_project_serves_its_own_video_and_clip(tmp_path):
    old = config.get("workspace_dir")
    config.update(workspace_dir=str(tmp_path / "ws"))
    try:
        pids = [_project(tmp_path / "ws", n) for n in (1, 2, 3)]
        for n, pid in enumerate(pids, 1):
            src = client.get(f"/api/projects/{pid}/media/source")
            clip = client.get(f"/api/projects/{pid}/clips/c01/video")
            assert src.status_code == 200 and src.content.startswith(f"source of project {n}".encode())
            assert clip.status_code == 200 and clip.content.startswith(f"clip c01 of project {n}".encode())
    finally:
        config.update(workspace_dir=old)
