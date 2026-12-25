"""Logic OS business orchestration service."""

from __future__ import annotations

import json
import re
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from ..store import StoreError
from . import adjudication
from .attribution_engine import (
    enrich_cockpit_journal_entries,
    recompute_beta_alpha_attribution,
)
from .intake_engine import analyze_document_stage_b, detect_hard_clauses
from .intake_parser import (
    MAX_SINGLE_FILE_BYTES,
    MAX_ZIP_TOTAL_BYTES,
    parse_paste_text,
    parse_single_document,
    parse_zip_archive,
)
from .models import (
    RESONANCE_DIM_IDS,
    AttributionRecomputeRequest,
    ClaimCreate,
    ClaimPatch,
    CockpitLinkCreate,
    EntityCreate,
    EntityPatch,
    EventWindowCreate,
    EventWindowPatch,
    ForensicScanRequest,
    HarnessApplyRequest,
    IntakeCommitRequest,
    RadarRefreshRequest,
    ReportDraftHandoffRequest,
    ResonanceUpdate,
    ThemeCreate,
    ThemePatch,
    normalize_logic_symbol,
    parse_iso_date_safe,
)
from .pit_bridge import LogicPitBridge
from .radar_engine import compute_consensus_radar, refresh_consensus_radar
from .storage import LogicStore, utc_now_iso

log = get_logger(__name__)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\}|\[[\s\S]*?\])\s*```", re.IGNORECASE)

_LAYER2_ITEMS: tuple[tuple[str, str], ...] = (
    ("no_injection_36m", "36个月不注入硬条款"),
    ("old_share_cashout", "老股套现/关联方受让"),
    ("related_party_procurement", "关联采购/利益输送"),
    ("non_consolidation", "不并表/体外循环"),
    ("cash_dividend_drain", "清仓式分红/抽血"),
    ("pledge_microfinance", "高息质押/小贷质押"),
    ("profit_loss_quality", "主业盈利质量/亏损风险"),
    ("controlling_shareholder", "实控人信用与筹码结构"),
)


def _today_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _today_date() -> date:
    return datetime.now(UTC).date()


def _stance_to_default_score(stance: str) -> int | None:
    return {"bullish": 78, "neutral": 55, "bearish": 28}.get(stance)


def _merge_seven_dim_resonance(
    pit_resonance: dict[str, Any] | None,
    overrides: dict[str, Any],
) -> dict[str, Any]:
    """Merge PIT baseline 7D resonance with user Logic OS overrides."""
    base = dict(pit_resonance) if isinstance(pit_resonance, dict) else {}
    base_dims = dict(base.get("dimensions") or {})
    merged_dims: dict[str, dict[str, Any]] = {}
    scores: list[int] = []

    for dim_id in RESONANCE_DIM_IDS:
        pit_entry = dict(base_dims.get(dim_id) or {})
        ov = overrides.get(dim_id) if isinstance(overrides, dict) else None
        if isinstance(ov, dict) and (
            ov.get("stance") not in (None, "unknown")
            or str(ov.get("note") or "").strip()
            or ov.get("score") is not None
        ):
            stance = str(ov.get("stance") or pit_entry.get("stance") or "unknown")
            note = str(ov.get("note") or "").strip()
            score = ov.get("score")
            if score is None:
                score = pit_entry.get("score")
                if score is None:
                    score = _stance_to_default_score(stance)
            merged_dims[dim_id] = {
                "id": dim_id,
                "score": score,
                "stance": stance,
                "evidence": note or str(pit_entry.get("evidence") or ""),
                "pit_evidence": str(pit_entry.get("evidence") or ""),
                "source": "logic_override",
                "overridden": True,
                "as_of_date": pit_entry.get("as_of_date") or _today_iso(),
            }
        else:
            score = pit_entry.get("score")
            merged_dims[dim_id] = {
                "id": dim_id,
                "score": score,
                "stance": str(pit_entry.get("stance") or "unknown"),
                "evidence": str(pit_entry.get("evidence") or ""),
                "source": str(pit_entry.get("source") or "pit_lake"),
                "overridden": False,
                "as_of_date": pit_entry.get("as_of_date"),
            }
        if isinstance(merged_dims[dim_id]["score"], (int, float)):
            scores.append(int(merged_dims[dim_id]["score"]))

    composite = round(sum(scores) / len(scores)) if scores else base.get("composite_score")
    return {
        "as_of_date": base.get("as_of_date") or _today_iso(),
        "composite_score": composite,
        "scored_count": len(scores),
        "total_count": 7,
        "summary_label": base.get("summary_label") or "",
        "summary_tone": base.get("summary_tone") or "neutral",
        "dimensions": merged_dims,
    }


def _group_conflicts(
    claims: list[dict[str, Any]],
    *,
    theme_names: dict[str, str],
    entity_lookup: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for c in claims:
        gid = c.get("conflict_group_id")
        if gid and not c.get("conflict_resolved"):
            groups.setdefault(str(gid), []).append(c)

    result: list[dict[str, Any]] = []
    for gid, items in groups.items():
        first = items[0]
        t_kind = first["target_kind"]
        t_id = first["target_id"]
        target_label = t_id
        target_symbol = None
        if t_kind == "theme":
            target_label = theme_names.get(t_id, t_id)
        elif t_id in entity_lookup:
            ent = entity_lookup[t_id]
            target_label = f"{ent['name']} ({ent['symbol']})"
            target_symbol = ent["symbol"]
        bullish = [c for c in items if c["stance"] == "bullish"]
        bearish = [c for c in items if c["stance"] == "bearish"]
        result.append(
            {
                "conflict_group_id": gid,
                "target_kind": t_kind,
                "target_id": t_id,
                "target_label": target_label,
                "target_symbol": target_symbol,
                "bullish_claims": bullish,
                "bearish_claims": bearish,
                "claims": items,
                "latest_at": max(c["updated_at"] for c in items),
            }
        )
    result.sort(key=lambda g: g["latest_at"], reverse=True)
    return result


class LogicService:
    """Core service for Logic OS mounted on `ResearchService.logic`."""

    def __init__(self, research: Any, root: Path) -> None:
        self.research = research
        self.store = LogicStore(root, account=getattr(research, "store", None))
        self.pit = LogicPitBridge(research)
        self._boot_lock = threading.RLock()
        self._bootstrapped = False

    def ensure_bootstrapped(self) -> None:
        if self._bootstrapped:
            return
        with self._boot_lock:
            if self._bootstrapped:
                return
            framework_items: list[dict[str, Any]] = []
            frameworks_svc = getattr(self.research, "frameworks", None)
            if frameworks_svc is not None and callable(getattr(frameworks_svc, "catalog", None)):
                try:
                    cat = frameworks_svc.catalog()
                    raw_items = cat.get("items") if isinstance(cat, dict) else []
                    for item in raw_items or []:
                        if isinstance(item, dict):
                            # Attach chain from registry definition if available
                            slug = item.get("slug")
                            enriched = dict(item)
                            registry = getattr(frameworks_svc, "registry", None)
                            if registry is not None and slug:
                                try:
                                    rt = registry.get(slug)
                                    enriched["chain"] = list(rt.definition.chain)
                                except Exception as exc:  # noqa: BLE001
                                    log.debug(
                                        "logic_bootstrap_framework_chain_skipped",
                                        slug=slug,
                                        error_type=type(exc).__name__,
                                    )
                            framework_items.append(enriched)
                except Exception as exc:  # noqa: BLE001
                    log.warning("logic_bootstrap_frameworks_failed", error_type=type(exc).__name__)

            legacy_dossiers: list[dict[str, Any]] = []
            dossiers_svc = getattr(self.research, "dossiers", None)
            if dossiers_svc is not None and callable(getattr(dossiers_svc, "list", None)):
                try:
                    listed = dossiers_svc.list(include_archived=True, limit=100)
                    for item in (listed.get("items") if isinstance(listed, dict) else []) or []:
                        did = item.get("id")
                        if not did:
                            continue
                        try:
                            detail = dossiers_svc.metadata.get(did)
                            legacy_dossiers.append(detail)
                        except Exception:  # noqa: BLE001
                            legacy_dossiers.append(item)
                except Exception as exc:  # noqa: BLE001
                    log.warning("logic_bootstrap_dossiers_failed", error_type=type(exc).__name__)

            stats = self.store.bootstrap(framework_items, legacy_dossiers)
            self._bootstrapped = True
            log.info("logic_os_bootstrapped", **stats)

    # ---------- Pulse (今日裁决) ----------

    def get_pulse(self) -> dict[str, Any]:
        self.ensure_bootstrapped()
        today = _today_date()
        today_str = today.isoformat()
        horizon_90d = today + timedelta(days=90)

        themes = self.store.list_themes(include_archived=False)
        entities = self.store.list_entities(include_archived=False)
        claims = self.store.list_claims()
        pending_intakes = self.store.list_intake_batches(review_status="pending", limit=30)
        events = self.store.list_events()

        theme_names = {t["slug"]: t["name"] for t in themes}
        entity_lookup = {e["id"]: e for e in entities}

        # 1. Overdue assumptions + hard-clause / Layer-2 / compliance red flags
        overdue_and_redflags: list[dict[str, Any]] = []
        for c in claims:
            if c["status"] in {"open", "overdue"} and c.get("verify_deadline"):
                dl = parse_iso_date_safe(c["verify_deadline"])
                if dl is not None and dl < today:
                    overdue_and_redflags.append(
                        {
                            "kind": "overdue_claim",
                            "severity": "danger",
                            "claim_id": c["id"],
                            "target_kind": c["target_kind"],
                            "target_id": c["target_id"],
                            "target_label": (
                                f"{entity_lookup[c['target_id']]['name']} ({entity_lookup[c['target_id']]['symbol']})"
                                if c["target_kind"] == "entity" and c["target_id"] in entity_lookup
                                else theme_names.get(c["target_id"], c["target_id"])
                            ),
                            "title": c["title"],
                            "verify_deadline": c["verify_deadline"],
                            "days_overdue": (today - dl).days,
                            "source_label": c["source_label"],
                        }
                    )
            if c["status"] in {"open", "overdue"} and c["claim_kind"] == "hard_clause":
                overdue_and_redflags.append(
                    {
                        "kind": "hard_clause",
                        "severity": "danger",
                        "claim_id": c["id"],
                        "target_kind": c["target_kind"],
                        "target_id": c["target_id"],
                        "target_label": (
                            f"{entity_lookup[c['target_id']]['name']} ({entity_lookup[c['target_id']]['symbol']})"
                            if c["target_kind"] == "entity" and c["target_id"] in entity_lookup
                            else theme_names.get(c["target_id"], c["target_id"])
                        ),
                        "title": c["title"],
                        "detail": c["body"][:240],
                    }
                )

        for ent in entities:
            rule = ent.get("beta_alpha_rule") or {}
            l2 = ent.get("forensic_layer2") or {}
            danger_keys = [
                k for k, v in l2.items() if isinstance(v, dict) and v.get("status") == "danger"
            ]
            if (
                ent["lifecycle_stage"] == "blocked_refuted"
                or ent["verdict_tier"] == "high_risk_blocked"
                or rule.get("compliance_block")
                or danger_keys
            ):
                overdue_and_redflags.append(
                    {
                        "kind": "entity_redflag",
                        "severity": "danger",
                        "entity_id": ent["id"],
                        "symbol": ent["symbol"],
                        "name": ent["name"],
                        "lifecycle_stage": ent["lifecycle_stage"],
                        "verdict_tier": ent["verdict_tier"],
                        "danger_items": danger_keys,
                        "compliance_reason": rule.get("compliance_reason") or "",
                    }
                )

        # 2. Unresolved cross-source conflicts
        conflicts = _group_conflicts(claims, theme_names=theme_names, entity_lookup=entity_lookup)

        # 3. Watchlist alerts + Global anchor alerts
        watchlist_alerts: list[dict[str, Any]] = []
        for ent in entities:
            wl = ent.get("watchlist_rules") or {}
            if ent["lifecycle_stage"] == "watchlist_triggered" or (
                ent["lifecycle_stage"] == "watchlist_dormant"
                and (wl.get("event_hit") or wl.get("volume_hit"))
            ):
                watchlist_alerts.append(
                    {
                        "alert_type": "watchlist_entity",
                        "entity_id": ent["id"],
                        "symbol": ent["symbol"],
                        "name": ent["name"],
                        "primary_theme_slug": ent["primary_theme_slug"],
                        "primary_theme_name": theme_names.get(ent["primary_theme_slug"] or "", ""),
                        "lifecycle_stage": ent["lifecycle_stage"],
                        "event_trigger": wl.get("event_trigger") or "",
                        "volume_trigger": wl.get("volume_trigger") or "",
                        "event_hit": bool(wl.get("event_hit")),
                        "volume_hit": bool(wl.get("volume_hit")),
                        "short_term_only": True,
                    }
                )

        # Check global anchors on active custom/seed themes for big moves
        seen_anchors: set[str] = set()
        for t in themes:
            if t["origin"] == "builtin_embed":
                continue
            anchors = [
                a for a in (t.get("global_anchors") or []) if a.get("symbol") not in seen_anchors
            ]
            if not anchors:
                continue
            quotes = self.pit.get_global_anchor_quotes(anchors)
            for q in quotes:
                sym = str(q.get("symbol") or "")
                seen_anchors.add(sym)
                pct = q.get("pct_chg")
                if q.get("status") == "live" and isinstance(pct, (int, float)) and abs(pct) >= 4.0:
                    watchlist_alerts.append(
                        {
                            "alert_type": "global_anchor_move",
                            "theme_slug": t["slug"],
                            "theme_name": t["name"],
                            "symbol": sym,
                            "name": q.get("name") or sym,
                            "pct_chg": pct,
                            "close": q.get("close"),
                            "as_of_date": q.get("as_of_date"),
                        }
                    )

        # 4. Event windows + upcoming dated claims (next 90 days + upcoming hard events)
        event_windows: list[dict[str, Any]] = []
        for ev in events:
            if ev["status"] == "passed":
                continue
            event_windows.append(
                {
                    **ev,
                    "source_kind": "event_window",
                    "theme_name": theme_names.get(ev.get("theme_slug") or "", ""),
                }
            )
        for c in claims:
            if c["status"] == "open" and c.get("verify_deadline"):
                dl = parse_iso_date_safe(c["verify_deadline"])
                if dl is not None and today <= dl <= horizon_90d:
                    event_windows.append(
                        {
                            "id": f"clm_ev_{c['id']}",
                            "claim_id": c["id"],
                            "source_kind": "claim_deadline",
                            "title": c["title"],
                            "event_date": c["verify_deadline"],
                            "theme_slug": c["target_id"] if c["target_kind"] == "theme" else None,
                            "symbol": (
                                entity_lookup[c["target_id"]]["symbol"]
                                if c["target_kind"] == "entity" and c["target_id"] in entity_lookup
                                else None
                            ),
                            "severity": (
                                "high"
                                if c["claim_kind"] in {"hard_clause", "milestone"}
                                else "medium"
                            ),
                            "category": c["claim_kind"],
                            "summary": c["verify_metric"] or c["body"][:180],
                            "status": "upcoming",
                        }
                    )
        event_windows.sort(key=lambda x: str(x.get("event_date") or "9999-12-31"))

        radar_payload = self.get_radar(refresh=False)
        radar_summary = radar_payload.get("summary") or {}

        kpis = {
            "as_of_date": today_str,
            "overdue_and_redflag_count": len(overdue_and_redflags),
            "conflict_count": len(conflicts),
            "watchlist_alert_count": len(watchlist_alerts),
            "pending_intake_count": len(pending_intakes),
            "upcoming_event_count": len(event_windows),
            "theme_count": len(themes),
            "entity_count": len(entities),
            "radar_signal_count": int(radar_summary.get("total_signals") or 0),
        }

        return {
            "generated_at": utc_now_iso(),
            "kpis": kpis,
            "overdue_and_redflags": overdue_and_redflags,
            "conflicts": conflicts,
            "watchlist_alerts": watchlist_alerts,
            "pending_intakes": pending_intakes,
            "event_windows": event_windows,
            "radar_summary": radar_summary,
            "radar_highlights": radar_summary.get("highlights") or [],
        }

    # ---------- Themes ----------

    def list_themes(
        self,
        *,
        domain: str | None = None,
        beta_stage: str | None = None,
        q: str | None = None,
        include_archived: bool = False,
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        themes = self.store.list_themes(
            domain=domain, beta_stage=beta_stage, q=q, include_archived=include_archived
        )
        entities = self.store.list_entities(include_archived=False)
        claims = self.store.list_claims()
        today = _today_date()

        ent_by_theme: dict[str, int] = {}
        for e in entities:
            slug = e.get("primary_theme_slug")
            if slug:
                ent_by_theme[slug] = ent_by_theme.get(slug, 0) + 1

        conflicts_by_theme: dict[str, set[str]] = {}
        overdue_by_theme: dict[str, int] = {}
        ent_theme_map = {e["id"]: e.get("primary_theme_slug") for e in entities}

        for c in claims:
            t_slug = (
                c["target_id"] if c["target_kind"] == "theme" else ent_theme_map.get(c["target_id"])
            )
            if not t_slug:
                continue
            if c.get("conflict_group_id") and not c.get("conflict_resolved"):
                conflicts_by_theme.setdefault(t_slug, set()).add(str(c["conflict_group_id"]))
            if c["status"] in {"open", "overdue"} and c.get("verify_deadline"):
                dl = parse_iso_date_safe(c["verify_deadline"])
                if dl is not None and dl < today:
                    overdue_by_theme[t_slug] = overdue_by_theme.get(t_slug, 0) + 1

        fw_displays: dict[str, dict[str, Any]] = {}
        frameworks_svc = getattr(self.research, "frameworks", None)
        if frameworks_svc is not None:
            for rt in frameworks_svc.registry.all():
                fw_displays[rt.definition.slug] = rt.display()

        enriched: list[dict[str, Any]] = []
        for t in themes:
            slug = t["slug"]
            enriched.append(
                {
                    **t,
                    "node_count": len(t.get("nodes") or []),
                    "entity_count": ent_by_theme.get(slug, 0),
                    "open_conflict_count": len(conflicts_by_theme.get(slug, set())),
                    "overdue_count": overdue_by_theme.get(slug, 0),
                    "embed_display": fw_displays.get(slug),
                }
            )
        return {"items": enriched, "total": len(enriched)}

    def create_theme(self, body: ThemeCreate) -> dict[str, Any]:
        self.ensure_bootstrapped()
        created = self.store.create_theme(body.model_dump(mode="json"))
        log.info("logic_theme_created", slug=created["slug"], domain=created["domain"])
        return created

    def get_theme(self, slug: str) -> dict[str, Any]:
        self.ensure_bootstrapped()
        theme = self.store.get_theme(slug)
        if theme is None:
            raise StoreError("主线不存在", "logic_theme_not_found", 404)

        entities = self.store.list_entities(theme=theme["slug"], include_archived=False)
        theme_claims = self.store.list_claims(target_kind="theme", target_id=theme["slug"])
        entity_claims: list[dict[str, Any]] = []
        for ent in entities:
            entity_claims.extend(self.store.list_claims(target_kind="entity", target_id=ent["id"]))
        all_claims = theme_claims + entity_claims
        conflict_groups = _group_conflicts(
            all_claims,
            theme_names={theme["slug"]: theme["name"]},
            entity_lookup={e["id"]: e for e in entities},
        )
        global_anchor_quotes = self.pit.get_global_anchor_quotes(theme.get("global_anchors") or [])
        industry_metrics = self.pit.get_industry_metrics(theme.get("sw1_industries") or [])
        intakes = self.store.list_intake_batches(target_theme_slug=theme["slug"], limit=30)
        events = self.store.list_events(theme_slug=theme["slug"])

        embedded_framework: dict[str, Any] | None = None
        frameworks_svc = getattr(self.research, "frameworks", None)
        if frameworks_svc is not None:
            try:
                fw_data = frameworks_svc.data(theme["slug"])
                embedded_framework = {
                    "slug": theme["slug"],
                    "display": fw_data["framework"]["display"],
                    "status": fw_data["snapshot"].get("status"),
                    "as_of": fw_data["snapshot"].get("as_of"),
                    "sections": fw_data["framework"].get("sections", []),
                    "live_charts_url": f"/api/research/frameworks/{theme['slug']}/live-charts",
                }
            except Exception:  # noqa: BLE001 - custom themes are not in builtin registry
                embedded_framework = None

        linked_reports = self._discover_linked_reports(
            keywords=[
                theme["slug"],
                theme["name"],
                *(theme.get("sw1_industries") or []),
            ]
        )

        return {
            "theme": theme,
            "nodes": theme.get("nodes") or [],
            "claims": theme_claims,
            "entity_claims_count": len(entity_claims),
            "conflict_groups": conflict_groups,
            "entities": entities,
            "global_anchor_quotes": global_anchor_quotes,
            "industry_metrics": industry_metrics,
            "embedded_framework": embedded_framework,
            "intakes": intakes,
            "events": events,
            "linked_reports": linked_reports,
        }

    def update_theme(self, slug: str, body: ThemePatch) -> dict[str, Any]:
        self.ensure_bootstrapped()
        updated = self.store.update_theme(slug, body.model_dump(mode="json", exclude_unset=True))
        log.info("logic_theme_updated", slug=updated["slug"], revision=updated["revision"])
        return updated

    # ---------- Entities ----------

    def list_entities(
        self,
        *,
        stage: str | None = None,
        theme: str | None = None,
        verdict: str | None = None,
        q: str | None = None,
        include_archived: bool = False,
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        entities = self.store.list_entities(
            stage=stage, theme=theme, verdict=verdict, q=q, include_archived=include_archived
        )
        themes = {t["slug"]: t["name"] for t in self.store.list_themes(include_archived=True)}
        claims = self.store.list_claims(target_kind="entity")
        today = _today_date()

        claims_by_ent: dict[str, list[dict[str, Any]]] = {}
        for c in claims:
            claims_by_ent.setdefault(c["target_id"], []).append(c)

        enriched: list[dict[str, Any]] = []
        for ent in entities:
            e_claims = claims_by_ent.get(ent["id"], [])
            overdue_cnt = sum(
                1
                for c in e_claims
                if c["status"] in {"open", "overdue"}
                and c.get("verify_deadline")
                and (dl := parse_iso_date_safe(c["verify_deadline"])) is not None
                and dl < today
            )
            conflict_ids = {
                c["conflict_group_id"]
                for c in e_claims
                if c.get("conflict_group_id") and not c.get("conflict_resolved")
            }
            ov = ent.get("seven_dim_overrides") or {}
            merged_7d = _merge_seven_dim_resonance(None, ov)
            layer1 = self.pit.get_layer1_forensic(ent["symbol"])
            enriched.append(
                {
                    **ent,
                    "primary_theme_name": themes.get(ent.get("primary_theme_slug") or "", ""),
                    "overdue_claims_count": overdue_cnt,
                    "open_conflicts_count": len(conflict_ids),
                    "claims_count": len(e_claims),
                    "seven_dim_composite": merged_7d.get("composite_score"),
                    "layer1_status": {
                        "available": layer1.get("available", False),
                        "l0_status": layer1.get("l0_status", "L0_UNVERIFIED"),
                        "is_vetoed": bool((layer1.get("veto") or {}).get("is_vetoed")),
                        "red_flag_count": len(layer1.get("red_flags") or []),
                    },
                }
            )
        return {"items": enriched, "total": len(enriched)}

    def create_entity(self, body: EntityCreate) -> dict[str, Any]:
        self.ensure_bootstrapped()
        created = self.store.create_entity(body.model_dump(mode="json"))
        log.info(
            "logic_entity_created",
            entity_id=created["id"],
            symbol=created["symbol"],
            stage=created["lifecycle_stage"],
        )
        return created

    def get_entity(self, id_or_symbol: str) -> dict[str, Any]:
        self.ensure_bootstrapped()
        entity = self.store.get_entity(id_or_symbol)
        if entity is None:
            raise StoreError("标的不存在", "logic_entity_not_found", 404)

        primary_theme = (
            self.store.get_theme(entity["primary_theme_slug"])
            if entity.get("primary_theme_slug")
            else None
        )
        claims = self.store.list_claims(target_kind="entity", target_id=entity["id"])
        conflict_groups = _group_conflicts(
            claims, theme_names={}, entity_lookup={entity["id"]: entity}
        )
        intakes = self.store.list_intake_batches(target_symbol=entity["symbol"], limit=30)
        layer1 = self.pit.get_layer1_forensic(entity["symbol"])
        pit_diag = self.pit.get_pit_diagnose(entity["symbol"])
        pit_res = (
            pit_diag.get("seven_dim_resonance")
            if isinstance(pit_diag, dict) and pit_diag.get("found")
            else None
        )
        merged_resonance = _merge_seven_dim_resonance(
            pit_res, entity.get("seven_dim_overrides") or {}
        )

        # Collect linked source credit records
        source_names = {c["source_label"] for c in claims if c.get("source_label")} | {
            b["source_label"] for b in intakes if b.get("source_label")
        }
        all_sources = self.store.list_sources()
        linked_sources = [s for s in all_sources if s["name"] in source_names]

        sym_code = entity["symbol"].split(".", 1)[0]
        linked_reports = self._discover_linked_reports(
            keywords=[
                entity["symbol"],
                sym_code,
                entity["name"],
                *([primary_theme["slug"], primary_theme["name"]] if primary_theme else []),
            ]
        )
        journal_links = self.store.list_journal_links(entity_id=entity["id"])

        return {
            "entity": entity,
            "primary_theme": primary_theme,
            "layer1_pit": layer1,
            "forensic_layer2": entity.get("forensic_layer2") or {},
            "claims": claims,
            "conflict_groups": conflict_groups,
            "intakes": intakes,
            "seven_dim_resonance": merged_resonance,
            "red_team_questions": entity.get("red_team_questions") or [],
            "linked_sources": linked_sources,
            "linked_reports": linked_reports,
            "journal_links": journal_links,
        }

    def update_entity(self, id_or_symbol: str, body: EntityPatch) -> dict[str, Any]:
        self.ensure_bootstrapped()
        updated = self.store.update_entity(
            id_or_symbol, body.model_dump(mode="json", exclude_unset=True)
        )
        log.info(
            "logic_entity_updated",
            entity_id=updated["id"],
            symbol=updated["symbol"],
            stage=updated["lifecycle_stage"],
            revision=updated["revision"],
        )
        return updated

    def update_resonance(self, id_or_symbol: str, body: ResonanceUpdate) -> dict[str, Any]:
        self.ensure_bootstrapped()
        raw_ov = {k: v.model_dump(mode="json") for k, v in (body.overrides or {}).items()}
        updated = self.store.upsert_resonance(
            id_or_symbol,
            raw_ov,
            name=body.name,
            primary_theme_slug=body.primary_theme_slug,
            expected_revision=body.expected_revision,
            replace=body.replace,
        )
        pit_diag = self.pit.get_pit_diagnose(updated["symbol"])
        pit_res = (
            pit_diag.get("seven_dim_resonance")
            if isinstance(pit_diag, dict) and pit_diag.get("found")
            else None
        )
        merged = _merge_seven_dim_resonance(pit_res, updated.get("seven_dim_overrides") or {})
        log.info(
            "logic_entity_resonance_synced",
            entity_id=updated["id"],
            symbol=updated["symbol"],
            revision=updated["revision"],
        )
        return {
            "entity": updated,
            "seven_dim_resonance": merged,
            "seven_dim_overrides": updated.get("seven_dim_overrides") or {},
        }

    def forensic_scan(
        self,
        id_or_symbol: str,
        body: ForensicScanRequest,
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        entity = self.store.get_entity(id_or_symbol)
        if entity is None:
            raise StoreError("标的不存在", "logic_entity_not_found", 404)

        claims = self.store.list_claims(target_kind="entity", target_id=entity["id"])
        layer1 = self.pit.get_layer1_forensic(entity["symbol"])

        eligible = []
        for claim in claims:
            try:
                if (
                    body.auto_update_entity
                    and claim["verify_metric"] == adjudication.RULE
                    and claim["status"] != "dismissed"
                ):
                    self.store.update_claim(
                        claim["id"],
                        {},
                        observed=adjudication.observation(layer1),
                        observation_version=adjudication.version(claim),
                    )
                elif claim["id"].startswith("intel_") and not self.store.condition_target(
                    claim["id"]
                ):
                    continue
            except StoreError as exc:
                if exc.code not in ("discovery_claim_denied", "discovery_claim_conflict"):
                    raise
                log.info("logic_scan_skipped_discovery_claim", code=exc.code)
                continue
            eligible.append(claim)

        # Combine entity's existing claims + user extra_text + explicit hard_clauses for Layer-2 scan
        corpus_parts = [body.extra_text, "\n".join(body.hard_clauses)]
        for c in eligible:
            corpus_parts.append(f"{c['title']} {c['body']}")
        combined_text = "\n".join(p for p in corpus_parts if p)
        detected_clauses = detect_hard_clauses(combined_text)
        detected_by_code = {item["code"]: item for item in detected_clauses}

        existing_l2 = dict(entity.get("forensic_layer2") or {})
        l2_checklist: dict[str, dict[str, Any]] = {}
        for code, label in _LAYER2_ITEMS:
            prev = existing_l2.get(code) if isinstance(existing_l2.get(code), dict) else {}
            if code in detected_by_code:
                hit = detected_by_code[code]
                l2_checklist[code] = {
                    "label": label,
                    "status": "danger",
                    "evidence": hit["snippet"],
                    "note": hit["description"],
                }
            elif code == "profit_loss_quality":
                l1_codes = {rf["code"] for rf in (layer1.get("red_flags") or [])}
                if "loss_making" in l1_codes:
                    detail = next(
                        rf["detail"] for rf in layer1["red_flags"] if rf["code"] == "loss_making"
                    )
                    l2_checklist[code] = {
                        "label": label,
                        "status": "danger",
                        "evidence": detail,
                        "note": "一层 PIT 财报确认最新报告期处于亏损状态",
                    }
                elif "profit_plunge" in l1_codes:
                    detail = next(
                        rf["detail"] for rf in layer1["red_flags"] if rf["code"] == "profit_plunge"
                    )
                    l2_checklist[code] = {
                        "label": label,
                        "status": "warn",
                        "evidence": detail,
                        "note": "一层 PIT 财报显示净利大幅下滑",
                    }
                else:
                    l2_checklist[code] = {
                        "label": label,
                        "status": prev.get(
                            "status", "ok" if layer1.get("available") else "unknown"
                        ),
                        "evidence": prev.get("evidence", ""),
                        "note": prev.get(
                            "note",
                            "未检出明显亏损红灯" if layer1.get("available") else "L0 财报待核验",
                        ),
                    }
            elif code == "controlling_shareholder":
                l1_codes = {rf["code"] for rf in (layer1.get("red_flags") or [])}
                if "holder_count_surge" in l1_codes:
                    detail = next(
                        rf["detail"]
                        for rf in layer1["red_flags"]
                        if rf["code"] == "holder_count_surge"
                    )
                    l2_checklist[code] = {
                        "label": label,
                        "status": "warn",
                        "evidence": detail,
                        "note": "股东户数显著发散，须排查大股东减持或游资派发",
                    }
                else:
                    l2_checklist[code] = {
                        "label": label,
                        "status": prev.get("status", "unknown"),
                        "evidence": prev.get("evidence", ""),
                        "note": prev.get("note", "待人工核验实控人履历与资金占用"),
                    }
            else:
                l2_checklist[code] = {
                    "label": label,
                    "status": prev.get("status", "ok" if not detected_by_code else "unknown"),
                    "evidence": prev.get("evidence", ""),
                    "note": prev.get("note", "暂未检出硬条款风险"),
                }

        danger_items = [k for k, v in l2_checklist.items() if v["status"] == "danger"]
        is_vetoed = bool((layer1.get("veto") or {}).get("is_vetoed"))
        compliance_block = is_vetoed or ("no_injection_36m" in danger_items)

        if compliance_block or len(danger_items) >= 2:
            recommended_verdict = "high_risk_blocked"
            recommended_stage = "blocked_refuted"
        elif len(danger_items) == 1:
            recommended_verdict = "beta_flawed"
            recommended_stage = "beta_trade_only"
        else:
            recommended_verdict = entity["verdict_tier"]
            recommended_stage = entity["lifecycle_stage"]

        updated_entity = entity
        if body.auto_update_entity:
            rule = dict(entity.get("beta_alpha_rule") or {})
            if compliance_block:
                rule["compliance_block"] = True
                rule["allow_add_on_dip"] = False
                reasons = [l2_checklist[k]["label"] for k in danger_items if k in l2_checklist]
                if is_vetoed:
                    reasons.insert(0, "PIT一票否决红线触发")
                rule["compliance_reason"] = " / ".join(reasons)
            updated_entity = self.store.update_entity(
                entity["id"],
                {
                    "forensic_layer2": l2_checklist,
                    "beta_alpha_rule": rule,
                },
                ordinary_scan=True,
            )

        log.info(
            "logic_forensic_scan_completed",
            entity_id=entity["id"],
            symbol=entity["symbol"],
            danger_count=len(danger_items),
            compliance_block=compliance_block,
        )
        return {
            "symbol": entity["symbol"],
            "entity": updated_entity,
            "layer1_pit": layer1,
            "forensic_layer2": l2_checklist,
            "detected_hard_clauses": detected_clauses,
            "danger_count": len(danger_items),
            "compliance_block": compliance_block,
            "recommended_verdict_tier": recommended_verdict,
            "recommended_lifecycle_stage": recommended_stage,
        }

    # ---------- Claims ----------

    def create_asset_claim(
        self, body: ClaimCreate, *, asset_scope, space_id, authorize, account_root=None
    ):
        return adjudication.promote(
            self.store, body, asset_scope, space_id, authorize, account_root=account_root
        )

    def access_asset_claim(
        self,
        claim_id,
        original: ClaimCreate,
        *,
        asset_scope,
        space_id,
        authorize,
        account_root=None,
        patch: ClaimPatch | None = None,
    ):
        """Server only. Caller reloads the note and resolves current authorized evidence."""
        if not claim_id:
            adjudication.deny()
        return adjudication.promote(
            self.store,
            original,
            asset_scope,
            space_id,
            authorize,
            account_root=account_root,
            existing_id=claim_id,
            patch=patch,
        )

    def check_condition(self, claim_id):
        target = self.store.condition_target(claim_id)
        entity = self.store.get_entity(target[0]) if target else None
        if not entity:
            raise StoreError("未找到标的主张", "logic_claim_not_found", 404)
        layer = self.pit.get_layer1_forensic(entity["symbol"])
        return self.store.update_claim(
            claim_id, {}, observed=adjudication.observation(layer), observation_version=target[1]
        )

    def create_claim(self, body: ClaimCreate) -> dict[str, Any]:
        self.ensure_bootstrapped()
        data = body.model_dump(mode="json")
        if data["target_kind"] == "theme":
            if self.store.get_theme(data["target_id"]) is None:
                raise StoreError("目标主线不存在", "logic_theme_not_found", 404)
        else:
            ent = self.store.get_entity(data["target_id"])
            if ent is None:
                raise StoreError("目标标的不存在", "logic_entity_not_found", 404)
            data["target_id"] = ent["id"]
        created = self.store.create_claim(data)
        log.info(
            "logic_claim_created",
            claim_id=created["id"],
            target_kind=created["target_kind"],
            claim_kind=created["claim_kind"],
            conflict_group_id=created["conflict_group_id"],
        )
        return created

    def update_claim(self, claim_id: str, body: ClaimPatch) -> dict[str, Any]:
        self.ensure_bootstrapped()
        updated = self.store.update_claim(
            claim_id, body.model_dump(mode="json", exclude_unset=True)
        )
        log.info(
            "logic_claim_updated",
            claim_id=updated["id"],
            status=updated["status"],
            conflict_resolved=updated["conflict_resolved"],
        )
        return updated

    # ---------- Intake (Stage A + B + Commit + Harness Apply) ----------

    def analyze_intake(
        self,
        *,
        file_bytes: bytes | None = None,
        filename: str = "",
        text: str | None = None,
        title: str | None = None,
        source_label: str = "",
        source_type: str = "sellside",
        evidence_tier: str = "L2",
        doc_date: str | None = None,
        target_theme_slug: str | None = None,
        target_symbol: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        if file_bytes is None and not (text and text.strip()):
            raise StoreError("请上传文档或粘贴文本内容", "logic_intake_empty", 422)

        if file_bytes is not None and Path(filename).suffix.lower() == ".zip":
            if len(file_bytes) > MAX_ZIP_TOTAL_BYTES:
                raise StoreError("ZIP 压缩包超过 64 MiB 上限", "logic_intake_file_too_large", 413)
            archive_sha, child_docs, zip_warnings = parse_zip_archive(file_bytes, filename)
            parent = self.store.save_intake_batch(
                {
                    "title": (title or filename or "ZIP 批量投料").strip(),
                    "input_type": "zip_parent",
                    "original_filename": filename,
                    "content_sha256": archive_sha,
                    "source_label": source_label.strip(),
                    "evidence_tier": evidence_tier,
                    "doc_date": doc_date,
                    "target_theme_slug": target_theme_slug,
                    "target_symbol": (
                        normalize_logic_symbol(target_symbol)
                        if target_symbol and target_symbol.strip()
                        else None
                    ),
                    "raw_excerpt": f"ZIP 批量投料，包含 {len(child_docs)} 份有效文档。",
                    "parse_meta": {
                        "child_count": len(child_docs),
                        "warnings": zip_warnings,
                    },
                },
                source_type=source_type,
                has_l0_mismatch=False,
            )
            children: list[dict[str, Any]] = []
            for doc in child_docs:
                analyzed = analyze_document_stage_b(
                    doc,
                    store=self.store,
                    pit_bridge=self.pit,
                    title=None,
                    source_label=source_label,
                    evidence_tier=evidence_tier,
                    doc_date=doc_date,
                    target_theme_slug=target_theme_slug,
                    target_symbol=target_symbol,
                )
                analyzed["parent_batch_id"] = parent["id"]
                saved_child = self.store.save_intake_batch(
                    analyzed,
                    source_type=source_type,
                    has_l0_mismatch=bool(analyzed.get("has_l0_mismatch")),
                )
                children.append(saved_child)
            parent["children"] = children
            log.info(
                "logic_intake_zip_analyzed",
                batch_id=parent["id"],
                child_count=len(children),
            )
            return parent

        if file_bytes is not None:
            if len(file_bytes) > MAX_SINGLE_FILE_BYTES:
                raise StoreError("单文件超过 20 MiB 上限", "logic_intake_file_too_large", 413)
            parsed = parse_single_document(file_bytes, filename or "upload.txt")
        else:
            parsed = parse_paste_text(str(text or ""))

        duplicate_prev = self.store.find_intake_by_sha256(parsed.content_sha256)
        analyzed = analyze_document_stage_b(
            parsed,
            store=self.store,
            pit_bridge=self.pit,
            title=title,
            source_label=source_label,
            evidence_tier=evidence_tier,
            doc_date=doc_date,
            target_theme_slug=target_theme_slug,
            target_symbol=target_symbol,
        )
        if duplicate_prev is not None:
            analyzed["parse_meta"]["duplicate_of_batch_id"] = duplicate_prev["id"]
            analyzed["parse_meta"].setdefault("warnings", []).append("duplicate_content_sha256")

        saved = self.store.save_intake_batch(
            analyzed,
            source_type=source_type,
            has_l0_mismatch=bool(analyzed.get("has_l0_mismatch")),
        )
        log.info(
            "logic_intake_analyzed",
            batch_id=saved["id"],
            input_type=saved["input_type"],
            target_symbol=saved["target_symbol"],
            proposed_count=len(saved["proposed_items"]),
            conflict_count=len(saved["detected_conflicts"]),
        )
        return saved

    def get_intake(self, batch_id: str) -> dict[str, Any]:
        self.ensure_bootstrapped()
        batch = self.store.get_intake_batch(batch_id)
        if batch is None:
            raise StoreError("拆解批次不存在", "logic_intake_not_found", 404)
        return batch

    def list_intakes(
        self,
        *,
        review_status: str | None = None,
        target_symbol: str | None = None,
        target_theme_slug: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        items = self.store.list_intake_batches(
            review_status=review_status,
            target_symbol=target_symbol,
            target_theme_slug=target_theme_slug,
            limit=limit,
        )
        return {"items": items, "total": len(items)}

    def commit_intake(self, batch_id: str, body: IntakeCommitRequest) -> dict[str, Any]:
        self.ensure_bootstrapped()
        batch = self.store.get_intake_batch(batch_id)
        if batch is None:
            raise StoreError("拆解批次不存在", "logic_intake_not_found", 404)
        items = (
            [item.model_dump(mode="json") for item in body.proposed_items]
            if body.proposed_items is not None
            else list(batch.get("proposed_items") or [])
        )
        committed = self.store.commit_intake_batch(
            batch_id,
            items=items,
            target_theme_slug=body.target_theme_slug,
            target_symbol=body.target_symbol,
            target_name=body.target_name,
            source_label=body.source_label,
            source_type=body.source_type,
            evidence_tier=body.evidence_tier,
            doc_date=body.doc_date,
            discard=body.discard,
        )
        log.info(
            "logic_intake_committed",
            batch_id=batch_id,
            status=committed["review_status"],
            claim_count=len((committed.get("committed_refs") or {}).get("claim_ids") or []),
        )
        return committed

    def harness_apply(self, batch_id: str, body: HarnessApplyRequest) -> dict[str, Any]:
        """Merge structured Harness investment-committee JSON/Markdown back into intake & entity red-team questions."""
        self.ensure_bootstrapped()
        batch = self.store.get_intake_batch(batch_id)
        if batch is None:
            raise StoreError("拆解批次不存在", "logic_intake_not_found", 404)

        parsed_payload: dict[str, Any] = {}
        if isinstance(body.payload, dict):
            parsed_payload = dict(body.payload)
        elif body.markdown:
            m = _JSON_BLOCK_RE.search(body.markdown)
            if m:
                try:
                    loaded = json.loads(m.group(1))
                    if isinstance(loaded, dict):
                        parsed_payload = loaded
                    elif isinstance(loaded, list):
                        parsed_payload = {"proposed_items": loaded}
                except ValueError:
                    parsed_payload = {}
            if not parsed_payload:
                # Extract bullet questions from Markdown cleanly
                questions = [
                    line.lstrip("-*0123456789. ").strip()
                    for line in body.markdown.splitlines()
                    if ("?" in line or "？" in line) and len(line.strip()) >= 6
                ]
                parsed_payload = {
                    "proposed_items": [
                        {
                            "title": f"投委会深度精拆（{body.perspective or 'committee'}）",
                            "body": body.markdown.strip()[:3000],
                            "claim_kind": "thesis",
                            "evidence_tier": "L2",
                            "stance": "neutral",
                        }
                    ],
                    "red_team_questions": questions[:10],
                }

        existing_items = list(batch.get("proposed_items") or [])
        added_items = 0
        for raw_item in parsed_payload.get("proposed_items") or parsed_payload.get("claims") or []:
            if not isinstance(raw_item, dict):
                continue
            title = str(raw_item.get("title") or "").strip()
            if not title:
                continue
            existing_items.append(
                {
                    "id": f"pi_h_{uuid4().hex[:8]}",
                    "checked": True,
                    "item_type": str(raw_item.get("item_type") or "claim"),
                    "target_kind": str(
                        raw_item.get("target_kind")
                        or ("entity" if batch.get("target_symbol") else "theme")
                    ),
                    "target_id": raw_item.get("target_id")
                    or batch.get("target_symbol")
                    or batch.get("target_theme_slug"),
                    "claim_kind": str(raw_item.get("claim_kind") or "thesis"),
                    "evidence_tier": str(raw_item.get("evidence_tier") or "L2"),
                    "stance": str(raw_item.get("stance") or "neutral"),
                    "title": title[:240],
                    "body": str(raw_item.get("body") or "")[:4000],
                    "verify_metric": str(raw_item.get("verify_metric") or "")[:400],
                    "verify_deadline": raw_item.get("verify_deadline"),
                    "metrics_snapshot": (
                        raw_item.get("metrics_snapshot")
                        if isinstance(raw_item.get("metrics_snapshot"), dict)
                        else {}
                    ),
                    "conflict_claim_ids": [],
                    "severity": str(raw_item.get("severity") or "medium"),
                }
            )
            added_items += 1

        updated_batch = self.store.update_intake_proposed_items(batch_id, existing_items)

        # Merge red_team_questions onto linked entity if available
        raw_questions = (
            parsed_payload.get("red_team_questions") or parsed_payload.get("questions") or []
        )
        updated_entity: dict[str, Any] | None = None
        added_questions = 0
        target_ent_key = body.target_entity_id or batch.get("target_symbol")
        if raw_questions and target_ent_key:
            ent = self.store.get_entity(target_ent_key)
            if ent is not None:
                cur_qs = list(ent.get("red_team_questions") or [])
                existing_texts = {str(q.get("question") or "").strip() for q in cur_qs}
                for q in raw_questions:
                    q_text = (
                        str(q.get("question") or "").strip()
                        if isinstance(q, dict)
                        else str(q).strip()
                    )
                    if not q_text or q_text in existing_texts:
                        continue
                    cur_qs.append(
                        {
                            "id": f"rtq_{uuid4().hex[:8]}",
                            "question": q_text[:1000],
                            "category": (
                                str(q.get("category") or body.perspective or "red_team")
                                if isinstance(q, dict)
                                else (body.perspective or "red_team")
                            ),
                            "asked": False,
                            "answer": "",
                        }
                    )
                    existing_texts.add(q_text)
                    added_questions += 1
                if added_questions > 0:
                    updated_entity = self.store.update_entity(
                        ent["id"], {"red_team_questions": cur_qs}
                    )

        log.info(
            "logic_intake_harness_applied",
            batch_id=batch_id,
            added_items=added_items,
            added_questions=added_questions,
        )
        return {
            "batch": updated_batch,
            "added_items": added_items,
            "added_questions": added_questions,
            "entity": updated_entity,
        }

    # ---------- Sources & Events ----------

    def list_sources(self) -> dict[str, Any]:
        self.ensure_bootstrapped()
        items = self.store.list_sources()
        return {"items": items, "total": len(items)}

    def list_events(
        self,
        *,
        theme_slug: str | None = None,
        symbol: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        items = self.store.list_events(theme_slug=theme_slug, symbol=symbol, status=status)
        return {"items": items, "total": len(items)}

    def create_event(self, body: EventWindowCreate) -> dict[str, Any]:
        self.ensure_bootstrapped()
        created = self.store.create_event(body.model_dump(mode="json"))
        log.info("logic_event_created", event_id=created["id"], event_date=created["event_date"])
        return created

    def update_event(self, event_id: str, body: EventWindowPatch) -> dict[str, Any]:
        self.ensure_bootstrapped()
        updated = self.store.update_event(
            event_id, body.model_dump(mode="json", exclude_unset=True)
        )
        log.info("logic_event_updated", event_id=updated["id"], status=updated["status"])
        return updated

    # ---------- Asset Page Pit-Insights Bidirectional Enrichment ----------

    def enrich_pit_insights(self, symbol: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Enrich `GET /api/research/assets/pit-insights` with Logic OS `wiki_era_slot` & 7D overrides."""
        try:
            self.ensure_bootstrapped()
            norm_sym = normalize_logic_symbol(symbol)
            entity = self.store.get_entity(norm_sym)
        except Exception as exc:  # noqa: BLE001 - never break asset pit-insights endpoint
            log.warning("logic_enrich_pit_insights_failed", error_type=type(exc).__name__)
            return payload

        if entity is None:
            return payload

        theme = (
            self.store.get_theme(entity["primary_theme_slug"])
            if entity.get("primary_theme_slug")
            else None
        )
        rule = entity.get("beta_alpha_rule") or {}
        l2 = entity.get("forensic_layer2") or {}
        danger_l2 = [
            v.get("label") or k
            for k, v in l2.items()
            if isinstance(v, dict) and v.get("status") == "danger"
        ]

        stage_labels = {
            "watchlist_dormant": "跨界观察池·休眠",
            "watchlist_triggered": "跨界观察池·唤醒",
            "tracking": "在研跟踪",
            "core_holding": "真核心·可配底仓",
            "beta_trade_only": "瑕疵沾Beta·禁长拿",
            "blocked_refuted": "高危拦截/已证伪",
        }
        existing_slot = (
            dict(payload.get("wiki_era_slot"))
            if isinstance(payload.get("wiki_era_slot"), dict)
            else {}
        )
        summary_parts = []
        if theme:
            summary_parts.append(f"主线：{theme['name']}（{theme['beta_stage']}）")
        summary_parts.append(
            f"定性：{stage_labels.get(entity['lifecycle_stage'], entity['lifecycle_stage'])}"
        )
        if danger_l2:
            summary_parts.append(f"排雷红灯：{'、'.join(danger_l2[:3])}")
        elif rule.get("compliance_block"):
            summary_parts.append(f"合规拦截：{rule.get('compliance_reason') or '触发硬条款'}")

        payload["wiki_era_slot"] = {
            **existing_slot,
            "status": "linked",
            "slot": existing_slot.get("slot") or "research_wiki_era",
            "symbol": entity["symbol"],
            "entity_id": entity["id"],
            "entity_name": entity["name"],
            "primary_theme_slug": theme["slug"] if theme else None,
            "primary_theme_name": theme["name"] if theme else None,
            "era_label": theme["name"] if theme else existing_slot.get("era_label"),
            "beta_stage": theme["beta_stage"] if theme else None,
            "pricing_power_stage": theme["pricing_power_stage"] if theme else None,
            "valuation_anchor": theme["valuation_anchor"] if theme else "",
            "forbidden_anchor": theme["forbidden_anchor"] if theme else "",
            "lifecycle_stage": entity["lifecycle_stage"],
            "lifecycle_label": stage_labels.get(
                entity["lifecycle_stage"], entity["lifecycle_stage"]
            ),
            "verdict_tier": entity["verdict_tier"],
            "compliance_block": bool(rule.get("compliance_block")),
            "compliance_reason": rule.get("compliance_reason") or "",
            "danger_forensic_items": danger_l2,
            "regime_shift_flag": bool(
                theme and theme["beta_stage"] in {"exhausted", "ebbing", "overseas_suppressed"}
            ),
            "summary": " · ".join(summary_parts),
            "entity_route": f"#/frameworks/entities/{entity['id']}",
            "theme_route": f"#/frameworks/themes/{theme['slug']}" if theme else None,
            "note": "已由 Logic OS 实时同步主线周期、法证定性与七维共振修订",
        }

        overrides = entity.get("seven_dim_overrides") or {}
        payload["logic_resonance_overrides"] = overrides
        payload["logic_entity"] = {
            "id": entity["id"],
            "symbol": entity["symbol"],
            "name": entity["name"],
            "lifecycle_stage": entity["lifecycle_stage"],
            "verdict_tier": entity["verdict_tier"],
            "primary_theme_slug": entity["primary_theme_slug"],
            "revision": entity["revision"],
        }

        if overrides or isinstance(payload.get("seven_dim_resonance"), dict):
            payload["seven_dim_resonance"] = _merge_seven_dim_resonance(
                payload.get("seven_dim_resonance"),
                overrides,
            )

        return payload

    # ---------- Phase 2: 4-Source Consensus Migration Radar ----------

    def get_radar(self, *, refresh: bool = False) -> dict[str, Any]:
        self.ensure_bootstrapped()
        if not refresh:
            cached = self.store.get_latest_radar_snapshot()
            if cached is not None:
                payload = dict(cached["payload"])
                payload["snapshot_id"] = cached["id"]
                payload["computed_at"] = cached["computed_at"]
                payload["cached"] = True
                return payload
        return compute_consensus_radar(
            store=self.store,
            pit=self.pit,
            research=self.research,
        )

    def refresh_radar(self, body: RadarRefreshRequest | None = None) -> dict[str, Any]:
        self.ensure_bootstrapped()
        req = body or RadarRefreshRequest()
        return refresh_consensus_radar(
            store=self.store,
            pit=self.pit,
            research=self.research,
            update_watchlist_flags=req.update_watchlist_flags,
            lookback_days=req.lookback_days,
        )

    # ---------- Phase 2: Cockpit Links & Beta/Alpha Attribution ----------

    def upsert_cockpit_link(self, body: CockpitLinkCreate) -> dict[str, Any]:
        self.ensure_bootstrapped()
        link = self.store.upsert_journal_link(body.model_dump(mode="json"))
        log.info(
            "logic_cockpit_link_upserted",
            entry_id=link["entry_id"],
            symbol=link["symbol"],
            entity_id=link["entity_id"],
            theme_slug=link["theme_slug"],
        )
        return link

    def list_cockpit_links(
        self,
        *,
        symbol: str | None = None,
        entity_id: str | None = None,
        theme_slug: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        items = self.store.list_journal_links(
            symbol=symbol,
            entity_id=entity_id,
            theme_slug=theme_slug,
        )
        return {"items": items, "total": len(items)}

    def enrich_cockpit_journal(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Single-point enrichment called by `GET /api/research/pit-cockpit/journal`."""
        try:
            self.ensure_bootstrapped()
            return enrich_cockpit_journal_entries(store=self.store, entries=entries)
        except Exception as exc:  # noqa: BLE001
            log.warning("logic_enrich_cockpit_journal_failed", error_type=type(exc).__name__)
            return entries

    def recompute_attribution(
        self, body: AttributionRecomputeRequest | None = None
    ) -> dict[str, Any]:
        self.ensure_bootstrapped()
        req = body or AttributionRecomputeRequest()
        return recompute_beta_alpha_attribution(
            store=self.store,
            pit=self.pit,
            entry_ids=req.entry_ids,
            include_claims=req.include_claims,
            horizon_days=req.horizon_days,
            snapshot_overrides=req.snapshot_overrides,
        )

    # ---------- Phase 2: Report Draft Handoff & Reverse Linked Reports ----------

    def _discover_linked_reports(self, *, keywords: list[str]) -> list[dict[str, Any]]:
        """Read-only discovery of linked reports from report_workflows / report_studio / reports."""
        clean_terms = [str(k).strip().lower() for k in keywords if k and len(str(k).strip()) >= 2]
        if not clean_terms:
            return []

        candidates: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        def _check_and_add(
            *,
            rid: str,
            title: str,
            description: str,
            source: str,
            status: str,
            updated_at: Any,
            route: str,
        ) -> None:
            if not rid or rid in seen_ids:
                return
            haystack = f"{rid} {title} {description}".lower()
            matched = next((t for t in clean_terms if t in haystack), None)
            if not matched:
                return
            seen_ids.add(rid)
            candidates.append(
                {
                    "id": rid,
                    "title": title or rid,
                    "source": source,
                    "status": status,
                    "updated_at": updated_at,
                    "route": route,
                    "match_reason": matched,
                }
            )

        # 1. report_workflows
        wf_mgr = getattr(self.research, "report_workflows", None)
        if wf_mgr is not None and callable(getattr(wf_mgr, "list", None)):
            try:
                for wf in wf_mgr.list() or []:
                    if not isinstance(wf, dict):
                        continue
                    wid = str(wf.get("id") or "")
                    _check_and_add(
                        rid=wid,
                        title=str(wf.get("name") or wid),
                        description=str(wf.get("description") or ""),
                        source="report_workflow",
                        status=str(wf.get("status") or "active"),
                        updated_at=wf.get("updated_at"),
                        route="#/reports",
                    )
            except Exception as exc:  # noqa: BLE001
                log.debug("logic_linked_reports_workflows_skipped", error_type=type(exc).__name__)

        # 2. report_studio
        studio = getattr(self.research, "report_studio", None)
        if studio is not None and callable(getattr(studio, "list_projects", None)):
            try:
                for proj in studio.list_projects() or []:
                    if not isinstance(proj, dict):
                        continue
                    pid = str(proj.get("id") or "")
                    _check_and_add(
                        rid=pid,
                        title=str(proj.get("title") or proj.get("name") or pid),
                        description=str(proj.get("description") or ""),
                        source="report_studio",
                        status=str(proj.get("status") or "active"),
                        updated_at=proj.get("updated_at"),
                        route="#/reports",
                    )
            except Exception as exc:  # noqa: BLE001
                log.debug("logic_linked_reports_studio_skipped", error_type=type(exc).__name__)

        # 3. optional self.research.reports facade (runtime or tests)
        reports_svc = getattr(self.research, "reports", None)
        if reports_svc is not None:
            raw_list: list[Any] = []
            try:
                if callable(getattr(reports_svc, "list", None)):
                    res = reports_svc.list()
                    raw_list = res.get("items", []) if isinstance(res, dict) else list(res or [])
                elif callable(getattr(reports_svc, "list_reports", None)):
                    res = reports_svc.list_reports()
                    raw_list = res.get("items", []) if isinstance(res, dict) else list(res or [])
                elif callable(getattr(reports_svc, "list_projects", None)):
                    res = reports_svc.list_projects()
                    raw_list = res.get("items", []) if isinstance(res, dict) else list(res or [])
            except Exception as exc:  # noqa: BLE001
                log.debug("logic_linked_reports_facade_skipped", error_type=type(exc).__name__)
                raw_list = []

            for rep in raw_list:
                if not isinstance(rep, dict):
                    continue
                rid = str(rep.get("id") or rep.get("report_id") or "")
                _check_and_add(
                    rid=rid,
                    title=str(rep.get("title") or rep.get("name") or rid),
                    description=str(
                        rep.get("description")
                        or rep.get("summary")
                        or rep.get("symbol")
                        or rep.get("theme_slug")
                        or ""
                    ),
                    source="reports",
                    status=str(rep.get("status") or "ready"),
                    updated_at=rep.get("updated_at") or rep.get("created_at"),
                    route=str(rep.get("route") or "#/reports"),
                )

        return candidates[:12]

    def build_report_draft_handoff(self, body: ReportDraftHandoffRequest) -> dict[str, Any]:
        """Build a rich structured Markdown research report draft from a Logic Theme or Entity."""
        self.ensure_bootstrapped()
        draft_id = f"drf_{uuid4().hex[:16]}"
        created_at = utc_now_iso()
        sections: list[dict[str, str]] = []

        if body.target_kind == "theme":
            detail = self.get_theme(body.target_id)
            theme = detail["theme"]
            title = body.title or f"{theme['name']} · 主线深度研究草稿"

            thesis_lines = [
                f"- **主线标识**：`{theme['slug']}`（域：{theme['domain']}）",
                f"- **核心问题**：{theme['question'] or '待补充'}",
                f"- **周期阶段 (Beta Stage)**：`{theme['beta_stage']}`",
                f"- **定价权结构**：`{theme['pricing_power_stage']}`",
                f"- **周期研判笔记**：{theme['beta_note'] or '暂无'}",
            ]
            sections.append(
                {
                    "id": "thesis",
                    "title": "一、核心研究问题与周期定位",
                    "content": "\n".join(thesis_lines),
                }
            )

            anchor_lines = [
                f"- **正确估值锚**：{theme['valuation_anchor'] or '待设定'}",
                f"- **估值禁忌清单**：{theme['forbidden_anchor'] or '待设定'}",
                f"- **传导链条**：{' → '.join(theme.get('chain') or []) or '待补充'}",
                f"- **对应申万一级行业**：{'、'.join(theme.get('sw1_industries') or []) or '未映射'}",
            ]
            for q in detail.get("global_anchor_quotes") or []:
                status_tag = (
                    "手工跟踪 (manual_only)"
                    if q.get("status") == "manual_only"
                    else (
                        f"最新 {q.get('close')} ({q.get('pct_chg'):+.1f}%)"
                        if q.get("status") == "live" and q.get("pct_chg") is not None
                        else "暂不可用"
                    )
                )
                anchor_lines.append(
                    f"- **海外锚 {q.get('name')} ({q.get('symbol')})**：{status_tag} · {q.get('role') or ''}"
                )
            sections.append(
                {
                    "id": "valuation_and_anchors",
                    "title": "二、估值锚、禁忌与海外定价锚",
                    "content": "\n".join(anchor_lines),
                }
            )

            node_lines = [
                f"- **[{n['level']}][{n['stance']}/{n['status']}] {n['title']}**：{n['thesis']}"
                + (f"（截止 {n['verify_deadline']}）" if n.get("verify_deadline") else "")
                for n in (detail.get("nodes") or [])
            ]
            sections.append(
                {
                    "id": "logic_tree",
                    "title": "三、核心逻辑推演树",
                    "content": "\n".join(node_lines) or "- 暂未拆解逻辑节点",
                }
            )

            ent_lines = [
                f"- **{e['name']} ({e['symbol']})**：阶段 `{e['lifecycle_stage']}` · 定性 `{e['verdict_tier']}`"
                for e in (detail.get("entities") or [])
            ]
            sections.append(
                {
                    "id": "entities",
                    "title": "四、主线核心与边缘标的矩阵",
                    "content": "\n".join(ent_lines) or "- 暂未挂接标的",
                }
            )

            cal_lines: list[str] = []
            for ev in detail.get("events") or []:
                cal_lines.append(
                    f"- [{ev['event_date']}][{ev['severity']}] {ev['title']}：{ev['summary']}"
                )
            for c in detail.get("claims") or []:
                if c.get("verify_deadline"):
                    cal_lines.append(
                        f"- [{c['verify_deadline']}][{c['status']}] {c['title']}（指标：{c['verify_metric'] or '待补充'}）"
                    )
            sections.append(
                {
                    "id": "falsification_calendar",
                    "title": "五、证伪日历与硬事件窗口",
                    "content": "\n".join(cal_lines) or "- 暂无已登记证伪日历",
                }
            )

            conf_lines = [
                f"- **{cg['target_label']}**：多方 {len(cg['bullish_claims'])} 条 vs 空方 {len(cg['bearish_claims'])} 条"
                for cg in (detail.get("conflict_groups") or [])
            ]
            sections.append(
                {
                    "id": "conflicts",
                    "title": "六、未解决多空分歧",
                    "content": "\n".join(conf_lines) or "- 当前无未解决多空冲突",
                }
            )

            markdown_parts = [f"# {title}", ""]
            for sec in sections:
                markdown_parts.extend([f"## {sec['title']}", "", sec["content"], ""])

            log.info(
                "logic_report_draft_generated",
                draft_id=draft_id,
                target_kind="theme",
                target_id=theme["slug"],
            )
            return {
                "draft_id": draft_id,
                "title": title,
                "target_kind": "theme",
                "target_id": theme["slug"],
                "symbol": None,
                "theme_slug": theme["slug"],
                "markdown": "\n".join(markdown_parts).strip(),
                "sections": sections,
                "suggested_route": "#/reports?from=logic",
                "created_at": created_at,
            }

        # target_kind == "entity"
        detail = self.get_entity(body.target_id)
        ent = detail["entity"]
        theme = detail.get("primary_theme")
        l1 = detail.get("layer1_pit") or {}
        l2 = detail.get("forensic_layer2") or {}
        res7 = detail.get("seven_dim_resonance") or {}
        title = body.title or f"{ent['name']} ({ent['symbol']}) · 个股逻辑与排雷研究草稿"

        thesis_lines = [
            f"- **标的**：{ent['name']} (`{ent['symbol']}`)",
            f"- **归属主线**：{theme['name'] + ' (' + theme['beta_stage'] + ')' if theme else '未归属主线'}",
            f"- **生命周期阶段**：`{ent['lifecycle_stage']}` · **定性分层**：`{ent['verdict_tier']}`",
        ]
        if theme:
            thesis_lines.append(f"- **主线估值锚**：{theme.get('valuation_anchor') or '待设定'}")
            thesis_lines.append(f"- **主线估值禁忌**：{theme.get('forbidden_anchor') or '待设定'}")
        for bp in ent.get("business_purity") or []:
            pct_str = f"{bp['revenue_pct']}%" if bp.get("revenue_pct") is not None else "待核实"
            thesis_lines.append(
                f"- **业务纯度·{bp['segment']}**：占比 {pct_str}（{bp['direction']}）{bp.get('note') or ''}"
            )
        sections.append(
            {
                "id": "thesis",
                "title": "一、核心定性与估值锚",
                "content": "\n".join(thesis_lines),
            }
        )

        # L0 crosscheck + Layer-1 financial snapshot
        l0_lines = [
            f"- **L0 财报核验状态**：`{l1.get('l0_status', 'L0_UNVERIFIED')}`（来源：{l1.get('source', 'unavailable')}）"
        ]
        latest_fin = l1.get("latest_financial")
        if isinstance(latest_fin, dict):
            l0_lines.append(
                f"- **最新 PIT 报告期 ({latest_fin.get('business_date')})**：营收 {latest_fin.get('revenue_yi')} 亿，归母净利 {latest_fin.get('net_profit_yi')} 亿，ROE {latest_fin.get('roe_pct')}%，毛利率 {latest_fin.get('gross_margin_pct')}%"
            )
        for batch in (detail.get("intakes") or [])[:3]:
            checks = batch.get("l0_crosscheck") or []
            if checks:
                mismatch = sum(1 for x in checks if x.get("status") == "mismatch")
                l0_lines.append(
                    f"- **投料《{batch['title']}》L0 撞库**：共核验 {len(checks)} 项，偏离/注水 {mismatch} 项"
                )
        sections.append(
            {
                "id": "l0_crosscheck",
                "title": "二、L0 财报底盘与投料撞库核验",
                "content": "\n".join(l0_lines),
            }
        )

        # Forensic summary (Layer 1 + Layer 2)
        forensic_lines: list[str] = []
        veto = l1.get("veto") or {}
        forensic_lines.append(
            f"- **一层 PIT 一票否决**：{'已触发：' + ' / '.join(veto.get('reasons') or []) if veto.get('is_vetoed') else '未触发'}"
        )
        for rf in l1.get("red_flags") or []:
            forensic_lines.append(
                f"- **[一层红旗/{rf.get('severity')}] {rf.get('label')}**：{rf.get('detail')}"
            )
        for code, item in l2.items():
            if isinstance(item, dict) and item.get("status") in {"danger", "warn"}:
                forensic_lines.append(
                    f"- **[二层法证/{item['status']}] {item.get('label') or code}**：{item.get('note') or item.get('evidence') or ''}"
                )
        rule = ent.get("beta_alpha_rule") or {}
        if rule.get("compliance_block"):
            forensic_lines.append(
                f"- **合规/硬条款拦截**：{rule.get('compliance_reason') or '触发硬条款拦截'}"
            )
        if len(forensic_lines) == 1:
            forensic_lines.append("- 二层法证清单暂未检出红灯项")
        sections.append(
            {
                "id": "forensic",
                "title": "三、两层法证排雷摘要",
                "content": "\n".join(forensic_lines),
            }
        )

        # 7D resonance
        res_lines = [f"- **七维共振综合分**：{res7.get('composite_score')}"]
        for dim_id, dim in (res7.get("dimensions") or {}).items():
            if isinstance(dim, dict):
                res_lines.append(
                    f"- **{dim_id}**：{dim.get('stance')}（分数 {dim.get('score')}，来源 {dim.get('source')}）{(' · ' + dim['evidence']) if dim.get('evidence') else ''}"
                )
        sections.append(
            {
                "id": "resonance",
                "title": "四、七维共振结构",
                "content": "\n".join(res_lines),
            }
        )

        # Falsification calendar / claims
        claim_lines = [
            f"- **[{c['claim_kind']}][{c['stance']}/{c['status']}] {c['title']}**"
            + (f"（证伪指标：{c['verify_metric']}）" if c.get("verify_metric") else "")
            + (f"（截止：{c['verify_deadline']}）" if c.get("verify_deadline") else "")
            for c in (detail.get("claims") or [])
        ]
        sections.append(
            {
                "id": "falsification_calendar",
                "title": "五、核心命题与证伪日历",
                "content": "\n".join(claim_lines) or "- 暂无挂钩命题",
            }
        )

        # Conflicts
        conf_lines = [
            f"- **冲突组 `{cg['conflict_group_id']}`**：多方 {len(cg['bullish_claims'])} 条 vs 空方 {len(cg['bearish_claims'])} 条"
            for cg in (detail.get("conflict_groups") or [])
        ]
        sections.append(
            {
                "id": "conflicts",
                "title": "六、多空冲突与裁决记录",
                "content": "\n".join(conf_lines) or "- 当前无未解决多空分歧",
            }
        )

        # Red-team questions
        rtq_lines = [
            f"- [{'x' if q.get('asked') else ' '}] {q['question']}"
            + (f" — 答复：{q['answer']}" if q.get("answer") else "")
            for q in (detail.get("red_team_questions") or [])
        ]
        sections.append(
            {
                "id": "red_team",
                "title": "七、红队反方质询清单",
                "content": "\n".join(rtq_lines) or "- 暂无红队问题",
            }
        )

        markdown_parts = [f"# {title}", ""]
        for sec in sections:
            markdown_parts.extend([f"## {sec['title']}", "", sec["content"], ""])

        log.info(
            "logic_report_draft_generated",
            draft_id=draft_id,
            target_kind="entity",
            target_id=ent["id"],
            symbol=ent["symbol"],
        )
        return {
            "draft_id": draft_id,
            "title": title,
            "target_kind": "entity",
            "target_id": ent["id"],
            "symbol": ent["symbol"],
            "theme_slug": theme["slug"] if theme else ent.get("primary_theme_slug"),
            "markdown": "\n".join(markdown_parts).strip(),
            "sections": sections,
            "suggested_route": "#/reports?from=logic",
            "created_at": created_at,
        }
