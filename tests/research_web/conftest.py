"""Shared pytest fixtures for Research Web suites."""

from __future__ import annotations

import copy
import importlib.metadata
import logging
import os
from collections.abc import Callable
from pathlib import Path

import pytest

try:
    import structlog
except ImportError:  # pragma: no cover - structlog is installed in standard test env
    structlog = None  # type: ignore[assignment]

from app.research_web import service as service_module
from app.research_web.capabilities import catalog as catalog_module
from app.research_web.capabilities import pack_dependencies, pack_resources
from app.research_web.capabilities import seeds as seeds_module
from app.research_web.capabilities.catalog import CapabilityCatalog

_ORIG_SEED_PACKAGES = catalog_module.seed_packages
_ORIG_BUILTIN_INITIAL_STATUS = catalog_module.builtin_initial_status
_ORIG_PACK_PACKAGES = pack_resources.pack_packages
_ORIG_SEEDS_PACK_PACKAGES = seeds_module.pack_packages
_ORIG_SEEDS_SCENARIO_METHOD_PACKAGES = seeds_module.scenario_method_packages
_ORIG_LEGACY_DATA_SCOPE_DRAFTS = catalog_module.LEGACY_DATA_SCOPE_DRAFTS
_ORIG_SEEDS_LEGACY_DATA_SCOPE_DRAFTS = seeds_module.LEGACY_DATA_SCOPE_DRAFTS
_ORIG_LEGACY_DATA_SCOPE_DRAFTS_SNAPSHOT = dict(seeds_module.LEGACY_DATA_SCOPE_DRAFTS)
_ORIG_RUNTIME_IDENTITY = pack_dependencies.runtime_identity
_ORIG_PACK_RESOURCES_RUNTIME_IDENTITY = pack_resources.runtime_identity
_ORIG_PACKAGES_DISTRIBUTIONS = importlib.metadata.packages_distributions
_ORIG_DISTRIBUTIONS = importlib.metadata.distributions
_ORIG_METADATA_VERSION = importlib.metadata.version
_ORIG_AST_WALK = catalog_module.ast.walk
_ORIG_CATALOG_CLS = CapabilityCatalog
_ORIG_CATALOG_INIT = CapabilityCatalog.__init__
_ORIG_CATALOG_CREATE = CapabilityCatalog._create
_ORIG_CATALOG_PUBLISH = CapabilityCatalog.publish
_ORIG_CATALOG_VALIDATE = CapabilityCatalog.validate
_ORIG_CATALOG_MIGRATE_LEGACY_TOOL_IDS = CapabilityCatalog._migrate_legacy_tool_ids
_ORIG_CATALOG_MIGRATE_DATA_SCOPE_BUILTINS = CapabilityCatalog._migrate_data_scope_builtins
_ORIG_CATALOG_MIGRATE_STAGE2_BUILTINS = CapabilityCatalog._migrate_stage2_builtins
_ORIG_CATALOG_MIGRATE_STAGE3_BUILTINS = CapabilityCatalog._migrate_stage3_builtins
_ORIG_CATALOG_MIGRATE_KNOWN_BUILTINS = CapabilityCatalog._migrate_known_builtins
_ORIG_CATALOG_MIGRATE_PACK_RELOCATIONS = CapabilityCatalog._migrate_pack_runtime_relocations
_ORIG_CATALOG_AUDIT_RECEIPT_GATES = CapabilityCatalog._audit_enabled_receipt_gates
_ORIG_PACK_READ_EQ_READY = CapabilityCatalog._pack_read_equivalence_ready
_ORIG_TOOL_CATALOG = catalog_module.tool_catalog

_QUIET_CAPABILITY_INFO_EVENTS = frozenset(
    {
        "capability_draft_created",
        "capability_checked",
        "capability_native_projection_changed",
    }
)


class _QuietCapabilityStdoutFilter(logging.Filter):
    """Filter repetitive capability INFO chatter on plain stdout StreamHandlers only.

    Never attaches to pytest's `LogCaptureHandler` (`caplog`) so log assertions remain intact.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno != logging.INFO:
            return True
        if record.name != "app.research_web.capabilities.catalog":
            return True
        msg = record.msg
        event = msg.get("event") if isinstance(msg, dict) else str(msg).split(" ", 1)[0]
        return event not in _QUIET_CAPABILITY_INFO_EVENTS


_QUIET_CAPABILITY_STDOUT_FILTER = _QuietCapabilityStdoutFilter()


def _install_stdout_capability_log_filter() -> None:
    root_logger = logging.getLogger()
    for handler in root_logger.handlers:
        if (
            type(handler) is logging.StreamHandler
            and _QUIET_CAPABILITY_STDOUT_FILTER not in handler.filters
        ):
            handler.addFilter(_QUIET_CAPABILITY_STDOUT_FILTER)


def _quiet_capability_info_processor(logger, method_name: str, event_dict: dict):
    """Quiet repetitive builtin capability seed/check INFO logs on stdout during pytest.

    Stdlib logging (`caplog`) and `structlog.testing.capture_logs()` (which temporarily
    replaces structlog processors) continue to capture every event unchanged.
    """
    if (
        method_name == "info"
        and event_dict.get("event") in _QUIET_CAPABILITY_INFO_EVENTS
        and not isinstance(logger, logging.Logger)
    ):
        raise structlog.DropEvent
    return event_dict


@pytest.fixture(scope="session", autouse=True)
def _rwb_quiet_capability_info_logs() -> None:
    _install_stdout_capability_log_filter()
    if structlog is None:
        return
    cfg = structlog.get_config()
    processors = list(cfg.get("processors") or ())
    if _quiet_capability_info_processor not in processors:
        structlog.configure(processors=[_quiet_capability_info_processor, *processors])


def _catalog_environment_unpatched() -> bool:
    return (
        os.environ.get("RWB_DISABLE_TEST_CATALOG_CLONE") != "1"
        and catalog_module.seed_packages is _ORIG_SEED_PACKAGES
        and catalog_module.builtin_initial_status is _ORIG_BUILTIN_INITIAL_STATUS
        and pack_resources.pack_packages is _ORIG_PACK_PACKAGES
        and seeds_module.pack_packages is _ORIG_SEEDS_PACK_PACKAGES
        and seeds_module.scenario_method_packages is _ORIG_SEEDS_SCENARIO_METHOD_PACKAGES
        and catalog_module.LEGACY_DATA_SCOPE_DRAFTS is _ORIG_LEGACY_DATA_SCOPE_DRAFTS
        and seeds_module.LEGACY_DATA_SCOPE_DRAFTS is _ORIG_SEEDS_LEGACY_DATA_SCOPE_DRAFTS
        and catalog_module.LEGACY_DATA_SCOPE_DRAFTS == _ORIG_LEGACY_DATA_SCOPE_DRAFTS_SNAPSHOT
        and seeds_module.LEGACY_DATA_SCOPE_DRAFTS == _ORIG_LEGACY_DATA_SCOPE_DRAFTS_SNAPSHOT
        and pack_dependencies.runtime_identity is _ORIG_RUNTIME_IDENTITY
        and pack_resources.runtime_identity is _ORIG_PACK_RESOURCES_RUNTIME_IDENTITY
        and importlib.metadata.packages_distributions is _ORIG_PACKAGES_DISTRIBUTIONS
        and importlib.metadata.distributions is _ORIG_DISTRIBUTIONS
        and importlib.metadata.version is _ORIG_METADATA_VERSION
        and catalog_module.importlib.metadata.version is _ORIG_METADATA_VERSION
        and catalog_module.ast.walk is _ORIG_AST_WALK
        and catalog_module.CapabilityCatalog is _ORIG_CATALOG_CLS
        and _ORIG_CATALOG_CLS.__init__ is _ORIG_CATALOG_INIT
        and _ORIG_CATALOG_CLS._create is _ORIG_CATALOG_CREATE
        and _ORIG_CATALOG_CLS.publish is _ORIG_CATALOG_PUBLISH
        and _ORIG_CATALOG_CLS.validate is _ORIG_CATALOG_VALIDATE
        and _ORIG_CATALOG_CLS._migrate_legacy_tool_ids is _ORIG_CATALOG_MIGRATE_LEGACY_TOOL_IDS
        and _ORIG_CATALOG_CLS._migrate_data_scope_builtins
        is _ORIG_CATALOG_MIGRATE_DATA_SCOPE_BUILTINS
        and _ORIG_CATALOG_CLS._migrate_stage2_builtins is _ORIG_CATALOG_MIGRATE_STAGE2_BUILTINS
        and _ORIG_CATALOG_CLS._migrate_stage3_builtins is _ORIG_CATALOG_MIGRATE_STAGE3_BUILTINS
        and _ORIG_CATALOG_CLS._migrate_known_builtins is _ORIG_CATALOG_MIGRATE_KNOWN_BUILTINS
        and _ORIG_CATALOG_CLS._migrate_pack_runtime_relocations
        is _ORIG_CATALOG_MIGRATE_PACK_RELOCATIONS
        and _ORIG_CATALOG_CLS._audit_enabled_receipt_gates is _ORIG_CATALOG_AUDIT_RECEIPT_GATES
        and _ORIG_CATALOG_CLS._pack_read_equivalence_ready is _ORIG_PACK_READ_EQ_READY
        and catalog_module.tool_catalog is _ORIG_TOOL_CATALOG
    )


@pytest.fixture(scope="session")
def _rwb_capability_seed_template(
    tmp_path_factory: pytest.TempPathFactory,
) -> Callable[[], tuple[Path, dict]]:
    cached: list[tuple[Path, dict]] = []

    def get_template() -> tuple[Path, dict]:
        if not cached:
            seed_root = tmp_path_factory.mktemp("rwb-capability-seed-template")
            if catalog_module.tool_catalog is _ORIG_TOOL_CATALOG:
                shared_tools = _ORIG_TOOL_CATALOG(seed_root)

                def _cached_seed_tool_catalog(data_root=None, *, tool_telemetry=None):
                    if data_root == seed_root and tool_telemetry is None:
                        return shared_tools
                    return _ORIG_TOOL_CATALOG(data_root, tool_telemetry=tool_telemetry)

                catalog_module.tool_catalog = _cached_seed_tool_catalog
                try:
                    catalog = _ORIG_CATALOG_CLS(seed_root)
                finally:
                    catalog_module.tool_catalog = _ORIG_TOOL_CATALOG
            else:
                catalog = _ORIG_CATALOG_CLS(seed_root)
            cached.append((seed_root, copy.deepcopy(catalog.data)))
        return cached[0]

    return get_template


@pytest.fixture(autouse=True)
def _rwb_fast_research_service_capabilities(
    monkeypatch: pytest.MonkeyPatch,
    _rwb_capability_seed_template: Callable[[], tuple[Path, dict]],
) -> None:
    _install_stdout_capability_log_filter()

    def create_capability_catalog(root: Path) -> CapabilityCatalog:
        target = root / "capabilities"
        if not target.exists() and not target.is_symlink() and _catalog_environment_unpatched():
            seed_root, template_data = _rwb_capability_seed_template()
            return _ORIG_CATALOG_CLS._from_template_clone(root, seed_root, template_data)
        return _ORIG_CATALOG_CLS(root)

    monkeypatch.setattr(service_module, "CapabilityCatalog", create_capability_catalog)


@pytest.fixture
def pit_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Require in-process PIT tests to use TestClient, ASGI or MockTransport only."""
    import socket

    import httpx

    def deny_network(*args, **kwargs):
        pytest.fail("Unexpected network operation in an offline PIT fixture")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny_network)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_network)
    monkeypatch.setattr(socket, "getaddrinfo", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(socket.socket, "connect_ex", deny_network)
