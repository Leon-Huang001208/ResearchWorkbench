"""Strict-lazy SQLite (or in-memory) persistence for DataHub Tool-Contract RSI.

Design invariants:
- STRICT lazy initialization: ``__init__`` performs ZERO filesystem I/O (no ``mkdir``,
  no ``sqlite3.connect``, no ``stat``, no ``exists``).
- Read methods against a non-existent DB return empty collections cleanly without
  creating directories or database files.
- SQLite mode uses WAL journal mode and ``PRAGMA busy_timeout=5000``.
- ``rsi_telemetry_events`` enforces a rolling cap of 5,000 rows.
- In-memory mode (``db_path is None``) provides thread-safe storage for unit tests.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from .models import RsiProposal, ToolFrictionEvent, now_iso, redact_text

log = get_logger(__name__)

MAX_TELEMETRY_ROWS = 5000


class RsiStore:
    """Thread-safe lazy SQLite / in-memory store for RSI telemetry, proposals, and audits."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        # STRICT LAZY INIT: ZERO filesystem I/O in __init__!
        self._db_path: Path | None = Path(db_path) if db_path is not None else None
        self._initialized = False
        self._lock = threading.RLock()

        # In-memory backend structures (used only when _db_path is None)
        self._mem_events: list[ToolFrictionEvent] = []
        self._mem_proposals: dict[str, RsiProposal] = {}
        self._mem_fingerprint_index: dict[str, str] = {}
        self._mem_audits: list[dict[str, Any]] = []

    @property
    def db_path(self) -> Path | None:
        return self._db_path

    def _ensure_initialized(self) -> None:
        if self._db_path is None or self._initialized:
            return
        parent = self._db_path.parent
        parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS rsi_telemetry_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT UNIQUE NOT NULL,
                    recorded_at TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    error_code TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    market_hint TEXT NOT NULL,
                    client_hint TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rsi_events_tool_outcome
                    ON rsi_telemetry_events (tool_name, outcome);
                CREATE INDEX IF NOT EXISTS idx_rsi_events_recorded
                    ON rsi_telemetry_events (recorded_at);

                CREATE TABLE IF NOT EXISTS rsi_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    fingerprint TEXT UNIQUE NOT NULL,
                    tool_name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    auto_eligible INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    patch_json TEXT NOT NULL,
                    evidence_count INTEGER NOT NULL,
                    sample_event_ids_json TEXT NOT NULL,
                    verification_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    decided_by TEXT NOT NULL,
                    decided_at TEXT NOT NULL,
                    rationale TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rsi_proposals_status_tool
                    ON rsi_proposals (status, tool_name);
                CREATE INDEX IF NOT EXISTS idx_rsi_proposals_updated
                    ON rsi_proposals (updated_at);

                CREATE TABLE IF NOT EXISTS rsi_audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_id TEXT UNIQUE NOT NULL,
                    proposal_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rsi_audit_proposal
                    ON rsi_audit_log (proposal_id);
                """)
            conn.commit()
        finally:
            conn.close()
        if os.name == "posix" and self._db_path.exists():
            try:
                os.chmod(self._db_path, 0o600)
            except OSError:
                pass
        self._initialized = True

    def _has_existing_db(self) -> bool:
        if self._db_path is None:
            return False
        if self._initialized:
            return True
        if not self._db_path.exists():
            return False
        self._ensure_initialized()
        return True

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        assert self._db_path is not None
        self._ensure_initialized()
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> ToolFrictionEvent:
        payload = json.loads(str(row["payload_json"]))
        return ToolFrictionEvent(
            event_id=str(row["event_id"]),
            recorded_at=str(row["recorded_at"]),
            tool_name=str(row["tool_name"]),
            outcome=str(row["outcome"]),
            error_code=str(row["error_code"]),
            missing_fields=tuple(str(x) for x in payload.get("missing_fields", ())),
            unknown_fields=tuple(str(x) for x in payload.get("unknown_fields", ())),
            invalid_fields=tuple(str(x) for x in payload.get("invalid_fields", ())),
            adjustments=tuple(str(x) for x in payload.get("adjustments", ())),
            arg_keys=tuple(str(x) for x in payload.get("arg_keys", ())),
            sample_args=dict(payload.get("sample_args") or {}),
            provider=str(row["provider"]),
            market_hint=str(row["market_hint"]),
            client_hint=str(row["client_hint"]),
            latency_ms=int(row["latency_ms"]),
        )

    @staticmethod
    def _row_to_proposal(row: sqlite3.Row) -> RsiProposal:
        raw_ver = row["verification_json"]
        verification = json.loads(str(raw_ver)) if raw_ver else None
        return RsiProposal(
            proposal_id=str(row["proposal_id"]),
            fingerprint=str(row["fingerprint"]),
            tool_name=str(row["tool_name"]),
            kind=str(row["kind"]),
            risk_level=str(row["risk_level"]),
            auto_eligible=bool(row["auto_eligible"]),
            status=str(row["status"]),
            title=str(row["title"]),
            summary=str(row["summary"]),
            patch=json.loads(str(row["patch_json"])),
            evidence_count=int(row["evidence_count"]),
            sample_event_ids=tuple(str(x) for x in json.loads(str(row["sample_event_ids_json"]))),
            verification=verification if isinstance(verification, dict) else None,
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            decided_by=str(row["decided_by"]),
            decided_at=str(row["decided_at"]),
            rationale=str(row["rationale"]),
        )

    # ------------------------------------------------------------------
    # Telemetry operations
    # ------------------------------------------------------------------

    def append_event(self, event: ToolFrictionEvent) -> None:
        with self._lock:
            if self._db_path is None:
                self._mem_events.append(event)
                if len(self._mem_events) > MAX_TELEMETRY_ROWS:
                    del self._mem_events[:-MAX_TELEMETRY_ROWS]
                return

            payload = {
                "missing_fields": list(event.missing_fields),
                "unknown_fields": list(event.unknown_fields),
                "invalid_fields": list(event.invalid_fields),
                "adjustments": list(event.adjustments),
                "arg_keys": list(event.arg_keys),
                "sample_args": dict(event.sample_args),
            }
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO rsi_telemetry_events (
                        event_id, recorded_at, tool_name, outcome, error_code,
                        provider, market_hint, client_hint, latency_ms, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        event.recorded_at,
                        event.tool_name,
                        event.outcome,
                        event.error_code,
                        event.provider,
                        event.market_hint,
                        event.client_hint,
                        event.latency_ms,
                        json.dumps(payload, ensure_ascii=False, default=str),
                    ),
                )
                conn.execute(
                    """
                    DELETE FROM rsi_telemetry_events
                    WHERE seq < (
                        SELECT seq FROM rsi_telemetry_events
                        ORDER BY seq DESC
                        LIMIT 1 OFFSET ?
                    )
                    """,
                    (MAX_TELEMETRY_ROWS - 1,),
                )

    def list_events(
        self,
        *,
        tool_name: str | None = None,
        outcome: str | None = None,
        limit: int = 50,
    ) -> list[ToolFrictionEvent]:
        capped = max(1, min(MAX_TELEMETRY_ROWS, int(limit)))
        with self._lock:
            if self._db_path is None:
                items = [
                    ev
                    for ev in reversed(self._mem_events)
                    if (tool_name is None or ev.tool_name == tool_name)
                    and (outcome is None or ev.outcome == outcome)
                ]
                return items[:capped]

            if not self._has_existing_db():
                return []

            clauses: list[str] = []
            params: list[Any] = []
            if tool_name is not None:
                clauses.append("tool_name = ?")
                params.append(tool_name)
            if outcome is not None:
                clauses.append("outcome = ?")
                params.append(outcome)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(capped)
            with self._tx() as conn:
                rows = conn.execute(
                    f"SELECT * FROM rsi_telemetry_events {where_sql} ORDER BY seq DESC LIMIT ?",
                    params,
                ).fetchall()
            return [self._row_to_event(r) for r in rows]

    def get_events_by_ids(self, event_ids: list[str] | tuple[str, ...]) -> list[ToolFrictionEvent]:
        wanted = [str(eid) for eid in event_ids if eid]
        if not wanted:
            return []
        with self._lock:
            if self._db_path is None:
                wanted_set = set(wanted)
                return [ev for ev in self._mem_events if ev.event_id in wanted_set]

            if not self._has_existing_db():
                return []

            placeholders = ",".join("?" for _ in wanted)
            with self._tx() as conn:
                rows = conn.execute(
                    f"SELECT * FROM rsi_telemetry_events WHERE event_id IN ({placeholders}) "
                    "ORDER BY seq ASC",
                    wanted,
                ).fetchall()
            return [self._row_to_event(r) for r in rows]

    def count_events(self) -> int:
        with self._lock:
            if self._db_path is None:
                return len(self._mem_events)
            if not self._has_existing_db():
                return 0
            with self._tx() as conn:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM rsi_telemetry_events").fetchone()
            return int(row["cnt"]) if row else 0

    # ------------------------------------------------------------------
    # Proposal operations
    # ------------------------------------------------------------------

    def get_proposal(self, proposal_id: str) -> RsiProposal | None:
        with self._lock:
            if self._db_path is None:
                return self._mem_proposals.get(proposal_id)
            if not self._has_existing_db():
                return None
            with self._tx() as conn:
                row = conn.execute(
                    "SELECT * FROM rsi_proposals WHERE proposal_id = ?",
                    (proposal_id,),
                ).fetchone()
            return self._row_to_proposal(row) if row is not None else None

    def get_proposal_by_fingerprint(self, fingerprint: str) -> RsiProposal | None:
        with self._lock:
            if self._db_path is None:
                pid = self._mem_fingerprint_index.get(fingerprint)
                return self._mem_proposals.get(pid) if pid else None
            if not self._has_existing_db():
                return None
            with self._tx() as conn:
                row = conn.execute(
                    "SELECT * FROM rsi_proposals WHERE fingerprint = ?",
                    (fingerprint,),
                ).fetchone()
            return self._row_to_proposal(row) if row is not None else None

    def save_proposal(self, proposal: RsiProposal) -> None:
        with self._lock:
            if self._db_path is None:
                self._mem_proposals[proposal.proposal_id] = proposal
                self._mem_fingerprint_index[proposal.fingerprint] = proposal.proposal_id
                return

            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO rsi_proposals (
                        proposal_id, fingerprint, tool_name, kind, risk_level,
                        auto_eligible, status, title, summary, patch_json,
                        evidence_count, sample_event_ids_json, verification_json,
                        created_at, updated_at, decided_by, decided_at, rationale
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(proposal_id) DO UPDATE SET
                        status = excluded.status,
                        title = excluded.title,
                        summary = excluded.summary,
                        patch_json = excluded.patch_json,
                        evidence_count = excluded.evidence_count,
                        sample_event_ids_json = excluded.sample_event_ids_json,
                        verification_json = excluded.verification_json,
                        updated_at = excluded.updated_at,
                        decided_by = excluded.decided_by,
                        decided_at = excluded.decided_at,
                        rationale = excluded.rationale
                    """,
                    (
                        proposal.proposal_id,
                        proposal.fingerprint,
                        proposal.tool_name,
                        proposal.kind,
                        proposal.risk_level,
                        1 if proposal.auto_eligible else 0,
                        proposal.status,
                        proposal.title,
                        proposal.summary,
                        json.dumps(proposal.patch, ensure_ascii=False, sort_keys=True),
                        proposal.evidence_count,
                        json.dumps(list(proposal.sample_event_ids), ensure_ascii=False),
                        (
                            json.dumps(proposal.verification, ensure_ascii=False)
                            if proposal.verification is not None
                            else None
                        ),
                        proposal.created_at,
                        proposal.updated_at,
                        proposal.decided_by,
                        proposal.decided_at,
                        proposal.rationale,
                    ),
                )

    def list_proposals(
        self,
        *,
        status: str | None = None,
        tool_name: str | None = None,
        limit: int = 100,
    ) -> list[RsiProposal]:
        capped = max(1, min(1000, int(limit)))
        with self._lock:
            if self._db_path is None:
                items = [
                    p
                    for p in self._mem_proposals.values()
                    if (status is None or p.status == status)
                    and (tool_name is None or p.tool_name == tool_name)
                ]
                items.sort(key=lambda p: (p.updated_at, p.created_at), reverse=True)
                return items[:capped]

            if not self._has_existing_db():
                return []

            clauses: list[str] = []
            params: list[Any] = []
            if status is not None:
                clauses.append("status = ?")
                params.append(status)
            if tool_name is not None:
                clauses.append("tool_name = ?")
                params.append(tool_name)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(capped)
            with self._tx() as conn:
                rows = conn.execute(
                    f"SELECT * FROM rsi_proposals {where_sql} "
                    "ORDER BY updated_at DESC, created_at DESC LIMIT ?",
                    params,
                ).fetchall()
            return [self._row_to_proposal(r) for r in rows]

    # ------------------------------------------------------------------
    # Audit log operations
    # ------------------------------------------------------------------

    def append_audit(
        self,
        *,
        proposal_id: str,
        action: str,
        actor: str,
        rationale: str = "",
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entry = {
            "audit_id": f"aud-{uuid4().hex[:12]}",
            "proposal_id": proposal_id,
            "action": action,
            "actor": actor,
            "rationale": redact_text(rationale, max_len=300),
            "created_at": now_iso(),
            "details": dict(details or {}),
        }
        with self._lock:
            if self._db_path is None:
                self._mem_audits.append(entry)
                if len(self._mem_audits) > 2000:
                    del self._mem_audits[:-2000]
                return dict(entry)

            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO rsi_audit_log (
                        audit_id, proposal_id, action, actor, rationale, created_at, details_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry["audit_id"],
                        entry["proposal_id"],
                        entry["action"],
                        entry["actor"],
                        entry["rationale"],
                        entry["created_at"],
                        json.dumps(entry["details"], ensure_ascii=False, default=str),
                    ),
                )
            return dict(entry)

    def list_audit_log(
        self,
        *,
        proposal_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        capped = max(1, min(500, int(limit)))
        with self._lock:
            if self._db_path is None:
                items = [
                    dict(a)
                    for a in reversed(self._mem_audits)
                    if proposal_id is None or a["proposal_id"] == proposal_id
                ]
                return items[:capped]

            if not self._has_existing_db():
                return []

            if proposal_id is not None:
                sql = (
                    "SELECT * FROM rsi_audit_log WHERE proposal_id = ? " "ORDER BY seq DESC LIMIT ?"
                )
                params: list[Any] = [proposal_id, capped]
            else:
                sql = "SELECT * FROM rsi_audit_log ORDER BY seq DESC LIMIT ?"
                params = [capped]
            with self._tx() as conn:
                rows = conn.execute(sql, params).fetchall()
            return [
                {
                    "audit_id": str(r["audit_id"]),
                    "proposal_id": str(r["proposal_id"]),
                    "action": str(r["action"]),
                    "actor": str(r["actor"]),
                    "rationale": str(r["rationale"]),
                    "created_at": str(r["created_at"]),
                    "details": json.loads(str(r["details_json"])),
                }
                for r in rows
            ]


__all__ = ["MAX_TELEMETRY_ROWS", "RsiStore"]
