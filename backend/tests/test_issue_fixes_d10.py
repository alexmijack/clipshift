"""Phase D10 GitHub issues: #25 / #26 (Retry on a task whose video was deleted showed a command line
or a bare "can't be retried"), #24 / #28 (errors the user fixes themselves offered "Report"), #31 (the
"Fix a caption word" panel was never shown)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sharkyclips.errors import ClipShiftError
from test_multipost import _client
from test_publishing import _clean_projects, _idle, _project, _wait, cfg  # noqa: F401 - fixtures

FRONT = Path(__file__).resolve().parents[2] / "frontend" / "src"


@pytest.fixture
def clean(cfg):  # noqa: F811
    _clean_projects()
    yield
    _wait(_idle, 60)
    _clean_projects()


def test_a_missing_project_is_said_for_people_not_as_a_command(clean):
    from sharkyclips.project import get_project

    with pytest.raises(ClipShiftError) as e:
        get_project("gone-for-good")
    assert "cli.py" not in e.value.message and "cli.py" not in (e.value.hint or "")
    assert e.value.code == "project_gone" and "deleted" in e.value.message


def test_retry_of_a_task_whose_video_was_deleted(clean):
    from sharkyclips.web import app as A

    project = _project("d10-gone", 1)

    def boom(job):
        raise ClipShiftError("render failed")

    job = A.jobs.submit("render", "gpu", project.id, {"clip_id": "c01", "options": {}}, boom, dedupe=False)
    _wait(lambda: A.jobs.get(job.id).status in ("error", "failed", "cancelled", "done"), 30)
    shutil.rmtree(project.dir)
    c = _client()
    listed = next(j for j in c.get("/api/jobs").json() if j["id"] == job.id)
    assert listed.get("project_gone") is True  # the Tasks page offers Remove instead of Retry
    r = c.post(f"/api/jobs/{job.id}/retry")
    assert r.status_code == 400
    body = r.json()
    assert body["code"] == "project_gone" and body.get("user_fix") is True
    assert "cli.py" not in body["error"] + (body.get("hint") or "") and "deleted" in body["error"]
    A.jobs.forget(job.id)


def test_youtube_not_connected_on_retry_is_not_a_bug(clean, monkeypatch):
    from sharkyclips import publishing as P, youtube
    from sharkyclips.web import publishing as WP

    monkeypatch.setattr(youtube, "connected", lambda *a, **k: False)
    monkeypatch.setattr(P, "get", lambda key: {"project_id": "x", "clip_id": "c01"})
    with pytest.raises(ClipShiftError) as e:
        WP.kick("x:c01")
    assert e.value.code == "not_connected"
    # through the API the answer carries user_fix (the toast then shows no "Report")
    import asyncio
    import json

    from sharkyclips.web import app as A

    res = asyncio.run(A._sharkyclips_error(None, e.value))
    assert res.status_code == 400 and json.loads(res.body).get("user_fix") is True
    plain = asyncio.run(A._sharkyclips_error(None, ClipShiftError("Something broke.")))
    assert "user_fix" not in json.loads(plain.body)


def test_youtubes_daily_upload_limit_notice_is_not_a_bug(clean):
    from sharkyclips.web import shareevents as SE

    project = _project("d10-limit", 1)
    n = SE.failed(project, "c01", "youtube", "YouTube upload failed: limit.", "Put the rest on tomorrow.",
                  "uploadLimitExceeded")
    assert n.get("user_fix") is True
    other = SE.failed(project, "c01", "youtube", "Something odd.", None, None)
    assert not other.get("user_fix")


def test_error_toasts_skip_report_for_user_fixes_and_caption_fixer_is_shown():
    toast = (FRONT / "toast.tsx").read_text(encoding="utf-8")
    assert "isUserFix(t.text)" in toast and "t.noReport" in toast
    assert "user_fix" in (FRONT / "api.ts").read_text(encoding="utf-8")
    assert "noReport: !!n.user_fix" in (FRONT / "components" / "ShareNotices.tsx").read_text(encoding="utf-8")
    # issue #31: the caption fixer is rendered (Pro project page and the share sheet)
    assert "<CaptionFixer" in (FRONT / "pages" / "Project.tsx").read_text(encoding="utf-8")
    assert "<CaptionFixer" in (FRONT / "components" / "ShareSheet.tsx").read_text(encoding="utf-8")
