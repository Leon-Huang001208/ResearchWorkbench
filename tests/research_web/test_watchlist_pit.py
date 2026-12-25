from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.research_web.asset_scope import AssetRef
from app.research_web.datahub.warehouse import WarehouseBinding
from app.research_web.market_store import (
    Batch,
    DatasetIdentity,
    Fact,
    InMemoryMarketStore,
    MarketStoreError,
    MarketStoreService,
    RawOriginal,
    StoreScope,
)
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.watchlist_pit import StockPick, WatchlistPIT
from app.research_web.multiuser.watchlist_runs import RunKey, WatchlistRuns
from app.research_web.shared_watchlists import SharedWatchlistsError, SharedWatchlistsStore


@pytest.fixture
def case(tmp_path):
    a = AccountStore(tmp_path / "server")
    actor = a.create_user("alice", "synthetic-alice-123").id
    a.update_user_governance(actor, user_group="team")
    token, _ = a.login("alice", "synthetic-alice-123")
    pools = SharedWatchlistsStore(a.root / "shared")
    symbol = "000001.SZ"
    pool = pools.create_watchlist(
        name="demo", symbols=[symbol, "600519.SH"], target_groups=["team"]
    )["id"]
    args = (token, actor, pool, RunKey(purpose="report", execution_id="job"))
    runs = WatchlistRuns(a, pools)
    runs.run(*args, freeze=True)
    t = datetime(2025, 1, 6, 8, tzinfo=UTC)
    pick = StockPick(symbol=symbol, day=t.date(), as_of=t)
    scope = StoreScope(actor, "personal", "wind", "a" * 64)
    ds = DatasetIdentity("market_bars", symbol, "CN", "daily", "CNY/share", "none", "raw", "b" * 64)
    backend = InMemoryMarketStore(emit_events=False)
    state = SimpleNamespace(
        args=args,
        pick=pick,
        pools=pools,
        accounts=a,
        scope=scope,
        ds=ds,
        backend=backend,
        allowed=True,
        actions={"read", "export"},
        ref=AssetRef(
            scope="security", security_id="sec-1", reference_version="v1", match_status="matched"
        ),
        ctx=WarehouseBinding(actor, scope, ds, (t.date(),), lambda *_: None),
    )
    service = MarketStoreService(
        backend, lambda who, s, op: who == actor and s == state.scope and op in state.actions
    )
    state.service = service

    def create(*, resolve=None, binding=None):
        return WatchlistPIT(
            WatchlistRuns(a, pools),
            service,
            authorize=lambda *_: state.allowed,
            resolve=resolve
            or (
                lambda who, space, code, cutoff: (
                    state.ref if (who, space, code, cutoff) == (actor, "team", symbol, t) else None
                )
            ),
            binding=binding or (lambda *_: state.ctx),
        )

    state.create = create

    def commit(delta, value, *, target_scope=None, target_ds=None):
        raw = RawOriginal(str(value).encode())
        stamp = t + timedelta(seconds=delta)
        fact = Fact("close", t.date(), "daily", str(value), stamp, stamp, str(value), raw.sha256)
        backend.commit_batch(
            target_scope or state.scope, target_ds or state.ds, Batch((fact,), (raw,))
        )

    state.commit = commit
    return state


def test_reopen_uses_original_member_and_only_known_revision(case):
    c = case
    c.commit(-1, 10)
    pin = c.create().select(*c.args, c.pick)
    c.pools.update_watchlist(c.args[2], symbols=["600519.SH"])
    c.commit(1, 20)
    assert c.create().select(*c.args, c.pick) == pin
    result = c.create().resume(*c.args, pin)
    assert result.as_of == c.pick.as_of.isoformat()
    assert result.rows == [
        {
            "asset": "000001.SZ",
            "date": "2025-01-06",
            "period": "daily",
            "adjustment": "none",
            "close": 10,
        }
    ]
    assert result.raw and result.metadata["historical_point_in_time"]


def test_no_latest_or_partial_fallback(case):
    c = case
    pin = c.create().select(*c.args, c.pick)
    c.commit(1, 20)
    with pytest.raises(SharedWatchlistsError, match="stock_pit_unavailable"):
        c.create().resume(*c.args, pin)


def test_pin_not_transferable_or_replaceable(case):
    c = case
    pin = c.create().select(*c.args, c.pick)
    c.ref = c.ref.model_copy(update={"reference_version": "v2"})
    with pytest.raises(SharedWatchlistsError, match="selection_conflict"):
        c.create().select(*c.args, c.pick)
    with pytest.raises(SharedWatchlistsError, match="selection_conflict"):
        c.create().resume(*c.args, pin)
    c.ref = AssetRef(scope="security")
    with pytest.raises(SharedWatchlistsError, match="asset_identity_pending"):
        c.create().resume(*c.args, pin)
    with pytest.raises(SharedWatchlistsError, match="login_required"):
        c.create().resume(c.args[0], "other", *c.args[2:], pin)
    with pytest.raises(SharedWatchlistsError, match="run_not_found"):
        c.create().resume(*c.args[:3], RunKey(purpose="experiment", execution_id="job"), pin)


def test_invalid_selection_and_broken_recovery(case):
    c = case
    for change in (
        {"symbol": "600000.SH"},
        {"as_of": datetime(2024, 1, 1, tzinfo=UTC)},
        {"as_of": datetime(2025, 1, 6)},
        {"as_of": datetime(2099, 1, 1, tzinfo=UTC)},
    ):
        with pytest.raises(SharedWatchlistsError, match="invalid_stock_pick"):
            c.create().select(*c.args, c.pick.model_copy(update=change))
    pin = c.create().select(*c.args, c.pick)
    path = next(c.pools.root.glob("stock-*.json"))
    path.write_text("{")
    with pytest.raises(SharedWatchlistsError, match="selection_unavailable"):
        c.create().resume(*c.args, pin)
    path.unlink()
    with pytest.raises(SharedWatchlistsError, match="selection_unavailable"):
        c.create().resume(*c.args, pin)
    assert not path.exists()


@pytest.mark.parametrize("revoked", ["pool", "execution", "read", "export", "reference"])
def test_revocation_during_read(case, revoked):
    c = case
    c.commit(-1, 10)
    pin = c.create().select(*c.args, c.pick)

    def revoke(_):
        if revoked == "pool":
            c.accounts.update_user_governance(c.args[1], user_group="other")
        elif revoked == "execution":
            c.allowed = False
        elif revoked == "reference":
            c.ref = None
        else:
            c.actions.remove(revoked)
        return {}

    c.ctx = replace(c.ctx, source_metadata=revoke)
    with pytest.raises(
        (SharedWatchlistsError, MarketStoreError),
        match="watchlist_not_found|execution_denied|warehouse_access_denied|asset_identity_pending",
    ):
        c.create().resume(*c.args, pin)


def test_same_execution_id_reselection_conflict_and_drift(case):
    c = case
    c.commit(-1, 10)
    pin = c.create().select(*c.args, c.pick)

    # 1. Re-selecting a different member symbol under the same execution_id fails closed
    other_symbol = "600519.SH"
    other_pick = c.pick.model_copy(update={"symbol": other_symbol})
    other_ds = replace(c.ds, asset=other_symbol)
    other_ctx = replace(c.ctx, dataset=other_ds)
    other_ref = AssetRef(
        scope="security", security_id="sec-2", reference_version="v1", match_status="matched"
    )
    pit_other_symbol = c.create(
        resolve=lambda who, space, code, cutoff: (other_ref if code == other_symbol else c.ref),
        binding=lambda actor, ref, code, day, cutoff: (
            other_ctx if code == other_symbol else c.ctx
        ),
    )
    with pytest.raises(SharedWatchlistsError, match="selection_conflict") as exc:
        pit_other_symbol.select(*c.args, other_pick)
    assert exc.value.status == 409

    # 2. Re-selecting the same symbol with a drifted as_of timestamp under the same execution_id fails closed
    earlier_pick = c.pick.model_copy(update={"as_of": c.pick.as_of - timedelta(minutes=5)})
    pit_any_cutoff = c.create(
        resolve=lambda who, space, code, cutoff: c.ref if code == c.pick.symbol else None
    )
    with pytest.raises(SharedWatchlistsError, match="selection_conflict") as exc2:
        pit_any_cutoff.select(*c.args, earlier_pick)
    assert exc2.value.status == 409

    # 3. First writer remains intact on disk and resume() still reproduces the original pick
    resumed = c.create().resume(*c.args, pin)
    assert resumed.rows == [
        {
            "asset": "000001.SZ",
            "date": "2025-01-06",
            "period": "daily",
            "adjustment": "none",
            "close": 10,
        }
    ]


def test_dataset_drift_rejection(case):
    c = case
    c.commit(-1, 10)
    pin = c.create().select(*c.args, c.pick)

    # 1. Semantic/version drift in DatasetIdentity before read is rejected with 409 selection_conflict
    drifted_ds = replace(c.ds, semantic_digest="c" * 64)
    c.ctx = replace(c.ctx, dataset=drifted_ds)
    with pytest.raises(SharedWatchlistsError, match="selection_conflict") as exc:
        c.create().resume(*c.args, pin)
    assert exc.value.status == 409

    # 2. Scope config digest drift before read is rejected with 409 selection_conflict
    drifted_scope = replace(c.scope, config_digest="d" * 64)
    c.scope = drifted_scope
    c.ctx = replace(c.ctx, scope=drifted_scope, dataset=c.ds)
    with pytest.raises(SharedWatchlistsError, match="selection_conflict") as exc2:
        c.create().resume(*c.args, pin)
    assert exc2.value.status == 409

    # 3. Structural dataset binding drift (e.g. non-raw adjustment) is rejected with 409 stock_binding_mismatch
    c.scope = StoreScope(c.args[1], "personal", "wind", "a" * 64)
    bad_ds = replace(c.ds, adjustment="qfq")
    c.ctx = replace(c.ctx, scope=c.scope, dataset=bad_ds)
    with pytest.raises(SharedWatchlistsError, match="stock_binding_mismatch") as exc3:
        c.create().resume(*c.args, pin)
    assert exc3.value.status == 409

    # 4. Mid-read dataset drift (between bridge.read and post-read pin recheck) fails closed with 409 selection_conflict
    original_ctx = WarehouseBinding(c.args[1], c.scope, c.ds, (c.pick.day,), lambda *_: None)

    def drift_during_read(_):
        c.ctx = replace(original_ctx, dataset=drifted_ds)
        return {}

    c.ctx = replace(original_ctx, source_metadata=drift_during_read)
    with pytest.raises(SharedWatchlistsError, match="selection_conflict") as exc4:
        c.create().resume(*c.args, pin)
    assert exc4.value.status == 409
