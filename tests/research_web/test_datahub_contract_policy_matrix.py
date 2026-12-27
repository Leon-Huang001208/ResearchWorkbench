"""Exhaustive matrix tests for the declarative DataHub contract policy layer."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.research_web.datahub.contract_policy import (
    TOOL_CONTRACT_POLICIES,
    ContractViolationError,
    build_compact_catalog,
    build_fallback_guidance,
    build_mcp_instructions,
    concise_tool_schema,
    prepare_business_tool_arguments,
    validate_business_tool_arguments,
)
from app.research_web.datahub.task_contracts import TASKS

# ---------------------------------------------------------------------------
# 1. Dynamic 48-tool zero-drift invariant matrix
# ---------------------------------------------------------------------------


def test_all_registered_policies_align_with_tasks_and_pydantic_schemas() -> None:
    """Every declared policy key and referenced field must exist on TASKS schemas (zero drift)."""
    assert len(TASKS) == 48
    assert set(TOOL_CONTRACT_POLICIES) <= set(TASKS)

    for tool_name, policy in TOOL_CONTRACT_POLICIES.items():
        schema_fields = set(TASKS[tool_name].schema.model_fields) - {"request_id"}

        for alias, target in policy.field_aliases.items():
            assert target in schema_fields, f"{tool_name}: alias target {target!r} not in schema"
            assert (
                alias not in schema_fields
            ), f"{tool_name}: alias {alias!r} shadows real schema field"

        for fld in policy.list_fields:
            assert fld in schema_fields, f"{tool_name}: list_field {fld!r} not in schema"

        for fld in policy.strip_unknown_fields:
            assert (
                fld not in schema_fields
            ), f"{tool_name}: strip_unknown_field {fld!r} is a real schema field"

        for fld in policy.cn_code_fields | policy.cn_bare_code_fields | policy.cn_index_fields:
            assert fld in schema_fields, f"{tool_name}: code field {fld!r} not in schema"

        for fld, (lo, hi) in policy.numeric_bounds.items():
            assert fld in schema_fields, f"{tool_name}: numeric_bounds field {fld!r} not in schema"
            assert lo <= hi

        if policy.view_field is not None:
            assert policy.view_field in schema_fields

        for view_name, vp in policy.view_policies.items():
            for fld in vp.strip_fields | vp.require_fields:
                assert fld in schema_fields, f"{tool_name}.{view_name}: field {fld!r} not in schema"

        if policy.source_switch_rule is not None:
            assert "source" in schema_fields
            rule = policy.source_switch_rule
            for fld in (
                rule.trigger_fields | set(rule.non_default_fields) | rule.blocked_by_bool_fields
            ):
                assert (
                    fld in schema_fields
                ), f"{tool_name}.source_switch_rule: field {fld!r} not in schema"

        if policy.auto_overseas_view is not None:
            assert policy.view_field is not None
            assert "assets" in schema_fields
            for fld in policy.auto_overseas_view_blocked_fields:
                assert fld in schema_fields

        if policy.cn_index_redirect is not None:
            assert policy.cn_index_redirect in TASKS
        if policy.cn_etf_redirect is not None:
            assert policy.cn_etf_redirect in TASKS


@pytest.mark.parametrize("tool_name", sorted(TASKS))
def test_concise_tool_schema_and_noop_prepare_for_all_48_tools(tool_name: str) -> None:
    """Every single one of the 48 DataHub tools yields a valid concise schema and pure prepare copy."""
    summary = concise_tool_schema(tool_name)
    assert summary["tool_name"] == tool_name
    assert summary["domain_id"]
    assert "request_id" not in summary["required"]
    assert "request_id" not in summary["parameters"]

    original: dict[str, Any] = {}
    cleaned, applied = prepare_business_tool_arguments(tool_name, original)
    assert cleaned is not original
    assert isinstance(applied, list)


def test_concise_tool_schema_unknown_tool_returns_empty() -> None:
    assert concise_tool_schema("nonexistent_tool_xyz") == {}


# ---------------------------------------------------------------------------
# 2. Compact catalog & MCP instructions single source of truth
# ---------------------------------------------------------------------------


def test_build_compact_catalog_respects_double_serialization_budget() -> None:
    """Even huge or borderline catalogs stay far below 35% of 512 KiB."""
    max_bytes = 512 * 1024
    threshold = int(max_bytes * 0.35)

    small = build_compact_catalog({"providers": [{"id": "ok"}]}, max_response_bytes=max_bytes)
    assert small.get("catalog_compacted") is not True
    assert "business_domains" in small
    assert small["business_directory_format"] == "rwb.business_directory.v1"

    huge_raw = {
        "providers": [{"id": f"prov-{i}", "blob": "x" * 12_000} for i in range(45)],
    }
    compacted = build_compact_catalog(huge_raw, max_response_bytes=max_bytes)
    assert compacted["catalog_compacted"] is True
    assert "hint" in compacted
    assert isinstance(compacted["domains"], list) and len(compacted["domains"]) >= 1
    assert set(compacted["domains"][0].keys()) == {"id", "name", "tools"}
    all_listed_tools = {t for d in compacted["domains"] for t in d["tools"]}
    assert all_listed_tools == set(TASKS)

    encoded = json.dumps(compacted, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert len(encoded) < threshold

    # Borderline (~230 KiB) also triggers compaction safely
    borderline = {"providers": [{"id": f"p-{i}", "blob": "y" * 10_000} for i in range(20)]}
    compacted_border = build_compact_catalog(borderline, max_response_bytes=max_bytes)
    assert compacted_border["catalog_compacted"] is True


def test_build_mcp_instructions_contains_all_declared_notes() -> None:
    with_sub = build_mcp_instructions(include_subagents=True)
    without_sub = build_mcp_instructions(include_subagents=False)

    assert "spawn_research_subagent" in with_sub
    assert "spawn_research_subagent" not in without_sub
    assert "tencent_overseas" in with_sub
    assert "get_stock_risk_metrics" in with_sub
    assert "balance_sheet" in with_sub

    for policy in TOOL_CONTRACT_POLICIES.values():
        note = policy.instruction_note.strip()
        if note:
            assert note in with_sub
            assert note in without_sub


# ---------------------------------------------------------------------------
# 3. Declarative normalization rules (parity + generalization)
# ---------------------------------------------------------------------------


def test_stock_quote_scalar_alias_and_auto_overseas_view_routing() -> None:
    """get_stock_quote aliases scalar asset/symbol -> assets and auto-routes pure overseas to tencent_overseas."""
    raw = {"asset": "TSLA.US", "fields": ["price", "pe_ttm"], "refresh": True}
    cleaned, applied = prepare_business_tool_arguments("get_stock_quote", raw)
    # Input dict must NOT be mutated
    assert raw == {"asset": "TSLA.US", "fields": ["price", "pe_ttm"], "refresh": True}
    assert "alias_asset_to_assets" in applied
    assert "auto_route_view_tencent_overseas" in applied
    assert "strip_tencent_overseas_unsupported_params" in applied
    assert cleaned == {"assets": ["TSLA.US"], "view": "tencent_overseas"}
    validate_business_tool_arguments("get_stock_quote", cleaned)

    # HK batch with default snapshot auto-routes to tencent_overseas
    hk_clean, hk_applied = prepare_business_tool_arguments(
        "get_stock_quote", {"assets": ["00700.HK", "09988.HK"], "view": "snapshot"}
    )
    assert "auto_route_view_tencent_overseas" in hk_applied
    assert hk_clean == {"assets": ["00700.HK", "09988.HK"], "view": "tencent_overseas"}
    validate_business_tool_arguments("get_stock_quote", hk_clean)

    # Scalar CN symbol -> assets list + .SH suffix, stays snapshot
    cn_clean, cn_applied = prepare_business_tool_arguments(
        "get_stock_quote", {"symbol": "600519", "fields": ["price"]}
    )
    assert "alias_symbol_to_assets" in cn_applied
    assert "append_assets_sh_suffix" in cn_applied
    assert cn_clean == {"assets": ["600519.SH"], "fields": ["price"]}
    validate_business_tool_arguments("get_stock_quote", cn_clean)

    # Mixed CN + US does NOT auto-route; fails validation with overseas split hint
    mix_clean, mix_applied = prepare_business_tool_arguments(
        "get_stock_quote", {"assets": ["600519.SH", "NVDA.US"], "view": "snapshot"}
    )
    assert "auto_route_view_tencent_overseas" not in mix_applied
    with pytest.raises(ContractViolationError) as exc_mix:
        validate_business_tool_arguments("get_stock_quote", mix_clean)
    assert str(exc_mix.value) == exc_mix.value.code
    assert "view='tencent_overseas'" in exc_mix.value.message
    assert "不传 fields" in exc_mix.value.message

    # Explicit sina_source with overseas is NOT auto-routed; fails with helpful hint
    sina_clean, sina_applied = prepare_business_tool_arguments(
        "get_stock_quote", {"assets": ["00700.HK"], "view": "sina_source"}
    )
    assert "auto_route_view_tencent_overseas" not in sina_applied
    with pytest.raises(ContractViolationError) as exc_sina:
        validate_business_tool_arguments("get_stock_quote", sina_clean)
    assert "view='tencent_overseas'" in exc_sina.value.message


def test_stock_financials_cross_market_normalization() -> None:
    # Overseas US: symbol alias + strip market/source + summary -> income_statement + list periods -> int
    us_clean, us_applied = prepare_business_tool_arguments(
        "get_stock_financials",
        {
            "symbol": "NVDA.US",
            "dataset": "summary",
            "market": "US",
            "source": "openbb",
            "periods": ["2025-12-31", "2024-12-31", "2023-12-31"],
        },
    )
    assert "alias_symbol_to_asset" in us_applied
    assert "strip_financials_unknown_fields" in us_applied
    assert "map_overseas_summary_to_income_statement" in us_applied
    assert "convert_overseas_periods_list_to_int" in us_applied
    assert us_clean == {"asset": "NVDA.US", "dataset": "income_statement", "periods": 3}
    validate_business_tool_arguments("get_stock_financials", us_clean)

    # Overseas balance_sheet drops redundant statements & clamps periods > 20 -> 20
    bs_clean, bs_applied = prepare_business_tool_arguments(
        "get_stock_financials",
        {
            "asset": "AAPL.US",
            "dataset": "balance_sheet",
            "statements": ["balance_sheet"],
            "periods": [f"20{10 + i}-12-31" for i in range(25)],
        },
    )
    assert "drop_overseas_redundant_statements" in bs_applied
    assert bs_clean == {"asset": "AAPL.US", "dataset": "balance_sheet", "periods": 20}
    validate_business_tool_arguments("get_stock_financials", bs_clean)

    # CN ratios -> indicators; financial_highlights strips period/periods
    ratios_clean, ratios_applied = prepare_business_tool_arguments(
        "get_stock_financials", {"asset": "600519", "dataset": "ratios"}
    )
    assert "map_cn_ratios_to_indicators" in ratios_applied
    assert ratios_clean == {"asset": "600519.SH", "dataset": "indicators"}
    validate_business_tool_arguments("get_stock_financials", ratios_clean)

    hl_clean, hl_applied = prepare_business_tool_arguments(
        "get_stock_financials",
        {"asset": "600519.SH", "dataset": "financial_highlights", "period": "annual", "periods": 4},
    )
    assert "drop_highlights_unsupported_periods" in hl_applied
    assert hl_clean == {"asset": "600519.SH", "dataset": "financial_highlights"}
    validate_business_tool_arguments("get_stock_financials", hl_clean)

    # CN profitability/cash_flow conservative quarter-end inference across all 4 calendar buckets
    for as_of_day, expected_q in (
        ("2026-02-15", "2025-09-30"),
        ("2026-06-15", "2026-03-31"),
        ("2026-09-20", "2026-06-30"),
        ("2026-12-27", "2026-09-30"),
    ):
        q_clean, q_applied = prepare_business_tool_arguments(
            "get_stock_financials",
            {"asset": "600519.SH", "dataset": "profitability", "periods": 4, "period": "annual"},
            as_of=as_of_day,
        )
        assert "infer_cn_financial_latest_quarter" in q_applied
        assert q_clean == {
            "asset": "600519.SH",
            "dataset": "profitability",
            "periods": [expected_q],
        }
        validate_business_tool_arguments("get_stock_financials", q_clean)

    # Single ISO date string in periods/period wraps into single-element list
    wrap_clean, wrap_applied = prepare_business_tool_arguments(
        "get_stock_financials",
        {"asset": "600519.SH", "dataset": "cash_flow", "periods": "2026-06-30"},
    )
    assert "wrap_single_financial_period_list" in wrap_applied
    assert wrap_clean["periods"] == ["2026-06-30"]
    validate_business_tool_arguments("get_stock_financials", wrap_clean)


def test_stock_kline_history_and_recent_view_normalization() -> None:
    us_today = datetime.now(ZoneInfo("America/New_York")).date()
    us_start = (us_today - timedelta(days=10)).isoformat()
    us_clean, us_applied = prepare_business_tool_arguments(
        "get_stock_kline",
        {
            "symbol": "MU.US",
            "view": "history",
            "frequency": "daily",
            "adjustment": "qfq",
            "start_date": us_start,
            "begin_date": us_start,
            "end_date": us_today.isoformat(),
            "count": 80,
        },
    )
    assert "alias_symbol_to_asset" in us_applied
    assert "overseas_adjustment_none" in us_applied
    assert "drop_redundant_begin_date" in us_applied
    assert "drop_history_count" in us_applied
    assert "clamp_market_today_end_date" in us_applied
    assert us_clean["asset"] == "MU.US"
    assert us_clean["adjustment"] == "none"
    assert "begin_date" not in us_clean and "count" not in us_clean
    assert us_clean["end_date"] == (us_today - timedelta(days=1)).isoformat()
    validate_business_tool_arguments("get_stock_kline", us_clean)

    # CN tencent_qfq_recent & sina_recent strip unsupported params
    t_clean, t_applied = prepare_business_tool_arguments(
        "get_stock_kline",
        {
            "asset": "600519",
            "view": "tencent_qfq_recent",
            "count": 30,
            "adjustment": "qfq",
            "start_date": "2026-01-01",
        },
    )
    assert "strip_tencent_recent_unsupported_params" in t_applied
    assert t_clean == {"asset": "600519.SH", "view": "tencent_qfq_recent"}
    validate_business_tool_arguments("get_stock_kline", t_clean)

    s_clean, s_applied = prepare_business_tool_arguments(
        "get_stock_kline",
        {
            "asset": "600519.SH",
            "view": "sina_recent",
            "count": 20,
            "adjustment": "qfq",
            "end_date": "2026-06-01",
        },
    )
    assert "strip_sina_recent_unsupported_params" in s_applied
    assert s_clean == {"asset": "600519.SH", "view": "sina_recent", "count": 20}
    validate_business_tool_arguments("get_stock_kline", s_clean)


def test_intel_feed_index_kline_news_and_announcements_normalizers() -> None:
    # get_intel_feed strips .SH/.SZ/.BJ and clamps days to [1, 30]
    intel_clean, intel_applied = prepare_business_tool_arguments(
        "get_intel_feed", {"feed": "news", "code": "603986.SH", "days": 90}
    )
    assert "strip_intel_code_suffix" in intel_applied
    assert "clamp_intel_days_max_30" in intel_applied
    assert intel_clean == {"feed": "news", "code": "603986", "days": 30}
    validate_business_tool_arguments("get_intel_feed", intel_clean)

    intel_lo, lo_applied = prepare_business_tool_arguments(
        "get_intel_feed", {"feed": "zhiqiu_hot_search", "days": 0.5}
    )
    assert "clamp_intel_days_min_1" in lo_applied
    assert intel_lo["days"] == 1
    validate_business_tool_arguments("get_intel_feed", intel_lo)

    intel_flt, flt_applied = prepare_business_tool_arguments(
        "get_intel_feed", {"feed": "zhiqiu_hot_search", "days": 7.0}
    )
    assert "coerce_intel_days_int" in flt_applied
    assert intel_flt["days"] == 7 and type(intel_flt["days"]) is int

    # get_index_kline appends .SH/.SZ/.BJ
    for bare, expected, tag in (
        ("000300", "000300.SH", "append_index_sh_suffix"),
        ("931087", "931087.SH", "append_index_sh_suffix"),
        ("399006", "399006.SZ", "append_index_sz_suffix"),
        ("899050", "899050.BJ", "append_index_bj_suffix"),
    ):
        idx_clean, idx_applied = prepare_business_tool_arguments(
            "get_index_kline",
            {"index": bare, "start_date": "2026-06-01", "end_date": "2026-06-05"},
        )
        assert tag in idx_applied
        assert idx_clean["index"] == expected
        validate_business_tool_arguments("get_index_kline", idx_clean)

    # get_financial_news appends suffix & switches to cnstock when date/channel filter used
    news_clean, news_applied = prepare_business_tool_arguments(
        "get_financial_news",
        {"symbol": "002594", "start_date": "2026-10-01", "end_date": "2026-10-15"},
    )
    assert "alias_symbol_to_asset" in news_applied
    assert "append_news_asset_sz_suffix" in news_applied
    assert "switch_news_source_to_cnstock" in news_applied
    assert news_clean["asset"] == "002594.SZ"
    assert news_clean["source"] == "cnstock"
    validate_business_tool_arguments("get_financial_news", news_clean)

    # Explicit source='zhiqiu' is NOT overridden
    zq_clean, _ = prepare_business_tool_arguments(
        "get_financial_news", {"source": "zhiqiu", "start_date": "2026-10-01"}
    )
    assert zq_clean["source"] == "zhiqiu"
    with pytest.raises(ContractViolationError) as exc_zq:
        validate_business_tool_arguments("get_financial_news", zq_clean)
    assert exc_zq.value.code == "cnstock_source_required"
    assert "source='cnstock'" in exc_zq.value.message

    # search_announcements disclosure_list with asset strips unsupported filters
    ann_clean, ann_applied = prepare_business_tool_arguments(
        "search_announcements",
        {
            "symbol": "600519",
            "view": "disclosure_list",
            "query": "年报",
            "start_date": "2026-01-01",
        },
    )
    assert "drop_disclosure_list_unsupported_filters" in ann_applied
    assert ann_clean == {"asset": "600519.SH", "view": "disclosure_list"}
    validate_business_tool_arguments("search_announcements", ann_clean)


# ---------------------------------------------------------------------------
# 4. ContractViolationError structure, ValueError compatibility & tool-aware hints
# ---------------------------------------------------------------------------


def test_contract_violation_error_tool_aware_hints_and_details() -> None:
    # 1. CN-only tools reject overseas without suggesting NVDA.US
    with pytest.raises(ContractViolationError) as exc_risk:
        validate_business_tool_arguments("get_stock_risk_metrics", {"asset": "NVDA.US"})
    assert isinstance(exc_risk.value, ValueError)
    assert str(exc_risk.value) == exc_risk.value.code == "invalid_asset"
    assert "该接口仅支持沪深 A 股，不支持港美股" in exc_risk.value.message
    assert "NVDA.US" not in exc_risk.value.message
    details = exc_risk.value.to_details()
    assert details["tool_name"] == "get_stock_risk_metrics"
    assert details["reason"] == "invalid_asset"
    assert details["schema"]["tool_name"] == "get_stock_risk_metrics"

    with pytest.raises(ContractViolationError) as exc_cons:
        validate_business_tool_arguments(
            "get_stock_consensus", {"asset": "00700.HK", "view": "expect"}
        )
    assert str(exc_cons.value) == exc_cons.value.code == "stock_code_required_for_expect"
    assert "该接口仅支持沪深 A 股，不支持港美股" in exc_cons.value.message
    assert "NVDA.US" not in exc_cons.value.message

    # 2. get_stock_consensus with company name gives 6-digit code hint
    with pytest.raises(ContractViolationError) as exc_name:
        validate_business_tool_arguments(
            "get_stock_consensus", {"query": "贵州茅台", "view": "expect"}
        )
    assert "6 位代码" in exc_name.value.message

    # 3. get_stock_kline redirects CN index -> get_index_kline, CN ETF -> get_fund_kline
    for idx_code in ("000300.SH", "931087.SH", "399006.SZ", "899050.BJ"):
        with pytest.raises(ContractViolationError) as exc_idx:
            validate_business_tool_arguments(
                "get_stock_kline",
                {"asset": idx_code, "start_date": "2026-01-01", "end_date": "2026-06-01"},
            )
        assert exc_idx.value.suggested_tool == "get_index_kline"
        assert exc_idx.value.to_details()["suggested_tool"] == "get_index_kline"
        assert "get_index_kline" in exc_idx.value.message

    for etf_code in ("510300.SH", "560010.SH", "588000.SH", "159915.SZ"):
        with pytest.raises(ContractViolationError) as exc_etf:
            validate_business_tool_arguments(
                "get_stock_kline",
                {"asset": etf_code, "start_date": "2026-01-01", "end_date": "2026-06-01"},
            )
        assert exc_etf.value.suggested_tool == "get_fund_kline"
        assert exc_etf.value.to_details()["suggested_tool"] == "get_fund_kline"
        assert "get_fund_kline" in exc_etf.value.message

    # 4. Missing & unknown fields populate structured lists
    with pytest.raises(ContractViolationError) as exc_missing:
        validate_business_tool_arguments("get_intel_feed", {})
    assert exc_missing.value.code == "invalid_tool_arguments"
    assert "feed" in exc_missing.value.missing_fields
    assert "request_id" not in exc_missing.value.missing_fields

    with pytest.raises(ContractViolationError) as exc_unknown:
        validate_business_tool_arguments(
            "get_stock_quote", {"assets": ["600519.SH"], "bogus_field": "abc"}
        )
    assert "bogus_field" in exc_unknown.value.unknown_fields

    # 5. Reversed dates attach non-retry fallback_guidance
    with pytest.raises(ContractViolationError) as exc_dates:
        validate_business_tool_arguments(
            "get_stock_kline",
            {"asset": "600519.SH", "start_date": "2026-12-20", "end_date": "2026-12-01"},
        )
    assert exc_dates.value.code == "invalid_date_range"
    assert exc_dates.value.fallback_guidance is not None
    assert "invalid_date_range" in exc_dates.value.fallback_guidance

    # 6. Unknown tool fails cleanly with ContractViolationError
    with pytest.raises(ContractViolationError) as exc_unk_tool:
        validate_business_tool_arguments("not_a_real_tool", {})
    assert exc_unk_tool.value.code == "unknown_business_tool"


def test_build_fallback_guidance_cases() -> None:
    qh = build_fallback_guidance("quiet_hours", "夜间静默", "get_stock_kline")
    assert qh is not None and "quiet_hours" in qh

    dr = build_fallback_guidance("invalid_date_range", "bad range", "get_stock_kline")
    assert dr is not None and "invalid_date_range" in dr

    to = build_fallback_guidance("timeout", "upstream timed out", "get_stock_quote")
    assert to is not None and "timeout" in to

    assert build_fallback_guidance("ok", "all good", "get_stock_quote") is None
