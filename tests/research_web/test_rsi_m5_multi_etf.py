"""Tests for Wave 9 Track 1: M5 Multi-ETF Horizontal Comparison."""

from __future__ import annotations

import copy
import math
import sqlite3
from contextlib import nullcontext
from datetime import date
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.research_rsi import etf_backtest_builder, sources
from app.research_web.research_rsi.account_verifier import build_default_account_verifier
from app.research_web.store import Store, StoreError

DRAFTS = "/api/research/research-drafts"


def _make_pdf_bytes(*pages_text: str) -> bytes:
    from reportlab.pdfgen.canvas import Canvas

    buf = BytesIO()
    pdf = Canvas(buf)
    for text in pages_text:
        y = 750
        for line in text.splitlines() or [""]:
            pdf.drawString(50, y, line)
            y -= 16
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _create_compare_pit_lake(
    db_path: Path,
    *,
    include_index_bars: bool = True,
) -> Path:
    """Create a deterministic PIT SQLite lake with 4 ETFs (3 tradable with distinct
    return/drawdown/restriction profiles + 1 late-listed ETF with 0 eligible trades)."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            code TEXT,
            name TEXT,
            asset_type TEXT,
            exchange TEXT,
            list_date TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            asset_type TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            pct_chg REAL,
            available_at TEXT,
            pit_basis TEXT,
            source TEXT
        );
        CREATE TABLE fund_records_pit (
            symbol TEXT NOT NULL,
            business_date TEXT NOT NULL,
            available_at TEXT,
            pit_basis TEXT,
            record_type TEXT,
            item_key TEXT,
            unit_nav REAL,
            acc_nav REAL,
            source TEXT
        );
        CREATE TABLE adjustment_factors (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            ex_div_date TEXT,
            div_cash_ps REAL,
            split_ratio REAL,
            available_at TEXT,
            source TEXT
        );
        CREATE TABLE trading_calendar (
            market TEXT,
            trade_date TEXT,
            is_trading_day INTEGER
        );
        CREATE TABLE index_daily_bars (
            symbol TEXT NOT NULL,
            name TEXT,
            kind TEXT,
            trade_date TEXT NOT NULL,
            available_at TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            amount REAL,
            pct_chg REAL,
            source TEXT
        );
        """)

    conn.executemany(
        "INSERT INTO dim_assets VALUES (?, ?, ?, 'etf', 'SH', NULL)",
        [
            ("515080.SH", "515080", "中证红利ETF招商"),
            ("510880.SH", "510880", "红利ETF华泰柏瑞"),
            ("512890.SH", "512890", "红利低波ETF华泰柏瑞"),
            ("519999.SH", "519999", "尚未上市红利ETF"),
        ],
    )

    cal_days = [
        ("2024-09-30", 1),
        ("2024-10-08", 1),
        ("2024-10-31", 1),
        ("2024-11-01", 1),
        ("2024-11-15", 1),
        ("2024-11-29", 1),
        ("2024-12-02", 1),
        ("2024-12-31", 1),
        ("2025-01-02", 1),
        ("2025-01-27", 1),
    ]
    conn.executemany("INSERT INTO trading_calendar VALUES ('CN', ?, ?)", cal_days)

    # 515080.SH: strong upward return + verified cash dividend + mild dip in Nov (nonzero vol & drawdown)
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("515080.SH", "2024-10-08", 1.50, 1.54, 1.49, 1.52, 2000000.0, 1.2, "2024-10-08"),
            ("515080.SH", "2024-10-31", 1.58, 1.62, 1.56, 1.60, 2100000.0, 1.5, "2024-10-31"),
            ("515080.SH", "2024-11-01", 1.60, 1.63, 1.59, 1.61, 1900000.0, 0.6, "2024-11-01"),
            ("515080.SH", "2024-11-15", 1.52, 1.54, 1.50, 1.53, 1800000.0, -1.5, "2024-11-15"),
            ("515080.SH", "2024-11-29", 1.51, 1.53, 1.50, 1.52, 2050000.0, -0.8, "2024-11-29"),
            ("515080.SH", "2024-12-02", 1.53, 1.56, 1.52, 1.55, 2200000.0, 1.9, "2024-12-02"),
            ("515080.SH", "2024-12-31", 1.64, 1.68, 1.63, 1.66, 2300000.0, 1.3, "2024-12-31"),
            ("515080.SH", "2025-01-02", 1.66, 1.70, 1.65, 1.68, 2400000.0, 1.2, "2025-01-02"),
            ("515080.SH", "2025-01-27", 1.72, 1.76, 1.71, 1.75, 2500000.0, 1.6, "2025-01-27"),
        ],
    )
    conn.executemany(
        "INSERT INTO fund_records_pit VALUES (?, ?, ?, 'official_release', 'nav', 'default', ?, ?, 'pit_fixture')",
        [
            ("515080.SH", "2024-10-08", "2024-10-08", 1.5200, 1.5200),
            ("515080.SH", "2024-10-31", "2024-10-31", 1.6000, 1.6000),
            ("515080.SH", "2024-11-01", "2024-11-01", 1.6100, 1.6100),
            ("515080.SH", "2024-11-15", "2024-11-15", 1.5300, 1.5900),  # +0.06 div
            ("515080.SH", "2024-11-29", "2024-11-29", 1.5200, 1.5800),
            ("515080.SH", "2024-12-02", "2024-12-02", 1.5500, 1.6100),
            ("515080.SH", "2024-12-31", "2024-12-31", 1.6600, 1.7200),
            ("515080.SH", "2025-01-02", "2025-01-02", 1.6800, 1.7400),
            ("515080.SH", "2025-01-27", "2025-01-27", 1.7500, 1.8100),
        ],
    )

    # 510880.SH: moderate positive return with deeper Dec pullback
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("510880.SH", "2024-10-08", 3.00, 3.04, 2.98, 3.02, 1500000.0, 0.7, "2024-10-08"),
            ("510880.SH", "2024-10-31", 3.10, 3.14, 3.08, 3.12, 1550000.0, 0.8, "2024-10-31"),
            ("510880.SH", "2024-11-01", 3.12, 3.15, 3.10, 3.13, 1520000.0, 0.3, "2024-11-01"),
            ("510880.SH", "2024-11-29", 3.04, 3.08, 3.00, 3.02, 1600000.0, -1.2, "2024-11-29"),
            ("510880.SH", "2024-12-02", 3.02, 3.05, 2.98, 3.00, 1700000.0, -0.7, "2024-12-02"),
            ("510880.SH", "2024-12-31", 2.94, 2.98, 2.90, 2.92, 1800000.0, -1.0, "2024-12-31"),
            ("510880.SH", "2025-01-02", 2.95, 2.99, 2.93, 2.97, 1900000.0, 1.0, "2025-01-02"),
            ("510880.SH", "2025-01-27", 3.08, 3.12, 3.06, 3.10, 2100000.0, 1.2, "2025-01-27"),
        ],
    )

    # 512890.SH: late listing + suspended + limit-locked on first 3 rebalance dates, fills on 2025-01-02
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("512890.SH", "2024-11-01", 1.10, 1.10, 1.10, 1.10, 0.0, 0.0, "2024-11-01"),
            ("512890.SH", "2024-11-29", 1.12, 1.14, 1.11, 1.13, 800000.0, 0.5, "2024-11-29"),
            ("512890.SH", "2024-12-02", 1.24, 1.24, 1.24, 1.24, 900000.0, 10.0, "2024-12-02"),
            ("512890.SH", "2024-12-31", 1.20, 1.22, 1.19, 1.21, 950000.0, -0.4, "2024-12-31"),
            ("512890.SH", "2025-01-02", 1.21, 1.24, 1.20, 1.22, 1000000.0, 0.8, "2025-01-02"),
            ("512890.SH", "2025-01-27", 1.25, 1.28, 1.24, 1.26, 1100000.0, 1.5, "2025-01-27"),
        ],
    )

    # 519999.SH: first bar on 2025-01-27 -> strictly after every signal fill date (unlisted throughout)
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("519999.SH", "2025-01-27", 1.00, 1.01, 0.99, 1.00, 500000.0, 0.0, "2025-01-27"),
        ],
    )

    if include_index_bars:
        conn.executemany(
            "INSERT INTO index_daily_bars VALUES ('H00922.CSI', '中证红利全收益', 'index', ?, ?, ?, ?, ?, ?, 0, 0, ?, 'pit_fixture')",
            [
                ("2024-09-30", "2024-09-30", 9900.0, 10050.0, 9880.0, 10000.0, 1.0),
                ("2024-10-31", "2024-10-31", 10150.0, 10250.0, 10100.0, 10200.0, 2.0),
                ("2024-11-29", "2024-11-29", 10050.0, 10150.0, 10000.0, 10098.0, -1.0),
                ("2024-12-31", "2024-12-31", 10300.0, 10450.0, 10280.0, 10400.94, 3.0),
                ("2025-01-27", "2025-01-27", 10550.0, 10680.0, 10500.0, 10608.96, 2.0),
            ],
        )

    conn.commit()
    conn.close()
    return db_path


def _seed_approved_draft(
    store: Store,
    owner: str,
    *,
    periods: list[dict],
    market: str = "H00922.CSI",
    draft_id: str = "draft-w9-compare",
) -> tuple[str, str]:
    raw_pdf = _make_pdf_bytes("广发红利择时专题", "中证红利 PB 分位月度调仓")
    saved = sources.save_upload(store, owner, "gf-w9.pdf", raw_pdf)
    sha = saved["upload"]["sha256"]
    with store.write_lock:
        store.data.setdefault("research_drafts", {}).setdefault(
            owner, {"items": {}, "requests": {}}
        )["items"][draft_id] = {
            "id": draft_id,
            "source_id": f"upload:{sha}",
            "version": sha,
            "generation": 0,
            "question": "红利 ETF 多载体横向对比",
            "as_of": "2025-01-31",
        }
        records = [
            {
                "id": "run1",
                "action": "reproduce",
                "actor": owner,
                "created_at": "2025-01-28T01:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [],
                "as_of": "2025-01-31",
                "question": "红利 ETF 多载体横向对比",
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "variant": "original",
                    "sample_use": "holdout",
                    "parameters": {"market": market, "months": 60, "threshold": 0.8},
                    "periods": periods,
                },
            },
            {
                "id": "rev1",
                "action": "review",
                "actor": "bob",
                "created_at": "2025-01-28T02:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": ["run1"],
                "as_of": "2025-01-31",
                "question": "红利 ETF 多载体横向对比",
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "run_id": "run1",
                    "conclusion": "pass",
                },
            },
            {
                "id": "dec1",
                "action": "decide",
                "actor": owner,
                "created_at": "2025-01-28T03:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": ["rev1"],
                "as_of": "2025-01-31",
                "question": "红利 ETF 多载体横向对比",
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "decision": "approve",
                    "run_id": "run1",
                    "review_id": "rev1",
                },
            },
        ]
        store.data.setdefault("research_rsi", {}).setdefault(owner, {})[draft_id] = {
            "records": records,
            "requests": {},
            "bytes": 4096,
        }
        store.save()
    return draft_id, "dec1"


def _build_test_app(
    tmp_path: Path,
    monkeypatch,
    *,
    lake_db_path: Path | None = None,
    principal_id: str | None = "alice",
) -> tuple[TestClient, Store]:
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(research_draft_routes.router)
    store = Store(tmp_path / "store")
    store.save()
    if lake_db_path is not None:
        store.rsi_verify_account = build_default_account_verifier(store, lake_db_path=lake_db_path)
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    app.state.report_principal_resolver = (
        (lambda request: {"principal_id": principal_id}) if principal_id else None
    )

    @app.exception_handler(StoreError)
    async def handle_store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    sources.bind_request(SimpleNamespace(app=app))
    return TestClient(app), store


FOUR_MONTH_PERIODS = [
    {"period": "2024-09", "target": 1.0},
    {"period": "2024-10", "target": 0.8},
    {"period": "2024-11", "target": 1.0},
    {"period": "2024-12", "target": 1.0},
]


def test_compare_etf_vehicles_validates_symbols_and_deduplicates(tmp_path, monkeypatch):
    lake = _create_compare_pit_lake(tmp_path / "pit.sqlite")
    _client, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=lake)
    draft_id, dec_id = _seed_approved_draft(store, "alice", periods=FOUR_MONTH_PERIODS)

    for bad_symbols in ([], [""], ["   "], ["515080.SH", ""], [f"51000{i}.SH" for i in range(6)]):
        with pytest.raises(StoreError) as exc_info:
            etf_backtest_builder.compare_etf_vehicles(
                store,
                draft_id,
                decision_id=dec_id,
                symbols=bad_symbols,
                account_id="paper-etf",
                initial_cash=100000.0,
                fee_bps=1.0,
                slippage_bps=2.0,
                as_of_now="2025-01-31T08:00:00+00:00",
            )
        assert exc_info.value.code == "invalid_compare_symbols"
        assert exc_info.value.status == 422

    # Deduplication + uppercase normalization: 6 raw entries collapsing to 2 unique symbols succeeds.
    result = etf_backtest_builder.compare_etf_vehicles(
        store,
        draft_id,
        decision_id=dec_id,
        symbols=["515080.sh", " 515080.SH ", "510880.sh", "510880.SH", "515080.SH", "510880.sh"],
        account_id="paper-etf",
        initial_cash=100000.0,
        fee_bps=1.0,
        slippage_bps=2.0,
        as_of_now="2025-01-31T08:00:00+00:00",
    )
    assert [item["symbol"] for item in result["items"]] == ["515080.SH", "510880.SH"]


def test_compare_etf_vehicles_metrics_resilience_and_read_only_invariant(tmp_path, monkeypatch):
    lake = _create_compare_pit_lake(tmp_path / "pit.sqlite", include_index_bars=True)
    _client, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=lake)
    draft_id, dec_id = _seed_approved_draft(store, "alice", periods=FOUR_MONTH_PERIODS)

    snapshot_before = copy.deepcopy(store.data)
    receipt_dir = store.rsi_verify_account.receipt_root
    receipts_before = sorted(receipt_dir.rglob("*")) if receipt_dir.exists() else []

    res = etf_backtest_builder.compare_etf_vehicles(
        store,
        draft_id,
        decision_id=dec_id,
        symbols=["515080.SH", "510880.SH", "512890.SH", "519999.SH", "999999.SH"],
        account_id="paper-etf",
        initial_cash=100000.0,
        fee_bps=3.0,
        slippage_bps=5.0,
        fill_price_basis="open",
        include_dividends=True,
        as_of_now="2025-01-31T08:00:00+00:00",
    )

    # Strictly read-only: store state & receipt root untouched
    assert store.data == snapshot_before
    receipts_after = sorted(receipt_dir.rglob("*")) if receipt_dir.exists() else []
    assert receipts_after == receipts_before

    assert res["decision_id"] == dec_id
    assert res["account_id"] == "paper-etf"
    assert res["initial_cash"] == 100000.0
    assert res["benchmark_return_pct"] is not None
    assert res["theory_return_pct"] is not None
    assert len(res["items"]) == 5

    by_sym = {item["symbol"]: item for item in res["items"]}

    # 1. 515080.SH: eligible, highest return, dividends counted, valid CAGR/MDD/Sharpe/tracking_diff
    i515 = by_sym["515080.SH"]
    assert i515["eligible"] is True
    assert i515["error"] is None
    assert i515["name"] == "中证红利ETF招商"
    assert i515["listed_at"] == "2024-10-08"
    assert i515["cumulative_return_pct"] > 15.0
    assert i515["cagr_pct"] is not None and i515["cagr_pct"] > i515["cumulative_return_pct"]
    assert i515["max_drawdown_pct"] is not None and i515["max_drawdown_pct"] < 0.0
    assert i515["sharpe_zero_rf"] is not None and math.isfinite(i515["sharpe_zero_rf"])
    assert i515["tracking_diff_pct"] is not None
    assert i515["total_dividends"] is not None and i515["total_dividends"] > 0.0
    assert i515["total_fees"] is not None and i515["total_fees"] > 0.0
    assert i515["trade_count"] >= 2
    assert i515["restricted_count"] == 0

    # Verify exact consistency with single-ETF build_etf_backtest_plan
    single_plan = etf_backtest_builder.build_etf_backtest_plan(
        store,
        "alice",
        draft_id,
        decision_id=dec_id,
        symbol="515080.SH",
        account_id="paper-etf",
        initial_cash=100000.0,
        fee_bps=3.0,
        slippage_bps=5.0,
        fill_price_basis="open",
        include_dividends=True,
        bind_pit_replay_receipt=False,
        as_of_now="2025-01-31T08:00:00+00:00",
    )
    expected_cum = round(
        ((single_plan["preview"]["ledger"]["nav"] - 100000.0) / 100000.0) * 100.0, 4
    )
    expected_track = round(
        (single_plan["preview"]["differences"]["account_vs_theory"] / 100000.0) * 100.0, 4
    )
    assert i515["cumulative_return_pct"] == expected_cum
    assert i515["tracking_diff_pct"] == expected_track
    span_days = (date(2025, 1, 27) - date(2024, 10, 8)).days
    expected_cagr = round(
        (((single_plan["preview"]["ledger"]["nav"] / 100000.0) ** (365.0 / span_days)) - 1.0)
        * 100.0,
        4,
    )
    assert i515["cagr_pct"] == expected_cagr

    # 2. 510880.SH: eligible with lower return than 515080.SH
    i510 = by_sym["510880.SH"]
    assert i510["eligible"] is True
    assert i510["cumulative_return_pct"] < i515["cumulative_return_pct"]
    assert i510["max_drawdown_pct"] < 0.0

    # 3. 512890.SH: eligible with 1 trade & 3 restricted dates honestly reported
    i512 = by_sym["512890.SH"]
    assert i512["eligible"] is True
    assert i512["trade_count"] == 1
    assert i512["restricted_count"] == 3
    assert i512["gap_count"] >= 3

    # 4. 519999.SH: unlisted on every rebalance date -> eligible=False with honest error
    i519 = by_sym["519999.SH"]
    assert i519["eligible"] is False
    assert i519["error"]
    assert i519["cumulative_return_pct"] is None
    assert i519["trade_count"] == 0
    assert i519["restricted_count"] >= 1

    # 5. 999999.SH: missing from PIT lake -> eligible=False with honest error, batch still succeeded
    i999 = by_sym["999999.SH"]
    assert i999["eligible"] is False
    assert i999["error"] and "999999.SH" in i999["error"]
    assert i999["cumulative_return_pct"] is None
    assert i999["cagr_pct"] is None
    assert i999["max_drawdown_pct"] is None
    assert i999["sharpe_zero_rf"] is None

    # Best symbol picks highest cumulative_return_pct among eligible ETFs
    assert res["best_symbol"] == "515080.SH"


def test_compare_etf_short_span_and_missing_benchmark_are_honest_none(tmp_path, monkeypatch):
    lake = _create_compare_pit_lake(tmp_path / "pit_nobench.sqlite", include_index_bars=False)
    _client, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=lake)
    # Single month 2024-09 -> fill 2024-10-08, mark 2024-10-31 (23 days < 30 days, only 1 mark)
    draft_id, dec_id = _seed_approved_draft(
        store,
        "alice",
        periods=[{"period": "2024-09", "target": 1.0}],
        draft_id="draft-short",
    )

    res = etf_backtest_builder.compare_etf_vehicles(
        store,
        draft_id,
        decision_id=dec_id,
        symbols=["515080.SH"],
        account_id="paper-etf",
        initial_cash=100000.0,
        fee_bps=1.0,
        slippage_bps=2.0,
        as_of_now="2024-10-31T12:00:00+00:00",
    )
    assert res["benchmark_return_pct"] is None
    assert res["theory_return_pct"] is None
    item = res["items"][0]
    assert item["eligible"] is True
    assert item["cumulative_return_pct"] is not None
    assert item["cagr_pct"] is None  # 23 days < 30 days
    assert item["sharpe_zero_rf"] is None  # < 2 mark-to-mark return periods
    assert item["tracking_diff_pct"] is None  # no benchmark index bars


def test_compare_etf_http_route_auth_validation_and_pit_guard(tmp_path, monkeypatch):
    lake = _create_compare_pit_lake(tmp_path / "pit_http.sqlite", include_index_bars=True)
    client, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=lake, principal_id="alice")
    draft_id, dec_id = _seed_approved_draft(store, "alice", periods=FOUR_MONTH_PERIODS)

    # Valid POST /api/research/research-drafts/{draft_id}/rsi/backtest/compare
    resp = client.post(
        f"{DRAFTS}/{draft_id}/rsi/backtest/compare",
        json={
            "decision_id": dec_id,
            "symbols": ["515080.SH", "510880.SH", "999999.SH"],
            "account_id": "paper-etf",
            "initial_cash": 100000.0,
            "fee_bps": 2.0,
            "slippage_bps": 3.0,
            "fill_price_basis": "open",
            "include_dividends": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["best_symbol"] == "515080.SH"
    assert len(data["items"]) == 3
    assert data["items"][2]["eligible"] is False

    # Reject empty symbols and >5 symbols with 422 invalid_compare_symbols
    bad_empty = client.post(
        f"{DRAFTS}/{draft_id}/rsi/backtest/compare",
        json={"decision_id": dec_id, "symbols": []},
    )
    assert bad_empty.status_code == 422
    assert bad_empty.json()["error"]["code"] == "invalid_compare_symbols"

    bad_many = client.post(
        f"{DRAFTS}/{draft_id}/rsi/backtest/compare",
        json={
            "decision_id": dec_id,
            "symbols": ["A.SH", "B.SH", "C.SH", "D.SH", "E.SH", "F.SH"],
        },
    )
    assert bad_many.status_code == 422
    assert bad_many.json()["error"]["code"] == "invalid_compare_symbols"

    # Unauthenticated / local_primary principal is rejected (403)
    unauth_client, unauth_store = _build_test_app(
        tmp_path / "unauth", monkeypatch, lake_db_path=lake, principal_id=None
    )
    _seed_approved_draft(unauth_store, "alice", periods=FOUR_MONTH_PERIODS)
    denied = unauth_client.post(
        f"{DRAFTS}/{draft_id}/rsi/backtest/compare",
        json={"decision_id": dec_id, "symbols": ["515080.SH"]},
    )
    assert denied.status_code == 403

    # Tenant isolation: bob cannot compare alice's draft (404)
    bob_client, _ = _build_test_app(
        tmp_path / "bob", monkeypatch, lake_db_path=lake, principal_id="bob"
    )
    bob_client.app.state.research.store = store
    cross = bob_client.post(
        f"{DRAFTS}/{draft_id}/rsi/backtest/compare",
        json={"decision_id": dec_id, "symbols": ["515080.SH"]},
    )
    assert cross.status_code in (403, 404)

    # Layer boundary check: zero direct pit_lake / market_store / research_engine imports
    builder_src = Path(etf_backtest_builder.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "import pit_lake",
        "from pit_lake",
        "import market_store",
        "from market_store",
        "import research_engine",
        "from research_engine",
    ):
        assert forbidden not in builder_src
