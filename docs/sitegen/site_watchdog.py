"""Watchdog of the website update (1.2.101): opens an issue in the app repo when the website falls behind.

    python docs/sitegen/site_watchdog.py [--wait SECONDS] [--no-grace] [--dry-run]

The site repo (utkualsir/sharkyclips-site) puts every release's website live by itself (its "Update
from the latest release" workflow, a self-restarting chain since 1.2.101; before, GitHub's hourly cron
ran only every 10-12 hours). This checks two things and reports a problem as ONE open issue titled
"[site-watchdog] ..." (a comment is added when it is still open; it is closed by itself once all is
well again):

  1. the live site offers the newest release (version, sizes, checksums, Updates entry:
     check_release.compare), once the release is older than GRACE_H hours;
  2. the update chain still runs: a run of the site workflow finished within CHAIN_H hours.

Standard library only. GITHUB_TOKEN (issues: write on the app repo) is needed to open / close issues.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_release  # noqa: E402

APP_REPO = "alexmijack/clipshift"
SITE_REPO = "alexmijack/clipshift"
SITE_URL = "https://clipshift.ru/"
WORKFLOW = "update.yml"
GRACE_H = 2.0  # a new release may take this long to reach the website (the installer build ~40 min)
CHAIN_H = 3.0  # the chain finishes a run about every 30-45 min; nothing for this long = it stopped
TITLE = "[site-watchdog] The website update stopped"


def _api(method: str, path: str, body: dict | None = None) -> dict | list:
    headers = {"User-Agent": check_release.UA, "Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"https://api.github.com{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 (https only)
        raw = r.read()
    return json.loads(raw) if raw else {}


def _age_h(iso: str | None, now: float) -> float | None:
    if not iso:
        return None
    t = datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    return (now - t) / 3600.0


def problems(api=_api, read_site=check_release.read_site, latest=check_release.latest_release,
             now: float | None = None, grace_h: float = GRACE_H) -> list[str]:
    """Everything wrong right now (empty = the website and its update chain are fine)."""
    now = time.time() if now is None else now
    out: list[str] = []
    rel_raw = api("GET", f"/repos/{APP_REPO}/releases/latest")
    rel_age = _age_h(rel_raw.get("published_at"), now)
    try:
        rel = latest(APP_REPO)
        site_problems = check_release.compare(read_site(SITE_URL), rel)
    except OSError as exc:
        site_problems = [f"the live site could not be read: {exc}"]
        rel = {"version": rel_raw.get("tag_name", "?").lstrip("v")}
    if site_problems and (rel_age is None or rel_age >= grace_h):
        age = f"{rel_age:.1f} h" if rel_age is not None else "?"
        out.append(f"The live website does not offer release v{rel['version']} (published {age} ago):")
        out += [f"  - {p}" for p in site_problems]
    try:
        runs = api("GET", f"/repos/{SITE_REPO}/actions/workflows/{WORKFLOW}/runs?per_page=20")
    except OSError:
        return out  # no such workflow (the VPS site is deployed by hand): the chain check does not apply
    finished = [r for r in runs.get("workflow_runs", []) if r.get("status") == "completed"]
    last = max((r.get("updated_at") or "" for r in finished), default="")
    last_age = _age_h(last or None, now)
    if last_age is None or last_age >= CHAIN_H:
        when = f"{last_age:.1f} h ago" if last_age is not None else "never"
        out.append(f"The site's update workflow last finished a run {when} (expected: every hour at most). "
                   f"Restart it: gh workflow run {WORKFLOW} -R {SITE_REPO}")
    return out


def _open_issue(api) -> dict | None:
    issues = api("GET", f"/repos/{APP_REPO}/issues?state=open&per_page=100")
    return next((i for i in issues if not i.get("pull_request") and str(i.get("title", "")).startswith("[site-watchdog]")),
                None)


def report(found: list[str], api=_api, dry_run: bool = False) -> str:
    """Open / comment / close the one watchdog issue. Returns what it did."""
    issue = _open_issue(api)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if found:
        body = (f"Checked {stamp} by the \"Website matches the release\" workflow.\n\n" + "\n".join(found) +
                f"\n\nBy hand: `python docs/sitegen/check_release.py --site {SITE_URL}`\n"
                "This issue closes by itself once the website is current again.")
        if dry_run:
            return "would " + ("comment" if issue else "open") + ":\n" + body
        if issue:
            api("POST", f"/repos/{APP_REPO}/issues/{issue['number']}/comments", {"body": body})
            return f"commented on #{issue['number']}"
        made = api("POST", f"/repos/{APP_REPO}/issues", {"title": TITLE, "body": body})
        return f"opened #{made.get('number')}"
    if issue:
        if dry_run:
            return f"would close #{issue['number']}"
        api("POST", f"/repos/{APP_REPO}/issues/{issue['number']}/comments",
            {"body": f"The website and its update are current again ({stamp}). Closing."})
        api("PATCH", f"/repos/{APP_REPO}/issues/{issue['number']}", {"state": "closed", "state_reason": "completed"})
        return f"closed #{issue['number']}"
    return "all fine"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wait", type=int, default=0, help="keep checking this many seconds while something is wrong")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-grace", action="store_true", help="a brand-new release counts at once (after --wait)")
    a = ap.parse_args(argv)
    deadline = time.monotonic() + a.wait
    while True:
        found = problems(grace_h=0.0 if a.no_grace else GRACE_H)
        if not found or time.monotonic() >= deadline:
            break
        print(f"not yet: {found[0]} (checking again)")
        time.sleep(60)
    print("\n".join(found) or "the website and its update chain are current")
    print(report(found, dry_run=a.dry_run))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
