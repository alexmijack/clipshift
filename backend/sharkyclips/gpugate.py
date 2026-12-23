"""1.2.108: sharing goes first. Who may use the GPU's heavy models (Whisper, the local AI) right now.

Two kinds of work want the GPU at the same time:

  the analysis   the job of the "gpu" lane: transcription, highlights, AI titles, renders ... (minutes to hours)
  a share        a job outside that lane: the "share" lane's export / cover / swear check, an export inside a
                 TikTok / Instagram post. It starts at once, next to the analysis.

Encoding a clip (NVENC) needs little memory, so both run side by side while there is room. Only when it isn't
possible - the share needs a heavy model itself (Whisper listens to its bleeps), or the graphics memory is full -
the analysis STEPS ASIDE: at its next safe point (governor.checkpoint) it takes its model out of the graphics
memory, waits, puts the model back and goes on exactly where it was. Nothing starts over.

  park()      the analysis, at a safe point: wait while a share wants the GPU
  acquire()   a share, before it loads a heavy model: wait until the analysis stepped aside
  room()      a share, before it encodes: ask for room when the graphics memory is full
  done()      a share ended (its job's worker, always)

The one lock rule (the 1.2.101 freeze was two locks taken in two orders): `_cv` is the LAST lock. While it is
held nothing else is called or locked, and nobody calls park() / acquire() / room() while holding another lock
of ClipShift. A share can wait for the analysis, the analysis for a share, never both: a parked analysis
counts as "stepped aside" until it runs again.
"""

from __future__ import annotations

import contextlib
import threading
import time
from typing import Any, Callable, Iterator

MAIN = "main"
LINGER_S = 2.0  # several shares in a row: the analysis doesn't come back for the second between two of them
ENCODE_MB = 1100.0  # graphics memory one 1080x1920 decode + encode needs (measured ~700 MB), with some air
ROOM_WAIT_S = 20.0  # an encode waits this long at most for room (a full GPU falls back to the CPU encoder)
SHARE_KINDS = frozenset({"export", "cover_burn", "render", "swearscan", "voices", "platform_export", "post", "manual",
                         "upload", "slideshow_export", "slideshow_texts"})

_cv = threading.Condition(threading.Lock())
_main: Any = None  # the running job of the gpu lane
_parked = False  # it stepped aside (its model is out of the graphics memory)
_wants: dict[str, Any] = {}  # share job id -> the job: the analysis should step aside
_owner: Any = None  # the share job that may use heavy models now (one at a time)
_hold_until = 0.0
_tls = threading.local()
on_change: list[Callable[[], None]] = []  # the UI follows (called without any lock held)


# ------------------------------------------------------------------ who am I


def current() -> Any:
    from . import governor

    return governor.current_job() or getattr(_tls, "job", None)


@contextlib.contextmanager
def adopt(job: Any) -> Iterator[None]:
    """A helper thread works for `job` (a model loading in the background)."""
    old = getattr(_tls, "job", None)
    _tls.job = job
    try:
        yield
    finally:
        _tls.job = old


def slot(job: Any = None) -> str:
    """Whose heavy model is this: "main" (the analysis, the command line, tests) or a share job's own."""
    job = job if job is not None else current()
    if job is None or getattr(job, "lane", "gpu") == "gpu":
        return MAIN
    return str(getattr(job, "id", MAIN))


def is_share(job: Any) -> bool:
    return job is not None and getattr(job, "lane", "gpu") != "gpu" and getattr(job, "kind", None) in SHARE_KINDS


def _notify() -> None:
    for cb in list(on_change):
        try:
            cb()
        except Exception:  # noqa: BLE001 - only the display
            pass


def _check_cancel(job: Any) -> None:
    if job is not None and getattr(job, "cancel_requested", False):
        from .governor import JobCancelled

        raise JobCancelled()


def _ended(job: Any) -> bool:
    return getattr(job, "finished", None) is not None


# ------------------------------------------------------------------ the analysis' side


def main_begin(job: Any) -> None:
    global _main, _parked
    with _cv:
        _main, _parked = job, False


def main_end(job: Any) -> None:
    global _main, _parked
    with _cv:
        if _main is job:
            _main, _parked = None, False
        _cv.notify_all()


def _wanted() -> bool:
    """(_cv held) A share that ended without saying so never keeps the analysis waiting."""
    global _owner
    for k in [k for k, j in _wants.items() if _ended(j)]:
        _wants.pop(k, None)
    if _owner is not None and _ended(_owner):
        _owner = None
    return bool(_wants) or _owner is not None or time.monotonic() < _hold_until


def wanted(job: Any = None) -> bool:
    """Should this job step aside now? Cheap (no lock) for the common "no"."""
    if not (_wants or _owner is not None or time.monotonic() < _hold_until):
        return False
    return job is not None and getattr(job, "lane", None) == "gpu" and job is _main


def park(job: Any, release: Callable[[], None] | None = None) -> bool:
    """The analysis at a safe point: step aside while a share wants the GPU. Its heavy model leaves the
    graphics memory first (`release`, or the loaded one is put aside and loaded back after). True = it waited."""
    global _parked
    if not wanted(job):
        return False
    from . import memory

    aside = memory.put_aside(release)
    if aside is None:  # a model is being loaded in the background: the next safe point
        return False
    t0 = time.monotonic()
    with _cv:
        share = next(iter(_wants.values()), _owner)
        _parked = True
        _cv.notify_all()
    job.yield_since = t0
    job.yielding = "share" if share is None or is_share(share) else "paused"
    _notify()
    try:
        while True:
            with _cv:
                if not _wanted():
                    _parked = False
                    break
                _cv.wait(0.25)
            _check_cancel(job)  # (stays "stepped aside" until main_end: a share may be using the GPU)
    finally:
        job.yield_seconds = getattr(job, "yield_seconds", 0.0) + time.monotonic() - t0
        job.yielding = job.yield_since = None
        _notify()
    memory.bring_back(aside)
    return True


# ------------------------------------------------------------------ the share's side


def acquire() -> None:
    """Before a heavy model is loaded. The analysis itself (and the command line) just goes on; any other
    job waits until the analysis stepped aside and no other share uses a model. Kept until done()."""
    global _owner
    job = current()
    key = slot(job)
    if key == MAIN or _owner is job:
        return
    _check_cancel(job)
    if _ended(job):
        from .governor import JobCancelled

        raise JobCancelled()
    try:
        with _cv:
            _wants.setdefault(key, job)
        while True:
            with _cv:
                _wanted()  # (drops the ones that ended)
                if _owner is None and (_main is None or _parked):
                    _owner = job
                    return
                _cv.wait(0.25)
            _check_cancel(job)
    except BaseException:
        with _cv:
            _wants.pop(key, None)
            _cv.notify_all()
        raise


def room(need_mb: float = ENCODE_MB, wait_s: float = ROOM_WAIT_S) -> str:
    """Before a share encodes: "alone" (no analysis), "parallel" (enough graphics memory for both), "parked"
    (the analysis stepped aside), "cpu" (no NVIDIA card: asked, no need to wait), "timeout" (start anyway)."""
    job = current()
    key = slot(job)
    if key == MAIN:
        return "alone"
    with _cv:
        if _main is None:
            return "alone"
        if _parked:
            return "parked"
    free = free_vram_mb()
    if free is not None and free >= need_mb:
        return "parallel"
    with _cv:
        _wants.setdefault(key, job)
    if free is None:
        return "cpu"
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        _check_cancel(job)
        with _cv:
            if _main is None or _parked:
                return "parked"
            _cv.wait(0.25)
    return "timeout"


def free_vram_mb() -> float | None:
    from . import governor

    g = governor.get()
    s = g.sample if g is not None else None
    if s is None or s.vram_total_mb is None or s.vram_used_mb is None:
        return None
    return max(0.0, s.vram_total_mb - s.vram_used_mb)


def owns(job: Any) -> bool:
    return job is not None and _owner is job


def busy() -> bool:
    """A share uses a heavy model right now (the analysis' cleanup must not unload it)."""
    return _owner is not None


def done(job: Any) -> None:
    """The share needs the GPU no more: the analysis goes on (after LINGER_S, when nothing else follows)."""
    global _owner, _hold_until
    with _cv:
        had = _wants.pop(slot(job), None) is not None
        if _owner is job:
            _owner, had = None, True
        if had:
            _hold_until = time.monotonic() + LINGER_S
            _cv.notify_all()


def view() -> dict:
    with _cv:
        return {"main": getattr(_main, "id", None), "parked": _parked, "wants": list(_wants),
                "owner": getattr(_owner, "id", None)}


def reset() -> None:
    """Tests."""
    global _main, _parked, _owner, _hold_until
    with _cv:
        _main, _parked, _owner, _hold_until = None, False, None, 0.0
        _wants.clear()
        _cv.notify_all()
