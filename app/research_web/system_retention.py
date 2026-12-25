"""Read-only retention estimates over fresh, authorized observations."""

from dataclasses import dataclass
from datetime import date, timedelta

from core.observability import get_logger

log = get_logger(__name__)
CATEGORIES = (
    "attachments",
    "datasets",
    "artifacts",
    "report_projects",
    "report_workflows",
    "logs",
    "dsh_source",
)
WAREHOUSE = ("originals_bytes", "partitions_bytes", "catalog_bytes", "staging_bytes")


@dataclass(frozen=True)
class Asset:
    key: str
    kind: str
    size: int
    owner_verified: bool = False
    unreferenced: bool = False
    idle: bool = False
    completed: bool = False
    rebuildable: bool = False
    policy_allows: bool = False


@dataclass(frozen=True)
class Inventory:
    tenant_id: str
    scope: str
    day: date
    assets: tuple[Asset, ...]
    cache_budget: int | None = None


@dataclass(frozen=True)
class RetentionSource:
    current: Inventory
    history: tuple[Inventory, ...] = ()
    operations: dict | None = None
    disk_usage: dict | None = None


def _bytes(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("invalid_storage_size")
    return value


def _total(inventory):
    keys = set()
    total = 0
    for asset in inventory.assets:
        if not asset.key.strip() or asset.key in keys:
            raise ValueError("ambiguous_asset")
        keys.add(asset.key)
        total += _bytes(asset.size)
    return _bytes(total)


def _estimates(source):
    categories = {}
    operations = source.operations
    if operations is not None:
        if operations.get("read_only") is not True:
            raise ValueError("invalid_projection")
        for row in operations["categories"]:
            key = row["id"]
            if key in categories:
                raise ValueError("duplicate_category")
            if key in CATEGORIES:
                categories[key] = _bytes(row["bytes"])
    warehouse = None
    if source.disk_usage:
        warehouse = {key: _bytes(source.disk_usage[key]) for key in WAREHOUSE}
        if sum(warehouse.values()) != _bytes(source.disk_usage["total_bytes"]):
            raise ValueError("inconsistent_usage")
    return {"operations": categories, "warehouse": warehouse}


def _eligible(asset):
    return asset.kind in ("temporary", "cache", "index") and all(
        flag is True
        for flag in (
            asset.owner_verified,
            asset.unreferenced,
            asset.idle,
            asset.completed,
            asset.rebuildable,
            asset.policy_allows,
        )
    )


def retention_preview(user_id: str, source: RetentionSource) -> dict:
    current = source.current
    if (
        not user_id.strip()
        or not current.scope.strip()
        or any(
            row.tenant_id != user_id or row.scope != current.scope
            for row in (current, *source.history)
        )
    ):
        log.warning("system_retention_scope_denied")
        raise PermissionError("scope_denied")
    total = _total(current)
    history = {}
    for row in source.history:
        if row.day >= current.day or row.day in history:
            raise ValueError("ambiguous_history")
        history[row.day] = _total(row)
    growth = {}
    for days in (7, 30, 90):
        previous = history.get(current.day - timedelta(days=days))
        growth[str(days)] = None if previous is None else total - previous
    cache = sum(a.size for a in current.assets if a.kind == "cache")
    excess = None if current.cache_budget is None else max(0, cache - _bytes(current.cache_budget))
    eligible = [a for a in current.assets if _eligible(a)]
    temporary = sum(a.size for a in eligible if a.kind == "temporary")
    review = sum(a.size for a in eligible if a.kind == "index" or (a.kind == "cache" and excess))
    return {
        "read_only": True,
        "inventory_bytes": total,
        "growth_bytes": growth,
        "temporary_candidate_bytes": temporary,
        "review_bytes": review,
        "protected_bytes": total - temporary - review,
        "cache_excess_bytes": excess,
        "estimates": _estimates(source),
    }
