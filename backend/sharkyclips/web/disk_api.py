"""1.2.96 Disk space: "use at most X GB", what takes the space, and a cleanup list YOU approve.

GET  /api/disk/overview      the breakdown (projects, source videos, made clips, models, trash), the limit,
                             free space on the projects drive and the warning (if any)
GET  /api/disk/status        the same without walking every folder again (cached), for the calm warning
GET  /api/disk/suggestions   the cleanup list, in this order:
                               1. the source videos of projects whose clips are ALL shared
                               2. the oldest shared projects (their source video + made files)
                               3. the trash (emptying it is the only step that deletes for good)
                             projects with clips not shared yet come unticked, with a warning
POST /api/disk/clean         {"confirm": true, "ids": [...]}: only what was ticked, only from the list
PUT  /api/disk/limit         {"gb": 0..100000}  (0 = no limit)

Nothing is ever deleted by itself: no timer, no job, no startup step calls clean(). Steps 1 and 2 move
the files into the trash (trash.py rules: restorable for the keep days); the project's JSON (clips,
titles, what was shared) and the upload history stay, so "Uploads" / "Did I already upload this?" work
as before. Projects with a task running or posts still waiting for their files are not offered.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body

from .. import config, trash
from ..errors import ClipShiftError
from ..project import Project, list_projects

router = APIRouter()

LOW_FREE_GB = 10  # less than this free on the projects drive: the calm warning
NEAR_LIMIT = 0.9  # 90 % of the limit used: the warning
CACHE_S = 60.0
GB = 1024**3

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}


def _free(path: Path) -> int | None:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def _models_bytes() -> int:
    total = trash.size_of(config.config_dir() / "models")
    hub = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"
    try:
        for d in hub.iterdir() if hub.is_dir() else []:
            if "whisper" in d.name.lower():  # the speech models ClipShift downloads
                total += trash.size_of(d)
    except OSError:
        pass
    return total


def _project_parts(p: Project) -> dict:
    total = trash.size_of(p.dir)
    parts = trash.free_parts(p)
    src = parts["source_bytes"]
    made = parts["render_bytes"]
    return {"total": total, "source": src, "made": made, "other": max(0, total - src - made)}


def overview(fresh: bool = True) -> dict:
    with _lock:
        if not fresh and _cache["data"] is not None and time.time() - _cache["at"] < CACHE_S:
            return _cache["data"]
    ws = config.workspace_dir()
    t = trash.root()
    sizes = {"projects": 0, "sources": 0, "made": 0, "models": _models_bytes(), "trash": trash.size_of(t)}
    project_dirs = set()
    for p in list_projects():
        project_dirs.add(p.dir.name)
        try:
            q = _project_parts(p)
        except OSError:
            continue
        sizes["projects"] += q["other"]
        sizes["sources"] += q["source"]
        sizes["made"] += q["made"]
    try:  # downloads and other files in the projects folder count as "projects"
        for e in ws.iterdir():
            if e.name in project_dirs or e.name == trash.DIR or e.name.startswith("_queue"):
                continue
            sizes["projects"] += trash.size_of(e)
    except OSError:
        pass
    used = sum(sizes.values())
    data = {"sizes": sizes, "used": used, **_judge(used, _free(ws)), "at": time.time()}
    with _lock:
        _cache.update(at=time.time(), data=data)
    return data


def limit_gb() -> float:
    try:
        v = float(config.get("disk_limit_gb") or 0)
    except (TypeError, ValueError):
        return 0.0
    return v if v > 0 else 0.0


def _judge(used: int, free: int | None) -> dict:
    lim = limit_gb()
    warn = []
    if lim and used >= NEAR_LIMIT * lim * GB:
        warn.append("over_limit" if used >= lim * GB else "near_limit")
    if free is not None and free < LOW_FREE_GB * GB:
        warn.append("low_free")
    return {"limit_gb": lim, "free": free, "low_free_gb": LOW_FREE_GB, "warn": warn}


def status() -> dict:
    d = overview(fresh=False)
    return {k: d[k] for k in ("used", "limit_gb", "free", "low_free_gb", "warn")}


def _invalidate() -> None:
    with _lock:
        _cache.update(at=0.0, data=None)


# ===================================================================== the cleanup list


def _active_projects() -> set[str]:
    try:
        from . import app as A
        from .jobs import ACTIVE
    except Exception:  # noqa: BLE001
        return set()
    out = set()
    for j in A.jobs.jobs():
        if j.status in ACTIVE:
            out.add(str(j.project_id or (j.params or {}).get("project_id") or ""))
    return out


def _created(p: Project, meta: dict) -> str:
    c = str(meta.get("created_at") or "")
    if c:
        return c
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(p.meta_path.stat().st_mtime))
    except OSError:
        return ""


def suggestions() -> dict:
    from . import space
    from .. import sample

    busy = _active_projects()
    rows = []
    for p in list_projects():
        meta = p.load_meta()
        if meta.get("posts_only") or p.id in busy:
            continue
        try:
            if sample.is_sample(p):
                continue
            v = space.view(p)
        except Exception:  # noqa: BLE001 - one broken project never hides the others
            continue
        if v["waiting"] or not v["any_shared"]:
            continue  # posts still need the files / nothing shared yet: not offered
        rows.append({"p": p, "v": v, "title": meta.get("title") or p.id, "created": _created(p, meta)})
    rows.sort(key=lambda r: r["created"])  # oldest first
    items: list[dict] = []
    in_step1 = set()
    for r in rows:
        v = r["v"]
        if v["all_shared"] and v["source_bytes"] > 0:
            items.append({"id": f"source:{r['p'].id}", "kind": "source", "project_id": r["p"].id, "title": r["title"],
                          "created": r["created"], "bytes": v["source_bytes"], "checked": True,
                          "clips": v["clips"], "shared": v["shared"]})
            in_step1.add(r["p"].id)
    for r in rows:
        v = r["v"]
        n = v["render_bytes"] + (0 if r["p"].id in in_step1 else v["source_bytes"])
        if n <= 0:
            continue
        unshared = v["clips"] - v["shared"]
        items.append({"id": f"files:{r['p'].id}", "kind": "files", "project_id": r["p"].id, "title": r["title"],
                      "created": r["created"], "bytes": n, "checked": unshared == 0,
                      "clips": v["clips"], "shared": v["shared"], "unshared": unshared})
    t = trash.summary()
    if t["count"] > 0:  # what the trash folder really holds (the items' own numbers can be old)
        items.append({"id": "trash", "kind": "trash", "bytes": trash.size_of(trash.root()), "count": t["count"],
                      "checked": False, "keep_days": t["keep_days"]})
    return {"items": items, "status": status()}


def clean(ids: list[str]) -> dict:
    """Does ONLY the ticked steps of the current list (an id that isn't on it is refused)."""
    offered = {i["id"]: i for i in suggestions()["items"]}
    unknown = [i for i in ids if i not in offered]
    if unknown:
        raise ClipShiftError("The list changed. Open it again and check what is ticked.", code="stale")
    order = {"source": 0, "files": 1, "trash": 2}
    done, failed = [], []
    trashed = freed = 0
    for i in sorted(ids, key=lambda x: order[offered[x]["kind"]]):
        it = offered[i]
        try:
            if it["kind"] == "source":
                rec = trash.trash_source(it["project_id"])
                trashed += int((rec or {}).get("bytes") or 0)
            elif it["kind"] == "files":
                res = trash.free_space(it["project_id"], keep_in_trash=True)
                trashed += int(res.get("freed") or 0)
            else:
                res = trash.empty()
                freed += int(res.get("bytes") or 0)
            done.append(i)
        except ClipShiftError as exc:
            failed.append({"id": i, "error": exc.message})
        except OSError as exc:
            failed.append({"id": i, "error": str(exc)[:200]})
    _invalidate()
    return {"done": done, "failed": failed, "trashed": trashed, "freed": freed, "status": status()}


# ===================================================================== API


@router.get("/api/disk/overview")
def api_overview() -> dict:
    return overview(fresh=True)


@router.get("/api/disk/status")
def api_status() -> dict:
    return status()


@router.get("/api/disk/suggestions")
def api_suggestions() -> dict:
    return suggestions()


@router.post("/api/disk/clean")
def api_clean(body: dict | None = Body(default=None)) -> dict:
    body = body or {}
    if body.get("confirm") is not True:
        raise ClipShiftError("Confirm first: nothing is moved without your OK.")
    ids = [str(x) for x in (body.get("ids") or [])][:500]
    if not ids:
        raise ClipShiftError("Tick what should go first.")
    return clean(ids)


@router.put("/api/disk/limit")
def api_limit(body: dict | None = Body(default=None)) -> dict:
    try:
        gb = float((body or {}).get("gb") or 0)
    except (TypeError, ValueError) as exc:
        raise ClipShiftError("Type a number of GB, or 0 for no limit.") from exc
    if gb < 0 or gb > 100000:
        raise ClipShiftError("Type a number of GB between 1 and 100000, or 0 for no limit.")
    config.update(disk_limit_gb=round(gb, 6))
    _invalidate()
    return overview(fresh=True)
