"""What starts with Windows: Ollama (config `ollama_autostart`) and ClipShift itself, quietly in the
tray (config `start_with_windows`, 1.2.98: a "ClipShift.lnk" in the Startup folder that runs
`cli.py launch --tray --hidden`).

Ollama: keep it from starting with Windows unless the user wants it.

The Ollama installer, and every Ollama update, puts "Ollama.lnk" into the user's Startup
folder, so the Ollama server runs from boot. ClipShift starts Ollama itself when it needs it
(and stops it with itself), so by default the shortcut is moved to
~/.sharkyclips/disabled-startup/. Turning the setting on moves it back.

Windows only; elsewhere these functions do nothing.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import config

LINK = "Ollama.lnk"


def startup_dir() -> Path | None:
    if os.environ.get("SHARKYCLIPS_STARTUP_DIR"):  # tests: never the real Startup folder
        return Path(os.environ["SHARKYCLIPS_STARTUP_DIR"])
    if os.name != "nt":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def backup_dir() -> Path:
    return config.config_dir() / "disabled-startup"


def ollama_autostart_enabled() -> bool | None:
    """Whether Ollama starts with Windows right now (None: not Windows / Ollama not installed)."""
    d = startup_dir()
    if d is None:
        return None
    if (d / LINK).is_file():
        return True
    return False if (backup_dir() / LINK).is_file() else None


def apply_ollama_autostart(enabled: bool | None = None) -> bool | None:
    """Make the Startup folder match the setting. Returns the resulting state."""
    d = startup_dir()
    if d is None:
        return None
    if enabled is None:
        enabled = bool(config.get("ollama_autostart"))
    live, saved = d / LINK, backup_dir() / LINK
    try:
        if not enabled and live.is_file():
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(live), str(saved))  # (replaces an older backup)
        elif enabled and not live.is_file() and saved.is_file():
            shutil.move(str(saved), str(live))
    except OSError:
        pass
    return ollama_autostart_enabled()


APP_LINK = "ClipShift.lnk"


def app_autostart_enabled() -> bool | None:
    """Does ClipShift start with Windows (None: not Windows)?"""
    d = startup_dir()
    if d is None:
        return None
    return (d / APP_LINK).is_file()


def app_launch_command() -> tuple[Path, str, Path]:
    """(program, arguments, working folder) of the quiet start: pythonw (no console) + cli.py."""
    import sys

    root = Path(__file__).resolve().parents[2]
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    prog = pyw if pyw.is_file() else exe
    return prog, f'"{root / "backend" / "cli.py"}" launch --tray --hidden', root


def apply_app_autostart(enabled: bool | None = None) -> bool | None:
    """Make the Startup folder match `start_with_windows`. Returns the resulting state. Only
    ClipShift' own shortcut is ever written or removed (moved to the settings folder's backup)."""
    d = startup_dir()
    if d is None:
        return None
    if enabled is None:
        enabled = bool(config.get("start_with_windows"))
    link = d / APP_LINK
    try:
        if not enabled:
            if link.is_file():
                saved = backup_dir() / APP_LINK
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(link), str(saved))  # never a delete: the backup replaces an older one
        else:
            d.mkdir(parents=True, exist_ok=True)
            _write_link(link)
    except OSError:
        pass
    return app_autostart_enabled()


def _write_link(link: Path) -> None:
    prog, args, cwd = app_launch_command()
    if os.name != "nt" or os.environ.get("SHARKYCLIPS_STARTUP_DIR"):
        # tests / elsewhere: a plain text stand-in with the same command (what Windows would run)
        link.write_text(f"{prog} {args}\n", encoding="utf-8")
        return
    import subprocess

    from . import procs

    # paths go in as environment variables, never pasted into the script (1.2.52)
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SC_LNK); "
              "$s.TargetPath = $env:SC_PROG; $s.Arguments = $env:SC_ARGS; $s.WorkingDirectory = $env:SC_CWD; "
              "$s.WindowStyle = 7; $s.Description = 'ClipShift (tray)'; $s.Save()")
    env = {**os.environ, "SC_LNK": str(link), "SC_PROG": str(prog), "SC_ARGS": args, "SC_CWD": str(cwd)}
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                   capture_output=True, timeout=30, env=env, **procs.no_window())
