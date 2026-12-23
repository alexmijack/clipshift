"""1.2.119 Easy mode and the first start, on the real app with a real browser (Microsoft Edge).

    python backend/tests/e2e/first_start_check.py [--port 8197] [--shots DIR] [--skip-screens]

1. frontend/scripts/first-start-check.mjs on a server with an empty settings folder: two people open the app for the
   first time (a knitting teacher on a phone and on a PC, a young player); the settings are emptied before each one.
2. frontend/scripts/big-check.mjs on the layout fixture: every screen with Easy mode on (16 px, 48 px, nothing cut off
   or wider than the window), three sizes, the languages of BIG_LANGS (default tr, de, ar).
CI: the golden-path action runs it. Exit 0 = fine, 3 = a game runs.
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

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
REPO = BACKEND.parent
sys.path[:0] = [str(BACKEND / "tests"), str(BACKEND), str(HERE), str(REPO / "scripts")]

from golden_path import env_for, get, wait_for  # noqa: E402

FRONT = REPO / "frontend"


def log(msg: str) -> None:
    print(f"[first start {time.strftime('%H:%M:%S')}] {msg}", flush=True)


class Server:
    """The real app on a throwaway settings folder, stopped by its own PID."""

    def __init__(self, root: Path, home: Path, port: int) -> None:
        env = {**env_for(home, "http://127.0.0.1:9"), "SHARKYCLIPS_LIVE_LOOP": "0", "SHARKYCLIPS_LOL_EVENTS": "0", "SHARKYCLIPS_LOL_DEFAULT_PORT": "0",
               "SHARKYCLIPS_NO_BLEEP_CHECK": "1", "SHARKYCLIPS_NO_CPU_CHECK": "1", "SHARKYCLIPS_PUBLISH_LOOP": "0", "SHARKYCLIPS_NO_LAUGH_DOWNLOAD": "1",
               "SHARKYCLIPS_SHARED_CLIENT": str(root / "none.json"), "SHARKYCLIPS_PHONE_LINK_IP": "127.0.0.1", "SHARKYCLIPS_ASSIST_DEFAULT": "semi",
               "SHARKYCLIPS_DOWNLOADS": str(root / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(root / "queue"), "APPDATA": str(root / "appdata")}
        (root / "appdata").mkdir(exist_ok=True)
        self.url = f"http://127.0.0.1:{port}"
        self.out = open(root / f"server-{port}.log", "w", encoding="utf-8")  # noqa: SIM115 - closed in __exit__
        self.proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(port)], env=env, cwd=str(BACKEND),
                                     stdout=self.out, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def __enter__(self) -> Server:
        try:
            wait_for("server up", lambda: get(self.url, "/api/app").get("version"), 120, 0.5)
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_a) -> None:
        if self.proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
            else:
                self.proc.kill()
        self.proc.wait(timeout=30)
        self.out.close()


def node(script: str, *args: str, timeout: float, **env: str) -> None:
    r = subprocess.run(["node", str(FRONT / "scripts" / script), *args], cwd=str(FRONT), capture_output=True, text=True, encoding="utf-8",
                       timeout=timeout, env={**os.environ, **env})
    print(r.stdout[-9000:], flush=True)
    if r.returncode:
        print(r.stderr[-3000:], flush=True)
        raise RuntimeError(f"{script} failed (see above)")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8197)
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--skip-screens", action="store_true", help="only the first start")
    args = ap.parse_args()
    import game_guard

    if game_guard.check("the first start check (browser)") != 0:
        return 3
    from safe_delete import safe_rmtree

    t0 = time.time()
    root = Path(tempfile.mkdtemp(prefix="sharkyclips-first-"))
    artifacts = os.environ.get("GOLDEN_ARTIFACTS")
    shots = args.shots or (Path(artifacts) / "first-start" if artifacts else root / "shots")
    ok = False
    try:
        home = root / "home"
        home.mkdir()
        # the workspace is always given: without it the app would look into the real ~/SharkyClips
        fresh = json.dumps({"workspace_dir": str(root / "workspace"), "setup_downloads_at": 1})
        (home / "config.json").write_text(fresh, encoding="utf-8")
        with Server(root, home, args.port) as s:
            for who in ("knitting", "knitting-pc", "player"):
                (home / "config.json").write_text(fresh, encoding="utf-8")
                assert get(s.url, "/api/app")["onboarding"] is True, "an empty settings folder must ask the first question"
                node("first-start-check.mjs", s.url, str(shots), who, timeout=180)
        if not args.skip_screens:
            fx = root / "fx"
            r = subprocess.run([sys.executable, str(FRONT / "scripts/layout-fixture.py"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=300)
            assert r.returncode == 0, r.stdout + r.stderr
            with Server(root, fx / "home", args.port) as s:
                node("big-check.mjs", s.url, r.stdout.strip().splitlines()[-1].strip(), str(shots / "easy-mode"), timeout=1200)
        ok = True
        log(f"PASS in {time.time() - t0:.0f} s")
        return 0
    except Exception as exc:  # noqa: BLE001
        log(f"FAIL: {exc}")
        return 2
    finally:
        if ok and not (args.shots is None and not artifacts):
            log(f"pictures: {shots}")
        safe_rmtree(root)


if __name__ == "__main__":
    raise SystemExit(main())
