"""1.2.112: several TikTok / Instagram accounts, one connection each.

The install's old token.enc is the "default" connection; a new sign-in gets its own encrypted
token and its own runtime files, so connecting a second account never replaces the first.
"""

from __future__ import annotations

import time

import pytest

from sharkyclips import paccounts


@pytest.fixture(autouse=True)
def _clean():
    yield
    for c in paccounts.list_connections("zztest"):
        paccounts.remove("zztest", c["id"])


def test_the_old_token_becomes_the_default_connection():
    paccounts.write_token("zztest", "default", {"access_token": "OLD", "user_id": "42", "account": "Old name"})
    conns = paccounts.list_connections("zztest")
    assert [c["id"] for c in conns] == ["default"]
    assert conns[0]["connected"] and conns[0]["active"] and conns[0]["account"] == "Old name"
    assert paccounts.token("zztest", "default")["access_token"] == "OLD"
    assert paccounts.active("zztest") == "default"


def test_adding_a_second_account_keeps_the_first():
    paccounts.write_token("zztest", "default", {"access_token": "OLD", "user_id": "42", "account": "First"})
    cid = paccounts.add("zztest", {"access_token": "NEW", "user_id": "77", "account": "Second"},
                        account="Second")
    assert cid == "77"
    ids = {c["id"] for c in paccounts.list_connections("zztest")}
    assert ids == {"default", "77"}
    assert paccounts.active("zztest") == "77"  # the account just signed in
    assert paccounts.token("zztest", "default")["access_token"] == "OLD"  # untouched
    assert paccounts.token("zztest")["access_token"] == "NEW"
    # signing the same account in again replaces its token, not the list
    assert paccounts.add("zztest", {"access_token": "NEW2", "user_id": "77"}) == "77"
    assert len(paccounts.list_connections("zztest")) == 2
    assert paccounts.token("zztest", "77")["access_token"] == "NEW2"


def test_switching_and_removing_one_account():
    paccounts.add("zztest", {"access_token": "A", "user_id": "a1", "account": "A"}, account="A")
    paccounts.add("zztest", {"access_token": "B", "user_id": "b1", "account": "B"}, account="B")
    assert paccounts.active("zztest") == "b1"
    paccounts.set_active("zztest", "a1")
    assert paccounts.active("zztest") == "a1" and paccounts.token("zztest")["access_token"] == "A"
    with pytest.raises(KeyError):
        paccounts.set_active("zztest", "gone")
    # per-account runtime files: a problem of one account is not the other's
    (paccounts.runtime("zztest", "a1")).mkdir(parents=True, exist_ok=True)
    (paccounts.runtime("zztest", "a1") / "problem.json").write_text('{"kind":"signed_out"}', encoding="utf-8")
    assert (paccounts.runtime("zztest", "a1") / "problem.json").is_file()
    assert not (paccounts.runtime("zztest", "b1") / "problem.json").exists()
    paccounts.remove("zztest", "a1")
    assert paccounts.active("zztest") == "b1"  # the next connected account takes over
    assert {c["id"] for c in paccounts.list_connections("zztest")} == {"b1"}
    assert paccounts.token("zztest", "a1") is None


def test_a_disconnected_account_is_not_picked():
    paccounts.add("zztest", {"access_token": "A", "user_id": "a1"}, make_active=False)
    assert paccounts.pick("zztest", "a1") == "a1"
    paccounts.set_active("zztest", "a1")
    assert paccounts.pick("zztest", None) == "a1"
    assert paccounts.pick("zztest", "gone") is None
    assert paccounts.pick("zztest", "default") is None


def test_labels_come_from_the_handle():
    paccounts.add("zztest", {"access_token": "A", "user_id": "a1", "handle": "my_clips"},
                  handle="my_clips", account="My Clips")
    item = next(c for c in paccounts.list_connections("zztest") if c["id"] == "a1")
    assert item["label"] == "@my_clips" and item["handle"] == "my_clips"
    assert item["added_at"] <= time.time()
