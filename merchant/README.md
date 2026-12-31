# ClipShift merchant relay — payments → Pro accounts + license keys

The server that turns payments into Pro access. Since 1.2.125 it keeps a small SQLite account DB
(`accounts.py`): the app signs in with a 6-digit email code, the relay stores the subscription and
devices, and returns a signed Pro token (the same `CS1` key format, bound to the PC, valid offline
for up to 30 days). Old license keys keep working. The relay holds the **private** signing key
(the app only ever ships the public one, `backend/sharkyclips/license.py`), verifies provider
webhooks, mints keys, and emails buyers.

```
buyer pays (Robokassa / Paddle)
        │  webhook (signed)
        ▼
merchant/relay.py  ──verify──► merchant_core.issue_key() ──► signed CS1.… key
        │                                                        │
        └──────────────── SMTP: key → buyer's inbox ◄────────────┘
```

## Files

| File | What it is |
|---|---|
| `merchant_core.py` | issuance store (JSON, dedupe + audit), Robokassa signatures, SMTP delivery, Paddle wrapper |
| `accounts.py` | SQLite account store: email sign-in codes, subscriptions, devices (Free = 1, Pro = unlimited), sessions, payment dedupe, entitlement tokens, code email |
| `relay.py` | HTTP server: `/pay/rf`, `/thanks`, `/webhook/paddle`, `/webhook/robokassa`, `/issue`, `/list`, `/health`, `/account/*` |
| `issue_key.py` | offline CLI for manual issuance (day-zero SBP transfers) |
| `merchant_data.json` | created at runtime: every issued key (audit trail). **Never commit it.** |
| `accounts.db` | created at runtime (or `ACCOUNTS_DB`): accounts, devices, sessions, payments. **Never commit it; back it up.** |

Key signing itself lives in `backend/sharkyclips/license.py` (single source of truth).
Offline helpers: `scripts/clipshift_license_tool.py` (`keygen` / `sign` / `check` / `webhook`).

## Checkout page (site)

`docs/sitegen/checkout/` is the buyer-facing page (built into the site at `/checkout/`, noindex,
bilingual ru/en). It shows two cards:

- **RF (499 ₽)** — email field + "Pay" → the relay's `/pay/rf?email=…`, which signs a Robokassa
  payment link (card / СБП / QR) and pre-fills the buyer's email (`Email` param, not signed).
- **World ($11)** — "Buy with Paddle" → the Paddle checkout (Paddle collects email + payment).

Its config (relay URL + Paddle URL) is read from `docs/sitegen/checkout/config.json` at site-build
time (`config.example.json` shows the shape). Without that file the buttons say "payments are not
open yet", so the page is safe to publish before the providers are live. To go live:

1. Copy `config.example.json` → `config.json`, put the real relay `relay_base` and `paddle_url`.
2. Rebuild the site (`python docs/sitegen/build.py`) — the page's CSP hashes the inline scripts
   automatically, so nothing else needs editing.

`docs/sitegen/build.py` (`checkout_page()`) inlines + hash-pins the scripts and injects the config.

## Setup

### 1. Private key

Already generated for this repo: `.clipshift-license-private.json` (gitignored, root). Point the
relay at it:

```
CLIPSHIFT_LICENSE_PRIVATE_KEY=C:\Users\HP\ClipForge\.clipshift-license-private.json
```

(or the JSON inline). If you ever rotate: `python scripts/clipshift_license_tool.py keygen --out new.json`
and paste the new public key into `LICENSE_PUBLIC_KEY` in `backend/sharkyclips/license.py` + ship an
app update — old keys signed with the old key stop verifying.

### 2. Run it

```
.venv\Scripts\python merchant\relay.py
```

Listens on `127.0.0.1:8091` by default (`MERCHANT_HOST` / `MERCHANT_PORT`). Put it behind HTTPS
(nginx / caddy / Cloudflare Tunnel) — providers must reach it on a public URL, e.g.
`https://license.example.com` → set `PUBLIC_BASE_URL` so `/pay/rf` builds correct ResultURL/SuccessURL.

### 3. Environment

| Var | Needed for | Notes |
|---|---|---|
| `CLIPSHIFT_LICENSE_PRIVATE_KEY` | everything that mints keys | JSON or path to key file |
| `ROBOKASSA_MERCHANT_LOGIN` | RF payments | shop login from the cabinet |
| `ROBOKASSA_PASSWORD1` | RF payment links | Password#1 (form checksum) |
| `ROBOKASSA_PASSWORD2` | RF ResultURL | Password#2 (notification checksum) |
| `ROBOKASSA_PRICE` | RF | default `499.00` |
| `ROBOKASSA_HASH` | RF | default `md5` (match the shop's technical settings) |
| `PADDLE_WEBHOOK_SECRET` | global | from the Paddle cabinet (Notifications) |
| `ADMIN_TOKEN` | `/issue`, `/list`, `/account/plan`, `/account/users` | long random string; `Authorization: Bearer <token>` |
| `SMTP_HOST` `SMTP_PORT` `SMTP_USER` `SMTP_PASSWORD` `SMTP_FROM` `SMTP_SECURITY` | key + sign-in code delivery | e.g. Resend/Postmark SMTP or your own; `SMTP_SECURITY` = `ssl` (default) / `starttls` / `none`. Without SMTP the relay logs the sign-in code to its log |
| `ACCOUNTS_DB` | accounts | SQLite path, default `merchant/accounts.db`; on the VPS `/opt/clipshift/data/accounts.db` |
| `ACCOUNT_SECRET` | accounts | HMAC secret for sign-in codes (falls back to the license private key). Set a long random value |
| `ACCOUNT_FREE_DEVICES` | accounts | Free device limit, default `1` |
| `MERCHANT_STORE` | — | default `merchant/merchant_data.json` |
| `MERCHANT_HOST` `MERCHANT_PORT` `PUBLIC_BASE_URL` | — | server binding / public URL |

Account endpoints (all JSON; Caddy must route `/account/*` to the relay):

| Endpoint | Who | What |
|---|---|---|
| `POST /account/request-code` | app | `{email}` → emails a 6-digit code (10 min, 5 tries, 60 s resend) |
| `POST /account/verify` | app | `{email, code, device_id, device_name}` → session + signed token (Free: 1 device; Pro: unlimited) |
| `POST /account/refresh` | app | `{session_token, device_id}` → fresh token when under 15 days remain |
| `POST /account/signout` | app | `{session_token, device_id}` → ends the session (Free also frees the device slot) |
| `POST /account/plan` | admin | `{email, tier: "pro"\|"free", days?}` → manual Pro grant / revoke |
| `GET /account/users` | admin | list accounts, devices and subscriptions |

Robokassa `/webhook/robokassa` and Paddle webhooks write the payment into `accounts.db` too
(30 days from the current end, or the Paddle period end; deduped by payment id). Paddle
deactivate/cancel clamps the subscription to now. Back up `accounts.db` (sqlite3 `.backup`) daily.

## Robokassa (РФ, 499 ₽, card / СБП / QR)

1. Подключение самозанятого (паспорт + ИНН), счёт в любом банке. Тарифы/чеки — см. PROMO.md.
2. В личном кабинете → **Технические настройки**:
   - ResultURL: `https://<your-host>/webhook/robokassa`
   - SuccessURL: `https://<your-host>/thanks`
   - Включить **«запрашивать E-Mail у плательщика»** — иначе ключ некому отправить (резерв: выдача
     вручную через `/issue` или `merchant/issue_key.py`).
   - Способ подписи — оставь `md5` (или поставь тот же в `ROBOKASSA_HASH`).
3. Кнопка на сайте ведёт на `https://<your-host>/pay/rf?email=<buyer>` → релея.redirect на
   `auth.robokassa.ru` с подписью. Покупатель платит картой / СБП / QR.
4. Robokassa стучится на ResultURL (подписано Password#2) → релея проверяет подпись, сумму,
   эмитит ключ на 30 дней, отвечает `OK{InvId}`, отправляет ключ на email.

Рекуррент (автопродление) — только по согласованию с поддержкой Robokassa; стартуем на ежемесячных
ссылках, рекуррент запросим позже.

## Paddle (мир, $11/мес)

1. Аккаунт друга в NZ (merchant of record; Россия не поддерживается как страна продавца).
2. В кабинете Paddle → Notifications: webhook URL `https://<your-host>/webhook/paddle`,
   secret → `PADDLE_WEBHOOK_SECRET`.
3. В checkout'е передавай `custom_data.email` (релея его читает) — или Paddle шлёт email клиента.
4. События `subscription.*` (active) → релея эмитит ключ на конец оплаченного периода и пишет buyer'у;
   `canceled/paused/past_due` → деактивация (запись в store). Повторные события дедуплицируются.

## Ручная выдача (день-нуль, СБП переводом)

Пока провайдеры подключаются — покупатель переводит 499 ₽ по СБП, ты выдаёшь ключ:

```
.venv\Scripts\python merchant\issue_key.py --email buyer@example.com            # 30 дней + email
.venv\Scripts\python merchant\issue_key.py --email buyer@example.com --no-email # только вывести ключ
.venv\Scripts\python merchant\issue_key.py --email buyer@example.com --days 7   # пробная неделя
```

Или через HTTP (для автоматизации / удалённо):

```
curl -X POST https://<host>/issue -H "Authorization: Bearer $ADMIN_TOKEN" \
     -H "Content-Type: application/json" -d '{"email":"buyer@example.com","days":30}'
```

Чек в «Мой налог» при ручных переводах ставишь вручную (это обязанность самозанятого).

## Безопасность

- Приватный ключ только здесь; в репо и приложении — только публичный.
- `merchant_data.json` и ключи — секреты: в `.gitignore`, не коммитить, не шипить.
- `/issue` и `/list` под `ADMIN_TOKEN` (сравнивается через `secrets.compare_digest`).
- Подписи провайдеров проверяются; ответ `OK{InvId}` только при валидной подписи и сумме.
- Релея не хранит данные карт — только email + ключи (audit). Удали `merchant_data.json`, если он
  «набудет» лишнего; ключи всё равно верифицируются публичным ключом в приложении.
