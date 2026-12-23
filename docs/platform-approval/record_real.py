"""Record a platform-approval video with the platform's OWN consent screen (real-consent.md is the guide).

    .venv/Scripts/python docs/platform-approval/record_real.py check  google|tiktok|instagram
    .venv/Scripts/python docs/platform-approval/record_real.py login  google|tiktok|instagram
    .venv/Scripts/python docs/platform-approval/record_real.py record google|tiktok|instagram [--dry-run]
                                                                        [--own-account] [--keep-connected] [--file NAME.mp4]
    .venv/Scripts/python docs/platform-approval/record_real.py permissions instagram   (nothing is filmed or posted:
                                        connect once, list what Meta granted, take the access back, prove it's gone)
    .venv/Scripts/python docs/platform-approval/record_real.py go       (the consent page is on the screen: film it)
    .venv/Scripts/python docs/platform-approval/record_real.py clean    (removes the browser profiles it made)

The same storyboard as record_demos.py (the app's scenes are driven by it), but with the real platform:

* The consent page opens in a plain browser window (Chrome, else Edge) on its own empty profile: nothing
  automates that window and the owner's own browser is never touched. The OWNER signs in and presses Authorize /
  Allow. This script never types, reads or asks for a password.
* Only that one window is filmed, and only after "go": signing in is never on the video. Other windows can't get
  into the picture, even when they cover it (Windows.Graphics.Capture of that window; needs FFmpeg 8 or newer).
* ClipShift runs on a throwaway settings folder with the sample stream. At the end, also after an error, the
  test sign-in is disconnected (revoked) and the folder with its token is deleted.

WHAT GETS POSTED on the test account: Google = one private, scheduled video that is cancelled (deleted) again in
the video; TikTok = one "Only me" post; Instagram = one PUBLIC Reel (Meta has no private one; delete it by hand).

--own-account = recorded on the owner's everyday account (Google: when no test account can be added any more):
the owner signs in with "login" first, so the film starts by itself at the account chooser, without "go" (a
password page would be filmed: don't type one, stop instead). The cleaning up never revokes the sign-in, since
a revoke also ends the ClipShift the owner uses; only the video's own Disconnect does (not with --keep-connected).
Whatever happens, a clip that was uploaded and not cancelled yet is deleted before the sign-in goes.

--dry-run = the whole thing against record_demos.py's local stand-in servers (nothing real is contacted); the
stand-in page presses its own button. Videos: docs/platform-approval/videos/real/, dry runs: --out.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import record_demos as D  # noqa: E402 - also puts the backend, its tests and scripts on the path

PLATFORM = {"google": "youtube", "tiktok": "tiktok", "instagram": "reels"}
LOGIN = {"google": "https://accounts.google.com/", "tiktok": "https://www.tiktok.com/login",
         "instagram": "https://www.instagram.com/accounts/login/"}
CAPTION = {"google": "Google's own consent screen. The one permission asked for: Manage your YouTube account (.../auth/youtube).",
           "tiktok": "TikTok's own consent screen: user.info.basic, video.upload, video.publish.",
           "instagram": "Meta's own consent screen. Meta adds the messages permission by itself: ClipShift doesn't use it."}
BASE = Path(tempfile.gettempdir()) / "sharkyclips-consent"
GO = BASE / "go"
SETTINGS = Path(os.environ.get("SHARKYCLIPS_HOME") or Path.home() / ".sharkyclips")


NOT_WANTED = ("instagram_manage_comments", "ads_")  # taken out of the configuration: a sign-in must not bring them back
_proxy: list[str] = []


def ipv4_only() -> str:
    """host:port of a small local proxy that reaches every site over IPv4. Meta's pages stall half way over IPv6 on
    some lines (the owner's, measured 2026-12-19: 3 of 3), so the consent page would never finish loading. It only
    passes the encrypted bytes on (CONNECT); it can't read them. It lives as long as this process."""
    if _proxy:
        return _proxy[0]
    srv = socket.create_server(("127.0.0.1", 0))

    def serve(c: socket.socket) -> None:
        up = None
        try:
            c.settimeout(20)
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 65536:
                got = c.recv(4096)
                if not got:
                    return
                head += got
            method, target = head.split(b"\r\n", 1)[0].decode("latin-1").split()[:2]
            host, _, port = target.rpartition(":")
            if method != "CONNECT" or port != "443":
                c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
            up = socket.create_connection((socket.getaddrinfo(host, 443, socket.AF_INET)[0][4][0], 443), timeout=20)
            c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            for x in (c, up):
                x.settimeout(60)
            while True:
                ready = select.select([c, up], [], [], 600)[0]
                if not ready:
                    return
                for x in ready:
                    data = x.recv(65536)
                    if not data:
                        return
                    (up if x is c else c).sendall(data)
        except (OSError, ValueError):
            pass
        finally:
            for x in (c, up):
                if x is not None:
                    x.close()

    def loop() -> None:
        while True:
            threading.Thread(target=serve, args=(srv.accept()[0],), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    _proxy.append(f"127.0.0.1:{srv.getsockname()[1]}")
    return _proxy[0]


def granted(token: str) -> list[str]:
    """The permissions Meta really gave this sign-in."""
    import requests

    from sharkyclips import platforms

    r = requests.get(f"{platforms.fb_api()}/{platforms.FB_VERSION}/me/permissions", params={"access_token": token},
                     timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Meta didn't list the permissions (HTTP {r.status_code})")
    return sorted(p["permission"] for p in r.json()["data"] if p.get("status") == "granted")


def wrong_permissions(have: list[str]) -> list[str]:
    from sharkyclips import platforms

    return ([f"{p} was granted" for p in have if p.startswith(NOT_WANTED)]
            + [f"{p} is missing" for p in platforms.UNIFIED_SCOPES.split(",") if p not in have])


def profile(name: str) -> Path:
    return BASE / f"profile-{name}"


def browser() -> str | None:
    roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    for rel in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
        for r in roots:
            if r and (Path(r) / rel).is_file():
                return str(Path(r) / rel)
    return None


def keys_file(name: str) -> Path:
    return SETTINGS / ("google_client.json" if name == "google" else "official_apps.json")


def problems(name: str) -> list[str]:
    """What is still missing before a real recording (never prints a key)."""
    out = []
    if os.name != "nt":
        out.append("Filming the window works on Windows only.")
    if not browser():
        out.append("No Chrome or Edge found.")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, creationflags=D.FLAGS)
    if "gfxcapture" not in r.stdout:
        out.append("This FFmpeg can't film a single window (needs version 8 or newer, with gfxcapture).")
    f = keys_file(name)
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [*out, f"{f} is missing: the platform's app has to be made first (real-consent.md, step 1)."]
    need = {"google": ("installed", "client_id"), "tiktok": ("tiktok", "client_key"), "instagram": ("reels", "app_id")}[name]
    if not (data.get(need[0]) or {}).get(need[1]):
        out.append(f"{f} has no {need[0]}.{need[1]} yet (real-consent.md, step 1).")
    return out


# ------------------------------------------------------------------ the plain browser window


def windows_of(prof: Path) -> list[int]:
    """The visible top-level windows of the browser running on OUR profile folder (and no other browser)."""
    import psutil

    pids = set()
    for p in psutil.process_iter(["name", "cmdline"]):
        if (p.info["name"] or "").lower() in ("chrome.exe", "msedge.exe") and \
                any(str(prof).lower() in a.lower() for a in p.info["cmdline"] or []):
            pids.add(p.pid)
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(ctypes.c_void_p(hwnd)) and \
                user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd)) > 0:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(each, None)
    return found


def is_page(hwnd: int) -> bool:
    """A real browser window, not one of Chrome's small bubbles (those are windows of their own)."""
    from ctypes import wintypes

    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
    return r.right - r.left > 600 and r.bottom - r.top > 400


def open_window(name: str, url: str) -> None:
    from sharkyclips import procs

    prof = profile(name)
    prof.mkdir(parents=True, exist_ok=True)
    procs.launch_app([browser(), f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
                      "--lang=en-US", "--disable-features=Translate", "--window-size=1600,940", "--window-position=60,40",
                      *([f"--proxy-server=http://{ipv4_only()}"] if name == "instagram" else []), "--new-window", url])


def close_windows(name: str) -> None:
    """Ask our own browser windows to close, the same as pressing their X."""
    for hwnd in windows_of(profile(name)):
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)  # WM_CLOSE
    end = time.time() + 15
    while windows_of(profile(name)) and time.time() < end:
        time.sleep(0.5)


def tighten(src: Path, keep: float = 5.0) -> Path:
    """Shorten every stretch where nothing moves (the owner was still on the way) to `keep` seconds."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src), "-vf", f"freezedetect=n=0.0005:d={keep + 1}",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=D.FLAGS, timeout=300)
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr)] + [1e6]
    gaps = [(s + keep, e) for s, e in zip(starts, ends, strict=False)]
    if not gaps:
        return src
    drop = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in gaps)
    dst = src.with_name(src.stem + "-short.mp4")
    D.ff("-i", str(src), "-vf", f"select='not({drop})',setpts=N/30/TB", "-an", "-c:v", "libx264", "-preset",
         "veryfast", "-crf", "16", str(dst))
    return dst


class Film:
    """One window -> MP4, 1920x1080, with the caption bar of the other scenes."""

    def __init__(self, hwnd: int, dst: Path, caption: str):
        txt = dst.with_suffix(".txt")
        txt.write_text(caption, encoding="utf-8")
        font = (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/segoeuib.ttf").as_posix().replace(":", r"\:")
        graph = (f"gfxcapture=hwnd={hwnd}:max_framerate=30:resize_mode=scale_aspect,hwdownload,format=bgra,"
                 "scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,"
                 "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0x0b1020,fps=30,"
                 f"drawtext=fontfile='{font}':textfile='{txt.name}':fontsize=28:fontcolor=white:box=1:"
                 "boxcolor=0x0a0e18@0.9:boxborderw=18:x=(w-tw)/2:y=h-th-40,format=yuv420p[v]")
        self.dst = dst
        self.log = open(dst.with_suffix(".log"), "w", encoding="utf-8")  # noqa: SIM115 - closed in stop()
        self.proc = subprocess.Popen(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-filter_complex", graph, "-map", "[v]",
             "-t", "600", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
             "-movflags", "+frag_keyframe+empty_moov", dst.name],
            cwd=str(dst.parent), stdin=subprocess.PIPE, stdout=self.log, stderr=self.log, creationflags=D.FLAGS)

    def stop(self, close=None) -> None:
        """close: closes the filmed window. While nothing moves in it, FFmpeg gets no frames and doesn't hear "q";
        the window going away ends the film cleanly (killing it broke the file: first real recording, 2026-12-19)."""
        if self.proc.poll() is None:
            try:
                self.proc.stdin.write(b"q")
                self.proc.stdin.flush()
            except OSError:
                pass
            for step in (close, None):
                try:
                    self.proc.wait(timeout=4 if step else 20)
                    break
                except subprocess.TimeoutExpired:
                    if step:
                        step()
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(timeout=10)
        self.log.close()
        if seconds(self.dst) < 1:
            raise RuntimeError("the consent window could not be filmed: "
                               + self.dst.with_suffix(".log").read_text(encoding="utf-8", errors="replace")[-300:])


def seconds(video: Path) -> float:
    """How long a film is; 0 = it can't be read."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                       capture_output=True, text=True, creationflags=D.FLAGS, timeout=60)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


class Consent:
    """What record_demos.main needs for the real page: opens it, films it after "go", waits for the sign-in."""

    def __init__(self, name: str, dry: bool, wait_s: float, own: bool = False, file: str = "",
                 keep_connected: bool = False):
        self.name, self.dry, self.wait_s, self.own, self.file = name, dry, wait_s, own, file
        self.keep_connected = keep_connected
        self.keys = None if dry else keys_file(name)
        self.clips: dict[str, Path] = {}

    def connected(self, app: str) -> bool:
        return bool(D.get(app, "/api/accounts/simple").get(PLATFORM[self.name], {}).get("connected"))

    def film(self, app: str, url: str, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        GO.unlink(missing_ok=True)
        before = set(windows_of(profile(self.name)))
        if self.name == "google" and not self.dry:
            url += "&hl=en"  # the account's own language would win otherwise, and Chrome's translation looks wrong
        if self.name == "instagram" and not self.dry:
            url += "&locale=en_US"  # the reviewer reads English
        open_window(self.name, url)
        hwnd = D.wait("the consent window", lambda: next(
            (h for h in windows_of(profile(self.name)) if h not in before and is_page(h)), None), 40, 0.5)
        if self.dry or self.own:
            time.sleep(2)
        else:
            D.log("WAITING FOR THE OWNER: sign in if asked (not filmed). When the consent page shows, don't press "
                  "Allow yet: run  record_real.py go")
            D.wait("\"go\" (the consent page is ready)", GO.exists, self.wait_s, 0.5)
            GO.unlink(missing_ok=True)
        if self.connected(app):
            raise RuntimeError("already connected before the filming started; start again and wait for \"go\"")
        film = Film(hwnd, folder / "consent.mp4", CAPTION[self.name])
        try:
            if not self.dry:
                D.log("FILMING: WAITING FOR THE OWNER: pick the account, read the page for a few seconds, then press "
                      "Authorize / Allow")
            D.wait("the account connected", lambda: self.connected(app), 585 if self.own else 280, 0.5)
            if self.name == "instagram" and not self.dry:  # before anything is posted
                from sharkyclips import platforms

                have = granted((platforms.load_token("reels") or {}).get("access_token") or "")
                D.log("granted: " + ", ".join(have))
                if bad := wrong_permissions(have):
                    raise RuntimeError("wrong permissions, nothing was posted: " + "; ".join(bad))
            time.sleep(3.5)  # the platform's "you can close this tab" page
        finally:
            try:
                film.stop(lambda: close_windows(self.name))
            finally:
                close_windows(self.name)
        self.clips["consent"] = tighten(film.dst)  # a broken film stops here, before anything is posted
        D.log(f"the consent page is on film ({seconds(self.clips['consent']):.0f} s)")

    def take_back(self, srv) -> None:
        """A clip that is planned on YouTube would go public at its time: delete it while we are signed in."""
        tok = D.token_of(srv.app)
        data = D.get(srv.app, "/api/easy/projects")
        for pid in [p["id"] for p in (data.get("projects") if isinstance(data, dict) else data) or []]:
            def planned(pid=pid) -> list[str]:
                return [c["id"] for c in D.get(srv.app, f"/api/share/{pid}").get("clips") or []
                        if (c.get("posts") or {}).get("youtube", {}).get("status")
                        in ("scheduled", "preparing", "uploading")]

            def gone(pid=pid, planned=planned) -> bool:
                left = planned()
                if left:
                    D.get(srv.app, f"/api/share/{pid}/unschedule", tok, {"clips": left})
                return not planned()

            D.wait("the planned clips taken back", gone, 120, 3)

    def sign_out(self, srv) -> None:
        """Whatever happened: no planned clip and no test sign-in outlives the recording."""
        try:
            if srv.proc is None or srv.proc.poll() is not None:
                srv.proc = None
                srv.start()
            if not self.connected(srv.app):
                return
            p = PLATFORM[self.name]
            if p == "youtube":
                try:
                    self.take_back(srv)
                except Exception as exc:  # noqa: BLE001 - say it, then go on cleaning up
                    D.log(f"CHECK YOUTUBE STUDIO, a planned private clip may be left ({type(exc).__name__}: {exc})")
            if self.own:
                D.log("the owner's account: the sign-in was not revoked, only this recording's copy is deleted")
                return
            tok = D.token_of(srv.app)
            if p == "youtube":
                D.get(srv.app, "/api/youtube/disconnect", tok, {})
            else:
                D.get(srv.app, f"/api/accounts/{p}", tok, method="DELETE")
            D.log("the test sign-in was disconnected")
        except Exception as exc:  # noqa: BLE001 - say it, then go on cleaning up
            D.log(f"COULD NOT DISCONNECT ({type(exc).__name__}): remove ClipShift in the account's own settings")


def permissions(wait_s: float) -> int:
    """Connect Instagram once on a throwaway settings folder, list what was granted, then end the access at Meta and
    prove that it is gone. 0 = the right permissions, 2 = wrong ones. The token is never printed."""
    import requests
    from safe_delete import safe_rmtree

    from sharkyclips import platforms

    root = Path(tempfile.mkdtemp(prefix="sharkyclips-permissions-"))
    home = root / "home"
    home.mkdir()
    (home / "config.json").write_text(json.dumps({"workspace_dir": str(root / "ws"), "onboarding_done": True,
                                                  "ui_language": "en"}), encoding="utf-8")
    ok_cmd = root / "no_browser.py"
    ok_cmd.write_text("", encoding="utf-8")
    env = {**os.environ, "SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1",
           "SHARKYCLIPS_DOWNLOADS": str(root / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(root / "queue"),
           "SHARKYCLIPS_NO_BROWSER": "1", "SHARKYCLIPS_NO_KEYCHAIN": "1", "SHARKYCLIPS_SUPERVISED": "1",
           "SHARKYCLIPS_LOL_EVENTS": "0", "SHARKYCLIPS_LOL_DEFAULT_PORT": "0", "SHARKYCLIPS_STUCK_GAMES": "0",
           "SHARKYCLIPS_YTDLP_AUTOUPDATE": "0", "SHARKYCLIPS_NO_LAUGH_DOWNLOAD": "1",
           "SHARKYCLIPS_OFFICIAL_API": "reels", "SHARKYCLIPS_OFFICIAL_APPS": str(keys_file("instagram")),
           "BROWSER": f'"{Path(sys.executable).as_posix()}" "{ok_cmd.as_posix()}" %s',
           "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    os.environ.update({k: v for k, v in env.items() if k.startswith("SHARKYCLIPS_")})
    srv = D.Server(env, 8142, root / "server.log")
    con = Consent("instagram", False, wait_s)
    token = ""
    try:
        srv.start()
        tok = D.token_of(srv.app)
        url = D.get(srv.app, "/api/platforms/reels/official/connect", tok, {})["url"]
        open_window("instagram", url)
        D.log("WAITING FOR THE OWNER (nothing is filmed): pick the account and press Allow")
        D.wait("the account connected", lambda: con.connected(srv.app), wait_s, 1)
        token = (platforms.load_token("reels") or {}).get("access_token") or ""
        have = granted(token)
        D.log("granted: " + ", ".join(have))
        bad = wrong_permissions(have)
        D.log("WRONG: " + "; ".join(bad) if bad else "RIGHT: nothing unwanted, nothing missing")
        return 2 if bad else 0
    finally:
        close_windows("instagram")
        con.sign_out(srv)
        if token:
            r = requests.get(f"{platforms.fb_api()}/{platforms.FB_VERSION}/me/permissions",
                             params={"access_token": token}, timeout=30)
            code = (r.json().get("error") or {}).get("code")
            D.log("the access is gone at Meta (error 190)" if code == 190 else
                  f"THE ACCESS MAY STILL EXIST (HTTP {r.status_code}, error {code})")
        srv.stop()
        safe_rmtree(root)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=("check", "login", "record", "permissions", "go", "clean"))
    ap.add_argument("platform", nargs="?", choices=tuple(PLATFORM))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--own-account", action="store_true", help="the owner's everyday account (see the top)")
    ap.add_argument("--keep-connected", action="store_true",
                    help="the video shows the Disconnect button but doesn't press it")
    ap.add_argument("--file", default="", help="name of the video (default sharkyclips-<platform>-demo.mp4)")
    ap.add_argument("--out", default=str(D.HERE / "videos" / "real"))
    ap.add_argument("--wait", type=float, default=540.0, help="seconds to wait for \"go\" (sign-in links last 10 minutes)")
    a = ap.parse_args()
    if a.step == "go":
        BASE.mkdir(parents=True, exist_ok=True)
        GO.write_text("go", encoding="utf-8")
        return 0
    if a.step == "clean":
        from safe_delete import safe_rmtree

        for name in PLATFORM:
            close_windows(name)
        if BASE.is_dir():
            safe_rmtree(BASE)
        return 0
    if not a.platform:
        ap.error("which platform?")
    bad = [] if a.dry_run else problems(a.platform)
    for b in bad:
        print("MISSING: " + b)
    if a.step == "check" or bad:
        if not bad:
            print(f"Ready to record {a.platform}.")
        return 1 if bad else 0
    if a.platform == "instagram" and not a.dry_run:
        close_windows("instagram")  # a window that is still open would keep its old start options
        os.environ["HTTPS_PROXY"] = f"http://{ipv4_only()}"  # the app's own calls to Meta too
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
    if a.step == "permissions":
        if a.platform != "instagram":
            ap.error("permissions is for instagram only")
        return permissions(a.wait)
    if a.step == "login":
        open_window(a.platform, LOGIN[a.platform])
        print("A browser window is open: the owner signs in there (the test account, or with --own-account their own), then closes the window.")
        if a.platform == "instagram":  # the window goes through this process
            D.wait("the window", lambda: windows_of(profile("instagram")), 30, 1)
            D.wait("the window closed", lambda: not windows_of(profile("instagram")), 1500, 2)
        return 0
    out = Path(a.out)
    if a.dry_run and out == D.HERE / "videos" / "real":
        ap.error("--dry-run needs its own --out folder")
    return D.main(["--only", a.platform, "--out", str(out), "--timeout", "1700"],
                  consent=Consent(a.platform, a.dry_run, a.wait, a.own_account, Path(a.file).name,
                                  a.keep_connected))


if __name__ == "__main__":
    sys.exit(main())
