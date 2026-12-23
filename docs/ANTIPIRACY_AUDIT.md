# ClipShift anti-piracy audit & subscription hardening (1.2.114, 2026-12-18)

Scope: the Free / Pro subscription model, license key issuance and activation, the Paddle Billing
flow, feature gates in the renderer / exporter / CLI / web API, the daily render limit, and the
runtime integrity checks. Method: code review of `backend/sharkyclips/license.py`,
`protection.py`, `render.py`, `export.py`, `edit/brand.py`, `ingest.py`, `web/app.py`,
`web/studio.py`, `cli.py`, the new merchant tool `scripts/clipshift_license_tool.py`, plus the new
regression suite `backend/tests/test_license.py`.

Threat model: a paying or non-paying user has the installed app (Python source) and the settings
folder `~/.sharkyclips` on their own PC. They may edit files, set environment variables, copy the
settings folder to another PC, tamper with the local counter, replay an old activation or try to
forge a license key / Paddle webhook. They do **not** have the merchant relay or the private key.

## Findings

| ID | Severity | Finding | Fix | Status |
|----|----------|---------|-----|--------|
| AP-01 | **High** | License keys were signed with a symmetric HMAC-SHA256 using a default secret embedded in the app source (`_DEFAULT_LICENSE_SECRET`). Anyone who read `license.py` (or the shipped `.py` files) could mint unlimited "Pro" keys offline. | Switched to **RSA-2048, RSASSA-PKCS1-v1.5 + SHA-256**, pure standard library. The app embeds only the **public** key (`LICENSE_PUBLIC_KEY`); the private key is generated once by `scripts/clipshift_license_tool.py keygen`, lives only on the merchant relay / offline signer (env `CLIPSHIFT_LICENSE_PRIVATE_KEY` or a git-ignored file, never in the repo or installer). Old HMAC keys no longer verify. | Fixed |
| AP-02 | **High** | Test-only environment overrides worked in production: `CLIPSHIFT_MACHINE_ID` let anyone claim the owner's machine id (owner mode = free Pro) and `CLIPSHIFT_LICENSE_PUBLIC_KEY` let anyone supply their own public key and self-sign keys. | Both overrides are now honoured only when `SHARKYCLIPS_TESTING=1` (set by `backend/tests/conftest.py`), never in a shipped app. | Fixed |
| AP-03 | **High** | `license.json` was a plaintext file: changing `tier` / `expires_at` / `email` by hand was not detected. | Activation record is sealed with a machine-bound HMAC (`_state_key(machine_id, "license")`) and re-checked on every read; any edit, a moved settings folder, or a mismatched machine id falls back to Free. The signed key itself is re-verified (signature, email, expiry, machine binding). | Fixed |
| AP-04 | **Medium** | The Free daily limit (1 render/day) was a check-then-increment: two queue entries started together could both pass; a failed render consumed the day's slot; the counter file was plaintext and could simply be set to `0`. | Counter is sealed with a machine-bound HMAC (`daily_renders.json`); `reserve_daily_render()` takes the slot atomically under a lock **before** ffmpeg starts and `release_daily_render()` returns it if the job fails. A tampered counter fails closed (`daily_tamper`) instead of granting a render. Wired into web render, web montage and CLI render. | Fixed |
| AP-05 | **Medium** | Pro features existed only as data in `license.py`; nothing enforced them. A Free user could export Premiere/DaVinci timelines, use hardware (GPU) encoders, download >1080p sources, batch-render many clips from the CLI and save unlimited brand presets. | Gates added: `ExportRequest.from_dict` (`davinci_xml` / `premiere_xml`), `export.resolve_spec` + `license.check_output_resolution` (>1080p output), `license.max_download_height` cap in `ingest.py`, hardware encoders filtered out in `render._codec_candidates` / `pick_encoder` and refused in `PUT /api/settings` (`video_encoder`), `brand.save` (`max_brands`), `cli.cmd_render` (`batch_cli` when >1 clip is chosen). Each raises `ClipShiftError` with `code="upgrade_required"`. | Fixed |
| AP-06 | **Low** | `protection.py` was an unused, mojibake stub (`EXPECTED_HASHES = {}`) that referenced this document but was imported nowhere. | Rewritten: release-build SHA-256 integrity manifest (`sharkyclips/integrity.json`, git-ignored, written by `write_manifest()` at build time) compared at server start in `_serve_locked`; Windows anti-debug port hint. Warnings only — never blocks startup. Tested (`test_integrity_manifest_detects_tampering`). | Fixed (deterrent) |
| AP-07 | **Low** | Paddle webhook handler minted keys when `subscription.updated` arrived with a non-active status such as `expired`. | `expired` / `inactive` statuses are treated as inactive; cancellation / pause / past due / expiry / refund events return `deactivate`. Signature check: `Paddle-Signature: ts=...;h1=...`, HMAC-SHA256 over `ts:raw_body`, 300 s timestamp tolerance, constant-time compare, raw body checked (tampering with whitespace rejects). | Fixed |
| AP-08 | **Info** | The desktop app itself exposes `POST /api/license/activate` and `/deactivate` only; there is no public webhook endpoint on `localhost` that Paddle could call. | Documented: only the merchant relay (public HTTPS) runs `handle_paddle_webhook`; the desktop app only verifies keys offline. | Verified |

## What is enforced today

- **Tiers** (`license.get_license()`): Free = 1 render/day, 1 brand preset, 1080p (long side 1920,
  e.g. 1080x1920 vertical), CPU encoders only, no editor timelines, single-clip CLI, no watermark.
  Pro = unlimited renders/brands, 4K ceiling, GPU encoders, Premiere/DaVinci XML, batch CLI.
- **Owner mode**: the developer's PC (`OWNER_MACHINE_ID` from the SMBIOS UUID) always gets Pro.
  The owner email is display-only; an email typed in settings never grants Pro.
- **Keys**: `CS1.<b64url(payload)>.<b64url(RSA-2048 PKCS#1 v1.5 SHA-256 sig)>`, payload =
  email, tier, plan, license_id, issued_at, expires_at, optional machine_id. Every read verifies
  the RSA signature with the embedded public key, then email (if given), expiry and machine
  binding. `activate_license()` refuses another PC's email mismatch / expired keys.
- **Local state**: `license.json` and `daily_renders.json` are machine-bound HMAC sealed; editing,
  truncating or copying them to another PC drops the user to Free / reports tamper.
- **Paddle**: signature verification + event-to-action mapping (`activate` → signed key,
  `deactivate` → remove license) implemented in `license.handle_paddle_webhook`; the private
  signing key is required to mint (`CLIPSHIFT_LICENSE_PRIVATE_KEY` on the relay only).
- **Release integrity**: optional `integrity.json` manifest checked at startup; prints warnings
  on tamper (does not crash the app for legitimate source checkouts, where no manifest exists).

## Residual risks (accepted for an offline local app)

Python is shipped as readable source; a determined attacker with local admin rights can always
patch `license.py` (force `is_owner() -> True`), delete `daily_renders.json` (resets the day's
count), roll the system clock, or regenerate `integrity.json`. No client-side check can prevent
that without a server round-trip or heavy obfuscation — neither is worth it for a $11/month tool.

Practical mitigations already in place or recommended next:

1. **Relay-side truth** (recommended, needs the friend's Paddle account): do not mint on webhook
   alone without checking the subscription via the Paddle API; store `subscription_id → email,
   status, current_period_end`; dedupe events by `event_id`; issue short-lived keys (31–35 days)
   that are re-issued on `subscription.updated` / renewal (the app then stops working after expiry
   unless renewed, so leaked keys die quickly).
2. **Key hygiene**: private key lives only on the relay (secret manager / env), never committed
   (`.gitignore` covers `.clipshift-license-private.json` and `license_private_key.json`);
   rotate keypair + ship a new app build if it ever leaks.
3. **Limit casual sharing**: optional `--machine-id` when minting binds a key to one PC; consider
   a one-time machine bind on first activation (relay records it) if abuse appears.
4. **Build hardening** (later, optional): ship with PyInstaller/Nuitka to raise the effort of
   patching; sign the installer; keep the RSA public key only in the compiled binary.
5. **Don't over-promise 4K**: Free is now capped at 1080p and Pro's ceiling is 4K, but there is no
   4K export preset in the UI yet (all current presets are ≤1920 long side; Pro can set
   `download_max_height` to 2160 in config). Add a 4K preset or soften the landing copy before
   selling 4K as a shipped feature.

## Relay runbook (merchant side)

```powershell
# once: generate keypair; paste the public key into LICENSE_PUBLIC_KEY in license.py
python scripts/clipshift_license_tool.py keygen --out .clipshift-license-private.json
# issue a key by hand (support / tests)
python scripts/clipshift_license_tool.py sign --key .clipshift-license-private.json --email buyer@example.com --days 31
# check a key
python scripts/clipshift_license_tool.py check --license-key CS1... --email buyer@example.com
# process a Paddle webhook (raw body + Paddle-Signature header)
$env:PADDLE_WEBHOOK_SECRET = "..."
$env:CLIPSHIFT_LICENSE_PRIVATE_KEY = "C:\secrets\clipshift-private.json"
python scripts/clipshift_license_tool.py webhook --secret $env:PADDLE_WEBHOOK_SECRET --signature "ts=...;h1=..." --body-file event.json --key $env:CLIPSHIFT_LICENSE_PRIVATE_KEY
```

The relay returns the signed `license_key` to the buyer by email / success page; the buyer pastes
it into ClipShift → Settings → License (`POST /api/license/activate`).

## Tests

`backend/tests/test_license.py` covers: owner machine gets Pro; other machines default to Free;
RSA signed key roundtrip, payload tamper, wrong email, expiry, machine binding, forged keypair;
activation record machine seal and copy-to-another-PC; atomic daily reserve / release / tamper;
Free feature gates (brands, editors, 4K, download height, hardware encoders, batch CLI); Pro
unlocking everything; Paddle signature valid / tampered body / cancel; integrity manifest
tampering. Run with:

```
.venv/Scripts/python -m pytest backend/tests/test_license.py -q
```
