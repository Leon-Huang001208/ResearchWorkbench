"""Themes and Entities CRUD mixin for LogicStore."""

from __future__ import annotations

import sqlite3
from typing import Any

from ...store import StoreError
from ..models import normalize_logic_symbol
from .schema import _COMPLIANCE_FIELDS, _dumps, _facade, _loads, make_entity_id


class ThemesEntitiesMixin:
    """Theme and Entity CRUD plus seven-dimension resonance upserts."""

    # ---------- Themes CRUD ----------

    def list_themes(
        self,
        *,
        domain: str | None = None,
        beta_stage: str | None = None,
        q: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if not include_archived:
                clauses.append("archived = 0")
            if domain:
                clauses.append("domain = ?")
                params.append(domain)
            if beta_stage:
                clauses.append("beta_stage = ?")
                params.append(beta_stage)
            if q:
                like = f"%{q.strip()}%"
                clauses.append("(name LIKE ? OR slug LIKE ? OR question LIKE ?)")
                params.extend([like, like, like])
            rows = conn.execute(
                f"SELECT * FROM logic_themes WHERE {' AND '.join(clauses)} ORDER BY CASE origin WHEN 'custom' THEN 0 WHEN 'seed_template' THEN 1 ELSE 2 END, updated_at DESC",
                params,
            ).fetchall()
            return [self._serialize_theme(r) for r in rows]

    def get_theme(self, slug: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (slug.strip().lower(),)
            ).fetchone()
            return self._serialize_theme(row) if row else None

    def create_theme(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        with self.write_tx() as conn:
            existing = conn.execute(
                "SELECT 1 FROM logic_themes WHERE slug = ?", (data["slug"],)
            ).fetchone()
            if existing:
                raise StoreError("主线 slug 已存在", "logic_theme_exists", 409)
            conn.execute(
                """
                INSERT INTO logic_themes (
                    slug, name, domain, origin, question, beta_stage, beta_note,
                    pricing_power_stage, valuation_anchor, forbidden_anchor,
                    global_anchors_json, sw1_industries_json, chain_json, nodes_json,
                    archived, revision, created_at, updated_at
                ) VALUES (?, ?, ?, 'custom', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)
                """,
                (
                    data["slug"],
                    data["name"],
                    data["domain"],
                    data.get("question", ""),
                    data.get("beta_stage", "watch"),
                    data.get("beta_note", ""),
                    data.get("pricing_power_stage", "unknown"),
                    data.get("valuation_anchor", ""),
                    data.get("forbidden_anchor", ""),
                    _dumps(data.get("global_anchors", [])),
                    _dumps(data.get("sw1_industries", [])),
                    _dumps(data.get("chain", [])),
                    _dumps(data.get("nodes", [])),
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (data["slug"],)
            ).fetchone()
            return self._serialize_theme(row)

    def update_theme(self, slug: str, updates: dict[str, Any]) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        expected_rev = updates.get("expected_revision")
        json_map = {
            "global_anchors": "global_anchors_json",
            "sw1_industries": "sw1_industries_json",
            "chain": "chain_json",
            "nodes": "nodes_json",
        }
        direct_fields = {
            "name",
            "domain",
            "question",
            "beta_stage",
            "beta_note",
            "pricing_power_stage",
            "valuation_anchor",
            "forbidden_anchor",
            "archived",
        }
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (slug.strip().lower(),)
            ).fetchone()
            if row is None:
                raise StoreError("主线不存在", "logic_theme_not_found", 404)
            current_rev = int(row["revision"])
            if expected_rev is not None and current_rev != expected_rev:
                raise StoreError(
                    "主线已被其他操作更新，请刷新后重试",
                    "logic_revision_conflict",
                    409,
                )
            set_clauses: list[str] = ["revision = ?", "updated_at = ?"]
            params: list[Any] = [current_rev + 1, now]
            for key, val in updates.items():
                if key == "expected_revision" or val is None:
                    continue
                if key in direct_fields:
                    set_clauses.append(f"{key} = ?")
                    params.append(int(val) if key == "archived" else val)
                elif key in json_map:
                    set_clauses.append(f"{json_map[key]} = ?")
                    params.append(_dumps(val))
            params.append(row["slug"])
            conn.execute(
                f"UPDATE logic_themes SET {', '.join(set_clauses)} WHERE slug = ?",
                params,
            )
            updated = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (row["slug"],)
            ).fetchone()
            return self._serialize_theme(updated)

    # ---------- Entities CRUD ----------

    def _find_entity_row(self, conn: sqlite3.Connection, id_or_symbol: str) -> sqlite3.Row | None:
        key = id_or_symbol.strip()
        row = conn.execute("SELECT * FROM logic_entities WHERE id = ?", (key,)).fetchone()
        if row is not None:
            return row
        try:
            sym = normalize_logic_symbol(key)
        except ValueError:
            sym = key.upper()
        row = conn.execute("SELECT * FROM logic_entities WHERE symbol = ?", (sym,)).fetchone()
        if row is not None:
            return row
        return conn.execute(
            "SELECT * FROM logic_entities WHERE legacy_dossier_id = ?", (key,)
        ).fetchone()

    def get_entity(self, id_or_symbol: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = self._find_entity_row(conn, id_or_symbol)
            return self._serialize_entity(row, self._legacy_targets(conn)) if row else None

    def list_entities(
        self,
        *,
        stage: str | None = None,
        theme: str | None = None,
        verdict: str | None = None,
        q: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if not include_archived:
                clauses.append("archived = 0")
            if stage:
                if stage == "watchlist":
                    clauses.append(
                        "lifecycle_stage IN ('watchlist_dormant', 'watchlist_triggered')"
                    )
                else:
                    clauses.append("lifecycle_stage = ?")
                    params.append(stage)
            if theme:
                clauses.append("(primary_theme_slug = ? OR secondary_themes_json LIKE ?)")
                params.extend([theme, f'%"{theme}"%'])
            if verdict:
                clauses.append("verdict_tier = ?")
                params.append(verdict)
            if q:
                like = f"%{q.strip()}%"
                clauses.append("(symbol LIKE ? OR name LIKE ?)")
                params.extend([like, like])
            rows = conn.execute(
                f"SELECT * FROM logic_entities WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            legacy_targets = self._legacy_targets(conn)
            return [self._serialize_entity(r, legacy_targets) for r in rows]

    def create_entity(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        sym = normalize_logic_symbol(data["symbol"])
        ent_id = make_entity_id(sym)
        watchlist_rules = dict(data.get("watchlist_rules") or {})
        stage = data.get("lifecycle_stage", "tracking")
        if stage in {"watchlist_dormant", "watchlist_triggered"}:
            watchlist_rules.setdefault("short_term_only", True)
            if watchlist_rules.get("event_hit") and watchlist_rules.get("volume_hit"):
                stage = "watchlist_triggered"

        with self.write_tx() as conn:
            existing = conn.execute(
                "SELECT id FROM logic_entities WHERE symbol = ?", (sym,)
            ).fetchone()
            if existing:
                raise StoreError("该标的已存在于标的库中", "logic_entity_exists", 409)
            theme_slug = data.get("primary_theme_slug")
            if theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (theme_slug,)
                ).fetchone()
                if not t_ok:
                    raise StoreError("归属主线不存在", "logic_theme_not_found", 404)
            conn.execute(
                """
                INSERT INTO logic_entities (
                    id, symbol, name, primary_theme_slug, secondary_themes_json,
                    lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                    forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                    seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 1, ?, ?)
                """,
                (
                    ent_id,
                    sym,
                    data["name"],
                    theme_slug,
                    _dumps(data.get("secondary_themes", [])),
                    stage,
                    data.get("verdict_tier", "unrated"),
                    _dumps(data.get("business_purity", [])),
                    _dumps(data.get("beta_alpha_rule", {})),
                    _dumps(data.get("forensic_layer2", {})),
                    _dumps(data.get("red_team_questions", [])),
                    _dumps(watchlist_rules),
                    _dumps(data.get("seven_dim_overrides", {})),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM logic_entities WHERE id = ?", (ent_id,)).fetchone()
            return self._serialize_entity(row, self._legacy_targets(conn))

    def ensure_entity(
        self,
        symbol: str,
        *,
        name: str | None = None,
        primary_theme_slug: str | None = None,
        lifecycle_stage: str = "tracking",
    ) -> dict[str, Any]:
        """Idempotently fetch or create an entity by symbol."""
        sym = normalize_logic_symbol(symbol)
        now = _facade().utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute("SELECT * FROM logic_entities WHERE symbol = ?", (sym,)).fetchone()
            if row is not None:
                return self._serialize_entity(row, self._legacy_targets(conn))
            theme_slug = None
            if primary_theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (primary_theme_slug,)
                ).fetchone()
                if t_ok:
                    theme_slug = primary_theme_slug
            ent_id = make_entity_id(sym)
            conn.execute(
                """
                INSERT INTO logic_entities (
                    id, symbol, name, primary_theme_slug, secondary_themes_json,
                    lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                    forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                    seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, '[]', ?, 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', NULL, 0, 1, ?, ?)
                """,
                (ent_id, sym, (name or sym), theme_slug, lifecycle_stage, now, now),
            )
            created = conn.execute(
                "SELECT * FROM logic_entities WHERE id = ?", (ent_id,)
            ).fetchone()
            return self._serialize_entity(created, self._legacy_targets(conn))

    def update_entity(
        self, id_or_symbol: str, updates: dict[str, Any], *, ordinary_scan=False
    ) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        expected_rev = updates.get("expected_revision")
        json_map = {
            "secondary_themes": "secondary_themes_json",
            "business_purity": "business_purity_json",
            "beta_alpha_rule": "beta_alpha_rule_json",
            "forensic_layer2": "forensic_layer2_json",
            "red_team_questions": "red_team_questions_json",
            "watchlist_rules": "watchlist_rules_json",
            "seven_dim_overrides": "seven_dim_overrides_json",
        }
        direct_fields = {
            "name",
            "primary_theme_slug",
            "lifecycle_stage",
            "verdict_tier",
            "archived",
        }
        with self.write_tx() as conn:
            row = self._find_entity_row(conn, id_or_symbol)
            if row is None:
                raise StoreError("标的不存在", "logic_entity_not_found", 404)
            current_rev = int(row["revision"])
            if expected_rev is not None and current_rev != expected_rev:
                raise StoreError(
                    "标的已被其他操作更新，请刷新后重试",
                    "logic_revision_conflict",
                    409,
                )
            merged_updates = dict(updates)
            if row["id"] in self._legacy_targets(conn):
                if ordinary_scan:
                    # The public create/patch models accept objects only, never this array.
                    rule = merged_updates["beta_alpha_rule"]
                    compliance = {k: rule[k] for k in _COMPLIANCE_FIELDS if k in rule}
                    merged_updates["forensic_layer2"] = [
                        "ordinary_scan_v1",
                        merged_updates["forensic_layer2"],
                        compliance,
                    ]
                elif merged_updates.get("forensic_layer2") is not None:
                    raise StoreError("请通过重新扫描更新历史取证", "logic_scan_required", 409)
            if merged_updates.get("primary_theme_slug"):
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?",
                    (merged_updates["primary_theme_slug"],),
                ).fetchone()
                if not t_ok:
                    raise StoreError("归属主线不存在", "logic_theme_not_found", 404)

            # Auto-promote dormant watchlist to triggered when dual triggers both hit
            if (
                "watchlist_rules" in merged_updates
                and merged_updates["watchlist_rules"] is not None
            ):
                wl = dict(merged_updates["watchlist_rules"])
                cur_stage = merged_updates.get("lifecycle_stage") or row["lifecycle_stage"]
                if cur_stage in {"watchlist_dormant", "watchlist_triggered"}:
                    wl.setdefault("short_term_only", True)
                merged_updates["watchlist_rules"] = wl
                if (
                    merged_updates.get("lifecycle_stage") is None
                    and row["lifecycle_stage"] == "watchlist_dormant"
                    and wl.get("event_hit")
                    and wl.get("volume_hit")
                ):
                    merged_updates["lifecycle_stage"] = "watchlist_triggered"

            set_clauses: list[str] = ["revision = ?", "updated_at = ?"]
            params: list[Any] = [current_rev + 1, now]
            for key, val in merged_updates.items():
                if key == "expected_revision":
                    continue
                if val is None and key != "primary_theme_slug":
                    continue
                if key in direct_fields:
                    set_clauses.append(f"{key} = ?")
                    params.append(int(val) if key == "archived" else val)
                elif key in json_map:
                    set_clauses.append(f"{json_map[key]} = ?")
                    params.append(_dumps(val))
            params.append(row["id"])
            conn.execute(
                f"UPDATE logic_entities SET {', '.join(set_clauses)} WHERE id = ?",
                params,
            )
            updated = conn.execute(
                "SELECT * FROM logic_entities WHERE id = ?", (row["id"],)
            ).fetchone()
            return self._serialize_entity(updated, self._legacy_targets(conn))

    def upsert_resonance(
        self,
        id_or_symbol: str,
        overrides: dict[str, Any],
        *,
        name: str | None = None,
        primary_theme_slug: str | None = None,
        expected_revision: int | None = None,
        replace: bool = False,
    ) -> dict[str, Any]:
        now = _facade().utc_now_iso()
        with self.write_tx() as conn:
            row = self._find_entity_row(conn, id_or_symbol)
            if row is None:
                sym = normalize_logic_symbol(id_or_symbol)
                ent_id = make_entity_id(sym)
                theme_slug = None
                if primary_theme_slug:
                    t_ok = conn.execute(
                        "SELECT 1 FROM logic_themes WHERE slug = ?", (primary_theme_slug,)
                    ).fetchone()
                    if t_ok:
                        theme_slug = primary_theme_slug
                conn.execute(
                    """
                    INSERT INTO logic_entities (
                        id, symbol, name, primary_theme_slug, secondary_themes_json,
                        lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                        forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                        seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', ?, NULL, 0, 1, ?, ?)
                    """,
                    (ent_id, sym, name or sym, theme_slug, _dumps(overrides), now, now),
                )
                created = conn.execute(
                    "SELECT * FROM logic_entities WHERE id = ?", (ent_id,)
                ).fetchone()
                return self._serialize_entity(created, self._legacy_targets(conn))

            current_rev = int(row["revision"])
            if expected_revision is not None and current_rev != expected_revision:
                raise StoreError(
                    "标的七维共振已被其他操作修订，请刷新后重试",
                    "logic_revision_conflict",
                    409,
                )
            existing_ov = _loads(row["seven_dim_overrides_json"], {})
            merged = dict(overrides) if replace else {**existing_ov, **overrides}
            conn.execute(
                """
                UPDATE logic_entities
                SET seven_dim_overrides_json = ?, revision = ?, updated_at = ?
                WHERE id = ?
                """,
                (_dumps(merged), current_rev + 1, now, row["id"]),
            )
            updated = conn.execute(
                "SELECT * FROM logic_entities WHERE id = ?", (row["id"],)
            ).fetchone()
            return self._serialize_entity(updated, self._legacy_targets(conn))
