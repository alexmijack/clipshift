"""1.2.89: LoL match data from the game's local Live Client Data API.

Recorder (game/lolive.py) against a fake API (self-signed HTTPS, random port, real event format):
port discovery (2999 first, then the match process' own ports), events with game + real time, the match
file next to the recordings when the match ends; failures (server gone mid-match, an API that never
answers / hangs, spectator / replay, ARAM) never crash and never write a wrong file; CPU / RAM measured.

Matcher (game/lolmatch.py): game clock -> video time through real time, checked to ±1 s on a synthetic
recording with a known start; low confidence -> the events are not used (the old way runs); the "game"
highlight signal and the titles use them (champion, event, count).
"""

from __future__ import annotations

import json
import os
import time
import tracemalloc
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from fake_lol_client import CHAMPION, ME, FakeGame, make_cert, match_events, openssl
from sharkyclips import config
from sharkyclips.game import lolive, lolmatch
from sharkyclips.project import Project, write_json_atomic

pytestmark = pytest.mark.skipif(openssl() is None, reason="openssl needed for the fake self-signed API")
T0 = 1_765_000_000.0  # the real time the fake match starts


@pytest.fixture(scope="module")
def cert(tmp_path_factory):
    return make_cert(tmp_path_factory.mktemp("lolcert"))


class Clock:
    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def game(cert):
    g = FakeGame()
    g.start(cert)
    yield g
    g.stop()


def _rec(tmp_path, clock, pid=None, port_first=None, obs=None):
    out, recs = tmp_path / "settings" / "lol_matches", tmp_path / "recordings"
    recs.mkdir(parents=True, exist_ok=True)
    return lolive.Recorder(find_pid=(lambda: os.getpid()) if pid is None else pid, port_first=port_first,
                           record_dirs=lambda: [str(recs)], out_dir=lambda: out, clock=clock,
                           obs_status=obs or (lambda: None)), out, recs


def _play(rec, game, clock, until: float, step: float = 20.0) -> None:
    """Move the game clock and real time together, one recorder step each."""
    while game.time < until:
        game.time = min(until, game.time + step)
        clock.t = T0 + game.time
        rec.tick()


# ===================================================================== recording


def test_port_is_found_on_the_match_process_when_2999_does_not_answer(game):
    assert lolive.default_port() is None  # tests never touch a real game on 2999 (conftest)
    assert game.port in lolive.listen_ports(os.getpid())
    assert lolive.find_port(os.getpid()) == game.port
    assert lolive.find_port(os.getpid(), first=game.port) == game.port  # the default port first, when it answers
    assert lolive.find_port(None) is None and not lolive.probe(1)


def test_a_whole_match_is_recorded_into_the_data_folder_only(game, tmp_path):
    clock = Clock(T0)
    rec, out, recs = _rec(tmp_path, clock)
    assert rec.tick() > 0 and rec.state == "recording" and rec.last_port == game.port
    _play(rec, game, clock, 1490)
    assert rec.state == "recording" and (out / "in_progress.json").is_file()  # a crash keeps what it saw
    _play(rec, game, clock, 1520)
    assert rec.state == "ended" and not (out / "in_progress.json").exists()
    files = list(out.glob("lol-match_*.events.json"))
    assert len(files) == 1 and not list(recs.iterdir())  # 1.2.101: nothing in the recording folder
    d = json.loads(files[0].read_text(encoding="utf-8"))
    assert d["player"] == ME and d["champion"] == CHAMPION and d["team"] == "ORDER"
    assert d["mode"] == "CLASSIC" and d["result"] == "Win" and d["end_reason"] == "game_end"
    # 1.2.93: everyone's team + champion (the match timeline tells your team's events from the enemy's)
    assert d["roster"]["Enemy1"] == {"team": "CHAOS", "champion": "Yasuo"}
    assert d["roster"]["Ally1"] == {"team": "ORDER", "champion": "Leona"} and d["roster"]["Sharky"]["champion"] == CHAMPION
    assert abs(d["game_start_wall"] - T0) < 0.01
    names = [e["EventName"] for e in d["events"]]
    for n in ("ChampionKill", "Multikill", "Ace", "BaronKill", "DragonKill", "FirstBlood", "GameEnd"):
        assert n in names, n
    assert d["respawns"] == [{"death": 420.0, "respawn": 442.0}]  # 1.2.109: the one death, until when the player is out
    assert len(d["events"]) == len(match_events())  # every event once (eventID paging + de-duplication)
    pk = next(e for e in d["events"] if e["EventName"] == "Multikill" and e["KillStreak"] == 5)
    assert abs(pk["wall"] - (T0 + 1212.0)) < 0.01  # game time + real time on every event
    st = rec.status()
    assert st["last_file"] == str(files[0]) and st["note"] == "saved:game_end"
    # the same match process after the end: nothing new is started
    rec.tick()
    assert rec.state == "ended" and len(list(out.glob("lol-match_*.json"))) == 1
    # diagnostics: the app's status lists the file (the next real match can be checked afterwards)
    assert json.loads((out / "recorder.json").read_text(encoding="utf-8"))["last_file"] == str(files[0])


def test_obs_recording_start_is_kept_when_obs_records(game, tmp_path):
    clock = Clock(T0 + 30)
    game.time = 30
    rec_start = T0 - 65.0  # OBS started recording 65 s before the match
    rec, out, recs = _rec(tmp_path, clock, obs=lambda: {"active": True, "paused": False,
                                                         "ms": int((clock.t - rec_start) * 1000)})
    _play(rec, game, clock, 1520, step=50)
    d = json.loads(next(out.glob("lol-match_*.json")).read_text(encoding="utf-8"))
    assert abs(d["obs_record_start"] - rec_start) < 0.01


def test_server_gone_mid_match_keeps_the_events(game, tmp_path):
    clock = Clock(T0)
    rec, out, recs = _rec(tmp_path, clock)
    _play(rec, game, clock, 700)
    game.stop()  # the game crashed: its API is gone, the process still shows for a moment
    for _ in range(4):
        clock.t += 10
        rec.tick()  # never raises
    d = json.loads(next(out.glob("lol-match_*.json")).read_text(encoding="utf-8"))
    assert d["end_reason"] == "api_silent" and d["result"] is None
    assert [e["EventName"] for e in d["events"]].count("ChampionKill") == 4


def test_game_closed_mid_match_writes_what_it_saw(game, tmp_path):
    clock = Clock(T0)
    alive = {"on": True}
    rec, out, recs = _rec(tmp_path, clock, pid=lambda: os.getpid() if alive["on"] else None)
    _play(rec, game, clock, 300)
    alive["on"] = False
    rec.tick()
    d = json.loads(next(out.glob("lol-match_*.json")).read_text(encoding="utf-8"))
    assert d["end_reason"] == "game_closed" and rec.state == "idle"


def test_api_that_never_answers_or_hangs_never_crashes(cert, tmp_path):
    clock = Clock(T0)
    rec, out, recs = _rec(tmp_path, clock)  # the match process runs, no API at all (loading screen)
    for _ in range(3):
        assert rec.tick() > 0
    assert rec.state == "waiting_api" and rec.status()["note"] == "no_api" and not list(recs.iterdir())
    g = FakeGame()
    g.start(cert)
    try:
        g.hang = 1.5  # accepts, never answers in time (client timeout 1 s)
        rec2, _o, recs2 = _rec(tmp_path / "b", clock, port_first=g.port)
        t = time.perf_counter()
        rec2.tick()
        assert time.perf_counter() - t < 8 and rec2.match is None and not list(recs2.iterdir())
    finally:
        g.hang = 0
        g.stop()


def test_spectator_or_replay_is_not_recorded(cert, tmp_path):
    g = FakeGame(spectator=True)
    g.start(cert)
    try:
        clock = Clock(T0)
        rec, out, recs = _rec(tmp_path, clock)
        _play(rec, g, clock, 1520, step=60)
        assert rec.state == "spectator" and not list(recs.iterdir()) and not list(out.glob("*.events.json"))
    finally:
        g.stop()


def test_aram_is_recorded_with_its_mode(cert, tmp_path):
    g = FakeGame(mode="ARAM", events=match_events("Lose"))
    g.start(cert)
    try:
        clock = Clock(T0)
        rec, out, recs = _rec(tmp_path, clock)
        _play(rec, g, clock, 1520, step=60)
        d = json.loads(next(out.glob("lol-match_*.json")).read_text(encoding="utf-8"))
        assert d["mode"] == "ARAM" and d["result"] == "Lose"
    finally:
        g.stop()


def test_interrupted_match_file_is_finished_on_the_next_start(game, tmp_path):
    clock = Clock(T0)
    rec, out, recs = _rec(tmp_path, clock)
    _play(rec, game, clock, 400)
    assert (out / "in_progress.json").is_file()
    rec2, _o, _r = _rec(tmp_path, clock)  # ClipShift restarted (the old recorder never finished)
    rec2.recover()
    d = json.loads(next(out.glob("lol-match_*.json")).read_text(encoding="utf-8"))
    assert d["end_reason"] == "interrupted" and not (out / "in_progress.json").exists()


def test_recorder_is_off_in_tests_and_by_setting(monkeypatch):
    assert lolive.install() is None  # SHARKYCLIPS_LIVE_LOOP=0 / SHARKYCLIPS_LOL_EVENTS=0
    assert lolive.status()["state"] == "off"


def test_cpu_and_memory_while_listening_are_negligible(game, tmp_path, capsys):
    """The real loop for a few seconds (one poll a second): CPU time of the recorder thread and the
    memory it keeps."""
    game.time = 600
    rec, _out, _recs = _rec(tmp_path, time.time)
    tracemalloc.start()
    m0 = tracemalloc.take_snapshot()
    rec.start()
    t = time.perf_counter()
    time.sleep(6.0)
    rec._stop.set()
    rec._thread.join(timeout=5)
    wall = time.perf_counter() - t
    m1 = tracemalloc.take_snapshot()
    tracemalloc.stop()
    kept = sum(s.size_diff for s in m1.compare_to(m0, "filename") if "lolive" in str(s.traceback))
    cpu = 100.0 * rec.cpu_s / wall
    with capsys.disabled():
        print(f"\nLoL recorder: {rec.ticks} polls in {wall:.1f} s, CPU {cpu:.2f}% of one core "
              f"({1000 * rec.cpu_s / max(1, rec.ticks):.2f} ms a poll), memory kept {kept / 1024:.0f} KiB")
    assert 3 <= rec.ticks <= 12  # about one a second
    assert cpu < 3.0
    assert kept < 2 * 1024 * 1024
    rec.match = None


def test_process_watch_only_reads_new_processes():
    pw = lolive.ProcessWatch(exe="no-such-game.exe")
    assert pw.find() is None and len(pw.known) > 5
    t = time.perf_counter()
    for _ in range(20):
        pw.find()
    assert (time.perf_counter() - t) / 20 < 0.05  # a look costs well under 50 ms


# ===================================================================== matching to a video


def _match(start_wall: float, obs_start: float | None = None, events=None) -> dict:
    evs = [{**e, "wall": start_wall + e["EventTime"]} for e in (events or match_events())]
    return {"version": 1, "kind": "lol_live_events", "player": ME, "player_names": ["sharky#euw", "sharky"],
            "champion": CHAMPION, "team": "ORDER", "mode": "CLASSIC", "result": "Win",
            "game_start_wall": start_wall, "obs_record_start": obs_start, "events": evs}


def _video(pid: str, name: str, start: float | None, duration: float = 2400.0, mtime: float | None = None,
           created: float | None = None, rec_dir: Path | None = None) -> Project:
    d = config.workspace_dir() / pid
    d.mkdir(parents=True, exist_ok=True)
    times = {}
    if mtime is not None or start is not None:
        times["mtime"] = mtime if mtime is not None else start + duration
    if created is not None:
        times["created"] = created
    write_json_atomic(d / "meta.json", {"id": pid, "title": Path(name).stem, "mode": "gaming", "duration": duration,
                                        "game": "auto",
                                        "source": {"type": "file", "value": str((rec_dir or Path("C:/rec")) / name),
                                                   "title": Path(name).stem, "file_times": times}})
    return Project(pid, d)


def _obs_name(ts: float, ext: str = ".mkv") -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H-%M-%S") + ext


def test_game_time_becomes_video_time_within_one_second():
    start = 1_765_100_000.0  # the recording starts; the match 5 min later
    p = _video("lm-exact", _obs_name(start), start)
    res = lolmatch.find(p, [(Path("m.events.json"), _match(start + 300.0))])
    assert res["used"] and res["confidence"] == "high"
    assert set(res["clues"]) >= {"file_name", "modified_minus_length"}
    by = {e["code"]: e for e in res["events"]}
    assert abs(by["lol_pentakill"]["t"] - (300.0 + 1212.0)) <= 1.0
    assert abs(by["lol_pentakill"]["start"] - (300.0 + 1200.0)) <= 1.0  # the whole multikill is in the span
    assert abs(by["lol_first_blood"]["t"] - 490.0) <= 1.0
    assert by["lol_pentakill"]["champion"] == CHAMPION and by["lol_pentakill"]["value"] == "5"
    codes = [e["code"] for e in res["events"]]
    assert codes.count("lol_doublekill") == 1 and "lol_quadrakill" not in codes  # one event per multikill
    for c in ("lol_dragon_steal", "lol_baron", "lol_ace", "lol_victory", "lol_death", "lol_assist"):
        assert c in codes, c
    assert sum(1 for e in res["events"] if e["code"] == "lol_kill") == 1  # the kill inside a multikill is part of it
    assert not any(e["t"] > 2400 or e["t"] < 0 for e in res["events"])


def test_a_copied_file_and_an_obs_remux_still_match():
    start = 1_765_200_000.0
    copied = _video("lm-copy", _obs_name(start), start, created=start + 9_000)  # copy: new creation time
    assert lolmatch.find(copied, [(Path("m.json"), _match(start + 60))])["confidence"] == "high"
    # OBS remuxed MKV -> MP4 right after the recording: modified / created are the remux times
    remux = _video("lm-remux", _obs_name(start, ".mp4"), None, mtime=start + 2400 + 40, created=start + 2400 + 1)
    res = lolmatch.find(remux, [(Path("m.json"), _match(start + 60))])
    assert res["used"] and "created_minus_length" in res["clues"]


def test_low_confidence_never_uses_the_events():
    start = 1_765_300_000.0
    # no time in the name, only the modification time: one clue
    p = _video("lm-low", "my clip.mp4", start)
    res = lolmatch.find(p, [(Path("m.json"), _match(start + 60))])
    assert not res["used"] and res["why"] == "low_confidence"
    # the name and the file times disagree (renamed / edited): low, not "the name wins"
    q = _video("lm-disagree", _obs_name(start), None, mtime=start + 2400 + 700)
    assert not lolmatch.find(q, [(Path("m.json"), _match(start + 60))])["used"]
    # ... unless OBS's own recording start (seen during the match) confirms the name
    ok = lolmatch.find(q, [(Path("m.json"), _match(start + 60, obs_start=start + 0.4))])
    assert ok["used"] and "obs_record_start" in ok["clues"]
    # two clues that both come from a later remux prove nothing
    r = _video("lm-same-origin", "clip.mp4", None, mtime=start + 2400, created=start + 2400 + 0.5)
    assert not lolmatch.find(r, [(Path("m.json"), _match(start + 60))])["used"]
    # a match of another day / a downloaded video: not used
    s = _video("lm-other", _obs_name(start), start)
    assert lolmatch.find(s, [(Path("m.json"), _match(start - 90_000))])["why"] == "no_match_in_time"
    meta = json.loads((s.dir / "meta.json").read_text())
    write_json_atomic(s.dir / "meta.json", {**meta, "source": {"type": "url", "value": "https://x"}})
    assert lolmatch.find(s, [(Path("m.json"), _match(start + 60))])["why"] == "not_a_recording"


def test_attach_keeps_the_result_and_load_refuses_low_confidence():
    start = 1_765_400_000.0
    p = _video("lm-attach", _obs_name(start), start)
    lolmatch.attach(p, [(Path("m.json"), _match(start + 300))])
    assert lolmatch.load(p)["confidence"] == "high"
    q = _video("lm-attach-low", "x.mp4", start)
    lolmatch.attach(q, [(Path("m.json"), _match(start + 300))])
    assert lolmatch.events_path(q).is_file() and lolmatch.load(q) is None


def test_attach_reads_the_match_files_from_the_settings_folder(tmp_path):
    start = 1_765_500_000.0
    d = _match(start + 120)
    lolive.write_match(d, lolive.matches_dir())
    p = _video("lm-files", _obs_name(start), start)
    try:
        assert lolmatch.ensure(p)["matches"][0]["file"] == lolive.file_name(d)
    finally:
        (lolive.matches_dir() / lolive.file_name(d)).unlink(missing_ok=True)


def test_match_frame_says_where_the_match_and_the_deaths_are():
    start = 1_765_510_000.0
    d = {**_match(start + 120), "respawns": [{"death": 420.0, "respawn": 442.5}]}
    lolive.write_match(d, lolive.matches_dir())
    p = _video("lm-frame", _obs_name(start), start)
    try:
        assert lolmatch.match_frame(p) is None  # not matched yet
        lolmatch.ensure(p)
        f = lolmatch.match_frame(p)
        assert f["spans"] == [[120.0, 1620.0]] and f["results"] == [{"t": 1620.0, "result": "Win"}]
        assert f["deaths"] == [{"t": 540.0, "respawn": 562.5, "known": True}]
        d.pop("respawns")  # a match recorded before 1.2.109: the usual wait of that minute
        (lolive.matches_dir() / lolive.file_name(d)).write_text(json.dumps(d), encoding="utf-8")
        old = lolmatch.match_frame(p)["deaths"][0]
        assert not old["known"] and 546 < old["respawn"] < 556
    finally:
        (lolive.matches_dir() / lolive.file_name(d)).unlink(missing_ok=True)


def test_old_match_files_next_to_the_video_move_into_the_data_folder(tmp_path):
    """1.2.101: older versions wrote the match file between the videos too. The import moves it into
    <settings>/lol_matches (only our own files), and matching then works from there."""
    start = 1_765_600_000.0
    recs = tmp_path / "recordings"
    recs.mkdir()
    d = _match(start + 120)
    name = lolive.file_name(d)
    (recs / name).write_text(json.dumps(d), encoding="utf-8")
    other = recs / "lol-match_not-ours.events.json"  # same name pattern, not our file: left alone
    other.write_text('{"kind": "something else"}', encoding="utf-8")
    (recs / "video notes.json").write_text("{}", encoding="utf-8")
    p = _video("lm-adopt", _obs_name(start), start, rec_dir=recs)
    try:
        res = lolmatch.ensure(p)
        assert res and res["matches"][0]["file"] == name
        assert not (recs / name).exists() and (lolive.matches_dir() / name).is_file()
        assert other.is_file() and (recs / "video notes.json").is_file()
        # a shorter copy of a match already in the data folder is kept aside, never deleted
        (recs / name).write_text(json.dumps({**d, "events": d["events"][:1]}), encoding="utf-8")
        assert lolive.adopt_from([recs]) == [name]
        assert not (recs / name).exists()
        assert (lolive.matches_dir() / "older_copies" / name).is_file()
        assert len(json.loads((lolive.matches_dir() / name).read_text(encoding="utf-8"))["events"]) == len(d["events"])
    finally:
        (lolive.matches_dir() / name).unlink(missing_ok=True)
        (lolive.matches_dir() / "older_copies" / name).unlink(missing_ok=True)


def test_deleted_project_takes_its_match_data_along_and_restore_brings_it_back(tmp_path):
    from sharkyclips import trash

    start = 1_765_700_000.0
    d = _match(start + 120)
    name = lolive.file_name(d)
    lolive.write_match(d, lolive.matches_dir())
    p = _video("lm-del", _obs_name(start), start)
    assert lolmatch.ensure(p)["matches"][0]["file"] == name
    rec = trash.delete_project(p.id)
    assert not (lolive.matches_dir() / name).exists()  # gone from the data folder with the project
    assert (trash.root() / rec["id"] / p.id / "match_data" / name).is_file()
    trash.restore(rec["id"])
    assert (p.dir / "match_data" / name).is_file()
    lolmatch.attach(p)  # matching still works after Restore (the project's own copy)
    assert lolmatch.load(p)["matches"][0]["file"] == name
    # emptying the trash after another delete removes the match data for good
    rec2 = trash.delete_project(p.id)
    trash.purge(rec2["id"])
    assert not (trash.root() / rec2["id"]).exists() and not (lolive.matches_dir() / name).exists()


def test_match_data_shared_with_another_project_stays(tmp_path):
    from sharkyclips import trash

    start = 1_765_800_000.0
    d = _match(start + 120)
    name = lolive.file_name(d)
    lolive.write_match(d, lolive.matches_dir())
    a = _video("lm-share-a", _obs_name(start), start)
    b = _video("lm-share-b", _obs_name(start), start)
    try:
        assert lolmatch.ensure(a) and lolmatch.ensure(b)
        trash.delete_project(a.id)
        assert (lolive.matches_dir() / name).is_file()  # b still uses it
    finally:
        (lolive.matches_dir() / name).unlink(missing_ok=True)


def test_ingest_records_file_times_and_attaches(tmp_path, monkeypatch):
    from sharkyclips import ingest

    f = tmp_path / "2026-12-05 21-03-11.mkv"
    f.write_bytes(b"x")
    _proj, info = ingest._ingest_file(str(f))
    assert info["file_times"]["mtime"] > 0 and info["type"] == "file"
    import shutil

    shutil.rmtree(_proj.dir, ignore_errors=True)


# ===================================================================== the events in the analysis


def test_game_signal_uses_match_data_without_reading_the_screen(monkeypatch):
    from sharkyclips.highlights.context import AnalysisContext
    from sharkyclips.highlights.modes import get_mode
    from sharkyclips.highlights.signals import game as gs

    start = 1_765_600_000.0
    p = _video("lm-signal", _obs_name(start), start)
    lolmatch.attach(p, [(Path("m.json"), _match(start + 300))])
    calls = {"scan": 0}
    import sharkyclips.game as G

    monkeypatch.setattr(G, "scan", lambda *a, **k: calls.__setitem__("scan", calls["scan"] + 1))

    class Ctx:
        project = p
        duration = 2400.0
        n = 2400

    ctx = Ctx()
    sig = gs.GameSignal()
    sig.check(ctx)
    assert ctx.live_match is not None and ctx.game_info["game"] == "lol"
    res = sig.compute(ctx)
    assert calls["scan"] == 0 and res.meta["detected_by"] == "LoL match data" and res.meta["champion"] == CHAMPION
    t = 300 + 1212
    assert res.scores[t] == pytest.approx(1.0) and res.scores[t - 8] > 0.4  # the build-up is lifted too
    assert any(r.code == "lol_pentakill" and r.value == CHAMPION for r in res.events)
    assert any(abs(s[0] - 1500) <= 1 and abs(s[1] - 1512) <= 1 for s in res.meta["spans"])
    assert float(np.max(res.scores)) <= 1.0
    del AnalysisContext, get_mode


def test_without_match_data_the_old_way_runs():
    from sharkyclips.highlights.signals import game as gs
    from sharkyclips.highlights.signals.base import SignalUnavailable

    p = _video("lm-none", "talk.mp4", 1_765_700_000.0)

    class Ctx:
        project = p

    ctx = Ctx()
    with pytest.raises(SignalUnavailable):
        gs.GameSignal().check(ctx)  # no game, no match data: skipped like before
    assert ctx.live_match is None


def test_titles_say_what_happened_from_the_events():
    from sharkyclips.titles import banks, options, quality

    start = 1_765_800_000.0
    p = _video("lm-titles", _obs_name(start), start)
    res = lolmatch.find(p, [(Path("m.json"), _match(start + 300))])
    pk = next(e for e in res["events"] if e["code"] == "lol_pentakill")
    cand = {"id": "c01", "start": pk["start"] - 8, "end": pk["end"] + 4,
            "reasons": [{"t": pk["t"], "code": pk["code"], "value": pk["champion"], "strength": pk["strength"]}]}
    facts = banks.clip_facts(banks.get("lol"), cand, None)
    assert [e["key"] for e in facts["events"]] == ["lol_pentakill"]
    assert any(t["term"] == "Viktor" for t in facts["terms"])
    tr = quality.safe_titles(facts, "skill", "tr", n=4)
    assert tr[0].startswith("VIKTOR İLE PENTAKILL") or any("VIKTOR İLE PENTAKILL" in t for t in tr)
    en = quality.safe_titles(facts, "skill", "en", n=4)
    assert any("PENTAKILL WITH VIKTOR" in t for t in en)
    opts = options.build([], facts=facts, moment="skill", lang="tr")
    assert len(opts) == 3 and any("pentakill" in o["text"].casefold() for o in opts)  # 1.2.122: normal case
    # no events: no event is claimed
    plain = options.build([], facts={"events": [], "terms": []}, moment="funny", lang="en")
    assert len(plain) == 3 and not any("KILL" in o["text"] or "BARON" in o["text"] for o in plain)


# ===================================================================== 1.2.90: the match is over, the window stays


def test_game_end_marks_the_lingering_process_and_checks_rarely(game, tmp_path):
    from sharkyclips.game import matchend

    clock = Clock(T0)
    rec, out, recs = _rec(tmp_path, clock)
    rec.tick()
    assert lolive.match_state(os.getpid()) == "live"
    assert not matchend.over(os.getpid(), "League of Legends.exe")  # a running match is a game
    _play(rec, game, clock, 1490)
    assert lolive.match_state(os.getpid()) == "live"
    game.time = 1520
    clock.t = T0 + 1520
    assert rec.tick() == lolive.ENDED_S  # GameEnd: from now on only a rare look
    assert rec.state == "ended" and rec.status()["match_over"]
    assert lolive.match_state(os.getpid()) == "ended"
    # the process is still there (the end-of-game screen): it no longer counts as a running game, at once
    assert matchend.over(os.getpid(), "League of Legends.exe")
    n = len(game.requests)
    for _ in range(3):
        clock.t += lolive.ENDED_S
        assert rec.tick() == lolive.ENDED_S
    assert len(game.requests) - n <= 3  # one small request per rare look, nothing else
    assert len(list(out.glob("lol-match_*.events.json"))) == 1
    # a NEW match in the same process (its game clock starts again): recorded like any other
    game.time = 30.0
    clock.t += lolive.ENDED_S
    assert rec.tick() == 0.0 and rec.state == "waiting_api"
    assert lolive.match_state(os.getpid()) is None
    rec.tick()
    assert rec.state == "recording" and lolive.match_state(os.getpid()) == "live"
    t1 = clock.t - game.time  # the second match started later in real time
    while game.time < 1520:
        game.time = min(1520, game.time + 50)
        clock.t = t1 + game.time
        rec.tick()
    assert rec.state == "ended" and len(list(out.glob("lol-match_*.events.json"))) == 2
    # the process closes: nothing is remembered about it
    rec.find_pid = lambda: None
    rec.tick()
    assert rec.state == "idle" and lolive.match_state(os.getpid()) is None


def test_api_silent_also_ends_the_match(game, tmp_path):
    clock = Clock(T0)
    rec, _out, _recs = _rec(tmp_path, clock)
    _play(rec, game, clock, 600)
    game.stop()
    waits = []
    for _ in range(4):
        clock.t += 10
        waits.append(rec.tick())
    assert rec.state == "ended" and waits[-1] == lolive.ENDED_S
    assert lolive.match_state(os.getpid()) == "ended"
    rec.find_pid = lambda: None
    rec.tick()
    assert lolive.match_state(os.getpid()) is None
