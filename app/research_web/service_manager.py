"""Persistent, project-owned process manager for the Research Workbench Web stack."""

from __future__ import annotations

import importlib
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import RUNTIME_CONTRACT
from .process_spec import ProcessSpec
from .service_manager_parts import (
    DiagnosticsMixin,
    LifecycleMixin,
    ProcessControlMixin,
    ServiceManagerError,
    StateProbingMixin,
    _GracefulStopIdentity,
    _is_unsafe_private_directory,
    _LazyLogger,
    _ProcessFact,
    _StateFact,
    _WebReadiness,
    format_doctor_status,
    format_status,
    format_tabbit_status,
    openbb_diagnostic,
)

log = _LazyLogger(__name__)

# Contract constants mirrored from research_workbench_entrypoint.web_contract
# to keep cold-start imports of this facade free of web_contract/http.client.
CONTROL_JSON_MAX_BYTES = 64 * 1024
MAX_HTTP_BODY_BYTES = 2 * 1024 * 1024
PROCESS_START_TOLERANCE_SECONDS = 5.0

WEB_PORT = 8088
WEB_URL = f"http://127.0.0.1:{WEB_PORT}/#/fingpt"
CJPY_VERSION = RUNTIME_CONTRACT.cjpy_version
CJPY_SHA256 = RUNTIME_CONTRACT.cjpy_sha256
ENVIRONMENT_MARKER = ".rwb-web-environment.json"
STATE_LIMIT_BYTES = CONTROL_JSON_MAX_BYTES
WEB_TEXT_MAX_BYTES = min(MAX_HTTP_BODY_BYTES, 256 * 1024)
WEB_ROOT_MARKER = "Research Workbench · Research"
WEB_STATIC_MARKER = "const defaultCatalogNames ="
MAX_STATE_STRING_LENGTH = 4096
STATE_KEYS = {
    "version",
    "role",
    "pid",
    "port",
    "started_at",
    "project_root",
    "data_root",
    "command",
    "fingerprint",
    "signature",
}

# Preserve the import name used by Native lifecycle consumers.
ManagedProcess = ProcessSpec

_LAZY_LOCK = threading.Lock()
_LAZY_EXPORTS: dict[str, tuple[str, str | None]] = {
    # Standard-library modules deferred off the CLI cold-start path.
    "ExitStack": ("contextlib", "ExitStack"),
    "contextmanager": ("contextlib", "contextmanager"),
    "dataclass": ("dataclasses", "dataclass"),
    "hashlib": ("hashlib", None),
    "http": ("http.client", "__package__"),
    "json": ("json", None),
    "math": ("math", None),
    "re": ("re", None),
    "shutil": ("shutil", None),
    "signal": ("signal", None),
    "socket": ("socket", None),
    "stat": ("stat", None),
    "subprocess": ("subprocess", None),
    "tempfile": ("tempfile", None),
    "urlsplit": ("urllib.parse", "urlsplit"),
    "webbrowser": ("webbrowser", None),
    # Heavy/optional project modules deferred until first use or monkeypatch lookup.
    "get_logger": ("core.observability", "get_logger"),
    "platform_capabilities": (
        "research_workbench_entrypoint.platform_capabilities",
        "platform_capabilities",
    ),
    "EndpointError": ("research_workbench_entrypoint.runtime_endpoints", "EndpointError"),
    "EndpointStore": ("research_workbench_entrypoint.runtime_endpoints", "EndpointStore"),
    "select_port": ("research_workbench_entrypoint.runtime_endpoints", "select_port"),
    "ListenerFact": ("research_workbench_entrypoint.web_contract", "ListenerFact"),
    "listener_argv_is_foreign": (
        "research_workbench_entrypoint.web_contract",
        "listener_argv_is_foreign",
    ),
    "listener_pids": ("research_workbench_entrypoint.web_contract", "listener_pids"),
    "node_version_issue": ("research_workbench_entrypoint.web_contract", "node_version_issue"),
    "probe_process": ("research_workbench_entrypoint.web_contract", "probe_process"),
    "proxy_warnings": ("research_workbench_entrypoint.web_contract", "proxy_warnings"),
    "read_private_json": ("research_workbench_entrypoint.web_contract", "read_private_json"),
    "signature_matches_argv": (
        "research_workbench_entrypoint.web_contract",
        "signature_matches_argv",
    ),
    "ControlOriginError": (".control_origin", "ControlOriginError"),
    "ControlOriginTransaction": (".control_origin", "ControlOriginTransaction"),
    "LifecycleLock": (".lifecycle_lock", "LifecycleLock"),
    "LifecycleLockError": (".lifecycle_lock", "LifecycleLockError"),
    "_fsync_directory": (".lifecycle_lock", "_fsync_directory"),
    "build_process_specs": (".process_spec", "build_process_specs"),
    "research_bot_diagnostic": (".research_bot_diagnostics", "diagnostic"),
    "RuntimeStateError": (".runtime_state", "RuntimeStateError"),
    "runtime_state_directory": (".runtime_state", "runtime_state_directory"),
    "ServiceProbe": (".service_diagnostics", "ServiceProbe"),
}


def __getattr__(name: str) -> Any:
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = spec
    full_name = f"{__package__}{module_name}" if module_name.startswith(".") else module_name
    module = sys.modules.get(full_name)
    if module is None:
        with _LAZY_LOCK:
            module = sys.modules.get(full_name)
            if module is None:
                module = importlib.import_module(full_name)
    # Intentionally do NOT write the resolved target into globals():
    # if a test patches an upstream module (e.g. web_contract.probe_process) before
    # patching service_manager.probe_process in the same loop, caching into globals()
    # would snapshot the patched function as pytest monkeypatch's restore value.
    if attr_name == "__package__":
        # e.g. `import http.client` binds `http` to the top-level package with `.client` loaded.
        top_name = full_name.split(".", 1)[0]
        return sys.modules[top_name]
    if attr_name is None:
        return module
    return getattr(module, attr_name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_EXPORTS))


class WebServiceManager(
    LifecycleMixin,
    ProcessControlMixin,
    StateProbingMixin,
    DiagnosticsMixin,
):
    """Start and stop only processes whose private state and command both match."""

    def __init__(
        self,
        *,
        project_root: Path | None = None,
        data_root: Path | None = None,
        runtime_source: Path | None = None,
        runtime_state_root: Path | None = None,
        python: str | None = None,
        node: str | None = None,
        web_port: int | None = None,
        runtime_port: int | None = None,
    ) -> None:
        sm = sys.modules[__name__]
        self.project_root = (project_root or sm.Path(__file__).parents[2]).resolve()
        configured_data = sm.os.environ.get("RESEARCH_DATA_HOME")
        configured_data_root = (
            data_root
            or (sm.Path(configured_data).expanduser() if configured_data else None)
            or sm.Path.home() / ".research-workbench" / "research-web"
        )
        self.data_root = sm.Path(sm.os.path.abspath(configured_data_root))
        self.runtime_state_root = sm.Path(
            sm.os.path.abspath(runtime_state_root or self.data_root / "runtime")
        )
        del runtime_source, runtime_port
        self.python = python or sys.executable
        self.node = self._resolve_node_executable(node)
        self.requested_web_port = web_port
        self.endpoint_store = sm.EndpointStore(self.data_root.parent)
        self._endpoint_error = None
        try:
            self.endpoint_snapshot = self.endpoint_store.read("native")
        except sm.EndpointError as exc:
            self._endpoint_error = exc.code
            self.endpoint_snapshot = None
        self.web_port = (
            self.endpoint_snapshot.web_port
            if self.endpoint_snapshot
            else WEB_PORT if web_port is None else web_port
        )
        self.web_url = f"http://127.0.0.1:{self.web_port}/#/fingpt"
        self.run_root = self.data_root.parent / "run"
        self.log_root = self.data_root.parent / "logs"
        self._spawn_log_windows: dict[tuple[str, int], tuple[int, int, int]] = {}
        self._lifecycle_lease = None
        self._foreign_scope = None
        self._foreign_scope_lease = None
        self._foreign_ledger = None
        self._foreign_attempted = False
        self._foreign_started: dict[tuple[str, int], dict[str, Any]] = {}
        self._fresh_root_identity = None
        self._fresh_recovery = None
        self._recovering_attempt = None
        self._active_spawn_attempt = None
        self._installation_root_identity = None
        if self.endpoint_snapshot is None and self._endpoint_error is None and web_port is None:
            from research_workbench_entrypoint.web_bootstrap import native_endpoint_web_port

            try:
                self.web_port = native_endpoint_web_port(self.project_root, self.data_root)
                self.web_url = f"http://127.0.0.1:{self.web_port}/#/fingpt"
            except sm.EndpointError as exc:
                self._endpoint_error = exc.code


__all__ = [
    "CJPY_SHA256",
    "CJPY_VERSION",
    "CONTROL_JSON_MAX_BYTES",
    "ENVIRONMENT_MARKER",
    "MAX_HTTP_BODY_BYTES",
    "MAX_STATE_STRING_LENGTH",
    "PROCESS_START_TOLERANCE_SECONDS",
    "RUNTIME_CONTRACT",
    "STATE_KEYS",
    "STATE_LIMIT_BYTES",
    "WEB_PORT",
    "WEB_ROOT_MARKER",
    "WEB_STATIC_MARKER",
    "WEB_TEXT_MAX_BYTES",
    "WEB_URL",
    "ManagedProcess",
    "Path",
    "ProcessSpec",
    "ServiceManagerError",
    "WebServiceManager",
    "_GracefulStopIdentity",
    "_ProcessFact",
    "_StateFact",
    "_WebReadiness",
    "_is_unsafe_private_directory",
    "format_doctor_status",
    "format_status",
    "format_tabbit_status",
    "log",
    "openbb_diagnostic",
    "os",
    "sys",
    "time",
]
