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
