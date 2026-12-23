"""Record the platform-approval demo videos (TikTok audit, Meta App Review, Google OAuth verification).

    .venv/Scripts/python docs/platform-approval/record_demos.py [--only tiktok,instagram,google] [--keep] [--timeout 1500]

What it does (screencast.md has the storyboard, google.md the YouTube reasons):

1. checks that no game runs (scripts/game_guard.py, CLAUDE.md rule 5),
2. starts ClipShift (cli.py serve) on a FRESH throwaway settings folder, English UI, and lets it make the
   built-in sample project (the synthetic "Neon Drift" stream: an ffmpeg-drawn game, a computer voice, no
   third-party content). In this throwaway copy only, the sample flag is dropped so its clips may be shared,
3. points the app at local fake servers instead of TikTok / Instagram / Google (backend/tests/fake_platforms.py,
   fake_youtube.py) with ClipShift' own TikTok / Instagram apps switched on (official.py:
   SHARKYCLIPS_OFFICIAL_API), as if the official keys were approved. The consent screens are local stand-ins
   that list the real scopes; every stand-in page carries a "Demo recording" tag, so nobody mistakes it for
   the platform's own page. The Instagram relay is the website's real connect/instagram.html,
4. drives Microsoft Edge (record_demos.mjs, Playwright, 1920x1080) through Connect -> consent -> clip ->
   Share -> shared -> numbers -> Disconnect, with captions and a visible pointer,
5. writes docs/platform-approval/videos/<name>.mp4 (H.264, 1080p, no sound, small enough for the forms).

Nothing real is contacted and nothing is posted anywhere. Hard limit: --timeout seconds (default 25 min).
Only processes it started itself are stopped (by PID), only its own temp folder is removed (safe_delete).
"""

from __future__ import annotations

import argparse
import http.client
import http.server
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from html import escape
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND / "tests"))
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "docs" / "demo"))
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SCENARIOS = ("tiktok", "instagram", "google")


def log(msg: str) -> None:
    print(f"[demos {time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ------------------------------------------------------------------ consent stand-ins + pass-through

TAG = ('<div class="demo-tag">Demo recording &middot; a local test server shows this page in place of '
       '{who}\'s own page &middot; the scopes are the ones ClipShift asks for</div>')
CSS = """
*{box-sizing:border-box}body{margin:0;font:16px/1.5 "Segoe UI",system-ui,sans-serif;background:%(bg)s;color:%(fg)s;
min-height:100vh;display:flex;flex-direction:column;align-items:center}
.demo-tag{align-self:stretch;background:#fff3c4;color:#5a4500;font-size:13px;padding:6px 14px;text-align:center}
.card{margin:8vh 0 0;width:min(460px,92vw);background:%(card)s;border-radius:14px;padding:34px 34px 28px;
box-shadow:0 8px 40px rgba(0,0,0,.18)}
h1{font-size:22px;margin:0 0 6px;line-height:1.3}.sub{color:%(muted)s;margin:0 0 20px;font-size:14px}
.who{display:flex;align-items:center;gap:12px;padding:12px 0;border-top:1px solid %(line)s;border-bottom:1px solid %(line)s;margin-bottom:18px}
.av{width:40px;height:40px;border-radius:50%%;background:%(accent)s;color:#fff;display:grid;place-items:center;font-weight:700}
ul{list-style:none;padding:0;margin:0 0 22px}li{padding:10px 0;border-bottom:1px solid %(line)s;font-size:15px}
li code{display:block;color:%(muted)s;font-size:12.5px}
.btns{display:flex;gap:12px;justify-content:flex-end}
button,.btn{font:600 15px "Segoe UI",system-ui;border-radius:8px;padding:10px 22px;cursor:pointer;border:1px solid %(line)s;
background:transparent;color:%(fg)s;text-decoration:none}
.go{background:%(accent)s;border-color:%(accent)s;color:#fff}
.small{font-size:12.5px;color:%(muted)s;margin-top:16px}
.acct{display:flex;align-items:center;gap:12px;padding:12px;border:1px solid %(line)s;border-radius:10px;margin:8px 0;cursor:pointer;text-decoration:none;color:inherit}
"""
LOOK = {
    "tiktok": {"bg": "#f1f1f2", "fg": "#161823", "card": "#fff", "muted": "#6b6d76", "line": "#e3e3e6", "accent": "#fe2c55"},
    "instagram": {"bg": "#fafafa", "fg": "#262626", "card": "#fff", "muted": "#737373", "line": "#dbdbdb", "accent": "#0095f6"},
    "google": {"bg": "#f0f4f9", "fg": "#1f1f1f", "card": "#fff", "muted": "#5e5e5e", "line": "#e0e3e7", "accent": "#0b57d0"},
}
TT_SCOPES = {"user.info.basic": "Read your profile info (avatar, display name)",
             "video.upload": "Share content as a draft to your TikTok account",
             "video.publish": "Post content to TikTok"}
IG_SCOPES = {"instagram_basic": "Access your profile info (username, profile picture)",
             "instagram_content_publish": "Publish Reels to your account",
             "instagram_manage_insights": "Read insights (views) of your media"}
GOOGLE_SCOPES = {"https://www.googleapis.com/auth/youtube": "Manage your YouTube account"}


AUTO_JS = "<script>setTimeout(() => document.querySelector('#account,.go').click(), 5000)</script>"


def page(kind: str, title: str, body: str) -> bytes:
    who = {"tiktok": "TikTok", "instagram": "Instagram", "google": "Google"}[kind]
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title>'
            f"<style>{CSS % LOOK[kind]}</style></head><body>{TAG.format(who=who)}"
            f'<main class="card">{body}</main>{AUTO_JS if AUTO else ""}</body></html>').encode("utf-8")


class Front:
    """A small HTTP server in front of a fake platform: it shows the consent stand-ins and passes every
    other request through unchanged (the app's real API code talks to the fake behind it)."""

    def __init__(self, upstream: str, routes):
        self.upstream = urllib.parse.urlsplit(upstream)
        self.routes = routes
        front = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _go(self, method: str):
                u = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                hit = front.routes(method, u.path, q, self)
                if hit is not None and self.headers.get(RECORDER_HEADER) != RECORDER_KEY:
                    # only the recording browser may see / answer a stand-in page: never another browser
                    hit = 403, {"Content-Type": "text/plain"}, b"Only the demo recorder may open this page."
                if hit is not None:
                    code, headers, data = hit
                    self.send_response(code)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else None
                conn = http.client.HTTPConnection(front.upstream.hostname, front.upstream.port, timeout=60)
                hdrs = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection")}
                conn.request(method, self.path, body=raw, headers=hdrs)
                r = conn.getresponse()
                data = r.read()
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                conn.close()

            def do_GET(self):  # noqa: N802
                self._go("GET")

            def do_POST(self):  # noqa: N802
                self._go("POST")

            def do_PUT(self):  # noqa: N802
                self._go("PUT")

            def do_DELETE(self):  # noqa: N802
                self._go("DELETE")

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


RECORDER_HEADER = "X-Demo-Recorder"
RECORDER_KEY = secrets.token_hex(16)
PICTURE = b""  # main(): picture()
AUTO = False  # record_real.py --dry-run: the stand-in page presses its own button


def html(data: bytes) -> tuple[int, dict, bytes]:
    return 200, {"Content-Type": "text/html; charset=utf-8"}, data


def redirect(url: str) -> tuple[int, dict, bytes]:
    return 302, {"Location": url}, b""


def platform_routes(fake):
    """TikTok's /v2/auth/authorize/, Meta's /dialog/oauth (Unified Login) and the website relay page."""
    relay = (REPO / "docs/site/connect/instagram.html").read_bytes()

    def routes(method, path, q, h):
        if path == "/v2/auth/authorize/" and method == "GET":
            scopes = [s for s in (q.get("scope") or "").split(",") if s]
            items = "".join(f"<li>{escape(TT_SCOPES.get(s, s))}<code>{escape(s)}</code></li>" for s in scopes)
            ok = path + "approve?" + urllib.parse.urlencode(q)
            no = q["redirect_uri"] + "?" + urllib.parse.urlencode({"error": "access_denied", "state": q.get("state", "")})
            return html(page("tiktok", "TikTok - Authorize ClipShift", (
                '<h1>ClipShift would like to access your TikTok account</h1>'
                '<p class="sub">Desktop app &middot; utkualsir.github.io/sharkyclips-site</p>'
                '<div class="who"><span class="av">D</span><span><b>demo creator</b><br>'
                '<span class="sub">@democreator</span></span></div>'
                f"<ul>{items}</ul>"
                f'<div class="btns"><a class="btn" href="{escape(no)}">Cancel</a>'
                f'<form method="post" action="{escape(ok)}"><button class="go" id="authorize">Authorize</button></form></div>'
                '<p class="small">You can remove this access at any time in ClipShift (Disconnect) or in '
                "TikTok's settings.</p>")))
        if path == "/v2/auth/authorize/approve" and method == "POST":
            code = "TTCODE" + secrets.token_hex(6)
            fake.state["codes"][code] = q.get("code_challenge")
            return redirect(q["redirect_uri"] + "?" + urllib.parse.urlencode(
                {"code": code, "state": q.get("state", ""), "scopes": q.get("scope", "")}))
        if path == "/dialog/oauth" and method == "GET":
            scopes = list(IG_SCOPES)  # the configuration (config_id) names them, not the link
            items = "".join(f"<li>{escape(IG_SCOPES.get(s, s))}<code>{escape(s)}</code></li>" for s in scopes)
            ok = "/dialog/oauth/allow?" + urllib.parse.urlencode(q)
            no = q["redirect_uri"] + "?" + urllib.parse.urlencode({"error": "access_denied", "state": q.get("state", "")})
            return html(page("instagram", "Facebook Login for Business - ClipShift", (
                "<h1>Allow ClipShift to access your Instagram account?</h1>"
                '<div class="who"><span class="av">D</span><span><b>democreator48</b><br>'
                '<span class="sub">Professional account &middot; Creator</span></span></div>'
                f"<p class=\"sub\">ClipShift will be able to:</p><ul>{items}</ul>"
                f'<div class="btns"><a class="btn" href="{escape(no)}">Cancel</a>'
                f'<form method="post" action="{escape(ok)}"><button class="go" id="allow">Allow</button></form></div>'
                '<p class="small">You can remove this access at any time in ClipShift (Disconnect) or in '
                "Instagram's settings (Apps and websites).</p>")))
        if path == "/dialog/oauth/allow" and method == "POST":
            code = "IGCODE" + secrets.token_hex(6)
            fake.state["fb_codes"][code] = True
            fake.state["fb_pages"] = "assigned"
            return redirect(q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q.get("state", "")}))
        if path == "/demo/avatar.png" and method == "GET":
            if RECORDER_KEY:
                h.headers[RECORDER_HEADER] = RECORDER_KEY  # the app itself fetches the picture
            return 200, {"Content-Type": "image/png"}, PICTURE
        if path == "/relay/instagram" and method == "GET":
            return html(relay)
        return None

    return routes


def google_routes():
    def routes(method, path, q, h):
        if method == "POST" and path == "/accounts/o/oauth2/v2/auth/allow":
            return redirect("/accounts/o/oauth2/v2/auth?" + urllib.parse.urlencode({**q, "_choice": "allow"}))
        if method != "GET" or path != "/accounts/o/oauth2/v2/auth" or q.get("_choice"):
            return None
        step = q.pop("_step", "")
        if step != "consent":
            nxt = path + "?" + urllib.parse.urlencode({**q, "_step": "consent"})
            return html(page("google", "Sign in - Google Accounts", (
                "<h1>Choose an account</h1><p class=\"sub\">to continue to <b>ClipShift</b></p>"
                f'<a class="acct" id="account" href="{escape(nxt)}"><span class="av">N</span>'
                "<span><b>Neon Drift</b><br><span class=\"sub\">neondrift.demo@example.com</span></span></a>"
                '<p class="small">ClipShift does not ask for your email address or contacts.</p>')))
        scopes = [s for s in (q.get("scope") or "").split() if s]
        items = "".join(f"<li>{escape(GOOGLE_SCOPES.get(s, s))}<code>{escape(s)}</code></li>" for s in scopes)
        ok = path + "/allow?" + urllib.parse.urlencode(q)
        no = path + "?" + urllib.parse.urlencode({**q, "_choice": "deny"})
        return html(page("google", "Sign in - Google Accounts", (
            "<h1>ClipShift wants access to your Google Account</h1>"
            '<p class="sub">neondrift.demo@example.com</p>'
            f"<p>This will allow ClipShift to:</p><ul>{items}</ul>"
            "<p class=\"small\">Make sure you trust ClipShift. See ClipShift' "
            "<a href=\"https://utkualsir.github.io/sharkyclips-site/privacy.html\">Privacy Policy</a> and "
            "<a href=\"https://utkualsir.github.io/sharkyclips-site/terms.html\">Terms of Service</a>. You can "
            "remove this access at any time in your Google Account.</p>"
            f'<div class="btns"><a class="btn" id="deny" href="{escape(no)}">Cancel</a>'
            f'<form method="post" action="{escape(ok)}"><button class="go" id="allow">Allow</button></form></div>')))

    return routes


# ------------------------------------------------------------------ the app server


def get(app: str, path: str, token: str | None = None, body: dict | None = None, method: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(app + path, data=data, method=method or ("POST" if data is not None else "GET"))
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-ClipShift-Token", token)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def token_of(app: str) -> str:
    with urllib.request.urlopen(app + "/", timeout=30) as r:
        text = r.read().decode("utf-8")
    return text.split('name="sharkyclips-token" content="', 1)[1].split('"', 1)[0]


def wait(what: str, fn, timeout: float, every: float = 2.0):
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


class Server:
    def __init__(self, env: dict, port: int, logf: Path):
        self.env, self.port, self.logf = env, port, logf
        self.proc: subprocess.Popen | None = None
        self.app = f"http://127.0.0.1:{port}"

    def start(self) -> None:
        out = open(self.logf, "a", encoding="utf-8")  # noqa: SIM115 - lives as long as the server
        self.proc = subprocess.Popen([sys.executable, str(BACKEND / "cli.py"), "serve", "--no-browser", "--port",
                                      str(self.port)], env=self.env, cwd=str(BACKEND), stdout=out,
                                     stderr=subprocess.STDOUT, creationflags=FLAGS)
        log(f"server PID {self.proc.pid} on port {self.port}")
        wait("server up", lambda: get(self.app, "/api/app").get("version"), 120, 0.5)

    def stop(self) -> None:
        """Stop the server this script started, by its own PID (CLAUDE.md rule 6)."""
        p, self.proc = self.proc, None
        if p is None or p.poll() is not None:
            return
        log(f"stopping server PID {p.pid}")
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, creationflags=FLAGS)
        else:
            p.terminate()
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()


def ff(*args: str, timeout: float = 600) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True, creationflags=FLAGS,
                   timeout=timeout)


def to_mp4(src: Path, dst: Path, cuts: list[list], clips: dict[str, Path] | None = None) -> None:
    """The recording (VP8 webm, 1920x1080) -> H.264 MP4 the review forms take (no sound, small). cuts: the
    long waits (the post going out on the next publish-loop round) are left out; the caption says so. A cut
    with a third part ("consent") gets that clip in its place (record_real.py: the real consent window)."""
    same = "fps=30,scale=1920:1080:flags=lanczos,setsar=1,format=yuv420p"
    clips = clips or {}
    inputs, parts, names, start = ["-i", str(src)], "", [], 0.0

    def add(part: str) -> None:
        nonlocal parts
        names.append(f"[k{len(names)}]")
        parts += f"{part}{same}{names[-1]};"

    for cut in sorted(cuts, key=lambda c: c[0]):
        add(f"[0:v]trim={start:.2f}:{cut[0]:.2f},setpts=PTS-STARTPTS,")
        if len(cut) > 2:
            inputs += ["-i", str(clips[cut[2]])]
            add(f"[{len(inputs) // 2 - 1}:v]setpts=PTS-STARTPTS,")
        start = cut[1]
    add(f"[0:v]trim=start={start:.2f},setpts=PTS-STARTPTS,")
    graph = f"{parts}{''.join(names)}concat=n={len(names)}:v=1:a=0[v]"
    ff(*inputs, "-filter_complex", graph, "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "slow",
       "-crf", "26", "-tune", "stillimage", "-movflags", "+faststart", str(dst))


def make_sample(srv: Server, home: Path) -> str:
    """The built-in sample (synthetic Neon Drift stream) -> a project with rendered clips, shareable in this
    throwaway copy only."""
    tok = token_of(srv.app)
    get(srv.app, "/api/easy/sample", tok, {})

    def ready():
        projects = get(srv.app, "/api/easy/projects")
        items = projects.get("projects") if isinstance(projects, dict) else projects
        for p in items or []:
            v = get(srv.app, f"/api/easy/projects/{p['id']}")
            done = [c for c in v.get("clips") or [] if (c.get("render") or {}).get("has_video")]
            busy = [j for j in get(srv.app, "/api/jobs") if j["status"] in ("queued", "running")]
            if v.get("state") == "ready" and len(done) >= 2 and not busy:
                return p["id"]
        return None

    pid = wait("sample clips rendered", ready, 900, 3)
    log(f"sample project {pid} ready")
    srv.stop()
    from sharkyclips import project as PR

    os.environ["SHARKYCLIPS_HOME"] = str(home)
    meta_path = PR.project_for_id(pid).dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.update(sample=False, title="Neon Drift - Friday ranked night")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return pid


def picture() -> bytes:
    """The demo channel's profile picture (drawn here: no third-party content)."""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (200, 200), "#1b1140")
    d = ImageDraw.Draw(im)
    for i in range(100):
        d.ellipse((i, i, 200 - i, 200 - i), fill=(40 + i, 20 + i // 2, 120 + i))
    d.line([(66, 146), (66, 56), (134, 146), (134, 56)], fill="#4df3ff", width=18, joint="curve")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def channel_videos(yt) -> None:
    """Older videos of the demo channel, so "Channel style" has something to read."""
    names = ["How did that shot even land?!", "One life left and no plan", "We were NOT supposed to win this",
             "The quietest clutch of the night", "He looked away for one second", "Never trust a smoke grenade",
             "This was plan B, I promise", "The comeback nobody asked for"]
    for i, name in enumerate(names):
        day = time.strftime("%Y-%m-%dT18:00:00Z", time.gmtime(time.time() - (70 - 7 * i) * 86400))
        yt.videos[f"DEMO{i}"] = {
            "snippet": {"title": name, "categoryId": "20", "publishedAt": day, "tags": ["neon drift", "ranked"],
                        "description": "Friday ranked night on Neon Drift.\n\n#neondrift #shorts"},
            "status": {"privacyStatus": "public"},
            "statistics": {"viewCount": str(900 + 410 * i), "likeCount": str(60 + 9 * i)},
            "contentDetails": {"duration": "PT28S"}}


def youtube_state(app: str, pid: str) -> list[dict]:
    """The YouTube state of every clip on the share board."""
    clips = get(app, f"/api/share/{pid}").get("clips") or []
    return [p for c in clips for k, p in (c.get("posts") or {}).items() if k == "youtube"]


def wait_uploaded(app: str, pid: str, timeout: float = 420) -> None:
    wait("the planned clip on YouTube", lambda: any(p.get("status") == "scheduled" and p.get("url")
                                                   for p in youtube_state(app, pid)), timeout)


def wait_cancelled(app: str, pid: str, timeout: float = 120) -> None:
    wait("the planned clip cancelled", lambda: not any(p.get("url") for p in youtube_state(app, pid)), timeout)


def drive(name: str, info: dict, needs: dict, left: float) -> tuple[Path, list]:
    """Run the browser half. It prints "NEED <what> [detail]" for the things only this side can do and waits
    for "OK" (or the reason it can't go on). Returns the recording and the cuts for to_mp4."""
    proc = subprocess.Popen(["node", str(HERE / "record_demos.mjs"), name, json.dumps(info)], cwd=str(REPO),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", creationflags=FLAGS)
    stop = threading.Timer(max(60, left), proc.kill)
    stop.start()
    cuts: list = []
    film = None
    try:
        for line in proc.stdout:
            line = line.rstrip()
            print("   " + (line.split("?")[0] + "?..." if line.startswith("NEED consent") else line), flush=True)
            if line.startswith("VIDEO "):
                film = Path(line[6:])
            if line.startswith("CUTS "):
                cuts = json.loads(line[5:])
            if line.startswith("NEED "):
                what, _, detail = line[5:].partition(" ")
                try:
                    needs[what](detail)
                    reply = "OK"
                except Exception as exc:  # noqa: BLE001 - the browser half ends the recording with this reason
                    reply = str(exc).replace("\n", " ")[:300] or type(exc).__name__
                proc.stdin.write(reply + "\n")
                proc.stdin.flush()
        if proc.wait(timeout=60) != 0:
            raise RuntimeError(f"record_demos.mjs {name} failed (see the lines above)")
    finally:
        stop.cancel()
        if proc.poll() is None:
            proc.kill()
    return film, cuts


def fresh(root: Path, home: Path, ws: Path) -> None:
    """Every video starts from the same state: just after the sample was made, nothing connected, nothing
    shared. The app is stopped while this runs; all of it is inside this script's own throwaway folder."""
    from safe_delete import safe_rmtree

    snap = root / "pristine"
    if not snap.is_dir():
        shutil.copytree(home, snap / "home")
        shutil.copytree(ws, snap / "workspace")
        return
    for live, saved in ((home, snap / "home"), (ws, snap / "workspace")):
        safe_rmtree(live)
        shutil.copytree(saved, live)


def main(argv: list[str] | None = None, consent=None) -> int:
    """consent: record_real.Consent = the platform's own consent page (its `dry` = still the fake servers)."""
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(SCENARIOS))
    ap.add_argument("--out", default=str(HERE / "videos"))
    ap.add_argument("--port", type=int, default=8141)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--timeout", type=float, default=1500.0)
    ap.add_argument("--root", help="reuse a folder an earlier --keep run left (debugging: the sample is made once)")
    args = ap.parse_args(argv)
    only = [s for s in args.only.split(",") if s]
    assert all(s in SCENARIOS for s in only), only

    import game_guard

    if game_guard.check("the approval demo videos (sample renders + browser recording)") != 0:
        return 3
    from fake_platforms import FakePlatforms
    from fake_youtube import FakeYouTube
    from safe_delete import safe_rmtree

    t0 = time.time()
    reuse = bool(args.root)
    root = Path(args.root) if reuse else Path(tempfile.mkdtemp(prefix="sharkyclips-demos-"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    home, ws, stage = root / "home", root / "workspace", root / "stage"
    for d in (home, ws, stage):
        d.mkdir(parents=True, exist_ok=True)
    # the laughter model (~10 MB) is copied when this PC has it: a slow download once held the sample up for 15 min
    have, copy = Path.home() / ".sharkyclips" / "models" / "ced-mini", home / "models" / "ced-mini"
    if have.is_dir() and not copy.exists():
        shutil.copytree(have, copy, ignore=shutil.ignore_patterns("*.part"))
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    cfg_path = home / "config.json"
    old = json.loads(cfg_path.read_text(encoding="utf-8")) if reuse and cfg_path.is_file() else {}
    cfg_path.write_text(json.dumps({**old, **{
        "workspace_dir": str(ws), "onboarding_done": True, "ui_mode": "easy", "ui_language": "en",
        "content_language": "en", "seen_version": version, "updates_seen": [version], "easy_tour_done": True,
        "ui_simple_flow": True, "auto_analyze": False, "ig_paused_at": 1.0,
        "full_upload_default": False}}), encoding="utf-8")
    real = consent is not None and not consent.dry
    keys = root / "official_apps.json"
    keys.write_text(json.dumps({"tiktok": {"client_key": "sbawdemo0000", "client_secret": "demo"},
                                "reels": {"app_id": "100000000000000", "app_secret": "demo"}}), encoding="utf-8")
    google_client = root / "google_client.json"
    google_client.write_text(json.dumps({"installed": {"client_id": "100000000000-demo.apps.googleusercontent.com",
                                                       "client_secret": "demo", "project_id": "sharkyclips"},
                                         "verification": "production", "user_cap": 100}), encoding="utf-8")

    # The app opens the platform page with Python's webbrowser, which ignores SHARKYCLIPS_NO_BROWSER and, when
    # a BROWSER command FAILS, falls back to the default browser. So BROWSER is a command that succeeds and only
    # notes the URL: nothing opens in the owner's real browser; the recorder opens the URL from the API answer.
    refuse = root / "no_browser.py"
    refuse.write_text("import sys\nopen(sys.argv[0] + '.log', 'a').write(sys.argv[-1] + '\\n')\n", encoding="utf-8")
    no_browser = f'"{Path(sys.executable).as_posix()}" "{refuse.as_posix()}" %s'
    fake = FakePlatforms()
    fake.state["privacy_options"] = ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"]
    fake.state["tt_processing_polls"] = 2
    fake.state["ig_processing_polls"] = 2
    yt = FakeYouTube()
    yt.channel_names = ["Neon Drift"]
    yt.auth_page = True
    yt_base = yt.start()
    channel_videos(yt)
    pf_front = Front(fake.url, platform_routes(fake))
    g_front = Front(yt_base, google_routes())
    global PICTURE, RECORDER_KEY, AUTO
    if consent is not None and consent.dry:
        RECORDER_KEY, AUTO = None, True  # the plain window shows the stand-ins, and they press their own button
    PICTURE = picture()
    fake.state["avatar_url"] = f"{pf_front.url}/demo/avatar.png"
    yt.avatar = fake.state["avatar_url"]
    env = {**os.environ, "SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1",
           "SHARKYCLIPS_DOWNLOADS": str(root / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(root / "queue"),
           "SHARKYCLIPS_NO_BROWSER": "1", "SHARKYCLIPS_NO_KEYCHAIN": "1", "SHARKYCLIPS_SUPERVISED": "1",
           "SHARKYCLIPS_LOL_EVENTS": "0", "SHARKYCLIPS_LOL_DEFAULT_PORT": "0", "SHARKYCLIPS_STUCK_GAMES": "0",
           "SHARKYCLIPS_YTDLP_AUTOUPDATE": "0", "SHARKYCLIPS_VOD_COOKIES": "none", "SHARKYCLIPS_VOD_CAPTURE": "0",
           "SHARKYCLIPS_OFFICIAL_API": "tiktok,reels", "SHARKYCLIPS_OFFICIAL_APPS": str(keys),
           "SHARKYCLIPS_OFFICIAL_RELAY": f"{pf_front.url}/relay/instagram",
           "SHARKYCLIPS_TIKTOK_ENDPOINT": pf_front.url, "SHARKYCLIPS_IG_ENDPOINT": pf_front.url,
           "SHARKYCLIPS_FB_ENDPOINT": pf_front.url, "SHARKYCLIPS_YT_ENDPOINT": g_front.url,
           "SHARKYCLIPS_SHARED_CLIENT": str(google_client), "SHARKYCLIPS_ASSIST_DEFAULT": "assist",
           "BROWSER": no_browser, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    if real:  # the real platforms, with the owner's own app keys (read there, never copied or printed)
        for k in ("TIKTOK_ENDPOINT", "IG_ENDPOINT", "FB_ENDPOINT", "YT_ENDPOINT", "OFFICIAL_RELAY"):
            env.pop(f"SHARKYCLIPS_{k}")
            os.environ.pop(f"SHARKYCLIPS_{k}", None)
        env["SHARKYCLIPS_SHARED_CLIENT" if only == ["google"] else "SHARKYCLIPS_OFFICIAL_APPS"] = str(consent.keys)
        env["SHARKYCLIPS_OFFICIAL_API"] = {"tiktok": "tiktok", "instagram": "reels"}.get(only[0], "")
    # this process too (signed_out() revokes tokens): only ever the fake servers
    os.environ.update({k: v for k, v in env.items() if k.startswith("SHARKYCLIPS_")})
    srv = Server(env, args.port, root / "server.log")
    ok = False
    try:
        srv.start()
        pid = make_sample(srv, home)
        made = []
        for name in only:
            left = args.timeout - (time.time() - t0)
            if left < 120:
                raise TimeoutError("out of time before " + name)
            fresh(root, home, ws)
            srv.start()
            vdir = stage / name
            if vdir.exists():
                safe_rmtree(vdir)
            info = {"header": [RECORDER_HEADER, RECORDER_KEY], "app": srv.app, "pid": pid, "out": str(vdir), "privacy": (REPO / "docs/site/privacy.html").as_uri(),
                    "home": str(home), "real": consent is not None,
                    "keepConnected": bool(consent and consent.keep_connected)}
            log(f"recording {name}")

            def numbers(_detail: str) -> None:
                """The posted clip's numbers on the fake platform, then an app restart: the views are fetched on
                the first publish-loop tick (a real platform has its own numbers)."""
                srv.stop()
                srv.start()
                ups = next(ws.glob("*/platform_uploads.json"))
                wait("the views read from the platform", lambda: '"views"' in ups.read_text(encoding="utf-8"), 150, 2)

            webm, cuts = drive(name, info, {"numbers": numbers, "uploaded": lambda _d: wait_uploaded(srv.app, pid),
                                      "cancelled": lambda _d: wait_cancelled(srv.app, pid),
                                      "consent": lambda url: consent.film(srv.app, url, stage / "consent")}, left)
            dst = out / ((consent.file if consent else "") or f"sharkyclips-{name}-demo.mp4")
            to_mp4(webm, dst, cuts, consent.clips if consent else None)
            made.append(dst)
            srv.stop()
        for f in made:
            log(f"{f}: {f.stat().st_size / 1e6:.1f} MB")
        ok = True
        return 0
    finally:
        if consent is not None:
            consent.sign_out(srv)
        srv.stop()
        pf_front.close()
        g_front.close()
        fake.close()
        yt.stop()
        if real and not ok and any(stage.rglob("*.webm")):  # the footage only, never the folder with the token
            kept = out / f"failed-{time.strftime('%Y%m%d-%H%M%S')}"
            shutil.copytree(stage, kept)
            log(f"kept the footage: {kept}")
        if (args.keep or reuse or not ok) and not real:  # a real run's folder may hold a token: always deleted
            log(f"kept the throwaway folder: {root}")
        else:
            safe_rmtree(root)


if __name__ == "__main__":
    sys.exit(main())
