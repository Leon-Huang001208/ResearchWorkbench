"""Generate structured DataHub tool documentation from docs/manual/pages/reference-datahub-tools.md.

Single source of truth: docs/manual/pages/reference-datahub-tools.md + app/research_web/runtime/datahub-tools-schema.json.
Writes app/research_web/runtime/datahub-tools-docs.json for runtime/UI consumption (shipped inside the wheel).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REFERENCE_MD = ROOT / "docs" / "manual" / "pages" / "reference-datahub-tools.md"
SCHEMA_JSON = ROOT / "app" / "research_web" / "runtime" / "datahub-tools-schema.json"
OUTPUT_JSON = ROOT / "app" / "research_web" / "runtime" / "datahub-tools-docs.json"


def _strip_md(text: str) -> str:
    """Convert light inline markdown (backticks, bold, escaped pipes) to clean display text."""
    cleaned = text.replace("\\|", "|")
    cleaned = re.sub(r"`([^`]*)`", r"\1", cleaned)
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_md_table(block: str) -> list[list[str]]:
    """Parse the first markdown pipe table inside a section block into rows of cells."""
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    table_lines: list[str] = []
    in_table = False
    for line in lines:
        if line.startswith("|") and line.endswith("|"):
            in_table = True
            table_lines.append(line)
        elif in_table:
            break
    if len(table_lines) < 3:
        return []

    def split_row(row: str) -> list[str]:
        inner = row.strip("|")
        parts = re.split(r"(?<!\\)\|", inner)
        return [_strip_md(part) for part in parts]

    # Skip header row (0) and separator row (1)
    return [split_row(line) for line in table_lines[2:]]


def _extract_subsection(section: str, heading_prefix: str) -> str:
    pattern = re.compile(
        rf"(?m)^####\s+{re.escape(heading_prefix)}[^\n]*\n(.*?)(?=^####\s+|^---\s*$|\Z)",
        re.DOTALL,
    )
    match = pattern.search(section)
    return match.group(1).strip() if match else ""


def _extract_code_block(block: str, lang: str = "") -> str:
    pattern = re.compile(rf"```{re.escape(lang)}\s*\n(.*?)\n```", re.DOTALL)
    match = pattern.search(block)
    if match:
        return match.group(1).strip()
    fallback = re.search(r"```[a-zA-Z0-9_-]*\s*\n(.*?)\n```", block, re.DOTALL)
    return fallback.group(1).strip() if fallback else ""


def _extract_overview(section: str) -> str:
    """Extract the prose paragraph between the signature code block and the first #### heading."""
    body = re.sub(r"^###\s+[a-z0-9_]+\s*\n", "", section, count=1)
    body = re.sub(r"```python\s*\n.*?\n```\s*", "", body, count=1, flags=re.DOTALL)
    before_sub = re.split(r"(?m)^####\s+", body, maxsplit=1)[0].strip()
    paragraphs = [
        _strip_md(p)
        for p in re.split(r"\n\s*\n", before_sub)
        if p.strip() and not p.strip().startswith("---")
    ]
    overview = " ".join(paragraphs).strip()
    overview = re.sub(
        r"\s*具体数据源与凭据约束见下方「底层已接入数据源」。\s*$", "", overview
    ).strip()
    return overview


def _clean_card_summary(raw: str) -> str:
    """Clean one-line business summary for compact UI cards."""
    text = _strip_md(raw)
    text = re.sub(r"（credential_required[^）]*）", "", text)
    text = re.sub(r"\(credential_required[^)]*\)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def build_docs_payload(reference_md: str, schema_doc: dict[str, Any]) -> dict[str, Any]:
    schema_tools = schema_doc.get("tools")
    if not isinstance(schema_tools, dict):
        raise TypeError("datahub-tools-schema.json missing tools object")

    table_summaries: dict[str, str] = {}
    for match in re.finditer(
        r"^\|\s*`([a-z0-9_]+)`\s*\|\s*(.+?)\s*\|$", reference_md, re.MULTILINE
    ):
        table_summaries[match.group(1)] = match.group(2)

    sections_raw = re.split(r"(?m)^(?=### [a-z0-9_]+\s*$)", reference_md)
    section_by_tool: dict[str, str] = {}
    for chunk in sections_raw:
        header = re.match(r"^### ([a-z0-9_]+)\s*$", chunk, re.MULTILINE)
        if header:
            section_by_tool[header.group(1)] = chunk

    tools_out: dict[str, Any] = {}
    missing: list[str] = []
    for tool_id, schema_entry in schema_tools.items():
        section = section_by_tool.get(tool_id)
        if not section:
            missing.append(tool_id)
            continue
        overview = _extract_overview(section)
        raw_summary = (
            table_summaries.get(tool_id) or overview or str(schema_entry.get("description") or "")
        )
        summary = _clean_card_summary(raw_summary)

        params_block = _extract_subsection(section, "输入参数")
        returns_block = _extract_subsection(section, "返回字段")
        example_block = _extract_subsection(section, "调用示例")
        providers_block = _extract_subsection(section, "底层已接入数据源")

        parameters = [
            {
                "name": row[0],
                "type": row[1] if len(row) > 1 else "",
                "required": row[2] if len(row) > 2 else "",
                "constraint": row[3] if len(row) > 3 else "",
                "description": row[4] if len(row) > 4 else "",
            }
            for row in _parse_md_table(params_block)
            if row and row[0]
        ]

        returns = [
            {
                "name": row[0],
                "type": row[1] if len(row) > 1 else "",
                "unit": row[2] if len(row) > 2 else "",
                "description": row[3] if len(row) > 3 else "",
            }
            for row in _parse_md_table(returns_block)
            if row and row[0]
        ]

        providers = [
            {
                "priority": row[0],
                "source_id": row[1] if len(row) > 1 else "",
                "credential": row[2] if len(row) > 2 else "",
                "coverage": row[3] if len(row) > 3 else "",
                "fields": row[4] if len(row) > 4 else "",
                "limitations": row[5] if len(row) > 5 else "",
            }
            for row in _parse_md_table(providers_block)
            if row and row[0]
        ]

        example = _extract_code_block(example_block, "json")

        tools_out[tool_id] = {
            "summary": summary,
            "overview": overview or summary,
            "parameters": parameters,
            "returns": returns,
            "providers": providers,
            "example": example,
        }

    if missing:
        raise ValueError(
            f"Missing tool documentation in reference-datahub-tools.md: {', '.join(sorted(missing))}"
        )

    return {
        "schema_version": 1,
        "source": "docs/manual/pages/reference-datahub-tools.md",
        "tool_count": len(tools_out),
        "tools": tools_out,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate DataHub tool docs JSON from reference-datahub-tools.md"
    )
    parser.add_argument("--check", action="store_true", help="Fail if output JSON is out of date")
    args = parser.parse_args(argv)

    reference_md = REFERENCE_MD.read_text(encoding="utf-8")
    schema_doc = json.loads(SCHEMA_JSON.read_text(encoding="utf-8"))
    payload = build_docs_payload(reference_md, schema_doc)
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    if args.check:
        if not OUTPUT_JSON.exists():
            print(f"Missing generated file: {OUTPUT_JSON}", file=sys.stderr)
            return 1
        current = OUTPUT_JSON.read_text(encoding="utf-8")
        if current != rendered:
            print(
                f"{OUTPUT_JSON} is out of date; run python3 scripts/generate_datahub_tool_docs.py",
                file=sys.stderr,
            )
            return 1
        print(f"Verified {OUTPUT_JSON.relative_to(ROOT)} ({payload['tool_count']} tools)")
        return 0

    OUTPUT_JSON.write_text(rendered, encoding="utf-8")
    print(
        f"Generated {OUTPUT_JSON.relative_to(ROOT)} ({payload['tool_count']} tools, {len(rendered)} bytes)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
