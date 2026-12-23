"""1.2.94 "Why this score?", end to end on the real app with a real browser (Microsoft Edge on Windows).

    python backend/tests/e2e/score_check.py [--port 8197] [--keep] [--gif docs/score-panel.gif]

Builds the layout fixture (frontend/scripts/layout-fixture.py) in a throwaway folder plus one project of its own,
score-0001 (5 minutes of synthetic video, a transcript, the hype curve):
    c01  a LoL pentakill clip, 56 s: over the 18-40 s length, so trimming it really raises its score
    c02  a calm clip (31 s) the AI found needs context: a weak opening, no suggestion
    m01  a clip made by hand that its analysis rated, not scored by you yet ("Manual" until "Score it")
Each clip's stored score is the one analyze.viral_score gives for its AI ratings (as an analysis writes it).
Starts the real server (cli.py serve) and runs frontend/scripts/score-check.mjs. Then, from here: the score of
every clip through the API is the sum of its parts (and the stored analysis score for the untouched c02).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND / "tests"))
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))

from golden_path import env_for, get, wait_for  # noqa: E402

PID = "score-0001"
SECONDS = 300.0


def log(msg: str) -> None:
    print(f"[score {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _judge(**kw) -> dict:
    j = {"hook_score": 75, "retention_score": 75, "trend_fit_score": 75, "funny": 5, "exciting": 5, "useful": 5,
         "self_contained": True, "moment_type": "clutch"}
    j.update(kw)
    return j


def _analysed(c: dict, j: dict) -> dict:
    """What analyze_project stores for a clip (publish + llm), its score included."""
    from sharkyclips import analyze as A

    lf = A.length_fit(c["duration"], "gaming")
    score = A.viral_score(c, j, lf)
    c["publish"] = {"available": True, "viral_score": score, "viral_label": A.viral_label(score),
                    "sub_scores": {"hook": A.calibrate(j["hook_score"]), "retention": A.calibrate(j["retention_score"]),
                                   "trend_fit": A.calibrate(j["trend_fit_score"]), "length_fit": lf},
                    "titles": [f"SCORE CHECK {c['id']}", "Alt title"], "hashtags": ["#shorts"], "language": "en",
                    "description": "A moment.", "cover_text": "NO WAY"}
    c["llm"] = {"funny": j["funny"], "exciting": j["exciting"], "useful": j["useful"], "self_contained": j["self_contained"],
                "moment_type": j["moment_type"], "what_happens": "Something happens.", "game_or_topic": "League of Legends"}
    return c


def build(ws: Path) -> None:
    d = ws / PID
    (d / "clips").mkdir(parents=True)
    ff = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=30:duration={SECONDS}",
                    "-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=48000:duration={SECONDS}", "-c:v", "libx264",
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "source.mp4")],
                   check=True, timeout=300)
    subprocess.run([ff, "-y", "-v", "error", "-i", str(d / "source.mp4"), "-ac", "1", "-ar", "16000", str(d / "audio.wav")],
                   check=True, timeout=120)
    _json(d / "meta.json", {"id": PID, "title": "SCORE CHECK stream", "mode": "gaming", "duration": SECONDS,
                            "resolution": "640x360", "width": 640, "height": 360, "fps": 30.0, "files": {"source": "source.mp4"},
                            "source": {"type": "file", "value": "source.mp4"}, "created_at": "2026-12-01T00:00:00+00:00",
                            "transcript": {"language": "en", "segments": 1, "words": 400}, "content_language": "en"})
    words, t, i = [], 1.0, 0
    while t < SECONDS - 1:
        words.append({"start": round(t, 2), "end": round(t + 0.45, 2), "word": f" word{i}." if i % 6 == 5 else f" word{i}"})
        t += 0.6
        i += 1
    _json(d / "transcript.json", {"language": "en", "segments": [{"start": 1.0, "end": SECONDS - 1, "text": "", "words": words}]})

    def clip(cid, rank, s, e, reasons, sig, hs, raw):
        return {"id": cid, "rank": rank, "start": s, "end": e, "duration": round(e - s, 2), "peak": round((s + e) / 2, 2),
                "hype_score": hs, "hype_raw": raw, "reasons": reasons, "signal_scores": sig, "text": f"clip {cid}"}

    c01 = _analysed(clip("c01", 1, 20.0, 76.0, [{"code": "lol_pentakill", "t": 40.0, "strength": 1.0, "signal": "game"},
                                                {"code": "laughter", "t": 50.0, "strength": 0.8, "signal": "laughter"}],
                         {"game": 1.0, "laughter": 0.8, "loudness": 0.7, "voice": 0.6}, 100, 0.72),
                    _judge(hook_score=88, retention_score=84, trend_fit_score=80, exciting=9))
    c01["headline"] = {"code": "game", "value": "lol_pentakill"}
    c02 = _analysed(clip("c02", 2, 120.0, 151.0, [{"code": "keyword", "t": 130.0, "strength": 0.6, "signal": "keywords", "value": "oha"}],
                         {"keywords": 0.6, "speech": 0.5}, 41, 0.31),
                    _judge(hook_score=58, retention_score=66, trend_fit_score=60, funny=6, exciting=5, useful=3, self_contained=False))
    m01 = _analysed({**clip("m01", 3, 200.0, 230.0, [{"code": "manual", "t": 200.0, "strength": 1.0, "signal": "manual"}],
                            {"voice": 0.5}, 50, 0.5), "manual": True, "created_at": "2026-12-01T00:00:00+00:00"},
                    _judge(hook_score=70, retention_score=72, exciting=8))
    curve = [0.2] * int(SECONDS)
    for k in range(30, 60):
        curve[k] = 0.72
    for k in range(125, 140):
        curve[k] = 0.31
    for k in range(205, 225):
        curve[k] = 0.5
    _json(d / "highlights.json", {"version": 1, "project_id": PID, "mode": "gaming", "language": "en", "duration": SECONDS,
                                  "created_at": "2026-12-01T00:00:00+00:00", "candidates": [c01, c02, m01],
                                  "signals": {"game": {"status": "ok", "share": 0.31}, "laughter": {"status": "ok", "share": 0.13},
                                              "loudness": {"status": "ok", "share": 0.15}, "voice": {"status": "ok", "share": 0.11},
                                              "keywords": {"status": "ok", "share": 0.13}, "speech": {"status": "ok", "share": 0.1}},
                                  "curve": {"resolution_s": 1.0, "values": curve}})
    _json(d / "manual.json", {"version": 1, "clips": [{"id": "m01", "start": 200.0, "end": 230.0,
                                                       "created_at": "2026-12-01T00:00:00+00:00"}], "last": 1})
    _json(d / "hype_curve.json", {"version": 1, "project_id": PID, "mode": "gaming", "duration": SECONDS, "resolution_s": 1,
                                  "scale": 100, "combined": [round(v * 100) for v in curve], "signals": {}})
    _json(d / "review.json", {"highlights_created_at": "2026-12-01T00:00:00+00:00", "accepted": [], "hooks": {},
                              "facecam": None, "facecam_checked": True})
    _json(d / "easy.json", {"easy": True, "mode_auto": True, "shown": 6, "clips": {}, "v2": False,
                            "notified_for": "2026-12-01T00:00:00+00:00"})


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8197)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--gif", default=None, help="write the docs GIF of the panel to this file")
    ap.add_argument("--timeout", type=float, default=1500.0)
    args = ap.parse_args()
    sys.path.insert(0, str(REPO / "scripts"))
    import game_guard  # CLAUDE.md rule 5: never while a game runs

    if game_guard.check("the score panel browser check") != 0:
        return 3
    from safe_delete import safe_rmtree

    t0 = time.time()
    root = Path(tempfile.mkdtemp(prefix="sharkyclips-score-"))
    fx = root / "fx"
    r = subprocess.run([sys.executable, str(REPO / "frontend/scripts/layout-fixture.py"), str(fx)],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        return 2
    home = fx / "home"
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    cfg.update(easy_swear_strict=False, performance_mode="turbo")
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    ws = Path(cfg["workspace_dir"])
    build(ws)
    env = {**env_for(home, "http://127.0.0.1:9"), "SHARKYCLIPS_LIVE_LOOP": "0", "SHARKYCLIPS_LOL_EVENTS": "0",
           "SHARKYCLIPS_NO_BLEEP_CHECK": "1", "SHARKYCLIPS_NO_CPU_CHECK": "1", "SHARKYCLIPS_PUBLISH_LOOP": "0",
           "SHARKYCLIPS_SHARED_CLIENT": str(root / "none.json"), "SHARKYCLIPS_LOL_DEFAULT_PORT": "0",
           "SHARKYCLIPS_DOWNLOADS": str(fx / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(fx / "queue"),
           "APPDATA": str(root / "appdata")}
    (root / "appdata").mkdir()
    proc = None
    server_log = root / "server.log"
    ok = False
    try:
        out = open(server_log, "w", encoding="utf-8")  # noqa: SIM115 - closed when the process ends
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(args.port)],
                                env=env, cwd=str(BACKEND), stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        app = f"http://127.0.0.1:{args.port}"
        wait_for("server up", lambda: get(app, "/api/app").get("version"), 120, 0.5)
        log(f"server {proc.pid} up at {app}, project {PID}")

        def node(*extra: str, env_extra: dict | None = None) -> str:
            res = subprocess.run(["node", str(REPO / "frontend/scripts/score-check.mjs"), app, PID, *extra],
                                 cwd=str(REPO / "frontend"), capture_output=True, text=True, encoding="utf-8",
                                 timeout=max(60.0, args.timeout - (time.time() - t0)), env={**os.environ, **(env_extra or {})})
            print(res.stdout[-16000:], flush=True)
            if res.returncode != 0:
                print(res.stderr[-4000:], flush=True)
                raise RuntimeError("score-check.mjs failed (see above)")
            return res.stdout

        if args.gif:
            node(env_extra={"SCW_GIF": str(root / "gif")})
            frames = sorted((root / "gif").glob("gif-*.png"))
            assert frames, "no GIF frames"
            ff = shutil.which("ffmpeg") or "ffmpeg"
            pal = root / "palette.png"
            subprocess.run([ff, "-y", "-v", "error", "-framerate", "4", "-i", str(root / "gif" / "gif-%03d.png"),
                            "-vf", "scale=900:-1:flags=lanczos,palettegen=max_colors=128", str(pal)], check=True, timeout=120)
            subprocess.run([ff, "-y", "-v", "error", "-framerate", "4", "-i", str(root / "gif" / "gif-%03d.png"), "-i", str(pal),
                            "-lavfi", "scale=900:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4",
                            "-loop", "0", args.gif], check=True, timeout=300)
            log(f"GIF: {args.gif} ({Path(args.gif).stat().st_size // 1024} KB, {len(frames)} frames)")
        else:
            o = node(str(root / "shots"))
            res = json.loads(next(x for x in o.splitlines() if x.startswith("SCORE_RESULT=")).split("=", 1)[1])
            for cid in ("c01", "c02", "m01"):
                w = get(app, f"/api/projects/{PID}/clips/{cid}/score")
                assert w["available"] and w["score"] == sum(p["points"] for p in w["parts"]), f"{cid}: parts != score"
            hl = json.loads((ws / PID / "highlights.json").read_text(encoding="utf-8"))
            c02 = next(c for c in hl["candidates"] if c["id"] == "c02")
            assert get(app, f"/api/projects/{PID}/clips/c02/score")["score"] == c02["publish"]["viral_score"], \
                "c02 (untouched) differs from its analysis score"
            log(f"SUMMARY={json.dumps(res)}")
        ok = True
        log(f"PASS in {time.time() - t0:.0f} s")
        return 0
    except Exception as exc:  # noqa: BLE001
        log(f"FAIL: {exc}")
        return 2
    finally:
        if proc is not None:
            if proc.poll() is None:  # our own server, by its PID
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                else:
                    proc.kill()
            proc.wait(timeout=30)
        if not ok:
            try:
                print("----- server log (tail) -----\n" + server_log.read_text(encoding="utf-8", errors="replace")[-8000:])
            except OSError:
                pass
            dest = os.environ.get("GOLDEN_ARTIFACTS")
            if dest:
                if (root / "shots").is_dir():
                    shutil.copytree(root / "shots", Path(dest) / "score-shots", dirs_exist_ok=True)
                shutil.copy(server_log, Path(dest) / "score-server.log")
        if not args.keep:
            safe_rmtree(root)
        else:
            log(f"kept {root}")


if __name__ == "__main__":
    sys.exit(main())
