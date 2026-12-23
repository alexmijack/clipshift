"""1.2.101: the website update can't stop unnoticed: the site repo's workflow restarts itself (a chain,
GitHub's hourly cron ran every 10-12 h) and the app repo's watchdog opens / closes one issue."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SITEGEN = ROOT / "docs" / "sitegen"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc).timestamp()


def _load(name: str, path: Path):
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(path.parent))


W = _load("site_watchdog_t", SITEGEN / "site_watchdog.py")
U = _load("site_update_t", SITEGEN / "site-repo" / "update_from_release.py")


def _iso(hours_ago: float) -> str:
    return datetime.fromtimestamp(NOW - hours_ago * 3600, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitHub:
    def __init__(self, release_age_h=5.0, last_run_h=0.5, issues=None):
        self.release_age_h, self.last_run_h = release_age_h, last_run_h
        self.issues = list(issues or [])
        self.calls: list[tuple] = []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.endswith("/releases/latest"):
            return {"tag_name": "v1.2.101", "published_at": _iso(self.release_age_h)}
        if "/actions/workflows/" in path:
            runs = [] if self.last_run_h is None else [{"status": "completed", "updated_at": _iso(self.last_run_h)},
                                                       {"status": "in_progress", "updated_at": _iso(0)}]
            return {"workflow_runs": runs}
        if method == "GET" and path.endswith("/issues?state=open&per_page=100"):
            return self.issues
        if method == "POST" and path.endswith("/issues"):
            self.issues.append({"number": 77, "title": body["title"]})
            return {"number": 77}
        return {}


REL = {"version": "1.2.101", "files": {"setup": {"name": "ClipShift-Setup-1.2.101.exe", "bytes": 10, "sha256": "a" * 64}}}


def _site(version: str) -> dict:
    import json

    return {"release.json": json.dumps({"version": version, "files": {"setup": {"sha256": "a" * 64, "bytes": 10}}}),
            "download.html": f"ClipShift-Setup-{version}.exe {'a' * 64}", "updates.html": f'id="v{version}"'}


def test_all_fine_opens_nothing():
    gh = FakeGitHub()
    found = W.problems(api=gh, read_site=lambda _u: _site("1.2.101"), latest=lambda _r: REL, now=NOW)
    assert found == []
    assert W.report(found, api=gh) == "all fine"
    assert not [c for c in gh.calls if c[0] != "GET"]


def test_stale_site_after_the_grace_time_opens_one_issue_then_comments_then_closes():
    gh = FakeGitHub(release_age_h=5.0)
    found = W.problems(api=gh, read_site=lambda _u: _site("1.2.100"), latest=lambda _r: REL, now=NOW)
    assert found and "v1.2.101" in found[0]
    assert W.report(found, api=gh) == "opened #77"
    assert W.report(found, api=gh) == "commented on #77"  # still open: one issue, never a second
    assert sum(1 for c in gh.calls if c[0] == "POST" and c[1].endswith("/issues")) == 1
    assert W.report([], api=gh) == "closed #77"
    assert any(c[0] == "PATCH" and c[2]["state"] == "closed" for c in gh.calls)


def test_a_brand_new_release_has_time_unless_no_grace():
    gh = FakeGitHub(release_age_h=0.3)
    assert W.problems(api=gh, read_site=lambda _u: _site("1.2.100"), latest=lambda _r: REL, now=NOW) == []
    found = W.problems(api=gh, read_site=lambda _u: _site("1.2.100"), latest=lambda _r: REL, now=NOW, grace_h=0)
    assert found and "v1.2.101" in found[0]


def test_a_stopped_update_chain_is_reported_even_when_the_site_is_current():
    for last in (4.0, None):  # 4 h without a finished run / no run at all
        gh = FakeGitHub(last_run_h=last)
        found = W.problems(api=gh, read_site=lambda _u: _site("1.2.101"), latest=lambda _r: REL, now=NOW)
        assert len(found) == 1 and "update workflow" in found[0] and "gh workflow run" in found[0]


def test_site_workflow_restarts_itself_and_the_cron_is_only_a_backup():
    wf = yaml.safe_load((SITEGEN / "site-repo" / "update.yml").read_text(encoding="utf-8"))
    on = wf.get("on") or wf.get(True)
    assert "workflow_dispatch" in on and on["schedule"]
    assert wf["permissions"]["actions"] == "write"
    nxt = wf["jobs"]["next"]
    assert nxt["needs"] == "update" and nxt["if"] == "always()"  # also after a failed update
    run = "\n".join(s.get("run", "") for s in nxt["steps"])
    assert "--watch" in run and "gh workflow run update.yml" in run
    assert int(wf["env"]["WATCH_MIN"]) + 10 <= nxt["timeout-minutes"]


def test_watch_returns_at_once_for_a_release_the_site_does_not_offer(monkeypatch):
    t = {"now": 0.0}
    seen = {"n": 0}

    def waiting():
        seen["n"] += 1
        return "1.2.101" if seen["n"] >= 3 else None

    monkeypatch.setattr(U, "new_release_waiting", waiting)
    v = U.watch(25, every=120, sleep=lambda s: t.__setitem__("now", t["now"] + s), clock=lambda: t["now"])
    assert v == "1.2.101" and t["now"] == 240  # the third look, 4 minutes in
    seen["n"] = -100
    t["now"] = 0.0
    assert U.watch(25, every=120, sleep=lambda s: t.__setitem__("now", t["now"] + s), clock=lambda: t["now"]) is None
    assert t["now"] <= 25 * 60


def test_watchdog_runs_after_every_release_and_on_a_schedule():
    inst = (ROOT / ".github" / "workflows" / "installer.yml").read_text(encoding="utf-8")
    assert "site_watchdog.py --wait" in inst and "issues: write" in inst
    chk = yaml.safe_load((ROOT / ".github" / "workflows" / "site-check.yml").read_text(encoding="utf-8"))
    assert chk["permissions"]["issues"] == "write"
    assert "site_watchdog.py" in chk["jobs"]["live-site"]["steps"][-1]["run"]
