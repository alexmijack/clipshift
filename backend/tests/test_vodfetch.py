"""1.2.95 (#37): Kick / Twitch VODs arrive whole and without ads (fake site, real ffmpeg, no network).

An ad playlist is caught before any download and the next way is tried; ad segments are never
downloaded; a broken download continues; 403 / 429 are retried; unreadable cookies move on to the next
browser; subscriber-only Twitch VODs say so at once; Kick's current endpoints give the source playlist.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from sharkyclips import browsers, ingest, kick, vodfetch
from sharkyclips.errors import ClipShiftError, require_tool

CDN = "https://cdn.example/vod/1080p"
ADS = "https://ads.example/pod"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_VOD_WAIT_SCALE", "0")
    monkeypatch.setenv("SHARKYCLIPS_VOD_CAPTURE", "0")
    monkeypatch.setenv("SHARKYCLIPS_VOD_COOKIES", "none")


@pytest.fixture(scope="module")
def segs(tmp_path_factory) -> dict[str, bytes]:
    """Three real 2 s TS segments of the stream and two of an ad (other picture)."""
    d = tmp_path_factory.mktemp("hls")
    ff = require_tool("ffmpeg")
    out = {}
    for name, src in (("seg", "testsrc=size=160x90:rate=10"), ("ad", "color=c=red:size=160x90:rate=10")):
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", src, "-f", "lavfi", "-i", "sine=f=440",
                        "-t", "6" if name == "seg" else "4", "-c:v", "libx264", "-g", "20", "-c:a", "aac",
                        "-f", "hls", "-hls_time", "2", "-hls_segment_filename", str(d / f"{name}%d.ts"),
                        str(d / f"{name}.m3u8")], check=True)
        for p in sorted(d.glob(f"{name}*.ts")):
            out[p.stem] = p.read_bytes()
    return out


class Resp:
    def __init__(self, status=200, body: bytes | str = b"", url="", headers=None):
        self.status_code = status
        self.content = body.encode() if isinstance(body, str) else body
        self.url = url
        self.headers = headers or {}

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, n):
        for i in range(0, len(self.content), n):
            yield self.content[i:i + n]


class FakeHTTP:
    """routes: url (no query) -> Resp, or a list of Resps served in turn (the last one repeats)."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[str] = []

    def _serve(self, url: str) -> Resp:
        key = url.split("?")[0]
        self.calls.append(key)
        r = self.routes.get(key)
        if r is None:
            return Resp(404, "", url)
        if isinstance(r, list):
            r = r.pop(0) if len(r) > 1 else r[0]
        if callable(r):
            r = r()
        r.url = r.url or url
        return r

    def get(self, url, **kw):
        return self._serve(url)

    def post(self, url, **kw):
        return self._serve(url)

    def request(self, method, url, **kw):
        return self._serve(url)


def media(entries: list[str]) -> str:
    return "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n" + "\n".join(entries) + "\n#EXT-X-ENDLIST\n"


def content_lines() -> list[str]:
    return [f"#EXTINF:2.000,\n{CDN}/{i}.ts" for i in range(3)]


def site(segs, playlist: str, extra: dict | None = None) -> FakeHTTP:
    routes = {f"{CDN}/{i}.ts": Resp(200, segs[f"seg{i}"]) for i in range(3)}
    routes.update({f"{ADS}/{i}.ts": Resp(200, segs[f"ad{i}"]) for i in range(2)})
    routes[f"{CDN}/index.m3u8"] = Resp(200, playlist)
    routes.update(extra or {})
    return FakeHTTP(routes)


def vod(expected=6.0) -> vodfetch.Vod:
    return vodfetch.Vod("https://www.twitch.tv/videos/1", "twitch", {"id": "v1", "title": "t", "duration": expected,
                                                                     "extractor_key": "TwitchVod"}, {"vid": "1"})


def only(monkeypatch, cands: list[tuple[str, str]]):
    monkeypatch.setattr(vodfetch, "paths", lambda v, h, http: [
        (n, (lambda n=n, u=u: [vodfetch.Candidate(n, u)])) for n, u in cands])


# ------------------------------------------------------------------ playlist rules


def test_ad_markers_are_recognised():
    text = media([
        "#EXT-X-CUE-OUT:30", f"#EXTINF:15,\n{CDN}/a.ts", f"#EXTINF:15,\n{CDN}/b.ts", "#EXT-X-CUE-IN",
        '#EXT-X-DATERANGE:ID="stitched-ad-1",CLASS="twitch-stitched-ad",START-DATE="2026-12-01T00:00:00Z"',
        f"#EXTINF:2.0,Amazon|123\n{CDN}/c.ts", "#EXT-X-DISCONTINUITY",
        f"#EXTINF:10,\n{CDN}/1.ts", f"#EXTINF:10,\n{CDN}/2.ts", "#EXT-X-DISCONTINUITY",
        f"#EXTINF:30,\n{ADS}/x.ts", "#EXT-X-DISCONTINUITY", f"#EXTINF:10,\n{CDN}/3.ts",
        f"#EXTINF:10,\n{CDN}/4-muted.ts"])  # Twitch's muted part is content
    pl = vodfetch.Playlist(CDN, vodfetch.parse_media(text, CDN + "/index.m3u8"))
    assert pl.content_s == pytest.approx(40.0)
    assert pl.ads_s == pytest.approx(62.0)
    assert [s.url.rsplit("/", 1)[1] for s in pl.content] == ["1.ts", "2.ts", "3.ts", "4-muted.ts"]


def test_variant_pick_respects_max_height():
    master = ("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=7000000,RESOLUTION=1920x1080\n1080p60/p.m3u8\n"
              "#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720\n720p60/p.m3u8\n"
              "#EXT-X-STREAM-INF:BANDWIDTH=160000,CODECS=\"mp4a.40.2\",VIDEO=\"audio_only\"\naudio/p.m3u8\n")
    assert vodfetch.pick_variant(master, "https://x/m.m3u8", 1080).endswith("1080p60/p.m3u8")
    assert vodfetch.pick_variant(master, "https://x/m.m3u8", 720).endswith("720p60/p.m3u8")
    assert vodfetch.pick_variant(master, "https://x/m.m3u8", 480).endswith("720p60/p.m3u8")  # smallest video


def test_length_tolerance():
    assert vodfetch.fits(2973.6, 2974) and vodfetch.fits(19999.8, 19999)
    assert not vodfetch.fits(30, 23960) and not vodfetch.fits(23960 - 600, 23960)
    assert not vodfetch.fits(80, 60) and vodfetch.fits(61, 60)
    assert not vodfetch.fits(23960 + 30, 23960), "a 30 s ad added to a long VOD is caught by its length too"


# ------------------------------------------------------------------ the download


def test_ad_playlist_is_caught_before_download_and_next_way_is_used(segs, monkeypatch, tmp_path):
    ad_only = media([f"#EXTINF:2.000,\n{ADS}/0.ts", f"#EXTINF:2.000,\n{ADS}/1.ts"])  # "the download is only 0:04"
    http = site(segs, media(content_lines()), {f"{ADS}/ad.m3u8": Resp(200, ad_only)})
    only(monkeypatch, [("yt-dlp", f"{ADS}/ad.m3u8"), ("official", f"{CDN}/index.m3u8")])
    res = vodfetch.fetch(vod(6.0), tmp_path, http=http)
    assert res.way == "official"
    assert "not downloaded" in res.attempts[0]["result"]
    assert not any(c.startswith(ADS) and c.endswith(".ts") for c in http.calls), "no ad segment was fetched"
    assert vodfetch._probe_duration(res.path) == pytest.approx(6.0, abs=0.6)
    assert not list(tmp_path.glob(".vodparts-*")), "the parts folder is gone after joining"


def test_inserted_ads_are_left_out_of_the_file(segs, monkeypatch, tmp_path):
    pre_roll = [f"#EXTINF:2.000,\n{ADS}/0.ts", f"#EXTINF:2.000,\n{ADS}/1.ts", "#EXT-X-DISCONTINUITY"]
    http = site(segs, media(pre_roll + content_lines()))
    only(monkeypatch, [("yt-dlp", f"{CDN}/index.m3u8")])
    res = vodfetch.fetch(vod(6.0), tmp_path, http=http)
    assert res.ads_removed_s == pytest.approx(4.0)
    assert vodfetch._probe_duration(res.path) == pytest.approx(6.0, abs=0.6)
    assert not any(c.startswith(ADS) for c in http.calls)


def test_broken_download_continues_where_it_stopped(segs, monkeypatch, tmp_path):
    monkeypatch.setattr(vodfetch, "WORKERS", 1)  # parts in order: 0 and 1 are done when 2 fails
    http = site(segs, media(content_lines()))
    http.routes[f"{CDN}/2.ts"] = Resp(404, "")  # gone for now
    pl = vodfetch.load(http, f"{CDN}/index.m3u8")
    with pytest.raises(vodfetch.PathFailed):
        vodfetch.download(pl, tmp_path, tmp_path / "source.mp4", http)
    parts = list(tmp_path.glob(".vodparts-*/*.ts"))
    assert len(parts) == 2, "the finished parts stay for the next try"
    http.routes[f"{CDN}/2.ts"] = Resp(200, segs["seg2"])
    http.calls.clear()
    vodfetch.download(pl, tmp_path, tmp_path / "source.mp4", http)
    assert [c.rsplit("/", 1)[1] for c in http.calls] == ["2.ts"], "only the missing part is downloaded again"
    assert vodfetch._probe_duration(tmp_path / "source.mp4") == pytest.approx(6.0, abs=0.6)


def test_parts_with_non_aac_sound_are_joined(tmp_path):
    """#58: the join forced the AAC-only filter, so a VOD whose sound isn't AAC failed with
    "Error opening output files: Invalid argument" on every way. The MP4 muxer adds it itself when needed."""
    ff = require_tool("ffmpeg")
    d = tmp_path / "hls"
    d.mkdir()
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10", "-f", "lavfi",
                    "-i", "sine=f=440", "-t", "6", "-c:v", "libx264", "-g", "20", "-c:a", "mp2",
                    "-f", "hls", "-hls_time", "2", "-hls_segment_filename", str(d / "s%d.ts"),
                    str(d / "s.m3u8")], check=True)
    routes = {f"{CDN}/{i}.ts": Resp(200, (d / f"s{i}.ts").read_bytes()) for i in range(3)}
    routes[f"{CDN}/index.m3u8"] = Resp(200, media(content_lines()))
    http = FakeHTTP(routes)
    pl = vodfetch.load(http, f"{CDN}/index.m3u8")
    out = vodfetch.download(pl, tmp_path, tmp_path / "source.mp4", http)
    assert vodfetch._probe_duration(out) == pytest.approx(6.0, abs=0.6)


def test_403_429_and_network_errors_are_retried(segs, tmp_path):
    http = site(segs, media(content_lines()))

    def boom():
        raise ConnectionError("reset")

    http.routes[f"{CDN}/1.ts"] = [Resp(429, ""), Resp(403, ""), boom, Resp(503, ""), Resp(200, segs["seg1"])]
    http.routes[f"{CDN}/index.m3u8"] = [Resp(429, ""), Resp(200, media(content_lines()))]
    pl = vodfetch.load(http, f"{CDN}/index.m3u8")
    vodfetch.download(pl, tmp_path, tmp_path / "source.mp4", http)
    assert http.calls.count(f"{CDN}/1.ts") == 5
    assert vodfetch._probe_duration(tmp_path / "source.mp4") == pytest.approx(6.0, abs=0.6)


def test_a_short_file_after_the_download_is_rejected(segs, monkeypatch, tmp_path):
    http = site(segs, media(content_lines()))
    only(monkeypatch, [("a", f"{CDN}/index.m3u8")])
    with pytest.raises(ClipShiftError) as e:
        vodfetch.fetch(vod(6.0), tmp_path, http=http, probe=lambda p: 1.0)
    assert e.value.code == "vod_no_complete_copy"
    assert (tmp_path / "rejected-download.mp4").is_file() and not (tmp_path / "source.mp4").exists()


# ------------------------------------------------------------------ cookies / browsers


def test_unreadable_cookies_move_on_to_the_next_browser(segs, monkeypatch, tmp_path):
    seen = []

    class YDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            who = (self.opts.get("cookiesfrombrowser") or ("none",))[0]
            seen.append(who)
            if who == "chrome":
                raise Exception("ERROR: Could not copy Chrome cookie database. See https://github.com/yt-dlp")
            return {"formats": [{"protocol": "m3u8_native", "vcodec": "avc1", "height": 1080,
                                 "url": f"{CDN}/index.m3u8"}]}

    monkeypatch.setenv("SHARKYCLIPS_VOD_COOKIES", "chrome")
    monkeypatch.setenv("SHARKYCLIPS_VOD_PATHS", "yt-dlp + ")  # only the signed-in ways
    monkeypatch.setattr(browsers, "cookie_order", lambda: ["chrome", "edge"])
    monkeypatch.setattr(browsers, "cookie_opts", lambda k: {"cookiesfrombrowser": (k,)})
    monkeypatch.setattr(ingest, "require_module", lambda *a: type("M", (), {"YoutubeDL": YDL}))
    res = vodfetch.fetch(vod(6.0), tmp_path, http=site(segs, media(content_lines())))
    assert seen == ["chrome", "edge"]
    assert res.way == "yt-dlp + edge cookies"
    assert "cookies not readable" in res.attempts[0]["result"]


def test_browser_list_knows_all_seven(monkeypatch, tmp_path):
    from sharkyclips import assist

    assert set(assist.ORDER) == {"chrome", "edge", "operagx", "opera", "brave", "vivaldi", "firefox"}
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "Opera Software" / "Opera GX Stable").mkdir(parents=True)
    if browsers.sys.platform == "win32":
        assert browsers.cookie_opts("operagx") == {
            "cookiesfrombrowser": ("opera", str(tmp_path / "Opera Software" / "Opera GX Stable"))}


def test_assisted_upload_uses_another_browser_when_the_default_cannot_fill(monkeypatch):
    """#45: Firefox (no Helper yet) is the default, Opera GX is installed: the mode is available and
    Opera GX is used, instead of "needs Google Chrome, Microsoft Edge, Opera GX or Brave"."""
    from sharkyclips import assist, platforms

    monkeypatch.delenv("SHARKYCLIPS_ASSIST_DEFAULT", raising=False)
    monkeypatch.setattr(assist, "installed", lambda: {"firefox": "C:/ff/firefox.exe", "operagx": "C:/gx/opera.exe"})
    monkeypatch.setattr(assist, "default_browser", lambda: "firefox")
    monkeypatch.setattr(assist, "seen", lambda key=None: 0.0)
    monkeypatch.setitem(platforms._assist_cache, "at", 0.0)
    assert assist.pick() == ("operagx", "C:/gx/opera.exe")
    assert platforms.assist_available()


# ------------------------------------------------------------------ the sites


def test_twitch_subscriber_only_is_said_at_once(monkeypatch):
    gql = vodfetch._gql()
    usher = f"{vodfetch._usher()}/vod/77.m3u8"
    http = FakeHTTP({gql: [Resp(200, json.dumps({"data": {"video": {"id": "77", "title": "x", "lengthSeconds": 9000,
                                                                     "owner": {"login": "ch"}}}})),
                           Resp(200, json.dumps({"data": {"videoPlaybackAccessToken": {"value": "v", "signature": "s"}}}))],
                     usher: Resp(403, json.dumps([{"error": "No access", "error_code": "vod_manifest_restricted"}]))})
    v = vodfetch.lookup("https://www.twitch.tv/videos/77", http)
    assert v.expected == 9000 and v.extra.get("restricted") is not None
    with pytest.raises(ClipShiftError) as e:
        vodfetch.fetch(v, Path("."), http=http)  # no browser sign-in: nothing else is tried
    assert e.value.code == "vod_subscriber_only"


def test_deleted_twitch_vod_is_a_clear_error():
    http = FakeHTTP({vodfetch._gql(): Resp(200, json.dumps({"data": {"video": None}}))})
    with pytest.raises(ClipShiftError) as e:
        vodfetch.lookup("https://www.twitch.tv/videos/5", http)
    assert e.value.code == "vod_gone"


def test_kick_current_endpoints_give_the_source_first(monkeypatch):
    vid = "01a23937-9268-78ad-8ebb-c9c0fdb2b52c"
    site_ = kick._site()
    web = kick._web()
    src = "https://stream.kick.com/x/ivs/v1/1/abc/2026/12/3/0/4/xyz/media/hls/master.m3u8"
    page = f'<html>"recording_url\\":\\"{src}\\",\\"start_time\\"</html>'
    pb = {"playback_url": {"vod": "https://web.kick.com/api/v1/stream/manifest.m3u8?init=t",
                           "thumbnail": src.replace("/hls/master.m3u8", "/thumbnails/thumbnail-sheet-{index}.webp")},
          "video_session": {"video_id": vid, "creator_id": "42", "video_duration": "2974", "video_title": "T"}}
    http = FakeHTTP({f"{web}/api/v1/stream/{vid}/playback": Resp(200, json.dumps(pb)),
                     f"{web}/api/v1/channels/42/videos": Resp(200, json.dumps({"data": [
                         {"id": vid, "duration": 2974, "title": "Feliz", "status": "public", "recording_url": "",
                          "start_time": "2026-12-03T00:04:33Z", "channel": {"slug": "westcol", "username": "Westcol"},
                          "category": {"name": "Just Chatting"}}]})),
                     f"{site_}/westcol/videos/{vid}": Resp(200, page)})
    info = kick.vod(f"https://kick.com/westcol/videos/{vid}", http)
    assert info["duration"] == 2974 and info["title"] == "Feliz" and info["categories"] == ["Just Chatting"]
    ways = kick.vod_playlists(info, info["_playback"], http)
    assert ways[0] == ("kick-source", src)
    assert ways[-1][0] == "kick-playback" and len(ways) == 2  # the thumbnails folder gave the same source


def test_kick_old_link_maps_to_the_new_id():
    old, new = "ca7bf56a-a11b-40a6-84df-946a7fc43e43", "01a23dec-9ab0-7c76-8848-3eebb6d3ec5f"
    site_, web = kick._site(), kick._web()
    pb_new = {"video_session": {"video_id": new, "creator_id": "668", "video_duration": "35446"}, "playback_url": {}}
    http = FakeHTTP({
        f"{web}/api/v1/stream/{old}/playback": Resp(404, json.dumps({"data": {"type": "NOT_FOUND"}})),
        f"{web}/api/v1/stream/{new}/playback": Resp(200, json.dumps(pb_new)),
        f"{site_}/api/v2/channels/xqc": Resp(200, json.dumps({"id": 668, "slug": "xqc"})),
        f"{site_}/api/v2/channels/xqc/videos": Resp(200, json.dumps([
            {"start_time": "2026-12-03 22:00:46", "video": {"uuid": old}}])),
        f"{web}/api/v1/channels/668/videos": Resp(200, json.dumps({"data": [
            {"id": new, "duration": 35446, "start_time": "2026-12-03T22:00:46Z", "status": "public",
             "channel": {"slug": "xqc"}}]}))})
    info = kick.vod(f"https://kick.com/xqc/videos/{old}", http)
    assert info["id"] == new and info["duration"] == 35446


def test_kick_and_twitch_vods_go_through_the_guard():
    assert vodfetch.handles("https://kick.com/westcol/videos/01a23937-9268-78ad-8ebb-c9c0fdb2b52c")
    assert vodfetch.handles("https://www.twitch.tv/videos/2951696083")
    assert vodfetch.handles("https://www.twitch.tv/somechannel/v/2951696083")
    assert not vodfetch.handles("https://www.twitch.tv/somechannel/clip/AbcDef")
    assert not vodfetch.handles("https://kick.com/westcol/clips/clip_01ABC")
    assert not vodfetch.handles("https://www.youtube.com/watch?v=abc")
