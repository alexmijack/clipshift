"""Ports for test servers (1.2.95, from test_update_restart's full-suite flake fix).

bind(port 0) hands out an EPHEMERAL port: the same pool every outgoing connection takes its local port
from. A server that binds a few seconds later (a subprocess, a uvicorn thread) can find "its" port
already taken by another test's client, or in TIME_WAIT: it then quits at once and the test waits for
an answer that never comes. So test servers take a port from 20000-29999 (below every OS's ephemeral
range: Windows / macOS 49152+, Linux 32768+), keep their output in a file, and a test fails fast with
that output when its server exits early.
"""

from __future__ import annotations

import random
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

LOW, HIGH = 20000, 30000


def free_port() -> int:
    """A port that is free right now, outside the ephemeral range."""
    rng = random.Random()
    for _ in range(200):
        port = rng.randrange(LOW, HIGH)
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError(f"no free port in {LOW}-{HIGH - 1}")


def listening_socket(backlog: int = 5) -> tuple[socket.socket, int]:
    """A socket already listening on such a port (for fake servers inside the test process)."""
    rng = random.Random()
    for _ in range(200):
        port = rng.randrange(LOW, HIGH)
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            s.close()
            continue
        s.listen(backlog)
        return s, port
    raise RuntimeError(f"no free port in {LOW}-{HIGH - 1}")


def _tail(log: Path | None) -> str:
    if log is None or not log.exists():
        return ""
    return log.read_text(encoding="utf-8", errors="replace")[-2000:]


def check_alive(port: int, proc: subprocess.Popen | None = None, thread: threading.Thread | None = None,
                log: Path | None = None) -> None:
    """Fails the test at once (with the server's own output) when its process / thread has ended."""
    if proc is not None and proc.poll() is not None:
        pytest.fail(f"the test server exited with code {proc.returncode} on port {port}:\n{_tail(log)}")
    if thread is not None and not thread.is_alive():
        pytest.fail(f"the test server thread ended on port {port}:\n{_tail(log)}")


def wait_until(port: int, ready, limit: float = 30.0, proc: subprocess.Popen | None = None,
               thread: threading.Thread | None = None, log: Path | None = None, every: float = 0.05):
    """Polls ready() until it returns something truthy; fails fast when the server ended early."""
    end = time.time() + limit
    while time.time() < end:
        got = ready()
        if got:
            return got
        check_alive(port, proc, thread, log)
        time.sleep(every)
    return None
