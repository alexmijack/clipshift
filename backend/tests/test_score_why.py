"""1.2.94 "Why this score?" (scorewhy.py, web/score_api.py).

* The parts are the score: analyze.viral_score is built from analyze.score_from_parts, the panel uses the
  same function, the rounded points add up to the score the cards show (LoL clip, clip without a game event,
  manual clip + "Score it"), for random inputs too.
* The refactor changed no score (the 1.2.93 formula, copied here, gives the same number).
* The summary says only what the bars say (a weak hook is never called strong).
* The suggestion is the card's own trim / extend button, tried without saving: shown only when it raises the
  score; tapping it (the nudge endpoint) changes the range and the score goes up to what it said.
* The cards carry only the number (no parts, no extra work while the panel is closed).
The browser part (panel open / close, frame times, axe, themes, 12 languages) is
frontend/scripts/score-check.mjs, run by backend/tests/e2e/score_check.py.
"""

from __future__ import annotations

import random

import pytest

from sharkyclips import analyze as A
from sharkyclips import config, scorewhy
from sharkyclips.project import Project, read_json, write_json_atomic
from test_publishing import _client, _idle, _wait

PID = "pub-scorewhy"
SECONDS = 400.0


def _old_viral_score(cand: dict, j: dict, length_score: int) -> int:
    """analyze.viral_score as it was in 1.2.93 (before it was split into parts)."""
    raw = cand.get("hype_raw", 0)
    absolute = min(100.0, max(0.0, (raw - 0.15) / 0.45 * 100))
    signal = 0.4 * cand["hype_score"] + 0.6 * absolute
    quality = A.calibrate_quality(max(j["funny"], j["exciting"], j["useful"]))
    score = (0.22 * signal + 0.22 * A.calibrate(j["hook_score"]) + 0.22 * A.calibrate(j["retention_score"])
             + 0.10 * A.calibrate(j["trend_fit_score"]) + 0.06 * length_score + 0.18 * quality)
    if not j["self_contained"]:
        score *= 0.85
    return int(round(min(100, max(0, score))))


def _judge(rng: random.Random, **over) -> dict:
    j = {"hook_score": rng.randint(40, 95), "retention_score": rng.randint(40, 95), "trend_fit_score": rng.randint(40, 95),
         "funny": rng.randint(0, 10), "exciting": rng.randint(0, 10), "useful": rng.randint(0, 10),
         "self_contained": rng.random() > 0.25, "moment_type": "clutch"}
    j.update(over)
    return j


def _analysed(c: dict, j: dict, mode: str = "gaming") -> dict:
    """What analyze_project stores for a clip (publish + llm), score included."""
    lf = A.length_fit(c["duration"], mode)
    score = A.viral_score(c, j, lf)
    c["publish"] = {"available": True, "viral_score": score, "viral_label": A.viral_label(score),
                    "sub_scores": {"hook": A.calibrate(j["hook_score"]), "retention": A.calibrate(j["retention_score"]),
                                   "trend_fit": A.calibrate(j["trend_fit_score"]), "length_fit": lf},
                    "titles": [f"Title {c['id']}"], "language": "en"}
    c["llm"] = {"funny": j["funny"], "exciting": j["exciting"], "useful": j["useful"],
                "self_contained": j["self_contained"], "moment_type": j["moment_type"], "what_happens": "x"}
    return c


def test_parts_add_up_to_the_score_and_the_formula_did_not_change():
    rng = random.Random(1294)
    for _ in range(3000):
        mode = rng.choice(["gaming", "study", "music"])
        dur = rng.uniform(4, 175)
        c = {"id": "c01", "hype_score": rng.randint(1, 100), "hype_raw": rng.uniform(0, 0.9), "duration": round(dur, 2)}
        j = _judge(rng)
        lf = A.length_fit(c["duration"], mode)
        assert A.viral_score(c, j, lf) == _old_viral_score(c, j, lf)
        ex = scorewhy.explain(_analysed(dict(c), j, mode), mode)
        assert ex["score"] == c_score(c, j, mode) == sum(p["points"] for p in ex["parts"])
        keys = [p["key"] for p in ex["parts"]]
        assert keys[:6] == list(A.SCORE_WEIGHTS) and ("standalone" in keys) == (not j["self_contained"])
        for p in ex["parts"]:
            if p["key"] != "standalone":
                assert 0 <= p["value"] <= 100 and p["points"] <= p["max"] + 1


def c_score(c: dict, j: dict, mode: str) -> int:
    return A.viral_score(c, j, A.length_fit(c["duration"], mode))


def test_summary_never_says_the_opposite_of_the_bars():
    rng = random.Random(7)
    for _ in range(2000):
        c = {"id": "c01", "hype_score": rng.randint(1, 100), "hype_raw": rng.uniform(0, 0.9), "duration": rng.uniform(5, 90)}
        ex = scorewhy.explain(_analysed(c, _judge(rng)), "gaming")
        val = {p["key"]: p["value"] for p in ex["parts"]}
        s = ex["summary"]
        assert not set(s["strong"]) & set(s["weak"])
        assert all(val[k] >= scorewhy.STRONG for k in s["strong"])
        assert all(k == "standalone" or val[k] < scorewhy.WEAK for k in s["weak"])
    # a weak opening is called weak, never strong
    c = {"id": "c01", "hype_score": 95, "hype_raw": 0.7, "duration": 30}
    ex = scorewhy.explain(_analysed(c, _judge(rng, hook_score=55, retention_score=92, funny=10, self_contained=True)), "gaming")
    assert "hook" in ex["summary"]["weak"] and "hook" not in ex["summary"]["strong"]
    assert "moment" in ex["summary"]["strong"]


# ---------------------------------------------------------------- a real project through the API


def _words(a: float, b: float) -> list[dict]:
    out, t, i = [], a, 0
    while t < b:
        out.append({"start": round(t, 2), "end": round(t + 0.45, 2), "word": f" w{i}." if i % 6 == 5 else f" w{i}"})
        t += 0.6
        i += 1
    return out


def _clip(cid: str, rank: int, s: float, e: float, reasons: list[dict], sig: dict, hs: int, raw: float) -> dict:
    return {"id": cid, "rank": rank, "start": s, "end": e, "duration": round(e - s, 2), "peak": round((s + e) / 2, 2),
            "hype_score": hs, "hype_raw": raw, "reasons": reasons, "signal_scores": sig, "text": f"clip {cid}"}


@pytest.fixture
def proj():
    d = config.workspace_dir() / PID
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(bytes(1000))  # a clip by hand needs the video to be there
    write_json_atomic(d / "meta.json", {"title": "Score why", "duration": SECONDS, "width": 640, "height": 360, "fps": 30,
                                        "mode": "gaming"})
    write_json_atomic(d / "transcript.json", {"language": "en", "segments": [{"start": 1, "end": SECONDS - 1,
                                                                             "words": _words(1, SECONDS - 1)}]})
    rng = random.Random(3)
    lol = _clip("c01", 1, 20.0, 76.0, [{"code": "lol_pentakill", "t": 40.0, "strength": 1.0, "signal": "game"},
                                       {"code": "laughter", "t": 50.0, "strength": 0.8, "signal": "laughter"}],
                {"game": 1.0, "laughter": 0.8, "loudness": 0.7, "voice": 0.6}, 100, 0.72)
    calm = _clip("c02", 2, 150.0, 181.0, [{"code": "keyword", "t": 160.0, "strength": 0.6, "signal": "keywords", "value": "oha"}],
                 {"keywords": 0.6, "speech": 0.5}, 41, 0.31)
    _analysed(lol, _judge(rng, hook_score=88, retention_score=84, trend_fit_score=80, exciting=9, self_contained=True))
    _analysed(calm, _judge(rng, hook_score=58, retention_score=66, trend_fit_score=60, funny=6, exciting=5, useful=3,
                           self_contained=False))
    curve = [0.2] * int(SECONDS)
    for t in range(30, 60):
        curve[t] = 0.72
    for t in range(155, 170):
        curve[t] = 0.31
    for t in range(300, 320):
        curve[t] = 0.5
    write_json_atomic(d / "highlights.json", {"version": 1, "project_id": PID, "mode": "gaming", "duration": SECONDS,
                                              "created_at": "2026-12-01T00:00:00+00:00", "candidates": [lol, calm],
                                              "signals": {"game": {"share": 0.31}, "laughter": {"share": 0.13},
                                                          "loudness": {"share": 0.15}, "voice": {"share": 0.11},
                                                          "keywords": {"share": 0.13}, "speech": {"share": 0.1}},
                                              "curve": {"resolution_s": 1.0, "values": curve}})
    write_json_atomic(d / "review.json", {"highlights_created_at": "2026-12-01T00:00:00+00:00", "accepted": []})
    yield Project(PID, d)
    _wait(_idle, 120)  # the nudge / edit start the clip's render (it fails: no video here)
    import shutil

    shutil.rmtree(d, ignore_errors=True)


def _board_score(c, cid: str):
    b = c.get(f"/api/share/{PID}").json()
    card = next(x for x in b["clips"] if x["id"] == cid)
    assert "parts" not in card and "summary" not in card  # the card carries only the number
    return card["viral_score"]


def test_lol_clip_and_clip_without_event_show_the_sum_of_their_parts(proj):
    with _client() as c:
        for cid in ("c01", "c02"):
            ex = c.get(f"/api/projects/{PID}/clips/{cid}/score").json()
            assert ex["available"] and ex["score"] == sum(p["points"] for p in ex["parts"])
            assert ex["score"] == _board_score(c, cid)
            stored = next(x for x in read_json(proj.dir / "highlights.json")["candidates"] if x["id"] == cid)
            assert ex["score"] == stored["publish"]["viral_score"]  # untouched clip: the analysis' own number
        lol = c.get(f"/api/projects/{PID}/clips/c01/score").json()
        assert lol["sources"][0]["signal"] == "game"  # the pentakill's signal leads
        assert "moment" in lol["summary"]["strong"]
        calm = c.get(f"/api/projects/{PID}/clips/c02/score").json()
        assert any(p["key"] == "standalone" and p["points"] < 0 for p in calm["parts"])
        assert calm["summary"]["weak"][0] == "standalone"
        assert not any(s["signal"] == "game" for s in calm["sources"])


def test_suggestion_raises_the_score_when_tapped(proj):
    with _client() as c:
        before = c.get(f"/api/projects/{PID}/clips/c01/score").json()
        length = next(p for p in before["parts"] if p["key"] == "length")
        assert before["duration"] == 56 and length["value"] < 100  # 56 s: over the 18-40 s length
        sug = before["suggestion"]
        assert sug and sug["gain"] >= 1 and sug["score_after"] == before["score"] + sug["gain"]
        assert sug["duration"] < before["duration"]
        r = c.post(f"/api/easy/clips/{PID}/c01/nudge", json={"action": sug["action"]})
        assert r.status_code == 200, r.text
        after = c.get(f"/api/projects/{PID}/clips/c01/score").json()
        assert (after["start"], after["end"]) == (sug["start"], sug["end"])
        assert after["score"] == sug["score_after"] > before["score"]
        assert after["score"] == sum(p["points"] for p in after["parts"]) == _board_score(c, "c01")


def test_no_suggestion_unless_a_button_raises_the_score(proj):
    """Every trim / extend button is tried: offered only when one gains a point, and then the best one."""
    from sharkyclips import shaping
    from sharkyclips.web import state

    with _client() as c:
        for cid in ("c01", "c02"):
            ex = c.get(f"/api/projects/{PID}/clips/{cid}/score").json()
            hl = state.load_highlights(proj)
            cand = next(x for x in hl["candidates"] if x["id"] == cid)
            review = state.load_review(proj, hl)
            eff = state.effective_cand(cand, review)
            lo, hi = shaping.limits(proj, cand, hl, SECONDS)
            ar = shaping.around(proj, cand, eff["start"], eff["end"], "gaming")
            gains = []
            for action in scorewhy.SUGGEST_ACTIONS:
                s, e = shaping.nudge(ar, cand, eff["start"], eff["end"], action, shaping.target("gaming", cand), lo, hi)
                gains.append(scorewhy.explain(cand, "gaming", e - s, hl)["score"] - ex["score"])
            if max(gains) >= 1:
                assert ex["suggestion"]["gain"] == max(gains)
            else:
                assert ex["suggestion"] is None
    # c02 (31 s) is inside 18-40 s already: no button can raise its length part
    with _client() as c:
        assert c.get(f"/api/projects/{PID}/clips/c02/score").json()["suggestion"] is None


def test_manual_clip_keeps_its_badge_until_score_it(proj, monkeypatch):
    from sharkyclips.edit import manual
    from sharkyclips.web import app as appmod

    cand = manual.add(proj, 300.0, 330.0)
    cid = cand["id"]
    with _client() as c:
        assert _board_score(c, cid) is None
        v = c.get(f"/api/projects/{PID}/clips/{cid}/score").json()
        assert not v["available"] and v["reason"] == "manual"
        # no AI ratings yet and no AI: told plainly, the badge stays
        monkeypatch.setattr(appmod, "llm_available", lambda: False)
        r = c.post(f"/api/projects/{PID}/clips/{cid}/score")
        assert r.status_code == 400 and "AI" in r.json()["error"]
        assert _board_score(c, cid) is None
        # the analysis ran (what analyze_project stores), then "Score it": the same parts
        hl = read_json(proj.dir / "highlights.json")
        m = next(x for x in hl["candidates"] if x["id"] == cid)
        _analysed(m, _judge(random.Random(5), hook_score=70, retention_score=72, exciting=8, self_contained=True))
        write_json_atomic(proj.dir / "highlights.json", hl)
        r = c.post(f"/api/projects/{PID}/clips/{cid}/score").json()
        assert r["available"] and r["scored"] and r["job"] is None
        assert r["score"] == sum(p["points"] for p in r["parts"]) == _board_score(c, cid)
        # the signals' part is measured like a found clip's: relative to the best found clip (0.72), the
        # clip's own peak (0.5) on the curve
        hs, raw = scorewhy.manual_signal(read_json(proj.dir / "highlights.json"), 300.0, 330.0)
        assert raw == 0.5 and hs == round(100 * (0.5 - 0.2) / (0.72 - 0.2))
        assert r["hype"] == {"score": hs, "raw": 0.5}


def test_a_trim_moves_the_length_part_of_the_card_score(proj):
    with _client() as c:
        before = _board_score(c, "c02")
        r = c.post(f"/api/easy/clips/{PID}/c02/edit", json={"start": 150.0, "end": 215.0})  # 65 s: too long now
        assert r.status_code == 200, r.text
        ex = c.get(f"/api/projects/{PID}/clips/c02/score").json()
        assert ex["duration"] == 65 and ex["score"] == _board_score(c, "c02") < before
        length = next(p for p in ex["parts"] if p["key"] == "length")
        assert length["value"] == A.length_fit(65, "gaming")
