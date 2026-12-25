"""R25.5 Capabilities Depth: L0-L4 industry coverage map, framework inheritance, skill wizard."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.observability import get_logger

from . import PlatformV3Error

log = get_logger(__name__)

LEVEL_ORDER = ("L0", "L1", "L2", "L3", "L4")
LEVEL_WEIGHTS = {"L0": 0, "L1": 25, "L2": 50, "L3": 75, "L4": 100}
LEVEL_DESCRIPTIONS = {
    "L0": "uncovered_registered",
    "L1": "basic_templates",
    "L2": "sector_indicators",
    "L3": "validated_frameworks",
    "L4": "production_evaluated",
}

DEFAULT_INDUSTRY_SEEDS: tuple[dict[str, Any], ...] = (
    {
        "industry_id": "sw_banking",
        "name": "银行",
        "taxonomy": "SW",
        "gics_equivalent": "4010 Banks",
        "level": "L4",
        "target_level": "L4",
        "strategic_weight": 1.0,
        "upstream": ["macro_liquidity", "central_bank_policy"],
        "downstream": ["real_estate", "manufacturing", "household_credit"],
        "data_coverage": ["nim", "npl_ratio", "provision_coverage", "cet1_ratio"],
        "method_coverage": ["pb_roe_valuation", "asset_quality_audit", "deposit_cost_breakdown"],
        "validation_status": "production_evaluated",
        "missing_data": [],
        "missing_methods": [],
        "missing_validation": [],
    },
    {
        "industry_id": "sw_semiconductors",
        "name": "半导体",
        "taxonomy": "SW",
        "gics_equivalent": "4530 Semiconductors",
        "level": "L3",
        "target_level": "L4",
        "strategic_weight": 1.0,
        "upstream": ["eda_ip", "lithography_equipment", "silicon_wafers"],
        "downstream": ["ai_servers", "consumer_electronics", "automotive_electronics"],
        "data_coverage": ["wafer_utilization", "inventory_days", "capex_cycle"],
        "method_coverage": ["cycle_positioning", "node_migration_model"],
        "validation_status": "backtested_partial",
        "missing_data": ["foundry_spot_wafer_pricing"],
        "missing_methods": [],
        "missing_validation": ["full_cycle_out_of_sample_audit"],
    },
    {
        "industry_id": "sw_liquor",
        "name": "白酒",
        "taxonomy": "SW",
        "gics_equivalent": "3020 Beverages",
        "level": "L3",
        "target_level": "L4",
        "strategic_weight": 0.9,
        "upstream": ["sorghum_grain", "packaging_glass"],
        "downstream": ["distributors", "banquet_consumption"],
        "data_coverage": ["wholesale_price", "contract_liabilities", "channel_inventory"],
        "method_coverage": ["price_tier_laddering", "dealer_margin_check"],
        "validation_status": "historical_cases_verified",
        "missing_data": ["regional_sell_through_high_freq"],
        "missing_methods": [],
        "missing_validation": ["multi_year_recession_stress"],
    },
    {
        "industry_id": "sw_new_energy_battery",
        "name": "动力电池与新能源",
        "taxonomy": "SW",
        "gics_equivalent": "2010 Electrical Equipment",
        "level": "L2",
        "target_level": "L4",
        "strategic_weight": 0.95,
        "upstream": ["lithium_carbonate", "cathode_anode", "separators"],
        "downstream": ["ev_oems", "energy_storage_systems"],
        "data_coverage": ["gwh_installations", "lithium_spot_price"],
        "method_coverage": ["unit_gwh_economics"],
        "validation_status": "template_only",
        "missing_data": ["overseas_plant_yield_rate", "second_tier_capacity_schedule"],
        "missing_methods": ["supply_demand_balance_model"],
        "missing_validation": ["historical_cycle_validation"],
    },
    {
        "industry_id": "gics_software_ai",
        "name": "Enterprise Software & AI",
        "taxonomy": "GICS",
        "gics_equivalent": "4510 Software",
        "level": "L2",
        "target_level": "L3",
        "strategic_weight": 0.9,
        "upstream": ["gpu_compute_cloud", "foundation_models"],
        "downstream": ["enterprise_it", "vertical_workflows"],
        "data_coverage": ["arr_growth", "net_dollar_retention", "rule_of_40"],
        "method_coverage": ["saas_unit_economics"],
        "validation_status": "template_only",
        "missing_data": ["seat_vs_usage_mix"],
        "missing_methods": ["ai_inference_gross_margin_model"],
        "missing_validation": ["cohort_retention_audit"],
    },
    {
        "industry_id": "sw_pharma_biotech",
        "name": "医药生物",
        "taxonomy": "SW",
        "gics_equivalent": "3520 Pharmaceuticals & Biotech",
        "level": "L1",
        "target_level": "L3",
        "strategic_weight": 0.85,
        "upstream": ["cdmo_cro", "api_intermediates"],
        "downstream": ["hospitals", "medical_insurance_fund"],
        "data_coverage": ["rd_expense_ratio"],
        "method_coverage": ["generic_company_template"],
        "validation_status": "unvalidated",
        "missing_data": ["clinical_pipeline_milestones", "nrdl_pricing_cuts"],
        "missing_methods": ["rnpv_pipeline_valuation"],
        "missing_validation": ["pipeline_approval_calibration"],
    },
    {
        "industry_id": "sw_shipping",
        "name": "航运港口",
        "taxonomy": "SW",
        "gics_equivalent": "2030 Marine Transportation",
        "level": "L1",
        "target_level": "L3",
        "strategic_weight": 0.65,
        "upstream": ["shipbuilding", "bunker_fuel"],
        "downstream": ["global_trade", "commodity_logistics"],
        "data_coverage": ["scfi_bdi_freight"],
        "method_coverage": ["generic_cyclical_template"],
        "validation_status": "unvalidated",
        "missing_data": ["orderbook_to_fleet_ratio", "scrapping_rate"],
        "missing_methods": ["ton_mile_supply_model"],
        "missing_validation": ["freight_cycle_replay"],
    },
    {
        "industry_id": "gics_utilities_power",
        "name": "Electric Utilities & Grid",
        "taxonomy": "GICS",
        "gics_equivalent": "5510 Utilities",
        "level": "L0",
        "target_level": "L2",
        "strategic_weight": 0.7,
        "upstream": ["thermal_coal", "hydro_wind_solar", "grid_transformers"],
        "downstream": ["industrial_load", "ai_datacenters"],
        "data_coverage": [],
        "method_coverage": [],
        "validation_status": "unvalidated",
        "missing_data": ["utilization_hours", "on_grid_tariff", "coal_spread"],
        "missing_methods": ["regulated_asset_base_valuation"],
        "missing_validation": ["dividend_yield_stress"],
    },
)


class IndustryCoverageMap:
    """L0-L4 full-industry coverage map with coverage metrics and prioritized gap ranking."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS industry_coverage (
                industry_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """)
        return conn

    def _load_all(self) -> dict[str, dict[str, Any]]:
        entries = {item["industry_id"]: dict(item) for item in DEFAULT_INDUSTRY_SEEDS}
        if self.db_path.exists():
            with self._connect() as conn:
                for row in conn.execute("SELECT industry_id, payload_json FROM industry_coverage"):
                    entries[row["industry_id"]] = json.loads(row["payload_json"])
        return entries

    def upsert_industry(self, entry: dict[str, Any]) -> dict[str, Any]:
        industry_id = str(entry.get("industry_id") or "").strip()
        name = str(entry.get("name") or "").strip()
        taxonomy = str(entry.get("taxonomy") or "SW").strip().upper()
        level = str(entry.get("level") or "L0").strip().upper()
        target_level = str(entry.get("target_level") or "L3").strip().upper()
        if not industry_id or not name:
            raise PlatformV3Error(
                "industry_id 与 name 不能为空", code="invalid_industry", status=400
            )
        if taxonomy not in {"SW", "GICS", "CUSTOM"}:
            raise PlatformV3Error("taxonomy 仅支持 SW、GICS 或 CUSTOM", code="invalid_taxonomy")
        if level not in LEVEL_WEIGHTS or target_level not in LEVEL_WEIGHTS:
            raise PlatformV3Error("行业成熟度等级必须为 L0-L4", code="invalid_level", status=400)
        weight = float(entry.get("strategic_weight", 0.5))
        if not (0.0 <= weight <= 2.0):
            raise PlatformV3Error("strategic_weight 必须在 [0, 2]", code="invalid_weight")

        record = {
            "industry_id": industry_id,
            "name": name,
            "taxonomy": taxonomy,
            "gics_equivalent": entry.get("gics_equivalent"),
            "level": level,
            "target_level": target_level,
            "strategic_weight": weight,
            "upstream": list(entry.get("upstream") or []),
            "downstream": list(entry.get("downstream") or []),
            "data_coverage": list(entry.get("data_coverage") or []),
            "method_coverage": list(entry.get("method_coverage") or []),
            "validation_status": str(entry.get("validation_status") or "unvalidated"),
            "missing_data": list(entry.get("missing_data") or []),
            "missing_methods": list(entry.get("missing_methods") or []),
            "missing_validation": list(entry.get("missing_validation") or []),
        }
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO industry_coverage (industry_id, payload_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (industry_id, json.dumps(record, ensure_ascii=False, sort_keys=True), now),
            )
        return record

    def get_map(
        self,
        *,
        taxonomy: str | None = None,
        min_level: str | None = None,
    ) -> dict[str, Any]:
        if min_level is not None and min_level.upper() not in LEVEL_WEIGHTS:
            raise PlatformV3Error("min_level 必须为 L0-L4", code="invalid_level", status=400)
        min_idx = LEVEL_ORDER.index(min_level.upper()) if min_level else 0
        all_entries = self._load_all()
        filtered: list[dict[str, Any]] = []
        for item in sorted(all_entries.values(), key=lambda x: x["industry_id"]):
            if taxonomy and item["taxonomy"].upper() != taxonomy.upper():
                continue
            if LEVEL_ORDER.index(item["level"]) < min_idx:
                continue
            enriched = dict(item)
            enriched["level_label"] = LEVEL_DESCRIPTIONS[item["level"]]
            filtered.append(enriched)

        dist = {lvl: 0 for lvl in LEVEL_ORDER}
        for item in filtered:
            dist[item["level"]] += 1

        total = len(filtered)
        coverage_score = (
            round(sum(LEVEL_WEIGHTS[i["level"]] for i in filtered) / total, 2) if total else 0.0
        )
        l2_plus = sum(1 for i in filtered if LEVEL_ORDER.index(i["level"]) >= 2)
        l3_plus = sum(1 for i in filtered if LEVEL_ORDER.index(i["level"]) >= 3)

        gaps: list[dict[str, Any]] = []
        for item in filtered:
            cur_idx = LEVEL_ORDER.index(item["level"])
            tgt_idx = LEVEL_ORDER.index(item["target_level"])
            level_gap = max(0, tgt_idx - cur_idx)
            missing_total = (
                len(item["missing_data"])
                + len(item["missing_methods"])
                + len(item["missing_validation"])
            )
            if level_gap == 0 and missing_total == 0:
                continue
            priority_score = round(
                (level_gap * 30.0 + missing_total * 8.0) * float(item["strategic_weight"]),
                2,
            )
            gaps.append(
                {
                    "industry_id": item["industry_id"],
                    "name": item["name"],
                    "taxonomy": item["taxonomy"],
                    "current_level": item["level"],
                    "target_level": item["target_level"],
                    "level_gap": level_gap,
                    "priority_score": priority_score,
                    "missing_data": item["missing_data"],
                    "missing_methods": item["missing_methods"],
                    "missing_validation": item["missing_validation"],
                }
            )
        gaps.sort(key=lambda g: (-g["priority_score"], g["industry_id"]))

        return {
            "taxonomy_filter": taxonomy.upper() if taxonomy else "ALL",
            "total_industries": total,
            "level_distribution": dist,
            "coverage_score": coverage_score,
            "l2_plus_ratio": round(l2_plus / total, 4) if total else 0.0,
            "l3_plus_ratio": round(l3_plus / total, 4) if total else 0.0,
            "industries": filtered,
            "prioritized_gaps": gaps,
        }


VALID_OVERRIDE_ACTIONS = frozenset(
    {"inherit", "supplement", "replace", "exclude", "parallel", "conflict"}
)


class FrameworkInheritanceResolver:
    """Resolves base -> industry -> segment/company frameworks with full conflict disclosure."""

    def resolve(
        self,
        *,
        base_framework: dict[str, Any],
        industry_override: dict[str, Any] | None = None,
        company_adaptation: dict[str, Any] | None = None,
        segment_adaptations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        base_id = str(base_framework.get("framework_id") or "base").strip()
        base_rules = base_framework.get("rules") or []
        if not isinstance(base_rules, list) or not base_rules:
            raise PlatformV3Error("基础框架必须包含至少一条规则", code="invalid_base_framework")

        resolved = self._resolve_chain(
            base_id=base_id,
            base_rules=base_rules,
            layers=[
                ("industry", industry_override),
                ("company", company_adaptation),
            ],
        )

        segments_out: list[dict[str, Any]] = []
        for seg in segment_adaptations or []:
            seg_name = str(seg.get("segment_name") or "unnamed_segment").strip()
            seg_resolved = self._resolve_chain(
                base_id=base_id,
                base_rules=base_rules,
                layers=[
                    ("industry", industry_override),
                    ("segment", seg),
                    ("company", company_adaptation),
                ],
            )
            segments_out.append(
                {
                    "segment_name": seg_name,
                    "revenue_share": seg.get("revenue_share"),
                    **seg_resolved,
                }
            )

        return {
            "base_framework_id": base_id,
            "industry_override_id": (industry_override or {}).get("override_id"),
            "company_adaptation_id": (company_adaptation or {}).get("adaptation_id"),
            **resolved,
            "segment_resolutions": segments_out,
        }

    def _resolve_chain(
        self,
        *,
        base_id: str,
        base_rules: list[dict[str, Any]],
        layers: list[tuple[str, dict[str, Any] | None]],
    ) -> dict[str, Any]:
        active: dict[str, dict[str, Any]] = {}
        excluded: list[dict[str, Any]] = []
        parallel: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        trace: list[dict[str, Any]] = []

        for rule in base_rules:
            rid = str(rule.get("rule_id") or "").strip()
            if not rid:
                raise PlatformV3Error("规则缺少 rule_id", code="invalid_rule")
            entry = {
                "rule_id": rid,
                "title": str(rule.get("title") or rid),
                "category": str(rule.get("category") or "general"),
                "guidance": str(rule.get("guidance") or ""),
                "caliber": rule.get("caliber"),
                "origin_layer": "base",
                "disposition": "inherited",
                "source_id": base_id,
            }
            active[rid] = entry
            trace.append(
                {"layer": "base", "rule_id": rid, "action": "inherit", "status": "applied"}
            )

        for layer_name, layer_doc in layers:
            if not layer_doc:
                continue
            layer_source_id = str(
                layer_doc.get("override_id")
                or layer_doc.get("adaptation_id")
                or layer_doc.get("segment_name")
                or layer_name
            )
            for mod in layer_doc.get("rules") or []:
                rid = str(mod.get("rule_id") or "").strip()
                action = str(mod.get("action") or "supplement").strip().lower()
                if not rid or action not in VALID_OVERRIDE_ACTIONS:
                    raise PlatformV3Error(
                        f"无效的规则覆盖动作: {action}", code="invalid_override_action"
                    )
                rationale = str(mod.get("rationale") or "").strip()
                incoming = {
                    "rule_id": rid,
                    "title": str(mod.get("title") or rid),
                    "category": str(mod.get("category") or "general"),
                    "guidance": str(mod.get("guidance") or ""),
                    "caliber": mod.get("caliber"),
                    "origin_layer": layer_name,
                    "disposition": action,
                    "source_id": layer_source_id,
                    "rationale": rationale,
                }
                existing = active.get(rid)

                if action == "inherit":
                    trace.append(
                        {"layer": layer_name, "rule_id": rid, "action": "inherit", "status": "kept"}
                    )
                    continue

                if action == "conflict":
                    conflicts.append(
                        {
                            "rule_id": rid,
                            "layer": layer_name,
                            "conflict_reason": rationale or "explicit_caliber_conflict",
                            "base_rule": existing,
                            "incoming_rule": incoming,
                            "resolution_required": True,
                        }
                    )
                    if existing is not None:
                        existing["conflict_disclosed"] = True
                    trace.append(
                        {
                            "layer": layer_name,
                            "rule_id": rid,
                            "action": "conflict",
                            "status": "disclosed_no_silent_drop",
                        }
                    )
                    continue

                if action == "supplement":
                    if existing is not None:
                        # Rule ID collision without explicit replace/parallel -> disclose conflict!
                        conflicts.append(
                            {
                                "rule_id": rid,
                                "layer": layer_name,
                                "conflict_reason": "supplement_collides_with_existing_rule",
                                "base_rule": existing,
                                "incoming_rule": incoming,
                                "resolution_required": True,
                            }
                        )
                        existing["conflict_disclosed"] = True
                        trace.append(
                            {
                                "layer": layer_name,
                                "rule_id": rid,
                                "action": "supplement",
                                "status": "conflict_disclosed",
                            }
                        )
                    else:
                        active[rid] = incoming
                        trace.append(
                            {
                                "layer": layer_name,
                                "rule_id": rid,
                                "action": "supplement",
                                "status": "added",
                            }
                        )
                    continue

                if action == "replace":
                    if existing is None:
                        conflicts.append(
                            {
                                "rule_id": rid,
                                "layer": layer_name,
                                "conflict_reason": "replace_target_missing",
                                "base_rule": None,
                                "incoming_rule": incoming,
                                "resolution_required": True,
                            }
                        )
                        trace.append(
                            {
                                "layer": layer_name,
                                "rule_id": rid,
                                "action": "replace",
                                "status": "conflict_target_missing",
                            }
                        )
                    elif not rationale:
                        conflicts.append(
                            {
                                "rule_id": rid,
                                "layer": layer_name,
                                "conflict_reason": "replace_missing_rationale",
                                "base_rule": existing,
                                "incoming_rule": incoming,
                                "resolution_required": True,
                            }
                        )
                        existing["conflict_disclosed"] = True
                        trace.append(
                            {
                                "layer": layer_name,
                                "rule_id": rid,
                                "action": "replace",
                                "status": "conflict_missing_rationale",
                            }
                        )
                    else:
                        incoming["replaces_layer"] = existing["origin_layer"]
                        incoming["replaced_rule"] = existing
                        active[rid] = incoming
                        trace.append(
                            {
                                "layer": layer_name,
                                "rule_id": rid,
                                "action": "replace",
                                "status": "replaced",
                                "rationale": rationale,
                            }
                        )
                    continue

                if action == "exclude":
                    if existing is None:
                        trace.append(
                            {
                                "layer": layer_name,
                                "rule_id": rid,
                                "action": "exclude",
                                "status": "already_absent",
                            }
                        )
                    else:
                        removed = active.pop(rid)
                        excluded.append(
                            {
                                "rule_id": rid,
                                "excluded_by_layer": layer_name,
                                "reason": rationale or "inapplicable_to_sector",
                                "original_rule": removed,
                            }
                        )
                        trace.append(
                            {
                                "layer": layer_name,
                                "rule_id": rid,
                                "action": "exclude",
                                "status": "excluded",
                                "reason": rationale or "inapplicable_to_sector",
                            }
                        )
                    continue

                if action == "parallel":
                    parallel.append(
                        {
                            "rule_id": rid,
                            "primary_rule": existing,
                            "parallel_rule": incoming,
                            "rationale": rationale or "cross_validation",
                        }
                    )
                    if existing is not None:
                        existing["has_parallel_rule"] = True
                    else:
                        active[rid] = incoming
                    trace.append(
                        {
                            "layer": layer_name,
                            "rule_id": rid,
                            "action": "parallel",
                            "status": "paired",
                        }
                    )

        effective_rules = list(active.values())
        return {
            "effective_rules": effective_rules,
            "excluded_rules": excluded,
            "parallel_rules": parallel,
            "conflicts": conflicts,
            "has_conflicts": bool(conflicts),
            "counts": {
                "effective": len(effective_rules),
                "inherited": sum(1 for r in effective_rules if r["disposition"] == "inherited"),
                "supplemented": sum(1 for r in effective_rules if r["disposition"] == "supplement"),
                "replaced": sum(1 for r in effective_rules if r["disposition"] == "replace"),
                "excluded": len(excluded),
                "parallel": len(parallel),
                "conflicts": len(conflicts),
            },
            "audit_trace": trace,
        }


MAX_ASSET_FILES = 64
MAX_SINGLE_FILE_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_or_sk_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_pem", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "hardcoded_secret_assignment",
        re.compile(
            r"(?i)(?:api_key|secret_key|access_token|password)\s*[:=]\s*['\"][A-Za-z0-9_\-/.+=]{16,}['\"]"
        ),
    ),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{24,}\b")),
)
_NETWORK_HINT_RE = re.compile(
    r"\b(?:https?://|requests\.|httpx\.|urllib\.request|curl\s)", re.IGNORECASE
)
_PATH_TRAVERSAL_REF_RE = re.compile(r"(?:^|[\s(\"'`])(?:\.\./|\.\.\\|/etc/|/Users/|~/)")
_TEXT_EXTENSIONS = frozenset({".md", ".txt", ".py", ".json", ".yaml", ".yml", ".sh", ".mjs", ".js"})


def _parse_skill_frontmatter(text: str) -> tuple[dict[str, Any], str, list[str]]:
    """Deterministic YAML-subset frontmatter parser (zero external deps)."""
    errors: list[str] = []
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return {}, text, ["missing_frontmatter_header"]
    lines = text.splitlines()
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text, ["unterminated_frontmatter"]

    meta: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in lines[1:end_idx]:
        if not raw_line.strip() or raw_line.strip().startswith("#"):
            continue
        if raw_line.startswith(("  - ", "- ")) and current_list_key is not None:
            val = raw_line.strip()[2:].strip().strip("'\"")
            meta.setdefault(current_list_key, []).append(val)
            continue
        if ":" not in raw_line:
            errors.append(f"malformed_frontmatter_line:{raw_line[:32]}")
            continue
        key, raw_val = raw_line.split(":", 1)
        key = key.strip()
        val = raw_val.strip()
        if not val:
            meta[key] = []
            current_list_key = key
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            items = [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]
            meta[key] = items
            current_list_key = None
        else:
            meta[key] = val.strip("'\"")
            current_list_key = None

    body = "\n".join(lines[end_idx + 1 :])
    return meta, body, errors


class LocalSkillOnboardingWizard:
    """Validates local Skill directories for admission without executing any scripts."""

    def evaluate_directory(
        self,
        skill_dir: str | Path,
        *,
        allowed_root: str | Path | None = None,
    ) -> dict[str, Any]:
        raw_str = str(skill_dir)
        violations: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []

        if ".." in Path(raw_str).parts:
            violations.append(
                {
                    "code": "path_traversal_detected",
                    "message": "Skill 目录路径包含禁止的父级穿越段 (..)",
                }
            )
            return self._build_report(
                raw_str, {}, violations, warnings, assets=[], permissions={}, fingerprint=None
            )

        candidate = Path(raw_str)
        if allowed_root is not None:
            root_resolved = Path(allowed_root).resolve()
            if not candidate.is_absolute():
                candidate = root_resolved / candidate
            resolved = candidate.resolve()
            if not resolved.is_relative_to(root_resolved):
                violations.append(
                    {
                        "code": "path_traversal_detected",
                        "message": "Skill 目录解析后越出授权根目录",
                    }
                )
                return self._build_report(
                    raw_str, {}, violations, warnings, assets=[], permissions={}, fingerprint=None
                )
        else:
            resolved = candidate.resolve()

        if not resolved.exists() or not resolved.is_dir():
            violations.append(
                {"code": "skill_directory_not_found", "message": "Skill 目录不存在或不是目录"}
            )
            return self._build_report(
                raw_str, {}, violations, warnings, assets=[], permissions={}, fingerprint=None
            )

        skill_md = resolved / "SKILL.md"
        if not skill_md.exists() or skill_md.is_symlink() or not skill_md.is_file():
            violations.append(
                {"code": "missing_skill_md", "message": "Skill 目录缺少有效 SKILL.md 文件"}
            )
            return self._build_report(
                str(resolved), {}, violations, warnings, assets=[], permissions={}, fingerprint=None
            )

        if not skill_md.resolve().is_relative_to(resolved):
            violations.append(
                {"code": "path_traversal_detected", "message": "SKILL.md 符号链接越界"}
            )
            return self._build_report(
                str(resolved), {}, violations, warnings, assets=[], permissions={}, fingerprint=None
            )

        skill_text = skill_md.read_text(encoding="utf-8", errors="replace")
        meta, _body, fm_errors = _parse_skill_frontmatter(skill_text)
        for err in fm_errors:
            violations.append({"code": "invalid_frontmatter", "message": err})

        for req_field in ("name", "description"):
            val = meta.get(req_field)
            if not isinstance(val, str) or not val.strip():
                violations.append(
                    {
                        "code": "missing_required_frontmatter_field",
                        "message": f"SKILL.md frontmatter 缺少必填字段: {req_field}",
                    }
                )

        if _PATH_TRAVERSAL_REF_RE.search(skill_text):
            violations.append(
                {
                    "code": "path_traversal_reference",
                    "message": "SKILL.md 包含疑似越界路径引用 (../ 或绝对路径)",
                }
            )

        declared_perms_raw = meta.get("permissions")
        if isinstance(declared_perms_raw, str):
            declared_perms = {p.strip() for p in declared_perms_raw.split(",") if p.strip()}
        elif isinstance(declared_perms_raw, list):
            declared_perms = {str(p).strip() for p in declared_perms_raw if str(p).strip()}
        else:
            declared_perms = set()
            warnings.append(
                {
                    "code": "missing_permission_declaration",
                    "message": "SKILL.md 未显式声明 permissions，默认按只读无脚本权限审核",
                }
            )

        assets: list[dict[str, Any]] = []
        total_bytes = 0
        contains_scripts = False
        network_detected = False
        hasher = hashlib.sha256()

        for dirpath, dirnames, filenames in os.walk(resolved, followlinks=False):
            dirnames.sort()
            filenames.sort()
            cur_dir = Path(dirpath)
            for dname in list(dirnames):
                dpath = cur_dir / dname
                if dpath.is_symlink():
                    if not dpath.resolve().is_relative_to(resolved):
                        violations.append(
                            {
                                "code": "path_traversal_detected",
                                "message": f"子目录符号链接越界: {dname}",
                            }
                        )
                    dirnames.remove(dname)
            for fname in filenames:
                fpath = cur_dir / fname
                rel = fpath.relative_to(resolved).as_posix()
                if fpath.is_symlink():
                    if not fpath.resolve().is_relative_to(resolved):
                        violations.append(
                            {
                                "code": "path_traversal_detected",
                                "message": f"文件符号链接越界: {rel}",
                            }
                        )
                    else:
                        warnings.append(
                            {"code": "symlink_asset", "message": f"包含内部符号链接: {rel}"}
                        )
                    continue
                size = fpath.stat().st_size
                total_bytes += size
                if size > MAX_SINGLE_FILE_BYTES:
                    violations.append(
                        {
                            "code": "asset_file_too_large",
                            "message": f"伴随资产超出单文件上限 ({MAX_SINGLE_FILE_BYTES} B): {rel}",
                        }
                    )
                if rel.startswith("scripts/") or fpath.suffix.lower() in {
                    ".py",
                    ".sh",
                    ".mjs",
                    ".js",
                }:
                    contains_scripts = True
                raw_data = fpath.read_bytes() if size <= MAX_SINGLE_FILE_BYTES else b""
                file_sha = hashlib.sha256(raw_data).hexdigest() if raw_data else None
                hasher.update(f"{rel}:{size}:{file_sha}\n".encode())
                assets.append({"path": rel, "size_bytes": size, "sha256": file_sha})

                if raw_data and fpath.suffix.lower() in _TEXT_EXTENSIONS:
                    text_content = raw_data.decode("utf-8", errors="replace")
                    for pattern_name, regex in _SECRET_PATTERNS:
                        if regex.search(text_content):
                            violations.append(
                                {
                                    "code": "secret_leakage_detected",
                                    "message": f"检测到疑似敏感凭据 ({pattern_name})，已脱敏拦截: {rel}",
                                }
                            )
                    if (
                        contains_scripts
                        and rel.startswith("scripts/")
                        and _NETWORK_HINT_RE.search(text_content)
                    ):
                        network_detected = True

        if len(assets) > MAX_ASSET_FILES:
            violations.append(
                {
                    "code": "asset_file_count_exceeded",
                    "message": f"资产文件总数超出上限 ({MAX_ASSET_FILES}): {len(assets)}",
                }
            )
        if total_bytes > MAX_TOTAL_BYTES:
            violations.append(
                {
                    "code": "asset_total_size_exceeded",
                    "message": f"资产总大小超出上限 ({MAX_TOTAL_BYTES} B): {total_bytes}",
                }
            )

        undeclared_perms: list[str] = []
        if contains_scripts and "execute_scripts" not in declared_perms:
            undeclared_perms.append("execute_scripts")
            warnings.append(
                {
                    "code": "undeclared_permission",
                    "message": "目录包含脚本资产但未声明 execute_scripts 权限",
                }
            )
        if network_detected and "network" not in declared_perms:
            undeclared_perms.append("network")
            warnings.append(
                {
                    "code": "undeclared_permission",
                    "message": "脚本引用网络访问但未声明 network 权限",
                }
            )

        permissions_summary = {
            "declared": sorted(declared_perms),
            "detected_scripts": contains_scripts,
            "detected_network": network_detected,
            "undeclared": undeclared_perms,
            "scripts_executed_during_onboarding": False,
        }
        return self._build_report(
            str(resolved),
            meta,
            violations,
            warnings,
            assets=assets,
            permissions=permissions_summary,
            fingerprint=hasher.hexdigest(),
        )

    def _build_report(
        self,
        skill_path: str,
        frontmatter: dict[str, Any],
        violations: list[dict[str, Any]],
        warnings: list[dict[str, Any]],
        *,
        assets: list[dict[str, Any]],
        permissions: dict[str, Any],
        fingerprint: str | None,
    ) -> dict[str, Any]:
        if violations:
            status = "rejected"
            recommended_mode = "ignore"
        elif warnings:
            status = "review_required"
            recommended_mode = "reference_in_place_pending_review"
        else:
            status = "admitted"
            recommended_mode = "reference_in_place"

        log.info(
            "p3_local_skill_onboard_evaluated",
            status=status,
            violation_count=len(violations),
            warning_count=len(warnings),
        )
        return {
            "status": status,
            "skill_path": skill_path,
            "skill_name": frontmatter.get("name"),
            "frontmatter": frontmatter,
            "violations": violations,
            "warnings": warnings,
            "permissions": permissions,
            "assets": {
                "file_count": len(assets),
                "total_bytes": sum(a["size_bytes"] for a in assets),
                "files": assets,
            },
            "recommended_custody_mode": recommended_mode,
            "fingerprint_sha256": fingerprint,
        }


class CapabilitiesDepthService:
    """Facade for R25.5 Capabilities Depth modules (zero I/O in ``__init__``)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.industry_map = IndustryCoverageMap(self.root / "industry_coverage.sqlite3")
        self.inheritance = FrameworkInheritanceResolver()
        self.onboarding = LocalSkillOnboardingWizard()


__all__ = [
    "CapabilitiesDepthService",
    "FrameworkInheritanceResolver",
    "IndustryCoverageMap",
    "LocalSkillOnboardingWizard",
]
