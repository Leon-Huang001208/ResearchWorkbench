"""Reusable pure-stdlib & httpx-compatible HTTP retry, timeout budget, proxy-strip, and error mapping helpers.

Design invariants:
- No vendor secrets, tokens, query parameters, or raw exception bodies ever reach logs or `ProviderError`.
- Redirects are rejected by default (`follow_redirects=False` -> `ProviderError("redirect_denied")`).
- Proxy environment variables are stripped by default (`trust_env=False` / `ProxyHandler({})`) so local
  system proxies never hijack domestic market-data endpoints.
- Strict shared timeout budget (`TimeoutBudget`) prevents retry loops from exceeding caller deadlines.
"""

from __future__ import annotations

import asyncio
import os
import time
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx

from core.observability import get_logger

from .providers import ProviderError

log = get_logger(__name__)

PROXY_ENV_KEYS: tuple[str, ...] = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)

RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})

_RETRYABLE_PROVIDER_CODES: frozenset[str] = frozenset(
    {
        "provider_timeout",
        "vendor_unreachable",
        "vendor_rate_limited",
    }
)


def strip_proxy_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a shallow copy of `env` (or `os.environ`) with proxy variables removed."""
    source = os.environ if env is None else env
    return {k: v for k, v in source.items() if k not in PROXY_ENV_KEYS}


@contextmanager
def no_proxy_env() -> Iterator[None]:
    """Temporarily clear proxy environment variables for the duration of a sync vendor call."""
    saved: dict[str, str] = {}
    for key in PROXY_ENV_KEYS:
        val = os.environ.pop(key, None)
        if val is not None:
            saved[key] = val
    try:
        yield
    finally:
        for key, val in saved.items():
            os.environ[key] = val


def build_httpx_client_kwargs(
    *,
    timeout: float = 10.0,
    transport: Any = None,
    headers: Mapping[str, str] | None = None,
    follow_redirects: bool = False,
    strip_proxy: bool = True,
) -> dict[str, Any]:
    """Build safe `httpx.AsyncClient` / `httpx.Client` keyword arguments."""
    if timeout <= 0:
        raise ValueError("http_timeout_must_be_positive")
    kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(timeout),
        "follow_redirects": follow_redirects,
        "trust_env": not strip_proxy,
    }
    if transport is not None:
        kwargs["transport"] = transport
    if headers:
        kwargs["headers"] = dict(headers)
    return kwargs


@dataclass
class TimeoutBudget:
    """Monotonic wall-clock timeout budget shared across HTTP retry attempts."""

    total_seconds: float
    clock: Callable[[], float] = time.monotonic
    started_at: float = field(init=False)

    def __post_init__(self) -> None:
        if self.total_seconds <= 0:
            raise ValueError("timeout_budget_must_be_positive")
        self.started_at = self.clock()

    @property
    def deadline(self) -> float:
        return self.started_at + self.total_seconds

    def remaining(self) -> float:
        return max(0.0, self.deadline - self.clock())

    def expired(self) -> bool:
        return self.remaining() <= 0.0

    def per_attempt_timeout(self, cap: float | None = None) -> float:
        rem = self.remaining()
        if rem <= 0.0:
            raise ProviderError("deadline")
        if cap is not None and cap > 0:
            return min(rem, cap)
        return rem


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded exponential backoff retry policy for transient provider HTTP faults."""

    max_attempts: int = 3
    base_delay: float = 0.25
    max_delay: float = 3.0
    backoff_factor: float = 2.0
    retryable_statuses: frozenset[int] = RETRYABLE_HTTP_STATUSES

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts_must_be_positive")
        if self.base_delay < 0 or self.max_delay < 0 or self.backoff_factor < 1.0:
            raise ValueError("invalid_retry_backoff_policy")

    def delay_for_attempt(self, attempt_index: int) -> float:
        """Compute bounded backoff delay after the given 1-indexed failed attempt."""
        if attempt_index < 1:
            return 0.0
        delay = self.base_delay * (self.backoff_factor ** (attempt_index - 1))
        return min(self.max_delay, max(0.0, delay))


def classify_http_status(status_code: int) -> str:
    """Map an HTTP status code to a fixed, non-sensitive DataHub error code."""
    if 300 <= status_code < 400:
        return "redirect_denied"
    if status_code == 401:
        return "vendor_auth_failed"
    if status_code == 403:
        return "vendor_permission_denied"
    if status_code == 404:
        return "vendor_not_found"
    if status_code == 408:
        return "provider_timeout"
    if status_code == 429:
        return "vendor_rate_limited"
    if 500 <= status_code < 600:
        return "vendor_unreachable"
    return f"http_{status_code}"


def sanitize_http_error(exc: BaseException) -> ProviderError:
    """Convert any HTTP/transport/timeout exception into a fixed safe `ProviderError`."""
    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return ProviderError("provider_timeout")
    if isinstance(exc, httpx.HTTPStatusError):
        return ProviderError(classify_http_status(exc.response.status_code))
    if isinstance(exc, urllib.error.HTTPError):
        return ProviderError(classify_http_status(int(exc.code)))
    if isinstance(exc, (httpx.TransportError, urllib.error.URLError, OSError)):
        return ProviderError("vendor_unreachable")
    return ProviderError("provider_error")


def is_retryable_error(exc: BaseException) -> bool:
    """Return True only for transient transport, timeout, rate-limit, or 5xx faults."""
    if isinstance(exc, asyncio.CancelledError):
        return False
    if isinstance(exc, ProviderError):
        return str(exc) in _RETRYABLE_PROVIDER_CODES
    if isinstance(exc, (TimeoutError, httpx.TimeoutException, httpx.TransportError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_HTTP_STATUSES
    if isinstance(exc, urllib.error.HTTPError):
        return int(exc.code) in RETRYABLE_HTTP_STATUSES
    return isinstance(exc, (urllib.error.URLError, OSError))


async def async_request_with_retry(
    client: Any,
    method: str,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    json_body: Any = None,
    policy: RetryPolicy | None = None,
    budget: TimeoutBudget | None = None,
    per_attempt_cap: float | None = None,
    max_bytes: int | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> httpx.Response:
    """Execute an async httpx request with bounded retries, shared deadline, and sanitized errors."""
    eff_policy = policy or RetryPolicy()
    last_error: ProviderError | None = None

    for attempt in range(1, eff_policy.max_attempts + 1):
        req_kwargs: dict[str, Any] = {}
        if params is not None:
            req_kwargs["params"] = params
        if headers is not None:
            req_kwargs["headers"] = headers
        if json_body is not None:
            req_kwargs["json"] = json_body
        if budget is not None:
            req_kwargs["timeout"] = budget.per_attempt_timeout(cap=per_attempt_cap)
        elif per_attempt_cap is not None:
            req_kwargs["timeout"] = per_attempt_cap

        try:
            response = await client.request(method, url, **req_kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - sanitize boundary before retry/re-raise
            mapped = sanitize_http_error(exc)
            last_error = mapped
            if attempt >= eff_policy.max_attempts or not is_retryable_error(exc):
                log.warning(
                    "datahub_http_request_failed",
                    attempt=attempt,
                    error_code=str(mapped),
                    error_type=type(exc).__name__,
                )
                raise mapped from None
            delay = eff_policy.delay_for_attempt(attempt)
            if budget is not None:
                rem = budget.remaining()
                if rem <= 0.0:
                    raise ProviderError("deadline") from None
                delay = min(delay, rem)
            log.debug(
                "datahub_http_request_retrying",
                attempt=attempt,
                error_code=str(mapped),
                delay_seconds=round(delay, 3),
            )
            if delay > 0.0:
                await sleep(delay)
            continue

        status_code = int(response.status_code)
        if 300 <= status_code < 400 or getattr(response, "is_redirect", False):
            raise ProviderError("redirect_denied")

        if status_code >= 400:
            code = classify_http_status(status_code)
            last_error = ProviderError(code)
            if attempt < eff_policy.max_attempts and status_code in eff_policy.retryable_statuses:
                delay = eff_policy.delay_for_attempt(attempt)
                if budget is not None:
                    rem = budget.remaining()
                    if rem <= 0.0:
                        raise ProviderError("deadline")
                    delay = min(delay, rem)
                log.debug(
                    "datahub_http_status_retrying",
                    attempt=attempt,
                    status_code=status_code,
                    delay_seconds=round(delay, 3),
                )
                if delay > 0.0:
                    await sleep(delay)
                continue
            log.warning(
                "datahub_http_status_failed",
                attempt=attempt,
                status_code=status_code,
                error_code=code,
            )
            raise last_error

        if max_bytes is not None:
            content_len_hdr = response.headers.get("content-length")
            if content_len_hdr is not None:
                try:
                    if int(content_len_hdr) > max_bytes:
                        raise ProviderError("response_size_limit")
                except ValueError as exc:
                    raise ProviderError("invalid_content_length") from exc
            if len(response.content) > max_bytes:
                raise ProviderError("response_size_limit")

        return response

    raise last_error or ProviderError("provider_error")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise ProviderError("redirect_denied")


def sync_urlopen_with_retry(
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    data: bytes | None = None,
    method: str | None = None,
    policy: RetryPolicy | None = None,
    budget: TimeoutBudget | None = None,
    timeout: float = 10.0,
    strip_proxy: bool = True,
    max_bytes: int | None = None,
    opener: urllib.request.OpenerDirector | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, dict[str, str], bytes]:
    """Pure-stdlib synchronous HTTP fetch with proxy stripping, retry backoff, and sanitized errors."""
    eff_policy = policy or RetryPolicy()
    if opener is None:
        handlers: list[Any] = [_NoRedirectHandler()]
        if strip_proxy:
            handlers.append(urllib.request.ProxyHandler({}))
        eff_opener = urllib.request.build_opener(*handlers)
    else:
        eff_opener = opener

    req = urllib.request.Request(
        url,
        data=data,
        headers=dict(headers or {}),
        method=method or ("POST" if data is not None else "GET"),
    )
    last_error: ProviderError | None = None

    for attempt in range(1, eff_policy.max_attempts + 1):
        attempt_timeout = (
            budget.per_attempt_timeout(cap=timeout) if budget is not None else float(timeout)
        )
        try:
            with eff_opener.open(req, timeout=attempt_timeout) as resp:
                status_code = int(getattr(resp, "status", 200))
                resp_headers = {str(k).lower(): str(v) for k, v in resp.headers.items()}
                if max_bytes is not None:
                    raw_len = resp_headers.get("content-length")
                    if raw_len is not None:
                        try:
                            if int(raw_len) > max_bytes:
                                raise ProviderError("response_size_limit")
                        except ValueError as exc:
                            raise ProviderError("invalid_content_length") from exc
                    body = resp.read(max_bytes + 1)
                    if len(body) > max_bytes:
                        raise ProviderError("response_size_limit")
                else:
                    body = resp.read()
                return status_code, resp_headers, body
        except ProviderError as exc:
            last_error = exc
            if attempt >= eff_policy.max_attempts or not is_retryable_error(exc):
                raise
        except Exception as exc:  # noqa: BLE001 - sanitize boundary before retry/re-raise
            mapped = sanitize_http_error(exc)
            last_error = mapped
            if attempt >= eff_policy.max_attempts or not is_retryable_error(exc):
                log.warning(
                    "datahub_sync_http_failed",
                    attempt=attempt,
                    error_code=str(mapped),
                    error_type=type(exc).__name__,
                )
                raise mapped from None
            delay = eff_policy.delay_for_attempt(attempt)
            if budget is not None:
                rem = budget.remaining()
                if rem <= 0.0:
                    raise ProviderError("deadline") from None
                delay = min(delay, rem)
            log.debug(
                "datahub_sync_http_retrying",
                attempt=attempt,
                error_code=str(mapped),
                delay_seconds=round(delay, 3),
            )
            if delay > 0.0:
                sleep(delay)

    raise last_error or ProviderError("provider_error")
