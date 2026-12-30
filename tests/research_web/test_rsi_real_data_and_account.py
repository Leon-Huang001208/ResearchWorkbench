"""Tests for persistent SQLite RSI monthly store, historical-vintage PIT contract,
display-only field gating in reproduction, and read-only WorkDisk PIT account verifier."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.research_web.datahub.monthly_facts import read_monthly_fact
from app.research_web.datahub.rsi_monthly_store import (
    DB_FILENAME,
    RsiMonthlyStore,
    calendar_month_end,
)
from app.research_web.host_wiring import ProductionDailyReadinessHost
from app.research_web.market_store import MarketStoreError
from app.research_web.research_rsi import (
    backtest,
    coverage,
    data_adapter,
    improvement,
    reproduction,
    simulation,
)
from app.research_web.research_rsi.account_verifier import (
    EXPECTED_WORKDISK_UUID,
    WorkDiskAccountVerifier,
    build_default_account_verifier,
    write_account_receipt_json,
)
from app.research_web.research_rsi.contracts import digest as rsi_digest
from app.research_web.store import Store, StoreError
from scripts import rsi_monthly_ingest


def _periods(start_year: int = 2020, count: int = 60) -> list[str]:
    base = start_year * 12
    return [f"{(base + i) // 12:04d}-{(base + i) % 12 + 1:02d}" for i in range(count)]


def _last_weekday(period: str) -> date:
    """Return a realistic non-weekend exchange trading day <= calendar month_end."""
    end = calendar_month_end(period)
    if period == "2020-01":
        return date(2020, 1, 23)  # Spring Festival holiday
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def _make_monthly_observations(
    periods: list[str],
    *,
    include_volatility: bool = True,
    missing_vol_indices: set[int] | None = None,
) -> list[dict]:
    missing_vol = missing_vol_indices or set()
    obs = []
    for idx, period in enumerate(periods):
        obs_date = _last_weekday(period)
        avail = datetime.combine(obs_date, time(7, 0, 0), UTC)
        pb_val = round(1.0 + (48 if idx == 59 else idx + 1 + (idx >= 47)) / 100.0, 4)
        values: dict[str, float | None] = {"pb": pb_val}
        if include_volatility:
            values["volatility"] = None if idx in missing_vol else round(0.8 + idx * 0.005, 4)
        obs.append(
            {
                "period": period,
                "observed_trading_date": obs_date,
                "available_at": avail,
                "values": values,
            }
        )
    return obs


def _coverage_context(
    store, owner: str, *, market: str = "H00922.CSI", fields=None, as_of="2026-12-30"
):
    fields = fields or ["pb", "volatility"]
    source = {"source_id": "upload:" + "a" * 64, "version": "a" * 64}
    rule = {
        "strategy": reproduction.RULE,
        "market": market,
        "fields": fields,
        "end_month": "2024-12",
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    confirmed = {"verification": {"decision": "confirmed"}}
    evidence = {**source, "status": "complete", "items": [confirmed], "data_rule": rule}
    return {
        "owner": owner,
        "actor": owner,
        "mode": "real",
        "draft": {"source": source, "as_of": as_of},
        "records": [{"action": "verify", "mode": "real", "id": "v1", "result": evidence}],
        "now": "2026-12-30T10:00:00+00:00",
        "readiness": partial(data_adapter.readiness, store, owner),
    }


def _create_pit_lake(db_path: Path) -> Path:
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            code TEXT,
            name TEXT,
            asset_type TEXT,
            exchange TEXT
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
        """)
    conn.execute("INSERT INTO dim_assets VALUES ('510880.SH', '510880', '红利ETF', 'etf', 'SH')")
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("510880.SH", "2025-01-02", 3.10, 3.15, 3.08, 3.12, 1000000.0, "2025-01-02"),
            ("510880.SH", "2025-01-03", 3.12, 3.18, 3.11, 3.16, 1200000.0, "2025-01-03"),
            ("510880.SH", "2025-01-06", 3.16, 3.22, 3.15, 3.20, 1500000.0, "2025-01-06"),
        ],
    )
    conn.executemany(
        "INSERT INTO fund_records_pit VALUES (?, ?, ?, 'official_release', 'nav', 'default', ?, ?, 'pit_fixture')",
        [
            ("510880.SH", "2025-01-06", "2025-01-06", 3.205, 3.205),
            ("510880.SH", "2025-01-07", "2025-01-07", 3.25, 3.25),
        ],
    )
    conn.executemany(
        "INSERT INTO trading_calendar VALUES ('CN', ?, ?)",
        [
            ("2025-01-01", 0),
            ("2025-01-02", 1),
            ("2025-01-03", 1),
            ("2025-01-06", 1),
        ],
    )
    conn.commit()
    conn.close()
    return db_path


def test_sqlite_monthly_store_persistence_revisions_and_bindings(tmp_path):
    store = RsiMonthlyStore(tmp_path)
    assert store.db_path == tmp_path / DB_FILENAME
    assert store.db_path.is_file()

    # Rejects local_primary for both grant and revoke.
    with pytest.raises(MarketStoreError, match="local_primary_binding_denied"):
        store.grant_binding("local_primary", "H00922.CSI", role="original", source_id="csi_raw")
    with pytest.raises(MarketStoreError, match="local_primary_binding_denied"):
        store.revoke_binding("local_primary", "H00922.CSI", role="original")

    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    obs = _make_monthly_observations(["2024-11", "2024-12"])
    summary = store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_archive",
        source_origin="official_csi_dump",
        observations=obs,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        source_version="v1",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    assert summary["fields"]["pb"]["count"] == 2
    assert summary["ingested_at"] == ingested.isoformat()

    # Conflicting value under the same source_version fails closed.
    tampered = [{**obs[0], "values": {"pb": 9.99, "volatility": 0.9}}]
    with pytest.raises(MarketStoreError):
        store.ingest_monthly_observations(
            market="H00922.CSI",
            source_id="csi_archive",
            source_origin="official_csi_dump",
            observations=tampered,
            provenance_mode="historical_vintage",
            vintage_grade="immutable_exchange_close",
            source_version="v1",
            ingested_at=ingested,
            recorded_at=ingested,
        )

    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_archive",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )

    # Reopen from disk — persistence verified across process restarts.
    reopened = RsiMonthlyStore(tmp_path)
    binding = reopened.resolve_binding("alice", "pb")
    assert binding is not None
    cutoff = datetime(2024, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
    point = read_monthly_fact(lambda: binding, "alice", "pb", date(2024, 12, 31), cutoff)
    assert point["status"] == "ready"
    assert point["provenance_mode"] == "historical_vintage"
    assert point["ingested_at"] == ingested.isoformat()

    # Live revocation immediately blocks reads even through the existing binding handle.
    reopened.revoke_binding("alice", "H00922.CSI", role="original")
    denied = read_monthly_fact(lambda: binding, "alice", "pb", date(2024, 12, 31), cutoff)
    assert denied["status"] == "blocked" and denied["reason"] == "access_denied"
    assert reopened.resolve_binding("alice", "pb") is None


def test_historical_vintage_unspoofed_timestamps_and_trading_date_contract(tmp_path):
    store = RsiMonthlyStore(tmp_path)
    # Cross-month observed_trading_date is rejected fail-closed (no forward-fill).
    with pytest.raises(MarketStoreError, match="observed_date_out_of_period"):
        store.ingest_monthly_observations(
            market="H00922.CSI",
            source_id="csi_archive",
            source_origin="official_csi_dump",
            observations=[
                {
                    "period": "2020-01",
                    "observed_trading_date": date(2019, 12, 31),
                    "available_at": datetime(2019, 12, 31, 7, 0, tzinfo=UTC),
                    "values": {"pb": 1.01},
                }
            ],
            provenance_mode="historical_vintage",
            vintage_grade="immutable_exchange_close",
        )

    # Past month cannot be ingested as realtime_captured using today's ingested_at.
    with pytest.raises(MarketStoreError, match="realtime_capture_after_cutoff"):
        store.ingest_monthly_observations(
            market="H00922.CSI",
            source_id="csi_archive",
            source_origin="official_csi_dump",
            observations=_make_monthly_observations(["2020-01"]),
            provenance_mode="realtime_captured",
            ingested_at=datetime(2026, 12, 30, 8, 0, tzinfo=UTC),
            recorded_at=datetime(2026, 12, 30, 8, 0, tzinfo=UTC),
        )

    ingested = datetime(2026, 12, 30, 9, 0, 0, tzinfo=UTC)
    obs = _make_monthly_observations(_periods(2020, 60))
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_archive",
        source_origin="official_csi_dump",
        observations=obs,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )

    # Default realtime_captured binding does NOT auto-infer historical_vintage.
    store.grant_binding(
        "bob",
        "H00922.CSI",
        role="original",
        source_id="csi_archive",
        fields=("pb", "volatility"),
        provenance_mode="realtime_captured",
    )
    rt_point = data_adapter.readiness(
        SimpleNamespace(root=tmp_path),
        "bob",
        "pb",
        "2020-01",
        datetime(2020, 1, 31, 23, 59, 59, 999999, tzinfo=UTC),
    )
    assert rt_point["status"] != "ready" and "value" not in rt_point

    # Explicit opt-in historical_vintage binding succeeds with true unspoofed timestamps.
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_archive",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    ctx = _coverage_context(SimpleNamespace(root=tmp_path), "alice")
    res = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert res["status"] == "complete" and not res["gaps"]
    jan_pt = res["fields"][0]["points"][0]
    assert jan_pt["period"] == "2020-01"
    assert jan_pt["cutoff"].startswith("2020-01-31")
    assert jan_pt["observed_trading_date"] == "2020-01-23"
    assert jan_pt["available_at"] == "2020-01-23T07:00:00+00:00"
    assert jan_pt["ingested_at"] == ingested.isoformat()
    assert jan_pt["recorded_at"] == ingested.isoformat()
    assert jan_pt["provenance_mode"] == "historical_vintage"
    assert jan_pt["vintage_grade"] == "immutable_exchange_close"


def test_post_hoc_export_unverified_fail_closed_and_explicit_ack(tmp_path):
    store = RsiMonthlyStore(tmp_path)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    obs = _make_monthly_observations(_periods(2020, 60))

    # 1. Unacknowledged post-hoc export fails closed in coverage.py.
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="hsscsoy_unack",
        source_origin="hsscsoy-timing/20261223/raw",
        observations=obs,
        provenance_mode="historical_vintage",
        vintage_grade="post_hoc_export_unverified",
        post_hoc_export_unverified=True,
        post_hoc_acknowledged=False,
        ingested_at=ingested,
        recorded_at=ingested,
    )
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="hsscsoy_unack",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
        allow_post_hoc_acknowledged=True,
    )
    ctx = _coverage_context(SimpleNamespace(root=tmp_path), "alice")
    blocked = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert blocked["status"] == "blocked"
    assert all(
        f["missing_reasons"] == {"post_hoc_export_unverified": 60} for f in blocked["fields"]
    )
    assert any("post_hoc_export_unverified" in g["blocked"] for g in blocked["gaps"])

    # 2. Acknowledged post-hoc export still requires binding allow_post_hoc_acknowledged=True.
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="hsscsoy_ack",
        source_origin="hsscsoy-timing/20261223/raw",
        observations=obs,
        provenance_mode="historical_vintage",
        vintage_grade="post_hoc_export_unverified",
        post_hoc_export_unverified=True,
        post_hoc_acknowledged=True,
        acknowledgement_reason="User explicitly acknowledged 2026-12-23 archive restatement risk",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="hsscsoy_ack",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
        allow_post_hoc_acknowledged=False,
    )
    still_blocked = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert still_blocked["status"] == "blocked"

    # 3. With BOTH explicit acknowledgement AND binding allowance, historical check_data succeeds transparently.
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="hsscsoy_ack",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
        allow_post_hoc_acknowledged=True,
    )
    allowed = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert allowed["status"] == "complete"
    pt = allowed["fields"][0]["points"][-1]
    assert pt["post_hoc_export_unverified"] is True
    assert pt["post_hoc_acknowledged"] is True
    assert pt["acknowledgement_reason"] == (
        "User explicitly acknowledged 2026-12-23 archive restatement risk"
    )
    assert pt["ingested_at"] == ingested.isoformat()


def test_simulation_window_enforces_realtime_captured_and_a18_isolation(tmp_path):
    store = RsiMonthlyStore(tmp_path)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    hist_obs = _make_monthly_observations(_periods(2020, 60))
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_mixed",
        source_origin="official_csi_dump",
        observations=hist_obs,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_mixed",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    fake_store = SimpleNamespace(root=tmp_path)
    ctx = _coverage_context(fake_store, "alice")
    approved = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert approved["status"] == "complete"

    # Forward M6 month 2025-01 ingested ONLY as historical_vintage MUST be rejected by simulation_window.
    fwd_hist = [
        {
            "period": "2025-01",
            "observed_trading_date": date(2025, 1, 27),
            "available_at": datetime(2025, 1, 27, 7, 0, tzinfo=UTC),
            "values": {"pb": 1.49, "volatility": 1.1},
        }
    ]
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_mixed",
        source_origin="post_hoc_202501",
        observations=fwd_hist,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        source_version="v_hist_202501",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    sim_ctx = {**ctx, "now": "2027-02-01T00:00:00+00:00"}
    rejected_window = coverage.simulation_window(sim_ctx, approved, "2025-01")
    assert rejected_window["status"] == "partial"
    assert all(
        f["points"][-1]["status"] == "blocked"
        and f["points"][-1]["reason"] == "realtime_capture_required"
        and "value" not in f["points"][-1]
        for f in rejected_window["fields"]
    )
    assert any("realtime_captured" in g["blocked"] for g in rejected_window["gaps"])

    # Ingest a genuine realtime_captured observation for 2025-02 (ingested_at <= cutoff).
    store_rt = RsiMonthlyStore(tmp_path / "rt_case")
    store_rt.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_live",
        source_origin="official_csi_dump",
        observations=hist_obs,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    rt_capture_ts = datetime(2025, 1, 27, 8, 0, 0, tzinfo=UTC)
    store_rt.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_live",
        source_origin="live_exchange_close",
        observations=[
            {
                "period": "2025-01",
                "observed_trading_date": date(2025, 1, 27),
                "available_at": datetime(2025, 1, 27, 7, 0, tzinfo=UTC),
                "values": {"pb": 1.50, "volatility": 1.12},
            }
        ],
        provenance_mode="realtime_captured",
        vintage_grade="realtime_captured",
        source_version="live_202501",
        ingested_at=rt_capture_ts,
        recorded_at=rt_capture_ts,
    )
    store_rt.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_live",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    rt_ctx = _coverage_context(SimpleNamespace(root=tmp_path / "rt_case"), "alice")
    approved_rt = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        rt_ctx,
    )
    assert approved_rt["status"] == "complete"
    rolling = coverage.simulation_window(
        {**rt_ctx, "now": "2027-02-01T00:00:00+00:00"}, approved_rt, "2025-01"
    )
    assert rolling["status"] == "complete"
    assert rolling["fields"][0]["points"][-1]["provenance_mode"] == "realtime_captured"
    assert approved_rt["fields"][0]["points"][1:] == rolling["fields"][0]["points"][:-1]

    # A18 counterfactual isolation: improvement.correct never mutates original check_data or SQLite.
    run_result = {
        "status": "complete",
        "parameters": {"market": "H00922.CSI", "threshold": 0.8, "window": 60, "reduction": 0.2},
    }
    run_result["periods"] = reproduction.replay(run_result, approved_rt)
    records = [
        {
            "id": "cov1",
            "action": "check_data",
            "mode": "real",
            "created_at": "2026-12-30T10:00:00+00:00",
            "inputs": ["v1"],
            "result": approved_rt,
        },
        {
            "id": "run1",
            "action": "reproduce",
            "mode": "real",
            "created_at": "2026-12-30T10:01:00+00:00",
            "inputs": ["cov1"],
            "result": run_result,
        },
    ]
    corr = improvement.apply(
        "correct",
        {
            "record_id": "cov1",
            "changes": {"field": "pb", "period": "2024-12", "value": 0.5},
            "reason": "事后反事实核验",
        },
        {"mode": "real", "records": records, "now": "2026-12-30T10:05:00+00:00"},
    )
    assert corr["status"] == "complete" and corr["isolated"] is True and corr["approved"] is False
    assert corr["first_difference"]["after"] == 0.5
    assert approved_rt["fields"][0]["points"][-1]["value"] != 0.5
    assert corr["replays"][0]["first_difference"] == {
        "period": "2024-12",
        "before": 0.8,
        "after": 1.0,
    }


def test_data_adapter_priority_default_bindings_and_reviewer_access(tmp_path):
    store_obj = Store(tmp_path)
    store_obj.data["owner_id"] = "alice"
    bindings = data_adapter.build_default_rsi_data_bindings(store_obj)
    # Startup wiring must NEVER auto-create DB or auto-ingest.
    assert not (tmp_path / DB_FILENAME).exists()
    store_obj.rsi_data_binding = bindings.rsi_data_binding
    store_obj.rsi_target_binding = bindings.rsi_target_binding

    # Without SQLite DB, falls back to daily_host -> frequency_mismatch.
    daily = ProductionDailyReadinessHost(SimpleNamespace(store=store_obj)).default_host
    cutoff = datetime(2024, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
    fallback = data_adapter.readiness(store_obj, "alice", "pb", "2024-12", cutoff, daily_host=daily)
    assert fallback["reason"] == "frequency_mismatch"

    # Populate persistent store for both original H00922.CSI and target HSSCSOY.
    monthly = RsiMonthlyStore(tmp_path)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    obs = _make_monthly_observations(_periods(2020, 60))
    for market, src in (("H00922.CSI", "csi_src"), ("HSSCSOY", "hk_src")):
        monthly.ingest_monthly_observations(
            market=market,
            source_id=src,
            source_origin="official_archive",
            observations=obs,
            provenance_mode="historical_vintage",
            vintage_grade="immutable_exchange_close",
            ingested_at=ingested,
            recorded_at=ingested,
        )
    monthly.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_src",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    monthly.grant_binding(
        "alice",
        "HSSCSOY",
        role="target",
        source_id="hk_src",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    ctx = _coverage_context(store_obj, "alice")
    orig_cov = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert orig_cov["status"] == "complete"
    assert data_adapter.can_read(store_obj, "alice", orig_cov) is True
    # Unauthorized independent reviewer bob is denied before grant.
    assert data_adapter.can_read(store_obj, "bob", orig_cov) is False

    # Grant bob his own active binding for the exact same dataset -> reviewer read succeeds.
    monthly.grant_binding(
        "bob",
        "H00922.CSI",
        role="original",
        source_id="csi_src",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    assert data_adapter.can_read(store_obj, "bob", orig_cov) is True

    # Revoke bob -> immediately denied while alice remains authorized.
    monthly.revoke_binding("bob", "H00922.CSI", role="original")
    assert data_adapter.can_read(store_obj, "bob", orig_cov) is False
    assert data_adapter.can_read(store_obj, "alice", orig_cov) is True

    # Migration target market resolves through persistent store too.
    mig_cov = coverage.apply(
        "check_data",
        {
            "extract_id": "v1",
            "fields": ["pb", "volatility"],
            "end_month": "2024-12",
            "months": 60,
            "target_market": "HSSCSOY",
        },
        ctx,
    )
    assert mig_cov["status"] == "complete" and mig_cov["input_market"] == "HSSCSOY"
    assert data_adapter.can_read(store_obj, "alice", mig_cov) is True


def test_cli_ingest_csv_hsscsoy_raw_grant_revoke_status(tmp_path):
    store_root = tmp_path / "rwb-store"
    store_root.mkdir()

    def run_cli(argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = rsi_monthly_ingest.main(argv)
        return code, json.loads(buf.getvalue())

    # 1. Empty status does not auto-create DB.
    rc, st0 = run_cli(["status", "--store-root", str(store_root), "--json"])
    assert rc == 0 and st0["ok"] is True and st0["exists"] is False
    assert not (store_root / DB_FILENAME).exists()

    # 2. ingest-csv on synthetic HSSCSOY CSV.
    csv_path = tmp_path / "hsscsoy_monthly.csv"
    csv_path.write_text(
        "date,pb_lf,tri_vol60d_pct\n"
        "2024-10-31,0.55,1.12\n"
        "2024-11-29,0.58,\n"
        "2024-12-31,0.61,1.05\n",
        encoding="utf-8",
    )
    rc, csv_out = run_cli(
        [
            "ingest-csv",
            "--store-root",
            str(store_root),
            "--csv",
            str(csv_path),
            "--market",
            "HSSCSOY",
            "--source-id",
            "hsscsoy_csv",
            "--source-origin",
            "hsscsoy_monthly.csv",
            "--provenance-mode",
            "historical_vintage",
            "--vintage-grade",
            "post_hoc_export_unverified",
            "--json",
        ]
    )
    assert rc == 0
    assert csv_out["fields"]["pb"]["count"] == 3
    assert (
        csv_out["fields"]["volatility"]["count"] == 2
    )  # Blank 2024-11 omitted, never forward-filled!

    # 3. ingest-hsscsoy-raw on synthetic raw JSONs matching exact CSI schema.
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    val_rows = []
    idx_rows = []
    cur = date(2024, 1, 2)
    price = 1000.0
    for i in range(95):
        while cur.weekday() >= 5:
            cur += timedelta(days=1)
        d_str = cur.strftime("%Y%m%d")
        price *= 1.0 + (0.005 if i % 2 == 0 else -0.003)
        val_rows.append(
            {"INDEX_CODE": "csi000922", "TRADE_DATE": d_str, "PB_LF": f"{0.9 + i * 0.001:.4f}"}
        )
        idx_rows.append({"INDEX_CODE": "csih00922", "TRADE_DATE": d_str, "CLOSE": f"{price:.4f}"})
        cur += timedelta(days=1)
    (raw_dir / "csi000922valuation.json").write_text(json.dumps(val_rows), encoding="utf-8")
    (raw_dir / "csih00922.json").write_text(json.dumps(idx_rows), encoding="utf-8")

    rc, raw_out = run_cli(
        [
            "ingest-hsscsoy-raw",
            "--store-root",
            str(store_root),
            "--raw-dir",
            str(raw_dir),
            "--include-incomplete-last-month",
            "--json",
        ]
    )
    assert rc == 0
    assert raw_out["market"] == "H00922.CSI"
    assert raw_out["provenance_mode"] == "historical_vintage"
    assert raw_out["post_hoc_export_unverified"] is True
    assert raw_out["fields"]["pb"]["count"] >= 4
    assert raw_out["fields"]["volatility"]["count"] >= 1

    # 4. grant-binding rejects local_primary; succeeds for alice; revoke-binding works.
    rc, lp_out = run_cli(
        [
            "grant-binding",
            "--store-root",
            str(store_root),
            "--owner",
            "local_primary",
            "--market",
            "H00922.CSI",
            "--source-id",
            "hsscsoy_raw",
            "--json",
        ]
    )
    assert rc == 1 and lp_out["ok"] is False

    rc, grant_out = run_cli(
        [
            "grant-binding",
            "--store-root",
            str(store_root),
            "--owner",
            "alice",
            "--market",
            "H00922.CSI",
            "--role",
            "original",
            "--source-id",
            "hsscsoy_raw",
            "--provenance-mode",
            "historical_vintage",
            "--json",
        ]
    )
    assert rc == 0 and grant_out["active"] is True

    rc, rev_out = run_cli(
        [
            "revoke-binding",
            "--store-root",
            str(store_root),
            "--owner",
            "alice",
            "--market",
            "H00922.CSI",
            "--role",
            "original",
            "--json",
        ]
    )
    assert rc == 0 and rev_out["revoked"] is True

    rc, final_status = run_cli(["status", "--store-root", str(store_root), "--json"])
    assert rc == 0 and final_status["exists"] is True and len(final_status["datasets"]) >= 3


def test_reproduction_display_only_field_gating(tmp_path):
    store = RsiMonthlyStore(tmp_path)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    # Complete 60/60 pb, but missing 3 months of display-only volatility.
    obs = _make_monthly_observations(_periods(2020, 60), missing_vol_indices={0, 1, 2})
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_vol_gap",
        source_origin="official_csi_dump",
        observations=obs,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_vol_gap",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    ctx = _coverage_context(SimpleNamespace(root=tmp_path), "alice")
    partial_cov = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert partial_cov["status"] == "partial"
    assert partial_cov["fields"][0]["missing"] == 0  # pb is 60/60
    assert partial_cov["fields"][1]["missing"] == 3  # volatility is 57/60

    repro_ctx = {
        **ctx,
        "records": [
            *ctx["records"],
            {
                "id": "cov1",
                "action": "check_data",
                "mode": "real",
                "actor": "alice",
                "result": partial_cov,
            },
            {
                "id": "asgn1",
                "action": "assign_review",
                "mode": "real",
                "actor": "alice",
                "result": {
                    "status": "complete",
                    "reviewer_id": "bob",
                    "expires_at": "2027-01-15T00:00:00+00:00",
                },
            },
        ],
    }
    payload = {
        "coverage_id": "cov1",
        "assignment_id": "asgn1",
        "variant": "original",
        "parameters": {},
        "tolerance": {"absolute": 0, "relative": 0},
        "sample_use": "holdout",
    }
    # 1. Missing display-only volatility MUST NOT block reproduction!
    run = reproduction.apply("reproduce", payload, repro_ctx)
    assert run["status"] == "complete"
    assert run["periods"][-1]["period"] == "2024-12"
    assert run["periods"][-1]["percentile"] == 0.8 and run["periods"][-1]["target"] == 0.8
    assert run["incomplete_display_fields"] == ["volatility"]

    # 2. pb_lf field alias also works when volatility is incomplete.
    pb_lf_cov = {
        **partial_cov,
        "fields": [{**partial_cov["fields"][0], "field": "pb_lf"}, partial_cov["fields"][1]],
    }
    assert reproduction.replay(run, pb_lf_cov) == run["periods"]

    # 3. Missing even 1 month of required pb MUST STILL block!
    bad_pb_points = list(partial_cov["fields"][0]["points"])
    bad_pb_points[0] = {**bad_pb_points[0], "status": "pending", "reason": "incomplete_period"}
    bad_pb_points[0].pop("value", None)
    bad_cov = {
        **partial_cov,
        "fields": [
            {**partial_cov["fields"][0], "available": 59, "missing": 1, "points": bad_pb_points},
            partial_cov["fields"][1],
        ],
    }
    bad_ctx = {
        **repro_ctx,
        "records": [
            repro_ctx["records"][0],
            {
                "id": "cov1",
                "action": "check_data",
                "mode": "real",
                "actor": "alice",
                "result": bad_cov,
            },
            repro_ctx["records"][2],
        ],
    }
    with pytest.raises(StoreError) as exc:
        reproduction.apply("reproduce", payload, bad_ctx)
    assert exc.value.status == 422

    # 4. Wrong market on a required pb point MUST STILL block!
    wrong_mkt_points = list(partial_cov["fields"][0]["points"])
    wrong_mkt_points[-1] = {**wrong_mkt_points[-1], "market": "000300.SH"}
    wrong_mkt_cov = {
        **partial_cov,
        "fields": [
            {**partial_cov["fields"][0], "points": wrong_mkt_points},
            partial_cov["fields"][1],
        ],
    }
    wrong_ctx = {
        **repro_ctx,
        "records": [
            repro_ctx["records"][0],
            {
                "id": "cov1",
                "action": "check_data",
                "mode": "real",
                "actor": "alice",
                "result": wrong_mkt_cov,
            },
            repro_ctx["records"][2],
        ],
    }
    blocked_run = reproduction.apply("reproduce", payload, wrong_ctx)
    assert blocked_run["status"] == "blocked"


def test_account_verifier_backtest_pit_lake_and_receipts_json_and_csv(tmp_path):
    db_path = _create_pit_lake(tmp_path / "research.sqlite3")
    before_bytes = db_path.read_bytes()
    store_obj = SimpleNamespace(root=tmp_path / "web")
    store_obj.root.mkdir()
    verifier = build_default_account_verifier(store_obj, lake_db_path=db_path)

    vehicle = {
        "symbol": "510880.SH",
        "kind": "etf",
        "listed_at": "2007-01-18",
        "eligible": True,
        "lot": 100,
        "currency": "CNY",
    }
    account = {"id": "acct1", "cash": 10000}
    events = [
        {"kind": "signal", "date": "2024-12-31"},
        {
            "kind": "fill",
            "date": "2025-01-02",
            "trading_day": True,
            "suspended": False,
            "price": 3.12,
            "quantity": 1000,
            "fee": 5,
        },
        {"kind": "mark", "date": "2025-01-06", "price": 3.20, "index_return": 0.02},
    ]
    base_records = [
        {
            "id": "run1",
            "action": "reproduce",
            "mode": "real",
            "actor": "alice",
            "result": {
                "status": "complete",
                "periods": [{"period": "2024-12", "target": 0.8}],
            },
        },
        {
            "id": "rev1",
            "action": "review",
            "mode": "real",
            "actor": "bob",
            "result": {"status": "complete", "run_id": "run1", "conclusion": "pass"},
        },
        {
            "id": "dec1",
            "action": "decide",
            "mode": "real",
            "actor": "alice",
            "result": {
                "status": "complete",
                "decision": "approve",
                "run_id": "run1",
                "review_id": "rev1",
            },
        },
    ]
    bt_payload = {
        "decision_id": "dec1",
        "vehicle": vehicle,
        "account": account,
        "events": events,
    }
    ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "now": "2025-01-10T08:00:00+00:00",
        "records": base_records,
        "verify_account": verifier,
    }

    # 1. Missing statement receipt -> fails closed (blocked).
    blocked_no_stmt = backtest.apply("backtest", bt_payload, ctx)
    assert blocked_no_stmt["status"] == "blocked" and blocked_no_stmt["ledger"] is None

    # 2. Valid JSON statement receipt + real PIT lake bar/close -> succeeds!
    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "acct1",
        {
            "backtests": [
                {
                    "receipt_id": "bt-json-001",
                    "account_id": "acct1",
                    "symbol": "510880.SH",
                    "opening_cash": 10000,
                    "events_sha256": rsi_digest(events),
                }
            ]
        },
    )
    ok_bt = backtest.apply("backtest", bt_payload, ctx)
    assert ok_bt["status"] == "complete"
    assert ok_bt["ledger"]["positions"] == {"510880.SH": 1000}
    assert ok_bt["ledger"]["cash"] == 6875.0
    assert any(ref.startswith("pit-bar:510880.SH") for ref in ok_bt["evidence_refs"])
    assert any(ref.startswith("stmt-bt:bt-json-001") for ref in ok_bt["evidence_refs"])

    # 3. Fabricated price outside daily [low, high] -> fails closed (blocked)!
    bad_price_events = [events[0], {**events[1], "price": 2.50}, events[2]]
    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "acct1",
        {
            "backtests": [
                {
                    "receipt_id": "bt-bad-price",
                    "account_id": "acct1",
                    "symbol": "510880.SH",
                    "opening_cash": 10000,
                    "events_sha256": rsi_digest(bad_price_events),
                }
            ]
        },
    )
    assert (
        backtest.apply("backtest", {**bt_payload, "events": bad_price_events}, ctx)["status"]
        == "blocked"
    )

    # 4. Missing trade date or missing symbol -> fails closed (blocked)!
    missing_date_events = [events[0], {**events[1], "date": "2025-01-09"}, events[2]]
    assert (
        backtest.apply("backtest", {**bt_payload, "events": missing_date_events}, ctx)["status"]
        == "blocked"
    )
    assert (
        backtest.apply(
            "backtest", {**bt_payload, "vehicle": {**vehicle, "symbol": "599999.SH"}}, ctx
        )["status"]
        == "blocked"
    )

    # 5. CSV ledger receipt also verifies cleanly (including fund_records_pit NAV mark on 2025-01-07!).
    (verifier.receipt_root / "alice" / "acct1.json").unlink()
    csv_receipt = verifier.receipt_root / "alice" / "acct1.csv"
    csv_receipt.write_text(
        "receipt_id,date,kind,symbol,quantity,price,fee,tax,slippage,per_share,fx,order_id,event_id,cash,settlement\n"
        "csv-fill-1,2025-01-02,fill,510880.SH,1000,3.12,5,,,,,,,,\n",
        encoding="utf-8",
    )
    nav_events = [
        events[0],
        events[1],
        {"kind": "mark", "date": "2025-01-07", "price": 3.25, "index_return": 0.03},
    ]
    csv_bt = backtest.apply("backtest", {**bt_payload, "events": nav_events}, ctx)
    assert csv_bt["status"] == "complete"
    assert any(ref.startswith("pit-nav:510880.SH") for ref in csv_bt["evidence_refs"])
    assert any(ref.startswith("stmt-ev:csv-fill-1") for ref in csv_bt["evidence_refs"])

    # 6. Missing PIT lake file fails closed, and read-only DB was never mutated.
    missing_verifier = build_default_account_verifier(
        store_obj, lake_db_path=tmp_path / "does_not_exist.sqlite3"
    )
    assert (
        backtest.apply("backtest", bt_payload, {**ctx, "verify_account": missing_verifier})[
            "status"
        ]
        == "blocked"
    )
    assert db_path.read_bytes() == before_bytes


def test_account_verifier_simulation_events_reconcile_and_uuid_guard(tmp_path):
    db_path = _create_pit_lake(tmp_path / "research.sqlite3")
    store_obj = SimpleNamespace(root=tmp_path / "web")
    store_obj.root.mkdir()
    verifier = build_default_account_verifier(store_obj, lake_db_path=db_path)

    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "paper1",
        {
            "events": [
                {
                    "receipt_id": "sim-fill-1",
                    "event_id": "ev-fill-1",
                    "kind": "fill",
                    "symbol": "510880.SH",
                    "date": "2025-01-02",
                    "order_id": "o1",
                    "quantity": 100,
                    "price": 3.12,
                    "fee": 1.0,
                }
            ],
            "statements": [
                {
                    "receipt_id": "sim-stmt-1",
                    "as_of_date": "2025-01-02",
                    "cash": 9687.0,
                    "positions": {"510880.SH": 100},
                    "fees": 1.0,
                    "settlement": 313.0,
                    "pending": ["o1"],
                }
            ],
        },
    )

    start_record = {
        "id": "st1",
        "action": "start",
        "mode": "real",
        "actor": "alice",
        "created_at": "2025-01-02T01:00:00+00:00",
        "result": {
            "status": "complete",
            "gaps": [],
            "state": "running",
            "account": "paper1",
            "version": "run1",
            "backtest_id": "bt1",
            "duration": 1,
            "required_events": ["fill"],
            "limits": {"max_order_value": 1000},
            "expires_at": "2025-02-01T00:00:00+00:00",
            "started_at": "2025-01-02T01:00:00+00:00",
            "first_period": "2024-12",
            "vehicle": {
                "symbol": "510880.SH",
                "kind": "etf",
                "listed_at": "2007-01-18",
                "eligible": True,
                "lot": 100,
                "currency": "CNY",
            },
            "ledger": {
                "cash": 10000.0,
                "positions": {},
                "fees": 0.0,
                "settlement": 0.0,
                "dividends": 0.0,
                "fx": 1.0,
                "price": 0.0,
                "nav": 10000.0,
                "fx_pnl": 0.0,
            },
            "orders": {"o1": {"remaining": 100, "spent": 0}},
            "settlements": {},
            "pending": ["o1"],
            "order_check": {"side": "buy"},
            "reconciled": False,
            "observation_complete": False,
            "sample_complete": False,
        },
    }
    sim_ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "now": "2025-01-02T07:30:00+00:00",
        "records": [start_record],
        "verify_account": verifier,
    }

    # 1. Verified simulation fill succeeds.
    fill_res = simulation.apply(
        "event",
        {
            "start_id": "st1",
            "event_id": "ev-fill-1",
            "event": {
                "kind": "fill",
                "order_id": "o1",
                "quantity": 100,
                "price": 3.12,
                "fee": 1.0,
            },
        },
        sim_ctx,
    )
    assert fill_res["status"] == "complete"
    assert fill_res["ledger"]["cash"] == 9687.0
    assert fill_res["ledger"]["positions"] == {"510880.SH": 100}
    assert any(r.startswith("pit-bar:510880.SH") for r in fill_res["evidence_refs"])
    assert any(r.startswith("stmt-ev:sim-fill-1") for r in fill_res["evidence_refs"])

    # 2. Verified statement reconcile succeeds; mismatched statement fails closed (blocked).
    sim_ctx_after = {
        **sim_ctx,
        "now": "2025-01-02T08:00:00+00:00",
        "records": [
            start_record,
            {
                "id": "ev1",
                "action": "event",
                "mode": "real",
                "actor": "alice",
                "created_at": "2025-01-02T07:30:00+00:00",
                "result": fill_res,
            },
        ],
    }
    stmt = {
        "cash": 9687.0,
        "positions": {"510880.SH": 100},
        "fees": 1.0,
        "settlement": 313.0,
        "pending": ["o1"],
    }
    rec_ok = simulation.apply("reconcile", {"start_id": "st1", "statement": stmt}, sim_ctx_after)
    assert rec_ok["status"] == "partial"  # pending order o1 not yet settled, but verified!
    assert rec_ok["evidence_refs"] and rec_ok["differences"] == {}

    rec_bad = simulation.apply(
        "reconcile",
        {"start_id": "st1", "statement": {**stmt, "cash": 9999.0}},
        sim_ctx_after,
    )
    assert rec_bad["status"] == "blocked" and rec_bad["reconciled"] is False

    # 3. APFS UUID mismatch guard fails closed when reading under WorkDisk mount.
    fake_mount = tmp_path / "MockWorkDisk"
    fake_mount.mkdir()
    mounted_db = _create_pit_lake(fake_mount / "research.sqlite3")
    uuid_verifier = WorkDiskAccountVerifier(
        store_obj.root,
        lake_db_path=mounted_db,
        receipt_root=verifier.receipt_root,
        expected_workdisk_uuid=EXPECTED_WORKDISK_UUID,
        workdisk_mount=str(fake_mount),
    )
    wrong_plist = b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>VolumeUUID</key><string>00000000-0000-0000-0000-000000000000</string></dict></plist>'
    with patch(
        "app.research_web.research_rsi.account_verifier.subprocess.run",
        return_value=SimpleNamespace(stdout=wrong_plist),
    ):
        assert (
            uuid_verifier(
                "event",
                {
                    "start_id": "st1",
                    "event_id": "ev-fill-1",
                    "event": {
                        "kind": "fill",
                        "order_id": "o1",
                        "quantity": 100,
                        "price": 3.12,
                        "fee": 1.0,
                    },
                },
                sim_ctx,
            )
            is None
        )

    # 4. local_primary is rejected fail-closed.
    assert (
        verifier(
            "reconcile",
            {"start_id": "st1", "statement": stmt},
            {**sim_ctx_after, "owner": "local_primary", "actor": "local_primary"},
        )
        is None
    )


def test_real_workdisk_readonly_smoke_if_mounted(tmp_path):
    """Read-only smoke against real WorkDisk PIT lake when mounted (CI-safe skip if absent)."""
    lake_db = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3")
    if not lake_db.is_file():
        pytest.skip("WorkDisk PIT lake not mounted in this environment")

    verifier = WorkDiskAccountVerifier(
        tmp_path,
        lake_db_path=lake_db,
        receipt_root=tmp_path / "receipts",
    )
    conn = verifier._open_lake_ro()
    if conn is None:
        pytest.skip("WorkDisk APFS UUID unavailable")
    try:
        row = conn.execute(
            "SELECT trade_date, close FROM bars_daily_raw WHERE symbol = '510880.SH' AND close IS NOT NULL ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    trade_date, close_px = str(row["trade_date"]), float(row["close"])

    events = [
        {"kind": "signal", "date": "2024-12-31"},
        {
            "kind": "fill",
            "date": trade_date,
            "trading_day": True,
            "suspended": False,
            "price": close_px,
            "quantity": 100,
            "fee": 1.0,
        },
        {"kind": "mark", "date": trade_date, "price": close_px, "index_return": 0.0},
    ]
    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "wd-smoke",
        {
            "backtests": [
                {
                    "receipt_id": "wd-smoke-1",
                    "account_id": "wd-smoke",
                    "symbol": "510880.SH",
                    "opening_cash": 10000,
                    "events_sha256": rsi_digest(events),
                }
            ]
        },
    )
    verified = verifier(
        "backtest",
        {
            "decision_id": "dec1",
            "vehicle": {
                "symbol": "510880.SH",
                "kind": "etf",
                "listed_at": "2007-01-18",
                "eligible": True,
                "lot": 100,
                "currency": "CNY",
            },
            "account": {"id": "wd-smoke", "cash": 10000},
            "events": events,
        },
        {
            "owner": "alice",
            "actor": "alice",
            "mode": "real",
            "now": "2026-12-30T10:00:00+00:00",
            "records": [],
        },
    )
    assert verified is not None
    assert any(r.startswith("pit-bar:510880.SH") for r in verified["evidence_refs"])
    assert any(r.startswith("stmt-bt:wd-smoke-1") for r in verified["evidence_refs"])


def test_historical_draft_as_of_2024_with_unspoofed_2026_ingest(tmp_path):
    """Regression (#23-1): draft.as_of=2024-12-31 must accept unspoofed 2026 historical_vintage
    facts whose available_at <= cutoff <= draft.as_of and recorded_at <= now."""
    store = RsiMonthlyStore(tmp_path)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    obs = _make_monthly_observations(_periods(2020, 60))
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_hist",
        source_origin="official_csi_dump",
        observations=obs,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_hist",
        fields=("pb", "volatility"),
        provenance_mode="historical_vintage",
    )
    ctx = _coverage_context(SimpleNamespace(root=tmp_path), "alice", as_of="2024-12-31")
    res = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        ctx,
    )
    assert res["status"] == "complete" and not res["gaps"]
    assert res["as_of"].startswith("2024-12-31")
    last_pt = res["fields"][0]["points"][-1]
    assert last_pt["available_at"] <= last_pt["cutoff"]
    assert last_pt["ingested_at"] == ingested.isoformat()
    assert last_pt["recorded_at"] == ingested.isoformat()

    # Future recorded_at > context["now"] still fails closed as after_project_cutoff.
    early_now_ctx = {**ctx, "now": "2026-12-29T00:00:00+00:00"}
    blocked = coverage.apply(
        "check_data",
        {"extract_id": "v1", "fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60},
        early_now_ctx,
    )
    assert blocked["status"] == "blocked"
    assert all(f["missing_reasons"] == {"after_project_cutoff": 60} for f in blocked["fields"])


def test_realtime_provenance_lookup_respects_cutoff_and_fail_closed_rejected_receipt(tmp_path):
    """Regression (#23-2): realtime provenance lookup must never leak post-cutoff recorded_at,
    and historical_vintage must remain fail-closed when the latest receipt has accepted=0."""
    store = RsiMonthlyStore(tmp_path)
    rt_ts = datetime(2025, 1, 27, 8, 0, 0, tzinfo=UTC)
    store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_rt",
        source_origin="live_exchange_close",
        observations=[
            {
                "period": "2025-01",
                "observed_trading_date": date(2025, 1, 27),
                "available_at": datetime(2025, 1, 27, 7, 0, tzinfo=UTC),
                "values": {"pb": 1.42},
            }
        ],
        provenance_mode="realtime_captured",
        vintage_grade="realtime_captured",
        source_version="live_202501",
        ingested_at=rt_ts,
        recorded_at=rt_ts,
    )
    # Append a post-cutoff receipt row for the same version (e.g. recorded in 2025-02).
    conn = sqlite3.connect(str(store.db_path))
    row = conn.execute("SELECT * FROM monthly_receipts LIMIT 1").fetchone()
    assert row is not None
    later_ts = "2025-02-15T00:00:00+00:00"
    conn.execute(
        """
        INSERT INTO monthly_receipts (
            catalog_scope_key, dataset_key, target_period, version,
            recorded_at, captured_at, capture_ref, validated_at,
            validation_ref, ruleset, accepted,
            provenance_mode, vintage_grade, source_origin,
            observed_trading_date, available_at, ingested_at,
            post_hoc_export_unverified, post_hoc_acknowledged, acknowledgement_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row[1],
            row[2],
            row[3],
            row[4],
            later_ts,
            row[6],
            row[7],
            later_ts,
            "post_cutoff_val_ref_1234",
            row[10],
            1,
            "realtime_captured",
            "realtime_captured",
            "post_cutoff_origin",
            row[15],
            row[16],
            row[17],
            0,
            0,
            "",
        ),
    )
    conn.commit()
    conn.close()

    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_rt",
        fields=("pb",),
        provenance_mode="realtime_captured",
    )
    binding = store.resolve_binding("alice", "pb")
    assert binding is not None
    cutoff = datetime(2025, 1, 31, 23, 59, 59, 999999, tzinfo=UTC)
    point = read_monthly_fact(lambda: binding, "alice", "pb", date(2025, 1, 31), cutoff)
    assert point["status"] == "ready"
    assert point["provenance_mode"] == "realtime_captured"
    assert point["recorded_at"] == rt_ts.isoformat()
    assert point["source_origin"] == "live_exchange_close"

    # Historical_vintage latest receipt with accepted=0 must fail closed.
    hist_store = RsiMonthlyStore(tmp_path / "hist_reject")
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    hist_store.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="csi_hv",
        source_origin="official_csi_dump",
        observations=_make_monthly_observations(["2024-12"], include_volatility=False),
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    conn2 = sqlite3.connect(str(hist_store.db_path))
    hrow = conn2.execute("SELECT * FROM monthly_receipts LIMIT 1").fetchone()
    conn2.execute(
        """
        INSERT INTO monthly_receipts (
            catalog_scope_key, dataset_key, target_period, version,
            recorded_at, captured_at, capture_ref, validated_at,
            validation_ref, ruleset, accepted,
            provenance_mode, vintage_grade, source_origin,
            observed_trading_date, available_at, ingested_at,
            post_hoc_export_unverified, post_hoc_acknowledged, acknowledgement_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            hrow[1],
            hrow[2],
            hrow[3],
            hrow[4],
            "2026-12-30T09:00:00+00:00",
            hrow[6],
            hrow[7],
            "2026-12-30T09:00:00+00:00",
            "revoked_verdict_ref_9999",
            hrow[10],
            0,
            "historical_vintage",
            "immutable_exchange_close",
            hrow[14],
            hrow[15],
            hrow[16],
            hrow[17],
            0,
            0,
            "",
        ),
    )
    conn2.commit()
    conn2.close()
    hist_store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="csi_hv",
        fields=("pb",),
        provenance_mode="historical_vintage",
    )
    hbinding = hist_store.resolve_binding("alice", "pb")
    assert hbinding is not None
    hcutoff = datetime(2024, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
    denied = read_monthly_fact(lambda: hbinding, "alice", "pb", date(2024, 12, 31), hcutoff)
    assert denied["status"] == "blocked" and denied["reason"] == "evidence_mismatch"


def test_account_verifier_pit_nav_prefilter_ignores_future_revision(tmp_path):
    """Regression (#23-3): a later fund_records_pit revision (available_at > as_of_date) must not
    hide an earlier valid PIT NAV row via SQL LIMIT 1 before date filtering."""
    db_path = _create_pit_lake(tmp_path / "research.sqlite3")
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO fund_records_pit VALUES "
        "('510880.SH', '2025-01-07', '2025-01-20', 'official_release', 'nav', 'revised', 3.99, 3.99, 'pit_fixture')"
    )
    conn.commit()
    conn.close()

    store_obj = SimpleNamespace(root=tmp_path / "web")
    store_obj.root.mkdir()
    verifier = build_default_account_verifier(store_obj, lake_db_path=db_path)

    vehicle = {
        "symbol": "510880.SH",
        "kind": "etf",
        "listed_at": "2007-01-18",
        "eligible": True,
        "lot": 100,
        "currency": "CNY",
    }
    account = {"id": "acct-pit", "cash": 10000}
    pit_events = [
        {"kind": "signal", "date": "2024-12-31"},
        {
            "kind": "fill",
            "date": "2025-01-02",
            "trading_day": True,
            "suspended": False,
            "price": 3.12,
            "quantity": 1000,
            "fee": 5,
        },
        {"kind": "mark", "date": "2025-01-07", "price": 3.25, "index_return": 0.03},
    ]
    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "acct-pit",
        {
            "backtests": [
                {
                    "receipt_id": "bt-pit-nav-1",
                    "account_id": "acct-pit",
                    "symbol": "510880.SH",
                    "opening_cash": 10000,
                    "events_sha256": rsi_digest(pit_events),
                }
            ]
        },
    )
    as_of_ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "now": "2025-01-10T08:00:00+00:00",
        "records": [],
    }
    # At as_of=2025-01-10, the valid 2025-01-07 NAV (3.25) verifies cleanly.
    ok_res = verifier(
        "backtest",
        {"decision_id": "dec1", "vehicle": vehicle, "account": account, "events": pit_events},
        as_of_ctx,
    )
    assert ok_res is not None
    assert any(r.startswith("pit-nav:510880.SH:2025-01-07") for r in ok_res["evidence_refs"])

    # Claiming the future 2025-01-20 revision (3.99) at as_of=2025-01-10 MUST fail closed!
    future_events = [
        *pit_events[:2],
        {"kind": "mark", "date": "2025-01-07", "price": 3.99, "index_return": 0.03},
    ]
    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "acct-pit",
        {
            "backtests": [
                {
                    "receipt_id": "bt-pit-nav-future",
                    "account_id": "acct-pit",
                    "symbol": "510880.SH",
                    "opening_cash": 10000,
                    "events_sha256": rsi_digest(future_events),
                }
            ]
        },
    )
    assert (
        verifier(
            "backtest",
            {
                "decision_id": "dec1",
                "vehicle": vehicle,
                "account": account,
                "events": future_events,
            },
            as_of_ctx,
        )
        is None
    )
