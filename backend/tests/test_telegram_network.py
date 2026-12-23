"""#43: "Couldn't reach Telegram" now says why (blocked / DNS / TLS checked / proxy) and a proxy can be set."""

from __future__ import annotations

import pytest
import requests

from sharkyclips import config, phone
from sharkyclips.errors import ClipShiftError


class _Raising:
    def __init__(self, exc):
        self.exc = exc

    def post(self, *a, **k):
        raise self.exc


@pytest.mark.parametrize("exc, code", [
    (requests.exceptions.ConnectionError("Failed to resolve 'api.telegram.org' (getaddrinfo failed)"), "tg_blocked"),
    (requests.exceptions.ConnectTimeout("timed out"), "tg_blocked"),
    (requests.exceptions.ConnectionError("Connection reset by peer"), "tg_blocked"),
    (requests.exceptions.SSLError("certificate verify failed"), "tg_tls"),
    (requests.exceptions.ProxyError("Cannot connect to proxy"), "tg_proxy"),
])
def test_network_errors_say_why(monkeypatch, exc, code):
    monkeypatch.setattr(phone, "_http", lambda: _Raising(exc))
    with pytest.raises(ClipShiftError) as e:
        phone.call("getMe", token="123456:" + "A" * 30)
    assert e.value.code == code
    assert e.value.hint


def test_proxy_setting_is_used_for_telegram_only():
    old = config.get("telegram_proxy")
    try:
        config.update(telegram_proxy="http://127.0.0.1:8080")
        s = phone._http()
        assert s.proxies == {"http": "http://127.0.0.1:8080", "https": "http://127.0.0.1:8080"}
        assert s.trust_env is False
        config.update(telegram_proxy="")
        assert phone._http().trust_env is True  # the system proxy, as before
    finally:
        config.update(telegram_proxy=old or "")


def test_bad_proxy_address_is_refused():
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    r = TestClient(app).put("/api/phone", json={"proxy": "localhost8080"})
    assert r.status_code >= 400
    r = TestClient(app).put("/api/phone", json={"proxy": "socks5://127.0.0.1:1080"})
    assert r.status_code == 200 and r.json()["proxy"] == "socks5://127.0.0.1:1080"
    TestClient(app).put("/api/phone", json={"proxy": ""})
