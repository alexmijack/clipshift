"""Issue #30: the tray menu follows a performance mode changed in the web UI."""

from __future__ import annotations

import threading

from sharkyclips import tray


class _FakeMode:
    def __init__(self, values):
        self.values = list(values)
        self.value = self.values[0]

    def get(self):
        if len(self.values) > 1:
            self.values.pop(0)
        self.value = self.values[0]
        return self.value


class _FakeIcon:
    def __init__(self, stop: threading.Event, after: int):
        self.updates = 0
        self.stop, self.after = stop, after

    def update_menu(self):
        self.updates += 1
        if self.updates >= self.after:
            self.stop.set()


def test_menu_is_redrawn_when_the_mode_changes_elsewhere():
    stop = threading.Event()
    icon = _FakeIcon(stop, after=2)
    mode = _FakeMode(["silent", "silent", "turbo", "turbo", "balanced"])
    t = threading.Thread(target=tray.mode_sync_loop, args=(mode, icon, stop, 0.01), daemon=True)
    t.start()
    t.join(5)
    assert icon.updates == 2  # silent -> turbo, turbo -> balanced; no redraw while it stays the same


def test_a_failing_redraw_never_stops_the_loop():
    stop = threading.Event()

    class Broken:
        calls = 0

        def update_menu(self):
            Broken.calls += 1
            if Broken.calls >= 2:
                stop.set()
            raise RuntimeError("not shown yet")

    mode = _FakeMode(["silent", "turbo", "silent", "turbo"])
    t = threading.Thread(target=tray.mode_sync_loop, args=(mode, Broken(), stop, 0.01), daemon=True)
    t.start()
    t.join(5)
    assert Broken.calls >= 2
