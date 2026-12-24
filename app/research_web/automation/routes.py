"""FastAPI surface for Automation runs, migrations, and delivery channels."""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Path, Query, Request

from .events import EventJournal, RetrySubscription, Subscriber
from .models import (
    AutomationCreate,
    AutomationError,
    AutomationUpdate,
    DeliveryChannelPut,
    MigrationApply,
)
from .service import automation_feature_enabled

router = APIRouter(prefix="/api/research")


def service(request: Request):
    if not automation_feature_enabled():
        raise AutomationError("Automation 尚未启用", "automation_disabled", 404)
    return request.app.state.research.automations


@router.post("/internal/system-impact", include_in_schema=False)
def system_impact_snapshot(request: Request):
    from ..system_impact import tenant_snapshot
    from ..tenant_policy import enabled

    user_id = os.environ.get("RWB_TENANT_USER")
    if (
        not enabled()
        or not user_id
        or os.environ.get("RWB_TENANT_SERVICE_ONLY") == "1"
        or request.headers.getlist("X-RWB-Impact-User") != [user_id]
    ):
        raise HTTPException(403, "impact_scope_denied")
    research = request.app.state.research
    if (
        not research.discovery_tracking_allowed()
        or research.automations.eligibility != research.discovery_tracking.eligible
    ):
        raise HTTPException(403, "impact_scope_denied")
    return tenant_snapshot(user_id, research.automations)


@router.get("/automations")
async def automations(request: Request):
    return service(request).list()


@router.get("/automations/hot-brief-plans")
async def hot_brief_plans(request: Request):
    """Automation management adapter; Hot PG and its worker retain sole scheduling ownership."""
    from ..hot_routes import brief_plans

    return await brief_plans(request)


@router.get("/automations/hot-brief-plans/{plan_id}/runs")
async def hot_brief_runs(plan_id: str, request: Request):
    from ..hot_routes import brief_plan_runs

    return await brief_plan_runs(plan_id, request)


@router.post("/automations/hot-brief-plans/configure")
async def configure_hot_brief_plan(request: Request):
    from ..hot_routes import configure_brief_plan

    return await configure_brief_plan(request)


@router.post("/automations", status_code=201)
async def create_automation(body: AutomationCreate, request: Request):
    return service(request).create(body)


@router.post("/automations/migrations/report-schedules/preview")
async def preview_report_schedule_migrations(request: Request):
    return service(request).preview_report_schedule_migrations()


@router.post("/automations/migrations/report-schedules/apply")
async def apply_report_schedule_migrations(body: MigrationApply, request: Request):
    return service(request).apply_report_schedule_migrations(body.workflow_ids)


@router.get("/automations/events")
def automation_events(
    request: Request,
    offset: int = Query(0, ge=0, le=10000000),
    limit: int = Query(30, ge=1, le=100),
):
    """按登记倒序返回 items 和 total。默认每页 30 条，最多 100 条。"""
    return EventJournal(service(request).store).list(offset, limit)


@router.post("/automations/events/{event_id}/{subscriber}/retry", status_code=202)
def retry_subscription(
    event_id: str,
    subscriber: Annotated[
        Subscriber,
        Path(description="本次重试的事件订阅方（archive 归档、analysis 分析、notify 通知）"),
    ],
    body: RetrySubscription,
    request: Request,
):
    """须带 `X-Research-User-Action: ?1`，请求体 `attempt` 为当前领取次数（正整数）。

    仅失败的指定订阅可重试。202 表示重新排队，状态或次数冲突返回 409。
    """
    journal = EventJournal(service(request).store)
    if request.headers.get("X-Research-User-Action") != "?1":
        raise AutomationError("需要明确用户操作才可重试", "retry_not_admitted", 403)
    return journal.transition(event_id, subscriber, "retry", body.attempt)


@router.get("/automations/{automation_id}")
async def automation(automation_id: str, request: Request):
    return service(request).get(automation_id)


@router.patch("/automations/{automation_id}")
async def update_automation(automation_id: str, body: AutomationUpdate, request: Request):
    return service(request).update(automation_id, body)


@router.delete("/automations/{automation_id}")
async def delete_automation(automation_id: str, request: Request):
    return service(request).delete(automation_id)


@router.post("/automations/{automation_id}/enable")
async def enable_automation(automation_id: str, request: Request):
    return service(request).enable(automation_id)


@router.post("/automations/{automation_id}/disable")
async def disable_automation(automation_id: str, request: Request):
    return service(request).disable(automation_id)


@router.post("/automations/{automation_id}/run", status_code=202)
async def run_automation(automation_id: str, request: Request):
    return await service(request).run(automation_id)


@router.get("/automation-runs")
async def automation_runs(
    request: Request,
    automation_id: str | None = Query(default=None, max_length=255),
):
    return service(request).list_runs(automation_id=automation_id)


@router.post("/automation-runs/{run_id}/retry", status_code=202)
async def retry_automation_run(run_id: str, request: Request):
    return await service(request).retry(run_id)


@router.get("/delivery-channels")
async def delivery_channels(request: Request):
    return service(request).channels.list()


@router.put("/delivery-channels")
async def put_delivery_channel(body: DeliveryChannelPut, request: Request):
    return service(request).channels.put(body)


@router.delete("/delivery-channels/{channel_id}")
async def delete_delivery_channel(
    channel_id: Annotated[str, Path(description="投递渠道 ID")],
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    return service(request).channels.delete(channel_id, idempotency_key=idempotency_key)


@router.post("/delivery-channels/{channel_id}/test")
async def test_delivery_channel(
    channel_id: Annotated[str, Path(description="投递渠道 ID")],
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    svc = service(request)
    if request.headers.get("X-Research-User-Action") != "?1":
        raise AutomationError(
            "需要明确用户操作才可测试投递渠道",
            "delivery_channel_test_not_admitted",
            403,
        )
    transport = getattr(getattr(svc, "dispatcher", None), "transport", None)
    return await svc.channels.test(channel_id, transport=transport, idempotency_key=idempotency_key)
