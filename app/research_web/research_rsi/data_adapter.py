"""Read an authorized monthly fact and prove it is the same revision DataHub validated."""

from calendar import monthrange
from datetime import date, datetime
from functools import partial

from core.observability import get_logger

from ..datahub.monthly_facts import ReadCancelled, authorized_identity, read_monthly_fact

log = get_logger(__name__)


def month_end(period: str) -> date:
    first = date.fromisoformat(period + "-01")
    return first.replace(day=monthrange(first.year, first.month)[1])


def _binding(store, owner, field, daily_host, target_market):
    # Explicit Host registrations can supply monthly datasets. Never turn a JSON
    # field, source preference or an unrelated daily close into a reader.
    if target_market is not None:
        resolve = getattr(store, "rsi_target_binding", None)
        reader = resolve(owner, field, target_market) if callable(resolve) else None
    else:
        resolve = getattr(store, "rsi_data_binding", None)
        reader = resolve(owner, field) if callable(resolve) else None
        if reader is None and daily_host is not None:
            reader = daily_host.reader()
    return reader


def can_read(store, owner, result, *, daily_host=None) -> bool:
    """Reauthorize each distinct dataset before showing a stored snapshot."""
    try:
        for row in result["fields"]:
            keys = {
                (p["scope_key"], p["dataset_key"])
                for p in row["points"]
                if p["status"] == "ready" or "dataset_key" in p
            }
            if keys:
                target = result.get("target_market")
                reader = _binding(store, owner, row["field"], daily_host, target)
                if reader is None or keys != {authorized_identity(reader, owner, target)}:
                    return False
        return True
    except ReadCancelled:
        raise
    except Exception:  # noqa: BLE001 - Host failures must not disclose cached facts.
        log.warning("rsi_data_access_unverified")
        return False


def readiness(
    store, owner, field, period, as_of: datetime, *, daily_host=None, target_market=None
) -> dict:
    """Single-period Host callback. No network, fallback interpolation or writes."""
    try:
        target = month_end(period)
    except (ValueError, TypeError):
        log.warning("rsi_period_invalid")
        return {"status": "blocked", "reason": "reader_failed"}
    resolve = partial(_binding, store, owner, field, daily_host, target_market)
    return read_monthly_fact(resolve, owner, field, target, as_of, target_market=target_market)
