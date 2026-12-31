"""Wave 11 thin request schemas & fail-closed route adapters for Forecast Ledger, Evolution Center & Pre-Live Readiness."""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..research_drafts import ResearchDrafts
from ..store import StoreError
from . import evolution_center, forecast_ledger, prelive_readiness

log = logging.getLogger(__name__)


class ForecastCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    draft_id: str | None = Field(default=None, max_length=128)
    symbol: str = Field(min_length=1, max_length=64)
    entity_name: str = Field(default="", max_length=160)
    metric: str = Field(min_length=1, max_length=64)
    unit: str = Field(default="", max_length=32)
    horizon_date: str = Field(min_length=10, max_length=10)
    base_value: float
    bull_value: float | None = None
    bear_value: float | None = None
    baseline_value: float | None = None
    thesis: str = Field(default="", max_length=4000)
    assumptions: dict[str, Any] | None = None
    evidence_refs: list[str] | None = None
    confidence: str = Field(default="medium", max_length=32)

    @field_validator("base_value", "bull_value", "bear_value", "baseline_value", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class ForecastSettleBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    actual_value: float
    observed_at: str = Field(min_length=10, max_length=64)
    attribution: str = Field(min_length=1, max_length=64)
    settlement_note: str = Field(default="", max_length=4000)

    @field_validator("actual_value", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class EvolutionDistillBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    draft_id: str = Field(min_length=1, max_length=128)


class EvolutionComponentCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal["rule", "factor", "template_preset", "risk_guard"]
    title: str = Field(min_length=1, max_length=240)
    summary: str = Field(default="", max_length=4000)
    source_draft_id: str = Field(min_length=1, max_length=128)
    source_version: str = Field(default="", max_length=128)
    template_id: str | None = Field(default=None, max_length=128)
    parameters: dict[str, Any] | None = None
    evidence_refs: list[str] | None = None
    tags: list[str] | None = None
    lifecycle: Literal["candidate", "verified", "adopted", "retired"] = "candidate"


class EvolutionComponentPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lifecycle: Literal["candidate", "verified", "adopted", "retired"]
    note: str = Field(default="", max_length=1000)
    target_draft_id: str | None = Field(default=None, max_length=128)


def list_forecasts_adapter(
    drafts: ResearchDrafts,
    *,
    draft_id: str | None = None,
    symbol: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    try:
        return forecast_ledger.list_forecasts(
            drafts.store,
            owner=drafts.owner,
            draft_id=draft_id,
            symbol=symbol,
            status=status,
            limit=limit,
        )
    except ValueError as exc:
        log.warning("wave11_list_forecasts_invalid owner=%s err=%s", drafts.owner, exc)
        raise StoreError(str(exc), "invalid_forecast_query", 400) from exc


def create_forecast_adapter(drafts: ResearchDrafts, body: ForecastCreateBody) -> dict[str, Any]:
    clean_draft_id = body.draft_id.strip() if isinstance(body.draft_id, str) else None
    if clean_draft_id:
        drafts.get(clean_draft_id)
    try:
        return forecast_ledger.create_forecast(
            drafts.store,
            owner=drafts.owner,
            draft_id=clean_draft_id or None,
            symbol=body.symbol,
            entity_name=body.entity_name,
            metric=body.metric,
            unit=body.unit,
            horizon_date=body.horizon_date,
            base_value=body.base_value,
            bull_value=body.bull_value,
            bear_value=body.bear_value,
            baseline_value=body.baseline_value,
            thesis=body.thesis,
            assumptions=body.assumptions,
            evidence_refs=body.evidence_refs,
            confidence=body.confidence,
        )
    except ValueError as exc:
        log.warning("wave11_create_forecast_invalid owner=%s err=%s", drafts.owner, exc)
        raise StoreError(str(exc), "invalid_forecast", 400) from exc


def settle_forecast_adapter(
    drafts: ResearchDrafts,
    forecast_id: str,
    body: ForecastSettleBody,
) -> dict[str, Any]:
    try:
        return forecast_ledger.settle_forecast(
            drafts.store,
            owner=drafts.owner,
            forecast_id=forecast_id,
            actual_value=body.actual_value,
            observed_at=body.observed_at,
            attribution=body.attribution,
            settlement_note=body.settlement_note,
        )
    except KeyError as exc:
        log.warning(
            "wave11_settle_forecast_not_found owner=%s forecast_id=%s",
            drafts.owner,
            forecast_id,
        )
        raise StoreError("未找到对应的预测追踪记录", "forecast_not_found", 404) from exc
    except ValueError as exc:
        if "already_settled" in str(exc):
            raise StoreError(
                "该预测记录已核销，不可重复核销", "forecast_already_settled", 409
            ) from exc
        log.warning("wave11_settle_forecast_invalid owner=%s err=%s", drafts.owner, exc)
        raise StoreError(str(exc), "invalid_settlement", 400) from exc


def evolution_summary_adapter(
    drafts: ResearchDrafts,
    *,
    kind: str | None = None,
    lifecycle: str | None = None,
    q: str | None = None,
    months: int = 6,
    limit: int = 100,
) -> dict[str, Any]:
    try:
        progress = evolution_center.compute_research_progress(
            drafts.store,
            owner=drafts.owner,
            months=months,
        )
        listing = evolution_center.list_components(
            drafts.store,
            owner=drafts.owner,
            kind=kind,
            lifecycle=lifecycle,
            q=q,
            limit=limit,
        )
    except (TypeError, ValueError) as exc:
        log.warning("wave11_evolution_summary_invalid owner=%s err=%s", drafts.owner, exc)
        raise StoreError(str(exc), "invalid_evolution_query", 400) from exc
    return {
        "progress": progress,
        "components": listing["items"],
        "total_components": listing["total"],
        "counts_by_kind": listing["counts_by_kind"],
        "counts_by_lifecycle": listing["counts_by_lifecycle"],
    }


def evolution_distill_adapter(
    drafts: ResearchDrafts,
    body: EvolutionDistillBody,
) -> dict[str, Any]:
    drafts.get(body.draft_id)
    try:
        return evolution_center.distill_from_draft(
            drafts.store,
            owner=drafts.owner,
            draft_id=body.draft_id,
        )
    except KeyError as exc:
        raise StoreError("未找到对应的研究项目草稿", "draft_not_found", 404) from exc
    except (TypeError, ValueError) as exc:
        log.warning("wave11_evolution_distill_invalid owner=%s err=%s", drafts.owner, exc)
        raise StoreError(str(exc), "invalid_distill_request", 400) from exc


def evolution_register_component_adapter(
    drafts: ResearchDrafts,
    body: EvolutionComponentCreateBody,
) -> dict[str, Any]:
    drafts.get(body.source_draft_id)
    try:
        return evolution_center.register_component(
            drafts.store,
            owner=drafts.owner,
            kind=body.kind,
            title=body.title,
            summary=body.summary,
            source_draft_id=body.source_draft_id,
            source_version=body.source_version,
            template_id=body.template_id,
            parameters=body.parameters,
            evidence_refs=body.evidence_refs,
            tags=body.tags,
            lifecycle=body.lifecycle,
        )
    except (TypeError, ValueError) as exc:
        log.warning("wave11_evolution_register_invalid owner=%s err=%s", drafts.owner, exc)
        raise StoreError(str(exc), "invalid_component", 400) from exc


def evolution_patch_component_adapter(
    drafts: ResearchDrafts,
    component_id: str,
    body: EvolutionComponentPatchBody,
) -> dict[str, Any]:
    clean_target = body.target_draft_id.strip() if isinstance(body.target_draft_id, str) else None
    if clean_target:
        drafts.get(clean_target)
    try:
        return evolution_center.update_component_lifecycle(
            drafts.store,
            owner=drafts.owner,
            component_id=component_id,
            lifecycle=body.lifecycle,
            note=body.note,
            target_draft_id=clean_target or None,
        )
    except KeyError as exc:
        raise StoreError("未找到对应的研究资产组件", "component_not_found", 404) from exc
    except (TypeError, ValueError) as exc:
        log.warning("wave11_evolution_patch_invalid owner=%s err=%s", drafts.owner, exc)
        raise StoreError(str(exc), "invalid_component_update", 400) from exc


def prelive_readiness_adapter(
    drafts: ResearchDrafts,
    draft_id: str,
    *,
    min_months: int = 3,
    daily_host: Any = None,
) -> dict[str, Any]:
    return prelive_readiness.evaluate_draft_prelive(
        drafts.store,
        draft_id,
        owner=drafts.owner,
        min_observation_months=min_months,
        daily_host=daily_host,
    )
