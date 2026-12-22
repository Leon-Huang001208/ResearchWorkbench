"""Offline unit tests for `scripts/backfill_qdii_etf_adjustments.py`."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web import pit_cockpit_routes
from app.research_web.local_store.reader import _lake_dynamic_adjust_rows
from scripts import backfill_qdii_etf_adjustments as backfill

SCHEMA_SQL = """
CREATE TABLE dim_assets (
    symbol TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    exchange TEXT NOT NULL
);

CREATE TABLE bars_daily_raw (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    asset_type TEXT NOT NULL DEFAULT 'etf',
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    preclose REAL,
    volume REAL,
    amount REAL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date)
);

CREATE TABLE adjustment_factors (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    adj_factor REAL NOT NULL,
    cum_factor REAL NOT NULL,
    ex_div_date TEXT,
    div_cash_ps REAL,
    bonus_share_ps REAL,
    split_ratio REAL,
    factor_contract TEXT NOT NULL DEFAULT 'baostock_fore_v1',
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    source TEXT NOT NULL,
    extra_json TEXT,
    PRIMARY KEY (symbol, trade_date)
);
"""


def _seed_synthetic_qdii_db(db_path: Path) -> None:
    """Create a realistic offline SQLite DB replicating all three 2022 QDII ETF share splits."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.executemany(
            "INSERT INTO dim_assets (symbol, code, name, asset_type, exchange) VALUES (?, ?, ?, 'etf', ?)",
            [
                ("513100.SH", "513100", "纳指ETF国泰", "SH"),
                ("513500.SH", "513500", "标普500ETF博时", "SH"),
                ("159941.SZ", "159941", "纳指ETF广发", "SZ"),
            ],
        )

        # Shared trading dates spanning all three 2022 splits (Jan 14, Mar 30, Jul 05)
        series_map: dict[str, list[tuple[str, float]]] = {
            "513100.SH": [
                ("2022-01-11", 5.101),
                ("2022-01-12", 5.192),
                ("2022-01-14", 1.015),  # 1-for-5 split (-80.45% raw, -2.25% adj)
                ("2022-01-17", 1.014),
                ("2022-03-28", 1.040),
                ("2022-03-30", 1.055),
                ("2022-07-04", 0.980),
                ("2022-07-05", 0.992),
                ("2022-07-06", 1.005),
            ],
            "513500.SH": [
                ("2022-01-11", 2.710),
                ("2022-01-12", 2.740),
                ("2022-01-14", 2.720),
                ("2022-01-17", 2.705),
                ("2022-03-28", 2.735),
                ("2022-03-30", 1.390),  # 1-for-2 split (-49.18% raw, +1.65% adj)
                ("2022-07-04", 1.310),
                ("2022-07-05", 1.325),
                ("2022-07-06", 1.335),
            ],
            "159941.SZ": [
                ("2022-01-11", 2.510),
                ("2022-01-12", 2.550),
                ("2022-01-14", 2.495),
                ("2022-01-17", 2.480),
                ("2022-03-28", 2.520),
                ("2022-03-30", 2.560),
                ("2022-07-04", 2.384),
                ("2022-07-05", 0.604),  # 1-for-4 split (-74.66% raw, +1.34% adj)
                ("2022-07-06", 0.611),
            ],
        }
        bar_rows = []
        for sym, pts in series_map.items():
            for dt, close in pts:
                bar_rows.append(
                    (
                        sym,
                        dt,
                        "etf",
                        close,
                        close * 1.01,
                        close * 0.99,
                        close,
                        None,
                        100000.0,
                        close * 100000.0,
                        dt,
                        "vendor_native",
                        "akshare_sina_etf_daily",
                    )
                )
        conn.executemany(
            """
            INSERT INTO bars_daily_raw (
                symbol, trade_date, asset_type, open, high, low, close,
                preclose, volume, amount, available_at, pit_basis, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            bar_rows,
        )


def test_dry_run_verifies_without_mutating_database(tmp_path: Path) -> None:
    db_path = tmp_path / "lake" / "research.sqlite3"
    _seed_synthetic_qdii_db(db_path)

    report = backfill.run_backfill(db_path=db_path, apply=False)
    assert report["mode"] == "dry_run"
    assert report["applied"] is False
    assert report["verified"] is True
    assert report["planned_row_count"] == 6
    assert report["factor_contract"] == "qdii_official_split_v1"
    assert report["pit_basis"] == "exchange_announcement"
    assert report["source"] == "official_exchange_split"

    # Dry-run must leave adjustment_factors untouched (0 rows) and not create .lake.lock
    with sqlite3.connect(str(db_path)) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM adjustment_factors").fetchone()[0]
    assert cnt == 0
    assert not (tmp_path / ".lake.lock").exists()

    # Check exact split-day return corrections
    v_513100 = report["verifications"]["513100.SH"]
    assert v_513100["passed"] is True
    assert v_513100["split_day_checks"][0]["raw_ret_1d_pct"] == pytest.approx(-80.45, abs=0.01)
    assert v_513100["split_day_checks"][0]["adj_ret_1d_pct"] == pytest.approx(-2.25, abs=0.01)
    assert v_513100["max_abs_adj_ret_1d"] < 0.20

    v_513500 = report["verifications"]["513500.SH"]
    assert v_513500["passed"] is True
    assert v_513500["split_day_checks"][0]["raw_ret_1d_pct"] == pytest.approx(-49.18, abs=0.01)
    assert v_513500["split_day_checks"][0]["adj_ret_1d_pct"] == pytest.approx(1.65, abs=0.01)

    v_159941 = report["verifications"]["159941.SZ"]
    assert v_159941["passed"] is True
    assert v_159941["split_day_checks"][0]["raw_ret_1d_pct"] == pytest.approx(-74.66, abs=0.01)
    assert v_159941["split_day_checks"][0]["adj_ret_1d_pct"] == pytest.approx(1.34, abs=0.01)


def test_apply_is_idempotent_and_compatible_with_pit_cockpit_and_reader(tmp_path: Path) -> None:
    db_path = tmp_path / "lake" / "research.sqlite3"
    _seed_synthetic_qdii_db(db_path)

    # Before backfill: pit_cockpit_routes falls back to Tier-3 raw_close with split warnings
    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        for sym in ("513100.SH", "513500.SH", "159941.SZ"):
            _, tier_before, warns_before = pit_cockpit_routes._build_etf_tr_series(
                conn,
                sym,
                end_date=None,
                has_bars=True,
                has_adj=True,
                has_nav=False,
                has_bond=False,
            )
            assert tier_before == "raw_close"
            assert "unadjusted_raw_price_only" in warns_before
            assert "suspected_unadjusted_split" in warns_before

    # Apply once
    r1 = backfill.run_backfill(db_path=db_path, apply=True)
    assert r1["applied"] is True
    assert r1["verified"] is True
    assert r1["written_row_count"] == 6
    assert (tmp_path / ".lake.lock").exists()

    # Apply twice -> idempotent, exact same 6 rows
    r2 = backfill.run_backfill(db_path=db_path, apply=True)
    assert r2["applied"] is True
    assert r2["verified"] is True
    assert r2["written_row_count"] == 6

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM adjustment_factors ORDER BY symbol ASC, trade_date ASC"
        ).fetchall()
        assert len(rows) == 6
        for r in rows:
            assert r["factor_contract"] == "qdii_official_split_v1"
            assert r["pit_basis"] == "exchange_announcement"
            assert r["source"] == "official_exchange_split"

        # Verify pit_cockpit_routes Tier-1 upgrade + zero warnings + continuous split-day return
        expected_split_rets = {
            "513100.SH": ("2022-01-12", "2022-01-14", 1.015 / (5.192 / 5.0) - 1.0),
            "513500.SH": ("2022-03-28", "2022-03-30", 1.390 / (2.735 / 2.0) - 1.0),
            "159941.SZ": ("2022-07-04", "2022-07-05", 0.604 / (2.384 / 4.0) - 1.0),
        }
        for sym, (prev_dt, split_dt, expected_ret) in expected_split_rets.items():
            nav, tier, warns = pit_cockpit_routes._build_etf_tr_series(
                conn,
                sym,
                end_date=None,
                has_bars=True,
                has_adj=True,
                has_nav=False,
                has_bond=False,
            )
            assert tier == "adj_qfq"
            assert warns == []
            actual_ret = nav[split_dt] / nav[prev_dt] - 1.0
            assert actual_ret == pytest.approx(expected_ret, rel=1e-9, abs=1e-9)

            # Verify full-history daily returns stay well below 20%
            dates = sorted(nav.keys())
            for i in range(1, len(dates)):
                daily_ret = nav[dates[i]] / nav[dates[i - 1]] - 1.0
                assert abs(daily_ret) < 0.20

            # Verify pre-split end_date cutoff still yields exact raw return (no distortion)
            nav_pre, tier_pre, warns_pre = pit_cockpit_routes._build_etf_tr_series(
                conn,
                sym,
                end_date="2022-01-12",
                has_bars=True,
                has_adj=True,
                has_nav=False,
                has_bond=False,
            )
            assert tier_pre == "adj_qfq"
            assert warns_pre == []
            assert sorted(nav_pre.keys()) == ["2022-01-11", "2022-01-12"]

            # Verify compatibility with local_store/reader.py `_lake_dynamic_adjust_rows` (QFQ & HFQ & PIT as_of)
            bar_dicts = [
                dict(b)
                for b in conn.execute(
                    "SELECT trade_date, open, high, low, close, preclose FROM bars_daily_raw WHERE symbol = ? ORDER BY trade_date ASC",
                    (sym,),
                ).fetchall()
            ]
            fac_tuples = [
                (str(f["trade_date"]), float(f["adj_factor"]), float(f["cum_factor"]))
                for f in conn.execute(
                    "SELECT trade_date, adj_factor, cum_factor FROM adjustment_factors WHERE symbol = ? ORDER BY trade_date ASC",
                    (sym,),
                ).fetchall()
            ]
            qfq_rows = _lake_dynamic_adjust_rows(bar_dicts, fac_tuples, adjust="qfq")
            hfq_rows = _lake_dynamic_adjust_rows(bar_dicts, fac_tuples, adjust="hfq")
            qfq_by_dt = {r["trade_date"]: r["close"] for r in qfq_rows}
            hfq_by_dt = {r["trade_date"]: r["close"] for r in hfq_rows}

            assert qfq_by_dt[split_dt] / qfq_by_dt[prev_dt] - 1.0 == pytest.approx(
                expected_ret, rel=1e-9, abs=1e-9
            )
            assert hfq_by_dt[split_dt] / hfq_by_dt[prev_dt] - 1.0 == pytest.approx(
                expected_ret, rel=1e-9, abs=1e-9
            )

            # Strict PIT as_of BEFORE split only sees pre-split anchor (zero look-ahead)
            pre_fac_tuples = [
                (str(f["trade_date"]), float(f["adj_factor"]), float(f["cum_factor"]))
                for f in conn.execute(
                    "SELECT trade_date, adj_factor, cum_factor FROM adjustment_factors WHERE symbol = ? AND available_at <= ? ORDER BY trade_date ASC",
                    (sym, prev_dt),
                ).fetchall()
            ]
            assert len(pre_fac_tuples) == 1
            pit_qfq_rows = _lake_dynamic_adjust_rows(
                [b for b in bar_dicts if b["trade_date"] <= prev_dt],
                pre_fac_tuples,
                adjust="qfq",
                as_of=prev_dt,
            )
            raw_prev = next(b["close"] for b in bar_dicts if b["trade_date"] == prev_dt)
            assert pit_qfq_rows[-1]["close"] == pytest.approx(raw_prev, rel=1e-9)


def test_self_verification_fails_closed_on_wrong_split_ratio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "lake" / "research.sqlite3"
    _seed_synthetic_qdii_db(db_path)

    # Corrupt 513100.SH split ratio to 2.0 instead of 5.0 -> leaves ~-61% jump -> must refuse to write!
    bad_splits = dict(backfill.QDII_OFFICIAL_SPLITS)
    bad_splits["513100.SH"] = (
        backfill.OfficialSplitEvent(
            ex_div_date="2022-01-14",
            split_ratio=2.0,
            ratio_desc="1-for-2-bad",
            exchange="SSE",
            etf_name="纳指ETF国泰",
            announcement_ref="test-corrupted",
        ),
    )
    monkeypatch.setattr(backfill, "QDII_OFFICIAL_SPLITS", bad_splits)

    report = backfill.run_backfill(db_path=db_path, apply=True)
    assert report["verified"] is False
    assert report["applied"] is False
    assert report["verifications"]["513100.SH"]["passed"] is False

    with sqlite3.connect(str(db_path)) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM adjustment_factors").fetchone()[0]
    assert cnt == 0


def test_workdisk_uuid_guard_blocks_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_plist = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>VolumeUUID</key>
    <string>00000000-0000-0000-0000-000000000000</string>
    <key>FilesystemType</key>
    <string>apfs</string>
</dict>
</plist>
"""

    class _FakeProc:
        stdout = fake_plist

    monkeypatch.setattr(backfill.Path, "exists", lambda _self: True)
    monkeypatch.setattr(backfill.subprocess, "run", lambda *a, **k: _FakeProc())

    with pytest.raises(RuntimeError, match="workdisk_identity_mismatch"):
        backfill.verify_workdisk_identity_if_needed(
            Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3")
        )


def test_cli_dry_run_and_apply_json_output(tmp_path: Path) -> None:
    db_path = tmp_path / "lake" / "research.sqlite3"
    _seed_synthetic_qdii_db(db_path)

    buf_dry = io.StringIO()
    with contextlib.redirect_stdout(buf_dry):
        rc_dry = backfill.main(["--db", str(db_path), "--dry-run", "--json"])
    assert rc_dry == 0
    dry_payload = json.loads(buf_dry.getvalue())
    assert dry_payload["mode"] == "dry_run"
    assert dry_payload["applied"] is False
    assert dry_payload["verified"] is True

    buf_apply = io.StringIO()
    with contextlib.redirect_stdout(buf_apply):
        rc_apply = backfill.main(["--db", str(db_path), "--apply", "--json"])
    assert rc_apply == 0
    apply_payload = json.loads(buf_apply.getvalue())
    assert apply_payload["mode"] == "apply"
    assert apply_payload["applied"] is True
    assert apply_payload["verified"] is True
    assert apply_payload["written_row_count"] == 6


def test_etf_backtest_endpoint_upgrades_all_three_qdii_etfs_to_adj_qfq(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "lake" / "research.sqlite3"
    _seed_synthetic_qdii_db(db_path)

    monkeypatch.setattr(
        pit_cockpit_routes,
        "resolve_lake_db_path",
        lambda: (tmp_path, db_path),
    )

    app = FastAPI()
    app.include_router(pit_cockpit_routes.router)
    client = TestClient(app)

    req_body = {
        "holdings": [
            {"symbol": "513100.SH", "weight_pct": 34.0},
            {"symbol": "513500.SH", "weight_pct": 33.0},
            {"symbol": "159941.SZ", "weight_pct": 33.0},
        ],
        "lookback": "MAX",
        "rebalance_freq": "none",
        "benchmark": "000300.SH",
        "fee_bps": 0.0,
    }

    # Before backfill: Tier-3 raw_close with suspected_unadjusted_split warnings and fake crash
    resp_before = client.post("/api/research/pit-cockpit/etf-backtest", json=req_body)
    assert resp_before.status_code == 200
    body_before = resp_before.json()
    assert body_before["available"] is True
    assert any("suspected_unadjusted_split" in w for w in body_before["data_warnings"])
    assert body_before["metrics"]["total_return_pct"] < -50.0

    # Apply backfill
    res = backfill.run_backfill(db_path=db_path, apply=True)
    assert res["applied"] is True
    assert res["verified"] is True

    # After backfill: all 3 ETFs upgrade to adj_qfq with zero unadjusted/split warnings
    resp_after = client.post("/api/research/pit-cockpit/etf-backtest", json=req_body)
    assert resp_after.status_code == 200
    body_after = resp_after.json()
    assert body_after["available"] is True
    tiers = {h["symbol"]: h["return_tier"] for h in body_after["holding_contributions"]}
    assert tiers == {
        "513100.SH": "adj_qfq",
        "513500.SH": "adj_qfq",
        "159941.SZ": "adj_qfq",
    }
    assert not any("unadjusted_raw_price_only" in w for w in body_after["data_warnings"])
    assert not any("suspected_unadjusted_split" in w for w in body_after["data_warnings"])
    assert body_after["metrics"]["max_drawdown_pct"] > -20.0
