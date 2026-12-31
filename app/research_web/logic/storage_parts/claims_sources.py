"""Claims, conflict detection, and source credit ledger mixin for LogicStore."""

from __future__ import annotations

import sqlite3
import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from ...store import StoreError
from .schema import _dumps, _facade, _loads


class ClaimsSourcesMixin:
    """Source credit ledger and claim creation, update, adjudication, and conflict queries."""

    # ---------- Sources Credits ----------

    def _upsert_source_in_tx(
        self,
        conn: sqlite3.Connection,
        name: str,
        *,
        source_type: str = "sellside",
        default_tier: str = "L2",
        inc_intakes: int = 0,
        inc_mismatches: int = 0,
        inc_supported: int = 0,
        inc_refuted: int = 0,
    ) -> str | None:
        cleaned = str(name or "").strip()
        if not cleaned:
            return None
        now = _facade().utc_now_iso()
        row = conn.execute(
            "SELECT * FROM logic_source_credits WHERE name = ?", (cleaned,)
        ).fetchone()
        if row is None:
            sid = f"src_{uuid4().hex[:16]}"
            conn.execute(
                """
                INSERT INTO logic_source_credits (
                    id, name, source_type, default_tier, total_intakes,
                    l0_mismatch_count, claims_supported, claims_refuted,
                    avg_alpha_60d_pct, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, '', ?, ?)
                """,
                (
                    sid,
                    cleaned,
                    source_type,
                    default_tier,
                    max(0, inc_intakes),
                    max(0, inc_mismatches),
                    max(0, inc_supported),
                    max(0, inc_refuted),
                    now,
                    now,
                ),
            )
            return sid
        sid = str(row["id"])
        if any((inc_intakes, inc_mismatches, inc_supported, inc_refuted)):
            conn.execute(
                """
                UPDATE logic_source_credits
                SET total_intakes = MAX(0, total_intakes + ?),
                    l0_mismatch_count = MAX(0, l0_mismatch_count + ?),
                    claims_supported = MAX(0, claims_supported + ?),
                    claims_refuted = MAX(0, claims_refuted + ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (inc_intakes, inc_mismatches, inc_supported, inc_refuted, now, sid),
            )
        return sid

    def list_sources(self) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM logic_source_credits WHERE id NOT IN (SELECT id FROM protected_sources) ORDER BY total_intakes DESC, claims_supported DESC, name ASC"
            ).fetchall()
            return [self._serialize_source(r) for r in rows]

    def update_source_credit_metrics(
        self,
        source_id: str,
        *,
        avg_alpha_60d_pct: float | None = None,
        claims_supported: int | None = None,
        claims_refuted: int | None = None,
    ) -> None:
        now = _facade().utc_now_iso()
        with self.write_tx() as conn:
            set_clauses = ["avg_alpha_60d_pct = ?", "updated_at = ?"]
            params: list[Any] = [avg_alpha_60d_pct, now]
            if claims_supported is not None:
                set_clauses.append("claims_supported = ?")
                params.append(max(0, int(claims_supported)))
            if claims_refuted is not None:
                set_clauses.append("claims_refuted = ?")
                params.append(max(0, int(claims_refuted)))
            params.append(source_id)
            conn.execute(
                f"UPDATE logic_source_credits SET {', '.join(set_clauses)} WHERE id = ?",
                params,
            )

    # ---------- Claims & Conflict Detection ----------

    def _insert_claim_in_tx(
        self,
        conn: sqlite3.Connection,
        data: dict[str, Any],
        *,
        promotion=None,
    ) -> dict[str, Any]:
        st = _facade()
        now = st.utc_now_iso()
        snapshot = dict(data.get("metrics_snapshot") or {})
        for key in ("_promotion", "_condition", st.adjudication.STATE_KEY):
            snapshot.pop(key, None)
        if promotion:
            snapshot["_promotion"] = promotion
        claim_id = data.get("id") or f"clm_{uuid4().hex[:16]}"
        if not promotion and claim_id.startswith("asset_"):
            st.adjudication.deny()
        target_kind = data["target_kind"]
        target_id = data["target_id"]
        stance = data.get("stance", "neutral")
        if "_discovery" in (data.get("metrics_snapshot") or {}) and not claim_id.startswith(
            "intel_"
        ):
            raise StoreError("情报来源须由待办生成", "discovery_claim_reserved", 422)

        source_id = data.get("source_id")
        if not promotion and not source_id and data.get("source_label"):
            source_id = self._upsert_source_in_tx(
                conn,
                data["source_label"],
                source_type=data.get("source_type", "sellside"),
                default_tier=data.get("evidence_tier", "L2"),
            )

        conflict_group_id = data.get("conflict_group_id")
        if (
            conflict_group_id
            and conn.execute(
                "SELECT 1 FROM protected_claims WHERE conflict_group_id=?", (conflict_group_id,)
            ).fetchone()
        ):
            st.adjudication.deny()
        if not promotion and stance in {"bullish", "bearish"} and not conflict_group_id:
            opposite = "bearish" if stance == "bullish" else "bullish"
            peers = conn.execute(
                """
                SELECT id, conflict_group_id, created_at, source_date
                FROM ordinary_claims
                WHERE target_kind = ? AND target_id = ?
                  AND stance = ? AND status IN ('open', 'overdue')
                  AND mixed_group = 0 AND conflict_resolved = 0
                ORDER BY created_at DESC
                LIMIT 10
                """,
                (target_kind, target_id, opposite),
            ).fetchall()
            if peers:
                existing_gid = next(
                    (str(p["conflict_group_id"]) for p in peers if p["conflict_group_id"]),
                    None,
                )
                conflict_group_id = existing_gid or f"cfg_{uuid4().hex[:12]}"
                for p in peers:
                    if not p["conflict_group_id"]:
                        conn.execute(
                            "UPDATE logic_claims SET conflict_group_id = ?, updated_at = ? WHERE id = ? AND COALESCE(conflict_group_id, '') = ''",
                            (conflict_group_id, now, p["id"]),
                        )

        conn.execute(
            """
            INSERT INTO logic_claims (
                id, target_kind, target_id, theme_node_id, claim_kind, evidence_tier,
                stance, title, body, verify_metric, verify_deadline, status, status_reason,
                metrics_snapshot_json, source_id, source_label, source_date, intake_batch_id,
                conflict_group_id, conflict_resolved, resolution_note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', ?, ?)
            """,
            (
                claim_id,
                target_kind,
                target_id,
                data.get("theme_node_id"),
                data.get("claim_kind", "thesis"),
                data.get("evidence_tier", "L2"),
                stance,
                data["title"],
                data.get("body", ""),
                data.get("verify_metric", ""),
                data.get("verify_deadline"),
                data.get("status", "open"),
                data.get("status_reason", ""),
                _dumps(snapshot),
                source_id,
                data.get("source_label", ""),
                data.get("source_date"),
                data.get("intake_batch_id"),
                conflict_group_id,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM logic_claims WHERE id = ?", (claim_id,)).fetchone()
        return self._serialize_claim(row)

    def create_claim(self, data: dict[str, Any]) -> dict[str, Any]:
        with self.write_tx() as conn:
            return self._insert_claim_in_tx(conn, data)

    def condition_target(self, claim_id):
        st = _facade()
        with st.condition_guard(self._account, claim_id) as validate, self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM ordinary_claims WHERE id=? AND target_kind='entity'",
                (claim_id,),
            ).fetchone()
            if row and validate:
                validate(_loads(row["metrics_snapshot_json"], {}))
            return (
                (row["target_id"], st.adjudication.version(self._serialize_claim(row)))
                if row
                else None
            )

    def update_claim(
        self,
        claim_id: str,
        updates: dict[str, Any],
        *,
        observed=None,
        review=None,
        observation_version=None,
    ) -> dict[str, Any]:
        st = _facade()
        checking = observed is not None or review is not None
        with (
            st.condition_guard(self._account, claim_id if checking else "") as validate,
            self.write_tx() as conn,
        ):
            row = conn.execute("SELECT * FROM ordinary_claims WHERE id = ?", (claim_id,)).fetchone()
            if row is None:
                raise StoreError("命题不存在", "logic_claim_not_found", 404)
            archive = review is not None and review.decision == "archive_invalid"
            if validate:
                try:
                    validate(_loads(row["metrics_snapshot_json"], {}))
                except StoreError as exc:
                    if not archive or exc.code not in (
                        "discovery_claim_denied",
                        "discovery_claim_conflict",
                    ):
                        raise
                else:
                    if archive:
                        raise StoreError("当前情报关联仍有效", "logic_review_conflict", 409)
            elif archive:
                raise StoreError("仅可归档失效情报观察", "logic_review_conflict", 409)
            if observed is not None and (observation_version is not None or validate):
                current = self._serialize_claim(row)
                if observation_version != st.adjudication.version(current):
                    state = current.get("condition") or {}
                    if not state.get("invalidated") and state.get("observation") == observed:
                        return current
                    raise StoreError("取数期间主张已变化，请重新检查", "logic_review_conflict", 409)
            if row["mixed_group"] and {"resolution_note", "conflict_resolved"}.intersection(
                updates
            ):
                raise StoreError("历史混组裁决不可修改", "logic_legacy_conflict", 409)
            return self._update_claim_in_tx(conn, row, updates, observed=observed, review=review)

    def _update_claim_in_tx(
        self, conn, row, updates, *, observed=None, review=None, promoted=False
    ):
        st = _facade()
        claim_id = row["id"]
        now = st.utc_now_iso()
        claim = self._serialize_claim(row)
        if observed is not None or review is not None:
            updates = st.adjudication.transition(claim, observed, review, now)
            if updates is None:
                return claim
            conn.execute(
                "UPDATE logic_claims SET metrics_snapshot_json=? WHERE id=?",
                (_dumps(claim["metrics_snapshot"]), claim_id),
            )
        elif claim.get("needs_review") and set(updates).intersection(
            {"status", "status_reason", "body", "title", "stance", "verify_metric"}
        ):
            raise StoreError("请先裁决待复核条件", "logic_review_required", 409)
        prev_status = str(row["status"])
        new_status = updates.get("status") or prev_status

        set_clauses: list[str] = ["updated_at = ?"]
        params: list[Any] = [now]
        for key in (
            "status",
            "status_reason",
            "evidence_tier",
            "stance",
            "title",
            "body",
            "verify_metric",
            "verify_deadline",
            "resolution_note",
        ):
            if key in updates and updates[key] is not None:
                set_clauses.append(f"{key} = ?")
                params.append(updates[key])
        if "conflict_resolved" in updates and updates["conflict_resolved"] is not None:
            set_clauses.append("conflict_resolved = ?")
            params.append(1 if updates["conflict_resolved"] else 0)
        params.append(claim_id)
        conn.execute(
            f"UPDATE logic_claims SET {', '.join(set_clauses)} WHERE id = ?",
            params,
        )

        # Resolve entire conflict group if requested
        if (
            updates.get("conflict_resolved") is True
            and updates.get("resolve_group", True)
            and row["conflict_group_id"]
        ):
            note = updates.get("resolution_note") or row["resolution_note"] or ""
            conn.execute(
                """
                UPDATE logic_claims
                SET conflict_resolved = 1,
                    resolution_note = CASE WHEN resolution_note = '' THEN ? ELSE resolution_note END,
                    updated_at = ?
                WHERE conflict_group_id = ? AND id IN (SELECT id FROM ordinary_claims)
                """,
                (note, now, row["conflict_group_id"]),
            )

        # Update source credits when transitioning into supported/refuted
        if not promoted and new_status != prev_status and (row["source_id"] or row["source_label"]):
            inc_sup = 1 if new_status == "supported" else (-1 if prev_status == "supported" else 0)
            inc_ref = 1 if new_status == "refuted" else (-1 if prev_status == "refuted" else 0)
            if inc_sup or inc_ref:
                if row["source_id"]:
                    conn.execute(
                        """
                        UPDATE logic_source_credits
                        SET claims_supported = MAX(0, claims_supported + ?),
                            claims_refuted = MAX(0, claims_refuted + ?),
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (inc_sup, inc_ref, now, row["source_id"]),
                    )
                elif row["source_label"]:
                    self._upsert_source_in_tx(
                        conn,
                        row["source_label"],
                        inc_supported=max(0, inc_sup),
                        inc_refuted=max(0, inc_ref),
                    )

        table = "logic_claims" if promoted else "ordinary_claims"
        updated = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (claim_id,)).fetchone()
        return self._serialize_claim(updated)

    def list_claims(
        self,
        *,
        target_kind: str | None = None,
        target_id: str | None = None,
        status_in: tuple[str, ...] | None = None,
        unresolved_conflicts_only: bool = False,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if target_kind:
                clauses.append("target_kind = ?")
                params.append(target_kind)
            if target_id:
                clauses.append("target_id = ?")
                params.append(target_id)
            if status_in:
                placeholders = ",".join("?" for _ in status_in)
                clauses.append(f"status IN ({placeholders})")
                params.extend(status_in)
            if unresolved_conflicts_only:
                clauses.append("conflict_group_id IS NOT NULL AND conflict_resolved = 0")
            rows = conn.execute(
                f"SELECT * FROM ordinary_claims WHERE {' AND '.join(clauses)} ORDER BY created_at DESC",
                params,
            ).fetchall()
            return [self._serialize_claim(r) for r in rows]

    def find_opposite_open_claims(
        self,
        *,
        target_kind: str,
        target_id: str,
        stance: str,
        within_days: int = 45,
    ) -> list[dict[str, Any]]:
        if stance not in {"bullish", "bearish"}:
            return []
        opposite = "bearish" if stance == "bullish" else "bullish"
        with self.read_conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM ordinary_claims
                WHERE target_kind = ? AND target_id = ?
                  AND stance = ? AND status IN ('open', 'overdue')
                  AND mixed_group = 0 AND conflict_resolved = 0
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (target_kind, target_id, opposite),
            ).fetchall()
            result: list[dict[str, Any]] = []
            cutoff_ts = time.time() - within_days * 86400
            for r in rows:
                item = self._serialize_claim(r)
                # Keep if source_date or created_at is within 45 days (or undated)
                try:
                    dt_str = (item.get("source_date") or item.get("created_at") or "")[:10]
                    if dt_str and len(dt_str) == 10:
                        ts = datetime.fromisoformat(dt_str).replace(tzinfo=UTC).timestamp()
                        if ts < cutoff_ts:
                            continue
                except ValueError:
                    pass
                result.append(item)
            return result
