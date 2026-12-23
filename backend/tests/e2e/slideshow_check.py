"""Video from photos, end to end (1.2.117, 1.2.118): frontend/scripts/slideshow-check.mjs on a real server with a fake YouTube /
Instagram / Facebook, then the checks that need the files.

    python backend/tests/e2e/slideshow_check.py [--port 8193] [--lang tr] [--photos folder] [--shots folder] [--ai] [--keep]

The golden path runs the same as its step 8 (run()). --photos: 10 photos of your own instead of the drawn ones;
--ai: with the local model that looks at the photos (else the plain texts).
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import golden_path as G  # noqa: E402 - adds the paths of the app and the fakes


def _photo(i: int, w: int, h: int):
    """A drawn "photo": a landscape with a number, every one different."""
    from PIL import Image, ImageDraw, ImageFont

    from sharkyclips.slideshow import FONT_FILE

    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    top, low = ((40 + i * 37 % 160, 120 + i * 53 % 100, 220 - i * 29 % 120), (250 - i * 17 % 90, 190, 120 + i * 31 % 100))
    for y in range(h):
        k = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(a * (1 - k) + b * k) for a, b in zip(top, low, strict=True)))
    d.polygon([(0, h), (w * 0.3, h * 0.45), (w * 0.55, h * 0.8), (w * 0.8, h * 0.5), (w, h * 0.75), (w, h)], fill=(30, 70 + i * 12, 60))
    size = min(w, h) // 3
    d.text((w / 2, h * 0.35), str(i + 1), font=ImageFont.truetype(str(FONT_FILE), size), fill="white", anchor="mm")
    return img


def _grain(img, seed: int):
    """Fine detail, as every real photo has it (else a sharp drawing looks like a blurred photo)."""
    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(seed)
    a = np.asarray(img, np.int16)
    small = rng.integers(-26, 27, (a.shape[0] // 2 + 1, a.shape[1] // 2 + 1, 1), np.int16)
    return Image.fromarray(np.clip(a + small.repeat(2, 0).repeat(2, 1)[:a.shape[0], :a.shape[1]], 0, 255).astype(np.uint8))


def make_photos(root: Path, own: Path | None = None) -> None:
    """good/ (10: upright, wide, square, small, turned by the camera, PNG, WebP, AVIF), bad/, phone/, many/ (100), logo/."""
    from datetime import datetime, timedelta

    from PIL import Image, ImageDraw, ImageFilter

    for n in ("good", "bad", "phone", "many", "logo"):
        (root / n).mkdir(parents=True, exist_ok=True)

    def taken(at: datetime) -> Image.Exif:
        exif = Image.Exif()
        exif.get_ifd(0x8769)[36867] = at.strftime("%Y:%m:%d %H:%M:%S")
        return exif

    shapes = [(1200, 1600), (1600, 1067), (1200, 1200), (320, 240), (1080, 1920), (2400, 1600), (1500, 1125), (900, 1600), (4000, 3000), (1600, 900)]
    for i, (w, h) in enumerate(shapes):
        if own:
            break
        img = _photo(i, w, h)
        name = f"holiday {i + 1:02d}"
        exif = taken(datetime(2026, 8, i + 1, 10))
        if i == 6:  # the camera was held sideways
            exif[274] = 6
            img = img.transpose(Image.Transpose.ROTATE_90)
        if i == 2:
            img.save(root / "good" / f"{name}.png", exif=exif.tobytes())
        elif i == 5:
            img.save(root / "good" / f"{name}.webp", quality=88, exif=exif.tobytes())
        elif i == 7:
            img.save(root / "good" / f"{name}.avif", quality=80, exif=exif.tobytes())
        else:
            img.save(root / "good" / f"{name}.jpg", quality=90, exif=exif.tobytes())
    if own:
        for f in sorted(own.iterdir())[:10]:
            (root / "good" / f.name).write_bytes(f.read_bytes())
    for i in range(3):  # WhatsApp takes the date out of the photo: it is only in the name
        _photo(20 + i, 1200, 1500).save(root / "phone" / f"IMG-2026090{i + 1}-WA000{3 - i}.jpg", quality=90)
    (root / "bad" / "broken.jpg").write_bytes(b"this is not a photo")
    n, at, last = 0, datetime(2026, 5, 1, 9), None
    for k in range(100):
        if k in (12, 25, 38, 51, 64, 77):  # the same moment once more
            img, at = last.crop((6, 4, last.width - 3, last.height - 5)).resize(last.size), at + timedelta(seconds=2)
        else:
            n, at = n + 1, at + timedelta(hours=1)
            img = _grain(_photo(n, 1000 if k % 3 else 750, 750 if k % 3 else 1000), k)
            last = img
        if k in (8, 45, 90):
            img = img.filter(ImageFilter.GaussianBlur(9))
        if k == 70:
            img = img.point(lambda v: v // 14)
        img.save(root / "many" / f"photo {k + 1:03d}.jpg", quality=88, exif=taken(at).tobytes())
    logo = Image.new("RGBA", (600, 600), (0, 0, 0, 0))
    d = ImageDraw.Draw(logo)
    d.ellipse((40, 40, 560, 560), fill=(20, 110, 190, 255))
    d.ellipse((190, 190, 410, 410), fill=(255, 255, 255, 255))
    logo.save(root / "logo" / "logo.png")


def _frames(video: Path, at: list[int], w: int, h: int) -> list:
    import numpy as np

    expr = "+".join(f"eq(n\\,{i})" for i in at)
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"select='{expr}',scale={w}:{h}:flags=area", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"], capture_output=True, check=True).stdout
    return list(np.frombuffer(out, np.uint8).reshape(-1, h, w, 3).astype(float))


def run(app: str, ws: Path, home: Path, fake, meta, work: Path, shots: Path, budget: float, *, lang: str = "en",
        own: Path | None = None) -> dict:
    import numpy as np
    from PIL import Image

    make_photos(work, own)
    before, ig0 = len(fake.videos), len(meta.state["ig_posts"])
    helped0 = (home / "helped.jsonl").read_text(encoding="utf-8").count("\n") if (home / "helped.jsonl").is_file() else 0
    node = subprocess.run(["node", str(G.REPO / "frontend/scripts/slideshow-check.mjs"), app, str(work), str(shots), str(int(budget)), lang],
                          cwd=str(G.REPO / "frontend"), capture_output=True, text=True, encoding="utf-8", timeout=budget + 60)
    lines = node.stdout.strip().splitlines()
    if node.returncode != 0:
        print("\n".join(x[:1500] for x in lines), node.stderr[-3000:], flush=True)
        raise RuntimeError("the photo slideshow part failed (see above)")
    print("\n".join(lines[:-1]), flush=True)
    r = json.loads(lines[-1])
    project = ws / r["id"]
    diffs: dict[str, float] = {}
    for shape, name, w, h in (("tall", "slideshow.mp4", 1080, 1920), ("wide", "slideshow-wide.mp4", 1920, 1080)):
        video = project / "clips" / name
        info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,avg_frame_rate,nb_frames:format=duration",
                                          "-of", "json", str(video)], capture_output=True, text=True, check=True).stdout)
        v, a = info["streams"]
        assert (v["codec_name"], v["width"], v["height"], v["avg_frame_rate"], v["nb_frames"]) == ("h264", w, h, "30/1", str(round(r["seconds"] * 30))), v
        assert a["codec_name"] == "aac" and abs(float(info["format"]["duration"]) - r["seconds"]) < 0.1, info
        # what was seen before is what was made: the live preview and the video, frame by frame (and so in the new order)
        seen = [f for f in r["frames"] if f["shape"] == shape]
        for f, frame in zip(seen, _frames(video, [f["frame"] for f in seen], w // 6, h // 6), strict=True):
            img = Image.open(io.BytesIO(base64.b64decode(f["png"]))).convert("RGB").resize((w // 6, h // 6), Image.Resampling.BOX)
            diffs[f"{shape} {f['frame']}"] = round(float(np.abs(np.asarray(img, float) - frame).mean()), 2)
    assert max(diffs.values()) < 6, f"the preview and the video differ: {diffs}"
    assert r["max"] <= 180
    # the phone has the same video, byte by byte
    assert Path(r["on_phone"]).read_bytes() == (project / "clips" / "slideshow.mp4").read_bytes()
    Path(r["on_phone"]).unlink()
    # YouTube: the upright and the wide one, once each; Instagram nothing by itself; by hand once, on this computer
    ups = list(fake.videos.values())[before:]
    titles = [u["snippet"]["title"] for u in ups]
    assert len(ups) == 2 and all(t.startswith(r["title"]) for t in titles), (titles, r["title"])
    assert all(r["words"]["description"].split("\n")[0] in u["snippet"]["description"] for u in ups), ups[0]["snippet"]
    shorts = ["#shorts" in (u["snippet"]["title"] + u["snippet"]["description"]).lower() for u in ups]
    assert shorts.count(False) >= 1, f"the wide video is called a Short: {[u['snippet'] for u in ups]}"
    assert len(meta.state["ig_posts"]) == ig0, meta.state["ig_posts"]
    helped = (home / "helped.jsonl").read_text(encoding="utf-8").splitlines()[helped0:]
    assert len(helped) == 1 and "instagram" in json.loads(helped[0])["page"], helped
    from sharkyclips.titles import locales

    assert r["language"] == lang and not any(locales.wrong_language(t, lang) for t in r["titles"]), (r["language"], r["titles"])
    G.log(f"slideshow: preview = video (difference {max(diffs.values())} of 255), {titles}, times in ms {r['times']}")
    r.pop("frames")
    return r


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8193)
    ap.add_argument("--lang", default="en")
    ap.add_argument("--photos", type=Path)
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--ai", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--timeout", type=float, default=600)
    args = ap.parse_args()
    sys.path.insert(0, str(G.REPO / "scripts"))
    import game_guard

    if game_guard.check("the slideshow check (renders)") != 0:
        return 3
    from fake_platforms import FakePlatforms
    from fake_youtube import FakeYouTube
    from safe_delete import safe_rmtree

    root = Path(tempfile.mkdtemp(prefix="sharkyclips-slides-"))
    home, ws, shots = root / "home", root / "workspace", args.shots or root / "shots"
    for d in (home, ws, shots):
        d.mkdir(parents=True, exist_ok=True)
    version = (G.REPO / "VERSION").read_text(encoding="utf-8").strip()
    (home / "config.json").write_text(json.dumps({
        "workspace_dir": str(ws), "onboarding_done": True, "llm_enabled": args.ai, "ui_mode": "easy", "ui_language": args.lang,
        "ui_big": os.environ.get("GOLDEN_BIG") == "1",
        "seen_version": version, "updates_seen": [version], "easy_tour_done": True, "platform_modes": {"tiktok": "semi"}}), encoding="utf-8")
    fake, meta = FakeYouTube(), FakePlatforms()
    google = fake.start()
    meta.state.update(fb_pages="pages", fb_page_post=True, fb_codes={"GOLDEN": True})
    env = G.env_for(home, google, meta.url)
    proc = None
    log = root / "server.log"
    try:
        r = subprocess.run([sys.executable, str(HERE / "golden_path.py"), "--connect"], env=env, cwd=str(G.BACKEND), capture_output=True,
                           text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise RuntimeError(f"connecting the fake accounts failed:\n{r.stdout}\n{r.stderr}")
        with open(log, "w", encoding="utf-8") as out:
            proc = subprocess.Popen([sys.executable, str(G.BACKEND / "cli.py"), "serve", "--no-browser", "--port", str(args.port)], env=env,
                                    cwd=str(G.BACKEND), stdout=out, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        app = f"http://127.0.0.1:{args.port}"
        G.wait_for("server up", lambda: G.get(app, "/api/app").get("version"), 120, 0.5)
        urllib.request.urlopen(app + "/", timeout=10).read()
        t0 = time.time()
        res = run(app, ws, home, fake, meta, root / "in", shots, args.timeout, lang=args.lang, own=args.photos)
        G.log(f"PASS in {time.time() - t0:.0f} s: {json.dumps(res, ensure_ascii=False)[:1500]}")
        return 0
    except Exception as exc:  # noqa: BLE001
        G.log(f"FAIL: {type(exc).__name__}: {exc}")
        if log.is_file():
            print("----- server log (tail) -----\n" + log.read_text(encoding="utf-8", errors="replace")[-5000:])
        return 2
    finally:
        if proc is not None:
            if proc.poll() is None:  # our own server, by its PID
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                else:
                    proc.kill()
            proc.wait(timeout=30)
        fake.stop()
        meta.close()
        if args.keep:
            G.log(f"kept {root}")
        else:
            safe_rmtree(root)


if __name__ == "__main__":
    sys.exit(main())
