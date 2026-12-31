"""Tiered research report intake pipeline & shared SQLite schema for RSI Knowledge Graph.

Covers Q1, Q7, Q25, Q33, Q65–Q67:
- All 9 report categories (macro, strategy, industry, equity, quant, fixed_income, fund, commodity, overseas)
- Content-hash vs normalized-text vs title+author+date deduplication distinguishing:
  `unique`, `exact_duplicate`, `layout_variant`, `content_revision`, `secondary_citation`
- Explicit `full_text_available` honesty guard (never pretends title/abstract is full text)
- Tiered depth progression (`L0_indexed` -> `L1_extracted` -> `L2_reproduced` -> `L3_tracked`)
  with exploration-budget tagging and structured claim/formula/method/evidence anchors.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_knowledge_graph.sqlite3"

REPORT_CATEGORIES: tuple[str, ...] = (
    "macro",
    "strategy",
    "industry",
    "equity",
    "quant",
    "fixed_income",
    "fund",
    "commodity",
    "overseas",
)

REPORT_TIERS: tuple[str, ...] = (
    "L0_indexed",
    "L1_extracted",
    "L2_reproduced",
    "L3_tracked",
)

TIER_ORDER: dict[str, int] = {tier: idx for idx, tier in enumerate(REPORT_TIERS)}

EXPLORATION_BUDGETS: tuple[str, ...] = (
    "priority_core",
    "standard",
    "low_budget_scan",
    "deferred",
)

DEDUP_STATUSES: tuple[str, ...] = (
    "unique",
    "exact_duplicate",
    "layout_variant",
    "content_revision",
    "secondary_citation",
)

_PRIORITY_CATEGORIES = frozenset({"macro", "strategy", "quant"})
_SECONDARY_CITE_MARKERS = (
    "转引",
    "引用",
    "摘要编译",
    "二次梳理",
    "综述整理",
    "secondary citation",
    "digest of",
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS knowledge_reports (
    report_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL,
    category TEXT NOT NULL,
    author TEXT NOT NULL,
    institution TEXT NOT NULL DEFAULT '',
    published_date TEXT NOT NULL,
    tier TEXT NOT NULL,
    exploration_budget TEXT NOT NULL DEFAULT 'standard',
    full_text_available INTEGER NOT NULL DEFAULT 0,
    content_sha256 TEXT NOT NULL,
    normalized_text_sha256 TEXT NOT NULL,
    metadata_fingerprint TEXT NOT NULL,
    dedup_status TEXT NOT NULL,
    canonical_report_id TEXT,
    abstract TEXT NOT NULL DEFAULT '',
    full_text TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    cited_origin_ref TEXT NOT NULL DEFAULT '',
    extracted_claims_json TEXT NOT NULL DEFAULT '[]',
    extracted_formulas_json TEXT NOT NULL DEFAULT '[]',
    extracted_methods_json TEXT NOT NULL DEFAULT '[]',
    evidence_anchors_json TEXT NOT NULL DEFAULT '[]',
    tier_history_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    revalidation_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kr_owner_created ON knowledge_reports(owner, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_kr_owner_content_hash ON knowledge_reports(owner, content_sha256);
CREATE INDEX IF NOT EXISTS idx_kr_owner_norm_hash ON knowledge_reports(owner, normalized_text_sha256);
CREATE INDEX IF NOT EXISTS idx_kr_owner_meta_fp ON knowledge_reports(owner, metadata_fingerprint);
CREATE INDEX IF NOT EXISTS idx_kr_owner_cat_tier ON knowledge_reports(owner, category, tier);

CREATE TABLE IF NOT EXISTS knowledge_methods (
    method_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    method_type TEXT NOT NULL DEFAULT 'factor',
    summary TEXT NOT NULL DEFAULT '',
    formula TEXT NOT NULL DEFAULT '',
    parameters_json TEXT NOT NULL DEFAULT '{}',
    validity_status TEXT NOT NULL DEFAULT 'unverified',
    approval_status TEXT NOT NULL DEFAULT 'pending',
    source_report_id TEXT,
    evidence_level TEXT NOT NULL DEFAULT 'statistical',
    revalidation_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_km_owner_updated ON knowledge_methods(owner, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_km_owner_status ON knowledge_methods(owner, validity_status);

CREATE TABLE IF NOT EXISTS knowledge_lineage_links (
    link_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    source_node_id TEXT NOT NULL,
    source_node_type TEXT NOT NULL,
    target_node_id TEXT NOT NULL,
    target_node_type TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    validity_inherited INTEGER NOT NULL DEFAULT 0,
    evidence_anchor TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kll_owner_src ON knowledge_lineage_links(owner, source_node_id);
CREATE INDEX IF NOT EXISTS idx_kll_owner_tgt ON knowledge_lineage_links(owner, target_node_id);

CREATE TABLE IF NOT EXISTS knowledge_revision_events (
    event_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    trigger_node_id TEXT NOT NULL,
    trigger_node_type TEXT NOT NULL,
    reason TEXT NOT NULL,
    severity TEXT NOT NULL,
    historical_snapshot_json TEXT NOT NULL,
    affected_node_ids_json TEXT NOT NULL,
    traversal_paths_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kre_owner_created ON knowledge_revision_events(owner, created_at DESC);

CREATE TABLE IF NOT EXISTS knowledge_entities (
    entity_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    ticker_or_code TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active',
    merged_into_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ke_owner_type ON knowledge_entities(owner, entity_type, status);
CREATE INDEX IF NOT EXISTS idx_ke_owner_name ON knowledge_entities(owner, canonical_name);

CREATE TABLE IF NOT EXISTS knowledge_entity_aliases (
    alias_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    alias_name TEXT NOT NULL,
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    source_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kea_owner_entity ON knowledge_entity_aliases(owner, entity_id);
CREATE INDEX IF NOT EXISTS idx_kea_owner_alias ON knowledge_entity_aliases(owner, alias_name);

CREATE TABLE IF NOT EXISTS knowledge_entity_merges (
    merge_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    source_entity_id TEXT NOT NULL,
    target_entity_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'merged',
    created_at TEXT NOT NULL,
    reverted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_kem_owner_created ON knowledge_entity_merges(owner, created_at DESC);

CREATE TABLE IF NOT EXISTS knowledge_edges (
    edge_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    source_entity_id TEXT NOT NULL,
    target_entity_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    direction TEXT NOT NULL,
    exposure_ratio REAL,
    lag_days INTEGER NOT NULL DEFAULT 0,
    offset_factors_json TEXT NOT NULL DEFAULT '[]',
    evidence_level TEXT NOT NULL,
    source_ref TEXT NOT NULL DEFAULT '',
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    conflict_status TEXT NOT NULL DEFAULT 'none',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kedge_owner_src ON knowledge_edges(owner, source_entity_id);
CREATE INDEX IF NOT EXISTS idx_kedge_owner_tgt ON knowledge_edges(owner, target_entity_id);
CREATE INDEX IF NOT EXISTS idx_kedge_owner_conflict ON knowledge_edges(owner, conflict_status);

CREATE TABLE IF NOT EXISTS knowledge_obsidian_annotations (
    annotation_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    author TEXT NOT NULL,
    markdown_note TEXT NOT NULL,
    parsed_proposals_json TEXT NOT NULL DEFAULT '[]',
    queue_status TEXT NOT NULL DEFAULT 'candidate_review',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_koa_owner_status ON knowledge_obsidian_annotations(owner, queue_status, created_at DESC);
"""


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def validate_owner(owner: str) -> str:
    if not isinstance(owner, str):
        raise TypeError("owner 必须为非空字符串")
    clean = owner.strip()
    if not clean or clean == "__unidentified_tenant__":
        raise ValueError("缺少有效租户身份 owner")
    return clean


def db_path_for_store(store: Any) -> Path:
    root = getattr(store, "root", store)
    root_path = Path(root).resolve()
    root_path.mkdir(parents=True, exist_ok=True)
    return root_path / DB_FILENAME


@contextmanager
def store_write_lock(store: Any) -> Iterator[None]:
    lock = getattr(store, "write_lock", None)
    ctx = lock if lock is not None else nullcontext()
    with ctx:
        yield


@contextmanager
def open_db(store: Any) -> Iterator[sqlite3.Connection]:
    path = db_path_for_store(store)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.executescript(_SCHEMA_SQL)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalize_text(text: str) -> str:
    # Strip punctuation, page breaks, whitespace and case to spot PDF reflow / layout variants.
    return re.sub(r"[\s\W_]+", "", text.lower())


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())


def _dedup_str_list(items: list[str] | None) -> list[str]:
    if not items:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        val = str(raw).strip()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def _serialize_report(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "report_id": str(row["report_id"]),
        "owner": str(row["owner"]),
        "title": str(row["title"]),
        "category": str(row["category"]),
        "author": str(row["author"]),
        "institution": str(row["institution"]),
        "published_date": str(row["published_date"]),
        "tier": str(row["tier"]),
        "exploration_budget": str(row["exploration_budget"]),
        "full_text_available": bool(row["full_text_available"]),
        "content_sha256": str(row["content_sha256"]),
        "normalized_text_sha256": str(row["normalized_text_sha256"]),
        "metadata_fingerprint": str(row["metadata_fingerprint"]),
        "dedup_status": str(row["dedup_status"]),
        "canonical_report_id": row["canonical_report_id"],
        "abstract": str(row["abstract"]),
        "full_text_length": len(str(row["full_text"])),
        "source_ref": str(row["source_ref"]),
        "cited_origin_ref": str(row["cited_origin_ref"]),
        "extracted_claims": json.loads(row["extracted_claims_json"] or "[]"),
        "extracted_formulas": json.loads(row["extracted_formulas_json"] or "[]"),
        "extracted_methods": json.loads(row["extracted_methods_json"] or "[]"),
        "evidence_anchors": json.loads(row["evidence_anchors_json"] or "[]"),
        "tier_history": json.loads(row["tier_history_json"] or "[]"),
        "status": str(row["status"]),
        "revalidation_reason": str(row["revalidation_reason"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _classify_dedup(
    conn: sqlite3.Connection,
    *,
    owner: str,
    title: str,
    normalized_title: str,
    content_sha256: str,
    normalized_text_sha256: str,
    metadata_fingerprint: str,
    cited_origin_ref: str,
    cited_origin_report_id: str | None,
    supersedes_report_id: str | None,
) -> tuple[str, str | None, sqlite3.Row | None]:
    # 1. Exact duplicate: identical raw content hash for same owner
    row_exact = conn.execute(
        """
        SELECT * FROM knowledge_reports
        WHERE owner = ? AND content_sha256 = ?
        ORDER BY created_at ASC LIMIT 1
        """,
        (owner, content_sha256),
    ).fetchone()
    if row_exact is not None:
        canonical = row_exact["canonical_report_id"] or row_exact["report_id"]
        return "exact_duplicate", str(canonical), row_exact

    # 2. Layout variant: raw hash differs (formatting/pagination/whitespace) but normalized text matches
    row_layout = conn.execute(
        """
        SELECT * FROM knowledge_reports
        WHERE owner = ? AND normalized_text_sha256 = ?
        ORDER BY created_at ASC LIMIT 1
        """,
        (owner, normalized_text_sha256),
    ).fetchone()
    if row_layout is not None:
        canonical = row_layout["canonical_report_id"] or row_layout["report_id"]
        return "layout_variant", str(canonical), row_layout

    # 3. Content revision: explicit supersedes_report_id or same title+author+date with changed text
    if supersedes_report_id:
        row_sup = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (owner, supersedes_report_id.strip()),
        ).fetchone()
        if row_sup is None:
            raise KeyError(f"被修订的原研报不存在: {supersedes_report_id}")
        canonical = row_sup["canonical_report_id"] or row_sup["report_id"]
        return "content_revision", str(canonical), row_sup

    row_meta = conn.execute(
        """
        SELECT * FROM knowledge_reports
        WHERE owner = ? AND metadata_fingerprint = ?
        ORDER BY created_at ASC LIMIT 1
        """,
        (owner, metadata_fingerprint),
    ).fetchone()
    if row_meta is not None:
        canonical = row_meta["canonical_report_id"] or row_meta["report_id"]
        return "content_revision", str(canonical), row_meta

    # 4. Secondary citation: explicit origin report reference, matching cited_origin_ref, or secondary digest marker
    if cited_origin_report_id:
        row_origin = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (owner, cited_origin_report_id.strip()),
        ).fetchone()
        if row_origin is None:
            raise KeyError(f"引用的原始研报不存在: {cited_origin_report_id}")
        canonical = row_origin["canonical_report_id"] or row_origin["report_id"]
        return "secondary_citation", str(canonical), row_origin

    if cited_origin_ref:
        ref_clean = cited_origin_ref.strip()
        ref_norm = _normalize_title(ref_clean)
        row_origin = conn.execute(
            """
            SELECT * FROM knowledge_reports
            WHERE owner = ? AND (report_id = ? OR source_ref = ? OR normalized_title = ?)
            ORDER BY created_at ASC LIMIT 1
            """,
            (owner, ref_clean, ref_clean, ref_norm),
        ).fetchone()
        if row_origin is not None:
            canonical = row_origin["canonical_report_id"] or row_origin["report_id"]
            return "secondary_citation", str(canonical), row_origin
        return "secondary_citation", None, None

    lower_title = title.lower()
    if any(marker in lower_title for marker in _SECONDARY_CITE_MARKERS):
        existing_rows = conn.execute(
            "SELECT report_id, canonical_report_id, normalized_title FROM knowledge_reports WHERE owner = ?",
            (owner,),
        ).fetchall()
        for existing in existing_rows:
            ex_title = str(existing["normalized_title"])
            if len(ex_title) >= 4 and ex_title in normalized_title:
                canonical = existing["canonical_report_id"] or existing["report_id"]
                return "secondary_citation", str(canonical), existing
        return "secondary_citation", None, None

    return "unique", None, None


def ingest_report(
    store: Any,
    *,
    owner: str,
    title: str,
    category: str,
    author: str = "",
    institution: str = "",
    published_date: str = "",
    abstract: str = "",
    full_text: str = "",
    full_text_available: bool | None = None,
    tier: str = "L0_indexed",
    exploration_budget: str | None = None,
    source_ref: str = "",
    cited_origin_ref: str = "",
    cited_origin_report_id: str | None = None,
    supersedes_report_id: str | None = None,
) -> dict[str, Any]:
    """Ingest a research report with Q65 dedup classification and explicit full-text honesty guard."""
    clean_owner = validate_owner(owner)
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("研报标题不能为空")
    clean_category = str(category or "").strip()
    if clean_category not in REPORT_CATEGORIES:
        raise ValueError(
            f"不支持的研报分类 {clean_category!r}，可选: {', '.join(REPORT_CATEGORIES)}"
        )
    clean_tier = str(tier or "L0_indexed").strip()
    if clean_tier not in REPORT_TIERS:
        raise ValueError(f"不支持的分层深度 {clean_tier!r}，可选: {', '.join(REPORT_TIERS)}")

    clean_author = str(author or "").strip() or "未知作者"
    clean_institution = str(institution or "").strip()
    clean_date = str(published_date or "").strip() or utc_now_iso()[:10]
    clean_abstract = str(abstract or "").strip()
    clean_full_text = str(full_text or "").strip()
    clean_source_ref = str(source_ref or "").strip()
    clean_cited_origin_ref = str(cited_origin_ref or "").strip()

    # Honesty rule: NEVER pretend title/abstract is full text.
    actual_full_text = bool(clean_full_text)
    full_text_claim_downgraded = bool(full_text_available is True and not actual_full_text)
    if clean_tier in ("L2_reproduced", "L3_tracked") and not actual_full_text:
        raise ValueError("缺少正文全文时禁止直接标为 L2_reproduced 或 L3_tracked")

    if exploration_budget is None:
        if actual_full_text and clean_category in _PRIORITY_CATEGORIES:
            resolved_budget = "priority_core"
        elif actual_full_text:
            resolved_budget = "standard"
        else:
            resolved_budget = "low_budget_scan"
    else:
        resolved_budget = str(exploration_budget).strip()
        if resolved_budget not in EXPLORATION_BUDGETS:
            raise ValueError(
                f"不支持的探索预算标签 {resolved_budget!r}，可选: {', '.join(EXPLORATION_BUDGETS)}"
            )

    norm_title = _normalize_title(clean_title)
    norm_author = _normalize_title(clean_author)
    meta_fp = _sha256_text(f"{norm_title}\0{norm_author}\0{clean_date}")

    raw_body = clean_full_text if actual_full_text else clean_abstract
    if raw_body:
        content_sha = _sha256_text(raw_body)
        norm_body = _normalize_text(raw_body)
        norm_sha = _sha256_text(norm_body) if norm_body else content_sha
    else:
        content_sha = _sha256_text(f"meta-only\0{norm_title}\0{norm_author}\0{clean_date}")
        norm_sha = content_sha

    with store_write_lock(store), open_db(store) as conn:
        dedup_status, canonical_id, matched_row = _classify_dedup(
            conn,
            owner=clean_owner,
            title=clean_title,
            normalized_title=norm_title,
            content_sha256=content_sha,
            normalized_text_sha256=norm_sha,
            metadata_fingerprint=meta_fp,
            cited_origin_ref=clean_cited_origin_ref,
            cited_origin_report_id=cited_origin_report_id,
            supersedes_report_id=supersedes_report_id,
        )

        if dedup_status == "exact_duplicate" and matched_row is not None:
            existing_payload = _serialize_report(matched_row)
            existing_payload["dedup_status"] = "exact_duplicate"
            existing_payload["canonical_report_id"] = canonical_id
            existing_payload["created"] = False
            existing_payload["full_text_claim_downgraded"] = full_text_claim_downgraded
            log.info(
                "rsi_knowledge_report_exact_duplicate owner=%s canonical=%s",
                clean_owner,
                canonical_id,
            )
            return existing_payload

        now = utc_now_iso()
        report_id = f"rpt_{uuid.uuid4().hex[:12]}"
        history = [
            {
                "tier": clean_tier,
                "at": now,
                "action": "ingested",
                "full_text_available": actual_full_text,
                "dedup_status": dedup_status,
            }
        ]
        conn.execute(
            """
            INSERT INTO knowledge_reports (
                report_id, owner, title, normalized_title, category, author, institution,
                published_date, tier, exploration_budget, full_text_available,
                content_sha256, normalized_text_sha256, metadata_fingerprint,
                dedup_status, canonical_report_id, abstract, full_text,
                source_ref, cited_origin_ref,
                extracted_claims_json, extracted_formulas_json, extracted_methods_json,
                evidence_anchors_json, tier_history_json,
                status, revalidation_reason, created_at, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                '[]', '[]', '[]', '[]', ?, 'active', '', ?, ?
            )
            """,
            (
                report_id,
                clean_owner,
                clean_title,
                norm_title,
                clean_category,
                clean_author,
                clean_institution,
                clean_date,
                clean_tier,
                resolved_budget,
                1 if actual_full_text else 0,
                content_sha,
                norm_sha,
                meta_fp,
                dedup_status,
                canonical_id,
                clean_abstract,
                clean_full_text,
                clean_source_ref,
                clean_cited_origin_ref,
                json.dumps(history, ensure_ascii=False),
                now,
                now,
            ),
        )
        saved = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (clean_owner, report_id),
        ).fetchone()
        assert saved is not None
        payload = _serialize_report(saved)
        payload["created"] = True
        payload["full_text_claim_downgraded"] = full_text_claim_downgraded
        log.info(
            "rsi_knowledge_report_ingested owner=%s report_id=%s category=%s dedup=%s full_text=%s",
            clean_owner,
            report_id,
            clean_category,
            dedup_status,
            actual_full_text,
        )
        return payload


def promote_report_tier(
    store: Any,
    *,
    owner: str,
    report_id: str,
    target_tier: str,
    claims: list[str] | None = None,
    formulas: list[str] | None = None,
    methods: list[str] | None = None,
    evidence_anchors: list[str] | None = None,
    full_text: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Upgrade a report tier (L0->L1->L2->L3) with extracted claims/formulas/methods & anchors."""
    clean_owner = validate_owner(owner)
    clean_target = str(target_tier or "").strip()
    if clean_target not in REPORT_TIERS:
        raise ValueError(f"不支持的目标层级 {clean_target!r}，可选: {', '.join(REPORT_TIERS)}")

    new_claims = _dedup_str_list(claims)
    new_formulas = _dedup_str_list(formulas)
    new_methods = _dedup_str_list(methods)
    new_anchors = _dedup_str_list(evidence_anchors)

    with store_write_lock(store), open_db(store) as conn:
        row = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (clean_owner, report_id.strip()),
        ).fetchone()
        if row is None:
            raise KeyError(f"未找到研报: {report_id}")

        current_tier = str(row["tier"])
        if TIER_ORDER[clean_target] <= TIER_ORDER[current_tier]:
            raise ValueError(
                f"仅允许向上升级研报层级：当前为 {current_tier}，目标不能为 {clean_target}"
            )

        updated_full_text = str(row["full_text"])
        full_text_available = bool(row["full_text_available"])
        if isinstance(full_text, str) and full_text.strip():
            updated_full_text = full_text.strip()
            full_text_available = True

        merged_claims = _dedup_str_list(
            json.loads(row["extracted_claims_json"] or "[]") + new_claims
        )
        merged_formulas = _dedup_str_list(
            json.loads(row["extracted_formulas_json"] or "[]") + new_formulas
        )
        merged_methods = _dedup_str_list(
            json.loads(row["extracted_methods_json"] or "[]") + new_methods
        )
        merged_anchors = _dedup_str_list(
            json.loads(row["evidence_anchors_json"] or "[]") + new_anchors
        )

        if clean_target == "L1_extracted" and not (
            merged_claims or merged_formulas or merged_methods or merged_anchors
        ):
            raise ValueError("升级至 L1_extracted 至少需要提供一条观点、公式、方法或证据锚点")

        if clean_target in ("L2_reproduced", "L3_tracked"):
            if not full_text_available:
                raise ValueError(
                    f"仅标题/摘要研报不可升级至 {clean_target}，必须先补充真实正文全文"
                )
            if not merged_anchors:
                raise ValueError(f"升级至 {clean_target} 必须附带至少一条证据锚点 evidence_anchors")
            if not (merged_methods or merged_formulas or merged_claims):
                raise ValueError(f"升级至 {clean_target} 必须包含已抽取的方法、公式或核心论断")

        now = utc_now_iso()
        history = json.loads(row["tier_history_json"] or "[]")
        history.append(
            {
                "from_tier": current_tier,
                "to_tier": clean_target,
                "at": now,
                "added_claims": len(new_claims),
                "added_formulas": len(new_formulas),
                "added_methods": len(new_methods),
                "added_anchors": len(new_anchors),
                "note": str(note or "").strip(),
            }
        )

        conn.execute(
            """
            UPDATE knowledge_reports
            SET tier = ?,
                full_text_available = ?,
                full_text = ?,
                extracted_claims_json = ?,
                extracted_formulas_json = ?,
                extracted_methods_json = ?,
                evidence_anchors_json = ?,
                tier_history_json = ?,
                updated_at = ?
            WHERE owner = ? AND report_id = ?
            """,
            (
                clean_target,
                1 if full_text_available else 0,
                updated_full_text,
                json.dumps(merged_claims, ensure_ascii=False),
                json.dumps(merged_formulas, ensure_ascii=False),
                json.dumps(merged_methods, ensure_ascii=False),
                json.dumps(merged_anchors, ensure_ascii=False),
                json.dumps(history, ensure_ascii=False),
                now,
                clean_owner,
                report_id.strip(),
            ),
        )
        saved = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (clean_owner, report_id.strip()),
        ).fetchone()
        assert saved is not None
        log.info(
            "rsi_knowledge_report_promoted owner=%s report_id=%s from=%s to=%s",
            clean_owner,
            report_id,
            current_tier,
            clean_target,
        )
        return _serialize_report(saved)


def get_report(store: Any, *, owner: str, report_id: str) -> dict[str, Any]:
    clean_owner = validate_owner(owner)
    with open_db(store) as conn:
        row = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (clean_owner, report_id.strip()),
        ).fetchone()
        if row is None:
            raise KeyError(f"未找到研报: {report_id}")
        return _serialize_report(row)


def list_reports(
    store: Any,
    *,
    owner: str,
    category: str | None = None,
    tier: str | None = None,
    status: str | None = None,
    dedup_status: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    clean_owner = validate_owner(owner)
    safe_limit = max(1, min(int(limit), 500))
    clauses = ["owner = ?"]
    params: list[Any] = [clean_owner]
    if category:
        if category not in REPORT_CATEGORIES:
            raise ValueError(f"不支持的研报分类: {category}")
        clauses.append("category = ?")
        params.append(category)
    if tier:
        if tier not in REPORT_TIERS:
            raise ValueError(f"不支持的分层深度: {tier}")
        clauses.append("tier = ?")
        params.append(tier)
    if status:
        clauses.append("status = ?")
        params.append(status.strip())
    if dedup_status:
        if dedup_status not in DEDUP_STATUSES:
            raise ValueError(f"不支持的去重状态: {dedup_status}")
        clauses.append("dedup_status = ?")
        params.append(dedup_status)

    where_sql = " AND ".join(clauses)
    with open_db(store) as conn:
        rows = conn.execute(
            f"SELECT * FROM knowledge_reports WHERE {where_sql} ORDER BY created_at DESC LIMIT ?",
            (*params, safe_limit),
        ).fetchall()
        tier_rows = conn.execute(
            "SELECT tier, COUNT(*) AS cnt FROM knowledge_reports WHERE owner = ? GROUP BY tier",
            (clean_owner,),
        ).fetchall()
        cat_rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM knowledge_reports WHERE owner = ? GROUP BY category",
            (clean_owner,),
        ).fetchall()

    tier_counts = {t: 0 for t in REPORT_TIERS}
    for r in tier_rows:
        tier_counts[str(r["tier"])] = int(r["cnt"])
    category_counts = {c: 0 for c in REPORT_CATEGORIES}
    for r in cat_rows:
        category_counts[str(r["category"])] = int(r["cnt"])

    return {
        "items": [_serialize_report(row) for row in rows],
        "tier_counts": tier_counts,
        "category_counts": category_counts,
    }
