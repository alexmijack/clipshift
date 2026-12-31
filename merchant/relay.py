"""ClipShift merchant relay — the small HTTP server that turns payments into license keys.

Runs on the merchant side (the owner's server, or a friend's NZ box for Paddle). Holds the private
license signing key; the shipped app only ever sees the public key. Endpoints:

    GET  /health                 liveness probe
    GET  /pay/rf?email=...       302 -> Robokassa payment page (RF, 499 rub, card / SBP / QR)
    GET  /thanks                 "payment received" page (Robokassa SuccessURL)
    POST /webhook/paddle         Paddle Billing webhook (global, $11/month)
    POST /webhook/robokassa      Robokassa ResultURL (server-to-server, signed with Password#2)
    POST /issue                  manual issuance (Bearer ADMIN_TOKEN) — day-zero SBP transfers
    GET  /list                   issuance list (Bearer ADMIN_TOKEN)
    POST /account/request-code  {email} -> email a 6-digit sign-in code
    POST /account/verify        {email, code, device_id, device_name} -> session + signed token
    POST /account/refresh       {session_token, device_id} -> fresh signed token (30 days offline)
    POST /account/signout       {session_token, device_id} -> end this PC's session
    POST /account/plan          admin: {email, tier: "pro"|"free", days?} manual grant / revoke
    GET  /account/users         admin: list accounts (Bearer ADMIN_TOKEN)

Environment (see merchant/README.md for the full list):
    CLIPSHIFT_LICENSE_PRIVATE_KEY   required — private key JSON or a path to the key file
    ROBOKASSA_MERCHANT_LOGIN / ROBOKASSA_PASSWORD1 / ROBOKASSA_PASSWORD2
    ROBOKASSA_PRICE (default 499.00)  ROBOKASSA_HASH (default md5)
    PADDLE_WEBHOOK_SECRET
    ADMIN_TOKEN                     required for /issue, /list and /account/plan
    SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASSWORD / SMTP_FROM / SMTP_SECURITY
    MERCHANT_STORE (default merchant/merchant_data.json)
    ACCOUNTS_DB (default merchant/accounts.db)  ACCOUNT_SECRET
    MERCHANT_HOST (default 127.0.0.1)  MERCHANT_PORT (default 8091)  PUBLIC_BASE_URL

Run:  .venv/Scripts/python merchant/relay.py
Put it behind HTTPS (nginx / caddy / Cloudflare Tunnel) and point the payment providers at it.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "merchant"))

import merchant_core as mc  # noqa: E402
import accounts as acc  # noqa: E402
from sharkyclips import license as lic  # noqa: E402
from sharkyclips.errors import ClipShiftError  # noqa: E402

ROBOKASSA_PAY_URL = "https://auth.robokassa.ru/Merchant/Index.aspx"

_accounts: acc.AccountStore | None = None
_accounts_lock = __import__("threading").Lock()
_ERROR_STATUS = {"code_rate": 429, "code_invalid": 400, "code_expired": 400, "account_email": 400,
                 "account_device": 400, "device_limit": 409, "session_invalid": 401}


def get_accounts() -> acc.AccountStore:
    """One AccountStore per relay process (re-created in tests after ACCOUNTS_DB changes)."""
    global _accounts
    path = os.environ.get("ACCOUNTS_DB") or ""
    with _accounts_lock:
        if _accounts is None or (path and str(_accounts.path) != str(Path(path))):
            _accounts = acc.AccountStore(path or None)
        return _accounts


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _private_key():
    return os.environ.get("CLIPSHIFT_LICENSE_PRIVATE_KEY") or None


def _admin_ok(headers) -> bool:
    token = _env("ADMIN_TOKEN")
    if not token:
        return False
    got = ""
    for name, value in headers.items():
        if name.lower() == "authorization" and value.lower().startswith("bearer "):
            got = value[7:].strip()
    return bool(got) and secrets.compare_digest(got, token)


class RelayHandler(BaseHTTPRequestHandler):
    server_version = "ClipShiftMerchant/1.0"

    # ── helpers ──────────────────────────────────────────────────────────────

    def _send(self, code: int, body: str, content_type: str = "text/plain; charset=utf-8") -> None:
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _base_url(self) -> str:
        base = _env("PUBLIC_BASE_URL").rstrip("/")
        if base:
            return base
        return f"http://{self.headers.get('Host') or '127.0.0.1'}"

    def _bearer_body(self) -> dict | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 65536:
            return None
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return None
        return body if isinstance(body, dict) else None

    # ── routes ───────────────────────────────────────────────────────────────

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/health":
            self._json(200, {"ok": True, "time": time.time()})
        elif url.path == "/pay/rf":
            self._pay_rf(params)
        elif url.path == "/thanks":
            self._send(200, _THANKS_HTML, "text/html; charset=utf-8")
        elif url.path == "/list":
            if not _admin_ok(self.headers):
                self._json(401, {"error": "admin token required"})
                return
            store = mc.IssuanceStore()
            self._json(200, {"records": store.all()})
        elif url.path == "/account/users":
            if not _admin_ok(self.headers):
                self._json(401, {"error": "admin token required"})
                return
            self._json(200, {"users": get_accounts().list_users()})
        else:
            self._json(404, {"error": "not found"})

    def _pay_rf(self, params: dict[str, str]) -> None:
        """Build a signed Robokassa payment link and redirect the buyer to it."""
        login = _env("ROBOKASSA_MERCHANT_LOGIN")
        password1 = _env("ROBOKASSA_PASSWORD1")
        if not login or not password1:
            self._json(500, {"error": "Robokassa is not configured (ROBOKASSA_MERCHANT_LOGIN / ROBOKASSA_PASSWORD1)."})
            return
        email = str(params.get("email") or "").strip().lower()
        if not mc.is_email(email):
            self._send(400, "Укажите корректный email — на него придёт ключ лицензии.\n"
                            "Enter a valid email; the license key is sent to it.\n")
            return
        inv_id = str(int(time.time())) + secrets.token_hex(3)
        out_sum = _env("ROBOKASSA_PRICE", mc.DEFAULT_RF_PRICE)
        algo = _env("ROBOKASSA_HASH", "md5")
        base = self._base_url()
        # Shp_email is signed and always comes back in the ResultURL (no need for the cabinet's
        # "ask the buyer for E-Mail" checkbox); Email just pre-fills the payment form.
        shp = {"email": email}
        query = {
            "MerchantLogin": login,
            "OutSum": out_sum,
            "InvId": inv_id,
            "Description": "ClipShift Pro - 1 month",
            "Culture": "ru",
            "Email": email,  # pre-fills the buyer's email on the payment page (not part of the signature)
            "Shp_email": email,
            "ResultURL": f"{base}/webhook/robokassa",
            "SuccessURL": f"{base}/thanks",
            "SignatureValue": mc.robokassa_pay_signature(login, out_sum, inv_id, password1, algo, shp=shp),
        }
        from urllib.parse import urlencode
        self.send_response(302)
        self.send_header("Location", f"{ROBOKASSA_PAY_URL}?{urlencode(query)}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path == "/webhook/paddle":
            self._paddle_webhook()
        elif url.path == "/webhook/robokassa":
            self._robokassa_webhook()
        elif url.path == "/issue":
            self._manual_issue()
        elif url.path == "/account/request-code":
            self._account_request_code()
        elif url.path == "/account/verify":
            self._account_verify()
        elif url.path == "/account/refresh":
            self._account_refresh()
        elif url.path == "/account/signout":
            self._account_signout()
        elif url.path == "/account/plan":
            self._account_plan()
        else:
            self._json(404, {"error": "not found"})

    # ── accounts (1.2.125): email-code sign-in + signed entitlement tokens ─────

    def _account_error(self, exc: ClipShiftError) -> None:
        code = getattr(exc, "code", None) or "account_error"
        self._json(_ERROR_STATUS.get(code, 400),
                   {"ok": False, "error": exc.message, "hint": exc.hint, "code": code})

    def _account_request_code(self) -> None:
        body = self._bearer_body() or {}
        try:
            store = get_accounts()
            mail = acc.normalize_email(str(body.get("email") or ""))
            code = store.request_code(mail)
        except ClipShiftError as exc:
            self._account_error(exc)
            return
        sent = acc.send_login_code_email(mail, code)
        if not sent.get("sent"):
            # No SMTP (local dev relay): keep the code in the server log so sign-in still works.
            self._server_log(f"accounts: SMTP unavailable ({sent.get('error')}); code for {mail}: {code}")
        else:
            self._server_log(f"accounts: sign-in code sent to {mail}")
        self._json(200, {"ok": True, "sent": bool(sent.get("sent"))})

    def _account_verify(self) -> None:
        body = self._bearer_body() or {}
        try:
            result = get_accounts().verify_code(
                str(body.get("email") or ""), str(body.get("code") or ""),
                str(body.get("device_id") or ""), str(body.get("device_name") or ""),
                private_key=_private_key(),
            )
        except ClipShiftError as exc:
            self._account_error(exc)
            return
        self._server_log(f"accounts: sign-in {result.get('email')} tier={result.get('tier')}")
        self._json(200, result)

    def _account_refresh(self) -> None:
        body = self._bearer_body() or {}
        try:
            result = get_accounts().refresh(
                str(body.get("session_token") or ""), str(body.get("device_id") or ""),
                private_key=_private_key(),
            )
        except ClipShiftError as exc:
            self._account_error(exc)
            return
        self._json(200, result)

    def _account_signout(self) -> None:
        body = self._bearer_body() or {}
        try:
            result = get_accounts().signout(str(body.get("session_token") or ""),
                                            str(body.get("device_id") or ""))
        except ClipShiftError as exc:
            self._account_error(exc)
            return
        self._json(200, result)

    def _account_plan(self) -> None:
        if not _admin_ok(self.headers):
            self._json(401, {"error": "admin token required"})
            return
        body = self._bearer_body() or {}
        try:
            days = body.get("days")
            result = get_accounts().set_plan(str(body.get("email") or ""),
                                             str(body.get("tier") or "pro"),
                                             float(days) if days is not None else None)
        except (ClipShiftError, ValueError) as exc:
            self._json(400, {"error": str(exc)})
            return
        self._json(200, result)

    def _sync_subscription(self, email: str, source: str, payment_id: str, *, extend_days: float | None = None,
                           expires_at: float | None = None) -> None:
        """Mirror a paid order into the accounts DB (best effort: the key flow already succeeded)."""
        try:
            get_accounts().activate_subscription(email, source, payment_id, expires_at=expires_at,
                                                 extend_days=extend_days)
        except Exception as exc:  # noqa: BLE001 - never fail a paid webhook because of the account mirror
            self._server_log(f"accounts: subscription sync failed for {email} ({source} {payment_id}): {exc}")

    def _paddle_webhook(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        signature = self.headers.get("Paddle-Signature") or ""
        try:
            result = mc.handle_paddle_event(
                raw, signature,
                secret=_env("PADDLE_WEBHOOK_SECRET") or None,
                private_key=_private_key(),
            )
        except lic.ClipShiftError as exc:
            self._json(400, {"error": str(exc)})
            return
        action = result.get("action")
        if action == "issued":
            rec = result.get("record") or {}
            period = rec.get("expires_at")
            self._sync_subscription(str(rec.get("email") or ""), "paddle",
                                    f"{rec.get('license_id') or ''}:{period}", expires_at=period)
            self._json(200, {"ok": True, "action": "issued", "email": rec.get("email"),
                             "emailed": rec.get("emailed"), "email_error": rec.get("email_error")})
        elif action in ("already_issued", "deactivate", "ignored"):
            if action == "deactivate":
                try:
                    get_accounts().deactivate_subscription(email=str(result.get("email") or ""),
                                                           subscription_id=str(result.get("subscription_id") or ""))
                except Exception as exc:  # noqa: BLE001
                    self._server_log(f"accounts: paddle deactivate sync failed: {exc}")
            self._json(200, {"ok": True, "action": action})
        else:
            self._json(200, {"ok": True, "action": action})

    def _robokassa_webhook(self) -> None:
        """Robokassa ResultURL: verify the Password#2 signature, issue the key, answer OK{InvId}."""
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        params = {k: v[0] for k, v in parse_qs(raw).items()}
        login = _env("ROBOKASSA_MERCHANT_LOGIN")
        password2 = _env("ROBOKASSA_PASSWORD2")
        algo = _env("ROBOKASSA_HASH", "md5")
        inv_id = str(params.get("InvId") or "")
        out_sum = str(params.get("OutSum") or "")
        given = str(params.get("SignatureValue") or "")
        if not login or not password2 or not inv_id:
            self._send(400, "ERROR\n")
            return
        expected = mc.robokassa_result_signature(
            out_sum, inv_id, password2, algo, shp=mc.robokassa_shp(params))
        if not given or not secrets.compare_digest(given.lower(), expected.lower()):
            self._server_log(f"robokassa: bad signature for InvId={inv_id}")
            self._send(400, "ERROR\n")
            return
        if not mc.robokassa_amount_ok(_env("ROBOKASSA_PRICE", mc.DEFAULT_RF_PRICE), out_sum):
            self._server_log(f"robokassa: amount mismatch InvId={inv_id} OutSum={out_sum}")
            self._send(400, "ERROR\n")
            return
        email = str(params.get("EMail") or params.get("Shp_email") or "").strip().lower()
        if not mc.is_email(email):
            # Payment is real but we have no email: answer OK (Robokassa would retry forever) and let
            # the owner issue manually from the cabinet / Telegram notification via /issue.
            self._server_log(f"robokassa: paid InvId={inv_id} but no buyer email — issue manually")
            self._send(200, f"OK{inv_id}\n")
            return
        try:
            record = mc.issue_key(
                email, source="robokassa", license_id=inv_id,
                days=30, plan="monthly", private_key=_private_key(),
            )
        except Exception as exc:  # issuance failed: 500 makes Robokassa retry later
            self._server_log(f"robokassa: issuance failed InvId={inv_id}: {exc}")
            self._send(500, "ERROR\n")
            return
        self._sync_subscription(email, "robokassa", inv_id, extend_days=30)
        self._server_log(f"robokassa: issued for {email} InvId={inv_id} emailed={record.get('emailed')}")
        self._send(200, f"OK{inv_id}\n")

    def _manual_issue(self) -> None:
        if not _admin_ok(self.headers):
            self._json(401, {"error": "admin token required"})
            return
        body = self._bearer_body() or {}
        email = str(body.get("email") or "").strip().lower()
        if not mc.is_email(email):
            self._json(400, {"error": "email is required and must be valid"})
            return
        days = body.get("days")
        try:
            days = float(days) if days is not None else 30.0
        except (TypeError, ValueError):
            self._json(400, {"error": "days must be a number"})
            return
        try:
            record = mc.issue_key(
                email, source="manual", days=days, plan="monthly",
                private_key=_private_key(), send_email=bool(body.get("email_key", True)),
            )
            if body.get("account", True):
                get_accounts().activate_subscription(email, "manual", f"manual:{record.get('id')}",
                                                     extend_days=days)
        except Exception as exc:
            self._json(500, {"error": str(exc)})
            return
        self._json(200, {"ok": True, "record": record})

    def log_message(self, fmt: str, *args) -> None:  # quieter, structured
        self._server_log(f"{self.address_string()} {fmt % args}")

    @staticmethod
    def _server_log(message: str) -> None:
        print(f"[merchant {time.strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


_THANKS_HTML = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ClipShift Pro — оплата получена</title>
<style>body{font-family:system-ui,sans-serif;background:#0b0e14;color:#e8ecf3;display:flex;
align-items:center;justify-content:center;min-height:100vh;margin:0}
.card{max-width:520px;padding:32px;background:#141a24;border-radius:16px;text-align:center}
h1{font-size:22px;margin:0 0 12px}p{color:#aab4c4;line-height:1.5}</style></head>
<body><div class="card"><h1>Оплата получена 🎉</h1>
<p>Pro привязан к email, указанному при оплате. На него же пришло письмо с запасным ключом лицензии (проверьте «Спам», если нет).</p>
<p>Вход: ClipShift → Настройки → Лицензия → укажите email → «Получить код» → введите 6-значный код из письма.</p>
<p>Ничего не пришло за 10 минут? Напишите нам — включим Pro вручную.</p></div></body></html>
"""


def main() -> int:
    host = _env("MERCHANT_HOST", "127.0.0.1")
    port = int(_env("MERCHANT_PORT", "8091"))
    if not _private_key():
        print("CLIPSHIFT_LICENSE_PRIVATE_KEY is not set — key issuance will fail.\n"
              "Generate one with: python scripts/clipshift_license_tool.py keygen --out private.json",
              file=sys.stderr)
    server = ThreadingHTTPServer((host, port), RelayHandler)
    print(f"ClipShift merchant relay listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
