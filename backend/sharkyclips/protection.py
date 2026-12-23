"""ClipShift runtime integrity checks (tamper-evident deterrent, not DRM).

The app is open Python on the user's own PC, so no client-side check is unbreakable. What this
module does is make casual edits of the shipped Python files visible:

1.  **Integrity manifest** — a release build runs ``write_manifest(backend_dir)`` which stores
    SHA-256 hashes of the key files in ``sharkyclips/integrity.json`` (gitignored, generated at
    build/release time, never committed). At startup ``check_protection()`` compares the files
    against that manifest. Without a manifest (source checkout / tests) it reports nothing.
2.  **Anti-debug hint** — on Windows asks the kernel whether a debug port is open. Only a
    warning: a developer legitimately runs under a debugger.

Real subscription protection is the signed license (``license.py``) and the merchant relay:
the app only has the RSA public key, the private signing key never ships.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Iterable

INTEGRITY_FILES: tuple[str, ...] = (
    "cli.py",
    "sharkyclips/license.py",
    "sharkyclips/protection.py",
    "sharkyclips/render.py",
    "sharkyclips/web/app.py",
    "sharkyclips/web/security.py",
    "sharkyclips/web/studio.py",
)
MANIFEST_FILE = "integrity.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest_path(backend_dir: Path) -> Path:
    return Path(backend_dir) / "sharkyclips" / MANIFEST_FILE


def build_manifest(backend_dir: Path, files: Iterable[str] = INTEGRITY_FILES) -> dict[str, str]:
    """{relative path: sha256 hex} for the files that exist in ``backend_dir``."""
    root = Path(backend_dir)
    out: dict[str, str] = {}
    for rel in files:
        path = root / rel
        if path.is_file():
            out[rel] = sha256_file(path)
    return out


def write_manifest(backend_dir: Path, files: Iterable[str] = INTEGRITY_FILES,
                   dest: Path | None = None) -> Path:
    """Write the release integrity manifest (release/build script only)."""
    root = Path(backend_dir)
    target = dest or manifest_path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"v": 1, "files": build_manifest(root, files)}, indent=2, sort_keys=True),
                      encoding="utf-8")
    return target


def load_manifest(backend_dir: Path) -> dict[str, str]:
    path = manifest_path(backend_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return {}
    return {str(k): str(v) for k, v in files.items() if isinstance(v, str)}


def verify_integrity(backend_dir: Path) -> list[str]:
    """Return the list of problems (empty = intact or no manifest in this build)."""
    root = Path(backend_dir)
    manifest = load_manifest(root)
    if not manifest:
        return []
    failed: list[str] = []
    for rel, expected in manifest.items():
        if rel not in INTEGRITY_FILES:
            continue
        path = root / rel
        if not path.is_file():
            failed.append(f"missing: {rel}")
            continue
        if sha256_file(path) != expected:
            failed.append(f"tampered: {rel}")
    return failed


def is_debugger_present() -> bool:
    """Windows-only hint: True when a debug port is open on this process."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        ntdll = ctypes.WinDLL("ntdll")
        fn = ntdll.NtQueryInformationProcess
        fn.argtypes = [wintypes.HANDLE, wintypes.ULONG, wintypes.LPVOID, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
        fn.restype = ctypes.c_long
        debug_port = ctypes.c_void_p(0)
        returned = wintypes.ULONG(0)
        status = fn(wintypes.HANDLE(-1), 7, ctypes.byref(debug_port), ctypes.sizeof(debug_port),
                    ctypes.byref(returned))
        return status == 0 and bool(debug_port.value)
    except Exception:  # noqa: BLE001 - the hint must never crash the app
        return False


def check_protection(backend_dir: Path | None = None) -> list[str]:
    """Run the checks and return human-readable warnings (empty = all good)."""
    root = Path(backend_dir) if backend_dir is not None else Path(__file__).resolve().parents[1]
    warnings: list[str] = []
    for item in verify_integrity(root):
        warnings.append(f"Integrity check failed: {item}")
    if is_debugger_present():
        warnings.append("Debugger detected (anti-debug hint)")
    return warnings


def enforce_protection(backend_dir: Path | None = None) -> list[str]:
    """Print warnings to stderr and return them; the caller decides whether to exit."""
    warnings = check_protection(backend_dir)
    for warning in warnings:
        print(f"[ClipShift protection] {warning}", file=sys.stderr)
    return warnings
