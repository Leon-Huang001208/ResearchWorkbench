"""Event windows, radar snapshots, and cockpit journal link attribution mixin."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from ...store import StoreError
from ..models import normalize_logic_symbol
from .schema import _dumps, _facade, _loads


class EventsRadarJournalMixin:
    """Event windows CRUD, radar snapshot ring buffer, and journal attribution links."""

    # ---------- Event Windows ----------

    def list_events(
        self,
        *,
        theme_slug: str | None = None,
        symbol: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if theme_slug:
                clauses.append("theme_slug = ?")
                params.append(theme_slug)
            if symbol:
                clauses.append("symbol = ?")
                params.append(normalize_logic_symbol(symbol))
            if status:
                clauses.append("status = ?")
                params.append(status)
            rows = conn.execute(
                f"SELECT * FROM logic_event_windows WHERE {' AND '.join(clauses)} ORDER BY event_date ASC, created_at DESC",
                params,
            ).fetchall()
            return [self._serialize_event(r) for r in rows]

    def create_event(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        ev_id = f"evt_{uuid4().hex[:16]}"
        with self.write_tx() as conn:
            theme_slug = data.get("theme_slug")
            if theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (theme_slug,)
                ).fetchone()
                if not t_ok:
                    raise StoreError("关联主线不存在", "logic_theme_not_found", 404)
            conn.execute(
                """
                INSERT INTO logic_event_windows (
                    id, title, event_date, theme_slug, symbol, severity, category,
                    summary, source_batch_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev_id,
                    data["title"],
                    data["event_date"],
                    theme_slug,
                    data.get("symbol"),
                    data.get("severity", "medium"),
                    data.get("category", "catalyst"),
                    data.get("summary", ""),
                    data.get("source_batch_id"),
                    data.get("status", "upcoming"),
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM logic_event_windows WHERE id = ?", (ev_id,)
            ).fetchone()
            return self._serialize_event(row)

    def update_event(self, event_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM logic_event_windows WHERE id = ?", (event_id,)
            ).fetchone()
            if row is None:
                raise StoreError("硬事件不存在", "logic_event_not_found", 404)
            if updates.get("theme_slug"):
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (updates["theme_slug"],)
                ).fetchone()
                if not t_ok:
                    raise StoreError("关联主线不存在", "logic_theme_not_found", 404)
            set_clauses = ["updated_at = ?"]
            params: list[Any] = [now]
            for key in (
                "title",
                "event_date",
                "theme_slug",
                "symbol",
                "severity",
                "category",
                "summary",
                "status",
            ):
                if key in updates and updates[key] is not None:
                    set_clauses.append(f"{key} = ?")
                    params.append(updates[key])
            params.append(event_id)
            conn.execute(
                f"UPDATE logic_event_windows SET {', '.join(set_clauses)} WHERE id = ?",
                params,
            )
            updated = conn.execute(
                "SELECT * FROM logic_event_windows WHERE id = ?", (event_id,)
            ).fetchone()
            return self._serialize_event(updated)

    # ---------- Radar Snapshots ----------

    def save_radar_snapshot(
        self,
        payload: dict[str, Any],
        *,
        computed_at: str | None = None,
    ) -> dict[str, Any]:
        ts = computed_at or _facade().utc_now_iso()
        snap_id = f"rad_ordinary_{uuid4().hex[:16]}"
        to_store = {**payload, "snapshot_id": snap_id, "computed_at": ts}
        with self.write_tx() as conn:
            conn.execute(
                """
                INSERT INTO logic_radar_snapshots (id, computed_at, payload_json)
                VALUES (?, ?, ?)
                """,
                (snap_id, ts, _dumps(to_store)),
            )
            # Keep at most 30 recent snapshots to keep WAL DB compact
            conn.execute("""
                DELETE FROM logic_radar_snapshots
                WHERE id NOT IN (
                    SELECT id FROM logic_radar_snapshots
                    ORDER BY computed_at DESC, rowid DESC
                    LIMIT 30
                )
                """)
        return {"id": snap_id, "computed_at": ts, "payload": to_store}

    def get_latest_radar_snapshot(self) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute("""
                SELECT id, computed_at, payload_json
                FROM logic_radar_snapshots
                WHERE id GLOB 'rad_ordinary_*' OR NOT EXISTS (SELECT 1 FROM legacy_promotions)
                ORDER BY computed_at DESC, rowid DESC
                LIMIT 1
                """).fetchone()
            if row is None:
                return None
            parsed = _loads(row["payload_json"], {})
            if not isinstance(parsed, dict):
                parsed = {}
            parsed["snapshot_id"] = str(row["id"])
            parsed["computed_at"] = str(row["computed_at"])
            return {
                "id": str(row["id"]),
                "computed_at": str(row["computed_at"]),
                "payload": parsed,
            }

    # ---------- Cockpit Journal Links & Attribution ----------

    def upsert_journal_link(self, data: dict[str, Any]) -> dict[str, Any]:
        st = _facade()
        now = st.utc_now_iso()
        entry_id = str(data["entry_id"]).strip()
        sym = normalize_logic_symbol(data["symbol"])
        theme_slug = data.get("theme_slug")
        entity_id = data.get("entity_id")
        claim_id = data.get("claim_id")
        source_id = data.get("source_id")
        stock_ret = data.get("stock_return_pct")
        sector_beta = data.get("sector_beta_pct")
        alpha_ret = data.get("alpha_return_pct")
        if alpha_ret is None and stock_ret is not None and sector_beta is not None:
            alpha_ret = round(float(stock_ret) - float(sector_beta), 2)
        computed_at = now if alpha_ret is not None else None

        with self.write_tx() as conn:
            if entity_id:
                ent_row = self._find_entity_row(conn, entity_id)
                if ent_row is not None:
                    entity_id = str(ent_row["id"])
                    if not theme_slug and ent_row["primary_theme_slug"]:
                        theme_slug = str(ent_row["primary_theme_slug"])
            else:
                ent_row = conn.execute(
                    "SELECT id, primary_theme_slug FROM logic_entities WHERE symbol = ?",
                    (sym,),
                ).fetchone()
                if ent_row is not None:
                    entity_id = str(ent_row["id"])
                    if not theme_slug and ent_row["primary_theme_slug"]:
                        theme_slug = str(ent_row["primary_theme_slug"])

            if theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (theme_slug,)
                ).fetchone()
                if not t_ok:
                    theme_slug = None

            if claim_id and (
                claim_id.startswith("asset_")
                or conn.execute("SELECT 1 FROM protected_claims WHERE id=?", (claim_id,)).fetchone()
            ):
                st.adjudication.deny()
            if claim_id and not source_id:
                c_row = conn.execute(
                    "SELECT source_id FROM ordinary_claims WHERE id = ?", (claim_id,)
                ).fetchone()
                if c_row and c_row["source_id"]:
                    source_id = str(c_row["source_id"])

            existing = conn.execute(
                "SELECT * FROM logic_journal_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            if source_id and (
                source_id.startswith("asset_")
                or conn.execute(
                    "SELECT 1 FROM protected_sources WHERE id=?", (source_id,)
                ).fetchone()
            ):
                st.adjudication.deny()
            if (
                existing
                and not conn.execute(
                    "SELECT 1 FROM ordinary_links WHERE entry_id=?", (entry_id,)
                ).fetchone()
            ):
                st.adjudication.deny()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO logic_journal_links (
                        entry_id, symbol, theme_slug, entity_id, claim_id, source_id,
                        stock_return_pct, sector_beta_pct, alpha_return_pct,
                        computed_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry_id,
                        sym,
                        theme_slug,
                        entity_id,
                        claim_id,
                        source_id,
                        stock_ret,
                        sector_beta,
                        alpha_ret,
                        computed_at,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE logic_journal_links
                    SET symbol = ?,
                        theme_slug = ?,
                        entity_id = ?,
                        claim_id = ?,
                        source_id = ?,
                        stock_return_pct = COALESCE(?, stock_return_pct),
                        sector_beta_pct = COALESCE(?, sector_beta_pct),
                        alpha_return_pct = COALESCE(?, alpha_return_pct),
                        computed_at = COALESCE(?, computed_at),
                        updated_at = ?
                    WHERE entry_id = ?
                    """,
                    (
                        sym,
                        theme_slug if theme_slug is not None else existing["theme_slug"],
                        entity_id if entity_id is not None else existing["entity_id"],
                        claim_id if claim_id is not None else existing["claim_id"],
                        source_id if source_id is not None else existing["source_id"],
                        stock_ret,
                        sector_beta,
                        alpha_ret,
                        computed_at,
                        now,
                        entry_id,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM logic_journal_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            return self._serialize_journal_link(row)

    def list_journal_links(
        self,
        *,
        symbol: str | None = None,
        entity_id: str | None = None,
        theme_slug: str | None = None,
        entry_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if symbol:
                clauses.append("symbol = ?")
                params.append(normalize_logic_symbol(symbol))
            if entity_id:
                clauses.append("entity_id = ?")
                params.append(entity_id)
            if theme_slug:
                clauses.append("theme_slug = ?")
                params.append(theme_slug)
            if entry_ids is not None:
                if not entry_ids:
                    return []
                placeholders = ",".join("?" for _ in entry_ids)
                clauses.append(f"entry_id IN ({placeholders})")
                params.extend(entry_ids)
            rows = conn.execute(
                f"SELECT * FROM ordinary_links WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            return [self._serialize_journal_link(r) for r in rows]

    def update_journal_link_attribution(
        self,
        entry_id: str,
        *,
        stock_return_pct: float | None,
        sector_beta_pct: float | None,
        alpha_return_pct: float | None,
        computed_at: str | None = None,
    ) -> dict[str, Any] | None:
        now = _facade().utc_now_iso()
        ts = computed_at or now
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT entry_id FROM ordinary_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                """
                UPDATE logic_journal_links
                SET stock_return_pct = ?,
                    sector_beta_pct = ?,
                    alpha_return_pct = ?,
                    computed_at = ?,
                    updated_at = ?
                WHERE entry_id = ?
                """,
                (stock_return_pct, sector_beta_pct, alpha_return_pct, ts, now, entry_id),
            )
            updated = conn.execute(
                "SELECT * FROM logic_journal_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            return self._serialize_journal_link(updated)
