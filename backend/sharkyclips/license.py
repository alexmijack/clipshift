"""License management for ClipShift (Free / Pro).

Tiers
-----
Free : 1 rendered video per day, 1 brand preset, 1080p, CPU encoding, no watermark.
Pro  : unlimited renders / brands, 4K, GPU encoding, Premiere / DaVinci timelines, batch CLI.

Owner mode
----------
The developer's own PC (machine UUID ``OWNER_MACHINE_ID``) always gets Pro. The email is only
shown in the UI; it is never trusted from config (anyone can type an email).

License keys
------------
Offline signed tokens::

    CS1.<base64url(payload JSON)>.<base64url(RSA-2048 PKCS#1 v1.5 SHA-256 signature)>

The payload says which email / tier / expiry / machine the key is for. Only the PUBLIC key is
embedded in the app (``LICENSE_PUBLIC_KEY``); the private signing key stays with the merchant
relay (``CLIPSHIFT_LICENSE_PRIVATE_KEY``) and is never shipped. Every read re-verifies the
signature, so editing ``license.json`` (tier, expiry, email) grants nothing. The activation
record and the daily render counter are sealed with an HMAC bound to this machine's hardware id,
so copying the settings folder to another PC invalidates them. The hardware id itself is recorded
(sealed) so a single failed CIM read can not change it; a fresh hardware read always wins over the
record. A determined user can still patch
the Python code or delete a counter file; that is the documented limit of an offline local app
(see docs/ANTIPIRACY_AUDIT.md).

Paddle
------
Paddle Billing calls a webhook on a public HTTPS URL, which a local app cannot expose. The
merchant relay (or a future licence server) verifies the ``Paddle-Signature`` header with
``verify_paddle_signature`` / ``handle_paddle_webhook`` and sends the buyer the signed
``license_key``, which they paste in the app (``POST /api/license/activate``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__, config
from .errors import ClipShiftError

# ──────────────────────────────────────────────────────────────────────────────
# Tiers and features
# ──────────────────────────────────────────────────────────────────────────────

TIER_FREE = "free"
TIER_PRO = "pro"
VALID_TIERS = (TIER_FREE, TIER_PRO)

UNLIMITED = 999999

FREE_FEATURES = {
    "watermark": False,          # Free exports carry no watermark
    "max_brands": 1,
    "max_resolution": "1080p",
    "gpu_export": False,
    "batch_cli": False,
    "premiere_xml": False,
    "davinci_xml": False,
    "custom_fonts": False,
    "daily_render_limit": 1,
}

# Spec says Pro is 4K. Keep the number in one place: the highest download / output height
# a tier may use (vertical 1080x1920 counts as 1080p, so the long side is 1920).
RESOLUTION_HEIGHTS = {"1080p": 1080, "4K": 2160}
MAX_PIXELS_FREE = (1080, 1920)  # width, height cap per frame on Free (1080x1920 / 1920x1080)

PRO_FEATURES = {
    "watermark": False,
    "max_brands": 999,
    "max_resolution": "4K",
    "gpu_export": True,
    "batch_cli": True,
    "premiere_xml": True,
    "davinci_xml": True,
    "custom_fonts": True,
    "daily_render_limit": UNLIMITED,
}

# ──────────────────────────────────────────────────────────────────────────────
# Owner mode — always Pro on the developer's own PC
# ──────────────────────────────────────────────────────────────────────────────

OWNER_MACHINE_ID = "31444335-3431-4D35-5153-534D34314435"
OWNER_EMAIL = "alexmijack@gmail.com"

_OWNER_MACHINE_ID = OWNER_MACHINE_ID
_OWNER_EMAIL = OWNER_EMAIL
_OWNER_MODE_ENABLED = True

_MACHINE_CACHE: dict[str, str] = {}


def init_owner_mode(machine_id: str | None = None, email: str | None = None) -> None:
    """Override the owner identity (tests / a different developer PC). Call once at startup."""
    global _OWNER_MACHINE_ID, _OWNER_EMAIL, _OWNER_MODE_ENABLED
    if machine_id is not None:
        _OWNER_MACHINE_ID = machine_id
    if email is not None:
        _OWNER_EMAIL = email
    _OWNER_MODE_ENABLED = os.environ.get("SHARKYCLIPS_OWNER_MODE", "1") != "0"


MACHINE_ID_FILE = "machine_id.json"


def _machine_id_path() -> Path:
    return config.config_dir() / MACHINE_ID_FILE


def _machine_sig(mid: str) -> str:
    return _state_sig({"machine_id": mid}, "machine_id", mid)


def _persisted_machine_id() -> str:
    """The hardware UUID an earlier run recorded; "" when missing, forged or not a UUID.

    Only a fallback for when the hardware read fails right now: one CIM call that timed out under
    load must not lock the PC -- and the owner's always-Pro access -- onto the MAC+hostname
    fallback for the whole process life. A fresh hardware read always wins over it, so copying the
    settings folder to another PC still carries no identity."""
    path = _machine_id_path()
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict) or data.get("v") != 1:
        return ""
    mid = str(data.get("machine_id") or "").strip().upper()
    if not re.fullmatch(r"[0-9A-F-]{32,36}", mid):
        return ""
    sig = data.get("sig")
    expected = _machine_sig(mid)
    if not isinstance(sig, str) or not hmac.compare_digest(sig.encode("ascii"), expected.encode("ascii")):
        return ""
    return mid


def _persist_machine_id(mid: str) -> None:
    try:
        _write_json_atomic(_machine_id_path(), {"v": 1, "machine_id": mid, "sig": _machine_sig(mid)})
    except OSError:
        pass


def _hardware_machine_id() -> str:
    """SMBIOS UUID of this PC: PowerShell CIM first (retried -- it can time out under load),
    then wmic. "" when no hardware UUID is reachable (non-Windows, restricted shell, no psutil)."""
    if os.name != "nt":
        return ""
    import subprocess

    mid = ""
    try:
        from .procs import no_window

        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
               "(Get-CimInstance Win32_ComputerSystemProduct).UUID"]
        for _ in range(2):  # a single slow CIM call under load must not decide the machine id
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=8, **no_window())
            except (OSError, subprocess.SubprocessError):
                continue
            out = (r.stdout or "").strip().splitlines()
            if r.returncode == 0 and out and re.fullmatch(r"[0-9A-Fa-f-]{32,36}", out[0].strip()):
                mid = out[0].strip()
                break
        if not mid:
            try:
                r = subprocess.run(["wmic", "csproduct", "get", "UUID"], capture_output=True, text=True,
                                   timeout=5, **no_window())
                for line in (r.stdout or "").splitlines():
                    line = line.strip()
                    if re.fullmatch(r"[0-9A-Fa-f-]{32,36}", line):
                        mid = line
                        break
            except (OSError, subprocess.SubprocessError):
                pass
    except (ImportError, OSError, subprocess.SubprocessError):
        pass  # no psutil / no shell: the recorded id or the fallback decides instead
    return mid


def _get_machine_id() -> str:
    """Stable hardware id of this PC (UUID from SMBIOS), cached for the process.

    A UUID resolved from hardware is recorded in ``machine_id.json`` and reused when a later
    hardware read fails, so one flaky CIM call can not demote the owner (or a paid activation) to
    the MAC+hostname fallback. That fallback is used only when neither hardware nor a record is
    available, and is never recorded. ``CLIPSHIFT_MACHINE_ID`` overrides it (tests only).
    """
    cached = _MACHINE_CACHE.get("id")
    if cached:
        return cached
    env = (os.environ.get("CLIPSHIFT_MACHINE_ID") or "").strip()
    if env and _testing():
        _MACHINE_CACHE["id"] = env.upper()
        return _MACHINE_CACHE["id"]
    mid = _hardware_machine_id()
    if mid:
        mid = mid.strip().upper()
        _persist_machine_id(mid)
    else:
        mid = _persisted_machine_id()
    if not mid:
        import socket
        import uuid

        mid = hashlib.sha256(f"{uuid.getnode()}:{socket.gethostname()}".encode()).hexdigest()[:32]
    _MACHINE_CACHE["id"] = mid.upper()
    return _MACHINE_CACHE["id"]


def _owner_enabled() -> bool:
    return _OWNER_MODE_ENABLED and os.environ.get("SHARKYCLIPS_OWNER_MODE", "1") != "0"


def is_owner() -> bool:
    """True only on the owner's machine (machine id bound). An email in config is not proof."""
    if not _owner_enabled() or not _OWNER_MACHINE_ID:
        return False
    return _get_machine_id().upper() == str(_OWNER_MACHINE_ID).strip().upper()


# ──────────────────────────────────────────────────────────────────────────────
# Signed license keys
# ──────────────────────────────────────────────────────────────────────────────

LICENSE_PREFIX = "CS1"
_KEY_RE = re.compile(r"^" + LICENSE_PREFIX + r"\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+)$")
_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")

# RSA-2048 public key of the ClipShift license signer (generated once, see
# scripts/clipshift_license_tool.py). The matching private key is NOT in the repo or the app:
# it lives with the merchant relay (friend / server / offline signer) and in
# CLIPSHIFT_LICENSE_PRIVATE_KEY there. Rotate with a new keypair + app update.
LICENSE_PUBLIC_KEY: dict[str, Any] = {
    "n": "b025500451a48e355fbe47340a3cda86b66b34ead3d5241d2dc399dfbc8762855c1e506c23de86e5e8d740bc7ecd57b001e25a8c82ee5217f3e8377e66d49a7960558f10b1b5c26d3d8a95d83fd00176369ee3c7573b3d3c407cfcf515ca96de22fb32f7ad449b4ab03e6cf0cc66befd297b7e99ba54f5a363d42a1d3f6906a54f732e110faf0fcd2de7916a040b67fc294e35c3a6ac6c8e065768f1679f467d7fa567bb50d74cfcc48442c267a3c4ff367887dd9055d0fcb44c1a890e9a8b9b21a40bc4fe8a7927b101e0cc1db40a033a4dd68d68c12d977bca8229c7e19fc775be689fc8c5bd4219c41942572bb0196fbf356c7ba73420dd935088c7986817",
    "e": 65537,
}
_DEFAULT_PUBLIC_KEY = LICENSE_PUBLIC_KEY


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ── RSA PKCS#1 v1.5 SHA-256 (pure standard library: no compiled dependency in the app) ──────────

def _int_key(key: dict[str, Any], field: str) -> int:
    raw = key.get(field)
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        return int(raw, 16)
    raise ClipShiftError(f"License key is missing '{field}'.")


def _modulus_bytes(key: dict[str, Any]) -> int:
    return (_int_key(key, "n").bit_length() + 7) // 8


def _pkcs1_em(message: bytes, key: dict[str, Any]) -> bytes:
    k = _modulus_bytes(key)
    t = _SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    if k < len(t) + 11:
        raise ClipShiftError("The license signing key is too short.")
    return b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


def rsa_sign(message: bytes, private_key: dict[str, Any] | None) -> bytes:
    """RSASSA-PKCS1-v1_5 SHA-256 signature. Merchant relay / tooling only (needs the private key)."""
    if not isinstance(private_key, dict) or not private_key.get("d") or not private_key.get("n"):
        raise ClipShiftError("A private signing key is needed to issue license keys.",
                             "Set CLIPSHIFT_LICENSE_PRIVATE_KEY on the merchant relay only; it is never shipped in the app.")
    k = _modulus_bytes(private_key)
    em = _pkcs1_em(message, private_key)
    sig = pow(int.from_bytes(em, "big"), _int_key(private_key, "d"), _int_key(private_key, "n"))
    return sig.to_bytes(k, "big")


def rsa_verify(message: bytes, signature: bytes, public_key: dict[str, Any]) -> bool:
    n, e = _int_key(public_key, "n"), _int_key(public_key, "e")
    k = _modulus_bytes(public_key)
    if len(signature) != k or len(signature) == 0:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    try:
        expected = _pkcs1_em(message, public_key)
    except ClipShiftError:
        return False
    return hmac.compare_digest(em, expected)


def _testing() -> bool:
    """Test-only overrides (machine id, public key) must never work in a shipped app."""
    return os.environ.get("SHARKYCLIPS_TESTING") == "1"


def _public_key_from_env() -> dict[str, Any] | None:
    """Optional extra public key (JSON) for key rotation / tests; ignored outside tests."""
    if not _testing():
        return None
    raw = (os.environ.get("CLIPSHIFT_LICENSE_PUBLIC_KEY") or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("n") and data.get("e") else None


def _is_probable_prime(n: int, rounds: int = 32) -> bool:
    if n < 2:
        return False
    small = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)
    for p in small:
        if n == p:
            return True
        if n % p == 0:
            return False
    d, s = n - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for _ in range(rounds):
        a = 2 + secrets.randbelow(n - 3)
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _random_prime(bits: int) -> int:
    while True:
        cand = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if _is_probable_prime(cand):
            return cand


def generate_license_keypair(bits: int = 2048) -> tuple[dict[str, Any], dict[str, Any]]:
    """(public_key, private_key) for the merchant tool / tests. Never run inside the shipped app."""
    if bits < 2048:
        raise ClipShiftError("License RSA keys must be at least 2048 bits.")
    e = 65537
    while True:
        p, q = _random_prime(bits // 2), _random_prime(bits // 2)
        if p == q:
            continue
        phi = (p - 1) * (q - 1)
        if phi % e == 0:
            continue
        n = p * q
        d = pow(e, -1, phi)
        public = {"n": format(n, "x"), "e": e}
        private = {"n": format(n, "x"), "e": e, "d": format(d, "x")}
        return public, private


def _signing_key(private_key: dict[str, Any] | str | None = None) -> dict[str, Any]:
    """Private key from an explicit dict / file path / JSON, else CLIPSHIFT_LICENSE_PRIVATE_KEY."""
    if private_key is None:
        private_key = os.environ.get("CLIPSHIFT_LICENSE_PRIVATE_KEY") or ""
    if not private_key:
        raise ClipShiftError("No license signing key configured on the merchant relay.",
                             "Put the private key JSON in CLIPSHIFT_LICENSE_PRIVATE_KEY (never in the app).")
    if isinstance(private_key, str):
        text = private_key.strip()
        path = Path(text)
        if text.startswith("{"):
            data = json.loads(text)
        elif path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            raise ClipShiftError("CLIPSHIFT_LICENSE_PRIVATE_KEY isn't valid key JSON or a key file.")
    else:
        data = private_key
    if not isinstance(data, dict) or not data.get("n") or not data.get("d"):
        raise ClipShiftError("The license signing key has no RSA private part.")
    return data


_UNSET = object()


def make_license_key(
    email: str,
    tier: str = TIER_PRO,
    *,
    expires_at: float | None = None,
    sub_expires_at: Any = _UNSET,
    license_id: str = "",
    plan: str = "monthly",
    machine_id: str | None = None,
    now: float | None = None,
    private_key: dict[str, Any] | str | None = None,
) -> str:
    """Create a signed license key (merchant relay / support tooling / tests — needs the private key).

    1.2.125: ``sub_expires_at`` optionally records when the subscription itself ends, separately
    from ``expires_at`` (the key's own validity). Account tokens expire after at most 30 days so
    the app re-checks the subscription, while the card shows the subscription end the relay put
    here (``None`` = forever). Old keys don't have the field and use ``expires_at`` for both."""
    mail = str(email or "").strip().lower()
    if "@" not in mail:
        raise ClipShiftError("A license key needs the buyer's email.")
    if tier not in VALID_TIERS:
        raise ClipShiftError(f"Unknown license tier '{tier}'.")
    payload: dict[str, Any] = {
        "v": 1,
        "email": mail,
        "tier": tier,
        "plan": plan,
        "license_id": str(license_id or _b64e(os.urandom(9))),
        "issued_at": int(now if now is not None else time.time()),
        "expires_at": int(expires_at) if expires_at is not None else None,
    }
    if sub_expires_at is not _UNSET:
        payload["sub_expires_at"] = int(sub_expires_at) if sub_expires_at is not None else None
    if machine_id:
        payload["machine_id"] = str(machine_id).strip().upper()
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    data = f"{LICENSE_PREFIX}.{body}".encode("ascii")
    sig = _b64e(rsa_sign(data, _signing_key(private_key)))
    return f"{LICENSE_PREFIX}.{body}.{sig}"


def verify_license_key(
    key: str,
    *,
    email: str | None = None,
    machine_id: str | None = None,
    now: float | None = None,
    public_key: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check the key's signature, email, expiry and optional machine binding. Returns the payload."""
    m = _KEY_RE.match(str(key or "").strip())
    if not m:
        raise ClipShiftError("That license key isn't valid.", "Check that the whole key was pasted.",
                             code="license_invalid")
    body, sig_text = m.group(1), m.group(2)
    pub = public_key or _public_key_from_env() or _DEFAULT_PUBLIC_KEY
    if not pub or not pub.get("n"):
        raise ClipShiftError("This ClipShift build has no license public key configured.",
                             code="license_invalid")
    try:
        sig = _b64d(sig_text)
    except ValueError:
        raise ClipShiftError("That license key isn't valid (damaged signature).", code="license_invalid")
    if not rsa_verify(f"{LICENSE_PREFIX}.{body}".encode("ascii"), sig, pub):
        raise ClipShiftError("That license key isn't valid (wrong signature).", code="license_invalid")
    try:
        payload = json.loads(_b64d(body).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ClipShiftError("That license key isn't valid (damaged payload).", code="license_invalid")
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise ClipShiftError("Unsupported license key version.", code="license_invalid")
    if payload.get("tier") not in VALID_TIERS:
        raise ClipShiftError("That license key has an unknown tier.", code="license_invalid")
    key_email = str(payload.get("email") or "").strip().lower()
    if "@" not in key_email:
        raise ClipShiftError("That license key has no buyer email.", code="license_invalid")
    if email is not None and key_email != str(email).strip().lower():
        raise ClipShiftError("That license key belongs to a different email address.",
                             "Use the email you paid with.", code="license_email")
    expires_at = payload.get("expires_at")
    if expires_at is not None:
        try:
            expires_f = float(expires_at)
        except (TypeError, ValueError):
            raise ClipShiftError("That license key has an invalid expiry.", code="license_invalid")
        if (now if now is not None else time.time()) > expires_f:
            raise ClipShiftError("This Pro license has expired.", "Renew it to get Pro again.",
                                 code="license_expired")
    bound = str(payload.get("machine_id") or "").strip().upper()
    if bound:
        current = str(machine_id if machine_id is not None else _get_machine_id()).strip().upper()
        if bound != current:
            raise ClipShiftError("This license key is bound to another computer.", code="license_machine")
    return payload


# ──────────────────────────────────────────────────────────────────────────────
# License storage (sealed to this machine; authority is always the signed key)
# ──────────────────────────────────────────────────────────────────────────────

LICENSE_FILE = "license.json"
_license_lock = threading.RLock()


def _license_path() -> Path:
    return config.config_dir() / LICENSE_FILE


_STATE_KEY_BASE = b"clipshift-state-seal-v2"


def _state_key(machine_id: str, purpose: str) -> bytes:
    """Per-machine HMAC key for sealing local state (tamper-evidence, not a secret: the machine id
    and algorithm are in the code; copying a settings folder to another PC still invalidates it)."""
    return hmac.new(_STATE_KEY_BASE, f"{purpose}:{str(machine_id).strip().upper()}".encode("utf-8"),
                    hashlib.sha256).digest()


def _state_sig(payload: dict[str, Any], purpose: str, machine_id: str | None = None) -> str:
    mid = str(machine_id if machine_id is not None else _get_machine_id()).strip().upper()
    msg = json.dumps({"purpose": purpose, **payload}, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _b64e(hmac.new(_state_key(mid, purpose), msg, hashlib.sha256).digest())


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _record_body(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "license_key": record.get("license_key"),
        "email": record.get("email"),
        "source": record.get("source"),
        "activated_at": record.get("activated_at"),
        "machine_id": record.get("machine_id"),
    }


def _load_license() -> dict[str, Any] | None:
    """Load the activation record if its seal matches this PC; None otherwise."""
    path = _license_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("v") != 1:
        return None
    machine = _get_machine_id().upper()
    if str(data.get("machine_id") or "").upper() != machine:
        return None
    expected = _state_sig(_record_body(data), "license", machine)
    sig = data.get("sig")
    if not isinstance(sig, str) or not hmac.compare_digest(sig.encode("ascii"), expected.encode("ascii")):
        return None
    return data


def _save_license(record: dict[str, Any]) -> None:
    with _license_lock:
        machine = _get_machine_id().upper()
        record = {**_record_body(record), "v": 1, "machine_id": machine}
        record["sig"] = _state_sig(_record_body(record), "license", machine)
        _write_json_atomic(_license_path(), record)


def _free_license() -> dict[str, Any]:
    return {
        "tier": TIER_FREE,
        "features": dict(FREE_FEATURES),
        "owner": False,
        "email": None,
        "expires_at": None,
        "source": "none",
        "license_id": None,
        "plan": None,
    }


def _owner_license() -> dict[str, Any]:
    return {
        "tier": TIER_PRO,
        "features": dict(PRO_FEATURES),
        "owner": True,
        "email": _OWNER_EMAIL,
        "expires_at": None,
        "source": "owner",
        "license_id": None,
        "plan": "owner",
    }


def get_license() -> dict[str, Any]:
    """Current license (tier + features). Re-verifies the stored key on every call."""
    if is_owner():
        return _owner_license()
    record = _load_license()
    if not record:
        return _free_license()
    try:
        payload = verify_license_key(
            str(record.get("license_key") or ""),
            email=record.get("email"),
            machine_id=_get_machine_id(),
        )
    except ClipShiftError:
        return _free_license()
    tier = payload["tier"]
    # Subscriptions end at sub_expires_at when the key carries it (account tokens: the key itself
    # ends earlier, at most 30 days, and is renewed); old keys only have expires_at.
    sub_end = payload.get("sub_expires_at") if "sub_expires_at" in payload else payload.get("expires_at")
    return {
        "tier": tier,
        "features": dict(PRO_FEATURES if tier == TIER_PRO else FREE_FEATURES),
        "owner": False,
        "email": payload.get("email"),
        "expires_at": sub_end,
        "source": record.get("source") or "paddle",
        "license_id": payload.get("license_id"),
        "plan": payload.get("plan"),
    }


def has_feature(feature: str) -> bool:
    """Check if a feature is available in the current license."""
    return bool(get_license()["features"].get(feature, False))


def get_tier() -> str:
    return get_license()["tier"]


def is_pro() -> bool:
    return get_tier() == TIER_PRO


def max_download_height() -> int:
    """Highest download / render height the current tier allows (1080 for Free, 2160 for Pro)."""
    name = str(get_license()["features"].get("max_resolution") or "1080p")
    return int(RESOLUTION_HEIGHTS.get(name, 1080))


def check_output_resolution(width: int | None, height: int | None) -> None:
    """Refuse 4K output on a tier whose max_resolution is 1080p (vertical 1080x1920 is fine)."""
    if not width or not height:
        return
    long_side, short_side = max(int(width), int(height)), min(int(width), int(height))
    if long_side <= 1920 and short_side <= 1080:
        return
    if get_license()["features"].get("max_resolution") == "4K":
        return
    raise ClipShiftError(
        f"{width}x{height} output is above the Free tier's 1080p limit.",
        "Upgrade to Pro ($11/month) for 4K exports.", code="upgrade_required")


def require_feature(feature: str, what: str, hint: str | None = None) -> None:
    """Raise a clear upgrade error when the current license lacks `feature`."""
    if has_feature(feature):
        return
    raise ClipShiftError(f"{what} is a Pro feature.", hint or "Upgrade to Pro ($11/month) to unlock it.",
                         code="upgrade_required")


def activate_license(
    license_key: str,
    email: str,
    tier: str | None = None,  # noqa: ARG001 - kept for old callers; authority is the signed key
    expires_at: float | None = None,  # noqa: ARG001
    source: str = "paddle",
) -> dict[str, Any]:
    """Activate a signed license key on this PC. Anything else is refused."""
    key = str(license_key or "").strip()
    mail = str(email or "").strip().lower()
    if not key or "@" not in mail:
        raise ClipShiftError("Enter the license key and the email address you paid with.")
    payload = verify_license_key(key, email=mail, machine_id=_get_machine_id())
    _save_license({
        "license_key": key,
        "email": payload["email"],
        "source": source,
        "activated_at": int(time.time()),
        "machine_id": _get_machine_id(),
    })
    return get_license()


def deactivate_license() -> dict[str, Any]:
    """Forget this PC's activation (back to Free; the key itself stays valid)."""
    with _license_lock:
        _license_path().unlink(missing_ok=True)
        _account_path().unlink(missing_ok=True)
    return get_license()


# ──────────────────────────────────────────────────────────────────────────────
# Email accounts (1.2.125): sign in with a 6-digit code, receive a signed token
# ──────────────────────────────────────────────────────────────────────────────
#
# The app never stores a password and never talks to a database directly. It asks the ClipShift
# relay (https://clipshift.ru/account/*) for a sign-in code, then for an entitlement token. The
# token is the same signed CS1 key as before, bound to this PC, so every check stays offline.
# A token is valid for up to 30 days (less when the subscription ends sooner) and the app renews
# it in the background once less than 15 days are left. Old license keys keep working as before.

ACCOUNT_URL = "https://clipshift.ru"
ACCOUNT_FILE = "account.json"
ACCOUNT_TOKEN_DAYS = 30
ACCOUNT_REFRESH_BEFORE_DAYS = 15
_account_lock = threading.RLock()
_account_refreshing = False


def _account_api_base() -> str:
    if _testing():
        env = (os.environ.get("CLIPSHIFT_ACCOUNT_URL") or "").strip()
        if env:
            return env.rstrip("/")
    return ACCOUNT_URL


def _account_path() -> Path:
    return config.config_dir() / ACCOUNT_FILE


def _clean_email(email: Any) -> str:
    mail = str(email or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail):
        raise ClipShiftError("Enter a valid email address.", "Example: name@example.com", code="account_email")
    return mail


def _account_post(path: str, payload: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
    """POST JSON to the account relay; errors become ClipShiftError with the relay's code."""
    import urllib.error
    import urllib.request

    url = _account_api_base() + path
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": f"ClipShift/{__version__}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            data = json.loads(exc.read().decode("utf-8") or "{}")
        except (ValueError, OSError, UnicodeDecodeError):
            data = {}
        code = str(data.get("code") or "account_error")
        message = str(data.get("error") or "The ClipShift sign-in server refused the request.")
        hint = data.get("hint")
        raise ClipShiftError(message, str(hint) if hint else None, code=code)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        raise ClipShiftError(
            "Could not reach the ClipShift sign-in server.",
            "Check your internet connection and try again. Pro keeps working offline until the token ends.",
            code="account_offline",
        )
    if not isinstance(data, dict):
        raise ClipShiftError("Unexpected answer from the ClipShift sign-in server.", code="account_error")
    return data


def _account_body(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_token": record.get("session_token"),
        "email": record.get("email"),
        "device_id": record.get("device_id"),
        "saved_at": record.get("saved_at"),
    }


def _save_account(session_token: str, email: str, device_id: str) -> None:
    with _account_lock:
        machine = _get_machine_id().upper()
        record = {
            "session_token": session_token,
            "email": email,
            "device_id": device_id,
            "saved_at": int(time.time()),
            "v": 1,
            "machine_id": machine,
        }
        record["sig"] = _state_sig(_account_body(record), "account", machine)
        _write_json_atomic(_account_path(), record)


def _load_account() -> dict[str, Any] | None:
    """The account session record if its seal matches this PC; None otherwise."""
    path = _account_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("v") != 1:
        return None
    machine = _get_machine_id().upper()
    if str(data.get("machine_id") or "").upper() != machine:
        return None
    expected = _state_sig(_account_body(data), "account", machine)
    sig = data.get("sig")
    if not isinstance(sig, str) or not hmac.compare_digest(sig.encode("ascii"), expected.encode("ascii")):
        return None
    if not data.get("session_token") or not data.get("email"):
        return None
    return data


def _key_payload(key: str) -> dict[str, Any] | None:
    """Decode a key's payload without checking its signature (for local expiry bookkeeping only)."""
    m = _KEY_RE.match(str(key or "").strip())
    if not m:
        return None
    try:
        payload = json.loads(_b64d(m.group(1)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def request_login_code(email: str) -> dict[str, Any]:
    """Ask the relay to email a 6-digit sign-in code to ``email``."""
    mail = _clean_email(email)
    result = _account_post("/account/request-code", {"email": mail})
    return {"ok": True, "sent": bool(result.get("sent", True)), "email": mail}


def verify_login_code(email: str, code: str, device_name: str | None = None) -> dict[str, Any]:
    """Sign in with the emailed code: store the PC-bound entitlement token and return the license."""
    mail = _clean_email(email)
    entered = str(code or "").strip()
    if not re.fullmatch(r"\d{6}", entered):
        raise ClipShiftError("Enter the 6-digit code from the email.", code="code_invalid")
    device_id = _get_machine_id().upper()
    name = str(device_name or "").strip()
    if not name:
        import socket

        try:
            name = socket.gethostname()[:120]
        except OSError:
            name = ""
    result = _account_post("/account/verify", {
        "email": mail, "code": entered, "device_id": device_id, "device_name": name,
    })
    token = str(result.get("license_key") or "")
    session_token = str(result.get("session_token") or "")
    if not token or not session_token:
        raise ClipShiftError("The ClipShift sign-in server sent an incomplete answer.", code="account_error")
    payload = verify_license_key(token, email=mail, machine_id=device_id)
    _save_license({
        "license_key": token,
        "email": payload["email"],
        "source": "account",
        "activated_at": int(time.time()),
        "machine_id": device_id,
    })
    _save_account(session_token, mail, device_id)
    return get_license()


def _account_needs_refresh() -> bool:
    if not _load_account():
        return False
    record = _load_license()
    if not record or record.get("source") != "account":
        return False
    payload = _key_payload(str(record.get("license_key") or ""))
    if not payload:
        return False
    expires_at = payload.get("expires_at")
    if expires_at is None:
        return False
    try:
        remaining = float(expires_at) - time.time()
    except (TypeError, ValueError):
        return False
    return remaining < ACCOUNT_REFRESH_BEFORE_DAYS * 86400


def refresh_account(force: bool = False, *, timeout: float = 20.0) -> dict[str, Any] | None:
    """Renew this PC's signed token from the relay. Returns the license on success, None when
    skipped or offline. A rejected session is forgotten (the current token keeps working until
    its own expiry); Pro ends on the relay's schedule."""
    with _account_lock:
        if not force and not _account_needs_refresh():
            return None
        session = _load_account()
        if not session:
            return None
        record = _load_license()
        if not record or record.get("source") != "account":
            return None
        device_id = _get_machine_id().upper()
        try:
            result = _account_post("/account/refresh", {
                "session_token": session.get("session_token"),
                "device_id": device_id,
            }, timeout=timeout)
        except ClipShiftError as exc:
            if getattr(exc, "code", "") in ("session_invalid", "session_expired", "device_limit"):
                _account_path().unlink(missing_ok=True)
            return None
        token = str(result.get("license_key") or "")
        if not token:
            return None
        try:
            payload = verify_license_key(token, email=session.get("email"), machine_id=device_id)
        except ClipShiftError:
            return None
        _save_license({
            "license_key": token,
            "email": payload["email"],
            "source": "account",
            "activated_at": int(record.get("activated_at") or time.time()),
            "machine_id": device_id,
        })
        if result.get("session_token"):
            _save_account(str(result["session_token"]), payload["email"], device_id)
        return get_license()


def refresh_account_if_due(block: bool = False) -> dict[str, Any] | None:
    """Renew the token when it is close to its end. Non-blocking by default (a daemon thread)."""
    global _account_refreshing
    try:
        if not _account_needs_refresh():
            return None
    except Exception:  # noqa: BLE001 - license checks must never break the app
        return None
    if block:
        return refresh_account(force=False)
    with _account_lock:
        if _account_refreshing:
            return None
        _account_refreshing = True

    def _run() -> None:
        global _account_refreshing
        try:
            refresh_account(force=False)
        finally:
            with _account_lock:
                _account_refreshing = False

    threading.Thread(target=_run, name="clipshift-account-refresh", daemon=True).start()
    return None


def start_account_refresh_loop(interval: float = 6 * 3600) -> None:
    """Background loop: renew the account token at start and every few hours while the app runs."""
    def _loop() -> None:
        while True:
            try:
                refresh_account_if_due(block=True)
            except Exception:  # noqa: BLE001 - keep the loop alive on any network / disk error
                pass
            time.sleep(max(60.0, float(interval)))

    threading.Thread(target=_loop, name="clipshift-account-loop", daemon=True).start()


def account_signout() -> dict[str, Any]:
    """Sign out on this PC: end the session on the relay (best effort) and go back to Free.
    On Free the relay frees the device slot, so another PC can sign in."""
    session = _load_account()
    if session:
        try:
            _account_post("/account/signout", {
                "session_token": session.get("session_token"),
                "device_id": session.get("device_id"),
            }, timeout=8.0)
        except ClipShiftError:
            pass
    return deactivate_license()


# ──────────────────────────────────────────────────────────────────────────────
# Daily render limit (sealed counter)
# ──────────────────────────────────────────────────────────────────────────────

DAILY_RENDERS_FILE = "daily_renders.json"
_daily_lock = threading.RLock()


def _daily_renders_path() -> Path:
    return config.config_dir() / DAILY_RENDERS_FILE


def _today() -> str:
    return date.today().isoformat()


def _daily_sig(day: str, count: int, machine: str) -> str:
    return _state_sig({"date": day, "count": int(count)}, "daily", machine)


def _read_daily() -> tuple[dict[str, Any], bool]:
    """Return ({"date", "count"}, intact). A missing file is a clean start; a forged file is not."""
    path = _daily_renders_path()
    if not path.is_file():
        return {"date": _today(), "count": 0}, True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"date": _today(), "count": 0}, False
    if not isinstance(data, dict):
        return {"date": _today(), "count": 0}, False
    day = data.get("date")
    count = data.get("count")
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not isinstance(count, int) \
            or isinstance(count, bool) or count < 0:
        return {"date": _today(), "count": 0}, False
    sig = data.get("sig")
    if sig is None:
        # Legacy (pre-seal) file: keep the count and re-seal on the next write.
        return {"date": day, "count": count}, True
    machine = _get_machine_id().upper()
    if str(data.get("machine_id") or "").upper() not in ("", machine):
        return {"date": _today(), "count": 0}, False
    expected = _daily_sig(day, count, machine)
    if not isinstance(sig, str) or not hmac.compare_digest(sig.encode("ascii"), expected.encode("ascii")):
        return {"date": _today(), "count": 0}, False
    return {"date": day, "count": count}, True


def _write_daily(day: str, count: int) -> None:
    machine = _get_machine_id().upper()
    data = {"v": 1, "date": day, "count": int(count), "machine_id": machine, "sig": _daily_sig(day, count, machine)}
    _write_json_atomic(_daily_renders_path(), data)


def _today_count(data: dict[str, Any]) -> int:
    return int(data["count"]) if data.get("date") == _today() else 0


def get_daily_render_count() -> int:
    """Number of renders done today (Free tier limit tracking)."""
    with _daily_lock:
        data, _ok = _read_daily()
        return _today_count(data)


def increment_daily_render_count() -> int:
    """Increment today's render counter and return the new value."""
    with _daily_lock:
        data, _ok = _read_daily()
        count = _today_count(data) + 1
        _write_daily(_today(), count)
        return count


def check_daily_render_limit() -> tuple[bool, str | None]:
    """(allowed, message): whether one more render is allowed right now."""
    lic = get_license()
    limit = int(lic["features"].get("daily_render_limit", 1))
    if limit >= UNLIMITED:
        return True, None
    with _daily_lock:
        data, intact = _read_daily()
        if not intact:
            return False, ("ClipShift's daily render counter was changed outside the app. "
                           "Restore the original file or contact support.")
        if _today_count(data) >= limit:
            return False, (f"Daily render limit reached ({limit} video/day on the {lic['tier']} tier). "
                           "Upgrade to Pro for unlimited renders.")
    return True, None


def reserve_daily_render() -> None:
    """Atomically take one render slot (raises ClipShiftError when the Free limit is reached).

    Call at the START of a render job and ``release_daily_render()`` if the job fails, so two
    renders started at once can't both pass the check.
    """
    lic = get_license()
    limit = int(lic["features"].get("daily_render_limit", 1))
    if limit >= UNLIMITED:
        return
    with _daily_lock:
        data, intact = _read_daily()
        if not intact:
            raise ClipShiftError("ClipShift's daily render counter was changed outside the app.",
                                 "Restore the original file or contact support.", code="daily_tamper")
        count = _today_count(data)
        if count >= limit:
            raise ClipShiftError(f"Daily render limit reached ({limit} video/day on the {lic['tier']} tier).",
                                 "Upgrade to Pro for unlimited renders ($11/month).", code="daily_limit")
        _write_daily(_today(), count + 1)


def release_daily_render() -> None:
    """Give back a slot taken by ``reserve_daily_render()`` when the render didn't happen."""
    lic = get_license()
    if int(lic["features"].get("daily_render_limit", 1)) >= UNLIMITED:
        return
    with _daily_lock:
        data, intact = _read_daily()
        if not intact:
            return
        count = _today_count(data)
        if count > 0:
            _write_daily(_today(), count - 1)


# ──────────────────────────────────────────────────────────────────────────────
# Paddle Billing webhook (verified by the merchant relay, never by the local app)
# ──────────────────────────────────────────────────────────────────────────────

def _paddle_sig_header(header: str) -> tuple[int | None, list[str]]:
    ts: int | None = None
    h1: list[str] = []
    for part in str(header or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if k == "ts":
            try:
                ts = int(v)
            except ValueError:
                return None, []
        elif k == "h1" and v:
            h1.append(v)
    return ts, h1


def verify_paddle_signature(
    raw_body: bytes | str,
    signature_header: str,
    secret: str,
    *,
    tolerance: int = 300,
    now: float | None = None,
) -> bool:
    """Verify Paddle Billing's ``Paddle-Signature: ts=...;h1=...`` header.

    Signed payload is ``"<ts>:<raw body>"`` with HMAC-SHA256 hex digest (constant-time compare).
    ``tolerance`` seconds rejects stale headers (replay); 0 disables the timestamp check.
    """
    if not secret:
        return False
    ts, h1 = _paddle_sig_header(signature_header)
    if ts is None or not h1:
        return False
    if tolerance and abs((now if now is not None else time.time()) - ts) > tolerance:
        return False
    body = raw_body.encode("utf-8") if isinstance(raw_body, str) else bytes(raw_body)
    expected = hmac.new(secret.encode("utf-8"), str(ts).encode("ascii") + b":" + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(candidate, expected) for candidate in h1)


def _parse_iso(value: Any) -> float | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def handle_paddle_webhook(
    payload: dict[str, Any] | str | bytes,
    signature_header: str,
    raw_body: bytes | str | None = None,
    *,
    secret: str | None = None,
    private_key: dict[str, Any] | str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Verify and process one Paddle Billing event; returns what the relay should do next.

    - subscription.created / activated / resumed / updated with an active status → mint a signed
      Pro license key (expires at the end of the paid period; a scheduled cancellation keeps Pro
      until that date).
    - subscription.canceled / paused / past_due (not active) → tell the relay to deactivate.
    The caller needs the raw request body for the signature check. Minting needs the private
    signing key (private_key or CLIPSHIFT_LICENSE_PRIVATE_KEY) — this runs on the relay, not in
    the desktop app.
    """
    sec = secret if secret is not None else (os.environ.get("PADDLE_WEBHOOK_SECRET") or "")
    if raw_body is None:
        if isinstance(payload, (bytes, bytearray)):
            raw = bytes(payload)
        elif isinstance(payload, str):
            raw = payload.encode("utf-8")
        else:
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    else:
        raw = raw_body.encode("utf-8") if isinstance(raw_body, str) else bytes(raw_body)
    if not verify_paddle_signature(raw, signature_header, sec, now=now):
        raise ClipShiftError("Invalid Paddle webhook signature.", code="webhook_invalid")
    if isinstance(payload, (bytes, bytearray)):
        payload = json.loads(bytes(payload).decode("utf-8"))
    elif isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict):
        raise ClipShiftError("Invalid Paddle webhook body.", code="webhook_invalid")

    event_type = str(payload.get("event_type") or (payload.get("meta") or {}).get("event_name") or "")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    attrs = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}
    custom = data.get("custom_data") or attrs.get("custom_data") or {}
    if not isinstance(custom, dict):
        custom = {}
    email = str(custom.get("email") or attrs.get("user_email") or attrs.get("customer_email")
                or (payload.get("meta") or {}).get("email") or "").strip().lower()
    status = str(attrs.get("status") or data.get("status") or "").lower()
    sub_id = str(data.get("id") or attrs.get("id") or "")

    period = data.get("current_billing_period") or attrs.get("current_billing_period") or {}
    ends_at = None
    if isinstance(period, dict):
        ends_at = period.get("ends_at")
    ends_at = ends_at or attrs.get("ends_at") or data.get("ends_at")
    expires_at = _parse_iso(ends_at)

    active_events = {
        "subscription.created", "subscription.activated", "subscription.resumed", "subscription.updated",
        "subscription.trialing", "order_created", "subscription_created", "subscription_updated",
    }
    inactive_events = {
        "subscription.canceled", "subscription.paused", "subscription.past_due",
        "subscription_expired", "order_refunded",
    }
    is_active = event_type in active_events and status not in ("canceled", "paused", "past_due", "expired", "inactive")
    if is_active and email and "@" in email:
        plan = str(custom.get("plan") or "pro")
        key = make_license_key(email, TIER_PRO, expires_at=expires_at, license_id=sub_id, plan=plan,
                               private_key=private_key)
        return {"action": "activate", "event": event_type, "email": email, "tier": TIER_PRO,
                "expires_at": expires_at, "subscription_id": sub_id, "license_key": key}
    if event_type in inactive_events:
        return {"action": "deactivate", "event": event_type, "email": email or None, "subscription_id": sub_id}
    return {"action": "ignored", "event": event_type}


def license_version() -> str:
    """App version recorded in new activation records' docs (diagnostics)."""
    return __version__
