"""Read an authorized monthly fact and prove it is the same revision DataHub validated."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable
from datetime import date, datetime
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

from core.observability import get_logger

from ..datahub.monthly_facts import (
    MonthlyReadinessBinding,
    ReadCancelled,
    authorized_identity,
    read_monthly_fact,
)
from ..datahub.rsi_monthly_store import DB_FILENAME, RsiMonthlyStore

log = get_logger(__name__)


class RsiDataBindings(NamedTuple):
    """Default Host callbacks for original and migration-target monthly facts."""

    rsi_data_binding: Callable[[str, str], Any]
    rsi_target_binding: Callable[[str, str, str], Any]


def month_end(period: str) -> date:
    first = date.fromisoformat(period + "-01")
    return first.replace(day=monthrange(first.year, first.month)[1])


def _persistent_store(store) -> RsiMonthlyStore | None:
    """Return a cached SQLite monthly store only when its DB file already exists.

    Never auto-creates databases or auto-ingests datasets on read/startup.
    """
    existing = getattr(store, "_rsi_monthly_store", None)
    if isinstance(existing, RsiMonthlyStore):
        if existing.db_path.is_file():
            return existing
        return None
    root = getattr(store, "root", None)
    if root is None:
        return None
    db_path = Path(root) / DB_FILENAME
    if not db_path.is_file():
        return None
    monthly = RsiMonthlyStore(Path(root), db_path=db_path)
    try:
        store._rsi_monthly_store = monthly
    except (AttributeError, TypeError):
        pass
    return monthly


def _resolve_persistent(store, owner: str, field: str, target_market: str | None, market_hint=None):
    monthly = _persistent_store(store)
    if monthly is None:
        return None
    return monthly.resolve_binding(
        owner, field, target_market=target_market, market_hint=market_hint
    )


def build_default_rsi_data_bindings(store) -> RsiDataBindings:
    """Build default persistent SQLite monthly binding resolvers for `service.py` wiring.

    Does not create DB files or auto-ingest data on startup. Resolves bindings only
    when an operator has explicitly created `<store.root>/rsi_monthly_facts.sqlite3`
    and granted an account-scoped binding.
    """

    def resolve_original(owner: str, field: str):
        return _resolve_persistent(store, owner, field, target_market=None)

    def resolve_target(owner: str, field: str, target_market: str):
        return _resolve_persistent(store, owner, field, target_market=target_market)

    return RsiDataBindings(
        rsi_data_binding=resolve_original,
        rsi_target_binding=resolve_target,
    )


def _binding(store, owner, field, daily_host, target_market, *, market_hint=None):
    # Explicit Host registrations (including test monkeypatches) take priority.
    # Fall back to the persistent SQLite monthly store before daily_host.
    # Never turn a JSON field, source preference or unrelated daily close into a reader.
    if target_market is not None:
        resolve = getattr(store, "rsi_target_binding", None)
        reader = resolve(owner, field, target_market) if callable(resolve) else None
        if reader is None:
            reader = _resolve_persistent(store, owner, field, target_market=target_market)
    else:
        resolve = getattr(store, "rsi_data_binding", None)
        reader = resolve(owner, field) if callable(resolve) else None
        if reader is None:
            reader = _resolve_persistent(
                store, owner, field, target_market=None, market_hint=market_hint
            )
        if reader is None and daily_host is not None:
            reader = daily_host.reader()
    return reader


def can_read(store, owner, result, *, daily_host=None) -> bool:
    """Reauthorize each distinct dataset before showing a stored snapshot."""
    try:
        target = result.get("target_market")
        market_hint = result.get("input_market") or (result.get("data_rule") or {}).get("market")
        for row in result["fields"]:
            keys = {
                (p["scope_key"], p["dataset_key"])
                for p in row["points"]
                if p["status"] == "ready" or "dataset_key" in p
            }
            if keys:
                reader = _binding(
                    store, owner, row["field"], daily_host, target, market_hint=market_hint
                )
                if reader is None:
                    return False
                identity = authorized_identity(reader, owner, target)
                if keys == {identity}:
                    continue
                if (
                    isinstance(reader, MonthlyReadinessBinding)
                    and isinstance(reader.monthly_store, RsiMonthlyStore)
                    and reader.monthly_store.can_read_scope_keys(
                        owner, reader, row["field"], keys, target
                    )
                ):
                    continue
                return False
        return True
    except ReadCancelled:
        raise
    except Exception:  # noqa: BLE001 - Host failures must not disclose cached facts.
        log.warning("rsi_data_access_unverified")
        return False


def readiness(
    store,
    owner,
    field,
    period,
    as_of: datetime,
    *,
    daily_host=None,
    target_market=None,
    require_realtime: bool = False,
) -> dict:
    """Single-period Host callback. No network, fallback interpolation or writes."""
    try:
        target = month_end(period)
    except (ValueError, TypeError):
        log.warning("rsi_period_invalid")
        return {"status": "blocked", "reason": "reader_failed"}
    resolve = partial(_binding, store, owner, field, daily_host, target_market)
    return read_monthly_fact(
        resolve,
        owner,
        field,
        target,
        as_of,
        target_market=target_market,
        require_realtime=require_realtime,
    )
