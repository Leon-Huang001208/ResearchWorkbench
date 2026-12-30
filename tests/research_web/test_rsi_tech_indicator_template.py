"""Wave 8 Track 3 tests: technical_indicator_timing template (GF 125-indicators report families)."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.research_web.datahub.rsi_monthly_store import RsiMonthlyStore, calendar_month_end
from app.research_web.research_rsi import (
    coverage,
    data_adapter,
    evidence,
    ledger,
    reproduction,
    review,
    strategy_templates,
)
from app.research_web.store import StoreError


def _periods(start_year: int, start_month: int, count: int) -> list[str]:
    base = start_year * 12 + (start_month - 1)
    return [f"{(base + i) // 12:04d}-{(base + i) % 12 + 1:02d}" for i in range(count)]


def _last_weekday(period: str) -> date:
    end = calendar_month_end(period)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def _run_evidence_confirm(pages: list[dict], items: list[dict]) -> dict:
    doc = {
        "source_id": "upload:" + "e" * 64,
        "version": "e" * 64,
        "page_count": len(pages),
        "pages": pages,
    }
    ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": {"source_id": doc["source_id"], "version": doc["version"]}},
        "records": [],
        "now": "2026-12-30T08:00:00+00:00",
        "read_source": lambda _: doc,
        "extract": lambda _: items,
    }
    ext = evidence.apply("extract", {"items": items}, ctx)
    ctx["records"].append({"id": "ext1", "action": "extract", "mode": "real", "result": ext})
    latest = ext
    for item in ext["items"]:
        latest = evidence.apply(
            "verify",
            {
                "extract_id": "ext1",
                "item_id": item["id"],
                "decision": "confirmed",
                "reason": "与原文一致",
            },
            ctx,
        )
        ctx["records"].append(
            {"id": f"ver-{item['id']}", "action": "verify", "mode": "real", "result": latest}
        )
    return latest


def _make_repro_context(
    cov_result: dict,
    *,
    extra_records: list[dict] | None = None,
    owner: str = "alice",
) -> dict:
    src = {"source_id": "upload:" + "e" * 64, "version": "e" * 64}
    records = [
        {
            "id": "cov1",
            "action": "check_data",
            "mode": "real",
            "actor": owner,
            "result": cov_result,
        },
        {
            "id": "asgn1",
            "action": "assign_review",
            "mode": "real",
            "actor": owner,
            "result": {
                "status": "complete",
                "reviewer_id": "bob",
                "expires_at": "2027-12-31T00:00:00+00:00",
            },
        },
        *(extra_records or []),
    ]
    return {
        "owner": owner,
        "actor": owner,
        "mode": "real",
        "draft": {"source": src, "as_of": "2026-12-30"},
        "records": records,
        "now": "2026-12-30T10:00:00+00:00",
    }


def _ingest_and_check_coverage(
    store_root: Path,
    *,
    market: str,
    rule: dict,
    period_values: list[tuple[str, dict[str, float | None]]],
    source_id: str = "tech_indicator_src",
    bound_fields: tuple[str, ...] | None = None,
) -> dict:
    monthly = RsiMonthlyStore(store_root)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    observations = []
    for period, values in period_values:
        obs_date = _last_weekday(period)
        observations.append(
            {
                "period": period,
                "observed_trading_date": obs_date,
                "available_at": datetime.combine(obs_date, time(7, 0, 0), UTC),
                "values": values,
            }
        )
    monthly.ingest_monthly_observations(
        market=market,
        source_id=source_id,
        source_origin="tech_indicator_test",
        observations=observations,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    monthly.grant_binding(
        "alice",
        market,
        role="original",
        source_id=source_id,
        fields=bound_fields or tuple(rule["fields"]),
        provenance_mode="historical_vintage",
    )
    source = {"source_id": "upload:" + "e" * 64, "version": "e" * 64}
    verified = {
        **source,
        "status": "complete",
        "items": [{"verification": {"decision": "confirmed"}}],
        "data_rule": rule,
    }
    ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": source, "as_of": "2026-12-30"},
        "records": [{"action": "verify", "mode": "real", "id": "v1", "result": verified}],
        "now": "2026-12-30T10:00:00+00:00",
        "readiness": partial(data_adapter.readiness, SimpleNamespace(root=store_root), "alice"),
    }
    payload = {
        "extract_id": "v1",
        "fields": list(rule["fields"]),
        "end_month": rule["end_month"],
        "months": rule["months"],
    }
    return coverage.apply("check_data", payload, ctx)


def test_tech_indicator_registered_in_registry_and_supported_strategies():
    assert strategy_templates.RULE_TECH_INDICATOR == "technical_indicator_timing"
    assert strategy_templates.RULE_TECH_INDICATOR in strategy_templates.SUPPORTED_STRATEGIES
    assert strategy_templates.RULE_TECH_INDICATOR in strategy_templates.STRATEGY_TEMPLATES
    meta = strategy_templates.get_template_meta("technical_indicator_timing")
    assert meta["label"] == "经典技术指标择时"
    assert meta["default_params"]["indicator"] == "mfi_14"
    assert meta["default_params"]["signal_mode"] == "threshold"
    assert meta["default_params"]["lower_threshold"] == 20.0
    assert meta["default_params"]["upper_threshold"] == 80.0
    assert meta["default_params"]["neutral_weight"] == 1.0
    assert meta["innovation_params"] == (
        "lower_threshold",
        "upper_threshold",
        "neutral_weight",
        "bearish_weight",
    )


def test_mfi_14_gf_convention_replay_and_independent_audit(tmp_path):
    """MFI(14) GF convention: <=20 triggers cash (0.0), >20 holds full position (1.0)."""
    periods = _periods(2025, 1, 6)
    # 12.5 <= 20 (bearish, 0.0), 20.0 == 20 (bearish, 0.0), 20.01 > 20 (neutral, 1.0),
    # 55.0 (neutral, 1.0), 80.0 >= 80 (bullish, 1.0), 91.2 >= 80 (bullish, 1.0)
    mfi_values = [12.5, 20.0, 20.01, 55.0, 80.0, 91.2]
    period_values = [(p, {"mfi_14": v}) for p, v in zip(periods, mfi_values, strict=True)]
    rule = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "mfi_14"},
        "market": "H00922.CSI",
        "fields": ["mfi_14"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path, market="H00922.CSI", rule=rule, period_values=period_values
    )
    assert cov["status"] == "complete"

    repro_ctx = _make_repro_context(cov)
    run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        repro_ctx,
    )
    assert run["status"] == "complete"
    assert run["strategy_template"] == "technical_indicator_timing"
    assert run["strategy_label"] == "经典技术指标择时"
    assert run["parameters"]["indicator"] == "mfi_14"
    assert run["parameters"]["signal_mode"] == "threshold"
    assert run["parameters"]["lower_threshold"] == 20.0
    assert run["parameters"]["upper_threshold"] == 80.0
    assert run["parameters"]["neutral_weight"] == 1.0

    assert [p["regime"] for p in run["periods"]] == [
        "bearish",
        "bearish",
        "neutral",
        "neutral",
        "bullish",
        "bullish",
    ]
    assert [p["triggered"] for p in run["periods"]] == [True, True, False, False, True, True]
    assert [p["target_weight"] for p in run["periods"]] == [0.0, 0.0, 1.0, 1.0, 1.0, 1.0]
    assert [p["target"] for p in run["periods"]] == [0.0, 0.0, 1.0, 1.0, 1.0, 1.0]
    assert [p["indicator_value"] for p in run["periods"]] == mfi_values
    assert all(
        p["indicator"] == "mfi_14" and p["signal_mode"] == "threshold" for p in run["periods"]
    )
    assert all(p["effective"] == "next_tradable_time" for p in run["periods"])

    # Independent review audit replays bit-for-bit identically.
    audit_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_mfi",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": run,
            },
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True and audited["run_id"] == "run_mfi"


def test_rsi_14_three_regime_and_hold_in_band_mode(tmp_path):
    """RSI(14) 3-regime (<=30 / 30..70 / >=70) and optional hold_in_band hysteresis."""
    periods = _periods(2025, 1, 6)
    rsi_values = [50.0, 28.0, 45.0, 72.0, 55.0, 30.0]
    period_values = [(p, {"rsi_14": v}) for p, v in zip(periods, rsi_values, strict=True)]

    # Default RSI(14): neutral_weight=0.5, hold_in_band=False
    rule_3regime = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "rsi_14"},
        "market": "000300.SH",
        "fields": ["rsi_14"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path / "rsi_default",
        market="000300.SH",
        rule=rule_3regime,
        period_values=period_values,
    )
    run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "development",
        },
        _make_repro_context(cov),
    )
    assert run["status"] == "complete"
    assert [p["regime"] for p in run["periods"]] == [
        "neutral",
        "bearish",
        "neutral",
        "bullish",
        "neutral",
        "bearish",
    ]
    assert [p["target_weight"] for p in run["periods"]] == [0.5, 0.0, 0.5, 1.0, 0.5, 0.0]

    # hold_in_band=True holds previous regime & target_weight when value stays inside (30, 70)
    rule_hold = {
        **rule_3regime,
        "strategy_params": {"indicator": "rsi_14", "hold_in_band": True},
    }
    cov_hold = _ingest_and_check_coverage(
        tmp_path / "rsi_hold",
        market="000300.SH",
        rule=rule_hold,
        period_values=period_values,
    )
    run_hold = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "development",
        },
        _make_repro_context(cov_hold),
    )
    assert run_hold["status"] == "complete"
    assert [p["regime"] for p in run_hold["periods"]] == [
        "neutral",
        "bearish",
        "bearish",
        "bullish",
        "bullish",
        "bearish",
    ]
    assert [p["target_weight"] for p in run_hold["periods"]] == [0.5, 0.0, 0.0, 1.0, 1.0, 0.0]
    assert [p["triggered"] for p in run_hold["periods"]] == [False, True, False, True, False, True]


def test_macd_hist_and_ma_spread_sign_mode(tmp_path):
    """MACD histogram and dual-MA spread default to sign mode (>0 bullish, <=0 bearish)."""
    periods = _periods(2025, 1, 5)
    macd_vals = [0.25, 0.0, -0.18, 0.05, -0.01]
    rule_macd = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "macd_hist"},
        "market": "000300.SH",
        "fields": ["macd_hist"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_macd = _ingest_and_check_coverage(
        tmp_path / "macd",
        market="000300.SH",
        rule=rule_macd,
        period_values=[(p, {"macd_hist": v}) for p, v in zip(periods, macd_vals, strict=True)],
    )
    run_macd = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_macd),
    )
    assert run_macd["status"] == "complete"
    assert run_macd["parameters"]["signal_mode"] == "sign"
    assert [p["regime"] for p in run_macd["periods"]] == [
        "bullish",
        "bearish",
        "bearish",
        "bullish",
        "bearish",
    ]
    assert [p["target_weight"] for p in run_macd["periods"]] == [1.0, 0.0, 0.0, 1.0, 0.0]

    # ma_spread with symmetric deadband [-0.05, 0.05] in sign mode
    spread_vals = [0.08, 0.05, 0.0, -0.05, -0.12]
    rule_ma = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {
            "indicator": "ma_spread",
            "signal_mode": "sign",
            "lower_threshold": -0.05,
            "upper_threshold": 0.05,
            "neutral_weight": 0.4,
        },
        "market": "000300.SH",
        "fields": ["ma_spread"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_ma = _ingest_and_check_coverage(
        tmp_path / "ma_spread",
        market="000300.SH",
        rule=rule_ma,
        period_values=[(p, {"ma_spread": v}) for p, v in zip(periods, spread_vals, strict=True)],
    )
    run_ma = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_ma),
    )
    assert run_ma["status"] == "complete"
    assert [p["regime"] for p in run_ma["periods"]] == [
        "bullish",
        "neutral",
        "neutral",
        "bearish",
        "bearish",
    ]
    assert [p["target_weight"] for p in run_ma["periods"]] == [1.0, 0.4, 0.4, 0.0, 0.0]


def test_fail_closed_missing_field_nonfinite_and_invalid_indicator(tmp_path):
    """Missing indicator points, NaN/Inf values, and unknown indicators MUST fail closed."""
    periods = _periods(2025, 1, 3)
    base_payload = {
        "coverage_id": "cov1",
        "assignment_id": "asgn1",
        "variant": "original",
        "parameters": {},
        "tolerance": {"absolute": 0, "relative": 0},
        "sample_use": "holdout",
    }

    # 1. Missing value in one month -> blocked with exact missing field diagnostic
    rule_mfi = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "mfi_14"},
        "market": "H00922.CSI",
        "fields": ["mfi_14"],
        "end_month": periods[-1],
        "months": 3,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_missing = _ingest_and_check_coverage(
        tmp_path / "missing_pt",
        market="H00922.CSI",
        rule=rule_mfi,
        period_values=[
            ("2025-01", {"mfi_14": 40.0}),
            ("2025-02", {"mfi_14": None}),
            ("2025-03", {"mfi_14": 50.0}),
        ],
    )
    assert cov_missing["status"] == "partial"
    blocked_missing = reproduction.apply(
        "reproduce", base_payload, _make_repro_context(cov_missing)
    )
    assert blocked_missing["status"] == "blocked"
    assert blocked_missing["periods"] == []
    assert "mfi_14" in blocked_missing["gaps"][0]["blocked"]

    # 2. Required indicator absent from coverage snapshot completely -> blocked with exact field name
    cov_absent = {
        **cov_missing,
        "status": "complete",
        "fields": [
            {
                "field": "pb",
                "expected": 3,
                "available": 3,
                "missing": 0,
                "points": [
                    {
                        "period": p,
                        "status": "ready",
                        "value": 1.1,
                        "cutoff": f"{p}-28T23:59:59+00:00",
                        "version": "v1",
                        "market": "H00922.CSI",
                    }
                    for p in periods
                ],
            }
        ],
    }
    blocked_absent = reproduction.apply("reproduce", base_payload, _make_repro_context(cov_absent))
    assert blocked_absent["status"] == "blocked"
    assert "mfi_14" in blocked_absent["gaps"][0]["blocked"]

    # 3. Non-finite (NaN / Inf) indicator value -> blocked (never fabricated!)
    for bad_val in (math.nan, math.inf, -math.inf):
        cov_nan = {
            **cov_missing,
            "status": "complete",
            "fields": [
                {
                    "field": "mfi_14",
                    "expected": 3,
                    "available": 3,
                    "missing": 0,
                    "points": [
                        {
                            "period": p,
                            "status": "ready",
                            "value": bad_val if i == 1 else 45.0,
                            "cutoff": f"{p}-28T23:59:59+00:00",
                            "version": "v1",
                            "market": "H00922.CSI",
                        }
                        for i, p in enumerate(periods)
                    ],
                }
            ],
        }
        blocked_nan = reproduction.apply("reproduce", base_payload, _make_repro_context(cov_nan))
        assert blocked_nan["status"] == "blocked"
        assert blocked_nan["periods"] == []

    # 4. Unknown indicator -> fail closed cleanly
    bad_ind_rule = {**rule_mfi, "strategy_params": {"indicator": "kdj_9"}}
    cov_bad_ind = {**cov_missing, "data_rule": bad_ind_rule}
    blocked_ind = reproduction.apply("reproduce", base_payload, _make_repro_context(cov_bad_ind))
    assert blocked_ind["status"] == "blocked"
    assert "indicator" in blocked_ind["gaps"][0]["blocked"]

    # 5. Invalid threshold order (lower >= upper in threshold mode) -> fail closed
    bad_th_rule = {
        **rule_mfi,
        "strategy_params": {
            "indicator": "mfi_14",
            "lower_threshold": 80.0,
            "upper_threshold": 20.0,
        },
    }
    cov_bad_th = {**cov_missing, "data_rule": bad_th_rule}
    blocked_th = reproduction.apply("reproduce", base_payload, _make_repro_context(cov_bad_th))
    assert blocked_th["status"] == "blocked"
    assert "lower_threshold < upper_threshold" in blocked_th["gaps"][0]["blocked"]


def test_single_param_innovation_and_first_divergence_compare(tmp_path):
    """Single-param innovation (lower_threshold 20 -> 25) detects exact first-divergence period."""
    periods = _periods(2025, 1, 5)
    # 2025-01: 50 (neutral -> 1.0 in both)
    # 2025-02: 23 (neutral 1.0 under th=20, bearish 0.0 under th=25 -> FIRST DIVERGENCE!)
    # 2025-03: 15 (bearish 0.0 in both)
    # 2025-04: 60 (neutral 1.0 in both)
    # 2025-05: 85 (bullish 1.0 in both)
    vals = [50.0, 23.0, 15.0, 60.0, 85.0]
    rule = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "mfi_14"},
        "market": "H00922.CSI",
        "fields": ["mfi_14"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path,
        market="H00922.CSI",
        rule=rule,
        period_values=[(p, {"mfi_14": v}) for p, v in zip(periods, vals, strict=True)],
    )
    repro_ctx = _make_repro_context(cov)
    base_payload = {
        "coverage_id": "cov1",
        "assignment_id": "asgn1",
        "variant": "original",
        "parameters": {},
        "tolerance": {"absolute": 0, "relative": 0},
        "sample_use": "holdout",
    }
    orig = reproduction.apply("reproduce", base_payload, repro_ctx)
    innov = reproduction.apply(
        "reproduce",
        {**base_payload, "variant": "innovation", "parameters": {"lower_threshold": 25.0}},
        repro_ctx,
    )
    assert orig["status"] == "complete" and innov["status"] == "complete"
    assert [p["target_weight"] for p in orig["periods"]] == [1.0, 1.0, 0.0, 1.0, 1.0]
    assert [p["target_weight"] for p in innov["periods"]] == [1.0, 0.0, 0.0, 1.0, 1.0]

    cmp_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_orig",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": orig,
            },
            {
                "id": "run_innov",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": innov,
            },
        ],
    }
    cmp_res = reproduction.apply("compare", {"run_ids": ["run_orig", "run_innov"]}, cmp_ctx)
    assert cmp_res["status"] == "complete"
    assert cmp_res["strategy_template"] == "technical_indicator_timing"
    assert cmp_res["strategy_label"] == "经典技术指标择时"
    assert cmp_res["first_difference"] == "2025-02"
    assert set(cmp_res["impact"][0]["fields"]) >= {"regime", "triggered", "target_weight"}
    assert cmp_res["impact"][0]["action_changed"] is True
    assert cmp_res["impact"][0]["values"]["regime"] == ["neutral", "bearish"]
    assert cmp_res["impact"][0]["values"]["triggered"] == [False, True]
    assert cmp_res["impact"][0]["values"]["target_weight"] == [1.0, 0.0]
    assert cmp_res["parameter_differences"][0]["changes"] == {"lower_threshold": [20.0, 25.0]}

    # Direct compare_period detects indicator_value drift cleanly too.
    diff_fields, action_changed = strategy_templates.compare_period(
        "technical_indicator_timing",
        orig["periods"][0],
        {**orig["periods"][0], "indicator_value": 51.5},
        {"absolute": 0, "relative": 0},
        {"absolute": 0, "relative": 0},
    )
    assert diff_fields == ["indicator_value"]
    assert action_changed is False

    # Multi-parameter innovation override MUST be rejected (422).
    with pytest.raises(StoreError) as exc_info:
        reproduction.apply(
            "reproduce",
            {
                **base_payload,
                "variant": "innovation",
                "parameters": {"lower_threshold": 25.0, "bearish_weight": 0.2},
            },
            repro_ctx,
        )
    assert exc_info.value.status == 422


def test_evidence_confirmation_happy_and_negated_fail_closed():
    """Evidence confirms valid technical indicator quotes and rejects negated/same-day-execution pages."""
    rule_mfi = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "mfi_14", "lower_threshold": 20.0},
        "market": "H00922.CSI",
        "fields": ["mfi_14"],
        "end_month": "2025-12",
        "months": 12,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    good_text = (
        "广发证券125指标体系技术指标择时报告：面向中证红利(H00922.CSI)，"
        "按月末统计MFI(14)资金流量指标，超卖(<=20)下期空仓，其余时间满仓，下期执行。"
    )
    verified = _run_evidence_confirm(
        [{"page": 1, "text": good_text}],
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页MFI规则",
                "quote": good_text,
                "rule": "MFI(14) 月度择时",
                "key": True,
                "data_rule": rule_mfi,
            }
        ],
    )
    assert verified["status"] == "complete"
    assert verified["data_rule"] == rule_mfi

    # Happy path for MACD / 双均线 / 金叉 / 死叉
    rule_macd = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "macd_hist"},
        "market": "000300.SH",
        "fields": ["macd_hist"],
        "end_month": "2025-12",
        "months": 12,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    macd_text = "面向000300.SH月度跟踪MACD金叉死叉信号，柱状线大于0下期满仓，否则空仓，下期执行。"
    verified_macd = _run_evidence_confirm(
        [{"page": 1, "text": macd_text}],
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "MACD",
                "quote": macd_text,
                "rule": "MACD 柱状线择时",
                "key": True,
                "data_rule": rule_macd,
            }
        ],
    )
    assert verified_macd["status"] == "complete"

    # Fail-closed 1: full-page invalidation on page 2 MUST block even if page 1 quote is positive.
    neg_pages = [
        {"page": 1, "text": good_text},
        {"page": 2, "text": "风险提示：上述技术指标择时策略已失效，不再使用MFI指标信号。"},
    ]
    ev_neg = _run_evidence_confirm(
        neg_pages,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页",
                "quote": good_text,
                "rule": "MFI规则",
                "key": True,
                "data_rule": rule_mfi,
            },
            {
                "kind": "footnote",
                "page": 2,
                "locator": "第2页",
                "quote": "风险提示",
                "rule": "风险提示",
                "key": False,
            },
        ],
    )
    assert ev_neg["status"] == "partial" and not ev_neg.get("data_rule")

    # Fail-closed 2: same-day execution clause MUST fail closed.
    same_day_text = "面向中证红利(H00922.CSI)每月月末监测MFI(14)超卖信号，触发时当日执行清仓。"
    ev_sameday = _run_evidence_confirm(
        [{"page": 1, "text": same_day_text}],
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页",
                "quote": same_day_text,
                "rule": "当日执行冲突",
                "key": True,
                "data_rule": rule_mfi,
            }
        ],
    )
    assert ev_sameday["status"] == "partial" and not ev_sameday.get("data_rule")

    # Fail-closed 3: invalid indicator in data_rule fails closed cleanly.
    bad_ind_rule = {**rule_mfi, "strategy_params": {"indicator": "unknown_ind"}}
    ev_bad_ind = _run_evidence_confirm(
        [{"page": 1, "text": good_text}],
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页",
                "quote": good_text,
                "rule": "非法指标",
                "key": True,
                "data_rule": bad_ind_rule,
            }
        ],
    )
    assert ev_bad_ind["status"] == "partial" and not ev_bad_ind.get("data_rule")


def test_six_decimal_quantization_compatible_with_ledger_eight_decimal_invariant(tmp_path):
    """Non-terminating weights (e.g. 1/3, 1/7, 2/3) quantize to <=6 decimals & satisfy ledger.amount()."""
    periods = _periods(2025, 1, 3)
    rule = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {
            "indicator": "rsi_14",
            "bullish_weight": 2.0 / 3.0,
            "neutral_weight": 1.0 / 3.0,
            "bearish_weight": 1.0 / 7.0,
        },
        "market": "H00922.CSI",
        "fields": ["rsi_14"],
        "end_month": periods[-1],
        "months": 3,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path,
        market="H00922.CSI",
        rule=rule,
        period_values=[
            ("2025-01", {"rsi_14": 25.0}),
            ("2025-02", {"rsi_14": 50.0}),
            ("2025-03", {"rsi_14": 78.0}),
        ],
    )
    run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov),
    )
    assert run["status"] == "complete"
    weights = [p["target_weight"] for p in run["periods"]]
    assert weights == [0.142857, 0.333333, 0.666667]
    for w in weights:
        dec = ledger.amount(w)
        assert dec.as_tuple().exponent >= -6
