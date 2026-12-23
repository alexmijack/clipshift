"""When is a match really over? (1.2.90)

League of Legends leaves "League of Legends.exe" open after the match, nearly idle, on the end-of-game
screen, until you go back to the lobby. Everything that waits for a game (the governor's pause, the
channel downloads' "a game is running" wait, the dev guard) asked only "does the process exist?", so
clip work stayed paused long after the match had ended.

over(pid, name) says True for a match process whose match has ended:
  * the LoL recorder saw the GameEnd event, or the game's local API went silent (game/lolive.py), or
  * the process sits idle: under IDLE_CPU % of one core for IDLE_WINDOW_S seconds (the fallback when
    the recorder is off or hasn't seen this match).
Only games that are known to linger after a match are checked (LINGERING); every other listed game
counts as playing for as long as its process runs, like before.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

LINGERING = {"league of legends"}  # match processes that stay open on the end-of-game screen
IDLE_CPU = 3.0  # % of one core: below this the process only shows a still screen
IDLE_WINDOW_S = 20.0  # measured over this long before it counts as idle

_lock = threading.Lock()
_cpu: dict[int, dict] = {}  # pid -> {"t", "cpu", "idle"}


def _name(name: str | None) -> str:
    n = (name or "").lower()
    return n[:-4] if n.endswith(".exe") else n


def _cpu_seconds(pid: int) -> float | None:
    try:
        import psutil

        t = psutil.Process(pid).cpu_times()
        return float(t.user + t.system)
    except Exception:  # noqa: BLE001 - gone / no access
        return None


def idle(pid: int, now: float | None = None, window: float = IDLE_WINDOW_S,
         cpu_seconds: Callable[[int], float | None] | None = None) -> bool | None:
    """True when the process used under IDLE_CPU % of one core over the last full window, False
    when it was busier, None before one window was measured (= unknown, still counts as playing)."""
    now = time.monotonic() if now is None else now
    cpu = (cpu_seconds or _cpu_seconds)(pid)
    with _lock:
        if cpu is None:
            _cpu.pop(pid, None)
            return None
        st = _cpu.get(pid)
        if st is None or cpu < st["cpu"]:
            _cpu[pid] = {"t": now, "cpu": cpu, "idle": None}
            return None
        span = now - st["t"]
        if span >= window:
            st["idle"] = 100.0 * (cpu - st["cpu"]) / span < IDLE_CPU
            st["t"], st["cpu"] = now, cpu
        if len(_cpu) > 64:  # pids of long-gone processes
            for k in list(_cpu)[:-32]:
                _cpu.pop(k, None)
        return st["idle"]


def over(pid: int | None, name: str | None, now: float | None = None,
         cpu_seconds: Callable[[int], float | None] | None = None) -> bool:
    """The match of this (listed) game process has ended: don't count it as a running game."""
    if pid is None or _name(name) not in LINGERING:
        return False
    try:
        from . import lolive

        st = lolive.match_state(pid)
    except Exception:  # noqa: BLE001
        st = None
    if st == "ended":
        return True
    if st == "live":
        return False
    return idle(pid, now, cpu_seconds=cpu_seconds) is True


def reset() -> None:
    """Tests: forget every measurement."""
    with _lock:
        _cpu.clear()
