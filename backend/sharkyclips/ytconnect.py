"""One-click "Connect with Google": a one-shot sign-in listener on a random loopback port.

start() opens a tiny HTTP server on 127.0.0.1:<random port>, builds the Google sign-in URL
(youtube.auth_url: PKCE, redirect back to that port) and opens it in the system browser.
Google sends the browser back to http://127.0.0.1:<port>/?code=..&state=..; the listener
finishes the sign-in, shows a ClipShift-styled result page in the UI language and stops.
The UI polls get(flow_id) (once a second), so the channel shows up the moment Google is done.

States: waiting -> ok | no_channel | choose_channel | cancelled | error | expired | blocked (1.2.68:
Google refuses new sign-ins, e.g. the 100-user cap of an app Google has not verified yet).
Only one sign-in runs at a time; a new start() cancels the old one.

1.2.109: the page at the end is ALWAYS there. The listener used to close the moment a sign-in was not "waiting"
any more: after a second click on Connect (the first tab's port was gone), after Cancel in the app, after 10
minutes (a password + a code on the phone take long), or on a reload. The browser then said "This site can't be
reached". Now every listener goes on answering for LINGER_S after its sign-in ended, and a yes on Google counts
also when it comes late or from the older tab: it connects, and the newer sign-in that still waits is done too.
"""

from __future__ import annotations

import os
import re
import threading
import time
import urllib.parse
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config, youtube
from .errors import ClipShiftError

TIMEOUT = 10 * 60  # seconds a sign-in may take before the listener gives up

_lock = threading.RLock()
_flows: dict[str, dict] = {}  # flow id (= OAuth state) -> flow


def _lang() -> str:
    code = str(config.get("ui_language") or "en").split("-")[0].lower()
    return code if code in TEXT else "en"


def _view(flow: dict) -> dict:
    return {k: flow.get(k) for k in ("id", "status", "message", "hint", "reason", "port", "created")}


def get(flow_id: str) -> dict:
    with _lock:
        flow = _flows.get(flow_id)
    if flow is None:
        raise ClipShiftError("This sign-in isn't running any more.", "Click Connect again.")
    return _view(flow)


def cancel(flow_id: str | None = None) -> None:
    """Stop a waiting sign-in (the user clicked Cancel, or a new one started)."""
    with _lock:
        ids = [flow_id] if flow_id else list(_flows)
        for fid in ids:
            flow = _flows.get(fid)
            if flow and flow["status"] == "waiting":
                flow["status"] = "cancelled"
                flow["reason"] = "app"
                _stop(flow)


LINGER_S = 30 * 60.0  # how long the page still answers after the sign-in ended (a small idle listener on 127.0.0.1)
LATE_OK = ("app", "timeout")  # ended on our side only: Google's answer still counts (see _handle)


def _stop(flow: dict) -> None:
    """The sign-in ended: its listener closes by itself LINGER_S later, never at once."""
    if flow.get("server") is None or flow.get("closer") is not None:
        return
    t = flow["closer"] = threading.Timer(LINGER_S, _close, args=(flow,))
    t.daemon = True
    t.start()


def _close(flow: dict) -> None:
    youtube.forget_pending(flow["id"])
    srv = flow.pop("server", None)
    if srv is not None:
        srv.shutdown()
        srv.server_close()


def close_all() -> None:
    """Every listener closes now (the tests; the app just ends with them)."""
    with _lock:
        flows = list(_flows.values())
    for f in flows:
        if f.get("closer") is not None:
            f["closer"].cancel()
        if f["status"] == "waiting":
            f.update(status="cancelled", reason="app")
        _close(f)


def _finish(flow: dict, status: str, message: str | None = None, hint: str | None = None,
            reason: str | None = None) -> None:
    with _lock:
        flow.update(status=status, message=message, hint=hint, reason=reason, finished=time.time())
        _stop(flow)
        if status in ("ok", "no_channel", "choose_channel"):
            # the older tab was the one that got the yes: what still waits (the app shows that one) is done too
            for other in _flows.values():
                if other is not flow and other["status"] == "waiting":
                    other.update(status=status, message=message, hint=hint, reason=reason,
                                 channel=flow.get("channel"), finished=time.time())
                    _stop(other)
    if status != "expired":  # 1.2.97: back from the browser to the app window, which shows the result
        threading.Thread(target=_back_to_app, daemon=True).start()


def _back_to_app() -> None:
    time.sleep(1.5)  # let the browser show its "you can close this tab" page first
    try:
        from . import desktop

        desktop.request_show()
    except Exception:  # noqa: BLE001
        pass


def start(open_browser: bool = True, new: bool = False) -> dict:
    """Begin a sign-in. Returns {id, url, opened, port}. `new=True` adds a channel (1.2.110)
    instead of replacing the active connection's token."""
    cancel()
    with _lock:  # forget old, finished flows
        for k in [k for k, f in _flows.items() if f["status"] != "waiting" and time.time() - f["created"] > 3600]:
            _flows.pop(k, None)

    holder: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def do_GET(self):  # noqa: N802 - http.server API
            flow = holder.get("flow")
            parts = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(parts.query))
            if parts.path != "/" or flow is None or q.get("state") != flow["id"]:
                self._send(404, _page("error", _lang(), detail="Not found."))
                return
            with flow["answer"]:  # asked twice at the same moment: the second waits for the first one's result
                # "late": cancelled / expired on our side only, and Google says yes now: it counts
                late = flow.get("reason") in LATE_OK and q.get("code")
                if flow["status"] != "waiting" and not late:  # reloaded the tab
                    self._send(200, _page(flow["status"], _lang(), channel=flow.get("channel"),
                                          detail=flow.get("message")))
                    return
                _handle(flow, q)
            self._send(200, _page(flow["status"], _lang(), channel=flow.get("channel"),
                                  detail=flow.get("message")))

        def _send(self, code: int, html: str):
            data = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")  # the code is in our URL
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    try:
        auth = youtube.auth_url(f"http://127.0.0.1:{port}/", new=new)
    except Exception:
        server.server_close()
        raise
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(auth).query))["state"]
    flow = {"id": state, "status": "waiting", "port": port, "created": time.time(), "server": server,
            "url": auth, "answer": threading.Lock(), "message": None, "hint": None, "reason": None}
    holder["flow"] = flow
    with _lock:
        _flows[state] = flow
    threading.Thread(target=server.serve_forever, daemon=True, name="yt-signin").start()

    def expire():
        with _lock:
            if flow["status"] == "waiting":
                _finish(flow, "expired", "The sign-in took too long.", "Click Connect again.", "timeout")

    timer = threading.Timer(TIMEOUT, expire)
    timer.daemon = True
    timer.start()

    opened = False
    if open_browser and not os.environ.get("SHARKYCLIPS_NO_BROWSER"):
        try:
            opened = bool(webbrowser.open(auth, new=2))
        except Exception:  # noqa: BLE001 - the UI shows the link instead
            opened = False
    return {"id": state, "url": auth, "opened": opened, "port": port}


def _handle(flow: dict, q: dict) -> None:
    """Google came back: finish the sign-in and decide what the user sees."""
    err = q.get("error")
    if err:
        desc = str(q.get("error_description") or "")
        if err == "access_denied" and not re.search(r"cap|limit|disabled|blocked", desc, re.I):
            _finish(flow, "cancelled", reason="google")  # Cancel on Google's screen
        elif re.search(r"user.?cap|cap|disabled|unverified|blocked", f"{err} {desc}", re.I) or err in (
                "org_internal", "admin_policy_enforced", "disallowed_useragent"):
            # 1.2.68: Google refuses NEW sign-ins (the app's 100-user cap while it isn't verified)
            _finish(flow, "blocked", "Google blocked the sign-in for this app.",
                    "The shared ClipShift app has reached Google's limit of 100 users while it waits for "
                    "Google's check. Nothing is wrong with your account. Fix it in about 5 minutes with your own "
                    "free Google project (Settings > YouTube > Advanced): follow the steps, and on the consent "
                    "screen click \"Publish app\" so Google doesn't sign you out every 7 days.",
                    "user_cap")
        else:
            _finish(flow, "error", f"Google said: {err}", "Try again.", err)
        return
    try:
        st = youtube.finish_auth(q.get("code") or "", flow["id"])
    except ClipShiftError as exc:
        reason = getattr(exc, "reason", None)
        if reason in ("accessNotConfigured", "SERVICE_DISABLED", "forbidden", "PERMISSION_DENIED"):
            _finish(flow, "api_disabled", exc.message, exc.hint, reason)
        else:
            _finish(flow, "error", exc.message, exc.hint, reason)
        return
    except Exception as exc:  # noqa: BLE001 - network trouble: say so on the page and in the app
        _finish(flow, "error", f"Could not reach Google ({type(exc).__name__}).", "Check the internet "
                "connection and try again.", "network")
        return
    flow["channel"] = st.get("channel")
    if st.get("no_channel"):
        _finish(flow, "no_channel", reason="no_channel")
    elif len(st.get("channels") or []) > 1:
        _finish(flow, "choose_channel", reason="several")
    else:
        _finish(flow, "ok")


# ------------------------------------------------------------------ the page in the browser tab

TEXT: dict[str, dict[str, str]] = {
    "en": {"ok": "Connected!", "ok_body": "ClipShift can now publish to {name}. You can close this tab.",
           "ok_plain": "ClipShift can now publish to your channel. You can close this tab.",
           "no_channel": "Signed in, but there's no YouTube channel yet",
           "no_channel_body": "Create a free channel on YouTube, then go back to ClipShift and click Check again.",
           "create": "Create a channel", "choose_channel": "Connected!",
           "choose_channel_body": "Go back to ClipShift and pick the channel to publish to.",
           "cancelled": "Connection cancelled", "cancelled_body": "Nothing was changed. You can close this tab "
           "and try again in ClipShift whenever you like.",
           "error": "Couldn't connect", "error_body": "Go back to ClipShift: it says what to do next.",
           "api_disabled": "One step is missing in your Google project",
           "expired": "This sign-in has expired", "close": "Close this tab",
           "closing": "This tab closes by itself in a moment."},
    "tr": {"ok": "Bağlandı!", "ok_body": "ClipShift artık {name} kanalında yayınlayabilir. Bu sekmeyi kapatabilirsiniz.",
           "ok_plain": "ClipShift artık kanalınızda yayınlayabilir. Bu sekmeyi kapatabilirsiniz.",
           "no_channel": "Giriş yapıldı ama henüz bir YouTube kanalınız yok",
           "no_channel_body": "YouTube'da ücretsiz bir kanal açın, sonra ClipShift'e dönüp Tekrar kontrol et'e tıklayın.",
           "create": "Kanal oluştur", "choose_channel": "Bağlandı!",
           "choose_channel_body": "ClipShift'e dönün ve yayınlanacak kanalı seçin.",
           "cancelled": "Bağlantı iptal edildi", "cancelled_body": "Hiçbir şey değişmedi. Bu sekmeyi kapatıp "
           "istediğiniz zaman ClipShift'te tekrar deneyebilirsiniz.",
           "error": "Bağlanamadı", "error_body": "ClipShift'e dönün: ne yapmanız gerektiği orada yazıyor.",
           "api_disabled": "Google projenizde bir adım eksik",
           "expired": "Bu girişin süresi doldu", "close": "Sekmeyi kapat",
           "closing": "Bu sekme birazdan kendiliğinden kapanır."},
    "de": {"ok": "Verbunden!", "ok_body": "ClipShift kann jetzt auf {name} veröffentlichen. Du kannst diesen Tab schließen.",
           "ok_plain": "ClipShift kann jetzt auf deinem Kanal veröffentlichen. Du kannst diesen Tab schließen.",
           "no_channel": "Angemeldet, aber es gibt noch keinen YouTube-Kanal",
           "no_channel_body": "Erstelle kostenlos einen Kanal auf YouTube, geh dann zurück zu ClipShift und klick auf Erneut prüfen.",
           "create": "Kanal erstellen", "choose_channel": "Verbunden!",
           "choose_channel_body": "Geh zurück zu ClipShift und wähle den Kanal aus.",
           "cancelled": "Verbindung abgebrochen", "cancelled_body": "Nichts wurde geändert. Schließ diesen Tab "
           "und versuch es jederzeit in ClipShift erneut.",
           "error": "Verbindung fehlgeschlagen", "error_body": "Geh zurück zu ClipShift: dort steht, was zu tun ist.",
           "api_disabled": "In deinem Google-Projekt fehlt ein Schritt",
           "expired": "Diese Anmeldung ist abgelaufen", "close": "Tab schließen",
           "closing": "Dieser Tab schließt sich gleich von selbst."},
    "hu": {"ok": "Csatlakozva!", "ok_body": "A ClipShift mostantól közzétehet a(z) {name} csatornán. Bezárhatod ezt a lapot.",
           "ok_plain": "A ClipShift mostantól közzétehet a csatornádon. Bezárhatod ezt a lapot.",
           "no_channel": "Bejelentkeztél, de még nincs YouTube-csatornád",
           "no_channel_body": "Hozz létre egy ingyenes csatornát a YouTube-on, majd a ClipShiftben kattints az Újraellenőrzésre.",
           "create": "Csatorna létrehozása", "choose_channel": "Csatlakozva!",
           "choose_channel_body": "Térj vissza a ClipShiftbe, és válaszd ki a csatornát.",
           "cancelled": "A csatlakozás megszakadt", "cancelled_body": "Semmi sem változott. Bezárhatod ezt a lapot, "
           "és bármikor újrapróbálhatod a ClipShiftben.",
           "error": "Nem sikerült csatlakozni", "error_body": "Térj vissza a ClipShiftbe: ott látod, mi a teendő.",
           "api_disabled": "Egy lépés hiányzik a Google-projektedből",
           "expired": "Ez a bejelentkezés lejárt", "close": "Lap bezárása",
           "closing": "Ez a lap mindjárt magától bezárul."},
    "pl": {"ok": "Połączono!", "ok_body": "ClipShift może teraz publikować na kanale {name}. Możesz zamknąć tę kartę.",
           "ok_plain": "ClipShift może teraz publikować na twoim kanale. Możesz zamknąć tę kartę.",
           "no_channel": "Zalogowano, ale nie masz jeszcze kanału YouTube",
           "no_channel_body": "Utwórz darmowy kanał na YouTube, a potem kliknij w ClipShift Sprawdź ponownie.",
           "create": "Utwórz kanał", "choose_channel": "Połączono!",
           "choose_channel_body": "Wróć do ClipShift i wybierz kanał.",
           "cancelled": "Połączenie przerwane", "cancelled_body": "Nic się nie zmieniło. Możesz zamknąć tę kartę "
           "i spróbować ponownie w ClipShift w dowolnym momencie.",
           "error": "Nie udało się połączyć", "error_body": "Wróć do ClipShift: tam zobaczysz, co zrobić.",
           "api_disabled": "W twoim projekcie Google brakuje jednego kroku",
           "expired": "To logowanie wygasło", "close": "Zamknij kartę",
           "closing": "Ta karta za chwilę zamknie się sama."},
    "ru": {"ok": "Подключено!", "ok_body": "Теперь ClipShift может публиковать на канале {name}. Эту вкладку можно закрыть.",
           "ok_plain": "Теперь ClipShift может публиковать на вашем канале. Эту вкладку можно закрыть.",
           "no_channel": "Вход выполнен, но канала YouTube пока нет",
           "no_channel_body": "Создайте бесплатный канал на YouTube, затем вернитесь в ClipShift и нажмите «Проверить снова».",
           "create": "Создать канал", "choose_channel": "Подключено!",
           "choose_channel_body": "Вернитесь в ClipShift и выберите канал для публикации.",
           "cancelled": "Подключение отменено", "cancelled_body": "Ничего не изменилось. Закройте вкладку и "
           "попробуйте снова в ClipShift, когда захотите.",
           "error": "Не удалось подключиться", "error_body": "Вернитесь в ClipShift: там написано, что делать дальше.",
           "api_disabled": "В вашем проекте Google не хватает одного шага",
           "expired": "Срок этого входа истёк", "close": "Закрыть вкладку",
           "closing": "Вкладка сейчас закроется сама."},
    "ar": {"ok": "تم الربط!", "ok_body": "يمكن لـ ClipShift الآن النشر على {name}. يمكنك إغلاق هذا التبويب.",
           "ok_plain": "يمكن لـ ClipShift الآن النشر على قناتك. يمكنك إغلاق هذا التبويب.",
           "no_channel": "تم تسجيل الدخول، لكن لا توجد قناة يوتيوب بعد",
           "no_channel_body": "أنشئ قناة مجانية على يوتيوب، ثم عد إلى ClipShift واضغط «تحقق مجددًا».",
           "create": "إنشاء قناة", "choose_channel": "تم الربط!",
           "choose_channel_body": "عد إلى ClipShift واختر القناة التي تريد النشر عليها.",
           "cancelled": "أُلغي الربط", "cancelled_body": "لم يتغير شيء. أغلق هذا التبويب وحاول مجددًا في "
           "ClipShift متى شئت.",
           "error": "تعذّر الربط", "error_body": "عد إلى ClipShift: ستجد هناك الخطوة التالية.",
           "api_disabled": "ينقص مشروعك على Google خطوة واحدة",
           "expired": "انتهت صلاحية تسجيل الدخول هذا", "close": "إغلاق التبويب",
           "closing": "سيُغلق هذا التبويب تلقائيًا بعد قليل."},
    "zh": {"ok": "已连接！", "ok_body": "ClipShift 现在可以发布到 {name}。你可以关闭此标签页。",
           "ok_plain": "ClipShift 现在可以发布到你的频道。你可以关闭此标签页。",
           "no_channel": "已登录，但还没有 YouTube 频道",
           "no_channel_body": "先在 YouTube 免费创建一个频道，然后回到 ClipShift 点击“重新检查”。",
           "create": "创建频道", "choose_channel": "已连接！",
           "choose_channel_body": "回到 ClipShift，选择要发布的频道。",
           "cancelled": "已取消连接", "cancelled_body": "没有任何更改。关闭此标签页，随时可在 ClipShift 中重试。",
           "error": "无法连接", "error_body": "回到 ClipShift：那里会告诉你下一步怎么做。",
           "api_disabled": "你的 Google 项目还缺一步",
           "expired": "此登录已过期", "close": "关闭标签页",
           "closing": "此标签页稍后会自动关闭。"},
}

_CS_C = (
    'M19.76 44.94Q15.71 44.94 12.89 43.53Q10.06 42.13 8.6 39.25Q7.15 36.37 7.15 31.96Q7.15 25.48 10.4'
    '1 22.25Q13.67 19.03 19.76 19.03Q23.14 19.03 25.77 20.17Q28.39 21.32 29.87 23.6Q31.34 25.88 31.34'
    ' 29.27H24.97Q24.97 27.66 24.33 26.52Q23.69 25.37 22.54 24.75Q21.4 24.13 19.76 24.13Q17.71 24.13 '
    '16.4 24.97Q15.09 25.8 14.47 27.37Q13.85 28.94 13.85 31.16V32.8Q13.85 35.02 14.47 36.61Q15.09 38.'
    '2 16.38 39.02Q17.68 39.84 19.72 39.84Q21.47 39.84 22.69 39.25Q23.91 38.67 24.55 37.52Q25.19 36.3'
    '7 25.19 34.77H31.34Q31.34 38.16 29.9 40.42Q28.47 42.68 25.86 43.81Q23.25 44.94 19.76 44.94Z'
)
_CS_S = (
    'M46.03 44.94Q43.66 44.94 41.58 44.52Q39.51 44.1 37.92 43.15Q36.34 42.2 35.43 40.66Q34.51 39.11 3'
    '4.51 36.85Q34.51 36.7 34.51 36.52Q34.51 36.34 34.55 36.23H40.86Q40.86 36.34 40.84 36.5Q40.82 36.'
    '66 40.82 36.77Q40.82 37.94 41.42 38.65Q42.02 39.36 43.12 39.67Q44.21 39.98 45.67 39.98Q46.47 39.'
    '98 47.16 39.91Q47.85 39.84 48.4 39.65Q48.95 39.47 49.37 39.2Q49.78 38.92 49.98 38.54Q50.19 38.16'
    ' 50.19 37.65Q50.19 36.81 49.55 36.26Q48.91 35.72 47.83 35.35Q46.76 34.99 45.41 34.66Q44.06 34.33'
    ' 42.6 33.97Q41.15 33.6 39.8 33.06Q38.45 32.51 37.38 31.67Q36.3 30.83 35.66 29.58Q35.02 28.32 35.'
    '02 26.53Q35.02 24.57 35.86 23.13Q36.7 21.69 38.18 20.78Q39.65 19.86 41.58 19.45Q43.52 19.03 45.7'
    ' 19.03Q47.85 19.03 49.73 19.46Q51.61 19.9 53.06 20.83Q54.52 21.76 55.34 23.16Q56.16 24.57 56.2 2'
    '6.53V26.97H49.93V26.72Q49.93 25.88 49.47 25.24Q49.02 24.6 48.11 24.22Q47.2 23.84 45.85 23.84Q44.'
    '5 23.84 43.57 24.09Q42.64 24.35 42.15 24.82Q41.66 25.29 41.66 25.95Q41.66 26.75 42.3 27.26Q42.93'
    ' 27.77 44.03 28.14Q45.12 28.5 46.47 28.81Q47.82 29.12 49.26 29.47Q50.7 29.81 52.04 30.34Q53.39 3'
    '0.87 54.49 31.69Q55.58 32.51 56.22 33.71Q56.85 34.92 56.85 36.63Q56.85 39.62 55.45 41.44Q54.05 4'
    '3.26 51.59 44.1Q49.13 44.94 46.03 44.94Z'
)


def _page(status: str, lang: str, channel: dict | None = None, detail: str | None = None) -> str:
    tx = TEXT.get(lang, TEXT["en"])
    good = status in ("ok", "choose_channel")
    title = tx.get(status) or tx["error"]
    name = (channel or {}).get("title")
    if status == "ok":
        body = tx["ok_body"].format(name=f"<b>{escape(name)}</b>") if name else escape(tx["ok_plain"])
    elif status in ("choose_channel", "no_channel", "cancelled"):
        body = escape(tx[f"{status}_body"])
    else:
        body = escape(tx["error_body"])
    extra = ""
    if status == "no_channel":
        extra = f'<a class="btn" href="{youtube.CREATE_CHANNEL_URL}">{escape(tx["create"])}</a>'
    elif not good and detail:
        extra = f'<p class="detail">{escape(detail)}</p>'
    avatar = ""
    thumb = (channel or {}).get("thumbnail")
    if good and thumb and str(thumb).startswith("https://"):
        avatar = f'<img class="avatar" src="{escape(thumb)}" alt="" referrerpolicy="no-referrer">'
    icon = ('<svg class="badge ok" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" '
            'fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
            if good else
            '<svg class="badge bad" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 7v6M12 16.5v.5" fill="none" '
            'stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/></svg>')
    close_js = ("setTimeout(function(){try{window.close()}catch(e){}},2500);" if good else "")
    rtl = ' dir="rtl"' if lang == "ar" else ""
    hint = f'<p class="muted" id="closing">{escape(tx["closing"])}</p>' if good else ""
    return f"""<!doctype html><html lang="{lang}"{rtl}><head><meta charset="utf-8">
<title>ClipShift</title><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%236366F1'/%3E%3Cstop offset='.5' stop-color='%23A855F7'/%3E%3Cstop offset='1' stop-color='%23EC4899'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect x='2' y='2' width='60' height='60' rx='15' fill='url(%23g)'/%3E%3Cpath fill='%23fff' d='{_CS_C}'/%3E%3Cpath fill='%23fff' d='{_CS_S}'/%3E%3C/svg%3E">
<style>
:root{{--bg:#f4f7fd;--card:#fff;--text:#0e1a33;--muted:#55617a;--border:#e4e8f0;--ok:#17694a;--bad:#a3341f;--accent:#1f6fe5}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0a1020;--card:#111a2e;--text:#eef2f8;--muted:#aeb7ca;--border:#25324f;--ok:#4fd39a;--bad:#ff8a75;--accent:#5b9bff}}}}
*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:16px;
font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--text)}}
main{{width:100%;max-width:440px;background:var(--card);border:1px solid var(--border);border-radius:20px;
padding:32px 24px;text-align:center;box-shadow:0 12px 40px rgba(14,26,51,.08)}}
.logo{{width:56px;height:56px;display:block;margin:0 auto 8px}}
.badge{{width:44px;height:44px;border-radius:50%;padding:8px;margin:8px auto 4px;display:block}}
.ok{{color:#fff;background:var(--ok)}}.bad{{color:#fff;background:var(--bad)}}
.avatar{{width:56px;height:56px;border-radius:50%;display:block;margin:12px auto 0;border:2px solid var(--border)}}
h1{{font-size:24px;font-weight:600;margin:12px 0 8px}}p{{color:var(--muted);line-height:1.55;margin:8px 0}}
p b{{color:var(--text)}}.detail{{font-size:13px;background:var(--bg);border-radius:10px;padding:8px 12px}}
.btn{{display:inline-block;margin-top:12px;padding:10px 18px;border-radius:999px;background:var(--accent);color:#fff;
text-decoration:none;font-weight:600}}.btn:focus-visible{{outline:3px solid var(--text);outline-offset:2px}}
.muted{{font-size:12.5px}}
@media (prefers-reduced-motion:no-preference){{main{{animation:pop .35s ease-out}}@keyframes pop{{from{{opacity:0;transform:translateY(8px)}}}}}}
</style></head><body><main role="main" aria-live="polite">
<svg class="logo" viewBox="0 0 64 64" aria-hidden="true"><defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#6366F1"/><stop offset=".5" stop-color="#A855F7"/><stop offset="1" stop-color="#EC4899"/></linearGradient></defs>
<rect x="2" y="2" width="60" height="60" rx="15" fill="url(#lg)"/>
<path fill="#fff" d="{_CS_C}"/><path fill="#fff" d="{_CS_S}"/></svg>
{icon}{avatar}<h1>{escape(title)}</h1><p>{body}</p>{extra}{hint}
</main><script>{close_js}</script></body></html>"""
