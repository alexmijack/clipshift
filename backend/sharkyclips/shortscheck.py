"""1.2.108: did YouTube take the upload as a Short?

Before the upload shortsfmt.ensure() makes sure of everything YouTube looks at. Afterwards this asks YouTube:
youtube.com/shorts/<id> opens for a Short (200) and sends every other video on to its normal page (a redirect
to /watch). Measured 2026-12-12 on a real channel: 44 of 44 Shorts and 63 of 63 normal videos were told apart
correctly (compared with the channel's own Shorts / Videos lists). No API units, no sign-in, only the video id.

The answer is kept in the upload history ("yt_kind": short | video) and on the clip's upload. A private or planned
video can't be asked about (404), so it waits until the video is out. Right after an upload YouTube may still be
working on it: "normal video" counts only when YouTube says it twice, at least SURE_S after the video went out;
then one calm notice. Runs in its own small thread (kick(), from the publish loop), never in front of a share.
"""

from __future__ import annotations

import os
import threading
import time
import warnings
from datetime import datetime, timezone

from . import history, youtube

SHORT_URL = "https://www.youtube.com/shorts/{id}"
FIRST_S = 60.0  # the first question this long after the video went out
SURE_S = 30 * 60.0
AGAIN_S = 10 * 60.0
MAX_TRIES = 12
PER_RUN = 3
_lock = threading.Lock()


def short_url(video_id: str) -> str:
    """The link of a Short (youtu.be / watch links open it in the normal player, where it looks like a
    normal video)."""
    return SHORT_URL.format(id=video_id)


def ask(video_id: str) -> str:
    """"short" | "video" | "unknown" (private, planned, gone, or no clear answer)."""
    real = short_url(video_id)
    try:
        # SOCS: "reject all" of YouTube's cookie question (in the EU every page first redirects to it)
        res = youtube._http().head(youtube.url(real), allow_redirects=False, timeout=8, cookies={"SOCS": "CAI"},
                                   headers={"User-Agent": "Mozilla/5.0"})
    except Exception:  # noqa: BLE001 - offline: asked again later
        return "offline"
    if res.status_code == 200:
        return "short"
    if 300 <= res.status_code < 400 and f"/watch?v={video_id}" in (res.headers.get("Location") or ""):
        return "video"
    return "unknown"


def _time(iso) -> float | None:
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return None


def _due(row: dict, now: float) -> bool:
    if row.get("platform") != "youtube" or not row.get("video_id") or row.get("private") or row.get("wide"):
        return False
    if row.get("yt_kind_sure") or int(row.get("yt_checks") or 0) >= MAX_TRIES:
        return False
    out = _time(row.get("out_at") or row.get("at"))
    if out is None or now < out + FIRST_S:
        return False
    return now >= float(row.get("yt_next") or 0)


def run(now: float | None = None, limit: int = PER_RUN) -> list[str]:
    """Ask about the uploads whose turn it is. Returns "<kind>:<video id>" for each answer."""
    now = time.time() if now is None else now
    rows = sorted((r for r in history.load()["posts"] if _due(r, now)), key=lambda r: r.get("at") or "", reverse=True)
    acts = []
    for r in rows[:limit]:
        vid = r["video_id"]
        kind = ask(vid)
        if kind == "offline":
            break
        out = _time(r.get("out_at") or r.get("at")) or now
        seen = int(r.get("yt_video_seen") or 0) + (kind == "video")
        sure = kind == "short" or (kind == "video" and seen >= 2 and now >= out + SURE_S)
        checks = int(r.get("yt_checks") or 0) + 1
        change = {"yt_checks": checks, "yt_next": now + (AGAIN_S if checks < 6 else 6 * 3600), "yt_video_seen": seen,
                  "yt_kind_sure": sure}
        if sure:
            change["yt_kind"] = kind
            change["url"] = short_url(vid) if kind == "short" else f"https://youtu.be/{vid}"
        history.patch_post(r["key"], change)
        if sure:
            _on_clip(r, kind, change["url"])
        acts.append(f"{kind}:{vid}")
    return acts


def _on_clip(row: dict, kind: str, url: str) -> None:
    try:
        from .project import get_project
        from .web import shareevents, state

        try:
            project = get_project(row["project_id"])
            state.patch_upload(project, row["clip_id"], row["video_id"], {"yt_kind": kind, "url": url})
        except Exception:  # noqa: BLE001 - the project is gone: the history still knows
            pass
        if kind == "video" and row.get("short"):
            shareevents.not_short(str(row.get("title") or row["clip_id"]), row["video_id"])
    except Exception:  # noqa: BLE001 - only a note
        pass


def enabled() -> bool:
    return os.environ.get("SHARKYCLIPS_SHORTS_CHECK") != "0"


def kick() -> bool:
    """From the publish loop: ask in the background (one thread at a time)."""
    if not enabled() or not _lock.acquire(blocking=False):
        return False

    def work() -> None:
        try:
            run()
        except Exception as exc:  # noqa: BLE001 - never more than a note
            warnings.warn(f"Shorts check: {exc!r}", stacklevel=2)
        finally:
            _lock.release()

    try:
        threading.Thread(target=work, name="sharkyclips-shorts-check", daemon=True).start()
    except BaseException:
        _lock.release()
        raise
    return True
