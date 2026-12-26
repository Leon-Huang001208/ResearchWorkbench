"""Explicit macOS LaunchAgent runner for an attached private multiuser gateway.

Installation and Tailscale cutover are separately authorized operator actions.
This runner never updates or stops the original resident service.
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import os
import platform
import sys
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from research_workbench_entrypoint.resident.controller import gateway_relocation_pending
from research_workbench_entrypoint.resident.evidence import SHA, UpdateBlocked
from research_workbench_entrypoint.resident.gateway_source import verify_local_checkout


def run(root: Path) -> int:
    from .__main__ import (
        PROJECT,
        _configured_capacity,
        _configured_mcp_enabled,
        _resolve_idle_timeout,
        _resolve_lru_evict,
        _server_context,
    )

    with _server_context(root):
        import uvicorn

        from ..knowledge_backend.configuration import checked_origin
        from ..mcp_facade.config import enabled, resident_execution
        from ..store import StoreError
        from .accounts import AccountStore
        from .gateway import create_gateway
        from .resident_binding import AttachedPool, LegacyBinding, read_json
        from .resident_boot import boot_identity, retire_previous_boot
        from .runtime import RuntimeConfig, RuntimeErrorSafe, RuntimePool

        if platform.system() != "Darwin":
            raise RuntimeErrorSafe("server_platform_unsupported")
        if gateway_relocation_pending(root):
            raise RuntimeErrorSafe("gateway_source_recovery_required")
        config = read_json(root / "resident.json")
        service_path = root.parent / "resident/service.json"
        service_cfg: dict = {}
        if service_path.exists() or service_path.is_symlink():
            service_cfg = read_json(service_path)
            if service_cfg.get("schema_version") != 1:
                raise RuntimeErrorSafe("server_configuration_invalid")
        if "weknora_origin" in service_cfg and isinstance(service_cfg["weknora_origin"], str):
            if service_cfg["weknora_origin"].strip():
                try:
                    os.environ["RESEARCH_WEKNORA_ORIGIN"] = checked_origin(
                        service_cfg["weknora_origin"]
                    )
                except StoreError:
                    raise RuntimeErrorSafe("server_knowledge_configuration_invalid") from None
        elif "weknora_origin" in config:
            try:
                os.environ["RESEARCH_WEKNORA_ORIGIN"] = checked_origin(config["weknora_origin"])
            except StoreError:
                raise RuntimeErrorSafe("server_knowledge_configuration_invalid") from None
        mcp_enabled = _configured_mcp_enabled(config)
        if "mcp_readonly_enabled" in service_cfg:
            mcp_enabled = _configured_mcp_enabled(service_cfg)
        service_ports = (
            service_cfg.get("ports") if isinstance(service_cfg.get("ports"), dict) else {}
        )
        port = service_ports.get("gateway", config.get("port"))
        effective_config = dict(config)
        for key in (
            "service_only",
            "alphadesk_qa",
            "max_additional_instances",
            "origin",
            "weknora_cookie_isolated",
            "idle_timeout_seconds",
            "evict_lru_on_capacity",
        ):
            if key in service_cfg:
                effective_config[key] = service_cfg[key]
        if (
            isinstance(service_cfg.get("weknora_oauth_origin"), str)
            and service_cfg["weknora_oauth_origin"]
        ):
            effective_config["weknora_oauth_origin"] = service_cfg["weknora_oauth_origin"]
        if port is not None:
            effective_config["port"] = port
        try:
            service_only, oauth_origin = resident_execution(
                effective_config, mcp_enabled=enabled(mcp_enabled)
            )
        except ValueError as exc:
            raise RuntimeErrorSafe(str(exc)) from exc
        revision = config.get("revision")
        if (
            config.get("version") != 1
            or not isinstance(revision, str)
            or not SHA.fullmatch(revision)
        ):
            raise RuntimeErrorSafe("server_revision_mismatch")
        resolved_project = PROJECT.resolve()
        configured_project = config.get("project")
        try:
            project_matches = isinstance(configured_project, str) and (
                configured_project == str(PROJECT)
                or Path(configured_project).resolve() == resolved_project
            )
        except OSError:
            project_matches = False
        if not project_matches or type(port) is not int or not 1 <= port <= 65535:
            raise RuntimeErrorSafe("server_configuration_invalid")
        checkout_target = resolved_project if PROJECT != resolved_project else PROJECT
        try:
            verify_local_checkout(checkout_target, None, revision)
        except UpdateBlocked as exc:
            raise RuntimeErrorSafe(str(exc)) from exc
        capacity = _configured_capacity(effective_config)
        raw_idle = effective_config.get("idle_timeout_seconds")
        idle_timeout_seconds = (
            _resolve_idle_timeout(raw_idle)
            if raw_idle is not None
            and type(raw_idle) is not bool
            and isinstance(raw_idle, (int, float))
            else _resolve_idle_timeout(None)
        )
        raw_lru = effective_config.get("evict_lru_on_capacity")
        evict_lru_on_capacity = raw_lru if type(raw_lru) is bool else _resolve_lru_evict(None)
        alphadesk_qa = effective_config.get("alphadesk_qa", False)
        if type(alphadesk_qa) is not bool or (alphadesk_qa and service_only):
            raise RuntimeErrorSafe("server_qa_configuration_invalid")
        accounts = AccountStore(root)
        if "binding" in config:
            binding = LegacyBinding.from_config(config["binding"])
        else:
            admins = [
                user.id for user in accounts.list_users() if user.role == "admin" and user.enabled
            ]
            if not admins:
                raise RuntimeErrorSafe("legacy_owner_account_invalid")
            binding = LegacyBinding.discover(root.parent, admins[0])
        legacy_cfg_path = binding.home / "resident/config.json"
        if legacy_cfg_path.exists() or legacy_cfg_path.is_symlink():
            original = read_json(legacy_cfg_path)
            if config["node"] != original["node"]:
                raise RuntimeErrorSafe("server_configuration_invalid")
        elif not service_cfg:
            raise RuntimeErrorSafe("resident_record_invalid")
        boot = boot_identity()
        recover = functools.partial(
            retire_previous_boot,
            current_boot=boot,
            accounts=accounts,
            archive=root / "run/recovery",
        )
        with ExitStack() as leases:
            primary_storage = None
            if service_only:
                primary = accounts.get_user(binding.primary_user_id)
                if primary.role != "admin" or not primary.enabled:
                    raise RuntimeErrorSafe("legacy_owner_account_invalid")
                primary_storage = leases.enter_context(binding.service_only_storage())
            raw_source = config.get("source")
            if raw_source is not None and not isinstance(raw_source, str):
                raise RuntimeErrorSafe("server_configuration_invalid")
            source_path = (
                Path(raw_source) if isinstance(raw_source, str) and raw_source.strip() else None
            )
            private = RuntimePool(
                RuntimeConfig(
                    root=root,
                    project=checkout_target,
                    source=source_path,
                    python=sys.executable,
                    node=config["node"],
                    max_instances=capacity,
                    service_only=service_only,
                    alphadesk_qa=alphadesk_qa,
                    primary_storage=primary_storage,
                    gateway_url=f"http://127.0.0.1:{port}",
                    gateway_host=urlsplit(effective_config["origin"]).netloc.lower(),
                    idle_timeout_seconds=idle_timeout_seconds,
                    evict_lru_on_capacity=evict_lru_on_capacity,
                    primary_user_id=getattr(binding, "primary_user_id", None),
                ),
                recover=recover,
                boot_id=boot,
            )
            try:
                pool = AttachedPool(accounts, private, binding, revision)
                pool.maintenance_path = root / "run/cutover.json"
                pool.deployment_path = root / "run/gateway-upgrade.json"
                pool.deploy_journal_path = root.parent / "resident/deploy-journal.json"
                app = create_gateway(
                    accounts,
                    pool,
                    origin=effective_config["origin"],
                    mcp_enabled=mcp_enabled,
                    **({"weknora_oauth_origin": oauth_origin} if oauth_origin is not None else {}),
                )
                uvicorn.run(
                    app,
                    host="127.0.0.1",
                    port=port,
                    access_log=False,
                    proxy_headers=False,
                    log_config=None,
                )
            finally:
                asyncio.run(private.close())
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the explicitly installed private gateway")
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    try:
        os.umask(0o077)
        return run(args.root.expanduser().absolute())
    except Exception as exc:  # noqa: BLE001
        # Final boundary never prints private configuration or exception values.
        from .__main__ import _SAFE_CODE

        code = getattr(exc, "code", "server_resident_failed")
        print(
            (
                code
                if isinstance(code, str) and _SAFE_CODE.fullmatch(code)
                else "server_resident_failed"
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
