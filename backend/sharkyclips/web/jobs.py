"""Background jobs for the web UI.

Four lanes, each with its own worker:
  gpu  transcription, highlight analysis, LLM, rendering, exports, best-of videos - heavy work,
       strictly one at a time (Whisper, the local LLM and the video encoder never fight over the GPU)
  share  1.2.108: what a share still needs (export, cover, the clip's render + swear check). Never waits behind
       the gpu lane: it runs next to it, and the analysis steps aside at a safe point when both can't be on
       the GPU at once (gpugate.py: the one lock rule is written there)
  io   downloads/imports and facecam detection - can run while the GPU is busy
  net  YouTube uploads and statistics - only the network, never waits for the GPU

Each lane is an ordered list: queued jobs can be moved up and down (the Queue screen).
Batch jobs (renders, best-of videos) are "persistent": they are written to
<workspace>/_queue.json, so a server restart puts unfinished ones back in the queue.

Progress comes from the pipeline's normal progress bars (see ui.set_progress_sink),
so the CLI and the web UI share the exact same code paths.

Cancel is final (1.2.24): a cancelled job is stored as cancelled, its child processes are killed
at once, and its key gets a "tombstone": automatic follow-ups (Easy's auto renders, the publish
scheduler, a dub's re-render, the queue restore) can't bring it back. Only an explicit request
from the user (Retry, a Render button: code inside `with explicit():`) clears the tombstone.
"Pause queue" stops new jobs from starting (running ones finish); it survives a restart.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .. import governor, gpugate
from ..errors import ClipShiftError
from ..governor import JobCancelled  # noqa: F401 - re-exported, raised from governor checkpoints
from ..redact import redact
from ..ui import console, set_progress_sink

_SAVE_LOCK = threading.Lock()

# Progress bar descriptions in the pipeline -> stable stage keys the UI translates.
STAGES = {
    "Downloading": "downloading",
    "Checking the video": "download_checking",  # 1.2.95 (#37): the VOD's length before the download
    "Trying another way": "download_other_way",  # 1.2.95: the site sent an ad / a short copy
    "Merging": "merging",
    "Copying video": "copying",
    "Extracting audio": "extracting_audio",
    "Transcribing": "transcribing",
    "Audio event model": "downloading_model",
    "Listening for laughter": "listening",
    "LLM reading": "llm_reading",
    "Downloading LLM": "downloading_llm",
    "Downloading chat": "downloading_chat",
    "Reading the game HUD": "reading_hud",
}

ACTIVE = ("queued", "running")
# 1.2.80: steps of "video in -> clips out" that get a line in the app log when they end
PIPELINE_KINDS = {"import", "proxy", "transcribe", "highlights", "analyze", "voices", "swearscan", "shape",
                  "render", "chat"}


def _log_finished(job: "Job") -> None:
    """Every failed job, and every finished step of the core flow, leaves one line in the log
    (before 1.2.80 an error the UI showed was missing from the log, so it looked silent)."""
    try:
        from rich.markup import escape

        where = f"{job.kind} {job.id}" + (f" ({job.project_id})" if job.project_id else "")
        took = f" in {job.finished - job.started:.0f} s" if job.started and job.finished else ""
        if job.status == "error":
            msg = (job.error or {}).get("message") or "unknown error"
            console.print(f"[red]Job failed:[/] {escape(where)}: {escape(str(msg))}", soft_wrap=True)
        elif job.kind in PIPELINE_KINDS and job.status in ("done", "cancelled"):
            console.print(f"[dim]Job {job.status}:[/] {escape(where)}{took}", soft_wrap=True)
    except Exception:  # noqa: BLE001 - logging never breaks the queue
        pass


HISTORY_KEEP = 40  # finished persistent jobs kept in _queue.json (the Queue screen's history)
# Tombstones of these kinds expire (periodic background work may run again later); the rest
# stay until the user starts the job again.
TOMBSTONE_TTL = {"yt_stats": 12 * 3600, "hook_fetch": 12 * 3600, "benchmark": 12 * 3600}

CLIP_KINDS = ("render", "export", "cover_burn", "upload", "platform_export", "platform_upload", "dub", "ai_cover",
              "post")
# 1.2.36: YouTube, TikTok and Instagram upload side by side (each one at a time). 1.2.108: one worker per slot
# (see slot()), so a share's upload never waits for a full video, the statistics or a file made for by-hand posting
NET_WORKERS = 9
# what can move from the gpu lane to the share lane when the clip is shared (jobs.hurry_clip)
HURRY_KINDS = ("voices", "swearscan", "render", "export", "cover_burn", "platform_export")

# jobs that write a project's shared files (swearscan.json, voices.json, the transcript, the clip list): never two
# of one project at once, whatever lane they are in (one would overwrite what the other just saved)
DATA_KINDS = frozenset({"transcribe", "highlights", "voices", "swearscan"})

_EXPLICIT: contextvars.ContextVar[bool] = contextvars.ContextVar("sc_explicit_submit", default=False)


@contextlib.contextmanager
def explicit():
    """Jobs submitted inside this block were asked for by the user (Retry, Render ...): they
    may start again even if the user cancelled the same job before."""
    token = _EXPLICIT.set(True)
    try:
        yield
    finally:
        _EXPLICIT.reset(token)


@contextlib.contextmanager
def automatic():
    """Background logic inside a user's request (opening an Easy project, the publish
    scheduler): never revives what the user cancelled."""
    token = _EXPLICIT.set(False)
    try:
        yield
    finally:
        _EXPLICIT.reset(token)


def is_explicit() -> bool:
    return _EXPLICIT.get()


def tomb_key(kind: str, project_id: str | None, key: str | None) -> str | None:
    """The identity a cancel blocks: the dedupe key, else kind + project."""
    if key:
        return key
    return f"{kind}:{project_id}" if project_id else None


def _release_gpu(share: "Job | None" = None) -> None:
    """After a GPU job: no model may stay in VRAM (Ollama keep_alive 0). A share releases only what it loaded
    itself, and the end of an analysis leaves the model of a share that is using the GPU alone (1.2.108)."""
    try:
        from .. import llm, memory

        memory.release_current()
        mine = gpugate.owns(share) if share is not None else not gpugate.busy()
        if mine and governor.get() is not None:  # the web server; tests run without one
            llm.unload_all()
    except Exception:  # noqa: BLE001
        pass


def slot(job: "Job") -> str:
    """Jobs of one slot run one after the other; the net lane runs different slots side by side
    (YouTube uploads, the full video, YouTube's numbers, files for posting by hand, TikTok, Instagram, the social
    stats, the app update). Other lanes: one slot."""
    if job.lane != "net":
        return job.lane
    if job.kind in ("full_upload", "manual", "slideshow_texts"):
        return job.kind
    if job.kind in ("yt_stats", "channel_style"):
        return "yt_stats"
    p = job.params.get("platform")
    return p if p in ("tiktok", "reels", "facebook", "stats", "setup", "update") else "youtube"


UNGOVERNED_KINDS = frozenset({"update"})  # never paused by the governor (1.2.97)


@dataclass
class Job:
    id: str
    kind: str  # import | transcribe | highlights | render | montage | facecam | ...
    lane: str
    project_id: str | None
    params: dict
    fn: Callable[["Job"], Any] | None = field(repr=False)
    then: Callable[["Job"], None] | None = field(default=None, repr=False)
    key: str | None = None  # dedupe key (default: kind + project)
    persist: bool = False
    status: str = "queued"  # queued | running | done | error | cancelled
    stage: str | None = None
    progress: float | None = None  # 0..1, None = indeterminate
    detail: dict = field(default_factory=dict)
    error: dict | None = None
    result: Any = None
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    cancel_requested: bool = False
    attempt: int = 1
    paused: bool = False  # waiting at a governor checkpoint right now
    pause_base: float = 0.0  # governor.paused_total() when the job started
    blocked: bool = False  # not started: the user cancelled this job before (see JobManager.submit)
    explicit: bool = False  # asked for by the user: its own follow-ups (then) may restart cancelled work
    stages: list = field(default_factory=list)  # [[stage, time]] of every stage change (profiling, 1.2.100)
    yielding: str | None = None  # 1.2.108: stepped aside right now ("share": a share uses the GPU first)
    yield_since: float | None = None
    yield_seconds: float = 0.0
    settled: bool = True  # False from its start until its follow-ups (then, listeners) ran: a "done" job still leads on

    def paused_seconds(self) -> float:
        if self.status != "running":
            return 0.0
        since = self.yield_since
        aside = self.yield_seconds + (time.monotonic() - since if since is not None else 0.0)
        g = governor.get()
        return aside + (max(0.0, g.paused_total() - self.pause_base) if g is not None else 0.0)

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "lane": self.lane, "project_id": self.project_id,
                "params": self.params, "status": self.status, "stage": self.stage,
                "progress": None if self.progress is None else round(self.progress, 4),
                "detail": self.detail, "error": self.error, "result": self.result,
                "created": self.created, "started": self.started, "finished": self.finished,
                "persist": self.persist, "attempt": self.attempt, "key": self.key,
                "cancel_requested": self.cancel_requested, "stages": list(self.stages),
                "stopping": self.cancel_requested and self.finished is None and self.started is not None,
                **self._pause_view()}

    def _pause_view(self) -> dict:
        g = governor.get()
        if self.status != "running" or (g is None and not self.yielding and not self.yield_seconds):
            return {"paused": None, "paused_seconds": 0}
        # Running jobs stop at their next safe point while the governor pauses.
        reason = None
        if g is not None and (g.paused or self.paused) and not governor.goes_on(self):
            reason = g.decision.reason or "paused"
        reason = reason or self.yielding  # 1.2.108 "share": briefly paused, a share goes first
        return {"paused": reason, "paused_seconds": round(self.paused_seconds(), 1)}


class JobManager:
    KEEP_FINISHED = 60

    def __init__(self, store: Path | None = None):
        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        self._jobs: dict[str, Job] = {}
        self._lanes: dict[str, list[Job]] = {"gpu": [], "share": [], "io": [], "net": []}
        self._next_id = 1
        self.store = store
        self._save_seq = 0  # snapshots taken / written (the newest one wins on disk)
        self._saved_seq = 0
        self.rev = 0  # bumped on every change; SSE clients watch it
        self.on_finished: list[Callable[[Job], None]] = []
        self.paused = False  # "Pause queue": no new job starts
        self._tombs: dict[str, dict] = {}  # tomb_key -> {"at", "kind", "project_id", "clip_id", "plan_key", "job"}
        gpugate.on_change[:] = [self.bump]  # "briefly paused for a share" shows at once
        for lane in self._lanes:
            for n in range(NET_WORKERS if lane == "net" else 1):
                threading.Thread(target=self._worker, args=(lane,), name=f"sharkyclips-{lane}{n or ''}",
                                 daemon=True).start()

    # ------------------------------------------------------------------ public

    def submit(self, kind: str, lane: str, project_id: str | None, params: dict,
               fn: Callable[[Job], Any], then: Callable[[Job], None] | None = None,
               dedupe: bool = True, key: str | None = None, persist: bool = False,
               job_id: str | None = None, attempt: int = 1, front: bool = False) -> Job:
        with self._lock:
            tk = tomb_key(kind, project_id, key)
            if tk is not None and self._tombstoned(tk):
                if not _EXPLICIT.get():  # cancelled by the user: only they can start it again
                    return self._blocked(tk, kind, lane, project_id, params, key)
                self._tombs.pop(tk, None)
                self._save()
            if dedupe:
                for j in self._jobs.values():
                    if j.status not in ACTIVE:
                        continue
                    if key is not None and j.key == key:
                        if lane == "share":
                            self._hurry(j)
                        return j
                    if (key is None and j.key is None and j.kind == kind and j.project_id == project_id
                            and project_id is not None):
                        return j
            if job_id is None or job_id in self._jobs:
                job_id = f"j{self._next_id}"
                self._next_id += 1
            job = Job(job_id, kind, lane, project_id, params, fn, then, key=key, persist=persist,
                      attempt=attempt, explicit=_EXPLICIT.get())
            self._jobs[job.id] = job
            if front:  # interactive work (e.g. one clip's titles) goes before a long batch
                queued = [i for i, j in enumerate(self._lanes[lane]) if j.status == "queued"]
                self._lanes[lane].insert(queued[0] if queued else len(self._lanes[lane]), job)
            else:
                self._lanes[lane].append(job)
            self._trim()
            self._changed(job)
            self._cv.notify_all()
        return job

    def cancel(self, job_id: str) -> Job | None:
        """Final: the job is stored as cancelled at once, a running one's child processes are
        killed now (its thread unwinds at the next safe point), and automatic code can't
        submit it again (tombstone)."""
        killed = False
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status in ACTIVE:
                running = job.status == "running"
                job.cancel_requested = True
                job.status = "cancelled"
                if not running:
                    job.finished = time.time()
                    self._remove_from_lane(job)
                self._tomb(job)
                g = governor.get()
                if g is not None and running:
                    g.job_cancelled()
                killed = running
                self._changed(job)
                self._cv.notify_all()
        if killed:
            from .. import procs

            procs.kill_owned(job.id)
        return job

    def cancel_all(self) -> int:
        n = 0
        for j in self.jobs():
            if j.status in ACTIVE:
                self.cancel(j.id)
                n += 1
        return n

    def set_paused(self, paused: bool) -> bool:
        with self._lock:
            self.paused = bool(paused)
            self._bump()
            self._save()
            self._cv.notify_all()
        return self.paused

    def is_cancelled(self, kind: str, project_id: str | None, key: str | None = None) -> bool:
        tk = tomb_key(kind, project_id, key)
        with self._lock:
            return tk is not None and self._tombstoned(tk)

    def blocks_clip(self, project_id: str, clip_id: str, plan_key: str | None = None) -> bool:
        """Did the user cancel work of this clip (render / export / cover / upload)?"""
        with self._lock:
            return any(self._tombstoned(k) and ((plan_key and v.get("plan_key") == plan_key) or (
                v.get("project_id") == project_id and v.get("clip_id") == clip_id and v.get("kind") in CLIP_KINDS))
                for k, v in self._tombs.items())

    def clear_tombstones(self, project_id: str, kinds: tuple[str, ...] | None = None,
                         clip_id: str | None = None) -> int:
        """Forget the cancels of a project's jobs (its clips were found again, or the user
        scheduled / retried a clip in the Library)."""
        with self._lock:
            gone = [k for k, v in self._tombs.items()
                    if v.get("project_id") == project_id and (kinds is None or v.get("kind") in kinds)
                    and (clip_id is None or v.get("clip_id") == clip_id)]
            for k in gone:
                self._tombs.pop(k, None)
            if gone:
                self._save()
            return len(gone)

    def move(self, job_id: str, to: int) -> Job | None:
        """Move a queued job to position `to` among the queued jobs of its lane."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status != "queued":
                return job
            lane = self._lanes[job.lane]
            queued = [j for j in lane if j.status == "queued" and j is not job]
            to = max(0, min(int(to), len(queued)))
            queued.insert(to, job)
            others = [j for j in lane if j.status != "queued"]
            self._lanes[job.lane] = others + queued
            self._changed(job)
            return job

    def _hurry(self, job: Job) -> bool:
        """(lock held) A queued job of the gpu lane goes to the share lane."""
        if job.lane != "gpu" or job.status != "queued":
            return False
        self._remove_from_lane(job)
        job.lane = "share"
        self._lanes["share"].append(job)
        self._changed(job)
        self._cv.notify_all()
        return True

    def hurry_clip(self, project_id: str, clip_id: str) -> int:
        """1.2.108: this clip is being shared: everything it still waits for in the gpu lane (its swear check,
        its render) goes first, in its order."""
        with self._lock:
            todo = [j for j in self._lanes["gpu"] if j.status == "queued" and j.project_id == project_id
                    and j.kind in HURRY_KINDS
                    and (j.params.get("clip_id") == clip_id or clip_id in (j.params.get("clip_ids") or []))]
            return sum(self._hurry(j) for j in todo)

    def forget(self, job_id: str) -> bool:
        """Remove a finished job from the list (Queue screen: clear history)."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status in ACTIVE:
                return False
            self._jobs.pop(job_id, None)
            self._changed(job)
            return True

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[dict]:
        with self._lock:
            jobs = list(self._jobs.values())
        return [j.to_dict() for j in jobs]  # outside the lock: to_dict asks the governor

    def lane_order(self, lane: str) -> list[Job]:
        """Running job first, then the queued ones in the order they will run."""
        with self._lock:
            lst = [j for j in self._lanes[lane] if j.status in ACTIVE]
            return sorted(lst, key=lambda j: j.status != "running")

    def jobs(self) -> list[Job]:
        with self._lock:
            return list(self._jobs.values())

    def busy(self) -> bool:
        """Something queued or running (a cancelled job that is still stopping counts too)."""
        with self._lock:
            return any(j.status in ACTIVE or (j.started is not None and j.finished is None)
                       for j in self._jobs.values())

    def for_project(self, project_id: str) -> list[Job]:
        with self._lock:
            return [j for j in self._jobs.values() if j.project_id == project_id]

    def active_for(self, project_id: str) -> Job | None:
        """The running job for a project, else the first queued one."""
        jobs = [j for j in self.for_project(project_id) if j.status in ACTIVE]
        jobs.sort(key=lambda j: (j.status != "running", j.created))
        return jobs[0] if jobs else None

    def update(self, job: Job, *, stage: str | None = None, progress: float | None = ...,
               detail: dict | None = None) -> None:
        """Called from the job's own thread. Raises JobCancelled when cancel was requested."""
        if job.cancel_requested:
            raise JobCancelled()
        with self._lock:
            if stage is not None:
                if stage != job.stage and len(job.stages) < 80:
                    job.stages.append([stage, round(time.time(), 2)])
                job.stage = stage
            if progress is not ...:
                job.progress = None if progress is None else min(1.0, max(0.0, progress))
            if detail is not None:
                job.detail = {**job.detail, **detail}
            self._bump()

    def bump(self) -> None:
        with self._lock:
            self._bump()

    # ------------------------------------------------------------ persistence

    def restore(self, rebuild: Callable[[dict], Job | None]) -> int:
        """Load _queue.json: finished jobs come back as history, unfinished ones are
        re-submitted through `rebuild(saved_job_dict)`. Returns how many were re-queued."""
        if self.store is None or not self.store.is_file():
            return 0
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        saved = data.get("jobs") or []
        with self._lock:
            self.paused = bool(data.get("paused"))
            self._tombs = {str(k): v for k, v in (data.get("cancelled") or {}).items() if isinstance(v, dict)}
            nums = [int(s["id"][1:]) for s in saved if str(s.get("id", "")).startswith("j")
                    and str(s["id"][1:]).isdigit()]
            self._next_id = max([self._next_id - 1, *nums]) + 1
            for s in saved:
                if s.get("status") in ACTIVE and not self._saved_cancelled(s):
                    continue
                if s.get("status") in ACTIVE:  # cancelled while it ran, then the app stopped
                    s = {**s, "status": "cancelled", "finished": s.get("finished") or time.time()}
                job = Job(s["id"], s["kind"], s.get("lane") if s.get("lane") in self._lanes else "gpu", s.get("project_id"),
                          s.get("params") or {}, None, persist=True, status=s["status"],
                          stage=s.get("stage"), progress=s.get("progress"), detail=s.get("detail") or {},
                          error=s.get("error"), result=s.get("result"), created=s.get("created") or 0,
                          started=s.get("started"), finished=s.get("finished"), attempt=s.get("attempt") or 1)
                self._jobs[job.id] = job
        n = 0
        for s in sorted((s for s in saved if s.get("status") in ACTIVE and not self._saved_cancelled(s)),
                        key=lambda s: (s.get("status") != "running", s.get("order", 0))):
            try:
                job = rebuild(s)
            except Exception as exc:  # noqa: BLE001 - a broken entry must not stop the server
                console.print(f"[yellow]Could not restore queued job {s.get('id')}: {exc}[/]")
                job = None
            if job is not None:
                job.created = s.get("created") or job.created
                job.detail = {**job.detail, "resumed": True}
                n += 1
        self._save()
        return n

    def _save(self) -> None:
        if self.store is None:
            return
        with self._lock:
            self._save_seq += 1
            seq = self._save_seq
            order = {j.id: i for lane in self._lanes.values() for i, j in enumerate(lane)}
            persistent = [j for j in self._jobs.values() if j.persist]
            done = sorted((j for j in persistent if j.status not in ACTIVE), key=lambda j: j.finished or 0)
            keep = [j for j in persistent if j.status in ACTIVE] + done[-HISTORY_KEEP:]
            out = []
            for j in keep:
                d = j.to_dict()
                d["order"] = order.get(j.id, 0)
                out.append(d)
            tombs = {k: v for k, v in self._tombs.items() if self._tombstoned(k)}
            payload = json.dumps({"version": 1, "paused": self.paused, "cancelled": tombs, "jobs": out},
                                 ensure_ascii=False, indent=1)
        # Saves come from several worker threads at once. One at a time (never taking self._lock
        # in here: callers may hold it), the newest snapshot wins, and each has its own temp file
        # (one shared name collided on Windows: "Permission denied: _queue.json.tmp", 1.2.49).
        with _SAVE_LOCK:
            if seq <= self._saved_seq:
                return  # a newer snapshot is already on disk
            tmp = self.store.with_name(f"{self.store.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
            try:
                self.store.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(payload, encoding="utf-8")
                from ..project import replace_retry

                replace_retry(tmp, self.store, seconds=2)
                self._saved_seq = seq
            except OSError as exc:
                tmp.unlink(missing_ok=True)
                console.print(f"[yellow]Could not save the job queue: {exc}[/]")

    # ----------------------------------------------------------------- worker

    def _tombstoned(self, tk: str) -> bool:
        t = self._tombs.get(tk)
        if t is None:
            return False
        ttl = TOMBSTONE_TTL.get(str(t.get("kind")))
        return ttl is None or time.time() - float(t.get("at") or 0) < ttl

    def _tomb(self, job: Job) -> None:
        tk = tomb_key(job.kind, job.project_id, job.key)
        if tk is not None:
            self._tombs[tk] = {"at": time.time(), "kind": job.kind, "project_id": job.project_id,
                               "clip_id": job.params.get("clip_id"), "plan_key": job.params.get("plan_key"),
                               "job": job.id}

    def _saved_cancelled(self, s: dict) -> bool:
        """A saved job the user cancelled (also one that was still stopping when the app quit)."""
        if s.get("cancel_requested"):
            return True
        tk = tomb_key(str(s.get("kind")), s.get("project_id"), s.get("key"))
        return tk is not None and (self._tombs.get(tk) or {}).get("job") == s.get("id")

    def _blocked(self, tk: str, kind: str, lane: str, project_id: str | None, params: dict,
                 key: str | None) -> Job:
        """What a blocked submit returns: the cancelled job itself (or a stand-in)."""
        jid = self._tombs[tk].get("job")
        old = self._jobs.get(jid) if jid else None
        if old is not None and old.status == "cancelled":
            old.blocked = True
            return old
        return Job(jid or "cancelled", kind, lane, project_id, params, None, key=key, status="cancelled",
                   blocked=True, finished=float(self._tombs[tk].get("at") or 0))

    def _bump(self) -> None:
        self.rev += 1

    def _changed(self, job: Job) -> None:
        self._bump()
        if job.persist:
            self._save()

    def _remove_from_lane(self, job: Job) -> None:
        lane = self._lanes.get(job.lane, [])
        if job in lane:
            lane.remove(job)

    def _trim(self) -> None:
        done = sorted((j for j in self._jobs.values() if j.status not in ACTIVE), key=lambda j: j.finished or 0)
        for j in done[: max(0, len(done) - self.KEEP_FINISHED)]:
            self._jobs.pop(j.id, None)

    def _sink_for(self, job: Job) -> Callable[[str, float, float | None], None]:
        last = {"t": 0.0, "stage": None}

        def sink(description: str, completed: float, total: float | None) -> None:
            governor.checkpoint()  # raises JobCancelled; waits here while the governor pauses
            stage = STAGES.get(description, description)
            now = time.monotonic()
            # Throttle: progress bars can fire hundreds of times a second.
            if stage == last["stage"] and now - last["t"] < 0.25 and not (total and completed >= total):
                return
            last["t"], last["stage"] = now, stage
            detail = {"completed": completed, "total": total}
            self.update(job, stage=stage, progress=(completed / total) if total else None,
                        detail=detail)

        return sink

    def _next(self, lane: str) -> Job:
        with self._cv:
            while True:
                busy = {slot(x) for x in self._lanes[lane] if x.status == "running"}
                held: set[str] = set()  # projects whose next job here waits for one in another lane (order kept)
                for j in ([] if self.paused else self._lanes[lane]):
                    if j.status == "queued" and slot(j) not in busy and j.project_id not in held:
                        if j.kind in DATA_KINDS and self._data_busy(j):
                            held.add(str(j.project_id))
                            continue
                        j.status = "running"
                        j.started = time.time()
                        self._changed(j)
                        return j
                self._cv.wait()

    def _data_busy(self, job: Job) -> bool:
        """(lock held) A job in another lane writes the same project's files right now."""
        return any(x.status == "running" and x.kind in DATA_KINDS and x.project_id == job.project_id
                   for name, jobs in self._lanes.items() if name != job.lane for x in jobs)

    def _worker(self, lane: str) -> None:
        while True:
            job = self._next(lane)
            set_progress_sink(self._sink_for(job))
            governor.set_current_job(job)
            g = governor.get()
            job.pause_base = g.paused_total() if g else 0.0
            if lane == "gpu":
                gpugate.main_begin(job)
            try:
                if job.fn is None:
                    raise ClipShiftError("This job can't run any more.")
                # 1.2.97: an update the user asked for is a light download: the governor (game,
                # busy PC) never holds it back; it was silently paused for minutes in the real test
                ungoverned = job.kind in UNGOVERNED_KINDS
                if not ungoverned:
                    governor.checkpoint()  # don't even start while the governor pauses
                with (explicit() if job.explicit else automatic()),                         (governor.deferred() if ungoverned else contextlib.nullcontext()):
                    job.settled = False
                    job.result = job.fn(job)
                if job.cancel_requested:  # cancelled after its last safe point: still cancelled
                    job.status = "cancelled"
                else:
                    job.status = "done"
                    job.progress = 1.0
            except JobCancelled:
                job.status = "cancelled"
            except ClipShiftError as exc:
                job.status = "cancelled" if job.cancel_requested else "error"
                job.error = {"message": redact(exc.message), "hint": redact(exc.hint)}
                if getattr(exc, "code", None):  # 1.2.78: the UI offers the matching fix (e.g. YouTube sign-in)
                    job.error["code"] = exc.code  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001 - shown in the UI, full trace in the terminal
                if job.cancel_requested:
                    job.status = "cancelled"
                else:
                    job.status = "error"
                    job.error = {"message": redact(f"{type(exc).__name__}: {exc}")[:600], "hint": None}
                    console.print(f"[red]Job {job.kind} failed:[/]\n{traceback.format_exc()}")
            finally:
                set_progress_sink(None)
                job.paused = False
                if lane == "gpu":  # after every GPU job: no model stays in VRAM (keep_alive 0)
                    governor.set_current_job(None)
                    _release_gpu()
                    gpugate.main_end(job)
                else:
                    if lane == "share" or gpugate.owns(job):  # only what this share loaded itself
                        _release_gpu(job)
                    governor.set_current_job(None)
                    gpugate.done(job)
                with self._lock:
                    job.finished = time.time()
                    self._remove_from_lane(job)
                    self._changed(job)
                    self._cv.notify_all()  # a job of another lane may have waited for this one (DATA_KINDS)
            _log_finished(job)
            if job.status == "done" and job.kind in ("transcribe", "highlights", "analyze") and job.project_id:
                _learn_speed(job)
            if job.status == "done" and job.then:
                try:
                    with (explicit() if job.explicit else automatic()):
                        job.then(job)
                except Exception:  # noqa: BLE001
                    console.print(f"[red]Follow-up of {job.kind} failed:[/]\n{traceback.format_exc()}")
            for cb in list(self.on_finished):
                try:
                    with automatic():  # listeners (Easy, publishing) are background logic
                        cb(job)
                except Exception:  # noqa: BLE001
                    console.print(f"[red]Job listener failed:[/]\n{traceback.format_exc()}")
            job.settled = True  # its next steps are queued now (every follow-up / listener error is caught above)


def _learn_speed(job: Job) -> None:
    """1.2.53: remember how fast this PC runs each step (for the time estimate before big jobs)."""
    try:
        from .. import perf
        from ..project import get_project

        if not job.started or not job.finished:
            return
        g = governor.get()
        paused = ((g.paused_total() - job.pause_base) if g else 0.0) + job.yield_seconds
        work = max(0.0, job.finished - job.started - paused)
        dur = float(get_project(job.project_id).load_meta().get("duration") or 0)
        perf.learn(job.kind, dur, work)
    except Exception:  # noqa: BLE001 - a speed note must never break the queue
        pass

