"""Request-scoped stock valuation for the authenticated gateway. No broker or store."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from threading import Lock
from types import MappingProxyType

from core.observability import get_logger

log = get_logger(__name__)
VALUATION_FIELDS = ("close", "pe_ttm", "pb", "pb_mrq", "ps_ttm", "total_shares")
_DATASET = "stock_valuation"
_WIND_FIELDS = frozenset({"close", "pe_ttm", "pb"})


@dataclass(frozen=True)
class SharedSnapshot:
    symbol: str
    dataset: str
    data_date: str
    collected_at: str
    source: str
    values: Mapping[str, int | float | None]


@dataclass(frozen=True)
class SharedGrant:
    """One server-approved publication per user/security, never built from an HTTP body."""

    user_id: str
    symbol: str
    dataset: str
    data_date: str
    fields: frozenset[str]
    expires_at: datetime
    snapshot: SharedSnapshot | None


class ValuationPilot:
    """Process-local approvals. Only the embedding server can publish or revoke."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._shared: dict[tuple[str, str], SharedGrant] = {}
        self._personal: dict[tuple[str, str], tuple[datetime, object]] = {}

    def publish(self, grant: SharedGrant) -> None:
        """Freeze only approved synthetic scalars. Replacement requires explicit withdrawal."""
        grant = replace(grant, fields=frozenset(grant.fields))
        projection = shared_valuation(grant.user_id, grant.symbol, grants=(grant,))
        if projection["status"] == "denied":
            raise ValueError("invalid_valuation_publication")
        if grant.snapshot is not None:
            values = {field: projection["fields"][field]["value"] for field in grant.fields}
            grant = replace(
                grant, snapshot=replace(grant.snapshot, values=MappingProxyType(values))
            )
        key = (grant.user_id, grant.symbol)
        with self._lock:
            if key in self._shared:
                raise ValueError("duplicate_valuation_publication")
            self._shared[key] = grant

    def revoke_shared(self, user_id: str, symbol: str) -> None:
        with self._lock:
            self._shared.pop((user_id, symbol), None)

    def read_shared(self, user_id: str, symbol: str) -> dict:
        with self._lock:
            grant = self._shared.get((user_id, symbol))
            return shared_valuation(user_id, symbol, grants=(grant,) if grant else ())

    def allow_personal(self, user_id: str, grant_id: str, expires_at: datetime) -> None:
        if not user_id or not grant_id or expires_at.utcoffset() is None:
            raise ValueError("invalid_personal_valuation_approval")
        with self._lock:
            # Renewal must never reactivate work claimed under a previous approval.
            self._personal[user_id, grant_id] = (expires_at.astimezone(UTC), object())

    def revoke_personal(self, user_id: str, grant_id: str) -> None:
        with self._lock:
            self._personal.pop((user_id, grant_id), None)

    def has_personal(self, user_id: str) -> bool:
        with self._lock:
            now = datetime.now(UTC)
            return any(
                uid == user_id and expiry > now for (uid, _), (expiry, _) in self._personal.items()
            )

    def personal_binding(self, user_id: str, grant_id: str) -> object | None:
        with self._lock:
            approval = self._personal.get((user_id, grant_id))
            return approval[1] if approval and approval[0] > datetime.now(UTC) else None

    def permits_personal(self, user_id: str, grant_id: str) -> bool:
        return self.personal_binding(user_id, grant_id) is not None


def _check_symbol(symbol: str) -> None:
    # Match the reviewed stock-only families without loading a broker or supplier.
    if not isinstance(symbol, str) or not re.fullmatch(
        r"6[0-9]{5}\.SH|(?:00|30)[0-9]{4}\.SZ", symbol
    ):
        raise ValueError("invalid_valuation_symbol")


def _date_valid(day: object) -> bool:
    if not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        return False
    try:
        date.fromisoformat(day)
    except ValueError:
        return False
    return True


def _timestamp_valid(stamp: object) -> bool:
    if not isinstance(stamp, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-5][0-9])",
        stamp,
    ):
        return False
    try:
        datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return True


def _numeric(value: object) -> bool:
    # Browser numbers must be finite and integers must survive JSON conversion exactly.
    return (type(value) is int and abs(value) < 2**53) or (
        type(value) is float and math.isfinite(value)
    )


def _empty(status: str) -> dict:
    return {"status": status, "value": None}


def shared_valuation(user_id: str, symbol: str, *, grants: Iterable[SharedGrant] = ()) -> dict:
    """Read exactly one matching publication. No inferred grants or combining snapshots."""
    _check_symbol(symbol)
    denied: dict = {
        "symbol": symbol,
        "mode": "shared",
        "status": "denied",
        "source": None,
        "data_date": None,
        "collected_at": None,
        "fields": {field: _empty("denied") for field in VALUATION_FIELDS},
    }
    matches = [
        g for g in grants if g.user_id == user_id and g.symbol == symbol and g.dataset == _DATASET
    ]
    if not user_id or len(matches) != 1:
        return denied
    grant = matches[0]
    if (
        not grant.fields
        or not grant.fields.issubset(VALUATION_FIELDS)
        or not _date_valid(grant.data_date)
        or grant.expires_at.utcoffset() is None
    ):
        log.warning("valuation_publication_invalid")
        return denied
    snapshot = grant.snapshot
    expired = grant.expires_at <= datetime.now(UTC)
    if snapshot is not None and (
        snapshot.dataset != _DATASET
        or snapshot.symbol != symbol
        or snapshot.data_date != grant.data_date
        or not _timestamp_valid(snapshot.collected_at)
        or snapshot.source != "synthetic"
    ):
        log.warning("valuation_publication_mismatch")
        return denied
    if expired or snapshot is None:
        status = "expired" if expired else "missing"
        return {
            **denied,
            "status": status,
            "fields": {
                field: _empty(status if field in grant.fields else "denied")
                for field in VALUATION_FIELDS
            },
        }
    fields = denied["fields"]
    for field in grant.fields:
        value = snapshot.values.get(field)
        fields[field] = {"status": "ok", "value": value} if _numeric(value) else _empty("missing")
    return {
        "symbol": symbol,
        "mode": "shared",
        "source": snapshot.source,
        "data_date": snapshot.data_date,
        "collected_at": snapshot.collected_at,
        "status": "ok" if any(v["status"] == "ok" for v in fields.values()) else "missing",
        "fields": fields,
    }


def personal_query(symbol: str, source: str) -> dict:
    """Only the explicit single-source bridge capability can execute this query."""
    _check_symbol(symbol)
    if source != "wind":
        raise ValueError("invalid_valuation_source")
    return {
        "capability": "personal_valuation",
        "symbol": symbol,
        "source": source,
        "fields": list(VALUATION_FIELDS),
    }


def personal_valuation(symbol: str, source: str, result: object) -> dict:
    """Validate the entire assistant response and reconstruct only approved scalar fields."""
    personal_query(symbol, source)
    if (
        not isinstance(result, dict)
        or result.keys() != {"data_date", "collected_at", "fields"}
        or (result["data_date"] is not None and not _date_valid(result["data_date"]))
        or not _timestamp_valid(result["collected_at"])
        or not isinstance(result["fields"], dict)
        or result["fields"].keys() - VALUATION_FIELDS
    ):
        log.warning("valuation_bridge_contract_invalid")
        raise ValueError("invalid_bridge_result")
    fields = {field: _empty("missing") for field in VALUATION_FIELDS}
    for field, cell in result["fields"].items():
        if not isinstance(cell, dict) or cell.keys() != {"status", "value"}:
            raise ValueError("invalid_bridge_result")
        status, value = cell["status"], cell["value"]
        if status == "ok" and field in _WIND_FIELDS and _numeric(value):
            fields[field] = {"status": "ok", "value": value}
        elif status in ("unsupported", "denied", "expired", "missing") and value is None:
            fields[field] = _empty(status)
        else:
            raise ValueError("invalid_bridge_result")
    states = {cell["status"] for cell in fields.values()}
    return {
        "symbol": symbol,
        "mode": "personal",
        "source": source,
        "data_date": result["data_date"],
        "collected_at": result["collected_at"],
        "status": next((s for s in ("ok", "expired", "denied") if s in states), "missing"),
        "fields": fields,
    }
