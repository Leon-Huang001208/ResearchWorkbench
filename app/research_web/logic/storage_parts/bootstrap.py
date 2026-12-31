"""Bootstrap and legacy dossier migration mixin for LogicStore."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from ..models import normalize_logic_symbol
from .schema import _dumps, _facade, make_entity_id


class BootstrapMixin:
    """Idempotent framework mounting, starter seeding, and legacy dossier migration."""

    def bootstrap(
        self,
        framework_items: list[dict[str, Any]],
        legacy_dossiers: list[dict[str, Any]],
    ) -> dict[str, int]:
        """Idempotently mount 11 builtin frameworks, seed 2 starter themes if fresh, and migrate dossiers."""
        st = _facade()
        now = st.utc_now_iso()
        mounted_fw = 0
        seeded_starters = 0
        migrated_dossiers = 0

        with self.write_tx() as conn:
            user_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])

            # 1. Non-destructively mount builtin frameworks
            for item in framework_items:
                slug = str(item.get("slug") or "").strip().lower()
                if not slug:
                    continue
                exists = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (slug,)
                ).fetchone()
                if exists:
                    continue
                defaults = st.BUILTIN_THEME_DEFAULTS.get(slug, {})
                chain = item.get("chain") or []
                if not chain and isinstance(item.get("sections"), list):
                    chain = [str(s.get("label") or s.get("id")) for s in item["sections"][:6]]
                conn.execute(
                    """
                    INSERT INTO logic_themes (
                        slug, name, domain, origin, question, beta_stage, beta_note,
                        pricing_power_stage, valuation_anchor, forbidden_anchor,
                        global_anchors_json, sw1_industries_json, chain_json, nodes_json,
                        archived, revision, created_at, updated_at
                    ) VALUES (?, ?, ?, 'builtin_embed', ?, 'watch', '', 'unknown', ?, ?, ?, ?, ?, '[]', 0, 1, ?, ?)
                    """,
                    (
                        slug,
                        str(item.get("name") or slug),
                        str(item.get("domain") or "industry"),
                        str(item.get("question") or ""),
                        str(defaults.get("valuation_anchor") or ""),
                        str(defaults.get("forbidden_anchor") or ""),
                        _dumps(defaults.get("global_anchors") or []),
                        _dumps(defaults.get("sw1_industries") or []),
                        _dumps(chain),
                        now,
                        now,
                    ),
                )
                mounted_fw += 1

            # 2. Seed 2 starter themes + 1 sample event window only when DB is freshly initialized
            if user_ver == 0:
                for starter in st.starter_themes_payload(now):
                    exists = conn.execute(
                        "SELECT 1 FROM logic_themes WHERE slug = ?", (starter["slug"],)
                    ).fetchone()
                    if exists:
                        continue
                    conn.execute(
                        """
                        INSERT INTO logic_themes (
                            slug, name, domain, origin, question, beta_stage, beta_note,
                            pricing_power_stage, valuation_anchor, forbidden_anchor,
                            global_anchors_json, sw1_industries_json, chain_json, nodes_json,
                            archived, revision, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)
                        """,
                        (
                            starter["slug"],
                            starter["name"],
                            starter["domain"],
                            starter["origin"],
                            starter["question"],
                            starter["beta_stage"],
                            starter["beta_note"],
                            starter["pricing_power_stage"],
                            starter["valuation_anchor"],
                            starter["forbidden_anchor"],
                            _dumps(starter["global_anchors"]),
                            _dumps(starter["sw1_industries"]),
                            _dumps(starter["chain"]),
                            _dumps(starter["nodes"]),
                            now,
                            now,
                        ),
                    )
                    seeded_starters += 1
                # Sample hard event window for semi-memory
                ev_id = "evt_seed_memory_inventory_202701"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO logic_event_windows (
                        id, title, event_date, theme_slug, symbol, severity, category,
                        summary, source_batch_id, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, NULL, 'high', 'industry_supply', ?, NULL, 'upcoming', ?, ?)
                    """,
                    (
                        ev_id,
                        "存储模组厂800亿+存货抛售窗口",
                        "2027-01-31",
                        "semi-memory",
                        "跟踪消费级存储模组厂库存去化节奏与现货价格二阶导拐点，防止高库存集中抛压。",
                        now,
                        now,
                    ),
                )
                conn.execute("PRAGMA user_version = 1")

            # 3. Idempotent migration of legacy dossiers
            for dos in legacy_dossiers:
                legacy_id = str(dos.get("id") or "").strip()
                if not legacy_id:
                    continue
                already = conn.execute(
                    "SELECT id FROM logic_entities WHERE legacy_dossier_id = ?",
                    (legacy_id,),
                ).fetchone()
                if already is not None:
                    continue

                raw_subject = dos.get("subject")
                subject: dict[str, Any] = raw_subject if isinstance(raw_subject, dict) else {}
                raw_sym = (
                    subject.get("key")
                    or subject.get("asset")
                    or subject.get("symbol")
                    or subject.get("code")
                    or ""
                )
                try:
                    sym = normalize_logic_symbol(str(raw_sym)) if raw_sym else ""
                except ValueError:
                    sym = ""
                if not sym:
                    sym = f"DOSSIER-{legacy_id[:12].upper()}"

                # Check if an entity with this symbol already exists
                existing_sym = conn.execute(
                    "SELECT id, legacy_dossier_id FROM logic_entities WHERE symbol = ?",
                    (sym,),
                ).fetchone()
                if existing_sym is not None:
                    ent_id = str(existing_sym["id"])
                    if not existing_sym["legacy_dossier_id"]:
                        conn.execute(
                            "UPDATE logic_entities SET legacy_dossier_id = ?, updated_at = ? WHERE id = ?",
                            (legacy_id, now, ent_id),
                        )
                else:
                    ent_id = make_entity_id(sym)
                    title = str(
                        subject.get("label") or dos.get("title") or subject.get("name") or sym
                    )
                    archived_flag = 1 if dos.get("archived") else 0
                    conn.execute(
                        """
                        INSERT INTO logic_entities (
                            id, symbol, name, primary_theme_slug, secondary_themes_json,
                            lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                            forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                            seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, NULL, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', ?, ?, 1, ?, ?)
                        """,
                        (ent_id, sym, title, legacy_id, archived_flag, now, now),
                    )
                migrated_dossiers += 1

                # Import dossier records into logic_claims idempotently
                for rec in dos.get("records") or []:
                    if not isinstance(rec, dict):
                        continue
                    rec_id = str(rec.get("id") or uuid4().hex[:16])
                    claim_id = f"leg_{legacy_id[:8]}_{rec_id[:16]}"
                    rec_kind = str(rec.get("kind") or "thesis")
                    mapped_kind = {
                        "opinion": "thesis",
                        "thesis": "thesis",
                        "assumption": "thesis",
                        "note": "thesis",
                        "catalyst": "catalyst",
                        "signal": "catalyst",
                        "risk": "risk",
                        "valuation": "valuation",
                        "milestone": "milestone",
                    }.get(rec_kind, "thesis")
                    rec_state = str(rec.get("state") or "open")
                    mapped_status = {
                        "open": "open",
                        "active": "open",
                        "supported": "supported",
                        "confirmed": "supported",
                        "refuted": "refuted",
                        "invalidated": "refuted",
                        "resolved": "dismissed",
                        "closed": "dismissed",
                        "dismissed": "dismissed",
                    }.get(rec_state, "open")
                    watch_until = rec.get("watch_until")
                    if isinstance(watch_until, str) and len(watch_until) >= 10:
                        watch_until = watch_until[:10]
                    else:
                        watch_until = None
                    rec_title = str(
                        rec.get("title") or rec.get("summary") or rec.get("text") or "历史档案记录"
                    )[:200]
                    rec_body = str(rec.get("body") or rec.get("text") or rec.get("note") or "")
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO logic_claims (
                            id, target_kind, target_id, theme_node_id, claim_kind, evidence_tier,
                            stance, title, body, verify_metric, verify_deadline, status, status_reason,
                            metrics_snapshot_json, source_id, source_label, source_date, intake_batch_id,
                            conflict_group_id, conflict_resolved, resolution_note, created_at, updated_at
                        ) VALUES (?, 'entity', ?, NULL, ?, 'L2', 'neutral', ?, ?, '', ?, ?, '', '{}', NULL, '历史档案迁移', NULL, NULL, NULL, 0, '', ?, ?)
                        """,
                        (
                            claim_id,
                            ent_id,
                            mapped_kind,
                            rec_title,
                            rec_body,
                            watch_until,
                            mapped_status,
                            str(rec.get("created_at") or now),
                            now,
                        ),
                    )

        return {
            "mounted_frameworks": mounted_fw,
            "seeded_starters": seeded_starters,
            "migrated_dossiers": migrated_dossiers,
        }
