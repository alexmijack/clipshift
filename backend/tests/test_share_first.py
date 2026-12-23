"""1.2.108 "sharing never waits for clipping": the share lane runs next to the analysis, the analysis steps
aside at a safe point only when both can't use the GPU together (gpugate.py), nothing starts over, no deadlock;
an upload never waits for other network work; a game-style pause for a video / busy PC doesn't hold a share."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace as NS

import pytest

from sharkyclips import config, governor, gpugate, memory, publishing as P
from sharkyclips.web.jobs import JobManager
from test_jobs import Gate, wait_for
from test_publishing import _clean_projects, _project, cfg, yt  # noqa: F401 - fixtures


@pytest.fixture
def jm(tmp_path):
    gpugate.reset()
    yield JobManager(store=tmp_path / "_queue.json")
    gpugate.reset()


class LongGate(Gate):
    """Blocks much longer than any share may take: a share that waits for it fails the test."""

    def __call__(self, job):
        self.started.set()
        assert self.go.wait(90)


class Analysis:
    """A long analysis: counts its steps at safe points (governor.checkpoint), with a loaded "Whisper"."""

    def __init__(self, steps: int = 100_000):
        self.n, self.steps, self.stop = 0, steps, threading.Event()
        self.model = NS(loaded=True, device="cuda", log=[])
        self.model.unload_model = lambda: (self.model.log.append("out"), setattr(self.model, "loaded", False))
        self.model.load_model = lambda: (self.model.log.append("in"), setattr(self.model, "loaded", True))

    def __call__(self, job):
        with memory.exclusive_model("whisper", lambda: self.model, release=lambda m: None):
            while self.n < self.steps and not self.stop.is_set():
                governor.checkpoint()
                assert self.model.loaded, "a step ran while the model was away"
                self.n += 1
                time.sleep(0.005)
        return self.n


def _slow_share(order, name, need_model=True, seconds=0.15, free=None):
    def run(job):
        gpugate.room()
        if need_model:
            with memory.exclusive_model("whisper-small", lambda: name, release=lambda m: None):
                order.append(name)
                time.sleep(seconds)
        else:
            order.append(name)
            time.sleep(seconds)
        return name

    return run


def test_a_share_starts_at_once_and_the_analysis_continues_where_it_was(jm, monkeypatch):
    monkeypatch.setattr(gpugate, "LINGER_S", 0.2)
    monkeypatch.setattr(gpugate, "free_vram_mb", lambda: 100.0)  # the card is full
    a = Analysis()
    main = jm.submit("transcribe", "gpu", "long", {}, a)
    wait_for(lambda: a.n > 5)
    behind = jm.submit("highlights", "gpu", "other", {}, Gate(result=1))  # the line behind the analysis
    order: list[str] = []
    t0 = time.monotonic()
    share = jm.submit("export", "share", "p1", {}, _slow_share(order, "one"))
    seen: set = set()
    while share.finished is None and time.monotonic() - t0 < 10:
        seen.add(main.to_dict()["paused"])
        time.sleep(0.005)
    assert share.status == "done" and time.monotonic() - t0 < 8
    assert behind.status == "queued" and main.status == "running"  # the share passed both
    assert "share" in seen  # "Briefly paused for sharing"
    assert a.model.log[:1] == ["out"]
    at = a.n
    wait_for(lambda: a.n > at + 5)  # it goes on from its own step, with its model back
    assert a.model.log == ["out", "in"] and main.to_dict()["paused"] is None and main.paused_seconds() > 0
    a.stop.set()
    wait_for(lambda: main.status == "done")
    assert main.result == a.n and main.attempt == 1
    wait_for(lambda: behind.status == "running")
    behind.fn.go.set()
    wait_for(lambda: behind.status == "done")


def test_three_shares_in_a_row_pause_the_analysis_once_and_nothing_locks_up(jm, monkeypatch):
    monkeypatch.setattr(gpugate, "free_vram_mb", lambda: 100.0)
    monkeypatch.setattr(gpugate, "LINGER_S", 0.4)
    a = Analysis()
    main = jm.submit("highlights", "gpu", "long", {}, a)
    wait_for(lambda: a.n > 3)
    order: list[str] = []
    js = [jm.submit("export", "share", "p1", {}, _slow_share(order, f"s{i}"), key=f"e{i}") for i in range(3)]
    ups = [jm.submit("upload", "net", "p1", {}, lambda j: "up", key=f"u{i}") for i in range(3)]
    wait_for(lambda: all(j.status == "done" for j in [*js, *ups]), 10)
    assert order == ["s0", "s1", "s2"]
    at = a.n
    wait_for(lambda: a.n > at + 3)
    assert a.model.log == ["out", "in"]  # out once, back once: not between two shares
    a.stop.set()
    wait_for(lambda: main.status == "done")
    assert gpugate.view() == {"main": None, "parked": False, "wants": [], "owner": None}


def test_enough_graphics_memory_both_run_side_by_side(jm, monkeypatch):
    monkeypatch.setattr(gpugate, "free_vram_mb", lambda: 4000.0)
    a = Analysis()
    jm.submit("transcribe", "gpu", "long", {}, a)
    wait_for(lambda: a.n > 3)

    def run(job):  # the share only ends once the analysis made five more steps next to it (no clock: slow CI PCs)
        where, at = gpugate.room(), a.n
        wait_for(lambda: a.n > at + 5, 20)
        return where

    share = jm.submit("export", "share", "p1", {}, run)
    wait_for(lambda: share.finished is not None, 25)
    assert share.status == "done" and share.result == "parallel", share.error
    assert a.model.log == []  # the analysis never stopped
    a.stop.set()


def test_a_cancelled_or_failed_share_never_keeps_the_analysis_waiting(jm, monkeypatch):
    monkeypatch.setattr(gpugate, "free_vram_mb", lambda: 100.0)
    monkeypatch.setattr(gpugate, "LINGER_S", 0.1)
    a = Analysis()
    main = jm.submit("transcribe", "gpu", "long", {}, a)
    wait_for(lambda: a.n > 3)

    def broken(job):
        gpugate.acquire()
        raise RuntimeError("boom")

    bad = jm.submit("export", "share", "p1", {}, broken, key="bad")
    wait_for(lambda: bad.status == "error")

    def endless(job):
        gpugate.acquire()
        while True:
            governor.checkpoint()
            time.sleep(0.01)

    gone = jm.submit("export", "share", "p1", {}, endless, key="gone")
    wait_for(lambda: gpugate.owns(gone))
    jm.cancel(gone.id)
    wait_for(lambda: gone.status == "cancelled")
    at = a.n
    wait_for(lambda: a.n > at + 3)
    # the analysis itself cancelled while it is out of the way: the share still finishes
    last = jm.submit("export", "share", "p1", {}, _slow_share([], "x", seconds=0.5), key="last")
    wait_for(lambda: gpugate.owns(last))
    jm.cancel(main.id)
    wait_for(lambda: main.status == "cancelled" and last.status == "done")


def test_everything_the_shared_clip_waits_for_moves_ahead(jm):
    gate = Gate()
    jm.submit("transcribe", "gpu", "long", {}, gate)
    wait_for(gate.started.is_set)
    order: list[str] = []
    other = jm.submit("render", "gpu", "p1", {"clip_id": "c02"}, lambda j: order.append("other"), key="r:c02")
    jm.submit("swearscan", "gpu", "p1", {"clip_ids": ["c01"]}, lambda j: order.append("swear"), key="s")
    r = jm.submit("render", "gpu", "p1", {"clip_id": "c01"}, lambda j: order.append("render"), key="r:c01")
    assert jm.hurry_clip("p1", "c01") == 2 and jm.hurry_clip("p1", "c01") == 0
    wait_for(lambda: r.status == "done")
    assert order == ["swear", "render"] and other.status == "queued"
    gate.go.set()
    wait_for(lambda: other.status == "done")


def test_two_jobs_never_write_one_projects_files_at_once(jm):
    gate = Gate()
    jm.submit("highlights", "gpu", "p1", {}, gate)
    wait_for(gate.started.is_set)
    order: list[str] = []
    s = jm.submit("swearscan", "share", "p1", {"clip_ids": ["c01"]}, lambda j: order.append("swear"), key="s")
    r = jm.submit("render", "share", "p1", {"clip_id": "c01"}, lambda j: order.append("render"), key="r")
    free = jm.submit("export", "share", "p2", {"clip_id": "c01"}, lambda j: order.append("p2"), key="x")
    wait_for(lambda: free.status == "done")  # another project's clip doesn't wait for it
    assert s.status == r.status == "queued"  # the render keeps its place behind its swear check
    gate.go.set()
    wait_for(lambda: r.status == "done")
    assert order == ["p2", "swear", "render"]


def test_a_shares_upload_never_waits_for_other_network_work(jm):
    gates = {k: LongGate() for k in ("full_upload", "yt_stats", "manual")}
    for k, g in gates.items():
        jm.submit(k, "net", "long", {}, g)
    for g in gates.values():
        wait_for(g.started.is_set)
    t0 = time.monotonic()
    up = jm.submit("upload", "net", "p1", {"clip_id": "c01"}, lambda j: "up")
    wait_for(lambda: up.status == "done")
    assert time.monotonic() - t0 < 5
    for g in gates.values():
        g.go.set()


def test_a_video_playing_or_a_busy_pc_pauses_the_analysis_not_the_share(monkeypatch):
    g = governor.Governor()
    monkeypatch.setattr(governor, "_gov", g)
    share, upload, main = (NS(kind="export", lane="share"), NS(kind="upload", lane="net"),
                           NS(kind="transcribe", lane="gpu"))
    g._go.clear()
    for reason, ok in (("video", True), ("busy", True), ("fullscreen", True), ("game", False), ("streaming", False)):
        g.decision.reason = reason
        assert governor.goes_on(share) is ok and governor.goes_on(main) is False, reason
        assert governor.may_upload() is ok, reason
    g.decision.reason = "thermal"
    assert governor.goes_on(upload) and not governor.goes_on(share) and governor.may_upload()
    g._go.set()
    assert governor.may_upload()


def test_a_download_both_need_never_steps_aside(jm, monkeypatch):
    """The lock rule: a job that holds a lock the share may need doesn't park."""
    monkeypatch.setattr(gpugate, "free_vram_mb", lambda: 100.0)
    lock, waited = threading.Lock(), []

    def main(job):
        for _ in range(40):
            with lock, governor.holding_lock():
                waited.append(governor.checkpoint())
                time.sleep(0.005)
        while not job.cancel_requested:
            governor.checkpoint()
            time.sleep(0.005)

    m = jm.submit("transcribe", "gpu", "long", {}, main)
    wait_for(lambda: len(waited) > 2)

    def run(job):
        gpugate.room(wait_s=0.1)
        with lock:
            pass
        gpugate.acquire()

    s = jm.submit("export", "share", "p1", {}, run)
    wait_for(lambda: s.status == "done")
    assert not any(waited)
    jm.cancel(m.id)
    wait_for(lambda: m.status == "cancelled")


# ===================================================================== the whole way, with a fake YouTube


def _share_now(project, cids):
    from sharkyclips.web import publishing as WP

    for cid in cids:
        P.put({**WP._item_for(project, cid), "now": True})


def _run_until(pred, timeout=120):
    from sharkyclips.web.publishing import scheduler

    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, "timed out"
        scheduler.tick()
        time.sleep(0.05)


@pytest.mark.requires_ffmpeg
def test_sharing_during_a_long_analysis_uploads_without_waiting(yt, monkeypatch):  # noqa: F811
    """One clip, then three in a row, while another video's analysis keeps the GPU line busy. Before 1.2.108 the
    share's export sat behind it (shown below: in the old lane nothing happens)."""
    from sharkyclips.web import app as A

    gpugate.reset()
    monkeypatch.setattr(gpugate, "free_vram_mb", lambda: 100.0)
    monkeypatch.setattr(gpugate, "LINGER_S", 0.3)
    config.update(publish_defaults={"cover": {"kind": "none"}})
    p = _project("pub-first", 4)
    before = {f: (p.dir / f).read_bytes() for f in ("highlights.json", "review.json", "transcript.json")}
    a = Analysis()
    main = A.jobs.submit("transcribe", "gpu", "pub-long", {}, a)
    try:
        wait_for(lambda: a.n > 3)
        old = A.submit_export(p.id, "c04", {"format": "mp4_h264", "preset": "youtube_shorts"})  # the old line
        t0 = time.monotonic()
        _share_now(p, ["c01"])
        _run_until(lambda: len(yt.videos) == 1)
        one = time.monotonic() - t0
        assert main.status == "running" and old.status == "queued"
        _share_now(p, ["c02", "c03"])
        _run_until(lambda: len(yt.videos) == 3)
        assert main.status == "running" and old.status == "queued"
        at = a.n
        wait_for(lambda: a.n > at + 5)
        assert a.model.log.count("out") == a.model.log.count("in") >= 1  # stepped aside and came back
        print(f"one share next to the analysis: {one:.1f} s")
    finally:
        a.stop.set()
    wait_for(lambda: old.status == "done", 60)
    assert main.status == "done" and main.attempt == 1
    assert {f: (p.dir / f).read_bytes() for f in before} == before  # clips, scores, words: untouched
    for v in yt.videos.values():
        assert "#shorts" in (v["snippet"]["title"] + v["snippet"]["description"]).lower()


@pytest.mark.requires_ffmpeg
def test_a_rendered_clips_upload_needs_neither_gpu_nor_a_free_lane(yt):  # noqa: F811
    from sharkyclips.web import app as A
    from test_publishing import _ready

    p = _project("pub-ready", 1)
    _ready(p, "c01")
    gates = [LongGate(), LongGate()]
    A.jobs.submit("transcribe", "gpu", "pub-long", {}, gates[0])
    A.jobs.submit("render", "share", "pub-long", {}, gates[1])
    for g in gates:
        wait_for(g.started.is_set)
    try:
        it = P.get(P.key_of(p.id, "c01"))
        P.put({**it, "now": True, "prep": it.get("prep")})
        _run_until(lambda: len(yt.videos) == 1, 45)
    finally:
        for g in gates:
            g.go.set()
