"""4-school 10-master weighted equity evaluation consuming RWB DataHub A-share/HK metrics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

INVESTMENT_MASTERS: tuple[dict[str, Any], ...] = (
    {"id": "buffett", "name": "Warren Buffett", "school": "value", "weight": 0.14},
    {"id": "munger", "name": "Charlie Munger", "school": "value", "weight": 0.10},
    {"id": "klarman", "name": "Seth Klarman", "school": "value", "weight": 0.10},
    {"id": "graham", "name": "Benjamin Graham", "school": "value", "weight": 0.08},
    {"id": "lynch", "name": "Peter Lynch", "school": "growth", "weight": 0.12},
    {"id": "fisher", "name": "Philip Fisher", "school": "growth", "weight": 0.10},
    {"id": "druckenmiller", "name": "Stanley Druckenmiller", "school": "growth", "weight": 0.08},
    {"id": "terry_smith", "name": "Terry Smith", "school": "quality", "weight": 0.10},
    {"id": "howard_marks", "name": "Howard Marks", "school": "cycle", "weight": 0.10},
    {"id": "dalio", "name": "Ray Dalio", "school": "cycle", "weight": 0.08},
)


@dataclass(frozen=True)
class MasterEvaluation:
    asset: str
    weighted_score: float
    school_scores: dict[str, float]
    master_scores: dict[str, float]
    missing_metrics: list[str]


def _clamp(score: float) -> float:
    return round(max(0.0, min(100.0, score)), 2)


def evaluate_with_investment_masters(
    asset: str,
    metrics: dict[str, float | None],
) -> MasterEvaluation:
    """Score an A-share or HK equity across 4 schools / 10 masters using DataHub metrics."""
    required_keys = ("roe", "pe_ttm", "pb", "rev_growth", "debt_to_equity", "fcf_margin")
    missing = [k for k in required_keys if metrics.get(k) is None]

    roe = float(metrics.get("roe") or 0.0)
    pe = float(metrics.get("pe_ttm") or 0.0)
    pb = float(metrics.get("pb") or 0.0)
    growth = float(metrics.get("rev_growth") or 0.0)
    dte = float(metrics.get("debt_to_equity") or 0.0)
    fcf = float(metrics.get("fcf_margin") or 0.0)

    value_base = _clamp(
        (45.0 if 0 < pe <= 15 else 25.0 if 0 < pe <= 25 else 10.0)
        + (30.0 if 0 < pb <= 2.0 else 15.0 if 0 < pb <= 4.0 else 5.0)
        + (25.0 if roe >= 15 else 12.0 if roe >= 8 else 0.0)
    )
    growth_base = _clamp(
        (50.0 if growth >= 20 else 30.0 if growth >= 10 else 10.0)
        + (30.0 if roe >= 15 else 15.0 if roe >= 10 else 5.0)
        + (20.0 if 0 < pe <= max(growth * 1.2, 15.0) else 5.0)
    )
    quality_base = _clamp(
        (45.0 if roe >= 18 else 25.0 if roe >= 12 else 10.0)
        + (35.0 if fcf >= 10 else 20.0 if fcf > 0 else 0.0)
        + (20.0 if dte <= 0.6 else 10.0 if dte <= 1.2 else 0.0)
    )
    cycle_base = _clamp(
        (40.0 if 0 < pb <= 1.8 else 20.0 if 0 < pb <= 3.0 else 10.0)
        + (30.0 if dte <= 0.8 else 10.0)
        + (30.0 if fcf >= 5 else 10.0)
    )

    school_scores = {
        "value": value_base,
        "growth": growth_base,
        "quality": quality_base,
        "cycle": cycle_base,
    }
    master_scores = {m["id"]: school_scores[m["school"]] for m in INVESTMENT_MASTERS}
    weighted = round(
        sum(master_scores[m["id"]] * float(m["weight"]) for m in INVESTMENT_MASTERS), 2
    )
    log.info(
        "skill_investment_masters_evaluated",
        asset=asset,
        weighted_score=weighted,
        missing=len(missing),
    )
    return MasterEvaluation(
        asset=asset,
        weighted_score=weighted,
        school_scores=school_scores,
        master_scores=master_scores,
        missing_metrics=missing,
    )


def evaluate_masters_from_unified_store(
    adapter: Any,
    symbol: str,
    *,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Score an equity across 4 schools / 10 masters directly from Option-A PIT financials & wiki."""
    profile = adapter.read_asset_profile(symbol)
    fin = adapter.read_pit_financials(symbol, as_of=as_of)
    metric_inputs: dict[str, float | None] = {
        "roe": fin.get("roe"),
        "pe_ttm": fin.get("pe_ttm"),
        "pb": fin.get("pb"),
        "rev_growth": fin.get("rev_growth"),
        "debt_to_equity": fin.get("debt_to_equity"),
        "fcf_margin": fin.get("fcf_margin"),
    }
    evaluation = evaluate_with_investment_masters(profile.get("symbol") or symbol, metric_inputs)
    query_terms = " ".join(
        part
        for part in (symbol, str(profile.get("name") or ""), str(profile.get("sector_sw1") or ""))
        if part
    )
    wiki_hits = (
        adapter.query_wiki_context(
            query_terms, sw1=profile.get("sector_sw1") or None, limit=3, as_of=as_of
        )
        if query_terms and hasattr(adapter, "query_wiki_context")
        else []
    )
    return {
        "symbol": profile.get("symbol") or symbol,
        "name": profile.get("name") or "",
        "sector_sw1": profile.get("sector_sw1") or "",
        "as_of": as_of or fin.get("latest_trade_date") or "",
        "latest_financial_available_at": fin.get("latest_available_at"),
        "metrics_used": metric_inputs,
        "evaluation": evaluation,
        "source": "option_a_unified_lake:financial_records_pit+bars_daily_raw",
        "wiki_context": [
            {
                "node_id": h.node_id,
                "title": h.title,
                "active_era": h.active_era,
                "excerpt": h.active_thesis_excerpt[:240],
            }
            for h in wiki_hits
        ],
    }
