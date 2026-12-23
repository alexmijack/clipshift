"""Several YouTube sign-ins (1.2.110): one per channel, each with its own settings.

A sign-in is called a *connection*. The token of the channel the app already had stays where it
always was (`~/.sharkyclips/youtube/token.enc`, id "default"), so an existing install keeps
working without a migration. Every added channel gets its own encrypted token next to it:

  youtube/connections/<id>.enc     added channels (one folder key, see secretstore.py)
  youtube/connections.json         id -> {channel, label, added_at}, and the active id
  youtube/conn/<id>/               that connection's quota / sessions / playlists / signed-out files
  youtube/                        the "default" connection's files (as before)

A token is bound to one channel (Google's account chooser asks which channel to grant), so a
brand channel of the same Google login gets its own connection too: same flow, another chooser
entry. Nothing here talks to the network; youtube.py does.
"""

from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from typing import Any

from . import config, secretstore
from .project import read_json, write_json_atomic

DEFAULT = "default"
INDEX = "connections.json"
TOKEN = "token.enc"


def root() -> Path:
    return config.config_dir() / "youtube"


def connections_dir() -> Path:
    return root() / "connections"


def index_path() -> Path:
    return connections_dir() / INDEX


def runtime(conn: str | None = None) -> Path:
    """Where this connection keeps quota.json, sessions.json, playlists.json, signed_out.json..."""
    cid = conn or DEFAULT
    return root() if cid == DEFAULT else root() / "conn" / cid


def token_path(conn: str | None = None) -> Path:
    cid = conn or DEFAULT
    return root() / TOKEN if cid == DEFAULT else connections_dir() / f"{cid}.enc"


def _slug(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "")).strip("-._")
    return out[:64] or "yt-" + hashlib.sha256(str(time.time()).encode()).hexdigest()[:10]


def _empty() -> dict:
    return {"version": 1, "active": DEFAULT, "items": {}}


def load() -> dict:
    p = index_path()
    try:
        data = read_json(p) if p.is_file() else {}
    except (OSError, ValueError):
        data = {}
    out = _empty()
    out["active"] = str(data.get("active") or DEFAULT)
    items = data.get("items") or {}
    if isinstance(items, dict):
        out["items"] = {str(k): {**dict(v or {}),
                                 "settings": dict((v or {}).get("settings") or {})}
                        for k, v in items.items()}
    return out


def save(data: dict) -> None:
    connections_dir().mkdir(parents=True, exist_ok=True)
    write_json_atomic(index_path(), data)


def token(conn: str | None = None) -> dict | None:
    path = token_path(conn)
    if path.is_file():
        return secretstore.load(path)
    if (conn or DEFAULT) == DEFAULT:
        # 1.2.6 and older kept it as plain JSON: youtube.py encrypts it on the next write
        old = root() / "token.json"
        try:
            import json
            data = json.loads(old.read_text(encoding="utf-8")) if old.is_file() else None
        except (OSError, ValueError):
            data = None
        return data if isinstance(data, dict) else None
    return None


def write_token(conn: str | None, tok: dict) -> None:
    path = token_path(conn)
    path.parent.mkdir(parents=True, exist_ok=True)
    secretstore.save(path, tok)
    if (conn or DEFAULT) == DEFAULT:
        (root() / "token.json").unlink(missing_ok=True)


def connected(conn: str | None = None) -> bool:
    t = token(conn)
    return bool(t and t.get("refresh_token"))


def ensure_default() -> dict:
    """Register the install's existing token as connection "default" (once)."""
    data = load()
    if connected(DEFAULT) and DEFAULT not in data["items"]:
        tok = token(DEFAULT) or {}
        ch = tok.get("channel") or {}
        data["items"][DEFAULT] = _entry(ch, added_at=tok.get("connected_at"))
        if not data.get("active"):
            data["active"] = DEFAULT
        save(data)
    return data


def active() -> str:
    data = ensure_default()
    cid = str(data.get("active") or DEFAULT)
    return cid if cid in data["items"] or cid == DEFAULT else DEFAULT


def set_active(conn: str) -> dict:
    data = ensure_default()
    if conn != DEFAULT and conn not in data["items"]:
        raise KeyError(conn)
    data["active"] = conn
    save(data)
    return data


def _entry(channel: dict | None, *, label: str | None = None, added_at: Any = None) -> dict:
    channel = dict(channel or {})
    return {"channel": channel,
            "label": label or channel.get("title") or "",
            "added_at": added_at or time.time(),
            "settings": {}}


def add(tok: dict, channel: dict | None, *, make_active: bool = True) -> str:
    """Store a new sign-in. The id is the YouTube channel id, so signing the same channel in
    again replaces its token instead of making a duplicate."""
    channel = dict(channel or {})
    cid = _slug(channel.get("id") or ("yt-" + hashlib.sha256(
        (str(tok.get("refresh_token")) + str(time.time())).encode()).hexdigest()[:16]))
    write_token(cid, tok)
    data = ensure_default()
    data["items"][cid] = _entry(channel, added_at=tok.get("connected_at"))
    if make_active:
        data["active"] = cid
    save(data)
    return cid


def update(conn: str, **values: Any) -> dict:
    data = ensure_default()
    item = data["items"].setdefault(conn, _entry(None))
    item.update(values)
    if "channel" in values and not item.get("label"):
        item["label"] = (values["channel"] or {}).get("title") or ""
    save(data)
    return item


def remove(conn: str, *, strict: bool = False) -> None:
    """Forget a connection locally (the caller revokes the token first). The "default" files are
    the legacy layout, so they are removed one by one, never with a folder delete."""
    data = ensure_default()
    if strict and conn != DEFAULT and conn not in data["items"]:
        raise KeyError(conn)
    data["items"].pop(conn, None)
    if data.get("active") == conn:
        data["active"] = next(iter(data["items"]), DEFAULT)
    save(data)
    token_path(conn).unlink(missing_ok=True)
    if conn == DEFAULT:
        (root() / "token.json").unlink(missing_ok=True)
        secretstore.forget_key(root())
    # runtime files are plain state (no secrets): keeping them costs nothing and a reconnect of
    # the same channel finds its old quota counter; nothing is deleted here on purpose.


def list_connections() -> list[dict]:
    data = ensure_default()
    out = []
    for cid, item in data["items"].items():
        ch = item.get("channel") or {}
        out.append({"id": cid, "label": item.get("label") or ch.get("title") or cid,
                    "channel": ch, "added_at": item.get("added_at"),
                    "active": cid == data.get("active"), "connected": connected(cid)})
    return out
