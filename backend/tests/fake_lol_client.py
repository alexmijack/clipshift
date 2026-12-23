"""A fake League of Legends Live Client Data API (1.2.89 tests): HTTPS with a self-signed certificate
on 127.0.0.1 and a random port, the real endpoints and JSON shapes, a scripted match whose clock the
test moves (FakeGame.time). Failure switches: spectator (no active player), hang (accepts but never
answers in time), stop() (the game process' server goes away mid-match).

Endpoints (as the game serves them):
    GET /liveclientdata/gamestats            {"gameMode","gameTime","mapName","mapNumber","mapTerrain"}
    GET /liveclientdata/activeplayername     "Name#TAG"  (spectator: 404 RESOURCE_NOT_FOUND)
    GET /liveclientdata/playerlist           [{"riotId", "isDead", "respawnTimer", ...}]
    GET /liveclientdata/allgamedata          {"activePlayer","allPlayers","events":{"Events"},"gameData"}
    GET /liveclientdata/eventdata[?eventID=N] {"Events": [...]} (only events up to the game clock)
"""

from __future__ import annotations

import json
import os
import shutil
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ME = "Sharky#EUW"
ME_NAME = "Sharky"
CHAMPION = "Viktor"
RESPAWN_S = 22.0  # how long the player is out after a death


def openssl() -> str | None:
    found = shutil.which("openssl")
    if found:
        return found
    for p in (r"C:\Program Files\Git\usr\bin\openssl.exe", r"C:\Program Files\Git\mingw64\bin\openssl.exe"):
        if os.path.isfile(p):
            return p
    return None


def make_cert(folder: Path) -> tuple[Path, Path]:
    """A throwaway self-signed certificate for 127.0.0.1 (made per test session, never committed)."""
    key, crt = folder / "fake-lol.key", folder / "fake-lol.crt"
    exe = openssl()
    if exe is None:
        raise RuntimeError("openssl not found")
    subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt),
                    "-days", "2", "-subj", "/CN=127.0.0.1"], check=True, capture_output=True, timeout=60)
    return key, crt


def match_events(end_result: str = "Win") -> list[dict]:
    """A real-format match: first blood, kills, a double -> penta chain, dragon steal, baron, ace, game end."""
    ev: list[dict] = []

    def add(name: str, t: float, **kw) -> None:
        ev.append({"EventID": len(ev), "EventName": name, "EventTime": t, **kw})

    add("GameStart", 0.05)
    add("MinionsSpawning", 65.0)
    add("ChampionKill", 190.0, KillerName=ME_NAME, VictimName="Enemy1", Assisters=[])
    add("FirstBlood", 190.0, Recipient=ME_NAME)
    add("ChampionKill", 420.0, KillerName="Enemy2", VictimName=ME_NAME, Assisters=["Enemy3"])
    add("ChampionKill", 600.0, KillerName=ME_NAME, VictimName="Enemy2", Assisters=["Ally1"])
    add("ChampionKill", 604.0, KillerName=ME_NAME, VictimName="Enemy3", Assisters=[])
    add("Multikill", 604.0, KillerName=ME_NAME, KillStreak=2)
    add("DragonKill", 800.0, DragonType="Fire", Stolen="True", KillerName=ME_NAME, Assisters=[])
    add("ChampionKill", 900.0, KillerName="Ally1", VictimName="Enemy4", Assisters=[ME_NAME])
    add("TurretKilled", 950.0, TurretKilled="Turret_T2_R_03_A", KillerName="Minion_T1L0S0N0001", Assisters=[])
    for i, t in enumerate((1200.0, 1203.0, 1206.0, 1209.0, 1212.0)):
        add("ChampionKill", t, KillerName=ME_NAME, VictimName=f"Enemy{i + 1}", Assisters=["Ally1"])
        if i:
            add("Multikill", t, KillerName=ME_NAME, KillStreak=i + 1)
    add("Ace", 1212.0, Acer=ME_NAME, AcingTeam="ORDER")
    add("BaronKill", 1300.0, Stolen="False", KillerName="Ally1", Assisters=[ME_NAME])
    add("ChampionKill", 1350.0, KillerName="Ally2", VictimName="Enemy5", Assisters=[])  # not mine
    add("GameEnd", 1500.0, Result=end_result)
    return ev


class FakeGame:
    def __init__(self, events: list[dict] | None = None, mode: str = "CLASSIC", spectator: bool = False):
        self.events = events if events is not None else match_events()
        self.mode = mode
        self.spectator = spectator
        self.time = 0.0  # the game clock, moved by the test
        self.hang = 0.0  # seconds every answer waits (an API that doesn't answer in time)
        self.requests: list[str] = []
        self.dead = False  # stopped: open keep-alive connections are dropped too (a crashed game)
        self.server: ThreadingHTTPServer | None = None
        self.port = 0

    # ---------------------------------------------------------------- data
    def players(self) -> list[dict]:
        def p(name, champ, team):
            return {"championName": champ, "summonerName": name, "riotId": f"{name}#EUW", "riotIdGameName": name,
                    "team": team, "level": 12, "isBot": False, "scores": {"kills": 0, "deaths": 0, "assists": 0}}
        me = p(ME_NAME, CHAMPION, "ORDER")
        died = max((e["EventTime"] for e in self.events if e["EventName"] == "ChampionKill"
                    and e["VictimName"] == ME_NAME and e["EventTime"] <= self.time), default=None)
        back = None if died is None else died + RESPAWN_S - self.time
        me["isDead"], me["respawnTimer"] = back is not None and back > 0, max(0.0, back or 0.0)
        return [me, p("Ally1", "Leona", "ORDER"), p("Ally2", "Jinx", "ORDER"),
                *[p(f"Enemy{i}", "Yasuo", "CHAOS") for i in range(1, 6)]]

    def shown(self, from_id: int = 0) -> list[dict]:
        return [e for e in self.events if e["EventTime"] <= self.time and e["EventID"] >= from_id]

    def answer(self, path: str) -> tuple[int, object]:
        u = urlparse(path)
        self.requests.append(u.path)
        if u.path == "/liveclientdata/gamestats":
            return 200, {"gameMode": self.mode, "gameTime": self.time, "mapName": "Map11", "mapNumber": 11,
                         "mapTerrain": "Default"}
        if u.path == "/liveclientdata/activeplayername":
            if self.spectator:
                return 404, {"errorCode": "RESOURCE_NOT_FOUND", "httpStatus": 404, "message": "spectator mode"}
            return 200, ME
        if u.path == "/liveclientdata/eventdata":
            q = parse_qs(u.query)
            n = int((q.get("eventID") or ["0"])[0])
            return 200, {"Events": self.shown(n)}
        if u.path == "/liveclientdata/playerlist":
            return 200, self.players()
        if u.path == "/liveclientdata/allgamedata":
            return 200, {"activePlayer": {} if self.spectator else {"summonerName": ME, "riotId": ME, "level": 12},
                         "allPlayers": self.players(), "events": {"Events": self.shown()},
                         "gameData": {"gameMode": self.mode, "gameTime": self.time, "mapName": "Map11",
                                      "mapNumber": 11, "mapTerrain": "Default"}}
        return 404, {"errorCode": "RESOURCE_NOT_FOUND", "httpStatus": 404}

    # ---------------------------------------------------------------- server
    def start(self, cert: tuple[Path, Path]) -> int:
        game = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"  # keep-alive, like the game

            def log_message(self, *a):
                pass

            def do_GET(self):  # noqa: N802
                if game.dead:
                    self.close_connection = True
                    return
                if game.hang:
                    time.sleep(game.hang)
                st, body = game.answer(self.path)
                raw = json.dumps(body).encode()
                self.send_response(st)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cert[1]), str(cert[0]))
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        self.server = srv
        self.port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self.port

    def stop(self) -> None:
        self.dead = True
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
