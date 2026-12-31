"""ClipShift accounts: email-code sign-in, subscriptions, devices, entitlement tokens (SQLite).

Runs on the merchant relay only. The desktop app never sees this database: it asks the relay for
a sign-in code, then receives a short-lived signed entitlement token (the same ``CS1`` key format
as before, bound to this PC and valid offline for up to 30 days).

Model (1.2.125):
    users        email, plan ("free" / "pro"), plan_expires_at (NULL = forever), source, sub id
    login_codes  6-digit codes hashed with a server secret, 10 min TTL, 5 attempts, 60 s resend
    devices      one row per e-mail + PC; Free allows 1 device, Pro unlimited
    sessions     random bearer token (hashed at rest), 180 days
    payments     (source, payment_id) dedupe so webhook retries never extend a subscription twice

Environment:
    ACCOUNTS_DB       path to the SQLite file (default merchant/accounts.db; relay uses /opt/clipshift/data/accounts.db)
    ACCOUNT_SECRET    HMAC secret for login codes (falls back to the license private key)
    SMTP_*            same variables as merchant_core (SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASSWORD / SMTP_FROM / SMTP_SECURITY)
"""

from __future__ import annotations

import hashlib
import hmac
import html
import os
import re
import secrets
import smtplib
import sqlite3
import sys
import threading
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from sharkyclips import license as lic  # noqa: E402
from sharkyclips.errors import ClipShiftError  # noqa: E402

CODE_TTL_SECONDS = 600
CODE_MAX_ATTEMPTS = 5
CODE_RESEND_SECONDS = 60
DEVICE_FREE_LIMIT = 1
TOKEN_DAYS = 30
SESSION_DAYS = 180

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CODE_RE = re.compile(r"^\d{6}$")


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def is_email(value: str) -> bool:
    return bool(_EMAIL_RE.match(str(value or "").strip()))


def normalize_email(value: str) -> str:
    mail = str(value or "").strip().lower()
    if not is_email(mail):
        raise ClipShiftError("Enter a valid email address.", "Example: name@example.com", code="account_email")
    return mail


def _norm_device(device_id: str) -> str:
    dev = str(device_id or "").strip().upper()
    if not dev or len(dev) > 128 or not re.fullmatch(r"[0-9A-Z._:-]+", dev):
        raise ClipShiftError("Missing device id.", code="account_device")
    return dev


_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    email TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    plan TEXT NOT NULL DEFAULT 'free',
    plan_expires_at REAL,
    plan_source TEXT,
    subscription_id TEXT,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS login_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS login_codes_email ON login_codes(email);
CREATE TABLE IF NOT EXISTS devices (
    email TEXT NOT NULL,
    device_id TEXT NOT NULL,
    name TEXT,
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    PRIMARY KEY (email, device_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    device_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_email ON sessions(email);
CREATE TABLE IF NOT EXISTS payments (
    source TEXT NOT NULL,
    payment_id TEXT NOT NULL,
    email TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (source, payment_id)
);
"""


def _smtp_config() -> dict[str, str]:
    return {
        "host": _env("SMTP_HOST"),
        "port": _env("SMTP_PORT", "465"),
        "user": _env("SMTP_USER"),
        "password": _env("SMTP_PASSWORD"),
        "from": _env("SMTP_FROM") or _env("SMTP_USER"),
        "security": _env("SMTP_SECURITY", "ssl").lower(),
    }


def email_configured() -> bool:
    cfg = _smtp_config()
    return bool(cfg["host"] and cfg["from"])


def send_login_code_email(email: str, code: str, ttl_minutes: int = CODE_TTL_SECONDS // 60) -> dict[str, Any]:
    """Send the 6-digit sign-in code. Returns {'sent': bool, 'error': str|None}; never raises."""
    cfg = _smtp_config()
    if not cfg["host"] or not cfg["from"]:
        return {"sent": False, "error": "SMTP not configured (SMTP_HOST / SMTP_FROM)."}
    to = str(email or "").strip()
    if not is_email(to):
        return {"sent": False, "error": "No valid buyer email."}
    subject = "ClipShift — код входа"
    text = (
        "Здравствуйте!\n\n"
        f"Ваш код для входа в ClipShift: {code}\n\n"
        f"Код действует {ttl_minutes} минут. Если вы не запрашивали его, просто проигнорируйте письмо.\n\n"
        "Введите код в приложении: ClipShift → Настройки → Лицензия → «Войти по email».\n\n"
        "— ClipShift\n"
        f"Code to sign in to ClipShift: {code} (valid for {ttl_minutes} minutes).\n"
    )
    safe_code = html.escape(code)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["from"]
    msg["To"] = to
    msg.set_content(text)
    msg.add_alternative(
        f"<p>Здравствуйте!</p><p>Ваш код для входа в <b>ClipShift</b>:</p>"
        f"<p style=\"font-size:28px;font-weight:700;letter-spacing:6px\">{safe_code}</p>"
        f"<p>Код действует {ttl_minutes} минут. Если вы не запрашивали его, просто проигнорируйте письмо.</p>"
        "<p>Введите код в приложении: ClipShift → Настройки → Лицензия.</p>",
        subtype="html",
    )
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
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        return {"sent": False, "error": str(exc)}
    return {"sent": True, "error": None}


class AccountStore:
    """SQLite account store. One relay process owns it; every method is safe across threads."""

    def __init__(self, path: str | Path | None = None, secret: str | None = None):
        self.path = Path(path or _env("ACCOUNTS_DB") or ROOT / "merchant" / "accounts.db")
        self._secret = (secret or _env("ACCOUNT_SECRET") or _env("CLIPSHIFT_LICENSE_PRIVATE_KEY")
                        or "clipshift-accounts-dev-secret").encode("utf-8")
        self._lock = threading.RLock()
        self._init()

    # ── storage ──────────────────────────────────────────────────────────────

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=15)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        return con

    def _init(self) -> None:
        with self._lock:
            con = self._connect()
            try:
                con.executescript(_SCHEMA)
                con.commit()
            finally:
                con.close()

    def _code_hash(self, email: str, code: str) -> str:
        return hmac.new(self._secret, f"code:{email}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()

    def _token_hash(self, token: str) -> str:
        return hashlib.sha256(f"session:{token}".encode("utf-8")).hexdigest()

    def _user(self, con: sqlite3.Connection, email: str) -> sqlite3.Row | None:
        return con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()

    # ── login codes ──────────────────────────────────────────────────────────

    def request_code(self, email: str, now: float | None = None) -> str:
        """Create a fresh 6-digit code for ``email`` (rate limited) and return the plain code."""
        mail = normalize_email(email)
        t = float(now if now is not None else time.time())
        with self._lock:
            con = self._connect()
            try:
                last = con.execute("SELECT created_at FROM login_codes WHERE email=? ORDER BY id DESC LIMIT 1",
                                   (mail,)).fetchone()
                if last and t - float(last["created_at"]) < CODE_RESEND_SECONDS:
                    wait = int(CODE_RESEND_SECONDS - (t - float(last["created_at"]))) + 1
                    raise ClipShiftError("A sign-in code was just sent.", f"Wait {wait} s and try again.",
                                         code="code_rate")
                code = f"{secrets.randbelow(1_000_000):06d}"
                con.execute("DELETE FROM login_codes WHERE email=?", (mail,))
                con.execute("INSERT INTO login_codes(email, code_hash, expires_at, attempts, created_at) "
                            "VALUES (?,?,?,0,?)", (mail, self._code_hash(mail, code), t + CODE_TTL_SECONDS, t))
                con.commit()
            finally:
                con.close()
        return code

    def verify_code(self, email: str, code: str, device_id: str, device_name: str = "", *,
                    private_key: Any = None, now: float | None = None) -> dict[str, Any]:
        """Check the sign-in code, register this PC, create a session and return a signed token."""
        mail = normalize_email(email)
        dev = _norm_device(device_id)
        entered = str(code or "").strip()
        t = float(now if now is not None else time.time())
        if not _CODE_RE.match(entered):
            raise ClipShiftError("Enter the 6-digit code from the email.", code="code_invalid")
        with self._lock:
            con = self._connect()
            try:
                row = con.execute("SELECT * FROM login_codes WHERE email=? ORDER BY id DESC LIMIT 1",
                                  (mail,)).fetchone()
                if not row:
                    raise ClipShiftError("Request a sign-in code first.", code="code_invalid")
                if t > float(row["expires_at"]):
                    con.execute("DELETE FROM login_codes WHERE email=?", (mail,))
                    con.commit()
                    raise ClipShiftError("That code has expired.", "Send a new code.", code="code_expired")
                if int(row["attempts"]) >= CODE_MAX_ATTEMPTS:
                    con.execute("DELETE FROM login_codes WHERE email=?", (mail,))
                    con.commit()
                    raise ClipShiftError("Too many wrong attempts.", "Send a new code.", code="code_invalid")
                if not hmac.compare_digest(self._code_hash(mail, entered), str(row["code_hash"])):
                    con.execute("UPDATE login_codes SET attempts = attempts + 1 WHERE id=?", (row["id"],))
                    con.commit()
                    raise ClipShiftError("That code isn't right.", "Check the email or send a new code.",
                                         code="code_invalid")
                con.execute("DELETE FROM login_codes WHERE email=?", (mail,))
                user = self._user(con, mail)
                if not user:
                    con.execute("INSERT INTO users(email, created_at, plan, updated_at) VALUES (?,?,'free',?)",
                                (mail, t, t))
                plan, plan_exp = self._entitlement(con, mail, t)
                if plan == "pro":
                    con.execute("INSERT INTO devices(email, device_id, name, first_seen_at, last_seen_at) "
                                "VALUES (?,?,?,?,?) ON CONFLICT(email, device_id) DO UPDATE SET "
                                "last_seen_at=excluded.last_seen_at, name=excluded.name",
                                (mail, dev, str(device_name or "")[:120] or None, t, t))
                else:
                    limit = max(1, int(_env("ACCOUNT_FREE_DEVICES", str(DEVICE_FREE_LIMIT))))
                    others = [r["device_id"] for r in con.execute(
                        "SELECT device_id FROM devices WHERE email=? AND device_id<>? AND last_seen_at>?",
                        (mail, dev, t - SESSION_DAYS * 86400)).fetchall()]
                    if len(others) >= limit:
                        raise ClipShiftError(
                            "The Free plan works on one computer only.",
                            "Sign out on the other computer, or get Pro to use it on as many computers as you like.",
                            code="device_limit")
                    con.execute("INSERT INTO devices(email, device_id, name, first_seen_at, last_seen_at) "
                                "VALUES (?,?,?,?,?) ON CONFLICT(email, device_id) DO UPDATE SET "
                                "last_seen_at=excluded.last_seen_at, name=excluded.name",
                                (mail, dev, str(device_name or "")[:120] or None, t, t))
                token = secrets.token_urlsafe(32)
                con.execute("INSERT INTO sessions(token_hash, email, device_id, created_at, last_seen_at, expires_at) "
                            "VALUES (?,?,?,?,?,?)",
                            (self._token_hash(token), mail, dev, t, t, t + SESSION_DAYS * 86400))
                con.commit()
                result = self._issue(con, mail, dev, plan, plan_exp, t, private_key)
            finally:
                con.close()
        result["session_token"] = token
        return result

    def _entitlement(self, con: sqlite3.Connection, email: str, now: float) -> tuple[str, float | None]:
        user = self._user(con, email)
        if not user or user["plan"] != "pro":
            return "free", None
        exp = user["plan_expires_at"]
        if exp is None:
            return "pro", None
        exp = float(exp)
        if exp > now:
            return "pro", exp
        return "free", None

    def _issue(self, con: sqlite3.Connection, email: str, device_id: str, plan: str,
               plan_exp: float | None, now: float, private_key: Any) -> dict[str, Any]:
        user = self._user(con, email)
        token_exp = now + TOKEN_DAYS * 86400
        if plan == "pro" and plan_exp is not None:
            token_exp = min(token_exp, plan_exp)
        expires_at = plan_exp if plan == "pro" else None
        key = lic.make_license_key(
            email,
            lic.TIER_PRO if plan == "pro" else lic.TIER_FREE,
            expires_at=token_exp,
            sub_expires_at=plan_exp if plan == "pro" else None,
            license_id=str((user["subscription_id"] if user else "") or "account"),
            plan=str((user["plan_source"] if user else "") or "account"),
            machine_id=device_id,
            now=now,
            private_key=private_key,
        )
        return {
            "ok": True,
            "email": email,
            "tier": plan,
            "plan": str((user["plan_source"] if user else "") or "account"),
            "expires_at": expires_at,
            "token_expires_at": token_exp,
            "license_key": key,
        }

    # ── sessions ─────────────────────────────────────────────────────────────

    def _session(self, con: sqlite3.Connection, token: str, device_id: str, now: float) -> sqlite3.Row:
        dev = _norm_device(device_id)
        th = self._token_hash(str(token or ""))
        row = con.execute("SELECT * FROM sessions WHERE token_hash=?", (th,)).fetchone()
        if not row or row["device_id"] != dev or float(row["expires_at"]) <= now:
            raise ClipShiftError("Session expired.", "Sign in again with your email.", code="session_invalid")
        return row

    def refresh(self, session_token: str, device_id: str, *, private_key: Any = None,
                now: float | None = None) -> dict[str, Any]:
        """Extend a valid session and mint a fresh entitlement token for the same device."""
        t = float(now if now is not None else time.time())
        with self._lock:
            con = self._connect()
            try:
                row = self._session(con, session_token, device_id, t)
                mail, dev = str(row["email"]), str(row["device_id"])
                plan, plan_exp = self._entitlement(con, mail, t)
                con.execute("UPDATE sessions SET last_seen_at=? WHERE token_hash=?",
                            (t, self._token_hash(str(session_token))))
                con.execute("UPDATE devices SET last_seen_at=? WHERE email=? AND device_id=?", (t, mail, dev))
                con.commit()
                result = self._issue(con, mail, dev, plan, plan_exp, t, private_key)
            finally:
                con.close()
        result["session_token"] = str(session_token)
        result["device_id"] = _norm_device(device_id)
        return result

    def signout(self, session_token: str, device_id: str, *, now: float | None = None) -> dict[str, Any]:
        """End this device's session; on Free the device slot is freed for another PC."""
        t = float(now if now is not None else time.time())
        th = self._token_hash(str(session_token or ""))
        with self._lock:
            con = self._connect()
            try:
                row = con.execute("SELECT * FROM sessions WHERE token_hash=?", (th,)).fetchone()
                if row:
                    mail, dev = str(row["email"]), str(row["device_id"])
                    con.execute("DELETE FROM sessions WHERE token_hash=?", (th,))
                    plan, _ = self._entitlement(con, mail, t)
                    if plan != "pro" and dev.upper() == _norm_device(device_id):
                        con.execute("DELETE FROM devices WHERE email=? AND device_id=?", (mail, dev))
                    con.commit()
            finally:
                con.close()
        return {"ok": True}

    # ── subscriptions (called by payment webhooks / admin) ───────────────────

    def activate_subscription(self, email: str, source: str, payment_id: str, *,
                              expires_at: float | None = None, extend_days: float | None = None,
                              now: float | None = None) -> dict[str, Any]:
        """Make ``email`` Pro until ``expires_at`` (or extend by ``extend_days`` from the current
        end). Idempotent per (source, payment_id) so webhook retries never extend twice."""
        mail = normalize_email(email)
        src = str(source or "manual")
        pid = str(payment_id or "")
        t = float(now if now is not None else time.time())
        with self._lock:
            con = self._connect()
            try:
                if pid:
                    seen = con.execute("SELECT email FROM payments WHERE source=? AND payment_id=?",
                                       (src, pid)).fetchone()
                    if seen:
                        plan, exp = self._entitlement(con, str(seen["email"]), t)
                        return {"ok": True, "duplicate": True, "email": str(seen["email"]),
                                "tier": plan, "expires_at": exp}
                user = self._user(con, mail)
                if not user:
                    con.execute("INSERT INTO users(email, created_at, plan, updated_at) VALUES (?,?,'free',?)",
                                (mail, t, t))
                    old_plan, old_exp = "free", None
                else:
                    old_plan = str(user["plan"])
                    old_exp = None if user["plan_expires_at"] is None else float(user["plan_expires_at"])
                forever = old_plan == "pro" and old_exp is None
                if forever:
                    new_exp: float | None = None
                elif extend_days is not None:
                    base = max(t, old_exp) if (old_plan == "pro" and old_exp and old_exp > t) else t
                    new_exp = base + float(extend_days) * 86400
                elif expires_at is None:
                    new_exp = None
                else:
                    new_exp = float(expires_at)
                    if old_plan == "pro" and old_exp and old_exp > new_exp:
                        new_exp = old_exp
                con.execute("UPDATE users SET plan='pro', plan_expires_at=?, plan_source=?, subscription_id=?, "
                            "updated_at=? WHERE email=?",
                            (new_exp, src, pid or None, t, mail))
                if pid:
                    con.execute("INSERT OR IGNORE INTO payments(source, payment_id, email, created_at) "
                                "VALUES (?,?,?,?)", (src, pid, mail, t))
                con.commit()
            finally:
                con.close()
        return {"ok": True, "duplicate": False, "email": mail, "tier": "pro", "expires_at": new_exp}

    def deactivate_subscription(self, *, email: str = "", subscription_id: str = "",
                                now: float | None = None) -> dict[str, Any]:
        """End Pro for a canceled / refunded subscription (existing offline tokens run out within
        their remaining validity, at most 30 days)."""
        t = float(now if now is not None else time.time())
        with self._lock:
            con = self._connect()
            try:
                rows: list[sqlite3.Row] = []
                if subscription_id:
                    rows = con.execute("SELECT email, plan_expires_at FROM users WHERE subscription_id=?",
                                       (str(subscription_id),)).fetchall()
                if not rows and email:
                    row = self._user(con, str(email).strip().lower())
                    if row:
                        rows = [row]
                for row in rows:
                    exp = row["plan_expires_at"]
                    new_exp = t if exp is None else min(float(exp), t)
                    con.execute("UPDATE users SET plan='pro', plan_expires_at=?, updated_at=? WHERE email=?",
                                (new_exp, t, row["email"]))
                con.commit()
            finally:
                con.close()
        return {"ok": True}

    # ── admin ────────────────────────────────────────────────────────────────

    def set_plan(self, email: str, tier: str = "pro", days: float | None = None, *,
                 now: float | None = None) -> dict[str, Any]:
        """Manual grant / revoke (admin only). tier 'pro' with days=None = forever; 'free' = revoke."""
        mail = normalize_email(email)
        t = float(now if now is not None else time.time())
        with self._lock:
            con = self._connect()
            try:
                if not self._user(con, mail):
                    con.execute("INSERT INTO users(email, created_at, plan, updated_at) VALUES (?,?,'free',?)",
                                (mail, t, t))
                if str(tier).lower() == "pro":
                    exp = None if days is None else t + float(days) * 86400
                    con.execute("UPDATE users SET plan='pro', plan_expires_at=?, plan_source='manual', updated_at=? "
                                "WHERE email=?", (exp, t, mail))
                else:
                    con.execute("UPDATE users SET plan='free', plan_expires_at=NULL, plan_source=NULL, updated_at=? "
                                "WHERE email=?", (t, mail))
                con.commit()
            finally:
                con.close()
        return {"ok": True, "email": mail}

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            con = self._connect()
            try:
                rows = con.execute(
                    "SELECT u.email, u.plan, u.plan_expires_at, u.plan_source, u.created_at, "
                    "(SELECT COUNT(*) FROM devices d WHERE d.email=u.email) AS devices "
                    "FROM users u ORDER BY u.created_at DESC").fetchall()
            finally:
                con.close()
        return [dict(r) for r in rows]

    def list_devices(self, email: str) -> list[dict[str, Any]]:
        with self._lock:
            con = self._connect()
            try:
                rows = con.execute("SELECT device_id, name, first_seen_at, last_seen_at FROM devices WHERE email=? "
                                   "ORDER BY last_seen_at DESC", (str(email).strip().lower(),)).fetchall()
            finally:
                con.close()
        return [dict(r) for r in rows]

    def forget_device(self, email: str, device_id: str) -> dict[str, Any]:
        """Remove a device binding and its sessions (admin: 'signed out everywhere' for one PC)."""
        mail = normalize_email(email)
        dev = _norm_device(device_id)
        with self._lock:
            con = self._connect()
            try:
                con.execute("DELETE FROM devices WHERE email=? AND device_id=?", (mail, dev))
                con.execute("DELETE FROM sessions WHERE email=? AND device_id=?", (mail, dev))
                con.commit()
            finally:
                con.close()
        return {"ok": True}
