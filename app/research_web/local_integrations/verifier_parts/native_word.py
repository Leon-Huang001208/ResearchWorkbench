"""Native macOS Word document generate/read/modify verification worker."""

from __future__ import annotations

import json
import re
from pathlib import Path

from core.observability import get_logger

from ._facade import _facade

log = get_logger(__name__)


def _native_word_document(run_root: Path, document: dict) -> dict:
    """Create/read/edit a bounded plain Word document through the installed app."""
    import zipfile
    from io import BytesIO

    from docx import Document
    from docx.oxml.ns import qn
    from lxml import etree

    fac = _facade()
    os_mod = fac.os
    path = run_root / f"research-workbench-{run_root.name}.docx"
    progress = run_root / "word-step.txt"
    payload_path = run_root / "word-operation.json"
    write_step_path = run_root / "word-write-step.txt"
    result: dict[str, object] = {"outcome": "failed", "code": "native_document_input_invalid"}
    cleanup = "not_created"
    try:
        fac._record_office_phase("word", run_root, "prepared", "started")
        operation = document.get("operation")
        if operation not in {"generate", "read", "modify"}:
            raise ValueError("operation unsupported")
        source = document.get("source")
        if operation == "generate":
            content = document.get("content") or {}
            if not isinstance(content, dict) or set(content) - {"title", "paragraphs", "tables"}:
                raise ValueError("content unsupported")
            if not isinstance(content.get("paragraphs", []), list):
                raise ValueError("paragraphs must be a list")
            paragraphs = [content.get("title", "")] + list(content.get("paragraphs", []))
            tables = content.get("tables", [])
            positions = list(range(1, len(paragraphs) + 1))
            verify_title_bold, title_bold = True, True
        else:
            if not isinstance(source, bytes) or len(source) > 30 * 1024 * 1024:
                raise ValueError("source invalid")
            with zipfile.ZipFile(BytesIO(source)) as package:
                entries = package.infolist()
                if (
                    len(entries) > 1024
                    or sum(e.file_size for e in entries) > 96 * 1024 * 1024
                    or any(e.file_size > 32 * 1024 * 1024 or e.flag_bits & 1 for e in entries)
                ):
                    raise ValueError("package invalid")
                parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
                for entry in entries:
                    if any(
                        t in entry.filename.lower() for t in ("vbaproject", "activex", "embeddings")
                    ):
                        raise ValueError("embedded content unsupported")
                    if entry.filename.endswith(".rels"):
                        root = etree.fromstring(package.read(entry.filename), parser)
                        if any(
                            n.get("TargetMode") == "External"
                            or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", n.get("Target", ""))
                            for n in root
                        ):
                            raise ValueError("external content unsupported")
            seed = Document(BytesIO(source))
            if (
                not seed.paragraphs
                or seed.paragraphs[0].style is None
                or seed.paragraphs[0].style.name != "Title"
            ):
                raise ValueError("plain title document required")
            if any(
                n.tag.rsplit("}", 1)[-1]
                in {"drawing", "pict", "fldChar", "fldSimple", "hyperlink", "ins", "del", "sdt"}
                for n in seed.element.iter()
            ):
                raise ValueError("complex document unsupported")
            paragraphs = [p.text for p in seed.paragraphs]
            title_flags = {run.bold for run in seed.paragraphs[0].runs}
            verify_title_bold = len(title_flags) == 1 and None not in title_flags
            title_bold = title_flags == {True}
            tables = [
                [[cell.text for cell in row.cells] for row in table.rows] for table in seed.tables
            ]
            positions = []
            paragraph_number = 1
            for node in seed.element.body:
                if node.tag == qn("w:p"):
                    positions.append(paragraph_number)
                    paragraph_number += 1
                elif node.tag == qn("w:tbl"):
                    # Word's paragraph collection also includes each table row end.
                    paragraph_number += sum(n.tag in {qn("w:p"), qn("w:tr")} for n in node.iter())
        if not 1 <= len(paragraphs) <= 100 or not isinstance(tables, list) or len(tables) > 1:
            raise ValueError("document bounds unsupported")
        for table in tables:
            if (
                not isinstance(table, list)
                or not 1 <= len(table) <= 20
                or not isinstance(table[0], list)
                or not 1 <= len(table[0]) <= 10
                or any(not isinstance(row, list) or len(row) != len(table[0]) for row in table)
            ):
                raise ValueError("table bounds unsupported")
        changes = document.get("changes") or []
        writes: list[dict[str, str | int]] = []
        if len(changes) > 100:
            raise ValueError("change count unsupported")
        for change in changes:
            if not isinstance(change, dict) or not isinstance(change.get("text"), str):
                raise TypeError("change invalid")
            if change.get("kind") == "paragraph" and set(change) == {"kind", "index", "text"}:
                index = change["index"]
                if type(index) is not int or not 0 <= index < len(paragraphs):
                    raise ValueError("paragraph invalid")
                if operation != "generate":
                    runs = seed.paragraphs[index].runs
                    formats = {
                        etree.tostring(run._r.rPr, method="c14n") if run._r.rPr is not None else b""
                        for run in runs
                    }
                    if len(formats) > 1:
                        raise ValueError("mixed target unsupported")
                writes.append(
                    {"kind": "paragraph", "position": positions[index], "text": change["text"]}
                )
                paragraphs[index] = change["text"]
            elif change.get("kind") == "table_cell" and set(change) == {
                "kind",
                "table",
                "row",
                "column",
                "text",
            }:
                t, r, c = (change[k] for k in ("table", "row", "column"))
                if (
                    any(type(v) is not int or v < 0 for v in (t, r, c))
                    or t >= len(tables)
                    or r >= len(tables[t])
                    or c >= len(tables[t][r])
                ):
                    raise ValueError("cell invalid")
                if operation != "generate":
                    cell = seed.tables[t].cell(r, c)
                    if (
                        len(cell.paragraphs) != 1
                        or cell.tables
                        or cell._tc.find(".//" + qn("w:vMerge")) is not None
                        or cell._tc.find(".//" + qn("w:gridSpan")) is not None
                    ):
                        raise ValueError("complex cell target unsupported")
                    runs = cell.paragraphs[0].runs
                    formats = {
                        etree.tostring(run._r.rPr, method="c14n") if run._r.rPr is not None else b""
                        for run in runs
                    }
                    if len(formats) > 1:
                        raise ValueError("mixed cell target unsupported")
                writes.append(
                    {
                        "kind": "cell",
                        "table": t + 1,
                        "row": r + 1,
                        "column": c + 1,
                        "text": change["text"],
                    }
                )
                tables[t][r][c] = change["text"]
            else:
                raise ValueError("change unsupported")
        texts = paragraphs + [cell for table in tables for row in table for cell in row]
        if any(
            not isinstance(text, str)
            or len(text) > 4000
            or any(character in text for character in "\r\n\t\0")
            for text in texts
        ):
            raise ValueError("plain single-line text required")
        body = "\r".join(paragraphs) + "\r"
        table_text = "\r".join("\t".join(row) for row in tables[0]) if tables else ""
        payload = {
            "writes": writes,
            "verify_title_bold": verify_title_bold,
            "title_bold": title_bold,
            "operation": operation,
            "paragraphs": paragraphs,
            "positions": positions,
            "tables": tables,
            "body": body,
            "table_text": table_text,
            "table_start": len(body.encode("utf-16-le")) // 2,
            "table_end": len((body + table_text).encode("utf-16-le")) // 2,
        }
        if operation != "generate":
            if not isinstance(source, bytes):
                raise ValueError("source invalid")
            with path.open("xb") as stream:
                os_mod.chmod(path, 0o600)
                stream.write(source)
        else:
            # Empty transport only: Word closes it before making the real new document.
            # The normal file-open handoff delegates access to this one owned destination.
            with path.open("xb") as stream:
                os_mod.chmod(path, 0o600)
                Document().save(stream)
        for owned, raw in (
            (payload_path, json.dumps(payload, ensure_ascii=False).encode()),
            (progress, b"prepared"),
        ):
            with owned.open("xb") as stream:
                os_mod.chmod(owned, 0o600)
                stream.write(raw)
        fac._record_office_phase("word", run_root, "prepared", "completed")
        cleanup = "unverified"
        script = r"""use framework "Foundation"
use scripting additions
property rwbPhaseFile : ""
on run argv
set targetPath to item 1 of argv
set stepFile to item 2 of argv
set rwbPhaseFile to item 3 of argv
set rawData to current application's NSData's dataWithContentsOfFile:(item 4 of argv)
set payload to current application's NSJSONSerialization's JSONObjectWithData:rawData options:0 |error|:(missing value)
set operationName to (payload's objectForKey:"operation") as text
set paragraphValues to payload's objectForKey:"paragraphs"
set paragraphPositions to payload's objectForKey:"positions"
set tableValues to payload's objectForKey:"tables"
set writeRecords to payload's objectForKey:"writes"
set targetHFSPath to (POSIX file targetPath) as text
set taskName to item 5 of argv
set ownedDocument to missing value
with timeout of 30 seconds
tell application "Microsoft Word"
try
my phase("application_response", "started", stepFile)
get version
my phase("application_response", "completed", stepFile)
my phase("opened", "started", stepFile)
set ownedDocument to my openWordTask(targetPath, taskName, targetHFSPath)
my phase("opened", "completed", stepFile)
if operationName is "generate" then
close ownedDocument saving no
set ownedDocument to missing value
my phase("created", "started", stepFile)
set ownedDocument to make new document
my phase("created", "completed", stepFile)
end if
my phase("read", "started", stepFile)
get content of text object of ownedDocument
my phase("read", "completed", stepFile)
my phase("written", "started", stepFile)
if operationName is "generate" then
set bodyText to (payload's objectForKey:"body") as text
set tableText to (payload's objectForKey:"table_text") as text
set content of text object of ownedDocument to bodyText & return
do shell script "/usr/bin/printf %s content > " & quoted form of (item 6 of argv)
if (tableValues's |count|()) > 0 then
set rowValues to tableValues's objectAtIndex:0
set columnValues to rowValues's objectAtIndex:0
set rowCount to (rowValues's |count|()) as integer
set columnCount to (columnValues's |count|()) as integer
set tableStart to (payload's objectForKey:"table_start") as integer
set tableEnd to (payload's objectForKey:"table_end") as integer
set tableRange to create range ownedDocument start tableStart end tableStart
do shell script "/usr/bin/printf %s range > " & quoted form of (item 6 of argv)
set createdTable to make new table at ownedDocument with properties {text object:tableRange, number of rows:rowCount, number of columns:columnCount}
repeat with rowIndex from 0 to (rowCount - 1)
set columnValues to rowValues's objectAtIndex:rowIndex
repeat with columnIndex from 0 to (columnCount - 1)
set targetCell to get cell from table createdTable row (rowIndex + 1) column (columnIndex + 1)
set content of text object of targetCell to (columnValues's objectAtIndex:columnIndex) as text
end repeat
end repeat
do shell script "/usr/bin/printf %s table > " & quoted form of (item 6 of argv)
end if
else if operationName is "modify" then
repeat with writeIndex from 0 to ((writeRecords's |count|()) - 1)
set writeRecord to writeRecords's objectAtIndex:writeIndex
set expectedText to (writeRecord's objectForKey:"text") as text
if ((writeRecord's objectForKey:"kind") as text) is "paragraph" then
set paragraphNumber to (writeRecord's objectForKey:"position") as integer
set paragraphRange to text object of paragraph paragraphNumber of ownedDocument
set startPosition to get start of content of paragraphRange
set endPosition to get end of content of paragraphRange
if endPosition is not greater than startPosition then error "native_document_range_invalid" number -2700
set replacementRange to create range ownedDocument start startPosition end (endPosition - 1)
set content of replacementRange to expectedText
else
set tableNumber to (writeRecord's objectForKey:"table") as integer
set rowNumber to (writeRecord's objectForKey:"row") as integer
set columnNumber to (writeRecord's objectForKey:"column") as integer
set targetTable to table tableNumber of ownedDocument
set targetCell to get cell from table targetTable row rowNumber column columnNumber
set content of text object of targetCell to expectedText
end if
end repeat
end if
if operationName is "generate" then
set style of text object of paragraph 1 of ownedDocument to style title
set bold of text object of paragraph 1 of ownedDocument to true
do shell script "/usr/bin/printf %s style > " & quoted form of (item 6 of argv)
end if
my phase("written", "completed", stepFile)
my phase("saved", "started", stepFile)
if operationName is "generate" then
save as ownedDocument file name targetHFSPath file format format document
else if operationName is "modify" then
save ownedDocument
end if
set ownedDocument to document taskName
my phase("saved", "completed", stepFile)
my phase("closed", "started", stepFile)
close ownedDocument saving no
set ownedDocument to missing value
my phase("closed", "completed", stepFile)
my phase("reopened", "started", stepFile)
set ownedDocument to my openWordTask(targetPath, taskName, targetHFSPath)
my phase("reopened", "completed", stepFile)
my phase("read_back", "started", stepFile)
repeat with indexNumber from 0 to ((paragraphValues's |count|()) - 1)
set paragraphNumber to (paragraphPositions's objectAtIndex:indexNumber) as integer
set expectedText to (paragraphValues's objectAtIndex:indexNumber) as text
set actualText to my plainText(content of text object of paragraph paragraphNumber of ownedDocument)
if actualText is not expectedText then error "native_document_readback_failed" number -2700
end repeat
repeat with tableIndex from 0 to ((tableValues's |count|()) - 1)
set rowValues to tableValues's objectAtIndex:tableIndex
repeat with rowIndex from 0 to ((rowValues's |count|()) - 1)
set columnValues to rowValues's objectAtIndex:rowIndex
repeat with columnIndex from 0 to ((columnValues's |count|()) - 1)
set targetTable to table (tableIndex + 1) of ownedDocument
set targetCell to get cell from table targetTable row (rowIndex + 1) column (columnIndex + 1)
set actualText to my plainText(content of text object of targetCell)
if actualText is not ((columnValues's objectAtIndex:columnIndex) as text) then error "native_document_readback_failed" number -2700
end repeat
end repeat
end repeat
set actualTitleStyle to get style of paragraph 1 of ownedDocument
set expectedTitleStyle to get Word style style title of ownedDocument
set actualTitleName to get name local of actualTitleStyle
set expectedTitleName to get name local of expectedTitleStyle
set actualTitleBuiltIn to get built in of actualTitleStyle
if not (my titleStyleMatches(actualTitleName, expectedTitleName, actualTitleBuiltIn)) then error "native_document_style_failed" number -2700
if (payload's objectForKey:"verify_title_bold") as boolean then
set expectedBold to (payload's objectForKey:"title_bold") as boolean
if bold of text object of paragraph 1 of ownedDocument is not expectedBold then error "native_document_style_failed" number -2700
end if
my phase("read_back", "completed", stepFile)
my phase("document_closed", "started", stepFile)
close ownedDocument saving no
set ownedDocument to missing value
my phase("document_closed", "completed", stepFile)
on error errorMessage number errorNumber
if ownedDocument is not missing value then
my phase("document_closed", "started", stepFile)
close ownedDocument saving no
set ownedDocument to missing value
my phase("document_closed", "completed", stepFile)
end if
error "native_document_failed" number errorNumber
end try
end tell
end timeout
end run
on titleStyleMatches(actualTitleName, expectedTitleName, actualTitleBuiltIn)
considering case
if actualTitleName is not expectedTitleName or actualTitleBuiltIn is not true then return false
return true
end considering
end titleStyleMatches
on openWordTask(targetPath, taskName, expectedHFS)
do shell script "/usr/bin/open -b com.microsoft.Word " & quoted form of targetPath
repeat
try
tell application "Microsoft Word"
set candidateDocument to document taskName
set candidateFullName to get full name of candidateDocument
set candidateSaved to get saved of candidateDocument
end tell
exit repeat
on error errorMessage number errorNumber
if errorNumber is not -1728 and errorNumber is not -1708 then error "native_document_open_failed" number errorNumber
delay 0.25
end try
end repeat
considering case
if candidateFullName is not expectedHFS or candidateSaved is not true then error "native_document_identity_mismatch" number -2700
end considering
return candidateDocument
end openWordTask
on plainText(rawText)
repeat while (length of rawText) > 0
if character -1 of rawText is not return and character -1 of rawText is not (ASCII character 7) then exit repeat
if (length of rawText) is 1 then return ""
set rawText to text 1 thru -2 of rawText
end repeat
return rawText
end plainText
on phase(stageName, phaseName, stepFile)
set stamp to do shell script "/bin/date +%s"
set entry to "{\"stage\":\"" & stageName & "\",\"phase\":\"" & phaseName & "\",\"at\":" & stamp & "}"
do shell script "/usr/bin/printf '%s\n' " & quoted form of entry & " >> " & quoted form of rwbPhaseFile
if phaseName is "completed" then do shell script "/usr/bin/printf %s " & quoted form of stageName & " > " & quoted form of stepFile
end phase"""
        result = fac._run_osascript(
            script,
            str(path),
            str(progress),
            str(run_root / "word-phases.jsonl"),
            str(payload_path),
            path.name,
            str(write_step_path),
        )
        if progress.read_text() == "document_closed":
            cleanup = "confirmed"
        if result["outcome"] == "available" and cleanup == "confirmed":
            result.update(
                output_file=path.name,
                document={"paragraphs": [{"text": text} for text in paragraphs], "tables": tables},
                native_readback={
                    "application": "Microsoft Word",
                    "paragraphs_verified": len(paragraphs),
                    "tables_verified": len(tables),
                    "title_style_and_bold": verify_title_bold and title_bold,
                },
            )
        elif result["outcome"] == "available":
            result.update(outcome="failed", code="verification_trace_incomplete")
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        zipfile.BadZipFile,
        etree.XMLSyntaxError,
    ) as exc:
        result = {"outcome": "failed", "code": "native_document_input_invalid"}
        log.warning("native_word_document_failed", error_type=type(exc).__name__)
    diagnostics = fac._office_diagnostics("word", run_root, str(result["outcome"]), cleanup)
    native_number = result.get("native_error_number")
    if isinstance(native_number, int):
        diagnostics["native_error_number"] = native_number
    result["diagnostics"] = diagnostics
    if (
        write_step_path.is_file()
        and not write_step_path.is_symlink()
        and write_step_path.stat().st_size <= 16
    ):
        write_step = write_step_path.read_text().strip()
        if write_step in {"content", "range", "table", "style"}:
            result["comparison"] = {"last_write_step": write_step}
    return result
