"""1.2.80 core-flow fix (docs/core-flow-fix.md): a dropped video is never lost silently.

Server side: the single-job lookup the Easy screen falls back on, the page log, one clear log
line per import step, and the WinError 10054 noise filter. The browser side is covered end to
end by frontend/scripts/golden-path.mjs (CI job "Golden path").
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from sharkyclips.web import app as A
from sharkyclips.web import quietlog, security

REPO = Path(__file__).resolve().parents[2]


def tc() -> TestClient:
    return TestClient(A.app, headers={security.TOKEN_HEADER: security.token()})


# ------------------------------------------------------------------ single job lookup


def test_job_lookup_known_and_unknown():
    job = A.jobs.submit("probe", "io", None, {"title": "x"}, lambda j: {"ok": True})
    for _ in range(200):
        if A.jobs.get(job.id).status == "done":
            break
        asyncio.run(asyncio.sleep(0.01))
    r = tc().get(f"/api/jobs/{job.id}")
    assert r.status_code == 200 and r.json()["id"] == job.id and r.json()["status"] == "done"
    assert tc().get("/api/jobs/j999999").status_code == 404


# ------------------------------------------------------------------ logging


def test_client_log_writes_a_line_and_is_rate_limited(capsys):
    A._client_log_times.clear()
    r = tc().post("/api/client-log", json={"event": "import.picked", "detail": {"name": "kısa klip.mp4", "mb": 3}})
    assert r.json() == {"ok": True}
    out = capsys.readouterr().out
    assert "Page:" in out and "import.picked" in out and "kısa klip.mp4" in out
    for _ in range(80):
        tc().post("/api/client-log", json={"event": "spam"})
    assert tc().post("/api/client-log", json={"event": "spam"}).json() == {"ok": False}
    A._client_log_times.clear()


def test_client_log_needs_the_token():
    c = TestClient(A.app)
    c.headers.pop(security.TOKEN_HEADER, None)
    assert c.post("/api/client-log", json={"event": "x"}).status_code == 403


def test_upload_logs_every_step(capsys, tmp_path, monkeypatch):
    seen = {}

    def fake_submit(source, mode, language, title, cleanup=None, extra=None):
        seen.update(source=source, title=title, extra=extra)
        return A.jobs.submit("probe", "io", None, {"title": title}, lambda j: None)

    monkeypatch.setattr(A, "submit_import", fake_submit)
    r = tc().put("/api/uploads", params={"filename": "Yayın ğüşiöç İ.mp4", "mode": "auto", "easy": "true"},
                 content=b"\x00" * 2048, headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    out = capsys.readouterr().out
    assert "Import: receiving Yayın ğüşiöç İ.mp4" in out
    assert "Import: received Yayın ğüşiöç İ.mp4" in out
    assert seen["title"] == "Yayın ğüşiöç İ.mp4" and seen["extra"]["easy"] is True
    Path(seen["source"]).unlink(missing_ok=True)


def test_empty_upload_is_an_error_and_logged(capsys):
    r = tc().put("/api/uploads", params={"filename": "empty.mp4"}, content=b"",
                 headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 400 and "empty" in r.json()["error"].lower()
    assert "upload of empty.mp4 was empty" in capsys.readouterr().out


def test_failed_job_always_leaves_a_log_line(capsys):
    from sharkyclips.errors import ClipShiftError

    def boom(job):
        raise ClipShiftError("The video can't be read.", "Try another file.")

    job = A.jobs.submit("import", "io", None, {"title": "bad.mp4"}, boom, dedupe=False)
    for _ in range(300):
        if A.jobs.get(job.id).status == "error":
            break
        asyncio.run(asyncio.sleep(0.01))
    assert A.jobs.get(job.id).status == "error"
    for _ in range(100):  # the line is written right after the status changes
        out = capsys.readouterr().out
        if "Job failed" in out:
            break
        asyncio.run(asyncio.sleep(0.01))
    assert f"Job failed: import {job.id}" in out and "can't be read" in out


# ------------------------------------------------------------------ WinError 10054 noise


def _ctx(exc):
    return {"message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
            "exception": exc, "handle": "<Handle _ProactorBasePipeTransport._call_connection_lost(None)>"}


def test_quietlog_drops_exactly_the_connection_lost_noise():
    reset = ConnectionResetError(10054, "Varolan bir bağlantı uzaktaki bir ana bilgisayar tarafından zorla kapatıldı")
    assert quietlog.is_connection_lost_noise(_ctx(reset))
    # anything else still reaches the log
    assert not quietlog.is_connection_lost_noise(_ctx(RuntimeError("real bug")))
    assert not quietlog.is_connection_lost_noise({"message": "Task exception was never retrieved", "exception": reset})
    assert not quietlog.is_connection_lost_noise({"message": "x"})


def test_quietlog_handler_passes_real_errors_on():
    calls = []

    class Loop:
        def default_exception_handler(self, ctx):
            calls.append(ctx)

    quietlog.handler(Loop(), _ctx(ConnectionResetError(10054, "reset")))
    assert calls == []
    quietlog.handler(Loop(), _ctx(ValueError("boom")))
    assert len(calls) == 1


def test_server_installs_the_filter_at_startup():
    with TestClient(A.app) as c:  # runs the startup hooks
        c.get("/api/meta")
    src = (REPO / "backend/sharkyclips/web/app.py").read_text(encoding="utf-8")
    assert "quietlog.install()" in src


# ------------------------------------------------------------------ the Easy screen keeps its job


def test_easy_home_never_forgets_a_job_just_because_the_list_is_behind():
    """The 1.2.16-1.2.79 bug: `if (pending && jobs.length && !job) forget()` ran right after the
    upload answered, before the live list had the new job. Only a 404 from the server may end it."""
    src = (REPO / "frontend/src/pages/EasyHome.tsx").read_text(encoding="utf-8")
    assert "jobs.length && !job" not in src
    assert "api.job(id)" in src and "e.status !== 404" in src
    guard = (REPO / "frontend/src/components/CoreFlowGuard.tsx").read_text(encoding="utf-8")
    assert "handOverDrop" in guard and "e.defaultPrevented" in guard


# ------------------------------------------------------------------ OBS recording folder


def test_never_skip_short_recordings_means_zero():
    """1.2.80: "Never skip" (0 minutes) was read as `or 2`, so recordings under 2 minutes were skipped."""
    from sharkyclips import config, watch

    old = config.get("watch_min_minutes")
    try:
        config.update(watch_min_minutes=0)
        assert watch.settings()["min_minutes"] == 0
        config.update(watch_min_minutes=None)
        assert watch.settings()["min_minutes"] == 2
        config.update(watch_min_minutes=5)
        assert watch.settings()["min_minutes"] == 5
    finally:
        config.update(watch_min_minutes=old)
