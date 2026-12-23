"""1.2.75 Uploads stats + honest YouTube quota.

GET /api/uploads/stats            my uploads today / this week / total per platform (uploadstats.py)
GET /api/youtube/quota            today's quota in the words of the client mode (youtube.quota_view)
                                  + the reset time

polish-1 (1.2.81): the owner quota view and the prepared shared-pool counter are removed.
"""

from __future__ import annotations

import urllib.parse

from fastapi import APIRouter

from .. import uploadstats, youtube

router = APIRouter()

QUOTA_PAGE = "https://console.cloud.google.com/apis/api/youtube.googleapis.com/quotas"


def console_url(project_id: str | None) -> str:
    if not project_id:
        return QUOTA_PAGE
    return f"{QUOTA_PAGE}?{urllib.parse.urlencode({'project': project_id})}"


def quota() -> dict:
    q = youtube.quota_view()
    mode = q["mode"]
    own = youtube.load_client() or {}
    return {
        "quota": q,
        "mode": mode,
        "connected": youtube.connected(),
        "resets_at": q["resets_at"],
        # the user's own project is theirs: its quota page is always offered
        "own_console_url": console_url(own.get("project_id")) if mode == "own" else None,
    }


@router.get("/api/uploads/stats")
def api_upload_stats() -> dict:
    return uploadstats.stats()


@router.get("/api/youtube/quota")
def api_youtube_quota() -> dict:
    return quota()
