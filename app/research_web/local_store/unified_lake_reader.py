"""Option-A Unified Research Lake read-through mixin (pure stdlib RO SQLite WAL + optional DuckDB).

Backward-compatible facade delegating non-bar queries, metadata TTL caching, single-flight
coalescing, DuckDB vectorized reads, status summaries, search cache, and table previews to
`app.research_web.local_store.lake_reader`.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

from core.observability import get_logger

from ..datahub import providers
from ..datahub.contracts import RAW_STOCK_SEMANTICS, BusinessQuery
from ..datahub.providers import ProviderError, cn_stock_identity
from .lake_reader import (
    _ASSET_COVERAGE_GROUPS,
    _BATCH_SQL_CHUNK_SIZE,
    _CN_STOCK_VERIFIED_SOURCES,
    _CNY_STOCK_FIELDS,
    _DIM_ASSETS_QUERY_CACHE_MAX,
    _DISK_USAGE_CACHE_TTL_SECONDS,
    _DISK_USAGE_FALLBACK_LOCK,
    _LAKE_SOURCE_TO_DATAHUB,
    _METADATA_CACHE_TTL_SECONDS,
    _PREVIEW_FALLBACK_ORDER_COLS,
    _PREVIEW_LIMIT_MAX,
    _PREVIEW_LIMIT_MIN,
    _SAFE_SQL_IDENT_RE,
    _SHANGHAI_TZ,
    DATASET_DISPLAY_PRIORITY,
    LocalReadThroughPlan,
    MetadataTTLCache,
    _deduplicate_rows_by_date,
    _group_contiguous_date_ranges,
    _is_live_stock_quote_query,
    _json_safe_cell,
    _lake_asset_list_date,
    _lake_dynamic_adjust_rows,
    _lake_window_has_coverage_gap,
    _map_lake_source,
    _normalize_batch_symbol_candidates,
    _resolve_global_commodity_lake_candidates,
    _utc_now,
    _weekday_dates,
    apply_sqlite_perf_pragmas,
    bars_date_bounds_for_types,
    classify_dim_asset_group,
    compute_asset_coverage_summary,
    compute_disk_usage_cached,
    compute_unified_lake_status_summary,
    compute_valuation_percentile_cross_section,
    detect_external_pit_scheduler,
    fetch_bars_batch_accelerated,
    is_duckdb_available,
    list_unified_lake_open_gaps,
    load_dim_assets_search_index,
    plan_non_bar_query,
    preview_unified_lake_table,
    safe_dir_bytes,
    search_lake_assets_cached,
    sqlite_file_fingerprint,
)
from .models import (
    LocalStoreError,
    canonical_json_bytes,
    normalize_date_str,
    parse_utc_datetime,
)
from .workdisk import verify_workdisk_root

log = get_logger(__name__)

__all__ = [
    "_ASSET_COVERAGE_GROUPS",
    "_BATCH_SQL_CHUNK_SIZE",
    "_CNY_STOCK_FIELDS",
    "_CN_STOCK_VERIFIED_SOURCES",
    "_DIM_ASSETS_QUERY_CACHE_MAX",
    "_DISK_USAGE_CACHE_TTL_SECONDS",
    "_DISK_USAGE_FALLBACK_LOCK",
    "_LAKE_SOURCE_TO_DATAHUB",
    "_METADATA_CACHE_TTL_SECONDS",
    "_PREVIEW_FALLBACK_ORDER_COLS",
    "_PREVIEW_LIMIT_MAX",
    "_PREVIEW_LIMIT_MIN",
    "_SAFE_SQL_IDENT_RE",
    "_SHANGHAI_TZ",
    "LocalReadThroughPlan",
    "MetadataTTLCache",
    "UnifiedLakeReaderMixin",
    "_group_contiguous_date_ranges",
    "_is_live_stock_quote_query",
    "_json_safe_cell",
    "_lake_asset_list_date",
    "_lake_dynamic_adjust_rows",
    "_lake_window_has_coverage_gap",
    "_map_lake_source",
    "_resolve_global_commodity_lake_candidates",
    "_utc_now",
    "_weekday_dates",
    "apply_sqlite_perf_pragmas",
    "is_duckdb_available",
    "sqlite_file_fingerprint",
]


class UnifiedLakeReaderMixin:
    """Thread-local RO connection pool and Option-A unified lake read-through methods."""

    enabled: bool
    lake_root: Path | None
    require_workdisk: bool | None
    clock: Callable[[], datetime]
    _lake_tls: threading.local
    _lake_conns_lock: threading.Lock
    _lake_conns: set[sqlite3.Connection]

    _DATASET_DISPLAY_PRIORITY: ClassVar[dict[str, int]] = dict(DATASET_DISPLAY_PRIORITY)

    def _get_metadata_cache(self) -> MetadataTTLCache:
        cache: MetadataTTLCache | None = getattr(self, "_metadata_ttl_cache", None)
        if cache is not None:
            return cache
        lock = getattr(self, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
        with lock:
            cache = getattr(self, "_metadata_ttl_cache", None)
            if cache is None:
                cache = MetadataTTLCache()
                self._metadata_ttl_cache = cache
            return cache

    def _lake_db_path(self) -> Path | None:
        if not self.enabled or self.lake_root is None:
            return None
        db_path = self.lake_root / "lake" / "research.sqlite3"
        try:
            verify_workdisk_root(
                self.lake_root,
                require_workdisk=self.require_workdisk,
                use_cache=True,
            )
            if db_path.is_symlink() or not db_path.is_file():
                return None
            return db_path
        except (LocalStoreError, OSError) as exc:
            log.debug("unified_lake_unavailable", error=str(exc))
            return None

    @staticmethod
    def _apply_lake_ro_pragmas(conn: sqlite3.Connection) -> None:
        """Tune read-only SQLite connection for multi-GB WAL reads via shared L0 kernel."""
        apply_sqlite_perf_pragmas(
            conn,
            readonly=True,
            cache_kb_env="RWB_SQLITE_RO_CACHE_KB",
            mmap_bytes_env="RWB_SQLITE_RO_MMAP_BYTES",
        )

    def _open_lake_ro(self) -> sqlite3.Connection | None:
        db_path = self._lake_db_path()
        if db_path is None:
            return None
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
            self._apply_lake_ro_pragmas(conn)
            conn.row_factory = sqlite3.Row
            has_v2 = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bars_daily_raw'"
            ).fetchone()
            if has_v2 is None:
                conn.close()
                return None
            return conn
        except sqlite3.Error as exc:
            log.debug("unified_lake_open_failed", error=str(exc))
            return None

    def _invalidate_lake_ro(self) -> None:
        """Drop and close the calling thread's cached unified-lake RO connection."""
        cached_conn: sqlite3.Connection | None = getattr(self._lake_tls, "conn", None)
        self._lake_tls.conn = None
        self._lake_tls.file_key = None
        self._lake_tls.non_v2_sig = None
        lock = getattr(self, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
        with lock:
            if cached_conn is not None:
                self._lake_conns.discard(cached_conn)
            self._dim_assets_search_cache = None
            meta_cache: MetadataTTLCache | None = getattr(self, "_metadata_ttl_cache", None)
        if meta_cache is not None:
            meta_cache.invalidate()
        if cached_conn is not None:
            try:
                cached_conn.close()
            except sqlite3.Error as exc:
                log.debug("unified_lake_conn_close_failed", error=str(exc))

    def _get_lake_ro(self) -> sqlite3.Connection | None:
        """Borrow a thread-local cached RO connection to the unified lake (auto-heals on inode change)."""
        db_path = self._lake_db_path()
        if db_path is None:
            self._invalidate_lake_ro()
            return None
        try:
            st = db_path.stat()
        except OSError:
            self._invalidate_lake_ro()
            return None

        file_key = (str(db_path), st.st_dev, st.st_ino)
        cached_conn: sqlite3.Connection | None = getattr(self._lake_tls, "conn", None)
        if cached_conn is not None and getattr(self._lake_tls, "file_key", None) == file_key:
            return cached_conn

        non_v2_sig = (file_key, st.st_mtime_ns, st.st_size)
        if cached_conn is None and getattr(self._lake_tls, "non_v2_sig", None) == non_v2_sig:
            return None

        self._invalidate_lake_ro()
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
            self._apply_lake_ro_pragmas(conn)
            conn.row_factory = sqlite3.Row
            has_v2 = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bars_daily_raw'"
            ).fetchone()
            if has_v2 is None:
                conn.close()
                self._lake_tls.non_v2_sig = non_v2_sig
                return None
            self._lake_tls.conn = conn
            self._lake_tls.file_key = file_key
            self._lake_tls.non_v2_sig = None
            with self._lake_conns_lock:
                self._lake_conns.add(conn)
            return conn
        except sqlite3.Error as exc:
            log.debug("unified_lake_open_failed", error=str(exc))
            return None

    def close(self) -> None:
        """Close all cached thread-local unified-lake read-only connections."""
        with self._lake_conns_lock:
            conns = list(self._lake_conns)
            self._lake_conns.clear()
            self._dim_assets_search_cache = None
            meta_cache: MetadataTTLCache | None = getattr(self, "_metadata_ttl_cache", None)
        if meta_cache is not None:
            meta_cache.invalidate()
        self._lake_tls.conn = None
        self._lake_tls.file_key = None
        self._lake_tls.non_v2_sig = None
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error as exc:
                log.debug("unified_lake_conn_close_failed", error=str(exc))

    def __del__(self) -> None:
        try:
            self.close()
        except (sqlite3.Error, RuntimeError, AttributeError) as exc:
            log.debug("local_data_reader_del_cleanup_ignored", error=str(exc))

    @staticmethod
    def _lake_has_market_calendar(conn: sqlite3.Connection, market: str) -> bool:
        try:
            row = conn.execute(
                "SELECT 1 FROM trading_calendar WHERE market = ? AND is_trading_day = 1 LIMIT 1",
                (market,),
            ).fetchone()
            return row is not None
        except sqlite3.Error as exc:
            log.debug("unified_lake_calendar_check_failed", market=market, error=str(exc))
            return False

    @staticmethod
    def _lake_calendar_dates(
        conn: sqlite3.Connection,
        start_str: str,
        end_str: str,
        *,
        market: str = "CN",
    ) -> list[str]:
        rows = conn.execute(
            """
            SELECT trade_date FROM trading_calendar
            WHERE market = ? AND is_trading_day = 1 AND trade_date >= ? AND trade_date <= ?
            ORDER BY trade_date ASC
            """,
            (market, start_str, end_str),
        ).fetchall()
        dates = [str(r["trade_date"]) for r in rows]
        max_row = conn.execute(
            "SELECT MAX(trade_date) AS mx FROM trading_calendar WHERE market = ? AND is_trading_day = 1",
            (market,),
        ).fetchone()
        max_cal = str(max_row["mx"]) if (max_row and max_row["mx"]) else None
        if not dates and max_cal is None:
            return _weekday_dates(start_str, end_str)
        if max_cal is not None and end_str > max_cal:
            tail_start_d = max(
                date.fromisoformat(start_str), date.fromisoformat(max_cal) + timedelta(days=1)
            )
            if tail_start_d <= date.fromisoformat(end_str):
                dates.extend(_weekday_dates(tail_start_d.isoformat(), end_str))
        return sorted(set(dates))

    def _lake_plan_bars_daily(
        self,
        conn: sqlite3.Connection,
        query: BusinessQuery,
        *,
        exact_source: str | None,
        allowed_sources: set[str] | None,
        expected_dates: Sequence[date | str] | None,
    ) -> LocalReadThroughPlan | None:
        params = query.parameters
        freq = str(params.get("frequency", "daily")).lower()
        if freq not in {"daily", "day", "1d"}:
            return None
        asset_type = str(params.get("asset_type", "stock")).lower()
        adj = str(params.get("adjustment", "none")).lower()
        if adj not in {"none", "qfq", "hfq"}:
            return None
        asset = str(params.get("asset", "")).strip().upper()
        if not asset:
            return None
        if "." not in asset and len(asset) == 6 and asset.isdigit():
            if asset.startswith(("60", "68", "90", "51", "56", "58")):
                asset = f"{asset}.SH"
            elif asset.startswith(("00", "30", "20", "15", "16", "39")):
                asset = f"{asset}.SZ"
            elif asset.startswith(("92", "8", "4")):
                asset = f"{asset}.BJ"

        start_d = normalize_date_str(params.get("start_date")) if params.get("start_date") else None
        end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
        as_of_dt = parse_utc_datetime(query.as_of)
        as_of_day = as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat() if as_of_dt else None

        market_code = "CN"
        currency_code = "CNY"
        is_commodity = False
        query_symbols: list[str] = [asset]
        out_asset_symbol = asset
        commodity_match = _resolve_global_commodity_lake_candidates(asset)
        if asset_type == "commodity" or commodity_match is not None:
            type_clause = "+asset_type = 'commodity'"
            market_code = "US"
            currency_code = "USD"
            is_commodity = True
            if commodity_match is not None:
                out_asset_symbol, cand_tuple = commodity_match
                query_symbols = list(cand_tuple)
        elif asset_type == "hk_stock" or (asset_type == "stock" and asset.endswith(".HK")):
            type_clause = "+asset_type = 'hk_stock'"
            market_code = "HK"
            currency_code = "HKD"
        elif asset_type == "us_stock" or (asset_type == "stock" and asset.endswith(".US")):
            type_clause = "+asset_type = 'us_stock'"
            market_code = "US"
            currency_code = "USD"
        elif asset_type == "stock":
            type_clause = "+asset_type = 'stock'"
        elif asset_type == "etf":
            type_clause = "+asset_type = 'etf'"
        elif asset_type == "index":
            type_clause = "+asset_type IN ('benchmark', 'sw1', 'global_index', 'index')"
            # Price-index .SH <-> .CSI and .SZ <-> .CNI equivalence in lake (never cross-match H/N total-return).
            if re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.SH", asset):
                query_symbols = [asset, f"{asset[:6]}.CSI"]
            elif re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.CSI", asset):
                query_symbols = [asset, f"{asset[:6]}.SH"]
            elif re.fullmatch(r"399[0-9]{3}\.SZ", asset):
                query_symbols = [asset, f"{asset[:6]}.CNI"]
            elif re.fullmatch(r"399[0-9]{3}\.CNI", asset):
                query_symbols = [asset, f"{asset[:6]}.SZ"]
        else:
            return None

        if len(query_symbols) == 1:
            clauses = ["symbol = ?", type_clause]
            sql_params: list[Any] = [query_symbols[0]]
        else:
            placeholders = ",".join("?" for _ in query_symbols)
            clauses = [f"symbol IN ({placeholders})", type_clause]
            sql_params = list(query_symbols)
        if start_d is not None:
            clauses.append("trade_date >= ?")
            sql_params.append(start_d)
        if end_d is not None:
            clauses.append("trade_date <= ?")
            sql_params.append(end_d)
        if as_of_day is not None:
            clauses.append("available_at <= ?")
            sql_params.append(as_of_day)

        raw_rows = conn.execute(
            f"""
            SELECT symbol, trade_date, asset_type, open, high, low, close, preclose,
                   volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                   is_st, available_at, pit_basis, source
            FROM bars_daily_raw
            WHERE {' AND '.join(clauses)}
            ORDER BY trade_date ASC
            """,
            sql_params,
        ).fetchall()
        if not raw_rows:
            return None
        if len(query_symbols) > 1:
            raw_rows = _deduplicate_rows_by_date(
                raw_rows, date_col="trade_date", symbol_order=query_symbols
            )
        matched_lake_symbol = (
            query_symbols[0]
            if any(str(r["symbol"]) == query_symbols[0] for r in raw_rows)
            else str(raw_rows[0]["symbol"])
        )
        if asset_type == "index" and str(raw_rows[0]["asset_type"]) == "global_index":
            if asset in {"HSI", "HSCEI", "HSTECH"}:
                market_code = "HK"
                currency_code = "HKD"
            else:
                market_code = "US"
                currency_code = "USD"

        row_sources = {_map_lake_source(r["source"]) for r in raw_rows}
        if "" in row_sources:
            return None
        if exact_source is not None and row_sources != {exact_source}:
            return None
        if allowed_sources is not None and not row_sources.issubset(allowed_sources):
            return None
        mapped_source = (
            exact_source
            if exact_source is not None
            else _map_lake_source(str(raw_rows[-1]["source"]))
        )
        if query.required_semantics == RAW_STOCK_SEMANTICS:
            if (
                asset_type != "stock"
                or currency_code != "CNY"
                or is_commodity
                or adj != "none"
                or not row_sources.issubset(_CN_STOCK_VERIFIED_SOURCES)
            ):
                return None
            try:
                cn_stock_identity(asset)
            except ProviderError:
                return None

        bars_dicts = [dict(r) for r in raw_rows]
        if adj in {"qfq", "hfq"}:
            fac_clauses = ["symbol = ?"]
            fac_params: list[Any] = [matched_lake_symbol]
            if as_of_day is not None:
                fac_clauses.append("available_at <= ?")
                fac_params.append(as_of_day)
            fac_rows = conn.execute(
                f"""
                SELECT trade_date, adj_factor, cum_factor, source
                FROM adjustment_factors
                WHERE {' AND '.join(fac_clauses)}
                ORDER BY trade_date ASC
                """,
                fac_params,
            ).fetchall()
            factors = [
                (str(r["trade_date"]), float(r["adj_factor"]), float(r["cum_factor"]))
                for r in fac_rows
            ]
            used_indices: set[int] = set()
            bars_dicts = _lake_dynamic_adjust_rows(
                bars_dicts, factors, adjust=adj, as_of=as_of_day, used_indices=used_indices
            )
            row_sources.update(_map_lake_source(fac_rows[i]["source"]) for i in used_indices)
            if "" in row_sources or (exact_source is not None and row_sources != {exact_source}):
                return None
            if allowed_sources is not None and not row_sources.issubset(allowed_sources):
                return None
            if not bars_dicts:
                return None
        else:
            for b in bars_dicts:
                b["adjustment"] = "none"

        present_dates = {str(b["trade_date"]) for b in bars_dicts}
        list_date = _lake_asset_list_date(conn, matched_lake_symbol)
        if _lake_window_has_coverage_gap(
            present_dates,
            start_d=start_d,
            end_d=end_d,
            list_date=list_date,
            as_of=query.as_of,
            min_unbounded_rows=5,
        ):
            return None

        now_utc = _utc_now(self.clock)
        today_sh = now_utc.astimezone(_SHANGHAI_TZ).date().isoformat()

        exp_dates: list[str] = []
        if expected_dates is not None and len(expected_dates) > 0:
            exp_dates = sorted({normalize_date_str(d) for d in expected_dates})
        elif start_d is not None and end_d is not None:
            if self._lake_has_market_calendar(conn, market_code):
                exp_dates = self._lake_calendar_dates(conn, start_d, end_d, market=market_code)
                if list_date is not None:
                    exp_dates = [d for d in exp_dates if d >= list_date]
                if (
                    exp_dates
                    and min(present_dates) > exp_dates[0]
                    and len(present_dates) * 2 < len(exp_dates)
                ):
                    return None
            else:
                weekdays = _weekday_dates(start_d, end_d)
                if list_date is not None:
                    weekdays = [d for d in weekdays if d >= list_date]
                if len(weekdays) >= 10 and len(present_dates) * 2 < len(weekdays):
                    return None
        elif (
            end_d is None
            and query.as_of is None
            and date.fromisoformat(today_sh).weekday() < 5
            and today_sh not in present_dates
        ):
            exp_dates = sorted(present_dates | {today_sh})

        open_gap_dates: set[str] = set()
        gap_clauses = ["symbol = ?", "state = 'open'", "dataset_key = 'bars_daily_raw'"]
        gap_params: list[Any] = [matched_lake_symbol]
        if start_d is not None:
            gap_clauses.append("missing_date >= ?")
            gap_params.append(start_d)
        if end_d is not None:
            gap_clauses.append("missing_date <= ?")
            gap_params.append(end_d)
        try:
            for gr in conn.execute(
                f"SELECT missing_date FROM sync_gaps WHERE {' AND '.join(gap_clauses)}",
                gap_params,
            ).fetchall():
                open_gap_dates.add(str(gr["missing_date"]))
        except sqlite3.Error as exc:
            log.debug(
                "unified_lake_open_gaps_lookup_failed",
                symbol=matched_lake_symbol,
                error=str(exc),
            )

        missing_set = set(open_gap_dates)
        if exp_dates:
            missing_set |= set(exp_dates) - present_dates
        if (
            query.as_of is None
            and end_d is not None
            and end_d >= today_sh
            and date.fromisoformat(today_sh).weekday() < 5
            and today_sh not in present_dates
        ):
            missing_set.add(today_sh)

        missing_sorted = sorted(missing_set)

        out_rows = [
            {
                "asset": (
                    out_asset_symbol if (is_commodity or len(query_symbols) > 1) else b["symbol"]
                ),
                "date": b["trade_date"],
                "open": b.get("open"),
                "high": b.get("high"),
                "low": b.get("low"),
                "close": b.get("close"),
                "volume": b.get("volume"),
                "turnover": b.get("amount"),
                "turnover_rate_pct": b.get("turnover_rate_pct"),
                "pct_chg": b.get("pct_chg"),
                "pe_ttm": b.get("pe_ttm"),
                "pb_mrq": b.get("pb_mrq"),
                "ps_ttm": b.get("ps_ttm"),
                "adjustment": b.get("adjustment", adj),
            }
            for b in bars_dicts
        ]
        raw_bytes = [canonical_json_bytes(out_rows)]
        if is_commodity:
            fields: dict[str, dict[str, str | None]] = {
                "open": {"unit": "currency", "currency": currency_code},
                "high": {"unit": "currency", "currency": currency_code},
                "low": {"unit": "currency", "currency": currency_code},
                "close": {"unit": "currency", "currency": currency_code},
                "volume": {"unit": "contract", "currency": None},
                "turnover": {"unit": "currency", "currency": currency_code},
            }
        elif asset_type == "stock" and currency_code == "CNY":
            fields = dict(_CNY_STOCK_FIELDS)
        else:
            fields = {
                "open": {"unit": "currency_per_share", "currency": currency_code},
                "high": {"unit": "currency_per_share", "currency": currency_code},
                "low": {"unit": "currency_per_share", "currency": currency_code},
                "close": {"unit": "currency_per_share", "currency": currency_code},
                "volume": {"unit": "share", "currency": None},
                "turnover": {"unit": "currency", "currency": currency_code},
            }
        as_of_val = (
            query.as_of.astimezone(UTC).isoformat()
            if query.as_of is not None
            else max((r["date"] for r in out_rows), default=None)
        )
        local_result = providers.Result(
            rows=out_rows,
            raw=raw_bytes,
            source_url=f"unified-lake://bars_daily_raw/{mapped_source}",
            status="complete" if not missing_sorted else "partial",
            pages_fetched=1,
            provider_total=len(out_rows),
            pagination_complete=not missing_sorted,
            fields=fields,
            as_of=as_of_val,
            raw_bytes=sum(len(b) for b in raw_bytes),
            provider_id=mapped_source,
            metadata={
                "local_store_hit": True,
                "unified_lake_hit": True,
                "local_store_sources": sorted(row_sources),
                "local_store_dataset_id": f"unified_lake.bars_daily_raw.{adj}",
                "availability_basis": str(raw_rows[0]["pit_basis"] or "vendor_native"),
                "historical_point_in_time": True,
                "quality_accepted": not missing_sorted,
            },
        )

        if not missing_sorted:
            return LocalReadThroughPlan(
                status="complete",
                local_result=local_result,
                expected_dates=tuple(exp_dates),
                source=mapped_source,
            )

        if query.as_of is not None:
            return None
        gap_ranges = _group_contiguous_date_ranges(missing_sorted)
        if not gap_ranges or len(gap_ranges) > 8:
            return None
        return LocalReadThroughPlan(
            status="partial_gaps",
            local_result=local_result,
            missing_ranges=gap_ranges,
            missing_dates=tuple(missing_sorted),
            expected_dates=tuple(exp_dates),
            source=mapped_source,
        )

    def _lake_plan_non_bar_query(
        self,
        conn: sqlite3.Connection,
        query: BusinessQuery,
        *,
        exact_source: str | None,
        allowed_sources: set[str] | None,
    ) -> LocalReadThroughPlan | None:
        return plan_non_bar_query(
            conn,
            query,
            exact_source=exact_source,
            allowed_sources=allowed_sources,
        )

    @staticmethod
    def _normalize_batch_symbol_candidates(raw_symbol: str) -> tuple[str, tuple[str, ...]]:
        return _normalize_batch_symbol_candidates(raw_symbol)

    def read_bars_batch(
        self,
        symbols: Sequence[str],
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        adjust: str = "qfq",
        *,
        as_of: str | datetime | None = None,
        asset_types: Sequence[str] | None = None,
        use_duckdb: bool = True,
    ) -> dict[str, list[dict[str, Any]]]:
        """Batch read daily bars for multiple symbols (DuckDB Parquet/SQLite accelerated with SQLite fallback)."""
        adj_mode = str(adjust or "none").strip().lower()
        if adj_mode not in {"none", "qfq", "hfq"}:
            raise ValueError(f"unsupported_adjustment:{adjust}")
        if not symbols:
            return {}

        conn = self._get_lake_ro()
        if conn is None:
            return {}
        db_path = self._lake_db_path()

        requested_order: list[tuple[str, tuple[str, ...]]] = []
        seen_req: set[str] = set()
        all_candidates: list[str] = []
        seen_cands: set[str] = set()
        for raw_sym in symbols:
            canonical, cands = self._normalize_batch_symbol_candidates(raw_sym)
            if not canonical or canonical in seen_req:
                continue
            seen_req.add(canonical)
            requested_order.append((canonical, cands))
            for cand in cands:
                if cand not in seen_cands:
                    seen_cands.add(cand)
                    all_candidates.append(cand)
        if not all_candidates:
            return {}

        start_d = normalize_date_str(start_date) if start_date is not None else None
        end_d = normalize_date_str(end_date) if end_date is not None else None
        as_of_day: str | None = None
        if as_of is not None:
            if isinstance(as_of, datetime):
                as_of_dt = parse_utc_datetime(as_of)
                as_of_day = (
                    as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat() if as_of_dt else None
                )
            elif isinstance(as_of, date):
                as_of_day = as_of.isoformat()
            else:
                as_of_raw = str(as_of).strip()
                if len(as_of_raw) == 10 and as_of_raw[4:5] == "-" and as_of_raw[7:8] == "-":
                    as_of_day = normalize_date_str(as_of_raw)
                else:
                    as_of_dt = parse_utc_datetime(as_of_raw)
                    as_of_day = (
                        as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat()
                        if as_of_dt is not None
                        else normalize_date_str(as_of_raw)
                    )

        norm_types = (
            tuple(str(t).strip().lower() for t in asset_types if str(t).strip())
            if asset_types
            else ()
        )

        try:
            bars_by_lake_sym, factors_by_sym, _engine = fetch_bars_batch_accelerated(
                db_path,
                conn,
                candidates=all_candidates,
                start_date=start_d,
                end_date=end_d,
                as_of_day=as_of_day,
                asset_types=norm_types,
                adjust=adj_mode,
                use_duckdb=use_duckdb,
            )
        except sqlite3.Error as exc:
            self._invalidate_lake_ro()
            log.warning(
                "unified_lake_batch_bars_failed",
                symbol_count=len(requested_order),
                error=str(exc),
            )
            return {}

        if not bars_by_lake_sym:
            return {}

        out: dict[str, list[dict[str, Any]]] = {}
        for req_sym, cands in requested_order:
            matched_lake_sym = next((c for c in cands if c in bars_by_lake_sym), None)
            if matched_lake_sym is None:
                continue
            if adj_mode == "none" and len(cands) > 1:
                merged_by_date: dict[str, dict[str, Any]] = {}
                for cand in cands:
                    for bar in bars_by_lake_sym.get(cand, ()):
                        td = str(bar["trade_date"])
                        if td not in merged_by_date:
                            merged_by_date[td] = bar
                raw_bars = [merged_by_date[td] for td in sorted(merged_by_date)]
            else:
                dedup_by_date: dict[str, dict[str, Any]] = {}
                for bar in bars_by_lake_sym[matched_lake_sym]:
                    td = str(bar["trade_date"])
                    if td not in dedup_by_date:
                        dedup_by_date[td] = bar
                raw_bars = [dedup_by_date[td] for td in sorted(dedup_by_date)]
            if adj_mode in {"qfq", "hfq"}:
                adjusted = _lake_dynamic_adjust_rows(
                    raw_bars,
                    factors_by_sym.get(matched_lake_sym, []),
                    adjust=adj_mode,
                    as_of=as_of_day,
                )
            else:
                adjusted = [{**b, "adjustment": "none"} for b in raw_bars]
            if not adjusted:
                continue
            out[req_sym] = [
                {
                    "asset": req_sym,
                    "date": str(b["trade_date"]),
                    "open": b.get("open"),
                    "high": b.get("high"),
                    "low": b.get("low"),
                    "close": b.get("close"),
                    "volume": b.get("volume"),
                    "turnover": b.get("amount"),
                    "turnover_rate_pct": b.get("turnover_rate_pct"),
                    "pct_chg": b.get("pct_chg"),
                    "pe_ttm": b.get("pe_ttm"),
                    "pb_mrq": b.get("pb_mrq"),
                    "ps_ttm": b.get("ps_ttm"),
                    "adjustment": b.get("adjustment", adj_mode),
                    "source": _map_lake_source(str(b.get("source") or "")),
                }
                for b in adjusted
            ]
        return out

    def query_valuation_cross_section(
        self,
        *,
        symbols: Sequence[str] | None = None,
        asset_types: Sequence[str] | None = ("stock",),
        as_of: str | date | None = None,
        lookback_bars: int = 750,
        use_duckdb: bool = True,
    ) -> dict[str, dict[str, Any]]:
        """Vectorized PE/PB/PS historical & cross-sectional percentiles (DuckDB + SQLite fallback)."""
        conn = self._get_lake_ro()
        if conn is None:
            return {}
        db_path = self._lake_db_path()
        as_of_day = normalize_date_str(as_of) if as_of is not None else None
        try:
            return compute_valuation_percentile_cross_section(
                db_path,
                conn,
                symbols=symbols,
                asset_types=asset_types,
                as_of_date=as_of_day,
                lookback_bars=lookback_bars,
                use_duckdb=use_duckdb,
            )
        except sqlite3.Error as exc:
            self._invalidate_lake_ro()
            log.warning("unified_lake_valuation_xsec_failed", error=str(exc))
            return {}

    # ------------------------------------------------------------------
    # Option-A Unified Lake Status, Coverage, Gaps, Search Cache & Preview
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_external_pit_scheduler(
        lake_root: Path,
        recent_runs: Sequence[dict[str, Any]],
        in_flight_tasks: int,
    ) -> dict[str, Any]:
        return detect_external_pit_scheduler(lake_root, recent_runs, in_flight_tasks)

    @staticmethod
    def _safe_dir_bytes(path: Path) -> int:
        return safe_dir_bytes(path)

    def _disk_usage_cache_key(self, db_path: Path) -> tuple[str, int, int, int, int]:
        root_key = str(self.lake_root) if self.lake_root is not None else ""
        _, db_mtime_ns, db_size, wal_mtime_ns, wal_size = sqlite_file_fingerprint(db_path)
        return (root_key, db_mtime_ns, db_size, wal_mtime_ns, wal_size)

    def _compute_disk_usage_cached(self, db_path: Path) -> dict[str, int]:
        return compute_disk_usage_cached(self, db_path)

    @staticmethod
    def _classify_dim_asset_group(asset_type: str, exchange: str) -> str:
        return classify_dim_asset_group(asset_type, exchange)

    @staticmethod
    def _bars_date_bounds_for_types(
        conn: sqlite3.Connection, bar_types: Sequence[str]
    ) -> tuple[str | None, str | None]:
        return bars_date_bounds_for_types(conn, bar_types)

    def _compute_asset_coverage_summary(
        self,
        conn: sqlite3.Connection,
        catalog_bounds: dict[str, tuple[str | None, str | None]],
    ) -> list[dict[str, Any]]:
        return compute_asset_coverage_summary(
            self, conn, catalog_bounds, db_path=self._lake_db_path()
        )

    def unified_lake_status_summary(
        self, *, include_disk_usage: bool = True
    ) -> dict[str, Any] | None:
        return compute_unified_lake_status_summary(self, include_disk_usage=include_disk_usage)

    def unified_lake_list_open_gaps(
        self,
        dataset_id: str,
        *,
        symbol: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]] | None:
        return list_unified_lake_open_gaps(self, dataset_id, symbol=symbol, limit=limit)

    def _dim_assets_cache_key(self, db_path: Path) -> tuple[str, int, int, int, int]:
        return sqlite_file_fingerprint(db_path)

    def _load_dim_assets_search_index(self) -> dict[str, Any] | None:
        return load_dim_assets_search_index(self)

    def search_lake_assets_cached(
        self,
        query: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        return search_lake_assets_cached(self, query, limit=limit)

    @staticmethod
    def _json_safe_cell(val: Any) -> Any:
        return _json_safe_cell(val)

    def unified_lake_preview_table(
        self,
        dataset_id: str,
        limit: int = 10,
    ) -> dict[str, Any] | None:
        return preview_unified_lake_table(self, dataset_id, limit=limit)
