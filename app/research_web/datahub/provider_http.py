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
import weakref
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx

from core.observability import get_logger

from .providers import ProviderError

log = get_logger(__name__)
_DEFAULT_HTTPX_STREAM = httpx.stream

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
    connect_timeout: float | None = None,
    raw_timeout: float | None = None,
    transport: Any = None,
    base_url: str | None = None,
    headers: Mapping[str, str] | None = None,
    follow_redirects: bool = False,
    strip_proxy: bool = True,
    verify: bool | None = None,
    limits: httpx.Limits | None = None,
) -> dict[str, Any]:
    """Build safe `httpx.AsyncClient` / `httpx.Client` keyword arguments."""
    if raw_timeout is not None:
        if raw_timeout <= 0:
            raise ValueError("http_timeout_must_be_positive")
        timeout_arg: Any = raw_timeout
    else:
        if timeout <= 0:
            raise ValueError("http_timeout_must_be_positive")
        if connect_timeout is not None:
            if connect_timeout <= 0:
                raise ValueError("http_timeout_must_be_positive")
            timeout_arg = httpx.Timeout(timeout, connect=connect_timeout)
        else:
            timeout_arg = httpx.Timeout(timeout)
    kwargs: dict[str, Any] = {
        "timeout": timeout_arg,
        "follow_redirects": follow_redirects,
        "trust_env": not strip_proxy,
    }
    if base_url is not None:
        kwargs["base_url"] = base_url
    if transport is not None:
        kwargs["transport"] = transport
    elif verify is not None:
        kwargs["verify"] = verify
    if headers:
        kwargs["headers"] = dict(headers)
    if limits is not None:
        kwargs["limits"] = limits
    return kwargs


def log_provider_http_failure(
    logger: Any,
    event: str,
    *,
    provider: str,
    exc: BaseException,
    started_at: float | None = None,
    **extra: Any,
) -> ProviderError:
    """Emit a structured, secret-free warning for a provider HTTP/network failure."""
    sanitized = sanitize_http_error(exc)
    fields: dict[str, Any] = {
        "provider": provider,
        "error_code": str(sanitized),
        "error_type": type(exc).__name__,
    }
    if started_at is not None:
        fields["duration_ms"] = round((time.perf_counter() - started_at) * 1000, 1)
    fields.update(extra)
    logger.warning(event, **fields)
    return sanitized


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
    data: Any = None,
    content: Any = None,
    policy: RetryPolicy | None = None,
    budget: TimeoutBudget | None = None,
    per_attempt_cap: float | None = None,
    max_bytes: int | None = None,
    passthrough_statuses: frozenset[int] = frozenset(),
    status_error_mapper: Callable[[int], str] = classify_http_status,
    provider: str | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> httpx.Response:
    """Execute an async httpx request with bounded retries, shared deadline, and sanitized errors."""
    eff_policy = policy or RetryPolicy()
    last_error: ProviderError | None = None
    started = time.perf_counter()

    for attempt in range(1, eff_policy.max_attempts + 1):
        req_kwargs: dict[str, Any] = {}
        if params is not None:
            req_kwargs["params"] = params
        if headers is not None:
            req_kwargs["headers"] = headers
        if json_body is not None:
            req_kwargs["json"] = json_body
        if data is not None:
            req_kwargs["data"] = data
        if content is not None:
            req_kwargs["content"] = content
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
                log_fields: dict[str, Any] = {
                    "attempt": attempt,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "error_code": str(mapped),
                    "error_type": type(exc).__name__,
                }
                if provider is not None:
                    log_fields["provider"] = provider
                log.warning("datahub_http_request_failed", **log_fields)
                raise mapped from None
            delay = eff_policy.delay_for_attempt(attempt)
            if budget is not None:
                rem = budget.remaining()
                if rem <= 0.0:
                    raise ProviderError("deadline") from None
                delay = min(delay, rem)
            log.debug(
                "datahub_http_request_retrying",
                provider=provider,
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

        if status_code >= 400 and status_code not in passthrough_statuses:
            code = status_error_mapper(status_code)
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
                    provider=provider,
                    attempt=attempt,
                    status_code=status_code,
                    delay_seconds=round(delay, 3),
                )
                if delay > 0.0:
                    await sleep(delay)
                continue
            status_log_fields: dict[str, Any] = {
                "attempt": attempt,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "status_code": status_code,
                "error_code": code,
            }
            if provider is not None:
                status_log_fields["provider"] = provider
            log.warning("datahub_http_status_failed", **status_log_fields)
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


async def async_stream_bytes_with_retry(
    client: Any,
    method: str,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    json_body: Any = None,
    data: Any = None,
    content: Any = None,
    policy: RetryPolicy | None = None,
    budget: TimeoutBudget | None = None,
    per_attempt_cap: float | None = None,
    max_bytes: int | None = None,
    status_error_mapper: Callable[[int], str] = classify_http_status,
    provider: str | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> tuple[bytes, dict[str, str], str]:
    """Stream bounded response bytes over async httpx with retry, budget, and redirect denial."""
    eff_policy = policy or RetryPolicy()
    last_error: ProviderError | None = None
    started = time.perf_counter()

    for attempt in range(1, eff_policy.max_attempts + 1):
        req_kwargs: dict[str, Any] = {}
        if params is not None:
            req_kwargs["params"] = params
        if headers is not None:
            req_kwargs["headers"] = headers
        if json_body is not None:
            req_kwargs["json"] = json_body
        if data is not None:
            req_kwargs["data"] = data
        if content is not None:
            req_kwargs["content"] = content
        if budget is not None:
            req_kwargs["timeout"] = budget.per_attempt_timeout(cap=per_attempt_cap)
        elif per_attempt_cap is not None:
            req_kwargs["timeout"] = per_attempt_cap

        try:
            async with client.stream(method, url, **req_kwargs) as response:
                status_code = int(response.status_code)
                if 300 <= status_code < 400 or getattr(response, "is_redirect", False):
                    raise ProviderError("redirect_denied")
                if status_code >= 400:
                    code = status_error_mapper(status_code)
                    last_error = ProviderError(code)
                    if (
                        attempt < eff_policy.max_attempts
                        and status_code in eff_policy.retryable_statuses
                    ):
                        delay = eff_policy.delay_for_attempt(attempt)
                        if budget is not None:
                            rem = budget.remaining()
                            if rem <= 0.0:
                                raise ProviderError("deadline")
                            delay = min(delay, rem)
                        log.debug(
                            "datahub_http_status_retrying",
                            provider=provider,
                            attempt=attempt,
                            status_code=status_code,
                            delay_seconds=round(delay, 3),
                        )
                        if delay > 0.0:
                            await sleep(delay)
                        continue
                    status_log_fields: dict[str, Any] = {
                        "attempt": attempt,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        "status_code": status_code,
                        "error_code": code,
                    }
                    if provider is not None:
                        status_log_fields["provider"] = provider
                    log.warning("datahub_http_status_failed", **status_log_fields)
                    raise last_error

                resp_headers = {str(k).lower(): str(v) for k, v in response.headers.items()}
                if max_bytes is not None:
                    raw_len = resp_headers.get("content-length")
                    if raw_len is not None:
                        try:
                            if int(raw_len) > max_bytes:
                                raise ProviderError("response_size_limit")
                        except ValueError as exc:
                            raise ProviderError("invalid_content_length") from exc
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if max_bytes is not None and len(chunks) > max_bytes:
                        raise ProviderError("response_size_limit")
                encoding = response.encoding or "utf-8"
                return bytes(chunks), resp_headers, encoding
        except asyncio.CancelledError:
            raise
        except ProviderError as exc:
            last_error = exc
            if attempt >= eff_policy.max_attempts or not is_retryable_error(exc):
                raise
            delay = eff_policy.delay_for_attempt(attempt)
            if budget is not None:
                rem = budget.remaining()
                if rem <= 0.0:
                    raise ProviderError("deadline") from None
                delay = min(delay, rem)
            if delay > 0.0:
                await sleep(delay)
        except Exception as exc:  # noqa: BLE001 - sanitize boundary before retry/re-raise
            mapped = sanitize_http_error(exc)
            last_error = mapped
            if attempt >= eff_policy.max_attempts or not is_retryable_error(exc):
                err_fields: dict[str, Any] = {
                    "attempt": attempt,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "error_code": str(mapped),
                    "error_type": type(exc).__name__,
                }
                if provider is not None:
                    err_fields["provider"] = provider
                log.warning("datahub_http_request_failed", **err_fields)
                raise mapped from None
            delay = eff_policy.delay_for_attempt(attempt)
            if budget is not None:
                rem = budget.remaining()
                if rem <= 0.0:
                    raise ProviderError("deadline") from None
                delay = min(delay, rem)
            log.debug(
                "datahub_http_request_retrying",
                provider=provider,
                attempt=attempt,
                error_code=str(mapped),
                delay_seconds=round(delay, 3),
            )
            if delay > 0.0:
                await sleep(delay)

    raise last_error or ProviderError("provider_error")


def sync_httpx_bytes_with_retry(
    method: str,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    policy: RetryPolicy | None = None,
    budget: TimeoutBudget | None = None,
    timeout: float = 10.0,
    strip_proxy: bool = True,
    max_bytes: int | None = None,
    transport: Any = None,
    client: httpx.Client | None = None,
    status_error_mapper: Callable[[int], str] = classify_http_status,
    provider: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[bytes, dict[str, str], str]:
    """Stream bounded bytes over sync httpx.Client with proxy-strip, retry, and sanitized errors."""
    eff_policy = policy or RetryPolicy()
    last_error: ProviderError | None = None
    started = time.perf_counter()
    owned = client is None
    use_module_stream = owned and transport is None and httpx.stream is not _DEFAULT_HTTPX_STREAM
    eff_client = (
        None
        if use_module_stream
        else (
            client
            or httpx.Client(
                **build_httpx_client_kwargs(
                    timeout=timeout,
                    transport=transport,
                    strip_proxy=strip_proxy,
                )
            )
        )
    )
    if owned and eff_client is not None:
        eff_client.__enter__()

    try:
        for attempt in range(1, eff_policy.max_attempts + 1):
            req_kwargs: dict[str, Any] = {}
            if params is not None:
                req_kwargs["params"] = params
            if headers is not None:
                req_kwargs["headers"] = headers
            if budget is not None:
                req_kwargs["timeout"] = budget.per_attempt_timeout(cap=timeout)
            else:
                req_kwargs["timeout"] = float(timeout)

            try:
                if use_module_stream:
                    stream_cm = httpx.stream(
                        method,
                        url,
                        follow_redirects=False,
                        trust_env=not strip_proxy,
                        **req_kwargs,
                    )
                else:
                    assert eff_client is not None
                    stream_cm = eff_client.stream(method, url, **req_kwargs)
                with stream_cm as response:
                    status_code = int(response.status_code)
                    if 300 <= status_code < 400 or getattr(response, "is_redirect", False):
                        raise ProviderError("redirect_denied")
                    if status_code >= 400:
                        code = status_error_mapper(status_code)
                        last_error = ProviderError(code)
                        if (
                            attempt < eff_policy.max_attempts
                            and status_code in eff_policy.retryable_statuses
                        ):
                            delay = eff_policy.delay_for_attempt(attempt)
                            if budget is not None:
                                rem = budget.remaining()
                                if rem <= 0.0:
                                    raise ProviderError("deadline")
                                delay = min(delay, rem)
                            log.debug(
                                "datahub_sync_http_status_retrying",
                                provider=provider,
                                attempt=attempt,
                                status_code=status_code,
                                delay_seconds=round(delay, 3),
                            )
                            if delay > 0.0:
                                sleep(delay)
                            continue
                        status_fields: dict[str, Any] = {
                            "attempt": attempt,
                            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                            "status_code": status_code,
                            "error_code": code,
                        }
                        if provider is not None:
                            status_fields["provider"] = provider
                        log.warning("datahub_sync_http_status_failed", **status_fields)
                        raise last_error

                    raw_headers = getattr(response, "headers", None)
                    resp_headers = (
                        {str(k).lower(): str(v) for k, v in raw_headers.items()}
                        if raw_headers is not None
                        else {}
                    )
                    if max_bytes is not None:
                        raw_len = resp_headers.get("content-length")
                        if raw_len is not None:
                            try:
                                if int(raw_len) > max_bytes:
                                    raise ProviderError("response_size_limit")
                            except ValueError as exc:
                                raise ProviderError("invalid_content_length") from exc
                    chunks = bytearray()
                    for chunk in response.iter_bytes():
                        chunks.extend(chunk)
                        if max_bytes is not None and len(chunks) > max_bytes:
                            raise ProviderError("response_size_limit")
                    encoding = getattr(response, "encoding", None) or "utf-8"
                    return bytes(chunks), resp_headers, encoding
            except ProviderError as exc:
                last_error = exc
                if attempt >= eff_policy.max_attempts or not is_retryable_error(exc):
                    raise
                delay = eff_policy.delay_for_attempt(attempt)
                if budget is not None:
                    rem = budget.remaining()
                    if rem <= 0.0:
                        raise ProviderError("deadline") from None
                    delay = min(delay, rem)
                if delay > 0.0:
                    sleep(delay)
            except Exception as exc:  # noqa: BLE001 - sanitize boundary before retry/re-raise
                mapped = sanitize_http_error(exc)
                last_error = mapped
                if attempt >= eff_policy.max_attempts or not is_retryable_error(exc):
                    err_fields: dict[str, Any] = {
                        "attempt": attempt,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        "error_code": str(mapped),
                        "error_type": type(exc).__name__,
                    }
                    if provider is not None:
                        err_fields["provider"] = provider
                    log.warning("datahub_sync_http_failed", **err_fields)
                    raise mapped from None
                delay = eff_policy.delay_for_attempt(attempt)
                if budget is not None:
                    rem = budget.remaining()
                    if rem <= 0.0:
                        raise ProviderError("deadline") from None
                    delay = min(delay, rem)
                log.debug(
                    "datahub_sync_http_retrying",
                    provider=provider,
                    attempt=attempt,
                    error_code=str(mapped),
                    delay_seconds=round(delay, 3),
                )
                if delay > 0.0:
                    sleep(delay)
    finally:
        if owned and eff_client is not None:
            eff_client.__exit__(None, None, None)

    raise last_error or ProviderError("provider_error")


_DEFAULT_POOL_LIMITS = httpx.Limits(max_connections=32, max_keepalive_connections=16)


class SharedAsyncClientPool:
    """Event-loop-scoped shared `httpx.AsyncClient` pool safe across pytest event loops."""

    def __init__(self) -> None:
        self._by_loop: weakref.WeakKeyDictionary[
            asyncio.AbstractEventLoop, dict[str, httpx.AsyncClient]
        ] = weakref.WeakKeyDictionary()

    def get(
        self,
        pool_key: str,
        *,
        timeout: float = 10.0,
        connect_timeout: float | None = None,
        base_url: str | None = None,
        headers: Mapping[str, str] | None = None,
        strip_proxy: bool = True,
        verify: bool | None = None,
        limits: httpx.Limits | None = None,
    ) -> httpx.AsyncClient:
        """Return or create a live `httpx.AsyncClient` bound to the current running event loop."""
        loop = asyncio.get_running_loop()
        loop_clients = self._by_loop.get(loop)
        if loop_clients is None:
            loop_clients = {}
            self._by_loop[loop] = loop_clients
        client = loop_clients.get(pool_key)
        if client is not None and not client.is_closed:
            return client
        client = httpx.AsyncClient(
            **build_httpx_client_kwargs(
                timeout=timeout,
                connect_timeout=connect_timeout,
                base_url=base_url,
                headers=headers,
                strip_proxy=strip_proxy,
                verify=verify,
                limits=limits or _DEFAULT_POOL_LIMITS,
            )
        )
        loop_clients[pool_key] = client
        return client

    @asynccontextmanager
    async def acquire(
        self,
        pool_key: str,
        *,
        transport: Any = None,
        timeout: float = 10.0,
        connect_timeout: float | None = None,
        base_url: str | None = None,
        headers: Mapping[str, str] | None = None,
        strip_proxy: bool = True,
        verify: bool | None = None,
        limits: httpx.Limits | None = None,
    ) -> AsyncIterator[httpx.AsyncClient]:
        """Yield a short-lived client when `transport` is given, else a loop-bound pooled client."""
        if transport is not None:
            async with httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=timeout,
                    connect_timeout=connect_timeout,
                    transport=transport,
                    base_url=base_url,
                    headers=headers,
                    strip_proxy=strip_proxy,
                )
            ) as ephemeral:
                yield ephemeral
            return
        yield self.get(
            pool_key,
            timeout=timeout,
            connect_timeout=connect_timeout,
            base_url=base_url,
            headers=headers,
            strip_proxy=strip_proxy,
            verify=verify,
            limits=limits,
        )

    async def aclose_current_loop(self) -> int:
        """Close and evict all pooled clients attached to the current running event loop."""
        loop = asyncio.get_running_loop()
        loop_clients = self._by_loop.pop(loop, None)
        if not loop_clients:
            return 0
        closed = 0
        for client in list(loop_clients.values()):
            if not client.is_closed:
                await client.aclose()
                closed += 1
        return closed


_SHARED_POOL = SharedAsyncClientPool()


def get_shared_async_client(
    pool_key: str,
    *,
    timeout: float = 10.0,
    connect_timeout: float | None = None,
    base_url: str | None = None,
    headers: Mapping[str, str] | None = None,
    strip_proxy: bool = True,
    verify: bool | None = None,
    limits: httpx.Limits | None = None,
) -> httpx.AsyncClient:
    """Return a loop-bound shared `httpx.AsyncClient` for multi-symbol or probe reuse."""
    return _SHARED_POOL.get(
        pool_key,
        timeout=timeout,
        connect_timeout=connect_timeout,
        base_url=base_url,
        headers=headers,
        strip_proxy=strip_proxy,
        verify=verify,
        limits=limits,
    )


@asynccontextmanager
async def acquire_async_client(
    pool_key: str,
    *,
    transport: Any = None,
    timeout: float = 10.0,
    connect_timeout: float | None = None,
    base_url: str | None = None,
    headers: Mapping[str, str] | None = None,
    strip_proxy: bool = True,
    verify: bool | None = None,
    limits: httpx.Limits | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    """Acquire either a test-isolated ephemeral client or a loop-bound pooled client."""
    async with _SHARED_POOL.acquire(
        pool_key,
        transport=transport,
        timeout=timeout,
        connect_timeout=connect_timeout,
        base_url=base_url,
        headers=headers,
        strip_proxy=strip_proxy,
        verify=verify,
        limits=limits,
    ) as client:
        yield client


async def close_shared_async_clients() -> int:
    """Close all loop-bound shared async HTTP clients for the current running event loop."""
    return await _SHARED_POOL.aclose_current_loop()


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
