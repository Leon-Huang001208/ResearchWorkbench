"""R17 multi-domain query planner, dry-run cost estimator, singleflight & 12-resource scheduler."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import math
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar
from uuid import uuid4

from core.observability import get_logger

log = get_logger(__name__)

T = TypeVar("T")

ResourceType = Literal[
    "stock_kline",
    "stock_quote",
    "financials",
    "announcements",
    "research_reports",
    "macro",
    "funds",
    "bonds",
    "derivatives",
    "news",
    "warehouse_write",
    "compute_analytics",
]

RESOURCES_12: tuple[ResourceType, ...] = (
    "stock_kline",
    "stock_quote",
    "financials",
    "announcements",
    "research_reports",
    "macro",
    "funds",
    "bonds",
    "derivatives",
    "news",
    "warehouse_write",
    "compute_analytics",
)

PriorityLane = Literal["interactive", "scheduled", "backfill"]
LANE_RANK: dict[PriorityLane, int] = {
    "interactive": 0,
    "scheduled": 1,
    "backfill": 2,
}

# Canonical mapping from business query domain to default (resource_type, tool_id, rows/symbol/day, ms/call)
DOMAIN_SPEC_TABLE: dict[str, dict[str, Any]] = {
    "equity": {
        "resource_type": "stock_kline",
        "tool_id": "get_stock_kline",
        "rows_per_symbol_per_day": 1.0,
        "symbols_per_call": 50,
        "ms_per_call": 120,
        "kb_per_row": 0.18,
        "depends_on": (),
    },
    "quote": {
        "resource_type": "stock_quote",
        "tool_id": "get_stock_quote",
        "rows_per_symbol_per_day": 0.05,
        "symbols_per_call": 100,
        "ms_per_call": 60,
        "kb_per_row": 0.12,
        "depends_on": (),
    },
    "macro": {
        "resource_type": "macro",
        "tool_id": "get_economic_series",
        "rows_per_symbol_per_day": 0.04,
        "symbols_per_call": 20,
        "ms_per_call": 150,
        "kb_per_row": 0.10,
        "depends_on": (),
    },
    "financials": {
        "resource_type": "financials",
        "tool_id": "get_stock_financials",
        "rows_per_symbol_per_day": 0.02,
        "symbols_per_call": 25,
        "ms_per_call": 240,
        "kb_per_row": 0.45,
        "depends_on": ("equity",),
    },
    "announcements": {
        "resource_type": "announcements",
        "tool_id": "search_announcements",
        "rows_per_symbol_per_day": 0.03,
        "symbols_per_call": 20,
        "ms_per_call": 200,
        "kb_per_row": 0.80,
        "depends_on": ("equity",),
    },
    "research_reports": {
        "resource_type": "research_reports",
        "tool_id": "search_research_reports",
        "rows_per_symbol_per_day": 0.015,
        "symbols_per_call": 20,
        "ms_per_call": 220,
        "kb_per_row": 1.20,
        "depends_on": ("equity",),
    },
    "funds": {
        "resource_type": "funds",
        "tool_id": "get_fund_kline",
        "rows_per_symbol_per_day": 1.0,
        "symbols_per_call": 50,
        "ms_per_call": 110,
        "kb_per_row": 0.16,
        "depends_on": (),
    },
    "bonds": {
        "resource_type": "bonds",
        "tool_id": "get_bond_market_data",
        "rows_per_symbol_per_day": 0.8,
        "symbols_per_call": 40,
        "ms_per_call": 140,
        "kb_per_row": 0.22,
        "depends_on": (),
    },
    "derivatives": {
        "resource_type": "derivatives",
        "tool_id": "get_futures_kline",
        "rows_per_symbol_per_day": 1.0,
        "symbols_per_call": 30,
        "ms_per_call": 160,
        "kb_per_row": 0.20,
        "depends_on": (),
    },
    "news": {
        "resource_type": "news",
        "tool_id": "get_financial_news",
        "rows_per_symbol_per_day": 0.05,
        "symbols_per_call": 25,
        "ms_per_call": 130,
        "kb_per_row": 0.65,
        "depends_on": (),
    },
    "warehouse_write": {
        "resource_type": "warehouse_write",
        "tool_id": "warehouse_commit",
        "rows_per_symbol_per_day": 0.5,
        "symbols_per_call": 200,
        "ms_per_call": 90,
        "kb_per_row": 0.15,
        "depends_on": ("equity", "financials"),
    },
    "analytics": {
        "resource_type": "compute_analytics",
        "tool_id": "compute_cross_domain_analytics",
        "rows_per_symbol_per_day": 0.2,
        "symbols_per_call": 250,
        "ms_per_call": 300,
        "kb_per_row": 0.25,
        "depends_on": ("equity", "financials", "macro", "announcements"),
    },
}


class QuerySchedulerError(ValueError):
    """Structured error raised by R17 planner, cost estimator, or 12-resource scheduler."""

    def __init__(self, message: str, code: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def plan_multi_domain_query(
    domains: list[str],
    *,
    custom_dependencies: dict[str, list[str]] | None = None,
    symbols: list[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Decompose a multi-domain research request into a topologically ordered execution DAG."""
    if not domains:
        raise QuerySchedulerError("At least one domain is required", "empty_domains", 422)

    normalized_domains: list[str] = []
    for raw in domains:
        dom = raw.strip().lower()
        if dom not in DOMAIN_SPEC_TABLE:
            raise QuerySchedulerError(f"Unsupported domain: {raw}", "unsupported_domain", 422)
        if dom not in normalized_domains:
            normalized_domains.append(dom)

    domain_set = set(normalized_domains)
    deps_map: dict[str, list[str]] = {}
    for dom in normalized_domains:
        natural = [d for d in DOMAIN_SPEC_TABLE[dom]["depends_on"] if d in domain_set and d != dom]
        explicit = [
            d.strip().lower()
            for d in (custom_dependencies or {}).get(dom, [])
            if d.strip().lower() in domain_set and d.strip().lower() != dom
        ]
        deps_map[dom] = sorted(set(natural) | set(explicit))

    # Kahn topological sort with explicit layer assignment
    in_degree = {dom: len(deps_map[dom]) for dom in normalized_domains}
    dependents: dict[str, list[str]] = {dom: [] for dom in normalized_domains}
    for dom, deps in deps_map.items():
        for dep in deps:
            dependents[dep].append(dom)

    layer_index: dict[str, int] = {}
    ordered: list[str] = []
    ready = deque(sorted(dom for dom, deg in in_degree.items() if deg == 0))
    for dom in ready:
        layer_index[dom] = 0

    while ready:
        current = ready.popleft()
        ordered.append(current)
        for nxt in sorted(dependents[current]):
            in_degree[nxt] -= 1
            layer_index[nxt] = max(layer_index.get(nxt, 0), layer_index[current] + 1)
            if in_degree[nxt] == 0:
                ready.append(nxt)

    if len(ordered) != len(normalized_domains):
        raise QuerySchedulerError(
            "Cyclic dependency detected in multi-domain query plan", "cyclic_query_plan", 422
        )

    waves: dict[int, list[str]] = {}
    nodes: list[dict[str, Any]] = []
    for dom in ordered:
        spec = DOMAIN_SPEC_TABLE[dom]
        layer = layer_index[dom]
        node_id = f"step_{dom}"
        waves.setdefault(layer, []).append(node_id)
        nodes.append(
            {
                "node_id": node_id,
                "domain": dom,
                "resource_type": spec["resource_type"],
                "tool_id": spec["tool_id"],
                "depends_on": [f"step_{d}" for d in deps_map[dom]],
                "execution_layer": layer,
            }
        )

    for node in nodes:
        node["parallelizable"] = len(waves[node["execution_layer"]]) > 1

    return {
        "plan_id": f"plan-{uuid4().hex[:12]}",
        "domains": normalized_domains,
        "symbol_count": len(symbols) if symbols else 0,
        "date_range": {"start_date": start_date, "end_date": end_date},
        "total_nodes": len(nodes),
        "total_layers": len(waves),
        "waves": [{"layer": k, "node_ids": waves[k]} for k in sorted(waves)],
        "nodes": nodes,
    }


def estimate_query_cost(
    *,
    domains: list[str],
    symbol_count: int = 10,
    lookback_days: int = 252,
    local_cache_hit_ratio: float = 0.0,
    cost_per_api_call_cny: float = 0.002,
    contract_remaining_calls: int = 10000,
    max_auto_rows: int = 500_000,
    max_auto_api_calls: int = 500,
    max_auto_duration_ms: int = 30_000,
    max_auto_cost_cny: float = 10.0,
) -> dict[str, Any]:
    """Pure dry-run cost estimator (zero upstream fetches, zero backfill side effects)."""
    if not domains:
        raise QuerySchedulerError("At least one domain is required", "empty_domains", 422)
    if symbol_count < 1 or lookback_days < 1:
        raise QuerySchedulerError(
            "symbol_count and lookback_days must be >= 1", "invalid_query_scope", 422
        )
    if not (0.0 <= local_cache_hit_ratio <= 1.0):
        raise QuerySchedulerError(
            "local_cache_hit_ratio must be in [0.0, 1.0]", "invalid_cache_ratio", 422
        )
    if contract_remaining_calls < 0:
        raise QuerySchedulerError(
            "contract_remaining_calls must be >= 0", "invalid_contract_quota", 422
        )

    total_rows = 0
    total_api_calls = 0
    total_duration_ms = 0
    total_download_kb = 0.0
    per_domain: list[dict[str, Any]] = []

    external_fraction = 1.0 - local_cache_hit_ratio
    for raw in domains:
        dom = raw.strip().lower()
        if dom not in DOMAIN_SPEC_TABLE:
            raise QuerySchedulerError(f"Unsupported domain: {raw}", "unsupported_domain", 422)
        spec = DOMAIN_SPEC_TABLE[dom]
        effective_symbols = 1 if dom == "macro" else symbol_count
        rows = max(1, round(effective_symbols * lookback_days * spec["rows_per_symbol_per_day"]))
        raw_calls = max(1, math.ceil(effective_symbols / spec["symbols_per_call"])) * max(
            1, math.ceil(lookback_days / 365)
        )
        external_calls = (
            0 if external_fraction == 0 else max(1, math.ceil(raw_calls * external_fraction))
        )
        local_ms = max(10, round(rows * 0.02))
        ext_ms = external_calls * int(spec["ms_per_call"])
        dur_ms = local_ms + ext_ms
        dl_kb = round(rows * external_fraction * float(spec["kb_per_row"]), 2)

        total_rows += rows
        total_api_calls += external_calls
        total_duration_ms += dur_ms
        total_download_kb += dl_kb
        per_domain.append(
            {
                "domain": dom,
                "resource_type": spec["resource_type"],
                "estimated_rows": rows,
                "estimated_api_calls": external_calls,
                "estimated_duration_ms": dur_ms,
            }
        )

    estimated_cost_cny = round(total_api_calls * cost_per_api_call_cny, 4)
    quota_impact_ratio = (
        round(total_api_calls / contract_remaining_calls, 4)
        if contract_remaining_calls > 0
        else (1.0 if total_api_calls > 0 else 0.0)
    )

    approval_reasons: list[str] = []
    if total_rows > max_auto_rows:
        approval_reasons.append("estimated_rows_exceeds_auto_limit")
    if total_api_calls > max_auto_api_calls:
        approval_reasons.append("estimated_api_calls_exceeds_auto_limit")
    if total_duration_ms > max_auto_duration_ms:
        approval_reasons.append("estimated_duration_exceeds_auto_limit")
    if estimated_cost_cny > max_auto_cost_cny:
        approval_reasons.append("estimated_cost_exceeds_auto_limit")
    if total_api_calls > contract_remaining_calls:
        approval_reasons.append("exceeds_remaining_contract_quota")

    return {
        "dry_run": True,
        "upstream_fetches_executed": 0,
        "estimated_rows": total_rows,
        "estimated_api_calls": total_api_calls,
        "estimated_duration_ms": total_duration_ms,
        "estimated_download_mb": round(total_download_kb / 1024.0, 4),
        "estimated_cost_cny": estimated_cost_cny,
        "local_reuse_ratio": round(local_cache_hit_ratio, 4),
        "quota_impact_ratio": quota_impact_ratio,
        "approval_required": bool(approval_reasons),
        "approval_reasons": approval_reasons,
        "uncertainty_band": {"low_multiplier": 0.75, "high_multiplier": 1.35},
        "per_domain": per_domain,
    }


def build_singleflight_key(
    *,
    tenant_id: str,
    permission_scope: str,
    tool_id: str,
    tool_version: str,
    parameters: dict[str, Any],
    source_constraint: str | None = None,
) -> str:
    """Build a permission-isolated canonical coalescing key."""
    canonical = json.dumps(
        {
            "tenant_id": tenant_id,
            "permission_scope": permission_scope,
            "source_constraint": source_constraint or "",
            "tool_id": tool_id,
            "tool_version": tool_version,
            "parameters": parameters,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class _InFlightCall:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.result: Any = None
        self.error: BaseException | None = None
        self.waiters = 1


class SingleflightCoalescer:
    """Concurrency-safe singleflight deduplicator returning immutable deep-copied results."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight: dict[str, _InFlightCall] = {}
        self._async_inflight: dict[str, asyncio.Future[Any]] = {}
        self._upstream_executions = 0
        self._coalesced_hits = 0

    def execute_sync(self, key: str, fn: Callable[[], T]) -> T:
        """Deduplicate concurrent synchronous callers sharing the same key."""
        with self._lock:
            existing = self._inflight.get(key)
            if existing is not None:
                existing.waiters += 1
                self._coalesced_hits += 1
                is_leader = False
                flight = existing
            else:
                flight = _InFlightCall()
                self._inflight[key] = flight
                self._upstream_executions += 1
                is_leader = True

        if not is_leader:
            flight.event.wait()
            if flight.error is not None:
                raise flight.error
            return copy.deepcopy(flight.result)

        try:
            value = fn()
            flight.result = copy.deepcopy(value)
            return copy.deepcopy(flight.result)
        except BaseException as exc:
            flight.error = exc
            raise
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            flight.event.set()

    async def execute_async(self, key: str, fn: Callable[[], Awaitable[T]]) -> T:
        """Deduplicate concurrent asyncio callers sharing the same key."""
        loop = asyncio.get_running_loop()
        with self._lock:
            existing = self._async_inflight.get(key)
            if existing is not None:
                self._coalesced_hits += 1
                is_leader = False
                fut = existing
            else:
                fut = loop.create_future()
                self._async_inflight[key] = fut
                self._upstream_executions += 1
                is_leader = True

        if not is_leader:
            result = await asyncio.shield(fut)
            return copy.deepcopy(result)

        try:
            value = await fn()
            frozen = copy.deepcopy(value)
            if not fut.done():
                fut.set_result(frozen)
            return copy.deepcopy(frozen)
        except BaseException as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            with self._lock:
                self._async_inflight.pop(key, None)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "upstream_executions": self._upstream_executions,
                "coalesced_hits": self._coalesced_hits,
                "dedup_saved": self._coalesced_hits,
                "active_sync_flights": len(self._inflight),
                "active_async_flights": len(self._async_inflight),
            }


@dataclass
class VendorContractQuota:
    """Contract-level call ceiling for a vendor/contract pair."""

    vendor_id: str
    contract_id: str
    daily_call_limit: int
    used_calls: int = 0
    reserved_interactive_calls: int = 0

    def remaining_total(self) -> int:
        return max(0, self.daily_call_limit - self.used_calls)

    def available_for_lane(self, lane: PriorityLane) -> int:
        rem = self.remaining_total()
        if lane == "interactive":
            return rem
        return max(0, rem - self.reserved_interactive_calls)

    def to_dict(self) -> dict[str, Any]:
        return {
            "vendor_id": self.vendor_id,
            "contract_id": self.contract_id,
            "daily_call_limit": self.daily_call_limit,
            "used_calls": self.used_calls,
            "remaining_total_calls": self.remaining_total(),
            "reserved_interactive_calls": self.reserved_interactive_calls,
            "available_for_non_interactive": self.available_for_lane("scheduled"),
        }


@dataclass
class ScheduledTask:
    """Unit of work queued in the 12-resource unified scheduler."""

    task_id: str
    resource_type: ResourceType
    lane: PriorityLane
    vendor_id: str | None
    estimated_calls: int
    enqueued_at: float
    description: str = ""
    state: Literal["queued", "running", "completed", "cancelled"] = "queued"
    effective_lane: PriorityLane = "interactive"
    age_promoted: bool = False
    started_at: float | None = None
    completed_at: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class UnifiedResourceScheduler:
    """12-resource scheduler with priority lanes, anti-starvation age-promotion & contract quotas."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        scheduled_promote_after_s: float = 30.0,
        backfill_promote_to_scheduled_s: float = 60.0,
        backfill_promote_to_interactive_s: float = 120.0,
        default_resource_concurrency: int = 4,
    ) -> None:
        self._clock = clock or time.monotonic
        self._scheduled_promote_after_s = float(scheduled_promote_after_s)
        self._backfill_promote_to_scheduled_s = float(backfill_promote_to_scheduled_s)
        self._backfill_promote_to_interactive_s = float(backfill_promote_to_interactive_s)
        self._lock = threading.RLock()
        self._resource_limits: dict[ResourceType, int] = {
            r: default_resource_concurrency for r in RESOURCES_12
        }
        self._active_by_resource: dict[ResourceType, set[str]] = {r: set() for r in RESOURCES_12}
        self._quotas: dict[str, VendorContractQuota] = {}
        self._queue: list[ScheduledTask] = []
        self._tasks: dict[str, ScheduledTask] = {}
        self.singleflight = SingleflightCoalescer()

    def configure_resource_limit(
        self, resource_type: ResourceType, max_concurrency: int
    ) -> dict[str, Any]:
        if resource_type not in self._resource_limits:
            raise QuerySchedulerError(
                f"Unknown resource_type: {resource_type}", "invalid_resource_type", 422
            )
        if max_concurrency < 1:
            raise QuerySchedulerError("max_concurrency must be >= 1", "invalid_concurrency", 422)
        with self._lock:
            self._resource_limits[resource_type] = int(max_concurrency)
            return {"resource_type": resource_type, "max_concurrency": int(max_concurrency)}

    def configure_contract_quota(
        self,
        vendor_id: str,
        *,
        contract_id: str,
        daily_call_limit: int,
        reserved_interactive_calls: int = 0,
        used_calls: int = 0,
    ) -> dict[str, Any]:
        if daily_call_limit < 0 or reserved_interactive_calls < 0 or used_calls < 0:
            raise QuerySchedulerError("Quota values must be non-negative", "invalid_quota", 422)
        if reserved_interactive_calls > daily_call_limit:
            raise QuerySchedulerError(
                "reserved_interactive_calls cannot exceed daily_call_limit",
                "invalid_quota",
                422,
            )
        with self._lock:
            quota = VendorContractQuota(
                vendor_id=vendor_id,
                contract_id=contract_id,
                daily_call_limit=int(daily_call_limit),
                used_calls=int(used_calls),
                reserved_interactive_calls=int(reserved_interactive_calls),
            )
            self._quotas[vendor_id] = quota
            return quota.to_dict()

    def _effective_lane(self, task: ScheduledTask, now: float) -> tuple[PriorityLane, bool]:
        age = max(0.0, now - task.enqueued_at)
        if task.lane == "interactive":
            return "interactive", False
        if task.lane == "scheduled":
            if age >= self._scheduled_promote_after_s:
                return "interactive", True
            return "scheduled", False
        # backfill lane
        if age >= self._backfill_promote_to_interactive_s:
            return "interactive", True
        if age >= self._backfill_promote_to_scheduled_s:
            return "scheduled", True
        return "backfill", False

    def submit_task(
        self,
        *,
        resource_type: ResourceType,
        lane: PriorityLane = "interactive",
        vendor_id: str | None = None,
        estimated_calls: int = 1,
        description: str = "",
        now: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if resource_type not in self._resource_limits:
            raise QuerySchedulerError(
                f"Unsupported resource_type '{resource_type}' (must be one of 12 canonical resources)",
                "invalid_resource_type",
                422,
            )
        if lane not in LANE_RANK:
            raise QuerySchedulerError(f"Unsupported lane: {lane}", "invalid_lane", 422)
        if estimated_calls < 0:
            raise QuerySchedulerError(
                "estimated_calls must be >= 0", "invalid_estimated_calls", 422
            )

        with self._lock:
            if vendor_id and vendor_id in self._quotas:
                quota = self._quotas[vendor_id]
                available = quota.available_for_lane(lane)
                if estimated_calls > available:
                    log.warning(
                        "scheduler_contract_quota_exceeded",
                        vendor_id=vendor_id,
                        lane=lane,
                        estimated_calls=estimated_calls,
                        available=available,
                    )
                    raise QuerySchedulerError(
                        f"Vendor '{vendor_id}' contract quota exceeded for lane '{lane}' "
                        f"(requested={estimated_calls}, available={available})",
                        "contract_quota_exceeded",
                        429,
                    )

            ts = float(now) if now is not None else self._clock()
            task = ScheduledTask(
                task_id=f"task-{uuid4().hex[:12]}",
                resource_type=resource_type,
                lane=lane,
                vendor_id=vendor_id,
                estimated_calls=int(estimated_calls),
                enqueued_at=ts,
                description=description,
                effective_lane=lane,
                metadata=dict(metadata or {}),
            )
            self._queue.append(task)
            self._tasks[task.task_id] = task
            return task.to_dict()

    def dequeue_next(self, *, now: float | None = None) -> dict[str, Any] | None:
        """Select and dispatch the highest-priority eligible task with anti-starvation promotion."""
        with self._lock:
            ts = float(now) if now is not None else self._clock()
            candidates: list[tuple[tuple[int, float, str], ScheduledTask, PriorityLane, bool]] = []

            for task in self._queue:
                if task.state != "queued":
                    continue
                if (
                    len(self._active_by_resource[task.resource_type])
                    >= self._resource_limits[task.resource_type]
                ):
                    continue
                eff_lane, promoted = self._effective_lane(task, ts)
                # Enforce hard contract quota ceiling at dispatch time too.
                if task.vendor_id and task.vendor_id in self._quotas:
                    quota = self._quotas[task.vendor_id]
                    if task.estimated_calls > quota.available_for_lane(eff_lane):
                        continue
                # Anti-starvation: among same effective lane, older tasks (lower enqueued_at)
                # dispatch strictly first; promoted tasks beat freshly arrived tasks!
                sort_key = (LANE_RANK[eff_lane], task.enqueued_at, task.task_id)
                candidates.append((sort_key, task, eff_lane, promoted))

            if not candidates:
                return None

            candidates.sort(key=lambda item: item[0])
            _, chosen, eff_lane, promoted = candidates[0]
            self._queue.remove(chosen)
            chosen.state = "running"
            chosen.effective_lane = eff_lane
            chosen.age_promoted = promoted
            chosen.started_at = ts
            self._active_by_resource[chosen.resource_type].add(chosen.task_id)
            if chosen.vendor_id and chosen.vendor_id in self._quotas:
                self._quotas[chosen.vendor_id].used_calls += chosen.estimated_calls

            log.info(
                "scheduler_task_dispatched",
                task_id=chosen.task_id,
                resource_type=chosen.resource_type,
                original_lane=chosen.lane,
                effective_lane=eff_lane,
                age_promoted=promoted,
            )
            return chosen.to_dict()

    def complete_task(self, task_id: str, *, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise QuerySchedulerError(f"Unknown task_id: {task_id}", "task_not_found", 404)
            if task.state == "running":
                self._active_by_resource[task.resource_type].discard(task_id)
            elif task.state == "queued" and task in self._queue:
                self._queue.remove(task)
            task.state = "completed"
            task.completed_at = float(now) if now is not None else self._clock()
            return task.to_dict()

    def snapshot_status(self, *, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            ts = float(now) if now is not None else self._clock()
            queued_views: list[dict[str, Any]] = []
            for task in self._queue:
                eff_lane, promoted = self._effective_lane(task, ts)
                view = task.to_dict()
                view["effective_lane"] = eff_lane
                view["age_promoted"] = promoted
                view["wait_seconds"] = round(max(0.0, ts - task.enqueued_at), 3)
                queued_views.append(view)
            return {
                "resources": {
                    r: {
                        "max_concurrency": self._resource_limits[r],
                        "active_count": len(self._active_by_resource[r]),
                        "queued_count": sum(1 for t in self._queue if t.resource_type == r),
                    }
                    for r in RESOURCES_12
                },
                "resource_count": len(RESOURCES_12),
                "queued_tasks": queued_views,
                "active_task_count": sum(len(s) for s in self._active_by_resource.values()),
                "contract_quotas": {k: v.to_dict() for k, v in self._quotas.items()},
                "singleflight": self.singleflight.stats(),
                "observed_at": datetime.now(UTC).isoformat(),
            }
