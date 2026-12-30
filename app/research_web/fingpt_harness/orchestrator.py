"""FinGPT M1 External Harness Orchestrator: lifecycle, switching, handoff, and live SSE."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..store import Store
from .adapters import (
    AcpProcessPool,
    AdapterContext,
    HarnessAdapter,
    get_adapter,
)
from .event_bus import (
    EVENT_BUFFER_TTL_SECONDS,
    MAX_BUFFERED_SESSIONS,
    MAX_EVENT_BUFFER_SIZE,
    _ActiveTurn,
    _SessionEventStream,
    dispatch_completion_notification,
    prune_event_buffers,
    publish_session_event,
    stream_session_events,
    subscribe_session_events,
)
from .events import (
    BUILTIN_ENGINE_IDS,
    SESSION_FAMILY_EXTERNAL,
    HarnessRuntimeError,
    SessionLedgerStore,
    apply_file_attributions,
    normalize_harness_display_name,
    project_session_detail,
    project_session_summary,
    resolve_mode_and_deep_research,
    validate_as_of_date,
)
from .file_preview import structured_file_preview
from .harness_resolution import (
    _DEFAULT_FALLBACK_HARNESSES,
    _EXCLUDED_HARNESS_TOKENS,
    build_mounted_capabilities,
    coerce_harness_spec,
    is_builtin_engine_id,
    is_external_harness_allowed,
    list_available_skills,
    lookup_skill_name,
    normalize_skill_id_list,
    require_external_harness_access,
    resolve_harness_spec,
    resolve_skill_records,
)
from .linkages import has_configured_delivery_channels
from .mcp_bridge import HarnessMCPBridge
from .notes import (
    SessionNotesStore,
    export_user_notes,
    parse_workspace_todo,
    project_ai_note_groups,
    project_ai_notes,
)
from .prompt_builder import (
    build_checkpoint_resume_prefix,
    build_focus_selection_block,
    build_handoff_prompt,
    build_included_inputs_manifest,
    build_mode_instructions,
    build_referenced_materials_block,
    build_referenced_tickers_block,
)
from .resume_handoff import (
    close_orchestrator_flow,
    resume_turn_flow,
    start_branch_rerun_flow,
    start_cross_review_flow,
    steer_turn_flow,
    stop_turn_flow,
)
from .subagents import TurnSubagentSession
from .turn_dispatch import start_turn_flow
from .turn_streaming import record_mcp_datahub_call, run_single_harness_turn
from .workspace import MAX_UPLOAD_FILES, SessionWorkspace

log = get_logger(__name__)

__all__ = [
    "EVENT_BUFFER_TTL_SECONDS",
    "MAX_BUFFERED_SESSIONS",
    "MAX_EVENT_BUFFER_SIZE",
    "_DEFAULT_FALLBACK_HARNESSES",
    "_EXCLUDED_HARNESS_TOKENS",
    "FinGPTHarnessOrchestrator",
    "_ActiveTurn",
    "_SessionEventStream",
    "build_checkpoint_resume_prefix",
    "build_focus_selection_block",
    "build_handoff_prompt",
    "build_included_inputs_manifest",
    "build_mode_instructions",
    "build_referenced_materials_block",
    "build_referenced_tickers_block",
    "is_builtin_engine_id",
    "is_external_harness_allowed",
    "require_external_harness_access",
]


class FinGPTHarnessOrchestrator:
    """Manages external-harness FinGPT sessions, instant switching, handoff, and streaming turns."""

    def __init__(
        self,
        store: Store,
        *,
        harness_registry: Any = None,
        mcp_bridge: HarnessMCPBridge | None = None,
        adapter_factory: Callable[[dict[str, Any]], HarnessAdapter] | None = None,
        history_store: Any = None,
        library_picker: Any = None,
        research_service: Any = None,
        service_only: bool = False,
        stop_grace_seconds: float = 2.0,
    ) -> None:
        self.store = store
        self.harness_registry = harness_registry
        self.mcp_bridge = mcp_bridge or HarnessMCPBridge()
        self._adapter_factory = adapter_factory or get_adapter
        self._history_store = history_store
        self._library_picker = library_picker
        self._research_service = research_service
        self.service_only = service_only
        self.stop_grace_seconds = stop_grace_seconds
        self.ledgers = SessionLedgerStore()
        self.notes = SessionNotesStore()
        self.acp_pool = AcpProcessPool()
        self._active_turns: dict[str, _ActiveTurn] = {}
        self._turn_subagents: dict[str, TurnSubagentSession] = {}
        self._subscribers: dict[str, set[asyncio.Queue[tuple[str, dict[str, Any]]]]] = {}
        self._event_streams: dict[str, _SessionEventStream] = {}

    def _register_turn_subagents(self, turn_id: str, session: TurnSubagentSession) -> None:
        self._turn_subagents[turn_id] = session

    def _unregister_turn_subagents(self, turn_id: str) -> None:
        self._turn_subagents.pop(turn_id, None)

    async def handle_subagent_mcp_call(
        self,
        record: Any,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Dispatch `spawn_research_subagent` / `wait_research_subagents` MCP tool calls."""
        sub_session = self._turn_subagents.get(str(getattr(record, "turn_id", "") or ""))
        if sub_session is None:
            raise HarnessRuntimeError(
                "当前轮次未启用子智能体运行时或已结束",
                "subagent_session_unavailable",
                409,
            )
        if tool_name == "spawn_research_subagent":
            return await sub_session.spawn(
                title=str(arguments.get("title") or ""),
                role=str(arguments.get("role") or ""),
                task=str(arguments.get("task") or ""),
                read_only=bool(arguments.get("read_only", False)),
            )
        if tool_name == "wait_research_subagents":
            raw_ids = arguments.get("subagent_ids")
            ids = (
                [str(x).strip() for x in raw_ids if str(x).strip()]
                if isinstance(raw_ids, list)
                else None
            )
            return await sub_session.wait(
                subagent_ids=ids,
                wait_all=bool(arguments.get("wait_all", True)),
                timeout_seconds=float(arguments.get("timeout_seconds") or 45.0),
            )
        raise HarnessRuntimeError(f"未知子智能体工具：{tool_name}", "tool_not_found", 404)

    def get_history_store(self) -> Any:
        if self._history_store is None:
            try:
                from .history_store import FinGPTHistoryStore

                self._history_store = FinGPTHistoryStore(self.store.root, self.store)
            except ImportError as exc:
                raise HarnessRuntimeError(
                    "会话专题文件夹与全文检索模块尚未就绪",
                    "history_store_unavailable",
                    503,
                ) from exc
        return self._history_store

    def get_multi_asset_directory(self) -> Any:
        directory = getattr(self, "_multi_asset_directory", None)
        if directory is None:
            from .multi_asset_directory import MultiAssetDirectory

            directory = MultiAssetDirectory(self.store.root)
            self._multi_asset_directory = directory
        return directory

    def get_library_picker(self, *, research_service: Any = None) -> Any:
        if research_service is not None and self._research_service is None:
            self._research_service = research_service
        if self._library_picker is None:
            try:
                from .library_picker import FinGPTLibraryPicker

                self._library_picker = FinGPTLibraryPicker(self._research_service)
            except ImportError as exc:
                raise HarnessRuntimeError(
                    "知识库与研报库选材模块尚未就绪",
                    "library_picker_unavailable",
                    503,
                ) from exc
        return self._library_picker

    def _check_access(self) -> None:
        require_external_harness_access(service_only=self.service_only)
        if (
            self.harness_registry is not None
            and callable(getattr(self.harness_registry, "is_allowed", None))
            and not self.harness_registry.is_allowed()
        ):
            raise HarnessRuntimeError(
                "仅主管理员/本机受信账户可使用外置 Harness",
                "external_harness_forbidden",
                403,
            )

    def _resolve_harness_spec(
        self,
        harness_id: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
        require_ready: bool = False,
    ) -> dict[str, Any]:
        return resolve_harness_spec(
            self.harness_registry,
            harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            require_ready=require_ready,
        )

    @staticmethod
    def _coerce_spec(obj: Any) -> dict[str, Any]:
        return coerce_harness_spec(obj)

    def _assert_external_session_row(self, sid: str) -> dict[str, Any]:
        row = self.store.session(sid)
        family = row.get("session_family")
        engine = row.get("execution_engine")
        if family != SESSION_FAMILY_EXTERNAL or (
            isinstance(engine, str) and engine.lower() in BUILTIN_ENGINE_IDS
        ):
            raise HarnessRuntimeError(
                "内置会话（AlphaDesk / 内置 DSH）与外置 Harness 会话不可跨体系切换，请新建外置研究会话",
                "harness_family_mismatch",
                409,
            )
        return row

    def _workspace(self, sid: str) -> SessionWorkspace:
        return SessionWorkspace(sid, self.store.directory(sid))

    def _get_event_stream(self, sid: str) -> _SessionEventStream:
        stream = self._event_streams.get(sid)
        if stream is None:
            stream = _SessionEventStream()
            self._event_streams[sid] = stream
        return stream

    def _last_event_seq(self, sid: str) -> int:
        stream = self._event_streams.get(sid)
        return stream.last_seq if stream is not None else 0

    def _prune_event_buffers(self, now_mono: float) -> None:
        prune_event_buffers(
            self._event_streams,
            active_turns=self._active_turns,
            subscribers=self._subscribers,
            now_mono=now_mono,
        )

    def _publish(self, sid: str, event_name: str, payload: dict[str, Any]) -> int:
        return publish_session_event(self, sid, event_name, payload)

    def _publish_snapshot(self, sid: str) -> dict[str, Any]:
        snap = self.detail(sid)
        self._publish(sid, "snapshot", snap)
        return snap

    def has_active_turn(self, sid: str) -> bool:
        return sid in self._active_turns

    def list_sessions(self) -> list[dict[str, Any]]:
        self._check_access()
        items: list[dict[str, Any]] = []
        for sid, row in self.store.data.get("sessions", {}).items():
            if not isinstance(row, dict) or row.get("deleted_at") is not None:
                continue
            if row.get("session_family") != SESSION_FAMILY_EXTERNAL:
                continue
            try:
                ledger = self.ledgers.load(sid, self.store.directory(sid))
            except HarnessRuntimeError:
                ledger = None
            active = self._active_turns.get(sid)
            is_live_running = bool(active and not active.task.done())
            summary = project_session_summary(row, ledger)
            if is_live_running:
                summary["status"] = "running"
            elif summary.get("status") == "running":
                summary["status"] = "interrupted"
            items.append(summary)
        items.sort(key=lambda item: item["updated_at"], reverse=True)
        return items

    def create_session(
        self,
        *,
        harness_id: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        mode: str | None = None,
        deep_research: bool | None = None,
        title: str | None = None,
        as_of: str | None = None,
        pinned_skills: list[str] | None = None,
    ) -> dict[str, Any]:
        self._check_access()
        validated_as_of = validate_as_of_date(as_of)
        resolved_mode, resolved_deep = resolve_mode_and_deep_research(
            mode,
            deep_research,
            default_mode="quick",
            default_deep=False,
        )
        spec = self._resolve_harness_spec(
            harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            require_ready=False,
        )
        clean_title = (title or "外置 Harness 研究").strip()[:120] or "外置 Harness 研究"
        clean_pinned = self._normalize_skill_id_list(pinned_skills)
        row = self.store.create("fingpt", clean_title)
        now = time.time()
        row.update(
            session_family=SESSION_FAMILY_EXTERNAL,
            execution_engine=SESSION_FAMILY_EXTERNAL,
            fingpt_terminal=True,
            created=True,
            harness_id=spec["id"],
            harness_name=normalize_harness_display_name(spec.get("name") or spec["id"]),
            model=spec["effective_model"],
            reasoning_effort=spec["effective_reasoning_effort"],
            research_mode=resolved_mode,
            harness_mode=resolved_mode,
            deep_research=resolved_deep,
            as_of=validated_as_of,
            pinned_skills=clean_pinned,
            created_at=now,
            updated_at=now,
        )
        self.store.save()
        sid = row["id"]
        self._workspace(sid)
        ledger = self.ledgers.load(sid, self.store.directory(sid))
        self.ledgers.save(sid, self.store.directory(sid), ledger)
        log.info(
            "fingpt_external_session_created",
            session_id=sid,
            harness_id=spec["id"],
            model=spec["effective_model"],
            reasoning_effort=spec["effective_reasoning_effort"],
            mode=resolved_mode,
            deep_research=resolved_deep,
            pinned_skill_count=len(clean_pinned),
        )
        return self.detail(sid)

    @staticmethod
    def _normalize_skill_id_list(raw: list[str] | None) -> list[str]:
        return normalize_skill_id_list(raw)

    def list_available_skills(self, *, query: str = "") -> list[dict[str, Any]]:
        """List enabled public skills from the workbench capability catalog for the `/` Skill picker."""
        self._check_access()
        return list_available_skills(self._research_service, query=query)

    def _resolve_skill_records(self, skill_ids: list[str]) -> list[dict[str, Any]]:
        """Resolve full Skill instructions & companion files from workbench capabilities."""
        return resolve_skill_records(self._research_service, skill_ids)

    def _lookup_skill_name(self, skill_id: str | None) -> str | None:
        return lookup_skill_name(self._research_service, skill_id)

    def _build_mounted_capabilities(
        self,
        row: dict[str, Any],
        ledger: dict[str, Any],
    ) -> dict[str, Any]:
        return build_mounted_capabilities(
            self._research_service,
            row,
            ledger,
            skill_name_lookup=self._lookup_skill_name,
        )

    def update_context(
        self,
        sid: str,
        *,
        pinned_skills: list[str] | None = None,
        as_of: str | None = None,
        clear_as_of: bool = False,
        notify_on_complete: bool | None = None,
        notify_channel_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Update session-level pinned skills, historical as_of research date, and explicit completion notifications."""
        self._check_access()
        row = self._assert_external_session_row(sid)
        validated_as_of = (
            validate_as_of_date(as_of) if (not clear_as_of and as_of is not None) else None
        )
        if pinned_skills is not None:
            row["pinned_skills"] = self._normalize_skill_id_list(pinned_skills)
        if clear_as_of:
            row["as_of"] = None
        elif as_of is not None:
            row["as_of"] = validated_as_of

        if notify_on_complete is not None or notify_channel_ids is not None:
            session_root = self.store.directory(sid)
            ledger = self.ledgers.load(sid, session_root)
            if notify_on_complete is not None:
                ledger["notify_on_complete"] = bool(notify_on_complete)
            if notify_channel_ids is not None:
                clean_channels: list[str] = []
                seen_ch: set[str] = set()
                for raw_ch in notify_channel_ids:
                    ch = str(raw_ch or "").strip()
                    if ch and ch not in seen_ch:
                        seen_ch.add(ch)
                        clean_channels.append(ch[:120])
                        if len(clean_channels) >= 10:
                            break
                ledger["notify_channel_ids"] = clean_channels
            self.ledgers.save(sid, session_root, ledger)

        row["updated_at"] = time.time()
        self.store.save()
        log.info(
            "fingpt_external_context_updated",
            session_id=sid,
            pinned_skill_count=len(row.get("pinned_skills") or []),
            has_as_of=bool(row.get("as_of")),
            notify_on_complete=notify_on_complete,
        )
        return self._publish_snapshot(sid)

    def switch_harness(
        self,
        sid: str,
        *,
        harness_id: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        mode: str | None = None,
        deep_research: bool | None = None,
    ) -> dict[str, Any]:
        """Instant millisecond session harness/model switch; never scans history or blocks on other sessions."""
        self._check_access()
        row = self._assert_external_session_row(sid)
        resolved_mode: str | None = None
        resolved_deep: bool | None = None
        if mode is not None or deep_research is not None:
            resolved_mode, resolved_deep = resolve_mode_and_deep_research(
                mode,
                deep_research,
                default_mode=str(row.get("research_mode") or "quick"),
                default_deep=(
                    row.get("deep_research") if isinstance(row.get("deep_research"), bool) else None
                ),
            )
        spec = self._resolve_harness_spec(
            harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            require_ready=False,
        )

        row["harness_id"] = spec["id"]
        row["harness_name"] = normalize_harness_display_name(spec.get("name") or spec["id"])
        row["model"] = spec["effective_model"]
        row["reasoning_effort"] = spec["effective_reasoning_effort"]
        if resolved_mode is not None:
            row["research_mode"] = resolved_mode
            row["harness_mode"] = resolved_mode
            row["deep_research"] = bool(resolved_deep)
        row["updated_at"] = time.time()
        self.store.save()

        # Lightweight preference sync (never invokes legacy configure_model).
        if self.harness_registry is not None and callable(
            getattr(self.harness_registry, "set_preference", None)
        ):
            try:
                try:
                    self.harness_registry.set_preference(
                        spec["id"],
                        model=spec["effective_model"] or None,
                        reasoning_effort=spec["effective_reasoning_effort"],
                    )
                except TypeError:
                    self.harness_registry.set_preference(
                        spec["id"],
                        model=spec["effective_model"] or None,
                    )
            except Exception as exc:  # noqa: BLE001 - preference sync must not block session switch
                log.warning(
                    "fingpt_harness_preference_sync_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )

        log.info(
            "fingpt_external_harness_switched",
            session_id=sid,
            harness_id=spec["id"],
            model=spec["effective_model"],
            reasoning_effort=spec["effective_reasoning_effort"],
            mode=row.get("research_mode"),
        )
        return self._publish_snapshot(sid)

    def _session_organization(self, sid: str, row: dict[str, Any]) -> dict[str, Any]:
        if self._history_store is not None and callable(
            getattr(self._history_store, "get_organization", None)
        ):
            try:
                return dict(self._history_store.get_organization(sid))
            except Exception as exc:  # noqa: BLE001
                log.debug(
                    "fingpt_history_org_fallback",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
        else:
            try:
                return dict(self.get_history_store().get_organization(sid))
            except HarnessRuntimeError:
                pass
        return {
            "pinned": bool(row.get("pinned", False)),
            "archived": bool(row.get("archived", False)),
            "folder_id": row.get("folder_id"),
        }

    def detail(self, sid: str) -> dict[str, Any]:
        self._check_access()
        row = self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
        active = self._active_turns.get(sid)
        active_turn_id = active.turn_id if active and not active.task.done() else None
        all_files, input_files, artifact_files = ws.list_partitioned_files()
        user_notes = self.notes.load(sid, session_root)
        ai_notes = project_ai_notes(ledger, ws, artifact_files=artifact_files)
        todo_progress = parse_workspace_todo(ws, all_files=all_files)
        todo_tree = (
            todo_progress.get("tree", [])
            if isinstance(todo_progress, dict) and isinstance(todo_progress.get("tree"), list)
            else []
        )
        ai_note_groups = project_ai_note_groups(
            ledger,
            ws,
            artifact_files=artifact_files,
            todo_progress=todo_progress,
        )
        organization = self._session_organization(sid, row)
        mounted_capabilities = self._build_mounted_capabilities(row, ledger)
        has_delivery_channels = has_configured_delivery_channels(self._research_service)
        return project_session_detail(
            row,
            ledger,
            all_files,
            active_turn_id=active_turn_id,
            last_event_seq=self._last_event_seq(sid),
            input_files=input_files,
            artifact_files=artifact_files,
            user_notes=user_notes,
            ai_notes=ai_notes,
            todo_progress=todo_progress,
            todo_tree=todo_tree,
            ai_note_groups=ai_note_groups,
            organization=organization,
            mounted_capabilities=mounted_capabilities,
            has_configured_delivery_channels=has_delivery_channels,
        )

    def list_workspace_files(self, sid: str) -> list[dict[str, Any]]:
        self._check_access()
        self._assert_external_session_row(sid)
        ledger = self.ledgers.load(sid, self.store.directory(sid))
        return apply_file_attributions(
            self._workspace(sid).list_files(),
            ledger.get("file_attributions"),
        )

    def read_workspace_file_preview(self, sid: str, rel_path: str) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        return self._workspace(sid).read_preview(rel_path)

    def structured_preview(
        self,
        sid: str,
        rel_path: str,
        *,
        sheet: str | None = None,
        max_rows: int = 200,
        max_cols: int = 50,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        preview = structured_file_preview(
            self._workspace(sid),
            rel_path,
            sheet=sheet,
            max_rows=max_rows,
            max_cols=max_cols,
        )
        if (
            str(preview.get("path") or rel_path).lower().endswith(".chart.json")
            and preview.get("kind") == "text"
            and isinstance(preview.get("text"), str)
            and not preview.get("truncated")
        ):
            parsed_spec: dict[str, Any] | None = None
            try:
                raw_obj = json.loads(preview["text"])
                if isinstance(raw_obj, dict):
                    try:
                        from . import chart_spec as chart_spec_mod  # type: ignore[attr-defined]

                        normalizer = getattr(
                            chart_spec_mod, "validate_chart_spec", None
                        ) or getattr(chart_spec_mod, "normalize_chart_spec", None)
                        parsed_spec = normalizer(raw_obj) if callable(normalizer) else raw_obj
                    except Exception:  # noqa: BLE001
                        parsed_spec = raw_obj
            except ValueError:
                parsed_spec = None
            preview = {
                **preview,
                "kind": "chart",
                "preview_kind": "chart_json",
                "chart_spec": parsed_spec,
            }
        return preview

    def upload_files(self, sid: str, files: list[tuple[str, bytes]]) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        if not files:
            raise HarnessRuntimeError("请至少选择一个上传文件", "empty_upload", 422)
        if len(files) > MAX_UPLOAD_FILES:
            raise HarnessRuntimeError(
                f"单次最多上传 {MAX_UPLOAD_FILES} 个文件", "upload_count_limit", 422
            )
        ws = self._workspace(sid)
        uploaded: list[dict[str, Any]] = []
        for filename, content in files:
            item = ws.save_upload(filename, content)
            uploaded.append(item)
            self._publish(sid, "workspace_file", item)
        self._publish_snapshot(sid)
        return {"uploaded": uploaded, "input_files": ws.list_input_files()}

    def set_input_included(self, sid: str, rel_path: str, included_in_turn: bool) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        ws = self._workspace(sid)
        item = ws.set_input_included(rel_path, included_in_turn)
        self._publish_snapshot(sid)
        return {"item": item, "input_files": ws.list_input_files()}

    def remove_input(self, sid: str, rel_path: str) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        ws = self._workspace(sid)
        removed = ws.remove_input(rel_path)
        self._publish_snapshot(sid)
        return {"removed": removed, "input_files": ws.list_input_files()}

    async def add_library_reference(
        self,
        sid: str,
        *,
        source_type: str,
        source_id: str,
        version: str | None = None,
        title: str | None = None,
        request: Any = None,
        research_service: Any = None,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        ws = self._workspace(sid)
        picker = self.get_library_picker(research_service=research_service)
        frozen = await picker.freeze_reference_to_workspace(
            ws,
            source_type=source_type,
            source_id=source_id,
            version=version,
            title=title,
            request=request,
        )
        item = ws.register_reference_metadata(frozen)
        self._publish(sid, "workspace_file", item)
        self._publish_snapshot(sid)
        return {"item": item, "input_files": ws.list_input_files()}

    def _project_notes_payload(
        self,
        sid: str,
        session_root: Path,
        user_notes: dict[str, Any],
    ) -> dict[str, Any]:
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
        all_files, _, artifact_files = ws.list_partitioned_files()
        todo_progress = parse_workspace_todo(ws, all_files=all_files)
        todo_tree = (
            todo_progress.get("tree", [])
            if isinstance(todo_progress, dict) and isinstance(todo_progress.get("tree"), list)
            else []
        )
        return {
            "user_notes": user_notes,
            "ai_notes": project_ai_notes(ledger, ws, artifact_files=artifact_files),
            "todo_progress": todo_progress,
            "todo_tree": todo_tree,
            "ai_note_groups": project_ai_note_groups(
                ledger, ws, artifact_files=artifact_files, todo_progress=todo_progress
            ),
        }

    def get_notes(self, sid: str) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        return self._project_notes_payload(sid, session_root, self.notes.load(sid, session_root))

    def update_notes(
        self,
        sid: str,
        *,
        content: str | None = None,
        inject_to_context: bool | None = None,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        user_notes = self.notes.save(
            sid,
            session_root,
            content=content,
            inject_to_context=inject_to_context,
        )
        payload = self._project_notes_payload(sid, session_root, user_notes)
        self._publish_snapshot(sid)
        return payload

    def append_note_excerpt(
        self,
        sid: str,
        *,
        text: str,
        source_label: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        user_notes = self.notes.append_excerpt(
            sid,
            session_root,
            text=text,
            source_label=source_label,
            source_id=source_id,
        )
        payload = self._project_notes_payload(sid, session_root, user_notes)
        self._publish_snapshot(sid)
        return payload

    def export_notes(self, sid: str, *, fmt: str = "md") -> tuple[bytes, str, str]:
        self._check_access()
        row = self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        user_notes = self.notes.load(sid, session_root)
        return export_user_notes(
            str(row.get("title") or "研究笔记"),
            user_notes,
            fmt="docx" if fmt == "docx" else "md",
        )

    def resolve_workspace_file(self, sid: str, rel_path: str) -> Path:
        self._check_access()
        self._assert_external_session_row(sid)
        return self._workspace(sid).resolve_safe_path(rel_path, must_exist=True)

    def record_mcp_datahub_call(
        self,
        sid: str,
        *,
        turn_id: str,
        tool_name: str,
        arguments: Any = None,
        result: Any = None,
        duration_ms: int | None = None,
        status: str = "completed",
    ) -> list[dict[str, Any]]:
        """Host-side /mcp/harness call interceptor: purifies sources, unwraps tools/skills, and updates timeline."""
        return record_mcp_datahub_call(
            self,
            sid,
            turn_id=turn_id,
            tool_name=tool_name,
            arguments=arguments,
            result=result,
            duration_ms=duration_ms,
            status=status,
        )

    async def start_turn(
        self,
        sid: str,
        *,
        prompt: str,
        harness_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        mode: str | None = None,
        deep_research: bool | None = None,
        plan_first: bool = False,
        compare_mode: bool = False,
        compare_options: dict[str, Any] | None = None,
        confirmed_outline: dict[str, Any] | None = None,
        as_of: str | None = None,
        include_work_notes: bool = False,
        work_notes: str | None = None,
        selected_skills: list[str] | None = None,
        pinned_skills: list[str] | None = None,
        focus_selection: dict[str, Any] | None = None,
        focus_selections: list[dict[str, Any]] | None = None,
        collaboration: dict[str, Any] | None = None,
        referenced_tickers: list[dict[str, Any]] | None = None,
        referenced_materials: list[dict[str, Any]] | None = None,
        inline_tokens: list[dict[str, Any]] | None = None,
        request: Any = None,
        force_handoff: bool = False,
        steering_prefix: str | None = None,
        silent_user_message: bool = False,
        is_steer: bool = False,
    ) -> dict[str, Any]:
        """Start one streaming external-harness turn (202 accepted)."""
        return await start_turn_flow(
            self,
            sid,
            prompt=prompt,
            harness_id=harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            mode=mode,
            deep_research=deep_research,
            plan_first=plan_first,
            compare_mode=compare_mode,
            compare_options=compare_options,
            confirmed_outline=confirmed_outline,
            as_of=as_of,
            include_work_notes=include_work_notes,
            work_notes=work_notes,
            selected_skills=selected_skills,
            pinned_skills=pinned_skills,
            focus_selection=focus_selection,
            focus_selections=focus_selections,
            collaboration=collaboration,
            referenced_tickers=referenced_tickers,
            referenced_materials=referenced_materials,
            inline_tokens=inline_tokens,
            request=request,
            force_handoff=force_handoff,
            steering_prefix=steering_prefix,
            silent_user_message=silent_user_message,
            is_steer=is_steer,
        )

    async def _run_turn(
        self,
        sid: str,
        turn_id: str,
        adapter: HarnessAdapter,
        ctx: AdapterContext,
        turn_meta: dict[str, Any],
        *,
        fallback_adapter: HarnessAdapter | None = None,
    ) -> None:
        await run_single_harness_turn(
            self,
            sid,
            turn_id,
            adapter,
            ctx,
            turn_meta,
            fallback_adapter=fallback_adapter,
        )

    async def _maybe_dispatch_completion_notification(
        self,
        *,
        session_id: str,
        title: str,
        summary: str,
        status: str,
        channel_ids: list[str],
        harness_name: str,
        model: str,
    ) -> None:
        """Fail-safe lazy completion notification dispatcher; never raises or blocks turn completion."""
        await dispatch_completion_notification(
            self._research_service,
            session_id=session_id,
            title=title,
            summary=summary,
            status=status,
            channel_ids=channel_ids,
            harness_name=harness_name,
            model=model,
        )

    async def start_cross_review(
        self,
        sid: str,
        *,
        target_turn_id: str | None = None,
        reviewer_harness_id: str,
        reviewer_model: str | None = None,
        reviewer_reasoning_effort: str | None = None,
        perspective: str = "comprehensive",
        instructions: str | None = None,
    ) -> tuple[str, int]:
        """Start an independent one-click Cross-Review / Red-Team turn without mutating prior turns."""
        return await start_cross_review_flow(
            self,
            sid,
            target_turn_id=target_turn_id,
            reviewer_harness_id=reviewer_harness_id,
            reviewer_model=reviewer_model,
            reviewer_reasoning_effort=reviewer_reasoning_effort,
            perspective=perspective,
            instructions=instructions,
        )

    async def start_branch_rerun(
        self,
        sid: str,
        *,
        branch_id: str,
        turn_id: str | None = None,
        instruction: str | None = None,
        refresh_synthesis: bool = True,
    ) -> tuple[str, int]:
        """Re-execute a single chapter/worker branch and optionally refresh lead synthesis."""
        return await start_branch_rerun_flow(
            self,
            sid,
            branch_id=branch_id,
            turn_id=turn_id,
            instruction=instruction,
            refresh_synthesis=refresh_synthesis,
        )

    async def stop_turn(self, sid: str) -> dict[str, Any]:
        """Stop active turn cleanly (SIGTERM -> SIGKILL all process groups) while preserving partial artifacts."""
        return await stop_turn_flow(self, sid)

    async def steer_turn(
        self,
        sid: str,
        *,
        instruction: str,
        mode: str | None = None,
        deep_research: bool | None = None,
        harness_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        as_of: str | None = None,
        selected_input_files: list[str] | None = None,
        selected_skills: list[str] | None = None,
        focus_selection: dict[str, Any] | None = None,
        focus_selections: list[dict[str, Any]] | None = None,
        inline_tokens: list[dict[str, Any]] | None = None,
    ) -> tuple[str, int]:
        """Interrupt active turn (preserving partial progress/files), record steered step, and start continuation turn."""
        return await steer_turn_flow(
            self,
            sid,
            instruction=instruction,
            mode=mode,
            deep_research=deep_research,
            harness_id=harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            as_of=as_of,
            selected_input_files=selected_input_files,
            selected_skills=selected_skills,
            focus_selection=focus_selection,
            focus_selections=focus_selections,
            inline_tokens=inline_tokens,
        )

    async def resume_turn(
        self,
        sid: str,
        *,
        harness_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        mode: str | None = None,
        deep_research: bool | None = None,
        instruction: str | None = None,
        selected_skills: list[str] | None = None,
    ) -> tuple[str, int]:
        """Resume an interrupted/failed session from its latest checkpoint (same harness or switched harness)."""
        return await resume_turn_flow(
            self,
            sid,
            harness_id=harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            mode=mode,
            deep_research=deep_research,
            instruction=instruction,
            selected_skills=selected_skills,
        )

    async def stream_session_events(
        self,
        sid: str,
        *,
        after_seq: int = 0,
        turn_id: str | None = None,
        is_disconnected: Callable[[], Any] | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
        """Replay buffered events (seq > after_seq) and stream live events until turn completion."""
        async for item in stream_session_events(
            self,
            sid,
            after_seq=after_seq,
            turn_id=turn_id,
            is_disconnected=is_disconnected,
            heartbeat_seconds=heartbeat_seconds,
        ):
            yield item

    async def subscribe_events(
        self,
        sid: str,
        *,
        is_disconnected: Callable[[], Any] | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
        """Async generator yielding ('snapshot', detail), granular events, or ('heartbeat', None)."""
        async for item in subscribe_session_events(
            self,
            sid,
            is_disconnected=is_disconnected,
            heartbeat_seconds=heartbeat_seconds,
        ):
            yield item

    async def close(self) -> None:
        """Terminate all running external harness subprocess groups cleanly on shutdown."""
        await close_orchestrator_flow(self)
