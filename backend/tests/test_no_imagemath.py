"""Pillow's ImageMath stays unused, and the short-lived advisory ignores stay well-formed.

GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940): ImageMath's integer divide / modulo crash the process on
INT32_MIN / -1 (a crafted TIFF gives such a mode-"I" image). No fixed Pillow exists yet, so
pip-audit and OSV-Scanner ignore it for a limited time (osv-scanner.toml) on the grounds that
SharkyClips never uses ImageMath. This test keeps that true: a new use would bring the hole back.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
THIS = Path(__file__).resolve().relative_to(ROOT).as_posix()


def _audit_ignores():
    spec = importlib.util.spec_from_file_location("audit_ignores", ROOT / "scripts" / "audit_ignores.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_imagemath_in_the_code():
    # git grep: tracked AND new, not-ignored files (a fresh file is caught before its first commit);
    # build output / the installer's staged Python are ignored by git and so skipped.
    res = subprocess.run(
        ["git", "grep", "--untracked", "-n", "-I", "-E", r"ImageMath|_imagingmath",
         "--", "*.py", "*.pyi", "*.pyw", f":!{THIS}"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert res.returncode in (0, 1), res.stderr  # 1 = no match, anything else = git failed
    assert res.stdout.strip() == "", (
        "Pillow's ImageMath is used (GHSA-rr9w-vmjp-9cg9 is ignored only because it is not):\n" + res.stdout
    )


def test_the_grep_finds_a_use():
    # The check above must really see a use: same pattern on a sample line.
    import re
    pat = re.compile(r"ImageMath|_imagingmath")
    assert pat.search("from PIL import Image, ImageMath")
    assert pat.search('importlib.import_module("PIL.ImageMath")')
    assert pat.search("from PIL import _imagingmath")
    assert not pat.search("from PIL import Image, ImageOps")


def test_every_ignore_has_a_reason_and_an_end_date():
    mod = _audit_ignores()
    entries = mod.load()
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids))
    for e in entries:
        assert e["reason"].strip(), e
        assert e["until"] is not None, f"{e['id']}: ignoreUntil is required (at most {mod.MAX_DAYS} days)"


def test_pip_audit_gets_only_ignores_that_did_not_run_out(tmp_path):
    mod = _audit_ignores()
    cfg = tmp_path / "osv-scanner.toml"
    cfg.write_text(
        '[[IgnoredVulns]]\nid = "GHSA-aaaa"\nignoreUntil = 2030-01-10T00:00:00Z\nreason = "x"\n\n'
        '[[IgnoredVulns]]\nid = "GHSA-bbbb"\nignoreUntil = 2030-01-01\nreason = "y"\n',
        encoding="utf-8",
    )
    entries = mod.load(cfg)
    now = dt.datetime(2030, 1, 5, tzinfo=dt.timezone.utc)
    assert mod.pip_audit_args(entries, now) == ["--ignore-vuln", "GHSA-aaaa"]
    later = dt.datetime(2030, 2, 1, tzinfo=dt.timezone.utc)
    assert mod.pip_audit_args(entries, later) == []


def test_fix_status_sees_a_fixed_release():
    mod = _audit_ignores()
    still = {"affected": [{"package": {"ecosystem": "PyPI", "name": "pillow"},
                           "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"last_affected": "13.0.0"}]}],
                           "versions": ["12.3.0", "13.0.0"]}]}
    assert mod.fix_status(still, {"pillow": "13.0.0"}) == []
    # a newer release the advisory does not list as affected
    assert "13.0.1" in mod.fix_status(still, {"pillow": "13.0.1"})[0]
    # the advisory names the fixed release
    fixed = {"affected": [{"package": {"ecosystem": "PyPI", "name": "Pillow"},
                           "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "13.1.0"}]}],
                           "versions": ["13.0.0"]}]}
    assert "13.1.0" in mod.fix_status(fixed, {"pillow": "13.0.0"})[0]


def test_ci_passes_the_shared_list_to_both_scanners():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scan source --config osv-scanner.toml" in ci
    assert "$(python scripts/audit_ignores.py pip-audit-args)" in ci
    assert "python scripts/audit_ignores.py check" in ci
    daily = (ROOT / ".github" / "workflows" / "audit-ignores.yml").read_text(encoding="utf-8")
    assert "audit_ignores.py check --strict" in daily
