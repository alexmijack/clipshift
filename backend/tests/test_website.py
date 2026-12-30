"""1.2.74: the website (docs/sitegen -> docs/site) in 12 languages."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SITEGEN = ROOT / "docs" / "sitegen"

# sentences of the privacy policy / home page that Google reviewed for the YouTube API (keep them)
GOOGLE_REVIEWED = [
    "adheres to the <a href=\"https://developers.google.com/terms/api-services-user-data-policy\">Google\n    API Services User Data Policy</a>, including the Limited Use requirements",
    "ClipShift uses the <b>YouTube API Services</b>",
    "Any number that was not refreshed for <b>30 days</b> is deleted automatically.",
    "We do not receive, sell, rent or share YouTube data or any other data.",
]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("sitegen_build", SITEGEN / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = tmp_path_factory.mktemp("site")
    # the static files (fonts, images) are not copied: the HTML is what is checked here
    mod.OUT = out
    assert mod.main([]) == 0
    return mod, out


def test_every_language_has_every_text():
    spec = importlib.util.spec_from_file_location("sitegen_build2", SITEGEN / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    texts = mod.load_texts()
    assert sorted(texts) == sorted(["en", "tr", "es", "pt", "de", "fr", "hu", "pl", "ru", "ar", "zh", "ja"])
    assert mod.check_texts(texts) == []


def test_all_pages_are_written_with_alternates(site):
    mod, out = site
    pages = sorted(p.relative_to(out).as_posix() for p in out.rglob("*.html"))
    assert len(pages) == 12 * 9 + 4  # 9 pages per language + 404 + the Instagram sign-in relay (1.2.103)
    # + the Pro checkout (noindex, not in the sitemap) + Google's ownership file
    assert "connect/instagram.html" in pages
    assert "checkout/index.html" in pages
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    assert sitemap.count("<loc>") == 108 and 'hreflang="x-default"' in sitemap
    assert "Sitemap: https://clipshift.ru/sitemap.xml" in (out / "robots.txt").read_text(encoding="utf-8")
    home = (out / "index.html").read_text(encoding="utf-8")
    for lang in ("en", "tr", "pt-BR", "zh-Hans", "ar", "x-default"):
        assert f'hreflang="{lang}"' in home
    assert '<html lang="ar" dir="rtl">' in (out / "ar" / "index.html").read_text(encoding="utf-8")
    assert '"@type":"SoftwareApplication"' in home and '"@type":"FAQPage"' in (out / "faq.html").read_text(encoding="utf-8")


def test_google_site_ownership_proof_stays(site):
    _, out = site
    name = "google182e06ea924d62bd.html"
    assert (out / name).read_bytes() == b"google-site-verification: google182e06ea924d62bd.html"
    tag = '<meta name="google-site-verification" content="iOInMi9T_bFTHisYL5jzp2Wgl0TOkQDsVzai_t736vk" />'
    home = (out / "index.html").read_text(encoding="utf-8")
    assert home.split("</head>")[0].count(tag) == 1
    assert "google-site-verification" not in (out / "tr" / "index.html").read_text(encoding="utf-8")


def test_privacy_and_terms_keep_the_reviewed_text_and_urls(site):
    mod, out = site
    privacy = (out / "privacy.html").read_text(encoding="utf-8")  # same URL Google knows
    for s in GOOGLE_REVIEWED:
        assert s in privacy or s in (out / "index.html").read_text(encoding="utf-8"), s[:60]
    assert (out / "terms.html").is_file()
    tr = (out / "tr" / "privacy.html").read_text(encoding="utf-8")
    assert '<div lang="en">' in tr and GOOGLE_REVIEWED[1] in tr  # the binding English text, below a summary
    home = (out / "index.html").read_text(encoding="utf-8")
    assert "How ClipShift uses YouTube" in home and "yt-analytics.readonly" not in home  # scope dropped in 1.2.81


def test_offer_page_has_the_seller_details_and_checkout_asks_for_consent(site):
    """Robokassa checks: a public offer with the seller's name / INN / email, price, delivery and refunds,
    a footer link to it, and a consent checkbox on the checkout that links the offer and the privacy policy."""
    mod, out = site
    for page in (out / "offer.html", out / "ru" / "offer.html", out / "tr" / "offer.html"):
        html = page.read_text(encoding="utf-8")
        for s in (mod.SELLER_NAME, mod.SELLER_INN, mod.SELLER_EMAIL, "30", "499", "11", "Robokassa"):
            assert s in html, (page.parent.name, page.name, s)
        assert "{seller_" not in html and "{checkout}" not in html
        assert "Возврат" in html and "публичной оферт" in html
    en = (out / "offer.html").read_text(encoding="utf-8")
    assert '<div class="wrap narrow doc" lang="ru">' in en and "<h1>Публичная оферта" in en
    ru = (out / "ru" / "offer.html").read_text(encoding="utf-8")
    assert ru.split("<body>")[1].split("</h1>")[0].rstrip().endswith("Публичная оферта (лицензионный договор)") and '<div lang="en">' not in ru
    tr = (out / "tr" / "offer.html").read_text(encoding="utf-8")
    assert '<div lang="ru">' in tr and "Kamu teklifi" in tr
    assert 'href="offer.html"' in (out / "index.html").read_text(encoding="utf-8")
    assert 'href="../ru/offer.html"' in (out / "ru" / "index.html").read_text(encoding="utf-8")
    assert (out / "sitemap.xml").read_text(encoding="utf-8").count("/offer.html") >= 12
    checkout = (out / "checkout" / "index.html").read_text(encoding="utf-8")
    assert 'id="agree"' in checkout and 'type="checkbox"' in checkout
    assert 'id="lk-offer" href="../offer.html"' in checkout and 'id="lk-privacy" href="../privacy.html"' in checkout
    assert "781102320354" in checkout and "checkout.js" not in checkout  # the script is inlined
    assert "need_agree" in checkout


def test_no_external_fonts_scripts_or_trackers(site):
    mod, out = site
    # canonical / og / alternate links + the site owner's Yandex.Metrika counter (id 115600645)
    allowed = ("https://clipshift.ru/", "https://mc.yandex.ru/")
    for page in out.rglob("*.html"):
        html = page.read_text(encoding="utf-8")
        for tag, attr in (("script", "src"), ("link", "href"), ("img", "src"), ("source", "src"), ("iframe", "src")):
            for m in re.finditer(rf"<{tag}\b[^>]*\b{attr}=\"(https?://[^\"]+)\"", html):
                if tag == "link" and re.search(r'rel="(canonical|alternate)"', m.group(0)):
                    continue
                assert m.group(1).startswith(allowed), f"{page.name}: {m.group(0)[:120]}"
        assert "googletagmanager" not in html and "google-analytics" not in html and "fonts.googleapis" not in html
    css = (out / "site.css").read_text(encoding="utf-8")
    assert "http" not in css  # fonts come from the site itself


def test_feedback_links_prefill_the_issue_form(site):
    mod, out = site
    contact = (out / "contact.html").read_text(encoding="utf-8")
    assert "issues/new?template=bug_report.yml&source=website" in contact
    assert "template=feature_request.yml&source=website" in contact and "security/advisories/new" in contact
    assert "@gmail" not in contact  # no personal e-mail address on the site


def test_favicon_is_the_app_logo():
    spec = importlib.util.spec_from_file_location("make_icons", ROOT / "installer" / "make_icons.py")
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert (ROOT / "docs" / "site" / "favicon.svg").read_text(encoding="utf-8") == mi.svg("dark")
    assert (ROOT / "frontend" / "public" / "favicon.svg").read_text(encoding="utf-8") == mi.svg("dark")
    assert mi.MARK_A.lower() in mi.svg("dark").lower() and mi.CS_C in mi.svg("dark") and "FFD23F" not in mi.svg("dark")  # ClipShift CS mark


# ---- phase D7: proof on the website (demo video, real results, comparison, requirements, download trust)


def test_hero_shows_kick_promise_and_the_demo_video_first(site):
    mod, out = site
    home = (out / "index.html").read_text(encoding="utf-8")
    hero = home[home.index('<section class="hero">'):home.index("</section>", home.index('<section class="hero">'))]
    assert "Works with Kick" in hero
    for s in ("100% free", "No watermark", "No limits", "Runs on your PC"):
        assert s in hero, s
    # the demo is part of the hero (above the fold), autoplays muted, has a poster and captions in every language
    video = re.search(r"<video\b[^>]*>", hero).group(0)
    for attr in ("autoplay", "muted", "loop", "playsinline", "controls", 'poster="img/demo-poster.webp"'):
        assert attr in video, attr
    assert hero.count('<track kind="captions"') == 12 and 'srclang="en" label="English" src="img/demo-en.vtt" default' in hero
    for code in mod.CODES:
        vtt = (out / "img" / f"demo-{code}.vtt").read_text(encoding="utf-8")
        assert vtt.startswith("WEBVTT") and vtt.count("-->") == len(mod.DEMO_CUES)
    assert mod.DEMO_CUES[-1][1] == 31.0  # the video's length (docs/phase-d7.md)
    # reduced motion pauses it
    assert "prefers-reduced-motion: reduce" in home


def test_real_results_gallery_has_before_and_after_pairs(site):
    mod, out = site
    home = (out / "index.html").read_text(encoding="utf-8")
    assert home.index('id="results"') < home.index('id="how"')  # right after the hero
    assert 4 <= home.count('class="ba"') <= 6
    for n in range(1, home.count('class="ba"') + 1):
        assert f"img/results/{n}-before.webp" in home and f"img/results/{n}-after.webp" in home
        assert (mod.REPO / "docs" / "site" / "img" / "results" / f"{n}-before.webp").is_file()
        assert (mod.REPO / "docs" / "site" / "img" / "results" / f"{n}-after.webp").is_file()
    texts = mod.load_texts()
    for code in mod.CODES:
        for it in texts[code]["results"]["items"]:
            assert it["title"] not in ("TITLE", "") and it["why"] not in ("WHY", ""), code


def test_comparison_table_is_dated_and_sourced(site):
    mod, out = site
    home = (out / "index.html").read_text(encoding="utf-8")
    table = home[home.index('id="compare"'):home.index("</section>", home.index('id="compare"'))]
    for name in ("ClipShift", "Eklipse", "OpusClip", "StreamLadder"):
        assert f'<th scope="col">{name}</th>' in table
    assert "28 November 2026" in table and table.count("<tr>") == 1 + 9
    for row in ("Price", "Watermark", "Clip limits", "Kick", "Swear-word bleeping", "Languages", "Game-aware detection"):
        assert f'<th scope="row">{row}</th>' in table
    # official pages only
    for u in mod.COMPARE_SOURCES:
        assert u.startswith(("https://eklipse.gg/", "https://www.opus.pro/", "https://help.opus.pro/",
                             "https://streamladder.com/", "https://www.streamladder.com/")) and f'href="{u}"' in table


def test_russian_cloud_competitors_table_is_dated_and_sourced(site):
    mod, out = site
    home = (out / "index.html").read_text(encoding="utf-8")
    table = home[home.index('id="compare-ru"'):home.index("</section>", home.index('id="compare-ru"'))]
    for name in ("ClipShift", "Klipni", "EZcut", "MnogoReels", "Shortsmaker"):
        assert f'<th scope="col">{name}</th>' in table
    assert "30 December 2026" in table and table.count("<tr>") == 1 + 7
    for row in ("Price and payment from Russia", "Watermark", "Limits", "Where the video is processed",
                "Platforms and sources", "Autopilot and publishing", "Who it is for"):
        assert f'<th scope="row">{row}</th>' in table
    for u in mod.COMPARE_RU_SOURCES:
        assert u.startswith(("https://clipni.ru/", "https://ezcut.ai/", "https://mnogo-reels.ru/",
                             "https://shortsmaker.ru/")) and f'href="{u}"' in table
    ru = (out / "ru" / "index.html").read_text(encoding="utf-8")
    assert '<th scope="col">Клипни</th>' in ru


def test_youtube_section_stays_on_the_home_page_collapsed(site):
    mod, out = site
    home = (out / "index.html").read_text(encoding="utf-8")
    sec = home[home.index('<section id="youtube"'):home.index("</section>", home.index('<section id="youtube"'))]
    assert "How ClipShift uses YouTube" in sec and "<code>youtube</code>" in sec and "yt-analytics.readonly" not in sec
    assert '<details class="more" id="youtube-details">' in sec and "<details class=\"more\" id=\"youtube-details\" open" not in sec
    assert "Your look" not in home and "Themes and colours" in home
    assert "Edge, Chrome, Opera and Brave" in home


def test_download_page_has_checksums_requirements_times_and_mac(site):
    mod, out = site
    dl = (out / "download.html").read_text(encoding="utf-8")
    stats = mod.load_json(mod.STATS_FILE)
    assert "bash ~/Downloads/install.sh" in dl and mod.INSTALL_SH_URL in dl
    sums = stats["sha256"].get(mod.VERSION)
    if sums:  # the release's checksum files exist (stats refreshed after the release)
        assert re.fullmatch(r"[0-9a-f]{64}", sums["setup"]) and f'<code class="hash" translate="no">{sums["setup"]}</code>' in dl
        assert sums["install_sh"] in dl
        assert dl.index('id="checksum"') < dl.index('id="requirements"')  # right below the download button
    else:  # a version bump before its release: no box, and never another version's checksum
        assert '<code class="hash"' not in dl
        assert not any(v["setup"] in dl for v in stats["sha256"].values())
    for part in ("Processor", "Memory", "Graphics card", "Disk"):
        assert f'<th scope="row">{part}</th>' in dl
    bench = mod.load_json(mod.BENCH_FILE)
    assert "gpu60" in bench["measured"] and any(k.startswith("light") for k in bench["measured"])
    assert 'id="speed"' in dl and "1-hour stream" in dl and "3-hour stream" in dl and bench["machine"]["cpu"] in dl
    # cells without a run of that length are estimated, and the table says so
    sec, est = mod.bench_seconds(bench, "gpu", 60)
    assert not est and sec == bench["measured"]["gpu60"]["total"]
    s180, est180 = mod.bench_seconds(bench, "gpu", 180)
    assert est180 and 2 * sec < s180 < 3 * sec
    assert "(estimated)" in dl and "Times marked" in dl
    assert "smartscreen.webp" in dl
    # the badges are drawn at build time: no request to a badge service (a brand-new repo with 0 stars
    # and 0 downloads shows no count badge at all)
    assert "shields.io" not in dl
    if stats.get("stars") or stats.get("downloads"):
        assert f"{mod.GH}/stargazers" in (out / "index.html").read_text(encoding="utf-8")


def test_durations_read_like_people_say_them():
    spec = importlib.util.spec_from_file_location("sitegen_build3", SITEGEN / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    t = mod.load_texts()["en"]
    assert mod.fmt_duration(7 * 60 + 20, t) == "about 7 min"
    assert mod.fmt_duration(42 * 60, t) == "about 40 min"
    assert mod.fmt_duration(83 * 60, t) == "about 1 h 25 min"
    assert mod.fmt_duration(119 * 60, t) == "about 2 h"
    assert mod.compact_number(2827, "en") == "2.8k" and mod.compact_number(2827, "de") == "2,8k"
    assert mod.compact_number(37, "tr") == "37"


# ---- 1.2.78: the website always offers the latest release (version, size, checksums) ----

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_committed_site_offers_this_version():
    """docs/site is rebuilt on every version bump: an old version or another version's checksum fails."""
    import json

    build = _load("sitegen_build4", SITEGEN / "build.py")
    site = ROOT / "docs" / "site"
    offered = json.loads((site / "release.json").read_text(encoding="utf-8"))
    assert offered["version"] == build.VERSION, "run python docs/sitegen/build.py after the VERSION bump"
    dl = (site / "download.html").read_text(encoding="utf-8")
    assert build.SETUP_NAME in dl and f"version {build.VERSION}" in dl
    assert f'id="v{build.VERSION}"' in (site / "updates.html").read_text(encoding="utf-8")
    stats = build.load_json(build.STATS_FILE)
    want = stats.get("sha256", {}).get(build.VERSION, {})
    for kind in ("setup", "install_sh"):
        assert offered["files"][kind]["sha256"] == want.get(kind)
        if want.get(kind):
            assert want[kind] in dl
    for v, sums in stats.get("sha256", {}).items():
        if v != build.VERSION and sums.get("setup") != want.get("setup"):
            assert sums["setup"] not in dl, f"download page shows the checksum of {v}"


def test_size_comes_from_the_release_asset(site):
    mod, out = site
    stats = mod.load_json(mod.STATS_FILE)
    known = stats.get("bytes", {})
    if known:
        newest = max(known, key=lambda v: [int(x) for x in v.split(".")])
        expect = round(known.get(mod.VERSION, known[newest])["setup"] / 1_000_000)
        assert mod.setup_mb() == expect
        assert f"{expect} MB" in (out / "download.html").read_text(encoding="utf-8")


def test_check_release_catches_a_stale_site(site):
    mod, out = site
    chk = _load("check_release", SITEGEN / "check_release.py")
    pages = chk.read_site(str(out))
    v = mod.VERSION
    rel = {"version": v, "files": {
        "setup": {"name": f"ClipShift-Setup-{v}.exe", "sha256": "a" * 64, "bytes": 5},
        "install_sh": {"name": "install.sh", "sha256": "b" * 64, "bytes": 6}}}
    problems = chk.compare(pages, rel)
    assert any("checksum" in p for p in problems)  # the built site doesn't carry these made-up sums
    fake = dict(pages, **{"release.json": __import__("json").dumps({"version": v, "files": {
        "setup": {"sha256": "a" * 64, "bytes": 5}, "install_sh": {"sha256": "b" * 64, "bytes": 6}}}),
        "download.html": pages["download.html"] + "a" * 64 + "b" * 64})
    assert chk.compare(fake, rel) == []
    newer = dict(rel, version="99.0.0")
    stale = chk.compare(fake, newer)
    assert any("latest release is 99.0.0" in p for p in stale) and any("Updates page" in p for p in stale)
    missing = {"version": v, "files": {k: dict(f, sha256=None) for k, f in rel["files"].items()}}
    assert any("no install.sh.sha256" in p for p in chk.compare(fake, missing))


def test_every_release_publishes_the_website():
    wf = (ROOT / ".github" / "workflows" / "installer.yml").read_text(encoding="utf-8")
    job = wf[wf.index("  website:"):wf.index("  build-test-release:")]
    assert "needs: [macos-script, build-test-release]" in job
    assert "build.py --stats --require-release" in job and "check_release.py" in job
    assert 'gh release upload "v$v" "website-$v.zip"' in job
    daily = (ROOT / ".github" / "workflows" / "site-check.yml").read_text(encoding="utf-8")
    assert "schedule:" in daily and "site_watchdog.py" in daily  # 1.2.101: check_release + the update chain
    assert 'SITE_URL = "https://clipshift.ru/"' in (SITEGEN / "site_watchdog.py").read_text(encoding="utf-8")
    site_wf = (SITEGEN / "site-repo" / "update.yml").read_text(encoding="utf-8")
    assert "update_from_release.py" in site_wf and "check_release.py" in site_wf
    publish = (ROOT / "docs" / "publish-site.sh").read_text(encoding="utf-8")
    assert "site-repo/update.yml" in publish and "check_release.py" in publish


def test_site_repo_update_refuses_odd_files():
    upd = (SITEGEN / "site-repo" / "update_from_release.py").read_text(encoding="utf-8")
    m = re.search(r'ALLOWED = re.compile\(r"(.+)"\)', upd)
    allowed = re.compile(m.group(1))
    for ok in ("index.html", "tr/download.html", "img/shots/a-1280.webp", "fonts/x.woff2", "release.json"):
        assert allowed.match(ok)
    for bad in ("run.sh", "x.exe", ".github/workflows/evil.yml", "a b.html", "x.js"):
        assert not allowed.match(bad)
    assert '".." in n.split("/")' in upd and 'n.startswith("/")' in upd


def test_site_repo_update_unpacks_the_release_zip(site, tmp_path, monkeypatch):
    """The site repo's script with a fake release: old site + website-<v>.zip -> the new site, own files kept."""
    import io
    import json
    import shutil
    import sys
    import zipfile

    mod, out = site
    v = mod.VERSION
    repo = tmp_path / "site-repo"
    (repo / ".github").mkdir(parents=True)
    shutil.copy(SITEGEN / "site-repo" / "update_from_release.py", repo / ".github")
    shutil.copy(SITEGEN / "check_release.py", repo / ".github")
    (repo / "README.md").write_text("keep", encoding="utf-8")
    (repo / "old.html").write_text("stale", encoding="utf-8")
    (repo / "release.json").write_text(json.dumps({"version": "0.0.1"}), encoding="utf-8")
    built = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    sums = {"setup": "c" * 64, "install_sh": "d" * 64}
    rj = json.loads(built["release.json"])
    for k in sums:
        rj["files"][k].update(sha256=sums[k], bytes=7)
    built["release.json"] = json.dumps(rj).encode()
    built["download.html"] += ("c" * 64 + "d" * 64).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in built.items():
            z.writestr(n, b)
    monkeypatch.syspath_prepend(str(repo / ".github"))
    sys.modules.pop("check_release", None)
    upd = _load("update_from_release", repo / ".github" / "update_from_release.py")
    chk = sys.modules["check_release"]
    rel_api = {"tag_name": f"v{v}", "assets": [{"name": f"website-{v}.zip", "browser_download_url": "https://x/z"}]}
    rel = {"version": v, "files": {"setup": {"name": mod.SETUP_NAME, "sha256": sums["setup"], "bytes": 7},
                                   "install_sh": {"name": "install.sh", "sha256": sums["install_sh"], "bytes": 7}}}
    monkeypatch.setattr(chk, "_get", lambda url, api=False: json.dumps(rel_api).encode())
    monkeypatch.setattr(chk, "latest_release", lambda repo_name=None: rel)
    monkeypatch.setattr(upd, "_get", lambda url: buf.getvalue())
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert upd.main() == 0
    assert json.loads((repo / "release.json").read_text(encoding="utf-8"))["version"] == v
    assert (repo / "README.md").read_text(encoding="utf-8") == "keep" and not (repo / "old.html").exists()
    assert (repo / ".github" / "check_release.py").is_file() and (repo / "tr" / "download.html").is_file()
    assert upd.main() == 0  # second run: already current, nothing to do
    # a zip with a script in it is refused and the site stays as it is
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("index.html", "x")
        z.writestr("release.json", "{}")
        z.writestr("evil.sh", "x")
    (repo / "release.json").write_text(json.dumps({"version": "0.0.1"}), encoding="utf-8")
    monkeypatch.setattr(upd, "_get", lambda url: bad.getvalue())
    assert upd.main() == 1 and (repo / "tr" / "download.html").is_file()


def test_pages_are_built_without_pillow(monkeypatch):
    """1.2.105: the release job builds the site with plain Python; a Pillow import there left the website behind."""
    import sys

    from PIL import Image

    spec = importlib.util.spec_from_file_location("sitegen_build3", SITEGEN / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    shots = sorted((ROOT / "docs/site/img/shots").glob("*.webp"))
    assert shots
    for f in shots:
        with Image.open(f) as im:
            assert mod.webp_size(f) == im.size, f.name
    monkeypatch.setitem(sys.modules, "PIL", None)
    assert 'width="' in mod.picture("en", shots[0].name.rsplit("-", 1)[0], "x", 1280, 800)
