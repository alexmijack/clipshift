"""Your own free key (1.2.119), end to end: frontend/scripts/own-keys-check.mjs on a real server, with Zernio and Upload-Post
played by fake_services.py. Nothing leaves this computer.

    python backend/tests/e2e/own_keys_check.py [--port 8195] [--lang tr] [--shots folder] [--keep]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import golden_path as G  # noqa: E402


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8195)
    ap.add_argument("--lang", default="en")
    ap.add_argument("--shots", default=None)
    ap.add_argument("--keep", action="store_true", help="leave the server running (look at it by hand), until Enter")
    ap.add_argument("--timeout", type=float, default=600.0)
    args = ap.parse_args()
    sys.path.insert(0, str(G.REPO / "scripts"))
    import game_guard  # CLAUDE.md rule 5: never while a game runs

    if game_guard.check("the own key check (short renders)") != 0:
        return 3
    from fake_services import UKEY, ZKEY, FakeServices
    from safe_delete import safe_rmtree

    root = Path(tempfile.mkdtemp(prefix="sharkyclips-ownkeys-"))
    fx, shots = root / "fx", Path(args.shots) if args.shots else root / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, str(G.REPO / "frontend/scripts/layout-fixture.py"), str(fx)],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        return 2
    home = fx / "home"
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    cfg.update(easy_swear_strict=False, performance_mode="turbo", ui_language=args.lang)
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    hl = Path(cfg["workspace_dir"]) / "layout-check-stream-0001" / "highlights.json"  # two clips long enough for the platforms
    data = json.loads(hl.read_text(encoding="utf-8"))
    for c in data["candidates"]:
        if c["id"] in ("c11", "c12"):
            c["start"] = min(c["start"], 50.0)
            c.update(end=c["start"] + 5.0, duration=5.0, peak=c["start"] + 2.0)
    hl.write_text(json.dumps(data), encoding="utf-8")
    fake = FakeServices()
    base = fake.start()
    env = {**G.env_for(home, "http://127.0.0.1:9"), "SHARKYCLIPS_LIVE_LOOP": "0", "SHARKYCLIPS_LOL_EVENTS": "0",
           "SHARKYCLIPS_LOL_DEFAULT_PORT": "0", "SHARKYCLIPS_NO_BLEEP_CHECK": "1", "SHARKYCLIPS_NO_CPU_CHECK": "1",
           "SHARKYCLIPS_SHARED_CLIENT": str(root / "none.json"), "SHARKYCLIPS_NO_LAUGH_DOWNLOAD": "1",
           "SHARKYCLIPS_ZERNIO_ENDPOINT": f"{base}/v2", "SHARKYCLIPS_UPLOADPOST_ENDPOINT": base, "APPDATA": str(root / "appdata")}
    (root / "appdata").mkdir()
    proc, ok, server_log = None, False, root / "server.log"
    try:
        out = open(server_log, "w", encoding="utf-8")  # noqa: SIM115 - closed when the process ends
        proc = subprocess.Popen([sys.executable, str(G.BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(args.port)],
                                env=env, cwd=str(G.BACKEND), stdout=out, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        app = f"http://127.0.0.1:{args.port}"
        G.wait_for("server up", lambda: G.get(app, "/api/app").get("version"), 120, 0.5)

        def step(name: str) -> None:
            G.log(f"own keys: {name}")
            res = subprocess.run(["node", str(G.REPO / "frontend/scripts/own-keys-check.mjs"), app, name, str(shots)],
                                 cwd=str(G.REPO / "frontend"), timeout=args.timeout,
                                 env={**os.environ, "OWN_ZKEY": ZKEY, "OWN_UKEY": UKEY})
            if res.returncode != 0:
                raise RuntimeError(f"own-keys-check.mjs failed at {name!r} (see above)")

        both = fake.state["accounts"]
        # Instagram is still a personal account: Zernio can't add it, TikTok is there
        fake.state["accounts"] = [both[1]]
        step("connect")
        fake.state["accounts"] = both
        step("accounts")
        step("share")
        sent = {p["platforms"][0]["platform"]: p for p in fake.state["bodies"]}
        assert sorted(sent) == ["instagram", "tiktok"] and len(fake.state["bodies"]) == 2, fake.state["bodies"]
        assert len(fake.state["fb_uploads"]) == 1, fake.state["fb_uploads"]
        fake.state["z_down"] = True
        step("down")
        assert len(fake.state["bodies"]) == 2, "nothing may be posted while the service is down"
        fake.state["z_down"] = False
        step("slides")
        assert len(fake.state["bodies"]) == 4, f"the slideshow goes to both, once each: {len(fake.state['bodies'])}"
        step("again")  # the same video a second time: nothing goes out twice
        assert len(fake.state["bodies"]) == 4
        step("off")
        text = server_log.read_text(encoding="utf-8", errors="replace")
        leaks = [p for p in [server_log, *home.rglob("*")] if p.is_file() and p.stat().st_size < 20_000_000
                 and (ZKEY.encode() in p.read_bytes() or UKEY.encode() in p.read_bytes())]
        assert not leaks and ZKEY not in text, f"a key is readable in {leaks}"
        ok = True
        G.log(f"own keys OK, pictures in {shots}")
        if args.keep:
            input(f"{app} is up; Enter ends it ")
    except Exception as exc:  # noqa: BLE001
        G.log(f"FAILED: {exc}")
    finally:
        if proc is not None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True) if os.name == "nt" else proc.kill()
            proc.wait(20)
            out.close()
        fake.stop()
        if not ok:
            print(server_log.read_text(encoding="utf-8", errors="replace")[-6000:])
            print(f"kept for a look: {root}")
        elif not args.shots:
            time.sleep(0.5)
            safe_rmtree(root)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
