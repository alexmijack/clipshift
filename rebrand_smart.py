#!/usr/bin/env python3
"""Smart rebrand: ClipShift -> ClipShift.
Skips: import statements, URLs, package dir names, LICENSE, node_modules, dist, etc.
"""

import os
import re
from pathlib import Path

ROOT = Path(r"C:\Users\HP\ClipForge")
OLD = "ClipShift"
NEW = "ClipShift"

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "dist", "build", ".github"}
SKIP_FILES = {"LICENSE", "LICENSE.txt", "rebrand.py"}
PROCESS_EXT = {".py", ".tsx", ".ts", ".html", ".md", ".json", ".toml", ".bat", ".ps1", ".sh", ".iss"}

# Patterns to protect from replacement
PROTECT_PATTERNS = [
    r"from\s+sharkyclips\b",          # from sharkyclips import ...
    r"import\s+sharkyclips\b",         # import sharkyclips
    r"github\.com/utkualsir/sharkyclips",  # GitHub URLs
    r"sharkyclips-site",               # site repo name
    r"~/\.sharkyclips",                # settings folder (keep for now)
    r"SharkyClips-Setup",              # installer exe names (keep for now)
    r"sharkyclips-light\.png",         # icon file names
    r"sharkyclips-dark\.png",
]

replaced_files = []
total = 0

for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
    
    for fname in filenames:
        fpath = Path(dirpath) / fname
        if fname in SKIP_FILES:
            continue
        if any(part in SKIP_DIRS for part in fpath.parts):
            continue
        if fpath.suffix.lower() not in PROCESS_EXT:
            continue
        
        try:
            content = fpath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, PermissionError, OSError):
            continue
        
        # Count occurrences outside protected patterns
        protected_spans = []
        for pat in PROTECT_PATTERNS:
            for m in re.finditer(pat, content, re.IGNORECASE):
                protected_spans.append((m.start(), m.end()))
        
        # Find all OLD occurrences not in protected spans
        new_content = content
        pos = 0
        count = 0
        while True:
            idx = new_content.find(OLD, pos)
            if idx == -1:
                break
            # Check if this occurrence is inside a protected span
            inside = any(s <= idx < e for s, e in protected_spans)
            if not inside:
                new_content = new_content[:idx] + NEW + new_content[idx+len(OLD):]
                count += 1
                pos = idx + len(NEW)
                # Recalculate protected spans since content changed
                protected_spans = []
                for pat in PROTECT_PATTERNS:
                    for m in re.finditer(pat, new_content, re.IGNORECASE):
                        protected_spans.append((m.start(), m.end()))
            else:
                pos = idx + len(OLD)
        
        if count > 0:
            try:
                fpath.write_text(new_content, encoding="utf-8")
                replaced_files.append(str(fpath))
                total += count
                print(f"  {fpath}: {count}")
            except OSError as e:
                print(f"  ERROR {fpath}: {e}")

print(f"\n=== Done: {len(replaced_files)} files, {total} replacements ===")