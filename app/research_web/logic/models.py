"""Pydantic v2 contracts and symbol/date helpers for Logic OS."""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ThemeDomain = Literal["industry", "macro", "commodity", "liquidity", "strategy"]
ThemeOrigin = Literal["builtin_embed", "seed_template", "custom"]
BetaStage = Literal[
    "startup",
    "resonance",
    "exhausted",
    "overseas_suppressed",
    "ebbing",
    "watch",
]
PricingPowerStage = Literal[
    "institution_build",
    "inst_hotmoney_resonance",
    "hotmoney_only",
    "national_team_floor",
    "unknown",
]
LifecycleStage = Literal[
    "watchlist_dormant",
    "watchlist_triggered",
    "tracking",
    "core_holding",
    "beta_trade_only",
    "blocked_refuted",
]
VerdictTier = Literal[
    "core_alpha",
    "beta_flawed",
    "event_only",
    "high_risk_blocked",
    "unrated",
]
TargetKind = Literal["theme", "entity"]
ClaimKind = Literal[
    "thesis",
    "milestone",
    "valuation",
    "risk",
    "catalyst",
    "hard_clause",
    "event_window",
]
EvidenceTier = Literal["L0", "L1", "L2"]
Stance = Literal["bullish", "neutral", "bearish"]
ClaimStatus = Literal["open", "overdue", "supported", "refuted", "dismissed"]
SourceType = Literal["sellside", "buyside_private", "internal", "media", "official"]
EventSeverity = Literal["high", "medium", "low"]
EventCategory = Literal[
    "policy",
    "industry_supply",
    "earnings",
    "index_flow",
    "regulation",
    "catalyst",
]
EventStatus = Literal["upcoming", "triggered", "passed"]
ResonanceStance = Literal["bullish", "neutral", "bearish", "unknown"]
ResonanceDimId = Literal[
    "fundamental",
    "prosperity",
    "capital",
    "policy",
    "sentiment",
    "technical",
    "macro_risk",
]

RESONANCE_DIM_IDS: tuple[ResonanceDimId, ...] = (
    "fundamental",
    "prosperity",
    "capital",
    "policy",
    "sentiment",
    "technical",
    "macro_risk",
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_SYMBOL_RE = re.compile(r"^[0-9A-Za-z._-]{2,24}$")
_HK_CODE_RE = re.compile(r"^0*([0-9]{1,5})\.HK$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_YEAR_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _normalize_a_share_code(cleaned: str) -> str:
    if cleaned[:2] in {"SH", "SZ", "BJ"} and cleaned[2:].isdigit() and len(cleaned) == 8:
        return f"{cleaned[2:]}.{cleaned[:2]}"
    if cleaned.isdigit() and len(cleaned) == 6:
        if cleaned.startswith(("92", "4", "8")):
            return f"{cleaned}.BJ"
        if cleaned.startswith(("6", "9", "5")):
            return f"{cleaned}.SH"
        return f"{cleaned}.SZ"
    return cleaned


def _validate_iso_date(raw: str) -> str:
    text = str(raw or "").strip()
    if not _ISO_DATE_RE.match(text):
        raise ValueError("invalid_date_format")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("invalid_calendar_date") from exc
    return text


def normalize_logic_symbol(raw: str) -> str:
    """Normalize A-share, HK, US, KR, or synthetic dossier symbols."""
    text = str(raw or "").strip().upper()
    if not text or ".." in text or not _SYMBOL_RE.fullmatch(text):
        raise ValueError("invalid_symbol")
    m_hk = _HK_CODE_RE.fullmatch(text)
    if m_hk:
        return f"{m_hk.group(1).zfill(5)}.HK"
    if "." in text:
        left, right = text.rsplit(".", 1)
        if right in {"SH", "SZ", "BJ", "US", "KS", "KQ", "T", "TW", "SI", "FUT"}:
            return f"{left}.{right}"
    if text.isdigit() and len(text) == 6:
        return _normalize_a_share_code(text)
    if text[:2] in {"SH", "SZ", "BJ"} and text[2:].isdigit() and len(text) == 8:
        return _normalize_a_share_code(text)
    return text


def validate_optional_date(raw: str | None, *, allow_month: bool = False) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if allow_month and _YEAR_MONTH_RE.fullmatch(text):
        year, month = int(text[:4]), int(text[5:7])
        if 1 <= month <= 12 and 1990 <= year <= 2100:
            return text
        raise ValueError("invalid_month_date")
    return _validate_iso_date(text)


def parse_iso_date_safe(raw: str | None) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()
    if _YEAR_MONTH_RE.fullmatch(text):
        text = f"{text}-28"
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


class GlobalAnchorItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=2, max_length=24)
    name: str = Field(min_length=1, max_length=80)
    market: str = Field(default="US", min_length=1, max_length=16)
    role: str = Field(default="", max_length=120)
    manual_only: bool = False
    manual_trend: Literal["up", "flat", "down", "unknown"] | None = None
    manual_note: str = Field(default="", max_length=400)


class ThemeNodeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1, max_length=64)
    parent_id: str | None = Field(default=None, max_length=64)
    title: str = Field(min_length=1, max_length=120)
    level: Literal["L1", "L2", "L3"] = "L2"
    thesis: str = Field(default="", max_length=2000)
    stance: Stance = "neutral"
    status: Literal["open", "supported", "refuted", "watch"] = "open"
    verify_deadline: str | None = None
    updated_at: str | None = None

    @field_validator("verify_deadline")
    @classmethod
    def check_deadline(cls, value: str | None) -> str | None:
        return validate_optional_date(value)


class ThemeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    domain: ThemeDomain = "industry"
    question: str = Field(default="", max_length=1000)
    beta_stage: BetaStage = "watch"
    beta_note: str = Field(default="", max_length=2000)
    pricing_power_stage: PricingPowerStage = "unknown"
    valuation_anchor: str = Field(default="", max_length=500)
    forbidden_anchor: str = Field(default="", max_length=500)
    global_anchors: list[GlobalAnchorItem] = Field(default_factory=list, max_length=20)
    sw1_industries: list[str] = Field(default_factory=list, max_length=16)
    chain: list[str] = Field(default_factory=list, max_length=16)
    nodes: list[ThemeNodeItem] = Field(default_factory=list, max_length=100)

    @field_validator("slug")
    @classmethod
    def check_slug(cls, value: str) -> str:
        slug = value.strip().lower()
        if not _SLUG_RE.fullmatch(slug):
            raise ValueError("slug_invalid")
        if slug in {"pulse", "themes", "entities"}:
            raise ValueError("slug_reserved")
        return slug


class ThemePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int | None = Field(default=None, ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    domain: ThemeDomain | None = None
    question: str | None = Field(default=None, max_length=1000)
    beta_stage: BetaStage | None = None
    beta_note: str | None = Field(default=None, max_length=2000)
    pricing_power_stage: PricingPowerStage | None = None
    valuation_anchor: str | None = Field(default=None, max_length=500)
    forbidden_anchor: str | None = Field(default=None, max_length=500)
    global_anchors: list[GlobalAnchorItem] | None = Field(default=None, max_length=20)
    sw1_industries: list[str] | None = Field(default=None, max_length=16)
    chain: list[str] | None = Field(default=None, max_length=16)
    nodes: list[ThemeNodeItem] | None = Field(default=None, max_length=100)
    archived: bool | None = None


class BusinessPurityItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment: str = Field(min_length=1, max_length=120)
    revenue_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    direction: Literal["core_growth", "legacy_cashcow", "legacy_drag", "new_option"] = "core_growth"
    note: str = Field(default="", max_length=500)


class RedTeamQuestionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=1000)
    category: str = Field(default="forensic", max_length=64)
    asked: bool = False
    answer: str = Field(default="", max_length=2000)


class ResonanceDimOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stance: ResonanceStance = "unknown"
    note: str = Field(default="", max_length=2000)
    score: int | None = Field(default=None, ge=0, le=100)


class EntityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=2, max_length=24)
    name: str = Field(min_length=1, max_length=120)
    primary_theme_slug: str | None = Field(default=None, max_length=64)
    secondary_themes: list[str] = Field(default_factory=list, max_length=12)
    lifecycle_stage: LifecycleStage = "tracking"
    verdict_tier: VerdictTier = "unrated"
    business_purity: list[BusinessPurityItem] = Field(default_factory=list, max_length=20)
    beta_alpha_rule: dict[str, Any] = Field(default_factory=dict)
    forensic_layer2: dict[str, Any] = Field(default_factory=dict)
    red_team_questions: list[RedTeamQuestionItem] = Field(default_factory=list, max_length=50)
    watchlist_rules: dict[str, Any] = Field(default_factory=dict)
    seven_dim_overrides: dict[ResonanceDimId, ResonanceDimOverride] = Field(default_factory=dict)

    @field_validator("symbol")
    @classmethod
    def check_symbol(cls, value: str) -> str:
        return normalize_logic_symbol(value)


class EntityPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int | None = Field(default=None, ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    primary_theme_slug: str | None = Field(default=None, max_length=64)
    secondary_themes: list[str] | None = Field(default=None, max_length=12)
    lifecycle_stage: LifecycleStage | None = None
    verdict_tier: VerdictTier | None = None
    business_purity: list[BusinessPurityItem] | None = Field(default=None, max_length=20)
    beta_alpha_rule: dict[str, Any] | None = None
    forensic_layer2: dict[str, Any] | None = None
    red_team_questions: list[RedTeamQuestionItem] | None = Field(default=None, max_length=50)
    watchlist_rules: dict[str, Any] | None = None
    seven_dim_overrides: dict[ResonanceDimId, ResonanceDimOverride] | None = None
    archived: bool | None = None


class ResonanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overrides: dict[ResonanceDimId, ResonanceDimOverride] | None = None
    dimensions: dict[ResonanceDimId, ResonanceDimOverride] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    primary_theme_slug: str | None = Field(default=None, max_length=64)
    expected_revision: int | None = Field(default=None, ge=1)
    replace: bool = False

    @model_validator(mode="after")
    def merge_aliases(self) -> ResonanceUpdate:
        if self.overrides is None and self.dimensions is None:
            raise ValueError("overrides_or_dimensions_required")
        if self.overrides is None:
            self.overrides = self.dimensions
        return self


class ForensicScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    extra_text: str = Field(default="", max_length=20000)
    hard_clauses: list[str] = Field(default_factory=list, max_length=20)
    auto_update_entity: bool = True


class ClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_kind: TargetKind
    target_id: str = Field(min_length=1, max_length=64)
    theme_node_id: str | None = Field(default=None, max_length=64)
    claim_kind: ClaimKind = "thesis"
    evidence_tier: EvidenceTier = "L2"
    stance: Stance = "neutral"
    title: str = Field(min_length=1, max_length=240)
    body: str = Field(default="", max_length=8000)
    verify_metric: str = Field(default="", max_length=400)
    verify_deadline: str | None = None
    metrics_snapshot: dict[str, Any] = Field(default_factory=dict)
    source_label: str = Field(default="", max_length=160)
    source_type: SourceType = "sellside"
    source_date: str | None = None
    intake_batch_id: str | None = Field(default=None, max_length=64)

    @field_validator("verify_deadline", "source_date")
    @classmethod
    def check_dates(cls, value: str | None) -> str | None:
        return validate_optional_date(value)


class ClaimPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ClaimStatus | None = None
    status_reason: str | None = Field(default=None, max_length=1000)
    evidence_tier: EvidenceTier | None = None
    stance: Stance | None = None
    title: str | None = Field(default=None, min_length=1, max_length=240)
    body: str | None = Field(default=None, max_length=8000)
    verify_metric: str | None = Field(default=None, max_length=400)
    verify_deadline: str | None = None
    conflict_resolved: bool | None = None
    resolution_note: str | None = Field(default=None, max_length=2000)
    resolve_group: bool = True

    @field_validator("verify_deadline")
    @classmethod
    def check_deadline(cls, value: str | None) -> str | None:
        return validate_optional_date(value)


class ProposedItemCommit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    checked: bool = True
    item_type: Literal["claim", "event_window", "entity_update"] = "claim"
    target_kind: TargetKind = "entity"
    target_id: str | None = Field(default=None, max_length=64)
    theme_node_id: str | None = Field(default=None, max_length=64)
    claim_kind: ClaimKind = "thesis"
    evidence_tier: EvidenceTier = "L2"
    stance: Stance = "neutral"
    title: str = Field(min_length=1, max_length=240)
    body: str = Field(default="", max_length=8000)
    verify_metric: str = Field(default="", max_length=400)
    verify_deadline: str | None = None
    event_date: str | None = None
    event_category: EventCategory = "catalyst"
    severity: EventSeverity = "medium"
    metrics_snapshot: dict[str, Any] = Field(default_factory=dict)
    conflict_claim_ids: list[str] = Field(default_factory=list, max_length=20)
    verdict_tier: VerdictTier | None = None
    lifecycle_stage: LifecycleStage | None = None

    @field_validator("verify_deadline")
    @classmethod
    def check_deadline(cls, value: str | None) -> str | None:
        return validate_optional_date(value)

    @field_validator("event_date")
    @classmethod
    def check_event_date(cls, value: str | None) -> str | None:
        return validate_optional_date(value, allow_month=True)


class IntakeCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposed_items: list[ProposedItemCommit] | None = Field(default=None, max_length=100)
    target_theme_slug: str | None = Field(default=None, max_length=64)
    target_symbol: str | None = Field(default=None, max_length=24)
    target_name: str | None = Field(default=None, max_length=120)
    source_label: str | None = Field(default=None, max_length=160)
    source_type: SourceType = "sellside"
    evidence_tier: EvidenceTier | None = None
    doc_date: str | None = None
    discard: bool = False

    @field_validator("target_symbol")
    @classmethod
    def check_sym(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_logic_symbol(value)

    @field_validator("doc_date")
    @classmethod
    def check_doc_date(cls, value: str | None) -> str | None:
        return validate_optional_date(value)


class HarnessApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: dict[str, Any] | None = None
    markdown: str | None = Field(default=None, max_length=40000)
    perspective: str | None = Field(default=None, max_length=64)
    target_entity_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def require_content(self) -> HarnessApplyRequest:
        if self.payload is None and not (self.markdown and self.markdown.strip()):
            raise ValueError("payload_or_markdown_required")
        return self


class EventWindowCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=240)
    event_date: str = Field(min_length=7, max_length=10)
    theme_slug: str | None = Field(default=None, max_length=64)
    symbol: str | None = Field(default=None, max_length=24)
    severity: EventSeverity = "medium"
    category: EventCategory = "catalyst"
    summary: str = Field(default="", max_length=2000)
    source_batch_id: str | None = Field(default=None, max_length=64)
    status: EventStatus = "upcoming"

    @field_validator("event_date")
    @classmethod
    def check_date(cls, value: str) -> str:
        checked = validate_optional_date(value, allow_month=True)
        if not checked:
            raise ValueError("invalid_event_date")
        return checked

    @field_validator("symbol")
    @classmethod
    def check_symbol(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_logic_symbol(value)


class EventWindowPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=240)
    event_date: str | None = Field(default=None, min_length=7, max_length=10)
    theme_slug: str | None = Field(default=None, max_length=64)
    symbol: str | None = Field(default=None, max_length=24)
    severity: EventSeverity | None = None
    category: EventCategory | None = None
    summary: str | None = Field(default=None, max_length=2000)
    status: EventStatus | None = None

    @field_validator("event_date")
    @classmethod
    def check_date(cls, value: str | None) -> str | None:
        return validate_optional_date(value, allow_month=True)

    @field_validator("symbol")
    @classmethod
    def check_symbol(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_logic_symbol(value)


class RadarRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    update_watchlist_flags: bool = True
    lookback_days: int = Field(default=7, ge=3, le=30)


class CockpitLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: str = Field(min_length=1, max_length=64)
    symbol: str = Field(min_length=2, max_length=24)
    theme_slug: str | None = Field(default=None, max_length=64)
    entity_id: str | None = Field(default=None, max_length=64)
    claim_id: str | None = Field(default=None, max_length=64)
    source_id: str | None = Field(default=None, max_length=64)
    stock_return_pct: float | None = None
    sector_beta_pct: float | None = None
    alpha_return_pct: float | None = None

    @field_validator("symbol")
    @classmethod
    def check_symbol(cls, value: str) -> str:
        return normalize_logic_symbol(value)


class AttributionRecomputeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_ids: list[str] | None = Field(default=None, max_length=200)
    include_claims: bool = True
    horizon_days: int = Field(default=60, ge=5, le=250)
    snapshot_overrides: dict[str, dict[str, Any]] | None = None


class ReportDraftHandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_kind: TargetKind
    target_id: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=200)
