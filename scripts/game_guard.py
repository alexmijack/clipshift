"""The dev guard (1.2.90, CLAUDE.md rule 5): no heavy job on the owner's PC while a game runs.

    .venv/Scripts/python scripts/game_guard.py            exit 0: no game, 3: a game runs (prints which)
    .venv/Scripts/python scripts/game_guard.py --wait     waits (one check every 30 s) until no game runs
    .venv/Scripts/python scripts/game_guard.py --wait --max-wait 1800

Run it BEFORE any heavy step (the test suite, renders, a model, the golden path). The games are every
game ClipShift knows (governor.DEFAULT_GAMES: League of Legends, Delta Force, CS2, VALORANT, ...)
plus the owner's own list from Settings (perf_games in the real settings folder). A lobby / launcher is
not a game; a League of Legends window whose match is over (the end-of-game screen, nearly idle) is not
either (game/matchend.py, measured over a few seconds here).

"Run during the game" (the owner says "maç sırasında çalıştır" in that session): set
SHARKYCLIPS_RUN_DURING_GAME=1; the guard then only warns.

Used by: conftest.py (a test run of more than GUARD_MIN_TESTS tests stops before it starts),
scripts/quick-check.py, backend/tests/e2e/golden_path.py and swipe_check.py. CI never runs games: the
guard is skipped there (CI=true).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARD_MIN_TESTS = 150  # a few targeted tests stay allowed during a match (light work)
SAMPLE_S = 3.0  # a lingering LoL process is measured this long


def _real_home() -> Path:
    """The owner's real settings folder (tests point SHARKYCLIPS_HOME at a throwaway one)."""
    v = os.environ.get("SHARKYCLIPS_REAL_HOME")
    return Path(v) if v else Path.home() / ".sharkyclips"


def game_patterns(home: Path | None = None) -> list[str]:
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    from sharkyclips import governor

    pats = list(governor.DEFAULT_GAMES)
    try:
        cfg = json.loads(((home or _real_home()) / "config.json").read_text(encoding="utf-8"))
        pats += [str(x).lower() for x in cfg.get("perf_games") or [] if isinstance(x, str)]
    except (OSError, ValueError, AttributeError):
        pass
    return list(dict.fromkeys(pats))


def running_games(home: Path | None = None, sample_s: float = SAMPLE_S, procs=None) -> list[str]:
    """Names of the games whose match runs now (empty: the PC is free for heavy work)."""
    import psutil

    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    from sharkyclips import governor
    from sharkyclips.game import matchend

    pats = game_patterns(home)
    found: dict[int, str] = {}
    for p in procs if procs is not None else psutil.process_iter(["name"]):
        n = (p.info.get("name") or "").lower()
        n = n[:-4] if n.endswith(".exe") else n
        if n and governor.is_game(n, pats):
            found[p.pid] = n
    if not found:
        return []
    lingering = [pid for pid, n in found.items() if n in matchend.LINGERING]
    idle: set[int] = set()
    if lingering:  # the end-of-game screen: measure each one's CPU over a few seconds
        t0 = time.monotonic()
        for pid in lingering:
            matchend.idle(pid, now=t0, window=sample_s)
        time.sleep(sample_s)
        for pid in lingering:
            if matchend.idle(pid, now=t0 + sample_s, window=sample_s * 0.99):
                idle.add(pid)
    return sorted({n for pid, n in found.items() if pid not in idle})


def skip_guard() -> bool:
    return os.environ.get("CI", "").lower() == "true" or os.environ.get("SHARKYCLIPS_NO_GAME_GUARD") == "1"


def check(what: str = "heavy work", wait: bool = False, max_wait: float = 1800.0) -> int:
    """0 = go; 3 = a game runs (or still ran after max_wait). Prints one line either way."""
    if skip_guard():
        return 0
    t0 = time.monotonic()
    while True:
        games = running_games()
        if not games:
            return 0
        if os.environ.get("SHARKYCLIPS_RUN_DURING_GAME") == "1":
            print(f"[game guard] {', '.join(games)} running: {what} goes on (run during the game is ON)", flush=True)
            return 0
        if not wait or time.monotonic() - t0 >= max_wait:
            print(f"[game guard] {', '.join(games)} running: {what} NOT started (CLAUDE.md rule 5). "
                  "Wait with --wait, or SHARKYCLIPS_RUN_DURING_GAME=1 when the owner said so.", flush=True)
            return 3
        print(f"[game guard] {', '.join(games)} running: waiting before {what} ...", flush=True)
        time.sleep(30)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wait", action="store_true", help="wait until no game runs")
    ap.add_argument("--max-wait", type=float, default=1800.0, help="give up after this many seconds (default 1800)")
    ap.add_argument("--what", default="heavy work")
    a = ap.parse_args()
    rc = check(a.what, a.wait, a.max_wait)
    if rc == 0:
        print("[game guard] no game running", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
