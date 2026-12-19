"""Phase 3B: Conditional trigger deduplication, auto-diagnosis recovery & budget ledger.

Implements items 19 (second half), 20, and 21 of the Reports Module design:
- Composable trigger conditions (manual/schedule/trading_calendar/data_ready/file_arrived/event/upstream)
  with idempotent signal deduplication on the same period run ("late workbook + duplicate ready signals -> update once").
- Auto-diagnosis, checkpoint resume, and fallback executor/model/tool switching that preserves completed
  steps, human editor revisions, evidence, and cumulative budget; escalates scope/required-tool changes to humans.
- Reusable model policy presets (quality_first / cost_first / speed_first / custom) and report/section
  cost & time budget ledgers distinguishing actual / estimated / unknown cost basis, pausing paid calls on breach.
"""

from __future__ import annotations

import copy
import json
import os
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

log = get_logger(__name__)

_LOCK = threading.RLock()

ConditionKind = Literal[
    "manual",
    "schedule",
    "trading_calendar",
    "data_ready",
    "file_arrived",
    "event_alert",
    "upstream_done",
]
RecoveryMode = Literal["pause_on_failure", "auto_retry", "auto_diagnose_switch"]
ModelPolicyPreset = Literal["quality_first", "cost_first", "speed_first", "custom"]
CostBasis = Literal["actual", "estimated", "unknown"]

CONDITION_KIND_LABELS: dict[str, str] = {
    "manual": "手动启动",
    "schedule": "定时触发",
    "trading_calendar": "按交易日历",
    "data_ready": "数据就绪",
    "file_arrived": "文件到达",
    "event_alert": "公告/指标事件",
    "upstream_done": "上游任务完成",
}

RECOVERY_MODE_LABELS: dict[str, str] = {
    "pause_on_failure": "失败后暂停等待人工",
    "auto_retry": "自动重试续做",
    "auto_diagnose_switch": "自动诊断并切换备选执行者/模型（默认）",
}

MODEL_POLICY_LABELS: dict[str, str] = {
    "quality_first": "质量优先",
    "cost_first": "成本优先",
    "speed_first": "速度优先",
    "custom": "自定义组合",
}

COST_BASIS_LABELS: dict[str, str] = {
    "actual": "实际回传",
    "estimated": "估算",
    "unknown": "未知",
}


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".pctrl-", suffix=".tmp", dir=str(path.parent))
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
    return data_dir / "report-production-control" / "policies.json"


def _load_store(data_dir: Path) -> dict[str, Any]:
    path = _store_path(data_dir)
    if not path.is_file():
        return {"schema_version": 1, "workflows": {}}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("workflows"), dict):
            return loaded
    except (OSError, ValueError, TypeError) as exc:
        log.warning("report_production_control_store_corrupt", error_type=type(exc).__name__)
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


class TriggerConditionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    kind: ConditionKind
    label: str = Field(min_length=1, max_length=160)
    required: bool = True
    target_ref: str = Field(default="", max_length=240)
    dedup_window_seconds: int = Field(default=1800, ge=10, le=86400)


class FallbackExecutorItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executor: str = Field(min_length=1, max_length=80)
    model: str = Field(default="", max_length=120)
    tools_override: list[str] = Field(default_factory=list, max_length=32)
    note: str = Field(default="", max_length=300)


class RecoveryPolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: RecoveryMode = "auto_diagnose_switch"
    max_retries: int = Field(default=2, ge=0, le=10)
    fallback_executors: list[FallbackExecutorItem] = Field(default_factory=list, max_length=10)
    require_human_on_scope_change: bool = True


class ModelPolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: ModelPolicyPreset = "quality_first"
    primary_model: str = Field(default="auto", min_length=1, max_length=120)
    fallback_models: list[str] = Field(default_factory=list, max_length=10)
    auto_route_by_complexity: bool = True


class SectionBudgetRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=1, max_length=80)
    section_title: str = Field(min_length=1, max_length=160)
    max_cost_usd: float | None = Field(default=None, gt=0, le=10000)
    max_duration_seconds: int | None = Field(default=None, ge=10, le=86400)


class BudgetPolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_cost_usd: float | None = Field(default=None, gt=0, le=10000)
    max_duration_seconds: int | None = Field(default=None, ge=10, le=86400)
    section_budgets: list[SectionBudgetRule] = Field(default_factory=list, max_length=64)
    protect_core_first: bool = True


class ProductionControlPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    combine_mode: Literal["all", "any"] = "all"
    trigger_conditions: list[TriggerConditionItem] = Field(default_factory=list, max_length=16)
    recovery_policy: RecoveryPolicyConfig = Field(default_factory=RecoveryPolicyConfig)
    model_policy: ModelPolicyConfig = Field(default_factory=ModelPolicyConfig)
    budget_policy: BudgetPolicyConfig = Field(default_factory=BudgetPolicyConfig)


class SignalEmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_label: str = Field(min_length=1, max_length=80)
    condition_kind: ConditionKind
    signal_key: str = Field(min_length=1, max_length=160)
    target_ref: str = Field(default="", max_length=240)
    source_note: str = Field(default="", max_length=600)
    is_correction: bool = False
    affected_targets: list[str] = Field(default_factory=list, max_length=32)


class RecoveryDiagnoseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=80)
    section_id: str = Field(default="", max_length=80)
    error_code: str = Field(min_length=1, max_length=120)
    error_message: str = Field(default="", max_length=1000)
    failed_executor: str = Field(min_length=1, max_length=80)
    requires_scope_change: bool = False
    replaces_required_tool: bool = False
    human_decision: Literal["approve_switch", "take_over", "pause"] | None = None
    human_note: str = Field(default="", max_length=600)


class UsageRecordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(default="", max_length=80)
    section_id: str = Field(default="", max_length=80)
    executor: str = Field(min_length=1, max_length=80)
    model: str = Field(default="unknown", max_length=120)
    tool: str = Field(default="", max_length=120)
    input_tokens: int = Field(default=0, ge=0, le=50_000_000)
    output_tokens: int = Field(default=0, ge=0, le=50_000_000)
    cost_usd: float | None = Field(default=None, ge=0, le=10000)
    cost_basis: CostBasis = "actual"
    duration_seconds: float = Field(default=0.0, ge=0, le=86400)
    is_retry: bool = False
    is_optional_research: bool = False
    paid_call: bool = True
    coverage_note: str = Field(default="", max_length=300)


def default_policy(workflow_id: str) -> dict[str, Any]:
    return {
        "workflow_id": workflow_id,
        "combine_mode": "all",
        "trigger_conditions": [
            {
                "id": "cond_schedule",
                "kind": "schedule",
                "label": "到达计划时间",
                "required": True,
                "target_ref": "",
                "dedup_window_seconds": 1800,
            },
            {
                "id": "cond_data",
                "kind": "data_ready",
                "label": "配套底稿数据就绪",
                "required": True,
                "target_ref": "",
                "dedup_window_seconds": 1800,
            },
        ],
        "recovery_policy": {
            "mode": "auto_diagnose_switch",
            "max_retries": 2,
            "fallback_executors": [],
            "require_human_on_scope_change": True,
        },
        "model_policy": {
            "preset": "quality_first",
            "primary_model": "auto",
            "fallback_models": [],
            "auto_route_by_complexity": True,
        },
        "budget_policy": {
            "max_cost_usd": None,
            "max_duration_seconds": None,
            "section_budgets": [],
            "protect_core_first": True,
        },
        "updated_at": None,
    }


def _policy_for(data_dir: Path, workflow_id: str) -> dict[str, Any]:
    with _LOCK:
        store = _load_store(data_dir)
        saved = store.get("workflows", {}).get(workflow_id)
        if isinstance(saved, dict):
            return copy.deepcopy(saved)
    return default_policy(workflow_id)


def get_workflow_production_control(workflow_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    _require_workflow(manager, workflow_id)
    policy = _policy_for(_data_dir(request), workflow_id)
    return {
        "workflow_id": workflow_id,
        "policy": policy,
        "condition_kinds": [{"id": k, "label": v} for k, v in CONDITION_KIND_LABELS.items()],
        "recovery_modes": [{"id": k, "label": v} for k, v in RECOVERY_MODE_LABELS.items()],
        "model_presets": [{"id": k, "label": v} for k, v in MODEL_POLICY_LABELS.items()],
        "cost_bases": [{"id": k, "label": v} for k, v in COST_BASIS_LABELS.items()],
    }


def save_workflow_production_control(
    workflow_id: str, body: ProductionControlPolicyUpdate, request: Request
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
        "report_production_control_saved",
        workflow_id=workflow_id,
        conditions=len(payload["trigger_conditions"]),
        recovery_mode=payload["recovery_policy"]["mode"],
        model_preset=payload["model_policy"]["preset"],
    )
    return get_workflow_production_control(workflow_id, request)


def _ensure_run_control(row: dict[str, Any]) -> dict[str, Any]:
    ctrl = row.get("production_control")
    if not isinstance(ctrl, dict):
        ctrl = {
            "signals": [],
            "satisfied_conditions": [],
            "deferred_steps": [],
            "update_count": 0,
            "dedup_count": 0,
            "correction_count": 0,
            "affected_recalc_targets": [],
            "recovery_events": [],
            "failed_executors": [],
            "retry_count": 0,
            "usage_entries": [],
            "paid_calls_paused": False,
            "budget_pause_reason": "",
        }
        row["production_control"] = ctrl
    ctrl.setdefault("signals", [])
    ctrl.setdefault("satisfied_conditions", [])
    ctrl.setdefault("deferred_steps", [])
    ctrl.setdefault("update_count", 0)
    ctrl.setdefault("dedup_count", 0)
    ctrl.setdefault("correction_count", 0)
    ctrl.setdefault("affected_recalc_targets", [])
    ctrl.setdefault("recovery_events", [])
    ctrl.setdefault("failed_executors", [])
    ctrl.setdefault("retry_count", 0)
    ctrl.setdefault("usage_entries", [])
    ctrl.setdefault("paid_calls_paused", False)
    ctrl.setdefault("budget_pause_reason", "")
    return ctrl


def _summarize_budget(policy: dict[str, Any], ctrl: dict[str, Any]) -> dict[str, Any]:
    entries = list(ctrl.get("usage_entries") or [])
    budget_cfg = policy.get("budget_policy") or {}
    actual_cost = 0.0
    estimated_cost = 0.0
    unknown_count = 0
    retry_cost = 0.0
    total_duration = 0.0
    total_in = 0
    total_out = 0
    section_totals: dict[str, dict[str, float]] = {}

    for item in entries:
        basis = item.get("cost_basis", "unknown")
        cost = float(item.get("cost_usd") or 0.0)
        dur = float(item.get("duration_seconds") or 0.0)
        total_duration += dur
        total_in += int(item.get("input_tokens") or 0)
        total_out += int(item.get("output_tokens") or 0)
        if basis == "actual":
            actual_cost += cost
        elif basis == "estimated":
            estimated_cost += cost
        else:
            unknown_count += 1
        if item.get("is_retry"):
            retry_cost += cost
        sec = (item.get("section_id") or "").strip()
        if sec:
            bucket = section_totals.setdefault(sec, {"cost_usd": 0.0, "duration_seconds": 0.0})
            bucket["cost_usd"] = round(bucket["cost_usd"] + cost, 6)
            bucket["duration_seconds"] = round(bucket["duration_seconds"] + dur, 3)

    total_cost = round(actual_cost + estimated_cost, 6)
    max_cost = budget_cfg.get("max_cost_usd")
    max_dur = budget_cfg.get("max_duration_seconds")
    cost_exceeded = max_cost is not None and total_cost >= float(max_cost)
    dur_exceeded = max_dur is not None and total_duration >= float(max_dur)

    exceeded_sections: list[str] = []
    for rule in budget_cfg.get("section_budgets") or []:
        sid = rule["section_id"]
        used = section_totals.get(sid, {"cost_usd": 0.0, "duration_seconds": 0.0})
        cost_hit = rule.get("max_cost_usd") is not None and used["cost_usd"] >= float(
            rule["max_cost_usd"]
        )
        dur_hit = rule.get("max_duration_seconds") is not None and used[
            "duration_seconds"
        ] >= float(rule["max_duration_seconds"])
        if cost_hit or dur_hit:
            exceeded_sections.append(sid)

    budget_exceeded = bool(cost_exceeded or dur_exceeded)
    remaining_cost = (
        round(max(0.0, float(max_cost) - total_cost), 6) if max_cost is not None else None
    )
    remaining_duration = (
        round(max(0.0, float(max_dur) - total_duration), 3) if max_dur is not None else None
    )

    return {
        "total_cost_usd": total_cost,
        "actual_cost_usd": round(actual_cost, 6),
        "estimated_cost_usd": round(estimated_cost, 6),
        "unknown_cost_entries": unknown_count,
        "retry_cost_usd": round(retry_cost, 6),
        "total_duration_seconds": round(total_duration, 3),
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "entry_count": len(entries),
        "max_cost_usd": max_cost,
        "max_duration_seconds": max_dur,
        "remaining_cost_usd": remaining_cost,
        "remaining_duration_seconds": remaining_duration,
        "cost_exceeded": cost_exceeded,
        "duration_exceeded": dur_exceeded,
        "budget_exceeded": budget_exceeded,
        "paid_calls_paused": bool(ctrl.get("paid_calls_paused") or budget_exceeded),
        "budget_pause_reason": ctrl.get("budget_pause_reason") or "",
        "protect_core_first": bool(budget_cfg.get("protect_core_first", True)),
        "section_totals": section_totals,
        "exceeded_sections": exceeded_sections,
    }


def _find_or_create_period_run(manager, workflow_id: str, period_label: str) -> tuple[str, bool]:
    """Reuse an open run for the same workflow+period instead of spawning duplicate periods."""
    clean_period = period_label.strip()
    with manager.catalog._exclusive():
        for rid, row in manager.catalog.data.get("runs", {}).items():
            if (
                row.get("workflow_id") == workflow_id
                and (row.get("period_label") or "").strip() == clean_period
                and row.get("finalization_status") != "finalized"
                and row.get("status") != "cancelled"
            ):
                return rid, False
    created = manager.harness.create_dispatched_run(
        workflow_id,
        trigger="conditional",
        period_label=clean_period,
        auto_claim=False,
    )
    return str((created.get("run") or created)["id"]), True


def emit_workflow_signal(
    workflow_id: str, body: SignalEmitRequest, request: Request
) -> dict[str, Any]:
    """Process a conditional trigger signal with strict same-period deduplication."""
    manager = _manager(request)
    _require_workflow(manager, workflow_id)
    policy = _policy_for(_data_dir(request), workflow_id)
    now = time.time()

    run_id, created_new = _find_or_create_period_run(manager, workflow_id, body.period_label)
    conditions = list(policy.get("trigger_conditions") or [])
    combine_mode = policy.get("combine_mode", "all")

    with manager.catalog._exclusive():
        row = manager.catalog.data["runs"][run_id]
        ctrl = _ensure_run_control(row)

        # Match policy condition
        matched_cond = next(
            (
                c
                for c in conditions
                if c.get("kind") == body.condition_kind
                and (not c.get("target_ref") or c.get("target_ref") == body.target_ref)
            ),
            None,
        )
        cond_id = matched_cond["id"] if matched_cond else f"adhoc_{body.condition_kind}"
        dedup_window = int(matched_cond.get("dedup_window_seconds", 1800)) if matched_cond else 1800

        # Check deduplication (same signal_key OR same non-correction condition already satisfied within window)
        is_duplicate = False
        if not body.is_correction:
            for prev in ctrl["signals"]:
                if prev.get("signal_key") == body.signal_key:
                    is_duplicate = True
                    break
                if (
                    prev.get("condition_id") == cond_id
                    and not prev.get("is_correction")
                    and (now - float(prev.get("received_at") or 0)) <= dedup_window
                    and ctrl["update_count"] >= 1
                ):
                    is_duplicate = True
                    break

        signal_entry = {
            "id": f"sig_{uuid.uuid4().hex[:10]}",
            "condition_id": cond_id,
            "condition_kind": body.condition_kind,
            "signal_key": body.signal_key.strip(),
            "target_ref": body.target_ref.strip(),
            "source_note": body.source_note.strip(),
            "is_correction": body.is_correction,
            "affected_targets": list(body.affected_targets),
            "deduplicated": is_duplicate,
            "received_at": now,
        }
        ctrl["signals"].append(signal_entry)

        if is_duplicate:
            ctrl["dedup_count"] = int(ctrl.get("dedup_count") or 0) + 1
            action = "deduplicated_noop"
        elif body.is_correction:
            ctrl["correction_count"] = int(ctrl.get("correction_count") or 0) + 1
            for t in body.affected_targets:
                if t and t not in ctrl["affected_recalc_targets"]:
                    ctrl["affected_recalc_targets"].append(t)
            action = "partial_recalc_queued"
        else:
            if cond_id not in ctrl["satisfied_conditions"]:
                ctrl["satisfied_conditions"].append(cond_id)
            req_ids = [c["id"] for c in conditions if c.get("required", True)]
            if not req_ids:
                all_ready = True
            elif combine_mode == "any":
                all_ready = any(cid in ctrl["satisfied_conditions"] for cid in req_ids)
            else:
                all_ready = all(cid in ctrl["satisfied_conditions"] for cid in req_ids)

            if all_ready:
                if int(ctrl.get("update_count") or 0) == 0:
                    ctrl["update_count"] = 1
                    ctrl["deferred_steps"] = []
                    if row.get("status") == "dispatched":
                        row["status"] = "running"
                    action = "triggered_update"
                else:
                    ctrl["dedup_count"] = int(ctrl.get("dedup_count") or 0) + 1
                    signal_entry["deduplicated"] = True
                    action = "deduplicated_noop"
            else:
                pending_conds = [
                    c["label"]
                    for c in conditions
                    if c.get("required", True) and c["id"] not in ctrl["satisfied_conditions"]
                ]
                ctrl["deferred_steps"] = [f"等待条件：{lbl}" for lbl in pending_conds]
                action = "prepared_waiting_data"

        row["updated_at"] = now
        manager.catalog._save()
        snapshot = copy.deepcopy(ctrl)

    log.info(
        "report_workflow_signal_processed",
        workflow_id=workflow_id,
        run_id=run_id,
        condition_kind=body.condition_kind,
        action=action,
        update_count=snapshot["update_count"],
        dedup_count=snapshot["dedup_count"],
    )
    return {
        "workflow_id": workflow_id,
        "run_id": run_id,
        "period_label": body.period_label.strip(),
        "created_new_run": created_new,
        "action": action,
        "deduplicated": bool(signal_entry["deduplicated"]),
        "update_count": snapshot["update_count"],
        "dedup_count": snapshot["dedup_count"],
        "correction_count": snapshot["correction_count"],
        "deferred_steps": snapshot["deferred_steps"],
        "affected_recalc_targets": snapshot["affected_recalc_targets"],
        "satisfied_conditions": snapshot["satisfied_conditions"],
        "signal": signal_entry,
    }


def diagnose_and_recover_run(
    run_id: str, body: RecoveryDiagnoseRequest, request: Request
) -> dict[str, Any]:
    """Diagnose an interrupted step, preserve human revisions & budget, switch fallback if allowed."""
    manager = _manager(request)
    data_dir = _data_dir(request)
    now = time.time()

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        if row.get("finalization_status") == "finalized":
            raise WorkflowError("已正式定稿的期次不能执行恢复", "run_already_finalized", 409)

        workflow_id = row["workflow_id"]
        policy = _policy_for(data_dir, workflow_id)
        rec_cfg = policy.get("recovery_policy") or {}
        ctrl = _ensure_run_control(row)
        budget_summary = _summarize_budget(policy, ctrl)

        human_versions = {
            fname: len(revs)
            for fname, revs in ((row.get("editor") or {}).get("versions") or {}).items()
        }
        completed_steps = [
            s.get("id")
            for s in (row.get("step_states") or [])
            if isinstance(s, dict) and s.get("status") == "completed"
        ]

        if body.failed_executor not in ctrl["failed_executors"]:
            ctrl["failed_executors"].append(body.failed_executor)

        mode = rec_cfg.get("mode", "auto_diagnose_switch")
        max_retries = int(rec_cfg.get("max_retries", 2))
        require_human = bool(rec_cfg.get("require_human_on_scope_change", True))

        next_executor = None
        next_model = None
        diagnosis = ""
        action = "paused_for_human"

        if body.human_decision == "take_over":
            action = "human_taken_over"
            diagnosis = "用户已接管当前中断步骤，保留已完成步骤、人工稿件与累计消耗。"
        elif body.human_decision == "pause":
            action = "paused_for_human"
            diagnosis = "按人工决定暂停该步骤，其他独立步骤可继续。"
        elif budget_summary["paid_calls_paused"]:
            action = "paused_budget_exceeded"
            diagnosis = "已触达预算上限，停止新增付费切换；保留已有草稿与已完成步骤。"
        elif (body.requires_scope_change or body.replaces_required_tool) and (
            require_human and body.human_decision != "approve_switch"
        ):
            action = "needs_human_decision"
            diagnosis = (
                "继续执行需变更数据口径或替换必用工具，已转交人工确认；其他独立步骤不受阻塞。"
            )
        elif mode == "pause_on_failure" and body.human_decision != "approve_switch":
            action = "paused_for_human"
            diagnosis = "当前策略为失败后暂停，等待人工确认后继续。"
        elif (
            int(ctrl.get("retry_count") or 0) >= max_retries
            and body.human_decision != "approve_switch"
        ):
            action = "paused_retry_exhausted"
            diagnosis = f"已达到最大自动重试次数（{max_retries} 次），暂停等待人工接管。"
        else:
            fallbacks = list(rec_cfg.get("fallback_executors") or [])
            candidate = next(
                (fb for fb in fallbacks if fb.get("executor") not in ctrl["failed_executors"]),
                None,
            )
            if mode == "auto_diagnose_switch" and candidate is not None:
                next_executor = candidate["executor"]
                next_model = candidate.get("model") or (policy.get("model_policy") or {}).get(
                    "primary_model", "auto"
                )
                ctrl["retry_count"] = int(ctrl.get("retry_count") or 0) + 1
                row["agent_name"] = next_executor
                row["status"] = "running"
                action = "switched_and_resumed"
                diagnosis = (
                    f"自动诊断 `{body.error_code}` 后，已从 `{body.failed_executor}` 切换至备选执行者 "
                    f"`{next_executor}`（模型 `{next_model}`）从断点续做，保留人工改稿与累计费用。"
                )
            elif mode in {"auto_retry", "auto_diagnose_switch"}:
                next_executor = body.failed_executor
                next_model = (policy.get("model_policy") or {}).get("primary_model", "auto")
                ctrl["retry_count"] = int(ctrl.get("retry_count") or 0) + 1
                row["status"] = "running"
                action = "retried_from_checkpoint"
                diagnosis = f"无更多未失败备选执行者，沿同一执行者 `{next_executor}` 从断点重试。"

        # Update step state if present
        for st in row.get("step_states") or []:
            if isinstance(st, dict) and st.get("id") == body.step_id:
                st["status"] = (
                    "running"
                    if action in {"switched_and_resumed", "retried_from_checkpoint"}
                    else "failed"
                )
                st["note"] = diagnosis[:600]
                st["updated_at"] = now

        event = {
            "id": f"rec_{uuid.uuid4().hex[:10]}",
            "at": now,
            "step_id": body.step_id,
            "section_id": body.section_id,
            "error_code": body.error_code,
            "error_message": body.error_message,
            "failed_executor": body.failed_executor,
            "action": action,
            "next_executor": next_executor,
            "next_model": next_model,
            "diagnosis": diagnosis,
            "human_decision": body.human_decision,
            "human_note": body.human_note,
            "preserved_human_versions": human_versions,
            "preserved_completed_steps": completed_steps,
            "cumulative_cost_usd": budget_summary["total_cost_usd"],
            "other_steps_unblocked": True,
        }
        ctrl["recovery_events"].append(event)
        row["updated_at"] = now
        manager.catalog._save()

    log.info(
        "report_run_recovery_diagnosed",
        run_id=run_id,
        step_id=body.step_id,
        action=action,
        next_executor=next_executor,
    )
    return {
        "run_id": run_id,
        "action": action,
        "event": event,
        "budget": budget_summary,
        "recovery_events": copy.deepcopy(ctrl["recovery_events"]),
    }


def get_run_budget_and_control(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    data_dir = _data_dir(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = row["workflow_id"]
        ctrl = copy.deepcopy(_ensure_run_control(row))
        human_versions = {
            fname: len(revs)
            for fname, revs in ((row.get("editor") or {}).get("versions") or {}).items()
        }
    policy = _policy_for(data_dir, workflow_id)
    summary = _summarize_budget(policy, ctrl)
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "policy": policy,
        "budget": summary,
        "usage_entries": list(ctrl.get("usage_entries") or []),
        "signals": list(ctrl.get("signals") or []),
        "update_count": int(ctrl.get("update_count") or 0),
        "dedup_count": int(ctrl.get("dedup_count") or 0),
        "correction_count": int(ctrl.get("correction_count") or 0),
        "deferred_steps": list(ctrl.get("deferred_steps") or []),
        "affected_recalc_targets": list(ctrl.get("affected_recalc_targets") or []),
        "recovery_events": list(ctrl.get("recovery_events") or []),
        "preserved_human_versions": human_versions,
    }


def record_run_usage(run_id: str, body: UsageRecordRequest, request: Request) -> dict[str, Any]:
    """Append a step/retry usage item and enforce report & section cost/time budget caps."""
    manager = _manager(request)
    data_dir = _data_dir(request)
    now = time.time()

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = row["workflow_id"]
        policy = _policy_for(data_dir, workflow_id)
        ctrl = _ensure_run_control(row)
        before = _summarize_budget(policy, ctrl)

        # Enforce hard pause on new paid calls once budget is already breached
        if body.paid_call and before["paid_calls_paused"]:
            return {
                "accepted": False,
                "status": "paused_budget_exceeded",
                "reason": before["budget_pause_reason"]
                or "本期已达到费用或时间预算上限，已暂停新增付费调用并保留当前草稿。",
                "existing_draft_preserved": True,
                "remaining_gaps": list(row.get("missing") or []),
                "resume_estimate_usd": round(float(body.cost_usd or 0.5), 4),
                "budget": before,
            }

        # Protect core first: if budget is >85% consumed and this is optional research, pause it
        budget_cfg = policy.get("budget_policy") or {}
        if (
            body.paid_call
            and body.is_optional_research
            and budget_cfg.get("protect_core_first", True)
            and before["max_cost_usd"] is not None
            and before["total_cost_usd"] >= float(before["max_cost_usd"]) * 0.85
        ):
            return {
                "accepted": False,
                "status": "deferred_optional_research",
                "reason": "预算余量低于 15%，按核心优先策略先暂停可选研究，保留核心判断与数据核对额度。",
                "existing_draft_preserved": True,
                "remaining_gaps": list(row.get("missing") or []),
                "resume_estimate_usd": round(float(body.cost_usd or 0.25), 4),
                "budget": before,
            }

        entry = {
            "id": f"use_{uuid.uuid4().hex[:10]}",
            "at": now,
            **body.model_dump(mode="json"),
        }
        ctrl["usage_entries"].append(entry)
        after = _summarize_budget(policy, ctrl)
        if after["budget_exceeded"]:
            ctrl["paid_calls_paused"] = True
            ctrl["budget_pause_reason"] = (
                "已达到报告总费用上限" if after["cost_exceeded"] else "已达到报告总耗时上限"
            )
            after["paid_calls_paused"] = True
            after["budget_pause_reason"] = ctrl["budget_pause_reason"]

        row["updated_at"] = now
        manager.catalog._save()

    log.info(
        "report_run_usage_recorded",
        run_id=run_id,
        executor=body.executor,
        cost_basis=body.cost_basis,
        total_cost_usd=after["total_cost_usd"],
        paused=after["paid_calls_paused"],
    )
    return {
        "accepted": True,
        "status": "paused_budget_exceeded" if after["paid_calls_paused"] else "recorded",
        "entry": entry,
        "budget": after,
    }


def control_summary_for_brief(
    data_dir: Path,
    workflow_id: str,
    run_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    policy = _policy_for(data_dir, workflow_id)
    ctrl = copy.deepcopy((run_row or {}).get("production_control") or {})
    budget = _summarize_budget(policy, ctrl) if ctrl else _summarize_budget(policy, {})
    return {
        "policy": policy,
        "budget": budget,
        "update_count": int(ctrl.get("update_count") or 0),
        "dedup_count": int(ctrl.get("dedup_count") or 0),
        "deferred_steps": list(ctrl.get("deferred_steps") or []),
        "recovery_events": list(ctrl.get("recovery_events") or []),
    }


def render_control_brief_lines(summary: dict[str, Any]) -> list[str]:
    policy = summary.get("policy") or {}
    budget = summary.get("budget") or {}
    rec_events = summary.get("recovery_events") or []
    has_custom = bool(
        policy.get("updated_at")
        or rec_events
        or budget.get("entry_count")
        or summary.get("deferred_steps")
    )
    if not has_custom:
        return []
    lines: list[str] = ["", "## 生产调度、恢复策略与预算约束"]
    rec = policy.get("recovery_policy") or {}
    mp = policy.get("model_policy") or {}
    lines.append(
        f"- 恢复策略：`{RECOVERY_MODE_LABELS.get(rec.get('mode', ''), rec.get('mode', ''))}`"
        f"（最大自动重试 {rec.get('max_retries', 2)} 次）；模型策略：`{MODEL_POLICY_LABELS.get(mp.get('preset', ''), mp.get('preset', ''))}`"
    )
    if budget.get("max_cost_usd") is not None or budget.get("max_duration_seconds") is not None:
        cost_cap = (
            f"${budget['max_cost_usd']}" if budget.get("max_cost_usd") is not None else "不限"
        )
        dur_cap = (
            f"{budget['max_duration_seconds']}s"
            if budget.get("max_duration_seconds") is not None
            else "不限"
        )
        lines.append(
            f"- 预算进度：累计 `${budget['total_cost_usd']:.4f}` / 上限 `{cost_cap}`，"
            f"耗时 `{budget['total_duration_seconds']:.1f}s` / 上限 `{dur_cap}`"
        )
    if rec_events:
        last = rec_events[-1]
        lines.append(
            f"- 最近接力交接：`{last['step_id']}`（{last['action']}）— {last['diagnosis']}"
        )
    return lines
