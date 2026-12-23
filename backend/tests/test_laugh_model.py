"""1.2.107: an analysis never waits for the laughter model; its download runs in the background, shows
how far it is, and continues where it stopped."""

from __future__ import annotations

import hashlib
import http.server
import io
import tarfile
import threading
import time

import pytest

from sharkyclips import downloads
from sharkyclips.errors import ClipShiftError
from sharkyclips.highlights.signals import SignalUnavailable, laughter


class _Server(http.server.BaseHTTPRequestHandler):
    """Range requests; breaks the connection after `per_call` bytes, or holds it open (`stall`)."""

    data = b""
    per_call: int | None = None
    down = False
    stall: threading.Event | None = None
    calls: list = []

    def do_GET(self):  # noqa: N802
        cls = type(self)
        rng = self.headers.get("Range")
        start = int(rng.split("=")[1].split("-")[0]) if rng else 0
        cls.calls.append(start)
        if cls.down:
            self.connection.close()
            return
        body = self.data[start:]
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if cls.per_call is not None and len(body) > cls.per_call:
            self.wfile.write(body[: cls.per_call])
            self.wfile.flush()
            if cls.stall is not None:
                cls.stall.wait(30)
            self.connection.shutdown(2)
            return
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def wait_for(cond, seconds: float = 20.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def model(tmp_path, monkeypatch):
    """A small stand-in archive on a local server; the download thread is allowed to run."""
    files = {"model.int8.onnx": bytes(range(256)) * 30, "class_labels_indices.csv": b"index,mid,display_name\n" * 40}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
        # random filler (like the big files of the real archive that aren't kept) gives it some size
        for name, data in {**files, "model.onnx": hashlib.shake_256(b"x").digest(2_000_000)}.items():
            info = tarfile.TarInfo(f"x/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    data = buf.getvalue()
    h = type("H", (_Server,), {"data": data, "calls": []})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(laughter, "MODEL_URL", f"http://127.0.0.1:{srv.server_address[1]}/m")
    monkeypatch.setattr(laughter, "MODEL_BYTES", len(data))
    monkeypatch.setattr(laughter, "MODEL_SHA256", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(laughter, "FILE_SHA256", {k: hashlib.sha256(v).hexdigest() for k, v in files.items()})
    monkeypatch.setattr(laughter, "RETRY_S", (0.1,))
    monkeypatch.setattr(laughter, "sherpa_installed", lambda: True)
    monkeypatch.setattr(laughter, "model_dir", lambda: tmp_path / "ced")
    monkeypatch.setattr(laughter, "_thread", None)
    monkeypatch.setattr(laughter, "_dl", {"state": "idle", "done": 0})
    monkeypatch.setattr(downloads, "_sleep", lambda s, c: time.sleep(0.01))
    monkeypatch.delenv("SHARKYCLIPS_NO_LAUGH_DOWNLOAD", raising=False)
    monkeypatch.delenv("SHARKYCLIPS_NO_DOWNLOADS", raising=False)
    yield h
    h.down, h.per_call = False, None  # let a thread that still tries finish before the folder goes
    if h.stall is not None:
        h.stall.set()
    if laughter._thread is not None:
        laughter._thread.join(20)
    srv.shutdown()


def test_the_analysis_goes_on_without_the_model_while_it_downloads(model):
    """The old way: check() downloaded 47 MB itself, and a stuck connection stopped the whole analysis."""
    from sharkyclips.highlights import scorer

    model.per_call, model.stall = 300_000, threading.Event()  # the connection hangs after 300 KB
    results: dict = {}
    status: dict = {}
    t0 = time.monotonic()
    scorer._run_signal(None, "laughter", 0.25, results, status)
    assert time.monotonic() - t0 < 2.0
    assert results == {} and status["laughter"]["status"] == "skipped" and "next analysis" in status["laughter"]["reason"]
    assert wait_for(lambda: 0 < laughter.download_state()["done"] < len(model.data) or downloads.partial_bytes(laughter._archive()) > 0)
    assert laughter.download_state()["state"] == "downloading"
    # a second video meanwhile doesn't start a second download
    thread = laughter._thread
    with pytest.raises(SignalUnavailable):
        laughter.LaughterSignal().check(None)
    assert laughter._thread is thread and laughter.start_download() is True

    # the download gets through: the next analysis uses the model
    model.per_call = None
    model.stall.set()
    assert wait_for(laughter.model_ready)
    thread.join(10)
    laughter.LaughterSignal().check(None)  # no exception
    assert laughter.download_state()["state"] == "ready" and laughter.start_download() is False
    assert not laughter._archive().exists() and not list(laughter.model_dir().glob("*.part"))


def test_a_line_that_breaks_again_and_again_still_gets_there(model):
    """More breaks than fetch()'s tries: every one continues, nothing is fetched twice."""
    model.per_call = 150_000
    assert laughter.start_download()
    laughter._thread.join(60)
    assert laughter.model_ready()
    assert len(model.calls) > 8 and model.calls == sorted(model.calls) and len(set(model.calls)) == len(model.calls)


def test_no_connection_waits_and_goes_on_by_itself(model):
    model.down = True
    laughter.start_download()
    assert wait_for(lambda: laughter.download_state()["state"] == "waiting")
    model.down = False
    assert wait_for(laughter.model_ready)


def test_an_app_restart_continues_the_download(model):
    assert laughter.resume_download() is False and model.calls == []  # nothing was started: nothing to resume
    part = laughter._archive().with_name(laughter._archive().name + ".part")
    part.parent.mkdir(parents=True)
    part.write_bytes(model.data[:700_000])  # what the last run left (the file name is the one older versions used)
    assert laughter.resume_download() is True
    assert laughter.download_state()["done"] >= 700_000
    laughter._thread.join(30)
    assert laughter.model_ready() and model.calls == [700_000]


def test_a_wrong_file_is_never_used_and_not_fetched_forever(model, monkeypatch):
    monkeypatch.setattr(laughter, "MODEL_SHA256", "0" * 64)
    laughter.start_download()
    laughter._thread.join(30)
    assert laughter.download_state()["state"] == "failed" and len(model.calls) == laughter.MAX_DAMAGED
    assert not laughter.model_ready() and downloads.partial_bytes(laughter._archive()) == 0


def test_a_broken_archive_left_on_disk_is_fetched_again(model):
    """Same size, unreadable (a crash while writing): fetched fresh instead of failing for ever."""
    laughter.model_dir().mkdir(parents=True)
    laughter._archive().write_bytes(b"\0" * len(model.data))
    with pytest.raises(ClipShiftError):
        laughter.ensure_model(show_progress=False)
    assert not laughter._archive().exists()
    laughter.ensure_model(show_progress=False)
    assert laughter.model_ready()


def test_the_ui_can_ask_and_the_import_starts_it(model, monkeypatch):
    from fastapi.testclient import TestClient

    from sharkyclips.web import app as appmod

    client = TestClient(appmod.app)
    assert client.get("/api/laugh-model").json() == {"state": "idle", "done": 0, "total": len(model.data)}
    started = []
    monkeypatch.setattr(laughter, "start_download", lambda: started.append(1) or True)
    monkeypatch.setattr(appmod.jobs, "submit", lambda *a, **k: (started.append(a[4]), type("J", (), {"id": "x"})())[1])
    appmod.submit_import("no-such-file.mp4", "gaming", "auto", "t")
    run = started.pop()
    with pytest.raises(Exception):  # noqa: B017 - the file doesn't exist; the model download started before that
        run(type("J", (), {"id": "x", "project_id": None})())
    assert started == [1]


def test_downloads_can_be_switched_off(model, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_NO_LAUGH_DOWNLOAD", "1")
    assert laughter.start_download() is False and model.calls == []
