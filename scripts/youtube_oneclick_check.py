"""1.2.104: does a running ClipShift connect YouTube with one click (no Google project of the user's own)?

Run against a server started on a FRESH settings folder (the installer smoke test does this on a clean Windows
runner right after a silent install of the official installer):

    python scripts/youtube_oneclick_check.py http://127.0.0.1:8000 [--home <settings folder>] [--expect none]

Checks, in the order a user goes:
  1. GET /api/youtube: ready (a Google client is built in), mode "shared" (not the own-project guide);
  2. POST /api/youtube/connect {"open": false}: the "Connect" button's flow starts and gives Google's sign-in URL
     (accounts.google.com, the loopback redirect, PKCE, the youtube scope);
  3. GET that URL from Google: the client is real (Google shows its sign-in page, not "invalid_client" /
     "OAuth client was not found" / "deleted_client"). The sign-in itself and "Allow" need a person;
  4. DELETE the flow again (the one-shot listener closes).
--expect none: the build has no client (a source build): ready must be false.
Exit 0 = all good; prints one JSON line.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BAD_GOOGLE = ("invalid_client", "OAuth client was not found", "deleted_client", "unauthorized_client",
              "redirect_uri_mismatch", "Error 400", "Error 401")


def _req(base: str, method: str, path: str, token: str | None, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method)
    if data is not None:
        r.add_header("Content-Type", "application/json")
    if token:
        r.add_header("X-ClipShift-Token", token)
    with urllib.request.urlopen(r, timeout=30) as resp:  # noqa: S310 - loopback server given on the command line
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--home", default=os.environ.get("SHARKYCLIPS_HOME") or str(Path.home() / ".sharkyclips"))
    ap.add_argument("--expect", choices=("oneclick", "none"), default="oneclick")
    a = ap.parse_args()
    base = a.base.rstrip("/")
    out: dict = {"base": base}
    yt = _req(base, "GET", "/api/youtube", None)
    out["ready"], out["mode"] = yt.get("ready"), yt.get("mode")
    if a.expect == "none":
        ok = not yt.get("ready")
        print(json.dumps({**out, "ok": ok}))
        return 0 if ok else 1
    if not yt.get("ready") or yt.get("mode") != "shared":
        print(json.dumps({**out, "ok": False, "why": "no built-in Google client: the user would see the setup guide"}))
        return 1
    tok_file = Path(a.home) / "api_token"
    token = tok_file.read_text(encoding="utf-8").strip() if tok_file.is_file() else None
    if token is None:
        cands = [p for p in Path(a.home).glob("*token*") if p.is_file() and p.stat().st_size < 200]
        token = cands[0].read_text(encoding="utf-8").strip() if cands else None
    flow = _req(base, "POST", "/api/youtube/connect", token, {"open": False})
    url = str(flow.get("url") or "")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    out["auth_host"] = urllib.parse.urlsplit(url).hostname
    checks = {
        "google_host": out["auth_host"] == "accounts.google.com",
        "loopback": (q.get("redirect_uri") or [""])[0].startswith("http://127.0.0.1:"),
        "pkce": (q.get("code_challenge_method") or [""])[0] == "S256",
        "scope": "youtube" in (q.get("scope") or [""])[0],
        "client": (q.get("client_id") or [""])[0].endswith(".apps.googleusercontent.com"),
    }
    try:
        r = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                                                 "Accept-Language": "en"})
        with urllib.request.urlopen(r, timeout=30) as resp:  # noqa: S310 - Google's own sign-in page
            page = resp.read().decode("utf-8", errors="replace")
            final = resp.geturl()
        bad = [b for b in BAD_GOOGLE if b in page or b in final]
        checks["google_accepts_client"] = not bad and "accounts.google.com" in final
        out["google_page"] = urllib.parse.urlsplit(final).path
        if bad:
            out["google_error"] = bad
    except Exception as e:  # noqa: BLE001
        checks["google_accepts_client"] = False
        out["google_error"] = str(e)[:200]
    finally:
        try:
            _req(base, "DELETE", f"/api/youtube/connect/{flow.get('id')}", token)
        except Exception:  # noqa: BLE001 - the flow times out by itself
            pass
    ok = all(checks.values())
    print(json.dumps({**out, "checks": checks, "ok": ok}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
