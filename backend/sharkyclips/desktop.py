"""ClipShift' own app window (1.2.97).

`cli.py launch` opens the UI in a native window instead of a browser tab:
  * Windows: Microsoft Edge WebView2 (pywebview "edgechromium"); never the old IE engine.
  * macOS: WKWebView (pywebview "cocoa").  Linux: WebKitGTK or Qt, when installed.
When none of them can run, ClipShift opens in the default browser as before and remembers
why (`<settings>/window.json` "reason", shown by the UI via /api/app "window").

The window lives in the supervisor process (`serve` without SHARKYCLIPS_SUPERVISED), next to the
tray icon, so a server restart after an update keeps the window. One window per settings
folder: a second launch finds the running one through window.json (a localhost control port +
a random token) and brings it to the front instead of opening a copy.

Kept outside the window, in the user's default browser: OAuth sign-ins (the server opens them),
every link to another site (target=_blank / window.open / a plain link) and the assisted upload.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

from . import config

APP_ID = "ClipShift.App"  # Windows AppUserModelID: the taskbar groups / names the window by it
STATE_FILE = "window.json"
WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"  # the Evergreen WebView2 Runtime
WEBVIEW2_DOWNLOAD = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
DEFAULT_SIZE = (1440, 900)
MIN_SIZE = (960, 640)
BACKGROUND_POLL_S = 5.0

# 1.2.98: every UI language (test_tray.py checks the keys)
TEXT = {
    "en": {"busy_title": 'ClipShift is still working',
           "busy": '{n} job(s) are still running (a render, an upload or a download).\n\nYes: keep ClipShift running in the background until they are finished. It waits in the notification area and closes by itself.\nNo: close now. The running jobs stop.\nCancel: go back to ClipShift.'},
    "tr": {"busy_title": 'ClipShift hâlâ çalışıyor',
           "busy": "{n} iş hâlâ sürüyor (render, yükleme veya indirme).\n\nEvet: İşler bitene kadar ClipShift arka planda çalışsın. Bildirim alanında bekler ve iş bitince kendiliğinden kapanır.\nHayır: Şimdi kapat. Süren işler durur.\nİptal: ClipShift'e geri dön."},
    "es": {"busy_title": 'ClipShift sigue trabajando',
           "busy": 'Todavía hay {n} tarea(s) en curso (un render, una subida o una descarga).\n\nSí: dejar ClipShift en segundo plano hasta que terminen. Espera en el área de notificación y se cierra solo.\nNo: cerrar ahora. Las tareas en curso se detienen.\nCancelar: volver a ClipShift.'},
    "pt": {"busy_title": 'O ClipShift ainda está trabalhando',
           "busy": 'Ainda há {n} tarefa(s) em andamento (uma renderização, um envio ou um download).\n\nSim: manter o ClipShift em segundo plano até terminarem. Ele espera na área de notificação e fecha sozinho.\nNão: fechar agora. As tarefas em andamento param.\nCancelar: voltar ao ClipShift.'},
    "de": {"busy_title": 'ClipShift arbeitet noch',
           "busy": 'Es laufen noch {n} Aufgabe(n) (ein Rendern, ein Upload oder ein Download).\n\nJa: ClipShift im Hintergrund weiterlaufen lassen, bis sie fertig sind. Es wartet im Infobereich und schließt sich dann selbst.\nNein: Jetzt schließen. Die laufenden Aufgaben werden abgebrochen.\nAbbrechen: Zurück zu ClipShift.'},
    "fr": {"busy_title": 'ClipShift travaille encore',
           "busy": "{n} tâche(s) sont encore en cours (un rendu, un envoi ou un téléchargement).\n\nOui : laisser ClipShift tourner en arrière-plan jusqu'à la fin. Il attend dans la zone de notification et se ferme tout seul.\nNon : fermer maintenant. Les tâches en cours s'arrêtent.\nAnnuler : revenir à ClipShift."},
    "hu": {"busy_title": 'A ClipShift még dolgozik',
           "busy": 'Még {n} feladat fut (renderelés, feltöltés vagy letöltés).\n\nIgen: a ClipShift fusson tovább a háttérben, amíg el nem készülnek. Az értesítési területen vár, és magától bezárul.\nNem: bezárás most. A futó feladatok leállnak.\nMégse: vissza a ClipShifthez.'},
    "ru": {"busy_title": 'ClipShift ещё работает',
           "busy": 'Ещё выполняется задач: {n} (рендер, загрузка или скачивание).\n\nДа: оставить ClipShift работать в фоне, пока они не закончатся. Он ждёт в области уведомлений и закроется сам.\nНет: закрыть сейчас. Выполняемые задачи остановятся.\nОтмена: вернуться в ClipShift.'},
    "ar": {"busy_title": 'ClipShift ما زال يعمل',
           "busy": 'ما زالت {n} مهمة قيد التشغيل (تصيير أو رفع أو تنزيل).\n\nنعم: اترك ClipShift يعمل في الخلفية حتى تنتهي. ينتظر في منطقة الإشعارات ويُغلق تلقائيًا.\nلا: أغلق الآن. تتوقف المهام الجارية.\nإلغاء: العودة إلى ClipShift.'},
    "zh": {"busy_title": 'ClipShift 仍在工作',
           "busy": '还有 {n} 个任务正在运行（渲染、上传或下载）。\n\n是：让 ClipShift 在后台运行直到完成。它会在通知区域等待，完成后自动关闭。\n否：立即关闭。正在运行的任务会停止。\n取消：返回 ClipShift。'},
    "ja": {"busy_title": 'ClipShift はまだ処理中です',
           "busy": 'まだ {n} 件の処理が実行中です（レンダリング、アップロード、ダウンロード）。\n\nはい：終わるまで ClipShift をバックグラウンドで実行します。通知領域で待機し、終わると自動で閉じます。\nいいえ：今すぐ閉じます。実行中の処理は止まります。\nキャンセル：ClipShift に戻ります。'},
    "pl": {"busy_title": 'ClipShift nadal pracuje',
           "busy": 'Nadal trwa zadań: {n} (renderowanie, wysyłanie lub pobieranie).\n\nTak: zostaw ClipShift w tle, aż się skończą. Czeka w obszarze powiadomień i sam się zamknie.\nNie: zamknij teraz. Trwające zadania zostaną przerwane.\nAnuluj: wróć do ClipShift.'},
}


def _t(key: str, **kw: Any) -> str:
    lang = str(config.get("ui_language") or "en")
    return TEXT.get(lang, TEXT["en"])[key].format(**kw)


def _log(msg: str) -> None:
    try:
        folder = config.config_dir() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "window.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def _late_drop_path(name: str | None, wait: float = 1.0) -> str | None:
    """The real path of a dropped file when pywebview's drop event reached Python before
    WebView2's "FilesDropped" message (which carries the paths): wait for it a moment, as the
    page does (1.5 s), else the drop falls back to uploading a copy (1.2.97 window test)."""
    if not name:
        return None
    try:
        import urllib.parse

        from webview.dom import _dnd_state
    except Exception:  # noqa: BLE001
        return None
    end = time.monotonic() + wait
    while True:
        for item in list(_dnd_state.get("paths") or []):
            if urllib.parse.unquote(item[0]) == name:
                try:
                    _dnd_state["paths"].remove(item)
                except ValueError:
                    continue
                return urllib.parse.unquote(item[1])
        if time.monotonic() >= end:
            return None
        time.sleep(0.05)


# ------------------------------------------------------------------ can a window run here?

def webview2_version() -> str | None:
    """Installed WebView2 Runtime version (per-machine or per-user), None when missing."""
    if os.name != "nt":
        return None
    import winreg

    keys = [(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT}"),
            (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT}")]
    for hive, path in keys:
        try:
            with winreg.OpenKey(hive, path) as k:
                pv = str(winreg.QueryValueEx(k, "pv")[0] or "")
        except OSError:
            continue
        if pv and pv != "0.0.0.0":
            return pv
    return None


def check() -> dict:
    """{"ok": bool, "engine": str | None, "reason": str | None}. reason (when not ok): "off"
    (SHARKYCLIPS_WINDOW=0 / Settings), "no_webview2", "no_pywebview", "no_gui_libs"."""
    if os.environ.get("SHARKYCLIPS_WINDOW") == "0" or config.get("window_mode") == "browser":
        return {"ok": False, "engine": None, "reason": "off"}
    try:
        import webview  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - not installed / broken
        _log(f"pywebview unavailable: {type(exc).__name__}: {exc}")
        return {"ok": False, "engine": None, "reason": "no_pywebview"}
    if os.name == "nt":
        if os.environ.get("SHARKYCLIPS_FAKE_NO_WEBVIEW2") == "1" or not webview2_version():
            return {"ok": False, "engine": None, "reason": "no_webview2"}
        try:
            import clr_loader  # noqa: F401 - pythonnet's loader: the .NET side of WebView2
        except Exception:  # noqa: BLE001
            return {"ok": False, "engine": None, "reason": "no_pywebview"}
        return {"ok": True, "engine": "edgechromium", "reason": None}
    if sys.platform == "darwin":
        return {"ok": True, "engine": "cocoa", "reason": None}
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return {"ok": False, "engine": None, "reason": "no_gui_libs"}
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import Gtk, WebKit2  # noqa: F401
        return {"ok": True, "engine": "gtk", "reason": None}
    except Exception:  # noqa: BLE001
        pass
    try:
        import qtpy  # noqa: F401
        from qtpy import QtWebEngineWidgets  # noqa: F401
        return {"ok": True, "engine": "qt", "reason": None}
    except Exception:  # noqa: BLE001
        return {"ok": False, "engine": None, "reason": "no_gui_libs"}


# ------------------------------------------------------------------ window.json + single instance

def _state_path() -> Path:
    return config.config_dir() / STATE_FILE


def read_state() -> dict:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(**values: Any) -> None:
    data = {**values, "at": time.time(), "pid": os.getpid()}
    try:
        p = _state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def public_state() -> dict:
    """What the UI may know (/api/app): the mode and why there is no window. Never the token."""
    s = read_state()
    return {"mode": s.get("mode") or "browser", "reason": s.get("reason"), "engine": s.get("engine")}


def request_show(timeout: float = 3.0) -> bool:
    """Ask the running ClipShift window to come to the front. False when there is none."""
    s = read_state()
    port, token, pid = s.get("control_port"), s.get("token"), s.get("pid")
    if s.get("mode") != "window" or not isinstance(port, int) or not token:
        return False
    if os.name == "nt" and isinstance(pid, int):
        try:  # we were just clicked, so we may hand the foreground right on to the window
            import ctypes

            ctypes.windll.user32.AllowSetForegroundWindow(pid)
        except Exception:  # noqa: BLE001
            pass
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as c:
            c.settimeout(timeout)
            c.sendall(f"{token} show\n".encode())
            return c.recv(16).startswith(b"ok")
    except OSError:
        return False


class _Control:
    """localhost listener: "<token> show" brings the window to the front."""

    def __init__(self, on_show: Callable[[], None]):
        self.on_show = on_show
        self.token = secrets.token_urlsafe(24)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, name="sharkyclips-window-control", daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(3)
                    line = conn.recv(256).decode("utf-8", "replace").strip()
                    tok, _, cmd = line.partition(" ")
                    if secrets.compare_digest(tok, self.token) and cmd == "show":
                        self.on_show()
                        conn.sendall(b"ok\n")
                    else:
                        conn.sendall(b"no\n")
                except OSError:
                    pass

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


# ------------------------------------------------------------------ geometry

def clamp_geometry(geo: Any, screens: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int] | None:
    """A saved {x, y, w, h} that is still (mostly) on one of the screens (x, y, w, h), shrunk to
    fit it; None when it is off every screen (an unplugged monitor) or invalid."""
    try:
        x, y, w, h = (int(geo[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    if w < 200 or h < 150:
        return None
    best, area = None, 0
    for sx, sy, sw, sh in screens:
        ix = max(0, min(x + w, sx + sw) - max(x, sx))
        iy = max(0, min(y + h, sy + sh) - max(y, sy))
        if ix * iy > area:
            best, area = (sx, sy, sw, sh), ix * iy
    if best is None or area < 0.25 * min(w * h, best[2] * best[3]):
        return None
    sx, sy, sw, sh = best
    w, h = min(w, sw), min(h, sh)
    x = min(max(x, sx), sx + sw - w)
    y = min(max(y, sy), sy + sh - h)
    return x, y, w, h


def default_geometry(screens: list[tuple[int, int, int, int]]) -> tuple[int | None, int | None, int, int]:
    """Centered on the first screen, at most 1440x900 and 90 % of the screen."""
    if not screens:
        return None, None, *DEFAULT_SIZE
    sx, sy, sw, sh = screens[0]
    w, h = min(DEFAULT_SIZE[0], int(sw * 0.9)), min(DEFAULT_SIZE[1], int(sh * 0.9))
    return sx + (sw - w) // 2, sy + (sh - h) // 2, w, h


def _hwnd(window) -> int:
    try:
        return int(window.native.Handle.ToInt64())
    except Exception:  # noqa: BLE001 - not created yet / gone
        return 0


def _win_rect(hwnd: int) -> tuple[int, int, int, int]:
    import ctypes
    import ctypes.wintypes as wt

    r = wt.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _win_monitors() -> list[tuple[int, int, int, int, float]]:
    """Work area of every monitor in physical pixels + its scale (Windows, per-monitor DPI)."""
    import ctypes
    import ctypes.wintypes as wt

    class MI(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

    out: list[tuple[int, int, int, int, float]] = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(hmon, _hdc, _rc, _lp):
        mi = MI(cbSize=ctypes.sizeof(MI))
        ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        dx, dy = wt.UINT(96), wt.UINT(96)
        try:
            ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dx), ctypes.byref(dy))
        except Exception:  # noqa: BLE001
            pass
        w = mi.rcWork
        entry = (w.left, w.top, w.right - w.left, w.bottom - w.top, dx.value / 96)
        out.append(entry)
        if mi.dwFlags & 1:  # MONITORINFOF_PRIMARY
            out.insert(0, out.pop())
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return out


def _win_default_size() -> tuple[int, int]:
    """Logical size for a first start: 1440x900 at most, 90 % of the main monitor's work area."""
    try:
        mons = _win_monitors()
        x, y, w, h, scale = mons[0]
        return min(DEFAULT_SIZE[0], int(w / scale * 0.9)), min(DEFAULT_SIZE[1], int(h / scale * 0.9))
    except Exception:  # noqa: BLE001
        return DEFAULT_SIZE


def _screens() -> list[tuple[int, int, int, int]]:
    try:
        import webview

        return [(int(s.x), int(s.y), int(s.width), int(s.height)) for s in webview.screens]
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------ the window

def close_action(busy: int, tray_ok: bool) -> str:
    """What closing the window does (1.2.98): "tray" = hide it, ClipShift keeps running in the
    notification area (LoL match data, "Say clip it", jobs); "quit" = nothing to protect, close;
    "ask" = jobs are running and there is no tray: ask (keep running / close / cancel)."""
    if tray_ok and config.get("close_to_tray") is not False:
        return "tray"
    return "quit" if busy <= 0 else "ask"


BLANK = "about:blank"


def busy_jobs(port: int) -> int:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs", timeout=3) as r:
            return sum(1 for j in json.loads(r.read().decode("utf-8")) if j.get("status") in ("queued", "running"))
    except Exception:  # noqa: BLE001 - server gone / restarting: nothing to protect
        return 0


def set_app_id() -> None:
    """Windows: our own AppUserModelID, so the taskbar shows ClipShift (not Python) and groups
    the window with the shortcut (which carries the same id)."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:  # noqa: BLE001
        pass


def _per_monitor_dpi() -> None:
    """Sharp text on every monitor at 100-200 % scaling (pywebview only sets system-DPI awareness,
    which blurs the window on a second monitor with another scale)."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:  # noqa: BLE001 - older Windows: pywebview's own setting stays
        pass


def _ask_keep_running(n: int) -> str:
    """"background" / "close" / "cancel"."""
    if os.name == "nt":
        import ctypes

        # MB_YESNOCANCEL | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND; no owner window (the
        # UI thread waits for us, an owned box could deadlock)
        r = ctypes.windll.user32.MessageBoxW(None, _t("busy", n=n), _t("busy_title"), 0x3 | 0x20 | 0x40000 | 0x10000)
        return {6: "background", 7: "close"}.get(r, "cancel")
    # macOS / Linux: the closing handler runs on the GUI thread, where pywebview's own dialogs
    # would wait for that same thread. Never lose work: keep running (minimized) until done.
    return "background"


_CURRENT: dict = {}
_ALLOWED_CONTEXT = {"cut", "copy", "paste", "pasteAndMatchStyle", "selectAll", "undo", "redo", "emoji",
                    "copyLinkLocation", "copyImage", "copyImageLocation", "spellcheck"}


def _patch_edge(app_origin: str) -> None:
    """Windows: hooks on the WebView2 core once it exists (on its UI thread): links to other sites
    go to the default browser, an editing-only context menu without "Inspect", fullscreen video
    fills the window."""
    from webview.platforms import edgechromium

    if getattr(edgechromium.EdgeChrome, "_sc_patched", False):
        return
    orig = edgechromium.EdgeChrome.on_webview_ready

    def ready(self, sender, args):
        orig(self, sender, args)
        try:
            core = sender.CoreWebView2
            if core is None:
                return
            debug = os.environ.get("SHARKYCLIPS_WINDOW_DEBUG") == "1"
            core.Settings.AreDefaultContextMenusEnabled = True
            core.Settings.AreDevToolsEnabled = debug
            core.Settings.IsZoomControlEnabled = False  # Ctrl+wheel belongs to the timeline zoom

            def on_nav(_s, a):
                uri = str(a.Uri or "")
                if _allowed_in_window(uri, app_origin):
                    return
                a.Cancel = True
                _open_outside(uri)

            def on_menu(_s, a):
                try:
                    items = a.MenuItems
                    for i in range(items.Count - 1, -1, -1):
                        if str(items[i].Name) not in _ALLOWED_CONTEXT and not debug:
                            items.RemoveAt(i)
                    while items.Count and str(items[items.Count - 1].Kind) == "Separator":
                        items.RemoveAt(items.Count - 1)
                    if items.Count == 0:
                        a.Handled = True
                except Exception:  # noqa: BLE001
                    a.Handled = True

            def on_fullscreen(s, _a):
                w = _CURRENT.get("window")
                if w is None:
                    return
                want = bool(s.ContainsFullScreenElement)
                if want != _CURRENT.get("fullscreen", False):
                    _CURRENT["fullscreen"] = want
                    threading.Thread(target=w.toggle_fullscreen, daemon=True).start()

            core.NavigationStarting += on_nav
            core.FrameNavigationStarting += on_nav
            core.ContextMenuRequested += on_menu
            core.ContainsFullScreenElementChanged += on_fullscreen
            _CURRENT["edge_hooks"] = True
            _log("WebView2 hooks on (links outside, edit-only menu, fullscreen)")
        except Exception as exc:  # noqa: BLE001
            _log(f"WebView2 hooks failed: {type(exc).__name__}: {exc}")

    edgechromium.EdgeChrome.on_webview_ready = ready
    edgechromium.EdgeChrome._sc_patched = True


def _allowed_in_window(uri: str, app_origin: str) -> bool:
    u = uri.lower()
    if u.startswith(("about:", "data:", "blob:", "file:")):
        return True
    for origin in {app_origin, app_origin.replace("localhost", "127.0.0.1")}:
        if u == origin or u.startswith(origin + "/") or u.startswith(origin + "?"):
            return True
    return False


def _open_outside(uri: str) -> None:
    if uri.lower().startswith(("http://", "https://", "mailto:")):
        threading.Thread(target=webbrowser.open, args=(uri,), daemon=True).start()


def run(url: str, port: int, on_quit: Callable[[], None], stopped: threading.Event,
        splash: Path | None = None, tray_ok: bool = False, engine: str | None = None,
        hidden: bool = False) -> bool:
    """Show the window until it is closed (main thread). Returns False when it couldn't be
    opened at all (the caller falls back to the browser).

    1.2.98: with the tray (`tray_ok`) and "close to tray" on, closing only hides the window and
    unloads the page (about:blank: the UI's memory and timers are freed); the tray's "Open" loads it
    again. `hidden` (Start with Windows) starts it like that, without showing anything."""
    try:
        import webview
    except Exception as exc:  # noqa: BLE001
        _log(f"pywebview import failed: {exc}")
        return False
    set_app_id()
    _per_monitor_dpi()
    if os.name == "nt":
        try:
            _patch_edge(url.rstrip("/"))
        except Exception as exc:  # noqa: BLE001
            _log(f"WebView2 not usable: {type(exc).__name__}: {exc}")
            write_state(mode="browser", reason="no_webview2", engine=None)
            return False

    webview.settings["ALLOW_DOWNLOADS"] = True  # a Save dialog, never a silent download
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["SHOW_DEFAULT_MENUS"] = False
    cdp = os.environ.get("SHARKYCLIPS_WINDOW_CDP_PORT")  # window checks only (Playwright over CDP)
    if cdp and cdp.isdigit():
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(cdp)
    geo = config.get("window_geometry") or {}
    dark = str(config.get("ui_theme") or "") == "dark"
    hidden = hidden and tray_ok
    start_url = BLANK if hidden else (splash.resolve().as_uri() if splash else url)
    common = dict(min_size=MIN_SIZE, text_select=True, zoomable=False,
                  background_color="#0e1116" if dark else "#f6f7f9")
    if os.name == "nt":
        # Windows: placed natively in physical pixels (pywebview mixes logical and physical pixels
        # when monitors have different scaling); hidden until it is in place, then shown.
        lw, lh = _win_default_size()
        window = webview.create_window("ClipShift", start_url, width=lw, height=lh, hidden=True, **common)
    else:
        screens = _screens()
        placed = clamp_geometry(geo, screens)
        x, y, w, h = placed if placed else default_geometry(screens)
        window = webview.create_window("ClipShift", start_url, width=w, height=h, x=x, y=y,
                                       maximized=bool(geo.get("maximized")) and placed is not None, **common)
    _CURRENT.clear()
    _CURRENT.update(window=window, background=False, quitting=False, tray=hidden)

    def remember() -> None:
        try:
            if _CURRENT.get("fullscreen"):
                return
            if os.name == "nt":
                hwnd = _hwnd(window)
                if not hwnd:
                    return
                import ctypes

                u32 = ctypes.windll.user32
                if u32.IsIconic(hwnd) or not u32.IsWindowVisible(hwnd):
                    return
                if u32.IsZoomed(hwnd):
                    config.update(window_geometry={**(config.get("window_geometry") or {}), "maximized": True})
                    return
                x, y, w, h = _win_rect(hwnd)
                config.update(window_geometry={"x": x, "y": y, "w": w, "h": h, "maximized": False, "px": True})
                return
            config.update(window_geometry={"x": int(window.x), "y": int(window.y), "w": int(window.width),
                                           "h": int(window.height), "maximized": False})
        except Exception:  # noqa: BLE001
            pass

    def place_and_show() -> None:
        """Windows: the saved place (if still on a monitor), then show it."""
        try:
            hwnd = 0
            for _ in range(200):
                hwnd = _hwnd(window)
                if hwnd:
                    break
                time.sleep(0.05)
            if hwnd:
                import ctypes

                mons = _win_monitors()
                spot = clamp_geometry(geo, [m[:4] for m in mons]) if geo.get("px") else None
                if not spot and mons:  # first start / monitor gone: centered on the main monitor
                    _, _, w, h = _win_rect(hwnd)
                    mx, my, mw, mh, _scale = mons[0]
                    w, h = min(w, mw), min(h, mh)
                    spot = (mx + (mw - w) // 2, my + (mh - h) // 2, w, h)
                if spot:
                    x, y, w, h = spot
                    ctypes.windll.user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0004 | 0x0010)  # NOZORDER|NOACTIVATE
        except Exception as exc:  # noqa: BLE001
            _log(f"placing the window: {exc}")
        finally:
            if _CURRENT.get("tray"):
                _log("started in the tray (window hidden)")
            else:
                window.show()
                if geo.get("maximized"):
                    window.maximize()

    def bring_front() -> None:
        _CURRENT["background"] = False
        try:
            if _CURRENT.pop("tray", False):  # the page was unloaded in the tray: load it again
                window.load_url(url)
                _log("back from the tray")
                window.show()
                if geo.get("maximized") or (config.get("window_geometry") or {}).get("maximized"):
                    window.maximize()
            window.show()
            if os.name == "nt":
                import ctypes

                hwnd = _hwnd(window)
                u32 = ctypes.windll.user32
                if u32.IsIconic(hwnd):
                    u32.ShowWindow(hwnd, 9)  # SW_RESTORE (keeps "maximized" when it was)
                u32.SetForegroundWindow(hwnd)
            else:
                window.restore()
        except Exception as exc:  # noqa: BLE001
            _log(f"bring to front: {exc}")

    def quit_now() -> None:
        if _CURRENT.get("quitting"):
            return
        _CURRENT["quitting"] = True
        remember()
        threading.Thread(target=window.destroy, daemon=True).start()

    def background_watch() -> None:
        while _CURRENT.get("background") and not stopped.is_set():
            time.sleep(BACKGROUND_POLL_S)
            if _CURRENT.get("background") and busy_jobs(port) == 0:
                _log("background jobs finished: closing")
                quit_now()
                return

    def to_tray() -> None:
        try:
            window.hide()
            window.load_url(BLANK)  # free the page (React, video elements, timers) while hidden
        except Exception as exc:  # noqa: BLE001
            _log(f"to the tray: {exc}")
        try:
            from . import tray

            tray.hint_once()
        except Exception:  # noqa: BLE001
            pass

    def on_closing() -> bool:
        if _CURRENT.get("quitting") or stopped.is_set():
            return True
        action = close_action(0 if tray_ok else busy_jobs(port), tray_ok)
        if action == "tray":
            if not _CURRENT.get("tray"):
                remember()
                _CURRENT["tray"] = True
                _log("closed to the tray (ClipShift keeps running)")
                threading.Thread(target=to_tray, daemon=True).start()
            return False
        n = busy_jobs(port)
        if n == 0:
            _CURRENT["quitting"] = True
            remember()
            return True
        choice = _ask_keep_running(n)
        _log(f"close with {n} job(s) running: {choice}")
        if choice == "close":
            _CURRENT["quitting"] = True
            remember()
            return True
        if choice == "background":
            remember()
            _CURRENT["background"] = True
            if tray_ok:
                threading.Thread(target=window.hide, daemon=True).start()
            else:
                threading.Thread(target=window.minimize, daemon=True).start()
            threading.Thread(target=background_watch, daemon=True).start()
        return False

    window.events.closing += on_closing

    def wire_drop() -> None:  # the real path of a dropped file (the page gets name + size only)
        try:
            from webview.dom import DOMEventHandler

            def on_drop(e):
                files = []
                for f in (e.get("dataTransfer") or {}).get("files") or []:
                    p = f.get("pywebviewFullPath") or _late_drop_path(f.get("name"))
                    if p and os.path.isfile(p):
                        files.append({"name": os.path.basename(p), "size": os.path.getsize(p), "path": p})
                n = len((e.get("dataTransfer") or {}).get("files") or [])
                _log(f"drop: {n} file(s), {len(files)} with their real path")
                if files:
                    window.evaluate_js(f"window.__scDropped && window.__scDropped({json.dumps(files)})")

            window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=False, stop_propagation=False)
            # capture phase: drop zones call stopPropagation() (Easy home), which hid the drop from
            # pywebview's bubble listener on document -> the page uploaded a copy (1.2.97 window test)
            el = window.dom._elements.get("document")
            hid = (getattr(el, "_event_handler_ids", None) or {}).get(on_drop) if el is not None else None
            moved = bool(hid) and window.evaluate_js(
                "(function(id){var h=window.pywebview&&pywebview._eventHandlers[id];if(!h)return false;"
                "document.removeEventListener('drop',h);document.addEventListener('drop',h,true);return true})"
                f"({json.dumps(hid)})")
            _log(f"drop paths wired (capture phase: {bool(moved)})")
        except Exception as exc:  # noqa: BLE001
            _log(f"drop paths unavailable: {exc}")

    def on_loaded() -> None:  # every load: a reload (update, language) makes a new document
        try:
            if str(window.get_current_url() or "").startswith(url.rstrip("/")):
                wire_drop()
        except Exception:  # noqa: BLE001
            pass

    window.events.loaded += on_loaded

    control = _Control(on_show=bring_front)
    write_state(mode="window", reason=None, engine=engine, control_port=control.port, token=control.token,
                app_port=port, hidden=hidden)
    _CURRENT["show"] = bring_front
    _CURRENT["quit"] = quit_now

    def watch_server() -> None:  # the server ended for good (Quit in the tray, a crash): close
        stopped.wait()
        if not _CURRENT.get("quitting"):
            _CURRENT["quitting"] = True
            remember()
            try:
                window.destroy()
            except Exception:  # noqa: BLE001
                pass

    threading.Thread(target=watch_server, daemon=True).start()
    storage = config.config_dir() / "webview"
    debug = os.environ.get("SHARKYCLIPS_WINDOW_DEBUG") == "1"
    ok = True
    try:
        icon = Path(__file__).resolve().parents[2] / "assets" / "icon" / "clipshift.ico"
        webview.start(place_and_show if os.name == "nt" else None, gui=engine, debug=debug, private_mode=False,
                      storage_path=str(storage), icon=str(icon) if icon.is_file() else None)
    except Exception as exc:  # noqa: BLE001
        _log(f"window failed: {type(exc).__name__}: {exc}")
        ok = False
    finally:
        control.close()
        _CURRENT.pop("show", None)
    if not ok:
        write_state(mode="browser", reason="window_failed", engine=None)
        return False
    write_state(mode="closed", reason=None, engine=engine)
    if not stopped.is_set():
        on_quit()
    return True


def show_running() -> bool:
    """Bring this process' window to the front (tray "Open", the OAuth return)."""
    fn = _CURRENT.get("show")
    if fn is None:
        return False
    threading.Thread(target=fn, daemon=True).start()
    return True


def quit_running() -> None:
    fn = _CURRENT.get("quit")
    if fn is not None:
        fn()


# ------------------------------------------------------------------ shortcuts (git / folder copies)

_LNK_CS = r"""
using System;
using System.Runtime.InteropServices;
public static class ScLnk {
  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct PropertyKey { public Guid fmtid; public uint pid; }
  [StructLayout(LayoutKind.Explicit, Size = 24)]
  public struct PropVariant { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr p; }
  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IPropertyStore {
    void GetCount(out uint c); void GetAt(uint i, out PropertyKey k); void GetValue(ref PropertyKey k, out PropVariant v);
    void SetValue(ref PropertyKey k, ref PropVariant v); void Commit();
  }
  [ComImport, Guid("0000010b-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IPersistFile {
    void GetClassID(out Guid c); [PreserveSig] int IsDirty();
    void Load([MarshalAs(UnmanagedType.LPWStr)] string f, uint mode);
    void Save([MarshalAs(UnmanagedType.LPWStr)] string f, bool remember);
    void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string f);
    void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string f);
  }
  [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class CShellLink {}
  public static void SetAppId(string lnk, string id) {
    var link = new CShellLink();
    var pf = (IPersistFile)link;
    pf.Load(lnk, 2);
    var ps = (IPropertyStore)link;
    var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
    var v = new PropVariant { vt = 31, p = Marshal.StringToCoTaskMemUni(id) };
    try { ps.SetValue(ref key, ref v); ps.Commit(); pf.Save(lnk, true); }
    finally { Marshal.FreeCoTaskMem(v.p); }
  }
}
"""


def stamp_shortcuts(folders: list[Path] | None = None) -> list[str]:
    """Windows: give the ClipShift shortcuts (Desktop, Start menu) the window's AppUserModelID,
    so the taskbar names the window ClipShift (from the Start menu entry), not Python. The
    installer sets it itself; this is for git / folder copies. Returns the shortcuts changed."""
    if os.name != "nt":
        return []
    import subprocess

    from . import procs

    if folders is None:
        script_dirs = ("[Environment]::GetFolderPath('Desktop')", "[Environment]::GetFolderPath('Programs')")
        dirs = "@(" + ", ".join(script_dirs) + ")"
    else:
        dirs = r"@($env:SC_DIRS -split '\|')"
    script = (
        "Add-Type -TypeDefinition $env:SC_CS; $done = @(); "
        f"foreach ($d in {dirs}) {{ $p = Join-Path $d 'ClipShift.lnk'; if (Test-Path -LiteralPath $p) {{ "
        "[ScLnk]::SetAppId($p, $env:SC_APPID); $done += $p } }; $done -join \"`n\""
    )
    env = {**os.environ, "SC_CS": _LNK_CS, "SC_APPID": APP_ID,
           "SC_DIRS": "|".join(str(f) for f in (folders or []))}
    try:
        res = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=60, env=env, **procs.no_window())
    except (OSError, subprocess.SubprocessError):
        return []
    if res.returncode != 0:
        _log(f"shortcut app id failed: {(res.stderr or '').strip()[-300:]}")
        return []
    return [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]


def shortcut_app_id(lnk: Path) -> str | None:
    """The AppUserModelID stored in a shortcut (tests / diagnostics)."""
    if os.name != "nt":
        return None
    import subprocess

    from . import procs

    script = ("$sh = New-Object -ComObject Shell.Application; $f = $sh.Namespace((Split-Path $env:SC_LNK)); "
              "$i = $f.ParseName((Split-Path $env:SC_LNK -Leaf)); $i.ExtendedProperty('System.AppUserModel.ID')")
    try:
        res = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=60, env={**os.environ, "SC_LNK": str(lnk)},
                             **procs.no_window())
        return (res.stdout or "").strip() or None
    except (OSError, subprocess.SubprocessError):
        return None
