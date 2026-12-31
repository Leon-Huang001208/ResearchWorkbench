"""Tests for M6 paper-live monthly rebalance advisory & position drift diagnostics."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.research_web.research_rsi import reproduction, simulation


def _make_record(
    rec_id: str,
    action: str,
    created_at: str,
    result: dict,
    *,
    mode: str = "real",
    current: bool = True,
) -> dict:
    return {
        "id": rec_id,
        "action": action,
        "created_at": created_at,
        "mode": mode,
        "current": current,
        "actor": "u1",
        "inputs": [],
        "result": result,
    }


def _base_run_result(
    *,
    account: str = "paper-etf",
    symbol: str = "510880.SH",
    state: str = "running",
    cash: float = 100000.0,
    positions: dict | None = None,
    price: float = 0.0,
    fx: float = 1.0,
    nav: float | None = None,
    max_order_value: float = 50000.0,
    pending: list[str] | None = None,
    reconciled: bool = True,
    expires_at: str = "2099-12-31T00:00:00+00:00",
    signal: dict | None = None,
    start_id: str | None = None,
    invalidated: bool = False,
    differences: dict | None = None,
) -> dict:
    pos = {} if positions is None else dict(positions)
    qty = sum(pos.values()) if pos else 0
    computed_nav = cash + qty * price * fx if nav is None else nav
    result = {
        "status": "complete",
        "gaps": [],
        "account": account,
        "version": "rep-1",
        "state": state,
        "vehicle": {"symbol": symbol, "lot": 100, "currency": "CNY"},
        "limits": {"max_order_value": max_order_value},
        "duration": 60,
        "required_events": ["signal", "order", "fill", "settle"],
        "started_at": "2026-01-02T00:00:00+00:00",
        "expires_at": expires_at,
        "ledger": {
            "cash": cash,
            "positions": pos,
            "fees": 0,
            "settlement": 0,
            "dividends": 0,
            "fx": fx,
            "price": price,
            "nav": computed_nav,
            "fx_pnl": 0,
        },
        "pending": [] if pending is None else list(pending),
        "reconciled": reconciled,
        "differences": {} if differences is None else dict(differences),
    }
    if signal is not None:
        result["signal"] = signal
    if start_id is not None:
        result["start_id"] = start_id
    if invalidated:
        result["invalidated"] = True
    return result


def test_advisory_empty_records_returns_honest_await_signal() -> None:
    adv = simulation.build_rebalance_advisory([], as_of="2026-03-15")
    assert adv["has_run"] is False
    assert adv["action"] == "await_signal"
    assert adv["action_label"] == "等待月末信号"
    assert adv["target_weight"] is None
    assert adv["actual_weight"] is None
    assert adv["drift_weight"] is None
    assert adv["suggested_trade_value"] is None
    assert adv["next_signal_date"] == "2026-03-31"
    assert adv["days_to_next_signal"] == 16
    assert adv["signal_stale"] is False
    assert adv["pending_count"] == 0
    assert adv["reconcile_required"] is False
    assert adv["limit_exceeded"] is False
    assert "尚未启动模拟运行" in adv["summary_note"]


def test_advisory_running_without_signal_awaits_signal_with_zero_actual_weight() -> None:
    records = [
        _make_record(
            "start-1", "start", "2026-03-01T00:00:00+00:00", _base_run_result(reconciled=False)
        ),
    ]
    adv = simulation.build_rebalance_advisory(records, as_of="2026-03-15")
    assert adv["has_run"] is True
    assert adv["start_id"] == "start-1"
    assert adv["action"] == "await_signal"
    assert adv["action_label"] == "等待月末信号"
    assert adv["target_weight"] is None
    assert adv["actual_weight"] == 0.0
    assert adv["drift_weight"] is None
    assert adv["suggested_trade_value"] is None
    assert adv["reconcile_required"] is True
    assert adv["next_signal_date"] == "2026-03-31"
    assert adv["days_to_next_signal"] == 16


def test_advisory_initial_entry_and_max_order_value_cap() -> None:
    records = [
        _make_record("start-1", "start", "2026-03-01T00:00:00+00:00", _base_run_result()),
        _make_record(
            "ev-sig",
            "event",
            "2026-03-02T00:00:00+00:00",
            _base_run_result(
                start_id="start-1",
                cash=100000.0,
                positions={},
                price=0.0,
                nav=100000.0,
                max_order_value=50000.0,
                reconciled=False,
                signal={"id": "sig-1", "period": "2026-02", "target": 0.8, "date": "2026-03-02"},
            ),
        ),
    ]
    adv = simulation.build_rebalance_advisory(records, as_of="2026-03-15")
    assert adv["action"] == "initial_entry"
    assert adv["action_label"] == "待首笔建仓"
    assert adv["target_weight"] == pytest.approx(0.8)
    assert adv["actual_weight"] == pytest.approx(0.0)
    assert adv["drift_weight"] == pytest.approx(-0.8)
    assert adv["uncapped_trade_value"] == pytest.approx(80000.0)
    assert adv["suggested_trade_value"] == pytest.approx(50000.0)
    assert adv["limit_exceeded"] is True
    assert adv["reconcile_required"] is True
    assert "单笔限额" in adv["summary_note"]


def test_advisory_buy_sell_and_hold_actions() -> None:
    # 1. Buy (underweight: 50% actual vs 80% target)
    buy_records = [
        _make_record("start-b", "start", "2026-03-01T00:00:00+00:00", _base_run_result()),
        _make_record(
            "ev-b",
            "event",
            "2026-03-05T00:00:00+00:00",
            _base_run_result(
                start_id="start-b",
                cash=50000.0,
                positions={"510880.SH": 10000},
                price=5.0,
                nav=100000.0,
                max_order_value=50000.0,
                reconciled=True,
                signal={"id": "sig-b", "period": "2026-02", "target_weight": 0.8},
            ),
        ),
    ]
    buy_adv = simulation.build_rebalance_advisory(buy_records, as_of="2026-03-15")
    assert buy_adv["action"] == "buy"
    assert buy_adv["action_label"] == "加仓"
    assert buy_adv["actual_weight"] == pytest.approx(0.5)
    assert buy_adv["drift_weight"] == pytest.approx(-0.3)
    assert buy_adv["suggested_trade_value"] == pytest.approx(30000.0)
    assert buy_adv["limit_exceeded"] is False
    assert buy_adv["reconcile_required"] is False

    # 2. Sell (overweight: 90% actual vs 60% target, capped by max_order_value=20000)
    sell_records = [
        _make_record("start-s", "start", "2026-03-01T00:00:00+00:00", _base_run_result()),
        _make_record(
            "ev-s",
            "event",
            "2026-03-05T00:00:00+00:00",
            _base_run_result(
                start_id="start-s",
                cash=10000.0,
                positions={"510880.SH": 18000},
                price=5.0,
                nav=100000.0,
                max_order_value=20000.0,
                pending=["ord-1"],
                reconciled=False,
                signal={"id": "sig-s", "period": "2026-02", "target": 0.6},
            ),
        ),
    ]
    sell_adv = simulation.build_rebalance_advisory(sell_records, as_of="2026-03-15")
    assert sell_adv["action"] == "sell"
    assert sell_adv["action_label"] == "减仓"
    assert sell_adv["actual_weight"] == pytest.approx(0.9)
    assert sell_adv["drift_weight"] == pytest.approx(0.3)
    assert sell_adv["uncapped_trade_value"] == pytest.approx(-30000.0)
    assert sell_adv["suggested_trade_value"] == pytest.approx(-20000.0)
    assert sell_adv["limit_exceeded"] is True
    assert sell_adv["pending_count"] == 1
    assert sell_adv["reconcile_required"] is True

    # 3. Hold (within 0.5% tolerance: 80.2% actual vs 80.0% target)
    hold_records = [
        _make_record("start-h", "start", "2026-03-01T00:00:00+00:00", _base_run_result()),
        _make_record(
            "ev-h",
            "event",
            "2026-03-05T00:00:00+00:00",
            _base_run_result(
                start_id="start-h",
                cash=19800.0,
                positions={"510880.SH": 16040},
                price=5.0,
                nav=100000.0,
                reconciled=True,
                signal={"id": "sig-h", "period": "2026-02", "target": 0.8},
            ),
        ),
    ]
    hold_adv = simulation.build_rebalance_advisory(hold_records, as_of="2026-03-15")
    assert hold_adv["action"] == "hold"
    assert hold_adv["action_label"] == "持仓不动"
    assert hold_adv["drift_weight"] == pytest.approx(0.002)
    assert hold_adv["suggested_trade_value"] == pytest.approx(0.0)
    assert hold_adv["limit_exceeded"] is False


def test_advisory_missing_price_keeps_actual_weight_none() -> None:
    records = [
        _make_record("start-np", "start", "2026-03-01T00:00:00+00:00", _base_run_result()),
        _make_record(
            "ev-np",
            "event",
            "2026-03-03T00:00:00+00:00",
            _base_run_result(
                start_id="start-np",
                cash=20000.0,
                positions={"510880.SH": 1000},
                price=0.0,
                nav=20000.0,
                signal={"id": "sig-np", "period": "2026-02", "target": 0.8},
            ),
        ),
    ]
    adv = simulation.build_rebalance_advisory(records, as_of="2026-03-15")
    assert adv["target_weight"] == pytest.approx(0.8)
    assert adv["actual_weight"] is None
    assert adv["drift_weight"] is None
    assert adv["suggested_trade_value"] is None
    assert adv["action"] == "hold"
    assert "缺少最新价格" in adv["summary_note"]


def test_advisory_paused_ended_and_expired_states() -> None:
    paused_records = [
        _make_record(
            "start-p",
            "start",
            "2026-03-01T00:00:00+00:00",
            _base_run_result(
                state="paused",
                cash=100000.0,
                positions={},
                nav=100000.0,
                max_order_value=50000.0,
                signal={"id": "sig-p", "period": "2026-02", "target": 0.8},
            ),
        ),
    ]
    paused_adv = simulation.build_rebalance_advisory(paused_records, as_of="2026-03-15")
    assert paused_adv["action"] == "paused_or_ended"
    assert paused_adv["action_label"] == "已暂停或结束"
    assert paused_adv["expired"] is False
    # Drift remains visible for diagnostics, but fail-closed suppresses trade value & limit alert
    assert paused_adv["drift_weight"] == pytest.approx(-0.8)
    assert paused_adv["suggested_trade_value"] is None
    assert paused_adv["limit_exceeded"] is False
    assert "单笔限额" not in paused_adv["summary_note"]

    ended_records = [
        _make_record(
            "start-e",
            "start",
            "2026-03-01T00:00:00+00:00",
            _base_run_result(
                state="ended",
                cash=100000.0,
                positions={},
                nav=100000.0,
                max_order_value=50000.0,
                signal={"id": "sig-e", "period": "2026-02", "target": 0.8},
            ),
        ),
    ]
    ended_adv = simulation.build_rebalance_advisory(ended_records, as_of="2026-03-15")
    assert ended_adv["action"] == "paused_or_ended"
    assert ended_adv["action_label"] == "已暂停或结束"
    assert ended_adv["drift_weight"] == pytest.approx(-0.8)
    assert ended_adv["suggested_trade_value"] is None
    assert ended_adv["limit_exceeded"] is False
    assert "单笔限额" not in ended_adv["summary_note"]

    expired_records = [
        _make_record(
            "start-x",
            "start",
            "2026-03-01T00:00:00+00:00",
            _base_run_result(
                state="running",
                cash=100000.0,
                positions={},
                nav=100000.0,
                max_order_value=50000.0,
                expires_at="2026-03-10T00:00:00+00:00",
                signal={"id": "sig-x", "period": "2026-02", "target": 0.8},
            ),
        ),
    ]
    expired_adv = simulation.build_rebalance_advisory(expired_records, as_of="2026-03-15")
    assert expired_adv["expired"] is True
    assert expired_adv["action"] == "paused_or_ended"
    assert expired_adv["action_label"] == "已暂停或结束"
    assert expired_adv["drift_weight"] == pytest.approx(-0.8)
    assert expired_adv["suggested_trade_value"] is None
    assert expired_adv["limit_exceeded"] is False
    assert "单笔限额" not in expired_adv["summary_note"]


def test_advisory_calendar_month_end_schedule_leap_year_rollover_and_stale() -> None:
    def _run_with_period(period: str, as_of: date | datetime | str) -> dict:
        recs = [
            _make_record(
                "start-cal",
                "start",
                "2024-01-01T00:00:00+00:00",
                _base_run_result(
                    signal={"id": "sig-cal", "period": period, "target": 0.8},
                ),
            )
        ]
        return simulation.build_rebalance_advisory(recs, as_of=as_of)

    # Current month covered -> next month end
    covered = _run_with_period("2026-03", "2026-03-15")
    assert covered["next_signal_date"] == "2026-04-30"
    assert covered["days_to_next_signal"] == 46
    assert covered["signal_stale"] is False

    # Exact month end day with prior-month signal -> 0 days remaining
    on_month_end = _run_with_period("2026-02", date(2026, 3, 31))
    assert on_month_end["next_signal_date"] == "2026-03-31"
    assert on_month_end["days_to_next_signal"] == 0
    assert on_month_end["signal_stale"] is False

    # Stale (>1 month behind as_of month)
    stale = _run_with_period("2026-01", datetime(2026, 3, 15, 12, 0, tzinfo=UTC))
    assert stale["signal_stale"] is True
    assert "滞后" in stale["summary_note"]

    # Leap year February
    leap = _run_with_period("2024-01", "2024-02-10")
    assert leap["next_signal_date"] == "2024-02-29"
    assert leap["days_to_next_signal"] == 19
    assert leap["signal_stale"] is False

    # December year rollover when current month already covered
    rollover = _run_with_period("2026-12", "2026-12-20")
    assert rollover["next_signal_date"] == "2027-01-31"
    assert rollover["days_to_next_signal"] == 42
    assert rollover["signal_stale"] is False


def test_advisory_start_id_selection_and_active_preference() -> None:
    records = [
        _make_record(
            "start-old",
            "start",
            "2026-01-01T00:00:00+00:00",
            _base_run_result(account="old-acct", state="ended"),
        ),
        _make_record(
            "start-new",
            "start",
            "2026-02-01T00:00:00+00:00",
            _base_run_result(
                account="active-acct",
                state="running",
                signal={"id": "sig-new", "period": "2026-02", "target": 0.75},
            ),
        ),
    ]
    default_adv = simulation.build_rebalance_advisory(records, as_of="2026-03-10")
    assert default_adv["start_id"] == "start-new"
    assert default_adv["account"] == "active-acct"
    assert default_adv["target_weight"] == pytest.approx(0.75)

    explicit_adv = simulation.build_rebalance_advisory(
        records, start_id="start-old", as_of="2026-03-10"
    )
    assert explicit_adv["start_id"] == "start-old"
    assert explicit_adv["account"] == "old-acct"
    assert explicit_adv["action"] == "paused_or_ended"

    missing_adv = simulation.build_rebalance_advisory(
        records, start_id="nonexistent", as_of="2026-03-10"
    )
    assert missing_adv["has_run"] is False
    assert missing_adv["start_id"] == "nonexistent"


def test_simulation_apply_attaches_advisory_without_breaking_verify_history() -> None:
    """Verify simulation.apply exposes rebalance_advisory while preserving verify_history."""
    points = []
    start_idx = 2021 * 12 + 1  # 2021-02 -> 60 months ending 2026-01
    for i in range(60):
        year, month_zero = divmod(start_idx + i, 12)
        month = month_zero + 1
        period = f"{year:04d}-{month:02d}"
        points.append(
            {
                "period": period,
                "status": "ready",
                "value": round(1.0 + i * 0.01, 4),
                "cutoff": f"{period}-28T23:59:59+00:00",
                "version": "v1",
            }
        )
    window = {
        "status": "complete",
        "gaps": [],
        "data_rule": {
            "fields": ["pb"],
            "months": 60,
            "end_month": "2026-01",
            "frequency": "monthly",
            "decision": "month_end_utc",
        },
        "target_market": "cn",
        "input_market": "cn",
        "extract_id": "ext-1",
        "end_month": "2026-01",
        "fields": [
            {
                "field": "pb",
                "expected": 60,
                "available": 60,
                "missing": 0,
                "points": points,
            }
        ],
    }
    reproduce_result = {
        "status": "complete",
        "gaps": [],
        "coverage_id": "cov-1",
        "variant": "original",
        "parameters": {"market": "cn", "window": 60, "threshold": 0.8, "reduction": 0.2},
    }
    reproduce_result["periods"] = reproduction.replay(reproduce_result, window)
    reproduce_row = {
        "id": "rep-1",
        "action": "reproduce",
        "mode": "sample",
        "created_at": "2026-02-01T00:00:00+00:00",
        "actor": "u1",
        "inputs": ["cov-1"],
        "result": reproduce_result,
    }
    coverage_row = {
        "id": "cov-1",
        "action": "check_data",
        "mode": "sample",
        "created_at": "2026-02-01T00:00:00+00:00",
        "actor": "u1",
        "inputs": [],
        "result": window,
    }
    backtest_row = {
        "id": "bt-1",
        "action": "backtest",
        "mode": "sample",
        "created_at": "2026-02-01T00:01:00+00:00",
        "actor": "u1",
        "inputs": ["rep-1"],
        "result": {
            "status": "complete",
            "gaps": [],
            "version": "rep-1",
            "account": {"id": "paper-1", "cash": 10000.0},
            "vehicle": {
                "symbol": "510880.SH",
                "kind": "etf",
                "listed_at": "2010-01-01",
                "eligible": True,
                "lot": 100,
                "currency": "CNY",
            },
        },
    }
    records = [coverage_row, reproduce_row, backtest_row]

    def run_step(rec_id: str, action: str, payload: dict, now_iso: str) -> dict:
        ctx = {
            "actor": "u1",
            "owner": "u1",
            "mode": "sample",
            "now": now_iso,
            "records": records,
        }
        res = simulation.apply(action, payload, ctx)
        row = {
            "id": rec_id,
            "action": action,
            "mode": "sample",
            "created_at": now_iso,
            "actor": "u1",
            "inputs": [],
            "result": res,
        }
        records.append(row)
        return row

    run_step(
        "frz-1",
        "freeze",
        {
            "backtest_id": "bt-1",
            "account": "paper-1",
            "version": "rep-1",
            "duration": 1,
            "required_events": ["signal"],
            "limits": {"max_order_value": 5000.0},
        },
        "2026-02-01T01:00:00+00:00",
    )
    run_step(
        "apr-1",
        "approve",
        {
            "freeze_id": "frz-1",
            "decision": "approve",
            "expires_at": "2026-12-31T00:00:00+00:00",
        },
        "2026-02-01T02:00:00+00:00",
    )
    started = run_step("start-1", "start", {"approval_id": "apr-1"}, "2026-02-01T03:00:00+00:00")
    assert started["result"]["rebalance_advisory"]["action"] == "await_signal"
    assert started["result"]["rebalance_advisory"]["actual_weight"] == 0.0

    sig_row = run_step(
        "ev-sig",
        "event",
        {
            "start_id": "start-1",
            "event_id": "e1",
            "event": {"kind": "signal", "date": "2026-02-01"},
        },
        "2026-02-01T04:00:00+00:00",
    )
    sig_adv = sig_row["result"]["rebalance_advisory"]
    assert sig_adv["action"] == "initial_entry"
    assert sig_adv["target_weight"] == pytest.approx(0.8)
    assert sig_adv["limit_exceeded"] is True
    assert sig_adv["suggested_trade_value"] == pytest.approx(5000.0)

    statement = {"cash": 10000.0, "positions": {}, "fees": 0, "settlement": 0, "pending": []}
    run_step(
        "rec-1",
        "reconcile",
        {"start_id": "start-1", "statement": statement},
        "2026-02-01T05:00:00+00:00",
    )
    run_step(
        "rec-2",
        "reconcile",
        {"start_id": "start-1", "statement": statement},
        "2026-02-02T05:00:00+00:00",
    )
    end_row = run_step(
        "ev-end",
        "event",
        {"start_id": "start-1", "event_id": "e2", "event": {"kind": "end", "date": "2026-02-02"}},
        "2026-02-02T06:00:00+00:00",
    )
    assert end_row["result"]["sample_complete"] is True
    assert end_row["result"]["rebalance_advisory"]["action"] == "paused_or_ended"

    history = [r for r in records if r["action"] in ("event", "reconcile")]
    assert simulation.verify_history(
        started,
        history,
        {"actor": "u1", "owner": "u1", "mode": "sample", "records": records},
    )
