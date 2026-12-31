"""Intake batches persistence and commit workflow mixin for LogicStore."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from ...store import StoreError
from ..models import normalize_logic_symbol
from .schema import _dumps, _facade, make_entity_id


class IntakeMixin:
    """Intake batch CRUD, deduplication lookups, and transactional commit."""

    def save_intake_batch(
        self,
        batch: dict[str, Any],
        *,
        source_type: str = "sellside",
        has_l0_mismatch: bool = False,
    ) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        bid = batch.get("id") or f"inb_{uuid4().hex[:16]}"
        with self.write_tx() as conn:
            source_id = batch.get("source_id")
            if not source_id and batch.get("source_label"):
                source_id = self._upsert_source_in_tx(
                    conn,
                    batch["source_label"],
                    source_type=source_type,
                    default_tier=batch.get("evidence_tier", "L2"),
                    inc_intakes=1,
                    inc_mismatches=1 if has_l0_mismatch else 0,
                )
            conn.execute(
                """
                INSERT INTO logic_intake_batches (
                    id, parent_batch_id, title, input_type, original_filename, content_sha256,
                    source_id, source_label, evidence_tier, doc_date, target_theme_slug,
                    target_symbol, raw_excerpt, parse_meta_json, separation_json,
                    l0_crosscheck_json, version_diff_json, detected_conflicts_json,
                    proposed_items_json, review_status, committed_refs_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bid,
                    batch.get("parent_batch_id"),
                    batch["title"],
                    batch["input_type"],
                    batch.get("original_filename", ""),
                    batch["content_sha256"],
                    source_id,
                    batch.get("source_label", ""),
                    batch.get("evidence_tier", "L2"),
                    batch.get("doc_date"),
                    batch.get("target_theme_slug"),
                    batch.get("target_symbol"),
                    batch.get("raw_excerpt", ""),
                    _dumps(batch.get("parse_meta", {})),
                    _dumps(batch.get("separation", {})),
                    _dumps(batch.get("l0_crosscheck", [])),
                    _dumps(batch.get("version_diff", {})),
                    _dumps(batch.get("detected_conflicts", [])),
                    _dumps(batch.get("proposed_items", [])),
                    batch.get("review_status", "pending"),
                    _dumps(batch.get("committed_refs", {})),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM logic_intake_batches WHERE id = ?", (bid,)).fetchone()
            return self._serialize_intake(row, conn)

    def get_intake_batch(self, batch_id: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if row is None:
                return None
            item = self._serialize_intake(row, conn)
            if item["input_type"] == "zip_parent":
                children = conn.execute(
                    "SELECT * FROM logic_intake_batches WHERE parent_batch_id = ? ORDER BY created_at ASC",
                    (batch_id,),
                ).fetchall()
                item["children"] = [self._serialize_intake(c, conn) for c in children]
            return item

    def list_intake_batches(
        self,
        *,
        review_status: str | None = None,
        target_symbol: str | None = None,
        target_theme_slug: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["input_type != 'zip_parent' OR parent_batch_id IS NULL"]
            params: list[Any] = []
            if review_status:
                clauses.append("review_status = ?")
                params.append(review_status)
            if target_symbol:
                clauses.append("target_symbol = ?")
                params.append(normalize_logic_symbol(target_symbol))
            if target_theme_slug:
                clauses.append("target_theme_slug = ?")
                params.append(target_theme_slug)
            params.append(max(1, min(int(limit), 200)))
            rows = conn.execute(
                f"SELECT * FROM logic_intake_batches WHERE {' AND '.join(clauses)} ORDER BY COALESCE(doc_date, created_at) DESC, created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._serialize_intake(r, conn) for r in rows]

    def find_intake_by_sha256(self, content_sha256: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE content_sha256 = ? ORDER BY created_at DESC LIMIT 1",
                (content_sha256,),
            ).fetchone()
            return self._serialize_intake(row, conn) if row else None

    def get_latest_intake_for_symbol(
        self,
        symbol: str,
        *,
        exclude_batch_id: str | None = None,
    ) -> dict[str, Any] | None:
        sym = normalize_logic_symbol(symbol)
        with self.read_conn() as conn:
            if exclude_batch_id:
                row = conn.execute(
                    """
                    SELECT * FROM logic_intake_batches
                    WHERE target_symbol = ? AND id != ? AND review_status != 'discarded'
                    ORDER BY COALESCE(doc_date, substr(created_at, 1, 10)) DESC, created_at DESC
                    LIMIT 1
                    """,
                    (sym, exclude_batch_id),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM logic_intake_batches
                    WHERE target_symbol = ? AND review_status != 'discarded'
                    ORDER BY COALESCE(doc_date, substr(created_at, 1, 10)) DESC, created_at DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
            return self._serialize_intake(row, conn) if row else None

    def update_intake_proposed_items(
        self,
        batch_id: str,
        proposed_items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT id FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if row is None:
                raise StoreError("拆解批次不存在", "logic_intake_not_found", 404)
            conn.execute(
                "UPDATE logic_intake_batches SET proposed_items_json = ?, updated_at = ? WHERE id = ?",
                (_dumps(proposed_items), now, batch_id),
            )
            updated = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            return self._serialize_intake(updated, conn)

    def commit_intake_batch(
        self,
        batch_id: str,
        *,
        items: list[dict[str, Any]],
        target_theme_slug: str | None = None,
        target_symbol: str | None = None,
        target_name: str | None = None,
        source_label: str | None = None,
        source_type: str = "sellside",
        evidence_tier: str | None = None,
        doc_date: str | None = None,
        discard: bool = False,
    ) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if row is None:
                raise StoreError("拆解批次不存在", "logic_intake_not_found", 404)
            if discard:
                conn.execute(
                    "UPDATE logic_intake_batches SET review_status = 'discarded', updated_at = ? WHERE id = ?",
                    (now, batch_id),
                )
                updated = conn.execute(
                    "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
                ).fetchone()
                return self._serialize_intake(updated, conn)

            eff_theme = target_theme_slug or row["target_theme_slug"]
            if eff_theme:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (eff_theme,)
                ).fetchone()
                if not t_ok:
                    eff_theme = None

            eff_symbol = target_symbol or row["target_symbol"]
            eff_source = source_label if source_label is not None else row["source_label"]
            eff_tier = evidence_tier or row["evidence_tier"] or "L2"
            eff_doc_date = doc_date or row["doc_date"]
            source_id = row["source_id"]
            if eff_source:
                source_id = self._upsert_source_in_tx(
                    conn,
                    eff_source,
                    source_type=source_type,
                    default_tier=eff_tier,
                )

            entity_id: str | None = None
            created_entity_ids: list[str] = []
            created_claim_ids: list[str] = []
            created_event_ids: list[str] = []

            if eff_symbol:
                sym = normalize_logic_symbol(eff_symbol)
                ent_row = conn.execute(
                    "SELECT * FROM logic_entities WHERE symbol = ?", (sym,)
                ).fetchone()
                if ent_row is None:
                    entity_id = make_entity_id(sym)
                    conn.execute(
                        """
                        INSERT INTO logic_entities (
                            id, symbol, name, primary_theme_slug, secondary_themes_json,
                            lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                            forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                            seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', NULL, 0, 1, ?, ?)
                        """,
                        (entity_id, sym, target_name or sym, eff_theme, now, now),
                    )
                    created_entity_ids.append(entity_id)
                else:
                    entity_id = str(ent_row["id"])
                    if eff_theme and not ent_row["primary_theme_slug"]:
                        conn.execute(
                            "UPDATE logic_entities SET primary_theme_slug = ?, revision = revision + 1, updated_at = ? WHERE id = ?",
                            (eff_theme, now, entity_id),
                        )

            for item in items:
                if not item.get("checked", True):
                    continue
                item_type = item.get("item_type", "claim")
                if item_type == "event_window":
                    ev_id = f"evt_{uuid4().hex[:16]}"
                    ev_date = (
                        item.get("event_date")
                        or item.get("verify_deadline")
                        or eff_doc_date
                        or now[:10]
                    )
                    conn.execute(
                        """
                        INSERT INTO logic_event_windows (
                            id, title, event_date, theme_slug, symbol, severity, category,
                            summary, source_batch_id, status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'upcoming', ?, ?)
                        """,
                        (
                            ev_id,
                            item["title"],
                            ev_date,
                            eff_theme,
                            eff_symbol,
                            item.get("severity", "medium"),
                            item.get("event_category", "catalyst"),
                            item.get("body", ""),
                            batch_id,
                            now,
                            now,
                        ),
                    )
                    created_event_ids.append(ev_id)
                elif item_type == "entity_update" and entity_id:
                    set_bits: list[str] = ["revision = revision + 1", "updated_at = ?"]
                    u_params: list[Any] = [now]
                    if item.get("verdict_tier"):
                        set_bits.append("verdict_tier = ?")
                        u_params.append(item["verdict_tier"])
                    if item.get("lifecycle_stage"):
                        set_bits.append("lifecycle_stage = ?")
                        u_params.append(item["lifecycle_stage"])
                    u_params.append(entity_id)
                    conn.execute(
                        f"UPDATE logic_entities SET {', '.join(set_bits)} WHERE id = ?",
                        u_params,
                    )
                else:
                    t_kind = item.get("target_kind") or ("entity" if entity_id else "theme")
                    t_id = item.get("target_id")
                    if not t_id:
                        if t_kind == "entity" and entity_id:
                            t_id = entity_id
                        elif eff_theme:
                            t_kind = "theme"
                            t_id = eff_theme
                        elif entity_id:
                            t_kind = "entity"
                            t_id = entity_id
                        else:
                            continue
                    # Resolve symbol passed as target_id to entity_id if needed
                    if t_kind == "entity" and not t_id.startswith("ent_"):
                        found_ent = self._find_entity_row(conn, t_id)
                        if found_ent is not None:
                            t_id = str(found_ent["id"])
                        else:
                            try:
                                norm_s = normalize_logic_symbol(t_id)
                                new_eid = make_entity_id(norm_s)
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO logic_entities (
                                        id, symbol, name, primary_theme_slug, secondary_themes_json,
                                        lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                                        forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                                        seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                                        created_at, updated_at
                                    ) VALUES (?, ?, ?, ?, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', NULL, 0, 1, ?, ?)
                                    """,
                                    (new_eid, norm_s, norm_s, eff_theme, now, now),
                                )
                                t_id = new_eid
                                created_entity_ids.append(new_eid)
                            except ValueError:
                                pass

                    created_claim = self._insert_claim_in_tx(
                        conn,
                        {
                            "target_kind": t_kind,
                            "target_id": t_id,
                            "theme_node_id": item.get("theme_node_id"),
                            "claim_kind": item.get("claim_kind", "thesis"),
                            "evidence_tier": item.get("evidence_tier") or eff_tier,
                            "stance": item.get("stance", "neutral"),
                            "title": item["title"],
                            "body": item.get("body", ""),
                            "verify_metric": item.get("verify_metric", ""),
                            "verify_deadline": item.get("verify_deadline"),
                            "metrics_snapshot": item.get("metrics_snapshot", {}),
                            "source_id": source_id,
                            "source_label": eff_source,
                            "source_date": eff_doc_date,
                            "intake_batch_id": batch_id,
                        },
                    )
                    created_claim_ids.append(created_claim["id"])

            committed_refs = {
                "theme_slug": eff_theme,
                "entity_id": entity_id,
                "created_entity_ids": created_entity_ids,
                "claim_ids": created_claim_ids,
                "event_ids": created_event_ids,
            }
            conn.execute(
                """
                UPDATE logic_intake_batches
                SET review_status = 'committed',
                    target_theme_slug = ?,
                    target_symbol = ?,
                    source_id = ?,
                    source_label = ?,
                    evidence_tier = ?,
                    doc_date = ?,
                    proposed_items_json = ?,
                    committed_refs_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    eff_theme,
                    eff_symbol,
                    source_id,
                    eff_source,
                    eff_tier,
                    eff_doc_date,
                    _dumps(items),
                    _dumps(committed_refs),
                    now,
                    batch_id,
                ),
            )
            updated = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            return self._serialize_intake(updated, conn)
