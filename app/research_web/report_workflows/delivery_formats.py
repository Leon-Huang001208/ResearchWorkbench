"""Inspect Host-rendered weekly outputs without disclosing hidden material."""

from __future__ import annotations

import posixpath
import re
import zipfile
from io import BytesIO
from urllib.parse import unquote
from xml.etree import ElementTree

from core.observability import get_logger

from .models import WorkflowError

log = get_logger(__name__)


def _note_parts(package: zipfile.ZipFile, names: list[str]) -> set[str]:
    parts = set()
    for name in names:
        if name == "[Content_Types].xml":
            for declaration in ElementTree.fromstring(package.read(name)):
                if declaration.get("ContentType", "").lower().endswith(".notesslide+xml"):
                    if declaration.get("PartName"):
                        parts.add(unquote(declaration.get("PartName")).lstrip("/"))
                    elif extension := declaration.get("Extension"):
                        parts.update(
                            n for n in names if n.lower().endswith("." + extension.lower())
                        )
                    else:
                        raise ValueError("weekly notes declaration invalid")
        elif name.endswith(".rels"):
            for rel in ElementTree.fromstring(package.read(name)):
                if not rel.get("Type", "").endswith("/notesSlide"):
                    continue
                if rel.get("TargetMode", "").lower() == "external":
                    continue
                base = posixpath.dirname(posixpath.dirname(name))
                target = unquote(rel.get("Target", ""))
                parts.add(posixpath.normpath(posixpath.join(base, target)).lstrip("/"))
    if not parts.issubset(names):
        raise ValueError("weekly notes part missing")
    return parts


def office_review(raw: bytes, kind: str) -> list[dict]:
    """Called after weekly archive size validation. Locations never include cell contents."""
    findings = []
    with zipfile.ZipFile(BytesIO(raw)) as package:
        names = package.namelist()
        main = "xl/workbook.xml" if kind == "xlsx" else "ppt/presentation.xml"
        if main not in names or len(set(names)) != len(names):
            raise ValueError("weekly office package invalid")
        root = ElementTree.fromstring(package.read(main))
        if kind == "xlsx":
            sheets = root.findall(".//{*}sheet")
            if not sheets:
                raise ValueError("weekly workbook sheets missing")
            for number, sheet in enumerate(sheets, 1):
                if sheet.get("state", "visible") != "visible":
                    findings.append({"code": "hidden_sheet", "index": number})
            if (
                any(name.lower().startswith("xl/externallinks/") for name in names)
                or root.find(".//{*}externalReference") is not None
            ):
                findings.append({"code": "external_workbook"})
        note_parts = _note_parts(package, names) if kind == "pptx" else set()
        note_number = 0
        for name in names:
            if name.endswith(".rels"):
                relations = ElementTree.fromstring(package.read(name))
                if any(r.get("TargetMode", "").lower() == "external" for r in relations):
                    findings.append({"code": "external_relationship"})
            note = re.fullmatch(r"ppt/notesSlides/notesSlide([0-9]{1,6})\.xml", name)
            if kind == "pptx" and (note or name in note_parts):
                note_number += 1
                notes = ElementTree.fromstring(package.read(name))
                if any((t.text or "").strip() for t in notes.iterfind(".//{*}t")):
                    findings.append(
                        {"code": "speaker_notes", "index": int(note[1]) if note else note_number}
                    )
    if findings:
        log.info("weekly_delivery_attachment_review", file_format=kind, issue_count=len(findings))
    return findings[:32]


def html_body(raw: bytes, as_of: str) -> str:
    from lxml import etree, html

    try:
        page = html.document_fromstring(
            raw.decode("utf-8"), parser=html.HTMLParser(no_network=True)
        )
    except (etree.ParserError, ValueError) as exc:
        raise WorkflowError("HTML 文件无法核验", "weekly_html_invalid", 409) from exc
    for node in page.xpath(
        "//head|//script|//style|//template|//noscript|//*[@hidden or @aria-hidden='true' or @style]"
    ):
        if node.getparent() is not None:
            node.drop_tree()
    labels = page.xpath("//body/p[@class='meta']")
    if len(labels) != 1 or labels[0].text_content().strip() != f"数据截止时间：{as_of or '未提供'}":
        raise WorkflowError("HTML 数据截止时间与批准正文不一致", "weekly_html_cutoff_changed", 409)
    return page.body.text_content() if page.body is not None else ""


def pdf_body(raw: bytes, as_of: str) -> str:
    import pdfplumber

    parts = []
    try:
        with pdfplumber.open(BytesIO(raw)) as pdf:
            if not 0 < len(pdf.pages) <= 200:
                raise ValueError("weekly pdf page count")
            for number, page in enumerate(pdf.pages, 1):
                left, top, right, bottom = page.bbox
                text = page.extract_text() or ""
                if (
                    not text.strip()
                    or "\ufffd" in text
                    or "(cid:" in text
                    or any(
                        not char.get("fontname")
                        or char["x0"] < left - 1
                        or char["x1"] > right + 1
                        or char["top"] < top - 1
                        or char["bottom"] > bottom + 1
                        for char in page.chars
                    )
                ):
                    raise WorkflowError(
                        f"PDF 第 {number} 页文字缺失、字体异常或超出页面",
                        "weekly_pdf_layout_invalid",
                        409,
                    )
                parts.append(text)
                page.close()
    except WorkflowError:
        raise
    except Exception as exc:  # noqa: BLE001 - parser exceptions may contain private text.
        log.warning("weekly_delivery_pdf_invalid", error_type=type(exc).__name__)
        raise WorkflowError("PDF 文件无法核验", "weekly_pdf_invalid", 409) from None
    text = re.sub(r"\s+", "", "".join(parts))
    labels = [
        re.sub(r"\s+", "", line)
        for part in parts
        for line in part.splitlines()
        if line.strip().startswith("研究截止时间：")
    ]
    if as_of and labels != ["研究截止时间：" + re.sub(r"\s+", "", as_of)]:
        raise WorkflowError("PDF 研究截止时间与批准正文不一致", "weekly_pdf_cutoff_changed", 409)
    return text


def external_attachment_issue(binding: dict, item: dict) -> str | None:
    """Return a safe target-level reason. A clean scan cannot grant permission."""
    kind = item["name"].rsplit(".", 1)[-1].lower()
    if kind not in {"pptx", "xlsx"}:
        return None
    missing = f"{kind.upper()} 缺少当前文件的外发检查记录"
    reviews = binding.get("format_reviews")
    if not isinstance(reviews, list) or not all(isinstance(r, dict) for r in reviews):
        return missing
    matches = [
        r
        for r in reviews
        if r.get("name") == item["name"]
        and r.get("sha256") == item.get("sha256")
        and re.fullmatch("[0-9a-f]{64}", str(item.get("sha256")))
    ]
    if len(matches) != 1 or not isinstance(matches[0].get("findings"), list):
        return missing
    findings = matches[0]["findings"]
    if not findings:
        return None
    first = findings[0]
    if not isinstance(first, dict) or not isinstance(first.get("code"), str):
        return missing
    label = {
        "external_relationship": "外部链接",
        "external_workbook": "外部工作簿引用",
        "speaker_notes": "演讲者备注",
        "hidden_sheet": "隐藏工作表",
    }.get(first.get("code"), "待核验内容")
    index = first.get("index")
    location = f"（序号 {index}）" if isinstance(index, int) else ""
    return f"{kind.upper()} 含{label}{location}，请核验后重新生成外发件"
