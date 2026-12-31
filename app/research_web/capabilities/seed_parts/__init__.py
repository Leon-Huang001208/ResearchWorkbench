"""Partitioned built-in capability seed declarations."""

from .atomic_specs import (
    ATOMIC_GJ_AND_THEMATIC_SPECS,
    ATOMIC_INSTITUTE_SPECS,
    ATOMIC_SW31_SPECS,
)
from .core_skill_specs import CORE_SKILL_SPECS, QUESTION_INPUT
from .market_and_empirical_specs import (
    EMPIRICAL_INSTITUTE_SPECS,
    MARKET_ANALYSIS_SPECS,
)
from .quant_skill_specs import QUANT_SKILL_SPECS

__all__ = [
    "ATOMIC_GJ_AND_THEMATIC_SPECS",
    "ATOMIC_INSTITUTE_SPECS",
    "ATOMIC_SW31_SPECS",
    "CORE_SKILL_SPECS",
    "EMPIRICAL_INSTITUTE_SPECS",
    "MARKET_ANALYSIS_SPECS",
    "QUANT_SKILL_SPECS",
    "QUESTION_INPUT",
]
