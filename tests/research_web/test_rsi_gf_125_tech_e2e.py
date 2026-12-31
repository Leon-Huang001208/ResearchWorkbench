"""Wave 10 Track 3 tests: GF 75-page《125个经典技术指标择时分析》rule recognition, preset recommender & 4-indicator benchmark E2E."""

from __future__ import annotations

import copy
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
    reproduction,
    review,
    strategy_templates,
)

# Authentic excerpt templates modeled directly on GF《125个经典技术指标择时分析》(75p, 2020-01-03).
GF_PAGE1_SUMMARY = (
    "金融工程：125 个经典技术指标择时分析。我们基于沪深 300 指数进行多空择时回测。"
    "因此，我们考虑 5 日换仓的多头仓位管理策略。"
    "风险提示：策略模型并非百分百有效，市场结构及交易行为的改变以及类似交易参与者的增多有可能使得策略失效。"
)
GF_MFI_EXCERPT = (
    "指标名称 MFI，指标描述 N=14，MFI=100-100/(1+MF_POS/MF_NEG)。"
    "MFI 指标的计算与 RSI 指标类似，不同的是其在上升和下跌的条件判断用的是典型价格而不是收盘价。"
    "MFI 同样可以用来判断市场的超买超卖状态。如果 MFI 上穿 80，则产生买入信号；"
    "如果 MFI 下穿 20，则产生卖出信号。"
)
GF_RSI_EXCERPT = (
    "指标名称 RSI，相对强弱指标反映一段时间内平均收益与平均亏损的对比。"
    "通常认为当 RSI 大于 70，市场处于强势上涨甚至达到超买的状态；"
    "当 RSI 小于 30，市场处于强势下跌甚至达到超卖的状态。"
    "当 RSI 超过 70 又下穿 70 时认为市场回落，当 RSI 下穿 30 后反弹产生买入信号。"
)
GF_MACD_EXCERPT = (
    "指标名称 MACD，指标描述 N1=20，N2=40，N3=5，MACD_HISTOGRAM=MACD-MACD_SIGNAL。"
    "MACD 指标衡量快速均线与慢速均线的差值，利用 MACD 柱状线上穿/下穿零轴"
    "（即 DIF 上穿 DEA 金叉死叉、MACD 上穿/下穿其信号线）来构造交易信号。"
)
GF_MA_EXCERPT = (
    "指标名称 MA，指标描述 N=5，20，MA=MA(CLOSE,N)。"
    "按 MA20 与 MA60 双均线偏离构建择时模型，用短期简单移动平均线上穿/下穿长期简单移动平均线"
    "来产生买入/卖出信号。"
)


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
        "source_id": "upload:" + "f" * 64,
        "version": "f" * 64,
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
                "reason": "与 75 页广发研报原文一致",
            },
            ctx,
        )
        ctx["records"].append(
            {"id": f"ver-{item['id']}", "action": "verify", "mode": "real", "result": latest}
        )
    return latest


def _make_repro_context(cov_result: dict, *, owner: str = "alice") -> dict:
    src = {"source_id": "upload:" + "f" * 64, "version": "f" * 64}
    return {
        "owner": owner,
        "actor": owner,
        "mode": "real",
        "draft": {"source": src, "as_of": "2026-12-30"},
        "records": [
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
        ],
        "now": "2026-12-30T10:00:00+00:00",
    }


def _ingest_and_check_coverage(
    store_root: Path,
    *,
    market: str,
    rule: dict,
    period_values: list[tuple[str, dict[str, float | None]]],
    source_id: str = "gf_125_tech_src",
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
        source_origin="gf_125_tech_e2e_test",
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
    source = {"source_id": "upload:" + "f" * 64, "version": "f" * 64}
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


@pytest.mark.parametrize(
    ("indicator", "excerpt", "locator", "rule_title", "expected_mode", "expected_threshold"),
    [
        ("mfi_14", GF_MFI_EXCERPT, "第68页MFI", "MFI(14) 资金流量指标择时", "threshold", 20.0),
        ("rsi_14", GF_RSI_EXCERPT, "第60页RSI", "RSI(14) 相对强弱指标择时", "threshold", 70.0),
        ("macd_hist", GF_MACD_EXCERPT, "第51页MACD", "MACD 柱状线零轴金叉死叉", "sign", 0.0),
        ("ma_spread", GF_MA_EXCERPT, "第46页MA", "MA20/MA60 双均线偏离择时", "sign", 0.0),
    ],
)
def test_gf_125_authentic_chinese_rules_confirmed_and_preset_suggested(
    indicator: str,
    excerpt: str,
    locator: str,
    rule_title: str,
    expected_mode: str,
    expected_threshold: float,
):
    """Authentic GF 125-indicators Chinese excerpts confirm cleanly & recommend the right preset."""
    rule = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": indicator},
        "market": "000300.SH",
        "fields": [indicator],
        "end_month": "2025-12",
        "months": 12,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    pages = [
        {"page": 1, "text": GF_PAGE1_SUMMARY},
        {"page": 2, "text": excerpt},
    ]
    items = [
        {
            "kind": "overview",
            "page": 1,
            "locator": "第1页摘要",
            "quote": GF_PAGE1_SUMMARY,
            "rule": "沪深300技术指标择时框架",
            "key": False,
        },
        {
            "kind": "rule",
            "page": 2,
            "locator": locator,
            "quote": excerpt,
            "rule": rule_title,
            "key": True,
            "data_rule": rule,
        },
    ]
    verified = _run_evidence_confirm(pages, items)
    assert verified["status"] == "complete", verified["gaps"]
    assert verified["data_rule"] == rule

    # Test preset suggestion WITHOUT relying on data_rule (pure text recognition + cross-mention resilience)
    items_without_rule = copy.deepcopy(verified["items"])
    for it in items_without_rule:
        it.pop("data_rule", None)
    snapshot = copy.deepcopy(items_without_rule)

    preset = evidence.suggest_technical_indicator_preset(items_without_rule)
    assert items_without_rule == snapshot  # pure read-only guarantee
    assert preset is not None
    assert preset["indicator"] == indicator
    assert preset["mode"] == expected_mode
    assert preset["threshold"] == expected_threshold
    assert preset["bullish_weight"] == 1.0
    assert preset["bearish_weight"] == 0.0
    assert isinstance(preset["matched_item_ids"], list) and len(preset["matched_item_ids"]) >= 1
    assert verified["items"][1]["id"] in preset["matched_item_ids"]
    assert isinstance(preset["rationale"], str) and preset["rationale"].strip()
    assert preset["strategy_params"]["indicator"] == indicator


def test_gf_125_real_invalidation_still_fails_closed():
    """Explicit strategy invalidation or same-day execution still fails closed despite disclaimer carve-out."""
    rule = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "rsi_14"},
        "market": "000300.SH",
        "fields": ["rsi_14"],
        "end_month": "2025-12",
        "months": 12,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    invalidated_pages = [
        {"page": 1, "text": GF_PAGE1_SUMMARY},
        {"page": 2, "text": GF_RSI_EXCERPT + " 修订说明：上述相对强弱指标择时策略已失效。"},
    ]
    verified = _run_evidence_confirm(
        invalidated_pages,
        [
            {
                "kind": "overview",
                "page": 1,
                "locator": "第1页",
                "quote": GF_PAGE1_SUMMARY,
                "rule": "摘要",
                "key": False,
            },
            {
                "kind": "rule",
                "page": 2,
                "locator": "第2页RSI",
                "quote": GF_RSI_EXCERPT,
                "rule": "RSI规则",
                "key": True,
                "data_rule": rule,
            },
        ],
    )
    assert verified["status"] == "partial"
    assert not verified.get("data_rule")


def test_suggest_technical_indicator_preset_negative_cases_return_none():
    """Empty, unconfirmed, non-tech (PB/macro/crowding), and negated items return None honestly."""
    assert evidence.suggest_technical_indicator_preset([]) is None

    # Pending / rejected / uncertain technical items must NOT be recommended.
    unconfirmed = [
        {
            "id": "i1",
            "quote": GF_MFI_EXCERPT,
            "rule": "MFI(14) 择时",
            "verification": {"decision": "pending"},
        },
        {
            "id": "i2",
            "quote": GF_MACD_EXCERPT,
            "rule": "MACD 柱状线择时",
            "verification": {"decision": "rejected"},
        },
        {
            "id": "i3",
            "quote": GF_RSI_EXCERPT,
            "rule": "RSI 择时",
            "verification": {"decision": "uncertain"},
        },
    ]
    assert evidence.suggest_technical_indicator_preset(unconfirmed) is None

    # Confirmed non-technical PB / macro / fund crowding rules must return None (never fabricate!).
    non_tech = [
        {
            "id": "pb1",
            "quote": "面向中证红利(H00922.CSI)按近60个月PB(LF)分位达到80%时下期减仓20个百分点。",
            "rule": "估值分位择时",
            "verification": {"decision": "confirmed"},
        },
        {
            "id": "macro1",
            "quote": "宏观维度跟踪CPI同比与1年期国债到期收益率的近60个月历史分位。",
            "rule": "宏观维度",
            "verification": {"decision": "confirmed"},
        },
        {
            "id": "overview1",
            "quote": GF_PAGE1_SUMMARY,
            "rule": "研报摘要",
            "verification": {"decision": "confirmed"},
        },
    ]
    assert evidence.suggest_technical_indicator_preset(non_tech) is None

    # Confirmed but explicitly invalidated technical item must return None.
    negated = [
        {
            "id": "neg1",
            "quote": "该MACD柱状线择时策略已失效，不再使用DIF上穿DEA信号。",
            "rule": "已废止MACD规则",
            "verification": {"decision": "confirmed"},
        }
    ]
    assert evidence.suggest_technical_indicator_preset(negated) is None


def test_benchmark_technical_indicators_ranking_zero_lookahead_and_immutability():
    """4-indicator benchmark ranks by sharpe_zero_rf, obeys strict zero-lookahead, and never mutates inputs."""
    periods = _periods(2024, 1, 12)
    # Monthly returns for return months 2024-02 .. 2024-12 (11 return months).
    # Signal at month t determines weight applied to index_return[t+1].
    idx_rets = {
        "2024-02": 0.04,
        "2024-03": -0.06,
        "2024-04": 0.05,
        "2024-05": -0.05,
        "2024-06": 0.03,
        "2024-07": 0.04,
        "2024-08": -0.07,
        "2024-09": 0.06,
        "2024-10": -0.04,
        "2024-11": 0.05,
        "2024-12": 0.03,
    }
    # macd_hist predicts next-month direction perfectly (>0 before up months, <=0 before down months) -> Rank #1
    macd_vals = [0.2, -0.3, 0.25, -0.15, 0.1, 0.3, -0.4, 0.5, -0.2, 0.22, 0.18, 0.1]
    # ma_spread catches most moves -> Rank #2
    ma_vals = [0.03, -0.02, 0.04, 0.01, 0.02, 0.03, -0.03, 0.05, -0.01, 0.02, 0.01, 0.02]
    # mfi_14 stays > 20 except one dip -> almost buy-and-hold
    mfi_vals = [55.0, 52.0, 58.0, 48.0, 60.0, 62.0, 18.0, 50.0, 54.0, 61.0, 65.0, 60.0]
    # rsi_14 inversely positioned (high before drops, low before rallies) -> weakest
    rsi_vals = [25.0, 75.0, 28.0, 72.0, 22.0, 24.0, 78.0, 26.0, 74.0, 29.0, 25.0, 50.0]

    series = {
        "mfi_14": dict(zip(periods, mfi_vals, strict=True)),
        "rsi_14": dict(zip(periods, rsi_vals, strict=True)),
        "macd_hist": dict(zip(periods, macd_vals, strict=True)),
        "ma_spread": dict(zip(periods, ma_vals, strict=True)),
    }
    series_snapshot = copy.deepcopy(series)
    periods_snapshot = list(periods)
    rets_snapshot = copy.deepcopy(idx_rets)

    bench = strategy_templates.benchmark_technical_indicators(
        series, periods, index_returns=idx_rets
    )
    assert series == series_snapshot
    assert periods == periods_snapshot
    assert idx_rets == rets_snapshot

    assert bench["eligible_count"] == 4
    assert bench["ineligible_indicators"] == []
    assert bench["best_indicator"] == "macd_hist"
    assert bench["ranked_indicators"][0] == "macd_hist"
    assert bench["ranked_indicators"][-1] == "rsi_14"
    assert bench["benchmark_summary"]["best_indicator"] == "macd_hist"
    assert len(bench["benchmark_summary"]["ranking"]) == 4

    # Check strictly non-increasing sharpe_zero_rf order across eligible entries
    sharpes = [item["sharpe_zero_rf"] for item in bench["indicators"]]
    assert all(s is not None and math.isfinite(s) for s in sharpes)
    assert sharpes == sorted(sharpes, reverse=True)

    # Verify required performance metric keys on every eligible indicator
    required_keys = {
        "cumulative_return",
        "cagr",
        "annual_volatility",
        "max_drawdown",
        "drawdown_reduction_pct",
        "sharpe_zero_rf",
        "avg_weight",
        "active_months",
    }
    for ind in strategy_templates.TECH_INDICATORS:
        row = bench["by_indicator"][ind]
        assert row["eligible"] is True
        assert required_keys <= set(row)
        assert row["active_months"] == 11

    # macd_hist dodges every negative month -> max_drawdown == 0.0 and drawdown_reduction_pct == 1.0
    macd_row = bench["by_indicator"]["macd_hist"]
    assert macd_row["max_drawdown"] == 0.0
    assert macd_row["drawdown_reduction_pct"] == 1.0
    assert macd_row["cumulative_return"] > bench["by_indicator"]["rsi_14"]["cumulative_return"]

    # Zero-lookahead perturbation proof:
    # Perturb future month `2024-09` (index 8) indicator & return violently.
    # All signals before `2024-09` AND the entire prefix benchmark up to `2024-08` must be bit-identical.
    perturbed_series = copy.deepcopy(series)
    perturbed_series["macd_hist"]["2024-09"] = 99.0
    perturbed_series["mfi_14"]["2024-09"] = 5.0
    perturbed_rets = {**idx_rets, "2024-09": -0.45, "2024-10": 0.80}

    bench_prefix_orig = strategy_templates.benchmark_technical_indicators(
        series, periods[:8], index_returns=idx_rets
    )
    bench_prefix_pert = strategy_templates.benchmark_technical_indicators(
        perturbed_series, periods[:8], index_returns=perturbed_rets
    )
    for ind in strategy_templates.TECH_INDICATORS:
        orig_row = bench_prefix_orig["by_indicator"][ind]
        pert_row = bench_prefix_pert["by_indicator"][ind]
        assert orig_row["periods"] == pert_row["periods"]
        for metric in (
            "cumulative_return",
            "cagr",
            "annual_volatility",
            "max_drawdown",
            "sharpe_zero_rf",
            "avg_weight",
        ):
            assert orig_row[metric] == pert_row[metric]

    # Even in the full run, perturbing `macd_hist["2024-09"]` must NEVER alter weights for months < 2024-09.
    bench_full_pert = strategy_templates.benchmark_technical_indicators(
        perturbed_series, periods, index_returns=idx_rets
    )
    orig_macd_weights = [p["target_weight"] for p in bench["by_indicator"]["macd_hist"]["periods"]]
    pert_macd_weights = [
        p["target_weight"] for p in bench_full_pert["by_indicator"]["macd_hist"]["periods"]
    ]
    assert orig_macd_weights[:8] == pert_macd_weights[:8]
    assert orig_macd_weights[8] == 0.0 and pert_macd_weights[8] == 1.0


def test_benchmark_partial_missingness_staggered_warmup_and_fail_closed():
    """Missing indicators, internal gaps, NaN values, and invalid presets mark eligible=False honestly."""
    periods = _periods(2024, 1, 8)
    idx_rets = {p: (0.02 if i % 2 == 0 else -0.01) for i, p in enumerate(periods[1:])}

    # Case 1: Only mfi_14 (late start mimicking HSSCSOY OHLCV warm-up) and macd_hist available;
    # rsi_14 missing completely; ma_spread has an internal gap (2024-04 missing -> fail closed!).
    series_partial = {
        "mfi_14": {
            p: 55.0 for p in periods[3:]
        },  # 5 months warm-up later -> 4 return months, valid
        "macd_hist": {p: (0.1 if i % 2 == 0 else -0.1) for i, p in enumerate(periods)},
        # rsi_14 omitted completely
        "ma_spread": {
            "2024-01": 0.02,
            "2024-02": 0.01,
            "2024-03": -0.01,
            # 2024-04 missing -> internal gap!
            "2024-05": 0.02,
            "2024-06": 0.03,
            "2024-07": 0.01,
            "2024-08": -0.02,
        },
    }
    bench = strategy_templates.benchmark_technical_indicators(
        series_partial, periods, index_returns=idx_rets
    )
    assert bench["eligible_count"] == 2
    assert set(bench["ranked_indicators"]) == {"mfi_14", "macd_hist"}
    assert set(bench["ineligible_indicators"]) == {"rsi_14", "ma_spread"}
    assert bench["by_indicator"]["mfi_14"]["eligible"] is True
    assert bench["by_indicator"]["mfi_14"]["active_months"] == 4
    assert bench["by_indicator"]["macd_hist"]["eligible"] is True
    assert bench["by_indicator"]["macd_hist"]["active_months"] == 7
    assert bench["by_indicator"]["rsi_14"]["eligible"] is False
    assert bench["by_indicator"]["rsi_14"]["rank"] is None
    assert bench["by_indicator"]["ma_spread"]["eligible"] is False
    assert "缺口" in bench["by_indicator"]["ma_spread"]["reason"]

    # Case 2: Non-finite NaN value & invalid custom preset -> fail closed for affected indicators only.
    series_nan = {
        "mfi_14": {p: (math.nan if i == 2 else 50.0) for i, p in enumerate(periods)},
        "rsi_14": {p: 45.0 for p in periods},
        "macd_hist": {p: 0.1 for p in periods},
    }
    bench_nan = strategy_templates.benchmark_technical_indicators(
        series_nan,
        periods,
        index_returns=idx_rets,
        presets={"rsi_14": {"lower_threshold": 80.0, "upper_threshold": 20.0}},
    )
    assert bench_nan["by_indicator"]["mfi_14"]["eligible"] is False
    assert bench_nan["by_indicator"]["rsi_14"]["eligible"] is False
    assert bench_nan["by_indicator"]["macd_hist"]["eligible"] is True
    assert bench_nan["best_indicator"] == "macd_hist"

    # Case 3: No indicators available at all -> best_indicator is None, never fabricates.
    bench_empty = strategy_templates.benchmark_technical_indicators(
        {}, periods, index_returns=idx_rets
    )
    assert bench_empty["eligible_count"] == 0
    assert bench_empty["best_indicator"] is None
    assert bench_empty["ranked_indicators"] == []

    # Case 4: No index_returns -> signal stats reported honestly, return metrics stay None.
    bench_no_ret = strategy_templates.benchmark_technical_indicators(
        {"macd_hist": [0.1, -0.2, 0.3, 0.1, -0.1, 0.2, 0.4, -0.3]},
        periods,
        index_returns=None,
    )
    assert bench_no_ret["has_index_returns"] is False
    assert bench_no_ret["eligible_count"] == 1
    row = bench_no_ret["by_indicator"]["macd_hist"]
    assert row["eligible"] is True
    assert row["active_months"] == 8
    assert row["avg_weight"] == round(5 / 8, 6)
    assert row["sharpe_zero_rf"] is None
    assert row["cumulative_return"] is None


def test_full_m2_to_m3_reproduction_roundtrip_and_benchmark_parity(tmp_path):
    """Full M2->M3 roundtrip: GF evidence -> preset recommender -> ingest -> coverage -> reproduce -> review -> benchmark parity."""
    periods = _periods(2025, 1, 8)
    # 1. M2: Confirm authentic GF 75-page MACD excerpt & recommend preset
    rule = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": "macd_hist"},
        "market": "H00922.CSI",
        "fields": ["macd_hist", "index_return"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    page_text = (
        "广发证券《125个经典技术指标择时分析》应用于中证红利(H00922.CSI)月度择时："
        + GF_MACD_EXCERPT
        + " 风险提示：市场结构变化有可能使得策略失效。"
    )
    verified = _run_evidence_confirm(
        [{"page": 1, "text": page_text}],
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "第51页MACD",
                "quote": page_text,
                "rule": "MACD 柱状线月度择时",
                "key": True,
                "data_rule": rule,
            }
        ],
    )
    assert verified["status"] == "complete"
    preset = evidence.suggest_technical_indicator_preset(verified["items"])
    assert preset is not None and preset["indicator"] == "macd_hist" and preset["mode"] == "sign"

    # 2. Ingest monthly indicator facts + index_return into SQLite store & check M2b coverage
    macd_vals = [0.22, -0.15, 0.30, 0.12, -0.25, 0.18, 0.05, -0.10]
    mfi_vals = [55.0, 18.0, 48.0, 65.0, 15.0, 52.0, 72.0, 60.0]
    rsi_vals = [62.0, 28.0, 54.0, 73.0, 25.0, 58.0, 71.0, 46.0]
    ma_vals = [0.03, -0.02, 0.04, 0.02, -0.03, 0.01, 0.02, -0.01]
    ret_vals = [0.01, 0.04, -0.05, 0.03, 0.02, -0.06, 0.04, 0.02]

    period_values = [
        (
            p,
            {
                "macd_hist": macd_vals[i],
                "mfi_14": mfi_vals[i],
                "rsi_14": rsi_vals[i],
                "ma_spread": ma_vals[i],
                "index_return": ret_vals[i],
            },
        )
        for i, p in enumerate(periods)
    ]
    cov = _ingest_and_check_coverage(
        tmp_path,
        market="H00922.CSI",
        rule=rule,
        period_values=period_values,
        bound_fields=("macd_hist", "mfi_14", "rsi_14", "ma_spread", "index_return"),
    )
    assert cov["status"] == "complete"

    # 3. M3: Reproduce with recommended strategy_params & audit independently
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
    assert run["performance"] is not None
    assert run["performance"]["return_periods"] == 7

    audit_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_macd_e2e",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": run,
            },
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True and audited["run_id"] == "run_macd_e2e"

    # 4. Verify benchmark_technical_indicators matches reproduction.compute_performance bit-for-bit!
    series_map = {
        "macd_hist": dict(zip(periods, macd_vals, strict=True)),
        "mfi_14": dict(zip(periods, mfi_vals, strict=True)),
        "rsi_14": dict(zip(periods, rsi_vals, strict=True)),
        "ma_spread": dict(zip(periods, ma_vals, strict=True)),
    }
    returns_map = dict(zip(periods, ret_vals, strict=True))
    bench = strategy_templates.benchmark_technical_indicators(
        series_map, periods, index_returns=returns_map
    )
    assert bench["eligible_count"] == 4
    macd_bench = bench["by_indicator"]["macd_hist"]
    perf = run["performance"]
    for key in (
        "cumulative_return",
        "cagr",
        "annual_volatility",
        "max_drawdown",
        "drawdown_reduction_pct",
        "sharpe_zero_rf",
    ):
        assert macd_bench[key] == perf[key], f"mismatch on {key}"
