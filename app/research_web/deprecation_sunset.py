"""RFC 8594 / RFC 9745 API Deprecation & Sunset registry and ASGI middleware.

Provides:
- A structured `DeprecationSunsetRegistry` of deprecated HTTP endpoints.
- RFC-compliant header generation (`Deprecation`, `Sunset`, and
  `Link: <...>; rel="successor-version"`).
- Thread-safe per-endpoint hit counters and timestamps.
- A 14-day zero-traffic readiness summary to determine when an endpoint can be
  safely retired after its sunset date.
- A pure ASGI 3.0 `DeprecationSunsetMiddleware` compatible with FastAPI and
  Starlette applications without streaming overhead.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

DEFAULT_ZERO_TRAFFIC_DAYS = 14
_TEMPLATE_PARAM_RE = re.compile(r"\{[^{}]+\}")


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _compile_path_pattern(pattern: str) -> re.Pattern[str]:
    """Compile an exact, `{param}` template, or `*` wildcard path into a regex."""
    normalized = "/" + pattern.strip().lstrip("/")
    if normalized != "/" and normalized.endswith("/"):
        normalized = normalized.rstrip("/")
    parts: list[str] = []
    pos = 0
    for match in re.finditer(r"(\{[^{}]+\}|\*)", normalized):
        parts.append(re.escape(normalized[pos : match.start()]))
        token = match.group(1)
        if token == "*":
            parts.append(".*")
        else:
            parts.append("[^/]+")
        pos = match.end()
    parts.append(re.escape(normalized[pos:]))
    return re.compile("^" + "".join(parts) + "/?$")


def format_sunset_http_date(dt: datetime) -> str:
    """Format a datetime as an RFC 9110 / RFC 8594 IMF-fixdate GMT string."""
    return format_datetime(_ensure_utc(dt), usegmt=True)


def format_deprecation_header(deprecated_since: datetime | None) -> str:
    """Format RFC 9745 `Deprecation` header (`@<unix-epoch>` or `true`)."""
    if deprecated_since is None:
        return "true"
    epoch = int(_ensure_utc(deprecated_since).timestamp())
    return f"@{epoch}"


def format_successor_link(successor_path: str) -> str:
    """Format RFC 8288 / RFC 8594 `Link` value for a successor version."""
    cleaned = successor_path.strip()
    if not cleaned:
        raise ValueError("successor_path must be non-empty when provided")
    return f'<{cleaned}>; rel="successor-version"'


@dataclass(frozen=True)
class DeprecatedEndpointSpec:
    """Declarative specification of a deprecated HTTP API endpoint."""

    endpoint_id: str
    path_pattern: str
    sunset_at: datetime
    method: str = "*"
    deprecated_since: datetime | None = None
    successor_path: str | None = None
    reason: str = ""
    owner: str = ""
    min_zero_traffic_days: int = DEFAULT_ZERO_TRAFFIC_DAYS

    def __post_init__(self) -> None:
        if not self.endpoint_id or not self.endpoint_id.strip():
            raise ValueError("endpoint_id must be a non-empty string")
        if not self.path_pattern or not self.path_pattern.startswith("/"):
            raise ValueError(f"path_pattern must start with '/': {self.path_pattern!r}")
        if self.min_zero_traffic_days < 0:
            raise ValueError("min_zero_traffic_days must be >= 0")
        object.__setattr__(self, "method", self.method.strip().upper() or "*")
        object.__setattr__(self, "sunset_at", _ensure_utc(self.sunset_at))
        if self.deprecated_since is not None:
            object.__setattr__(self, "deprecated_since", _ensure_utc(self.deprecated_since))

    def build_headers(self) -> dict[str, str]:
        """Build RFC 8594 / RFC 9745 response headers for this endpoint."""
        headers: dict[str, str] = {
            "Deprecation": format_deprecation_header(self.deprecated_since),
            "Sunset": format_sunset_http_date(self.sunset_at),
        }
        if self.successor_path:
            headers["Link"] = format_successor_link(self.successor_path)
        return headers


@dataclass
class _EndpointTelemetry:
    registered_at: datetime
    total_hits: int = 0
    first_hit_at: datetime | None = None
    last_hit_at: datetime | None = None
    hits_by_method: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class _CompiledEntry:
    spec: DeprecatedEndpointSpec
    regex: re.Pattern[str]


class DeprecationSunsetRegistry:
    """Thread-safe registry for deprecated endpoints, RFC headers, and sunset readiness."""

    def __init__(
        self,
        specs: list[DeprecatedEndpointSpec] | None = None,
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._lock = threading.RLock()
        self._clock = clock
        self._entries: dict[str, _CompiledEntry] = {}
        self._telemetry: dict[str, _EndpointTelemetry] = {}
        for spec in specs or []:
            self.register(spec)

    def register(
        self,
        spec: DeprecatedEndpointSpec,
        *,
        observation_started_at: datetime | None = None,
    ) -> None:
        """Register or replace a deprecated endpoint specification."""
        compiled = _CompiledEntry(spec=spec, regex=_compile_path_pattern(spec.path_pattern))
        started = (
            _ensure_utc(observation_started_at)
            if observation_started_at is not None
            else _ensure_utc(self._clock())
        )
        with self._lock:
            self._entries[spec.endpoint_id] = compiled
            self._telemetry.setdefault(
                spec.endpoint_id,
                _EndpointTelemetry(registered_at=started),
            )

    def unregister(self, endpoint_id: str) -> bool:
        """Remove an endpoint from the registry. Returns True if it existed."""
        with self._lock:
            existed = self._entries.pop(endpoint_id, None) is not None
            self._telemetry.pop(endpoint_id, None)
            return existed

    def list_specs(self) -> list[DeprecatedEndpointSpec]:
        """Return all registered endpoint specifications in registration order."""
        with self._lock:
            return [entry.spec for entry in self._entries.values()]

    def match(self, method: str, path: str) -> DeprecatedEndpointSpec | None:
        """Return the first matching deprecated endpoint spec for `(method, path)`."""
        norm_method = method.strip().upper()
        norm_path = path.split("?", 1)[0]
        with self._lock:
            for entry in self._entries.values():
                spec_method = entry.spec.method
                if spec_method != "*" and spec_method != norm_method:
                    continue
                if entry.regex.match(norm_path):
                    return entry.spec
        return None

    def record_hit(
        self,
        endpoint_id: str,
        *,
        method: str = "GET",
        at: datetime | None = None,
    ) -> int:
        """Increment hit counter for `endpoint_id` and return updated total."""
        now = _ensure_utc(at) if at is not None else _ensure_utc(self._clock())
        norm_method = method.strip().upper() or "GET"
        with self._lock:
            if endpoint_id not in self._entries:
                raise KeyError(f"Unknown deprecated endpoint_id: {endpoint_id!r}")
            stats = self._telemetry[endpoint_id]
            stats.total_hits += 1
            if stats.first_hit_at is None:
                stats.first_hit_at = now
            stats.last_hit_at = now
            stats.hits_by_method[norm_method] = stats.hits_by_method.get(norm_method, 0) + 1
            total = stats.total_hits
        log.info(
            "deprecated_api_hit",
            endpoint_id=endpoint_id,
            method=norm_method,
            total_hits=total,
        )
        return total

    def reset_metrics(self, *, observation_started_at: datetime | None = None) -> None:
        """Clear hit counters and reset observation start timestamps."""
        started = (
            _ensure_utc(observation_started_at)
            if observation_started_at is not None
            else _ensure_utc(self._clock())
        )
        with self._lock:
            for endpoint_id in self._entries:
                self._telemetry[endpoint_id] = _EndpointTelemetry(registered_at=started)

    def endpoint_metrics(self, endpoint_id: str) -> dict[str, Any]:
        """Return raw hit telemetry snapshot for a single registered endpoint."""
        with self._lock:
            if endpoint_id not in self._entries:
                raise KeyError(f"Unknown deprecated endpoint_id: {endpoint_id!r}")
            stats = self._telemetry[endpoint_id]
            return {
                "endpointId": endpoint_id,
                "totalHits": stats.total_hits,
                "firstHitAt": stats.first_hit_at.isoformat() if stats.first_hit_at else None,
                "lastHitAt": stats.last_hit_at.isoformat() if stats.last_hit_at else None,
                "registeredAt": stats.registered_at.isoformat(),
                "hitsByMethod": dict(sorted(stats.hits_by_method.items())),
            }

    def readiness_summary(
        self,
        *,
        now: datetime | None = None,
        zero_traffic_days: int = DEFAULT_ZERO_TRAFFIC_DAYS,
    ) -> dict[str, Any]:
        """Evaluate 14-day zero-traffic retirement readiness across all registered endpoints."""
        if zero_traffic_days < 0:
            raise ValueError("zero_traffic_days must be >= 0")
        evaluated_at = _ensure_utc(now) if now is not None else _ensure_utc(self._clock())

        items: list[dict[str, Any]] = []
        counts = {
            "readyForRemoval": 0,
            "quietAwaitingSunset": 0,
            "activeTraffic": 0,
            "observingZeroTraffic": 0,
        }

        with self._lock:
            snapshot = [
                (entry.spec, self._telemetry[entry.spec.endpoint_id])
                for entry in self._entries.values()
            ]

        for spec, stats in snapshot:
            required_days = max(zero_traffic_days, spec.min_zero_traffic_days)
            reference_time = (
                stats.last_hit_at if stats.last_hit_at is not None else stats.registered_at
            )
            quiet_seconds = max(0.0, (evaluated_at - reference_time).total_seconds())
            quiet_days = round(quiet_seconds / 86400.0, 3)
            past_sunset = evaluated_at >= spec.sunset_at
            zero_traffic_window_met = quiet_days >= float(required_days)
            ready_for_removal = zero_traffic_window_met and past_sunset

            if ready_for_removal:
                status = "ready_for_removal"
                counts["readyForRemoval"] += 1
            elif zero_traffic_window_met and not past_sunset:
                status = "quiet_awaiting_sunset"
                counts["quietAwaitingSunset"] += 1
            elif stats.total_hits > 0:
                status = "active_traffic"
                counts["activeTraffic"] += 1
            else:
                status = "observing_zero_traffic"
                counts["observingZeroTraffic"] += 1

            items.append(
                {
                    "endpointId": spec.endpoint_id,
                    "method": spec.method,
                    "pathPattern": spec.path_pattern,
                    "successorPath": spec.successor_path,
                    "deprecatedSince": (
                        spec.deprecated_since.isoformat() if spec.deprecated_since else None
                    ),
                    "sunsetAt": spec.sunset_at.isoformat(),
                    "sunsetHttpDate": format_sunset_http_date(spec.sunset_at),
                    "reason": spec.reason,
                    "owner": spec.owner,
                    "totalHits": stats.total_hits,
                    "lastHitAt": stats.last_hit_at.isoformat() if stats.last_hit_at else None,
                    "observationStartedAt": stats.registered_at.isoformat(),
                    "requiredZeroTrafficDays": required_days,
                    "quietDays": quiet_days,
                    "zeroTrafficWindowMet": zero_traffic_window_met,
                    "pastSunset": past_sunset,
                    "readyForRemoval": ready_for_removal,
                    "status": status,
                }
            )

        return {
            "schemaVersion": 1,
            "evaluatedAt": evaluated_at.isoformat(),
            "windowDays": zero_traffic_days,
            "totalEndpoints": len(items),
            "summary": counts,
            "endpoints": items,
        }


def _merge_asgi_headers(
    raw_headers: list[tuple[bytes, bytes]],
    additions: dict[str, str],
) -> list[tuple[bytes, bytes]]:
    """Merge RFC 8594 headers into ASGI raw header list without clobbering `Link`."""
    result = list(raw_headers)
    existing_lower = {k.lower() for k, _ in result}
    for name, value in additions.items():
        key_bytes = name.lower().encode("latin-1")
        val_bytes = value.encode("latin-1")
        if key_bytes == b"link":
            # RFC 8288 allows multiple Link headers; avoid exact duplicate.
            if not any(k.lower() == b"link" and v == val_bytes for k, v in result):
                result.append((key_bytes, val_bytes))
        elif key_bytes not in existing_lower:
            result.append((key_bytes, val_bytes))
            existing_lower.add(key_bytes)
    return result


class DeprecationSunsetMiddleware:
    """Pure ASGI 3.0 middleware injecting RFC 8594 headers and recording hit telemetry."""

    def __init__(self, app: Any, *, registry: DeprecationSunsetRegistry) -> None:
        self.app = app
        self.registry = registry

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[..., Any],
        send: Callable[..., Any],
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        path = str(scope.get("path") or "/")
        spec = self.registry.match(method, path)
        if spec is None:
            await self.app(scope, receive, send)
            return

        self.registry.record_hit(spec.endpoint_id, method=method)
        extra_headers = spec.build_headers()

        async def send_with_sunset_headers(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                raw_headers = list(message.get("headers") or [])
                message = {
                    **message,
                    "headers": _merge_asgi_headers(raw_headers, extra_headers),
                }
            await send(message)

        await self.app(scope, receive, send_with_sunset_headers)


def build_default_registry(
    *,
    clock: Callable[[], datetime] = _utc_now,
) -> DeprecationSunsetRegistry:
    """Return the default RWB catalog of legacy/superseded API endpoints for sunset tracking."""
    return DeprecationSunsetRegistry(
        specs=[
            DeprecatedEndpointSpec(
                endpoint_id="legacy-report-projects-list",
                method="GET",
                path_pattern="/api/research/report-projects",
                deprecated_since=datetime(2026, 10, 15, tzinfo=UTC),
                sunset_at=datetime(2027, 6, 30, tzinfo=UTC),
                successor_path="/api/research/report-workflows",
                reason="Legacy report-project list superseded by versioned Report Workflows API.",
                owner="research-web",
            ),
            DeprecatedEndpointSpec(
                endpoint_id="legacy-market-calendar-alias",
                method="GET",
                path_pattern="/api/research/market/calendar",
                deprecated_since=datetime(2026, 12, 24, tzinfo=UTC),
                sunset_at=datetime(2027, 6, 30, tzinfo=UTC),
                successor_path="/api/research/events/calendar-feed",
                reason="Legacy market calendar view retired in favor of Intel Calendar Timeline.",
                owner="research-web",
            ),
            DeprecatedEndpointSpec(
                endpoint_id="legacy-etf-static-backtest-alias",
                method="POST",
                path_pattern="/api/research/simulation/etf-legacy",
                deprecated_since=datetime(2026, 12, 22, tzinfo=UTC),
                sunset_at=datetime(2027, 6, 30, tzinfo=UTC),
                successor_path="/api/research/pit-cockpit/etf-backtest",
                reason="Archived JSON paper backtest superseded by PIT Cockpit ETF Backtest API.",
                owner="research-web",
            ),
        ],
        clock=clock,
    )
