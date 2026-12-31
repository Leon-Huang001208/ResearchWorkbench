"""One in-process DataHub shared by read-only Web and approved native tools."""

import asyncio
import hmac
import json
import re
import time
from dataclasses import replace
from datetime import UTC, date, datetime
from threading import RLock
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from ..market_store import MarketStoreError
from ..store import StoreError
from . import providers
from .broker import resolve
from .catalog import build_catalog
from .connections import MySQLConnectionStore
from .contracts import BusinessQuery, ToolExecutionRequest, is_concrete_source
from .probes import probe_source
from .providers_akshare import CHINA_MACRO_SCHEMA, FUND_FLOW_SCHEMA, SINA_FINANCIAL_SCHEMA
from .providers_baostock import FINANCIAL_SCHEMA as BAOSTOCK_FINANCIAL_SCHEMA
from .providers_baostock_cashflow import CASH_FLOW_SCHEMA
from .providers_bea_archive import SCHEMA as BEA_ARCHIVE_SCHEMA
from .providers_external import (
    EXTERNAL_ENVELOPE_CONTRACT,
    EXTERNAL_ENVELOPES,
    OFFICIAL_NUMERIC,
    SPDR_NUMERIC_CONTRACT,
    official_numeric_contract,
)
from .providers_kapsarc import KAPSARC_NUMERIC_CONTRACT
from .providers_wgc import WGC_DATASETS, WGC_NUMERIC_CONTRACT
from .reliability import (
    TOTAL_DEADLINE,
    CircuitBreaker,
    DataHubHitRateTracker,
    ProviderCircuitBreaker,
    execute,
    failure_code,
)
from .security import load_control
from .snapshots import SYSTEM_SCOPES, Snapshots
from .storage_activity import StorageOperationCancelled, StorageRunner

log = get_logger(__name__)
__all__ = [
    "ASSET_FAMILY_SPECS",
    "CORE_BENCHMARK_INDICES",
    "SYSTEM_SCOPES",
    "BusinessQuery",
    "DataHub",
    "ToolExecutionRequest",
    "classify_asset_symbol",
    "load_control",
    "resolve_benchmark_index",
]
PROBE_TIMEOUT = 15

SAMPLE_BUDGET_BYTES = 32768
SAMPLE_STRING_LIMIT = 16384
LARGE_RESULT_INLINE_ROWS = 200
LARGE_RESULT_INLINE_BYTES = 65536


def summarize_large_result(
    rows: list[dict],
    snapshot_path: str | None = None,
    *,
    max_inline_rows: int = LARGE_RESULT_INLINE_ROWS,
    max_inline_bytes: int = LARGE_RESULT_INLINE_BYTES,
) -> dict[str, Any]:
    """Return full rows when small, or snapshot path + bounded sample when large."""
    encoded_bytes = len(json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8"))
    if len(rows) <= max_inline_rows and encoded_bytes <= max_inline_bytes:
        return {
            "truncated_for_context": False,
            "total_rows": len(rows),
            "encoded_bytes": encoded_bytes,
            "rows": rows,
        }
    columns: list[str] = []
    for row in rows[:5]:
        if isinstance(row, dict):
            for key in row:
                if key not in columns:
                    columns.append(str(key))
    return {
        "truncated_for_context": True,
        "total_rows": len(rows),
        "encoded_bytes": encoded_bytes,
        "columns": columns,
        "snapshot_path": snapshot_path,
        "sample_rows": bounded_sample(rows),
        "hint": (
            "结果集超过上下文内联阈值，已落盘至 DataHub 不可变快照；"
            "请通过 research_run_script 读取 snapshot_path 处理完整数据。"
        ),
    }


def _trim_sample_strings(value: Any, limit: int = SAMPLE_STRING_LIMIT) -> Any:
    if isinstance(value, str):
        return (
            value if len(value) <= limit else value[:limit] + "…（样例截断，完整内容见 rows.json）"
        )
    if isinstance(value, dict):
        return {key: _trim_sample_strings(item, limit) for key, item in value.items()}
    if isinstance(value, list):
        return [_trim_sample_strings(item, limit) for item in value]
    return value


def bounded_sample(rows: list[dict], budget: int = SAMPLE_BUDGET_BYTES) -> list[dict]:
    """Bound the model-facing sample; complete rows stay in rows.json."""

    if budget < 256:
        raise ValueError("sample_budget_invalid")
    kept: list[dict] = []
    for row in rows[:3]:
        candidate = row
        encoded = len(json.dumps(candidate, ensure_ascii=False, default=str).encode())
        if encoded > budget:
            candidate = _trim_sample_strings(row, max(2048, budget // 4))
            encoded = len(json.dumps(candidate, ensure_ascii=False, default=str).encode())
        if encoded > budget:
            candidate = {"truncated": True, "note": "单行样例超过大小上限；完整内容见 rows.json"}
            encoded = len(json.dumps(candidate, ensure_ascii=False).encode())
        if len(json.dumps([*kept, candidate], ensure_ascii=False, default=str).encode()) > budget:
            break
        kept.append(candidate)
    return kept


def _apply_tool_overrides(query: BusinessQuery, overrides: dict[str, Any] | None) -> BusinessQuery:
    if not overrides:
        return query
    values = dict(overrides)
    requested = values.pop("source_override", None)
    if requested is not None:
        if requested == "auto" or query.source not in ("auto", requested) or "source" in values:
            log.info("datahub_tool_source_conflict", capability=query.capability)
            raise StoreError("指定来源与工具固定来源冲突", "data_source_conflict", 400)
        values.update(source=requested, allow_fallback=False)
    if set(values) - {"refresh", "purpose", "quality", "source", "allow_fallback", "as_of"}:
        raise StoreError("业务工具覆盖字段不受支持", "invalid_data_query", 400)
    try:
        return BusinessQuery.model_validate({**query.model_dump(), **values})
    except ValueError as exc:
        raise StoreError("业务工具覆盖字段校验失败", "invalid_data_query", 400) from exc


from core import asset_registry as _asset_registry
from core.asset_registry import (
    ASSET_FAMILY_SPECS,
    CORE_BENCHMARK_INDICES,
    classify_asset_symbol,
    resolve_benchmark_index,
)

from .local_readthrough_mixin import DataHubLocalReadThroughMixin, _valid_gap_response
from .market_session_mixin import DataHubMarketSessionMixin
from .probe_mixin import DataHubProbeMixin
from .weekly_report_mixin import DataHubWeeklyReportMixin


class DataHub(
    DataHubProbeMixin,
    DataHubLocalReadThroughMixin,
    DataHubMarketSessionMixin,
    DataHubWeeklyReportMixin,
):

    def __init__(
        self,
        store,
        *,
        transport=None,
        url=None,
        probe_runner=None,
        probe_ttl_seconds=300,
        max_retained_probes=128,
        monotonic_clock=time.monotonic,
        admission=None,
        warehouse=None,
        local_reader=None,
    ):
        self.store = store
        self.snapshots = Snapshots(store)
        self.connections = MySQLConnectionStore(store.root)
        self.control = load_control(store.root, url)
        self.transport = transport
        self.probe_runner = probe_runner or probe_source
        self.tasks: dict[tuple[str, str], asyncio.Task] = {}
        self.execution_sources: dict[tuple[str, str], set[str]] = {}
        self.execution_commits: dict[tuple[str, str], list[str]] = {}
        self.query_deadlines: dict[tuple[str, str], float] = {}
        self.deadline_calls: set[tuple[str, str]] = set()
        self.authorization_checks: dict[str, dict] = {}
        self.runtime_health = CircuitBreaker(clock=monotonic_clock)
        self.provider_breaker = ProviderCircuitBreaker(
            failure_threshold=5,
            window_seconds=60.0,
            cooldown_seconds=180.0,
            half_open_max_probes=1,
            clock=monotonic_clock,
        )
        self.hit_rate_tracker = DataHubHitRateTracker()
        self._execution_lock = RLock()
        self._execution_health: dict[tuple[str, str, str, str | None], dict] = {}
        # Sync catalog readers run in worker threads alongside the event loop.
        self._probe_lock = RLock()
        self.probe_tasks: dict[str, asyncio.Task] = {}
        self.directory_tasks: set[asyncio.Task] = set()
        self.probes: dict[str, dict] = {}
        self.probe_keys: dict[tuple[str, str, str], str] = {}
        self._probe_waiters: dict[str, int] = {}
        self._probe_completion_order: dict[str, int] = {}
        self._probe_completion_counter = 0
        self._probe_listeners: list[Any] = []
        self.probe_ttl_seconds = max(0.01, float(probe_ttl_seconds))
        self.max_retained_probes = max(1, int(max_retained_probes))
        self._monotonic = monotonic_clock
        self.cache_hits: dict[tuple[str, str], bool] = {}
        self.tool_telemetry: dict[str, dict[str, Any]] = {}
        self.closed = False
        self.admission = admission
        self.warehouse = warehouse
        self.local_reader = local_reader
        self._local_store_bound_digests: dict[tuple[str, str, str], str] = {}
        self.storage_runner = StorageRunner() if warehouse is not None else None

    def _storage(self) -> StorageRunner:
        if self.storage_runner is None:
            log.error("datahub_warehouse_runner_unavailable")
            raise MarketStoreError("warehouse_runner_unavailable")
        return self.storage_runner

    def authenticate(self, value):
        return (
            isinstance(value, str)
            and value.isascii()
            and hmac.compare_digest(value, self.control["token"])
        )

    @staticmethod
    def asset_registry_summary() -> dict[str, Any]:
        """Return the Single Source of Truth asset family & benchmark registry summary."""
        return _asset_registry.registry_summary()

    def reliability_snapshot(self) -> dict[str, Any]:
        """Read-only FinOps local-lake hit rate and provider circuit-breaker snapshot."""
        return {
            "hit_rate": self.hit_rate_tracker.snapshot(),
            "circuit_breakers": self.provider_breaker.snapshot(),
        }

    def admission_catalog(self):
        """Current authority facts without the execution projection being authorized."""
        return build_catalog(
            probes=self._latest_probes(), connection_statuses=self.connections.statuses()
        )

    def catalog(self):
        statuses = self.connections.statuses()
        result = build_catalog(probes=self._latest_probes(), connection_statuses=statuses)
        result["runtime_health"] = self.runtime_health.snapshot()
        execution = self._latest_execution_health()
        sources = {source["id"]: source for source in result["sources"]}
        for source_id, source in sources.items():
            source["execution_evidence"] = execution.get(source_id, [])
        for binding in result.get("bindings", []):
            source_id = binding["source_id"]
            source = sources[source_id]
            readiness = source["readiness"]
            eligible = binding["implemented"] and readiness["allowed"] and readiness["callable"]
            evidence = {
                item["connection_ref"]: item["status"]
                for item in source["execution_evidence"]
                if item["capability"] == binding["capability_id"]
            }
            connections = []
            for ref, configured in self._connection_refs(
                source_id, statuses.get(source_id, readiness)
            ).items():
                status = evidence.get(ref, "unverified") if configured else "unconfigured"
                connections.append(
                    {
                        "connection_ref": ref,
                        "status": status,
                        "available": eligible and status == "success",
                    }
                )
            binding["verification"] = {
                "registered": True,
                "eligible": eligible,
                "available": any(item["available"] for item in connections),
                "connections": connections,
            }
        return result

    def copy_for_upgrade(self, old_sid, new_sid):
        return self.snapshots.copy_for_upgrade(old_sid, new_sid)

    def copy_selected(self, old_sid, new_sid, dataset_ids):
        return self.snapshots.copy_selected(old_sid, new_sid, dataset_ids)

    def list(self, sid):
        return sorted(
            (self.detail(sid, did) for did in self.snapshots.ids(sid)),
            key=lambda row: row["retrieved_at"],
            reverse=True,
        )

    def rows(self, sid, did, offset=0, limit=100):
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 500:
            raise StoreError("资料分页参数非法")
        try:
            values = json.loads(self.snapshots.read(sid, did, "rows.json"))
            return {
                "items": values[offset : offset + limit],
                "offset": offset,
                "limit": limit,
                "total": len(values),
            }
        except ValueError as exc:
            raise StoreError("资料JSON不可读取") from exc

    def short(self, sid, manifest, *, cache_hit=False):
        self.cache_hits[(sid, manifest["dataset_id"])] = cache_hit
        return {
            **manifest,
            "sample": bounded_sample(self.rows(sid, manifest["dataset_id"], 0, 3)["items"]),
            "cache_hit": cache_hit,
            "data_success": manifest.get("provider_metadata", {}).get(
                "quality_accepted", manifest["status"] in {"complete", "snapshot", "empty"}
            ),
        }

    @staticmethod
    def _local_authorization_query(query, source, meta):
        # BaoStock supplies raw bars. The lake computes the adjustment locally.
        adjustment = query.parameters.get("adjustment")
        if (
            source == "baostock"
            and query.capability == "market_bars"
            and adjustment in {"qfq", "hfq"}
            and meta.get("unified_lake_hit") is True
            and meta.get("local_store_dataset_id") == f"unified_lake.bars_daily_raw.{adjustment}"
        ):
            return query.model_copy(
                update={"parameters": {**query.parameters, "adjustment": "none"}}
            )
        return query

    def _authorize_query(
        self,
        sid,
        query,
        *,
        provider=None,
        cached=False,
        authorization_fingerprint=None,
        cached_metadata=None,
        excluded_sources=frozenset(),
        storage_read=False,
        defer_workload_limit=False,
        system_scope=False,
    ):
        if not isinstance(query, BusinessQuery):
            raise StoreError("业务查询合同无效", "invalid_data_query", 400)
        if query.source == "ext_alphadesk":
            # Enforce the same terminal-only scope on cache and receipt hits.
            from .alphadesk_fallback import check_backup

            check_backup(query)
        checked = query
        if cached:
            if not is_concrete_source(provider):
                raise StoreError("缓存来源无法确认", "data_cache_source_unknown", 409)
            if query.source not in ("auto", provider) and not query.allow_fallback:
                raise StoreError("缓存来源与指定来源不符", "data_cache_source_mismatch", 409)
            meta = cached_metadata or {}
            if meta.get("unified_lake_hit") or meta.get("local_store_stitched"):
                sources = meta.get("local_store_sources")
                digests = meta.get("local_source_digests")
                if (
                    not isinstance(sources, list)
                    or not all(is_concrete_source(source) for source in sources)
                    or provider not in sources
                    or not isinstance(digests, dict)
                    or digests.get(provider) != authorization_fingerprint
                ):
                    raise StoreError("历史来源证据不完整", "data_cache_source_unknown", 409)
                for source in sources:
                    if source != provider:
                        self._authorize_query(
                            sid,
                            DataHub._local_authorization_query(query, source, meta),
                            provider=source,
                            cached=True,
                            authorization_fingerprint=digests.get(source),
                            storage_read=True,
                            system_scope=system_scope,
                        )
            checked = DataHub._local_authorization_query(query, provider, meta).model_copy(
                update={"source": provider, "allow_fallback": False}
            )
            if authorization_fingerprint != self.source_configuration_digest(provider):
                raise StoreError("缓存授权版本已变化", "data_cache_authorization_changed", 409)
        skipped = set(excluded_sources)
        scope_denials = {}
        first_scope_error = None
        for _ in range(128):
            try:
                resolution = resolve(
                    checked,
                    probes=self._latest_probes(),
                    connection_statuses=self.connections.statuses(),
                    excluded_sources=frozenset(skipped),
                    storage_read=storage_read,
                    defer_workload_limit=defer_workload_limit or cached,
                )
            except StoreError as exc:
                if (
                    first_scope_error is not None
                    and not excluded_sources
                    and exc.code
                    in {"data_capability_unavailable", "data_capability_not_integrated"}
                ):
                    raise first_scope_error
                raise
            if resolution.provider_id in scope_denials:
                raise first_scope_error
            try:
                if self.admission is not None and not system_scope:
                    self.admission(sid, checked, resolution)
            except StoreError as exc:
                if checked.source != "auto" or exc.code != "data_outside_declared_scope":
                    raise
                first_scope_error = first_scope_error or exc
                skipped.add(resolution.provider_id)
                scope_denials[resolution.provider_id] = exc.code
                log.info("datahub_source_scope_skipped", source=resolution.provider_id)
                continue
            return replace(
                resolution,
                attempted_sources=[
                    (
                        {**item, "reason": scope_denials[item["source"]]}
                        if item["status"] == "skipped" and item["source"] in scope_denials
                        else item
                    )
                    for item in resolution.attempted_sources
                ],
            )
        if first_scope_error is not None:
            raise first_scope_error
        raise StoreError("资料候选准入次数超界", "data_capability_unavailable", 503)

    async def _execute_business(
        self,
        sid,
        call_id,
        query,
        initial,
        *,
        system_scope=False,
        parent_deadline=None,
        gap_dates: frozenset[str] | None = None,
    ):
        """Reauthorize each attempt; explicit fixed-source requests stay fixed."""

        deadline = parent_deadline
        if deadline is None:
            deadline = self.query_deadlines.get((sid, call_id), time.monotonic() + TOTAL_DEADLINE)
        planning = self._can_plan_wind_gaps(query)
        planning_rejections = {}
        wind_plan = None
        if planning:
            subject = query.model_copy(update={"source": "wind", "allow_fallback": False})
            try:
                self._authorize_query(
                    sid, subject, defer_workload_limit=True, system_scope=system_scope
                )
                configuration = self.source_configuration_digest("wind")
                if not self.runtime_health.available(("wind", query.capability, configuration)):
                    raise StoreError("来源当前不可用", "data_capability_unavailable", 503)
                fingerprint = query.fingerprint(include_refresh=True)
                planned = await self._storage().run(
                    self.warehouse.missing_queries, query, "wind", configuration
                )
                if configuration != self.source_configuration_digest(
                    "wind"
                ) or fingerprint != query.fingerprint(include_refresh=True):
                    raise StoreError(
                        "仓库规划期间授权或请求已变化", "data_source_authorization_changed", 409
                    )
                if not planned:
                    self._authorize_query(
                        sid, subject, system_scope=system_scope
                    )  # Full fetch still has its normal cap.
                    raise MarketStoreError("warehouse_plan_invalid")
                gaps = []
                for item in planned:
                    if not isinstance(item, BusinessQuery):
                        raise MarketStoreError("warehouse_plan_invalid")
                    gap = BusinessQuery.model_validate(item.model_dump())
                    expected = subject.model_copy(
                        update={
                            "parameters": {
                                **subject.parameters,
                                "start_date": gap.parameters.get("start_date"),
                                "end_date": gap.parameters.get("end_date"),
                            }
                        }
                    )
                    if gap.fingerprint(include_refresh=True) != expected.fingerprint(
                        include_refresh=True
                    ):
                        raise MarketStoreError("warehouse_plan_invalid")
                    self._authorize_query(sid, gap, system_scope=system_scope)
                    if not (
                        date.fromisoformat(query.parameters["start_date"])
                        <= date.fromisoformat(gap.parameters["start_date"])
                        <= date.fromisoformat(gap.parameters["end_date"])
                        <= date.fromisoformat(query.parameters["end_date"])
                    ):
                        raise MarketStoreError("warehouse_plan_invalid")
                    gaps.append(gap.model_copy(deep=True))
                wind_plan = (configuration, fingerprint, tuple(gaps))
            except StoreError as exc:
                if query.source != "auto" and not query.allow_fallback:
                    raise
                if exc.code not in {
                    "workload_too_large",
                    "data_capability_unavailable",
                    "data_capability_not_integrated",
                    "data_outside_declared_scope",
                }:
                    raise
                planning_rejections["wind"] = exc.code
            except MarketStoreError as exc:
                if str(exc) not in {
                    "warehouse_busy",
                    "warehouse_database_unavailable",
                    "warehouse_database_operation_failed",
                }:
                    raise
                if query.source != "auto" and not query.allow_fallback:
                    raise StoreError(
                        "Wind完整窗口超出单次取数容量且仓库规划不可用", "workload_too_large", 400
                    ) from None
                planning_rejections["wind"] = str(exc)
            if planning_rejections:
                log.info(
                    "datahub_warehouse_candidate_skipped",
                    source="wind",
                    reason=planning_rejections["wind"],
                )

        def planning_audit(resolution):
            return replace(
                resolution,
                attempted_sources=[
                    (
                        {**item, "reason": planning_rejections[item["source"]]}
                        if item["status"] == "skipped" and item["source"] in planning_rejections
                        else item
                    )
                    for item in resolution.attempted_sources
                ],
            )

        def candidate(excluded):
            if (
                not excluded
                and initial.provider_id not in planning_rejections
                and self.runtime_health.available(health_key(initial))
                and self.provider_breaker.allow_request(initial.provider_id, query.capability)
            ):
                return initial
            try:
                skipped = excluded | frozenset(planning_rejections)
                for _ in range(128):
                    resolved = self._authorize_query(
                        sid,
                        query,
                        excluded_sources=skipped,
                        defer_workload_limit=planning,
                        system_scope=system_scope,
                    )
                    if self.runtime_health.available(
                        health_key(resolved)
                    ) and self.provider_breaker.allow_request(
                        resolved.provider_id, query.capability
                    ):
                        return planning_audit(resolved)
                    skipped = skipped | {resolved.provider_id}
                return None
            except StoreError as exc:
                if exc.code in {"data_capability_unavailable", "data_capability_not_integrated"}:
                    return None
                raise

        def health_key(resolution):
            # AKShare uses different upstream endpoints for stock, index and ETF bars.
            capability = query.capability
            asset_type = query.parameters.get("asset_type")
            if capability == "market_bars" and asset_type in ("index", "etf"):
                capability = f"{capability}:{asset_type}"
            return (
                resolution.provider_id,
                capability,
                self.source_configuration_digest(resolution.provider_id),
            )

        def finalize_authorization(resolution, before, using_wind_plan):
            if self.source_configuration_digest(resolution.provider_id) != before:
                raise StoreError("取数期间来源授权已变化", "data_source_authorization_changed", 409)
            self._authorize_query(
                sid,
                query.model_copy(
                    update={"source": resolution.provider_id, "allow_fallback": False}
                ),
                defer_workload_limit=using_wind_plan,
                system_scope=system_scope,
            )
            self._check_execution_budget(deadline)

        async def fetch_upstream(
            resolution, request, configuration, *, business_query=None, defer_limit=False
        ):
            if (
                query.capability == "external_data"
                and query.parameters.get("dataset", "catalog") == "catalog"
            ):
                result = await self._fetch_with_execution_health(
                    sid, request, configuration, business_query=business_query
                )
                if business_query is not None:
                    finalize_authorization(resolution, configuration, defer_limit)
                return result
            key = health_key(resolution)
            if key[2] != configuration:
                raise StoreError("取数期间来源授权已变化", "data_source_authorization_changed", 409)
            self._check_execution_budget(deadline)
            breaker_probe = self.provider_breaker.acquire(resolution.provider_id, query.capability)
            try:
                epoch = self.runtime_health.begin(key)
            except Exception:
                if breaker_probe:
                    self.provider_breaker.record_failure(
                        resolution.provider_id,
                        query.capability,
                        code="runtime_health_busy",
                    )
                raise
            accepted = False
            code = None
            breaker_failed = False
            try:
                result = await self._fetch_with_execution_health(
                    sid, request, configuration, business_query=business_query, deadline=deadline
                )
                code = failure_code(result)
                if code is not None or result.status == "failed":
                    breaker_failed = True
                if business_query is None:
                    self._authorize_query(sid, request, system_scope=system_scope)
                else:
                    self._authorize_query(
                        sid,
                        business_query,
                        defer_workload_limit=defer_limit,
                        system_scope=system_scope,
                    )
                eligible = (
                    result.status in {"complete", "snapshot"}
                    and bool(result.rows)
                    and not result.missing
                    and code is None
                    and self.source_configuration_digest(resolution.provider_id) == configuration
                )
                if business_query is not None:
                    finalize_authorization(resolution, configuration, defer_limit)
                else:
                    self._check_execution_budget(deadline)
                if gap_dates is not None:
                    if code is not None:
                        raise providers.ProviderError(code)
                    required = gap_dates
                    if business_query is None:
                        # A warehouse plan can split one local gap into smaller requests.
                        start = request.parameters["start_date"]
                        end = request.parameters["end_date"]
                        required = frozenset(day for day in gap_dates if start <= day <= end)
                    if not _valid_gap_response(
                        result, query.source, resolution.provider_id, required
                    ):
                        log.warning("datahub_gap_response_rejected", source=resolution.provider_id)
                        raise providers.ProviderError("datahub_gap_response_invalid")
                accepted = eligible
                return result
            except providers.ProviderError as exc:
                code = str(exc)
                breaker_failed = True
                raise
            except TimeoutError:
                code = "provider_timeout"
                breaker_failed = True
                raise
            except asyncio.CancelledError:
                if time.monotonic() >= deadline:
                    code = "deadline"
                    breaker_failed = True
                raise
            finally:
                self.runtime_health.record(key, accepted=accepted, code=code, epoch=epoch)
                if accepted:
                    self.provider_breaker.record_success(resolution.provider_id, query.capability)
                elif breaker_failed:
                    self.provider_breaker.record_failure(
                        resolution.provider_id,
                        query.capability,
                        code=code or "provider_failed",
                    )
                elif breaker_probe:
                    self.provider_breaker.record_failure(
                        resolution.provider_id,
                        query.capability,
                        code=code or "probe_not_accepted",
                    )

        async def fetch(resolution):
            self.execution_sources.setdefault((sid, call_id), set()).add(resolution.provider_id)
            before = self.source_configuration_digest(resolution.provider_id)
            from ..tenant_policy import local_data_bridge_required

            if (
                resolution.provider_id == "wind"
                and not local_data_bridge_required()
                and self._latest_probes().get("wind", {}).get("health")
                not in {"healthy", "degraded"}
            ):
                # Wind's availability check launches Excel and can burn the
                # whole shared deadline. Without an explicit probe the source
                # has no evidence of a live session, so skip it (a fallback
                # attempt still reaches the next authorized source).
                raise providers.ProviderError("wind_not_logged_in")
            self._authorize_query(
                sid,
                query.model_copy(
                    update={"source": resolution.provider_id, "allow_fallback": False}
                ),
                defer_workload_limit=planning and resolution.provider_id == "wind",
                system_scope=system_scope,
            )
            planned = None
            using_wind_plan = planning and resolution.provider_id == "wind"
            if using_wind_plan:
                if wind_plan is None or wind_plan[:2] != (
                    before,
                    query.fingerprint(include_refresh=True),
                ):
                    raise StoreError(
                        "Wind仓库规划身份或授权已变化", "data_source_authorization_changed", 409
                    )
                planned = wind_plan[2]
            elif self.warehouse is not None:
                try:
                    planned = await self._storage().run(
                        self.warehouse.missing_queries, query, resolution.provider_id, before
                    )
                except MarketStoreError as exc:
                    if str(exc) not in {
                        "warehouse_busy",
                        "warehouse_database_unavailable",
                        "warehouse_database_operation_failed",
                    }:
                        raise
                    log.warning("datahub_warehouse_plan_unavailable", code=str(exc))
            result = None
            try:
                if planned:
                    result = None
                    for gap_query in planned:
                        if using_wind_plan and wind_plan[:2] != (
                            before,
                            query.fingerprint(include_refresh=True),
                        ):
                            raise StoreError(
                                "Wind仓库规划请求已变化", "data_source_authorization_changed", 409
                            )
                        if self.source_configuration_digest(resolution.provider_id) != before:
                            raise StoreError(
                                "取数期间来源授权已变化", "data_source_authorization_changed", 409
                            )
                        self._authorize_query(sid, gap_query, system_scope=system_scope)
                        result = await fetch_upstream(resolution, gap_query, before)
                        if result.status not in {"complete", "snapshot"}:
                            if result.status == "empty":
                                result.status = "partial"
                                result.limitations.append("warehouse_coverage_incomplete")
                            break
                        if self.source_configuration_digest(resolution.provider_id) != before:
                            raise StoreError(
                                "取数期间来源授权已变化", "data_source_authorization_changed", 409
                            )
                        self._authorize_query(sid, gap_query, system_scope=system_scope)
                        gap_version = await self._storage().run(
                            self.warehouse.ingest, gap_query, resolution.provider_id, before, result
                        )
                        if gap_version is not None:
                            self.execution_commits.setdefault((sid, call_id), []).append(
                                gap_version
                            )
                    if result is not None and result.status in {"complete", "snapshot"}:
                        if using_wind_plan and wind_plan[:2] != (
                            before,
                            query.fingerprint(include_refresh=True),
                        ):
                            raise StoreError(
                                "Wind仓库规划请求已变化", "data_source_authorization_changed", 409
                            )
                        combined = await self._storage().run(
                            self.warehouse.read, query, resolution.provider_id, before
                        )
                        if combined is not None:
                            result = combined
                            result.metadata.update(
                                warehouse_hit=False,
                                warehouse_incremental=True,
                                warehouse_fetch_ranges=len(planned),
                            )
                        else:
                            result.status = "partial"
                            result.limitations.append("warehouse_coverage_incomplete")
            except MarketStoreError as exc:
                if str(exc) not in {
                    "warehouse_busy",
                    "warehouse_database_unavailable",
                    "warehouse_database_operation_failed",
                }:
                    raise
                log.warning("datahub_warehouse_incremental_unavailable", code=str(exc))
                if using_wind_plan and result is not None:
                    result.status = "partial"
                    result.limitations.append(str(exc))
                else:
                    result = None
            if result is None:
                if using_wind_plan:
                    self._authorize_query(
                        sid,
                        query.model_copy(update={"source": "wind", "allow_fallback": False}),
                        system_scope=system_scope,
                    )
                result = await fetch_upstream(
                    resolution,
                    resolution.query,
                    before,
                    defer_limit=using_wind_plan,
                    business_query=query.model_copy(
                        update={"source": resolution.provider_id, "allow_fallback": False}
                    ),
                )
            else:
                finalize_authorization(resolution, before, using_wind_plan)
            result.metadata = {**result.metadata, "execution_authorization_digest": before}
            if planned is not None:
                result.metadata["plan"] = {
                    "version": "plan-v2",
                    "source": resolution.provider_id,
                    "fetch_segments": [
                        [item.parameters["start_date"], item.parameters["end_date"]]
                        for item in planned[:16]
                    ],
                    "fetch_range_count": len(planned),
                }
            return result

        remaining = min(TOTAL_DEADLINE, deadline - time.monotonic())
        if remaining <= 0:
            raise StoreError("资料查询预算已耗尽", "data_query_deadline", 504)
        try:
            outcome = await execute(
                resolve=candidate,
                fetch=fetch,
                source_id=lambda value: value.provider_id,
                allow_fallback=query.source == "auto" or query.allow_fallback,
                accept_partial=query.purpose == "display" and query.quality == "allow_stale",
                budget=remaining,
            )
        except providers.ProviderError as exc:
            if str(exc) == "local_data_bridge_unconfigured":
                from ..tenant_policy import local_data_bridge_required

                if local_data_bridge_required():
                    log.info("datahub_local_bridge_offline", capability=query.capability)
                    raise StoreError(
                        "尚未连接本机数据源，请前往「账号与设备」下载并运行启动包。",
                        "local_data_bridge_offline",
                        503,
                    ) from None
            if str(exc) == "quiet_hours":
                log.info("datahub_source_quiet_hours", capability=query.capability)
                raise StoreError("数据源处于静默时段，请稍后再试", "quiet_hours", 503) from None
            if str(exc) != "data_no_authorized_candidate":
                raise
            log.warning("datahub_execution_sources_unavailable", capability=query.capability)
            raise StoreError("当前没有可用的数据来源", "data_capability_unavailable", 503) from None
        if failure_code(outcome[0]) == "deadline" and time.monotonic() >= deadline:
            from .worker_activity import drain_sources

            await drain_sources(self.execution_sources.get((sid, call_id), set()))
            owner = asyncio.current_task()
            if owner is not None and owner.cancelling():
                raise asyncio.CancelledError
        return outcome

    async def execute_tool(
        self,
        sid: str,
        call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        overrides: dict[str, Any] | None = None,
    ):
        """Validate a registered business tool invocation and execute via DataHub.query."""
        from .task_contracts import business_query

        started = self._monotonic()
        if not isinstance(arguments, dict):
            raise StoreError("工具参数必须是对象", "invalid_data_query", 400)
        payload = dict(arguments)
        if "request_id" not in payload:
            sanitized = re.sub(r"[^A-Za-z0-9_.:-]", "_", str(call_id))[:64] or "tool-exec"
            payload["request_id"] = sanitized
        try:
            _, query = business_query(tool_name, payload)
        except ValueError as exc:
            raise StoreError("业务工具参数校验失败", "invalid_data_query", 400) from exc
        query = _apply_tool_overrides(query, overrides)
        bypass_local = tool_name == "get_stock_quote" and query.as_of is None
        try:
            if bypass_local:
                outcome = await self.query(sid, call_id, query, _bypass_local_store=True)
            else:
                outcome = await self.query(sid, call_id, query)
        except StoreError as exc:
            self._record_tool_telemetry(tool_name, started_monotonic=started, error_code=exc.code)
            raise
        self._record_tool_telemetry(tool_name, started_monotonic=started, result=outcome)
        return outcome

    async def execute_owned_latest_cls_news(
        self,
        sid: str,
        call_id: str,
        parameters: dict[str, Any],
    ):
        """Compile owned latest CLS news via registered `get_financial_news` tool contract."""
        from .task_contracts import business_query

        started = self._monotonic()
        payload = dict(parameters)
        if "request_id" not in payload:
            payload["request_id"] = re.sub(r"[^A-Za-z0-9_.:-]", "_", str(call_id))[:64] or "cls"
        try:
            _, compiled = business_query("get_financial_news", payload)
        except ValueError as exc:
            raise StoreError("CLS最新快照参数非法", "owned_news_arguments_invalid", 422) from exc
        query = compiled.model_copy(
            update={
                "source": "cls",
                "allow_fallback": False,
                "purpose": "research",
                "quality": "strict",
                "limit_before_search": True,
                "parameters": dict(parameters),
            }
        )
        try:
            outcome = await self.query(sid, call_id, query)
        except StoreError as exc:
            self._record_tool_telemetry(
                "get_financial_news", started_monotonic=started, error_code=exc.code
            )
            raise
        self._record_tool_telemetry("get_financial_news", started_monotonic=started, result=outcome)
        return outcome

    async def execute_internal_business_query(
        self,
        sid: str,
        call_id: str,
        query: BusinessQuery,
    ):
        """Validate a legacy internal BusinessQuery against DataHub catalog & record tool telemetry."""
        from .pit_facade import resolve_registered_tool_for_query

        started = self._monotonic()
        registered_capabilities = {row["id"] for row in self.catalog().get("capabilities", [])}
        if query.capability not in registered_capabilities:
            log.warning(
                "datahub_internal_query_unregistered_capability",
                capability=query.capability,
                source=query.source,
            )
            raise StoreError(
                "内部查询能力未在 DataHub 注册",
                "unregistered_business_query_capability",
                422,
            )
        resolved_tool = resolve_registered_tool_for_query(query)
        log.info(
            "datahub_internal_business_query",
            capability=query.capability,
            source=query.source,
            resolved_tool=resolved_tool or "",
        )
        try:
            outcome = await self.query(sid, call_id, query)
        except StoreError as exc:
            if resolved_tool:
                self._record_tool_telemetry(
                    resolved_tool, started_monotonic=started, error_code=exc.code
                )
            raise
        if resolved_tool:
            self._record_tool_telemetry(resolved_tool, started_monotonic=started, result=outcome)
        return outcome

    async def execute_registered_feed(
        self,
        sid: str,
        call_id: str,
        *,
        source: str,
        dataset: str = "news",
        refresh: bool = True,
    ):
        """Acquire a registered external RSS/feed snapshot through DataHub governance."""
        registered_bindings = {
            (row["capability_id"], row["source_id"]) for row in self.catalog().get("bindings", [])
        }
        if ("external_data", source) not in registered_bindings:
            log.warning("datahub_registered_feed_unregistered_source", source=source)
            raise StoreError("外部订阅来源未在 DataHub 注册", "data_source_unavailable", 422)
        query = BusinessQuery(
            capability="external_data",
            source=source,
            parameters={"dataset": dataset},
            refresh=refresh,
            allow_fallback=False,
        )
        return await self.execute_internal_business_query(sid, call_id, query)

    async def query_system(
        self,
        scope_key: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        refresh: bool = False,
        call_id: str | None = None,
        overrides: dict[str, Any] | None = None,
    ):
        """System/workspace-scoped DataHub query under datahub_system/{scope_key}."""
        from .task_contracts import business_query

        started = self._monotonic()
        if scope_key not in SYSTEM_SCOPES:
            raise StoreError("系统数据域未登记", "invalid_system_scope", 400)
        payload = dict(arguments or {})
        effective_call_id = call_id or f"sys-{scope_key}-{uuid4().hex[:16]}"
        if "request_id" not in payload:
            payload["request_id"] = re.sub(r"[^A-Za-z0-9_.:-]", "_", effective_call_id)[:64]
        try:
            _, query = business_query(tool_name, payload)
        except ValueError as exc:
            raise StoreError("系统业务工具参数校验失败", "invalid_data_query", 400) from exc
        merged_overrides = dict(overrides or {})
        if refresh:
            merged_overrides["refresh"] = True
        query = _apply_tool_overrides(query, merged_overrides)
        bypass_local = tool_name == "get_stock_quote" and query.as_of is None
        try:
            if bypass_local:
                outcome = await self.query(
                    scope_key,
                    effective_call_id,
                    query,
                    _system_scope=True,
                    _bypass_local_store=True,
                )
            else:
                outcome = await self.query(
                    scope_key,
                    effective_call_id,
                    query,
                    _system_scope=True,
                )
        except StoreError as exc:
            self._record_tool_telemetry(tool_name, started_monotonic=started, error_code=exc.code)
            raise
        if scope_key == "market":
            outcome = self._apply_market_preopen_session_policy(scope_key, query, outcome)
        self._record_tool_telemetry(tool_name, started_monotonic=started, result=outcome)
        return outcome

    async def query(
        self,
        sid,
        call_id,
        query: BusinessQuery,
        *,
        _system_scope: bool = False,
        _bypass_local_store: bool = False,
    ):
        if _system_scope:
            if sid not in SYSTEM_SCOPES:
                raise StoreError("系统数据域未登记", "invalid_system_scope", 400)
        else:
            self.store.session(sid)
        if not isinstance(query, BusinessQuery):
            raise StoreError("业务查询合同无效", "invalid_data_query", 400)
        if self.closed or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,256}", call_id):
            raise StoreError("资料服务关闭或调用标识非法")
        if (
            _system_scope
            and query.capability == "index_data"
            and query.parameters.get("index_set")
            and not query.refresh
        ):
            return self._cached_system_index_snapshot(sid, query)
        # A receipt/cache is historical evidence, never current authorization.
        key = (sid, call_id)
        receipt = self.snapshots.receipt(sid, call_id)
        fingerprint = query.fingerprint(include_refresh=True)
        if query.purpose == "backtest":
            if receipt and receipt.get("fingerprint") != fingerprint:
                raise StoreError("同一资料调用标识不能用于不同参数")
            locked = receipt.get("locked_source") if receipt else None
            if receipt and (not is_concrete_source(locked) or query.source not in ("auto", locked)):
                raise StoreError("回测来源证据不完整", "data_cache_source_unknown", 409)
            query = query.model_copy(
                update={"source": locked or query.source, "allow_fallback": False}
            )
        selected = self._authorize_query(
            sid,
            query,
            storage_read=(self.warehouse is not None or self.local_reader is not None),
            system_scope=_system_scope,
        )
        if query.purpose == "backtest":
            query = query.model_copy(
                update={"source": selected.provider_id, "allow_fallback": False}
            )
        if receipt:
            if receipt.get("fingerprint") not in (None, fingerprint):
                raise StoreError("同一资料调用标识不能用于不同参数")
            if receipt["status"] == "completed":
                manifest = self.detail(sid, receipt["dataset_id"])
                if manifest.get("snapshot_kind") == "asset_history":
                    raise StoreError(
                        "规范历史不能替代普通供应商查询缓存", "data_cache_not_equivalent", 409
                    )
                meta = manifest.get("provider_metadata", {})
                self._authorize_query(
                    sid,
                    query,
                    provider=manifest.get("provider"),
                    cached=True,
                    cached_metadata=manifest.get("provider_metadata"),
                    authorization_fingerprint=manifest.get("authorization_fingerprint"),
                    storage_read=(
                        (self.warehouse is not None and meta.get("warehouse_hit") is True)
                        or (self.local_reader is not None and meta.get("local_store_hit") is True)
                    ),
                    system_scope=_system_scope,
                )
                return self.short(sid, manifest, cache_hit=receipt["cache_hit"])
            if key in self.tasks:
                return await self._wait_query(key, self.tasks[key])
            raise StoreError("资料调用已取消、失败或上次受理状态未知；不自动重发")
        from ..discovery.fed import approved_query as approved_fed_query
        from ..qa_acceptance import SOURCE_ERROR, acceptance_enabled

        if acceptance_enabled() and not approved_fed_query(query):
            log.warning("datahub_acceptance_source_price_unknown")
            raise StoreError("验收数据来源费用尚未核算", SOURCE_ERROR, 409)
        pending = {"status": "pending", "fingerprint": fingerprint}
        if query.purpose == "backtest":
            pending["locked_source"] = query.source
        self.snapshots.receipt(sid, call_id, pending)
        task = asyncio.create_task(
            self._query(
                sid,
                call_id,
                query,
                system_scope=_system_scope,
                bypass_local_store=_bypass_local_store,
                request_fingerprint=fingerprint,
            ),
            name="datahub-query",
        )
        self.tasks[key] = task
        self.query_deadlines[key] = time.monotonic() + TOTAL_DEADLINE

        def expire():
            if not task.done() and key not in self.deadline_calls:
                self.deadline_calls.add(key)
                task.cancel()
                log.warning("datahub_query_deadline_draining", session_id=key[0])

        timer = asyncio.get_running_loop().call_later(TOTAL_DEADLINE, expire)

        def completed(owned):
            timer.cancel()
            if not owned.cancelled():
                owned.exception()  # Observe late failures after the caller's deadline.
            if self.tasks.get(key) is owned:
                self.tasks.pop(key, None)
            self.query_deadlines.pop(key, None)
            self.deadline_calls.discard(key)

        task.add_done_callback(completed)
        return await self._wait_query(key, task)

    async def _wait_query(self, key, task):
        """Bound the caller while owned workers retain capacity through draining."""
        remaining = max(0.0, self.query_deadlines.get(key, time.monotonic()) - time.monotonic())
        done, _ = await asyncio.wait({task}, timeout=remaining)
        if done:
            return task.result()
        if key not in self.deadline_calls:
            self.deadline_calls.add(key)
            task.cancel()
            log.warning("datahub_query_deadline_draining", session_id=key[0])
        raise StoreError("资料查询已超时；原调用仍由后台排空，请勿重发", "data_query_deadline", 504)

    async def _query(
        self,
        sid,
        call_id,
        query,
        *,
        system_scope: bool = False,
        bypass_local_store: bool = False,
        request_fingerprint: str | None = None,
    ):
        fingerprint = request_fingerprint or query.fingerprint(include_refresh=True)
        lock = {"locked_source": query.source} if query.purpose == "backtest" else {}
        try:
            resolution = self._authorize_query(
                sid,
                query,
                storage_read=(
                    self.warehouse is not None
                    or (self.local_reader is not None and not bypass_local_store)
                ),
                system_scope=system_scope,
            )
            warehouse_result = None
            local_store_result = None
            local_gap_fallback: list[tuple[providers.Result, Any]] = []
            prepare = getattr(self.warehouse, "prepare", None)
            if callable(prepare):
                calendar_version = await prepare(
                    query,
                    runner=self.storage_runner,
                    authorize=lambda value: self._authorize_query(
                        sid, value, system_scope=system_scope
                    ),
                    configuration_digest=self.source_configuration_digest,
                    touch_source=lambda source: self.execution_sources.setdefault(
                        (sid, call_id), set()
                    ).add(source),
                )
                if isinstance(calendar_version, str):
                    self.execution_commits.setdefault((sid, call_id), []).append(calendar_version)
            if not query.refresh:
                warehouse_result, resolution = await self._warehouse_read(
                    sid, query, resolution, system_scope=system_scope
                )
                if warehouse_result is None and not bypass_local_store:
                    local_store_result, resolution = await self._local_store_read(
                        sid,
                        query,
                        resolution,
                        call_id=call_id,
                        system_scope=system_scope,
                        local_fallback=local_gap_fallback,
                    )
            if not query.refresh and warehouse_result is None and local_store_result is None:
                for candidate in self.list(sid):
                    if (
                        isinstance(query, BusinessQuery)
                        and query.capability == "external_data"
                        and (candidate.get("provider"), query.parameters.get("dataset"))
                        in EXTERNAL_ENVELOPES
                        and (candidate.get("provider"), query.parameters.get("dataset"))
                        != ("ext_kapsarc", "production")
                        and candidate.get("provider_metadata", {}).get("schema_version")
                        != EXTERNAL_ENVELOPE_CONTRACT
                    ):
                        log.info("datahub_cache_contract_changed", source=candidate.get("provider"))
                        continue
                    if (
                        isinstance(query, BusinessQuery)
                        and (candidate.get("provider"), query.parameters.get("dataset"))
                        in OFFICIAL_NUMERIC
                        and candidate.get("provider_metadata", {}).get("schema_version")
                        != official_numeric_contract(
                            candidate.get("provider"), query.parameters.get("dataset")
                        )
                    ):
                        log.info("datahub_cache_contract_changed", source=candidate.get("provider"))
                        continue
                    if (
                        isinstance(query, BusinessQuery)
                        and candidate.get("provider") == "akshare"
                        and query.capability == "factor_macro"
                        and candidate.get("provider_metadata", {}).get("schema_version")
                        != CHINA_MACRO_SCHEMA
                    ):
                        log.info(
                            "datahub_cache_contract_changed",
                            source="akshare",
                            capability="factor_macro",
                        )
                        continue
                    required_contract = None
                    if isinstance(query, BusinessQuery):
                        provider_id = candidate.get("provider")
                        if (
                            provider_id == "baostock"
                            and query.capability == "financials"
                            and query.parameters.get("statements") == ["profitability"]
                        ):
                            required_contract = BAOSTOCK_FINANCIAL_SCHEMA
                        elif (
                            provider_id == "baostock"
                            and query.capability == "financials"
                            and query.parameters.get("statements") == ["cash_flow"]
                        ):
                            required_contract = CASH_FLOW_SCHEMA
                        elif provider_id == "bea_archive":
                            required_contract = BEA_ARCHIVE_SCHEMA
                        elif (
                            provider_id == "ext_spdr"
                            and query.capability == "external_data"
                            and query.parameters.get("dataset") == "gld"
                        ):
                            required_contract = SPDR_NUMERIC_CONTRACT
                        elif (
                            provider_id == "ext_wgc"
                            and query.capability == "external_data"
                            and query.parameters.get("dataset") in WGC_DATASETS
                        ):
                            required_contract = WGC_NUMERIC_CONTRACT
                        elif (
                            provider_id == "ext_kapsarc"
                            and query.capability == "external_data"
                            and query.parameters.get("dataset") == "production"
                        ):
                            required_contract = KAPSARC_NUMERIC_CONTRACT
                        elif provider_id == "akshare":
                            if query.capability == "financials" and query.parameters.get(
                                "statements"
                            ) == ["income_statement"]:
                                required_contract = SINA_FINANCIAL_SCHEMA
                            elif (
                                query.capability == "market_activity"
                                and query.parameters.get("dataset") == "fund_flow"
                            ):
                                required_contract = FUND_FLOW_SCHEMA
                    if (
                        required_contract
                        and candidate.get("provider_metadata", {}).get("schema_version")
                        != required_contract
                    ):
                        log.info("datahub_cache_contract_changed", source=candidate.get("provider"))
                        continue
                    age = (
                        datetime.now(UTC) - datetime.fromisoformat(candidate["retrieved_at"])
                    ).total_seconds()
                    if (
                        candidate["query_fingerprint"] == query.fingerprint()
                        and candidate.get("snapshot_kind") != "asset_history"
                        and candidate["status"] in {"complete", "snapshot", "empty"}
                        and 0
                        <= age
                        < (
                            60
                            if query.source in {"cls", "ext_golddata_intel"}
                            or getattr(query, "capability", None) == "search_news"
                            else 900
                        )
                    ):
                        try:
                            self._authorize_query(
                                sid,
                                query,
                                provider=candidate.get("provider"),
                                cached=True,
                                cached_metadata=candidate.get("provider_metadata"),
                                authorization_fingerprint=candidate.get(
                                    "authorization_fingerprint"
                                ),
                                system_scope=system_scope,
                            )
                        except StoreError:
                            log.warning("datahub_cache_authorization_changed")
                            continue
                        self.snapshots.receipt(
                            sid,
                            call_id,
                            {
                                "status": "completed",
                                **lock,
                                "fingerprint": fingerprint,
                                "dataset_id": candidate["dataset_id"],
                                "cache_hit": True,
                            },
                        )
                        return self.short(sid, candidate, cache_hit=True)
            request_query = query
            if (
                isinstance(query, BusinessQuery)
                and query.as_of is not None
                and warehouse_result is None
                and local_store_result is None
            ):
                # Live providers cannot prove historical availability. Only a
                # warehouse or PIT-verified local store view may satisfy this contract.
                raise StoreError("该历史时点尚无已验证的数据仓库视图", "data_pit_unavailable", 409)

            def _resolve_local_gap_fallback(reason: str) -> tuple[providers.Result, Any] | None:
                if not local_gap_fallback:
                    return None
                fb_result, fb_resolution = local_gap_fallback[0]
                fb_digests = (
                    fb_result.metadata.get("local_source_digests")
                    if isinstance(fb_result.metadata, dict)
                    else None
                )
                if isinstance(fb_digests, dict) and any(
                    self.source_configuration_digest(k) != v for k, v in fb_digests.items()
                ):
                    return None
                log.warning(
                    "datahub_upstream_fallback_to_local_lake",
                    capability=getattr(query, "capability", ""),
                    reason=reason,
                    local_rows=len(fb_result.rows),
                )
                return fb_result, fb_resolution

            if warehouse_result is None and local_store_result is None:
                try:
                    resolution = self._authorize_query(
                        sid,
                        query,
                        defer_workload_limit=self._can_plan_wind_gaps(query),
                        system_scope=system_scope,
                    )
                except StoreError as exc:
                    fb = _resolve_local_gap_fallback(exc.code)
                    if fb is None:
                        raise
                    local_store_result, resolution = fb
            provider_query = resolution.query
            source_label = resolution.provider_id
            log.info("datahub_query_started", session_id=sid, source=source_label)
            authorization_fingerprint = (
                self.source_configuration_digest(source_label) if resolution else None
            )
            if warehouse_result is not None:
                result = warehouse_result
                self.hit_rate_tracker.record_local_hit(query.capability, "warehouse")
            elif local_store_result is not None:
                result = local_store_result
                if result.rows:
                    self.hit_rate_tracker.record_local_hit(query.capability, "local_lake")
            else:
                try:
                    result, resolution = await self._execute_business(
                        sid, call_id, query, resolution, system_scope=system_scope
                    )
                except (StoreError, providers.ProviderError) as exc:
                    fb = _resolve_local_gap_fallback(str(exc))
                    if fb is None:
                        self.hit_rate_tracker.record_upstream_call(query.capability, source_label)
                        raise
                    result, resolution = fb
                    local_store_result = result
                    if result.rows:
                        self.hit_rate_tracker.record_local_hit(query.capability, "local_lake")
                else:
                    if not result.rows or result.status in {"empty", "failed"}:
                        fb = _resolve_local_gap_fallback(f"upstream_{result.status}")
                        if fb is not None:
                            result, resolution = fb
                            local_store_result = result
                            if result.rows:
                                self.hit_rate_tracker.record_local_hit(
                                    query.capability, "local_lake"
                                )
                        else:
                            self.hit_rate_tracker.record_upstream_call(
                                query.capability, resolution.provider_id
                            )
                    else:
                        self.hit_rate_tracker.record_upstream_call(
                            query.capability, resolution.provider_id
                        )
                provider_query = resolution.query
                source_label = resolution.provider_id
                authorization_fingerprint = self.source_configuration_digest(source_label)
            if resolution:
                result.provider_id = resolution.provider_id
                result.metadata["execution_attempts"] = result.attempted_sources
                result.attempted_sources = resolution.attempted_sources
                keywords = request_query.parameters.get("query")
                if (
                    request_query.capability == "search_news"
                    and isinstance(keywords, str)
                    and keywords.strip()
                ):
                    before = len(result.rows)
                    needle = keywords.strip().casefold()
                    result.rows = [
                        row
                        for row in result.rows
                        if needle
                        in f"{row.get('title') or ''} {row.get('content') or ''}".casefold()
                    ]
                    if before and not result.rows:
                        result.status = "empty"
                        result.limitations.append("来源快照已取得，但没有匹配关键词的电报。")
                if (
                    self.warehouse is not None
                    and warehouse_result is None
                    and local_store_result is None
                ):
                    try:
                        version = await self._storage().run(
                            self.warehouse.ingest,
                            request_query,
                            source_label,
                            authorization_fingerprint,
                            result,
                        )
                        result.metadata["warehouse_persisted"] = version is not None
                        if version is not None:
                            self.execution_commits.setdefault((sid, call_id), []).append(version)
                            result.metadata["warehouse_version"] = version
                    except MarketStoreError as exc:
                        if str(exc) not in {
                            "warehouse_busy",
                            "warehouse_database_unavailable",
                            "warehouse_database_operation_failed",
                        }:
                            raise
                        result.metadata.update(
                            warehouse_persisted=False, warehouse_failure_code=str(exc)
                        )
                        log.warning("datahub_warehouse_write_unavailable", code=str(exc))
            await asyncio.sleep(0)
            manifest = self.snapshots.publish(
                sid,
                provider_query,
                result,
                request_query=request_query if resolution else None,
                authorization_fingerprint=authorization_fingerprint,
            )
            self.snapshots.receipt(
                sid,
                call_id,
                {
                    "status": "completed",
                    **lock,
                    "fingerprint": fingerprint,
                    "dataset_id": manifest["dataset_id"],
                    "cache_hit": False,
                    "data_status": result.status,
                    "data_success": result.metadata.get(
                        "quality_accepted", result.status != "failed"
                    ),
                },
            )
            return self.short(sid, manifest)
        except asyncio.CancelledError as cancellation:
            # The task cancellation is only a request. A synchronous vendor call
            # keeps capacity until its real Future has completed.
            from .worker_activity import drain_sources

            touched = self.execution_sources.get((sid, call_id), set())
            await drain_sources(touched | {getattr(query, "source", "")})
            cancelled_receipt = {"status": "cancelled", "fingerprint": fingerprint, **lock}
            if (sid, call_id) in self.deadline_calls:
                cancelled_receipt.update(status="failed", failure_code="deadline")
            committed = self.execution_commits.get((sid, call_id), [])
            if committed:
                cancelled_receipt.update(warehouse_committed=True, warehouse_versions=committed)
            if isinstance(cancellation, StorageOperationCancelled):
                cancelled_receipt["warehouse_committed"] = (
                    bool(committed) or cancellation.outcome.committed
                )
                committed_version = cancellation.outcome.result
                if isinstance(committed_version, str) and re.fullmatch(
                    r"[a-f0-9]{64}", committed_version
                ):
                    cancelled_receipt["warehouse_version"] = committed_version
            self.snapshots.receipt(sid, call_id, cancelled_receipt)
            log.info("datahub_query_cancelled", session_id=sid)
            raise
        except MarketStoreError as exc:
            allowed = {
                "warehouse_upstream_overlap_conflict",
                "warehouse_upstream_anchor_missing",
                "warehouse_original_provenance_invalid",
                "warehouse_stock_value_invalid",
                "warehouse_stock_value_missing",
                "warehouse_fact_identity_mismatch",
                "warehouse_calendar_invalid",
            }
            code = str(exc) if str(exc) in allowed else "warehouse_query_rejected"
            self.snapshots.receipt(
                sid,
                call_id,
                {"status": "failed", "fingerprint": fingerprint, "failure_code": code, **lock},
            )
            log.warning("datahub_warehouse_query_rejected", code=code)
            raise StoreError(
                "研究仓数据口径、重叠校验或授权未通过，未发布结果", code, 409
            ) from None
        except Exception as exc:
            self.snapshots.receipt(
                sid, call_id, {"status": "failed", "fingerprint": fingerprint, **lock}
            )
            log.error("datahub_query_failed", session_id=sid, error_type=type(exc).__name__)
            raise
        finally:
            self.execution_sources.pop((sid, call_id), None)
            self.execution_commits.pop((sid, call_id), None)

    async def cancel(self, sid, call_id=None):
        if sid not in SYSTEM_SCOPES:
            self.store.session(sid)
        keys = (
            [(sid, call_id)]
            if call_id is not None
            else [key for key in self.tasks if key[0] == sid]
        )
        tasks = []
        for key in keys:
            if key in self.tasks:
                self.tasks[key].cancel()
                tasks.append(self.tasks[key])
            elif self.snapshots.receipt(key[0], key[1]) is None:
                self.snapshots.receipt(key[0], key[1], {"status": "cancelled"})
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for key in keys:
            self.tasks.pop(key, None)
        return {"cancelled": True}

    async def close(self):
        self.closed = True
        failures: list[BaseException] = []

        async def finish_owned(awaitable):
            pending = asyncio.ensure_future(awaitable)
            while not pending.done():
                try:
                    await asyncio.shield(pending)
                except asyncio.CancelledError as exc:
                    if not pending.cancelled():
                        failures.append(exc)
                except Exception:  # noqa: BLE001 - inspect original outcome below.
                    break  # Inspect the original outcome below, then drain other resources.
            try:
                pending.result()
            except (Exception, asyncio.CancelledError) as exc:  # noqa: BLE001
                failures.append(exc)
                log.warning("datahub_close_drain_failed", error_type=type(exc).__name__)

        if self.directory_tasks:
            await finish_owned(asyncio.gather(*self.directory_tasks, return_exceptions=True))
        with self._probe_lock:
            tasks = [*self.tasks.values(), *self.probe_tasks.values()]
        for task in tasks:
            task.cancel()
        if tasks:
            await finish_owned(asyncio.gather(*tasks, return_exceptions=True))
        from .providers_wind_api import wait_for_idle
        from .worker_activity import SOURCES, drain_sources

        for source in sorted(SOURCES):
            await finish_owned(drain_sources(frozenset({source})))
        await finish_owned(wait_for_idle())
        if self.storage_runner is not None:
            await finish_owned(self.storage_runner.close())
        self.tasks.clear()
        with self._probe_lock:
            self.probe_tasks.clear()
        if failures:
            raise failures[0]
