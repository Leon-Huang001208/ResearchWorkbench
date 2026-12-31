"""Web-only startup: python -m uvicorn app.research_web.main:app --port 8088."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import os
import re
import shutil
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from urllib.parse import quote, urlsplit
from uuid import uuid4

from fastapi import FastAPI, Header, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from core.observability import get_logger, setup_logging

from .ai_news_service import create_ai_news_service
from .api_parameter_docs import install_openapi_parameter_docs
from .capabilities.models import CapabilityError
from .client import ExternalExecutionClient, ExternalHarnessRuntimeClient, RuntimeFailure
from .credential_backend import default_credential_backend
from .datahub.rsi_routes import get_or_init_rsi_service
from .hot_service import HotWebService
from .main_parts import (
    _CONDITIONAL_ETAG_PATHS,
    _SERVICE_ONLY_KNOWLEDGE_POST,
    _SERVICE_ONLY_READ,
    _SERVICE_ONLY_READ_PATTERN,
    _TERMINAL_REPORTS,
    UPLOAD_EXTENSIONS,
    AnswerItem,
    Answers,
    AppearanceUpdate,
    Approval,
    DeskSelection,
    ModelConfig,
    ModelProfileConfig,
    NewSession,
    Prompt,
    Rename,
    RuntimeTelemetryCollector,
    SessionSearch,
    TabbitAccess,
    TabbitConfig,
    TabbitTabRef,
    _preview_report_activity,
    _service_only_route_allowed,
    _SessionEventRingBuffer,
    install_middlewares,
    register_exception_handlers,
    register_resident_routes,
    register_routers,
)
from .multiuser.collaboration_policy import validate_upload_magic_bytes
from .qa_attachments import ATTACHMENT_EXTENSIONS as QA_ATTACHMENT_EXTENSIONS
from .research_bot_diagnostics import diagnostic as research_bot_diagnostic
from .research_bots import research_bot_configuration
from .runtime_telemetry import (
    SSE_HEARTBEAT_FRAME,
    RuntimeTelemetry,
    resolve_sse_heartbeat_seconds,
)
from .schemas_responses import AppearanceStateDoc
from .service import ResearchService
from .store import Store, StoreError
from .tabbit import TabbitError
from .tenant_policy import enabled as tenant_mode_enabled
from .wave6_platform_routes import close_wave6_platform_state, init_wave6_platform_state

log = get_logger(__name__)
UI = Path(__file__).parent / "ui"
ROOT = Path(
    os.environ.get("RESEARCH_DATA_HOME", str(Path.home() / ".research-workbench" / "research-web"))
)


def create_app(service: ResearchService | None = None) -> FastAPI:
    # Operator opt-in for one authenticated Tailscale Serve HTTPS origin only.
    # Never derive trust from Host, X-Forwarded-Host, or a wildcard suffix.
    private_origin = os.environ.get("RESEARCH_WEB_PRIVATE_ORIGIN", "")
    if private_origin and not re.fullmatch(
        r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.tail[a-z0-9]+\.ts\.net",
        private_origin,
    ):
        log.error("research_web_private_origin_invalid")
        raise ValueError("private_origin_invalid")
    private_host = urlsplit(private_origin).hostname if private_origin else None
    access = {
        "mode": "tailscale" if private_origin else "loopback",
        "origin": private_origin or None,
    }

    service_only = (
        getattr(service, "service_only", False)
        if service is not None
        else tenant_mode_enabled() and os.environ.get("RWB_TENANT_SERVICE_ONLY") == "1"
    )

    telemetry = RuntimeTelemetry()
    telemetry_collector = RuntimeTelemetryCollector(telemetry)
    sse_event_buffer = _SessionEventRingBuffer(max_events_per_session=64)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        setup_logging()
        active = service or ResearchService(
            ExternalExecutionClient() if service_only else ExternalHarnessRuntimeClient(),
            Store(ROOT),
            owned=not service_only,
            expected_cwd=None,
            auto_probe_on_start=not tenant_mode_enabled(),
        )
        app.state.research = active
        app.state.runtime_telemetry = telemetry
        app.state.runtime_telemetry_collector = telemetry_collector
        app.state.datahub_rsi = get_or_init_rsi_service(app)
        if not tenant_mode_enabled():
            app.state.ai_news = create_ai_news_service(
                Path(__file__).resolve().parents[2],
                active.store.root,
                credentials=default_credential_backend,
            )
            app.state.aihot = app.state.ai_news.reader
        app.state.hot = HotWebService(Path(__file__).resolve().parents[2], active.store.root)
        await active.start()
        telemetry.start_loop_probe()
        telemetry_collector.start()
        log.info(
            "research_web_started",
            engine="external" if getattr(active, "service_only", False) else "external_harness",
            legacy_services=False,
            web_access=access["mode"],
        )
        try:
            yield
        finally:
            try:
                await telemetry_collector.stop()
            finally:
                try:
                    await telemetry.stop_loop_probe()
                finally:
                    close_wave6_platform_state(app)
                    try:
                        await app.state.hot.close()
                    finally:
                        await active.close()

    app = FastAPI(title="Research Workbench Research Web", lifespan=lifespan)
    app.state.runtime_telemetry = telemetry
    app.state.runtime_telemetry_collector = telemetry_collector
    app.state.sse_event_buffer = sse_event_buffer
    init_wave6_platform_state(app)
    install_openapi_parameter_docs(app)

    install_middlewares(
        app,
        private_origin=private_origin,
        private_host=private_host,
        service_only=service_only,
        telemetry=telemetry,
    )
    register_routers(app, service_only=service_only)
    register_resident_routes(app)
    register_exception_handlers(app)

    def svc(request: Request) -> ResearchService:
        return request.app.state.research

    @app.get("/api/research/runtime")
    async def runtime(request: Request) -> dict[str, Any]:
        research = svc(request)
        return {
            **await research.runtime(),
            "web_access": access,
            "research_bot": research_bot_diagnostic(research_bot_configuration(research)),
        }

    @app.get("/api/research/runtime/telemetry")
    async def runtime_telemetry_endpoint(request: Request) -> dict[str, Any]:
        """Read-only runtime telemetry (route latencies, RSS/FD, loop lag, deprecations, LLM FinOps; zero secrets)."""
        collector: RuntimeTelemetryCollector | None = getattr(
            request.app.state, "runtime_telemetry_collector", None
        )
        if collector is not None:
            return collector.combined_snapshot()
        active_telemetry: RuntimeTelemetry = request.app.state.runtime_telemetry
        return active_telemetry.snapshot()

    @app.post("/api/research/runtime/refresh")
    async def refresh_runtime_diagnostics(request: Request) -> dict[str, Any]:
        if request.headers.get("X-Research-User-Action") != "?1":
            raise StoreError(
                "需要明确用户操作才可刷新运行时诊断",
                "runtime_refresh_not_admitted",
                403,
            )
        research = svc(request)
        datahub = getattr(research, "datahub", None)
        if datahub is not None:
            if callable(getattr(datahub, "connection_center", None)):
                try:
                    datahub.connection_center()
                except Exception as exc:  # noqa: BLE001 - diagnostic refresh is non-fatal
                    log.warning(
                        "runtime_refresh_connection_center_failed",
                        error_type=type(exc).__name__,
                    )
            if callable(getattr(datahub, "catalog", None)):
                try:
                    datahub.catalog()
                except Exception as exc:  # noqa: BLE001 - diagnostic refresh is non-fatal
                    log.warning(
                        "runtime_refresh_catalog_failed",
                        error_type=type(exc).__name__,
                    )
        local_integrations = getattr(research, "local_integrations", None)
        if local_integrations is not None and callable(
            getattr(local_integrations, "snapshot", None)
        ):
            try:
                local_integrations.snapshot(persist=False)
            except Exception as exc:  # noqa: BLE001 - diagnostic refresh is non-fatal
                log.warning(
                    "runtime_refresh_local_integrations_failed",
                    error_type=type(exc).__name__,
                )
        integrations = getattr(research, "integrations", None)
        if integrations is not None and callable(getattr(integrations, "status", None)):
            try:
                integrations.status("all")
            except Exception as exc:  # noqa: BLE001 - diagnostic refresh is non-fatal
                log.warning(
                    "runtime_refresh_integrations_failed",
                    error_type=type(exc).__name__,
                )
        runtime_state = {
            **await research.runtime(),
            "web_access": access,
            "research_bot": research_bot_diagnostic(research_bot_configuration(research)),
        }
        refreshed_at = datetime.now(UTC).isoformat()
        log.info("runtime_diagnostics_refreshed")
        return {
            "ok": True,
            "refreshed_at": refreshed_at,
            "runtime": runtime_state,
        }

    @app.get(
        "/api/research/appearance",
        responses={200: {"model": AppearanceStateDoc}},
    )
    async def get_appearance(request: Request) -> Any:
        return svc(request).store.appearance_preferences()

    @app.put(
        "/api/research/appearance",
        responses={200: {"model": AppearanceStateDoc}},
    )
    async def put_appearance(body: AppearanceUpdate, request: Request) -> Any:
        updates = body.model_dump(exclude={"reset"}, exclude_none=True)
        result = svc(request).store.update_appearance_preferences(updates, reset=body.reset)
        log.info(
            "appearance_preferences_updated",
            keys=sorted(updates.keys()),
            reset=body.reset,
        )
        return result

    @app.get("/api/research/models")
    async def models(request: Request) -> dict[str, Any]:
        research = svc(request)
        if getattr(research.client, "is_external_harness_runtime", False) or not getattr(
            research.client, "supports_embedded_execution", False
        ):
            return {
                "groups": [],
                "failures": [],
                "execution_engine": "external_harness",
            }
        result = await research.client.rpc("llm.models", {})
        return {
            "groups": [{**group, "provider": group["id"]} for group in result["groups"]],
            "failures": result["failures"],
        }

    @app.put("/api/research/runtime/model")
    async def configure_model(body: ModelConfig, request: Request) -> Any:
        if body.clear_api_key and body.api_key is not None:
            raise StoreError("替换与清除凭据不能同时提交", "invalid_request", 422)
        return await svc(request).configure_model(
            body.provider,
            body.model,
            body.api_key,
            clear_api_key=body.clear_api_key,
            base_url=body.base_url,
            protocol=body.protocol,
            credential_mode=body.credential_mode,
        )

    @app.get("/api/research/model-profiles")
    async def model_profiles(request: Request) -> Any:
        return await svc(request).list_model_profiles()

    @app.post("/api/research/model-profiles")
    async def add_model_profile(body: ModelProfileConfig, request: Request) -> Any:
        return await svc(request).save_model_profile(body)

    @app.put("/api/research/model-profiles/{identity}")
    async def update_model_profile(
        identity: str, body: ModelProfileConfig, request: Request
    ) -> Any:
        return await svc(request).save_model_profile(body, identity)

    @app.post("/api/research/model-profiles/{identity}/activate")
    async def activate_model_profile(identity: str, request: Request) -> Any:
        return await svc(request).activate_model_profile(identity)

    @app.delete("/api/research/model-profiles/{identity}")
    async def archive_model_profile(identity: str, request: Request) -> Any:
        return await svc(request).archive_model_profile(identity)

    @app.post("/api/research/runtime/model/test")
    async def test_model(request: Request) -> Any:
        return await svc(request).test_model()

    @app.get("/api/research/runtime/tabbit")
    async def tabbit_status(request: Request) -> Any:
        return await svc(request).tabbit.status()

    @app.put("/api/research/runtime/tabbit")
    async def configure_tabbit(body: TabbitConfig, request: Request) -> Any:
        research = svc(request)
        await research.ensure_owned()
        status = await research.tabbit.status()
        if body.browser_enabled and status["online_instances"] > 1 and body.instance_id is None:
            raise TabbitError(
                "多个 Tabbit 实例在线时必须选择实例",
                "tabbit_instance_selection_required",
                409,
            )
        return research.tabbit.configure(**body.model_dump())

    @app.get("/api/research/workspaces")
    async def workspaces() -> dict[str, Any]:
        return {"items": [{"id": "research", "name": "我的研究"}]}

    @app.get("/api/research/sessions")
    async def sessions(
        request: Request, view: Literal["active", "deleted", "all"] = "active"
    ) -> dict[str, Any]:
        research = svc(request)
        return {"items": await research.list_sessions(view)}

    @app.post("/api/research/sessions", status_code=201)
    async def create_session(body: NewSession, request: Request) -> Any:
        return await svc(request).create(
            body.mode,
            body.title,
            project_id=body.project_id,
            research_depth=body.research_depth,
            research_mode=body.research_mode,
            source_scope=body.source_scope,
            **({"fingpt_terminal": True} if body.fingpt_terminal else {}),
            **({"fingpt_engine": body.fingpt_engine} if body.fingpt_engine else {}),
        )

    @app.post("/api/research/sessions/search")
    async def search_sessions(body: SessionSearch, request: Request) -> Any:
        return await svc(request).search_sessions(body.query, mode=body.mode)

    @app.get("/api/research/sessions/{sid}")
    async def session(sid: str, request: Request) -> Any:
        return await svc(request).detail(sid)

    @app.post("/api/research/sessions/{sid}/tabbit-access")
    async def tabbit_access(sid: str, body: TabbitAccess, request: Request) -> Any:
        await svc(request).ensure_owned()
        return await svc(request).tabbit.access(sid, body.decision)

    @app.get("/api/research/sessions/{sid}/tabbit-tabs")
    async def tabbit_tabs(
        sid: str,
        request: Request,
        q: str = Query(default="", max_length=200),
        limit: int = Query(default=50, ge=1, le=50),
    ) -> Any:
        return await svc(request).tabbit.tabs(sid, query=q, limit=limit)

    @app.patch("/api/research/sessions/{sid}")
    async def rename(sid: str, body: Rename, request: Request) -> Any:
        research = svc(request)
        await research.ensure_owned()
        row = research.store.session(sid)
        if (
            row.get("execution_engine") not in {"alphadesk", "external_harness"}
            and row.get("session_family") != "external_harness"
        ):
            await research.client.rpc("session.rename", {"sessionId": sid, "title": body.title})
        row["title"] = body.title
        research.store.save()
        return research.summary(row)

    @app.delete("/api/research/sessions/{sid}")
    async def delete_session(sid: str, request: Request) -> Any:
        return await svc(request).soft_delete_session(sid)

    @app.post("/api/research/sessions/{sid}/restore")
    async def restore_session(sid: str, request: Request) -> Any:
        return await svc(request).restore_session(sid)

    @app.delete("/api/research/sessions/{sid}/permanent")
    async def permanently_delete_session(sid: str, request: Request) -> Any:
        return await svc(request).permanent_delete_session(sid)

    @app.post("/api/research/sessions/{sid}/messages", status_code=202)
    async def send(
        sid: str,
        body: Prompt,
        request: Request,
        idempotency_key: str = Header(min_length=8, max_length=128),
    ) -> Any:
        if not body.text.strip():
            raise StoreError("问题不能为空")
        if body.knowledge_scope_id and request.headers.get("X-Research-User-Action") != "?1":
            raise StoreError("需要明确用户操作", "knowledge_user_action_required", 403)
        return await svc(request).send(
            sid,
            body.text,
            idempotency_key,
            body.attachment_ids,
            body.skill_id,
            body.expected_formats,
            capability_id=body.capability_id,
            capability_version=body.capability_version,
            tool_ids=body.tool_ids,
            method_ids=body.method_ids,
            **({"desk_skill": body.desk_skill.model_dump()} if body.desk_skill else {}),
            tabbit_tabs=[item.model_dump() for item in body.tabbit_tabs],
            tabbit_live_confirmed=body.tabbit_live_confirmed,
            research_mode=body.research_mode,
            research_requirements=body.research_requirements,
            research_as_of=body.research_as_of.isoformat() if body.research_as_of else None,
            dossier_handoff_id=body.dossier_handoff_id,
            knowledge_scope_id=body.knowledge_scope_id,
            knowledge_request_digest=(
                hashlib.sha256(
                    json.dumps(body.model_dump(mode="json"), sort_keys=True).encode()
                ).hexdigest()
                if body.knowledge_scope_id
                else None
            ),
            specialist_budget=(
                body.specialist_budget.model_dump() if body.specialist_budget else None
            ),
        )

    @app.post("/api/research/sessions/{sid}/cancel")
    async def cancel(sid: str, request: Request) -> Any:
        return await svc(request).cancel(sid)

    @app.post("/api/research/sessions/{sid}/approvals/{aid}")
    async def approve(sid: str, aid: str, body: Approval, request: Request) -> Any:
        return await svc(request).approve(sid, aid, body.decision)

    @app.post("/api/research/sessions/{sid}/questions/{qid}")
    async def answer(sid: str, qid: str, body: Answers, request: Request) -> Any:
        return await svc(request).answer(sid, qid, [item.model_dump() for item in body.answers])

    @app.post("/api/research/sessions/{sid}/upgrade")
    async def upgrade(sid: str, request: Request) -> Any:
        research = svc(request)
        if research.store.session(sid).get("knowledge_single_turn"):
            raise StoreError("资料会话仅可回看", "knowledge_session_sealed", 409)
        old = await research.detail(sid)
        if research.store.session(sid).get("knowledge_single_turn"):
            raise StoreError("资料会话仅可回看", "knowledge_session_sealed", 409)
        new = await research.create("claw", old["title"])
        # Draft is carried into the composer, not submitted or forked across cwd boundaries.
        new["draft"] = "继续研究以下会话：\n" + "\n\n".join(
            f"{m['role']}: {m['text']}" for m in old["messages"]
        )
        for item in old["files"]:
            if item.get("kind") == "inputs":
                source = research.store.file_path(sid, item["id"])
                shutil.copyfile(
                    source, research.store.directory(new["id"]) / "inputs" / source.name
                )
        new["attachments"] = research.store.files(new["id"])
        research.datahub.copy_for_upgrade(sid, new["id"])
        new["datasets"] = research.datahub.summaries(new["id"])
        mappings = []
        for item in new["datasets"]:
            dataset = research.datahub.detail(new["id"], item["dataset_id"])
            mappings.append(
                {
                    key: dataset[key]
                    for key in (
                        "origin_dataset_id",
                        "dataset_id",
                        "origin_manifest_sha256",
                        "manifest_sha256",
                        "retrieved_at",
                    )
                }
                | {
                    "files": [
                        {"path": file["path"], "sha256": file["sha256"]}
                        for file in dataset["files"]
                    ]
                }
            )
        if mappings:
            new["draft"] += (
                "\n\n数据集升级映射：上方原消息保持不变；旧数据集路径不属于当前会话。"
                "仅使用下列当前会话相对路径，先读取manifest核对状态和缺失项，不必重新取数。\n"
                + json.dumps(mappings, ensure_ascii=False, indent=2)
            )
            log.info(
                "research_upgrade_dataset_mapping_added", session_id=new["id"], count=len(mappings)
            )
        return new

    @app.get("/api/research/sessions/{sid}/events")
    async def events(sid: str, request: Request) -> StreamingResponse:
        research = svc(request)
        research.store.session(sid)
        last_event_id = request.headers.get("last-event-id") or request.query_params.get(
            "last_event_id"
        )

        async def stream():
            changed = asyncio.Event()
            research.listeners.add(changed)
            previous = sse_event_buffer.latest_for_cursor(sid, last_event_id)
            from .fingpt_live import observe

            try:
                for seq, evt_name, evt_payload in sse_event_buffer.replay_since(sid, last_event_id):
                    yield f"id: {seq}\nevent: {evt_name}\ndata: {evt_payload}\n\n"
                    if evt_name == "snapshot":
                        previous = evt_payload
                async with observe(research, sid, changed) as live:
                    while not await request.is_disconnected():
                        changed.clear()
                        try:
                            detail = await research.detail(sid)
                            live.overlay(detail)
                            payload = json.dumps(detail, ensure_ascii=False)
                            if payload != previous:
                                seq = sse_event_buffer.record(sid, "snapshot", payload)
                                yield f"id: {seq}\nevent: snapshot\ndata: {payload}\n\n"
                                previous = payload
                        except StoreError as exc:
                            log.warning("research_session_stream_unavailable", code=exc.code)
                            err_payload = json.dumps({"message": str(exc)}, ensure_ascii=False)
                            seq = sse_event_buffer.record(sid, "runtime_error", err_payload)
                            yield f"id: {seq}\nevent: runtime_error\ndata: {err_payload}\n\n"
                            break
                        except RuntimeFailure as exc:
                            err_payload = json.dumps({"message": str(exc)}, ensure_ascii=False)
                            seq = sse_event_buffer.record(sid, "runtime_error", err_payload)
                            yield f"id: {seq}\nevent: runtime_error\ndata: {err_payload}\n\n"
                        try:
                            await asyncio.wait_for(
                                changed.wait(), timeout=resolve_sse_heartbeat_seconds()
                            )
                            await asyncio.sleep(0.12)
                        except TimeoutError:
                            yield SSE_HEARTBEAT_FRAME
            finally:
                research.listeners.discard(changed)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    @app.post("/api/research/sessions/{sid}/uploads")
    async def upload(sid: str, request: Request, files: list[UploadFile]) -> dict[str, Any]:
        store = svc(request).store
        if "uploads" not in store.session(sid).get("source_scope", ["datahub", "web", "uploads"]):
            log.warning("research_upload_source_excluded", session_id=sid)
            raise CapabilityError("本会话检索范围未包含上传资料", "research_source_excluded", 409)
        root = store.directory(sid) / "inputs"
        if root.is_symlink():
            raise StoreError("上传目录非法")
        if len(files) > 20:
            raise StoreError("每次最多上传 20 个文件")
        from .report_workflow_routes import upload_principal

        uploader = upload_principal(request)
        saved = set()
        for item in files:
            name = Path(item.filename or "").name
            extension = Path(name).suffix.lower()
            row = store.session(sid)
            allowed = (
                QA_ATTACHMENT_EXTENSIONS
                if row.get("execution_engine") == "alphadesk"
                else UPLOAD_EXTENSIONS
            )
            if extension not in allowed:
                raise StoreError("不支持的附件格式")
            safe_name = re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", name)[:160]
            path = root / f"{uuid4().hex[:12]}-{safe_name}"
            digest = hashlib.sha256()
            head_chunks = bytearray()
            head_limit = 4 * 1024 * 1024 if extension in {".docx", ".xlsx"} else 65536
            size = 0
            try:
                with path.open("xb") as output:
                    os.chmod(path, 0o600)
                    while chunk := await item.read(1024 * 1024):
                        size += len(chunk)
                        if size > 30 * 1024 * 1024:
                            raise StoreError("单文件超过 30 MB")
                        if len(head_chunks) < head_limit:
                            need = head_limit - len(head_chunks)
                            head_chunks.extend(chunk[:need])
                        output.write(chunk)
                        digest.update(chunk)
                if size > 0:
                    magic_check = validate_upload_magic_bytes(
                        name, bytes(head_chunks), raise_on_error=False
                    )
                    if not magic_check.ok and magic_check.reason != "unsupported_file_type":
                        log.warning(
                            "research_upload_magic_bytes_rejected",
                            session_id=sid,
                            extension=extension,
                            reason=magic_check.reason,
                        )
                        raise StoreError(
                            "上传文件内容与扩展名签名不匹配",
                            magic_check.reason or "magic_byte_mismatch",
                            422,
                        )
                if uploader and uploader == upload_principal(request):
                    relative = "inputs/" + path.name
                    fid = hashlib.sha256(relative.encode()).hexdigest()[:24]
                    row.setdefault("upload_receipts", {})[fid] = {
                        "session_id": sid,
                        "path": relative,
                        "sha256": digest.hexdigest(),
                        "principal": uploader,
                    }
                saved.add(path.name)
            except Exception:
                path.unlink(missing_ok=True)
                raise
            finally:
                await item.close()
        log.info("research_files_uploaded", session_id=sid, count=len(saved))
        return {"items": [file for file in store.files(sid) if file["name"] in saved]}

    @app.get("/api/research/sessions/{sid}/files")
    async def list_files(sid: str, request: Request) -> dict[str, Any]:
        research = svc(request)
        return {
            "items": research.store.files(sid, read_only=getattr(research, "service_only", False))
        }

    @app.get("/api/research/sessions/{sid}/files/{fid}/{action}")
    async def file(
        sid: str, fid: str, action: Literal["download", "preview"], request: Request
    ) -> StreamingResponse:
        research = svc(request)
        from .mcp_facade.read_policy import HEADER, VERSION, input_text, strict_read
        from .scenario_handoffs import trusted_context

        readonly = strict_read(request)
        read_service_only = getattr(research, "service_only", False)
        trusted_context(
            research, sid, check_capabilities=False, read_only=readonly or read_service_only
        )
        relative = research.store.session(sid).get("files", {}).get(fid, "")
        if PurePosixPath(relative).parts[:2] == ("inputs", "methods"):
            raise StoreError("内部方法原件不能作为上传文件读取", "method_source_alias_denied", 403)
        if readonly:
            input_text(relative)
        receipt = research.store.data["receipts"].get(
            f"{sid}:{research.store.session(sid).get('delivery_key', '')}", {}
        )
        if relative.startswith("outputs/") and receipt.get("research_contract"):
            if read_service_only:
                raise StoreError(
                    "历史报告的质量状态需要独立核验",
                    "research_report_quality_unavailable",
                    409,
                )
            detail = await research.detail(sid)
            if (
                detail.get("execution_engine") == "alphadesk"
                and not relative.startswith("outputs/report-versions/")
                and (detail.get("research_report_delivery") or {}).get("status") != "bound"
            ):
                raise StoreError("本轮报告尚未完成交付核验", "qa_report_unverified", 409)
            if (detail.get("research_quality") or {}).get("status") == "invalid":
                raise StoreError("报告完整性检查未通过，暂不能交付", "research_report_invalid", 409)
        from .report_workflow_routes import open_session_file

        stream, name = open_session_file(request, research, sid, fid, relative, action)
        if relative.startswith("outputs/report-versions/"):
            from .research_quality_service import archive_digest

            try:
                expected = archive_digest(research, sid, relative)
                raw = stream.read(16 * 1024 * 1024 + 1)
                if len(raw) > 16 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != expected:
                    raise StoreError(
                        "历史报告完整性检查未通过", "research_report_version_changed", 409
                    )
                stream.seek(0)
            except Exception:
                stream.close()
                raise
        media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if action == "preview" and media_type in {"text/markdown", "text/x-markdown"}:
            media_type = "text/plain"
        log.info(
            "research_file_response",
            session_id=sid,
            file_id=fid,
            action=action,
            media_type=media_type,
        )

        def chunks():
            try:
                while chunk := stream.read(65536):
                    yield chunk
            finally:
                stream.close()

        return StreamingResponse(
            chunks(),
            media_type=media_type,
            headers={
                **({HEADER: VERSION} if readonly else {}),
                "Cache-Control": "private, no-store",
                "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": f"{'attachment' if action == 'download' else 'inline'}; filename*=utf-8''{quote(name)}",
            },
        )

    @app.get("/api/research/skills")
    async def skills(request: Request) -> dict[str, Any]:
        research = svc(request)
        rows = [
            row
            for row in research.store.data["sessions"].values()
            if row["created"] and row.get("execution_engine") != "alphadesk"
        ]
        if not rows:
            return {"items": []}
        result = await research.skill_catalog(rows[-1]["id"])
        return {"items": [{"id": skill["name"], **skill} for skill in result["skills"]]}

    embeds = Path(__file__).resolve().parent / "frameworks" / "embeds"
    if embeds.exists():
        app.mount(
            "/frameworks-embed", StaticFiles(directory=embeds, html=True), name="frameworks-embed"
        )

    from . import shell_assets

    class _ProtectedUIStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope: Any) -> Any:
            if shell_assets.is_shell_dist_static_path(path):
                return JSONResponse({"error": {"code": "not_found"}}, status_code=404)
            return await super().get_response(path, scope)

    _hashed_shell_chunk_re = re.compile(
        rf"^{re.escape(shell_assets.SHELL_CHUNKS_DIR)}/[A-Za-z0-9._-]+-"
        r"(?:[A-Za-z0-9_-]{8}|[A-Za-z0-9_]{6,})\.js$"
    )

    @app.get("/static/shell-dist/{name:path}")
    async def shell_static(name: str) -> Any:
        if not shell_assets.is_allowed_shell_asset_name(name):
            return JSONResponse({"error": {"code": "not_found"}}, status_code=404)
        root = shell_assets.shell_assets_root(UI.parent)
        if root is None:
            return JSONResponse({"error": {"code": "shell_assets_unavailable"}}, status_code=503)
        target = shell_assets.verified_shell_asset_target(root, name)
        if target is None:
            candidate = root / name
            if (
                name.startswith(f"{shell_assets.SHELL_CHUNKS_DIR}/")
                and not candidate.is_symlink()
                and not candidate.exists()
            ):
                return JSONResponse({"error": {"code": "not_found"}}, status_code=404)
            return JSONResponse({"error": {"code": "shell_assets_unavailable"}}, status_code=503)
        headers = (
            {"Cache-Control": "public, max-age=31536000, immutable"}
            if _hashed_shell_chunk_re.fullmatch(name)
            else None
        )
        return FileResponse(
            target,
            media_type=shell_assets.shell_asset_media_type(name),
            headers=headers,
        )

    if UI.exists():
        app.mount("/static", _ProtectedUIStaticFiles(directory=UI), name="static")

    @app.get("/office-addin")
    @app.get("/office-addin/", include_in_schema=False)
    async def office_addin_page() -> Any:
        target = UI / "office-addin.html"
        if not target.is_file():
            return JSONResponse({"error": {"code": "office_addin_unavailable"}}, status_code=404)
        return FileResponse(target)

    _index_html_cache: dict[str, Any] = {"sig": None, "body": None}

    @app.get("/")
    async def index() -> Response:
        target = UI / "index.html"
        try:
            stat_res = target.stat()
            sig = (stat_res.st_mtime_ns, stat_res.st_size)
            if stat_res.st_size <= 256 * 1024:
                if _index_html_cache["sig"] != sig:
                    _index_html_cache["body"] = target.read_bytes()
                    _index_html_cache["sig"] = sig
                body = _index_html_cache["body"]
                if isinstance(body, bytes):
                    return Response(content=body, media_type="text/html; charset=utf-8")
        except OSError:
            pass
        return FileResponse(target)

    return app


__all__ = [
    "ROOT",
    "UI",
    "UPLOAD_EXTENSIONS",
    "_CONDITIONAL_ETAG_PATHS",
    "_SERVICE_ONLY_KNOWLEDGE_POST",
    "_SERVICE_ONLY_READ",
    "_SERVICE_ONLY_READ_PATTERN",
    "_TERMINAL_REPORTS",
    "AnswerItem",
    "Answers",
    "AppearanceUpdate",
    "Approval",
    "DeskSelection",
    "ModelConfig",
    "ModelProfileConfig",
    "NewSession",
    "Prompt",
    "Rename",
    "SessionSearch",
    "TabbitAccess",
    "TabbitConfig",
    "TabbitTabRef",
    "_SessionEventRingBuffer",
    "_preview_report_activity",
    "_service_only_route_allowed",
    "app",
    "create_app",
]

app = create_app()
