"""The small business behind the videos from photos (1.2.118): name, logo, phone, Instagram, city. Typed in once, then in
every video: the logo small in a corner, and a closing card (logo, name, "For information: 05xx ..."). Both can be turned
off. Kept in the settings (config "slideshow_business") and <settings>/slideshow/logo_<digest>.png, only on this computer.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path

from . import config
from .errors import ClipShiftError
from .project import replace_retry

KEY = "slideshow_business"
EMPTY = {"name": "", "phone": "", "instagram": "", "city": "", "logo": None, "mark": True, "card": True}
LOGO_SIDE = 800
_saving = threading.Lock()  # a field and the logo saved at the same moment: both stay

# the line over the phone number: a lesson | anything else
ASK = {"en": ("For information and sign-up", "For information"), "tr": ("Bilgi ve kayıt için", "Bilgi için"),
       "es": ("Información e inscripciones", "Más información"), "pt": ("Informações e inscrições", "Mais informações"),
       "de": ("Infos und Anmeldung", "Infos und Kontakt"), "fr": ("Renseignements et inscriptions", "Renseignements"),
       "hu": ("Információ és jelentkezés", "Információ"), "pl": ("Informacje i zapisy", "Informacje"),
       "ru": ("Информация и запись", "Подробности"), "ar": ("للاستعلام والتسجيل", "للاستعلام"),
       "zh": ("咨询与报名", "咨询电话"), "ja": ("お問い合わせ・お申し込み", "お問い合わせ")}
# the sentence in the description: with a phone number | without one
WRITE = {"en": ("For information, send a message or call: {phone}", "For information, send a message."),
         "tr": ("Bilgi için mesaj atın veya arayın: {phone}", "Bilgi için mesaj atın."),
         "es": ("Para más información, escríbenos o llama: {phone}", "Para más información, escríbenos."),
         "pt": ("Para mais informações, envie mensagem ou ligue: {phone}", "Para mais informações, envie mensagem."),
         "de": ("Für Infos gerne schreiben oder anrufen: {phone}", "Für Infos gerne schreiben."),
         "fr": ("Pour tout renseignement, écrivez-nous ou appelez : {phone}", "Pour tout renseignement, écrivez-nous."),
         "hu": ("Információért írjon üzenetet vagy hívjon: {phone}", "Információért írjon üzenetet."),
         "pl": ("Więcej informacji: wiadomość lub telefon {phone}", "Więcej informacji w wiadomości."),
         "ru": ("Подробности в сообщениях или по телефону: {phone}", "Подробности в сообщениях."),
         "ar": ("للاستعلام راسلونا أو اتصلوا: {phone}", "للاستعلام راسلونا."),
         "zh": ("咨询请私信或致电：{phone}", "咨询请私信。"),
         "ja": ("お問い合わせはDMまたはお電話で：{phone}", "お問い合わせはDMでどうぞ。")}


def folder() -> Path:
    return config.config_dir() / "slideshow"


def load() -> dict:
    raw = config.get(KEY)
    out = {**EMPTY, **{k: v for k, v in (raw if isinstance(raw, dict) else {}).items() if k in EMPTY}}
    if out["logo"] and not logo_file(out):
        out["logo"] = None
    return out


def logo_file(biz: dict) -> Path | None:
    name = str(biz.get("logo") or "")
    if not re.fullmatch(r"[0-9a-f]{6,40}", name):
        return None
    p = folder() / f"logo_{name}.png"
    return p if p.is_file() else None


def _one_line(v, limit: int) -> str:
    return " ".join(re.sub(r"[\x00-\x1f\x7f{}\\<>]", " ", str(v or "")).split())[:limit]


def save(body: dict) -> dict:
    """The fields that are in `body`; the others stay."""
    with _saving:
        biz = load()
        if "name" in body:
            biz["name"] = _one_line(body["name"], 40)
        if "city" in body:
            biz["city"] = _one_line(body["city"], 30)
        if "phone" in body:
            biz["phone"] = " ".join(re.sub(r"[^\d+()\- ]", "", str(body["phone"] or "")).split())[:24]
        if "instagram" in body:  # "@name", "instagram.com/name?igsh=..." -> name
            v = re.sub(r"^(https?://)?(www\.)?instagram\.com/", "", str(body["instagram"] or "").strip(), flags=re.I)
            biz["instagram"] = re.sub(r"[^A-Za-z0-9._]", "", re.split(r"[/?#]", v.lstrip("@"))[0])[:30]
        for k in ("mark", "card"):
            if k in body:
                biz[k] = bool(body[k])
        if "logo" in body and body["logo"] is None:
            biz["logo"] = None
        config.update(**{KEY: biz})
        return biz


def set_logo(part: Path) -> dict:
    """The picture becomes the logo: empty edges off, at most LOGO_SIDE, see-through parts stay see-through."""
    import numpy as np
    from PIL import Image, ImageOps

    from . import slideshow as S

    S._heif()
    Image.MAX_IMAGE_PIXELS = S.MAX_PIXELS
    try:
        with Image.open(part) as im:
            img = ImageOps.exif_transpose(im).convert("RGBA")
    except Exception:  # noqa: BLE001
        raise ClipShiftError("This picture can't be opened.", "Use a JPG or PNG picture.", code="logo_bad") from None
    img.thumbnail((LOGO_SIDE * 2, LOGO_SIDE * 2), Image.Resampling.LANCZOS)
    ys, xs = np.where(np.asarray(img)[:, :, 3] > 8)
    if not len(ys):
        raise ClipShiftError("This picture is empty.", "Use a JPG or PNG picture.", code="logo_bad")
    img = img.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
    img.thumbnail((LOGO_SIDE, LOGO_SIDE), Image.Resampling.LANCZOS)
    digest = hashlib.sha1(img.tobytes() + str(img.size).encode()).hexdigest()[:12]
    folder().mkdir(parents=True, exist_ok=True)
    dest = folder() / f"logo_{digest}.png"
    tmp = dest.with_suffix(".part.png")
    img.save(tmp)
    replace_retry(tmp, dest)
    with _saving:
        biz = load()
        biz["logo"] = digest
        config.update(**{KEY: biz})
        return biz


def known(biz: dict | None = None) -> bool:
    """Something to show on the card?"""
    biz = biz or load()
    return bool(biz["name"] or biz["phone"] or biz["logo"])


def card_on() -> bool:
    biz = load()
    return bool(biz["card"]) and known(biz)


def mark_on() -> bool:
    biz = load()
    return bool(biz["mark"] and biz["logo"])


def digest(kind: str, lang: str) -> str:
    """Changes whenever the card or the logo in the corner looks different."""
    biz = load()
    ask = (ASK.get(lang) or ASK["en"])[0 if kind == "steps" else 1]
    return hashlib.sha1(json.dumps([3, biz, ask], sort_keys=True).encode()).hexdigest()[:12]


def line(lang: str) -> str:
    """The sentence for the description ("" = no phone and no name known)."""
    biz = load()
    if not (biz["phone"] or biz["name"] or biz["instagram"]):
        return ""
    call, only = WRITE.get(lang) or WRITE["en"]
    out = call.format(phone=biz["phone"]) if biz["phone"] else only
    who = " · ".join(x for x in (biz["name"], biz["city"], f"@{biz['instagram']}" if biz["instagram"] else "") if x)
    return f"{out}\n{who}" if who else out


# ===================================================================== how it looks in the video


def _rounded(img, radius: int):
    from PIL import Image, ImageDraw

    big = Image.new("L", (img.width * 4, img.height * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, big.width - 1, big.height - 1), radius * 4, fill=255)
    out = img.copy()
    out.putalpha(big.resize(img.size, Image.Resampling.LANCZOS))
    return out


def _logo(max_w: int, max_h: int):
    """(the logo in this size, is it see-through, is it dark). A photo of a logo gets round corners."""
    import numpy as np
    from PIL import Image

    path = logo_file(load())
    if not path:
        return None
    with Image.open(path) as im:
        img = im.convert("RGBA")
    s = min(max_w / img.width, max_h / img.height)
    img = img.resize((max(1, round(img.width * s)), max(1, round(img.height * s))), Image.Resampling.LANCZOS)
    a = np.asarray(img)
    clear = float((a[:, :, 3] < 128).mean()) > 0.04
    solid = a[a[:, :, 3] > 128]
    dark = bool(len(solid)) and float((solid[:, :3] @ np.array([0.299, 0.587, 0.114])).mean()) < 105
    return (img if clear else _rounded(img, max(6, min(img.size) // 8))), clear, dark


def paste_logo(base, cx: float, cy: float, max_w: int, max_h: int, *, left: bool = False) -> None:
    """The logo onto an RGBA picture around (cx, cy), or with its top left corner there, with a soft glow behind it."""
    import numpy as np
    from PIL import Image, ImageFilter

    got = _logo(max_w, max_h)
    if got is None:
        return
    img, clear, dark = got
    x, y = (round(cx), round(cy)) if left else (round(cx - img.width / 2), round(cy - img.height / 2))
    glow = Image.new("RGBA", base.size, (255, 255, 255, 0) if clear and dark else (0, 0, 0, 0))
    glow.paste((255, 255, 255, 255) if clear and dark else (0, 0, 0, 255), (x, y), img.getchannel("A"))
    glow = glow.filter(ImageFilter.GaussianBlur(max(4, min(max_w, max_h) / 14)))
    a = np.asarray(glow).copy()
    a[:, :, 3] = np.clip(a[:, :, 3].astype(np.float32) * (1.7 if clear and dark else 0.7), 0, 235).astype(np.uint8)
    base.alpha_composite(Image.fromarray(a))
    base.alpha_composite(img, (x, y))


def card_lines(kind: str, lang: str, w: int, h: int) -> tuple[list[dict], tuple[float, float, int, int] | None]:
    """The texts of the closing card with their places, and where the logo goes."""
    biz = load()
    tall = h > w
    cx = w / 2
    ask = (ASK.get(lang) or ASK["en"])[0 if kind == "steps" else 1]
    blocks = []  # (what, height)
    if biz["logo"]:
        blocks.append(("logo", 360 if tall else 300))
    if biz["name"]:
        blocks.append(("name", 170 if tall else 130))
    if biz["phone"]:
        blocks += [("ask", 90 if tall else 80), ("phone", 190 if tall else 160)]
    foot = "   ·   ".join(x for x in (f"@{biz['instagram']}" if biz["instagram"] else "", biz["city"]) if x)
    if foot:
        blocks.append(("foot", 90 if tall else 80))
    gap = 44 if tall else 26
    total = sum(b[1] for b in blocks) + gap * max(0, len(blocks) - 1)
    y = (820 if tall else 520) - total / 2  # the middle of what the apps leave free
    texts, logo = [], None
    for what, height in blocks:
        mid = y + height / 2
        if what == "logo":
            logo = (cx, mid, 520 if tall else 520, height)
        else:
            texts.append({"what": what, "text": {"name": biz["name"], "ask": ask, "phone": biz["phone"], "foot": foot}[what],
                          "x": cx, "y": mid})
        y += height + gap
    return texts, logo
