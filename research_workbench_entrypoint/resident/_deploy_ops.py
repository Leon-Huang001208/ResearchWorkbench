"""Rollback and journal recovery workflows for immutable release-slot resident deployment."""

from __future__ import annotations

import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _facade():
    module = sys.modules.get(f"{__package__}.deploy")
    if module is not None:
        return module
    from . import deploy

    return deploy


def rollback(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
    no_launchd: bool = False,
    wait: bool = False,
    wait_timeout: float | None = None,
) -> tuple[dict[str, Any], int]:
    _m = _facade()
    home = home.expanduser().absolute()
    _m._validate_home_tree(home)
    resident_root = home / "resident"
    _m.private_root(resident_root)
    for jname in (_m.DEPLOY_JOURNAL_FILE, "transaction.json"):
        jpath = resident_root / jname
        if jpath.exists() or jpath.is_symlink():
            raise _m.UpdateBlocked("resident_recovery_required")

    prev_link = home / "previous"
    current_link = home / "current"
    if not prev_link.is_symlink():
        raise _m.UpdateBlocked("resident_no_previous_release")
    try:
        prev_slot = prev_link.resolve(strict=True)
    except OSError as exc:
        raise _m.UpdateBlocked("resident_no_previous_release") from exc
    prev_sha = _m._slot_revision(prev_slot)
    if not prev_sha:
        raise _m.UpdateBlocked("resident_previous_revision_missing")

    service_cfg = _m.load_or_init_service_config(
        home,
        web_port=web_port,
        runtime_port=runtime_port,
        gateway_port=gateway_port,
        persist=False,
    )
    w_port, r_port, g_port = _m._resolve_ports(
        service_cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    origin = str(service_cfg.get("origin") or f"http://127.0.0.1:{g_port}")

    with _m.file_lock(resident_root, "supervisor.lock", exclusive=True):
        old_current: Path | None = None
        old_sha: str | None = None
        if current_link.is_symlink():
            try:
                old_current = current_link.resolve(strict=True)
                old_sha = _m._slot_revision(old_current)
            except OSError:
                old_current = None

        try:
            admitted = _m._acquire_cutover_idle(
                home, resident_root, w_port, r_port, wait=wait, wait_timeout=wait_timeout
            )
        except _m.UpdateBlocked as exc:
            if str(exc) == "resident_wait_timeout":
                return (
                    {
                        "ok": False,
                        "status": "deferred",
                        "reason": "resident_wait_timeout",
                        "revision": old_sha,
                    },
                    1,
                )
            raise
        if not admitted:
            return (
                {
                    "ok": False,
                    "status": "deferred",
                    "reason": "resident_busy",
                    "revision": old_sha,
                },
                0,
            )

        manifest_snap = (
            _m._read_private_json(home / "install" / "manifest.json")
            if (home / "install" / "manifest.json").is_file()
            else None
        )
        resident_snap = (
            _m._read_private_json(home / "server" / "resident.json")
            if (home / "server" / "resident.json").is_file()
            else None
        )
        endpoints_snap = (
            _m._read_private_json(home / "install" / "endpoints.json")
            if (home / "install" / "endpoints.json").is_file()
            else None
        )
        journal_path = resident_root / _m.DEPLOY_JOURNAL_FILE
        journal = {
            "schema_version": 1,
            "phase": "switching",
            "previous_release": str(prev_slot),
            "target_release": str(prev_slot),
            "previous_revision": prev_sha,
            "target_revision": old_sha,
            "manifest_snapshot": manifest_snap,
            "resident_snapshot": resident_snap,
            "endpoints_snapshot": endpoints_snap,
            "started_at": datetime.now(UTC).isoformat(),
        }
        with _m.file_lock(resident_root, "admission.lock", exclusive=True):
            _m._check_gateway_children(home)
            _m._atomic_json(journal_path, journal)
            node_bin = _m._discover_node24(home, service_cfg)
            try:
                _m._stop_gateway(home, g_port, no_launchd=no_launchd)
                _m._stop_web_and_runtime(
                    home,
                    [p for p in (old_current, prev_slot) if p is not None],
                    w_port,
                    r_port,
                    node_bin,
                )
                _m._atomic_symlink(prev_slot, current_link)
                if old_current is not None and old_current != prev_slot:
                    _m._atomic_symlink(old_current, prev_link)
                dsh_source, node_bin = _m._reconstruct_configs_for_slot(
                    home, prev_slot, prev_sha, service_cfg, w_port, r_port, g_port
                )
                _m._start_web_and_runtime(
                    home, prev_slot, dsh_source, node_bin, w_port, r_port, prev_sha
                )
                _m._start_gateway(
                    home, current_link, node_bin, g_port, origin, prev_sha, no_launchd=no_launchd
                )
            except Exception as exc:
                _m.log.exception("resident_rollback_cutover_failed")
                if (
                    old_current is not None
                    and old_sha is not None
                    and old_current.is_dir()
                    and old_current != prev_slot
                ):
                    try:
                        _m._stop_gateway(home, g_port, no_launchd=no_launchd)
                        _m._stop_web_and_runtime(
                            home, [prev_slot, old_current], w_port, r_port, node_bin
                        )
                        _m._atomic_symlink(old_current, current_link)
                        _m._atomic_symlink(prev_slot, prev_link)
                        restored_dsh, restored_node = _m._restore_snapshot_or_reconstruct(
                            home,
                            old_current,
                            old_sha,
                            journal,
                            service_cfg,
                            w_port,
                            r_port,
                            g_port,
                        )
                        _m._start_web_and_runtime(
                            home,
                            old_current,
                            restored_dsh,
                            restored_node,
                            w_port,
                            r_port,
                            old_sha,
                        )
                        _m._start_gateway(
                            home,
                            current_link,
                            restored_node,
                            g_port,
                            origin,
                            old_sha,
                            no_launchd=no_launchd,
                        )
                        journal_path.unlink(missing_ok=True)
                        _m._sync_directory(resident_root)
                        _m._record_state(
                            home,
                            "blocked",
                            deployed=old_sha,
                            failed_candidate=prev_sha,
                            reason=str(exc),
                        )
                    except Exception:
                        _m.log.exception("resident_rollback_recovery_failed_keeping_journal")
                        raise _m.UpdateBlocked("resident_auto_rollback_failed") from exc
                else:
                    try:
                        _m._stop_gateway(home, g_port, no_launchd=no_launchd)
                        _m._stop_web_and_runtime(home, [prev_slot], w_port, r_port, node_bin)
                    except Exception:
                        _m.log.warning("resident_rollback_cleanup_failed", exc_info=True)
                    raise _m.UpdateBlocked(
                        str(exc)
                        if isinstance(exc, _m.UpdateBlocked)
                        else "resident_rollback_failed"
                    ) from exc
                raise _m.UpdateBlocked(
                    str(exc) if isinstance(exc, _m.UpdateBlocked) else "resident_rollback_failed"
                ) from exc
            journal_path.unlink(missing_ok=True)
            _m._sync_directory(resident_root)

        _m._record_state(home, "rolled_back", deployed=prev_sha, failed_candidate=old_sha)
        return (
            {
                "ok": True,
                "status": "rolled_back",
                "revision": prev_sha,
                "current": str(prev_slot),
                "previous": str(old_current) if old_current and old_current != prev_slot else None,
            },
            0,
        )


def recover(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
    no_launchd: bool = False,
) -> tuple[dict[str, Any], int]:
    _m = _facade()
    home = home.expanduser().absolute()
    _m._validate_home_tree(home)
    resident_root = home / "resident"
    _m.private_root(resident_root)
    journal_path = resident_root / _m.DEPLOY_JOURNAL_FILE
    if not journal_path.exists() and not journal_path.is_symlink():
        cur_rev = None
        if (home / "current").is_symlink():
            try:
                cur_rev = _m._slot_revision((home / "current").resolve(strict=True))
            except OSError:
                cur_rev = None
        return (
            {"ok": True, "status": "noop", "revision": cur_rev},
            0,
        )

    journal = _m._read_private_json(journal_path)
    prev_raw = journal.get("previous_release")
    prev_rev = journal.get("previous_revision")
    if (
        not isinstance(prev_raw, str)
        or not prev_raw
        or not isinstance(prev_rev, str)
        or not _m.SHA.fullmatch(prev_rev)
    ):
        raise _m.UpdateBlocked("resident_journal_invalid")
    prev_slot = Path(prev_raw)
    if not prev_slot.is_dir():
        raise _m.UpdateBlocked("resident_journal_invalid")
    target_raw = journal.get("target_release")
    target_slot = Path(target_raw) if isinstance(target_raw, str) and target_raw else None

    service_cfg = _m.load_or_init_service_config(
        home,
        web_port=web_port,
        runtime_port=runtime_port,
        gateway_port=gateway_port,
        persist=False,
    )
    w_port, r_port, g_port = _m._resolve_ports(
        service_cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    origin = str(service_cfg.get("origin") or f"http://127.0.0.1:{g_port}")

    with (
        _m.file_lock(resident_root, "supervisor.lock", exclusive=True),
        _m.file_lock(resident_root, "admission.lock", exclusive=True),
    ):
        _m._check_gateway_children(home)
        node_bin = _m._discover_node24(home, service_cfg)
        _m._stop_gateway(home, g_port, no_launchd=no_launchd)
        _m._stop_web_and_runtime(
            home,
            [p for p in (target_slot, prev_slot) if p is not None],
            w_port,
            r_port,
            node_bin,
        )
        _m._atomic_symlink(prev_slot, home / "current")
        prev_link = home / "previous"
        if prev_link.is_symlink():
            try:
                if target_slot is not None and prev_link.resolve() == target_slot.resolve():
                    prev_link.unlink(missing_ok=True)
            except OSError:
                prev_link.unlink(missing_ok=True)

        svc_snap = journal.get("service_config_snapshot")
        if isinstance(svc_snap, dict) and svc_snap.get("schema_version") == 1:
            _m._atomic_json(resident_root / _m.SERVICE_CONFIG_FILE, svc_snap)
            service_cfg = svc_snap
        dsh_source, node_bin = _m._restore_snapshot_or_reconstruct(
            home, prev_slot, prev_rev, journal, service_cfg, w_port, r_port, g_port
        )
        _m._start_web_and_runtime(home, prev_slot, dsh_source, node_bin, w_port, r_port, prev_rev)
        _m._start_gateway(
            home, home / "current", node_bin, g_port, origin, prev_rev, no_launchd=no_launchd
        )
        if (
            target_slot is not None
            and target_slot.resolve() != prev_slot.resolve()
            and target_slot.resolve().parent == (home / "releases").resolve()
        ):
            shutil.rmtree(target_slot, ignore_errors=True)
        journal_path.unlink(missing_ok=True)
        _m._sync_directory(resident_root)

    _m._record_state(home, "rolled_back", deployed=prev_rev)
    return (
        {
            "ok": True,
            "status": "rolled_back",
            "revision": prev_rev,
            "current": str(prev_slot),
        },
        0,
    )
