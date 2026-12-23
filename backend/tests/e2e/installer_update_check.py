"""Real installer update check (1.2.97), Windows only. Not part of pytest: it builds two real
installers and installs them into a throwaway folder.

    python backend/tests/e2e/installer_update_check.py --iscc <ISCC.exe> [--reuse <dir>] [--keep]

  1. build ClipShift-Setup-50.0.0.exe and -50.0.1.exe from one stage (--test-version, fast
     compression; the stage carries the working tree), or reuse them from --reuse <dir>
  2. a fake GitHub release server on 127.0.0.1 (latest = 50.0.1, the .sha256 next to it)
  3. silent install of 50.0.0 into <tmp>/app (/SCTESTNOICONS=1: no shortcuts), settings / projects /
     runtime / downloads in <tmp> (SHARKYCLIPS_HOME, workspace_dir, SHARKYCLIPS_RUNTIME, ...)
  4. start it like a double-click: the app window (WebView2) opens, the "new version" notice comes
  5. failures, the old version must keep running each time:
       a. a wrong SHA-256          -> refused, nothing installed
       b. a download that keeps getting cut -> a clear error after the retries
       c. an install that fails after copying (/SCTESTFAIL=1) -> the installer puts 50.0.0 back and
          starts it; the app says the update didn't finish
  6. update while a render runs: refused without when_idle; with when_idle it downloads, waits for
     the job, then installs, closes and starts 50.0.1; What's new shows 50.0.1; data kept
  7. silent uninstall (keeps settings + projects), Apps & features entry gone

Each step has a timeout; the whole run stays far under 30 minutes (rule 5).
"""

from __future__ import annotations

import argparse
import faulthandler
import hashlib
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import winreg
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend"))
OLD, NEW = "50.0.0", "50.0.1"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0C8E52-3F0B-4C5E-9E7B-5A1C2D7E8F31}_is1"
FAILS: list[str] = []


def log(msg: str) -> None:
    print(msg, flush=True)


def check(ok: bool, what: str) -> None:
    log(f"  {'ok  ' if ok else 'FAIL'} {what}")
    if not ok:
        FAILS.append(what)


def wait_for(what: str, fn, timeout: float, step: float = 1.0):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = fn()
            if last:
                return last
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(step)
    raise TimeoutError(f"{what}: timed out after {timeout:.0f} s (last: {last!r})")


# ------------------------------------------------------------------ fake GitHub

class Release:
    mode = "ok"  # ok | badsha | cut
    hits: list[str] = []


def fake_github(dist: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    setup = dist / f"ClipShift-Setup-{NEW}.exe"
    size = setup.stat().st_size

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def do_GET(self):  # noqa: N802
            base = f"http://127.0.0.1:{self.server.server_address[1]}"
            Release.hits.append(self.path)
            if self.path == "/api/latest":
                body = json.dumps({
                    "tag_name": f"v{NEW}", "draft": False, "prerelease": False, "html_url": base + "/rel",
                    "body": f"## What's new\n\nTest update {NEW}.",
                    "assets": [{"name": setup.name, "size": size, "browser_download_url": f"{base}/dl/{setup.name}"},
                               {"name": setup.name + ".sha256", "size": 90,
                                "browser_download_url": f"{base}/dl/{setup.name}.sha256"}]}).encode()
                return self._send(200, body, "application/json")
            if self.path.endswith(".sha256"):
                digest = (dist / (setup.name + ".sha256")).read_text(encoding="utf-8").split()[0]
                if Release.mode == "badsha":
                    digest = hashlib.sha256(b"not the installer").hexdigest()
                return self._send(200, f"{digest}  {setup.name}\n".encode(), "text/plain")
            if self.path.endswith(".exe"):
                start = 0
                rng = self.headers.get("Range") or ""
                if rng.startswith("bytes="):
                    start = int(rng[6:].split("-")[0] or 0)
                self.send_response(206 if start else 200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size - start))
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
                self.end_headers()
                sent = 0
                with open(setup, "rb") as f:
                    f.seek(start)
                    while chunk := f.read(1 << 20):
                        if Release.mode == "cut" and sent >= (2 << 20):
                            self.close_connection = True
                            try:  # the line drops: a hard close, not a stall
                                self.connection.shutdown(socket.SHUT_RDWR)
                            except OSError:
                                pass
                            return
                        try:
                            self.wfile.write(chunk)
                        except OSError:
                            return
                        sent += len(chunk)
                return
            self._send(404, b"no", "text/plain")

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ------------------------------------------------------------------ the installed app

class App:
    def __init__(self, root: Path, env: dict):
        self.root, self.env = root, env
        self.app_dir = root / "app"
        self.home = root / "home"

    def server(self) -> str | None:
        try:
            info = json.loads((self.home / "server.json").read_text(encoding="utf-8"))
            base = f"http://127.0.0.1:{info['port']}"
            from sharkyclips.web.security import local_headers

            urllib.request.urlopen(urllib.request.Request(base + "/api/meta", headers=local_headers()), timeout=3).read()
            return base
        except Exception:  # noqa: BLE001
            return None

    def api(self, path: str, body: dict | None = None, headers: dict | None = None):
        from sharkyclips.web.security import local_headers

        base = self.server()
        if not base:
            raise RuntimeError("no server")
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     method="GET" if body is None else "POST",
                                     headers={"Content-Type": "application/json", **local_headers(), **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return {"_status": e.code, **(json.loads(e.read() or b"{}") or {})}

    def version(self) -> str | None:
        try:
            return self.api("/api/app").get("version")
        except Exception:  # noqa: BLE001
            return None

    def start(self, extra_env: dict | None = None) -> None:
        env = {**self.env, **(extra_env or {})}
        subprocess.Popen([str(self.app_dir / "ClipShift.exe")], cwd=self.app_dir, env=env)
        wait_for("the app answers", self.server, 240, 1.5)

    def quit(self) -> None:
        if self.server():
            try:
                self.api("/api/quit", {}, {"x-sharkyclips": "quit"})
            except Exception:  # noqa: BLE001
                pass
        wait_for("the app closed", lambda: not self.server() and not self.running_pids(), 60)

    def running_pids(self) -> list[int]:
        d = str(self.app_dir).lower().rstrip("\\") + "\\"
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-Process | Where-Object { $_.Path } | ForEach-Object { \"$($_.Id)|$($_.Path)\" }"],
                             capture_output=True, text=True, timeout=60).stdout
        return [int(p) for p, _, path in (ln.partition("|") for ln in out.splitlines()) if path.lower().startswith(d)]

    def job(self, jid: str, timeout: float) -> dict:
        return wait_for(f"job {jid}", lambda: (lambda j: j if j.get("status") in ("done", "failed", "error", "cancelled")
                                                 else None)(self.api(f"/api/jobs/{jid}")), timeout, 1.0)


def reg_version() -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
            return winreg.QueryValueEx(k, "DisplayVersion")[0]
    except OSError:
        return None


def build(dist: Path, iscc: str) -> None:
    py = sys.executable
    script = str(REPO / "installer" / "windows" / "build_installer.py")
    for i, ver in enumerate((OLD, NEW)):
        log(f"building the {ver} installer")
        subprocess.run([py, script, "--iscc", iscc, "--out", str(dist), "--test-version", ver, "--test-fast",
                        *(["--reuse-stage"] if i else [])], check=True, timeout=1200)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--iscc", default="")
    ap.add_argument("--reuse", default="", help="folder with both test installers (skip the build)")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    faulthandler.dump_traceback_later(1500, exit=True)  # hard stop well inside 30 minutes
    if os.name != "nt":
        log("installer_update_check runs on Windows only")
        return 0
    if reg_version():
        log(f"An installed ClipShift ({reg_version()}) is on this PC: the test would touch its Apps entry. Stopped.")
        return 2
    # safety net: the test installs never make shortcuts (/SCTESTNOICONS=1); if one did, the user's
    # own Start menu / desktop shortcuts are put back as they were
    folders = [Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs", Path.home() / "Desktop"]
    saved_links = {f / "ClipShift.lnk": (f / "ClipShift.lnk").read_bytes() for f in folders
                   if (f / "ClipShift.lnk").is_file()}
    root = Path(tempfile.mkdtemp(prefix="sharkyclips-instupd-"))
    log(f"work folder {root}")
    dist = Path(args.reuse) if args.reuse else root / "dist"
    if not args.reuse:
        build(dist, args.iscc)
    srv, base = fake_github(dist)

    home, work, rt = root / "home", root / "work", root / "rt" / "runtime"
    for d in (home, work, rt, root / "dl"):
        d.mkdir(parents=True, exist_ok=True)
    # user data that must survive every step
    (home / "config.json").write_text(json.dumps({
        "ui_language": "tr", "onboarding_done": True, "seen_version": OLD, "updates_seen": OLD,
        "workspace_dir": str(work), "accounts_marker": "keep-me"}), encoding="utf-8")
    (work / "my-project").mkdir()
    (work / "my-project" / "meta.json").write_text('{"title": "keep me"}', encoding="utf-8")
    (work / "_trash").mkdir()
    (work / "_trash" / "old.txt").write_text("trash", encoding="utf-8")
    (rt / "models-marker.txt").write_text("model", encoding="utf-8")
    opened = root / "opened_urls.txt"
    fake_browser = root / "fake_browser.bat"
    fake_browser.write_text(f'@echo %*>> "{opened}"\r\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SHARKYCLIPS_", "CLIPFORGE_", "PYTHON", "VIRTUAL_ENV"))}
    env.update(SHARKYCLIPS_HOME=str(home), SHARKYCLIPS_RUNTIME=str(rt), SHARKYCLIPS_DOWNLOADS=str(root / "dl"),
               SHARKYCLIPS_QUEUE_HOME=str(root / "queue"), SHARKYCLIPS_UPDATE_API=base + "/api/latest",
               SHARKYCLIPS_ALLOW_LOCAL_HTTP="1", SHARKYCLIPS_UPDATE_CHECK_DELAY="2", SHARKYCLIPS_NO_MIGRATE="1",
               SHARKYCLIPS_LOL_EVENTS="0", SHARKYCLIPS_LOL_DEFAULT_PORT="0", SHARKYCLIPS_TEST_JOBS="1",
               BROWSER=str(fake_browser), SHARKYCLIPS_INSTALLER_ARGS="/SCTESTNOICONS=1")
    os.environ["SHARKYCLIPS_HOME"] = str(home)  # this process: the same api token
    app = App(root, env)

    def data_kept(when: str) -> None:
        cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
        check(cfg.get("accounts_marker") == "keep-me" and (work / "my-project" / "meta.json").is_file()
              and (work / "_trash" / "old.txt").is_file() and (rt / "models-marker.txt").is_file(),
              f"{when}: settings, projects, trash and models kept")

    try:
        log(f"install {OLD}")
        t0 = time.time()
        r = subprocess.run([str(dist / f"ClipShift-Setup-{OLD}.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                            "/SP-", f"/DIR={app.app_dir}", "/SCTESTNOICONS=1", f"/LOG={root / 'install-old.log'}"],
                           timeout=600, env=env)
        check(r.returncode == 0 and reg_version() == OLD, f"silent install, no admin ({time.time() - t0:.0f} s)")

        log("start + window + notice  (a, b, c run with /SCTESTFAIL=1)")
        app.start({"SHARKYCLIPS_INSTALLER_ARGS": "/SCTESTNOICONS=1 /SCTESTFAIL=1"})
        check(app.version() == OLD, f"running {OLD}")
        win = wait_for("window state", lambda: json.loads((home / "window.json").read_text(encoding="utf-8")), 60)
        check(win.get("mode") == "window", f"the app window opened (mode {win.get('mode')}, {win.get('engine')})")
        note = wait_for("update notice", lambda: (app.api("/api/update/notice").get("notice") or {}).get("available"), 90)
        check(note.get("version") == NEW and "Test update" in json.dumps(note.get("notes") or ""),
              f"notice: new version {note.get('version')} with its notes ({str(note.get('notes'))[:80]!r})")

        log("a. wrong SHA-256")
        Release.mode = "badsha"
        j = app.job(app.api("/api/update", {"restart": True})["id"], 300)
        check(j.get("status") != "done" and "SHA" in json.dumps(j).upper(), f"refused: {str(j.get('error'))[:90]}")
        check(app.version() == OLD and reg_version() == OLD, "still on the old version")

        log("b. download keeps getting cut")
        Release.mode = "cut"
        j = app.job(app.api("/api/update", {"restart": True})["id"], 480)
        check(j.get("status") != "done", f"clear error: {str(j.get('error'))[:90]}")
        check(app.version() == OLD, "still on the old version")

        log("c. install fails after copying")
        Release.mode = "ok"
        old_pid = json.loads((home / "server.json").read_text(encoding="utf-8"))["pid"]
        j = app.job(app.api("/api/update", {"restart": True})["id"], 600)
        check(j.get("status") == "done", f"download verified ({j.get('status')})")
        wait_for("the restored app", lambda: (lambda s: s and json.loads((home / "server.json").read_text(
            encoding="utf-8"))["pid"] != old_pid)(app.server()), 300, 2)
        check(app.version() == OLD and reg_version() == OLD, "the installer put the old version back and started it")
        check(not (app.app_dir / "_previous").exists(), "no backup folder left behind")
        failed = wait_for("failed notice", lambda: (app.api("/api/update/notice").get("notice") or {}).get("failed"), 30)
        check(failed.get("to") == NEW, "the app says the update didn't finish")
        data_kept("after the failed install")
        app.api("/api/update/dismiss-failed", {})
        app.quit()

        log("d. update while a render runs")
        app.start()
        sleep_job = app.api("/api/test/sleep-job", {"seconds": 45})
        r = app.api("/api/update", {"restart": True})
        check(r.get("_status") is not None and "update_busy" in json.dumps(r), "refused while a job runs (asks first)")
        j = app.job(app.api("/api/update", {"restart": True, "when_idle": True})["id"], 600)
        check(j.get("status") == "done", "downloaded and checked while the job runs")
        time.sleep(3)
        js = app.api(f"/api/jobs/{sleep_job['id']}")
        check(app.version() == OLD and js.get("status") in ("running", "queued"),
              "waits for the render: not installed yet, the job keeps running")
        old_pid = json.loads((home / "server.json").read_text(encoding="utf-8"))["pid"]
        wait_for(f"{NEW} running", lambda: app.version() == NEW, 420, 2)
        check(reg_version() == NEW, f"installed {NEW}, Apps & features updated")
        check(json.loads((home / "server.json").read_text(encoding="utf-8"))["pid"] != old_pid, "closed and started again")
        state = app.api("/api/app")
        check(state.get("whats_new") == NEW, f"What's new shows {state.get('whats_new')}")
        check(not state.get("update_notice"), "no update notice / failed bar after the update")
        win = wait_for("window state", lambda: (lambda w: w if w.get("mode") == "window" else None)(
            json.loads((home / "window.json").read_text(encoding="utf-8"))), 60)
        check(win.get("mode") == "window", "the new version opens its window again")
        check(not (app.app_dir / "_previous").exists(), "no backup folder left behind")
        data_kept("after the update")
        app.quit()

        log("uninstall")
        unins = app.app_dir / "unins000.exe"
        r = subprocess.run([str(unins), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=300)
        wait_for("uninstalled", lambda: reg_version() is None, 120)
        check(reg_version() is None, "Apps & features entry gone")
        data_kept("after uninstall")
    except Exception as exc:  # noqa: BLE001
        FAILS.append(f"{type(exc).__name__}: {exc}")
        log(f"  FAIL {type(exc).__name__}: {exc}")
        for f in [*sorted((root / "rt").glob("updates/*.log")), *sorted(root.glob("install-*.log"))]:
            log(f"--- {f.name}\n" + "\n".join(f.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]))
        for f in sorted(home.glob("logs/*.log")):
            log(f"--- {f.name}\n" + "\n".join(f.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]))
    finally:
        srv.shutdown()
        if reg_version():  # never leave a test install registered
            try:
                app.quit()
            except Exception:  # noqa: BLE001
                pass
            unins = app.app_dir / "unins000.exe"
            if unins.is_file():
                subprocess.run([str(unins), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=300)
        if not args.keep:
            from tests.safe_delete import safe_rmtree

            time.sleep(2)
            keep_dist = bool(args.reuse)
            if keep_dist:
                safe_rmtree(root)
            else:
                shutil.copytree(dist, Path(tempfile.gettempdir()) / "sharkyclips-instupd-dist", dirs_exist_ok=True)
                safe_rmtree(root)
    for link, data in saved_links.items():
        if not link.is_file() or link.read_bytes() != data:
            link.write_bytes(data)
            FAILS.append(f"a test install touched {link} (put back)")
    for f in folders:
        if (f / "ClipShift.lnk").is_file() and (f / "ClipShift.lnk") not in saved_links:
            FAILS.append(f"a test install made {f / 'ClipShift.lnk'}")
    log("RESULT: " + ("all green" if not FAILS else f"{len(FAILS)} failed: " + "; ".join(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
