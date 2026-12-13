"""Dynamic research framework router, patch/major evolution, and wiki distillation."""

from .registry import (
    BUILTIN_RESEARCH_FRAMEWORKS,
    ResearchFramework,
    distill_framework_from_wiki,
    evolve_framework,
    route_frameworks,
    route_frameworks_with_wiki,
)

__all__ = [
    "BUILTIN_RESEARCH_FRAMEWORKS",
    "ResearchFramework",
    "distill_framework_from_wiki",
    "evolve_framework",
    "route_frameworks",
    "route_frameworks_with_wiki",
]
