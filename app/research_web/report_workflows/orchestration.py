"""Phase 3A: Report orchestration, research depth (L0-L5), institute collaboration & workflow reuse.

Implements items 13 and 16-19 (first half) of the Reports Module design:
- Report/section/object research depth tiers (L0-L5) with default gap-filling policy.
- External Harness lead & institute-group collaboration modes (solo / fixed_division / lead_decides).
- Capability four-tier constraints (required / recommended / optional / disabled) for skills, tools, frameworks.
- Mid-run ad-hoc section collaboration & dynamic depth elevation with divergence and partial-source-gap tracking.
- "Save as production workflow" extraction from a successful/reviewed run.
"""

from __future__ import annotations

import copy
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
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.observability import get_logger

from ..capabilities.institute import INSTITUTE_GROUP_BY_ID, INSTITUTE_GROUPS
from .models import WorkflowError

log = get_logger(__name__)

_LOCK = threading.RLock()

DepthTier = Literal["L0", "L1", "L2", "L3", "L4", "L5"]
GapPolicy = Literal["existing_only", "fill_gaps_on_demand", "full_framework_refresh"]
CollaborationMode = Literal["solo", "fixed_division", "lead_decides"]
CapabilityTier = Literal["required", "recommended", "optional", "disabled"]
CapabilityKind = Literal["skill", "tool", "framework"]
CollaborationRole = Literal["research", "independent_review", "verification"]
CollaborationStatus = Literal["pending", "running", "completed", "blocked", "cancelled"]

RESEARCH_DEPTH_TIERS: tuple[dict[str, str], ...] = (
    {"id": "L0", "label": "L0 保留原文", "description": "沿用已确认的固定内容（如免责声明）"},
    {
        "id": "L1",
        "label": "L1 更新数据",
        "description": "刷新底稿、公式和关联图表（如产品数据附表）",
    },
    {"id": "L2", "label": "L2 描述变化", "description": "按统一口径客观描述本期事实与变动"},
    {"id": "L3", "label": "L3 分析贡献", "description": "比较各分项拆解，解释总量变化与归因"},
    {"id": "L4", "label": "L4 主动研究", "description": "遇到证据缺口主动补查材料，检验多种解释"},
    {"id": "L5", "label": "L5 交叉审阅", "description": "组织多视角分析与独立审阅，核对反证和分歧"},
)
DEPTH_ORDER: dict[str, int] = {item["id"]: idx for idx, item in enumerate(RESEARCH_DEPTH_TIERS)}
DEPTH_LABELS: dict[str, str] = {item["id"]: item["label"] for item in RESEARCH_DEPTH_TIERS}

GAP_POLICY_LABELS: dict[str, str] = {
    "existing_only": "仅使用已有材料",
    "fill_gaps_on_demand": "遇到缺口主动补查（默认）",
    "full_framework_refresh": "每期按完整框架重新研究",
}

COLLABORATION_MODE_LABELS: dict[str, str] = {
    "solo": "单 Agent 独立完成",
    "fixed_division": "按预设分工协作",
    "lead_decides": "主笔按复杂度决定协作（默认）",
}

CAPABILITY_TIER_LABELS: dict[str, str] = {
    "required": "必用",
    "recommended": "推荐",
    "optional": "可选",
    "disabled": "禁用",
}

_WORKFLOW_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".orch-", suffix=".tmp", dir=str(path.parent))
    try:
        os.write(fd, raw)
        os.fsync(fd)
        os.close(fd)
        os.replace(tmp_name, path)
    except Exception:
        with suppress(OSError):
            os.close(fd)
        with suppress(OSError):
            os.unlink(tmp_name)
        raise


def _store_path(data_dir: Path) -> Path:
    return data_dir / "report-orchestration" / "workflows.json"


def _load_store(data_dir: Path) -> dict[str, Any]:
    path = _store_path(data_dir)
    if not path.is_file():
        return {"schema_version": 1, "workflows": {}}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("workflows"), dict):
            return loaded
    except (OSError, ValueError, TypeError) as exc:
        log.warning("report_orchestration_store_corrupt", error_type=type(exc).__name__)
    return {"schema_version": 1, "workflows": {}}


def _save_store(data_dir: Path, store: dict[str, Any]) -> None:
    _atomic_write_json(_store_path(data_dir), store)


def _manager(request: Request):
    return request.app.state.research.report_workflows


def _data_dir(request: Request) -> Path:
    return Path(_manager(request).catalog.root).parent


def _require_workflow_exists(manager, workflow_id: str) -> dict[str, Any]:
    with manager.catalog._exclusive():
        return copy.deepcopy(manager.catalog._row(workflow_id))


def _validate_group_id(group_id: str) -> str:
    cleaned = (group_id or "").strip()
    if cleaned and cleaned not in INSTITUTE_GROUP_BY_ID:
        raise WorkflowError(f"未知的研究所分组：{cleaned}", "invalid_institute_group", 422)
    return cleaned


class ObjectDepthOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_id: str = Field(min_length=1, max_length=120)
    label: str = Field(default="", max_length=160)
    depth: DepthTier


class SectionDepthRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=1, max_length=80)
    section_title: str = Field(min_length=1, max_length=160)
    depth: DepthTier = "L3"
    gap_policy: GapPolicy | None = None
    object_overrides: list[ObjectDepthOverride] = Field(default_factory=list, max_length=64)


class LeadAgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="external_harness", min_length=1, max_length=80)
    connection_id: str = Field(default="", max_length=120)
    institute_group: str = Field(default="", max_length=64)

    @field_validator("institute_group")
    @classmethod
    def check_group(cls, value: str) -> str:
        return _validate_group_id(value)


class SectionAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=1, max_length=80)
    section_title: str = Field(min_length=1, max_length=160)
    institute_group: str = Field(default="", max_length=64)
    executor: str = Field(default="external_harness", min_length=1, max_length=80)
    role: Literal["author", "co_researcher", "independent_reviewer"] = "author"
    independent_review: bool = False
    notes: str = Field(default="", max_length=600)

    @field_validator("institute_group")
    @classmethod
    def check_group(cls, value: str) -> str:
        return _validate_group_id(value)


class CapabilityConstraint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=120)
    name: str = Field(default="", max_length=160)
    kind: CapabilityKind = "skill"
    tier: CapabilityTier = "recommended"
    scope: Literal["report", "section"] = "report"
    section_id: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def validate_scope(self) -> CapabilityConstraint:
        if self.scope == "section" and not self.section_id.strip():
            raise WorkflowError(
                "章节级能力约束必须指定 section_id", "invalid_capability_scope", 422
            )
        if not self.name.strip():
            self.name = self.id
        return self


class OrchestrationConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_depth: DepthTier = "L3"
    gap_policy: GapPolicy = "fill_gaps_on_demand"
    section_depths: list[SectionDepthRule] = Field(default_factory=list, max_length=64)
    collaboration_mode: CollaborationMode = "lead_decides"
    lead_agent: LeadAgentConfig = Field(default_factory=LeadAgentConfig)
    section_assignments: list[SectionAssignment] = Field(default_factory=list, max_length=64)
    capability_constraints: list[CapabilityConstraint] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def validate_no_capability_conflicts(self) -> OrchestrationConfigUpdate:
        seen_tiers: dict[tuple[str, str, str, str], str] = {}
        for item in self.capability_constraints:
            key = (item.kind, item.id.strip().lower(), item.scope, item.section_id.strip())
            prev = seen_tiers.get(key)
            if prev is not None and {prev, item.tier} == {"required", "disabled"}:
                raise WorkflowError(
                    f"同一范围内能力 `{item.id}` 不能同时设为必用和禁用",
                    "capability_constraint_conflict",
                    422,
                )
            seen_tiers[key] = item.tier
        return self


class CollaborationDivergence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1, max_length=200)
    viewpoint_a: str = Field(min_length=1, max_length=600)
    viewpoint_b: str = Field(min_length=1, max_length=600)
    resolved: bool = False
    resolution_note: str = Field(default="", max_length=600)


class AffectedObjectGap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_id: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=400)


class AddRunCollaborationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=1, max_length=80)
    section_title: str = Field(min_length=1, max_length=160)
    institute_group: str = Field(default="strategy", max_length=64)
    executor: str = Field(default="external_harness", min_length=1, max_length=80)
    role: CollaborationRole = "independent_review"
    depth: DepthTier = "L4"
    instruction: str = Field(min_length=1, max_length=2000)
    elevate_section_depth: bool = True

    @field_validator("institute_group")
    @classmethod
    def check_group(cls, value: str) -> str:
        return _validate_group_id(value)


class UpdateRunCollaborationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: CollaborationStatus | None = None
    actual_executor: str | None = Field(default=None, max_length=80)
    depth: DepthTier | None = None
    skills_used: list[str] | None = Field(default=None, max_length=32)
    data_sources: list[str] | None = Field(default=None, max_length=32)
    evidence_summary: str | None = Field(default=None, max_length=4000)
    conclusion: str | None = Field(default=None, max_length=4000)
    divergences: list[CollaborationDivergence] | None = Field(default=None, max_length=20)
    missing_sources: list[str] | None = Field(default=None, max_length=20)
    affected_objects: list[AffectedObjectGap] | None = Field(default=None, max_length=40)


class SaveRunAsWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["create_workflow", "update_project"] = "create_workflow"
    workflow_id: str = Field(default="", max_length=80)
    name: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=4000)
    publish: bool = True
    include_orchestration: bool = True
    include_steps: bool = True

    @model_validator(mode="after")
    def validate_target(self) -> SaveRunAsWorkflowRequest:
        if self.mode == "create_workflow":
            cleaned = self.workflow_id.strip()
            if not cleaned or not _WORKFLOW_ID_RE.match(cleaned) or len(cleaned) < 2:
                raise WorkflowError(
                    "新建生产流程需提供合法的 workflow_id（小写字母、数字和连字符）",
                    "invalid_workflow_id",
                    422,
                )
            if not self.name.strip():
                raise WorkflowError("新建生产流程需提供名称", "invalid_workflow_name", 422)
            self.workflow_id = cleaned
            self.name = self.name.strip()
        return self


def default_orchestration_config(
    workflow_id: str, manifest_row: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "workflow_id": workflow_id,
        "default_depth": "L3",
        "gap_policy": "fill_gaps_on_demand",
        "section_depths": [],
        "collaboration_mode": "lead_decides",
        "lead_agent": {
            "name": "external_harness",
            "connection_id": "",
            "institute_group": "",
        },
        "section_assignments": [],
        "capability_constraints": [],
        "updated_at": None,
    }


def _enrich_config(config: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(config)
    for item in out.get("section_assignments", []):
        gid = item.get("institute_group") or ""
        item["institute_group_name"] = INSTITUTE_GROUP_BY_ID.get(gid, {}).get("name", "")
    lead = out.get("lead_agent") or {}
    lead_gid = lead.get("institute_group") or ""
    lead["institute_group_name"] = INSTITUTE_GROUP_BY_ID.get(lead_gid, {}).get("name", "")
    out["lead_agent"] = lead
    return out


def get_workflow_orchestration(workflow_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    row = _require_workflow_exists(manager, workflow_id)
    data_dir = _data_dir(request)
    with _LOCK:
        store = _load_store(data_dir)
        saved = store.get("workflows", {}).get(workflow_id)
        cfg = (
            copy.deepcopy(saved)
            if isinstance(saved, dict)
            else default_orchestration_config(workflow_id, row)
        )
    return {
        "workflow_id": workflow_id,
        "config": _enrich_config(cfg),
        "depth_tiers": list(RESEARCH_DEPTH_TIERS),
        "gap_policies": [{"id": key, "label": label} for key, label in GAP_POLICY_LABELS.items()],
        "collaboration_modes": [
            {"id": key, "label": label} for key, label in COLLABORATION_MODE_LABELS.items()
        ],
        "capability_tiers": [
            {"id": key, "label": label} for key, label in CAPABILITY_TIER_LABELS.items()
        ],
        "institute_groups": [
            {
                "id": g["id"],
                "name": g["name"],
                "division": g["division"],
                "description": g["description"],
            }
            for g in INSTITUTE_GROUPS
        ],
    }


def save_workflow_orchestration(
    workflow_id: str, body: OrchestrationConfigUpdate, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    _require_workflow_exists(manager, workflow_id)
    data_dir = _data_dir(request)
    payload = body.model_dump(mode="json")
    payload["workflow_id"] = workflow_id
    payload["updated_at"] = time.time()
    with _LOCK:
        store = _load_store(data_dir)
        store.setdefault("workflows", {})[workflow_id] = payload
        _save_store(data_dir, store)
    log.info(
        "report_orchestration_saved",
        workflow_id=workflow_id,
        default_depth=payload["default_depth"],
        collaboration_mode=payload["collaboration_mode"],
        constraints=len(payload["capability_constraints"]),
    )
    return get_workflow_orchestration(workflow_id, request)


def orchestration_summary_for_brief(
    data_dir: Path,
    workflow_id: str,
    run_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return orchestration config & run-level ad-hoc collaborations for Brief / Harness."""
    with _LOCK:
        store = _load_store(data_dir)
        saved = store.get("workflows", {}).get(workflow_id)
        cfg = (
            copy.deepcopy(saved)
            if isinstance(saved, dict)
            else default_orchestration_config(workflow_id)
        )
    enriched = _enrich_config(cfg)
    run_orch = copy.deepcopy((run_row or {}).get("orchestration") or {})
    collaborations = list(run_orch.get("collaborations") or [])
    elevated_depths = dict(run_orch.get("elevated_depths") or {})
    unresolved_divergences = sum(
        1
        for item in collaborations
        for div in (item.get("divergences") or [])
        if not div.get("resolved")
    )
    return {
        "config": enriched,
        "elevated_depths": elevated_depths,
        "collaborations": collaborations,
        "unresolved_divergence_count": unresolved_divergences,
    }


def render_orchestration_brief_lines(summary: dict[str, Any]) -> list[str]:
    """Render concise Markdown directives for external Harness agents."""
    cfg = summary.get("config") or {}
    collabs = summary.get("collaborations") or []
    elevated = summary.get("elevated_depths") or {}
    has_custom = bool(
        cfg.get("updated_at")
        or cfg.get("section_depths")
        or cfg.get("section_assignments")
        or cfg.get("capability_constraints")
        or collabs
        or elevated
    )
    if not has_custom:
        return []
    lines: list[str] = ["", "## 研究深度、研究所分工与能力约束"]
    depth = cfg.get("default_depth", "L3")
    gap_policy = cfg.get("gap_policy", "fill_gaps_on_demand")
    collab_mode = cfg.get("collaboration_mode", "lead_decides")
    lines.append(
        f"- 默认研究深度：`{DEPTH_LABELS.get(depth, depth)}`；缺口策略：`{GAP_POLICY_LABELS.get(gap_policy, gap_policy)}`"
    )
    lead = cfg.get("lead_agent") or {}
    lead_group = f"（{lead['institute_group_name']}）" if lead.get("institute_group_name") else ""
    lines.append(
        f"- 协作模式：`{COLLABORATION_MODE_LABELS.get(collab_mode, collab_mode)}`；主笔：`{lead.get('name', 'external_harness')}`{lead_group}"
    )
    for sec in cfg.get("section_depths") or []:
        sec_depth = elevated.get(sec["section_id"], sec["depth"])
        lines.append(
            f"- 章节深度 `{sec['section_title']}`：`{DEPTH_LABELS.get(sec_depth, sec_depth)}`"
        )
    for sec_id, sec_depth in elevated.items():
        if not any(s.get("section_id") == sec_id for s in (cfg.get("section_depths") or [])):
            lines.append(f"- 执行中提升深度 `{sec_id}`：`{DEPTH_LABELS.get(sec_depth, sec_depth)}`")
    for assign in cfg.get("section_assignments") or []:
        gname = assign.get("institute_group_name") or assign.get("institute_group") or "未指定组"
        rev_tag = "（需独立审阅）" if assign.get("independent_review") else ""
        lines.append(
            f"- 章节分工 `{assign['section_title']}`：{gname} / `{assign['executor']}` [{assign['role']}]{rev_tag}"
        )
    constraints = cfg.get("capability_constraints") or []
    if constraints:
        grouped: dict[str, list[str]] = {
            "required": [],
            "recommended": [],
            "optional": [],
            "disabled": [],
        }
        for c in constraints:
            tier = c.get("tier", "recommended")
            scope_tag = f"@{c['section_id']}" if c.get("scope") == "section" else ""
            grouped.setdefault(tier, []).append(f"`{c['id']}`({c.get('kind', 'skill')}{scope_tag})")
        for tier in ("required", "recommended", "optional", "disabled"):
            if grouped.get(tier):
                lines.append(
                    f"- 能力约束【{CAPABILITY_TIER_LABELS[tier]}】：{', '.join(grouped[tier])}"
                )
    if collabs:
        lines.append("- 本期动态追加协作任务（仅处理指定章节，保留其他章节进度）：")
        for item in collabs:
            gname = item.get("institute_group_name") or item.get("institute_group") or "研究组"
            lines.append(
                f"  - [{item['status']}] `{item['section_title']}` · {gname}（{DEPTH_LABELS.get(item['depth'], item['depth'])}）：{item['instruction']}"
            )
            if item.get("missing_sources"):
                lines.append(f"    - 暂不可读来源：{', '.join(item['missing_sources'])}")
    return lines


def _ensure_run_orchestration(row: dict[str, Any]) -> dict[str, Any]:
    orch = row.get("orchestration")
    if not isinstance(orch, dict):
        orch = {"elevated_depths": {}, "collaborations": []}
        row["orchestration"] = orch
    orch.setdefault("elevated_depths", {})
    orch.setdefault("collaborations", [])
    return orch


def list_run_collaborations(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = row["workflow_id"]
        orch = copy.deepcopy(
            row.get("orchestration") or {"elevated_depths": {}, "collaborations": []}
        )
    items = list(orch.get("collaborations") or [])
    unresolved = sum(
        1 for it in items for d in (it.get("divergences") or []) if not d.get("resolved")
    )
    affected_total = sum(len(it.get("affected_objects") or []) for it in items)
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "elevated_depths": dict(orch.get("elevated_depths") or {}),
        "items": items,
        "summary": {
            "total": len(items),
            "completed": sum(1 for it in items if it.get("status") == "completed"),
            "blocked": sum(1 for it in items if it.get("status") == "blocked"),
            "unresolved_divergences": unresolved,
            "affected_objects": affected_total,
        },
        "institute_groups": [
            {"id": g["id"], "name": g["name"], "division": g["division"]} for g in INSTITUTE_GROUPS
        ],
        "depth_tiers": list(RESEARCH_DEPTH_TIERS),
    }


def add_run_collaboration(
    run_id: str, body: AddRunCollaborationRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    group_info = INSTITUTE_GROUP_BY_ID.get(body.institute_group, {})
    entry: dict[str, Any] = {
        "id": f"collab_{uuid.uuid4().hex[:10]}",
        "section_id": body.section_id.strip(),
        "section_title": body.section_title.strip(),
        "institute_group": body.institute_group,
        "institute_group_name": group_info.get("name", ""),
        "executor": body.executor.strip(),
        "actual_executor": "",
        "role": body.role,
        "depth": body.depth,
        "instruction": body.instruction.strip(),
        "status": "pending",
        "skills_used": [],
        "data_sources": [],
        "evidence_summary": "",
        "conclusion": "",
        "divergences": [],
        "missing_sources": [],
        "affected_objects": [],
        "preserved_other_sections": True,
        "requested_at": now,
        "updated_at": now,
    }
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        if row.get("finalization_status") == "finalized":
            raise WorkflowError("已正式定稿的期次不能追加协作任务", "run_already_finalized", 409)
        orch = _ensure_run_orchestration(row)
        orch["collaborations"].append(entry)
        if body.elevate_section_depth:
            prev_depth = orch["elevated_depths"].get(entry["section_id"])
            if prev_depth is None or DEPTH_ORDER.get(body.depth, 0) > DEPTH_ORDER.get(
                prev_depth, 0
            ):
                orch["elevated_depths"][entry["section_id"]] = body.depth
        row["updated_at"] = now
        manager.catalog._save()
    log.info(
        "report_run_collaboration_added",
        run_id=run_id,
        collab_id=entry["id"],
        section_id=entry["section_id"],
        institute_group=entry["institute_group"],
        depth=entry["depth"],
    )
    result = list_run_collaborations(run_id, request)
    result["collaboration"] = entry
    return result


def update_run_collaboration(
    run_id: str, collab_id: str, body: UpdateRunCollaborationRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        orch = _ensure_run_orchestration(row)
        target = next((it for it in orch["collaborations"] if it.get("id") == collab_id), None)
        if target is None:
            raise WorkflowError("协作任务不存在", "collaboration_not_found", 404)
        if body.status is not None:
            target["status"] = body.status
        if body.actual_executor is not None:
            target["actual_executor"] = body.actual_executor.strip()
        if body.depth is not None:
            target["depth"] = body.depth
            orch["elevated_depths"][target["section_id"]] = body.depth
        if body.skills_used is not None:
            target["skills_used"] = [s.strip() for s in body.skills_used if s.strip()]
        if body.data_sources is not None:
            target["data_sources"] = [s.strip() for s in body.data_sources if s.strip()]
        if body.evidence_summary is not None:
            target["evidence_summary"] = body.evidence_summary.strip()
        if body.conclusion is not None:
            target["conclusion"] = body.conclusion.strip()
        if body.divergences is not None:
            target["divergences"] = [d.model_dump(mode="json") for d in body.divergences]
        if body.missing_sources is not None:
            target["missing_sources"] = [s.strip() for s in body.missing_sources if s.strip()]
        if body.affected_objects is not None:
            target["affected_objects"] = [a.model_dump(mode="json") for a in body.affected_objects]
            target["preserved_other_sections"] = True
        target["updated_at"] = now
        row["updated_at"] = now
        manager.catalog._save()
        updated = copy.deepcopy(target)
    log.info(
        "report_run_collaboration_updated",
        run_id=run_id,
        collab_id=collab_id,
        status=updated["status"],
        divergences=len(updated["divergences"]),
        affected_objects=len(updated["affected_objects"]),
    )
    result = list_run_collaborations(run_id, request)
    result["collaboration"] = updated
    return result


def save_run_as_workflow(
    run_id: str, body: SaveRunAsWorkflowRequest, request: Request
) -> dict[str, Any]:
    """Extract reusable workflow steps, division, skills, tools & formats from a run."""
    manager = _manager(request)
    data_dir = _data_dir(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        source_workflow_id = row["workflow_id"]
        version = int(row.get("version") or 1)
        run_copy = copy.deepcopy(row)

    source_brief = manager.harness.build_brief(
        source_workflow_id, version=version, run_id=run_id, include_templates=False
    )
    source_orch = orchestration_summary_for_brief(data_dir, source_workflow_id, run_copy)
    source_cfg = copy.deepcopy(source_orch["config"])

    # Merge executed step_states (if present) with workflow blueprint steps
    extracted_steps: list[dict[str, Any]] = []
    raw_steps = run_copy.get("step_states") or source_brief.get("workflow_steps") or []
    for idx, step in enumerate(raw_steps, 1):
        if not isinstance(step, dict):
            continue
        title = str(step.get("title") or "").strip()
        if not title:
            continue
        extracted_steps.append(
            {
                "id": str(step.get("id") or f"step_{idx:02d}")[:64],
                "title": title[:160],
                "stage": str(step.get("stage") or step.get("type") or "custom")[:48],
                "channels": list(step.get("channels") or [])[:8],
                "instruction": str(step.get("instruction") or "")[:2000],
                "targets": list(step.get("targets") or [])[:20],
            }
        )

    # Merge skills & data sources observed in collaborations
    merged_skills = list(source_brief.get("recommended_skills") or [])
    merged_tools = list(source_brief.get("recommended_datahub_tools") or [])
    assignments = list(source_cfg.get("section_assignments") or [])
    existing_assign_keys = {
        (a.get("section_id"), a.get("institute_group"), a.get("role")) for a in assignments
    }
    for collab in source_orch.get("collaborations") or []:
        for sk in collab.get("skills_used") or []:
            if sk and sk not in merged_skills:
                merged_skills.append(sk)
        role_mapped = (
            "independent_reviewer"
            if collab.get("role") == "independent_review"
            else "co_researcher"
        )
        key = (collab.get("section_id"), collab.get("institute_group"), role_mapped)
        if key not in existing_assign_keys:
            assignments.append(
                {
                    "section_id": collab["section_id"],
                    "section_title": collab["section_title"],
                    "institute_group": collab.get("institute_group") or "",
                    "executor": collab.get("actual_executor")
                    or collab.get("executor")
                    or "external_harness",
                    "role": role_mapped,
                    "independent_review": collab.get("role") == "independent_review",
                    "notes": f"提炼自期次 {run_copy.get('period_label') or run_id}",
                }
            )
            existing_assign_keys.add(key)

    # Apply run-level elevated depths into saved section_depths
    section_depths = list(source_cfg.get("section_depths") or [])
    depth_by_sec = {s["section_id"]: s for s in section_depths}
    for sec_id, sec_depth in (source_orch.get("elevated_depths") or {}).items():
        if sec_id in depth_by_sec:
            depth_by_sec[sec_id]["depth"] = sec_depth
        else:
            title = next(
                (
                    c["section_title"]
                    for c in (source_orch.get("collaborations") or [])
                    if c.get("section_id") == sec_id
                ),
                sec_id,
            )
            section_depths.append(
                {
                    "section_id": sec_id,
                    "section_title": title,
                    "depth": sec_depth,
                    "gap_policy": None,
                    "object_overrides": [],
                }
            )

    delivery_formats = list(
        (source_brief.get("delivery_contract") or {}).get("formats") or ["docx"]
    )
    blocks = list(source_brief.get("blocks") or [])

    if body.mode == "create_workflow":
        created = manager.harness.quick_create_workflow(
            workflow_id=body.workflow_id,
            name=body.name,
            description=(
                body.description.strip()
                or f"提炼自 {source_brief.get('name', source_workflow_id)}（{run_copy.get('period_label') or run_id}）的生产流程"
            ),
            institute_group=str(source_brief.get("institute_group") or ""),
            skill_ids=merged_skills[:16],
            datahub_tools=merged_tools[:64],
            instructions=str(source_brief.get("instructions") or ""),
            blocks=blocks,
            steps=extracted_steps if body.include_steps else [],
            delivery_formats=delivery_formats,
            publish=body.publish,
            manager=manager,
        )
        target_workflow_id = body.workflow_id
    else:
        target_workflow_id = body.workflow_id.strip() or source_workflow_id
        _require_workflow_exists(manager, target_workflow_id)
        if body.include_steps and extracted_steps:
            manager.update_draft(target_workflow_id, workflow={"steps": extracted_steps})
        if body.publish:
            ver = manager.create_version(target_workflow_id)
            manager.publish(target_workflow_id, int(ver["version"]))
        created = manager.detail(target_workflow_id)

    if body.include_orchestration:
        orch_payload = {
            "workflow_id": target_workflow_id,
            "default_depth": source_cfg.get("default_depth", "L3"),
            "gap_policy": source_cfg.get("gap_policy", "fill_gaps_on_demand"),
            "section_depths": section_depths,
            "collaboration_mode": source_cfg.get("collaboration_mode", "lead_decides"),
            "lead_agent": {
                "name": (source_cfg.get("lead_agent") or {}).get("name", "external_harness"),
                "connection_id": (source_cfg.get("lead_agent") or {}).get("connection_id", ""),
                "institute_group": (source_cfg.get("lead_agent") or {}).get("institute_group", ""),
            },
            "section_assignments": [
                {
                    "section_id": a["section_id"],
                    "section_title": a["section_title"],
                    "institute_group": a.get("institute_group", ""),
                    "executor": a.get("executor", "external_harness"),
                    "role": a.get("role", "author"),
                    "independent_review": bool(a.get("independent_review", False)),
                    "notes": a.get("notes", ""),
                }
                for a in assignments
            ],
            "capability_constraints": list(source_cfg.get("capability_constraints") or []),
            "updated_at": time.time(),
            "extracted_from_run_id": run_id,
            "extracted_from_workflow_id": source_workflow_id,
        }
        with _LOCK:
            store = _load_store(data_dir)
            store.setdefault("workflows", {})[target_workflow_id] = orch_payload
            _save_store(data_dir, store)

    log.info(
        "report_run_saved_as_workflow",
        source_run_id=run_id,
        source_workflow_id=source_workflow_id,
        target_workflow_id=target_workflow_id,
        mode=body.mode,
        steps=len(extracted_steps),
    )
    return {
        "mode": body.mode,
        "source_run_id": run_id,
        "target_workflow_id": target_workflow_id,
        "extracted_steps": extracted_steps,
        "extracted_skills": merged_skills[:16],
        "extracted_tools": merged_tools[:64],
        "delivery_formats": delivery_formats,
        "workflow": created,
    }
