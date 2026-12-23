"""1.2.119: Zernio (API v2) and Upload-Post on 127.0.0.1 for the tests, as their documentation describes them.

FakeServices().start() -> base address; set SHARKYCLIPS_ZERNIO_ENDPOINT = base + "/v2" and
SHARKYCLIPS_UPLOADPOST_ENDPOINT = base. Knobs in `state` make it behave like the real thing on a bad day:

  zkey / ukey       the keys it knows
  accounts          what GET /v2/accounts answers (data)
  z_down / u_down   every call answers 503
  cut_puts          the next N uploads are cut off in the middle
  post_errors       list of (http, code, message, details): the next POST /posts answers these
  lose_answers      the next N POST /posts make the post but cut the connection before the answer
  leg_error         the post fails on the platform with this sentence
  polls             status questions answered "processing" before it is out
  deferral          TikTok's 15 a day: the post stays at Zernio for later
  keep_url_null     TikTok shows the address only later
  drop_cover        the post keeps no cover picture (GET ?include=platformOptions shows none)
  fb_pages, fb_used / fb_limit, fb_error    the Upload-Post side
Run as a script (python fake_services.py PORT) for the browser checks.
"""

from __future__ import annotations

import http.server
import json
import re
import sys
import threading
from email.parser import BytesParser
from email.policy import HTTP
from urllib.parse import parse_qs, urlparse

ZKEY = "sk_" + "0f" * 32
UKEY = "up-demo-key-0123456789"


def account(platform: str, ident: str, name: str, **more) -> dict:
    return {"id": ident, "platform": platform, "profileId": "p1", "username": name, "displayName": name.title(),
            "status": "connected", "isActive": True, "needsReconnection": False, "isEnabled": True, **more}


class FakeServices:
    def __init__(self):
        self.state = {"zkey": ZKEY, "ukey": UKEY, "read_only": False, "z_down": False, "u_down": False,
                      "accounts": [account("instagram", "ig1", "demo.creator"), account("tiktok", "tt1", "demo.tok")],
                      "uploads": {}, "cut_puts": 0, "puts": 0, "put_auth": [], "posts": {}, "idem": {}, "post_errors": [],
                      "lose_answers": 0, "leg_error": None, "polls": 0, "deferral": False, "keep_url_null": False, "drop_cover": False,
                      "deleted": [], "bodies": [], "levels": ["PUBLIC_TO_EVERYONE"], "calls": [],
                      "fb_pages": [{"id": "900", "name": "Demo Page"}], "fb_profiles": ["demo"], "fb_used": 2, "fb_limit": 10,
                      "fb_uploads": {}, "fb_error": None, "fb_reauth": False, "fb_lose": 0}
        self.lock = threading.Lock()
        self.httpd: http.server.ThreadingHTTPServer | None = None
        self.base = ""

    def start(self, port: int = 0) -> str:
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _answer(self, code: int, data: dict | None = None, **headers):
                raw = json.dumps(data or {}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in headers.items():
                    self.send_header(k.replace("_", "-"), str(v))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _zerr(self, http: int, code: str, message: str, details: dict | None = None, **h):
                self._answer(http, {"error": {"code": code, "type": "invalid_request_error", "message": message,
                                              "retryable": http >= 500, "details": details or {}}}, **h)

            def _go(self):
                s, u = fake.state, urlparse(self.path)
                path, m = u.path, self.command
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                with fake.lock:
                    s["calls"].append(f"{m} {path}")
                if path.startswith("/storage/"):
                    return self._storage(path.rsplit("/", 1)[1])
                if path.startswith("/v2/"):
                    return self._zernio(m, path[3:], q)
                return self._uploadpost(m, path, q)

            do_GET = do_POST = do_PUT = do_DELETE = _go

            # ---- Zernio's storage: one piece, no key
            def _storage(self, ident: str):
                s = fake.state
                s["put_auth"].append(self.headers.get("Authorization"))
                if s["cut_puts"] > 0:
                    s["cut_puts"] -= 1
                    self.rfile.read(min(65536, int(self.headers.get("Content-Length") or 0)))
                    self.close_connection = True
                    self.connection.close()
                    return None
                raw = self._body()
                s["puts"] += 1
                s["uploads"][ident].update(size=len(raw), head=raw[:12])
                self.send_response(200)
                self.send_header("ETag", '"x"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None

            def _zernio(self, m: str, path: str, q: dict):
                s = fake.state
                raw = self._body()
                if s["z_down"]:
                    return self._zerr(503, "temporarily_unavailable", "Busy.", Retry_After=1)
                if self.headers.get("Authorization") != f"Bearer {s['zkey']}":
                    return self._zerr(401, "invalid_credentials", "Invalid, revoked or expired API key or OAuth access token.")
                body = json.loads(raw) if raw else {}
                if m == "POST" and not path.endswith("/complete") and not self.headers.get("Idempotency-Key"):
                    return self._zerr(400, "missing_idempotency_key", "Send an Idempotency-Key header.")
                if path == "/auth/verify":
                    return self._answer(200, {"access": {"readOnly": s["read_only"], "disabledResourceGroups": [],
                                                         "readOnlyResourceGroups": [], "restricted": False}})
                if path == "/accounts":
                    want = (q.get("platforms") or "").split(",")
                    return self._answer(200, {"data": [a for a in s["accounts"] if a["platform"] in want],
                                              "pagination": {"nextCursor": None, "hasMore": False}})
                if re.fullmatch(r"/accounts/[^/]+/publishing-limits", path):
                    return self._answer(200, {"platform": "tiktok", "canPostMore": True, "creator": {"nickname": "demo"},
                                              "privacyLevels": [{"value": v, "label": v} for v in s["levels"]],
                                              "postingLimits": {"maxVideoDurationSec": 600, "interactionSettings": {}}})
                if path == "/media/uploads" and m == "POST":
                    ident = f"up{len(s['uploads']) + 1}"
                    s["uploads"][ident] = {"size": None, "said": body.get("size"), "type": body.get("contentType")}
                    return self._answer(201, {"id": ident, "uploadUrl": f"{fake.base}/storage/{ident}",
                                              "url": f"https://media.zernio.com/temp/{ident}", "expiresIn": 3600})
                mm = re.fullmatch(r"/media/uploads/([^/]+)/complete", path)
                if mm:
                    if (s["uploads"].get(mm[1]) or {}).get("size") is None:
                        return self._zerr(404, "resource_not_found", "The file is not there yet.")
                    return self._answer(200, {"id": mm[1], "url": f"https://media.zernio.com/temp/{mm[1]}", "status": "completed"})
                if path == "/posts" and m == "POST":
                    return self._zpost(body)
                mm = re.fullmatch(r"/posts/([^/]+)", path)
                if mm and mm[1] in s["posts"]:
                    return self._zget(mm[1], q) if m == "GET" else self._zdelete(mm[1])
                return self._zerr(404, "post_not_found", "Not found.")

            def _zpost(self, body: dict):
                s, key = fake.state, self.headers["Idempotency-Key"]
                s["bodies"].append(body)
                if s["post_errors"]:
                    return self._zerr(*s["post_errors"].pop(0))
                if set(body) - {"content", "mediaItems", "platforms", "publishNow", "title", "scheduledFor"}:
                    return self._zerr(400, "unknown_field", "Unknown field.")
                if key in s["idem"]:
                    return self._answer(202, {"id": s["idem"][key], "status": "publishing"})
                leg = body["platforms"][0]
                opt = leg.get("platformOptions") or {}
                if leg["platform"] == "tiktok" and not (opt.get("contentPreviewConfirmed") and opt.get("expressConsentGiven")):
                    return self._zerr(400, "invalid_field_value", "TikTok needs the preview and consent confirmations.")
                for pid, p in s["posts"].items():
                    if p["body"] == body and p["leg"] != "failed":
                        return self._zerr(409, "duplicate_content", "This exact content is already there.", {"existingPostId": pid})
                pid = f"post{len(s['posts']) + 1}"
                s["posts"][pid] = {"body": body, "leg": "pending", "polls": 0}
                s["idem"][key] = pid
                if s["lose_answers"] > 0:
                    s["lose_answers"] -= 1
                    self.close_connection = True
                    self.connection.close()
                    return None
                return self._answer(202, {"id": pid, "status": "publishing"}, Location=f"/v2/jobs/job_post_{pid}")

            def _zget(self, pid: str, q: dict | None = None):
                s, p = fake.state, fake.state["posts"][pid]
                plat = p["body"]["platforms"][0]["platform"]
                p["polls"] += 1
                leg = {"id": "leg", "platform": plat, "status": "processing", "platformPostUrl": None, "error": None,
                       "deferral": None}
                if s["deferral"]:
                    leg.update(status="pending", deferral={"reason": "tiktok_daily_cap", "queuePosition": 1})
                elif p["polls"] > s["polls"]:
                    if s["leg_error"]:
                        leg.update(status="failed", error={"message": s["leg_error"], "category": None, "source": "platform"})
                    else:
                        url = None if s["keep_url_null"] else f"https://www.{plat}.com/p/{pid}/"
                        leg.update(status="published", platformPostUrl=url)
                p["leg"] = leg["status"]
                if "platformOptions" in str((q or {}).get("include") or "").split(","):  # only when asked, as v2 does
                    opt = dict(p["body"]["platforms"][0].get("platformOptions") or {})
                    if s["drop_cover"]:
                        opt.pop("thumbnailUrl", None)
                    leg["platformOptions"] = opt
                return self._answer(200, {"id": pid, "status": leg["status"], "platforms": [leg]})

            def _zdelete(self, pid: str):
                s = fake.state
                if s["posts"][pid]["leg"] == "published":
                    return self._zerr(400, "invalid_resource_state", "Already published.")
                s["deleted"].append(pid)
                del s["posts"][pid]
                return self._answer(200, {"id": pid, "deleted": True})

            # ---- Upload-Post
            def _uploadpost(self, m: str, path: str, q: dict):
                s = fake.state
                raw = self._body()
                if s["u_down"]:
                    return self._answer(500, {"success": False, "error": "down"})
                if self.headers.get("Authorization") != f"Apikey {s['ukey']}":
                    return self._answer(401, {"success": False, "message": "Invalid or expired token"})
                if path == "/api/uploadposts/me":
                    left = max(0, s["fb_limit"] - s["fb_used"])
                    return self._answer(200, {"success": True, "email": "demo@example.com", "plan": "Default", "api_usage": {
                        "used": s["fb_used"], "limit": s["fb_limit"], "remaining": left, "unlimited": False, "resets_at": None}})
                if path == "/api/uploadposts/users":
                    fb = {"display_name": "Demo", "username": "1", "reauth_required": s["fb_reauth"]}
                    return self._answer(200, {"success": True, "profiles": [
                        {"username": n, "social_accounts": {"facebook": fb, "tiktok": ""}} for n in s["fb_profiles"]]})
                if path == "/api/uploadposts/facebook/pages":
                    if not s["fb_pages"]:
                        return self._answer(404, {"success": False, "message": "No Facebook pages found"})
                    return self._answer(200, {"success": True, "pages": s["fb_pages"]})
                if path == "/api/upload" and m == "POST":
                    msg = BytesParser(policy=HTTP).parsebytes(
                        b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
                    got = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in msg.iter_parts()}
                    if s["fb_used"] >= s["fb_limit"]:
                        return self._answer(429, {"success": False, "message": "This upload would exceed your monthly limit."})
                    rid = got["request_id"].decode()
                    if rid not in s["fb_uploads"]:
                        s["fb_uploads"][rid] = {k: (len(v) if k in ("video", "facebook_thumbnail") else v.decode()) for k, v in got.items()}
                        s["fb_used"] += 1
                    if s["fb_lose"] > 0:
                        s["fb_lose"] -= 1
                        self.close_connection = True
                        self.connection.close()
                        return None
                    return self._answer(200, {"success": True, "request_id": rid, "total_platforms": 1})
                if path == "/api/uploadposts/status":
                    rid = q.get("request_id")
                    if rid not in s["fb_uploads"]:
                        return self._answer(404, {"request_id": rid, "status": "not_found"})
                    row = {"platform": "facebook", "success": not s["fb_error"], "post_url": None if s["fb_error"]
                           else "https://www.facebook.com/reel/77", "error_message": s["fb_error"]}
                    return self._answer(200, {"request_id": rid, "status": "completed", "completed": 1, "total": 1, "results": [row]})
                return self._answer(404, {"success": False, "message": "Not found"})

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass

        self.httpd = Server(("127.0.0.1", port), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self.base

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()


if __name__ == "__main__":
    f = FakeServices()
    print(f.start(int(sys.argv[1]) if len(sys.argv) > 1 else 0), flush=True)
    threading.Event().wait()
