"""1.2.102 phase 2: one simple flow, ticked clips, slow-motion replay per clip, the stuck-game note.

- the Share board: high scores come ticked, your tick / untick = Quick pick's pick / skip (one store),
  nothing ticked = nothing goes (the old "nothing picked = every new clip" is gone)
- slow-motion replay: off by default (also for existing users who never switched it on), a switch per
  clip that changes only that clip, only for BIG moments, short, never past the platform's limit
- a game left open in the background holding video memory is reported (never closed), never while played
- everyone starts on the simple flow once; the old Pro settings stay as they were
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sharkyclips import config
from sharkyclips import easy as E
from sharkyclips.clips import ClipOptions
from sharkyclips.edit import fx
from sharkyclips.edit import plan as plan_mod
from sharkyclips.project import read_json, write_json_atomic
from test_fx import _project as _fx_project
from test_fx import _no_leftover_projects  # noqa: F401 - autouse fixture
from test_publishing import _client, _idle, _project, _wait, cfg  # noqa: F401 - fixtures

PENTA = {"id": "c01", "rank": 1, "start": 0.0, "end": 16.0, "duration": 16.0, "peak": 6.0,
         "reasons": [{"code": "lol_pentakill", "t": 6.0, "strength": 1.0}], "text": "what a play"}


def _replay(cand: dict, max_len: float | None = None, seconds: float = 20.0):
    proj = _fx_project(f"sf-{cand['id']}-{len(cand['reasons'])}", seconds)
    p = plan_mod.build(proj, cand, ClipOptions.from_dict({"replay": "auto"}), max_len=max_len)
    return next((i for i in (p.fx.inserts if p.fx else []) if i.kind == "replay"), None)


# ===================================================================== replay: big moments, short, limit


@pytest.mark.parametrize("reasons, big", [
    ([{"code": "lol_pentakill", "t": 6.0}], True),
    ([{"code": "lol_ace", "t": 6.0}], True),
    ([{"code": "lol_baron_steal", "t": 6.0}], True),
    ([{"code": "df_multikill", "t": 6.0, "value": "3"}], True),
    ([{"code": "df_multikill", "t": 6.0, "value": "2"}], False),  # a double kill is not big
    ([{"code": "lol_kill", "t": 6.0}], False),
    ([{"code": "df_kill", "t": 6.0}], False),
    ([{"code": "loudness_spike", "t": 6.0}], False),
    ([{"code": "marker", "t": 6.0}], False),
    # a clutch said out loud makes the kill in it big enough
    ([{"code": "lol_kill", "t": 6.0}, {"code": "keyword", "t": 7.0, "value": "CLUTCH"}], True),
])
def test_replay_only_for_big_moments(reasons, big):
    cand = {**PENTA, "id": "c02", "reasons": reasons}
    ins = _replay(cand)
    assert (ins is not None) is big


def test_replay_is_short():
    ins = _replay(PENTA)
    assert ins is not None and ins.dur <= 4.5  # about 4 s on screen (was 5.6 s)
    assert ins.src_end - ins.src == pytest.approx(fx.REPLAY_BEFORE + fx.REPLAY_AFTER, abs=0.01)


def test_replay_never_goes_past_the_platform_limit_even_without_one_given():
    long = {**PENTA, "id": "c03", "end": 178.0, "duration": 178.0}
    assert _replay(long, seconds=190.0) is None  # 178 s + 4 s > 180 s (YouTube Shorts): no replay
    ok = {**PENTA, "id": "c04", "end": 170.0, "duration": 170.0}
    assert _replay(ok, seconds=190.0) is not None


# ===================================================================== replay: off by default, per clip


def test_replay_default_off_and_a_stored_on_is_kept():
    config.update(easy_replay=None)
    try:
        assert E.fx_settings()["replay"] is False
        assert E.fx_options({"fx": True})["replay"] == "off"  # a project made with the effects' defaults
        config.update(easy_replay=True)  # switched on by the user in Settings: untouched
        assert E.fx_options({"fx": True})["replay"] == "auto"
    finally:
        config.update(easy_replay=None)


def test_clip_pref_turns_replay_on_for_that_clip_only():
    data = {"clips": {"c01": {"replay": True}, "c02": {"replay": False}}}
    on = E.render_options(E.clip_prefs(data, "c01"), "statement", False, {"replay": "off"})[0]
    off = E.render_options(E.clip_prefs(data, "c02"), "statement", False, {"replay": "auto"})[0]
    same = E.render_options(E.clip_prefs(data, "c03"), "statement", False, {"replay": "off"})[0]
    assert (on["replay"], off["replay"], same["replay"]) == ("auto", "off", "off")
    assert E.clip_prefs(data, "c03")["replay"] is None


@pytest.fixture
def proj(cfg):  # noqa: F811
    from test_publishing import _clean_projects

    _clean_projects()
    p = _project("pub-simple", 3)
    hl = read_json(p.dir / "highlights.json")
    hl["candidates"][0]["reasons"] = [{"code": "lol_pentakill", "t": hl["candidates"][0]["start"] + 3.0, "strength": 1}]
    write_json_atomic(p.dir / "highlights.json", hl)
    yield p
    _wait(_idle, 60)
    _clean_projects()


def test_replay_switch_in_edit_changes_only_that_clip_and_the_preview_plays_it(proj):
    with _client() as c:
        base = f"/api/projects/{proj.id}/candidates"
        live = c.get(f"{base}/c01/live").json()
        assert live["live"]["replay"] == {"on": False, "possible": True, "code": "lol_pentakill", "pref": None,
                                          "in_clip": False, "no_room": False}
        assert live["replays"] == []
        # c02 has no big moment: the switch says so
        assert c.get(f"{base}/c02/live").json()["live"]["replay"]["possible"] is False
        assert c.post(f"/api/easy/clips/{proj.id}/c01/edit", json={"replay": True}).status_code == 200
        live = c.get(f"{base}/c01/live").json()
        assert live["live"]["replay"]["on"] and live["live"]["replay"]["in_clip"] and live["live"]["replay"]["pref"] is True
        (r,) = live["replays"]
        assert r["src"] < r["src_end"] and r["rate"] == fx.REPLAY_SPEED and live["start"] <= r["at"] <= live["end"]
        assert "freeze" not in live["live"]["gaps"] and "replay" not in live["live"]["gaps"]
        # the other clips keep theirs (off)
        assert c.get(f"{base}/c02/live").json()["live"]["replay"]["on"] is False
        assert E.clip_prefs(E.load(proj), "c02")["replay"] is None
        # back to the default
        c.post(f"/api/easy/clips/{proj.id}/c01/edit", json={"replay": None})
        assert c.get(f"{base}/c01/live").json()["replays"] == []


# ===================================================================== the ticks


def _scores(project, scores: dict) -> None:
    hl = read_json(project.dir / "highlights.json")
    for c in hl["candidates"]:
        if c["id"] in scores:
            c["publish"]["viral_score"] = scores[c["id"]]
    write_json_atomic(project.dir / "highlights.json", hl)


def _ticks(c, pid: str) -> dict:
    return {x["id"]: x["checked"] for x in c.get(f"/api/share/{pid}").json()["clips"]}


def test_high_scores_come_ticked_and_untick_is_kept_like_quick_pick(cfg):  # noqa: F811
    from test_publishing import _clean_projects

    _clean_projects()
    p = _project("pub-ticks", 4)
    _scores(p, {"c01": 91, "c02": 40, "c03": 77, "c04": 55})
    try:
        with _client() as c:
            board = c.get(f"/api/share/{p.id}").json()
            ticks = {x["id"]: x["checked"] for x in board["clips"]}
            # the card's score is the sum of its parts (Why this score?); ticked = 70 and up
            want = {x["id"]: x["viral_score"] >= 70 for x in board["clips"]}
            assert ticks == want and any(ticks.values()) and not all(ticks.values())
            top = max(board["clips"], key=lambda x: x["viral_score"])["id"]
            low = min(board["clips"], key=lambda x: x["viral_score"])["id"]
            # untick the best, tick the worst: kept on the server (a reload shows the same)
            assert c.post(f"/api/deck/{p.id}/check", json={"clips": [top], "on": False}).status_code == 200
            c.post(f"/api/deck/{p.id}/check", json={"clips": [low], "on": True})
            ticks = _ticks(c, p.id)
            assert ticks[top] is False and ticks[low] is True
            # Quick pick sees the same decisions
            deck = {x["id"]: x["decision"] for x in c.get(f"/api/deck/{p.id}").json()["cards"]}
            assert deck[top] == "skip" and deck[low] == "pick"
            # and a Quick pick swipe shows on the board
            c.post(f"/api/deck/{p.id}/decide", json={"clip_id": top, "decision": "pick"})
            assert _ticks(c, p.id)[top] is True
            # Select none: nothing ticked, nothing comes back by itself
            ids = list(ticks)
            c.post(f"/api/deck/{p.id}/check", json={"clips": ids, "on": False})
            assert not any(_ticks(c, p.id).values())
            # an unknown clip is refused clearly; sharing nothing is refused (no "every new clip")
            assert c.post(f"/api/deck/{p.id}/check", json={"clips": ["c99"], "on": True}).status_code == 400
            assert c.post(f"/api/share/{p.id}/plan", json={"clips": [], "platforms": ["youtube"]}).status_code == 400
    finally:
        _wait(_idle, 60)
        _clean_projects()


def test_low_scores_only_the_best_comes_ticked(cfg):  # noqa: F811
    from sharkyclips.web import share

    cards = [{"id": f"c0{i}", "rank": i, "viral_score": s, "manual": False, "deck": None,
              "status": {"kind": "not_shared"}} for i, s in ((1, 50), (2, 64), (3, None))]
    share.mark_checked(cards)
    assert [c["checked"] for c in cards] == [False, True, False]
    # a clip made by hand comes ticked; a shared clip never is
    cards = [{"id": "c01", "rank": 1, "viral_score": None, "manual": True, "deck": None, "status": {"kind": "not_shared"}},
             {"id": "c02", "rank": 2, "viral_score": 99, "manual": False, "deck": "pick", "status": {"kind": "shared"}}]
    share.mark_checked(cards)
    assert [c["checked"] for c in cards] == [True, False]


# ===================================================================== a game left open in the background


def _procs(*rows):
    return [SimpleNamespace(pid=pid, info={"name": name}) for pid, name in rows]


def test_stuck_game_found_only_when_it_holds_vram_and_is_not_played(monkeypatch):
    from sharkyclips.game import stuckgame

    procs = _procs((10, "League of Legends.exe"), (11, "LeagueClient.exe"), (12, "notepad.exe"), (13, "cs2.exe"))
    vram = {10: 5700.0, 11: 900.0, 12: 2000.0, 13: 120.0}
    # League of Legends without a window, 5.7 GB: reported; the lobby, a non-game, a small one: not
    got = stuckgame.find(procs, vram, windows=set(), playing=lambda pid, n, w: False)
    assert got == [{"name": "League of Legends", "process": "League of Legends.exe", "pid": 10, "vram_mb": 5700}]
    # the match is being played (window + recorder says live): never a word
    assert stuckgame.find(procs, vram, windows={10}, playing=lambda pid, n, w: True) == []
    # the real rule: a live match recorded in it -> playing; no window -> background; a window -> playing
    from sharkyclips.game import lolive, matchend

    monkeypatch.setattr(lolive, "match_state", lambda pid: "live")
    assert stuckgame._playing(10, "league of legends", set()) is True
    monkeypatch.setattr(lolive, "match_state", lambda pid: None)
    assert stuckgame._playing(10, "league of legends", set()) is False
    monkeypatch.setattr(matchend, "over", lambda pid, name: False)
    assert stuckgame._playing(10, "league of legends", {10}) is True
    monkeypatch.setattr(matchend, "over", lambda pid, name: True)
    assert stuckgame._playing(10, "league of legends", {10}) is False


def test_stuck_game_note_only_while_working(proj, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_STUCK_GAMES_FAKE", '[{"name": "League of Legends", "vram_mb": 5700}]')
    from sharkyclips.web import easy as WE

    assert WE._stuck_games() == [{"name": "League of Legends", "vram_mb": 5700}]
    with _client() as c:
        v = c.get(f"/api/easy/projects/{proj.id}").json()
        assert v["state"] != "working" and v["stuck_games"] == []  # nothing is being made: no note
        # a video being worked on: the note is there
        monkeypatch.setattr(WE, "_steps", lambda *a, **k: ([{"key": "transcribe", "status": "active", "progress": 0.2}], 60))
        v = c.get(f"/api/easy/projects/{proj.id}").json()
        assert v["state"] == "working" and v["stuck_games"] == [{"name": "League of Legends", "vram_mb": 5700}]
    monkeypatch.delenv("SHARKYCLIPS_STUCK_GAMES_FAKE")
    from sharkyclips.game import stuckgame

    assert stuckgame.current() == []  # off in tests (conftest): never the real PC's games


# ===================================================================== one simple flow


def test_everyone_starts_on_the_simple_flow_once_and_pro_settings_stay():
    config.update(ui_mode="pro", ui_simple_flow=None, caption_style_pro="keep-me")
    try:
        assert E.ui_mode() == "easy"
        assert config.get("caption_style_pro") == "keep-me" and config.get("ui_simple_flow") is True
        config.update(ui_mode="pro")  # the full-tools view opened again from Settings > Advanced: kept
        assert E.ui_mode() == "pro"
    finally:
        config.update(ui_mode=None, ui_simple_flow=None, caption_style_pro=None)


def test_ticking_another_clip_keeps_the_best_ones_tick(cfg):  # noqa: F811
    """1.2.112: with no high score the best clip comes ticked by itself. Ticking another one took that tick away
    ("Select all" was never all, the next click selected all instead of none: the CI check that failed now and then)."""
    from sharkyclips.web import deck, share

    project = _project("pub-besttick", 3)
    _scores(project, {"c01": 40, "c02": 39, "c03": 38})

    def on():
        return {c["id"]: c["checked"] for c in share.board(project)["clips"]}

    first = on()
    best = [c for c, v in first.items() if v]
    assert len(best) == 1, first
    other = next(c for c in first if c not in best)
    deck.check(project, [other], True)
    assert on()[best[0]] and on()[other], on()
    deck.check(project, [c for c in first if c not in (best[0], other)], True)
    assert all(on().values())
    deck.check(project, list(first), False)
    assert not any(on().values())
    # unticking the best one first means nothing is ticked
    deck.again(project)
    deck.check(project, best, False)
    assert not any(on().values())
