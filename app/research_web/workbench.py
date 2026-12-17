"""Research desk queries, immutable page handoffs and actual artifact indexes."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from .datahub.contracts import BusinessQuery
from .datahub.snapshots import SYSTEM_SCOPES
from .datahub.task_contracts import TASKS
from .datahub.task_contracts import business_query as build_business_query
from .schemas_responses import DeskQueryList, DeskQueryRecord, ErrorEnvelope
from .store import StoreError

log = get_logger(__name__)
router = APIRouter(prefix="/api/research")

Section = Literal["market", "assets", "indexes", "funds", "industry", "documents", "reports"]
MAX_CONTEXT_BYTES = 64 * 1024


class DeskQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    section: Section
    query: BusinessQuery


class DeskToolQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    section: Section
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    refresh: bool = False


class SystemToolQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: str = Field(min_length=1, max_length=64)
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    refresh: bool = False
    section: Section | None = None


class DataContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    grant_id: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    create: bool = True


class Handoff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_session_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    target_mode: Literal["fingpt", "claw"]
    section: Section
    dataset_ids: list[str] = Field(default_factory=list, max_length=20)
    context: dict[str, Any] = Field(default_factory=dict)
    scenario_id: str | None = Field(default=None, max_length=80)
    scenario_inputs: dict[str, Any] = Field(default_factory=dict)
    observation_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    comparison_observation_ids: list[str] = Field(default_factory=list, max_length=4)
    workspace_material: dict[str, Any] | None = None
    source_scope: list[Literal["datahub", "web", "uploads"]] | None = Field(
        default=None, min_length=1, max_length=3
    )


class SelectedSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    id: str = Field(pattern=r"^web:[a-f0-9]{24}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class SourceSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    handoff: Handoff
    sources: list[SelectedSource] = Field(min_length=1, max_length=20)


class FreezeSourceSelection(SourceSelection):
    preview_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.get("/source-selections/sessions/{session_id}")
async def source_selection_list(session_id: str, request: Request):
    from .scenario_source_selection import list_sources

    service = request.app.state.research
    await service.ensure_owned()
    async with service.lock:
        return list_sources(service, session_id)


@router.post("/source-selections/preview")
async def source_selection_preview(body: SourceSelection, request: Request):
    from .scenario_source_selection import preview

    service = request.app.state.research
    await service.ensure_owned()
    async with service.lock:
        return preview(service, body)[0]


@router.post("/source-selections/freeze")
async def source_selection_freeze(
    body: FreezeSourceSelection,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    from .scenario_source_selection import _SourceSelectionPreflightFailure, freeze

    service = request.app.state.research
    await service.ensure_owned()
    digest = _key(idempotency_key)
    async with service.workbench_lock, service.lock:
        try:
            prepared = freeze(service, body, idempotency_key)
        except _SourceSelectionPreflightFailure as exc:
            return _not_created_response(service, digest, exc)
    return await create_handoff(prepared, request, idempotency_key)


@router.get("/scenarios")
async def scenarios(request: Request):
    from .scenario_handoffs import catalog

    return catalog(request.app.state.research)


@router.post("/scenarios/{scenario_id}/prepare")
async def prepare_scenario(scenario_id: str, body: Handoff, request: Request):
    from .scenario_handoffs import prepare_context

    if body.scenario_id != scenario_id:
        raise StoreError("场景身份不一致", "scenario_inputs_invalid", 422)
    service = request.app.state.research
    await service.ensure_owned()
    async with service.lock:
        body = prepare_owned_question_preset(service, body)
        return prepare_context(service, body)


def prepare_owned_question_preset(service, body, *, authorized_refs=None):
    """Closed owned-only preparation, before a new question/contract is frozen."""
    from .scenario_handoffs import prepare_context, selection
    from .scenarios.native_argument_adapters import (
        QUESTION_METHODS,
        ArgumentAdapterError,
        adapt_research_question,
    )

    values = body.scenario_inputs
    fields = {"question_preset", "preset_query"}
    if not fields.intersection(values):
        return body
    preset, query = values.get("question_preset"), values.get("preset_query")
    if (
        not isinstance(preset, str)
        or preset not in QUESTION_METHODS
        or QUESTION_METHODS[preset] != body.scenario_id
        or not fields <= set(values)
    ):
        raise StoreError("问题预置与当前自有方法不匹配", "owned_question_preset_invalid", 422)
    if values.get("question") not in ("", query):
        raise StoreError(
            "已有研究问题与问题预置冲突，请明确选择", "owned_question_preset_conflict", 422
        )
    cleaned = {key: value for key, value in values.items() if key not in fields}
    cleaned["question"] = query
    proposed = body.model_copy(update={"scenario_inputs": cleaned})
    chosen = selection(service, body.scenario_id, cleaned)
    if any(not item.get("available") for item in chosen["capabilities"]):
        raise StoreError("当前方法版本不可用", "missing_selection", 409)
    refs = authorized_refs
    if refs is None:
        refs = prepare_context(service, proposed)["references"]
    material_ids = [item["source_session_id"] + ":" + item["reference"]["id"] for item in refs]
    capability = service.capabilities.selection(QUESTION_METHODS[preset])
    try:
        adapted = adapt_research_question(
            preset,
            {"query": query},
            {
                "subject": chosen["inputs"]["subject"],
                "as_of": chosen["inputs"]["as_of"],
                "material_ids": material_ids,
                "capability": capability,
            },
        )
    except ArgumentAdapterError as exc:
        raise StoreError("问题预置缺少当前已核选择", "missing_selection", 409) from exc
    cleaned["question"] = adapted["question"]
    log.info(
        "research_owned_question_preset_prepared",
        preset=preset,
        capability_id=adapted["capability_id"],
    )
    return body.model_copy(update={"scenario_inputs": cleaned})


@router.get("/handoff-requests/{request_key}")
async def handoff_request(request_key: str, request: Request):
    """Read original receipt only; unknown native creation is never retried."""
    service = request.app.state.research
    store = service.store
    identifier = store.data["handoff_keys"].get(_key(request_key))
    if not identifier:
        raise StoreError("交接请求尚无回执", "handoff_not_found", 404)
    return _public_handoff(service, store.data["handoffs"][identifier])


def _public_handoff(service, record):
    # Unknown creation is a status-only receipt, never a second read path for
    # frozen source text. The original intent remains untouched for recovery.
    safe = {key: record[key] for key in ("id", "state", "mode", "session_id") if key in record}
    if record.get("state") != "prepared":
        return safe
    from .scenario_handoffs import trusted_context

    try:
        trusted_context(service, record["session_id"], check_capabilities=False)
    except StoreError as exc:
        log.warning("research_handoff_projection_denied", code=exc.code)
        return {
            **safe,
            "state": "context_unavailable",
            "creation_state": record["state"],
            "code": exc.code,
        }
    result = {
        key: value for key, value in record.items() if key not in {"request_sha256", "copied"}
    }
    context = record.get("scenario_context", {})
    if context and context.get("pack_seal"):
        from .scenario_handoffs import fingerprint

        seal = context["pack_seal"]
        result["pack_execution"] = {
            "capability_id": seal["capability_id"],
            "version": seal["version"],
            "context_sha256": fingerprint(context),
            "input_manifest_sha256": seal["manifest_sha256"],
        }
    if context and context.get("scenario", {}).get("scenario_id") in {
        "owned-company-evidence",
        "owned-news-evidence",
        "owned-research-prep",
    }:
        from .scenario_handoffs import fingerprint

        selected = context["scenario"]["capabilities"][0]
        result["method_execution"] = {
            "capability_id": selected["id"],
            "version": selected["version"],
            "context_sha256": fingerprint(context),
        }
    return result


def _copy_evidence(service, target, references):
    from .datahub.security import directory, sync_directory, write_new
    from .scenario_handoffs import resolve_reference

    datasets, files = [], []
    for reference in references:
        metadata, _manifest, raw = resolve_reference(
            service,
            reference["source_session_id"],
            reference["reference"],
            expected=reference,
            target_sid=target,
        )
        if reference["reference"]["type"] == "dataset":
            datasets.extend(
                service.datahub.copy_selected(
                    reference["source_session_id"], target, [reference["reference"]["id"]]
                )
            )
        else:
            extension = (
                ".json"
                if reference["reference"]["type"] == "file"
                and reference["reference"]["id"].endswith(".json")
                else ".txt"
            )
            name = uuid4().hex + extension
            with directory(
                service.store.root, ("sessions", target, "inputs", "page-evidence"), create=True
            ) as fd:
                write_new(fd, name, raw)
                sync_directory(fd)
            files.append(
                {
                    "path": "inputs/page-evidence/" + name,
                    "sha256": metadata["sha256"],
                    "source_session_id": reference["source_session_id"],
                    "reference": reference["reference"],
                }
            )
    return datasets, files


def _key(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", value):
        raise StoreError("Idempotency-Key 格式非法")
    return hashlib.sha256(value.encode()).hexdigest()


def _not_created_response(service, digest, exc):
    """Caller holds the original creation lock; any persisted intent bars this proof."""
    if digest in service.store.data["handoff_keys"] or not 400 <= exc.status < 500:
        raise exc
    log.warning("research_handoff_not_created", code=exc.code)
    return JSONResponse(
        {"error": {"code": exc.code, "message": str(exc), "handoff_outcome": "not_created"}},
        status_code=exc.status,
    )


def _public_query(record: dict) -> dict:
    allowed = {
        "id",
        "status",
        "section",
        "session_id",
        "capability",
        "source",
        "created_at",
        "completed_at",
        "duration_ms",
        "failure_code",
        "dataset",
    }
    return {name: value for name, value in record.items() if name in allowed}


def _validate_context(value: dict[str, Any]) -> None:
    try:
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    except (TypeError, ValueError) as exc:
        raise StoreError("页面上下文必须是可序列化的 JSON") from exc
    if len(raw) > MAX_CONTEXT_BYTES:
        raise StoreError("页面上下文超过 64 KiB，请缩小筛选条件或摘要")


_SAFE_FAILURE_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def _extract_audit_failure_code(result: dict[str, Any]) -> str:
    """Return a sanitized snake_case failure_code for failed DataHub query audits."""
    meta = result.get("provider_metadata")
    if isinstance(meta, dict):
        attempts = meta.get("execution_attempts")
        if isinstance(attempts, list):
            for attempt in reversed(attempts):
                if isinstance(attempt, dict):
                    code = attempt.get("failure_code")
                    if isinstance(code, str) and _SAFE_FAILURE_CODE_RE.fullmatch(code):
                        return code
    limitations = result.get("limitations")
    if isinstance(limitations, list):
        for item in limitations:
            if isinstance(item, str) and _SAFE_FAILURE_CODE_RE.fullmatch(item):
                return item
    return "provider_error"


def _requested_source(body: Any) -> str | None:
    if isinstance(body, (DeskToolQuery, SystemToolQuery)):
        raw = body.arguments.get("source") if isinstance(body.arguments, dict) else None
    else:
        query = getattr(body, "query", None)
        raw = getattr(query, "source", None)
    if isinstance(raw, str) and raw.strip() and raw.strip() != "auto":
        cleaned = raw.strip()
        if _SAFE_FAILURE_CODE_RE.fullmatch(cleaned):
            return cleaned
    return None


async def _run_query(
    service,
    query_id: str,
    body: DeskQuery | DeskToolQuery | SystemToolQuery,
) -> None:
    record = service.store.data["data_queries"][query_id]
    started = time.monotonic()
    capability = record["capability"]
    try:
        if isinstance(body, SystemToolQuery):
            result = await service.datahub.query_system(
                body.scope,
                body.tool_name,
                body.arguments,
                refresh=body.refresh,
                call_id=query_id,
            )
        elif isinstance(body, DeskToolQuery):
            overrides = {"refresh": True} if body.refresh else None
            result = await service.datahub.execute_tool(
                record["session_id"],
                query_id,
                body.tool_name,
                body.arguments,
                overrides=overrides,
            )
        else:
            result = await service.datahub.query(record["session_id"], query_id, body.query)
        dataset = {
            key: result.get(key)
            for key in (
                "dataset_id",
                "name",
                "capability",
                "source",
                "provider",
                "status",
                "row_count",
                "as_of",
                "retrieved_at",
                "actual_range",
                "missing",
                "limitations",
                "files",
            )
        }
        record.update(
            status="completed",
            dataset=dataset,
            completed_at=time.time(),
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        outcome = result.get("status", "unknown")
        audit_source = result.get("provider") or result.get("source")
        if outcome == "failed" and (not audit_source or audit_source == "auto"):
            audit_source = _requested_source(body) or audit_source
        audit_extra: dict[str, Any] = {}
        if outcome == "failed":
            audit_extra["failure_code"] = _extract_audit_failure_code(result)
        service.store.audit(
            "datahub",
            outcome,
            session_id=record["session_id"],
            source=audit_source,
            capability=capability,
            duration_ms=record["duration_ms"],
            rows=result.get("row_count", 0),
            **audit_extra,
        )
        log.info("research_desk_query_completed", capability=capability)
    except asyncio.CancelledError:
        record.update(status="cancelled", completed_at=time.time(), failure_code="cancelled")
        service.store.save()
        raise
    except (StoreError, ValueError, TypeError, KeyError) as exc:
        err_code = "query_failed"
        if (
            isinstance(exc, StoreError)
            and isinstance(exc.code, str)
            and _SAFE_FAILURE_CODE_RE.fullmatch(exc.code)
        ):
            err_code = exc.code
        record.update(
            status="failed",
            completed_at=time.time(),
            duration_ms=round((time.monotonic() - started) * 1000),
            failure_code="query_failed",
        )
        req_source = _requested_source(body)
        audit_kwargs: dict[str, Any] = {
            "session_id": record["session_id"],
            "capability": capability,
            "duration_ms": record["duration_ms"],
            "failure_code": err_code,
        }
        if req_source:
            audit_kwargs["source"] = req_source
        service.store.audit("datahub", "failed", **audit_kwargs)
        log.warning("research_desk_query_failed", error_type=type(exc).__name__)
    finally:
        service.store.save()
        service.notify()


@router.post("/data/contexts")
async def data_context(body: DataContext, request: Request):
    """An account-local public-data workspace; never create a DSH session."""
    service = request.app.state.research
    async with service.workbench_lock:
        for row in service.store.data["sessions"].values():
            if row.get("mcp_data_grant_id") == body.grant_id:
                return {"session_id": row["id"], "grant_id": body.grant_id}
        if not body.create:
            raise StoreError("数据上下文不存在", "data_context_not_found", 404)
        row = service.store.create("fingpt", "WeKnora · DataHub")
        row.update(mcp_data_grant_id=body.grant_id, source_scope=["datahub"])
        service.store.save()
        log.info("mcp_data_context_created", session_id=row["id"])
        return JSONResponse({"session_id": row["id"], "grant_id": body.grant_id}, status_code=201)


@router.post(
    "/data/queries",
    status_code=202,
    responses={
        202: {"model": DeskQueryRecord, "description": "已受理；数据未就绪"},
        404: {"model": ErrorEnvelope, "description": "引用的查询会话已不可用；未受理"},
        409: {"model": ErrorEnvelope, "description": "幂等键与参数冲突"},
        422: {"model": ErrorEnvelope, "description": "请求体校验失败"},
    },
)
async def start_query(
    body: DeskQuery | DeskToolQuery | SystemToolQuery,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    service = request.app.state.research
    digest = _key(idempotency_key)
    fingerprint = hashlib.sha256(
        json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if isinstance(body, (DeskToolQuery, SystemToolQuery)):
        if body.tool_name not in TASKS:
            raise StoreError("业务工具不存在", "unknown_business_tool", 404)
        if isinstance(body, SystemToolQuery) and body.scope not in SYSTEM_SCOPES:
            raise StoreError("系统数据域未登记", "invalid_system_scope", 422)
        try:
            _, compiled_query = build_business_query(
                body.tool_name, {"request_id": "desk-validate", **body.arguments}
            )
        except ValueError as exc:
            raise StoreError("业务工具参数校验失败", "invalid_data_query", 422) from exc
        capability = compiled_query.capability
        source = compiled_query.source
    else:
        capability = body.query.capability
        source = body.query.source
    section = body.section or "market" if isinstance(body, SystemToolQuery) else body.section
    async with service.workbench_lock:
        existing = service.store.data["data_query_keys"].get(digest)
        if existing:
            record = service.store.data["data_queries"][existing]
            if record.get("request_fingerprint") not in (None, fingerprint):
                log.warning("research_desk_query_idempotency_conflict")
                raise StoreError(
                    "同一查询标识不能用于不同参数", "data_query_idempotency_conflict", 409
                )
            return _public_query(record)
        if isinstance(body, SystemToolQuery):
            session_id = body.scope
        else:
            session_id = body.session_id
            if session_id is None:
                created = await service.create("fingpt", f"研究台 · {section}")
                session_id = created["id"]
            else:
                try:
                    service.store.session(session_id)
                except StoreError as exc:
                    if exc.code not in {"invalid_resource", "session_deleted"}:
                        raise
                    log.info("research_desk_query_session_unavailable", section=section)
                    raise StoreError(
                        "上次查询会话已不可用，请使用新的查询会话",
                        "workbench_session_unavailable",
                        404,
                    ) from None
        query_id = str(uuid4())
        record = {
            "id": query_id,
            "status": "running",
            "section": section,
            "session_id": session_id,
            "capability": capability,
            "source": source,
            "created_at": time.time(),
            "completed_at": None,
            "duration_ms": None,
            "failure_code": None,
            "dataset": None,
            "request_fingerprint": fingerprint,
        }
        service.store.data["data_queries"][query_id] = record
        service.store.data["data_query_keys"][digest] = query_id
        service.store.save()
        task = asyncio.create_task(
            _run_query(service, query_id, body), name=f"desk-query-{query_id}"
        )
        service.datahub.tasks[(session_id, f"desk:{query_id}")] = task
        task.add_done_callback(
            lambda _: service.datahub.tasks.pop((session_id, f"desk:{query_id}"), None)
        )
    return _public_query(record)


@router.get("/data/queries", responses={200: {"model": DeskQueryList}})
async def list_queries(
    request: Request,
    section: Section | None = None,
    session_id: str | None = Query(default=None, pattern=r"^[a-f0-9-]{36}$"),
):
    if session_id is not None:
        request.app.state.research.store.session(session_id)
    rows = [
        _public_query(record)
        for record in request.app.state.research.store.data["data_queries"].values()
        if (section is None or record.get("section") == section)
        and (session_id is None or record.get("session_id") == session_id)
    ]
    rows.sort(key=lambda item: float(item.get("created_at", 0)), reverse=True)
    return {"items": rows}


@router.get(
    "/data/queries/{query_id}",
    responses={
        200: {"model": DeskQueryRecord},
        400: {"model": ErrorEnvelope, "description": "查询不存在或不属于当前账号"},
    },
)
async def query_status(query_id: str, request: Request):
    try:
        record = request.app.state.research.store.data["data_queries"][query_id]
    except KeyError as exc:
        raise StoreError("研究台查询不存在") from exc
    return _public_query(record)


@router.post(
    "/data/queries/{query_id}/cancel",
    responses={
        200: {"model": DeskQueryRecord},
        404: {"model": ErrorEnvelope, "description": "查询不存在"},
    },
)
async def cancel_query(query_id: str, request: Request):
    service = request.app.state.research
    try:
        record = service.store.data["data_queries"][query_id]
    except KeyError as exc:
        raise StoreError("研究台查询不存在", "data_query_not_found", 404) from exc
    if record["status"] != "running":
        return _public_query(record)
    sid = record["session_id"]
    # The desk task can still be queued before DataHub.query registers its
    # provider task. Stop both exact call identities, never the whole session.
    await service.datahub.cancel(sid, query_id)
    task = service.datahub.tasks.get((sid, f"desk:{query_id}"))
    if task is not None and not task.done():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    if record["status"] == "running":
        record.update(status="cancelled", completed_at=time.time(), failure_code="cancelled")
        service.store.save()
    log.info("research_desk_query_cancelled", query_id=query_id)
    return _public_query(record)


def _write_context(
    service, sid: str, body: Handoff, copied: list[dict], lineage: list[dict]
) -> dict:
    context_id = str(uuid4())
    relative = Path("inputs") / "page-context" / f"{context_id}.json"
    path = service.store.directory(sid) / relative
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.parent.is_symlink():
        raise StoreError("页面上下文目录非法")
    payload = {
        "schema_version": "1.0.0",
        "section": body.section,
        "context": body.context,
        "lineage": lineage,
        "datasets": [
            {
                key: item.get(key)
                for key in (
                    "dataset_id",
                    "origin_dataset_id",
                    "manifest_sha256",
                    "origin_manifest_sha256",
                    "retrieved_at",
                    "as_of",
                    "source",
                    "provider",
                    "status",
                    "missing",
                    "limitations",
                    "files",
                )
            }
            for item in copied
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb", closefd=True) as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    files = service.store.files(sid)
    item = next(file for file in files if file["name"] == path.name)
    return {**item, "path": relative.as_posix(), "sha256": hashlib.sha256(raw).hexdigest()}


@router.post("/handoffs", status_code=201)
async def create_handoff(
    body: Handoff,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    service = request.app.state.research
    digest = _key(idempotency_key)
    from .scenario_handoffs import fingerprint, freeze_lineage, prepare_context

    body = prepare_owned_question_preset(service, body)
    request_payload = body.model_dump(mode="json")
    for new_field in ("comparison_observation_ids", "workspace_material", "source_scope"):
        if request_payload[new_field] is None or request_payload[new_field] == []:
            request_payload.pop(new_field)
    request_hash = fingerprint(request_payload)
    async with service.workbench_lock:
        existing = service.store.data["handoff_keys"].get(digest)
        if existing:
            record = service.store.data["handoffs"][existing]
            if record.get("request_sha256") != request_hash:
                raise StoreError("同一交接请求已绑定其他内容", "handoff_request_conflict", 409)
            return _public_handoff(service, record)
        from .dossiers.lock import retention_lock

        try:
            _validate_context(body.context)
            if body.source_session_id:
                service.store.session(body.source_session_id)
                from .scenario_handoffs import trusted_context

                trusted_context(service, body.source_session_id, check_capabilities=False)
            elif not body.scenario_id or body.dataset_ids or body.observation_id:
                raise StoreError("来源会话缺失", "scenario_source_missing", 422)
            with retention_lock(service.store.root):
                available = (
                    set(service.datahub.snapshots.ids(body.source_session_id))
                    if body.source_session_id
                    else set()
                )
                requested = set(body.dataset_ids)
                if not body.scenario_id and not requested.issubset(available):
                    raise StoreError("交接数据集不存在或不属于来源会话")
                scenario = prepare_context(service, body) if body.scenario_id else None
                if not body.scenario_id and (
                    body.scenario_inputs
                    or body.observation_id
                    or body.comparison_observation_ids
                    or body.workspace_material
                    or body.source_scope
                ):
                    raise StoreError("场景身份缺失", "scenario_inputs_invalid", 422)
                lineage = (
                    scenario["references"]
                    if scenario
                    else (
                        freeze_lineage(service, body.source_session_id, body.dataset_ids)
                        if body.source_session_id
                        else []
                    )
                )
                handoff_id = str(uuid4())
                # Persist BEFORE native create. service.create owns its identity; if
                # its outcome is lost, this receipt must never create another one.
                intent = {
                    "id": handoff_id,
                    "state": "creation_outcome_unknown",
                    "request_sha256": request_hash,
                    "mode": body.target_mode,
                    "scenario_context": scenario,
                    "lineage": lineage,
                }
                service.store.data["handoffs"][handoff_id] = intent
                service.store.data["handoff_keys"][digest] = handoff_id
                service.store.save()
        except StoreError as exc:
            # This proof is issued only under the creation lock, before any
            # persisted intent. Existing/unknown outcomes must retain their key.
            return _not_created_response(service, digest, exc)
        created = await service.create(
            body.target_mode,
            f"研究台交接 · {body.section}",
            source_scope=(
                scenario["source_scope"]
                if scenario
                else service.store.session(body.source_session_id).get(
                    "source_scope", ["datahub", "web", "uploads"]
                )
            ),
            metadata={"scenario_handoff_id" if scenario else "evidence_handoff_id": handoff_id},
        )
        target = created["id"]
        if scenario and scenario["scenario"]["contract"].get("pack_id"):
            # Once Native creation returned, later IO failure is a known-created
            # observation. Preserve its identity without reopening the request.
            service.store.data["handoffs"][handoff_id]["session_id"] = target
            service.store.save()
        copied, copied_files = _copy_evidence(service, target, lineage)
        if scenario:
            scenario["frozen_files"] = copied_files
            if scenario["scenario"]["contract"].get("pack_id"):
                from .scenario_pack_inputs import seal_pack_inputs

                scenario["pack_seal"] = seal_pack_inputs(service, target, handoff_id, scenario)
        context_body = body.model_copy(update={"context": scenario}) if scenario else body
        context_file = _write_context(service, target, context_body, copied, lineage)
        result = {
            "id": handoff_id,
            "session_id": target,
            "mode": body.target_mode,
            "section": body.section,
            "dataset_count": len(copied),
            "context_file": {
                key: context_file[key] for key in ("id", "name", "path", "sha256", "url")
            },
            "draft": (
                "请基于研究台冻结的页面上下文和数据集继续研究。先读取并核对 "
                + context_file["path"]
                + "；数据缺失、口径和截止时间必须在结论中明确说明。"
            ),
        }
        result.update(
            request_sha256=request_hash,
            state="prepared",
            lineage=lineage,
            copied=copied,
            copied_files=copied_files,
        )
        if scenario:
            result.update(state="prepared", scenario_context=scenario, copied=copied)
            result["draft"] = scenario["scenario"]["inputs"]["question"] + "\n\n" + result["draft"]
        service.store.data["handoffs"][handoff_id] = result
        service.store.data["handoff_keys"][digest] = handoff_id
        service.store.save()
    log.info("research_desk_handoff_created", mode=body.target_mode, datasets=len(copied))
    return _public_handoff(service, result)


@router.get("/artifacts")
async def artifacts(
    request: Request,
    session_id: str | None = Query(default=None, pattern=r"^[a-f0-9-]{36}$"),
):
    service = request.app.state.research
    rows = []
    sessions = (
        [service.store.session(session_id)]
        if session_id
        else [
            session
            for session in service.store.data["sessions"].values()
            if session.get("deleted_at") is None
        ]
    )
    for session in sessions:
        for item in service.store.files(session["id"]):
            if item["kind"] != "outputs":
                continue
            path = service.store.file_path(session["id"], item["id"])
            rows.append(
                {
                    **item,
                    "session_id": session["id"],
                    "session_title": session["title"],
                    "mode": session["mode"],
                    "updated_at": path.stat().st_mtime,
                }
            )
    rows.sort(key=lambda item: item["updated_at"], reverse=True)
    return {"items": rows}
