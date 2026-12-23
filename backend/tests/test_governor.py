"""Resource governor: decisions, safe points, process control."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

import psutil
import pytest

from sharkyclips import governor, procs
from sharkyclips.sysmon import Sample, UserState

# perf_pause_games is OFF by default (1.2.84, see test_game_pause_is_off_by_default); the tests of
# the game rules below turn it on
CFG = {"perf_idle_minutes": 3, "perf_gpu_temp_limit": 85, "perf_pause_fullscreen": True,
       "perf_pause_video": True, "perf_pause_busy": True, "perf_pause_games": True}


def sample(**kw) -> Sample:
    user = kw.pop("user", UserState(idle_seconds=5, fg_name="code", fg_pid=1))
    base = dict(t=0, cpu=10, cpu_ours=5, ram_used_mb=4000, ram_total_mb=16000, ram_ours_mb=500,
                gpu=10, gpu_ours=0, vram_used_mb=1000, vram_total_mb=8192, vram_ours_mb=0, gpu_temp=50,
                per_process_gpu=True)
    base.update(kw)
    return Sample(user=user, **base)


def decide(mode="silent", s=None, mem=None, apps=(), cfg=None, override=False, ticks=1):
    mem = {} if mem is None else mem
    d = None
    for _ in range(ticks):
        d = governor.decide(mode, s or sample(), {**CFG, **(cfg or {})}, mem, {999}, set(apps), override)
    return d


def test_silent_throttles_while_user_is_active():
    d = decide()
    assert d.state == "throttled" and d.priority == procs.IDLE
    assert d.cores == max(1, (psutil.cpu_count() or 2) // 2) and d.throttle > 0


def test_game_in_foreground_pauses_silent_only():
    s = sample(user=UserState(idle_seconds=1, fg_name="deltaforceclient-win64-shipping", fg_pid=50))
    assert decide("silent", s).state == "paused"
    assert decide("silent", s).reason == "game"
    assert decide("balanced", s).state == "throttled"
    assert decide("turbo", s).state == "running"


def test_game_list_is_configurable_and_exact():
    s = sample(user=UserState(idle_seconds=1, fg_name="code", fg_pid=50))
    assert decide(s=s).state == "throttled"  # "cod" (Call of Duty) must not match VS Code
    assert decide(s=s, cfg={"perf_games": ["code"]}).reason == "game"


def test_fullscreen_and_video_pause_but_not_sharkyclips_itself():
    full = sample(user=UserState(idle_seconds=1, fg_name="vlc", fg_pid=50, fullscreen=True))
    assert decide(s=full).reason == "fullscreen"
    ours = sample(user=UserState(idle_seconds=1, fg_name="msedge", fg_pid=50, fullscreen=True,
                                 fg_title="ClipShift - Microsoft Edge"))
    assert decide(s=ours).state == "throttled"
    video = sample(video_decode=True, user=UserState(idle_seconds=1, fg_name="chrome", fg_pid=50))
    mem: dict = {}
    assert decide(s=video, mem=mem).state == "throttled"  # one tick could be a thumbnail
    assert decide(s=video, mem=mem).reason == "video"
    ui = UserState(idle_seconds=1, fg_name="chrome", fg_pid=50, fg_title="ClipShift - Google Chrome")
    own_player = sample(video_decode=True, video_apps={"chrome"}, user=ui)
    assert decide(s=own_player, ticks=3).state == "throttled"  # ClipShift's review player
    other = sample(video_decode=True, video_apps={"chrome", "msedge"}, user=ui)
    assert decide(s=other, ticks=2).reason == "video"  # a video in another app still pauses


def test_video_in_the_own_app_window_does_not_pause():
    """1.2.97: in ClipShift' app window python owns the window and WebView2 decodes the video:
    a clip preview there must not pause the queue (a browser video still does)."""
    win = UserState(idle_seconds=1, fg_name="pythonw", fg_pid=50, fg_title="ClipShift")
    own = sample(video_decode=True, video_apps={"msedgewebview2"}, user=win)
    assert decide(s=own, ticks=3).state == "throttled"
    other = sample(video_decode=True, video_apps={"msedgewebview2", "chrome"}, user=win)
    assert decide(s=other, ticks=2).reason == "video"
    teams = UserState(idle_seconds=1, fg_name="ms-teams", fg_pid=60, fg_title="Teams")
    assert decide(s=sample(video_decode=True, video_apps={"msedgewebview2"}, user=teams), ticks=2).reason == "video"


def test_streaming_software_pauses_while_it_encodes():
    assert decide(apps={"obs64"}).state == "throttled"  # OBS just open
    s = sample(video_encode_pids=[1234])
    assert decide(s=s, apps={"obs64"}).reason == "streaming"


def test_busy_other_apps_with_hysteresis():
    mem: dict = {}
    busy = sample(cpu=95, cpu_ours=5)
    assert decide(s=busy, mem=mem, ticks=2).state == "throttled"
    assert decide(s=busy, mem=mem).reason == "busy"  # third busy tick
    calm = sample(cpu=30, cpu_ours=5)
    assert decide(s=calm, mem=mem, ticks=2).reason == "busy"
    assert decide(s=calm, mem=mem).state == "throttled"


def test_away_means_full_speed_but_games_still_win():
    away = sample(user=UserState(idle_seconds=600, fg_name="code", fg_pid=1))
    d = decide(s=away)
    assert d.state == "running" and d.away and d.cores is None and d.throttle == 0
    locked = sample(user=UserState(idle_seconds=10, locked=True))
    assert decide(s=locked).away
    game_away = sample(user=UserState(idle_seconds=600, fg_name="cs2", fg_pid=5))
    assert decide(s=game_away).reason == "game"  # gamepad play doesn't count as input


def test_idle_only_waits_and_override_resumes():
    assert decide(cfg={"perf_idle_only": True}).state == "waiting_idle"
    d = decide(cfg={"perf_idle_only": True}, override=True)
    assert d.state == "throttled" and d.reason == "idle_only"
    s = sample(user=UserState(idle_seconds=1, fg_name="cs2", fg_pid=5))
    d = decide(s=s, override=True)
    assert not d.paused and d.reason == "game"  # running anyway, reason still shown


def test_thermal_guard_in_every_mode():
    mem: dict = {}
    assert decide("turbo", sample(gpu_temp=86), mem=mem).state == "cooling"
    assert decide("turbo", sample(gpu_temp=80), mem=mem).state == "cooling"  # not cool enough yet
    assert decide("turbo", sample(gpu_temp=74), mem=mem).state == "running"
    assert decide("turbo", sample(gpu_temp=82)).throttle > 0  # warm: slow down


def test_vram_headroom():
    assert governor.headroom_mb(8192, {}) == 2048
    assert governor.headroom_mb(4096, {}) == 1024
    assert governor.headroom_mb(24576, {}) == 3072
    assert governor.headroom_mb(8192, {"perf_vram_headroom_mb": 1500}) == 1500


def test_affinity_mask_uses_last_cores():
    assert procs.affinity_mask(4, 8) == 0b11110000
    assert procs.affinity_mask(8, 8) is None
    assert procs.affinity_mask(0, 8) == 0b10000000


class _FakeJob:
    cancel_requested = False
    paused = False


def test_checkpoint_waits_resumes_and_cancels():
    g = governor.Governor()  # not started, no module install: drive it by hand
    old = governor._gov
    governor._gov = g
    try:
        g._go.clear()
        job = _FakeJob()
        out = []

        def worker():
            governor.set_current_job(job)
            try:
                out.append(governor.checkpoint(release=lambda: out.append("released")))
            except governor.JobCancelled:
                out.append("cancelled")

        th = threading.Thread(target=worker)
        th.start()
        time.sleep(0.3)
        assert out == ["released"] and job.paused
        g._go.set()
        th.join(3)
        assert out == ["released", True] and not job.paused

        g._go.clear()
        out.clear()
        th = threading.Thread(target=worker)
        th.start()
        time.sleep(0.3)
        job.cancel_requested = True
        th.join(3)
        assert out == ["released", "cancelled"]
    finally:
        g._go.set()
        governor._gov = old


def test_gate_is_free_without_governor():
    governor.gate()
    assert governor.checkpoint() is False
    assert governor.cpu_threads(3) == 3


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects")
def test_job_object_limits_and_kills_children():
    job = procs.Job(kill_on_close=True)
    assert job.ok
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             creationflags=0x4)  # suspended until it's in the job
    try:
        assert job.assign(child.pid)
        procs.resume_pid(child.pid)
        assert job.set_limits(procs.BELOW_NORMAL, procs.affinity_mask(1))
        assert psutil.Process(child.pid).nice() == psutil.BELOW_NORMAL_PRIORITY_CLASS
        import ctypes

        ctypes.windll.kernel32.CloseHandle(job.handle)  # like the server exiting / crashing
        child.wait(timeout=5)
        assert child.returncode is not None
    finally:
        if child.poll() is None:
            child.kill()


def test_suspend_and_resume_tracked_process():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        procs.track(child)
        procs.suspend_all()
        stopped = (psutil.STATUS_STOPPED, "suspended")
        # SIGSTOP is asynchronous: give the kernel a moment before reading the state (CI flake)
        end = time.time() + 3
        while os.name != "nt" and psutil.Process(child.pid).status() not in stopped and time.time() < end:
            time.sleep(0.02)
        assert psutil.Process(child.pid).status() in stopped or os.name == "nt"
        procs.resume_all()
        assert child.poll() is None
    finally:
        procs.untrack(child)
        child.kill()


def test_game_rendering_behind_other_windows_pauses():
    s = sample(gpu_pids={4242: 60.0})
    assert decide(s=s).state == "throttled"  # without a known game: just another app
    d = governor.decide("silent", s, CFG, {}, {999}, set(), games_running={4242: "league of legends"})
    assert d.reason == "game" and d.detail == "league of legends"
    calm = sample(gpu_pids={4242: 2.0})  # a launcher idling in the background
    assert governor.decide("silent", calm, CFG, {}, {999}, set(),
                           games_running={4242: "leagueclientux"}).state == "throttled"


def test_real_matches_are_in_the_default_list():
    for name in ("league of legends", "deltaforceclient-win64-shipping", "cs2", "valorant-win64-shipping"):
        s = sample(user=UserState(idle_seconds=1, fg_name=name, fg_pid=50))
        assert decide(s=s).reason == "game", name


LOBBIES = ("leagueclient", "leagueclientux", "leagueclientuxrender", "riotclientservices", "riotclientux",
           "deltaforcelauncher", "delta force launcher", "valorant", "steam", "epicgameslauncher")


def test_lobby_client_and_launcher_are_not_games():
    """1.2.84 (owner): only the match process counts. LeagueClient.exe (lobby) is not a game, not even
    when the user's own list still has it or a wildcard ("deltaforce*") matches the launcher."""
    own_list = [*governor.DEFAULT_GAMES, "leagueclient", "leagueclientux", "riotclient*", "valorant", "steam"]
    for name in LOBBIES:
        assert not governor.is_game(name, governor.DEFAULT_GAMES), name
        assert not governor.is_game(name, own_list), name
        s = sample(user=UserState(idle_seconds=1, fg_name=name, fg_pid=50, fullscreen=True))
        d = decide(s=s, cfg={"perf_games": own_list})
        assert d.reason != "game", name
        bg = governor.decide("silent", sample(gpu_pids={77: 90.0}), {**CFG, "perf_games": own_list}, {}, {999},
                             set(), games_running={} if not governor.is_game(name, own_list) else {77: name})
        assert bg.state == "throttled", name
    assert governor.is_game("league of legends", own_list)
    assert not any(governor.is_game(n, governor.DEFAULT_GAMES) for n in governor.NOT_GAMES if "*" not in n)


def test_process_scan_keeps_only_matches(monkeypatch):
    class P:
        def __init__(self, pid, name):
            self.pid, self.info = pid, {"name": name}

    procs_now = [P(1, "LeagueClient.exe"), P(2, "LeagueClientUx.exe"), P(3, "RiotClientServices.exe"),
                 P(4, "League of Legends.exe"), P(5, "DeltaForceLauncher.exe")]
    monkeypatch.setattr(governor.psutil, "process_iter", lambda attrs=None: iter(procs_now))
    g = governor.Governor(busy=lambda: False)
    g._scan_processes({})
    assert g._games == {4: "league of legends"}


def test_game_pause_is_off_by_default(monkeypatch):
    """1.2.84 (owner): pausing for a game runs only when the user turns it on in Settings - also no
    pause through the fullscreen rule or a match rendering behind other windows, and no VOD wait."""
    from sharkyclips import channels, config

    assert config.DEFAULTS["perf_pause_games"] is False
    assert config.DEFAULTS["channel_pause_games"] is False
    default = {**CFG, "perf_pause_games": config.DEFAULTS["perf_pause_games"]}
    for user in (UserState(idle_seconds=1, fg_name="league of legends", fg_pid=50),
                 UserState(idle_seconds=1, fg_name="league of legends", fg_pid=50, fullscreen=True),
                 UserState(idle_seconds=1, fg_name="cs2", fg_pid=50, d3d_fullscreen=True)):
        d = governor.decide("silent", sample(user=user), default, {}, {999}, set())
        assert d.state == "throttled" and d.reason is None, user
    d = governor.decide("silent", sample(gpu_pids={4242: 80.0}), default, {}, {999}, set(),
                        games_running={4242: "league of legends"})
    assert d.state == "throttled" and d.reason is None
    # a fullscreen video player still pauses (that rule is about videos, not games)
    vlc = sample(user=UserState(idle_seconds=1, fg_name="vlc", fg_pid=50, fullscreen=True))
    assert governor.decide("silent", vlc, default, {}, {999}, set()).reason == "fullscreen"
    # turned on: the match pauses Silent mode again
    on = governor.decide("silent", sample(user=UserState(idle_seconds=1, fg_name="league of legends", fg_pid=50)),
                         {**default, "perf_pause_games": True}, {}, {999}, set())
    assert on.state == "paused" and on.reason == "game"
    assert channels.settings()["pause_games"] is False


def test_channel_wait_sees_the_match_not_the_lobby(monkeypatch):
    from sharkyclips import channels

    class P:
        def __init__(self, name):
            self.info = {"name": name}

    monkeypatch.delenv("SHARKYCLIPS_GAME_RUNNING", raising=False)
    running = [P("LeagueClient.exe"), P("LeagueClientUx.exe")]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(running))
    assert channels.game_running() is None  # lobby only
    running.append(P("League of Legends.exe"))
    assert channels.game_running() == "league of legends"


def test_idle_governor_samples_cheaply_and_wakes_for_jobs(monkeypatch):
    busy = {"v": False}
    g = governor.Governor(busy=lambda: busy["v"])
    reads = []
    monkeypatch.setattr(g.monitor.nvml, "read", lambda *a: reads.append(1) or None)
    g.tick()
    assert g.light and g.decision.state == "idle" and reads == []  # GPU untouched
    g.watched()  # the UI is open
    g.tick()
    assert not g.light and reads == [1]
    g._viewer_at = 0
    busy["v"] = True  # a job started
    g.tick()
    assert not g.light


def test_hidden_child_windows(monkeypatch):
    if os.name != "nt":
        pytest.skip("Windows only")
    seen = []
    monkeypatch.setattr(subprocess.Popen, "__init__", lambda self, *a, **kw: seen.append(kw.get("creationflags")))
    monkeypatch.setattr(procs, "_hidden", False)
    procs.hide_child_windows()
    subprocess.Popen(["ffmpeg"])
    subprocess.Popen(["x"], creationflags=0x4)
    subprocess.Popen(["x"], creationflags=0x10)  # CREATE_NEW_CONSOLE: asked for a window
    assert seen == [subprocess.CREATE_NO_WINDOW, 0x4 | subprocess.CREATE_NO_WINDOW, 0x10]


def test_ollama_autostart_link_is_parked_and_restored(tmp_path, monkeypatch):
    from sharkyclips import startup

    start = tmp_path / "Startup"
    start.mkdir()
    (start / "Ollama.lnk").write_bytes(b"lnk")
    monkeypatch.setattr(startup, "startup_dir", lambda: start)
    monkeypatch.setattr(startup, "backup_dir", lambda: tmp_path / "parked")
    assert startup.ollama_autostart_enabled() is True
    assert startup.apply_ollama_autostart(False) is False
    assert not (start / "Ollama.lnk").exists() and (tmp_path / "parked" / "Ollama.lnk").is_file()
    assert startup.apply_ollama_autostart(True) is True
    assert (start / "Ollama.lnk").read_bytes() == b"lnk"


def test_tick_asks_the_job_manager_outside_its_lock():
    """The job list holds its lock and asks the governor (paused_total); the governor's tick
    asks the job list (busy). Holding the governor lock there deadlocked the server."""
    import threading

    seen = []

    def busy():
        free = []
        t = threading.Thread(target=lambda: free.append(g._lock.acquire(timeout=1) and (g._lock.release() or True)))
        t.start()
        t.join()
        seen.append(free[0])
        return False

    g = governor.Governor(busy=busy)
    try:
        g.tick()
    finally:
        procs.resume_all()  # real sensors: a busy PC may make it pause; never leak that
    assert seen and all(seen)


def test_busy_tick_never_asks_the_job_manager_inside_its_lock():
    """1.2.101: the same deadlock on the BUSY path (a job running): tick() asked busy() inside its lock
    (the idle path above was fixed in 1.2.6x, this one was missed). Every busy() call during a tick with
    work queued must find the governor lock free. CI's manual clip check froze exactly like this right
    after "Job done: render" while a swear check was still running."""
    seen = []

    def busy():
        free = []
        t = threading.Thread(target=lambda: free.append(g._lock.acquire(timeout=1) and (g._lock.release() or True)))
        t.start()
        t.join()
        seen.append(free[0])
        return True

    g = governor.Governor(busy=busy)
    try:
        for _ in range(6):  # the process scan runs every 5th tick: both kinds of tick
            g.tick()
    finally:
        g._go.set()
        procs.resume_all()
        g.enforcer.restore_external()
    assert len(seen) >= 6 and all(seen)


def test_paused_total_answers_while_the_governor_lock_is_held():
    """The job list calls paused_total() while it holds its own lock (to_dict of a running job when the
    queue is saved): it must never wait for the governor's lock."""
    g = governor.Governor(busy=lambda: False)
    g._paused_total, g._paused_since = 5.0, time.monotonic() - 2.0
    with g._lock:
        out = []
        t = threading.Thread(target=lambda: out.append(g.paused_total()), daemon=True)
        t.start()
        t.join(2.0)
        assert out and 6.9 < out[0] < 8.0


def test_job_list_and_governor_never_deadlock(tmp_path):
    """The real pair: a job manager that saves its queue (to_dict of running jobs -> paused_total) and a
    governor ticking with busy=jobs.busy, both hammered from threads. Before 1.2.101 this froze within
    seconds; the job list must keep answering."""
    from sharkyclips.web import jobs as J

    g = governor.Governor()
    jm = J.JobManager(store=tmp_path / "_queue.json")
    g.busy = jm.busy
    governor_get = governor.get
    try:
        governor.get = lambda: g  # type: ignore[assignment]
        job = J.Job(id="j1", kind="render", lane="cpu", project_id="p", params={}, fn=None, persist=True)
        job.status = "running"
        jm._jobs[job.id] = job
        stop = threading.Event()

        def saver():
            while not stop.is_set():
                with jm._lock:
                    jm._changed(job)

        def ticker():
            while not stop.is_set():
                g.tick()

        ts = [threading.Thread(target=saver, daemon=True), threading.Thread(target=ticker, daemon=True)]
        for t in ts:
            t.start()
        t0 = time.monotonic()
        answers = 0
        while time.monotonic() - t0 < 3.0:
            got = []
            q = threading.Thread(target=lambda: got.append(jm.list()), daemon=True)
            q.start()
            q.join(2.0)
            assert got, "the job list stopped answering (governor / job list deadlock)"
            answers += 1
        stop.set()
        for t in ts:
            t.join(3.0)
            assert not t.is_alive()
        assert answers > 3
    finally:
        governor.get = governor_get  # type: ignore[assignment]
        g._go.set()
        procs.resume_all()
        g.enforcer.restore_external()
