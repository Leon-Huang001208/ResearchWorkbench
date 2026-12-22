"""Black-box acceptance & regression tests for Milestone C (Track V3-C) PIT Alpha Cockpit API.

100% offline deterministic using `tmp_path` SQLite fixtures + FastAPI `TestClient`.
Safe under `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk`.
"""

from __future__ import annotations

import importlib
import json
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.research_web.main import create_app


def _seed_cockpit_lake(root: Path) -> Path:
    db_path = root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    chart_dir = root / "00-intake" / "chart_specs"
    chart_dir.mkdir(parents=True, exist_ok=True)
    (chart_dir / "spec_ai_capex.json").write_text(
        json.dumps({"id": "spec_ai_capex", "title": "AI Capex"}), encoding="utf-8"
    )
    (chart_dir / "spec_gold_real_yield.json").write_text(
        json.dumps({"id": "spec_gold_real_yield", "title": "Gold vs Real Yield"}), encoding="utf-8"
    )
    runs_dir = root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    (runs_dir / "latest_pipeline_receipt.json").write_text(
        json.dumps({"as_of_date": "2026-12-12", "status": "ok"}), encoding="utf-8"
    )

    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT,
            name TEXT,
            asset_type TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT,
            asset_type TEXT,
            trade_date TEXT,
            close REAL,
            low REAL
        );
        CREATE TABLE market_regime_daily (
            trade_date TEXT PRIMARY KEY,
            regime_label TEXT,
            trend_score REAL,
            fan_rotation_speed REAL,
            bubble_temp_score REAL,
            growth_vs_value_20d REAL,
            sentiment_phase TEXT
        );
        CREATE TABLE macro_allocation_signals (
            trade_date TEXT PRIMARY KEY,
            regime_label TEXT,
            equity_weight REAL,
            bond_weight REAL,
            gold_weight REAL,
            cash_weight REAL,
            signals_json TEXT
        );
        CREATE TABLE veto_flags_daily (
            symbol TEXT,
            trade_date TEXT,
            is_vetoed INTEGER,
            veto_reasons_json TEXT
        );
        CREATE TABLE framework_backtest_ledgers (
            framework_id TEXT PRIMARY KEY,
            as_of_date TEXT,
            oos_cagr REAL,
            oos_sharpe REAL,
            oos_max_dd REAL,
            quant_audit_pass INTEGER,
            details_json TEXT
        );
        CREATE TABLE pattern_probability_cards (
            pattern_id TEXT PRIMARY KEY,
            oos_is_win_rate REAL,
            oos_out_win_rate REAL,
            oos_stability_pass INTEGER
        );
        CREATE TABLE quant_factor_catalog (
            factor_id TEXT PRIMARY KEY,
            factor_name TEXT,
            category TEXT,
            formula_desc TEXT,
            oos_ic REAL,
            oos_rank_ic REAL,
            oos_icir REAL,
            quant_audit_status TEXT,
            updated_at TEXT,
            metadata_json TEXT
        );
        CREATE TABLE index_daily_bars (
            symbol TEXT,
            name TEXT,
            kind TEXT,
            trade_date TEXT,
            close REAL
        );
        CREATE TABLE industry_alt_series_pit (
            series_id TEXT,
            domain_tag TEXT,
            business_date TEXT,
            value REAL,
            unit TEXT
        );
        CREATE TABLE trade_decision_journal (
            entry_id TEXT PRIMARY KEY,
            symbol TEXT NOT NULL,
            action TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            framework_id TEXT,
            stop_loss_price REAL,
            snapshot_7d_json TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        """)

    conn.executemany(
        "INSERT INTO dim_assets (symbol, name, asset_type) VALUES (?, ?, ?)",
        [
            ("600519.SH", "贵州茅台", "stock"),
            ("300750.SZ", "宁德时代", "stock"),
            ("600608.SH", "ST沪科", "stock"),
        ],
    )

    start_day = date(2026, 9, 1)
    for idx in range(30):
        day = (start_day + timedelta(days=idx)).isoformat()
        px_mt = 1500.0 + idx * 5.0
        px_catl = 240.0 + idx * 1.2
        conn.execute(
            "INSERT INTO bars_daily_raw (symbol, asset_type, trade_date, close, low) VALUES (?, 'stock', ?, ?, ?)",
            ("600519.SH", day, px_mt, px_mt - 8.0),
        )
        conn.execute(
            "INSERT INTO bars_daily_raw (symbol, asset_type, trade_date, close, low) VALUES (?, 'stock', ?, ?, ?)",
            ("300750.SZ", day, px_catl, px_catl - 3.0),
        )

    conn.execute("""
        INSERT INTO market_regime_daily
        (trade_date, regime_label, trend_score, fan_rotation_speed, bubble_temp_score, growth_vs_value_20d, sentiment_phase)
        VALUES ('2026-12-12', 'sideways_rotation', 61.5, 74.2, 38.0, 3.45, 'warm')
        """)

    macro_signals = {
        "regime_headline": "震荡轮动市：控回撤优先，保留高景气主线",
        "cash_and_shield_weight": 0.35,
        "active_frameworks": [
            {"framework_id": "fw_quality_moat", "name": "质量护城河", "suggested_weight": 0.40},
            {"framework_id": "fw_ai_cycle", "name": "AI 景气趋势", "suggested_weight": 0.25},
        ],
        "dormant_frameworks": [
            {"framework_id": "fw_deep_value_dormant", "name": "深度反转", "reason": "RED_SUSPEND"},
        ],
    }
    conn.execute(
        """
        INSERT INTO macro_allocation_signals
        (trade_date, regime_label, equity_weight, bond_weight, gold_weight, cash_weight, signals_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "2026-12-12",
            "sideways_rotation",
            0.60,
            0.20,
            0.10,
            0.10,
            json.dumps(macro_signals, ensure_ascii=False),
        ),
    )

    conn.executemany(
        "INSERT INTO veto_flags_daily (symbol, trade_date, is_vetoed, veto_reasons_json) VALUES (?, ?, ?, ?)",
        [
            (
                "600608.SH",
                "2026-12-12",
                1,
                json.dumps(["ST退市警示", "连续三年扣非亏损"], ensure_ascii=False),
            ),
            ("600519.SH", "2026-12-12", 0, "[]"),
        ],
    )

    frameworks = [
        (
            "fw_quality_moat",
            "2026-12-12",
            18.5,
            1.25,
            -9.0,
            1,
            {
                "selected_evergreen": True,
                "name": "质量护城河",
                "school": "巴菲特-芒格护城河学派",
                "is_metrics": {"max_dd_pct": -10.5},
                "with_kill_switch": {
                    "cagr_pct": 18.5,
                    "sharpe": 1.25,
                    "max_dd_pct": -9.0,
                    "calmar": 2.06,
                },
                "always_invested": {"cagr_pct": 13.1, "sharpe": 0.82, "max_dd_pct": -22.4},
                "kill_switch_ablation": {"dd_reduction_pct": 13.4},
                "kill_switch_rule": "regime != bear and erp >= 2.0",
                "cash_period_ratio_pct": 18.0,
            },
        ),
        (
            "fw_ai_cycle",
            "2026-12-12",
            4.2,
            0.28,
            -13.5,
            1,
            {
                "selected_evergreen": True,
                "name": "AI 景气趋势",
                "school": "欧奈尔 CANSLIM",
                "is_metrics": {"max_dd_pct": -11.0},
                "with_kill_switch": {
                    "cagr_pct": 4.2,
                    "sharpe": 0.28,
                    "max_dd_pct": -13.5,
                    "calmar": 0.31,
                },
                "always_invested": {"cagr_pct": 1.0, "sharpe": 0.08, "max_dd_pct": -29.0},
                "kill_switch_ablation": {"dd_reduction_pct": 15.5},
            },
        ),
        (
            "fw_deep_value_dormant",
            "2026-12-12",
            -7.5,
            0.05,
            -24.0,
            0,
            {
                "selected_evergreen": True,
                "name": "深度反转",
                "school": "格雷厄姆烟蒂",
                "is_metrics": {"max_dd_pct": -12.0},
                "with_kill_switch": {
                    "cagr_pct": -7.5,
                    "sharpe": 0.05,
                    "max_dd_pct": -24.0,
                    "calmar": -0.31,
                },
                "always_invested": {"cagr_pct": -11.0, "sharpe": -0.1, "max_dd_pct": -36.0},
                "kill_switch_ablation": {"dd_reduction_pct": 12.0},
            },
        ),
        (
            "fw_unselected_noise",
            "2026-12-12",
            1.0,
            0.1,
            -15.0,
            1,
            {"selected_evergreen": False, "name": "未入选对照"},
        ),
    ]
    conn.executemany(
        """
        INSERT INTO framework_backtest_ledgers
        (framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd, quant_audit_pass, details_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (fid, dt, cagr, sh, dd, ok, json.dumps(det, ensure_ascii=False))
            for fid, dt, cagr, sh, dd, ok, det in frameworks
        ],
    )

    conn.executemany(
        "INSERT INTO pattern_probability_cards (pattern_id, oos_is_win_rate, oos_out_win_rate, oos_stability_pass) VALUES (?, ?, ?, ?)",
        [
            ("pat_green", 0.58, 0.56, 1),
            ("pat_yellow", 0.55, 0.51, 0),
            ("pat_red", 0.62, 0.45, 0),
        ],
    )

    factors = [
        (
            "fac_roe_ttm",
            "ROE(TTM)质量",
            "quality",
            "net_profit_ttm / avg_equity",
            0.0421,
            0.0512,
            1.84,
            "passed",
            "2026-12-12",
            {
                "neutral_rank_ic_mean": 0.046,
                "neutral_icir": 1.62,
                "monotonicity_spearman": 0.90,
                "annual_turnover": 1.4,
                "long_only_with_cash_switch_metrics": {"cagr_pct": 16.8, "max_dd_pct": -11.2},
                "long_only_metrics": {"max_dd_pct": -24.5},
            },
        ),
        (
            "fac_mom_20d",
            "20日行业超额动量",
            "momentum",
            "ret_20d - sw1_ret_20d",
            0.0310,
            0.0388,
            1.21,
            "passed",
            "2026-12-12",
            {
                "neutral_rank_ic_mean": 0.033,
                "monotonicity_spearman": 0.80,
                "long_only_with_cash_switch_metrics": {"cagr_pct": 14.1, "max_dd_pct": -14.0},
                "long_only_metrics": {"max_dd_pct": -28.0},
            },
        ),
        (
            "fac_ep_value",
            "盈利收益率 EP",
            "value",
            "1 / pe_ttm",
            0.0150,
            0.0185,
            0.65,
            "pending",
            "2026-12-12",
            {
                "neutral_rank_ic_mean": 0.016,
                "monotonicity_spearman": 0.60,
                "long_only_with_cash_switch_metrics": {"cagr_pct": 8.4, "max_dd_pct": -16.8},
                "long_only_metrics": {"max_dd_pct": -31.2},
            },
        ),
        (
            "fac_overfit_noise",
            "高频反转噪声",
            "momentum",
            "rev_1d_zscore",
            -0.005,
            -0.008,
            -0.25,
            "failed_replication",
            "2026-12-12",
            {
                "neutral_rank_ic_mean": -0.007,
                "monotonicity_spearman": 0.10,
                "long_only_with_cash_switch_metrics": {"cagr_pct": -2.1, "max_dd_pct": -29.0},
                "long_only_metrics": {"max_dd_pct": -42.0},
            },
        ),
    ]
    conn.executemany(
        """
        INSERT INTO quant_factor_catalog
        (factor_id, factor_name, category, formula_desc, oos_ic, oos_rank_ic, oos_icir, quant_audit_status, updated_at, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (fid, fn, cat, fdesc, ic, ric, icir, st, upd, json.dumps(meta, ensure_ascii=False))
            for fid, fn, cat, fdesc, ic, ric, icir, st, upd, meta in factors
        ],
    )

    # Seed all 31 SW1 industries with 65 bars each so 5D/20D/60D/60D_DD are populated.
    base_dt = date(2026, 9, 1)
    for ind_idx in range(31):
        sym = f"801{100 + ind_idx}.SI"
        name = f"申万行业{ind_idx + 1:02d}"
        slope = 3.5 - ind_idx * 0.18
        for bar_idx in range(65):
            dt = (base_dt + timedelta(days=bar_idx)).isoformat()
            # Introduce a small pullback around bar 35 to make max_dd_60d non-zero
            dip = -45.0 if 30 <= bar_idx <= 36 else 0.0
            close_px = max(500.0, 2000.0 + bar_idx * slope + dip)
            conn.execute(
                "INSERT INTO index_daily_bars (symbol, name, kind, trade_date, close) VALUES (?, ?, 'sw1', ?, ?)",
                (sym, name, dt, round(close_px, 2)),
            )

    conn.executemany(
        "INSERT INTO industry_alt_series_pit (series_id, domain_tag, business_date, value, unit) VALUES (?, ?, ?, ?, ?)",
        [
            ("ALT_AI_GPU_UTIL", "电子", "2026-12-01", 86.2, "%"),
            ("ALT_AI_GPU_UTIL", "电子", "2026-12-12", 91.4, "%"),
            ("ALT_MAOTAI_WHOLESALE", "食品饮料", "2026-12-12", 2280.0, "元/瓶"),
        ],
    )

    conn.commit()
    conn.close()
    return db_path


def test_wheel_isolation_without_research_engine(tmp_path, monkeypatch):
    """Importing and calling `pit_cockpit_routes` succeeds when `research_engine` is unavailable."""
    lake = tmp_path / "isolated_lake"
    _seed_cockpit_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))

    for mod_name in list(sys.modules):
        if mod_name == "research_engine" or mod_name.startswith("research_engine."):
            monkeypatch.delitem(sys.modules, mod_name, raising=False)
    for blocked in (
        "research_engine",
        "research_engine.backtest",
        "research_engine.backtest.trade_journal",
        "research_engine.ingest",
        "research_engine.ingest.lake_store",
        "research_engine.ops",
        "research_engine.ops.decay_monitor",
    ):
        monkeypatch.setitem(sys.modules, blocked, None)

    import app.research_web.pit_cockpit_routes as mod

    reloaded = importlib.reload(mod)
    assert reloaded.router.prefix == "/api/research/pit-cockpit"

    isolated_app = FastAPI()
    isolated_app.include_router(reloaded.router)
    isolated_client = TestClient(isolated_app)
    r_iso = isolated_client.get("/api/research/pit-cockpit/overview")
    assert r_iso.status_code == 200
    assert r_iso.json()["available"] is True

    client = TestClient(create_app())
    resp = client.get("/api/research/pit-cockpit/overview")
    assert resp.status_code == 200
    assert resp.json()["available"] is True


def test_missing_lake_degrades_gracefully_and_guards_writes(monkeypatch):
    """Under RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk, GET endpoints return 200 available=False."""
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", "/dev/null/no-workdisk")
    client = TestClient(create_app())

    for path in (
        "/api/research/pit-cockpit/overview",
        "/api/research/pit-cockpit/overview?profile=balanced",
        "/api/research/pit-cockpit/factors",
        "/api/research/pit-cockpit/industries",
        "/api/research/pit-cockpit/journal",
    ):
        resp = client.get(path)
        assert resp.status_code == 200, (path, resp.text)
        body = resp.json()
        assert body["available"] is False
        assert body["reason"] == "pit_lake_not_found"

    # Writes without explicit user action fail closed with 403; with header fail with 503 when lake is missing.
    no_header_post = client.post(
        "/api/research/pit-cockpit/journal",
        json={"symbol": "600519", "action": "buy", "trade_date": "2026-12-12"},
    )
    assert no_header_post.status_code == 403
    assert no_header_post.json()["detail"] == "explicit_user_action_required"

    missing_lake_post = client.post(
        "/api/research/pit-cockpit/journal",
        headers={"X-Research-User-Action": "?1"},
        json={"symbol": "600519", "action": "buy", "trade_date": "2026-12-12"},
    )
    assert missing_lake_post.status_code == 503
    assert missing_lake_post.json()["detail"] == "pit_lake_not_found"


def test_overview_dual_profile_decay_ablation_and_veto(tmp_path, monkeypatch):
    lake = tmp_path / "lake"
    _seed_cockpit_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    r_agg = client.get("/api/research/pit-cockpit/overview?profile=aggressive")
    r_bal = client.get("/api/research/pit-cockpit/overview?profile=balanced")
    assert r_agg.status_code == 200
    assert r_bal.status_code == 200

    agg = r_agg.json()
    bal = r_bal.json()
    assert agg["available"] is True
    assert agg["market_state"]["regime_label"] == "sideways_rotation"
    assert agg["market_state"]["trend_score"] == 61.5
    assert (
        agg["allocation"]["asset_bar"]["equity_pct"] > bal["allocation"]["asset_bar"]["equity_pct"]
    )
    assert agg["allocation"]["asset_bar"]["equity_pct"] == 60.0
    assert agg["allocation"]["asset_bar"]["bond_pct"] == 20.0
    assert agg["allocation"]["asset_bar"]["gold_pct"] == 10.0
    assert agg["allocation"]["asset_bar"]["cash_pct"] == 10.0
    assert bal["allocation"]["asset_bar"]["equity_pct"] == 42.0
    assert bal["allocation"]["asset_bar"]["bond_pct"] == 29.0
    assert bal["allocation"]["asset_bar"]["gold_pct"] == 14.5
    assert bal["allocation"]["asset_bar"]["cash_pct"] == 14.5
    assert agg["allocation"]["asset_bar"]["risk_multiplier"] == 1.0
    assert bal["allocation"]["asset_bar"]["risk_multiplier"] == 0.7
    assert len(agg["allocation"]["active_frameworks"]) == 2
    assert len(agg["allocation"]["dormant_frameworks"]) == 1

    decay = agg["decay_monitor"]
    assert decay["summary"] == {
        "frameworks_total": 3,
        "frameworks_green": 1,
        "frameworks_yellow": 1,
        "frameworks_red": 1,
        "patterns_total": 3,
        "patterns_green": 1,
        "patterns_yellow": 1,
        "patterns_red": 1,
    }
    by_id = {fw["framework_id"]: fw for fw in decay["frameworks"]}
    assert "fw_unselected_noise" not in by_id
    assert by_id["fw_quality_moat"]["status"] == "GREEN_HEALTHY"
    assert by_id["fw_quality_moat"]["with_kill_switch"]["cagr_pct"] == 18.5
    assert by_id["fw_quality_moat"]["always_invested"]["max_dd_pct"] == -22.4
    assert by_id["fw_quality_moat"]["dd_reduction_pct"] == 13.4
    assert by_id["fw_ai_cycle"]["status"] == "YELLOW_DECAY_WATCH"
    assert by_id["fw_deep_value_dormant"]["status"] == "RED_SUSPEND"

    assert agg["veto_summary"]["veto_count"] == 1
    assert agg["veto_summary"]["items"][0]["symbol"] == "600608.SH"
    assert agg["veto_summary"]["items"][0]["name"] == "ST沪科"
    assert agg["intake_summary"]["chart_specs_count"] == 2
    assert agg["intake_summary"]["receipt_available"] is True
    assert agg["intake_summary"]["as_of_date"] == "2026-12-12"


def test_factors_filtering_sorting_and_limit(tmp_path, monkeypatch):
    lake = tmp_path / "lake"
    _seed_cockpit_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    all_resp = client.get("/api/research/pit-cockpit/factors").json()
    assert all_resp["available"] is True
    assert all_resp["total"] == 4
    assert all_resp["categories"] == ["momentum", "quality", "value"]
    assert [f["factor_id"] for f in all_resp["factors"]] == [
        "fac_roe_ttm",
        "fac_mom_20d",
        "fac_ep_value",
        "fac_overfit_noise",
    ]
    assert all_resp["factors"][0]["neutral_rank_ic"] == 0.046
    assert all_resp["factors"][0]["monotonicity_spearman"] == 0.90

    cat_resp = client.get(
        "/api/research/pit-cockpit/factors?category=momentum&audit_status=passed"
    ).json()
    assert cat_resp["total"] == 1
    assert cat_resp["factors"][0]["factor_id"] == "fac_mom_20d"

    q_resp = client.get("/api/research/pit-cockpit/factors?q=pe_ttm&sort_by=factor_id").json()
    assert q_resp["total"] == 1
    assert q_resp["factors"][0]["factor_id"] == "fac_ep_value"

    lim_resp = client.get("/api/research/pit-cockpit/factors?sort_by=oos_cagr&limit=2").json()
    assert lim_resp["total"] == 4
    assert [f["factor_id"] for f in lim_resp["factors"]] == ["fac_roe_ttm", "fac_mom_20d"]

    max_lim_resp = client.get("/api/research/pit-cockpit/factors?limit=500")
    assert max_lim_resp.status_code == 200
    assert len(max_lim_resp.json()["factors"]) == 4
    assert client.get("/api/research/pit-cockpit/factors?limit=501").status_code == 422


def test_industries_31_sw1_and_alt_series(tmp_path, monkeypatch):
    lake = tmp_path / "lake"
    _seed_cockpit_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    resp = client.get("/api/research/pit-cockpit/industries")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert body["total"] == 31
    assert len(body["industries"]) == 31
    first = body["industries"][0]
    assert first["ret_5d_pct"] is not None
    assert first["ret_20d_pct"] is not None
    assert first["ret_60d_pct"] is not None
    assert first["max_dd_60d_pct"] <= 0.0

    # Latest alt_series point per series_id is selected
    alt_by_id = {row["series_id"]: row for row in body["alt_series"]}
    assert alt_by_id["ALT_AI_GPU_UTIL"]["business_date"] == "2026-12-12"
    assert alt_by_id["ALT_AI_GPU_UTIL"]["value"] == 91.4
    assert alt_by_id["ALT_MAOTAI_WHOLESALE"]["domain_tag"] == "食品饮料"

    top5 = client.get("/api/research/pit-cockpit/industries?sort_by=name&limit=5").json()
    assert top5["total"] == 31
    assert [item["name"] for item in top5["industries"]] == [
        "申万行业01",
        "申万行业02",
        "申万行业03",
        "申万行业04",
        "申万行业05",
    ]


def test_journal_full_crud_discipline_and_validation(tmp_path, monkeypatch):
    lake = tmp_path / "lake"
    db_path = _seed_cockpit_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    # 1. Extra forbidden field -> 422
    bad_extra = client.post(
        "/api/research/pit-cockpit/journal",
        headers={"X-Research-User-Action": "?1"},
        json={
            "symbol": "600519",
            "action": "buy",
            "trade_date": "2026-12-12",
            "unexpected_field": 123,
        },
    )
    assert bad_extra.status_code == 422

    # 2. POST without header -> 403
    no_hdr = client.post(
        "/api/research/pit-cockpit/journal",
        json={"symbol": "600519", "action": "buy", "trade_date": "2026-12-12"},
    )
    assert no_hdr.status_code == 403
    assert no_hdr.json()["detail"] == "explicit_user_action_required"

    # 3. POST valid entry -> 201, persisted and enriched
    created_resp = client.post(
        "/api/research/pit-cockpit/journal",
        headers={"X-Research-User-Action": "?1"},
        json={
            "symbol": "600519",
            "action": "buy",
            "trade_date": "2026-09-25",
            "planned_price": 1500.0,
            "fill_price": 1503.0,
            "stop_loss_price": 1420.0,
            "target_price": 1800.0,
            "position_size_pct": 15.0,
            "framework_id": "fw_quality_moat",
            "notes": "护城河龙一建仓",
        },
    )
    assert created_resp.status_code == 201, created_resp.text
    created = created_resp.json()
    assert created["created"] is True
    entry = created["entry"]
    entry_id = entry["entry_id"]
    assert entry["symbol"] == "600519.SH"
    assert entry["name"] == "贵州茅台"
    assert entry["slippage_bps"] == 20.0
    assert entry["latest_close"] == 1645.0
    assert entry["distance_to_stop_pct"] == round((1645.0 - 1420.0) / 1645.0 * 100.0, 2)
    assert entry["discipline_clean"] is True
    assert entry["seven_dim_snapshot"]["pit_reference_close"] is not None

    # Verify persisted directly in SQLite
    with sqlite3.connect(db_path) as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM trade_decision_journal WHERE entry_id = ?", (entry_id,)
        ).fetchone()[0]
        assert cnt == 1

    # 4. POST a discipline-violating entry (vetoed stock + RED_SUSPEND framework)
    viol_resp = client.post(
        "/api/research/pit-cockpit/journal",
        headers={"X-Research-User-Action": "?1"},
        json={
            "symbol": "600608.SH",
            "action": "buy",
            "trade_date": "2026-12-12",
            "framework_id": "fw_deep_value_dormant",
            "notes": "逆势博弈测试",
        },
    )
    assert viol_resp.status_code == 201
    viol_entry = viol_resp.json()["entry"]
    assert viol_entry["veto_triggered_at_entry"] is True
    assert viol_entry["discipline_clean"] is False
    assert any("VIOLATION_BOUGHT_VETOED_STOCK" in v for v in viol_entry["discipline_violations"])
    assert any("VIOLATION_TRADED_RED_KILL_SWITCH" in v for v in viol_entry["discipline_violations"])

    listing = client.get("/api/research/pit-cockpit/journal").json()
    assert listing["available"] is True
    assert listing["stats"]["total_decisions"] == 2
    assert listing["stats"]["open_count"] == 2
    assert listing["stats"]["avg_slippage_bps"] == 20.0
    assert listing["stats"]["veto_violation_count"] == 1
    assert listing["stats"]["framework_red_violation_count"] == 1
    assert listing["stats"]["discipline_violation_count"] == 1

    # Filter by 6-digit symbol
    filtered = client.get("/api/research/pit-cockpit/journal?symbol=600519").json()
    assert len(filtered["entries"]) == 1
    assert filtered["entries"][0]["entry_id"] == entry_id

    # 5. PATCH without header -> 403; unknown entry_id -> 404
    assert (
        client.patch(
            f"/api/research/pit-cockpit/journal/{entry_id}",
            json={"stop_loss_price": 1480.0},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            "/api/research/pit-cockpit/journal/nonexistent_id",
            headers={"X-Research-User-Action": "?1"},
            json={"stop_loss_price": 1480.0},
        ).status_code
        == 404
    )

    # PATCH fill_price and action first (verifies slippage & action update)
    patched_fill = client.patch(
        f"/api/research/pit-cockpit/journal/{entry_id}",
        headers={"X-Research-User-Action": "?1"},
        json={"action": "hold", "fill_price": 1515.0},
    )
    assert patched_fill.status_code == 200
    assert patched_fill.json()["entry"]["action"] == "hold"
    assert patched_fill.json()["entry"]["fill_price"] == 1515.0
    assert patched_fill.json()["entry"]["slippage_bps"] == -100.0

    # PATCH stop-loss and restore action='buy' while closing position
    patched = client.patch(
        f"/api/research/pit-cockpit/journal/{entry_id}",
        headers={"X-Research-User-Action": "?1"},
        json={
            "action": "buy",
            "fill_price": 1503.0,
            "stop_loss_price": 1480.0,
            "status": "CLOSED",
            "exit_price": 1653.3,
            "exit_date": "2026-12-12",
            "lesson_learned": "严格执行移动止损后顺利止盈",
        },
    )
    assert patched.status_code == 200
    upd_entry = patched.json()["entry"]
    assert upd_entry["action"] == "buy"
    assert upd_entry["fill_price"] == 1503.0
    assert upd_entry["stop_loss_price"] == 1480.0
    assert upd_entry["status"] == "CLOSED"
    assert upd_entry["realized_pnl_pct"] == 10.0
    assert upd_entry["lesson_learned"] == "严格执行移动止损后顺利止盈"

    # 920xxx BSE symbol normalization on POST /journal
    bj_resp = client.post(
        "/api/research/pit-cockpit/journal",
        headers={"X-Research-User-Action": "?1"},
        json={"symbol": "920001", "action": "buy", "trade_date": "2026-12-12"},
    )
    assert bj_resp.status_code == 201, bj_resp.text
    bj_entry = bj_resp.json()["entry"]
    assert bj_entry["symbol"] == "920001.BJ"
    assert (
        client.delete(
            f"/api/research/pit-cockpit/journal/{bj_entry['entry_id']}",
            headers={"X-Research-User-Action": "?1"},
        ).status_code
        == 200
    )

    # 6. DELETE without header -> 403; valid delete -> 200; second delete -> 404
    assert client.delete(f"/api/research/pit-cockpit/journal/{entry_id}").status_code == 403
    del1 = client.delete(
        f"/api/research/pit-cockpit/journal/{entry_id}",
        headers={"X-Research-User-Action": "?1"},
    )
    assert del1.status_code == 200
    assert del1.json() == {"deleted": True, "entry_id": entry_id}

    del2 = client.delete(
        f"/api/research/pit-cockpit/journal/{entry_id}",
        headers={"X-Research-User-Action": "?1"},
    )
    assert del2.status_code == 404


def test_reads_enforce_mode_ro_and_openapi_parameter_descriptions(tmp_path, monkeypatch):
    lake = tmp_path / "lake"
    _seed_cockpit_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))

    import app.research_web.pit_cockpit_routes as routes_mod

    connect_calls: list[tuple[str, dict]] = []
    real_connect = sqlite3.connect

    def spy_connect(database, *args, **kwargs):
        connect_calls.append((str(database), dict(kwargs)))
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(routes_mod.sqlite3, "connect", spy_connect)

    app = create_app()
    client = TestClient(app)
    for url in (
        "/api/research/pit-cockpit/overview",
        "/api/research/pit-cockpit/factors",
        "/api/research/pit-cockpit/industries",
        "/api/research/pit-cockpit/journal",
    ):
        assert client.get(url).status_code == 200

    assert len(connect_calls) >= 4
    for target, kwargs in connect_calls:
        assert "mode=ro" in target
        assert kwargs.get("uri") is True

    # OpenAPI parameter description coverage for all pit-cockpit operations
    schema = app.openapi()
    cockpit_paths = {
        p: v for p, v in schema["paths"].items() if p.startswith("/api/research/pit-cockpit")
    }
    assert (
        len(cockpit_paths) == 13
    )  # /overview, /patterns, /factors, /industries, /vetoes, /veto-check, /journal, /journal/{entry_id}, /etf-universe, /etf-backtest, /alerts, /alerts/push, /handoff/report-draft
    for path, item in cockpit_paths.items():
        for method, operation in item.items():
            for param in operation.get("parameters") or []:
                desc = (param.get("description") or "").strip()
                assert (
                    desc
                ), f"Missing parameter description on {method.upper()} {path}: {param.get('name')}"


def test_workdisk_apfs_uuid_guard_fails_closed(monkeypatch):
    from app.research_web import pit_cockpit_routes as routes_mod

    monkeypatch.setattr(
        routes_mod.Path, "exists", lambda self: str(self) == routes_mod.WORKDISK_MOUNT
    )
    monkeypatch.setattr(
        routes_mod.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            args=["diskutil"],
            returncode=0,
            stdout=b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>VolumeUUID</key><string>00000000-0000-0000-0000-000000000000</string></dict></plist>',
        ),
    )
    with pytest.raises(HTTPException) as exc_info:
        routes_mod._verify_workdisk_identity_if_needed(
            Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3")
        )
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "workdisk_identity_mismatch"


def test_production_lake_store_schema_and_path_compatibility(tmp_path, monkeypatch):
    """Cockpit routes must resolve `<lake_root>/lake/research.sqlite3` and work on `lake_store.ensure_databases`."""
    from app.research_web import pit_cockpit_routes as routes_mod
    from research_engine.ingest.lake_store import ensure_databases

    assert routes_mod.WORKDISK_DEFAULT_ROOT == Path(
        "/Volumes/WorkDisk/Data/RWB/a_share_research_lake"
    )

    lake_root = tmp_path / "prod_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path)

    monkeypatch.delenv("RWB_RESEARCH_LAKE_ROOT", raising=False)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake_root))
    client = TestClient(create_app())

    for ep in ("overview", "factors", "industries", "journal"):
        resp = client.get(f"/api/research/pit-cockpit/{ep}")
        assert resp.status_code == 200, (ep, resp.text)
        assert resp.json()["available"] is True, (ep, resp.json())

    monkeypatch.delenv("RWB_PIT_LAKE_ROOT", raising=False)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake_root))

    created = client.post(
        "/api/research/pit-cockpit/journal",
        headers={"X-Research-User-Action": "?1"},
        json={
            "symbol": "600519",
            "action": "buy",
            "trade_date": "2026-12-12",
            "planned_price": 1500.0,
            "stop_loss_price": 1420.0,
        },
    )
    assert created.status_code == 201, created.text
    entry_id = created.json()["entry"]["entry_id"]

    patched = client.patch(
        f"/api/research/pit-cockpit/journal/{entry_id}",
        headers={"X-Research-User-Action": "?1"},
        json={"stop_loss_price": 1450.0, "status": "CLOSED", "exit_price": 1600.0},
    )
    assert patched.status_code == 200, patched.text

    deleted = client.delete(
        f"/api/research/pit-cockpit/journal/{entry_id}",
        headers={"X-Research-User-Action": "?1"},
    )
    assert deleted.status_code == 200, deleted.text


def test_journal_rejects_invalid_calendar_dates_and_malformed_symbols(tmp_path, monkeypatch):
    """POST/PATCH /journal must reject impossible calendar dates and whitespace/non-symbol inputs."""
    lake = tmp_path / "lake"
    _seed_cockpit_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())
    hdr = {"X-Research-User-Action": "?1"}

    for bad_date in ("2026-13-45", "2026-02-30", "12/12/2026"):
        resp = client.post(
            "/api/research/pit-cockpit/journal",
            headers=hdr,
            json={"symbol": "600519", "action": "buy", "trade_date": bad_date},
        )
        assert resp.status_code == 422, (bad_date, resp.text)

    for bad_symbol in ("   ", "600519.SH'; DROP TABLE--"):
        resp = client.post(
            "/api/research/pit-cockpit/journal",
            headers=hdr,
            json={"symbol": bad_symbol, "action": "buy", "trade_date": "2026-12-12"},
        )
        assert resp.status_code == 422, (bad_symbol, resp.text)

    ok = client.post(
        "/api/research/pit-cockpit/journal",
        headers=hdr,
        json={"symbol": "600519", "action": "buy", "trade_date": "2026-12-12"},
    )
    assert ok.status_code == 201
    entry_id = ok.json()["entry"]["entry_id"]

    bad_patch = client.patch(
        f"/api/research/pit-cockpit/journal/{entry_id}",
        headers=hdr,
        json={"status": "CLOSED", "exit_price": 1600.0, "exit_date": "2026-13-45"},
    )
    assert bad_patch.status_code == 422, bad_patch.text


def test_malformed_nested_json_and_zero_metric_sorting_are_safe(tmp_path, monkeypatch):
    """Non-dict nested JSON blobs must not raise 500, and 0.0 factor metrics must sort above negatives."""
    lake = tmp_path / "lake"
    db_path = _seed_cockpit_lake(lake)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO framework_backtest_ledgers
            (framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd, quant_audit_pass, details_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "fw_malformed_sub",
                "2026-12-12",
                5.0,
                0.5,
                -10.0,
                1,
                json.dumps(
                    {
                        "selected_evergreen": True,
                        "name": "畸形子字段对照",
                        "is_metrics": ["not-a-dict"],
                        "with_kill_switch": "not-a-dict",
                        "always_invested": 123,
                        "kill_switch_ablation": [],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute("""
            INSERT INTO quant_factor_catalog
            (factor_id, factor_name, category, formula_desc, oos_ic, oos_rank_ic, oos_icir, quant_audit_status, updated_at, metadata_json)
            VALUES
            ('fac_malformed_sub', '畸形子字段因子', 'value', 'x', 0.01, 0.01, 0.5, 'passed', '2026-12-12', '{"long_only_with_cash_switch_metrics": ["bad"], "long_only_metrics": "bad"}'),
            ('fac_zero_cagr', '零收益因子', 'value', 'x', 0.0, 0.0, 0.0, 'passed', '2026-12-12', '{"long_only_with_cash_switch_metrics": {"cagr_pct": 0.0}}')
            """)
        conn.commit()

    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    ov = client.get("/api/research/pit-cockpit/overview")
    assert ov.status_code == 200, ov.text
    assert ov.json()["available"] is True

    fac = client.get("/api/research/pit-cockpit/factors?sort_by=oos_cagr")
    assert fac.status_code == 200, fac.text
    ids = [row["factor_id"] for row in fac.json()["factors"]]
    assert ids.index("fac_zero_cagr") < ids.index("fac_overfit_noise"), ids


def test_pit_overview_and_resident_read_same_lake(tmp_path, monkeypatch, pit_offline):
    from app.research_web import pit_lake

    disk, local = tmp_path / "disk", tmp_path / "local?#"
    monkeypatch.setattr(pit_lake, "DEFAULT_ROOT", disk)
    monkeypatch.setattr(pit_lake, "LOCAL_ROOT", local)
    monkeypatch.setenv("RWB_RESEARCH_WIKI_ROOT", str(tmp_path / "wiki"))
    for key in (*pit_lake.ROOT_KEYS, "RWB_TENANT_MODE"):
        monkeypatch.delenv(key, raising=False)

    def seed(root, version):
        (root / "lake").mkdir(parents=True)
        db = sqlite3.connect(root / pit_lake.DB)
        with db:
            db.executescript("""
                CREATE TABLE market_regime_daily(trade_date, regime_label, trend_score,
                    fan_rotation_speed, bubble_temp_score, growth_vs_value_20d, sentiment_phase, erp_spread);
                CREATE TABLE index_daily_bars(kind, symbol, name, trade_date, close);
            """)
            db.execute(
                "INSERT INTO market_regime_daily VALUES('2026-04-21', ?, 1,2,3,4,'neutral',5)",
                (version,),
            )
        db.close()

    origin = "http://127.0.0.1:8088"
    client = TestClient(create_app(), base_url=origin, client=("127.0.0.1", 12345))

    def check(expected):
        overview = client.get("/api/research/pit-cockpit/overview")
        allocation = client.post(
            "/api/research/internal/pit/read",
            headers={"Origin": origin},
            json={"user_id": "alice", "name": "rwb_pit_allocate", "arguments": {}},
        )
        for reply, key in ((overview, "regime_label"), (allocation, "regime")):
            assert reply.status_code == 200
            assert str(tmp_path) not in reply.text
            data = reply.json()
            if expected.startswith("pit_lake_"):
                assert not data["available"] and data["reason"] == expected
            else:
                assert data["available"] and data["market_state"][key] == expected

    check("pit_lake_not_found")
    seed(local, "L2")
    check("L2")
    seed(disk, "D1")
    check("D1")
    local.rename(tmp_path / "offline")
    check("D1")
    (tmp_path / "offline").rename(local)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(local))
    check("L2")
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(disk))
    check("D1")
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(tmp_path / "missing"))
    check("pit_lake_not_found")
    broken = tmp_path / "broken"
    (broken / "lake").mkdir(parents=True)
    (broken / pit_lake.DB).write_bytes(b"not SQLite")
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(broken))
    check("pit_lake_read_error")
    monkeypatch.delenv("RWB_RESEARCH_LAKE_ROOT")
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(local))
    check("L2")
