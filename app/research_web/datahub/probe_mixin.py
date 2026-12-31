"""Probe lifecycle, connection digests, and execution-health tracking mixin for DataHub."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import MaintenanceBusy
from research_workbench_entrypoint.resident.admission import admission as resident_admission

from ..store import StoreError
from . import providers
from .broker import resolve as _default_resolve
from .catalog import catalog_detail as _default_catalog_detail
from .connection_center import build_connection_center as _default_build_connection_center
from .connections import SUPPORTED_CONFIGURATION_SOURCES, canonical_source_id
from .contracts import BusinessQuery
from .reliability import failure_code
from .snapshots import SYSTEM_SCOPES

if TYPE_CHECKING:
    from .host_protocol import DataHubHostProtocol

    _MixinBase = DataHubHostProtocol
else:
    _MixinBase = object

log = get_logger(__name__)


def _hub_pkg() -> Any:
    return sys.modules[__package__]


class DataHubProbeMixin(_MixinBase):
    """Mixin encapsulating DataHub source probes, connection digests, and execution health."""

    def _latest_probes(self) -> dict[str, dict[str, Any]]:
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

    @staticmethod
    def _connection_refs(source: str, status: dict[str, Any]) -> dict[str, bool]:
        if canonical_source_id(source) not in {"zhiqiu", "gsdatabase", "ifind"}:
            return {"default": bool(status.get("configured", True))}
        return {
            DataHubProbeMixin._account_ref(source, account["id"]): bool(
                account.get("secret_configured")
            )
            for account in status.get("accounts", [])
        }

    @staticmethod
    def _account_ref(source: str, account_id: str) -> str:
        return hashlib.sha256(f"{source}:{account_id}".encode()).hexdigest()[:24]

    def _record_execution_health(
        self,
        sid: str,
        query: BusinessQuery,
        configuration_digest: str,
        result: providers.Result,
    ) -> None:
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

    def _latest_execution_health(self) -> dict[str, list[dict[str, Any]]]:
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
        if deadline is not None and _hub_pkg().time.monotonic() >= deadline:
            raise providers.ProviderError("deadline")

    async def _fetch_with_execution_health(
        self,
        sid: str,
        query: Any,
        configuration_digest: str,
        *,
        business_query: BusinessQuery | None = None,
        deadline: float | None = None,
    ) -> providers.Result:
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

    def connection_center(self) -> dict[str, Any]:
        builder = getattr(_hub_pkg(), "build_connection_center", _default_build_connection_center)
        return builder(self.catalog(), self.connections)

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
        resolve_fn = getattr(_hub_pkg(), "resolve", _default_resolve)
        resolution = resolve_fn(
            query, probes=self._latest_probes(), connection_statuses=self.connections.statuses()
        )
        if resolution.provider_id != "tinysoft":
            raise StoreError("资产目录来源不可用", "asset_directory_unauthorized", 409)
        return self.source_configuration_digest("tinysoft")

    async def asset_directory(self) -> dict:
        """Load authorized directory data only; never create a research session."""
        admission_fn = getattr(_hub_pkg(), "resident_admission", resident_admission)
        try:
            with admission_fn():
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

    def catalog_capability(self, capability_id: str) -> dict[str, Any] | None:
        detail_fn = getattr(_hub_pkg(), "catalog_detail", _default_catalog_detail)
        return detail_fn("capability", capability_id, catalog=self.catalog())

    def catalog_source(self, source_id: str) -> dict[str, Any] | None:
        detail_fn = getattr(_hub_pkg(), "catalog_detail", _default_catalog_detail)
        return detail_fn("source", source_id, catalog=self.catalog())

    def _probe_source_descriptor(self, source_id: str) -> dict[str, Any] | None:
        # Probing needs only registration and admission, never session evidence.
        detail_fn = getattr(_hub_pkg(), "catalog_detail", _default_catalog_detail)
        return detail_fn("source", source_id, catalog=self.admission_catalog())

    def start_probe(self, source_id: str, idempotency_key: str) -> dict[str, Any]:
        return self._start_probe(source_id, idempotency_key, wait=False)

    def _start_probe(self, source_id: str, idempotency_key: str, *, wait: bool) -> dict[str, Any]:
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

    async def _probe(self, probe_id: str) -> None:
        with self._probe_lock:
            record = self.probes[probe_id].copy()
        source_id = record["source_id"]
        started = _hub_pkg().time.monotonic()
        try:
            source = await asyncio.to_thread(self._probe_source_descriptor, source_id)
            if source is None:
                outcome: dict[str, Any] = {
                    "health": "unavailable",
                    "failure_code": "probe_source_unknown",
                }
            else:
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
                            timeout=_hub_pkg().PROBE_TIMEOUT,
                        )
                elif state != "ready":
                    outcome = {"health": "unavailable", "failure_code": state}
                else:
                    outcome = await asyncio.wait_for(
                        providers.probe(
                            source_id, transport=self.transport, connections=self.connections
                        ),
                        timeout=_hub_pkg().PROBE_TIMEOUT,
                    )
            checked = datetime.now(UTC).isoformat()
            record.update(
                status="completed",
                health=outcome["health"],
                failure_code=outcome.get("failure_code"),
                duration_ms=max(0, round((_hub_pkg().time.monotonic() - started) * 1000)),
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
                duration_ms=max(0, round((_hub_pkg().time.monotonic() - started) * 1000)),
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
                duration_ms=max(0, round((_hub_pkg().time.monotonic() - started) * 1000)),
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

    def add_probe_listener(self, listener: Callable[[str, dict[str, Any]], Any]) -> None:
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

    def probe(self, probe_id: str) -> dict[str, Any]:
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

    def detail(self, sid: str, did: str) -> dict[str, Any]:
        return {
            **self.snapshots.detail(sid, did),
            "cache_hit": self.cache_hits.get((sid, did), False),
        }

    def summaries(self, sid: str) -> list[dict[str, Any]]:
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
