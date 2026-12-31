"""Privacy-first local-only product funnel analytics (SQLite backed).

Zero network calls and zero PII storage: all session tokens are one-way hashed locally,
sensitive metadata keys are stripped, and email/phone/token patterns are redacted before
persistence. Pure stdlib + project logger only.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from core.observability import get_logger

log = get_logger(__name__)

FUNNEL_STAGES: tuple[str, ...] = (
    "search",
    "view_asset",
    "run_fingpt",
    "export_report",
)

_PII_KEY_TOKENS: frozenset[str] = frozenset(
    {
        "authorization",
        "cookie",
        "email",
        "ip",
        "ip_address",
        "mobile",
        "password",
        "phone",
        "secret",
        "token",
        "user",
        "user_id",
        "username",
    }
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CN_MOBILE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_SECRET_TOKEN_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._~+/-]{12,})\b")
_WHITESPACE_RE = re.compile(r"\s+")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS product_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp_utc TEXT NOT NULL,
    stage TEXT NOT NULL,
    anon_session TEXT NOT NULL,
    query_norm TEXT,
    result_count INTEGER,
    tool_name TEXT,
    success INTEGER NOT NULL DEFAULT 1,
    error_code TEXT,
    duration_ms REAL,
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_product_events_stage_ts
    ON product_events(stage, timestamp_utc);
CREATE INDEX IF NOT EXISTS idx_product_events_session_ts
    ON product_events(anon_session, timestamp_utc);
CREATE INDEX IF NOT EXISTS idx_product_events_tool
    ON product_events(tool_name, success);
"""


def _redact_text(text: str | None, *, max_len: int = 200) -> str | None:
    if text is None:
        return None
    cleaned = _WHITESPACE_RE.sub(" ", str(text).strip())
    if not cleaned:
        return None
    cleaned = _EMAIL_RE.sub("[REDACTED]", cleaned)
    cleaned = _CN_MOBILE_RE.sub("[REDACTED]", cleaned)
    cleaned = _SECRET_TOKEN_RE.sub("[REDACTED]", cleaned)
    return cleaned[:max_len]


def _anonymize_session(session_id: str | None) -> str:
    raw = str(session_id or "").strip()
    if not raw:
        return "anon:global"
    digest = hashlib.sha256(f"rwb-local-analytics:{raw}".encode()).hexdigest()[:16]
    return f"anon:{digest}"


def _sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    safe: dict[str, Any] = {}
    for raw_key, raw_val in metadata.items():
        key = str(raw_key).strip()
        if not key:
            continue
        key_lower = key.lower()
        if key_lower in _PII_KEY_TOKENS or any(
            tok in key_lower for tok in ("email", "phone", "mobile", "token", "secret", "password")
        ):
            continue
        if isinstance(raw_val, (bool, int)):
            safe[key] = raw_val
        elif isinstance(raw_val, float):
            if math.isfinite(raw_val):
                safe[key] = raw_val
        elif isinstance(raw_val, str):
            redacted = _redact_text(raw_val, max_len=120)
            if redacted is not None:
                safe[key] = redacted
    return safe


def _normalize_timestamp(timestamp_utc: str | None) -> str:
    if timestamp_utc is None:
        return datetime.now(UTC).isoformat()
    text = str(timestamp_utc).strip()
    if not text:
        raise ValueError("timestamp_utc must be non-empty when provided")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat()


class LocalProductAnalytics:
    """Privacy-first local SQLite product funnel, zero-result search, and tool failure tracker."""

    def __init__(
        self, data_dir: str | Path, *, db_filename: str = "product_analytics.sqlite3"
    ) -> None:
        base_dir = Path(data_dir).expanduser().resolve()
        base_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = base_dir / db_filename
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.executescript(_SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        """Close the local SQLite handle."""
        with self._lock:
            self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def record_event(
        self,
        stage: str,
        *,
        session_id: str | None = None,
        query: str | None = None,
        result_count: int | None = None,
        tool_name: str | None = None,
        success: bool = True,
        error_code: str | None = None,
        duration_ms: float | None = None,
        metadata: dict[str, Any] | None = None,
        timestamp_utc: str | None = None,
    ) -> dict[str, Any]:
        """Persist one sanitized, privacy-first local product telemetry event."""
        norm_stage = str(stage or "").strip().lower()
        if not norm_stage or len(norm_stage) > 64:
            raise ValueError("stage must be a non-empty string up to 64 characters")

        res_count: int | None = None
        if result_count is not None:
            res_count = int(result_count)
            if res_count < 0:
                raise ValueError("result_count must be non-negative")

        dur: float | None = None
        if duration_ms is not None:
            dur = float(duration_ms)
            if not math.isfinite(dur) or dur < 0.0:
                raise ValueError("duration_ms must be finite and non-negative")

        ts = _normalize_timestamp(timestamp_utc)
        anon_session = _anonymize_session(session_id)
        query_clean = _redact_text(query, max_len=160)
        query_norm = query_clean.lower() if query_clean is not None else None
        tool_clean = _redact_text(tool_name, max_len=80)
        err_clean = _redact_text(error_code, max_len=80)
        safe_meta = _sanitize_metadata(metadata)
        meta_json = json.dumps(safe_meta, ensure_ascii=False, sort_keys=True)

        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO product_events (
                    timestamp_utc, stage, anon_session, query_norm, result_count,
                    tool_name, success, error_code, duration_ms, meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    norm_stage,
                    anon_session,
                    query_norm,
                    res_count,
                    tool_clean,
                    1 if bool(success) else 0,
                    err_clean,
                    dur,
                    meta_json,
                ),
            )
            self._conn.commit()
            row_id = int(cur.lastrowid or 0)

        log.debug(
            "product_analytics_event_recorded",
            stage=norm_stage,
            success=bool(success),
            has_tool=bool(tool_clean),
        )
        return {
            "id": row_id,
            "timestamp_utc": ts,
            "stage": norm_stage,
            "anon_session": anon_session,
            "query": query_norm,
            "result_count": res_count,
            "tool_name": tool_clean,
            "success": bool(success),
            "error_code": err_clean,
            "duration_ms": dur,
            "metadata": safe_meta,
        }

    def funnel_summary(
        self,
        *,
        since_utc: str | None = None,
        until_utc: str | None = None,
    ) -> dict[str, Any]:
        """Compute sequential `search -> view_asset -> run_fingpt -> export_report` conversion rates."""
        clauses: list[str] = []
        params: list[Any] = []
        if since_utc is not None:
            clauses.append("timestamp_utc >= ?")
            params.append(_normalize_timestamp(since_utc))
        if until_utc is not None:
            clauses.append("timestamp_utc <= ?")
            params.append(_normalize_timestamp(until_utc))
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT stage, anon_session, timestamp_utc, id
                FROM product_events
                {where_sql}
                ORDER BY timestamp_utc ASC, id ASC
                """,
                params,
            ).fetchall()

        stage_event_counts: dict[str, int] = {stage: 0 for stage in FUNNEL_STAGES}
        stage_unique_sessions: dict[str, set[str]] = {stage: set() for stage in FUNNEL_STAGES}
        # Track monotonic funnel progression per anonymous session.
        session_progress: dict[str, int] = {}

        for row in rows:
            stage = str(row["stage"])
            sess = str(row["anon_session"])
            if stage not in stage_event_counts:
                continue
            stage_event_counts[stage] += 1
            stage_unique_sessions[stage].add(sess)

            idx = FUNNEL_STAGES.index(stage)
            prev_level = session_progress.get(sess, -1)
            if idx == 0 and prev_level < 0:
                session_progress[sess] = 0
            elif idx == prev_level + 1:
                session_progress[sess] = idx

        funnel_counts: dict[str, int] = {}
        for idx, stage in enumerate(FUNNEL_STAGES):
            funnel_counts[stage] = sum(1 for level in session_progress.values() if level >= idx)

        top_sessions = funnel_counts["search"]
        stages_detail: list[dict[str, Any]] = []
        step_rates: dict[str, float] = {}

        for idx, stage in enumerate(FUNNEL_STAGES):
            curr_n = funnel_counts[stage]
            if idx == 0:
                step_rate = 1.0 if curr_n > 0 else 0.0
            else:
                prev_stage = FUNNEL_STAGES[idx - 1]
                prev_n = funnel_counts[prev_stage]
                step_rate = (curr_n / prev_n) if prev_n > 0 else 0.0
                step_rates[f"{prev_stage}_to_{stage}"] = round(step_rate, 6)
            overall_rate = (curr_n / top_sessions) if top_sessions > 0 else 0.0
            stages_detail.append(
                {
                    "stage": stage,
                    "event_count": stage_event_counts[stage],
                    "unique_sessions": len(stage_unique_sessions[stage]),
                    "funnel_sessions": curr_n,
                    "step_conversion_rate": round(step_rate, 6),
                    "overall_conversion_rate": round(overall_rate, 6),
                }
            )

        overall_search_to_export = (
            (funnel_counts["export_report"] / top_sessions) if top_sessions > 0 else 0.0
        )
        step_rates["overall_search_to_export"] = round(overall_search_to_export, 6)

        return {
            "privacy_mode": "local_only_no_pii",
            "total_events": len(rows),
            "stages": stages_detail,
            "conversion_rates": step_rates,
        }

    def top_zero_result_queries(
        self,
        limit: int = 20,
        *,
        since_utc: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return top normalized search queries that returned zero results."""
        cap = max(1, int(limit))
        clauses = [
            "query_norm IS NOT NULL",
            "query_norm != ''",
            "((stage = 'search' AND result_count = 0) OR stage = 'search_zero_result')",
        ]
        params: list[Any] = []
        if since_utc is not None:
            clauses.append("timestamp_utc >= ?")
            params.append(_normalize_timestamp(since_utc))
        params.append(cap)

        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT query_norm AS query, COUNT(*) AS cnt, MAX(timestamp_utc) AS last_seen_utc
                FROM product_events
                WHERE {' AND '.join(clauses)}
                GROUP BY query_norm
                ORDER BY cnt DESC, query_norm ASC
                LIMIT ?
                """,
                params,
            ).fetchall()

        return [
            {
                "query": str(r["query"]),
                "count": int(r["cnt"]),
                "last_seen_utc": str(r["last_seen_utc"]),
            }
            for r in rows
        ]

    def top_failed_tools(
        self,
        limit: int = 20,
        *,
        since_utc: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return top failing tools ranked by failure count with failure rates and error codes."""
        cap = max(1, int(limit))
        clauses = ["tool_name IS NOT NULL", "tool_name != ''"]
        params: list[Any] = []
        if since_utc is not None:
            clauses.append("timestamp_utc >= ?")
            params.append(_normalize_timestamp(since_utc))
        where_sql = " AND ".join(clauses)

        with self._lock:
            agg_rows = self._conn.execute(
                f"""
                SELECT
                    tool_name,
                    SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failure_count,
                    COUNT(*) AS total_calls,
                    MAX(CASE WHEN success = 0 THEN timestamp_utc ELSE NULL END) AS last_failed_utc
                FROM product_events
                WHERE {where_sql}
                GROUP BY tool_name
                HAVING failure_count > 0
                ORDER BY failure_count DESC, tool_name ASC
                LIMIT ?
                """,
                [*params, cap],
            ).fetchall()

            results: list[dict[str, Any]] = []
            for r in agg_rows:
                tool = str(r["tool_name"])
                err_rows = self._conn.execute(
                    f"""
                    SELECT COALESCE(error_code, 'unknown') AS code, COUNT(*) AS cnt
                    FROM product_events
                    WHERE {where_sql} AND tool_name = ? AND success = 0
                    GROUP BY COALESCE(error_code, 'unknown')
                    ORDER BY cnt DESC, code ASC
                    LIMIT 5
                    """,
                    [*params, tool],
                ).fetchall()
                fail_cnt = int(r["failure_count"])
                total_cnt = int(r["total_calls"])
                results.append(
                    {
                        "tool_name": tool,
                        "failure_count": fail_cnt,
                        "total_calls": total_cnt,
                        "failure_rate": round(fail_cnt / total_cnt, 6) if total_cnt > 0 else 0.0,
                        "top_error_codes": [
                            {"error_code": str(er["code"]), "count": int(er["cnt"])}
                            for er in err_rows
                        ],
                        "last_failed_utc": str(r["last_failed_utc"]),
                    }
                )
        return results


__all__ = [
    "FUNNEL_STAGES",
    "LocalProductAnalytics",
]
