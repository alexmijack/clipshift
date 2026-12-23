"""A game left open in the background that still holds video memory (1.2.102).

After a match, League of Legends (and sometimes other games) can leave its game process running in
the background: no window, nothing to play, but several GB of the graphics card's memory still taken.
ClipShift then has less room for Whisper and the local AI and gets slower. While a video is worked
on, the Easy page shows one calm line ("League of Legends is still open in the background and uses
your graphics card. Closing it makes your clips faster.").

find() lists such processes. A game counts as "stuck" only when ALL of these hold:
  * its process name is a known game (governor.DEFAULT_GAMES + Settings' own list, lobbies /
    launchers never count),
  * it holds at least MIN_MB of dedicated video memory (Windows' per-process GPU counters, the same
    numbers Task Manager shows),
  * it is not being played: no LoL match recorded as live in it (game/lolive.py), and either no
    visible window, or a window whose match is over (game/matchend.py: GameEnd seen / idle).

Never closes anything: it only reports (CLAUDE.md rule 6 is about our own code too: the user's
processes are theirs). The check runs on a background thread, at most every CHECK_EVERY_S seconds,
so the page that asks never waits for it.

Tests: SHARKYCLIPS_STUCK_GAMES=0 turns the check off (conftest), SHARKYCLIPS_STUCK_GAMES_FAKE='[{"name":
"League of Legends", "vram_mb": 5700}]' answers with that list (layout / browser checks).
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Callable, Iterable

MIN_MB = 400  # less than this is not worth a word
CHECK_EVERY_S = 20.0

# Process name (lower case, no .exe) -> the name people know. Others show their process name.
NICE_NAMES = {
    "league of legends": "League of Legends", "deltaforce-win64-shipping": "Delta Force",
    "deltaforceclient-win64-shipping": "Delta Force", "cs2": "Counter-Strike 2",
    "valorant-win64-shipping": "VALORANT", "fortniteclient-win64-shipping": "Fortnite", "r5apex": "Apex Legends",
    "r5apex_dx12": "Apex Legends", "gta5": "GTA V", "gta5_enhanced": "GTA V", "rocketleague": "Rocket League",
    "overwatch": "Overwatch", "dota2": "Dota 2", "eldenring": "Elden Ring", "tslgame": "PUBG",
    "marvel-win64-shipping": "Marvel Rivals", "escapefromtarkov": "Escape from Tarkov", "destiny2": "Destiny 2",
    "rustclient": "Rust", "cyberpunk2077": "Cyberpunk 2077", "robloxplayerbeta": "Roblox",
    "minecraft.windows": "Minecraft", "genshinimpact": "Genshin Impact", "helldivers2": "Helldivers 2",
}

_lock = threading.Lock()
_state: dict = {"at": 0.0, "games": [], "running": False}


def _name(raw: str | None) -> str:
    n = (raw or "").lower()
    return n[:-4] if n.endswith(".exe") else n


def nice_name(proc_name: str) -> str:
    n = _name(proc_name)
    if n in NICE_NAMES:
        return NICE_NAMES[n]
    if n.startswith("deltaforce") or n.startswith("delta force"):
        return "Delta Force"
    return proc_name[:-4] if proc_name.lower().endswith(".exe") else proc_name


def _patterns() -> list[str]:
    from .. import config, governor

    pats = list(governor.DEFAULT_GAMES)
    pats += [str(x).lower() for x in config.get("perf_games") or [] if isinstance(x, str)]
    return list(dict.fromkeys(pats))


def _vram_by_pid() -> dict[int, float]:
    """pid -> dedicated video memory in MB (Windows; empty elsewhere / when the counters are missing)."""
    from .. import sysmon

    c = sysmon.GpuCounters()
    data = c.read() if c.ok else None
    out: dict[int, float] = {}
    for pid, _luid, b in (data or {}).get("memory") or []:
        out[pid] = out.get(pid, 0.0) + float(b) / (1024 * 1024)
    return out


def _visible_window_pids() -> set[int]:
    """Processes that own a visible top-level window (Windows only; elsewhere: empty)."""
    if os.name != "nt":
        return set()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    pids: set[int] = set()
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(int(pid.value))
        return True

    user32.EnumWindows(proto(cb), 0)
    return pids


def _playing(pid: int, name: str, windows: set[int]) -> bool:
    from . import lolive, matchend

    try:
        st = lolive.match_state(pid)
    except Exception:  # noqa: BLE001
        st = None
    if st == "live":
        return True
    if st == "ended":
        return False
    if pid not in windows:
        return False  # no window at all: left behind in the background
    return not matchend.over(pid, name)  # a window: playing, unless its match is over


def find(procs: Iterable | None = None, vram: dict[int, float] | None = None, windows: set[int] | None = None,
         playing: Callable[[int, str, set[int]], bool] | None = None) -> list[dict]:
    """[{"name", "process", "pid", "vram_mb"}] of games that hold video memory and aren't played."""
    from .. import governor

    pats = _patterns()
    found: list[tuple[int, str]] = []
    if procs is None:
        import psutil

        procs = psutil.process_iter(["name"])
    for p in procs:
        raw = (getattr(p, "info", None) or {}).get("name") or ""
        if raw and governor.is_game(_name(raw), pats):
            found.append((p.pid, raw))
    if not found:
        return []
    mem = _vram_by_pid() if vram is None else vram
    big = [(pid, raw) for pid, raw in found if mem.get(pid, 0.0) >= MIN_MB]
    if not big:
        return []
    win = _visible_window_pids() if windows is None else windows
    is_playing = playing or _playing
    out = []
    for pid, raw in big:
        if is_playing(pid, _name(raw), win):
            continue
        out.append({"name": nice_name(raw), "process": raw, "pid": pid, "vram_mb": int(round(mem[pid]))})
    out.sort(key=lambda g: -g["vram_mb"])
    return out


def _fake() -> list[dict] | None:
    raw = os.environ.get("SHARKYCLIPS_STUCK_GAMES_FAKE")
    if not raw:
        return None
    try:
        d = json.loads(raw)
    except ValueError:
        return []
    return [{"name": str(g.get("name") or "?"), "process": str(g.get("process") or g.get("name") or "?"),
             "pid": int(g.get("pid") or 0), "vram_mb": int(g.get("vram_mb") or 0)}
            for g in d if isinstance(g, dict)] if isinstance(d, list) else []


def enabled() -> bool:
    return os.environ.get("SHARKYCLIPS_STUCK_GAMES") != "0"


def current() -> list[dict]:
    """The last result (never waits). A new check starts in the background when the last one is old."""
    fake = _fake()
    if fake is not None:
        return fake
    if not enabled():
        return []
    with _lock:
        stale = time.monotonic() - _state["at"] >= CHECK_EVERY_S
        if stale and not _state["running"]:
            _state["running"] = True
            threading.Thread(target=_run, name="stuck-game-check", daemon=True).start()
        return list(_state["games"])


def _run() -> None:
    try:
        games = find()
    except Exception:  # noqa: BLE001 - a sensor problem never breaks the page
        games = []
    with _lock:
        _state.update(at=time.monotonic(), games=games, running=False)


def reset() -> None:
    """Tests: forget the last result."""
    with _lock:
        _state.update(at=0.0, games=[], running=False)
