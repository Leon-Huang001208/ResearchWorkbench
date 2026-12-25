"""Transport-agnostic runtime clients for Research Web (pure external harness)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.observability import get_logger

from . import runtime_protocol as _runtime_protocol

if TYPE_CHECKING:
    from .maintenance import MaintenanceGate

# Keep the client module's public runtime types available to existing callers.
ResearchRuntimeClient = _runtime_protocol.ResearchRuntimeClient
RuntimeCapabilities = _runtime_protocol.RuntimeCapabilities

log = get_logger(__name__)


class RuntimeFailure(Exception):
    """Safe product-facing error; never includes raw credentials or HTTP body."""

    def __init__(self, message: str, code: str = "runtime_unavailable"):
        super().__init__(message)
        self.code = code


class ExternalExecutionClient:
    """Service-only host boundary with no local research execution."""

    supports_embedded_execution: bool = False

    if TYPE_CHECKING:
        maintenance: MaintenanceGate | None

    @staticmethod
    async def _reject(*_args, **_kwargs):
        log.warning("embedded_research_disabled")
        raise RuntimeFailure("请使用外部研究宿主", "embedded_research_disabled")

    rpc = history = respond = plugin_json = _reject

    async def close(self):
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        await self.close()


class ExternalHarnessRuntimeClient:
    """Local primary host client backed exclusively by external harnesses (no built-in 3081 DSH)."""

    supports_embedded_execution: bool = True
    is_external_harness_runtime: bool = True
    runtime_instance_id: str = "external_harness"

    if TYPE_CHECKING:
        maintenance: MaintenanceGate | None

    @staticmethod
    async def _reject_legacy_rpc(method: str, *_args, **_kwargs):
        log.warning("builtin_dsh_rpc_removed", method=method)
        raise RuntimeFailure("内置 DSH 运行时已下线，请使用外置 Harness", "builtin_dsh_removed")

    async def rpc(self, method: str, payload: dict) -> dict:
        if method == "host.describe":
            return {
                "cwd": "",
                "version": "external-harness",
                "provider": "external_harness",
            }
        if method == "session.list":
            return {"items": []}
        if method == "subagent.list":
            return {"entries": []}
        if method == "credentials.describe":
            return {"credentials": {}}
        if method == "llm.models":
            return {"groups": [], "failures": []}
        return await self._reject_legacy_rpc(method, payload)

    async def history(self, _sid: str) -> list[dict]:
        return []

    async def respond(self, _rpc_id: str, _value: dict) -> dict:
        raise RuntimeFailure("内置 DSH 交互通道已下线，请使用外置 Harness", "builtin_dsh_removed")

    async def plugin_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        payload: dict | None = None,
    ) -> dict:
        log.warning("builtin_dsh_plugin_removed", method=method, path=path)
        raise RuntimeFailure("内置 DSH 插件通道已下线", "builtin_dsh_removed")

    async def close(self):
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        await self.close()
