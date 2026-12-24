"""Private account identities, durable login limits and credential revocation."""

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.research_web.multiuser import quota
from app.research_web.multiuser.accounts import (
    SESSION_TTL_SECONDS,
    Account,
    AccountError,
    AccountStore,
)
from app.research_web.multiuser.system_inventory import Grant, Publication, Sample, inventory_reader

PASSWORD = "correct horse battery staple"
OTHER_PASSWORD = "a different long password"


def error_code(code, status):
    return pytest.raises(AccountError, match=f"^{code}$", check=lambda exc: exc.status == status)


def test_accounts_persist_normalized_public_identities_without_secrets(tmp_path):
    root = tmp_path / "accounts"
    store = AccountStore(root)
    alice = store.create_user("Alice", PASSWORD, "admin")
    bob = store.create_user("bob", OTHER_PASSWORD)
    token, account = store.login("ALICE", PASSWORD)
    assert account == alice
    assert alice.public() == {
        "id": alice.id,
        "username": "alice",
        "role": "admin",
        "enabled": True,
    }
    assert bob.role == "user" and bob.id != alice.id
    with pytest.raises(FrozenInstanceError):
        alice.username = "bob"
    restored = AccountStore(root)
    assert restored.authenticate(token) == alice
    assert {user.id for user in restored.list_users()} == {alice.id, bob.id}
    assert restored.get_user(bob.id) == bob
    data = (root / "accounts.sqlite3").read_bytes()
    assert PASSWORD.encode() not in data
    assert OTHER_PASSWORD.encode() not in data
    assert token.encode() not in data
    assert os.stat(root).st_mode & 0o777 == 0o700
    assert os.stat(root / "accounts.sqlite3").st_mode & 0o777 == 0o600


def test_each_token_has_its_owner_and_logout_is_idempotent(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    alice = store.create_user("alice", PASSWORD)
    bob = store.create_user("bob", PASSWORD)
    alice_token, _ = store.login("alice", PASSWORD)
    bob_token, _ = store.login("bob", PASSWORD)
    assert store.authenticate(alice_token).id == alice.id
    assert store.authenticate(bob_token).id == bob.id
    store.logout(alice_token)
    store.logout(alice_token)
    assert store.authenticate(alice_token) is None
    assert store.authenticate(bob_token).id == bob.id
    assert store.authenticate("fabricated") is None


def test_password_reset_and_disabling_revoke_existing_sessions(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    alice = store.create_user("alice", PASSWORD)
    first, _ = store.login("alice", PASSWORD)
    store.reset_password(alice.id, OTHER_PASSWORD)
    assert store.authenticate(first) is None
    with error_code("invalid_credentials", 401):
        store.login("alice", PASSWORD)
    second, _ = store.login("alice", OTHER_PASSWORD)
    assert not store.set_enabled(alice.id, False).enabled
    assert store.authenticate(second) is None
    with error_code("invalid_credentials", 401):
        store.login("alice", OTHER_PASSWORD)
    store.set_enabled(alice.id, True)
    assert store.authenticate(second) is None
    assert store.login("alice", OTHER_PASSWORD)[1].enabled


def test_expiry_is_fixed_and_oldest_session_is_bounded(tmp_path):
    now = [1000.0]
    store = AccountStore(tmp_path / "accounts", clock=lambda: now[0])
    store.create_user("alice", PASSWORD)
    token, _ = store.login("alice", PASSWORD)
    now[0] += SESSION_TTL_SECONDS - 1
    assert store.authenticate(token) is not None
    now[0] += 1
    assert store.authenticate(token) is None
    tokens = []
    for _ in range(17):
        tokens.append(store.login("alice", PASSWORD)[0])
        now[0] += 1
    assert store.authenticate(tokens[0]) is None
    assert all(store.authenticate(token) for token in tokens[1:])


def test_last_enabled_admin_cannot_be_disabled_but_reset_is_allowed(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    first = store.create_user("admin", PASSWORD, "admin")
    token, _ = store.login("admin", PASSWORD)
    with error_code("last_active_admin", 409):
        store.set_enabled(first.id, False)
    store.reset_password(first.id, OTHER_PASSWORD)
    assert store.authenticate(token) is None
    second = store.create_user("admin2", PASSWORD, "admin")
    store.set_enabled(first.id, False)
    with error_code("last_active_admin", 409):
        store.set_enabled(second.id, False)


def test_duplicate_and_invalid_input_errors_are_safe(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    store.create_user("alice", PASSWORD)
    with error_code("username_exists", 409):
        store.create_user("ALICE", OTHER_PASSWORD)
    for username in ("ab", "1alice", " alice", "中文用户", "a" * 65, "a/b"):
        with error_code("invalid_username", 400):
            store.create_user(username, PASSWORD)
    for password in ("short", "x" * 1025, "密" * 400, "broken\ud800password"):
        with error_code("invalid_password", 400):
            store.create_user("valid", password)
    with error_code("invalid_role", 400):
        store.create_user("valid", PASSWORD, "owner")
    with error_code("account_not_found", 404):
        store.get_user("../elsewhere")
    with error_code("invalid_credentials", 401):
        store.login("missing", PASSWORD)
    with error_code("invalid_credentials", 401):
        store.login("alice", "wrong password")


def test_username_throttle_is_persistent_and_applies_to_unknown_names(tmp_path):
    now = [1000.0]
    root = tmp_path / "accounts"
    store = AccountStore(root, clock=lambda: now[0])
    store.create_user("alice", PASSWORD)
    for username in ("ALICE", "missing"):
        for _ in range(5):
            with error_code("invalid_credentials", 401):
                AccountStore(root, clock=lambda: now[0]).login(username, "wrong password")
        with error_code("login_rate_limited", 429):
            AccountStore(root, clock=lambda: now[0]).login(username.lower(), PASSWORD)
    now[0] += 901
    assert AccountStore(root, clock=lambda: now[0]).login("alice", PASSWORD)[1].username == "alice"


def test_global_throttle_limits_varying_unknown_names(tmp_path):
    now = [1000.0]
    root = tmp_path / "accounts"
    store = AccountStore(root, clock=lambda: now[0])
    for index in range(100):
        with error_code("invalid_credentials", 401):
            store.login(f"unknown{index}", "bad")
    with error_code("login_rate_limited", 429):
        AccountStore(root, clock=lambda: now[0]).login("another", PASSWORD)


def test_account_limit_is_transactional(tmp_path, monkeypatch):
    import app.research_web.multiuser.accounts as module

    monkeypatch.setattr(module, "MAX_ACCOUNTS", 2)
    store = AccountStore(tmp_path / "accounts")
    store.create_user("alice", PASSWORD)
    store.create_user("bob", PASSWORD)
    with error_code("account_limit_reached", 409):
        store.create_user("third", PASSWORD)
    assert len(store.list_users()) == 2


def test_refuses_symlinks_insecure_permissions_and_replacement(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    alias = tmp_path / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    for root in (alias, alias / "nested"):
        with error_code("account_store_unsafe", 503):
            AccountStore(root)
    assert not (outside / "nested").exists()
    insecure = tmp_path / "insecure"
    insecure.mkdir(mode=0o755)
    with error_code("account_store_unsafe", 503):
        AccountStore(insecure)
    store = AccountStore(tmp_path / "private")
    store.path.unlink()
    store.path.symlink_to(outside / "db")
    with error_code("account_store_unsafe", 503):
        store.list_users()
    assert not (outside / "db").exists()


def test_refuses_insecure_or_corrupt_existing_database(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    store.path.chmod(0o644)
    with error_code("account_store_unsafe", 503):
        store.list_users()
    store.path.chmod(0o600)
    store.path.write_bytes(b"not a sqlite database")
    with error_code("account_store_failed", 503):
        AccountStore(store.root)


def test_invalid_stored_password_parameters_fail_closed(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    store.create_user("alice", PASSWORD)
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE accounts SET scrypt_n = ?", (2**30,))
    with error_code("account_store_failed", 503):
        store.login("alice", PASSWORD)


def test_permission_error_is_reported_without_path_or_secret(tmp_path, monkeypatch):
    store = AccountStore(tmp_path / "accounts")

    def denied(*args, **kwargs):
        raise PermissionError("secret path must not escape")

    monkeypatch.setattr(sqlite3, "connect", denied)
    with error_code("account_store_failed", 503):
        store.list_users()


def test_concurrent_writers_cannot_duplicate_names_or_disable_all_admins(tmp_path):
    root = tmp_path / "accounts"
    store = AccountStore(root)
    first = store.create_user("admin", PASSWORD, "admin")
    second = store.create_user("admin2", PASSWORD, "admin")

    def disable(user_id):
        try:
            AccountStore(root).set_enabled(user_id, False)
            return "disabled"
        except AccountError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(disable, (first.id, second.id))) == [
            "disabled",
            "last_active_admin",
        ]

    def create(_):
        try:
            AccountStore(root).create_user("alice", PASSWORD)
            return "created"
        except AccountError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(create, range(2))) == ["created", "username_exists"]


def test_salts_and_token_digests_are_distinct_and_database_links_are_rejected(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    store.create_user("alice", PASSWORD)
    store.create_user("bob", PASSWORD)
    first, _ = store.login("alice", PASSWORD)
    second, _ = store.login("alice", PASSWORD)
    assert first != second
    with sqlite3.connect(store.path) as db:
        salts = db.execute("SELECT salt, password_hash FROM accounts").fetchall()
        tokens = db.execute("SELECT token_hash FROM sessions").fetchall()
    assert len({row[0] for row in salts}) == 2
    assert len({row[1] for row in salts}) == 2
    assert len({row[0] for row in tokens}) == 2
    assert all(len(row[0]) == 64 for row in tokens)
    os.link(store.path, tmp_path / "linked.sqlite3")
    with error_code("account_store_unsafe", 503):
        store.list_users()


def test_store_detects_replaced_root_and_rejects_journal_symlink(tmp_path):
    store = AccountStore(tmp_path / "accounts")
    original = tmp_path / "original"
    store.root.rename(original)
    store.root.mkdir(mode=0o700)
    with error_code("account_store_unsafe", 503):
        store.list_users()
    journal_store = AccountStore(tmp_path / "other")
    (journal_store.root / "accounts.sqlite3-journal").symlink_to(tmp_path / "outside-journal")
    with error_code("account_store_unsafe", 503):
        journal_store.create_user("alice", PASSWORD)
    assert not (tmp_path / "outside-journal").exists()


def test_corrupt_foreign_keys_and_clock_fail_closed(tmp_path):
    now = [1000.0]
    store = AccountStore(tmp_path / "accounts", clock=lambda: now[0])
    store.create_user("alice", PASSWORD)
    token, _ = store.login("alice", PASSWORD)
    now[0] = float("nan")
    with error_code("account_store_failed", 503):
        store.authenticate(token)
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE sessions SET user_id='missing-account'")
    with error_code("account_store_failed", 503):
        AccountStore(store.root)


def test_eight_char_password_minimum_and_self_service_password_and_session_management(tmp_path):
    now = [1000.0]
    store = AccountStore(tmp_path / "accounts", clock=lambda: now[0])
    with error_code("invalid_password", 400):
        store.create_user("shortpw", "1234567")
    alice = store.create_user("alice", "12345678")
    assert alice.username == "alice"

    token1, _ = store.login("alice", "12345678")
    token2, _ = store.login("alice", "12345678")
    token3, _ = store.login("alice", "12345678")
    assert store.active_session_count(alice.id) == 3

    revoked = store.revoke_other_sessions(alice.id, token2)
    assert revoked == 2
    assert store.active_session_count(alice.id) == 1
    assert store.authenticate(token1) is None
    assert store.authenticate(token2) == alice
    assert store.authenticate(token3) is None

    token4, _ = store.login("alice", "12345678")
    assert store.active_session_count(alice.id) == 2

    with error_code("invalid_credentials", 401):
        store.change_password(alice.id, "wrongpass", "newpass88", keep_token=token2)
    with error_code("invalid_password", 400):
        store.change_password(alice.id, "12345678", "short7!", keep_token=token2)

    revoked_pw = store.change_password(alice.id, "12345678", "newpass88", keep_token=token2)
    assert revoked_pw == 1
    assert store.authenticate(token2) == alice
    assert store.authenticate(token4) is None
    with error_code("invalid_credentials", 401):
        store.login("alice", "12345678")
    assert store.login("alice", "newpass88")[1] == alice


def test_email_alias_login_shares_identity_rate_limit_and_migrates_legacy_db(tmp_path):
    now = [1000.0]
    root = tmp_path / "accounts"
    store = AccountStore(root, clock=lambda: now[0])
    alice = store.create_user("alice", PASSWORD, email="Alice@Example.COM")
    assert alice.email == "alice@example.com"
    assert alice.public() == {
        "id": alice.id,
        "username": "alice",
        "role": "user",
        "enabled": True,
        "email": "alice@example.com",
    }

    with error_code("email_exists", 409):
        store.create_user("bob", OTHER_PASSWORD, email="alice@example.com")
    for bad_email in ("", "not-an-email", "a@b", " alice@example.com", "中文@example.com"):
        with error_code("invalid_email", 400):
            store.create_user("charlie", OTHER_PASSWORD, email=bad_email)

    tok_user, acc_user = store.login("alice", PASSWORD)
    tok_email, acc_email = store.login("ALICE@EXAMPLE.COM", PASSWORD)
    assert acc_user == alice
    assert acc_email == alice
    assert store.authenticate(tok_user) == alice
    assert store.authenticate(tok_email) == alice

    # Rate limit is shared across username and email identifiers for the same account.
    for _ in range(3):
        with error_code("invalid_credentials", 401):
            store.login("alice@example.com", "wrong password")
    for _ in range(2):
        with error_code("invalid_credentials", 401):
            store.login("alice", "wrong password")
    with error_code("login_rate_limited", 429):
        store.login("alice@example.com", PASSWORD)
    with error_code("login_rate_limited", 429):
        store.login("alice", PASSWORD)

    store.reset_password(alice.id, OTHER_PASSWORD)
    _, acc_after_reset = store.login("alice@example.com", OTHER_PASSWORD)
    assert acc_after_reset == alice

    bob = store.create_user("bob", PASSWORD)
    assert "email" not in bob.public()
    with error_code("email_exists", 409):
        store.set_email(bob.id, "alice@example.com")
    bob = store.set_email(bob.id, "Bob.User@Example.com")
    assert bob.email == "bob.user@example.com"
    assert store.login("bob.user@example.com", PASSWORD)[1] == bob
    bob = store.set_email(bob.id, None)
    assert bob.email is None and "email" not in bob.public()
    with error_code("invalid_credentials", 401):
        store.login("bob.user@example.com", PASSWORD)

    # Legacy DB without an email column migrates cleanly without losing existing users.
    legacy_root = tmp_path / "legacy"
    legacy_root.mkdir(mode=0o700)
    legacy_db = legacy_root / "accounts.sqlite3"
    legacy_db.touch(mode=0o600)
    with sqlite3.connect(legacy_db) as db:
        db.execute("""
            CREATE TABLE accounts (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
                enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
                salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                scrypt_n INTEGER NOT NULL,
                scrypt_r INTEGER NOT NULL,
                scrypt_p INTEGER NOT NULL
            )
            """)
    migrated = AccountStore(legacy_root)
    user = migrated.create_user("legacy_user", PASSWORD, email="legacy@example.com")
    assert migrated.login("legacy@example.com", PASSWORD)[1] == user


def test_q19_session_terminal_metadata_and_single_device_revocation(tmp_path):
    from app.research_web.multiuser.accounts import parse_user_agent_device

    assert parse_user_agent_device(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
    ) == ("iPhone · Safari", "mobile")
    assert parse_user_agent_device(
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ) == ("macOS · Chrome", "desktop")

    now = [2000.0]
    store = AccountStore(tmp_path / "accounts", clock=lambda: now[0])
    hyj = store.create_user("huangyongjia", PASSWORD)
    admin = store.create_user("admin", OTHER_PASSWORD, "admin")

    tok_mini, _ = store.login(
        "huangyongjia",
        PASSWORD,
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15",
    )
    now[0] += 10
    tok_mbp, _ = store.login(
        "huangyongjia",
        PASSWORD,
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0.0.0 Safari/537.36",
    )
    now[0] += 10
    tok_iphone, _ = store.login(
        "huangyongjia",
        PASSWORD,
        user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Mobile/15E148 Safari/604.1",
    )
    tok_admin, _ = store.login("admin", OTHER_PASSWORD)

    sessions = store.list_sessions(hyj.id, current_token=tok_iphone)
    assert len(sessions) == 3
    labels = {item["device_label"] for item in sessions}
    assert {"iPhone · Safari", "macOS · Chrome", "macOS · Safari"} == labels
    current = [item for item in sessions if item["is_current"]]
    assert len(current) == 1 and current[0]["device_label"] == "iPhone · Safari"

    # Current session cannot be revoked via revoke_session.
    with error_code("cannot_revoke_current_session", 409):
        store.revoke_session(hyj.id, current[0]["session_id"], current_token=tok_iphone)

    # Admin cannot revoke huangyongjia's session via own-session revocation.
    mini_row = next(item for item in sessions if item["device_label"] == "macOS · Safari")
    with error_code("session_not_found", 404):
        store.revoke_session(admin.id, mini_row["session_id"], current_token=tok_admin)

    # huangyongjia revokes only Mac mini browser session; MBP & iPhone stay logged in.
    assert store.revoke_session(hyj.id, mini_row["session_id"], current_token=tok_iphone) is True
    assert store.authenticate(tok_mini) is None
    assert store.authenticate(tok_mbp) == hyj
    assert store.authenticate(tok_iphone) == hyj
    assert len(store.list_sessions(hyj.id, current_token=tok_iphone)) == 2


def test_touch_session_lazily_backfills_legacy_unknown_device(tmp_path):
    store = AccountStore(tmp_path / "server")
    user = store.create_user("legacy_ua_user", PASSWORD, "user")
    token, _ = store.login("legacy_ua_user", PASSWORD)  # no UA -> unknown legacy session

    before = store.list_sessions(user.id, current_token=token)
    assert len(before) == 1
    assert before[0]["device_label"] == "未知设备 · 浏览器"
    assert before[0]["device_type"] == "unknown"

    # First touch with real Chrome on macOS UA backfills device_label/device_type even within 60s.
    store.touch_session(
        token,
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0.0.0 Safari/537.36",
    )
    after = store.list_sessions(user.id, current_token=token)
    assert after[0]["device_label"] == "macOS · Chrome"
    assert after[0]["device_type"] == "desktop"

    # Subsequent touch with a different UA must NOT overwrite an already-known label.
    store.touch_session(
        token,
        min_interval=0.0,
        user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Mobile/15E148 Safari/604.1",
    )
    final = store.list_sessions(user.id, current_token=token)
    assert final[0]["device_label"] == "macOS · Chrome"
    assert final[0]["device_type"] == "desktop"


@dataclass(frozen=True)
class Asset:
    key: str
    kind: str
    size: int


@dataclass(frozen=True)
class Inventory:
    tenant_id: str
    scope: str
    day: date
    assets: tuple
    cache_budget: int | None = None


@pytest.fixture
def case(monkeypatch):
    monkeypatch.setattr(quota, "_scan_directory_bytes", lambda *args: pytest.fail("scan"))
    user = Account("a", "private", "admin", True)
    accounts = SimpleNamespace(get_user=Mock(return_value=user))
    pool = SimpleNamespace(root=Path("/server"))
    day = date(2026, 12, 23)
    grant = Grant(
        "a", pool.root / "users/a", "space", "vol", "v1", "rev", day, frozenset({(day, "x")})
    )
    authorize = Mock(return_value=grant)
    row = Inventory("a", grant.scope, day, (Asset("x", "original", 7),))
    sample = Sample(row, 1, 7, True)
    pub = Publication(grant, 2**40, sample)
    store = {"a": pub}
    model = SimpleNamespace(
        Inventory=Inventory,
        Asset=Asset,
        RetentionSource=lambda current, history: (current, history),
    )
    read = inventory_reader(accounts, pool, authorize, store, model)
    return SimpleNamespace(**locals())


@pytest.mark.asyncio
async def test_inventory_read(case):
    for _ in range(2):
        assert await case.read("a") == (case.row, ())
    assert case.store == {"a": case.pub} and case.authorize.call_count == 4
    case.store.clear()
    with pytest.raises(RuntimeError):
        await case.read("a")


@pytest.mark.asyncio
async def test_inventory_revoke(case):
    for user in (
        replace(case.user, role="user"),
        replace(case.user, enabled=False),
        replace(case.user, id="b"),
    ):
        case.accounts.get_user.side_effect = [case.user, user]
        with pytest.raises(PermissionError):
            await case.read("a")
    case.accounts.get_user.side_effect = None
    for field in ("workspace", "volume", "revision", "version", "user_id", "root"):
        case.authorize.side_effect = [case.grant, replace(case.grant, **{field: "other"})]
        with pytest.raises(PermissionError):
            await case.read("a")


@pytest.mark.asyncio
async def test_inventory_incomplete(case):
    for sample in (
        replace(case.sample, complete=1),
        replace(case.sample, count=True),
        replace(case.sample, total_bytes=8),
        replace(case.sample, inventory=replace(case.row, assets=()), count=0, total_bytes=0),
        replace(
            case.sample,
            inventory=replace(case.row, assets=case.row.assets * 2),
            count=2,
            total_bytes=14,
        ),
    ):
        case.store["a"] = replace(case.pub, current=sample)
        with pytest.raises(RuntimeError):
            await case.read("a")


@pytest.mark.asyncio
async def test_inventory_history(case):
    old = replace(case.row, day=case.row.day - timedelta(days=7))
    history = (replace(case.sample, inventory=old),)
    case.store["a"] = replace(case.pub, history=history)
    with pytest.raises(PermissionError):
        await case.read("a")
    grant = replace(
        case.grant, history_days=frozenset({old.day}), objects=case.grant.objects | {(old.day, "x")}
    )
    case.authorize.return_value = grant
    case.store["a"] = replace(case.pub, grant=grant, history=history)
    assert await case.read("a") == (case.row, (old,))
    case.store["a"] = replace(case.store["a"], history=history * 2)
    with pytest.raises(RuntimeError):
        await case.read("a")


@pytest.mark.asyncio
async def test_inventory_expiry(case):
    for expiry in (0, True, float("nan"), float("inf")):
        case.store["a"] = replace(case.pub, expires_at=expiry)
        with pytest.raises(RuntimeError):
            await case.read("a")
    case.store["a"] = case.pub

    def rotate(uid):
        case.store[uid] = replace(case.pub)
        return case.grant

    case.authorize.side_effect = rotate
    with pytest.raises(RuntimeError):
        await case.read("a")


@pytest.mark.asyncio
async def test_inventory_scope(case):
    for row in (
        replace(case.row, tenant_id="b"),
        replace(case.row, scope="other"),
        replace(case.row, assets=(Asset("y", "original", 7),)),
    ):
        case.store["a"] = replace(case.pub, current=replace(case.sample, inventory=row))
        with pytest.raises(PermissionError):
            await case.read("a")
    case.pool.root = Path("/other")
    case.store["a"] = case.pub
    with pytest.raises(PermissionError):
        await case.read("a")


@pytest.mark.asyncio
async def test_inventory_confirmed_empty(case):
    grant = replace(case.grant, objects=frozenset())
    row = replace(case.row, assets=())
    sample = Sample(row, 0, 0, True)
    case.authorize.return_value = grant
    case.store["a"] = replace(case.pub, grant=grant, current=sample)
    assert await case.read("a") == (row, ())
    old = replace(row, day=row.day - timedelta(days=7))
    case.store["a"] = replace(case.store["a"], history=(Sample(old, 0, 0, True),))
    with pytest.raises(PermissionError):
        await case.read("a")
