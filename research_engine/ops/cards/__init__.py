"""Modular Feishu Interactive Card JSON 2.0 builders (V4 Executive Edition)."""

from __future__ import annotations

from research_engine.ops.cards.diagnosis_cards import (
    build_index_diagnosis_card,
    build_sector_diagnosis_card,
    build_stock_diagnosis_card,
)
from research_engine.ops.cards.market_briefs_cards import (
    build_daily_post_close_card,
    build_midday_card,
    build_pre_market_card,
    build_weekly_allocation_card,
)
from research_engine.ops.cards.portfolio_alert_cards import (
    build_command_hub_card,
    build_intraday_alert_card,
    build_journal_list_card,
    build_mandate_allocation_card,
    build_research_intake_card,
    build_trade_receipt_card,
    build_watchlist_radar_card,
)
from research_engine.ops.cards.primitives import (
    CARD_THEME,
    DECAY_LIGHT_BADGE,
    DEFAULT_COCKPIT_URL,
    DEFAULT_WATCHLIST_QUICK_ADD_ITEMS,
    MAX_BUTTONS_PER_ROW,
    MAX_CARD_UTF8_BYTES,
    MAX_TABLES_PER_CARD,
    REGIME_META,
    SENTIMENT_ZH,
    VALID_ROW_HEIGHTS,
    extract_card_fallback_text,
    regime_tag_color,
    regime_template,
    regime_zh,
    validate_feishu_card_payload,
)

__all__ = [
    "CARD_THEME",
    "DECAY_LIGHT_BADGE",
    "DEFAULT_COCKPIT_URL",
    "DEFAULT_WATCHLIST_QUICK_ADD_ITEMS",
    "MAX_BUTTONS_PER_ROW",
    "MAX_CARD_UTF8_BYTES",
    "MAX_TABLES_PER_CARD",
    "REGIME_META",
    "SENTIMENT_ZH",
    "VALID_ROW_HEIGHTS",
    "build_command_hub_card",
    "build_daily_post_close_card",
    "build_index_diagnosis_card",
    "build_intraday_alert_card",
    "build_journal_list_card",
    "build_mandate_allocation_card",
    "build_midday_card",
    "build_pre_market_card",
    "build_research_intake_card",
    "build_sector_diagnosis_card",
    "build_stock_diagnosis_card",
    "build_trade_receipt_card",
    "build_watchlist_radar_card",
    "build_weekly_allocation_card",
    "extract_card_fallback_text",
    "regime_tag_color",
    "regime_template",
    "regime_zh",
    "validate_feishu_card_payload",
]
