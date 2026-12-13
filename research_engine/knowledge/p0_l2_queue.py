"""V3-D.2: Persistent P0 Deep-Read Priority Queue & Daily Zhiqiu / XHS Incremental Sync.

Manages:
1. Persistent SQLite + JSON priority queue (`p0_l2_queue.sqlite` + `p0-l2-queue-manifest.json`
   under `<wiki_root>/00-intake/`) over `value-triage-queue.json` & `pdf-intake-manifest.json`
   for remaining `P0_deep_framework` reports not yet L2 deep-read.
2. Deterministic priority ranking by:
   (a) SW1 industry coverage gap (industries with fewer deep cards get priority boost),
   (b) Recency (`publish_date` descending),
   (c) Broker core depth (`char_count` / `page_count` + tier-1 research broker weight).
3. Idempotent state transitions (`pending -> scheduled -> in_progress -> completed | failed`)
   behind `schedule_daily_p0_l2_batch(wiki_root=..., db_path=..., budget=3, dry_run=True)`
   for `scripts/pit_lake_schedule.py::run_daily_post_close()`.
4. Daily Zhiqiu new-report L0 triage & incremental XHS red/black refresh
   (`sync_daily_zhiqiu_and_xhs_incremental()`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.research_web.llm_wiki.graph_schema import (
    SW1_INDUSTRIES,
    utc_now_iso,
)
from app.research_web.llm_wiki.graph_vault import verify_workdisk_volume_uuid
from app.research_web.research_skills.intake_pipeline import HotFolderIntakePipeline
from app.research_web.research_skills.kb_classify import classify_research_text
from research_engine import DB_PATH
from research_engine.knowledge.xhs_auditor import (
    DEFAULT_XHS_DB_PATH,
    audit_xhs_bloggers,
)

log = logging.getLogger(__name__)

DEFAULT_WIKI_ROOT = Path("/Volumes/WorkDisk/Data/RWB/research-wiki")

VALID_QUEUE_STATUSES: frozenset[str] = frozenset(
    {"pending", "scheduled", "in_progress", "completed", "failed"}
)
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"pending", "scheduled", "in_progress", "completed", "failed"}),
    "scheduled": frozenset({"scheduled", "in_progress", "completed", "failed", "pending"}),
    "in_progress": frozenset({"in_progress", "completed", "failed", "pending"}),
    "completed": frozenset({"completed"}),
    "failed": frozenset({"failed", "pending", "scheduled"}),
}

TIER1_RESEARCH_BROKERS: frozenset[str] = frozenset(
    {
        "中信证券",
        "中金公司",
        "国泰君安",
        "国泰海通",
        "华泰证券",
        "广发证券",
        "申万宏源",
        "申银万国",
        "兴业证券",
        "招商证券",
        "长江证券",
        "天风证券",
        "海通证券",
        "国信证券",
        "东方证券",
        "中信建投",
        "开源证券",
        "民生证券",
        "浙商证券",
        "东吴证券",
        "光大证券",
        "安信证券",
        "国投证券",
        "方正证券",
        "财通证券",
        "国金证券",
    }
)

_L2_SRC_RE = re.compile(r"\*\*来源\*\*:\s*`(src_[0-9a-f]+)`")
_DATE_YMD_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_EPOCH_ORD = date(2020, 1, 1).toordinal()


def _atomic_write_json(path: Path, payload: dict[str, Any], *, require_workdisk_uuid: bool) -> None:
    if require_workdisk_uuid:
        verify_workdisk_volume_uuid(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as tmp:
        tmp.write(json.dumps(payload, ensure_ascii=False, indent=2))
        tmp_name = tmp.name
    try:
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _resolve_queue_db_path(
    wiki_root: Path,
    db_path: Path | str | None = None,
    queue_db_path: Path | str | None = None,
) -> tuple[Path, Path | None]:
    """Disambiguate queue SQLite path vs research lake DB path safely.

    Milestone A calls `schedule_daily_p0_l2_batch(wiki_root=..., db_path=<research.sqlite3>, ...)`.
    Tests may also pass `db_path=<tmp_path/p0_l2_queue.sqlite>` directly.
    Returns `(resolved_queue_db_path, optional_lake_db_path)`.
    """
    if queue_db_path is not None:
        lake_p = Path(db_path) if db_path is not None else None
        return Path(queue_db_path), lake_p

    if db_path is not None:
        candidate = Path(db_path)
        name_lower = candidate.name.lower()
        if "queue" in name_lower or "p0_l2" in name_lower:
            return candidate, None
        return wiki_root / "00-intake" / "p0_l2_queue.sqlite", candidate

    return wiki_root / "00-intake" / "p0_l2_queue.sqlite", None


def _ensure_queue_schema(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS p0_l2_queue (
            doc_id TEXT PRIMARY KEY,
            source_sha256 TEXT,
            title TEXT NOT NULL,
            broker TEXT,
            publish_date TEXT,
            sw1 TEXT,
            page_count INTEGER DEFAULT 0,
            char_count INTEGER DEFAULT 0,
            markdown_path TEXT,
            provenance_card_path TEXT,
            source_path TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            priority_score REAL NOT NULL DEFAULT 0.0,
            coverage_gap_score REAL NOT NULL DEFAULT 0.0,
            recency_score REAL NOT NULL DEFAULT 0.0,
            broker_depth_score REAL NOT NULL DEFAULT 0.0,
            scheduled_batch_id TEXT,
            scheduled_at TEXT,
            completed_at TEXT,
            error TEXT,
            updated_at TEXT NOT NULL
        )
        """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_p0_l2_status_score ON p0_l2_queue(status, priority_score DESC)"
    )


def _scan_completed_l2_from_briefs(wiki_root: Path) -> set[str]:
    """Detect P0 `doc_id`s already recorded as `L2 ... 精读` in `00-intake/daily-briefs/*.md`."""
    completed: set[str] = set()
    briefs_dir = wiki_root / "00-intake" / "daily-briefs"
    if not briefs_dir.is_dir():
        return completed
    for md_path in sorted(briefs_dir.glob("*.md")):
        try:
            text = md_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for block in text.split("\n## "):
            if "L2" in block and "精读" in block:
                m = _L2_SRC_RE.search(block)
                if m:
                    completed.add(m.group(1))
    return completed


def _compute_sw1_coverage_counts(
    wiki_root: Path,
    completed_items: Sequence[dict[str, Any]],
) -> dict[str, int]:
    """Count existing deep-read coverage per SW1 industry from wiki industry notes & completed items."""
    counts: Counter[str] = Counter({ind_name: 0 for _, _, ind_name in SW1_INDUSTRIES})
    ind_dir = wiki_root / "03-industries"
    if ind_dir.is_dir():
        for md_path in sorted(ind_dir.glob("*.md")):
            try:
                content = md_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            matched_ind = ""
            for node_id, _ts_code, ind_name in SW1_INDUSTRIES:
                if (
                    md_path.stem in {node_id, f"ind_sw1_{ind_name}"}
                    or f"title: {ind_name}" in content
                    or f"# {ind_name}" in content
                    or f'"{ind_name}"' in content
                ):
                    matched_ind = ind_name
                    break
            if not matched_ind:
                continue
            unique_srcs = set(re.findall(r"src_[0-9a-f]{16}", content))
            l2_markers = len(re.findall(r"(?:L2精读|L2 深度精读|l2_specs=)", content))
            l2_hits = max(len(unique_srcs), l2_markers)
            if l2_hits > 0:
                counts[matched_ind] += l2_hits

    for item in completed_items:
        sw1 = str(item.get("sw1") or "").strip()
        if sw1:
            counts[sw1] += 1
    return dict(counts)


def _score_p0_item(
    item: dict[str, Any],
    *,
    sw1_coverage: dict[str, int],
) -> tuple[float, float, float, float]:
    """Return `(priority_score, coverage_gap_score, recency_score, broker_depth_score)`."""
    sw1 = str(item.get("sw1") or "").strip()
    if sw1 and sw1 != "未分类":
        covered = max(0, int(sw1_coverage.get(sw1, 0)))
        coverage_gap_score = round(25.0 / (1.0 + covered), 4)
    else:
        coverage_gap_score = 6.0

    pub_raw = str(item.get("publish_date") or "").strip()
    m_dt = _DATE_YMD_RE.search(pub_raw)
    if m_dt:
        try:
            d = date.fromisoformat(m_dt.group(1))
            recency_score = round(
                min(40.0, max(0.0, (d.toordinal() - _EPOCH_ORD) / 2555.0 * 40.0)),
                4,
            )
        except ValueError:
            recency_score = 0.0
    else:
        recency_score = 0.0

    broker = str(item.get("broker") or "").strip()
    if any(b in broker for b in TIER1_RESEARCH_BROKERS):
        broker_weight = 12.0
    elif broker and broker not in {"unknown", "未知", "未知机构", "pdfs"}:
        broker_weight = 4.0
    else:
        broker_weight = 0.0

    char_count = max(0, int(item.get("char_count") or 0))
    page_count = max(0, int(item.get("page_count") or 0))
    char_depth = min(12.0, math.log1p(char_count) / math.log1p(300_000) * 12.0)
    page_depth = min(6.0, (page_count / 20.0) * 6.0)
    broker_depth_score = round(broker_weight + char_depth + page_depth, 4)

    total = round(coverage_gap_score + recency_score + broker_depth_score, 4)
    return total, coverage_gap_score, recency_score, broker_depth_score


def _load_p0_candidates(
    wiki_root: Path,
    *,
    explicit_items: Sequence[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Load & deduplicate P0_deep_framework items from value-triage-queue.json & pdf-intake-manifest.json."""
    raw_candidates: list[dict[str, Any]] = []
    if explicit_items is not None:
        raw_candidates.extend(dict(x) for x in explicit_items if isinstance(x, dict))
    else:
        intake_dir = wiki_root / "00-intake"
        triage_path = intake_dir / "value-triage-queue.json"
        if triage_path.is_file():
            try:
                triage = json.loads(triage_path.read_text(encoding="utf-8"))
                if isinstance(triage, dict):
                    if isinstance(triage.get("P0_deep_framework"), list):
                        raw_candidates.extend(
                            x for x in triage["P0_deep_framework"] if isinstance(x, dict)
                        )
                    elif isinstance(triage.get("items"), list):
                        raw_candidates.extend(x for x in triage["items"] if isinstance(x, dict))
                elif isinstance(triage, list):
                    raw_candidates.extend(x for x in triage if isinstance(x, dict))
            except (OSError, json.JSONDecodeError) as exc:
                log.warning("p0_l2_queue_triage_read_failed error=%s", exc)

        manifest_path = intake_dir / "pdf-intake-manifest.json"
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                docs = manifest.get("documents") if isinstance(manifest, dict) else []
                if isinstance(docs, list):
                    raw_candidates.extend(x for x in docs if isinstance(x, dict))
            except (OSError, json.JSONDecodeError) as exc:
                log.warning("p0_l2_queue_manifest_read_failed error=%s", exc)

    deduped: dict[str, dict[str, Any]] = {}
    seen_shas: set[str] = set()
    for item in raw_candidates:
        tier = str(item.get("value_tier") or item.get("priority") or "").strip()
        if tier != "P0_deep_framework":
            continue
        status = str(item.get("status") or "ok")
        if status != "ok":
            continue
        doc_id = str(item.get("doc_id") or "").strip()
        sha = str(item.get("source_sha256") or "").strip()
        if not doc_id and sha:
            doc_id = f"src_{sha[:16]}"
        if not doc_id:
            continue
        if doc_id in deduped or (sha and sha in seen_shas):
            continue
        if sha:
            seen_shas.add(sha)
        normalized = dict(item)
        normalized["doc_id"] = doc_id
        deduped[doc_id] = normalized
    return list(deduped.values())


def schedule_daily_p0_l2_batch(
    *,
    wiki_root: Path | str = DEFAULT_WIKI_ROOT,
    db_path: Path | str | None = None,
    queue_db_path: Path | str | None = None,
    budget: int = 3,
    dry_run: bool = True,
    items: Sequence[dict[str, Any]] | None = None,
    completed_doc_ids: set[str] | None = None,
    batch_id: str | None = None,
) -> dict[str, Any]:
    """Sync P0 queue & deterministically select up to `budget` pending items for L2 deep-read.

    Idempotent across retries: completed/in_progress/scheduled items are never duplicated,
    and `dry_run=True` performs zero writes to SQLite or JSON manifest.
    """
    wiki_p = Path(wiki_root)
    qdb_path, _ = _resolve_queue_db_path(wiki_p, db_path=db_path, queue_db_path=queue_db_path)
    cap = max(0, int(budget))
    now = utc_now_iso()
    require_uuid = str(wiki_p).startswith("/Volumes/WorkDisk") or str(qdb_path).startswith(
        "/Volumes/WorkDisk"
    )

    candidates = _load_p0_candidates(wiki_p, explicit_items=items)
    completed_from_briefs = _scan_completed_l2_from_briefs(wiki_p)
    external_completed = set(completed_doc_ids or ()) | completed_from_briefs

    existing_rows: dict[str, dict[str, Any]] = {}
    if qdb_path.is_file():
        conn = sqlite3.connect(f"file:{qdb_path}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "p0_l2_queue" in tables:
                for r in conn.execute("SELECT * FROM p0_l2_queue").fetchall():
                    existing_rows[str(r["doc_id"])] = dict(r)
        finally:
            conn.close()

    completed_records = [
        r
        for r in existing_rows.values()
        if r.get("status") == "completed" or r.get("doc_id") in external_completed
    ]
    # Also include candidate metadata for external_completed if not yet in SQLite
    cand_by_id = {c["doc_id"]: c for c in candidates}
    for cid in external_completed:
        if cid not in existing_rows and cid in cand_by_id:
            completed_records.append(cand_by_id[cid])

    sw1_coverage = _compute_sw1_coverage_counts(wiki_p, completed_records)

    merged_records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for c in candidates:
        did = c["doc_id"]
        seen_ids.add(did)
        prev = existing_rows.get(did, {})
        status = str(prev.get("status") or "pending")
        if did in external_completed:
            status = "completed"
        score, gap_s, rec_s, dep_s = _score_p0_item(c, sw1_coverage=sw1_coverage)
        merged_records.append(
            {
                "doc_id": did,
                "source_sha256": str(c.get("source_sha256") or ""),
                "title": str(c.get("title") or did),
                "broker": str(c.get("broker") or ""),
                "publish_date": str(c.get("publish_date") or ""),
                "sw1": str(c.get("sw1") or ""),
                "page_count": int(c.get("page_count") or 0),
                "char_count": int(c.get("char_count") or 0),
                "markdown_path": str(c.get("markdown_path") or ""),
                "provenance_card_path": str(c.get("provenance_card_path") or ""),
                "source_path": str(c.get("source_path") or ""),
                "status": status,
                "priority_score": score,
                "coverage_gap_score": gap_s,
                "recency_score": rec_s,
                "broker_depth_score": dep_s,
                "scheduled_batch_id": prev.get("scheduled_batch_id"),
                "scheduled_at": prev.get("scheduled_at"),
                "completed_at": prev.get("completed_at")
                or (now if status == "completed" else None),
                "error": prev.get("error") or "",
                "updated_at": now,
            }
        )

    # Preserve any previously persisted rows not in current JSON snapshot (e.g., incremental Zhiqiu additions)
    for did, prev in existing_rows.items():
        if did in seen_ids:
            continue
        row_copy = dict(prev)
        if did in external_completed:
            row_copy["status"] = "completed"
            row_copy["completed_at"] = row_copy.get("completed_at") or now
        merged_records.append(row_copy)

    pending_items = [r for r in merged_records if r["status"] == "pending"]
    pending_items.sort(
        key=lambda r: (
            -float(r["priority_score"]),
            -int(
                date.fromisoformat(_DATE_YMD_RE.search(r["publish_date"]).group(1)).toordinal()
                if _DATE_YMD_RE.search(str(r.get("publish_date") or ""))
                else 0
            ),
            -int(r.get("page_count") or 0),
            str(r["doc_id"]),
        )
    )

    selected = pending_items[:cap]
    selected_ids = {r["doc_id"] for r in selected}
    eff_batch_id = batch_id or f"p0_l2_{now[:10].replace('-', '')}_{len(selected)}"

    if not dry_run:
        if require_uuid:
            verify_workdisk_volume_uuid(qdb_path)
        qdb_path.parent.mkdir(parents=True, exist_ok=True)
        for rec in merged_records:
            if rec["doc_id"] in selected_ids:
                rec["status"] = "scheduled"
                rec["scheduled_batch_id"] = eff_batch_id
                rec["scheduled_at"] = now

        conn = sqlite3.connect(qdb_path, timeout=10.0)
        try:
            _ensure_queue_schema(conn)
            conn.executemany(
                """
                INSERT INTO p0_l2_queue (
                    doc_id, source_sha256, title, broker, publish_date, sw1,
                    page_count, char_count, markdown_path, provenance_card_path, source_path,
                    status, priority_score, coverage_gap_score, recency_score, broker_depth_score,
                    scheduled_batch_id, scheduled_at, completed_at, error, updated_at
                ) VALUES (
                    :doc_id, :source_sha256, :title, :broker, :publish_date, :sw1,
                    :page_count, :char_count, :markdown_path, :provenance_card_path, :source_path,
                    :status, :priority_score, :coverage_gap_score, :recency_score, :broker_depth_score,
                    :scheduled_batch_id, :scheduled_at, :completed_at, :error, :updated_at
                )
                ON CONFLICT(doc_id) DO UPDATE SET
                    source_sha256 = excluded.source_sha256,
                    title = excluded.title,
                    broker = excluded.broker,
                    publish_date = excluded.publish_date,
                    sw1 = excluded.sw1,
                    page_count = excluded.page_count,
                    char_count = excluded.char_count,
                    markdown_path = excluded.markdown_path,
                    provenance_card_path = excluded.provenance_card_path,
                    source_path = excluded.source_path,
                    status = excluded.status,
                    priority_score = excluded.priority_score,
                    coverage_gap_score = excluded.coverage_gap_score,
                    recency_score = excluded.recency_score,
                    broker_depth_score = excluded.broker_depth_score,
                    scheduled_batch_id = COALESCE(excluded.scheduled_batch_id, p0_l2_queue.scheduled_batch_id),
                    scheduled_at = COALESCE(excluded.scheduled_at, p0_l2_queue.scheduled_at),
                    completed_at = COALESCE(excluded.completed_at, p0_l2_queue.completed_at),
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                merged_records,
            )
            conn.commit()
        finally:
            conn.close()

    status_counts = Counter(r["status"] for r in merged_records)
    remaining_after_batch = [r for r in pending_items if r["doc_id"] not in selected_ids]
    manifest_payload = {
        "generated_at": now,
        "wiki_root": str(wiki_p),
        "queue_db_path": str(qdb_path),
        "budget": cap,
        "counts": {
            "total_p0": len(merged_records),
            "pending": status_counts.get("pending", 0),
            "scheduled": status_counts.get("scheduled", 0),
            "in_progress": status_counts.get("in_progress", 0),
            "completed": status_counts.get("completed", 0),
            "failed": status_counts.get("failed", 0),
        },
        "sw1_coverage_counts": sw1_coverage,
        "last_batch": {
            "batch_id": eff_batch_id,
            "scheduled_count": len(selected),
            "doc_ids": [r["doc_id"] for r in selected],
        },
        "top_pending": [
            {
                "doc_id": r["doc_id"],
                "title": r["title"],
                "broker": r["broker"],
                "publish_date": r["publish_date"],
                "sw1": r["sw1"],
                "page_count": r["page_count"],
                "char_count": r["char_count"],
                "priority_score": r["priority_score"],
                "coverage_gap_score": r["coverage_gap_score"],
                "recency_score": r["recency_score"],
                "broker_depth_score": r["broker_depth_score"],
            }
            for r in remaining_after_batch[:50]
        ],
    }

    manifest_path = wiki_p / "00-intake" / "p0-l2-queue-manifest.json"
    if not dry_run:
        _atomic_write_json(manifest_path, manifest_payload, require_workdisk_uuid=require_uuid)

    return {
        "status": "DRY_RUN" if dry_run else "SCHEDULED",
        "dry_run": dry_run,
        "batch_id": eff_batch_id,
        "budget": cap,
        "queue_db_path": str(qdb_path),
        "manifest_path": str(manifest_path),
        "total_p0": len(merged_records),
        "already_completed_count": status_counts.get("completed", 0),
        "pending_count": status_counts.get("pending", 0),
        "scheduled_count": len(selected),
        "scheduled_items": [
            {
                "doc_id": r["doc_id"],
                "title": r["title"],
                "broker": r["broker"],
                "publish_date": r["publish_date"],
                "sw1": r["sw1"],
                "priority_score": r["priority_score"],
                "markdown_path": r["markdown_path"],
            }
            for r in selected
        ],
        "top_candidates": manifest_payload["top_pending"][:10],
        "counts": manifest_payload["counts"],
    }


def mark_p0_l2_item_status(
    *,
    wiki_root: Path | str = DEFAULT_WIKI_ROOT,
    doc_id: str,
    status: str,
    error: str = "",
    queue_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Transition a single P0 L2 queue item idempotently (`pending/scheduled/in_progress/completed/failed`)."""
    target_status = str(status or "").strip()
    if target_status not in VALID_QUEUE_STATUSES:
        raise ValueError(f"invalid_queue_status:{status!r}")

    wiki_p = Path(wiki_root)
    qdb_path, _ = _resolve_queue_db_path(wiki_p, queue_db_path=queue_db_path)
    if not qdb_path.is_file():
        raise FileNotFoundError(f"p0_l2_queue_db_missing:{qdb_path}")

    require_uuid = str(wiki_p).startswith("/Volumes/WorkDisk") or str(qdb_path).startswith(
        "/Volumes/WorkDisk"
    )
    if require_uuid:
        verify_workdisk_volume_uuid(qdb_path)

    now = utc_now_iso()
    conn = sqlite3.connect(qdb_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_queue_schema(conn)
        row = conn.execute("SELECT * FROM p0_l2_queue WHERE doc_id = ?", (doc_id,)).fetchone()
        if row is None:
            raise KeyError(f"p0_l2_doc_not_found:{doc_id}")
        current_status = str(row["status"])
        if target_status not in ALLOWED_TRANSITIONS.get(current_status, frozenset()):
            raise ValueError(f"illegal_queue_transition:{current_status}->{target_status}")
        completed_at = now if target_status == "completed" else row["completed_at"]
        conn.execute(
            """
            UPDATE p0_l2_queue
            SET status = ?, completed_at = ?, error = ?, updated_at = ?
            WHERE doc_id = ?
            """,
            (target_status, completed_at, error, now, doc_id),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "doc_id": doc_id,
        "previous_status": current_status,
        "status": target_status,
        "updated_at": now,
    }


def _classify_report_tier(
    *,
    title: str,
    report_type: str = "",
    page_count: int = 0,
    char_count: int = 0,
) -> str:
    combined = f"{title} {report_type}".strip()
    if any(kw in combined for kw in ("晨会", "早报", "日报", "盘前", "早评")):
        return "P3_morning_noise"
    if (
        any(
            kw in combined
            for kw in ("深度", "专题", "框架", "白皮书", "蓝皮书", "金工", "配置", "体系")
        )
        or page_count >= 25
        or char_count >= 30_000
    ):
        return "P0_deep_framework"
    if any(kw in combined for kw in ("周报", "快评", "点评", "跟踪")):
        return "P2_tracking_brief"
    return "P1_sector_company"


def sync_daily_zhiqiu_and_xhs_incremental(
    *,
    wiki_root: Path | str = DEFAULT_WIKI_ROOT,
    db_path: Path | str | None = DB_PATH,
    queue_db_path: Path | str | None = None,
    zhiqiu_reports: Sequence[dict[str, Any]] | None = None,
    xhs_db_path: Path | str = DEFAULT_XHS_DB_PATH,
    l2_budget: int = 3,
    dry_run: bool = True,
    require_workdisk_uuid: bool | None = None,
) -> dict[str, Any]:
    """Run daily Zhiqiu new-report L0 triage + P0 queue enqueue + incremental XHS red/black check."""
    wiki_p = Path(wiki_root)
    lake_db = Path(db_path) if db_path is not None else None
    qdb_path, _ = _resolve_queue_db_path(wiki_p, queue_db_path=queue_db_path)
    use_uuid = (
        bool(require_workdisk_uuid)
        if require_workdisk_uuid is not None
        else str(wiki_p).startswith("/Volumes/WorkDisk")
    )

    # 1. Zhiqiu new reports L0 triage (explicit list, hotfolder, or doc_metadata_index)
    hot_folder = wiki_p / "00-intake" / "hotfolder"
    hotfolder_summary: dict[str, Any] = {"scanned_files": 0, "ingested_files": 0}
    if not dry_run and hot_folder.is_dir():
        pipeline = HotFolderIntakePipeline(
            hot_folder,
            wiki_p,
            require_workdisk_uuid=use_uuid,
        )
        hf_res = pipeline.scan_once()
        hotfolder_summary = {
            "scanned_files": hf_res.scanned_files,
            "ingested_files": hf_res.ingested_files,
            "skipped_duplicates": hf_res.skipped_duplicates,
            "total_atoms": hf_res.total_atoms,
        }

    incoming_reports: list[dict[str, Any]] = []
    if zhiqiu_reports is not None:
        incoming_reports.extend(dict(r) for r in zhiqiu_reports if isinstance(r, dict))
    elif lake_db is not None and lake_db.is_file():
        try:
            conn = sqlite3.connect(f"file:{lake_db}?mode=ro", uri=True, timeout=5.0)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute("""
                    SELECT doc_id, title, source_or_broker, publish_date, doc_type, sw1
                    FROM doc_metadata_index
                    ORDER BY publish_date DESC
                    LIMIT 50
                    """).fetchall()
                for r in rows:
                    incoming_reports.append(
                        {
                            "doc_id": r["doc_id"],
                            "title": r["title"] or "",
                            "broker": r["source_or_broker"] or "",
                            "publish_date": r["publish_date"] or "",
                            "report_type": r["doc_type"] or "",
                            "sw1": r["sw1"] or "",
                        }
                    )
            except sqlite3.Error:
                pass
            finally:
                conn.close()
        except sqlite3.Error:
            pass

    triage_counts: Counter[str] = Counter()
    new_p0_items: list[dict[str, Any]] = []
    for rep in incoming_reports:
        title = str(rep.get("title") or "").strip()
        tier = str(rep.get("value_tier") or "").strip() or _classify_report_tier(
            title=title,
            report_type=str(rep.get("report_type") or ""),
            page_count=int(rep.get("page_count") or 0),
            char_count=int(rep.get("char_count") or 0),
        )
        triage_counts[tier] += 1
        if tier == "P0_deep_framework":
            classified = classify_research_text(title)
            sw1 = str(rep.get("sw1") or (classified.industries[0] if classified.industries else ""))
            det_id = f"zq_{hashlib.sha256(title.encode('utf-8')).hexdigest()[:12]}"
            new_p0_items.append(
                {
                    **rep,
                    "doc_id": str(rep.get("doc_id") or det_id),
                    "value_tier": "P0_deep_framework",
                    "status": "ok",
                    "sw1": sw1,
                }
            )

    base_candidates = _load_p0_candidates(wiki_p)
    merged_by_id: dict[str, dict[str, Any]] = {
        c["doc_id"]: c for c in base_candidates if c.get("doc_id")
    }
    for item in new_p0_items:
        did = str(item.get("doc_id") or "").strip()
        if did and did not in merged_by_id:
            merged_by_id[did] = item

    p0_batch = schedule_daily_p0_l2_batch(
        wiki_root=wiki_p,
        queue_db_path=qdb_path,
        budget=l2_budget,
        dry_run=dry_run,
        items=list(merged_by_id.values()) if merged_by_id else None,
    )

    # 2. Incremental XHS red/black refresh
    xhs_path = Path(xhs_db_path)
    xhs_summary_path = wiki_p / "06-methodology" / "xhs-audit" / "xhs_audit_summary.json"
    prev_posts = 0
    if xhs_summary_path.is_file():
        try:
            prev = json.loads(xhs_summary_path.read_text(encoding="utf-8"))
            prev_posts = int(prev.get("total_posts") or 0)
        except (OSError, json.JSONDecodeError, ValueError, TypeError):
            prev_posts = 0

    if not xhs_path.is_file():
        xhs_result: dict[str, Any] = {
            "status": "SKIPPED_XHS_MISSING",
            "xhs_db_path": str(xhs_path),
            "previous_posts": prev_posts,
        }
    else:
        schema_ok = False
        cur_posts = 0
        cur_claims = 0
        try:
            xcon = sqlite3.connect(f"file:{xhs_path}?mode=ro", uri=True, timeout=5.0)
            try:
                tables = {
                    str(r[0])
                    for r in xcon.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                if {"authors", "posts", "post_observations", "market_contexts", "claims"}.issubset(
                    tables
                ):
                    schema_ok = True
                    cur_posts = int(xcon.execute("SELECT COUNT(*) FROM posts").fetchone()[0])
                    cur_claims = int(xcon.execute("SELECT COUNT(*) FROM claims").fetchone()[0])
            finally:
                xcon.close()
        except sqlite3.Error as exc:
            log.warning("xhs_incremental_schema_check_failed error=%s", exc)
            schema_ok = False

        if not schema_ok:
            xhs_result = {
                "status": "SKIPPED_XHS_SCHEMA_MISSING",
                "xhs_db_path": str(xhs_path),
                "previous_posts": prev_posts,
            }
        else:
            delta_posts = cur_posts - prev_posts
            if dry_run:
                xhs_result = {
                    "status": "DRY_RUN_INSPECTED",
                    "xhs_db_path": str(xhs_path),
                    "previous_posts": prev_posts,
                    "current_posts": cur_posts,
                    "current_claims": cur_claims,
                    "delta_posts": delta_posts,
                    "needs_refresh": delta_posts != 0 or not xhs_summary_path.is_file(),
                }
            elif delta_posts != 0 or not xhs_summary_path.is_file():
                effective_lake_db = lake_db if (lake_db is not None and lake_db.is_file()) else None
                try:
                    audit_res = audit_xhs_bloggers(
                        xhs_db_path=xhs_path,
                        lake_db_path=effective_lake_db,
                        wiki_root=wiki_p,
                        write_wiki_outputs=True,
                        require_workdisk_uuid=use_uuid,
                    )
                except sqlite3.OperationalError as exc:
                    log.warning("xhs_incremental_lake_schema_fallback error=%s", exc)
                    audit_res = audit_xhs_bloggers(
                        xhs_db_path=xhs_path,
                        lake_db_path=None,
                        wiki_root=wiki_p,
                        write_wiki_outputs=True,
                        require_workdisk_uuid=use_uuid,
                    )
                xhs_result = {
                    "status": "REFRESHED",
                    "xhs_db_path": str(xhs_path),
                    "previous_posts": prev_posts,
                    "current_posts": cur_posts,
                    "delta_posts": delta_posts,
                    "verdict_counts": (audit_res.get("summary") or {}).get("verdict_counts"),
                }
            else:
                xhs_result = {
                    "status": "UP_TO_DATE",
                    "xhs_db_path": str(xhs_path),
                    "current_posts": cur_posts,
                    "delta_posts": 0,
                }

    return {
        "status": "DRY_RUN" if dry_run else "SYNCED",
        "dry_run": dry_run,
        "zhiqiu_triage": {
            "reports_inspected": len(incoming_reports),
            "tier_counts": dict(triage_counts),
            "new_p0_candidates": len(new_p0_items),
            "hotfolder": hotfolder_summary,
        },
        "p0_l2_queue": p0_batch,
        "xhs_incremental": xhs_result,
        "executed_at": utc_now_iso(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki-root", type=Path, default=DEFAULT_WIKI_ROOT)
    parser.add_argument("--db-path", type=Path, default=DB_PATH)
    parser.add_argument("--budget", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true", default=False)
    parser.add_argument("--sync-daily", action="store_true", default=False)
    args = parser.parse_args(argv)

    if args.sync_daily:
        out = sync_daily_zhiqiu_and_xhs_incremental(
            wiki_root=args.wiki_root,
            db_path=args.db_path,
            l2_budget=args.budget,
            dry_run=args.dry_run,
        )
    else:
        out = schedule_daily_p0_l2_batch(
            wiki_root=args.wiki_root,
            db_path=args.db_path,
            budget=args.budget,
            dry_run=args.dry_run,
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
