"""The catalog must stay aligned with the executable built-ins."""

from dataclasses import FrozenInstanceError

import pytest

from app.research_web.analytics_catalog import discover_metrics, resolve_metric
from app.research_web.analytics_drawdown import MAX_DRAWDOWN
from app.research_web.analytics_scores import Component
from core.roe_history import ROE_TTM_DEFINITION, calculate_roe


def test_distinct_versions_and_intersected_views():
    metrics = discover_metrics()
    assert len({(m.metric_id, m.version) for m in metrics}) == len(metrics)
    assert discover_metrics(category="risk", subject="company") == ()
    assert discover_metrics(scenario="unknown") == ()
    assert discover_metrics(subject="fund", scenario="report") == discover_metrics(
        scenario="event_study"
    )
    for m in metrics:
        assert resolve_metric(m.metric_id, version=m.version) is m
        with pytest.raises(FrozenInstanceError):
            m.unit = "percent"


def test_contracts_match_actual_calculations():
    (risk,) = discover_metrics(category="risk")
    result = MAX_DRAWDOWN.calculate([75], initial_nav=100, version=risk.version)
    assert result.metric_id == risk.metric_id
    assert risk.unit == "signed_ratio" and result.signed_ratio == -0.25
    (roe,) = discover_metrics(subject="company")
    assert f"{roe.metric_id}.{roe.version}" == ROE_TTM_DEFINITION
    rows = [
        {
            "metric_key": metric,
            "business_date": day,
            "value_num": value,
            "source": "demo",
            "unit_scale": "yuan",
            "currency": "CNY",
            "version_id": str(i),
        }
        for i, (metric, day, value) in enumerate(
            [
                (roe.inputs[0], "2025-12-31", 12),
                (roe.inputs[1], "2024-12-31", 80),
                (roe.inputs[1], "2025-12-31", 120),
            ]
        )
    ]
    answer = calculate_roe(rows)
    assert answer["definition_id"] == ROE_TTM_DEFINITION
    assert answer[roe.unit] == 0.12


def test_explicit_version_and_score_binding():
    metric = resolve_metric("risk.max_drawdown", version="1.0.0")
    for name, version in [
        ("unknown", "1.0.0"),
        (metric.metric_id, "latest"),
        (metric.metric_id, ""),
    ]:
        with pytest.raises(ValueError, match="metric_version_unknown"):
            resolve_metric(name, version=version)
    component = Component(
        metric_id=metric.metric_id,
        metric_version=metric.version,
        unit=metric.unit,
        weight=1.0,
        lower=-1.0,
        upper=0.0,
        direction="higher",
    )
    metric.require_binding(component)
    for change in ({"metric_version": "old"}, {"unit": "percent"}, {"metric_id": "other"}):
        with pytest.raises(ValueError, match="metric_binding_mismatch"):
            metric.require_binding(component.model_copy(update=change))
