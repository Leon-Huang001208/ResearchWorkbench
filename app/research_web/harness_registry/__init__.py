"""Workbench-shared External Harness Registry for FinGPT, Settings, and Reports."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .access import (
    external_harness_access_status,
    is_external_harness_allowed,
    require_external_harness_access,
)
from .discovery import (
    EXTRA_BIN_DIRS,
    clear_model_discovery_cache,
    discover_harness_models,
    infer_external_dsh_transport,
    probe_profile,
    resolve_executable,
    resolve_secret_token,
    search_path,
    validate_external_dsh_endpoint,
    validate_http_url,
)
from .models import (
    BUILTIN_HARNESS_IDS,
    BUILTIN_HARNESSES,
    FIRST_CLASS_FINGPT_IDS,
    CustomModelEntry,
    EffectiveTransport,
    HarnessAccessDenied,
    HarnessKind,
    HarnessMode,
    HarnessPreference,
    HarnessProbeResult,
    HarnessRegistryError,
    HarnessScope,
    HarnessStatus,
    HarnessTier,
    HarnessTransport,
    PreferredTransport,
    ReasoningLevelSpec,
    ResolvedHarnessSpec,
    SaveHarnessRequest,
    UpdateHarnessRequest,
    UpdatePreferenceRequest,
    dedupe_models,
    is_fingpt_excluded,
)
from .routes import create_router, router
from .store import HarnessRegistryService, HarnessRegistryStore


def get_registry_service(service_or_root: Any) -> HarnessRegistryService:
    """Resolve or lazily construct a shared HarnessRegistryService from a service, Request, or Path."""
    if isinstance(service_or_root, HarnessRegistryService):
        return service_or_root
    if isinstance(service_or_root, (str, Path)):
        return HarnessRegistryService(Path(service_or_root))
    app = getattr(service_or_root, "app", None)
    if app is not None:
        research = getattr(getattr(app, "state", None), "research", None)
        if research is not None:
            service_or_root = research
    existing = getattr(service_or_root, "harness_registry", None)
    if isinstance(existing, HarnessRegistryService):
        return existing
    store = getattr(service_or_root, "store", None)
    store_root = getattr(store, "root", None)
    if store_root is not None:
        svc = HarnessRegistryService(Path(store_root), service=service_or_root)
        service_or_root.harness_registry = svc
        return svc
    raise HarnessRegistryError(
        "无法定位 External Harness Registry 存储目录", "registry_root_missing", 500
    )


def resolve_harness_for_fingpt(
    service_or_root: Any,
    harness_id: str | None = None,
    model: str | None = None,
    *,
    reasoning_effort: str | None = None,
    require_ready: bool = True,
) -> ResolvedHarnessSpec:
    """Resolve an authorized, FinGPT-eligible external harness spec for execution."""
    return get_registry_service(service_or_root).resolve_for_fingpt(
        harness_id=harness_id,
        model=model,
        reasoning_effort=reasoning_effort,
        require_ready=require_ready,
    )


__all__ = [
    "BUILTIN_HARNESSES",
    "BUILTIN_HARNESS_IDS",
    "EXTRA_BIN_DIRS",
    "FIRST_CLASS_FINGPT_IDS",
    "CustomModelEntry",
    "EffectiveTransport",
    "HarnessAccessDenied",
    "HarnessKind",
    "HarnessMode",
    "HarnessPreference",
    "HarnessProbeResult",
    "HarnessRegistryError",
    "HarnessRegistryService",
    "HarnessRegistryStore",
    "HarnessScope",
    "HarnessStatus",
    "HarnessTier",
    "HarnessTransport",
    "PreferredTransport",
    "ReasoningLevelSpec",
    "ResolvedHarnessSpec",
    "SaveHarnessRequest",
    "UpdateHarnessRequest",
    "UpdatePreferenceRequest",
    "clear_model_discovery_cache",
    "create_router",
    "dedupe_models",
    "discover_harness_models",
    "external_harness_access_status",
    "get_registry_service",
    "infer_external_dsh_transport",
    "is_external_harness_allowed",
    "is_fingpt_excluded",
    "probe_profile",
    "require_external_harness_access",
    "resolve_executable",
    "resolve_harness_for_fingpt",
    "resolve_secret_token",
    "router",
    "search_path",
    "validate_external_dsh_endpoint",
    "validate_http_url",
]
