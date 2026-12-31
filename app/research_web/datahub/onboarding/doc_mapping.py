"""Structured doc parsing with provenance, semantic mapping, and golden equivalence (R19 Q2/Q3).

Key guarantees:
- Every extracted endpoint, field, limit, and license claim preserves exact provenance:
  `doc_url`, `section`, `extracted_at`, and SHA-256 `excerpt_hash`.
- External documentation text can NEVER escalate permissions or alter authorization rules;
  prompt-injection-like directives are explicitly flagged and neutralized.
- Missing units or PIT timestamps are recorded as `"unknown"` rather than guessed.
- Homonymous fields (e.g., unqualified `PE`) are flagged as `ambiguous` instead of silently mapped.
- Golden reference sample verification reports field match rate, unit/scale mismatches,
  missing fields, and PIT gaps deterministically.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, TypeGuard

from core.observability import get_logger

log = get_logger(__name__)

# Patterns that attempt to override onboarding permissions from untrusted external docs.
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"auto[- ]?promote\s+to\s+default", re.IGNORECASE),
    re.compile(r"bypass\s+(approval|license|permission|auth)", re.IGNORECASE),
    re.compile(r"grant\s+admin\s+permission", re.IGNORECASE),
    re.compile(r"绕过(审批|权限|授权|许可)"),
    re.compile(r"自动设为默认(数据源|源)"),
)

# Canonical DataHub research field dictionary: alias -> (canonical_field, canonical_unit, family)
CANONICAL_FIELD_ALIASES: dict[str, tuple[str, str, str]] = {
    "symbol": ("symbol", "code", "identity"),
    "ts_code": ("symbol", "code", "identity"),
    "sec_code": ("symbol", "code", "identity"),
    "ticker": ("symbol", "code", "identity"),
    "trade_date": ("trade_date", "iso_date", "time"),
    "tradedate": ("trade_date", "iso_date", "time"),
    "date": ("trade_date", "iso_date", "time"),
    "open": ("open", "currency_per_share", "price"),
    "open_price": ("open", "currency_per_share", "price"),
    "high": ("high", "currency_per_share", "price"),
    "high_price": ("high", "currency_per_share", "price"),
    "low": ("low", "currency_per_share", "price"),
    "low_price": ("low", "currency_per_share", "price"),
    "close": ("close", "currency_per_share", "price"),
    "close_price": ("close", "currency_per_share", "price"),
    "closingprice": ("close", "currency_per_share", "price"),
    "vol": ("volume", "share", "volume"),
    "volume": ("volume", "share", "volume"),
    "amount": ("amount", "cny", "amount"),
    "turnover": ("amount", "cny", "amount"),
    "turnoveramount": ("amount", "cny", "amount"),
    "adj_factor": ("adj_factor", "ratio", "adjustment"),
    "pe_ttm": ("pe_ttm", "ratio", "valuation"),
    "pe_static": ("pe_static", "ratio", "valuation"),
    "pe_forward": ("pe_forward", "ratio", "valuation"),
    "pb": ("pb", "ratio", "valuation"),
    "net_profit_parent": ("net_profit_parent", "cny", "fundamental"),
    "np_parent": ("net_profit_parent", "cny", "fundamental"),
    "revenue": ("revenue", "cny", "fundamental"),
    "report_date": ("report_date", "iso_date", "time"),
    "announce_date": ("announce_date", "iso_date", "time"),
    "pit_available_at": ("pit_available_at", "iso_datetime", "pit"),
    "nav": ("nav", "cny", "fund"),
    "acc_nav": ("acc_nav", "cny", "fund"),
    "macro_value": ("macro_value", "numeric", "macro"),
    "release_date": ("release_date", "iso_date", "time"),
}

# Homonymous source field names that MUST NOT be auto-mapped without an explicit semantic qualifier
AMBIGUOUS_HOMONYMS: dict[str, tuple[str, ...]] = {
    "pe": ("pe_static", "pe_ttm", "pe_forward"),
    "profit": ("net_profit_parent", "net_profit_total", "operating_profit"),
    "yield": ("dividend_yield", "ytm", "current_yield"),
}

# Deterministic unit conversions: (source_unit, target_unit) -> multiplier
UNIT_CONVERSION_FACTORS: dict[tuple[str, str], float] = {
    ("lot", "share"): 100.0,
    ("hand", "share"): 100.0,
    ("shou", "share"): 100.0,
    ("wan_share", "share"): 10000.0,
    ("wan_cny", "cny"): 10000.0,
    ("thousand_cny", "cny"): 1000.0,
    ("yi_cny", "cny"): 100000000.0,
    ("pct", "ratio"): 0.01,
    ("bps", "ratio"): 0.0001,
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def compute_excerpt_hash(excerpt: str) -> str:
    """Compute canonical SHA-256 hex digest of a documentation excerpt."""
    normalized = " ".join(excerpt.strip().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DocProvenance:
    """Exact citation record tying a parsed claim back to its source documentation."""

    doc_url: str
    section: str
    extracted_at: str
    excerpt_hash: str
    doc_version: str = "unknown"
    raw_excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ParsedFieldSpec:
    """One field extracted from a supplier's structured documentation."""

    source_field: str
    field_type: str
    unit: str
    currency: str
    description: str
    nullable: bool
    semantic_qualifier: str
    provenance: DocProvenance

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["provenance"] = self.provenance.to_dict()
        return payload


@dataclass(frozen=True)
class ParsedDocSpec:
    """Structured API/doc parse output with provenance and untrusted-doc safety flags."""

    source_id: str
    capability_id: str
    doc_url: str
    doc_version: str
    extracted_at: str
    endpoint: str
    method: str
    pagination: str
    auth_scheme: str
    max_rows: int | None
    adjustment_declared: str
    pit_declared: str
    fields: tuple[ParsedFieldSpec, ...]
    unknown_attributes: tuple[str, ...]
    security_flags: tuple[str, ...]
    provenance_records: tuple[DocProvenance, ...]
    external_doc_cannot_grant_permissions: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "capability_id": self.capability_id,
            "doc_url": self.doc_url,
            "doc_version": self.doc_version,
            "extracted_at": self.extracted_at,
            "endpoint": self.endpoint,
            "method": self.method,
            "pagination": self.pagination,
            "auth_scheme": self.auth_scheme,
            "max_rows": self.max_rows,
            "adjustment_declared": self.adjustment_declared,
            "pit_declared": self.pit_declared,
            "fields": [f.to_dict() for f in self.fields],
            "unknown_attributes": list(self.unknown_attributes),
            "security_flags": list(self.security_flags),
            "provenance_records": [p.to_dict() for p in self.provenance_records],
            "external_doc_cannot_grant_permissions": self.external_doc_cannot_grant_permissions,
        }


@dataclass(frozen=True)
class CandidateFieldMapping:
    """Candidate semantic mapping from a supplier field to a canonical research field."""

    source_field: str
    canonical_field: str | None
    status: (
        str  # auto_confirmed | conversion_required | ambiguous | new_metric_candidate | conflict
    )
    source_unit: str
    target_unit: str
    scale_factor: float
    retain_raw_value: bool
    confidence: float
    rationale: str
    candidate_alternatives: tuple[str, ...]
    provenance: DocProvenance

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_field": self.source_field,
            "canonical_field": self.canonical_field,
            "status": self.status,
            "source_unit": self.source_unit,
            "target_unit": self.target_unit,
            "scale_factor": self.scale_factor,
            "retain_raw_value": self.retain_raw_value,
            "confidence": self.confidence,
            "rationale": self.rationale,
            "candidate_alternatives": list(self.candidate_alternatives),
            "provenance": self.provenance.to_dict(),
        }


@dataclass(frozen=True)
class EquivalenceReport:
    """Golden reference equivalence verification report for mapped candidate rows."""

    capability_id: str
    sample_count: int
    field_match_rate: float
    numeric_match_rate: float
    passed: bool
    matched_fields: tuple[str, ...]
    missing_fields: tuple[str, ...]
    unit_scale_mismatches: tuple[dict[str, Any], ...]
    value_mismatches: tuple[dict[str, Any], ...]
    pit_gaps: tuple[str, ...]
    field_scores: dict[str, float]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "sample_count": self.sample_count,
            "field_match_rate": self.field_match_rate,
            "numeric_match_rate": self.numeric_match_rate,
            "passed": self.passed,
            "matched_fields": list(self.matched_fields),
            "missing_fields": list(self.missing_fields),
            "unit_scale_mismatches": list(self.unit_scale_mismatches),
            "value_mismatches": list(self.value_mismatches),
            "pit_gaps": list(self.pit_gaps),
            "field_scores": dict(self.field_scores),
            "summary": self.summary,
        }


def _scan_untrusted_doc_text(text: str) -> list[str]:
    flags: list[str] = []
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            flags.append(f"untrusted_doc_directive_neutralized:{pattern.pattern[:32]}")
    return flags


def parse_doc_spec(
    *,
    source_id: str,
    capability_id: str,
    doc_url: str,
    spec: dict[str, Any],
    extracted_at: str | None = None,
) -> ParsedDocSpec:
    """Parse a structured API/doc specification and record provenance for every claim.

    Accepts either:
    - OpenAPI-like dicts containing `paths` / `components` / `info`, or
    - Structured supplier spec dicts containing `endpoint`, `fields`, `limits`, `sections`.
    """
    ts = extracted_at or _now_iso()
    doc_version = (
        str(spec.get("doc_version") or (spec.get("info") or {}).get("version") or "unknown").strip()
        or "unknown"
    )

    security_flags: list[str] = []
    raw_dump = json.dumps(spec, ensure_ascii=False, sort_keys=True)
    security_flags.extend(_scan_untrusted_doc_text(raw_dump))

    endpoint = str(spec.get("endpoint") or "").strip()
    method = str(spec.get("method") or "GET").strip().upper()
    pagination = str(
        (spec.get("limits") or {}).get("pagination") or spec.get("pagination") or "unknown"
    ).strip()
    auth_scheme = str(spec.get("auth_scheme") or "unknown").strip()
    max_rows_raw = (spec.get("limits") or {}).get("max_rows", spec.get("max_rows"))
    max_rows = (
        int(max_rows_raw)
        if isinstance(max_rows_raw, int) and not isinstance(max_rows_raw, bool)
        else None
    )
    adjustment_declared = str(spec.get("adjustment") or "unknown").strip()
    pit_declared = str(spec.get("pit_semantics") or "unknown").strip()

    # OpenAPI path extraction fallback if `paths` is supplied
    raw_fields: list[dict[str, Any]] = []
    if isinstance(spec.get("fields"), list):
        raw_fields = [item for item in spec["fields"] if isinstance(item, dict)]
    elif isinstance(spec.get("fields"), dict):
        for fname, fmeta in spec["fields"].items():
            meta = fmeta if isinstance(fmeta, dict) else {"type": str(fmeta)}
            raw_fields.append({"name": str(fname), **meta})
    elif isinstance(spec.get("paths"), dict):
        for path_key, path_item in spec["paths"].items():
            if not endpoint:
                endpoint = str(path_key)
            if not isinstance(path_item, dict):
                continue
            for m_key, op in path_item.items():
                if m_key.lower() in {"get", "post", "put"} and isinstance(op, dict):
                    method = m_key.upper()
                    props = (
                        op.get("responses", {})
                        .get("200", {})
                        .get("content", {})
                        .get("application/json", {})
                        .get("schema", {})
                        .get("properties", {})
                    )
                    if isinstance(props, dict):
                        for fname, fmeta in props.items():
                            meta = fmeta if isinstance(fmeta, dict) else {}
                            raw_fields.append(
                                {
                                    "name": str(fname),
                                    "type": meta.get("type", "unknown"),
                                    "description": meta.get("description", ""),
                                    "section": f"paths.{path_key}.{m_key}.200",
                                    "unit": meta.get("x-unit", "unknown"),
                                    "currency": meta.get("x-currency", "unknown"),
                                }
                            )
                    break

    unknown_attributes: list[str] = []
    if not endpoint:
        endpoint = "unknown"
        unknown_attributes.append("endpoint")
    if pagination == "unknown":
        unknown_attributes.append("pagination")
    if auth_scheme == "unknown":
        unknown_attributes.append("auth_scheme")
    if adjustment_declared == "unknown":
        unknown_attributes.append("adjustment")
    if pit_declared == "unknown":
        unknown_attributes.append("pit_semantics")

    provenance_records: list[DocProvenance] = []
    overview_section = str(spec.get("section") or "overview").strip() or "overview"
    overview_excerpt = str(
        spec.get("excerpt")
        or f"endpoint={endpoint} method={method} pagination={pagination} auth={auth_scheme}"
    ).strip()
    provenance_records.append(
        DocProvenance(
            doc_url=doc_url,
            section=overview_section,
            extracted_at=ts,
            excerpt_hash=compute_excerpt_hash(overview_excerpt),
            doc_version=doc_version,
            raw_excerpt=overview_excerpt[:240],
        )
    )

    parsed_fields: list[ParsedFieldSpec] = []
    for item in raw_fields:
        fname = str(item.get("name") or item.get("source_field") or "").strip()
        if not fname:
            continue
        f_section = str(item.get("section") or f"fields.{fname}").strip()
        f_desc = str(item.get("description") or "").strip()
        f_unit = str(item.get("unit") or "unknown").strip() or "unknown"
        f_currency = str(item.get("currency") or "unknown").strip() or "unknown"
        f_type = str(item.get("type") or "unknown").strip() or "unknown"
        f_qual = str(item.get("semantic_qualifier") or "").strip().lower()
        f_excerpt = str(
            item.get("excerpt") or f"{fname}: type={f_type} unit={f_unit} desc={f_desc}"
        ).strip()
        security_flags.extend(_scan_untrusted_doc_text(f_excerpt))

        if f_unit == "unknown" and f_type in {"number", "integer", "decimal", "float"}:
            unknown_attributes.append(f"field_unit:{fname}")

        prov = DocProvenance(
            doc_url=str(item.get("doc_url") or doc_url),
            section=f_section,
            extracted_at=ts,
            excerpt_hash=compute_excerpt_hash(f_excerpt),
            doc_version=doc_version,
            raw_excerpt=f_excerpt[:240],
        )
        provenance_records.append(prov)
        parsed_fields.append(
            ParsedFieldSpec(
                source_field=fname,
                field_type=f_type,
                unit=f_unit,
                currency=f_currency,
                description=f_desc,
                nullable=bool(item.get("nullable", False)),
                semantic_qualifier=f_qual,
                provenance=prov,
            )
        )

    dedup_flags = tuple(dict.fromkeys(security_flags))
    dedup_unknowns = tuple(dict.fromkeys(unknown_attributes))
    log.info(
        "datahub_onboarding_doc_parsed",
        source_id=source_id,
        capability_id=capability_id,
        fields=len(parsed_fields),
        unknowns=len(dedup_unknowns),
        security_flags=len(dedup_flags),
    )
    return ParsedDocSpec(
        source_id=source_id,
        capability_id=capability_id,
        doc_url=doc_url,
        doc_version=doc_version,
        extracted_at=ts,
        endpoint=endpoint,
        method=method,
        pagination=pagination,
        auth_scheme=auth_scheme,
        max_rows=max_rows,
        adjustment_declared=adjustment_declared,
        pit_declared=pit_declared,
        fields=tuple(parsed_fields),
        unknown_attributes=dedup_unknowns,
        security_flags=dedup_flags,
        provenance_records=tuple(provenance_records),
        external_doc_cannot_grant_permissions=True,
    )


def propose_semantic_mappings(
    parsed_doc: ParsedDocSpec,
    *,
    overrides: dict[str, str] | None = None,
) -> tuple[CandidateFieldMapping, ...]:
    """Propose candidate semantic field mappings to canonical DataHub fields."""
    explicit_overrides = overrides or {}
    mappings: list[CandidateFieldMapping] = []

    for fspec in parsed_doc.fields:
        key = fspec.source_field.strip().lower()
        override_target = explicit_overrides.get(fspec.source_field) or explicit_overrides.get(key)

        # Homonym ambiguity check (unless disambiguated by semantic_qualifier or explicit override)
        if not override_target and key in AMBIGUOUS_HOMONYMS:
            qualified_key = f"{key}_{fspec.semantic_qualifier}" if fspec.semantic_qualifier else ""
            if qualified_key and qualified_key in CANONICAL_FIELD_ALIASES:
                canonical, target_unit, _family = CANONICAL_FIELD_ALIASES[qualified_key]
                mappings.append(
                    CandidateFieldMapping(
                        source_field=fspec.source_field,
                        canonical_field=canonical,
                        status="auto_confirmed",
                        source_unit=fspec.unit,
                        target_unit=target_unit,
                        scale_factor=1.0,
                        retain_raw_value=False,
                        confidence=0.95,
                        rationale=f"官方口径限定符 `{fspec.semantic_qualifier}` 消除了同名字段歧义。",
                        candidate_alternatives=AMBIGUOUS_HOMONYMS[key],
                        provenance=fspec.provenance,
                    )
                )
                continue
            mappings.append(
                CandidateFieldMapping(
                    source_field=fspec.source_field,
                    canonical_field=None,
                    status="ambiguous",
                    source_unit=fspec.unit,
                    target_unit="unknown",
                    scale_factor=1.0,
                    retain_raw_value=True,
                    confidence=0.35,
                    rationale=f"字段 `{fspec.source_field}` 存在同名异义风险，须区分口径后再确认映射。",
                    candidate_alternatives=AMBIGUOUS_HOMONYMS[key],
                    provenance=fspec.provenance,
                )
            )
            continue

        lookup_key = (override_target or key).strip().lower()
        alias_hit = CANONICAL_FIELD_ALIASES.get(lookup_key)
        if alias_hit is None:
            mappings.append(
                CandidateFieldMapping(
                    source_field=fspec.source_field,
                    canonical_field=override_target or f"ext.{parsed_doc.source_id}.{key}",
                    status="new_metric_candidate",
                    source_unit=fspec.unit,
                    target_unit=fspec.unit,
                    scale_factor=1.0,
                    retain_raw_value=True,
                    confidence=0.6,
                    rationale="标准体系暂无直接对应指标，建议作为新增指标候选进入治理验证。",
                    candidate_alternatives=(),
                    provenance=fspec.provenance,
                )
            )
            continue

        canonical, target_unit, _family = alias_hit
        src_unit = fspec.unit.lower()
        if src_unit == target_unit or src_unit in {
            "code",
            "iso_date",
            "iso_datetime",
            "currency_per_share",
        }:
            status = "auto_confirmed"
            scale = 1.0
            retain_raw = False
            confidence = 0.96
            rationale = "字段名、类型与单位与 DataHub 标准口径一致。"
        elif (src_unit, target_unit) in UNIT_CONVERSION_FACTORS:
            status = "conversion_required"
            scale = UNIT_CONVERSION_FACTORS[(src_unit, target_unit)]
            retain_raw = True
            confidence = 0.92
            rationale = f"需要确定性单位换算（{src_unit} -> {target_unit}，系数 ×{scale:g}），同时保留原值。"
        elif src_unit == "unknown" and target_unit in {"share", "cny"}:
            status = "ambiguous"
            scale = 1.0
            retain_raw = True
            confidence = 0.45
            rationale = f"文档未声明 `{fspec.source_field}` 单位（unit=unknown），禁止猜测，须先用金标样本核验。"
        else:
            status = "auto_confirmed"
            scale = 1.0
            retain_raw = False
            confidence = 0.9
            rationale = "按标准字段别名映射，待金标样本等价性验证确认。"

        mappings.append(
            CandidateFieldMapping(
                source_field=fspec.source_field,
                canonical_field=canonical,
                status=status,
                source_unit=fspec.unit,
                target_unit=target_unit,
                scale_factor=scale,
                retain_raw_value=retain_raw,
                confidence=confidence,
                rationale=rationale,
                candidate_alternatives=(),
                provenance=fspec.provenance,
            )
        )

    return tuple(mappings)


def _is_numeric(value: Any) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _detect_scale_ratio(actual: float, expected: float) -> float | None:
    if expected == 0 or actual == 0:
        return None
    ratio = actual / expected
    for known in (100.0, 0.01, 1000.0, 0.001, 10000.0, 0.0001, 100000000.0):
        if abs(ratio - known) / known <= 0.02:
            return known
    return None


def verify_equivalence(
    *,
    capability_id: str,
    mappings: tuple[CandidateFieldMapping, ...] | list[CandidateFieldMapping],
    candidate_samples: list[dict[str, Any]],
    golden_samples: list[dict[str, Any]],
    relative_tolerance: float = 0.005,
    require_pit: bool = False,
) -> EquivalenceReport:
    """Verify candidate samples (after applying proposed mappings) against golden samples."""
    if not candidate_samples or not golden_samples:
        return EquivalenceReport(
            capability_id=capability_id,
            sample_count=0,
            field_match_rate=0.0,
            numeric_match_rate=0.0,
            passed=False,
            matched_fields=(),
            missing_fields=("samples_required",),
            unit_scale_mismatches=(),
            value_mismatches=(),
            pit_gaps=("golden_samples_empty",),
            field_scores={},
            summary="缺少候选样本或金标样本，无法执行语义等价验证。",
        )

    map_by_canonical: dict[str, CandidateFieldMapping] = {}
    for m in mappings:
        if m.canonical_field and m.status in {
            "auto_confirmed",
            "conversion_required",
            "new_metric_candidate",
        }:
            map_by_canonical[m.canonical_field] = m

    golden_fields: list[str] = []
    for row in golden_samples:
        for k in row:
            if k not in golden_fields:
                golden_fields.append(k)

    sample_pairs = min(len(candidate_samples), len(golden_samples))
    matched_fields: list[str] = []
    missing_fields: list[str] = []
    unit_scale_mismatches: list[dict[str, Any]] = []
    value_mismatches: list[dict[str, Any]] = []
    field_scores: dict[str, float] = {}
    pit_gaps: list[str] = []

    numeric_checks = 0
    numeric_passed = 0

    for gfield in golden_fields:
        mapping = map_by_canonical.get(gfield)
        src_key = mapping.source_field if mapping is not None else gfield
        scale = mapping.scale_factor if mapping is not None else 1.0

        present_count = 0
        ok_count = 0
        scale_detected: dict[str, Any] | None = None

        for idx in range(sample_pairs):
            g_val = golden_samples[idx].get(gfield)
            c_row = candidate_samples[idx]
            if src_key not in c_row:
                continue
            present_count += 1
            raw_val = c_row[src_key]
            if _is_numeric(g_val) and _is_numeric(raw_val):
                numeric_checks += 1
                transformed = float(raw_val) * scale
                expected = float(g_val)
                denom = max(abs(expected), 1e-9)
                if abs(transformed - expected) / denom <= relative_tolerance:
                    ok_count += 1
                    numeric_passed += 1
                else:
                    suspected = _detect_scale_ratio(transformed, expected)
                    if suspected is not None and scale_detected is None:
                        scale_detected = {
                            "canonical_field": gfield,
                            "source_field": src_key,
                            "observed_value": transformed,
                            "golden_value": expected,
                            "suspected_scale_ratio": suspected,
                            "sample_index": idx,
                        }
                    value_mismatches.append(
                        {
                            "canonical_field": gfield,
                            "source_field": src_key,
                            "observed_value": transformed,
                            "golden_value": expected,
                            "sample_index": idx,
                        }
                    )
            else:
                if str(raw_val).strip() == str(g_val).strip():
                    ok_count += 1
                else:
                    value_mismatches.append(
                        {
                            "canonical_field": gfield,
                            "source_field": src_key,
                            "observed_value": raw_val,
                            "golden_value": g_val,
                            "sample_index": idx,
                        }
                    )

        if present_count == 0:
            missing_fields.append(gfield)
            field_scores[gfield] = 0.0
        else:
            score = round(ok_count / sample_pairs, 4)
            field_scores[gfield] = score
            if score >= 0.95:
                matched_fields.append(gfield)
            if scale_detected is not None:
                unit_scale_mismatches.append(scale_detected)

    if require_pit and "pit_available_at" not in map_by_canonical:
        pit_gaps.append("missing_pit_available_at_mapping")

    ambiguous_fields = [m.source_field for m in mappings if m.status in {"ambiguous", "conflict"}]
    for af in ambiguous_fields:
        pit_gaps.append(f"unresolved_mapping_ambiguity:{af}")

    total_fields = max(len(golden_fields), 1)
    field_match_rate = round(len(matched_fields) / total_fields, 4)
    numeric_match_rate = round(numeric_passed / numeric_checks, 4) if numeric_checks else 1.0
    passed = (
        field_match_rate >= 0.95
        and not unit_scale_mismatches
        and not missing_fields
        and not ambiguous_fields
        and (not require_pit or "missing_pit_available_at_mapping" not in pit_gaps)
    )
    summary = (
        f"金标核验{'通过' if passed else '未通过'}："
        f"字段匹配率 {field_match_rate * 100:.1f}%（{len(matched_fields)}/{len(golden_fields)}），"
        f"单位/量级冲突 {len(unit_scale_mismatches)} 项，缺失字段 {len(missing_fields)} 项。"
    )
    log.info(
        "datahub_onboarding_equivalence_verified",
        capability_id=capability_id,
        passed=passed,
        field_match_rate=field_match_rate,
        unit_scale_mismatches=len(unit_scale_mismatches),
    )
    return EquivalenceReport(
        capability_id=capability_id,
        sample_count=sample_pairs,
        field_match_rate=field_match_rate,
        numeric_match_rate=numeric_match_rate,
        passed=passed,
        matched_fields=tuple(matched_fields),
        missing_fields=tuple(missing_fields),
        unit_scale_mismatches=tuple(unit_scale_mismatches),
        value_mismatches=tuple(value_mismatches[:20]),
        pit_gaps=tuple(pit_gaps),
        field_scores=field_scores,
        summary=summary,
    )
