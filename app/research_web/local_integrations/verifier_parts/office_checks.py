"""Office smoke-verification workers for Excel, Word, and PowerPoint."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ._facade import _facade

log = get_logger(__name__)


def _verify_excel_macos(
    run_root: Path,
    process_reporter: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    fac = _facade()
    os_mod = fac.os
    path: Path | None = None
    artifact_owned = False
    progress = run_root / "excel-step.txt"
    app = book = None
    result: dict[str, Any] = {
        "outcome": "failed",
        "code": "office_verification_failed",
    }
    try:
        fac._record_office_phase("excel", run_root, "prepared", "started")
        descriptor = os_mod.open(progress, os_mod.O_WRONLY | os_mod.O_CREAT | os_mod.O_EXCL, 0o600)
        with os_mod.fdopen(descriptor, "w") as stream:
            stream.write("none")
        path = fac._office_artifact_path("excel", run_root)
        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            result = {"outcome": "failed", "code": "verification_storage_unsafe"}
            return result
        from openpyxl import Workbook

        seed = Workbook()
        try:
            artifact_owned = True
            seed.save(path)
            progress.write_text("prepared")
            fac._record_office_phase("excel", run_root, "prepared", "completed")
        finally:
            seed.close()
        from app.research_web.report_workflows.workbook import XlwingsExcelProvider

        fac._record_office_phase("excel", run_root, "application_response", "started")
        XlwingsExcelProvider._activate_macos_appscript_compat()
        import xlwings as xw

        app = xw.App(visible=False, add_book=False)
        if process_reporter is not None:
            from app.research_web.report_workflows.workbook import (
                _capture_excel_process_identity,
            )

            excel_pid = getattr(app, "pid", None)
            identity = (
                _capture_excel_process_identity(excel_pid) if isinstance(excel_pid, int) else None
            )
            if identity is None:
                raise RuntimeError("excel_process_identity_unavailable")
            process_reporter(identity)
        fac._record_office_phase("excel", run_root, "application_response", "completed")
        fac._record_office_phase("excel", run_root, "opened", "started")
        book = app.books.open(str(path), update_links=False, read_only=False)
        fac._record_office_phase("excel", run_root, "opened", "completed")
        fac._record_office_phase("excel", run_root, "written", "started")
        sheet = book.sheets[0]
        sheet.range("A1").value = 19
        sheet.range("A2").value = 23
        sheet.range("A3").formula = "=A1+A2"
        progress.write_text("written")
        fac._record_office_phase("excel", run_root, "written", "completed")
        full_rebuild = getattr(getattr(app, "api", None), "calculate_full_rebuild", None)
        if not callable(full_rebuild):
            result = {
                "outcome": "formula_error",
                "code": "excel_full_rebuild_unavailable",
            }
        else:
            fac._record_office_phase("excel", run_root, "saved", "started")
            full_rebuild()
            book.save()
            progress.write_text("saved")
            fac._record_office_phase("excel", run_root, "saved", "completed")
            fac._record_office_phase("excel", run_root, "closed", "started")
            book.close()
            progress.write_text("closed")
            fac._record_office_phase("excel", run_root, "closed", "completed")
            fac._record_office_phase("excel", run_root, "reopened", "started")
            book = app.books.open(str(path), update_links=False, read_only=True)
            progress.write_text("reopened")
            fac._record_office_phase("excel", run_root, "reopened", "completed")
            fac._record_office_phase("excel", run_root, "read_back", "started")
            value = book.sheets[0].range("A3").value
            if value == 42:
                progress.write_text("read_back")
            fac._record_office_phase("excel", run_root, "read_back", "completed")
            result = (
                {"outcome": "available", "code": None}
                if value == 42
                else {"outcome": "formula_error", "code": "excel_calculation_failed"}
            )
    except Exception as exc:  # noqa: BLE001 - proprietary automation errors are unstable.
        log.warning("local_excel_verification_failed", error_type=type(exc).__name__)
        result = fac._permission_outcome(str(exc))
    finally:
        fac._record_office_phase("excel", run_root, "cleanup", "started")
        function = result["outcome"]
        cleanup = "confirmed" if artifact_owned else "not_created"
        if book is not None:
            try:
                book.close()
                progress.write_text("document_closed")
            except Exception as exc:  # noqa: BLE001
                log.warning("local_excel_book_close_failed", error_type=type(exc).__name__)
                cleanup = "failed"
                result = {"outcome": "failed", "code": "cleanup_failed"}
        if app is not None:
            try:
                app.quit()
            except Exception as exc:  # noqa: BLE001
                log.warning("local_excel_app_close_failed", error_type=type(exc).__name__)
                result = {"outcome": "failed", "code": "cleanup_failed"}
                cleanup = "failed"
        if (
            artifact_owned
            and path is not None
            and cleanup == "confirmed"
            and not fac._remove_office_artifact("excel", run_root)
        ):
            result = {"outcome": "failed", "code": "cleanup_failed"}
            cleanup = "failed"
        if cleanup in {"confirmed", "not_created"}:
            fac._record_office_phase("excel", run_root, "cleanup", "completed")
        result["diagnostics"] = fac._office_diagnostics("excel", run_root, function, cleanup)
    return result


def _verify_excel(
    run_root: Path,
    process_reporter: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    fac = _facade()
    if fac.sys.platform == "darwin":
        res: dict[str, Any] = fac._verify_excel_macos(run_root, process_reporter)
        return res
    path = run_root / "excel-smoke.xlsx"
    app = book = None
    try:
        import xlwings as xw

        app = xw.App(visible=False, add_book=True)
        book = app.books.active
        sheet = book.sheets[0]
        sheet.range("A1").value = 19
        sheet.range("A2").value = 23
        sheet.range("A3").formula = "=A1+A2"
        app_api = getattr(app, "api", None)
        method_name = (
            "calculate_full_rebuild" if fac.sys.platform == "darwin" else "CalculateFullRebuild"
        )
        full_rebuild = getattr(app_api, method_name, None)
        if not callable(full_rebuild):
            return {"outcome": "formula_error", "code": "excel_full_rebuild_unavailable"}
        full_rebuild()
        book.save(str(path))
        book.close()
        book = app.books.open(str(path), update_links=False, read_only=True)
        value = book.sheets[0].range("A3").value
        return (
            {"outcome": "available", "code": None}
            if value == 42
            else {"outcome": "formula_error", "code": "excel_calculation_failed"}
        )
    except Exception as exc:  # noqa: BLE001 - proprietary automation errors are unstable.
        log.warning("local_excel_verification_failed", error_type=type(exc).__name__)
        out: dict[str, Any] = fac._permission_outcome(str(exc))
        return out
    finally:
        if book is not None:
            try:
                book.close()
            except Exception as exc:  # noqa: BLE001
                log.warning("local_excel_book_close_failed", error_type=type(exc).__name__)
        if app is not None:
            try:
                app.quit()
            except Exception as exc:  # noqa: BLE001
                log.warning("local_excel_app_close_failed", error_type=type(exc).__name__)


def _verify_word(run_root: Path) -> dict[str, Any]:
    fac = _facade()
    os_mod = fac.os
    progress = run_root / "word-step.txt"
    try:
        fac._record_office_phase("word", run_root, "prepared", "started")
        descriptor = os_mod.open(progress, os_mod.O_WRONLY | os_mod.O_CREAT | os_mod.O_EXCL, 0o600)
        with os_mod.fdopen(descriptor, "w") as stream:
            stream.write("none")
        path = fac._office_artifact_path("word", run_root)
        try:
            path.lstat()
        except FileNotFoundError:
            progress.write_text("prepared")
            fac._record_office_phase("word", run_root, "prepared", "completed")
        else:
            return {
                "outcome": "failed",
                "code": "verification_storage_unsafe",
                "diagnostics": fac._office_diagnostics("word", run_root, "failed", "not_created"),
            }
    except OSError as exc:
        log.warning("local_word_verification_prepare_failed", error_type=type(exc).__name__)
        return {
            "outcome": "failed",
            "code": "office_verification_failed",
            "diagnostics": fac._office_diagnostics("word", run_root, "failed", "not_created"),
        }
    script = """on run argv
with timeout of 30 seconds
set smokeDocument to missing value
set reopenedDocument to missing value
set targetFile to POSIX file (item 1 of argv)
set targetName to item 2 of argv
set stepFile to item 3 of argv
tell application "Microsoft Word"
try
set smokeDocument to make new document
my recordStep("created", stepFile)
set content of text object of smokeDocument to "Research Workbench verification"
my recordStep("written", stepFile)
save as smokeDocument file name (targetFile as text) file format format document default
set smokeDocument to document targetName
my recordStep("saved", stepFile)
close smokeDocument saving no
set smokeDocument to missing value
my recordStep("closed", stepFile)
open targetFile
set reopenedDocument to document targetName
my recordStep("reopened", stepFile)
set verifiedText to content of text object of reopenedDocument
if verifiedText does not contain "Research Workbench verification" then error "verification failed"
my recordStep("read_back", stepFile)
close reopenedDocument saving no
set reopenedDocument to missing value
my recordStep("document_closed", stepFile)
on error errorMessage number errorNumber
if reopenedDocument is not missing value then close reopenedDocument saving no
if smokeDocument is not missing value then close smokeDocument saving no
my recordStep("document_closed", stepFile)
error errorMessage number errorNumber
end try
end tell
end timeout
end run
on recordStep(stepName, stepPath)
do shell script "/usr/bin/printf %s " & quoted form of stepName & " > " & quoted form of stepPath
end recordStep"""
    script = fac._instrument_office_script(script, "word")
    fac._record_office_phase("word", run_root, "application_response", "started")
    result: dict[str, Any] = fac._run_osascript(
        script, str(path), path.name, str(progress), str(run_root / "word-phases.jsonl")
    )
    function = result["outcome"]
    diagnostics = fac._office_diagnostics("word", run_root, function, "unverified")
    if type(result.get("native_error_number")) is int:
        diagnostics["native_error_number"] = result["native_error_number"]
    if function == "available" and diagnostics["last_completed_step"] != "document_closed":
        result = {"outcome": "failed", "code": "verification_trace_incomplete"}
    elif diagnostics["last_completed_step"] == "document_closed" and fac._remove_office_artifact(
        "word", run_root
    ):
        diagnostics["cleanup_outcome"] = "confirmed"
    elif diagnostics["last_completed_step"] == "document_closed":
        diagnostics["cleanup_outcome"] = "failed"
        result = {"outcome": "failed", "code": "cleanup_failed"}
    result["diagnostics"] = diagnostics
    return result


def _verify_powerpoint(run_root: Path) -> dict[str, Any]:
    fac = _facade()
    os_mod = fac.os
    progress = run_root / "powerpoint-step.txt"
    try:
        fac._record_office_phase("powerpoint", run_root, "prepared", "started")
        descriptor = os_mod.open(progress, os_mod.O_WRONLY | os_mod.O_CREAT | os_mod.O_EXCL, 0o600)
        with os_mod.fdopen(descriptor, "w") as stream:
            stream.write("none")
        path = fac._office_artifact_path("powerpoint", run_root)
        try:
            path.lstat()
        except FileNotFoundError:
            progress.write_text("prepared")
            fac._record_office_phase("powerpoint", run_root, "prepared", "completed")
        else:
            return {
                "outcome": "failed",
                "code": "verification_storage_unsafe",
                "diagnostics": fac._office_diagnostics(
                    "powerpoint", run_root, "failed", "not_created"
                ),
            }
    except OSError as exc:
        log.warning(
            "local_powerpoint_verification_prepare_failed",
            error_type=type(exc).__name__,
        )
        return {
            "outcome": "failed",
            "code": "office_verification_failed",
            "diagnostics": fac._office_diagnostics("powerpoint", run_root, "failed", "not_created"),
        }
    script = """on run argv
with timeout of 30 seconds
set smokePresentation to missing value
set reopenedPresentation to missing value
set targetFile to POSIX file (item 1 of argv)
set targetName to item 2 of argv
tell application "Microsoft PowerPoint"
try
set smokePresentation to make new presentation
my recordStep("created", item 3 of argv)
set smokeSlide to make new slide at end of smokePresentation with properties {layout:slide layout title slide}
set content of text range of text frame of shape 1 of slide 1 of smokePresentation to "Research Workbench verification"
my recordStep("written", item 3 of argv)
save smokePresentation in targetFile
set smokePresentation to presentation targetName
my recordStep("saved", item 3 of argv)
close smokePresentation
set smokePresentation to missing value
my recordStep("closed", item 3 of argv)
open targetFile
set reopenedPresentation to presentation targetName
my recordStep("reopened", item 3 of argv)
set verifiedText to content of text range of text frame of shape 1 of slide 1 of reopenedPresentation
if verifiedText does not contain "Research Workbench verification" then error "verification failed"
my recordStep("read_back", item 3 of argv)
close reopenedPresentation
set reopenedPresentation to missing value
my recordStep("document_closed", item 3 of argv)
on error errorMessage number errorNumber
if reopenedPresentation is not missing value then close reopenedPresentation
if smokePresentation is not missing value then close smokePresentation
my recordStep("document_closed", item 3 of argv)
error errorMessage number errorNumber
end try
end tell
end timeout
end run
on recordStep(stepName, stepPath)
do shell script "/usr/bin/printf %s " & quoted form of stepName & " > " & quoted form of stepPath
end recordStep"""
    script = fac._instrument_office_script(script, "powerpoint")
    fac._record_office_phase("powerpoint", run_root, "application_response", "started")
    result: dict[str, Any] = fac._run_osascript(
        script, str(path), path.name, str(progress), str(run_root / "powerpoint-phases.jsonl")
    )
    diagnostics = fac._office_diagnostics("powerpoint", run_root, result["outcome"], "unverified")
    if type(result.get("native_error_number")) is int:
        diagnostics["native_error_number"] = result["native_error_number"]
    if result["outcome"] == "available" and diagnostics["last_completed_step"] != "document_closed":
        result = {"outcome": "failed", "code": "verification_trace_incomplete"}
    elif diagnostics["last_completed_step"] == "document_closed" and fac._remove_office_artifact(
        "powerpoint", run_root
    ):
        diagnostics["cleanup_outcome"] = "confirmed"
    elif diagnostics["last_completed_step"] == "document_closed":
        diagnostics["cleanup_outcome"] = "failed"
        result = {"outcome": "failed", "code": "cleanup_failed"}
    result["diagnostics"] = diagnostics
    return result
