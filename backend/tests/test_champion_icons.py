"""1.2.101: the one-time LoL champion icon download is parallel and runs during the HUD scan (it took ~80 s
one by one at the end of the first LoL scan; benchmarks with a fresh settings folder paid it every time)."""

from __future__ import annotations

import io
import json
import threading
import time

from sharkyclips.game import champions


def test_icons_download_in_parallel_once(monkeypatch, tmp_path):
    monkeypatch.setattr(champions, "icon_dir", lambda: tmp_path / "icons")
    data = {f"C{i}": {"name": f"Champ {i}", "image": {"full": f"C{i}.png"}} for i in range(40)}
    live = {"now": 0, "max": 0}
    lock = threading.Lock()

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(url, timeout=20):
        if url.endswith("versions.json"):
            return R(json.dumps(["99.1.1"]).encode())
        if url.endswith("champion.json"):
            return R(json.dumps({"data": data}).encode())
        with lock:
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
        time.sleep(0.05)
        with lock:
            live["now"] -= 1
        return R(b"png")

    monkeypatch.setattr(champions.urllib.request, "urlopen", urlopen)
    t = time.perf_counter()
    d = champions.ensure_icons()
    assert d and len(list(d.glob("*.png"))) == 40 and (d / "champions.json").is_file()
    assert live["max"] > 1 and time.perf_counter() - t < 40 * 0.05  # not one after the other
    calls = []
    monkeypatch.setattr(champions.urllib.request, "urlopen", lambda *a, **k: calls.append(a))
    assert champions.ensure_icons() == d and not calls  # once per install
    champions.prefetch_icons()  # already there: no thread, no request
    assert not calls
