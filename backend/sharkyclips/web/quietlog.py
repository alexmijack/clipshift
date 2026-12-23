"""1.2.80: keep the app log readable.

On Windows, asyncio's Proactor loop prints a full traceback every time a browser tab closes its
connection first ("ConnectionResetError: [WinError 10054] ... _call_connection_lost"). It is
harmless, but hundreds of them buried the real errors. This filter drops exactly that one case
and passes everything else to asyncio's normal handler.
"""

from __future__ import annotations

import asyncio
from typing import Any


def is_connection_lost_noise(context: dict[str, Any]) -> bool:
    exc = context.get("exception")
    if not isinstance(exc, ConnectionResetError):
        return False
    if getattr(exc, "winerror", None) not in (10054, None) and exc.errno not in (10054, 104):
        return False
    where = f"{context.get('message') or ''} {context.get('handle') or ''}"
    return "_call_connection_lost" in where


def handler(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    if is_connection_lost_noise(context):
        return
    loop.default_exception_handler(context)


def install(loop: asyncio.AbstractEventLoop | None = None) -> None:
    (loop or asyncio.get_running_loop()).set_exception_handler(handler)
