"""1.2.110: several YouTube channels in one app.

A "connection" is one Google sign-in bound to one channel. `default` is the channel the install
already had (same files as before); added channels live next to it. These tests cover the store,
per-channel settings, the plan item's channel and the isolation between channels (one signs out,
the others keep working). No network: tokens are written straight into the store.
"""

from __future__ import annotations

import pytest

from sharkyclips import calibration, chsettings, config, publishing as P, ytaccounts, youtube


def _token(tag: str, channel: dict | None = None) -> dict:
    return {"access_token": "a-" + tag, "refresh_token": "r-" + tag, "expires_at": 0,
            "scope": youtube.SCOPE_MANAGE, "connected_at": "2026-01-01T00:00:00+00:00",
            "channel": channel}


def _channel(cid: str, title: str) -> dict:
    return {"id": cid, "title": title, "thumbnail": None}


@pytest.fixture(autouse=True)
def _clean():
    """A known starting point: no connections at all, then the old state is put back."""
    before_index = ytaccounts.index_path()
    saved_index = before_index.read_bytes() if before_index.is_file() else None
    saved_token = ytaccounts.token_path(ytaccounts.DEFAULT)
    saved = saved_token.read_bytes() if saved_token.is_file() else None

    def reset() -> None:
        for cid in [c for c in ytaccounts.load()["items"] if c != ytaccounts.DEFAULT]:
            ytaccounts.remove(cid)
        ytaccounts.save({"version": 1, "active": ytaccounts.DEFAULT, "items": {}})
        ytaccounts.token_path(ytaccounts.DEFAULT).unlink(missing_ok=True)

    reset()
    yield
    reset()
    if saved is not None:
        saved_token.parent.mkdir(parents=True, exist_ok=True)
        saved_token.write_bytes(saved)
    if saved_index is not None:
        before_index.parent.mkdir(parents=True, exist_ok=True)
        before_index.write_bytes(saved_index)
    youtube._fresh.clear()


def test_the_existing_channel_is_the_default_connection():
    ytaccounts.write_token(ytaccounts.DEFAULT, _token("d", _channel("UCmain", "Main Channel")))
    items = ytaccounts.list_connections()
    assert [c["id"] for c in items] == [ytaccounts.DEFAULT]
    assert items[0]["connected"] and items[0]["active"]
    assert youtube.status()["id"] == ytaccounts.DEFAULT
    assert youtube.status()["channel"]["title"] == "Main Channel"


def test_added_channels_get_their_own_token_and_switch():
    first = ytaccounts.add(_token("one", _channel("UCone", "One")), _channel("UCone", "One"))
    second = ytaccounts.add(_token("two", _channel("UCtwo", "Two")), _channel("UCtwo", "Two"))
    assert first != second
    assert ytaccounts.active() == second  # the last added one is the one the app shows
    assert youtube._token(first)["refresh_token"] == "r-one"
    assert youtube._token(second)["refresh_token"] == "r-two"
    ytaccounts.set_active(first)
    assert youtube.status()["id"] == first and youtube.status()["channel"]["title"] == "One"
    assert youtube.status(second)["active"] is False


def test_signing_the_same_channel_in_again_replaces_it_instead_of_duplicating():
    a = ytaccounts.add(_token("old", _channel("UCsame", "Same")), _channel("UCsame", "Same"))
    b = ytaccounts.add(_token("new", _channel("UCsame", "Same")), _channel("UCsame", "Same"))
    assert a == b
    assert ytaccounts.token(a)["refresh_token"] == "r-new"
    assert len([c for c in ytaccounts.list_connections() if c["channel"]["id"] == "UCsame"]) == 1


def test_each_channel_keeps_its_own_times_language_and_limit():
    one = ytaccounts.add(_token("one", _channel("UCone", "One")), _channel("UCone", "One"))
    two = ytaccounts.add(_token("two", _channel("UCtwo", "Two")), _channel("UCtwo", "Two"))
    chsettings.save(one, {"publish_times": ["09:00", "19:30"], "output_language": "ru",
                          "publish_daily_limit": 2})
    chsettings.save(two, {"publish_times": ["12:00", "15:00", "18:00"]})
    assert P.configured_times(one) == ["09:00", "19:30"]
    assert P.configured_times(two) == ["12:00", "15:00", "18:00"]
    assert chsettings.get(one, "output_language") == "ru"
    assert chsettings.get(two, "output_language") == config.get("output_language")  # app-wide value
    assert P.effective_limit(one) == min(2, P.quota_capacity())
    # an empty value removes just that override; the app-wide setting shows through again
    chsettings.save(one, {"publish_times": []})
    assert "publish_times" not in chsettings.own(one)
    assert P.configured_times(one) == chsettings.effective(ytaccounts.DEFAULT)["publish_times"]


def test_a_channel_signs_out_without_touching_the_others():
    one = ytaccounts.add(_token("one", _channel("UCone", "One")), _channel("UCone", "One"))
    two = ytaccounts.add(_token("two", _channel("UCtwo", "Two")), _channel("UCtwo", "Two"))
    youtube._signed_out(_token("two"), "invalid_grant", two)
    assert youtube.connected(one)
    assert not youtube.connected(two)
    assert (youtube.signed_out(two) or {}).get("reason") == "invalid_grant"
    assert youtube.signed_out(one) is None


def test_a_plan_item_remembers_the_channel_it_goes_to():
    item = P.new_item("p1", "c01", {"title": "x"}, channel="UCtwo")
    assert item["channel"] == "UCtwo"
    assert P.unschedule(item)["channel"] == "UCtwo"  # a reschedule keeps it


def test_calibration_counts_a_channel_only_for_its_own_numbers():
    one = ytaccounts.add(_token("one", _channel("UCone", "One")), _channel("UCone", "One"))
    two = ytaccounts.add(_token("two", _channel("UCtwo", "Two")), _channel("UCtwo", "Two"))
    data = calibration.load()
    old = {k: dict(v) for k, v in (data.get("entries") or {}).items()}
    try:
        entries = data.setdefault("entries", {})
        entries["t:a"] = {"channel": one, "views": 10, "published_at": "2026-01-01T12:00:00+00:00"}
        entries["t:b"] = {"channel": two, "views": 20, "published_at": "2026-01-01T15:00:00+00:00"}
        entries["t:old"] = {"views": 30, "published_at": "2026-01-01T18:00:00+00:00"}  # before 1.2.110
        assert [e["views"] for e in P._channel_entries(one)] == [10]
        assert [e["views"] for e in P._channel_entries(two)] == [20]
        assert [e["views"] for e in P._channel_entries(ytaccounts.DEFAULT)] == [30]
    finally:
        data["entries"] = old
        calibration._save(data)


def test_removing_an_unknown_channel_is_an_error_not_a_silent_no_op():
    with pytest.raises(KeyError):
        ytaccounts.remove("UCnope", strict=True)


def test_removing_a_channel_leaves_the_others_connected():
    one = ytaccounts.add(_token("one", _channel("UCone", "One")), _channel("UCone", "One"))
    two = ytaccounts.add(_token("two", _channel("UCtwo", "Two")), _channel("UCtwo", "Two"))
    ytaccounts.remove(two)
    assert [c["id"] for c in ytaccounts.list_connections()] == [one]
    assert ytaccounts.active() == one
    assert not ytaccounts.token_path(two).exists()
