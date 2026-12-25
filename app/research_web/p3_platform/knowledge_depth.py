"""R23.5 Knowledge Depth: deep parsers, temporal relation graph, forecast eval, scoped memory."""

from __future__ import annotations

import base64
import io
import json
import math
import re
import sqlite3
import zipfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from xml.etree import ElementTree as ET

from core.observability import get_logger

from . import PlatformV3Error

log = get_logger(__name__)

_SHEET_REF_RE = re.compile(
    r"(?:(?:'([^']+)'|([A-Za-z0-9_.\u4e00-\u9fff]+))!)?"
    r"(\$?[A-Za-z]{1,3}\$?[1-9][0-9]*)(?::(\$?[A-Za-z]{1,3}\$?[1-9][0-9]*))?"
)
_STRING_LITERAL_RE = re.compile(r'"(?:""|[^"])*"')
_COL_ROW_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([1-9][0-9]*)$")
_UNIT_AMBIGUITY_RE = re.compile(r"(万元|亿元|千元|百万元|%|pct|bp)", re.IGNORECASE)
_UNCLEAR_ASR_RE = re.compile(r"(\[unclear\]|\[听不清\]|\?\?\?|<inaudible>)", re.IGNORECASE)

MAX_RANGE_EXPANSION = 500
MAX_XLSX_BYTES = 8 * 1024 * 1024


def _parse_utc(raw: str | datetime, field_name: str = "timestamp") -> datetime:
    if isinstance(raw, datetime):
        dt = raw
    elif isinstance(raw, str) and raw.strip():
        text = raw.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise PlatformV3Error(
                f"无效时间格式: {field_name}",
                code="invalid_timestamp",
                status=400,
            ) from exc
    else:
        raise PlatformV3Error(
            f"缺少时间字段: {field_name}",
            code="invalid_timestamp",
            status=400,
        )
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _col_to_idx(col: str) -> int:
    total = 0
    for ch in col.upper():
        total = total * 26 + (ord(ch) - ord("A") + 1)
    return total


def _idx_to_col(idx: int) -> str:
    chars: list[str] = []
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _canonical_cell(sheet: str, coord: str) -> str:
    clean = coord.replace("$", "").upper()
    return f"{sheet}!{clean}"


def extract_formula_references(formula: str, default_sheet: str) -> tuple[list[str], list[str]]:
    """Extract raw and expanded canonical ``Sheet!Cell`` references from an Excel formula."""
    if not isinstance(formula, str) or not formula.strip().startswith("="):
        return [], []
    stripped = _STRING_LITERAL_RE.sub('""', formula)
    raw_refs: list[str] = []
    expanded: list[str] = []
    seen_expanded: set[str] = set()

    for match in _SHEET_REF_RE.finditer(stripped):
        quoted_sheet, plain_sheet, start_cell, end_cell = match.groups()
        # Avoid matching function names immediately followed by '(' like LOG10(...) or SUM(...)
        end_pos = match.end()
        if end_cell is None and end_pos < len(stripped) and stripped[end_pos] == "(":
            continue
        sheet = quoted_sheet or plain_sheet or default_sheet
        clean_start = start_cell.replace("$", "").upper()
        if end_cell is None:
            ref_str = f"{sheet}!{clean_start}"
            raw_refs.append(ref_str)
            if ref_str not in seen_expanded:
                seen_expanded.add(ref_str)
                expanded.append(ref_str)
            continue

        clean_end = end_cell.replace("$", "").upper()
        raw_refs.append(f"{sheet}!{clean_start}:{clean_end}")
        m_start = _COL_ROW_RE.match(clean_start)
        m_end = _COL_ROW_RE.match(clean_end)
        if not m_start or not m_end:
            continue
        c1, r1 = _col_to_idx(m_start.group(1)), int(m_start.group(2))
        c2, r2 = _col_to_idx(m_end.group(1)), int(m_end.group(2))
        c_lo, c_hi = min(c1, c2), max(c1, c2)
        r_lo, r_hi = min(r1, r2), max(r1, r2)
        total_cells = (c_hi - c_lo + 1) * (r_hi - r_lo + 1)
        if total_cells <= MAX_RANGE_EXPANSION:
            for row in range(r_lo, r_hi + 1):
                for col in range(c_lo, c_hi + 1):
                    key = f"{sheet}!{_idx_to_col(col)}{row}"
                    if key not in seen_expanded:
                        seen_expanded.add(key)
                        expanded.append(key)
        else:
            range_token = f"{sheet}!{clean_start}:{clean_end}"
            if range_token not in seen_expanded:
                seen_expanded.add(range_token)
                expanded.append(range_token)
    return raw_refs, expanded


def _detect_graph_cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    visited: set[str] = set()
    active: list[str] = []
    active_set: set[str] = set()
    cycles: list[list[str]] = []

    def dfs(node: str) -> None:
        visited.add(node)
        active.append(node)
        active_set.add(node)
        for dep in graph.get(node, ()):
            if dep in active_set:
                idx = active.index(dep)
                cycles.append(active[idx:] + [dep])
            elif dep not in visited and dep in graph:
                dfs(dep)
        active.pop()
        active_set.remove(node)

    for node in sorted(graph):
        if node not in visited:
            dfs(node)
    return cycles


def _coerce_xml_value(raw_text: str | None, cell_type: str | None, shared: list[str]) -> Any:
    if raw_text is None:
        return None
    if cell_type == "s":
        try:
            idx = int(raw_text)
            return shared[idx] if 0 <= idx < len(shared) else raw_text
        except ValueError:
            return raw_text
    if cell_type == "b":
        return raw_text == "1"
    if cell_type in {"str", "inlineStr", "e"}:
        return raw_text
    try:
        if "." in raw_text or "e" in raw_text.lower():
            return float(raw_text)
        return int(raw_text)
    except ValueError:
        return raw_text


def _parse_xlsx_stdlib_xml(raw_bytes: bytes) -> list[dict[str, Any]]:
    """Zero-dependency OOXML fallback extracting formulas and cached values."""
    cells: list[dict[str, Any]] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise PlatformV3Error("无效的 XLSX 压缩包", code="invalid_xlsx", status=400) from exc

    with zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            raise PlatformV3Error("XLSX 缺少 xl/workbook.xml", code="invalid_xlsx", status=400)

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [
                        t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"
                    ]
                    shared_strings.append("".join(parts))

        rels: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root.iter():
                if rel.tag.endswith("}Relationship") or rel.tag == "Relationship":
                    rid = rel.attrib.get("Id")
                    target = rel.attrib.get("Target", "")
                    if rid and target:
                        normalized = target.lstrip("/")
                        if not normalized.startswith("xl/"):
                            normalized = f"xl/{normalized}"
                        rels[rid] = normalized

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_entries: list[tuple[str, str]] = []
        for elem in wb_root.iter():
            if elem.tag.endswith("}sheet") or elem.tag == "sheet":
                sheet_name = elem.attrib.get("name", "Sheet1")
                rid = None
                for k, v in elem.attrib.items():
                    if k.endswith("}id") or k == "r:id":
                        rid = v
                        break
                target = rels.get(rid or "")
                if target and target in names:
                    sheet_entries.append((sheet_name, target))

        for sheet_name, target in sheet_entries:
            ws_root = ET.fromstring(zf.read(target))
            for cell_el in ws_root.iter():
                if not (cell_el.tag.endswith("}c") or cell_el.tag == "c"):
                    continue
                coord = cell_el.attrib.get("r", "").upper()
                if not coord:
                    continue
                cell_type = cell_el.attrib.get("t")
                formula_text: str | None = None
                cached_raw: str | None = None
                inline_text: str | None = None
                for child in cell_el:
                    tag = child.tag.rsplit("}", 1)[-1]
                    if tag == "f" and child.text:
                        formula_text = child.text.strip()
                        if not formula_text.startswith("="):
                            formula_text = "=" + formula_text
                    elif tag == "v":
                        cached_raw = child.text
                    elif tag == "is":
                        inline_text = "".join(
                            t.text or ""
                            for t in child.iter()
                            if t.tag.endswith("}t") or t.tag == "t"
                        )
                cached_val = (
                    inline_text
                    if cell_type == "inlineStr"
                    else _coerce_xml_value(cached_raw, cell_type, shared_strings)
                )
                if formula_text is None and cached_val is None:
                    continue
                m = _COL_ROW_RE.match(coord)
                row_idx = int(m.group(2)) if m else None
                col_idx = _col_to_idx(m.group(1)) if m else None
                cells.append(
                    {
                        "sheet": sheet_name,
                        "cell": coord,
                        "cell_key": _canonical_cell(sheet_name, coord),
                        "row": row_idx,
                        "column": col_idx,
                        "formula": formula_text,
                        "cached_value": cached_val,
                    }
                )
    return cells


def _parse_xlsx_openpyxl(raw_bytes: bytes) -> list[dict[str, Any]]:
    import openpyxl  # lazy optional import

    wb_formula = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=False)
    wb_values = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
    cells: list[dict[str, Any]] = []
    try:
        for sheet_name in wb_formula.sheetnames:
            ws_f = wb_formula[sheet_name]
            ws_v = wb_values[sheet_name]
            for row in ws_f.iter_rows():
                for cell in row:
                    raw_val = cell.value
                    cached_val = ws_v[cell.coordinate].value
                    if raw_val is None and cached_val is None:
                        continue
                    is_formula = isinstance(raw_val, str) and raw_val.startswith("=")
                    formula_text = raw_val if is_formula else None
                    final_cached = cached_val if is_formula else raw_val
                    if isinstance(final_cached, datetime):
                        final_cached = _iso_utc(final_cached)
                    cells.append(
                        {
                            "sheet": sheet_name,
                            "cell": cell.coordinate.upper(),
                            "cell_key": _canonical_cell(sheet_name, cell.coordinate),
                            "row": cell.row,
                            "column": cell.column,
                            "formula": formula_text,
                            "cached_value": final_cached,
                        }
                    )
    finally:
        wb_formula.close()
        wb_values.close()
    return cells


class ExcelFormulaParserAdapter:
    """Deterministic Excel formula, cached value, and cell-dependency extractor."""

    adapter_id = "excel_formula"
    supported_formats = ("xlsx",)

    def parse(
        self,
        source: bytes | Path | str,
        *,
        source_doc_id: str | None = None,
        prefer_stdlib: bool = False,
    ) -> dict[str, Any]:
        if isinstance(source, Path):
            if not source.is_file():
                raise PlatformV3Error("XLSX 文件不存在", code="xlsx_not_found", status=404)
            raw_bytes = source.read_bytes()
        elif isinstance(source, str):
            try:
                raw_bytes = base64.b64decode(source, validate=True)
            except ValueError as exc:
                raise PlatformV3Error(
                    "XLSX base64 内容无效", code="invalid_xlsx_base64", status=400
                ) from exc
        elif isinstance(source, (bytes, bytearray)):
            raw_bytes = bytes(source)
        else:
            raise PlatformV3Error("不支持的 XLSX 输入类型", code="invalid_xlsx_input", status=400)

        if not raw_bytes or len(raw_bytes) > MAX_XLSX_BYTES:
            raise PlatformV3Error("XLSX 体积超出限制或为空", code="invalid_xlsx_size", status=400)

        engine = "stdlib_ooxml"
        cells: list[dict[str, Any]]
        if not prefer_stdlib:
            try:
                cells = _parse_xlsx_openpyxl(raw_bytes)
                engine = "openpyxl"
            except ImportError:
                cells = _parse_xlsx_stdlib_xml(raw_bytes)
            except Exception as exc:  # noqa: BLE001 - fallback to stdlib OOXML parser
                log.warning("p3_excel_openpyxl_fallback", error_type=type(exc).__name__)
                cells = _parse_xlsx_stdlib_xml(raw_bytes)
        else:
            cells = _parse_xlsx_stdlib_xml(raw_bytes)

        dependency_graph: dict[str, list[str]] = {}
        dependents_map: dict[str, list[str]] = defaultdict(list)
        formula_cells: list[dict[str, Any]] = []
        sheets_seen: list[str] = []

        for entry in cells:
            sheet = entry["sheet"]
            if sheet not in sheets_seen:
                sheets_seen.append(sheet)
            if entry["formula"]:
                raw_refs, expanded_refs = extract_formula_references(entry["formula"], sheet)
                entry["raw_references"] = raw_refs
                entry["references"] = expanded_refs
                dependency_graph[entry["cell_key"]] = expanded_refs
                for ref in expanded_refs:
                    if entry["cell_key"] not in dependents_map[ref]:
                        dependents_map[ref].append(entry["cell_key"])
                formula_cells.append(entry)
            else:
                entry["raw_references"] = []
                entry["references"] = []

        cycles = _detect_graph_cycles(dependency_graph)
        log.info(
            "p3_excel_formula_parsed",
            engine=engine,
            sheet_count=len(sheets_seen),
            cell_count=len(cells),
            formula_count=len(formula_cells),
        )
        return {
            "adapter_id": self.adapter_id,
            "parser_engine": engine,
            "source_doc_id": source_doc_id,
            "sheets": sheets_seen,
            "cells": cells,
            "formula_cells": formula_cells,
            "dependency_graph": dependency_graph,
            "dependents": dict(dependents_map),
            "cycles": cycles,
            "summary": {
                "sheet_count": len(sheets_seen),
                "cell_count": len(cells),
                "formula_count": len(formula_cells),
                "cycle_count": len(cycles),
            },
        }


class OcrPageBlockAdapter:
    """Structured OCR page-block ingestion with coordinate provenance and uncertainty gating."""

    adapter_id = "ocr_page_blocks"
    supported_formats = ("ocr_json", "scanned_pdf_blocks")

    def parse(
        self,
        blocks: list[dict[str, Any]],
        *,
        source_doc_id: str | None = None,
        confidence_threshold: float = 0.75,
    ) -> dict[str, Any]:
        if not isinstance(blocks, list):
            raise PlatformV3Error("OCR 区块必须是列表", code="invalid_ocr_payload", status=400)
        normalized: list[dict[str, Any]] = []
        pages: set[int] = set()
        confidences: list[float] = []

        for idx, block in enumerate(blocks):
            if not isinstance(block, dict):
                raise PlatformV3Error("OCR 区块元素格式无效", code="invalid_ocr_block", status=400)
            page = int(block.get("page_number", 0))
            if page < 1:
                raise PlatformV3Error("OCR 页码必须大于等于 1", code="invalid_ocr_page", status=400)
            bbox = block.get("bbox")
            if (
                not isinstance(bbox, list)
                or len(bbox) != 4
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in bbox)
                or bbox[2] < bbox[0]
                or bbox[3] < bbox[1]
            ):
                raise PlatformV3Error(
                    "OCR bbox 必须为合法四元组 [x1, y1, x2, y2]",
                    code="invalid_ocr_bbox",
                    status=400,
                )
            confidence = float(block.get("confidence", 0.0))
            if not (0.0 <= confidence <= 1.0):
                raise PlatformV3Error(
                    "OCR 置信度必须在 [0, 1] 之间", code="invalid_ocr_confidence", status=400
                )
            text = str(block.get("text", "")).strip()
            block_type = str(block.get("block_type", "paragraph")).strip() or "paragraph"
            review_reasons: list[str] = []
            if confidence < confidence_threshold:
                review_reasons.append("low_confidence")
            if not text:
                review_reasons.append("empty_text")
            if block_type == "table" and block.get("header_missing"):
                review_reasons.append("cross_page_table_header_missing")
            if block.get("unit_hint") and not _UNIT_AMBIGUITY_RE.search(text):
                review_reasons.append("unit_not_explicit_in_text")
            needs_review = bool(review_reasons)
            pages.add(page)
            confidences.append(confidence)
            normalized.append(
                {
                    "block_id": str(block.get("block_id") or f"ocr-{page}-{idx + 1}"),
                    "page_number": page,
                    "bbox": [float(v) for v in bbox],
                    "block_type": block_type,
                    "text": text,
                    "confidence": round(confidence, 4),
                    "unit_hint": block.get("unit_hint"),
                    "needs_review": needs_review,
                    "review_reasons": review_reasons,
                    "provenance": {
                        "source_doc_id": source_doc_id,
                        "page": page,
                        "bbox": [float(v) for v in bbox],
                    },
                }
            )

        avg_conf = round(sum(confidences) / len(confidences), 4) if confidences else 0.0
        needs_review_count = sum(1 for item in normalized if item["needs_review"])
        return {
            "adapter_id": self.adapter_id,
            "source_doc_id": source_doc_id,
            "confidence_threshold": confidence_threshold,
            "blocks": normalized,
            "page_span": [min(pages), max(pages)] if pages else [],
            "needs_review_count": needs_review_count,
            "avg_confidence": avg_conf,
            "total_blocks": len(normalized),
        }


def _ms_to_timecode(ms: int) -> str:
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


class AsrTranscriptAdapter:
    """Structured ASR transcript ingestion with speaker/timecode spans and review flags."""

    adapter_id = "asr_transcript"
    supported_formats = ("asr_json", "audio_transcript", "video_transcript")

    def parse(
        self,
        segments: list[dict[str, Any]],
        *,
        source_doc_id: str | None = None,
        confidence_threshold: float = 0.80,
    ) -> dict[str, Any]:
        if not isinstance(segments, list):
            raise PlatformV3Error("ASR 片段必须是列表", code="invalid_asr_payload", status=400)
        normalized: list[dict[str, Any]] = []
        speakers: dict[str, int] = defaultdict(int)
        claim_counts: dict[str, int] = defaultdict(int)
        max_end_ms = 0

        for idx, seg in enumerate(segments):
            if not isinstance(seg, dict):
                raise PlatformV3Error("ASR 片段格式无效", code="invalid_asr_segment", status=400)
            start_ms = int(seg.get("start_ms", -1))
            end_ms = int(seg.get("end_ms", -1))
            if start_ms < 0 or end_ms < start_ms:
                raise PlatformV3Error(
                    "ASR 时间码必须满足 0 <= start_ms <= end_ms",
                    code="invalid_asr_timecode",
                    status=400,
                )
            confidence = float(seg.get("confidence", 0.0))
            if not (0.0 <= confidence <= 1.0):
                raise PlatformV3Error(
                    "ASR 置信度必须在 [0, 1] 之间", code="invalid_asr_confidence", status=400
                )
            speaker = str(seg.get("speaker") or "unknown_speaker").strip()
            text = str(seg.get("text") or "").strip()
            claim_type = str(seg.get("claim_type") or "statement").strip()
            review_reasons: list[str] = []
            if confidence < confidence_threshold:
                review_reasons.append("low_confidence")
            if not text:
                review_reasons.append("empty_transcript")
            if _UNCLEAR_ASR_RE.search(text):
                review_reasons.append("unclear_audio_marker")

            speakers[speaker] += 1
            claim_counts[claim_type] += 1
            max_end_ms = max(max_end_ms, end_ms)
            normalized.append(
                {
                    "segment_id": str(seg.get("segment_id") or f"asr-{idx + 1}"),
                    "speaker": speaker,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "start_timecode": _ms_to_timecode(start_ms),
                    "end_timecode": _ms_to_timecode(end_ms),
                    "claim_type": claim_type,
                    "text": text,
                    "confidence": round(confidence, 4),
                    "needs_review": bool(review_reasons),
                    "review_reasons": review_reasons,
                    "provenance": {
                        "source_doc_id": source_doc_id,
                        "time_span_ms": [start_ms, end_ms],
                        "speaker": speaker,
                    },
                }
            )

        return {
            "adapter_id": self.adapter_id,
            "source_doc_id": source_doc_id,
            "confidence_threshold": confidence_threshold,
            "segments": normalized,
            "speakers": dict(speakers),
            "claim_type_counts": dict(claim_counts),
            "duration_ms": max_end_ms,
            "needs_review_count": sum(1 for item in normalized if item["needs_review"]),
            "total_segments": len(normalized),
        }


class DeepParserRegistry:
    """Deterministic registry of deep knowledge parsers."""

    def __init__(self) -> None:
        self._adapters: dict[str, Any] = {}
        self.register(ExcelFormulaParserAdapter())
        self.register(OcrPageBlockAdapter())
        self.register(AsrTranscriptAdapter())

    def register(self, adapter: Any) -> None:
        adapter_id = getattr(adapter, "adapter_id", None)
        if not adapter_id or not hasattr(adapter, "parse"):
            raise PlatformV3Error("解析适配器缺少 adapter_id 或 parse 方法", status=400)
        self._adapters[str(adapter_id)] = adapter

    def list_adapters(self) -> list[dict[str, Any]]:
        return [
            {
                "adapter_id": aid,
                "supported_formats": list(getattr(adapter, "supported_formats", ())),
            }
            for aid, adapter in sorted(self._adapters.items())
        ]

    def parse(self, adapter_id: str, payload: Any, **kwargs: Any) -> dict[str, Any]:
        adapter = self._adapters.get(adapter_id)
        if adapter is None:
            raise PlatformV3Error(
                f"未注册的解析适配器: {adapter_id}",
                code="parser_adapter_not_found",
                status=404,
            )
        return adapter.parse(payload, **kwargs)


class TemporalRelationGraph:
    """Lazy SQLite temporal entity-relation history graph with PIT ``as_of`` queries."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS relation_edges (
                edge_id TEXT PRIMARY KEY,
                subject_id TEXT NOT NULL,
                predicate TEXT NOT NULL,
                object_id TEXT NOT NULL,
                valid_from TEXT NOT NULL,
                valid_to TEXT,
                known_at TEXT,
                source_doc_id TEXT NOT NULL,
                confidence REAL NOT NULL,
                evidence_status TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_relation_edges_subject ON relation_edges(subject_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_relation_edges_object ON relation_edges(object_id)"
        )
        return conn

    def add_edge(
        self,
        *,
        subject_id: str,
        predicate: str,
        object_id: str,
        valid_from: str | datetime,
        source_doc_id: str,
        valid_to: str | datetime | None = None,
        known_at: str | datetime | None = None,
        confidence: float = 1.0,
        evidence_status: str = "disclosed",
        metadata: dict[str, Any] | None = None,
        edge_id: str | None = None,
    ) -> dict[str, Any]:
        if not subject_id.strip() or not predicate.strip() or not object_id.strip():
            raise PlatformV3Error("实体关系三元组字段不能为空", code="invalid_edge", status=400)
        if not source_doc_id.strip():
            raise PlatformV3Error("关系必须关联来源文档", code="missing_source_doc", status=400)
        if not (0.0 <= float(confidence) <= 1.0):
            raise PlatformV3Error("关系置信度必须在 [0, 1]", code="invalid_confidence", status=400)

        vf = _parse_utc(valid_from, "valid_from")
        vt = _parse_utc(valid_to, "valid_to") if valid_to is not None else None
        if vt is not None and vt <= vf:
            raise PlatformV3Error(
                "valid_to 必须晚于 valid_from", code="invalid_valid_window", status=400
            )
        ka = _parse_utc(known_at, "known_at") if known_at is not None else vf

        eid = edge_id or f"edge-{uuid4().hex[:16]}"
        created = _iso_utc(datetime.now(UTC))
        meta_json = json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True)
        record = {
            "edge_id": eid,
            "subject_id": subject_id.strip(),
            "predicate": predicate.strip(),
            "object_id": object_id.strip(),
            "valid_from": _iso_utc(vf),
            "valid_to": _iso_utc(vt) if vt else None,
            "known_at": _iso_utc(ka),
            "source_doc_id": source_doc_id.strip(),
            "confidence": round(float(confidence), 4),
            "evidence_status": evidence_status.strip() or "disclosed",
            "metadata": metadata or {},
            "created_at": created,
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO relation_edges (
                    edge_id, subject_id, predicate, object_id, valid_from, valid_to,
                    known_at, source_doc_id, confidence, evidence_status, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["edge_id"],
                    record["subject_id"],
                    record["predicate"],
                    record["object_id"],
                    record["valid_from"],
                    record["valid_to"],
                    record["known_at"],
                    record["source_doc_id"],
                    record["confidence"],
                    record["evidence_status"],
                    meta_json,
                    record["created_at"],
                ),
            )
        return record

    def supersede_edge(
        self,
        edge_id: str,
        *,
        effective_from: str | datetime,
        new_object_id: str | None = None,
        source_doc_id: str,
        confidence: float | None = None,
        known_at: str | datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.db_path.exists():
            raise PlatformV3Error("关系边不存在", code="edge_not_found", status=404)
        eff = _parse_utc(effective_from, "effective_from")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM relation_edges WHERE edge_id = ?", (edge_id,)
            ).fetchone()
            if row is None:
                raise PlatformV3Error("关系边不存在", code="edge_not_found", status=404)
            prev_vf = _parse_utc(row["valid_from"], "valid_from")
            if eff <= prev_vf:
                raise PlatformV3Error(
                    "修订生效时间必须晚于原边起始时间", code="invalid_supersede_time", status=400
                )
            conn.execute(
                "UPDATE relation_edges SET valid_to = ? WHERE edge_id = ?",
                (_iso_utc(eff), edge_id),
            )
        new_edge = self.add_edge(
            subject_id=row["subject_id"],
            predicate=row["predicate"],
            object_id=new_object_id or row["object_id"],
            valid_from=eff,
            known_at=known_at or eff,
            source_doc_id=source_doc_id,
            confidence=row["confidence"] if confidence is None else confidence,
            evidence_status="revised",
            metadata={
                **json.loads(row["metadata_json"]),
                **(metadata or {}),
                "supersedes_edge_id": edge_id,
            },
        )
        return {"superseded_edge_id": edge_id, "new_edge": new_edge}

    def query_as_of(
        self,
        as_of: str | datetime,
        *,
        subject_id: str | None = None,
        object_id: str | None = None,
        predicate: str | None = None,
        min_confidence: float = 0.0,
        respect_known_at: bool = True,
    ) -> list[dict[str, Any]]:
        pit = _parse_utc(as_of, "as_of")
        if not self.db_path.exists():
            return []
        clauses: list[str] = ["confidence >= ?"]
        params: list[Any] = [float(min_confidence)]
        if subject_id:
            clauses.append("subject_id = ?")
            params.append(subject_id)
        if object_id:
            clauses.append("object_id = ?")
            params.append(object_id)
        if predicate:
            clauses.append("predicate = ?")
            params.append(predicate)
        sql = f"SELECT * FROM relation_edges WHERE {' AND '.join(clauses)} ORDER BY valid_from ASC, edge_id ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            vf = _parse_utc(row["valid_from"], "valid_from")
            vt = _parse_utc(row["valid_to"], "valid_to") if row["valid_to"] else None
            ka = _parse_utc(row["known_at"], "known_at") if row["known_at"] else vf
            if vf > pit:
                continue
            if vt is not None and pit >= vt:
                continue
            if respect_known_at and ka > pit:
                continue
            results.append(
                {
                    "edge_id": row["edge_id"],
                    "subject_id": row["subject_id"],
                    "predicate": row["predicate"],
                    "object_id": row["object_id"],
                    "valid_from": row["valid_from"],
                    "valid_to": row["valid_to"],
                    "known_at": row["known_at"],
                    "source_doc_id": row["source_doc_id"],
                    "confidence": row["confidence"],
                    "evidence_status": row["evidence_status"],
                    "metadata": json.loads(row["metadata_json"]),
                }
            )
        return results


def _aggregate_forecast_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {
            "count": 0,
            "bias": 0.0,
            "mae": 0.0,
            "mape": None,
            "hit_rate": 0.0,
            "optimism_rate": 0.0,
        }
    count = len(rows)
    bias = sum(r["error"] for r in rows) / count
    mae = sum(r["abs_error"] for r in rows) / count
    pct_errors = [r["abs_pct_error"] for r in rows if r["abs_pct_error"] is not None]
    mape = round(sum(pct_errors) / len(pct_errors), 6) if pct_errors else None
    hits = sum(1 for r in rows if r["hit"])
    optimistic = sum(1 for r in rows if r["error"] > 0)
    return {
        "count": count,
        "bias": round(bias, 6),
        "mae": round(mae, 6),
        "mape": mape,
        "hit_rate": round(hits / count, 6),
        "optimism_rate": round(optimistic / count, 6),
    }


class ReportForecastEvaluator:
    """Evaluates report forecasts (target price, EPS, revenue, margin) against realized actuals."""

    def evaluate(
        self,
        forecasts: list[dict[str, Any]],
        actuals: list[dict[str, Any]],
        *,
        hit_tolerance_pct: float = 0.05,
        independent_only: bool = False,
    ) -> dict[str, Any]:
        if hit_tolerance_pct < 0 or not math.isfinite(hit_tolerance_pct):
            raise PlatformV3Error("hit_tolerance_pct 非法", code="invalid_tolerance", status=400)
        actual_map: dict[tuple[str, str, str], dict[str, Any]] = {}
        for act in actuals:
            key = (
                str(act["entity_id"]).strip(),
                str(act["metric"]).strip(),
                str(act["period"]).strip(),
            )
            actual_map[key] = act

        evaluated: list[dict[str, Any]] = []
        unmatched: list[dict[str, Any]] = []
        repost_excluded = 0

        for fc in forecasts:
            if independent_only and fc.get("is_repost"):
                repost_excluded += 1
                continue
            key = (
                str(fc["entity_id"]).strip(),
                str(fc["metric"]).strip(),
                str(fc["period"]).strip(),
            )
            actual = actual_map.get(key)
            if actual is None:
                unmatched.append(
                    {
                        "forecast_id": fc.get("forecast_id"),
                        "entity_id": key[0],
                        "metric": key[1],
                        "period": key[2],
                        "reason": "no_realized_actual",
                    }
                )
                continue
            f_val = float(fc["forecast_value"])
            a_val = float(actual["actual_value"])
            if not (math.isfinite(f_val) and math.isfinite(a_val)):
                raise PlatformV3Error("预测值或实际值必须为有限实数", code="invalid_numeric")
            error = f_val - a_val
            abs_error = abs(error)
            if a_val != 0.0:
                pct_error: float | None = error / abs(a_val)
                abs_pct_error: float | None = abs_error / abs(a_val)
                hit = abs_pct_error <= hit_tolerance_pct
            else:
                pct_error = None
                abs_pct_error = None
                hit = abs_error <= hit_tolerance_pct
            direction = (
                "exact" if abs_error == 0.0 else ("optimistic" if error > 0 else "conservative")
            )
            evaluated.append(
                {
                    "forecast_id": fc.get("forecast_id"),
                    "analyst": str(fc.get("analyst") or "unknown"),
                    "institution": str(fc.get("institution") or "unknown"),
                    "framework": str(fc.get("framework") or "unassigned"),
                    "entity_id": key[0],
                    "metric": key[1],
                    "period": key[2],
                    "forecast_value": f_val,
                    "actual_value": a_val,
                    "error": round(error, 6),
                    "abs_error": round(abs_error, 6),
                    "pct_error": round(pct_error, 6) if pct_error is not None else None,
                    "abs_pct_error": round(abs_pct_error, 6) if abs_pct_error is not None else None,
                    "hit": hit,
                    "direction_bias": direction,
                    "source_doc_id": fc.get("source_doc_id"),
                }
            )

        def group_by(field: str) -> dict[str, dict[str, Any]]:
            buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for row in evaluated:
                buckets[str(row[field])].append(row)
            return {k: _aggregate_forecast_rows(v) for k, v in sorted(buckets.items())}

        return {
            "hit_tolerance_pct": hit_tolerance_pct,
            "independent_only": independent_only,
            "evaluated_count": len(evaluated),
            "unmatched_count": len(unmatched),
            "repost_excluded_count": repost_excluded,
            "overall": _aggregate_forecast_rows(evaluated),
            "by_analyst": group_by("analyst"),
            "by_framework": group_by("framework"),
            "by_metric": group_by("metric"),
            "by_institution": group_by("institution"),
            "records": evaluated,
            "unmatched": unmatched,
        }


class ScopedMemoryStore:
    """Lazy SQLite long-term research memory with personal/team isolation and revocation scrubbing."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scoped_memories (
                memory_id TEXT PRIMARY KEY,
                scope TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                team_id TEXT,
                source_doc_id TEXT,
                subject_id TEXT,
                memory_type TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_revocations (
                revocation_id TEXT PRIMARY KEY,
                target_type TEXT NOT NULL,
                target_id TEXT NOT NULL,
                reason TEXT NOT NULL,
                revoked_at TEXT NOT NULL
            )
            """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_scope_owner ON scoped_memories(scope, owner_id)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_team ON scoped_memories(team_id)")
        return conn

    def store_memory(
        self,
        *,
        scope: str,
        owner_id: str,
        content: str,
        team_id: str | None = None,
        source_doc_id: str | None = None,
        subject_id: str | None = None,
        memory_type: str = "research_note",
        is_ephemeral: bool = False,
        memory_id: str | None = None,
    ) -> dict[str, Any]:
        if is_ephemeral:
            raise PlatformV3Error(
                "临时会话讨论不得写入长期记忆库",
                code="ephemeral_memory_not_persisted",
                status=400,
            )
        if scope not in {"personal", "team"}:
            raise PlatformV3Error(
                "记忆作用域仅支持 personal 或 team", code="invalid_memory_scope", status=400
            )
        if not owner_id.strip() or not content.strip():
            raise PlatformV3Error("owner_id 与 content 不能为空", code="invalid_memory", status=400)
        if scope == "team" and not (team_id and team_id.strip()):
            raise PlatformV3Error("team 记忆必须指定 team_id", code="team_id_required", status=400)
        if scope == "personal" and team_id:
            raise PlatformV3Error(
                "personal 记忆不得绑定 team_id", code="personal_memory_no_team", status=400
            )

        mid = memory_id or f"mem-{uuid4().hex[:16]}"
        created = _iso_utc(datetime.now(UTC))
        with self._connect() as conn:
            revoked_user = conn.execute(
                "SELECT 1 FROM memory_revocations WHERE target_type = 'user' AND target_id = ?",
                (owner_id.strip(),),
            ).fetchone()
            if revoked_user:
                raise PlatformV3Error(
                    "该用户长期记忆权限已撤销", code="memory_source_revoked", status=403
                )
            if source_doc_id:
                revoked_doc = conn.execute(
                    "SELECT 1 FROM memory_revocations WHERE target_type = 'doc' AND target_id = ?",
                    (source_doc_id.strip(),),
                ).fetchone()
                if revoked_doc:
                    raise PlatformV3Error(
                        "来源资料已撤权，禁止写入长期记忆",
                        code="memory_source_revoked",
                        status=403,
                    )
            conn.execute(
                """
                INSERT OR REPLACE INTO scoped_memories (
                    memory_id, scope, owner_id, team_id, source_doc_id,
                    subject_id, memory_type, content, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    scope,
                    owner_id.strip(),
                    team_id.strip() if team_id else None,
                    source_doc_id.strip() if source_doc_id else None,
                    subject_id.strip() if subject_id else None,
                    memory_type.strip() or "research_note",
                    content.strip(),
                    created,
                ),
            )
        return {
            "memory_id": mid,
            "scope": scope,
            "owner_id": owner_id.strip(),
            "team_id": team_id.strip() if team_id else None,
            "source_doc_id": source_doc_id.strip() if source_doc_id else None,
            "subject_id": subject_id.strip() if subject_id else None,
            "memory_type": memory_type.strip() or "research_note",
            "content": content.strip(),
            "created_at": created,
        }

    def query_memories(
        self,
        *,
        actor_id: str,
        team_ids: list[str] | tuple[str, ...] = (),
        scope: str | None = None,
        subject_id: str | None = None,
        q: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if not actor_id.strip():
            raise PlatformV3Error(
                "查询长期记忆必须提供 actor_id", code="actor_required", status=403
            )
        if scope is not None and scope not in {"personal", "team"}:
            raise PlatformV3Error("无效记忆作用域", code="invalid_memory_scope", status=400)
        if not self.db_path.exists():
            return []

        allowed_teams = {t.strip() for t in team_ids if t and t.strip()}
        with self._connect() as conn:
            revoked_users = {
                r["target_id"]
                for r in conn.execute(
                    "SELECT target_id FROM memory_revocations WHERE target_type = 'user'"
                ).fetchall()
            }
            revoked_docs = {
                r["target_id"]
                for r in conn.execute(
                    "SELECT target_id FROM memory_revocations WHERE target_type = 'doc'"
                ).fetchall()
            }
            revoked_memories = {
                r["target_id"]
                for r in conn.execute(
                    "SELECT target_id FROM memory_revocations WHERE target_type = 'memory'"
                ).fetchall()
            }
            if actor_id.strip() in revoked_users:
                return []

            rows = conn.execute(
                "SELECT * FROM scoped_memories ORDER BY created_at DESC, memory_id ASC"
            ).fetchall()

        keyword = q.strip().casefold() if q else None
        results: list[dict[str, Any]] = []
        for row in rows:
            if row["memory_id"] in revoked_memories:
                continue
            if row["owner_id"] in revoked_users:
                continue
            if row["source_doc_id"] and row["source_doc_id"] in revoked_docs:
                continue
            if scope and row["scope"] != scope:
                continue
            if row["scope"] == "personal" and row["owner_id"] != actor_id.strip():
                continue
            if row["scope"] == "team" and row["team_id"] not in allowed_teams:
                continue
            if subject_id and row["subject_id"] != subject_id:
                continue
            if keyword and keyword not in row["content"].casefold():
                continue
            results.append(dict(row))
            if len(results) >= limit:
                break
        return results

    def revoke(
        self,
        *,
        target_type: str,
        target_id: str,
        reason: str = "access_revoked",
    ) -> dict[str, Any]:
        if target_type not in {"user", "doc", "memory"}:
            raise PlatformV3Error(
                "撤权目标类型仅支持 user、doc 或 memory",
                code="invalid_revocation_target",
                status=400,
            )
        tid = target_id.strip()
        if not tid:
            raise PlatformV3Error(
                "撤权目标 ID 不能为空", code="invalid_revocation_target", status=400
            )
        rid = f"rev-{uuid4().hex[:16]}"
        now = _iso_utc(datetime.now(UTC))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_revocations (revocation_id, target_type, target_id, reason, revoked_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rid, target_type, tid, reason.strip() or "access_revoked", now),
            )
            column = {"user": "owner_id", "doc": "source_doc_id", "memory": "memory_id"}[
                target_type
            ]
            cursor = conn.execute(f"DELETE FROM scoped_memories WHERE {column} = ?", (tid,))
            scrubbed = cursor.rowcount
        log.info(
            "p3_memory_revoked_and_scrubbed",
            target_type=target_type,
            scrubbed_count=scrubbed,
        )
        return {
            "revocation_id": rid,
            "target_type": target_type,
            "target_id": tid,
            "reason": reason.strip() or "access_revoked",
            "revoked_at": now,
            "scrubbed_count": scrubbed,
        }


class KnowledgeDepthService:
    """Facade for R23.5 Knowledge Depth capabilities (zero I/O in ``__init__``)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.parsers = DeepParserRegistry()
        self.graph = TemporalRelationGraph(self.root / "knowledge_graph.sqlite3")
        self.forecasts = ReportForecastEvaluator()
        self.memory = ScopedMemoryStore(self.root / "research_memory.sqlite3")


__all__ = [
    "AsrTranscriptAdapter",
    "DeepParserRegistry",
    "ExcelFormulaParserAdapter",
    "KnowledgeDepthService",
    "OcrPageBlockAdapter",
    "ReportForecastEvaluator",
    "ScopedMemoryStore",
    "TemporalRelationGraph",
    "extract_formula_references",
]
