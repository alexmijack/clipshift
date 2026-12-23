"""Local LLM through Ollama (free, runs on this computer).

* The model is picked by hardware (config `llm_model`: "auto" or an Ollama tag):
  8 GB+ VRAM (or Apple Silicon with 16 GB+) -> qwen3.5:9b, otherwise qwen3.5:4b.
* Answers use Ollama's structured output (a JSON schema). Every answer is validated
  here as well and the request is retried with the problems listed when it's wrong.
* GPU sharing: the LLM is registered with memory.exclusive_model, so Whisper and the
  LLM are never loaded at the same time. When a batch ends the model is unloaded
  (keep_alive 0) so the GPU is free again.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from . import config, hardware, memory
from .errors import ClipShiftError
from .jsonfix import repair_json
from .procs import no_window
from .ui import console

DEFAULT_MODEL = "qwen3.5:9b"
SMALL_MODEL = "qwen3.5:4b"
MODEL_SIZES_GB = {"qwen3.5:9b": 6.6, "qwen3.5:4b": 3.3, "qwen3.5:2b": 2.7, "qwen3:8b": 5.2, "qwen3:4b": 2.5}
BATCH_KEEP_ALIVE = "3m"  # while a batch runs; unloaded explicitly afterwards (and on pause)


def base_url() -> str:
    return str(config.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")


def _http():
    import requests

    return requests


# ------------------------------------------------------------------ install / server


def ollama_exe() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    candidates = []
    if os.name == "nt":
        candidates.append(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe")
    elif platform.system() == "Darwin":
        candidates += [Path("/Applications/Ollama.app/Contents/Resources/ollama"),
                       Path("/opt/homebrew/bin/ollama"), Path("/usr/local/bin/ollama")]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def install_command() -> list[str] | None:
    if os.name == "nt" and shutil.which("winget"):
        return ["winget", "install", "--id", "Ollama.Ollama", "-e", "--silent",
                "--accept-source-agreements", "--accept-package-agreements"]
    if platform.system() == "Darwin" and shutil.which("brew"):
        return ["brew", "install", "ollama"]
    return None


def install_hint() -> str:
    if os.name == "nt":
        return "winget install --id Ollama.Ollama -e   (or https://ollama.com/download)"
    if platform.system() == "Darwin":
        return "brew install ollama   (or https://ollama.com/download)"
    return "curl -fsSL https://ollama.com/install.sh | sh"


def server_version(timeout: float = 2.0) -> str | None:
    try:
        r = _http().get(f"{base_url()}/api/version", timeout=timeout)
        return r.json().get("version") if r.ok else None
    except Exception:
        return None


def ensure_server(start_timeout: float = 30.0) -> str:
    """Make sure the Ollama server answers; start `ollama serve` if needed."""
    v = server_version()
    if v:
        return v
    exe = ollama_exe()
    if exe is None:
        raise ClipShiftError("Ollama (the free local LLM runner) is not installed.",
                               f"Run `python cli.py doctor` or install it: {install_hint()}")
    # A server we start is our child: inside the web server's job / process group, so it gets
    # the governor's priority and is stopped together with ClipShift (no orphans).
    # Hidden console, NOT detached: ollama starts llama-server / gpu-discover all the time, and
    # those inherit this console; a detached ollama makes each of them open a new window.
    subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, **no_window())
    t0 = time.time()
    while time.time() - t0 < start_timeout:
        time.sleep(0.5)
        v = server_version()
        if v:
            return v
    raise ClipShiftError("Ollama is installed but its server didn't start.",
                           "Start the Ollama app once, or run `ollama serve` in a terminal.")


# ------------------------------------------------------------------ models


def fast_analysis() -> bool:
    from . import perf

    return bool(config.get("fast_analysis")) or perf.light()  # 1.2.53: Light = fewer title drafts


def request_timeout() -> float:
    """Seconds one LLM answer may take. On the CPU a long prompt + answer can pass 10 minutes on a
    4-thread laptop (1.2.53 low-end profile): give it 30 minutes there instead of failing."""
    from . import perf

    return 600.0 if perf.device() == "gpu" else 1800.0


def fast_model() -> str:
    return str(config.get("llm_fallback_model") or SMALL_MODEL)


def choose_model(ignore_fast: bool = False) -> str:
    """config llm_model ("auto" = by hardware); "Fast analysis" always uses the small model,
    and so does Silent mode while you're using the PC (governor)."""
    from . import governor, perf

    wanted = str(config.get("llm_model") or "auto")
    k = perf.knobs()
    if k["light"] and k["llm_model"] and wanted == "auto":
        return k["llm_model"]  # 1.2.53 Light preset: a 2B model that fits next to Whisper in 8 GB
    if (fast_analysis() or governor.prefer_small_llm()) and not ignore_fast:
        return fast_model()
    if wanted != "auto":
        return wanted
    hw = hardware.detect_hardware()
    gpu = hw.best_nvidia
    if gpu and gpu.vram_gb >= 7.5:
        return DEFAULT_MODEL
    if hw.apple_silicon and hw.ram_total_gb >= 15:
        return DEFAULT_MODEL
    return str(config.get("llm_fallback_model") or SMALL_MODEL)


def metadata_boost() -> bool:
    """Titles and descriptions get the stronger setup (the big model, more drafts) when the PC
    is idle or in Turbo mode: quality over speed. Config "metadata_quality": auto | best | normal."""
    from . import governor

    from . import perf

    q = str(config.get("metadata_quality") or "auto")
    if perf.light() and q != "best":  # a slow PC never loads the big model by itself
        return False
    if q == "best":
        return True
    if q == "normal":
        return False
    return governor.full_speed()


def installed_models() -> list[str]:
    try:
        r = _http().get(f"{base_url()}/api/tags", timeout=10)
        return [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return []


def vision_models() -> list[str]:
    """1.2.117: the installed models that can look at pictures (Ollama says so itself)."""
    try:
        r = _http().get(f"{base_url()}/api/tags", timeout=10)
        models = r.json().get("models", [])
    except Exception:  # noqa: BLE001
        return []
    out = []
    for m in models:
        can = m.get("capabilities")
        if can is None:  # an older Ollama: ask about this one
            try:
                can = _http().post(f"{base_url()}/api/show", json={"model": m["name"]}, timeout=10).json().get("capabilities")
            except Exception:  # noqa: BLE001
                can = None
        if "vision" in (can or []):
            out.append(m["name"])
    return out


def has_model(name: str) -> bool:
    names = installed_models()
    return name in names or (":" not in name and f"{name}:latest" in names)


def pull_model(name: str, on_progress: Callable[[str, float | None], None] | None = None,
               attempts: int = 6) -> None:
    """Download a model. Network hiccups are retried; Ollama resumes partial downloads."""
    for attempt in range(1, attempts + 1):
        try:
            return _pull_once(name, on_progress)
        except ClipShiftError as exc:
            transient = any(k in exc.message.lower() for k in
                            ("max retries", "timeout", "connect", "reset", "eof", "tls", "temporarily"))
            if not transient or attempt == attempts:
                raise
            if attempt >= 2 and _is_local_server():
                # Ollama's own downloader keeps failing (seen with broken IPv6): fetch the
                # files ourselves over IPv4 from the same registry.
                console.print("[yellow]Ollama's download keeps failing; downloading the model "
                              "files directly instead ...[/]")
                return direct_pull(name, on_progress)
            console.print(f"[yellow]Download interrupted ({attempt}/{attempts}), resuming ...[/]")
            time.sleep(min(30, 3 * attempt))
        except OSError as exc:  # requests connection errors
            if attempt == attempts:
                raise ClipShiftError(f"Couldn't reach Ollama to download '{name}': {exc}") from exc
            time.sleep(3 * attempt)


def _is_local_server() -> bool:
    return any(h in base_url() for h in ("127.0.0.1", "localhost", "[::1]"))


def models_dir() -> Path:
    env = os.environ.get("OLLAMA_MODELS")
    return Path(env).expanduser() if env else Path.home() / ".ollama" / "models"


@contextmanager
def _ipv4_only() -> Iterator[None]:
    """Make `requests` connect over IPv4 (some networks have IPv6 that never answers)."""
    import socket

    import urllib3.util.connection as conn

    old = conn.allowed_gai_family
    conn.allowed_gai_family = lambda: socket.AF_INET
    try:
        yield
    finally:
        conn.allowed_gai_family = old


def direct_pull(name: str, on_progress: Callable[[str, float | None], None] | None = None) -> None:
    """Download a model from registry.ollama.ai into Ollama's model folder (resumable,
    sha256-verified). Ollama picks it up without a restart."""
    import hashlib

    requests = _http()
    model, _, tag = name.partition(":")
    tag = tag or "latest"
    repo = model if "/" in model else f"library/{model}"
    reg = "https://registry.ollama.ai/v2"
    root = models_dir()
    blobs = root / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    with _ipv4_only(), requests.Session() as http:
        r = http.get(f"{reg}/{repo}/manifests/{tag}", timeout=30,
                     headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"})
        if not r.ok:
            raise ClipShiftError(f"Model '{name}' not found in the Ollama registry ({r.status_code}).")
        manifest = r.json()
        layers = [manifest["config"], *manifest["layers"]]
        total = sum(int(x["size"]) for x in layers)
        done = 0
        for layer in layers:
            digest, size = layer["digest"], int(layer["size"])
            dest = blobs / digest.replace(":", "-")
            if dest.is_file() and dest.stat().st_size == size:
                done += size
                continue
            part = dest.with_name(dest.name + "-sharkyclips-partial")
            for attempt in range(8):
                have = part.stat().st_size if part.is_file() else 0
                headers = {"Range": f"bytes={have}-"} if have else {}
                try:
                    with http.get(f"{reg}/{repo}/blobs/{digest}", headers=headers, stream=True,
                                  timeout=(15, 60)) as resp:
                        if resp.status_code not in (200, 206):
                            raise OSError(f"HTTP {resp.status_code}")
                        if resp.status_code == 200:
                            have = 0
                        with open(part, "ab" if have else "wb") as f:
                            for chunk in resp.iter_content(1 << 20):
                                f.write(chunk)
                                have += len(chunk)
                                if on_progress:
                                    on_progress(f"downloading {digest[7:19]}", (done + have) / total)
                    break
                except (OSError, requests.RequestException) as exc:
                    if attempt == 7:
                        raise ClipShiftError(f"Model download failed: {exc}",
                                               "Check your internet connection and run it again; "
                                               "the download resumes.") from exc
                    time.sleep(2 + 2 * attempt)
            h = hashlib.sha256()
            with open(part, "rb") as f:
                while chunk := f.read(8 << 20):
                    h.update(chunk)
            if "sha256:" + h.hexdigest() != digest:
                part.unlink(missing_ok=True)
                raise ClipShiftError(f"Downloaded file for '{name}' is corrupt (checksum mismatch).",
                                       "Run the command again to re-download it.")
            part.replace(dest)
            done += size
        mdir = root / "manifests" / "registry.ollama.ai" / repo
        mdir.mkdir(parents=True, exist_ok=True)
        (mdir / tag).write_text(json.dumps(manifest), encoding="utf-8")
    if on_progress:
        on_progress("success", 1.0)
    if not has_model(name):
        raise ClipShiftError(f"Downloaded '{name}' but Ollama doesn't list it.",
                               "Restart Ollama (quit it from the tray) and try again.")


def _pull_once(name: str, on_progress: Callable[[str, float | None], None] | None) -> None:
    with _http().post(f"{base_url()}/api/pull", json={"model": name, "stream": True},
                      stream=True, timeout=(10, 600)) as r:
        if not r.ok:
            raise ClipShiftError(f"Ollama couldn't download '{name}': {r.text[:300]}")
        for line in r.iter_lines():
            if not line:
                continue
            msg = json.loads(line)
            if msg.get("error"):
                raise ClipShiftError(f"Ollama couldn't download '{name}': {msg['error']}",
                                       "Check the model name and your internet connection.")
            if on_progress:
                total, done = msg.get("total"), msg.get("completed")
                on_progress(msg.get("status", ""), (done / total) if total and done is not None else None)


def ensure_model(name: str) -> None:
    if has_model(name):
        return
    from .ui import download_progress

    size = MODEL_SIZES_GB.get(name)
    console.print(f"Downloading LLM [bold]{name}[/]" + (f" (~{size} GB, one time)" if size else "") + " ...")
    with download_progress() as prog:
        task = prog.add_task("Downloading LLM", total=100)

        def cb(status: str, frac: float | None) -> None:
            if frac is not None:
                prog.update(task, completed=frac * 100)

        pull_model(name, cb)
        prog.update(task, completed=100)


def loaded_models() -> list[str]:
    try:
        r = _http().get(f"{base_url()}/api/ps", timeout=3)
        return [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return []


def gpu_share(name: str) -> float | None:
    """Part of a loaded model that sits in GPU memory (1.0 = fully on the GPU)."""
    try:
        r = _http().get(f"{base_url()}/api/ps", timeout=3)
        for m in r.json().get("models", []):
            if m.get("name") == name and m.get("size"):
                return float(m.get("size_vram", 0)) / float(m["size"])
    except Exception:
        pass
    return None


def unload(name: str) -> None:
    try:
        _http().post(f"{base_url()}/api/generate", json={"model": name, "keep_alive": 0}, timeout=30)
    except Exception:
        pass


def unload_all() -> None:
    """Free the GPU from any Ollama model (called before Whisper loads). Cheap if none."""
    if not server_version(timeout=0.5):
        return
    for name in loaded_models():
        unload(name)


# ------------------------------------------------------------------ validation


def validate(value: Any, schema: dict, path: str = "$") -> list[str]:
    """Small JSON-schema subset validator (type, enum, min/max, lengths, required)."""
    errs: list[str] = []
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "boolean": bool,
             "integer": int, "number": (int, float)}
    if t and not isinstance(value, types[t]) or (t in ("integer", "number") and isinstance(value, bool)):
        return [f"{path} must be {t}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path} must be one of {schema['enum']}")
    if t in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path} must be >= {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path} must be <= {schema['maximum']}")
    if t == "string":
        if len(value.strip()) < schema.get("minLength", 0):
            errs.append(f"{path} is too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path} is longer than {schema['maxLength']} characters")
    if t == "array":
        if len(value) < schema.get("minItems", 0):
            errs.append(f"{path} needs at least {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path} has more than {schema['maxItems']} items")
        for i, item in enumerate(value):
            errs += validate(item, schema.get("items", {}), f"{path}[{i}]")
    if t == "object":
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}.{k} is missing")
        for k, sub in schema.get("properties", {}).items():
            if k in value:
                errs += validate(value[k], sub, f"{path}.{k}")
    return errs


# ------------------------------------------------------------------ session



STEADY_SEED = 42  # 1.2.100: the seed of every temperature-0 call (same prompt -> same answer)


def steady_temperature(temperature: float, attempt: int) -> float:
    """The temperature of one attempt: 0 stays 0 (deterministic calls: scores, checks); a creative
    call cools down a little on every retry, never below 0.1."""
    if temperature <= 0:
        return 0.0
    return max(0.1, temperature - 0.15 * attempt)

class LLM:
    """One loaded Ollama model. Use through `session()`."""

    def __init__(self, model: str, num_ctx: int, auto: bool = False):
        self.model = model
        self.num_ctx = num_ctx
        self.auto = auto  # picked by choose_model(): may step down to the small model
        self.placement: dict = {}  # num_gpu / num_thread from the governor's budget
        self.calls = 0
        self.seconds = 0.0
        self.retries = 0
        self.tokens_out = 0
        self.gen_seconds = 0.0  # pure generation time, for tokens/second

    def warm_up(self) -> None:
        t0 = time.perf_counter()
        self.placement = placement(self.model, self.num_ctx)
        r = _http().post(f"{base_url()}/api/generate",
                         json={"model": self.model, "prompt": "", "keep_alive": BATCH_KEEP_ALIVE,
                               "options": {"num_ctx": self.num_ctx, **self.placement}}, timeout=600)
        if not r.ok:
            raise ClipShiftError(f"Ollama couldn't load '{self.model}': {r.text[:300]}",
                                   "Run `python cli.py doctor`.")
        self.load_seconds = time.perf_counter() - t0

    def json(self, system: str, prompt: str, schema: dict, *, temperature: float = 0.6,
             retries: int = 3, check: Callable[[dict], list[str]] | None = None,
             soft: Callable[[dict], list[str]] | None = None, num_predict: int = 1800,
             seed: int | None = None, images: list[str] | None = None) -> dict:
        """Ask for JSON that matches `schema` (+ optional extra `check`). Retries on bad output.

        temperature 0 (1.2.100): greedy decoding with a fixed seed on every attempt, so the same
        prompt gives the same answer run after run (scores, checks); creative calls keep theirs.

        `soft` problems are asked to be fixed too, but when the retries run out an answer
        with only soft problems is still returned (listed in data["_soft_errors"])."""
        best_soft: dict | None = None
        from . import perf

        if perf.light():  # 1.2.53: each retry costs minutes on a slow CPU; Easy falls back to templates
            retries = min(retries, 1)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        if images:  # 1.2.117: base64 pictures for a model that can look at them (vision_models)
            messages[1]["images"] = images
        last_errors: list[str] = []
        for attempt in range(retries + 1):
            self._safe_point()
            t0 = time.perf_counter()
            options = {"temperature": steady_temperature(temperature, attempt),
                       "num_ctx": self.num_ctx, "num_predict": num_predict, **self.placement}
            if seed is not None or temperature <= 0:
                options["seed"] = STEADY_SEED if seed is None else int(seed)
            body = {"model": self.model, "messages": messages, "format": schema, "stream": False,
                    "think": False, "keep_alive": BATCH_KEEP_ALIVE, "options": options}
            try:
                r = _http().post(f"{base_url()}/api/chat", json=body, timeout=request_timeout())
            except _http().exceptions.Timeout as exc:  # one slow answer skips this clip, not the run
                raise ClipShiftError("The AI took too long to answer (this PC is busy or slow).",
                                       "Turn on Light mode in Settings > Performance.") from exc
            self.calls += 1
            self.seconds += time.perf_counter() - t0
            if not r.ok:
                raise ClipShiftError(f"Ollama error: {r.text[:300]}")
            resp = r.json()
            self.tokens_out += int(resp.get("eval_count") or 0)
            self.gen_seconds += (resp.get("eval_duration") or 0) / 1e9
            content = resp.get("message", {}).get("content", "")
            soft_errors: list[str] = []
            cut = resp.get("done_reason") == "length"  # #44: the answer hit num_predict mid-string
            try:
                data = json.loads(content)
            except json.JSONDecodeError as exc:
                data = repair_json(content)  # #44: close the cut-off string / lists / objects
                cut = cut or data is not None or "Unterminated" in exc.msg or exc.pos >= len(content.rstrip()) - 1
                if data is None:
                    last_errors = [f"not valid JSON ({exc.msg})"]
            if data is not None:
                last_errors = validate(data, schema)
                if not last_errors:
                    last_errors = check(data) if check else []
                    soft_errors = soft(data) if soft and not last_errors else []
            if not last_errors and not soft_errors:
                return data
            if not last_errors and (best_soft is None or len(soft_errors) < len(best_soft["_soft_errors"])):
                best_soft = {**data, "_soft_errors": soft_errors}
            if best_soft is not None and attempt >= 1:
                return best_soft  # soft problems get one retry; the caller cleans up the rest
            last_errors = last_errors + soft_errors
            self.retries += 1
            if cut and last_errors:  # #44: more room and a shorter answer, not the same long one again
                num_predict = min(6000, int(num_predict * 2))
                messages = messages[:2] + [{"role": "user", "content": (
                    "Your last answer was too long and got cut off. Answer again with the complete JSON, "
                    "and keep every text value short (one short sentence at most).")}]
                continue
            messages = messages[:2] + [
                {"role": "assistant", "content": content[:4000]},
                {"role": "user", "content": "Your answer has problems:\n- " + "\n- ".join(last_errors[:12])
                 + "\nAnswer again with the complete corrected JSON."}]
        if best_soft is not None:
            return best_soft
        raise ClipShiftError(f"The LLM kept giving invalid answers: {'; '.join(last_errors[:5])}",
                               "Try again, or set a different `llm_model` in the config.")


    def yes_prob(self, system: str, prompt: str, yes: tuple[str, ...], no: tuple[str, ...]) -> float | None:
        """1.2.84: the model's probability of answering yes (one answer token, from Ollama's
        logprobs) = a score from 0 to 1 instead of a hard yes / no. None when this Ollama gives
        no logprobs (older than 0.12) or the answer token is neither."""
        self._safe_point()
        t0 = time.perf_counter()
        body = {"model": self.model, "stream": False, "think": False, "keep_alive": BATCH_KEEP_ALIVE,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "logprobs": True, "top_logprobs": 10,
                "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": 1, **self.placement}}
        try:
            r = _http().post(f"{base_url()}/api/chat", json=body, timeout=request_timeout())
        except _http().exceptions.RequestException:
            return None
        self.calls += 1
        self.seconds += time.perf_counter() - t0
        if not r.ok:
            return None
        lps = r.json().get("logprobs") or []
        if not lps:
            return None
        top = lps[0].get("top_logprobs") or [lps[0]]
        import math

        def mass(words: tuple[str, ...]) -> float:
            return sum(math.exp(float(t.get("logprob", -99))) for t in top
                       if str(t.get("token") or "").strip().upper() in words)

        y, n = mass(yes), mass(no)
        return y / (y + n) if y + n > 0 else None

    def _safe_point(self) -> None:
        """Before every request: wait while the governor pauses (with the model unloaded, so
        the VRAM is free for the game), and step down to the small model when Silent mode
        wants it (the user came back)."""
        from . import governor

        if governor.checkpoint(release=lambda: unload(self.model)):
            self.placement = placement(self.model, self.num_ctx)  # other apps may use more now
        if self.auto and governor.prefer_small_llm() and self.model != fast_model():
            small = fast_model()
            if has_model(small):
                console.print(f"[dim]You're using the PC: switching the AI to {small}.[/]")
                unload(self.model)
                self.model = small
                self.placement = placement(small, self.num_ctx)

    @property
    def tokens_per_second(self) -> float:
        return self.tokens_out / self.gen_seconds if self.gen_seconds else 0.0


def _release(llm: LLM) -> None:
    unload(llm.model)


VISION_SHARE = 0.86  # 1.2.99: of a vision model's file, what loads for text (the image encoder stays off)


def _model_layout(name: str) -> tuple[float | None, int | None]:
    """(MB that load on the GPU for text, number of layers) of an installed model. 1.2.99: a vision model's
    file (qwen3.5) carries an image encoder that text requests never load (measured on qwen3.5:9b: 6247 MB
    file, 5347 MB loaded with a 4k context)."""
    size = layers = None
    try:
        for m in _http().get(f"{base_url()}/api/tags", timeout=5).json().get("models", []):
            if m.get("name") == name:
                size = float(m.get("size") or 0) / 1048576 or None
        info = _http().post(f"{base_url()}/api/show", json={"model": name}, timeout=10).json()
        for k, v in (info.get("model_info") or {}).items():
            if k.endswith(".block_count"):
                layers = int(v)
        if size and "vision" in (info.get("capabilities") or []):
            size *= VISION_SHARE
    except Exception:  # noqa: BLE001
        pass
    return size, layers


def gpu_need_mb(size_mb: float, num_ctx: int) -> float:
    """VRAM a model needs fully on the GPU: its weights + the GPU runtime / work buffers (~1 GB, measured
    on an RTX 5070 Laptop: 6507 MB for qwen3.5:9b at 8k context) + the context cache (small on qwen3.5:
    +130 MB from 4k to 8k)."""
    return size_mb * 1.02 + 1000 + num_ctx / 8192 * 250


def placement(name: str, num_ctx: int) -> dict:
    """Ollama options that keep the governor's VRAM headroom free: if the whole model doesn't
    fit the budget, only part of its layers go on the GPU (the rest runs on the CPU, slower)."""
    from . import governor

    from . import perf

    k = perf.knobs()
    base: dict = {}
    if k["device"] == "cpu":
        # 1.2.53: CPU only / no usable GPU: num_gpu 0 keeps Ollama off a weak integrated GPU
        # (Vulkan on Intel UHD is slower than the CPU and eats the shared RAM). Issue #10: not
        # off a dedicated Radeon RX / Intel Arc card, Ollama runs the LLM there.
        if not perf.llm_on_gpu():
            base["num_gpu"] = 0
        if k.get("llm_threads"):
            base["num_thread"] = k["llm_threads"]
    g = governor.get()
    if g is None:
        return base
    opts: dict = dict(base) if g.full_speed() else {**base, "num_thread": max(1, min(
        governor.cpu_threads(), base.get("num_thread") or 999))}
    if k["device"] == "cpu":
        return opts
    if governor.llm_vram_budget_mb() is None or not hardware.detect_hardware().best_nvidia:
        return opts
    size, layers = _model_layout(name)
    if not size or not layers:
        return opts
    need = gpu_need_mb(size, num_ctx)
    budget = _settled_budget(need)
    if budget is None:
        return opts
    if need > budget:
        share = max(0.0, (budget - (need - size * 1.02)) / (size * 1.02))
        opts["num_gpu"] = int(layers * share)
        console.print(f"[dim]GPU memory budget {budget:.0f} MB: {opts['num_gpu']}/{layers} layers of "
                      f"{name} on the GPU, the rest on the CPU.[/]")
    else:
        # 1.2.99: it fits: ALL layers on the GPU. Left alone, Ollama's own estimate kept ~15 % on the CPU
        # (measured 39 tokens/s instead of 52-55)
        opts["num_gpu"] = layers + 1
    return opts


def _loaded_models() -> list[str]:
    try:
        return [m.get("name") or "" for m in _http().get(f"{base_url()}/api/ps", timeout=3).json().get("models") or []]
    except Exception:  # noqa: BLE001
        return []


def _settled_budget(need: float, wait_s: float = 12.0) -> float | None:
    """1.2.99: the VRAM budget once the GPU has settled. Ollama unloads a model in the background (keep_alive 0
    returns at once) and Whisper's memory is freed a moment after its pass: a budget read right then was far
    too small (947 MB, 0 of 32 layers). Waits (at most wait_s) until no model is loaded and the fresh reading
    leaves room for `need`, else returns the best reading seen."""
    from . import governor

    best = governor.llm_vram_budget_mb(fresh=True)
    t_end = time.monotonic() + wait_s
    while (best is not None and best < need) and time.monotonic() < t_end:
        time.sleep(1.0 if _loaded_models() else 0.5)
        b = governor.llm_vram_budget_mb(fresh=True)
        if b is not None:
            best = max(best, b)
    return best


@contextmanager
def session(model: str | None = None, auto: bool | None = None) -> Iterator[LLM]:
    """Load the LLM as the only heavy model (Whisper is unloaded first); unload it afterwards."""
    ensure_server()
    name = model or choose_model()
    auto = model is None if auto is None else auto
    from . import perf

    try:
        ensure_model(name)
    except Exception:
        # Light model not downloadable (offline / unknown tag): the normal small model
        if name != perf.LIGHT_LLM:
            raise
        name = str(config.get("llm_fallback_model") or SMALL_MODEL)
        ensure_model(name)
    num_ctx = int(config.get("llm_num_ctx") or 8192)
    if perf.light():
        num_ctx = min(num_ctx, perf.LIGHT_CTX)

    def load() -> LLM:
        nonlocal name
        llm = LLM(name, num_ctx, auto=auto)
        console.print(f"Loading LLM [bold]{name}[/] ...")
        try:
            llm.warm_up()
        except ClipShiftError as exc:
            # 1.2.53: never crash on low memory. Ollama refuses a model that doesn't fit the free
            # RAM: try the small Light model once, else a plain message with the fix.
            if "memory" not in exc.message.lower():
                raise
            if name != perf.LIGHT_LLM:
                console.print(f"[yellow]Not enough free memory for {name}: trying {perf.LIGHT_LLM}.[/]")
                try:
                    ensure_model(perf.LIGHT_LLM)
                    name = perf.LIGHT_LLM
                    llm = LLM(name, min(num_ctx, perf.LIGHT_CTX), auto=auto)
                    llm.warm_up()
                except ClipShiftError:
                    llm = None
            else:
                llm = None
            if llm is None:
                raise ClipShiftError(
                    "There isn't enough free memory for the AI right now.",
                    "Close games and big browser tabs, or turn on Light mode in Settings > Performance. "
                    "Your clips are found anyway; only the AI titles wait.") from exc
        share = gpu_share(name)
        if share is not None and share < 0.8 and (hardware.detect_hardware().best_nvidia
                                                   or hardware.detect_hardware().apple_silicon):
            console.print(f"[yellow]Only {share:.0%} of the LLM fits on the GPU (other apps are using "
                          f"its memory), so it runs slower. Close GPU-heavy apps or set "
                          f'"llm_model": "{config.get("llm_fallback_model") or SMALL_MODEL}".[/]')
        return llm

    with memory.exclusive_model(f"llm:{name}", load, release=_release) as llm:
        yield llm


class LazyLLM:
    """Like session(), but the model is only loaded when the first question is asked
    (a run where every answer is cached never touches the GPU)."""

    def __init__(self, model: str, auto: bool = False):
        from contextlib import ExitStack

        self.model = model
        self.auto = auto
        self._stack = ExitStack()
        self._llm: LLM | None = None

    def _get(self) -> LLM:
        if self._llm is None:
            self._llm = self._stack.enter_context(session(self.model, auto=self.auto))
        return self._llm

    def json(self, *args, **kwargs) -> dict:
        return self._get().json(*args, **kwargs)

    def yes_prob(self, *args, **kwargs) -> float | None:
        return self._get().yes_prob(*args, **kwargs)

    def __getattr__(self, name: str):  # calls, retries, seconds, tokens_per_second, load_seconds
        if self._llm is None:
            return 0
        return getattr(self._llm, name)

    def close(self) -> None:
        self._stack.close()


@contextmanager
def lazy_session(model: str | None = None) -> Iterator[LazyLLM]:
    lz = LazyLLM(model or choose_model(), auto=model is None)
    try:
        yield lz
    finally:
        lz.close()
