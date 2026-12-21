"""Logic OS: active-adjudication research brain for Research Workbench."""

from __future__ import annotations

from .attribution_engine import enrich_cockpit_journal_entries, recompute_beta_alpha_attribution
from .radar_engine import compute_consensus_radar, refresh_consensus_radar
from .routes import router
from .service import LogicService

__all__ = [
    "LogicService",
    "compute_consensus_radar",
    "enrich_cockpit_journal_entries",
    "recompute_beta_alpha_attribution",
    "refresh_consensus_radar",
    "router",
]
