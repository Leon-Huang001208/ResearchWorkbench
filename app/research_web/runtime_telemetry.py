"""Pure-stdlib runtime telemetry, request-ID tracing, ETag, deprecation headers, SSE heartbeat, and FinOps LLM cost ledger.

Zero third-party dependencies beyond the repository's existing stdlib + `core.observability` logger.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
import re
import resource
import sys
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar, Token
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any, TypeVar
from uuid import uuid4

from core.observability import get_logger

log = get_logger(__name__)

T = TypeVar("T")

# ---------------------------------------------------------------------------
# X-Request-Id tracing
# ---------------------------------------------------------------------------

REQUEST_ID_HEADER: str = "X-Request-Id"
REQUEST_ID_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

current_request_id: ContextVar[str | None] = ContextVar("rwb_request_id", default=None)

try:
    import structlog.contextvars as _structlog_contextvars
except ImportError:  # pragma: no cover - optional structlog fallback
    _structlog_contextvars = None  # type: ignore[assignment]


def resolve_request_id(incoming: str | None) -> str:
    """Echo a valid client `X-Request-Id` or generate a 12-char hex request ID."""
    if isinstance(incoming, str) and REQUEST_ID_RE.fullmatch(incoming):
        return incoming
    return uuid4().hex[:12]


def get_request_id() -> str | None:
    """Return the active request ID bound to the current async/thread context, if any."""
    return current_request_id.get()


def bind_request_id(request_id: str) -> Token[str | None]:
    """Bind `request_id` to contextvars (and structlog contextvars when installed)."""
    token = current_request_id.set(request_id)
    if _structlog_contextvars is not None:
        try:
            _structlog_contextvars.bind_contextvars(request_id=request_id)
        except Exception as exc:  # noqa: BLE001 - tracing helper must never break requests
            log.debug("request_id_context_bind_skipped", error_type=type(exc).__name__)
    return token


def reset_request_id(token: Token[str | None]) -> None:
    """Restore previous request ID contextvar state cleanly."""
    current_request_id.reset(token)
    if _structlog_contextvars is not None:
        try:
            previous = current_request_id.get()
            if previous is None:
                _structlog_contextvars.unbind_contextvars("request_id")
            else:
                _structlog_contextvars.bind_contextvars(request_id=previous)
        except Exception as exc:  # noqa: BLE001 - tracing helper must never break requests
            log.debug("request_id_context_reset_skipped", error_type=type(exc).__name__)


def bind_request_logger(base_logger: Any, request_id: str | None = None) -> Any:
    """Return a structured logger bound with `request_id` when available."""
    rid = request_id if request_id is not None else get_request_id()
    if rid and hasattr(base_logger, "bind"):
        return base_logger.bind(request_id=rid)
    return base_logger


# ---------------------------------------------------------------------------
# ETag / 304 Not Modified helpers
# ---------------------------------------------------------------------------

ETAG_ENABLED_PATHS: frozenset[str] = frozenset(
    {
        "/api/research/data/catalog",
        "/api/research/data/registry",
    }
)


def compute_json_etag(payload_bytes: bytes, *, weak: bool = True) -> str:
    """Compute a deterministic SHA-256 prefix ETag (`W/"<16hex>"` or `"<16hex>"`)."""
    digest = hashlib.sha256(payload_bytes).hexdigest()[:16]
    return f'W/"{digest}"' if weak else f'"{digest}"'


def _strip_weak_prefix(tag: str) -> str:
    cleaned = tag.strip()
    if cleaned.startswith(("W/", "w/")):
        return cleaned[2:].strip()
    return cleaned


def etag_matches(if_none_match: str | None, current_etag: str) -> bool:
    """Evaluate RFC 9110 `If-None-Match` using weak comparison (supports lists and `*`)."""
    if not if_none_match or not current_etag:
        return False
    target = _strip_weak_prefix(current_etag)
    if not target:
        return False
    for raw_item in if_none_match.split(","):
        candidate = raw_item.strip()
        if not candidate:
            continue
        if candidate == "*":
            return True
        if _strip_weak_prefix(candidate) == target:
            return True
    return False


# ---------------------------------------------------------------------------
# Deprecation / Sunset header helper (RFC 9745 & RFC 8594)
# ---------------------------------------------------------------------------


def format_sunset_http_date(sunset_iso: str) -> str:
    """Parse an ISO-8601 date/datetime string into an RFC 8594 IMF-fixdate HTTP-date."""
    raw = str(sunset_iso or "").strip()
    if not raw or "\r" in raw or "\n" in raw:
        raise ValueError("sunset_iso must be a non-empty ISO-8601 date or datetime string")
    normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    parsed = datetime.fromisoformat(normalized)
    if len(raw) == 10 and "T" not in raw and " " not in raw:
        parsed = datetime(parsed.year, parsed.month, parsed.day, 23, 59, 59, tzinfo=UTC)
    elif parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    else:
        parsed = parsed.astimezone(UTC)
    return format_datetime(parsed, usegmt=True)


def apply_deprecation_headers(
    response: Any,
    sunset_iso: str,
    *,
    successor_url: str | None = None,
    route_key: str | None = None,
    telemetry: RuntimeTelemetry | None = None,
) -> Any:
    """Attach RFC `Deprecation: true`, `Sunset`, and optional `Link` successor headers + count hit."""
    sunset_http_date = format_sunset_http_date(sunset_iso)
    response.headers["Deprecation"] = "true"
    response.headers["Sunset"] = sunset_http_date

    clean_successor: str | None = None
    if successor_url is not None:
        clean_successor = str(successor_url).strip()
        if not clean_successor or any(ch in clean_successor for ch in ("\r", "\n", "<", ">")):
            raise ValueError("successor_url must not be empty or contain control/angle characters")
        link_entry = f'<{clean_successor}>; rel="successor-version"'
        existing_link = response.headers.get("Link")
        response.headers["Link"] = f"{existing_link}, {link_entry}" if existing_link else link_entry

    counter_key = str(route_key or clean_successor or "deprecated").strip() or "deprecated"
    target_telemetry = telemetry if telemetry is not None else get_runtime_telemetry()
    hit_count = target_telemetry.record_deprecation_hit(counter_key)

    bind_request_logger(log).info(
        "deprecated_route_served",
        route_key=counter_key,
        sunset=sunset_http_date,
        successor_url=clean_successor,
        hit_count=hit_count,
    )
    return response


# ---------------------------------------------------------------------------
# SSE keep-alive heartbeat helper
# ---------------------------------------------------------------------------

SSE_HEARTBEAT_INTERVAL_SECONDS: float = 15.0
SSE_HEARTBEAT_FRAME: str = ": ping\n\n"


def resolve_sse_heartbeat_seconds(default: float = SSE_HEARTBEAT_INTERVAL_SECONDS) -> float:
    """Resolve SSE keep-alive interval from `RWB_SSE_HEARTBEAT_SECONDS` (clamped 0.01..300s)."""
    raw = os.environ.get("RWB_SSE_HEARTBEAT_SECONDS", "").strip()
    if not raw:
        return max(0.01, float(default))
    try:
        parsed = float(raw)
    except ValueError:
        return max(0.01, float(default))
    if not math.isfinite(parsed) or parsed <= 0.0:
        return max(0.01, float(default))
    return max(0.01, min(parsed, 300.0))


async def iter_sse_with_heartbeat(
    source: AsyncIterator[T],
    *,
    interval_seconds: float | None = None,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[tuple[bool, T | None]]:
    """Yield `(False, item)` from `source`, emitting `(True, None)` keep-alive ticks when idle.

    Uses `asyncio.wait` on a single in-flight `anext(source)` task so timeouts never cancel
    the upstream async generator or lose in-flight events.
    """
    interval = (
        max(0.01, float(interval_seconds))
        if interval_seconds is not None
        else resolve_sse_heartbeat_seconds()
    )
    iterator = source.__aiter__()
    pending: asyncio.Task[T] | None = None

    async def _next_item() -> T:
        return await iterator.__anext__()

    try:
        while True:
            if is_disconnected is not None and await is_disconnected():
                break
            if pending is None:
                pending = asyncio.create_task(_next_item())
            done, _ = await asyncio.wait({pending}, timeout=interval)
            if not done:
                yield (True, None)
                continue
            task = pending
            pending = None
            try:
                item = task.result()
            except StopAsyncIteration:
                break
            yield (False, item)
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            try:
                await pending
            except (asyncio.CancelledError, StopAsyncIteration):
                pass
            except Exception as exc:  # noqa: BLE001 - best-effort cleanup on disconnect
                log.debug("sse_pending_task_cleanup_ignored", error_type=type(exc).__name__)


# ---------------------------------------------------------------------------
# FinOps LLM token/cost ledger
# ---------------------------------------------------------------------------

# Approximate USD per 1M tokens `(prompt_usd_per_1m, completion_usd_per_1m)` used only when
# callers do not pass an explicit `estimated_cost_usd`.
_DEFAULT_MODEL_RATES_PER_1M: dict[str, tuple[float, float]] = {
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-opus-4": (15.00, 75.00),
}


def estimate_llm_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate USD cost for a model call from built-in fallback rates when cost is omitted."""
    key = str(model or "").strip().lower()
    rate = _DEFAULT_MODEL_RATES_PER_1M.get(key)
    if rate is None:
        for prefix, candidate in _DEFAULT_MODEL_RATES_PER_1M.items():
            if key.startswith(prefix):
                rate = candidate
                break
    if rate is None:
        return 0.0
    prompt_rate, completion_rate = rate
    cost = (max(0, int(prompt_tokens)) * prompt_rate / 1_000_000.0) + (
        max(0, int(completion_tokens)) * completion_rate / 1_000_000.0
    )
    return round(cost, 8)


@dataclass(frozen=True)
class LlmUsageRecord:
    workspace_id: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    timestamp_utc: str
    request_id: str | None = None


@dataclass(frozen=True)
class BudgetCheckResult:
    workspace_id: str
    allowed: bool
    spent_usd: float
    projected_usd: float
    limit_usd: float | None
    remaining_usd: float | None
    utilization_ratio: float | None
    reason: str


@dataclass
class _ModelTotals:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


@dataclass
class _WorkspaceTotals:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    by_model: dict[str, _ModelTotals] | None = None

    def __post_init__(self) -> None:
        if self.by_model is None:
            self.by_model = {}


class LlmCostLedger:
    """Thread-safe FinOps LLM token & USD cost tracker with per-workspace rollups and budget checks."""

    def __init__(
        self,
        *,
        default_budget_usd: float | None = None,
        max_records: int = 1024,
    ) -> None:
        if default_budget_usd is not None and (
            not math.isfinite(default_budget_usd) or default_budget_usd < 0.0
        ):
            raise ValueError("default_budget_usd must be a finite non-negative float or None")
        self._lock = threading.Lock()
        self._default_budget_usd = (
            float(default_budget_usd) if default_budget_usd is not None else None
        )
        self._workspace_budgets: dict[str, float] = {}
        self._records: deque[LlmUsageRecord] = deque(maxlen=max(16, int(max_records)))
        self._workspaces: dict[str, _WorkspaceTotals] = {}

    def set_workspace_budget(self, workspace_id: str, limit_usd: float | None) -> None:
        """Configure or clear a USD budget cap for a specific workspace."""
        ws = str(workspace_id or "").strip()
        if not ws:
            raise ValueError("workspace_id must be non-empty")
        if limit_usd is not None and (not math.isfinite(limit_usd) or limit_usd < 0.0):
            raise ValueError("limit_usd must be a finite non-negative float or None")
        with self._lock:
            if limit_usd is None:
                self._workspace_budgets.pop(ws, None)
            else:
                self._workspace_budgets[ws] = float(limit_usd)

    def record(
        self,
        workspace_id: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        estimated_cost_usd: float | None = None,
        *,
        request_id: str | None = None,
    ) -> LlmUsageRecord:
        """Record one LLM usage entry and update cumulative per-workspace & per-model totals."""
        ws = str(workspace_id or "").strip()
        mdl = str(model or "").strip()
        if not ws:
            raise ValueError("workspace_id must be non-empty")
        if not mdl:
            raise ValueError("model must be non-empty")
        p_tok = int(prompt_tokens)
        c_tok = int(completion_tokens)
        if p_tok < 0 or c_tok < 0:
            raise ValueError("token counts must be non-negative")
        if estimated_cost_usd is None:
            cost = estimate_llm_cost_usd(mdl, p_tok, c_tok)
        else:
            cost = float(estimated_cost_usd)
            if not math.isfinite(cost) or cost < 0.0:
                raise ValueError("estimated_cost_usd must be finite and non-negative")

        entry = LlmUsageRecord(
            workspace_id=ws,
            model=mdl,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            estimated_cost_usd=round(cost, 8),
            timestamp_utc=datetime.now(UTC).isoformat(),
            request_id=request_id if request_id is not None else get_request_id(),
        )
        with self._lock:
            self._records.append(entry)
            ws_tot = self._workspaces.get(ws)
            if ws_tot is None:
                ws_tot = _WorkspaceTotals()
                self._workspaces[ws] = ws_tot
            ws_tot.calls += 1
            ws_tot.prompt_tokens += p_tok
            ws_tot.completion_tokens += c_tok
            ws_tot.estimated_cost_usd += cost
            assert ws_tot.by_model is not None
            m_tot = ws_tot.by_model.get(mdl)
            if m_tot is None:
                m_tot = _ModelTotals()
                ws_tot.by_model[mdl] = m_tot
            m_tot.calls += 1
            m_tot.prompt_tokens += p_tok
            m_tot.completion_tokens += c_tok
            m_tot.estimated_cost_usd += cost
        return entry

    def check_budget(
        self,
        workspace_id: str,
        *,
        additional_cost_usd: float = 0.0,
        limit_usd: float | None = None,
    ) -> BudgetCheckResult:
        """Evaluate whether a workspace remains within its USD budget (optionally including projected spend)."""
        ws = str(workspace_id or "").strip()
        if not ws:
            raise ValueError("workspace_id must be non-empty")
        add_cost = float(additional_cost_usd)
        if not math.isfinite(add_cost) or add_cost < 0.0:
            raise ValueError("additional_cost_usd must be finite and non-negative")
        if limit_usd is not None and (not math.isfinite(limit_usd) or limit_usd < 0.0):
            raise ValueError("limit_usd must be finite and non-negative")

        with self._lock:
            ws_tot = self._workspaces.get(ws)
            spent = ws_tot.estimated_cost_usd if ws_tot is not None else 0.0
            effective_limit = (
                float(limit_usd)
                if limit_usd is not None
                else self._workspace_budgets.get(ws, self._default_budget_usd)
            )

        projected = spent + add_cost
        if effective_limit is None:
            return BudgetCheckResult(
                workspace_id=ws,
                allowed=True,
                spent_usd=round(spent, 8),
                projected_usd=round(projected, 8),
                limit_usd=None,
                remaining_usd=None,
                utilization_ratio=None,
                reason="no_budget_limit",
            )
        allowed = projected <= effective_limit + 1e-12
        remaining = max(0.0, effective_limit - projected)
        ratio = (
            (projected / effective_limit)
            if effective_limit > 0.0
            else (1.0 if projected > 0 else 0.0)
        )
        return BudgetCheckResult(
            workspace_id=ws,
            allowed=allowed,
            spent_usd=round(spent, 8),
            projected_usd=round(projected, 8),
            limit_usd=round(effective_limit, 8),
            remaining_usd=round(remaining, 8),
            utilization_ratio=round(ratio, 6),
            reason="within_budget" if allowed else "budget_exceeded",
        )

    def _serialize_workspace_locked(self, ws: str, tot: _WorkspaceTotals) -> dict[str, Any]:
        limit = self._workspace_budgets.get(ws, self._default_budget_usd)
        remaining = max(0.0, limit - tot.estimated_cost_usd) if limit is not None else None
        assert tot.by_model is not None
        by_model = {
            mdl: {
                "calls": mt.calls,
                "prompt_tokens": mt.prompt_tokens,
                "completion_tokens": mt.completion_tokens,
                "total_tokens": mt.prompt_tokens + mt.completion_tokens,
                "estimated_cost_usd": round(mt.estimated_cost_usd, 8),
            }
            for mdl, mt in sorted(tot.by_model.items())
        }
        return {
            "workspace_id": ws,
            "calls": tot.calls,
            "prompt_tokens": tot.prompt_tokens,
            "completion_tokens": tot.completion_tokens,
            "total_tokens": tot.prompt_tokens + tot.completion_tokens,
            "estimated_cost_usd": round(tot.estimated_cost_usd, 8),
            "budget_limit_usd": round(limit, 8) if limit is not None else None,
            "remaining_usd": round(remaining, 8) if remaining is not None else None,
            "by_model": by_model,
        }

    def workspace_rollup(self, workspace_id: str | None = None) -> dict[str, Any]:
        """Return token/cost rollup for one workspace or across all workspaces."""
        with self._lock:
            if workspace_id is not None:
                ws = str(workspace_id).strip()
                tot = self._workspaces.get(ws, _WorkspaceTotals())
                return self._serialize_workspace_locked(ws, tot)

            workspaces_out: dict[str, dict[str, Any]] = {}
            total_calls = 0
            total_prompt = 0
            total_completion = 0
            total_cost = 0.0
            for ws in sorted(self._workspaces):
                tot = self._workspaces[ws]
                workspaces_out[ws] = self._serialize_workspace_locked(ws, tot)
                total_calls += tot.calls
                total_prompt += tot.prompt_tokens
                total_completion += tot.completion_tokens
                total_cost += tot.estimated_cost_usd
            return {
                "total_calls": total_calls,
                "total_prompt_tokens": total_prompt,
                "total_completion_tokens": total_completion,
                "total_tokens": total_prompt + total_completion,
                "total_estimated_cost_usd": round(total_cost, 8),
                "buffered_records": len(self._records),
                "workspaces": workspaces_out,
            }

    def recent_records(
        self,
        workspace_id: str | None = None,
        *,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Return most recent recorded LLM usage items (newest last)."""
        cap = max(1, int(limit))
        with self._lock:
            items = [
                asdict(r)
                for r in self._records
                if workspace_id is None or r.workspace_id == workspace_id
            ]
        return items[-cap:]

    def summary(self) -> dict[str, Any]:
        """Concise FinOps rollup suitable for telemetry snapshots."""
        return self.workspace_rollup(None)

    def reset(self) -> None:
        """Clear recorded entries and totals (preserves default budget configuration)."""
        with self._lock:
            self._records.clear()
            self._workspaces.clear()


# ---------------------------------------------------------------------------
# Bounded per-route latency ring buffer, RSS memory, and event-loop lag probe
# ---------------------------------------------------------------------------

_UUID_SEGMENT_RE = re.compile(r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
_HEX_SEGMENT_RE = re.compile(r"^[a-f0-9]{16,}$")
_NUMERIC_SEGMENT_RE = re.compile(r"^\d+$")


def normalize_route_path(path: str) -> str:
    """Collapse high-cardinality ID path segments so route latency buckets stay bounded."""
    if not path or path == "/":
        return "/"
    parts: list[str] = []
    for seg in path.split("/"):
        if not seg:
            continue
        low = seg.lower()
        if (
            _UUID_SEGMENT_RE.fullmatch(low)
            or _HEX_SEGMENT_RE.fullmatch(low)
            or _NUMERIC_SEGMENT_RE.fullmatch(seg)
        ):
            parts.append("{id}")
        else:
            parts.append(seg)
    return "/" + "/".join(parts)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_vals[lo]
    frac = rank - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def read_rss_memory() -> dict[str, int | float]:
    """Read current process resident memory footprint using pure stdlib `resource.getrusage`."""
    try:
        ru = resource.getrusage(resource.RUSAGE_SELF)
        # macOS reports ru_maxrss in bytes; Linux reports KiB.
        rss_bytes = int(ru.ru_maxrss) if sys.platform == "darwin" else int(ru.ru_maxrss) * 1024
    except Exception:  # noqa: BLE001 - platform fallback
        rss_bytes = 0
    return {
        "rss_bytes": rss_bytes,
        "rss_mb": round(rss_bytes / (1024.0 * 1024.0), 2),
    }


@dataclass
class _RouteLatencyBucket:
    samples: deque[float]
    count: int = 0
    errors: int = 0
    max_ms: float = 0.0
    last_seen: float = 0.0


class RuntimeTelemetry:
    """Bounded in-process runtime telemetry: per-route P50/P95 latency, RSS, loop lag, deprecations, FinOps."""

    def __init__(
        self,
        *,
        max_routes: int = 128,
        window_size: int = 256,
        lag_window_size: int = 120,
        llm_ledger: LlmCostLedger | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._started_mono = time.monotonic()
        self._max_routes = max(8, int(max_routes))
        self._window_size = max(8, int(window_size))
        self._routes: dict[str, _RouteLatencyBucket] = {}
        self._deprecations: dict[str, int] = {}
        self._loop_lag_ms: deque[float] = deque(maxlen=max(8, int(lag_window_size)))
        self._loop_probe_task: asyncio.Task[None] | None = None
        self.llm_ledger: LlmCostLedger = llm_ledger if llm_ledger is not None else LlmCostLedger()

    def record_route_latency(
        self,
        method: str,
        path: str,
        duration_ms: float,
        status_code: int,
    ) -> None:
        """Record a bounded latency sample for `(METHOD normalized_path)`."""
        dur = max(0.0, float(duration_ms)) if math.isfinite(duration_ms) else 0.0
        key = f"{str(method or 'GET').upper()} {normalize_route_path(path)}"
        now_mono = time.monotonic()
        with self._lock:
            bucket = self._routes.get(key)
            if bucket is None:
                if len(self._routes) >= self._max_routes:
                    oldest = min(self._routes.items(), key=lambda kv: kv[1].last_seen)[0]
                    self._routes.pop(oldest, None)
                bucket = _RouteLatencyBucket(samples=deque(maxlen=self._window_size))
                self._routes[key] = bucket
            bucket.samples.append(dur)
            bucket.count += 1
            if int(status_code) >= 500:
                bucket.errors += 1
            bucket.max_ms = max(bucket.max_ms, dur)
            bucket.last_seen = now_mono

    def record_deprecation_hit(self, route_key: str) -> int:
        """Increment and return the hit counter for a deprecated endpoint."""
        key = str(route_key or "deprecated").strip() or "deprecated"
        with self._lock:
            updated = self._deprecations.get(key, 0) + 1
            self._deprecations[key] = updated
            return updated

    def record_event_loop_lag(self, lag_ms: float) -> None:
        """Store one event-loop scheduling lag sample (in milliseconds)."""
        val = max(0.0, float(lag_ms)) if math.isfinite(lag_ms) else 0.0
        with self._lock:
            self._loop_lag_ms.append(val)

    async def measure_event_loop_lag_once(self, interval_seconds: float = 0.05) -> float:
        """Measure single-tick asyncio event-loop scheduling lag in milliseconds."""
        interval = max(0.005, float(interval_seconds))
        t0 = time.perf_counter()
        await asyncio.sleep(interval)
        actual = time.perf_counter() - t0
        lag_ms = max(0.0, (actual - interval) * 1000.0)
        self.record_event_loop_lag(lag_ms)
        return lag_ms

    def start_loop_probe(self, interval_seconds: float | None = None) -> None:
        """Start the lightweight background event-loop lag probe on the active loop."""
        if self._loop_probe_task is not None and not self._loop_probe_task.done():
            return
        if interval_seconds is None:
            raw = os.environ.get("RWB_TELEMETRY_LOOP_PROBE_SECONDS", "1.0").strip()
            try:
                interval = float(raw)
            except ValueError:
                interval = 1.0
        else:
            interval = float(interval_seconds)
        if not math.isfinite(interval) or interval <= 0.0:
            return
        interval = max(0.05, min(interval, 60.0))

        async def _probe_loop() -> None:
            try:
                while True:
                    await self.measure_event_loop_lag_once(interval)
            except asyncio.CancelledError:
                return

        self._loop_probe_task = asyncio.create_task(_probe_loop(), name="rwb-event-loop-lag-probe")

    async def stop_loop_probe(self) -> None:
        """Cancel and await the background event-loop lag probe cleanly."""
        task = self._loop_probe_task
        self._loop_probe_task = None
        if task is None:
            return
        if not task.done():
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def snapshot(self) -> dict[str, Any]:
        """Return a read-only JSON-serializable telemetry summary."""
        with self._lock:
            routes_out: dict[str, dict[str, int | float]] = {}
            for key in sorted(self._routes):
                bucket = self._routes[key]
                ordered = sorted(bucket.samples)
                routes_out[key] = {
                    "count": bucket.count,
                    "errors": bucket.errors,
                    "window_samples": len(ordered),
                    "p50_ms": round(_percentile(ordered, 50.0), 3),
                    "p95_ms": round(_percentile(ordered, 95.0), 3),
                    "max_ms": round(bucket.max_ms, 3),
                }
            lag_list = list(self._loop_lag_ms)
            deprecations_out = dict(sorted(self._deprecations.items()))

        ordered_lag = sorted(lag_list)
        lag_summary: dict[str, int | float | None] = {
            "samples": len(ordered_lag),
            "latest_ms": round(lag_list[-1], 3) if lag_list else None,
            "p50_ms": round(_percentile(ordered_lag, 50.0), 3) if ordered_lag else None,
            "p95_ms": round(_percentile(ordered_lag, 95.0), 3) if ordered_lag else None,
            "max_ms": round(ordered_lag[-1], 3) if ordered_lag else None,
        }
        return {
            "schema": "runtime-telemetry-v1",
            "uptime_seconds": round(max(0.0, time.monotonic() - self._started_mono), 3),
            "memory": read_rss_memory(),
            "event_loop_lag_ms": lag_summary,
            "routes": routes_out,
            "deprecations": deprecations_out,
            "llm_costs": self.llm_ledger.summary(),
        }

    def reset(self) -> None:
        """Reset recorded route, lag, deprecation, and LLM ledger counters (for tests)."""
        with self._lock:
            self._routes.clear()
            self._deprecations.clear()
            self._loop_lag_ms.clear()
        self.llm_ledger.reset()


_GLOBAL_TELEMETRY = RuntimeTelemetry()


def get_runtime_telemetry() -> RuntimeTelemetry:
    """Return the process-wide `RuntimeTelemetry` singleton."""
    return _GLOBAL_TELEMETRY


def telemetry_summary(telemetry: RuntimeTelemetry | None = None) -> dict[str, Any]:
    """Return a read-only telemetry summary dict from the given or process-wide instance."""
    return (telemetry if telemetry is not None else _GLOBAL_TELEMETRY).snapshot()


__all__ = [
    "ETAG_ENABLED_PATHS",
    "REQUEST_ID_HEADER",
    "REQUEST_ID_RE",
    "SSE_HEARTBEAT_FRAME",
    "SSE_HEARTBEAT_INTERVAL_SECONDS",
    "BudgetCheckResult",
    "LlmCostLedger",
    "LlmUsageRecord",
    "RuntimeTelemetry",
    "apply_deprecation_headers",
    "bind_request_id",
    "bind_request_logger",
    "compute_json_etag",
    "current_request_id",
    "estimate_llm_cost_usd",
    "etag_matches",
    "format_sunset_http_date",
    "get_request_id",
    "get_runtime_telemetry",
    "iter_sse_with_heartbeat",
    "normalize_route_path",
    "read_rss_memory",
    "reset_request_id",
    "resolve_request_id",
    "resolve_sse_heartbeat_seconds",
    "telemetry_summary",
]
