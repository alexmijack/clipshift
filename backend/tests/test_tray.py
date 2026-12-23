"""1.2.98: closing the window keeps ClipShift in the tray; Start with Windows; tray texts in every language."""

import threading
from pathlib import Path

import pytest

from sharkyclips import config, desktop, languages, startup, tray

LOCALES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "i18n" / "locales"


@pytest.fixture(autouse=True)
def _restore_config():
    before = config.load()
    yield
    cfg = config.load()
    for k in ("close_to_tray", "start_with_windows", "tray_hint_shown", "ui_language"):
        if k in before:
            cfg[k] = before[k]
        else:
            cfg.pop(k, None)
    config.save(cfg)


def test_tray_and_window_texts_in_every_ui_language():
    ui = {p.stem for p in LOCALES.glob("*.ts")}
    assert ui == set(languages.codes()) and len(ui) == 12
    for table in (tray.TEXT, desktop.TEXT):
        assert set(table) == ui
        for lang, texts in table.items():
            assert set(texts) == set(table["en"]), lang
            if lang != "en":  # translated, not English copied over (brand words aside)
                assert texts[next(iter(texts))] != table["en"][next(iter(texts))], lang
    for lang in ui:
        config.update(ui_language=lang)
        assert "3" in tray._t("jobs", n=3)
        assert "2" in desktop._t("busy", n=2)


def test_status_line_priorities():
    config.update(ui_language="en")
    assert tray.status_text({}) == "Ready, nothing running"
    assert tray.status_text({"jobs": 2}) == "Jobs running: 2"
    assert tray.status_text({"jobs": 2, "lol": True}) == "Recording a LoL match"
    assert tray.status_text({"voice": True}) == 'Listening for "clip it"'
    config.update(ui_language="tr")
    assert tray.status_text({"lol": True}) == "LoL maçı kaydediliyor"


def test_close_goes_to_the_tray_by_default():
    assert config.DEFAULTS["close_to_tray"] is True and config.DEFAULTS["start_with_windows"] is False
    config.update(close_to_tray=True)
    assert desktop.close_action(busy=0, tray_ok=True) == "tray"
    assert desktop.close_action(busy=3, tray_ok=True) == "tray"  # jobs keep going, nothing to ask
    assert desktop.close_action(busy=0, tray_ok=False) == "quit"  # no tray icon: a real close
    assert desktop.close_action(busy=2, tray_ok=False) == "ask"
    config.update(close_to_tray=False)
    assert desktop.close_action(busy=0, tray_ok=True) == "quit"
    assert desktop.close_action(busy=1, tray_ok=True) == "ask"


def test_hint_only_once(monkeypatch):
    shown = []
    monkeypatch.setitem(tray._ICON, "icon", type("I", (), {"notify": lambda self, body, title: shown.append(title)})())
    config.update(tray_hint_shown=False, ui_language="en")
    assert tray.hint_once() is True
    assert tray.hint_once() is False
    assert shown == ["ClipShift is still running"] and config.get("tray_hint_shown") is True


def test_hint_waits_for_an_icon(monkeypatch):
    monkeypatch.setattr(tray, "_ICON", {})
    config.update(tray_hint_shown=False)
    assert tray.hint_once() is False and config.get("tray_hint_shown") is False


def test_start_with_windows_shortcut(tmp_path, monkeypatch):
    start = tmp_path / "Startup"
    monkeypatch.setenv("SHARKYCLIPS_STARTUP_DIR", str(start))
    monkeypatch.setattr(startup, "backup_dir", lambda: tmp_path / "parked")
    (start).mkdir()
    (start / "Ollama.lnk").write_bytes(b"other program")  # never touched
    assert startup.app_autostart_enabled() is False
    assert startup.apply_app_autostart(True) is True
    text = (start / "ClipShift.lnk").read_text(encoding="utf-8")
    assert "cli.py" in text and "launch --tray --hidden" in text
    assert startup.apply_app_autostart(False) is False
    assert not (start / "ClipShift.lnk").exists() and (tmp_path / "parked" / "ClipShift.lnk").is_file()
    assert (start / "Ollama.lnk").read_bytes() == b"other program"


def test_settings_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    monkeypatch.setenv("SHARKYCLIPS_STARTUP_DIR", str(tmp_path / "Startup"))
    monkeypatch.setattr(startup, "backup_dir", lambda: tmp_path / "parked")
    c = TestClient(app)
    s = c.get("/api/settings").json()
    assert s["close_to_tray"] is True and s["start_with_windows"] is False
    s = c.put("/api/settings", json={"close_to_tray": False, "start_with_windows": True}).json()
    assert s["close_to_tray"] is False and s["start_with_windows"] is True
    assert (tmp_path / "Startup" / "ClipShift.lnk").is_file()
    s = c.put("/api/settings", json={"start_with_windows": False}).json()
    assert s["start_with_windows"] is False and not (tmp_path / "Startup" / "ClipShift.lnk").exists()


def test_tray_status_api():
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    st = TestClient(app).get("/api/tray/status").json()
    assert set(st) == {"jobs", "lol", "voice"} and st["lol"] is False and st["voice"] is False


def test_hidden_launch_never_shows_a_running_one(monkeypatch):
    """Start with Windows while ClipShift already runs: nothing comes to the front."""
    import cli

    shown = []
    monkeypatch.setattr(cli, "_migrate_windows_shortcuts", lambda: None)
    from sharkyclips import instance

    monkeypatch.setattr(instance, "running", lambda: {"port": 8123})
    monkeypatch.setattr(cli, "_wait_for_running", lambda info: (8123, "9.9.9"))
    monkeypatch.setattr(cli, "_restart_if_outdated", lambda p, v: False)
    monkeypatch.setattr(cli, "_show_running", lambda url: shown.append(url))
    args = cli.build_parser().parse_args(["launch", "--tray", "--hidden"])
    assert cli.cmd_launch(args) == 0 and shown == []
    args = cli.build_parser().parse_args(["launch", "--tray"])
    assert cli.cmd_launch(args) == 0 and shown == ["http://localhost:8123"]


def test_status_poll_redraws_the_menu(monkeypatch):
    redraws = []
    icon = type("I", (), {"update_menu": lambda self: redraws.append(1)})()
    mode = tray._Mode("http://127.0.0.1:1")
    st = tray._Status("http://127.0.0.1:1")
    seq = iter([{}, {"lol": True}, {"lol": True}])
    monkeypatch.setattr(st, "get", lambda: next(seq, {"lol": True}))
    monkeypatch.setattr(mode, "get", lambda: mode.value)
    stopped = threading.Event()
    t = threading.Thread(target=tray.mode_sync_loop, args=(mode, icon, stopped, 0.01, st), daemon=True)
    t.start()
    t.join(0.3)
    stopped.set()
    t.join(1)
    assert len(redraws) == 1  # idle -> LoL match: one redraw, then nothing changes
