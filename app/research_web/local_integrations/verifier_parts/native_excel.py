"""Native macOS Excel document read/edit verification worker."""

from __future__ import annotations

import re
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

from core.observability import get_logger

from ._facade import _facade
from .phases_and_fs import SAFE_RUN_NAME

log = get_logger(__name__)


def _excel_process_baseline() -> set[int]:
    from app.research_web.report_workflows.workbook import _MACOS_EXCEL_EXECUTABLE

    completed = _facade().subprocess.run(
        ["/bin/ps", "-axo", "pid=,comm="], capture_output=True, text=True, timeout=2, check=True
    )
    return {
        int(parts[0])
        for line in completed.stdout.splitlines()
        if len(parts := line.strip().split(None, 1)) == 2 and parts[1] == _MACOS_EXCEL_EXECUTABLE
    }


def _launch_excel_document_pid(path: Path, baseline: set[int]) -> int:
    """Delegate one owned file to a new Excel instance through Launch Services."""
    fac = _facade()
    metadata = path.lstat()
    if (
        SAFE_RUN_NAME.fullmatch(path.parent.name) is None
        or path.name != f"research-workbench-{path.parent.name}.xlsx"
        or not stat.S_ISREG(metadata.st_mode)
        or path.is_symlink()
        or not fac._same_owner(metadata)
        or metadata.st_nlink != 1
    ):
        raise ValueError("native_document_input_invalid")
    completed = fac.subprocess.run(
        ["/usr/bin/open", "-n", "-b", "com.microsoft.Excel", str(path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
        check=False,
    )
    if completed.returncode:
        raise ValueError("native_excel_isolation_unverified")
    deadline = fac.time.monotonic() + 10
    while fac.time.monotonic() < deadline:
        added = fac._excel_process_baseline() - baseline
        if len(added) > 1:
            raise ValueError("native_excel_isolation_unverified")
        if added:
            return int(added.pop())
        fac.time.sleep(0.1)
    raise ValueError("native_excel_isolation_unverified")


def _native_excel_document(
    run_root: Path, document: dict, reporter: Callable[[dict], None], *, provider_factory=None
) -> dict:
    """Use the existing xlwings provider on a private input copy, without refresh."""
    import zipfile
    from io import BytesIO

    from lxml import etree
    from openpyxl import load_workbook
    from openpyxl.formula import Tokenizer
    from openpyxl.utils.cell import coordinate_to_tuple

    from app.research_web.report_workflows.workbook import (
        XlwingsExcelProvider,
        _capture_excel_process_identity,
    )

    fac = _facade()
    os_mod = fac.os
    time_mod = fac.time
    path = run_root / f"research-workbench-{run_root.name}.xlsx"
    progress = run_root / "excel-step.txt"
    progress.write_text("none")
    app = book = None
    owned_app = artifact_owned = False
    launch_attempted = False
    pid = None
    baseline: set[int] = set()
    result: dict[str, object] = {"outcome": "failed", "code": "native_document_failed"}
    cleanup = "not_created"

    def start(stage):
        fac._record_office_phase("excel", run_root, stage, "started")

    def done(stage):
        fac._record_office_phase("excel", run_root, stage, "completed")

    try:
        start("prepared")
        source = document.get("source")
        if not isinstance(source, bytes) or len(source) > 30 * 1024 * 1024:
            raise ValueError("native_document_input_invalid")
        with zipfile.ZipFile(BytesIO(source)) as package:
            entries = package.infolist()
            if len(entries) > 1024 or sum(entry.file_size for entry in entries) > 96 * 1024 * 1024:
                raise ValueError("native_document_input_invalid")
            if any(
                any(
                    token in entry.filename.lower()
                    for token in (
                        "vbaproject",
                        "externallinks",
                        "connections.xml",
                        "querytables",
                        "macrosheets",
                    )
                )
                for entry in entries
            ):
                raise ValueError("native_workbook_external_content_unsupported")
            parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
            for entry in entries:
                if entry.filename.endswith(".rels") or entry.filename == "[Content_Types].xml":
                    root = etree.fromstring(package.read(entry.filename), parser)
                    if any(
                        node.get("TargetMode") == "External"
                        or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", node.get("Target", ""))
                        or "macro" in node.get("ContentType", "").lower()
                        for node in root
                    ):
                        raise ValueError("native_workbook_external_content_unsupported")

        def local_formula(expression: str) -> bool:
            allowed = {
                "SUM",
                "AVERAGE",
                "MIN",
                "MAX",
                "COUNT",
                "COUNTA",
                "IF",
                "AND",
                "OR",
                "ROUND",
                "ABS",
                "SUMIF",
                "SUMIFS",
                "COUNTIF",
                "COUNTIFS",
                "INDEX",
                "MATCH",
            }
            if any(token in expression for token in ("[", "]", "|", "://")):
                return False
            return all(
                token.value.rstrip("(").upper() in allowed
                for token in Tokenizer(expression).items
                if token.type == "FUNC" and token.subtype == "OPEN"
            )

        # Inspect the package rather than openpyxl's global-name mapping: local
        # names are moved into worksheet mappings during workbook loading.
        with zipfile.ZipFile(BytesIO(source)) as package:
            workbook_xml = etree.fromstring(package.read("xl/workbook.xml"), parser)
            for name in workbook_xml.iter(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}definedName"
            ):
                if (
                    name.get("name", "").lower().removeprefix("_xlnm.")
                    in {"auto_open", "auto_close"}
                    or name.get("function", "0").lower() in {"1", "true"}
                    or not local_formula("=" + (name.text or ""))
                ):
                    raise ValueError("native_workbook_external_content_unsupported")
        checked = load_workbook(BytesIO(source), read_only=True, data_only=False)
        sheet_names = checked.sheetnames
        formula_refs: list[str] = []
        try:
            for sheet in checked:
                if sheet.max_row > 10000 or sheet.max_column > 256:
                    raise ValueError("native_document_input_invalid")
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.data_type == "f" and (
                            not isinstance(cell.value, str) or not local_formula(cell.value)
                        ):
                            raise ValueError("native_workbook_external_content_unsupported")
                        if cell.data_type == "f" and len(formula_refs) < 64:
                            formula_refs.append(f"{sheet.title}!{cell.coordinate}")
        finally:
            checked.close()
        refs = document.get("read_cells") or formula_refs or [f"{sheet_names[0]}!A1"]
        changes = document.get("changes") or []
        if (
            not isinstance(refs, list)
            or len(refs) > 64
            or not all(
                isinstance(ref, str)
                and re.fullmatch(r"[^\[\]/:\\]{1,31}![A-Z]{1,3}[1-9][0-9]{0,3}", ref)
                for ref in refs
            )
        ):
            raise ValueError("native_document_input_invalid")
        for ref in refs:
            sheet_name, address = ref.rsplit("!", 1)
            row, column = coordinate_to_tuple(address)
            if sheet_name not in sheet_names or row > 10000 or column > 256:
                raise ValueError("native_document_target_invalid")
        for change in changes:
            if (
                not isinstance(change, dict)
                or set(change) != {"kind", "sheet", "cell", "value"}
                or change["kind"] != "cell"
                or change["sheet"] not in sheet_names
                or not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,3}", str(change["cell"]))
                or type(change["value"]) not in {str, int, float, bool, type(None)}
            ):
                raise ValueError("native_document_target_invalid")
            if isinstance(change["value"], str) and change["value"].startswith("="):
                raise ValueError("native_formula_edit_unsupported")
            row, column = coordinate_to_tuple(change["cell"])
            if row > 10000 or column > 256:
                raise ValueError("native_document_target_invalid")
        with path.open("xb") as stream:
            os_mod.chmod(path, 0o600)
            stream.write(source)
            artifact_owned = True
        progress.write_text("prepared")
        done("prepared")
        start("application_response")
        provider = (provider_factory or XlwingsExcelProvider)()
        if not provider.readiness()["ready"]:
            raise ValueError("native_excel_dependency_unavailable")
        driver = provider._xlwings
        if driver is None:
            raise ValueError("native_excel_dependency_unavailable")
        baseline = fac._excel_process_baseline()
        launch_attempted = True
        pid = fac._launch_excel_document_pid(path, baseline)
        if type(pid) is not int or pid in baseline:
            raise ValueError("native_excel_isolation_unverified")
        identity = _capture_excel_process_identity(pid)
        if identity is None:
            raise ValueError("native_excel_isolation_unverified")
        aliases = {str(path)}
        if str(path).startswith("/private/tmp/"):
            aliases.add("/tmp/" + str(path).removeprefix("/private/tmp/"))
        ready_deadline = time_mod.monotonic() + 10
        while True:
            try:
                candidate_app = driver.apps[pid]
                candidate_book = candidate_app.books[path.name]
                if len(candidate_app.books) != 1 or candidate_book.fullname not in aliases:
                    raise ValueError("native_excel_isolation_unverified")
            except KeyError as exc:
                if time_mod.monotonic() >= ready_deadline:
                    raise ValueError("native_excel_isolation_unverified") from exc
                time_mod.sleep(0.1)
                continue
            except Exception as exc:
                raise ValueError("native_excel_isolation_unverified") from exc
            app = candidate_app
            break
        owned_app = True
        reporter(identity)
        provider._app = app
        done("application_response")
        start("opened")
        book = candidate_book
        done("opened")
        start("read")
        provider.calculate_full(book)
        before = provider.read_cells(book, refs)
        formulas = {
            ref: book.sheets[ref.rsplit("!", 1)[0]].range(ref.rsplit("!", 1)[1]).formula
            for ref in refs
        }
        formulas = {
            ref: formula
            for ref, formula in formulas.items()
            if isinstance(formula, str) and formula.startswith("=")
        }
        done("read")
        start("written")
        for change in changes:
            value = change["value"]
            book.sheets[change["sheet"]].range(change["cell"]).value = (
                "'" + value if isinstance(value, str) else value
            )
        done("written")
        start("saved")
        provider.calculate_full(book)
        after = provider.read_cells(book, refs)
        provider.save(book)
        progress.write_text("saved")
        done("saved")
        start("closed")
        book.close()
        book = None
        done("closed")
        start("reopened")
        book = app.books.open(str(path), update_links=False, read_only=True)
        done("reopened")
        start("read_back")
        reopened = provider.read_cells(book, refs)
        preserved = all(
            book.sheets[ref.rsplit("!", 1)[0]].range(ref.rsplit("!", 1)[1]).formula == formula
            for ref, formula in formulas.items()
        )
        if reopened != after or not preserved:
            raise ValueError("native_excel_readback_failed")
        done("read_back")
        result = {
            "outcome": "available",
            "code": None,
            "output_file": path.name,
            "calculation_engine": "Microsoft Excel",
            "native_readback": {
                "before": before,
                "after": after,
                "reopened": reopened,
                "formula_preserved": preserved,
            },
        }
    except Exception as exc:  # noqa: BLE001 - normalize proprietary Excel/appscript errors.
        result = fac._permission_outcome(str(exc))
        if isinstance(exc, ValueError) and str(exc) in {
            "native_document_input_invalid",
            "native_workbook_external_content_unsupported",
            "native_document_target_invalid",
            "native_formula_edit_unsupported",
            "native_excel_dependency_unavailable",
            "native_excel_isolation_unverified",
            "native_excel_readback_failed",
        }:
            result["code"] = str(exc)
        log.warning(
            "native_excel_document_failed", code=result["code"], error_type=type(exc).__name__
        )
    finally:
        start("cleanup")
        try:
            if book is not None:
                book.close()
                progress.write_text("document_closed")
            if owned_app and app is not None:
                app.quit()
            cleanup = (
                "unverified"
                if launch_attempted and not owned_app and pid not in baseline
                else "confirmed" if artifact_owned else "not_created"
            )
            if artifact_owned and result["outcome"] != "available" and cleanup == "confirmed":
                path.unlink(missing_ok=True)
            done("cleanup")
        except Exception as exc:  # noqa: BLE001 - cleanup uses the same proprietary driver.
            cleanup = "unverified"
            result.update(outcome="failed", code="cleanup_failed")
            log.warning("native_excel_document_cleanup_failed", error_type=type(exc).__name__)
        result["diagnostics"] = fac._office_diagnostics(
            "excel", run_root, str(result["outcome"]), cleanup
        )
    return result
