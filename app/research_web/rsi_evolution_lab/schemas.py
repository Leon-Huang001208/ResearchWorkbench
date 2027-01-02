"""Shared Pydantic response schemas for RSI Evolution Lab (Pilot A & Pilot B).

Unit convention (strictly enforced across Pilot A, Pilot B, and EvolutionLab UI):
- Fields WITHOUT a `_pct` suffix (`ann_return`, `cum_return`, `max_drawdown`,
  `win_rate`, `bh_dd`, `best_dd`) are decimal ratios (e.g. `0.1348` == +13.48%,
  `-0.1044` == -10.44%).
- Fields WITH a `_pct` suffix (`exposure_pct`, `avg_ret_pct`, `win_rate_pct`,
  `median_pct`, `adverse_tail_pct`, `bh_ret_pct`, `v1_ret_pct`, `best_ret_pct`,
  `fwd_ret_pct`, `impact_pct`, `ann_return_pct`, `cum_return_pct`,
  `max_drawdown_pct`) are percentage points (e.g. `13.48`, `-10.44`, `69.0`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SplitName = Literal["train", "val", "vault"]
VerdictType = Literal["benchmark", "champion", "promoted_candidate", "rejected_overfit", "observe"]
OverallVerdictType = Literal["promoted_candidate", "rejected_overfit", "observe"]
CaseOutcomeType = Literal["win", "loss", "avoided"]


class RuntimeParams(BaseModel):
    """Runtime re-evaluation parameters exposed to the interactive UI bar."""

    entry_score: float = Field(default=65.0, ge=20.0, le=95.0)
    exit_score: float = Field(default=45.0, ge=5.0, le=90.0)
    horizon_days: int = Field(default=20, ge=1, le=252)


class SplitWindow(BaseModel):
    """Walk-forward chronological split descriptor."""

    label: str
    start: str
    end: str
    rows: int
    locked: bool = False


class SplitMetrics(BaseModel):
    """Zero-cost backtest performance metrics for one chronological split."""

    ann_return: float = Field(description="Annualized return as decimal ratio (0.1348 == 13.48%).")
    cum_return: float = Field(description="Cumulative return as decimal ratio.")
    sharpe: float = Field(description="Annualized Sharpe ratio (rf=0, zero cost).")
    max_drawdown: float = Field(
        description="Maximum peak-to-trough drawdown as negative decimal ratio (-0.1044 == -10.44%)."
    )
    win_rate: float = Field(description="Win rate of active holding days as decimal ratio [0, 1].")
    exposure_pct: float = Field(
        description="Average market exposure in percentage points [0, 100]."
    )
    decision_count: int = Field(description="Number of position entry/exit switches in the split.")
    ann_return_pct: float = Field(description="Annualized return in percentage points.")
    cum_return_pct: float = Field(description="Cumulative return in percentage points.")
    max_drawdown_pct: float = Field(description="Maximum drawdown in percentage points.")
    win_rate_pct: float = Field(description="Active-day win rate in percentage points.")


class VersionReport(BaseModel):
    """Comparison row for Benchmark (BH), Champion (V1), or Challenger (V2/V3)."""

    id: Literal["bh", "v1", "v2", "v3"]
    label: str
    role: Literal["benchmark", "champion", "challenger"]
    description: str
    hypothesis: str
    verdict: VerdictType
    verdict_reason: str
    train: SplitMetrics
    val: SplitMetrics
    vault: SplitMetrics


class PitFactorItem(BaseModel):
    """Point-in-time factor observation strictly computed from data <= T-1."""

    name: str
    value: str
    contrib: float


class RedTeamCritique(BaseModel):
    """Programmatic PIT red-team critique of a V1 failure wave on Validation."""

    id: str
    title: str
    wave_type: Literal["drawdown", "whipsaw", "missed_rally"]
    start_date: str
    end_date: str
    impact_pct: float
    v1_action: str
    pit_evidence: list[PitFactorItem]
    diagnosis: str
    evolution_hypothesis: str
    addressed_by: list[str]


class TierBarItem(BaseModel):
    """Score-tier forward return & win-rate summary (4-panel panel 1)."""

    tier: str
    count: int
    avg_ret_pct: float
    win_rate_pct: float


class ReturnHistBin(BaseModel):
    """Single histogram bucket for high-score forward returns (4-panel panel 2)."""

    label: str
    count: int
    is_adverse_tail: bool = False


class ReturnHistogram(BaseModel):
    """Forward return distribution & adverse tail callout (4-panel panel 2)."""

    bins: list[ReturnHistBin]
    median_pct: float
    win_rate_pct: float
    adverse_tail_pct: float
    adverse_note: str


class YearlyStabilityItem(BaseModel):
    """Calendar-year return comparison across Train / Val / Vault (4-panel panel 3)."""

    year: int
    split: SplitName
    bh_ret_pct: float
    v1_ret_pct: float
    best_ret_pct: float
    best_id: str
    signal_count: int


class SparklinePoint(BaseModel):
    """Single point on a case card mini sparkline."""

    date: str
    close: float
    signal: float


class CaseCardItem(BaseModel):
    """Real empirical wave case card with mini sparkline (4-panel panel 4)."""

    id: str
    title: str
    start_date: str
    end_date: str
    outcome: CaseOutcomeType
    score: float
    fwd_ret_pct: float
    summary: str
    sparkline: list[SparklinePoint]


class FourPanelProof(BaseModel):
    """4-panel empirical proof block."""

    tier_bars: list[TierBarItem]
    return_hist: ReturnHistogram
    yearly_stability: list[YearlyStabilityItem]
    case_cards: list[CaseCardItem]


class KlinePoint(BaseModel):
    """Downsampled K-line & timing regime point."""

    date: str
    close: float
    score: float
    v1_pos: float
    best_pos: float
    split: SplitName


class EquityCurvePoint(BaseModel):
    """Downsampled multi-track equity NAV & drawdown point."""

    date: str
    split: SplitName
    bh_nav: float
    v1_nav: float
    v2_nav: float
    v3_nav: float
    bh_dd: float
    best_dd: float


class TimingWaveItem(BaseModel):
    """Clickable inflection/timing wave with PIT factor breakdown."""

    wave_id: str
    start_date: str
    end_date: str
    phase: str
    score: float
    v1_action: str
    best_action: str
    pit_factors: list[PitFactorItem]
    redteam_note: str


class HonestMeta(BaseModel):
    """Transparency & auditability metadata (zero synthetic data, zero cost, locked vault)."""

    data_source: str
    date_range: str
    rows_used: int
    cost_bps: int = 0
    pit_lag_days: int = 1
    vault_locked: bool = True
    elapsed_ms: float
    token_cost_cny: float = 0.0
    share_coverage: str | None = None


class PilotEvolutionResult(BaseModel):
    """Unified payload returned by Pilot A and Pilot B evolution engines."""

    pilot_id: str
    title: str
    subtitle: str
    asset_label: str
    hypothesis_summary: str
    era_note: str
    params: RuntimeParams
    splits: dict[str, SplitWindow]
    best_id: Literal["v1", "v2", "v3"]
    overall_verdict: OverallVerdictType
    verdict_headline: str
    versions: list[VersionReport]
    redteam_critiques: list[RedTeamCritique]
    four_panel: FourPanelProof
    kline_series: list[KlinePoint]
    equity_curves: list[EquityCurvePoint]
    timing_waves: list[TimingWaveItem]
    honest_meta: HonestMeta
