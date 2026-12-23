"""Phase 3 (1.2.103): ClipShift' OWN TikTok and Instagram apps, behind one switch per platform.

The goal: the user connects an account once ("Connect" -> the platform's own page -> "Allow") and
from then on "Share" posts everywhere by itself, through the official APIs only:
  tiktok  TikTok Content Posting API, Direct Post (Login Kit for Desktop, PKCE, loopback redirect
          http://127.0.0.1:*/api/platforms/tiktok/callback - TikTok allows a wildcard port there)
  reels   Instagram API with Unified Login (1.2.114: Meta closed "Instagram Login" for new apps): Facebook
          Login for Business with the configuration REELS_CONFIG, the person logs in with Instagram or
          Facebook, no Page needed. Meta wants one fixed redirect address, so the sign-in comes back to
          the website's small relay page RELAY, which sends the browser on to
          http://127.0.0.1:<port>/api/platforms/reels/callback; the port rides in the OAuth state, the
          code is useless without our app secret

Both platforms review an app before it may post for everyone (TikTok's audit, Meta's App Review).
That is ClipShift' job, once, never the user's: docs/platform-approval/ has the texts. Until a
platform approves, its SWITCH stays False and nothing here talks to it: the Share button opens that
platform's upload page filled in (assisted upload) and the user presses Post. When approval comes,
flip the switch (and ship the app's keys, below) in a release: everything else is already wired.

The app keys (client key / secret, app id / secret) never live in the repo. Where they come from:
  1. SHARKYCLIPS_OFFICIAL_APPS = path to a JSON file (tests, a dev build)
  2. <settings>/official_apps.json
  3. official_apps.json next to this file (the installer build writes it from a CI secret)
Form: {"tiktok": {"client_key": "...", "client_secret": "..."},
       "reels": {"app_id": "...", "app_secret": "..."}}   (the META app's id and secret; "config_id" optional)

Tests switch a platform on with SHARKYCLIPS_OFFICIAL_API=tiktok,reels (loopback fake servers only).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import config

# Flip to True when the platform has approved ClipShift' app (see docs/platform-approval/).
SWITCH = {"tiktok": False, "reels": False, "facebook": False}
PLATFORMS = ("tiktok", "reels", "facebook")
# 1.2.116: Meta lets the people with a role on its app (owner, testers) use it before the approval, so Connect shows
# as soon as this build has the keys; anybody else gets Meta's refusal and the helped way (web/helped.py)
BEFORE_APPROVAL = ("reels", "facebook")
RELAY = "https://utkualsir.github.io/sharkyclips-site/connect/instagram.html"
# The Facebook Login for Business configuration of ClipShift' Meta app. Meta: "The config_id isn't a secret."
REELS_CONFIG = "2405857586618657"
FILE = "official_apps.json"


def _forced() -> set[str] | None:
    raw = os.environ.get("SHARKYCLIPS_OFFICIAL_API")
    if raw is None:
        return None
    return {p.strip() for p in raw.split(",") if p.strip()}


def switched_on(platform: str) -> bool:
    forced = _forced()
    if forced is not None:
        return platform in forced
    return bool(SWITCH.get(platform))


def _candidates() -> list[Path]:
    out: list[Path] = []
    env = os.environ.get("SHARKYCLIPS_OFFICIAL_APPS")
    if env:
        out.append(Path(env))
    out.append(config.config_dir() / FILE)
    out.append(Path(__file__).with_name(FILE))
    return out


def app(platform: str) -> dict | None:
    """ClipShift' own app keys for the platform, or None when this build has none."""
    if platform == "facebook":  # the same Meta app and sign-in as Instagram
        platform = "reels"
    need = ("client_key", "client_secret") if platform == "tiktok" else ("app_id", "app_secret")
    for path in _candidates():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entry = data.get(platform) if isinstance(data, dict) else None
        if isinstance(entry, dict) and all(str(entry.get(k) or "").strip() for k in need):
            keys = {k: str(entry[k]).strip() for k in need}
            if platform == "reels":
                keys["config_id"] = str(entry.get("config_id") or REELS_CONFIG).strip()
            return keys
    return None


def enabled(platform: str) -> bool:
    """ClipShift' own app can be used: the keys are in this build AND it is approved, or (Meta) people with a
    role on the app may use it already."""
    if platform not in PLATFORMS:
        return False
    open_now = switched_on(platform) or (_forced() is None and platform in BEFORE_APPROVAL)
    return open_now and app(platform) is not None


def relay() -> str:
    """Instagram's redirect address (the website relay; tests point it at the fake server, loopback only)."""
    from urllib.parse import urlparse

    url = os.environ.get("SHARKYCLIPS_OFFICIAL_RELAY")
    if url and (urlparse(url).hostname or "") in ("127.0.0.1", "localhost", "::1"):
        return url
    return RELAY
