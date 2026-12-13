"""Offline deterministic acceptance & regression suite for Milestone A (Track V3-A).

Covers:
1. Fail-closed & Keychain boundary (`MANUAL_REQUIRED`, `keychain_bypass_forbidden=True`).
2. 55-day Tinysoft window chunking (<60d contract), checkpoint resume, & adaptive backoff.
3. Huayuan MySQL (papers, CNE6, quant factors), Guosheng rotation, & Zhiqiu consensus/reports + quiet hours.
4. Early-history honesty audit (`"证据缺失"` before `DEFAULT_COMMERCIAL_FLOORS`).
5. Bond & yield curve backfill (`sync_bond_and_yield_curve_pit`) bypassing `ext_gjresearch`.
6. 17:30 `daily_post_close` L0 single-source fault isolation & guarded L2 P0 batch hook.
7. CLI `--dry-run`, `--audit-only`, and `MANUAL_REQUIRED` exit code 2.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import pytest

from research_engine.ingest import backfill_commercial_full_market as bcf
from research_engine.ingest.backfill_macro_industry_pit import sync_bond_and_yield_curve_pit
from research_engine.ingest.lake_store import (
    connect_knowledge,
    connect_research,
    ensure_databases,
    upsert_many,
)
from research_engine.ingest.rwb_commercial_adapter import (
    EARLY_HISTORY_MISSING_LABEL,
    MANUAL_REQUIRED_STATUS,
)
from scripts.pit_lake_schedule import run_daily_post_close


def _seed_lake(tmp_path: Path) -> tuple[Path, Path, Path]:
    lake_root = tmp_path / "lake_root"
    db_path = lake_root / "lake" / "research.sqlite3"
    knowledge_path = lake_root / "knowledge" / "knowledge.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=knowledge_path)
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
                "list_date",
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
                    "2001-08-27",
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
                    "2012-04-10",
                    "2026-12-13",
                    "test",
                ),
            ],
        )
    return lake_root, db_path, knowledge_path


# ---------------------------------------------------------------------------
# 1. Fail-Closed & Keychain Boundary
# ---------------------------------------------------------------------------


def test_fail_closed_manual_required_and_keychain_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lake_root, db_path, knowledge_path = _seed_lake(tmp_path)
    for var in ("RWB_DATAHUB_HTTP_URL", "RWB_HARNESS_PAT", "RWB_HARNESS_URL"):
        monkeypatch.delenv(var, raising=False)

    def _forbid_subprocess(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("subprocess/security CLI must never be called")

    monkeypatch.setattr(subprocess, "run", _forbid_subprocess)

    full_res = bcf.run_full_market_commercial_backfill(
        domains=["mysql", "gsdatabase", "zhiqiu", "tinysoft"],
        db_path=db_path,
        knowledge_path=knowledge_path,
        lake_root=lake_root,
        today=date(2026, 12, 13),
    )
    assert full_res["status"] == MANUAL_REQUIRED_STATUS
    assert full_res["keychain_bypass_forbidden"] is True
    assert full_res["readiness"]["authorized"] is False
    assert full_res["readiness"]["reason"] == "RWB_HARNESS_PAT_NOT_SET"

    # Even if a caller/probe fails while a PAT is configured, the secret is never leaked
    secret_token = "rwb_pat_SECRET_SHOULD_NOT_LEAK"
    monkeypatch.setenv("RWB_HARNESS_PAT", secret_token)

    def failing_mcp(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("connection refused")

    failed_res = bcf.run_full_market_commercial_backfill(
        domains=["mysql"],
        db_path=db_path,
        knowledge_path=knowledge_path,
        lake_root=lake_root,
        mcp_call_fn=failing_mcp,
        today=date(2026, 12, 13),
    )
    assert failed_res["status"] == MANUAL_REQUIRED_STATUS
    assert secret_token not in json.dumps(failed_res, ensure_ascii=False)
    monkeypatch.delenv("RWB_HARNESS_PAT", raising=False)

    monkeypatch.setattr(
        bcf,
        "sync_bond_and_yield_curve_pit",
        lambda **_kw: {"status": "succeeded", "bond_total_in_db": 0},
    )
    inc_res = bcf.run_daily_commercial_and_bond_incremental(
        db_path=db_path,
        knowledge_path=knowledge_path,
        lake_root=lake_root,
        export_parquet=False,
        today=date(2026, 12, 13),
    )
    for src in ("mysql_cne6", "gsdatabase_rotation", "zhiqiu_reports", "tinysoft_margin"):
        assert inc_res["sources"][src]["status"] == MANUAL_REQUIRED_STATUS
        assert inc_res["sources"][src]["keychain_bypass_forbidden"] is True


# ---------------------------------------------------------------------------
# 2. 55-Day Tinysoft Window Chunking, Checkpoint Resume & Adaptive Backoff
# ---------------------------------------------------------------------------


def test_tinysoft_55d_windows_checkpoint_resume_and_adaptive_backoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    windows = bcf._build_55d_windows("2025-01-01", "2026-06-30", newest_first=False)
    assert len(windows) >= 10
    assert windows[0][0] == "2025-01-01"
    assert windows[-1][1] == "2026-06-30"
    for idx, (w_start, w_end) in enumerate(windows):
        s_d = date.fromisoformat(w_start)
        e_d = date.fromisoformat(w_end)
        span = (e_d - s_d).days
        assert 0 <= span <= bcf.TINYSOFT_MAX_INCLUSIVE_SPAN_DAYS < 60
        if idx > 0:
            prev_end = date.fromisoformat(windows[idx - 1][1])
            assert (s_d - prev_end).days == 1

    lake_root, db_path, _ = _seed_lake(tmp_path)
    queried_windows: list[tuple[str, str, str]] = []

    def fake_caller(_url: str, _token: str, _tool: str, args: dict[str, Any]) -> dict[str, Any]:
        inner = args.get("arguments") or {}
        sym = str(inner["asset"])
        ws = str(inner["start_date"])
        we = str(inner["end_date"])
        queried_windows.append((sym, ws, we))
        assert (date.fromisoformat(we) - date.fromisoformat(ws)).days < 60
        return {
            "rows": [
                {
                    "symbol": sym,
                    "business_date": we,
                    "available_at": we,
                    "record_type": "margin",
                    "margin_balance": 1_234_567.0,
                }
            ]
        }

    res1 = bcf.sync_tinysoft_margin_full_market(
        url="http://mock.local",
        token="tok",
        caller=fake_caller,
        db_path=db_path,
        lake_root=lake_root,
        symbols=["600519.SH"],
        start_date="2026-06-01",
        end_date="2026-12-13",
        resume=True,
        today=date(2026, 12, 13),
    )
    assert res1["status"] == "succeeded"
    assert res1["windows_queried"] == 4
    first_call_count = len(queried_windows)

    with connect_research(db_path=db_path, readonly=True) as conn:
        ckpts = conn.execute(
            "SELECT checkpoint_key FROM sync_checkpoints WHERE dataset_key = 'tinysoft:flow_margin_pit' AND status = 'completed'"
        ).fetchall()
        assert len(ckpts) == 3

    res2 = bcf.sync_tinysoft_margin_full_market(
        url="http://mock.local",
        token="tok",
        caller=fake_caller,
        db_path=db_path,
        lake_root=lake_root,
        symbols=["600519.SH"],
        start_date="2026-06-01",
        end_date="2026-12-13",
        resume=True,
        today=date(2026, 12, 13),
    )
    # 3 historical windows (< recent_refresh_floor) are resumed/skipped; only the active edge window refreshes
    assert res2["windows_queried"] == 1
    assert len(queried_windows) == first_call_count + 1

    # Adaptive backoff: retries transient 429 and provider_busy, never retries 504 data_query_deadline
    monkeypatch.setattr(bcf.time, "sleep", lambda _s: None)
    attempts = {"n": 0}

    def flaky_transient(*_a: Any) -> dict[str, Any]:
        attempts["n"] += 1
        if attempts["n"] == 1:
            req = httpx.Request("POST", "http://mock.local/tool")
            resp = httpx.Response(429, headers={"Retry-After": "0.1"}, request=req)
            raise httpx.HTTPStatusError("429", request=req, response=resp)
        if attempts["n"] == 2:
            raise RuntimeError("provider_busy")
        return {"rows": [{"ok": True}]}

    ok = bcf._call_tool_with_backoff(flaky_transient, "http://mock.local", "tok", "t", {})
    assert ok == {"rows": [{"ok": True}]}
    assert attempts["n"] == 3

    perm_attempts = {"n": 0}

    def permanent_504(*_a: Any) -> dict[str, Any]:
        perm_attempts["n"] += 1
        raise RuntimeError("504 data_query_deadline")

    with pytest.raises(RuntimeError, match="data_query_deadline"):
        bcf._call_tool_with_backoff(permanent_504, "http://mock.local", "tok", "t", {})
    assert perm_attempts["n"] == 1


# ---------------------------------------------------------------------------
# 3. Huayuan MySQL, Guosheng & Zhiqiu Ingestion + Quiet Hours
# ---------------------------------------------------------------------------


def test_huayuan_guosheng_and_zhiqiu_ingestion_and_quiet_hours(tmp_path: Path) -> None:
    lake_root, db_path, knowledge_path = _seed_lake(tmp_path)
    today = date(2026, 12, 13)
    report_calls: list[dict[str, Any]] = []

    def fake_caller(_url: str, _token: str, _tool: str, args: dict[str, Any]) -> dict[str, Any]:
        tname = args["tool_name"]
        targs = args["arguments"]
        if tname == "search_quant_papers":
            view = targs.get("view")
            if view == "concepts":
                return {"rows": [{"paper_id": "p_001", "concept": "momentum"}]}
            return {
                "rows": [
                    {
                        "paper_id": "p_001",
                        "title": "Cross-Sectional Alpha",
                        "publication_date": "2025-05-12",
                        "domain": "factor-mining",
                        "market": "china-a-share",
                        "methodology": "machine-learning",
                        "citation_count": 42,
                    }
                ]
            }
        if tname == "get_risk_model":
            if targs.get("view") == "info":
                return {"rows": [{"factor_name": "SIZE"}]}
            return {
                "rows": [
                    {"trade_date": "2026-12-11", "factor_name": "SIZE", "factor_return": -0.0031},
                    # Future row must be filtered out
                    {"trade_date": "2026-12-20", "factor_name": "BETA", "factor_return": 0.01},
                ]
            }
        if tname == "search_quant_factors":
            return {
                "rows": [
                    {
                        "FACTOR_ID": 101,
                        "FACTOR_NAME": "rev_20d",
                        "DESCRIPTION": "20d reversal",
                        "MAX_TRADE_DT": "2026-12-11",
                    }
                ]
            }
        if tname == "get_quant_factor_values":
            return {
                "rows": [
                    {
                        "TRADE_DT": "2026-12-11",
                        "S_INFO_WINDCODE": "600519.SH",
                        "FACTOR_VALUE": 1.25,
                    }
                ]
            }
        if tname == "get_quant_portfolios_signals":
            return {
                "rows": [
                    {
                        "trade_date": "2026-12-11",
                        "style": "growth",
                        "odds_score": 0.7,
                        "trend_score": 0.8,
                        "crowding_score": 0.3,
                        "composite_score": 0.75,
                    }
                ]
            }
        if tname == "get_stock_consensus":
            return {
                "rows": [
                    {
                        "business_date": "2026-11-01",
                        "available_at": "2026-11-05",
                        "institution": "中信证券",
                        "eps_consensus": {"2026": 75.5},
                        "rating": "买入",
                    },
                    # Lookahead violation: available_at < business_date -> must be rejected
                    {
                        "business_date": "2026-11-10",
                        "available_at": "2026-11-01",
                        "forecast_year": 2026,
                        "eps": 999.0,
                    },
                    # Future available_at > today -> must be rejected
                    {
                        "business_date": "2026-12-13",
                        "available_at": "2026-12-20",
                        "forecast_year": 2026,
                        "eps": 888.0,
                    },
                ]
            }
        if tname == "search_research_reports":
            report_calls.append(dict(targs))
            return {
                "rows": [
                    {
                        "doc_id": "rpt_1",
                        "title": "高端白酒跟踪",
                        "published_at": "2026-12-10",
                        "org": "中信证券",
                    }
                ]
            }
        return {"rows": []}

    p_res = bcf.sync_huayuan_quant_papers(
        url="http://mock.local",
        token="tok",
        caller=fake_caller,
        db_path=db_path,
        knowledge_path=knowledge_path,
        lake_root=lake_root,
        max_queries=4,
        today=today,
    )
    assert p_res["status"] == "succeeded"
    assert p_res["papers_upserted"] == 1

    c_res = bcf.sync_huayuan_cne6_risk(
        url="http://mock.local",
        token="tok",
        caller=fake_caller,
        db_path=db_path,
        lake_root=lake_root,
        start_date="2026-12-01",
        end_date="2026-12-13",
        max_windows=1,
        today=today,
    )
    assert c_res["status"] == "succeeded"
    assert c_res["total_rows_in_db"] == 1

    f_res = bcf.sync_huayuan_quant_factors(
        url="http://mock.local",
        token="tok",
        caller=fake_caller,
        db_path=db_path,
        lake_root=lake_root,
        today=today,
    )
    assert f_res["status"] == "succeeded"
    assert f_res["catalog_synced"] == 1
    assert f_res["values_written"] == 1

    g_res = bcf.sync_guosheng_rotation(
        url="http://mock.local",
        token="tok",
        caller=fake_caller,
        db_path=db_path,
        lake_root=lake_root,
        start_date="2026-12-01",
        end_date="2026-12-13",
        today=today,
    )
    assert g_res["status"] == "succeeded"
    assert g_res["total_rows_in_db"] >= 1

    z_res = bcf.sync_zhiqiu_consensus_and_reports(
        url="http://mock.local",
        token="tok",
        caller=fake_caller,
        db_path=db_path,
        lake_root=lake_root,
        symbols=["600519.SH"],
        today=today,
    )
    assert z_res["status"] == "succeeded"
    assert z_res["consensus_written"] == 1
    assert z_res["reports_written"] == 1
    assert report_calls and any(
        bool(c.get("query") or c.get("asset") or c.get("brokers")) for c in report_calls
    )

    with connect_knowledge(db_path=knowledge_path, readonly=True) as kconn:
        assert kconn.execute("SELECT COUNT(*) FROM quant_paper_catalog").fetchone()[0] == 1
    with connect_research(db_path=db_path, readonly=True) as conn:
        assert conn.execute("SELECT COUNT(*) FROM cne6_risk_daily").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM quant_factor_catalog").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM quant_factor_values").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM rotation_signals_daily").fetchone()[0] >= 1
        assert conn.execute("SELECT COUNT(*) FROM consensus_pit").fetchone()[0] == 1
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM consensus_pit WHERE available_at < business_date OR available_at > ?",
                (today.isoformat(),),
            ).fetchone()[0]
            == 0
        )
        assert conn.execute("SELECT COUNT(*) FROM doc_metadata_index").fetchone()[0] == 2

    # Quiet hours handling -> QUIET_HOURS_DEFERRED + sync_gaps logged
    def quiet_hours_caller(*_a: Any) -> dict[str, Any]:
        raise RuntimeError("quiet_hours: zhiqiu disabled 22:30-07:30 Asia/Shanghai")

    q_res = bcf.sync_zhiqiu_consensus_and_reports(
        url="http://mock.local",
        token="tok",
        caller=quiet_hours_caller,
        db_path=db_path,
        lake_root=lake_root,
        symbols=["300308.SZ"],
        today=today,
    )
    assert q_res["status"] == "QUIET_HOURS_DEFERRED"
    assert q_res["quiet_hours_deferred"] is True
    with connect_research(db_path=db_path, readonly=True) as conn:
        gap = conn.execute(
            "SELECT dataset_key, reason FROM sync_gaps WHERE dataset_key = 'commercial:zhiqiu_consensus'"
        ).fetchone()
        assert gap is not None and gap["reason"] == "quiet_hours_deferred"


# ---------------------------------------------------------------------------
# 4. Early-History Honesty ("证据缺失")
# ---------------------------------------------------------------------------


def test_commercial_coverage_audit_labels_pre_floor_years_missing_evidence(tmp_path: Path) -> None:
    lake_root, db_path, knowledge_path = _seed_lake(tmp_path)
    audit = bcf.build_commercial_coverage_audit(
        db_path=db_path,
        knowledge_path=knowledge_path,
        lake_root=lake_root,
        write_files=True,
        floor_start_year=2005,
        today=date(2026, 12, 13),
    )
    assert audit["early_history_missing_label"] == EARLY_HISTORY_MISSING_LABEL == "证据缺失"
    json_file = Path(audit["audit_files"]["json"])
    md_file = Path(audit["audit_files"]["md"])
    assert json_file.is_file() and md_file.is_file()
    assert "证据缺失" in md_file.read_text(encoding="utf-8")

    by_table = {d["table"]: d for d in audit["datasets"]}
    assert by_table["cne6_risk_daily"]["authentic_floor_year"] == 2015
    for yr in range(2005, 2015):
        assert by_table["cne6_risk_daily"]["year_coverage"][str(yr)] == "证据缺失"
    assert by_table["consensus_pit"]["authentic_floor_year"] == 2010
    for yr in range(2005, 2010):
        assert by_table["consensus_pit"]["year_coverage"][str(yr)] == "证据缺失"


# ---------------------------------------------------------------------------
# 5. Bond & Yield Curve Backfill
# ---------------------------------------------------------------------------


def test_bond_and_yield_curve_backfill_populates_bond_and_macro_tables(tmp_path: Path) -> None:
    lake_root, db_path, _ = _seed_lake(tmp_path)
    today = date(2026, 12, 13)

    df_zh_us = pd.DataFrame(
        [
            {
                "日期": "2026-12-11",
                "中国国债收益率2年": 1.35,
                "中国国债收益率5年": 1.62,
                "中国国债收益率10年": 1.88,
                "中国国债收益率30年": 2.12,
                "中国国债收益率10年-2年": 0.53,
                "美国国债收益率10年": 4.25,
                "美国国债收益率2年": 4.10,
            }
        ]
    )
    df_cn_1y = pd.DataFrame([{"曲线名称": "中债国债收益率曲线", "日期": "2026-12-11", "1年": 1.21}])

    def fake_etf(sym: str) -> pd.DataFrame:
        px_map = {
            "511010.SH": 106.5,
            "511090.SH": 112.4,
            "511260.SH": 131.2,
            "518880.SH": 5.98,
            "511380.SH": 11.45,
        }
        return pd.DataFrame(
            [
                {
                    "date": "2026-12-11",
                    "open": px_map[sym],
                    "high": px_map[sym],
                    "low": px_map[sym],
                    "close": px_map[sym],
                    "volume": 100000.0,
                }
            ]
        )

    df_cb_jsl = pd.DataFrame([{"price_dt": "2026-12-11", "price": 2110.5, "avg_ytm_rt": -1.2}])

    res = sync_bond_and_yield_curve_pit(
        db_path=db_path,
        lake_root=lake_root,
        start_date="2026-12-01",
        end_date="2026-12-13",
        yield_fetch_fn=lambda: df_zh_us,
        china_yield_fetch_fn=lambda _s, _e: df_cn_1y,
        etf_fetch_fn=fake_etf,
        cb_index_fetch_fn=lambda: df_cb_jsl,
        today=today,
    )
    assert res["status"] == "succeeded"
    assert res["bond_total_in_db"] >= 11

    with connect_research(db_path=db_path, readonly=True) as conn:
        gov_rows = conn.execute(
            "SELECT symbol, close, ytm FROM bond_daily_raw WHERE bond_type = 'gov'"
        ).fetchall()
        assert len(gov_rows) >= 8
        for row in gov_rows:
            assert row["close"] is not None
            if row["symbol"].startswith("CN_BOND_"):
                assert row["ytm"] is not None and float(row["close"]) == float(row["ytm"])

        btypes = {
            r[0] for r in conn.execute("SELECT DISTINCT bond_type FROM bond_daily_raw").fetchall()
        }
        assert {"gov", "gold_etf", "convertible"} <= btypes

        macro_ids = {
            r[0] for r in conn.execute("SELECT DISTINCT series_id FROM macro_series_pit").fetchall()
        }
        assert {
            "CN_BOND_1Y",
            "CN_BOND_2Y",
            "CN_BOND_5Y",
            "CN_BOND_10Y",
            "CN_BOND_30Y",
            "CN_BOND_10Y_2Y",
            "CN_US_10Y_SPREAD",
        } <= macro_ids


# ---------------------------------------------------------------------------
# 6. 17:30 daily_post_close L0 Fault Isolation & Guarded L2 Hook
# ---------------------------------------------------------------------------


def test_daily_post_close_single_source_fault_isolation_and_guarded_l2_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, db_path, knowledge_path = _seed_lake(tmp_path)
    wiki_root = tmp_path / "wiki"
    (wiki_root / "00-intake").mkdir(parents=True)
    (wiki_root / "00-intake" / "value-triage-queue.json").write_text(
        json.dumps([{"id": "p0_1", "priority": "P0_deep_framework"}]),
        encoding="utf-8",
    )

    monkeypatch.setenv("RWB_DATAHUB_HTTP_URL", "http://mock-datahub.local")
    monkeypatch.setattr(
        bcf,
        "sync_bond_and_yield_curve_pit",
        lambda **_kw: {"status": "succeeded", "bond_total_in_db": 5},
    )
    export_calls = {"n": 0}

    def fake_export(**_kw: Any) -> dict[str, int]:
        export_calls["n"] += 1
        return {"bond_daily_raw": 5}

    monkeypatch.setattr(bcf, "export_lake_to_parquet_and_duckdb", fake_export)

    def fault_injecting_caller(
        _url: str, _token: str, tool_name: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        if tool_name == "rwb_datahub_catalog":
            return {
                "sources": [
                    {
                        "id": "mysql",
                        "fee": "commercial",
                        "readiness": {"callable": True, "allowed": True},
                    }
                ]
            }
        inner = args["tool_name"]
        if inner == "get_risk_model":
            raise RuntimeError("simulated_mysql_cne6_outage")
        return {"rows": []}

    monkeypatch.setattr(
        bcf,
        "sync_huayuan_cne6_risk",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("cne6_hard_crash")),
    )

    l2_calls: list[dict[str, Any]] = []

    def fake_p0_l2(**kwargs: Any) -> dict[str, Any]:
        l2_calls.append(kwargs)
        return {"status": "scheduled", "scheduled_count": 1}

    post = run_daily_post_close(
        db_path=db_path,
        wiki_root=wiki_root,
        l2_budget_max_items=3,
        dry_run=False,
        commercial_sync_fn=lambda **kw: bcf.run_daily_commercial_and_bond_incremental(
            **kw,
            knowledge_path=knowledge_path,
            mcp_call_fn=fault_injecting_caller,
        ),
        p0_l2_batch_fn=fake_p0_l2,
    )
    assert post["status"] == "OK"
    sync_out = post["l0_stage"]["commercial_and_bond_sync"]
    assert sync_out["sources"]["mysql_cne6"]["status"] == "failed_isolated"
    assert sync_out["sources"]["bond_yield_etf"]["status"] == "succeeded"
    assert sync_out["sources"]["gsdatabase_rotation"]["status"] == "succeeded"
    assert sync_out["sources"]["tinysoft_margin"]["status"] == "succeeded"
    assert sync_out["parquet_duckdb_export"]["status"] == "succeeded"
    assert export_calls["n"] == 1
    assert len(l2_calls) == 1
    assert post["l2_stage"]["p0_l2_queue"]["status"] == "scheduled"

    # When p0_l2_queue module is absent (ImportError), run_daily_post_close degrades gracefully
    import builtins

    real_import = builtins.__import__

    def no_p0_import(name: str, *a: Any, **kw: Any) -> Any:
        if name == "research_engine.knowledge.p0_l2_queue":
            raise ImportError("not_installed")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_p0_import)
    post_no_l2 = run_daily_post_close(
        db_path=db_path,
        wiki_root=wiki_root,
        dry_run=True,
        commercial_sync_fn=lambda **_kw: {"status": "DRY_RUN"},
    )
    assert post_no_l2["status"] == "OK"
    assert post_no_l2["l2_stage"]["p0_l2_queue"] is None


# ---------------------------------------------------------------------------
# 7. CLI --dry-run / --audit-only / MANUAL_REQUIRED exit 2
# ---------------------------------------------------------------------------


def test_cli_dry_run_audit_only_and_manual_required_exit_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root, db_path, knowledge_path = _seed_lake(tmp_path)
    for var in ("RWB_DATAHUB_HTTP_URL", "RWB_HARNESS_PAT", "RWB_HARNESS_URL"):
        monkeypatch.delenv(var, raising=False)

    buf_dry = io.StringIO()
    with contextlib.redirect_stdout(buf_dry):
        rc_dry = bcf.main(["--dry-run", "--domains", "mysql,bond"])
    assert rc_dry == 0
    dry_payload = json.loads(buf_dry.getvalue())
    assert dry_payload["status"] == "DRY_RUN"

    real_audit = bcf.build_commercial_coverage_audit
    monkeypatch.setattr(
        bcf,
        "build_commercial_coverage_audit",
        lambda **kw: real_audit(
            db_path=db_path,
            knowledge_path=knowledge_path,
            lake_root=lake_root,
            write_files=bool(kw.get("write_files", True)),
            today=date(2026, 12, 13),
        ),
    )
    buf_audit = io.StringIO()
    with contextlib.redirect_stdout(buf_audit):
        rc_audit = bcf.main(["--audit-only"])
    assert rc_audit == 0
    audit_payload = json.loads(buf_audit.getvalue())
    assert audit_payload["early_history_missing_label"] == "证据缺失"

    receipt_path = tmp_path / "receipt.json"
    buf_manual = io.StringIO()
    with contextlib.redirect_stdout(buf_manual):
        rc_manual = bcf.main(["--domains", "mysql", "--receipt", str(receipt_path)])
    assert rc_manual == 2
    manual_payload = json.loads(buf_manual.getvalue())
    assert manual_payload["status"] == MANUAL_REQUIRED_STATUS
    assert receipt_path.is_file()


# ---------------------------------------------------------------------------
# 8. Gate 2 Adversarial & Boundary Regression Tests
# ---------------------------------------------------------------------------


def test_tinysoft_55d_windows_leap_year_and_degenerate_bounds() -> None:
    for start_s, end_s in (
        ("2024-01-01", "2024-12-31"),
        ("2024-02-28", "2024-03-01"),
        ("2026-06-15", "2026-06-15"),
    ):
        wins = bcf._build_55d_windows(start_s, end_s, newest_first=False)
        assert wins
        assert wins[0][0] == start_s
        assert wins[-1][1] == end_s
        for idx, (ws, we) in enumerate(wins):
            span = (date.fromisoformat(we) - date.fromisoformat(ws)).days
            assert 0 <= span < 60
            if idx > 0:
                prev_end = date.fromisoformat(wins[idx - 1][1])
                assert (date.fromisoformat(ws) - prev_end).days == 1

    assert bcf._build_55d_windows("2026-06-15", "2026-06-01") == []


def test_daily_post_close_isolates_p0_l2_queue_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, db_path, _ = _seed_lake(tmp_path)
    wiki_root = tmp_path / "wiki"
    (wiki_root / "00-intake").mkdir(parents=True)
    monkeypatch.setenv("RWB_DATAHUB_HTTP_URL", "http://mock-datahub.local")
    monkeypatch.setattr(
        bcf,
        "sync_bond_and_yield_curve_pit",
        lambda **_kw: {"status": "succeeded", "bond_total_in_db": 2},
    )
    monkeypatch.setattr(bcf, "export_lake_to_parquet_and_duckdb", lambda **_kw: {"bond": 2})

    def crashing_l2(**_kw: Any) -> dict[str, Any]:
        raise RuntimeError("simulated_p0_l2_crash")

    post = run_daily_post_close(
        db_path=db_path,
        wiki_root=wiki_root,
        dry_run=False,
        commercial_sync_fn=lambda **_kw: {
            "status": "OK",
            "sources": {"bond": {"status": "succeeded"}},
        },
        p0_l2_batch_fn=crashing_l2,
    )
    assert post["status"] == "OK"
    assert post["l0_stage"]["commercial_and_bond_sync"]["status"] == "OK"
    assert post["l2_stage"]["p0_l2_queue"]["status"] == "failed_isolated"
    assert "simulated_p0_l2_crash" in post["l2_stage"]["p0_l2_queue"]["error"]


def test_regression_bond_sync_survives_missing_akshare_attr_and_invalid_yields(
    tmp_path: Path,
) -> None:
    lake_root, db_path, _ = _seed_lake(tmp_path)
    today = date(2026, 12, 13)

    def missing_attr_yield() -> pd.DataFrame:
        raise AttributeError("module 'akshare' has no attribute 'bond_zh_us_yield_em'")

    df_cn = pd.DataFrame(
        [
            {
                "曲线名称": "中债国债收益率曲线",
                "日期": "2026-12-11",
                "1年": -0.5,
                "5年": float("nan"),
                "10年": 1.88,
                "30年": float("inf"),
            }
        ]
    )
    df_etf = pd.DataFrame(
        [
            {"date": "2026-12-11", "close": 106.5},
            {"date": "2026-12-10", "close": float("nan")},
        ]
    )

    res = sync_bond_and_yield_curve_pit(
        db_path=db_path,
        lake_root=lake_root,
        start_date="2026-12-01",
        end_date="2026-12-13",
        yield_fetch_fn=missing_attr_yield,
        china_yield_fetch_fn=lambda _s, _e: df_cn,
        etf_fetch_fn=lambda _sym: df_etf,
        cb_index_fetch_fn=lambda: pd.DataFrame(),
        today=today,
    )
    assert res["bond_total_in_db"] >= 1
    with connect_research(db_path=db_path, readonly=True) as conn:
        bad_rows = conn.execute(
            "SELECT COUNT(*) FROM bond_daily_raw WHERE close IS NULL OR close <= 0"
        ).fetchone()[0]
        assert bad_rows == 0


def test_regression_malformed_payloads_and_nondict_rows_do_not_crash_ingestion(
    tmp_path: Path,
) -> None:
    from research_engine.ingest import rwb_commercial_adapter as rca

    today = date(2026, 12, 13)
    bad_items: list[Any] = [
        None,
        [],
        "bad_str",
        {
            "symbol": "600519.SH",
            "business_date": "2026-12-01",
            "available_at": "2026-12-01",
            "trade_date": "2026-12-01",
            "date": "2026-12-01",
            "factor_name": "SIZE",
            "factor_return": float("nan"),
            "close": float("inf"),
            "value": float("-inf"),
            "eps": float("nan"),
            "forecast_year": "2026E",
            "style": "growth",
        },
    ]
    assert rca._normalize_consensus_rows("600519.SH", bad_items, today=today) == []
    assert rca._normalize_cne6_rows(bad_items, today=today) == []
    assert len(rca._normalize_rotation_rows(bad_items, today=today)) == 1
    assert rca._normalize_bond_rows(bad_items, today=today) == []
    assert len(rca._normalize_flow_margin_rows(bad_items, today=today)) == 1
    assert rca._normalize_industry_alt_rows(bad_items, today=today) == []

    for bad_catalog in (None, [], {"error": "rate_limit"}):
        readiness = rca.probe_rwb_commercial_readiness(
            harness_url="http://mock.local",
            pat_token="tok",
            mcp_call_fn=lambda *_a, c=bad_catalog: c,
        )
        assert readiness["authorized"] is False
        assert readiness["status"] == MANUAL_REQUIRED_STATUS

    lake_root, db_path, _ = _seed_lake(tmp_path)
    factor_res = bcf.sync_huayuan_quant_factors(
        url="http://mock.local",
        token="tok",
        caller=lambda *_a: {"rows": [None, [], "bad_str"]},
        db_path=db_path,
        lake_root=lake_root,
        today=today,
    )
    assert factor_res["catalog_synced"] == 0


def test_regression_error_dict_payload_does_not_mark_checkpoint_completed(
    tmp_path: Path,
) -> None:
    lake_root, db_path, _ = _seed_lake(tmp_path)
    today = date(2026, 12, 13)

    res_err = bcf.sync_tinysoft_margin_full_market(
        url="http://mock.local",
        token="tok",
        caller=lambda *_a: {"error": "rate_limit"},
        db_path=db_path,
        lake_root=lake_root,
        symbols=["600519.SH"],
        start_date="2026-06-01",
        end_date="2026-12-13",
        resume=True,
        today=today,
    )
    assert res_err["status"] != "succeeded"
    with connect_research(db_path=db_path, readonly=True) as conn:
        ckpts = conn.execute(
            "SELECT COUNT(*) FROM sync_checkpoints "
            "WHERE dataset_key = 'tinysoft:flow_margin_pit' AND status = 'completed'"
        ).fetchone()[0]
        assert ckpts == 0

    z_err = bcf.sync_zhiqiu_consensus_and_reports(
        url="http://mock.local",
        token="tok",
        caller=lambda *_a: {"error": "rate_limit"},
        db_path=db_path,
        lake_root=lake_root,
        symbols=["600519.SH"],
        resume=True,
        today=today,
    )
    assert z_err["status"] != "succeeded"
    with connect_research(db_path=db_path, readonly=True) as conn:
        z_ckpts = conn.execute(
            "SELECT COUNT(*) FROM sync_checkpoints "
            "WHERE dataset_key = 'zhiqiu:consensus_pit' AND status = 'completed'"
        ).fetchone()[0]
        assert z_ckpts == 0


def test_regression_zhiqiu_reports_rejects_future_published_at_pit_leak(
    tmp_path: Path,
) -> None:
    lake_root, db_path, _ = _seed_lake(tmp_path)
    today = date(2026, 12, 13)

    def future_report_caller(_u: str, _t: str, _tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if args["tool_name"] == "search_research_reports":
            return {
                "rows": [
                    {
                        "doc_id": "rpt_future",
                        "title": "Future Report",
                        "published_at": "2026-12-25",
                        "org": "中信证券",
                    }
                ]
            }
        return {"rows": []}

    bcf.sync_zhiqiu_consensus_and_reports(
        url="http://mock.local",
        token="tok",
        caller=future_report_caller,
        db_path=db_path,
        lake_root=lake_root,
        symbols=["600519.SH"],
        today=today,
    )
    with connect_research(db_path=db_path, readonly=True) as conn:
        leaks = conn.execute(
            "SELECT COUNT(*) FROM doc_metadata_index "
            "WHERE available_at < business_date OR available_at > ? OR business_date > ?",
            (today.isoformat(), today.isoformat()),
        ).fetchone()[0]
        assert leaks == 0
