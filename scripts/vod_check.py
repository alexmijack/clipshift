"""1.2.95 (#37): check real Kick / Twitch VODs through ClipShift' own download code (vodfetch).

For each VOD: the site's length, every download path in order until one's playlist matches (ads
removed), then only the first and last N seconds are downloaded, joined and decoded by ffmpeg
(playable, right length). No full download.

  python scripts/vod_check.py URL [URL ...] [--head 60] [--tail 60] [--cookies none|<browser>]
  python scripts/vod_check.py --set docs/vod-check-set.json --head 30 --tail 0 --replace-gone

--set: a JSON {"vods": [{"platform", "channel", "url"}]}; --replace-gone puts the channel's newest VOD in
place of a deleted one (and rewrites the file). --json writes the results. Exit 1 when one fails.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sharkyclips import kick, vodfetch  # noqa: E402
from sharkyclips.errors import ClipShiftError, require_tool  # noqa: E402


def newest(platform: str, channel: str, http) -> str | None:
    if platform == "kick":
        vids = kick._videos(http, kick._channel(http, channel)["id"])
        return f"https://kick.com/{channel}/videos/{vids[0]['id']}" if vids else None
    q = ('query { user(login: "%s") { videos(first: 1, type: ARCHIVE, sort: TIME) { edges { node { id } } } } }'
         % channel)
    edges = ((((vodfetch._twitch_gql(http, {"query": q}).get("data") or {}).get("user") or {})
              .get("videos") or {}).get("edges")) or []
    return f"https://www.twitch.tv/videos/{edges[0]['node']['id']}" if edges else None


def _decodes(path: Path) -> tuple[bool, float]:
    ffmpeg = require_tool("ffmpeg")
    res = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True,
                         text=True, errors="replace", timeout=300)
    dur = vodfetch._probe_duration(path) or 0.0
    return res.returncode == 0 and not res.stderr.strip().count("\n") > 20, float(dur)


def _take(segs: list, seconds: float, from_end: bool) -> list:
    out, total = [], 0.0
    for s in (reversed(segs) if from_end else segs):
        if total >= seconds:
            break
        out.append(s)
        total += s.dur
    return list(reversed(out)) if from_end else out


def check(url: str, head: float, tail: float, http) -> dict:
    t0 = time.time()
    row: dict = {"url": url, "platform": vodfetch.platform(url), "ok": False}
    try:
        vod = vodfetch.lookup(url, http)
    except ClipShiftError as exc:
        row.update(error=exc.message, code=getattr(exc, "code", None))
        return row
    row.update(title=vod.info.get("title"), channel=vod.info.get("uploader_id"), expected=vod.expected)
    tried = []
    for name, make in vodfetch.paths(vod, 1080, http):
        try:
            cands = make()
        except ClipShiftError as exc:  # like the app: subscribers only / region ends it
            row.update(error=exc.message, code=getattr(exc, "code", None), took_s=round(time.time() - t0, 1))
            return row
        except Exception as exc:  # noqa: BLE001
            tried.append(f"{name}: {str(exc)[:80]}")
            continue
        for cand in cands:
            try:
                pl = vodfetch.load(http, cand.url, 1080, cand.headers)
            except Exception as exc:  # noqa: BLE001
                tried.append(f"{cand.name}: {str(exc)[:80]}")
                continue
            if not vodfetch.fits(pl.content_s, vod.expected):
                tried.append(f"{cand.name}: playlist {vodfetch.describe(pl)}")
                continue
            row.update(way=cand.name, content=round(pl.content_s, 1), ads_removed=round(pl.ads_s, 1))
            with tempfile.TemporaryDirectory(prefix="vodcheck-") as tmp:
                for label, secs, end in (("head", head, False), ("tail", tail, True)):
                    if secs <= 0:
                        continue
                    part = vodfetch.Playlist(pl.url, _take(pl.content, secs, end), pl.headers)
                    want = part.content_s
                    out = Path(tmp) / f"{label}.mp4"
                    vodfetch.download(part, Path(tmp), out, http)
                    ok, got = _decodes(out)
                    row[label] = {"ok": ok and abs(got - want) <= 2.5, "seconds": round(got, 1)}
            row["ok"] = all(row.get(k, {"ok": True})["ok"] for k in ("head", "tail"))
            row["tried"] = tried
            row["took_s"] = round(time.time() - t0, 1)
            return row
    if vod.extra.get("restricted") is not None:
        exc = vod.extra["restricted"]
        row.update(error=exc.message, code=getattr(exc, "code", None), tried=tried, took_s=round(time.time() - t0, 1))
        return row
    row.update(error="no path gave a complete playlist", tried=tried, took_s=round(time.time() - t0, 1))
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--set")
    ap.add_argument("--head", type=float, default=60)
    ap.add_argument("--tail", type=float, default=60)
    ap.add_argument("--cookies", help="none, or a browser key (chrome, edge, opera, operagx, brave, vivaldi, firefox)")
    ap.add_argument("--replace-gone", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.cookies:
        os.environ["SHARKYCLIPS_VOD_COOKIES"] = a.cookies
    os.environ.setdefault("SHARKYCLIPS_VOD_CAPTURE", "1")
    http = vodfetch._http()
    entries = [{"url": u} for u in a.urls]
    data = None
    if a.set:
        data = json.loads(Path(a.set).read_text(encoding="utf-8"))
        entries += data["vods"]
    rows, changed = [], False
    for e in entries:
        row = check(e["url"], a.head, a.tail, http)
        if not row["ok"] and row.get("code") == "vod_gone" and a.replace_gone and e.get("channel"):
            new = newest(e["platform"], e["channel"], http)
            if new and new != e["url"]:
                print(f"replaced deleted VOD {e['url']} -> {new}")
                e["url"], changed = new, True
                row = check(new, a.head, a.tail, http)
                row["replaced"] = True
        rows.append(row)
        h, t = row.get("head", {}), row.get("tail", {})
        print(f"{'PASS' if row['ok'] else 'FAIL'} {row['platform']:6s} {str(row.get('channel'))[:14]:14s} "
              f"len={row.get('expected')} way={row.get('way')} ads_removed={row.get('ads_removed')} "
              f"head={h.get('seconds')} tail={t.get('seconds')} {row.get('took_s')}s "
              f"{row.get('error') or ''}", flush=True)
    if changed and a.set and data is not None:
        Path(a.set).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
