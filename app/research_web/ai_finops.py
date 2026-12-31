"""LLM FinOps: semantic response cache and complexity-based model tier router.

Pure standard-library implementation with direct integration hooks for
`app.research_web.runtime_telemetry.LlmCostLedger`. Zero imports from
`research_engine`, `data_layer`, or retired legacy packages.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Literal

from core.observability import get_logger

from .runtime_telemetry import BudgetCheckResult, LlmCostLedger, estimate_llm_cost_usd

log = get_logger(__name__)

ModelTier = Literal["fast", "standard", "flagship"]

_WHITESPACE_RE = re.compile(r"\s+")

_FAST_TASK_KINDS: frozenset[str] = frozenset(
    {
        "autocomplete",
        "classification",
        "classify",
        "extraction",
        "extract",
        "intent",
        "nl_parse",
        "routing",
        "summary_short",
        "tagging",
        "title",
        "translation",
    }
)

_FLAGSHIP_TASK_KINDS: frozenset[str] = frozenset(
    {
        "causal_attribution",
        "deep_research",
        "ic_verdict",
        "investment_memo",
        "multi_doc_synthesis",
        "portfolio_rebalance",
        "strategy_audit",
        "thesis_critique",
    }
)

_TIER_ORDER: tuple[ModelTier, ...] = ("fast", "standard", "flagship")


def normalize_prompt_text(prompt: str) -> str:
    """Normalize prompt text by trimming and collapsing whitespace."""
    if not isinstance(prompt, str):
        raise TypeError("prompt must be a string")
    return _WHITESPACE_RE.sub(" ", prompt.strip())


def compute_prompt_hash(prompt: str) -> str:
    """Return a deterministic SHA-256 hex digest of normalized prompt text."""
    normalized = normalize_prompt_text(prompt)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_context_digest(context: Any) -> str:
    """Return a deterministic SHA-256 digest for optional structured or text context."""
    if context is None or context == "":
        return ""
    if isinstance(context, str):
        normalized = _WHITESPACE_RE.sub(" ", context.strip())
        if not normalized:
            return ""
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    serialized = json.dumps(context, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SemanticCacheKey:
    """Normalized composite key for semantic LLM response caching."""

    task_type: str
    symbol: str
    prompt_hash: str
    context_digest: str

    def as_tuple(self) -> tuple[str, str, str, str]:
        return (self.task_type, self.symbol, self.prompt_hash, self.context_digest)


def build_cache_key(
    task_type: str,
    symbol: str | None,
    prompt_or_hash: str,
    context_digest: Any = None,
    *,
    is_hashed: bool = False,
) -> SemanticCacheKey:
    """Build a normalized `SemanticCacheKey` from task metadata, prompt, and context."""
    norm_task = str(task_type or "").strip().lower()
    if not norm_task:
        raise ValueError("task_type must be non-empty")
    norm_symbol = str(symbol or "").strip().upper()
    if is_hashed:
        norm_prompt_hash = str(prompt_or_hash or "").strip().lower()
        if not norm_prompt_hash:
            raise ValueError("prompt_hash must be non-empty")
    else:
        norm_prompt_hash = compute_prompt_hash(prompt_or_hash)

    if isinstance(context_digest, str) and re.fullmatch(r"[a-fA-F0-9]{64}", context_digest.strip()):
        norm_ctx = context_digest.strip().lower()
    else:
        norm_ctx = compute_context_digest(context_digest)

    return SemanticCacheKey(
        task_type=norm_task,
        symbol=norm_symbol,
        prompt_hash=norm_prompt_hash,
        context_digest=norm_ctx,
    )


@dataclass(frozen=True)
class CacheEntry:
    """Single cached LLM response with expiry and FinOps cost metadata."""

    key: SemanticCacheKey
    value: Any
    created_at_mono: float
    expires_at_mono: float
    estimated_cost_usd: float = 0.0
    model: str = ""
    hit_count: int = 0


@dataclass(frozen=True)
class CacheLookupResult:
    """Structured cache lookup result including hit status and savings metadata."""

    hit: bool
    key: SemanticCacheKey
    value: Any = None
    estimated_usd_saved: float = 0.0
    remaining_ttl_seconds: float = 0.0
    model: str = ""


class SemanticResponseCache:
    """Thread-safe bounded LRU+TTL cache keyed by `(task_type, symbol, prompt_hash, context_digest)`."""

    def __init__(
        self,
        *,
        max_entries: int = 512,
        default_ttl_seconds: float = 300.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if int(max_entries) < 1:
            raise ValueError("max_entries must be >= 1")
        ttl = float(default_ttl_seconds)
        if not math.isfinite(ttl) or ttl <= 0.0:
            raise ValueError("default_ttl_seconds must be a finite positive float")
        self._lock = threading.RLock()
        self._max_entries = int(max_entries)
        self._default_ttl_seconds = ttl
        self._clock: Callable[[], float] = clock if clock is not None else time.monotonic
        self._entries: OrderedDict[tuple[str, str, str, str], CacheEntry] = OrderedDict()
        self._cache_hits = 0
        self._cache_misses = 0
        self._estimated_usd_saved = 0.0
        self._evictions = 0
        self._expired_evictions = 0

    @property
    def cache_hits(self) -> int:
        with self._lock:
            return self._cache_hits

    @property
    def cache_misses(self) -> int:
        with self._lock:
            return self._cache_misses

    @property
    def estimated_usd_saved(self) -> float:
        with self._lock:
            return round(self._estimated_usd_saved, 8)

    def _purge_expired_locked(self, now: float) -> int:
        expired_keys = [k for k, entry in self._entries.items() if entry.expires_at_mono <= now]
        for k in expired_keys:
            self._entries.pop(k, None)
        self._expired_evictions += len(expired_keys)
        return len(expired_keys)

    def put(
        self,
        task_type: str,
        symbol: str | None,
        prompt_or_hash: str,
        value: Any,
        context_digest: Any = None,
        *,
        ttl_seconds: float | None = None,
        estimated_cost_usd: float = 0.0,
        model: str = "",
        is_hashed: bool = False,
    ) -> CacheEntry:
        """Insert or update a cached response under its normalized semantic key."""
        key = build_cache_key(
            task_type,
            symbol,
            prompt_or_hash,
            context_digest,
            is_hashed=is_hashed,
        )
        ttl = self._default_ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        if not math.isfinite(ttl) or ttl <= 0.0:
            raise ValueError("ttl_seconds must be a finite positive float")
        cost = float(estimated_cost_usd)
        if not math.isfinite(cost) or cost < 0.0:
            raise ValueError("estimated_cost_usd must be finite and non-negative")

        now = self._clock()
        entry = CacheEntry(
            key=key,
            value=value,
            created_at_mono=now,
            expires_at_mono=now + ttl,
            estimated_cost_usd=round(cost, 8),
            model=str(model or "").strip(),
            hit_count=0,
        )
        tuple_key = key.as_tuple()
        with self._lock:
            self._purge_expired_locked(now)
            if tuple_key in self._entries:
                self._entries.move_to_end(tuple_key)
                self._entries[tuple_key] = entry
            else:
                while len(self._entries) >= self._max_entries:
                    self._entries.popitem(last=False)
                    self._evictions += 1
                self._entries[tuple_key] = entry
        log.debug(
            "ai_finops_cache_put",
            task_type=key.task_type,
            symbol=key.symbol,
            ttl_seconds=ttl,
            estimated_cost_usd=entry.estimated_cost_usd,
        )
        return entry

    def lookup(
        self,
        task_type: str,
        symbol: str | None,
        prompt_or_hash: str,
        context_digest: Any = None,
        *,
        is_hashed: bool = False,
    ) -> CacheLookupResult:
        """Look up a cached response and update hit/miss/savings counters."""
        key = build_cache_key(
            task_type,
            symbol,
            prompt_or_hash,
            context_digest,
            is_hashed=is_hashed,
        )
        tuple_key = key.as_tuple()
        now = self._clock()
        with self._lock:
            entry = self._entries.get(tuple_key)
            if entry is None:
                self._cache_misses += 1
                return CacheLookupResult(hit=False, key=key)
            if entry.expires_at_mono <= now:
                self._entries.pop(tuple_key, None)
                self._expired_evictions += 1
                self._cache_misses += 1
                return CacheLookupResult(hit=False, key=key)

            self._entries.move_to_end(tuple_key)
            updated = CacheEntry(
                key=entry.key,
                value=entry.value,
                created_at_mono=entry.created_at_mono,
                expires_at_mono=entry.expires_at_mono,
                estimated_cost_usd=entry.estimated_cost_usd,
                model=entry.model,
                hit_count=entry.hit_count + 1,
            )
            self._entries[tuple_key] = updated
            self._cache_hits += 1
            self._estimated_usd_saved += entry.estimated_cost_usd
            remaining = max(0.0, entry.expires_at_mono - now)
            return CacheLookupResult(
                hit=True,
                key=key,
                value=entry.value,
                estimated_usd_saved=entry.estimated_cost_usd,
                remaining_ttl_seconds=round(remaining, 4),
                model=entry.model,
            )

    def get(
        self,
        task_type: str,
        symbol: str | None,
        prompt_or_hash: str,
        context_digest: Any = None,
        *,
        is_hashed: bool = False,
    ) -> Any | None:
        """Convenience wrapper returning the cached payload on hit or `None` on miss."""
        result = self.lookup(
            task_type,
            symbol,
            prompt_or_hash,
            context_digest,
            is_hashed=is_hashed,
        )
        return result.value if result.hit else None

    def invalidate(
        self,
        *,
        task_type: str | None = None,
        symbol: str | None = None,
    ) -> int:
        """Invalidate matching entries (or all entries if both filters are omitted)."""
        norm_task = str(task_type).strip().lower() if task_type is not None else None
        norm_symbol = str(symbol).strip().upper() if symbol is not None else None
        with self._lock:
            to_remove = [
                k
                for k in self._entries
                if (norm_task is None or k[0] == norm_task)
                and (norm_symbol is None or k[1] == norm_symbol)
            ]
            for k in to_remove:
                self._entries.pop(k, None)
            return len(to_remove)

    def clear(self) -> None:
        """Remove all cached entries while preserving cumulative FinOps counters."""
        with self._lock:
            self._entries.clear()

    def stats(self) -> dict[str, Any]:
        """Return a thread-safe FinOps telemetry snapshot for the cache."""
        now = self._clock()
        with self._lock:
            self._purge_expired_locked(now)
            total = self._cache_hits + self._cache_misses
            hit_rate = (self._cache_hits / total) if total > 0 else 0.0
            return {
                "cache_hits": self._cache_hits,
                "cache_misses": self._cache_misses,
                "total_lookups": total,
                "hit_rate": round(hit_rate, 6),
                "estimated_usd_saved": round(self._estimated_usd_saved, 8),
                "active_entries": len(self._entries),
                "max_entries": self._max_entries,
                "evictions": self._evictions,
                "expired_evictions": self._expired_evictions,
            }


# ---------------------------------------------------------------------------
# Model Tier Router
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelProfileSpec:
    """Cost and capability profile for one routed model tier."""

    tier: ModelTier
    model_id: str
    provider: str
    max_context_tokens: int
    prompt_usd_per_1m: float
    completion_usd_per_1m: float
    supports_tools: bool = True
    description: str = ""

    def estimate_cost_usd(self, prompt_tokens: int, completion_tokens: int) -> float:
        p_tok = max(0, int(prompt_tokens))
        c_tok = max(0, int(completion_tokens))
        cost = (p_tok * self.prompt_usd_per_1m / 1_000_000.0) + (
            c_tok * self.completion_usd_per_1m / 1_000_000.0
        )
        return round(cost, 8)


DEFAULT_TIER_PROFILES: dict[ModelTier, ModelProfileSpec] = {
    "fast": ModelProfileSpec(
        tier="fast",
        model_id="gpt-4o-mini",
        provider="openai-compatible",
        max_context_tokens=128_000,
        prompt_usd_per_1m=0.15,
        completion_usd_per_1m=0.60,
        supports_tools=True,
        description="Low-latency low-cost tier for classification, extraction, and NL parsing.",
    ),
    "standard": ModelProfileSpec(
        tier="standard",
        model_id="deepseek-reasoner",
        provider="deepseek-official",
        max_context_tokens=128_000,
        prompt_usd_per_1m=0.55,
        completion_usd_per_1m=2.19,
        supports_tools=True,
        description="Balanced analytical tier for FinGPT QA, comparisons, and moderate tool chains.",
    ),
    "flagship": ModelProfileSpec(
        tier="flagship",
        model_id="claude-sonnet-4",
        provider="anthropic",
        max_context_tokens=200_000,
        prompt_usd_per_1m=3.00,
        completion_usd_per_1m=15.00,
        supports_tools=True,
        description="High-reasoning flagship tier for deep multi-doc memos and IC verdicts.",
    ),
}


@dataclass(frozen=True)
class RoutingDecision:
    """Deterministic model tier routing output with cost-savings estimation."""

    task_kind: str
    classified_tier: ModelTier
    selected_tier: ModelTier
    model_id: str
    provider: str
    estimated_prompt_tokens: int
    expected_completion_tokens: int
    estimated_cost_usd: float
    baseline_tier: ModelTier
    baseline_model_id: str
    baseline_cost_usd: float
    estimated_savings_usd: float
    savings_ratio: float
    reasons: tuple[str, ...]
    budget_downgraded: bool = False
    budget_allowed: bool = True

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["reasons"] = list(self.reasons)
        return payload


def estimate_tokens_from_chars(context_chars: int) -> int:
    """Conservative token estimator handling mixed CJK/English research prompts."""
    chars = max(0, int(context_chars))
    if chars == 0:
        return 0
    return max(1, math.ceil(chars / 2.5))


class ModelTierRouter:
    """Classifies task complexity into `fast`/`standard`/`flagship` and estimates FinOps savings."""

    def __init__(
        self,
        profiles: dict[ModelTier, ModelProfileSpec] | None = None,
    ) -> None:
        resolved = dict(DEFAULT_TIER_PROFILES)
        if profiles is not None:
            for tier, spec in profiles.items():
                if tier not in _TIER_ORDER:
                    raise ValueError(f"unsupported model tier: {tier}")
                resolved[tier] = spec
        self._profiles: dict[ModelTier, ModelProfileSpec] = resolved

    def profile_for(self, tier: ModelTier) -> ModelProfileSpec:
        if tier not in self._profiles:
            raise ValueError(f"unsupported model tier: {tier}")
        return self._profiles[tier]

    def classify_task_tier(
        self,
        task_kind: str,
        *,
        context_chars: int = 0,
        context_tokens: int | None = None,
        tool_depth: int = 0,
        requires_reasoning: bool = False,
        multi_doc_count: int = 1,
    ) -> ModelTier:
        """Deterministically classify task complexity into `fast`, `standard`, or `flagship`."""
        kind = str(task_kind or "").strip().lower()
        if not kind:
            raise ValueError("task_kind must be non-empty")
        depth = max(0, int(tool_depth))
        docs = max(1, int(multi_doc_count))
        tokens = (
            max(0, int(context_tokens))
            if context_tokens is not None
            else estimate_tokens_from_chars(context_chars)
        )

        if (
            kind in _FLAGSHIP_TASK_KINDS
            or depth >= 4
            or tokens >= 32_000
            or docs >= 5
            or (requires_reasoning and tokens >= 12_000)
        ):
            return "flagship"

        if (
            kind in _FAST_TASK_KINDS
            and depth <= 1
            and tokens <= 4_000
            and docs <= 1
            and not requires_reasoning
        ):
            return "fast"

        return "standard"

    def route(
        self,
        task_kind: str,
        *,
        context_chars: int = 0,
        context_tokens: int | None = None,
        tool_depth: int = 0,
        expected_completion_tokens: int = 800,
        requires_reasoning: bool = False,
        multi_doc_count: int = 1,
        baseline_tier: ModelTier = "flagship",
        workspace_id: str | None = None,
        ledger: LlmCostLedger | None = None,
    ) -> RoutingDecision:
        """Select optimal model profile, apply optional budget guard, and estimate USD savings."""
        kind = str(task_kind or "").strip().lower()
        depth = max(0, int(tool_depth))
        docs = max(1, int(multi_doc_count))
        prompt_tokens = (
            max(0, int(context_tokens))
            if context_tokens is not None
            else estimate_tokens_from_chars(context_chars)
        )
        completion_tokens = max(0, int(expected_completion_tokens))

        classified = self.classify_task_tier(
            kind,
            context_tokens=prompt_tokens,
            tool_depth=depth,
            requires_reasoning=requires_reasoning,
            multi_doc_count=docs,
        )
        reasons: list[str] = [f"classified:{classified}"]
        if kind in _FLAGSHIP_TASK_KINDS:
            reasons.append("flagship_task_kind")
        elif kind in _FAST_TASK_KINDS and classified == "fast":
            reasons.append("fast_task_kind")
        if depth >= 4:
            reasons.append(f"deep_tool_chain:{depth}")
        if prompt_tokens >= 32_000:
            reasons.append(f"large_context:{prompt_tokens}")
        if docs >= 5:
            reasons.append(f"multi_doc:{docs}")

        selected_tier: ModelTier = classified
        selected_profile = self.profile_for(selected_tier)
        estimated_cost = selected_profile.estimate_cost_usd(prompt_tokens, completion_tokens)
        budget_downgraded = False
        budget_allowed = True

        if ledger is not None and workspace_id:
            check: BudgetCheckResult = ledger.check_budget(
                workspace_id, additional_cost_usd=estimated_cost
            )
            if not check.allowed:
                start_idx = _TIER_ORDER.index(selected_tier)
                found_within_budget = False
                for idx in range(start_idx - 1, -1, -1):
                    candidate_tier = _TIER_ORDER[idx]
                    candidate_profile = self.profile_for(candidate_tier)
                    candidate_cost = candidate_profile.estimate_cost_usd(
                        prompt_tokens, completion_tokens
                    )
                    candidate_check = ledger.check_budget(
                        workspace_id, additional_cost_usd=candidate_cost
                    )
                    if candidate_check.allowed:
                        selected_tier = candidate_tier
                        selected_profile = candidate_profile
                        estimated_cost = candidate_cost
                        budget_downgraded = True
                        found_within_budget = True
                        reasons.append(f"budget_downgrade:{classified}->{candidate_tier}")
                        break
                if not found_within_budget:
                    budget_allowed = False
                    reasons.append("budget_exceeded_even_at_fast")

        baseline_profile = self.profile_for(baseline_tier)
        baseline_cost = baseline_profile.estimate_cost_usd(prompt_tokens, completion_tokens)
        savings_usd = max(0.0, baseline_cost - estimated_cost)
        savings_ratio = (savings_usd / baseline_cost) if baseline_cost > 0.0 else 0.0

        decision = RoutingDecision(
            task_kind=kind,
            classified_tier=classified,
            selected_tier=selected_tier,
            model_id=selected_profile.model_id,
            provider=selected_profile.provider,
            estimated_prompt_tokens=prompt_tokens,
            expected_completion_tokens=completion_tokens,
            estimated_cost_usd=round(estimated_cost, 8),
            baseline_tier=baseline_tier,
            baseline_model_id=baseline_profile.model_id,
            baseline_cost_usd=round(baseline_cost, 8),
            estimated_savings_usd=round(savings_usd, 8),
            savings_ratio=round(savings_ratio, 6),
            reasons=tuple(reasons),
            budget_downgraded=budget_downgraded,
            budget_allowed=budget_allowed,
        )
        log.debug(
            "ai_finops_model_routed",
            task_kind=kind,
            selected_tier=selected_tier,
            model_id=selected_profile.model_id,
            estimated_savings_usd=decision.estimated_savings_usd,
        )
        return decision

    def record_routed_usage(
        self,
        ledger: LlmCostLedger,
        workspace_id: str,
        decision: RoutingDecision,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        cache_hit: bool = False,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Record realized usage into `LlmCostLedger` and compute actual vs baseline savings."""
        p_tok = max(0, int(prompt_tokens))
        c_tok = max(0, int(completion_tokens))
        baseline_profile = self.profile_for(decision.baseline_tier)
        baseline_actual_usd = baseline_profile.estimate_cost_usd(p_tok, c_tok)

        if cache_hit:
            return {
                "workspace_id": workspace_id,
                "model_id": decision.model_id,
                "selected_tier": decision.selected_tier,
                "cache_hit": True,
                "charged_usd": 0.0,
                "baseline_usd": round(baseline_actual_usd, 8),
                "total_saved_usd": round(baseline_actual_usd, 8),
                "ledger_recorded": False,
            }

        profile = self.profile_for(decision.selected_tier)
        explicit_cost = profile.estimate_cost_usd(p_tok, c_tok)
        fallback_cost = estimate_llm_cost_usd(decision.model_id, p_tok, c_tok)
        charged_usd = explicit_cost if explicit_cost > 0.0 else fallback_cost

        usage_record = ledger.record(
            workspace_id,
            decision.model_id,
            p_tok,
            c_tok,
            estimated_cost_usd=charged_usd,
            request_id=request_id,
        )
        saved_usd = max(0.0, baseline_actual_usd - usage_record.estimated_cost_usd)
        return {
            "workspace_id": workspace_id,
            "model_id": decision.model_id,
            "selected_tier": decision.selected_tier,
            "cache_hit": False,
            "charged_usd": usage_record.estimated_cost_usd,
            "baseline_usd": round(baseline_actual_usd, 8),
            "total_saved_usd": round(saved_usd, 8),
            "ledger_recorded": True,
            "timestamp_utc": usage_record.timestamp_utc,
        }


_default_finops_lock = threading.Lock()
_default_semantic_cache: SemanticResponseCache | None = None
_default_model_tier_router: ModelTierRouter | None = None


def get_semantic_cache() -> SemanticResponseCache:
    """Return the process-wide default `SemanticResponseCache`."""
    global _default_semantic_cache
    with _default_finops_lock:
        if _default_semantic_cache is None:
            _default_semantic_cache = SemanticResponseCache()
        return _default_semantic_cache


def get_model_tier_router() -> ModelTierRouter:
    """Return the process-wide default `ModelTierRouter`."""
    global _default_model_tier_router
    with _default_finops_lock:
        if _default_model_tier_router is None:
            _default_model_tier_router = ModelTierRouter()
        return _default_model_tier_router


def reset_finops_runtime() -> tuple[SemanticResponseCache, ModelTierRouter]:
    """Replace and return fresh default FinOps cache and router instances (for tests)."""
    global _default_semantic_cache, _default_model_tier_router
    with _default_finops_lock:
        _default_semantic_cache = SemanticResponseCache()
        _default_model_tier_router = ModelTierRouter()
        return _default_semantic_cache, _default_model_tier_router


__all__ = [
    "DEFAULT_TIER_PROFILES",
    "CacheEntry",
    "CacheLookupResult",
    "ModelProfileSpec",
    "ModelTier",
    "ModelTierRouter",
    "RoutingDecision",
    "SemanticCacheKey",
    "SemanticResponseCache",
    "build_cache_key",
    "compute_context_digest",
    "compute_prompt_hash",
    "estimate_tokens_from_chars",
    "get_model_tier_router",
    "get_semantic_cache",
    "normalize_prompt_text",
    "reset_finops_runtime",
]
