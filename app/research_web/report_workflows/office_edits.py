"""Edit individual Office objects without re-rendering the rest of the package."""

from __future__ import annotations

import io
import math
import re
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote
from zipfile import BadZipFile, ZipFile

from lxml import etree
from openpyxl.utils.cell import get_column_letter, range_boundaries

from core.observability import get_logger

from .models import WorkflowError
from .weekly_workbooks import C, M, R, _parts, _set, _sheets, _xml

log = get_logger(__name__)
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS = {"c": C, "m": M, "a": A, "p": P, "w": W}
OFFICE = {".docx": "word/document.xml", ".pptx": "ppt/presentation.xml", ".xlsx": "xl/workbook.xml"}
MARKDOWN_SUFFIXES = {".md", ".markdown"}
EDITABLE_SUFFIXES = set(OFFICE) | MARKDOWN_SUFFIXES


def _number(value: str) -> str:
    try:
        if math.isfinite(float(value)) and re.fullmatch(
            r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?", value
        ):
            return value
    except ValueError:
        pass
    raise WorkflowError("请输入有效数字", "invalid_report_number")


def _coordinates(reference: str) -> tuple[str, list[str]]:
    sheet, _, area = reference.rpartition("!")
    if not sheet or not re.fullmatch(r"\$?[A-Z]{1,3}\$?\d{1,7}(:\$?[A-Z]{1,3}\$?\d{1,7})?", area):
        return "", []
    col, row, end_col, end_row = range_boundaries(area)
    if (col != end_col and row != end_row) or max(end_row - row, end_col - col) > 50000:
        return "", []
    return sheet.strip("'").replace("''", "'"), [
        f"{get_column_letter(x)}{y}"
        for y in range(row, end_row + 1)
        for x in range(col, end_col + 1)
    ]


class OfficeDocument:
    def __init__(self, name: str, raw: bytes):
        self.name = Path(name).name
        self.suffix = Path(name).suffix.lower()
        self.defined_names: dict[tuple[str, str], str] = {}
        self.chart_books: dict[str, str] = {}
        self.items: dict[str, dict] = {}
        self.nodes: dict[str, tuple] = {}
        self.roots: dict[str, etree._Element] = {}
        self.dirty: set[str] = set()
        self.cells: dict[tuple[str, str], str] = {}
        self.chart_anchors: dict[str, str] = {}
        self.has_formulas = False
        self.headers: list[str] = []
        self.footers: list[str] = []
        self._is_markdown = self.suffix in MARKDOWN_SUFFIXES
        self._md_blocks: list[dict[str, Any]] = []
        if self._is_markdown:
            self._markdown(raw)
            return
        try:
            self.infos, self.parts = _parts(raw)
            if self.suffix not in OFFICE or OFFICE[self.suffix] not in self.parts:
                raise WorkflowError("文件类型与原稿不一致", "office_type_mismatch")
            _xml(self.parts[OFFICE[self.suffix]])
            if self.suffix == ".xlsx":
                self._workbook()
            else:
                self._pages()
                if self.suffix == ".docx":
                    self._headers_footers()
            self._charts()
        except WorkflowError:
            raise
        except (
            BadZipFile,
            KeyError,
            IndexError,
            ValueError,
            TypeError,
            RuntimeError,
            etree.XMLSyntaxError,
            OSError,
            OverflowError,
            AttributeError,
        ) as exc:
            log.warning("report_office_invalid", error_type=type(exc).__name__)
            raise WorkflowError("无法解析 Office 文件，请检查原件", "office_invalid") from exc

    def _add(self, key, part, node, group, label, value, kind, **extra):
        if len(self.items) >= 150000:
            raise WorkflowError("文件对象过多，请在本机 Office 编辑", "office_object_limit")
        self.items[key] = dict(id=key, group=group, label=label, value=value, kind=kind, **extra)
        self.nodes[key] = part, node

    def _markdown(self, raw: bytes) -> None:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        chunks = re.split(r"\n{2,}", text.strip()) if text.strip() else []
        if not chunks:
            chunks = [""]
        current_group = Path(self.name).stem or "正文"
        para_idx = 0
        for idx, chunk in enumerate(chunks):
            stripped = chunk.strip()
            heading_match = re.match(r"^(#{1,6})\s+(.+)$", stripped, flags=re.DOTALL)
            if heading_match and "\n" not in stripped:
                level = len(heading_match.group(1))
                prefix = heading_match.group(1) + " "
                body_text = heading_match.group(2).strip()
                if level <= 2 and body_text:
                    current_group = body_text[:48]
                size = {1: 20.0, 2: 16.0, 3: 14.0}.get(level, 13.0)
                block = {"prefix": prefix, "value": body_text, "bold": True, "size": size}
                self._md_blocks.append(block)
                self._add(
                    f"md:b:{idx}",
                    "markdown",
                    idx,
                    current_group,
                    f"标题 H{level}",
                    body_text,
                    "text",
                    bold=True,
                    size=size,
                    align="left",
                )
            else:
                para_idx += 1
                block = {"prefix": "", "value": chunk, "bold": False, "size": 11.5}
                self._md_blocks.append(block)
                self._add(
                    f"md:b:{idx}",
                    "markdown",
                    idx,
                    current_group,
                    f"第 {para_idx} 段",
                    chunk,
                    "text",
                    bold=False,
                    size=11.5,
                    align="left",
                )

    def _workbook(self):
        workbook, sheets = _sheets(self.parts)
        sheet_names = list(sheets)
        self.sheet_names = {name.casefold() for name in sheets}
        for entry in workbook.findall("m:definedNames/m:definedName", NS):
            scope = entry.get("localSheetId")
            sheet_name = sheet_names[int(scope)] if scope is not None else ""
            key = sheet_name.casefold(), entry.get("name", "").casefold()
            self.defined_names[key] = entry.text or ""
        strings = []
        if "xl/sharedStrings.xml" in self.parts:
            strings = ["".join(n.itertext()) for n in _xml(self.parts["xl/sharedStrings.xml"])]
        for sheet, (part, root) in sheets.items():
            self.roots[part] = root
            for cell in root.iter(f"{{{M}}}c"):
                coord = cell.get("r", "")
                if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}", coord):
                    continue
                value = cell.findtext("m:v", namespaces=NS)
                formula = cell.find("m:f", NS)
                cell_type = cell.get("t", "n")
                if cell_type == "inlineStr":
                    value = "".join(cell.find("m:is", NS).itertext())
                if cell_type == "s" and value:
                    value = strings[int(value)]
                if value is None and formula is None:
                    continue
                kind = "number" if cell_type == "n" else "string"
                if formula is not None:
                    self.has_formulas = True
                    kind = "formula"
                elif cell_type in ("b", "e", "d"):
                    kind = "readonly"
                key = f"{part}:{coord}"
                self.cells[sheet, coord] = key
                self._add(
                    key,
                    part,
                    cell,
                    sheet,
                    coord,
                    value or "",
                    kind,
                    formula=formula.text if formula is not None else None,
                )

    def _pages(self):
        word = self.suffix == ".docx"
        if word:
            parts = ["word/document.xml"]
        else:
            rels = _xml(self.parts["ppt/_rels/presentation.xml.rels"])
            targets = {
                r.get("Id"): r.get("Target", "").lstrip("/").removeprefix("ppt/") for r in rels
            }
            slides = _xml(self.parts["ppt/presentation.xml"]).findall("p:sldIdLst/p:sldId", NS)
            parts = ["ppt/" + targets[s.get(f"{{{R}}}id")] for s in slides]
        ns = W if word else A
        for page, part in enumerate(parts, 1):
            root = self.roots[part] = _xml(self.parts[part])
            group = "正文" if word else f"第 {page} 页"
            table_meta_by_p: dict[Any, dict[str, Any]] = {}
            rid_to_chart_part: dict[str, str] = {}
            if word:
                rels_part = "word/_rels/document.xml.rels"
                if rels_part in self.parts:
                    for rel in _xml(self.parts[rels_part]):
                        rid = rel.get("Id") or ""
                        target = (rel.get("Target") or "").replace("\\", "/").lstrip("/")
                        if rid and "charts/chart" in target:
                            chart_part = target if target.startswith("word/") else f"word/{target}"
                            rid_to_chart_part[rid] = chart_part
                for tbl_idx, tbl in enumerate(root.iter(f"{{{W}}}tbl")):
                    for row_idx, tr in enumerate(tbl.findall(f"./{{{W}}}tr")):
                        for col_idx, tc in enumerate(tr.findall(f"./{{{W}}}tc")):
                            for cell_p in tc.iter(f"{{{W}}}p"):
                                table_meta_by_p[cell_p] = {
                                    "table_id": f"tbl-{tbl_idx}",
                                    "table_row": row_idx,
                                    "table_col": col_idx,
                                }
            last_text_id = ""
            for i, paragraph in enumerate(root.iter(f"{{{ns}}}p"), 1):
                nodes = paragraph.findall(f"./{{{ns}}}r/{{{ns}}}t")
                value = "".join(n.text or "" for n in nodes)
                emitted_id = ""
                if nodes:
                    style = paragraph.find("w:pPr/w:pStyle", NS)
                    if style is not None and re.match(
                        r"^(heading|标题|[1-3]$)", style.get(f"{{{W}}}val", ""), re.IGNORECASE
                    ):
                        group = value[:60]
                    emitted_id = f"{part}:p{i}"
                    self._add(
                        emitted_id,
                        part,
                        paragraph,
                        group,
                        f"段落 {i}",
                        value,
                        "text",
                        **self._style(paragraph),
                        **table_meta_by_p.get(paragraph, {}),
                    )
                    if value.strip():
                        last_text_id = emitted_id
                if word and rid_to_chart_part:
                    for chart_el in paragraph.iter(f"{{{C}}}chart"):
                        rid = chart_el.get(f"{{{R}}}id") or ""
                        chart_part = rid_to_chart_part.get(rid)
                        if chart_part and chart_part not in self.chart_anchors:
                            self.chart_anchors[chart_part] = emitted_id or last_text_id
            for frame in root.iter(f"{{{P}}}graphicFrame"):
                transform = frame.find("p:xfrm", NS)
                if transform is None:
                    continue
                shape_id = frame.find("p:nvGraphicFramePr/p:cNvPr", NS).get("id")
                for key, attr, label in (
                    ("off", "x", "左"),
                    ("off", "y", "上"),
                    ("ext", "cx", "宽"),
                    ("ext", "cy", "高"),
                ):
                    node = transform.find(f"a:{key}", NS)
                    if node is not None:
                        self._add(
                            f"{part}:shape{shape_id}:{attr}",
                            part,
                            node,
                            group,
                            f"对象 {shape_id} · {label} (cm)",
                            str(round(int(node.get(attr)) / 360000, 4)),
                            "position",
                            attr=attr,
                        )

    def _headers_footers(self) -> None:
        """Read-only extraction of Word header/footer visible paragraph text."""
        header_seen: set[str] = set()
        footer_seen: set[str] = set()
        matched: list[tuple[str, int, str]] = []
        for part in self.parts:
            match = re.fullmatch(r"word/(header|footer)(\d*)\.xml", part)
            if not match:
                continue
            order = int(match.group(2)) if match.group(2) else 0
            matched.append((match.group(1), order, part))
        matched.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
        for kind, _order, part in matched:
            try:
                root = _xml(self.parts[part])
            except (etree.XMLSyntaxError, ValueError, TypeError) as exc:
                log.debug(
                    "report_office_header_footer_skip",
                    part_name=part,
                    error_type=type(exc).__name__,
                )
                continue
            target = self.headers if kind == "header" else self.footers
            seen = header_seen if kind == "header" else footer_seen
            for paragraph in root.iter(f"{{{W}}}p"):
                chunks: list[str] = []
                for elem in paragraph.iter():
                    tag = elem.tag
                    if tag == f"{{{W}}}t" and elem.text:
                        chunks.append(elem.text)
                    elif tag in (f"{{{W}}}tab", f"{{{W}}}br", f"{{{W}}}cr"):
                        chunks.append(" ")
                text = re.sub(r"\s+", " ", "".join(chunks)).strip()
                if text and text not in seen:
                    seen.add(text)
                    target.append(text)

    @staticmethod
    def _style(paragraph):
        if etree.QName(paragraph).namespace == W:
            align = paragraph.find("w:pPr/w:jc", NS)
            alignment = align.get(f"{{{W}}}val") if align is not None else None
            runs = paragraph.findall("w:r", NS)
            flags = [r.find("w:rPr/w:b", NS) for r in runs]
            sizes = [r.find("w:rPr/w:sz", NS) for r in runs]
            points = {float(t.get(f"{{{W}}}val")) / 2 if t is not None else None for t in sizes}
            space = paragraph.find("w:pPr/w:spacing", NS)
            after = space.get(f"{{{W}}}after") if space is not None else None
            values = [f.get(f"{{{W}}}val", "1") if f is not None else None for f in flags]
        else:
            props = paragraph.find("a:pPr", NS)
            alignment = {"l": "left", "ctr": "center", "r": "right"}.get(
                props.get("algn") if props is not None else None
            )
            flags = [r.find("a:rPr", NS) for r in paragraph.findall("a:r", NS)]
            points = {
                float(t.get("sz")) / 100 if t is not None and t.get("sz") else None for t in flags
            }
            after = None
            values = [f.get("b") if f is not None else None for f in flags]
        bold = {None if v is None else v not in {"false", "0", "off"} for v in values}
        return {
            "bold": bold.pop() if len(bold) == 1 else None,
            "align": alignment,
            "size": points.pop() if len(points) == 1 else None,
            "after": int(after) / 20 if after and after.isdigit() else None,
        }

    def _chart_book(self, part: str, external) -> str:
        path = PurePosixPath(part)
        rels = str(path.parent / "_rels" / (path.name + ".rels"))
        if rels not in self.parts:
            return ""
        ref = external.get(f"{{{R}}}id")
        for rel in _xml(self.parts[rels]):
            if rel.get("Id") == ref and rel.get("TargetMode") == "External":
                # Expose only the filename. Never open or follow external links.
                target = unquote(rel.get("Target", "")).replace("\\", "/")
                return target.rsplit("/", 1)[-1]
        return ""

    def _charts(self):
        for part in sorted(self.parts):
            match = re.fullmatch(r"(?:word|ppt|xl)/charts/chart(\d+)\.xml", part)
            if not match:
                continue
            root = self.roots[part] = _xml(self.parts[part])
            external = root.find("c:externalData", NS)
            book = ""
            if external is not None:
                # Empty means embedded or unresolved. Neither may bind to a local upload.
                book = self._chart_book(part, external)
                self.chart_books[part] = book
            group = f"图表 {match[1]}"
            anchor_meta = (
                {"anchor_after": self.chart_anchors[part]} if self.chart_anchors.get(part) else {}
            )
            for i, paragraph in enumerate(root.iter(f"{{{A}}}p")):
                value = "".join(n.text or "" for n in paragraph.findall("a:r/a:t", NS))
                if value:
                    self._add(
                        f"{part}:p{i}",
                        part,
                        paragraph,
                        group,
                        "图表文字",
                        value,
                        "text",
                        **self._style(paragraph),
                        **anchor_meta,
                    )
            for i, series in enumerate(root.iter(f"{{{C}}}ser"), 1):
                for field, label in (
                    ("tx", "图例"),
                    ("val", "数值"),
                    ("yVal", "Y"),
                    ("xVal", "X"),
                    ("cat", "分类"),
                ):
                    source = series.find(f"c:{field}", NS)
                    if source is None:
                        continue
                    literal = source.find("c:v", NS)
                    if field == "tx" and literal is not None:
                        self._add(
                            f"{part}:s{i}:tx:literal",
                            part,
                            literal,
                            group,
                            f"系列 {i} · 图例",
                            literal.text or "",
                            "chart_text",
                            **anchor_meta,
                        )
                    formula = source.findtext(".//c:f", default="", namespaces=NS)
                    sheet, coords = _coordinates(formula)
                    for point in source.findall(".//c:pt", NS):
                        idx = int(point.get("idx"))
                        node = point.find("c:v", NS)
                        if node is None:
                            continue
                        coord = coords[idx] if 0 <= idx < len(coords) else ""
                        numeric = (
                            source.find("c:numRef", NS) is not None
                            or source.find("c:numLit", NS) is not None
                        )
                        kind = "chart_number" if numeric else "chart_text"
                        self._add(
                            f"{part}:s{i}:{field}:{idx}",
                            part,
                            node,
                            group,
                            f"系列 {i} · {label} {idx+1}",
                            node.text or "",
                            kind,
                            source=f"{book} · {formula}" if book and formula else formula,
                            named_ref=formula if not coords else "",
                            point_index=idx,
                            sheet=sheet,
                            coord=coord,
                            **anchor_meta,
                        )

    def change(
        self,
        key: str,
        value: str,
        bold: bool | None = None,
        align: str | None = None,
        size: float | None = None,
        after: float | None = None,
    ):
        if key not in self.items:
            raise WorkflowError("原稿对象已变化，请重新核对", "office_object_missing", 409)
        item = self.items[key]
        kind = item["kind"]
        part, node = self.nodes[key]
        if kind in ("formula", "readonly"):
            raise WorkflowError("请在 Excel 中调整公式或特殊单元格", "office_cell_readonly")
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value):
            raise WorkflowError("内容包含非法控制字符", "office_value_invalid")
        if self._is_markdown:
            block_idx = int(node)
            self._md_blocks[block_idx]["value"] = value
            if bold is not None:
                self._md_blocks[block_idx]["bold"] = bool(bold)
                item["bold"] = bool(bold)
            if size is not None:
                self._md_blocks[block_idx]["size"] = float(size)
                item["size"] = float(size)
            if align:
                item["align"] = align
            item["value"] = value
            self.dirty.add(part)
            return
        if kind == "text":
            self._paragraph(node, value, bold, align, size, after)
            item.update(self._style(node))
        elif kind == "position":
            size = float(_number(value))
            if not -200 <= size <= 200 or (item["attr"].startswith("c") and size <= 0):
                raise WorkflowError("位置或尺寸超出范围", "office_position_invalid")
            node.set(item["attr"], str(round(size * 360000)))
        elif kind.startswith("chart_"):
            node.text = _number(value) if kind == "chart_number" else value
        elif kind == "number":
            node.find("m:v", NS).text = _number(value)
        else:
            _set(self.roots[part], item["label"], value)
        item["value"] = value
        self.dirty.add(part)

    @staticmethod
    def _paragraph(paragraph, value, bold, align, size, after):
        ns = etree.QName(paragraph).namespace
        word = ns == W
        runs = paragraph.findall(f"{{{ns}}}r")
        texts = paragraph.findall(f"{{{ns}}}r/{{{ns}}}t")
        remaining = value
        for t in texts:
            length = len(t.text or "") if t is not texts[-1] else len(remaining)
            t.text, remaining = remaining[:length], remaining[length:]
            if word and t.text.strip() != t.text:
                t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        if bold is not None or size is not None:
            for run in runs:
                props = run.find(f"{{{ns}}}rPr")
                if props is None:
                    props = etree.Element(f"{{{ns}}}rPr")
                    run.insert(0, props)
                if size is not None:
                    if word:
                        sz = props.find("w:sz", NS)
                        if sz is None:
                            sz = etree.SubElement(props, f"{{{W}}}sz")
                        sz.set(f"{{{W}}}val", str(round(size * 2)))
                    else:
                        props.set("sz", str(round(size * 100)))
                if bold is None:
                    continue
                if word:
                    flag = props.find(f"{{{W}}}b")
                    if flag is None:
                        flag = etree.SubElement(props, f"{{{W}}}b")
                    flag.set(f"{{{W}}}val", "1" if bold else "0")
                else:
                    props.set("b", "1" if bold else "0")
        if align or after is not None:
            props = paragraph.find(f"{{{ns}}}pPr")
            if props is None:
                props = etree.Element(f"{{{ns}}}pPr")
                paragraph.insert(0, props)
            if after is not None:
                if not word:
                    raise WorkflowError("段后间距只适用于 Word 正文")
                spacing = props.find("w:spacing", NS)
                if spacing is None:
                    spacing = etree.SubElement(props, f"{{{W}}}spacing")
                spacing.set(f"{{{W}}}after", str(round(after * 20)))
            if not align:
                return
            if word:
                jc = props.find(f"{{{W}}}jc")
                if jc is None:
                    jc = etree.SubElement(props, f"{{{W}}}jc")
                jc.set(f"{{{W}}}val", align)
            else:
                props.set("algn", {"left": "l", "center": "ctr", "right": "r"}[align])

    def _paragraph_keys(self) -> dict[str, tuple[str, str, str]]:
        identities = {}
        for key, item in self.items.items():
            if item["kind"] != "text":
                continue
            part, paragraph = self.nodes[key]
            if self._is_markdown:
                identities[key] = (part, "text", item["value"])
                continue
            para_id = paragraph.get("{http://schemas.microsoft.com/office/word/2010/wordml}paraId")
            if para_id:
                identities[key] = (part, "paragraph", para_id)
                continue
            # A slide title in a single-paragraph shape survives a text rewrite.
            shape = next(paragraph.iterancestors(f"{{{P}}}sp"), None)
            if shape is not None and len(shape.findall("p:txBody/a:p", NS)) == 1:
                props = shape.find("p:nvSpPr/p:cNvPr", NS)
                if props is not None and props.get("id"):
                    identities[key] = (part, "shape", props.get("id"))
                    continue
            identities[key] = (part, "text", item["value"])
        return identities

    def merge_web(self, original: OfficeDocument, latest: OfficeDocument, choices: dict):
        """Apply concurrent web changes to the native file, one property at a time."""
        moved = WorkflowError("原稿结构已变化，请核对原件后重新关联", "object_moved", 409)
        if original.items.keys() != latest.items.keys():
            raise moved
        conflicts = []
        changed_parts = {
            k.split(":")[0] for k in self.items.keys() ^ original.items.keys() if ":p" in k
        }
        original_keys = original._paragraph_keys()
        local_keys = self._paragraph_keys()
        original_counts = Counter(original_keys.values())
        local_counts = Counter(local_keys.values())
        # Row identities can come from formulas on other sheets, even without
        # cached values. A coordinate alone cannot identify a record after a save.
        workbook_changed = self.suffix == ".xlsx" and any(
            original.parts.get(part) != self.parts.get(part)
            for part in original.parts.keys() | self.parts.keys()
            if part.startswith("xl/") and not part.startswith(("xl/charts/", "xl/drawings/"))
        )
        properties = (
            ("value", "内容"),
            ("bold", "加粗"),
            ("align", "对齐"),
            ("size", "字号"),
            ("after", "段后间距"),
        )
        for key, web in latest.items.items():
            prior = original.items[key]
            # Renaming a heading also changes the derived section labels below it.
            if all(web.get(prop) == prior.get(prop) for prop, _ in properties):
                continue
            local = self.items.get(key)
            if not local or any(local.get(p) != prior.get(p) for p in ("kind", "source", "coord")):
                raise moved
            if web["kind"] in {"number", "string"} and local["group"] != prior["group"]:
                raise moved
            if web["kind"].startswith("chart_") and workbook_changed:
                raise moved
            if web["kind"] == "text":
                paragraph_key = original_keys[key]
                part, identity_type, _ = paragraph_key
                if (
                    part in changed_parts
                    or local_keys[key] != paragraph_key
                    or original_counts[paragraph_key] != 1
                    or local_counts[paragraph_key] != 1
                    or (identity_type == "text" and original.parts[part] != self.parts[part])
                ):
                    raise moved
            changes = {}
            for prop, label in properties:
                old_value, local_value, web_value = prior.get(prop), local.get(prop), web.get(prop)
                if prop == "value" and web["kind"] in {"number", "chart_number"}:
                    # Excel and PowerPoint can serialize the same double with different precision.
                    try:
                        old_value, local_value, web_value = map(
                            float, (prior["value"], local["value"], web["value"])
                        )
                    except ValueError:
                        pass
                if (
                    prop == "value"
                    and workbook_changed
                    and web["kind"] in {"number", "string"}
                    and local_value == old_value
                    and web_value != old_value
                ):
                    raise moved
                if web_value in (old_value, local_value):
                    continue
                if web[prop] is None or (
                    prop == "align" and web[prop] not in ("left", "center", "right")
                ):
                    raise moved
                identity = key if prop == "value" else f"{key}:{prop}"
                if local_value != old_value:
                    choice = choices.get(identity)
                    if choice == "office":
                        continue
                    if choice != "web":
                        conflicts.append(
                            {
                                "id": identity,
                                "label": f'{web["group"]} · {web["label"]} · {label}',
                                "web": str(web[prop]),
                                "office": str(local.get(prop)),
                            }
                        )
                        continue
                changes[prop] = web[prop]
            if changes:
                self.change(key, changes.pop("value", local["value"]), **changes)
        return conflicts

    def _named_coordinates(self, reference: str) -> tuple[str, list[str]]:
        prefix, _, name = reference.rpartition("!")
        scope = prefix.strip("'").replace("''", "'").casefold()
        if scope == "[0]":
            scope = ""
        elif scope and scope not in self.sheet_names:
            return "", []
        name = name.casefold()
        formula = self.defined_names.get((scope, name), self.defined_names.get(("", name), ""))
        # Resolve static, one-dimensional ranges only. Excel owns formula evaluation.
        return _coordinates(formula.lstrip("="))

    def refresh(self, workbook: OfficeDocument):
        updated, missing = 0, 0
        ranges: dict[str, tuple[str, list[str]]] = {}
        filenames = set(self.chart_books.values()) - {""}
        selected = workbook.name.casefold()
        if self.chart_books and not filenames:
            raise WorkflowError(
                "请在 Office 核对内嵌工作簿或修复图表链接", "workbook_mismatch", 409
            )
        if filenames and selected not in {name.casefold() for name in filenames}:
            expected = "、".join(sorted(filenames))
            raise WorkflowError(f"请选择图表引用的同名底稿：{expected}", "workbook_mismatch", 409)
        for key, item in self.items.items():
            if not item["kind"].startswith("chart_") or not item.get("source"):
                continue
            book = self.chart_books.get(self.nodes[key][0], "")
            if self.chart_books and book.casefold() != selected:
                continue
            sheet, coord = item["sheet"], item["coord"]
            ref = item["named_ref"]
            if ref:
                if ref not in ranges:
                    ranges[ref] = workbook._named_coordinates(ref)
                sheet, coords = ranges[ref]
                index = item["point_index"]
                coord = coords[index] if 0 <= index < len(coords) else ""
            cell_key = workbook.cells.get((sheet, coord))
            cell = workbook.items.get(cell_key) if cell_key else None
            if not cell or cell["kind"] == "readonly" or not cell["value"]:
                missing += 1
                continue
            if item["kind"] == "chart_number":
                try:
                    _number(cell["value"])
                except WorkflowError:
                    missing += 1
                    continue
            if item["value"] != cell["value"]:
                self.change(key, cell["value"])
            updated += 1
        return {"matched": updated, "missing": missing}

    def render(self) -> bytes:
        if self._is_markdown:
            rendered = "\n\n".join(
                f"{blk['prefix']}{blk['value']}" if blk["prefix"] else str(blk["value"])
                for blk in self._md_blocks
            )
            return (rendered.rstrip() + "\n").encode("utf-8")
        for part in self.dirty:
            self.parts[part] = etree.tostring(
                self.roots[part], xml_declaration=True, encoding="UTF-8", standalone=True
            )
        buf = io.BytesIO()
        with ZipFile(buf, "w") as package:
            for info in self.infos:
                package.writestr(info, self.parts[info.filename])
        return buf.getvalue()
