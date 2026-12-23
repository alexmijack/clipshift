"""Swipe to pick (1.2.90), end to end on the real app with a real browser and a fake YouTube.

    python backend/tests/e2e/swipe_check.py [--port 8197] [--keep] [--parts flow,layout] [--gif <dir>]

Builds the layout fixture project (frontend/scripts/layout-fixture.py: 18 clips, 6 rendered, some
already shared / planned) in a throwaway folder, gives every clip 3 title options, connects a channel
on a fake YouTube server (the real OAuth code), starts the real server (cli.py serve) and runs
frontend/scripts/swipe-check.mjs (drag, touch, keys, buttons, title options, undo in many steps,
leave + reload + resume, no render while swiping, the summary, Share through the normal share sheet,
then the layouts: themes, sizes, reduced motion, 12 languages).

Then, from here: every picked clip reached the fake YouTube exactly once (Upload history agrees), no
skipped clip was uploaded and none of their files was touched, the shared clips left the deck and the
skipped ones are still in it, marked. Any failure exits non-zero with the server log.
CI: the golden-path action runs it after the golden path (Windows, Microsoft Edge).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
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

OPTS = ["{t} 🔥", "BU AN İNANILMAZDI: {t}", "{t} (kimse beklemiyordu)"]


def log(msg: str) -> None:
    print(f"[swipe {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _hash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "-"


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8197)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--parts", default="flow,layout")
    ap.add_argument("--gif", default=None, help="save frames of the flow for the docs GIF here")
    ap.add_argument("--timeout", type=float, default=1500.0)
    args = ap.parse_args()
    sys.path.insert(0, str(REPO / "scripts"))
    import game_guard  # CLAUDE.md rule 5: never while a game runs

    if game_guard.check("the swipe-to-pick browser check") != 0:
        return 3
    from fake_youtube import FakeYouTube
    from safe_delete import safe_rmtree

    t0 = time.time()
    root = Path(tempfile.mkdtemp(prefix="sharkyclips-swipe-"))
    fx = root / "fx"
    r = subprocess.run([sys.executable, str(REPO / "frontend/scripts/layout-fixture.py"), str(fx)],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        return 2
    pid = r.stdout.strip().splitlines()[-1].strip()
    home = fx / "home"
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    # no Whisper at share time: the strict swear pass (a big model) and the bleep re-listen are tested
    # elsewhere; here they would load large-v3 on the GPU (CPU-only CI: many minutes)
    # the publish loop uploads like in the real app (clips made at share time need it); turbo: the governor
    # never pauses the test's own exports (a playing video in the test browser would)
    cfg.update(easy_swear_strict=False, transcribe_model="small", publish_auto=True, performance_mode="turbo")
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    pdir = Path(cfg["workspace_dir"]) / pid
    hl = json.loads((pdir / "highlights.json").read_text(encoding="utf-8"))
    for c in hl["candidates"]:  # 3 title options on every clip (the 1.2.89 title system's output)
        if float(c["end"]) - float(c["start"]) < 5:  # the fixture's short ones: YouTube refuses Shorts under 3 s
            c["start"] = min(float(c["start"]), 52.0)
            c["end"] = c["start"] + 6.0
            c["duration"] = 6.0
        base = ((c.get("publish") or {}).get("titles") or [c.get("text") or c["id"]])[0][:60]
        c.setdefault("publish", {})["title_options"] = [
            {"text": o.format(t=base), "style": s, **({"score": sc} if sc else {})}
            for o, s, sc in zip(OPTS, ("punchy", "safe", "story"), (0.8, None, 0.6))]
    (pdir / "highlights.json").write_text(json.dumps(hl, ensure_ascii=False), encoding="utf-8")

    fake = FakeYouTube()
    google = fake.start()
    env = {**env_for(home, google), "SHARKYCLIPS_LIVE_LOOP": "0", "SHARKYCLIPS_LOL_EVENTS": "0",
           "SHARKYCLIPS_NO_BLEEP_CHECK": "1", "SHARKYCLIPS_NO_CPU_CHECK": "1",
           "SHARKYCLIPS_SHARED_CLIENT": str(root / "none.json"),
           "SHARKYCLIPS_DOWNLOADS": str(fx / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(fx / "queue")}
    env.pop("SHARKYCLIPS_NO_GOVERNOR", None)  # it also stops the publish loop (web/publishing.py install)
    # with the governor on, the server also syncs the Windows Startup folder (startup.apply_ollama_autostart):
    # it must never touch the real one, so this server gets its own APPDATA inside the throwaway folder
    env["APPDATA"] = str(root / "appdata")
    (root / "appdata").mkdir()
    proc = None
    server_log = root / "server.log"
    ok = False
    try:
        rc = subprocess.run([sys.executable, str(HERE / "golden_path.py"), "--connect"], env=env, cwd=str(BACKEND),
                            capture_output=True, text=True, encoding="utf-8", timeout=120)
        if rc.returncode != 0:
            raise RuntimeError(f"connecting the fake channel failed:\n{rc.stdout}\n{rc.stderr}")
        out = open(server_log, "w", encoding="utf-8")  # noqa: SIM115 - closed when the process ends
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(args.port)],
                                env=env, cwd=str(BACKEND), stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        app = f"http://127.0.0.1:{args.port}"
        wait_for("server up", lambda: get(app, "/api/app").get("version"), 120, 0.5)
        log(f"server {proc.pid} up at {app}, project {pid}")

        def history_rows() -> list[dict]:
            h = get(app, "/api/history?platform=youtube")
            return h["rows"] if isinstance(h, dict) else h

        hist_before = {x["key"] for x in history_rows()}  # the fixture's own (older) history
        clips_before = json.loads((pdir / "clips.json").read_text(encoding="utf-8")).get("clips", {})
        files_before = {cid: _hash(pdir / "clips" / c["file"]) for cid, c in clips_before.items() if c.get("file")}
        def browser(part: str) -> str:
            node_env = {**os.environ, "SWIPE_PARTS": part, **({"SWIPE_GIF": args.gif} if args.gif else {})}
            node = subprocess.run(["node", str(REPO / "frontend/scripts/swipe-check.mjs"), app, pid, str(root / "shots")],
                                  cwd=str(REPO / "frontend"), capture_output=True, text=True, encoding="utf-8",
                                  timeout=max(60.0, args.timeout - (time.time() - t0)), env=node_env)
            print(node.stdout[-12000:], flush=True)
            if node.returncode != 0:
                print(node.stderr[-4000:], flush=True)
                raise RuntimeError(f"the browser check ({part}) failed (see above)")
            return node.stdout

        if "flow" in args.parts:
            out = browser("flow")
            line = next(x for x in out.splitlines() if x.startswith("SWIPE_RESULT="))
            res = json.loads(line.split("=", 1)[1])
            picked, skipped = res["picked"], res["skipped"]
            log(f"picked {picked}, skipped {skipped}")

            def arrived():
                board = get(app, f"/api/share/{pid}")
                kinds = {c["id"]: c["status"]["kind"] for c in board["clips"]}
                bad = {c: kinds.get(c) for c in picked if kinds.get(c) == "failed"}
                if bad:
                    fails = [c["status"]["failed"] for c in board["clips"] if c["id"] in bad]
                    raise AssertionError(f"sharing failed: {fails}")
                return all(kinds.get(c) == "shared" for c in picked) and len(fake.videos) >= len(picked)

            wait_for("every picked clip on the fake YouTube", arrived, max(60.0, args.timeout - (time.time() - t0)), 3)
            time.sleep(8)  # anything extra (a second upload) would show up now
            assert len(fake.videos) == len(picked), f"{len(fake.videos)} uploads for {len(picked)} picked clips"
            mine = sorted(x["clip_id"] for x in history_rows() if x["key"] not in hist_before)
            assert mine == sorted(picked), f"upload history {mine} != picked {sorted(picked)}"
            log(f"{len(picked)} picked clips on the fake YouTube, each once; Upload history agrees")
            d = get(app, f"/api/deck/{pid}")
            ids = {c["id"]: c["decision"] for c in d["cards"]}
            assert not set(picked) & set(ids), "a shared clip is still in the deck"
            assert all(ids.get(c) == "skip" for c in skipped), "a skipped clip lost its mark or left the deck"
            clips_after = json.loads((pdir / "clips.json").read_text(encoding="utf-8")).get("clips", {})
            for cid in skipped:
                if cid in files_before:
                    assert _hash(pdir / "clips" / clips_before[cid]["file"]) == files_before[cid], f"{cid}'s video changed"
                    assert cid in clips_after, f"{cid} lost its video"
            assert not (Path(cfg["workspace_dir"]) / "_trash" / pid).exists(), "something went to the trash"
            log("skipped clips: not uploaded, still in the deck, their files untouched")
        if "layout" in args.parts:  # after the flow's checks: it resets the deck for every view
            browser("layout")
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
        fake.stop()
        if not ok:
            try:
                print("----- server log (tail) -----\n" + server_log.read_text(encoding="utf-8", errors="replace")[-8000:])
            except OSError:
                pass
            dest = os.environ.get("GOLDEN_ARTIFACTS")
            if dest:
                import shutil

                if (root / "shots").is_dir():
                    shutil.copytree(root / "shots", Path(dest) / "swipe-shots", dirs_exist_ok=True)
                shutil.copy(server_log, Path(dest) / "swipe-server.log")
        if not args.keep:
            safe_rmtree(root)
        else:
            log(f"kept {root}")


if __name__ == "__main__":
    sys.exit(main())
