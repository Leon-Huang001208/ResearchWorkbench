"""Web-only startup: python -m uvicorn app.research_web.main:app --port 8088."""

import asyncio
import hashlib
import json
import mimetypes
import os
import re
import shutil
import stat
import subprocess
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit
from uuid import uuid4

from fastapi import FastAPI, Header, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.observability import get_logger, setup_logging
from research_workbench_entrypoint.resident.admission import MaintenanceBusy, admission

from .ai_news_routes import router as ai_news_router
from .ai_news_service import create_ai_news_service
from .aihot_routes import router as aihot_router
from .analytics_routes import router as analytics_router
from .analytics_scores import router as analytics_scores_router
from .api_parameter_docs import install_openapi_parameter_docs
from .asset_research import router as asset_research_router
from .asset_routes import router as asset_router
from .asset_workspace import AssetWorkspaceError
from .automation.routes import router as automation_router
from .capabilities.models import CapabilityError
from .capabilities.routes import router as capabilities_router
from .claw_routes import router as claw_router
from .client import ExternalExecutionClient, ExternalHarnessRuntimeClient, RuntimeFailure
from .credential_backend import default_credential_backend
from .datahub.execution_routes import router as datahub_execution_router
from .datahub.external_sources import dev_local_request
from .datahub.governance_routes import router as datahub_governance_router
from .datahub.onboarding_routes import router as datahub_onboarding_router
from .datahub.routes import router as datahub_router
from .datahub.rsi_routes import get_or_init_rsi_service
from .datahub.rsi_routes import router as datahub_rsi_router
from .delivery_center import router as delivery_center_router
from .discovery.routes import router as discovery_router
from .documentation import DOCUMENT_NAMES
from .documentation import router as documentation_router
from .dossier_signal_routes import router as dossier_signal_router
from .dossiers.routes import router as dossiers_router
from .event_datahub_bridge import router as event_sources_router
from .event_studies.routes import router as event_studies_router
from .event_timeline.routes import router as events_router
from .fingpt_harness.export_routes import router as fingpt_harness_export_router
from .fingpt_harness.linkage_routes import router as fingpt_harness_linkage_router
from .fingpt_harness.mcp_bridge import router as local_mcp_harness_router
from .fingpt_harness.mcp_bridge import set_observed_local_origin
from .fingpt_harness.routes import router as fingpt_harness_router
from .frameworks.base import FrameworkError
from .frameworks.routes import router as frameworks_router
from .harness_registry.routes import router as harness_registry_router
from .hot_routes import private_router as hot_private_router
from .hot_routes import router as hot_router
from .hot_service import HotWebError, HotWebService
from .integrations.routes import router as integrations_router
from .knowledge_backend.routes import router as knowledge_router
from .local_integrations import LocalIntegrationError
from .local_integrations.routes import router as local_integrations_router
from .local_store import sync_engine as _local_sync_engine
from .local_store.routes import router as local_store_router
from .logic.routes import router as logic_router
from .market_routes import router as market_router
from .market_scoring.routes import router as market_scores_router
from .mcp_facade.pit_routes import router as pit_read_router
from .mcp_registry import RegistryError
from .mcp_registry.routes import router as mcp_registry_router
from .mcp_runtime.routes import router as mcp_runtime_router
from .multiuser.collaboration_policy import validate_upload_magic_bytes
from .operations import router as operations_router
from .p3_platform import PlatformV3Error
from .p3_platform.routes import router as p3_platform_router
from .pit_cockpit_routes import router as pit_cockpit_router
from .plugin_routes import router as plugin_router
from .plugins.runtime_restart import router as plugin_runtime_router
from .portfolio_decisions.routes import router as portfolio_decisions_router
from .project_task_routes import router as project_task_router
from .qa_attachments import ATTACHMENT_EXTENSIONS as QA_ATTACHMENT_EXTENSIONS
from .report_routes import router as report_router
from .report_studio import ReportStudioError
from .report_workflow_routes import router as report_workflow_router
from .report_workflows.models import WorkflowError
from .research_bot_diagnostics import diagnostic as research_bot_diagnostic
from .research_bots import research_bot_configuration
from .research_bots import router as research_bots_router
from .research_draft_routes import router as research_draft_router
from .runtime_telemetry import (
    ETAG_ENABLED_PATHS,
    REQUEST_ID_HEADER,
    SSE_HEARTBEAT_FRAME,
    RuntimeTelemetry,
    bind_request_id,
    bind_request_logger,
    compute_json_etag,
    etag_matches,
    reset_request_id,
    resolve_request_id,
    resolve_sse_heartbeat_seconds,
)
from .schemas_responses import AppearanceStateDoc
from .service import ResearchService
from .specialists.contracts import Budget as SpecialistBudget
from .specialists.routes import router as specialists_router
from .store import Store, StoreError
from .strategy_experiments import router as strategy_experiments_router
from .strategy_validation.routes import active as strategy_validation_active
from .strategy_validation.routes import router as strategy_validation_router
from .tabbit import TabbitError
from .tenant_policy import check_request as check_tenant_request
from .tenant_policy import enabled as tenant_mode_enabled
from .workbench import router as workbench_router

log = get_logger(__name__)
UI = Path(__file__).parent / "ui"
ROOT = Path(
    os.environ.get("RESEARCH_DATA_HOME", str(Path.home() / ".research-workbench" / "research-web"))
)
UPLOAD_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".md",
    ".csv",
    ".xlsx",
    ".docx",
    ".pptx",
}


class NewSession(BaseModel):
    fingpt_terminal: bool = Field(default=False, strict=True)
    fingpt_engine: Literal["dsh", "alphadesk"] | None = None
    mode: Literal["fingpt", "claw"] = "fingpt"
    research_depth: Literal["instant", "deep"] = "instant"
    research_mode: Literal["quick", "deep", "agent", "specialist"] | None = None
    source_scope: list[Literal["datahub", "web", "uploads"]] = Field(
        default=["datahub", "web", "uploads"], min_length=1, max_length=3
    )
    title: str | None = Field(default=None, min_length=1, max_length=120)
    workspace_id: Literal["research"] = "research"
    project_id: str | None = Field(default=None, pattern=r"^(default|project-[a-f0-9]{32})$")


class SessionSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str
    mode: Literal["claw", "fingpt"] | None = None


class TabbitTabRef(BaseModel):
    tab_id: int = Field(ge=0, strict=True)
    instance_id: str = Field(pattern=r"^[A-F0-9]{16}$")


class DeskSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,120}$")
    arguments: dict[str, object] = Field(default_factory=dict, max_length=12)


class Prompt(BaseModel):
    desk_skill: DeskSelection | None = None
    knowledge_scope_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    dossier_handoff_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    text: str = Field(min_length=1, max_length=100000)
    research_mode: Literal["quick", "deep", "agent", "specialist"] | None = None
    research_requirements: list[str] | None = Field(default=None, min_length=1, max_length=30)
    research_as_of: date | None = None
    specialist_budget: SpecialistBudget | None = None

    @field_validator("research_requirements")
    @classmethod
    def bounded_requirements(cls, value):
        if value is not None and any(not item.strip() or len(item) > 4000 for item in value):
            raise ValueError("研究要求须为非空且不超过4000字符")
        return value

    attachment_ids: list[str] = Field(default_factory=list, max_length=20)
    skill_id: str | None = None
    capability_id: str | None = None
    capability_version: int | None = Field(default=None, ge=1, strict=True)
    tool_ids: list[str] = Field(default_factory=list, max_length=3)
    method_ids: list[str] = Field(default_factory=list, max_length=3)
    expected_formats: list[Literal["md", "html", "docx", "xlsx", "pptx", "png", "pdf"]] | None = (
        Field(default=None, max_length=5)
    )
    tabbit_tabs: list[TabbitTabRef] = Field(default_factory=list, max_length=8)
    tabbit_live_confirmed: bool = False


class TabbitConfig(BaseModel):
    browser_enabled: bool
    web_fetch_enabled: bool
    instance_id: str | None = Field(default=None, pattern=r"^[A-F0-9]{16}$")


class TabbitAccess(BaseModel):
    decision: Literal["approve", "deny"]


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class Approval(BaseModel):
    decision: Literal["approve", "deny"]


class AnswerItem(BaseModel):
    id: str
    selected: list[str] = Field(default_factory=list, max_length=20)
    custom: str = Field(max_length=10000)


class Answers(BaseModel):
    answers: list[AnswerItem] = Field(min_length=1, max_length=20)


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["deepseek-official", "openai-compatible"] = "deepseek-official"
    model: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9._:/-]+$")
    api_key: str | None = Field(default=None, min_length=1, max_length=1024, repr=False)
    clear_api_key: bool = False
    base_url: str | None = Field(default=None, min_length=1, max_length=2048, repr=False)
    protocol: Literal["openai-completions"] | None = None
    credential_mode: Literal["api_key", "none"] = "api_key"

    @model_validator(mode="after")
    def declared_connection(self):
        """Validate one route contract; Runtime support is checked independently."""
        try:
            if self.provider == "deepseek-official":
                if self.base_url is not None or self.protocol is not None:
                    raise ValueError("official endpoint is fixed")
                if self.credential_mode != "api_key":
                    raise ValueError("official credentials are required")
                return self
            if self.base_url is None:
                raise ValueError("compatible endpoint is required")
            endpoint = urlsplit(self.base_url)
            if (
                self.base_url != self.base_url.strip()
                or any(ord(char) < 33 or 127 <= ord(char) <= 159 for char in self.base_url)
                or endpoint.scheme not in {"http", "https"}
                or not endpoint.hostname
                or endpoint.username is not None
                or endpoint.password is not None
                or "?" in self.base_url
                or "#" in self.base_url
                or endpoint.port == 0
            ):
                raise ValueError("endpoint is not an unauthenticated network address")
            local = endpoint.hostname in {"localhost", "127.0.0.1", "::1"}
            if self.credential_mode == "none" and (
                not local or self.api_key is not None or self.clear_api_key
            ):
                raise ValueError("keyless local route must not carry credentials")
            self.protocol = "openai-completions"
            return self
        except ValueError:
            log.warning("research_model_connection_request_rejected")
            raise ValueError("model connection contract is invalid") from None

    @field_validator("api_key")
    @classmethod
    def reject_masked_key(cls, value: str | None) -> str | None:
        if value is not None:
            stripped = value.strip()
            if (
                not stripped
                or set(stripped) <= {"*", "•", "●"}
                or stripped.casefold() in {"[redacted]", "<redacted>", "[hidden]", "<hidden>"}
            ):
                raise ValueError("credential placeholder is not a new key")
        return value


class ModelProfileConfig(ModelConfig):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def profile_name(cls, value):
        if not value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError("model_profile_name_invalid")
        return value.strip()


class AppearanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    themePreference: Literal["system", "light", "dark"] | None = None
    glass: Literal["frosted", "solid", "clear"] | None = None
    motion: Literal["system", "reduced"] | None = None
    density: Literal["comfortable", "compact"] | None = None
    contrast: Literal["standard", "high"] | None = None
    fontScale: Literal["default", "compact", "large"] | None = None
    railMode: Literal["standard", "compact"] | None = None
    reset: bool = False

    @model_validator(mode="after")
    def reject_explicit_null_preferences(self):
        for field_name in (
            "themePreference",
            "glass",
            "motion",
            "density",
            "contrast",
            "fontScale",
            "railMode",
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError("appearance_preference_cannot_be_null")
        return self


_CONDITIONAL_ETAG_PATHS: frozenset[str] = ETAG_ENABLED_PATHS | frozenset(
    {
        "/api/research/capabilities",
        "/api/research/data/local-store/status",
    }
)


class _SessionEventRingBuffer:
    """Bounded per-session SSE frame ring buffer supporting ``Last-Event-ID`` replay."""

    def __init__(self, *, max_events_per_session: int = 64, max_sessions: int = 256) -> None:
        self._max_events = max(1, int(max_events_per_session))
        self._max_sessions = max(1, int(max_sessions))
        self._buffers: dict[str, deque[tuple[int, str, str]]] = {}
        self._next_ids: dict[str, int] = {}

    def record(self, sid: str, event: str, payload: str) -> int:
        buf = self._buffers.get(sid)
        if buf is None:
            if len(self._buffers) >= self._max_sessions:
                oldest = next(iter(self._buffers))
                self._buffers.pop(oldest, None)
                self._next_ids.pop(oldest, None)
            buf = deque(maxlen=self._max_events)
            self._buffers[sid] = buf
            self._next_ids[sid] = 0
        elif buf and buf[-1][1] == event and buf[-1][2] == payload:
            return buf[-1][0]
        seq = self._next_ids[sid] + 1
        self._next_ids[sid] = seq
        buf.append((seq, event, payload))
        return seq

    def replay_since(self, sid: str, last_event_id: str | None) -> list[tuple[int, str, str]]:
        if not last_event_id:
            return []
        raw = str(last_event_id).strip()
        if not raw.isdigit():
            return []
        cursor = int(raw)
        buf = self._buffers.get(sid)
        if not buf:
            return []
        return [(seq, event, payload) for seq, event, payload in buf if seq > cursor]

    def latest_for_cursor(self, sid: str, last_event_id: str | None) -> str | None:
        if not last_event_id:
            return None
        raw = str(last_event_id).strip()
        if not raw.isdigit():
            return None
        cursor = int(raw)
        buf = self._buffers.get(sid)
        if not buf:
            return None
        for seq, event, payload in reversed(buf):
            if seq == cursor and event == "snapshot":
                return payload
        return None


_SERVICE_ONLY_READ = frozenset(
    {
        "runtime",
        "runtime/telemetry",
        "workspaces",
        "sessions",
        "knowledge",
        "knowledge/bases",
        "knowledge/sync",
        "capabilities",
        "tools",
        "workflows",
        "data/catalog",
        "data/reliability",
        "data/tools",
        "market",
    }
)
_SERVICE_ONLY_READ_PATTERN = re.compile(
    r"(?:documentation|capabilities|data/(?:capabilities|sources|tools))/[^/]+"
    r"|data/system/[^/]+/datasets/[^/]+/files/[^/]+"
    r"|data/system/[^/]+/[^/]+/export"
    r"|knowledge/evidence/[a-f0-9]{64}(?:/original/[a-f0-9]{64})?"
    r"|sessions/[a-f0-9-]{36}(?:/files(?:/[a-f0-9]{24}/(?:download|preview))?"
    r"|/datasets(?:/[^/]+(?:/rows|/files/[^/]+)?)?)?"
    r"|data/queries/[a-f0-9-]{36}"
)
_SERVICE_ONLY_KNOWLEDGE_POST = frozenset(
    {
        "knowledge/binding",
        "knowledge/login",
        "knowledge/scopes",
        "knowledge/search",
        "knowledge/read",
        "knowledge/freeze",
        "knowledge/sync/config",
        "knowledge/sync/scan",
    }
)


def _service_only_route_allowed(method: str, path: str) -> bool:
    # Some existing GET routes reconcile native workflows. Allow only audited reads.
    prefix = "/api/research/"
    if not path.startswith(prefix):
        return True
    route = path[len(prefix) :]
    if route.startswith("data/local-store"):
        return False
    if method in {"GET", "HEAD"}:
        return route in _SERVICE_ONLY_READ or bool(_SERVICE_ONLY_READ_PATTERN.fullmatch(route))
    return method == "POST" and (
        route in _SERVICE_ONLY_KNOWLEDGE_POST
        or route in {"data/contexts", "data/queries"}
        or bool(re.fullmatch(r"data/queries/[a-f0-9-]{36}/cancel", route))
    )


_TERMINAL_REPORTS = {
    "completed",
    "cancelled",
    "failed",
    "blocked_data",
    "delivery_incomplete",
    "quality_incomplete",
    "skipped_overlap",
    "editing",
}


def _preview_report_activity(research, reports):
    """Supplemental report-only snapshot. Never a restart or release permit."""
    result = {
        "schema": "preview-report-activity-v1",
        "runtime_tasks": None,
        "executing_runs": None,
        "persistent_waits": None,
        "state": "unknown",
    }
    try:
        manager = research.report_workflows
        runtime, studio = manager.runtime, research.report_studio
        catalog = manager.catalog
        if runtime.catalog is not catalog or type(reports) is not bool:
            raise ValueError("report_observation_unknown")
        # Even a task awaiting cleanup blocks the preview. Never infer idle
        # from an absent registry or from the persistent run status alone.
        registries = (runtime.tasks, runtime.cancellations, studio.tasks)
        if not all(isinstance(items, dict) for items in registries):
            raise ValueError("report_registry_unknown")
        locks = (runtime.lock.locked(), studio.lock.locked())
        if not all(type(locked) is bool for locked in locks):
            raise ValueError("report_lock_unknown")
        busy = any(registries) or any(locks)
        result["runtime_tasks"] = busy
        if busy:
            return {**result, "state": "busy"}

        # Observe the persisted snapshot without reloading or mutating the catalog.
        info = catalog.index.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024 * 1024:
            raise ValueError("report_catalog_unsafe")
        with catalog.index.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError("report_catalog_changed")
            raw = stream.read(info.st_size + 1)
        disk = json.loads(raw.decode("utf-8"))
        if (
            len(raw) != info.st_size
            or not os.path.samestat(info, catalog.index.lstat())
            or type(disk.get("schema_version")) is not int
            or disk["schema_version"] != 1
            or not isinstance(disk["workflows"], dict)
            or not isinstance(disk["runs"], dict)
            or disk != catalog.data
        ):
            raise ValueError("report_catalog_unknown")
        executing = waiting = False
        for key, row in disk["runs"].items():
            workflow = row["workflow_id"]
            if (
                not key
                or row["id"] != key
                or not workflow
                or disk["workflows"][workflow]["draft_manifest"]["workflow_id"] != workflow
            ):
                raise ValueError("report_identity_unknown")
            status = row["status"]
            if status in _TERMINAL_REPORTS:
                continue
            if status in {
                "queued",
                "preparing_data",
                "running",
                "blocked_approval",
                "validating",
                "needs_attention",
            }:
                executing = True
            elif (
                row.get("execution_mode") == "external_harness"
                and status in {"dispatched", "awaiting_review"}
                and row["session_id"] is None
                and (
                    row["claimed_at"] is None
                    or (
                        status == "awaiting_review"
                        and type(row["claimed_at"]) in (int, float)
                        and 0 < row["claimed_at"] < float("inf")
                    )
                )
            ):
                waiting = True
            else:
                raise ValueError("report_state_unknown")
        if reports is not (executing or waiting):
            raise ValueError("report_observation_conflict")
        result.update(
            executing_runs=executing,
            persistent_waits=waiting,
            state="busy" if executing else "waiting" if waiting else "idle",
        )
    except Exception as exc:  # noqa: BLE001 - diagnostic failures never alter resident activity
        log.warning("preview_report_activity_unknown", error_type=type(exc).__name__)
    return result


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
    sse_event_buffer = _SessionEventRingBuffer(max_events_per_session=64)

    @asynccontextmanager
    async def lifespan(app):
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
                await telemetry.stop_loop_probe()
            finally:
                try:
                    await app.state.hot.close()
                finally:
                    await active.close()

    app = FastAPI(title="Research Workbench Research Web", lifespan=lifespan)
    app.state.runtime_telemetry = telemetry
    app.state.sse_event_buffer = sse_event_buffer
    install_openapi_parameter_docs(app)

    @app.get("/api/research/release")
    async def release_identity():
        if os.environ.get("RWB_RELEASE_MANAGED") != "1":
            return {"managed": False}
        try:
            path = Path("/opt/rwb/release-identity.json")
            if path.is_symlink() or path.stat().st_size > 2048:
                raise ValueError("invalid")
            return json.loads(path.read_text())
        except (OSError, ValueError):
            log.error("release_identity_unavailable")
            return JSONResponse(
                {"error": {"code": "release_identity_unavailable"}}, status_code=503
            )

    @app.middleware("http")
    async def release_admission(request, call_next):
        service = getattr(request.app.state, "research", None)
        gate = getattr(service, "maintenance", None)
        if (
            gate is None
            or request.method in {"GET", "HEAD", "OPTIONS"}
            or request.url.path.startswith("/api/research/internal/")
        ):
            return await call_next(request)
        try:
            async with gate.admit():
                return await call_next(request)
        except RuntimeFailure as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=503)

    app.include_router(aihot_router)
    app.include_router(ai_news_router)
    app.include_router(datahub_router)
    app.include_router(datahub_execution_router)
    app.include_router(datahub_governance_router)
    app.include_router(datahub_onboarding_router)
    app.include_router(datahub_rsi_router)
    app.include_router(delivery_center_router)
    app.include_router(local_store_router)
    app.include_router(knowledge_router)
    app.include_router(dossier_signal_router)
    app.include_router(dossiers_router)
    app.include_router(events_router)
    app.include_router(event_sources_router)
    app.include_router(event_studies_router)
    app.include_router(analytics_scores_router)
    app.include_router(analytics_router)
    app.include_router(market_scores_router)
    app.include_router(asset_router)
    app.include_router(asset_research_router)
    app.include_router(market_router)
    app.include_router(pit_cockpit_router)
    app.include_router(pit_read_router)
    app.include_router(discovery_router)
    app.include_router(capabilities_router)
    app.include_router(specialists_router)
    app.include_router(plugin_router)
    app.include_router(plugin_runtime_router)
    app.include_router(documentation_router)
    app.include_router(frameworks_router)
    app.include_router(logic_router)
    app.include_router(hot_router)
    app.include_router(hot_private_router)
    app.include_router(local_integrations_router)
    app.include_router(integrations_router)
    app.include_router(mcp_registry_router)
    app.include_router(mcp_runtime_router)
    app.include_router(automation_router)
    app.include_router(research_bots_router)
    app.include_router(claw_router)
    app.include_router(project_task_router)
    app.include_router(research_draft_router)
    app.include_router(workbench_router)
    app.include_router(operations_router)
    app.include_router(p3_platform_router)
    app.include_router(portfolio_decisions_router)
    app.include_router(strategy_validation_router)
    app.include_router(strategy_experiments_router)
    app.include_router(harness_registry_router)
    app.include_router(fingpt_harness_router)
    app.include_router(fingpt_harness_export_router)
    app.include_router(fingpt_harness_linkage_router)
    if not service_only:
        app.include_router(local_mcp_harness_router)
    app.include_router(report_workflow_router)
    # Legacy report-project paths remain readable, but the versioned Workflow
    # runtime owns overlapping /report-runs paths.
    app.include_router(report_router)

    @app.middleware("http")
    async def conditional_etag(request, call_next):
        response = await call_next(request)
        if (
            request.method not in {"GET", "HEAD"}
            or request.url.path not in _CONDITIONAL_ETAG_PATHS
            or response.status_code != 200
        ):
            return response
        content_type = response.headers.get("content-type", "").lower()
        if "application/json" not in content_type:
            return response
        chunks: list[bytes] = []
        async for chunk in response.body_iterator:
            chunks.append(bytes(chunk))
        body = b"".join(chunks)
        etag = compute_json_etag(body)
        preserved_headers = {
            k: v for k, v in response.headers.items() if k.lower() not in {"content-length", "etag"}
        }
        preserved_headers["ETag"] = etag
        if etag_matches(request.headers.get("if-none-match"), etag):
            not_modified_headers = {
                k: v
                for k, v in preserved_headers.items()
                if k.lower() not in {"content-type", "content-encoding"}
            }
            return Response(status_code=304, headers=not_modified_headers)
        return Response(
            content=body,
            status_code=response.status_code,
            headers=preserved_headers,
            media_type=response.media_type,
        )

    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"]
        + ([private_host] if private_host else []),
    )
    # Static ES modules and stylesheets are served uncompressed; gzip cuts them
    # to roughly a quarter. Starlette's middleware already skips text/event-stream,
    # so the realtime SSE stream is unaffected.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def local_boundary(request, call_next):
        tenant_denial = await check_tenant_request(request)
        if tenant_denial is not None:
            return tenant_denial
        plugin_control = request.url.path.startswith("/api/research/internal/plugin-runtime/")
        if tenant_mode_enabled() and not plugin_control:
            active = request.app.state.research
            if active.plugin_runtime_frozen:
                return JSONResponse({"error": {"code": "plugin_runtime_frozen"}}, status_code=409)
        if request.url.path.startswith(
            "/api/research/internal/data/"
        ) and not request.app.state.research.datahub.authenticate(
            request.headers.get("X-Research-Data-Key")
        ):
            return JSONResponse(
                {"error": {"code": "data_auth_denied", "message": "仅可信原生插件可发起资料查询"}},
                status_code=403,
            )
        # Loopback app, no CORS. Stop drive-by requests / opaque sandbox origins.
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        remote_host = private_host and host.split(":", 1)[0].casefold() == private_host
        if remote_host and (
            host.casefold() not in {private_host, f"{private_host}:443"}
            or request.url.scheme != "https"
        ):
            log.warning("research_web_private_transport_denied")
            return JSONResponse({"error": {"code": "private_transport_denied"}}, status_code=400)
        own = private_origin if remote_host else f"{request.url.scheme}://{host}"
        if (
            not remote_host
            and request.url.hostname in {"127.0.0.1", "localhost"}
            and request.url.port
        ):
            set_observed_local_origin(f"http://127.0.0.1:{request.url.port}")
        # A user-activated top-level GET may load only the static app shell.
        # Fetch Metadata is browser-controlled; API/resource/iframe requests and
        # explicit foreign Origins never inherit this navigation exception.
        entry_navigation = (
            request.url.path == "/"
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
            and request.headers.get("sec-fetch-user") == "?1"
            and origin in {None, own}
        )
        documentation_path = request.url.path in {
            f"/api/research/documentation/{name}" for name in DOCUMENT_NAMES
        }
        # An opaque-origin index can navigate only to these public, isolated documents.
        public_document_navigation = (
            documentation_path
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
            and request.headers.get("sec-fetch-user") == "?1"
        )
        oauth_callback_navigation = (
            request.url.path == "/api/research/mcp/oauth/callback"
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
        )
        office_addin_navigation = (
            request.url.path in {"/office-addin", "/office-addin/"}
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and origin in {None, own}
        )
        if not (
            entry_navigation
            or public_document_navigation
            or oauth_callback_navigation
            or office_addin_navigation
        ) and ((origin and origin != own) or request.headers.get("sec-fetch-site") == "cross-site"):
            return JSONResponse(
                {"error": {"code": "origin_denied", "message": "跨站请求被拒绝"}}, status_code=403
            )

        async def dispatch():
            if service_only and not _service_only_route_allowed(request.method, request.url.path):
                log.warning("embedded_research_route_denied", method=request.method)
                return JSONResponse(
                    {
                        "error": {
                            "code": "embedded_research_disabled",
                            "message": "请使用外部研究宿主",
                        }
                    },
                    status_code=403,
                )
            research_write = request.method not in {"GET", "HEAD", "OPTIONS"} and any(
                request.url.path == prefix or request.url.path.startswith(prefix + "/")
                for prefix in (
                    "/api/research/events",
                    "/api/research/event-studies",
                    "/api/research/analytics",
                    "/api/research/market-scores",
                    "/api/research/research-bots",
                    "/api/research/datahub/execution",
                    "/api/research/datahub/governance",
                    "/api/research/datahub/onboarding",
                    "/api/research/datahub/rsi",
                    "/api/research/platform-v3",
                )
            )
            if research_write and request.headers.get("X-Research-User-Action") != "?1":
                log.warning("event_research_explicit_action_missing")
                return JSONResponse(
                    {
                        "error": {
                            "code": "explicit_user_action_required",
                            "message": "需要明确用户操作",
                        }
                    },
                    status_code=403,
                )
            if research_write:
                length = request.headers.get("content-length", "")
                if request.headers.get("transfer-encoding") or not length.isdecimal():
                    return JSONResponse(
                        {
                            "error": {
                                "code": "event_request_length_required",
                                "message": "请求需要明确长度",
                            }
                        },
                        status_code=411,
                    )
                if int(length) > 64 * 1024:
                    log.warning("event_research_request_budget_exceeded")
                    return JSONResponse(
                        {
                            "error": {
                                "code": "event_request_too_large",
                                "message": "事件研究请求超出上限",
                            }
                        },
                        status_code=413,
                    )
            ticket = (
                tenant_mode_enabled()
                and not plugin_control
                and request.method not in {"GET", "HEAD"}
            )
            if ticket:
                active = request.app.state.research
                if active.plugin_runtime_frozen:
                    return JSONResponse(
                        {"error": {"code": "plugin_runtime_frozen"}}, status_code=409
                    )
                active.plugin_inflight += 1
            try:
                return await call_next(request)
            finally:
                if ticket:
                    active.plugin_inflight -= 1

        # The owner may run a private dev preview alongside the local UI. Never
        # attribute a proxied, MCP or tenant request to a loopback browser.
        direct_preview = (
            os.environ.get("RWB_DEV_PREVIEW") == "1"
            and not remote_host
            and not tenant_mode_enabled()
            and request.client is not None
            and request.client.host in {"127.0.0.1", "::1"}
            and request.url.hostname in {"127.0.0.1", "localhost", "::1"}
            and request.url.scheme == "http"
            and not any(
                k in request.headers
                for k in ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto")
            )
            and (
                request.url.path
                in {
                    "/api/research/data/catalog",
                    "/api/research/data/tools/query_external_dataset/execute",
                }
                or re.fullmatch(r"/api/research/sessions/[a-f0-9-]{36}/messages", request.url.path)
                is not None
            )
        )
        request_token = dev_local_request.set(bool(direct_preview))
        try:
            # Internal plugin callbacks remain authenticated above and must not
            # deadlock startup while the updater holds the exclusive fence.
            if request.method not in {"GET", "HEAD", "OPTIONS"} and not request.url.path.startswith(
                "/api/research/internal/"
            ):
                with admission():
                    response = await dispatch()
            else:
                response = await dispatch()
        except MaintenanceBusy:
            log.info("research_web_resident_maintenance")
            return JSONResponse(
                {"error": {"code": "deployment_busy", "message": "正在安全更新，请稍后重试"}},
                status_code=503,
                headers={"Retry-After": "5"},
            )
        finally:
            dev_local_request.reset(request_token)
        if (
            entry_navigation
            and request.headers.get("sec-fetch-site") == "cross-site"
            and response.status_code == 200
        ):
            log.info("research_web_entry_navigation_allowed")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        documentation_response = documentation_path and response.status_code == 200
        # Vendored framework apps have a route-scoped same-origin iframe policy.
        embed_response = request.url.path.startswith("/frameworks-embed/")
        office_addin_response = request.url.path in {"/office-addin", "/office-addin/"}
        if embed_response:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data:; connect-src 'self'; frame-src 'self'; object-src 'none'; frame-ancestors 'self'"
            )
        elif office_addin_response:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' https://appsforoffice.microsoft.com https://ajax.aspnetcdn.com; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data:; connect-src 'self' https://appsforoffice.microsoft.com; frame-src 'self'; object-src 'none'; frame-ancestors 'self' https://*.office.com https://*.office365.com https://*.officeapps.live.com"
            )
        elif "/preview" not in request.url.path and not documentation_response:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-src 'self'; object-src 'none'; frame-ancestors 'none'"
            )
        if (
            response.status_code == 200
            and request.url.path.startswith("/static/shell-dist/chunks/")
            and "immutable" in response.headers.get("Cache-Control", "")
        ):
            return response
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def request_tracing_and_telemetry(request, call_next):
        request_id = resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        request.state.request_id = request_id
        token = bind_request_id(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        except Exception:
            bind_request_logger(log, request_id).error(
                "research_http_unhandled_error",
                method=request.method,
                path=request.url.path,
            )
            raise
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            telemetry.record_route_latency(
                request.method,
                request.url.path,
                elapsed_ms,
                status_code,
            )
            reset_request_id(token)

    def _read_private_json_dict(path: Path) -> dict:
        try:
            info = path.lstat()
            if (
                stat.S_ISLNK(info.st_mode)
                or not stat.S_ISREG(info.st_mode)
                or info.st_size > 64 * 1024
            ):
                return {}
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return {}

    @app.get("/api/research/resident")
    async def resident_status(request: Request):
        research = getattr(request.app.state, "research", None)
        data_root = getattr(getattr(research, "store", None), "root", None)
        if data_root is None and "RESEARCH_DATA_HOME" in os.environ:
            data_root = Path(os.environ["RESEARCH_DATA_HOME"]).expanduser()
        setting = os.environ.get("RESEARCH_RESIDENT_HOME")
        if not setting and data_root is not None:
            candidate = Path(data_root).parent / "resident"
            if (
                _read_private_json_dict(candidate / "service.json").get("schema_version") == 1
                or (Path(data_root).parent / "current").is_symlink()
                or os.path.lexists(candidate / "deploy-journal.json")
                or os.path.lexists(candidate / "transaction.json")
                or os.path.lexists(candidate / "admission.lock")
            ):
                setting = str(candidate)
        project_root = Path(__file__).resolve().parents[2]
        revision = os.environ.get("RESEARCH_RESIDENT_REVISION", "")
        if not re.fullmatch(r"[a-f0-9]{40}", revision):
            release_meta = _read_private_json_dict(project_root / ".rwb-release.json")
            candidate_rev = release_meta.get("revision")
            if isinstance(candidate_rev, str) and re.fullmatch(r"[a-f0-9]{40}", candidate_rev):
                revision = candidate_rev
        manifest_root = setting or data_root
        if not re.fullmatch(r"[a-f0-9]{40}", revision) and manifest_root is not None:
            home_dir = Path(manifest_root).parent
            manifest = _read_private_json_dict(home_dir / "install" / "manifest.json")
            if manifest.get("status") == "installed":
                commit = manifest.get("code_commit")
                if isinstance(commit, str) and re.fullmatch(r"[a-f0-9]{40}", commit):
                    revision = commit
        if not re.fullmatch(r"[a-f0-9]{40}", revision) and setting:
            try:
                out = (
                    await asyncio.to_thread(
                        subprocess.check_output,
                        ["/usr/bin/git", "-C", str(project_root), "rev-parse", "HEAD"],
                        text=True,
                        stderr=subprocess.DEVNULL,
                        timeout=2,
                    )
                ).strip()
                if re.fullmatch(r"[a-f0-9]{40}", out):
                    revision = out
            except (OSError, subprocess.SubprocessError):
                pass
        active = None
        activity = None
        if research is not None:
            active = False
            disk_index = None
            disk_index_error = False
            index_path = getattr(research.store, "index", None)
            if isinstance(index_path, Path):
                try:
                    info = index_path.lstat()
                except FileNotFoundError:
                    info = None
                except OSError as exc:
                    log.warning("resident_disk_index_unreadable", error_type=type(exc).__name__)
                    disk_index_error = True
                    info = None
                if info is not None:
                    if (
                        stat.S_ISLNK(info.st_mode)
                        or not stat.S_ISREG(info.st_mode)
                        or info.st_size > 64 * 1024 * 1024
                    ):
                        log.warning("resident_disk_index_unreadable", error_type="UnsafeIndexFile")
                        disk_index_error = True
                    else:
                        try:
                            loaded = json.loads(index_path.read_text(encoding="utf-8"))
                            if not isinstance(loaded, dict):
                                raise TypeError("resident_disk_index_invalid")
                            disk_index = loaded
                        except (OSError, ValueError, TypeError) as exc:
                            log.warning(
                                "resident_disk_index_unreadable", error_type=type(exc).__name__
                            )
                            disk_index_error = True

            def _history_jobs_active(history_jobs):
                return not isinstance(history_jobs, dict) or any(
                    not isinstance(row, dict)
                    or ("state" in row and "status" in row and row["state"] != row["status"])
                    or row.get("state", row.get("status"))
                    not in {"completed", "failed", "cancelled", "interrupted"}
                    for row in history_jobs.values()
                )

            def history_activity():
                if disk_index_error:
                    raise ValueError("history_activity_unknown")
                if _history_jobs_active(research.store.data.get("asset_history_jobs", {})):
                    return True
                if isinstance(disk_index, dict) and "asset_history_jobs" in disk_index:
                    return _history_jobs_active(disk_index.get("asset_history_jobs"))
                return False

            def witness_flag(value):
                if not isinstance(value, dict) or type(value.get("active")) is not bool:
                    raise ValueError("activity_witness_unknown")
                return value["active"]

            def sdk_activity():
                from .datahub.worker_activity import active_futures

                return bool(active_futures())

            def wind_api_activity():
                from .datahub.providers_wind_api import activity_witness

                return witness_flag(activity_witness())

            def report_activity():
                report_manager = getattr(research, "report_workflows", None)
                report_runtime = getattr(report_manager, "runtime", None)
                report_catalog = getattr(report_manager, "catalog", None)
                if report_runtime is None or report_catalog is None:
                    raise ValueError("report_activity_unknown")
                report_runs = report_catalog.data["runs"]
                return (
                    not isinstance(report_runs, dict)
                    or any(
                        not isinstance(row, dict) or row.get("status") not in _TERMINAL_REPORTS
                        for row in report_runs.values()
                    )
                    or bool(report_runtime.tasks)
                )

            def storage_activity():
                storage_runner = research.datahub.storage_runner
                if storage_runner is None:
                    return False
                value = storage_runner.active
                if type(value) is not bool:
                    raise ValueError("storage_activity_unknown")
                return value

            def _automation_runs_active():
                if disk_index_error:
                    raise ValueError("automation_activity_unknown")
                mem_runs = research.store.data.get("automation_runs", {})
                if not isinstance(mem_runs, dict) or any(
                    not isinstance(row, dict) or row.get("research_status") in {"queued", "running"}
                    for row in mem_runs.values()
                ):
                    return True
                if isinstance(disk_index, dict) and "automation_runs" in disk_index:
                    disk_runs = disk_index.get("automation_runs")
                    return not isinstance(disk_runs, dict) or any(
                        not isinstance(row, dict)
                        or row.get("research_status") in {"queued", "running"}
                        for row in disk_runs.values()
                    )
                return False

            observations = {}
            for name, check in (
                (
                    "research_tasks",
                    lambda: any(research.running.values())
                    or bool(
                        getattr(getattr(research, "fingpt_harness", None), "_active_turns", None)
                    ),
                ),
                ("approvals", lambda: bool(research.approvals)),
                ("questions", lambda: bool(research.questions)),
                ("source_requests", lambda: bool(research.source_requests)),
                (
                    "event_sources",
                    lambda: research.event_timeline.active or research.event_collection.active,
                ),
                ("event_studies", lambda: research.studies.active),
                ("strategy_validation", strategy_validation_active),
                ("event_inputs", lambda: research.event_inputs.active),
                ("automation_runs", _automation_runs_active),
                ("history_jobs", history_activity),
                ("sdk_aggregate", sdk_activity),
                ("wind_api", wind_api_activity),
                ("market", lambda: witness_flag(research.market.activity_witness())),
                ("reports", report_activity),
                (
                    "datahub_tasks",
                    lambda: any(not task.done() for task in research.datahub.tasks.values()),
                ),
                ("storage", storage_activity),
                ("asset_directory", lambda: research.asset_workspace.directory.active),
                (
                    "asset_tasks",
                    lambda: any(
                        not task.done() for task in research.asset_workspace.tasks.values()
                    ),
                ),
                ("directory_tasks", lambda: bool(research.datahub.directory_tasks)),
                (
                    "local_data_sync",
                    lambda: bool(
                        (
                            (local_sync := getattr(research, "local_sync", None)) is not None
                            and local_sync.active
                        )
                        or (
                            callable(getattr(_local_sync_engine, "is_local_sync_active", None))
                            and _local_sync_engine.is_local_sync_active()
                        )
                    ),
                ),
            ):
                try:
                    # Evaluate every witness, including after a known busy or
                    # unknown result. Neither may erase another subsystem's fact.
                    observed = check()
                    if type(observed) is not bool:
                        raise ValueError("activity_witness_unknown")
                    observations[name] = observed
                    active = bool(active or observed)
                except Exception as exc:  # noqa: BLE001 - unknown activity must fail closed
                    log.warning("resident_data_activity_unknown", error_type=type(exc).__name__)
                    observations[name] = None
            from .datahub.worker_activity import activity_witness

            activity = {
                "schema": "resident-activity-v1",
                "checks": observations,
                "sources": activity_witness(),
            }
            active = (
                True
                if any(value is True for value in observations.values())
                else None if any(value is None for value in observations.values()) else False
            )
            # Source observations can be newer than the aggregate above. Never
            # publish aggregate idle alongside a known running or unknown source.
            # Keep the original aggregate/mock observation and its unknown result;
            # later evidence can strengthen refusal, never erase it.
            for source in activity["sources"].values():
                if source["running"] is True:
                    active = True
                elif active is not True and (
                    source["running"] is None or source["cleanup_unconfirmed"] is not False
                ):
                    active = None
        result = {
            "enabled": bool(setting),
            "revision": revision if re.fullmatch(r"[a-f0-9]{40}", revision) else None,
            "maintenance": bool(
                setting
                and (
                    (Path(setting) / "transaction.json").exists()
                    or (Path(setting) / "transaction.json").is_symlink()
                    or (Path(setting) / "deploy-journal.json").exists()
                    or (Path(setting) / "deploy-journal.json").is_symlink()
                )
            ),
            "active": active,
        }
        if activity is not None:
            result["activity_witness"] = activity
            if (
                os.environ.get("RWB_DEV_PREVIEW") == "1"
                and os.environ.get("RWB_DEV_PREVIEW_WEB_PORT") == "18088"
            ):
                result["report_activity_witness"] = _preview_report_activity(
                    research, observations["reports"]
                )
        return result

    @app.exception_handler(RuntimeFailure)
    async def runtime_error(request, exc):
        return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=503)

    @app.exception_handler(StoreError)
    async def store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(HotWebError)
    async def hot_error(request, exc):
        log.warning("hot_web_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(FrameworkError)
    async def framework_error(request, exc):
        log.warning("framework_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(AssetWorkspaceError)
    async def asset_workspace_error(request, exc):
        return JSONResponse(
            {"error": {"code": "asset_workspace_error", "message": str(exc)}},
            status_code=exc.status,
        )

    @app.exception_handler(ReportStudioError)
    async def report_studio_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(WorkflowError)
    async def report_workflow_error(request, exc):
        log.warning("report_workflow_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(CapabilityError)
    async def capability_error(request, exc):
        log.warning("capability_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(TabbitError)
    async def tabbit_error(request, exc):
        log.warning("tabbit_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(LocalIntegrationError)
    async def local_integration_error(request, exc):
        log.warning("local_integration_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(RegistryError)
    async def mcp_registry_error(request, exc):
        log.warning("mcp_registry_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(PlatformV3Error)
    async def platform_v3_error(request, exc):
        log.warning("platform_v3_request_rejected", code=exc.code)
        payload = {"code": exc.code, "message": str(exc)}
        if exc.details:
            payload["details"] = exc.details
        return JSONResponse({"error": payload}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Pydantic's default error includes rejected input, potentially an API key.
        return JSONResponse(
            {"error": {"code": "invalid_request", "message": "请求字段格式不正确"}}, status_code=422
        )

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        bind_request_logger(log, getattr(request.state, "request_id", None)).error(
            "research_api_failed", path=request.url.path, error_type=type(exc).__name__
        )
        return JSONResponse(
            {"error": {"code": "internal_error", "message": "请求处理失败，请查看本地日志"}},
            status_code=500,
        )

    def svc(request):
        return request.app.state.research

    @app.get("/api/research/runtime")
    async def runtime(request: Request):
        research = svc(request)
        return {
            **await research.runtime(),
            "web_access": access,
            "research_bot": research_bot_diagnostic(research_bot_configuration(research)),
        }

    @app.get("/api/research/runtime/telemetry")
    async def runtime_telemetry_endpoint(request: Request):
        """Read-only runtime telemetry (route latencies, RSS, loop lag, deprecations, LLM FinOps; zero secrets)."""
        active_telemetry: RuntimeTelemetry = request.app.state.runtime_telemetry
        return active_telemetry.snapshot()

    @app.post("/api/research/runtime/refresh")
    async def refresh_runtime_diagnostics(request: Request):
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
    async def get_appearance(request: Request):
        return svc(request).store.appearance_preferences()

    @app.put(
        "/api/research/appearance",
        responses={200: {"model": AppearanceStateDoc}},
    )
    async def put_appearance(body: AppearanceUpdate, request: Request):
        updates = body.model_dump(exclude={"reset"}, exclude_none=True)
        result = svc(request).store.update_appearance_preferences(updates, reset=body.reset)
        log.info(
            "appearance_preferences_updated",
            keys=sorted(updates.keys()),
            reset=body.reset,
        )
        return result

    @app.get("/api/research/models")
    async def models(request: Request):
        service = svc(request)
        if getattr(service.client, "is_external_harness_runtime", False) or not getattr(
            service.client, "supports_embedded_execution", False
        ):
            return {
                "groups": [],
                "failures": [],
                "execution_engine": "external_harness",
            }
        result = await service.client.rpc("llm.models", {})
        return {
            "groups": [{**group, "provider": group["id"]} for group in result["groups"]],
            "failures": result["failures"],
        }

    @app.put("/api/research/runtime/model")
    async def configure_model(body: ModelConfig, request: Request):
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
    async def model_profiles(request: Request):
        return await svc(request).list_model_profiles()

    @app.post("/api/research/model-profiles")
    async def add_model_profile(body: ModelProfileConfig, request: Request):
        return await svc(request).save_model_profile(body)

    @app.put("/api/research/model-profiles/{identity}")
    async def update_model_profile(identity: str, body: ModelProfileConfig, request: Request):
        return await svc(request).save_model_profile(body, identity)

    @app.post("/api/research/model-profiles/{identity}/activate")
    async def activate_model_profile(identity: str, request: Request):
        return await svc(request).activate_model_profile(identity)

    @app.delete("/api/research/model-profiles/{identity}")
    async def archive_model_profile(identity: str, request: Request):
        return await svc(request).archive_model_profile(identity)

    @app.post("/api/research/runtime/model/test")
    async def test_model(request: Request):
        return await svc(request).test_model()

    @app.get("/api/research/runtime/tabbit")
    async def tabbit_status(request: Request):
        return await svc(request).tabbit.status()

    @app.put("/api/research/runtime/tabbit")
    async def configure_tabbit(body: TabbitConfig, request: Request):
        service = svc(request)
        await service.ensure_owned()
        status = await service.tabbit.status()
        if body.browser_enabled and status["online_instances"] > 1 and body.instance_id is None:
            raise TabbitError(
                "多个 Tabbit 实例在线时必须选择实例",
                "tabbit_instance_selection_required",
                409,
            )
        return service.tabbit.configure(**body.model_dump())

    @app.get("/api/research/workspaces")
    async def workspaces():
        return {"items": [{"id": "research", "name": "我的研究"}]}

    @app.get("/api/research/sessions")
    async def sessions(request: Request, view: Literal["active", "deleted", "all"] = "active"):
        service = svc(request)
        return {"items": await service.list_sessions(view)}

    @app.post("/api/research/sessions", status_code=201)
    async def create_session(body: NewSession, request: Request):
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
    async def search_sessions(body: SessionSearch, request: Request):
        return await svc(request).search_sessions(body.query, mode=body.mode)

    @app.get("/api/research/sessions/{sid}")
    async def session(sid: str, request: Request):
        return await svc(request).detail(sid)

    @app.post("/api/research/sessions/{sid}/tabbit-access")
    async def tabbit_access(sid: str, body: TabbitAccess, request: Request):
        await svc(request).ensure_owned()
        return await svc(request).tabbit.access(sid, body.decision)

    @app.get("/api/research/sessions/{sid}/tabbit-tabs")
    async def tabbit_tabs(
        sid: str,
        request: Request,
        q: str = Query(default="", max_length=200),
        limit: int = Query(default=50, ge=1, le=50),
    ):
        return await svc(request).tabbit.tabs(sid, query=q, limit=limit)

    @app.patch("/api/research/sessions/{sid}")
    async def rename(sid: str, body: Rename, request: Request):
        service = svc(request)
        await service.ensure_owned()
        row = service.store.session(sid)
        if (
            row.get("execution_engine") not in {"alphadesk", "external_harness"}
            and row.get("session_family") != "external_harness"
        ):
            await service.client.rpc("session.rename", {"sessionId": sid, "title": body.title})
        row["title"] = body.title
        service.store.save()
        return service.summary(row)

    @app.delete("/api/research/sessions/{sid}")
    async def delete_session(sid: str, request: Request):
        return await svc(request).soft_delete_session(sid)

    @app.post("/api/research/sessions/{sid}/restore")
    async def restore_session(sid: str, request: Request):
        return await svc(request).restore_session(sid)

    @app.delete("/api/research/sessions/{sid}/permanent")
    async def permanently_delete_session(sid: str, request: Request):
        return await svc(request).permanent_delete_session(sid)

    @app.post("/api/research/sessions/{sid}/messages", status_code=202)
    async def send(
        sid: str,
        body: Prompt,
        request: Request,
        idempotency_key: str = Header(min_length=8, max_length=128),
    ):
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
    async def cancel(sid: str, request: Request):
        return await svc(request).cancel(sid)

    @app.post("/api/research/sessions/{sid}/approvals/{aid}")
    async def approve(sid: str, aid: str, body: Approval, request: Request):
        return await svc(request).approve(sid, aid, body.decision)

    @app.post("/api/research/sessions/{sid}/questions/{qid}")
    async def answer(sid: str, qid: str, body: Answers, request: Request):
        return await svc(request).answer(sid, qid, [item.model_dump() for item in body.answers])

    @app.post("/api/research/sessions/{sid}/upgrade")
    async def upgrade(sid: str, request: Request):
        service = svc(request)
        if service.store.session(sid).get("knowledge_single_turn"):
            raise StoreError("资料会话仅可回看", "knowledge_session_sealed", 409)
        old = await service.detail(sid)
        if service.store.session(sid).get("knowledge_single_turn"):
            raise StoreError("资料会话仅可回看", "knowledge_session_sealed", 409)
        new = await service.create("claw", old["title"])
        # Draft is carried into the composer, not submitted or forked across cwd boundaries.
        new["draft"] = "继续研究以下会话：\n" + "\n\n".join(
            f"{m['role']}: {m['text']}" for m in old["messages"]
        )
        for item in old["files"]:
            if item.get("kind") == "inputs":
                source = service.store.file_path(sid, item["id"])
                shutil.copyfile(source, service.store.directory(new["id"]) / "inputs" / source.name)
        new["attachments"] = service.store.files(new["id"])
        service.datahub.copy_for_upgrade(sid, new["id"])
        new["datasets"] = service.datahub.summaries(new["id"])
        mappings = []
        for item in new["datasets"]:
            dataset = service.datahub.detail(new["id"], item["dataset_id"])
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
    async def events(sid: str, request: Request):
        service = svc(request)
        service.store.session(sid)
        last_event_id = request.headers.get("last-event-id") or request.query_params.get(
            "last_event_id"
        )

        async def stream():
            changed = asyncio.Event()
            service.listeners.add(changed)
            previous = sse_event_buffer.latest_for_cursor(sid, last_event_id)
            from .fingpt_live import observe

            try:
                for seq, evt_name, evt_payload in sse_event_buffer.replay_since(sid, last_event_id):
                    yield f"id: {seq}\nevent: {evt_name}\ndata: {evt_payload}\n\n"
                    if evt_name == "snapshot":
                        previous = evt_payload
                async with observe(service, sid, changed) as live:
                    while not await request.is_disconnected():
                        changed.clear()
                        try:
                            detail = await service.detail(sid)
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
                service.listeners.discard(changed)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    @app.post("/api/research/sessions/{sid}/uploads")
    async def upload(sid: str, request: Request, files: list[UploadFile]):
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
        for upload in files:
            name = Path(upload.filename or "").name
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
                    while chunk := await upload.read(1024 * 1024):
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
                await upload.close()
        log.info("research_files_uploaded", session_id=sid, count=len(saved))
        return {"items": [file for file in store.files(sid) if file["name"] in saved]}

    @app.get("/api/research/sessions/{sid}/files")
    async def list_files(sid: str, request: Request):
        service = svc(request)
        return {
            "items": service.store.files(sid, read_only=getattr(service, "service_only", False))
        }

    @app.get("/api/research/sessions/{sid}/files/{fid}/{action}")
    async def file(sid: str, fid: str, action: Literal["download", "preview"], request: Request):
        service = svc(request)
        from .mcp_facade.read_policy import HEADER, VERSION, input_text, strict_read
        from .scenario_handoffs import trusted_context

        readonly = strict_read(request)
        service_only = getattr(service, "service_only", False)
        trusted_context(service, sid, check_capabilities=False, read_only=readonly or service_only)
        relative = service.store.session(sid).get("files", {}).get(fid, "")
        from pathlib import PurePosixPath

        if PurePosixPath(relative).parts[:2] == ("inputs", "methods"):
            raise StoreError("内部方法原件不能作为上传文件读取", "method_source_alias_denied", 403)
        if readonly:
            input_text(relative)
        receipt = service.store.data["receipts"].get(
            f"{sid}:{service.store.session(sid).get('delivery_key', '')}", {}
        )
        if relative.startswith("outputs/") and receipt.get("research_contract"):
            if service_only:
                raise StoreError(
                    "历史报告的质量状态需要独立核验",
                    "research_report_quality_unavailable",
                    409,
                )
            detail = await service.detail(sid)
            if (
                detail.get("execution_engine") == "alphadesk"
                and not relative.startswith("outputs/report-versions/")
                and (detail.get("research_report_delivery") or {}).get("status") != "bound"
            ):
                raise StoreError("本轮报告尚未完成交付核验", "qa_report_unverified", 409)
            if (detail.get("research_quality") or {}).get("status") == "invalid":
                raise StoreError("报告完整性检查未通过，暂不能交付", "research_report_invalid", 409)
        from .report_workflow_routes import open_session_file

        stream, name = open_session_file(request, service, sid, fid, relative, action)
        if relative.startswith("outputs/report-versions/"):
            from .research_quality_service import archive_digest

            try:
                expected = archive_digest(service, sid, relative)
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
    async def skills(request: Request):
        service = svc(request)
        rows = [
            row
            for row in service.store.data["sessions"].values()
            if row["created"] and row.get("execution_engine") != "alphadesk"
        ]
        if not rows:
            return {"items": []}
        result = await service.skill_catalog(rows[-1]["id"])
        return {"items": [{"id": skill["name"], **skill} for skill in result["skills"]]}

    EMBEDS = Path(__file__).resolve().parent / "frameworks" / "embeds"
    if EMBEDS.exists():
        app.mount(
            "/frameworks-embed", StaticFiles(directory=EMBEDS, html=True), name="frameworks-embed"
        )

    from . import shell_assets

    class _ProtectedUIStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope):
            if shell_assets.is_shell_dist_static_path(path):
                return JSONResponse({"error": {"code": "not_found"}}, status_code=404)
            return await super().get_response(path, scope)

    _hashed_shell_chunk_re = re.compile(
        rf"^{re.escape(shell_assets.SHELL_CHUNKS_DIR)}/[A-Za-z0-9._-]+-"
        r"(?:[A-Za-z0-9_-]{8}|[A-Za-z0-9_]{6,})\.js$"
    )

    @app.get("/static/shell-dist/{name:path}")
    async def shell_static(name: str):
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
    async def office_addin_page():
        target = UI / "office-addin.html"
        if not target.is_file():
            return JSONResponse({"error": {"code": "office_addin_unavailable"}}, status_code=404)
        return FileResponse(target)

    @app.get("/")
    async def index():
        return FileResponse(UI / "index.html")

    return app


app = create_app()
