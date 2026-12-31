"""Integration tests for LocalDataReader, DataHub/MarketService/ResearchService wiring, API routes, and CLI."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from app.cli.main import cli
from app.research_web.datahub import DataHub
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import Result
from app.research_web.datahub.storage_activity import StorageRunner
from app.research_web.local_store import WORKDISK_UUID, WorkDiskStatus, sync_engine
from app.research_web.local_store.ingestors import DATASET_REGISTRY
from app.research_web.local_store.models import LocalRecord, sha256_hex
from app.research_web.local_store.reader import LocalDataReader
from app.research_web.local_store.storage import LocalDataStore
from app.research_web.local_store.sync_engine import LocalSyncEngine, LocalSyncScheduler
from app.research_web.main import create_app
from app.research_web.market_service import MarketService
from app.research_web.service import ResearchService
from app.research_web.service_diagnostics import ServiceProbe
from app.research_web.store import Store, StoreError
from app.research_web.system_observation import (
    Observation,
    environment_from_launch,
    snapshot_reader,
)


class _NoopNative:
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
        if False:  # pragma: no cover - empty async generator stub
            yield {}

    async def close(self) -> None:
        return None


class _MemoryVault:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.values.get((service, account))

    def set_password(self, service: str, account: str, password: str) -> None:
        self.values[(service, account)] = password

    def delete_password(self, service: str, account: str) -> None:
        self.values.pop((service, account), None)


def _cny_units() -> dict[str, dict[str, str | None]]:
    return {
        "open": {"unit": "currency_per_share", "currency": "CNY"},
        "high": {"unit": "currency_per_share", "currency": "CNY"},
        "low": {"unit": "currency_per_share", "currency": "CNY"},
        "close": {"unit": "currency_per_share", "currency": "CNY"},
        "volume": {"unit": "share", "currency": None},
        "turnover": {"unit": "currency", "currency": "CNY"},
    }


def _bar_record(
    *,
    dataset_id: str = "market_quotes_indices.stock_daily.none",
    symbol: str = "600519.SH",
    trade_date: str = "2026-03-02",
    source: str = "akshare",
    close: float = 1520.5,
    available_at: str = "2026-03-02T07:05:00+00:00",
    ingested_at: str = "2026-03-02T07:06:00+00:00",
    historical_pit_verified: int = 1,
    units_json: dict[str, Any] | None = None,
) -> tuple[LocalRecord, dict[str, bytes]]:
    raw = json.dumps({"symbol": symbol, "trade_date": trade_date, "close": close}).encode("utf-8")
    raw_hash = sha256_hex(raw)
    rec = LocalRecord(
        dataset_id=dataset_id,
        table_name="bars_daily",
        source=source,
        upstream_id=f"{source}:{symbol}:{trade_date}",
        raw_hash=raw_hash,
        units_json=_cny_units() if units_json is None else units_json,
        basis="first_observed",
        available_at=available_at,
        ingested_at=ingested_at,
        historical_pit_verified=historical_pit_verified,
        fields={
            "symbol": symbol,
            "trade_date": trade_date,
            "adjustment": "none",
            "asset_type": "stock",
            "open": close - 10.0,
            "high": close + 10.0,
            "low": close - 20.0,
            "close": close,
            "volume": 100000.0,
            "amount": close * 100000.0,
            "turnover_rate_pct": 0.42,
        },
    )
    return rec, {raw_hash: raw}


def _make_record(
    *,
    dataset_id: str,
    table_name: str,
    source: str,
    upstream_id: str,
    raw_obj: Any,
    ingested_at: str,
    units_json: dict[str, Any] | None = None,
    basis: str = "first_observed",
    available_at: str | None = None,
    historical_pit_verified: int = 1,
    fields: dict[str, Any],
) -> tuple[LocalRecord, dict[str, bytes]]:
    raw_bytes = json.dumps(raw_obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    raw_hash = sha256_hex(raw_bytes)
    rec = LocalRecord(
        dataset_id=dataset_id,
        table_name=table_name,
        source=source,
        upstream_id=upstream_id,
        raw_hash=raw_hash,
        units_json=units_json if units_json is not None else {},
        basis=basis,
        available_at=available_at,
        ingested_at=ingested_at,
        historical_pit_verified=historical_pit_verified,
        fields=fields,
    )
    return rec, {raw_hash: raw_bytes}


def _commit_items(
    store: LocalDataStore,
    dataset_id: str,
    scope_key: str,
    source: str,
    items: list[tuple[LocalRecord, dict[str, bytes]]],
) -> None:
    spec = DATASET_REGISTRY[dataset_id]
    records: list[LocalRecord] = []
    payloads: dict[str, bytes] = {}
    for rec, raw_map in items:
        records.append(rec)
        payloads.update(raw_map)
    store.commit_batch(spec, records, payloads, scope_key=scope_key, source=source)


def _setup_tmp_store(tmp_path: Path, name: str = "workdisk") -> LocalDataStore:
    root = tmp_path / name
    store = LocalDataStore(root, require_workdisk=False, min_free_bytes=1024)
    store.initialize()
    return store


def test_local_data_reader_all_categories_semantics_pit_and_ttl(tmp_path: Path) -> None:
    store = _setup_tmp_store(tmp_path)
    now = datetime(2026, 3, 2, 7, 10, 0, tzinfo=UTC)
    fresh_iso = "2026-03-02T07:06:00+00:00"
    stale_iso = "2026-03-02T06:00:00+00:00"

    # 1) Market bars (daily + minute + tinysoft/unverified rejection)
    _commit_items(
        store,
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        "akshare",
        [
            _bar_record(
                symbol="600519.SH",
                trade_date="2026-03-02",
                source="akshare",
                close=1520.5,
                available_at=fresh_iso,
                ingested_at=fresh_iso,
            )
        ],
    )

    _commit_items(
        store,
        "market_quotes_indices.stock_daily.none",
        "000001.SZ",
        "tinysoft",
        [
            _bar_record(
                symbol="000001.SZ",
                trade_date="2026-03-02",
                source="tinysoft",
                close=11.2,
                available_at=fresh_iso,
                ingested_at=fresh_iso,
                units_json={"close": {"unit": "unverified", "currency": "CNY"}},
            )
        ],
    )

    _commit_items(
        store,
        "market_quotes_indices.stock_minute.1m.none",
        "600519.SH",
        "akshare_minute",
        [
            _make_record(
                dataset_id="market_quotes_indices.stock_minute.1m.none",
                table_name="bars_minute",
                source="akshare_minute",
                upstream_id="min:600519.SH:2026-03-02T07:05:00+00:00",
                raw_obj={"symbol": "600519.SH", "close": 1521.0},
                units_json=_cny_units(),
                basis="first_observed",
                available_at=fresh_iso,
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "symbol": "600519.SH",
                    "bar_ts": "2026-03-02T07:05:00+00:00",
                    "cycle": "1m",
                    "adjustment": "none",
                    "open": 1520.0,
                    "high": 1522.0,
                    "low": 1519.0,
                    "close": 1521.0,
                    "volume": 5000.0,
                    "amount": 7605000.0,
                },
            )
        ],
    )

    # 2) Financials + fund_data (with PIT & non-PIT rows)
    _commit_items(
        store,
        "financials_fundamentals.financial_statements",
        "600519.SH",
        "baostock",
        [
            _make_record(
                dataset_id="financials_fundamentals.financial_statements",
                table_name="financial_records",
                source="baostock",
                upstream_id="fin:600519.SH:2025-12-31:roe",
                raw_obj={"roe": 0.31},
                units_json={"roe": {"unit": "ratio", "currency": None}},
                basis="official_release",
                available_at="2026-02-15T00:00:00+00:00",
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "symbol": "600519.SH",
                    "statement": "dupont",
                    "report_period": "2025-12-31",
                    "pub_date": "2026-02-15",
                    "business_date": "2026-02-15",
                    "metric": "roe",
                    "value_num": 0.31,
                    "value_text": None,
                    "currency": "CNY",
                },
            ),
            _make_record(
                dataset_id="financials_fundamentals.financial_statements",
                table_name="financial_records",
                source="baostock",
                upstream_id="fin:600519.SH:2026-03-31:roe",
                raw_obj={"roe": 0.33},
                units_json={"roe": {"unit": "ratio", "currency": None}},
                basis="official_release",
                available_at="2026-04-20T00:00:00+00:00",
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "symbol": "600519.SH",
                    "statement": "dupont",
                    "report_period": "2026-03-31",
                    "pub_date": "2026-04-20",
                    "business_date": "2026-04-20",
                    "metric": "roe",
                    "value_num": 0.33,
                    "value_text": None,
                    "currency": "CNY",
                },
            ),
        ],
    )
    _commit_items(
        store,
        "financials_fundamentals.fund_nav",
        "510300.SH",
        "eastmoney_fund",
        [
            _make_record(
                dataset_id="financials_fundamentals.fund_nav",
                table_name="fund_records",
                source="eastmoney_fund",
                upstream_id="fund:510300.SH:2026-03-02",
                raw_obj={"nav": 3.85},
                units_json={"nav": {"unit": "currency_per_share", "currency": "CNY"}},
                basis="official_release",
                available_at=fresh_iso,
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "fund_code": "510300.SH",
                    "record_type": "nav",
                    "business_date": "2026-03-02",
                    "item_key": "unit_nav",
                    "payload_json": {
                        "fund_code": "510300.SH",
                        "value_num": 3.85,
                        "date": "2026-03-02",
                    },
                },
            )
        ],
    )

    # 3) Macro / factor_macro
    _commit_items(
        store,
        "macro_edb.cn_macro",
        "gdp",
        "akshare",
        [
            _make_record(
                dataset_id="macro_edb.cn_macro",
                table_name="macro_series",
                source="akshare",
                upstream_id="macro:gdp:2025-Q4:v1",
                raw_obj={"value": 5.0},
                units_json={"value": {"unit": "percent", "currency": None}},
                basis="official_release",
                available_at="2026-01-20T02:00:00+00:00",
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "series_key": "gdp",
                    "frequency": "quarterly",
                    "reference_period": "2025-Q4",
                    "release_version": "2026-01-20T02:00:00+00:00",
                    "business_date": "2025-12-31",
                    "value_num": 5.0,
                    "payload_json": {"series_key": "gdp", "value": 5.0, "unit": "percent"},
                },
            )
        ],
    )

    # 4) Market snapshots + text_items (fresh & expired)
    _commit_items(
        store,
        "market_quotes_indices.market_overview",
        "snapshot",
        "akshare",
        [
            _make_record(
                dataset_id="market_quotes_indices.market_overview",
                table_name="market_snapshots",
                source="akshare",
                upstream_id="snap:snapshot:600519.SH",
                raw_obj={"symbol": "600519.SH", "price": 1520.5},
                units_json=_cny_units(),
                basis="first_observed",
                available_at=fresh_iso,
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "snapshot_key": "snapshot",
                    "business_date": "2026-03-02",
                    "item_key": "600519.SH",
                    "snapshot_id": "11111111-1111-1111-1111-111111111111",
                    "payload_json": {
                        "symbol": "600519.SH",
                        "name": "贵州茅台",
                        "price": 1520.5,
                        "change_pct": 1.25,
                    },
                },
            )
        ],
    )
    _commit_items(
        store,
        "news_text_kb.news_telegraph",
        "600519.SH",
        "cls",
        [
            _make_record(
                dataset_id="news_text_kb.news_telegraph",
                table_name="text_items",
                source="cls",
                upstream_id="cls:1001",
                raw_obj={"title": "贵州茅台盘中简讯"},
                units_json={},
                basis="official_release",
                available_at="2026-03-02T07:09:30+00:00",
                ingested_at="2026-03-02T07:09:35+00:00",
                historical_pit_verified=1,
                fields={
                    "item_id": "cls-1001",
                    "category": "telegraph",
                    "symbol": "600519.SH",
                    "title": "贵州茅台盘中简讯",
                    "publisher": "财联社",
                    "url": "https://example.com/cls/1001",
                    "business_date": "2026-03-02",
                    "published_at": "2026-03-02T07:09:30+00:00",
                    "summary": "贵州茅台盘中交投活跃",
                    "body_text": "正文内容",
                },
            )
        ],
    )

    reader = LocalDataReader(
        store.root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: now,
    )

    # Daily bars hit + source pinning
    hit_daily = reader.read_for_business_query(
        BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "start_date": "2026-03-02",
                "end_date": "2026-03-02",
                "frequency": "daily",
                "adjustment": "none",
            },
            required_semantics="cn_stock_daily_cny_share_v1",
        )
    )
    assert hit_daily is not None
    assert hit_daily.provider_id == "akshare"
    assert hit_daily.metadata["local_store_hit"] is True
    assert hit_daily.rows[0]["close"] == 1520.5

    # Pinned to baostock with allow_fallback=False must reject akshare-only row
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                source="baostock",
                allow_fallback=False,
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
            )
        )
        is None
    )

    # tinysoft / unverified unit rejected under cn_stock_daily_cny_share_v1
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "000001.SZ",
                    "asset_type": "stock",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
                required_semantics="cn_stock_daily_cny_share_v1",
            )
        )
        is None
    )

    # Strict missing expected dates rejected, allow_stale permitted
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-03",
                },
                quality="strict",
            )
        )
        is None
    )
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-03",
                },
                purpose="display",
                quality="allow_stale",
            )
        )
        is not None
    )

    # Strict open gap rejection (record an open gap for 2026-03-03 and check strict miss)
    store.detect_gaps(
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        [datetime(2026, 3, 2).date(), datetime(2026, 3, 3).date()],
        source="akshare",
        record_to_catalog=True,
    )
    assert reader._has_open_gaps(
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        "akshare",
        "2026-03-02",
        "2026-03-03",
        None,
    )
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-03",
                },
                quality="strict",
            )
        )
        is None
    )

    # Minute bars hit
    hit_min = reader.read_for_business_query(
        BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "600519.SH",
                "frequency": "1m",
                "start_date": "2026-03-02",
                "end_date": "2026-03-02",
            },
            purpose="display",
            quality="allow_stale",
        )
    )
    assert hit_min is not None
    assert hit_min.provider_id == "akshare_minute"

    # Financials PIT filter: future release excluded when as_of < available_at
    hit_fin = reader.read_for_business_query(
        BusinessQuery(
            capability="financials",
            parameters={"asset": "600519.SH"},
            as_of="2026-03-01T00:00:00+00:00",
        )
    )
    assert hit_fin is not None
    assert len(hit_fin.rows) == 1
    assert hit_fin.rows[0]["report_period"] == "2025-12-31"

    # Non-PIT record must return None under as_of
    _commit_items(
        store,
        "financials_fundamentals.financial_statements",
        "000001.SZ",
        "baostock",
        [
            _make_record(
                dataset_id="financials_fundamentals.financial_statements",
                table_name="financial_records",
                source="baostock",
                upstream_id="fin:000001.SZ:2025-12-31:roe",
                raw_obj={"roe": 0.12},
                units_json={"roe": {"unit": "ratio", "currency": None}},
                basis="first_observed",
                available_at=None,
                ingested_at=fresh_iso,
                historical_pit_verified=0,
                fields={
                    "symbol": "000001.SZ",
                    "statement": "dupont",
                    "report_period": "2025-12-31",
                    "pub_date": None,
                    "business_date": "2025-12-31",
                    "metric": "roe",
                    "value_num": 0.12,
                    "value_text": None,
                    "currency": "CNY",
                },
            )
        ],
    )
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="financials",
                parameters={"asset": "000001.SZ"},
                as_of="2026-03-01T00:00:00+00:00",
            )
        )
        is None
    )

    # Fund data + Macro + Snapshot + News
    hit_fund = reader.read_for_business_query(
        BusinessQuery(
            capability="fund_data",
            parameters={"code": "510300.SH", "dataset": "fund_nav"},
            purpose="display",
            quality="allow_stale",
        )
    )
    assert hit_fund is not None and hit_fund.rows[0]["value_num"] == 3.85

    hit_macro = reader.read_for_business_query(
        BusinessQuery(
            capability="factor_macro",
            parameters={"series": "gdp"},
            as_of="2026-02-01T00:00:00+00:00",
        )
    )
    assert hit_macro is not None and hit_macro.rows[0]["value"] == 5.0

    hit_snap = reader.read_for_business_query(
        BusinessQuery(capability="market_snapshot", parameters={}, quality="strict")
    )
    assert hit_snap is not None and hit_snap.rows[0]["price"] == 1520.5

    hit_news = reader.read_for_business_query(
        BusinessQuery(capability="search_news", parameters={"query": "贵州茅台"}, quality="strict")
    )
    assert hit_news is not None and hit_news.rows[0]["id"] == "cls-1001"

    # News TTL (60s): 65s later strict must miss, allow_stale hits
    later_reader = LocalDataReader(
        store.root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: datetime(2026, 3, 2, 7, 11, 5, tzinfo=UTC),
    )
    assert (
        later_reader.read_for_business_query(
            BusinessQuery(
                capability="search_news", parameters={"query": "贵州茅台"}, quality="strict"
            )
        )
        is None
    )
    assert (
        later_reader.read_for_business_query(
            BusinessQuery(
                capability="search_news",
                parameters={"query": "贵州茅台"},
                purpose="display",
                quality="allow_stale",
            )
        )
        is not None
    )

    # Refresh=True and disabled reader always return None safely
    assert (
        reader.read_for_business_query(
            BusinessQuery(capability="market_snapshot", parameters={}, refresh=True)
        )
        is None
    )
    disabled = LocalDataReader(tmp_path / "missing-workdisk", enabled=False, require_workdisk=True)
    assert (
        disabled.read_for_business_query(BusinessQuery(capability="market_snapshot", parameters={}))
        is None
    )
    assert (
        LocalDataReader(
            tmp_path / "nonexistent-workdisk", enabled=True, require_workdisk=True
        ).read_for_business_query(BusinessQuery(capability="market_snapshot", parameters={}))
        is None
    )

    # Stale market snapshot (>900s) misses strict when only stale exists
    stale_store = _setup_tmp_store(tmp_path, "stale-workdisk")
    _commit_items(
        stale_store,
        "market_quotes_indices.market_overview",
        "snapshot",
        "akshare",
        [
            _make_record(
                dataset_id="market_quotes_indices.market_overview",
                table_name="market_snapshots",
                source="akshare",
                upstream_id="snap:snapshot:AAPL",
                raw_obj={"symbol": "AAPL", "price": 210.0},
                units_json={},
                basis="first_observed",
                available_at=stale_iso,
                ingested_at=stale_iso,
                historical_pit_verified=1,
                fields={
                    "snapshot_key": "snapshot",
                    "business_date": "2026-03-02",
                    "item_key": "AAPL",
                    "snapshot_id": "22222222-2222-2222-2222-222222222222",
                    "payload_json": {"symbol": "AAPL", "name": "Apple", "price": 210.0},
                },
            )
        ],
    )
    stale_reader = LocalDataReader(
        stale_store.root, enabled=True, require_workdisk=False, clock=lambda: now
    )
    assert (
        stale_reader.read_for_business_query(
            BusinessQuery(capability="market_snapshot", parameters={}, quality="strict")
        )
        is None
    )


def test_datahub_precedence_authorization_and_snapshot_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "app-data")
    wd_store = _setup_tmp_store(tmp_path, "workdisk")
    now = datetime(2026, 3, 2, 7, 10, 0, tzinfo=UTC)
    _commit_items(
        wd_store,
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        "akshare",
        [
            _bar_record(
                symbol="600519.SH",
                trade_date="2026-03-02",
                source="akshare",
                close=1530.0,
                available_at="2026-03-02T07:05:00+00:00",
                ingested_at="2026-03-02T07:06:00+00:00",
            )
        ],
    )
    reader = LocalDataReader(wd_store.root, enabled=True, require_workdisk=False, clock=lambda: now)

    hub = DataHub(store, local_reader=reader)
    sid = store.create("fingpt", "local-store test")["id"]
    live_calls: list[str] = []

    async def fake_fetch(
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
            rows=[{"symbol": "600519.SH", "trade_date": "2026-03-02", "close": 9999.0}],
            fields={"symbol": "symbol", "trade_date": "date", "close": "close"},
            raw=[b'[{"close": 9999.0}]'],
            source_url="https://live.example/bars",
            status="complete",
        )

    monkeypatch.setattr(hub, "_fetch_with_execution_health", fake_fetch)

    # 1) LocalDataReader hits BEFORE Live provider & publishes clean snapshot
    result = asyncio.run(
        hub.query(
            sid,
            "call-local-1",
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "asset_type": "stock",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
                required_semantics="cn_stock_daily_cny_share_v1",
            ),
        )
    )
    assert result["sample"][0]["close"] == 1530.0
    assert hub.rows(sid, result["dataset_id"])["items"][0]["close"] == 1530.0
    assert live_calls == []
    snap = hub.detail(sid, result["dataset_id"])
    assert snap["provider"] == "akshare"

    # 2) Revoked / denied source via _authorize_query(storage_read=True) rejects local hit
    denied_sources = {"akshare"}

    def _admission(_sid: str, _q: Any, res: Any) -> None:
        if res.provider_id in denied_sources:
            raise StoreError("来源已禁用", "data_outside_declared_scope", 403)

    hub.admission = _admission
    with pytest.raises(StoreError):
        asyncio.run(
            hub.query(
                sid,
                "call-local-denied",
                BusinessQuery(
                    capability="market_bars",
                    source="akshare",
                    allow_fallback=False,
                    parameters={
                        "asset": "600519.SH",
                        "start_date": "2026-03-02",
                        "end_date": "2026-03-02",
                    },
                ),
            )
        )
    denied_sources.clear()

    # 3) _warehouse_read beats LocalDataReader when warehouse is configured and returns rows
    class _FakeWarehouse:
        def read(self, query: Any, source: str, digest: str) -> Result | None:
            return Result(
                provider_id=source,
                rows=[{"symbol": "600519.SH", "trade_date": "2026-03-02", "close": 1600.0}],
                fields={"symbol": "symbol", "trade_date": "date", "close": "close"},
                raw=[b'[{"close": 1600.0}]'],
                source_url="warehouse://local",
                status="complete",
            )

    hub_with_wh = DataHub(store, warehouse=_FakeWarehouse(), local_reader=reader)
    hub_with_wh.storage_runner = StorageRunner()
    wh_sid = store.create("fingpt", "wh test")["id"]
    monkeypatch.setattr(hub_with_wh, "_fetch_with_execution_health", fake_fetch)
    wh_res = asyncio.run(
        hub_with_wh.query(
            wh_sid,
            "call-wh-1",
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
            ),
        )
    )
    assert wh_res["sample"][0]["close"] == 1600.0
    assert live_calls == []

    # 4) refresh=True bypasses LocalDataReader and invokes live fetch
    ref_sid = store.create("fingpt", "refresh test")["id"]
    refreshed = asyncio.run(
        hub.query(
            ref_sid,
            "call-refresh-1",
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
                refresh=True,
            ),
        )
    )
    assert refreshed["sample"][0]["close"] == 9999.0
    assert len(live_calls) == 1

    # 5) DataHub without local_reader never touches /Volumes/WorkDisk
    isolated_hub = DataHub(Store(tmp_path / "isolated-app"))
    assert isolated_hub.local_reader is None


def test_market_service_cold_start_local_reader_fallback(tmp_path: Path) -> None:
    # Isolated MarketService without local_reader
    plain_market = MarketService(tmp_path / "plain-market")
    assert plain_market.local_reader is None
    assert plain_market.overview()["sections"]["indices"]["status"] == "unavailable"

    # MarketService with populated local_reader falls back on cold start without network
    wd_store = _setup_tmp_store(tmp_path, "workdisk")
    now = datetime(2026, 3, 2, 7, 10, 0, tzinfo=UTC)
    fresh_iso = "2026-03-02T07:09:00+00:00"
    _commit_items(
        wd_store,
        "market_quotes_indices.market_overview",
        "indices",
        "akshare",
        [
            _make_record(
                dataset_id="market_quotes_indices.market_overview",
                table_name="market_snapshots",
                source="akshare",
                upstream_id="snap:indices:000001.SH",
                raw_obj={"symbol": "000001.SH", "price": 3350.2},
                units_json={},
                basis="first_observed",
                available_at=fresh_iso,
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "snapshot_key": "indices",
                    "business_date": "2026-03-02",
                    "item_key": "000001.SH",
                    "snapshot_id": "33333333-3333-3333-3333-333333333333",
                    "payload_json": {
                        "symbol": "000001.SH",
                        "name": "上证指数",
                        "price": 3350.2,
                        "change_pct": 0.85,
                    },
                },
            )
        ],
    )
    reader = LocalDataReader(wd_store.root, enabled=True, require_workdisk=False, clock=lambda: now)
    market = MarketService(tmp_path / "cache-market", local_reader=reader)
    overview = market.overview()
    indices_sec = overview["sections"]["indices"]
    assert indices_sec["stale"] is True
    assert indices_sec["row_count"] == 1
    assert indices_sec["snapshot_id"] == "33333333-3333-3333-3333-333333333333"


def test_local_store_api_routes_resident_service_only_and_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RWB_LOCAL_DATA_READ_ENABLED", raising=False)
    monkeypatch.delenv("RWB_LOCAL_DATA_SYNC_ENABLED", raising=False)

    # Default ResearchService in tmp_path does NOT enable WorkDisk auto-touch
    default_store = Store(tmp_path / "default-store")
    default_service = ResearchService(
        _NoopNative(),
        default_store,
        mcp_keyring_backend=_MemoryVault(),
        delivery_keyring_backend=_MemoryVault(),
    )
    assert default_service.local_reader is None
    assert default_service.local_sync is None

    # Configured tmp_path LocalDataStore + LocalDataReader + LocalSyncScheduler
    wd_store = _setup_tmp_store(tmp_path, "workdisk")
    wd_store.detect_gaps(
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        [datetime(2026, 3, 2).date()],
        source="akshare",
        record_to_catalog=True,
    )
    reader = LocalDataReader(wd_store.root, enabled=True, require_workdisk=False)
    engine = LocalSyncEngine(wd_store)
    scheduler = LocalSyncScheduler(engine, interval_seconds=300.0)

    service = ResearchService(
        _NoopNative(),
        Store(tmp_path / "app-store"),
        mcp_keyring_backend=_MemoryVault(),
        delivery_keyring_backend=_MemoryVault(),
        local_reader=reader,
        local_sync=scheduler,
    )
    app = create_app(service)

    with TestClient(app) as client:
        # 1) GET status
        status_resp = client.get("/api/research/data/local-store/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["workdisk"]["verified"] is True
        assert status_data["scheduler"]["active"] is False
        assert "password" not in json.dumps(status_data).lower()

        # 2) GET gaps
        gaps_resp = client.get(
            "/api/research/data/local-store/datasets/market_quotes_indices.stock_daily.none/gaps",
            params={"symbol": "600519.SH", "limit": 10},
        )
        assert gaps_resp.status_code == 200
        gaps_data = gaps_resp.json()
        assert gaps_data["count"] == 1
        assert gaps_data["items"][0]["scope_key"] == "600519.SH"

        # 3) POST sync requires X-Research-User-Action: ?1
        denied_resp = client.post(
            "/api/research/data/local-store/sync",
            json={"datasets": ["market_quotes_indices.stock_daily.none"], "dry_run": True},
        )
        assert denied_resp.status_code == 403

        # 4) POST sync rejects > 16 KiB payload
        huge_body = json.dumps(
            {
                "datasets": ["market_quotes_indices.stock_daily.none"],
                "symbols": ["600519.SH"] * 2000,
            }
        )
        assert len(huge_body.encode("utf-8")) > 16 * 1024
        too_large_resp = client.post(
            "/api/research/data/local-store/sync",
            headers={
                "X-Research-User-Action": "?1",
                "Content-Type": "application/json",
            },
            content=huge_body,
        )
        assert too_large_resp.status_code == 413

        # 5) POST sync succeeds with valid action header & bounded dry_run body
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
        sync_payload = ok_sync.json()
        assert sync_payload["status"] == "succeeded"
        assert sync_payload["dry_run"] is True

        # 6) Resident activity witness includes local_data_sync
        resident_resp = client.get("/api/research/resident")
        assert resident_resp.status_code == 200
        resident_data = resident_resp.json()
        assert "local_data_sync" in resident_data["activity_witness"]["checks"]
        assert resident_data["activity_witness"]["checks"]["local_data_sync"] is False

        # Manual HTTP sync activity witness via is_local_sync_active()
        monkeypatch.setattr(sync_engine, "is_local_sync_active", lambda: True, raising=False)
        active_res = client.get("/api/research/resident")
        assert active_res.status_code == 200
        assert active_res.json()["activity_witness"]["checks"]["local_data_sync"] is True
        monkeypatch.setattr(sync_engine, "is_local_sync_active", lambda: False, raising=False)

        # POST sync rejects impossible calendar dates and inverted date ranges (even with dry_run)
        bad_cal = client.post(
            "/api/research/data/local-store/sync",
            headers={"X-Research-User-Action": "?1"},
            json={"start_date": "2026-02-30", "dry_run": True},
        )
        assert bad_cal.status_code == 422

        bad_range = client.post(
            "/api/research/data/local-store/sync",
            headers={"X-Research-User-Action": "?1"},
            json={"start_date": "2026-03-10", "end_date": "2026-03-01", "dry_run": True},
        )
        assert bad_range.status_code == 422

        # Scheduler job is registered and removed cleanly on close
        assert service.automations.scheduler is not None
        assert service.automations.scheduler.get_job("local-data-sync") is not None

    # After TestClient exit (service.close() ran), scheduler job is gone
    assert service.automations.scheduler is None or (
        service.automations.scheduler.get_job("local-data-sync") is None
    )

    # 7) service_only=True denies /api/research/data/local-store/*
    service_only_svc = ResearchService(
        _NoopNative(),
        Store(tmp_path / "svc-only-store"),
        mcp_keyring_backend=_MemoryVault(),
        delivery_keyring_backend=_MemoryVault(),
        local_reader=reader,
    )
    service_only_svc.service_only = True
    so_app = create_app(service_only_svc)
    with TestClient(so_app) as so_client:
        so_status = so_client.get("/api/research/data/local-store/status")
        assert so_status.status_code == 403
        so_sync = so_client.post(
            "/api/research/data/local-store/sync",
            headers={"X-Research-User-Action": "?1"},
            json={"dry_run": True},
        )
        assert so_sync.status_code == 403


def test_cli_local_data_all_commands(tmp_path: Path) -> None:
    runner = CliRunner()
    root = tmp_path / "cli-workdisk"

    # 1) estimate
    res_est = runner.invoke(cli, ["local-data", "estimate", "--json"])
    assert res_est.exit_code == 0, res_est.output
    est_json = json.loads(res_est.output)
    assert est_json["full_1y_gb"][0] > est_json["lightweight_1y_gb"][0] > 0

    # 2) init
    res_init = runner.invoke(
        cli, ["local-data", "init", "--root", str(root), "--no-require-workdisk", "--json"]
    )
    assert res_init.exit_code == 0, res_init.output
    assert json.loads(res_init.output)["verified"] is True

    # Seed one record and a cache file to test read / gaps / import-cache / sync / backfill
    store = LocalDataStore(root, require_workdisk=False, min_free_bytes=1024)
    _commit_items(
        store,
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        "akshare",
        [
            _bar_record(
                symbol="600519.SH",
                trade_date="2026-03-02",
                source="akshare",
                close=1510.0,
            )
        ],
    )
    data_home = tmp_path / "data-home"
    cache_dir = data_home / "market-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "overview.json").write_text(
        json.dumps(
            {
                "updated_at": "2026-03-02T07:05:00+00:00",
                "items": [
                    {
                        "symbol": "000001.SH",
                        "name": "上证指数",
                        "price": 3340.0,
                        "change_pct": 0.4,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 3) status
    res_status = runner.invoke(
        cli, ["local-data", "status", "--root", str(root), "--no-require-workdisk", "--json"]
    )
    assert res_status.exit_code == 0, res_status.output
    assert json.loads(res_status.output)["workdisk"]["verified"] is True

    # 4) read
    res_read = runner.invoke(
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
    assert res_read.exit_code == 0, res_read.output
    read_json = json.loads(res_read.output)
    assert read_json["total_count"] == 1
    assert read_json["records"][0]["close"] == 1510.0

    # 5) gaps (--detect + list)
    res_gaps_detect = runner.invoke(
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
            "--detect",
            "--start-date",
            "2026-03-02",
            "--end-date",
            "2026-03-03",
            "--json",
        ],
    )
    assert res_gaps_detect.exit_code == 0, res_gaps_detect.output
    assert json.loads(res_gaps_detect.output)["missing_dates"] == ["2026-03-03"]

    res_gaps_list = runner.invoke(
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
            "--json",
        ],
    )
    assert res_gaps_list.exit_code == 0, res_gaps_list.output
    assert json.loads(res_gaps_list.output)["count"] >= 1

    # 6) import-cache
    res_imp = runner.invoke(
        cli,
        [
            "local-data",
            "import-cache",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--data-home",
            str(data_home),
            "--json",
        ],
    )
    assert res_imp.exit_code == 0, res_imp.output
    imp_json = json.loads(res_imp.output)
    assert imp_json["status"] in {"succeeded", "completed", "partial", "empty", "skipped"}

    # 7) sync (--dry-run)
    res_sync = runner.invoke(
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
    assert res_sync.exit_code == 0, res_sync.output
    sync_json = json.loads(res_sync.output)
    assert sync_json["status"] == "succeeded"
    assert sync_json["dry_run"] is True

    # 8) backfill
    res_bf = runner.invoke(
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
            "2026-03-02",
            "--end-date",
            "2026-03-03",
            "--json",
        ],
    )
    assert res_bf.exit_code == 0, res_bf.output
    assert json.loads(res_bf.output)["dataset_id"] == "market_quotes_indices.stock_daily.none"

    # 9) --symbols alias and clean stdout JSON in real CLI subprocess (logs kept off stdout)
    res_symbols = runner.invoke(
        cli,
        [
            "local-data",
            "sync",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--dataset",
            "market_quotes_indices.stock_daily.none",
            "--symbols",
            "600519.SH,000001.SZ",
            "--dry-run",
            "--json",
        ],
    )
    assert res_symbols.exit_code == 0, res_symbols.output
    assert json.loads(res_symbols.output)["status"] == "succeeded"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.cli.main",
            "local-data",
            "sync",
            "--root",
            str(root),
            "--no-require-workdisk",
            "--dataset",
            "market_quotes_indices.stock_daily.none",
            "--symbols",
            "600519.SH",
            "--dry-run",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    parsed_stdout = json.loads(proc.stdout)
    assert parsed_stdout["status"] == "succeeded"
    assert parsed_stdout["dry_run"] is True


def test_gate_repairs_storage_read_digest_ordering_frequency_and_ext_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "app-data")
    wd_store = _setup_tmp_store(tmp_path, "workdisk")
    now = datetime(2026, 3, 2, 7, 10, 0, tzinfo=UTC)
    fresh_iso = "2026-03-02T07:06:00+00:00"

    # Seed both akshare and baostock bars for 600519.SH, plus bea_archive and two ext_wgc datasets
    _commit_items(
        wd_store,
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        "akshare",
        [
            _bar_record(
                symbol="600519.SH",
                trade_date="2026-03-02",
                source="akshare",
                close=1530.0,
                available_at="2026-03-02T07:05:00+00:00",
                ingested_at=fresh_iso,
            )
        ],
    )
    _commit_items(
        wd_store,
        "market_quotes_indices.stock_daily.none",
        "600519.SH",
        "baostock",
        [
            _bar_record(
                symbol="600519.SH",
                trade_date="2026-03-02",
                source="baostock",
                close=1535.0,
                available_at="2026-03-02T07:05:00+00:00",
                ingested_at=fresh_iso,
            )
        ],
    )
    _commit_items(
        wd_store,
        "macro_edb.bea_archive",
        "us_real_gdp_qoq_saar",
        "bea_archive",
        [
            _make_record(
                dataset_id="macro_edb.bea_archive",
                table_name="macro_series",
                source="bea_archive",
                upstream_id="bea_archive:us_real_gdp_qoq_saar:2024-06-30",
                raw_obj={"value": 2.8},
                units_json={"value": {"unit": "percent", "currency": None}},
                basis="official_archived_release",
                available_at="2024-07-25T12:30:00+00:00",
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "series_key": "us_real_gdp_qoq_saar",
                    "frequency": "quarterly",
                    "reference_period": "2024-06-30",
                    "release_version": "initial_2024_07",
                    "business_date": "2024-06-30",
                    "value_num": 2.8,
                    "payload_json": {"series_key": "us_real_gdp_qoq_saar", "value": 2.8},
                },
            )
        ],
    )
    _commit_items(
        wd_store,
        "macro_edb.global_edb",
        "gold_etf",
        "ext_wgc",
        [
            _make_record(
                dataset_id="macro_edb.global_edb",
                table_name="macro_series",
                source="ext_wgc",
                upstream_id="ext_wgc:etf-holdings",
                raw_obj={"series": "gold_etf", "tonnes": 3100.0},
                units_json={"value": {"unit": "tonnes", "currency": None}},
                basis="official_release",
                available_at=fresh_iso,
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "series_key": "gold_etf",
                    "frequency": "monthly",
                    "reference_period": "2026-02",
                    "release_version": "v1",
                    "business_date": "2026-02-28",
                    "value_num": 3100.0,
                    "payload_json": {"dataset": "etf-holdings", "tonnes": 3100.0},
                },
            ),
            _make_record(
                dataset_id="macro_edb.global_edb",
                table_name="macro_series",
                source="ext_wgc",
                upstream_id="ext_wgc:etf-flows",
                raw_obj={"series": "gold_etf", "tonnes": 42.5},
                units_json={"value": {"unit": "tonnes", "currency": None}},
                basis="official_release",
                available_at=fresh_iso,
                ingested_at=fresh_iso,
                historical_pit_verified=1,
                fields={
                    "series_key": "gold_etf",
                    "frequency": "monthly",
                    "reference_period": "2026-02",
                    "release_version": "v2",
                    "business_date": "2026-02-28",
                    "value_num": 42.5,
                    "payload_json": {"dataset": "etf-flows", "tonnes": 42.5},
                },
            ),
        ],
    )

    reader = LocalDataReader(wd_store.root, enabled=True, require_workdisk=False, clock=lambda: now)

    # 1) Weekly/monthly frequencies must NOT map to bars_daily
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "frequency": "weekly",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
            )
        )
        is None
    )
    assert (
        reader.read_for_business_query(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "600519.SH",
                    "frequency": "monthly",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
            )
        )
        is None
    )

    # 2) Preferred source ordering when allow_fallback=True
    baostock_pref = reader.read_for_business_query(
        BusinessQuery(
            capability="market_bars",
            source="baostock",
            allow_fallback=True,
            parameters={
                "asset": "600519.SH",
                "start_date": "2026-03-02",
                "end_date": "2026-03-02",
            },
        )
    )
    assert baostock_pref is not None
    assert baostock_pref.provider_id == "baostock"
    assert baostock_pref.rows[0]["close"] == 1535.0

    # 3) external_data ext_dataset isolation
    flows_hit = reader.read_for_business_query(
        BusinessQuery(
            capability="external_data",
            source="ext_wgc",
            allow_fallback=False,
            parameters={
                "dataset": "etf-flows",
                "arguments_json": json.dumps({"series": "gold_etf"}),
            },
        )
    )
    assert flows_hit is not None
    assert len(flows_hit.rows) == 1
    assert flows_hit.rows[0]["value"] == 42.5

    # 4) DataHub storage_read gate permits bea_archive local PIT hit without calling live
    hub = DataHub(store, local_reader=reader)
    sid = store.create("fingpt", "gate repairs")["id"]
    live_calls: list[str] = []

    async def fake_fetch(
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
            rows=[{"symbol": "600519.SH", "trade_date": "2026-03-02", "close": 8888.0}],
            fields={"symbol": "symbol", "trade_date": "date", "close": "close"},
            raw=[b'[{"close": 8888.0}]'],
            source_url="https://live.example/bars",
            status="complete",
        )

    monkeypatch.setattr(hub, "_fetch_with_execution_health", fake_fetch)

    bea_res = asyncio.run(
        hub.query(
            sid,
            "call-bea-local",
            BusinessQuery(
                capability="factor_macro",
                source="bea_archive",
                allow_fallback=False,
                parameters={
                    "series": "us_real_gdp_qoq_saar",
                    "start_date": "2024-06-30",
                    "end_date": "2024-06-30",
                },
                as_of="2024-08-01T00:00:00+00:00",
            ),
        )
    )
    assert bea_res["provider"] == "bea_archive"
    assert bea_res["sample"][0]["value"] == 2.8
    assert live_calls == []

    # 5) Bound digest invalidation -> MISS + fall through to live fetch instead of 409
    digest_box = {"val": "digest-v1"}
    orig_digest = hub.source_configuration_digest
    monkeypatch.setattr(
        hub,
        "source_configuration_digest",
        lambda src: digest_box["val"] if src == "akshare" else orig_digest(src),
    )
    first_hit = asyncio.run(
        hub.query(
            sid,
            "call-digest-1",
            BusinessQuery(
                capability="market_bars",
                source="akshare",
                allow_fallback=False,
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
            ),
        )
    )
    assert first_hit["sample"][0]["close"] == 1530.0
    assert live_calls == []

    digest_box["val"] = "digest-v2"
    rotated_res = asyncio.run(
        hub.query(
            sid,
            "call-digest-2",
            BusinessQuery(
                capability="market_bars",
                source="akshare",
                allow_fallback=False,
                parameters={
                    "asset": "600519.SH",
                    "start_date": "2026-03-02",
                    "end_date": "2026-03-02",
                },
            ),
        )
    )
    assert rotated_res["sample"][0]["close"] == 8888.0
    assert live_calls == ["akshare"]


def test_local_reader_bridges_market_intraday_and_suffixed_fund_code(tmp_path):
    store = LocalDataStore(tmp_path / "local-store", require_workdisk=False, min_free_bytes=1024)
    store.initialize()
    now = datetime(2026, 3, 2, 10, 0, 0, tzinfo=UTC)
    reader = LocalDataReader(store.root, enabled=True, require_workdisk=False, clock=lambda: now)

    _commit_items(
        store,
        "market_quotes_indices.stock_minute.1m.none",
        "600519.SH",
        "akshare_minute",
        [
            _make_record(
                dataset_id="market_quotes_indices.stock_minute.1m.none",
                table_name="bars_minute",
                source="akshare_minute",
                upstream_id=f"akshare_minute:600519.SH:{bar_ts}",
                raw_obj={"bar_ts": bar_ts, "close": close},
                ingested_at=now.isoformat(),
                fields={
                    "symbol": "600519.SH",
                    "bar_ts": bar_ts,
                    "trade_date": "2026-03-02",
                    "cycle": "1m",
                    "adjustment": "none",
                    "open": close - 4.0,
                    "high": close + 1.0,
                    "low": close - 5.0,
                    "close": close,
                    "volume": 1000.0,
                    "amount": close * 1000.0,
                },
            )
            for bar_ts, close in (
                ("2026-03-02T09:31:00+08:00", 1504.0),
                ("2026-03-02T09:35:00+08:00", 1509.0),
                ("2026-03-02T10:05:00+08:00", 1511.0),
            )
        ],
    )

    intraday_hit = reader.read_for_business_query(
        BusinessQuery(
            capability="market_intraday",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "begin": "2026-03-02 09:30:00",
                "end": "2026-03-02 09:40:00",
            },
            purpose="display",
            quality="allow_stale",
        )
    )
    assert intraday_hit is not None
    assert intraday_hit.provider_id == "akshare_minute"
    assert [r["bar_ts"] for r in intraday_hit.rows] == [
        "2026-03-02T01:31:00+00:00",
        "2026-03-02T01:35:00+00:00",
    ]

    # Index intraday has no canonical local minute table -> cleanly returns None
    index_miss = reader.read_for_business_query(
        BusinessQuery(
            capability="market_intraday",
            parameters={
                "asset": "000300.SH",
                "asset_type": "index",
                "begin": "2026-03-02 09:30:00",
                "end": "2026-03-02 09:40:00",
            },
            purpose="display",
            quality="allow_stale",
        )
    )
    assert index_miss is None

    # Suffixed fund code (e.g., 510300.SH from get_fund_kline) hits 6-digit fund_records
    _commit_items(
        store,
        "financials_fundamentals.fund_nav",
        "510300",
        "eastmoney_fund",
        [
            _make_record(
                dataset_id="financials_fundamentals.fund_nav",
                table_name="fund_records",
                source="eastmoney_fund",
                upstream_id="eastmoney_fund:510300:2026-03-02",
                raw_obj={"fund_code": "510300", "unit_nav": 4.123},
                ingested_at=now.isoformat(),
                fields={
                    "fund_code": "510300",
                    "record_type": "nav",
                    "business_date": "2026-03-02",
                    "item_key": "unit_nav",
                    "payload_json": {"fund_code": "510300", "unit_nav": 4.123},
                },
            )
        ],
    )
    fund_hit = reader.read_for_business_query(
        BusinessQuery(
            capability="fund_data",
            parameters={
                "code": "510300.SH",
                "dataset": "nav",
                "start_date": "2026-03-02",
                "end_date": "2026-03-02",
            },
            purpose="display",
            quality="allow_stale",
        )
    )
    assert fund_hit is not None
    assert fund_hit.provider_id == "eastmoney_fund"
    assert fund_hit.rows[0]["unit_nav"] == 4.123


def test_local_data_reader_unified_lake_multi_asset_and_pit(tmp_path: Path) -> None:
    """P2: LocalDataReader reads HK/US stocks, global commodities, futures, bonds & fund NAV directly from PIT lake."""
    import sqlite3
    from datetime import UTC, datetime

    from app.research_web.datahub.contracts import BusinessQuery
    from app.research_web.local_store.reader import LocalDataReader

    lake_root = tmp_path / "unified_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript("""
            CREATE TABLE trading_calendar (
                market TEXT NOT NULL, trade_date TEXT NOT NULL, is_trading_day INTEGER NOT NULL,
                PRIMARY KEY (market, trade_date)
            );
            CREATE TABLE sync_gaps (
                gap_id INTEGER PRIMARY KEY AUTOINCREMENT,
                dataset_key TEXT NOT NULL, symbol TEXT NOT NULL, missing_date TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'open'
            );
            CREATE TABLE adjustment_factors (
                symbol TEXT NOT NULL, trade_date TEXT NOT NULL, adj_factor REAL NOT NULL,
                cum_factor REAL NOT NULL, available_at TEXT NOT NULL,
                PRIMARY KEY (symbol, trade_date)
            );
            CREATE TABLE bars_daily_raw (
                symbol TEXT NOT NULL, trade_date TEXT NOT NULL, asset_type TEXT NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                preclose REAL, volume REAL, amount REAL, turnover_rate_pct REAL, pct_chg REAL,
                pe_ttm REAL, pb_mrq REAL, ps_ttm REAL, is_st INTEGER NOT NULL DEFAULT 0,
                available_at TEXT NOT NULL, pit_basis TEXT NOT NULL, source TEXT NOT NULL,
                PRIMARY KEY (symbol, trade_date)
            );
            CREATE TABLE derivatives_daily_raw (
                symbol TEXT NOT NULL, trade_date TEXT NOT NULL, contract_type TEXT NOT NULL,
                open REAL, high REAL, low REAL, close REAL NOT NULL, settle REAL,
                volume REAL, open_interest REAL, amount REAL, pct_chg REAL,
                available_at TEXT NOT NULL, pit_basis TEXT NOT NULL, source TEXT NOT NULL,
                PRIMARY KEY (symbol, trade_date)
            );
            CREATE TABLE bond_daily_raw (
                symbol TEXT NOT NULL, trade_date TEXT NOT NULL, bond_type TEXT NOT NULL,
                open REAL, high REAL, low REAL, close REAL NOT NULL, clean_price REAL,
                dirty_price REAL, ytm REAL, volume REAL, amount REAL, conv_premium_pct REAL,
                available_at TEXT NOT NULL, pit_basis TEXT NOT NULL, source TEXT NOT NULL,
                PRIMARY KEY (symbol, trade_date)
            );
            CREATE TABLE fund_records_pit (
                symbol TEXT NOT NULL, business_date TEXT NOT NULL, available_at TEXT NOT NULL,
                pit_basis TEXT NOT NULL, record_type TEXT NOT NULL, item_key TEXT NOT NULL,
                unit_nav REAL, acc_nav REAL, shares REAL, payload_json TEXT, source TEXT NOT NULL,
                PRIMARY KEY (symbol, business_date, record_type, item_key)
            );
            """)
        conn.execute(
            "INSERT INTO trading_calendar VALUES ('HK','2026-12-18',1), ('US','2026-12-18',1), ('CN','2026-12-18',1)"
        )
        conn.executemany(
            """
            INSERT INTO bars_daily_raw (
                symbol, trade_date, asset_type, open, high, low, close, volume, amount,
                available_at, pit_basis, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "00700.HK",
                    "2026-12-18",
                    "hk_stock",
                    418.0,
                    422.0,
                    417.0,
                    420.0,
                    1.5e7,
                    6.3e9,
                    "2026-12-18",
                    "exchange_close",
                    "sina_hk_market_center",
                ),
                (
                    "AAPL.US",
                    "2026-12-18",
                    "us_stock",
                    331.7,
                    339.0,
                    330.1,
                    337.76,
                    4.2e7,
                    None,
                    "2026-12-18",
                    "exchange_close",
                    "sina_us_category",
                ),
                (
                    "XAUUSD",
                    "2026-12-18",
                    "commodity",
                    3697.0,
                    3712.0,
                    3628.0,
                    3658.02,
                    0.0,
                    None,
                    "2026-12-18",
                    "exchange_close",
                    "sina_global_futures",
                ),
                (
                    "GC.CMX",
                    "2026-12-18",
                    "commodity",
                    4620.0,
                    4655.0,
                    4601.0,
                    4638.5,
                    12000.0,
                    None,
                    "2026-12-18",
                    "exchange_close",
                    "sina_global_futures",
                ),
            ],
        )
        conn.execute("""
            INSERT INTO derivatives_daily_raw (
                symbol, trade_date, contract_type, open, high, low, close, settle,
                volume, open_interest, amount, pct_chg, available_at, pit_basis, source
            ) VALUES ('TL0.FUT', '2026-12-18', 'futures', 119.6, 119.61, 119.03, 119.14, NULL, 128505, 206458, NULL, -0.3, '2026-12-18', 'exchange_close', 'akshare_futures_main_sina')
            """)
        conn.execute("""
            INSERT INTO bond_daily_raw (
                symbol, trade_date, bond_type, open, high, low, close, clean_price, dirty_price,
                ytm, volume, amount, conv_premium_pct, available_at, pit_basis, source
            ) VALUES ('113052.SH', '2026-12-18', 'convertible', 116.3, 117.1, 116.0, 116.8, 116.8, 116.8, NULL, 80000, 9.3e6, 12.5, '2026-12-18', 'exchange_close', 'akshare_bond_cb_sina')
            """)
        conn.execute("""
            INSERT INTO fund_records_pit (
                symbol, business_date, available_at, pit_basis, record_type, item_key,
                unit_nav, acc_nav, shares, payload_json, source
            ) VALUES ('510300.SH', '2026-12-18', '2026-12-18', 'official_release', 'nav', 'default', 4.118, 4.52, NULL, '{}', 'akshare_fund_exchange_nav_em')
            """)
        conn.commit()
    finally:
        conn.close()

    reader = LocalDataReader(
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: datetime(2026, 12, 19, 10, 0, tzinfo=UTC),
    )

    p_hk = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "00700.HK",
                "asset_type": "stock",
                "start_date": "2026-12-18",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_hk is not None and p_hk.status == "complete"
    assert p_hk.local_result.provider_id == "global_indices"
    assert p_hk.local_result.fields["close"]["currency"] == "HKD"
    assert p_hk.local_result.rows[0]["close"] == 420.0

    # HK/US must never satisfy cn_stock_daily_cny_share_v1 and refresh=True bypasses local lake
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                source="auto",
                refresh=True,
                parameters={
                    "asset": "00700.HK",
                    "asset_type": "stock",
                    "start_date": "2026-12-18",
                    "end_date": "2026-12-18",
                },
            )
        )
        is None
    )
    hk_cny_query = BusinessQuery.model_construct(
        capability="market_bars",
        source="auto",
        allow_fallback=True,
        refresh=False,
        purpose="analysis",
        quality="strict",
        as_of=None,
        required_semantics="cn_stock_daily_cny_share_v1",
        parameters={
            "asset": "00700.HK",
            "asset_type": "stock",
            "frequency": "daily",
            "adjustment": "none",
            "start_date": "2026-12-18",
            "end_date": "2026-12-18",
        },
    )
    assert reader.plan_read_through(hk_cny_query) is None

    p_us = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "AAPL.US",
                "asset_type": "stock",
                "start_date": "2026-12-18",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_us is not None and p_us.status == "complete"
    assert p_us.local_result.provider_id == "global_indices"
    assert p_us.local_result.fields["close"]["currency"] == "USD"

    p_xau = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "XAUUSD",
                "asset_type": "commodity",
                "start_date": "2026-12-18",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_xau is not None and p_xau.status == "complete"
    assert p_xau.local_result.provider_id == "ext_global_commodity"
    assert p_xau.local_result.fields["close"] == {"unit": "currency", "currency": "USD"}
    assert p_xau.local_result.rows[0]["close"] == 3658.02

    # COMEXGC <-> GC.CMX alias works on both market_bars and derivatives_data (commodity_spot)
    p_comex_bar = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "COMEXGC",
                "asset_type": "commodity",
                "start_date": "2026-12-18",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_comex_bar is not None and p_comex_bar.status == "complete"
    assert p_comex_bar.local_result.rows[0]["asset"] == "COMEXGC"
    assert p_comex_bar.local_result.rows[0]["close"] == 4638.5

    p_comex_spot = reader.plan_read_through(
        BusinessQuery(
            capability="derivatives_data",
            source="auto",
            parameters={
                "asset": "COMEXGC",
                "dataset": "commodity_spot",
                "start_date": "2026-12-18",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_comex_spot is not None and p_comex_spot.status == "complete"
    assert p_comex_spot.local_result.provider_id == "ext_global_commodity"
    assert p_comex_spot.local_result.rows[0]["asset"] == "COMEXGC"
    assert p_comex_spot.local_result.rows[0]["close"] == 4638.5

    # Explicit source='mysql' on derivatives_data bypasses lake cleanly (preserves PR #549)
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="derivatives_data",
                source="mysql",
                allow_fallback=False,
                parameters={
                    "asset": "XAUUSD",
                    "dataset": "commodity_spot",
                    "start_date": "2026-12-18",
                    "end_date": "2026-12-18",
                },
            )
        )
        is None
    )

    p_fut = reader.plan_read_through(
        BusinessQuery(
            capability="derivatives_data",
            source="auto",
            parameters={"asset": "TL0", "start_date": "2026-12-18", "end_date": "2026-12-18"},
        )
    )
    assert p_fut is not None and p_fut.status == "complete"
    assert p_fut.local_result.provider_id == "ext_global_commodity"
    assert p_fut.local_result.rows[0]["asset"] == "TL0.FUT"

    p_cb = reader.plan_read_through(
        BusinessQuery(
            capability="bond_data",
            source="auto",
            parameters={"asset": "113052.SH", "start_date": "2026-12-18", "end_date": "2026-12-18"},
        )
    )
    assert p_cb is not None and p_cb.status == "complete"
    assert p_cb.local_result.rows[0]["close"] == 116.8

    p_nav = reader.plan_read_through(
        BusinessQuery(
            capability="fund_data",
            source="auto",
            parameters={"code": "510300", "dataset": "fund_nav"},
        )
    )
    assert p_nav is not None and p_nav.status == "complete"
    assert p_nav.local_result.rows[0]["unit_nav"] == 4.118

    # PIT future isolation
    p_nav_past = reader.plan_read_through(
        BusinessQuery(
            capability="fund_data",
            source="auto",
            parameters={"code": "510300", "dataset": "fund_nav"},
            as_of=datetime(2026, 12, 17, 15, 0, tzinfo=UTC),
        )
    )
    assert p_nav_past is None

    # Multi-month history queries MUST miss to upstream when lake only has a 1-day closing snapshot
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                source="auto",
                parameters={
                    "asset": "00700.HK",
                    "asset_type": "stock",
                    "start_date": "2026-06-01",
                    "end_date": "2026-12-18",
                },
            )
        )
        is None
    )
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                source="auto",
                parameters={
                    "asset": "AAPL.US",
                    "asset_type": "stock",
                    "start_date": "2026-06-01",
                    "end_date": "2026-12-18",
                },
            )
        )
        is None
    )
    # Unbounded K-line query with only 1 local bar must also miss to upstream
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                source="auto",
                parameters={"asset": "00700.HK", "asset_type": "stock"},
            )
        )
        is None
    )
    # Leading-gap guard also covers convertible bonds, futures, global commodities, and dated fund NAV
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="bond_data",
                source="auto",
                parameters={
                    "asset": "113052.SH",
                    "start_date": "2026-06-01",
                    "end_date": "2026-12-18",
                },
            )
        )
        is None
    )
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="derivatives_data",
                source="auto",
                parameters={
                    "asset": "COMEXGC",
                    "dataset": "commodity_spot",
                    "start_date": "2026-06-01",
                    "end_date": "2026-12-18",
                },
            )
        )
        is None
    )
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="fund_data",
                source="auto",
                parameters={
                    "code": "510300",
                    "dataset": "fund_nav",
                    "start_date": "2026-06-01",
                    "end_date": "2026-12-18",
                },
            )
        )
        is None
    )

    # Multi-week US/HK history with public holidays MUST hit local lake when market has no trading_calendar
    with sqlite3.connect(lake_root / "lake" / "research.sqlite3") as wconn:
        # Insert 12 US trading days across 2026-11-23..2026-12-11 (omitting Thanksgiving 2026-11-26 holiday)
        us_dates = [
            "2026-11-23",
            "2026-11-24",
            "2026-11-25",
            "2026-11-27",
            "2026-11-30",
            "2026-12-01",
            "2026-12-02",
            "2026-12-03",
            "2026-12-04",
            "2026-12-07",
            "2026-12-08",
            "2026-12-09",
            "2026-12-10",
            "2026-12-11",
        ]
        wconn.executemany(
            """
            INSERT OR REPLACE INTO bars_daily_raw (
                symbol, trade_date, asset_type, open, high, low, close, volume, amount,
                available_at, pit_basis, source
            ) VALUES (?, ?, 'us_stock', 140.0, 142.0, 139.0, 141.0, 1000000, NULL, ?, 'exchange_close', 'sina_us_category')
            """,
            [("NVDA.US", d, d) for d in us_dates],
        )
        wconn.commit()
    p_nvda_holiday = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "NVDA.US",
                "asset_type": "stock",
                "start_date": "2026-11-23",
                "end_date": "2026-12-11",
            },
        )
    )
    assert p_nvda_holiday is not None and p_nvda_holiday.status == "complete"
    assert len(p_nvda_holiday.local_result.rows) == len(us_dates)
    assert p_nvda_holiday.local_result.provider_id == "global_indices"


# Storage and service observations for the resident gateway.
DISK = WorkDiskStatus(
    "/Volumes/WorkDisk/private",
    True,
    True,
    True,
    WORKDISK_UUID,
    "apfs",
    "/Volumes/WorkDisk",
    100,
    0,
    True,
)
WEB = ServiceProbe(
    "web", 8088, "valid", "alive", "owned", "listening", "passed", True, 123, ("private",)
)


def project(**kwargs):
    return asyncio.run(snapshot_reader(AsyncMock(return_value=Observation("a", **kwargs)))("a"))


def test_environment_conflict():
    env = {
        "RWB_DEV_PREVIEW": "1",
        "RWB_DEV_PREVIEW_HOME": "/dev-home",
        "RESEARCH_HOME": "/dev-home",
        "RESEARCH_RUN_MODE": "web-prod",
    }
    assert environment_from_launch(env) == "development"
    assert environment_from_launch(env, "production") == "unknown"
    assert environment_from_launch({**env, "RESEARCH_HOME": "/other"}) == "unknown"
    assert (
        environment_from_launch(
            {"RESEARCH_RUN_MODE": "web-prod", "RWB_DEV_PREVIEW_WEB_PORT": "18088"}
        )
        == "unknown"
    )
    for mode in ("testing", "production", "sandbox", "development"):
        assert environment_from_launch({}, mode) == mode
    assert project(environment="private")["environment"] == "unknown"


def test_fresh_service_evidence_only():
    rt = replace(WEB, role="runtime", ready=False)
    assert project(probes=(WEB, rt))["services"] == {
        "web": {"ready": True},
        "runtime": {"ready": False},
    }
    for pair in ((WEB, WEB), (replace(WEB, ownership="foreign"),), (replace(WEB, ready=1),)):
        assert project(probes=pair)["services"] == {"web": {}}


def test_volume_identity_and_redaction():
    def zone(**changes):
        return project(warehouse=replace(DISK, **changes), reserve_bytes=1)["storage"]["warehouse"]

    assert zone() == {
        "mounted": True,
        "identity_verified": True,
        "free_bytes": 0,
        "reserve_bytes": 1,
    }
    assert zone(is_mount=False) == {"mounted": False}
    for patch in ({"filesystem_type": "other"}, {"volume_uuid": "other"}, {"mount_point": "/else"}):
        assert zone(**patch) == {"mounted": True, "identity_verified": False}
    for patch in (
        {"from_cache": True},
        {"verified": False},
        {"exists": False},
        {"volume_uuid": None},
        {"root": "/Volumes/WorkDisk/../other"},
        {"root": "/Volumes/WorkDisk2/private"},
        {"is_workdisk_required": False},
        {"free_bytes": True},
        {"free_bytes": 101},
    ):
        assert "free_bytes" not in zone(**patch)


def test_recheck_and_deny_cross_tenant():
    read = AsyncMock(side_effect=[Observation("a", warehouse=DISK), None, Observation("b")])
    snapshot = snapshot_reader(read)
    with pytest.raises(PermissionError):
        asyncio.run(snapshot(""))
    assert "storage" in asyncio.run(snapshot("a"))
    assert asyncio.run(snapshot("a")) == {}
    with pytest.raises(PermissionError):
        asyncio.run(snapshot("a"))
    assert read.await_count == 3


def test_gateway_observation_rechecks_primary_admin(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.research_web import system_observation as obs

    admin = SimpleNamespace(id="a", enabled=True, role="admin")
    accounts = SimpleNamespace(get_user=Mock(return_value=admin))
    monitor = obs.gateway_snapshot_reader(accounts, SimpleNamespace(primary_user_id="a"))
    monkeypatch.setenv("RWB_LOCAL_DATA_ROOT", DISK.root)
    verify = Mock(return_value=DISK)
    monkeypatch.setattr(obs, "verify_workdisk_root", verify)
    assert asyncio.run(monitor("b")) == {}
    verify.assert_not_called()
    assert asyncio.run(monitor("a"))["storage"]["warehouse"]["free_bytes"] == 0
    assert verify.call_args.kwargs["use_cache"] is False
    accounts.get_user.side_effect = [admin, SimpleNamespace(id="a", enabled=False, role="admin")]
    assert asyncio.run(monitor("a")) == {}


@pytest.mark.asyncio
async def test_workdisk_lake_priority_hit_fixes_baostock_stitch_and_financials_pit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify all 3 local lake priority-hit fixes:
    1. `providers_baostock.validate_supported_query(..., storage_read=True)` exempts >1464d cap
       and allows CN index lineage while keeping `storage_read=False` strictly unchanged.
    2. Multi-source local lake hits (`['akshare', 'baostock']`) stitch missing gap days via
       `hit_source` while preserving all contributing `local_store_sources` and `local_source_digests`.
    3. `LocalDataReader` reads WorkDisk `financial_records_pit` (`eastmoney_pit_cpd`) for both
       CN `indicators` and `financial_highlights` with strict PIT safety and `debt_to_assets=None`.
    """
    import sqlite3

    from app.research_web.datahub import catalog, providers
    from app.research_web.datahub.providers import ProviderError
    from app.research_web.datahub.providers_baostock import (
        validate_supported_query as validate_baostock,
    )
    from app.research_web.local_store.reader import LocalReadThroughPlan

    # 1. BaoStock validation: strict on live (`storage_read=False`), exempt on `storage_read=True`
    q_5y_stock = BusinessQuery(
        capability="market_bars",
        source="baostock",
        parameters={
            "asset": "300308.SZ",
            "asset_type": "stock",
            "start_date": "2021-01-04",
            "end_date": "2026-12-29",
            "frequency": "daily",
            "adjustment": "none",
        },
    )
    with pytest.raises(ProviderError, match="invalid_date_range"):
        validate_baostock(q_5y_stock, storage_read=False)
    validate_baostock(q_5y_stock, storage_read=True)

    q_5y_index = BusinessQuery(
        capability="market_bars",
        source="baostock",
        parameters={
            "asset": "000300.SH",
            "asset_type": "index",
            "start_date": "2021-01-04",
            "end_date": "2026-12-29",
            "frequency": "daily",
            "adjustment": "none",
        },
    )
    with pytest.raises(ProviderError, match="data_not_equivalent"):
        validate_baostock(q_5y_index, storage_read=False)
    validate_baostock(q_5y_index, storage_read=True)

    # Even with storage_read=True, reversed dates still fail closed
    q_bad_dates = q_5y_stock.model_copy(
        update={"parameters": {**q_5y_stock.parameters, "start_date": "2026-12-30"}}
    )
    with pytest.raises(ProviderError, match="invalid_date_range"):
        validate_baostock(q_bad_dates, storage_read=True)

    # 2. Build minimal synthetic unified lake SQLite for `financial_records_pit` + multi-source stitching
    monkeypatch.setattr(catalog, "_dependency_status", lambda *_args: (True, None))
    lake_root = tmp_path / "lake_root"
    (lake_root / "lake").mkdir(parents=True)
    db_path = lake_root / "lake" / "research.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE bars_daily_raw (symbol TEXT, trade_date TEXT)")
    conn.execute("""
        CREATE TABLE financial_records_pit (
            symbol TEXT NOT NULL,
            business_date TEXT NOT NULL,
            available_at TEXT NOT NULL,
            pit_basis TEXT NOT NULL DEFAULT 'official_release',
            report_type TEXT NOT NULL,
            metric_key TEXT NOT NULL DEFAULT 'summary',
            value_num REAL,
            value_text TEXT,
            currency TEXT DEFAULT 'CNY',
            unit_scale TEXT DEFAULT 'yuan',
            roe_avg REAL,
            net_profit REAL,
            np_margin REAL,
            gp_margin REAL,
            eps_ttm REAL,
            yoy_ni REAL,
            yoy_equity REAL,
            cash_div_ps REAL,
            forecast_type TEXT,
            forecast_chg_up REAL,
            forecast_chg_down REAL,
            raw_json TEXT,
            source TEXT NOT NULL
        )
        """)
    raw_q3 = json.dumps(
        {
            "revenue": 69547057722.09,
            "parent_netprofit": 22237939006.75,
            "basic_eps": 19.78,
            "weightavg_roe_pct": 44.26,
            "gross_margin_pct": 46.3947,
            "yoy_rev_pct": 178.13,
            "yoy_ni_pct": 211.81,
            "bps": 80.11,
            "ocf_ps": 6.80,
        },
        ensure_ascii=False,
    )
    raw_h1 = json.dumps(
        {
            "revenue": 41777861795.03,
            "parent_netprofit": 13651149693.27,
            "basic_eps": 12.31,
            "weightavg_roe_pct": 37.62,
            "gross_margin_pct": 46.25,
            "yoy_rev_pct": 182.49,
            "yoy_ni_pct": 241.70,
            "bps": 35.74,
            "ocf_ps": 1.61,
        },
        ensure_ascii=False,
    )
    conn.executemany(
        """
        INSERT INTO financial_records_pit (
            symbol, business_date, available_at, pit_basis, report_type,
            roe_avg, net_profit, np_margin, gp_margin, eps_ttm, yoy_ni, raw_json, source
        ) VALUES (?, ?, ?, 'official_release', 'profit', ?, ?, ?, ?, NULL, ?, ?, 'eastmoney_pit_cpd')
        """,
        [
            (
                "300308.SZ",
                "2026-09-30",
                "2026-10-30",
                0.4426,
                22237939006.75,
                0.3198,
                0.4639,
                2.1181,
                raw_q3,
            ),
            (
                "300308.SZ",
                "2026-06-30",
                "2026-08-22",
                0.3762,
                13651149693.27,
                0.3268,
                0.4625,
                2.4170,
                raw_h1,
            ),
        ],
    )
    conn.commit()
    conn.close()

    store = Store(tmp_path / "sessions_lake_hits")
    sid = store.create("fingpt", "lake-test")["id"]
    reader = LocalDataReader(lake_root=lake_root, require_workdisk=False, enabled=True)
    hub = DataHub(store, local_reader=reader)

    # 3a. CN `indicators` read-through from `financial_records_pit`
    out_ind = await hub.execute_tool(
        sid,
        "call-ind",
        "get_stock_financials",
        {"asset": "300308.SZ", "dataset": "indicators", "periods": 8},
    )
    assert out_ind["status"] == "complete"
    assert out_ind["row_count"] == 2
    ind_rows = hub.rows(sid, out_ind["dataset_id"], 0, 10)["items"]
    assert ind_rows[0]["report_period"] == "2026-09-30"
    assert ind_rows[0]["bps"] == 80.11
    assert ind_rows[0]["ocf_per_share"] == 6.8
    assert ind_rows[0]["roe"] == 44.26
    assert ind_rows[0]["gross_profit_margin"] == 46.3947
    assert ind_rows[0]["net_profit_margin"] == 31.98
    assert ind_rows[0]["debt_to_assets"] is None  # strictly None, never fabricated
    m_ind = next((tmp_path / "sessions_lake_hits").rglob(f"{out_ind['dataset_id']}/manifest.json"))
    meta_ind = json.loads(m_ind.read_text())["provider_metadata"]
    assert meta_ind["local_store_hit"] is True
    assert meta_ind["unified_lake_hit"] is True

    # 3b. Strict PIT safety on `indicators` (`as_of=2026-09-15` excludes 2026-10-30 release!)
    pit_plan = reader.plan_read_through(
        BusinessQuery(
            capability="financials",
            source="auto",
            parameters={"asset": "300308.SZ", "statements": ["indicators"], "periods": 8},
            as_of="2026-09-15T00:00:00+00:00",
        )
    )
    assert pit_plan is not None
    assert [r["report_period"] for r in pit_plan.local_result.rows] == ["2026-06-30"]

    # 3c. CN `financial_highlights` read-through from `financial_records_pit`
    out_hl = await hub.execute_tool(
        sid,
        "call-hl",
        "get_stock_financials",
        {"asset": "300308.SZ", "dataset": "financial_highlights"},
    )
    assert out_hl["status"] == "complete"
    assert out_hl["row_count"] == 2
    hl_rows = hub.rows(sid, out_hl["dataset_id"], 0, 10)["items"]
    assert hl_rows[0]["REPORTDATE"] == "2026-09-30 00:00:00"
    assert hl_rows[0]["BPS"] == 80.11
    assert hl_rows[0]["MGJYXJJE"] == 6.8
    m_hl = next((tmp_path / "sessions_lake_hits").rglob(f"{out_hl['dataset_id']}/manifest.json"))
    assert json.loads(m_hl.read_text())["provider_metadata"]["local_store_hit"] is True

    # 4. Multi-source local lake gap-stitching (`['akshare', 'baostock']`) preserves all sources & digests
    local_partial_result = providers.Result(
        rows=[
            {"asset": "300308.SZ", "date": "2021-01-04", "close": 50.0},
            {"asset": "300308.SZ", "date": "2026-12-29", "close": 198.0},
        ],
        raw=[b"[]"],
        source_url="unified-lake://bars_daily_raw/akshare",
        status="partial",
        pages_fetched=1,
        provider_total=2,
        pagination_complete=False,
        fields={},
        as_of="2026-12-29",
        raw_bytes=2,
        provider_id="akshare",
        metadata={
            "local_store_hit": True,
            "unified_lake_hit": True,
            "local_store_sources": ["akshare", "baostock"],
            "local_store_dataset_id": "unified_lake.bars_daily_raw.qfq",
        },
    )
    partial_plan = LocalReadThroughPlan(
        status="partial_gaps",
        local_result=local_partial_result,
        missing_ranges=(("2026-12-30", "2026-12-30"),),
        missing_dates=("2026-12-30",),
        expected_dates=("2021-01-04", "2026-12-29", "2026-12-30"),
        source="akshare",
    )
    monkeypatch.setattr(reader, "plan_read_through", lambda _q, **_kw: partial_plan)

    gap_queries_seen: list[BusinessQuery] = []

    async def _fake_exec_business(_sid, _cid, q, initial, **_kw):
        gap_queries_seen.append(q)
        return (
            providers.Result(
                rows=[{"asset": "300308.SZ", "date": "2026-12-30", "close": 201.5}],
                raw=[b"[]"],
                source_url="akshare://gap",
                status="complete",
                pages_fetched=1,
                provider_total=1,
                pagination_complete=True,
                fields={},
                as_of="2026-12-30",
                raw_bytes=2,
                provider_id="akshare",
                metadata={},
            ),
            initial,
        )

    monkeypatch.setattr(hub, "_execute_business", _fake_exec_business)
    q_stitch = BusinessQuery(
        capability="market_bars",
        source="auto",
        parameters={
            "asset": "300308.SZ",
            "asset_type": "stock",
            "start_date": "2021-01-04",
            "end_date": "2026-12-30",
            "frequency": "daily",
            "adjustment": "qfq",
        },
    )
    stitched_res, _ = await hub._local_store_read(sid, q_stitch, None, call_id="stitch-test")
    assert stitched_res is not None
    assert stitched_res.status == "complete"
    assert [r["date"] for r in stitched_res.rows] == ["2021-01-04", "2026-12-29", "2026-12-30"]
    assert len(gap_queries_seen) == 1
    assert gap_queries_seen[0].source == "akshare"
    assert gap_queries_seen[0].parameters["start_date"] == "2026-12-30"
    assert stitched_res.metadata["local_store_stitched"] is True
    assert stitched_res.metadata["local_store_sources"] == ["akshare", "baostock"]
    assert set(stitched_res.metadata["local_source_digests"].keys()) == {"akshare", "baostock"}


def test_unified_lake_index_sh_csi_equivalence_and_sw1_without_total_return_aliasing(
    tmp_path: Path,
) -> None:
    """Price index .SH <-> .CSI resolves in lake, SW1 801xxx.SI hits, H00xxx.CSI never aliases."""
    import sqlite3

    lake_root = tmp_path / "lake_idx"
    lake_dir = lake_root / "lake"
    lake_dir.mkdir(parents=True)
    db_path = lake_dir / "research.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            name TEXT,
            asset_type TEXT,
            list_date TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT,
            trade_date TEXT,
            asset_type TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            preclose REAL,
            volume REAL,
            amount REAL,
            turnover_rate_pct REAL,
            pct_chg REAL,
            pe_ttm REAL,
            pb_mrq REAL,
            ps_ttm REAL,
            is_st INTEGER,
            available_at TEXT,
            pit_basis TEXT,
            source TEXT
        );
        CREATE TABLE adjustment_factors (
            symbol TEXT,
            trade_date TEXT,
            adj_factor REAL,
            source TEXT
        );
        """)
    conn.execute(
        "INSERT INTO dim_assets VALUES ('000922.CSI', '中证红利', 'benchmark', '2008-05-26')"
    )
    conn.execute("INSERT INTO dim_assets VALUES ('801010.SI', '农林牧渔', 'sw1', '1999-12-30')")
    for sym, atype, src, px in (
        ("000922.CSI", "benchmark", "tencent_fqkline", 5597.65),
        ("801010.SI", "sw1", "akshare_sw_daily", 2710.12),
    ):
        for dt in ("2026-12-28", "2026-12-29"):
            conn.execute(
                """
                INSERT INTO bars_daily_raw VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, 1000, 50000000, NULL, 0.1, NULL, NULL, NULL,
                    0, ?, 'eod_close', ?
                )
                """,
                (sym, dt, atype, px, px, px, px, px, f"{dt}T15:00:00+08:00", src),
            )
    conn.commit()
    conn.close()

    reader = LocalDataReader(
        root=tmp_path / "store",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    # 1) 000922.SH price index hits 000922.CSI in lake
    q_price = BusinessQuery(
        capability="market_bars",
        source="auto",
        parameters={
            "asset": "000922.SH",
            "asset_type": "index",
            "start_date": "2026-12-28",
            "end_date": "2026-12-29",
            "frequency": "daily",
            "adjustment": "none",
        },
    )
    plan_price = reader.plan_read_through(q_price)
    assert plan_price is not None and plan_price.status == "complete"
    assert len(plan_price.local_result.rows) == 2

    # 2) H00922.CSI total-return index must NEVER alias 000922.CSI price index
    q_tr = BusinessQuery(
        capability="market_bars",
        source="auto",
        parameters={
            "asset": "H00922.CSI",
            "asset_type": "index",
            "start_date": "2026-12-28",
            "end_date": "2026-12-29",
            "frequency": "daily",
            "adjustment": "none",
        },
    )
    assert reader.plan_read_through(q_tr) is None

    # 3) 801010.SI SW1 industry index hits directly from lake
    q_sw1 = BusinessQuery(
        capability="market_bars",
        source="auto",
        parameters={
            "asset": "801010.SI",
            "asset_type": "index",
            "start_date": "2026-12-28",
            "end_date": "2026-12-29",
            "frequency": "daily",
            "adjustment": "none",
        },
    )
    plan_sw1 = reader.plan_read_through(q_sw1)
    assert plan_sw1 is not None and plan_sw1.status == "complete"
    assert len(plan_sw1.local_result.rows) == 2

    # 4) Once H00922.CSI is persisted with source='akshare_csindex', LocalDataReader hits directly
    conn2 = sqlite3.connect(db_path)
    conn2.execute(
        "INSERT INTO dim_assets VALUES ('H00922.CSI', '中证红利全收益', 'benchmark', '2008-05-26')"
    )
    for dt, px in (("2026-12-28", 12243.44), ("2026-12-29", 12238.22)):
        conn2.execute(
            """
            INSERT INTO bars_daily_raw VALUES (
                'H00922.CSI', ?, 'benchmark', NULL, NULL, NULL, ?, NULL, 4983398120,
                49433000000, NULL, -0.04, 9.22, NULL, NULL, 0, ?, 'exchange_close', 'akshare_csindex'
            )
            """,
            (dt, px, f"{dt}T15:00:00+08:00"),
        )
    conn2.commit()
    conn2.close()
    plan_tr = reader.plan_read_through(q_tr)
    assert plan_tr is not None and plan_tr.status == "complete"
    assert plan_tr.local_result.provider_id == "akshare"
    assert len(plan_tr.local_result.rows) == 2
    assert plan_tr.local_result.rows[-1]["close"] == 12238.22


def test_metadata_ttl_cache_jitter_negative_caching_and_slow_query_logging(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify ±15% TTL jitter, short-TTL negative caching, and >200ms slow lake query logging."""
    import logging

    from app.research_web.local_store.lake_reader.cache import (
        DEFAULT_TTL_JITTER_RATIO,
        MetadataTTLCache,
        apply_ttl_jitter,
    )
    from app.research_web.local_store.lake_reader.helpers import log_slow_lake_query
    from app.research_web.runtime_telemetry import bind_request_id, reset_request_id

    assert DEFAULT_TTL_JITTER_RATIO == 0.15
    samples = [apply_ttl_jitter(10.0) for _ in range(100)]
    assert all(8.5 <= s <= 11.5 for s in samples)
    assert len({round(s, 6) for s in samples}) > 1

    # Deterministic jitter: verify exact lower-bound (-15% => 8.5s) expiry
    low_cache = MetadataTTLCache(
        default_ttl_seconds=10.0,
        ttl_jitter_ratio=0.15,
        jitter_rng=lambda lo, _hi: lo,
    )
    calls = 0

    def _compute_val() -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"v": calls}

    assert low_cache.get_or_compute(("k", 1), _compute_val, now_ts=100.0) == {"v": 1}
    assert low_cache.get_or_compute(("k", 1), _compute_val, now_ts=108.4) == {"v": 1}
    assert calls == 1
    # At +8.5s, -15% jittered entry has expired
    assert low_cache.get_or_compute(("k", 1), _compute_val, now_ts=108.6) == {"v": 2}
    assert calls == 2

    # Short-TTL negative caching via get_or_compute(..., negative_ttl_seconds=5.0) & store_negative
    neg_cache = MetadataTTLCache(
        default_ttl_seconds=10.0,
        ttl_jitter_ratio=0.0,
    )
    miss_calls = 0

    def _compute_miss() -> dict[str, Any] | None:
        nonlocal miss_calls
        miss_calls += 1
        return None if miss_calls == 1 else {"recovered": True}

    assert (
        neg_cache.get_or_compute(
            ("missing", "000000.SZ"),
            _compute_miss,
            now_ts=200.0,
            negative_ttl_seconds=5.0,
        )
        is None
    )
    assert miss_calls == 1
    # Repeated lookup within 5.0s negative TTL must hit negative cache (0 compute calls)
    assert (
        neg_cache.get_or_compute(
            ("missing", "000000.SZ"),
            _compute_miss,
            now_ts=204.0,
            negative_ttl_seconds=5.0,
        )
        is None
    )
    assert miss_calls == 1
    assert neg_cache.stats()["negative_hits"] == 1
    assert neg_cache.stats()["negative_entries"] == 1

    # After negative TTL expires, compute runs again and caches positive result
    assert neg_cache.get_or_compute(
        ("missing", "000000.SZ"),
        _compute_miss,
        now_ts=205.5,
        negative_ttl_seconds=5.0,
    ) == {"recovered": True}
    assert miss_calls == 2

    # Explicit store_negative prevents penetration immediately
    stored_ttl = neg_cache.store_negative(("explicit", "999999.SZ"), now_ts=300.0, ttl_seconds=5.0)
    assert stored_ttl == 5.0
    explicit_calls = 0

    def _should_not_run() -> str:
        nonlocal explicit_calls
        explicit_calls += 1
        return "unexpected"

    assert (
        neg_cache.get_or_compute(("explicit", "999999.SZ"), _should_not_run, now_ts=302.0) is None
    )
    assert explicit_calls == 0

    # Slow lake query warning logger (>200ms threshold)
    from app.research_web.local_store.lake_reader import helpers as lake_helpers

    recorded_warnings: list[tuple[str, dict[str, Any]]] = []
    orig_warning = lake_helpers.log.warning

    def _capture_warning(event: str, **kwargs: Any) -> Any:
        recorded_warnings.append((event, kwargs))
        return orig_warning(event, **kwargs)

    token = bind_request_id("slow-q-trace-1")
    try:
        lake_helpers.log.warning = _capture_warning
        with caplog.at_level(logging.WARNING):
            assert log_slow_lake_query("bars_daily_range", 199.9, symbol="600519.SH") is False
            assert (
                log_slow_lake_query(
                    "bars_daily_range",
                    245.67,
                    symbol="600519.SH",
                    rows=500,
                )
                is True
            )
    finally:
        lake_helpers.log.warning = orig_warning
        reset_request_id(token)

    assert len(recorded_warnings) == 1
    ev_name, ev_fields = recorded_warnings[0]
    assert ev_name == "lake_slow_query"
    assert ev_fields["op"] == "bars_daily_range"
    assert ev_fields["elapsed_ms"] == 245.67
    assert ev_fields["threshold_ms"] == 200.0
    assert ev_fields["symbol"] == "600519.SH"
    assert ev_fields["rows"] == 500
    assert ev_fields["request_id"] == "slow-q-trace-1"


def test_sqlite_bars_daily_raw_explain_query_plan_uses_primary_key_index(tmp_path: Path) -> None:
    """Offline EXPLAIN QUERY PLAN regression: symbol+date range queries must use PK index, never SCAN."""
    import sqlite3

    db_path = tmp_path / "lake_explain_plan.sqlite3"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript("""
            CREATE TABLE bars_daily_raw (
                symbol TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                asset_type TEXT NOT NULL DEFAULT 'stock',
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                preclose REAL,
                volume REAL,
                amount REAL,
                turnover_rate_pct REAL,
                pct_chg REAL,
                pe_ttm REAL,
                pb_mrq REAL,
                ps_ttm REAL,
                is_st INTEGER NOT NULL DEFAULT 0,
                available_at TEXT NOT NULL,
                pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
                source TEXT NOT NULL,
                extra_json TEXT,
                PRIMARY KEY (symbol, trade_date)
            );
            CREATE INDEX idx_bars_daily_raw_date ON bars_daily_raw(trade_date);
            CREATE INDEX idx_bars_daily_raw_type_date ON bars_daily_raw(asset_type, trade_date);
            """)
        rows = [
            (
                sym,
                f"2026-03-{day:02d}",
                "stock",
                100.0,
                102.0,
                99.0,
                101.0,
                100.0,
                10000.0,
                1010000.0,
                0.5,
                1.0,
                20.0,
                3.0,
                5.0,
                0,
                f"2026-03-{day:02d}T15:00:00+08:00",
                "eod_close",
                "akshare",
                None,
            )
            for sym in ("600519.SH", "000001.SZ", "300750.SZ")
            for day in range(1, 20)
        ]
        conn.executemany(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        conn.execute("ANALYZE")

        queries = [
            (
                (
                    "SELECT symbol, trade_date, close FROM bars_daily_raw "
                    "WHERE symbol = ? AND trade_date >= ? AND trade_date <= ? "
                    "ORDER BY trade_date ASC"
                ),
                ("600519.SH", "2026-03-05", "2026-03-15"),
            ),
            (
                (
                    "SELECT symbol, trade_date, close FROM bars_daily_raw "
                    "WHERE symbol IN (?, ?) AND trade_date BETWEEN ? AND ?"
                ),
                ("600519.SH", "000001.SZ", "2026-03-05", "2026-03-15"),
            ),
        ]
        for sql, params in queries:
            plan_lines = [
                str(row[-1]) for row in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
            ]
            combined = "\n".join(plan_lines)
            assert "SEARCH bars_daily_raw USING INDEX" in combined, combined
            assert "SCAN bars_daily_raw" not in combined, combined
    finally:
        conn.close()


def test_search_lake_assets_cached_supports_full_cjk_pinyin_and_polyphonic(tmp_path: Path) -> None:
    import sqlite3
    import time

    from app.research_web.local_store.reader import LocalDataReader

    lake_root = tmp_path / "lake_root"
    db_path = lake_root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE bars_daily_raw (symbol TEXT, trade_date TEXT)")
        conn.execute("""
            CREATE TABLE dim_assets (
                symbol TEXT PRIMARY KEY,
                code TEXT,
                name TEXT,
                asset_type TEXT,
                exchange TEXT,
                board_type TEXT,
                sector_sw1 TEXT,
                list_date TEXT
            )
            """)
        conn.executemany(
            "INSERT INTO dim_assets VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("300394.SZ", "300394", "天孚通信", "stock", "SZ", "ChiNext", "通信", "2015-02-17"),
                (
                    "000568.SZ",
                    "000568",
                    "泸州老窖",
                    "stock",
                    "SZ",
                    "Main",
                    "食品饮料",
                    "1994-05-09",
                ),
                (
                    "000027.SZ",
                    "000027",
                    "深圳能源",
                    "stock",
                    "SZ",
                    "Main",
                    "公用事业",
                    "1993-09-03",
                ),
                (
                    "002466.SZ",
                    "002466",
                    "天齐锂业",
                    "stock",
                    "SZ",
                    "Main",
                    "有色金属",
                    "2010-08-31",
                ),
                (
                    "002015.SZ",
                    "002015",
                    "协鑫能科",
                    "stock",
                    "SZ",
                    "Main",
                    "公用事业",
                    "2004-06-25",
                ),
                ("603605.SH", "603605", "珀莱雅", "stock", "SH", "Main", "美容护理", "2017-11-15"),
                (
                    "688002.SH",
                    "688002",
                    "睿创微纳",
                    "stock",
                    "SH",
                    "STAR",
                    "国防军工",
                    "2019-07-22",
                ),
                (
                    "000828.SZ",
                    "000828",
                    "东莞控股",
                    "stock",
                    "SZ",
                    "Main",
                    "交通运输",
                    "1997-06-17",
                ),
                ("600036.SH", "600036", "招商银行", "stock", "SH", "Main", "银行", "2002-04-09"),
                (
                    "H00922.CSI",
                    "H00922",
                    "中证红利全收益指数",
                    "benchmark",
                    "CSI",
                    None,
                    None,
                    None,
                ),
            ],
        )
        conn.commit()

    reader = LocalDataReader(
        root=tmp_path / "unused",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        for query, expected_symbol in [
            ("tftx", "300394.SZ"),
            ("300394", "300394.SZ"),
            ("lzlj", "000568.SZ"),
            ("szny", "000027.SZ"),
            ("tqly", "002466.SZ"),
            ("xxnk", "002015.SZ"),
            ("ply", "603605.SH"),
            ("rcwn", "688002.SH"),
            ("zzhlqsy", "H00922.CSI"),
            ("dgkg", "000828.SZ"),
            ("dwkg", "000828.SZ"),
            ("zsyx", "600036.SH"),
        ]:
            hits = reader.search_lake_assets_cached(query, limit=5)
            assert hits and hits[0]["symbol"] == expected_symbol, (query, hits)

        t0 = time.perf_counter()
        for _ in range(50):
            assert reader.search_lake_assets_cached("tftx", limit=5)[0]["symbol"] == "300394.SZ"
        avg_ms = (time.perf_counter() - t0) * 1000.0 / 50.0
        assert avg_ms < 1.0, f"Expected <1ms cached pinyin lookup, got {avg_ms:.3f}ms"
    finally:
        reader.close()


# ---------------------------------------------------------------------------
# Wave 5 Track D: storage split + RO pragmas + multi-table EXPLAIN + columnar + bootstrap + backup
# ---------------------------------------------------------------------------


def test_w5_storage_split_exports_ro_pragmas_and_partition_composite_indexes(
    tmp_path: Path,
) -> None:
    """Verify storage.py split preserves exports, tunes RO SQLite PRAGMAs, and uses composite indexes."""
    import sqlite3

    from app.research_web.local_store import storage as storage_mod

    for attr in (
        "LocalDataStore",
        "_CATALOG_DDL",
        "_PARTITION_DDL",
        "_TABLE_PK_COLS",
        "_TABLE_DATE_COL",
        "_TABLE_SCOPE_COL",
        "_TABLE_ALL_COLS",
        "_open_ro_sqlite",
        "_open_rw_sqlite",
        "_atomic_write_bytes",
        "_dir_size_bytes",
        "_utc_now_iso",
    ):
        assert hasattr(storage_mod, attr), f"missing_export:{attr}"

    store = LocalDataStore(tmp_path / "w5_store", require_workdisk=False)
    store.initialize()

    # Verify RO connection tuning PRAGMAs on catalog.sqlite3
    with storage_mod._open_ro_sqlite(store.catalog_path) as ro_conn:
        cache_sz = int(ro_conn.execute("PRAGMA cache_size").fetchone()[0])
        temp_st = int(ro_conn.execute("PRAGMA temp_store").fetchone()[0])
        q_only = int(ro_conn.execute("PRAGMA query_only").fetchone()[0])
        assert cache_sz < 0  # KiB negative notation
        assert temp_st == 2  # MEMORY
        assert q_only == 1

        # Catalog composite indexes: sync_gaps & sync_runs -> zero SCAN
        plan_gaps = "\n".join(
            str(r[-1])
            for r in ro_conn.execute(
                "EXPLAIN QUERY PLAN SELECT dataset_id, scope_key, missing_date "
                "FROM sync_gaps WHERE dataset_id = ? AND state = 'open' "
                "ORDER BY missing_date ASC, scope_key ASC LIMIT 20",
                ("market_quotes_indices.stock_daily.none",),
            ).fetchall()
        )
        assert "SEARCH sync_gaps USING" in plan_gaps, plan_gaps
        assert "SCAN sync_gaps" not in plan_gaps, plan_gaps

        plan_runs = "\n".join(
            str(r[-1])
            for r in ro_conn.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM sync_runs ORDER BY started_at DESC LIMIT 20"
            ).fetchall()
        )
        assert "idx_sync_runs_started" in plan_runs, plan_runs

    # Verify partition composite indexes across core partition tables -> zero SCAN
    part_db = tmp_path / "w5_partition_plans.sqlite3"
    pconn = sqlite3.connect(part_db)
    try:
        for tbl in (
            "bars_daily",
            "adjustment_factors",
            "bars_minute",
            "financial_records",
            "fund_records",
            "macro_series",
            "text_items",
        ):
            pconn.executescript(storage_mod._PARTITION_DDL[tbl])

        partition_checks = [
            (
                "bars_daily",
                "SELECT * FROM bars_daily WHERE dataset_id=? AND symbol=? AND trade_date>=? ORDER BY trade_date ASC",
                ("ds1", "600519.SH", "2026-01-01"),
            ),
            (
                "adjustment_factors",
                "SELECT * FROM adjustment_factors WHERE dataset_id=? AND symbol=? AND trade_date>=? ORDER BY trade_date ASC",
                ("ds1", "600519.SH", "2026-01-01"),
            ),
            (
                "bars_minute",
                "SELECT * FROM bars_minute WHERE dataset_id=? AND symbol=? AND trade_date>=? ORDER BY bar_ts ASC",
                ("ds1", "600519.SH", "2026-01-01"),
            ),
            (
                "financial_records",
                "SELECT * FROM financial_records WHERE dataset_id=? AND symbol=? AND business_date>=? ORDER BY business_date ASC",
                ("ds1", "600519.SH", "2025-01-01"),
            ),
            (
                "fund_records",
                "SELECT * FROM fund_records WHERE dataset_id=? AND fund_code=? AND business_date>=? ORDER BY business_date ASC",
                ("ds1", "510300.SH", "2026-01-01"),
            ),
            (
                "macro_series",
                "SELECT * FROM macro_series WHERE dataset_id=? AND series_key=? AND business_date>=? ORDER BY business_date ASC",
                ("ds1", "CPI", "2025-01-01"),
            ),
            (
                "text_items",
                "SELECT * FROM text_items WHERE dataset_id=? AND symbol=? AND business_date>=? ORDER BY business_date ASC",
                ("ds1", "600519.SH", "2026-01-01"),
            ),
        ]
        for tbl, sql, params in partition_checks:
            plan = "\n".join(
                str(r[-1]) for r in pconn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
            )
            assert f"SEARCH {tbl} USING" in plan, f"{tbl}: {plan}"
            assert f"SCAN {tbl}" not in plan, f"{tbl}: {plan}"
    finally:
        pconn.close()


def test_w5_multi_table_six_core_lake_explain_query_plan_zero_scan(tmp_path: Path) -> None:
    """Offline EXPLAIN QUERY PLAN regression asserting SEARCH ... USING (zero SCAN) across all 6 core lake tables."""
    import sqlite3

    db_path = tmp_path / "six_core_lake.sqlite3"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript("""
            CREATE TABLE bars_daily_raw (
                symbol TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                asset_type TEXT NOT NULL DEFAULT 'stock',
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                available_at TEXT NOT NULL,
                source TEXT NOT NULL,
                PRIMARY KEY (symbol, trade_date)
            );
            CREATE INDEX idx_bars_daily_raw_date ON bars_daily_raw(trade_date);
            CREATE INDEX idx_bars_daily_raw_type_date ON bars_daily_raw(asset_type, trade_date);

            CREATE TABLE financial_records_pit (
                symbol TEXT NOT NULL,
                business_date TEXT NOT NULL,
                available_at TEXT NOT NULL,
                report_type TEXT NOT NULL,
                metric_key TEXT NOT NULL DEFAULT 'summary',
                roe_avg REAL,
                source TEXT NOT NULL,
                PRIMARY KEY (symbol, business_date, report_type, metric_key, available_at)
            );
            CREATE INDEX idx_fin_records_pit_sym_avail ON financial_records_pit(symbol, available_at);
            CREATE VIEW financials_pit AS
                SELECT symbol, business_date AS stat_date, available_at, report_type, roe_avg, source
                FROM financial_records_pit;

            CREATE TABLE dim_assets (
                symbol TEXT PRIMARY KEY,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                asset_type TEXT NOT NULL DEFAULT 'stock',
                exchange TEXT NOT NULL,
                tag TEXT,
                as_of_date TEXT NOT NULL,
                source TEXT NOT NULL
            );
            CREATE INDEX idx_dim_assets_type ON dim_assets(asset_type, exchange);
            CREATE INDEX idx_dim_assets_tag ON dim_assets(tag);

            CREATE TABLE fund_records_pit (
                symbol TEXT NOT NULL,
                business_date TEXT NOT NULL,
                available_at TEXT NOT NULL,
                record_type TEXT NOT NULL,
                item_key TEXT NOT NULL DEFAULT 'default',
                unit_nav REAL,
                source TEXT NOT NULL,
                PRIMARY KEY (symbol, business_date, record_type, item_key)
            );

            CREATE TABLE holders_events_pit (
                symbol TEXT NOT NULL,
                business_date TEXT NOT NULL,
                available_at TEXT NOT NULL,
                record_type TEXT NOT NULL DEFAULT 'holder_count',
                holder_name TEXT NOT NULL DEFAULT '__ALL__',
                holder_count REAL,
                source TEXT NOT NULL,
                PRIMARY KEY (symbol, business_date, record_type, holder_name)
            );
            CREATE INDEX idx_holders_pit_sym_avail ON holders_events_pit(symbol, available_at);

            CREATE TABLE industry_membership_pit (
                index_code TEXT NOT NULL,
                symbol TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                effective_to TEXT,
                business_date TEXT NOT NULL,
                available_at TEXT NOT NULL,
                weight REAL,
                source TEXT NOT NULL,
                PRIMARY KEY (index_code, symbol, effective_from)
            );
            CREATE INDEX idx_ind_member_sym ON industry_membership_pit(symbol, effective_from);
            """)

        # Seed diverse rows across asset types/exchanges/indexes so ANALYZE mirrors real cardinality
        asset_variants = [
            ("stock", "SH", "core"),
            ("stock", "SZ", "growth"),
            ("etf", "SH", "etf_broad"),
            ("etf", "SZ", "etf_sector"),
            ("index", "CSI", "benchmark"),
            ("bond", "SH", "cb"),
        ]
        index_codes = ("000300.SH", "000905.SH", "000852.SH", "399006.SZ", "801010.SI")
        for i in range(1, 31):
            sym = f"600{i:03d}.SH"
            d = f"2026-03-{(i % 20) + 1:02d}"
            atype, exch, tag = asset_variants[(i - 1) % len(asset_variants)]
            idx_code = index_codes[(i - 1) % len(index_codes)]
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES (?,?, ?, 10,11,9,10.5, ?, 'test')",
                (sym, d, atype, d),
            )
            conn.execute(
                "INSERT INTO financial_records_pit VALUES (?,?, ?, 'profit', 'summary', 0.18, 'test')",
                (sym, "2025-12-31", "2026-03-20"),
            )
            conn.execute(
                "INSERT INTO dim_assets VALUES (?,?,?, ?, ?, ?, ?, 'test')",
                (sym, f"600{i:03d}", f"Asset{i}", atype, exch, tag, d),
            )
            conn.execute(
                "INSERT INTO fund_records_pit VALUES (?, ?, ?, 'nav', 'default', 1.25, 'test')",
                (f"510{i:03d}.SH", d, d),
            )
            conn.execute(
                "INSERT INTO fund_records_pit VALUES (?, ?, ?, 'holdings', '600519.SH', 0.08, 'test')",
                (f"510{i:03d}.SH", d, d),
            )
            conn.execute(
                "INSERT INTO holders_events_pit VALUES (?, ?, ?, 'holder_count', '__ALL__', 50000, 'test')",
                (sym, "2025-12-31", "2026-03-20"),
            )
            conn.execute(
                "INSERT INTO industry_membership_pit VALUES (?, ?, '2025-01-01', NULL, ?, ?, 0.04, 'test')",
                (idx_code, sym, d, d),
            )
        conn.execute("ANALYZE")

        cases = [
            (
                "bars_daily_raw",
                "SELECT symbol, trade_date, close FROM bars_daily_raw WHERE symbol = ? AND trade_date >= ?",
                ("600001.SH", "2026-03-01"),
            ),
            (
                "bars_daily_raw",
                "SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = ?",
                ("stock",),
            ),
            (
                "financial_records_pit",
                "SELECT symbol, stat_date, roe_avg FROM financials_pit WHERE symbol = ? AND available_at <= ?",
                ("600001.SH", "2026-03-25"),
            ),
            (
                "dim_assets",
                "SELECT symbol, name FROM dim_assets WHERE asset_type = ? AND exchange = ?",
                ("stock", "SH"),
            ),
            (
                "dim_assets",
                "SELECT symbol, name FROM dim_assets WHERE tag = ?",
                ("core",),
            ),
            (
                "fund_records_pit",
                (
                    "SELECT symbol, business_date, unit_nav FROM fund_records_pit "
                    "WHERE symbol = ? AND business_date >= ? AND record_type = 'nav'"
                ),
                ("510001.SH", "2026-03-01"),
            ),
            (
                "fund_records_pit",
                (
                    "SELECT symbol, item_key, unit_nav FROM fund_records_pit "
                    "WHERE symbol = ? AND business_date >= ? AND record_type = 'holdings'"
                ),
                ("510001.SH", "2026-03-01"),
            ),
            (
                "holders_events_pit",
                "SELECT symbol, holder_count FROM holders_events_pit WHERE symbol = ? AND available_at <= ?",
                ("600001.SH", "2026-03-25"),
            ),
            (
                "industry_membership_pit",
                "SELECT symbol, weight FROM industry_membership_pit WHERE index_code = ?",
                ("000300.SH",),
            ),
            (
                "industry_membership_pit",
                "SELECT index_code, weight FROM industry_membership_pit WHERE symbol = ? AND effective_from <= ?",
                ("600001.SH", "2026-03-25"),
            ),
        ]
        for table_name, sql, params in cases:
            plan = "\n".join(
                str(r[-1]) for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
            )
            assert f"SEARCH {table_name} USING" in plan, f"{table_name}: {plan}"
            assert f"SCAN {table_name}" not in plan, f"{table_name}: {plan}"
    finally:
        conn.close()


def test_w5_preview_columnar_format_and_asset_bootstrap_bff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `?format=columnar` preview contract and `GET /api/research/assets/{symbol}/bootstrap` BFF."""
    import sqlite3
    from types import SimpleNamespace

    from fastapi import FastAPI

    from app.research_web.asset_routes import router as asset_router
    from app.research_web.local_store.routes import router as local_store_router

    # Build a small realistic Option-A SQLite lake in tmp_path
    lake_root = tmp_path / "w5_bff_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript("""
            CREATE TABLE data_catalog (
                table_name TEXT PRIMARY KEY,
                layer TEXT NOT NULL,
                row_count INTEGER DEFAULT 0
            );
            CREATE TABLE dim_assets (
                symbol TEXT PRIMARY KEY,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                asset_type TEXT NOT NULL DEFAULT 'stock',
                exchange TEXT NOT NULL,
                board_type TEXT DEFAULT 'MAIN',
                sector_sw1 TEXT,
                list_date TEXT,
                as_of_date TEXT NOT NULL,
                source TEXT NOT NULL
            );
            CREATE TABLE bars_daily_raw (
                symbol TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                asset_type TEXT NOT NULL DEFAULT 'stock',
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                preclose REAL, volume REAL, amount REAL, turnover_rate_pct REAL, pct_chg REAL,
                pe_ttm REAL, pb_mrq REAL, ps_ttm REAL,
                is_st INTEGER NOT NULL DEFAULT 0,
                available_at TEXT NOT NULL,
                pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
                source TEXT NOT NULL,
                extra_json TEXT,
                PRIMARY KEY (symbol, trade_date)
            );
            """)
        conn.execute("INSERT INTO data_catalog VALUES ('bars_daily_raw', 'bronze', 2)")
        conn.execute(
            "INSERT INTO dim_assets VALUES "
            "('600519.SH', '600519', '贵州茅台', 'stock', 'SH', 'MAIN', '食品饮料', '2001-08-27', '2026-12-30', 'test')"
        )
        conn.executemany(
            "INSERT INTO bars_daily_raw VALUES (?,?, 'stock', ?, ?, ?, ?, ?, 10000, 15000000, 0.3, 1.2, 24.5, 7.8, 10.2, 0, ?, 'vendor_native', 'baostock', NULL)",
            [
                ("600519.SH", "2026-12-29", 1500.0, 1520.0, 1495.0, 1510.0, 1498.0, "2026-12-29"),
                ("600519.SH", "2026-12-30", 1512.0, 1535.0, 1508.0, 1530.0, 1510.0, "2026-12-30"),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    reader = LocalDataReader(
        LocalDataStore(tmp_path / "legacy_unused", require_workdisk=False),
        lake_root=lake_root,
        require_workdisk=False,
    )
    fake_store = SimpleNamespace(
        data={
            "watchlists": {
                "wl-core": {
                    "id": "wl-core",
                    "name": "核心观察池",
                    "order": 0,
                    "updated_at": 100,
                    "items": [
                        {"asset": "600519.SH", "asset_type": "stock", "name": "贵州茅台"},
                    ],
                },
                "wl-other": {
                    "id": "wl-other",
                    "name": "其他池",
                    "order": 1,
                    "updated_at": 90,
                    "items": [
                        {"asset": "000001.SZ", "asset_type": "stock", "name": "平安银行"},
                    ],
                },
            }
        }
    )

    from app.research_web.mcp_facade import pit_research_bridge as pit_bridge

    monkeypatch.setattr(
        pit_bridge,
        "pit_diagnose_stock",
        lambda sym: {
            "available": True,
            "found": True,
            "symbol": sym,
            "name": "贵州茅台",
            "sector": "食品饮料",
            "seven_dim_resonance": {"total_score": 82.5},
        },
    )

    app = FastAPI()
    app.include_router(local_store_router)
    app.include_router(asset_router)
    app.state.research = SimpleNamespace(
        local_reader=reader,
        local_sync=None,
        store=fake_store,
        logic=None,
    )

    try:
        client = TestClient(app)

        # 1. Default preview (?format omitted / format=records) remains 100% backward compatible
        r_rec = client.get("/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=2")
        assert r_rec.status_code == 200
        body_rec = r_rec.json()
        assert body_rec["dataset_id"] == "bars_daily_raw"
        assert "format" not in body_rec
        assert isinstance(body_rec["rows"], list) and isinstance(body_rec["rows"][0], dict)
        assert body_rec["sampled_count"] == 2

        # 2. Compact ?format=columnar returns list[list[Any]] matching columns order + format="columnar"
        r_col = client.get(
            "/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=2&format=columnar"
        )
        assert r_col.status_code == 200
        body_col = r_col.json()
        assert body_col["format"] == "columnar"
        assert body_col["dataset_id"] == "bars_daily_raw"
        assert body_col["columns"] == body_rec["columns"]
        assert body_col["column_types"] == body_rec["column_types"]
        assert body_col["total_count"] == body_rec["total_count"]
        assert body_col["sampled_count"] == 2
        assert "parquet_synced_at" in body_col
        assert isinstance(body_col["rows"][0], list)
        assert len(body_col["rows"][0]) == len(body_col["columns"])
        # Reconstructing dict from columnar matches records exactly!
        reconstructed = [
            dict(zip(body_col["columns"], row, strict=True)) for row in body_col["rows"]
        ]
        assert reconstructed == body_rec["rows"]

        # Cache isolation: records format still returns list[dict] after columnar request
        r_rec2 = client.get(
            "/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=2&format=records"
        )
        assert r_rec2.status_code == 200
        assert isinstance(r_rec2.json()["rows"][0], dict)

        # Invalid format rejected cleanly with 422
        r_bad_fmt = client.get(
            "/api/research/data/local-store/datasets/bars_daily_raw/preview?format=xml"
        )
        assert r_bad_fmt.status_code == 422

        # 3. GET /api/research/assets/{symbol}/bootstrap full aggregation (accepts bare 6-digit code)
        r_boot = client.get("/api/research/assets/600519/bootstrap")
        assert r_boot.status_code == 200
        boot = r_boot.json()
        assert boot["symbol"] == "600519.SH"
        assert boot["requested_symbol"] == "600519"
        assert boot["fields"] == ["bars", "pit", "watchlist"]
        assert boot["bars"]["available"] is True
        assert boot["bars"]["found"] is True
        assert boot["bars"]["latest_bar"]["trade_date"] == "2026-12-30"
        assert boot["bars"]["latest_bar"]["close"] == 1530.0
        assert boot["bars"]["coverage"] == {
            "start_date": "2026-12-29",
            "end_date": "2026-12-30",
            "bar_count": 2,
        }
        assert boot["bars"]["asset_meta"]["name"] == "贵州茅台"
        assert boot["pit"]["available"] is True
        assert boot["pit"]["found"] is True
        assert "specialist_committee" in boot["pit"]
        assert boot["watchlist"]["in_watchlist"] is True
        assert boot["watchlist"]["count"] == 1
        assert boot["watchlist"]["watchlists"][0]["watchlist_id"] == "wl-core"

        # 4. Field projection (?fields=bars,watchlist omits pit)
        r_proj = client.get("/api/research/assets/600519.SH/bootstrap?fields=bars,watchlist")
        assert r_proj.status_code == 200
        proj = r_proj.json()
        assert proj["fields"] == ["bars", "watchlist"]
        assert "bars" in proj and "watchlist" in proj and "pit" not in proj

        # 5. Invalid fields / symbol -> 422
        assert (
            client.get("/api/research/assets/600519.SH/bootstrap?fields=bars,bogus").status_code
            == 422
        )
        assert client.get("/api/research/assets/bad$sym/bootstrap").status_code == 422
    finally:
        reader.close()


def test_w5_lake_hot_backup_cli_online_backup_integrity_retention_and_dry_run(
    tmp_path: Path,
) -> None:
    """End-to-end temp-dir test for scripts/lake_hot_backup.py (online backup, integrity, keep=7, dry-run)."""
    import importlib.util
    import sqlite3

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "lake_hot_backup.py"
    spec = importlib.util.spec_from_file_location("_w5_lake_hot_backup", script_path)
    assert spec is not None and spec.loader is not None
    hb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hb)

    src_db = tmp_path / "lake" / "research.sqlite3"
    src_db.parent.mkdir(parents=True, exist_ok=True)
    backup_dir = tmp_path / "backups"

    conn = sqlite3.connect(src_db)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE dim_assets (symbol TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE bars_daily_raw (symbol TEXT NOT NULL, trade_date TEXT NOT NULL, close REAL NOT NULL, PRIMARY KEY (symbol, trade_date));
            INSERT INTO dim_assets VALUES ('600519.SH', '贵州茅台'), ('000001.SZ', '平安银行');
            INSERT INTO bars_daily_raw VALUES ('600519.SH', '2026-12-29', 1510.0), ('600519.SH', '2026-12-30', 1530.0);
            """)
        conn.commit()
    finally:
        conn.close()

    # Dry-run creates nothing
    dry = hb.run_hot_backup(src_db, backup_dir, keep=3, dry_run=True)
    assert dry["status"] == "dry_run"
    assert dry["dry_run"] is True
    assert dry["source_table_count"] == 2
    assert not backup_dir.exists()

    # Plant an unknown file & unrelated sqlite3 inside backup_dir before backups run
    backup_dir.mkdir(parents=True, exist_ok=True)
    unknown_txt = backup_dir / "keep_me_notes.txt"
    unknown_txt.write_text("do not delete", encoding="utf-8")
    unrelated_db = backup_dir / "manual_snapshot.sqlite3"
    unrelated_db.write_bytes(b"unrelated")

    # Run online backup while a concurrent reader holds a read transaction on src_db
    ro_reader = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True)
    try:
        assert ro_reader.execute("SELECT COUNT(*) FROM bars_daily_raw").fetchone()[0] == 2
        res = hb.run_hot_backup(src_db, backup_dir, keep=3, optimize=True)
    finally:
        ro_reader.close()

    assert res["status"] == "succeeded"
    assert res["integrity_check"] == "ok"
    assert res["optimized"] is True
    assert res["table_row_counts"] == {"bars_daily_raw": 2, "dim_assets": 2}
    assert res["total_rows"] == 4
    assert len(res["sha256"]) == 64

    bp = Path(res["backup_path"])
    rp = Path(res["receipt_path"])
    assert bp.is_file() and rp.is_file()
    verified = hb.verify_backup_receipt(bp, rp)
    assert verified["verified"] is True
    assert verified["sha256"] == res["sha256"]

    # Create 4 older fake managed backups and run with keep=3 -> keeps 3 newest, prunes older, NEVER deletes unknown files
    for ts in ("20260101T000001Z", "20260102T000001Z", "20260103T000001Z"):
        fake_b = backup_dir / f"research.backup-{ts}-aaaaaaaa.sqlite3"
        fake_r = backup_dir / f"research.backup-{ts}-aaaaaaaa.receipt.json"
        fake_b.write_bytes(b"old-managed")
        fake_r.write_text("{}", encoding="utf-8")

    # CLI execution with --json
    proc = subprocess.run(
        [
            sys.executable,
            str(script_path),
            "--source",
            str(src_db),
            "--backup-dir",
            str(backup_dir),
            "--keep",
            "3",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    cli_out = json.loads(proc.stdout)
    assert cli_out["status"] == "succeeded"
    assert cli_out["retained_count"] == 3
    assert cli_out["pruned_count"] == 2
    assert unknown_txt.is_file()
    assert unrelated_db.is_file()
