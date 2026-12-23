"""Send feedback / Report a bug (1.2.74).

The UI opens a pre-filled GitHub issue form in the browser (frontend/src/feedback.ts). The only
facts ClipShift fills in are the app version and a short system label such as
"Windows 11 (AMD64, build 26100)": no user name, computer name, paths, hardware serials or logs.
Nothing is sent by the app itself; the person reads and submits the form on GitHub.
"""

from __future__ import annotations

import platform
import re
import sys
from pathlib import Path

REPO_URL = "https://github.com/utkualsir/sharkyclips"


def _linux_name(os_release: Path = Path("/etc/os-release")) -> str:
    try:
        text = os_release.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "Linux"
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', text, re.M)
    return m.group(1).strip()[:60] if m else "Linux"


def system_label() -> str:
    """A short, non-identifying description of the operating system."""
    machine = (platform.machine() or "").strip()[:16]
    if sys.platform == "win32":
        try:
            build = int(sys.getwindowsversion().build)  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            build = 0
        name = "Windows 11" if build >= 22000 else "Windows 10" if build >= 10240 else "Windows"
        bits = ", ".join(x for x in (machine, f"build {build}" if build else "") if x)
        return f"{name} ({bits})" if bits else name
    if sys.platform == "darwin":
        ver = platform.mac_ver()[0] or ""
        return f"macOS {ver} ({machine})".replace("  ", " ").replace(" ()", "")
    name = _linux_name()
    return f"{name} ({machine})" if machine else name


# ------------------------------------------------- 1.2.95: what a bug report carries by itself

LOG_LINES = 25
_URL = re.compile(r"https?://[^\s\"'<>)]+", re.I)
_LONG_ID = re.compile(r"\b[A-Za-z0-9_\-]{28,}\b")
_AT_NAME = re.compile(r"(?<![\w.])@[A-Za-z0-9_.]{3,30}\b")
_PATH = re.compile(r"\b[A-Za-z]:[\\/][^\s\"'<>|]*|(?<![\w~])/(?:Users|home|mnt|media|Volumes)/[^\s\"'<>)]*")
_KEEP_HOSTS = ("127.0.0.1", "localhost")


def mask(text: str) -> str:
    """No tokens, e-mail addresses, user names, links to someone's channel or long ids: diag._anon
    (secrets via redact.py, the home folder, the Windows user name, e-mails) plus links cut to their site
    ("https://kick.com/..."), @names and long ids."""
    from .diag import _anon

    def link(m: re.Match) -> str:
        u = m.group(0)
        host = re.sub(r"^https?://", "", u, flags=re.I).split("/")[0].split("?")[0]
        if host.split(":")[0] in _KEEP_HOSTS:
            return "<local address>"
        return f"https://{host}/..." if host else "<link>"

    text = _anon(str(text or ""))
    text = _URL.sub(link, text)
    text = _PATH.sub("<path>", text)
    text = _AT_NAME.sub("@<name>", text)
    return _LONG_ID.sub("<id>", text)


def _hardware() -> str:
    parts = []
    try:
        from . import perf

        m = perf.machine()
        cpu = (platform.processor() or "").strip()[:60]
        parts.append(f"CPU: {cpu or platform.machine()} ({m.threads} threads), RAM {round(m.ram_gb)} GB")
        parts.append(f"GPU: {m.nvidia_name} {m.nvidia_vram_gb} GB" if m.nvidia_name
                     else f"GPU: {', '.join(m.igpu) if m.igpu else 'none found'}")
    except Exception as exc:  # noqa: BLE001 - the report still opens
        parts.append(f"hardware: unknown ({type(exc).__name__})")
    return "; ".join(parts)


def _source(project_id: str | None) -> dict:
    """The kind of video of the last job's project (file / YouTube / Kick / Twitch link) and, for a
    link, the download ways tried (names only: no link, no title)."""
    if not project_id:
        return {}
    try:
        from .project import project_for_id, read_json

        meta = read_json(project_for_id(project_id).meta_path)
    except Exception:  # noqa: BLE001
        return {}
    src = meta.get("source") or {}
    kind = src.get("extractor") or src.get("type") or ""
    out: dict = {"type": str(kind)[:30]} if kind else {}
    tried = [str(a.get("way") or a.get("name") or "")[:30] for a in src.get("download_attempts") or []
             if isinstance(a, dict)]
    if tried:
        out["tried"] = [t for t in tried if t]
    if src.get("download_way"):
        out["worked"] = str(src["download_way"])[:30]
    return out


def last_step(jobs: list[dict], now: float | None = None) -> dict:
    """The newest job: what it was (kind), where it stopped (stage), how it ended, when."""
    import time

    if not jobs:
        return {}
    j = max(jobs, key=lambda x: x.get("finished") or x.get("started") or x.get("created") or 0)
    at = j.get("finished") or j.get("started") or j.get("created") or 0
    out = {"kind": j.get("kind"), "stage": j.get("stage"), "status": j.get("status"),
           "minutes_ago": max(0, round(((now or time.time()) - at) / 60)) if at else None}
    err = j.get("error") or {}
    if isinstance(err, dict) and err.get("message"):
        out["error"] = mask(err["message"])[:300]
        if err.get("code"):
            out["code"] = str(err["code"])[:40]
    out["source"] = _source(j.get("project_id"))
    return out


def bug_report(jobs: list[dict]) -> dict:
    """What "Report a bug" fills into the GitHub form, shown to the person before anything is sent.
    Masked here (mask()); the person can still change it on GitHub."""
    from . import __version__
    from .diag import log_tail

    step = last_step(jobs)
    lines = []
    if step:
        when = f", {step['minutes_ago']} min ago" if step.get("minutes_ago") is not None else ""
        lines.append(f"Last step: {step.get('kind')} ({step.get('status')}"
                     f"{', at ' + str(step['stage']) if step.get('stage') else ''}{when})")
        if step.get("error"):
            lines.append(f"Error: {step['error']}" + (f" [{step['code']}]" if step.get("code") else ""))
        src = step.get("source") or {}
        if src.get("type"):
            lines.append(f"Video source: {src['type']}")
        if src.get("tried"):
            lines.append(f"Download ways tried: {', '.join(src['tried'])}"
                         + (f" (worked: {src['worked']})" if src.get("worked") else ""))
    else:
        lines.append("Last step: nothing ran since ClipShift started")
    try:  # issue #36: which project was asked for, which file was served and where it came from
        from .web import opentrace

        opened = opentrace.lines()
    except Exception:  # noqa: BLE001
        opened = []
    if opened:
        lines.append("Last opened (asked project -> file, from):")
        lines += [f"  {mask(x)[:240]}" for x in opened[-8:]]
    log = [mask(x)[:300] for x in log_tail(lines=LOG_LINES)]
    return {"version": __version__, "system": system_label(), "hardware": _hardware(),
            "details": "\n".join(lines), "log": "\n".join(log)[-3500:]}
