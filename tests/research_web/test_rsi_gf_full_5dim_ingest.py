"""Wave 7 Track A tests: 3/N-dim weight precision fix (ledger.py) & ingest-workdisk-gf-full CLI."""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import math
import plistlib
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.research_web.datahub.monthly_facts import read_monthly_fact
from app.research_web.datahub.rsi_monthly_store import RsiMonthlyStore, calendar_month_end
from app.research_web.research_rsi import (
    backtest,
    coverage,
    data_adapter,
    etf_backtest_builder,
    ledger,
    reproduction,
    review,
    simulation,
    sources,
    strategy_templates,
)
from app.research_web.research_rsi.account_verifier import WorkDiskAccountVerifier
from app.research_web.store import Store, StoreError
from scripts import rsi_monthly_ingest

ALL_GF_8_FIELDS = (
    "cpi_yoy",
    "cgb_1y_ytm",
    "pb",
    "dividend_fund_aum",
    "dividend_fund_share",
    "volatility",
    "market_return",
    "mfi_14",
)
ALL_GF_9_FIELDS = (*ALL_GF_8_FIELDS, "index_return")
ALL_GF_12_FIELDS = (*ALL_GF_9_FIELDS, "rsi_14", "macd_hist", "ma_spread")


def _periods(start_year: int, start_month: int, count: int) -> list[str]:
    base = start_year * 12 + (start_month - 1)
    return [f"{(base + i) // 12:04d}-{(base + i) % 12 + 1:02d}" for i in range(count)]


def _last_weekday(period: str) -> date:
    end = calendar_month_end(period)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def _decimal_places(value: float) -> int:
    exp = Decimal(str(value)).as_tuple().exponent
    assert isinstance(exp, int)
    return max(0, -exp)


def _make_repro_context(
    cov_result: dict,
    *,
    owner: str = "alice",
    extra_records: list[dict] | None = None,
) -> dict:
    src = {"source_id": "upload:" + "c" * 64, "version": "c" * 64}
    now_dt = datetime.now(UTC) + timedelta(minutes=5)
    now_iso = now_dt.isoformat()
    expires_iso = (now_dt + timedelta(days=30)).isoformat()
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
                "expires_at": expires_iso,
            },
        },
        *(extra_records or []),
    ]
    return {
        "owner": owner,
        "actor": owner,
        "mode": "real",
        "draft": {"source": src, "as_of": now_dt.date().isoformat()},
        "records": records,
        "now": now_iso,
    }


def _ingest_and_check_coverage(
    store_root: Path,
    *,
    market: str,
    rule: dict,
    period_values: list[tuple[str, dict[str, float | None]]],
    source_id: str = "w7_fixture_src",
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
        source_origin="w7_test_fixture",
        observations=observations,
        provenance_mode="historical_vintage",
        vintage_grade="official_vintage_archive",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    monthly.grant_binding(
        "alice",
        market,
        role="original",
        source_id=source_id,
        fields=tuple(rule["fields"]),
        provenance_mode="historical_vintage",
    )
    source = {"source_id": "upload:" + "c" * 64, "version": "c" * 64}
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
    return coverage.apply(
        "check_data",
        {
            "extract_id": "v1",
            "fields": list(rule["fields"]),
            "end_month": rule["end_month"],
            "months": rule["months"],
        },
        ctx,
    )


def _create_mini_pit_lake(db_path: Path, periods: list[str]) -> Path:
    """Create a minimal offline PIT lake with 515080.SH daily bars + index bars for given periods."""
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
    conn.execute(
        "INSERT INTO dim_assets VALUES ('515080.SH', '515080', '中证红利ETF', 'etf', 'SH', NULL)"
    )

    # Build weekdays covering one month before first period through one month after last period.
    y0, m0 = int(periods[0][:4]), int(periods[0][5:7])
    y1, m1 = int(periods[-1][:4]), int(periods[-1][5:7])
    start_d = date(y0, m0, 1) - timedelta(days=15)
    end_d = calendar_month_end(
        f"{y1 + (1 if m1 == 12 else 0):04d}-{(1 if m1 == 12 else m1 + 1):02d}"
    )
    cur = start_d
    px = 1.40
    idx_px = 10000.0
    step = 0
    while cur <= end_d:
        if cur.weekday() < 5:
            ds = cur.isoformat()
            px = round(1.40 + step * 0.002, 4)
            idx_px = round(10000.0 + step * 15.0, 2)
            conn.execute("INSERT INTO trading_calendar VALUES ('CN', ?, 1)", (ds,))
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES ('515080.SH', ?, 'etf', ?, ?, ?, ?, 1500000.0, 0.5, ?, 'exchange_close', 'pit_fixture')",
                (ds, px, round(px + 0.02, 4), round(px - 0.02, 4), px, ds),
            )
            conn.execute(
                "INSERT INTO fund_records_pit VALUES ('515080.SH', ?, ?, 'official_release', 'nav', 'default', ?, ?, 'pit_fixture')",
                (ds, ds, px, px),
            )
            conn.execute(
                "INSERT INTO index_daily_bars VALUES ('H00922.CSI', '中证红利全收益', 'index', ?, ?, ?, ?, ?, ?, 0, 0, 0.5, 'pit_fixture')",
                (ds, ds, idx_px, idx_px + 20.0, idx_px - 20.0, idx_px),
            )
            step += 1
        cur += timedelta(days=1)
    conn.commit()
    conn.close()
    return db_path


def _make_pdf_bytes(text: str) -> bytes:
    from io import BytesIO

    from reportlab.pdfgen.canvas import Canvas

    buf = BytesIO()
    pdf = Canvas(buf)
    pdf.drawString(50, 750, text)
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _seed_draft_with_approved_run(
    store: Store,
    owner: str,
    run_result: dict,
    *,
    as_of: str = "2026-12-31",
) -> tuple[str, str]:
    store.save()
    saved = sources.save_upload(store, owner, "gf-w7.pdf", _make_pdf_bytes("GF Five-Dim Dividend"))
    sha = saved["upload"]["sha256"]
    draft_id = "draft-w7-m5"
    with store.write_lock:
        store.data.setdefault("research_drafts", {})[owner] = {
            "items": {
                draft_id: {
                    "id": draft_id,
                    "source_id": f"upload:{sha}",
                    "version": sha,
                    "generation": 0,
                    "question": "广发五维度红利择时回测",
                    "as_of": as_of,
                }
            },
            "requests": {},
        }
        records = [
            {
                "id": "run1",
                "action": "reproduce",
                "actor": owner,
                "created_at": f"{as_of}T01:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [],
                "as_of": as_of,
                "question": "广发五维度红利择时回测",
                "result": run_result,
            },
            {
                "id": "rev1",
                "action": "review",
                "actor": "bob",
                "created_at": f"{as_of}T02:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": ["run1"],
                "as_of": as_of,
                "question": "广发五维度红利择时回测",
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
                "created_at": f"{as_of}T03:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": ["rev1"],
                "as_of": as_of,
                "question": "广发五维度红利择时回测",
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "decision": "approve",
                    "run_id": "run1",
                    "review_id": "rev1",
                },
            },
        ]
        store.data.setdefault("research_rsi", {})[owner] = {
            draft_id: {"records": records, "requests": {}, "bytes": 4096}
        }
        store.save()
    sources.bind_request(
        SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(research=SimpleNamespace(store=store)))
        )
    )
    return draft_id, "dec1"


def test_gf_3dim_weight_precision_passes_ledger_and_etf_backtest_builder(tmp_path):
    """3-dim gf_five_dim_dividend quantizes weights cleanly to <=6 decimals & passes ledger.py + M5 builder."""
    # Confirm ledger.py's strict 8-decimal invariant is NOT weakened!
    with pytest.raises(StoreError) as exc_info:
        ledger.amount(0.666666666666)
    assert "最多八位小数" in str(exc_info.value)

    # 10 months with window_months=5 -> 6 decision periods covering all 3-dim trigger counts:
    # 0 triggered -> 1.0
    # 0.5 triggered (CPI only) -> 5/6 = 0.833333
    # 1 triggered (valuation) -> 2/3 = 0.666667
    # 1.5 triggered (CPI + valuation) -> 0.5
    # 2 triggered (macro full + valuation) -> 1/3 = 0.333333
    # 3 triggered (all 3 dims) -> 0.0
    periods = _periods(2024, 1, 10)
    spec = [
        (False, False, False, False, 0.01, 1.0),
        (True, False, False, False, 0.02, 0.833333),
        (False, False, True, False, 0.01, 0.666667),
        (True, False, True, False, 0.01, 0.5),
        (True, True, True, False, 0.01, 0.333333),
        (True, True, True, True, -0.04, 0.0),
    ]
    base_warm = [10.0, 20.0, 30.0, 40.0]
    series: dict[str, list[float]] = {
        "cpi_yoy": list(base_warm),
        "cgb_1y_ytm": list(base_warm),
        "pb": list(base_warm),
        "volatility": list(base_warm),
        "market_return": [0.01] * 4,
    }
    hi = 100.0
    lo = 5.0
    for cpi_t, cgb_t, pb_t, vol_t, mkt_ret, _ in spec:
        hi += 10.0
        lo -= 0.1
        series["cpi_yoy"].append(hi if cpi_t else lo)
        series["cgb_1y_ytm"].append(hi if cgb_t else lo)
        series["pb"].append(hi if pb_t else lo)
        series["volatility"].append(hi if vol_t else lo)
        series["market_return"].append(mkt_ret)

    period_values = [(p, {k: series[k][i] for k in series}) for i, p in enumerate(periods)]
    rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["macro", "valuation", "volatility"],
            "pct_threshold": 0.8,
            "window_months": 5,
        },
        "market": "H00922.CSI",
        "fields": ["cpi_yoy", "cgb_1y_ytm", "pb", "volatility", "market_return"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }

    cov = _ingest_and_check_coverage(
        tmp_path / "monthly", market="H00922.CSI", rule=rule, period_values=period_values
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
    expected_weights = [row[-1] for row in spec]
    assert [p["target_weight"] for p in run["periods"]] == expected_weights
    assert [p["target"] for p in run["periods"]] == expected_weights

    # Every emitted weight must be <= 6 decimal places and pass strict ledger.amount() directly.
    for row in run["periods"]:
        assert _decimal_places(row["target"]) <= 6
        assert _decimal_places(row["target_weight"]) <= 6
        ledger.amount(row["target"])
        for dim_w in row["dimension_weights"].values():
            assert _decimal_places(dim_w) <= 6
            ledger.amount(dim_w)

    # Full M5 ETF auto-backtest builder + backtest.apply pass cleanly with 3-dim quantized targets!
    store = Store(tmp_path / "web_store")
    draft_id, decision_id = _seed_draft_with_approved_run(store, "alice", run, as_of="2024-12-31")
    pit_db = _create_mini_pit_lake(
        tmp_path / "pit_lake.sqlite3", [p["period"] for p in run["periods"]]
    )
    verifier = WorkDiskAccountVerifier(
        tmp_path / "web_store",
        receipt_root=tmp_path / "receipts",
        lake_db_path=pit_db,
    )
    plan = etf_backtest_builder.build_etf_backtest_plan(
        store,
        "alice",
        draft_id,
        decision_id=decision_id,
        symbol="515080.SH",
        account_id="acct-3dim",
        initial_cash=100000.0,
        as_of_now="2024-12-31T08:00:00+00:00",
        verifier=verifier,
    )
    assert plan["preview"]["account"]["nav"] > 0
    assert any(ev["kind"] == "fill" for ev in plan["events"])
    assert any(
        math.isclose(entry["target"], 0.666667, abs_tol=1e-9)
        for entry in plan["preview"]["entries"]
    )

    # Verify direct backtest.apply also succeeds with the 3-dim quantized periods & events!
    direct_bt = backtest.apply(
        "backtest",
        {
            "decision_id": decision_id,
            "vehicle": plan["vehicle"],
            "account": plan["account"],
            "events": plan["events"],
        },
        {
            "owner": "alice",
            "actor": "alice",
            "mode": "real",
            "now": "2024-12-31T08:00:00+00:00",
            "records": store.data["research_rsi"]["alice"][draft_id]["records"],
            "verify_account": lambda _action, payload, _ctx: {
                **payload,
                "evidence_refs": plan["pit_evidence_refs"],
            },
        },
    )
    assert direct_bt["status"] == "complete"
    assert direct_bt["account"]["nav"] == plan["preview"]["account"]["nav"]

    # Defensive guard in etf_backtest_builder also tolerates a legacy 12-decimal target cleanly.
    legacy_run = {
        **run,
        "periods": [
            {**row, "target": 0.666666666666} if row["target"] == 0.666667 else row
            for row in run["periods"]
        ],
    }
    legacy_store = Store(tmp_path / "legacy_web_store")
    legacy_draft, legacy_dec = _seed_draft_with_approved_run(
        legacy_store, "alice", legacy_run, as_of="2024-12-31"
    )
    legacy_plan = etf_backtest_builder.build_etf_backtest_plan(
        legacy_store,
        "alice",
        legacy_draft,
        decision_id=legacy_dec,
        symbol="515080.SH",
        account_id="acct-legacy",
        initial_cash=100000.0,
        as_of_now="2024-12-31T08:00:00+00:00",
        verifier=verifier,
    )
    assert legacy_plan["preview"]["account"]["nav"] > 0


def test_all_strategy_templates_quantize_rational_and_float_weights_to_6_decimals(tmp_path):
    """PB (1-0.7), composite (1/3), sector_rotation (top_k=3), and 5-dim exact tiers all pass ledger.amount."""
    # Exact 5-dim bit-for-bit preservation check
    for exact in (0.0, 0.1, 0.2, 0.4, 0.5, 0.6, 0.8, 1.0):
        assert strategy_templates._quantize_weight(exact) == exact

    # 1. PB with reduction=0.7 (1 - 0.7 == 0.30000000000000004 in IEEE 754!)
    pb_periods = _periods(2020, 1, 60)
    pb_vals = [(p, {"pb": float(i + 1)}) for i, p in enumerate(pb_periods)]
    pb_rule = {
        "strategy": "pb_lf_60_inclusive_full",
        "strategy_params": {"reduction": 0.7},
        "market": "H00922.CSI",
        "fields": ["pb"],
        "end_month": pb_periods[-1],
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_pb = _ingest_and_check_coverage(
        tmp_path / "pb", market="H00922.CSI", rule=pb_rule, period_values=pb_vals
    )
    run_pb = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_pb),
    )
    assert run_pb["periods"][0]["target"] == 0.3
    ledger.amount(run_pb["periods"][0]["target"])

    # 2. composite_score_timing with neutral_weight = 1/3
    comp_rule = {
        "strategy": "composite_score_timing",
        "strategy_params": {
            "bullish_threshold": 0.5,
            "bearish_threshold": -0.5,
            "bullish_weight": 1.0,
            "neutral_weight": 1.0 / 3.0,
            "bearish_weight": 0.0,
            "score_field": "composite_score",
        },
        "market": "H00922.CSI",
        "fields": ["composite_score"],
        "end_month": "2024-03",
        "months": 3,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_comp = _ingest_and_check_coverage(
        tmp_path / "comp",
        market="H00922.CSI",
        rule=comp_rule,
        period_values=[
            ("2024-01", {"composite_score": 0.8}),
            ("2024-02", {"composite_score": 0.0}),
            ("2024-03", {"composite_score": -0.8}),
        ],
    )
    run_comp = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_comp),
    )
    assert [p["target"] for p in run_comp["periods"]] == [1.0, 0.333333, 0.0]
    for p in run_comp["periods"]:
        ledger.amount(p["target"])

    # 3. sector_rotation_top_k with top_k=3 & min_score yielding 2/3 target_weight
    sec_fields = ["sec_a", "sec_b", "sec_c", "sec_d"]
    sec_rule = {
        "strategy": "sector_rotation_top_k",
        "strategy_params": {
            "top_k": 3,
            "universe_fields": sec_fields,
            "min_score": 0.5,
        },
        "market": "H00922.CSI",
        "fields": sec_fields,
        "end_month": "2024-02",
        "months": 2,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_sec = _ingest_and_check_coverage(
        tmp_path / "sec",
        market="H00922.CSI",
        rule=sec_rule,
        period_values=[
            ("2024-01", {"sec_a": 0.9, "sec_b": 0.8, "sec_c": 0.7, "sec_d": 0.1}),
            ("2024-02", {"sec_a": 0.9, "sec_b": 0.8, "sec_c": 0.2, "sec_d": 0.1}),
        ],
    )
    run_sec = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_sec),
    )
    assert [p["target"] for p in run_sec["periods"]] == [1.0, 0.666667]
    assert run_sec["periods"][1]["cash_weight"] == 0.333333
    assert run_sec["periods"][1]["sector_weights"] == {"sec_a": 0.333333, "sec_b": 0.333333}
    for p in run_sec["periods"]:
        ledger.amount(p["target"])
        ledger.amount(p["cash_weight"])


def _build_offline_gf_source_dir(
    root: Path,
    *,
    num_months: int = 12,
    include_fund_history: bool = True,
    include_incomplete_tail_month: bool = True,
    inject_lookahead_month: str | None = None,
) -> tuple[Path, list[str], list[tuple[date, float, float, float, float]]]:
    """Create an offline hsscsoy-timing-style CSV fixture directory with daily + monthly + fund CSVs."""
    root.mkdir(parents=True, exist_ok=True)
    periods = _periods(2024, 1, num_months)

    # Generate daily OHLCV bars covering all weekdays in periods (+ optional incomplete next month).
    first_day = date(2024, 1, 2)
    last_complete_end = calendar_month_end(periods[-1])
    if include_incomplete_tail_month:
        next_y = last_complete_end.year + (1 if last_complete_end.month == 12 else 0)
        next_m = 1 if last_complete_end.month == 12 else last_complete_end.month + 1
        final_day = date(next_y, next_m, 10)  # Incomplete month (>4 days before month end)
    else:
        final_day = last_complete_end

    daily_bars: list[tuple[date, float, float, float, float]] = []
    cur = first_day
    step = 0
    close = 5000.0
    while cur <= final_day:
        if cur.weekday() < 5:
            # Make month index 11 (2024-12) consistently falling in last 14 days so MFI <= 20!
            if cur.year == 2024 and cur.month == 12:
                delta = -25.0
            else:
                delta = 20.0 if step % 3 != 0 else -10.0
            close = max(1000.0, close + delta)
            high = round(close + 15.0, 4)
            low = round(close - 15.0, 4)
            vol = round(10_000_000.0 + step * 50_000.0, 2)
            daily_bars.append((cur, high, low, round(close, 4), vol))
            step += 1
        cur += timedelta(days=1)

    with (root / "csi_dividend_daily.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "date",
                "csi_div_close",
                "open",
                "high",
                "low",
                "volume",
                "csi_div_tri",
                "csi_all",
                "pb_lf",
                "dividend_yield_pct",
            ]
        )
        for d, h, lo, c, v in daily_bars:
            writer.writerow(
                [d.isoformat(), c, c, h, lo, v, round(c * 2.0, 4), round(c * 1.1, 4), 0.85, 4.5]
            )

    last_day_by_month: dict[str, date] = {}
    for d, *_ in daily_bars:
        last_day_by_month[d.isoformat()[:7]] = d

    # Quarterly fund_history.csv covering 2023Q4 (available 2024-01-30) through 2024Q3
    if include_fund_history:
        fund_dir = root / "backtest_abc"
        fund_dir.mkdir(parents=True, exist_ok=True)
        with (fund_dir / "fund_history.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "date",
                    "period",
                    "available",
                    "cn_dividend_count",
                    "cn_dividend_nav_cny",
                    "cn_dividend_pct",
                ]
            )
            writer.writerow(["2024-01-30", "20231231", "20240130", 180, 150000000000.0, 2.10])
            writer.writerow(["2024-04-30", "20240331", "20240430", 185, 165000000000.0, 2.35])
            writer.writerow(["2024-07-31", "20240630", "20240731", 190, 180000000000.0, 2.60])
            writer.writerow(["2024-10-31", "20240930", "20241031", 195, 220000000000.0, 3.20])

    # Monthly CSV matching real WorkDisk column schema
    monthly_cols = [
        "date",
        "csi_div_close",
        "csi_div_tri",
        "csi_all",
        "pb_lf",
        "dividend_yield_pct",
        "market_return_pct",
        "price_vol60d_pct",
        "tri_vol60d_pct",
        "cpi_month",
        "cpi_release",
        "cpi_yoy_pct",
        "cgb_1y_pct_date",
        "cgb_1y_pct",
        "period",
        "available",
        "cn_dividend_nav_cny",
        "cn_dividend_pct",
    ]
    tri = 10000.0
    with (root / "csi_dividend_monthly.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=monthly_cols)
        writer.writeheader()
        for idx, p in enumerate(periods):
            row_date = last_day_by_month[p]
            tri = round(tri * (1.02 if idx % 3 != 2 else 0.97), 4)
            cgb_dt = row_date - timedelta(days=1)
            cpi_rel = date(row_date.year, row_date.month, 10)
            if inject_lookahead_month == p:
                # Deliberate lookahead: cpi_release AFTER row_date!
                cpi_rel = row_date + timedelta(days=1)
            # Leave first 3 months' fund columns blank in monthly CSV (mirroring real WorkDisk CSV!)
            if idx < 3:
                f_period, f_avail, f_aum, f_share = "", "", "", ""
            elif idx < 6:
                f_period, f_avail, f_aum, f_share = (
                    "2024-03-31",
                    "2024-04-30",
                    "165000000000.0",
                    "2.35",
                )
            elif idx < 9:
                f_period, f_avail, f_aum, f_share = (
                    "2024-06-30",
                    "2024-07-31",
                    "180000000000.0",
                    "2.60",
                )
            else:
                f_period, f_avail, f_aum, f_share = (
                    "2024-09-30",
                    "2024-10-31",
                    "220000000000.0",
                    "3.20",
                )
            mkt_ret_pct = (
                ""
                if idx == 0
                else (f"{-5.37873147:.8f}" if idx == 8 else f"{1.25 + idx * 0.1:.6f}")
            )
            writer.writerow(
                {
                    "date": row_date.isoformat(),
                    "csi_div_close": round(tri / 2.0, 4),
                    "csi_div_tri": tri,
                    "csi_all": round(5000.0 + idx * 40.0, 4),
                    "pb_lf": round(0.75 + idx * 0.02, 4),
                    "dividend_yield_pct": 4.5,
                    "market_return_pct": mkt_ret_pct,
                    "price_vol60d_pct": round(0.85 + idx * 0.05, 6),
                    "tri_vol60d_pct": round(0.84 + idx * 0.05, 6),
                    "cpi_month": p,
                    "cpi_release": cpi_rel.isoformat(),
                    "cpi_yoy_pct": round(0.4 + idx * 0.15, 4),
                    "cgb_1y_pct_date": cgb_dt.isoformat(),
                    "cgb_1y_pct": round(1.20 + idx * 0.05, 4),
                    "period": f_period,
                    "available": f_avail,
                    "cn_dividend_nav_cny": f_aum,
                    "cn_dividend_pct": f_share,
                }
            )
    return root, periods, daily_bars


def _hand_compute_mfi14(
    bars: list[tuple[date, float, float, float, float]], target_day: date
) -> float:
    """Independent reference GF 20200103 p.67-68 MFI(14) calculation for test verification."""
    idx = next(i for i, row in enumerate(bars) if row[0] == target_day)
    assert idx >= 14
    pos = 0.0
    neg = 0.0
    for k in range(idx - 13, idx + 1):
        tp_cur = (bars[k][1] + bars[k][2] + bars[k][3]) / 3.0
        tp_prev = (bars[k - 1][1] + bars[k - 1][2] + bars[k - 1][3]) / 3.0
        raw_mf = tp_cur * bars[k][4]
        if tp_cur > tp_prev:
            pos += raw_mf
        elif tp_cur < tp_prev:
            neg += raw_mf
    if pos == 0.0 and neg == 0.0:
        return 50.0
    if neg == 0.0:
        return 100.0
    return round(100.0 - 100.0 / (1.0 + pos / neg), 8)


def test_ingest_workdisk_gf_full_offline_fixture_all_9_fields_mfi_and_provenance(tmp_path):
    """Offline ingest-workdisk-gf-full extracts all 9 fields, exact MFI(14), PIT dates & historical_vintage."""
    src_dir, _periods, daily_bars = _build_offline_gf_source_dir(tmp_path / "gf_src", num_months=12)
    monthly_before = hashlib.sha256((src_dir / "csi_dividend_monthly.csv").read_bytes()).hexdigest()
    daily_before = hashlib.sha256((src_dir / "csi_dividend_daily.csv").read_bytes()).hexdigest()

    store_root = tmp_path / "monthly_store"

    # 1. --dry-run --json reports all 5 dims + all 9 fields without touching store_root.
    dry_buf = io.StringIO()
    with contextlib.redirect_stdout(dry_buf):
        rc_dry = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(store_root),
                "--source-dir",
                str(src_dir),
                "--dry-run",
                "--json",
            ]
        )
    assert rc_dry == 0
    dry_report = json.loads(dry_buf.getvalue())
    assert dry_report["ok"] is True
    assert dry_report["dry_run"] is True
    assert dry_report["provenance_mode"] == "historical_vintage"
    assert dry_report["vintage_grade"] == "official_vintage_archive"
    assert dry_report["post_hoc_export_unverified"] is False
    assert dry_report["fund_history_used"] is True
    assert dry_report["fund_history_backfilled_months"] == 3
    assert set(dry_report["ingested_dimensions"]) == {
        "macro",
        "valuation",
        "crowding",
        "volatility",
        "price_volume",
    }
    assert set(dry_report["fields"]) == set(ALL_GF_12_FIELDS)
    assert dry_report["fields"]["mfi_14"]["end_month"] == "2024-12"  # incomplete 2025-01 skipped!
    assert not (store_root / "rsi_monthly_facts.sqlite3").exists()

    # 2. Real ingest writes all 12 fields cleanly and leaves source CSVs 100% unmodified.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(store_root),
                "--source-dir",
                str(src_dir),
                "--json",
            ]
        )
    assert rc == 0
    report = json.loads(buf.getvalue())
    assert report["ok"] is True
    assert set(report["ingested_fields"]) == set(ALL_GF_12_FIELDS)
    assert (
        hashlib.sha256((src_dir / "csi_dividend_monthly.csv").read_bytes()).hexdigest()
        == monthly_before
    )
    assert (
        hashlib.sha256((src_dir / "csi_dividend_daily.csv").read_bytes()).hexdigest()
        == daily_before
    )

    # 3. Verify stored facts, exact PIT dates, unit conversions, MFI(14), and honest provenance.
    store = RsiMonthlyStore(store_root)
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="workdisk_gf_full",
        fields=ALL_GF_9_FIELDS,
        provenance_mode="historical_vintage",
    )

    # Check 2024-09 (idx=8): market_return = -0.05378731 (<0), exact cpi_release = 2024-09-10,
    # exact cgb_1y_pct_date = 2024-09-29, exact consecutive index_return = 0.97 - 1 = -0.03!
    cutoff_sep = datetime(2024, 9, 30, 23, 59, 59, 999999, tzinfo=UTC)
    cpi_sep = read_monthly_fact(
        lambda: store.resolve_binding("alice", "cpi_yoy"),
        "alice",
        "cpi_yoy",
        date(2024, 9, 30),
        cutoff_sep,
    )
    assert cpi_sep["status"] == "ready"
    assert cpi_sep["observed_trading_date"] == "2024-09-10"
    assert cpi_sep["provenance_mode"] == "historical_vintage"
    assert cpi_sep["vintage_grade"] == "official_vintage_archive"
    assert cpi_sep["post_hoc_export_unverified"] is False
    # Never spoofed ingested_at: must be strictly >= available_at!
    assert datetime.fromisoformat(cpi_sep["ingested_at"]) >= datetime.fromisoformat(
        cpi_sep["available_at"]
    )

    cgb_sep = read_monthly_fact(
        lambda: store.resolve_binding("alice", "cgb_1y_ytm"),
        "alice",
        "cgb_1y_ytm",
        date(2024, 9, 30),
        cutoff_sep,
    )
    assert cgb_sep["status"] == "ready"
    assert cgb_sep["observed_trading_date"] == "2024-09-29"

    mkt_sep = read_monthly_fact(
        lambda: store.resolve_binding("alice", "market_return"),
        "alice",
        "market_return",
        date(2024, 9, 30),
        cutoff_sep,
    )
    assert mkt_sep["status"] == "ready"
    assert mkt_sep["value"] == pytest.approx(-0.05378731, abs=1e-8)
    assert mkt_sep["value"] < 0.0

    idx_ret_sep = read_monthly_fact(
        lambda: store.resolve_binding("alice", "index_return"),
        "alice",
        "index_return",
        date(2024, 9, 30),
        cutoff_sep,
    )
    assert idx_ret_sep["status"] == "ready"
    assert idx_ret_sep["value"] == pytest.approx(-0.03, abs=1e-5)

    # Early month 2024-01 backfilled strictly from backtest_abc/fund_history.csv (available=2024-01-30).
    cutoff_jan = datetime(2024, 1, 31, 23, 59, 59, 999999, tzinfo=UTC)
    aum_jan = read_monthly_fact(
        lambda: store.resolve_binding("alice", "dividend_fund_aum"),
        "alice",
        "dividend_fund_aum",
        date(2024, 1, 31),
        cutoff_jan,
    )
    assert aum_jan["status"] == "ready"
    assert aum_jan["value"] == pytest.approx(150_000_000_000.0)
    assert aum_jan["observed_trading_date"] == "2024-01-30"

    # Exact MFI(14) formula check on 2024-09-30 and oversold 2024-12-31 (<= 20.0).
    mfi_sep = read_monthly_fact(
        lambda: store.resolve_binding("alice", "mfi_14"),
        "alice",
        "mfi_14",
        date(2024, 9, 30),
        cutoff_sep,
    )
    assert mfi_sep["status"] == "ready"
    assert mfi_sep["value"] == _hand_compute_mfi14(daily_bars, date(2024, 9, 30))

    cutoff_dec = datetime(2024, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
    mfi_dec = read_monthly_fact(
        lambda: store.resolve_binding("alice", "mfi_14"),
        "alice",
        "mfi_14",
        date(2024, 12, 31),
        cutoff_dec,
    )
    assert mfi_dec["status"] == "ready"
    assert mfi_dec["value"] == _hand_compute_mfi14(daily_bars, date(2024, 12, 31))
    assert mfi_dec["value"] <= 20.0  # Dec steady decline triggers MFI oversold!

    # 4. Explicit post_hoc_export_unverified vintage grade remains fail-closed unless acknowledged.
    ph_root = tmp_path / "post_hoc_store"
    ph_buf = io.StringIO()
    with contextlib.redirect_stdout(ph_buf):
        rc_ph = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(ph_root),
                "--source-dir",
                str(src_dir),
                "--vintage-grade",
                "post_hoc_export_unverified",
                "--json",
            ]
        )
    assert rc_ph == 0
    ph_report = json.loads(ph_buf.getvalue())
    assert ph_report["post_hoc_export_unverified"] is True
    ph_store = RsiMonthlyStore(ph_root)
    ph_store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="workdisk_gf_full",
        fields=("pb",),
        provenance_mode="historical_vintage",
        allow_post_hoc_acknowledged=False,
    )
    blocked_pb = read_monthly_fact(
        lambda: ph_store.resolve_binding("alice", "pb"),
        "alice",
        "pb",
        date(2024, 9, 30),
        cutoff_sep,
    )
    assert blocked_pb["status"] == "blocked"
    assert blocked_pb["reason"] == "post_hoc_export_unverified"


def test_ingest_workdisk_gf_full_end_to_end_5dim_replay_audit_and_backtest(tmp_path):
    """Full 5/5 dimension GF replay + independent review audit + M5 ETF backtest using CLI-ingested store."""
    src_dir, _periods, _ = _build_offline_gf_source_dir(tmp_path / "gf_e2e_src", num_months=12)
    store_root = tmp_path / "e2e_store"

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(store_root),
                "--source-dir",
                str(src_dir),
                "--json",
            ]
        )
    assert rc == 0

    monthly = RsiMonthlyStore(store_root)
    monthly.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="workdisk_gf_full",
        fields=ALL_GF_9_FIELDS,
        provenance_mode="historical_vintage",
    )

    # Full 11 complete overlapping months (2024-02 .. 2024-12) across all 8 GF strategy fields!
    rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["macro", "valuation", "crowding", "volatility", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 5,
            "mfi_oversold": 20.0,
            "active_only_equal_weight": False,
        },
        "market": "H00922.CSI",
        "fields": list(ALL_GF_8_FIELDS),
        "end_month": "2024-12",
        "months": 11,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    source = {"source_id": "upload:" + "d" * 64, "version": "d" * 64}
    verified = {
        **source,
        "status": "complete",
        "items": [{"verification": {"decision": "confirmed"}}],
        "data_rule": rule,
    }
    post_ingest_now = datetime.now(UTC) + timedelta(minutes=5)
    cov_ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": source, "as_of": post_ingest_now.date().isoformat()},
        "records": [{"action": "verify", "mode": "real", "id": "v1", "result": verified}],
        "now": post_ingest_now.isoformat(),
        "readiness": partial(data_adapter.readiness, SimpleNamespace(root=store_root), "alice"),
    }
    cov = coverage.apply(
        "check_data",
        {
            "extract_id": "v1",
            "fields": list(ALL_GF_8_FIELDS),
            "end_month": "2024-12",
            "months": 11,
        },
        cov_ctx,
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
    assert len(run["periods"]) == 7  # 11 - 5 + 1 = 7 decision months (2024-06..2024-12)
    for row in run["periods"]:
        assert row["active_dimensions"] == [
            "macro",
            "valuation",
            "crowding",
            "volatility",
            "price_volume",
        ]
        assert _decimal_places(row["target_weight"]) <= 6
        ledger.amount(row["target_weight"])

    # Dec 2024 has oversold MFI <= 20 -> price_volume dimension triggered!
    assert run["periods"][-1]["period"] == "2024-12"
    assert run["periods"][-1]["dimension_signals"]["price_volume"]["triggered"] is True
    assert run["periods"][-1]["dimension_weights"]["price_volume"] == 0.0

    # Independent review audit replays identically.
    audit_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_5dim",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": run,
            },
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True and audited["run_id"] == "run_5dim"

    # M5 ETF backtest builder + backtest.apply pass end-to-end!
    web_store = Store(tmp_path / "web_store_5dim")
    draft_id, decision_id = _seed_draft_with_approved_run(
        web_store, "alice", run, as_of="2025-01-31"
    )
    pit_db = _create_mini_pit_lake(
        tmp_path / "pit_5dim.sqlite3", [p["period"] for p in run["periods"]]
    )
    verifier = WorkDiskAccountVerifier(
        tmp_path / "web_store_5dim",
        receipt_root=tmp_path / "receipts_5dim",
        lake_db_path=pit_db,
    )
    plan = etf_backtest_builder.build_etf_backtest_plan(
        web_store,
        "alice",
        draft_id,
        decision_id=decision_id,
        symbol="515080.SH",
        account_id="acct-5dim",
        initial_cash=100000.0,
        as_of_now="2025-01-31T08:00:00+00:00",
        verifier=verifier,
    )
    assert plan["preview"]["account"]["nav"] > 0
    assert len(plan["preview"]["curve"]) >= 7

    # M6 simulation signal event works on non-PB gf_five_dim_dividend runs (percentile=None).
    bt_rec = {
        "id": "bt_5dim",
        "action": "backtest",
        "mode": "real",
        "actor": "alice",
        "created_at": "2025-01-01T08:00:00+00:00",
        "result": {
            "status": "complete",
            "version": "run_5dim",
            "vehicle": plan["vehicle"],
            "account": plan["account"],
        },
    }
    sim_records = [*audit_ctx["records"], bt_rec]
    sim_ctx = {
        **audit_ctx,
        "records": sim_records,
        "now": "2025-01-02T08:00:00+00:00",
        "replay_window": cov,
    }
    frz = simulation.apply(
        "freeze",
        {
            "backtest_id": "bt_5dim",
            "account": "acct-5dim",
            "version": "run_5dim",
            "duration": 30,
            "required_events": ["signal", "order", "fill", "settle"],
            "limits": {"max_order_value": 100000},
        },
        sim_ctx,
    )
    sim_records.append(
        {
            "id": "frz_5dim",
            "action": "freeze",
            "mode": "real",
            "actor": "alice",
            "created_at": "2025-01-02T08:00:00+00:00",
            "result": frz,
        }
    )
    sim_ctx["now"] = "2025-01-03T08:00:00+00:00"
    app = simulation.apply(
        "approve",
        {
            "freeze_id": "frz_5dim",
            "decision": "approve",
            "expires_at": "2025-12-31T00:00:00+00:00",
        },
        sim_ctx,
    )
    sim_records.append(
        {
            "id": "app_5dim",
            "action": "approve",
            "mode": "real",
            "actor": "alice",
            "created_at": "2025-01-03T08:00:00+00:00",
            "result": app,
        }
    )
    sim_ctx["now"] = "2025-01-04T08:00:00+00:00"
    started = simulation.apply("start", {"approval_id": "app_5dim"}, sim_ctx)
    assert started["first_period"] == "2024-12"
    sim_records.append(
        {
            "id": "start_5dim",
            "action": "start",
            "mode": "real",
            "actor": "alice",
            "created_at": "2025-01-04T08:00:00+00:00",
            "result": started,
        }
    )
    sim_ctx["now"] = "2025-01-05T08:00:00+00:00"
    sig = simulation.apply(
        "event",
        {
            "start_id": "start_5dim",
            "event_id": "sig-2024-12",
            "event": {"kind": "signal", "symbol": "515080.SH"},
        },
        sim_ctx,
    )
    assert sig["status"] == "complete"
    assert sig["signal"]["period"] == "2024-12"
    assert sig["signal"]["target"] == run["periods"][-1]["target"]
    assert sig["signal"]["percentile"] is None


def test_ingest_workdisk_gf_full_uuid_guard_lookahead_and_optional_fund_history(tmp_path):
    """APFS UUID guard rejects mismatched WorkDisk UUID, skips lookahead rows, & tolerates missing fund_history."""
    # 1. APFS VolumeUUID mismatch fails closed before reading any file.
    fake_plist = plistlib.dumps(
        {"VolumeUUID": "00000000-0000-0000-0000-000000000000", "FilesystemType": "apfs"}
    )
    fake_proc = SimpleNamespace(stdout=fake_plist, returncode=0)
    with (
        patch.object(Path, "exists", return_value=True),
        patch.object(rsi_monthly_ingest.subprocess, "run", return_value=fake_proc),
    ):
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(err_buf):
            rc_err = rsi_monthly_ingest.main(
                [
                    "ingest-workdisk-gf-full",
                    "--store-root",
                    str(tmp_path / "unused"),
                    "--source-dir",
                    "/Volumes/WorkDisk/Data/RWB/hsscsoy-timing/20261223",
                    "--dry-run",
                    "--json",
                ]
            )
        assert rc_err == 1
        err_payload = json.loads(err_buf.getvalue())
        assert err_payload["ok"] is False
        assert "workdisk_identity_mismatch" in err_payload["error"]

    # 2. Missing backtest_abc/fund_history.csv + lookahead cpi_release row -> skips lookahead, no crash!
    src_no_hist, _, _ = _build_offline_gf_source_dir(
        tmp_path / "gf_no_hist",
        num_months=6,
        include_fund_history=False,
        include_incomplete_tail_month=False,
        inject_lookahead_month="2024-03",
    )
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(tmp_path / "no_hist_store"),
                "--source-dir",
                str(src_no_hist),
                "--dry-run",
                "--json",
            ]
        )
    assert rc == 0
    rep = json.loads(buf.getvalue())
    assert rep["fund_history_used"] is False
    assert rep["fund_history_backfilled_months"] == 0
    assert rep["lookahead_skipped"] == {"cpi_yoy": 1}
    assert rep["fields"]["cpi_yoy"]["count"] == 5  # 6 months minus 1 lookahead month!
    assert (
        rep["fields"]["dividend_fund_aum"]["count"] == 3
    )  # Only months 4..6 present in monthly CSV!
    assert rep["fields"]["dividend_fund_aum"]["start_month"] == "2024-04"
