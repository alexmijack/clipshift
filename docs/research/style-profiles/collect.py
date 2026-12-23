"""1.2.104: measure how much-watched gaming Shorts are titled in each of ClipShift' 12 languages.

    .venv/Scripts/python docs/research/style-profiles/collect.py [--langs tr,en] [--raw <folder>]

Free and public only: yt-dlp reads YouTube's public search and channel pages (no account, no API key).
For each language:
  1. a few LoL / FPS Shorts searches written in that language (QUERIES);
  2. the channels behind the most-viewed results whose titles are really in that language (lang_ok);
  3. each channel's Shorts tab (up to SHORTS_PER_CHANNEL titles, with views) + a few descriptions;
  4. titles.profiles.measure() on all of them (the same code measures the creator's own channel).
Writes backend/sharkyclips/titles/style_profiles.json: numbers, patterns and the channel names as
sources. Raw titles go only to --raw (never into the repo).
Runs about 1-2 minutes per language (network only, no GPU); a hard stop of 25 minutes for all.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from sharkyclips.titles import profiles  # noqa: E402

QUERIES = {
    "en": ["league of legends shorts", "valorant shorts clutch", "cs2 shorts", "apex legends shorts"],
    "tr": ["lol türkçe shorts", "valorant türkçe shorts", "cs2 türkçe shorts", "pubg türkçe shorts"],
    "es": ["league of legends español shorts", "valorant español shorts", "cs2 español shorts", "lol en español momentos"],
    "pt": ["lol brasil shorts", "valorant br shorts", "cs2 br shorts", "league of legends br jogada",
           "warzone br shorts", "free fire shorts br", "cs2 clipes br"],
    "de": ["league of legends deutsch shorts", "valorant deutsch shorts", "cs2 deutsch shorts", "lol deutsch clip",
           "warzone deutsch shorts", "valorant clips deutsch", "cs2 clips deutsch", "fortnite deutsch shorts"],
    "fr": ["league of legends fr shorts", "valorant fr shorts", "cs2 fr shorts", "lol français clip"],
    "hu": ["lol magyar shorts", "valorant magyar shorts", "cs2 magyar shorts", "league of legends magyarul"],
    "ru": ["лига легенд шортс", "валорант шортс", "кс2 шортс", "лол моменты шортс"],
    "ar": ["لول عربي شورت", "فالورانت عربي شورت", "ببجي شورت", "كاونتر سترايك عربي"],
    "zh": ["英雄联盟 精彩 shorts", "无畏契约 shorts", "cs2 精彩操作", "英雄联盟 五杀"],
    "ja": ["LoL 日本 shorts", "ヴァロラント shorts", "apex 切り抜き shorts", "リーグオブレジェンド 切り抜き"],
    "pl": ["league of legends po polsku shorts", "valorant polska shorts", "cs2 polska shorts", "lol polska akcja"],
}
SEARCH_N = 40
CHANNELS = 6
SHORTS_PER_CHANNEL = 40
DESCRIPTIONS = 10
HARD_STOP_S = 25 * 60
SCRIPT = {"ru": re.compile(r"[Ѐ-ӿ]"), "ar": re.compile(r"[؀-ۿ]"),
          "zh": re.compile(r"[一-鿿]"), "ja": re.compile(r"[぀-ヿ]")}
T0 = time.time()


def ytdlp(*args: str, timeout: int = 90) -> list[str]:
    if time.time() - T0 > HARD_STOP_S:
        raise SystemExit("hard stop: 25 minutes")
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--ignore-errors", *args]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    except subprocess.TimeoutExpired:
        return []
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def lang_ok(title: str, lang: str) -> bool:
    """Is this title written in `lang`? Scripts for ru / ar / zh / ja (ja: kana, zh: Han without kana),
    word frequencies (wordfreq) for the Latin languages."""
    if lang in SCRIPT:
        if lang == "zh":
            return bool(SCRIPT["zh"].search(title)) and not SCRIPT["ja"].search(title)
        return bool(SCRIPT[lang].search(title))
    from wordfreq import zipf_frequency

    words = [w.lower() for w in re.findall(r"[^\W\d_]{3,}", title)]
    if not words:
        return False
    if lang == "en":
        return sum(zipf_frequency(w, "en") >= 3.0 for w in words) >= max(1, len(words) // 2)
    native = sum(1 for w in words if zipf_frequency(w, lang) >= 2.5 and zipf_frequency(w, lang) > zipf_frequency(w, "en") + 0.3)
    return native >= 1 and native / len(words) >= 0.25


def collect(lang: str, raw: Path | None) -> dict:
    found: dict[str, dict] = {}
    for q in QUERIES[lang]:
        for ln in ytdlp("--flat-playlist", "--print", "%(channel_url)s\t%(channel)s\t%(view_count)s\t%(title)s",
                        f"ytsearch{SEARCH_N}:{q}"):
            parts = ln.split("\t")
            if len(parts) < 4 or not parts[0].startswith("http"):
                continue
            url, name, views, title = parts[0], parts[1], parts[2], "\t".join(parts[3:])
            v = int(views) if views.isdigit() else 0
            c = found.setdefault(url, {"name": name, "views": 0, "hits": 0, "native": 0})
            c["views"] += v
            c["hits"] += 1
            c["native"] += lang_ok(title, lang)
    ranked = sorted((c | {"url": u} for u, c in found.items() if c["native"] >= max(1, c["hits"] // 2)),
                    key=lambda c: -c["views"])
    titles, descs, sources, ids = [], [], [], []
    for c in ranked:
        if len(sources) >= CHANNELS:
            break
        rows = ytdlp("--flat-playlist", "--playlist-end", str(SHORTS_PER_CHANNEL), "--print",
                     "%(id)s\t%(view_count)s\t%(title)s", c["url"].rstrip("/") + "/shorts")
        mine = []
        for ln in rows:
            p = ln.split("\t")
            if len(p) >= 3 and lang_ok(p[2], lang):
                mine.append((p[0], int(p[1]) if p[1].isdigit() else 0, "\t".join(p[2:])))
        if len(mine) < max(8, len(rows) // 2):
            continue  # not a Shorts channel of this language
        titles += [t for _i, _v, t in mine]
        ids += [i for i, _v, _t in sorted(mine, key=lambda x: -x[1])[:2]]
        sources.append({"channel": c["name"], "url": c["url"], "shorts_read": len(mine),
                        "search_views": c["views"]})
    for vid in ids[:DESCRIPTIONS]:
        out = ytdlp("--skip-download", "--print", "%(description)s", f"https://www.youtube.com/shorts/{vid}", timeout=60)
        if out:
            descs.append("\n".join(out))
    if raw:
        raw.mkdir(parents=True, exist_ok=True)
        (raw / f"{lang}.json").write_text(json.dumps({"titles": titles, "descriptions": descs}, ensure_ascii=False,
                                                     indent=1), encoding="utf-8")
    m = profiles.measure(titles, descs, lang)
    return {"titles": m, "sources": sources, "patterns": patterns(titles, lang)}


def patterns(titles: list[str], lang: str) -> list[str]:
    """Structure habits in plain words (never a title itself)."""
    n = len(titles) or 1
    out = []
    cores = [profiles.core(t) for t in titles]
    first_cap = sum(1 for t in cores if t and t.split()[0].isupper() and len(t.split()[0]) > 2) / n
    name_first = Counter(t.split()[0].lower() for t in cores if t)
    if first_cap > 0.3:
        out.append("often opens with the champion / hero / gun name or a short shout")
    if sum("|" in t for t in titles) / n > 0.15:
        out.append('"moment | game" with a pipe')
    if sum(bool(re.search(r"\d", t)) for t in cores) / n > 0.25:
        out.append("numbers that are really in the clip (1v5, 4K, 200 IQ)")
    if sum(t.rstrip("!").endswith(("?", "？", "؟")) for t in cores) / n > 0.15:
        out.append("some are short questions")
    if sum(len(t) <= 25 for t in cores) / n > 0.3:
        out.append("many are only a few words")
    if sum(bool(re.search(r"[\"“”«»「」]", t)) for t in titles) / n > 0.1:
        out.append("a quote of what was said")
    del name_first
    return out


# ------------------------------------------------------------------ 1.2.122 (phase 13): what works for LoL clips
# Only LoL player / clip channels (never the official brand channels), each channel's Shorts of the last 6 months
# (its newest 40 when the dates can't be read), success = views / the channel's own median (so a big channel does
# not decide everything): the top 25% and the bottom 25% of every channel are compared feature by feature.

LOL_QUERIES = {
    "tr": ["lol türkçe shorts", "league of legends türkçe shorts", "lol komik anlar shorts", "lol pentakill türkçe",
           "lol tr shorts outplay", "lol türkiye yayın anları", "lol türkçe komik shorts", "lol tr yayıncı shorts",
           "lol türkçe jungle shorts", "lol türkçe mid shorts", "lol tr pentakill shorts", "lol türkçe kombo"],
    "en": ["league of legends shorts", "lol shorts funny", "league of legends outplay shorts", "lol pentakill shorts",
           "league of legends clips shorts", "lol stream highlights shorts", "league of legends funny moments shorts",
           "lol jungle shorts", "lol challenger shorts", "league of legends 1v5 shorts"],
}
OFFICIAL = re.compile(r"league\s*of\s*legends|riot|valorant|apex\s*legends|lol\s*esports|wild\s*rift|teamfight\s*tactics|"
                      r"\blck\b|\blec\b|\blcs\b|\blpl\b|\bworlds\b|arcane|playstation|xbox", re.I)
LOL_CHANNELS = 8
LOL_SCAN = 60          # newest Shorts looked at per channel (the 6-month window is cut from them)
LOL_FALLBACK = 40      # newest N when no date can be read
SIX_MONTHS_DAYS = 183
LOL_WORDS = {"lol", "league", "baron", "drake", "dragon", "penta", "pentakill", "quadra", "triple", "double", "ace",
             "outplay", "jungle", "jungler", "mid", "top", "adc", "support", "supp", "gank", "solo", "elo", "ranked",
             "challenger", "grandmaster", "master", "diamond", "flash", "ult", "ulti", "nexus", "tower", "kule",
             "kill", "ezreal", "yasuo", "teemo"}
EVENT_WORDS = {"penta", "pentakill", "quadra", "quadrakill", "triple", "double", "ace", "baron", "steal", "outplay",
               "1v1", "1v2", "1v3", "1v4", "1v5", "shutdown", "flash", "dragon", "drake", "nexus", "çaldım", "çaldık"}
FIRST_PERSON = {
    "en": re.compile(r"(?<![\w'])(i|i'm|im|i've|my|me|mine)(?![\w'])", re.I),
    "tr": re.compile(r"(?<!\w)(ben|beni|bana|benim)(?!\w)|\w(?:d|t)(?:ı|i|u|ü)m(?!\w)|\w(?:ı|i|u|ü)yorum(?!\w)|"
                     r"\w(?:d|t)(?:ı|i|u|ü)k(?!\w)", re.I),
}


def _champions() -> set[str]:
    d = json.loads((ROOT / "backend/sharkyclips/titles/game_banks/lol.json").read_text(encoding="utf-8"))
    out = set()
    for v in (d.get("terms") or {}).get("champions") or []:
        out.add(str(v).lower())
        out.update(w.lower() for w in re.findall(r"[^\W\d_]{3,}", str(v)))
    return out


def _lol_share(titles: list[str], champs: set[str]) -> float:
    if not titles:
        return 0.0
    words = champs | LOL_WORDS
    return sum(1 for t in titles if {w.lower() for w in re.findall(r"[^\W\d_]{2,}|\d+v\d+", t)} & words) / len(titles)


def lol_lang_ok(title: str, lang: str, champs: set[str]) -> bool:
    """lang_ok without the champion / game words (a title full of names is not 'another language')."""
    words = [w for w in re.findall(r"[^\W\d_]{3,}", title) if w.lower() not in champs and w.lower() not in LOL_WORDS]
    return lang_ok(" ".join(words), lang) if words else lang == "en"


def _video(vid: str) -> tuple[int, str] | None:
    out = ytdlp("--skip-download", "--print", "%(view_count)s\t%(upload_date)s", f"https://www.youtube.com/shorts/{vid}",
                timeout=60)
    if not out:
        return None
    p = out[-1].split("\t")
    if len(p) < 2 or not p[0].isdigit():
        return None
    return int(p[0]), p[1] if re.fullmatch(r"\d{8}", p[1] or "") else ""


def title_features(title: str, lang: str, champs: set[str]) -> dict:
    c = profiles.core(title)
    words = re.findall(r"[^\W_]+(?:'[^\W_]+)?", c)
    low = [w.lower() for w in words]
    first = low[0] if low else ""
    first3 = set(low[:3])
    kind = ("champion" if first in champs else "event" if first in EVENT_WORDS else
            "number" if re.fullmatch(r"\d.*", first or "x") else "other")
    return {"len": len(c), "upper": profiles.caps_kind(title) == "upper", "emphasis": profiles.caps_kind(title) == "emphasis",
            "emoji": len(profiles.emojis(title)), "any_emoji": bool(profiles.emojis(title)),
            "question": c.rstrip("!").endswith(("?", "？")), "bang": c.endswith(("!", "！")),
            "double_mark": bool(re.search(r"[!！]{2,}|\?!|!\?", title)),
            "first_person": bool(FIRST_PERSON.get(lang, FIRST_PERSON["en"]).search(c)),
            "champion": bool(set(low) & champs), "champion_first3": bool(first3 & champs),
            "event_first3": bool(first3 & EVENT_WORDS), "first_kind": kind,
            "hashtag": bool(profiles.HASHTAG.search(title)), "quote": bool(re.search(r"[\"“”«»]", title)),
            "number": bool(re.search(r"\d", c)), "short30": len(c) <= 30, "in20_40": 20 <= len(c) <= 40}


def _summ(rows: list[dict]) -> dict:
    n = len(rows) or 1
    out: dict = {"n": len(rows)}
    lens = sorted(r["len"] for r in rows)
    out["len_median"] = lens[len(lens) // 2] if lens else 0
    out["emoji_mean"] = round(sum(r["emoji"] for r in rows) / n, 2)
    for k in ("upper", "emphasis", "any_emoji", "question", "bang", "double_mark", "first_person", "champion",
              "champion_first3", "event_first3", "hashtag", "quote", "number", "short30", "in20_40"):
        out[k] = round(sum(1 for r in rows if r[k]) / n, 3)
    for k in ("champion", "event", "number", "other"):
        out[f"first_{k}"] = round(sum(1 for r in rows if r["first_kind"] == k) / n, 3)
    return out


def collect_lol(lang: str, raw: Path | None) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta

    champs = _champions()
    found: dict[str, dict] = {}
    official: set[str] = set()
    for q in LOL_QUERIES[lang]:
        for ln in ytdlp("--flat-playlist", "--print", "%(channel_url)s\t%(channel)s\t%(view_count)s\t%(title)s",
                        f"ytsearch{SEARCH_N}:{q}"):
            parts = ln.split("\t")
            if len(parts) < 4 or not parts[0].startswith("http"):
                continue
            url, name, views, title = parts[0], parts[1], parts[2], "\t".join(parts[3:])
            if OFFICIAL.search(name or ""):
                official.add(url)
                continue  # the brand's own channels are not creators
            c = found.setdefault(url, {"name": name, "views": 0, "hits": 0, "native": 0})
            c["views"] += int(views) if views.isdigit() else 0
            c["hits"] += 1
            c["native"] += lol_lang_ok(title, lang, champs)
    ranked = sorted((c | {"url": u} for u, c in found.items() if c["native"] >= max(1, c["hits"] // 2)),
                    key=lambda c: (-c["hits"], -c["views"]))
    cutoff = (datetime.now() - timedelta(days=SIX_MONTHS_DAYS)).strftime("%Y%m%d")
    rows_all: list[dict] = []
    sources, skipped = [], {"official": len(official), "not_lol": 0, "language": 0, "too_few": 0}
    raw_rows = []
    for c in ranked:
        if len(sources) >= LOL_CHANNELS:
            break
        flat = ytdlp("--flat-playlist", "--playlist-end", str(LOL_SCAN), "--print", "%(id)s\t%(title)s",
                     c["url"].rstrip("/") + "/shorts")
        items = [(p[0], "\t".join(p[1:])) for p in (ln.split("\t") for ln in flat) if len(p) >= 2]
        if len([1 for _i, t in items if lol_lang_ok(t, lang, champs)]) < max(8, len(items) // 2):
            skipped["language"] += 1
            continue
        if _lol_share([t for _i, t in items], champs) < 0.25 and c["hits"] < 3:
            skipped["not_lol"] += 1
            continue  # not a LoL channel (variety / other games)
        with ThreadPoolExecutor(max_workers=4) as ex:
            info = list(ex.map(lambda it: _video(it[0]), items))
        skipped["unread"] = skipped.get("unread", 0) + sum(1 for x in info if x is None)
        vids = [(i, t, inf[0], inf[1]) for (i, t), inf in zip(items, info) if inf and lol_lang_ok(t, lang, champs)]
        dated = [v for v in vids if v[3]]
        if len(dated) >= len(vids) * 0.8 and dated:
            window = [v for v in dated if v[3] >= cutoff]
            how = "6 months"
        else:
            window, how = vids[:LOL_FALLBACK], "newest 40"
        if len(window) < 8:
            skipped["too_few"] += 1
            continue
        views = sorted(v[2] for v in window)
        med = max(1, views[len(views) // 2])
        ranked_w = sorted(window, key=lambda v: v[2] / med)
        q = max(1, len(ranked_w) // 4)
        for pos, (_vid, title, vc, _d) in enumerate(ranked_w):
            f = title_features(title, lang, champs)
            f["group"] = "bottom" if pos < q else "top" if pos >= len(ranked_w) - q else "mid"
            f["ratio"] = round(vc / med, 3)
            rows_all.append(f)
            raw_rows.append({"channel": c["name"], "title": title, "views": vc, "ratio": f["ratio"], "group": f["group"]})
        sources.append({"channel": c["name"], "url": c["url"], "shorts_used": len(window), "window": how})
        print(f"  {lang}: {c['name']}: {len(window)} Shorts ({how})", flush=True)
    if raw:
        raw.mkdir(parents=True, exist_ok=True)
        (raw / f"lol-{lang}.json").write_text(json.dumps(raw_rows, ensure_ascii=False, indent=1), encoding="utf-8")
    top = [r for r in rows_all if r["group"] == "top"]
    bottom = [r for r in rows_all if r["group"] == "bottom"]
    m = profiles.measure([r["title"] for r in raw_rows], None, lang)
    return {"collected": date.today().isoformat(), "titles": m, "sources": sources, "skipped": skipped,
            "top": _summ(top), "bottom": _summ(bottom), "all": _summ(rows_all),
            "note": "success = views / the channel's own median; top / bottom = each channel's best / worst 25%"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", default=",".join(profiles.LANGS))
    ap.add_argument("--raw", help="folder for the raw titles (outside the repo)")
    ap.add_argument("--out", default=str(profiles.DATA))
    ap.add_argument("--lol", action="store_true", help="1.2.122: LoL creator channels only, success vs channel median")
    a = ap.parse_args()
    out_path = Path(a.out)
    data = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    data.setdefault("profiles", {})
    if a.lol:
        for lang in a.langs.split(","):
            t = time.time()
            res = collect_lol(lang, Path(a.raw) if a.raw else None)
            data["profiles"].setdefault(lang, {})["lol"] = res
            print(f"{lang}: {res['all']['n']} LoL Shorts from {len(res['sources'])} channels in {time.time() - t:.0f} s",
                  flush=True)
            print(json.dumps({"top": res["top"], "bottom": res["bottom"]}, ensure_ascii=False), flush=True)
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        return
    for lang in a.langs.split(","):
        t = time.time()
        prof = collect(lang, Path(a.raw) if a.raw else None)
        old = data["profiles"].get(lang) or {}
        if old.get("platforms"):
            prof["platforms"] = old["platforms"]
        data["profiles"][lang] = prof
        print(f"{lang}: {prof['titles'].get('n', 0)} titles from {len(prof['sources'])} channels in {time.time() - t:.0f} s",
              flush=True)
    data["collected"] = date.today().isoformat()
    data["method"] = ("yt-dlp on public YouTube search + channel Shorts pages (no account, no API key); per language "
                      "4 LoL / FPS Shorts searches in that language, the most-viewed channels whose titles are in "
                      "that language, their latest Shorts + descriptions of their top Shorts; measured with "
                      "titles.profiles.measure(). TikTok / Instagram rules: the platforms' help pages "
                      "(see 'platforms_sources'). Numbers only: no creator's titles are stored.")
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
