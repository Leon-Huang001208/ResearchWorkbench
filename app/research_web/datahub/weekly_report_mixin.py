"""Weekly report collection & baseline Excel registration mixin for DataHub."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.observability import get_logger

from ..store import StoreError
from . import providers

if TYPE_CHECKING:
    from .host_protocol import DataHubHostProtocol

    _MixinBase = DataHubHostProtocol
else:
    _MixinBase = object

log = get_logger(__name__)


class DataHubWeeklyReportMixin(_MixinBase):
    """Mixin encapsulating weekly report data collection and frozen input registration."""

    async def collect_report_weekly(
        self,
        sid: str,
        call_id: str,
        cutoff: Any,
        *,
        provider: Any = None,
        verification_receipts: dict[str, Any] | None = None,
        run_root: str | Path | None = None,
        manifest: Any = None,
        prepare_excel: Callable[[], Awaitable[Any]] | None = None,
    ) -> dict[str, Any]:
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

    def _report_weekly_run_context(self, sid: str, run_root: str | Path, manifest: Any) -> str:
        """Bind private source resources to the exact owned report Run."""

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

    def register_report_weekly_inputs(
        self,
        sid: str,
        call_id: str,
        cutoff: Any,
        *,
        run_root: str | Path,
        manifest: Any,
    ) -> dict[str, str]:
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
