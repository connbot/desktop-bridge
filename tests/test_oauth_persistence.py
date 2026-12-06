"""OAuth registrations and grants survive a gateway restart, safely."""

import os
import sqlite3
import stat

import pytest
from test_refresh_security_review import ORIGIN, OWNER, clock, issue, refresh  # noqa: F401

from desktop_bridge import auth as auth_module
from desktop_bridge.auth import Auth
from desktop_bridge.state import BridgeError


@pytest.fixture
def state_file(tmp_path):
    return tmp_path / "state" / "oauth.sqlite3"


def test_restart_keeps_client_access_and_refresh(clock, state_file):  # noqa: F811
    first = Auth(OWNER, ORIGIN, state_file=state_file)
    client_id, tokens = issue(first)
    second = Auth(OWNER, ORIGIN, state_file=state_file)
    assert second.persistent
    assert client_id in second.clients
    assert second.bearer(tokens["access_token"])
    renewed = refresh(second, client_id, tokens["refresh_token"])
    third = Auth(OWNER, ORIGIN, state_file=state_file)
    assert third.bearer(renewed["access_token"])
    # The consumed refresh token is still recognised as replay after restart and
    # revokes the grant, exactly as it would without a restart.
    with pytest.raises(BridgeError):
        refresh(third, client_id, tokens["refresh_token"])
    assert not third.bearer(renewed["access_token"])
    fourth = Auth(OWNER, ORIGIN, state_file=state_file)
    assert not fourth.bearer(renewed["access_token"])
    with pytest.raises(BridgeError):
        refresh(fourth, client_id, renewed["refresh_token"])


def test_file_holds_no_raw_tokens_and_is_private(clock, state_file):  # noqa: F811
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    _, tokens = issue(auth)
    raw = state_file.read_bytes()
    for secret in (OWNER, tokens["access_token"], tokens["refresh_token"]):
        assert secret.encode() not in raw
    assert stat.S_IMODE(os.stat(state_file).st_mode) == 0o600


@pytest.mark.parametrize(
    "owner, origin",
    [("rotated-fixture-owner-token-not-for-deployment", ORIGIN), (OWNER, "https://moved.example")],
)
def test_owner_rotation_or_new_origin_discards_grants(clock, state_file, owner, origin):  # noqa: F811
    first = Auth(OWNER, ORIGIN, state_file=state_file)
    client_id, tokens = issue(first)
    changed = Auth(owner, origin, state_file=state_file)
    assert not changed.clients and not changed.grants
    assert not changed.bearer(tokens["access_token"])
    with pytest.raises(BridgeError):
        refresh(changed, client_id, tokens["refresh_token"])
    # Going back does not resurrect anything either: the file was wiped.
    again = Auth(OWNER, ORIGIN, state_file=state_file)
    assert not again.bearer(tokens["access_token"]) and not again.clients


def test_revoke_is_durable_and_sessions_are_not_restored(clock, state_file):  # noqa: F811
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    client_id, tokens = issue(auth)
    sid, _ = auth.login(OWNER)
    restarted = Auth(OWNER, ORIGIN, state_file=state_file)
    assert restarted.session(sid) is None
    restarted.revoke()
    after = Auth(OWNER, ORIGIN, state_file=state_file)
    assert not after.bearer(tokens["access_token"])
    with pytest.raises(BridgeError):
        refresh(after, client_id, tokens["refresh_token"])


def test_pending_codes_do_not_survive_restart(clock, state_file):  # noqa: F811
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    client = auth.register({"redirect_uris": ["https://client.example/callback"]})
    code = auth.approve({
        "client_id": client["client_id"],
        "redirect_uri": "https://client.example/callback",
        "response_type": "code",
        "code_challenge_method": "S256",
        "code_challenge": "a" * 43,
    })
    restarted = Auth(OWNER, ORIGIN, state_file=state_file)
    assert client["client_id"] in restarted.clients
    with pytest.raises(BridgeError):
        restarted.exchange({
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client["client_id"],
            "redirect_uri": "https://client.example/callback",
            "code_verifier": "v" * 43,
        })


def test_expired_grants_are_pruned_on_load(clock, state_file):  # noqa: F811
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    _, tokens = issue(auth)
    clock[0] += 31 * 24 * 3600
    restarted = Auth(OWNER, ORIGIN, state_file=state_file)
    assert not restarted.grants and not restarted.tokens and not restarted.refresh_tokens
    assert not restarted.bearer(tokens["access_token"])


def test_full_registry_replaces_only_unused_clients(clock, state_file, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth_module, "MAX_CLIENTS", 3)
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    in_use, tokens = issue(auth)
    spam = [auth.register({"redirect_uris": ["https://spam.example/cb"]})["client_id"] for _ in range(2)]
    # Anonymous registrations cannot lock the owner's agents out: the oldest
    # unused registration makes room, and an approved client is never evicted.
    fresh = auth.register({"redirect_uris": ["https://new.example/cb"]})["client_id"]
    assert set(auth.clients) == {in_use, spam[1], fresh}
    clock[0] += auth_module.CLIENT_IDLE_SECONDS + 1
    newer = auth.register({"redirect_uris": ["https://newer.example/cb"]})["client_id"]
    assert in_use in auth.clients and newer in auth.clients
    restarted = Auth(OWNER, ORIGIN, state_file=state_file)
    assert in_use in restarted.clients and newer in restarted.clients
    assert restarted.bearer(tokens["access_token"]) is False  # access token expired after a day
    assert restarted.grants


def test_registry_full_of_approved_clients_is_refused(clock, state_file, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth_module, "MAX_CLIENTS", 2)
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    issue(auth)
    issue(auth)
    with pytest.raises(BridgeError, match="revoke access"):
        auth.register({"redirect_uris": ["https://new.example/cb"]})
    auth.revoke()
    assert auth.register({"redirect_uris": ["https://new.example/cb"]})["client_id"]


def test_rejected_token_requests_do_not_rewrite_state(clock, state_file, monkeypatch):  # noqa: F811
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    client_id, tokens = issue(auth)
    saves = []
    monkeypatch.setattr(auth.store, "save", lambda *args: saves.append(args))
    with pytest.raises(BridgeError):
        auth.exchange({"grant_type": "refresh_token", "client_id": client_id, "refresh_token": "unknown"})
    with pytest.raises(BridgeError):
        auth.exchange({"grant_type": "password"})
    assert saves == []
    refresh(auth, client_id, tokens["refresh_token"])
    assert len(saves) == 1
    with pytest.raises(BridgeError):  # replay revokes, and that must reach disk
        refresh(auth, client_id, tokens["refresh_token"])
    assert len(saves) == 2


def test_unreadable_file_starts_empty_without_crashing(clock, state_file):  # noqa: F811
    state_file.parent.mkdir(parents=True)
    state_file.write_bytes(b"this is not a sqlite database" * 100)
    auth = Auth(OWNER, ORIGIN, state_file=state_file)
    assert not auth.clients
    assert list(state_file.parent.glob("oauth.sqlite3.corrupt-*"))
    with sqlite3.connect(state_file) as db:
        assert db.execute("SELECT value FROM meta WHERE key='schema'").fetchone() == ("1",)


def test_memory_mode_still_forgets_everything(clock):  # noqa: F811
    first = Auth(OWNER, ORIGIN)
    client_id, tokens = issue(first)
    second = Auth(OWNER, ORIGIN)
    assert not second.persistent and not second.clients
    assert not second.bearer(tokens["access_token"])


def test_create_app_persists_by_default_and_honours_memory_mode(tmp_path, monkeypatch):
    from desktop_bridge.app import create_app

    class Runtime:  # minimal stand-in; create_app only stores it
        ready = True

    create_app(root=tmp_path, owner_token=OWNER, base_url=ORIGIN, runtime=Runtime())
    assert (tmp_path / "state" / "oauth.sqlite3").is_file()
    monkeypatch.setenv("BRIDGE_OAUTH_STATE", "memory")
    other = tmp_path / "other"
    create_app(root=other, owner_token=OWNER, base_url=ORIGIN, runtime=Runtime())
    assert not (other / "state" / "oauth.sqlite3").exists()
    monkeypatch.setenv("BRIDGE_OAUTH_STATE", "bogus")
    with pytest.raises(ValueError):
        create_app(root=other, owner_token=OWNER, base_url=ORIGIN, runtime=Runtime())
