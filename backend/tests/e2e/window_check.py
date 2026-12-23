"""The app window (1.2.97), checked for real on Windows: python backend/tests/e2e/window_check.py

Builds the layout fixture (frontend/scripts/layout-fixture.py: synthetic project, nothing from a real
user) in a temp folder, starts `cli.py launch` on it like the desktop shortcut does (the window, the
supervisor, the tray), and checks the window from outside with real OS input:

  * a WebView2 window (not a browser tab), our icon, the splash first; a second launch brings the
    same window back to the front (minimized -> restored), no second copy
  * links to other sites / window.open / target=_blank go to the default browser (a fake one here)
  * right-click: no "Inspect" (no menu on the page, an edit-only menu in a text box)
  * copy / paste with real Ctrl+C / Ctrl+V; the file Open dialog; Save (download) dialog
  * a file dragged from outside onto the window imports from its real path (no upload copy)
  * video + audio play, fullscreen video fills the window and comes back
  * real keys: Quick pick (<-), match timeline (N), manual clip (arrows, I)
  * light + dark at 1280x800 CSS px without sideways scroll (screenshots in --shots)
  * closing with a running job asks (Cancel / keep in background / it ends by itself when done);
    without jobs every process ends; size + position come back on the next start

Moves the real mouse and keyboard for about two minutes: don't use the PC meanwhile. The page is
driven over CDP (SHARKYCLIPS_WINDOW_CDP_PORT, test only). Exit code 0 = all checks passed.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import faulthandler
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
VERSION_NOW = (REPO / "VERSION").read_text(encoding="utf-8").strip()
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

u32 = ctypes.windll.user32 if os.name == "nt" else None
FAILS: list[str] = []


def log(msg: str) -> None:
    print(msg, flush=True)


def check(ok: bool, what: str) -> bool:
    log(f"  {'ok  ' if ok else 'FAIL'} {what}")
    if not ok:
        FAILS.append(what)
    return ok


def wait_for(what: str, fn, timeout: float = 30, every: float = 0.25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = fn()
            if v:
                return v
        except Exception:  # noqa: BLE001
            pass
        time.sleep(every)
    raise TimeoutError(f"timed out waiting for {what}")


def api(base: str, path: str, body: dict | None = None, method: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method or ("POST" if data else "GET"),
                                 headers={"Content-Type": "application/json", **_local_headers()})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8") or "null")


def _local_headers() -> dict:
    from sharkyclips.web.security import local_headers

    return local_headers()


# ------------------------------------------------------------------ OS side (Win32)

def tree(pid: int) -> set[int]:
    import psutil

    try:
        p = psutil.Process(pid)
        return {pid} | {c.pid for c in p.children(recursive=True)}
    except psutil.Error:
        return set()


def windows_of(pids: set[int], visible_only: bool = True) -> list[dict]:
    out: list[dict] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        wp = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(wp))
        if wp.value in pids and (u32.IsWindowVisible(h) or not visible_only):
            buf = ctypes.create_unicode_buffer(256)
            u32.GetWindowTextW(h, buf, 256)
            cls = ctypes.create_unicode_buffer(256)
            u32.GetClassNameW(h, cls, 256)
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            out.append({"hwnd": h, "pid": wp.value, "title": buf.value, "class": cls.value,
                        "rect": (r.left, r.top, r.right, r.bottom)})
        return True

    u32.EnumWindows(cb, 0)
    return out


def rect(h: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    u32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def to_front(h: int) -> None:
    # any input lets a background process take the foreground; never a lone Alt: that puts the
    # window into keyboard menu mode, which holds the page (and CDP) until Esc or a click
    u32.keybd_event(0x10, 0, 0, 0)
    u32.keybd_event(0x10, 0, 2, 0)
    u32.ShowWindow(h, 9)
    u32.SetForegroundWindow(h)
    time.sleep(0.3)


VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "enter": 0x0D, "esc": 0x1B, "left": 0x25, "up": 0x26,
      "right": 0x27, "down": 0x28, "space": 0x20, "tab": 0x09}


def key(name: str, mods: tuple[str, ...] = ()) -> None:
    code = VK.get(name) or ord(name.upper())
    ext = 1 if name in ("left", "up", "right", "down") else 0
    sc = u32.MapVirtualKeyW  # with scan codes, like a real keyboard (the page's e.code needs them)
    for m in mods:
        u32.keybd_event(VK[m], sc(VK[m], 0), 0, 0)
    u32.keybd_event(code, sc(code, 0), ext, 0)
    u32.keybd_event(code, sc(code, 0), ext | 2, 0)
    for m in reversed(mods):
        u32.keybd_event(VK[m], sc(VK[m], 0), 2, 0)
    time.sleep(0.08)


def type_text(text: str) -> None:
    class KI(ctypes.Structure):
        _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KI), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wt.DWORD), ("u", _U)]

    for ch in text:
        for flags in (0x4, 0x4 | 0x2):  # KEYEVENTF_UNICODE, + KEYUP
            inp = INPUT(type=1)
            inp.ki = KI(0, ord(ch), flags, 0, 0)
            u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.01)


def click(x: int, y: int, right: bool = False) -> None:
    u32.SetCursorPos(x, y)
    time.sleep(0.05)
    down, up = (0x8, 0x10) if right else (0x2, 0x4)
    u32.mouse_event(down, 0, 0, 0, 0)
    u32.mouse_event(up, 0, 0, 0, 0)
    time.sleep(0.3)


def grab(box: tuple[int, int, int, int], path: Path | None = None):
    from PIL import ImageGrab

    img = ImageGrab.grab(box, all_screens=True)
    if path:
        img.save(path)
    return img


def diff(a, b) -> float:
    from PIL import ImageChops

    d = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).convert("L")
    hist = d.histogram()
    changed = sum(hist[24:])
    return changed / max(1, a.size[0] * a.size[1])


def dialog_of(pids: set[int], timeout: float = 10) -> int:
    """A standard Windows dialog (#32770) of the app (file Open / Save, the close question)."""
    return wait_for("a dialog", lambda: next((w["hwnd"] for w in windows_of(pids) if w["class"] == "#32770"), 0),
                    timeout)


def dialog_text(h: int) -> str:
    texts: list[str] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(c, _):
        buf = ctypes.create_unicode_buffer(2048)
        u32.GetWindowTextW(c, buf, 2048)
        if buf.value:
            texts.append(buf.value)
        return True

    u32.EnumChildWindows(h, cb, 0)
    return "\n".join(texts)


def press_button(h: int, button_id: int) -> None:
    u32.SendMessageW(h, 0x0111, button_id, u32.GetDlgItem(h, button_id))  # WM_COMMAND


DND_CS = r"""
using System; using System.Drawing; using System.Windows.Forms; using System.Runtime.InteropServices;
public static class ScDnd {
  [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] static extern void mouse_event(uint f, int dx, int dy, uint d, UIntPtr e);
  [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr v);
  [DllImport("user32.dll")] static extern short GetAsyncKeyState(int k);
  public static void Drop(string file, int sx, int sy, int tx, int ty) {
    try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (Exception) { }
    var f = new Form { FormBorderStyle = FormBorderStyle.None, StartPosition = FormStartPosition.Manual,
      Location = new Point(sx - 30, sy - 30), Size = new Size(60, 60), TopMost = true, ShowInTaskbar = false, BackColor = Color.OrangeRed };
    // Like a real drag source: the press on the source window starts DoDragDrop (from its own
    // MouseDown), while a second thread moves the real cursor over and lets go.
    bool started = false;
    f.MouseDown += (s, e) => {
      if (started) return;
      started = true;
      var data = new DataObject(DataFormats.FileDrop, new string[] { file });
      f.DoDragDrop(data, DragDropEffects.Copy | DragDropEffects.Link | DragDropEffects.Move);
      f.Close();
    };
    f.Shown += (s, e) => {
      var t = new System.Threading.Thread(() => {
        SetCursorPos(sx, sy); System.Threading.Thread.Sleep(300);
        mouse_event(2, 0, 0, 0, UIntPtr.Zero);
        for (int w = 0; w < 200 && !started; w++) System.Threading.Thread.Sleep(10);
        System.Threading.Thread.Sleep(300);
        for (int i = 1; i <= 40; i++) { SetCursorPos(sx + (tx - sx) * i / 40, sy + (ty - sy) * i / 40);
          mouse_event(1, 0, 0, 0, UIntPtr.Zero); System.Threading.Thread.Sleep(25); }
        System.Threading.Thread.Sleep(500);
        mouse_event(4, 0, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(1500);
        if (!started) f.Invoke(new Action(() => f.Close()));
      });
      t.IsBackground = true;
      t.Start();
    };
    Application.Run(f);
  }
}
"""


def drag_file(file: Path, src: tuple[int, int], dst: tuple[int, int]) -> int:
    script = ("Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition $env:SC_CS; "
              "[ScDnd]::Drop($env:SC_FILE, [int]$env:SC_SX, [int]$env:SC_SY, [int]$env:SC_TX, [int]$env:SC_TY)")
    env = {**os.environ, "SC_CS": DND_CS, "SC_FILE": str(file), "SC_SX": str(src[0]), "SC_SY": str(src[1]),
           "SC_TX": str(dst[0]), "SC_TY": str(dst[1])}
    return subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", script], env=env, timeout=60).returncode


# ------------------------------------------------------------------ the run

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", default="", help="folder for screenshots (default: the temp folder)")
    ap.add_argument("--keep", action="store_true", help="keep the temp folder")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    faulthandler.dump_traceback_later(780, exit=False)  # a hang shows where it stuck
    if os.name != "nt":
        log("window_check runs on Windows only (WebView2)")
        return 0
    u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    sys.path.insert(0, str(REPO / "scripts"))
    import game_guard  # CLAUDE.md rule 5

    if game_guard.check("the app window check") != 0:
        return 3
    from safe_delete import safe_rmtree

    root = Path(tempfile.mkdtemp(prefix="sharkyclips-window-"))
    shots = Path(args.shots) if args.shots else root / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    fx = root / "fx"
    r = subprocess.run([sys.executable, str(REPO / "frontend/scripts/layout-fixture.py"), str(fx)],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    if r.returncode != 0:
        log(r.stdout + r.stderr)
        return 2
    project = r.stdout.strip().splitlines()[-1].strip()
    home = fx / "home"
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    cfg.update(ui_language="tr", onboarding_done=True, seen_version=VERSION_NOW, updates_seen=VERSION_NOW, launcher_version=3,
               window_geometry=None,
               # the owner's own apps (a video in Chrome, a busy PC) must not hold the test's jobs
               perf_pause_video=False, perf_pause_fullscreen=False, perf_pause_busy=False)
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    os.environ["SHARKYCLIPS_HOME"] = str(home)  # this process: the same api token / settings
    opened = root / "opened_urls.txt"
    fake = root / "fake_browser.bat"
    (root / "fake_browser.py").write_text(
        "import sys,time,pathlib\npathlib.Path(sys.argv[0]).with_name('opened_urls.txt').open('a',encoding='utf-8')"
        ".write(' '.join(sys.argv[1:])+'\\n')\n", encoding="utf-8")
    fake.write_text(f'@echo off\r\n"{sys.executable}" "%~dp0fake_browser.py" "%~1"\r\n', encoding="utf-8")
    cdp = 9333
    env = {**os.environ, "SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1",
           "SHARKYCLIPS_DOWNLOADS": str(fx / "downloads"), "SHARKYCLIPS_QUEUE_HOME": str(fx / "queue"),
           "SHARKYCLIPS_LIVE_LOOP": "0", "SHARKYCLIPS_LOL_EVENTS": "0", "SHARKYCLIPS_LOL_DEFAULT_PORT": "0",
           "SHARKYCLIPS_PUBLISH_LOOP": "0", "SHARKYCLIPS_NO_BLEEP_CHECK": "1", "SHARKYCLIPS_NO_CPU_CHECK": "1",
           "SHARKYCLIPS_YTDLP_AUTOUPDATE": "0", "SHARKYCLIPS_VOD_CAPTURE": "0", "SHARKYCLIPS_NO_UPDATE_CHECK": "1",
           "SHARKYCLIPS_TEST_JOBS": "1", "SHARKYCLIPS_WINDOW_CDP_PORT": str(cdp), "BROWSER": str(fake),
           "SHARKYCLIPS_SHARED_CLIENT": str(root / "none.json")}
    env.pop("SHARKYCLIPS_SUPERVISED", None)
    env.pop("SHARKYCLIPS_WINDOW", None)
    pythonw = str(Path(sys.executable).with_name("pythonw.exe"))
    started: list[int] = []

    def launch() -> int:
        p = subprocess.Popen([pythonw, str(BACKEND / "cli.py"), "launch"], env=env, cwd=str(REPO))
        started.append(p.pid)
        return p.pid

    def state() -> dict:
        try:
            return json.loads((home / "window.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def main_window(pid: int) -> int:
        return next((w["hwnd"] for w in windows_of(tree(pid)) if w["title"] == "ClipShift"
                     and w["class"].startswith("WindowsForms")), 0)

    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    try:
        # ---------------------------------------------------------------- start, splash, window
        log("start (like the desktop shortcut)")
        launcher = launch()
        hwnd = wait_for("the app window", lambda: main_window(launcher), 60)
        st = wait_for("window.json", lambda: state() if state().get("mode") == "window" else None, 30)
        base = f"http://localhost:{st['app_port']}"
        check(st.get("engine") == "edgechromium", f"WebView2 window (engine {st.get('engine')})")
        seen_urls: list[str] = []

        def targets() -> list[str]:
            with urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json", timeout=2) as r:
                urls = [t["url"] for t in json.loads(r.read().decode()) if t.get("type") == "page"]
            seen_urls.extend(u for u in urls if u not in seen_urls)
            return urls

        wait_for("the app page", lambda: any(u.startswith(base) for u in targets()), 60, 0.1)
        check(any("splash.html" in u for u in seen_urls) or any("splash=done" in u for u in seen_urls),
              f"the launch splash ran in the window ({', '.join(u[:50] for u in seen_urls)})")
        browser = wait_for("CDP", lambda: pw.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp}"), 30, 1)
        # Playwright takes over downloads when it connects (saves them itself, no Save dialog):
        # give them back to WebView2, so the app's own Save dialog is what gets tested
        browser.new_browser_cdp_session().send("Browser.setDownloadBehavior", {"behavior": "default"})
        page = wait_for("the page", lambda: next((p for c in browser.contexts for p in c.pages if p.url.startswith(base)), None))
        page.wait_for_load_state("load")
        wait_for("the UI", lambda: page.evaluate("!!document.querySelector('#root > *')"), 30)
        check(page.evaluate("'pywebview' in window"), "the page runs in the app window (pywebview), not a browser tab")
        icon = u32.SendMessageW(hwnd, 0x007F, 1, 0) or u32.GetClassLongPtrW(hwnd, -14)  # WM_GETICON / GCLP_HICON
        check(bool(icon), "the window has its icon")
        check(not opened.exists(), "no browser was opened at start")
        # a file dropped right after the start (the window began on the file:// splash)
        page.evaluate("""() => { window.__probe = [];
          addEventListener('dragenter', () => __probe.push('enter'), true);
          addEventListener('drop', e => __probe.push('drop:' + [...e.dataTransfer.files].map(f => f.name)), true); }""")
        (fx / "probe.txt").write_text("probe", encoding="utf-8")
        wr0 = rect(hwnd)
        to_front(hwnd)
        drag_file(fx / "probe.txt", (wr0[0] - 60 if wr0[0] > 80 else wr0[2] + 60, wr0[1] + 200),
                  ((wr0[0] + wr0[2]) // 2, (wr0[1] + wr0[3]) // 2))
        time.sleep(1)
        probe = page.evaluate("window.__probe")
        check("drop:probe.txt" in probe, f"a file dragged in right after the start reaches the page ({probe[-1:]})")

        # ---------------------------------------------------------------- single instance
        log("second launch")
        u32.ShowWindow(hwnd, 6)  # minimize
        time.sleep(0.6)
        second = launch()
        wait_for("second launcher ends", lambda: subprocess.run(["tasklist", "/FI", f"PID eq {second}"],
                                                                 capture_output=True, text=True).stdout.count(str(second)) == 0, 40)
        time.sleep(1.0)
        check(not u32.IsIconic(hwnd), "the second launch restored the minimized window")
        check(u32.GetForegroundWindow() == hwnd, "and brought it to the front")
        check(len([w for w in windows_of(tree(launcher)) if w["title"] == "ClipShift"]) == 1, "still one window")

        # ---------------------------------------------------------------- external links
        log("links to other sites")
        page.evaluate("""() => {
          for (const [id, href, target] of [['x1', 'https://github.com/utkualsir/sharkyclips', '_blank'],
                                            ['x2', 'https://example.com/help', '']]) {
            const a = document.createElement('a'); a.id = id; a.href = href; if (target) a.target = target;
            a.textContent = id; a.style.cssText = 'position:fixed;left:10px;top:' + (id === 'x1' ? 120 : 160) + 'px;z-index:99999';
            document.body.appendChild(a);
          }}""")
        before = page.url
        page.evaluate("document.getElementById('x1').click()")
        time.sleep(0.5)
        page.evaluate("document.getElementById('x2').click()")
        time.sleep(0.5)
        page.evaluate("window.open('https://example.org/popup', '_blank')")
        got = wait_for("the fake browser", lambda: opened.read_text(encoding="utf-8") if opened.exists()
                       and opened.read_text(encoding="utf-8").count("\n") >= 3 else None, 20)
        check(all(u in got for u in ("github.com/utkualsir/sharkyclips", "example.com/help", "example.org/popup")),
              "target=_blank, a plain link and window.open all went to the default browser")
        check(page.url == before, "the app window stayed on ClipShift")
        page.evaluate("document.getElementById('x1').remove(); document.getElementById('x2').remove()")

        # ---------------------------------------------------------------- input: copy / paste, menus
        log("keyboard + mouse")
        to_front(hwnd)
        page.evaluate("""() => {
          for (const id of ['in1', 'in2']) { const i = document.createElement('input'); i.id = id;
            i.style.cssText = 'position:fixed;left:20px;top:' + (id === 'in1' ? 200 : 240) + 'px;width:200px;z-index:99999';
            document.body.appendChild(i); } }""")
        dpr = page.evaluate("devicePixelRatio")
        cx, cy = _client_origin(hwnd)

        def screen_of(sel: str) -> tuple[int, int]:
            b = json.loads(page.evaluate(f"JSON.stringify(document.querySelector({json.dumps(sel)}).getBoundingClientRect())"))
            return int(cx + (b["x"] + b["width"] / 2) * dpr), int(cy + (b["y"] + b["height"] / 2) * dpr)

        click(*screen_of("#in1"))
        type_text("ClipShift 1.2.97 ğüş")
        key("a", ("ctrl",))
        key("c", ("ctrl",))
        click(*screen_of("#in2"))
        key("v", ("ctrl",))
        time.sleep(0.3)
        check(page.evaluate("document.getElementById('in2').value") == "ClipShift 1.2.97 ğüş",
              "real Ctrl+A / Ctrl+C / Ctrl+V copy and paste text (Turkish letters too)")
        # right-click: nothing on the page itself, an edit-only menu in a text box (screenshot)
        wr = rect(hwnd)
        area = (wr[0] + (wr[2] - wr[0]) // 2 - 200, wr[1] + (wr[3] - wr[1]) // 2 - 150,
                wr[0] + (wr[2] - wr[0]) // 2 + 200, wr[1] + (wr[3] - wr[1]) // 2 + 150)
        pre = grab(area)
        click(area[0] + 200, area[1] + 150, right=True)
        time.sleep(0.6)
        post = grab(area, shots / "rightclick-page.png")
        check(diff(pre, post) < 0.02, "right-click on the page: no browser menu (no Inspect, no Back/Reload)")
        key("esc")
        x, y = screen_of("#in2")
        click(x, y, right=True)
        time.sleep(0.6)
        grab((x - 20, y - 20, x + 560, y + 700), shots / "rightclick-textbox.png")
        key("esc")
        page.evaluate("document.getElementById('in1').remove(); document.getElementById('in2').remove()")

        # ---------------------------------------------------------------- dialogs: Open, Save
        log("file dialogs")
        sample = fx / "dl-sample.txt"
        sample.write_text("hello", encoding="utf-8")
        page.evaluate("""() => { const i = document.createElement('input'); i.type = 'file'; i.id = 'fp';
          i.style.cssText = 'position:fixed;left:20px;top:200px;z-index:99999'; document.body.appendChild(i); }""")
        click(*screen_of("#fp"))
        dlg = dialog_of(tree(launcher), 15)
        to_front(dlg)
        type_text(str(sample))
        key("enter")
        wait_for("file picked", lambda: page.evaluate("document.getElementById('fp').files.length") == 1, 15)
        check(page.evaluate("document.getElementById('fp').files[0].name") == "dl-sample.txt",
              "the native Open dialog picks a file")
        page.evaluate("document.getElementById('fp').remove()")
        saved = fx / "saved-icon.svg"
        page.evaluate("""() => { const a = document.createElement('a'); a.id = 'dl'; a.href = '/favicon.svg';
          a.download = 'icon.svg'; a.textContent = 'dl'; a.style.cssText = 'position:fixed;left:20px;top:200px;z-index:99999';
          document.body.appendChild(a); }""")
        to_front(hwnd)
        click(*screen_of("#dl"))
        try:
            dlg = dialog_of(tree(launcher), 6)
        except TimeoutError:
            log("  (no Save dialog after the real click: clicking the link from the page)")
            page.evaluate("document.getElementById('dl').click()")
            dlg = dialog_of(tree(launcher), 15)
        to_front(dlg)
        key("a", ("ctrl",))
        type_text(str(saved))
        key("enter")
        wait_for("download saved", lambda: saved.is_file() and saved.stat().st_size > 50, 20)
        check(saved.is_file(), "a download asks where to save (Save dialog) and saves the file")
        page.evaluate("document.getElementById('dl').remove()")

        # ---------------------------------------------------------------- video, audio, fullscreen
        log("video + fullscreen")
        page.goto(f"{base}/#/p/{project}")
        page.wait_for_selector(".share-grid", timeout=30000)
        page.evaluate("""async () => { const v = document.createElement('video'); v.id = 'vt';
          v.src = '/api/projects/' + location.hash.split('/')[2] + '/media/source'; v.controls = true;
          v.style.cssText = 'position:fixed;left:20px;top:120px;width:320px;z-index:99999'; document.body.appendChild(v); }""")
        click(*screen_of("#vt"))
        page.evaluate("document.getElementById('vt').play()")
        time.sleep(2.5)
        v = page.evaluate("(() => { const v = document.getElementById('vt'); return {t: v.currentTime, err: v.error && v.error.code,"
                          " audio: v.webkitAudioDecodedByteCount || 0, video: v.webkitVideoDecodedByteCount || 0} })()")
        check(v["t"] > 0.8 and not v["err"] and v["video"] > 0, f"video plays in the window ({v['t']:.1f} s)")
        check(v["audio"] > 0, f"its sound is decoded ({v['audio']} bytes)")
        normal = rect(hwnd)
        page.evaluate("document.getElementById('vt').requestFullscreen()")
        time.sleep(1.5)
        mon = _monitor_rect(hwnd)
        check(rect(hwnd) == mon, f"fullscreen video fills the screen ({rect(hwnd)} vs {mon})")
        key("esc")
        time.sleep(1.5)
        check(rect(hwnd) == normal, "Esc brings the window back to its size")
        page.evaluate("document.getElementById('vt').pause(); document.getElementById('vt').remove()")

        # ---------------------------------------------------------------- real keys in the app
        log("shortcuts with real keys")
        to_front(hwnd)
        page.locator('[data-testid="share-more"]').click()  # 1.2.102: Quick pick is in the "More" menu
        page.locator('[data-testid="swipe-open"]').click()
        page.wait_for_selector(".swp-card.depth-0", timeout=15000)
        count = lambda: page.locator('[data-testid="swipe-count"]').inner_text()  # noqa: E731
        c0 = count()
        key("left")
        time.sleep(0.8)
        check(count() != c0, f"Quick pick: real <- skips a clip ({c0.strip()} -> {count().strip()})")
        key("esc")
        time.sleep(0.5)
        page.evaluate("document.querySelector('[data-testid=\"ez-match-fold\"]').open = true")  # 1.2.102: folded
        page.wait_for_selector('[data-testid="match-timeline"] [data-testid="tl-strip"]', timeout=30000)
        page.locator('[data-testid="match-timeline"]').scroll_into_view_if_needed()
        page.locator(".lane-game .mtl-mark").first.focus()
        live0 = page.locator('[data-testid="tl-live"]').text_content()
        key("n")
        time.sleep(0.5)
        check(page.locator('[data-testid="tl-live"]').text_content() != live0, "match timeline: real N jumps to the next event")
        page.locator('[data-testid="share-more"]').click()
        page.locator('[data-testid="ce-new"]').first.click()
        page.wait_for_selector('[data-testid="ce-handle-end"]', timeout=20000)
        page.wait_for_function("(document.querySelector('.ce-src')?.readyState ?? 0) >= 1", timeout=30000)
        click(*screen_of(".ce-lede"))
        for _ in range(3):
            key("right")
        t3 = page.evaluate("document.querySelector('.ce-src').currentTime")
        check(abs(t3 - 3) < 0.1, f"manual clip: real -> x3 moves to 3 s ({t3:.2f})")
        page.evaluate("window.__keys = []; addEventListener('keydown', e => __keys.push(e.key + '/' + e.code), true)")
        key("i")
        time.sleep(0.3)
        start_val = page.locator('[data-testid="ce-start"]').input_value()
        check(start_val == "0:03.0", f"manual clip: real I sets the start ({start_val}, keys {page.evaluate('__keys')})")
        key("esc")
        time.sleep(0.5)

        # ---------------------------------------------------------------- themes at 1280x800
        log("light / dark at 1280x800")
        _set_client_css_size(hwnd, page, 1280, 800)
        size = page.evaluate("[innerWidth, innerHeight]")
        check(abs(size[0] - 1280) <= 2 and abs(size[1] - 800) <= 2, f"the window shows 1280x800 CSS px ({size})")
        for theme in ("light", "dark"):
            page.evaluate(f"localStorage.setItem('cf-theme', '{theme}')")
            page.goto(f"{base}/#/p/{project}")
            page.reload()
            page.wait_for_selector(".share-grid", timeout=30000)
            time.sleep(1.0)
            grab(rect(hwnd), shots / f"window-{theme}-1280x800.png")
            side = page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
            check(not side, f"{theme}: no sideways scroll at 1280 px")
        dpi = u32.GetDpiForWindow(hwnd)
        log(f"  (this monitor runs at {round(dpi / 96 * 100)} % scaling)")

        # ---------------------------------------------------------------- drag a file in from outside
        log("drag a video file from outside onto the window")
        to_front(hwnd)
        page.goto(f"{base}/#/")
        time.sleep(1.5)
        video = next((p for p in (fx / "ws").rglob("*.mp4")), None) or next(fx.rglob("*.mp4"), None)
        drop_src = fx / "dropped clip.mp4"
        if video:
            drop_src.write_bytes(video.read_bytes())
        jobs_before = {j["id"] for j in api(base, "/api/jobs")}
        page.evaluate("""() => { window.__drops = [];
          addEventListener('drop', e => __drops.push([...e.dataTransfer.files].map(f => f.name + ':' + f.type)), true);
          const o = window.__scDropped; window.__scDropped = (f) => { __drops.push('path:' + JSON.stringify(f)); o && o(f); }; }""")
        wr = rect(hwnd)
        to_front(hwnd)
        target = ((wr[0] + wr[2]) // 2, (wr[1] + wr[3]) // 2)
        under = u32.GetAncestor(u32.WindowFromPoint(wt.POINT(*target)), 2)  # GA_ROOT
        log(f"  under the drop point: {'the app window' if under == hwnd else f'another window {under}'}; "
            f"foreground {'app' if u32.GetForegroundWindow() == hwnd else u32.GetForegroundWindow()}")
        rc = drag_file(drop_src, (wr[0] - 60 if wr[0] > 80 else wr[2] + 60, wr[1] + 200),
                       ((wr[0] + wr[2]) // 2, (wr[1] + wr[3]) // 2))
        job = None
        try:
            job = wait_for("the import job", lambda: next((j for j in api(base, "/api/jobs")
                                                          if j["id"] not in jobs_before and j["kind"] == "import"), None), 20)
        except TimeoutError:
            pass
        uploads = list((fx / "ws").rglob("_uploads/*")) if (fx / "ws").exists() else []
        if not check(rc == 0 and job is not None, "dropping a file from Explorer starts an import"):
            log(f"  drag helper exit {rc}; uploads {uploads}; jobs {[j['kind'] for j in api(base, '/api/jobs')]}; "
                f"rect {wr}; page drops {page.evaluate('window.__drops')}")
            logf = home / "logs" / "sharkyclips.log"
            if logf.exists():
                log("\n".join(ln for ln in logf.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
                               if any(w in ln.lower() for w in ("drop", "import", "easy/projects", "error")))[-3000:])
            log("  page: " + page.evaluate("(document.querySelector('[role=alert]')||document.body).innerText.slice(0, 400)"))
        if job:
            if not check(not uploads and "dropped clip.mp4" in json.dumps(job),
                         "it opens the file from its real path (no upload copy)"):
                log(f"  uploads {uploads}; job {json.dumps(job)[:600]}")
                log("  governor: " + json.dumps(api(base, "/api/governor"))[:1500])
                log(f"  page drops {page.evaluate('window.__drops')}")
                log("  page handlers: " + json.dumps(page.evaluate(
                    "[!!window.pywebview, Object.keys((window.pywebview||{})._eventHandlers||{}).length, location.href]")))
                try:
                    from sharkyclips import sysmon
                    mon = sysmon.Monitor()
                    mon.sample(set())
                    time.sleep(1.5)
                    smp = mon.sample(set())
                    log(f"  sysmon: video_apps {sorted(smp.video_apps)}, front {smp.user.fg_name!r} {smp.user.fg_title!r}")
                except Exception as exc:  # noqa: BLE001
                    log(f"  sysmon failed: {exc!r}")
                wl = home / "logs" / "window.log"
                if wl.exists():
                    log("  window.log: " + " | ".join(wl.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]))
            try:
                api(base, f"/api/jobs/{job['id']}/cancel", {})
            except Exception:  # noqa: BLE001
                pass

        # ---------------------------------------------------------------- closing with a running job
        log("close while a job runs")
        to_front(hwnd)
        api(base, "/api/test/sleep-job", {"seconds": 25})
        time.sleep(1.0)
        u32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE (the X)
        dlg = dialog_of(tree(launcher), 15)
        txt = dialog_text(dlg)
        check("arka planda" in txt, "closing with a running job asks first")
        press_button(dlg, 2)  # Cancel: back to the app
        time.sleep(1.0)
        check(u32.IsWindowVisible(hwnd) and main_window(launcher) == hwnd, "Cancel keeps the window open")
        u32.PostMessageW(hwnd, 0x0010, 0, 0)
        dlg = dialog_of(tree(launcher), 15)
        press_button(dlg, 6)  # Yes: keep running in the background
        time.sleep(1.5)
        check(not u32.IsWindowVisible(hwnd), "Yes hides the window (keeps working in the background)")
        check(api(base, "/api/app").get("version") is not None, "the server keeps running")
        relaunch = launch()
        wait_for("the window back", lambda: u32.IsWindowVisible(hwnd), 30)
        check(True, "the shortcut brings the hidden window back")
        _ = relaunch
        u32.PostMessageW(hwnd, 0x0010, 0, 0)
        dlg = dialog_of(tree(launcher), 15)
        press_button(dlg, 6)
        time.sleep(1.0)
        procs_before = tree(launcher)
        wait_for("the job ends and ClipShift closes by itself", lambda: not tree(launcher), 90, 1)
        check(not tree(launcher), "when the job finished, ClipShift closed by itself")
        import psutil

        check(not [p for p in procs_before if psutil.pid_exists(p)], "every ClipShift process ended (also WebView2)")

        # ---------------------------------------------------------------- size + position remembered
        log("size + position")
        launcher = launch()
        hwnd = wait_for("the app window", lambda: main_window(launcher), 60)
        time.sleep(2.0)
        u32.ShowWindow(hwnd, 9)
        u32.SetWindowPos(hwnd, 0, 120, 90, 1500, 950, 0x0004)
        time.sleep(1.0)
        want = rect(hwnd)
        u32.PostMessageW(hwnd, 0x0010, 0, 0)  # no jobs: closes at once
        wait_for("closed", lambda: not tree(launcher), 40, 0.5)
        check(not tree(launcher), "closing without jobs ends everything at once")
        launcher = launch()
        hwnd = wait_for("the app window", lambda: main_window(launcher), 60)
        time.sleep(2.0)
        got_r = rect(hwnd)
        check(all(abs(a - b) <= 16 for a, b in zip(got_r, want)), f"size + position come back ({got_r} vs {want})")
        u32.PostMessageW(hwnd, 0x0010, 0, 0)
        wait_for("closed", lambda: not tree(launcher), 40, 0.5)

        # ---------------------------------------------------------------- no WebView2 on the PC
        log("no WebView2 (browser fallback)")
        opened.unlink(missing_ok=True)
        env["SHARKYCLIPS_FAKE_NO_WEBVIEW2"] = "1"
        launcher = launch()
        del env["SHARKYCLIPS_FAKE_NO_WEBVIEW2"]
        st = wait_for("window.json says browser", lambda: state() if state().get("mode") == "browser" else None, 60)
        check(st.get("reason") == "no_webview2", f"it falls back to the browser and says why ({st.get('reason')})")
        got = wait_for("the browser was opened", lambda: opened.read_text(encoding="utf-8") if opened.exists() else None, 60)
        check("splash" in got or "localhost" in got or "127.0.0.1" in got, "ClipShift opened in the default browser")
        srv = wait_for("server", lambda: (lambda s: f"http://127.0.0.1:{s['port']}")(
            json.loads((home / "server.json").read_text(encoding="utf-8"))), 60)
        win = wait_for("app state", lambda: api(srv, "/api/app").get("window"), 60)
        check(win.get("reason") == "no_webview2", "the page gets the reason for its note (get WebView2)")
        check(not main_window(launcher), "no app window without WebView2")
        try:
            req = urllib.request.Request(srv + "/api/quit", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json", "x-sharkyclips": "quit",
                                                  **_local_headers()})
            urllib.request.urlopen(req, timeout=10).read()
        except Exception:  # noqa: BLE001
            pass
        wait_for("closed", lambda: not tree(launcher), 40, 0.5)
    finally:
        try:
            pw.stop()
        except Exception:  # noqa: BLE001
            pass
        import psutil

        for pid in started:  # only the launchers this check started and their children (CLAUDE.md rule 6)
            for p in sorted(tree(pid), reverse=True):
                try:
                    psutil.Process(p).kill()
                except psutil.Error:
                    pass
        log(f"screenshots: {shots}")
        if not args.keep and not args.shots:
            time.sleep(1.0)
            try:
                safe_rmtree(root)
            except Exception as exc:  # noqa: BLE001
                log(f"temp folder kept ({exc})")
    log("PASS" if not FAILS else f"FAILED: {len(FAILS)} check(s)")
    return 0 if not FAILS else 1


def _client_origin(h: int) -> tuple[int, int]:
    pt = wt.POINT(0, 0)
    u32.ClientToScreen(h, ctypes.byref(pt))
    return pt.x, pt.y


def _monitor_rect(h: int) -> tuple[int, int, int, int]:
    class MI(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

    m = u32.MonitorFromWindow(h, 2)
    mi = MI(cbSize=ctypes.sizeof(MI))
    u32.GetMonitorInfoW(m, ctypes.byref(mi))
    r = mi.rcMonitor
    return r.left, r.top, r.right, r.bottom


def _set_client_css_size(h: int, page, w: int, hh: int) -> None:
    for _ in range(3):
        iw, ih = page.evaluate("[innerWidth, innerHeight]")
        dpr = page.evaluate("devicePixelRatio")
        left, top, right, bottom = rect(h)
        u32.SetWindowPos(h, 0, left, top, int(right - left + (w - iw) * dpr), int(bottom - top + (hh - ih) * dpr), 0x0004)
        time.sleep(0.8)


if __name__ == "__main__":
    sys.exit(main())
