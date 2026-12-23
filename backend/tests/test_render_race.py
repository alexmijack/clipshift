"""1.2.111: two exports of the same clip must not fight over one temp file.

A publishing plan can start the "share" lane's export and a post job's own export for the same
clip at the same moment. Until 1.2.110 both wrote `<name>.partial.mp4`; the loser's rename then
died with `PermissionError [WinError 32]` ("the file is used by another process"), and a real plan
for "ЗАВЕРШИЛИ СТРИМ ПРЯМО СЕЙЧАС, ЧАТ В ШОКЕ" went to "retry" twice because of it.
"""

from __future__ import annotations

import shutil
import subprocess
import threading

import pytest

from sharkyclips import clips, config
from sharkyclips.clips import ClipOptions
from sharkyclips.project import Project, is_partial_download, partial_path, write_json_atomic


def test_partial_path_is_unique_per_call_and_still_a_partial(tmp_path):
    dest = tmp_path / "01_c01_tiktok_mp4_h264.mp4"
    a, b = partial_path(dest), partial_path(dest)
    assert a != b, "two renders of one clip would write the same temp file again"
    for p in (a, b):
        assert p.parent == dest.parent and p.suffix == dest.suffix
        assert p.name.startswith(dest.stem) and ".partial-" in p.name
        assert is_partial_download(p), "leftovers must still be recognised as partial files"


@pytest.mark.requires_ffmpeg
def test_two_renders_of_one_clip_do_not_collide(tmp_path):
    """Both renders finish and the file is there: no WinError 32 on the rename."""
    ffmpeg = shutil.which("ffmpeg")
    d = config.workspace_dir() / "race-src"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    src = d / "source.mp4"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
                    "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=4",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(src)], check=True, capture_output=True)
    write_json_atomic(d / "meta.json", {"title": "race", "duration": 4.0, "width": 640, "height": 360,
                                        "fps": 30.0, "mode": "gaming"})
    write_json_atomic(d / "transcript.json", {"language": "en", "created_at": "t", "segments": [
        {"start": 0.5, "end": 3.0, "words": [{"start": 0.6, "end": 0.9, "word": " hello", "probability": 0.9},
                                             {"start": 1.0, "end": 1.4, "word": " there", "probability": 0.9}]}]})
    proj = Project("race-src", d)
    cand = {"id": "c01", "rank": 1, "start": 0.3, "end": 3.3, "duration": 3.0, "peak": 1.5,
            "reasons": [{"t": 1.5, "code": "voice_excited"}], "text": "hello there"}
    opts = ClipOptions.from_dict({"hook": False})
    dest = tmp_path / "01_c01_tiktok_mp4_h264.mp4"

    errors: list[BaseException] = []

    def render() -> None:
        try:
            clips.render_clip(proj, cand, opts, None, dest)
        except BaseException as exc:  # noqa: BLE001 - the test reports it
            errors.append(exc)

    first = threading.Thread(target=render, name="render-1")
    first.start()
    # the second one starts while the first is already encoding: the old shared temp name failed here
    second = threading.Thread(target=render, name="render-2")
    second.start()
    first.join(600)
    second.join(600)

    assert not errors, [str(e) for e in errors]
    assert dest.is_file() and dest.stat().st_size > 0
    leftovers = list(tmp_path.glob("*.partial*"))
    assert not leftovers, leftovers
    shutil.rmtree(d, ignore_errors=True)
