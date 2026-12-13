"""Three-layer Obsidian-compatible research wiki: inbox -> raw -> wiki with strict audit."""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from .graph_schema import get_wiki_logger

log = get_wiki_logger(__name__)

SourceTier = Literal["official_filing", "datahub_snapshot", "broker_report", "meeting_note", "news"]
Disposition = Literal["parsed", "merged", "rejected"]

EQUITY_RESEARCH_TEMPLATES: dict[str, str] = {
    "company_onepager": "公司深度一页纸",
    "company_changes_divergence": "公司最新变化与核心分歧",
    "company_stance": "公司立场与观点",
    "industry_chain": "产业链",
    "industry": "行业",
    "pricing_framework": "定价框架",
    "source_note": "来源",
}

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


@dataclass(frozen=True)
class VaultAuditReport:
    passed: bool
    missing_raw_for_inbox: list[str] = field(default_factory=list)
    invalid_raw_frontmatter: list[str] = field(default_factory=list)
    dangling_wikilinks: list[str] = field(default_factory=list)
    orphan_wiki_pages: list[str] = field(default_factory=list)


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_slug(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("wiki_invalid_page_name")
    return cleaned


def init_vault(root: Path, *, dry_run: bool = True) -> dict[str, Any]:
    """Initialize inbox/raw/wiki layers and root control files without overwriting existing files."""
    planned_dirs = [root / "inbox", root / "raw", root / "raw" / "数据快照", root / "wiki"]
    planned_files = {
        root
        / "SCHEMA.md": (
            "# Research Workbench Wiki Schema\n\n"
            "- `inbox/`: 不可变原件层，禁止修改或重命名。\n"
            "- `raw/`: 1:1 派生 Markdown，必须包含 `source_file`、`source_tier`、`disposition`。\n"
            "- `wiki/`: 增量编译知识页，使用 `[[wikilink]]` 互链，保留历史分歧不静默覆盖。\n"
            "- 信源分级：正式披露/DataHub 快照可引具体数字；纪要/新闻仅引逻辑与观点。\n"
        ),
        root / "index.md": "# Wiki Index\n\n",
        root / "log.md": "# Wiki Activity Log\n\n",
    }
    if dry_run:
        return {
            "dry_run": True,
            "root": str(root),
            "directories": [str(p) for p in planned_dirs],
            "files": [str(p) for p in planned_files],
        }
    for directory in planned_dirs:
        directory.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    for file_path, content in planned_files.items():
        if not file_path.exists():
            file_path.write_text(content, encoding="utf-8")
            created.append(str(file_path))
    log.info("llm_wiki_vault_initialized", root=str(root), created_count=len(created))
    return {"dry_run": False, "root": str(root), "created_files": created}


def _append_log(root: Path, action: str, detail: str) -> None:
    log_path = root / "log.md"
    if not log_path.exists():
        log_path.write_text("# Wiki Activity Log\n\n", encoding="utf-8")
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"- `{_utc_now()}` **{action}**: {detail}\n")


def ingest_weknora_source(
    root: Path,
    original_file: Path,
    extracted_markdown: str,
    *,
    source_tier: SourceTier = "broker_report",
    disposition: Disposition = "parsed",
) -> Path:
    """Copy an immutable original into inbox/ and emit its 1:1 derived raw/ Markdown note."""
    if not original_file.is_file():
        raise FileNotFoundError(f"weknora_original_missing:{original_file}")
    init_vault(root, dry_run=False)
    inbox_target = root / "inbox" / original_file.name
    if not inbox_target.exists():
        shutil.copy2(original_file, inbox_target)
    raw_name = f"{original_file.stem}.md"
    raw_path = root / "raw" / raw_name
    frontmatter = (
        "---\n"
        f"source_file: inbox/{original_file.name}\n"
        f"source_tier: {source_tier}\n"
        f"disposition: {disposition}\n"
        f"ingested_at: {_utc_now()}\n"
        "---\n\n"
    )
    raw_path.write_text(frontmatter + extracted_markdown.strip() + "\n", encoding="utf-8")
    _append_log(root, "ingest_weknora", f"{original_file.name} -> raw/{raw_name} ({source_tier})")
    log.info("llm_wiki_source_ingested", source_file=original_file.name, tier=source_tier)
    return raw_path


def ingest_datahub_snapshot(root: Path, snapshot_dir: Path, *, title: str | None = None) -> Path:
    """Project an immutable DataHub snapshot into raw/数据快照/ with full provenance."""
    init_vault(root, dry_run=False)
    rows_path = snapshot_dir / "rows.json"
    manifest_path = snapshot_dir / "manifest.json"
    if not rows_path.is_file():
        raise FileNotFoundError(f"datahub_snapshot_rows_missing:{rows_path}")
    rows = json.loads(rows_path.read_text(encoding="utf-8"))
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    )
    slug = _safe_slug(title or snapshot_dir.name)
    raw_path = root / "raw" / "数据快照" / f"{slug}.md"
    sample = rows[:5] if isinstance(rows, list) else []
    body = (
        "---\n"
        f"source_file: {rows_path}\n"
        "source_tier: datahub_snapshot\n"
        "disposition: parsed\n"
        f"snapshot_id: {manifest.get('snapshot_id', snapshot_dir.name)}\n"
        f"provider: {manifest.get('source', manifest.get('provider_id', 'rwb_datahub'))}\n"
        f"ingested_at: {_utc_now()}\n"
        "---\n\n"
        f"# DataHub 快照：{slug}\n\n"
        f"- 总行数：{len(rows) if isinstance(rows, list) else 0}\n"
        f"- 样例：\n\n```json\n{json.dumps(sample, ensure_ascii=False, indent=2)}\n```\n"
    )
    raw_path.write_text(body, encoding="utf-8")
    _append_log(root, "ingest_datahub_snapshot", f"{snapshot_dir.name} -> raw/数据快照/{slug}.md")
    log.info("llm_wiki_snapshot_ingested", snapshot=snapshot_dir.name)
    return raw_path


def compile_wiki_page(
    root: Path,
    page_name: str,
    *,
    template_type: str,
    content: str,
    related_links: list[str] | None = None,
    preserve_divergence: bool = True,
) -> Path:
    """Create or incrementally update a wiki page without silently overwriting prior views."""
    if template_type not in EQUITY_RESEARCH_TEMPLATES:
        raise ValueError(f"unknown_wiki_template:{template_type}")
    init_vault(root, dry_run=False)
    slug = _safe_slug(page_name)
    page_path = root / "wiki" / f"{slug}.md"
    links_md = " ".join(f"[[{_safe_slug(link)}]]" for link in (related_links or []))

    if page_path.exists() and preserve_divergence:
        existing = page_path.read_text(encoding="utf-8")
        addition = f"\n\n## 增量更新与分歧记录（{_utc_now()}）\n\n" f"{content.strip()}\n" + (
            f"\n关联：{links_md}\n" if links_md else ""
        )
        page_path.write_text(existing.rstrip() + addition, encoding="utf-8")
        action = "append_divergence"
    else:
        frontmatter = (
            "---\n"
            f"type: {template_type}\n"
            f"template_label: {EQUITY_RESEARCH_TEMPLATES[template_type]}\n"
            f"updated_at: {_utc_now()}\n"
            "---\n\n"
        )
        body = (
            frontmatter
            + f"# {page_name}\n\n{content.strip()}\n"
            + (f"\n## 关联页面\n\n{links_md}\n" if links_md else "")
        )
        page_path.write_text(body, encoding="utf-8")
        action = "create_page"

    index_path = root / "index.md"
    index_text = (
        index_path.read_text(encoding="utf-8") if index_path.exists() else "# Wiki Index\n\n"
    )
    entry = f"- [[{slug}]] ({EQUITY_RESEARCH_TEMPLATES[template_type]})"
    if f"[[{slug}]]" not in index_text:
        index_path.write_text(index_text.rstrip() + "\n" + entry + "\n", encoding="utf-8")

    _append_log(root, action, f"wiki/{slug}.md ({template_type})")
    log.info("llm_wiki_page_compiled", page=slug, action=action)
    return page_path


def audit_vault(root: Path) -> VaultAuditReport:
    """Read-only consistency audit across inbox/, raw/, and wiki/."""
    inbox_dir = root / "inbox"
    raw_dir = root / "raw"
    wiki_dir = root / "wiki"

    missing_raw: list[str] = []
    if inbox_dir.is_dir():
        for item in sorted(inbox_dir.iterdir()):
            if item.is_file() and not (raw_dir / f"{item.stem}.md").is_file():
                missing_raw.append(item.name)

    invalid_raw: list[str] = []
    if raw_dir.is_dir():
        for md in sorted(raw_dir.rglob("*.md")):
            text = md.read_text(encoding="utf-8")
            match = _FRONTMATTER_RE.match(text)
            fm = match.group(1) if match else ""
            if not all(key in fm for key in ("source_file:", "source_tier:", "disposition:")):
                invalid_raw.append(str(md.relative_to(root)))

    wiki_pages: dict[str, str] = {}
    if wiki_dir.is_dir():
        for md in sorted(wiki_dir.glob("*.md")):
            wiki_pages[md.stem] = md.read_text(encoding="utf-8")

    inbound: dict[str, int] = {name: 0 for name in wiki_pages}
    dangling: list[str] = []
    index_text = (
        (root / "index.md").read_text(encoding="utf-8") if (root / "index.md").is_file() else ""
    )
    for target in _WIKILINK_RE.findall(index_text):
        if target in inbound:
            inbound[target] += 1

    for name, text in wiki_pages.items():
        for target in _WIKILINK_RE.findall(text):
            if target not in wiki_pages:
                dangling.append(f"{name} -> [[{target}]]")
            elif target != name:
                inbound[target] += 1

    orphans = sorted(name for name, count in inbound.items() if count == 0)
    passed = not (missing_raw or invalid_raw or dangling or orphans)
    log.info(
        "llm_wiki_vault_audited",
        passed=passed,
        missing_raw=len(missing_raw),
        dangling=len(dangling),
        orphans=len(orphans),
    )
    return VaultAuditReport(
        passed=passed,
        missing_raw_for_inbox=missing_raw,
        invalid_raw_frontmatter=invalid_raw,
        dangling_wikilinks=dangling,
        orphan_wiki_pages=orphans,
    )


# V2 anti-avalanche research-wiki re-exports (backward-compatible extension)
from .graph_schema import (  # noqa: F401
    DAG_ROLLUP_LEVEL,
    SW1_INDUSTRIES,
    WIKI_DOMAINS,
    AtomicIntelCard,
    ChangeRoute,
    GraphAuditReport,
    RollupSummary,
    SearchHit,
    ThesisUpdateResult,
    compute_atom_id,
    format_wikilink,
)
from .graph_vault import (  # noqa: F401
    apply_one_hop_update,
    audit_research_wiki,
    create_wiki_node,
    init_research_wiki,
    reclassify_wiki_node,
    run_weekly_dag_rollup,
    submit_intake_atom,
)
from .wiki_index import (  # noqa: F401
    DEFAULT_INDEX_FILENAME,
    query_node_edges,
    rebuild_wiki_index,
    search_wiki_index,
)
