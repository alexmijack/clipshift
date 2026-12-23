"""1.2.93 Match timeline + live preview (server side).

  * game/loltimeline.py: every event of a match file in video time, yours / your team's / the enemy's
    (from the recorder's roster), ±1 s; an old match file without a roster still works ("other")
  * web/timeline_api.py: GET .../timeline (events, clips, talk / laugh peaks, live markers) with and
    without match data (no game data: the layer is empty, never an error); POST .../timeline/range
    fills the range around a moment (build-up per kind, the end where the talk stops, 5 s - 180 s)
  * web/studio.py live_view: the live preview's plan is made with the very options the share render
    uses (platforms_api._render_options) and the renderer's own text geometry; reading it starts no job

The browser parts are frontend/scripts/timeline-check.mjs and live-preview-check.mjs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fake_lol_client import CHAMPION, match_events
from sharkyclips.game import lolmatch
from sharkyclips.game.loltimeline import match_events as timeline_events
from sharkyclips.project import write_json_atomic
from test_publishing import _client, _project, cfg  # noqa: F401 - fixtures

START = 1_765_000_000.0  # the recording starts; the match starts 300 s later
ROSTER = {"Sharky": {"team": "ORDER", "champion": CHAMPION}, "Ally1": {"team": "ORDER", "champion": "Leona"},
          "Ally2": {"team": "ORDER", "champion": "Jinx"},
          **{f"Enemy{i}": {"team": "CHAOS", "champion": "Yasuo"} for i in range(1, 6)}}


def _match(roster: bool = True) -> dict:
    d = {"version": 1, "kind": "lol_live_events", "player": "Sharky#EUW", "player_names": ["sharky#euw", "sharky"],
         "champion": CHAMPION, "team": "ORDER", "game_start_wall": START + 300.0, "events": match_events()}
    if roster:
        d["roster"] = ROSTER
    return d


def _jobs() -> int:
    from sharkyclips.web import app as A

    return len(A.jobs.jobs())


# ===================================================================== LoL layer


def test_every_event_in_video_time_with_its_side():
    evs = timeline_events(_match(), START, 2400.0)
    by = {(e["kind"], round(e["t"])): e for e in evs}
    penta = next(e for e in evs if e["kind"] == "multikill" and e["n"] == 5)
    assert abs(penta["t"] - (300 + 1212.0)) <= 1.0 and penta["side"] == "me" and penta["mine"]
    assert abs(penta["start"] - (300 + 1200.0)) <= 1.0  # the first kill of the five
    assert penta["champion"] == CHAMPION
    death = by[("death", 720)]
    assert death["side"] == "me" and death["who"] == "Enemy2" and death["champion"] == "Yasuo"
    assert by[("first_blood", 490)]["side"] == "me"
    assert by[("dragon", 1100)]["steal"] and by[("dragon", 1100)]["side"] == "me"
    assert by[("baron", 1600)]["side"] == "me"  # an assist on the baron counts as yours
    assert by[("ace", 1512)]["side"] == "me"
    ally_kill = by[("kill", 1650)]
    assert ally_kill["side"] == "ally" and ally_kill["who"] == "Ally2" and ally_kill["champion"] == "Jinx"
    assert by[("kill", 1200)]["side"] == "me" and by[("kill", 1200)].get("assist")  # Ally1's kill, your assist
    # one event per moment: the multikill shows instead of its last kill
    assert not any(e["kind"] == "kill" and abs(e["t"] - penta["t"]) < 0.6 for e in evs)
    assert all(0 <= e["t"] <= 2400 for e in evs)


def test_enemy_events_and_an_old_match_file_without_roster():
    m = _match()
    m["events"] = [*m["events"], {"EventID": 99, "EventName": "ChampionKill", "EventTime": 1400.0,
                                  "KillerName": "Enemy4", "VictimName": "Ally2", "Assisters": []},
                   {"EventID": 100, "EventName": "Ace", "EventTime": 1450.0, "Acer": "Enemy4", "AcingTeam": "CHAOS"}]
    evs = timeline_events(m, START, 2400.0)
    assert next(e for e in evs if round(e["t"]) == 1700 and e["kind"] == "kill")["side"] == "enemy"
    assert next(e for e in evs if e["kind"] == "ace" and round(e["t"]) == 1750)["side"] == "enemy"
    old = timeline_events(_match(roster=False), START, 2400.0)
    assert next(e for e in old if e["kind"] == "kill" and round(e["t"]) == 1650)["side"] == "other"
    assert next(e for e in old if e["kind"] == "multikill" and e["n"] == 5)["side"] == "me"  # yours stay yours


def test_attach_keeps_the_whole_timeline():
    from test_lol_match_data import _obs_name, _video

    p = _video("tl-attach", _obs_name(START), START)
    res = lolmatch.find(p, [(Path("m.events.json"), _match())])
    assert res["used"] and res["timeline"]
    assert {e["side"] for e in res["timeline"]} >= {"me", "ally"}
    assert len(res["timeline"]) > len(res["events"]) - 3  # the team's events are there too


# ===================================================================== the API


@pytest.fixture
def tlproj(cfg):  # noqa: F811
    p = _project("pub-timeline", 3)
    tl = [{"t": 4.0, "kind": "first_blood", "side": "me", "mine": True, "who": "Sharky", "champion": CHAMPION},
          {"t": 11.0, "kind": "kill", "side": "ally", "mine": False, "who": "Ally1", "champion": "Leona"},
          {"t": 20.0, "kind": "multikill", "side": "me", "mine": True, "who": "Sharky", "champion": CHAMPION, "n": 3,
           "start": 17.0}]
    write_json_atomic(p.dir / "game_events.json", {"version": 1, "used": True, "confidence": "high",
                                                    "video_start_wall": START, "champion": CHAMPION,
                                                    "matches": [], "events": [], "timeline": tl})
    write_json_atomic(p.dir / "hype_curve.json", {"version": 1, "duration": 24, "resolution_s": 1, "combined": [10] * 24,
                                                   "signals": {"voice": {"share": 0.2, "values": [10] * 6 + [80] + [10] * 17},
                                                               "laughter": {"share": 0.1, "values": [10] * 15 + [95] + [10] * 8}}})
    write_json_atomic(p.dir / "markers.json", {"markers": [{"t": 13.5, "source": "hotkey"}]})
    yield p


def test_timeline_lists_events_clips_peaks_and_marks(tlproj):
    n = _jobs()
    with _client() as c:
        d = c.get(f"/api/projects/{tlproj.id}/timeline").json()
    assert d["game"]["kind"] == "lol" and d["game"]["champion"] == CHAMPION and d["game"]["teams"]
    assert [round(e["t"]) for e in d["events"]] == [4, 11, 20] and d["events"][2]["n"] == 3
    assert all(e["id"] for e in d["events"])
    assert [c["id"] for c in d["clips"]] == ["c01", "c02", "c03"]
    # a peak sits in the middle of its 1 s bin (6.5 s, 15.5 s): within 1 s of the loud moment
    for kind, t in (("talk", 6), ("laugh", 15)):
        assert any(p["kind"] == kind and abs(p["t"] - t) <= 1.0 for p in d["peaks"]), (kind, d["peaks"])
    assert d["markers"] == [{"t": 13.5, "source": "hotkey"}]
    assert d["limits"]["min_s"] == 5 and d["limits"]["max_s"] == 180
    assert _jobs() == n  # reading never starts a job


def test_no_match_data_hides_the_game_layer_without_an_error(tlproj):
    (tlproj.dir / "game_events.json").unlink()
    with _client() as c:
        r = c.get(f"/api/projects/{tlproj.id}/timeline")
    assert r.status_code == 200
    d = r.json()
    assert d["game"] is None and d["events"] == [] and d["clips"] and d["peaks"]
    # a low-confidence match file is the same as none
    write_json_atomic(tlproj.dir / "game_events.json", {"version": 1, "used": False, "why": "low_confidence"})
    with _client() as c:
        assert c.get(f"/api/projects/{tlproj.id}/timeline").json()["game"] is None


def test_clip_from_here_fills_the_range_around_the_moment(tlproj):
    with _client() as c:
        url = f"/api/projects/{tlproj.id}/timeline/range"
        r = c.post(url, json={"t": 20.0, "kind": "multikill", "start": 17.0}).json()
        # the build-up before the FIRST kill (8 s), moved back to the start of the word it fell in
        assert 8.3 <= r["start"] <= 9.0
        # the talk goes on (a word every second, no full stop): the end follows it, at most 8 s more
        assert 23.9 <= r["end"] <= 24.0 and r["end"] - r["start"] >= 5
        death = c.post(url, json={"t": 4.0, "kind": "first_blood"}).json()
        assert death["start"] == 0.0 and death["end"] - death["start"] >= 5  # never shorter than 5 s
        assert c.post(url, json={}).status_code >= 400


def test_smart_end_stops_where_the_talk_stops():
    from sharkyclips.web.timeline_api import smart_end

    words = [{"start": 10.0, "end": 10.4, "word": "wait"}, {"start": 10.5, "end": 11.0, "word": "for"},
             {"start": 11.1, "end": 11.6, "word": "it."}, {"start": 12.0, "end": 12.4, "word": "next"}]
    assert smart_end(words, 9.0, 10.6, 100.0) == pytest.approx(11.6 + 0.35)  # the sentence ends at "it."
    assert smart_end(words, 9.0, 13.5, 100.0) == 13.5  # already in a pause
    assert smart_end([{"start": 10.0, "end": 30.0, "word": "aaa"}], 9.0, 10.5, 100.0) == pytest.approx(18.5)  # capped


def test_live_preview_uses_the_share_render_options_and_starts_nothing(tlproj):
    from sharkyclips.clips import ClipOptions, Facecam
    from sharkyclips.web import state
    from sharkyclips.web.platforms_api import _render_options
    from sharkyclips.web.studio import text_geometry

    n = _jobs()
    with _client() as c:
        d = c.get(f"/api/projects/{tlproj.id}/candidates/c02/live").json()
    review = state.load_review(tlproj)
    cand = next(x for x in state.load_highlights(tlproj)["candidates"] if x["id"] == "c02")
    want, hook = _render_options(tlproj, state.effective_cand(cand, review))
    opts = ClipOptions.from_dict({**want, "hook_text": hook})
    for k, v in opts.to_dict().items():
        assert d["live"]["options"][k] == v, k
    assert d["text"] == text_geometry(opts, Facecam.from_dict(review.get("facecam")))
    assert d["geometry"]["layout"] in ("split", "fit", "crop")
    assert d["clip_id"] == "c02" and d["start"] == cand["start"] and d["keep"]
    assert isinstance(d["live"]["gaps"], list)
    # the hook the render burns in: yours, else the publish hook, else the first sentence (clips.clip_text)
    from sharkyclips.clips import clip_text

    if opts.hook and not opts.banner:
        assert d["live"]["hook"] and d["live"]["hook"] == clip_text(tlproj, state.effective_cand(cand, review), opts)[2]
    assert _jobs() == n  # the live preview never renders


def test_shorts_safe_zone_moves_the_text_like_the_renderer():
    from sharkyclips.clips import ClipOptions, Facecam
    from sharkyclips.web.studio import text_geometry

    plain = text_geometry(ClipOptions.from_dict({"layout": "fit"}), None)
    safe = text_geometry(ClipOptions.from_dict({"layout": "fit", "safe_zone": "shorts"}), None)
    assert plain["cap_x"] == 540 and safe["cap_x"] != 540 and safe["cap_y"] <= plain["cap_y"]
    fc = Facecam.from_dict({"x": 0.02, "y": 0.6, "w": 0.25, "h": 0.33})
    split = text_geometry(ClipOptions.from_dict({"layout": "auto", "banner": "BIG PLAY"}), fc)
    assert split["layout"] == "split" and split["banner_y"] < split["cap_y"]
