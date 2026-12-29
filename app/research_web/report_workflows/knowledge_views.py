"""Phase 4B: Unified report library search, configurable KB ingestion, and cross-period viewpoint verification."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, Field

from core.observability import get_logger

from . import collaboration_acl, correction_impact
from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

INGEST_SCOPE_CATALOG: list[dict[str, str]] = [
    {"id": "formal_report", "label": "正式报告全文", "default": "true"},
    {"id": "sections", "label": "章节结构与段落", "default": "true"},
    {"id": "charts_data", "label": "图表、数据与口径引用", "default": "true"},
    {"id": "viewpoints", "label": "研究观点及其证据", "default": "true"},
    {"id": "methods", "label": "研究方法与可复用规则候选", "default": "true"},
]

VALID_INGEST_SCOPES = {item["id"] for item in INGEST_SCOPE_CATALOG}

ATTRIBUTION_CATALOG: list[dict[str, str]] = [
    {"id": "correct_call", "label": "判断准确（逻辑与数据吻合）"},
    {"id": "data_revision", "label": "数据源修订导致偏差"},
    {"id": "condition_changed", "label": "前提条件或政策环境变化"},
    {"id": "judgment_error", "label": "主观判断或模型失误"},
]

_TIME_WINDOW_RE = re.compile(
    r"(未来\s*[一二三四五六七八九十\d]+\s*[周月天日季年]|下[周月季]|年内|下半年|上半年|Q[1-4]|未来\d+个交易日)"
)
_BENCHMARK_RE = re.compile(
    r"(低于此前[一二三四五六七八九十\d]+[周月季年]?|高于此前[一二三四五六七八九十\d]+[周月季年]?|高于|低于|超过|跑赢|跑输|回落至|升至|跌破|突破|\d+(?:\.\d+)?%|\d+(?:\.\d+)?亿)"
)
_VIEWPOINT_TRIGGER_RE = re.compile(
    r"(预计|判断|展望|观点|建议|认为|放缓|转弱|走强|净流入|净流出|超配|低配|标配|看多|看空|承压|回暖|偏弱)"
)
_SYMBOL_RE = re.compile(r"\b(\d{6}\.(?:SH|SZ|BJ)|[A-Z]{2,6}\.(?:US|HK|HI|GI))\b")


class KnowledgePolicyUpdate(BaseModel):
    auto_ingest_on_finalize: bool = True
    ingest_scopes: list[str] = Field(
        default_factory=lambda: [
            "formal_report",
            "sections",
            "charts_data",
            "viewpoints",
            "methods",
        ]
    )
    include_drafts: bool = False
    include_annotations: bool = False
    include_workbook: bool = False
    extraction_rules: list[str] = Field(default_factory=list, max_length=30)
    default_symbols: list[str] = Field(default_factory=list, max_length=20)
    default_sector: str = Field(default="", max_length=80)
    default_tags: list[str] = Field(default_factory=list, max_length=20)


class IngestRunRequest(BaseModel):
    filename: str = Field(default="", max_length=160)
    author: str = Field(default="主笔", max_length=80)
    method_used: str = Field(default="研究工作流", max_length=120)
    executor: str = Field(default="human+agent", max_length=80)
    symbols: list[str] = Field(default_factory=list, max_length=20)
    sector: str = Field(default="", max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=20)
    chart_ref: str = Field(default="", max_length=160)
    manual_override: bool = False
    correction_note: str = Field(default="", max_length=400)
    principal_id: str = Field(default="", max_length=80)
    principal_groups: list[str] = Field(default_factory=list, max_length=30)


class UpdateViewpointRequest(BaseModel):
    quote: str | None = Field(default=None, max_length=1000)
    symbols: list[str] | None = Field(default=None, max_length=20)
    time_window: str | None = Field(default=None, max_length=120)
    metric: str | None = Field(default=None, max_length=160)
    benchmark: str | None = Field(default=None, max_length=160)
    invalidation_condition: str | None = Field(default=None, max_length=240)
    confirm_quantifiable: bool | None = None
    correction_note: str | None = Field(default=None, max_length=400)


class VerifyViewpointRequest(BaseModel):
    outcome: Literal["matured_correct", "matured_incorrect", "invalidated"] = "matured_correct"
    actual_value: str = Field(default="", max_length=160)
    benchmark_value: str = Field(default="", max_length=160)
    attribution: Literal["correct_call", "data_revision", "condition_changed", "judgment_error"] = (
        "correct_call"
    )
    review_note: str = Field(default="", max_length=500)
    verified_by: str = Field(default="复盘研究员", max_length=80)
    correction_note: str = Field(default="", max_length=400)


class SyncViewpointsToLogicRequest(BaseModel):
    theme_slug: str = Field(default="", max_length=120)


_STORE_LOCK = threading.Lock()


def _manager(request: Request):
    research = getattr(request.app.state, "research", None)
    manager = getattr(research, "report_workflows", None) if research is not None else None
    if manager is None:
        raise WorkflowError("报告工作流服务未就绪", "report_workflows_unavailable", 503)
    return manager


def _store_path(manager) -> Path:
    return Path(manager.catalog.root).parent / "report-knowledge" / "store.json"


def _load_store(manager) -> dict[str, Any]:
    path = _store_path(manager)
    if not path.is_file():
        return {"policies": {}, "records": {}, "viewpoints": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("policies", {})
            data.setdefault("records", {})
            data.setdefault("viewpoints", {})
            return data
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("report_knowledge_store_read_failed", error_type=type(exc).__name__)
    return {"policies": {}, "records": {}, "viewpoints": {}}


def _save_store(manager, payload: dict[str, Any]) -> None:
    path = _store_path(manager)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".kb-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        with suppress(OSError):
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)


def _default_policy(workflow_id: str) -> dict[str, Any]:
    return {
        "workflow_id": workflow_id,
        "auto_ingest_on_finalize": True,
        "ingest_scopes": [
            "formal_report",
            "sections",
            "charts_data",
            "viewpoints",
            "methods",
        ],
        "include_drafts": False,
        "include_annotations": False,
        "include_workbook": False,
        "extraction_rules": [
            "提取含明确时间窗、指标与比较基准的可量化观点",
            "保留定性判断原句待人工确认后再计入量化胜率",
        ],
        "default_symbols": [],
        "default_sector": "",
        "default_tags": [],
        "updated_at": None,
    }


def _policy_for_workflow(manager, workflow_id: str) -> dict[str, Any]:
    with _STORE_LOCK:
        store = _load_store(manager)
        saved = store["policies"].get(workflow_id)
    merged = _default_policy(workflow_id)
    if isinstance(saved, dict):
        merged.update(saved)
    return merged


def get_workflow_knowledge_policy(workflow_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
    return {
        "workflow_id": workflow_id,
        "policy": _policy_for_workflow(manager, workflow_id),
        "scope_catalog": INGEST_SCOPE_CATALOG,
        "attribution_catalog": ATTRIBUTION_CATALOG,
    }


def save_workflow_knowledge_policy(
    workflow_id: str, body: KnowledgePolicyUpdate, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
    scopes = [s for s in body.ingest_scopes if s in VALID_INGEST_SCOPES]
    if not scopes:
        scopes = ["formal_report"]
    policy = {
        "workflow_id": workflow_id,
        "auto_ingest_on_finalize": body.auto_ingest_on_finalize,
        "ingest_scopes": scopes,
        "include_drafts": body.include_drafts,
        "include_annotations": body.include_annotations,
        "include_workbook": body.include_workbook,
        "extraction_rules": [r.strip() for r in body.extraction_rules if r and r.strip()],
        "default_symbols": [s.strip().upper() for s in body.default_symbols if s and s.strip()],
        "default_sector": body.default_sector.strip(),
        "default_tags": [t.strip() for t in body.default_tags if t and t.strip()],
        "updated_at": time.time(),
    }
    with _STORE_LOCK:
        store = _load_store(manager)
        store["policies"][workflow_id] = policy
        _save_store(manager, store)
    log.info("report_knowledge_policy_saved", workflow_id=workflow_id, scopes=scopes)
    return {
        "workflow_id": workflow_id,
        "policy": policy,
        "scope_catalog": INGEST_SCOPE_CATALOG,
        "attribution_catalog": ATTRIBUTION_CATALOG,
    }


def _locate_run_file(manager, run_id: str, filename: str) -> Path | None:
    if not filename:
        return None
    run_root = manager.catalog.run_path(run_id)
    for sub in ("outputs", "inputs"):
        candidate = run_root / sub / Path(filename).name
        if candidate.is_file():
            return candidate
    return None


def _extract_viewpoint_candidate(
    text: str,
    *,
    default_symbols: list[str],
    section_title: str,
) -> dict[str, Any] | None:
    cleaned = text.strip()
    if len(cleaned) < 6 or not _VIEWPOINT_TRIGGER_RE.search(cleaned):
        return None
    tw_match = _TIME_WINDOW_RE.search(cleaned)
    bm_match = _BENCHMARK_RE.search(cleaned)
    found_symbols = list(dict.fromkeys([*_SYMBOL_RE.findall(cleaned), *default_symbols]))
    if not found_symbols and "ETF" in cleaned.upper():
        found_symbols = ["宽基ETF"]
    time_window = tw_match.group(1) if tw_match else ""
    benchmark = bm_match.group(1) if bm_match else ""
    quantifiable = bool(time_window and benchmark)
    metric = section_title or (
        "资金净流入" if "净流入" in cleaned or "净流出" in cleaned else "研报核心指标"
    )
    return {
        "quote": cleaned[:600],
        "symbols": found_symbols,
        "time_window": time_window,
        "metric": metric,
        "benchmark": benchmark,
        "invalidation_condition": "",
        "classification": "quantifiable" if quantifiable else "qualitative_pending",
        "pending_reason": (
            "" if quantifiable else "缺少明确时间窗或比较基准，暂保留原文待人工确认后纳入量化统计"
        ),
    }


def ingest_run_to_knowledge(
    run_id: str, body: IngestRunRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = str(row["workflow_id"])
        wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
        workflow_name = str(wf_row.get("name") or workflow_id)
        period = str(row.get("period_label") or "")
        final_status = str(row.get("finalization_status") or "draft")
        policy = _policy_for_workflow(manager, workflow_id)

        if body.principal_id.strip():
            acl = collaboration_acl.evaluate_run_access(
                manager,
                row,
                principal_id=body.principal_id.strip(),
                principal_groups=body.principal_groups,
                action="kb_ingest",
                resource_scope="report_body",
            )
            if not acl["allowed"]:
                raise WorkflowError(
                    f"无知识库收录权限：{acl['reason']}",
                    "kb_ingest_forbidden",
                    403,
                )

        if (
            final_status != "finalized"
            and not policy.get("include_drafts", False)
            and not body.manual_override
        ):
            raise WorkflowError(
                "默认仅收录已定稿正式版本；如需收录草稿，请在入库策略开启草稿收录或手动覆盖",
                "draft_ingest_blocked",
                409,
            )

        target_file = body.filename.strip()
        if not target_file:
            target_file = next(
                (
                    str(a["name"])
                    for a in (row.get("artifacts") or [])
                    if isinstance(a, dict)
                    and str(a.get("name", "")).lower().endswith((".docx", ".md"))
                ),
                "",
            )
        fpath = _locate_run_file(manager, run_id, target_file) if target_file else None
        if fpath is None:
            raise WorkflowError("未找到可入库的报告文件", "ingest_file_missing", 404)

        raw = fpath.read_bytes()
        rev_sha = hashlib.sha256(raw).hexdigest()
        merged_symbols = list(
            dict.fromkeys(
                [
                    *(s.strip().upper() for s in body.symbols if s.strip()),
                    *policy["default_symbols"],
                ]
            )
        )
        merged_sector = body.sector.strip() or policy.get("default_sector", "")
        merged_tags = list(
            dict.fromkeys([*(t.strip() for t in body.tags if t.strip()), *policy["default_tags"]])
        )

        sections: list[dict[str, Any]] = []
        chart_refs: list[dict[str, Any]] = []
        extracted_vps: list[dict[str, Any]] = []

        if target_file.lower().endswith(".docx"):
            doc = OfficeDocument(target_file, raw)
            current_heading = workflow_name
            for obj in doc.items.values():
                kind = str(obj.get("kind") or "")
                val = str(obj.get("value") or "").strip()
                if not val:
                    continue
                oid = str(obj.get("id") or "")
                group = str(obj.get("group") or "")
                label = str(obj.get("label") or oid)
                if kind == "text":
                    if (
                        val.startswith(("■", "※※"))
                        or len(val) <= 28
                        and "：" not in val
                        and "。" not in val
                    ):
                        current_heading = val.lstrip("■※ ").strip() or current_heading
                    sections.append(
                        {
                            "object_id": oid,
                            "heading": current_heading,
                            "locator": f"{group} · {label}".strip(" ·"),
                            "text": val[:600],
                            "revision": rev_sha[:12],
                        }
                    )
                    if "viewpoints" in policy["ingest_scopes"]:
                        cand = _extract_viewpoint_candidate(
                            val,
                            default_symbols=merged_symbols,
                            section_title=current_heading,
                        )
                        if cand is not None:
                            extracted_vps.append(
                                {
                                    **cand,
                                    "object_id": oid,
                                    "locator": f"{group} · {label}".strip(" ·"),
                                }
                            )
                elif kind.startswith("chart_") or obj.get("source"):
                    chart_refs.append(
                        {
                            "object_id": oid,
                            "label": f"{group} · {label}".strip(" ·"),
                            "source": str(obj.get("source") or body.chart_ref or ""),
                            "value": val[:120],
                        }
                    )
        else:
            text_body = raw.decode("utf-8", errors="replace")
            for idx, para in enumerate(
                [p.strip() for p in text_body.splitlines() if p.strip()], start=1
            ):
                oid = f"md_p_{idx}"
                sections.append(
                    {
                        "object_id": oid,
                        "heading": workflow_name,
                        "locator": f"第 {idx} 段",
                        "text": para[:600],
                        "revision": rev_sha[:12],
                    }
                )
                if "viewpoints" in policy["ingest_scopes"]:
                    cand = _extract_viewpoint_candidate(
                        para, default_symbols=merged_symbols, section_title=workflow_name
                    )
                    if cand is not None:
                        extracted_vps.append({**cand, "object_id": oid, "locator": f"第 {idx} 段"})

        created_at_ts = float(row.get("created_at") or now)

    with _STORE_LOCK:
        store = _load_store(manager)
        prev_record = store["records"].get(run_id)
        supersedes = (
            prev_record.get("revision")
            if isinstance(prev_record, dict) and prev_record.get("revision") != rev_sha
            else None
        )
        correction_history = list(
            prev_record.get("correction_history") or [] if isinstance(prev_record, dict) else []
        )
        if body.correction_note.strip():
            correction_history.append(
                {
                    "at": now,
                    "from_revision": supersedes or rev_sha[:12],
                    "to_revision": rev_sha[:12],
                    "note": body.correction_note.strip(),
                }
            )

        # Incremental viewpoint upsert: keep existing verified/edited records; add new quotes; attach correction notes
        existing_for_run = [vp for vp in store["viewpoints"].values() if vp.get("run_id") == run_id]
        existing_by_oid = {
            str(vp.get("evidence_ref", {}).get("object_id") or ""): vp for vp in existing_for_run
        }
        vp_ids: list[str] = []
        created_viewpoints: list[dict[str, Any]] = []

        for item in extracted_vps:
            oid = item["object_id"]
            if oid in existing_by_oid:
                vp = existing_by_oid[oid]
                if vp.get("quote") != item["quote"] or body.correction_note.strip():
                    vp.setdefault("correction_notes", []).append(
                        {
                            "at": now,
                            "previous_quote": vp.get("quote", ""),
                            "updated_quote": item["quote"],
                            "revision": rev_sha[:12],
                            "note": body.correction_note.strip() or "后续版本增量修订",
                        }
                    )
                    vp["latest_quote"] = item["quote"]
                    vp["latest_revision"] = rev_sha[:12]
                    vp["updated_at"] = now
                vp_ids.append(vp["id"])
                created_viewpoints.append(copy.deepcopy(vp))
            else:
                vp_id = f"vp_{uuid.uuid4().hex[:10]}"
                vp = {
                    "id": vp_id,
                    "run_id": run_id,
                    "workflow_id": workflow_id,
                    "workflow_name": workflow_name,
                    "period": period,
                    "published_at": created_at_ts,
                    "author": body.author.strip() or "主笔",
                    "method_used": body.method_used.strip() or "研究工作流",
                    "executor": body.executor.strip() or "human+agent",
                    "quote": item["quote"],
                    "latest_quote": item["quote"],
                    "symbols": item["symbols"],
                    "sector": merged_sector,
                    "time_window": item["time_window"],
                    "metric": item["metric"],
                    "benchmark": item["benchmark"],
                    "invalidation_condition": item["invalidation_condition"],
                    "classification": item["classification"],
                    "pending_reason": item["pending_reason"],
                    "evidence_ref": {
                        "filename": target_file,
                        "object_id": oid,
                        "locator": item["locator"],
                        "revision": rev_sha[:12],
                        "chart_ref": body.chart_ref.strip()
                        or (chart_refs[0]["label"] if chart_refs else ""),
                    },
                    "original_revision": rev_sha[:12],
                    "latest_revision": rev_sha[:12],
                    "status": "open",
                    "verification": None,
                    "correction_notes": (
                        [
                            {
                                "at": now,
                                "previous_quote": item["quote"],
                                "updated_quote": item["quote"],
                                "revision": rev_sha[:12],
                                "note": body.correction_note.strip(),
                            }
                        ]
                        if body.correction_note.strip()
                        else []
                    ),
                    "created_at": now,
                    "updated_at": now,
                }
                store["viewpoints"][vp_id] = vp
                vp_ids.append(vp_id)
                created_viewpoints.append(copy.deepcopy(vp))

        record = {
            "run_id": run_id,
            "workflow_id": workflow_id,
            "workflow_name": workflow_name,
            "period": period,
            "filename": target_file,
            "revision": rev_sha,
            "supersedes_revision": supersedes,
            "finalization_status": final_status,
            "author": body.author.strip() or "主笔",
            "symbols": merged_symbols,
            "sector": merged_sector,
            "tags": merged_tags,
            "scopes_ingested": list(policy["ingest_scopes"]),
            "sections_count": len(sections),
            "sections": sections[:80],
            "chart_refs": chart_refs[:40],
            "viewpoint_ids": vp_ids,
            "correction_history": correction_history,
            "ingested_at": now,
        }
        store["records"][run_id] = record
        _save_store(manager, store)

    log.info(
        "report_run_ingested_to_knowledge",
        run_id=run_id,
        workflow_id=workflow_id,
        sections=len(sections),
        viewpoints=len(created_viewpoints),
        incremental=bool(supersedes),
    )
    return {
        "run_id": run_id,
        "record": record,
        "viewpoints": created_viewpoints,
        "incremental_update": bool(supersedes),
    }


def _principal_can_read_run(
    manager,
    row: dict[str, Any],
    *,
    principal_id: str,
    principal_groups: list[str],
    is_admin: bool,
) -> bool:
    if not principal_id.strip():
        return True
    acl = collaboration_acl.evaluate_run_access(
        manager,
        row,
        principal_id=principal_id.strip(),
        principal_groups=principal_groups,
        is_admin=is_admin,
        action="read",
        resource_scope="customer_pdf",
    )
    return bool(acl["allowed"])


def search_report_library(
    request: Request,
    *,
    query: str = "",
    space: str = "all",
    symbol: str = "",
    sector: str = "",
    tag: str = "",
    author: str = "",
    workflow_id: str = "",
    period: str = "",
    latest_only: bool = True,
    principal_id: str = "",
    principal_groups: str = "",
    is_admin: bool = False,
) -> dict[str, Any]:
    """Unified report library search respecting 4A ACL (Item 25 + Item 30)."""
    manager = _manager(request)
    groups = [g.strip() for g in principal_groups.split(",") if g.strip()]
    q_low = query.strip().lower()
    sym_up = symbol.strip().upper()
    sec_low = sector.strip().lower()
    tag_low = tag.strip().lower()
    auth_low = author.strip().lower()
    wf_filter = workflow_id.strip()
    per_filter = period.strip()

    with _STORE_LOCK:
        store = _load_store(manager)
        kb_records = copy.deepcopy(store["records"])
        kb_vps = copy.deepcopy(store["viewpoints"])

    entries: list[dict[str, Any]] = []
    with manager.catalog._exclusive():
        workflows = manager.catalog.data.get("workflows", {})
        runs = list(manager.catalog.data.get("runs", {}).values())
        for row in runs:
            rid = str(row["id"])
            wid = str(row["workflow_id"])
            if wf_filter and wid != wf_filter:
                continue
            if per_filter and str(row.get("period_label") or "") != per_filter:
                continue
            if not _principal_can_read_run(
                manager,
                row,
                principal_id=principal_id,
                principal_groups=groups,
                is_admin=is_admin,
            ):
                continue
            acl_policy = collaboration_acl._policy_for_workflow(manager, wid)
            row_space = str(acl_policy.get("space_type") or "personal")
            if space != "all" and row_space != space:
                continue

            rec = kb_records.get(rid) or {}
            wf_meta = workflows.get(wid) or {}
            wf_draft = wf_meta.get("draft_manifest") if isinstance(wf_meta, dict) else None
            wf_name = str(
                (wf_meta.get("name") if isinstance(wf_meta, dict) else "")
                or (wf_draft.get("name") if isinstance(wf_draft, dict) else "")
                or wid
            )
            rec_symbols = [str(s).upper() for s in (rec.get("symbols") or [])]
            rec_sector = str(rec.get("sector") or "")
            rec_tags = [str(t) for t in (rec.get("tags") or [])]
            rec_author = str(rec.get("author") or acl_policy.get("owner_id") or "")
            if sym_up and sym_up not in rec_symbols and not any(sym_up in s for s in rec_symbols):
                continue
            if sec_low and sec_low not in rec_sector.lower():
                continue
            if tag_low and not any(tag_low in t.lower() for t in rec_tags):
                continue
            if auth_low and auth_low not in rec_author.lower():
                continue

            sections_text = " ".join(
                str(s.get("text") or "") for s in (rec.get("sections") or [])[:15]
            )
            searchable = " ".join(
                [
                    wf_name,
                    wid,
                    str(row.get("period_label") or ""),
                    rec_author,
                    rec_sector,
                    " ".join(rec_symbols),
                    " ".join(rec_tags),
                    sections_text,
                ]
            ).lower()
            if q_low and q_low not in searchable:
                continue

            vp_list = [kb_vps[vid] for vid in (rec.get("viewpoint_ids") or []) if vid in kb_vps]
            entries.append(
                {
                    "run_id": rid,
                    "workflow_id": wid,
                    "workflow_name": wf_name,
                    "period": str(row.get("period_label") or ""),
                    "space_type": row_space,
                    "finalization_status": str(row.get("finalization_status") or "draft"),
                    "status": str(row.get("status") or ""),
                    "author": rec_author,
                    "symbols": rec_symbols,
                    "sector": rec_sector,
                    "tags": rec_tags,
                    "artifacts": [
                        str(a["name"])
                        for a in (row.get("artifacts") or [])
                        if isinstance(a, dict) and a.get("name")
                    ],
                    "kb_ingested": bool(rec),
                    "kb_revision": str(rec.get("revision") or "")[:12],
                    "viewpoint_count": len(vp_list),
                    "correction_count": len(rec.get("correction_history") or []),
                    "updated_at": float(row.get("updated_at") or row.get("created_at") or 0.0),
                }
            )

    # Sort: finalized first when latest_only, then newest updated_at
    entries.sort(
        key=lambda e: (1 if e["finalization_status"] == "finalized" else 0, e["updated_at"]),
        reverse=True,
    )
    if latest_only:
        deduped: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        for item in entries:
            key = (item["workflow_id"], item["period"] or item["run_id"])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append(item)
        entries = deduped

    return {
        "total": len(entries),
        "latest_only": latest_only,
        "principal_filtered": bool(principal_id.strip()),
        "items": entries,
    }


def _compute_scorecard(viewpoints: list[dict[str, Any]]) -> dict[str, Any]:
    quantifiable = [v for v in viewpoints if v.get("classification") == "quantifiable"]
    qualitative = [v for v in viewpoints if v.get("classification") != "quantifiable"]
    matured = [
        v
        for v in quantifiable
        if v.get("status") in {"matured_correct", "matured_incorrect", "invalidated"}
    ]
    correct = [v for v in matured if v.get("status") == "matured_correct"]
    open_quant = [v for v in quantifiable if v.get("status") == "open"]
    attributions: dict[str, int] = {}
    for v in matured:
        attr = str((v.get("verification") or {}).get("attribution") or "unspecified")
        attributions[attr] = attributions.get(attr, 0) + 1
    return {
        "sample_total": len(viewpoints),
        "quantifiable_count": len(quantifiable),
        "qualitative_pending_count": len(qualitative),
        "matured_count": len(matured),
        "open_quantifiable_count": len(open_quant),
        "correct_count": len(correct),
        "hit_rate": round(len(correct) / len(matured), 4) if matured else None,
        "attributions": attributions,
        "pending_reasons": list(
            dict.fromkeys(
                str(v.get("pending_reason") or "") for v in qualitative if v.get("pending_reason")
            )
        ),
    }


def _filter_accessible_viewpoints(
    manager,
    *,
    workflow_id: str = "",
    symbol: str = "",
    status: str = "",
    query: str = "",
    principal_id: str = "",
    principal_groups: list[str] | None = None,
    is_admin: bool = False,
) -> list[dict[str, Any]]:
    with _STORE_LOCK:
        store = _load_store(manager)
        all_vps = [copy.deepcopy(v) for v in store["viewpoints"].values()]

    sym_up = symbol.strip().upper()
    q_low = query.strip().lower()
    groups = principal_groups or []
    filtered: list[dict[str, Any]] = []

    with manager.catalog._exclusive():
        runs_map = manager.catalog.data.get("runs", {})
        for vp in all_vps:
            if workflow_id.strip() and vp.get("workflow_id") != workflow_id.strip():
                continue
            if status.strip() and vp.get("status") != status.strip():
                continue
            vp_syms = [str(s).upper() for s in (vp.get("symbols") or [])]
            if sym_up and sym_up not in vp_syms and not any(sym_up in s for s in vp_syms):
                continue
            if q_low:
                hay = " ".join(
                    [
                        str(vp.get("quote") or ""),
                        str(vp.get("latest_quote") or ""),
                        str(vp.get("metric") or ""),
                        str(vp.get("benchmark") or ""),
                        str(vp.get("period") or ""),
                        " ".join(vp_syms),
                    ]
                ).lower()
                if q_low not in hay:
                    continue
            row = runs_map.get(vp.get("run_id"))
            if row is not None and not _principal_can_read_run(
                manager,
                row,
                principal_id=principal_id,
                principal_groups=groups,
                is_admin=is_admin,
            ):
                continue
            filtered.append(vp)

    filtered.sort(key=lambda v: (str(v.get("period") or ""), float(v.get("published_at") or 0.0)))
    return filtered


def list_viewpoints(
    request: Request,
    *,
    workflow_id: str = "",
    symbol: str = "",
    status: str = "",
    query: str = "",
    principal_id: str = "",
    principal_groups: str = "",
    is_admin: bool = False,
) -> dict[str, Any]:
    manager = _manager(request)
    groups = [g.strip() for g in principal_groups.split(",") if g.strip()]
    items = _filter_accessible_viewpoints(
        manager,
        workflow_id=workflow_id,
        symbol=symbol,
        status=status,
        query=query,
        principal_id=principal_id,
        principal_groups=groups,
        is_admin=is_admin,
    )
    return {
        "items": items,
        "scorecard": _compute_scorecard(items),
        "attribution_catalog": ATTRIBUTION_CATALOG,
    }


def trace_earliest_viewpoint(
    request: Request,
    *,
    query: str,
    symbol: str = "",
    principal_id: str = "",
    principal_groups: str = "",
    is_admin: bool = False,
) -> dict[str, Any]:
    """Item 27 acceptance query: find earliest verifiable quote, evidence, verification & corrections."""
    manager = _manager(request)
    groups = [g.strip() for g in principal_groups.split(",") if g.strip()]
    timeline = _filter_accessible_viewpoints(
        manager,
        symbol=symbol,
        query=query,
        principal_id=principal_id,
        principal_groups=groups,
        is_admin=is_admin,
    )
    earliest = timeline[0] if timeline else None
    return {
        "query": query,
        "symbol": symbol,
        "principal_filtered": bool(principal_id.strip()),
        "earliest_match": earliest,
        "timeline": timeline,
        "scorecard": _compute_scorecard(timeline),
    }


def update_viewpoint(
    viewpoint_id: str, body: UpdateViewpointRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with _STORE_LOCK:
        store = _load_store(manager)
        vp = store["viewpoints"].get(viewpoint_id)
        if vp is None:
            raise WorkflowError("观点记录不存在", "viewpoint_not_found", 404)
        if body.quote is not None and body.quote.strip():
            vp["latest_quote"] = body.quote.strip()
        if body.symbols is not None:
            vp["symbols"] = [s.strip().upper() for s in body.symbols if s and s.strip()]
        if body.time_window is not None:
            vp["time_window"] = body.time_window.strip()
        if body.metric is not None:
            vp["metric"] = body.metric.strip()
        if body.benchmark is not None:
            vp["benchmark"] = body.benchmark.strip()
        if body.invalidation_condition is not None:
            vp["invalidation_condition"] = body.invalidation_condition.strip()
        if body.confirm_quantifiable is True or (vp.get("time_window") and vp.get("benchmark")):
            vp["classification"] = "quantifiable"
            vp["pending_reason"] = ""
        elif body.confirm_quantifiable is False:
            vp["classification"] = "qualitative_pending"
            vp["pending_reason"] = "人工标记为定性观察观点，暂不计入量化胜率"
        if body.correction_note is not None and body.correction_note.strip():
            vp.setdefault("correction_notes", []).append(
                {
                    "at": now,
                    "previous_quote": vp.get("quote", ""),
                    "updated_quote": vp.get("latest_quote", vp.get("quote", "")),
                    "revision": vp.get("latest_revision", ""),
                    "note": body.correction_note.strip(),
                }
            )
        vp["updated_at"] = now
        _save_store(manager, store)
        updated = copy.deepcopy(vp)
    log.info("report_viewpoint_updated", viewpoint_id=viewpoint_id)
    return {"viewpoint": updated}


def verify_viewpoint(
    viewpoint_id: str, body: VerifyViewpointRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with _STORE_LOCK:
        store = _load_store(manager)
        vp = store["viewpoints"].get(viewpoint_id)
        if vp is None:
            raise WorkflowError("观点记录不存在", "viewpoint_not_found", 404)
        vp["status"] = body.outcome
        vp["verification"] = {
            "outcome": body.outcome,
            "actual_value": body.actual_value.strip(),
            "benchmark_value": body.benchmark_value.strip(),
            "attribution": body.attribution,
            "review_note": body.review_note.strip(),
            "verified_by": body.verified_by.strip() or "复盘研究员",
            "verified_at": now,
        }
        if body.correction_note.strip():
            vp.setdefault("correction_notes", []).append(
                {
                    "at": now,
                    "previous_quote": vp.get("quote", ""),
                    "updated_quote": vp.get("latest_quote", vp.get("quote", "")),
                    "revision": vp.get("latest_revision", ""),
                    "note": body.correction_note.strip(),
                }
            )
        vp["updated_at"] = now
        _save_store(manager, store)
        updated = copy.deepcopy(vp)
    log.info(
        "report_viewpoint_verified",
        viewpoint_id=viewpoint_id,
        outcome=body.outcome,
        attribution=body.attribution,
    )
    return {"viewpoint": updated}


def _infer_viewpoint_stance(text: str) -> str:
    bull = ("净流入", "超配", "看多", "回暖", "走强", "上涨", "净申购", "改善", "扩张")
    bear = ("净流出", "低配", "看空", "承压", "放缓", "转弱", "下跌", "净赎回", "收缩", "回落")
    if any(k in text for k in bull) and not any(k in text for k in bear):
        return "bullish"
    if any(k in text for k in bear) and not any(k in text for k in bull):
        return "bearish"
    return "neutral"


def _extract_run_viewpoints_for_sync(
    manager, row: dict[str, Any], workflow_name: str
) -> list[dict[str, Any]]:
    """Collect stored viewpoints for a run, or extract on the fly from its primary document."""
    run_id = str(row["id"])
    with _STORE_LOCK:
        store = _load_store(manager)
        existing = [
            copy.deepcopy(v) for v in store["viewpoints"].values() if v.get("run_id") == run_id
        ]
    if existing:
        return existing

    target_file = next(
        (
            str(a["name"])
            for a in (row.get("artifacts") or [])
            if isinstance(a, dict)
            and str(a.get("name", "")).lower().endswith((".docx", ".md", ".markdown"))
        ),
        "",
    )
    fpath = _locate_run_file(manager, run_id, target_file) if target_file else None
    if fpath is None:
        return []
    raw = fpath.read_bytes()
    doc = OfficeDocument(target_file, raw)
    extracted: list[dict[str, Any]] = []
    fallback_paras: list[tuple[str, str]] = []
    for obj in doc.items.values():
        if obj.get("kind") != "text":
            continue
        val = str(obj.get("value") or "").strip()
        if len(val) < 8:
            continue
        oid = str(obj.get("id") or "")
        group = str(obj.get("group") or workflow_name)
        fallback_paras.append((oid, val))
        cand = _extract_viewpoint_candidate(val, default_symbols=[], section_title=group)
        if cand is not None:
            extracted.append(
                {
                    "id": f"vp_sync_{hashlib.sha256(f'{run_id}:{oid}'.encode()).hexdigest()[:10]}",
                    "quote": cand["quote"],
                    "symbols": cand["symbols"],
                    "metric": cand["metric"],
                    "benchmark": cand["benchmark"],
                    "time_window": cand["time_window"],
                    "classification": cand["classification"],
                }
            )
    if not extracted:
        for oid, val in fallback_paras[:3]:
            extracted.append(
                {
                    "id": f"vp_sync_{hashlib.sha256(f'{run_id}:{oid}'.encode()).hexdigest()[:10]}",
                    "quote": val[:600],
                    "symbols": [],
                    "metric": workflow_name,
                    "benchmark": "",
                    "time_window": "",
                    "classification": "qualitative_pending",
                }
            )
    return extracted[:12]


def _resolve_logic_store(service: Any) -> Any | None:
    if service is None:
        return None
    logic_svc = getattr(service, "logic", None)
    if logic_svc is None:
        return None
    store = getattr(logic_svc, "store", None) or getattr(logic_svc, "storage", None)
    if store is not None and hasattr(store, "create_claim"):
        return store
    if hasattr(logic_svc, "create_claim"):
        return logic_svc
    return None


def sync_viewpoints_to_logic(
    manager,
    run_id: str,
    *,
    principal: correction_impact.PrincipalContext,
    service: Any = None,
    theme_slug: str = "",
) -> dict[str, Any]:
    """Feedback finalized report viewpoints into Logic OS claims (graceful when Logic OS unmounted)."""
    correction_impact.enforce_report_write_boundary(principal)
    now = time.time()

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        acl = collaboration_acl.evaluate_run_access(
            manager,
            row,
            principal_id=principal.principal_id,
            principal_groups=list(principal.principal_groups),
            is_admin=principal.is_admin,
            action="read",
            resource_scope="report_body",
        )
        if not acl.get("allowed"):
            raise WorkflowError("当前账号无权同步该报告观点", "report_access_denied", 403)
        if str(row.get("finalization_status") or "") != "finalized":
            raise WorkflowError(
                "仅已正式定稿的报告可将观点同步至 Logic OS",
                "run_not_finalized",
                409,
            )
        workflow_id = str(row["workflow_id"])
        wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
        workflow_name = str(wf_row.get("name") or workflow_id)
        period = str(row.get("period_label") or "")
        row_copy = copy.deepcopy(row)

    viewpoints = _extract_run_viewpoints_for_sync(manager, row_copy, workflow_name)
    logic_store = _resolve_logic_store(service)
    if logic_store is None:
        log.info(
            "report_viewpoints_logic_sync_unmounted",
            run_id=run_id,
            candidate_count=len(viewpoints),
        )
        return {
            "run_id": run_id,
            "workflow_id": workflow_id,
            "period": period,
            "logic_available": False,
            "synced_count": 0,
            "skipped_count": len(viewpoints),
            "synced_at": now,
            "items": [],
            "message": "Logic OS 未挂载或未就绪，本次未写入外部逻辑库",
        }

    # Resolve target theme / entity lookup in Logic OS
    entities_by_symbol: dict[str, str] = {}
    default_theme_slug = ""
    try:
        if hasattr(logic_store, "list_entities"):
            for ent in logic_store.list_entities(include_archived=False) or []:
                if isinstance(ent, dict) and ent.get("symbol") and ent.get("id"):
                    entities_by_symbol[str(ent["symbol"]).upper()] = str(ent["id"])
        themes = (
            logic_store.list_themes(include_archived=False)
            if hasattr(logic_store, "list_themes")
            else []
        )
        theme_slugs = [
            str(t["slug"]) for t in (themes or []) if isinstance(t, dict) and t.get("slug")
        ]
        req_slug = theme_slug.strip()
        if req_slug and req_slug in theme_slugs:
            default_theme_slug = req_slug
        elif theme_slugs:
            default_theme_slug = theme_slugs[0]
        elif hasattr(logic_store, "create_theme"):
            created_theme = logic_store.create_theme(
                {
                    "slug": req_slug or "report-viewpoints",
                    "name": "研报定稿观点沉淀",
                    "domain": "strategy",
                    "question": "跟踪定稿研报沉淀的核心判断与证伪条件",
                }
            )
            default_theme_slug = str(created_theme.get("slug") or "report-viewpoints")
        else:
            default_theme_slug = req_slug or "report-viewpoints"
    except Exception as exc:  # noqa: BLE001
        log.warning("report_viewpoints_logic_target_failed", error_type=type(exc).__name__)
        return {
            "run_id": run_id,
            "workflow_id": workflow_id,
            "period": period,
            "logic_available": False,
            "synced_count": 0,
            "skipped_count": len(viewpoints),
            "synced_at": now,
            "items": [],
            "message": "Logic OS 目标解析失败，已安全降级",
        }

    synced_items: list[dict[str, Any]] = []
    synced_count = 0
    skipped_count = 0

    with _STORE_LOCK:
        kb_store = _load_store(manager)
        sync_map = kb_store.setdefault("logic_syncs", {}).setdefault(run_id, {})

        for vp in viewpoints:
            vp_id = str(vp.get("id") or "")
            quote = str(vp.get("latest_quote") or vp.get("quote") or "").strip()
            if not quote:
                continue
            stance = _infer_viewpoint_stance(quote)
            classification = str(vp.get("classification") or "qualitative_pending")

            prev_sync = sync_map.get(vp_id)
            if isinstance(prev_sync, dict) and prev_sync.get("claim_id"):
                skipped_count += 1
                synced_items.append(
                    {
                        "viewpoint_id": vp_id,
                        "claim_id": str(prev_sync["claim_id"]),
                        "target_kind": str(prev_sync.get("target_kind") or "theme"),
                        "target_id": str(prev_sync.get("target_id") or default_theme_slug),
                        "title": str(prev_sync.get("title") or quote[:120]),
                        "stance": stance,
                        "classification": classification,
                        "already_synced": True,
                    }
                )
                continue

            target_kind = "theme"
            target_id = default_theme_slug
            for sym in vp.get("symbols") or []:
                ent_id = entities_by_symbol.get(str(sym).upper())
                if ent_id:
                    target_kind = "entity"
                    target_id = ent_id
                    break

            claim_payload = {
                "target_kind": target_kind,
                "target_id": target_id,
                "claim_kind": "thesis",
                "evidence_tier": "L1",
                "stance": stance,
                "title": quote[:120],
                "body": quote,
                "verify_metric": str(vp.get("metric") or vp.get("benchmark") or "")[:160],
                "source_label": f"{workflow_name} · {period}".strip(" ·"),
                "source_type": "internal_report",
                "metrics_snapshot": {
                    "run_id": run_id,
                    "workflow_id": workflow_id,
                    "period": period,
                    "viewpoint_id": vp_id,
                    "classification": classification,
                    "time_window": str(vp.get("time_window") or ""),
                    "benchmark": str(vp.get("benchmark") or ""),
                },
            }
            created = logic_store.create_claim(claim_payload)
            claim_id = str(created.get("id") or "")
            entry = {
                "viewpoint_id": vp_id,
                "claim_id": claim_id,
                "target_kind": target_kind,
                "target_id": target_id,
                "title": quote[:120],
                "stance": stance,
                "classification": classification,
                "already_synced": False,
            }
            sync_map[vp_id] = {**entry, "synced_at": now}
            synced_items.append(entry)
            synced_count += 1

        _save_store(manager, kb_store)

    log.info(
        "report_viewpoints_synced_to_logic",
        run_id=run_id,
        synced_count=synced_count,
        skipped_count=skipped_count,
    )
    msg = (
        f"已同步 {synced_count} 条定稿观点至 Logic OS"
        if synced_count > 0
        else (
            f"该期 {skipped_count} 条观点已同步至 Logic OS（无重复写入）"
            if skipped_count > 0
            else "当前定稿未提取到可同步观点"
        )
    )
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "period": period,
        "logic_available": True,
        "synced_count": synced_count,
        "skipped_count": skipped_count,
        "synced_at": now,
        "items": synced_items,
        "message": msg,
    }


def sync_viewpoints_to_logic_route(
    run_id: str,
    request: Request,
    body: SyncViewpointsToLogicRequest | None = None,
) -> dict[str, Any]:
    correction_impact.require_explicit_user_action(request)
    manager = _manager(request)
    research = getattr(request.app.state, "research", None)
    principal = correction_impact.resolve_request_principal(request)
    return sync_viewpoints_to_logic(
        manager,
        run_id,
        principal=principal,
        service=research,
        theme_slug=(body.theme_slug if body is not None else ""),
    )
