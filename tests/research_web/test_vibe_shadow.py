"""Comprehensive unit and HTTP integration tests for Vibe-Trading Shadow Account
and 30/90-Day Cash Calendar (Track V6).

Covers:
- Persistent SQLite WAL DB (`rsi_shadow_accounts.sqlite3`) & `live_execution_enabled = 0` CHECK invariant.
- Broker CSV importer: UTF-8, UTF-8-SIG, GBK, GB18030 decoding; Chinese & English headers;
  SHA-256 deterministic deduplication; malformed/negative row rejection with exact line numbers.
- First observable divergence pinpointing across all 5 types:
  `timing_delay`, `price_slippage`, `size_mismatch`, `missed_signal`, `extra_manual_trade`.
- Missing-price `insufficient_evidence` guard (NEVER fabricates prices).
- All 5 single-variable counterfactual replays:
  `drop_top_holding`, `cap_single_weight`, `tighten_stop_loss`, `zero_timing_delay`, `halve_slippage`,
  plus strict single-variable guardrail enforcement.
- 30-day & 90-day Cash Calendar (available, frozen, T+1/T+2 pending settlement, dividends,
  planned withdrawals & shortfall detection).
- FastAPI router: fail-closed 403 auth, `Cache-Control: private, no-store`, multi-tenant isolation,
  and `mode="reference_demo"` vs persisted account replay.
"""

from __future__ import annotations

import base64
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_shadow import (
    ALLOWED_RULE_KINDS,
    DB_FILENAME,
    LIVE_EXECUTION_ENABLED,
    ShadowAccountError,
    build_cash_calendar,
    compare_and_replay_shadow,
    import_broker_csv,
    list_shadow_accounts,
    list_shadow_fills,
    router,
)
from app.research_web.store import Store, StoreError

BASE = "/api/research/rsi-shadow"


def _build_client(
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(store=store)
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return TestClient(app)


# ── 1. CSV Importer: Encoding, Header Mapping, Validation, Dedup & DB Invariants ──


def test_csv_import_utf8_gbk_dedup_and_malformed_rows(tmp_path: Path) -> None:
    store = SimpleNamespace(root=tmp_path)
    assert LIVE_EXECUTION_ENABLED is False

    # UTF-8 Chinese headers with malformed & negative rows + intra-file duplicate
    utf8_csv = (
        "成交日期,证券代码,证券名称,买卖方向,成交数量,成交均价,手续费,印花税\n"
        '2026-01-05,="600519.SH",贵州茅台,买入,100,1500.00,45.0,0\n'
        "2026/01/06,300750.SZ,宁德时代,买,200,210.50,12.6,0\n"
        "2026-01-05,600519.SH,贵州茅台,买入,100,1500.00,45.0,0\n"
        "2026-01-07,600519.SH,贵州茅台,卖出,-50,1520.00,10.0,15.0\n"
        "2026-01-07,600519.SH,贵州茅台,卖出,50,0,10.0,15.0\n"
        "not-a-date,600519.SH,贵州茅台,卖出,50,1520.00,10.0,15.0\n"
        "2026-01-08,600519.SH,贵州茅台,卖出,50,1520.00,-1.0,15.0\n"
        "2026-01-08,600519.SH,贵州茅台,质押,50,1520.00,1.0,0"
    )

    res1 = import_broker_csv(
        store,
        owner="alice",
        account_name="华泰主账户",
        csv_content=utf8_csv.encode("utf-8-sig"),
    )
    assert res1["encoding_detected"] == "utf-8-sig"
    assert res1["live_execution_enabled"] is False
    assert res1["total_rows"] == 8
    assert res1["inserted_count"] == 2
    assert res1["duplicate_skipped_count"] == 1
    assert res1["rejected_count"] == 5
    rejected_by_line = {r["line"]: r["reason"] for r in res1["rejected_rows"]}
    assert rejected_by_line == {
        5: "invalid_qty",
        6: "invalid_price",
        7: "invalid_trade_date",
        8: "invalid_fee",
        9: "invalid_side",
    }

    # Verify DB exists, WAL mode is enabled, and live_execution_enabled=0 CHECK constraint holds
    db_file = tmp_path / DB_FILENAME
    assert db_file.is_file()
    with sqlite3.connect(str(db_file)) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("""
                INSERT INTO shadow_accounts
                    (account_id, owner, account_name, live_execution_enabled, created_at, updated_at)
                VALUES ('bad_live', 'alice', '非法实盘', 1, '2026-01-01', '2026-01-01')
                """)

    # Re-import same fills encoded in GBK + one new sell fill
    gbk_csv = (
        "日期,代码,名称,操作,数量,成交价,佣金,印花税\n"
        "20260105,600519.SH,贵州茅台,B,100,1500,45,0\n"
        "20260109,300750.SZ,宁德时代,卖出,100,220.00,10.0,22.0"
    ).encode("gbk")

    res2 = import_broker_csv(
        store,
        owner="alice",
        account_name="华泰主账户",
        csv_content=gbk_csv,
    )
    assert res2["encoding_detected"] == "gbk"
    assert res2["account_id"] == res1["account_id"]
    assert res2["inserted_count"] == 1
    assert res2["duplicate_skipped_count"] == 1
    assert res2["fills_count_in_account"] == 3

    # English header CSV into separate account
    en_csv = (
        "trade_date,symbol,name,side,qty,price,fee,tax\n"
        "2026-01-05,510300.SH,HS300 ETF,BUY,10000,3.90,5.0,0\n"
        "2026-01-08,510300.SH,HS300 ETF,SELL,5000,4.05,5.0,0"
    )
    res_en = import_broker_csv(store, owner="alice", account_name="EN Broker", csv_content=en_csv)
    assert res_en["inserted_count"] == 2
    assert len(list_shadow_accounts(store, owner="alice")) == 2
    assert len(list_shadow_accounts(store, owner="bob")) == 0

    # Strict tenant isolation: bob cannot read alice's fills
    with pytest.raises(ShadowAccountError) as exc_info:
        list_shadow_fills(store, owner="bob", account_id=res1["account_id"])
    assert exc_info.value.status == 404


# ── 2. First Observable Divergence Detection Across All 5 Types ──────────────


@pytest.mark.parametrize(
    ("expected_type", "sim_signals", "actual_csv_rows", "expected_date"),
    [
        (
            "timing_delay",
            [
                {
                    "date": "2026-01-05",
                    "symbol": "600519.SH",
                    "side": "buy",
                    "qty": 100,
                    "price": 1500.0,
                }
            ],
            ["2026-01-07,600519.SH,茅台,买入,100,1540.0,0,0"],
            "2026-01-05",
        ),
        (
            "price_slippage",
            [
                {
                    "date": "2026-01-05",
                    "symbol": "600519.SH",
                    "side": "buy",
                    "qty": 100,
                    "price": 1500.0,
                }
            ],
            ["2026-01-05,600519.SH,茅台,买入,100,1515.0,0,0"],
            "2026-01-05",
        ),
        (
            "size_mismatch",
            [
                {
                    "date": "2026-01-05",
                    "symbol": "600519.SH",
                    "side": "buy",
                    "qty": 100,
                    "price": 1500.0,
                }
            ],
            ["2026-01-05,600519.SH,茅台,买入,200,1500.0,0,0"],
            "2026-01-05",
        ),
        (
            "missed_signal",
            [
                {
                    "date": "2026-01-05",
                    "symbol": "600519.SH",
                    "side": "buy",
                    "qty": 100,
                    "price": 1500.0,
                }
            ],
            ["2026-01-08,300750.SZ,宁德,买入,100,200.0,0,0"],
            "2026-01-05",
        ),
        (
            "extra_manual_trade",
            [
                {
                    "date": "2026-01-08",
                    "symbol": "600519.SH",
                    "side": "buy",
                    "qty": 100,
                    "price": 1550.0,
                }
            ],
            [
                "2026-01-05,300750.SZ,宁德,买入,300,200.0,0,0",
                "2026-01-08,600519.SH,茅台,买入,100,1550.0,0,0",
            ],
            "2026-01-05",
        ),
    ],
)
def test_first_divergence_detection_all_five_types(
    tmp_path: Path,
    expected_type: str,
    sim_signals: list[dict],
    actual_csv_rows: list[str],
    expected_date: str,
) -> None:
    store = SimpleNamespace(root=tmp_path)
    csv_text = "\n".join(
        ["成交日期,证券代码,证券名称,买卖方向,成交数量,成交均价,手续费,印花税", *actual_csv_rows]
    )
    imp = import_broker_csv(
        store, owner="alice", account_name=f"acct_{expected_type}", csv_content=csv_text
    )

    price_path = {
        "2026-01-05": {"600519.SH": 1500.0, "300750.SZ": 200.0},
        "2026-01-07": {"600519.SH": 1540.0, "300750.SZ": 205.0},
        "2026-01-08": {"600519.SH": 1550.0, "300750.SZ": 210.0},
        "2026-01-09": {"600519.SH": 1580.0, "300750.SZ": 215.0},
    }

    res = compare_and_replay_shadow(
        store,
        owner="alice",
        account_id=imp["account_id"],
        simulation_signals=sim_signals,
        price_path=price_path,
        initial_cash=1_000_000.0,
    )
    first = res["first_divergence"]
    assert first is not None
    assert first["divergence_type"] == expected_type
    assert first["date"] == expected_date
    if expected_type == "timing_delay":
        assert first["timing_delay_days"] == 2
        assert first["price_slippage_bps"] > 0
    if expected_type == "price_slippage":
        assert first["timing_delay_days"] == 0
        assert pytest.approx(first["price_slippage_bps"], abs=0.1) == 100.0


# ── 3. All 5 Single-Variable Counterfactual Replays & Missing-Price Guard ────


def test_all_five_single_variable_counterfactual_replays(tmp_path: Path) -> None:
    store = SimpleNamespace(root=tmp_path)
    # Actual fills:
    # - 300750.SZ is the top holding (400,000 notional) and plunges from 200 -> 160 (-20%)
    # - 600519.SH was bought 2 days late at 1540 instead of 1500
    # - 510300.SH had +100bps price slippage (3.94 vs 3.90)
    csv_text = (
        "成交日期,证券代码,证券名称,买卖方向,成交数量,成交均价,手续费,印花税\n"
        "2026-01-05,510300.SH,沪深300ETF,买入,40000,3.94,0,0\n"
        "2026-01-05,300750.SZ,宁德时代,买入,2000,200.0,0,0\n"
        "2026-01-07,600519.SH,贵州茅台,买入,100,1540.0,0,0"
    )
    imp = import_broker_csv(store, owner="alice", account_name="反事实账户", csv_content=csv_text)

    sim_signals = [
        {"date": "2026-01-05", "symbol": "510300.SH", "side": "buy", "qty": 40000, "price": 3.90},
        {"date": "2026-01-05", "symbol": "300750.SZ", "side": "buy", "qty": 800, "price": 200.0},
        {"date": "2026-01-05", "symbol": "600519.SH", "side": "buy", "qty": 100, "price": 1500.0},
    ]
    price_path = {
        "2026-01-05": {"510300.SH": 3.90, "300750.SZ": 200.0, "600519.SH": 1500.0},
        "2026-01-06": {"510300.SH": 3.95, "300750.SZ": 182.0, "600519.SH": 1520.0},
        "2026-01-07": {"510300.SH": 4.00, "300750.SZ": 170.0, "600519.SH": 1540.0},
        "2026-01-08": {"510300.SH": 4.05, "300750.SZ": 160.0, "600519.SH": 1580.0},
    }

    assert ALLOWED_RULE_KINDS == {
        "drop_top_holding",
        "cap_single_weight",
        "tighten_stop_loss",
        "zero_timing_delay",
        "halve_slippage",
    }

    # 1) drop_top_holding removes 300750.SZ -> huge return improvement
    r1 = compare_and_replay_shadow(
        store,
        owner="alice",
        account_id=imp["account_id"],
        simulation_signals=sim_signals,
        price_path=price_path,
        initial_cash=1_000_000.0,
        rule_override={"kind": "drop_top_holding"},
    )
    assert r1["single_variable_changed"]["kind"] == "drop_top_holding"
    assert r1["single_variable_changed"]["applied"]["dropped_symbol"] == "300750.SZ"
    assert r1["delta_return_pct"] > 5.0
    assert r1["counterfactual"]["final_nav"] > r1["actual"]["final_nav"]

    # 2) cap_single_weight (15% cap cuts 300750.SZ from 400k -> 150k -> much less loss)
    r2 = compare_and_replay_shadow(
        store,
        owner="alice",
        account_id=imp["account_id"],
        simulation_signals=sim_signals,
        price_path=price_path,
        initial_cash=1_000_000.0,
        rule_override={"kind": "cap_single_weight", "max_weight": 0.15},
    )
    assert r2["single_variable_changed"]["applied"]["capped_buys"] >= 1
    assert r2["delta_return_pct"] > 3.0

    # 3) tighten_stop_loss (8% stops 300750.SZ on 2026-01-06 at 182 (-9%) instead of riding to 160)
    r3 = compare_and_replay_shadow(
        store,
        owner="alice",
        account_id=imp["account_id"],
        simulation_signals=sim_signals,
        price_path=price_path,
        initial_cash=1_000_000.0,
        rule_override={"kind": "tighten_stop_loss", "stop_loss_pct": 0.08},
    )
    triggers = r3["single_variable_changed"]["applied"]["stop_triggers"]
    assert len(triggers) == 1
    assert triggers[0]["symbol"] == "300750.SZ"
    assert triggers[0]["date"] == "2026-01-06"
    assert r3["delta_return_pct"] > 4.0

    # 4) zero_timing_delay shifts 600519.SH buy from 2026-01-07 @ 1540 -> 2026-01-05 @ 1500 (+4000)
    r4 = compare_and_replay_shadow(
        store,
        owner="alice",
        account_id=imp["account_id"],
        simulation_signals=sim_signals,
        price_path=price_path,
        initial_cash=1_000_000.0,
        rule_override={"kind": "zero_timing_delay"},
    )
    assert r4["single_variable_changed"]["applied"]["adjusted_fills"] == 1
    assert (
        pytest.approx(r4["counterfactual"]["final_nav"] - r4["actual"]["final_nav"], abs=1e-2)
        == 4000.0
    )

    # 5) halve_slippage reduces 510300.SH (+0.04 -> +0.02 * 40000 = +800) & 600519.SH (+40 -> +20 * 100 = +2000)
    r5 = compare_and_replay_shadow(
        store,
        owner="alice",
        account_id=imp["account_id"],
        simulation_signals=sim_signals,
        price_path=price_path,
        initial_cash=1_000_000.0,
        rule_override={"kind": "halve_slippage", "factor": 0.5},
    )
    assert r5["single_variable_changed"]["applied"]["adjusted_fills"] == 2
    assert (
        pytest.approx(r5["counterfactual"]["final_nav"] - r5["actual"]["final_nav"], abs=1e-2)
        == 2800.0
    )

    # Guardrail: reject multi-rule override
    with pytest.raises(ShadowAccountError) as bad_multi:
        compare_and_replay_shadow(
            store,
            owner="alice",
            account_id=imp["account_id"],
            simulation_signals=sim_signals,
            price_path=price_path,
            rule_override={"kind": "drop_top_holding", "rules": [{"kind": "halve_slippage"}]},
        )
    assert bad_multi.value.code == "single_variable_violation"


def test_missing_price_marks_insufficient_evidence_never_fabricates(tmp_path: Path) -> None:
    store = SimpleNamespace(root=tmp_path)
    csv_text = "trade_date,symbol,side,qty,price\n2026-01-05,600519.SH,buy,100,1500.0\n"
    imp = import_broker_csv(store, owner="alice", account_name="缺价测试", csv_content=csv_text)

    # 2026-01-06 is intentionally missing 600519.SH price
    price_path = {
        "2026-01-05": {"600519.SH": 1500.0},
        "2026-01-06": {},
        "2026-01-07": {"600519.SH": 1560.0},
    }
    res = compare_and_replay_shadow(
        store,
        owner="alice",
        account_id=imp["account_id"],
        simulation_signals=[
            {
                "date": "2026-01-05",
                "symbol": "600519.SH",
                "side": "buy",
                "qty": 100,
                "price": 1500.0,
            }
        ],
        price_path=price_path,
        initial_cash=1_000_000.0,
    )
    assert res["insufficient_evidence_dates"] == ["2026-01-06"]
    day_06 = next(pt for pt in res["actual"]["nav_series"] if pt["date"] == "2026-01-06")
    assert day_06["status"] == "insufficient_evidence"
    assert day_06["nav"] is None
    assert day_06["missing_symbols"] == ["600519.SH"]


# ── 4. 30 / 90-Day Cash Calendar ─────────────────────────────────────────────


def test_cash_calendar_30_and_90_day_shortfall_and_settlements() -> None:
    # 30-day calendar where withdrawal on 2026-01-07 exceeds available + T+1 settlement before T+2 arrives
    cal30 = build_cash_calendar(
        start_date="2026-01-05",
        horizon_days=30,
        available_cash=50_000.0,
        frozen_cash=10_000.0,
        pending_settlements=[
            {"trade_date": "2026-01-05", "t_plus": 1, "amount": 20_000.0, "symbol": "510300.SH"},
            {
                "date": "2026-01-09",
                "amount": 40_000.0,
                "symbol": "600519.SH",
                "settlement_type": "T+2",
            },
        ],
        expected_dividends=[
            {"date": "2026-01-12", "amount": 5_000.0, "symbol": "600519.SH"},
        ],
        planned_withdrawals=[
            {"date": "2026-01-07", "amount": 90_000.0, "label": "阶段性出金"},
        ],
    )
    assert len(cal30["timeline"]) == 30
    assert cal30["live_execution_enabled"] is False
    assert cal30["summary"]["withdrawal_covered"] is False
    # 2026-01-05: 50k; 2026-01-06 (+20k T+1): 70k; 2026-01-07 (-90k): -20k (shortfall!)
    # 2026-01-08: -20k (still shortfall); 2026-01-09 (+40k): +20k (recovered)
    assert cal30["summary"]["shortfall_dates"] == ["2026-01-07", "2026-01-08"]
    assert pytest.approx(cal30["summary"]["min_available_cash"], abs=1e-2) == -20_000.0
    assert pytest.approx(cal30["summary"]["total_pending_settlement"], abs=1e-2) == 60_000.0
    assert pytest.approx(cal30["summary"]["total_expected_dividends"], abs=1e-2) == 5_000.0
    assert pytest.approx(cal30["summary"]["total_planned_withdrawals"], abs=1e-2) == 90_000.0

    # 90-day calendar fully covered
    cal90 = build_cash_calendar(
        start_date="2026-01-05",
        horizon_days=90,
        available_cash=200_000.0,
        frozen_cash=0.0,
        expected_dividends=[{"date": "2026-03-15", "amount": 15_000.0}],
        planned_withdrawals=[{"date": "2026-02-20", "amount": 100_000.0}],
    )
    assert len(cal90["timeline"]) == 90
    assert cal90["summary"]["withdrawal_covered"] is True
    assert cal90["summary"]["shortfall_dates"] == []
    assert pytest.approx(cal90["summary"]["ending_available_cash"], abs=1e-2) == 115_000.0

    # Invalid horizon_days rejected
    with pytest.raises(ShadowAccountError) as bad_h:
        build_cash_calendar(start_date="2026-01-05", horizon_days=3, available_cash=10_000.0)
    assert bad_h.value.code == "invalid_horizon_days"


# ── 5. HTTP FastAPI Router: Auth 403, Cache-Control, Tenant Isolation & Flows ─


def test_http_routes_auth_403_no_store_and_tenant_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path)

    # Unidentified tenant -> fail-closed 403 on all 4 endpoints
    unauth = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)
    for method, path, payload in [
        ("GET", f"{BASE}/overview", None),
        ("POST", f"{BASE}/import-csv", {"account_name": "x", "csv_content": "a,b\n1,2"}),
        ("POST", f"{BASE}/compare-replay", {"mode": "reference_demo"}),
        (
            "POST",
            f"{BASE}/cash-calendar",
            {"start_date": "2026-01-05", "horizon_days": 30, "available_cash": 1000.0},
        ),
    ]:
        r_403 = unauth.request(method, path, json=payload)
        assert r_403.status_code == 403
        assert r_403.json()["code"] == "shadow_identity_required"

    # Authenticated Alice & Bob
    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    ov0 = alice.get(f"{BASE}/overview")
    assert ov0.status_code == 200
    assert ov0.headers.get("cache-control") == "private, no-store"
    assert ov0.json()["live_execution_enabled"] is False
    assert ov0.json()["account_count"] == 0

    # Reference demo replay works without uploaded fills and is explicitly labeled reference_demo
    demo_resp = alice.post(
        f"{BASE}/compare-replay",
        json={"mode": "reference_demo", "rule_override": {"kind": "drop_top_holding"}},
    )
    assert demo_resp.status_code == 200
    assert demo_resp.headers.get("cache-control") == "private, no-store"
    demo_body = demo_resp.json()
    assert demo_body["mode"] == "reference_demo"
    assert demo_body["is_reference_demo"] is True
    assert demo_body["first_divergence"] is not None
    assert demo_body["counterfactual"] is not None

    # Alice imports a GBK CSV via csv_base64
    gbk_bytes = (
        "成交日期,证券代码,买卖方向,成交数量,成交均价\n2026-01-05,600519.SH,买入,100,1500\n".encode(
            "gbk"
        )
    )
    imp_resp = alice.post(
        f"{BASE}/import-csv",
        json={
            "account_name": "Alice主账户",
            "csv_base64": base64.b64encode(gbk_bytes).decode("ascii"),
        },
    )
    assert imp_resp.status_code == 200
    assert imp_resp.headers.get("cache-control") == "private, no-store"
    acct_id = imp_resp.json()["account_id"]
    assert imp_resp.json()["encoding_detected"] == "gbk"
    assert imp_resp.json()["inserted_count"] == 1

    # Bob CANNOT replay Alice's account -> 404 tenant isolation
    bob_replay = bob.post(
        f"{BASE}/compare-replay",
        json={
            "mode": "account",
            "account_id": acct_id,
            "simulation_signals": [
                {
                    "date": "2026-01-05",
                    "symbol": "600519.SH",
                    "side": "buy",
                    "qty": 100,
                    "price": 1500.0,
                }
            ],
            "price_path": {"2026-01-05": {"600519.SH": 1500.0}},
        },
    )
    assert bob_replay.status_code == 404

    # Alice replays her own account
    alice_replay = alice.post(
        f"{BASE}/compare-replay",
        json={
            "mode": "account",
            "account_id": acct_id,
            "simulation_signals": [
                {
                    "date": "2026-01-05",
                    "symbol": "600519.SH",
                    "side": "buy",
                    "qty": 100,
                    "price": 1490.0,
                }
            ],
            "price_path": {"2026-01-05": {"600519.SH": 1500.0}},
            "rule_override": {"kind": "halve_slippage", "factor": 0.5},
        },
    )
    assert alice_replay.status_code == 200
    assert alice_replay.json()["mode"] == "account"
    assert alice_replay.json()["is_reference_demo"] is False
    assert alice_replay.json()["first_divergence"]["divergence_type"] == "price_slippage"

    # Cash Calendar HTTP endpoint
    cal_resp = alice.post(
        f"{BASE}/cash-calendar",
        json={
            "start_date": "2026-01-05",
            "horizon_days": 30,
            "available_cash": 100_000,
            "frozen_cash": 5_000,
            "planned_withdrawals": [{"date": "2026-01-10", "amount": 150_000}],
        },
    )
    assert cal_resp.status_code == 200
    assert cal_resp.headers.get("cache-control") == "private, no-store"
    assert cal_resp.json()["summary"]["withdrawal_covered"] is False
    assert "2026-01-10" in cal_resp.json()["summary"]["shortfall_dates"]
