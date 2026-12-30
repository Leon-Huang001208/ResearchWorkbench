"""One in-process DataHub shared by read-only Web and approved native tools."""

import asyncio
import hashlib
import hmac
import json
import math
import os
import re
import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from threading import RLock
from typing import Any
from uuid import uuid4

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import MaintenanceBusy
from research_workbench_entrypoint.resident.admission import admission as resident_admission

from ..market_store import MarketStoreError
from ..store import StoreError
from . import providers
from .broker import resolve
from .catalog import build_catalog, catalog_detail
from .connection_center import build_connection_center
from .connections import (
    SUPPORTED_CONFIGURATION_SOURCES,
    MySQLConnectionStore,
    canonical_source_id,
)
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
from .reliability import TOTAL_DEADLINE, CircuitBreaker, execute, failure_code
from .security import load_control
from .snapshots import SYSTEM_SCOPES, Snapshots
from .storage_activity import StorageOperationCancelled, StorageRunner

log = get_logger(__name__)
__all__ = ["SYSTEM_SCOPES", "BusinessQuery", "DataHub", "ToolExecutionRequest", "load_control"]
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


class DataHub:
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

    def _latest_probes(self):
        with self._probe_lock:
            self._prune_probes_locked()
            completed = [p.copy() for p in self.probes.values() if p.get("status") == "completed"]
        # Configuration checks can perform I/O and must not block probe writers.
        latest: dict[str, dict] = {}
        for probe in completed:
            if probe.get("configuration_digest") != self.source_configuration_digest(
                probe["source_id"]
            ):
                continue
            current = latest.get(probe["source_id"])
            if current is None or probe["completed_at"] > current["completed_at"]:
                latest[probe["source_id"]] = probe
        return latest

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

    @staticmethod
    def _connection_refs(source, status):
        if canonical_source_id(source) not in {"zhiqiu", "gsdatabase", "ifind"}:
            return {"default": status.get("configured", True)}
        return {
            DataHub._account_ref(source, account["id"]): bool(account.get("secret_configured"))
            for account in status.get("accounts", [])
        }

    @staticmethod
    def _account_ref(source, account_id):
        return hashlib.sha256(f"{source}:{account_id}".encode()).hexdigest()[:24]

    def _record_execution_health(self, sid, query, configuration_digest, result):
        """Only the actual provider boundary may create this bounded evidence."""
        if (
            query.capability == "external_data"
            and query.parameters.get("dataset", "catalog") == "catalog"
        ):
            return  # Local inventory is not an upstream request or an entitlement test.
        source = query.source
        try:
            current = self.source_configuration_digest(source)
            ref = "default"
            if canonical_source_id(source) in {"zhiqiu", "gsdatabase", "ifind"}:
                account_id = (result.metadata or {}).get("account_id")
                refs = self._connection_refs(source, self.connections.source_status(source))
                ref = self._account_ref(source, account_id) if isinstance(account_id, str) else None
                if not refs.get(ref):
                    # Pool-level results cannot validate any individual account.
                    ref = None
        except (StoreError, OSError, RuntimeError, ValueError):
            log.warning("datahub_execution_health_authority_unknown")
            return
        if configuration_digest != current:
            return
        successful = (
            result.status in {"complete", "snapshot"} and bool(result.rows) and not result.missing
        )
        status = (
            "success"
            if successful
            else (
                "empty"
                if result.status == "empty"
                or (result.status in {"complete", "snapshot"} and not result.rows)
                else "partial" if result.status == "partial" or result.missing else "failed"
            )
        )
        code = (
            None
            if successful
            else failure_code(result)
            or {"empty": "provider_empty", "partial": "provider_partial"}.get(
                status, "provider_error"
            )
        )
        now = datetime.now(UTC)
        ttl = min(300.0, self.probe_ttl_seconds)
        key = source, query.capability, configuration_digest, ref
        with self._execution_lock:
            self._execution_health.pop(key, None)
            self._execution_health[key] = {
                "sid": sid,
                "query": query,
                "expires_monotonic": self._monotonic() + ttl,
                "evidence": {
                    "connection_ref": ref,
                    "capability": query.capability,
                    "status": status,
                    "failure_code": code,
                    "completed_at": now.isoformat(),
                    "expires_at": (now + timedelta(seconds=ttl)).isoformat(),
                    "basis": "actual_provider_call",
                    "cache_validates_upstream": False,
                },
            }
            while len(self._execution_health) > min(256, self.max_retained_probes):
                self._execution_health.pop(next(iter(self._execution_health)))
        log.info(
            "datahub_execution_health_recorded",
            source=source,
            capability=query.capability,
            status=status,
        )

    def _latest_execution_health(self):
        """Current authorization and exact configuration govern evidence reuse."""
        latest: dict[str, list[dict]] = {}
        with self._execution_lock:
            records = list(self._execution_health.items())
        for key, record in records:
            source, _capability, configuration, _ref = key
            try:
                if record[
                    "expires_monotonic"
                ] > self._monotonic() and configuration == self.source_configuration_digest(source):
                    self._authorize_query(
                        record["sid"], record["query"], system_scope=record["sid"] in SYSTEM_SCOPES
                    )
                    latest.setdefault(source, []).append(dict(record["evidence"]))
                    continue
            except (StoreError, OSError, RuntimeError, ValueError):
                log.warning("datahub_execution_health_authority_unknown")
            with self._execution_lock:
                if self._execution_health.get(key) is record:
                    self._execution_health.pop(key)
        return latest

    @staticmethod
    def _check_execution_budget(deadline: float | None) -> None:
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise asyncio.CancelledError
        if deadline is not None and time.monotonic() >= deadline:
            raise providers.ProviderError("deadline")

    async def _fetch_with_execution_health(
        self, sid, query, configuration_digest, *, business_query=None, deadline=None
    ):
        evidence_query = business_query or query
        try:
            result = await providers.fetch(
                query, transport=self.transport, connections=self.connections
            )
            self._check_execution_budget(deadline)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # Retain original execution failure, redact health.
            safe = str(exc) if isinstance(exc, providers.ProviderError) else "provider_error"
            result = providers.Result(status="failed", limitations=[safe])
            if isinstance(evidence_query, BusinessQuery):
                self._record_execution_health(sid, evidence_query, configuration_digest, result)
            raise
        if isinstance(evidence_query, BusinessQuery):
            self._record_execution_health(sid, evidence_query, configuration_digest, result)
        return result

    def connection_center(self):
        return build_connection_center(self.catalog(), self.connections)

    def directory_fingerprint(self) -> str:
        """Reauthorize the account's explicit Tinysoft stock search without a session."""
        if self.closed:
            raise StoreError("资产目录服务已关闭", "asset_directory_closed", 503)
        query = BusinessQuery(
            capability="search_assets",
            source="tinysoft",
            allow_fallback=False,
            parameters={"query": "", "asset_type": "stock"},
        )
        resolution = resolve(
            query, probes=self._latest_probes(), connection_statuses=self.connections.statuses()
        )
        if resolution.provider_id != "tinysoft":
            raise StoreError("资产目录来源不可用", "asset_directory_unauthorized", 409)
        return self.source_configuration_digest("tinysoft")

    async def asset_directory(self) -> dict:
        """Load authorized directory data only; never create a research session."""
        try:
            with resident_admission():
                return await self._asset_directory()
        except MaintenanceBusy as exc:
            log.info("datahub_directory_deployment_busy")
            raise StoreError("正在安全更新，请稍后重新搜索", "deployment_busy", 503) from exc

    async def _asset_directory(self) -> dict:
        """Keep the deployment admission lease through actual SDK completion."""
        from ..tenant_policy import local_data_bridge_required

        if local_data_bridge_required():
            raise StoreError(
                "服务器租户模式禁止使用宿主天软目录", "local_data_bridge_required", 403
            )
        from .providers_cjpy import fetch_directory

        revision = self.directory_fingerprint()
        task = asyncio.current_task()
        if task is not None:
            self.directory_tasks.add(task)
        try:
            token = await asyncio.to_thread(self.connections.read_source_secret, "tinysoft")
            if self.directory_fingerprint() != revision:
                raise StoreError("资产目录配置已变化", "asset_directory_authorization_changed", 409)
            value = await fetch_directory(token=token)
            if self.directory_fingerprint() != revision:
                raise StoreError("资产目录配置已变化", "asset_directory_authorization_changed", 409)
            return value
        except Exception as exc:
            log.warning("datahub_asset_directory_failed", error_type=type(exc).__name__)
            raise
        finally:
            if task is not None:
                self.directory_tasks.discard(task)

    def source_configuration_digest(self, source_id: str) -> str:
        """Return a canonical digest of safe configuration metadata only."""

        private = canonical_source_id(source_id) in SUPPORTED_CONFIGURATION_SOURCES
        semantics: dict[str, str] = {}
        if source_id == "akshare":
            from .providers_akshare import SEMANTICS_REVISION

            semantics["provider_semantics_revision"] = SEMANTICS_REVISION
        elif source_id == "ext_tech_industry":
            semantics["provider_semantics_revision"] = "fred-latest-valid-v2"
        elif source_id == "baostock":
            from .providers_baostock import SEMANTICS_REVISION

            semantics["provider_semantics_revision"] = SEMANTICS_REVISION
        elif source_id == "openbb":
            from .providers_openbb import CONTRACT

            semantics["provider_semantics_revision"] = CONTRACT
        elif source_id == "tinysoft":
            from .adjustment_contract import CONTRACT_VERSION, DEFINITION_SHA256

            semantics.update(
                adjustment_contract_version=CONTRACT_VERSION,
                adjustment_definition_sha256=DEFINITION_SHA256,
            )
        elif source_id in {"ext_worldbank", "ext_bls", "ext_ths"}:
            semantics["provider_semantics_revision"] = "official-numeric-envelope-v1"
        payload = json.dumps(
            {
                "status": (
                    self.connections.source_status(source_id)
                    if private
                    else {"source_id": source_id}
                ),
                "revision": self.connections.configuration_revision(source_id),
                "namespace": self.connections.credential_service,
                **semantics,
            },
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def catalog_capability(self, capability_id):
        return catalog_detail("capability", capability_id, catalog=self.catalog())

    def catalog_source(self, source_id):
        return catalog_detail("source", source_id, catalog=self.catalog())

    def _probe_source_descriptor(self, source_id):
        # Probing needs only registration and admission, never session evidence.
        return catalog_detail("source", source_id, catalog=self.admission_catalog())

    def start_probe(self, source_id, idempotency_key):
        return self._start_probe(source_id, idempotency_key, wait=False)

    def _start_probe(self, source_id, idempotency_key, *, wait):
        if not re.fullmatch(r"[a-z0-9_]{1,64}", source_id):
            raise StoreError("数据来源标识非法")
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", idempotency_key):
            raise StoreError("Idempotency-Key 格式非法")
        if self._probe_source_descriptor(source_id) is None:
            raise StoreError("数据来源不存在")
        digest = self.source_configuration_digest(source_id)
        key = (source_id, idempotency_key, digest)
        with self._probe_lock:
            self._prune_probes_locked()
            probe_id = self.probe_keys.get(key)
            if probe_id is None:
                probe_id = str(uuid4())
                self.probes[probe_id] = {
                    "id": probe_id,
                    "source_id": source_id,
                    "configuration_digest": digest,
                    "status": "checking",
                    "health": "checking",
                    "failure_code": None,
                    "duration_ms": None,
                    "last_checked_at": None,
                    "completed_at": None,
                    "retained_until": None,
                }
                self.probe_keys[key] = probe_id
                self.probe_tasks[probe_id] = asyncio.create_task(
                    self._probe(probe_id), name=f"datahub-probe-{source_id}"
                )
            if wait:
                self._probe_waiters[probe_id] = self._probe_waiters.get(probe_id, 0) + 1
            return self.probes[probe_id].copy()

    async def _probe(self, probe_id):
        with self._probe_lock:
            record = self.probes[probe_id].copy()
        source_id = record["source_id"]
        started = time.monotonic()
        try:
            source = await asyncio.to_thread(self._probe_source_descriptor, source_id)
            state = source["readiness"]["integration_state"]
            if source_id in {"wind", "ifind"}:
                configuration = await asyncio.to_thread(
                    self.connections.source_configuration, source_id
                )
                if configuration is None:
                    outcome = {"health": "unavailable", "failure_code": state}
                else:
                    outcome = await asyncio.wait_for(
                        self.probe_runner(
                            source_id,
                            configuration.model_dump(),
                            self.connections.read_source_secret,
                        ),
                        timeout=PROBE_TIMEOUT,
                    )
            elif state != "ready":
                outcome = {"health": "unavailable", "failure_code": state}
            else:
                outcome = await asyncio.wait_for(
                    providers.probe(
                        source_id, transport=self.transport, connections=self.connections
                    ),
                    timeout=PROBE_TIMEOUT,
                )
            checked = datetime.now(UTC).isoformat()
            record.update(
                status="completed",
                health=outcome["health"],
                failure_code=outcome.get("failure_code"),
                duration_ms=max(0, round((time.monotonic() - started) * 1000)),
                last_checked_at=checked,
                completed_at=checked,
                retained_until=self._monotonic() + self.probe_ttl_seconds,
            )
            log.info("datahub_probe_completed", source=source_id, health=record["health"])
        except asyncio.CancelledError:
            checked = datetime.now(UTC).isoformat()
            record.update(
                status="cancelled",
                health="untested",
                failure_code="probe_cancelled",
                completed_at=checked,
                retained_until=self._monotonic() + self.probe_ttl_seconds,
            )
            raise
        except TimeoutError as exc:
            checked = datetime.now(UTC).isoformat()
            record.update(
                status="completed",
                health="unavailable",
                failure_code="probe_timeout",
                duration_ms=max(0, round((time.monotonic() - started) * 1000)),
                last_checked_at=checked,
                completed_at=checked,
                retained_until=self._monotonic() + self.probe_ttl_seconds,
            )
            log.warning("datahub_probe_timed_out", source=source_id, error_type=type(exc).__name__)
        except Exception as exc:  # noqa: BLE001 - probe boundary must close vendor errors.
            checked = datetime.now(UTC).isoformat()
            record.update(
                status="completed",
                health="unavailable",
                failure_code="probe_failed",
                duration_ms=max(0, round((time.monotonic() - started) * 1000)),
                last_checked_at=checked,
                completed_at=checked,
                retained_until=self._monotonic() + self.probe_ttl_seconds,
            )
            log.warning("datahub_probe_failed", source=source_id, error_type=type(exc).__name__)
        finally:
            with self._probe_lock:
                self.probes[probe_id] = record
                if record.get("status") in {"completed", "cancelled", "failed"}:
                    self._mark_probe_terminal(probe_id)
                self.probe_tasks.pop(probe_id, None)
                self._prune_probes_locked()
            if record.get("status") == "completed":
                self._notify_probe_listeners(source_id, record)

    def add_probe_listener(self, listener) -> None:
        with self._probe_lock:
            if callable(listener) and listener not in self._probe_listeners:
                self._probe_listeners.append(listener)

    def _notify_probe_listeners(self, source_id: str, record: dict) -> None:
        with self._probe_lock:
            listeners = tuple(self._probe_listeners)
        for listener in listeners:
            try:
                listener(source_id, record.copy())
            except Exception as exc:  # noqa: BLE001 - listener faults must not break probes.
                log.warning(
                    "datahub_probe_listener_failed",
                    source=source_id,
                    error_type=type(exc).__name__,
                )

    def _mark_probe_terminal(self, probe_id: str) -> None:
        self._probe_completion_counter += 1
        self._probe_completion_order[probe_id] = self._probe_completion_counter

    def _prune_probes_locked(self) -> None:
        now = self._monotonic()
        protected_ids = {probe_id for probe_id, count in self._probe_waiters.items() if count > 0}
        terminal_ids = sorted(
            (
                probe_id
                for probe_id, probe in self.probes.items()
                if probe.get("status") in {"completed", "cancelled", "failed"}
            ),
            key=lambda probe_id: self._probe_completion_order.get(probe_id, 0),
        )
        remove_ids = {
            probe_id
            for probe_id in terminal_ids
            if probe_id not in protected_ids
            if self.probes[probe_id].get("retained_until", now) <= now
        }
        retained_ids = [probe_id for probe_id in terminal_ids if probe_id not in remove_ids]
        excess = len(retained_ids) - self.max_retained_probes
        for probe_id in retained_ids:
            if excess <= 0:
                break
            if probe_id in protected_ids:
                continue
            remove_ids.add(probe_id)
            excess -= 1
        for probe_id in remove_ids:
            self.probes.pop(probe_id, None)
            self.probe_tasks.pop(probe_id, None)
            self._probe_completion_order.pop(probe_id, None)
        for key, probe_id in list(self.probe_keys.items()):
            if probe_id in remove_ids or probe_id not in self.probes:
                self.probe_keys.pop(key, None)

    def probe(self, probe_id):
        with self._probe_lock:
            self._prune_probes_locked()
            try:
                return self.probes[probe_id].copy()
            except KeyError as exc:
                raise StoreError("检测记录不存在") from exc

    async def run_probe(self, source_id: str, idempotency_key: str) -> dict:
        """Start and await one legacy-compatible probe for coordinator callers."""

        record = self._start_probe(source_id, idempotency_key, wait=True)
        probe_id = record["id"]
        try:
            with self._probe_lock:
                task = self.probe_tasks.get(probe_id)
            if task is not None:
                await asyncio.shield(task)
            return self.probe(probe_id)
        finally:
            with self._probe_lock:
                self._probe_waiters[probe_id] -= 1
                if not self._probe_waiters[probe_id]:
                    del self._probe_waiters[probe_id]
                self._prune_probes_locked()

    def restore_probe_statuses(self, probes: dict[str, dict]) -> None:
        """Hydrate safe persisted evidence without reusing credentials or payload data."""

        for source_id, value in probes.items():
            if (
                self._probe_source_descriptor(source_id) is None
                or value.get("status") != "completed"
            ):
                continue
            probe_id = f"restored:{source_id}"
            record = {
                "id": probe_id,
                "source_id": source_id,
                "status": "completed",
                "health": value.get("health", "untested"),
                "failure_code": value.get("failure_code"),
                "duration_ms": value.get("duration_ms"),
                "last_checked_at": value.get("last_checked_at"),
                "completed_at": value.get("completed_at") or value.get("last_checked_at"),
                "retained_until": self._monotonic() + self.probe_ttl_seconds,
            }
            with self._probe_lock:
                self.probes[probe_id] = record
                self._mark_probe_terminal(probe_id)
        with self._probe_lock:
            self._prune_probes_locked()

    def detail(self, sid, did):
        return {
            **self.snapshots.detail(sid, did),
            "cache_hit": self.cache_hits.get((sid, did), False),
        }

    def summaries(self, sid):
        keys = {
            "id",
            "dataset_id",
            "name",
            "source",
            "provider",
            "capability",
            "attempted_sources",
            "source_url",
            "status",
            "row_count",
            "requested_range",
            "actual_range",
            "pagination_complete",
            "retrieved_at",
            "cache_hit",
            "limitations",
            "missing",
            "pages_fetched",
            "provider_total",
            "as_of",
            "files",
            "asset_history",
            "snapshot_kind",
        }
        summaries = []
        for item in self.list(sid):
            summary = {key: value for key, value in item.items() if key in keys}
            if item.get("snapshot_kind") == "mcp_evidence":
                summary["admission"] = item.get("provider_metadata", {}).get(
                    "admission", {"status": "clue", "report_admitted": False}
                )
            history = summary.get("asset_history")
            if isinstance(history, dict):
                summary["asset_history"] = {
                    key: value
                    for key, value in history.items()
                    if key not in {"raw_rows", "factors", "inputs", "configuration_digest"}
                }
            summaries.append(summary)
        return summaries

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

    def _can_plan_wind_gaps(self, query):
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

    async def _warehouse_read(self, sid, query, initial, *, system_scope=False):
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
        sid,
        query,
        initial,
        *,
        call_id: str | None = None,
        system_scope: bool = False,
    ):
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
                        DataHub._local_authorization_query(query, source, meta).model_copy(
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
            return None, initial
        return None, initial

    async def _stitch_local_gaps(
        self,
        sid,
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
            (sid, call_id), time.monotonic() + TOTAL_DEADLINE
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

            if not _valid_gap_response(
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
                    if self.runtime_health.available(health_key(resolved)):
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
            epoch = self.runtime_health.begin(key)
            accepted = False
            code = None
            try:
                result = await self._fetch_with_execution_health(
                    sid, request, configuration, business_query=business_query, deadline=deadline
                )
                code = failure_code(result)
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
                raise
            except TimeoutError:
                code = "provider_timeout"
                raise
            except asyncio.CancelledError:
                if time.monotonic() >= deadline:
                    code = "deadline"
                raise
            finally:
                self.runtime_health.record(key, accepted=accepted, code=code, epoch=epoch)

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

    @staticmethod
    def _is_preopen_empty_market_quotes(rows) -> bool:
        if not rows:
            return True
        has_pos_amount = False
        has_amount_key = False
        has_valid_price = False
        has_nonzero_pct = False
        for row in rows:
            if not isinstance(row, dict):
                continue
            status = str(row.get("trade_status") or "").lower()
            if status in {"suspended", "unlisted", "delisted"}:
                continue
            if "amount" in row:
                has_amount_key = True
                amt = row.get("amount")
                if (
                    isinstance(amt, (int, float))
                    and not isinstance(amt, bool)
                    and math.isfinite(amt)
                    and amt > 0
                ):
                    has_pos_amount = True
            px = row.get("price")
            if (
                isinstance(px, (int, float))
                and not isinstance(px, bool)
                and math.isfinite(px)
                and px > 0
            ):
                has_valid_price = True
            pct = row.get("change_pct")
            if (
                isinstance(pct, (int, float))
                and not isinstance(pct, bool)
                and math.isfinite(pct)
                and pct != 0
            ):
                has_nonzero_pct = True
            if has_pos_amount and has_valid_price:
                return False
        if not has_valid_price:
            return True
        if has_amount_key and not has_pos_amount:
            return True
        return not has_pos_amount and not has_nonzero_pct

    @staticmethod
    def _is_preopen_empty_sector_flows(rows) -> bool:
        if not rows:
            return True
        for row in rows:
            if not isinstance(row, dict):
                continue
            val = row.get("main_net")
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                return False
        return True

    def _read_snapshot_rows(self, sid: str, dataset_id: str | None):
        if not isinstance(dataset_id, str) or not dataset_id:
            return []
        try:
            raw = self.snapshots.read(sid, dataset_id, "rows.json")
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except (StoreError, ValueError, TypeError):
            return []

    def _last_valid_session_path(self, fingerprint: str):
        safe_fp = re.sub(r"[^a-zA-Z0-9_-]", "", str(fingerprint or ""))[:64]
        if not safe_fp:
            return None
        return self.store.root / "market-cache" / "last-valid-sessions" / f"{safe_fp}.json"

    def _save_last_valid_market_session(self, fingerprint: str, current: dict, rows) -> None:
        path = self._last_valid_session_path(fingerprint)
        if path is None or not rows:
            return
        trade_date = str(current.get("as_of") or current.get("retrieved_at") or "")[:10]
        payload = {
            "schema_version": 2,
            "authorization_fingerprint": current.get("authorization_fingerprint"),
            "query_fingerprint": fingerprint,
            "dataset_id": current.get("dataset_id"),
            "provider": current.get("provider"),
            "source": current.get("source"),
            "as_of": current.get("as_of"),
            "retrieved_at": current.get("retrieved_at"),
            "trade_date": trade_date,
            "status": current.get("status"),
            "row_count": len(rows),
            "provider_metadata": dict(current.get("provider_metadata") or {}),
            "limitations": list(current.get("limitations") or []),
            "rows": rows,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".tmp-{uuid4().hex[:8]}")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            log.warning(
                "datahub_market_last_valid_save_failed",
                error_type=type(exc).__name__,
            )

    def _load_last_valid_market_session(self, fingerprint: str) -> dict | None:
        path = self._last_valid_session_path(fingerprint)
        if path is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("rows"), list) and data["rows"]:
                return data
        except (OSError, ValueError, TypeError) as exc:
            log.warning(
                "datahub_market_last_valid_read_failed",
                error_type=type(exc).__name__,
            )
        return None

    def _market_history_authorized(self, sid, query, candidate):
        meta = candidate.get("provider_metadata", {})
        if not isinstance(meta, dict) or candidate.get("query_fingerprint") != query.fingerprint():
            return False
        try:
            self._authorize_query(
                sid,
                query,
                provider=candidate.get("provider"),
                cached=True,
                cached_metadata=meta,
                authorization_fingerprint=candidate.get("authorization_fingerprint"),
                storage_read=meta.get("local_store_hit") is True
                or meta.get("warehouse_hit") is True,
                system_scope=True,
            )
        except StoreError as exc:
            log.info("datahub_market_history_rejected", code=exc.code)
            return False
        return True

    def _apply_market_preopen_session_policy(
        self, sid: str, query: BusinessQuery, current: dict
    ) -> dict:
        """Persist valid market sessions; during pre-open blank windows, serve previous valid session."""
        is_full_quotes = (
            query.capability == "market_snapshot"
            and not query.parameters.get("assets")
            and not query.parameters.get("query")
        )
        is_today_flows = (
            query.capability == "index_data"
            and query.parameters.get("dataset") in {"flows", "technicals"}
            and (query.parameters.get("period") or "today") == "today"
        )
        if not (is_full_quotes or is_today_flows):
            return current

        target_fp = query.fingerprint()
        current_rows = self._read_snapshot_rows(sid, current.get("dataset_id"))
        is_empty = (
            self._is_preopen_empty_market_quotes(current_rows)
            if is_full_quotes
            else self._is_preopen_empty_sector_flows(current_rows)
        )
        if not is_empty:
            self._save_last_valid_market_session(target_fp, current, current_rows)
            return current

        saved = self._load_last_valid_market_session(target_fp)
        if saved is not None and self._market_history_authorized(sid, query, saved):
            saved_rows = saved["rows"]
            saved_empty = (
                self._is_preopen_empty_market_quotes(saved_rows)
                if is_full_quotes
                else self._is_preopen_empty_sector_flows(saved_rows)
            )
            if not saved_empty:
                prev_day = str(saved.get("trade_date") or saved.get("as_of") or "")[:10]
                meta = dict(saved.get("provider_metadata") or {})
                meta["previous_session_fallback"] = True
                meta["fallback_reason"] = "market_pre_open"
                if prev_day:
                    meta["fallback_trade_date"] = prev_day
                limitations = list(saved.get("limitations") or [])
                note = (
                    f"当前 A 股尚未开盘，已自动展示前一有效交易日（{prev_day}）数据。"
                    if prev_day
                    else "当前 A 股尚未开盘，已自动展示前一有效交易日数据。"
                )
                if note not in limitations:
                    limitations.append(note)
                log.info(
                    "datahub_market_preopen_fallback",
                    capability=query.capability,
                    trade_date=prev_day,
                    source="last_valid_session",
                )
                return {
                    **current,
                    "source": saved.get("source") or current.get("source"),
                    "provider": saved["provider"],
                    "authorization_fingerprint": saved["authorization_fingerprint"],
                    "as_of": saved.get("as_of") or current.get("as_of"),
                    "retrieved_at": saved.get("retrieved_at") or current.get("retrieved_at"),
                    "status": saved.get("status") or "complete",
                    "data_success": True,
                    "cache_hit": True,
                    "row_count": len(saved_rows),
                    "sample": bounded_sample(saved_rows[:3]),
                    "provider_metadata": meta,
                    "limitations": limitations,
                    "_fallback_rows": saved_rows,
                }

        fallback = self._fallback_previous_market_snapshot(sid, query, current)
        return fallback if fallback is not None else current

    def _fallback_previous_market_snapshot(
        self, sid: str, query: BusinessQuery, current: dict
    ) -> dict | None:
        """Secondary scan over rolling datahub_system/market snapshots if last-valid cache is absent."""
        is_full_quotes = (
            query.capability == "market_snapshot"
            and not query.parameters.get("assets")
            and not query.parameters.get("query")
        )
        is_today_flows = (
            query.capability == "index_data"
            and query.parameters.get("dataset") in {"flows", "technicals"}
            and (query.parameters.get("period") or "today") == "today"
        )
        target_fp = query.fingerprint()
        current_did = current.get("dataset_id")
        for candidate in self.list(sid):
            cand_did = candidate.get("dataset_id")
            if not cand_did or cand_did == current_did:
                continue
            if candidate.get("query_fingerprint") != target_fp:
                continue
            if candidate.get("status") not in {"complete", "snapshot", "partial"}:
                continue
            if not self._market_history_authorized(sid, query, candidate):
                continue
            cand_rows = self._read_snapshot_rows(sid, cand_did)
            if is_full_quotes and self._is_preopen_empty_market_quotes(cand_rows):
                continue
            if is_today_flows and self._is_preopen_empty_sector_flows(cand_rows):
                continue
            fallback = self.short(sid, candidate, cache_hit=True)
            self._save_last_valid_market_session(target_fp, fallback, cand_rows)
            prev_day = str(candidate.get("as_of") or candidate.get("retrieved_at") or "")[:10]
            meta = dict(fallback.get("provider_metadata") or {})
            meta["previous_session_fallback"] = True
            meta["fallback_reason"] = "market_pre_open"
            if prev_day:
                meta["fallback_trade_date"] = prev_day
            fallback["provider_metadata"] = meta
            limitations = list(fallback.get("limitations") or [])
            note = (
                f"当前 A 股尚未开盘，已自动展示前一有效交易日（{prev_day}）数据。"
                if prev_day
                else "当前 A 股尚未开盘，已自动展示前一有效交易日数据。"
            )
            if note not in limitations:
                limitations.append(note)
            fallback["limitations"] = limitations
            log.info(
                "datahub_market_preopen_fallback",
                capability=query.capability,
                trade_date=prev_day,
                dataset_id=cand_did,
            )
            return fallback
        return None

    def _cached_system_index_snapshot(self, sid: str, query: BusinessQuery) -> dict:
        """Zero-write cache-only lookup for system index_set queries when refresh=False."""
        self._authorize_query(sid, query, storage_read=False, system_scope=True)
        target_fp = query.fingerprint()
        for candidate in self.list(sid):
            if candidate.get("query_fingerprint") != target_fp or candidate.get("status") not in {
                "complete",
                "snapshot",
                "partial",
                "empty",
            }:
                continue
            try:
                self._authorize_query(
                    sid,
                    query,
                    provider=candidate.get("provider"),
                    cached=True,
                    cached_metadata=candidate.get("provider_metadata"),
                    authorization_fingerprint=candidate.get("authorization_fingerprint"),
                    system_scope=True,
                )
            except StoreError:
                log.warning("datahub_system_cache_authorization_changed", scope=sid)
                continue
            return self.short(sid, candidate, cache_hit=True)
        return {
            "id": None,
            "dataset_id": None,
            "status": "not_loaded",
            "data_success": False,
            "cache_hit": False,
            "row_count": 0,
            "sample": [],
            "limitations": [],
            "missing": [],
            "files": [],
            "provider_metadata": {
                "payload": {
                    "status": "not_loaded",
                    "index_set": query.parameters.get("index_set"),
                    "sections": {},
                }
            },
        }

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

    async def collect_report_weekly(
        self,
        sid,
        call_id,
        cutoff,
        *,
        provider=None,
        verification_receipts=None,
        run_root=None,
        manifest=None,
        prepare_excel=None,
    ):
        """Private Host-only collection with ordinary ownership and raw snapshots.

        No HTTP route or DSH Tool accepts this request. Comparison inputs are
        existing hash-verified datasets of this session, never model booleans.
        """
        from ..report_workflows.weekly_data import (
            adopt_verified_groups,
            assess_weekly_snapshot,
            build_equivalence_proof,
            build_weekly_data_contract,
            load_weekly_mapping,
            sample_snapshot,
            weekly_code_identity,
        )
        from .broker import resolve_report_weekly
        from .providers_wind_api import WindAPIQuery, WindClientAPIProvider, wait_for_idle
        from .security import atomic_json, directory, read_file

        self.store.session(sid)
        if self.closed or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,256}", call_id):
            raise StoreError("资料服务关闭或调用标识非法")
        contract = build_weekly_data_contract(cutoff)
        query = WindAPIQuery(
            kind="weekly",
            start_date=contract["window_start"],
            end_date=contract["period_end"],
            cutoff=contract["cutoff"],
        )

        report_contract_selected = False
        selected_source = "wind_client_api"
        execution_purpose = "formal"

        def authorize():
            if selected_source == "wind_excel":
                self._report_weekly_run_context(sid, run_root, workflow_manifest)
            resolution = resolve_report_weekly(
                query,
                probes=self._latest_probes(),
                connection_statuses=self.connections.statuses(),
                report_contract_selected=report_contract_selected,
                report_data_source=selected_source,
            )
            if self.admission is not None:
                self.admission(sid, query, resolution)
            return self.source_configuration_digest("wind")

        workflow_manifest = manifest
        source_contract = None
        source_contract_sha = None
        if run_root is not None or manifest is not None:
            if run_root is None or manifest is None:
                raise StoreError("周报资源上下文不完整", "weekly_resource_invalid", 409)
            from ..report_workflows.weekly_sources import load_run_source_contract

            execution_purpose = self._report_weekly_run_context(sid, run_root, workflow_manifest)
            source_contract, source_contract_sha = load_run_source_contract(
                run_root, workflow_manifest
            )
            declared = (
                workflow_manifest.model_dump(mode="json")
                if hasattr(workflow_manifest, "model_dump")
                else workflow_manifest
            )
            policy = declared.get("weekly_production")
            report_contract_selected = (
                isinstance(policy, dict) and policy.get("policy_id") == "huaan-etf-weekly-v1"
            )
            selected_source = (policy or {}).get("data_source", "wind_client_api")
            if selected_source != source_contract.get("data_source", "wind_client_api"):
                raise StoreError("周报来源合同与版本策略不符", "weekly_source_invalid", 409)
            if selected_source == "wind_excel":
                from .providers_wind_excel_weekly import wait_for_idle

        configuration = authorize()
        receipt = self.snapshots.receipt(sid, call_id)
        fingerprint = query.fingerprint(include_refresh=True)
        if source_contract is not None:
            fingerprint = hashlib.sha256(
                json.dumps(
                    {
                        "query": fingerprint,
                        "source": selected_source,
                        "source_contract_sha256": source_contract_sha,
                        **(
                            {"execution_purpose": execution_purpose}
                            if execution_purpose == "historical_acceptance"
                            else {}
                        ),
                        "version": declared["version"],
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
        if receipt:
            if receipt.get("fingerprint") != fingerprint:
                raise StoreError("同一周报取数标识不能用于不同报告期", "weekly_call_conflict", 409)
            if receipt.get("status") == "completed":
                manifest = self.detail(sid, receipt["dataset_id"])
                if manifest.get("authorization_fingerprint") != configuration:
                    raise StoreError("周报来源授权已变化", "data_cache_authorization_changed", 409)
                snapshot = self.rows(sid, manifest["dataset_id"], 0, 1)["items"][0]
                return {
                    "contract": contract,
                    "snapshot": snapshot,
                    "assessment": assess_weekly_snapshot(
                        snapshot,
                        contract,
                        require_excel_acquisition=selected_source == "wind_excel",
                        execution_purpose=execution_purpose,
                        run_root=run_root,
                        manifest=workflow_manifest,
                    ),
                    "datasets": [manifest],
                }
            if (sid, call_id) in self.tasks:
                return await asyncio.shield(self.tasks[(sid, call_id)])
            raise StoreError("周报资料受理状态未知，不自动重发", "weekly_call_unknown", 409)

        async def collect():
            try:
                baseline = economic = None
                if verification_receipts is not None and not isinstance(
                    verification_receipts, dict
                ):
                    raise StoreError("周报比较材料引用无效", "weekly_comparison_invalid", 400)
                references = dict(verification_receipts or {})
                if set(references) - {
                    "baseline_dataset_id",
                    "economic_calendar_dataset_id",
                }:
                    raise StoreError("周报比较材料引用无效", "weekly_comparison_invalid", 400)
                for key, expected_source in (
                    ("baseline_dataset_id", "wind_excel"),
                    ("economic_calendar_dataset_id", "wind"),
                ):
                    if key not in references:
                        continue
                    dataset_manifest = self.detail(sid, references[key])
                    if dataset_manifest.get("provider") != expected_source:
                        raise StoreError("周报比较材料来源不符", "weekly_comparison_invalid", 409)
                    rows = self.rows(sid, references[key], 0, 1)["items"]
                    if len(rows) != 1:
                        raise StoreError("周报比较材料不完整", "weekly_comparison_invalid", 409)
                    if key == "baseline_dataset_id":
                        baseline = rows[0]
                    else:
                        economic = rows[0].get("economic_calendar")
                if selected_source == "wind_excel":
                    from .providers_wind_excel_weekly import WindExcelWeeklyProvider

                    adapter = provider or WindExcelWeeklyProvider(
                        run_root=run_root,
                        manifest=workflow_manifest,
                        source_contract=source_contract,
                        execution_purpose=execution_purpose,
                    )
                else:
                    adapter = provider or WindClientAPIProvider(
                        calendar_contracts=(
                            source_contract["calendars"] if source_contract else None
                        ),
                        economic_contract=(
                            source_contract["economic_calendar"] if source_contract else None
                        ),
                    )
                readiness = adapter.readiness()
                proof_identity = {
                    "configuration_sha256": configuration,
                    "source_contract_sha256": source_contract_sha,
                    "sdk_identity_sha256": readiness.get("sdk_identity_sha256"),
                    **weekly_code_identity(),
                }
                proof_key = hashlib.sha256(
                    json.dumps(proof_identity, sort_keys=True).encode()
                ).hexdigest()
                proof = None
                if selected_source == "wind_client_api":
                    with directory(
                        self.store.root,
                        (".control", "report-weekly-equivalence"),
                        create=True,
                        private=True,
                    ) as control:
                        if proof_key + ".json" in os.listdir(control):
                            proof = json.loads(
                                read_file(control, proof_key + ".json", private=True)
                            )
                if readiness.get("dependency_ready") is not True:
                    snapshot = sample_snapshot(contract)
                    snapshot["source"] = selected_source
                    code = readiness.get("code") or "wind_api_dependency_missing"
                    snapshot["limitations"] = [code]
                    collected = {
                        "contract": contract,
                        "snapshot": snapshot,
                        "assessment": assess_weekly_snapshot(
                            snapshot,
                            contract,
                            require_excel_acquisition=selected_source == "wind_excel",
                            execution_purpose=execution_purpose,
                            run_root=run_root,
                            manifest=workflow_manifest,
                        ),
                    }
                    collected["assessment"]["issues"].append(code)
                else:
                    collected = await adapter.collect(
                        contract, baseline_snapshot=baseline, economic_calendar=economic
                    )
                snapshot = collected["snapshot"]
                snapshot.update(proof_identity)
                if authorize() != configuration:
                    raise StoreError(
                        "取数期间周报来源授权变化", "data_cache_authorization_changed", 409
                    )
                # Verify all current API inputs before touching Office. The sole
                # missing prerequisite may be first-source equivalence, never
                # an SDK/login/calendar/field/data failure hidden by calibration.
                remaining = set(collected["assessment"]["issues"]) - {
                    "weekly_api_equivalence_unverified"
                }
                all_groups = {item["group"] for item in load_weekly_mapping()["series"]}
                needs_excel = proof is None or set(proof.get("groups", [])) != all_groups
                if (
                    selected_source == "wind_client_api"
                    and needs_excel
                    and baseline is None
                    and run_root is not None
                    and readiness.get("dependency_ready") is True
                    and source_contract is not None
                    and not remaining
                ):
                    if prepare_excel is None:
                        raise StoreError(
                            "首次同源校准需要受控底稿刷新", "weekly_calibration_required", 409
                        )
                    await prepare_excel()
                    if authorize() != configuration:
                        raise StoreError(
                            "校准期间来源授权变化", "data_cache_authorization_changed", 409
                        )
                    registered = self.register_report_weekly_inputs(
                        sid,
                        f"{call_id}.excel",
                        cutoff,
                        run_root=run_root,
                        manifest=workflow_manifest,
                    )
                    baseline = self.rows(sid, registered["baseline_dataset_id"], 0, 1)["items"][0]
                    snapshot["equivalence_baseline"] = baseline
                if (
                    selected_source == "wind_client_api"
                    and baseline is not None
                    and all(
                        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
                        for key, value in proof_identity.items()
                        if key != "adapter_revision"
                    )
                ):
                    try:
                        candidate = build_equivalence_proof(snapshot, baseline, **proof_identity)
                    except ValueError:
                        candidate = None
                    if candidate is not None and (
                        proof is None or set(proof.get("groups", [])) <= set(candidate["groups"])
                    ):
                        proof = candidate
                        with directory(
                            self.store.root,
                            (".control", "report-weekly-equivalence"),
                            create=True,
                            private=True,
                        ) as control:
                            atomic_json(control, proof_key + ".json", proof)
                if selected_source == "wind_client_api" and proof is not None:
                    snapshot = adopt_verified_groups(snapshot, baseline, proof)
                    collected["snapshot"] = snapshot
                collected["assessment"] = assess_weekly_snapshot(
                    snapshot,
                    contract,
                    require_excel_acquisition=selected_source == "wind_excel",
                    execution_purpose=execution_purpose,
                    run_root=run_root,
                    manifest=workflow_manifest,
                )
                if authorize() != configuration:
                    raise StoreError(
                        "取数期间周报来源授权变化", "data_cache_authorization_changed", 409
                    )
                raw = json.dumps(
                    snapshot,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
                if len(raw) > 16 * 1024 * 1024:
                    raise StoreError("周报资料超过大小上限", "weekly_snapshot_too_large", 413)
                result = providers.Result(
                    rows=[snapshot],
                    raw=[raw],
                    source_url=(
                        "wind-excel" if selected_source == "wind_excel" else "wind-client-api"
                    ),
                    status=(
                        "complete" if collected["assessment"]["status"] == "passed" else "partial"
                    ),
                    pages_fetched=1,
                    provider_total=1,
                    pagination_complete=True,
                    provider_id=selected_source,
                    as_of=contract["period_end"],
                    metadata={
                        "snapshot_kind": "report_weekly",
                        "mapping_sha256": contract["mapping_sha256"],
                        "contract_sha256": contract["contract_sha256"],
                        "assessment": collected["assessment"],
                    },
                    limitations=snapshot.get("limitations", []),
                )
                published_manifest = self.snapshots.publish(
                    sid, query, result, request_query=query, authorization_fingerprint=configuration
                )
                self.snapshots.receipt(
                    sid,
                    call_id,
                    {
                        "status": "completed",
                        "fingerprint": fingerprint,
                        "dataset_id": published_manifest["dataset_id"],
                        "cache_hit": False,
                    },
                )
                log.info(
                    "datahub_weekly_collected",
                    session_id=sid,
                    status=collected["assessment"]["status"],
                )
                return {**collected, "datasets": [published_manifest]}
            except asyncio.CancelledError:
                await wait_for_idle()
                self.snapshots.receipt(
                    sid, call_id, {"status": "cancelled", "fingerprint": fingerprint}
                )
                raise
            except Exception as exc:  # Vendor text never reaches logs.
                await wait_for_idle()
                self.snapshots.receipt(
                    sid, call_id, {"status": "failed", "fingerprint": fingerprint}
                )
                log.warning("datahub_weekly_failed", error_type=type(exc).__name__)
                raise

        self.snapshots.receipt(sid, call_id, {"status": "pending", "fingerprint": fingerprint})
        task = asyncio.create_task(collect(), name="datahub-weekly")
        self.tasks[(sid, call_id)] = task
        try:
            return await asyncio.shield(task)
        finally:
            if task.done():
                self.tasks.pop((sid, call_id), None)

    def _report_weekly_run_context(self, sid, run_root, manifest):
        """Bind private source resources to the exact owned report Run."""
        from pathlib import Path

        row = self.store.session(sid)
        binding = row.get("report_workflow", {})
        value = manifest.model_dump(mode="json") if hasattr(manifest, "model_dump") else manifest
        root = Path(run_root)
        expected = self.store.root / "report-workflows" / "runs" / str(binding.get("run_id", ""))
        if (
            binding.get("workflow_id") != "huaan-etf-weekly"
            or binding.get("version") != value.get("version")
            or value.get("workflow_id") != binding.get("workflow_id")
            or root.is_symlink()
            or root.resolve() != expected.resolve()
        ):
            raise StoreError("周报资源不属于当前运行", "weekly_resource_invalid", 409)
        if (value.get("weekly_production") or {}).get("data_source") == "wind_excel":
            import yaml

            from .security import directory, read_file

            try:
                with directory(self.store.root, ("report-workflows",)) as folder:
                    catalog = json.loads(read_file(folder, "catalog.json", limit=16 * 1024 * 1024))
                owned = catalog["runs"][binding["run_id"]]
                workflow = catalog["workflows"][binding["workflow_id"]]
                if (
                    binding.get("execution_purpose", "formal")
                    != owned.get("execution_purpose", "formal")
                    or owned.get("execution_purpose", "formal")
                    not in {"formal", "historical_acceptance"}
                    or binding.get("weekly_data_source") != "wind_excel"
                    or owned.get("weekly_data_source") != "wind_excel"
                    or owned.get("owner_id") != binding.get("owner_id")
                    or not owned.get("owner_id")
                    or owned.get("session_id") != sid
                    or owned.get("version") != value["version"]
                    or workflow.get("current_version") != value["version"]
                    or workflow.get("status") != "enabled"
                    or not workflow["versions"][str(value["version"])].get("published")
                ):
                    raise ValueError("run_source_changed")
                with directory(
                    self.store.root,
                    (
                        "report-workflows",
                        "huaan-etf-weekly",
                        "versions",
                        str(value["version"]),
                    ),
                ) as folder:
                    published = yaml.safe_load(read_file(folder, "manifest.yaml", limit=1_000_000))
                if published != value:
                    raise ValueError("manifest_changed")
            except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
                log.warning("weekly_excel_run_rejected", error_type=type(exc).__name__)
                raise StoreError(
                    "Excel 周报来源没有当前受信运行归属", "weekly_resource_invalid", 409
                ) from None

        return (
            owned.get("execution_purpose", "formal")
            if (value.get("weekly_production") or {}).get("data_source") == "wind_excel"
            else "formal"
        )

    def register_report_weekly_inputs(self, sid, call_id, cutoff, *, run_root, manifest):
        """Register actual Run Excel bytes for first calibration, never pass flags."""
        from ..report_workflows.weekly_data import build_weekly_data_contract
        from ..report_workflows.weekly_sources import capture_excel_comparison
        from .providers_wind_api import WindAPIQuery

        self._report_weekly_run_context(sid, run_root, manifest)
        contract = build_weekly_data_contract(cutoff)
        baseline = capture_excel_comparison(run_root, manifest, contract)
        query = WindAPIQuery(
            kind="weekly",
            start_date=contract["window_start"],
            end_date=contract["period_end"],
            cutoff=contract["cutoff"],
        )
        raw = json.dumps(
            baseline, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
        fingerprint = hashlib.sha256(raw).hexdigest()
        receipt = self.snapshots.receipt(sid, call_id)
        if receipt:
            if receipt.get("fingerprint") != fingerprint or receipt.get("status") != "completed":
                raise StoreError("Excel 对照材料受理状态冲突", "weekly_comparison_invalid", 409)
            self.detail(sid, receipt["dataset_id"])
            return {"baseline_dataset_id": receipt["dataset_id"]}
        result = providers.Result(
            rows=[baseline],
            raw=[raw],
            source_url="owned-report-run-excel",
            status="snapshot",
            provider_id="wind_excel",
            pages_fetched=1,
            provider_total=1,
            pagination_complete=True,
            as_of=contract["period_end"],
        )
        saved = self.snapshots.publish(
            sid,
            query,
            result,
            request_query=query,
            authorization_fingerprint=self.source_configuration_digest("wind"),
        )
        self.snapshots.receipt(
            sid,
            call_id,
            {
                "status": "completed",
                "fingerprint": fingerprint,
                "dataset_id": saved["dataset_id"],
                "cache_hit": False,
            },
        )
        log.info("datahub_weekly_excel_registered", session_id=sid)
        return {"baseline_dataset_id": saved["dataset_id"]}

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
                        sid, query, resolution, call_id=call_id, system_scope=system_scope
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
            if warehouse_result is None and local_store_result is None:
                resolution = self._authorize_query(
                    sid,
                    query,
                    defer_workload_limit=self._can_plan_wind_gaps(query),
                    system_scope=system_scope,
                )
            provider_query = resolution.query
            source_label = resolution.provider_id
            log.info("datahub_query_started", session_id=sid, source=source_label)
            authorization_fingerprint = (
                self.source_configuration_digest(source_label) if resolution else None
            )
            if warehouse_result is not None:
                result = warehouse_result
            elif local_store_result is not None:
                result = local_store_result
            else:
                result, resolution = await self._execute_business(
                    sid, call_id, query, resolution, system_scope=system_scope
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
