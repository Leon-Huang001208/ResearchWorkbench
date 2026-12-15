"""Unit tests for Phase 7 Batch 4D DSH runtime protocol decoupling & legacy isolation."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from app.research_web.client import DSHClient, ExternalExecutionClient
from app.research_web.runtime_protocol import ResearchRuntimeClient, RuntimeCapabilities
from app.research_web.service import ResearchService
from app.research_web.store import Store

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeMinimalRuntimeClient:
    """Minimal non-DSH runtime client implementing `ResearchRuntimeClient`."""

    def __init__(self, *, embedded: bool = True) -> None:
        self.supports_embedded_execution = embedded
        self.closed = False

    async def rpc(self, method: str, payload: dict[str, Any]) -> Any:
        return {"method": method, "payload": payload}

    async def history(self, sid: str) -> list[dict[str, Any]]:
        return []

    async def respond(self, rpc_id: str, value: dict[str, Any]) -> Any:
        return {"id": rpc_id, "value": value}

    async def plugin_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        return {"method": method, "path": path, "params": params, "payload": payload}

    async def close(self) -> None:
        self.closed = True


def test_builtin_clients_and_fake_conform_to_runtime_protocol() -> None:
    ext = ExternalExecutionClient()
    assert isinstance(ext, ResearchRuntimeClient)
    assert ext.supports_embedded_execution is False
    assert DSHClient.supports_embedded_execution is True

    dsh = DSHClient("http://127.0.0.1:3081", auth_cookie="test-cookie")
    assert isinstance(dsh, ResearchRuntimeClient)

    fake_embedded = _FakeMinimalRuntimeClient(embedded=True)
    fake_service_only = _FakeMinimalRuntimeClient(embedded=False)
    assert isinstance(fake_embedded, ResearchRuntimeClient)
    assert isinstance(fake_service_only, ResearchRuntimeClient)

    caps = RuntimeCapabilities(runtime_name="host-native", supports_embedded_execution=True)
    assert caps.supports_subagents is False


def test_research_service_honors_protocol_capability_without_dsh_subclass(tmp_path: Path) -> None:
    store_a = Store(tmp_path / "a")
    svc_embedded = ResearchService(_FakeMinimalRuntimeClient(embedded=True), store_a)
    assert svc_embedded.service_only is False

    store_b = Store(tmp_path / "b")
    svc_readonly = ResearchService(_FakeMinimalRuntimeClient(embedded=False), store_b)
    assert svc_readonly.service_only is True

    class _LegacyDoubleWithoutCapabilityAttr:
        pass

    store_c = Store(tmp_path / "c")
    svc_legacy = ResearchService(_LegacyDoubleWithoutCapabilityAttr(), store_c)  # type: ignore[arg-type]
    assert svc_legacy.service_only is False


def test_research_web_has_zero_imports_from_legacy_runtimes_dsh() -> None:
    web_root = REPO_ROOT / "app/research_web"
    hits: list[str] = []
    for py_file in sorted(web_root.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "runtimes.dsh" or alias.name.startswith("runtimes.dsh."):
                        hits.append(f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}")
            elif (
                isinstance(node, ast.ImportFrom)
                and node.level == 0
                and node.module
                and (node.module == "runtimes.dsh" or node.module.startswith("runtimes.dsh."))
            ):
                hits.append(f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}")
    assert hits == []
