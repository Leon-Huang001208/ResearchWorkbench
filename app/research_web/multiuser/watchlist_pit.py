"""Server-only selection from an existing team run. Never create a run on recovery."""

import json
from datetime import UTC, date, datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict

from core.observability import get_logger

from ..asset_scope import AssetRef
from ..datahub.contracts import BusinessQuery, is_concrete_source
from ..datahub.providers import cn_stock_identity
from ..datahub.warehouse import WarehouseBinding, WarehouseBridge
from ..shared_watchlists import SharedWatchlistsError
from .watchlist_runs import RunKey, WatchlistRuns, _digest, _publish

log = get_logger(__name__)


class StockPick(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    symbol: str
    day: date
    as_of: datetime


class WatchlistPIT:
    """Bind only trusted host callbacks. The gateway session never leaves WatchlistRuns."""

    def __init__(self, runs: WatchlistRuns, store, *, authorize, resolve, binding):
        self.runs, self.store = runs, store
        self.authorize, self.resolve, self.binding = authorize, resolve, binding

    def _context(self, token, actor, pool_id, key, pick):
        run = self.runs.run(token, actor, pool_id, key, freeze=False)
        if self.authorize(actor, pool_id, key) is not True:
            raise SharedWatchlistsError("execution_denied", 403)
        if (
            pick.symbol not in {item["symbol"] for item in run["symbols"]}
            or pick.as_of.utcoffset() is None
            or pick.as_of.timestamp() > run["frozen_at"]
            or pick.as_of > datetime.now(UTC)
            or pick.day > pick.as_of.astimezone(timezone(timedelta(hours=8))).date()
        ):
            raise SharedWatchlistsError("invalid_stock_pick", 422)
        cutoff = pick.as_of.astimezone(UTC)
        ref = self.resolve(actor, run["space_id"], pick.symbol, cutoff)
        if (
            not isinstance(ref, AssetRef)
            or ref.scope != "security"
            or ref.match_status != "matched"
        ):
            raise SharedWatchlistsError("asset_identity_pending", 409)
        ctx = self.binding(actor, ref, pick.symbol, pick.day, cutoff)
        if not isinstance(ctx, WarehouseBinding) or ctx.actor != actor:
            raise SharedWatchlistsError("stock_binding_denied", 403)
        ds = ctx.dataset
        if (
            not is_concrete_source(ctx.scope.source)
            or ctx.expected_dates != (pick.day,)
            or (ds.capability, ds.asset, ds.market, ds.frequency, ds.adjustment)
            != ("market_bars", pick.symbol, "CN", "daily", "none")
        ):
            raise SharedWatchlistsError("stock_binding_mismatch", 409)
        day = pick.day.isoformat()
        try:
            query = BusinessQuery(
                capability="market_bars",
                source=ctx.scope.source,
                parameters={
                    "asset": pick.symbol,
                    "asset_type": "stock",
                    "start_date": day,
                    "end_date": day,
                    "frequency": "daily",
                    "adjustment": "none",
                },
                purpose="backtest",
                as_of=cutoff,
                required_semantics="cn_stock_daily_cny_share_v1",
            )
        except ValueError as exc:
            raise SharedWatchlistsError("invalid_stock_pick", 422) from exc
        if cn_stock_identity(pick.symbol) != pick.symbol:
            raise SharedWatchlistsError("invalid_stock_pick", 422)
        self.store.require_read_access(actor, ctx.scope)
        self.store.require_export_access(actor, ctx.scope)
        pin = {
            "run": _digest(run),
            "pick": StockPick(symbol=pick.symbol, day=pick.day, as_of=cutoff).model_dump(
                mode="json"
            ),
            "asset_ref": ref.model_dump(mode="json"),
            "scope": ctx.scope.key,
            "dataset": ds.key,
        }
        return pin, ctx, query

    def select(self, token, actor, pool_id, key: RunKey, pick: StockPick):
        """First writer wins. Return an opaque digest for the execution owner to persist."""
        pin, _, _ = self._context(token, actor, pool_id, key, pick)
        path = self._path(actor, pool_id, key)
        try:
            _publish(path, pin)
        except OSError as exc:
            log.error("watchlist_selection_write_failed")
            raise SharedWatchlistsError("selection_unavailable", 503) from exc
        digest = _digest(pin)
        self._load(path, digest)
        return digest

    def _path(self, actor, pool_id, key):
        identity = _digest(["team", actor, pool_id, key.model_dump()])
        return self.runs.pools.root / f"stock-{identity}.json"

    @staticmethod
    def _load(path, digest):
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
                raise ValueError("invalid_selection_file")
            pin = json.loads(path.read_bytes())
            if _digest(pin) != digest:
                raise SharedWatchlistsError("selection_conflict", 409)
            return StockPick.model_validate_json(json.dumps(pin["pick"]))
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            log.warning("watchlist_selection_unavailable")
            raise SharedWatchlistsError("selection_unavailable", 503) from exc

    def resume(self, token, actor, pool_id, key: RunKey, digest: str):
        """Recover only from the trusted execution digest and the original membership."""
        args = (token, actor, pool_id, key)
        self.runs.run(*args, freeze=False)
        if self.authorize(actor, pool_id, key) is not True:
            raise SharedWatchlistsError("execution_denied", 403)
        path = self._path(actor, pool_id, key)
        pick = self._load(path, digest)
        pin, ctx, query = self._context(*args, pick)
        if _digest(pin) != digest:
            raise SharedWatchlistsError("selection_conflict", 409)
        bridge = WarehouseBridge(self.store, lambda *_: ctx)
        result = bridge.read(query, ctx.scope.source, ctx.scope.config_digest)
        if not result or result.status != "complete" or not result.rows:
            raise SharedWatchlistsError("stock_pit_unavailable", 409)
        self._load(path, digest)
        if _digest(self._context(*args, pick)[0]) != digest:
            raise SharedWatchlistsError("selection_conflict", 409)
        return result
