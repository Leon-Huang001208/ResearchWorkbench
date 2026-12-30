"""Wave 4 Phase-2 Multi-Asset Reuse tests: composite_score_timing, sector_rotation_top_k, PB regression."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from types import SimpleNamespace
from typing import Literal

import pytest

from app.research_web.datahub.rsi_monthly_store import RsiMonthlyStore, calendar_month_end
from app.research_web.research_rsi import (
    coverage,
    data_adapter,
    evidence,
    reproduction,
    review,
    strategy_templates,
)
from app.research_web.store import StoreError

SEVEN_FACTORS = (
    "f_macro_rate",
    "f_credit_spread",
    "f_dividend_yield",
    "f_pb_valuation",
    "f_earnings_rev",
    "f_momentum",
    "f_crowding",
)
SIX_SECTORS = (
    "sector_bank",
    "sector_energy",
    "sector_tech",
    "sector_consumer",
    "sector_pharma",
    "sector_utility",
)


def _periods(start_year: int, start_month: int, count: int) -> list[str]:
    base = start_year * 12 + (start_month - 1)
    return [f"{(base + i) // 12:04d}-{(base + i) % 12 + 1:02d}" for i in range(count)]


def _last_weekday(period: str) -> date:
    end = calendar_month_end(period)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def _run_evidence_confirm(doc: dict, items: list[dict]) -> dict:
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
                "reason": "原文核对一致",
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
    source: dict | None = None,
    extra_records: list[dict] | None = None,
    owner: str = "alice",
    actor: str | None = None,
) -> dict:
    src = source or {"source_id": "upload:" + "a" * 64, "version": "a" * 64}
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
        "actor": actor or owner,
        "mode": "real",
        "draft": {"source": src, "as_of": "2026-12-30"},
        "records": records,
        "now": "2026-12-30T10:00:00+00:00",
    }


def _ingest_and_check_coverage(
    tmp_path,
    *,
    market: str,
    rule: dict,
    period_values: list[tuple[str, dict[str, float | None]]],
    source_id: str = "phase2_src",
    role: Literal["original", "target"] = "original",
    target_market: str | None = None,
) -> dict:
    monthly = RsiMonthlyStore(tmp_path)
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
    store_market = target_market or market
    monthly.ingest_monthly_observations(
        market=store_market,
        source_id=source_id,
        source_origin="phase2_fixture",
        observations=observations,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    monthly.grant_binding(
        "alice",
        store_market,
        role=role,
        source_id=source_id,
        fields=tuple(rule["fields"]),
        provenance_mode="historical_vintage",
    )
    source = {"source_id": "upload:" + "a" * 64, "version": "a" * 64}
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
        "readiness": partial(data_adapter.readiness, SimpleNamespace(root=tmp_path), "alice"),
    }
    payload = {
        "extract_id": "v1",
        "fields": list(rule["fields"]),
        "end_month": rule["end_month"],
        "months": rule["months"],
    }
    if target_market:
        payload["target_market"] = target_market
    return coverage.apply("check_data", payload, ctx)


def test_strategy_templates_registry_metadata_single_source_of_truth():
    templates = strategy_templates.STRATEGY_TEMPLATES
    assert set(templates) == {
        "pb_lf_60_inclusive_full",
        "composite_score_timing",
        "sector_rotation_top_k",
        "gf_five_dim_dividend",
        "technical_indicator_timing",
    }
    assert templates["pb_lf_60_inclusive_full"]["label"] == "PB 分位择时"
    assert templates["composite_score_timing"]["label"] == "多因子综合择时"
    assert templates["sector_rotation_top_k"]["label"] == "行业轮动 Top-K"
    assert templates["gf_five_dim_dividend"]["label"] == "广发五维度红利择时"
    assert templates["technical_indicator_timing"]["label"] == "经典技术指标择时"
    for tid, meta in templates.items():
        assert meta["id"] == tid
        assert meta["description"] and meta["required_fields_hint"]
        assert isinstance(meta["default_params"], dict)
        fetched = strategy_templates.get_template_meta(tid)
        assert fetched == meta
        fetched["label"] = "mutated"
        assert meta["label"] != "mutated"


def test_composite_score_timing_guotai_haitong_7_factor_end_to_end(tmp_path):
    """Guotai Haitong 7-factor dividend timing: bullish/neutral/bearish regimes + factor breakdown + audit."""
    equal_weights = {f: round(1.0 / 7.0, 12) for f in SEVEN_FACTORS}
    rule = {
        "strategy": "composite_score_timing",
        "strategy_params": {
            "bullish_threshold": 0.5,
            "bearish_threshold": -0.5,
            "bullish_weight": 1.0,
            "neutral_weight": 0.5,
            "bearish_weight": 0.0,
            "factor_weights": equal_weights,
        },
        "market": "H00922.CSI",
        "fields": list(SEVEN_FACTORS),
        "end_month": "2025-06",
        "months": 6,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }

    # Verify M2 evidence confirmation accepts affirmative multi-factor timing report.
    page_text = (
        "国泰海通红利风格择时周报：基于7因子综合得分模型，按月度月末评估中证红利(H00922.CSI)，"
        "综合得分≥0.5看多满仓，≤-0.5看空空仓，中间区域保持中性半仓，下期执行。"
    )
    doc = {
        "source_id": "upload:" + "1" * 64,
        "version": "1" * 64,
        "page_count": 1,
        "pages": [{"page": 1, "text": page_text}],
    }
    verified = _run_evidence_confirm(
        doc,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页策略规则",
                "quote": page_text,
                "rule": "7因子综合得分月度择时",
                "key": True,
                "data_rule": rule,
            }
        ],
    )
    assert verified["status"] == "complete"
    assert verified["data_rule"] == rule

    # 6 monthly periods covering bullish, neutral, bearish, and boundary thresholds:
    # 2025-01: 6 positive, 1 neutral -> +6/7 ≈ 0.8571 -> bullish (1.0)
    # 2025-02: 5 positive, 1 neutral, 1 negative -> +4/7 ≈ 0.5714 -> bullish (1.0)
    # 2025-03: 3 positive, 2 neutral, 2 negative -> +1/7 ≈ 0.1429 -> neutral (0.5)
    # 2025-04: 2 positive, 2 neutral, 3 negative -> -1/7 ≈ -0.1429 -> neutral (0.5)
    # 2025-05: 1 positive, 1 neutral, 5 negative -> -4/7 ≈ -0.5714 -> bearish (0.0)
    # 2025-06: 0 positive, 1 neutral, 6 negative -> -6/7 ≈ -0.8571 -> bearish (0.0)
    signals_by_month = [
        ("2025-01", [1, 1, 1, 1, 1, 1, 0]),
        ("2025-02", [1, 1, 1, 1, 1, 0, -1]),
        ("2025-03", [1, 1, 1, 0, 0, -1, -1]),
        ("2025-04", [1, 1, 0, 0, -1, -1, -1]),
        ("2025-05", [1, 0, -1, -1, -1, -1, -1]),
        ("2025-06", [0, -1, -1, -1, -1, -1, -1]),
    ]
    period_values = [
        (p, {f: float(v) for f, v in zip(SEVEN_FACTORS, vals, strict=True)})
        for p, vals in signals_by_month
    ]
    cov = _ingest_and_check_coverage(
        tmp_path, market="H00922.CSI", rule=rule, period_values=period_values
    )
    assert cov["status"] == "complete"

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
    assert orig["status"] == "complete"
    assert orig["strategy_template"] == "composite_score_timing"
    assert orig["strategy_label"] == "多因子综合择时"
    assert orig["template_params"]["bullish_threshold"] == 0.5
    assert orig["template_params"]["bearish_threshold"] == -0.5
    assert len(orig["periods"]) == 6

    expected_regimes = ["bullish", "bullish", "neutral", "neutral", "bearish", "bearish"]
    expected_weights = [1.0, 1.0, 0.5, 0.5, 0.0, 0.0]
    assert [p["regime"] for p in orig["periods"]] == expected_regimes
    assert [p["target_weight"] for p in orig["periods"]] == expected_weights
    assert [p["target"] for p in orig["periods"]] == expected_weights
    for p in orig["periods"]:
        assert set(p["factor_breakdown"]) == set(SEVEN_FACTORS)
        assert all(isinstance(v, float) for v in p["factor_breakdown"].values())
        assert set(p["factor_values"]) == set(SEVEN_FACTORS)
        assert sum(p["factor_breakdown"].values()) == pytest.approx(p["composite_score"], abs=1e-9)

    # Independent review audit replays composite_score_timing identically.
    audit_ctx = {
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
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True and audited["run_id"] == "run_orig"

    # Innovation 1: raise bullish_threshold from 0.5 to 0.7 -> 2025-02 (+0.5714) shifts bullish -> neutral!
    innov = reproduction.apply(
        "reproduce",
        {**base_payload, "variant": "innovation", "parameters": {"bullish_threshold": 0.7}},
        repro_ctx,
    )
    assert innov["status"] == "complete"
    assert innov["periods"][0]["target_weight"] == 1.0
    assert innov["periods"][1]["regime"] == "neutral"
    assert innov["periods"][1]["target_weight"] == 0.5

    # Innovation 2: change neutral_weight from 0.5 to 0.3 -> 2025-03 diverges!
    innov_nw = reproduction.apply(
        "reproduce",
        {**base_payload, "variant": "innovation", "parameters": {"neutral_weight": 0.3}},
        repro_ctx,
    )
    assert innov_nw["status"] == "complete"
    assert innov_nw["periods"][2]["target_weight"] == 0.3

    # Compare original vs bullish_threshold innovation: exact first divergence date & cause.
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
    assert cmp_res["strategy_template"] == "composite_score_timing"
    assert cmp_res["strategy_label"] == "多因子综合择时"
    assert cmp_res["template_params"]["bullish_threshold"] == 0.5
    assert cmp_res["first_difference"] == "2025-02"
    assert "target_weight" in cmp_res["reason"]
    assert cmp_res["impact"][0]["period"] == "2025-02"
    assert cmp_res["impact"][0]["action_changed"] is True
    assert cmp_res["impact"][0]["values"]["target_weight"] == [1.0, 0.5]
    assert cmp_res["parameter_differences"][0]["changes"] == {"bullish_threshold": [0.5, 0.7]}


def test_composite_score_timing_fail_closed_missing_factor_and_invalid_thresholds(tmp_path):
    """Missing factor values or bearish_threshold >= bullish_threshold MUST fail closed (blocked)."""
    equal_weights = {f: round(1.0 / 7.0, 12) for f in SEVEN_FACTORS}
    rule = {
        "strategy": "composite_score_timing",
        "strategy_params": {
            "bullish_threshold": 0.5,
            "bearish_threshold": -0.5,
            "factor_weights": equal_weights,
        },
        "market": "H00922.CSI",
        "fields": list(SEVEN_FACTORS),
        "end_month": "2025-03",
        "months": 3,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    # 1. Missing 1 factor in 2025-02 -> coverage is partial -> reproduction MUST return blocked (never fabricate!).
    period_values = [
        ("2025-01", {f: 1.0 for f in SEVEN_FACTORS}),
        ("2025-02", {f: (None if f == "f_crowding" else 1.0) for f in SEVEN_FACTORS}),
        ("2025-03", {f: 1.0 for f in SEVEN_FACTORS}),
    ]
    partial_cov = _ingest_and_check_coverage(
        tmp_path / "missing_factor", market="H00922.CSI", rule=rule, period_values=period_values
    )
    assert partial_cov["status"] == "partial"

    base_payload = {
        "coverage_id": "cov1",
        "assignment_id": "asgn1",
        "variant": "original",
        "parameters": {},
        "tolerance": {"absolute": 0, "relative": 0},
        "sample_use": "holdout",
    }
    blocked = reproduction.apply("reproduce", base_payload, _make_repro_context(partial_cov))
    assert blocked["status"] == "blocked"
    assert blocked["periods"] == []
    assert blocked["gaps"] and "f_crowding" in blocked["gaps"][0]["blocked"]

    # 2. Invalid thresholds (bearish_threshold >= bullish_threshold) via innovation -> blocked!
    complete_cov = _ingest_and_check_coverage(
        tmp_path / "complete_factor",
        market="H00922.CSI",
        rule=rule,
        period_values=[
            ("2025-01", {f: 1.0 for f in SEVEN_FACTORS}),
            ("2025-02", {f: 0.0 for f in SEVEN_FACTORS}),
            ("2025-03", {f: -1.0 for f in SEVEN_FACTORS}),
        ],
    )
    assert complete_cov["status"] == "complete"
    blocked_th = reproduction.apply(
        "reproduce",
        {**base_payload, "variant": "innovation", "parameters": {"bullish_threshold": -0.5}},
        _make_repro_context(complete_cov),
    )
    assert blocked_th["status"] == "blocked"
    assert blocked_th["periods"] == []
    assert "bearish_threshold < bullish_threshold" in blocked_th["gaps"][0]["blocked"]

    # 3. Direct invalid thresholds in rule -> blocked in both evidence and reproduction!
    bad_rule = {
        **rule,
        "strategy_params": {
            **rule["strategy_params"],
            "bullish_threshold": -0.5,
            "bearish_threshold": 0.5,
        },
    }
    page_text = "国泰海通多因子综合得分月度择时模型面向H00922.CSI，月末打分下期执行。"
    bad_doc = {
        "source_id": "upload:" + "2" * 64,
        "version": "2" * 64,
        "page_count": 1,
        "pages": [{"page": 1, "text": page_text}],
    }
    ev_bad = _run_evidence_confirm(
        bad_doc,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页",
                "quote": page_text,
                "rule": "非法阈值",
                "key": True,
                "data_rule": bad_rule,
            }
        ],
    )
    assert ev_bad["status"] == "partial" and not ev_bad.get("data_rule")

    # 4. Page-level negation/invalidation in another page MUST fail closed in evidence!
    negated_doc = {
        "source_id": "upload:" + "3" * 64,
        "version": "3" * 64,
        "page_count": 2,
        "pages": [
            {"page": 1, "text": page_text},
            {"page": 2, "text": "修订说明：上述多因子择时模型已失效，不再使用综合得分规则。"},
        ],
    }
    ev_neg = _run_evidence_confirm(
        negated_doc,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页",
                "quote": page_text,
                "rule": "7因子择时",
                "key": True,
                "data_rule": rule,
            },
            {
                "kind": "footnote",
                "page": 2,
                "locator": "第2页",
                "quote": "修订说明",
                "rule": "修订说明",
                "key": False,
            },
        ],
    )
    assert ev_neg["status"] == "partial" and not ev_neg.get("data_rule")


def test_sector_rotation_top_k_zhaoshang_6_sector_top3_tiebreak_cash_floor_and_compare(tmp_path):
    """Zhaoshang 6-sector Top-3 equal-weight rotation: tie-break, min_score cash floor, innovation top_k & compare."""
    rule = {
        "strategy": "sector_rotation_top_k",
        "strategy_params": {
            "top_k": 3,
            "universe_fields": list(SIX_SECTORS),
            "min_score": 0.2,
        },
        "market": "SW1.CN",
        "fields": list(SIX_SECTORS),
        "end_month": "2025-04",
        "months": 4,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }

    # Verify M2 evidence confirmation accepts affirmative Zhaoshang sector rotation rule.
    page_text = (
        "招商证券预期共振行业轮动模型：面向SW1.CN行业池，每月月末对6个行业打分排序，"
        "选取Top-3行业等权配置，得分低于0.2的槽位保持现金不强行配置，下期执行。"
    )
    doc = {
        "source_id": "upload:" + "4" * 64,
        "version": "4" * 64,
        "page_count": 1,
        "pages": [{"page": 1, "text": page_text}],
    }
    verified = _run_evidence_confirm(
        doc,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页模型规则",
                "quote": page_text,
                "rule": "预期共振Top-3行业轮动",
                "key": True,
                "data_rule": rule,
            }
        ],
    )
    assert verified["status"] == "complete"
    assert verified["data_rule"] == rule

    # 4 monthly periods testing clear ranking, deterministic tie-break, partial cash floor, and full cash:
    # 2025-01: Clear Top-3 -> tech (0.9), bank (0.8), energy (0.7) -> 1/3 each, target_weight=1.0
    # 2025-02: Tie at 0.8 across consumer, bank, utility, energy -> alphabetical tie-break selects:
    #          sector_bank, sector_consumer, sector_energy (NOT sector_utility!) -> target_weight=1.0
    # 2025-03: Only 2 sectors >= min_score (0.2): pharma (0.6), utility (0.3), others < 0.2 ->
    #          2 selected at 1/3 each, target_weight=2/3, cash_weight=1/3!
    # 2025-04: All 6 sectors < 0.2 -> 0 selected, sector_weights={}, target_weight=0.0, cash_weight=1.0!
    period_values = [
        (
            "2025-01",
            {
                "sector_bank": 0.8,
                "sector_energy": 0.7,
                "sector_tech": 0.9,
                "sector_consumer": 0.4,
                "sector_pharma": 0.3,
                "sector_utility": 0.1,
            },
        ),
        (
            "2025-02",
            {
                "sector_utility": 0.8,
                "sector_energy": 0.8,
                "sector_consumer": 0.8,
                "sector_bank": 0.8,
                "sector_tech": 0.5,
                "sector_pharma": 0.4,
            },
        ),
        (
            "2025-03",
            {
                "sector_bank": 0.1,
                "sector_energy": 0.05,
                "sector_tech": -0.1,
                "sector_consumer": 0.15,
                "sector_pharma": 0.6,
                "sector_utility": 0.3,
            },
        ),
        (
            "2025-04",
            {
                "sector_bank": -0.2,
                "sector_energy": -0.1,
                "sector_tech": 0.0,
                "sector_consumer": 0.1,
                "sector_pharma": 0.19,
                "sector_utility": -0.3,
            },
        ),
    ]
    cov = _ingest_and_check_coverage(
        tmp_path, market="SW1.CN", rule=rule, period_values=period_values
    )
    assert cov["status"] == "complete"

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
    assert orig["status"] == "complete"
    assert orig["strategy_template"] == "sector_rotation_top_k"
    assert orig["strategy_label"] == "行业轮动 Top-K"
    assert orig["template_params"]["top_k"] == 3
    assert orig["template_params"]["min_score"] == 0.2

    p1, p2, p3, p4 = orig["periods"]
    # 2025-01: Top-3 clear ranking
    assert p1["selected_sectors"] == ["sector_tech", "sector_bank", "sector_energy"]
    assert p1["target_weight"] == pytest.approx(1.0)
    assert p1["cash_weight"] == pytest.approx(0.0)
    assert all(w == pytest.approx(1.0 / 3.0) for w in p1["sector_weights"].values())

    # 2025-02: Deterministic alphabetical tie-break on 4-way 0.8 tie
    assert p2["selected_sectors"] == ["sector_bank", "sector_consumer", "sector_energy"]
    assert "sector_utility" not in p2["sector_weights"]

    # 2025-03: min_score cash floor -> 2/3 invested, 1/3 cash
    assert p3["selected_sectors"] == ["sector_pharma", "sector_utility"]
    assert p3["target_weight"] == pytest.approx(2.0 / 3.0)
    assert p3["cash_weight"] == pytest.approx(1.0 / 3.0)
    assert p3["sector_weights"] == {
        "sector_pharma": pytest.approx(1.0 / 3.0),
        "sector_utility": pytest.approx(1.0 / 3.0),
    }

    # 2025-04: All below min_score -> 100% cash
    assert p4["selected_sectors"] == []
    assert p4["sector_weights"] == {}
    assert p4["target_weight"] == 0.0
    assert p4["cash_weight"] == 1.0
    assert p4["triggered"] is False

    # Innovation: change top_k from 3 to 2 -> immediate sector_weights divergence in 2025-01!
    innov_k2 = reproduction.apply(
        "reproduce",
        {**base_payload, "variant": "innovation", "parameters": {"top_k": 2}},
        repro_ctx,
    )
    assert innov_k2["status"] == "complete"
    assert innov_k2["periods"][0]["selected_sectors"] == ["sector_tech", "sector_bank"]
    assert innov_k2["periods"][0]["sector_weights"] == {"sector_tech": 0.5, "sector_bank": 0.5}
    # In 2025-03, Top-2 both exceed min_score -> target_weight=1.0 vs 2/3!
    assert innov_k2["periods"][2]["target_weight"] == pytest.approx(1.0)

    # Innovation: remove min_score floor (None) -> first divergence at 2025-03!
    innov_no_floor = reproduction.apply(
        "reproduce",
        {**base_payload, "variant": "innovation", "parameters": {"min_score": None}},
        repro_ctx,
    )
    assert innov_no_floor["status"] == "complete"
    assert innov_no_floor["periods"][0]["sector_weights"] == p1["sector_weights"]
    assert innov_no_floor["periods"][2]["target_weight"] == pytest.approx(1.0)

    cmp_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_k3",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": orig,
            },
            {
                "id": "run_k2",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": innov_k2,
            },
            {
                "id": "run_no_floor",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": innov_no_floor,
            },
        ],
    }
    cmp_k = reproduction.apply("compare", {"run_ids": ["run_k3", "run_k2"]}, cmp_ctx)
    assert cmp_k["strategy_template"] == "sector_rotation_top_k"
    assert cmp_k["strategy_label"] == "行业轮动 Top-K"
    assert cmp_k["first_difference"] == "2025-01"
    assert "sector_weights" in cmp_k["reason"]
    assert cmp_k["impact"][0]["action_changed"] is True
    assert cmp_k["parameter_differences"][0]["changes"] == {"top_k": [3, 2]}

    cmp_floor = reproduction.apply("compare", {"run_ids": ["run_k3", "run_no_floor"]}, cmp_ctx)
    assert cmp_floor["first_difference"] == "2025-03"
    assert "sector_weights" in cmp_floor["reason"]
    assert "target_weight" in cmp_floor["reason"]
    assert cmp_floor["parameter_differences"][0]["changes"] == {"min_score": [0.2, None]}


def test_sector_rotation_top_k_fail_closed_missing_sector_invalid_top_k_and_negation(tmp_path):
    """Missing sector data, top_k < 1, top_k > universe, or negated rules MUST fail closed."""
    rule = {
        "strategy": "sector_rotation_top_k",
        "strategy_params": {
            "top_k": 3,
            "universe_fields": list(SIX_SECTORS),
            "min_score": 0.0,
        },
        "market": "SW1.CN",
        "fields": list(SIX_SECTORS),
        "end_month": "2025-02",
        "months": 2,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }

    # 1. Missing sector score in 2025-02 -> partial coverage -> reproduction returns blocked!
    partial_cov = _ingest_and_check_coverage(
        tmp_path / "missing_sector",
        market="SW1.CN",
        rule=rule,
        period_values=[
            ("2025-01", {s: 0.5 for s in SIX_SECTORS}),
            ("2025-02", {s: (None if s == "sector_pharma" else 0.5) for s in SIX_SECTORS}),
        ],
    )
    assert partial_cov["status"] == "partial"

    base_payload = {
        "coverage_id": "cov1",
        "assignment_id": "asgn1",
        "variant": "original",
        "parameters": {},
        "tolerance": {"absolute": 0, "relative": 0},
        "sample_use": "holdout",
    }
    blocked_missing = reproduction.apply(
        "reproduce", base_payload, _make_repro_context(partial_cov)
    )
    assert blocked_missing["status"] == "blocked"
    assert blocked_missing["periods"] == []
    assert "sector_pharma" in blocked_missing["gaps"][0]["blocked"]

    # 2. Invalid top_k < 1 and top_k > len(universe_fields) -> blocked!
    complete_cov = _ingest_and_check_coverage(
        tmp_path / "complete_sector",
        market="SW1.CN",
        rule=rule,
        period_values=[
            ("2025-01", {s: 0.5 for s in SIX_SECTORS}),
            ("2025-02", {s: 0.6 for s in SIX_SECTORS}),
        ],
    )
    for bad_k in (0, -2, 7):
        blocked_k = reproduction.apply(
            "reproduce",
            {**base_payload, "variant": "innovation", "parameters": {"top_k": bad_k}},
            _make_repro_context(complete_cov),
        )
        assert blocked_k["status"] == "blocked" and blocked_k["periods"] == []

    # 3. Negated / contradictory sector rotation clause in full page -> evidence fails closed!
    neg_doc = {
        "source_id": "upload:" + "5" * 64,
        "version": "5" * 64,
        "page_count": 2,
        "pages": [
            {
                "page": 1,
                "text": "招商证券预期共振行业轮动模型：面向SW1.CN每月月末选取Top-3行业等权配置，下期执行。",
            },
            {
                "page": 2,
                "text": "勘误声明：该行业轮动模型改为非等权加权，且上述规则已作废。",
            },
        ],
    }
    ev_neg = _run_evidence_confirm(
        neg_doc,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第1页",
                "quote": "招商证券预期共振行业轮动模型：面向SW1.CN每月月末选取Top-3行业等权配置，下期执行。",
                "rule": "行业轮动",
                "key": True,
                "data_rule": rule,
            },
            {
                "kind": "footnote",
                "page": 2,
                "locator": "第2页",
                "quote": "勘误声明",
                "rule": "勘误",
                "key": False,
            },
        ],
    )
    assert ev_neg["status"] == "partial" and not ev_neg.get("data_rule")


def test_migration_across_markets_and_pb_reduction_innovation_regression(tmp_path):
    """Verify migration mode for Phase-2 template and PB reduction innovation + exact PB preservation."""
    # 1. Composite score timing migration from H00922.CSI -> HSSCSOY.
    rule = {
        "strategy": "composite_score_timing",
        "strategy_params": {
            "bullish_threshold": 0.4,
            "bearish_threshold": -0.4,
            "score_field": "composite_score",
        },
        "market": "H00922.CSI",
        "fields": ["composite_score"],
        "end_month": "2025-03",
        "months": 3,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    orig_cov = _ingest_and_check_coverage(
        tmp_path / "mig_store",
        market="H00922.CSI",
        rule=rule,
        period_values=[
            ("2025-01", {"composite_score": 0.6}),
            ("2025-02", {"composite_score": 0.1}),
            ("2025-03", {"composite_score": -0.6}),
        ],
        source_id="src_cn",
        role="original",
    )
    mig_cov = _ingest_and_check_coverage(
        tmp_path / "mig_store",
        market="H00922.CSI",
        rule=rule,
        period_values=[
            ("2025-01", {"composite_score": 0.6}),
            ("2025-02", {"composite_score": 0.5}),  # Diverges here: bullish (1.0) vs neutral (0.5)
            ("2025-03", {"composite_score": -0.6}),
        ],
        source_id="src_hk",
        role="target",
        target_market="HSSCSOY",
    )
    orig_run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(orig_cov),
    )
    mig_run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "migration",
            "parameters": {"market": "HSSCSOY"},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(mig_cov),
    )
    assert orig_run["status"] == "complete" and mig_run["status"] == "complete"
    assert mig_run["source_market"] == "H00922.CSI"
    assert mig_run["target_market"] == "HSSCSOY"
    assert mig_run["input_market"] == "HSSCSOY"

    # Using original coverage for migration run MUST fail closed (blocked)!
    mismatched_mig = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "migration",
            "parameters": {"market": "HSSCSOY"},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(orig_cov),
    )
    assert mismatched_mig["status"] == "blocked"

    # 2. PB(LF) 60m regression: bit-for-bit identical original + reduction innovation override.
    pb_periods = _periods(2020, 1, 60)
    pb_rule = {
        "strategy": reproduction.RULE,
        "market": "H00922.CSI",
        "fields": ["pb"],
        "end_month": "2024-12",
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    pb_values = [
        (p, {"pb": round(1.0 + (48 if idx == 59 else idx + 1 + (idx >= 47)) / 100.0, 4)})
        for idx, p in enumerate(pb_periods)
    ]
    pb_cov = _ingest_and_check_coverage(
        tmp_path / "pb_store",
        market="H00922.CSI",
        rule=pb_rule,
        period_values=pb_values,
        source_id="pb_src",
    )
    pb_ctx = _make_repro_context(pb_cov)
    pb_orig = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        pb_ctx,
    )
    assert pb_orig["status"] == "complete"
    assert pb_orig["strategy_template"] == "pb_lf_60_inclusive_full"
    assert pb_orig["strategy_label"] == "PB 分位择时"
    assert pb_orig["periods"][-1]["percentile"] == 0.8
    assert pb_orig["periods"][-1]["target"] == 0.8
    assert set(pb_orig["periods"][-1]) == {
        "period",
        "window_start",
        "cutoff",
        "version",
        "pb",
        "rank",
        "percentile",
        "triggered",
        "target",
        "effective",
    }

    pb_red = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "innovation",
            "parameters": {"reduction": 0.35},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        pb_ctx,
    )
    assert pb_red["status"] == "complete"
    assert pb_red["periods"][-1]["target"] == pytest.approx(0.65)

    # Multi-parameter innovation override must be rejected (422).
    with pytest.raises(StoreError) as exc_info:
        reproduction.apply(
            "reproduce",
            {
                "coverage_id": "cov1",
                "assignment_id": "asgn1",
                "variant": "innovation",
                "parameters": {"threshold": 0.9, "reduction": 0.3},
                "tolerance": {"absolute": 0, "relative": 0},
                "sample_use": "holdout",
            },
            pb_ctx,
        )
    assert exc_info.value.status == 422
