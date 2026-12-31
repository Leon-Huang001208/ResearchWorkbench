"""Native macOS PowerPoint document read/modify verification worker."""

from __future__ import annotations

import json
import re
from pathlib import Path

from core.observability import get_logger

from ._facade import _facade

log = get_logger(__name__)


def _native_powerpoint_document(run_root: Path, document: dict) -> dict:
    """Edit bounded text shapes in a private copy through the installed app."""
    import zipfile
    from io import BytesIO

    from lxml import etree

    fac = _facade()
    os_mod = fac.os
    path = run_root / f"research-workbench-{run_root.name}.pptx"
    progress = run_root / "powerpoint-step.txt"
    payload_path = run_root / "powerpoint-operation.json"
    comparison_path = run_root / "powerpoint-comparison.json"
    cleanup = "not_created"
    result: dict[str, object] = {"outcome": "failed", "code": "native_document_input_invalid"}
    try:
        fac._record_office_phase("powerpoint", run_root, "prepared", "started")
        source = document.get("source")
        if not isinstance(source, bytes) or len(source) > 30 * 1024 * 1024:
            raise ValueError("invalid source")
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        ns = {
            "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
            "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
            "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        }
        targets: list[dict[str, str | int | bool | None]] = []
        changes = document.get("changes") or []
        if document.get("operation") not in {"read", "modify"} or len(changes) > 100:
            raise ValueError("invalid operation")
        with zipfile.ZipFile(BytesIO(source)) as package:
            entries = package.infolist()
            if (
                len(entries) > 1024
                or sum(e.file_size for e in entries) > 96 * 1024 * 1024
                or any(e.file_size > 32 * 1024 * 1024 or e.flag_bits & 1 for e in entries)
            ):
                raise ValueError("invalid package")
            for entry in entries:
                if any(
                    t in entry.filename.lower() for t in ("vbaproject", "activex", "embeddings")
                ):
                    raise ValueError("unsupported content")
                if entry.filename.endswith(".rels"):
                    root = etree.fromstring(package.read(entry.filename), parser)
                    if any(
                        n.get("TargetMode") == "External"
                        or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", n.get("Target", ""))
                        for n in root
                    ):
                        raise ValueError("unsupported relationship")
            presentation = etree.fromstring(package.read("ppt/presentation.xml"), parser)
            rels = etree.fromstring(package.read("ppt/_rels/presentation.xml.rels"), parser)
            mapping = {
                n.get("Id"): n.get("Target") for n in rels if n.get("Type", "").endswith("/slide")
            }
            slides = presentation.findall("p:sldIdLst/p:sldId", ns)
            if not 1 <= len(slides) <= 20:
                raise ValueError("slide count unsupported")
            addressed = set()
            for number, slide in enumerate(slides, 1):
                part = mapping.get(slide.get("{" + ns["r"] + "}id"))
                if not isinstance(part, str) or not re.fullmatch(r"slides/slide[0-9]+\.xml", part):
                    raise ValueError("invalid slide")
                root = etree.fromstring(package.read("ppt/" + part), parser)
                all_names = [node.get("name") for node in root.findall(".//p:cNvPr", ns)]
                if root.find("p:cSld/p:spTree/p:grpSp", ns) is not None:
                    raise ValueError("grouped targets unsupported")
                names = set()
                for shape in root.findall("p:cSld/p:spTree/p:sp", ns):
                    identity = shape.find("p:nvSpPr/p:cNvPr", ns)
                    if (
                        identity is None
                        or identity.get("name") in names
                        or all_names.count(identity.get("name")) != 1
                    ):
                        raise ValueError("shape identity unsupported")
                    name = identity.get("name")
                    names.add(name)
                    paragraphs = shape.findall("p:txBody/a:p", ns)
                    if not paragraphs:
                        continue
                    value = "\r".join(
                        "".join(n.text or "" for n in p.findall(".//a:t", ns)) for p in paragraphs
                    )
                    changed = False
                    for index, change in enumerate(changes):
                        if (
                            not isinstance(change, dict)
                            or set(change) != {"kind", "slide", "shape_id", "text"}
                            or change["kind"] != "shape_text"
                            or type(change["slide"]) is not int
                            or not isinstance(change["text"], str)
                            or len(change["text"]) > 4000
                        ):
                            raise ValueError("invalid change")
                        if change["slide"] == number and str(change["shape_id"]) == identity.get(
                            "id"
                        ):
                            if len(paragraphs) != 1 or len(paragraphs[0].findall("a:r", ns)) != 1:
                                raise ValueError("complex text editing unsupported")
                            value = change["text"].replace("\n", "\r")
                            addressed.add(index)
                            changed = True
                    if (
                        not isinstance(name, str)
                        or not name
                        or len(value) > 4000
                        or len(targets) >= 100
                    ):
                        raise ValueError("text target unsupported")
                    targets.append(
                        {
                            "slide": number,
                            "shape_id": identity.get("id"),
                            "shape_name": name,
                            "value": value,
                            "changed": changed,
                        }
                    )
            if len(addressed) != len(changes) or not targets:
                raise ValueError("target missing")
        for owned, raw in (
            (path, source),
            (payload_path, json.dumps({"targets": targets}, ensure_ascii=False).encode()),
            (progress, b"prepared"),
        ):
            with owned.open("xb") as stream:
                os_mod.chmod(owned, 0o600)
                stream.write(raw)
        cleanup = "unverified"
        fac._record_office_phase("powerpoint", run_root, "prepared", "completed")
        script = r"""use framework "Foundation"
use scripting additions
property rwbPhaseFile : ""
on run argv
set targetPath to item 1 of argv
set stepFile to item 2 of argv
set rwbPhaseFile to item 3 of argv
set rawData to current application's NSData's dataWithContentsOfFile:(item 4 of argv)
set payload to current application's NSJSONSerialization's JSONObjectWithData:rawData options:0 |error|:(missing value)
set targetRecords to payload's objectForKey:"targets"
set ownedPresentation to missing value
with timeout of 30 seconds
tell application "Microsoft PowerPoint"
try
my phase("application_response", "started", stepFile)
get version
my phase("application_response", "completed", stepFile)
my phase("opened", "started", stepFile)
do shell script "/usr/bin/open -b com.microsoft.Powerpoint " & quoted form of targetPath
repeat
try
set ownedPresentation to presentation (item 5 of argv)
exit repeat
on error
delay 0.25
end try
end repeat
my phase("opened", "completed", stepFile)
my phase("read", "started", stepFile)
repeat with recordIndex from 0 to ((targetRecords's |count|()) - 1)
set targetRecord to targetRecords's objectAtIndex:recordIndex
set pageNumber to (targetRecord's objectForKey:"slide") as integer
set shapeName to (targetRecord's objectForKey:"shape_name") as text
get content of text range of text frame of shape shapeName of slide pageNumber of ownedPresentation
end repeat
my phase("read", "completed", stepFile)
my phase("written", "started", stepFile)
repeat with recordIndex from 0 to ((targetRecords's |count|()) - 1)
set targetRecord to targetRecords's objectAtIndex:recordIndex
if (targetRecord's objectForKey:"changed") as boolean then
set pageNumber to (targetRecord's objectForKey:"slide") as integer
set shapeName to (targetRecord's objectForKey:"shape_name") as text
set expectedText to (targetRecord's objectForKey:"value") as text
set content of text range of text frame of shape shapeName of slide pageNumber of ownedPresentation to expectedText
set writtenText to content of text range of text frame of shape shapeName of slide pageNumber of ownedPresentation
if writtenText is not expectedText then error "native_document_write_failed" number -2701
end if
end repeat
my phase("written", "completed", stepFile)
my phase("saved", "started", stepFile)
save ownedPresentation
set ownedPresentation to presentation (item 5 of argv)
repeat until saved of ownedPresentation is true
delay 0.25
end repeat
set presentationSaved to saved of ownedPresentation
my phase("saved", "completed", stepFile)
my phase("closed", "started", stepFile)
close ownedPresentation
set ownedPresentation to missing value
my phase("closed", "completed", stepFile)
my phase("reopened", "started", stepFile)
do shell script "/usr/bin/open -b com.microsoft.Powerpoint " & quoted form of targetPath
repeat
try
set ownedPresentation to presentation (item 5 of argv)
exit repeat
on error
delay 0.25
end try
end repeat
my phase("reopened", "completed", stepFile)
my phase("read_back", "started", stepFile)
repeat with recordIndex from 0 to ((targetRecords's |count|()) - 1)
set targetRecord to targetRecords's objectAtIndex:recordIndex
set pageNumber to (targetRecord's objectForKey:"slide") as integer
set shapeName to (targetRecord's objectForKey:"shape_name") as text
set expectedText to (targetRecord's objectForKey:"value") as text
set actualText to content of text range of text frame of shape shapeName of slide pageNumber of ownedPresentation
if actualText is not expectedText then
set strippedText to actualText
repeat while (length of strippedText) > 0
if character -1 of strippedText is not return and character -1 of strippedText is not linefeed then exit repeat
if (length of strippedText) is 1 then
set strippedText to ""
exit repeat
end if
set strippedText to text 1 thru -2 of strippedText
end repeat
set trimmedEqual to strippedText is expectedText
set entry to "{\"slide\":" & pageNumber & ",\"actual_length\":" & (length of actualText) & ",\"expected_length\":" & (length of expectedText) & ",\"trimmed_equal\":" & trimmedEqual & ",\"saved_before_close\":" & presentationSaved & "}"
do shell script "/usr/bin/printf %s " & quoted form of entry & " > " & quoted form of (item 6 of argv)
error "native_document_readback_failed" number -2700
end if
end repeat
my phase("read_back", "completed", stepFile)
my phase("document_closed", "started", stepFile)
close ownedPresentation
set ownedPresentation to missing value
my phase("document_closed", "completed", stepFile)
on error errorMessage number errorNumber
if ownedPresentation is not missing value then
my phase("document_closed", "started", stepFile)
close ownedPresentation
set ownedPresentation to missing value
my phase("document_closed", "completed", stepFile)
end if
error "native_document_failed" number errorNumber
end try
end tell
end timeout
end run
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
            str(run_root / "powerpoint-phases.jsonl"),
            str(payload_path),
            path.name,
            str(comparison_path),
        )
        if progress.read_text() == "document_closed":
            cleanup = "confirmed"
        if result["outcome"] == "available" and cleanup == "confirmed":
            result.update(
                output_file=path.name,
                native_readback={
                    "targets_verified": len(targets),
                    "application": "Microsoft PowerPoint",
                },
                document={
                    "slides": [
                        {
                            "number": number,
                            "objects": [
                                {"id": t["shape_id"], "name": t["shape_name"], "text": t["value"]}
                                for t in targets
                                if t["slide"] == number
                            ],
                        }
                        for number in range(1, len(slides) + 1)
                    ]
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
        zipfile.BadZipFile,
        etree.XMLSyntaxError,
    ) as exc:
        result = {"outcome": "failed", "code": "native_document_input_invalid"}
        log.warning("native_powerpoint_document_failed", error_type=type(exc).__name__)
    if (
        comparison_path.is_file()
        and not comparison_path.is_symlink()
        and comparison_path.stat().st_size <= 1024
    ):
        comparison = json.loads(comparison_path.read_text())
        if (
            set(comparison)
            == {"slide", "actual_length", "expected_length", "trimmed_equal", "saved_before_close"}
            and all(
                type(comparison[k]) is int and 0 <= comparison[k] <= 4001
                for k in ("slide", "actual_length", "expected_length")
            )
            and type(comparison["trimmed_equal"]) is bool
            and type(comparison["saved_before_close"]) is bool
        ):
            result["code"] = "native_document_readback_failed"
            result["comparison"] = comparison
    diagnostics = fac._office_diagnostics("powerpoint", run_root, str(result["outcome"]), cleanup)
    native_number = result.get("native_error_number")
    if isinstance(native_number, int):
        diagnostics["native_error_number"] = native_number
    result["diagnostics"] = diagnostics
    return result
