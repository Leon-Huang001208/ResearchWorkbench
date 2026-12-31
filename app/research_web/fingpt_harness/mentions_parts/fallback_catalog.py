"""Combined built-in multi-asset benchmark fallback catalog for `@` mentions."""

from __future__ import annotations

from typing import Any

from .fallback_equities_funds import _FALLBACK_EQUITIES_AND_FUNDS
from .fallback_indices_commodities import _FALLBACK_INDICES_AND_COMMODITIES

# Built-in multi-asset benchmark catalog covering major CN/HK/US equities (offline fallback),
# indices, ETFs, public funds, bonds/convertible bonds, global & SGE commodities, and main futures.
_FALLBACK_TICKERS: tuple[dict[str, Any], ...] = (
    *_FALLBACK_EQUITIES_AND_FUNDS,
    *_FALLBACK_INDICES_AND_COMMODITIES,
)
