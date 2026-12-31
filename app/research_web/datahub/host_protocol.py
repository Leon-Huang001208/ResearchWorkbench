"""Structural Protocol defining the DataHub host contract expected by extracted DataHub mixins.

Allows `probe_mixin`, `local_readthrough_mixin`, `market_session_mixin`, and
`weekly_report_mixin` to type-check cleanly against `DataHub` without introducing
runtime circular imports or altering monkeypatch hooks via `_hub_pkg()`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from threading import RLock
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from . import providers
    from .contracts import BusinessQuery


@runtime_checkable
class DataHubHostProtocol(Protocol):
    """Structural contract for attributes and methods supplied by `DataHub` to its mixins."""

    # Core stores & configuration
    store: Any
    snapshots: Any
    connections: Any
    transport: Any
    admission: Any
    warehouse: Any
    local_reader: Any
    storage_runner: Any
    closed: bool

    # Runtime task & deadline registries
    tasks: dict[tuple[str, str], asyncio.Task[Any]]
    query_deadlines: dict[tuple[str, str], float]
    cache_hits: dict[tuple[str, str], bool]
    tool_telemetry: dict[str, dict[str, Any]]
    _local_store_bound_digests: dict[tuple[str, str, str], str]

    # Probe & execution-health state
    _probe_lock: RLock
    _execution_lock: RLock
    _execution_health: dict[tuple[str, str, str, str | None], dict[str, Any]]
    probe_runner: Callable[..., Awaitable[dict[str, Any]]]
    probe_tasks: dict[str, asyncio.Task[Any]]
    directory_tasks: set[asyncio.Task[Any]]
    probes: dict[str, dict[str, Any]]
    probe_keys: dict[tuple[str, str, str], str]
    _probe_waiters: dict[str, int]
    _probe_completion_order: dict[str, int]
    _probe_completion_counter: int
    _probe_listeners: list[Callable[[str, dict[str, Any]], Any]]
    probe_ttl_seconds: float
    max_retained_probes: int
    _monotonic: Callable[[], float]

    # Host methods invoked by mixins
    def catalog(self) -> dict[str, Any]: ...

    def admission_catalog(self) -> dict[str, Any]: ...

    def list(self, sid: str) -> list[dict[str, Any]]: ...

    def detail(self, sid: str, did: str) -> dict[str, Any]: ...

    def rows(self, sid: str, did: str, offset: int = 0, limit: int = 100) -> dict[str, Any]: ...

    def short(
        self, sid: str, manifest: dict[str, Any], *, cache_hit: bool = False
    ) -> dict[str, Any]: ...

    def source_configuration_digest(self, source_id: str) -> str: ...

    def _latest_probes(self) -> dict[str, dict[str, Any]]: ...

    def _authorize_query(
        self,
        sid: str,
        query: BusinessQuery,
        *,
        provider: str | None = None,
        cached: bool = False,
        authorization_fingerprint: str | None = None,
        cached_metadata: dict[str, Any] | None = None,
        excluded_sources: frozenset[str] = ...,
        storage_read: bool = False,
        defer_workload_limit: bool = False,
        system_scope: bool = False,
    ) -> Any: ...

    @staticmethod
    def _local_authorization_query(
        query: BusinessQuery, source: str, meta: dict[str, Any]
    ) -> BusinessQuery: ...

    async def _execute_business(
        self,
        sid: str,
        call_id: str,
        query: BusinessQuery,
        initial: Any,
        *,
        system_scope: bool = False,
        parent_deadline: float | None = None,
        gap_dates: frozenset[str] | None = None,
    ) -> tuple[providers.Result, Any]: ...
