"""ClipShift merchant core: license issuance, Robokassa signatures, email delivery, order store.

Merchant side only (never shipped to users): this module needs the private license signing key
(``CLIPSHIFT_LICENSE_PRIVATE_KEY`` or the file from ``scripts/clipshift_license_tool.py keygen``).
``relay.py`` is the HTTP server on top of it; ``issue_key.py`` is the offline CLI.

Single source of truth for key signing stays ``backend/sharkyclips/license.py`` — this module only
adds: a durable issuance store (JSON file, dedupe + audit), Robokassa payment-form / ResultURL
signature helpers and SMTP delivery of the key to the buyer.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import smtplib
import sys
import threading
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sharkyclips import license as lic  # noqa: E402

# Monthly price for the Russian Federation (PROMO.md / the app's pricing page).
DEFAULT_RF_PRICE = "499.00"
# Robokassa allows these hashes in the shop's technical settings (md4 is not in hashlib; ask support
# if you really need it — the default shop hash is md5).
ROBOKASSA_HASHES = ("md5", "sha1", "sha256", "sha256_emv")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_email(value: str) -> bool:
    return bool(_EMAIL_RE.match(str(value or "").strip()))


# ──────────────────────────────────────────────────────────────────────────────
# Robokassa signatures
# ──────────────────────────────────────────────────────────────────────────────


def robokassa_hash(payload: str, algo: str = "md5") -> str:
    """Hex digest for Robokassa's checksums (docs.robokassa.ru)."""
    algo = (algo or "md5").strip().lower()
    if algo not in ROBOKASSA_HASHES:
        raise ValueError(f"Unsupported Robokassa hash '{algo}' (allowed: {', '.join(ROBOKASSA_HASHES)}).")
    digest = hashlib.new(algo, payload.encode("utf-8")).hexdigest()
    return digest.upper() if algo.endswith("_emv") else digest


def robokassa_pay_signature(
    login: str,
    out_sum: str,
    inv_id: str,
    password1: str,
    algo: str = "md5",
    shp: dict[str, str] | None = None,
) -> str:
    """Checksum for a payment link / form POST (Password#1): MerchantLogin:OutSum:InvId:Password#1[:Shp_name=value:...]."""
    base = f"{login}:{out_sum}:{inv_id}:{password1}"
    if shp:
        pairs = ":".join(f"Shp_{name}={shp[name]}" for name in sorted(shp))
        base = f"{base}:{pairs}"
    return robokassa_hash(base, algo)


def robokassa_result_signature(
    out_sum: str,
    inv_id: str,
    password2: str,
    algo: str = "md5",
    shp: dict[str, str] | None = None,
) -> str:
    """Checksum for a ResultURL notification (Password#2): OutSum:InvId:Password#2[:Shp_name=value:...].

    shp pairs are appended in alphabetical order of their names, ``Shp_name=value`` joined with ``:``.
    """
    base = f"{out_sum}:{inv_id}:{password2}"
    if shp:
        pairs = ":".join(f"Shp_{name}={shp[name]}" for name in sorted(shp))
        base = f"{base}:{pairs}"
    return robokassa_hash(base, algo)


def robokassa_amount_ok(expected: str, got: str) -> bool:
    """Compare OutSum tolerantly: the test shop sends '100.00', production '100.000000'."""
    try:
        return abs(float(expected) - float(got)) < 0.005
    except (TypeError, ValueError):
        return False


def robokassa_shp(params: dict[str, Any]) -> dict[str, str]:
    """Pick the Shp_* pairs out of a ResultURL / SuccessURL query."""
    return {str(k)[4:]: str(v) for k, v in params.items() if str(k).startswith("Shp_")}


# ──────────────────────────────────────────────────────────────────────────────
# Issuance store (JSON file; one process owns it — the relay and the CLI must not run at once)
# ──────────────────────────────────────────────────────────────────────────────

_DEFAULT_STORE = ROOT / "merchant" / "merchant_data.json"
_store_lock = threading.RLock()


class IssuanceStore:
    """Durable record of every key this merchant issued (dedupe + audit trail)."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get("MERCHANT_STORE") or _DEFAULT_STORE)

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"records": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {"records": []}
        if not isinstance(data, dict) or not isinstance(data.get("records"), list):
            return {"records": []}
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def find(self, *, source: str = "", license_id: str = "", expires_at: float | None = None) -> dict[str, Any] | None:
        """The record for the same order / subscription period, so retries never re-issue or re-email."""
        with _store_lock:
            for rec in self._read()["records"]:
                if rec.get("source") != source:
                    continue
                if license_id and str(rec.get("license_id")) != str(license_id):
                    continue
                if expires_at is not None:
                    rec_exp = rec.get("expires_at")
                    if rec_exp is None or abs(float(rec_exp) - float(expires_at)) > 1:
                        continue
                return rec
        return None

    def add(self, record: dict[str, Any]) -> None:
        with _store_lock:
            data = self._read()
            data["records"].append(record)
            self._write(data)

    def mark_emailed(self, record: dict[str, Any]) -> None:
        with _store_lock:
            data = self._read()
            for rec in data["records"]:
                if rec.get("id") == record.get("id"):
                    rec["emailed"] = True
                    rec["emailed_at"] = time.time()
            self._write(data)

    def all(self) -> list[dict[str, Any]]:
        with _store_lock:
            return list(self._read()["records"])


def issue_key(
    email: str,
    *,
    source: str,
    license_id: str = "",
    expires_at: float | None = None,
    plan: str = "monthly",
    days: float | None = None,
    private_key: dict[str, Any] | str | None = None,
    now: float | None = None,
    store: IssuanceStore | None = None,
    send_email: bool = True,
) -> dict[str, Any]:
    """Mint (or reuse) a signed Pro key for ``email`` and record it. Returns the record."""
    mail = str(email or "").strip().lower()
    if not is_email(mail):
        raise ValueError(f"'{email}' is not a valid buyer email.")
    store = store or IssuanceStore()
    if not license_id and days is not None:
        license_id = f"{source}-{int((now if now is not None else time.time()))}"
    if license_id and days is not None:
        # Retry of one order (Robokassa ResultURL can arrive later): the period is pinned to the
        # first issuance, so the retry reuses the stored key instead of minting a new expiry.
        # Paddle passes an explicit expires_at (billing period) and is matched by handle_paddle_event.
        first = store.find(source=source, license_id=license_id)
        if first:
            first.setdefault("email", mail)
            return first
    if days is not None and expires_at is None:
        expires_at = (now if now is not None else time.time()) + days * 86400
    key = lic.make_license_key(
        mail,
        lic.TIER_PRO,
        expires_at=expires_at,
        license_id=license_id,
        plan=plan,
        now=now,
        private_key=private_key,
    )
    record = {
        "id": int(time.time() * 1000),
        "email": mail,
        "tier": lic.TIER_PRO,
        "plan": plan,
        "license_id": license_id or None,
        "expires_at": expires_at,
        "source": source,
        "created_at": now if now is not None else time.time(),
        "license_key": key,
        "emailed": False,
    }
    if send_email:
        result = send_license_email(record)
        record["emailed"] = bool(result.get("sent"))
        record["email_error"] = result.get("error")
    store.add(record)
    if record.get("emailed"):
        store.mark_emailed(record)
    return record


# ──────────────────────────────────────────────────────────────────────────────
# Paddle webhook (wrapper: signature check + store dedupe + email)
# ──────────────────────────────────────────────────────────────────────────────


def handle_paddle_event(
    raw_body: bytes,
    signature_header: str,
    *,
    secret: str | None = None,
    private_key: dict[str, Any] | str | None = None,
    store: IssuanceStore | None = None,
    send_email: bool = True,
    now: float | None = None,
) -> dict[str, Any]:
    """Verify one Paddle Billing webhook and issue / skip a key. Returns the action for the caller."""
    result = lic.handle_paddle_webhook(
        raw_body, signature_header, raw_body=raw_body,
        secret=secret, private_key=private_key, now=now,
    )
    action = str(result.get("action") or "ignored")
    store = store or IssuanceStore()
    if action == "activate":
        email = str(result.get("email") or "")
        sub_id = str(result.get("subscription_id") or "")
        expires_at = result.get("expires_at")
        # Dedupe on (subscription, billing period): a repeated event for the same period reuses the
        # key; a renewed period (new expires_at) mints a new one.
        existing = None
        if sub_id:
            if expires_at is not None:
                existing = store.find(source="paddle", license_id=sub_id, expires_at=expires_at)
            else:
                existing = store.find(source="paddle", license_id=sub_id)
        if existing:  # Paddle repeats events; never mint or email twice for one billing period.
            return {"action": "already_issued", "record": existing, "event": result.get("event")}
        record = issue_key(
            email,
            source="paddle",
            license_id=sub_id,
            expires_at=expires_at,
            plan=str(result.get("plan") or "monthly"),
            private_key=private_key,
            now=now,
            store=store,
            send_email=send_email,
        )
        return {"action": "issued", "record": record, "event": result.get("event")}
    return {"action": action, "email": result.get("email"), "event": result.get("event")}


# ──────────────────────────────────────────────────────────────────────────────
# Email delivery (SMTP; the key goes to the buyer)
# ──────────────────────────────────────────────────────────────────────────────


def _smtp_config() -> dict[str, str]:
    return {
        "host": os.environ.get("SMTP_HOST", "").strip(),
        "port": (os.environ.get("SMTP_PORT") or "465").strip(),
        "user": os.environ.get("SMTP_USER", "").strip(),
        "password": os.environ.get("SMTP_PASSWORD", "").strip(),
        "from": (os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER", "")).strip(),
        "security": (os.environ.get("SMTP_SECURITY") or "ssl").strip().lower(),
    }


def email_configured() -> bool:
    cfg = _smtp_config()
    return bool(cfg["host"] and cfg["from"])


def send_license_email(record: dict[str, Any]) -> dict[str, Any]:
    """Send the buyer their key. Returns {'sent': bool, 'error': str|None}; never raises."""
    cfg = _smtp_config()
    if not cfg["host"] or not cfg["from"]:
        return {"sent": False, "error": "SMTP not configured (SMTP_HOST / SMTP_FROM)."}
    to = str(record.get("email") or "")
    if not is_email(to):
        return {"sent": False, "error": "Record has no valid buyer email."}
    key = str(record.get("license_key") or "")
    expires = record.get("expires_at")
    expires_text = time.strftime("%d.%m.%Y", time.gmtime(float(expires))) if expires else "бессрочно"
    subject = "ClipShift Pro — как войти (и ключ на запас)"
    text = (
        "Спасибо за покупку ClipShift Pro!\n\n"
        f"Pro привязан к вашему email: {to}\n"
        f"Подписка действует до: {expires_text}\n\n"
        "Как войти (ничего копировать не нужно):\n"
        "1. Откройте ClipShift → Настройки → Лицензия.\n"
        "2. Укажите этот email и нажмите «Получить код».\n"
        "3. Введите 6-значный код из письма — Pro активен.\n\n"
        "Запасной вариант — ключ лицензии:\n\n"
        f"{key}\n\n"
        "Его можно ввести в разделе «У меня есть ключ лицензии» вместе с этим email.\n\n"
        "Если что-то не работает — ответьте на это письмо.\n"
    )
    html = (
        "<p>Спасибо за покупку <b>ClipShift Pro</b>!</p>"
        f"<p>Pro привязан к вашему email: <b>{to}</b><br>Подписка действует до: <b>{expires_text}</b></p>"
        "<p>Как войти (ничего копировать не нужно):</p>"
        "<ol><li>Откройте ClipShift → Настройки → Лицензия.</li>"
        "<li>Укажите этот email и нажмите «Получить код».</li>"
        "<li>Введите 6-значный код из письма — Pro активен.</li></ol>"
        "<p>Запасной вариант — ключ лицензии:</p>"
        f"<p><code style=\"font-size:12px;word-break:break-all\">{key}</code></p>"
        "<p>Его можно ввести в разделе «У меня есть ключ лицензии» вместе с этим email.</p>"
        "<p>Если что-то не работает — ответьте на это письмо.</p>"
    )
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["from"]
    msg["To"] = to
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    try:
        if cfg["security"] == "ssl":
            server = smtplib.SMTP_SSL(cfg["host"], int(cfg["port"]), timeout=20)
        else:
            server = smtplib.SMTP(cfg["host"], int(cfg["port"]), timeout=20)
            if cfg["security"] == "starttls":
                server.starttls()
        try:
            if cfg["user"]:
                server.login(cfg["user"], cfg["password"])
            server.send_message(msg)
        finally:
            server.quit()
    except (OSError, smtplib.SMTPException) as exc:
        return {"sent": False, "error": str(exc)}
    return {"sent": True, "error": None}
