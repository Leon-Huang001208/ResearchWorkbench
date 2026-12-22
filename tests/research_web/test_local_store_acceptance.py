"""Black-box acceptance tests for RWB WorkDisk local_store (Phases 1-3: R1-R4)."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util as il_util
import json
import os
import plistlib
import shutil
import sqlite3
import subprocess
import zlib
from collections import namedtuple
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from app.cli.main import cli
from app.research_web.datahub import DataHub
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import Result
from app.research_web.datahub.storage_activity import StorageRunner
from app.research_web.local_store import (
    BEA_ARCHIVE_END_EXCLUSIVE_UTC,
    BEA_ARCHIVE_SERIES,
    BEA_ARCHIVE_START_UTC,
    DEFAULT_WORKDISK_ROOT,
    WORKDISK_UUID,
    DatasetSyncSpec,
    LocalDataStore,
    LocalRecord,
    LocalStoreError,
    clear_workdisk_cache,
    estimate_storage_footprint,
    resolve_local_store_root,
    sha256_hex,
    verify_workdisk_root,
)
from app.research_web.local_store import workdisk as workdisk_mod
from app.research_web.local_store.ingestors import (
    DATASET_REGISTRY,
    IngestOutcome,
    import_local_asset_directory,
    import_local_event_timeline,
    import_local_knowledge_sync,
    import_local_market_cache,
    import_zq_archive,
    ingest_dataset,
)
from app.research_web.local_store.reader import LocalDataReader
from app.research_web.local_store.sync_engine import LocalSyncEngine, LocalSyncScheduler
from app.research_web.main import create_app
from app.research_web.market_service import MarketService
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError

_DiskUsage = namedtuple("_DiskUsage", ["total", "used", "free"])


def _raw_bundle(payload: bytes) -> tuple[str, dict[str, bytes]]:
    digest = sha256_hex(payload)
    return digest, {digest: payload}


def _spec(
    dataset_id: str,
    *,
    category: str,
    table_name: str,
    cadence: str = "daily",
    default_source: str = "akshare",
    adjustment: str = "none",
    frequency: str = "daily",
    units_json: str = "{}",
    basis: str = "vendor_native",
    partition_strategy: str | None = None,
) -> DatasetSyncSpec:
    return DatasetSyncSpec(
        dataset_id=dataset_id,
        category=category,
        cadence=cadence,
        default_source=default_source,
        adjustment=adjustment,
        frequency=frequency,
        units_json=units_json,
        basis=basis,
        partition_strategy=partition_strategy or f"{table_name}:year",
        table_name=table_name,
    )


def _plist_proc(uuid_val: str, fs_type: str, mount_point: str):
    stdout_bytes = plistlib.dumps(
        {
            "VolumeUUID": uuid_val,
            "FilesystemType": fs_type,
            "MountPoint": mount_point,
        }
    )

    class _Completed:
        returncode = 0
        stdout = stdout_bytes
        stderr = b""

    return _Completed()


# ---------------------------------------------------------------------------
# 1. Storage Estimation Verification (R1)
# ---------------------------------------------------------------------------


def test_acceptance_r1_storage_estimation_doc_and_calculator():
    """Verify docs/research-web-storage-estimation.md covers all asset classes and matches model."""
    doc_path = Path(__file__).resolve().parents[2] / "docs" / "research-web-storage-estimation.md"
    assert doc_path.is_file(), "Storage estimation document must exist"
    doc_text = doc_path.read_text(encoding="utf-8")

    # Document must specify WorkDisk identity, baseline assumptions, and all required asset classes.
    required_doc_markers = [
        WORKDISK_UUID,
        "/Volumes/WorkDisk/Data/RWB/market-data",
        "4.1 TB",
        "3.9 TB",
        "5,580",
        "242",
        "241",
        "1m",
        "5m",
        "日线",
        "ETF",
        "指数",
        "EDB",
        "财务",
        "宏观",
        "资讯",
        "bars_minute",
        "bars_daily",
        "adjustment_factors",
        "fund_records",
        "market_snapshots",
        "trading_calendar",
        "macro_series",
        "financial_records",
        "text_items",
    ]
    for marker in required_doc_markers:
        assert marker in doc_text, f"Missing required estimation doc marker: {marker}"

    est = estimate_storage_footprint()
    payload = est.to_dict()
    roundtripped = json.loads(json.dumps(payload))
    assert roundtripped["full_1y_gb"] == list(est.full_1y_gb)
    assert len(roundtripped["categories"]) == len(est.categories)

    expected_keys = {
        "stock_minute_1m",
        "stock_minute_5m",
        "stock_daily_and_adj",
        "etf_and_funds",
        "index_and_snapshots",
        "macro_edb",
        "financials_fundamentals",
        "news_text_kb",
    }
    by_key = {cat.key: cat for cat in est.categories}
    assert set(by_key.keys()) == expected_keys

    # Verify table coverage and quantitative consistency across categories
    all_tables = {tbl for cat in est.categories for tbl in cat.table_names}
    assert all_tables == {
        "bars_minute",
        "bars_daily",
        "adjustment_factors",
        "fund_records",
        "market_snapshots",
        "trading_calendar",
        "macro_series",
        "financial_records",
        "text_items",
    }

    for cat in est.categories:
        assert cat.annual_rows_low > 0
        assert cat.annual_rows_high >= cat.annual_rows_low
        assert 0 < cat.year_1_gb_low <= cat.year_1_gb_high
        assert cat.year_1_gb_low <= cat.year_5_gb_low <= cat.year_10_gb_low
        assert cat.year_1_gb_high <= cat.year_5_gb_high <= cat.year_10_gb_high
        assert cat.partition_strategy

    # Verify key documented ranges match estimate_storage_footprint() output
    assert (by_key["stock_minute_1m"].year_1_gb_low, by_key["stock_minute_1m"].year_1_gb_high) == (
        14.0,
        18.0,
    )
    assert "14.0–18.0 GB" in doc_text
    assert (by_key["stock_minute_5m"].year_1_gb_low, by_key["stock_minute_5m"].year_1_gb_high) == (
        2.8,
        3.6,
    )
    assert "2.8–3.6 GB" in doc_text
    assert (
        by_key["stock_daily_and_adj"].year_1_gb_low,
        by_key["stock_daily_and_adj"].year_1_gb_high,
    ) == (0.075, 0.095)
    assert "75–95 MB" in doc_text
    assert (by_key["etf_and_funds"].year_1_gb_low, by_key["etf_and_funds"].year_1_gb_high) == (
        2.6,
        3.7,
    )
    assert "2.6–3.7 GB" in doc_text
    assert (
        by_key["index_and_snapshots"].year_1_gb_low,
        by_key["index_and_snapshots"].year_1_gb_high,
    ) == (0.65, 0.85)
    assert "0.65–0.85 GB" in doc_text
    assert (by_key["macro_edb"].year_1_gb_low, by_key["macro_edb"].year_1_gb_high) == (0.045, 0.12)
    assert "45–120 MB" in doc_text
    assert (
        by_key["financials_fundamentals"].year_1_gb_low,
        by_key["financials_fundamentals"].year_1_gb_high,
    ) == (0.22, 0.36)
    assert "220–360 MB" in doc_text
    assert (by_key["news_text_kb"].year_1_gb_low, by_key["news_text_kb"].year_1_gb_high) == (
        1.5,
        4.0,
    )
    assert "1.5–4.0 GB" in doc_text

    assert est.full_1y_gb == (
        round(sum(c.year_1_gb_low for c in est.categories), 2),
        round(sum(c.year_1_gb_high for c in est.categories), 2),
    )
    assert est.full_10y_gb == (
        round(sum(c.year_10_gb_low for c in est.categories), 2),
        round(sum(c.year_10_gb_high for c in est.categories), 2),
    )
    assert est.lightweight_1y_gb[1] < est.full_1y_gb[0]
    assert est.lightweight_10y_pct_of_free[1] < 1.7
    assert 5.0 <= est.full_10y_pct_of_free[0] <= 6.0
    assert 7.5 <= est.full_10y_pct_of_free[1] <= 8.5

    # Custom parameterization scales consistently
    half_universe = estimate_storage_footprint(a_share_symbols=2790)
    assert half_universe.full_1y_gb[0] < est.full_1y_gb[0]


# ---------------------------------------------------------------------------
# 2. WorkDisk Guardrails & Boundary Refusal (R1)
# ---------------------------------------------------------------------------


def test_acceptance_r1_workdisk_guardrails_refuse_and_never_fallback(monkeypatch, tmp_path):
    """Refuse unmounted, wrong UUID, non-APFS, symlinks, missing diskutil, and low space."""
    clear_workdisk_cache()

    # Isolate HOME so we prove no fallback ever touches ~/.research-workbench
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    # Default root resolves to /Volumes/WorkDisk/Data/RWB/market-data when env unset
    monkeypatch.delenv("RWB_LOCAL_DATA_ROOT", raising=False)
    assert resolve_local_store_root() == DEFAULT_WORKDISK_ROOT

    # Use an isolated tmp_path mount simulation (never touching real /Volumes/WorkDisk)
    fake_mount = tmp_path / "Volumes" / "WorkDisk"
    target_root = fake_mount / "Data" / "RWB" / "market-data"
    monkeypatch.setattr(workdisk_mod, "WORKDISK_MOUNT_POINT", fake_mount)

    def _assert_no_side_effects() -> None:
        assert not target_root.exists()
        assert not (fake_home / ".research-workbench").exists()

    # (a) Unmounted mount point (directory does not exist)
    with pytest.raises(LocalStoreError) as exc_missing:
        LocalDataStore(target_root, require_workdisk=True).initialize()
    assert exc_missing.value.code == "aborted_workdisk"
    assert exc_missing.value.status_code == 503
    _assert_no_side_effects()

    # (b) Existing directory that is NOT an OS mount point
    fake_mount.mkdir(parents=True)
    monkeypatch.setattr(os.path, "ismount", lambda _p: False)
    with pytest.raises(LocalStoreError) as exc_unmounted:
        LocalDataStore(target_root, require_workdisk=True).initialize()
    assert exc_unmounted.value.code == "aborted_workdisk"
    assert exc_unmounted.value.status_code == 503
    _assert_no_side_effects()

    # Simulate mounted point for subsequent checks
    monkeypatch.setattr(os.path, "ismount", lambda p: str(p) == str(fake_mount))

    # (c) Missing /usr/sbin/diskutil when require_workdisk=True
    def _missing_diskutil(*_args, **_kwargs):
        raise FileNotFoundError("diskutil missing")

    monkeypatch.setattr(subprocess, "run", _missing_diskutil)
    with pytest.raises(LocalStoreError) as exc_nodiskutil:
        LocalDataStore(target_root, require_workdisk=True).initialize()
    assert exc_nodiskutil.value.code == "aborted_workdisk"
    assert "diskutil_unavailable" in exc_nodiskutil.value.message
    _assert_no_side_effects()

    # (d) Wrong Volume UUID
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: _plist_proc(
            "11111111-2222-3333-4444-555555555555", "apfs", str(fake_mount)
        ),
    )
    clear_workdisk_cache()
    with pytest.raises(LocalStoreError) as exc_uuid:
        LocalDataStore(target_root, require_workdisk=True).initialize()
    assert exc_uuid.value.code == "aborted_workdisk"
    assert "workdisk_uuid_mismatch" in exc_uuid.value.message
    _assert_no_side_effects()

    # (e) Non-APFS filesystem
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: _plist_proc(WORKDISK_UUID, "exfat", str(fake_mount)),
    )
    clear_workdisk_cache()
    with pytest.raises(LocalStoreError) as exc_fs:
        LocalDataStore(target_root, require_workdisk=True).initialize()
    assert exc_fs.value.code == "aborted_workdisk"
    assert "workdisk_filesystem_not_apfs" in exc_fs.value.message
    _assert_no_side_effects()

    # (f) Symlinked parent/root path refused
    real_data_dir = fake_mount / "RealData"
    real_data_dir.mkdir()
    sym_data_dir = fake_mount / "SymData"
    sym_data_dir.symlink_to(real_data_dir, target_is_directory=True)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: _plist_proc(WORKDISK_UUID, "apfs", str(fake_mount)),
    )
    clear_workdisk_cache()
    with pytest.raises(LocalStoreError) as exc_symlink_parent:
        LocalDataStore(sym_data_dir / "market-data", require_workdisk=True).initialize()
    assert exc_symlink_parent.value.code == "aborted_workdisk"
    assert "symlink_not_allowed" in exc_symlink_parent.value.message
    assert not (real_data_dir / "market-data").exists()
    _assert_no_side_effects()

    sym_root = fake_mount / "sym-root"
    sym_root.symlink_to(real_data_dir, target_is_directory=True)
    with pytest.raises(LocalStoreError) as exc_symlink_root:
        verify_workdisk_root(sym_root, require_workdisk=True, min_free_bytes=1024)
    assert exc_symlink_root.value.code == "aborted_workdisk"
    assert "symlink_not_allowed" in exc_symlink_root.value.message
    _assert_no_side_effects()

    # (g) Low free space aborted_workdisk on both initialize() and commit_batch()
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _p: _DiskUsage(total=10 * 1024**3, used=9 * 1024**3, free=512 * 1024**2),
    )
    clear_workdisk_cache()
    with pytest.raises(LocalStoreError) as exc_low:
        LocalDataStore(target_root, require_workdisk=True).initialize()
    assert exc_low.value.code == "aborted_workdisk"
    assert "insufficient_free_space" in exc_low.value.message
    _assert_no_side_effects()

    # Also verify commit_batch refuses when free space drops below threshold after initialization
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _p: _DiskUsage(total=100 * 1024**3, used=10 * 1024**3, free=90 * 1024**3),
    )
    clear_workdisk_cache()
    store = LocalDataStore(target_root, require_workdisk=True)
    status = store.initialize()
    assert status.verified is True
    assert status.is_workdisk_required is True
    assert status.volume_uuid == WORKDISK_UUID

    # Drop free space below 2 GiB before commit
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _p: _DiskUsage(total=100 * 1024**3, used=99 * 1024**3, free=256 * 1024**2),
    )
    clear_workdisk_cache()
    raw_hash, payloads = _raw_bundle(b'{"symbol":"600519.SH"}')
    spec = _spec(
        "market_quotes_indices.stock_daily.none",
        category="market_quotes_indices",
        table_name="bars_daily",
    )
    rec = LocalRecord(
        dataset_id=spec.dataset_id,
        table_name="bars_daily",
        source="akshare",
        upstream_id="akshare:daily",
        raw_hash=raw_hash,
        ingested_at=datetime(2026, 12, 2, 8, 0, tzinfo=UTC),
        fields={"symbol": "600519.SH", "trade_date": "2026-12-01", "close": 1500.0},
    )
    with pytest.raises(LocalStoreError) as exc_commit_low:
        store.commit_batch(spec, [rec], payloads, scope_key="600519.SH", source="akshare")
    assert exc_commit_low.value.code == "aborted_workdisk"
    assert not (store.partitions_dir / "market_bars" / "daily" / "stock_2026.sqlite3").exists()
    assert not (fake_home / ".research-workbench").exists()


# ---------------------------------------------------------------------------
# 3. 4-Category Write/Read Roundtrip & Source/Time/Metadata Fidelity (R2)
# ---------------------------------------------------------------------------


def test_acceptance_r2_four_category_roundtrip_and_pit_metadata(tmp_path):
    """Write & read all 4 categories (9 tables), verifying metadata, zlib originals, and PIT."""
    store = LocalDataStore(tmp_path / "market-data", require_workdisk=False, min_free_bytes=1024)
    init_status = store.initialize()
    assert init_status.verified is True

    ingested_utc = datetime(2026, 12, 2, 9, 30, tzinfo=UTC)

    def _assert_original_zlib(raw_hash: str, expected_bytes: bytes) -> None:
        orig_path = store.root / "originals" / raw_hash[:2] / f"{raw_hash}.zlib"
        assert orig_path.is_file()
        assert zlib.decompress(orig_path.read_bytes()) == expected_bytes

    # --- Category 1: Quotes (bars_daily [none + qfq separated], bars_minute, adjustment_factors) ---
    daily_raw_bytes = b'{"symbol":"600519.SH","trade_date":"2026-12-01","close":1512.0}'
    daily_hash, daily_payloads = _raw_bundle(daily_raw_bytes)
    daily_none_spec = _spec(
        "market_quotes_indices.stock_daily.none",
        category="market_quotes_indices",
        table_name="bars_daily",
        default_source="akshare",
        adjustment="none",
        units_json={"price": "CNY", "volume": "share", "amount": "CNY"},
        basis="vendor_native",
    )
    daily_qfq_spec = _spec(
        "market_quotes_indices.stock_daily.qfq",
        category="market_quotes_indices",
        table_name="bars_daily",
        default_source="akshare",
        adjustment="qfq",
        units_json={"price": "CNY", "volume": "share", "amount": "CNY"},
        basis="vendor_native",
    )
    rec_daily_none = LocalRecord(
        dataset_id=daily_none_spec.dataset_id,
        table_name="bars_daily",
        source="akshare",
        upstream_id="akshare:stock_zh_a_hist",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        units_json=daily_none_spec.units_json,
        basis="vendor_native",
        available_at=None,
        historical_pit_verified=0,
        fields={
            "symbol": "600519.SH",
            "trade_date": "2026-12-01",
            "adjustment": "none",
            "asset_type": "stock",
            "open": 1500.0,
            "high": 1518.0,
            "low": 1498.0,
            "close": 1512.0,
            "volume": 32100.0,
            "amount": 48535200.0,
            "turnover_rate_pct": 0.25,
        },
    )
    rec_daily_qfq = LocalRecord(
        dataset_id=daily_qfq_spec.dataset_id,
        table_name="bars_daily",
        source="akshare",
        upstream_id="akshare:stock_zh_a_hist_qfq",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        units_json=daily_qfq_spec.units_json,
        basis="vendor_native",
        available_at=None,
        historical_pit_verified=0,
        fields={
            "symbol": "600519.SH",
            "trade_date": "2026-12-01",
            "adjustment": "qfq",
            "asset_type": "stock",
            "open": 1500.0,
            "high": 1518.0,
            "low": 1498.0,
            "close": 1511.5,
            "volume": 32100.0,
            "amount": 48535200.0,
        },
    )
    store.commit_batch(
        daily_none_spec, [rec_daily_none], daily_payloads, scope_key="600519.SH", source="akshare"
    )
    store.commit_batch(
        daily_qfq_spec, [rec_daily_qfq], daily_payloads, scope_key="600519.SH", source="akshare"
    )
    _assert_original_zlib(daily_hash, daily_raw_bytes)

    read_none = store.query_records(daily_none_spec.dataset_id, symbol="600519.SH")
    read_qfq = store.query_records(daily_qfq_spec.dataset_id, symbol="600519.SH")
    assert read_none.total_count == 1
    assert read_qfq.total_count == 1
    row_none = read_none.records[0]
    assert row_none["source"] == "akshare"
    assert json.loads(row_none["units_json"]) == {
        "amount": "CNY",
        "price": "CNY",
        "volume": "share",
    }
    assert row_none["basis"] == "vendor_native"
    assert row_none["trade_date"] == "2026-12-01"
    assert row_none["available_at"] is None
    assert row_none["ingested_at"] == ingested_utc.isoformat()
    assert row_none["raw_hash"] == daily_hash
    assert row_none["record_hash"] == rec_daily_none.record_hash
    assert row_none["close"] == pytest.approx(1512.0)
    assert read_qfq.records[0]["close"] == pytest.approx(1511.5)

    # bars_minute (1m)
    min_raw = b'{"symbol":"600519.SH","bar_ts":"2026-12-01T09:31:00+08:00","close":1501.0}'
    min_hash, min_payloads = _raw_bundle(min_raw)
    min_spec = _spec(
        "market_quotes_indices.stock_minute.1m.none",
        category="market_quotes_indices",
        table_name="bars_minute",
        cadence="minute",
        default_source="akshare_minute",
        frequency="1m",
        units_json={"price": "CNY", "volume": "share"},
        partition_strategy="bars_minute:month",
    )
    min_rec = LocalRecord(
        dataset_id=min_spec.dataset_id,
        table_name="bars_minute",
        source="akshare_minute",
        upstream_id="akshare:stock_zh_a_hist_min_em",
        raw_hash=min_hash,
        ingested_at=ingested_utc,
        units_json=min_spec.units_json,
        basis="vendor_native",
        fields={
            "symbol": "600519.SH",
            "bar_ts": "2026-12-01T09:31:00+08:00",
            "cycle": "1m",
            "adjustment": "none",
            "open": 1500.0,
            "high": 1502.0,
            "low": 1499.5,
            "close": 1501.0,
            "volume": 1200.0,
            "amount": 1801200.0,
            "vwap": 1501.0,
        },
    )
    store.commit_batch(
        min_spec, [min_rec], min_payloads, scope_key="600519.SH", source="akshare_minute"
    )
    min_read = store.query_records(min_spec.dataset_id, symbol="600519.SH")
    assert min_read.total_count == 1
    assert min_read.records[0]["trade_date"] == "2026-12-01"
    assert min_read.records[0]["bar_ts"] == "2026-12-01T01:31:00+00:00"
    assert min_read.records[0]["vwap"] == pytest.approx(1501.0)

    # adjustment_factors
    adj_spec = _spec(
        "market_quotes_indices.adjustment_factors",
        category="market_quotes_indices",
        table_name="adjustment_factors",
        adjustment="na",
        units_json={"factor": "multiplier"},
        basis="derived_reference",
        partition_strategy="adjustment_factors:year",
    )
    adj_rec = LocalRecord(
        dataset_id=adj_spec.dataset_id,
        table_name="adjustment_factors",
        source="akshare",
        upstream_id="akshare:adj_factor",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        units_json=adj_spec.units_json,
        basis="derived_reference",
        fields={
            "symbol": "600519.SH",
            "trade_date": "2026-12-01",
            "factor_contract": "hfq_v1",
            "listing_date": "2001-08-27",
            "factor": 8.51,
            "definition_sha256": sha256_hex(b"hfq_v1"),
        },
    )
    store.commit_batch(adj_spec, [adj_rec], daily_payloads, scope_key="600519.SH", source="akshare")
    adj_read = store.query_records(adj_spec.dataset_id, symbol="600519.SH")
    assert adj_read.total_count == 1
    assert adj_read.records[0]["factor"] == pytest.approx(8.51)
    assert adj_read.records[0]["basis"] == "derived_reference"

    # --- Category 2: Index / ETF / Market Snapshots / Trading Calendar ---
    etf_spec = _spec(
        "market_quotes_indices.etf_daily.none",
        category="market_quotes_indices",
        table_name="bars_daily",
        units_json={"price": "CNY", "volume": "share"},
    )
    idx_spec = _spec(
        "market_quotes_indices.index_daily.none",
        category="market_quotes_indices",
        table_name="bars_daily",
        units_json={"price": "points"},
    )
    etf_rec = LocalRecord(
        dataset_id=etf_spec.dataset_id,
        table_name="bars_daily",
        source="akshare",
        upstream_id="akshare:fund_etf_hist_em",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        units_json=etf_spec.units_json,
        basis="vendor_native",
        fields={
            "symbol": "510300.SH",
            "trade_date": "2026-12-01",
            "adjustment": "none",
            "asset_type": "etf",
            "close": 3.95,
            "volume": 900000.0,
        },
    )
    idx_rec = LocalRecord(
        dataset_id=idx_spec.dataset_id,
        table_name="bars_daily",
        source="akshare",
        upstream_id="akshare:stock_zh_index_daily_em",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        units_json=idx_spec.units_json,
        basis="vendor_native",
        fields={
            "symbol": "000300.SH",
            "trade_date": "2026-12-01",
            "adjustment": "none",
            "asset_type": "index",
            "close": 3912.45,
        },
    )
    store.commit_batch(etf_spec, [etf_rec], daily_payloads, scope_key="510300.SH", source="akshare")
    store.commit_batch(idx_spec, [idx_rec], daily_payloads, scope_key="000300.SH", source="akshare")
    assert store.query_records(etf_spec.dataset_id, symbol="510300.SH").records[0]["close"] == 3.95
    assert (
        store.query_records(idx_spec.dataset_id, symbol="000300.SH").records[0]["close"] == 3912.45
    )

    snap_spec = _spec(
        "market_quotes_indices.market_snapshots",
        category="market_quotes_indices",
        table_name="market_snapshots",
        default_source="local_cache",
        adjustment="na",
        basis="first_observed",
        partition_strategy="market_snapshots:year",
    )
    snap_rec = LocalRecord(
        dataset_id=snap_spec.dataset_id,
        table_name="market_snapshots",
        source="local_cache",
        upstream_id="market-cache/indices.json",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        basis="first_observed",
        fields={
            "snapshot_key": "indices",
            "business_date": "2026-12-01",
            "item_key": "000300.SH",
            "snapshot_id": "snap-20261201",
            "payload_json": {"pct_chg": 0.82},
        },
    )
    store.commit_batch(
        snap_spec, [snap_rec], daily_payloads, scope_key="indices", source="local_cache"
    )
    snap_read = store.query_records(snap_spec.dataset_id, symbol="indices")
    assert snap_read.total_count == 1
    assert json.loads(snap_read.records[0]["payload_json"]) == {"pct_chg": 0.82}

    cal_spec = _spec(
        "market_quotes_indices.trading_calendar",
        category="market_quotes_indices",
        table_name="trading_calendar",
        adjustment="na",
        basis="official_release",
        partition_strategy="trading_calendar:year",
    )
    cal_rec = LocalRecord(
        dataset_id=cal_spec.dataset_id,
        table_name="trading_calendar",
        source="akshare",
        upstream_id="akshare:tool_trade_date_hist_sina",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        basis="official_release",
        available_at=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
        historical_pit_verified=1,
        fields={"market": "CN", "trade_date": "2026-12-01", "is_trading_day": 1},
    )
    store.commit_batch(cal_spec, [cal_rec], daily_payloads, scope_key="CN", source="akshare")
    cal_read = store.query_records(cal_spec.dataset_id, symbol="CN")
    assert cal_read.total_count == 1
    assert cal_read.records[0]["is_trading_day"] == 1

    # --- Category 3: Financials / Funds / Macro & EDB (including PIT & BEA archive) ---
    fin_spec = _spec(
        "financials_fundamentals.quarterly_profitability",
        category="financials_fundamentals",
        table_name="financial_records",
        cadence="quarterly",
        default_source="baostock",
        adjustment="na",
        frequency="quarterly",
        units_json={"roeAvg": "ratio"},
        basis="first_observed",
        partition_strategy="financial_records:year",
    )
    fin_rec = LocalRecord(
        dataset_id=fin_spec.dataset_id,
        table_name="financial_records",
        source="baostock",
        upstream_id="baostock:query_profit_data",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        units_json=fin_spec.units_json,
        basis="first_observed",
        fields={
            "symbol": "600519.SH",
            "report_period": "2026-09-30",
            "statement": "profitability",
            "metric": "roeAvg",
            "business_date": "2026-09-30",
            "value_num": 0.245,
            "currency": "CNY",
            "scale": "ratio",
            "accounting_standard": "CAS",
            "consolidation": "consolidated",
            "pub_date": "2026-10-28",
        },
    )
    store.commit_batch(
        fin_spec, [fin_rec], daily_payloads, scope_key="600519.SH", source="baostock"
    )
    fin_read = store.query_records(fin_spec.dataset_id, symbol="600519.SH")
    assert fin_read.total_count == 1
    assert fin_read.records[0]["value_num"] == pytest.approx(0.245)
    assert fin_read.records[0]["pub_date"] == "2026-10-28"

    fund_spec = _spec(
        "financials_fundamentals.fund_nav",
        category="financials_fundamentals",
        table_name="fund_records",
        default_source="eastmoney_fund",
        adjustment="na",
        units_json={"unit_nav": "CNY"},
        basis="vendor_native",
        partition_strategy="fund_records:year",
    )
    fund_rec = LocalRecord(
        dataset_id=fund_spec.dataset_id,
        table_name="fund_records",
        source="eastmoney_fund",
        upstream_id="em_fund:nav",
        raw_hash=daily_hash,
        ingested_at=ingested_utc,
        units_json=fund_spec.units_json,
        basis="vendor_native",
        fields={
            "fund_code": "110011",
            "record_type": "nav",
            "business_date": "2026-12-01",
            "item_key": "110011:2026-12-01",
            "payload_json": {"unit_nav": 2.415, "acc_nav": 5.12},
        },
    )
    store.commit_batch(
        fund_spec, [fund_rec], daily_payloads, scope_key="110011", source="eastmoney_fund"
    )
    fund_read = store.query_records(fund_spec.dataset_id, symbol="110011")
    assert fund_read.total_count == 1
    assert json.loads(fund_read.records[0]["payload_json"])["unit_nav"] == pytest.approx(2.415)

    # Macro EDB: (a) first_observed series with unknown available_at must NOT fabricate PIT
    edb_raw = b'{"series":"DFF","date":"2026-12-01","value":4.58}'
    edb_hash, edb_payloads = _raw_bundle(edb_raw)
    edb_spec = _spec(
        "macro_edb.fred",
        category="macro_edb",
        table_name="macro_series",
        default_source="ext_fred",
        adjustment="na",
        units_json={"value": "percent"},
        basis="first_observed",
        partition_strategy="macro_series:single",
    )
    edb_rec = LocalRecord(
        dataset_id=edb_spec.dataset_id,
        table_name="macro_series",
        source="ext_fred",
        upstream_id="fred:DFF",
        raw_hash=edb_hash,
        ingested_at=ingested_utc,
        units_json=edb_spec.units_json,
        basis="first_observed",
        available_at=None,
        historical_pit_verified=0,
        fields={
            "series_key": "DFF",
            "reference_period": "2026-12-01",
            "release_version": "v1",
            "business_date": "2026-12-01",
            "value_num": 4.58,
            "frequency": "daily",
        },
    )
    store.commit_batch(edb_spec, [edb_rec], edb_payloads, scope_key="DFF", source="ext_fred")
    _assert_original_zlib(edb_hash, edb_raw)

    edb_unfiltered = store.query_records(edb_spec.dataset_id, symbol="DFF")
    assert edb_unfiltered.total_count == 1
    assert edb_unfiltered.unknown_available_at_count == 1
    assert edb_unfiltered.pit_complete is False
    assert edb_unfiltered.records[0]["available_at"] is None
    assert edb_unfiltered.records[0]["business_date"] == "2026-12-01"
    assert edb_unfiltered.records[0]["ingested_at"] == ingested_utc.isoformat()

    # When as_of is enforced, first_observed rows lacking available_at must NOT be returned
    edb_pit = store.query_records(
        edb_spec.dataset_id,
        symbol="DFF",
        as_of=ingested_utc + timedelta(days=1),
    )
    assert edb_pit.total_count == 0

    # Macro EDB: (b) bea_archive official_archived_release PIT revisions & window bounds
    bea_raw = b"BEA24-33/BEA24-38 official releases"
    bea_hash, bea_payloads = _raw_bundle(bea_raw)
    bea_spec = _spec(
        "macro_edb.bea_archive",
        category="macro_edb",
        table_name="macro_series",
        cadence="on_demand",
        default_source="bea_archive",
        adjustment="na",
        frequency="quarterly",
        units_json={"value": "percent_qoq_saar"},
        basis="official_archived_release",
        partition_strategy="macro_series:single",
    )
    bea_v1 = LocalRecord(
        dataset_id=bea_spec.dataset_id,
        table_name="macro_series",
        source="bea_archive",
        upstream_id="bea_official_release_archive",
        raw_hash=bea_hash,
        ingested_at=ingested_utc,
        units_json=bea_spec.units_json,
        basis="official_archived_release",
        available_at=BEA_ARCHIVE_START_UTC,
        historical_pit_verified=1,
        fields={
            "series_key": BEA_ARCHIVE_SERIES,
            "reference_period": "2024-06-30",
            "release_version": "BEA24-33",
            "business_date": "2024-06-30",
            "value_num": 2.8,
        },
    )
    bea_v2 = LocalRecord(
        dataset_id=bea_spec.dataset_id,
        table_name="macro_series",
        source="bea_archive",
        upstream_id="bea_official_release_archive",
        raw_hash=bea_hash,
        ingested_at=ingested_utc,
        units_json=bea_spec.units_json,
        basis="official_archived_release",
        available_at=datetime(2024, 8, 29, 12, 30, tzinfo=UTC),
        historical_pit_verified=1,
        fields={
            "series_key": BEA_ARCHIVE_SERIES,
            "reference_period": "2024-06-30",
            "release_version": "BEA24-38",
            "business_date": "2024-06-30",
            "value_num": 3.0,
        },
    )
    store.commit_batch(
        bea_spec, [bea_v1, bea_v2], bea_payloads, scope_key=BEA_ARCHIVE_SERIES, source="bea_archive"
    )

    assert (
        store.query_records(
            bea_spec.dataset_id,
            symbol=BEA_ARCHIVE_SERIES,
            as_of=BEA_ARCHIVE_START_UTC - timedelta(seconds=1),
        ).total_count
        == 0
    )
    pit_v1 = store.query_records(
        bea_spec.dataset_id,
        symbol=BEA_ARCHIVE_SERIES,
        as_of=datetime(2024, 8, 1, 0, 0, tzinfo=UTC),
    )
    assert pit_v1.total_count == 1
    assert pit_v1.pit_complete is True
    assert pit_v1.records[0]["value_num"] == pytest.approx(2.8)
    assert pit_v1.records[0]["release_version"] == "BEA24-33"

    pit_v2 = store.query_records(
        bea_spec.dataset_id,
        symbol=BEA_ARCHIVE_SERIES,
        as_of=BEA_ARCHIVE_END_EXCLUSIVE_UTC - timedelta(seconds=1),
    )
    assert pit_v2.total_count == 1
    assert pit_v2.records[0]["value_num"] == pytest.approx(3.0)
    assert pit_v2.records[0]["release_version"] == "BEA24-38"

    assert (
        store.query_records(
            bea_spec.dataset_id,
            symbol=BEA_ARCHIVE_SERIES,
            as_of=BEA_ARCHIVE_END_EXCLUSIVE_UTC,
        ).total_count
        == 0
    )

    # --- Category 4: News / Text / KB (text_items + zlib compression check) ---
    body_text = "贵州茅台发布2026年三季度业绩快报，营收稳健增长。" * 40
    news_raw = json.dumps({"id": "cls-8899", "body": body_text}, ensure_ascii=False).encode("utf-8")
    news_hash, news_payloads = _raw_bundle(news_raw)
    text_spec = _spec(
        "news_text_kb.news_telegraph",
        category="news_text_kb",
        table_name="text_items",
        cadence="minute",
        default_source="cls",
        adjustment="na",
        frequency="irregular",
        basis="official_release",
        partition_strategy="text_items:year",
    )
    pub_at = datetime(2026, 12, 1, 1, 15, tzinfo=UTC)
    text_rec = LocalRecord(
        dataset_id=text_spec.dataset_id,
        table_name="text_items",
        source="cls",
        upstream_id="cls:telegraph",
        raw_hash=news_hash,
        ingested_at=ingested_utc,
        basis="official_release",
        available_at=pub_at,
        historical_pit_verified=1,
        fields={
            "item_id": "cls-8899",
            "category": "news",
            "symbol": "600519.SH",
            "title": "贵州茅台三季报点评",
            "publisher": "财联社",
            "url": "https://www.cls.cn/detail/8899",
            "business_date": "2026-12-01",
            "published_at": pub_at,
            "summary": "营收稳健增长",
            "body_text": body_text,
            "metadata_json": {"channel": "telegraph"},
        },
    )
    text_res = store.commit_batch(
        text_spec, [text_rec], news_payloads, scope_key="600519.SH", source="cls"
    )
    assert text_res.inserted == 1
    _assert_original_zlib(news_hash, news_raw)

    # Verify partition SQLite actually stores compressed BLOB smaller than UTF-8 body
    text_db = store.partitions_dir / "text_kb" / "text_kb_2026.sqlite3"
    assert text_db.is_file()
    with sqlite3.connect(f"file:{text_db}?mode=ro", uri=True) as conn:
        blob_row = conn.execute(
            "SELECT body_zlib, content_hash FROM text_items WHERE item_id = ?",
            ("cls-8899",),
        ).fetchone()
    assert blob_row is not None
    raw_utf8 = body_text.encode("utf-8")
    assert isinstance(blob_row[0], bytes)
    assert len(blob_row[0]) < len(raw_utf8)
    assert zlib.decompress(blob_row[0]).decode("utf-8") == body_text
    assert blob_row[1] == sha256_hex(raw_utf8)

    text_read = store.query_records(text_spec.dataset_id, symbol="600519.SH", as_of=pub_at)
    assert text_read.total_count == 1
    assert text_read.pit_complete is True
    assert text_read.records[0]["body_text"] == body_text
    assert text_read.records[0]["source"] == "cls"
    assert text_read.records[0]["raw_hash"] == news_hash


# ---------------------------------------------------------------------------
# 4. Idempotency, Gap Detection & Crash Safety (R3)
# ---------------------------------------------------------------------------


def test_acceptance_r3_idempotency_gap_detection_and_crash_safety(tmp_path, monkeypatch):
    """Verify idempotent re-commit, source-isolated gap tracking, and crash rollback safety."""
    store = LocalDataStore(tmp_path / "market-data", require_workdisk=False, min_free_bytes=1024)
    store.initialize()

    spec = _spec(
        "market_quotes_indices.stock_daily.none",
        category="market_quotes_indices",
        table_name="bars_daily",
        default_source="akshare",
        units_json={"price": "CNY"},
    )
    raw_bytes_1 = b'{"batch":1,"symbol":"000001.SZ"}'
    raw_hash_1, payloads_1 = _raw_bundle(raw_bytes_1)
    t1 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)

    def _bar(source: str, trade_date: str, close: float, ingested_at: datetime) -> LocalRecord:
        return LocalRecord(
            dataset_id=spec.dataset_id,
            table_name="bars_daily",
            source=source,
            upstream_id=f"{source}:daily",
            raw_hash=raw_hash_1,
            ingested_at=ingested_at,
            units_json=spec.units_json,
            basis="vendor_native",
            fields={
                "symbol": "000001.SZ",
                "trade_date": trade_date,
                "adjustment": "none",
                "asset_type": "stock",
                "close": close,
            },
        )

    # 1. Double commit of identical batch -> 0 new rows, identical digest/count, watermark unchanged
    b1 = [_bar("akshare", "2026-12-01", 11.20, t1), _bar("akshare", "2026-12-03", 11.45, t1)]
    res_first = store.commit_batch(spec, b1, payloads_1, scope_key="000001.SZ", source="akshare")
    assert res_first.inserted == 2
    assert res_first.updated == 0
    assert res_first.unchanged == 0
    assert res_first.status == "succeeded"
    assert res_first.watermark_date == "2026-12-03"

    first_read = store.query_records(spec.dataset_id, symbol="000001.SZ", source="akshare")
    first_hashes = [r["record_hash"] for r in first_read.records]
    wm_first = store.get_watermark(spec.dataset_id, "000001.SZ", "akshare")
    assert wm_first is not None and wm_first["record_count"] == 2

    b1_repeat = [
        _bar("akshare", "2026-12-01", 11.20, t2),
        _bar("akshare", "2026-12-03", 11.45, t2),
    ]
    res_second = store.commit_batch(
        spec, b1_repeat, payloads_1, scope_key="000001.SZ", source="akshare"
    )
    assert res_second.inserted == 0
    assert res_second.updated == 0
    assert res_second.unchanged == 2
    assert res_second.status == "unchanged"

    second_read = store.query_records(spec.dataset_id, symbol="000001.SZ", source="akshare")
    assert second_read.total_count == 2
    assert [r["record_hash"] for r in second_read.records] == first_hashes
    wm_second = store.get_watermark(spec.dataset_id, "000001.SZ", "akshare")
    assert wm_second is not None and wm_second["record_count"] == 2

    # 2. Source-isolated gap detection & backfill resolution
    b_baostock = [
        _bar("baostock", "2026-12-01", 11.20, t1),
        _bar("baostock", "2026-12-02", 11.30, t1),
    ]
    store.commit_batch(spec, b_baostock, payloads_1, scope_key="000001.SZ", source="baostock")

    expected_days = [
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
        date(2026, 12, 4),
    ]
    gap_ak = store.detect_gaps(spec.dataset_id, "000001.SZ", expected_days, source="akshare")
    gap_bs = store.detect_gaps(spec.dataset_id, "000001.SZ", expected_days, source="baostock")
    assert gap_ak.missing_dates == ("2026-12-02", "2026-12-04")
    assert gap_bs.missing_dates == ("2026-12-03", "2026-12-04")

    # Backfill 2026-12-02 for akshare -> resolves only akshare's 12-02 gap
    store.commit_batch(
        spec,
        [_bar("akshare", "2026-12-02", 11.31, t2)],
        payloads_1,
        scope_key="000001.SZ",
        source="akshare",
    )
    assert [
        g["missing_date"]
        for g in store.list_open_gaps(spec.dataset_id, scope_key="000001.SZ", source="akshare")
    ] == ["2026-12-04"]
    assert [
        g["missing_date"]
        for g in store.list_open_gaps(spec.dataset_id, scope_key="000001.SZ", source="baostock")
    ] == ["2026-12-03", "2026-12-04"]

    # 3. Crash safety: simulated mid-partition write failure preserves prior rows & watermark
    pre_crash_read = store.query_records(spec.dataset_id, symbol="000001.SZ", source="akshare")
    assert pre_crash_read.total_count == 3
    pre_crash_wm = store.get_watermark(spec.dataset_id, "000001.SZ", "akshare")
    assert pre_crash_wm is not None
    assert pre_crash_wm["watermark_date"] == "2026-12-03"
    assert pre_crash_wm["record_count"] == 3

    orig_upsert = store._upsert_partition_record
    calls = 0

    def _crash_on_second(conn, rec):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise sqlite3.OperationalError("simulated I/O failure during partition commit")
        return orig_upsert(conn, rec)

    monkeypatch.setattr(store, "_upsert_partition_record", _crash_on_second)
    with pytest.raises(sqlite3.OperationalError, match="simulated I/O failure"):
        store.commit_batch(
            spec,
            [
                _bar("akshare", "2026-12-04", 11.50, t2),
                _bar("akshare", "2026-12-07", 11.60, t2),
            ],
            payloads_1,
            scope_key="000001.SZ",
            source="akshare",
        )

    # Prior committed records must be completely intact, 0 partial rows, watermark unadvanced
    post_crash_read = store.query_records(spec.dataset_id, symbol="000001.SZ", source="akshare")
    assert post_crash_read.total_count == 3
    assert [r["trade_date"] for r in post_crash_read.records] == [
        "2026-12-01",
        "2026-12-02",
        "2026-12-03",
    ]
    post_crash_wm = store.get_watermark(spec.dataset_id, "000001.SZ", "akshare")
    assert post_crash_wm is not None
    assert post_crash_wm["watermark_date"] == "2026-12-03"
    assert post_crash_wm["record_count"] == 3
    assert list(store.staging_dir.iterdir()) == []


# ---------------------------------------------------------------------------
# Phase 2 Acceptance Tests: R2 Multi-Category Ingestion & R3 Incremental Sync
# ---------------------------------------------------------------------------


def _make_sample_bar_record(
    spec: DatasetSyncSpec,
    symbol: str,
    trade_date: str,
    *,
    source: str,
    close: float,
    ingested_at: datetime,
) -> tuple[LocalRecord, dict[str, bytes]]:
    raw_bytes = json.dumps(
        {
            "dataset_id": spec.dataset_id,
            "symbol": symbol,
            "trade_date": trade_date,
            "close": close,
            "adjustment": spec.adjustment,
        },
        sort_keys=True,
    ).encode("utf-8")
    raw_hash, payloads = _raw_bundle(raw_bytes)
    asset_type = (
        "etf"
        if "etf_" in spec.dataset_id
        else ("index" if "index_" in spec.dataset_id else "stock")
    )
    rec = LocalRecord(
        dataset_id=spec.dataset_id,
        table_name="bars_daily",
        source=source,
        upstream_id=f"{source}:{spec.dataset_id}",
        raw_hash=raw_hash,
        ingested_at=ingested_at,
        units_json=spec.units_json,
        basis=spec.basis,
        available_at=None,
        historical_pit_verified=0,
        fields={
            "symbol": symbol,
            "trade_date": trade_date,
            "adjustment": spec.adjustment,
            "asset_type": asset_type,
            "open": close - 2.0,
            "high": close + 3.0,
            "low": close - 4.0,
            "close": close,
            "volume": 25000.0,
            "amount": close * 25000.0,
            "turnover_rate_pct": 0.18,
        },
    )
    return rec, payloads


@pytest.mark.asyncio
async def test_acceptance_r2_sync_engine_multicategory_minute_and_units(tmp_path, monkeypatch):
    """Multi-category sync via LocalSyncEngine + akshare_minute vs tinysoft blocked_dependency."""
    store = LocalDataStore(tmp_path / "market-data", require_workdisk=False, min_free_bytes=1024)
    store.initialize()
    ingested_at = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)

    # 1. Verify tinysoft minute adapter fails closed as skipped_unconfigured/blocked_dependency without cjpy
    orig_find_spec = il_util.find_spec

    def _hide_cjpy(name: str, *args, **kwargs):
        if name == "cjpy":
            return None
        return orig_find_spec(name, *args, **kwargs)

    monkeypatch.setattr(il_util, "find_spec", _hide_cjpy)
    tinysoft_outcome = await ingest_dataset(
        DATASET_REGISTRY["market_quotes_indices.stock_minute.1m.none"],
        source="tinysoft",
        items=["600519.SH"],
        start_date="2026-12-01",
        end_date="2026-12-01",
    )
    assert tinysoft_outcome.status == "skipped_unconfigured"
    assert tinysoft_outcome.error_code == "blocked_dependency"
    monkeypatch.undo()

    # 2. Verify akshare_minute adapter produces bars_minute with CNY/provider_defined units & Shanghai trade_date
    class _FakeAKMinuteSDK:
        def stock_zh_a_hist_min_em(self, symbol, start_date, end_date, period, adjust):
            return pd.DataFrame(
                [
                    {
                        "时间": "2026-12-01 09:31:00",
                        "开盘": 1500.0,
                        "收盘": 1503.5,
                        "最高": 1504.0,
                        "最低": 1499.0,
                        "成交量": 450.0,
                        "成交额": 676575.0,
                        "均价": 1503.5,
                    }
                ]
            )

    ak_min_out = await ingest_dataset(
        DATASET_REGISTRY["market_quotes_indices.stock_minute.1m.none"],
        source="akshare_minute",
        items=["600519.SH"],
        start_date="2026-12-01",
        end_date="2026-12-01",
        ak_sdk=_FakeAKMinuteSDK(),
        clock=lambda: ingested_at,
    )
    assert ak_min_out.status == "succeeded"
    assert len(ak_min_out.records) == 1
    assert ak_min_out.records[0].source == "akshare_minute"
    assert ak_min_out.records[0].fields["trade_date"] == "2026-12-01"
    assert ak_min_out.records[0].available_at is None
    assert ak_min_out.records[0].ingested_at == ingested_at.isoformat()

    # 3. Full 4-category sync through LocalSyncEngine across representative datasets
    def _multi_category_ingest(spec, *, source, items, start_date, end_date):
        raw_bytes = json.dumps(
            {"dataset_id": spec.dataset_id, "source": source, "items": list(items)},
            sort_keys=True,
        ).encode("utf-8")
        raw_hash, payloads = _raw_bundle(raw_bytes)
        sym = items[0]

        if spec.table_name == "bars_daily":
            rec, p = _make_sample_bar_record(
                spec,
                sym,
                "2026-12-01",
                source=source,
                close=1510.0 if spec.adjustment == "none" else 1509.2,
                ingested_at=ingested_at,
            )
            return IngestOutcome(status="succeeded", records=[rec], raw_payloads=p, scope_key=sym)

        if spec.table_name == "bars_minute":
            return IngestOutcome(
                status="succeeded",
                records=list(ak_min_out.records),
                raw_payloads=dict(ak_min_out.raw_payloads),
                scope_key=sym,
            )

        if spec.table_name == "financial_records":
            rec = LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="financial_records",
                source=source,
                upstream_id=f"{source}:metrics",
                raw_hash=raw_hash,
                ingested_at=ingested_at,
                units_json=spec.units_json,
                basis="first_observed",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "symbol": sym,
                    "report_period": "2026-09-30",
                    "statement": "metrics",
                    "metric": "revenue",
                    "business_date": "2026-09-30",
                    "value_num": 123_456_789.0,
                    "currency": "CNY",
                    "pub_date": "2026-10-28",
                },
            )
            return IngestOutcome(
                status="succeeded", records=[rec], raw_payloads=payloads, scope_key=sym
            )

        if spec.table_name == "fund_records":
            rec = LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="fund_records",
                source=source,
                upstream_id="eastmoney_fund:nav",
                raw_hash=raw_hash,
                ingested_at=ingested_at,
                units_json=spec.units_json,
                basis="vendor_native",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "fund_code": sym,
                    "record_type": "nav",
                    "business_date": "2026-12-01",
                    "item_key": f"{sym}:2026-12-01",
                    "payload_json": {"unit_nav": 3.92, "cumulative_nav": 4.55},
                },
            )
            return IngestOutcome(
                status="succeeded", records=[rec], raw_payloads=payloads, scope_key=sym
            )

        if spec.table_name == "macro_series":
            is_bea = spec.dataset_id == "macro_edb.bea_archive"
            rec = LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="macro_series",
                source=source,
                upstream_id=f"{source}:series",
                raw_hash=raw_hash,
                ingested_at=ingested_at,
                units_json=spec.units_json,
                basis="official_archived_release" if is_bea else "first_observed",
                available_at=BEA_ARCHIVE_START_UTC if is_bea else None,
                historical_pit_verified=1 if is_bea else 0,
                fields={
                    "series_key": BEA_ARCHIVE_SERIES if is_bea else sym,
                    "reference_period": "2024-06-30" if is_bea else "2026-11",
                    "release_version": "BEA24-33" if is_bea else "v1",
                    "business_date": "2024-06-30" if is_bea else "2026-11-30",
                    "value_num": 2.8 if is_bea else 101.5,
                },
            )
            return IngestOutcome(
                status="succeeded", records=[rec], raw_payloads=payloads, scope_key=sym
            )

        rec = LocalRecord(
            dataset_id=spec.dataset_id,
            table_name="text_items",
            source=source,
            upstream_id=f"{source}:telegraph",
            raw_hash=raw_hash,
            ingested_at=ingested_at,
            units_json="{}",
            basis="first_observed",
            available_at=None,
            historical_pit_verified=0,
            fields={
                "item_id": f"{source}:{sym}:1001",
                "category": "news",
                "title": "宏观与行业快讯",
                "publisher": source,
                "business_date": "2026-12-01",
                "published_at": "2026-12-01T08:30:00+00:00",
                "body_text": "正文内容示例",
            },
        )
        return IngestOutcome(
            status="succeeded", records=[rec], raw_payloads=payloads, scope_key="*"
        )

    selected_datasets = [
        "market_quotes_indices.stock_daily.none",
        "market_quotes_indices.stock_daily.qfq",
        "market_quotes_indices.stock_minute.1m.none",
        "market_quotes_indices.etf_daily.none",
        "market_quotes_indices.index_daily.none",
        "financials_fundamentals.financial_statements",
        "financials_fundamentals.fund_nav",
        "macro_edb.cn_macro",
        "macro_edb.bea_archive",
        "news_text_kb.news_telegraph",
    ]
    engine = LocalSyncEngine(store, ingest_fn=_multi_category_ingest, clock=lambda: ingested_at)
    run_res = await engine.sync_all(datasets=selected_datasets, symbols=["600519.SH"])
    assert run_res.status == "succeeded"
    assert run_res.datasets_succeeded == len(selected_datasets)
    assert run_res.records_inserted == len(selected_datasets)

    # Verify source, adjustment convention, units, and business_date vs available_at vs ingested_at
    raw_daily = store.query_records("market_quotes_indices.stock_daily.none", symbol="600519.SH")
    qfq_daily = store.query_records("market_quotes_indices.stock_daily.qfq", symbol="600519.SH")
    assert raw_daily.records[0]["adjustment"] == "none"
    assert qfq_daily.records[0]["adjustment"] == "qfq"
    assert raw_daily.records[0]["close"] != qfq_daily.records[0]["close"]
    assert json.loads(raw_daily.records[0]["units_json"])["price"] == "CNY"
    assert raw_daily.records[0]["available_at"] is None
    assert raw_daily.records[0]["ingested_at"] == ingested_at.isoformat()

    min_rows = store.query_records("market_quotes_indices.stock_minute.1m.none", symbol="600519.SH")
    assert min_rows.total_count == 1
    assert min_rows.records[0]["source"] == "akshare_minute"

    etf_rows = store.query_records("market_quotes_indices.etf_daily.none")
    idx_rows = store.query_records("market_quotes_indices.index_daily.none")
    assert etf_rows.total_count == 1 and etf_rows.records[0]["asset_type"] == "etf"
    assert idx_rows.total_count == 1 and idx_rows.records[0]["asset_type"] == "index"

    fin_rows = store.query_records("financials_fundamentals.financial_statements")
    fund_rows = store.query_records("financials_fundamentals.fund_nav")
    assert fin_rows.records[0]["value_num"] == pytest.approx(123_456_789.0)
    assert json.loads(fund_rows.records[0]["units_json"])["unit_nav"] == "CNY/share"

    cn_macro = store.query_records("macro_edb.cn_macro")
    bea_macro = store.query_records("macro_edb.bea_archive", as_of=BEA_ARCHIVE_START_UTC)
    assert cn_macro.records[0]["available_at"] is None
    assert cn_macro.records[0]["ingested_at"] == ingested_at.isoformat()
    assert bea_macro.pit_complete is True
    assert bea_macro.records[0]["available_at"] == BEA_ARCHIVE_START_UTC.isoformat()

    news_rows = store.query_records("news_text_kb.news_telegraph")
    assert news_rows.total_count == 1
    assert news_rows.records[0]["body_text"] == "正文内容示例"


@pytest.mark.asyncio
async def test_acceptance_r3_incremental_double_run_idempotency_and_backfill(tmp_path):
    """Two consecutive incremental runs are strictly idempotent, plus gap detection and backfill."""
    store = LocalDataStore(tmp_path / "market-data", require_workdisk=False, min_free_bytes=1024)
    store.initialize()

    t1 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
    current_clock = t1

    def _range_ingest(spec, *, source, items, start_date, end_date):
        if spec.dataset_id == "market_quotes_indices.stock_daily.none":
            rec1, p1 = _make_sample_bar_record(
                spec, items[0], "2026-12-01", source=source, close=1500.0, ingested_at=current_clock
            )
            rec2, p2 = _make_sample_bar_record(
                spec, items[0], "2026-12-04", source=source, close=1520.0, ingested_at=current_clock
            )
            return IngestOutcome(
                status="succeeded",
                records=[rec1, rec2],
                raw_payloads={**p1, **p2},
                scope_key=items[0],
            )
        raw_h, payloads = _raw_bundle(b'{"series":"cpi","val":100.4}')
        rec = LocalRecord(
            dataset_id=spec.dataset_id,
            table_name="macro_series",
            source=source,
            upstream_id="akshare:cpi",
            raw_hash=raw_h,
            ingested_at=current_clock,
            units_json=spec.units_json,
            basis="first_observed",
            fields={
                "series_key": "cpi",
                "reference_period": "2026-11",
                "release_version": "v1",
                "business_date": "2026-11-30",
                "value_num": 100.4,
            },
        )
        return IngestOutcome(
            status="succeeded", records=[rec], raw_payloads=payloads, scope_key="*"
        )

    engine = LocalSyncEngine(store, ingest_fn=_range_ingest, clock=lambda: current_clock)
    targets = ["market_quotes_indices.stock_daily.none", "macro_edb.cn_macro"]

    run1 = await engine.sync_all(
        datasets=targets,
        symbols=["600519.SH"],
        start_date="2026-12-01",
        end_date="2026-12-04",
    )
    assert run1.status == "succeeded"
    assert run1.records_inserted == 3
    assert run1.records_updated == 0

    hashes_after_1 = [
        r["record_hash"]
        for r in store.query_records(
            "market_quotes_indices.stock_daily.none", symbol="600519.SH"
        ).records
    ]
    wm_after_1 = store.get_watermark(
        "market_quotes_indices.stock_daily.none", "600519.SH", "akshare"
    )
    assert wm_after_1 is not None
    assert wm_after_1["record_count"] == 2
    assert wm_after_1["watermark_date"] == "2026-12-04"

    # Second run over identical range with later timestamp -> 0 inserted/updated, identical digests
    current_clock = t2
    run2 = await engine.sync_all(
        datasets=targets,
        symbols=["600519.SH"],
        start_date="2026-12-01",
        end_date="2026-12-04",
    )
    assert run2.status == "succeeded"
    assert run2.records_inserted == 0
    assert run2.records_updated == 0
    assert run2.records_unchanged == 3

    hashes_after_2 = [
        r["record_hash"]
        for r in store.query_records(
            "market_quotes_indices.stock_daily.none", symbol="600519.SH"
        ).records
    ]
    assert hashes_after_2 == hashes_after_1
    wm_after_2 = store.get_watermark(
        "market_quotes_indices.stock_daily.none", "600519.SH", "akshare"
    )
    assert wm_after_2 is not None and wm_after_2["record_count"] == 2

    # Seed trading_calendar marking 2026-12-03 as non-trading and backfill missing 2026-12-02
    cal_spec = DATASET_REGISTRY["market_quotes_indices.trading_calendar"]
    cal_h, cal_p = _raw_bundle(b"cal-2026-12")
    cal_recs = [
        LocalRecord(
            dataset_id=cal_spec.dataset_id,
            table_name="trading_calendar",
            source="akshare",
            upstream_id="akshare:cal",
            raw_hash=cal_h,
            ingested_at=t2,
            basis="official_release",
            fields={"market": "CN", "trade_date": d, "is_trading_day": is_open},
        )
        for d, is_open in [
            ("2026-12-01", 1),
            ("2026-12-02", 1),
            ("2026-12-03", 0),
            ("2026-12-04", 1),
        ]
    ]
    store.commit_batch(cal_spec, cal_recs, cal_p, scope_key="CN", source="akshare")

    def _backfill_ingest(spec, *, source, items, start_date, end_date):
        assert str(start_date) <= "2026-12-02" <= str(end_date)
        rec, payloads = _make_sample_bar_record(
            spec, items[0], "2026-12-02", source=source, close=1510.0, ingested_at=t2
        )
        return IngestOutcome(
            status="succeeded", records=[rec], raw_payloads=payloads, scope_key=items[0]
        )

    bf_engine = LocalSyncEngine(store, ingest_fn=_backfill_ingest, clock=lambda: t2)
    bf_res = await bf_engine.backfill(
        "market_quotes_indices.stock_daily.none",
        symbol="600519.SH",
        start_date="2026-12-01",
        end_date="2026-12-04",
        source="akshare",
    )
    assert bf_res.status == "succeeded"
    assert bf_res.inserted == 1
    assert bf_res.gap_report_before is not None
    assert bf_res.gap_report_before["missing_dates"] == ["2026-12-02"]
    assert bf_res.gap_report_after is not None
    assert bf_res.gap_report_after["missing_dates"] == []
    assert (
        store.list_open_gaps(
            "market_quotes_indices.stock_daily.none", scope_key="600519.SH", source="akshare"
        )
        == []
    )
    repaired = store.query_records("market_quotes_indices.stock_daily.none", symbol="600519.SH")
    assert [r["trade_date"] for r in repaired.records] == ["2026-12-01", "2026-12-02", "2026-12-04"]


@pytest.mark.asyncio
async def test_acceptance_r3_checkpoint_resume_across_chunk_failures(tmp_path):
    """Chunk failure saves paused_error checkpoint; resume=True skips chunk 1 without duplicates."""
    store = LocalDataStore(tmp_path / "market-data", require_workdisk=False, min_free_bytes=1024)
    store.initialize()
    symbols = ["600519.SH", "000001.SZ", "300750.SZ", "601318.SH"]
    fetched_chunks: list[list[str]] = []
    fail_on_second = True
    now = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)

    def _chunk_ingest(spec, *, source, items, start_date, end_date):
        fetched_chunks.append(list(items))
        if fail_on_second and items == ["000001.SZ"]:
            return IngestOutcome(
                status="degraded_unavailable",
                scope_key=items[0],
                error_code="upstream_timeout",
                error_message="simulated chunk 2 disconnect",
            )
        rec, payloads = _make_sample_bar_record(
            spec, items[0], "2026-12-01", source=source, close=100.0, ingested_at=now
        )
        return IngestOutcome(
            status="succeeded", records=[rec], raw_payloads=payloads, scope_key=items[0]
        )

    engine = LocalSyncEngine(store, ingest_fn=_chunk_ingest, default_batch_size=1)
    first_try = await engine.sync_dataset(
        "market_quotes_indices.stock_daily.none",
        symbols=symbols,
        start_date="2026-12-01",
        end_date="2026-12-01",
        resume=True,
        batch_size=1,
    )
    assert first_try.status == "partial"
    assert first_try.inserted == 1
    assert first_try.checkpoint_status == "paused_error"
    assert fetched_chunks == [["600519.SH"], ["000001.SZ"]]

    cp = store.get_checkpoint(first_try.checkpoint_key)
    assert cp is not None
    assert cp["status"] == "paused_error"
    assert cp["cursor"]["next_index"] == 1
    assert cp["cursor"]["pending_items"] == ["000001.SZ", "300750.SZ", "601318.SH"]

    # Resume after recovery -> chunk 1 is NOT re-fetched, remaining 3 chunks complete cleanly
    fail_on_second = False
    fetched_chunks.clear()
    resumed = await engine.sync_dataset(
        "market_quotes_indices.stock_daily.none",
        symbols=symbols,
        start_date="2026-12-01",
        end_date="2026-12-01",
        resume=True,
        batch_size=1,
    )
    assert resumed.status == "succeeded"
    assert resumed.inserted == 3
    assert resumed.updated == 0
    assert resumed.unchanged == 0
    assert resumed.checkpoint_status == "completed"
    assert fetched_chunks == [["000001.SZ"], ["300750.SZ"], ["601318.SH"]]

    stored = store.query_records("market_quotes_indices.stock_daily.none")
    assert stored.total_count == 4
    assert {r["symbol"] for r in stored.records} == set(symbols)


@pytest.mark.asyncio
async def test_acceptance_r3_degradation_rate_limit_unconfigured_and_workdisk_abort(
    tmp_path, monkeypatch
):
    """Per-dataset isolation across HTTP/network errors, 429, unconfigured sources, and WorkDisk abort."""
    store = LocalDataStore(tmp_path / "market-data", require_workdisk=False, min_free_bytes=1024)
    store.initialize()
    now = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)

    ds_ok = "market_quotes_indices.stock_daily.none"
    ds_rate = "market_quotes_indices.etf_daily.none"
    ds_net = "macro_edb.global_edb"
    ds_unconf = "market_quotes_indices.adjustment_factors"

    # Seed pre-existing historical record that must survive all errors and WorkDisk aborts
    seed_rec, seed_payload = _make_sample_bar_record(
        DATASET_REGISTRY[ds_ok],
        "600519.SH",
        "2026-11-28",
        source="akshare",
        close=1490.0,
        ingested_at=now,
    )
    store.commit_batch(
        DATASET_REGISTRY[ds_ok], [seed_rec], seed_payload, scope_key="600519.SH", source="akshare"
    )

    # Verify real MockTransport HTTP 403 & network ConnectError classification via ingest_dataset
    def _error_transport(request: httpx.Request) -> httpx.Response:
        if "api.bls.gov" in str(request.url):
            return httpx.Response(403, text="Forbidden")
        raise httpx.ConnectError("simulated network disconnect", request=request)

    bls_out = await ingest_dataset(
        DATASET_REGISTRY[ds_net],
        source="ext_bls",
        items=["ext_bls:series"],
        transport=httpx.MockTransport(_error_transport),
    )
    assert bls_out.status == "degraded_unavailable"
    assert bls_out.error_code == "http_403"

    cls_net_out = await ingest_dataset(
        DATASET_REGISTRY["news_text_kb.news_telegraph"],
        source="cls",
        items=["cls"],
        transport=httpx.MockTransport(_error_transport),
    )
    assert cls_net_out.status == "degraded_unavailable"
    assert cls_net_out.error_code == "transport_error"

    rate_calls = 0

    def _mixed_ingest(spec, *, source, items, start_date, end_date):
        nonlocal rate_calls
        if spec.dataset_id == ds_rate:
            rate_calls += 1
            return IngestOutcome(
                status="rate_limited",
                scope_key="*",
                error_code="rate_limited",
                error_message="HTTP 429 Too Many Requests",
            )
        if spec.dataset_id == ds_net:
            raise httpx.ConnectError("network down token=supersecret123")
        if spec.dataset_id == ds_unconf:
            return IngestOutcome(
                status="skipped_unconfigured",
                scope_key="*",
                error_code="blocked_config",
                error_message="credentials not configured",
            )
        rec, p = _make_sample_bar_record(
            spec, items[0], "2026-12-01", source=source, close=1515.0, ingested_at=now
        )
        return IngestOutcome(status="succeeded", records=[rec], raw_payloads=p, scope_key=items[0])

    engine = LocalSyncEngine(
        store,
        ingest_fn=_mixed_ingest,
        max_retries=1,
        backoff_base_seconds=0.0,
    )
    summary_run = await engine.sync_all(datasets=[ds_ok, ds_rate, ds_net, ds_unconf])
    assert summary_run.status == "partial"
    assert rate_calls == 2  # initial + 1 retry
    by_ds = {item.dataset_id: item for item in summary_run.datasets}
    assert by_ds[ds_ok].status == "succeeded"
    assert by_ds[ds_rate].status == "rate_limited"
    assert by_ds[ds_net].status == "degraded_unavailable"
    assert by_ds[ds_unconf].status == "skipped_unconfigured"

    # Failure statuses and redacted error messages are observable in status_summary()
    status = store.status_summary()
    wm_by_ds = {w["dataset_id"]: w for w in status["watermarks"]}
    assert wm_by_ds[ds_rate]["last_status"] == "rate_limited"
    assert wm_by_ds[ds_rate]["last_error_code"] == "rate_limited"
    assert wm_by_ds[ds_net]["last_status"] == "degraded_unavailable"
    assert wm_by_ds[ds_net]["last_error_code"] == "transport_error"
    assert "supersecret123" not in (wm_by_ds[ds_net]["last_error_message"] or "")
    assert wm_by_ds[ds_unconf]["last_status"] == "skipped_unconfigured"

    # Simulated WorkDisk loss aborts cleanly and preserves all historical data
    monkeypatch.setattr(
        store,
        "verify_root",
        lambda **_kw: (_ for _ in ()).throw(LocalStoreError("aborted_workdisk", "unmounted")),
    )
    with pytest.raises(LocalStoreError) as wd_exc:
        await engine.sync_all(datasets=[ds_ok])
    assert wd_exc.value.code == "aborted_workdisk"

    monkeypatch.undo()
    preserved = store.query_records(ds_ok, symbol="600519.SH")
    assert preserved.total_count == 2
    assert [r["trade_date"] for r in preserved.records] == ["2026-11-28", "2026-12-01"]


@pytest.mark.asyncio
async def test_acceptance_r2_readonly_cache_and_zq_archive_import_no_mutation(tmp_path):
    """All 5 read-only importers preserve source mtimes/bytes and never copy zq pdfs/."""
    store = LocalDataStore(tmp_path / "market-data", require_workdisk=False, min_free_bytes=1024)
    store.initialize()

    data_home = tmp_path / "research-web"
    zq_root = tmp_path / "zq-archive"

    # 1. market-cache
    mc_dir = data_home / "market-cache"
    mc_dir.mkdir(parents=True)
    quotes_path = mc_dir / f"{hashlib.sha256(b'quotes').hexdigest()}.json"
    quotes_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "key": "quotes",
                "current": {
                    "snapshot_id": "snap-mc-1",
                    "as_of": "2026-12-01T15:00:00+08:00",
                    "rows": [{"asset": "600519.SH", "price": 1510.0}],
                },
            }
        ),
        encoding="utf-8",
    )

    # 2. asset-directory
    ad_dir = data_home / "asset-directory"
    ad_dir.mkdir(parents=True)
    ad_path = ad_dir / "index.json"
    ad_path.write_text(
        json.dumps(
            {
                "as_of": "2026-12-01",
                "provider": "akshare",
                "fingerprint": "fp-001",
                "items": [{"asset": "000001.SZ", "code": "000001", "name": "平安银行"}],
            }
        ),
        encoding="utf-8",
    )

    # 3. knowledge-sync/state.sqlite3
    ks_dir = data_home / "knowledge-sync"
    ks_dir.mkdir(parents=True)
    ks_db = ks_dir / "state.sqlite3"
    with sqlite3.connect(ks_db) as conn:
        conn.executescript("""
            CREATE TABLE files(path TEXT PRIMARY KEY, desired_version INT, current_version INT, stable INT, tombstone INT);
            CREATE TABLE versions(path TEXT, version INT, sha256 TEXT, md5 TEXT, size INT, document_id TEXT, state TEXT, error TEXT);
            CREATE TABLE snapshots(sha256 TEXT PRIMARY KEY, content BLOB);
            INSERT INTO files VALUES ('macro/2026-outlook.pdf', 1, 1, 1, 0);
            INSERT INTO versions VALUES ('macro/2026-outlook.pdf', 1, 'deadbeef', 'cafebabe', 2048, 'doc-9', 'synced', NULL);
            INSERT INTO snapshots VALUES ('deadbeef', X'01020304');
            """)

    # 4. event_timeline/metadata.sqlite3
    et_dir = data_home / "event_timeline"
    et_dir.mkdir(parents=True)
    et_db = et_dir / "metadata.sqlite3"
    with sqlite3.connect(et_db) as conn:
        conn.executescript("""
            CREATE TABLE records(kind TEXT, id TEXT, revision INT, payload TEXT, created_at TEXT);
            INSERT INTO records VALUES (
                'event',
                'evt-42',
                1,
                '{"title":"Central Bank Policy","date":"2026-12-01","description":"Liquidity update"}',
                '2026-12-01T07:00:00+00:00'
            );
            """)

    # 5. zq_archive with pdfs/ binary that must NEVER be copied
    zq_root.mkdir(parents=True)
    (zq_root / "pdfs").mkdir()
    pdf_file = zq_root / "pdfs" / "restricted_report.pdf"
    pdf_file.write_bytes(b"%PDF-1.7 SECRET_BINARY_DO_NOT_COPY" * 64)
    zq_json = zq_root / "news_2026-12-01.json"
    zq_json.write_text(
        json.dumps(
            [
                {
                    "OBJID": "zq-news-1",
                    "title": "行业动态简报",
                    "openName": "行业观察",
                    "stockCode": "600519.SH",
                    "date": "2026-12-01 09:00:00",
                    "summary": "核心摘要文本",
                    "pdfPath": "pdfs/restricted_report.pdf",
                }
            ]
        ),
        encoding="utf-8",
    )

    watched = [quotes_path, ad_path, ks_db, et_db, pdf_file, zq_json]
    before_fingerprints = {
        p: (p.stat().st_mtime_ns, p.stat().st_size, sha256_hex(p.read_bytes())) for p in watched
    }

    # Direct importer outputs
    assert len(import_local_market_cache(data_home).records) == 1
    assert len(import_local_asset_directory(data_home).records) == 1
    assert len(import_local_knowledge_sync(data_home).records) == 1
    assert len(import_local_event_timeline(data_home).records) == 1
    assert len(import_zq_archive(zq_root).records) == 1

    # Full engine import + idempotent re-run
    engine = LocalSyncEngine(store, data_home=data_home, zq_archive=zq_root)
    imp1 = await engine.import_existing_caches()
    assert imp1.status == "succeeded"
    assert imp1.datasets_attempted == 5
    assert imp1.datasets_succeeded == 5
    assert imp1.records_inserted == 5

    imp2 = await engine.import_existing_caches()
    assert imp2.status == "succeeded"
    assert imp2.records_inserted == 0
    assert imp2.records_updated == 0
    assert imp2.records_unchanged == 5

    # Verify source files & SQLite DBs untouched and no WAL/SHM sidecars created in source dirs
    after_fingerprints = {
        p: (p.stat().st_mtime_ns, p.stat().st_size, sha256_hex(p.read_bytes())) for p in watched
    }
    assert after_fingerprints == before_fingerprints
    assert not ks_dir.joinpath("state.sqlite3-wal").exists()
    assert not et_dir.joinpath("metadata.sqlite3-wal").exists()

    # Verify pdfs/ binaries never landed in WorkDisk store
    assert list(store.root.rglob("*.pdf")) == []
    assert not any(
        b"SECRET_BINARY_DO_NOT_COPY" in p.read_bytes() for p in store.root.rglob("*.zlib")
    )

    # Imported records are readable via LocalDataStore
    snap_read = store.query_records("market_quotes_indices.market_overview")
    kb_read = store.query_records("news_text_kb.knowledge_archive")
    assert snap_read.total_count == 2
    assert kb_read.total_count == 3


# ---------------------------------------------------------------------------
# Phase 3 Acceptance Tests: R4 Reader Precedence, MarketService, API & CLI
# ---------------------------------------------------------------------------


class _AcceptNoopNative:
    async def rpc(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if method == "host.describe":
            return {"version": "test", "model": "test", "provider": "test"}
        if method == "credentials.describe":
            return {"credentials": {}}
        if method == "llm.models":
            return {"groups": [], "failures": []}
        if method == "session.list":
            return {"items": []}
        if method == "subagent.list":
            return {"entries": []}
        if method == "skill.list":
            return {"skills": []}
        return {"accepted": True}

    async def frames(self, channel: str) -> AsyncIterator[dict[str, Any]]:
        if False:  # pragma: no cover
            yield {}

    async def close(self) -> None:
        return None


class _AcceptMemoryVault:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.values.get((service, account))

    def set_password(self, service: str, account: str, password: str) -> None:
        self.values[(service, account)] = password

    def delete_password(self, service: str, account: str) -> None:
        self.values.pop((service, account), None)


def _cny_stock_units() -> dict[str, dict[str, str | None]]:
    return {
        "open": {"unit": "currency_per_share", "currency": "CNY"},
        "high": {"unit": "currency_per_share", "currency": "CNY"},
        "low": {"unit": "currency_per_share", "currency": "CNY"},
        "close": {"unit": "currency_per_share", "currency": "CNY"},
        "volume": {"unit": "share", "currency": None},
        "turnover": {"unit": "currency", "currency": "CNY"},
    }


def test_acceptance_r4_datahub_precedence_and_security_gates(tmp_path: Path, monkeypatch):
    """DataHub precedence (_warehouse_read -> LocalDataReader -> Cache -> Live) & security gates."""
    # 1. Isolation: DataHub(store, local_reader=None) never mounts global WorkDisk
    iso_hub = DataHub(Store(tmp_path / "isolated-app"))
    assert iso_hub.local_reader is None

    wd_store = LocalDataStore(tmp_path / "workdisk", require_workdisk=False, min_free_bytes=1024)
    wd_store.initialize()
    now = datetime(2026, 12, 1, 9, 10, tzinfo=UTC)
    fresh_iso = "2026-12-01T09:05:00+00:00"

    ak_raw_h, ak_payloads = _raw_bundle(b'{"symbol":"600519.SH","close":1540.0}')
    ak_rec = LocalRecord(
        dataset_id="market_quotes_indices.stock_daily.none",
        table_name="bars_daily",
        source="akshare",
        upstream_id="akshare:600519.SH",
        raw_hash=ak_raw_h,
        ingested_at=fresh_iso,
        units_json=_cny_stock_units(),
        basis="first_observed",
        available_at="2026-12-01T07:05:00+00:00",
        historical_pit_verified=1,
        fields={
            "symbol": "600519.SH",
            "trade_date": "2026-12-01",
            "adjustment": "none",
            "asset_type": "stock",
            "open": 1530.0,
            "high": 1545.0,
            "low": 1528.0,
            "close": 1540.0,
            "volume": 20000.0,
            "amount": 30800000.0,
        },
    )
    wd_store.commit_batch(
        DATASET_REGISTRY["market_quotes_indices.stock_daily.none"],
        [ak_rec],
        ak_payloads,
        scope_key="600519.SH",
        source="akshare",
    )

    # Seed tinysoft row with unverified price unit
    ts_raw_h, ts_payloads = _raw_bundle(b'{"symbol":"000001.SZ","close":11.5}')
    ts_rec = LocalRecord(
        dataset_id="market_quotes_indices.stock_daily.none",
        table_name="bars_daily",
        source="tinysoft",
        upstream_id="tinysoft:000001.SZ",
        raw_hash=ts_raw_h,
        ingested_at=fresh_iso,
        units_json={"close": {"unit": "unverified", "currency": "CNY"}},
        basis="first_observed",
        available_at="2026-12-01T07:05:00+00:00",
        historical_pit_verified=1,
        fields={
            "symbol": "000001.SZ",
            "trade_date": "2026-12-01",
            "adjustment": "none",
            "asset_type": "stock",
            "open": 11.2,
            "high": 11.6,
            "low": 11.1,
            "close": 11.5,
            "volume": 100000.0,
            "amount": 1150000.0,
        },
    )
    wd_store.commit_batch(
        DATASET_REGISTRY["market_quotes_indices.stock_daily.none"],
        [ts_rec],
        ts_payloads,
        scope_key="000001.SZ",
        source="tinysoft",
    )

    # Seed unverified-PIT financial row & future-PIT financial row
    fin_spec = DATASET_REGISTRY["financials_fundamentals.financial_statements"]
    fin_h, fin_p = _raw_bundle(b'{"roe":0.28}')
    fin_verified = LocalRecord(
        dataset_id=fin_spec.dataset_id,
        table_name="financial_records",
        source="baostock",
        upstream_id="baostock:fin",
        raw_hash=fin_h,
        ingested_at=fresh_iso,
        units_json={"roe": {"unit": "ratio", "currency": None}},
        basis="official_release",
        available_at="2026-10-28T00:00:00+00:00",
        historical_pit_verified=1,
        fields={
            "symbol": "600519.SH",
            "statement": "dupont",
            "report_period": "2026-09-30",
            "pub_date": "2026-10-28",
            "business_date": "2026-10-28",
            "metric": "roe",
            "value_num": 0.28,
        },
    )
    fin_unverified = LocalRecord(
        dataset_id=fin_spec.dataset_id,
        table_name="financial_records",
        source="baostock",
        upstream_id="baostock:fin-unverified",
        raw_hash=fin_h,
        ingested_at=fresh_iso,
        units_json={"roe": {"unit": "ratio", "currency": None}},
        basis="first_observed",
        available_at=None,
        historical_pit_verified=0,
        fields={
            "symbol": "000001.SZ",
            "statement": "dupont",
            "report_period": "2026-09-30",
            "pub_date": None,
            "business_date": "2026-09-30",
            "metric": "roe",
            "value_num": 0.11,
        },
    )
    wd_store.commit_batch(fin_spec, [fin_verified], fin_p, scope_key="600519.SH", source="baostock")
    wd_store.commit_batch(
        fin_spec, [fin_unverified], fin_p, scope_key="000001.SZ", source="baostock"
    )

    reader = LocalDataReader(wd_store.root, enabled=True, require_workdisk=False, clock=lambda: now)

    # Verify direct LocalDataReader hit carries local_store_hit metadata
    direct_hit = reader.read_for_business_query(
        BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "none",
                "start_date": "2026-12-01",
                "end_date": "2026-12-01",
            },
            required_semantics="cn_stock_daily_cny_share_v1",
        )
    )
    assert direct_hit is not None
    assert direct_hit.metadata["local_store_hit"] is True

    app_store = Store(tmp_path / "app-data")
    hub = DataHub(app_store, local_reader=reader)
    sid = app_store.create("fingpt", "r4-acceptance")["id"]
    live_calls: list[str] = []

    async def _fake_live(
        _sid: str,
        query_obj: Any,
        _configuration: str | None = None,
        *,
        business_query: Any = None,
        deadline: float | None = None,
    ) -> Result:
        live_calls.append(getattr(query_obj, "source", "auto"))
        return Result(
            provider_id="akshare",
            rows=[{"symbol": "600519.SH", "trade_date": "2026-12-01", "close": 8888.0}],
            fields={"symbol": "symbol", "trade_date": "date", "close": "close"},
            raw=[b'[{"close":8888.0}]'],
            source_url="https://live.example/bars",
            status="complete",
        )

    monkeypatch.setattr(hub, "_fetch_with_execution_health", _fake_live)

    # 2. LocalDataReader hits before live fetch
    hit_res = asyncio.run(
        hub.query(
            sid,
            "c-hit",
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "asset_type": "stock",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-01",
                },
                required_semantics="cn_stock_daily_cny_share_v1",
            ),
        )
    )
    assert hit_res["sample"][0]["close"] == 1540.0
    assert live_calls == []

    # 3. _authorize_query(..., storage_read=True) denial blocks revoked/disabled source
    revoked = {"akshare"}

    def _admission(_sid: str, _q: Any, res: Any) -> None:
        if res.provider_id in revoked:
            raise StoreError("来源已撤销", "data_outside_declared_scope", 403)

    hub.admission = _admission
    with pytest.raises(StoreError):
        asyncio.run(
            hub.query(
                sid,
                "c-revoked",
                BusinessQuery(
                    capability="market_bars",
                    source="akshare",
                    allow_fallback=False,
                    parameters={
                        "asset": "600519.SH",
                        "start_date": "2026-12-01",
                        "end_date": "2026-12-01",
                    },
                ),
            )
        )
    revoked.clear()

    # 4. Reject tinysoft under cn_stock_daily_cny_share_v1, reject baostock pinning when only akshare exists
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "000001.SZ",
                    "asset_type": "stock",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-01",
                },
                required_semantics="cn_stock_daily_cny_share_v1",
            )
        )
        is None
    )
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                source="baostock",
                allow_fallback=False,
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-01",
                },
            )
        )
        is None
    )

    # 5. Enforce as_of PIT and quality="strict" coverage checks
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="financials",
                parameters={"asset": "000001.SZ"},
                as_of="2026-11-01T00:00:00+00:00",
            )
        )
        is None
    )
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="financials",
                parameters={"asset": "600519.SH"},
                as_of="2026-11-01T00:00:00+00:00",
            )
        )
        is not None
    )
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-02",
                },
                quality="strict",
            )
        )
        is None
    )

    # 6. refresh=True bypasses LocalDataReader and invokes live fetch
    refreshed = asyncio.run(
        hub.query(
            app_store.create("fingpt", "refresh")["id"],
            "c-refresh",
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-01",
                },
                refresh=True,
            ),
        )
    )
    assert refreshed["sample"][0]["close"] == 8888.0
    assert len(live_calls) == 1

    # 7. _warehouse_read takes precedence over LocalDataReader
    class _FakeWH:
        def read(self, query: Any, source: str, digest: str) -> Result | None:
            return Result(
                provider_id=source,
                rows=[{"symbol": "600519.SH", "trade_date": "2026-12-01", "close": 7777.0}],
                fields={"symbol": "symbol", "trade_date": "date", "close": "close"},
                raw=[b'[{"close":7777.0}]'],
                source_url="warehouse://pg",
                status="complete",
            )

    wh_hub = DataHub(app_store, warehouse=_FakeWH(), local_reader=reader)
    wh_hub.storage_runner = StorageRunner()
    monkeypatch.setattr(wh_hub, "_fetch_with_execution_health", _fake_live)
    wh_res = asyncio.run(
        wh_hub.query(
            app_store.create("fingpt", "wh")["id"],
            "c-wh",
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-01",
                },
            ),
        )
    )
    assert wh_res["sample"][0]["close"] == 7777.0


def test_acceptance_r4_market_service_cold_start_and_zero_network(tmp_path: Path, monkeypatch):
    """MarketService cold-start falls back to LocalDataReader without any network call."""
    # Plain MarketService without local_reader remains isolated
    plain = MarketService(tmp_path / "plain")
    assert plain.local_reader is None
    assert plain.overview()["sections"]["indices"]["status"] == "unavailable"

    wd_store = LocalDataStore(tmp_path / "workdisk", require_workdisk=False, min_free_bytes=1024)
    wd_store.initialize()
    now = datetime(2026, 12, 1, 9, 10, tzinfo=UTC)
    fresh_iso = "2026-12-01T09:05:00+00:00"
    raw_h, payloads = _raw_bundle(b'{"symbol":"000300.SH","price":3920.5}')
    rec = LocalRecord(
        dataset_id="market_quotes_indices.market_overview",
        table_name="market_snapshots",
        source="akshare",
        upstream_id="snap:indices:000300.SH",
        raw_hash=raw_h,
        ingested_at=fresh_iso,
        basis="first_observed",
        available_at=fresh_iso,
        historical_pit_verified=1,
        fields={
            "snapshot_key": "indices",
            "business_date": "2026-12-01",
            "item_key": "000300.SH",
            "snapshot_id": "44444444-4444-4444-4444-444444444444",
            "payload_json": {
                "symbol": "000300.SH",
                "name": "沪深300",
                "price": 3920.5,
                "change_pct": 0.62,
            },
        },
    )
    wd_store.commit_batch(
        DATASET_REGISTRY["market_quotes_indices.market_overview"],
        [rec],
        payloads,
        scope_key="indices",
        source="akshare",
    )

    def _forbid_network(*_args, **_kwargs):
        raise AssertionError("GET MarketService cold-start must never trigger network requests")

    monkeypatch.setattr(httpx, "Client", _forbid_network)
    monkeypatch.setattr(httpx, "AsyncClient", _forbid_network)

    reader = LocalDataReader(wd_store.root, enabled=True, require_workdisk=False, clock=lambda: now)
    svc = MarketService(tmp_path / "cold-market", local_reader=reader)
    overview = svc.overview()
    sec = overview["sections"]["indices"]
    assert sec["stale"] is True
    assert sec["row_count"] == 1
    assert sec["snapshot_id"] == "44444444-4444-4444-4444-444444444444"


def test_acceptance_r4_http_api_routes_resident_and_service_only(tmp_path: Path):
    """HTTP status/gaps/sync routes, header & size guards, resident witness, and service_only."""
    wd_store = LocalDataStore(tmp_path / "workdisk", require_workdisk=False, min_free_bytes=1024)
    wd_store.initialize()
    wd_store.detect_gaps(
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        [date(2026, 12, 1)],
        source="akshare",
        record_to_catalog=True,
    )
    reader = LocalDataReader(wd_store.root, enabled=True, require_workdisk=False)
    scheduler = LocalSyncScheduler(LocalSyncEngine(wd_store), interval_seconds=300.0)

    service = ResearchService(
        _AcceptNoopNative(),
        Store(tmp_path / "app-store"),
        mcp_keyring_backend=_AcceptMemoryVault(),
        delivery_keyring_backend=_AcceptMemoryVault(),
        local_reader=reader,
        local_sync=scheduler,
    )
    app = create_app(service)

    with TestClient(app) as client:
        st = client.get("/api/research/data/local-store/status")
        assert st.status_code == 200
        assert st.json()["workdisk"]["verified"] is True
        assert st.json()["open_gaps_count"] == 1
        assert "password" not in st.text.lower()

        gaps = client.get(
            "/api/research/data/local-store/datasets/market_quotes_indices.stock_daily.none/gaps",
            params={"symbol": "600519.SH"},
        )
        assert gaps.status_code == 200
        assert gaps.json()["count"] == 1

        # Missing X-Research-User-Action: ?1 -> 403
        assert (
            client.post(
                "/api/research/data/local-store/sync",
                json={"datasets": ["market_quotes_indices.stock_daily.none"], "dry_run": True},
            ).status_code
            == 403
        )

        # Oversized body > 16 KiB -> 413
        oversized = json.dumps(
            {
                "datasets": ["market_quotes_indices.stock_daily.none"],
                "symbols": ["600519.SH"] * 2500,
            }
        )
        assert len(oversized.encode("utf-8")) > 16 * 1024
        assert (
            client.post(
                "/api/research/data/local-store/sync",
                headers={"X-Research-User-Action": "?1", "Content-Type": "application/json"},
                content=oversized,
            ).status_code
            == 413
        )

        # Valid bounded dry-run sync -> 200
        ok_sync = client.post(
            "/api/research/data/local-store/sync",
            headers={"X-Research-User-Action": "?1"},
            json={
                "datasets": ["market_quotes_indices.stock_daily.none"],
                "symbols": ["600519.SH"],
                "dry_run": True,
            },
        )
        assert ok_sync.status_code == 200
        assert ok_sync.json()["dry_run"] is True

        # Resident check exposes local_data_sync witness
        resident = client.get("/api/research/resident")
        assert resident.status_code == 200
        assert "local_data_sync" in resident.json()["activity_witness"]["checks"]

    # service_only=True must refuse all /api/research/data/local-store/* endpoints
    so_svc = ResearchService(
        _AcceptNoopNative(),
        Store(tmp_path / "so-store"),
        mcp_keyring_backend=_AcceptMemoryVault(),
        delivery_keyring_backend=_AcceptMemoryVault(),
        local_reader=reader,
    )
    so_svc.service_only = True
    with TestClient(create_app(so_svc)) as so_client:
        assert so_client.get("/api/research/data/local-store/status").status_code == 403
        assert (
            so_client.post(
                "/api/research/data/local-store/sync",
                headers={"X-Research-User-Action": "?1"},
                json={"dry_run": True},
            ).status_code
            == 403
        )


def test_acceptance_r4_cli_local_data_end_to_end(tmp_path: Path, monkeypatch):
    """CLI `rwb local-data` subcommands work end-to-end with --json in isolated tmp_path."""
    runner = CliRunner()
    root = tmp_path / "cli-store"
    data_home = tmp_path / "cli-home"
    zq_root = tmp_path / "cli-zq"

    # Prepare minimal local cache & zq archive fixtures for import-cache
    mc_dir = data_home / "market-cache"
    mc_dir.mkdir(parents=True)
    (mc_dir / "quotes.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "key": "quotes",
                "current": {
                    "snapshot_id": "cli-snap-1",
                    "as_of": "2026-12-01T15:00:00+08:00",
                    "rows": [{"asset": "600519.SH", "price": 1525.0}],
                },
            }
        ),
        encoding="utf-8",
    )
    zq_root.mkdir(parents=True)
    (zq_root / "news_2026-12-01.json").write_text(
        json.dumps(
            [
                {
                    "OBJID": "cli-zq-1",
                    "title": "CLI 验收测试新闻",
                    "date": "2026-12-01 09:00:00",
                    "summary": "摘要文本",
                }
            ]
        ),
        encoding="utf-8",
    )

    # 1. estimate
    r_est = runner.invoke(cli, ["local-data", "estimate", "--json"])
    assert r_est.exit_code == 0, r_est.output
    assert json.loads(r_est.output)["full_1y_gb"][0] > 0

    # 2. init
    r_init = runner.invoke(
        cli, ["local-data", "init", "--root", str(root), "--no-require-workdisk", "--json"]
    )
    assert r_init.exit_code == 0, r_init.output
    assert json.loads(r_init.output)["verified"] is True

    # 3. import-cache
    r_imp = runner.invoke(
        cli,
        [
            "local-data",
            "import-cache",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--data-home",
            str(data_home),
            "--zq-archive",
            str(zq_root),
            "--json",
        ],
    )
    assert r_imp.exit_code == 0, r_imp.output
    imp_payload = json.loads(r_imp.output)
    assert imp_payload["status"] == "succeeded"
    assert imp_payload["records_inserted"] == 2

    # 4. sync (--dry-run)
    r_sync = runner.invoke(
        cli,
        [
            "local-data",
            "sync",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--dataset",
            "market_quotes_indices.stock_daily.none",
            "--symbol",
            "600519.SH",
            "--dry-run",
            "--json",
        ],
    )
    assert r_sync.exit_code == 0, r_sync.output
    assert json.loads(r_sync.output)["dry_run"] is True

    # 5. gaps (--detect)
    r_gaps = runner.invoke(
        cli,
        [
            "local-data",
            "gaps",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--dataset",
            "market_quotes_indices.stock_daily.none",
            "--symbol",
            "600519.SH",
            "--source",
            "akshare",
            "--detect",
            "--start-date",
            "2026-12-01",
            "--end-date",
            "2026-12-02",
            "--json",
        ],
    )
    assert r_gaps.exit_code == 0, r_gaps.output
    assert json.loads(r_gaps.output)["missing_dates"] == ["2026-12-01", "2026-12-02"]

    # 6. backfill (mocked deterministic ingestor so CLI tests stay offline)
    from app.research_web.local_store import sync_engine as sync_mod

    async def _fake_ingest_dataset(
        spec, *, source=None, items=None, start_date=None, end_date=None, **_kw
    ):
        sym = (items or ["600519.SH"])[0]
        now = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
        r1, p1 = _make_sample_bar_record(
            spec, sym, "2026-12-01", source=source or "akshare", close=1520.0, ingested_at=now
        )
        r2, p2 = _make_sample_bar_record(
            spec, sym, "2026-12-02", source=source or "akshare", close=1530.0, ingested_at=now
        )
        return IngestOutcome(
            status="succeeded", records=[r1, r2], raw_payloads={**p1, **p2}, scope_key=sym
        )

    monkeypatch.setattr(sync_mod, "ingest_dataset", _fake_ingest_dataset)
    r_bf = runner.invoke(
        cli,
        [
            "local-data",
            "backfill",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--dataset",
            "market_quotes_indices.stock_daily.none",
            "--symbol",
            "600519.SH",
            "--start-date",
            "2026-12-01",
            "--end-date",
            "2026-12-02",
            "--json",
        ],
    )
    assert r_bf.exit_code == 0, r_bf.output
    bf_payload = json.loads(r_bf.output)
    assert bf_payload["status"] == "succeeded"
    assert bf_payload["inserted"] == 2
    assert bf_payload["gap_report_after"]["missing_dates"] == []

    # 7. status
    r_st = runner.invoke(
        cli, ["local-data", "status", "--root", str(root), "--no-require-workdisk", "--json"]
    )
    assert r_st.exit_code == 0, r_st.output
    st_payload = json.loads(r_st.output)
    assert st_payload["workdisk"]["verified"] is True
    assert st_payload["open_gaps_count"] == 0

    # 8. read
    r_rd = runner.invoke(
        cli,
        [
            "local-data",
            "read",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--dataset",
            "market_quotes_indices.stock_daily.none",
            "--symbol",
            "600519.SH",
            "--json",
        ],
    )
    assert r_rd.exit_code == 0, r_rd.output
    rd_payload = json.loads(r_rd.output)
    assert rd_payload["total_count"] == 2
