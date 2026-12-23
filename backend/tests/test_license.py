"""Subscription / anti-piracy regression tests: license tiers, signed keys, daily limit, feature
gates, Paddle webhook signature and the release integrity manifest (docs/ANTIPIRACY_AUDIT.md)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest

from sharkyclips import config, export, license as lic, protection, render
from sharkyclips.edit import brand
from sharkyclips.errors import ClipShiftError

FREE_ID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture(scope="module")
def rsa_keys():
    return lic.generate_license_keypair(2048)


@pytest.fixture
def free_tier(tmp_path, monkeypatch):
    """A fresh settings folder on a machine that is NOT the owner's PC -> Free tier."""
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(tmp_path))
    monkeypatch.setenv("CLIPSHIFT_MACHINE_ID", FREE_ID)
    monkeypatch.delenv("SHARKYCLIPS_OWNER_MODE", raising=False)
    monkeypatch.delenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("CLIPSHIFT_LICENSE_PRIVATE_KEY", raising=False)
    lic._MACHINE_CACHE.clear()
    yield tmp_path
    lic._MACHINE_CACHE.clear()


@pytest.fixture
def test_public_key(free_tier, rsa_keys, monkeypatch):
    public, _private = rsa_keys
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", json.dumps(public))
    return public


def test_owner_machine_gets_pro(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(tmp_path))
    monkeypatch.setenv("CLIPSHIFT_MACHINE_ID", lic.OWNER_MACHINE_ID)
    monkeypatch.delenv("SHARKYCLIPS_OWNER_MODE", raising=False)
    lic._MACHINE_CACHE.clear()
    try:
        assert lic.is_owner() is True
        got = lic.get_license()
        assert got["tier"] == lic.TIER_PRO and got["owner"] is True
        assert got["features"]["gpu_export"] and got["features"]["daily_render_limit"] == lic.UNLIMITED
    finally:
        lic._MACHINE_CACHE.clear()


def test_free_is_default_on_other_machines(free_tier):
    got = lic.get_license()
    assert got["tier"] == lic.TIER_FREE and got["owner"] is False
    assert got["features"]["daily_render_limit"] == 1
    assert got["features"]["max_brands"] == 1
    assert got["features"]["gpu_export"] is False


def test_signed_key_roundtrip_tamper_and_checks(free_tier, test_public_key, rsa_keys, monkeypatch):
    _public, private = rsa_keys
    now = time.time()
    key = lic.make_license_key("Buyer@Example.com", expires_at=now + 3600, license_id="sub_1",
                               private_key=private, now=now)
    payload = lic.verify_license_key(key, email="buyer@example.com", now=now)
    assert payload["email"] == "buyer@example.com" and payload["tier"] == "pro"

    # Editing the payload breaks the RSA signature.
    prefix, body, sig = key.split(".")
    bad_body = body[:-1] + ("A" if body[-1] != "A" else "B")
    with pytest.raises(ClipShiftError) as exc:
        lic.verify_license_key(f"{prefix}.{bad_body}.{sig}", now=now)
    assert exc.value.code == "license_invalid"

    # Wrong email / expired / machine-bound to another PC.
    with pytest.raises(ClipShiftError) as exc:
        lic.verify_license_key(key, email="other@example.com", now=now)
    assert exc.value.code == "license_email"
    with pytest.raises(ClipShiftError) as exc:
        lic.verify_license_key(key, now=now + 7200)
    assert exc.value.code == "license_expired"
    bound = lic.make_license_key("buyer@example.com", machine_id="OTHER-PC", now=now, private_key=private)
    with pytest.raises(ClipShiftError) as exc:
        lic.verify_license_key(bound, machine_id=FREE_ID, now=now)
    assert exc.value.code == "license_machine"
    assert lic.verify_license_key(bound, machine_id="OTHER-PC", now=now)["machine_id"] == "OTHER-PC"

    # A key signed by a different RSA key is refused.
    other_public, other_private = rsa_keys
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", json.dumps(other_public))
    # (same keypair: just prove that the app checks the embedded key, not any self-made one)
    forged_pub, forged_priv = lic.generate_license_keypair(2048)
    forged = lic.make_license_key("buyer@example.com", private_key=forged_priv, now=now)
    with pytest.raises(ClipShiftError):
        lic.verify_license_key(forged, now=now)
    assert forged_pub != other_public


def test_activation_record_is_machine_sealed(free_tier, test_public_key, rsa_keys, monkeypatch):
    _public, private = rsa_keys
    now = time.time()
    key = lic.make_license_key("buyer@example.com", expires_at=now + 3600, private_key=private, now=now)
    got = lic.activate_license(key, "buyer@example.com")
    assert got["tier"] == "pro" and got["email"] == "buyer@example.com"
    assert lic.is_pro() and lic.has_feature("gpu_export")

    # Hand-editing license.json (e.g. switching tier/email/expiry) invalidates the machine seal.
    path = config.config_dir() / lic.LICENSE_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    data["email"] = "attacker@example.com"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert lic.get_license()["tier"] == lic.TIER_FREE

    # Restore the valid record; copying the settings folder to another PC must not stay Pro.
    lic.activate_license(key, "buyer@example.com")
    monkeypatch.setenv("CLIPSHIFT_MACHINE_ID", "99999999-8888-7777-6666-555555555555")
    lic._MACHINE_CACHE.clear()
    assert lic.get_license()["tier"] == lic.TIER_FREE


def test_env_overrides_are_ignored_outside_tests(free_tier, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_TESTING", "0")
    monkeypatch.setenv("CLIPSHIFT_LICENSE_PUBLIC_KEY", json.dumps({"n": "ab", "e": 65537}))
    assert lic._public_key_from_env() is None
    # Without the test flag the real hardware id is used, never the environment override.
    monkeypatch.setenv("CLIPSHIFT_MACHINE_ID", "SPOOFED-MACHINE-ID")
    lic._MACHINE_CACHE.clear()
    assert lic._get_machine_id() != "SPOOFED-MACHINE-ID"
    lic._MACHINE_CACHE.clear()


def test_machine_id_record_survives_a_failed_hardware_read(tmp_path, monkeypatch):
    """One flaky CIM call must not demote the owner (or a paid activation) to the fallback id."""
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(tmp_path))
    monkeypatch.delenv("CLIPSHIFT_MACHINE_ID", raising=False)
    lic._MACHINE_CACHE.clear()
    reads = {"n": 0}

    def flaky_hardware() -> str:
        reads["n"] += 1
        return lic.OWNER_MACHINE_ID if reads["n"] == 1 else ""  # first read ok, later ones fail

    monkeypatch.setattr(lic, "_hardware_machine_id", flaky_hardware)
    assert lic._get_machine_id() == lic.OWNER_MACHINE_ID
    assert (config.config_dir() / lic.MACHINE_ID_FILE).is_file()  # the UUID was recorded
    lic._MACHINE_CACHE.clear()
    assert lic._get_machine_id() == lic.OWNER_MACHINE_ID  # hardware down: the record keeps it
    assert lic.is_owner() is True
    lic._MACHINE_CACHE.clear()


def test_machine_id_record_never_overrides_hardware_and_is_sealed(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(tmp_path))
    monkeypatch.delenv("CLIPSHIFT_MACHINE_ID", raising=False)
    lic._MACHINE_CACHE.clear()
    # A record copied from another PC must not win over a fresh hardware read.
    lic._persist_machine_id("AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE")
    monkeypatch.setattr(lic, "_hardware_machine_id", lambda: lic.OWNER_MACHINE_ID)
    assert lic._get_machine_id() == lic.OWNER_MACHINE_ID
    # An edited record (id swapped, old seal kept) is ignored when hardware is down.
    lic._MACHINE_CACHE.clear()
    path = config.config_dir() / lic.MACHINE_ID_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["machine_id"] == lic.OWNER_MACHINE_ID
    data["machine_id"] = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(lic, "_hardware_machine_id", lambda: "")
    got = lic._get_machine_id()
    assert got != "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE" and len(got) == 32  # broken seal -> fallback
    assert lic.is_owner() is False
    lic._MACHINE_CACHE.clear()


def test_fallback_machine_id_is_never_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(tmp_path))
    monkeypatch.delenv("CLIPSHIFT_MACHINE_ID", raising=False)
    lic._MACHINE_CACHE.clear()
    monkeypatch.setattr(lic, "_hardware_machine_id", lambda: "")
    got = lic._get_machine_id()
    assert len(got) == 32  # MAC + hostname fallback hash
    assert not (config.config_dir() / lic.MACHINE_ID_FILE).exists()
    lic._MACHINE_CACHE.clear()


def test_daily_limit_is_atomic_reserved_and_tamper_evident(free_tier):
    lic.reserve_daily_render()
    with pytest.raises(ClipShiftError) as exc:
        lic.reserve_daily_render()
    assert exc.value.code == "daily_limit"
    lic.release_daily_render()  # failed render gives the slot back
    lic.reserve_daily_render()
    assert lic.get_daily_render_count() == 1

    # Editing the sealed counter file is detected instead of granting another render.
    path = config.config_dir() / lic.DAILY_RENDERS_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    data["count"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ClipShiftError) as exc:
        lic.reserve_daily_render()
    assert exc.value.code == "daily_tamper"


def test_free_feature_gates(free_tier, monkeypatch):
    # 1 brand preset at most
    brand.save([{"name": "Main"}], None)
    with pytest.raises(ClipShiftError) as exc:
        brand.save([{"name": "Main"}, {"name": "Second"}], None)
    assert exc.value.code == "upgrade_required"

    # Editor timelines (Premiere / DaVinci) are Pro
    for editor in ("fcpxml", "premiere"):
        with pytest.raises(ClipShiftError) as exc:
            export.ExportRequest.from_dict({"format": "mp4_h264", "editors": [editor]})
        assert exc.value.code == "upgrade_required"
    assert export.ExportRequest.from_dict({"format": "mp4_h264", "preset": "tiktok"}).preset == "tiktok"

    # 4K / above-1080p output and source downloads are refused on Free
    with pytest.raises(ClipShiftError) as exc:
        export.resolve_spec(export.FORMATS["mp4_h264"], export.Preset(
            "x4k", "4K", "vertical", 2160, 3840, 60, 40000, 192, None, (0, 0, 0, 0)), 30.0, True)
    assert exc.value.code == "upgrade_required"
    lic.check_output_resolution(1080, 1920)
    with pytest.raises(ClipShiftError):
        lic.check_output_resolution(3840, 2160)
    assert lic.max_download_height() == 1080

    # Hardware encoders are skipped on Free (CPU x264 stays available)
    render.pick_encoder.cache_clear()
    monkeypatch.setattr(render, "_candidates", lambda: ["h264_nvenc", "libx264"])
    monkeypatch.setattr(render, "test_encoder", lambda name: (True, ""))
    try:
        enc, notes = render.pick_encoder()
        assert enc.name == "libx264" and any("Pro" in n for n in notes)
        assert "libx265" in render._codec_candidates("hevc")
        assert all(not render.CODEC_ENCODERS["hevc"][n].hardware for n in render._codec_candidates("hevc"))
    finally:
        render.pick_encoder.cache_clear()

    with pytest.raises(ClipShiftError) as exc:
        lic.require_feature("batch_cli", "Batch rendering from the command line")
    assert exc.value.code == "upgrade_required"


def test_pro_activation_unlocks_everything(free_tier, test_public_key, rsa_keys):
    _public, private = rsa_keys
    key = lic.make_license_key("buyer@example.com", expires_at=time.time() + 3600, private_key=private)
    lic.activate_license(key, "buyer@example.com")
    brand.save([{"name": "One"}, {"name": "Two"}], None)
    assert export.ExportRequest.from_dict({"format": None, "editors": ["fcpxml", "premiere"]}).editors
    lic.check_output_resolution(3840, 2160)
    assert lic.max_download_height() == 2160
    for _ in range(5):
        lic.reserve_daily_render()


def _paddle_header(body: str, secret: str, ts: int) -> str:
    digest = hmac.new(secret.encode(), f"{ts}:{body}".encode(), hashlib.sha256).hexdigest()
    return f"ts={ts};h1={digest}"


def test_paddle_webhook_signature_and_actions(free_tier, test_public_key, rsa_keys):
    _public, private = rsa_keys
    now = int(time.time())
    secret = "pdl_ntfset_test_secret"
    event = {
        "event_type": "subscription.activated",
        "data": {"id": "sub_42", "attributes": {
            "status": "active", "user_email": "buyer@example.com",
            "current_billing_period": {"ends_at": "2030-01-01T00:00:00Z"}}},
    }
    body = json.dumps(event, separators=(",", ":"))
    header = _paddle_header(body, secret, now)

    out = lic.handle_paddle_webhook(body, header, raw_body=body, secret=secret, private_key=private, now=now)
    assert out["action"] == "activate" and out["email"] == "buyer@example.com"
    payload = lic.verify_license_key(out["license_key"], email="buyer@example.com", now=now)
    assert payload["tier"] == "pro" and payload["expires_at"] > now

    with pytest.raises(ClipShiftError) as exc:
        lic.handle_paddle_webhook(body, header, raw_body=body + " ", secret=secret, private_key=private, now=now)
    assert exc.value.code == "webhook_invalid"

    canceled = json.dumps({"event_type": "subscription.canceled", "data": {
        "id": "sub_42", "attributes": {"status": "canceled", "user_email": "buyer@example.com"}}})
    out2 = lic.handle_paddle_webhook(canceled, _paddle_header(canceled, secret, now), raw_body=canceled,
                                     secret=secret, now=now)
    assert out2["action"] == "deactivate"


def test_integrity_manifest_detects_tampering(tmp_path):
    backend = tmp_path / "backend"
    (backend / "sharkyclips").mkdir(parents=True)
    (backend / "cli.py").write_text("print('ok')\n", encoding="utf-8")
    (backend / "sharkyclips" / "license.py").write_text("X = 1\n", encoding="utf-8")
    files = ("cli.py", "sharkyclips/license.py")
    assert protection.verify_integrity(backend) == []  # no manifest (source checkout): no warnings
    protection.write_manifest(backend, files=files)
    assert protection.verify_integrity(backend) == []
    (backend / "cli.py").write_text("print('patched')\n", encoding="utf-8")
    assert protection.verify_integrity(backend) == ["tampered: cli.py"]
    (backend / "sharkyclips" / "license.py").unlink()
    assert protection.verify_integrity(backend) == ["tampered: cli.py", "missing: sharkyclips/license.py"]
