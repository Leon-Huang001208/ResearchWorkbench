"""FastAPI routes for WorkDisk LocalDataStore status, gaps, and bounded sync."""

from __future__ import annotations

import asyncio
import copy
import json
import time
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from core.observability import get_logger

from ..store import StoreError
from .ingestors import DATASET_REGISTRY
from .lake_reader import MetadataTTLCache, sqlite_file_fingerprint
from .models import VALID_CADENCES, VALID_CATEGORIES, LocalStoreError
from .storage import LocalDataStore
from .sync_engine import LocalSyncEngine

log = get_logger(__name__)

router = APIRouter(prefix="/api/research")

MAX_SYNC_REQUEST_BYTES = 16 * 1024

_STATUS_ROUTE_CACHE = MetadataTTLCache(default_ttl_seconds=10.0, max_entries=32)


class LocalStoreSyncRequest(BaseModel):
    """Bounded request schema for manual WorkDisk incremental sync."""

    model_config = ConfigDict(extra="forbid", strict=True)

    categories: list[str] | None = Field(default=None, max_length=4)
    datasets: list[str] | None = Field(default=None, max_length=20)
    cadences: list[str] | None = Field(default=None, max_length=6)
    source: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")
    symbols: list[str] | None = Field(default=None, max_length=50)
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    resume: bool = True
    dry_run: bool = False

    @field_validator("categories")
    @classmethod
    def check_categories(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            for item in value:
                if item not in VALID_CATEGORIES:
                    raise ValueError(f"invalid_category:{item}")
        return value

    @field_validator("datasets")
    @classmethod
    def check_datasets(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            for item in value:
                if item not in DATASET_REGISTRY:
                    raise ValueError(f"unknown_dataset:{item}")
        return value

    @field_validator("cadences")
    @classmethod
    def check_cadences(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            for item in value:
                if item not in VALID_CADENCES:
                    raise ValueError(f"invalid_cadence:{item}")
        return value

    @field_validator("symbols")
    @classmethod
    def check_symbols(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            for item in value:
                stripped = item.strip()
                if not stripped or len(stripped) > 64:
                    raise ValueError("invalid_symbol")
        return value

    @field_validator("start_date", "end_date")
    @classmethod
    def check_calendar_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def check_date_order(self) -> LocalStoreSyncRequest:
        if (
            self.start_date is not None
            and self.end_date is not None
            and date.fromisoformat(self.start_date) > date.fromisoformat(self.end_date)
        ):
            raise ValueError("start_date_after_end_date")
        return self


def _resolve_reader(request: Request) -> Any:
    service = getattr(request.app.state, "research", None)
    return getattr(service, "local_reader", None)


def _legacy_store_initialized(store: LocalDataStore) -> bool:
    try:
        return (
            not store.root.is_symlink()
            and store.manifest_path.is_file()
            and store.catalog_path.is_file()
        )
    except OSError:
        return False


def _resolve_store(request: Request) -> LocalDataStore:
    service = getattr(request.app.state, "research", None)
    local_sync = getattr(service, "local_sync", None)
    if local_sync is not None and getattr(local_sync, "engine", None) is not None:
        return local_sync.engine.store
    local_reader = getattr(service, "local_reader", None)
    if local_reader is not None and getattr(local_reader, "_store", None) is not None:
        return local_reader._store
    return LocalDataStore()


def _resolve_engine(request: Request) -> LocalSyncEngine:
    service = getattr(request.app.state, "research", None)
    local_sync = getattr(service, "local_sync", None)
    if local_sync is not None and getattr(local_sync, "engine", None) is not None:
        return local_sync.engine
    store = _resolve_store(request)
    datahub = getattr(service, "datahub", None)
    connections = getattr(datahub, "connections", None)
    data_home = getattr(getattr(service, "store", None), "root", None)
    return LocalSyncEngine(store, connections=connections, data_home=data_home)


def _compute_local_store_status_sync(store: LocalDataStore, reader: Any) -> dict[str, Any]:
    """Compute status summary with single-flight coalescing across concurrent `/status` requests."""
    if (
        not _legacy_store_initialized(store)
        and reader is not None
        and callable(getattr(reader, "unified_lake_status_summary", None))
    ):
        # `unified_lake_status_summary` already uses `(db_path, mtime_ns, size, wal)` TTL + single-flight.
        # Wrap by reader identity so mocked/custom readers without `_get_metadata_cache` also coalesce.
        db_path_fn = getattr(reader, "_lake_db_path", None)
        db_path = db_path_fn() if callable(db_path_fn) else None
        if db_path is not None and callable(getattr(reader, "_get_metadata_cache", None)):
            summary = reader.unified_lake_status_summary()
            if summary is not None:
                return summary
        else:
            fp = (
                sqlite_file_fingerprint(db_path)
                if db_path is not None
                else (str(id(reader)), 0, 0, 0, 0)
            )
            coalesced = _STATUS_ROUTE_CACHE.get_or_compute(
                ("route_unified_status", id(reader), fp),
                reader.unified_lake_status_summary,
                now_ts=time.time(),
                ttl_seconds=0.0,
            )
            if coalesced is not None:
                return coalesced

    # Legacy LocalDataStore path: coalesce concurrent requests keyed by catalog file fingerprint
    catalog_fp = sqlite_file_fingerprint(store.catalog_path)
    legacy_ttl = 5.0 if catalog_fp[1] > 0 else 0.0
    return _STATUS_ROUTE_CACHE.get_or_compute(
        ("route_legacy_status", id(store), catalog_fp),
        store.status_summary,
        now_ts=time.time(),
        ttl_seconds=legacy_ttl,
    )


@router.get("/data/local-store/status")
async def local_store_status(request: Request) -> dict[str, Any]:
    """Return sanitized WorkDisk readiness, dataset coverage, watermarks, runs, and byte usage."""
    store = _resolve_store(request)
    reader = _resolve_reader(request)
    service = getattr(request.app.state, "research", None)
    local_sync = getattr(service, "local_sync", None)
    summary = copy.deepcopy(
        await asyncio.to_thread(_compute_local_store_status_sync, store, reader)
    )
    if local_sync is not None:
        summary["scheduler"] = local_sync.activity_witness()
    elif not isinstance(summary.get("scheduler"), dict):
        summary["scheduler"] = {"active": False, "last_tick_at": None, "in_flight_tasks": 0}
    return summary


@router.get("/data/local-store/datasets/{dataset_id}/gaps")
async def local_store_dataset_gaps(
    dataset_id: str,
    request: Request,
    symbol: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=200, ge=1, le=2000),
) -> Any:
    """Return open gap records recorded for a dataset."""
    store = _resolve_store(request)
    reader = _resolve_reader(request)
    if (
        not _legacy_store_initialized(store)
        and reader is not None
        and callable(getattr(reader, "unified_lake_list_open_gaps", None))
    ):
        unified_items = await asyncio.to_thread(
            reader.unified_lake_list_open_gaps,
            dataset_id,
            symbol=symbol,
            limit=limit,
        )
        if unified_items is not None:
            return {
                "dataset_id": dataset_id,
                "symbol": symbol,
                "limit": limit,
                "count": len(unified_items),
                "items": unified_items,
            }
    if dataset_id not in DATASET_REGISTRY:
        raise StoreError("数据集不存在", "unknown_dataset", 404)
    try:
        items = await asyncio.to_thread(
            store.list_open_gaps,
            dataset_id,
            scope_key=symbol,
            limit=limit,
        )
    except LocalStoreError as exc:
        return JSONResponse(
            {"error": {"code": exc.code, "message": exc.message}},
            status_code=exc.status_code,
        )
    return {
        "dataset_id": dataset_id,
        "symbol": symbol,
        "limit": limit,
        "count": len(items),
        "items": items,
    }


@router.get("/data/local-store/datasets/{dataset_id}/preview")
async def local_store_dataset_preview(
    dataset_id: str,
    request: Request,
    limit: int = Query(default=10),
    response_format: Literal["records", "columnar"] = Query(default="records", alias="format"),
) -> Any:
    """Return a bounded read-only row preview for a `data_catalog`-whitelisted lake table."""
    clamped_limit = max(1, min(int(limit), 20))
    reader = _resolve_reader(request)
    if reader is None or not callable(getattr(reader, "unified_lake_preview_table", None)):
        return JSONResponse(
            {"error": {"code": "lake_unavailable", "message": "统一数据湖当前不可用"}},
            status_code=503,
        )

    try:
        preview = await asyncio.to_thread(
            reader.unified_lake_preview_table,
            dataset_id,
            limit=clamped_limit,
        )
    except LocalStoreError as exc:
        log.warning("local_store_preview_error", dataset_id=dataset_id, code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": exc.message}},
            status_code=exc.status_code,
        )

    if preview is not None:
        if response_format == "columnar":
            columns = list(preview.get("columns") or [])
            raw_rows = preview.get("rows") or []
            columnar_rows = [
                [row.get(col) if isinstance(row, dict) else None for col in columns]
                for row in raw_rows
            ]
            return {
                "dataset_id": preview.get("dataset_id", dataset_id),
                "columns": columns,
                "column_types": dict(preview.get("column_types") or {}),
                "rows": columnar_rows,
                "total_count": int(preview.get("total_count") or 0),
                "sampled_count": int(preview.get("sampled_count") or len(columnar_rows)),
                "parquet_synced_at": preview.get("parquet_synced_at"),
                "format": "columnar",
            }
        return preview

    get_lake_ro = getattr(reader, "_get_lake_ro", None)
    if callable(get_lake_ro) and await asyncio.to_thread(get_lake_ro) is None:
        return JSONResponse(
            {"error": {"code": "lake_unavailable", "message": "统一数据湖当前不可用"}},
            status_code=503,
        )

    return JSONResponse(
        {"error": {"code": "unknown_dataset", "message": "数据集不存在"}},
        status_code=404,
    )


@router.post("/data/local-store/sync")
async def trigger_local_store_sync(request: Request) -> Any:
    """Trigger bounded incremental sync to WorkDisk after explicit user action."""
    if request.headers.get("X-Research-User-Action") != "?1":
        raise StoreError("需要明确用户操作", "explicit_user_action_required", 403)

    content_length = request.headers.get("content-length")
    if content_length is not None:
        if not content_length.isdecimal():
            return JSONResponse(
                {"error": {"code": "invalid_content_length", "message": "请求长度非法"}},
                status_code=400,
            )
        if int(content_length) > MAX_SYNC_REQUEST_BYTES:
            return JSONResponse(
                {"error": {"code": "request_too_large", "message": "同步请求体超过 16 KiB 上限"}},
                status_code=413,
            )

    raw_body = await request.body()
    if len(raw_body) > MAX_SYNC_REQUEST_BYTES:
        return JSONResponse(
            {"error": {"code": "request_too_large", "message": "同步请求体超过 16 KiB 上限"}},
            status_code=413,
        )

    if raw_body.strip():
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return JSONResponse(
                {"error": {"code": "invalid_request", "message": "请求体必须为合法 JSON"}},
                status_code=422,
            )
        if not isinstance(payload, dict):
            return JSONResponse(
                {"error": {"code": "invalid_request", "message": "请求体必须为 JSON 对象"}},
                status_code=422,
            )
    else:
        payload = {}

    try:
        req = LocalStoreSyncRequest.model_validate(payload)
    except ValidationError:
        return JSONResponse(
            {"error": {"code": "invalid_request", "message": "同步请求参数非法"}},
            status_code=422,
        )

    service = getattr(request.app.state, "research", None)
    store = _resolve_store(request)
    reader = _resolve_reader(request)
    if (
        getattr(service, "local_sync", None) is None
        and not _legacy_store_initialized(store)
        and reader is not None
        and callable(getattr(reader, "_get_lake_ro", None))
        and await asyncio.to_thread(reader._get_lake_ro) is not None
    ):
        return JSONResponse(
            {
                "error": {
                    "code": "unified_lake_managed_externally",
                    "message": "当前主库为 WorkDisk Option-A 统一数据湖，由定时管道（08:30 / 17:15 pit_lake_schedule.py）增量维护，不再写入旧版 market-data 目录。",
                }
            },
            status_code=409,
        )

    engine = _resolve_engine(request)
    try:
        result = await engine.sync_all(
            categories=req.categories,
            datasets=req.datasets,
            cadences=req.cadences,
            source=req.source,
            symbols=req.symbols,
            start_date=req.start_date,
            end_date=req.end_date,
            resume=req.resume,
            dry_run=req.dry_run,
            mode="incremental",
        )
        return result.to_dict()
    except LocalStoreError as exc:
        log.warning("local_store_sync_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": exc.message}},
            status_code=exc.status_code,
        )
