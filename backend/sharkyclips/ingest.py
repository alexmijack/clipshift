"""Ingest: local path OR URL (YouTube, Twitch, Kick, ...) -> workspace/<id>/.

Creates source.<ext>, audio.wav and meta.json. Re-running on the same source
reuses what is already there.
"""

from __future__ import annotations

import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from . import __version__, audio, config, kick
from .errors import ClipShiftError, pip_hint, require_module, require_tool
from .project import MODES, Project, make_project_id, project_for_id, write_json_atomic
from .ui import console, download_progress, fmt_time, time_progress


def is_url(text: str) -> bool:
    parsed = urlparse(text.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def js_runtimes() -> dict[str, dict]:
    """JavaScript runtimes yt-dlp can use (needed for full YouTube support)."""
    found = {}
    for name in ("deno", "node", "bun"):
        path = shutil.which(name)
        if path:
            found[name] = {"path": path}
    return found


# ------------------------------------------------------------------ local file


def _link_or_copy(src: Path, dest: Path) -> str:
    """Hard-link when possible (instant, no extra disk space), else copy."""
    try:
        os.link(src, dest)
        return "hardlink"
    except OSError:
        size = src.stat().st_size
        with download_progress() as prog:
            task = prog.add_task("Copying video", total=size)
            with open(src, "rb") as fi, open(dest, "wb") as fo:
                while chunk := fi.read(8 * 1024 * 1024):
                    fo.write(chunk)
                    prog.advance(task, len(chunk))
        shutil.copystat(src, dest)
        return "copy"


def _ingest_file(path_text: str) -> tuple[Project, dict]:
    src = Path(path_text).expanduser()
    if not src.is_file():
        raise ClipShiftError(f"File not found: {src}",
                               "Check the path. Wrap paths that contain spaces in quotes.")
    src = src.resolve()
    st = src.stat()
    project = project_for_id(make_project_id(src.stem, f"file:{src}:{st.st_size}"))
    project.dir.mkdir(parents=True, exist_ok=True)
    existing = project.source_path
    if existing is None:
        dest = project.dir / f"source{src.suffix.lower() or '.mp4'}"
        method = _link_or_copy(src, dest)
        console.print(f"Source {'linked' if method == 'hardlink' else 'copied'} -> {dest}")
    else:
        console.print(f"Source already in workspace: {existing.name}")
    from .game.lolmatch import file_times

    # 1.2.89: the original's times (when the recording started / ended) find its LoL match data
    return project, {"type": "file", "value": str(src), "title": src.stem, "file_times": file_times(src)}


# ------------------------------------------------------------------------ URL


def _ydl_opts(project_dir: Path, max_height: int) -> dict:
    ffmpeg = require_tool("ffmpeg")
    opts = {
        "outtmpl": str(project_dir / "source.%(ext)s"),
        "format": (f"bv*[height<={max_height}]+ba/b[height<={max_height}]/bv*+ba/b"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "ffmpeg_location": str(Path(ffmpeg).parent),
        "socket_timeout": 30,  # a stalled connection raises and is retried instead of hanging
        "logger": _YdlLogger(),
        "retries": 10,
        "fragment_retries": 10,
        "continuedl": True,
        "concurrent_fragment_downloads": 4,
    }
    runtimes = js_runtimes()
    if runtimes:
        opts["js_runtimes"] = runtimes
    if _ipv4_only():
        opts["source_address"] = "0.0.0.0"
    return opts


def _ipv4_only() -> bool:
    """1.2.57: the channel monitor found a broken IPv6 route (every connection waited for the
    IPv6 timeout first): yt-dlp uses IPv4 too."""
    from . import channels

    return channels.ipv4_only()


_LOGIN_MARKERS = ("sign in", "your age", "age-restricted", "login", "log in", "private video", "members-only",
                  "subscriber", "cookies")


class _YdlLogger:
    """Keep yt-dlp quiet: ClipShift reports errors itself (once, with a fix hint)."""

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        from rich.markup import escape

        if "impersonat" in msg or "Ignoring subtitle tracks" in msg:  # notes that only worry people
            return

        console.print(f"[dim]yt-dlp: {escape(msg)}[/]")

    def error(self, msg: str) -> None:
        pass


_ANSI = re.compile("\\x1b\\[[0-9;]*[A-Za-z]")
_GONE_MARKERS = ("video is unavailable", "video unavailable", "does not exist", "has been removed",
                 "video has been deleted")  # never a bare HTTP 404: a changed site API answers that too


def _download_error(exc: Exception, url: str, used_cookies: bool = False) -> ClipShiftError:
    from . import ytdlp_tool

    # 1.2.83: yt-dlp colours its "ERROR:" on a console; the escape codes showed up as "[0;31m" in the app
    text = _ANSI.sub("", str(exc)).replace("ERROR:", "").strip()
    first = text.split(". Use --cookies")[0][:300]
    yt = ytdlp_tool.classify(text, url, used_cookies)  # 1.2.78: bot check / old tool / sign-in, each with a fix
    if yt is not None:
        return yt
    if any(m in text.lower() for m in _LOGIN_MARKERS):
        return ClipShiftError(
            f"This video needs a signed-in account (age-restricted, private or members-only): {first}",
            "ClipShift doesn't log in to sites. Download the video yourself, then run: "
            'python cli.py ingest "path/to/video.mp4"', code="login_required")
    if any(m in text.lower() for m in _GONE_MARKERS):  # 1.2.83: not a tool problem, no "update yt-dlp" advice
        return ClipShiftError(f"This video can't be found: {first}",
                                "Check the link: the video may be deleted or private, or the link has a typo.",
                                code="video_unavailable")
    hint = "Update yt-dlp (sites change often): " + pip_hint("yt-dlp[default]")
    if kick.is_kick(url):
        hint = ("Kick may have changed its site: " + hint[0].lower() + hint[1:]
                + "\nSubscriber-only VODs can't be downloaded (ClipShift doesn't log in).")
    if "youtu" in url and not js_runtimes():
        hint += "\nYouTube also needs a JavaScript runtime: install Deno or Node.js."
    return ClipShiftError(f"Download failed: {text[:500]}", hint, code="download_failed")


def _ingest_vod(url: str, vod, max_height: int) -> tuple[Project, dict]:
    """1.2.95 (#37): a Kick / Twitch VOD through vodfetch (length checked before and after the
    download, ads removed, other ways tried, resumable)."""
    from . import license as license_mod, vodfetch

    max_height = min(int(max_height), license_mod.max_download_height())  # 4K source downloads: Pro only
    info = vod.info
    if info.get("is_live"):
        raise ClipShiftError("This stream is live right now.",
                               "Wait until the stream ends and use the VOD/replay URL.", code="vod_live")
    title = info.get("title") or info.get("id") or "video"
    project = project_for_id(make_project_id(title, f"url:{info.get('extractor_key')}:{info.get('id')}"))
    project.dir.mkdir(parents=True, exist_ok=True)
    _announce(project, title, info.get("duration"))
    way: dict = {}
    if project.source_path is None:
        console.print(f"Downloading [bold]{title}[/] (up to {max_height}p, {fmt_time(vod.expected)}) ...")
        with download_progress() as prog:
            task = prog.add_task("Downloading", total=None)

            def status(kind: str) -> None:
                prog.update(task, description="Trying another way" if kind == "other_way" else "Downloading")

            res = vodfetch.fetch(vod, project.dir, max_height, status=status,
                                 on_progress=lambda done, total: prog.update(task, completed=done, total=total))
        way = {"download_way": res.way, "download_attempts": res.attempts,
               **({"ads_removed_s": round(res.ads_removed_s, 1)} if res.ads_removed_s else {})}
    else:
        console.print(f"Already downloaded: {project.source_path.name}")
    return project, {
        "type": "url", "value": url, "webpage_url": info.get("webpage_url") or url,
        "extractor": info.get("extractor_key"), "video_id": info.get("id"),
        "uploader": info.get("uploader"), "upload_date": info.get("upload_date"),
        "category": next((c for c in info.get("categories") or [] if c), None),
        "title": title, "expected_duration": vod.expected, **way,
    }


def _ingest_url(url: str) -> tuple[Project, dict]:
    from . import netguard, vodfetch

    netguard.check_public_url(url)  # 1.2.52: no imports from this PC / the local network (SSRF)
    if vodfetch.handles(url):
        with download_progress() as prog:
            prog.add_task("Checking the video", total=None)
            try:
                vod = vodfetch.lookup(kick.canonical(url) if kick.is_kick(url) else url)
            except vodfetch.PathFailed as exc:  # the site's own data didn't answer: the old way below
                console.print(f"[dim]Couldn't read the VOD's details ({exc}); using yt-dlp.[/]")
                vod = None
        if vod is not None:
            return _ingest_vod(url, vod, int(config.get("download_max_height") or 1080))
    console.print(f"Looking up [cyan]{url}[/] ...")
    lookup = kick.canonical(url) if kick.is_kick(url) else url  # channel links get a clear message
    yt_dlp = require_module("yt_dlp", "yt-dlp[default]")
    from . import ytdlp_tool

    from . import license as license_mod

    max_height = min(int(config.get("download_max_height") or 1080), license_mod.max_download_height())
    cookies = ytdlp_tool.cookie_opts(url)  # 1.2.78: the user's own browser sign-in, YouTube only, if chosen
    if cookies:
        console.print("[dim]Using your browser's YouTube sign-in for this link.[/]")
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "noplaylist": True, "skip_download": True,
                               "socket_timeout": 30, "retries": 5, "logger": _YdlLogger(),
                               **({"source_address": "0.0.0.0"} if _ipv4_only() else {}),
                               **({"js_runtimes": js_runtimes()} if js_runtimes() else {}), **cookies}) as ydl:
            info = ydl.extract_info(lookup, download=False)
    except Exception as exc:
        if not kick.parse(lookup):
            raise _download_error(exc, url, bool(cookies)) from exc
        # yt-dlp's Kick extractor breaks now and then when the site changes: Kick's public
        # endpoints give the same VOD / clip (raises its own clear message, e.g. subscriber-only)
        console.print("[dim]yt-dlp couldn't read this Kick link; asking Kick directly.[/]")
        info = kick.resolve(lookup)
    if info.get("_type") == "playlist":
        raise ClipShiftError("That URL is a playlist/channel.", "Pass a single video or VOD URL.")
    if info.get("is_live"):
        raise ClipShiftError("This stream is live right now.",
                               "Wait until the stream ends and use the VOD/replay URL.")
    title = info.get("title") or info.get("id") or "video"
    canonical = info.get("webpage_url") or lookup
    media = info.get("media_url") or canonical  # the Kick fallback downloads its HLS playlist
    for found in {canonical, media, info.get("url") if info.get("extractor_key") == "Generic" else None}:
        if found and is_url(str(found)):
            netguard.check_public_url(str(found))  # a redirect to a local address
    project = project_for_id(make_project_id(title, f"url:{info.get('extractor_key')}:{info.get('id') or canonical}"))
    project.dir.mkdir(parents=True, exist_ok=True)
    _announce(project, title, info.get("duration"))

    if project.source_path is None:
        console.print(f"Downloading [bold]{title}[/] (up to {max_height}p) ...")
        with download_progress() as prog:
            task = prog.add_task("Downloading", total=None)

            def hook(d: dict) -> None:
                if d.get("status") == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate")
                    prog.update(task, completed=d.get("downloaded_bytes") or 0, total=total)
                elif d.get("status") == "finished":
                    prog.update(task, description="Merging")

            opts = _ydl_opts(project.dir, max_height) | {"progress_hooks": [hook]} | cookies
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([media])
            except Exception as exc:
                raise _download_error(exc, url, bool(cookies)) from exc
        if project.source_path is None:
            raise ClipShiftError("Download finished but no video file was found.",
                                   f"Look inside {project.dir}")
    else:
        console.print(f"Already downloaded: {project.source_path.name}")

    return project, {
        "type": "url",
        "value": url,
        "webpage_url": canonical,
        "extractor": info.get("extractor_key"),
        "video_id": info.get("id"),
        "uploader": info.get("uploader") or info.get("channel"),
        "upload_date": info.get("upload_date"),
        "category": next((c for c in info.get("categories") or [] if c), None),  # Kick: the game
        "title": title,
        "expected_duration": info.get("duration"),  # not stored: only checks the download (#16)
    }


def short_download(got: float | None, expected: float | None) -> bool:
    """The file is clearly shorter than the site says (missing HLS fragments, issue #16).
    Short videos and a few seconds of difference (intros, rounding) don't count."""
    try:
        exp = float(expected or 0)
    except (TypeError, ValueError):
        return False
    return exp >= 120 and float(got or 0) < 0.9 * exp


def wrong_video(got: float | None, expected: float | None) -> bool:
    """Issue #37: the file is only a small part of what the site says (a 30 s ad instead of a
    3 hour VOD). Clips made from it would be clips of something else, so the import stops."""
    try:
        exp = float(expected or 0)
    except (TypeError, ValueError):
        return False
    return exp >= 600 and float(got or 0) < 0.25 * exp


def _set_aside(project: Project, src: Path) -> None:
    """Keep the wrong file out of the way (renamed, not deleted): the next import downloads again
    instead of reusing it ("Already downloaded")."""
    src.replace(project.dir / f"rejected-download{src.suffix.lower()}")


# ----------------------------------------------------------------------- main


_early = threading.local()


def _announce(project: Project, title: str, duration: float | None = None, media: dict | None = None) -> None:
    """1.2.98: tell the import job its project as soon as it exists (a dropped file: right after
    it is linked and probed; a link: before the download), so the project page opens at once. A
    first import gets a small preliminary meta.json ("importing"); the full one replaces it."""
    fn = getattr(_early, "fn", None)
    if fn is None:
        return
    _early.fn = None  # once per import
    try:
        if not project.load_meta():
            m = media or {}
            write_json_atomic(project.meta_path, {
                "id": project.id, "title": title, "mode": getattr(_early, "mode", "gaming"),
                "duration": duration or m.get("duration"), "width": m.get("width"), "height": m.get("height"),
                "importing": True, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        fn(project)
    except Exception as exc:  # noqa: BLE001 - never stops the import
        console.print(f"[dim]early project notice failed: {exc}[/]")


def ingest(source: str, mode: str = "gaming", on_project: Callable[[Project], None] | None = None) -> Project:
    """on_project (1.2.98): called once, early, with the project (see _announce)."""
    if mode not in MODES:
        raise ClipShiftError(f"Unknown mode '{mode}'.", f"Use one of: {', '.join(MODES)}")
    _early.fn, _early.mode = on_project, mode
    try:
        return _ingest(source, mode)
    finally:
        _early.fn = None


def _ingest(source: str, mode: str) -> Project:
    project, src_info = _ingest_url(source) if is_url(source) else _ingest_file(source)
    src_path = project.source_path
    assert src_path is not None

    media = audio.probe(src_path)
    _announce(project, str(src_info.get("title") or project.id), media=media)
    if not media["has_audio"]:
        raise ClipShiftError("This video has no audio track, so it can't be transcribed.")
    expected = src_info.pop("expected_duration", None)
    if wrong_video(media["duration"], expected):
        _set_aside(project, src_path)
        raise ClipShiftError(
            f"The download is only {fmt_time(media['duration'] or 0)} long, but the video on the site is "
            f"{fmt_time(float(expected))}. The site probably sent something else (for example an ad), "
            "so ClipShift made no clips from it.",
            "Try the link again later, or download the video yourself and drop the file into ClipShift.")
    incomplete = short_download(media["duration"], expected)
    if incomplete:
        console.print(f"[yellow]The downloaded video is {media['duration'] or 0:.0f} s long, but the site says "
                      f"{expected:.0f} s: parts of it may be missing. Import the link again to try once more.[/]")

    old = project.load_meta()
    # issue #16: an earlier run used a download fragment as the source. Its audio.wav and
    # transcript belong to that fragment: take the audio again from the real video.
    changed = bool(old) and ((old.get("files") or {}).get("source") != src_path.name
                             or old.get("source_size_bytes") != src_path.stat().st_size)
    if changed or not (project.audio_path.is_file() and audio.wav_is_valid(project.audio_path)):
        with time_progress() as prog:
            task = prog.add_task("Extracting audio", total=media["duration"] or None)
            audio.extract_audio(src_path, project.audio_path, media["duration"],
                                lambda t: prog.update(task, completed=t), force=changed)
            prog.update(task, completed=media["duration"] or 0)
    else:
        console.print("audio.wav already extracted.")

    meta = {
        "id": project.id,
        "title": src_info.pop("title"),
        "mode": mode,
        "duration": media["duration"],
        "resolution": (f"{media['width']}x{media['height']}" if media["width"] else None),
        "width": media["width"],
        "height": media["height"],
        "fps": media["fps"],
        "video_codec": media["video_codec"],
        "audio_codec": media["audio_codec"],
        "source": src_info,
        "files": {"source": src_path.name, "audio": project.audio_path.name},
        "source_size_bytes": src_path.stat().st_size,
        **({"download_incomplete": {"got": media["duration"], "expected": expected}} if incomplete else {}),
        "created_at": old.get("created_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sharkyclips_version": __version__,
    }
    project.save_meta(meta)
    if src_info.get("type") == "file":
        from .game import lolmatch

        lolmatch.attach(project)  # 1.2.89: the LoL match events of this recording (when there are)
    return project
