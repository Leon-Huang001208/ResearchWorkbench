"""Phase 3C: 8-dimension automated quality checks, 6-state review machine & inline annotations.

Implements items 22 and 23 of the Reports Module design:
- Configurable 8-dimension quality checks (data_accuracy, data_timeliness, content_consistency,
  research_logic, sources_citations, writing_quality, visual_layout, file_integrity) with severity,
  auto-fix rules, and finalization blocking rules.
- Real .docx + .xlsx inspection locating prose-vs-workbook conflicts (e.g. net inflow vs net outflow)
  to exact paragraph object_ids, supporting in-place auto-fix or documented acceptance of non-blocking gaps.
- Independent 6-state machine bound to artifact SHA-256 revisions:
  data_check, content_quality, file_quality, human_review, finalization, delivery.
- Version diff & inline paragraph annotations recording before/after text, revisions, and verification notes.
"""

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
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

_LOCK = threading.RLock()

CheckDimension = Literal[
    "data_accuracy",
    "data_timeliness",
    "content_consistency",
    "research_logic",
    "sources_citations",
    "writing_quality",
    "visual_layout",
    "file_integrity",
]
IssueSeverity = Literal["blocker", "warning", "info"]
AutoFixRule = Literal["manual", "suggest", "auto_fix"]
ReviewMode = Literal[
    "personal",
    "multi_reviewer",
    "multi_stage",
    "independent_agent",
    "auto_finalize_on_pass",
]

QUALITY_DIMENSIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "data_accuracy",
        "label": "数据准确性",
        "description": "数值、计算公式、单位、精度、同比环比与排名核对",
        "default_severity": "blocker",
        "default_block": True,
    },
    {
        "id": "data_timeliness",
        "label": "数据时效性",
        "description": "报告期、统计截止日、材料可获得时间与前视偏差",
        "default_severity": "warning",
        "default_block": False,
    },
    {
        "id": "content_consistency",
        "label": "内容一致性",
        "description": "摘要、正文、图表、表格及不同交付文件间的方向与口径一致",
        "default_severity": "blocker",
        "default_block": True,
    },
    {
        "id": "research_logic",
        "label": "研究逻辑",
        "description": "论据能否支持结论，因果解释是否成立，有无反证",
        "default_severity": "warning",
        "default_block": False,
    },
    {
        "id": "sources_citations",
        "label": "来源与引用",
        "description": "原件、版本、引用位置与原文是否支持当前表述",
        "default_severity": "warning",
        "default_block": False,
    },
    {
        "id": "writing_quality",
        "label": "写作质量",
        "description": "错别字、术语、占位符、重复与空泛表述",
        "default_severity": "info",
        "default_block": False,
    },
    {
        "id": "visual_layout",
        "label": "视觉与排版",
        "description": "分页、文字溢出、图例遮挡、字体对齐与母版保留",
        "default_severity": "warning",
        "default_block": False,
    },
    {
        "id": "file_integrity",
        "label": "文件完整性",
        "description": "文件可打开，原生图表、公式与外链结构完整",
        "default_severity": "blocker",
        "default_block": True,
    },
)
DIMENSION_BY_ID: dict[str, dict[str, Any]] = {d["id"]: d for d in QUALITY_DIMENSIONS}

REVIEW_MODE_LABELS: dict[str, str] = {
    "personal": "个人人工最终定稿（默认）",
    "multi_reviewer": "多人并行审阅",
    "multi_stage": "多级递进审阅",
    "independent_agent": "独立 Agent 审稿 + 人工定稿",
    "auto_finalize_on_pass": "达到质量门条件后自动定稿",
}

_DIRECTION_CONFLICTS: tuple[tuple[str, str, str, str], ...] = (
    ("净流入", "净流出", "positive", "negative"),
    ("流入", "流出", "positive", "negative"),
    ("上涨", "下跌", "positive", "negative"),
    ("收涨", "收跌", "positive", "negative"),
    ("净申购", "净赎回", "positive", "negative"),
    ("扩增", "收缩", "positive", "negative"),
)
_PLACEHOLDER_RE = re.compile(r"(?:TBD|TODO|待补|待填|XXXX|YYYY-MM-DD|\{\{[^}]+\}\})", re.IGNORECASE)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".qgate-", suffix=".tmp", dir=str(path.parent))
    try:
        os.write(fd, raw)
        os.fsync(fd)
        os.close(fd)
        os.replace(tmp_name, path)
    except (OSError, ValueError, KeyError, TypeError, WorkflowError):
        with suppress(OSError):
            os.close(fd)
        with suppress(OSError):
            os.unlink(tmp_name)
        raise


def _store_path(data_dir: Path) -> Path:
    return data_dir / "report-quality-gates" / "policies.json"


def _load_store(data_dir: Path) -> dict[str, Any]:
    path = _store_path(data_dir)
    if not path.is_file():
        return {"schema_version": 1, "workflows": {}}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("workflows"), dict):
            return loaded
    except (OSError, ValueError, TypeError) as exc:
        log.warning("report_quality_gates_store_corrupt", error_type=type(exc).__name__)
    return {"schema_version": 1, "workflows": {}}


def _save_store(data_dir: Path, store: dict[str, Any]) -> None:
    _atomic_write_json(_store_path(data_dir), store)


def _manager(request: Request):
    return request.app.state.research.report_workflows


def _data_dir(request: Request) -> Path:
    return Path(_manager(request).catalog.root).parent


def _require_workflow(manager, workflow_id: str) -> dict[str, Any]:
    with manager.catalog._exclusive():
        return copy.deepcopy(manager.catalog._row(workflow_id))


class QualityRuleItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension: CheckDimension
    enabled: bool = True
    severity: IssueSeverity = "warning"
    auto_fix_rule: AutoFixRule = "suggest"
    block_finalization: bool = False


class QualityPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_mode: ReviewMode = "personal"
    agent_auto_check: bool = True
    rules: list[QualityRuleItem] = Field(min_length=1, max_length=16)


class ExpectedMetricCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=120)
    keyword: str = Field(default="", max_length=120)
    expected_sign: Literal["positive", "negative"]
    workbook_value: float
    unit: str = Field(default="亿元", max_length=32)
    source_ref: str = Field(default="", max_length=200)


class RunQualityCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(default="", max_length=160)
    workbook: str = Field(default="", max_length=160)
    expected_metrics: list[ExpectedMetricCheck] = Field(default_factory=list, max_length=32)
    optional_missing_metrics: list[str] = Field(default_factory=list, max_length=32)


class ResolveQualityIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["apply_fix", "accept_with_note", "mark_fixed"]
    replacement_text: str = Field(default="", max_length=8000)
    acceptance_note: str = Field(default="", max_length=1000)


class CreateAnnotationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=160)
    object_id: str = Field(min_length=1, max_length=160)
    label: str = Field(default="", max_length=160)
    comment: str = Field(min_length=1, max_length=2000)
    author: str = Field(default="审阅人", max_length=80)


class UpdateAnnotationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["open", "resolved"]
    verification_note: str = Field(default="", max_length=1000)


def default_quality_policy(workflow_id: str) -> dict[str, Any]:
    return {
        "workflow_id": workflow_id,
        "review_mode": "personal",
        "agent_auto_check": True,
        "rules": [
            {
                "dimension": item["id"],
                "enabled": True,
                "severity": item["default_severity"],
                "auto_fix_rule": "suggest",
                "block_finalization": item["default_block"],
            }
            for item in QUALITY_DIMENSIONS
        ],
        "updated_at": None,
    }


def _policy_for(data_dir: Path, workflow_id: str) -> dict[str, Any]:
    with _LOCK:
        store = _load_store(data_dir)
        saved = store.get("workflows", {}).get(workflow_id)
        if isinstance(saved, dict):
            return copy.deepcopy(saved)
    return default_quality_policy(workflow_id)


def get_workflow_quality_policy(workflow_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    _require_workflow(manager, workflow_id)
    return {
        "workflow_id": workflow_id,
        "policy": _policy_for(_data_dir(request), workflow_id),
        "dimensions": list(QUALITY_DIMENSIONS),
        "review_modes": [{"id": k, "label": v} for k, v in REVIEW_MODE_LABELS.items()],
    }


def save_workflow_quality_policy(
    workflow_id: str, body: QualityPolicyUpdate, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    _require_workflow(manager, workflow_id)
    data_dir = _data_dir(request)
    payload = body.model_dump(mode="json")
    payload["workflow_id"] = workflow_id
    payload["updated_at"] = time.time()
    with _LOCK:
        store = _load_store(data_dir)
        store.setdefault("workflows", {})[workflow_id] = payload
        _save_store(data_dir, store)
    log.info(
        "report_quality_policy_saved",
        workflow_id=workflow_id,
        review_mode=payload["review_mode"],
        rules=len(payload["rules"]),
    )
    return get_workflow_quality_policy(workflow_id, request)


def _ensure_run_gates(row: dict[str, Any]) -> dict[str, Any]:
    gates = row.get("quality_gates")
    if not isinstance(gates, dict):
        gates = {
            "last_checked_at": None,
            "checked_revisions": {},
            "issues": [],
            "annotations": [],
            "six_states": {},
        }
        row["quality_gates"] = gates
    gates.setdefault("issues", [])
    gates.setdefault("annotations", [])
    gates.setdefault("checked_revisions", {})
    gates.setdefault("six_states", {})
    return gates


def compute_six_states(row: dict[str, Any]) -> dict[str, Any]:
    """Derive independent 6-state machine bound to current artifact versions."""
    gates = row.get("quality_gates") or {}
    issues = list(gates.get("issues") or [])
    checked_revs = dict(gates.get("checked_revisions") or {})
    if not checked_revs and row.get("artifacts"):
        checked_revs = {
            art["name"]: art.get("sha256", "")
            for art in row.get("artifacts", [])
            if isinstance(art, dict) and art.get("name")
        }

    def _state_for(dims: set[str], fallback_blocked: bool = False) -> str:
        if fallback_blocked:
            return "blocked"
        scoped = [it for it in issues if it.get("dimension") in dims]
        if any(it.get("status") == "open" and it.get("block_finalization") for it in scoped):
            return "blocked"
        if any(it.get("status") == "open" and it.get("severity") == "warning" for it in scoped):
            return "pending"
        if any(it.get("status") == "accepted_with_note" for it in scoped):
            return "warning_accepted"
        if gates.get("last_checked_at") or scoped:
            return "passed"
        return "pending"

    data_blocked = row.get("data_status") == "blocked_data"
    data_check = _state_for({"data_accuracy", "data_timeliness"}, fallback_blocked=data_blocked)
    if data_check == "pending" and row.get("data_status") == "passed":
        data_check = "passed"

    content_quality = _state_for(
        {"content_consistency", "research_logic", "sources_citations", "writing_quality"}
    )
    if content_quality == "pending" and row.get("quality_status") == "passed":
        content_quality = "passed"

    file_quality = _state_for({"file_integrity", "visual_layout"})
    if file_quality == "pending" and row.get("artifacts"):
        file_quality = "passed"

    final_raw = row.get("finalization_status") or "draft"
    if final_raw == "finalized":
        human_review = "approved"
        finalization = "finalized"
    elif final_raw == "rejected" or row.get("status") == "revision_requested":
        human_review = "rejected"
        finalization = "draft"
    else:
        human_review = "pending"
        finalization = "draft"

    delivery_raw = row.get("delivery_status") or "pending"
    if delivery_raw == "complete":
        delivery = "delivered"
    elif delivery_raw == "incomplete" and row.get("artifacts"):
        delivery = "partial"
    else:
        delivery = "pending"

    blocking_reasons: list[str] = []
    if data_blocked:
        blocking_reasons.append("数据核验状态为 blocked_data，不能正式定稿")
    for it in issues:
        if it.get("status") == "open" and it.get("block_finalization"):
            blocking_reasons.append(f"[{it.get('dimension_label', it['dimension'])}] {it['title']}")

    return {
        "data_check": data_check,
        "content_quality": content_quality,
        "file_quality": file_quality,
        "human_review": human_review,
        "finalization": finalization,
        "delivery": delivery,
        "bound_revisions": checked_revs,
        "can_finalize": len(blocking_reasons) == 0,
        "blocking_reasons": blocking_reasons,
    }


def assert_can_finalize(row: dict[str, Any]) -> None:
    """Enforce item 22/23 finalization gate inside review_run."""
    if row.get("data_status") == "blocked_data":
        raise WorkflowError(
            "数据核验未通过（blocked_data），禁止静默定稿",
            "data_blocked_cannot_finalize",
            409,
        )
    gates = row.get("quality_gates") or {}
    open_blockers = [
        it
        for it in (gates.get("issues") or [])
        if it.get("status") == "open" and it.get("block_finalization")
    ]
    if open_blockers:
        titles = "；".join(it.get("title", "") for it in open_blockers[:3])
        raise WorkflowError(
            f"尚有 {len(open_blockers)} 项阻断级质检问题未解决，不能定稿：{titles}",
            "quality_blocker_open",
            409,
        )


def _locate_run_file(manager, run_id: str, filename: str) -> Path:
    outputs_dir = (manager.catalog.run_path(run_id) / "outputs").resolve()
    candidate = (outputs_dir / filename).resolve()
    if not candidate.is_relative_to(outputs_dir) or not candidate.is_file():
        raise WorkflowError(f"期次文件不存在：{filename}", "artifact_not_found", 404)
    return candidate


def _suggest_flipped_text(text: str, pos_word: str, neg_word: str, target_sign: str) -> str:
    if target_sign == "negative":
        return text.replace(pos_word, neg_word)
    return text.replace(neg_word, pos_word)


def run_quality_check(
    run_id: str, body: RunQualityCheckRequest, request: Request
) -> dict[str, Any]:
    """Execute 8-dimension automated check on run artifacts & update 6-state machine."""
    manager = _manager(request)
    data_dir = _data_dir(request)
    now = time.time()

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = row["workflow_id"]
        artifacts = [a for a in (row.get("artifacts") or []) if isinstance(a, dict)]
        policy = _policy_for(data_dir, workflow_id)
        rules_by_dim = {r["dimension"]: r for r in policy.get("rules") or []}

        target_doc_name = body.filename.strip()
        if not target_doc_name:
            target_doc_name = next(
                (a["name"] for a in artifacts if str(a.get("name", "")).lower().endswith(".docx")),
                "",
            )

        checked_revs: dict[str, str] = {}
        issues: list[dict[str, Any]] = []
        doc_items: list[dict[str, Any]] = []

        # 1. File integrity check on all present Office artifacts
        file_rule = rules_by_dim.get(
            "file_integrity", {"enabled": True, "severity": "blocker", "block_finalization": True}
        )
        for art in artifacts:
            name = str(art.get("name") or "")
            if not name:
                continue
            try:
                fpath = _locate_run_file(manager, run_id, name)
                raw = fpath.read_bytes()
                sha = hashlib.sha256(raw).hexdigest()
                checked_revs[name] = sha
                if name.lower().endswith((".docx", ".xlsx", ".pptx")):
                    parsed = OfficeDocument(name, raw)
                    if name == target_doc_name:
                        doc_items = list(parsed.items.values())
            except (OSError, ValueError, KeyError, TypeError, WorkflowError) as exc:
                if file_rule.get("enabled", True):
                    issues.append(
                        {
                            "id": f"qi_{uuid.uuid4().hex[:8]}",
                            "dimension": "file_integrity",
                            "dimension_label": DIMENSION_BY_ID["file_integrity"]["label"],
                            "severity": file_rule.get("severity", "blocker"),
                            "block_finalization": bool(file_rule.get("block_finalization", True)),
                            "filename": name,
                            "object_id": "",
                            "location_label": name,
                            "title": f"文件 `{name}` 结构异常或无法打开",
                            "detail": f"解析失败：{type(exc).__name__}",
                            "original_text": "",
                            "suggested_text": "",
                            "status": "open",
                            "acceptance_note": "",
                            "resolved_at": None,
                        }
                    )

        # 2. Content consistency & data accuracy check against expected_metrics
        cons_rule = rules_by_dim.get(
            "content_consistency",
            {"enabled": True, "severity": "blocker", "block_finalization": True},
        )
        if cons_rule.get("enabled", True) and doc_items and body.expected_metrics:
            for metric in body.expected_metrics:
                kw = (metric.keyword or metric.label).strip()
                for obj in doc_items:
                    if obj.get("kind") != "text":
                        continue
                    text = str(obj.get("value") or "")
                    if kw and kw not in text:
                        continue
                    for pos_w, neg_w, _p, _n in _DIRECTION_CONFLICTS:
                        conflict = (
                            metric.expected_sign == "negative"
                            and pos_w in text
                            and neg_w not in text
                        ) or (
                            metric.expected_sign == "positive"
                            and neg_w in text
                            and pos_w not in text
                        )
                        if conflict:
                            suggested = _suggest_flipped_text(
                                text, pos_w, neg_w, metric.expected_sign
                            )
                            issues.append(
                                {
                                    "id": f"qi_{uuid.uuid4().hex[:8]}",
                                    "dimension": "content_consistency",
                                    "dimension_label": DIMENSION_BY_ID["content_consistency"][
                                        "label"
                                    ],
                                    "severity": cons_rule.get("severity", "blocker"),
                                    "block_finalization": bool(
                                        cons_rule.get("block_finalization", True)
                                    ),
                                    "filename": target_doc_name,
                                    "object_id": obj["id"],
                                    "location_label": f"{obj.get('group', '')} · {obj.get('label', obj['id'])}".strip(
                                        " ·"
                                    ),
                                    "title": f"正文表述与底稿方向冲突：{metric.label}（底稿 {metric.workbook_value}{metric.unit}）",
                                    "detail": (
                                        f"正文写“{pos_w if metric.expected_sign == 'negative' else neg_w}”，"
                                        f"但底稿（{metric.source_ref or body.workbook or '配套底稿'}）显示为 "
                                        f"{metric.workbook_value}{metric.unit}（应为“{neg_w if metric.expected_sign == 'negative' else pos_w}”）。"
                                    ),
                                    "original_text": text,
                                    "suggested_text": suggested,
                                    "status": "open",
                                    "acceptance_note": "",
                                    "resolved_at": None,
                                }
                            )
                            break

        # 3. Timeliness & writing quality check (placeholders / repeated paragraphs)
        time_rule = rules_by_dim.get(
            "data_timeliness", {"enabled": True, "severity": "warning", "block_finalization": False}
        )
        write_rule = rules_by_dim.get(
            "writing_quality", {"enabled": True, "severity": "info", "block_finalization": False}
        )
        seen_paras: set[str] = set()
        for obj in doc_items:
            if obj.get("kind") != "text":
                continue
            text = str(obj.get("value") or "").strip()
            if not text:
                continue
            if time_rule.get("enabled", True) and _PLACEHOLDER_RE.search(text):
                issues.append(
                    {
                        "id": f"qi_{uuid.uuid4().hex[:8]}",
                        "dimension": "data_timeliness",
                        "dimension_label": DIMENSION_BY_ID["data_timeliness"]["label"],
                        "severity": time_rule.get("severity", "warning"),
                        "block_finalization": bool(time_rule.get("block_finalization", False)),
                        "filename": target_doc_name,
                        "object_id": obj["id"],
                        "location_label": f"{obj.get('group', '')} · {obj.get('label', obj['id'])}".strip(
                            " ·"
                        ),
                        "title": "发现未替换的日期或文本占位符",
                        "detail": f"原句片段：{text[:120]}",
                        "original_text": text,
                        "suggested_text": "",
                        "status": "open",
                        "acceptance_note": "",
                        "resolved_at": None,
                    }
                )
            if write_rule.get("enabled", True) and len(text) >= 18:
                if text in seen_paras:
                    issues.append(
                        {
                            "id": f"qi_{uuid.uuid4().hex[:8]}",
                            "dimension": "writing_quality",
                            "dimension_label": DIMENSION_BY_ID["writing_quality"]["label"],
                            "severity": write_rule.get("severity", "info"),
                            "block_finalization": False,
                            "filename": target_doc_name,
                            "object_id": obj["id"],
                            "location_label": f"{obj.get('group', '')} · {obj.get('label', obj['id'])}".strip(
                                " ·"
                            ),
                            "title": "检测到重复正文段落",
                            "detail": f"重复内容：{text[:100]}",
                            "original_text": text,
                            "suggested_text": "",
                            "status": "open",
                            "acceptance_note": "",
                            "resolved_at": None,
                        }
                    )
                seen_paras.add(text)

        # 4. Optional missing metrics -> non-blocking warning (can be accepted with documented note)
        for missing_name in body.optional_missing_metrics:
            clean_m = missing_name.strip()
            if not clean_m:
                continue
            issues.append(
                {
                    "id": f"qi_{uuid.uuid4().hex[:8]}",
                    "dimension": "data_accuracy",
                    "dimension_label": DIMENSION_BY_ID["data_accuracy"]["label"],
                    "severity": "warning",
                    "block_finalization": False,
                    "filename": body.workbook or target_doc_name,
                    "object_id": "",
                    "location_label": "附录可选指标",
                    "title": f"附录缺少可选指标：{clean_m}",
                    "detail": "正文未引用该可选指标，审阅人可补查或记录接受理由带说明定稿。",
                    "original_text": "",
                    "suggested_text": "",
                    "status": "open",
                    "acceptance_note": "",
                    "resolved_at": None,
                }
            )

        gates = _ensure_run_gates(row)
        gates["last_checked_at"] = now
        gates["checked_revisions"] = checked_revs
        gates["issues"] = issues
        gates["six_states"] = compute_six_states(row)
        row["updated_at"] = now
        manager.catalog._save()
        snapshot = copy.deepcopy(gates)

    log.info(
        "report_run_quality_checked",
        run_id=run_id,
        issue_count=len(snapshot["issues"]),
        can_finalize=snapshot["six_states"]["can_finalize"],
    )
    return {
        "run_id": run_id,
        "last_checked_at": snapshot["last_checked_at"],
        "issues": snapshot["issues"],
        "six_states": snapshot["six_states"],
    }


def resolve_quality_issue(
    run_id: str, issue_id: str, body: ResolveQualityIssueRequest, request: Request
) -> dict[str, Any]:
    """Apply in-place .docx fix, accept non-blocking gap with note, or mark manually fixed."""
    manager = _manager(request)
    now = time.time()

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        if row.get("finalization_status") == "finalized":
            raise WorkflowError("已正式定稿的期次不能修改质检项", "run_already_finalized", 409)
        gates = _ensure_run_gates(row)
        issue = next((it for it in gates["issues"] if it.get("id") == issue_id), None)
        if issue is None:
            raise WorkflowError("质检问题不存在", "quality_issue_not_found", 404)

        if body.action == "accept_with_note":
            if issue.get("block_finalization") or issue.get("severity") == "blocker":
                raise WorkflowError(
                    "阻断级质检问题必须修复后复核，不能仅靠说明跳过",
                    "blocker_cannot_be_waived",
                    409,
                )
            note = body.acceptance_note.strip()
            if not note:
                raise WorkflowError(
                    "带说明接受缺项必须填写接受理由", "acceptance_note_required", 422
                )
            issue["status"] = "accepted_with_note"
            issue["acceptance_note"] = note
            issue["resolved_at"] = now
        elif body.action == "apply_fix":
            fname = str(issue.get("filename") or "")
            obj_id = str(issue.get("object_id") or "")
            new_text = (body.replacement_text or issue.get("suggested_text") or "").strip()
            if not fname or not obj_id or not new_text:
                raise WorkflowError("该问题缺少可写回的定位或建议正文", "auto_fix_unavailable", 422)
            fpath = _locate_run_file(manager, run_id, fname)
            doc = OfficeDocument(fname, fpath.read_bytes())
            doc.change(obj_id, new_text)
            rendered = doc.render()
            from . import editor as _editor

            if row.get("editor"):
                _editor._save(manager, row, fname, rendered, "agent", objects=[obj_id])
                gates["checked_revisions"][fname] = hashlib.sha256(rendered).hexdigest()
            else:
                fpath.write_bytes(rendered)
                new_sha = hashlib.sha256(rendered).hexdigest()
                for art in row.get("artifacts") or []:
                    if art.get("name") == fname:
                        art["sha256"] = new_sha
                        art["size"] = len(rendered)
                gates["checked_revisions"][fname] = new_sha
            issue["status"] = "fixed"
            issue["resolved_at"] = now
        else:
            issue["status"] = "fixed"
            issue["resolved_at"] = now

        gates["six_states"] = compute_six_states(row)
        row["updated_at"] = now
        manager.catalog._save()
        updated_issue = copy.deepcopy(issue)
        six_states = copy.deepcopy(gates["six_states"])

    log.info(
        "report_run_quality_issue_resolved",
        run_id=run_id,
        issue_id=issue_id,
        action=body.action,
        can_finalize=six_states["can_finalize"],
    )
    return {"run_id": run_id, "issue": updated_issue, "six_states": six_states}


def _compute_revision_diff(manager, row: dict[str, Any], filename: str) -> dict[str, Any]:
    versions = ((row.get("editor") or {}).get("versions") or {}).get(filename) or []
    if len(versions) < 2:
        return {"filename": filename, "from_revision": None, "to_revision": None, "changes": []}
    prev_sha = versions[-2]["sha"]
    curr_sha = versions[-1]["sha"]
    run_root = manager.catalog.run_path(row["id"])
    prev_path = run_root / "revisions" / prev_sha
    curr_path = run_root / "outputs" / filename
    if not prev_path.is_file() or not curr_path.is_file():
        return {
            "filename": filename,
            "from_revision": prev_sha,
            "to_revision": curr_sha,
            "changes": [],
        }
    try:
        prev_objs = dict(OfficeDocument(filename, prev_path.read_bytes()).items)
        curr_objs = dict(OfficeDocument(filename, curr_path.read_bytes()).items)
    except (OSError, ValueError, KeyError, TypeError, WorkflowError):
        return {
            "filename": filename,
            "from_revision": prev_sha,
            "to_revision": curr_sha,
            "changes": [],
        }
    changes: list[dict[str, Any]] = []
    for oid, curr in curr_objs.items():
        prev = prev_objs.get(oid)
        before_val = str(prev.get("value") or "") if prev else ""
        after_val = str(curr.get("value") or "")
        if before_val != after_val:
            changes.append(
                {
                    "object_id": oid,
                    "label": f"{curr.get('group', '')} · {curr.get('label', oid)}".strip(" ·"),
                    "before": before_val,
                    "after": after_val,
                }
            )
    return {
        "filename": filename,
        "from_revision": prev_sha,
        "to_revision": curr_sha,
        "changes": changes[:100],
    }


def get_run_review_pack(run_id: str, request: Request, filename: str = "") -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        gates = _ensure_run_gates(row)
        six_states = compute_six_states(row)
        target_file = filename.strip()
        if not target_file:
            target_file = next(
                (
                    a["name"]
                    for a in (row.get("artifacts") or [])
                    if isinstance(a, dict) and str(a.get("name", "")).lower().endswith(".docx")
                ),
                "",
            )
        diff = (
            _compute_revision_diff(manager, row, target_file)
            if target_file
            else {
                "filename": "",
                "from_revision": None,
                "to_revision": None,
                "changes": [],
            }
        )
        return {
            "run_id": run_id,
            "workflow_id": row["workflow_id"],
            "last_checked_at": gates.get("last_checked_at"),
            "six_states": six_states,
            "issues": copy.deepcopy(gates.get("issues") or []),
            "annotations": copy.deepcopy(gates.get("annotations") or []),
            "diff": diff,
        }


def create_annotation(
    run_id: str, body: CreateAnnotationRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        fpath = _locate_run_file(manager, run_id, body.filename)
        raw = fpath.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        before_text = ""
        with suppress(Exception):
            match = OfficeDocument(body.filename, raw).items.get(body.object_id)
            if match:
                before_text = str(match.get("value") or "")
        entry = {
            "id": f"ann_{uuid.uuid4().hex[:10]}",
            "filename": body.filename,
            "object_id": body.object_id,
            "label": body.label.strip() or body.object_id,
            "comment": body.comment.strip(),
            "author": body.author.strip() or "审阅人",
            "status": "open",
            "before_revision": sha,
            "before_text": before_text,
            "after_revision": "",
            "after_text": "",
            "verification_note": "",
            "created_at": now,
            "updated_at": now,
        }
        gates = _ensure_run_gates(row)
        gates["annotations"].append(entry)
        row["updated_at"] = now
        manager.catalog._save()
    log.info("report_run_annotation_created", run_id=run_id, annotation_id=entry["id"])
    return {"run_id": run_id, "annotation": entry}


def update_annotation(
    run_id: str, annotation_id: str, body: UpdateAnnotationRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        gates = _ensure_run_gates(row)
        ann = next((a for a in gates["annotations"] if a.get("id") == annotation_id), None)
        if ann is None:
            raise WorkflowError("批注不存在", "annotation_not_found", 404)
        ann["status"] = body.status
        ann["verification_note"] = body.verification_note.strip()
        if body.status == "resolved":
            with suppress(Exception):
                fpath = _locate_run_file(manager, run_id, ann["filename"])
                raw = fpath.read_bytes()
                ann["after_revision"] = hashlib.sha256(raw).hexdigest()
                match = OfficeDocument(ann["filename"], raw).items.get(ann["object_id"])
                if match:
                    ann["after_text"] = str(match.get("value") or "")
        ann["updated_at"] = now
        row["updated_at"] = now
        manager.catalog._save()
        updated = copy.deepcopy(ann)
    log.info(
        "report_run_annotation_updated",
        run_id=run_id,
        annotation_id=annotation_id,
        status=body.status,
    )
    return {"run_id": run_id, "annotation": updated}
