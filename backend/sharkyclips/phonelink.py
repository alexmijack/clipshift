"""Photos from the phone, the finished video to the phone (1.2.118): a QR code, the same Wi-Fi, nothing to install.

While the QR code is on the screen (and only then) a tiny server of its own listens on this computer's address in the home
network. It is not the app: it knows one page and one job (take photos for ONE video, or hand out ONE video), never
anything else. Nothing goes through the internet.

  the link   http://<this computer>/t/<128 random bits>; valid LIFE_S seconds, until the dialog is closed, or for nobody
             but the first phone that does something with it
  the page   plain HTML in the language of the app, works in every phone browser. Home networks have no https, so there is
             no Web Share and no clipboard API: files are saved by a normal download, text is copied the old way

Phones open Instagram / TikTok through their own links (unofficial, they may change): when the app isn't there, its web
page opens.
"""

from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import config, slideshow as S
from .errors import ClipShiftError
from .project import Project

LIFE_S = 25 * 60
BUSY = 12  # connections at the same time
VIRTUAL = re.compile(r"vethernet|virtual|vmware|vbox|docker|wsl|hyper-v|tailscale|zerotier|wireguard|openvpn|tap|tun|vpn|loopback|^br-|^veth|^utun", re.I)


def lan_ip() -> str | None:
    """This computer's address in the home network (None = no network, or only a VPN)."""
    forced = os.environ.get("SHARKYCLIPS_PHONE_LINK_IP")  # tests
    if forced is not None:
        return forced or None
    import psutil

    try:
        up = {k for k, v in psutil.net_if_stats().items() if v.isup}
        found = [a.address for k, v in psutil.net_if_addrs().items() if k in up and not VIRTUAL.search(k)
                 for a in v if a.family == socket.AF_INET]
    except (OSError, RuntimeError):
        return None
    home = []
    for a in found:
        ip = ipaddress.ip_address(a)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local:
            home.append(a)
    if not home:
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent: it only picks the network the computer really uses
            route = s.getsockname()[0]
    except OSError:
        route = ""
    return route if route in home else sorted(home, key=lambda a: not a.startswith("192.168."))[0]


def qr(text: str) -> dict:
    """{"size", "path"}: the code as one SVG path, with its empty margin."""
    import cv2

    m = cv2.QRCodeEncoder_create().encode(text)
    dark = [(x, y) for y, row in enumerate(m) for x, v in enumerate(row) if v < 128]
    x0, y0, x1 = min(x for x, _ in dark), min(y for _, y in dark), max(x for x, _ in dark)
    return {"size": x1 - x0 + 9, "path": "".join(f"M{x - x0 + 4} {y - y0 + 4}h1v1h-1z" for x, y in dark)}


# ===================================================================== one link


class Link:
    def __init__(self, project: Project, what: str, files: dict | None = None):
        self.project, self.what, self.files = project, what, files or {}
        self.lang = str(config.get("ui_language") or "en")
        self.token = secrets.token_urlsafe(16)
        self.keys: set[str] = set()
        self.owner: str | None = None  # the phone that did something first
        self.state = {"seen": False, "received": 0, "failed": [], "expected": 0, "finished": False, "saved": False, "copied": False,
                      "opened": []}
        self.lock = threading.Lock()
        self.room = threading.BoundedSemaphore(BUSY)
        self.ends = time.monotonic() + LIFE_S
        self.active = 0
        ip = lan_ip()
        if not ip:
            raise ClipShiftError("This computer isn't in a home network.", "Connect it to the same Wi-Fi as the phone.", code="no_network")
        link = self

        class Handler(_Handler):
            pass

        Handler.link = link
        try:
            self.server = _Server((ip, 0), Handler)
        except OSError:
            raise ClipShiftError("The phone can't reach this computer.", "Connect it to the same Wi-Fi as the phone.",
                                   code="no_network") from None
        self.host = f"{ip}:{self.server.server_address[1]}"
        self.url = f"http://{self.host}/t/{self.token}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.3}, name="phone-link", daemon=True).start()
        threading.Thread(target=self._watch, name="phone-link-end", daemon=True).start()

    def _watch(self) -> None:
        while not self.closed:
            if time.monotonic() > self.ends and not self.active:
                self.close()
            time.sleep(1)

    closed = False

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.server.shutdown()
            self.server.server_close()

    def mine(self, key: str) -> bool:
        """The first phone that does something keeps the link."""
        with self.lock:
            if key not in self.keys or self.closed:
                return False
            if self.owner is None:
                self.owner = key
            return self.owner == key

    def view(self) -> dict:
        with self.lock:
            return {"open": not self.closed, "what": self.what, "url": self.url, "qr": qr(self.url),
                    "left": max(0, round(self.ends - time.monotonic())), **{**self.state, "opened": list(self.state["opened"]),
                                                                            "failed": self.state["failed"][:20]}}


_links: dict[str, Link] = {}
_guard = threading.Lock()


def start(project: Project, what: str, files: dict | None = None) -> dict:
    """A new code for this video; an older one stops working."""
    with _guard:
        for link in list(_links.values()):  # one dialog at a time
            link.close()
        _links.clear()
        _links[project.id] = link = Link(project, what, files)
    return link.view()


def status(project: Project) -> dict:
    link = _links.get(project.id)
    return link.view() if link else {"open": False}


def stop(project: Project) -> dict:
    with _guard:
        link = _links.pop(project.id, None)
    if link:
        link.close()
    return {"open": False}


# ===================================================================== the server


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(self, request, client_address) -> None:  # a phone that goes away is no error
        pass


class _Handler(BaseHTTPRequestHandler):
    link: Link
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "SharkyClips", ""
    timeout = 60

    def log_message(self, *_a) -> None:
        pass

    def _send(self, code: int, body: bytes = b"", kind: str = "text/plain; charset=utf-8", extra: dict | None = None) -> None:
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                     "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data: dict, code: int = 200) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def _no(self, code: int = 404) -> None:
        self.close_connection = True
        try:  # what the phone is still sending (a bit of it): else its browser sees a broken line, not our answer
            left = min(1 << 20, int(self.headers.get("Content-Length") or 0)) if self.command in ("PUT", "POST") else 0
        except ValueError:
            left = 0
        while left > 0 and (chunk := self.rfile.read(min(1 << 16, left))):
            left -= len(chunk)
        self._send(code)

    def _page(self, body: str, script: str = "", extra: dict | None = None, code: int = 200) -> None:
        nonce = secrets.token_urlsafe(12)
        csp = (f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; img-src 'self' data:; media-src 'self'; "
               "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
        rtl = ' dir="rtl"' if self.link.lang == "ar" else ""
        doc = (f'<!doctype html><html lang="{self.link.lang}"{rtl}><head><meta charset="utf-8"><meta name="viewport" '
               f'content="width=device-width,initial-scale=1"><title>SharkyClips</title><style nonce="{nonce}">{CSS}</style></head>'
               f'<body><main>{body}</main><script nonce="{nonce}">{script}</script></body></html>')
        self._send(code, doc.encode("utf-8"), "text/html; charset=utf-8", {"Content-Security-Policy": csp, **(extra or {})})

    # ------------------------------------------------------------------ who asks

    def _path(self) -> list[str] | None:
        """The parts after the secret ("" = the page); None = not ours (answered already)."""
        if self.link.closed:  # over: also for a connection that is still open
            self._no(410)
            return None
        if self.headers.get("Host") != self.link.host:  # another name for this address: not our page
            self._no(403)
            return None
        parts = [p for p in urlsplit(self.path).path.split("/") if p]
        if len(parts) < 2 or parts[0] != "t" or not secrets.compare_digest(parts[1].encode(), self.link.token.encode()):
            time.sleep(0.2)
            self._no()
            return None
        return parts[2:]

    def _run(self, work) -> None:
        if not self.link.room.acquire(timeout=20):
            self._no(503)
            return
        self.link.active += 1
        try:
            work()
        except (ConnectionError, TimeoutError, socket.timeout):
            self.close_connection = True
        finally:
            self.link.active -= 1
            self.link.room.release()

    def do_GET(self) -> None:
        self._run(self._get)

    def do_HEAD(self) -> None:
        self._run(self._get)

    def do_PUT(self) -> None:
        self._run(self._put)

    def do_POST(self) -> None:
        self._run(self._post)

    def _get(self) -> None:
        rest = self._path()
        if rest is None:
            return
        link = self.link
        if not rest:
            m = re.search(r"(?:^|;\s*)sc=([A-Za-z0-9_-]{10,40})", self.headers.get("Cookie") or "")
            key = m.group(1) if m and m.group(1) in link.keys else None
            t = words(link.lang)
            if key is None:
                if link.owner is not None:  # somebody else's phone
                    self._page(f'<div class="card"><h1>{html.escape(t["used"])}</h1><p>{html.escape(t["used_sub"])}</p></div>', code=410)
                    return
                key = secrets.token_urlsafe(12)
                with link.lock:
                    link.keys.add(key)
            link.state["seen"] = True
            cookie = {"Set-Cookie": f"sc={key}; Path=/t/{link.token}; HttpOnly; SameSite=Strict; Max-Age={LIFE_S}"}
            body, script = (photos_page if link.what == "photos" else video_page)(link, t, f"/t/{link.token}/{key}", self.headers.get("User-Agent") or "")
            self._page(body, script, cookie)
            return
        if len(rest) == 2 and rest[0] in link.keys and link.what == "video" and rest[1] in ("video.mp4", "cover.jpg"):
            if rest[1] == "video.mp4" and not link.mine(rest[0]):
                self._no(410)
                return
            self._file(link.files["video" if rest[1] == "video.mp4" else "cover"], rest[1].endswith("mp4"))
            return
        self._no()

    def _file(self, path: Path, video: bool) -> None:
        """A file, also a part of it (iPhones play videos only like that)."""
        size = path.stat().st_size
        a, b, code = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            a = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2)))
            b = min(size - 1, int(m.group(2))) if m.group(1) and m.group(2) else size - 1
            if a > b or a >= size:
                self._send(416, b"", extra={"Content-Range": f"bytes */{size}"})
                return
            code = 206
        save = video and "save=1" in urlsplit(self.path).query
        self.send_response(code)
        heads = {"Content-Type": "video/mp4" if video else "image/jpeg", "Content-Length": str(b - a + 1), "Accept-Ranges": "bytes",
                 "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
        if code == 206:
            heads["Content-Range"] = f"bytes {a}-{b}/{size}"
        if save:
            heads["Content-Disposition"] = f"attachment; filename=\"video.mp4\"; filename*=UTF-8''{quote(self.link.files['name'])}"
        for k, v in heads.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(a)
            left = b - a + 1
            while left:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    return
                self.wfile.write(chunk)
                left -= len(chunk)
        if save and b == size - 1:  # the phone has all of it
            self.link.state["saved"] = True
            _remember(self.link.project)

    def _key(self, rest: list[str], last: str) -> bool:
        if len(rest) != 2 or rest[1] != last:
            self._no()
            return False
        if not self.link.mine(rest[0]):
            self._no(410)
            return False
        return True

    def _put(self) -> None:
        rest = self._path()
        if rest is None or not self._key(rest, "photo"):
            return
        link = self.link
        try:
            length = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            length = -1
        if link.what != "photos" or length <= 0 or length > S.MAX_PHOTO_BYTES:
            self._no(413)
            return
        q = parse_qs(urlsplit(self.path).query)
        name = Path(unquote((q.get("name") or ["photo.jpg"])[0]).replace("\\", "/")).name[:160] or "photo.jpg"
        try:
            modified = float((q.get("modified") or ["0"])[0]) or None
        except ValueError:
            modified = None
        part = S.new_part(link.project, name)
        try:
            left = length
            with open(part, "wb") as f:
                while left:
                    chunk = self.rfile.read(min(1 << 18, left))
                    if not chunk:
                        raise ConnectionError
                    f.write(chunk)
                    left -= len(chunk)
            S.add_photo(link.project, name, part, modified, batch=f"phone-{link.token[:8]}")
            with link.lock:
                link.state["received"] += 1
            self._json({"ok": True})
        except ClipShiftError as exc:
            if exc.code != "photo_twice":  # it is there already: nothing is missing
                with link.lock:
                    link.state["failed"].append({"name": name, "code": exc.code})
            self._json({"ok": exc.code == "photo_twice", "code": exc.code})
        finally:
            part.unlink(missing_ok=True)  # this upload's own part file

    def _post(self) -> None:
        rest = self._path()
        if rest is None or not self._key(rest, "event"):
            return
        try:
            length = min(400, int(self.headers.get("Content-Length") or 0))
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = {}
        what, st = str(body.get("what") or ""), self.link.state
        with self.link.lock:
            if what == "begin":
                st["expected"] += max(0, min(S.MAX_PHOTOS, int(body.get("n") or 0)))
                st["finished"] = False
            elif what == "end":
                st["finished"] = True
            elif what == "copied":
                st["copied"] = True
            elif what in ("instagram", "tiktok") and what not in st["opened"]:
                st["opened"].append(what)
        self._json({"ok": True})


def _remember(project: Project) -> None:
    """The video is on the phone (the last screen says so, also tomorrow)."""
    with S.lock(project):
        data = S.load(project)
        data["phone_sent"] = S._now()
        S.save(project, data)


# ===================================================================== the pages

CSS = """
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:#f3f6f9;color:#12212f;font:20px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:560px;margin:0 auto;padding:20px 18px 60px}
h1{font-size:28px;line-height:1.25;margin:8px 0 12px}p{margin:0 0 16px}
.card{background:#fff;border:1px solid #d3dde6;border-radius:18px;padding:22px;margin:0 0 18px}
.btn{display:block;width:100%;min-height:64px;border:0;border-radius:16px;background:#0b5fa5;color:#fff;font-weight:700;font-size:22px;line-height:1.25;
font-family:inherit;padding:16px;text-align:center;text-decoration:none;cursor:pointer}
.btn.two{background:#fff;color:#0b4f8a;border:2px solid #0b5fa5}.btn:focus-visible{outline:4px solid #f2b705;outline-offset:3px}
.btn.ok{background:#17693a;border-color:#17693a;color:#fff}
.num{display:inline-block;width:38px;height:38px;border-radius:50%;background:#12212f;color:#fff;font-weight:700;text-align:center;line-height:38px;margin-inline-end:10px}
h2{font-size:22px;margin:0 0 12px;display:flex;align-items:center}
.bar{height:18px;border-radius:9px;background:#dbe5ee;overflow:hidden;margin:14px 0}.bar i{display:block;height:100%;width:0;background:#17693a}
.big{font-size:26px;font-weight:700}.note{color:#3d4f60;font-size:18px}.bad{color:#8f1d1d}.hide{display:none}
video{width:100%;max-height:52vh;border-radius:14px;background:#000}
textarea{width:100%;min-height:130px;font-size:18px;line-height:1.45;font-family:inherit;border:1px solid #9fb1c1;border-radius:12px;padding:12px;margin:0 0 12px;color:#12212f;background:#fff}
.pics{list-style:none;margin:0;padding:0;display:grid;gap:14px}.pics li{display:flex;gap:16px;align-items:center;font-size:21px;font-weight:600}
.pics svg{width:96px;height:96px;flex:none;border-radius:16px;background:#e8f0f7}
.pair{display:grid;gap:12px}
"""

PICS = (
    # choose the video | add music | share
    '<svg viewBox="0 0 96 96" aria-hidden="true"><g fill="#b9cbdb"><rect x="14" y="14" width="32" height="32" rx="5"/><rect x="50" y="14" width="32" '
    'height="32" rx="5"/><rect x="14" y="50" width="32" height="32" rx="5"/></g><rect x="50" y="50" width="32" height="32" rx="5" fill="#0b5fa5"/>'
    '<path d="M61 58l13 8-13 8z" fill="#fff"/><circle cx="80" cy="52" r="9" fill="#17693a"/><path d="M76 52l3 3 5-6" fill="none" stroke="#fff" stroke-width="2.6"/></svg>',
    '<svg viewBox="0 0 96 96" aria-hidden="true"><rect x="26" y="8" width="44" height="80" rx="9" fill="#12212f"/><rect x="31" y="15" width="34" height="66" rx="4" '
    'fill="#b9cbdb"/><path d="M42 58V34l17-4v23" fill="none" stroke="#0b5fa5" stroke-width="5"/><circle cx="37.500" cy="58" r="6" fill="#0b5fa5"/><circle cx="54.500" '
    'cy="53" r="6" fill="#0b5fa5"/></svg>',
    '<svg viewBox="0 0 96 96" aria-hidden="true"><rect x="26" y="8" width="44" height="80" rx="9" fill="#12212f"/><rect x="31" y="15" width="34" height="66" rx="4" '
    'fill="#e8f0f7"/><rect x="35" y="62" width="26" height="13" rx="6.500" fill="#0b5fa5"/><path d="M48 52V28m-9 9l9-9 9 9" fill="none" stroke="#0b5fa5" stroke-width="5"/></svg>',
)

JS_EVENT = "function ev(w,n){fetch(B+'/event',{method:'POST',body:JSON.stringify({what:w,n:n})}).catch(function(){})}"


def _js(v) -> str:
    return json.dumps(v, ensure_ascii=False).replace("<", "\\u003c")


def photos_page(link: Link, t: dict, base: str, _ua: str) -> tuple[str, str]:
    e = html.escape
    body = (f'<h1>{e(t["pick_title"])}</h1><div class="card"><p>{e(t["pick_sub"])}</p>'
            f'<input id="f" class="hide" type="file" accept="image/*,.heic,.heif" multiple aria-label="{e(t["pick"])}">'
            f'<button id="b" class="btn" type="button">{e(t["pick"])}</button></div>'
            f'<div id="p" class="card hide" role="status" aria-live="polite"><p id="n" class="big"></p><div class="bar"><i id="i"></i></div>'
            f'<p id="s" class="note">{e(t["sending"])}</p><p id="x" class="bad hide"></p></div>'
            f'<p class="note">{e(t["private"])}</p>')
    script = f"var B={_js(base)},T={_js({k: t[k] for k in ('done', 'done_sub', 'more', 'skipped', 'full', 'lost', 'retry')})};" + JS_EVENT + """
var f=document.getElementById('f'),b=document.getElementById('b'),P=document.getElementById('p'),N=document.getElementById('n'),I=document.getElementById('i'),
S=document.getElementById('s'),X=document.getElementById('x'),S0=S.textContent,ok=0,all=0,bad=0,full=0,q=[],run=0,lost=[];
b.onclick=function(){if(lost.length){var l=lost;lost=[];go(l)}else f.click()};
f.onchange=function(){var l=[].slice.call(f.files);f.value='';if(l.length)go(l)};
function show(){N.textContent=(ok+bad)+' / '+all;I.style.width=(all?100*(ok+bad)/all:0)+'%'}
function go(l){P.className='card';S.textContent=S0;X.className='bad hide';all+=l.length;q=q.concat(l);b.disabled=true;b.className='btn hide';ev('begin',l.length);show();
while(run<2&&q.length){run++;next()}}
function next(){var x=q.shift();if(!x){run--;if(!run)end();return}one(x,0)}
function one(x,k){fetch(B+'/photo?name='+encodeURIComponent(x.name||'photo.jpg')+'&modified='+(x.lastModified||0),{method:'PUT',body:x}).then(function(r){
if(!r.ok)throw r.status;return r.json()}).then(function(j){if(j.ok)ok++;else{bad++;if(j.code=='photo_full')full=1}show();next()}).catch(function(){
if(k<2)setTimeout(function(){one(x,k+1)},1200);else{all--;lost.push(x);show();next()}})}
function end(){b.disabled=false;if(lost.length){S.textContent=T.lost;b.textContent=T.retry;b.className='btn';return}
ev('end');N.textContent=T.done.replace('{n}',ok);S.textContent=T.done_sub;b.textContent=T.more;b.className='btn two';
if(bad){X.textContent=full?T.full:T.skipped.replace('{n}',bad);X.className='bad'}window.scrollTo(0,0)}
"""
    return body, script


def _app_link(app: str, ua: str) -> str:
    """Into the app (unofficial links); without it, its web page."""
    web = {"instagram": "https://www.instagram.com/", "tiktok": "https://www.tiktok.com/upload"}[app]
    if re.search(r"android", ua, re.I):
        pkg = {"instagram": "com.instagram.android", "tiktok": "com.zhiliaoapp.musically"}[app]
        return f"intent://{urlsplit(web).netloc}/#Intent;scheme=https;package={pkg};S.browser_fallback_url={quote(web, safe='')};end"
    if re.search(r"iphone|ipad|ipod", ua, re.I):
        return {"instagram": "instagram://camera", "tiktok": "snssdk1233://"}[app]
    return web


def video_page(link: Link, t: dict, base: str, ua: str) -> tuple[str, str]:
    e = html.escape
    ios = bool(re.search(r"iphone|ipad|ipod", ua, re.I))
    cover = f' poster="{e(base)}/cover.jpg"' if link.files.get("cover") else ""
    hint = f'<p class="note">{e(t["ios"] if ios else t["android"])}</p>'
    steps = "".join(f"<li>{PICS[k]}<span>{k + 1}. {e(t[x])}</span></li>" for k, x in enumerate(("s1", "s2", "s3")))
    body = (f'<h1>{e(t["video_title"])}</h1><div class="card"><video id="v" controls playsinline preload="none"{cover} src="{e(base)}/video.mp4"></video></div>'
            f'<div class="card"><h2><span class="num">1</span>{e(t["save_h"])}</h2><a id="d" class="btn" download="{e(link.files["name"])}" '
            f'href="{e(base)}/video.mp4?save=1">{e(t["save"])}</a><p></p>{hint}</div>'
            f'<div class="card"><h2><span class="num">2</span>{e(t["copy_h"])}</h2><textarea id="t" readonly aria-label="{e(t["copy_h"])}">{e(link.files["text"])}</textarea>'
            f'<button id="c" class="btn" type="button">{e(t["copy"])}</button></div>'
            f'<div class="card"><h2><span class="num">3</span>{e(t["open_h"])}</h2><div class="pair">'
            f'<a class="btn" data-app="instagram" href="{e(_app_link("instagram", ua))}">{e(t["open"].replace("{app}", "Instagram"))}</a>'
            f'<a class="btn" data-app="tiktok" href="{e(_app_link("tiktok", ua))}">{e(t["open"].replace("{app}", "TikTok"))}</a></div></div>'
            f'<div class="card"><h2>{e(t["then"])}</h2><ol class="pics">{steps}</ol></div>')
    script = f"var B={_js(base)},C={_js(t['copied'])},D={_js(t['saving'])};" + JS_EVENT + """
var c=document.getElementById('c'),t=document.getElementById('t'),d=document.getElementById('d');
c.onclick=function(){var ok=false;t.focus();t.select();t.setSelectionRange(0,99999);try{ok=document.execCommand('copy')}catch(e){}
if(ok){c.textContent=C;c.className='btn ok';ev('copied');t.blur();window.getSelection().removeAllRanges()}};
d.onclick=function(){d.textContent=D;d.className='btn ok'};
[].forEach.call(document.querySelectorAll('[data-app]'),function(a){a.addEventListener('click',function(){ev(a.getAttribute('data-app'))})});
"""
    return body, script


def words(lang: str) -> dict:
    return dict(zip(KEYS, (TEXT.get(lang) or TEXT["en"]), strict=True))


KEYS = ("pick_title", "pick_sub", "pick", "sending", "private", "done", "done_sub", "more", "skipped", "full", "lost", "retry",
        "video_title", "save_h", "save", "saving", "ios", "android", "copy_h", "copy", "copied", "open_h", "open", "then", "s1", "s2", "s3",
        "used", "used_sub")
TEXT = {
    "en": ("Send photos to the computer", "Tap the button and choose the photos for your video. You can choose many at once.", "Choose photos",
           "Sending. Please keep this page open.", "The photos go straight to your own computer, not to the internet.", "Done! {n} photos are there",
           "Now go back to your computer.", "Choose more photos", "{n} photos couldn't be opened and were left out.",
           "The video is full: 100 photos at most. The others were left out.", "The connection was lost. Is the phone on the same Wi-Fi?", "Send again",
           "Your video is ready", "Save the video", "Save the video", "Downloading…",
           "On the iPhone: open the downloaded video, tap the share sign and choose \"Save Video\".", "The video lands in your gallery or in Downloads.",
           "Copy the text", "Copy the text", "Copied ✓", "Open the app", "Open {app}", "In the app", "Choose the video", "Add music", "Share",
           "This link was used on another phone", "Ask for a new code on the computer."),
    "tr": ("Fotoğrafları bilgisayara gönderin", "Düğmeye dokunun ve videonuz için fotoğrafları seçin. Birden fazla seçebilirsiniz.", "Fotoğraf seç",
           "Gönderiliyor. Lütfen bu sayfayı kapatmayın.", "Fotoğraflar internete değil, doğrudan kendi bilgisayarınıza gider.",
           "Tamam! {n} fotoğraf ulaştı", "Şimdi bilgisayarınıza dönün.", "Başka fotoğraf seç", "{n} fotoğraf açılamadı, atlandı.",
           "Video doldu: en fazla 100 fotoğraf olur. Kalanlar eklenmedi.", "Bağlantı koptu. Telefonunuz aynı Wi-Fi'da mı?", "Yeniden gönder",
           "Videonuz hazır", "Videoyu kaydedin", "Videoyu kaydet", "İndiriliyor…",
           "iPhone'da: inen videoyu açın, paylaş simgesine dokunun ve \"Videoyu Kaydet\"i seçin.", "Video galerinize veya İndirilenler klasörüne kaydedilir.",
           "Yazıyı kopyalayın", "Yazıyı kopyala", "Kopyalandı ✓", "Uygulamayı açın", "{app}'ı aç", "Uygulamada", "Videoyu seçin", "Müzik ekleyin", "Paylaşın",
           "Bu bağlantı başka bir telefonda kullanıldı", "Bilgisayarda yeni bir kod açın."),
    "es": ("Envíe las fotos al ordenador", "Toque el botón y elija las fotos para su vídeo. Puede elegir muchas a la vez.", "Elegir fotos",
           "Enviando. No cierre esta página, por favor.", "Las fotos van directamente a su ordenador, no a internet.", "¡Listo! Han llegado {n} fotos",
           "Ahora vuelva al ordenador.", "Elegir más fotos", "{n} fotos no se han podido abrir y se han omitido.",
           "El vídeo está lleno: 100 fotos como máximo. Las demás no se han añadido.", "Se ha perdido la conexión. ¿Está el teléfono en el mismo Wi-Fi?",
           "Enviar de nuevo", "Su vídeo está listo", "Guarde el vídeo", "Guardar el vídeo", "Descargando…",
           "En el iPhone: abra el vídeo descargado, toque el icono de compartir y elija \"Guardar vídeo\".", "El vídeo se guarda en la galería o en Descargas.",
           "Copie el texto", "Copiar el texto", "Copiado ✓", "Abra la aplicación", "Abrir {app}", "En la aplicación", "Elija el vídeo", "Añada música",
           "Comparta", "Este enlace ya se usó en otro teléfono", "Pida un código nuevo en el ordenador."),
    "pt": ("Envie as fotos para o computador", "Toque no botão e escolha as fotos para o seu vídeo. Pode escolher muitas de uma vez.", "Escolher fotos",
           "Enviando. Não feche esta página, por favor.", "As fotos vão direto para o seu computador, não para a internet.", "Pronto! {n} fotos chegaram",
           "Agora volte ao computador.", "Escolher mais fotos", "{n} fotos não puderam ser abertas e ficaram de fora.",
           "O vídeo está cheio: no máximo 100 fotos. As outras ficaram de fora.", "A conexão caiu. O telefone está no mesmo Wi-Fi?", "Enviar de novo",
           "Seu vídeo está pronto", "Salve o vídeo", "Salvar o vídeo", "Baixando…",
           "No iPhone: abra o vídeo baixado, toque no ícone de compartilhar e escolha \"Salvar Vídeo\".", "O vídeo fica na galeria ou em Downloads.",
           "Copie o texto", "Copiar o texto", "Copiado ✓", "Abra o aplicativo", "Abrir {app}", "No aplicativo", "Escolha o vídeo", "Adicione música",
           "Compartilhe", "Este link já foi usado em outro telefone", "Peça um novo código no computador."),
    "de": ("Fotos an den Computer senden", "Tippen Sie auf den Knopf und wählen Sie die Fotos für Ihr Video. Sie können viele auf einmal wählen.", "Fotos auswählen",
           "Wird gesendet. Bitte lassen Sie diese Seite offen.", "Die Fotos gehen direkt an Ihren eigenen Computer, nicht ins Internet.",
           "Fertig! {n} Fotos sind da", "Gehen Sie jetzt zurück zum Computer.", "Weitere Fotos auswählen", "{n} Fotos ließen sich nicht öffnen und fehlen.",
           "Das Video ist voll: höchstens 100 Fotos. Die übrigen fehlen.", "Die Verbindung ist weg. Ist das Telefon im selben WLAN?", "Noch einmal senden",
           "Ihr Video ist fertig", "Video speichern", "Video speichern", "Wird geladen…",
           "Auf dem iPhone: Öffnen Sie das geladene Video, tippen Sie auf das Teilen-Zeichen und wählen Sie \"Video sichern\".",
           "Das Video liegt dann in der Galerie oder unter Downloads.", "Text kopieren", "Text kopieren", "Kopiert ✓", "App öffnen", "{app} öffnen", "In der App",
           "Video auswählen", "Musik hinzufügen", "Teilen", "Dieser Link wurde auf einem anderen Telefon benutzt", "Holen Sie am Computer einen neuen Code."),
    "fr": ("Envoyez les photos à l'ordinateur", "Touchez le bouton et choisissez les photos pour votre vidéo. Vous pouvez en choisir plusieurs à la fois.",
           "Choisir des photos", "Envoi en cours. Gardez cette page ouverte.", "Les photos vont directement sur votre ordinateur, pas sur internet.",
           "C'est fait ! {n} photos sont arrivées", "Retournez maintenant à votre ordinateur.", "Choisir d'autres photos",
           "{n} photos n'ont pas pu être ouvertes et ont été ignorées.", "La vidéo est pleine : 100 photos au maximum. Les autres n'ont pas été ajoutées.",
           "La connexion est coupée. Le téléphone est-il sur le même Wi-Fi ?", "Envoyer à nouveau", "Votre vidéo est prête", "Enregistrez la vidéo",
           "Enregistrer la vidéo", "Téléchargement…", "Sur iPhone : ouvrez la vidéo téléchargée, touchez l'icône de partage et choisissez « Enregistrer la vidéo ».",
           "La vidéo se trouve dans la galerie ou dans Téléchargements.", "Copiez le texte", "Copier le texte", "Copié ✓", "Ouvrez l'application", "Ouvrir {app}",
           "Dans l'application", "Choisissez la vidéo", "Ajoutez de la musique", "Partagez", "Ce lien a servi sur un autre téléphone",
           "Demandez un nouveau code sur l'ordinateur."),
    "hu": ("Küldje a fotókat a számítógépre", "Koppintson a gombra, és válassza ki a fotókat a videóhoz. Egyszerre többet is választhat.", "Fotók kiválasztása",
           "Küldés folyamatban. Kérjük, ne zárja be ezt az oldalt.", "A fotók közvetlenül az Ön számítógépére mennek, nem az internetre.",
           "Kész! {n} fotó megérkezett", "Most menjen vissza a számítógéphez.", "További fotók", "{n} fotót nem lehetett megnyitni, ezek kimaradtak.",
           "A videó megtelt: legfeljebb 100 fotó lehet benne. A többi kimaradt.", "Megszakadt a kapcsolat. Ugyanazon a Wi-Fi-n van a telefon?", "Küldés újra",
           "Elkészült a videója", "Mentse el a videót", "Videó mentése", "Letöltés…",
           "iPhone-on: nyissa meg a letöltött videót, koppintson a megosztás jelre, és válassza a \"Videó mentése\" lehetőséget.",
           "A videó a galériába vagy a Letöltések mappába kerül.", "Másolja ki a szöveget", "Szöveg másolása", "Kimásolva ✓", "Nyissa meg az alkalmazást",
           "{app} megnyitása", "Az alkalmazásban", "Válassza ki a videót", "Adjon hozzá zenét", "Ossza meg", "Ezt a linket már másik telefonon használták",
           "Kérjen új kódot a számítógépen."),
    "pl": ("Wyślij zdjęcia na komputer", "Dotknij przycisku i wybierz zdjęcia do filmu. Możesz wybrać wiele naraz.", "Wybierz zdjęcia",
           "Wysyłanie. Nie zamykaj tej strony.", "Zdjęcia trafiają prosto na Twój komputer, nie do internetu.", "Gotowe! Dotarło zdjęć: {n}",
           "Teraz wróć do komputera.", "Wybierz więcej zdjęć", "Nie udało się otworzyć zdjęć: {n}. Zostały pominięte.",
           "Film jest pełny: najwyżej 100 zdjęć. Pozostałe pominięto.", "Połączenie zostało przerwane. Czy telefon jest w tej samej sieci Wi-Fi?", "Wyślij ponownie",
           "Twój film jest gotowy", "Zapisz film", "Zapisz film", "Pobieranie…",
           "Na iPhonie: otwórz pobrany film, dotknij znaku udostępniania i wybierz \"Zachowaj wideo\".", "Film trafi do galerii albo do folderu Pobrane.",
           "Skopiuj tekst", "Skopiuj tekst", "Skopiowano ✓", "Otwórz aplikację", "Otwórz {app}", "W aplikacji", "Wybierz film", "Dodaj muzykę", "Udostępnij",
           "Ten link został użyty na innym telefonie", "Poproś o nowy kod na komputerze."),
    "ru": ("Отправьте фото на компьютер", "Нажмите кнопку и выберите фото для видео. Можно выбрать сразу много.", "Выбрать фото",
           "Отправляем. Не закрывайте эту страницу.", "Фото идут прямо на ваш компьютер, а не в интернет.", "Готово! Дошло фото: {n}",
           "Теперь вернитесь к компьютеру.", "Выбрать ещё фото", "Не удалось открыть фото: {n}. Они пропущены.",
           "Видео заполнено: не больше 100 фото. Остальные не добавлены.", "Связь прервалась. Телефон в той же сети Wi-Fi?", "Отправить снова",
           "Ваше видео готово", "Сохраните видео", "Сохранить видео", "Скачивается…",
           "На iPhone: откройте скачанное видео, нажмите значок «Поделиться» и выберите «Сохранить видео».", "Видео появится в галерее или в загрузках.",
           "Скопируйте текст", "Скопировать текст", "Скопировано ✓", "Откройте приложение", "Открыть {app}", "В приложении", "Выберите видео", "Добавьте музыку",
           "Поделитесь", "Эту ссылку открыли на другом телефоне", "Попросите новый код на компьютере."),
    "ar": ("أرسل الصور إلى الكمبيوتر", "اضغط الزر واختر صور الفيديو. يمكنك اختيار صور كثيرة مرة واحدة.", "اختر الصور", "جارٍ الإرسال. لا تغلق هذه الصفحة من فضلك.",
           "تذهب الصور مباشرة إلى كمبيوترك وليس إلى الإنترنت.", "تم! وصلت {n} صور", "ارجع الآن إلى الكمبيوتر.", "اختر صورًا أخرى", "لم تُفتح {n} صور فتم تجاوزها.",
           "الفيديو ممتلئ: 100 صورة كحد أقصى. لم تُضف بقية الصور.", "انقطع الاتصال. هل الهاتف على شبكة Wi-Fi نفسها؟", "أرسل مرة أخرى", "الفيديو جاهز",
           "احفظ الفيديو", "حفظ الفيديو", "جارٍ التنزيل…", "على iPhone: افتح الفيديو الذي نزّلته، اضغط رمز المشاركة ثم اختر \"حفظ الفيديو\".",
           "ستجد الفيديو في المعرض أو في التنزيلات.", "انسخ النص", "نسخ النص", "تم النسخ ✓", "افتح التطبيق", "افتح {app}", "في التطبيق", "اختر الفيديو",
           "أضف الموسيقى", "شارك", "استُخدم هذا الرابط على هاتف آخر", "اطلب رمزًا جديدًا على الكمبيوتر."),
    "zh": ("把照片发送到电脑", "点按按钮，选择要做成视频的照片，可以一次选很多张。", "选择照片", "正在发送，请不要关闭此页面。", "照片直接传到您自己的电脑，不会上传到互联网。",
           "完成！已收到{n}张照片", "现在请回到电脑前。", "再选一些照片", "有{n}张照片打不开，已跳过。", "视频已满：最多100张照片，其余的没有加入。",
           "连接断开了。手机和电脑在同一个Wi-Fi吗？", "重新发送", "您的视频做好了", "保存视频", "保存视频", "正在下载…",
           "在iPhone上：打开下载的视频，点按分享图标，选择“存储视频”。", "视频会保存在相册或下载文件夹中。", "复制文字", "复制文字", "已复制 ✓", "打开应用", "打开{app}",
           "在应用里", "选择视频", "添加音乐", "分享", "这个链接已在另一部手机上使用", "请在电脑上重新生成二维码。"),
    "ja": ("写真をパソコンに送る", "ボタンを押して、動画にする写真を選んでください。まとめて選べます。", "写真を選ぶ", "送信中です。このページを閉じないでください。",
           "写真はインターネットではなく、ご自分のパソコンに直接届きます。", "完了！{n}枚届きました", "パソコンに戻ってください。", "ほかの写真も選ぶ",
           "{n}枚の写真は開けなかったため、飛ばしました。", "写真は100枚までです。残りは追加されませんでした。", "接続が切れました。スマホは同じWi-Fiですか？", "もう一度送る",
           "動画ができました", "動画を保存", "動画を保存する", "ダウンロード中…", "iPhoneの場合：ダウンロードした動画を開き、共有マークから「ビデオを保存」を選んでください。",
           "動画はギャラリーかダウンロードに保存されます。", "文章をコピー", "文章をコピーする", "コピーしました ✓", "アプリを開く", "{app}を開く", "アプリの中で", "動画を選ぶ",
           "音楽を追加", "シェアする", "このリンクは別のスマホで使われました", "パソコンで新しいコードを出してください。"),
}
