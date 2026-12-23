from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.research_web.multiuser import quota
from app.research_web.multiuser.accounts import Account
from app.research_web.multiuser.system_inventory import Grant, Publication, Sample, inventory_reader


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
async def test_read(case):
    for _ in range(2):
        assert await case.read("a") == (case.row, ())
    assert case.store == {"a": case.pub} and case.authorize.call_count == 4
    case.store.clear()
    with pytest.raises(RuntimeError):
        await case.read("a")


@pytest.mark.asyncio
async def test_revoke(case):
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
async def test_incomplete(case):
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
async def test_history(case):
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
async def test_expiry(case):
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
async def test_scope(case):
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
async def test_confirmed_empty(case):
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
