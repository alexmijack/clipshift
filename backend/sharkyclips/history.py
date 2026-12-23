"""1.2.68 "Did I already upload this?": every source video and what was shared from it.

<settings>/history/history.json (kept when a project is deleted or its files are freed):

  sources  {fingerprint: {"name", "size", "title", "game", "first_seen", "projects": [ids]}}
  posts    [{"key", "at", "fingerprint", "project_id", "project_title", "clip_id", "title", "game",
             "platform", "url", "video_id", "manual", "private", "start", "end"}]   (one per clip per platform;
             start / end = the clip's place in the source video, since 1.2.81)

A clip that was shared before (also from an older project of the same video, or before it was
re-made) counts as shared: shared_clips() matches posts to the clip candidates by place in the video,
or for older posts without times by the words of the title found in the clip's speech (polish-1).

Fingerprint = SHA-256 of the file size plus three 1 MiB samples (start, middle, end): the same
recording gives the same fingerprint under any name or folder, and reading 3 MiB of a 5 GB video
takes milliseconds. The fingerprint of a project's source is cached in its meta ("source_fp").

Projects made before 1.2.68 are added once from their upload records (backfill).
"""

from __future__ import annotations

import hashlib
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .project import read_json, write_json_atomic

VERSION = 1
SAMPLE = 1024 * 1024
MAX_POSTS = 20_000
PLATFORM_NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "reels": "Instagram", "facebook": "Facebook"}
_lock = threading.RLock()


def path() -> Path:
    return config.config_dir() / "history" / "history.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load() -> dict:
    p = path()
    try:
        data = read_json(p) if p.is_file() else {}
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", VERSION)
    if not isinstance(data.get("sources"), dict):
        data["sources"] = {}
    if not isinstance(data.get("posts"), list):
        data["posts"] = []
    if not isinstance(data.get("backfilled"), list):
        data["backfilled"] = []
    return data


def _save(data: dict) -> None:
    data["posts"] = data["posts"][-MAX_POSTS:]
    write_json_atomic(path(), data)


# ===================================================================== fingerprints


def fingerprint(file: Path) -> str:
    size = file.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with open(file, "rb") as f:
        for at in sorted({0, max(0, size // 2 - SAMPLE // 2), max(0, size - SAMPLE)}):
            f.seek(at)
            h.update(f.read(SAMPLE))
    return "v1:" + h.hexdigest()[:40]


def _game(project) -> str | None:
    try:
        from .titles import banks

        g = banks.project_game(project)
        return g.get("name") or None
    except Exception:  # noqa: BLE001 - no game known
        return None


def project_fp(project) -> str | None:
    """The source fingerprint of a project (cached in its meta; None: no source file left)."""
    meta = project.load_meta()
    if meta.get("source_fp"):
        return str(meta["source_fp"])
    src = project.source_path
    if src is None or not src.is_file():
        return None
    try:
        fp = fingerprint(src)
    except OSError:
        return None
    try:
        m = project.load_meta()
        if m:
            project.save_meta({**m, "source_fp": fp})
    except Exception:  # noqa: BLE001 - read-only meta: compute it again next time
        pass
    return fp


def note_source(project) -> str | None:
    fp = project_fp(project)
    if not fp:
        return None
    with _lock:
        data = load()
        meta = project.load_meta()
        src = data["sources"].get(fp) or {"first_seen": _now_iso(), "projects": []}
        src.update(name=str(((meta.get("source") or {}).get("value") or "")).replace("\\", "/").rsplit("/", 1)[-1][:200]
                   or src.get("name"), size=meta.get("source_size_bytes") or src.get("size"),
                   title=meta.get("title") or src.get("title"), game=_game(project) or src.get("game"))
        if project.id not in src["projects"]:
            src["projects"].append(project.id)
        data["sources"][fp] = src
        _save(data)
    return fp


# ===================================================================== posts


def _key(project_id: str, cid: str, platform: str) -> str:
    return f"{project_id}:{cid}:{platform}"


def note_post(project, cid: str, platform: str, *, url: str | None = None, title: str | None = None,
              video_id: str | None = None, manual: bool = False, private: bool = False,
              at: str | None = None, short: bool | None = None, out_at: str | None = None) -> dict:
    """Remember one shared post (the same clip on the same platform is one row, updated). 1.2.108 YouTube:
    short = sent as a Short (False: a wide export, a normal video on purpose), out_at = a planned release."""
    fp = None
    try:
        fp = note_source(project)
    except Exception:  # noqa: BLE001 - no fingerprint: the post is still remembered
        fp = (project.load_meta() or {}).get("source_fp")
    meta = project.load_meta()
    if title is None:
        title = _clip_title(project, cid)
    row = {"key": _key(project.id, cid, platform), "at": at or _now_iso(), "fingerprint": fp,
           "project_id": project.id, "project_title": meta.get("title") or project.id, "clip_id": cid,
           "title": (title or cid)[:200], "game": _game(project), "platform": platform, "url": url,
           "video_id": video_id, "manual": bool(manual), "private": bool(private), "short": short or None,
           "wide": True if short is False else None, "out_at": out_at}
    start, end = _clip_span(project, cid)
    if start is not None:
        row.update(start=start, end=end)
    with _lock:
        data = load()
        old = next((p for p in data["posts"] if p.get("key") == row["key"]), None)
        if old is not None:
            keep_at = old.get("at")
            if video_id and old.get("video_id") != video_id:  # shared again: another video, asked about anew
                for k in ("yt_kind", "yt_kind_sure", "yt_checks", "yt_next", "yt_video_seen", "wide", "out_at"):
                    old.pop(k, None)
                keep_at = None
            old.update({k: v for k, v in row.items() if v is not None})
            old["at"] = keep_at or row["at"]
            row = old
        else:
            data["posts"].append(row)
        _save(data)
    return row


def patch_post(key: str, changes: dict) -> None:
    """1.2.108: what YouTube said about this upload (shortscheck.py)."""
    with _lock:
        data = load()
        row = next((p for p in data["posts"] if p.get("key") == key), None)
        if row is not None:
            row.update(changes)
            _save(data)


def _clip_span(project, cid: str) -> tuple[float | None, float | None]:
    try:
        from .web import state

        hl = state.load_highlights(project) or {}
        c = next((x for x in hl.get("candidates") or [] if x.get("id") == cid), None) or {}
        return (round(float(c["start"]), 2), round(float(c["end"]), 2)) if "start" in c and "end" in c else (None, None)
    except Exception:  # noqa: BLE001
        return None, None


def _clip_title(project, cid: str) -> str | None:
    try:
        from .web import state

        hl = state.load_highlights(project) or {}
        c = next((x for x in hl.get("candidates") or [] if x.get("id") == cid), None) or {}
        return ((c.get("publish") or {}).get("titles") or [None])[0] or (c.get("text") or "")[:90] or None
    except Exception:  # noqa: BLE001
        return None


def forget_post(project_id: str, cid: str, platform: str) -> None:
    """A post deleted on the platform through ClipShift (or a test post): out of the history."""
    with _lock:
        data = load()
        k = _key(project_id, cid, platform)
        data["posts"] = [p for p in data["posts"] if p.get("key") != k]
        _save(data)


# ===================================================================== questions


def summary(posts: list[dict]) -> dict:
    by: dict[str, int] = {}
    for p in posts:
        by[p["platform"]] = by.get(p["platform"], 0) + 1
    ats = sorted(p.get("at") or "" for p in posts)
    return {"count": len(posts), "by_platform": by, "first_at": ats[0] if ats else None,
            "last_at": ats[-1] if ats else None, "clips": len({(p["project_id"], p["clip_id"]) for p in posts})}


def for_project(project) -> dict:
    """What was shared before from this project's source video, in OTHER projects (the import
    warning) and in this one."""
    fp = project_fp(project)
    data = load()
    mine = [p for p in data["posts"] if p.get("project_id") == project.id]
    other = [p for p in data["posts"] if fp and p.get("fingerprint") == fp and p.get("project_id") != project.id]
    src = data["sources"].get(fp) if fp else None
    return {"fingerprint": fp, "before": summary(other) if other else None,
            "before_projects": sorted({p.get("project_title") or p["project_id"] for p in other}),
            "here": summary(mine), "source": src}


_STOP = {"bir", "bu", "su", "ve", "ile", "de", "da", "mi", "mu", "ne", "ya", "lan", "dedi", "the", "and", "for",
         "you", "that", "this", "with", "shorts", "kanka", "oglum", "sesi", "ani"}


def _norm(text: str) -> str:
    import re
    import unicodedata

    t = (text or "").replace("I", "ı").replace("İ", "i").lower()
    t = re.sub(r"#\w+", " ", t)
    t = "".join(ch for ch in unicodedata.normalize("NFKD", t) if not unicodedata.combining(ch)).replace("ı", "i")
    return " ".join(re.findall(r"[a-z0-9]+", t))


def _sig_words(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) >= 3 and w not in _STOP}


def _quote(title: str) -> str:
    import re

    m = re.search(r'["“”«»]([^"“”«»]{4,})["“”«»]', title or "")
    return _norm(m.group(1)) if m else ""


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    short = max(0.1, min(a1 - a0, b1 - b0))
    return inter / short


def match_posts(posts: list[dict], cands: list[dict], project_id: str) -> dict[str, dict[str, dict]]:
    """{cid: {platform: post}}: which clip each earlier post was. Same project + clip id, else the
    same place in the video (posts since 1.2.81 carry start / end), else most of the title's words
    in the clip's speech or title (older posts of a deleted project of the same video)."""
    by_id = {str(c.get("id")): c for c in cands}
    out: dict[str, dict[str, dict]] = {}

    def put(cid: str, p: dict) -> None:
        out.setdefault(cid, {}).setdefault(p.get("platform") or "", p)

    words = None
    for p in posts:
        cid = str(p.get("clip_id") or "")
        if p.get("project_id") == project_id and cid in by_id:
            put(cid, p)
            continue
        if p.get("project_id") == project_id:
            continue  # a clip of this project that isn't there anymore
        if isinstance(p.get("start"), int | float) and isinstance(p.get("end"), int | float):
            best = max(cands, key=lambda c: _overlap(float(p["start"]), float(p["end"]),
                                                     float(c.get("start") or 0), float(c.get("end") or 0)), default=None)
            if best is not None and _overlap(float(p["start"]), float(p["end"]), float(best.get("start") or 0),
                                             float(best.get("end") or 0)) >= 0.5:
                put(str(best["id"]), p)
            continue
        quote = _quote(p.get("title") or "")
        if len(quote.split()) >= 2:  # the quoted line is what was said in the clip
            said = [str(c["id"]) for c in cands if f" {quote} " in f" {_norm(str(c.get('text') or ''))} "]
            if len(said) == 1:
                put(said[0], p)
                continue
        want = _sig_words(p.get("title") or "")
        if len(want) < 2:
            continue
        if words is None:
            words = {str(c.get("id")): _sig_words(" ".join([str(c.get("text") or "")]
                                                           + list((c.get("publish") or {}).get("titles") or [])))
                     for c in cands}
        scored = sorted(((len(want & ws) / len(want), cid2) for cid2, ws in words.items()), reverse=True)
        if scored and scored[0][0] >= 0.6 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            put(scored[0][1], p)
    return out


def shared_clips(project, cands: list[dict] | None = None) -> dict[str, dict[str, dict]]:
    """{cid: {platform: post}} for this project, from the history (cached per history file + project)."""
    if cands is None:
        from .web import state

        cands = (state.load_highlights(project) or {}).get("candidates") or []
    try:
        mtime = path().stat().st_mtime_ns
    except OSError:
        return {}
    fp = (project.load_meta() or {}).get("source_fp")
    ids = tuple((str(c.get("id")), c.get("start"), c.get("end")) for c in cands)
    key = (project.id, fp, mtime, hash(ids))
    hit = _match_cache.get(project.id)
    if hit and hit[0] == key:
        return hit[1]
    data = load()
    posts = [p for p in data["posts"] if p.get("project_id") == project.id or (fp and p.get("fingerprint") == fp)]
    got = match_posts(posts, cands, project.id) if posts else {}
    _match_cache[project.id] = (key, got)
    return got


_match_cache: dict[str, tuple] = {}


def for_fingerprint(fp: str) -> dict:
    """1.2.69: the import-time warning. What was shared from a video with this fingerprint, before
    any project exists for it (the UI hashes a dropped file the same way, see fingerprint.ts)."""
    fp = str(fp or "").strip()
    if not fp.startswith("v1:") or len(fp) != 43 or any(c not in "0123456789abcdef" for c in fp[3:]):
        return {"fingerprint": None, "before": None, "before_projects": []}
    posts = [p for p in load()["posts"] if p.get("fingerprint") == fp]
    return {"fingerprint": fp, "before": summary(posts) if posts else None,
            "before_projects": sorted({p.get("project_title") or p["project_id"] for p in posts})}


def search(q: str = "", platform: str | None = None, limit: int = 500) -> dict:
    data = load()
    rows = list(data["posts"])
    if platform:
        rows = [r for r in rows if r.get("platform") == platform]
    words = [w for w in (q or "").casefold().split() if w]
    if words:
        def hay(r: dict) -> str:
            return " ".join(str(r.get(k) or "") for k in ("title", "game", "project_title", "url", "at")).casefold() \
                + " " + PLATFORM_NAMES.get(r.get("platform") or "", "").casefold()

        rows = [r for r in rows if all(w in hay(r) for w in words)]
    rows.sort(key=lambda r: r.get("at") or "", reverse=True)
    return {"rows": rows[:max(1, min(5000, limit))], "total": len(rows), "all": len(data["posts"])}


# ===================================================================== backfill (projects before 1.2.68)


def backfill(projects) -> int:
    """Add the posts of projects made before 1.2.68 once (YouTube uploads + TikTok / Instagram posts)."""
    from . import platforms as PF
    from .web import state

    done = set(load()["backfilled"])
    n = 0
    for project in projects:
        if project.id in done:
            continue
        try:
            ups = state.load_uploads(project) or {}
            for cid, entries in ups.items():
                for e in entries or []:
                    if e.get("video_id"):
                        note_post(project, cid, "youtube", url=e.get("url"), title=e.get("title"),
                                  video_id=e.get("video_id"), at=e.get("uploaded_at"),
                                  private=e.get("privacy") == "private" and not e.get("publish_at"))
                        n += 1
            for cid, plats in (PF.records(project) or {}).items():
                for p in ("tiktok", "reels", "facebook"):
                    r = (plats or {}).get(p) or {}
                    if r.get("status") == "published":
                        note_post(project, cid, p, url=r.get("url"), manual=bool(r.get("manual")),
                                  at=r.get("posted_at") or _ts(r.get("at")))
                        n += 1
            note_source(project)
        except Exception:  # noqa: BLE001 - one broken project never stops the rest
            continue
        with _lock:
            data = load()
            if project.id not in data["backfilled"]:
                data["backfilled"].append(project.id)
                _save(data)
    return n


# ===================================================================== the removed publish queue (polish-1)


def queue_calendar_path() -> Path:
    """Where the publish queue (1.2.40, removed in 1.2.81) kept its calendar: <root>/takvim.json."""
    import os

    env = os.environ.get("SHARKYCLIPS_QUEUE_HOME")
    custom = env or (config.get("pubqueue") or {}).get("root")
    return (Path(custom).expanduser() if custom else Path.home() / "ClipShift") / "takvim.json"


QUEUE_PLATFORM = {"tiktok": "tiktok", "instagram": "reels", "reels": "reels", "youtube": "youtube", "facebook": "facebook"}


def import_publish_queue() -> int:
    """Once: the posts made or planned through the publish queue go into the upload history, so a
    clip posted that way still counts as shared ("Share all" never posts it again). The calendar
    file itself is only read, never changed or deleted."""
    import json

    with _lock:
        if load().get("queue_imported"):
            return 0
    try:
        cal = json.loads(queue_calendar_path().read_text(encoding="utf-8"))
        entries = cal.get("entries") if isinstance(cal, dict) else None
    except (OSError, ValueError):
        entries = None
    n = 0
    with _lock:
        data = load()
        have = {p.get("key") for p in data["posts"]}
        for e in entries or []:
            if not isinstance(e, dict) or e.get("status") not in ("published", "scheduled"):
                continue
            src = str(e.get("source") or "")
            plat = QUEUE_PLATFORM.get(str(e.get("platform") or ""))
            if ":" not in src or plat is None:
                continue
            pid, cid = src.rsplit(":", 1)
            key = _key(pid, cid, plat)
            if key in have:
                continue
            fp = None
            try:
                from .project import get_project

                fp = (get_project(pid).load_meta() or {}).get("source_fp")
            except Exception:  # noqa: BLE001 - the project may be deleted: the post still counts
                fp = None
            data["posts"].append({"key": key, "at": e.get("posted_at") or e.get("at") or e.get("when") or _now_iso(),
                                  "fingerprint": fp, "project_id": pid, "project_title": pid, "clip_id": cid,
                                  "title": str(e.get("title") or cid)[:200], "game": None, "platform": plat,
                                  "url": e.get("url"), "video_id": None, "manual": True, "private": False,
                                  "via": "publish_queue", "planned": e.get("status") == "scheduled"})
            have.add(key)
            n += 1
        data["queue_imported"] = True
        _save(data)
    return n


def _ts(v) -> str | None:
    try:
        return datetime.fromtimestamp(float(v), timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return None


def wait_free() -> None:  # tests: nothing async here, kept for symmetry with other stores
    time.sleep(0)
