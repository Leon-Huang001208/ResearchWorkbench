"""Schedule due evaluation, workflow listing, and dispatch brief assembly for external report harness."""

from __future__ import annotations

import copy
import json
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..models import WorkflowError
from .constants import (
    MAX_TEXT_TEMPLATE_EXCERPT,
    MAX_TOTAL_TEMPLATE_EXCERPT,
    _BlockPayload,
    default_period_label,
)


def schedule_due_info_impl(
    coordinator,
    workflow_id: str,
    row: dict[str, Any],
    now: datetime,
    *,
    workflow_runs: list[dict[str, Any]] | None = None,
) -> tuple[bool, str | None, list[dict[str, Any]]]:
    runs = (
        workflow_runs
        if workflow_runs is not None
        else [
            item
            for item in coordinator.catalog.data.get("runs", {}).values()
            if item.get("workflow_id") == workflow_id
        ]
    )
    pending = [
        copy.deepcopy(item)
        for item in sorted(runs, key=lambda r: r.get("created_at", 0), reverse=True)
        if item.get("execution_mode") == "external_harness"
        and not item.get("editor")
        and item.get("status") in {"dispatched", "revision_requested"}
    ]
    if pending:
        top = pending[0]
        reason = (
            "revision_requested"
            if top.get("status") == "revision_requested"
            else "dispatched_run_pending"
        )
        return True, reason, pending

    schedule = row.get("schedule") or {}
    if not schedule.get("enabled") or row.get("status") != "enabled":
        return False, None, []
    due_str = schedule.get("next_run_at")
    if not isinstance(due_str, str):
        return False, None, []
    try:
        due_dt = datetime.fromisoformat(due_str)
        if due_dt.tzinfo is None:
            due_dt = due_dt.replace(tzinfo=UTC)
    except ValueError:
        return False, None, []
    if due_dt <= now:
        active_running = any(
            item.get("status") == "running" and item.get("execution_mode") == "external_harness"
            for item in runs
        )
        if not active_running:
            return True, "schedule_due", []
    return False, None, []


def list_workflows_impl(
    coordinator,
    *,
    due_only: bool = False,
    include_drafts: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = now or datetime.now(UTC)
    items: list[dict[str, Any]] = []
    with coordinator.catalog._exclusive():
        runs_by_workflow: dict[str, list[dict[str, Any]]] = {}
        for run_item in coordinator.catalog.data.get("runs", {}).values():
            wf_key = run_item.get("workflow_id")
            if wf_key:
                runs_by_workflow.setdefault(str(wf_key), []).append(run_item)
        for workflow_id, row in sorted(coordinator.catalog.data.get("workflows", {}).items()):
            status = row.get("status", "draft")
            if not include_drafts and status != "enabled":
                continue
            is_due, due_reason, pending_runs = schedule_due_info_impl(
                coordinator,
                workflow_id,
                row,
                current,
                workflow_runs=runs_by_workflow.get(workflow_id, []),
            )
            if due_only and not is_due:
                continue
            version_num = row.get("current_version")
            manifest_dict = (
                json.loads(
                    coordinator.catalog.manifest(workflow_id, int(version_num)).model_dump_json()
                )
                if version_num is not None
                else row.get("draft_manifest", {})
            )
            schedule = copy.deepcopy(row.get("schedule") or {"kind": "manual", "enabled": False})
            latest_run = None
            latest_id = row.get("latest_run")
            if latest_id and latest_id in coordinator.catalog.data.get("runs", {}):
                latest_raw = coordinator.catalog.data["runs"][latest_id]
                latest_run = {
                    "id": latest_raw.get("id"),
                    "status": latest_raw.get("status"),
                    "period_label": latest_raw.get("period_label") or "",
                    "finalization_status": latest_raw.get("finalization_status"),
                    "delivery_status": latest_raw.get("delivery_status"),
                    "agent_name": latest_raw.get("agent_name") or "",
                    "updated_at": latest_raw.get("updated_at"),
                }
            items.append(
                {
                    "workflow_id": workflow_id,
                    "name": str(
                        row.get("display_name") or manifest_dict.get("name", workflow_id)
                    ).strip(),
                    "description": manifest_dict.get("description", ""),
                    "status": status,
                    "current_version": version_num,
                    "execution_mode": manifest_dict.get("execution_mode", "external_harness"),
                    "institute_group": manifest_dict.get("institute_group", ""),
                    "skill_ids": list(manifest_dict.get("skill_ids") or []),
                    "datahub_tools": list(manifest_dict.get("datahub_tools") or []),
                    "delivery_formats": list(
                        manifest_dict.get("delivery", {}).get("formats") or []
                    ),
                    "block_count": len(manifest_dict.get("blocks") or []),
                    "schedule": {
                        **schedule,
                        "is_due": is_due,
                        "due_reason": due_reason,
                    },
                    "is_due": is_due,
                    "due_reason": due_reason,
                    "pending_runs": [
                        {
                            "run_id": r["id"],
                            "status": r.get("status"),
                            "period_label": r.get("period_label") or "",
                            "revision_notes": r.get("revision_notes") or "",
                            "created_at": r.get("created_at"),
                        }
                        for r in pending_runs[:5]
                    ],
                    "latest_run": latest_run,
                }
            )
    items.sort(key=lambda x: (not x["is_due"], x["name"], x["workflow_id"]))
    return {
        "checked_at": current.isoformat(),
        "due_only": due_only,
        "total": len(items),
        "due_count": sum(1 for x in items if x["is_due"]),
        "items": items,
    }


def build_brief_impl(
    coordinator,
    workflow_id: str,
    *,
    version: int | None = None,
    run_id: str | None = None,
    period_label: str | None = None,
    revision_notes: str | None = None,
    include_templates: bool = True,
) -> dict[str, Any]:
    with coordinator.catalog._exclusive():
        row = coordinator.catalog._row(workflow_id)
        run_row = coordinator.catalog.data.get("runs", {}).get(run_id) if run_id else None
        if run_id and (run_row is None or run_row.get("workflow_id") != workflow_id):
            raise WorkflowError("报告运行不存在或归属不匹配", "run_not_found", 404)
        target_version = version or (run_row.get("version") if run_row else None)
        ver_num, manifest = coordinator._effective_manifest(workflow_id, target_version)
        schedule = copy.deepcopy(row.get("schedule") or {"kind": "manual", "enabled": False})

    resolved_period = (
        (period_label or "").strip()
        or (run_row.get("period_label") if run_row else "")
        or default_period_label(schedule)
    )
    resolved_revision = (
        (
            revision_notes
            if revision_notes is not None
            else (run_row.get("revision_notes") if run_row else "")
        )
        or ""
    ).strip()

    resources_meta: list[dict[str, Any]] = []
    template_excerpts: dict[str, str] = {}
    budget = MAX_TOTAL_TEMPLATE_EXCERPT
    if ver_num > 0:
        for res in manifest.resources:
            entry: dict[str, Any] = {
                "path": res.path,
                "role": res.role.value,
                "size": res.size,
                "sha256": res.sha256,
                "download_url": f"/api/research/report-workflows/{quote(workflow_id, safe='')}/versions/{ver_num}/resources/{quote(res.path, safe='/')}",
            }
            resources_meta.append(entry)
            if (
                include_templates
                and budget > 0
                and res.path.lower().endswith((".md", ".txt", ".yaml", ".yml", ".json", ".html"))
            ):
                with suppress(Exception):
                    fpath = coordinator.catalog.resource_path(workflow_id, ver_num, res.path)
                    if fpath.is_file() and fpath.stat().st_size <= 256 * 1024:
                        text = fpath.read_text(encoding="utf-8", errors="replace")
                        excerpt = text[: min(MAX_TEXT_TEMPLATE_EXCERPT, budget)]
                        template_excerpts[res.path] = excerpt
                        budget -= len(excerpt)

    blocks_payload: list[_BlockPayload] = [
        {
            "id": blk.id,
            "title": blk.title,
            "kind": blk.kind.value,
            "required": blk.required,
            "source_refs": list(blk.source_refs),
        }
        for blk in manifest.blocks
    ]
    blueprint = coordinator.extract_blueprint(workflow_id, version=ver_num, manifest=manifest)
    workflow_steps = blueprint["workflow_steps"]
    workbook_policies_detail = blueprint["workbook_policies_detail"]
    content_blueprint = blueprint["content_blueprint"]
    delivery_formats = [fmt.value for fmt in manifest.delivery.formats]

    lines = [
        f"# 固定报告生产任务单：{manifest.name}",
        f"- 报告项目 ID：`{workflow_id}`（版本：`v{ver_num or 'draft'}`）",
        f"- 本期报告期：`{resolved_period}`",
    ]
    if run_id:
        lines.append(f"- 生产单 Run ID：`{run_id}`")
    if manifest.institute_group:
        lines.append(f"- 归属研究组：`{manifest.institute_group}`")
    if manifest.description:
        lines.append(f"- 报告定位：{manifest.description}")
    if resolved_revision:
        lines.extend(["", "## 本轮修订批注（务必优先修复）", resolved_revision])
    if manifest.instructions:
        lines.extend(["", "## 固定口径与写作规范", manifest.instructions])
    if workflow_steps:
        lines.extend(["", "## 标准执行步骤（Workflow Steps）"])
        for step in workflow_steps:
            ch_str = f" [{' · '.join(step['channels'])}]" if step.get("channels") else ""
            lines.append(f"{step['order']}. **{step['title']}** (`{step['id']}`){ch_str}")
            if step.get("instruction"):
                lines.append(f"   - {step['instruction']}")
            if step.get("targets"):
                lines.append(f"   - 涉及对象：{', '.join(step['targets'][:8])}")
    if workbook_policies_detail:
        lines.extend(["", "## Excel 底稿刷新与校验策略"])
        for pol in workbook_policies_detail:
            parts = [f"数据源：{' + '.join(pol['provider_labels'])}"]
            if pol["required_cell_count"]:
                parts.append(
                    f"必检单元格 {pol['required_cell_count']} 格（{'、'.join(pol['sheet_groups'][:4])}）"
                )
            if pol.get("required_date_cell"):
                age = f"（≤{pol['max_age_days']}天）" if pol.get("max_age_days") else ""
                parts.append(f"日期核验 `{pol['required_date_cell']}`{age}")
            lines.append(f"- `{pol['workbook']}`：{'；'.join(parts)}")
    if content_blueprint.get("charts") or content_blueprint.get("tables"):
        lines.extend(["", "## 图表与动态表格更新"])
        for ch_item in content_blueprint.get("charts", []):
            meta = [ch_item["chart_type"], ch_item["workbook"], ch_item["sheet"]]
            lines.append(f"- [图表] {ch_item['title']}（{' · '.join(m for m in meta if m)}）")
        for tb_item in content_blueprint.get("tables", []):
            meta = [tb_item["workbook"], tb_item["sheet"], tb_item["filter_summary"]]
            lines.append(f"- [表格] {tb_item['title']}（{' · '.join(m for m in meta if m)}）")
    if blocks_payload:
        lines.extend(["", "## 报告章节结构（Blocks）"])
        for idx, blk in enumerate(blocks_payload, 1):
            req = "必需" if blk["required"] else "可选"
            refs = f"（数据参考：{', '.join(blk['source_refs'])}）" if blk["source_refs"] else ""
            lines.append(f"{idx}. [{blk['kind']} / {req}] {blk['title']}{refs}")
    if manifest.skill_ids:
        lines.extend(
            [
                "",
                "## 推荐调用的 RWB Skill",
                f"先通过 RWB MCP 调用 `get_skill_guide` 读取以下技能规范：{', '.join(f'`{s}`' for s in manifest.skill_ids)}",
            ]
        )
    if manifest.datahub_tools:
        lines.extend(
            [
                "",
                "## 推荐取数的 RWB DataHub 工具",
                f"通过 RWB MCP 调用以下现役工具获取真实数据并保留口径与时间戳：{', '.join(f'`{t}`' for t in manifest.datahub_tools)}",
            ]
        )
    from .. import orchestration as _orchestration
    from .. import production_control as _production_control

    orch_summary = _orchestration.orchestration_summary_for_brief(
        Path(coordinator.catalog.root).parent,
        workflow_id,
        run_row=run_row,
    )
    lines.extend(_orchestration.render_orchestration_brief_lines(orch_summary))
    ctrl_summary = _production_control.control_summary_for_brief(
        Path(coordinator.catalog.root).parent,
        workflow_id,
        run_row=run_row,
    )
    lines.extend(_production_control.render_control_brief_lines(ctrl_summary))
    lines.extend(
        [
            "",
            "## 交付契约与回传步骤（通过 RWB MCP）",
            f"- 必需交付格式：{', '.join(fmt.upper() for fmt in delivery_formats)}",
            "- 事实约束：所有数字、日期、口径必须来自真实工具调用或上传底稿，缺失处如实标注，严禁编造。",
        ]
    )
    if run_id:
        lines.extend(
            [
                f'1. 已锁定生产单 `run_id="{run_id}"`（如尚未认领可调 `claim_report_run(workflow_id="{workflow_id}", run_id="{run_id}")`）。',
                f'2. 每完成关键步骤可调用 `update_report_run_status(run_id="{run_id}", status="running", step_updates=[{{"step_id": "...", "status": "completed", "note": "..."}}])` 实时同步步骤进度。',
                f'3. 生成文件后调用 `submit_report_run_artifact(run_id="{run_id}", filename=..., content=..., encoding="utf-8"|"base64", mark_ready_for_review=true)` 回传每个交付文件（请用领取任务的同一连接，大文件用 `append=true` 分片，每块分配唯一 `submission_id`，重试沿用原标识）。',
                f'4. 全部完成后调用 `update_report_run_status(run_id="{run_id}", status="awaiting_review", summary="...", data_status="passed", quality_status="passed")` 提交人工审阅定稿。',
            ]
        )
    else:
        lines.extend(
            [
                f'1. 调用 `claim_report_run(workflow_id="{workflow_id}", period_label="{resolved_period}")` 认领并创建本期生产单 `run_id`。',
                "2. 按上述标准执行步骤依次完成底稿刷新、数据取证、检索撰写与模板组装，并可通过 `update_report_run_status(..., step_updates=[...])` 上报各步进度。",
                '3. 调用 `submit_report_run_artifact` 回传所有必需格式文件，最后调用 `update_report_run_status(..., status="awaiting_review")` 提交 RWB 审阅定稿。',
            ]
        )

    codex_cron_prompt = (
        "调用 RWB MCP 的 `list_report_workflows(due_only=true)` 检查当前到期或待处理的固定报告。"
        "若 `due_count == 0` 直接汇报“当前无到期固定报告”并结束；"
        "否则对每条到期报告依次执行：`claim_report_run` 认领任务并读取 brief -> "
        "按 `workflow_steps` 依次执行底稿刷新/取数/检索撰写/模板组装，并用 `update_report_run_status(..., step_updates=[...])` 上报步骤进度 -> "
        "调用 `submit_report_run_artifact` 回传全部必需格式文件 -> "
        '调用 `update_report_run_status(status="awaiting_review")` 提交审阅，并总结本期核心结论与数据缺口。'
    )

    return {
        "schema_version": "rwb-report-dispatch-v1",
        "workflow_id": workflow_id,
        "name": str(row.get("display_name") or manifest.name).strip(),
        "description": manifest.description,
        "version": ver_num,
        "run_id": run_id,
        "period_label": resolved_period,
        "execution_mode": manifest.execution_mode,
        "institute_group": manifest.institute_group,
        "instructions": manifest.instructions,
        "workflow_steps": workflow_steps,
        "workbook_policies": workbook_policies_detail,
        "content_blueprint": content_blueprint,
        "blocks": blocks_payload,
        "delivery_contract": {
            "formats": delivery_formats,
            "required_artifacts": list(manifest.delivery.required_artifacts),
            "block_on_data_failure": manifest.delivery.block_on_data_failure,
        },
        "recommended_skills": list(manifest.skill_ids),
        "recommended_datahub_tools": list(manifest.datahub_tools),
        "orchestration": orch_summary,
        "production_control": ctrl_summary,
        "resources": resources_meta,
        "template_excerpts": template_excerpts,
        "revision_notes": resolved_revision,
        "schedule": schedule,
        "callback_contract": {
            "mcp_tools": [
                "list_report_workflows",
                "get_report_workflow_brief",
                "claim_report_run",
                "submit_report_run_artifact",
                "update_report_run_status",
                "list_report_runs",
            ],
            "http_artifact_upload": (
                f"/api/research/report-runs/{quote(run_id, safe='')}/artifacts"
                if run_id and not (run_row and run_row.get("claim_grant"))
                else None
            ),
            "http_status_update": (
                f"/api/research/report-runs/{quote(run_id, safe='')}/status"
                if run_id and not (run_row and run_row.get("claim_grant"))
                else None
            ),
        },
        "clipboard_prompt": "\n".join(lines),
        "codex_cron_prompt": codex_cron_prompt,
    }
