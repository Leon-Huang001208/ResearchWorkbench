"""Capability readiness, native admission, idle gates, and creation mixin for ResearchService."""

from __future__ import annotations

import asyncio
import json
import re

from core.observability import get_logger

from .capabilities.models import CapabilityError, Metadata, Step, data_preflight
from .capabilities.packages import MAX_COMPRESSED, import_package
from .capabilities.tools import LEGACY_TO_CANONICAL_DEFAULT
from .datahub.broker import Resolution
from .datahub.contracts import BusinessQuery
from .datahub.task_contracts import TASKS, _tool_implemented_sources
from .delivery import FINAL
from .store import StoreError

log = get_logger(__name__)


class ServiceCapabilitiesMixin:
    """Capability admission, readiness checks, idle gates, and artifact import."""

    _VERIFIED_OFFICIAL_TOOL_MODELS = frozenset(
        {"deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"}
    )

    def _model_tools_verified(self, sid: str | None = None) -> bool:
        if self.service_only:
            return False
        model = (
            self.store.session(sid)
            if sid
            else {
                "model": self.default_model["model"],
                "model_provider": self.default_model["provider"],
            }
        )
        provider = model.get("model_provider", "deepseek-official")
        model_id = str(model.get("model") or "").strip()
        if not model_id:
            return False
        if provider == "deepseek-official":
            return model_id in self._VERIFIED_OFFICIAL_TOOL_MODELS
        if provider == "openai-compatible":
            # Bare transport checks without a persisted, active user model profile stay unverified.
            store = getattr(self, "store", None)
            if store is None:
                return False
            registry = store.data.get("model_profiles") or {}
            items = registry.get("items") if isinstance(registry, dict) else None
            if not isinstance(items, dict):
                return False
            return any(
                isinstance(item, dict)
                and item.get("provider") == "openai-compatible"
                and item.get("model") == model_id
                and not item.get("archived")
                and not item.get("uncertain")
                and not item.get("cleared")
                for item in items.values()
            )
        return False

    def _task_capabilities(self, sid: str) -> tuple[dict, list[dict]]:
        row = self.store.session(sid)
        receipt = self.store.data["receipts"].get(f"{sid}:{row.get('delivery_key', '')}", {})
        refs = [
            *receipt.get("native_capabilities", []),
            *receipt.get("scenario_required_capabilities", []),
            *receipt.get("research_bot_capabilities", []),
        ]
        if receipt.get("capability"):
            refs.append(receipt["capability"])
        return receipt, list({ref["id"]: ref for ref in refs}.values())

    def _effective_records(self, refs: list[dict]) -> list[dict]:
        """Expand only the locked current bindings, once, with a bounded graph."""
        pending = list(refs)
        seen: set[tuple[str, int]] = set()
        records: list[dict] = []
        while pending:
            ref = pending.pop()
            identity = (ref["id"], ref["version"])
            if identity in seen:
                continue
            if len(seen) >= 64:
                raise CapabilityError("能力依赖图超限", "linked_version_conflict", 409)
            seen.add(identity)
            row = self.capabilities.row(ref["id"])
            if row["status"] != "enabled" or row["version"] != ref["version"]:
                raise CapabilityError("能力或绑定版本已失效", "linked_version_conflict", 409)
            if self.plugins.manages_capability(
                ref["id"]
            ) and not self.plugins.capability_authorized(ref["id"]):
                raise CapabilityError("此插件版本已被明确撤权", "plugin_approval_revoked", 409)
            record = row["versions"][str(ref["version"])]
            if self.capabilities._published_children(row, record) is None:
                log.warning("research_task_binding_invalid", capability_id=ref["id"])
                raise CapabilityError("任务绑定与已发布步骤不一致", "linked_version_conflict", 409)
            records.append({**record, "id": ref["id"]})
            pending.extend(record["bindings"])
        return records

    def _task_readiness_context(self, sid: str, snapshots: list[dict]) -> dict:
        """Non-secret planning facts; live native admission remains authoritative."""
        catalog = self.datahub.catalog()
        capabilities = []
        for item in snapshots[:128]:
            try:
                ready = self.capability_readiness(item["id"], sid, data_catalog=catalog)
                codes = sorted(
                    {
                        value["code"]
                        for value in ready.get("missing", [])
                        if isinstance(value, dict)
                        and isinstance(value.get("code"), str)
                        and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", value["code"])
                    }
                )[:8]
                capabilities.append(
                    {
                        "native_name": item["native_name"],
                        "status": ready["status"],
                        "admitted": ready["admitted"],
                        "missing_codes": codes,
                    }
                )
            except CapabilityError as exc:
                log.warning(
                    "research_task_capability_readiness_failed", error_type=type(exc).__name__
                )
                capabilities.append(
                    {
                        "native_name": item["native_name"],
                        "status": "unverified",
                        "admitted": False,
                        "missing_codes": ["capability_readiness_unavailable"],
                    }
                )
        sources = self.store.session(sid).get("source_scope", ["datahub", "web", "uploads"])
        sources_by_id = {
            source["id"]: source
            for source in catalog.get("sources", [])
            if isinstance(source, dict) and "id" in source
        }
        has_full_bindings = bool(catalog.get("bindings")) and bool(sources_by_id)
        cap_counts_by_id = {
            item["id"]: item.get("callable_source_count")
            for item in catalog.get("capabilities", [])
            if isinstance(item, dict) and "id" in item
        }
        cap_counts_by_tool = {
            item["tool_id"]: item.get("callable_source_count")
            for item in catalog.get("capabilities", [])
            if isinstance(item, dict) and item.get("tool_id")
        }
        tools = []
        for tool_name, task in TASKS.items():
            if has_full_bindings:
                implemented = _tool_implemented_sources(tool_name, catalog)
                has_callable = any(
                    sources_by_id.get(source_id, {}).get("readiness", {}).get("callable") is True
                    for source_id in implemented
                )
            else:
                count = cap_counts_by_id.get(task.capability, cap_counts_by_tool.get(tool_name))
                has_callable = type(count) is int and count > 0
            tools.append({"tool_id": tool_name, "callable": has_callable and "datahub" in sources})
        tools.append({"tool_id": "web_search", "callable": "web" in sources})
        log.info(
            "research_task_readiness_context_prepared",
            capability_count=len(capabilities),
            data_tool_count=len(tools),
        )
        return {"capabilities": capabilities, "data_tools": tools}

    def native_admission(
        self,
        sid: str,
        native_name: str | None = None,
        tool_name: str | None = None,
        *,
        loaded: bool = False,
        source_operation: str | None = None,
        source_id: str | None = None,
        pack_execution: dict | None = None,
        method_execution: dict | None = None,
        call_id: str | None = None,
        pack_start: bool = False,
    ) -> dict:
        """Preflight is pure; explicit Native load/start operations persist evidence."""
        if self.store.session(sid)["created"] is not True:
            raise CapabilityError("原生会话归属未确认", "session_create_failed", 409)
        from .report_workflows.weekly_execution import projection as weekly_projection

        weekly_scope = weekly_projection(self, sid)
        catalog = self.datahub.catalog()
        receipt, refs = self._task_capabilities(sid)
        refs = list(refs)
        if any(
            ref.get("id")
            in {"owned-company-evidence", "owned-news-evidence", "owned-research-prep"}
            for ref in refs
        ):
            from .scenario_handoffs import trusted_context

            trusted_context(self, sid)
            from .scenario_method_sources import validate_storage as validate_method_storage

            validate_method_storage(self, sid)
        selected = None
        bot_capabilities = receipt.get("research_bot_capabilities", [])
        if (
            receipt.get("research_bot_run_id")
            and native_name
            and not any(ref["native_name"] == native_name for ref in bot_capabilities)
        ):
            raise CapabilityError("Bot 未绑定此技能", "bot_skill_not_bound", 409)
        if native_name:
            cid = next(
                (
                    row["id"]
                    for row in self.capabilities.data["items"].values()
                    if row["status"] == "enabled"
                    and row["versions"][str(row["version"])]["native_name"] == native_name
                ),
                None,
            )
            if cid is None:
                raise CapabilityError("原生能力不可用", "native_package_unavailable", 409)
            if self.plugins.manages_capability(cid) and not self.plugins.native_authorized(
                native_name, sid
            ):
                raise CapabilityError(
                    "此插件版本未包含在当前会话固定快照中，或已被明确撤权",
                    "plugin_session_version_unavailable",
                    409,
                )
            selected = self.capabilities.selection(cid)
            if cid.startswith("research-pack-"):
                from .scenario_handoffs import trusted_context

                context = trusted_context(self, sid)
                if not context or context.get("pack_seal", {}).get("capability_id") != cid:
                    raise CapabilityError(
                        "组合包须使用Host封印的场景输入", "pack_input_unsealed", 409
                    )
            refs.append(selected)
        records = self._effective_records(refs)
        scopes = [self.capability_readiness(ref["id"], sid, data_catalog=catalog) for ref in refs]
        blocked = [scope for scope in scopes if not scope["admitted"]]
        status = (
            "unavailable"
            if any(scope["status"] == "unavailable" for scope in blocked)
            else (
                "unverified"
                if blocked or (tool_name != "agent_step" and not self._model_tools_verified(sid))
                else (
                    "limited"
                    if any(scope["status"] == "limited" for scope in scopes)
                    else "available"
                )
            )
        )
        scope = {
            "status": status,
            "admitted": status in {"available", "limited"},
            "missing": [item for item_scope in scopes for item in item_scope["missing"]],
            "omitted_sections": list(
                dict.fromkeys(
                    item for item_scope in scopes for item in item_scope["omitted_sections"]
                )
            ),
        }
        if tool_name == "rwb_query_latest_cls_news":
            cls = next((item for item in catalog["sources"] if item["id"] == "cls"), None)
            if cls is None or not cls.get("readiness", {}).get("callable"):
                scope.update(status="unavailable", admitted=False)
                scope["missing"].append({"code": "data_source_unavailable"})
        allowed_sources = self.store.session(sid).get("source_scope", ["datahub", "web", "uploads"])
        dossier_read = tool_name == "research_read_source" and self.dossiers.source_admitted(
            sid, operation=source_operation, source_id=source_id
        )
        automation_scope = self.store.session(sid).get("automation_research_scope")
        if automation_scope:
            raw_approved = automation_scope["approved_tools"]
            canonical_approved = list(
                dict.fromkeys(LEGACY_TO_CANONICAL_DEFAULT.get(tool, tool) for tool in raw_approved)
            )
            allowed_automation_tools = set(raw_approved) | set(canonical_approved)
            if (
                tool_name not in {None, "agent_step", "todo_write"}
                and tool_name not in allowed_automation_tools
                and not (tool_name == "skill" and native_name and bot_capabilities)
            ):
                scope.update(status="unavailable", admitted=False)
                scope["missing"].append({"code": "automation_tool_not_approved"})
            tools = ["todo_write", *canonical_approved]
            if bot_capabilities:
                tools.append("skill")
            scope["visible_tools"] = list(dict.fromkeys(tools))
        if self.store.session(sid).get("fingpt_terminal"):
            from .fingpt_terminal import terminal_tools

            permitted = terminal_tools(TASKS, allowed_sources)
            if self.store.session(sid).get("dossier_handoff_ids"):
                permitted.add("research_read_source")
            if "visible_tools" in scope:
                permitted.intersection_update(scope["visible_tools"])
            scope["visible_tools"] = sorted(permitted)
            if tool_name not in {None, "agent_step"} and tool_name not in permitted:
                log.warning("fingpt_terminal_tool_outside_scope")
                scope.update(status="unavailable", admitted=False)
                scope["missing"].append({"code": "research_source_excluded"})
        web_tools = {
            "web_search",
            "web_fetch",
            "tabbit_browser",
            "datahub_search_web",
            "research_read_source",
        }
        excluded_source = (
            tool_name
            and (
                tool_name in TASKS
                or tool_name == "rwb_query_latest_cls_news"
                or tool_name.startswith("datahub_")
            )
            and tool_name not in web_tools
            and "datahub" not in allowed_sources
        ) or (tool_name in web_tools and "web" not in allowed_sources and not dossier_read)
        if (
            tool_name in {"research_search_knowledge", "research_read_knowledge"}
            and "uploads" not in allowed_sources
        ):
            excluded_source = True
        if (
            tool_name
            and tool_name.startswith("mcp__")
            and set(allowed_sources) != {"datahub", "web", "uploads"}
        ):
            excluded_source = True
        if excluded_source:
            scope.update(status="unavailable", admitted=False)
            scope["missing"].append({"code": "research_source_excluded"})
        declared = any(record["metadata"].get("data_requirements") for record in records)
        if (
            declared
            and tool_name
            and not dossier_read
            and (
                tool_name in {"web_search", "web_fetch", "tabbit_browser", "research_read_source"}
                or tool_name.startswith("mcp__")
            )
        ):
            scope.update(status="unavailable", admitted=False)
            scope["missing"].append({"code": "data_scope_tool_not_authorized"})
        if scope["admitted"] and tool_name == "research_run_script":
            from .research_quality import _valid_contract

            contract = (receipt or {}).get("research_contract")
            try:
                valid_report_contract = _valid_contract(contract)
            except (ValueError, TypeError, KeyError):
                log.warning("research_report_contract_unavailable")
                valid_report_contract = False
            if valid_report_contract and isinstance(contract, dict):
                from .resources.research_report import required_report_formats
                from .resources.research_report_plan import required_body_target

                report_context: dict[str, object] = {
                    "task_id": contract["task_id"],
                    "contract_sha256": contract["sha256"],
                    "as_of": contract["as_of"],
                    "requirement_ids": [row["id"] for row in contract["requirements"]],
                    "formats": list(
                        required_report_formats(contract, (receipt or {}).get("delivery"))
                    ),
                }
                from .scenario_handoffs import trusted_context
                from .scenario_method_sources import company_calculation_policy

                calculation_policy = company_calculation_policy(self.store, sid, contract)
                if calculation_policy is not None:
                    trusted_context(self, sid)
                    report_context["calculation_policy"] = calculation_policy
                body_target = required_body_target(contract)
                if body_target is not None:
                    report_context["body_target"] = body_target
                scope["report_context"] = report_context
            scope["read_paths"] = [
                f"resources/capabilities/{record['id']}/{record['version']}" for record in records
            ]
            dataset_ids = (
                self.datahub.snapshots.ids(sid)[:256] if "datahub" in allowed_sources else []
            )
            for did in dataset_ids:
                try:
                    manifest = self.datahub.detail(sid, did)
                    if manifest.get("snapshot_kind") == "hot_evidence":
                        scope["read_paths"].append(
                            self.datahub.snapshots.admit_hot_script(sid, did)
                        )
                        continue
                    source = next(
                        (
                            item
                            for item in catalog["sources"]
                            if item["id"] == manifest.get("provider")
                        ),
                        None,
                    )
                    if source is None and manifest.get("provider") is not None:
                        continue
                    original = manifest["query"]
                    if "capability" not in original:
                        continue
                    query = BusinessQuery.model_validate(original)
                    if source and source["auth_type"] == "none":
                        from .datahub.broker import resolve

                        resolution = resolve(
                            query.model_copy(
                                update={"source": source["id"], "allow_fallback": False}
                            ),
                            probes=self.datahub._latest_probes(),
                            connection_statuses=self.datahub.connections.statuses(),
                        )
                        self._data_query_admission(sid, query, resolution)
                    else:
                        self.datahub._authorize_query(
                            sid,
                            query,
                            provider=manifest.get("provider"),
                            cached=True,
                            authorization_fingerprint=manifest.get("authorization_fingerprint"),
                        )
                    scope["read_paths"].append(f"inputs/datasets/{did}")
                except (StoreError, ValueError, KeyError):
                    log.warning("research_script_dataset_scope_denied")
        if loaded:
            if selected is None or not scope["admitted"] or not receipt:
                raise CapabilityError("能力加载范围未确认", "capability_data_unavailable", 409)
            loaded_refs = receipt.setdefault("native_capabilities", [])
            if not any(ref["id"] == selected["id"] for ref in loaded_refs):
                loaded_refs.append(selected)
            receipt["capability_readiness"] = scope
            self.store.save()
        if weekly_scope:
            scope["visible_tools"] = weekly_scope["tools"].copy()
            if native_name or tool_name not in {None, "agent_step", *weekly_scope["tools"]}:
                scope.update(status="unavailable", admitted=False)
                scope["missing"].append({"code": "weekly_tool_not_approved"})
            if tool_name == "research_run_script":
                scope["input_policy"] = "weekly-frozen-inputs-v1"
                scope["read_paths"] = [
                    "inputs/report-workflow/" + name for name in weekly_scope["inputs"]
                ]
        if tool_name == "research_run_script":
            if method_execution is not None:
                if weekly_scope or pack_execution is not None or not scope["admitted"]:
                    raise CapabilityError(
                        "方法执行范围不可用", "method_execution_not_admitted", 409
                    )
                from .scenario_method_sources import prepare_execution as prepare_method_execution

                return prepare_method_execution(
                    self, sid, method_execution, call_id, start=pack_start
                )
            pack_refs = [ref for ref in refs if ref["id"].startswith("research-pack-")]
            if pack_execution is not None:
                if weekly_scope or not scope["admitted"] or not pack_refs:
                    raise CapabilityError(
                        "组合包执行范围不可用", "pack_execution_not_admitted", 409
                    )
                from .scenario_pack_execution import prepare_execution

                return prepare_execution(self, sid, pack_execution, call_id, start=pack_start)
            if pack_refs:
                scope.update(status="unverified", admitted=False)
                scope["missing"].append({"code": "pack_execution_descriptor_required"})
        return scope

    def _data_query_admission(self, sid: str, query: BusinessQuery, resolution: Resolution) -> None:
        if getattr(self, "plugin_runtime_frozen", False):
            raise StoreError("插件运行时切换中", "plugin_runtime_frozen", 409)
        receipt, refs = self._task_capabilities(sid)
        refs = list(refs)
        if not refs:
            return  # Non-AI product queries retain their existing DataHub authorization.
        try:
            records = self._effective_records(refs)
        except CapabilityError as exc:
            if exc.code == "linked_version_conflict":
                receipt["capability_readiness"] = {
                    "status": "unavailable",
                    "admitted": False,
                    "missing": [{"code": exc.code}],
                    "omitted_sections": [],
                }
                self.store.save()
            raise
        catalog = self.datahub.admission_catalog()
        for ref in refs:
            scope = self.capabilities.data_readiness(ref["id"], catalog)
            if not scope["admitted"]:
                receipt["capability_readiness"] = scope
                self.store.save()
                raise CapabilityError(
                    "任务硬依赖已失效，保留已完成资料", "capability_data_unavailable", 409
                )
        self._validate_data_query_scope(query, resolution, records, catalog)

    def _validate_data_query_scope(self, query, resolution, records, catalog):
        """Read-only declaration checks shared with the explicit Dossier reader."""
        declared = [
            item for record in records for item in record["metadata"].get("data_requirements", [])
        ]
        if not declared:
            return
        dataset = (
            getattr(resolution.query, "source", None)
            if not hasattr(resolution.query, "parameters")
            else query.parameters.get("dataset")
        )
        requirements = [
            item
            for item in declared
            if item["capability"] == query.capability
            and (dataset is None or item.get("dataset") in (None, dataset))
        ]
        selected_catalog = {
            **catalog,
            "bindings": [
                item for item in catalog["bindings"] if item["source_id"] == resolution.provider_id
            ],
        }
        if (
            not requirements
            or data_preflight({"data_requirements": requirements}, selected_catalog)["status"]
            != "available"
        ):
            raise CapabilityError(
                "资料请求超出当前能力的可用范围", "data_outside_declared_scope", 409
            )
        for requirement in requirements:
            binding: dict = next(
                (
                    item
                    for item in selected_catalog["bindings"]
                    if item["capability_id"] == query.capability
                    and requirement.get("dataset") in item["datasets"]
                ),
                {},
            )
            semantics = binding.get("semantics", {}).get(requirement.get("dataset"), {})
            defaults = semantics.get("query_defaults", {})
            for key, aliases in [
                ("frequency", {"1d": "daily", "day": "daily"}),
                ("adjustment", {"forward": "qfq", "backward": "hfq"}),
            ]:
                expected = requirement.get(key)
                if expected:
                    actual = query.parameters.get(key, defaults.get(key))
                    if not isinstance(actual, str) or aliases.get(actual, actual) != expected:
                        raise CapabilityError(
                            "实际资料参数与声明口径不等价", "data_semantics_not_equivalent", 409
                        )
            if requirement.get("historical_point_in_time") and not isinstance(
                query.parameters.get("date"), str
            ):
                raise CapabilityError(
                    "历史时点请求缺少明确日期", "data_semantics_not_equivalent", 409
                )

    def _pack_dossier_read_records(self, sid):
        from .scenario_pack_reads import records

        try:
            return records(self, sid)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("pack_dossier_read_policy_invalid", error_type=type(exc).__name__)
            raise CapabilityError(
                "历史组合包读取策略或封印非法", "pack_read_equivalence_invalid", 409
            ) from exc

    def _admit_dossier_snapshot_read(
        self, sid, query, resolution, *, source_sid, dataset_id, manifest_sha256
    ):
        from .scenario_pack_reads import admit_snapshot

        return admit_snapshot(
            self,
            sid,
            query,
            resolution,
            source_sid=source_sid,
            dataset_id=dataset_id,
            manifest_sha256=manifest_sha256,
        )

    def capability_readiness(
        self, cid: str, sid: str | None = None, *, data_catalog: dict | None = None
    ) -> dict:
        """Admission scope is separate from model credentials and inference success."""
        catalog = self.datahub.catalog() if data_catalog is None else data_catalog
        scope = self.capabilities.data_readiness(cid, catalog)
        if any(item["code"] == "linked_version_conflict" for item in scope["missing"]):
            # Invalid bindings must not be traversed again for tool or plugin readiness.
            scope["model_tools"] = "verified" if self._model_tools_verified(sid) else "unverified"
            return scope
        if self.service_only:
            scope.update(status="unavailable", admitted=False, model_tools="unverified")
            scope["missing"].append({"code": "embedded_research_disabled"})
            return scope
        row = self.capabilities.row(cid)
        from .capabilities.pack_relocation import PACK_IDS

        record = row["versions"].get(str(row["version"]))
        members = {cid: row}
        raw_bindings = (record or row.get("draft") or {}).get("bindings")
        for binding in raw_bindings if isinstance(raw_bindings, list) else []:
            if not isinstance(binding, dict) or not isinstance(binding.get("id"), str):
                continue
            if binding["id"] not in members:
                if binding["id"] not in self.capabilities.data["items"]:
                    continue
                child = self.capabilities.row(binding["id"])
                if child["version"] == binding.get("version") and child["status"] == "enabled":
                    members[binding["id"]] = child
        for key, member in members.items():
            runtime = member.get("runtime_binding", {})
            if key in PACK_IDS and runtime.get("status") == "blocked":
                scope.update(status="unverified", admitted=False)
                scope["missing"].append({"code": runtime["code"]})
        verified = self._model_tools_verified(sid)
        scope["model_tools"] = "verified" if verified else "unverified"
        if (
            record is not None
            and not verified
            and (
                record["metadata"].get("required_tools")
                or record.get("bindings")
                or (
                    row["kind"] == "workflow"
                    and any(step.get("tools") for step in record.get("steps", []))
                )
            )
        ):
            if scope["status"] != "unavailable":
                scope.update(status="unverified", admitted=False)
            scope["missing"].append({"code": "model_tool_capability_unverified"})
        if any(
            self.plugins.manages_capability(key) and not self.plugins.capability_authorized(key)
            for key in members
        ):
            log.warning("capability_readiness_plugin_revoked", capability_id=cid)
            scope.update(status="unavailable", admitted=False)
            scope["missing"].append({"code": "plugin_approval_revoked"})
        return scope

    async def skill_catalog(self, sid):
        await self.ensure_owned()
        self.store.session(sid)
        # skill.list addresses only attached native sessions. models invokes
        # DSH's recorded-preset cold resume without submitting another prompt.
        await self.client.rpc("session.models", {"sessionId": sid})
        return await self.client.rpc("skill.list", {"sessionId": sid})

    async def _capability_idle(self):
        """Called under the same lock as send; ambiguous native state fails closed."""
        self.capabilities.assert_consistent()
        await self.ensure_owned()
        if self.connected != {"mux", "host"}:
            raise CapabilityError(
                "原生状态未连接，草稿已保留但不能发布", "runtime_state_uncertain", 409
            )
        native = await self.client.rpc("session.list", {})
        if any(item.get("running") is not False for item in native["items"]):
            raise CapabilityError("存在活动或未确认的原生回合，草稿已保留", "capability_busy", 409)
        for row in self.store.data["sessions"].values():
            if not row["created"]:
                continue
            children = await self.client.rpc("subagent.list", {"parentSessionId": row["id"]})
            if any(
                c.get("kind") != "child" or c.get("activity") != "inactive"
                for c in children["entries"]
            ):
                raise CapabilityError(
                    "存在活动或无法确认的子 Agent，草稿已保留", "capability_busy", 409
                )
            detail = await self.detail(row["id"])
            if (
                detail["can_cancel"]
                or detail["status"]
                in {"running", "disconnected", "interrupted", "awaiting_approval"}
                or (detail["delivery"] and detail["delivery"]["status"] not in FINAL)
            ):
                raise CapabilityError(
                    "会话活动、恢复或交付受理状态尚未确认", "capability_busy", 409
                )
        if any(
            receipt["status"] in {"pending", "unknown"}
            for receipt in self.store.data["receipts"].values()
        ):
            raise CapabilityError("存在尚未确认的受理请求，草稿已保留", "capability_busy", 409)
        return True

    async def release_idle(self):
        """Release requires live native parent/child and local orchestration facts."""
        # Hot owns persistent PG state and independent workers. Its current status
        # RPC is not a quiescence/rollback certificate. Never infer idle from a
        # stopped process or migrate that state during a G2B release.
        hot = self.store.root / "hot"
        if hot.exists() or hot.is_symlink():
            log.info("release_hot_state_unverified")
            return False
        if self.maintenance.active or self.model_test_lock.locked():
            return False
        # These workers now outlive their initial HTTP request. Match the live
        # DataHub/plugin activity used by the current resident before switching.
        from .datahub.providers_wind_api import activity_witness
        from .datahub.worker_activity import active_futures

        storage = self.datahub.storage_runner
        if (
            active_futures()
            or self.plugin_inflight
            or self.datahub.directory_tasks
            or (storage is not None and storage.active is not False)
        ):
            return False
        wind = activity_witness()
        if not isinstance(wind, dict) or wind.get("active") is not False:
            log.info("release_wind_activity_not_idle")
            return False
        for component in (
            self.automations,
            self.report_studio,
            self.report_workflows,
            self.report_workflows.runtime,
            self.frameworks,
        ):
            for name in ("tasks", "running", "_tasks"):
                values = getattr(component, name, {})
                if isinstance(values, dict) and any(
                    not value.done() if isinstance(value, asyncio.Task) else bool(value)
                    for value in values.values()
                ):
                    return False
        if any(
            row.get("research_status") in {"queued", "running", "interrupted"}
            or row.get("delivery_status") == "pending"
            for row in self.store.data.get("automation_runs", {}).values()
        ):
            return False
        if any(
            row.get("status")
            in {"queued", "preparing_data", "running", "blocked_approval", "validating"}
            for row in self.report_workflows.catalog.data.get("runs", {}).values()
        ):
            return False
        async with self.lock:
            await self._capability_idle()
            native = await self.client.rpc("session.list", {})
            for row in native["items"]:
                if row.get("running") is not False or not isinstance(row.get("sessionId"), str):
                    return False
                children = await self.client.rpc(
                    "subagent.list", {"parentSessionId": row["sessionId"], "activityOnly": True}
                )
                if any(child.get("activity") != "inactive" for child in children["entries"]):
                    return False
        return True

    async def _mcp_idle_gate(self):
        """Use the capability admission lock and return the runtime's exact boolean contract."""

        async with self.lock:
            await self._capability_idle()
        return True

    async def _plugin_idle_gate(self):
        """Plugin routes already hold self.lock, like change_capability."""
        await self._capability_idle()
        return True

    async def _restart_mcp_runtime(self, _bindings):
        """Built-in DSH has been removed; external harnesses pick up MCP bindings directly."""

        if self._runtime_manager is not None and callable(
            getattr(self._runtime_manager, "restart_runtime", None)
        ):
            await asyncio.to_thread(self._runtime_manager.restart_runtime)
        return True

    async def change_capability(self, cid, action, version=None):
        async with self.lock:
            await self._capability_idle()
            if action == "publish":
                result = self.capabilities.publish(cid)
            else:
                result = self.capabilities.transition(cid, action, version)
            self.notify()
            return result

    async def create_capability_session(self, kind, goal):
        session = await self.create("fingpt", "创建 Skill" if kind == "skill" else "创建 Workflow")
        row = self.store.session(session["id"])
        row["purpose"] = "capability_creation"
        row["creation_kind"] = kind
        self.store.save()
        draft = (
            f"请为以下目标设计一个{kind}候选包：{goal}\n"
            "仅使用当前可用工具，将候选 SKILL.md 和 capability.json 写入 outputs。"
            "outputs 已存在；使用 outputs/ 相对路径，不要探测宿主 cwd、扫描宿主或创建宿主目录。\n"
            "不得发布、安装、执行候选包，不得改变权限或依赖。输出文件是待用户审查的草稿。\n"
            "capability.json 直接是元数据对象，不包裹 metadata/kind；不添加未声明字段。"
            "填全 name/slug/description/category/inputs/scenarios/default_formats/required_tools/dependencies。"
            "name/description/category 使用中文，slug 使用 kebab-case；inputs 的每项只有 name/label/type/required，"
            "type 只能为 text/file/date/number，不使用 string、list[number] 等类型；required 为布尔值。"
            "scenarios 是非空字符串数组；default_formats 只列目标需要的格式，不要全选，允许值见 schema。"
            "required_tools 只列需要的真实工具ID；dependencies 只列第三方发行版依赖，"
            "json/csv/pathlib 等 Python 标准库不列入，只有标准库时 dependencies=[]，不得自动安装依赖。\n"
            "capability.json 的完整约束来自当前 Metadata 模型（含必填字段、枚举和 additionalProperties:false）：\n"
            f"```json\n{json.dumps(Metadata.model_json_schema(), ensure_ascii=False)}\n```\n"
            "SKILL.md 使用 YAML frontmatter name=slug、description，后接实际步骤正文。\n"
            "除研究 Python 脚本、文档、图像与模板外不要生成执行文件；依赖不足明确注明。"
        )
        if kind == "workflow":
            draft += (
                '\n另写 outputs/workflow.json，根对象只有 "steps"：非空、有序的步骤对象数组（最多40项）。'
                "每步只含 title/instruction，以及可选 skill_id/tools；skill_id 只引用目录中已启用 Skill 的产品ID。"
                "步骤对象遵循当前 Step 模型，不添加未声明字段：\n"
                f"```json\n{json.dumps(Step.model_json_schema(), ensure_ascii=False)}\n```"
            )
        return {
            **session,
            "purpose": "capability_creation",
            "draft": draft,
            "auto_submitted": False,
            "auto_published": False,
        }

    async def capability_from_artifact(self, sid, fid):
        async with self.lock:
            row = self.store.session(sid)
            if row.get("purpose") != "capability_creation":
                raise CapabilityError(
                    "只能从专用能力创建会话审查实际产物", "creation_session_required", 409
                )
            current = await self.detail(sid)
            if current["can_cancel"] or current["status"] in {
                "disconnected",
                "interrupted",
                "awaiting_approval",
            }:
                raise CapabilityError("候选包仍在生成或状态未确认", "capability_busy", 409)
            inventory = {item["id"]: item for item in self.store.files(sid)}
            relative = row["files"].get(fid, "")
            if (
                fid not in inventory
                or inventory[fid]["kind"] != "outputs"
                or not relative.startswith("outputs/")
            ):
                raise CapabilityError("只能导入本会话实际 outputs 产物", "artifact_not_output", 409)
            stream, name = self.store.open_file(sid, fid)
            with stream:
                raw = stream.read(MAX_COMPRESSED + 1)
            if name == "SKILL.md":
                # Bundle only the actual explicit root-level candidate files; no host path input.
                import io
                import zipfile

                packed = io.BytesIO()
                companions = {
                    row["files"][item["id"]]: item["id"]
                    for item in inventory.values()
                    if item["kind"] == "outputs"
                }
                with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("SKILL.md", raw)
                    for filename in ("capability.json", "workflow.json"):
                        path = f"outputs/{filename}"
                        file_id = companions.get(path)
                        if file_id is None:
                            # Absent historical entries are not current companions. A
                            # present path excluded by the safe listing must still fail.
                            try:
                                (self.store.directory(sid) / path).lstat()
                            except FileNotFoundError:
                                continue
                            except OSError as exc:
                                log.warning(
                                    "research_capability_companion_unavailable",
                                    session_id=sid,
                                    resource_name=filename,
                                    error_type=type(exc).__name__,
                                )
                                raise StoreError("候选伴随文件无法安全读取") from exc
                            log.warning(
                                "research_capability_companion_unsafe",
                                session_id=sid,
                                resource_name=filename,
                            )
                            raise StoreError("候选伴随文件不是当前安全普通文件")
                        resource, filename = self.store.open_file(sid, file_id)
                        with resource:
                            archive.writestr(filename, resource.read(MAX_COMPRESSED + 1))
                raw, name = packed.getvalue(), "candidate.zip"
            parsed, _ = import_package(name, raw)
            if parsed["kind"] != row.get("creation_kind"):
                raise CapabilityError(
                    "候选包类型与创建会话目标不一致；请修正实际文件后重新审查，不会自动转换类型",
                    "creation_kind_conflict",
                    422,
                )
            return self.capabilities.import_bytes(
                name, raw, source="conversation", origin={"session_id": sid, "file_id": fid}
            )
