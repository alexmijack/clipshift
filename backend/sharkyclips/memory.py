"""Load/release heavy models so only ONE is ever on the GPU at a time.

Whisper (this phase) and a local LLM (later phases) share the same GPU. Use
`exclusive_model()` for anything big: it unloads whatever was loaded before,
and fully releases the new model when the block ends (even on errors/Ctrl+C).

    with exclusive_model("whisper", load_fn) as model:
        ...
"""

from __future__ import annotations

import gc
import sys
from contextlib import contextmanager
from typing import Any, Callable, Iterator

# 1.2.108: one heavy model per SLOT: "main" (the analysis, the command line) and the share job that stepped in
# front of it (gpugate.py keeps them from being on the GPU together). A slot only ever releases its own model.
_slots: dict[str, dict[str, Any]] = {}  # slot -> {"name", "obj", "release"}
_loading: dict[str, list] = {}  # slot -> threads that load a model in the background


def _slot() -> str:
    from . import gpugate

    return gpugate.slot()


def loading(thread) -> None:
    """A background thread loads this slot's heavy model (voices/engines.EarlyWhisper)."""
    _loading.setdefault(_slot(), []).append(thread)


def put_aside(release: Callable[[], None] | None = None) -> list | None:
    """The analysis steps aside (gpugate.park): its model leaves the graphics memory, the rest of its state
    stays. Returns what bring_back() needs, or None when it can't right now (a model is still loading)."""
    threads = [t for t in _loading.pop(_slot(), []) if t.is_alive()]
    for t in threads:
        t.join(30)
    still = [t for t in threads if t.is_alive()]
    if still:
        _loading[_slot()] = still
        return None
    if release is not None:
        try:
            release()
        except Exception:  # noqa: BLE001
            pass
    entry = _slots.get(_slot())
    if entry is None:
        return []
    if str(entry["name"]).startswith("llm:"):
        from . import llm

        llm.unload(entry["obj"].model)  # Ollama loads it again with the next question
        return []
    back = []
    seen: set[int] = set()
    node = entry["obj"]
    for _ in range(4):  # faster-whisper: pipeline -> WhisperModel -> ctranslate2 Whisper (see release_model)
        if node is None or id(node) in seen:
            break
        seen.add(id(node))
        if (callable(getattr(node, "unload_model", None)) and callable(getattr(node, "load_model", None))
                and str(getattr(node, "device", "cuda")) != "cpu"):
            try:
                node.unload_model()
                back.append(node)
            except Exception:  # noqa: BLE001 - it stays loaded; the share's load steps down if it doesn't fit
                pass
        node = getattr(node, "model", None)
    if back:
        gc.collect()
    return back


def bring_back(aside: list) -> None:
    """The analysis goes on: its model is loaded again (other apps may need a moment to free the memory)."""
    import time

    for node in aside:
        for attempt in range(6):
            try:
                node.load_model()
                break
            except Exception:  # noqa: BLE001 - out of memory for now
                if attempt == 5:
                    raise
                time.sleep(2.0 * (attempt + 1))


def release_model(obj: Any) -> None:
    """Free a model object and its GPU memory. Safe to call with None or twice."""
    if obj is None:
        return
    # Engines / pipelines that know how to clean up after themselves.
    close = getattr(obj, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass
    # faster-whisper: BatchedInferencePipeline.model -> WhisperModel.model -> ctranslate2 Whisper
    seen: set[int] = set()
    node = obj
    for _ in range(4):
        if node is None or id(node) in seen:
            break
        seen.add(id(node))
        unload = getattr(node, "unload_model", None)
        if callable(unload):
            try:
                unload()  # ctranslate2 frees the weights from VRAM right away
            except Exception:
                pass
        node = getattr(node, "model", None)
    clear_framework_caches()
    gc.collect()


def clear_framework_caches() -> None:
    # MLX (Apple Silicon): mlx-whisper keeps the last model in a class-level holder.
    if "mlx_whisper" in sys.modules:
        try:
            from mlx_whisper.transcribe import ModelHolder

            ModelHolder.model = None
            ModelHolder.model_path = None
        except Exception:
            pass
    if "mlx.core" in sys.modules:
        try:
            import mlx.core as mx

            (getattr(mx, "clear_cache", None) or mx.metal.clear_cache)()
        except Exception:
            pass
    # PyTorch, in case a later phase uses it.
    if "torch" in sys.modules:
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def release_current() -> None:
    """Unload whatever heavy model is currently registered."""
    entry = _slots.pop(_slot(), None)
    if entry is not None:
        entry["release"](entry["obj"])
        gc.collect()


def register(name: str, obj: Any, release: Callable[[Any], None] = release_model) -> None:
    """Mark obj as THE loaded heavy model (unloading any previous one first).

    Call release_current() before loading when possible, so two models never
    overlap in memory even briefly.
    """
    cur = _slots.get(_slot())
    if cur is not None and cur["obj"] is not obj:
        release_current()
    _slots[_slot()] = {"name": name, "obj": obj, "release": release}


@contextmanager
def exclusive_model(name: str, loader: Callable[[], Any],
                    release: Callable[[Any], None] = release_model) -> Iterator[Any]:
    """Load a model as the only heavy model in memory; release it on exit."""
    from . import gpugate

    gpugate.acquire()  # 1.2.108: a share waits here until the analysis stepped aside
    release_current()
    obj = loader()
    _slots[_slot()] = {"name": name, "obj": obj, "release": release}
    try:
        yield obj
    finally:
        cur = _slots.get(_slot())
        if cur is not None and cur["obj"] is obj:
            release_current()
        else:
            release(obj)
        del obj
        gc.collect()
