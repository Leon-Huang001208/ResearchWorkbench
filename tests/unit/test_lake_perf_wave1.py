"""Offline unit tests for Track 1 (Lake Performance & Speed — Wave 1).

Covers:
1. `lake_store.py`: missing indexes (`idx_dim_assets_tag`, `idx_sync_runs_started`),
   fast incremental `refresh_data_catalog_stats` (zero full-table COUNT scan),
   thread-safe `lake_write_lock`, and `LakeIngestRun` context manager lifecycle.
2. `export_duckdb_parquet.py`: DuckDB native `sqlite_scanner` ATTACH/COPY path,
   clean fallback to explicit-schema PyArrow streamer, optional Hive-partitioned
   `bars_daily_raw` export preserving backward-compatible `bars_daily_raw` & compat views.
3. `daily_equity_sync.py`: parallel independent upstream-domain lanes with per-domain
   politeness ordering, single-writer SQLite safety, fault isolation, `dry_run` compat,
   and `LakeIngestRun` audit + incremental catalog wiring.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from research_engine.ingest import daily_equity_sync as des
from research_engine.ingest import export_duckdb_parquet as edp
from research_engine.ingest import lake_store as ls

# ---------------------------------------------------------------------------
# 1. lake_store.py: Indexes, incremental catalog stats, lock & LakeIngestRun
# ---------------------------------------------------------------------------


def test_lake_store_indexes_created_and_used(tmp_path: Path) -> None:
    db = tmp_path / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db, knowledge_path=tmp_path / "knowledge" / "k.sqlite3")

    with ls.connect_research(db_path=db, readonly=False) as conn:
        idx_names = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
        }
        assert "idx_dim_assets_tag" in idx_names
        assert "idx_sync_runs_started" in idx_names

        # Seed rows and verify SQLite query planner uses both indexes
        conn.execute("""
            INSERT INTO dim_assets
            (symbol, code, name, asset_type, exchange, board_type, tag, as_of_date, source)
            VALUES ('600519.SH', '600519', '贵州茅台', 'stock', 'SH', 'MAIN', 'core_white_horse', '2026-12-30', 'test')
            """)
        ls.record_sync_run(
            conn,
            run_id="run_idx_1",
            pipeline_name="daily_equity_sync",
            status="succeeded",
            started_at="2026-12-30T09:15:00+00:00",
            finished_at="2026-12-30T09:16:00+00:00",
        )
        plan_tag = " ".join(
            str(r[3])
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT symbol FROM dim_assets WHERE tag = 'core_white_horse'"
            ).fetchall()
        )
        plan_runs = " ".join(
            str(r[3])
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT run_id FROM sync_runs ORDER BY started_at DESC LIMIT 5"
            ).fetchall()
        )
        assert "idx_dim_assets_tag" in plan_tag
        assert "idx_sync_runs_started" in plan_runs


def test_refresh_data_catalog_stats_incremental_avoids_full_scan(tmp_path: Path) -> None:
    db = tmp_path / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db, knowledge_path=tmp_path / "knowledge" / "k.sqlite3")

    with ls.connect_research(db_path=db, readonly=False) as conn:
        # Simulate a 66M-row historical catalog baseline while physical table has only 2 rows
        conn.execute("""
            UPDATE data_catalog
            SET row_count = 66000000, min_date = '1991-01-02', max_date = '2026-12-29'
            WHERE table_name = 'bars_daily_raw'
            """)
        conn.execute("""
            UPDATE data_catalog
            SET row_count = 5500, min_date = NULL, max_date = NULL
            WHERE table_name = 'dim_assets'
            """)
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, available_at, pit_basis, source)
            VALUES (?, ?, 'stock', 10.0, 11.0, 9.5, 10.5, ?, 'vendor_native', 'test')
            """,
            [
                ("600519.SH", "2026-12-29", "2026-12-29"),
                ("600519.SH", "2026-12-30", "2026-12-30"),
            ],
        )

        # Incremental update: MUST add delta to 66,000,000 instead of running SELECT COUNT(*) -> 2
        res = ls.refresh_data_catalog_stats(
            conn,
            tables=["bars_daily_raw"],
            incremental_counts={"bars_daily_raw": 5200},
            incremental_max_dates={"bars_daily_raw": "2026-12-30"},
        )
        assert res == {"bars_daily_raw": 66_005_200}

        row_bars = conn.execute(
            "SELECT row_count, min_date, max_date FROM data_catalog WHERE table_name = 'bars_daily_raw'"
        ).fetchone()
        assert int(row_bars["row_count"]) == 66_005_200
        assert row_bars["min_date"] == "1991-01-02"
        assert row_bars["max_date"] == "2026-12-30"

        # Passing incremental_counts without tables only touches those keys (never scans all 32)
        res_only_dim = ls.refresh_data_catalog_stats(
            conn,
            incremental_counts={"dim_assets": 12},
        )
        assert res_only_dim == {"dim_assets": 5512}
        # bars_daily_raw untouched
        row_bars2 = conn.execute(
            "SELECT row_count FROM data_catalog WHERE table_name = 'bars_daily_raw'"
        ).fetchone()
        assert int(row_bars2["row_count"]) == 66_005_200

        # Full exact refresh when incremental_counts is omitted still works accurately
        exact = ls.refresh_data_catalog_stats(conn, tables=["bars_daily_raw"])
        assert exact == {"bars_daily_raw": 2}
        row_exact = conn.execute(
            "SELECT row_count, min_date, max_date FROM data_catalog WHERE table_name = 'bars_daily_raw'"
        ).fetchone()
        assert int(row_exact["row_count"]) == 2
        assert row_exact["min_date"] == "2026-12-29"
        assert row_exact["max_date"] == "2026-12-30"


def test_lake_ingest_run_lifecycle_lock_watermark_catalog_and_failure(tmp_path: Path) -> None:
    lake_root = tmp_path / "lake_root"
    db = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    # Baseline catalog count to verify incremental update
    with ls.connect_research(db_path=db, readonly=False) as conn:
        conn.execute(
            "UPDATE data_catalog SET row_count = 1000, min_date = '2020-01-02', max_date = '2026-12-28' "
            "WHERE table_name = 'bars_daily_raw'"
        )

    # 1. hold_lock=True happy path
    with ls.LakeIngestRun(
        "unit_single_writer",
        mode="incremental",
        db_path=db,
        lake_root=lake_root,
        hold_lock=True,
    ) as run:
        assert run.conn is not None
        written = run.upsert_many(
            "bars_daily_raw",
            [
                "symbol",
                "trade_date",
                "asset_type",
                "open",
                "high",
                "low",
                "close",
                "available_at",
                "pit_basis",
                "source",
            ],
            [
                (
                    "000001.SZ",
                    "2026-12-30",
                    "stock",
                    10.0,
                    10.5,
                    9.8,
                    10.2,
                    "2026-12-30",
                    "vendor_native",
                    "unit_test",
                )
            ],
            max_date="2026-12-30",
        )
        assert written == 1
        run.set_watermark("bars_daily_raw:unit_test", "2026-12-30", 1, "ok", "verified")
        run.set_detail("note", "single_writer_ok")
        run_id_1 = run.run_id

    with ls.connect_research(db_path=db, readonly=True) as conn:
        sr = conn.execute("SELECT * FROM sync_runs WHERE run_id = ?", (run_id_1,)).fetchone()
        assert sr is not None
        assert sr["status"] == "succeeded"
        assert sr["finished_at"] is not None
        assert int(sr["rows_written"]) == 1
        assert json.loads(sr["detail_json"])["note"] == "single_writer_ok"

        wm = conn.execute(
            "SELECT * FROM sync_watermarks WHERE dataset_key = 'bars_daily_raw:unit_test'"
        ).fetchone()
        assert wm is not None
        assert wm["last_date"] == "2026-12-30"
        assert int(wm["row_count"]) == 1

        cat = conn.execute(
            "SELECT row_count, max_date FROM data_catalog WHERE table_name = 'bars_daily_raw'"
        ).fetchone()
        assert int(cat["row_count"]) == 1001
        assert cat["max_date"] == "2026-12-30"

    # 2. hold_lock=False allows nested child write_lock calls without deadlock
    with ls.LakeIngestRun(
        "unit_orchestrator",
        mode="incremental",
        db_path=db,
        lake_root=lake_root,
        hold_lock=False,
    ) as run2:
        assert run2.conn is None
        with (
            ls.lake_write_lock(lake_root, timeout_seconds=5.0),
            ls.connect_research(db_path=db, readonly=False) as conn,
        ):
            conn.execute("""
                INSERT OR REPLACE INTO dim_assets
                (symbol, code, name, asset_type, exchange, board_type, as_of_date, source)
                VALUES ('000001.SZ', '000001', '平安银行', 'stock', 'SZ', 'MAIN', '2026-12-30', 'unit_test')
                """)
        run2.add_rows("dim_assets", written=1, read=1)
        run2.set_status("partial")
        run_id_2 = run2.run_id

    with ls.connect_research(db_path=db, readonly=True) as conn:
        sr2 = conn.execute(
            "SELECT status, rows_written FROM sync_runs WHERE run_id = ?", (run_id_2,)
        ).fetchone()
        assert sr2["status"] == "partial"
        assert int(sr2["rows_written"]) == 1

    # 3. Failure path: records status='failed' in sync_runs & rolls back uncommitted writes
    failed_run_id = "unit_failed_run"
    with (
        pytest.raises(ValueError, match="ingest_kaboom"),
        ls.LakeIngestRun(
            "unit_fail_pipeline",
            db_path=db,
            lake_root=lake_root,
            run_id=failed_run_id,
            hold_lock=True,
        ) as run3,
    ):
        assert run3.conn is not None
        run3.conn.execute("""
                INSERT INTO dim_assets
                (symbol, code, name, asset_type, exchange, board_type, as_of_date, source)
                VALUES ('999999.SH', '999999', '未提交标的', 'stock', 'SH', 'MAIN', '2026-12-30', 'unit_test')
                """)
        raise ValueError("ingest_kaboom")

    with ls.connect_research(db_path=db, readonly=True) as conn:
        sr3 = conn.execute("SELECT * FROM sync_runs WHERE run_id = ?", (failed_run_id,)).fetchone()
        assert sr3 is not None
        assert sr3["status"] == "failed"
        detail3 = json.loads(sr3["detail_json"])
        assert detail3["error_type"] == "ValueError"
        assert "ingest_kaboom" in detail3["error"]
        # Rolled back row must not exist
        rolled = conn.execute("SELECT 1 FROM dim_assets WHERE symbol = '999999.SH'").fetchone()
        assert rolled is None


def test_lake_write_lock_serializes_concurrent_threads(tmp_path: Path) -> None:
    lake_root = tmp_path / "concurrent_lock_lake"
    db = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    active_writers = 0
    max_concurrent_writers = 0
    probe_guard = threading.Lock()
    errors: list[BaseException] = []

    def worker(idx: int) -> None:
        nonlocal active_writers, max_concurrent_writers
        try:
            with ls.lake_write_lock(lake_root, timeout_seconds=10.0):
                with probe_guard:
                    active_writers += 1
                    max_concurrent_writers = max(max_concurrent_writers, active_writers)
                with ls.connect_research(db_path=db, readonly=False) as conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO dim_assets
                        (symbol, code, name, asset_type, exchange, board_type, as_of_date, source)
                        VALUES (?, ?, ?, 'stock', 'SZ', 'MAIN', '2026-12-30', 'thread_test')
                        """,
                        (f"0000{idx:02d}.SZ", f"0000{idx:02d}", f"Stock{idx}"),
                    )
                time.sleep(0.01)
                with probe_guard:
                    active_writers -= 1
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert max_concurrent_writers == 1
    with ls.connect_research(db_path=db, readonly=True) as conn:
        cnt = int(conn.execute("SELECT COUNT(*) FROM dim_assets").fetchone()[0])
    assert cnt == 6


# ---------------------------------------------------------------------------
# 2. export_duckdb_parquet.py: Native sqlite_scanner, fallback & Hive views
# ---------------------------------------------------------------------------


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]):
        self._rows = rows

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakeDuckDBConn:
    """Offline mock DuckDB connection to test native SQL generation, fallback, and Hive views."""

    def __init__(
        self,
        *,
        sqlite_installed: bool = True,
        sqlite_loaded: bool = False,
        fail_copy_tables: set[str] | None = None,
        row_counts: dict[str, int] | None = None,
        staging_path: Path | None = None,
    ) -> None:
        self.sqlite_installed = sqlite_installed
        self.sqlite_loaded = sqlite_loaded
        self.fail_copy_tables = set(fail_copy_tables or ())
        self.row_counts = dict(row_counts or {})
        self.staging_path = staging_path
        self.executed: list[str] = []
        self.closed = False
        if staging_path is not None:
            staging_path.parent.mkdir(parents=True, exist_ok=True)
            staging_path.write_bytes(b"fake-duckdb")

    def execute(self, sql: str) -> _FakeResult:
        self.executed.append(sql)
        upper = sql.strip().upper()
        if "FROM DUCKDB_EXTENSIONS()" in upper:
            return _FakeResult([("sqlite_scanner", self.sqlite_installed, self.sqlite_loaded)])
        if upper.startswith("INSTALL SQLITE"):
            self.sqlite_installed = True
            return _FakeResult([])
        if upper.startswith("LOAD SQLITE"):
            if not self.sqlite_installed:
                raise RuntimeError("sqlite extension not installed")
            self.sqlite_loaded = True
            return _FakeResult([])
        if upper.startswith("COPY ("):
            # Check failure injection
            for tbl in self.fail_copy_tables:
                if f'"{tbl}"' in sql:
                    raise RuntimeError(f"simulated_duckdb_copy_error:{tbl}")
            # Parse target path inside TO '...'
            to_idx = sql.index(") TO '") + len(") TO '")
            end_idx = sql.index("'", to_idx)
            target = Path(sql[to_idx:end_idx])
            if "PARTITION_BY (YEAR)" in upper:
                part = target / "year=2025" / "data_0.parquet"
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(b"PAR1-hive")
                return _FakeResult([(self.row_counts.get("bars_daily_raw", 3),)])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"PAR1-single")
            nrows = 0
            for tbl, cnt in self.row_counts.items():
                if f'"{tbl}"' in sql:
                    nrows = cnt
                    break
            return _FakeResult([(nrows,)])
        if upper.startswith("SELECT COUNT(*)"):
            return _FakeResult([(3,)])
        return _FakeResult([])

    def close(self) -> None:
        self.closed = True


def test_export_duckdb_native_sqlite_scanner_fallback_and_hive_views_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "offline_export_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    kdb_path = lake_root / "knowledge" / "knowledge.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=kdb_path)

    # 1. Verify _ensure_duckdb_sqlite_extension offline safety (never installs unless allow_install=True)
    con_no_ext = _FakeDuckDBConn(sqlite_installed=False, sqlite_loaded=False)
    assert edp._ensure_duckdb_sqlite_extension(con_no_ext, allow_install=False) is False
    assert any("autoinstall_known_extensions=false" in s for s in con_no_ext.executed)
    assert not any("INSTALL sqlite" in s for s in con_no_ext.executed)

    con_allow = _FakeDuckDBConn(sqlite_installed=False, sqlite_loaded=False)
    assert edp._ensure_duckdb_sqlite_extension(con_allow, allow_install=True) is True
    assert any("INSTALL sqlite" in s for s in con_allow.executed)
    assert any("LOAD sqlite" in s for s in con_allow.executed)

    # 2. Full export using fake DuckDB: bars_daily_raw uses native Hive COPY,
    #    dim_assets simulates a DuckDB COPY error and cleanly falls back to PyArrow streamer!
    created_conns: list[_FakeDuckDBConn] = []
    fallback_called: list[str] = []

    def fake_connect(path_str: str) -> _FakeDuckDBConn:
        c = _FakeDuckDBConn(
            sqlite_installed=True,
            sqlite_loaded=False,
            fail_copy_tables={"dim_assets"},
            row_counts={"bars_daily_raw": 5},
            staging_path=Path(path_str),
        )
        created_conns.append(c)
        return c

    def fake_pyarrow_stream(
        _sconn: sqlite3.Connection, table: str, pq_path: Path, **_kw: Any
    ) -> int:
        fallback_called.append(table)
        pq_path.parent.mkdir(parents=True, exist_ok=True)
        pq_path.write_bytes(b"PAR1-pyarrow")
        return 2

    fake_duckdb_mod = types.ModuleType("duckdb")
    fake_duckdb_mod.connect = fake_connect  # type: ignore[attr-defined]
    fake_duckdb_mod.Error = RuntimeError  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "duckdb", fake_duckdb_mod)
    monkeypatch.setattr(edp, "_stream_sqlite_table_to_parquet", fake_pyarrow_stream)

    exported = edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        tables=["bars_daily_raw", "dim_assets"],
        use_duckdb_sqlite=True,
        hive_partition_bars=True,
    )

    assert exported["bars_daily_raw"]["hive_partitioned"] is True
    assert exported["bars_daily_raw"]["engine"] == "duckdb_sqlite"
    assert exported["bars_daily_raw"]["rows"] == 5
    # dim_assets hit simulated COPY error -> fell back to PyArrow streamer
    assert "dim_assets" in fallback_called
    assert exported["dim_assets"]["engine"] == "pyarrow_stream"
    assert exported["dim_assets"]["rows"] == 2

    main_conn = created_conns[0]
    assert any("TYPE SQLITE, READ_ONLY" in s for s in main_conn.executed)
    assert any('DETACH "src_sqlite"' in s for s in main_conn.executed)
    assert any(
        "CREATE OR REPLACE VIEW bars_daily_raw AS SELECT * EXCLUDE (year) FROM read_parquet(" in s
        and "hive_partitioning=true" in s
        for s in main_conn.executed
    )
    assert any(
        "CREATE OR REPLACE VIEW bars_daily_raw_hive AS SELECT * FROM read_parquet(" in s
        for s in main_conn.executed
    )
    assert any("CREATE OR REPLACE VIEW stock_daily_bars AS" in s for s in main_conn.executed)
    assert (lake_root / "lake" / "research.duckdb").is_file()
    assert list((lake_root / "lake").glob("research.duckdb.tmp.*")) == []


def test_export_duckdb_hive_partition_real_duckdb_roundtrip(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    pytest.importorskip("pyarrow")

    lake_root = tmp_path / "real_duckdb_hive_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    kdb_path = lake_root / "knowledge" / "knowledge.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=kdb_path)

    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute("""
            INSERT INTO dim_assets
            (symbol, code, name, asset_type, exchange, board_type, as_of_date, source)
            VALUES ('600519.SH', '600519', '贵州茅台', 'stock', 'SH', 'MAIN', '2026-12-30', 'test'),
                   ('000300.SH', '000300', '沪深300', 'benchmark', 'SH', 'NA', '2026-12-30', 'test')
            """)
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, volume, amount, available_at, pit_basis, source)
            VALUES (?, ?, ?, 100.0, 102.0, 99.0, ?, 1000.0, 100000.0, ?, 'vendor_native', 'test')
            """,
            [
                ("600519.SH", "2024-12-31", "stock", 100.0, "2024-12-31"),
                ("600519.SH", "2025-06-20", "stock", 90.0, "2025-06-20"),
                ("600519.SH", "2026-12-30", "stock", 110.0, "2026-12-30"),
                ("000300.SH", "2026-12-30", "benchmark", 4000.0, "2026-12-30"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, 'vendor_native', 'test')
            """,
            [
                ("600519.SH", "2024-12-31", 0.9, 1.0, "2024-12-31"),
                ("600519.SH", "2025-06-20", 1.0, 1.1111111111, "2025-06-20"),
            ],
        )

    exported = edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        hive_partition_bars=True,
    )
    assert exported["bars_daily_raw"]["hive_partitioned"] is True
    assert exported["bars_daily_raw"]["rows"] == 4

    hive_root = lake_root / "lake" / "bronze" / "bars_daily_raw_hive"
    for yr in ("2024", "2025", "2026"):
        assert (hive_root / f"year={yr}" / "data_0.parquet").is_file()

    con = duckdb.connect(str(lake_root / "lake" / "research.duckdb"), read_only=True)
    try:
        raw_cols = [d[0] for d in con.execute("SELECT * FROM bars_daily_raw LIMIT 0").description]
        assert "year" not in raw_cols
        assert "symbol" in raw_cols and "trade_date" in raw_cols

        hive_rows_2026 = con.execute(
            "SELECT symbol, trade_date FROM bars_daily_raw_hive WHERE year = '2026' ORDER BY symbol"
        ).fetchall()
        assert hive_rows_2026 == [("000300.SH", "2026-12-30"), ("600519.SH", "2026-12-30")]

        # Compat views work identically on top of Hive-backed bars_daily_raw
        stock_bars = con.execute(
            "SELECT trade_date, close, close_qfq FROM stock_daily_bars ORDER BY trade_date"
        ).fetchall()
        assert len(stock_bars) == 3
        assert abs(float(stock_bars[0][2]) - 90.0) < 1e-6
        assert abs(float(stock_bars[2][2]) - 110.0) < 1e-6

        idx_bars = con.execute("SELECT symbol, name, kind FROM index_daily_bars").fetchall()
        assert idx_bars == [("000300.SH", "沪深300", "benchmark")]
    finally:
        con.close()


# ---------------------------------------------------------------------------
# 3. daily_equity_sync.py: Parallel domain lanes, politeness & LakeIngestRun
# ---------------------------------------------------------------------------


def test_daily_equity_sync_dry_run_and_missing_db_compat(tmp_path: Path) -> None:
    dry = des.run_daily_equity_and_signal_incremental(
        db_path=tmp_path / "does_not_exist.sqlite3",
        lake_root=tmp_path,
        dry_run=True,
    )
    assert dry["status"] == "dry_run_plan_only"
    assert "recompute_regime_veto_signals" in dry["steps"]

    missing = des.run_daily_equity_and_signal_incremental(
        db_path=tmp_path / "does_not_exist.sqlite3",
        lake_root=tmp_path,
        dry_run=False,
    )
    assert missing["status"] == "skipped_lake_missing"


def test_daily_equity_sync_parallel_domains_politeness_and_ingest_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "daily_sync_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    # Seed baseline catalog count to prove incremental update (not full COUNT scan)
    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute(
            "UPDATE data_catalog SET row_count = 500000, min_date = '2000-01-04', max_date = '2026-12-29' "
            "WHERE table_name = 'bars_daily_raw'"
        )

    events: list[tuple[str, str, int, float]] = []
    ev_lock = threading.Lock()

    def record_ev(step: str, phase: str) -> None:
        with ev_lock:
            events.append((step, phase, threading.get_ident(), time.monotonic()))

    def fake_bench(*, db_path: Path, lake_root: Path, **_kw: Any) -> dict[str, Any]:
        record_ev("bench", "start")
        with ls.lake_write_lock(lake_root), ls.connect_research(db_path=db_path) as conn:
            ls.update_watermark(conn, "bars_daily_raw:benchmarks_daily", "2026-12-30", 12, "ok")
        record_ev("bench", "end")
        return {
            "status": "succeeded",
            "rows_written": 12,
            "latest_a_share_trade_date": "2026-12-30",
            "errors": [],
        }

    def fake_csi(*, db_path: Path, lake_root: Path, **_kw: Any) -> dict[str, Any]:
        record_ev("csi_official", "start")
        time.sleep(0.06)
        record_ev("csi_official", "end")
        return {"status": "succeeded", "rows_written": 10, "latest_trade_date": "2026-12-30"}

    def fake_full_idx(
        *, db_path: Path, lake_root: Path, trade_date_override: str | None = None
    ) -> dict[str, Any]:
        record_ev("full_idx", "start")
        time.sleep(0.04)
        record_ev("full_idx", "end")
        return {"status": "succeeded", "bars_written": 20, "dim_assets_written": 5}

    def fake_ext_csi(*, db_path: Path, lake_root: Path) -> dict[str, Any]:
        record_ev("ext_csi", "start")
        time.sleep(0.04)
        record_ev("ext_csi", "end")
        return {"status": "succeeded", "rows_written": 8, "latest_trade_date": "2026-12-30"}

    def fake_chinabond(*, db_path: Path, lake_root: Path) -> dict[str, Any]:
        record_ev("chinabond", "start")
        time.sleep(0.10)
        record_ev("chinabond", "end")
        return {"status": "succeeded", "rows_written": 8, "latest_date": "2026-12-30"}

    def fake_sw_etf(*, db_path: Path, lake_root: Path) -> dict[str, Any]:
        record_ev("sw_etf", "start")
        time.sleep(0.06)
        record_ev("sw_etf", "end")
        return {
            "status": "succeeded",
            "sw1_rows_written": 31,
            "sw1_latest_date": "2026-12-30",
            "etf_rows_written": 20,
            "etf_latest_date": "2026-12-30",
        }

    def fake_a_shares(*, trade_date: str, db_path: Path, lake_root: Path) -> dict[str, Any]:
        record_ev("a_shares", "start")
        time.sleep(0.06)
        record_ev("a_shares", "end")
        return {"status": "succeeded", "trade_date": trade_date, "stocks_written": 100}

    def fake_lhb_margin(*, db_path: Path, lake_root: Path) -> dict[str, Any]:
        record_ev("lhb_margin", "start")
        time.sleep(0.05)
        record_ev("lhb_margin", "end")
        raise RuntimeError("eastmoney_rate_limited")

    def fake_multi_asset(
        *, db_path: Path, lake_root: Path, trade_date: str | None = None, dry_run: bool = False
    ) -> dict[str, Any]:
        record_ev("multi_asset", "start")
        time.sleep(0.10)
        record_ev("multi_asset", "end")
        return {"status": "succeeded"}

    def fake_recompute(
        *, db_path: Path, lake_root: Path, export_parquet: bool = True
    ) -> dict[str, Any]:
        record_ev("recompute", "start")
        record_ev("recompute", "end")
        return {
            "status": "succeeded",
            "as_of_date": "2026-12-30",
            "veto_rows_written": 15,
            "parquet_exported": False,
        }

    fake_idx_mod = types.ModuleType("research_engine.ingest.index_universe_sync")
    fake_idx_mod.sync_full_index_universe_daily_snapshot = fake_full_idx  # type: ignore[attr-defined]
    fake_idx_mod.sync_extended_csi_total_return_incremental = fake_ext_csi  # type: ignore[attr-defined]
    fake_idx_mod.sync_chinabond_yield_curve_incremental = fake_chinabond  # type: ignore[attr-defined]

    fake_multi_mod = types.ModuleType("research_engine.ingest.multi_asset_sync")
    fake_multi_mod.run_post_close_multi_asset_incremental = fake_multi_asset  # type: ignore[attr-defined]

    monkeypatch.setattr(des, "sync_benchmarks_and_global_incremental", fake_bench)
    monkeypatch.setattr(des, "sync_csi_official_indices_incremental", fake_csi)
    monkeypatch.setattr(des, "sync_sw31_and_etfs_incremental", fake_sw_etf)
    monkeypatch.setattr(des, "sync_all_a_shares_latest_snapshot", fake_a_shares)
    monkeypatch.setattr(des, "sync_lhb_and_margin_incremental", fake_lhb_margin)
    monkeypatch.setattr(des, "recompute_daily_regime_veto_and_signals", fake_recompute)
    monkeypatch.setitem(sys.modules, "research_engine.ingest.index_universe_sync", fake_idx_mod)
    monkeypatch.setitem(sys.modules, "research_engine.ingest.multi_asset_sync", fake_multi_mod)

    out = des.run_daily_equity_and_signal_incremental(
        db_path=db_path,
        lake_root=lake_root,
        dry_run=False,
        export_parquet=False,
        max_workers=5,
    )

    assert out["status"] == "partial"
    assert out["latest_a_share_trade_date"] == "2026-12-30"
    assert out["steps"]["lhb_and_margin"]["status"] == "failed_isolated"
    assert "RuntimeError:eastmoney_rate_limited" in out["steps"]["lhb_and_margin"]["error"]
    assert out["steps"]["chinabond_yield_curve"]["status"] == "succeeded"
    assert out["steps"]["a_shares_snapshot"]["status"] == "succeeded"
    assert out["steps"]["recompute_signals"]["status"] == "succeeded"
    assert "run_id" in out

    # Verify ordering & domain politeness
    ts_map = {(s, p): (tid, ts) for s, p, tid, ts in events}
    # Same-domain CSI lane serialized
    assert ts_map[("csi_official", "end")][1] <= ts_map[("full_idx", "start")][1]
    assert ts_map[("full_idx", "end")][1] <= ts_map[("ext_csi", "start")][1]
    assert ts_map[("csi_official", "start")][0] == ts_map[("full_idx", "start")][0]
    # Same-domain Sina lane serialized
    assert ts_map[("sw_etf", "end")][1] <= ts_map[("a_shares", "start")][1]
    assert ts_map[("sw_etf", "start")][0] == ts_map[("a_shares", "start")][0]
    # Independent lanes ran across multiple threads
    lane_tids = {
        ts_map[("csi_official", "start")][0],
        ts_map[("chinabond", "start")][0],
        ts_map[("sw_etf", "start")][0],
        ts_map[("multi_asset", "start")][0],
    }
    assert len(lane_tids) >= 3
    # Phase 3 recompute started strictly after all parallel fetch lanes finished
    recomp_start = ts_map[("recompute", "start")][1]
    for step_name in ("ext_csi", "chinabond", "a_shares", "lhb_margin", "multi_asset"):
        assert ts_map[(step_name, "end")][1] <= recomp_start

    # Verify LakeIngestRun persisted sync_runs audit & incremental data_catalog counts
    with ls.connect_research(db_path=db_path, readonly=True) as conn:
        sr = conn.execute("SELECT * FROM sync_runs WHERE run_id = ?", (out["run_id"],)).fetchone()
        assert sr is not None
        assert sr["pipeline_name"] == "daily_equity_sync"
        assert sr["status"] == "partial"
        assert sr["finished_at"] is not None
        # Total rows written: 12+10+20+5+8+8+31+20+100+15 = 229
        assert int(sr["rows_written"]) == 229

        bars_cat = conn.execute(
            "SELECT row_count, max_date FROM data_catalog WHERE table_name = 'bars_daily_raw'"
        ).fetchone()
        # 500000 + (12 + 10 + 20 + 8 + 31 + 20 + 100) = 500201 (proving zero full COUNT scan!)
        assert int(bars_cat["row_count"]) == 500_201
        assert bars_cat["max_date"] == "2026-12-30"


def test_sync_sw31_and_etfs_and_lhb_margin_parallel_domain_fetches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "domain_pair_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")
    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute("""
            INSERT INTO dim_assets
            (symbol, code, name, asset_type, exchange, board_type, as_of_date, source)
            VALUES ('801010.SI', '801010', '农林牧渔', 'sw1', 'SI', 'NA', '2026-12-30', 'test')
            """)

    fake_ak = types.ModuleType("akshare")
    fake_ak.index_hist_sw = lambda **_kw: pd.DataFrame(  # type: ignore[attr-defined]
        [
            {
                "日期": "2026-12-30",
                "开盘": 3000.0,
                "最高": 3050.0,
                "最低": 2990.0,
                "收盘": 3040.0,
                "成交量": 1e6,
                "成交额": 1e9,
            }
        ]
    )
    fake_ak.fund_etf_hist_sina = lambda **_kw: pd.DataFrame(  # type: ignore[attr-defined]
        [
            {
                "date": "2026-12-30",
                "open": 4.0,
                "high": 4.1,
                "low": 3.95,
                "close": 4.08,
                "volume": 5e5,
                "amount": 2e6,
            }
        ]
    )
    fake_ak.stock_lhb_detail_em = lambda **_kw: pd.DataFrame(  # type: ignore[attr-defined]
        [
            {
                "代码": "300308",
                "上榜日": "2026-12-30",
                "上榜原因": "日涨幅偏离值达7%",
                "名称": "中际旭创",
                "收盘价": 210.0,
                "涨跌幅": 9.8,
                "龙虎榜净买额": 1e8,
            }
        ]
    )
    fake_ak.stock_margin_sse = lambda **_kw: pd.DataFrame(  # type: ignore[attr-defined]
        [{"信用交易日期": "20261230", "融资余额": 9.5e11, "融券余量金额": 1e9}]
    )
    fake_ak.stock_margin_szse = lambda **_kw: pd.DataFrame(  # type: ignore[attr-defined]
        [{"融资融券余额": 8.2e11}]
    )

    monkeypatch.setitem(sys.modules, "akshare", fake_ak)
    monkeypatch.setattr(
        des,
        "load_universe_config",
        lambda: {"core_etfs": [{"code": "510300.SH", "symbol": "sh510300"}]},
    )

    res_sw = des.sync_sw31_and_etfs_incremental(db_path=db_path, lake_root=lake_root)
    assert res_sw["status"] == "succeeded"
    assert res_sw["sw1_rows_written"] == 1
    assert res_sw["etf_rows_written"] == 1

    res_lhb = des.sync_lhb_and_margin_incremental(db_path=db_path, lake_root=lake_root)
    assert res_lhb["status"] == "succeeded"
    assert res_lhb["lhb_rows_written"] == 1
    assert res_lhb["margin_rows_written"] == 3


# ---------------------------------------------------------------------------
# Wave 2 Track B: Facade splits, DuckDB cross-section accel & LakeIngestRun
# ---------------------------------------------------------------------------


def test_market_briefs_and_asset_diagnosis_facades_and_reexports() -> None:
    import research_engine.ops.asset_diagnosis as ad
    import research_engine.ops.briefs as briefs_pkg
    import research_engine.ops.diagnosis as diag_pkg
    import research_engine.ops.market_briefs as mb

    repo_root = Path(__file__).resolve().parents[2]
    mb_lines = (
        (repo_root / "research_engine/ops/market_briefs.py")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    ad_lines = (
        (repo_root / "research_engine/ops/asset_diagnosis.py")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert len(mb_lines) < 500
    assert len(ad_lines) < 500

    # Key public & private re-exports intact on market_briefs facade
    for sym in (
        "CROSS_ASSET_SPECS",
        "OVERNIGHT_INDEX_ORDER",
        "MIDDAY_INDEX_ORDER",
        "is_a_share_trading_day",
        "evaluate_data_freshness",
        "compose_action_discipline",
        "synthesize_cio_verdict",
        "select_strategy_candidates",
        "synthesize_market_narrative",
        "collect_shared_brief_context",
        "fetch_stock_quotes_via_datahub",
        "fetch_overnight_markets_via_datahub",
        "fetch_overnight_news",
        "fetch_today_calendar_summary",
        "fetch_midday_pulse_via_datahub",
        "generate_daily_post_close_brief",
        "generate_pre_market_brief",
        "generate_midday_brief",
        "generate_live_portfolio_brief",
        "_query_cross_asset_perf",
        "_query_sector_and_etf_momentum",
        "compute_bars_cross_section",
        "is_duckdb_available",
    ):
        assert sym in mb.__all__
        assert hasattr(mb, sym)
        assert hasattr(briefs_pkg, sym)

    # Key public & private re-exports intact on asset_diagnosis facade
    for sym in (
        "SEMANTIC_THEMES",
        "NativeAssetSpec",
        "NATIVE_INDEX_AND_BENCHMARK_SPECS",
        "NATIVE_SPEC_BY_ID",
        "SW1_SPEC_BY_CODE",
        "SW1_SPEC_BY_NAME",
        "DEFAULT_WATCHLIST_QUICK_ADD",
        "classify_asset_query",
        "diagnose_native_index",
        "diagnose_sw1_sector",
        "evaluate_mixed_watchlist",
        "_resolve_index_composite_rating",
        "_compute_price_ladder_and_rr",
        "_compute_stock_7dim_quick",
        "compute_bars_cross_section",
        "is_duckdb_available",
    ):
        assert sym in ad.__all__
        assert hasattr(ad, sym)
        assert hasattr(diag_pkg, sym)


def test_duckdb_cross_section_helper_sqlite_fallback_and_briefs_integration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from research_engine.ops.briefs import duckdb_accel
    from research_engine.ops.market_briefs import (
        _query_cross_asset_perf,
        _query_sector_and_etf_momentum,
        compute_bars_cross_section,
    )

    lake_root = tmp_path / "xsec_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    rows: list[tuple[Any, ...]] = []
    specs = [
        ("000001.SH", "benchmark", 3000.0, 1.002),
        ("399006.SZ", "benchmark", 2000.0, 0.998),
        ("801080.SI", "sw1", 4000.0, 1.004),
        ("801120.SI", "sw1", 5000.0, 0.997),
    ]
    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.executemany(
            "INSERT INTO dim_assets (symbol, code, name, asset_type, exchange, board_type, as_of_date, source) "
            "VALUES (?, ?, ?, ?, ?, 'NA', '2026-12-30', 'test')",
            [
                ("801080.SI", "801080", "电子", "sw1", "SI"),
                ("801120.SI", "801120", "食品饮料", "sw1", "SI"),
            ],
        )
        for sym, atype, base, drift in specs:
            px = base
            for i in range(65):
                dt = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
                prev = px
                px = round(px * drift, 4)
                rows.append(
                    (
                        sym,
                        dt,
                        atype,
                        px,
                        px * 1.01,
                        px * 0.99,
                        px,
                        prev,
                        1.0e6 + i * 100.0,
                        1.0e9 + i * 1.0e6,
                        None,
                        round((drift - 1.0) * 100.0, 4),
                        None,
                        None,
                        None,
                        0,
                        dt,
                        "vendor_native",
                        "test",
                        None,
                    )
                )
        conn.executemany(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )

    # Simulate DuckDB absent -> automatic pure-SQLite fallback
    monkeypatch.setattr(duckdb_accel, "_import_duckdb", lambda: None)
    assert duckdb_accel.is_duckdb_available() is False

    with ls.connect_research(db_path=db_path, readonly=True) as conn:
        xsec = compute_bars_cross_section(
            conn,
            symbols=["000001.SH", "399006.SZ", "801080.SI", "801120.SI"],
            lookback_days=90,
            use_duckdb=True,
        )
        assert set(xsec.keys()) == {"000001.SH", "399006.SZ", "801080.SI", "801120.SI"}
        for rec in xsec.values():
            assert rec["engine"] == "sqlite_fallback"
            assert rec["bar_count"] == 65
            assert rec["ma20"] is not None
            assert rec["ma60"] is not None
            assert rec["ret_20d_pct"] is not None
            assert rec["ret_60d_pct"] is not None
            assert rec["vol_20d_pct"] is not None
            assert rec["ret_20d_rank_pct"] is not None

        # Highest drift (801080.SI) ranks 100.0, lowest drift (801120.SI) ranks 0.0
        assert xsec["801080.SI"]["ret_20d_rank_pct"] == pytest.approx(100.0, abs=1e-6)
        assert xsec["801120.SI"]["ret_20d_rank_pct"] == pytest.approx(0.0, abs=1e-6)

        # Verify market_briefs queries consume cross-section cleanly
        cross_perf = _query_cross_asset_perf(conn)
        by_sym = {item["symbol"]: item for item in cross_perf}
        assert "000001.SH" in by_sym and "399006.SZ" in by_sym
        assert by_sym["000001.SH"]["pct_chg"] == pytest.approx(0.2, abs=0.05)

        mom = _query_sector_and_etf_momentum(conn)
        assert mom["sw1_top5_20d"][0]["symbol"] == "801080.SI"
        assert mom["sw1_top5_20d"][0]["name"] == "电子"
        assert mom["sw1_bottom5_20d"][0]["symbol"] == "801120.SI"


def test_duckdb_cross_section_real_duckdb_parity_when_installed(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    from research_engine.ops.briefs.duckdb_accel import compute_bars_cross_section

    lake_root = tmp_path / "xsec_duck_parity"
    db_path = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    rows: list[tuple[Any, ...]] = []
    for sym, base, drift in [("000001.SH", 3100.0, 1.003), ("399006.SZ", 2100.0, 0.998)]:
        px = base
        for i in range(30):
            dt = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
            px = round(px * drift, 4)
            rows.append(
                (
                    sym,
                    dt,
                    "benchmark",
                    px,
                    px * 1.01,
                    px * 0.99,
                    px,
                    px / drift,
                    1e6,
                    1e9 + i * 1e6,
                    None,
                    (drift - 1.0) * 100.0,
                    None,
                    None,
                    None,
                    0,
                    dt,
                    "vendor_native",
                    "test",
                    None,
                )
            )
    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.executemany(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )

    # Also write a sibling Parquet mirror to verify duckdb_parquet tier
    pq_dir = db_path.parent / "bronze"
    pq_dir.mkdir(parents=True, exist_ok=True)
    pq_path = pq_dir / "bars_daily_raw.parquet"
    dcon = duckdb.connect(":memory:")
    dcon.execute(
        "CREATE TABLE t (symbol VARCHAR, trade_date VARCHAR, asset_type VARCHAR, close DOUBLE, amount DOUBLE, pct_chg DOUBLE)"
    )
    dcon.executemany(
        "INSERT INTO t VALUES (?,?,?,?,?,?)",
        [(r[0], r[1], r[2], r[6], r[9], r[11]) for r in rows],
    )
    dcon.execute(f"COPY t TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    dcon.close()

    with ls.connect_research(db_path=db_path, readonly=True) as conn:
        res_pq = compute_bars_cross_section(conn, db_path=db_path, use_duckdb=True)
        res_sq = compute_bars_cross_section(conn, db_path=db_path, use_duckdb=False)
        for sym in ("000001.SH", "399006.SZ"):
            assert res_pq[sym]["engine"] == "duckdb_parquet"
            assert res_sq[sym]["engine"] == "sqlite_fallback"
            for field in (
                "close",
                "ret_1d_pct",
                "ret_5d_pct",
                "ret_20d_pct",
                "ma20",
                "dist_ma20_pct",
                "avg_amount_20d",
                "vol_20d_pct",
                "ret_20d_rank_pct",
            ):
                assert res_pq[sym][field] == pytest.approx(res_sq[sym][field], abs=1e-3)


def test_index_universe_sync_records_lake_ingest_run_and_incremental_catalog(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from research_engine.ingest import index_universe_sync as ius

    lake_root = tmp_path / "idx_ingest_run_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    # Seed non-zero data_catalog counts to prove incremental delta updates (no full COUNT scan)
    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute(
            "UPDATE data_catalog SET row_count = 1000, max_date = '2026-12-28' WHERE table_name = 'bars_daily_raw'"
        )
        conn.execute(
            "UPDATE data_catalog SET row_count = 200, max_date = '2026-12-28' WHERE table_name = 'dim_assets'"
        )
        conn.execute(
            "UPDATE data_catalog SET row_count = 50, max_date = '2026-12-28' WHERE table_name = 'macro_series_pit'"
        )

    monkeypatch.setattr(
        ius,
        "_fetch_csindex_catalog",
        lambda _s: [
            {
                "indexCode": "000300",
                "indexName": "沪深300",
                "latestClose": 4000.5,
                "monthlyReturn": 1.25,
                "publishDate": "2005-04-08",
            },
            {
                "indexCode": "000905",
                "indexName": "中证500",
                "latestClose": 5800.2,
                "monthlyReturn": 0.85,
                "publishDate": "2007-01-15",
            },
        ],
    )
    monkeypatch.setattr(ius, "_fetch_cni_catalog", lambda _s: [])
    monkeypatch.setattr(ius, "_fetch_huazheng_catalog", lambda _s: [])
    monkeypatch.setattr(ius, "_fetch_hsi_schi_catalog", lambda _s: [])

    res = ius.sync_full_index_universe_daily_snapshot(
        db_path=db_path,
        lake_root=lake_root,
        trade_date_override="2026-12-30",
    )
    assert res["status"] == "ok"
    assert res["dim_written"] == 2
    assert res["bars_written"] == 2
    assert res["run_id"].startswith("index_universe_daily_snapshot:")

    # Also test ChinaBond yield curve sync with LakeIngestRun
    fake_ak = types.ModuleType("akshare")
    fake_ak.bond_china_yield = lambda **_kw: pd.DataFrame(  # type: ignore[attr-defined]
        [{"曲线名称": "中债国债收益率曲线", "日期": "2026-12-30", "1年": 1.45, "10年": 2.15}]
    )
    monkeypatch.setitem(sys.modules, "akshare", fake_ak)
    cb_res = ius.sync_chinabond_yield_curve_incremental(
        db_path=db_path,
        lake_root=lake_root,
        start_date="2026-12-29",
        end_date="2026-12-30",
    )
    assert cb_res["status"] == "ok"
    assert cb_res["rows_written"] == 2
    assert cb_res["run_id"].startswith("chinabond_yield_curve:")

    with ls.connect_research(db_path=db_path, readonly=True) as conn:
        sr1 = conn.execute(
            "SELECT pipeline_name, status, rows_written, finished_at FROM sync_runs WHERE run_id = ?",
            (res["run_id"],),
        ).fetchone()
        assert sr1 is not None
        assert sr1["pipeline_name"] == "index_universe_daily_snapshot"
        assert sr1["status"] == "succeeded"
        assert int(sr1["rows_written"]) == 4
        assert sr1["finished_at"] is not None

        sr2 = conn.execute(
            "SELECT pipeline_name, status, rows_written FROM sync_runs WHERE run_id = ?",
            (cb_res["run_id"],),
        ).fetchone()
        assert sr2 is not None
        assert sr2["pipeline_name"] == "chinabond_yield_curve"
        assert sr2["status"] == "succeeded"
        assert int(sr2["rows_written"]) == 2

        bars_cat = conn.execute(
            "SELECT row_count, max_date FROM data_catalog WHERE table_name = 'bars_daily_raw'"
        ).fetchone()
        assert int(bars_cat["row_count"]) == 1002
        assert bars_cat["max_date"] == "2026-12-30"

        macro_cat = conn.execute(
            "SELECT row_count, max_date FROM data_catalog WHERE table_name = 'macro_series_pit'"
        ).fetchone()
        assert int(macro_cat["row_count"]) == 52
        assert macro_cat["max_date"] == "2026-12-30"


def test_multi_asset_sync_records_lake_ingest_run_without_double_counting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from research_engine.ingest import multi_asset_sync as mas

    lake_root = tmp_path / "multi_ingest_run_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute(
            "UPDATE data_catalog SET row_count = 300, max_date = '2026-12-28' WHERE table_name = 'bars_daily_raw'"
        )
        conn.execute(
            "UPDATE data_catalog SET row_count = 100, max_date = '2026-12-28' WHERE table_name = 'bond_daily_raw'"
        )

    def _fake_kline(sina_code: str) -> list[dict[str, Any]]:
        if sina_code == "XAU":
            return [
                {
                    "date": "2026-12-30",
                    "open": 2610.0,
                    "high": 2640.0,
                    "low": 2605.0,
                    "close": 2635.0,
                    "volume": 50000.0,
                }
            ]
        return []

    gc_res = mas.sync_global_commodities_incremental(
        db_path=db_path,
        lake_root=lake_root,
        lookback_days=5,
        fetcher=_fake_kline,
    )
    assert gc_res["status"] == "succeeded"
    assert gc_res["bars_written"] == 1
    assert gc_res["run_id"].startswith("global_commodities_daily:")

    cb_res = mas.sync_convertible_bonds_incremental(
        db_path=db_path,
        lake_root=lake_root,
        trade_date="2026-12-30",
        cb_spot_fetcher=lambda: pd.DataFrame(
            [
                {
                    "symbol": "sh113050",
                    "code": "113050",
                    "name": "南银转债",
                    "trade": "121.50",
                    "open": "120.80",
                    "high": "122.10",
                    "low": "120.50",
                    "settlement": "120.90",
                    "volume": "80000",
                    "amount": "9720000",
                }
            ]
        ),
    )
    assert cb_res["status"] == "succeeded"
    assert cb_res["cb_bars_written"] == 1
    assert cb_res["run_id"].startswith("convertible_bonds_daily:")

    # Run parent orchestrator over the same two leaf stages (mocked fetchers) -> verify no catalog double count
    monkeypatch.setattr(mas, "_default_sina_global_kline", _fake_kline)
    monkeypatch.setattr(
        mas,
        "_fetch_sina_cb_rows_paginated",
        lambda: [
            {
                "symbol": "sh113050",
                "code": "113050",
                "name": "南银转债",
                "trade": "122.00",
                "open": "121.50",
                "high": "122.50",
                "low": "121.10",
                "settlement": "121.50",
                "volume": "90000",
                "amount": "10980000",
            }
        ],
    )
    orch_res = mas.run_post_close_multi_asset_incremental(
        db_path=db_path,
        lake_root=lake_root,
        trade_date="2026-12-30",
        include_a_share_gap_backfill=False,
        include_futures_and_spot=False,
        include_global_commodities=True,
        include_all_etfs=False,
        include_convertible_bonds=True,
    )
    assert orch_res["status"] == "succeeded"
    assert orch_res["run_id"].startswith("post_close_multi_asset:")

    with ls.connect_research(db_path=db_path, readonly=True) as conn:
        runs = {
            str(r["pipeline_name"]): dict(r)
            for r in conn.execute(
                "SELECT pipeline_name, status, rows_written FROM sync_runs"
            ).fetchall()
        }
        assert runs["global_commodities_daily"]["status"] == "succeeded"
        assert runs["convertible_bonds_daily"]["status"] == "succeeded"
        assert runs["post_close_multi_asset"]["status"] == "succeeded"

        # 300 baseline + 1 (direct gc_res) + 1 (orch gc) = 302 (parent orchestrator did NOT double-count!)
        bars_cat = conn.execute(
            "SELECT row_count, max_date FROM data_catalog WHERE table_name = 'bars_daily_raw'"
        ).fetchone()
        assert int(bars_cat["row_count"]) == 302
        assert bars_cat["max_date"] == "2026-12-30"

        # 100 baseline + 1 (direct cb_res) + 1 (orch cb) = 102
        bond_cat = conn.execute(
            "SELECT row_count, max_date FROM data_catalog WHERE table_name = 'bond_daily_raw'"
        ).fetchone()
        assert int(bond_cat["row_count"]) == 102
        assert bond_cat["max_date"] == "2026-12-30"


# ---------------------------------------------------------------------------
# Wave 3 Track C: Incremental `sync_runs`-Aware Parquet Export & DuckDB Parity
# ---------------------------------------------------------------------------


def test_wave3_incremental_dirty_parquet_export_and_hive_years_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "inc_offline_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    kdb_path = lake_root / "knowledge" / "knowledge.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=kdb_path)

    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute(
            "INSERT INTO dim_assets (symbol, code, name, asset_type, exchange, board_type, as_of_date, source) "
            "VALUES ('600519.SH', '600519', '贵州茅台', 'stock', 'SH', 'MAIN', '2026-12-29', 'test')"
        )
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, available_at, pit_basis, source)
            VALUES (?, ?, 'stock', 100.0, 102.0, 99.0, 101.0, ?, 'vendor_native', 'test')
            """,
            [
                ("600519.SH", "2024-12-31", "2024-12-31"),
                ("600519.SH", "2025-12-31", "2025-12-31"),
                ("600519.SH", "2026-12-29", "2026-12-29"),
            ],
        )
        ls.refresh_data_catalog_stats(conn, tables=["bars_daily_raw", "dim_assets"])

    exported_copy_calls: list[str] = []

    class _IncFakeDuckDB(_FakeDuckDBConn):
        def execute(self, sql: str) -> _FakeResult:
            upper = sql.strip().upper()
            if upper.startswith("COPY ("):
                exported_copy_calls.append(sql)
                to_idx = sql.index(") TO '") + len(") TO '")
                end_idx = sql.index("'", to_idx)
                target = Path(sql[to_idx:end_idx])
                if "PARTITION_BY (YEAR)" in upper:
                    for yr in ("2024", "2025", "2026"):
                        p = target / f"year={yr}" / "data_0.parquet"
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(f"PAR1-{yr}".encode())
                    return _FakeResult([(3,)])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"PAR1-part")
                return _FakeResult([(1,)])
            return super().execute(sql)

    def _fake_connect(path_str: str) -> _IncFakeDuckDB:
        return _IncFakeDuckDB(
            sqlite_installed=True,
            sqlite_loaded=True,
            row_counts={"bars_daily_raw": 3, "dim_assets": 1},
            staging_path=Path(path_str),
        )

    fake_duckdb_mod = types.ModuleType("duckdb")
    fake_duckdb_mod.connect = _fake_connect  # type: ignore[attr-defined]
    fake_duckdb_mod.Error = RuntimeError  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "duckdb", fake_duckdb_mod)

    # 1. First incremental run exports everything & persists manifest
    res1 = edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        tables=["bars_daily_raw", "dim_assets"],
        hive_partition_bars=True,
        incremental_dirty=True,
    )
    assert res1["bars_daily_raw"]["skipped_incremental"] is False
    assert res1["dim_assets"]["skipped_incremental"] is False
    assert set(res1["bars_daily_raw"]["years_exported"]) == {"2024", "2025", "2026"}
    manifest_path = lake_root / "lake" / edp.MANIFEST_FILENAME
    assert manifest_path.is_file()

    # 2. Second incremental run with zero mutations skips BOTH tables!
    exported_copy_calls.clear()
    res2 = edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        tables=["bars_daily_raw", "dim_assets"],
        hive_partition_bars=True,
        incremental_dirty=True,
    )
    assert res2["bars_daily_raw"]["skipped_incremental"] is True
    assert res2["bars_daily_raw"]["engine"] == "cached_clean"
    assert res2["dim_assets"]["skipped_incremental"] is True
    assert res2["dim_assets"]["engine"] == "cached_clean"
    assert exported_copy_calls == []

    # 3. Mutate ONLY 2026 bars + record sync_run + bump data_catalog -> re-exports ONLY year=2026!
    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute("""
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, available_at, pit_basis, source)
            VALUES ('600519.SH', '2026-12-30', 'stock', 101.0, 103.0, 100.0, 102.5, '2026-12-30', 'vendor_native', 'test')
            """)
        ls.refresh_data_catalog_stats(conn, tables=["bars_daily_raw"])
        ls.record_sync_run(
            conn,
            run_id="run_w3_inc_1",
            pipeline_name="daily_equity_sync",
            status="succeeded",
            started_at="2099-01-01T00:00:00+00:00",
            finished_at="2099-01-01T00:01:00+00:00",
            rows_written=1,
            detail={"tables_touched": ["bars_daily_raw"], "trade_date": "2026-12-30"},
        )

    exported_copy_calls.clear()
    res3 = edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        tables=["bars_daily_raw", "dim_assets"],
        hive_partition_bars=True,
        incremental_dirty=True,
    )
    assert res3["dim_assets"]["skipped_incremental"] is True
    assert res3["bars_daily_raw"]["skipped_incremental"] is False
    assert res3["bars_daily_raw"]["years_exported"] == ["2026"]
    assert res3["bars_daily_raw"]["years_cached"] == ["2024", "2025"]
    assert len(exported_copy_calls) == 1
    assert "2026-01-01" in exported_copy_calls[0]

    # 4. CLI `--full` forces full re-export even when clean
    exported_copy_calls.clear()
    rc = edp.main(
        [
            "--db-path",
            str(db_path),
            "--knowledge-path",
            str(kdb_path),
            "--lake-root",
            str(lake_root),
            "--tables",
            "bars_daily_raw,dim_assets",
            "--hive-bars",
            "--full",
        ]
    )
    assert rc == 0
    assert len(exported_copy_calls) >= 2


def test_wave3_real_duckdb_incremental_export_and_local_store_accel_parity(
    tmp_path: Path,
) -> None:
    """Real DuckDB 2.0.1 + PyArrow parity test (runs live in WorkDisk zero-pydantic Python)."""
    import importlib.util
    import os

    duckdb = pytest.importorskip("duckdb")
    pytest.importorskip("pyarrow")

    # Load L1 `duckdb_accel.py` directly so zero-pydantic WorkDisk Python can verify parity
    accel_path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "research_web"
        / "local_store"
        / "lake_reader"
        / "duckdb_accel.py"
    )
    accel_spec = importlib.util.spec_from_file_location("_w3_local_duckdb_accel", accel_path)
    assert accel_spec is not None and accel_spec.loader is not None
    accel_mod = importlib.util.module_from_spec(accel_spec)
    accel_spec.loader.exec_module(accel_mod)
    compute_bars_date_bounds_by_type_accelerated = (
        accel_mod.compute_bars_date_bounds_by_type_accelerated
    )
    compute_valuation_percentile_cross_section = (
        accel_mod.compute_valuation_percentile_cross_section
    )
    fetch_bars_batch_accelerated = accel_mod.fetch_bars_batch_accelerated

    lake_root = tmp_path / "real_w3_inc_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    kdb_path = lake_root / "knowledge" / "knowledge.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=kdb_path)

    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.executemany(
            "INSERT INTO dim_assets (symbol, code, name, asset_type, exchange, board_type, as_of_date, source) "
            "VALUES (?, ?, ?, ?, 'SH', 'MAIN', '2026-12-29', 'test')",
            [
                ("600519.SH", "600519", "贵州茅台", "stock"),
                ("601318.SH", "601318", "中国平安", "stock"),
                ("000300.SH", "000300", "沪深300", "benchmark"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, volume, amount,
             pe_ttm, pb_mrq, ps_ttm, available_at, pit_basis, source)
            VALUES (?, ?, ?, 100.0, 102.0, 99.0, ?, 1000.0, 100000.0, ?, ?, ?, ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2024-12-31", "stock", 1500.0, 22.0, 7.0, 10.0, "2024-12-31"),
                ("600519.SH", "2025-12-31", "stock", 1550.0, 24.0, 7.5, 10.5, "2025-12-31"),
                ("600519.SH", "2026-12-29", "stock", 1600.0, 28.0, 8.0, 11.0, "2026-12-29"),
                ("601318.SH", "2025-12-31", "stock", 50.0, 10.0, 1.1, 0.9, "2025-12-31"),
                ("601318.SH", "2026-12-29", "stock", 52.0, 8.0, 1.0, 0.8, "2026-12-29"),
                ("000300.SH", "2026-12-29", "benchmark", 4000.0, None, None, None, "2026-12-29"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2024-12-31", 0.9, 1.0, "2024-12-31"),
                ("600519.SH", "2025-12-31", 1.0, 1.1111111111, "2025-12-31"),
            ],
        )
        ls.refresh_data_catalog_stats(
            conn, tables=["bars_daily_raw", "dim_assets", "adjustment_factors"]
        )

    # 1. Full initial Hive export
    r1 = edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        hive_partition_bars=True,
        incremental_dirty=True,
    )
    assert set(r1["bars_daily_raw"]["years_exported"]) == {"2024", "2025", "2026"}
    hive_root = lake_root / "lake" / "bronze" / "bars_daily_raw_hive"
    yr2024_mtime_before = os.stat(hive_root / "year=2024" / "data_0.parquet").st_mtime_ns
    yr2025_mtime_before = os.stat(hive_root / "year=2025" / "data_0.parquet").st_mtime_ns
    dim_mtime_before = os.stat(lake_root / "lake" / "bronze" / "dim_assets.parquet").st_mtime_ns

    # 2. Add ONE 2026 bar + bump catalog -> incremental export ONLY rewrites year=2026!
    time.sleep(0.02)
    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute("""
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, volume, amount,
             pe_ttm, pb_mrq, ps_ttm, available_at, pit_basis, source)
            VALUES ('600519.SH', '2026-12-30', 'stock', 1605.0, 1620.0, 1600.0, 1615.0,
                    1200.0, 190000.0, 29.0, 8.2, 11.2, '2026-12-30', 'vendor_native', 'baostock')
            """)
        ls.refresh_data_catalog_stats(conn, tables=["bars_daily_raw"])

    r2 = edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        hive_partition_bars=True,
        incremental_dirty=True,
    )
    assert r2["bars_daily_raw"]["years_exported"] == ["2026"]
    assert r2["bars_daily_raw"]["years_cached"] == ["2024", "2025"]
    assert r2["dim_assets"]["skipped_incremental"] is True
    assert os.stat(hive_root / "year=2024" / "data_0.parquet").st_mtime_ns == yr2024_mtime_before
    assert os.stat(hive_root / "year=2025" / "data_0.parquet").st_mtime_ns == yr2025_mtime_before
    assert (
        os.stat(lake_root / "lake" / "bronze" / "dim_assets.parquet").st_mtime_ns
        == dim_mtime_before
    )

    # Verify DuckDB views reflect the updated 2026 row + intact 2024/2025 partitions
    con_ro = duckdb.connect(str(lake_root / "lake" / "research.duckdb"), read_only=True)
    try:
        cnt = int(con_ro.execute("SELECT COUNT(*) FROM bars_daily_raw").fetchone()[0])
        assert cnt == 7
        latest_c = float(
            con_ro.execute(
                "SELECT close FROM bars_daily_raw WHERE symbol='600519.SH' ORDER BY trade_date DESC LIMIT 1"
            ).fetchone()[0]
        )
        assert latest_c == pytest.approx(1615.0)
    finally:
        con_ro.close()

    # 3. Verify local_store/lake_reader DuckDB accelerator parity vs SQLite fallback
    #    even when a 0-byte WAL file exists with a newer mtime!
    wal_path = Path(f"{db_path}-wal")
    wal_path.write_bytes(b"")
    future_ns = os.stat(db_path).st_mtime_ns + 10_000_000_000
    os.utime(wal_path, ns=(future_ns, future_ns))

    with ls.connect_research(db_path=db_path, readonly=True) as sconn:
        bars_dk, fac_dk, eng_b = fetch_bars_batch_accelerated(
            db_path,
            sconn,
            candidates=["600519.SH", "601318.SH"],
            start_date="2024-01-01",
            end_date="2026-12-31",
            as_of_day=None,
            asset_types=(),
            adjust="qfq",
            use_duckdb=True,
        )
        bars_sq, fac_sq, eng_sq = fetch_bars_batch_accelerated(
            db_path,
            sconn,
            candidates=["600519.SH", "601318.SH"],
            start_date="2024-01-01",
            end_date="2026-12-31",
            as_of_day=None,
            asset_types=(),
            adjust="qfq",
            use_duckdb=False,
        )
        assert eng_b == "duckdb_parquet"
        assert eng_sq == "sqlite_fallback"
        assert [r["trade_date"] for r in bars_dk["600519.SH"]] == [
            r["trade_date"] for r in bars_sq["600519.SH"]
        ]
        assert fac_dk == fac_sq

        bounds_dk, eng_bnd = compute_bars_date_bounds_by_type_accelerated(
            db_path, sconn, ["stock", "benchmark"], use_duckdb=True
        )
        bounds_sq, eng_bnd_sq = compute_bars_date_bounds_by_type_accelerated(
            db_path, sconn, ["stock", "benchmark"], use_duckdb=False
        )
        assert eng_bnd == "duckdb_parquet"
        assert eng_bnd_sq == "sqlite_fallback"
        assert bounds_dk == bounds_sq

        val_dk = compute_valuation_percentile_cross_section(
            db_path, sconn, symbols=["600519.SH", "601318.SH"], use_duckdb=True
        )
        val_sq = compute_valuation_percentile_cross_section(
            db_path, sconn, symbols=["600519.SH", "601318.SH"], use_duckdb=False
        )
        for sym in ("600519.SH", "601318.SH"):
            assert val_dk[sym]["engine"] == "duckdb_parquet"
            assert val_sq[sym]["engine"] == "sqlite_fallback"
            for fld in (
                "close",
                "pe_ttm",
                "pb_mrq",
                "ps_ttm",
                "pe_ttm_hist_pct",
                "pb_mrq_hist_pct",
                "ps_ttm_hist_pct",
                "pe_ttm_xsec_pct",
                "pb_mrq_xsec_pct",
                "ps_ttm_xsec_pct",
            ):
                assert val_dk[sym][fld] == pytest.approx(val_sq[sym][fld], abs=1e-2)


# ---------------------------------------------------------------------------
# Wave 5 Track D: Multi-Table EXPLAIN Zero-SCAN, DuckDB F9/Screening Parity & Hot Backup
# ---------------------------------------------------------------------------


def test_wave5_all_six_core_lake_tables_explain_query_plan_zero_scan(tmp_path: Path) -> None:
    """Offline EXPLAIN QUERY PLAN regression on real Option-A schema: SEARCH ... USING across 6 core tables."""
    db_path = tmp_path / "lake" / "research.sqlite3"
    kdb_path = tmp_path / "knowledge" / "knowledge.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=kdb_path)

    with ls.connect_research(db_path=db_path, readonly=False) as conn:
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
                """
                INSERT INTO dim_assets
                (symbol, code, name, asset_type, exchange, board_type, tag, as_of_date, source)
                VALUES (?, ?, ?, ?, ?, 'MAIN', ?, ?, 'test')
                """,
                (sym, f"600{i:03d}", f"Asset{i}", atype, exch, tag, d),
            )
            conn.execute(
                """
                INSERT INTO bars_daily_raw
                (symbol, trade_date, asset_type, open, high, low, close, available_at, pit_basis, source)
                VALUES (?, ?, ?, 10.0, 11.0, 9.5, 10.5, ?, 'vendor_native', 'test')
                """,
                (sym, d, atype, d),
            )
            conn.execute(
                """
                INSERT INTO financial_records_pit
                (symbol, business_date, available_at, pit_basis, report_type, metric_key, roe_avg, source)
                VALUES (?, '2025-12-31', '2026-03-20', 'official_release', 'profit', 'summary', 0.18, 'test')
                """,
                (sym,),
            )
            conn.execute(
                """
                INSERT INTO fund_records_pit
                (symbol, business_date, available_at, pit_basis, record_type, item_key, unit_nav, source)
                VALUES (?, ?, ?, 'official_release', 'nav', 'default', 1.25, 'test')
                """,
                (f"510{i:03d}.SH", d, d),
            )
            conn.execute(
                """
                INSERT INTO fund_records_pit
                (symbol, business_date, available_at, pit_basis, record_type, item_key, unit_nav, source)
                VALUES (?, ?, ?, 'official_release', 'holdings', '600519.SH', 0.08, 'test')
                """,
                (f"510{i:03d}.SH", d, d),
            )
            conn.execute(
                """
                INSERT INTO holders_events_pit
                (symbol, business_date, available_at, pit_basis, record_type, holder_name, holder_count, source)
                VALUES (?, '2025-12-31', '2026-03-20', 'official_release', 'holder_count', '__ALL__', 50000, 'test')
                """,
                (sym,),
            )
            conn.execute(
                """
                INSERT INTO industry_membership_pit
                (index_code, symbol, effective_from, business_date, available_at, pit_basis, weight, source)
                VALUES (?, ?, '2025-01-01', ?, ?, 'official_release', 0.04, 'test')
                """,
                (idx_code, sym, d, d),
            )
        conn.execute("ANALYZE")

    with ls.connect_research(db_path=db_path, readonly=True) as conn:
        checks = [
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
        for table_name, sql, params in checks:
            plan = "\n".join(
                str(r[-1]) for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
            )
            assert f"SEARCH {table_name} USING" in plan, f"{table_name}: {plan}"
            assert f"SCAN {table_name}" not in plan, f"{table_name}: {plan}"


def test_wave5_real_duckdb_financials_pit_and_screening_exact_parity(tmp_path: Path) -> None:
    """Real DuckDB 2.0.1 + PyArrow exact numeric parity test for F9 financials_pit & screening (zero-pydantic safe)."""
    import importlib.util
    import os

    pytest.importorskip("duckdb")
    pytest.importorskip("pyarrow")

    accel_path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "research_web"
        / "local_store"
        / "lake_reader"
        / "duckdb_accel.py"
    )
    accel_spec = importlib.util.spec_from_file_location("_w5_local_duckdb_accel", accel_path)
    assert accel_spec is not None and accel_spec.loader is not None
    accel_mod = importlib.util.module_from_spec(accel_spec)
    accel_spec.loader.exec_module(accel_mod)

    lake_root = tmp_path / "real_w5_fin_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    kdb_path = lake_root / "knowledge" / "knowledge.sqlite3"
    ls.ensure_databases(db_path=db_path, knowledge_path=kdb_path)

    with ls.connect_research(db_path=db_path, readonly=False) as conn:
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, pe_ttm, pb_mrq, ps_ttm,
             pct_chg, turnover_rate_pct, available_at, pit_basis, source)
            VALUES (?, ?, 'stock', 100.0, 102.0, 99.0, ?, ?, ?, ?, 1.2, 0.45, ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2026-03-20", 1500.0, 22.5, 7.1, 10.1, "2026-03-20"),
                ("600519.SH", "2026-04-30", 1610.0, 25.0, 7.6, 10.6, "2026-04-30"),
                ("601318.SH", "2026-04-30", 52.0, 8.8, 0.95, 0.78, "2026-04-30"),
                ("300750.SZ", "2026-04-30", 230.0, 17.5, 4.1, 2.4, "2026-04-30"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO financial_records_pit
            (symbol, business_date, available_at, pit_basis, report_type, metric_key,
             roe_avg, net_profit, np_margin, gp_margin, eps_ttm, yoy_ni, yoy_equity,
             cash_div_ps, source)
            VALUES (?, ?, ?, 'official_release', 'profit', 'summary', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "600519.SH",
                    "2025-12-31",
                    "2026-03-15",
                    0.30,
                    80000.0,
                    0.50,
                    0.91,
                    63.0,
                    0.14,
                    0.11,
                    30.0,
                    "baostock",
                ),
                (
                    "600519.SH",
                    "2025-12-31",
                    "2026-03-25",
                    0.315,
                    82000.0,
                    0.51,
                    0.92,
                    65.25,
                    0.155,
                    0.12,
                    31.0,
                    "eastmoney_pit_cpd",
                ),
                (
                    "600519.SH",
                    "2026-03-31",
                    "2026-04-28",
                    0.325,
                    24500.0,
                    0.52,
                    0.925,
                    67.1,
                    0.165,
                    0.13,
                    None,
                    "eastmoney_pit_cpd",
                ),
                (
                    "601318.SH",
                    "2025-12-31",
                    "2026-03-18",
                    0.145,
                    120000.0,
                    0.12,
                    0.25,
                    6.8,
                    0.08,
                    0.06,
                    2.5,
                    "baostock",
                ),
                (
                    "300750.SZ",
                    "2025-12-31",
                    "2026-03-16",
                    0.245,
                    50000.0,
                    0.14,
                    0.26,
                    11.2,
                    0.25,
                    0.20,
                    5.0,
                    "baostock",
                ),
            ],
        )
        ls.refresh_data_catalog_stats(conn, tables=["bars_daily_raw", "financial_records_pit"])
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    edp.export_lake_to_parquet_and_duckdb(
        db_path=db_path,
        knowledge_path=kdb_path,
        lake_root=lake_root,
        tables=["bars_daily_raw", "financial_records_pit"],
        hive_partition_bars=True,
        incremental_dirty=True,
    )

    # Plant a 0-byte WAL with future mtime to prove 0-byte WAL safety
    wal_path = Path(f"{db_path}-wal")
    wal_path.write_bytes(b"")
    future_ns = os.stat(db_path).st_mtime_ns + 10_000_000_000
    os.utime(wal_path, ns=(future_ns, future_ns))

    with ls.connect_research(db_path=db_path, readonly=True) as sconn:
        fin_dk, eng_f_dk = accel_mod.query_financials_pit_accelerated(
            db_path,
            sconn,
            symbols=["600519.SH", "601318.SH", "300750.SZ"],
            report_types=["profit"],
            as_of_date="2026-04-30",
            use_duckdb=True,
        )
        fin_sq, eng_f_sq = accel_mod.query_financials_pit_accelerated(
            db_path,
            sconn,
            symbols=["600519.SH", "601318.SH", "300750.SZ"],
            report_types=["profit"],
            as_of_date="2026-04-30",
            use_duckdb=False,
        )
        assert eng_f_dk == "duckdb_parquet"
        assert eng_f_sq == "sqlite_fallback"
        assert list(fin_dk.keys()) == list(fin_sq.keys())
        for sym in fin_sq:
            dk_rows = [{k: v for k, v in r.items() if k != "engine"} for r in fin_dk[sym]]
            sq_rows = [{k: v for k, v in r.items() if k != "engine"} for r in fin_sq[sym]]
            assert dk_rows == sq_rows

        scr_dk, eng_s_dk = accel_mod.screen_pit_symbols_accelerated(
            db_path,
            sconn,
            symbols=["600519.SH", "601318.SH", "300750.SZ"],
            as_of_date="2026-04-30",
            min_roe_avg=0.14,
            max_pe_ttm=26.0,
            use_duckdb=True,
        )
        scr_sq, eng_s_sq = accel_mod.screen_pit_symbols_accelerated(
            db_path,
            sconn,
            symbols=["600519.SH", "601318.SH", "300750.SZ"],
            as_of_date="2026-04-30",
            min_roe_avg=0.14,
            max_pe_ttm=26.0,
            use_duckdb=False,
        )
        assert eng_s_dk == "duckdb_parquet"
        assert eng_s_sq == "sqlite_fallback"
        dk_norm = [{k: v for k, v in r.items() if k != "engine"} for r in scr_dk]
        sq_norm = [{k: v for k, v in r.items() if k != "engine"} for r in scr_sq]
        assert dk_norm == sq_norm
        assert [r["symbol"] for r in dk_norm] == ["600519.SH", "300750.SZ", "601318.SH"]
