"""Adapter registry and factory for FinGPT external harnesses."""

from __future__ import annotations

from typing import Any

from .acp import AcpAdapter, AcpHandshakeError, AcpProcessPool
from .antigravity import AntigravityAdapter
from .base import AdapterContext, HarnessAdapter, resolve_binary, terminate_process_group
from .claude_code import ClaudeCodeAdapter
from .codex import CodexAdapter
from .external_dsh import ExternalDSHAdapter
from .generic_cli import GenericCLIAdapter

ADAPTER_CLASSES: dict[str, type[HarnessAdapter]] = {
    "acp": AcpAdapter,
    "codex": CodexAdapter,
    "claude_code": ClaudeCodeAdapter,
    "claude": ClaudeCodeAdapter,
    "antigravity": AntigravityAdapter,
    "agy": AntigravityAdapter,
    "external_dsh": ExternalDSHAdapter,
    "generic_cli": GenericCLIAdapter,
}


def get_adapter(adapter_type_or_spec: str | dict[str, Any]) -> HarnessAdapter:
    if isinstance(adapter_type_or_spec, dict):
        raw = (
            adapter_type_or_spec.get("adapter_type")
            or adapter_type_or_spec.get("adapter")
            or adapter_type_or_spec.get("kind")
            or ""
        )
        hid = str(adapter_type_or_spec.get("id") or adapter_type_or_spec.get("harness_id") or "")
    else:
        raw = str(adapter_type_or_spec or "")
        hid = raw
    key = str(raw).strip().lower()
    if key in ADAPTER_CLASSES:
        return ADAPTER_CLASSES[key]()
    if "codex" in hid:
        return CodexAdapter()
    if "claude" in hid:
        return ClaudeCodeAdapter()
    if "agy" in hid or "antigravity" in hid:
        return AntigravityAdapter()
    if "external-dsh" in hid or "external_dsh" in hid:
        return ExternalDSHAdapter()
    return GenericCLIAdapter()


__all__ = [
    "ADAPTER_CLASSES",
    "AcpAdapter",
    "AcpHandshakeError",
    "AcpProcessPool",
    "AdapterContext",
    "AntigravityAdapter",
    "ClaudeCodeAdapter",
    "CodexAdapter",
    "ExternalDSHAdapter",
    "GenericCLIAdapter",
    "HarnessAdapter",
    "get_adapter",
    "resolve_binary",
    "terminate_process_group",
]
