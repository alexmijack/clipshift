"""League of Legends match recorder (1.2.89): the game's own Live Client Data API, read in the
background while a match runs, so clips and titles can say exactly what happened.

While "League of Legends.exe" (the match process; LeagueClient.exe is the lobby and is ignored)
runs, ClipShift asks the game's local API about once a second:

    /liveclientdata/eventdata?eventID=N   new events (kills, multikills, ace, dragon, baron, ...)
    /liveclientdata/gamestats             the game clock (game time -> real time)
    /liveclientdata/activeplayername      who is playing on this PC (once)
    /liveclientdata/playerlist            your respawn timer, once after each of your deaths (1.2.109)
    /liveclientdata/allgamedata           champion, team, game mode (at the start and at the end)

Only 127.0.0.1, only what the game itself shows the player, nothing is ever sent anywhere (Riot's
rules: no information that gives an advantage). The port is 2999 by default; when that doesn't
answer, the ports the match process listens on are tried. The certificate is self-signed.

When the match ends (GameEnd event, the game closes or crashes, the API goes silent) the events go
into one JSON file in <settings>/lol_matches/ (the matcher reads it). 1.2.101: nothing is ever written
into the recording folder any more; files an older version put next to the recordings are moved into
<settings>/lol_matches/ (adopt_from). Spectator / replay games are not
recorded (there is no active player). A partial file is kept every few seconds, so a ClipShift
crash keeps what it saw (finished on the next start).

Light by design: no GPU, one or two small requests a second while a match runs, a cheap process
check every few seconds otherwise; heavy jobs still stop for the game (governor), this doesn't.

1.2.90: League of Legends keeps "League of Legends.exe" open, nearly idle, on the end-of-game screen.
After GameEnd (or the API going silent) the recorder marks that process as "match over"
(match_state(pid) == "ended"), so the governor and the "a game is running" checks stop counting it
(game/matchend.py), and it only looks again every ENDED_S seconds: one request to see whether a NEW
match started in the same process (its game clock starts again).
Every step is logged as one line ("LoL match data: ..."), and status() / <settings>/lol_matches/
recorder.json say what happened last (the next real match can be checked afterwards).
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import ssl
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .. import config
from ..project import read_json, write_json_atomic

GAME_EXE = "league of legends.exe"  # the match process (not LeagueClient.exe)
DEFAULT_PORT = 2999
POLL_S = 1.0  # one event request a second while a match runs
IDLE_S = 4.0  # how often the process list is checked while no match runs
ENDED_S = 30.0  # after the match ended, the lingering match process is checked this rarely
CLOCK_EVERY_S = 10.0  # the game clock is re-read this often after the first samples
LOST_S = 25.0  # the API silent this long = the match is over (crash, closed)
SPECTATOR_TRIES = 8  # activeplayername failing this often while the game answers = spectator / replay
PARTIAL_EVERY_S = 10.0
FILE_VERSION = 1
EVENT_NAMES = {"GameStart", "GameEnd", "MinionsSpawning", "FirstBrick", "FirstBlood", "TurretKilled",
               "InhibKilled", "InhibRespawningSoon", "InhibRespawned", "DragonKill", "HeraldKill",
               "BaronKill", "HordeKill", "AtakhanKill", "ChampionKill", "Multikill", "Ace"}

_ended: dict[int, dict] = {}  # match process pid -> {"reason", "at", "game_time"}: its match is over
_live: set[int] = set()  # match process pids being recorded right now
_state_lock = threading.Lock()


def match_state(pid: int) -> str | None:
    """"live" (a match is being recorded in this process), "ended" (its match is over: the process
    only shows the end-of-game screen) or None (unknown: the recorder hasn't seen it)."""
    with _state_lock:
        if pid in _live:
            return "live"
        if pid in _ended:
            return "ended"
    return None


def _mark(pid: int | None, state: str | None, **info) -> None:
    if pid is None:
        return
    with _state_lock:
        _live.discard(pid)
        _ended.pop(pid, None)
        if state == "live":
            _live.add(pid)
        elif state == "ended":
            _ended[pid] = {**info, "at": time.time()}
            for k in list(_ended)[:-16]:  # old processes
                _ended.pop(k, None)


_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE  # the game's own self-signed certificate, 127.0.0.1 only


def matches_dir() -> Path:
    return config.config_dir() / "lol_matches"


def _log(text: str) -> None:
    try:
        from ..ui import console

        console.print(f"LoL match data: {text}", markup=False)
    except Exception:  # noqa: BLE001 - logging never breaks the recorder
        pass


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


# ===================================================================== process + port


class ProcessWatch:
    """Finds the match process cheaply: only processes started since the last look get their name
    read (the full list of pids costs about a millisecond)."""

    def __init__(self, exe: str | None = None):
        # SHARKYCLIPS_LOL_GAME_EXE: end-to-end checks only (1.2.98 tray check: a fake game process)
        self.exe = (exe or os.environ.get("SHARKYCLIPS_LOL_GAME_EXE") or GAME_EXE).lower()
        self.known: set[int] = set()
        self.pid: int | None = None

    def find(self) -> int | None:
        import psutil

        if self.pid is not None:
            try:
                p = psutil.Process(self.pid)
                if p.is_running() and p.name().lower() == self.exe:
                    return self.pid
            except (psutil.Error, OSError):
                pass
            self.pid = None
        try:
            pids = set(psutil.pids())
        except Exception:  # noqa: BLE001
            return None
        new = pids - self.known
        self.known = pids
        for pid in new:
            try:
                if psutil.Process(pid).name().lower() == self.exe:
                    self.pid = pid
                    return pid
            except (psutil.Error, OSError):
                continue
        return None


def listen_ports(pid: int | None) -> list[int]:
    """TCP ports the process listens on (local addresses only)."""
    if pid is None:
        return []
    try:
        import psutil

        p = psutil.Process(pid)
        conns = p.net_connections(kind="tcp") if hasattr(p, "net_connections") else p.connections(kind="tcp")
    except Exception:  # noqa: BLE001 - no access / gone
        return []
    out = set()
    for c in conns:
        # Some psutil / Windows builds report a listening socket as CONN_NONE instead of LISTEN;
        # such a socket has no remote address, so it is still a candidate to probe (the probe itself
        # decides whether anything answers).
        listening = c.status == "LISTEN" or (c.status == "NONE" and not c.raddr)
        if listening and c.laddr and c.laddr.ip in ("127.0.0.1", "0.0.0.0", "::1", "::"):
            out.add(int(c.laddr.port))
    return sorted(out)


def default_port() -> int | None:
    """2999 (Riot's documented port); tests set SHARKYCLIPS_LOL_DEFAULT_PORT=0 so a real game on the
    dev PC is never read by a test."""
    v = os.environ.get("SHARKYCLIPS_LOL_DEFAULT_PORT")
    if v is None:
        return DEFAULT_PORT
    try:
        n = int(v)
    except ValueError:
        return DEFAULT_PORT
    return n or None


class Client:
    """One keep-alive HTTPS connection to 127.0.0.1:<port> (no TLS handshake every second)."""

    def __init__(self, port: int, timeout: float = 1.0):
        self.port = port
        self.timeout = timeout
        self.conn: http.client.HTTPSConnection | None = None

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:  # noqa: BLE001
                pass
            self.conn = None

    def get(self, path: str) -> tuple[int, object]:
        """(HTTP status, parsed JSON or None). Raises OSError when nothing answers."""
        for attempt in (0, 1):
            if self.conn is None:
                self.conn = http.client.HTTPSConnection("127.0.0.1", self.port, timeout=self.timeout, context=_ctx)
            try:
                self.conn.request("GET", path, headers={"Accept": "application/json"})
                r = self.conn.getresponse()
                body = r.read()
            except (OSError, http.client.HTTPException) as exc:
                self.close()
                if attempt:
                    raise OSError(str(exc)) from exc
                continue
            try:
                data = json.loads(body.decode("utf-8", "replace")) if body else None
            except ValueError:
                data = None
            return r.status, data
        raise OSError("no answer")


def probe(port: int, timeout: float = 0.5) -> bool:
    """Does a Live Client Data API answer on this port?"""
    c = Client(port, timeout)
    try:
        st, data = c.get("/liveclientdata/gamestats")
        return st == 200 and isinstance(data, dict) and "gameTime" in data
    except OSError:
        return False
    finally:
        c.close()


def find_port(pid: int | None, first: int | None = None) -> int | None:
    tried = []
    first = default_port() if first is None else (first or None)
    if first:
        tried.append(first)
        if probe(first):
            return first
    for port in listen_ports(pid):
        if port in tried:
            continue
        tried.append(port)
        if probe(port):
            return port
    return None


# ===================================================================== one match


def _names_of(entry: dict) -> set[str]:
    out = set()
    for k in ("summonerName", "riotId", "riotIdGameName"):
        v = str(entry.get(k) or "").strip()
        if v:
            out.add(v.casefold())
            out.add(v.split("#", 1)[0].casefold())
    return out


def _is_player(name, names: set[str]) -> bool:
    n = str(name or "").strip().casefold()
    return bool(n) and (n in names or n.split("#", 1)[0] in names)


class Match:
    """What one match collected (written as the match file)."""

    def __init__(self, port: int, now: float):
        self.port = port
        self.started_seen = now  # when ClipShift first saw it
        self.events: list[dict] = []
        self.last_id = -1
        self.offsets: list[float] = []  # wall time - game time samples
        self.player: str | None = None
        self.player_names: set[str] = set()
        self.champion: str | None = None
        self.team: str | None = None
        self.mode: str | None = None
        self.map: str | None = None
        self.result: str | None = None
        self.spectator = False
        self.ap_fails = 0
        self.obs_start: float | None = None
        self.last_ok = now
        self.last_clock = 0.0
        self.last_partial = 0.0
        self.end_reason: str | None = None
        self.polls = 0
        self.errors = 0
        self.game_time = 0.0  # the latest game clock seen
        # 1.2.93: everyone in the match: name (Riot ID game name) -> {"team", "champion"} (the match
        # timeline tells your team's events from the enemy's)
        self.roster: dict[str, dict] = {}
        # 1.2.109: your deaths with the moment you were back (game time): the long video cuts the wait out
        self.respawns: list[dict] = []
        self.died_at: float | None = None  # a death whose respawn time wasn't read yet

    def game_start(self) -> float | None:
        if not self.offsets:
            return None
        s = sorted(self.offsets)
        return s[len(s) // 2]

    def to_dict(self) -> dict:
        start = self.game_start()
        evs = []
        for e in self.events:
            x = dict(e)
            if start is not None:
                x["wall"] = round(start + float(e.get("EventTime") or 0), 3)
            evs.append(x)
        return {
            "version": FILE_VERSION, "kind": "lol_live_events", "source": "Live Client Data API (127.0.0.1)",
            "player": self.player, "champion": self.champion, "team": self.team, "mode": self.mode,
            "map": self.map, "result": self.result,
            "game_start_wall": round(start, 3) if start is not None else None,
            "game_start_iso": _iso(start) if start is not None else None,
            "clock_samples": len(self.offsets),
            "clock_spread_s": round(max(self.offsets) - min(self.offsets), 3) if len(self.offsets) > 1 else None,
            "obs_record_start": round(self.obs_start, 3) if self.obs_start else None,
            "seen_from": _iso(self.started_seen), "seen_to": _iso(self.last_ok),
            "end_reason": self.end_reason, "events": evs,
            "roster": self.roster, "respawns": self.respawns,
        }


# ===================================================================== the recorder


class Recorder:
    """tick() does one step (the thread calls it in a loop; tests call it directly)."""

    def __init__(self, find_pid: Callable[[], int | None] | None = None,
                 port_first: int | None = None, record_dirs: Callable[[], list[str]] | None = None,
                 out_dir: Callable[[], Path] | None = None, clock: Callable[[], float] = time.time,
                 obs_status: Callable[[], dict | None] | None = None):
        self._pw = ProcessWatch()
        self.find_pid = find_pid or self._pw.find
        self.port_first = port_first
        self.record_dirs = record_dirs or _record_dirs
        self.out_dir = out_dir or matches_dir
        self.clock = clock
        self.obs_status = obs_status if obs_status is not None else _obs_status
        self.match: Match | None = None
        self.client: Client | None = None
        self.pid: int | None = None
        self.state = "idle"  # idle | waiting_api | recording | spectator | ended
        self.last_file: str | None = None
        self.last_note: str | None = None
        self.last_port: int | None = None
        self.port_tries = 0
        self.ended_game_time = 0.0  # the game clock when the last match of this process ended
        self.ended_port: int | None = None
        self.cpu_s = 0.0
        self.ticks = 0
        self.started = clock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._thread is not None:
            return
        self.recover()
        self._thread = threading.Thread(target=self._loop, name="sharkyclips-lol-events", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        with self._lock:
            if self.match is not None:
                self._finish("app_closed")
            _mark(self.pid, None)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                wait = self.tick()
            except Exception as exc:  # noqa: BLE001 - the recorder never stops the app
                self.last_note = f"error: {exc}"[:200]
                wait = IDLE_S
            self._stop.wait(wait)

    # ---------------------------------------------------------------- one step
    def tick(self) -> float:
        """One step; returns how long to wait before the next one."""
        t_cpu = time.thread_time()
        with self._lock:
            try:
                return self._tick()
            finally:
                self.cpu_s += time.thread_time() - t_cpu
                self.ticks += 1

    def _tick(self) -> float:
        now = self.clock()
        pid = self.find_pid()
        if pid is None:
            if self.match is not None:
                self._finish("game_closed")
            if self.state != "idle":
                self.state = "idle"
                self._close_client()
            _mark(self.pid, None)
            self.pid = None
            return IDLE_S
        if pid != self.pid:  # a new match process
            if self.match is not None:
                self._finish("game_closed")
            _mark(self.pid, None)
            self.pid = pid
            self.state = "waiting_api"
            self.port_tries = 0
            self._close_client()
            _log(f"match process found (pid {pid}), looking for the game's local data")
        if self.state == "ended":
            return self._after_end(pid)
        if self.state == "spectator":
            return IDLE_S
        if self.client is None:
            port = find_port(pid, self.port_first)
            self.port_tries += 1
            if port is None:
                if self.port_tries in (1, 15):
                    _log("the game's local data doesn't answer yet (loading screen?)")
                self.last_note = "no_api"
                return IDLE_S if self.port_tries > 30 else 2.0
            self.client = Client(port)
            self.last_port = port
            self.match = Match(port, now)
            self.state = "recording"
            _mark(pid, "live")
            _log(f"reading match events on 127.0.0.1:{port}")
        return self._poll(now)

    def _poll(self, now: float) -> float:
        m, c = self.match, self.client
        assert m is not None and c is not None
        m.polls += 1
        try:
            if not m.player and not m.spectator:
                st, name = c.get("/liveclientdata/activeplayername")
                if st == 200 and isinstance(name, str) and name.strip():
                    m.player = name.strip()
                    m.player_names = {m.player.casefold(), m.player.split("#", 1)[0].casefold()}
                    self._game_info(m, c)
                else:
                    m.ap_fails += 1
                    if m.ap_fails >= SPECTATOR_TRIES:
                        m.spectator = True
            if m.spectator:  # watching someone else's game / a replay: nothing of yours to record
                _log("spectator or replay game: not recorded")
                self.state = "spectator"
                _mark(self.pid, None)
                self.match = None
                self.last_note = "spectator"
                self._close_client()
                return IDLE_S
            if not m.offsets or len(m.offsets) < 5 or now - m.last_clock >= CLOCK_EVERY_S:
                t0 = self.clock()
                st, gs = c.get("/liveclientdata/gamestats")
                t1 = self.clock()
                if st == 200 and isinstance(gs, dict) and gs.get("gameTime") is not None:
                    m.offsets.append((t0 + t1) / 2 - float(gs["gameTime"]))
                    m.game_time = max(m.game_time, float(gs["gameTime"]))
                    m.offsets = m.offsets[-60:]
                    m.mode = gs.get("gameMode") or m.mode
                    m.map = gs.get("mapName") or m.map
                    m.last_clock = now
            st, data = c.get(f"/liveclientdata/eventdata?eventID={m.last_id + 1}")
            if st != 200 or not isinstance(data, dict):
                raise OSError(f"eventdata HTTP {st}")
            for e in data.get("Events") or []:
                if not isinstance(e, dict):
                    continue
                eid = int(e.get("EventID", -1))
                if eid <= m.last_id:
                    continue
                m.last_id = eid
                if e.get("EventName") not in EVENT_NAMES:
                    continue
                m.events.append({**e, "seen": round(now, 3)})
                if e.get("EventName") == "GameEnd":
                    m.result = str(e.get("Result") or "") or None
                if e.get("EventName") == "ChampionKill" and _is_player(e.get("VictimName"), m.player_names):
                    m.died_at = float(e.get("EventTime") or 0)
            if m.died_at is not None and not m.result:
                self._read_respawn(m, c)
            m.last_ok = now
        except OSError as exc:
            m.errors += 1
            if now - m.last_ok >= LOST_S:
                self._ended(m, "api_silent")
                return ENDED_S
            self.last_note = f"api error: {exc}"[:200]
            return POLL_S
        if m.result:
            self._game_info(m, c)
            self._ended(m, "game_end")
            return ENDED_S
        if now - m.last_partial >= PARTIAL_EVERY_S:
            m.last_partial = now
            self._write_partial(m)
        return POLL_S

    def _ended(self, m: Match, reason: str) -> None:
        """The match is over but its process may stay open (the end-of-game screen): from now on it
        doesn't count as a running game, and it is only looked at every ENDED_S seconds."""
        self.ended_game_time, self.ended_port = m.game_time, m.port
        self._finish(reason)
        self.state = "ended"
        _mark(self.pid, "ended", reason=reason, game_time=m.game_time)
        _log(f"match over ({reason}): the game window no longer counts as playing")

    def _after_end(self, pid: int) -> float:
        """One cheap look at the lingering process: does its API show a NEW match (the game clock
        started again)? Then that match is recorded like any other."""
        port = self.ended_port or default_port()
        if port:
            c = Client(port, timeout=0.5)
            try:
                st, gs = c.get("/liveclientdata/gamestats")
            except OSError:
                st, gs = 0, None
            finally:
                c.close()
            if st == 200 and isinstance(gs, dict) and gs.get("gameTime") is not None \
                    and float(gs["gameTime"]) + 5.0 < self.ended_game_time:
                _log("a new match started in the same game process")
                _mark(pid, None)
                self.state = "waiting_api"
                self.port_tries = 0
                return 0.0
        return ENDED_S

    def _read_respawn(self, m: Match, c: Client) -> None:
        """One look at the player list right after a death: how long the wait is (1.2.109)."""
        died, m.died_at = m.died_at, None
        try:
            st, players = c.get("/liveclientdata/playerlist")
            st2, gs = c.get("/liveclientdata/gamestats")
        except OSError:
            return  # (the long video then takes the gray screen or the usual wait of that minute)
        if st != 200 or st2 != 200 or not isinstance(players, list) or not isinstance(gs, dict):
            return
        me = next((p for p in players if isinstance(p, dict) and _names_of(p) & m.player_names), None)
        wait = float((me or {}).get("respawnTimer") or 0)
        if me is not None and me.get("isDead") and 0 < wait < 120 and gs.get("gameTime") is not None:
            m.respawns.append({"death": round(float(died or 0), 2), "respawn": round(float(gs["gameTime"]) + wait, 2)})

    def _game_info(self, m: Match, c: Client) -> None:
        try:
            st, d = c.get("/liveclientdata/allgamedata")
        except OSError:
            return
        if st != 200 or not isinstance(d, dict):
            return
        gd = d.get("gameData") or {}
        m.mode = gd.get("gameMode") or m.mode
        m.map = gd.get("mapName") or m.map
        for p in d.get("allPlayers") or []:
            if not isinstance(p, dict):
                continue
            names = _names_of(p)
            who = str(p.get("riotIdGameName") or p.get("summonerName") or p.get("riotId") or "").split("#", 1)[0].strip()
            if who and (who in m.roster or len(m.roster) < 20):
                m.roster[who] = {"team": str(p.get("team") or "").upper() or None, "champion": p.get("championName") or None}
            if names & m.player_names:
                m.champion = p.get("championName") or m.champion
                m.team = p.get("team") or m.team
                m.player_names |= names
        if m.obs_start is None:
            try:
                rs = self.obs_status()
            except Exception:  # noqa: BLE001
                rs = None
            if rs and rs.get("active") and rs.get("ms"):
                m.obs_start = self.clock() - float(rs["ms"]) / 1000.0

    # ---------------------------------------------------------------- files
    def _partial_path(self) -> Path:
        return self.out_dir() / "in_progress.json"

    def _write_partial(self, m: Match) -> None:
        try:
            d = m.to_dict()
            d["player_names"] = sorted(m.player_names)
            write_json_atomic(self._partial_path(), d)
        except OSError:
            pass

    def _finish(self, reason: str) -> None:
        m = self.match
        self.match = None
        self._close_client()
        if m is None:
            return
        m.end_reason = reason
        game_events = [e for e in m.events if e.get("EventName") not in ("GameStart", "MinionsSpawning")]
        if not game_events and not m.result:
            _log(f"match ended ({reason}) without events: no file written")
            self.last_note = f"no_events:{reason}"
            self._partial_path().unlink(missing_ok=True)
            return
        d = m.to_dict()
        d["player_names"] = sorted(m.player_names)
        self.last_file = write_match(d, self.out_dir())
        self._partial_path().unlink(missing_ok=True)
        self.last_note = f"saved:{reason}"
        _log(f"saved {len(m.events)} events ({m.champion or '?'}, {m.mode or '?'}, "
             f"{m.result or reason}) -> {self.last_file}")
        self._save_status()

    def _close_client(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None

    def recover(self) -> None:
        """A match file left half-written by a crash / restart becomes a real file now."""
        p = self._partial_path()
        try:
            if not p.is_file():
                return
            d = read_json(p)
            if d.get("events"):
                d["end_reason"] = "interrupted"
                self.last_file = write_match(d, self.out_dir())
                _log(f"finished an interrupted match file -> {self.last_file}")
            p.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass

    # ---------------------------------------------------------------- status
    def status(self) -> dict:
        with self._lock:
            up = max(1e-6, self.clock() - self.started)
            m = self.match
            return {"state": self.state, "pid": self.pid, "port": self.last_port, "note": self.last_note,
                    "last_file": self.last_file, "recording": bool(m),
                    "events": len(m.events) if m else 0, "champion": m.champion if m else None,
                    "mode": m.mode if m else None, "match_over": self.state == "ended",
                    "cpu_percent": round(100.0 * self.cpu_s / up, 4), "ticks": self.ticks,
                    "running": self._thread is not None}

    def _save_status(self) -> None:
        try:
            write_json_atomic(self.out_dir() / "recorder.json",
                              {**self.status(), "at": _iso(self.clock())})
        except OSError:
            pass


def _record_dirs() -> list[str]:
    try:
        from .. import watch

        return watch.folders()
    except Exception:  # noqa: BLE001
        return []


def _obs_status() -> dict | None:
    try:
        from .. import obs

        return obs.record_status(timeout=0.8)
    except Exception:  # noqa: BLE001
        return None


def file_name(d: dict) -> str:
    ts = d.get("game_start_wall") or time.time()
    stamp = datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d_%H-%M-%S")
    return f"lol-match_{stamp}.events.json"


def write_match(d: dict, out: Path, record_dirs: list[str] | None = None) -> str:
    """The match file into <settings>/lol_matches. 1.2.101: never next to the recordings (the owner
    saw them between the videos); `record_dirs` is ignored, kept for old callers."""
    name = file_name(d)
    out.mkdir(parents=True, exist_ok=True)
    main = out / name
    write_json_atomic(main, d)
    return str(main)


def _is_match_file(p: Path) -> bool:
    try:
        if not p.is_file() or p.stat().st_size > 20 * 1024 * 1024:
            return False
        return read_json(p).get("kind") == "lol_live_events"
    except (OSError, ValueError, AttributeError):
        return False


def adopt_from(folders: list[Path | str], out: Path | None = None) -> list[str]:
    """1.2.101: match files an older ClipShift wrote next to the recordings move into
    <settings>/lol_matches (only our own files: name pattern + kind "lol_live_events"). A file that
    is already there with the same name is the same match: the newer / longer copy wins. Returns the
    names moved. Never raises."""
    out = out or matches_dir()
    moved: list[str] = []
    for folder in folders:
        try:
            f = Path(folder)
            if not f.is_dir() or f.resolve() == out.resolve():
                continue
            files = sorted(f.glob("lol-match_*.events.json"))
        except OSError:
            continue
        for p in files:
            if not _is_match_file(p):
                continue
            try:
                out.mkdir(parents=True, exist_ok=True)
                dest = out / p.name
                if dest.is_file() and dest.stat().st_size > p.stat().st_size:
                    spare = out / "older_copies"  # a shorter copy of the same match: kept, never deleted
                    spare.mkdir(exist_ok=True)
                    shutil.move(str(p), str(spare / p.name))
                else:
                    shutil.move(str(p), str(dest))
                moved.append(p.name)
            except OSError:
                continue
    if moved:
        _log(f"moved {len(moved)} match file(s) out of the recording folder into {out}")
    return moved


def _old_folders() -> list[Path]:
    """Where older versions may have written match files: the recording folders and the folders of
    the recordings imported as projects."""
    out: list[Path] = [Path(x) for x in _record_dirs()]
    try:
        from ..project import list_projects

        for pr in list_projects():
            try:
                src = (pr.load_meta().get("source") or {})
                if src.get("type") == "file" and src.get("value"):
                    out.append(Path(str(src["value"])).parent)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    seen, uniq = set(), []
    for f in out:
        k = str(f).lower()
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return uniq


def adopt_old_files() -> list[str]:
    try:
        return adopt_from(_old_folders())
    except Exception:  # noqa: BLE001
        return []


def list_matches(extra_dirs: list[Path] | None = None) -> list[tuple[Path, dict]]:
    """Every match file ClipShift knows (settings folder + extra ClipShift folders such as a
    project's own match_data), newest first, each once."""
    seen: dict[str, tuple[Path, dict]] = {}
    for folder in [matches_dir(), *(extra_dirs or [])]:
        try:
            files = sorted(Path(folder).glob("lol-match_*.events.json"))
        except OSError:
            continue
        for p in files:
            if p.name in seen:
                continue
            try:
                d = read_json(p)
            except (OSError, ValueError):
                continue
            if d.get("kind") == "lol_live_events":
                seen[p.name] = (p, d)
    return sorted(seen.values(), key=lambda x: -float(x[1].get("game_start_wall") or 0))


# ===================================================================== the app's one recorder

_recorder: Recorder | None = None


def install() -> Recorder | None:
    """Started with the web server (not in tests: SHARKYCLIPS_LIVE_LOOP=0 / SHARKYCLIPS_LOL_EVENTS=0)."""
    global _recorder
    if os.environ.get("SHARKYCLIPS_LIVE_LOOP") == "0" or os.environ.get("SHARKYCLIPS_LOL_EVENTS") == "0":
        return None
    if config.get("lol_events_enabled") is False:
        return None
    if _recorder is None:
        threading.Thread(target=adopt_old_files, name="lol-adopt", daemon=True).start()
        _recorder = Recorder()
        _recorder.start()
        _log("recorder on (waits for a League of Legends match)")
    return _recorder


def get() -> Recorder | None:
    return _recorder


def status() -> dict:
    r = _recorder
    base = r.status() if r is not None else {"state": "off", "running": False}
    files = list_matches()
    base["matches"] = [{"file": p.name, "champion": d.get("champion"), "mode": d.get("mode"),
                        "result": d.get("result"), "events": len(d.get("events") or []),
                        "start": d.get("game_start_iso"), "end_reason": d.get("end_reason")}
                       for p, d in files[:5]]
    return base
