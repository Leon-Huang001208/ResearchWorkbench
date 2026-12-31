"""Unit and persistence tests for the RSI qualitative & fundamental forecast ledger."""

from __future__ import annotations

import math
import sqlite3
import threading
from pathlib import Path

import pytest

from app.research_web.research_rsi import forecast_ledger


class _StubStore:
    def __init__(self, root: Path):
        self.root = root
        self.write_lock = threading.RLock()


def test_create_forecast_persists_wal_sqlite_and_qualitative_assumptions(tmp_path: Path) -> None:
    store = _StubStore(tmp_path)
    created = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="draft-001",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="revenue",
        unit="亿元",
        horizon_date="2026-10-31",
        base_value=1850.0,
        bull_value=1950.0,
        bear_value=1760.0,
        baseline_value=1700.0,
        thesis="直营渠道占比提升带动均价稳健上行",
        assumptions={
            "order_acceptance_delay_days": 30,
            "working_capital_note": "合同负债保持高位，现金流先于营收确认",
            "supply_chain_note": "基酒产能按期释放",
            "catalyst": "三季报直营口径超预期",
            "invalidation_condition": "批价连续两个月跌破关键支撑位",
        },
        evidence_refs=["2026Q2财报#P18", "渠道草根纪要-0812", "2026Q2财报#P18"],
        confidence="high",
    )

    db_path = tmp_path / "rsi_forecast_ledger.sqlite3"
    assert db_path.exists()

    with sqlite3.connect(str(db_path)) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"

    assert created["id"].startswith("fc_")
    assert created["owner"] == "alice"
    assert created["draft_id"] == "draft-001"
    assert created["symbol"] == "600519.SH"
    assert created["status"] == "open"
    assert created["settlement"] is None
    assert created["base_value"] == 1850.0
    assert created["bull_value"] == 1950.0
    assert created["bear_value"] == 1760.0
    assert created["baseline_value"] == 1700.0
    assert created["assumptions"]["order_acceptance_delay_days"] == 30
    assert "合同负债" in created["assumptions"]["working_capital_note"]
    assert created["evidence_refs"] == ["2026Q2财报#P18", "渠道草根纪要-0812"]
    assert created["confidence"] == "high"
    assert created["created_at"].endswith("+00:00")

    # Fresh store instance pointing at same root reads persisted record
    reloaded = forecast_ledger.get_forecast(
        _StubStore(tmp_path), owner="alice", forecast_id=created["id"]
    )
    assert reloaded["id"] == created["id"]
    assert reloaded["assumptions"] == created["assumptions"]


@pytest.mark.parametrize("metric", forecast_ledger.SUPPORTED_METRICS)
def test_all_supported_metrics_accepted(tmp_path: Path, metric: str) -> None:
    store = _StubStore(tmp_path)
    row = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id=None,
        symbol="300750.SZ",
        entity_name="宁德时代",
        metric=metric,
        unit="亿元",
        horizon_date="2026-12-31",
        base_value=100.0,
    )
    assert row["metric"] == metric


def test_create_forecast_validation_rejects_bad_inputs(tmp_path: Path) -> None:
    store = _StubStore(tmp_path)

    base_kwargs = {
        "owner": "alice",
        "draft_id": "d1",
        "symbol": "000858.SZ",
        "entity_name": "五粮液",
        "metric": "net_profit",
        "unit": "亿元",
        "horizon_date": "2026-08-31",
        "base_value": 320.0,
    }

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(store, **{**base_kwargs, "symbol": "   "})

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(store, **{**base_kwargs, "owner": ""})

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(store, **{**base_kwargs, "metric": "unsupported_metric"})

    for bad_date in ("2026-02-30", "2026/08/31", "2026-8-1", "", "not-a-date"):
        with pytest.raises(ValueError):
            forecast_ledger.create_forecast(store, **{**base_kwargs, "horizon_date": bad_date})

    for bad_num in (math.nan, math.inf, -math.inf, True):
        with pytest.raises(ValueError):
            forecast_ledger.create_forecast(store, **{**base_kwargs, "base_value": bad_num})

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(store, **{**base_kwargs, "bull_value": math.nan})

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(
            store, **{**base_kwargs, "bear_value": 400.0, "bull_value": 350.0}
        )

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(store, **{**base_kwargs, "confidence": "ultra"})

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(
            store,
            **{**base_kwargs, "assumptions": {"order_acceptance_delay_days": -5}},
        )

    with pytest.raises(ValueError):
        forecast_ledger.create_forecast(
            store,
            **{**base_kwargs, "assumptions": {"bad_float": math.inf}},
        )


def test_settle_forecast_append_only_immutability_and_metrics(tmp_path: Path) -> None:
    store = _StubStore(tmp_path)
    created = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="draft-002",
        symbol="601012.SH",
        entity_name="隆基绿能",
        metric="gross_margin",
        unit="%",
        horizon_date="2026-04-30",
        base_value=20.0,
        bull_value=24.0,
        bear_value=16.0,
        baseline_value=15.0,
        thesis="组件出货结构改善带动毛利率回升",
        assumptions={"order_acceptance_delay_days": 45, "working_capital_note": "应收账款平稳"},
    )

    settled = forecast_ledger.settle_forecast(
        store,
        owner="alice",
        forecast_id=created["id"],
        actual_value=22.0,
        observed_at="2026-04-29",
        attribution="thesis_confirmed",
        settlement_note="一季报毛利率 22%，落于乐观与基准之间",
    )

    assert settled["status"] == "settled"
    assert settled["base_value"] == 20.0
    assert settled["bull_value"] == 24.0
    assert settled["bear_value"] == 16.0
    assert settled["assumptions"] == created["assumptions"]

    st = settled["settlement"]
    assert st is not None
    assert st["actual_value"] == 22.0
    assert st["observed_at"] == "2026-04-29"
    assert st["attribution"] == "thesis_confirmed"
    assert st["abs_error"] == pytest.approx(2.0)
    assert st["pct_error"] == pytest.approx(0.1)
    assert st["in_scenario_band"] is True
    assert st["direction_hit"] is True

    # Double settlement must fail
    with pytest.raises(ValueError, match="forecast_already_settled"):
        forecast_ledger.settle_forecast(
            store,
            owner="alice",
            forecast_id=created["id"],
            actual_value=21.0,
            observed_at="2026-05-01",
            attribution="data_revision",
        )

    # Direct DB check: forecasts row is untouched and UPDATE/DELETE triggers protect immutability
    db_path = tmp_path / "rsi_forecast_ledger.sqlite3"
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(
            "SELECT base_value, bull_value, bear_value, assumptions_json FROM forecasts WHERE id = ?",
            (created["id"],),
        ).fetchone()
        assert row[0] == 20.0
        assert row[1] == 24.0
        assert row[2] == 16.0
        assert "order_acceptance_delay_days" in row[3]

        with pytest.raises(sqlite3.IntegrityError, match="forecasts_table_is_append_only"):
            conn.execute(
                "UPDATE forecasts SET base_value = 999.0 WHERE id = ?",
                (created["id"],),
            )


def test_tenant_isolation_fail_closed(tmp_path: Path) -> None:
    store = _StubStore(tmp_path)
    alice_fc = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="draft-shared-name",
        symbol="600036.SH",
        entity_name="招商银行",
        metric="dividend_yield",
        unit="%",
        horizon_date="2026-07-01",
        base_value=5.2,
    )

    # Bob cannot see, get, or settle Alice's forecast
    bob_list = forecast_ledger.list_forecasts(store, owner="bob", draft_id="draft-shared-name")
    assert bob_list["items"] == []
    assert bob_list["summary"]["total"] == 0
    assert bob_list["summary"]["direction_hit_rate"] is None
    assert bob_list["summary"]["mean_abs_pct_error"] is None
    assert bob_list["summary"]["band_hit_rate"] is None

    with pytest.raises(KeyError, match="forecast_not_found"):
        forecast_ledger.get_forecast(store, owner="bob", forecast_id=alice_fc["id"])

    with pytest.raises(KeyError, match="forecast_not_found"):
        forecast_ledger.settle_forecast(
            store,
            owner="bob",
            forecast_id=alice_fc["id"],
            actual_value=5.5,
            observed_at="2026-07-02",
            attribution="thesis_confirmed",
        )


def test_honest_metrics_edge_cases_zero_base_and_missing_bands(tmp_path: Path) -> None:
    store = _StubStore(tmp_path)

    # Base value = 0 -> pct_error must be None (no division by zero), no bear/bull -> band None, no baseline -> direction None
    fc_zero = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="d-edge",
        symbol="002415.SZ",
        entity_name="海康威视",
        metric="operating_cashflow",
        unit="亿元",
        horizon_date="2026-05-01",
        base_value=0.0,
    )
    res_zero = forecast_ledger.settle_forecast(
        store,
        owner="alice",
        forecast_id=fc_zero["id"],
        actual_value=5.0,
        observed_at="2026-05-02",
        attribution="assumption_miss",
    )
    assert res_zero["settlement"]["abs_error"] == pytest.approx(5.0)
    assert res_zero["settlement"]["pct_error"] is None
    assert res_zero["settlement"]["in_scenario_band"] is None
    assert res_zero["settlement"]["direction_hit"] is None

    # Direction miss + outside band
    fc_miss = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="d-edge",
        symbol="002415.SZ",
        entity_name="海康威视",
        metric="order_backlog",
        unit="亿元",
        horizon_date="2026-05-01",
        base_value=120.0,
        bull_value=130.0,
        bear_value=110.0,
        baseline_value=100.0,
    )
    res_miss = forecast_ledger.settle_forecast(
        store,
        owner="alice",
        forecast_id=fc_miss["id"],
        actual_value=90.0,
        observed_at="2026-05-02",
        attribution="timing_delay",
    )
    assert res_miss["settlement"]["abs_error"] == pytest.approx(-30.0)
    assert res_miss["settlement"]["pct_error"] == pytest.approx(-0.25)
    assert res_miss["settlement"]["in_scenario_band"] is False
    assert res_miss["settlement"]["direction_hit"] is False

    # Invalid attribution & NaN actual value rejected
    fc_open = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="d-edge",
        symbol="002415.SZ",
        entity_name="海康威视",
        metric="target_price",
        unit="元",
        horizon_date="2026-05-01",
        base_value=40.0,
    )
    with pytest.raises(ValueError):
        forecast_ledger.settle_forecast(
            store,
            owner="alice",
            forecast_id=fc_open["id"],
            actual_value=42.0,
            observed_at="2026-05-02",
            attribution="not_a_real_attribution",
        )
    with pytest.raises(ValueError):
        forecast_ledger.settle_forecast(
            store,
            owner="alice",
            forecast_id=fc_open["id"],
            actual_value=math.nan,
            observed_at="2026-05-02",
            attribution="macro_shock",
        )


def test_list_forecasts_summary_overdue_and_filters(tmp_path: Path) -> None:
    store = _StubStore(tmp_path)

    # Empty state returns honest None rates
    empty = forecast_ledger.list_forecasts(store, owner="alice", as_of="2026-06-01")
    assert empty["items"] == []
    assert empty["summary"] == {
        "total": 0,
        "open_count": 0,
        "settled_count": 0,
        "overdue_count": 0,
        "direction_hit_rate": None,
        "mean_abs_pct_error": None,
        "band_hit_rate": None,
        "attribution_counts": {},
    }

    # 1) Open & overdue (horizon < 2026-06-01)
    forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="d1",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="revenue",
        unit="亿元",
        horizon_date="2026-05-15",
        base_value=500.0,
    )
    # 2) Open & not overdue (horizon >= 2026-06-01)
    forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="d1",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="net_profit",
        unit="亿元",
        horizon_date="2026-08-31",
        base_value=250.0,
    )
    # 3) Settled: direction hit, in band, pct_error = +10%
    fc3 = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="d1",
        symbol="300750.SZ",
        entity_name="宁德时代",
        metric="revenue",
        unit="亿元",
        horizon_date="2026-04-30",
        base_value=100.0,
        bull_value=115.0,
        bear_value=90.0,
        baseline_value=80.0,
    )
    forecast_ledger.settle_forecast(
        store,
        owner="alice",
        forecast_id=fc3["id"],
        actual_value=110.0,
        observed_at="2026-04-28",
        attribution="thesis_confirmed",
    )
    # 4) Settled: direction miss, out of band, pct_error = -30%
    fc4 = forecast_ledger.create_forecast(
        store,
        owner="alice",
        draft_id="d1",
        symbol="300750.SZ",
        entity_name="宁德时代",
        metric="net_profit",
        unit="亿元",
        horizon_date="2026-04-30",
        base_value=100.0,
        bull_value=110.0,
        bear_value=90.0,
        baseline_value=80.0,
    )
    forecast_ledger.settle_forecast(
        store,
        owner="alice",
        forecast_id=fc4["id"],
        actual_value=70.0,
        observed_at="2026-04-29",
        attribution="execution_slippage",
    )

    all_res = forecast_ledger.list_forecasts(
        store, owner="alice", draft_id="d1", as_of="2026-06-01"
    )
    assert len(all_res["items"]) == 4
    summary = all_res["summary"]
    assert summary["total"] == 4
    assert summary["open_count"] == 2
    assert summary["settled_count"] == 2
    assert summary["overdue_count"] == 1
    assert summary["direction_hit_rate"] == pytest.approx(0.5)
    assert summary["mean_abs_pct_error"] == pytest.approx(0.2)
    assert summary["band_hit_rate"] == pytest.approx(0.5)
    assert summary["attribution_counts"] == {
        "execution_slippage": 1,
        "thesis_confirmed": 1,
    }

    # Filter by status preserves full-scope summary while filtering items
    open_only = forecast_ledger.list_forecasts(
        store, owner="alice", draft_id="d1", status="open", as_of="2026-06-01"
    )
    assert len(open_only["items"]) == 2
    assert all(item["status"] == "open" for item in open_only["items"])
    assert open_only["summary"]["settled_count"] == 2

    settled_only = forecast_ledger.list_forecasts(
        store, owner="alice", draft_id="d1", status="settled", as_of="2026-06-01"
    )
    assert len(settled_only["items"]) == 2
    assert all(item["status"] == "settled" for item in settled_only["items"])

    # Filter by symbol & limit
    catl_only = forecast_ledger.list_forecasts(
        store, owner="alice", symbol="300750.SZ", limit=1, as_of="2026-06-01"
    )
    assert len(catl_only["items"]) == 1
    assert catl_only["items"][0]["symbol"] == "300750.SZ"
    assert catl_only["summary"]["total"] == 2
