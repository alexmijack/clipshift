"""1.2.105: the texts sent to TikTok, Meta and Google, the privacy policy and the app must say the same."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from sharkyclips import config, platforms, youtube

REPO = Path(__file__).resolve().parents[2]
FORMS = REPO / "docs/platform-approval"
POLICY = (REPO / "docs/sitegen/legal/privacy.html").read_text(encoding="utf-8")
FIELDS = json.loads((FORMS / "form-fields.json").read_text(encoding="utf-8"))
LANGS = ("en", "tr", "es", "pt", "de", "fr", "hu", "ru", "ar", "zh", "ja", "pl")


def flat(text: str) -> str:
    """One line, without Markdown quote marks and HTML tags."""
    text = re.sub(r"(?m)^\s*>\s?", "", text)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


def md(name: str) -> str:
    return flat((FORMS / name).read_text(encoding="utf-8"))


def strings(node) -> list[str]:
    if isinstance(node, dict):
        return [s for v in node.values() for s in strings(v)]
    if isinstance(node, list):
        return [s for v in node for s in strings(v)]
    return [node] if isinstance(node, str) else []


def section(anchor: str) -> str:
    """The policy's part from its anchor to the next h2."""
    start = POLICY.index(f'id="{anchor}"')
    end = POLICY.find("<h2", start + 1)
    return POLICY[start:end if end > 0 else None]


# ------------------------------------------------------------------ the permissions are the ones the app asks for


def asked() -> dict[str, set[str]]:
    return {"tiktok": set(platforms.TIKTOK_SCOPES.split(",")), "instagram": set(platforms.UNIFIED_SCOPES.split(",")),
            "google": {s.rsplit("/", 1)[1] for s in youtube.SCOPES}}


@pytest.mark.parametrize("who,anchor,doc", [("tiktok", "tiktok", "tiktok.md"), ("instagram", "instagram", "meta.md"),
                                            ("google", "youtube", "google.md")])
def test_policy_forms_and_app_name_the_same_permissions(who, anchor, doc):
    want = asked()[who]
    table = set(re.findall(r"<tr><td><code>([\w.]+)</code></td>", section(anchor)))
    if who == "instagram":  # 1.2.116: the Facebook Page permissions stand in the same section, in their own table
        from sharkyclips import fbpage

        want = want | set(fbpage.SCOPES)
    assert table == want, (who, "policy table", table, want)
    text = (FORMS / doc).read_text(encoding="utf-8")
    for scope in want:
        assert scope in text, (doc, scope)
    fields = json.dumps(FIELDS["meta" if who == "instagram" else who])
    assert all(s in fields for s in want), who


def test_tiktok_asks_for_three_permissions_and_not_for_the_video_list():
    """1.2.106: the owner's application has no video.list; nothing may name it as something the app asks for."""
    want = ["user.info.basic", "video.upload", "video.publish"]
    assert platforms.TIKTOK_SCOPES.split(",") == want and list(FIELDS["tiktok"]["scopes"]) == want
    doc = (FORMS / "tiktok.md").read_text(encoding="utf-8")
    assert re.findall(r"(?m)^\| `([\w.]+)` \| [A-Z]", doc.split("## 3.")[1].split("## 4.")[0]) == want
    files = [REPO / "docs/sitegen/legal/privacy.html", FORMS / "form-fields.json", FORMS / "screencast.md",
             FORMS / "real-consent.md", REPO / "frontend/src/components/Accounts.tsx", *FORMS.glob("record_*")]
    files += [REPO / "docs/site" / ("" if x == "en" else x) / "privacy.html" for x in LANGS]
    for f in files:
        assert "video.list" not in f.read_text(encoding="utf-8"), f
    for f in files[-len(LANGS):]:  # the built policy, every language
        assert all(f"<code>{s}</code>" in f.read_text(encoding="utf-8") for s in want), f
    for text in (md("tiktok.md"), json.dumps(FIELDS["tiktok"])):
        assert "show the views and likes" not in text and "doesn't send drafts" in text


def test_video_upload_is_explained_the_same_way_everywhere():
    """1.2.107: TikTok adds video.upload by itself with the Content Posting API; the app makes no drafts."""
    reason = FIELDS["tiktok"]["scopes"]["video.upload"]
    row = flat(re.search(r"<tr><td><code>video\.upload</code>.*?</tr>", section("tiktok"), re.S).group(0))
    for name, t in (("form", reason), ("tiktok.md", md("tiktok.md")), ("policy", row)):
        assert "automatically" in t and "Content Posting API" in t, name
        assert "inbox" in t and "drafts" in t and "video.publish" in t and "direct post" in t.lower(), name
    assert flat(reason) in md("tiktok.md")
    for lang in LANGS:
        page = (REPO / "docs/site" / ("" if lang == "en" else lang) / "privacy.html").read_text(encoding="utf-8")
        assert row in flat(page), lang
    # what the texts promise: nothing in the app calls TikTok's draft (inbox) upload
    for f in (REPO / "backend/sharkyclips").rglob("*.py"):
        assert "publish/inbox" not in f.read_text(encoding="utf-8"), f


def test_no_permission_the_app_does_not_ask_for():
    everything = POLICY + json.dumps(FIELDS) + "".join(
        f.read_text(encoding="utf-8") for f in FORMS.glob("*.md")) + (
        REPO / "docs/audits/youtube-api-audit.md").read_text(encoding="utf-8")
    for other in ("instagram_manage_comments", "instagram_business_", "user.info.profile",
                  "user.info.stats", "youtube.force-ssl", "auth/yt-analytics"):
        assert other not in everything, other


def test_forced_messages_permission_is_never_presented_as_used():
    """Meta's Unified Login makes instagram_manage_messages a fixed part of the configuration (2026-12-19)."""
    name = "instagram_manage_messages"
    meta = FIELDS["meta"]
    note = meta["unused_permission_note"]
    assert "does not use " + name in note and "never reads, sends or stores Instagram messages" in note
    assert flat(note) in md("meta.md")
    assert name not in platforms.UNIFIED_SCOPES and name not in POLICY
    assert name not in meta["permission_reasons"] and name not in meta["unified_login"]["permissions"]
    for f in (REPO / "backend/sharkyclips").rglob("*.py"):
        assert name not in f.read_text(encoding="utf-8"), f


# ------------------------------------------------------------------ the form fields are the texts of the .md files


@pytest.mark.parametrize("who,doc", [("tiktok", "tiktok.md"), ("meta", "meta.md"), ("google", "google.md")])
def test_form_fields_and_documents_are_in_step(who, doc):
    text = md(doc)
    missing = [s[:90] for s in strings(FIELDS[who]) if len(s) > 160 and "docs/platform-approval/" not in s
               and "FILL_BY_HAND" not in s and any(flat(p) not in text for p in s.split("\n\n") if len(p) > 160)]
    assert not missing, missing


def test_files_the_forms_name_exist():
    for s in strings(FIELDS):
        for f in re.findall(r"docs/platform-approval/[\w./-]+\.(?:mp4|md|py)", s):
            assert (REPO / f).is_file(), f
    for doc in FORMS.glob("*.md"):
        for f in re.findall(r"`((?:[\w-]+/)*[\w-]+\.(?:md|py|mjs))`", doc.read_text(encoding="utf-8")):
            assert (FORMS / f).is_file() or (REPO / f).is_file() or list(REPO.glob(f"backend/**/{f}")), (doc.name, f)


def test_google_justification_is_the_same_in_the_app_guide():
    guide = flat((REPO / "docs/google-verification.md").read_text(encoding="utf-8"))
    for part in FIELDS["google"]["scope_justification"].split("\n\n"):
        assert flat(part) in guide, part[:80]
    assert len(FIELDS["google"]["scope_justification_short"]) <= 1000


# ------------------------------------------------------------------ no sentence the app contradicts


def test_share_or_autopilot_sentence():
    texts = {"tiktok.md": md("tiktok.md"), "meta.md": md("meta.md"), "google.md": md("google.md"), "policy": flat(POLICY)}
    for name, t in texts.items():
        assert "Autopilot" in t and "off by default" in t, name
        # the old promise was wrong for YouTube: Autopilot uploads without a press on Share
        for old in ("Nothing is posted without", "nothing is ever uploaded without", "never uploads anything by itself",
                    "never posts by itself", "never acts without the user"):
            assert old.lower() not in t.lower(), (name, old)


def test_autopilot_is_off_until_the_user_turns_it_on():
    from sharkyclips import autopilot

    assert config.DEFAULTS.get("easy_autopilot") in (None, False)
    assert config.DEFAULTS.get("watch_publish", "off") in ("off", None)
    before = config.get("easy_autopilot")
    try:
        for value in (None, False, 1, "yes"):  # only an explicit "on" from the switch counts
            config.update(easy_autopilot=value)
            assert autopilot.enabled() is False, value
    finally:
        config.update(easy_autopilot=before)


def test_google_texts_do_not_claim_what_is_not_there():
    for name in ("google.md",):
        t = md(name)
        assert "privacy setting the user sees" not in t  # the share screen has none
        assert "not uploaded with ClipShift" in t  # Channel style reads those too: said openly
    assert "channel-style" in POLICY


@pytest.mark.parametrize("lang", LANGS)
def test_every_language_tells_about_channel_style(lang):
    texts = json.loads((REPO / f"docs/sitegen/i18n/{lang}.json").read_text(encoding="utf-8"))

    def find(node, key):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == key:
                    return v
                hit = find(v, key)
                if hit:
                    return hit
        return None

    body = find(texts, "channel") or texts.get("privacy.channel")
    assert body and len(flat(body if isinstance(body, str) else json.dumps(body, ensure_ascii=False))) > 120, lang
    page = REPO / "docs/site" / ("" if lang == "en" else lang) / "privacy.html"
    assert "channel-style" in page.read_text(encoding="utf-8"), lang


# ------------------------------------------------------------------ the languages don't mix


def test_translation_check_catches_another_language():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = ("import {mixed} from './frontend/scripts/lang-mix.mjs';"
            "console.log(JSON.stringify([mixed('ja','進階'),mixed('ja','詳細設定'),mixed('tr','Gelişmiş ayarlar'),"
            "mixed('zh','高级设置'),mixed('zh','詳細設定を開く'),mixed('en','Настройки')].map(x=>!!(x&&x.length!==0))))")
    r = subprocess.run([node, "--input-type=module", "-e", code], cwd=str(REPO), capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert json.loads(r.stdout) == [True, False, False, False, True, True], r.stdout + r.stderr
