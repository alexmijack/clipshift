"""1.2.104 blind test: are the app's titles still easy to tell from the creator's own?

    .venv/Scripts/python docs/research/style-profiles/blind_test.py --out <empty temp folder> [--n 20]

Never touches the real projects or settings: the newest projects' JSON files (no video / audio) are copied
into <out>/ws and the settings (config + style folder) into <out>/home; everything runs there.
  1. for N clips (spread over the projects) the CURRENT code writes 3 title options (analyze.regenerate_titles)
     and the shared YouTube title of option 1 (multipost's views_title); the clip's old option 1 is "before";
  2. N real Shorts titles of the creator's channel (the Channel style data, most viewed first);
  3. <out>/blind.json = the 2N titles shuffled (no labels), <out>/key.json = which is which, before / after.
A judge who doesn't see key.json marks the ones that look AI-written; score with --score <answers.json>.
GPU: the local LLM, ~30-40 s a clip; a hard stop at 25 minutes and a game check before every clip.
Stops only the LLM server processes it started itself (by PID).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HARD_STOP_S = 25 * 60
COPY_SKIP = {".wav", ".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".png", ".jpg"}


def _ollama_pids() -> dict[int, str]:
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'ollama|llama' } | "
                          "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    pids = {}
    for ln in out.splitlines():
        if "\t" in ln:
            pid, cmd = ln.split("\t", 1)
            if pid.strip().isdigit():
                pids[int(pid)] = cmd
    return pids


def _game_running() -> bool:
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "game_guard.py")], capture_output=True, text=True)
    return r.returncode == 3


def prepare(out: Path, n: int, only: str | None = None) -> list[tuple[str, str]]:
    real_home = Path(os.environ.get("SHARKYCLIPS_HOME") or Path.home() / ".sharkyclips")
    home, ws = out / "home", out / "ws"
    home.mkdir(parents=True)
    ws.mkdir()
    cfg = json.loads((real_home / "config.json").read_text(encoding="utf-8"))
    real_ws = Path(cfg.get("workspace_dir") or ROOT / "workspace")
    cfg["workspace_dir"] = str(ws)
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    for sub in ("style", "history"):  # 1.2.122: history = which YouTube videos the app uploaded itself
        if (real_home / sub).is_dir():
            shutil.copytree(real_home / sub, home / sub)
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.update({"SHARKYCLIPS_HOME": str(home), "SHARKYCLIPS_NO_MIGRATE": "1", "SHARKYCLIPS_LOL_EVENTS": "0",
                       "SHARKYCLIPS_DOWNLOADS": str(out / "dl"), "SHARKYCLIPS_QUEUE_HOME": str(out / "queue")})
    if not real_ws.is_dir():
        real_ws = ROOT / "workspace"
    picks: list[tuple[str, str]] = []
    projects = sorted([p for p in real_ws.iterdir() if (p / "highlights.json").is_file() and (p / "transcript.json").is_file()],
                      key=lambda p: -p.stat().st_mtime)
    if only:  # 1.2.122: one project's clips (the 10-clip old / new table)
        projects = [p for p in projects if p.name == only]
    per = n if only else max(2, -(-n // max(1, min(len(projects), 8))))
    for src in projects:
        if len(picks) >= n:
            break
        hl = json.loads((src / "highlights.json").read_text(encoding="utf-8"))
        cands = [c for c in hl.get("candidates") or [] if (c.get("publish") or {}).get("available") and c.get("llm")]
        if not cands:
            continue
        dst = ws / src.name
        dst.mkdir()
        for f in src.iterdir():
            if f.is_file() and f.suffix.lower() not in COPY_SKIP:
                shutil.copy2(f, dst / f.name)
        for c in sorted(cands, key=lambda c: -float((c.get("publish") or {}).get("viral_score") or 0))[:per]:
            if len(picks) < n:
                picks.append((src.name, c["id"]))
    return picks


def run(out: Path, n: int, only: str | None = None) -> None:
    t0 = time.time()
    before_pids = set(_ollama_pids())
    picks = prepare(out, n, only)
    from sharkyclips import analyze
    from sharkyclips.project import get_project
    from sharkyclips.titles import shortform

    rows = []
    try:
        for pid_, cid in picks:
            if time.time() - t0 > HARD_STOP_S:
                print("hard stop: 25 minutes", flush=True)
                break
            if _game_running():
                print("a game started: stopping", flush=True)
                break
            project = get_project(pid_)
            hl = json.loads((project.dir / "highlights.json").read_text(encoding="utf-8"))
            c = next(x for x in hl["candidates"] if x["id"] == cid)
            old = [o.get("text") for o in (c["publish"].get("title_options") or [])] or list(c["publish"].get("titles") or [])[:3]
            t = time.time()
            pub = analyze.regenerate_titles(project, cid)
            new = [o["text"] for o in pub.get("title_options") or []]
            lang = pub.get("language") or "tr"
            rows.append({"project": pid_, "clip": cid, "lang": lang, "before": old,
                         "after": new, "after_shared": shortform.views_title(new[0], lang, "youtube") if new else "",
                         "seconds": round(time.time() - t, 1)})
            print(f"{pid_}/{cid}: {new[:1]} ({time.time() - t:.0f} s)", flush=True)
    finally:
        for pid, cmd in _ollama_pids().items():  # only the LLM server processes this run started
            if pid not in before_pids:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
                print(f"stopped {pid}: {cmd[:80]}", flush=True)
    from sharkyclips import channelstyle

    vids = [v for v in (channelstyle.cached_videos() or {}).get("videos") or [] if v.get("format") == "short"]
    vids.sort(key=lambda v: -(v.get("views") or 0))
    import re

    real = []
    for v in vids:
        t = re.split(r"\s*(?:-›|->|→)\s*", str(v.get("title") or ""))[0].strip()
        if t and t not in real:
            real.append(t)
    real = real[: len(rows)]
    gen = [r["after_shared"] or r["after"][0] for r in rows]
    items = [{"text": t, "src": "real"} for t in real] + [{"text": t, "src": "app"} for t in gen]
    random.Random(104).shuffle(items)
    (out / "blind.json").write_text(json.dumps([{"i": i + 1, "text": x["text"]} for i, x in enumerate(items)],
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "key.json").write_text(json.dumps({"items": [{"i": i + 1, **x} for i, x in enumerate(items)], "rows": rows},
                                             ensure_ascii=False, indent=1), encoding="utf-8")
    # 1.2.122: old option 1 against new option 1 per clip, A / B drawn at random (pairs.json has no labels)
    rnd = random.Random(122)
    pairs, pkey = [], []
    for i, r in enumerate(rows, start=1):
        old = (r["before"] or [""])[0]
        new = r["after"][0] if r["after"] else ""
        flip = rnd.random() < 0.5
        pairs.append({"i": i, "A": new if flip else old, "B": old if flip else new})
        pkey.append({"i": i, "new": "A" if flip else "B"})
    (out / "pairs.json").write_text(json.dumps(pairs, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "pairs_key.json").write_text(json.dumps(pkey, indent=1), encoding="utf-8")
    print(f"{len(rows)} generated + {len(real)} real titles -> {out / 'blind.json'}", flush=True)


def score_pairs(out: Path, answers: Path) -> None:
    """answers: {"pick": {"1": "A", ...}} = the title a judge would rather see on a Short (no labels shown)."""
    key = {str(x["i"]): x["new"] for x in json.loads((out / "pairs_key.json").read_text(encoding="utf-8"))}
    pick = json.loads(answers.read_text(encoding="utf-8"))["pick"]
    wins = sum(1 for i, k in key.items() if pick.get(i) == k)
    print(json.dumps({"pairs": len(key), "new_style_wins": wins}))


def score(out: Path, answers: Path) -> None:
    """answers.json: {"ai": [numbers the judge thinks are AI-written]}."""
    key = {x["i"]: x["src"] for x in json.loads((out / "key.json").read_text(encoding="utf-8"))["items"]}
    said = set(json.loads(answers.read_text(encoding="utf-8"))["ai"])
    app = {i for i, s in key.items() if s == "app"}
    real = set(key) - app
    hit = len(said & app)
    print(json.dumps({"app_titles": len(app), "app_spotted": hit, "real_called_ai": len(said & real),
                      "accuracy": round((hit + len(real - said)) / len(key), 3)}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--score")
    ap.add_argument("--score-pairs")
    ap.add_argument("--project", help="only this project's clips (folder name)")
    a = ap.parse_args()
    o = Path(a.out)
    if a.score_pairs:
        score_pairs(o, Path(a.score_pairs))
    elif a.score:
        score(o, Path(a.score))
    else:
        if o.exists() and any(o.iterdir()):
            raise SystemExit("--out must be an empty folder")
        o.mkdir(parents=True, exist_ok=True)
        run(o, a.n, a.project)
