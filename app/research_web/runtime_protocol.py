"""Abstract runtime client protocol decoupling ResearchService from DSH wire details (Phase 7 4D).

Both `DSHClient` (embedded DSH runtime) and `ExternalExecutionClient` (service-only boundary)
conform to `ResearchRuntimeClient`, allowing future Host-native or alternative runtimes to
plug into `ResearchService` without subclassing `DSHClient`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class RuntimeCapabilities:
    """Typed capability summary for an attached research execution runtime."""

    runtime_name: str
    supports_embedded_execution: bool
    supports_subagents: bool = False
    supports_compaction: bool = False
    supports_tabbit: bool = False


@runtime_checkable
class ResearchRuntimeClient(Protocol):
    """Minimal transport-agnostic contract required by `ResearchService`."""

    supports_embedded_execution: bool

    async def rpc(self, method: str, payload: dict[str, Any]) -> Any:
        """Invoke an allowlisted runtime RPC method."""

    async def history(self, sid: str) -> list[dict[str, Any]]:
        """Return ordered session event history for `sid`."""

    async def respond(self, rpc_id: str, value: dict[str, Any]) -> Any:
        """Deliver an approval or user-answer response to an active runtime turn."""

    async def plugin_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        """Invoke an allowlisted runtime plugin JSON endpoint."""

    async def close(self) -> None:
        """Release underlying transport resources."""
