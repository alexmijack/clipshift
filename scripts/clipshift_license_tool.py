"""ClipShift license key tool — merchant side only.

The desktop app ships ONLY the RSA public key (backend/sharkyclips/license.py). Run this tool
on the merchant relay / offline machine that holds the private key:

  python scripts/clipshift_license_tool.py keygen --out private.json
  python scripts/clipshift_license_tool.py sign --key private.json --email buyer@example.com --days 31
  python scripts/clipshift_license_tool.py check --license-key CS1... --email buyer@example.com
  python scripts/clipshift_license_tool.py webhook --secret ... --signature ... --body-file event.json --key private.json

NEVER commit or ship the private key file.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sharkyclips import license as lic  # noqa: E402


def cmd_keygen(args) -> int:
    public, private = lic.generate_license_keypair(args.bits)
    out = Path(args.out)
    if out.exists() and not args.force:
        print(f"{out} already exists; pass --force to overwrite it.", file=sys.stderr)
        return 1
    out.write_text(json.dumps(private, indent=2), encoding="utf-8")
    try:
        out.chmod(0o600)
    except OSError:
        pass
    print(f"Private key written to {out.resolve()} (keep it secret, never commit it).\n")
    print("Public key (paste into LICENSE_PUBLIC_KEY in backend/sharkyclips/license.py):")
    print(json.dumps(public, indent=2))
    return 0


def cmd_sign(args) -> int:
    expires_at = time.time() + args.days * 86400 if args.days else None
    key = lic.make_license_key(
        args.email,
        args.tier,
        expires_at=expires_at,
        plan=args.plan,
        machine_id=args.machine_id,
        license_id=args.license_id,
        private_key=args.key,
    )
    print(key)
    return 0


def cmd_check(args) -> int:
    try:
        payload = lic.verify_license_key(args.license_key, email=args.email, machine_id=args.machine_id)
    except lic.ClipShiftError as exc:
        print(f"INVALID: {exc}")
        return 1
    print(json.dumps(payload, indent=2))
    return 0


def cmd_webhook(args) -> int:
    raw = Path(args.body_file).read_bytes()
    try:
        result = lic.handle_paddle_webhook(
            raw, args.signature, raw_body=raw, secret=args.secret, private_key=args.key)
    except lic.ClipShiftError as exc:
        print(f"REJECTED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="ClipShift license key tool (merchant side)")
    sub = p.add_subparsers(dest="cmd", required=True)

    k = sub.add_parser("keygen", help="generate a new RSA keypair for license signing")
    k.add_argument("--out", default=".clipshift-license-private.json")
    k.add_argument("--bits", type=int, default=2048)
    k.add_argument("--force", action="store_true")
    k.set_defaults(func=cmd_keygen)

    s = sub.add_parser("sign", help="mint a signed license key with the private key")
    s.add_argument("--key", required=True, help="private key JSON file")
    s.add_argument("--email", required=True)
    s.add_argument("--tier", choices=lic.VALID_TIERS, default=lic.TIER_PRO)
    s.add_argument("--days", type=float, default=0, help="days until expiry (0 = never)")
    s.add_argument("--plan", default="monthly")
    s.add_argument("--machine-id", default="")
    s.add_argument("--license-id", default="")
    s.set_defaults(func=cmd_sign)

    c = sub.add_parser("check", help="verify a license key with the app's public key")
    c.add_argument("--license-key", required=True)
    c.add_argument("--email", default=None)
    c.add_argument("--machine-id", default=None)
    c.set_defaults(func=cmd_check)

    w = sub.add_parser("webhook", help="verify a Paddle webhook body and mint/deactivate")
    w.add_argument("--secret", required=True)
    w.add_argument("--signature", required=True)
    w.add_argument("--body-file", required=True)
    w.add_argument("--key", default=None, help="private key JSON file (needed to mint a key)")
    w.set_defaults(func=cmd_webhook)

    args = p.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
