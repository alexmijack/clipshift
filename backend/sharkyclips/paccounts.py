"""Several TikTok / Instagram accounts (1.2.112), one connection per account.

Until 1.2.111 a platform had a single `token.enc`: connecting another account replaced the
first one. Now every account is a *connection* with its own encrypted token, the same way the
YouTube channels have worked since 1.2.110:

  platforms/<name>/token.enc                 the account the app already had (id "default")
  platforms/<name>/connections/<id>.enc      added accounts (one folder key, see secretstore.py)
  platforms/<name>/connections.json          id -> {account, handle, label, added_at}, and the active id
  platforms/<name>/conn/<id>/                that account's avatar / problem / quota files
  platforms/<name>/                           the "default" connection's files (as before)

The id is the platform's own account id (TikTok open_id, Instagram user id), so signing the same
account in again replaces its token instead of making a duplicate. Nothing here talks to the
network; platforms.py does.

Only the API modes use these tokens. TikTok's browser profile and the assisted upload keep one
login per browser profile: those modes say so in Settings, and their account picker stays hidden.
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


def root(name: str) -> Path:
    return config.config_dir() / "platforms" / name


def connections_dir(name: str) -> Path:
    return root(name) / "connections"


def index_path(name: str) -> Path:
    return connections_dir(name) / INDEX


def runtime(name: str, conn: str | None = None) -> Path:
    """Where this connection keeps avatar.jpg, problem.json, quota.json..."""
    cid = conn or DEFAULT
    return root(name) if cid == DEFAULT else root(name) / "conn" / cid


def token_path(name: str, conn: str | None = None) -> Path:
    cid = conn or DEFAULT
    return root(name) / TOKEN if cid == DEFAULT else connections_dir(name) / f"{cid}.enc"


def _slug(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "")).strip("-._")
    return out[:64] or "acc-" + hashlib.sha256(str(time.time()).encode()).hexdigest()[:10]


def _empty() -> dict:
    return {"version": 1, "active": DEFAULT, "items": {}}


def load(name: str) -> dict:
    p = index_path(name)
    try:
        data = read_json(p) if p.is_file() else {}
    except (OSError, ValueError):
        data = {}
    out = _empty()
    out["active"] = str(data.get("active") or DEFAULT)
    items = data.get("items") or {}
    if isinstance(items, dict):
        out["items"] = {str(k): dict(v or {}) for k, v in items.items()}
    return out


def save(name: str, data: dict) -> None:
    connections_dir(name).mkdir(parents=True, exist_ok=True)
    write_json_atomic(index_path(name), data)


def token(name: str, conn: str | None = None) -> dict | None:
    cid = conn or active(name)
    path = token_path(name, cid)
    if path.is_file():
        return secretstore.load(path)
    return None


def write_token(name: str, conn: str | None, tok: dict) -> None:
    path = token_path(name, conn)
    path.parent.mkdir(parents=True, exist_ok=True)
    secretstore.save(path, tok)


def connected(name: str, conn: str | None = None) -> bool:
    t = token(name, conn)
    return bool(t and t.get("access_token"))


def _entry(tok: dict, *, account: str | None = None, handle: str | None = None,
           label: str | None = None, added_at: Any = None) -> dict:
    acc = account or tok.get("account")
    hd = handle or tok.get("handle")
    return {"account": acc, "handle": hd,
            "label": label or (f"@{str(hd).lstrip('@')}" if hd else acc or ""),
            "added_at": added_at or tok.get("connected_at") or tok.get("saved_at") or time.time()}


def ensure_default(name: str) -> dict:
    """Register the install's existing token as connection "default" (once)."""
    data = load(name)
    if connected(name, DEFAULT) and DEFAULT not in data["items"]:
        tok = token(name, DEFAULT) or {}
        data["items"][DEFAULT] = _entry(tok)
        if not data.get("active"):
            data["active"] = DEFAULT
        save(name, data)
    return data


def active(name: str) -> str:
    data = ensure_default(name)
    cid = str(data.get("active") or DEFAULT)
    return cid if cid in data["items"] or cid == DEFAULT else DEFAULT


def set_active(name: str, conn: str) -> dict:
    data = ensure_default(name)
    if conn != DEFAULT and conn not in data["items"]:
        raise KeyError(conn)
    if not connected(name, conn):
        raise KeyError(conn)
    data["active"] = conn
    save(name, data)
    return data


def conn_id(tok: dict, conn: str | None = None) -> str:
    """The connection id for a sign-in: the platform's account id (TikTok open_id, Instagram user
    id), so signing the same account in again replaces its token instead of making a duplicate."""
    raw = conn or tok.get("open_id") or tok.get("user_id") or tok.get("account") \
        or ("acc-" + hashlib.sha256((str(tok.get("access_token")) + str(time.time())).encode()).hexdigest()[:16])
    return _slug(raw)


def add(name: str, tok: dict, *, account: str | None = None, handle: str | None = None,
        make_active: bool = True, conn: str | None = None) -> str:
    """Store a new sign-in. The id is the platform's account id, so signing the same account in
    again replaces its token instead of making a duplicate."""
    cid = conn_id(tok, conn)
    write_token(name, cid, tok)
    data = ensure_default(name)
    data["items"][cid] = _entry(tok, account=account, handle=handle)
    if make_active:
        data["active"] = cid
    save(name, data)
    return cid


def update(name: str, conn: str, **values: Any) -> dict:
    data = ensure_default(name)
    item = data["items"].setdefault(conn, {"account": None, "handle": None, "label": "",
                                           "added_at": time.time()})
    item.update({k: v for k, v in values.items() if v is not None})
    if not item.get("label"):
        handle = item.get("handle") or item.get("account")
        item["label"] = f"@{str(handle).lstrip('@')}" if handle else ""
    save(name, data)
    return item


def remove(name: str, conn: str, *, strict: bool = False) -> None:
    """Forget one connection locally (the caller revokes the token first)."""
    data = ensure_default(name)
    if strict and conn != DEFAULT and conn not in data["items"]:
        raise KeyError(conn)
    data["items"].pop(conn, None)
    if data.get("active") == conn:
        data["active"] = next((c for c in data["items"] if connected(name, c)), DEFAULT)
    save(name, data)
    token_path(name, conn).unlink(missing_ok=True)
    rt = runtime(name, conn)
    for f in ("avatar.jpg", "problem.json", "quota.json"):
        try:
            (rt / f).unlink(missing_ok=True)
        except OSError:
            pass
    if conn == DEFAULT:
        pass  # keep the platform's own key: app.enc lives next to the old token


def list_connections(name: str) -> list[dict]:
    data = ensure_default(name)
    out = []
    for cid, item in data["items"].items():
        out.append({"id": cid, "label": item.get("label") or item.get("handle") or item.get("account") or cid,
                    "account": item.get("account"), "handle": item.get("handle"),
                    "added_at": item.get("added_at"), "active": cid == data.get("active"),
                    "connected": connected(name, cid)})
    return out


def pick(name: str, conn: str | None = None) -> str | None:
    """A connection id that exists and has a token, else None. "" / unknown means the active one."""
    if not conn:
        cid = active(name)
        return cid if connected(name, cid) else None
    if conn == DEFAULT or conn in load(name)["items"]:
        return conn if connected(name, conn) else None
    return None
