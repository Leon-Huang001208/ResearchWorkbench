"""Vibe-Trading Shadow Account & 30/90-Day Cash Calendar package."""

from __future__ import annotations

from .cash_calendar import MAX_HORIZON_DAYS, MIN_HORIZON_DAYS, build_cash_calendar
from .csv_importer import (
    DB_FILENAME,
    LIVE_EXECUTION_ENABLED,
    ShadowAccountError,
    compute_fill_hash,
    get_shadow_overview,
    import_broker_csv,
    list_shadow_accounts,
    list_shadow_fills,
)
from .routes import router
from .shadow_replay import ALLOWED_RULE_KINDS, compare_and_replay_shadow

__all__ = [
    "ALLOWED_RULE_KINDS",
    "DB_FILENAME",
    "LIVE_EXECUTION_ENABLED",
    "MAX_HORIZON_DAYS",
    "MIN_HORIZON_DAYS",
    "ShadowAccountError",
    "build_cash_calendar",
    "compare_and_replay_shadow",
    "compute_fill_hash",
    "get_shadow_overview",
    "import_broker_csv",
    "list_shadow_accounts",
    "list_shadow_fills",
    "router",
]
