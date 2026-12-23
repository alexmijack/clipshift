"""1.2.97: the app window (desktop.py) and in-app updates (autoupdate.py, /api/update/*).

The real window is checked by backend/tests/e2e/window_check.py (Windows, real OS input); these
tests cover the decisions behind it without opening a window.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sharkyclips import __version__, appinstall, autoupdate, config, desktop, updater
from sharkyclips.errors import ClipShiftError
from test_installer_app import _release, server  # noqa: F401 - the fake GitHub fixture

REPO = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------ the window

def test_saved_geometry_is_kept_on_its_monitor_and_dropped_when_it_is_gone():
    screens = [(0, 0, 2560, 1392), (2560, 0, 1920, 1040)]
    assert desktop.clamp_geometry({"x": 100, "y": 80, "w": 1500, "h": 900}, screens) == (100, 80, 1500, 900)
    # on the second monitor, a bit too big: shrunk to fit and moved inside
    assert desktop.clamp_geometry({"x": 3000, "y": 500, "w": 2400, "h": 900}, screens) == (2560, 140, 1920, 900)
    # its monitor was unplugged: start centered instead
    assert desktop.clamp_geometry({"x": 6000, "y": 100, "w": 1200, "h": 800}, screens) is None
    assert desktop.clamp_geometry({"x": 1, "y": 1}, screens) is None
    assert desktop.clamp_geometry(None, screens) is None
    x, y, w, h = desktop.default_geometry([(0, 0, 1280, 720)])
    assert (w, h) == (1152, 648) and x == 64 and y == 36


def test_only_sharkyclips_itself_opens_inside_the_window():
    origin = "http://localhost:8000"
    for uri in ("http://localhost:8000/", "http://localhost:8000/#/p/x", "http://127.0.0.1:8000/api/x",
                "http://localhost:8000?splash=done", "file:///C:/Users/x/.sharkyclips/splash.html", "about:blank",
                "data:text/html,hi", "blob:http://localhost:8000/abc"):
        assert desktop._allowed_in_window(uri, origin), uri
    for uri in ("https://github.com/utkualsir/sharkyclips", "https://accounts.google.com/o/oauth2/auth?x=1",
                "http://localhost:8001/", "http://localhost:80000/", "https://www.tiktok.com/upload",
                "http://localhost:8000.evil.example/"):
        assert not desktop._allowed_in_window(uri, origin), uri


def test_window_is_off_in_tests_and_by_setting(monkeypatch):
    assert desktop.check() == {"ok": False, "engine": None, "reason": "off"}  # conftest: SHARKYCLIPS_WINDOW=0
    monkeypatch.delenv("SHARKYCLIPS_WINDOW", raising=False)
    config.update(window_mode="browser")
    try:
        assert desktop.check()["reason"] == "off"
    finally:
        config.update(window_mode="window")


@pytest.mark.skipif(os.name != "nt", reason="WebView2 is Windows only")
def test_missing_webview2_falls_back_to_the_browser(monkeypatch):
    monkeypatch.delenv("SHARKYCLIPS_WINDOW", raising=False)
    monkeypatch.setenv("SHARKYCLIPS_FAKE_NO_WEBVIEW2", "1")
    assert desktop.check() == {"ok": False, "engine": None, "reason": "no_webview2"}


def test_second_launch_asks_the_running_window_to_come_to_the_front():
    shown = []
    ctl = desktop._Control(on_show=lambda: shown.append(1))
    try:
        desktop.write_state(mode="window", reason=None, engine="edgechromium", control_port=ctl.port,
                            token=ctl.token, app_port=8000)
        assert desktop.request_show() is True and shown == [1]
        # a wrong token is ignored
        desktop.write_state(mode="window", control_port=ctl.port, token="nope")
        assert desktop.request_show() is False and shown == [1]
        # no window (browser mode): the launcher opens the browser instead
        desktop.write_state(mode="browser", reason="no_webview2")
        assert desktop.request_show() is False
        assert desktop.public_state() == {"mode": "browser", "reason": "no_webview2", "engine": None}
        assert "token" not in json.dumps(desktop.public_state())
    finally:
        ctl.close()
        desktop.write_state(mode="closed")


def test_launch_brings_the_window_back_instead_of_opening_a_tab(monkeypatch):
    import cli

    opened, shown = [], []
    monkeypatch.setattr("webbrowser.open", lambda u, *a, **k: opened.append(u))
    monkeypatch.setattr(desktop, "request_show", lambda timeout=3.0: shown.append(1) or True)
    cli._show_running("http://localhost:8000")
    assert shown == [1] and opened == []
    monkeypatch.setattr(desktop, "request_show", lambda timeout=3.0: False)
    cli._show_running("http://localhost:8000")
    assert opened == ["http://localhost:8000"]


def test_launch_opens_the_window_by_default_and_the_browser_on_request():
    import cli

    ap = cli.build_parser() if hasattr(cli, "build_parser") else None
    src = (REPO / "backend" / "cli.py").read_text(encoding="utf-8")
    assert 'args.window = not getattr(args, "browser", False)' in src
    assert '"--browser"' in src and '"--window"' in src
    _ = ap


def test_close_question_and_background_texts_exist_in_english_and_turkish():
    for lang in ("en", "tr"):
        t = desktop.TEXT[lang]
        assert "{n}" in t["busy"] and t["busy_title"]


# ------------------------------------------------------------------ in-app updates

def _notes_body() -> str:
    return ("Faster clips and a calmer update.\n\n### New\n- One\n\n<!-- lang:tr -->\nDaha hızlı klipler.\n\n"
            "### Yeni\n- Bir\n")


def test_notes_come_in_the_ui_language_with_english_fallback():
    tr = autoupdate.notes_for(_notes_body(), "tr")
    assert tr["lang"] == "tr" and tr["summary"] == "Daha hızlı klipler." and "### Yeni" in tr["markdown"]
    de = autoupdate.notes_for(_notes_body(), "de")
    assert de["lang"] == "en" and de["summary"].startswith("Faster clips")


def _installer_release(server, monkeypatch, version="99.0.0", data=b"MZ fake installer " * 500):  # noqa: F811
    base, h = server
    name = f"ClipShift-Setup-{version}.exe"
    h.files[f"/{name}"] = data
    h.files[f"/{name}.sha256"] = f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()
    rel = _release(base, version, data)
    rel["body"] = _notes_body()
    h.json_routes["/latest"] = rel
    monkeypatch.setenv("SHARKYCLIPS_INSTALL_KIND", "installer")
    monkeypatch.setenv("SHARKYCLIPS_UPDATE_API", f"{base}/latest")
    monkeypatch.setattr(updater, "authenticode", lambda p: {"status": "NotSigned"})
    return base, h, data


@pytest.fixture()
def fresh_update_state(monkeypatch):
    monkeypatch.delenv("SHARKYCLIPS_NO_UPDATE_CHECK", raising=False)
    autoupdate._LAST.clear()
    config.update(update_snoozed_day=None, update_auto_check=True)
    autoupdate.dismiss_failed()
    for old in appinstall.updates_dir().glob("ClipShift-Setup-*"):  # throwaway test home
        old.unlink()
    yield
    autoupdate._LAST.clear()
    config.update(update_snoozed_day=None, update_auto_check=True)
    autoupdate.dismiss_failed()


def test_daily_check_offers_a_newer_release_and_later_hides_it_for_today(server, monkeypatch, fresh_update_state):  # noqa: F811
    _installer_release(server, monkeypatch)
    config.update(ui_language="tr")
    try:
        st = autoupdate.check_now()
        assert st["available"] and st["latest"] == "99.0.0"
        n = autoupdate.notice("tr")
        assert n["available"]["version"] == "99.0.0" and not n["available"]["snoozed"]
        assert n["available"]["notes"]["summary"] == "Daha hızlı klipler."
        assert config.get("update_last_check") and time.time() - config.get("update_last_check") < 60
        autoupdate.snooze()  # "Later"
        assert config.get("update_snoozed_day") == date.today().isoformat()
        assert autoupdate.notice("tr")["available"]["snoozed"] is True
        config.update(update_snoozed_day="2000-01-01")  # another day: asks again (once)
        assert autoupdate.notice("tr")["available"]["snoozed"] is False
        config.update(update_auto_check=False)  # Settings: automatic check off -> no notice
        assert autoupdate.notice("tr") is None
    finally:
        config.update(ui_language="en")


def test_no_notice_for_the_same_or_an_older_version(server, monkeypatch, fresh_update_state):  # noqa: F811
    _installer_release(server, monkeypatch, version=__version__)
    autoupdate.check_now()
    assert autoupdate.notice("en") is None
    _installer_release(server, monkeypatch, version="0.0.1")
    autoupdate.check_now()
    assert autoupdate.notice("en") is None


def test_checker_is_off_in_tests_and_never_raises_offline(monkeypatch, fresh_update_state):
    monkeypatch.setenv("SHARKYCLIPS_NO_UPDATE_CHECK", "1")
    assert autoupdate.enabled() is False
    monkeypatch.delenv("SHARKYCLIPS_NO_UPDATE_CHECK")
    monkeypatch.setenv("SHARKYCLIPS_INSTALL_KIND", "installer")
    monkeypatch.setenv("SHARKYCLIPS_UPDATE_API", "https://127.0.0.1:9/latest")  # nothing there
    st = autoupdate.check_now()
    assert st["reason"] == "fetch_failed" and autoupdate.notice("en") is None


def test_download_reports_progress_and_is_verified(server, monkeypatch, fresh_update_state):  # noqa: F811
    _, _, data = _installer_release(server, monkeypatch)
    seen: list[float] = []
    res = updater.apply(on_progress=seen.append)
    assert res["pending_install"] and Path(res["installer"]).read_bytes() == data
    assert seen and seen[-1] == pytest.approx(1.0) and all(0 <= f <= 1 for f in seen)


def test_corrupt_download_is_refused_and_nothing_runs(server, monkeypatch, fresh_update_state):  # noqa: F811
    base, h, data = _installer_release(server, monkeypatch)
    h.files["/ClipShift-Setup-99.0.0.exe"] = data[:-10] + b"tampered!!"  # same size, wrong bytes
    ran = []
    monkeypatch.setattr(updater, "run_installer", lambda *a, **k: ran.append(a))
    with pytest.raises(ClipShiftError):
        updater.apply()
    assert not ran
    assert not list(appinstall.updates_dir().glob("ClipShift-Setup-99.0.0.exe"))


def test_cut_off_download_resumes_and_is_still_verified(server, monkeypatch, fresh_update_state):  # noqa: F811
    base, h, data = _installer_release(server, monkeypatch, data=bytes(range(256)) * 4096 * 3)  # 3 MB
    h.cut_after = 1_500_000  # the connection drops half way, once
    res = updater.apply()
    assert Path(res["installer"]).read_bytes() == data
    assert any(r for _, r in h.hits if r)  # the second request continued with a Range header


def test_a_failed_install_is_noticed_on_the_next_start_and_success_is_forgotten(fresh_update_state, monkeypatch):
    autoupdate.record_attempt("99.0.0", "C:/x/ClipShift-Setup-99.0.0.log")
    assert autoupdate.failed_attempt() is None  # this server started the installer: it is about to close us
    data = json.loads((config.config_dir() / autoupdate.ATTEMPT_FILE).read_text(encoding="utf-8"))
    data["pid_started"] = 1  # the next start (another process)
    (config.config_dir() / autoupdate.ATTEMPT_FILE).write_text(json.dumps(data), encoding="utf-8")
    failed = autoupdate.failed_attempt()
    assert failed and failed["to"] == "99.0.0" and failed["from"] == __version__
    assert autoupdate.notice("en")["failed"]["to"] == "99.0.0"
    autoupdate.dismiss_failed()
    assert autoupdate.failed_attempt() is None
    # the update worked: the running version is the new one -> forgotten at start
    autoupdate.record_attempt(__version__)
    autoupdate.note_start()
    assert not (config.config_dir() / autoupdate.ATTEMPT_FILE).exists()


def test_run_installer_notes_the_attempt_first(tmp_path, monkeypatch, fresh_update_state):
    exe = tmp_path / "ClipShift-Setup-99.0.0.exe"
    exe.write_bytes(b"MZ")
    calls = []
    from sharkyclips import procs

    envs = []
    monkeypatch.setattr(procs, "launch_app", lambda cmd, env=None: calls.append(cmd) or envs.append(env) or 4242)
    monkeypatch.setenv("SHARKYCLIPS_SUPERVISED", "1")  # the server's own marker
    monkeypatch.setenv("SHARKYCLIPS_INSTALLER_ARGS", "/SCTESTFAIL=1 /DIR=C:\\evil")
    assert updater.run_installer(exe, "99.0.0") == 4242
    att = json.loads((config.config_dir() / autoupdate.ATTEMPT_FILE).read_text(encoding="utf-8"))
    assert att["to"] == "99.0.0" and att["from"] == __version__
    cmd = calls[0]
    assert "/VERYSILENT" in cmd and "/RELAUNCH=1" in cmd and "/SCTESTFAIL=1" in cmd
    assert not any(a.startswith("/DIR") for a in cmd)  # only /SCTEST* test switches pass
    # the ClipShift the installer starts again must not think it is the inner server (it hung)
    assert envs[0] is not None and "SHARKYCLIPS_SUPERVISED" not in envs[0]
    assert envs[0].get("SHARKYCLIPS_HOME") == os.environ["SHARKYCLIPS_HOME"]


def test_admin_installed_copy_is_not_updated_silently(server, monkeypatch, fresh_update_state):  # noqa: F811
    _installer_release(server, monkeypatch)
    monkeypatch.setattr(updater, "_writable", lambda folder: False)
    with pytest.raises(ClipShiftError) as e:
        updater.apply()
    assert "administrator" in e.value.message


# ------------------------------------------------------------------ API

@pytest.fixture()
def client():
    from sharkyclips.web.app import app

    with TestClient(app) as c:
        yield c


def test_update_with_running_jobs_asks_first_then_waits(client, monkeypatch, fresh_update_state):
    from sharkyclips.web import app as webapp

    class J:
        kind, status = "render", "running"

    monkeypatch.setattr(webapp.jobs, "jobs", lambda: [J()])
    r = client.post("/api/update", json={})
    assert r.status_code >= 400 and r.json()["code"] == "update_busy" and "1 job" in r.json()["error"]
    seen = {}
    monkeypatch.setattr(webapp.jobs, "submit", lambda *a, **k: seen.update(kind=a[0]) or type(
        "X", (), {"to_dict": lambda self: {"id": "u1", "kind": "update"}})())
    r = client.post("/api/update", json={"when_idle": True, "restart": True})
    assert r.status_code == 200 and seen["kind"] == "update"


def test_notice_snooze_dismiss_and_auto_check_endpoints(client, fresh_update_state):
    r = client.get("/api/update/notice").json()
    assert r["auto_check"] is True and r["notice"] is None
    assert client.post("/api/update/auto", json={"on": False}).json() == {"auto_check": False}
    assert config.get("update_auto_check") is False
    client.post("/api/update/auto", json={"on": True})
    assert client.post("/api/update/snooze").json()["ok"]
    assert config.get("update_snoozed_day") == date.today().isoformat()
    autoupdate.record_attempt("99.0.0")
    data = json.loads((config.config_dir() / autoupdate.ATTEMPT_FILE).read_text(encoding="utf-8"))
    data["pid_started"] = 1
    (config.config_dir() / autoupdate.ATTEMPT_FILE).write_text(json.dumps(data), encoding="utf-8")
    app_state = client.get("/api/app").json()
    assert app_state["update_notice"]["failed"]["to"] == "99.0.0"
    assert app_state["window"]["mode"] in ("browser", "closed", "window")
    assert client.post("/api/update/dismiss-failed").json()["ok"]
    assert client.get("/api/app").json()["update_notice"] is None


def test_test_job_endpoint_only_exists_when_asked(client):
    assert client.post("/api/test/sleep-job", json={"seconds": 1}).status_code in (404, 405)


# ------------------------------------------------------------------ installer script

def test_installer_keeps_the_old_version_until_the_new_one_is_in():
    iss = (REPO / "installer" / "windows" / "ClipShift.iss").read_text(encoding="utf-8")
    assert "[InstallDelete]" not in iss  # never delete the old version before the new one is copied
    for part in ("procedure BackupPrevious", "procedure RestorePrevious", "procedure DeinitializeSetup",
                 "RecoverInterruptedUpdate", "if CurStep = ssInstall then", "InstallDone := True"):
        assert part in iss, part
    assert re.search(r"PrivilegesRequired=lowest", iss)  # per user: an update never asks for admin (UAC)
    assert iss.count('AppUserModelID: "ClipShift.App"') == 2
    assert desktop.APP_ID == "ClipShift.App"
    assert "WebView2Installed" in iss and "SignedByMicrosoft" in iss and "/silent /install" in iss
    assert '"{app}\\_previous"' in iss  # the uninstaller removes a left-over backup


def test_installer_build_makes_wheels_for_source_only_packages():
    src = (REPO / "installer" / "windows" / "build_installer.py").read_text(encoding="utf-8")
    assert "proxy_tools" in src and "--find-links" in src
    req = (REPO / "backend" / "requirements.txt").read_text(encoding="utf-8")
    assert re.search(r"^pywebview>=", req, re.M)


def test_update_job_is_never_held_back_by_the_governor(tmp_path):
    """1.2.97 real test: the governor (busy PC, a game) silently held the update download for
    minutes. An update is a light download the user asked for: it runs; a render still waits."""
    import threading
    import time

    from sharkyclips import governor
    from sharkyclips.web.jobs import JobManager

    g = governor.Governor()  # not started: driven by hand
    old = governor._gov
    governor._gov = g
    g._go.clear()  # paused
    try:
        jm = JobManager(store=tmp_path / "_queue.json")
        ran = threading.Event()

        def update(job):
            governor.checkpoint()  # inner safe points don't pause it either
            ran.set()
            return {"ok": True}

        upd = jm.submit("update", "net", None, {"platform": "update"}, update)
        render = jm.submit("render", "gpu", None, {}, lambda job: {"ok": True})
        assert ran.wait(5), "the update job waited for the governor"
        end = time.time() + 5
        while upd.status != "done" and time.time() < end:
            time.sleep(0.05)
        assert upd.status == "done"
        time.sleep(0.5)
        assert render.status in ("queued", "running") and render.paused  # heavy work still waits
    finally:
        g._go.set()
        governor._gov = old


def test_update_download_runs_beside_a_render_and_a_video_download(tmp_path):
    """1.2.97 real installer test: the update job sat in the io lane behind a running job, so
    "download now, install when finished" only downloaded after it. Own net slot: it runs at once."""
    import threading

    from sharkyclips.web.jobs import JobManager

    jm = JobManager(store=tmp_path / "_queue.json")
    release = threading.Event()
    busy = [jm.submit(kind, lane, None, {}, lambda job: release.wait(10) and {"ok": True})
            for kind, lane in (("render", "gpu"), ("import", "io"), ("upload", "net"))]
    try:
        end = time.time() + 5
        while any(j.status != "running" for j in busy) and time.time() < end:
            time.sleep(0.05)
        upd = jm.submit("update", "net", None, {"platform": "update"}, lambda job: {"ok": True})
        end = time.time() + 5
        while upd.status != "done" and time.time() < end:
            time.sleep(0.05)
        assert upd.status == "done", "the update download waited for another job"
        assert all(j.status == "running" for j in busy)
    finally:
        release.set()


def test_update_endpoint_uses_its_own_net_slot():
    import inspect

    from sharkyclips.web import app as webapp

    src = inspect.getsource(webapp.api_update_apply)
    assert 'jobs.submit("update", "net", None, {"platform": "update"}' in src


def test_late_drop_path_waits_for_webview2_paths():
    """1.2.97: the drop event can reach Python before WebView2 reports the dropped files' paths."""
    import threading

    pytest.importorskip("webview")
    from webview.dom import _dnd_state

    before = list(_dnd_state["paths"])
    try:
        threading.Timer(0.3, lambda: _dnd_state["paths"].append(("my%20clip.mp4", "C:/v/my%20clip.mp4"))).start()
        assert desktop._late_drop_path("my clip.mp4") == "C:/v/my clip.mp4"
        assert ("my%20clip.mp4", "C:/v/my%20clip.mp4") not in _dnd_state["paths"]
        assert desktop._late_drop_path("other.mp4", wait=0.1) is None
        assert desktop._late_drop_path(None) is None
    finally:
        _dnd_state["paths"][:] = before
