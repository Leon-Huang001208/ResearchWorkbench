"""Live, tenant-local delivery index. No persisted search results or file URLs."""

import hashlib
import time
from copy import deepcopy
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import qa_execution, tenant_policy
from .delivery import FORMATS
from .report_workflows import delivery_notifications, delivery_tracking
from .report_workflows.collaboration_acl import evaluate_run_access
from .report_workflows.models import WorkflowError
from .scenario_handoffs import trusted_context
from .store import StoreError

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/delivery-center")


def _report(service, session):
    if tenant_policy.enabled():
        return None
    binding = session["report_workflow"]
    manager = service.report_workflows
    principal = manager.require_weekly_owner()["id"]
    if not principal.strip():
        return None
    with manager.catalog._exclusive():
        run = deepcopy(manager.catalog.data["runs"].get(binding["run_id"]))
    if (
        not run
        or run.get("session_id") != session["id"]
        or run["workflow_id"] != binding["workflow_id"]
    ):
        return None
    # The ACL evaluator normally builds excerpts. This index needs metadata only.
    original = run
    run = {**run, "artifacts": []}
    collab = dict(run.get("collaboration") or {})
    collab["grants"] = [
        g for g in collab.get("grants", []) if not g.get("section_ref") and not g.get("filename")
    ]
    run["collaboration"] = collab

    def allowed(scope):
        return evaluate_run_access(
            manager, run, principal_id=principal, resource_scope=scope, action="read"
        )["allowed"]

    if not allowed("report_body"):
        return None
    return manager.runtime.public_run(original), allowed("workbook")


def _files(store, session, delivery, workbook):
    files = []
    reasons = {}
    for item in delivery.get("files", []):
        fmt = item["format"]
        if fmt not in FORMATS or (fmt == "xlsx" and not workbook):
            continue
        fid = item["id"]
        reasons.setdefault(fmt, "source_changed")
        path = session["files"].get(fid)
        if not path:
            reasons[fmt] = "unavailable"
            continue
        if path != item.get("path") or PurePosixPath(path).parts[:1] != ("outputs",):
            continue
        if PurePosixPath(path).suffix.lower() != f".{fmt}":
            continue
        try:
            stream, name = store.open_file(session["id"], fid)
            with stream:
                raw = stream.read(16 * 1024 * 1024 + 1)
            if len(raw) > 16 * 1024 * 1024:
                reasons[fmt] = "too_large"
                continue
            if not item.get("sha256"):
                reasons[fmt] = "unverified"
                continue
            if hashlib.sha256(raw).hexdigest() != item["sha256"]:
                reasons[fmt] = "content_changed"
                continue
        except (StoreError, OSError):
            reasons[fmt] = "unavailable"
            log.warning("delivery_center_file_unavailable")
            continue
        if item.get("valid") is not True:
            reasons[fmt] = "validation_failed"
        files.append(
            {"id": fid, "name": name, "format": fmt, "verified": item.get("valid") is True}
        )
    return files, reasons


def _rows(service, task_id=None):
    store = service.store
    for key, receipt in list(store.data["receipts"].items()):
        delivery = receipt.get("delivery")
        if (
            not delivery
            or not delivery.get("required_formats")
            or (task_id and delivery.get("task_id") != task_id)
        ):
            continue
        sid = key.partition(":")[0]
        try:
            session = store.session(sid)
            if (
                session.get("data_only")
                or session.get("mcp_data_grant_id")
                or qa_execution.retired(service, session)
            ):
                continue
            trusted_context(service, sid, check_capabilities=False, read_only=service.service_only)
            source = {"kind": "session", "id": sid}
            workbook = True
            finalized = False
            if "report_workflow" in session:
                report = _report(service, session)
                if not report:
                    continue
                run, workbook = report
                source = {"kind": "report", "id": run["id"], "workflow": run["workflow_id"]}
                finalized = (
                    run.get("finalization_status") == "finalized"
                    and session.get("delivery_key") == key.partition(":")[2]
                )
            files, reasons = _files(store, session, delivery, workbook)
            valid = {item["format"] for item in files if item["verified"]}
            required = [
                fmt
                for fmt in delivery["required_formats"]
                if fmt in FORMATS and (workbook or fmt != "xlsx")
            ]
            if not required and not files:
                continue
            missing = [fmt for fmt in required if fmt not in valid]
            yield {
                "id": delivery["task_id"],
                "title": session["title"],
                "source": source,
                "updated": delivery.get("checked_at") or session["updated_at"],
                "files": files,
                "missing": missing,
                "missing_reasons": {fmt: reasons.get(fmt, "missing") for fmt in missing},
                "finalized": finalized and not missing and delivery.get("status") == "completed",
                "pending": delivery.get("status") == "pending",
            }
        except (StoreError, OSError, KeyError, TypeError, ValueError) as exc:
            log.warning("delivery_center_source_excluded", error_type=type(exc).__name__)


@router.get("")
def search(
    request: Request,
    response: Response,
    q: str = Query("", max_length=128),
    view: Literal["tasks", "files"] = Query("tasks", description="按任务或单件文件展示成果"),
    status: Literal["all", "draft", "final", "missing"] = Query(
        "all", description="筛选全部、草稿、定稿或缺件成果"
    ),
):
    """按当前账号的来源权限检索任务或单件成果，不提供下载地址。"""
    response.headers["Cache-Control"] = "private, no-store"
    query = q.strip().casefold()
    items = []
    for row in _rows(request.app.state.research):
        if status == "missing" and not row["missing"]:
            continue
        if status in ("draft", "final") and row["finalized"] != (status == "final"):
            continue
        matches = query in " ".join([row["title"], *row["source"].values()]).casefold()
        files = [f for f in row["files"] if matches or query in f["name"].casefold()]
        if view == "files":
            items.extend({**row, "files": [file]} for file in files)
        elif matches or files:
            items.append(row)
    return {"items": sorted(items, key=lambda row: row["updated"], reverse=True)}


@router.get("/{task_id}")
def resolve(
    task_id: Annotated[str, Path(description="待复核来源的成果任务 ID")],
    request: Request,
    response: Response,
):
    """回跳前重新核验来源。任务不存在或已撤权时统一返回 404。"""
    response.headers["Cache-Control"] = "private, no-store"
    row = next(_rows(request.app.state.research, task_id), None) if task_id else None
    if not row:
        raise HTTPException(404, "成果已不可访问", headers={"Cache-Control": "no-store"})
    return row


class NotificationSummaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    batch: dict[str, Any] = Field(description="已由服务端授权的通知批次与个人偏好窗口")


class TrackingStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mode: Literal["approve", "assess", "track"] = Field(
        default="track",
        description="核验模式：approve 冻结范围、assess 检测变更、track 评估送达回执建议",
    )
    scope: dict[str, Any] = Field(description="当前交付目标范围与定稿清单")
    approval: dict[str, Any] | None = Field(default=None, description="已冻结审批快照")
    run: dict[str, Any] | None = Field(default=None, description="交付执行记录")
    run_id: str | None = Field(default=None, max_length=128, description="执行记录 ID")
    now: float | None = Field(default=None, gt=0, description="核验时间戳（秒），省略取当前时间")


@router.post("/notifications/summary")
def summarize_notifications(body: NotificationSummaryRequest, response: Response) -> Any:
    """按主题、紧急程度、静默时段与渠道状态聚合通知分组（纯只读投影，绝不执行外发）。"""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        groups = delivery_notifications.notification_groups(body.batch)
        log.info("delivery_center_notifications_projected", group_count=len(groups))
        return {"groups": groups, "count": len(groups), "dispatched": False}
    except WorkflowError as exc:
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
            headers={"Cache-Control": "private, no-store"},
        )


@router.post("/tracking/status")
def evaluate_tracking_status(body: TrackingStatusRequest, response: Response) -> Any:
    """核验交付范围、审批变更与渠道送达证据，仅返回处置建议，绝不触发实际投递。"""
    response.headers["Cache-Control"] = "private, no-store"
    now = body.now if body.now is not None else time.time()
    try:
        if body.mode == "approve":
            frozen = delivery_tracking.approve(body.scope, now)
            return {"mode": "approve", "approval": frozen, "dispatched": False}
        if body.mode == "assess":
            result = delivery_tracking.assess(body.approval or {}, body.scope, now)
            return {"mode": "assess", **result, "dispatched": False}
        result = delivery_tracking.track(
            body.approval or {},
            body.scope,
            body.run or {},
            body.run_id or "",
            now,
        )
        log.info(
            "delivery_center_tracking_evaluated",
            state=result["state"],
            action=result["action"],
        )
        return {"mode": "track", **result, "dispatched": False}
    except WorkflowError as exc:
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
            headers={"Cache-Control": "private, no-store"},
        )
