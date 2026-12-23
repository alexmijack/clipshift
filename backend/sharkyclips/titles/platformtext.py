"""1.2.104: every platform gets its own text, within its own rules (titles.profiles.platform):

  YouTube title        30-55 characters for most languages (the measured profile narrows it), <= 100 always
  YouTube description  short first-person text + 2-4 hashtags of THIS clip (game, moment) + #Shorts + the
                       channel tag; never more than 15
  TikTok caption       the first line is the hook (the first ~80 characters show), ~100-150 characters in all,
                       3-5 specific hashtags; never #fyp / #foryou / #viral
  Instagram Reels      like TikTok, 3-5 hashtags (Instagram allows 5 since Dec 2025)

Typed texts stay as typed (multipost.drafts only formats generated ones); the swear filter and the AI-voice
note are added by the caption builders as before.
"""

from __future__ import annotations

import re

from . import profiles

SHORTS = re.compile(r"^#?(?:youtube)?shorts?$", re.I)


def _clean(tags) -> list[str]:
    out: list[str] = []
    for t in tags or ():
        w = str(t).strip().lstrip("#").replace(" ", "")
        if w and w.casefold() not in {o.casefold() for o in out}:
            out.append(w)
    return out


def _banned(tag: str, rules: dict) -> bool:
    return tag.casefold() in {b.casefold() for b in rules.get("banned") or []}


def youtube_hashtags(tags, lang: str | None, channel=()) -> list[str]:
    """Channel tag(s) first, then 2-4 hashtags of the clip, then Shorts; never more than 15 (no '#')."""
    rules = profiles.platform("youtube_description", lang)
    chan = _clean(channel)
    spam = profiles.PLATFORM_DEFAULTS["tiktok"]["banned"]
    content = [t for t in _clean(tags) if t.casefold() not in {c.casefold() for c in chan}
               and not SHORTS.match(t) and t.casefold() not in spam]
    out = chan + content[: rules["hashtags_max"]] + (["Shorts"] if rules.get("shorts_tag") else [])
    return out[: rules["hashtags_hard_max"]]


def social_hashtags(tags, platform: str, lang: str | None) -> list[str]:
    """3-5 specific hashtags for TikTok / Reels (the channel tag counts; spam tags and #Shorts never)."""
    rules = profiles.platform(platform, lang)
    keep = [t for t in _clean(tags) if not SHORTS.match(t) and not _banned(t, rules)]
    return keep[: rules["hashtags_max"]]


def _cut(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= n:
        return text
    cut = text[: n - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut + "…"


def social_body(title: str, line: str, tags_len: int, platform: str, lang: str | None) -> str:
    """Hook line (<= hook_max) + one short line when it fits the platform's ~length (hashtags counted)."""
    rules = profiles.platform(platform, lang)
    hook = _cut(title, rules["hook_max"])
    room = rules["max"] - len(hook) - tags_len - 4
    line = " ".join((line or "").split())
    if line and line.casefold() != hook.casefold() and room >= 25:
        return f"{hook}\n\n{_cut(line, room)}"
    return hook
