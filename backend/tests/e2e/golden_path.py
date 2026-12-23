"""Golden path (1.2.80, docs/core-flow-fix.md): the app's main job, end to end, on the real app.

    python backend/tests/e2e/golden_path.py [--port 8191] [--model base] [--timeout 1500]

Starts the real ClipShift server (cli.py serve) on a throwaway settings folder whose job list
already holds a finished job (as every real install's does: that is what broke the Easy drop in
1.2.16-1.2.79), a fake YouTube server with a connected channel, and then drives a real browser
(frontend/scripts/golden-path.mjs):

  drop the sample video (Turkish letters + spaces in its name) on Easy mode's drop zone
  -> the project page opens at once and shows progress
  -> transcription (real Whisper) -> highlights -> titles -> rendered 9:16 clips with bleep checks
  -> the clips are on the page
  -> one clip is lengthened on its timeline (1.2.82) and made again
  -> (1.2.102) the best clips come ticked, one is unticked, Share -> confirm line -> the ticked ones go to
     (fake) YouTube in one go, each once; the unticked one stays back
  -> that clip is shared to (fake) YouTube through the share sheet's API and arrives there
  -> (1.2.85) a manual clip: "Manual clip" -> keys pick the range -> Preview -> AI (off here: empty
     fields) -> texts typed -> share sheet
  -> (1.2.116) that clip with one press of "Share everywhere": (fake) YouTube, Instagram and Facebook by themselves,
     Facebook's first no stops nobody, TikTok (not connected) gets text + file + upload page together, never an
     empty tab; pressed again nothing goes out twice -> Upload history.
  -> (1.2.109) the long video: made, a part taken out, undo, ticked, Share -> (fake) YouTube as a normal video.
  -> (1.2.117) a video from 10 photos, clicks only (slideshow_check.py): watched, changed, shared everywhere.

Every step has a time limit; any failure exits non-zero with the server log. CI job "Golden path"
(windows-latest) runs it on every push and the release workflow waits for it.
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

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND / "tests"))
sys.path.insert(0, str(BACKEND))

SAMPLE = BACKEND / "sharkyclips" / "assets" / "sample" / "sharkyclips-sample.mp4"
DROP_NAME = "Yayın testi ğüşİ çö.mp4"
PIPE_FAIL = 2


def log(msg: str) -> None:
    print(f"[golden {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def env_for(home: Path, google: str, meta: str = "") -> dict:
    """`meta` = the fake Instagram / Facebook (only the golden path connects them)."""
    if meta:
        (home / "official_apps.json").write_text(json.dumps({"reels": {"app_id": "sc-official-ig", "app_secret": "sc-official-igs"}}),
                                                 encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("SHARKYCLIPS_OFFICIAL")}  # owner mode needs no switch
    fake = {"SHARKYCLIPS_TIKTOK_ENDPOINT": meta, "SHARKYCLIPS_IG_ENDPOINT": meta, "SHARKYCLIPS_FB_ENDPOINT": meta,
            "SHARKYCLIPS_OFFICIAL_RELAY": f"{meta}/relay/instagram"} if meta else {}
    return {**env, **fake, "SHARKYCLIPS_HELP_LOG": str(home / "helped.jsonl"),
            "SHARKYCLIPS_ASSIST_DEFAULT": "semi",  # never the real TikTok / Instagram page in this computer's browser
            "SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1",
            "SHARKYCLIPS_PHONE_LINK_IP": "127.0.0.1",  # the phone of the check is on this computer
            "SHARKYCLIPS_DOWNLOADS": str(home / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(home / "queue"),
            "SHARKYCLIPS_YT_ENDPOINT": google, "SHARKYCLIPS_NO_BROWSER": "1", "SHARKYCLIPS_NO_KEYCHAIN": "1",
            "SHARKYCLIPS_NO_GOVERNOR": "1", "SHARKYCLIPS_SUPERVISED": "1", "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            "SHARKYCLIPS_YTDLP_AUTOUPDATE": "0", "SHARKYCLIPS_VOD_COOKIES": "none", "SHARKYCLIPS_VOD_CAPTURE": "0",  # 1.2.95
            # 1.2.124: same owner (Pro) tier as conftest: the golden path renders more than the Free 1 video/day.
            "SHARKYCLIPS_TESTING": "1", "CLIPSHIFT_MACHINE_ID": "31444335-3431-4D35-5153-534D34314435"}


def connect_channel() -> None:
    """Child process (--connect): the real OAuth code against the fake server, on this home."""
    from sharkyclips import youtube

    import requests

    youtube.set_client({"installed": {"client_id": "1.apps.googleusercontent.com", "client_secret": "s"}})
    url = youtube.auth_url("http://127.0.0.1:8123/")
    loc = requests.get(url, allow_redirects=False, timeout=10).headers["Location"]
    q = dict(__import__("urllib.parse").parse.parse_qsl(loc.split("?", 1)[1]))
    st = youtube.finish_auth(q["code"], q["state"])
    assert st["connected"], st
    print("connected", st["channel"]["title"], flush=True)
    if not os.environ.get("SHARKYCLIPS_OFFICIAL_RELAY"):
        return
    from sharkyclips import platforms as PF

    state = dict(__import__("urllib.parse").parse.parse_qsl(PF.official_start("reels", 8123).split("?", 1)[1]))["state"]
    PF.ig_finish("GOLDEN", state, require_state=True)
    assert PF.mode("reels") == PF.mode("facebook") == "api", (PF.simple("reels"), PF.simple("facebook"))
    print("connected", PF.simple("reels")["account"], "and", PF.simple("facebook")["account"], flush=True)


def get(app: str, path: str, token: str | None = None, body: dict | None = None, method: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(app + path, data=data, method=method or ("POST" if data else "GET"))
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-ClipShift-Token", token)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_for(what: str, fn, timeout: float, every: float = 2.0):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = fn()
            if last:
                return last
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last = exc
        time.sleep(every)
    raise TimeoutError(f"{what}: not reached in {timeout:.0f} s (last: {str(last)[:300]}; seen: {json.dumps({k: v for k, v in SEEN.items() if k != 'publish'})[:4000]})")


SEEN: dict = {}  # what a step saw last (its card), told when it times out


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # titles carry emoji: a cp1252 / cp1254 console must not fail the run
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8191)
    ap.add_argument("--model", default=os.environ.get("GOLDEN_MODEL", "small"),
                    help="Whisper size (one of the app's choices; CI: small on the CPU)")
    ap.add_argument("--timeout", type=float, default=float(os.environ.get("GOLDEN_TIMEOUT", "1900")),
                    help="the whole run, seconds (hard limit)")
    ap.add_argument("--connect", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folder")
    args = ap.parse_args()
    if args.connect:
        connect_channel()
        return 0
    sys.path.insert(0, str(REPO / "scripts"))
    import game_guard  # 1.2.90: Whisper + renders never start while a game runs (CLAUDE.md rule 5)

    if game_guard.check("the golden path (Whisper + renders)") != 0:
        return 3

    from fake_platforms import FakePlatforms
    from fake_youtube import FakeYouTube
    from safe_delete import safe_rmtree

    t0 = time.time()
    budget = lambda: max(10.0, args.timeout - (time.time() - t0))  # noqa: E731
    root = Path(tempfile.mkdtemp(prefix="sharkyclips-golden-"))
    home, ws, shots = root / "home", root / "workspace", root / "shots"
    for d in (home, ws, shots, root / "in"):
        d.mkdir(parents=True)
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    (home / "config.json").write_text(json.dumps({
        "workspace_dir": str(ws), "onboarding_done": True, "llm_enabled": False, "ui_mode": "easy",
        "ui_language": "en", "ui_big": os.environ.get("GOLDEN_BIG") == "1", "seen_version": version, "updates_seen": [version], "easy_tour_done": True,
        "transcribe_model": args.model, "performance_mode": "balanced", "platform_modes": {"tiktok": "semi"},
        # the extra "strict" swear pass (a second, bigger Whisper) takes many minutes on a CPU-only CI
        # runner; the normal bleep check at render time still runs and is checked below
        "easy_swear_strict": os.environ.get("GOLDEN_STRICT_SWEARS", "1") != "0"}), encoding="utf-8")
    # an old finished job in the history: the condition that made Easy forget every drop until 1.2.79
    (ws / "_queue.json").write_text(json.dumps({"version": 1, "paused": False, "jobs": [{
        "id": "j1", "kind": "render", "lane": "gpu", "project_id": "old-project", "params": {}, "status": "done",
        "stage": "rendering", "progress": 1.0, "created": time.time() - 7200, "started": time.time() - 7200,
        "finished": time.time() - 7100, "persist": True}]}), encoding="utf-8")
    video = root / "in" / DROP_NAME
    shutil.copyfile(SAMPLE, video)

    fake = FakeYouTube()
    google = fake.start()
    meta = FakePlatforms()
    meta.state.update(fb_pages="pages", fb_page_post=True, fb_codes={"GOLDEN": True}, fb_fail_post=1)
    env = env_for(home, google, meta.url)
    proc = None
    server_log = root / "server.log"
    ok = False
    try:
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--connect"], env=env, cwd=str(BACKEND),
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"connecting the fake channel failed:\n{r.stdout}\n{r.stderr}")
        log(r.stdout.strip())

        out = open(server_log, "w", encoding="utf-8")  # noqa: SIM115 - closed in finally via the process end
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(args.port)],
                                env=env, cwd=str(BACKEND), stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        app = f"http://127.0.0.1:{args.port}"
        wait_for("server up", lambda: get(app, "/api/app").get("version"), 120, 0.5)
        log(f"server {proc.pid} up at {app} (version {version}, Whisper {args.model})")
        html = urllib.request.urlopen(app + "/", timeout=10).read().decode("utf-8")
        token = html.split('name="sharkyclips-token" content="', 1)[1].split('"', 1)[0]

        # 1-3: the browser part (drop -> project page with progress -> clips on the page)
        node = subprocess.run(["node", str(REPO / "frontend/scripts/golden-path.mjs"), app, str(video), str(shots),
                               str(int(budget() - 120))], cwd=str(REPO / "frontend"), capture_output=True, text=True,
                              encoding="utf-8", timeout=budget())
        print(node.stdout[-6000:], flush=True)
        if node.returncode != 0:
            print(node.stderr[-3000:], flush=True)
            raise RuntimeError("browser part failed (see above)")
        result = json.loads(node.stdout.strip().splitlines()[-1])
        pid = result["project_id"]

        # 4: what the page showed is really there
        view = get(app, f"/api/easy/projects/{pid}")
        ready = [c for c in view["clips"] if c["render"]["has_video"]]
        assert ready, "no rendered clip"
        assert all((c.get("publish") or {}).get("title") or c.get("title") for c in ready), "a clip has no title"
        checked = [c for c in ready if c["render"].get("bleeps") is not None]
        assert checked, "no clip went through the bleep check"
        audible = [c["id"] for c in checked if (c["render"]["bleeps"] or {}).get("audible")]
        assert not audible, f"swears still audible in {audible}"
        log(f"{len(ready)} clips rendered with titles, {len(checked)} bleep-checked, none audible")

        # 4b (1.2.82): the clip lengthened on the timeline was made again with its new end
        ed = result.get("edited") or {}
        assert ed.get("id") and ed["end"] > ed["before"] + 1, f"the timeline edit did not stick: {ed}"
        clip = next(c for c in view["clips"] if c["id"] == ed["id"])
        assert abs(clip["end"] - ed["end"]) < 0.05 and clip["render"]["has_video"], clip
        log(f"edited {ed['id']}: end {ed['before']:.2f} -> {ed['end']:.2f} s, rendered again")

        # 5: share the edited clip to (fake) YouTube, the share sheet's own call. This server runs without the
        # publish loop (SHARKYCLIPS_NO_GOVERNOR also stops it), so Share uploads at once only when the clip is
        # ready: wait until the work started by the manual clip (its swear check re-makes the clips on a PC
        # with a GPU) has ended, as a user waits for "ready" before sharing
        def idle():
            return not [j for j in get(app, "/api/jobs") if j["status"] in ("queued", "running")]

        # 4c (1.2.102): the ticked clips went up from the page in one go, each once; the unticked one did not
        page_shared = result.get("page_shared") or []
        assert page_shared and result.get("unticked") == ed["id"], result
        titles0 = [(v.get("snippet") or {}).get("title") for v in fake.videos.values()]
        assert len(fake.videos) == len(page_shared), f"{len(fake.videos)} uploads for {len(page_shared)} ticked clips: {titles0}"
        log(f"shared from the page in one go: {page_shared} ({len(fake.videos)} uploads); {ed['id']} stayed back")
        n_before = len(fake.videos)

        wait_for("all jobs done before sharing", idle, min(600, budget()), 2)
        cid = ed["id"]
        SEEN["publish"] = get(app, f"/api/share/{pid}/publish", token, {"clips": [cid], "platforms": ["youtube"], "undo_s": 0})

        def shared():
            board = get(app, f"/api/share/{pid}")
            card = next(c for c in board["clips"] if c["id"] == cid)
            SEEN.update(card={k: card.get(k) for k in ("id", "status", "posts")}, batch=board.get("batch"),
                        jobs=[(j["kind"], j["status"], j.get("stage")) for j in get(app, "/api/jobs")][-8:])
            kind = (card.get("status") or {}).get("kind")
            if kind == "failed":
                raise AssertionError(f"upload failed: {json.dumps(card)[:600]}")
            return card if kind == "shared" and len(fake.videos) > n_before else None

        wait_for("clip on YouTube", shared, min(300, budget()), 2)
        v = list(fake.videos.values())[-1]
        log(f"uploaded to fake YouTube: {(v.get('snippet') or {}).get('title')!r} ({(v.get('status') or {}).get('privacyStatus')})")

        # 6 (1.2.85): the manual clip cut in the browser goes to (fake) YouTube with its typed title, once,
        # and is in Upload history
        mc = result.get("manual") or {}
        assert mc.get("id"), f"no manual clip: {result}"
        node = subprocess.run(["node", str(REPO / "frontend/scripts/share-everywhere-check.mjs"), app, pid, mc["id"],
                               str(shots), str(int(min(400, budget() - 30)))], cwd=str(REPO / "frontend"),
                              capture_output=True, text=True, encoding="utf-8", timeout=budget())
        print(node.stdout[-3000:], flush=True)
        if node.returncode != 0:
            print(node.stderr[-3000:], flush=True)
            raise RuntimeError("Share everywhere failed (see above)")
        try:  # pressed again: refused or nothing left to send, never a second post
            get(app, f"/api/share/{pid}/publish", token, {"clips": [mc["id"]], "platforms": [], "everywhere": True, "undo_s": 0})
        except urllib.error.HTTPError:
            pass

        def manual_out():
            board = get(app, f"/api/share/{pid}")
            card = next(c for c in board["clips"] if c["id"] == mc["id"])
            SEEN.update(card={k: card.get(k) for k in ("id", "title", "status", "posts", "video")})
            kind = (card.get("status") or {}).get("kind")
            if kind == "failed":
                raise AssertionError(f"manual upload failed: {json.dumps(card)[:600]}")
            titles = [(v.get("snippet") or {}).get("title") for v in fake.videos.values()]
            return card if kind == "shared" and mc["title"] in titles else None

        wait_for("manual clip on YouTube", manual_out, min(300, budget()), 2)
        titles = [(v.get("snippet") or {}).get("title") for v in fake.videos.values()]
        assert titles.count(mc["title"]) == 1, f"the manual clip went up {titles.count(mc['title'])} times"
        hist = get(app, "/api/history?platform=youtube")
        assert any(r.get("clip_id") == mc["id"] and r.get("project_id") == pid for r in hist["rows"]), hist["rows"][:3]
        st = meta.state
        assert len(st["ig_posts"]) == 1 and len(st["fb_posts"]) == 1, (st["ig_posts"], st["fb_posts"])
        form = next(u["form"] for u in st["ig_uploads"].values() if u.get("published"))
        assert mc["title"] in form["caption"] and "thumb_offset" in form, form["caption"]
        assert mc["title"] in st["fb_posts"][0]["description"], st["fb_posts"]
        helped = [json.loads(x) for x in (home / "helped.jsonl").read_text(encoding="utf-8").splitlines()]
        # once by itself, once more after the check let the filled-in page give up
        assert len(helped) == 2 and helped[0] == helped[1] and helped[0]["file_there"] and mc["title"] in helped[0]["text"], helped
        assert helped[0]["page"] == "https://www.tiktok.com/tiktokstudio/upload", helped
        log("Share everywhere: YouTube, Instagram, Facebook once each, TikTok with text + file + page")
        log(f"manual clip {mc['id']} on fake YouTube as {mc['title']!r} and in Upload history")

        # 7 (1.2.109): the long video: made, a part taken out and put back, ticked alone, shared with one click; it
        # arrives as a normal video with a release time, once
        wait_for("all jobs done before the long video", idle, min(600, budget()), 2)
        n_before = len(fake.videos)
        node = subprocess.run(["node", str(REPO / "frontend/scripts/long-video-check.mjs"), app, pid, str(shots),
                               str(int(min(600, budget() - 30)))], cwd=str(REPO / "frontend"), capture_output=True,
                              text=True, encoding="utf-8", timeout=budget())
        print(node.stdout[-3000:], flush=True)
        if node.returncode != 0:
            print(node.stderr[-3000:], flush=True)
            raise RuntimeError("the long video part failed (see above)")
        lv = json.loads(node.stdout.strip().splitlines()[-1])
        assert len(fake.videos) == n_before + 1, f"{len(fake.videos) - n_before} uploads for one long video"
        vid, v = list(fake.videos.items())[-1]
        assert v["snippet"]["title"] == lv["title"] and v["status"].get("publishAt"), v
        assert "#shorts" not in (v["snippet"]["title"] + v["snippet"].get("description", "")).lower(), v["snippet"]
        assert vid in fake.thumbnails, "the long video has no cover"
        log(f"long video on fake YouTube: {lv['title']!r}, {lv['duration']:.1f} s, public {v['status']['publishAt']}")

        # 8 (1.2.117): a video from photos, only with clicks: 10 photos = 20 s, a broken one left out, order, undo, the
        # limit, closed and opened again, three kinds of music, shared everywhere once (nothing of it goes out twice)
        wait_for("all jobs done before the photos", idle, min(300, budget()), 2)
        import slideshow_check

        slideshow_check.run(app, ws, home, fake, meta, root / "photos", shots / "slideshow", min(400, budget() - 30))

        # no step failed anywhere along the way
        jobs = get(app, "/api/jobs")
        failed = [f"{j['kind']} {j['id']}: {(j.get('error') or {}).get('message')}" for j in jobs if j["status"] == "error"
                  # step 6 makes Facebook refuse once on purpose (the others must go on)
                  and "action attempted has been deemed abusive" not in str((j.get("error") or {}).get("message"))]
        assert not failed, f"failed jobs: {failed}"
        text = server_log.read_text(encoding="utf-8", errors="replace")
        for line in ("Import: received", "Import: job", "ready (", "Job done: transcribe", "Job done: highlights"):
            assert line in text, f"missing log line {line!r}"
        assert "WinError 10054" not in text, "connection-reset noise is back in the log"
        ok = True
        log(f"PASS in {time.time() - t0:.0f} s")
        return 0
    except Exception as exc:  # noqa: BLE001
        log(f"FAIL: {exc}")
        return PIPE_FAIL
    finally:
        if proc is not None:
            if proc.poll() is None:  # our own server, by its PID
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                else:
                    proc.kill()
            proc.wait(timeout=30)
        fake.stop()
        meta.close()
        if not ok:
            try:
                print("----- server log (tail) -----\n" + server_log.read_text(encoding="utf-8", errors="replace")[-8000:])
            except OSError:
                pass
            dest = os.environ.get("GOLDEN_ARTIFACTS")
            if dest:
                shutil.copytree(shots, Path(dest) / "shots", dirs_exist_ok=True)
                shutil.copy(server_log, Path(dest) / "server.log")
        if not args.keep:
            safe_rmtree(root)
        else:
            log(f"kept {root}")


if __name__ == "__main__":
    sys.exit(main())
