"""Email-account licensing (1.2.125): SQLite accounts on the relay, 6-digit email codes, device
limits (Free 1 PC, Pro unlimited), subscription sync from payment webhooks, signed 30-day
entitlement tokens bound to this PC, app-side sign-in / refresh / sign-out over the real relay
HTTP handler, and old license keys still working side by side."""

from __future__ import annotations

import json
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "merchant",):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import accounts as acc  # noqa: E402
import relay as relay_mod  # noqa: E402
from sharkyclips import license as lic  # noqa: E402
from sharkyclips.errors import ClipShiftError  # noqa: E402

NOW = 1_800_000_000.0
FREE_ID = "AAAAAAAA-1111-2222-3333-444444444444"
OTHER_ID = "BBBBBBBB-1111-2222-3333-444444444444"


@pytest.fixture(scope="module")
def rsa_keys():
    return lic.generate_license_keypair(2048)


@pytest.fixture
def store(tmp_path, rsa_keys, monkeypatch):
    public, private = rsa_keys
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", json.dumps(public))
    return acc.AccountStore(tmp_path / "accounts.db", secret="test-secret"), private


# ── relay-side account store ────────────────────────────────────────────────


def test_code_login_free_account_token_is_signed_and_device_bound(store):
    s, private = store
    code = s.request_code("Buyer@Example.com", now=NOW)
    assert len(code) == 6 and code.isdigit()
    out = s.verify_code("buyer@example.com", code, FREE_ID, "PC-1", private_key=private, now=NOW + 10)
    assert out["tier"] == "free" and out["expires_at"] is None and out["session_token"]
    payload = lic.verify_license_key(out["license_key"], email="buyer@example.com", machine_id=FREE_ID,
                                     now=NOW + 20)
    assert payload["tier"] == "free" and payload["machine_id"] == FREE_ID
    assert payload["expires_at"] == int(NOW + 10 + 30 * 86400)  # offline token: 30 days
    with pytest.raises(ClipShiftError) as exc:
        lic.verify_license_key(out["license_key"], machine_id=OTHER_ID, now=NOW + 20)
    assert exc.value.code == "license_machine"


def test_code_rules_wrong_expired_attempts_rate(store):
    s, private = store
    code = s.request_code("a@b.com", now=NOW)
    with pytest.raises(ClipShiftError) as exc:
        s.request_code("a@b.com", now=NOW + 5)
    assert exc.value.code == "code_rate"
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(acc.CODE_MAX_ATTEMPTS):
        with pytest.raises(ClipShiftError) as exc:
            s.verify_code("a@b.com", wrong, FREE_ID, private_key=private, now=NOW + 20)
        assert exc.value.code == "code_invalid"
    # attempts exhausted: even the right code is refused now
    with pytest.raises(ClipShiftError):
        s.verify_code("a@b.com", code, FREE_ID, private_key=private, now=NOW + 30)
    code2 = s.request_code("a@b.com", now=NOW + 100)
    with pytest.raises(ClipShiftError) as exc:
        s.verify_code("a@b.com", code2, FREE_ID, private_key=private, now=NOW + 100 + acc.CODE_TTL_SECONDS + 1)
    assert exc.value.code == "code_expired"
    with pytest.raises(ClipShiftError) as exc:
        s.verify_code("a@b.com", "12345", FREE_ID, private_key=private, now=NOW + 200)
    assert exc.value.code == "code_invalid"
    with pytest.raises(ClipShiftError) as exc:
        s.request_code("not-an-email", now=NOW)
    assert exc.value.code == "account_email"


def test_free_one_device_pro_unlimited_and_signout_frees_slot(store):
    s, private = store
    c1 = s.request_code("d@b.com", now=NOW)
    s.verify_code("d@b.com", c1, FREE_ID, private_key=private, now=NOW + 1)
    c2 = s.request_code("d@b.com", now=NOW + 100)
    with pytest.raises(ClipShiftError) as exc:
        s.verify_code("d@b.com", c2, OTHER_ID, private_key=private, now=NOW + 101)
    assert exc.value.code == "device_limit"
    # same PC signs in again: allowed
    c3 = s.request_code("d@b.com", now=NOW + 200)
    out = s.verify_code("d@b.com", c3, FREE_ID, private_key=private, now=NOW + 201)
    assert out["tier"] == "free"
    # sign out frees the Free slot for another computer
    s.signout(out["session_token"], FREE_ID, now=NOW + 302)
    c4 = s.request_code("d@b.com", now=NOW + 400)
    assert s.verify_code("d@b.com", c4, OTHER_ID, private_key=private, now=NOW + 401)["tier"] == "free"


def test_pro_subscription_sync_dedupe_extend_expiry_and_revoke(store):
    s, private = store
    first = s.activate_subscription("p@b.com", "robokassa", "INV-1", extend_days=30, now=NOW)
    assert first["tier"] == "pro" and first["expires_at"] == NOW + 30 * 86400
    again = s.activate_subscription("p@b.com", "robokassa", "INV-1", extend_days=30, now=NOW + 50)
    assert again["duplicate"] is True and again["expires_at"] == NOW + 30 * 86400
    # early renewal (new invoice) extends from the current end, not from "now"
    renew = s.activate_subscription("p@b.com", "robokassa", "INV-2", extend_days=30, now=NOW + 10 * 86400)
    assert renew["expires_at"] == NOW + 60 * 86400
    # token expiry is capped by the subscription end, session lasts longer than the token
    code = s.request_code("p@b.com", now=NOW + 86400)
    out = s.verify_code("p@b.com", code, FREE_ID, private_key=private, now=NOW + 86400 + 1)
    assert out["tier"] == "pro" and out["expires_at"] == NOW + 60 * 86400
    payload = lic.verify_license_key(out["license_key"], machine_id=FREE_ID, now=NOW + 2 * 86400)
    # the offline token lasts 30 days even though the subscription runs longer
    assert payload["tier"] == "pro" and payload["expires_at"] == int(NOW + 86400 + 1 + 30 * 86400)
    # Pro: a second and third PC can sign in
    for i, dev in enumerate((OTHER_ID, "CCCCCCCC-1111-2222-3333-444444444444")):
        c = s.request_code("p@b.com", now=NOW + 500 + i * 100)
        assert s.verify_code("p@b.com", c, dev, private_key=private, now=NOW + 501 + i * 100)["tier"] == "pro"
    # after the subscription ends the next sign-in / refresh is Free again
    late = NOW + 61 * 86400
    out_late = s.refresh(out["session_token"], FREE_ID, private_key=private, now=late)
    assert out_late["tier"] == "free"
    # paddle period: explicit expiry, no stacking beyond the provider date
    s.activate_subscription("q@b.com", "paddle", "sub_1:2000000000", expires_at=NOW + 20 * 86400, now=NOW)
    assert s._entitlement(s._connect(), "q@b.com", NOW + 10) == ("pro", NOW + 20 * 86400)
    # refund / cancellation: no renewal (expiry clamped to now), offline token runs out on its own
    s.deactivate_subscription(email="q@b.com", subscription_id="sub_1", now=NOW + 5)
    assert s._entitlement(s._connect(), "q@b.com", NOW + 6) == ("free", None)
    # admin grant / revoke
    s.set_plan("grant@b.com", "pro", days=7, now=NOW)
    assert s._entitlement(s._connect(), "grant@b.com", NOW + 2) == ("pro", NOW + 7 * 86400)
    s.set_plan("grant@b.com", "free", now=NOW + 3)
    assert s._entitlement(s._connect(), "grant@b.com", NOW + 4) == ("free", None)
    emails = {u["email"] for u in s.list_users()}
    assert {"p@b.com", "q@b.com", "grant@b.com"} <= emails


def test_refresh_and_session_checks(store):
    s, private = store
    code = s.request_code("r@b.com", now=NOW)
    out = s.verify_code("r@b.com", code, FREE_ID, private_key=private, now=NOW + 1)
    s.activate_subscription("r@b.com", "manual", "m1", extend_days=10, now=NOW + 2)
    fresh = s.refresh(out["session_token"], FREE_ID, private_key=private, now=NOW + 100)
    assert fresh["tier"] == "pro" and fresh["expires_at"] == NOW + 10 * 86400 + 2
    assert fresh["session_token"] == out["session_token"]
    with pytest.raises(ClipShiftError) as exc:
        s.refresh(out["session_token"], OTHER_ID, private_key=private, now=NOW + 100)
    assert exc.value.code == "session_invalid"
    with pytest.raises(ClipShiftError) as exc:
        s.refresh("nonsense", FREE_ID, private_key=private, now=NOW + 100)
    assert exc.value.code == "session_invalid"
    # expired session (180 days)
    with pytest.raises(ClipShiftError) as exc:
        s.refresh(out["session_token"], FREE_ID, private_key=private, now=NOW + 200 * 86400)
    assert exc.value.code == "session_invalid"


def test_send_code_email_without_smtp_is_safe(monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    res = acc.send_login_code_email("a@b.com", "123456")
    assert res["sent"] is False and res["error"]


# ── app-side account flow over the real relay HTTP handler ──────────────────


@pytest.fixture
def app_home(tmp_path, monkeypatch, rsa_keys):
    """Fresh settings folder on a non-owner PC with the test public key (like test_license's free_tier)."""
    public, _private = rsa_keys
    home = tmp_path / "apphome"
    home.mkdir()
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(home))
    monkeypatch.setenv("CLIPSHIFT_MACHINE_ID", FREE_ID)
    monkeypatch.delenv("SHARKYCLIPS_OWNER_MODE", raising=False)
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", json.dumps(public))
    lic._MACHINE_CACHE.clear()
    lic._account_refreshing = False
    yield home
    lic._MACHINE_CACHE.clear()
    lic._account_refreshing = False


@pytest.fixture
def relay_server(tmp_path, monkeypatch, rsa_keys):
    public, private = rsa_keys
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PRIVATE_KEY", json.dumps(private))
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", json.dumps(public))
    monkeypatch.setenv("ACCOUNTS_DB", str(tmp_path / "acc.db"))
    monkeypatch.setenv("ACCOUNT_SECRET", "relay-test-secret")
    monkeypatch.setenv("MERCHANT_STORE", str(tmp_path / "store.json"))
    monkeypatch.setenv("ADMIN_TOKEN", "admin-test-token")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    relay_mod._accounts = None
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(relay_mod.acc, "send_login_code_email",
                        lambda email, code: sent.append((email, code)) or {"sent": True, "error": None})
    server = ThreadingHTTPServer(("127.0.0.1", 0), relay_mod.RelayHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("CLIPSHIFT_ACCOUNT_URL", f"http://127.0.0.1:{server.server_address[1]}")
    try:
        yield sent
    finally:
        server.shutdown()
        server.server_close()
        relay_mod._accounts = None


def test_app_signs_in_refreshes_and_signs_out_over_relay(relay_server, app_home, monkeypatch):
    import os

    sent = relay_server
    home = app_home
    # not signed in -> Free
    assert lic.get_license()["tier"] == "free" and lic.get_license()["source"] == "none"
    res = lic.request_login_code("User@Example.com")
    assert res["ok"] is True and len(sent) == 1
    email, code = sent[0]
    assert email == "user@example.com" and len(code) == 6
    # wrong code gives a clear error with the relay's code (the right code stays usable)
    wrong = "000000" if code != "000000" else "111111"
    with pytest.raises(ClipShiftError) as exc:
        lic.verify_login_code("user@example.com", wrong)
    assert exc.value.code == "code_invalid"
    view = lic.verify_login_code("user@example.com", code)
    assert view["tier"] == "free" and view["email"] == "user@example.com" and view["source"] == "account"
    assert (home / "account.json").is_file() and (home / "license.json").is_file()
    # buy Pro: the account mirror makes the next token Pro, capped by the subscription end
    acc_store = relay_mod.get_accounts()
    exp = time.time() + 40 * 86400
    acc_store.activate_subscription("user@example.com", "robokassa", "INV-42", expires_at=exp)
    view = lic.refresh_account(force=True)
    assert view["tier"] == "pro" and view["source"] == "account" and view["email"] == "user@example.com"
    assert view["expires_at"] == pytest.approx(exp, abs=2)
    # offline: refresh fails silently and the stored token keeps working
    good_url = os.environ["CLIPSHIFT_ACCOUNT_URL"]
    monkeypatch.setenv("CLIPSHIFT_ACCOUNT_URL", "http://127.0.0.1:1")
    assert lic.refresh_account(force=True) is None
    assert lic.get_license()["tier"] == "pro"  # still Pro offline
    monkeypatch.setenv("CLIPSHIFT_ACCOUNT_URL", good_url)
    # sign out: back to Free and the account session is forgotten
    view = lic.account_signout()
    assert view["tier"] == "free" and view["source"] == "none"
    assert not (home / "account.json").exists() and not (home / "license.json").exists()


def test_app_account_token_expiry_and_auto_refresh_window(relay_server, app_home, monkeypatch):
    sent = relay_server
    lic.request_login_code("win@example.com")
    _email, code = sent[-1]
    lic.verify_login_code("win@example.com", code)
    record = lic._load_license()
    payload = lic._key_payload(record["license_key"])
    # far from the end: no refresh needed
    monkeypatch.setattr(lic.time, "time", lambda: float(payload["expires_at"]) - 20 * 86400)
    assert lic._account_needs_refresh() is False
    assert lic.refresh_account() is None
    # inside the last 15 days: refresh due, and the relay returns a fresh token
    monkeypatch.setattr(lic.time, "time", lambda: float(payload["expires_at"]) - 5 * 86400)
    assert lic._account_needs_refresh() is True
    fresh = lic.refresh_account(force=False)
    assert fresh is not None and fresh["tier"] == "free" and fresh["source"] == "account"
    new_payload = lic._key_payload(lic._load_license()["license_key"])
    assert new_payload["expires_at"] > payload["expires_at"]
    # expired token: get_license falls back to Free, no server needed
    monkeypatch.setattr(lic.time, "time", lambda: float(new_payload["expires_at"]) + 10)
    assert lic.get_license()["tier"] == "free"


def test_old_license_keys_still_work_alongside_accounts(relay_server, app_home, rsa_keys):
    _public, private = rsa_keys
    key = lic.make_license_key("old@example.com", expires_at=time.time() + 3600, private_key=private)
    view = lic.activate_license(key, "old@example.com", source="manual")
    assert view["tier"] == "pro" and view["source"] == "manual"
    assert lic._load_account() is None  # key activation never creates an account session
    assert lic.refresh_account(force=True) is None  # nothing to renew for a plain key
    assert lic.get_license()["tier"] == "pro"


def test_robokassa_webhook_marks_account_pro_once(relay_server, monkeypatch, rsa_keys):
    import os
    import urllib.parse
    import urllib.request

    monkeypatch.setenv("ROBOKASSA_MERCHANT_LOGIN", "shop")
    monkeypatch.setenv("ROBOKASSA_PASSWORD2", "pwd2")
    monkeypatch.setenv("ROBOKASSA_PRICE", "499.00")
    monkeypatch.setenv("ROBOKASSA_HASH", "md5")
    base = os.environ["CLIPSHIFT_ACCOUNT_URL"]
    shp = {"email": "buy@example.com"}
    sig = relay_mod.mc.robokassa_result_signature("499.000000", "777", "pwd2", "md5", shp=shp)
    body = urllib.parse.urlencode({"OutSum": "499.000000", "InvId": "777", "SignatureValue": sig,
                                   "Shp_email": "buy@example.com"}).encode()
    for _ in range(2):  # Robokassa may repeat ResultURL: the second call must not extend Pro
        req = urllib.request.Request(base + "/webhook/robokassa", data=body, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.read().decode().strip() == "OK777"
    store = relay_mod.get_accounts()
    now = time.time()
    plan, exp = store._entitlement(store._connect(), "buy@example.com", now)
    assert plan == "pro" and exp is not None and now + 29 * 86400 < exp < now + 31 * 86400
    # wrong signature is refused and changes nothing
    bad = urllib.parse.urlencode({"OutSum": "499.000000", "InvId": "778", "SignatureValue": "deadbeef",
                                  "Shp_email": "evil@example.com"}).encode()
    req = urllib.request.Request(base + "/webhook/robokassa", data=bad, method="POST")
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=10)
    assert exc.value.code == 400


def test_relay_rejects_bad_account_requests(relay_server, monkeypatch):
    import urllib.error
    import urllib.request

    base = relay_mod._env("CLIPSHIFT_ACCOUNT_URL") or ""

    def post(path: str, payload: dict, headers: dict | None = None):
        req = urllib.request.Request(base + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    status, body = post("/account/request-code", {"email": "bad"})
    assert status == 400 and body["code"] == "account_email"
    status, body = post("/account/verify", {"email": "x@y.com", "code": "123456", "device_id": "ABC"})
    assert status == 400 and body["code"] == "code_invalid"
    status, body = post("/account/plan", {"email": "x@y.com", "tier": "pro"})
    assert status == 401
    status, body = post("/account/plan", {"email": "x@y.com", "tier": "pro", "days": 5},
                        {"Authorization": "Bearer admin-test-token"})
    assert status == 200 and body["ok"] is True
