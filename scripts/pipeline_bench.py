"""Speed measurement (1.2.98): drop one real video on a throwaway ClipShift and time every step.

    .venv/Scripts/python scripts/pipeline_bench.py <video> --out result.json [--port 8197]
        [--mode turbo|balanced|silent] [--weak] [--cut SECONDS] [--timeout 1800] [--label before]

Starts the real server (`cli.py serve`) on a NEW settings folder in the temp folder (the owner's
settings, projects and videos are only read: the video is hard-linked into the throwaway
workspace, never moved or changed), drops the video through Easy mode's API like the app window
does, and records, from the moment of the drop:

  page       the project page can open (the import job knows its project)
  first_card the first clip card is on the page            first_title  ... with a title
  first_clip the first clip has a video (playable)         done         every job ended
  jobs       start / end of every job (import, transcribe, highlights, analyze, render, ...)

--weak     a weak PC: no NVIDIA GPU (CUDA hidden), the Light preset.
--cut S    only the first S seconds of the video (a weak-PC run that would not finish in 30 min;
           the full-length time is then ESTIMATED and marked so).
--lang-test XX   1.2.99: a fresh install's settings (default content language, UI language XX) and the video
           dropped with XX picked at the top: every title / hook / description / tag must come out in XX.
--until analyzed   stop once every clip is analysed (titles written), before the renders;
           first_clip: once the first clip has a video; analyzed+first_clip: once both happened.
--share-during   1.2.108: a second project (a 3-min piece of the video, 4 clips without a video yet) is shared to a
           fake YouTube while the big one is worked on: one clip during the transcription, three in a row
           during the AI analysis. Measured: from Share to the upload's end, and whether the analysis went on.
GPU: the local AI's share on the GPU (Ollama /api/ps size_vram / size) is sampled every 3 s.
Hard time limit: --timeout (default 30 min, CLAUDE.md rule 5); checks the game guard first and
stops the server it started (by its PID) when a game starts.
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
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND / "tests"))
sys.path.insert(0, str(REPO / "scripts"))

# what a real install keeps from the owner's settings (models, languages); never tokens / accounts
KEEP = ("output_language", "transcribe_language", "transcribe_model", "llm_enabled", "llm_model",
        "llm_fallback_model", "llm_num_ctx", "fast_analysis", "auto_analyze", "video_encoder", "default_mode",
        "watch_render_top", "gpu_verified", "ui_language")


def get(app: str, path: str, token: str | None = None, body: dict | None = None, timeout: float = 30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(app + path, data=data, method="POST" if data else "GET")
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-ClipShift-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _token(home: Path) -> dict:
    """The throwaway home's API token (quit needs it next to the X-ClipShift header)."""
    try:
        return {"X-ClipShift-Token": (home / "api_token").read_text(encoding="ascii").strip()}
    except OSError:
        return {}


def log(msg: str) -> None:
    print(f"[bench {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def seed_share(ws: str, part: str, name: str) -> int:
    """(child process, on the throwaway home) a project whose clips can be shared; none has a video yet."""
    sys.path.insert(0, str(BACKEND))
    from sharkyclips.project import write_json_atomic

    d = Path(ws) / name
    d.mkdir(parents=True)
    os.link(part, d / "source.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", part, "-ac", "1", "-ar", "16000", str(d / "audio.wav")], check=True)
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                                       part], capture_output=True, text=True, check=True).stdout)
    v = next(s for s in probe["streams"] if s["codec_type"] == "video")
    dur = float(probe["format"]["duration"])
    write_json_atomic(d / "meta.json", {"title": "Second project", "duration": dur, "width": v["width"], "height": v["height"],
                                        "fps": 60, "audio_codec": "aac", "mode": "gaming"})
    words = [{"start": 1.0 + i, "end": 1.6 + i, "word": f" word{i}"} for i in range(int(dur) - 4)]
    write_json_atomic(d / "transcript.json", {"language": "en", "segments": [
        {"start": w["start"], "end": w["end"], "words": [w]} for w in words]})
    cands = [{"id": f"c{i + 1:02d}", "rank": i + 1, "start": 5.0 + i * 40, "end": 35.0 + i * 40, "duration": 30.0,
              "peak": 20.0 + i * 40, "score": 0.9 - i * 0.1, "text": f"clip {i + 1}", "reasons": [],
              "publish": {"available": True, "viral_score": 80 - i, "viral_label": "high", "titles": [f"Play number {i + 1}"],
                          "hashtags": ["#gaming"], "description": "What a moment.", "cover_text": "", "hook_text": "",
                          "language": "en"}} for i in range(4)]
    write_json_atomic(d / "highlights.json", {"created_at": "2026-10-01T00:00:00+00:00", "candidates": cands})
    write_json_atomic(d / "review.json", {"highlights_created_at": "2026-10-01T00:00:00+00:00",
                                          "accepted": [c["id"] for c in cands]})
    return 0


class Sharer:
    """--share-during: press Share at the planned moments, like the board does, and watch what happens."""

    PID = "bench-share"

    def __init__(self, app: str, token: str, fake, t0: float):
        self.app, self.token, self.fake, self.t0 = app, token, fake, t0
        self.plan = [("transcribe", ["c01"]), ("analyze", ["c02", "c03", "c04"])]
        self.rows: list[dict] = []
        self.last: dict = {}

    def step(self, jobs: list[dict], pid: str | None) -> None:
        now = time.time() - self.t0
        big = next((j for j in jobs if j.get("project_id") == pid and j["lane"] == "gpu" and j["status"] == "running"), None)
        if self.plan and big and big["kind"] == self.plan[0][0] and (big.get("progress") or 0) > 0.1:
            kind, cids = self.plan.pop(0)
            for cid in cids:
                r = get(self.app, f"/api/share/{self.PID}/publish", self.token,
                        {"clips": [cid], "platforms": ["youtube"], "undo_s": 0})
                self.rows.append({"clip": cid, "during": kind, "pressed": round(time.time() - self.t0, 1), "done": None,
                                  "state": r["batch"]["state"], "big_progress": big.get("progress")})
            log(f"shared {cids} during {kind} ({big.get('progress')})")
        for r in self.rows:
            if r["done"] is None:
                for j in jobs:
                    if j.get("project_id") == self.PID and (j["params"].get("clip_id") == r["clip"]
                                                            or r["clip"] in (j["params"].get("clip_ids") or [])):
                        r.setdefault("steps", {})[j["kind"]] = [j["lane"], j["status"], round((j.get("started") or 0) - self.t0, 1),
                                                                round((j.get("finished") or 0) - self.t0, 1), j.get("paused_seconds")]
                        if j["status"] == "error":
                            r["error"] = j["error"]
                        if j["kind"] == "upload" and j["status"] == "done":
                            r["done"] = round(now, 1)
                            log(f"{r['clip']} is on YouTube {r['done'] - r['pressed']:.1f} s after Share; the big video: "
                                f"{big['kind'] + ' ' + str(big.get('progress')) if big else '-'}, paused: {(big or {}).get('paused')}")
        if big and (big["kind"], big.get("paused")) != self.last.get("k"):
            self.last["k"] = (big["kind"], big.get("paused"))
            self.last.setdefault("log", []).append([round(now, 1), big["kind"], big.get("paused"), big.get("progress"),
                                                    big.get("paused_seconds")])

    def finished(self) -> bool:
        return not self.plan and all(r["done"] is not None for r in self.rows)

    def report(self) -> dict:
        return {"rows": self.rows, "big": self.last.get("log"), "uploads": len(self.fake.videos)}


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=8197)
    ap.add_argument("--mode", default="turbo")
    ap.add_argument("--weak", action="store_true")
    ap.add_argument("--cut", type=float, default=0)
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("--label", default="")
    ap.add_argument("--lang-test", default="")
    ap.add_argument("--until", default="done", choices=["done", "analyzed", "first_clip", "analyzed+first_clip"])
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--lol-history", action="store_true",
                    help="the throwaway workspace gets 3 earlier LoL projects (meta only), like a LoL player's PC")
    ap.add_argument("--home", help="reuse this throwaway root (second drop of the same video: cache check)")
    ap.add_argument("--seed-models", help="1.2.100: a settings folder whose models/ are hard-linked into the throwaway "
                    "home (a PC that already downloaded them; without it every run downloads ~400 MB first)")
    ap.add_argument("--share-during", action="store_true")
    ap.add_argument("--seed-share", nargs=3, help=argparse.SUPPRESS)  # (child process) home's second project
    args = ap.parse_args()
    if args.seed_share:
        return seed_share(*args.seed_share)

    import game_guard
    from safe_delete import safe_rmtree

    if game_guard.check("the speed measurement (Whisper + LLM + renders)") != 0:
        return 3
    src = Path(args.video).resolve()
    root = Path(args.home) if args.home else Path(tempfile.mkdtemp(prefix="sharkyclips-bench-"))
    home, ws, inp = root / "home", root / "workspace", root / "in"
    for d in (home, ws, inp):
        d.mkdir(parents=True, exist_ok=True)
    if args.seed_models:  # only read by the app: hard links (a re-download would replace the link, not the file)
        seed = Path(args.seed_models) / "models"
        for f in seed.rglob("*"):
            dest = home / "models" / f.relative_to(seed)
            if f.is_file() and not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(f, dest)
                except OSError:
                    shutil.copyfile(f, dest)
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    owner = {}
    try:
        owner = json.loads((Path.home() / ".sharkyclips" / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    cfg_path = home / "config.json"
    if not cfg_path.is_file():
        cfg = {k: owner[k] for k in KEEP if k in owner}
        cfg.update({"workspace_dir": str(ws), "onboarding_done": True, "ui_mode": "easy", "seen_version": version,
                    "updates_seen": [version], "easy_tour_done": True, "performance_mode": args.mode,
                    "perf_pause_video": False, "perf_pause_fullscreen": False, "perf_pause_busy": False,
                    "perf_pause_games": False, "full_upload_default": False})
        if args.weak:
            cfg.update({"performance_preset": "light", "processing_device": "cpu"})
        if args.lang_test:  # what a fresh install writes: the default content language, never chosen
            cfg.pop("content_language", None)
            cfg.update({"output_language": "en", "ui_language": args.lang_test})
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    if args.lol_history:
        for i in range(3):
            d = ws / f"old-lol-{i}"
            d.mkdir(parents=True, exist_ok=True)
            (d / "meta.json").write_text(json.dumps({"id": d.name, "title": "old", "duration": 1800,
                                                     "created_at": f"2026-11-0{i + 1}T10:00:00+00:00",
                                                     "game_detect": {"key": "x", "game": "lol"}}), encoding="utf-8")
    video = inp / src.name
    if not video.exists():
        if args.cut:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-t", str(args.cut), "-c", "copy", str(video)],
                           check=True, timeout=600)
        else:
            try:
                os.link(src, video)  # same drive: no copy; the original is only read
            except OSError:
                shutil.copyfile(src, video)
    env = {**os.environ, "SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1",
           "SHARKYCLIPS_DOWNLOADS": str(home / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(home / "queue"),
           "SHARKYCLIPS_NO_BROWSER": "1", "SHARKYCLIPS_NO_KEYCHAIN": "1", "SHARKYCLIPS_SUPERVISED": "1",
           "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "SHARKYCLIPS_YTDLP_AUTOUPDATE": "0",
           "SHARKYCLIPS_LOL_EVENTS": "0", "SHARKYCLIPS_LOL_DEFAULT_PORT": "0"}
    if args.weak:
        env.update({"CUDA_VISIBLE_DEVICES": "", "SHARKYCLIPS_SIM_NO_GPU": "1", "SHARKYCLIPS_SIM_THREADS": "4",
                    "SHARKYCLIPS_SIM_RAM_GB": "8"})
    fake = None
    if args.share_during:
        from fake_youtube import FakeYouTube

        fake = FakeYouTube()
        env["SHARKYCLIPS_YT_ENDPOINT"] = fake.start()
        env["SHARKYCLIPS_SHARED_CLIENT"] = str(root / "none.json")
        part = inp / "part.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "600", "-i", str(src), "-t", "180", "-c", "copy", str(part)],
                       check=True, timeout=300)
        for cmd in ([str(BACKEND / "tests" / "e2e" / "golden_path.py"), "--connect"],
                    [str(Path(__file__).resolve()), "x", "--out", "x", "--seed-share", str(ws), str(part), "bench-share"]):
            r = subprocess.run([sys.executable, *cmd], env=env, cwd=str(BACKEND), capture_output=True, text=True,
                               encoding="utf-8", timeout=300)
            if r.returncode != 0:
                log(f"setting up the second project failed: {r.stdout} {r.stderr[-1500:]}")
                return 2
    log_path = root / f"server-{int(time.time())}.log"
    out = open(log_path, "w", encoding="utf-8")  # noqa: SIM115
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(args.port)],
                            env=env, cwd=str(BACKEND), stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
    log(f"server pid {proc.pid}, home {home}")
    app = f"http://127.0.0.1:{args.port}"
    res: dict = {"label": args.label, "video": src.name, "mode": args.mode, "weak": args.weak, "cut": args.cut,
                 "version": version, "marks": {}, "jobs": [], "ok": False}
    t_end = time.time() + args.timeout
    try:
        for _ in range(240):
            try:
                if get(app, "/api/app", timeout=2).get("version"):
                    break
            except (urllib.error.URLError, OSError, ValueError):
                time.sleep(0.5)
        html = urllib.request.urlopen(app + "/", timeout=10).read().decode("utf-8")
        token = html.split('name="sharkyclips-token" content="', 1)[1].split('"', 1)[0]
        res["server_ready_s"] = None
        import threading

        gpu: list = []
        stop_gpu = threading.Event()

        def sample_gpu() -> None:
            while not stop_gpu.wait(3):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=3) as r:
                        for m in json.loads(r.read().decode("utf-8")).get("models") or []:
                            gpu.append({"t": round(time.time() - t0, 1), "model": m["name"],
                                        "share": round(m["size_vram"] / max(1, m["size"]), 3),
                                        "vram_mb": round(m["size_vram"] / 2**20)})
                except Exception:  # noqa: BLE001
                    pass

        t0 = time.time()
        threading.Thread(target=sample_gpu, daemon=True).start()
        body = {"path": str(video), "mode": "gaming", "language": "auto"}
        if args.lang_test:
            body["content_language"] = args.lang_test
        job = get(app, "/api/easy/projects", token, body)
        marks = res["marks"]
        marks["drop_answer"] = round(time.time() - t0, 2)
        pid = None
        last_guard = 0.0
        sharer = Sharer(app, token, fake, t0) if fake is not None else None
        while time.time() < t_end:
            now = time.time()
            if now - last_guard > 20:
                last_guard = now
                if game_guard.running_games() and os.environ.get("SHARKYCLIPS_RUN_DURING_GAME") != "1":
                    res["stopped"] = "a game started"
                    log("a game started: stopping")
                    break
            jobs = get(app, "/api/jobs", token)
            imp = next((j for j in jobs if j["id"] == job["id"]), None)
            if pid is None and imp and imp.get("project_id"):
                pid = imp["project_id"]
                marks["page"] = round(now - t0, 2)
                res["project_id"] = pid
                log(f"page can open after {marks['page']} s ({pid})")
            if sharer is not None:
                sharer.step(jobs, pid)
            if pid:
                try:
                    v = get(app, f"/api/easy/projects/{pid}", token)
                except urllib.error.HTTPError:
                    v = {}
                clips = v.get("clips") or []
                if clips and "first_card" not in marks:
                    marks["first_card"] = round(now - t0, 2)
                    log(f"first card after {marks['first_card']} s (first look: {bool(v.get('preliminary'))})")
                if clips and not v.get("preliminary") and "final_card" not in marks:
                    marks["final_card"] = round(now - t0, 2)
                    log(f"final cards after {marks['final_card']} s")
                if any((c.get("publish") or {}).get("title") or c.get("title") for c in clips) and "first_title" not in marks:
                    marks["first_title"] = round(now - t0, 2)
                    log(f"first title after {marks['first_title']} s")
                if any((c.get("render") or {}).get("has_video") for c in clips) and "first_clip" not in marks:
                    marks["first_clip"] = round(now - t0, 2)
                    log(f"first playable clip after {marks['first_clip']} s")
                mine = [j for j in jobs if j.get("project_id") == pid or j["id"] == job["id"]]
                active = [j for j in mine if j["status"] in ("queued", "running")]
                ana = [j for j in mine if j["kind"] == "analyze"]
                if (ana and all(j["status"] not in ("queued", "running") for j in ana) and "analyzed" not in marks
                        and all((c.get("publish") or {}).get("viral_score") is not None for c in clips)):
                    marks["analyzed"] = round(now - t0, 2)
                    log(f"every clip analysed after {marks['analyzed']} s")
                if args.until != "done" and all(m in marks for m in args.until.split("+")) and (
                        sharer is None or sharer.finished()):
                    res["ok"] = True
                    break
                if "first_clip" in marks and not active and now - t0 > 5:
                    time.sleep(3)  # a chained job may be submitted right after the last one ends
                    jobs = get(app, "/api/jobs", token)
                    mine = [j for j in jobs if j.get("project_id") == pid or j["id"] == job["id"]]
                    if not [j for j in mine if j["status"] in ("queued", "running")]:
                        marks["done"] = round(time.time() - t0, 2)
                        res["ok"] = True
                        res["clips"] = [{"id": c["id"], "start": c.get("start"), "end": c.get("end"),
                                         "score": (c.get("publish") or {}).get("viral_score"),
                                         "title": (c.get("publish") or {}).get("title") or c.get("title"),
                                         "video": (c.get("render") or {}).get("has_video")} for c in clips]
                        break
            if imp and imp["status"] in ("error", "cancelled"):
                res["error"] = imp.get("error")
                break
            time.sleep(0.25)
        else:
            res["stopped"] = "time limit"
        if sharer is not None:
            res["shares"] = sharer.report()
        jobs = get(app, "/api/jobs", token)
        for j in jobs:
            if j.get("project_id") == pid or j["id"] == job["id"]:
                res["jobs"].append({"kind": j["kind"], "status": j["status"], "params": {k: j["params"].get(k) for k in ("clip_id", "rank", "ranks") if k in j["params"]},
                                    "queued_at": round(j["created"] - t0, 2),
                                    "started": round(j["started"] - t0, 2) if j.get("started") else None,
                                    "finished": round(j["finished"] - t0, 2) if j.get("finished") else None,
                                    "stages": [[st, round(ts - t0, 2)] for st, ts in j.get("stages") or []],
                                    "result_timing": (j.get("result") or {}).get("timing")
                                    if isinstance(j.get("result"), dict) else None})
        stop_gpu.set()
        if gpu:
            ai = [g for g in gpu if g["model"].startswith("qwen")]
            res["gpu"] = {"samples": len(ai), "min_share": min((g["share"] for g in ai), default=None),
                          "max_share": max((g["share"] for g in ai), default=None),
                          "models": sorted({g["model"] for g in ai}), "max_vram_mb": max((g["vram_mb"] for g in ai), default=None)}
        if pid and (ws / pid / "highlights.json").is_file():
            sys.path.insert(0, str(BACKEND))
            try:
                from sharkyclips.titles import locales
                wrong = locales.wrong_language
            except ImportError:  # an older version (a "before" run): BENCH_LANG_CHECK=<repo>/backend
                sys.path.insert(0, os.environ.get("BENCH_LANG_CHECK") or str(BACKEND))
                for m in [m for m in sys.modules if m.startswith("sharkyclips")]:
                    del sys.modules[m]
                from sharkyclips.titles import locales
                wrong = locales.wrong_language

            hl = json.loads((ws / pid / "highlights.json").read_text(encoding="utf-8"))
            want = args.lang_test or (hl.get("analysis") or {}).get("language")
            per = []
            for c in hl.get("candidates") or []:
                pub = c.get("publish") or {}
                texts = {"title": (pub.get("titles") or [""])[0], "hook": pub.get("hook_text") or "",
                         "cover": pub.get("cover_text") or "", "description": pub.get("description") or "",
                         "options": " | ".join(o.get("text", "") for o in pub.get("title_options") or [])}
                bad = [k for k, v in texts.items() if v and wrong(v, want)]
                bad_tags = [t for t in pub.get("tags") or [] if wrong(t, want)]
                per.append({"id": c["id"], "rank": c.get("rank"), "score": pub.get("viral_score"),
                            "language": pub.get("language"), "start": c.get("start"), "end": c.get("end"),
                            "title": texts["title"], "hook": texts["hook"], "wrong": bad, "wrong_tags": bad_tags,
                            "styles": pub.get("title_styles"), "rejected": len(((pub.get("title_checks") or {})
                                                                                .get("quality_rejected") or []))})
            res["analysis"] = {"language": (hl.get("analysis") or {}).get("language"), "want": want,
                               "model": (hl.get("analysis") or {}).get("model"), "clips": per}
            meta = json.loads((ws / pid / "meta.json").read_text(encoding="utf-8"))
            res["project_content_language"] = meta.get("content_language")
        if pid:
            tr = ws / pid / "transcript.json"
            if tr.is_file():
                t = json.loads(tr.read_text(encoding="utf-8"))
                res["transcript"] = {k: t.get(k) for k in ("model", "backend", "device", "compute_type", "elapsed", "language")}
    finally:
        try:
            req = urllib.request.Request(app + "/api/quit", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json", "X-ClipShift": "quit",
                                                  **_token(home)})
            urllib.request.urlopen(req, timeout=10).close()
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        out.close()
        res["server_log"] = str(log_path)
        res["root"] = str(root)
        Path(args.out).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        log(json.dumps(res["marks"]))
        if not args.keep and not args.home:
            safe_rmtree(root)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
