"""Offline license issuance CLI (merchant side) — the day-zero tool for manual SBP transfers.

Mints a signed Pro key for a buyer and records it in merchant/merchant_data.json (dedupe: the same
email + expiry reuses the stored key instead of minting a new one). Emails the key when SMTP is
configured; otherwise prints it so the owner can paste it into the chat.

Needs CLIPSHIFT_LICENSE_PRIVATE_KEY (JSON inline or a path to the key file from
``scripts/clipshift_license_tool.py keygen``).

  python merchant/issue_key.py --email buyer@example.com                 # 30 days, email if SMTP set
  python merchant/issue_key.py --email buyer@example.com --days 7        # a free trial week
  python merchant/issue_key.py --email buyer@example.com --no-email      # print only, no record email
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "merchant"))

import merchant_core as mc  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Issue a ClipShift Pro license key (merchant side)")
    p.add_argument("--email", required=True, help="buyer email (the key is bound to it)")
    p.add_argument("--days", type=float, default=30, help="validity in days (default 30)")
    p.add_argument("--plan", default="monthly")
    p.add_argument("--no-email", action="store_true", help="do not email; just print the key")
    p.add_argument("--store", default=os.environ.get("MERCHANT_STORE") or "", help="issuance store path")
    args = p.parse_args(argv)

    store = mc.IssuanceStore(args.store or None)
    record = mc.issue_key(
        args.email,
        source="manual",
        days=args.days,
        plan=args.plan,
        store=store,
        send_email=not args.no_email,
    )
    print(json.dumps({
        "email": record.get("email"),
        "expires_at": record.get("expires_at"),
        "emailed": record.get("emailed"),
        "email_error": record.get("email_error"),
        "license_key": record.get("license_key"),
    }, indent=2, ensure_ascii=False))
    if record.get("email") and not record.get("emailed") and not args.no_email:
        print("\n(E-mail not sent — set SMTP_HOST/SMTP_USER/SMTP_PASSWORD/SMTP_FROM, "
              "or copy the key above to the buyer.)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
