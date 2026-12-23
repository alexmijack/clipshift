"""1.2.68: Upload history API, the "already shared" check, the video language, one-time migrations.

GET  /api/history?q=&platform=        every shared post (date, game, clip, platform, link), newest first
GET  /api/history/project/{project}   what was shared before from this project's source video
GET  /api/history/source?fp=v1:..     1.2.69: the same, for a video that is only being imported
POST /api/history/check-path {"path"} 1.2.69: the same for a local file path (this computer only)
PUT  /api/projects/{project}/content-language  {"language": "tr"}  titles + descriptions in that
                                      language for this video (writes them again with the AI)
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Body, Request

from .. import config, history, languages
from ..errors import ClipShiftError
from ..project import read_json

router = APIRouter()


def _app():
    from . import app as appmod

    return appmod


@router.get("/api/history")
def api_history(q: str = "", platform: str | None = None, limit: int = 500) -> dict:
    return history.search(q, platform if platform in history.PLATFORM_NAMES else None, limit)


@router.get("/api/history/project/{project_id}")
def api_history_project(project_id: str) -> dict:
    return history.for_project(_app()._project(project_id))


@router.get("/api/history/source")
def api_history_source(fp: str = "") -> dict:
    return history.for_fingerprint(fp)


@router.post("/api/history/check-path")
def api_history_check_path(request: Request, body: dict | None = Body(default=None)) -> dict:
    """A path typed into the import box: fingerprint it here (like api_create, this computer only)."""
    from pathlib import Path

    from ..ingest import is_url

    src = str((body or {}).get("path") or "").strip()
    empty = {"fingerprint": None, "before": None, "before_projects": []}
    if not src or is_url(src) or not _app()._is_local(request):
        return empty
    f = Path(src).expanduser()
    if not f.is_file():
        return empty
    try:
        return history.for_fingerprint(history.fingerprint(f))
    except OSError:
        return empty


@router.put("/api/projects/{project_id}/content-language")
def api_content_language(project_id: str, body: dict | None = Body(default=None)) -> dict:
    A = _app()
    project = A._project(project_id)
    lang = str((body or {}).get("language") or "").strip()
    if languages.get(lang) is None:
        raise ClipShiftError("This language isn't available for titles.")
    meta = project.load_meta()
    if not meta:
        raise ClipShiftError("This project isn't ready yet.")
    lang = languages.get(lang).code
    meta["content_language"] = lang
    project.save_meta(meta)
    job = None
    if (project.dir / "highlights.json").is_file():  # write titles / descriptions again in that language
        # 1.2.99: only clips that are not out yet; a shared clip keeps the texts it was shared with
        from . import easy as E

        hl = read_json(project.dir / "highlights.json")
        ranks = [c["rank"] for c in hl.get("candidates") or []
                 if (c.get("publish") or {}).get("available") and not E.is_shared(project, c["id"])]
        if ranks:
            job = A.submit_analyze(project.id, lang, meta_only=True, ranks=ranks)
    return {"language": lang, "job": job.to_dict() if job is not None else None}


# ===================================================================== start-up (once, in the background)


def migrate_tiktok_manual() -> bool:
    """1.2.68: automatic TikTok (TikTok Studio driven by ClipShift) can stop at a TikTok check, so
    "by hand" is the default now. Done once; switching automatic back on stays one click."""
    if config.get("tiktok_manual_default_v1"):
        return False
    modes = dict(config.get("platform_modes") or {})
    changed = modes.get("tiktok") in ("browser", "api")
    if changed:
        modes["tiktok"] = "semi"
    config.update(platform_modes=modes, tiktok_manual_default_v1=True,
                  tiktok_was_auto=bool(changed))
    return changed


def migrate_tiktok_assist() -> bool:
    """1.2.70: the assisted upload is TikTok's default (ClipShift fills in the page in your browser,
    you click Post). Done once: "by hand" (the 1.2.68 default) becomes "assist" when a browser that
    can be filled in is installed; automatic modes and later choices stay as they are."""
    if config.get("tiktok_assist_default_v1"):
        return False
    from .. import platforms as PF

    modes = dict(config.get("platform_modes") or {})
    changed = modes.get("tiktok") in (None, "semi") and PF.assist_available()
    if changed:
        modes["tiktok"] = "assist"
    config.update(platform_modes=modes, tiktok_assist_default_v1=True)
    return changed


def startup() -> None:
    import os

    if os.environ.get("SHARKYCLIPS_PUBLISH_LOOP") == "0":  # tests call these themselves
        return

    def run() -> None:
        try:
            migrate_tiktok_manual()
            migrate_tiktok_assist()
        except Exception:  # noqa: BLE001
            pass
        try:
            history.backfill(_app().list_projects())
        except Exception:  # noqa: BLE001 - the history fills on the next start then
            pass
        try:  # polish-1: the posts of the removed publish queue count as shared
            history.import_publish_queue()
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=run, name="sharkyclips-history", daemon=True).start()
