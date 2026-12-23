"""1.2.90: a League of Legends match is over although its process stays open (the end-of-game
screen), and the dev guard checks every known game before heavy work.

matchend.over() (GameEnd / API silent from the LoL recorder, else an idle process) is what the
governor, the channel downloads' "a game is running" wait and scripts/game_guard.py use.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from sharkyclips import channels, config, governor
from sharkyclips.game import lolive, matchend
from sharkyclips.sysmon import Sample, UserState

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import game_guard  # noqa: E402

CFG = {"perf_idle_minutes": 3, "perf_gpu_temp_limit": 85, "perf_pause_fullscreen": True,
       "perf_pause_video": True, "perf_pause_busy": True, "perf_pause_games": True}
LOL = "league of legends"


@pytest.fixture(autouse=True)
def _clean():
    matchend.reset()
    lolive._ended.clear()
    lolive._live.clear()
    yield
    matchend.reset()
    lolive._ended.clear()
    lolive._live.clear()


class Cpu:
    """A fake process CPU counter (seconds of CPU used so far)."""

    def __init__(self):
        self.s = 100.0

    def __call__(self, pid):
        return self.s


def _sample(fg_name: str, fg_pid: int, gpu_pids=None) -> Sample:
    return Sample(t=0, cpu=10, cpu_ours=5, ram_used_mb=4000, ram_total_mb=16000, ram_ours_mb=500, gpu=10,
                  gpu_ours=0, vram_used_mb=1000, vram_total_mb=8192, vram_ours_mb=0, gpu_temp=50,
                  per_process_gpu=True, gpu_pids=gpu_pids or {},
                  user=UserState(idle_seconds=1, fg_name=fg_name, fg_pid=fg_pid))


def test_idle_process_is_measured_over_a_full_window():
    cpu = Cpu()
    assert matchend.idle(7, now=0, cpu_seconds=cpu) is None  # nothing measured yet: still playing
    cpu.s += 8.0  # 8 s of CPU in 10 s = 80 % of a core (a match)
    assert matchend.idle(7, now=10, cpu_seconds=cpu) is None  # half a window
    cpu.s += 8.0
    assert matchend.idle(7, now=20, cpu_seconds=cpu) is False
    cpu.s += 0.2  # the end-of-game screen: 1 % of a core
    assert matchend.idle(7, now=40, cpu_seconds=cpu) is True
    cpu.s += 15.0  # busy again (a new match in the same process)
    assert matchend.idle(7, now=60, cpu_seconds=cpu) is False
    assert matchend.idle(8, now=60, cpu_seconds=lambda pid: None) is None  # gone / no access


def test_only_lingering_games_are_checked():
    cpu = Cpu()
    for t in (0, 30, 60):  # never uses any CPU
        assert matchend.over(5, "deltaforceclient-win64-shipping", now=t, cpu_seconds=cpu) is False
        assert matchend.over(5, "cs2.exe", now=t, cpu_seconds=cpu) is False
    assert matchend.over(None, LOL) is False


def test_recorder_marks_decide_before_the_cpu():
    busy = Cpu()
    lolive._mark(11, "ended", reason="game_end", game_time=1500.0)
    assert lolive.match_state(11) == "ended"
    assert matchend.over(11, "League of Legends.exe", now=0, cpu_seconds=busy) is True  # at once, no window
    lolive._mark(11, "live")  # a new match in the same process
    assert lolive.match_state(11) == "live"
    idle = Cpu()
    for t in (0, 30, 60):
        assert matchend.over(11, LOL, now=t, cpu_seconds=idle) is False  # a live match never counts as over
    lolive._mark(11, None)
    assert lolive.match_state(11) is None
    # no recorder (off / never saw it): an idle LoL process counts as over after one window
    assert matchend.over(11, LOL, now=100, cpu_seconds=idle) is False
    assert matchend.over(11, LOL, now=125, cpu_seconds=idle) is True


def test_governor_does_not_pause_for_a_finished_match():
    s = _sample(LOL, 50)
    assert governor.decide("silent", s, CFG, {}, {999}, set()).reason == "game"
    d = governor.decide("silent", s, CFG, {}, {999}, set(), ended_pids={50})
    assert d.reason != "game" and not d.paused
    # alt-tabbed out: a finished match behind other windows that still draws a little doesn't pause either
    s2 = _sample("code", 1, gpu_pids={50: 40.0})
    assert governor.decide("silent", s2, CFG, {}, {999}, set(), games_running={50: LOL}).reason == "game"
    d2 = governor.decide("silent", s2, CFG, {}, {999}, set(), games_running={50: LOL}, ended_pids={50})
    assert not d2.paused


def test_governor_tick_uses_the_recorder_mark(monkeypatch):
    g = governor.Governor.__new__(governor.Governor)
    g._games = {50: LOL, 60: "deltaforceclient-win64-shipping"}
    assert g._ended_matches() == set()
    lolive._mark(50, "ended", reason="game_end", game_time=900.0)
    assert g._ended_matches() == {50}  # Delta Force is never "over" while it runs


def _procs(*rows):
    return [SimpleNamespace(pid=pid, info={"name": name}) for pid, name in rows]


def test_channel_wait_ignores_a_finished_match(monkeypatch):
    import psutil

    monkeypatch.delenv("SHARKYCLIPS_GAME_RUNNING", raising=False)
    real_get = config.get
    monkeypatch.setattr(config, "get", lambda k, *a: "silent" if k == "performance_mode" else real_get(k, *a))
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: _procs((50, "League of Legends.exe"), (3, "code.exe")))
    monkeypatch.setattr(matchend, "_cpu_seconds", lambda pid: 100.0)
    assert channels.game_running() == LOL
    lolive._mark(50, "ended", reason="api_silent", game_time=600.0)
    assert channels.game_running() is None
    monkeypatch.setattr(psutil, "process_iter",
                        lambda attrs=None: _procs((50, "League of Legends.exe"), (70, "DeltaForceClient-Win64-Shipping.exe")))
    assert channels.game_running() == "deltaforceclient-win64-shipping"


def test_dev_guard_sees_every_known_game(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.json").write_text('{"perf_games": ["mygame*"]}', encoding="utf-8")
    pats = game_guard.game_patterns(home)
    assert "deltaforce*" in pats and LOL in pats and "mygame*" in pats  # built-in list + the owner's own
    busy = {"s": 0.0}

    def cpu(pid):
        busy["s"] += 5.0 if pid == 50 else 0.0
        return busy["s"] if pid == 50 else 100.0

    monkeypatch.setattr(matchend, "_cpu_seconds", cpu)
    run = lambda *rows: game_guard.running_games(home, sample_s=0.01, procs=_procs(*rows))  # noqa: E731
    assert run((1, "LeagueClient.exe"), (2, "RiotClientServices.exe"), (3, "code.exe")) == []  # lobbies
    assert run((4, "DeltaForceClient-Win64-Shipping.exe")) == ["deltaforceclient-win64-shipping"]
    assert run((5, "MyGame-Win64.exe")) == ["mygame-win64"]
    assert run((50, "League of Legends.exe")) == [LOL]  # a match uses the CPU
    assert run((51, "League of Legends.exe")) == []  # the end-of-game screen (idle) is not a game


def test_dev_guard_blocks_and_can_be_overridden(monkeypatch, capsys):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("SHARKYCLIPS_NO_GAME_GUARD", raising=False)
    monkeypatch.delenv("SHARKYCLIPS_RUN_DURING_GAME", raising=False)
    monkeypatch.setattr(game_guard, "running_games", lambda: ["deltaforceclient-win64-shipping"])
    assert game_guard.check("the test run") == 3
    assert "NOT started" in capsys.readouterr().out
    monkeypatch.setenv("SHARKYCLIPS_RUN_DURING_GAME", "1")  # the owner said "maç sırasında çalıştır"
    assert game_guard.check("the test run") == 0
    monkeypatch.delenv("SHARKYCLIPS_RUN_DURING_GAME")
    monkeypatch.setenv("CI", "true")
    assert game_guard.check("the test run") == 0
    monkeypatch.delenv("CI")
    monkeypatch.setattr(game_guard, "running_games", lambda: [])
    assert game_guard.check("the test run") == 0
