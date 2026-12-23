"""A fake League of Legends match process for the tray check (1.2.98): run it under a copied Python named
like a game exe (tray_check.py does), so ClipShift' recorder finds "the game" by its process name and
its Live Client Data API on this process' port.

    fakeleague.exe fake_lol_game.py <folder>   -> writes <folder>/port, plays a match at 20x speed,
                                                 ends when <folder>/stop appears (or after 10 minutes)
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from fake_lol_client import FakeGame, make_cert  # noqa: E402


def main() -> int:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    g = FakeGame()
    port = g.start(make_cert(folder))
    (folder / "port").write_text(str(port), encoding="utf-8")
    t0 = time.time()
    while time.time() - t0 < 600 and not (folder / "stop").exists():
        g.time = (time.time() - t0) * 20.0  # the match clock: 20x
        time.sleep(0.1)
    g.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
