"""FastAPI router for the workbench-shared External Harness Registry (`/api/research/harnesses`)."""

from __future__ import annotations

import pathlib
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request

from .models import (
    HarnessScope,
    SaveHarnessRequest,
    UpdateHarnessRequest,
    UpdatePreferenceRequest,
    is_legacy_engines_enabled,
)
from .store import HarnessRegistryService

HarnessPathId = Annotated[
    str,
    Path(min_length=1, max_length=120, description="外部 Harness ID"),
]


def _resolve_registry_service(request: Request) -> HarnessRegistryService:
    research = getattr(request.app.state, "research", None)
    existing = getattr(research, "harness_registry", None)
    if isinstance(existing, HarnessRegistryService):
        return existing
    store = getattr(research, "store", None)
    store_root = getattr(store, "root", None)
    if store_root is not None:
        svc = HarnessRegistryService(pathlib.Path(store_root), service=research)
        if research is not None:
            research.harness_registry = svc
        return svc
    manager = getattr(research, "report_workflows", None)
    catalog_root = getattr(getattr(manager, "catalog", None), "root", None)
    if catalog_root is not None:
        return HarnessRegistryService(pathlib.Path(catalog_root).parent, service=research)
    raise RuntimeError("research_store_uninitialized")


def create_router(
    *,
    prefix: str = "/api/research/harnesses",
    service_override: HarnessRegistryService | None = None,
) -> APIRouter:
    """Build a FastAPI router for `/api/research/harnesses*`.

    Every endpoint enforces the fail-closed primary/trusted-account access guard
    (HTTP 403 `external_harness_forbidden` for non-primary multi-user tenants).
    """
    router = APIRouter(tags=["harness-registry"])

    def _svc(request: Request) -> HarnessRegistryService:
        return (
            service_override if service_override is not None else _resolve_registry_service(request)
        )

    @router.get("/api/research/harnesses")
    def list_harnesses(
        request: Request,
        scope: Annotated[
            HarnessScope | None,
            Query(description="筛选范围：fingpt（默认）/ reports / all"),
        ] = None,
        fingpt_only: Annotated[
            bool | None,
            Query(description="布尔别名：true 等同于 scope=fingpt，false 等同于 scope=all"),
        ] = None,
        include_disabled: Annotated[
            bool,
            Query(description="是否包含已停用的 Harness"),
        ] = True,
    ):
        payload = _svc(request).list_harnesses(
            fingpt_only=fingpt_only,
            scope=scope,
            include_disabled=include_disabled,
            enforce_access=True,
        )
        return {**payload, "legacy_engines_enabled": is_legacy_engines_enabled()}

    @router.get("/api/research/harnesses/preference")
    def get_harness_preference(request: Request):
        return _svc(request).get_preference(enforce_access=True)

    @router.put("/api/research/harnesses/preference")
    def update_harness_preference(body: UpdatePreferenceRequest, request: Request):
        return _svc(request).update_preference(body, enforce_access=True)

    @router.get("/api/research/harnesses/{harness_id}")
    def get_harness(harness_id: HarnessPathId, request: Request):
        return _svc(request).get_harness(harness_id, enforce_access=True)

    @router.post("/api/research/harnesses", status_code=201)
    def save_harness(
        body: SaveHarnessRequest,
        request: Request,
        scope: Annotated[
            HarnessScope,
            Query(description="返回列表筛选范围：fingpt（默认）/ reports / all"),
        ] = "fingpt",
        include_disabled: Annotated[
            bool,
            Query(description="返回列表是否包含已停用的 Harness"),
        ] = True,
    ):
        return _svc(request).save_harness(
            body,
            enforce_access=True,
            scope=scope,
            include_disabled=include_disabled,
        )

    @router.put("/api/research/harnesses/{harness_id}")
    def update_harness(
        harness_id: HarnessPathId,
        body: UpdateHarnessRequest,
        request: Request,
        scope: Annotated[
            HarnessScope,
            Query(description="返回列表筛选范围：fingpt（默认）/ reports / all"),
        ] = "fingpt",
        include_disabled: Annotated[
            bool,
            Query(description="返回列表是否包含已停用的 Harness"),
        ] = True,
    ):
        return _svc(request).update_harness(
            harness_id,
            body,
            enforce_access=True,
            scope=scope,
            include_disabled=include_disabled,
        )

    @router.delete("/api/research/harnesses/{harness_id}")
    def delete_harness(
        harness_id: HarnessPathId,
        request: Request,
        scope: Annotated[
            HarnessScope,
            Query(description="返回列表筛选范围：fingpt（默认）/ reports / all"),
        ] = "fingpt",
        include_disabled: Annotated[
            bool,
            Query(description="返回列表是否包含已停用的 Harness"),
        ] = True,
    ):
        return _svc(request).delete_harness(
            harness_id,
            enforce_access=True,
            scope=scope,
            include_disabled=include_disabled,
        )

    @router.post("/api/research/harnesses/{harness_id}/probe")
    def probe_harness(harness_id: HarnessPathId, request: Request):
        return _svc(request).probe_harness(harness_id, enforce_access=True)

    return router


router = create_router()
