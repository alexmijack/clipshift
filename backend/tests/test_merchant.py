"""Merchant relay tests: issuance store + dedupe, signed keys verify with the app's public key,
Robokassa payment / ResultURL signatures, Paddle webhook wrapper (issue once per billing period,
bad signature rejected). The relay itself is a thin stdlib HTTP layer over these functions."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "merchant"))

import merchant_core as mc  # noqa: E402
from sharkyclips import license as lic  # noqa: E402

NOW = 1_800_000_000.0  # fixed "now" so expiry math is deterministic


@pytest.fixture(scope="module")
def rsa_keys():
    return lic.generate_license_keypair(2048)


@pytest.fixture
def keys(tmp_path, monkeypatch, rsa_keys):
    """Private key for issuance + matching public key for verification (test override)."""
    public, private = rsa_keys
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PRIVATE_KEY", json.dumps(private))
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", json.dumps(public))
    monkeypatch.setenv("MERCHANT_STORE", str(tmp_path / "store.json"))
    # no SMTP in tests: issuance must not try to send mail
    monkeypatch.delenv("SMTP_HOST", raising=False)
    return private


# ── store / issuance ──────────────────────────────────────────────────────────


def test_issue_key_mints_and_verifies(keys, tmp_path):
    store = mc.IssuanceStore(tmp_path / "s.json")
    rec = mc.issue_key("Buyer@Example.com", source="manual", days=30, now=NOW, store=store,
                       send_email=False)
    assert rec["email"] == "buyer@example.com"  # lowercased
    assert rec["tier"] == lic.TIER_PRO
    payload = lic.verify_license_key(rec["license_key"], email="buyer@example.com", now=NOW + 86400)
    assert payload["tier"] == lic.TIER_PRO
    assert payload["email"] == "buyer@example.com"
    assert payload["expires_at"] == NOW + 30 * 86400
    assert store.all()[0]["license_key"] == rec["license_key"]


def test_issue_key_dedupes_same_order(keys, tmp_path):
    store = mc.IssuanceStore(tmp_path / "s.json")
    first = mc.issue_key("a@b.com", source="robokassa", license_id="INV1", days=30, now=NOW,
                         store=store, send_email=False)
    again = mc.issue_key("a@b.com", source="robokassa", license_id="INV1", days=30, now=NOW + 5,
                         store=store, send_email=False)
    assert again["license_key"] == first["license_key"]  # retry reuses the key
    assert again["expires_at"] == first["expires_at"]  # period pinned to the first issuance
    assert len(store.all()) == 1


def test_issue_key_rejects_bad_email(keys, tmp_path):
    with pytest.raises(ValueError):
        mc.issue_key("not-an-email", source="manual", store=mc.IssuanceStore(tmp_path / "s.json"),
                     send_email=False)


def test_send_license_email_without_smtp_is_safe(keys, monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    result = mc.send_license_email({"email": "a@b.com", "license_key": "CS1.x"})
    assert result["sent"] is False and result["error"]


# ── Robokassa signatures ──────────────────────────────────────────────────────


def test_robokassa_pay_signature_matches_documented_example():
    # md5("shop:100:5000:password") — the classic Robokassa Password#1 form
    got = mc.robokassa_pay_signature("shop", "100", "5000", "password", "md5")
    assert got == hashlib.md5(b"shop:100:5000:password").hexdigest()


def test_robokassa_pay_signature_with_shp_email():
    got = mc.robokassa_pay_signature("clipshift", "499.00", "123", "pwd1", "md5", shp={"email": "buyer@example.com"})
    expected = hashlib.md5(b"clipshift:499.00:123:pwd1:Shp_email=buyer@example.com").hexdigest()
    assert got == expected
    # round trip: the email comes back in ResultURL and verifies with Password#2
    shp = mc.robokassa_shp({"OutSum": "499.000000", "InvId": "123", "Shp_email": "buyer@example.com"})
    assert mc.robokassa_result_signature("499.000000", "123", "pwd2", "md5", shp=shp) == hashlib.md5(
        b"499.000000:123:pwd2:Shp_email=buyer@example.com").hexdigest()


def test_robokassa_result_signature_with_shp():
    algo_outsum, inv, pwd = "100.000000", "450009", "pwd2"
    shp = {"login": "Vasya", "oplata": "1"}
    got = mc.robokassa_result_signature(algo_outsum, inv, pwd, "md5", shp=shp)
    # OutSum:InvId:Password#2:Shp_login=Vasya:Shp_oplata=1  (shp alphabetical)
    expected = hashlib.md5(b"100.000000:450009:pwd2:Shp_login=Vasya:Shp_oplata=1").hexdigest()
    assert got == expected


def test_robokassa_amount_tolerant():
    assert mc.robokassa_amount_ok("499.00", "499.000000")
    assert mc.robokassa_amount_ok("499.00", "499.00")
    assert not mc.robokassa_amount_ok("499.00", "100.00")
    assert not mc.robokassa_amount_ok("499.00", "")


def test_robokassa_hash_rejects_unknown():
    with pytest.raises(ValueError):
        mc.robokassa_hash("x", "crc32")


def test_robokassa_shp_picks_only_shp():
    params = {"OutSum": "1", "InvId": "2", "Shp_email": "a@b.com", "SignatureValue": "x"}
    assert mc.robokassa_shp(params) == {"email": "a@b.com"}


# ── Paddle webhook wrapper ────────────────────────────────────────────────────

PADDLE_SECRET = "paddle-test-secret"


def _paddle_headers(raw: bytes, secret: str, now: float = NOW) -> str:
    import hmac

    ts = int(now)
    h1 = hmac.new(secret.encode(), str(ts).encode() + b":" + raw, hashlib.sha256).hexdigest()
    return f"ts={ts};h1={h1}"


def _paddle_event(sub_id: str, email: str, ends_at: str) -> bytes:
    event = {
        "event_type": "subscription.updated",
        "data": {
            "id": sub_id,
            "custom_data": {"email": email, "plan": "monthly"},
            "attributes": {"status": "active"},
            "current_billing_period": {"ends_at": ends_at},
        },
    }
    return json.dumps(event).encode()


def _future_iso(days_ahead: int) -> str:
    """An ends_at that is ahead of the real wall clock (verify_license_key checks expiry by time.time())."""
    return time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() + days_ahead * 86400))


def test_paddle_event_issues_key_once_per_period(keys):
    raw = _paddle_event("sub_1", "buyer@example.com", _future_iso(30))
    sig = _paddle_headers(raw, PADDLE_SECRET, NOW)
    store = mc.IssuanceStore()
    first = mc.handle_paddle_event(raw, sig, secret=PADDLE_SECRET, store=store, send_email=False, now=NOW)
    assert first["action"] == "issued"
    rec = first["record"]
    assert rec["license_id"] == "sub_1"
    lic.verify_license_key(rec["license_key"], email="buyer@example.com")  # app accepts it
    again = mc.handle_paddle_event(raw, sig, secret=PADDLE_SECRET, store=store, send_email=False, now=NOW)
    assert again["action"] == "already_issued"  # repeated event does not re-issue
    assert len(store.all()) == 1


def test_paddle_event_new_period_issues_new_key(keys):
    store = mc.IssuanceStore()
    period_a = _future_iso(30)
    period_b = time.strftime("%Y-%m-%dT00:00:00Z",
                             time.gmtime(time.time() + 30 * 86400 + 86400))  # next month, distinct date
    assert period_a != period_b
    raw1 = _paddle_event("sub_2", "b@b.com", period_a)
    mc.handle_paddle_event(raw1, _paddle_headers(raw1, PADDLE_SECRET, NOW), secret=PADDLE_SECRET,
                           store=store, send_email=False, now=NOW)
    raw2 = _paddle_event("sub_2", "b@b.com", period_b)
    second = mc.handle_paddle_event(raw2, _paddle_headers(raw2, PADDLE_SECRET, NOW),
                                    secret=PADDLE_SECRET, store=store, send_email=False, now=NOW)
    assert second["action"] == "issued"
    assert second["record"]["license_key"] != store.all()[0]["license_key"]
    assert len(store.all()) == 2


def test_paddle_bad_signature_rejected(keys):
    raw = _paddle_event("sub_3", "b@b.com", _future_iso(30))
    with pytest.raises(lic.ClipShiftError):
        mc.handle_paddle_event(raw, "ts=1;h1=deadbeef", secret=PADDLE_SECRET,
                               store=mc.IssuanceStore(), send_email=False, now=NOW)
