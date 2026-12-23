"""Keep running in the tray (1.2.98), checked for real on Windows: python backend/tests/e2e/tray_check.py

On a throwaway settings folder it starts ClipShift like the desktop shortcut (`cli.py launch`, the app
window + the tray icon) next to a fake League of Legends match process (fake_lol_game.py under a copied
Python named fakeleague.exe; SHARKYCLIPS_LOL_GAME_EXE points the recorder at it), then:

  * closes the window (WM_CLOSE, like the X): no window is left, the server, the tray and the LoL
    recorder keep running; the one-time tray notice is marked as shown; the page was unloaded
  * measures CPU / RAM of the whole ClipShift process tree with the window open and in the tray
  * the match is recorded while ClipShift sits in the tray (status line "Recording a LoL match",
    then the match file when the game ends)
  * the tray's "Open" (the same control call) brings the window back with the app loaded
  * "Quit ClipShift completely": every process of the tree ends
  * Start with Windows: the setting writes the Startup shortcut (a test folder, never the real one),
    `launch --tray --hidden` starts with no window, "Open" shows it, Quit ends everything

Exit code 0 = all checks passed. Writes the CPU / RAM numbers to --out (JSON).
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import window_check as W  # noqa: E402  (Win32 helpers: tree, windows_of, api, wait_for)

REPO, BACKEND = W.REPO, W.BACKEND
check, log, wait_for = W.check, W.log, W.wait_for


def usage(pids: set[int], seconds: float) -> dict:
    """CPU (% of one core, summed over the tree) and RAM (MB, private bytes) over `seconds`."""
    import psutil

    procs = []
    for pid in pids:
        try:
            p = psutil.Process(pid)
            p.cpu_percent(None)
            procs.append(p)
        except psutil.Error:
            pass
    time.sleep(seconds)
    cpu = ram = 0.0
    names: dict[str, float] = {}
    for p in procs:
        try:
            c = p.cpu_percent(None)
            m = p.memory_full_info().private / 2**20 if hasattr(p.memory_full_info(), "private") else p.memory_info().rss / 2**20
            cpu += c
            ram += m
            names[p.name()] = names.get(p.name(), 0.0) + m
        except psutil.Error:
            pass
    return {"cpu_percent": round(cpu, 1), "ram_mb": round(ram), "by_name_mb": {k: round(v) for k, v in names.items()},
            "processes": len(procs)}


def fake_game_exe(root: Path) -> Path:
    """A copy of the base Python named like a game (the recorder looks for the process by name)."""
    base = Path(sys.base_prefix)
    d = root / "fakegame"
    d.mkdir()
    exe = d / "fakeleague.exe"
    shutil.copy2(base / "python.exe", exe)
    for dll in base.glob("python*.dll"):
        shutil.copy2(dll, d / dll.name)
    for dll in base.glob("vcruntime*.dll"):
        shutil.copy2(dll, d / dll.name)
    return exe


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    sys.path.insert(0, str(REPO / "scripts"))
    import game_guard

    if game_guard.check("the tray check (app window)") != 0:
        return 3
    from safe_delete import safe_rmtree

    root = Path(tempfile.mkdtemp(prefix="sharkyclips-tray-"))
    home, startup = root / "home", root / "Startup"
    home.mkdir()
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    (home / "config.json").write_text(json.dumps({
        "workspace_dir": str(root / "workspace"), "ui_language": "tr", "onboarding_done": True, "seen_version": version,
        "updates_seen": [version], "launcher_version": 3, "easy_tour_done": True, "llm_enabled": False,
        "perf_pause_video": False, "perf_pause_fullscreen": False, "perf_pause_busy": False}), encoding="utf-8")
    os.environ["SHARKYCLIPS_HOME"] = str(home)
    os.environ["SHARKYCLIPS_STARTUP_DIR"] = str(startup)
    from sharkyclips import desktop

    game_dir = root / "game"
    env = {**os.environ, "SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1",
           "SHARKYCLIPS_DOWNLOADS": str(root / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(root / "queue"),
           "SHARKYCLIPS_STARTUP_DIR": str(startup), "SHARKYCLIPS_PUBLISH_LOOP": "0", "SHARKYCLIPS_NO_UPDATE_CHECK": "1",
           "SHARKYCLIPS_YTDLP_AUTOUPDATE": "0", "SHARKYCLIPS_VOD_CAPTURE": "0", "SHARKYCLIPS_NO_CPU_CHECK": "1",
           "SHARKYCLIPS_LOL_GAME_EXE": "fakeleague.exe", "SHARKYCLIPS_SHARED_CLIENT": str(root / "none.json")}
    for k in ("SHARKYCLIPS_SUPERVISED", "SHARKYCLIPS_WINDOW", "SHARKYCLIPS_LIVE_LOOP", "SHARKYCLIPS_LOL_EVENTS"):
        env.pop(k, None)
    pythonw = str(Path(sys.executable).with_name("pythonw.exe"))
    started: list[subprocess.Popen] = []
    result: dict = {}
    game = None

    def state() -> dict:
        try:
            return json.loads((home / "window.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def app_window(pid: int) -> int:
        return next((w["hwnd"] for w in W.windows_of(W.tree(pid)) if w["title"] == "ClipShift"
                     and w["class"].startswith("WindowsForms")), 0)

    def window_log() -> str:
        try:
            return (home / "logs" / "window.log").read_text(encoding="utf-8")
        except OSError:
            return ""

    try:
        # the fake match first: the recorder (started with the server) finds it by its process name
        exe = fake_game_exe(root)
        game = subprocess.Popen([str(exe), str(HERE / "fake_lol_game.py"), str(game_dir)],
                                env={**os.environ, "PYTHONHOME": sys.base_prefix,
                                     "PYTHONPATH": str(BACKEND / "tests")}, creationflags=0x08000000)
        port = int(wait_for("fake game port", lambda: (game_dir / "port").is_file() and (game_dir / "port").read_text(), 30))
        env["SHARKYCLIPS_LOL_DEFAULT_PORT"] = str(port)
        log(f"fake LoL match on port {port} (pid {game.pid})")

        p = subprocess.Popen([pythonw, str(BACKEND / "cli.py"), "launch"], env=env, cwd=str(REPO))
        started.append(p)
        hwnd = wait_for("the app window", lambda: app_window(p.pid), 90)
        base = f"http://127.0.0.1:{wait_for('app port', lambda: state().get('app_port'), 30)}"
        wait_for("server", lambda: W.api(base, "/api/app").get("version"), 60)
        check(True, f"window open ({hwnd}), server {base}")
        time.sleep(8)  # the page settles (splash -> app)
        result["window_open"] = usage(W.tree(p.pid), 15)
        log(f"  window open: {result['window_open']}")

        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: the X button
        wait_for("window hidden", lambda: not W.windows_of(W.tree(p.pid)), 15)
        check(not W.windows_of(W.tree(p.pid)), "closing the window leaves no visible window")
        check(p.poll() is None, "ClipShift keeps running after the window is closed")
        check(bool(W.api(base, "/api/app").get("version")), "the server still answers")
        check("closed to the tray" in window_log(), "the window went to the tray (window.log)")
        cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
        check(cfg.get("tray_hint_shown") is True, "the one-time tray notice was shown")
        time.sleep(5)
        result["tray"] = usage(W.tree(p.pid), 15)
        log(f"  in the tray: {result['tray']}")

        st = wait_for("LoL match recording in the tray", lambda: (s := W.api(base, "/api/tray/status")).get("lol") and s, 60)
        check(bool(st.get("lol")), "the LoL match is recorded while ClipShift is in the tray (status line)")
        (game_dir / "stop").write_text("1", encoding="utf-8")  # the match ends
        game.wait(20)
        matches = home / "lol_matches"
        files = wait_for("match file", lambda: sorted(matches.glob("lol-match_*.events.json")), 60)
        data = json.loads(files[-1].read_text(encoding="utf-8"))
        check(len(data.get("events") or []) >= 3, f"the match file was written in the tray ({files[-1].name}, "
                                                  f"{len(data.get('events') or [])} events)")

        check(desktop.request_show(), "the tray's Open reaches the window")
        hwnd = wait_for("window back", lambda: app_window(p.pid), 15)
        check(bool(hwnd), "Open brings the window back")
        check("back from the tray" in window_log(), "the page was loaded again")
        title = W.api(base, "/api/app")
        check(bool(title.get("version")), "the app answers after coming back")

        pids = W.tree(p.pid)
        import urllib.request

        req = urllib.request.Request(base + "/api/quit", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "X-ClipShift": "quit",
                                              **W._local_headers()})
        urllib.request.urlopen(req, timeout=15).close()

        def all_gone() -> bool:
            import psutil

            return not [x for x in pids if psutil.pid_exists(x)]

        check(bool(wait_for("every process ends", all_gone, 40)), f"Quit completely ends all {len(pids)} processes")

        # ---------------------------------------------------------- Start with Windows
        p2 = subprocess.Popen([pythonw, str(BACKEND / "cli.py"), "launch"], env=env, cwd=str(REPO))
        started.append(p2)
        wait_for("second start", lambda: app_window(p2.pid), 90)
        base = f"http://127.0.0.1:{wait_for('app port', lambda: state().get('app_port'), 30)}"
        wait_for("server", lambda: W.api(base, "/api/app").get("version"), 60)
        s = W.api(base, "/api/settings", {"start_with_windows": True}, method="PUT")
        lnk = startup / "ClipShift.lnk"
        check(s.get("start_with_windows") is True and lnk.is_file() and "launch --tray --hidden" in lnk.read_text(encoding="utf-8"),
              "the setting writes the Startup shortcut (launch --tray --hidden)")
        pids = W.tree(p2.pid)
        req = urllib.request.Request(base + "/api/quit", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "X-ClipShift": "quit",
                                              **W._local_headers()})
        urllib.request.urlopen(req, timeout=15).close()
        wait_for("every process ends", all_gone, 40)

        p3 = subprocess.Popen([pythonw, str(BACKEND / "cli.py"), "launch", "--tray", "--hidden"], env=env, cwd=str(REPO))
        started.append(p3)
        base = f"http://127.0.0.1:{wait_for('hidden start', lambda: state().get('mode') == 'window' and state().get('app_port'), 90)}"
        wait_for("server", lambda: W.api(base, "/api/app").get("version"), 60)
        time.sleep(6)
        check(not W.windows_of(W.tree(p3.pid)), "Start with Windows: no window opens")
        check(state().get("hidden") is True, "Start with Windows: started hidden in the tray")
        result["tray_from_start"] = usage(W.tree(p3.pid), 10)
        log(f"  started in the tray: {result['tray_from_start']}")
        check(desktop.request_show(), "Open after a quiet start")
        check(bool(wait_for("window shown", lambda: app_window(p3.pid), 20)), "the window opens from the tray")
        pids = W.tree(p3.pid)
        req = urllib.request.Request(base + "/api/quit", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "X-ClipShift": "quit",
                                              **W._local_headers()})
        urllib.request.urlopen(req, timeout=15).close()
        check(bool(wait_for("every process ends", all_gone, 40)), "Quit after a quiet start ends everything")
    except Exception as exc:  # noqa: BLE001
        check(False, f"{type(exc).__name__}: {exc}")
        log(window_log()[-3000:])
    finally:
        if game is not None and game.poll() is None:
            (game_dir / "stop").write_text("1", encoding="utf-8")
            try:
                game.wait(10)
            except subprocess.TimeoutExpired:
                game.kill()
        for pr in started:  # only what this check started, by its own PID
            if pr.poll() is None:
                subprocess.run(["taskkill", "/PID", str(pr.pid), "/T", "/F"], capture_output=True)
        if args.out:
            Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
        if not args.keep:
            time.sleep(2)
            safe_rmtree(root)
    log("TRAY CHECK " + ("FAILED: " + "; ".join(W.FAILS) if W.FAILS else "OK"))
    return 1 if W.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
