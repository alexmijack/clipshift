"""The short-lived advisory ignores in osv-scanner.toml, for pip-audit and for a "fix is out" check.

    python scripts/audit_ignores.py pip-audit-args   # --ignore-vuln ID for every entry not run out
    python scripts/audit_ignores.py check            # warn when a fixed release is out / an entry ran out
    python scripts/audit_ignores.py check --strict   # same, but exit 1 (the daily workflow goes red)

`check` asks osv.dev for each ignored advisory and PyPI for the package's newest release. A fix is
"out" when the advisory names a fixed version, or when PyPI's newest release is not in the
advisory's list of affected versions. Then: raise the floor in backend/requirements*.txt to the
fixed release and delete the entry from osv-scanner.toml. Standard library only (runs in CI
before anything is installed). A network error is reported, never treated as "no fix".
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "osv-scanner.toml"
MAX_DAYS = 30


def _as_utc(value) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day, tzinfo=dt.timezone.utc)
    raise ValueError(f"ignoreUntil must be a TOML date, got {value!r}")


def load(path: Path = CONFIG) -> list[dict]:
    """Entries of [[IgnoredVulns]]: id, until (aware datetime or None), reason."""
    if not path.exists():
        return []
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for raw in data.get("IgnoredVulns", []):
        out.append({"id": str(raw["id"]), "until": _as_utc(raw.get("ignoreUntil")),
                    "reason": str(raw.get("reason", ""))})
    return out


def active(entries: list[dict], now: dt.datetime | None = None) -> list[dict]:
    now = now or dt.datetime.now(dt.timezone.utc)
    return [e for e in entries if e["until"] is None or e["until"] > now]


def pip_audit_args(entries: list[dict], now: dt.datetime | None = None) -> list[str]:
    args: list[str] = []
    for e in active(entries, now):
        args += ["--ignore-vuln", e["id"]]
    return args


def fix_status(vuln: dict, latest: dict[str, str]) -> list[str]:
    """Why a fix looks out for this OSV record (empty = still no fix). latest: package -> newest."""
    notes = []
    for aff in vuln.get("affected", []):
        pkg = aff.get("package", {})
        if pkg.get("ecosystem") != "PyPI":
            continue
        name = pkg.get("name", "").lower()
        fixed = [ev["fixed"] for r in aff.get("ranges", []) for ev in r.get("events", []) if "fixed" in ev]
        if fixed:
            notes.append(f"{name}: the advisory names a fixed release ({', '.join(fixed)})")
            continue
        newest = latest.get(name)
        if newest and newest not in set(aff.get("versions", [])):
            notes.append(f"{name}: newest release {newest} is not listed as affected")
    return notes


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "audit-ignores-check"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (fixed https hosts)
        return json.load(resp)


def _report(kind: str, msg: str) -> None:
    print(f"::{kind}::{msg}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"- **{kind}**: {msg}\n")


def check(entries: list[dict], now: dt.datetime | None = None) -> int:
    """Number of things that need a person (fix out, entry ran out, entry too long, lookup failed)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    problems = 0
    for e in entries:
        vid = e["id"]
        if e["until"] is None or e["until"] - now > dt.timedelta(days=MAX_DAYS + 1):
            _report("warning", f"{vid}: ignoreUntil must be set and at most {MAX_DAYS} days ahead")
            problems += 1
        elif e["until"] <= now:
            _report("warning", f"{vid}: the ignore ran out on {e['until']:%Y-%m-%d}; the finding is back. "
                               "Upgrade the package or renew the entry with a reason")
            problems += 1
        try:
            vuln = _get_json(f"https://api.osv.dev/v1/vulns/{vid}")
            latest = {}
            for aff in vuln.get("affected", []):
                pkg = aff.get("package", {})
                if pkg.get("ecosystem") == "PyPI" and pkg.get("name"):
                    name = pkg["name"].lower()
                    latest[name] = _get_json(f"https://pypi.org/pypi/{name}/json")["info"]["version"]
        except Exception as exc:  # noqa: BLE001 - report, never read as "no fix"
            _report("warning", f"{vid}: could not ask osv.dev / PyPI ({exc.__class__.__name__}: {exc})")
            problems += 1
            continue
        notes = fix_status(vuln, latest)
        if notes:
            _report("warning", f"{vid}: a fix looks released - {'; '.join(notes)}. Upgrade the package "
                               "(raise the floor in backend/requirements*.txt) and delete the entry from osv-scanner.toml")
            problems += 1
        else:
            print(f"{vid}: still no fixed release (newest: {', '.join(f'{k} {v}' for k, v in latest.items())}); "
                  f"ignored until {e['until']:%Y-%m-%d}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["pip-audit-args", "check"])
    ap.add_argument("--strict", action="store_true", help="exit 1 when something needs a person")
    ap.add_argument("--config", type=Path, default=CONFIG)
    a = ap.parse_args(argv)
    entries = load(a.config)
    if a.command == "pip-audit-args":
        print(" ".join(pip_audit_args(entries)))
        return 0
    problems = check(entries)
    return 1 if (problems and a.strict) else 0


if __name__ == "__main__":
    sys.exit(main())
