"""#44: JSON a local LLM stopped writing in the middle (it hit its token limit, "Unterminated string").

repair_json() closes the open string, then the open lists / objects; a dangling key, colon or comma
is dropped. The caller still validates the result against its schema.
"""

from __future__ import annotations

import json
import re

_TAIL = re.compile(r',\s*$|,?\s*"[^"]*"\s*:?\s*$|:\s*$')


def repair_json(text: str):
    """The repaired value, or None when it still isn't JSON."""
    t = (text or "").strip()
    if not t.startswith(("{", "[")):
        return None
    stack: list[str] = []
    in_str = esc = False
    for ch in t:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack:
            stack.pop()
    if in_str:
        t += '"'
    for _ in range(4):
        try:
            return json.loads(t + "".join(reversed(stack)))
        except json.JSONDecodeError:
            pass
        t2 = _TAIL.sub("", t)
        if t2 == t:
            break
        t = t2
    return None
