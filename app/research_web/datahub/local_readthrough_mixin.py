"""LocalDataReader & Warehouse read-through, gap stitching, and tool telemetry mixin for DataHub."""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from core.observability import get_logger

from ..market_store import MarketStoreError
from ..store import StoreError
from . import providers
from .contracts import BusinessQuery, is_concrete_source

if TYPE_CHECKING:
    from .host_protocol import DataHubHostProtocol

    _MixinBase = DataHubHostProtocol
else:
    _MixinBase = object

log = get_logger(__name__)
_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _local_reader_today_shanghai(local_reader: Any) -> str:
    clock = getattr(local_reader, "clock", None)
    now = clock() if callable(clock) else datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(_SHANGHAI_TZ).date().isoformat()


def _build_local_gap_fallback_result(
    local_result: providers.Result,
    missing_dates: tuple[str, ...],
    *,
    today_only: bool,
    trailing_only: bool,
) -> providers.Result:
    """Build a clean local-lake result preserving historical rows when gap patching yields no rows."""
    max_local_date = max(
        (str(r.get("date") or "")[:10] for r in local_result.rows if r.get("date")),
        default=str(local_result.as_of or "")[:10],
    )
    if today_only:
        note = (
            f"当日 ({missing_dates[0]}) 日线尚未收盘或上游暂未发布，"
            f"已返回截至 {max_local_date} 的本地湖历史记录。"
        )
    elif trailing_only:
        note = (
            f"上游暂未返回尾部缺失日期 ({', '.join(missing_dates)}) 的日线数据，"
            f"已返回截至 {max_local_date} 的本地湖历史记录。"
        )
    else:
        sample = ", ".join(missing_dates[:5])
        suffix = f" 等 {len(missing_dates)} 日" if len(missing_dates) > 5 else ""
        note = (
            f"上游暂不可用或未返回缺失日期 ({sample}{suffix})，"
            f"已保留返回截至 {max_local_date} 的本地湖历史记录。"
        )
    limitations = list(local_result.limitations)
    if note not in limitations:
        limitations.append(note)
    fallback_meta = {
        **(local_result.metadata or {}),
        "local_store_hit": True,
        "local_store_trailing_gap_fallback": trailing_only,
        "local_store_gap_fallback": True,
        "local_store_trailing_today_unclosed": today_only,
        "local_store_unfilled_missing_dates": list(missing_dates),
        "quality_accepted": True,
    }
    return providers.Result(
        rows=list(local_result.rows),
        raw=list(local_result.raw),
        source_url=local_result.source_url,
        status="complete",
        pages_fetched=local_result.pages_fetched,
        provider_total=len(local_result.rows),
        pagination_complete=True,
        fields=dict(local_result.fields),
        as_of=max_local_date or local_result.as_of,
        raw_bytes=local_result.raw_bytes,
        provider_id=local_result.provider_id,
        limitations=limitations,
        metadata=fallback_meta,
    )


def _hub_pkg() -> Any:
    return sys.modules[__package__]


def _valid_gap_response(
    result: providers.Result, expected_source: str, actual_source: str, required: frozenset[str]
) -> bool:
    dates = [str(row.get("date") or "")[:10] for row in result.rows]
    return (
        result.status in {"complete", "snapshot"}
        and bool(required)
        and len(dates) == len(required)
        and set(dates) == required
        and actual_source == expected_source
        and result.provider_id in (None, expected_source)
    )


class DataHubLocalReadThroughMixin(_MixinBase):
    """Mixin encapsulating WorkDisk unified lake / warehouse read-through and gap stitching."""

    def _can_plan_wind_gaps(self, query: BusinessQuery) -> bool:
        """Only trusted warehouse raw-bar planning may defer the original span cap."""
        if (
            self.warehouse is None
            or self.storage_runner is None
            or not callable(getattr(self.warehouse, "missing_queries", None))
            or query.refresh
            or query.as_of is not None
            or query.source not in {"auto", "wind"}
            or query.capability != "market_bars"
            or query.parameters.get("asset_type") != "stock"
            or query.parameters.get("frequency") not in {"daily", "day", "1d"}
            or query.parameters.get("adjustment") != "none"
        ):
            return False
        from .providers_wind import validate_supported_query

        try:
            validate_supported_query(query, storage_read=True)
            validate_supported_query(query)
        except providers.ProviderError as exc:
            return str(exc) == "workload_too_large"
        return False

    async def _warehouse_read(
        self,
        sid: str,
        query: BusinessQuery,
        initial: Any,
        *,
        system_scope: bool = False,
    ) -> tuple[providers.Result | None, Any]:
        if self.warehouse is None or self.storage_runner is None:
            return None, initial
        resolution = initial
        excluded: frozenset[str] = frozenset()
        for _ in range(128):
            source = resolution.provider_id
            digest_before = self.source_configuration_digest(source)
            try:
                result = await self.storage_runner.run(
                    self.warehouse.read, query, source, digest_before
                )
            except MarketStoreError as exc:
                if (
                    str(exc)
                    in {
                        "warehouse_busy",
                        "warehouse_database_unavailable",
                        "warehouse_database_operation_failed",
                    }
                    and query.as_of is None
                ):
                    log.warning("datahub_warehouse_unavailable", code=str(exc))
                    return None, initial
                raise StoreError(
                    "资料仓读取或授权校验失败", "warehouse_read_rejected", 409
                ) from None
            if result is not None:
                if digest_before != self.source_configuration_digest(source):
                    raise StoreError(
                        "资料仓来源授权已变化", "data_source_authorization_changed", 409
                    )
                self._authorize_query(
                    sid,
                    query.model_copy(update={"source": source, "allow_fallback": False}),
                    storage_read=True,
                    system_scope=system_scope,
                )
                return result, resolution
            if query.source != "auto" and not query.allow_fallback:
                break
            excluded = excluded | {source}
            try:
                resolution = self._authorize_query(
                    sid,
                    query,
                    excluded_sources=excluded,
                    storage_read=True,
                    system_scope=system_scope,
                )
            except StoreError as exc:
                if exc.code in {
                    "data_capability_unavailable",
                    "data_capability_not_integrated",
                    "data_not_equivalent",
                    "data_outside_declared_scope",
                    "workload_too_large",
                    "invalid_date_range",
                    "invalid_adjustment",
                    "invalid_frequency",
                    "invalid_asset",
                    "invalid_asset_code",
                }:
                    log.info(
                        "datahub_warehouse_probe_exhausted",
                        source=source,
                        code=exc.code,
                    )
                    break
                raise
        return None, initial

    async def _local_store_read(
        self,
        sid: str,
        query: BusinessQuery,
        initial: Any,
        *,
        call_id: str | None = None,
        system_scope: bool = False,
        local_fallback: list[tuple[providers.Result, Any]] | None = None,
    ) -> tuple[providers.Result | None, Any]:
        if self.local_reader is None or not isinstance(query, BusinessQuery) or query.refresh:
            return None, initial
        plan_fn = getattr(self.local_reader, "plan_read_through", None)
        excluded: set[str] = set()
        for _ in range(16):
            if callable(plan_fn):
                if not excluded:
                    plan = await asyncio.to_thread(plan_fn, query)
                else:
                    catalog_sources = {
                        item["id"] for item in self.admission_catalog().get("sources", [])
                    } - excluded
                    if not catalog_sources:
                        return None, initial
                    plan = await asyncio.to_thread(
                        plan_fn,
                        query,
                        allowed_sources=catalog_sources,
                    )
                if plan is None:
                    return None, initial
                result = plan.local_result
                plan_status = getattr(plan, "status", "complete")
                missing_ranges = tuple(getattr(plan, "missing_ranges", ()) or ())
                missing_dates = tuple(getattr(plan, "missing_dates", ()) or ())
            else:
                if not excluded:
                    result = await asyncio.to_thread(
                        self.local_reader.read_for_business_query, query
                    )
                else:
                    catalog_sources = {
                        item["id"] for item in self.admission_catalog().get("sources", [])
                    } - excluded
                    if not catalog_sources:
                        return None, initial
                    result = await asyncio.to_thread(
                        self.local_reader.read_for_business_query,
                        query,
                        allowed_sources=catalog_sources,
                    )
                if result is None:
                    return None, initial
                plan_status = "complete"
                missing_ranges = missing_dates = ()

            hit_source = result.provider_id
            if query.source not in ("auto", hit_source) and not query.allow_fallback:
                log.info("datahub_local_source_mismatch", capability=query.capability)
                return None, initial
            if not is_concrete_source(hit_source):
                return None, initial
            meta = result.metadata
            sources = meta.get("local_store_sources", [hit_source])
            if not isinstance(sources, list) or not all(
                is_concrete_source(source) for source in sources
            ):
                log.info("datahub_local_source_unknown", capability=query.capability)
                return None, initial
            if hit_source not in sources or (
                query.source != "auto"
                and not query.allow_fallback
                and set(sources) != {query.source}
            ):
                return None, initial
            digests = {}
            bindings = {}
            resolutions = {}
            for source in sources:
                digest = self.source_configuration_digest(source)
                try:
                    resolutions[source] = self._authorize_query(
                        sid,
                        self._local_authorization_query(query, source, meta).model_copy(
                            update={"source": source, "allow_fallback": False}
                        ),
                        storage_read=True,
                        system_scope=system_scope,
                    )
                except StoreError as exc:
                    log.info("datahub_local_store_source_rejected", source=source, code=exc.code)
                    if query.source != "auto" and not query.allow_fallback:
                        raise
                    excluded.add(source)
                    break
                key = (
                    str(getattr(self.local_reader, "root", "")),
                    source,
                    str(meta.get("local_store_dataset_id") or ""),
                )
                expected = meta.get("configuration_digest")
                if expected is None:
                    expected = self._local_store_bound_digests.get(key)
                    bindings[key] = digest
                if expected is not None and expected != digest:
                    log.info("datahub_local_store_digest_mismatch", source=source)
                    if query.source != "auto" and not query.allow_fallback:
                        return None, initial
                    excluded.add(source)
                    break
                digests[source] = digest
            if len(digests) != len(sources):
                continue
            if any(self.source_configuration_digest(k) != v for k, v in digests.items()):
                raise StoreError("本地存储来源授权已变化", "data_source_authorization_changed", 409)
            self._local_store_bound_digests.update(bindings)
            resolution = resolutions[hit_source]
            meta.update(local_store_sources=sources, local_source_digests=digests)
            if plan_status == "complete":
                return result, resolution
            if not missing_ranges or not missing_dates or query.as_of is not None or not sources:
                return None, initial

            # Partial local hit: fetch ONLY the missing calendar/today gap ranges from upstream & stitch
            stitched = await self._stitch_local_gaps(
                sid,
                call_id or "local-gap",
                query,
                result,
                missing_ranges,
                missing_dates=missing_dates,
                system_scope=system_scope,
            )
            if stitched is not None:
                if any(self.source_configuration_digest(k) != v for k, v in digests.items()):
                    raise StoreError(
                        "补缺期间来源授权已变化", "data_source_authorization_changed", 409
                    )
                stitched_meta = stitched.metadata
                if isinstance(stitched_meta, dict):
                    stitched_sources = sorted(
                        set(sources) | set(stitched_meta.get("local_store_gap_sources") or ())
                    )
                    stitched_digests = dict(digests)
                    for g_src in stitched_sources:
                        if g_src not in stitched_digests and is_concrete_source(g_src):
                            stitched_digests[g_src] = self.source_configuration_digest(g_src)
                    stitched_meta["local_store_sources"] = stitched_sources
                    stitched_meta["local_source_digests"] = stitched_digests
                return stitched, resolution

            if result.rows and query.as_of is None:
                if any(self.source_configuration_digest(k) != v for k, v in digests.items()):
                    raise StoreError(
                        "补缺期间来源授权已变化", "data_source_authorization_changed", 409
                    )
                max_local_date = max(
                    (str(r.get("date") or "")[:10] for r in result.rows if r.get("date")),
                    default="",
                )
                is_trailing_only = bool(
                    max_local_date and all(d > max_local_date for d in missing_dates)
                )
                today_sh = _local_reader_today_shanghai(self.local_reader)
                if is_trailing_only and missing_dates == (today_sh,):
                    log.info(
                        "datahub_local_trailing_today_fallback",
                        capability=query.capability,
                        missing_date=today_sh,
                        local_rows=len(result.rows),
                        max_local_date=max_local_date,
                    )
                    return (
                        _build_local_gap_fallback_result(
                            result,
                            missing_dates,
                            today_only=True,
                            trailing_only=True,
                        ),
                        resolution,
                    )
                if local_fallback is not None:
                    local_fallback.append(
                        (
                            _build_local_gap_fallback_result(
                                result,
                                missing_dates,
                                today_only=False,
                                trailing_only=is_trailing_only,
                            ),
                            resolution,
                        )
                    )
            return None, initial
        return None, initial

    async def _stitch_local_gaps(
        self,
        sid: str,
        call_id: str,
        query: BusinessQuery,
        local_result: providers.Result,
        missing_ranges: tuple[tuple[str, str], ...],
        *,
        missing_dates: tuple[str, ...],
        system_scope: bool = False,
    ) -> providers.Result | None:
        """Fetch only missing calendar/today date ranges from upstream and stitch with local rows."""
        upstream_rows: list[dict[str, Any]] = []
        combined_raw: list[bytes] = list(local_result.raw)
        fetched_ranges: list[list[str]] = []
        gap_sources: list[str] = []

        parent_deadline = self.query_deadlines.get(
            (sid, call_id), _hub_pkg().time.monotonic() + _hub_pkg().TOTAL_DEADLINE
        )
        for gap_start, gap_end in missing_ranges:
            required = frozenset(d for d in missing_dates if gap_start <= d <= gap_end)
            gap_params = {**query.parameters, "start_date": gap_start, "end_date": gap_end}
            gap_query = query.model_copy(
                update={
                    "parameters": gap_params,
                    "refresh": True,
                    "source": local_result.provider_id,
                    "allow_fallback": False,
                }
            )
            try:
                gap_initial = self._authorize_query(
                    sid,
                    gap_query,
                    storage_read=False,
                    system_scope=system_scope,
                )
                gap_res, gap_resolution = await self._execute_business(
                    sid,
                    call_id,
                    gap_query,
                    gap_initial,
                    parent_deadline=parent_deadline,
                    gap_dates=required,
                    system_scope=system_scope,
                )
            except (StoreError, providers.ProviderError) as exc:
                log.warning(
                    "datahub_local_gap_patch_failed",
                    gap_start=gap_start,
                    gap_end=gap_end,
                    error=str(exc),
                )
                return None

            if not local_result.provider_id or not _valid_gap_response(
                gap_res, local_result.provider_id, gap_resolution.provider_id, required
            ):
                log.warning(
                    "datahub_local_gap_patch_incomplete",
                    gap_start=gap_start,
                    gap_end=gap_end,
                    status=gap_res.status,
                )
                return None
            upstream_rows.extend(gap_res.rows)
            combined_raw.extend(gap_res.raw)
            fetched_ranges.append([gap_start, gap_end])
            gap_sources.append(gap_resolution.provider_id)

        if {str(row.get("date") or "")[:10] for row in upstream_rows} != set(missing_dates):
            log.warning("datahub_local_gap_dates_incomplete")
            return None
        # Deterministic stitch: local rows first, upstream gap rows override overlapping dates
        by_date: dict[str, dict[str, Any]] = {}
        for row in local_result.rows:
            d = str(row.get("date") or "")[:10]
            if d:
                by_date[d] = row
        for row in upstream_rows:
            d = str(row.get("date") or "")[:10]
            if d:
                by_date[d] = row
        merged_rows = [by_date[k] for k in sorted(by_date.keys())]
        if not merged_rows:
            return None

        merged_meta = {
            **(local_result.metadata or {}),
            "local_store_hit": True,
            "local_store_stitched": True,
            "local_store_gap_ranges": fetched_ranges,
            "local_store_gap_sources": sorted(set(gap_sources)),
            "local_store_local_rows": len(local_result.rows),
            "local_store_upstream_rows": len(upstream_rows),
            "quality_accepted": True,
        }
        return providers.Result(
            rows=merged_rows,
            raw=combined_raw,
            source_url=local_result.source_url,
            status="complete",
            pages_fetched=local_result.pages_fetched + len(fetched_ranges),
            provider_total=len(merged_rows),
            pagination_complete=True,
            fields=dict(local_result.fields),
            as_of=max((str(r.get("date") or "") for r in merged_rows), default=local_result.as_of),
            raw_bytes=sum(len(b) for b in combined_raw),
            provider_id=local_result.provider_id,
            metadata=merged_meta,
        )

    def _record_tool_telemetry(
        self,
        tool_name: str,
        *,
        started_monotonic: float,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> None:
        if not tool_name:
            return
        latency_ms = max(1, round((self._monotonic() - started_monotonic) * 1000))
        if isinstance(result, dict):
            raw_status = str(result.get("status") or "")
            if result.get("data_success"):
                status = "ok"
            elif raw_status in {"completed", "complete", "snapshot", "empty", "partial"}:
                status = "degraded"
            else:
                status = "error"
            source = str(result.get("source") or result.get("provider") or "")
            cache_hit = bool(result.get("cache_hit"))
            row_count = int(result.get("row_count") or 0)
            resolved_error = str(error_code or result.get("error_code") or "")
        else:
            status = "error"
            source = ""
            cache_hit = False
            row_count = 0
            resolved_error = str(error_code or "execution_failed")
        self.tool_telemetry[tool_name] = {
            "tool_name": tool_name,
            "last_source": source,
            "last_status": status,
            "last_latency_ms": latency_ms,
            "last_cache_hit": cache_hit,
            "last_row_count": row_count,
            "last_at": datetime.now(UTC).isoformat(),
            "last_error_code": resolved_error,
        }

    def get_tool_telemetry(self) -> dict[str, dict[str, Any]]:
        """Return a shallow snapshot of each tool's most recent DataHub execution."""
        return {name: dict(entry) for name, entry in self.tool_telemetry.items()}
