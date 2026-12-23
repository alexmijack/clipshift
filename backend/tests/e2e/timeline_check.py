"""1.2.93 Match timeline + live preview, end to end on the real app with a real browser (Microsoft Edge).

    python backend/tests/e2e/timeline_check.py [--port 8198] [--keep] [--parts live,timeline|simple] [--gif <file>]

Builds the layout fixture (frontend/scripts/layout-fixture.py: a LoL match matched to the video, talk / laugh
peaks, live markers, 18 clips) in a throwaway folder plus two projects of its own:
    timeline-long-0001    3 hours, 500 LoL events, 300 peaks, 40 marks, 40 clips (smoothness + grouping)
    timeline-nogame-0001  one minute, no match data (the timeline works without the game layer)
starts the real server (cli.py serve) and runs
    frontend/scripts/live-preview-check.mjs   live preview frames vs the render, the live bleep, no render while playing
    frontend/scripts/timeline-check.mjs       marks ±1 s, click, "Clip from here" -> manual clip, keys, filters,
                                              no-game project, 3 h / 500 events, axe, themes, sizes, 12 languages
Then, from here: the manual clip made from the timeline is rendered (its video exists, its range is the one
filled in) and the rendered clip's sound has the bleep tone exactly where the live preview bleeped.
`--parts simple` (1.2.102, a separate run) instead runs frontend/scripts/simple-flow-check.mjs: one screen at
1280x800, ticks, Share off with nothing ticked, the Edit sheet's slow-motion switch, the stuck-game note, Settings.
CI: the golden-path action runs it after swipe_check (Windows, Microsoft Edge plays the H.264 renders).
"""

from __future__ import annotations

import argparse
import json
import math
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
sys.path.insert(0, str(REPO / "frontend/scripts"))

from golden_path import env_for, get, wait_for  # noqa: E402

LONG = "timeline-long-0001"
NOGAME = "timeline-nogame-0001"
LIVE_CLIP = "c11"  # not rendered in the fixture, has a bleep


def log(msg: str) -> None:
    print(f"[timeline {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _extra_project(ws: Path, src: Path, pid: str, duration: float, n_events: int, n_peaks: int, n_marks: int,
                   n_clips: int) -> None:
    d = ws / pid
    (d / "clips").mkdir(parents=True)
    shutil.copy(src / "source.mp4", d / "source.mp4")
    _json(d / "meta.json", {"id": pid, "title": f"TIMELINE CHECK {pid}", "mode": "gaming", "duration": duration,
                            "resolution": "640x360", "width": 640, "height": 360, "fps": 30.0, "files": {"source": "source.mp4"},
                            "source": {"type": "file", "value": "source.mp4"}, "created_at": "2026-10-01T00:00:00+00:00",
                            "transcript": {"language": "en", "segments": 1, "words": 10}})
    _json(d / "transcript.json", {"language": "en", "segments": [
        {"start": 0.5, "end": 50.0, "words": [{"start": 0.5 + i * 4, "end": 1.2 + i * 4, "word": f" word{i}."} for i in range(10)]}]})
    cands = []
    for i in range(n_clips):
        s = round(5 + i * (duration - 40) / max(1, n_clips), 2)
        cands.append({"id": f"c{i + 1:02d}", "rank": i + 1, "start": s, "end": s + 20, "duration": 20, "peak": s + 10,
                      "hype_score": 90 - i, "score": 0.9, "text": f"moment {i + 1}", "reasons": [],
                      "publish": {"available": True, "viral_score": 80 - i, "titles": [f"Moment {i + 1}"], "language": "en"}})
    _json(d / "highlights.json", {"version": 1, "project_id": pid, "mode": "gaming", "language": "en", "duration": duration,
                                  "created_at": "2026-10-01T00:00:00+00:00", "candidates": cands})
    res = 1 if duration <= 600 else 6
    n = int(duration // res)
    voice = [10] * n
    laugh = [10] * n
    for k in range(n_peaks):  # spread peaks, a few close together (grouping)
        i = int((k * 7919) % n)
        (voice if k % 3 else laugh)[i] = 70 + (k % 30)
    _json(d / "hype_curve.json", {"version": 1, "project_id": pid, "mode": "gaming", "duration": duration, "resolution_s": res,
                                  "scale": 100, "combined": [20] * n,
                                  "signals": {"voice": {"share": 0.2, "values": voice}, "laughter": {"share": 0.1, "values": laugh}}})
    _json(d / "review.json", {"highlights_created_at": "2026-10-01T00:00:00+00:00", "accepted": [], "hooks": {},
                              "facecam": {"x": 0.02, "y": 0.6, "w": 0.25, "h": 0.33, "source": "auto", "confidence": 0.9},
                              "facecam_checked": True})
    if n_marks:
        _json(d / "markers.json", {"markers": [{"t": round(37 + k * duration / (n_marks + 1), 2), "source": "hotkey"}
                                               for k in range(n_marks)]})
    if n_events:
        kinds = ["kill", "kill", "kill", "death", "multikill", "kill", "dragon", "ace", "kill", "baron", "first_blood"]
        sides = ["me", "ally", "enemy", "me", "ally"]
        tl = []
        for k in range(n_events):
            t = round(20 + (duration - 40) * (k / n_events) + 3 * math.sin(k), 2)  # clusters of nearby fights
            kind = kinds[k % len(kinds)]
            side = "me" if kind in ("death", "first_blood") else sides[k % len(sides)]
            e = {"t": t, "kind": kind, "side": side, "mine": side == "me", "who": "Shark" if side == "me" else f"P{k % 9}",
                 "champion": "Viktor" if side == "me" else "Ahri"}
            if kind == "multikill":
                e.update(n=2 + k % 4, start=round(t - 6, 2))
            tl.append(e)
        _json(d / "game_events.json", {"version": 1, "used": True, "confidence": "high", "video_start_wall": 1790000000.0,
                                        "champion": "Viktor", "matches": [], "events": [], "timeline": tl})


def tone_ratio(clip: Path, a: float, b: float) -> tuple[float, float]:
    """1 kHz energy share of the rendered clip's sound inside [a, b] and around it (output seconds)."""
    import numpy as np

    raw = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-i", str(clip), "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], capture_output=True, timeout=120).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0

    def share(lo: float, hi: float) -> float:
        seg = x[max(0, int(lo * 16000)):max(0, int(hi * 16000))]
        if len(seg) < 400:
            return 0.0
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        f = np.fft.rfftfreq(len(seg), 1 / 16000)
        tone = spec[(f > 900) & (f < 1100)].sum()
        return float(tone / max(spec.sum(), 1e-12))

    inside = share(a + 0.1, b - 0.1)
    outside = max(share(max(0.0, a - 1.2), a - 0.15), share(b + 0.15, b + 1.0))
    return inside, outside


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8198)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--parts", default="live,timeline")
    ap.add_argument("--gif", default=None, help="write the docs GIF (timeline + live preview) to this file")
    ap.add_argument("--timeout", type=float, default=1500.0)
    args = ap.parse_args()
    sys.path.insert(0, str(REPO / "scripts"))
    import game_guard  # CLAUDE.md rule 5: never while a game runs

    if game_guard.check("the match timeline browser check") != 0:
        return 3
    from safe_delete import safe_rmtree

    t0 = time.time()
    root = Path(tempfile.mkdtemp(prefix="sharkyclips-timeline-"))
    fx = root / "fx"
    r = subprocess.run([sys.executable, str(REPO / "frontend/scripts/layout-fixture.py"), str(fx)],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        return 2
    pid = r.stdout.strip().splitlines()[-1].strip()
    home = fx / "home"
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    cfg.update(easy_swear_strict=False, transcribe_model="small", performance_mode="turbo")
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    ws = Path(cfg["workspace_dir"])
    pdir = ws / pid
    _extra_project(ws, pdir, LONG, 3 * 3600.0, 500, 300, 40, 40)
    _extra_project(ws, pdir, NOGAME, 60.0, 0, 6, 1, 3)
    import importlib.util

    spec = importlib.util.spec_from_file_location("layout_fixture", REPO / "frontend/scripts/layout-fixture.py")
    lf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lf)
    events = [[t, k, s] for t, k, s, *_ in lf.LOL_EVENTS]

    env = {**env_for(home, "http://127.0.0.1:9"), "SHARKYCLIPS_LIVE_LOOP": "0", "SHARKYCLIPS_LOL_EVENTS": "0",
           "SHARKYCLIPS_NO_BLEEP_CHECK": "1", "SHARKYCLIPS_NO_CPU_CHECK": "1", "SHARKYCLIPS_PUBLISH_LOOP": "0",
           "SHARKYCLIPS_SHARED_CLIENT": str(root / "none.json"), "SHARKYCLIPS_LOL_DEFAULT_PORT": "0",
           "SHARKYCLIPS_DOWNLOADS": str(fx / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(fx / "queue"),
           "APPDATA": str(root / "appdata")}
    (root / "appdata").mkdir()
    proc = None
    server_log = root / "server.log"
    ok = False
    summary: dict = {}
    try:
        out = open(server_log, "w", encoding="utf-8")  # noqa: SIM115 - closed when the process ends
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(args.port)],
                                env=env, cwd=str(BACKEND), stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        app = f"http://127.0.0.1:{args.port}"
        wait_for("server up", lambda: get(app, "/api/app").get("version"), 120, 0.5)
        log(f"server {proc.pid} up at {app}, projects {pid}, {LONG}, {NOGAME}")

        def node(script: str, *extra: str, env_extra: dict | None = None) -> str:
            res = subprocess.run(["node", str(REPO / "frontend/scripts" / script), app, *extra],
                                 cwd=str(REPO / "frontend"), capture_output=True, text=True, encoding="utf-8",
                                 timeout=max(60.0, args.timeout - (time.time() - t0)), env={**os.environ, **(env_extra or {})})
            print(res.stdout[-14000:], flush=True)
            if res.returncode != 0:
                print(res.stderr[-4000:], flush=True)
                raise RuntimeError(f"{script} failed (see above)")
            return res.stdout

        if "live" in args.parts:
            o = node("live-preview-check.mjs", pid, LIVE_CLIP, str(root / "shots"))
            res = json.loads(next(x for x in o.splitlines() if x.startswith("LIVE_RESULT=")).split("=", 1)[1])
            summary["live"] = res
            clip = pdir / "clips" / res["rendered"]
            a, b = res["bleep_src"][0]
            ins, outs = tone_ratio(clip, a - res["start"], b - res["start"])
            log(f"rendered bleep: 1 kHz share {ins:.2f} inside, {outs:.3f} around it")
            assert ins > 0.5 and outs < 0.1, f"the render's bleep isn't where the live preview bleeped ({ins:.2f} / {outs:.3f})"
            summary["render_bleep"] = {"inside": round(ins, 3), "around": round(outs, 3)}
        if "timeline" in args.parts:
            o = node("timeline-check.mjs", pid, LONG, NOGAME, str(root / "shots"), env_extra={"TL_EVENTS": json.dumps(events)})
            res = json.loads(next(x for x in o.splitlines() if x.startswith("TL_RESULT=")).split("=", 1)[1])
            summary["timeline"] = res
            cid = res.get("clip")
            assert cid, "the timeline made no manual clip"

            def rendered():
                c = (get(app, f"/api/projects/{pid}").get("clips") or {}).get(cid)
                return c if c and c.get("file") and (pdir / "clips" / c["file"]).is_file() else None

            c = wait_for(f"manual clip {cid} rendered", rendered, 300, 2)
            assert abs(float(c["start"]) - res["range"]["start"]) < 0.06 and abs(float(c["end"]) - res["range"]["end"]) < 0.06, \
                f"the rendered clip is {c['start']}-{c['end']}, the timeline filled {res['range']}"
            log(f"manual clip {cid} rendered: {c['file']} ({c['start']}-{c['end']})")
        if "simple" in args.parts:  # 1.2.102: run on its own (its Edit switch re-renders c11, which "live" needs unrendered)
            o = node("simple-flow-check.mjs", pid, str(root / "shots"))
            assert "SIMPLE FLOW OK" in o, "simple-flow-check.mjs didn't finish"
            # 1.2.112: the same ticks on a slow server whose answers come in the wrong order
            # 1.2.122: a failing round leaves screenshot + cards + "Select all" + console + server answers (CI artifact)
            dump = Path(os.environ["GOLDEN_ARTIFACTS"]) / "tick-race" if os.environ.get("GOLDEN_ARTIFACTS") else root / "tick-race"
            o = node("tick-race-check.mjs", pid, "10", env_extra={"TICK_RACE_DUMP": str(dump)})
            assert "TICK RACE OK" in o, "tick-race-check.mjs didn't finish"
            summary["simple"] = "ok"
        if args.gif:
            node("timeline-check.mjs", pid, LONG, NOGAME, str(root / "gif"), env_extra={"TL_PARTS": "gif", "TL_EVENTS": json.dumps(events)})
            frames = sorted((root / "gif").glob("gif-*.png"))
            assert frames, "no GIF frames"
            ff = shutil.which("ffmpeg") or "ffmpeg"
            pal = root / "palette.png"
            subprocess.run([ff, "-y", "-v", "error", "-framerate", "4", "-i", str(root / "gif" / "gif-%03d.png"),
                            "-vf", "scale=960:-1:flags=lanczos,palettegen=max_colors=128", str(pal)], check=True, timeout=120)
            subprocess.run([ff, "-y", "-v", "error", "-framerate", "4", "-i", str(root / "gif" / "gif-%03d.png"), "-i", str(pal),
                            "-lavfi", "scale=960:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4",
                            "-loop", "0", args.gif], check=True, timeout=300)
            log(f"GIF: {args.gif} ({Path(args.gif).stat().st_size // 1024} KB, {len(frames)} frames)")
        ok = True
        log(f"SUMMARY={json.dumps(summary)}")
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
                    shutil.copytree(root / "shots", Path(dest) / "timeline-shots", dirs_exist_ok=True)
                shutil.copy(server_log, Path(dest) / "timeline-server.log")
        if not args.keep:
            safe_rmtree(root)
        else:
            log(f"kept {root}")


if __name__ == "__main__":
    sys.exit(main())
