"""Track A / M3 (V2-1.1 ~ V2-1.5) offline deterministic contract & PIT invariance tests.

Covers:
1. V2-1.1: Full-market PIT financials / forecasts / dividends transform, unit harmonization,
   BJ 920xxx support, DQ4 >100x scale jump quarantine, resumable checkpoints & legacy view compat.
2. V2-1.2: Holder count + Top-10 float holders, 6-class institutional tagging (national_team /
   social_security / northbound / mutual_fund / insurance_qfii), inst_summary concentration & compat view.
3. V2-1.3: Managed commercial adapter fail-closed `MANUAL_REQUIRED` without PAT (zero Keychain bypass,
   `证据缺失` early-history gap manifest) + authorized MCP mock ingestion into consensus/cne6/rotation/bond.
4. V2-1.4: Official monthly/quarterly macro publication lag & DQ5_MACRO_LAG compliance + PIT spreads.
5. V2-1.5: Hard Veto Gate (all 5 rules + 0% forced position + PIT truncation invariance), 4D joint
   attribution 2.0, major event timeline, and Same-Sector Upgrade Crash-vs-New-High CART decision tree.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from research_engine.attribution.attribution_v2 import (
    analyze_sector_divergence_decision_tree,
    build_major_event_timeline_pit,
    extract_wave_pre_start_4d_snapshot,
    fit_pit_cart_tree,
    run_four_dim_attribution_v2,
    verify_attribution_pit_invariance,
)
from research_engine.features.veto_gate import (
    apply_hard_veto_position,
    evaluate_stock_veto_series,
    run_full_market_veto_gate,
    verify_veto_pit_invariance,
)
from research_engine.ingest.backfill_financials_pit import (
    sync_full_market_financials_pit,
    transform_em_financial_rows,
    transform_em_forecast_rows,
)
from research_engine.ingest.backfill_holders_pit import (
    classify_holder_category,
    sync_full_market_holders_pit,
)
from research_engine.ingest.backfill_macro_industry_pit import (
    _derive_spread_and_futures_series,
    parse_month_with_official_lag,
    parse_quarter_with_official_lag,
)
from research_engine.ingest.dq_firewall import validate_macro_series_pit_batch
from research_engine.ingest.lake_store import (
    connect_research,
    ensure_databases,
    upsert_many,
)
from research_engine.ingest.rwb_commercial_adapter import (
    COMMERCIAL_DATASET_SPECS,
    EARLY_HISTORY_MISSING_LABEL,
    MANUAL_REQUIRED_STATUS,
    build_commercial_gap_manifest,
    probe_rwb_commercial_readiness,
    sync_all_commercial_domains_managed,
)


def _seed_test_stock_db(tmp_path: Path) -> tuple[Path, Path]:
    lake_root = tmp_path / "lake_root"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    with connect_research(db_path=db_path) as conn:
        upsert_many(
            conn,
            "dim_assets",
            [
                "symbol",
                "code",
                "name",
                "asset_type",
                "exchange",
                "board_type",
                "sector_sw1",
                "as_of_date",
                "source",
            ],
            [
                (
                    "600519.SH",
                    "600519",
                    "贵州茅台",
                    "stock",
                    "SH",
                    "MAIN",
                    "食品饮料",
                    "2026-12-13",
                    "test",
                ),
                (
                    "000001.SZ",
                    "000001",
                    "平安银行",
                    "stock",
                    "SZ",
                    "MAIN",
                    "银行",
                    "2026-12-13",
                    "test",
                ),
                (
                    "920000.BJ",
                    "920000",
                    "安徽凤凰",
                    "stock",
                    "BJ",
                    "BJ",
                    "汽车",
                    "2026-12-13",
                    "test",
                ),
                (
                    "300308.SZ",
                    "300308",
                    "中际旭创",
                    "stock",
                    "SZ",
                    "CHINEXT",
                    "通信",
                    "2026-12-13",
                    "test",
                ),
                (
                    "300502.SZ",
                    "300502",
                    "新易盛",
                    "stock",
                    "SZ",
                    "CHINEXT",
                    "通信",
                    "2026-12-13",
                    "test",
                ),
                (
                    "000300.SH",
                    "000300",
                    "沪深300",
                    "benchmark",
                    "SH",
                    "NA",
                    None,
                    "2026-12-13",
                    "test",
                ),
                ("801770.SI", "801770", "通信", "sw1", "SI", "NA", None, "2026-12-13", "test"),
            ],
        )
    return lake_root, db_path


# ---------------------------------------------------------------------------
# V2-1.1: Full-Market PIT Financials / Forecasts / Dividends
# ---------------------------------------------------------------------------


def test_v2_1_1_financials_pit_units_dq4_and_resumable_checkpoints(tmp_path: Path) -> None:
    lake_root, db_path = _seed_test_stock_db(tmp_path)
    today = date(2026, 12, 13)

    # Mock Eastmoney responses across 2026-03-31 & 2026-06-30, including BJ 920000.BJ and a >100x scale poison row
    calls: list[tuple[str, str]] = []

    def fake_fetch(report_name: str, *, filter_expr: str = "", **_: Any) -> list[dict[str, Any]]:
        calls.append((report_name, filter_expr))
        if report_name == "RPT_LICO_FN_CPD" and "2026-03-31" in filter_expr:
            return [
                {
                    "SECUCODE": "600519.SH",
                    "REPORTDATE": "2026-03-31 00:00:00",
                    "NOTICE_DATE": "2026-04-28 00:00:00",
                    "TOTAL_OPERATE_INCOME": 50_000_000_000.0,
                    "PARENT_NETPROFIT": 25_000_000_000.0,
                    "WEIGHTAVG_ROE": 10.5,
                    "XSMLL": 91.2,
                    "BASIC_EPS": 19.9,
                    "SJLTZ": 15.2,
                    "YSTZ": 14.8,
                    "PUBLISHNAME": "白酒Ⅱ",
                },
                {
                    "SECUCODE": "920000.BJ",
                    "REPORTDATE": "2026-03-31 00:00:00",
                    "NOTICE_DATE": "2026-04-25 00:00:00",
                    "TOTAL_OPERATE_INCOME": 120_000_000.0,
                    "PARENT_NETPROFIT": 18_000_000.0,
                    "WEIGHTAVG_ROE": 4.2,
                    "BASIC_EPS": 0.21,
                    "SJLTZ": 28.5,
                    "YSTZ": 22.0,
                },
                # Lookahead violation (notice before stat date) -> must be dropped
                {
                    "SECUCODE": "000001.SZ",
                    "REPORTDATE": "2026-03-31 00:00:00",
                    "NOTICE_DATE": "2026-03-10 00:00:00",
                    "PARENT_NETPROFIT": 12_000_000_000.0,
                },
            ]
        if report_name == "RPT_LICO_FN_CPD" and "2026-06-30" in filter_expr:
            return [
                # Poisoned yuan-vs-wan-yuan 10,000x drop for 600519.SH -> MUST be quarantined by DQ4!
                {
                    "SECUCODE": "600519.SH",
                    "REPORTDATE": "2026-06-30 00:00:00",
                    "NOTICE_DATE": "2026-08-15 00:00:00",
                    "TOTAL_OPERATE_INCOME": 8_000_000.0,
                    "PARENT_NETPROFIT": 4_000_000.0,  # 6,250x smaller than 25B yuan!
                    "WEIGHTAVG_ROE": 18.0,
                    "SJLTZ": 16.0,
                },
            ]
        if report_name == "RPT_PUBLIC_OP_NEWPREDICT" and "2026-06-30" in filter_expr:
            return [
                {
                    "SECUCODE": "920000.BJ",
                    "REPORT_DATE": "2026-06-30 00:00:00",
                    "NOTICE_DATE": "2026-07-12 00:00:00",
                    "PREDICT_FINANCE": "净利润",
                    "PREDICT_TYPE": "预增",
                    "ADD_AMP_UPPER": 55.0,
                    "ADD_AMP_LOWER": 40.0,
                }
            ]
        if report_name == "RPT_SHAREBONUS_DET" and "2026-06-30" in filter_expr:
            return [
                {
                    "SECUCODE": "600519.SH",
                    "REPORT_DATE": "2026-06-30 00:00:00",
                    "PLAN_NOTICE_DATE": "2026-08-15 00:00:00",
                    "PRETAX_BONUS_RMB": 238.82,  # per 10 shares -> 23.882 CNY/share
                    "IMPL_PLAN_PROFILE": "10派238.82元",
                }
            ]
        return []

    res1 = sync_full_market_financials_pit(
        start_year=2026,
        end_date="2026-09-30",
        db_path=db_path,
        lake_root=lake_root,
        fetch_fn=fake_fetch,
        today=today,
    )
    assert res1["status"] == "succeeded"
    assert res1["rows_quarantined"] >= 1  # poisoned 600519.SH Q2 scale jump blocked by DQ4
    assert res1["pit_lookahead_violations_in_db"] == 0
    assert res1["coverage"]["bj_covered"] == 1

    with connect_research(db_path=db_path, readonly=True) as conn:
        # Check unit harmonization & strict semantic hygiene on 600519.SH Q1 profit & growth
        p_row = conn.execute(
            "SELECT roe_avg, gp_margin, net_profit, eps_ttm FROM financial_records_pit WHERE symbol='600519.SH' AND business_date='2026-03-31' AND report_type='profit'"
        ).fetchone()
        assert p_row is not None
        assert abs(float(p_row["roe_avg"]) - 0.105) < 1e-6
        assert abs(float(p_row["gp_margin"]) - 0.912) < 1e-6
        assert float(p_row["net_profit"]) == 25_000_000_000.0
        assert p_row["eps_ttm"] is None  # Q1 YTD BASIC_EPS must NOT pollute eps_ttm

        g_row = conn.execute(
            "SELECT yoy_ni, yoy_equity, raw_json FROM financial_records_pit WHERE symbol='600519.SH' AND business_date='2026-03-31' AND report_type='growth'"
        ).fetchone()
        assert g_row is not None
        assert abs(float(g_row["yoy_ni"]) - 0.152) < 1e-6
        assert g_row["yoy_equity"] is None  # Eastmoney YSTZ is revenue YoY, never yoy_equity
        assert json.loads(g_row["raw_json"])["yoy_rev_pct"] == 14.8

        # Annual 12-31 BASIC_EPS IS valid as 12-month eps_ttm
        ann_rows = transform_em_financial_rows(
            [
                {
                    "SECUCODE": "600519.SH",
                    "REPORTDATE": "2025-12-31 00:00:00",
                    "NOTICE_DATE": "2026-04-02 00:00:00",
                    "PARENT_NETPROFIT": 86_000_000_000.0,
                    "BASIC_EPS": 68.5,
                }
            ],
            today=today,
        )
        assert ann_rows[0]["eps_ttm"] == 68.5

        # Forecast dedup prefers headline parent net profit (002) over deducted (扣非) net profit
        fc_rows = transform_em_forecast_rows(
            [
                {
                    "SECUCODE": "600519.SH",
                    "REPORT_DATE": "2026-06-30",
                    "NOTICE_DATE": "2026-07-15",
                    "PREDICT_FINANCE": "扣除非经常性损益后的净利润",
                    "PREDICT_FINANCE_CODE": "003",
                    "PREDICT_TYPE": "略增",
                    "ADD_AMP_UPPER": 10.0,
                    "ADD_AMP_LOWER": 5.0,
                },
                {
                    "SECUCODE": "600519.SH",
                    "REPORT_DATE": "2026-06-30",
                    "NOTICE_DATE": "2026-07-15",
                    "PREDICT_FINANCE": "归属于上市公司股东的净利润",
                    "PREDICT_FINANCE_CODE": "002",
                    "PREDICT_TYPE": "预增",
                    "ADD_AMP_UPPER": 60.0,
                    "ADD_AMP_LOWER": 45.0,
                },
            ],
            today=today,
        )
        assert len(fc_rows) == 1
        assert fc_rows[0]["forecast_chg_up"] == 60.0

        # Check dividend per-10-shares -> per-share conversion
        d_row = conn.execute(
            "SELECT cash_div_ps FROM financials_pit WHERE symbol='600519.SH' AND report_type='dividend'"
        ).fetchone()
        assert d_row is not None
        assert abs(float(d_row["cash_div_ps"]) - 23.882) < 1e-6

        # Check DQ4 quarantine recorded the poisoned 2026-06-30 profit row and did NOT insert it
        q_row = conn.execute(
            "SELECT rule_id, symbol FROM dq_quarantine WHERE target_table='financial_records_pit' AND rule_id='DQ4_FIN_SCALE_PIT'"
        ).fetchone()
        assert q_row is not None and q_row["symbol"] == "600519.SH"
        bad_ins = conn.execute(
            "SELECT COUNT(*) FROM financial_records_pit WHERE symbol='600519.SH' AND business_date='2026-06-30' AND report_type='profit'"
        ).fetchone()[0]
        assert bad_ins == 0

    # Second run with resume=True must skip all completed checkpoints & make 0 fetch calls
    prev_calls = len(calls)
    res2 = sync_full_market_financials_pit(
        start_year=2026,
        end_date="2026-09-30",
        db_path=db_path,
        lake_root=lake_root,
        resume=True,
        fetch_fn=fake_fetch,
        today=today,
    )
    assert len(calls) == prev_calls
    assert res2["tasks_skipped_resumed"] == res1["tasks_total"]


# ---------------------------------------------------------------------------
# V2-1.2: Full-Market Holders & Top-10 Float Institutional Tagging
# ---------------------------------------------------------------------------


def test_v2_1_2_holder_classification_and_pit_backfill(tmp_path: Path) -> None:
    assert classify_holder_category("中央汇金资产管理有限责任公司") == "national_team"
    assert classify_holder_category("中国证券金融股份有限公司") == "national_team"
    assert classify_holder_category("全国社保基金一一二组合") == "social_security"
    assert classify_holder_category("基本养老保险基金八零二组合") == "social_security"
    assert classify_holder_category("香港中央结算有限公司") == "northbound"
    assert classify_holder_category("华夏上证50交易型开放式指数证券投资基金") == "mutual_fund"
    assert (
        classify_holder_category("上海宁泉资产管理有限公司-宁泉致远39号私募证券投资基金")
        == "private_fund"
    )
    assert classify_holder_category("某某股权投资基金合伙企业(有限合伙)") == "corporate_or_other"
    assert (
        classify_holder_category("中国人寿保险股份有限公司-传统-普通保险产品") == "insurance_qfii"
    )
    assert classify_holder_category("张三") == "corporate_or_other"

    lake_root, db_path = _seed_test_stock_db(tmp_path)
    today = date(2026, 12, 13)

    def fake_fetch(report_name: str, *, filter_expr: str = "", **_: Any) -> list[dict[str, Any]]:
        if report_name == "RPT_HOLDERNUM_DET" and "2026-09-30" in filter_expr:
            return [
                {
                    "SECUCODE": "600519.SH",
                    "END_DATE": "2026-09-30 00:00:00",
                    "HOLD_NOTICE_DATE": "2026-10-28 00:00:00",
                    "HOLDER_NUM": 152000,
                    "HOLDER_NUM_RATIO": -8.5,
                    "AVG_HOLD_NUM": 8264.0,
                }
            ]
        if report_name == "RPT_F10_EH_FREEHOLDERS" and "2026-09-30" in filter_expr:
            return [
                {
                    "SECUCODE": "600519.SH",
                    "END_DATE": "2026-09-30 00:00:00",
                    "UPDATE_DATE": "2026-10-28 00:00:00",
                    "HOLDER_NAME": "中央汇金资产管理有限责任公司",
                    "HOLD_NUM": 10_000_000,
                    "FREE_HOLDNUM_RATIO": 0.86,
                    "HOLDER_RANK": 3,
                    "HOLDER_STATEE": "新进",
                },
                {
                    "SECUCODE": "600519.SH",
                    "END_DATE": "2026-09-30 00:00:00",
                    "UPDATE_DATE": "2026-10-28 00:00:00",
                    "HOLDER_NAME": "香港中央结算有限公司",
                    "HOLD_NUM": 80_000_000,
                    "FREE_HOLDNUM_RATIO": 6.40,
                    "HOLDER_RANK": 2,
                    "HOLDER_STATEE": "增仓",
                },
                {
                    "SECUCODE": "600519.SH",
                    "END_DATE": "2026-09-30 00:00:00",
                    "UPDATE_DATE": "2026-10-28 00:00:00",
                    "HOLDER_NAME": "全国社保基金一零一组合",
                    "HOLD_NUM": 5_000_000,
                    "FREE_HOLDNUM_RATIO": 0.40,
                    "HOLDER_RANK": 8,
                    "HOLDER_STATEE": "不变",
                },
            ]
        return []

    res = sync_full_market_holders_pit(
        holder_count_start_year=2026,
        top10_start_year=2026,
        end_date="2026-09-30",
        db_path=db_path,
        lake_root=lake_root,
        fetch_fn=fake_fetch,
        today=today,
    )
    assert res["status"] == "succeeded"
    assert res["pit_lookahead_violations_in_db"] == 0
    assert set(res["top10_by_holder_category"].keys()) == {
        "national_team",
        "northbound",
        "social_security",
    }

    with connect_research(db_path=db_path, readonly=True) as conn:
        # Backward-compatible view still exposes only holder_count rows
        hc_view = conn.execute("SELECT * FROM holder_count_pit WHERE symbol='600519.SH'").fetchall()
        assert len(hc_view) == 1
        assert float(hc_view[0]["holder_count"]) == 152000.0
        # Institutional concentration summary stored accurately
        sm_row = conn.execute(
            "SELECT raw_json FROM holders_events_pit WHERE symbol='600519.SH' AND record_type='inst_summary'"
        ).fetchone()
        assert sm_row is not None
        sm = json.loads(sm_row["raw_json"])
        assert abs(sm["national_team_ratio_pct"] - 0.86) < 1e-4
        assert abs(sm["northbound_ratio_pct"] - 6.40) < 1e-4
        assert abs(sm["social_security_ratio_pct"] - 0.40) < 1e-4
        assert abs(sm["inst_total_ratio_pct"] - 7.66) < 1e-4


# ---------------------------------------------------------------------------
# V2-1.3: Managed Commercial Adapter (Fail-Closed + Authorized Mock)
# ---------------------------------------------------------------------------


def test_v2_1_3_commercial_adapter_manual_required_and_authorized_ingest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lake_root, db_path = _seed_test_stock_db(tmp_path)
    monkeypatch.delenv("RWB_HARNESS_PAT", raising=False)

    # 1. Fail-closed without PAT: MANUAL_REQUIRED + zero Keychain bypass + 证据缺失 labeling
    probe = probe_rwb_commercial_readiness()
    assert probe["authorized"] is False
    assert probe["status"] == MANUAL_REQUIRED_STATUS
    assert probe["keychain_bypass_forbidden"] is True

    res_no_pat = sync_all_commercial_domains_managed(
        symbols=["600519.SH"],
        db_path=db_path,
        lake_root=lake_root,
        today=date(2026, 12, 13),
    )
    assert res_no_pat["status"] == MANUAL_REQUIRED_STATUS
    assert res_no_pat["gaps_logged"] == len(COMMERCIAL_DATASET_SPECS)
    assert res_no_pat["manifest"]["early_history_missing_label"] == EARLY_HISTORY_MISSING_LABEL
    assert all(
        d["early_history_label"] == EARLY_HISTORY_MISSING_LABEL
        for d in res_no_pat["manifest"]["datasets"]
    )

    # 2. Authorized PAT via mock MCP caller: ingests consensus/cne6/rotation/bond strictly PIT
    def fake_mcp(url: str, token: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        assert token == "rwb_pat_test_readonly"
        if tool_name == "rwb_datahub_catalog":
            return {
                "sources": [
                    {
                        "id": "wind",
                        "name": "Wind",
                        "fee": "commercial",
                        "readiness": {"callable": True, "allowed": True},
                    }
                ]
            }
        tname = arguments.get("tool_name")
        if tname == "get_stock_consensus":
            return {
                "rows": [
                    {
                        "business_date": "2026-10-30",
                        "available_at": "2026-10-30",
                        "forecast_year": 2026,
                        "eps": 72.5,
                        "target_price": 1950.0,
                        "rating": "买入",
                    },
                    # Lookahead row must be silently rejected!
                    {
                        "business_date": "2026-11-30",
                        "available_at": "2026-11-10",
                        "forecast_year": 2026,
                        "eps": 99.0,
                    },
                ]
            }
        if tname == "get_risk_model":
            return {
                "rows": [
                    {"trade_date": "2026-12-11", "factor_name": "SIZE", "factor_return": -0.0042}
                ]
            }
        if tname == "get_quant_portfolios_signals":
            return {
                "rows": [
                    {
                        "trade_date": "2026-12-11",
                        "target_code": "801770.SI",
                        "target_type": "sw1",
                        "odds_score": 0.72,
                        "trend_score": 0.85,
                        "crowding_score": 0.64,
                        "composite_score": 0.78,
                    }
                ]
            }
        if tname == "get_bond_market_data":
            return {
                "rows": [
                    {
                        "symbol": "113050.SH",
                        "trade_date": "2026-12-11",
                        "close": 118.4,
                        "conv_premium_pct": 21.5,
                    },
                    # PIT lookahead violation (available_at < trade_date) must be dropped!
                    {
                        "symbol": "113050.SH",
                        "trade_date": "2026-12-12",
                        "available_at": "2026-12-10",
                        "close": 120.0,
                    },
                ]
            }
        if tname == "get_stock_flow_margin":
            return {
                "rows": [
                    {
                        "symbol": "600519.SH",
                        "business_date": "2026-12-11",
                        "available_at": "2026-12-12",
                        "record_type": "margin",
                        "margin_balance": 18_500_000_000.0,
                    }
                ]
            }
        if tname == "get_industry_chain_metrics":
            return {
                "rows": [
                    {
                        "series_id": "DRAM_DDR5_SPOT",
                        "business_date": "2026-12-11",
                        "available_at": "2026-12-11",
                        "domain_tag": "semicon",
                        "value": 4.85,
                        "unit": "usd",
                    }
                ]
            }
        return {"rows": []}

    res_ok = sync_all_commercial_domains_managed(
        symbols=["600519.SH"],
        pat_token="rwb_pat_test_readonly",
        db_path=db_path,
        lake_root=lake_root,
        mcp_call_fn=fake_mcp,
        today=date(2026, 12, 13),
    )
    assert res_ok["status"] == "succeeded"
    assert (
        res_ok["written_by_table"]["consensus_pit"] == 2
    )  # eps + target_price (lookahead dropped)
    assert res_ok["written_by_table"]["cne6_risk_daily"] == 1
    assert res_ok["written_by_table"]["rotation_signals_daily"] == 1
    assert res_ok["written_by_table"]["bond_daily_raw"] == 1  # lookahead bond row rejected
    assert res_ok["written_by_table"]["flow_margin_pit"] == 1
    assert res_ok["written_by_table"]["industry_alt_series_pit"] == 1
    manifest = build_commercial_gap_manifest(
        db_path=db_path, pat_token="rwb_pat_test_readonly", mcp_call_fn=fake_mcp
    )
    assert manifest["overall_commercial_status"] == "READY"


# ---------------------------------------------------------------------------
# V2-1.4: Official Macro Publication Lag & DQ5_MACRO_LAG Compliance
# ---------------------------------------------------------------------------


def test_v2_1_4_macro_official_lag_and_dq5_gate(tmp_path: Path) -> None:
    biz, avail = parse_month_with_official_lag("2026年11月份", release_day_next_month=15)
    assert biz == "2026-11-28" and avail == "2026-12-15"
    # NBS PMI released on exact month-end (31st for Oct, 28th for non-leap Feb)
    assert parse_month_with_official_lag("2026年10月份", same_month_day=31) == (
        "2026-10-28",
        "2026-10-31",
    )
    assert parse_month_with_official_lag("2026年2月份", same_month_day=31) == (
        "2026-02-28",
        "2026-02-28",
    )
    q_biz, q_avail = parse_quarter_with_official_lag("2026年第1-3季度", release_day_next_month=18)
    assert q_biz == "2026-09-30" and q_avail == "2026-10-18"
    # ISO full date '2024-12-31' must map to Q4 (never misparse day '31' as Q1!)
    assert parse_quarter_with_official_lag("2024-12-31", release_day_next_month=20) == (
        "2024-12-31",
        "2025-01-20",
    )

    # Batch with valid lagged monthly rows + 1 zero-lag lookahead violation
    batch = [
        {
            "series_id": "CN_TSF_INCREMENT",
            "business_date": "2026-10-28",
            "available_at": "2026-11-15",
            "pit_basis": "official_release",
            "frequency": "monthly",
            "value": 14000.0,
        },
        {
            "series_id": "CN_CPI_YOY",
            "business_date": "2026-10-28",
            "available_at": "2026-10-28",  # ZERO-LAG violation!
            "pit_basis": "official_release",
            "frequency": "monthly",
            "value": 0.3,
        },
    ]
    dq = validate_macro_series_pit_batch(batch, today=date(2026, 12, 13))
    assert len(dq.accepted) == 1
    assert dq.accepted[0]["series_id"] == "CN_TSF_INCREMENT"
    assert len(dq.violations) == 1
    assert dq.violations[0].rule_id == "DQ5_MACRO_LAG"

    # Derived spread respects max(available_at)
    _, db_path = _seed_test_stock_db(tmp_path)
    with connect_research(db_path=db_path) as conn:
        upsert_many(
            conn,
            "macro_series_pit",
            [
                "series_id",
                "business_date",
                "available_at",
                "pit_basis",
                "value",
                "frequency",
                "release_lag_days",
                "source",
            ],
            [
                (
                    "CN_PPI_YOY",
                    "2026-10-28",
                    "2026-11-10",
                    "official_release",
                    -2.1,
                    "monthly",
                    13,
                    "test",
                ),
                (
                    "CN_CPI_YOY",
                    "2026-10-28",
                    "2026-11-12",
                    "official_release",
                    0.3,
                    "monthly",
                    15,
                    "test",
                ),
            ],
        )
        d_macro, _ = _derive_spread_and_futures_series(conn, date(2026, 12, 13))
    scissors = [r for r in d_macro if r["series_id"] == "CN_PPI_CPI_SCISSORS"]
    assert len(scissors) == 1
    assert scissors[0]["available_at"] == "2026-11-12"
    assert abs(scissors[0]["value"] - (-2.4)) < 1e-6


# ---------------------------------------------------------------------------
# V2-1.5: Hard Veto Gate, PIT Truncation Invariance & 4D Attribution / Decision Tree
# ---------------------------------------------------------------------------


def _make_synthetic_bars(
    symbol: str,
    n_days: int = 240,
    start_price: float = 20.0,
    daily_drift: float = 0.001,
    amount_base: float = 80_000_000.0,
    crash_after: int | None = None,
    face_value_drop_after: int | None = None,
    st_after: int | None = None,
    illiquid_after: int | None = None,
) -> pd.DataFrame:
    d0 = date(2024, 1, 2)
    rows = []
    px = start_price
    cur_d = d0
    for i in range(n_days):
        while cur_d.weekday() >= 5:
            cur_d += timedelta(days=1)
        prev_px = px
        if face_value_drop_after is not None and i >= face_value_drop_after:
            px = 0.88
        elif crash_after is not None and i >= crash_after:
            px = max(1.5, px * 0.988)
        else:
            px = max(1.5, px * (1.0 + daily_drift + 0.005 * np.sin(i / 5.0)))
        amt = 2_000_000.0 if (illiquid_after is not None and i >= illiquid_after) else amount_base
        vol = amt / max(px, 0.5)
        pct = (px / prev_px - 1.0) * 100.0 if i > 0 else 0.0
        rows.append(
            {
                "symbol": symbol,
                "trade_date": cur_d.isoformat(),
                "available_at": cur_d.isoformat(),
                "open": round(px * 0.995, 4),
                "high": round(px * 1.012, 4),
                "low": round(px * 0.988, 4),
                "close": round(px, 4),
                "close_qfq": round(px, 4),
                "preclose": round(prev_px, 4),
                "volume": vol,
                "amount": amt,
                "turnover_rate_pct": 2.5,
                "pct_chg": round(pct, 3),
                "pe_ttm": 25.0 + (40.0 if (crash_after is not None and i < crash_after) else 0.0),
                "pb_mrq": 3.5,
                "ps_ttm": 4.0,
                "is_st": 1 if (st_after is not None and i >= st_after) else 0,
                "source": "synthetic",
            }
        )
        cur_d += timedelta(days=1)
    return pd.DataFrame(rows)


def test_v2_1_5_hard_veto_all_5_rules_and_pit_invariance() -> None:
    bars = _make_synthetic_bars(
        "000001.SZ",
        n_days=160,
        start_price=5.0,
        face_value_drop_after=130,
        st_after=80,
        illiquid_after=110,
    )
    dates = bars["trade_date"].tolist()
    events = pd.DataFrame(
        [
            {
                "symbol": "000001.SZ",
                "event_type": "high_pledge",
                "business_date": dates[50],
                "available_at": dates[50],
                "metadata_json": json.dumps({"pledge_ratio_pct": 58.0}),
            },
            {
                "symbol": "000001.SZ",
                "event_type": "non_standard_audit",
                "business_date": dates[90],
                "available_at": dates[90],
                "metadata_json": json.dumps({"opinion": "无法表示意见"}),
            },
        ]
    )
    fins = pd.DataFrame(
        [
            {
                "symbol": "000001.SZ",
                "business_date": dates[75],
                "available_at": dates[78],
                "report_type": "profit",
                "net_profit": -50_000_000.0,
            }
        ]
    )

    vdf = evaluate_stock_veto_series(bars, symbol="000001.SZ", events_df=events, fin_df=fins)
    all_hit_rules = {r for js in vdf["veto_reasons_json"] for r in json.loads(js)}
    assert all_hit_rules == {
        "FACE_VALUE_DELIST_RISK",
        "INVESTIGATION_OR_DELIST_WARNING",
        "HIGH_PLEDGE_LIQUIDATION_RISK",
        "NON_STANDARD_AUDIT_OPINION",
        "LIQUIDITY_DROUGHT",
    }
    # Early clean period must NOT be vetoed
    assert int(vdf.iloc[25]["is_vetoed"]) == 0
    assert apply_hard_veto_position(0.25, vdf.iloc[25]["is_vetoed"]) == 0.25
    # High pledge at dates[50] MUST clear once >21 calendar days pass without weekly CSDC renewal
    assert "HIGH_PLEDGE_LIQUIDATION_RISK" in json.loads(vdf.iloc[52]["veto_reasons_json"])
    assert "HIGH_PLEDGE_LIQUIDATION_RISK" not in json.loads(vdf.iloc[75]["veto_reasons_json"])
    # Vetoed period forces 0% position
    assert int(vdf.iloc[140]["is_vetoed"]) == 1
    assert apply_hard_veto_position(0.25, vdf.iloc[140]["is_vetoed"]) == 0.0

    # Strict PIT truncation invariance across multiple historical cutoffs
    inv = verify_veto_pit_invariance(
        bars,
        symbol="000001.SZ",
        cutoff_dates=[dates[40], dates[79], dates[95], dates[125], dates[145]],
        events_df=events,
        fin_df=fins,
    )
    assert inv["passed"] is True
    assert inv["mismatches"] == []


def test_v2_1_5_four_dim_attribution_decision_tree_and_pit_invariance(tmp_path: Path) -> None:
    lake_root, db_path = _seed_test_stock_db(tmp_path)

    # Seed two same-sector stocks ("通信"): 300308.SZ rockets to new high while 300502.SZ crashes after upgrade
    b_lead = _make_synthetic_bars("300308.SZ", n_days=260, start_price=40.0, daily_drift=0.0035)
    b_lag = _make_synthetic_bars(
        "300502.SZ", n_days=260, start_price=50.0, daily_drift=0.004, crash_after=150
    )
    b_idx = _make_synthetic_bars("000300.SH", n_days=260, start_price=3500.0, daily_drift=0.0005)
    b_sw = _make_synthetic_bars("801770.SI", n_days=260, start_price=2800.0, daily_drift=0.001)
    d_trigger = str(b_lead.iloc[145]["trade_date"])

    bar_cols = [
        "symbol",
        "trade_date",
        "asset_type",
        "open",
        "high",
        "low",
        "close",
        "preclose",
        "volume",
        "amount",
        "turnover_rate_pct",
        "pct_chg",
        "pe_ttm",
        "pb_mrq",
        "ps_ttm",
        "is_st",
        "available_at",
        "pit_basis",
        "source",
    ]
    with connect_research(db_path=db_path) as conn:
        for df_b, atype in [
            (b_lead, "stock"),
            (b_lag, "stock"),
            (b_idx, "benchmark"),
            (b_sw, "sw1"),
        ]:
            upsert_many(
                conn,
                "bars_daily_raw",
                bar_cols,
                [
                    (
                        r["symbol"],
                        r["trade_date"],
                        atype,
                        r["open"],
                        r["high"],
                        r["low"],
                        r["close"],
                        r["preclose"],
                        r["volume"],
                        r["amount"],
                        r["turnover_rate_pct"],
                        r["pct_chg"],
                        r["pe_ttm"],
                        r["pb_mrq"],
                        r["ps_ttm"],
                        r["is_st"],
                        r["available_at"],
                        "vendor_native",
                        "synthetic",
                    )
                    for _, r in df_b.iterrows()
                ],
            )
        upsert_many(
            conn,
            "market_regime_daily",
            [
                "trade_date",
                "available_at",
                "regime_label",
                "fan_rotation_speed",
                "bubble_temp_score",
            ],
            [(str(d), str(d), "bull", 55.0, 50.0) for d in b_lead["trade_date"]],
        )
        # Positive PIT earnings growth disclosed on d_trigger for BOTH same-sector stocks
        upsert_many(
            conn,
            "financial_records_pit",
            [
                "symbol",
                "business_date",
                "available_at",
                "pit_basis",
                "report_type",
                "metric_key",
                "yoy_ni",
                "forecast_chg_up",
                "source",
            ],
            [
                (
                    "300308.SZ",
                    "2024-06-30",
                    d_trigger,
                    "official_release",
                    "growth",
                    "summary",
                    0.85,
                    None,
                    "test",
                ),
                (
                    "300502.SZ",
                    "2024-06-30",
                    d_trigger,
                    "official_release",
                    "growth",
                    "summary",
                    0.72,
                    None,
                    "test",
                ),
            ],
        )
        upsert_many(
            conn,
            "macro_series_pit",
            [
                "series_id",
                "business_date",
                "available_at",
                "pit_basis",
                "value",
                "frequency",
                "release_lag_days",
                "source",
            ],
            [
                (
                    "CN_M1_M2_SCISSORS",
                    "2024-05-28",
                    "2024-06-15",
                    "derived_reference",
                    -2.5,
                    "monthly",
                    18,
                    "test",
                ),
                (
                    "CN_M1_M2_SCISSORS",
                    "2024-10-28",
                    "2024-11-15",
                    "derived_reference",
                    1.2,
                    "monthly",
                    18,
                    "test",
                ),
            ],
        )

    veto_res = run_full_market_veto_gate(
        symbols=["300308.SZ", "300502.SZ"],
        workers=1,
        sync_risk_events=False,
        db_path=db_path,
        lake_root=lake_root,
    )
    assert veto_res["status"] == "succeeded"

    ev_res = build_major_event_timeline_pit(db_path=db_path, lake_root=lake_root)
    assert isinstance(ev_res["events_written"], int)

    attr_res = run_four_dim_attribution_v2(
        symbols=["300308.SZ", "300502.SZ"],
        workers=1,
        sync_sw1=False,
        build_events=False,
        db_path=db_path,
        lake_root=lake_root,
    )
    assert attr_res["status"] == "succeeded"
    assert attr_res["waves_written"] > 0

    # Same-sector upgrade divergence detection
    div_res = analyze_sector_divergence_decision_tree(
        db_path=db_path,
        lake_root=lake_root,
        start_date="2024-01-01",
    )
    assert div_res["events_persisted"] >= 1
    with connect_research(db_path=db_path, readonly=True) as conn:
        ev = conn.execute(
            "SELECT leader_symbol, laggard_symbol, trade_date, available_at, details_json FROM sector_divergence_events"
        ).fetchone()
        assert ev is not None
        assert ev["leader_symbol"] == "300308.SZ"
        assert ev["laggard_symbol"] == "300502.SZ"
        # Strict PIT: available_at MUST be >= both stocks' forward 60d completion dates (> trade_date!)
        det = json.loads(ev["details_json"])
        assert ev["available_at"] > ev["trade_date"]
        assert ev["available_at"] >= det["leader_fwd60_end_date"]
        assert ev["available_at"] >= det["laggard_fwd60_end_date"]

    # Subset runs MUST NOT delete unrelated stocks' rows in veto_flags_daily or waves_dual_level
    run_full_market_veto_gate(
        symbols=["300308.SZ"],
        workers=1,
        sync_risk_events=False,
        db_path=db_path,
        lake_root=lake_root,
    )
    run_four_dim_attribution_v2(
        symbols=["300308.SZ"],
        workers=1,
        sync_sw1=False,
        build_events=False,
        db_path=db_path,
        lake_root=lake_root,
    )
    with connect_research(db_path=db_path, readonly=True) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM veto_flags_daily WHERE symbol = '300502.SZ'"
            ).fetchone()[0]
            > 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM waves_dual_level WHERE symbol = '300502.SZ'"
            ).fetchone()[0]
            > 0
        )

    # Consensus EPS revision MUST NOT compare across different forecast_year / institution
    mixed_cons = pd.DataFrame(
        [
            {
                "available_at": "2025-02-01",
                "forecast_year": 2025,
                "institution": "__CONSENSUS__",
                "metric_key": "eps",
                "value_num": 10.0,
            },
            {
                "available_at": "2025-02-05",
                "forecast_year": 2026,
                "institution": "__CONSENSUS__",
                "metric_key": "eps",
                "value_num": 15.0,
            },
        ]
    )
    snap_mixed = extract_wave_pre_start_4d_snapshot(
        t_start="2025-03-01",
        pre_row=None,
        reg_info={},
        s_fin=pd.DataFrame(),
        s_hld_cnt=pd.DataFrame(),
        s_hld_inst=pd.DataFrame(),
        s_cons=mixed_cons,
        s_ev=pd.DataFrame(),
        veto_dates=set(),
        macro_lookup={},
    )
    assert snap_mixed["consensus_eps_rev_pct"] is None

    # Synthetic CART decision tree separation & NaN-conservation check (zero silent sample dropout!)
    rng = np.random.default_rng(42)
    n = 120
    pe_vals = np.concatenate([rng.uniform(65, 120, 60), rng.uniform(15, 35, 60)])
    pe_vals[:10] = np.nan
    tree_df = pd.DataFrame(
        {
            "ret_60d_pre": np.concatenate(
                [rng.uniform(0.45, 0.90, 60), rng.uniform(-0.10, 0.25, 60)]
            ),
            "pe_ttm": pe_vals,
            "chip_profit_frac": np.concatenate(
                [rng.uniform(0.85, 0.99, 60), rng.uniform(0.30, 0.65, 60)]
            ),
            "chip_overhead": rng.uniform(0.1, 0.4, n),
            "holder_chg_pct": np.concatenate([rng.uniform(10, 35, 60), rng.uniform(-15, 2, 60)]),
            "inst_total_ratio_pct": rng.uniform(5, 35, n),
            "turnover_ratio_20d": rng.uniform(0.8, 2.0, n),
            "is_vetoed": np.zeros(n),
            "fan_rotation_speed": rng.uniform(40, 80, n),
            "is_crash": np.concatenate([np.ones(60, dtype=int), np.zeros(60, dtype=int)]),
        }
    )
    cart = fit_pit_cart_tree(tree_df, max_depth=2, min_samples_leaf=10)
    assert cart["sample_count"] == 120
    assert cart["tree"]["left_le"]["n"] + cart["tree"]["right_gt"]["n"] == cart["tree"]["n"]
    assert (
        cart["tree"]["left_le"]["crash_rate_pct"] < 15.0
        or cart["tree"]["right_gt"]["crash_rate_pct"] > 85.0
    )
    assert len(cart["feature_importances"]) >= 1

    # Pure-noise feature with NaNs must NOT produce phantom Gini gain by dropping NaNs
    noise_df = pd.DataFrame(
        {
            "pe_ttm": [np.nan] * 20 + [10.0] * 20 + [20.0] * 20,
            "is_crash": [1] * 10 + [0] * 10 + [1] * 10 + [0] * 10 + [1] * 10 + [0] * 10,
        }
    )
    cart_noise = fit_pit_cart_tree(
        noise_df, feature_cols=("pe_ttm",), max_depth=2, min_samples_leaf=10
    )
    assert "split_feature" not in cart_noise["tree"]

    # Attribution 4D PIT truncation invariance gate
    pit_chk = verify_attribution_pit_invariance(
        db_path=db_path,
        symbols=["300308.SZ", "300502.SZ"],
        cutoff_date=str(b_lead.iloc[180]["trade_date"]),
    )
    assert pit_chk["passed"] is True
    assert pit_chk["points_checked"] > 0
