"""Zero-pydantic lake data quality scorecard, >50ms slow-query logger, and safe SQLite maintenance.

Design invariants:
- Pure Python standard library only (zero `pydantic`, `fastapi`, or `core.settings` imports) so
  WorkDisk's isolated `.venv` can import and execute this module directly.
- Optional `duckdb` is imported lazily only when inspecting a `.duckdb` file.
- Scorecard inspection opens SQLite strictly read-only (`mode=ro`, `PRAGMA query_only = ON`) and
  uses `sqlite_stat1` / `EXISTS` / bounded tail sampling so inspecting a 20+ GiB WorkDisk lake
  completes in milliseconds without full-table scans.
- Write maintenance helpers (`PRAGMA optimize`, `PRAGMA wal_checkpoint`) refuse WorkDisk paths
  unless `allow_workdisk_write=True` is explicitly provided by the caller.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

log = logging.getLogger(__name__)

DEFAULT_SLOW_QUERY_THRESHOLD_MS = 50.0
DEFAULT_CORE_LAKE_TABLES: tuple[str, ...] = (
    "dim_assets",
    "bars_daily_raw",
    "adjustment_factors",
    "financial_records_pit",
    "trading_calendar",
    "sync_watermarks",
    "sync_runs",
    "dq_quarantine",
)
_DATE_COLUMN_CANDIDATES: tuple[str, ...] = (
    "trade_date",
    "date",
    "business_date",
    "report_date",
    "available_at",
    "updated_at",
    "completed_at",
    "created_at",
    "as_of",
)
_VALID_WAL_MODES = frozenset({"PASSIVE", "FULL", "RESTART", "TRUNCATE"})
_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ISO_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_COMPACT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_WORKDISK_PREFIX = "/Volumes/WorkDisk/"


def _quote_ident(name: str) -> str:
    if not _SAFE_IDENT_RE.fullmatch(name):
        raise ValueError(f"unsafe_sql_identifier:{name!r}")
    return f'"{name}"'


def _is_workdisk_path(path: Path) -> bool:
    normalized = os.path.abspath(str(path))
    return normalized == "/Volumes/WorkDisk" or normalized.startswith(_WORKDISK_PREFIX)


def _sqlite_ro_uri(db_path: Path) -> str:
    return f"file:{quote(str(db_path.resolve()), safe='/')}?mode=ro"


def _parse_iso_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    match = _ISO_DATE_RE.search(text)
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None
    compact = _COMPACT_DATE_RE.fullmatch(text)
    if compact:
        try:
            return date(int(compact.group(1)), int(compact.group(2)), int(compact.group(3)))
        except ValueError:
            return None
    return None


@dataclass(frozen=True)
class SlowQueryRecord:
    """Structured record of one timed local-store query."""

    query_label: str
    elapsed_ms: float
    threshold_ms: float
    is_slow: bool
    status: str
    row_count: int | None
    sql_preview: str | None
    recorded_at: str
    error_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "query_label": self.query_label,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "threshold_ms": self.threshold_ms,
            "is_slow": self.is_slow,
            "status": self.status,
            "row_count": self.row_count,
            "sql_preview": self.sql_preview,
            "recorded_at": self.recorded_at,
            "error_type": self.error_type,
        }


class SlowQueryCollector:
    """Thread-safe ring buffer collecting timed query metrics and slow-query warnings."""

    def __init__(self, *, max_records: int = 256) -> None:
        if max_records <= 0:
            raise ValueError("max_records_must_be_positive")
        self._lock = threading.Lock()
        self._records: deque[SlowQueryRecord] = deque(maxlen=max_records)
        self._total_count = 0
        self._slow_count = 0

    def record(self, item: SlowQueryRecord) -> None:
        with self._lock:
            self._records.append(item)
            self._total_count += 1
            if item.is_slow:
                self._slow_count += 1

    @property
    def total_count(self) -> int:
        with self._lock:
            return self._total_count

    @property
    def slow_count(self) -> int:
        with self._lock:
            return self._slow_count

    def recent(self, *, only_slow: bool = False) -> list[SlowQueryRecord]:
        with self._lock:
            items = list(self._records)
        return [item for item in items if item.is_slow] if only_slow else items

    def p95_ms(self) -> float:
        with self._lock:
            samples = sorted(item.elapsed_ms for item in self._records)
        if not samples:
            return 0.0
        idx = min(len(samples) - 1, max(0, int(len(samples) * 0.95) - 1))
        return round(samples[idx], 3)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            slow_items = [item.to_dict() for item in self._records if item.is_slow]
            samples = sorted(item.elapsed_ms for item in self._records)
            total = self._total_count
            slow_total = self._slow_count
        p95 = (
            round(samples[min(len(samples) - 1, max(0, int(len(samples) * 0.95) - 1))], 3)
            if samples
            else 0.0
        )
        return {
            "total_queries": total,
            "slow_queries": slow_total,
            "p95_ms": p95,
            "recent_slow": slow_items[-20:],
        }


def _sanitize_sql_preview(sql: str | None, max_len: int = 160) -> str | None:
    if not sql:
        return None
    collapsed = " ".join(str(sql).split())
    return collapsed[:max_len] + ("..." if len(collapsed) > max_len else "")


class SlowQueryTimer:
    """Context manager measuring query latency and emitting structured >50ms warnings."""

    def __init__(
        self,
        query_label: str,
        *,
        sql: str | None = None,
        threshold_ms: float = DEFAULT_SLOW_QUERY_THRESHOLD_MS,
        logger: logging.Logger | None = None,
        collector: SlowQueryCollector | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if threshold_ms < 0:
            raise ValueError("threshold_ms_must_be_non_negative")
        self.query_label = str(query_label or "unnamed_query")
        self.sql_preview = _sanitize_sql_preview(sql)
        self.threshold_ms = float(threshold_ms)
        self._logger = logger or log
        self._collector = collector
        self._clock = clock or time.perf_counter
        self._started: float = 0.0
        self.elapsed_ms: float = 0.0
        self.row_count: int | None = None
        self.last_record: SlowQueryRecord | None = None

    def set_row_count(self, count: int) -> None:
        self.row_count = int(count)

    def __enter__(self) -> Self:
        self._started = self._clock()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: TracebackType | None,
    ) -> None:
        self.elapsed_ms = max(0.0, (self._clock() - self._started) * 1000.0)
        is_slow = self.elapsed_ms > self.threshold_ms
        status = "error" if exc_type is not None else "ok"
        error_type = exc_type.__name__ if exc_type is not None else None
        record = SlowQueryRecord(
            query_label=self.query_label,
            elapsed_ms=self.elapsed_ms,
            threshold_ms=self.threshold_ms,
            is_slow=is_slow,
            status=status,
            row_count=self.row_count,
            sql_preview=self.sql_preview,
            recorded_at=datetime.now(UTC).isoformat(),
            error_type=error_type,
        )
        self.last_record = record
        if self._collector is not None:
            self._collector.record(record)
        if is_slow:
            self._logger.warning(
                "local_store_slow_query label=%s elapsed_ms=%.2f threshold_ms=%.1f "
                "status=%s rows=%s sql=%s",
                self.query_label,
                self.elapsed_ms,
                self.threshold_ms,
                status,
                self.row_count,
                self.sql_preview or "-",
                extra={
                    "event": "local_store_slow_query",
                    "query_label": self.query_label,
                    "elapsed_ms": round(self.elapsed_ms, 3),
                    "threshold_ms": self.threshold_ms,
                    "status": status,
                    "row_count": self.row_count,
                    "error_type": error_type,
                },
            )


@dataclass(frozen=True)
class TableQualityMetric:
    """Quality telemetry for one inspected lake table."""

    table: str
    present: bool
    estimated_rows: int
    row_count_source: str
    date_column: str | None = None
    latest_date: str | None = None
    freshness_lag_days: int | None = None
    completeness_ratio: float | None = None
    sample_rows: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "present": self.present,
            "estimated_rows": self.estimated_rows,
            "row_count_source": self.row_count_source,
            "date_column": self.date_column,
            "latest_date": self.latest_date,
            "freshness_lag_days": self.freshness_lag_days,
            "completeness_ratio": (
                round(self.completeness_ratio, 4) if self.completeness_ratio is not None else None
            ),
            "sample_rows": self.sample_rows,
        }


@dataclass(frozen=True)
class LakeQualityScorecard:
    """Composite data quality scorecard across coverage, freshness, and completeness."""

    engine: str
    path: str
    status: str
    overall_score: float
    grade: str
    coverage_score: float
    freshness_score: float
    completeness_score: float
    expected_table_count: int
    present_table_count: int
    non_empty_table_count: int
    quarantine_rows: int
    open_sync_gaps: int
    db_size_bytes: int
    wal_size_bytes: int
    computed_at: str
    elapsed_ms: float
    tables: tuple[TableQualityMetric, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "path": self.path,
            "status": self.status,
            "overall_score": round(self.overall_score, 2),
            "grade": self.grade,
            "coverage_score": round(self.coverage_score, 2),
            "freshness_score": round(self.freshness_score, 2),
            "completeness_score": round(self.completeness_score, 2),
            "expected_table_count": self.expected_table_count,
            "present_table_count": self.present_table_count,
            "non_empty_table_count": self.non_empty_table_count,
            "quarantine_rows": self.quarantine_rows,
            "open_sync_gaps": self.open_sync_gaps,
            "db_size_bytes": self.db_size_bytes,
            "wal_size_bytes": self.wal_size_bytes,
            "computed_at": self.computed_at,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "tables": [metric.to_dict() for metric in self.tables],
            "notes": list(self.notes),
        }


def _score_to_grade(score: float) -> str:
    if score >= 90.0:
        return "A"
    if score >= 80.0:
        return "B"
    if score >= 70.0:
        return "C"
    if score >= 55.0:
        return "D"
    return "F"


def _freshness_score_for_lag(lag_days: int) -> float:
    if lag_days <= 3:
        return 100.0
    if lag_days <= 7:
        return 90.0
    if lag_days <= 14:
        return 75.0
    if lag_days <= 30:
        return 55.0
    if lag_days <= 90:
        return 35.0
    return 15.0


def _read_sqlite_stat1_estimates(conn: sqlite3.Connection) -> dict[str, int]:
    estimates: dict[str, int] = {}
    has_stat1 = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_stat1'"
    ).fetchone()
    if not has_stat1:
        return estimates
    for tbl, stat_text in conn.execute("SELECT tbl, stat FROM sqlite_stat1").fetchall():
        if not isinstance(tbl, str) or not isinstance(stat_text, str):
            continue
        first_token = stat_text.split(" ", 1)[0]
        if first_token.isdigit():
            val = int(first_token)
            if tbl not in estimates or val > estimates[tbl]:
                estimates[tbl] = val
    return estimates


def _table_columns_sqlite(conn: sqlite3.Connection, table: str) -> list[str]:
    q_table = _quote_ident(table)
    return [str(row[1]) for row in conn.execute(f"PRAGMA table_info({q_table})").fetchall()]


def _indexed_leading_columns_sqlite(conn: sqlite3.Connection, table: str) -> set[str]:
    q_table = _quote_ident(table)
    leading: set[str] = set()
    for idx_row in conn.execute(f"PRAGMA index_list({q_table})").fetchall():
        idx_name = str(idx_row[1])
        if not _SAFE_IDENT_RE.fullmatch(idx_name):
            continue
        cols = conn.execute(f"PRAGMA index_info({_quote_ident(idx_name)})").fetchall()
        if cols and cols[0][2]:
            leading.add(str(cols[0][2]))
    return leading


def _compute_composite_scores(
    metrics: list[TableQualityMetric],
    *,
    quarantine_rows: int,
    open_sync_gaps: int,
) -> tuple[float, float, float, float, str]:
    total = len(metrics)
    if total == 0:
        return 0.0, 0.0, 0.0, 0.0, "F"

    # Coverage: 50% table presence + 50% non-empty presence across non-governance tables.
    present_count = sum(1 for m in metrics if m.present)
    data_tables = [m for m in metrics if m.table not in {"dq_quarantine", "sync_gaps"}]
    non_empty_data = sum(1 for m in data_tables if m.present and m.estimated_rows > 0)
    data_denom = max(1, len(data_tables))
    coverage_score = (present_count / total) * 50.0 + (non_empty_data / data_denom) * 50.0

    fresh_scores = [
        _freshness_score_for_lag(m.freshness_lag_days)
        for m in metrics
        if m.freshness_lag_days is not None
    ]
    freshness_score = (
        sum(fresh_scores) / len(fresh_scores)
        if fresh_scores
        else (100.0 if non_empty_data > 0 else 0.0)
    )

    comp_ratios = [m.completeness_ratio for m in metrics if m.completeness_ratio is not None]
    base_completeness = (sum(comp_ratios) / len(comp_ratios) * 100.0) if comp_ratios else 0.0
    # Bounded governance penalties (max -15 pts total).
    quarantine_penalty = min(10.0, quarantine_rows * 0.05) if quarantine_rows > 0 else 0.0
    gap_penalty = min(5.0, open_sync_gaps * 0.5) if open_sync_gaps > 0 else 0.0
    completeness_score = max(0.0, base_completeness - quarantine_penalty - gap_penalty)

    overall = coverage_score * 0.40 + freshness_score * 0.30 + completeness_score * 0.30
    return (
        round(coverage_score, 2),
        round(freshness_score, 2),
        round(completeness_score, 2),
        round(overall, 2),
        _score_to_grade(overall),
    )


def _empty_scorecard(
    engine: str,
    target: Path,
    *,
    status: str,
    note: str,
    now_iso: str,
    started: float,
    db_size_bytes: int = 0,
) -> LakeQualityScorecard:
    return LakeQualityScorecard(
        engine=engine,
        path=str(target),
        status=status,
        overall_score=0.0,
        grade="F",
        coverage_score=0.0,
        freshness_score=0.0,
        completeness_score=0.0,
        expected_table_count=0,
        present_table_count=0,
        non_empty_table_count=0,
        quarantine_rows=0,
        open_sync_gaps=0,
        db_size_bytes=db_size_bytes,
        wal_size_bytes=0,
        computed_at=now_iso,
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
        notes=(note,),
    )


def _sample_completeness(rows: list[tuple[Any, ...]], col_count: int) -> float | None:
    if not rows or col_count <= 0:
        return None
    total_cells = len(rows) * col_count
    non_null = sum(1 for r in rows for cell in r if cell is not None and cell != "")
    return non_null / total_cells if total_cells > 0 else 0.0


def compute_sqlite_quality_scorecard(
    db_path: Path | str,
    *,
    expected_tables: Iterable[str] | None = None,
    reference_date: date | None = None,
    sample_limit: int = 200,
    slow_threshold_ms: float = DEFAULT_SLOW_QUERY_THRESHOLD_MS,
    collector: SlowQueryCollector | None = None,
) -> LakeQualityScorecard:
    """Compute a read-only data quality scorecard over a SQLite lake database."""
    target = Path(db_path)
    started = time.perf_counter()
    now_iso = datetime.now(UTC).isoformat()
    ref_day = reference_date or datetime.now(UTC).date()
    sample_cap = max(1, min(int(sample_limit), 2000))

    if not target.is_file():
        return _empty_scorecard(
            "sqlite",
            target,
            status="missing",
            note="sqlite_file_missing",
            now_iso=now_iso,
            started=started,
        )

    db_size = target.stat().st_size
    wal_path = Path(f"{target}-wal")
    wal_size = wal_path.stat().st_size if wal_path.is_file() else 0
    notes: list[str] = []

    conn = sqlite3.connect(_sqlite_ro_uri(target), uri=True, timeout=3.0)
    try:
        conn.execute("PRAGMA query_only = ON")
        with SlowQueryTimer(
            "sqlite_list_tables",
            sql="SELECT name FROM sqlite_master WHERE type='table'",
            threshold_ms=slow_threshold_ms,
            collector=collector,
        ) as timer:
            existing_tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            timer.set_row_count(len(existing_tables))

        stat1 = _read_sqlite_stat1_estimates(conn)
        if expected_tables is not None:
            inspect_tables = [str(t) for t in expected_tables]
        elif any(t in existing_tables for t in DEFAULT_CORE_LAKE_TABLES):
            inspect_tables = list(DEFAULT_CORE_LAKE_TABLES)
        else:
            inspect_tables = sorted(existing_tables)

        metrics: list[TableQualityMetric] = []
        for table in inspect_tables:
            if table not in existing_tables or not _SAFE_IDENT_RE.fullmatch(table):
                metrics.append(
                    TableQualityMetric(
                        table=table,
                        present=False,
                        estimated_rows=0,
                        row_count_source="missing",
                    )
                )
                continue

            q_table = _quote_ident(table)
            columns = _table_columns_sqlite(conn, table)
            leading_indexed = _indexed_leading_columns_sqlite(conn, table)

            if table in stat1:
                est_rows = stat1[table]
                count_src = "sqlite_stat1"
                if est_rows > 0:
                    has_any = conn.execute(f"SELECT 1 FROM {q_table} LIMIT 1").fetchone()
                    if has_any is None:
                        est_rows = 0
            else:
                with SlowQueryTimer(
                    f"sqlite_count:{table}",
                    sql=f"SELECT COUNT(*) FROM (SELECT 1 FROM {q_table} LIMIT 50001)",
                    threshold_ms=slow_threshold_ms,
                    collector=collector,
                ) as timer:
                    row = conn.execute(
                        f"SELECT COUNT(*) FROM (SELECT 1 FROM {q_table} LIMIT 50001)"
                    ).fetchone()
                    bounded = int(row[0]) if row else 0
                    est_rows = bounded
                    count_src = "exact" if bounded <= 50000 else "bounded_50k_plus"
                    timer.set_row_count(est_rows)

            date_col = next((c for c in _DATE_COLUMN_CANDIDATES if c in columns), None)
            latest_day: date | None = None
            sample_rows_data: list[tuple[Any, ...]] = []
            sample_cols = columns[: min(len(columns), 16)]

            if est_rows > 0 and sample_cols:
                cols_sql = ", ".join(_quote_ident(c) for c in sample_cols)
                with SlowQueryTimer(
                    f"sqlite_sample:{table}",
                    sql=f"SELECT {cols_sql} FROM {q_table} ORDER BY rowid DESC LIMIT {sample_cap}",
                    threshold_ms=slow_threshold_ms,
                    collector=collector,
                ) as timer:
                    try:
                        sample_rows_data = conn.execute(
                            f"SELECT {cols_sql} FROM {q_table} ORDER BY rowid DESC LIMIT ?",
                            (sample_cap,),
                        ).fetchall()
                    except sqlite3.OperationalError:
                        # WITHOUT ROWID tables fall back to plain LIMIT.
                        sample_rows_data = conn.execute(
                            f"SELECT {cols_sql} FROM {q_table} LIMIT ?",
                            (sample_cap,),
                        ).fetchall()
                    timer.set_row_count(len(sample_rows_data))

            if date_col and est_rows > 0:
                if date_col in leading_indexed or est_rows <= 50_000:
                    q_col = _quote_ident(date_col)
                    with SlowQueryTimer(
                        f"sqlite_max_date:{table}.{date_col}",
                        sql=f"SELECT MAX({q_col}) FROM {q_table}",
                        threshold_ms=slow_threshold_ms,
                        collector=collector,
                    ):
                        max_row = conn.execute(f"SELECT MAX({q_col}) FROM {q_table}").fetchone()
                        latest_day = _parse_iso_date(max_row[0] if max_row else None)
                elif date_col in sample_cols and sample_rows_data:
                    col_idx = sample_cols.index(date_col)
                    parsed_days = [
                        d
                        for r in sample_rows_data
                        if (d := _parse_iso_date(r[col_idx])) is not None
                    ]
                    if parsed_days:
                        latest_day = max(parsed_days)

            lag_days = max(0, (ref_day - latest_day).days) if latest_day is not None else None
            completeness_ratio = _sample_completeness(sample_rows_data, len(sample_cols))

            metrics.append(
                TableQualityMetric(
                    table=table,
                    present=True,
                    estimated_rows=est_rows,
                    row_count_source=count_src,
                    date_column=date_col,
                    latest_date=latest_day.isoformat() if latest_day else None,
                    freshness_lag_days=lag_days,
                    completeness_ratio=completeness_ratio,
                    sample_rows=len(sample_rows_data),
                )
            )

        quarantine_rows = 0
        if "dq_quarantine" in existing_tables:
            q_row = conn.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM dq_quarantine LIMIT 10000)"
            ).fetchone()
            quarantine_rows = int(q_row[0]) if q_row else 0

        open_sync_gaps = 0
        if "sync_gaps" in existing_tables:
            gap_cols = _table_columns_sqlite(conn, "sync_gaps")
            if "status" in gap_cols:
                g_row = conn.execute(
                    "SELECT COUNT(*) FROM sync_gaps WHERE status IN ('open', 'pending', 'failed')"
                ).fetchone()
            else:
                g_row = conn.execute(
                    "SELECT COUNT(*) FROM (SELECT 1 FROM sync_gaps LIMIT 10000)"
                ).fetchone()
            open_sync_gaps = int(g_row[0]) if g_row else 0
    finally:
        conn.close()

    cov, fresh, comp, overall, grade = _compute_composite_scores(
        metrics,
        quarantine_rows=quarantine_rows,
        open_sync_gaps=open_sync_gaps,
    )
    if wal_size > 256 * 1024 * 1024:
        notes.append(f"large_wal_file:{wal_size}")
    present_cnt = sum(1 for m in metrics if m.present)
    non_empty_cnt = sum(1 for m in metrics if m.present and m.estimated_rows > 0)

    return LakeQualityScorecard(
        engine="sqlite",
        path=str(target),
        status="ok",
        overall_score=overall,
        grade=grade,
        coverage_score=cov,
        freshness_score=fresh,
        completeness_score=comp,
        expected_table_count=len(metrics),
        present_table_count=present_cnt,
        non_empty_table_count=non_empty_cnt,
        quarantine_rows=quarantine_rows,
        open_sync_gaps=open_sync_gaps,
        db_size_bytes=db_size,
        wal_size_bytes=wal_size,
        computed_at=now_iso,
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
        tables=tuple(metrics),
        notes=tuple(notes),
    )


def compute_duckdb_quality_scorecard(
    db_path: Path | str,
    *,
    expected_tables: Iterable[str] | None = None,
    reference_date: date | None = None,
    sample_limit: int = 200,
    slow_threshold_ms: float = DEFAULT_SLOW_QUERY_THRESHOLD_MS,
    collector: SlowQueryCollector | None = None,
) -> LakeQualityScorecard:
    """Compute a read-only data quality scorecard over a DuckDB lake database."""
    target = Path(db_path)
    started = time.perf_counter()
    now_iso = datetime.now(UTC).isoformat()
    ref_day = reference_date or datetime.now(UTC).date()
    sample_cap = max(1, min(int(sample_limit), 2000))

    if not target.is_file():
        return _empty_scorecard(
            "duckdb",
            target,
            status="missing",
            note="duckdb_file_missing",
            now_iso=now_iso,
            started=started,
        )

    try:
        import duckdb  # type: ignore[import-not-found]
    except ImportError:
        return _empty_scorecard(
            "duckdb",
            target,
            status="duckdb_unavailable",
            note="duckdb_package_not_installed",
            now_iso=now_iso,
            started=started,
            db_size_bytes=target.stat().st_size,
        )

    db_size = target.stat().st_size
    conn = duckdb.connect(str(target), read_only=True)
    try:
        with SlowQueryTimer(
            "duckdb_list_tables",
            sql="SELECT table_name FROM information_schema.tables",
            threshold_ms=slow_threshold_ms,
            collector=collector,
        ) as timer:
            existing_tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'main'"
                ).fetchall()
            }
            timer.set_row_count(len(existing_tables))

        inspect_tables = (
            [str(t) for t in expected_tables]
            if expected_tables is not None
            else sorted(existing_tables)
        )
        metrics: list[TableQualityMetric] = []
        for table in inspect_tables:
            if table not in existing_tables or not _SAFE_IDENT_RE.fullmatch(table):
                metrics.append(
                    TableQualityMetric(
                        table=table,
                        present=False,
                        estimated_rows=0,
                        row_count_source="missing",
                    )
                )
                continue
            q_table = _quote_ident(table)
            columns = [
                str(r[0])
                for r in conn.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'main' AND table_name = ?",
                    [table],
                ).fetchall()
            ]
            with SlowQueryTimer(
                f"duckdb_count:{table}",
                sql=f"SELECT COUNT(*) FROM {q_table}",
                threshold_ms=slow_threshold_ms,
                collector=collector,
            ) as timer:
                cnt_row = conn.execute(f"SELECT COUNT(*) FROM {q_table}").fetchone()
                est_rows = int(cnt_row[0]) if cnt_row else 0
                timer.set_row_count(est_rows)

            date_col = next((c for c in _DATE_COLUMN_CANDIDATES if c in columns), None)
            latest_day: date | None = None
            if date_col and est_rows > 0:
                q_col = _quote_ident(date_col)
                with SlowQueryTimer(
                    f"duckdb_max_date:{table}.{date_col}",
                    sql=f"SELECT MAX({q_col}) FROM {q_table}",
                    threshold_ms=slow_threshold_ms,
                    collector=collector,
                ):
                    max_row = conn.execute(f"SELECT MAX({q_col}) FROM {q_table}").fetchone()
                    latest_day = _parse_iso_date(max_row[0] if max_row else None)

            sample_cols = columns[: min(len(columns), 16)]
            sample_rows_data: list[tuple[Any, ...]] = []
            if est_rows > 0 and sample_cols:
                cols_sql = ", ".join(_quote_ident(c) for c in sample_cols)
                sample_rows_data = conn.execute(
                    f"SELECT {cols_sql} FROM {q_table} LIMIT {sample_cap}"
                ).fetchall()

            completeness_ratio = _sample_completeness(sample_rows_data, len(sample_cols))
            lag_days = max(0, (ref_day - latest_day).days) if latest_day is not None else None
            metrics.append(
                TableQualityMetric(
                    table=table,
                    present=True,
                    estimated_rows=est_rows,
                    row_count_source="exact",
                    date_column=date_col,
                    latest_date=latest_day.isoformat() if latest_day else None,
                    freshness_lag_days=lag_days,
                    completeness_ratio=completeness_ratio,
                    sample_rows=len(sample_rows_data),
                )
            )
    finally:
        conn.close()

    cov, fresh, comp, overall, grade = _compute_composite_scores(
        metrics, quarantine_rows=0, open_sync_gaps=0
    )
    return LakeQualityScorecard(
        engine="duckdb",
        path=str(target),
        status="ok",
        overall_score=overall,
        grade=grade,
        coverage_score=cov,
        freshness_score=fresh,
        completeness_score=comp,
        expected_table_count=len(metrics),
        present_table_count=sum(1 for m in metrics if m.present),
        non_empty_table_count=sum(1 for m in metrics if m.present and m.estimated_rows > 0),
        quarantine_rows=0,
        open_sync_gaps=0,
        db_size_bytes=db_size,
        wal_size_bytes=0,
        computed_at=now_iso,
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
        tables=tuple(metrics),
    )


def compute_lake_quality_scorecard(
    target_path: Path | str,
    *,
    expected_tables: Iterable[str] | None = None,
    reference_date: date | None = None,
    sample_limit: int = 200,
    slow_threshold_ms: float = DEFAULT_SLOW_QUERY_THRESHOLD_MS,
    collector: SlowQueryCollector | None = None,
) -> LakeQualityScorecard:
    """Inspect a SQLite file, DuckDB file, or lake directory containing `research.sqlite3`."""
    path = Path(target_path)
    if path.is_dir():
        sqlite_candidate = path / "research.sqlite3"
        if sqlite_candidate.is_file():
            path = sqlite_candidate
        elif (path / "lake" / "research.sqlite3").is_file():
            path = path / "lake" / "research.sqlite3"
        elif (path / "research.duckdb").is_file():
            path = path / "research.duckdb"
    if path.suffix.lower() == ".duckdb":
        return compute_duckdb_quality_scorecard(
            path,
            expected_tables=expected_tables,
            reference_date=reference_date,
            sample_limit=sample_limit,
            slow_threshold_ms=slow_threshold_ms,
            collector=collector,
        )
    return compute_sqlite_quality_scorecard(
        path,
        expected_tables=expected_tables,
        reference_date=reference_date,
        sample_limit=sample_limit,
        slow_threshold_ms=slow_threshold_ms,
        collector=collector,
    )


@dataclass(frozen=True)
class WalCheckpointResult:
    """Outcome of a safe SQLite WAL checkpoint."""

    path: str
    mode: str
    dry_run: bool
    busy: int
    log_frames: int
    checkpointed_frames: int
    wal_bytes_before: int
    wal_bytes_after: int
    elapsed_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "mode": self.mode,
            "dry_run": self.dry_run,
            "busy": self.busy,
            "log_frames": self.log_frames,
            "checkpointed_frames": self.checkpointed_frames,
            "wal_bytes_before": self.wal_bytes_before,
            "wal_bytes_after": self.wal_bytes_after,
            "elapsed_ms": round(self.elapsed_ms, 3),
        }


def run_sqlite_optimize(
    db_path: Path | str,
    *,
    busy_timeout_ms: int = 5000,
    dry_run: bool = False,
    allow_workdisk_write: bool = False,
    slow_threshold_ms: float = DEFAULT_SLOW_QUERY_THRESHOLD_MS,
    collector: SlowQueryCollector | None = None,
) -> dict[str, Any]:
    """Safely execute `PRAGMA optimize` on a SQLite database with WorkDisk write guard."""
    target = Path(db_path)
    if not target.is_file():
        raise FileNotFoundError(f"sqlite_db_not_found:{target}")
    if _is_workdisk_path(target) and not dry_run and not allow_workdisk_write:
        raise PermissionError("workdisk_write_requires_explicit_opt_in")

    started = time.perf_counter()
    if dry_run:
        return {
            "path": str(target),
            "dry_run": True,
            "executed": False,
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
        }

    conn = sqlite3.connect(str(target), timeout=max(1.0, busy_timeout_ms / 1000.0))
    try:
        conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        with SlowQueryTimer(
            "sqlite_pragma_optimize",
            sql="PRAGMA optimize",
            threshold_ms=slow_threshold_ms,
            collector=collector,
        ):
            conn.execute("PRAGMA optimize")
    finally:
        conn.close()

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    log.info("local_store_sqlite_optimized path=%s elapsed_ms=%.2f", target, elapsed_ms)
    return {
        "path": str(target),
        "dry_run": False,
        "executed": True,
        "elapsed_ms": round(elapsed_ms, 3),
    }


def run_wal_checkpoint(
    db_path: Path | str,
    *,
    mode: str = "PASSIVE",
    busy_timeout_ms: int = 5000,
    dry_run: bool = False,
    allow_workdisk_write: bool = False,
    slow_threshold_ms: float = DEFAULT_SLOW_QUERY_THRESHOLD_MS,
    collector: SlowQueryCollector | None = None,
) -> WalCheckpointResult:
    """Safely run `PRAGMA wal_checkpoint(<MODE>)` (default non-blocking PASSIVE)."""
    normalized_mode = str(mode or "PASSIVE").strip().upper()
    if normalized_mode not in _VALID_WAL_MODES:
        raise ValueError(f"invalid_wal_checkpoint_mode:{mode!r}")

    target = Path(db_path)
    if not target.is_file():
        raise FileNotFoundError(f"sqlite_db_not_found:{target}")
    if _is_workdisk_path(target) and not dry_run and not allow_workdisk_write:
        raise PermissionError("workdisk_write_requires_explicit_opt_in")

    wal_path = Path(f"{target}-wal")
    wal_before = wal_path.stat().st_size if wal_path.is_file() else 0
    started = time.perf_counter()

    if dry_run:
        return WalCheckpointResult(
            path=str(target),
            mode=normalized_mode,
            dry_run=True,
            busy=0,
            log_frames=0,
            checkpointed_frames=0,
            wal_bytes_before=wal_before,
            wal_bytes_after=wal_before,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    conn = sqlite3.connect(str(target), timeout=max(1.0, busy_timeout_ms / 1000.0))
    try:
        conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        with SlowQueryTimer(
            f"sqlite_wal_checkpoint:{normalized_mode}",
            sql=f"PRAGMA wal_checkpoint({normalized_mode})",
            threshold_ms=slow_threshold_ms,
            collector=collector,
        ):
            row = conn.execute(f"PRAGMA wal_checkpoint({normalized_mode})").fetchone()
    finally:
        conn.close()

    busy, log_frames, checkpointed = (
        (int(row[0]), int(row[1]), int(row[2])) if row and len(row) >= 3 else (0, 0, 0)
    )
    wal_after = wal_path.stat().st_size if wal_path.is_file() else 0
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    log.info(
        "local_store_wal_checkpoint path=%s mode=%s busy=%d frames=%d/%d wal=%d->%d elapsed_ms=%.2f",
        target,
        normalized_mode,
        busy,
        checkpointed,
        log_frames,
        wal_before,
        wal_after,
        elapsed_ms,
    )
    return WalCheckpointResult(
        path=str(target),
        mode=normalized_mode,
        dry_run=False,
        busy=busy,
        log_frames=log_frames,
        checkpointed_frames=checkpointed,
        wal_bytes_before=wal_before,
        wal_bytes_after=wal_after,
        elapsed_ms=elapsed_ms,
    )


def format_scorecard_summary(scorecard: LakeQualityScorecard | Mapping[str, Any]) -> str:
    """Render a compact one-line human-readable summary of a lake scorecard."""
    data = scorecard.to_dict() if isinstance(scorecard, LakeQualityScorecard) else dict(scorecard)
    return (
        f"[{data.get('engine')}] grade={data.get('grade')} "
        f"score={data.get('overall_score')}/100 "
        f"(coverage={data.get('coverage_score')}, freshness={data.get('freshness_score')}, "
        f"completeness={data.get('completeness_score')}) "
        f"tables={data.get('non_empty_table_count')}/{data.get('expected_table_count')} "
        f"elapsed={data.get('elapsed_ms')}ms"
    )


__all__ = [
    "DEFAULT_CORE_LAKE_TABLES",
    "DEFAULT_SLOW_QUERY_THRESHOLD_MS",
    "LakeQualityScorecard",
    "SlowQueryCollector",
    "SlowQueryRecord",
    "SlowQueryTimer",
    "TableQualityMetric",
    "WalCheckpointResult",
    "compute_duckdb_quality_scorecard",
    "compute_lake_quality_scorecard",
    "compute_sqlite_quality_scorecard",
    "format_scorecard_summary",
    "run_sqlite_optimize",
    "run_wal_checkpoint",
]
