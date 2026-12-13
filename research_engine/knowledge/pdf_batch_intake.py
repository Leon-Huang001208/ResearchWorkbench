"""L0 zero-Token batch PDF intake, SHA-256 deduplication, and value-triage pipeline for research-wiki."""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Any

from app.research_web.llm_wiki.graph_schema import (
    get_wiki_logger,
    split_frontmatter,
    utc_now_iso,
)
from app.research_web.llm_wiki.graph_vault import (
    init_research_wiki,
    verify_workdisk_volume_uuid,
)
from app.research_web.llm_wiki.wiki_index import rebuild_wiki_index
from app.research_web.research_skills.mineru_pdf_intake import (
    PdfExtractionResult,
    compute_file_sha256,
    extract_pdf_local,
    write_pdf_provenance_card,
)

log = get_wiki_logger(__name__)

DEFAULT_ARCHIVE_DIR = Path("/Volumes/WorkDisk/Data/RWB/crawlers-zq-archive-20261127")
DEFAULT_WIKI_ROOT = Path("/Volumes/WorkDisk/Data/RWB/research-wiki")


def load_archive_metadata(archive_dir: Path) -> dict[str, dict[str, Any]]:
    """Read optional pdf_metadata/*_metadata.json sidecars (strictly read-only)."""
    meta_dir = archive_dir / "pdf_metadata"
    by_filename: dict[str, dict[str, Any]] = {}
    if not meta_dir.is_dir():
        return by_filename
    for mf in sorted(meta_dir.glob("*_metadata.json")):
        try:
            payload = json.loads(mf.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("pdf_metadata_parse_skipped", file=str(mf), error=str(exc))
            continue
        if not isinstance(payload, dict):
            continue
        raw_fp = str(payload.get("file_path") or "")
        name = Path(raw_fp).name if raw_fp else str(payload.get("title") or "")
        if name and name not in by_filename:
            by_filename[name] = payload
    return by_filename


def _discover_and_deduplicate_pdfs(
    source_dir: Path,
    *,
    limit: int | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    """Scan read-only archive PDFs, compute exact SHA-256, and collapse identical copies."""
    pdf_root = source_dir / "pdfs" if (source_dir / "pdfs").is_dir() else source_dir
    all_pdfs = sorted(pdf_root.rglob("*.pdf"))
    if limit is not None and limit > 0:
        all_pdfs = all_pdfs[:limit]

    meta_by_name = load_archive_metadata(source_dir)
    by_sha: dict[str, dict[str, Any]] = {}
    hash_errors: list[dict[str, Any]] = []

    for pdf_path in all_pdfs:
        try:
            sha = compute_file_sha256(pdf_path)
        except OSError as exc:
            hash_errors.append(
                {
                    "pdf_path": str(pdf_path),
                    "sha256": "",
                    "broker": pdf_path.parent.name,
                    "title": pdf_path.stem,
                    "publish_date": "",
                    "duplicate_paths": [],
                    "meta": {},
                    "hash_error": str(exc),
                }
            )
            continue

        sidecar = meta_by_name.get(pdf_path.name, {})
        if sha not in by_sha:
            by_sha[sha] = {
                "pdf_path": str(pdf_path),
                "sha256": sha,
                "broker": str(sidecar.get("broker") or pdf_path.parent.name),
                "title": pdf_path.stem,
                "publish_date": str(sidecar.get("publish_date") or ""),
                "duplicate_paths": [],
                "meta": {
                    "obj_id": sidecar.get("obj_id"),
                    "download_date": sidecar.get("download_date"),
                    "file_size": pdf_path.stat().st_size,
                },
                "hash_error": "",
            }
        else:
            by_sha[sha]["duplicate_paths"].append(str(pdf_path))

    unique_jobs = list(by_sha.values()) + hash_errors
    duplicate_count = sum(len(job["duplicate_paths"]) for job in by_sha.values())
    return unique_jobs, len(all_pdfs), duplicate_count


def _process_single_pdf_job(args: dict[str, Any]) -> dict[str, Any]:
    """Isolated worker entry point for one unique PDF."""
    pdf_path = Path(args["pdf_path"])
    vault_root = Path(args["vault_root"])
    sha = str(args["sha256"])
    doc_id = f"src_{sha[:16]}" if sha else f"src_err_{abs(hash(str(pdf_path))) % 10**12}"

    if args.get("hash_error"):
        return {
            "status": "failed",
            "source_path": str(pdf_path),
            "source_sha256": "",
            "doc_id": doc_id,
            "atom_id": "",
            "title": args.get("title", pdf_path.stem),
            "broker": args.get("broker", pdf_path.parent.name),
            "publish_date": "",
            "page_count": 0,
            "char_count": 0,
            "table_count": 0,
            "chart_count": 0,
            "is_scanned": False,
            "value_tier": "P3_morning_noise",
            "report_type": "failed",
            "sw1": "",
            "detected_codes": [],
            "duplicate_paths": [],
            "error": f"hash_error:{args['hash_error']}",
            "provenance_card_path": "",
            "markdown_path": "",
        }

    derived_dir = vault_root / "00-intake" / "derived" / sha[:16]
    try:
        result: PdfExtractionResult = extract_pdf_local(
            pdf_path,
            derived_dir,
            max_table_pages=int(args.get("max_table_pages", 20)),
            max_charts=int(args.get("max_charts", 4)),
            render_dpi=int(args.get("render_dpi", 110)),
            engine="auto_l0",
            broker=str(args.get("broker", "")),
            title=str(args.get("title", "")),
            publish_date=str(args.get("publish_date", "")),
            source_sha256=sha,
        )
        card_path = write_pdf_provenance_card(
            vault_root,
            result,
            duplicate_paths=list(args.get("duplicate_paths") or []),
            extra_meta=dict(args.get("meta") or {}),
        )
        record = asdict(result)
        record["provenance_card_path"] = str(card_path)
        record["table_count"] = len(result.table_paths)
        record["chart_count"] = len(result.chart_paths)
        record["duplicate_paths"] = list(args.get("duplicate_paths") or [])
        record["duplicate_count"] = len(record["duplicate_paths"])
        return record
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        return {
            "status": "failed",
            "source_path": str(pdf_path),
            "source_sha256": sha,
            "doc_id": doc_id,
            "atom_id": "",
            "title": args.get("title", pdf_path.stem),
            "broker": args.get("broker", pdf_path.parent.name),
            "publish_date": args.get("publish_date", ""),
            "page_count": 0,
            "char_count": 0,
            "table_count": 0,
            "chart_count": 0,
            "is_scanned": False,
            "value_tier": "P3_morning_noise",
            "report_type": "failed",
            "sw1": "",
            "detected_codes": [],
            "duplicate_paths": list(args.get("duplicate_paths") or []),
            "duplicate_count": len(args.get("duplicate_paths") or []),
            "error": f"worker_exception:{exc}",
            "provenance_card_path": "",
            "markdown_path": "",
        }


def _try_load_resumed_record(vault_root: Path, job: dict[str, Any]) -> dict[str, Any] | None:
    """Reuse an intact previously completed provenance card + derived dir when resuming."""
    sha = str(job.get("sha256") or "")
    if not sha or job.get("hash_error"):
        return None
    doc_id = f"src_{sha[:16]}"
    card_path = vault_root / "00-intake" / "sources" / f"{doc_id}.md"
    derived_dir = vault_root / "00-intake" / "derived" / sha[:16]
    md_path = derived_dir / "content.md"
    if not (card_path.is_file() and md_path.is_file()):
        return None
    try:
        meta, _ = split_frontmatter(card_path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    status = str(meta.get("extraction_status") or "")
    if str(meta.get("source_sha256") or "") != sha or status not in ("ok", "scanned_low_text"):
        return None
    tables_dir = derived_dir / "tables"
    charts_dir = derived_dir / "charts"
    table_count = (
        len(list(tables_dir.glob("*.csv")))
        if tables_dir.is_dir()
        else int(meta.get("table_count") or 0)
    )
    chart_count = (
        len(list(charts_dir.glob("*.png")))
        if charts_dir.is_dir()
        else int(meta.get("chart_count") or 0)
    )
    dups = list(job.get("duplicate_paths") or [])
    return {
        "status": status,
        "source_path": str(meta.get("source_path") or job["pdf_path"]),
        "source_sha256": sha,
        "doc_id": doc_id,
        "atom_id": str(meta.get("atom_id") or ""),
        "title": str(meta.get("title") or job.get("title", "")),
        "broker": str(meta.get("broker") or job.get("broker", "")),
        "publish_date": str(meta.get("publish_date") or ""),
        "page_count": int(meta.get("page_count") or 0),
        "char_count": int(meta.get("char_count") or 0),
        "table_count": table_count,
        "chart_count": chart_count,
        "is_scanned": bool(meta.get("is_scanned", status == "scanned_low_text")),
        "value_tier": str(meta.get("value_tier") or "P2_tracking_brief"),
        "report_type": str(meta.get("report_type") or "general_report"),
        "sw1": str(meta.get("sw1") or ""),
        "detected_codes": list(meta.get("entities") or []),
        "duplicate_paths": dups,
        "duplicate_count": len(dups),
        "error": "",
        "provenance_card_path": str(card_path),
        "markdown_path": str(md_path),
        "resumed": True,
    }


def run_pdf_batch_intake(
    source_dir: Path = DEFAULT_ARCHIVE_DIR,
    vault_root: Path = DEFAULT_WIKI_ROOT,
    *,
    workers: int = 6,
    max_table_pages: int = 20,
    max_charts: int = 4,
    render_dpi: int = 110,
    limit: int | None = None,
    init_vault_if_missing: bool = True,
    rebuild_index: bool = True,
    resume_existing: bool = True,
) -> dict[str, Any]:
    """Run L0 zero-Token batch PDF extraction + deduplication + value triage into research-wiki."""
    t0 = time.perf_counter()
    if not source_dir.is_dir():
        raise FileNotFoundError(f"pdf_archive_dir_missing:{source_dir}")
    verify_workdisk_volume_uuid(vault_root)

    if init_vault_if_missing:
        init_research_wiki(vault_root, dry_run=False, seed_sw1=True, build_index=False)

    jobs, total_scanned, exact_duplicates = _discover_and_deduplicate_pdfs(source_dir, limit=limit)
    t_hash = round(time.perf_counter() - t0, 2)

    results: list[dict[str, Any]] = []
    pending_jobs: list[dict[str, Any]] = []
    for job in jobs:
        job["vault_root"] = str(vault_root)
        job["max_table_pages"] = max_table_pages
        job["max_charts"] = max_charts
        job["render_dpi"] = render_dpi
        if resume_existing:
            resumed = _try_load_resumed_record(vault_root, job)
            if resumed is not None:
                results.append(resumed)
                continue
        pending_jobs.append(job)

    resumed_count = len(results)
    log.info(
        "pdf_batch_intake_discovered",
        total_scanned=total_scanned,
        unique_jobs=len(jobs),
        exact_duplicates=exact_duplicates,
        resumed_count=resumed_count,
        pending_count=len(pending_jobs),
        hash_elapsed_s=t_hash,
    )

    bounded_workers = max(1, min(workers, 8))
    if bounded_workers == 1 or len(pending_jobs) <= 2:
        for job in pending_jobs:
            results.append(_process_single_pdf_job(job))
    elif pending_jobs:
        with ProcessPoolExecutor(max_workers=bounded_workers) as pool:
            futures = [pool.submit(_process_single_pdf_job, job) for job in pending_jobs]
            for done_count, fut in enumerate(as_completed(futures), start=1):
                results.append(fut.result())
                if done_count % 50 == 0 or done_count == len(pending_jobs):
                    log.info(
                        "pdf_batch_intake_progress",
                        completed=resumed_count + done_count,
                        total=len(jobs),
                        elapsed_s=round(time.perf_counter() - t0, 1),
                    )

    results.sort(
        key=lambda r: (r.get("value_tier", "P9"), -int(r.get("page_count", 0)), r.get("doc_id", ""))
    )

    status_counts = Counter(r.get("status", "failed") for r in results)
    tier_counts = Counter(r.get("value_tier", "P3_morning_noise") for r in results)
    broker_counts = Counter(r.get("broker", "unknown") for r in results)
    sw1_counts = Counter(r.get("sw1") or "未分类" for r in results)

    total_pages = sum(int(r.get("page_count", 0)) for r in results)
    total_chars = sum(int(r.get("char_count", 0)) for r in results)
    total_tables = sum(int(r.get("table_count", 0)) for r in results)
    total_charts = sum(int(r.get("chart_count", 0)) for r in results)

    failed_items = [
        {
            "doc_id": r.get("doc_id"),
            "source_path": r.get("source_path"),
            "broker": r.get("broker"),
            "error": r.get("error", ""),
        }
        for r in results
        if r.get("status") == "failed"
    ]
    scanned_items = [
        {
            "doc_id": r.get("doc_id"),
            "source_path": r.get("source_path"),
            "broker": r.get("broker"),
            "title": r.get("title"),
            "page_count": r.get("page_count", 0),
            "char_count": r.get("char_count", 0),
        }
        for r in results
        if r.get("status") == "scanned_low_text"
    ]

    index_stats = rebuild_wiki_index(vault_root) if rebuild_index else None
    elapsed_s = round(time.perf_counter() - t0, 2)

    summary: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "source_dir": str(source_dir),
        "vault_root": str(vault_root),
        "workers": bounded_workers,
        "total_pdfs_scanned": total_scanned,
        "unique_sha256_count": len(jobs),
        "exact_duplicate_count": exact_duplicates,
        "resumed_reused_count": resumed_count,
        "succeeded_ok": status_counts.get("ok", 0),
        "scanned_low_text_count": status_counts.get("scanned_low_text", 0),
        "failed_count": status_counts.get("failed", 0),
        "total_pages_extracted": total_pages,
        "total_chars_extracted": total_chars,
        "total_tables_csv": total_tables,
        "total_charts_png": total_charts,
        "value_tier_counts": dict(sorted(tier_counts.items())),
        "broker_counts": dict(broker_counts.most_common()),
        "sw1_top_counts": dict(sw1_counts.most_common(20)),
        "hash_elapsed_s": t_hash,
        "total_elapsed_s": elapsed_s,
        "index_stats": index_stats,
        "failed_items": failed_items,
        "scanned_items": scanned_items,
    }

    intake_dir = vault_root / "00-intake"
    intake_dir.mkdir(parents=True, exist_ok=True)

    # 1. Full manifest JSON (without bulky per-table path arrays)
    compact_docs = [
        {
            "doc_id": r.get("doc_id"),
            "atom_id": r.get("atom_id"),
            "source_sha256": r.get("source_sha256"),
            "source_path": r.get("source_path"),
            "broker": r.get("broker"),
            "title": r.get("title"),
            "publish_date": r.get("publish_date"),
            "sw1": r.get("sw1"),
            "detected_codes": list(r.get("detected_codes") or []),
            "value_tier": r.get("value_tier"),
            "report_type": r.get("report_type"),
            "status": r.get("status"),
            "page_count": r.get("page_count", 0),
            "char_count": r.get("char_count", 0),
            "table_count": r.get("table_count", 0),
            "chart_count": r.get("chart_count", 0),
            "duplicate_count": r.get("duplicate_count", 0),
            "provenance_card_path": r.get("provenance_card_path", ""),
            "markdown_path": r.get("markdown_path", ""),
            "error": r.get("error", ""),
        }
        for r in results
    ]
    manifest_path = intake_dir / "pdf-intake-manifest.json"
    manifest_path.write_text(
        json.dumps({"summary": summary, "documents": compact_docs}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 2. Value triage reading queue JSON
    triage_queue = {
        "generated_at": summary["generated_at"],
        "counts": summary["value_tier_counts"],
        "P0_deep_framework": [
            d
            for d in compact_docs
            if d["value_tier"] == "P0_deep_framework" and d["status"] == "ok"
        ],
        "P1_sector_company": [
            d
            for d in compact_docs
            if d["value_tier"] == "P1_sector_company" and d["status"] == "ok"
        ],
        "P2_tracking_brief": [
            d
            for d in compact_docs
            if d["value_tier"] == "P2_tracking_brief" and d["status"] == "ok"
        ],
        "P3_morning_noise": [
            d for d in compact_docs if d["value_tier"] == "P3_morning_noise" and d["status"] == "ok"
        ],
        "scanned_ocr_queue": scanned_items,
        "failed_queue": failed_items,
    }
    triage_path = intake_dir / "value-triage-queue.json"
    triage_path.write_text(json.dumps(triage_queue, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3. Human-readable audit summary Markdown
    audit_md_lines = [
        "# 本地 PDF 研报 L0 零 Token 批处理审计报告",
        "",
        f"- **生成时间**: `{summary['generated_at']}`",
        f"- **只读源目录**: `{source_dir}`（零原件拷贝，全部溯源卡引用只读原路径）",
        f"- **输出目录**: `{vault_root / '00-intake'}`",
        f"- **并发进程**: `{bounded_workers}` | **总耗时**: `{elapsed_s}s`（SHA-256 去重 `{t_hash}s`）",
        "",
        "## 核心统计",
        "",
        "| 指标 | 实测数量 |",
        "| :--- | ---: |",
        f"| 扫描 PDF 总数 | {total_scanned} |",
        f"| 唯一 SHA-256 文档数 | {len(jobs)} |",
        f"| 折叠完全重复副本数 | {exact_duplicates} |",
        f"| 正常结构化成功 (`ok`) | {summary['succeeded_ok']} |",
        f"| 扫描件 / 低文本密度 (`scanned_low_text`) | {summary['scanned_low_text_count']} |",
        f"| 解析失败 (`failed`) | {summary['failed_count']} |",
        f"| 抽取总页数 | {total_pages} |",
        f"| 抽取总字符数 | {total_chars:,} |",
        f"| 提取结构化表格 (CSV) | {total_tables} |",
        f"| 提取研报图表切图 (PNG) | {total_charts} |",
        "",
        "## 价值分级队列分布（L0 自动分拣）",
        "",
        "| 分级 | 数量 | 用途 |",
        "| :--- | ---: | :--- |",
        f"| `P0_deep_framework` | {tier_counts.get('P0_deep_framework', 0)} | 深度/专题/金工/周期框架（优先 L2 精读与图表四要素解构） |",
        f"| `P1_sector_company` | {tier_counts.get('P1_sector_company', 0)} | 行业与公司深度跟踪（L1 原子化拆条入库） |",
        f"| `P2_tracking_brief` | {tier_counts.get('P2_tracking_brief', 0)} | 周报/快评/事件跟踪（按需增量抽条） |",
        f"| `P3_morning_noise` | {tier_counts.get('P3_morning_noise', 0)} | 晨会/早报/简评/扫描件（默认过滤，不烧 Token） |",
        "",
    ]
    if scanned_items:
        audit_md_lines.append(
            f"## 扫描件 / 低文本密度清单（共 {len(scanned_items)} 份，待按需本地 MinerU OCR）"
        )
        for item in scanned_items[:50]:
            audit_md_lines.append(
                f"- `{item['doc_id']}` | {item['broker']} | {item['title']} (pages={item['page_count']}, chars={item['char_count']})"
            )
        if len(scanned_items) > 50:
            audit_md_lines.append(
                f"- ... 其余 {len(scanned_items) - 50} 份见 `value-triage-queue.json`"
            )
        audit_md_lines.append("")
    if failed_items:
        audit_md_lines.append(f"## 解析失败清单（共 {len(failed_items)} 份，如实留痕不虚报）")
        for item in failed_items:
            audit_md_lines.append(
                f"- `{item['doc_id']}` | {item['broker']} | `{item['source_path']}` | `{item['error']}`"
            )
        audit_md_lines.append("")

    audit_md_path = intake_dir / "pdf-audit-summary.md"
    audit_md_path.write_text("\n".join(audit_md_lines), encoding="utf-8")

    summary["manifest_path"] = str(manifest_path)
    summary["triage_queue_path"] = str(triage_path)
    summary["audit_summary_path"] = str(audit_md_path)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_ARCHIVE_DIR)
    parser.add_argument("--vault-root", type=Path, default=DEFAULT_WIKI_ROOT)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-table-pages", type=int, default=20)
    parser.add_argument("--max-charts", type=int, default=4)
    parser.add_argument("--render-dpi", type=int, default=110)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-rebuild-index", action="store_true")
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args()

    summary = run_pdf_batch_intake(
        source_dir=args.source_dir,
        vault_root=args.vault_root,
        workers=args.workers,
        max_table_pages=args.max_table_pages,
        max_charts=args.max_charts,
        render_dpi=args.render_dpi,
        limit=args.limit,
        rebuild_index=not args.no_rebuild_index,
        resume_existing=not args.no_resume,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
