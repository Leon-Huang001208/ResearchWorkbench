"""Mirror SQLite WAL warehouse tables into compressed Parquet files and a DuckDB analytical database."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH, LAKE_ROOT
from research_engine.ingest.lake_store import connect_knowledge, connect_research

PARQUET_ROOT = LAKE_ROOT / "lake"
DUCKDB_PATH = LAKE_ROOT / "lake" / "research.duckdb"
KNOWLEDGE_DUCKDB_PATH = LAKE_ROOT / "knowledge" / "knowledge.duckdb"

LAYER_MAP = {
    "stock_universe": "bronze",
    "stock_daily_bars": "bronze",
    "index_daily_bars": "bronze",
    "macro_series_pit": "bronze",
    "financials_pit": "bronze",
    "holder_count_pit": "bronze",
    "dragon_tiger_pit": "bronze",
    "market_regime_daily": "silver",
    "pattern_events_pit": "silver",
    "waves_dual_level": "gold",
    "pattern_probability_cards": "gold",
    "sync_watermarks": "gold",
}


def _stream_sqlite_table_to_parquet(
    sconn,
    table: str,
    pq_path: Path,
    chunksize: int = 250_000,
) -> int:
    """Stream arbitrarily large SQLite tables to ZSTD Parquet in bounded memory."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    writer: pq.ParquetWriter | None = None
    schema: pa.Schema | None = None
    total = 0
    try:
        for chunk in pd.read_sql_query(f"SELECT * FROM {table}", sconn, chunksize=chunksize):
            if chunk.empty:
                continue
            tbl = pa.Table.from_pandas(chunk, preserve_index=False)
            if writer is None:
                schema = tbl.schema
                writer = pq.ParquetWriter(str(pq_path), schema, compression="zstd")
            else:
                # Cast chunk to locked schema (handles all-null columns in later chunks cleanly)
                tbl = tbl.cast(schema, safe=False)
            writer.write_table(tbl)
            total += len(chunk)
        if writer is None:
            empty_df = pd.read_sql_query(f"SELECT * FROM {table} LIMIT 0", sconn)
            empty_df.to_parquet(pq_path, index=False, compression="zstd")
    finally:
        if writer is not None:
            writer.close()
    return total


def export_lake_to_parquet_and_duckdb(
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
) -> dict[str, Any]:
    """Export all tables to ZSTD-compressed Parquet partitions and register zero-copy DuckDB views."""
    exported: dict[str, dict[str, Any]] = {}
    con_duck = duckdb.connect(str(DUCKDB_PATH))
    try:
        with connect_research(db_path=db_path, readonly=True) as sconn:
            for table, layer in LAYER_MAP.items():
                out_dir = PARQUET_ROOT / layer
                out_dir.mkdir(parents=True, exist_ok=True)
                pq_path = out_dir / f"{table}.parquet"
                nrows = _stream_sqlite_table_to_parquet(sconn, table, pq_path)
                con_duck.execute(
                    f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM read_parquet('{pq_path.as_posix()}')"
                )
                exported[table] = {
                    "layer": layer,
                    "rows": int(nrows),
                    "parquet_kb": round(pq_path.stat().st_size / 1024.0, 1),
                }
        # Mirror knowledge table view into research.duckdb too for single-connection queries
        if knowledge_path.exists():
            kpq = LAKE_ROOT / "knowledge" / "wisdom_verification_cards.parquet"
            kpq.parent.mkdir(parents=True, exist_ok=True)
            with connect_knowledge(db_path=knowledge_path, readonly=True) as kconn:
                krows = _stream_sqlite_table_to_parquet(kconn, "wisdom_verification_cards", kpq)
            con_duck.execute(
                f"CREATE OR REPLACE VIEW wisdom_verification_cards AS SELECT * FROM read_parquet('{kpq.as_posix()}')"
            )
            kduck = duckdb.connect(str(KNOWLEDGE_DUCKDB_PATH))
            try:
                kduck.execute(
                    f"CREATE OR REPLACE VIEW wisdom_verification_cards AS SELECT * FROM read_parquet('{kpq.as_posix()}')"
                )
            finally:
                kduck.close()
            exported["wisdom_verification_cards"] = {
                "layer": "knowledge",
                "rows": int(krows),
                "parquet_kb": round(kpq.stat().st_size / 1024.0, 1),
            }
    finally:
        con_duck.close()

    return exported
