"""Versioned, chronological NAV calculation shared by Research Web adapters."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from core.observability import get_logger

log = get_logger(__name__)
Nav = float | Decimal | str


@dataclass(frozen=True)
class DrawdownResult:
    metric_id: str
    version: str
    baseline: Literal["first_observation", "prior_nav"]
    initial_nav: float
    ratios: tuple[float, ...]
    signed_ratio: float
    peak_index: int | None  # None identifies a peak before the observed window.
    trough_index: int

    @property
    def loss_ratio(self) -> float:
        return abs(self.signed_ratio)


def _positive(value: Nav) -> float:
    try:
        if isinstance(value, bool):
            raise TypeError
        number = float(value)
        if math.isfinite(number) and number > 0:
            return number
    except (ValueError, TypeError, OverflowError):
        pass
    raise ValueError("drawdown_nav_invalid")


@dataclass(frozen=True, init=False)
class MaxDrawdown:
    """Full-window minimum of NAV / running peak - 1, without annualization."""

    metric_id: Literal["risk.max_drawdown"] = "risk.max_drawdown"
    version: Literal["1.0.0"] = "1.0.0"
    unit: Literal["signed_ratio"] = "signed_ratio"

    def calculate(
        self, navs: Sequence[Nav], *, initial_nav: Nav | None, version: str
    ) -> DrawdownResult:
        """Pass None for a window starting at its first observation, else prior capital."""
        try:
            if version != self.version:
                raise ValueError("drawdown_version_unsupported")
            if not navs or isinstance(navs, (str, bytes)):
                raise ValueError("drawdown_window_invalid")
            initial = _positive(navs[0] if initial_nav is None else initial_nav)
            peak = initial
            peak_index = best_peak = 0 if initial_nav is None else None
            worst = 0.0
            trough = 0
            ratios = []
            for index, raw in enumerate(navs):
                value = _positive(raw)
                if value >= peak:
                    peak, peak_index = value, index
                ratio = value / peak - 1.0
                ratios.append(ratio)
                if ratio < worst:
                    worst, best_peak, trough = ratio, peak_index, index
        except ValueError as exc:
            log.warning("drawdown_rejected", code=str(exc))
            raise
        return DrawdownResult(
            self.metric_id,
            self.version,
            "first_observation" if initial_nav is None else "prior_nav",
            initial,
            tuple(ratios),
            worst,
            best_peak,
            trough,
        )


MAX_DRAWDOWN = MaxDrawdown()
