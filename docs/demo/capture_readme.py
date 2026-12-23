"""Retake the README / website media from the real app (Phase 5, 1.2.104).

    .venv/Scripts/python docs/demo/capture_readme.py [--out docs/readme] [--site] [--hero] [--keep] [--timeout 1800]

1. checks that no game runs (scripts/game_guard.py, CLAUDE.md rule 5),
2. makes the synthetic demo stream (docs/demo/make_demo.py: drawn game, computer voice, generated chat),
3. starts ClipShift (cli.py serve) on a FRESH throwaway settings folder with a fake YouTube channel
   (backend/tests/fake_youtube.py): nothing personal, no real account, nothing is really posted,
4. drops the video like a user, waits for the clips (real Whisper, local AI, renders), and lets
   docs/capture.mjs take the stills and record "drop -> clips -> Share",
5. starts a second server on the layout fixture (frontend/scripts/layout-fixture.py: a LoL match with
   events) for the match-timeline still,
6. writes <out>/demo.gif (+ quick-pick / score / timeline / share .webp) and with --site the website shots.

Hard limit: --timeout seconds for everything (default 30 minutes). Only processes it started itself are
stopped (by PID), and only its own temp folder is removed (backend/tests/safe_delete.py).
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
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND / "tests"))
sys.path.insert(0, str(BACKEND / "tests" / "e2e"))
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(REPO / "scripts"))
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(msg: str) -> None:
    print(f"[capture {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def get(app: str, path: str):
    with urllib.request.urlopen(app + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def wait(what: str, fn, timeout: float, every: float = 3.0):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = fn()
            if last:
                return last
        except (OSError, ValueError) as exc:
            last = exc
        time.sleep(every)
    raise TimeoutError(f"{what}: not reached in {timeout:.0f} s (last: {str(last)[:300]})")


def base_env(home: Path) -> dict:
    return {**os.environ, "SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1",
            "SHARKYCLIPS_DOWNLOADS": str(home / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(home / "queue"),
            "SHARKYCLIPS_NO_BROWSER": "1", "SHARKYCLIPS_NO_KEYCHAIN": "1", "SHARKYCLIPS_SUPERVISED": "1",
            "SHARKYCLIPS_NO_GOVERNOR": "1", "SHARKYCLIPS_LOL_EVENTS": "0", "SHARKYCLIPS_LOL_DEFAULT_PORT": "0",
            "SHARKYCLIPS_STUCK_GAMES": "0", "SHARKYCLIPS_YTDLP_AUTOUPDATE": "0", "SHARKYCLIPS_VOD_COOKIES": "none",
            "SHARKYCLIPS_VOD_CAPTURE": "0", "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}


def serve(env: dict, port: int, logf: Path) -> subprocess.Popen:
    out = open(logf, "w", encoding="utf-8")  # noqa: SIM115 - lives as long as the server
    proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(port)],
                            env=env, cwd=str(BACKEND), stdout=out, stderr=subprocess.STDOUT, creationflags=FLAGS)
    log(f"server PID {proc.pid} on port {port}")
    wait("server up", lambda: get(f"http://127.0.0.1:{port}", "/api/app").get("version"), 120, 0.5)
    return proc


def stop(proc: subprocess.Popen | None) -> None:
    """Stop a server this script started, by its own PID (CLAUDE.md rule 6)."""
    if proc is None or proc.poll() is not None:
        return
    log(f"stopping server PID {proc.pid}")
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=FLAGS) \
        if os.name == "nt" else proc.terminate()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()


def node(*args: str, timeout: float) -> dict:
    r = subprocess.run(["node", str(REPO / "docs/capture.mjs"), *args], cwd=str(REPO), capture_output=True,
                       text=True, encoding="utf-8", timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"capture.mjs {args[0]} failed:\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    lines = [ln for ln in r.stdout.strip().splitlines() if ln.startswith("{")]
    return json.loads(lines[-1]) if lines else {}


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True, creationflags=FLAGS)


def webp(src: Path, dst: Path, width: int | None = None) -> None:
    vf = ["-vf", f"scale={width}:-1:flags=lanczos"] if width else []
    ff("-i", str(src), *vf, "-c:v", "libwebp", "-quality", "86", "-compression_level", "6", str(dst))


def make_gif(stage: Path, a_lead: float, b_lead: float, dst: Path) -> None:
    """drop (A) + clips -> Share (B) -> one small looping GIF (palette per run, 10 fps, 820 px)."""
    ff("-ss", f"{a_lead:.2f}", "-i", str(stage / "a-drop.webm"), "-ss", f"{b_lead:.2f}", "-i", str(stage / "b-share.webm"),
       "-filter_complex", "[0:v]fps=10,setpts=PTS-STARTPTS[a];[1:v]fps=10,setpts=PTS-STARTPTS[b];[a][b]concat=n=2:v=1[v]",
       "-map", "[v]", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(stage / "demo.mp4"))
    vf = "scale=820:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=96:stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
    ff("-i", str(stage / "demo.mp4"), "-vf", vf, "-loop", "0", str(dst))


def make_hero(stage: Path, a_lead: float, b_lead: float) -> None:
    """The website's hero video (docs/site/img/demo.mp4, 31 s, captions demo-<lang>.vtt keep their times):
    0-7.5 s the drop + progress (new), 7.5-25 s the old stream-next-to-clip part (no app screens in it),
    25-31 s ticks -> Share (new, the last 6 s of the share recording)."""
    site = REPO / "docs/site/img"
    old = stage / "hero-old.mp4"
    shutil.copyfile(site / "demo.mp4", old)
    b_len = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  str(stage / "b-share.webm")], capture_output=True, text=True, check=True).stdout.strip() or 0)
    fit = "fps=30,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x0A1020,setsar=1,format=yuv420p"
    ff("-ss", f"{a_lead:.2f}", "-t", "7.5", "-i", str(stage / "a-drop.webm"),
       "-ss", "7.5", "-t", "17.5", "-i", str(old),
       "-ss", f"{max(b_lead, b_len - 6.0):.2f}", "-t", "6", "-i", str(stage / "b-share.webm"),
       "-filter_complex", f"[0:v]{fit},tpad=stop_mode=clone:stop_duration=8,trim=0:7.5,setpts=PTS-STARTPTS[a];"
       f"[1:v]{fit},setpts=PTS-STARTPTS[m];[2:v]{fit},tpad=stop_mode=clone:stop_duration=6,trim=0:6,setpts=PTS-STARTPTS[c];"
       "[a][m][c]concat=n=3:v=1[v]",
       "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "30", "-movflags", "+faststart", str(site / "demo.mp4"))
    ff("-ss", "4", "-i", str(site / "demo.mp4"), "-frames:v", "1", "-c:v", "libwebp", "-quality", "78", str(site / "demo-poster.webp"))


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "docs/readme"))
    ap.add_argument("--site", action="store_true", help="also write the website shots (docs/site/img/shots via build.py --shots)")
    ap.add_argument("--port", type=int, default=8131)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--hero", action="store_true", help="also remake the website's hero video (docs/site/img/demo.mp4)")
    ap.add_argument("--timeout", type=float, default=1800.0)
    args = ap.parse_args()

    import game_guard

    if game_guard.check("the README capture (Whisper + AI + renders)") != 0:
        return 3
    from fake_youtube import FakeYouTube
    from safe_delete import safe_rmtree

    t0 = time.time()
    left = lambda: max(30.0, args.timeout - (time.time() - t0))  # noqa: E731
    root = Path(tempfile.mkdtemp(prefix="sharkyclips-capture-"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stage = root / "stage"
    home, ws = root / "home", root / "workspace"
    for d in (home, ws, stage, root / "in"):
        d.mkdir(parents=True)
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    (home / "config.json").write_text(json.dumps({
        "workspace_dir": str(ws), "onboarding_done": True, "ui_mode": "easy", "ui_language": "en",
        "content_language": "en", "seen_version": version, "updates_seen": [version], "easy_tour_done": True,
        "performance_mode": "turbo"}), encoding="utf-8")
    fake = FakeYouTube()
    fake.channel_names = ["Neon Drift"]  # the demo channel (no "Fake Channel" in a README shot)
    google = fake.start()
    env = {**base_env(home), "SHARKYCLIPS_YT_ENDPOINT": google}
    procs: list[subprocess.Popen] = []
    ok = False
    try:
        log("making the synthetic demo stream")
        subprocess.run([sys.executable, str(REPO / "docs/demo/make_demo.py"), str(root / "in")], check=True, timeout=600,
                       creationflags=FLAGS)
        video = next((root / "in").glob("*.mp4"))
        r = subprocess.run([sys.executable, str(BACKEND / "tests/e2e/golden_path.py"), "--connect"], env=env, cwd=str(BACKEND),
                           capture_output=True, text=True, encoding="utf-8", timeout=120, creationflags=FLAGS)
        if r.returncode != 0:
            raise RuntimeError(f"connecting the fake channel failed:\n{r.stdout}\n{r.stderr}")
        procs.append(serve(env, args.port, root / "server.log"))
        app = f"http://127.0.0.1:{args.port}"

        a = node("drop", app, str(video), str(stage), timeout=300)
        pid = a["project_id"]
        log(f"dropped -> project {pid}; waiting for the clips")

        def ready():
            v = get(app, f"/api/easy/projects/{pid}")
            if v.get("state") == "error":
                raise RuntimeError(f"a step failed: {v.get('error')}")
            active = any(s.get("status") == "active" for s in v.get("steps") or [])
            busy = [j for j in get(app, "/api/jobs") if j["status"] in ("queued", "running")]
            done = [c for c in v.get("clips") or [] if c["render"]["has_video"]]
            return v.get("state") == "ready" and not active and not busy and len(done) >= 2

        wait("clips ready", ready, left() - 240, 5)
        log(f"clips ready after {time.time() - t0:.0f} s")
        b = node("shots", app, pid, str(stage), timeout=300)
        make_gif(stage, a.get("lead", 0) + 0.3, b.get("lead", 0), out / "demo.gif")
        if args.hero:
            make_hero(stage, a.get("lead", 0) + 0.3, b.get("lead", 0))
        for name, width in (("quick-pick", 1280), ("score", None), ("share", 1280)):
            webp(stage / f"{name}.png", out / f"{name}.webp", width)
        stop(procs.pop())

        # the match timeline: the layout fixture has a LoL match with events matched to its video
        fx = root / "fixture"
        r = subprocess.run([sys.executable, str(REPO / "frontend/scripts/layout-fixture.py"), str(fx)], check=True,
                           capture_output=True, text=True, encoding="utf-8", timeout=600, creationflags=FLAGS)
        fx_pid = r.stdout.strip().splitlines()[-1].strip()
        procs.append(serve(base_env(fx / "home"), args.port + 1, root / "server-fixture.log"))
        node("timeline", f"http://127.0.0.1:{args.port + 1}", fx_pid, str(stage), timeout=300)
        webp(stage / "timeline.png", out / "timeline.webp")
        if args.site:
            shots = root / "site-shots"
            shots.mkdir()
            shutil.copyfile(stage / "home.png", shots / "easy-home.png")
            shutil.copyfile(stage / "board.png", shots / "easy-project.png")
            shutil.copyfile(stage / "share.png", shots / "share.png")
            shutil.copyfile(stage / "quick-pick.png", shots / "quick-pick.png")
            shutil.copyfile(stage / "timeline.png", shots / "timeline.png")
            subprocess.run([sys.executable, str(REPO / "docs/sitegen/build.py"), "--shots", str(shots)], check=True,
                           timeout=600, creationflags=FLAGS)
        for f in sorted(out.iterdir()):
            log(f"{f.name}: {f.stat().st_size // 1024} KB")
        ok = True
        return 0
    finally:
        for p in procs:
            stop(p)
        fake.stop()
        if args.keep or not ok:
            log(f"kept the throwaway folder: {root}")
        else:
            safe_rmtree(root)


if __name__ == "__main__":
    sys.exit(main())
