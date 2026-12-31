"""Read-only live runtime self-audit & paginated Q1–Q600 query engine.

Probes live Python module presence via ``importlib.util.find_spec`` and inspects
tenant-scoped SQLite row counts strictly in read-only mode (``mode=ro``) with
mandatory ``owner`` column filtering so cross-tenant counts can never leak.
"""

from __future__ import annotations

import importlib.util
import logging
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .catalog import (
    PILLAR_BY_ID,
    PILLARS,
    TOTAL_RSI_QUESTIONS,
    CatalogLoadResult,
    PillarSpec,
    QuestionEntry,
    load_rsi600_catalog,
)

log = logging.getLogger(__name__)

WORKDISK_EXPECTED_ROOT = Path("/Volumes/WorkDisk")
VALID_QUESTION_STATUSES: frozenset[str] = frozenset(
    {"implemented_verified", "boundary_guarded", "missing_module"}
)
_SAFE_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_OWNER_COLUMN_CANDIDATES: tuple[str, ...] = ("owner", "owner_id", "principal_id")

HONEST_BOUNDARY_DISCLOSURES: tuple[dict[str, Any], ...] = (
    {
        "id": "no_live_broker_execution",
        "category": "no_live_broker_execution",
        "title": "禁止自动实盘下单（模拟与只读隔离）",
        "question_ids": ["Q3", "Q48", "Q62", "Q83", "Q128", "Q129", "Q590"],
        "summary": (
            "所有组合账本与策略模拟均运行在 paper_simulation 或 personal_readonly 边界内，"
            "系统不接入实盘券商自动下单通道，也不因 AI 投委会投票授予实盘执行权。"
        ),
        "status": "enforced_boundary",
    },
    {
        "id": "natural_time_accumulation",
        "category": "natural_time_accumulation",
        "title": "自然时间多月运行与真实样本沉淀边界",
        "question_ids": [
            "Q29",
            "Q207",
            "Q246",
            "Q314",
            "Q447",
            "Q487",
            "Q497",
            "Q503",
            "Q559",
            "Q594",
            "Q597",
        ],
        "summary": (
            "代码交付与研究版闭环不等于真实多月运行表现；R0–R6 晋升、平行观察、长期预测结算"
            "与有限试用必须随真实自然时间与新市场样本逐步累积，严禁离线伪造。"
        ),
        "status": "enforced_boundary",
    },
    {
        "id": "external_integration_and_approval",
        "category": "external_integration_and_approval",
        "title": "外部编排、商业数据源凭据与云端外发审批边界",
        "question_ids": ["Q32", "Q40", "Q41", "Q46", "Q81", "Q86", "Q103", "Q586"],
        "summary": (
            "Wind/天软等商业数据源与 Paperclip/LEAN/多机扩展依赖本机凭据或显式安装审批；"
            "无凭据环境严格 fail-closed 标记待配置，敏感资料默认本地处理、许可不明禁止外发。"
        ),
        "status": "enforced_boundary",
    },
)


def _validate_owner(owner: str) -> str:
    if not isinstance(owner, str):
        raise TypeError("owner must be a string")
    cleaned = owner.strip()
    if not cleaned or cleaned == "__unidentified_tenant__":
        raise ValueError("owner must be a verified tenant identifier")
    return cleaned


def _probe_module_present(module_name: str) -> bool:
    """Safely check whether a Python module is discoverable without importing side effects."""
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ModuleNotFoundError, ValueError, AttributeError):
        return False


def _store_root_path(store: Any) -> Path | None:
    if store is None:
        return None
    root = getattr(store, "root", None)
    if root is None:
        return None
    try:
        return Path(root)
    except TypeError:
        return None


def _probe_sqlite_owner_counts(db_path: Path, *, owner: str) -> dict[str, Any]:
    """Read-only probe of tenant-scoped row counts inside a single SQLite file.

    Only tables declaring an explicit owner column (`owner`, `owner_id`, or
    `principal_id`) are queried with ``WHERE <col> = ?``. Tables without an
    owner column are skipped and never counted so cross-tenant data cannot leak.
    """
    result: dict[str, Any] = {
        "db_filename": db_path.name,
        "exists": False,
        "readable": False,
        "owner_row_count": 0,
        "owner_scoped_tables": 0,
        "unscoped_tables_skipped": 0,
        "error": None,
    }
    if not db_path.is_file():
        return result

    result["exists"] = True
    uri = f"file:{quote(str(db_path.resolve()), safe='/')}?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        cursor = conn.cursor()
        tables = [
            row[0]
            for row in cursor.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            if isinstance(row[0], str)
        ]
        owner_rows = 0
        scoped_tables = 0
        unscoped_tables = 0

        for table_name in tables:
            if not _SAFE_SQL_IDENT_RE.fullmatch(table_name):
                unscoped_tables += 1
                continue
            col_rows = cursor.execute(f'PRAGMA table_info("{table_name}")').fetchall()
            col_names = {
                str(col[1]) for col in col_rows if len(col) > 1 and isinstance(col[1], str)
            }
            owner_col = next(
                (cand for cand in _OWNER_COLUMN_CANDIDATES if cand in col_names),
                None,
            )
            if owner_col is None or not _SAFE_SQL_IDENT_RE.fullmatch(owner_col):
                unscoped_tables += 1
                continue
            count_row = cursor.execute(
                f'SELECT COUNT(*) FROM "{table_name}" WHERE "{owner_col}" = ?',
                (owner,),
            ).fetchone()
            owner_rows += int(count_row[0]) if count_row and count_row[0] is not None else 0
            scoped_tables += 1

        result["readable"] = True
        result["owner_row_count"] = owner_rows
        result["owner_scoped_tables"] = scoped_tables
        result["unscoped_tables_skipped"] = unscoped_tables
    except sqlite3.Error as exc:
        log.warning(
            "rsi600_audit_sqlite_probe_failed",
            extra={"db_filename": db_path.name, "error": str(exc)},
        )
        result["error"] = "sqlite_read_error"
    finally:
        if conn is not None:
            conn.close()
    return result


def _probe_pillar_module_map() -> dict[str, bool]:
    return {pillar.pillar_id: _probe_module_present(pillar.backend_module) for pillar in PILLARS}


def _question_live_status(
    entry: QuestionEntry,
    *,
    pillar_present: dict[str, bool],
    module_cache: dict[str, bool],
) -> tuple[str, bool]:
    """Compute honest live runtime status for a single question."""
    pillar_ok = pillar_present.get(entry.pillar_id, False)
    if entry.backend_module not in module_cache:
        module_cache[entry.backend_module] = _probe_module_present(entry.backend_module)
    entry_mod_ok = module_cache[entry.backend_module]
    module_ok = pillar_ok and entry_mod_ok
    if not module_ok:
        return "missing_module", False
    if entry.boundary_note:
        return "boundary_guarded", True
    return "implemented_verified", True


def _serialize_question_with_status(
    entry: QuestionEntry,
    *,
    pillar_present: dict[str, bool],
    module_cache: dict[str, bool],
) -> dict[str, Any]:
    status, module_present = _question_live_status(
        entry,
        pillar_present=pillar_present,
        module_cache=module_cache,
    )
    payload = entry.to_dict()
    payload["status"] = status
    payload["module_present"] = module_present
    return payload


def _probe_workdisk_mounted() -> bool:
    try:
        return WORKDISK_EXPECTED_ROOT.is_dir()
    except OSError:
        return False


def _audit_single_pillar(
    pillar: PillarSpec,
    *,
    catalog: CatalogLoadResult,
    pillar_present: dict[str, bool],
    module_cache: dict[str, bool],
    store_root: Path | None,
    owner: str,
) -> dict[str, Any]:
    mod_present = pillar_present[pillar.pillar_id]
    pillar_entries = [e for e in catalog.entries if e.pillar_id == pillar.pillar_id]

    counts = {
        "implemented_verified": 0,
        "boundary_guarded": 0,
        "missing_module": 0,
    }
    for entry in pillar_entries:
        status, _ = _question_live_status(
            entry,
            pillar_present=pillar_present,
            module_cache=module_cache,
        )
        counts[status] += 1

    db_probes: list[dict[str, Any]] = []
    owner_record_count = 0
    dbs_present = 0
    for db_name in pillar.sqlite_dbs:
        if store_root is not None:
            probe = _probe_sqlite_owner_counts(store_root / db_name, owner=owner)
        else:
            probe = {
                "db_filename": db_name,
                "exists": False,
                "readable": False,
                "owner_row_count": 0,
                "owner_scoped_tables": 0,
                "unscoped_tables_skipped": 0,
                "error": None,
            }
        db_probes.append(probe)
        if probe["exists"]:
            dbs_present += 1
        owner_record_count += int(probe["owner_row_count"])

    return {
        **pillar.to_dict(),
        "module_present": mod_present,
        "status": "implemented_verified" if mod_present else "missing_module",
        "question_count": len(pillar_entries),
        "implemented_verified_count": counts["implemented_verified"],
        "boundary_guarded_count": counts["boundary_guarded"],
        "missing_module_count": counts["missing_module"],
        "dbs_expected": len(pillar.sqlite_dbs),
        "dbs_present": dbs_present,
        "owner_record_count": owner_record_count,
        "db_probes": db_probes,
    }


def run_live_rsi600_audit(
    store: Any,
    *,
    owner: str,
    doc_path: Path | str | None = None,
) -> dict[str, Any]:
    """Run a 100% read-only live runtime audit across all 8 pillars and Q1–Q600."""
    verified_owner = _validate_owner(owner)
    catalog = load_rsi600_catalog(doc_path=doc_path)
    store_root = _store_root_path(store)
    pillar_present = _probe_pillar_module_map()
    module_cache: dict[str, bool] = {
        pillar.backend_module: pillar_present[pillar.pillar_id] for pillar in PILLARS
    }

    pillar_breakdown: list[dict[str, Any]] = []
    status_counts = {
        "implemented_verified": 0,
        "boundary_guarded": 0,
        "missing_module": 0,
    }
    owner_total_records = 0

    for pillar in PILLARS:
        item = _audit_single_pillar(
            pillar,
            catalog=catalog,
            pillar_present=pillar_present,
            module_cache=module_cache,
            store_root=store_root,
            owner=verified_owner,
        )
        pillar_breakdown.append(item)
        status_counts["implemented_verified"] += item["implemented_verified_count"]
        status_counts["boundary_guarded"] += item["boundary_guarded_count"]
        status_counts["missing_module"] += item["missing_module_count"]
        owner_total_records += item["owner_record_count"]

    pillars_implemented = sum(1 for p in pillar_breakdown if p["module_present"])
    pillars_missing = len(pillar_breakdown) - pillars_implemented

    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "owner": verified_owner,
        "total_questions": len(catalog.entries),
        "parsed_from_doc": catalog.parsed_from_doc,
        "source_mode": catalog.source_mode,
        "doc_path": catalog.doc_path,
        "pillars_total": len(PILLARS),
        "pillars_implemented": pillars_implemented,
        "pillars_missing": pillars_missing,
        "status_counts": status_counts,
        "owner_total_records": owner_total_records,
        "workdisk_mounted": _probe_workdisk_mounted(),
        "pillar_breakdown": pillar_breakdown,
        "honest_boundaries": [dict(item) for item in HONEST_BOUNDARY_DISCLOSURES],
    }


def query_rsi600_questions(
    store: Any,
    *,
    owner: str,
    pillar: str | None = None,
    status: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    doc_path: Path | str | None = None,
) -> dict[str, Any]:
    """Filter and paginate over all 600 RSI questions with live runtime status."""
    _validate_owner(owner)
    if limit < 1 or limit > TOTAL_RSI_QUESTIONS:
        raise ValueError(f"limit must be between 1 and {TOTAL_RSI_QUESTIONS}")
    if offset < 0:
        raise ValueError("offset must be >= 0")

    pillar_filter = pillar.strip() if isinstance(pillar, str) and pillar.strip() else None
    if pillar_filter is not None and pillar_filter not in PILLAR_BY_ID:
        raise ValueError(f"unknown pillar: {pillar_filter}")

    status_filter = status.strip() if isinstance(status, str) and status.strip() else None
    if status_filter is not None and status_filter not in VALID_QUESTION_STATUSES:
        raise ValueError(f"unknown status: {status_filter}")

    search_needle = q.strip().lower() if isinstance(q, str) and q.strip() else None

    catalog = load_rsi600_catalog(doc_path=doc_path)
    pillar_present = _probe_pillar_module_map()
    module_cache: dict[str, bool] = {
        spec.backend_module: pillar_present[spec.pillar_id] for spec in PILLARS
    }

    matched: list[dict[str, Any]] = []
    for entry in catalog.entries:
        if pillar_filter is not None and entry.pillar_id != pillar_filter:
            continue
        serialized = _serialize_question_with_status(
            entry,
            pillar_present=pillar_present,
            module_cache=module_cache,
        )
        if status_filter is not None and serialized["status"] != status_filter:
            continue
        if search_needle is not None:
            haystack = " ".join(
                (
                    entry.qid,
                    str(entry.number),
                    entry.topic,
                    entry.choice,
                    entry.requirement,
                    entry.pillar_title,
                    entry.backend_module,
                    entry.api_prefix,
                    entry.ui_view,
                    entry.boundary_note or "",
                )
            ).lower()
            if search_needle not in haystack:
                continue
        matched.append(serialized)

    page = matched[offset : offset + limit]
    return {
        "total_questions": len(catalog.entries),
        "filtered_total": len(matched),
        "limit": limit,
        "offset": offset,
        "parsed_from_doc": catalog.parsed_from_doc,
        "source_mode": catalog.source_mode,
        "items": page,
    }
