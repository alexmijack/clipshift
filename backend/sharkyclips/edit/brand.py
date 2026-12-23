"""Brand kit: channel name / handle, logo watermark, intro / outro cards and caption style,
saved as presets (config `brand_presets`, active ones in `brand_active_ids`). A render with the
"Brand kit" option on uses all active presets layered on top of each other. Logos live in ~/.sharkyclips/brand/."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from pathlib import Path

from .. import config
from ..errors import ClipShiftError

POSITIONS = ("tl", "tr", "bl", "br")
LOGO_EXTS = (".png", ".jpg", ".jpeg", ".webp")
MAX_LOGO_BYTES = 8 * 1024 * 1024
# 1.2.116 ad insert: one video per preset, played N times at start / middle / end of the clip
AD_POS = ("start", "middle", "end")
AD_EXTS = (".mp4", ".webm", ".mov")
MAX_AD_BYTES = 100 * 1024 * 1024
MAX_AD_SECONDS = 60.0
MAX_AD_COUNT = 5
# 1.2.116 retention video: a second video stacked above / below the clip (muted, loops to fit)
RET_POS = ("top", "bottom")
RET_EXTS = (".mp4", ".webm", ".mov")
MAX_RET_BYTES = 100 * 1024 * 1024
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT = {
    "name": "My channel",
    "channel": "",
    "handle": "",
    "logo": None,
    "logo_pos": "tr",
    "logo_size": 16,  # % of the canvas width
    "logo_opacity": 0.85,
    "show_handle": True,
    "intro": {"enabled": False, "text": "", "seconds": 1.5},
    "outro": {"enabled": False, "text": "", "seconds": 2.5},
    "ad": {"enabled": False, "file": None, "pos": "end", "count": 1},
    "retention": {"enabled": False, "file": None, "pos": "bottom"},
    "card_color": "#0E1A33",
    "caption_font": "",  # "" = the default font for the language
    "caption_color": "#FFFFFF",
    "caption_highlight": "#D9B56A",
    "caption_outline": "#000000",
    "rev": 0,
}


def folder() -> Path:
    return config.config_dir() / "brand"


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _color(v, default: str) -> str:
    v = str(v or "").strip()
    return v.upper() if HEX.match(v) else default


def _card(d, default: dict) -> dict:
    d = d if isinstance(d, dict) else {}
    return {"enabled": bool(d.get("enabled", default["enabled"])), "text": " ".join(str(d.get("text") or "").split())[:80],
            "seconds": _clamp(d.get("seconds", default["seconds"]), 0.5, 6.0, default["seconds"])}


def _ad(d, base: dict) -> dict:
    d = d if isinstance(d, dict) else {}
    b = base if isinstance(base, dict) else {}
    pos = d.get("pos", b.get("pos", "end"))
    try:
        count = int(d.get("count", b.get("count", 1)))
    except (TypeError, ValueError):
        count = 1
    return {"enabled": bool(d.get("enabled", b.get("enabled", False))),
            "file": b.get("file"),  # only the ad upload changes it
            "pos": pos if pos in AD_POS else "end",
            "count": max(1, min(MAX_AD_COUNT, count))}


def _ret(d, base: dict) -> dict:
    d = d if isinstance(d, dict) else {}
    b = base if isinstance(base, dict) else {}
    pos = d.get("pos", b.get("pos", "bottom"))
    return {"enabled": bool(d.get("enabled", b.get("enabled", False))),
            "file": b.get("file"),  # only the retention upload changes it
            "pos": pos if pos in RET_POS else "bottom"}


def clean(p: dict, old: dict | None = None) -> dict:
    """A valid preset from UI input (unknown keys dropped)."""
    base = {**DEFAULT, **(old or {})}
    out = {"id": str(p.get("id") or base.get("id") or "b" + secrets.token_hex(3))[:24]}
    out["name"] = " ".join(str(p.get("name", base["name"]) or "").split())[:40] or "Brand"
    out["channel"] = " ".join(str(p.get("channel", base["channel"]) or "").split())[:60]
    out["handle"] = str(p.get("handle", base["handle"]) or "").strip().lstrip("@").replace(" ", "")[:40]
    out["logo"] = base.get("logo")  # only the logo upload changes it
    pos = p.get("logo_pos", base["logo_pos"])
    out["logo_pos"] = pos if pos in POSITIONS else "tr"
    out["logo_size"] = _clamp(p.get("logo_size", base["logo_size"]), 5, 45, 16)
    out["logo_opacity"] = _clamp(p.get("logo_opacity", base["logo_opacity"]), 0.1, 1.0, 0.85)
    out["show_handle"] = bool(p.get("show_handle", base["show_handle"]))
    out["intro"] = _card(p.get("intro", base["intro"]), DEFAULT["intro"])
    out["outro"] = _card(p.get("outro", base["outro"]), DEFAULT["outro"])
    out["ad"] = _ad(p.get("ad", base.get("ad")), base.get("ad"))
    out["retention"] = _ret(p.get("retention", base.get("retention")), base.get("retention"))
    out["card_color"] = _color(p.get("card_color", base["card_color"]), DEFAULT["card_color"])
    out["caption_font"] = " ".join(str(p.get("caption_font", base["caption_font"]) or "").split())[:60]
    for k in ("caption_color", "caption_highlight", "caption_outline"):
        out[k] = _color(p.get(k, base[k]), DEFAULT[k])
    out["rev"] = int(base.get("rev") or 0) + (1 if old is not None and _sig(out) != _sig(old) else 0)
    return out


def _sig(p: dict) -> str:
    return json.dumps({k: v for k, v in p.items() if k != "rev"}, sort_keys=True)


def load() -> dict:
    presets = [clean(p, p) for p in (config.get("brand_presets") or []) if isinstance(p, dict)]
    active_ids = config.get("brand_active_ids")
    if not isinstance(active_ids, list):
        # Migration from old single active
        active = config.get("brand_active")
        if active and active in {p["id"] for p in presets}:
            active_ids = [active]
        else:
            active_ids = [presets[0]["id"]] if presets else []
    else:
        # Filter out invalid ids
        valid = {p["id"] for p in presets}
        active_ids = [aid for aid in active_ids if aid in valid]
    return {"presets": presets, "active_ids": active_ids}


def save(presets: list[dict], active_ids: list[str] | None) -> dict:
    old = {p["id"]: p for p in load()["presets"]}
    out = []
    for p in presets[:20]:
        if not isinstance(p, dict):
            continue
        prev = old.get(str(p.get("id") or ""))
        out.append(clean(p, prev))
    from .. import license as license_mod

    lic = license_mod.get_license()
    max_brands = int(lic["features"].get("max_brands", 1))
    if len(out) > max_brands:
        raise ClipShiftError(
            f"The {str(lic['tier']).title()} plan includes {max_brands} brand preset(s).",
            "Upgrade to Pro ($11/month) for unlimited brand presets.", code="upgrade_required")
    ids = {p["id"] for p in out}
    for pid, p in old.items():  # removed presets: delete their logo, ad and retention videos
        if pid not in ids:
            if p.get("logo"):
                (folder() / p["logo"]).unlink(missing_ok=True)
            if (p.get("ad") or {}).get("file"):
                (folder() / p["ad"]["file"]).unlink(missing_ok=True)
            if (p.get("retention") or {}).get("file"):
                (folder() / p["retention"]["file"]).unlink(missing_ok=True)
    if active_ids is None:
        active_ids = [out[0]["id"]] if out else []
    else:
        active_ids = [aid for aid in active_ids if aid in ids]
    config.update(brand_presets=out, brand_active_ids=active_ids)
    return load()


def get(pid: str | None) -> dict | None:
    data = load()
    pid = pid or (data["active_ids"][0] if data["active_ids"] else None)
    return next((p for p in data["presets"] if p["id"] == pid), None)


def active_presets() -> list[dict]:
    """All currently active presets in order (first = bottom layer)."""
    data = load()
    out = []
    for aid in data["active_ids"]:
        p = next((p for p in data["presets"] if p["id"] == aid), None)
        if p:
            out.append(p)
    return out


def active_preset() -> dict | None:
    """Backward compat: first active preset (bottom layer)."""
    presets = active_presets()
    return presets[0] if presets else None


def logo_path(preset: dict | None) -> Path | None:
    if not preset or not preset.get("logo"):
        return None
    path = folder() / preset["logo"]
    return path if path.is_file() else None


def store_logo(pid: str, data: bytes, filename: str) -> dict:
    data_all = load()
    preset = next((p for p in data_all["presets"] if p["id"] == pid), None)
    if preset is None:
        raise ClipShiftError("This brand preset doesn't exist any more.")
    ext = Path(filename).suffix.lower()
    if ext not in LOGO_EXTS:
        raise ClipShiftError("Use a PNG, JPG or WebP image for the logo.", "A PNG with a transparent background looks best.")
    if not data or len(data) > MAX_LOGO_BYTES:
        raise ClipShiftError("The logo file is empty or larger than 8 MB.")
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ClipShiftError("This image file can't be read.", "Save it as PNG and try again.")
    folder().mkdir(parents=True, exist_ok=True)
    name = f"{pid}_{hashlib.sha1(data).hexdigest()[:8]}{ext}"
    if preset.get("logo") and preset["logo"] != name:
        (folder() / preset["logo"]).unlink(missing_ok=True)
    (folder() / name).write_bytes(data)
    presets = [{**p, "logo": name, "rev": int(p.get("rev") or 0) + 1} if p["id"] == pid else p
               for p in data_all["presets"]]
    config.update(brand_presets=presets)
    return get(pid) or {}


def remove_logo(pid: str) -> dict:
    data_all = load()
    presets = []
    for p in data_all["presets"]:
        if p["id"] == pid and p.get("logo"):
            (folder() / p["logo"]).unlink(missing_ok=True)
            p = {**p, "logo": None, "rev": int(p.get("rev") or 0) + 1}
        presets.append(p)
    config.update(brand_presets=presets)
    return get(pid) or {}


def ad_path(preset: dict | None) -> Path | None:
    """The preset's ad video, when it has one and the file is still there."""
    if not preset:
        return None
    f = (preset.get("ad") or {}).get("file")
    if not f:
        return None
    path = folder() / f
    return path if path.is_file() else None


def ad_duration(preset: dict | None) -> float:
    """Seconds of the ad video (0.0 = no ad / unreadable), probed once per call."""
    path = ad_path(preset)
    if not path:
        return 0.0
    from ..audio import probe

    try:
        info = probe(path)
    except Exception:  # noqa: BLE001
        return 0.0
    return float(info.get("duration") or 0.0)


def store_ad(pid: str, data: bytes, filename: str) -> dict:
    """Save the preset's ad video: mp4 / webm / mov, <= 100 MB, <= 60 s, with a video track."""
    data_all = load()
    preset = next((p for p in data_all["presets"] if p["id"] == pid), None)
    if preset is None:
        raise ClipShiftError("This brand preset doesn't exist any more.")
    ext = Path(filename).suffix.lower()
    if ext not in AD_EXTS:
        raise ClipShiftError("Use an MP4, WebM or MOV video for the ad.",
                             "A short vertical clip works best.")
    if not data or len(data) > MAX_AD_BYTES:
        raise ClipShiftError("The ad file is empty or larger than 100 MB.")
    folder().mkdir(parents=True, exist_ok=True)
    name = f"{pid}_ad_{hashlib.sha1(data).hexdigest()[:8]}{ext}"
    tmp = folder() / (name + ".part")
    tmp.write_bytes(data)
    from ..audio import probe

    try:
        info = probe(tmp)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise ClipShiftError("This video file can't be read.", "Save it as MP4 and try again.") from e
    secs = float(info.get("duration") or 0.0)
    if not info.get("has_video"):
        tmp.unlink(missing_ok=True)
        raise ClipShiftError("This file has no video track.")
    if secs <= 0.1 or secs > MAX_AD_SECONDS + 0.5:
        tmp.unlink(missing_ok=True)
        raise ClipShiftError(f"The ad video is {secs:.0f} s long — up to {MAX_AD_SECONDS:.0f} s, please.")
    if preset.get("ad", {}).get("file") and preset["ad"]["file"] != name:
        (folder() / preset["ad"]["file"]).unlink(missing_ok=True)
    tmp.rename(folder() / name)
    presets = [{**p, "ad": {**(p.get("ad") or {}), "file": name}, "rev": int(p.get("rev") or 0) + 1}
               if p["id"] == pid else p for p in data_all["presets"]]
    config.update(brand_presets=presets)
    return get(pid) or {}


def remove_ad(pid: str) -> dict:
    data_all = load()
    presets = []
    for p in data_all["presets"]:
        if p["id"] == pid:
            f = (p.get("ad") or {}).get("file")
            if f:
                (folder() / f).unlink(missing_ok=True)
                p = {**p, "ad": {**(p.get("ad") or {}), "file": None, "enabled": False},
                     "rev": int(p.get("rev") or 0) + 1}
        presets.append(p)
    config.update(brand_presets=presets)
    return get(pid) or {}


def retention_path(preset: dict | None) -> Path | None:
    """The preset's retention video, when it has one and the file is still there."""
    if not preset:
        return None
    f = (preset.get("retention") or {}).get("file")
    if not f:
        return None
    path = folder() / f
    return path if path.is_file() else None


def store_retention(pid: str, data: bytes, filename: str) -> dict:
    """Save the preset's retention video: mp4 / webm / mov, <= 100 MB, with a video track.
    It loops to the clip's length, so there is no upper length limit."""
    data_all = load()
    preset = next((p for p in data_all["presets"] if p["id"] == pid), None)
    if preset is None:
        raise ClipShiftError("This brand preset doesn't exist any more.")
    ext = Path(filename).suffix.lower()
    if ext not in RET_EXTS:
        raise ClipShiftError("Use an MP4, WebM or MOV video for the retention clip.",
                             "Gameplay, ASMR or satisfying loops work best.")
    if not data or len(data) > MAX_RET_BYTES:
        raise ClipShiftError("The retention file is empty or larger than 100 MB.")
    folder().mkdir(parents=True, exist_ok=True)
    name = f"{pid}_ret_{hashlib.sha1(data).hexdigest()[:8]}{ext}"
    tmp = folder() / (name + ".part")
    tmp.write_bytes(data)
    from ..audio import probe

    try:
        info = probe(tmp)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise ClipShiftError("This video file can't be read.", "Save it as MP4 and try again.") from e
    if not info.get("has_video"):
        tmp.unlink(missing_ok=True)
        raise ClipShiftError("This file has no video track.")
    if float(info.get("duration") or 0.0) <= 0.1:
        tmp.unlink(missing_ok=True)
        raise ClipShiftError("This video is too short to use as a retention clip.")
    if preset.get("retention", {}).get("file") and preset["retention"]["file"] != name:
        (folder() / preset["retention"]["file"]).unlink(missing_ok=True)
    tmp.rename(folder() / name)
    presets = [{**p, "retention": {**(p.get("retention") or {}), "file": name}, "rev": int(p.get("rev") or 0) + 1}
               if p["id"] == pid else p for p in data_all["presets"]]
    config.update(brand_presets=presets)
    return get(pid) or {}


def remove_retention(pid: str) -> dict:
    data_all = load()
    presets = []
    for p in data_all["presets"]:
        if p["id"] == pid:
            f = (p.get("retention") or {}).get("file")
            if f:
                (folder() / f).unlink(missing_ok=True)
                p = {**p, "retention": {**(p.get("retention") or {}), "file": None, "enabled": False},
                     "rev": int(p.get("rev") or 0) + 1}
        presets.append(p)
    config.update(brand_presets=presets)
    return get(pid) or {}


def ass_color(hex_color: str, alpha: int = 0) -> str:
    """#RRGGBB -> ASS &HAABBGGRR."""
    h = hex_color.lstrip("#")
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def fingerprint(preset: dict | None) -> str:
    return f"{preset['id']}:{preset.get('rev', 0)}" if preset else ""


def card_seconds(preset: dict | None) -> tuple[float, float]:
    """(intro, outro) seconds when the cards are on."""
    if not preset:
        return 0.0, 0.0
    i, o = preset.get("intro") or {}, preset.get("outro") or {}
    return (float(i.get("seconds") or 0) if i.get("enabled") else 0.0,
            float(o.get("seconds") or 0) if o.get("enabled") else 0.0)


def intro_text(preset: dict) -> str:
    return (preset.get("intro") or {}).get("text") or preset.get("channel") or preset.get("name") or ""


def outro_text(preset: dict) -> str:
    t = (preset.get("outro") or {}).get("text")
    if t:
        return t
    return f"@{preset['handle']}" if preset.get("handle") else (preset.get("channel") or "")


# ------------------------------------------------------------------ channel text (descriptions)
# Brand kit > Channel text: the channel's own hashtags (first one always first, never dropped)
# and the socials block at the end of every description / caption. Config "channel_text".

SOCIAL_HEADINGS = {
    "tr": "🎮 Canlı Yayınlar & Sosyal Medya:",
    "en": "🎮 Live Streams & Social Media:",
    "de": "🎮 Livestreams & Social Media:",
    "hu": "🎮 Élő adások és közösségi média:", "pl": "🎮 Transmisje na żywo i social media:",
    "ru": "🎮 Стримы и соцсети:",
    "ar": "🎮 البث المباشر ووسائل التواصل:",
    "zh": "🎮 直播与社交媒体：",
}
URL_RE = re.compile(r"https?://\S+")


def _hashtag(h) -> str:
    w = re.sub(r"[^\w]", "", str(h or "").replace("#", ""), flags=re.UNICODE)[:40]
    return f"#{w}" if w else ""


def channel_text() -> dict:
    raw = config.get("channel_text") or {}
    raw = raw if isinstance(raw, dict) else {}
    tags: list[str] = []
    for h in raw.get("hashtags") or []:
        t = _hashtag(h)
        if t and t.casefold() not in (x.casefold() for x in tags):
            tags.append(t)
    names = []
    for n in raw.get("names") or []:
        n = " ".join(str(n or "").replace("#", "").split())[:60]
        if n and n.casefold() not in (x.casefold() for x in names):
            names.append(n)
    s = raw.get("socials") if isinstance(raw.get("socials"), dict) else {}
    lines = [" ".join(str(x).split()) for x in (s.get("lines") or []) if str(x).strip()][:12]
    heads = {k: " ".join(str(v).split())[:120] for k, v in (s.get("headings") or {}).items()
             if k in SOCIAL_HEADINGS and str(v or "").strip()}
    return {"hashtags": tags[:6], "names": names[:6],
            "socials": {"enabled": s.get("enabled") is not False, "headings": heads, "lines": lines}}


def save_channel_text(data: dict) -> dict:
    data = data if isinstance(data, dict) else {}
    cur = channel_text()
    merged = {**cur, **{k: v for k, v in data.items() if k in ("hashtags", "names", "socials")}}
    if isinstance(data.get("socials"), dict):
        merged["socials"] = {**cur["socials"], **data["socials"]}
    config.update(channel_text=merged)
    return channel_text()


def channel_hashtags() -> list[str]:
    return channel_text()["hashtags"]


def channel_names() -> list[str]:
    """Channel words for YouTube tags: the names, then the hashtags without "#"."""
    ct = channel_text()
    out = list(ct["names"])
    for h in ct["hashtags"]:
        if h[1:].casefold() not in (x.casefold().replace(" ", "") for x in out):
            out.append(h[1:])
    return out


def socials_heading(lang: str | None) -> str:
    heads = channel_text()["socials"]["headings"]
    lang = lang if lang in SOCIAL_HEADINGS else "en"
    return heads.get(lang) or SOCIAL_HEADINGS[lang]


def socials_block(lang: str | None) -> str:
    """'🎮 Canlı Yayınlar & Sosyal Medya:\n🟩 Kick: https://...' ("" when off or empty)."""
    s = channel_text()["socials"]
    if not s["enabled"] or not s["lines"]:
        return ""
    return "\n".join([socials_heading(lang), *s["lines"]])


def fit_block(block: str, room: int) -> str:
    """The block within `room` characters: lines are dropped from the bottom, a link is never cut."""
    lines = [ln for ln in (block or "").split("\n") if ln.strip()]
    while lines and len("\n".join(lines)) > room:
        lines.pop()
    return "\n".join(lines) if len(lines) > 1 else ""  # a heading alone says nothing


def split_socials(text: str) -> tuple[str, str]:
    """(text before the socials block, the block) - the block is found by its heading."""
    text = text or ""
    heads = set(SOCIAL_HEADINGS.values()) | set(channel_text()["socials"]["headings"].values())
    for h in sorted(heads, key=len, reverse=True):
        i = text.rfind(h)
        if i >= 0:
            return text[:i].rstrip(), text[i:].strip()
    return text, ""


def has_socials(text: str) -> bool:
    s = channel_text()["socials"]
    links = [m.group(0) for ln in s["lines"] for m in URL_RE.finditer(ln)]
    return bool(split_socials(text)[1]) or bool(links and all(u in (text or "") for u in links))


HASHTAG_LABEL = re.compile(r"^\s*(?:hashtag'?ler|hashtags?|etiketler)\s*:?\s*$", re.I)


def split_tail_hashtags(text: str) -> tuple[str, list[str]]:
    """(text, the hashtags of its last lines): trailing lines made only of #tags, and a
    "Hashtag'ler:" label line right above them."""
    lines = (text or "").rstrip().split("\n")
    tags: list[str] = []
    while lines and lines[-1].strip() and all(w.startswith("#") for w in lines[-1].split()):
        tags = lines.pop().split() + tags
    if tags and lines and HASHTAG_LABEL.match(lines[-1]):
        lines.pop()
    return "\n".join(lines).rstrip(), tags


def _my_layout(text: str, lang: str | None, limit: int | None, short: bool) -> str | None:
    """My style (Brand kit): text, the socials block, then "Hashtag'ler:" + the hashtags.
    Shorts get no socials block unless "Socials on Shorts" is on."""
    from ..titles import style

    lay = style.layout(lang)
    if lay is None:
        return None
    body, tags = split_tail_hashtags(text)
    before, block = split_socials(body)  # a block typed by the user stays, before the hashtags
    if not block and (not short or lay["short_socials"]):
        # 1.2.63 My style template: the creator's own social block, word for word
        block = lay.get("block") or socials_block(lang)
    tail = ((f"{lay['label']}\n" if lay["label"] else "") + " ".join(tags)) if tags else ""  # 1.2.123: no label line
    if limit is not None and block:
        block = fit_block(block, max(0, limit - len(before) - len(tail) - 4))
    return "\n\n".join(x for x in (before.strip(), block, tail) if x).strip()


def with_socials(text: str, lang: str | None, limit: int | None = None, short: bool = False) -> str:
    """`text` + the socials block (once). With a limit, the block shrinks first, never the links.
    short: a Shorts upload (My style can leave the block out there)."""
    text = (text or "").rstrip()
    mine = _my_layout(text, lang, limit, short)
    if mine is not None:
        return mine
    if has_socials(text):
        return text
    block = socials_block(lang)
    if not block:
        return text
    if limit is not None:
        block = fit_block(block, max(0, limit - len(text) - 2))
        if not block:
            return text
    return f"{text}\n\n{block}".strip()
