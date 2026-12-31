"""SQLite row serialization helpers for LogicStore."""

from __future__ import annotations

import sqlite3
from typing import Any

from .schema import _COMPLIANCE_FIELDS, _facade, _loads


class SerializersMixin:
    """Pure SQLite Row -> dict serializers respecting visibility and legacy views."""

    @staticmethod
    def _serialize_theme(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "slug": row["slug"],
            "name": row["name"],
            "domain": row["domain"],
            "origin": row["origin"],
            "question": row["question"],
            "beta_stage": row["beta_stage"],
            "beta_note": row["beta_note"],
            "pricing_power_stage": row["pricing_power_stage"],
            "valuation_anchor": row["valuation_anchor"],
            "forbidden_anchor": row["forbidden_anchor"],
            "global_anchors": _loads(row["global_anchors_json"], []),
            "sw1_industries": _loads(row["sw1_industries_json"], []),
            "chain": _loads(row["chain_json"], []),
            "nodes": _loads(row["nodes_json"], []),
            "archived": bool(row["archived"]),
            "revision": int(row["revision"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _legacy_targets(conn):
        return {r[0] for r in conn.execute("SELECT target_id FROM legacy_promotions")}

    @staticmethod
    def _serialize_entity(row: sqlite3.Row, legacy_targets) -> dict[str, Any]:
        rule = _loads(row["beta_alpha_rule_json"], {})
        forensic = _loads(row["forensic_layer2_json"], {})
        if row["id"] in legacy_targets:
            # Older scans copied private text without any source provenance.
            for key in _COMPLIANCE_FIELDS:
                rule.pop(key, None)
            if (
                isinstance(forensic, list)
                and len(forensic) == 3
                and forensic[0] == "ordinary_scan_v1"
                and isinstance(forensic[1], dict)
                and isinstance(forensic[2], dict)
            ):
                rule.update({k: forensic[2][k] for k in _COMPLIANCE_FIELDS if k in forensic[2]})
                forensic = forensic[1]
            else:
                forensic = {}
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "name": row["name"],
            "primary_theme_slug": row["primary_theme_slug"],
            "secondary_themes": _loads(row["secondary_themes_json"], []),
            "lifecycle_stage": row["lifecycle_stage"],
            "verdict_tier": row["verdict_tier"],
            "business_purity": _loads(row["business_purity_json"], []),
            "beta_alpha_rule": rule,
            "forensic_layer2": forensic,
            "red_team_questions": _loads(row["red_team_questions_json"], []),
            "watchlist_rules": _loads(row["watchlist_rules_json"], {}),
            "seven_dim_overrides": _loads(row["seven_dim_overrides_json"], {}),
            "legacy_dossier_id": row["legacy_dossier_id"],
            "archived": bool(row["archived"]),
            "revision": int(row["revision"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _serialize_claim(row: sqlite3.Row) -> dict[str, Any]:
        st = _facade()
        claim = {
            "id": row["id"],
            "target_kind": row["target_kind"],
            "target_id": row["target_id"],
            "theme_node_id": row["theme_node_id"],
            "claim_kind": row["claim_kind"],
            "evidence_tier": row["evidence_tier"],
            "stance": row["stance"],
            "title": row["title"],
            "body": row["body"],
            "verify_metric": row["verify_metric"],
            "verify_deadline": row["verify_deadline"],
            "status": row["status"],
            "status_reason": row["status_reason"],
            "metrics_snapshot": _loads(row["metrics_snapshot_json"], {}),
            "source_id": row["source_id"],
            "source_label": row["source_label"],
            "source_date": row["source_date"],
            "intake_batch_id": row["intake_batch_id"],
            "conflict_group_id": row["conflict_group_id"],
            "conflict_resolved": bool(row["conflict_resolved"]),
            "resolution_note": row["resolution_note"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

        snapshot = claim["metrics_snapshot"]
        state = st.adjudication.condition_state(snapshot)
        if state is not None:
            claim["condition"] = state
            claim["needs_review"] = state["pending"]
            claim["review_version"] = st.adjudication.version(claim)
        if claim["id"].startswith("asset_") and "_promotion" in snapshot:
            claim["asset_ref"] = snapshot["_promotion"]["asset_ref"]
        return claim

    @staticmethod
    def _serialize_intake(row: sqlite3.Row, conn) -> dict[str, Any]:
        conflicts = _loads(row["detected_conflicts_json"], [])
        items = _loads(row["proposed_items_json"], [])
        refs = _loads(row["committed_refs_json"], {})
        if (
            conflicts
            or refs.get("claim_ids")
            or any(item.get("conflict_claim_ids") for item in items)
        ):
            protected = {r[0] for r in conn.execute("SELECT id FROM protected_claims")}

            def visible(cid):
                return (
                    isinstance(cid, str) and not cid.startswith("asset_") and cid not in protected
                )

            conflicts = [c for c in conflicts if visible(c.get("existing_claim_id"))]
            for item in items:
                if item.get("conflict_claim_ids"):
                    item["conflict_claim_ids"] = [
                        cid for cid in item["conflict_claim_ids"] if visible(cid)
                    ]
                    if (
                        not item["conflict_claim_ids"]
                        and item.get("severity") == "high"
                        and item.get("claim_kind", "thesis") == "thesis"
                    ):
                        item["severity"] = "medium"
            if refs.get("claim_ids"):
                refs["claim_ids"] = [cid for cid in refs["claim_ids"] if visible(cid)]
        return {
            "id": row["id"],
            "parent_batch_id": row["parent_batch_id"],
            "title": row["title"],
            "input_type": row["input_type"],
            "original_filename": row["original_filename"],
            "content_sha256": row["content_sha256"],
            "source_id": row["source_id"],
            "source_label": row["source_label"],
            "evidence_tier": row["evidence_tier"],
            "doc_date": row["doc_date"],
            "target_theme_slug": row["target_theme_slug"],
            "target_symbol": row["target_symbol"],
            "raw_excerpt": row["raw_excerpt"],
            "parse_meta": _loads(row["parse_meta_json"], {}),
            "separation": _loads(row["separation_json"], {}),
            "l0_crosscheck": _loads(row["l0_crosscheck_json"], []),
            "version_diff": _loads(row["version_diff_json"], {}),
            "detected_conflicts": conflicts,
            "proposed_items": items,
            "review_status": row["review_status"],
            "committed_refs": refs,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _serialize_source(row: sqlite3.Row) -> dict[str, Any]:
        total = int(row["total_intakes"] or 0)
        mismatches = int(row["l0_mismatch_count"] or 0)
        supported = int(row["claims_supported"] or 0)
        refuted = int(row["claims_refuted"] or 0)
        judged = supported + refuted
        return {
            "id": row["id"],
            "name": row["name"],
            "source_type": row["source_type"],
            "default_tier": row["default_tier"],
            "total_intakes": total,
            "l0_mismatch_count": mismatches,
            "l0_mismatch_rate": round(mismatches / total, 3) if total > 0 else 0.0,
            "claims_supported": supported,
            "claims_refuted": refuted,
            "hit_rate": round(supported / judged, 3) if judged > 0 else None,
            "win_rate_pct": round(supported / judged * 100.0, 1) if judged > 0 else None,
            "avg_alpha_60d_pct": row["avg_alpha_60d_pct"],
            "notes": row["notes"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _serialize_event(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "event_date": row["event_date"],
            "theme_slug": row["theme_slug"],
            "symbol": row["symbol"],
            "severity": row["severity"],
            "category": row["category"],
            "summary": row["summary"],
            "source_batch_id": row["source_batch_id"],
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _serialize_journal_link(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "entry_id": row["entry_id"],
            "symbol": row["symbol"],
            "theme_slug": row["theme_slug"],
            "entity_id": row["entity_id"],
            "claim_id": row["claim_id"],
            "source_id": row["source_id"],
            "stock_return_pct": row["stock_return_pct"],
            "sector_beta_pct": row["sector_beta_pct"],
            "alpha_return_pct": row["alpha_return_pct"],
            "computed_at": row["computed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
