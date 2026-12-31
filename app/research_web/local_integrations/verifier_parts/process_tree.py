"""Process-isolated verification worker dispatch, tree cleanup, and entrypoint."""

from __future__ import annotations

import os
import signal
import stat
import subprocess
from pathlib import Path
from threading import Event
from typing import Any

from core.observability import get_logger

from ._facade import _facade
from .phases_and_fs import _O_BINARY, _O_NOFOLLOW, _O_NONBLOCK, OFFICE_PHASES, SAFE_RUN_NAME

log = get_logger(__name__)


def _child(
    target: str, data_root: str, run_root: str, results, document: dict | None = None
) -> None:
    fac = _facade()
    os_mod = fac.os
    try:
        if os_mod.name == "posix":
            os_mod.setsid()
        root = Path(run_root)
        root.mkdir(parents=True, exist_ok=False, mode=0o700)
        if document is not None:
            if target == "word":
                outcome = fac._native_word_document(root, document)
            elif target == "powerpoint":
                outcome = fac._native_powerpoint_document(root, document)
            else:
                outcome = fac._native_excel_document(
                    root,
                    document,
                    lambda identity: results.put(
                        {"status": "started", "child_processes": [identity]}
                    ),
                )
        else:
            outcome = {
                "excel": lambda: fac._verify_excel(
                    root,
                    lambda identity: results.put(
                        {"status": "started", "child_processes": [identity]}
                    ),
                ),
                "word": lambda: fac._verify_word(root),
                "powerpoint": lambda: fac._verify_powerpoint(root),
                "wind_excel": lambda: fac._verify_wind_formula(
                    root,
                    lambda identity: results.put(
                        {"status": "started", "child_processes": [identity]}
                    ),
                ),
            }[target]()
        results.put(outcome)
    except Exception as exc:  # noqa: BLE001 - child process is a hard boundary.
        log.warning("local_verification_child_failed", error_type=type(exc).__name__)
        results.put({"outcome": "failed", "code": "verification_failed"})


def _terminate_process_tree(process, *, platform_name: str = os.name) -> bool:
    """Terminate the worker and descendants without leaking vendor processes."""

    fac = _facade()
    os_mod = fac.os
    process_group: int | None = None
    if platform_name == "posix":
        try:
            process_group = os_mod.getpgid(process.pid)
            if process_group != process.pid:
                raise OSError("verification worker has no private process group")
            os_mod.killpg(process_group, signal.SIGTERM)
        except (OSError, ProcessLookupError) as exc:
            log.warning(
                "local_verification_process_group_terminate_failed",
                error_type=type(exc).__name__,
            )
            process.terminate()
    elif platform_name == "nt":
        try:
            completed = fac.subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                check=False,
                capture_output=True,
                timeout=10,
            )
            if completed.returncode != 0:
                process.terminate()
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning(
                "local_verification_process_tree_terminate_failed",
                error_type=type(exc).__name__,
            )
            process.terminate()
    else:
        process.terminate()
    process.join(5)
    try:
        if process_group is not None:
            # The worker may have exited while a vendor grandchild remains in
            # its private group, so group KILL must not depend on root liveness.
            os_mod.killpg(process_group, signal.SIGKILL)
        elif process.is_alive() and hasattr(process, "kill"):
            process.kill()
        elif process.is_alive():
            process.terminate()
    except (OSError, ProcessLookupError) as exc:
        log.warning(
            "local_verification_process_tree_kill_failed",
            error_type=type(exc).__name__,
        )
    process.join(2)
    return not process.is_alive()


def verify_target(
    target: str,
    state_root: Path,
    *,
    cancellation_event: Event | None = None,
    run_id: str | None = None,
    document: dict | None = None,
) -> dict[str, Any]:
    """Run an allowlisted verification in a terminable spawned process."""

    fac = _facade()
    os_mod = fac.os
    time_mod = fac.time
    if target not in {"excel", "word", "powerpoint", "wind_excel"}:
        return {"outcome": "failed", "code": "verification_target_invalid"}
    if document is not None and target not in {"word", "excel", "powerpoint"}:
        return {"outcome": "failed", "code": "native_document_target_invalid"}
    if fac.sys.platform != "darwin":
        return {"outcome": "failed", "code": "unsupported_platform"}
    if run_id is not None and SAFE_RUN_NAME.fullmatch(run_id) is None:
        return {"outcome": "failed", "code": "verification_storage_unsafe"}
    state_root = Path(state_root)
    storage_root = state_root
    run_root, storage_error = fac._prepare_run_directory(storage_root)
    if run_root is None:
        return {"outcome": "failed", "code": storage_error or "verification_storage_unsafe"}
    if run_id is not None:
        run_root = run_root.with_name(run_id)
        if run_root.exists() or run_root.is_symlink():
            return {"outcome": "failed", "code": "verification_storage_unsafe"}
    from app.research_web.report_workflows.workbook import (
        _drain_worker_messages,
        _terminate_managed_excel_processes,
        _worker_child_processes,
    )

    context = fac.multiprocessing.get_context("spawn")
    results = context.Queue(maxsize=4)
    process = context.Process(
        target=fac._child,
        args=(target, str(state_root.parent), str(run_root), results)
        + ((document,) if document is not None else ()),
        name=f"local-verification-{target}",
    )
    outcome: dict[str, Any] = {"outcome": "failed", "code": "verification_failed"}
    try:
        process.start()
        began = time_mod.time()
        deadline = time_mod.monotonic() + (
            fac.VERIFICATION_TIMEOUT_SECONDS + fac.PROCESS_COORDINATION_GRACE_SECONDS
        )
        while process.is_alive():
            if cancellation_event is not None and cancellation_event.is_set():
                messages = _drain_worker_messages(results, wait=True)
                worker_cleaned = fac._terminate_process_tree(process)
                children_cleaned = _terminate_managed_excel_processes(
                    _worker_child_processes(messages)
                )
                cleaned = worker_cleaned and children_cleaned
                outcome = {
                    "outcome": "failed",
                    "code": "verification_cancelled" if cleaned else "cleanup_failed",
                }
                return outcome
            remaining = deadline - time_mod.monotonic()
            stage_timeout = (
                fac._office_phase_timeout(target, run_root, began)
                if target in {"word", "excel", "powerpoint"}
                else None
            )
            if remaining <= 0 or stage_timeout is not None:
                messages = _drain_worker_messages(results, wait=True)
                worker_cleaned = fac._terminate_process_tree(process)
                children_cleaned = _terminate_managed_excel_processes(
                    _worker_child_processes(messages)
                )
                cleaned = worker_cleaned and children_cleaned
                outcome = {
                    "outcome": "timeout" if cleaned else "failed",
                    "code": (
                        ("office_phase_timed_out" if stage_timeout else "verification_timed_out")
                        if cleaned
                        else "cleanup_failed"
                    ),
                }
                if stage_timeout:
                    outcome["timed_out_stage"] = stage_timeout
                return outcome
            process.join(min(0.25, remaining))
        messages = _drain_worker_messages(results, wait=True)
        child_processes = _worker_child_processes(messages)
        outcomes = [message for message in messages if message.get("status") != "started"]
        if not _terminate_managed_excel_processes(child_processes):
            outcome = {"outcome": "failed", "code": "cleanup_failed"}
            return outcome
        if not outcomes:
            return outcome
        outcome = outcomes[-1]
        if document is not None and outcome.get("outcome") == "available":
            suffix = {"word": "docx", "excel": "xlsx", "powerpoint": "pptx"}[target]
            path = run_root / f"research-workbench-{run_root.name}.{suffix}"
            if path.is_symlink():
                raise OSError("unsafe native document output")
            descriptor = os_mod.open(path, os_mod.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_BINARY)
            with os_mod.fdopen(descriptor, "rb") as stream:
                metadata = os_mod.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(metadata.st_mode)
                    or not fac._same_owner(metadata)
                    or metadata.st_nlink != 1
                    or metadata.st_size > 30 * 1024 * 1024
                ):
                    raise OSError("unsafe native document output")
                outcome["output_bytes"] = stream.read(30 * 1024 * 1024 + 1)
        return outcome
    finally:
        results.close()
        results.join_thread()
        if target in {"word", "excel", "powerpoint"}:
            # The returned object receives final cleanup facts before reaching the caller.
            # Never repeat protected Office I/O after a killed/timed-out worker.
            previous = outcome.get("diagnostics", {})
            function = previous.get("function_outcome", outcome["outcome"])
            cleanup = previous.get("cleanup_outcome", "unverified")
            outcome["diagnostics"] = fac._office_diagnostics(target, run_root, function, cleanup)
            if outcome.get("timed_out_stage") in OFFICE_PHASES:
                outcome["diagnostics"]["timed_out_stage"] = outcome["timed_out_stage"]
            if type(previous.get("native_error_number")) is int:
                outcome["diagnostics"]["native_error_number"] = previous["native_error_number"]
            if cleanup == "confirmed" and outcome["outcome"] == "available" and document is None:
                # Successful smoke outputs use the existing bounded run retention.
                # Drop the completed marker so normal capacity/TTL pruning applies.
                marker = run_root / f"{target}-step.txt"
                try:
                    if marker.is_symlink():
                        raise OSError("unsafe completed verification marker")
                    marker.unlink(missing_ok=True)
                    log.info("local_office_verification_run_retained", target=target)
                except OSError:
                    outcome["diagnostics"]["cleanup_outcome"] = "failed"
                    outcome.update(outcome="failed", code="cleanup_failed")
            elif cleanup in {"confirmed", "not_created"}:
                if not fac._remove_run_directory(run_root):
                    outcome["diagnostics"]["cleanup_outcome"] = "failed"
                    outcome.update(outcome="failed", code="cleanup_failed")
            else:
                log.warning("local_word_verification_resource_retained", run_id=run_root.name)
            if (
                outcome["outcome"] == "available"
                and outcome["diagnostics"]["cleanup_outcome"] != "confirmed"
            ):
                outcome.update(outcome="failed", code="cleanup_failed")
        # Wind uses an owned in-memory workbook, not a file in Office Documents.
        if target == "wind_excel" and not fac._remove_run_directory(run_root):
            log.warning("local_verification_run_retained")
