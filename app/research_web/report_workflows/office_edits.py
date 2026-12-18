"""Edit individual Office objects without re-rendering the rest of the package."""

from __future__ import annotations

import io
import math
import re
from collections import Counter
from pathlib import Path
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
        self.suffix = Path(name).suffix.lower()
        self.items: dict[str, dict] = {}
        self.nodes: dict[str, tuple] = {}
        self.roots: dict[str, etree._Element] = {}
        self.dirty: set[str] = set()
        self.cells: dict[tuple[str, str], str] = {}
        self.has_formulas = False
        try:
            self.infos, self.parts = _parts(raw)
            if self.suffix not in OFFICE or OFFICE[self.suffix] not in self.parts:
                raise WorkflowError("文件类型与原稿不一致", "office_type_mismatch")
            _xml(self.parts[OFFICE[self.suffix]])
            if self.suffix == ".xlsx":
                self._workbook()
            else:
                self._pages()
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

    def _workbook(self):
        _, sheets = _sheets(self.parts)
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
            for i, paragraph in enumerate(root.iter(f"{{{ns}}}p"), 1):
                nodes = paragraph.findall(f"./{{{ns}}}r/{{{ns}}}t")
                value = "".join(n.text or "" for n in nodes)
                if not nodes:
                    continue
                style = paragraph.find("w:pPr/w:pStyle", NS)
                if style is not None and re.match(
                    r"^(heading|标题|[1-3]$)", style.get(f"{{{W}}}val", ""), re.IGNORECASE
                ):
                    group = value[:60]
                self._add(
                    f"{part}:p{i}",
                    part,
                    paragraph,
                    group,
                    f"段落 {i}",
                    value,
                    "text",
                    **self._style(paragraph),
                )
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

    def _charts(self):
        for part in sorted(self.parts):
            match = re.fullmatch(r"(?:word|ppt|xl)/charts/chart(\d+)\.xml", part)
            if not match:
                continue
            root = self.roots[part] = _xml(self.parts[part])
            group = f"图表 {match[1]}"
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
                            source=formula,
                            sheet=sheet,
                            coord=coord,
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

    def _text_counts(self) -> Counter:
        return Counter(
            (self.nodes[key][0], item["value"])
            for key, item in self.items.items()
            if item["kind"] == "text"
        )

    def merge_web(self, original: OfficeDocument, latest: OfficeDocument, choices: dict):
        """Apply concurrent web changes to the native file, one property at a time."""
        moved = WorkflowError("原稿结构已变化，请核对原件后重新关联", "object_moved", 409)
        if original.items.keys() != latest.items.keys():
            raise moved
        conflicts = []
        changed_parts = {
            k.split(":")[0] for k in self.items.keys() ^ original.items.keys() if ":p" in k
        }
        displaced_parts = set()
        displaced_text = set()
        original_counts = original._text_counts()
        local_counts = self._text_counts()
        changed_sheets = {sheet for sheet, _ in self.cells.keys() ^ original.cells.keys()}
        changed_cells: dict[str, set[str]] = {}
        for identity, previous in original.items.items():
            current = self.items.get(identity)
            if previous == current or not current:
                continue
            if previous["kind"] == "text" and previous["value"] != current["value"]:
                displaced_text.add((original.nodes[identity][0], current["value"]))
            if previous["kind"] in {"number", "string", "formula", "readonly"}:
                # Numeric values can be record IDs too. Without a row key, changes
                # outside the target cell can indicate rows were shifted.
                if (
                    previous["group"] != current["group"]
                    or previous["kind"] != current["kind"]
                    or previous.get("formula") != current.get("formula")
                ):
                    changed_sheets.add(previous["group"])
                elif previous["kind"] != "formula":
                    if previous["kind"] == "number":
                        try:
                            if float(previous["value"]) == float(current["value"]):
                                continue
                        except ValueError:
                            pass
                    changed_cells.setdefault(previous["group"], set()).add(identity)
        if displaced_text:
            displaced_parts = {
                original.nodes[k][0]
                for k, item in original.items.items()
                if item["kind"] == "text"
                and (original.nodes[k][0], item["value"]) in displaced_text
            }
        for key, web in latest.items.items():
            prior = original.items[key]
            if web == prior:
                continue
            local = self.items.get(key)
            if not local or any(local.get(p) != prior.get(p) for p in ("kind", "source", "coord")):
                raise moved
            if web["kind"] in {"number", "string"}:
                changed = changed_cells.get(prior["group"])
                if prior["group"] in changed_sheets or (changed and changed != {key}):
                    raise moved
            if web["kind"] == "text":
                part = self.nodes[key][0]
                para_id = "{http://schemas.microsoft.com/office/word/2010/wordml}paraId"
                previous_id = original.nodes[key][1].get(para_id)
                if part in changed_parts or (
                    previous_id and self.nodes[key][1].get(para_id) != previous_id
                ):
                    raise moved
                if not previous_id and (
                    part in displaced_parts
                    or original_counts[part, prior["value"]] != 1
                    or local_counts[part, local["value"]] != 1
                    or (local["value"] != prior["value"] and web["value"] == prior["value"])
                ):
                    raise moved
            changes = {}
            for prop, label in (
                ("value", "内容"),
                ("bold", "加粗"),
                ("align", "对齐"),
                ("size", "字号"),
                ("after", "段后间距"),
            ):
                old_value, local_value, web_value = prior.get(prop), local.get(prop), web.get(prop)
                if prop == "value" and web["kind"] in {"number", "chart_number"}:
                    # Excel and PowerPoint can serialize the same double with different precision.
                    try:
                        old_value, local_value, web_value = map(
                            float, (prior["value"], local["value"], web["value"])
                        )
                    except ValueError:
                        pass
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

    def refresh(self, workbook: OfficeDocument):
        updated, missing = 0, 0
        for key, item in self.items.items():
            if not item["kind"].startswith("chart_") or not item.get("source"):
                continue
            cell_key = workbook.cells.get((item["sheet"], item["coord"]))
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
        for part in self.dirty:
            self.parts[part] = etree.tostring(
                self.roots[part], xml_declaration=True, encoding="UTF-8", standalone=True
            )
        buf = io.BytesIO()
        with ZipFile(buf, "w") as package:
            for info in self.infos:
                package.writestr(info, self.parts[info.filename])
        return buf.getvalue()
