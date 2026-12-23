"""Per-channel settings (1.2.110): each connected YouTube channel keeps its own language,
release times and daily limit.

The app-wide settings in ~/.sharkyclips/config.json stay the default. A channel only stores the
values it overrides, inside its entry in youtube/connections.json:

  "settings": {"output_language": "ru", "publish_times": ["12:00", "15:00", "18:00"]}

`effective(conn)` is what the UI shows (override or app default); `get(conn, key)` is what the
publishing code reads. The `default` connection has no stored overrides until the user sets one,
so an install that never adds a channel behaves exactly as before 1.2.110.
"""

from __future__ import annotations

from typing import Any

from . import config, ytaccounts

# Keys a channel may override. Anything else in the body is ignored (no accidental junk).
KEYS = ("output_language", "publish_times", "publish_learn_times", "publish_daily_limit")
DEFAULT_TIMES = ("12:00", "18:00", "21:00")


def _hhmm(v: Any) -> str | None:
    try:
        h, m = str(v).strip().split(":")
        h, m = int(h), int(m)
    except (ValueError, TypeError):
        return None
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and 0 <= m < 60 else None


def _clean(key: str, value: Any) -> Any:
    """Normalise one override; None / "" means "no override, use the app-wide value"."""
    if value is None:
        return None
    if key == "publish_times":
        if not isinstance(value, (list, tuple)):
            return None
        times = sorted({t for t in (_hhmm(x) for x in value) if t})
        return times or None
    if key == "publish_learn_times":
        return bool(value)
    if key == "publish_daily_limit":
        try:
            n = int(value)
        except (TypeError, ValueError):
            return None
        return n if n > 0 else None
    if key == "output_language":
        text = str(value).strip().lower()
        return text or None
    return None


def own(conn: str | None = None) -> dict:
    """Only the values this channel overrides (empty = everything is app-wide)."""
    cid = conn or ytaccounts.active()
    data = ytaccounts.load()
    raw = (data["items"].get(cid) or {}).get("settings") or {}
    out: dict = {}
    for k in KEYS:
        v = _clean(k, raw.get(k))
        if v is not None:
            out[k] = v
    return out


def effective(conn: str | None = None) -> dict:
    """Override or app default for every key, plus where each value came from."""
    cid = conn or ytaccounts.active()
    mine = own(cid)
    times = mine.get("publish_times") or []
    if not times:
        times = sorted({t for t in (_hhmm(x) for x in (config.get("publish_times") or DEFAULT_TIMES)) if t})
    return {
        "output_language": mine.get("output_language") or config.get("output_language") or None,
        "publish_times": times or list(DEFAULT_TIMES),
        "publish_learn_times": mine.get("publish_learn_times", config.get("publish_learn_times")) is not False,
        "publish_daily_limit": mine.get("publish_daily_limit") or None,
        "own": mine,
    }


def get(conn: str | None, key: str, default: Any = None) -> Any:
    """One effective value for a channel: its override, else the app-wide config."""
    if key in KEYS:
        mine = own(conn)
        if key in mine:
            return mine[key]
    value = config.get(key)
    return default if value is None else value


def times(conn: str | None = None) -> list[str]:
    return list(effective(conn)["publish_times"])


def save(conn: str, values: dict) -> dict:
    """Store the overrides (an empty / null value removes that override). Returns own()."""
    data = ytaccounts.ensure_default()
    item = data["items"].get(conn)
    if item is None:
        raise KeyError(conn)
    current = dict(item.get("settings") or {})
    for k in KEYS:
        if k not in values:
            continue
        clean = _clean(k, values.get(k))
        if clean is None:
            current.pop(k, None)
        else:
            current[k] = clean
    item["settings"] = current
    ytaccounts.save(data)
    return own(conn)


def limit(conn: str | None = None) -> int | None:
    return effective(conn)["publish_daily_limit"]
