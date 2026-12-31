"""Wind Excel add-in formula and workbook verification helpers."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ._facade import _facade

log = get_logger(__name__)


def _verify_wind_formula(
    run_root: Path,
    process_reporter: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Verify the Wind add-in through the production formula client."""

    del run_root  # Signature matches the other isolated verification workers.
    fac = _facade()
    phase = "prepare"
    try:
        from app.research_web.datahub.wind_client.client import WindExcelClient
        from app.research_web.report_workflows.workbook import (
            XlwingsExcelProvider,
            _capture_excel_process_identity,
        )

        XlwingsExcelProvider._activate_macos_appscript_compat()
        phase = "start_excel"
        with WindExcelClient(
            visible=False, timeout=10.0, isolated_workbook=True, isolated_app=True
        ) as client:
            if process_reporter is not None and client._owns_app:
                excel_pid = getattr(client._app, "pid", None)
                identity = (
                    _capture_excel_process_identity(excel_pid)
                    if isinstance(excel_pid, int)
                    else None
                )
                if identity is None:
                    raise RuntimeError("excel_process_identity_unavailable")
                process_reporter(identity)
            phase = "evaluate_formula"
            try:
                heartbeat_ok = client.heartbeat()
            except Exception:
                if fac._wind_security_verification_required():
                    return {
                        "outcome": "authorization_required",
                        "code": "wind_security_verification_required",
                    }
                raise
            if heartbeat_ok:
                return {"outcome": "available", "code": None}
            if fac._wind_security_verification_required():
                return {
                    "outcome": "authorization_required",
                    "code": "wind_security_verification_required",
                }
            return {"outcome": "formula_error", "code": "wind_formula_failed"}
    except Exception as exc:  # noqa: BLE001 - proprietary automation errors are unstable.
        log.warning(
            "local_wind_formula_verification_failed",
            phase=phase,
            error_type=type(exc).__name__,
        )
        out: dict[str, Any] = fac._permission_outcome(str(exc))
        return out


def _launch_macos_excel() -> None:
    """Launch Excel through LaunchServices and wait for its scriptable instance."""

    fac = _facade()
    if fac.sys.platform != "darwin":
        return
    try:
        completed = fac.subprocess.run(
            ["open", "-g", "-a", "Microsoft Excel"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("excel_launch_failed") from exc
    if completed.returncode != 0:
        raise RuntimeError("excel_launch_failed")

    import xlwings as xw

    deadline = fac.time.monotonic() + 15.0
    while fac.time.monotonic() < deadline:
        try:
            if list(xw.apps):
                return
        except Exception as exc:  # noqa: BLE001 - appscript is not stable while launching.
            log.debug("local_wind_excel_launch_pending", error_type=type(exc).__name__)
        fac.time.sleep(0.5)
    raise RuntimeError("excel_launch_timed_out")


def _wind_security_verification_required() -> bool:
    """Detect Wind's visible Excel authorization prompt without reading its content."""

    fac = _facade()
    if fac.sys.platform != "darwin":
        return False
    script = (
        'tell application "System Events" to tell process "Microsoft Excel" '
        "to get name of every window"
    )
    try:
        completed = fac.subprocess.run(
            ["osascript", "-e", script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if completed.returncode != 0 or len(completed.stdout) > 4096:
        return False
    window_names = {name.strip() for name in completed.stdout.split(",")}
    return bool(window_names & {"安全验证", "Security Verification"})


def _verify_wind(data_root: Path, run_root: Path) -> dict[str, Any]:
    fac = _facade()
    from app.research_web.report_workflows.catalog import ReportWorkflowService
    from app.research_web.report_workflows.models import (
        RefreshStatus,
        WorkbookFormulaProvider,
    )
    from app.research_web.report_workflows.workbook import (
        WorkbookRefreshService,
        scan_workbook_formulas,
    )

    try:
        catalog = ReportWorkflowService(data_root)
        row = catalog._row("huaan-etf-weekly")
        version = row.get("current_version")
        if not isinstance(version, int):
            return {"outcome": "failed", "code": "workflow_version_unavailable"}
        manifest = catalog.manifest("huaan-etf-weekly", version)
        policies = []
        for policy in manifest.workbook_policies:
            source = catalog.resource_path("huaan-etf-weekly", version, policy.workbook)
            if scan_workbook_formulas(source).provider in {
                WorkbookFormulaProvider.WIND,
                WorkbookFormulaProvider.MIXED,
            }:
                policies.append((policy, source))
        if not policies:
            return {"outcome": "failed", "code": "wind_workbook_unavailable"}
        policies.sort(key=lambda pair: (len(pair[0].required_cells), pair[0].workbook))
        service = WorkbookRefreshService()
        deadline = fac.time.monotonic() + fac.VERIFICATION_TIMEOUT_SECONDS
        phases = (("smoke", policies[:1]), ("full", policies))
        for phase, selected_policies in phases:
            for policy, source in selected_policies:
                remaining = deadline - fac.time.monotonic()
                if remaining <= fac.PROCESS_COORDINATION_GRACE_SECONDS:
                    return {"outcome": "timeout", "code": "verification_timed_out"}
                policy_timeout = min(
                    float(policy.timeout_seconds),
                    remaining - fac.PROCESS_COORDINATION_GRACE_SECONDS,
                    fac.VERIFICATION_TIMEOUT_SECONDS - fac.PROCESS_COORDINATION_GRACE_SECONDS,
                )
                bounded_policy = policy.model_copy(update={"timeout_seconds": policy_timeout})
                before = fac._sha256(source)
                try:
                    result = service.refresh(source, run_root / phase, bounded_policy)
                except Exception:
                    if fac._sha256(source) != before:
                        return {"outcome": "failed", "code": "source_hash_changed"}
                    raise
                if fac._sha256(source) != before:
                    return {"outcome": "failed", "code": "source_hash_changed"}
                if result.status is not RefreshStatus.READY:
                    code = result.code or "wind_refresh_failed"
                    if code in {"provider_timeout", "refresh_lock_timeout"}:
                        return {"outcome": "timeout", "code": "verification_timed_out"}
                    if code in {"provider_not_ready", "xlwings_missing"}:
                        return {"outcome": "login_required", "code": "vendor_login_required"}
                    if code in {"formula_error", "required_cell_missing", "required_cell_zero"}:
                        return {"outcome": "formula_error", "code": "wind_formula_failed"}
                    return {"outcome": "failed", "code": "wind_refresh_failed"}
        return {"outcome": "available", "code": None}
    except Exception as exc:  # noqa: BLE001 - normalize catalog and vendor failures.
        log.warning("local_wind_verification_failed", error_type=type(exc).__name__)
        out: dict[str, Any] = fac._permission_outcome(str(exc))
        return out
