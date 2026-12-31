"""Modular helpers extracted from ``app.research_web.main``."""

from __future__ import annotations

from .exceptions import register_exception_handlers
from .middleware import (
    _CONDITIONAL_ETAG_PATHS,
    _SERVICE_ONLY_KNOWLEDGE_POST,
    _SERVICE_ONLY_READ,
    _SERVICE_ONLY_READ_PATTERN,
    _service_only_route_allowed,
    _SessionEventRingBuffer,
    install_middlewares,
)
from .models import (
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
    SessionSearch,
    TabbitAccess,
    TabbitConfig,
    TabbitTabRef,
)
from .resident import _TERMINAL_REPORTS, _preview_report_activity, register_resident_routes
from .routers import register_routers
from .telemetry_collector import RuntimeTelemetryCollector, read_process_resource_snapshot

__all__ = [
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
    "RuntimeTelemetryCollector",
    "SessionSearch",
    "TabbitAccess",
    "TabbitConfig",
    "TabbitTabRef",
    "_SessionEventRingBuffer",
    "_preview_report_activity",
    "_service_only_route_allowed",
    "install_middlewares",
    "read_process_resource_snapshot",
    "register_exception_handlers",
    "register_resident_routes",
    "register_routers",
]
