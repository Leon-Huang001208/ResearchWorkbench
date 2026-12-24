"""Request-local scoring for research. No source certification or strategy updates."""

import hashlib
import json
import math
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from core.observability import get_logger

from .analytics_catalog import MetricDefinition, discover_metrics, resolve_metric

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/analytics", tags=["analytics"])
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Number = Annotated[float, Field(ge=-1e15, le=1e15)]
Weight = Annotated[float, Field(ge=1e-6, le=1e6)]


@router.get("/metrics")
def list_metrics(
    category: str | None = Query(None, max_length=96, description="指标主分类"),
    subject: str | None = Query(None, max_length=96, description="适用对象"),
    scenario: str | None = Query(None, max_length=96, description="使用场景"),
) -> tuple[MetricDefinition, ...]:
    return discover_metrics(category=category, subject=subject, scenario=scenario)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Component(Contract):
    metric_id: Key
    metric_version: Key
    unit: Key
    weight: Weight
    lower: Number
    upper: Number
    direction: Literal["higher", "lower"]

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.lower >= self.upper:
            raise ValueError("score_range_invalid")
        if any(m.metric_id == self.metric_id for m in discover_metrics()):
            resolve_metric(self.metric_id, version=self.metric_version).require_binding(self)
        return self


class Method(Contract):
    method_id: Key
    version: Key
    dimension: Text
    applies_to: Key
    missing: Literal["require_all", "renormalize"]
    limitations: Text
    components: list[Component] = Field(min_length=1, max_length=48)


class Observation(Contract):
    metric_id: Key
    metric_version: Key
    unit: Key
    value: Number
    source_ref: Text
    input_version: Key


class Snapshot(Contract):
    period: Key
    observations: list[Observation] = Field(max_length=48)


class ScorePreview(Contract):
    subject: Key
    subject_type: Key
    methods: list[Method] = Field(min_length=1, max_length=8)
    current: Snapshot
    previous: Snapshot | None = None
    method_id: Key
    version: Key
    alternative_weights: dict[Key, Weight] | None = None

    @model_validator(mode="after")
    def validate_bindings(self) -> Self:
        catalog = {(m.method_id, m.version): m for m in self.methods}
        if len(catalog) != len(self.methods):
            raise ValueError("score_method_duplicate")
        for method in self.methods:
            if len({c.metric_id for c in method.components}) != len(method.components):
                raise ValueError("score_component_duplicate")
        selected = catalog.get((self.method_id, self.version))
        if not selected or selected.applies_to != self.subject_type:
            raise ValueError("score_method_unavailable")
        specs = {c.metric_id: c for c in selected.components}
        if self.alternative_weights is not None and self.alternative_weights.keys() != specs.keys():
            raise ValueError("score_weights_incomplete")
        if self.previous and self.previous.period == self.current.period:
            raise ValueError("score_period_duplicate")
        for sample in (self.current, self.previous):
            if sample is None:
                continue
            seen = set()
            for obs in sample.observations:
                spec = specs.get(obs.metric_id)
                if (
                    not spec
                    or obs.metric_id in seen
                    or (obs.metric_version, obs.unit) != (spec.metric_version, spec.unit)
                ):
                    raise ValueError("score_input_mismatch")
                seen.add(obs.metric_id)
        return self


def _score(method: Method, snapshot: Snapshot, weights: dict[str, float]) -> dict:
    inputs = {o.metric_id: o for o in snapshot.observations}
    total = math.fsum(weights.values())
    covered = math.fsum(weights[k] for k in inputs)
    eligible = bool(inputs) and (method.missing == "renormalize" or len(inputs) == len(weights))
    rows = []
    for spec in method.components:
        key = spec.metric_id
        obs = inputs.get(key)
        normalized = effective = contribution = None
        if obs:
            bounded = min(spec.upper, max(spec.lower, obs.value))
            distance = bounded - spec.lower if spec.direction == "higher" else spec.upper - bounded
            normalized = 100 * (distance / (spec.upper - spec.lower))
            if eligible:
                effective = weights[key] / covered
                contribution = normalized * effective
        rows.append(
            {
                "metric_id": key,
                "input": obs.model_dump() if obs else None,
                "reason": None if obs else "observation_missing",
                "normalized": normalized,
                "weight": weights[key],
                "effective_weight": effective,
                "contribution": contribution,
            }
        )
    score = (
        math.fsum(r["contribution"] for r in rows if r["contribution"] is not None)
        if eligible
        else None
    )
    return {
        "period": snapshot.period,
        "score": score,
        "coverage": covered / total,
        "observed": len(inputs),
        "required": len(weights),
        "components": rows,
        "reason": None if eligible else "insufficient_coverage",
    }


def _compare(current: dict, reference: dict) -> dict:
    def delta(a, b):
        return None if a is None or b is None else a - b

    observed = {r["metric_id"] for r in current["components"] if r["input"] is not None}
    prior = {r["metric_id"] for r in reference["components"] if r["input"] is not None}
    return {
        "observation_set_changed": observed != prior,
        "newly_observed": sorted(observed - prior),
        "no_longer_observed": sorted(prior - observed),
        "score_delta": delta(current["score"], reference["score"]),
        "contribution_delta": {
            a["metric_id"]: delta(a["contribution"], b["contribution"])
            for a, b in zip(current["components"], reference["components"], strict=True)
        },
    }


@router.post("/scores/preview")
def preview_score(body: ScorePreview) -> dict:
    """按指定版本试算当前请求中的评分，不授予历史使用资格。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。
    不接受 `Transfer-Encoding`。指标标识与替代权重键必须精确匹配，不得有首尾空格。"""
    method = next(
        m for m in body.methods if (m.method_id, m.version) == (body.method_id, body.version)
    )
    weights = {c.metric_id: c.weight for c in method.components}
    current = _score(method, body.current, weights)
    previous = _score(method, body.previous, weights) if body.previous else None
    alternative = (
        _score(method, body.current, body.alternative_weights) if body.alternative_weights else None
    )
    definition = method.model_dump()
    fingerprint = hashlib.sha256(
        json.dumps(definition, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    log.info("analytics_score_preview", components=len(weights), observed=current["observed"])
    return {
        "subject": body.subject,
        "method": definition,
        "definition_digest": fingerprint,
        "implementation": "bounded_weighted_mean@1.0.0",
        "calculated_at": datetime.now(UTC).isoformat(),
        "scope": "request_only",
        "research_validity": "unverified",
        "historical_eligibility": "unverified",
        "current": current,
        "previous": previous,
        "period_change": _compare(current, previous) if previous else None,
        "weight_sensitivity": _compare(alternative, current) if alternative else None,
        "alternative": alternative,
    }
