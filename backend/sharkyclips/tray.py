"""Notification-area (tray) icon for ClipShift started without a console window.

Menu: Open ClipShift (also a left click), a status line (1.2.98), the performance mode,
Quit ClipShift completely.
Needs `pystray` (Windows; optional elsewhere). Everything else talks to the running server
over its HTTP API, so the icon costs nothing while it sits there.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

from . import config

# 1.2.98: every UI language (languages.UI_LANGUAGES; test_tray.py checks the keys)
TEXT = {
    "en": {"open": "Open ClipShift", "quit": "Quit ClipShift completely", "mode": "Performance",
           "silent": "Silent", "balanced": "Balanced", "turbo": "Turbo", "tip": "ClipShift is running",
           "idle": "Ready, nothing running", "jobs": "Jobs running: {n}", "lol": "Recording a LoL match",
           "voice": "Listening for \"clip it\"",
           "hint_title": "ClipShift is still running",
           "hint": "It keeps recording LoL matches and finishing your clips here. Right-click the icon to quit."},
    "tr": {"open": "ClipShift'i aç", "quit": "ClipShift'i tamamen kapat", "mode": "Performans",
           "silent": "Sessiz", "balanced": "Dengeli", "turbo": "Turbo", "tip": "ClipShift çalışıyor",
           "idle": "Hazır, çalışan iş yok", "jobs": "Çalışan iş: {n}", "lol": "LoL maçı kaydediliyor",
           "voice": "\"Klip al\" dinleniyor",
           "hint_title": "ClipShift çalışmaya devam ediyor",
           "hint": "LoL maçlarını kaydetmeye ve kliplerinizi bitirmeye burada devam ediyor. Kapatmak için simgeye sağ tıklayın."},
    "es": {"open": "Abrir ClipShift", "quit": "Cerrar ClipShift por completo", "mode": "Rendimiento",
           "silent": "Silencioso", "balanced": "Equilibrado", "turbo": "Turbo", "tip": "ClipShift está en marcha",
           "idle": "Listo, nada en curso", "jobs": "Tareas en curso: {n}", "lol": "Grabando una partida de LoL",
           "voice": "Escuchando \"clip it\"",
           "hint_title": "ClipShift sigue en marcha",
           "hint": "Sigue grabando partidas de LoL y terminando tus clips aquí. Haz clic derecho en el icono para cerrarlo."},
    "pt": {"open": "Abrir o ClipShift", "quit": "Fechar o ClipShift por completo", "mode": "Desempenho",
           "silent": "Silencioso", "balanced": "Equilibrado", "turbo": "Turbo", "tip": "O ClipShift está em execução",
           "idle": "Pronto, nada em andamento", "jobs": "Tarefas em andamento: {n}", "lol": "Gravando uma partida de LoL",
           "voice": "Ouvindo \"clip it\"",
           "hint_title": "O ClipShift continua em execução",
           "hint": "Ele continua gravando partidas de LoL e terminando seus clipes aqui. Clique com o botão direito no ícone para fechar."},
    "de": {"open": "ClipShift öffnen", "quit": "ClipShift ganz beenden", "mode": "Leistung",
           "silent": "Leise", "balanced": "Ausgewogen", "turbo": "Turbo", "tip": "ClipShift läuft",
           "idle": "Bereit, nichts läuft", "jobs": "Laufende Aufgaben: {n}", "lol": "LoL-Match wird aufgezeichnet",
           "voice": "Hört auf \"clip it\"",
           "hint_title": "ClipShift läuft weiter",
           "hint": "Es zeichnet hier weiter LoL-Matches auf und stellt deine Clips fertig. Rechtsklick auf das Symbol zum Beenden."},
    "fr": {"open": "Ouvrir ClipShift", "quit": "Quitter complètement ClipShift", "mode": "Performances",
           "silent": "Silencieux", "balanced": "Équilibré", "turbo": "Turbo", "tip": "ClipShift est lancé",
           "idle": "Prêt, rien en cours", "jobs": "Tâches en cours : {n}", "lol": "Enregistrement d'une partie de LoL",
           "voice": "À l'écoute de « clip it »",
           "hint_title": "ClipShift fonctionne toujours",
           "hint": "Il continue ici d'enregistrer les parties de LoL et de terminer vos clips. Clic droit sur l'icône pour quitter."},
    "hu": {"open": "ClipShift megnyitása", "quit": "ClipShift teljes bezárása", "mode": "Teljesítmény",
           "silent": "Csendes", "balanced": "Kiegyensúlyozott", "turbo": "Turbó", "tip": "A ClipShift fut",
           "idle": "Kész, semmi sem fut", "jobs": "Futó feladatok: {n}", "lol": "LoL-meccs rögzítése",
           "voice": "Figyeli: „clip it”",
           "hint_title": "A ClipShift tovább fut",
           "hint": "Itt tovább rögzíti a LoL-meccseket és befejezi a klipjeidet. A bezáráshoz kattints jobb gombbal az ikonra."},
    "ru": {"open": "Открыть ClipShift", "quit": "Полностью закрыть ClipShift", "mode": "Производительность",
           "silent": "Тихий", "balanced": "Сбалансированный", "turbo": "Турбо", "tip": "ClipShift работает",
           "idle": "Готово, ничего не выполняется", "jobs": "Выполняется задач: {n}", "lol": "Идёт запись матча LoL",
           "voice": "Слушает «clip it»",
           "hint_title": "ClipShift продолжает работать",
           "hint": "Он продолжает записывать матчи LoL и доделывать ваши клипы. Чтобы закрыть, нажмите на значок правой кнопкой."},
    "ar": {"open": "افتح ClipShift", "quit": "أغلق ClipShift تمامًا", "mode": "الأداء",
           "silent": "هادئ", "balanced": "متوازن", "turbo": "توربو", "tip": "ClipShift يعمل",
           "idle": "جاهز، لا يعمل شيء", "jobs": "مهام قيد التشغيل: {n}", "lol": "يتم تسجيل مباراة LoL",
           "voice": "يستمع إلى \"clip it\"",
           "hint_title": "ClipShift ما زال يعمل",
           "hint": "يواصل هنا تسجيل مباريات LoL وإنهاء مقاطعك. انقر بزر الماوس الأيمن على الأيقونة للإغلاق."},
    "zh": {"open": "打开 ClipShift", "quit": "完全退出 ClipShift", "mode": "性能",
           "silent": "安静", "balanced": "平衡", "turbo": "极速", "tip": "ClipShift 正在运行",
           "idle": "就绪，没有任务", "jobs": "正在运行的任务：{n}", "lol": "正在录制 LoL 对局",
           "voice": "正在聆听“clip it”",
           "hint_title": "ClipShift 仍在运行",
           "hint": "它会在这里继续录制 LoL 对局并完成你的片段。右键点击图标即可退出。"},
    "ja": {"open": "ClipShift を開く", "quit": "ClipShift を完全に終了", "mode": "パフォーマンス",
           "silent": "静音", "balanced": "バランス", "turbo": "ターボ", "tip": "ClipShift は実行中です",
           "idle": "準備完了、実行中の処理なし", "jobs": "実行中の処理: {n}", "lol": "LoL の試合を記録中",
           "voice": "「clip it」を待機中",
           "hint_title": "ClipShift は実行を続けています",
           "hint": "ここで LoL の試合の記録とクリップの仕上げを続けます。終了するにはアイコンを右クリックしてください。"},
    "pl": {"open": "Otwórz ClipShift", "quit": "Zamknij ClipShift całkowicie", "mode": "Wydajność",
           "silent": "Cichy", "balanced": "Zrównoważony", "turbo": "Turbo", "tip": "ClipShift działa",
           "idle": "Gotowe, nic nie działa", "jobs": "Uruchomione zadania: {n}", "lol": "Nagrywanie meczu LoL",
           "voice": "Nasłuchuje „clip it”",
           "hint_title": "ClipShift nadal działa",
           "hint": "Nadal nagrywa tu mecze LoL i kończy Twoje klipy. Kliknij ikonę prawym przyciskiem, aby zamknąć."},
}


def available() -> bool:
    try:
        import pystray  # noqa: F401
        from PIL import Image  # noqa: F401
    except Exception:  # noqa: BLE001 - missing, or no desktop session
        return False
    return True


def _t(key: str, **kw) -> str:
    lang = str(config.get("ui_language") or "en")
    return TEXT.get(lang, TEXT["en"]).get(key, TEXT["en"][key]).format(**kw)


def _icon_image():
    from PIL import Image

    path = Path(__file__).resolve().parents[2] / "assets" / "icon" / "clipshift.png"
    try:
        return Image.open(path).convert("RGBA").resize((64, 64))
    except OSError:
        return Image.new("RGBA", (64, 64), (230, 80, 40, 255))


class _Mode:
    """Current performance mode, read from the server at most every 3 s (menu redraws)."""

    def __init__(self, url: str):
        self.url = url
        self.value = str(config.get("performance_mode") or "silent")
        self.at = 0.0

    def get(self) -> str:
        if time.monotonic() - self.at > 3:
            self.at = time.monotonic()
            try:
                with urllib.request.urlopen(f"{self.url}/api/governor", timeout=0.5) as r:
                    self.value = json.load(r).get("mode") or self.value
            except Exception:  # noqa: BLE001 - server still starting
                pass
        return self.value

    def set(self, mode: str) -> None:
        self.value, self.at = mode, time.monotonic()
        from .web.security import local_headers

        req = urllib.request.Request(f"{self.url}/api/governor", data=json.dumps({"mode": mode}).encode(),
                                     headers={"Content-Type": "application/json", **local_headers()}, method="PUT")
        try:
            urllib.request.urlopen(req, timeout=3).close()
        except Exception:  # noqa: BLE001
            config.update(performance_mode=mode)  # the server reads it on its next tick


def status_text(st: dict | None) -> str:
    """The menu's status line from /api/tray/status: a LoL match first, then jobs, then the voice."""
    st = st or {}
    if st.get("lol"):
        return _t("lol")
    if int(st.get("jobs") or 0) > 0:
        return _t("jobs", n=int(st["jobs"]))
    if st.get("voice"):
        return _t("voice")
    return _t("idle")


class _Status:
    """The server's tray status, read at most every 3 s (the menu redraws call it often)."""

    def __init__(self, url: str):
        self.url = url
        self.value: dict = {}
        self.at = 0.0

    def get(self) -> dict:
        if time.monotonic() - self.at > 3:
            self.at = time.monotonic()
            try:
                with urllib.request.urlopen(f"{self.url}/api/tray/status", timeout=0.5) as r:
                    self.value = json.load(r) or {}
            except Exception:  # noqa: BLE001 - server starting / restarting
                pass
        return self.value


_ICON: dict = {}


def notify(title: str, body: str) -> bool:
    """A system notification from the running tray icon (False: no icon / unsupported)."""
    icon = _ICON.get("icon")
    if icon is None:
        return False
    try:
        icon.notify(body, title)
        return True
    except Exception:  # noqa: BLE001
        return False


def hint_once() -> bool:
    """1.2.98: the first time the window goes to the tray, say once that ClipShift still runs."""
    if config.get("tray_hint_shown"):
        return False
    if notify(_t("hint_title"), _t("hint")):
        config.update(tray_hint_shown=True)
        return True
    return False


def run(url: str, on_quit: Callable[[], None], stopped: threading.Event,
        on_open: Callable[[], bool] | None = None) -> None:
    """Show the icon until Quit is chosen or `stopped` is set (server gone). Blocks; call it
    from the main thread (required on macOS). 1.2.97: next to the app window (Windows) it runs
    in a thread, and "Open" brings that window back (`on_open`) instead of a browser tab.
    1.2.98: a status line (LoL match / jobs / "clip it") and "Quit ClipShift completely"."""
    import pystray

    mode = _Mode(url)
    status = _Status(url)

    def open_ui(_icon=None, _item=None) -> None:
        if on_open is not None and on_open():
            return
        webbrowser.open(url)

    def quit_app(icon, _item) -> None:
        icon.visible = False
        on_quit()
        icon.stop()

    def mode_item(name: str):
        return pystray.MenuItem(_t(name), lambda _i, _it: mode.set(name),
                                checked=lambda _it: mode.get() == name, radio=True)

    menu = pystray.Menu(
        pystray.MenuItem(_t("open"), open_ui, default=True),
        pystray.MenuItem(lambda _it: status_text(status.get()), None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(_t("mode"), pystray.Menu(*(mode_item(m) for m in ("silent", "balanced", "turbo")))),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(_t("quit"), quit_app),
    )
    icon = pystray.Icon("ClipShift", _icon_image(), f"{_t('tip')}: {url}", menu)
    _ICON["icon"] = icon

    def watch() -> None:  # the server ended on its own (crash, update failure): remove the icon
        stopped.wait()
        icon.stop()

    threading.Thread(target=watch, daemon=True).start()
    threading.Thread(target=notify_loop, args=(url, icon, stopped), daemon=True).start()
    threading.Thread(target=mode_sync_loop, args=(mode, icon, stopped, 3.0, status), daemon=True).start()
    try:
        icon.run()
    finally:
        _ICON.pop("icon", None)


def mode_sync_loop(mode: _Mode, icon, stopped: threading.Event, every: float = 3.0,
                   status: _Status | None = None) -> None:
    """Issue #30: Windows builds the tray menu once, so a mode changed in the web UI (Silent ->
    Turbo) kept the old check mark. Redraw the menu whenever the server's mode (1.2.98: or the
    status line) changes."""
    last = (mode.value, status_text(status.value) if status else "")
    while not stopped.wait(every):
        current = (mode.get(), status_text(status.get()) if status else "")
        if current != last:
            last = current
            try:
                icon.update_menu()
            except Exception:  # noqa: BLE001 - icon not shown yet / already gone
                pass


def notify_loop(url: str, icon, stopped: threading.Event, every: float = 5.0) -> None:
    """Show the server's notices ("your clips are ready") as system notifications. One cheap
    local HTTP call every few seconds, in this process (no console window, no child process)."""
    seen: dict = {"boot": None, "last": 0}
    while not stopped.wait(every):
        try:
            with urllib.request.urlopen(f"{url}/api/notices?after={seen['last']}", timeout=2) as r:
                data = json.load(r)
        except Exception:  # noqa: BLE001 - server restarting
            continue
        if data.get("boot") != seen["boot"]:  # a new server: only notices from now on
            first = seen["boot"] is None
            seen.update(boot=data.get("boot"), last=0 if not first else int(data.get("last") or 0))
            if first:
                continue
        for n in data.get("items") or []:
            seen["last"] = max(seen["last"], int(n.get("id") or 0))
            try:
                icon.notify(str(n.get("body") or ""), str(n.get("title") or "ClipShift"))
            except Exception:  # noqa: BLE001 - notifications unsupported here
                pass
