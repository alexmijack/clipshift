"""The five kinds of a video from photos (1.2.118), what each one needs, and its words in every language.

  steps        a lesson, a recipe, hand work: "Step 1, 2, 3" on every photo
  beforeafter  building, repair, care: a divider moves over the first and the last photo, the work runs by, "after" ends it
  progress     day by day: the date of the photos (from the camera, else from the file's name)
  product      one thing shown from close by
  memory       a day, a party, a trip: soft and warm

Nobody has to choose: guess() says which one fits, from what the local model saw, else from dates and faces.
"""

from __future__ import annotations

from datetime import datetime

KINDS = ("steps", "beforeafter", "progress", "product", "memory")

# seconds a photo by itself, how photos change, seconds of that change, the slow zoom at most, warm colours
LOOKS = {
    "steps": {"per": 2.5, "style": "slide", "xfade": 0.45, "zoom": 1.03, "warm": False},
    "beforeafter": {"per": 1.2, "style": "crossfade", "xfade": 0.35, "zoom": 1.05, "warm": False},
    "progress": {"per": 2.0, "style": "crossfade", "xfade": 0.5, "zoom": 1.05, "warm": False},
    "product": {"per": 2.4, "style": "zoom", "xfade": 0.6, "zoom": 1.12, "warm": False},
    "memory": {"per": 2.0, "style": "crossfade", "xfade": 0.9, "zoom": 1.06, "warm": True},
}

STEP = {"en": "Step {n}", "tr": "Adım {n}", "es": "Paso {n}", "pt": "Passo {n}", "de": "Schritt {n}", "fr": "Étape {n}", "hu": "{n}. lépés",
        "pl": "Krok {n}", "ru": "Шаг {n}", "ar": "الخطوة {n}", "zh": "第{n}步", "ja": "ステップ{n}"}
# before, the work in between, after
SIDES = {"en": ("Before", "The work", "After"), "tr": ("Önce", "Süreç", "Sonra"), "es": ("Antes", "El trabajo", "Después"),
         "pt": ("Antes", "O trabalho", "Depois"), "de": ("Vorher", "Die Arbeit", "Nachher"), "fr": ("Avant", "Le travail", "Après"),
         "hu": ("Előtte", "Munka közben", "Utána"), "pl": ("Przed", "W trakcie", "Po"), "ru": ("До", "Процесс", "После"),
         "ar": ("قبل", "أثناء العمل", "بعد"), "zh": ("之前", "过程", "之后"), "ja": ("ビフォー", "作業中", "アフター")}
DAY = {"en": "{m} {d}", "tr": "{d} {m}", "es": "{d} de {m}", "pt": "{d} de {m}", "de": "{d}. {m}", "fr": "{d} {m}", "hu": "{m} {d}.",
       "pl": "{d} {m}", "ru": "{d} {m}", "ar": "{d} {m}", "zh": "{n}月{d}日", "ja": "{n}月{d}日"}


def guess(data: dict) -> str:
    """The kind that fits these photos best."""
    from . import slideshow as S

    live = S.active(data)
    seen = data.get("guess") or {}
    if seen.get("kind") in KINDS and live:
        was = set(seen.get("photos") or [])  # a few photos more or less: still the same thing
        ids = {p["id"] for p in live}
        if len(was & ids) >= 0.6 * len(ids):
            return seen["kind"]
    if len(live) < 2:
        return "memory"
    faces = sum(1 for p in live if any(b[4] == "face" for b in (p.get("look") or {}).get("raw") or []))
    if faces >= 0.4 * len(live):
        return "memory"
    days = _days(live)
    if len(days) >= 0.6 * len(live):
        span = (max(days) - min(days)).days
        if span >= 4 and len({d.date() for d in days}) >= 3:
            return "beforeafter" if len(live) >= 4 else "progress"
    return "memory"


def _days(live: list[dict]) -> list[datetime]:
    out = []
    for p in live:
        if p.get("date_source") in ("exif", "name") and p.get("taken_at"):
            try:
                out.append(datetime.fromisoformat(p["taken_at"]))
            except ValueError:
                continue
    return out


def day_of(p: dict, lang: str, year: bool) -> str:
    """"12 September" ("" = nobody knows when it was taken: a file's own date is often the day it was copied)."""
    from . import slidewords as W

    days = _days([p])
    if not days or days[0].year < 1950:
        return ""
    if year:
        return W.day_text(days[0], lang)
    return DAY.get(lang, DAY["en"]).format(d=days[0].day, n=days[0].month, m=W._months(lang, True)[days[0].month - 1])


def tags(data: dict, kind: str, lang: str) -> list[str]:
    """The big word on every photo in order ("" = none): Step 3 | The work / After | 12 September."""
    from . import slideshow as S

    live = S.active(data)
    n = len(live)
    if kind == "steps" and n > 1:
        return [STEP.get(lang, STEP["en"]).format(n=k + 1) for k in range(n)]
    if kind == "beforeafter" and n > 1:
        a, b = S.pair_of(data)
        before, work, after = SIDES.get(lang) or SIDES["en"]
        return [before if k == a else after if k == b else work for k in range(n)]
    if kind == "progress":
        years = {d.year for d in _days(live)}
        return [day_of(p, lang, len(years) > 1) for p in live]
    return [""] * n
