"""Workflow blueprint, workbook refresh policy, and content specification extraction."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..models import ReportWorkflowManifest
from .constants import (
    _CHART_TYPE_LABELS,
    _PROVIDER_CHANNEL_LABELS,
    _config_dict,
    _normalize_step_channels,
    _summarize_cell_groups,
)


def extract_blueprint_impl(
    coordinator,
    workflow_id: str,
    *,
    version: int | None = None,
    manifest: ReportWorkflowManifest | None = None,
) -> dict[str, Any]:
    """Extract concrete execution steps, workbook refresh policies, and content update items."""
    if manifest is None:
        ver_num, manifest = coordinator._effective_manifest(workflow_id, version)
    else:
        ver_num = int(version or 0)
    package_dir = coordinator._package_dir(workflow_id, ver_num)

    workflow_doc = coordinator._read_yaml_safe(package_dir / "workflow.yaml") if package_dir else {}
    report_cfg: dict[str, Any] = {}
    if package_dir:
        for candidate in (
            package_dir / "assets" / "config" / "report_config.yaml",
            package_dir / "assets" / "report_config.yaml",
        ):
            loaded = coordinator._read_yaml_safe(candidate)
            if loaded:
                report_cfg = loaded
                break

    policy_map: dict[str, dict[str, Any]] = {}
    workbook_policies_detail: list[dict[str, Any]] = []
    for policy in manifest.workbook_policies:
        providers = [p.provider.value for p in policy.providers]
        provider_labels = [_PROVIDER_CHANNEL_LABELS.get(p, p) for p in providers] or ["无需插件"]
        req_cells = list(policy.required_cells or [])
        entry = {
            "workbook": policy.workbook,
            "name": Path(policy.workbook).name,
            "providers": providers,
            "provider_labels": provider_labels,
            "required_cell_count": len(req_cells),
            "sheet_groups": _summarize_cell_groups(req_cells),
            "required_date_cell": policy.required_date_cell,
            "max_age_days": policy.max_age_days,
            "stability_checks": policy.stability_checks,
            "timeout_seconds": policy.timeout_seconds,
        }
        policy_map[policy.workbook] = entry
        workbook_policies_detail.append(entry)

    # Parse report_config.yaml rich charts / tables / placeholders / constraints
    charts_list: list[dict[str, Any]] = []
    raw_charts = _config_dict(report_cfg.get("charts"))
    for cid, cfg in raw_charts.items():
        if not isinstance(cfg, dict) or cfg.get("enabled") is False:
            continue
        src_data = _config_dict(cfg.get("source_data"))
        series_names = [
            str(s.get("name") or s.get("column") or "").strip()
            for s in (src_data.get("series") or [])
            if isinstance(s, dict) and str(s.get("name") or s.get("column") or "").strip()
        ]
        ctype = str(cfg.get("type") or "")
        charts_list.append(
            {
                "id": str(cid),
                "title": str(cfg.get("title") or cid),
                "workbook": str(cfg.get("workbook") or ""),
                "sheet": str(src_data.get("sheet") or ""),
                "chart_type": _CHART_TYPE_LABELS.get(ctype, ctype or "图表"),
                "native_part": str(cfg.get("native_chart_part") or cfg.get("source_chart") or ""),
                "series": series_names,
            }
        )
    if not charts_list:
        for blk in manifest.blocks:
            if blk.kind.value == "chart":
                charts_list.append(
                    {
                        "id": blk.id,
                        "title": blk.title,
                        "workbook": "",
                        "sheet": "",
                        "chart_type": "图表",
                        "native_part": "",
                        "series": [],
                    }
                )

    tables_list: list[dict[str, Any]] = []
    raw_tables = _config_dict(report_cfg.get("tables"))
    for tid, cfg in raw_tables.items():
        if not isinstance(cfg, dict) or cfg.get("enabled") is False:
            continue
        filt = _config_dict(cfg.get("filter"))
        filter_summary = (
            f"{filt.get('column')} = {filt.get('equals')}"
            if filt.get("column") and filt.get("equals") is not None
            else ""
        )
        tables_list.append(
            {
                "id": str(tid),
                "title": str(cfg.get("title") or tid),
                "workbook": str(cfg.get("workbook") or ""),
                "sheet": str(cfg.get("sheet") or ""),
                "columns": [str(c) for c in (cfg.get("columns") or []) if str(c).strip()],
                "filter_summary": filter_summary,
            }
        )
    if not tables_list:
        for blk in manifest.blocks:
            if blk.kind.value == "table":
                tables_list.append(
                    {
                        "id": blk.id,
                        "title": blk.title,
                        "workbook": "",
                        "sheet": "",
                        "columns": [],
                        "filter_summary": "",
                    }
                )

    raw_placeholders = _config_dict(report_cfg.get("placeholders"))
    narratives_list: list[dict[str, Any]] = []
    fields_list: list[dict[str, Any]] = []
    for blk in manifest.blocks:
        if blk.kind.value in {"chart", "table"}:
            continue
        ph = _config_dict(raw_placeholders.get(blk.title))
        ph_type = str(ph.get("type") or "")
        if ph_type == "field" or blk.kind.value == "workbook":
            src = _config_dict(ph.get("source"))
            fields_list.append(
                {
                    "id": blk.id,
                    "title": blk.title,
                    "source_kind": str(src.get("kind") or "workbook"),
                }
            )
            continue
        mode = str(ph.get("mode") or "")
        mode_label = (
            "Excel 底稿 + 检索写作"
            if mode == "data_template_plus_evidence_ai"
            else ("证据检索写作" if mode == "evidence_ai" else "章节撰写")
        )
        retr = _config_dict(ph.get("retrieval"))
        keywords = [str(k) for k in (retr.get("keywords") or []) if str(k).strip()][:8]
        ds = _config_dict(ph.get("data_source"))
        narratives_list.append(
            {
                "id": blk.id,
                "title": blk.title,
                "mode": mode_label,
                "target_words": ph.get("target_words"),
                "max_words": ph.get("max_words"),
                "min_news_count": ph.get("min_news_count"),
                "keywords": keywords,
                "workbook": str(ds.get("workbook") or ""),
                "source_refs": list(blk.source_refs),
            }
        )

    defaults_cfg = _config_dict(report_cfg.get("defaults"))
    retr_cfg = _config_dict(defaults_cfg.get("retrieval"))
    rerank_cfg = _config_dict(defaults_cfg.get("rerank"))
    validators_cfg = _config_dict(defaults_cfg.get("validators"))
    constraints = [
        str(item).strip()
        for item in (defaults_cfg.get("generation_constraints") or [])
        if str(item).strip()
    ][:12]
    forbidden_terms = [
        str(item).strip()
        for item in (validators_cfg.get("forbidden_terms") or [])
        if str(item).strip()
    ][:16]
    has_kb_retrieval = bool(retr_cfg or rerank_cfg.get("enabled"))
    retrieval_summary = (
        {
            "mode": str(retr_cfg.get("mode") or "hybrid"),
            "top_k": retr_cfg.get("top_k"),
            "rerank_enabled": bool(rerank_cfg.get("enabled")),
            "rerank_provider": str(rerank_cfg.get("provider") or ""),
        }
        if has_kb_retrieval
        else None
    )

    # Build rich ordered execution steps from workflow.yaml (or synthesize defaults)
    steps_config = workflow_doc.get("steps")
    raw_steps = steps_config if isinstance(steps_config, list) else []
    formats_upper = [fmt.value.upper() for fmt in manifest.delivery.formats]
    template_assets = [
        res.path
        for res in manifest.resources
        if res.role.value == "template" and ".before_" not in res.path
    ]
    workflow_steps: list[dict[str, Any]] = []

    for idx, raw in enumerate(raw_steps, 1):
        if not isinstance(raw, dict):
            continue
        step_id = str(raw.get("id") or f"step_{idx:02d}").strip()
        step_type = str(raw.get("type") or raw.get("stage") or "custom").strip()
        explicit_title = str(raw.get("title") or "").strip()
        explicit_instruction = str(raw.get("instruction") or "").strip()
        explicit_channels = _normalize_step_channels(raw.get("channels"))
        explicit_targets = [str(t).strip() for t in (raw.get("targets") or []) if str(t).strip()]

        if explicit_title:
            workflow_steps.append(
                {
                    "id": step_id,
                    "order": idx,
                    "title": explicit_title,
                    "stage": step_type,
                    "channels": explicit_channels or ["Harness Agent"],
                    "tool": str(raw.get("tool") or ""),
                    "workbook": str(raw.get("workbook") or ""),
                    "instruction": explicit_instruction,
                    "targets": explicit_targets,
                }
            )
            continue

        # Enrich legacy migrated workflow.yaml step definitions with real metadata
        if step_type == "workbook_refresh":
            wb_path = str(raw.get("workbook") or "")
            wb_name = Path(wb_path).name if wb_path else "Excel 底稿"
            pol = policy_map.get(wb_path, {})
            ch = list(pol.get("provider_labels") or ["Excel 底稿"])
            details: list[str] = [f"打开并刷新 {wb_name} 中的外部公式数据"]
            if pol.get("required_cell_count"):
                details.append(
                    f"核验 {pol['required_cell_count']} 个必检单元格（{'、'.join(pol.get('sheet_groups', [])[:4])}）非空"
                )
            if pol.get("required_date_cell"):
                age = f"、最大滞后 {pol['max_age_days']} 天" if pol.get("max_age_days") else ""
                details.append(f"校验日期单元格 {pol['required_date_cell']}{age}")
            if pol.get("stability_checks"):
                details.append(f"连续稳定校验 {pol['stability_checks']} 次")
            matched_charts = [
                c["title"] for c in charts_list if c["workbook"] and c["workbook"] == wb_name
            ]
            targets = [wb_path] if wb_path else []
            targets.extend(matched_charts)
            if pol.get("required_date_cell"):
                targets.append(f"日期核验：{pol['required_date_cell']}")
            workflow_steps.append(
                {
                    "id": step_id,
                    "order": idx,
                    "title": f"刷新 Excel 底稿 · {wb_name}",
                    "stage": "workbook_refresh",
                    "channels": ch,
                    "tool": str(raw.get("tool") or "report_workbook_refresh"),
                    "workbook": wb_path,
                    "instruction": "；".join(details) + "。",
                    "targets": targets[:10],
                }
            )
        elif step_type == "data_snapshot":
            wb_names = [pol["name"] for pol in workbook_policies_detail]
            table_names = [t["title"] for t in tables_list]
            table_wbs = [
                t["workbook"]
                for t in tables_list
                if t["workbook"] and t["workbook"] not in wb_names
            ]
            all_sources = wb_names + table_wbs
            ch = ["Excel 解析", "数据快照"]
            if manifest.datahub_tools:
                ch.append("DataHub MCP")
            desc_parts = []
            if all_sources:
                desc_parts.append(
                    f"从 {'、'.join(all_sources[:4])} 抽取本周行情、成交与宏观指标快照"
                )
            else:
                desc_parts.append("抽取已刷新底稿与结构化数据快照")
            if table_names:
                desc_parts.append(f"生成「{'、'.join(table_names[:3])}」结构化表格数据")
            if fields_list:
                desc_parts.append(
                    f"填充 {', '.join(f['title'] for f in fields_list[:4])} 等报告期字段"
                )
            workflow_steps.append(
                {
                    "id": step_id,
                    "order": idx,
                    "title": "抽取底稿数据与表格快照",
                    "stage": "data_extract",
                    "channels": ch,
                    "tool": str(raw.get("tool") or "report_workbook_extract"),
                    "workbook": "",
                    "instruction": "；".join(desc_parts) + "。",
                    "targets": (all_sources + table_names)[:10],
                }
            )
        elif step_type == "claw_research":
            ch = ["Web Search"]
            if has_kb_retrieval:
                ch.append("知识库检索")
            ch.append("DataHub MCP")
            if manifest.skill_ids:
                ch.append("RWB Skill")
            narr_titles = [n["title"] for n in narratives_list]
            sample = "、".join(narr_titles[:6]) + (
                f" 等共 {len(narr_titles)} 节" if len(narr_titles) > 6 else ""
            )
            retr_note = (
                f"执行混合检索（关键词+语义{'+Rerank' if rerank_cfg.get('enabled') else ''}）与公开财经新闻检索"
                if has_kb_retrieval
                else "结合全网检索、新闻快讯与 DataHub 事实取证"
            )
            workflow_steps.append(
                {
                    "id": step_id,
                    "order": idx,
                    "title": f"检索取证与正文段落撰写（{len(narr_titles) or len(manifest.blocks)} 节）",
                    "stage": "research_write",
                    "channels": ch,
                    "tool": str(raw.get("tool") or ""),
                    "workbook": "",
                    "instruction": f"针对 {sample or '各核心章节'}，{retr_note}，按 prompt_templates.md 写作结构与合规约束逐段成稿。",
                    "targets": narr_titles[:12],
                }
            )
        elif step_type == "file_assembly":
            ch = ["模板组装"]
            if charts_list:
                ch.append("原生图表更新")
            if tables_list:
                ch.append("动态表格回填")
            parts = []
            if template_assets:
                parts.append(f"基于 {Path(template_assets[0]).name} 模板")
            if charts_list:
                parts.append(
                    f"更新 {len(charts_list)} 张原生图表（{'、'.join(c['title'] for c in charts_list[:3])}）"
                )
            if tables_list:
                parts.append(f"写入 {len(tables_list)} 张表格")
            if narratives_list:
                parts.append(f"回填 {len(narratives_list)} 个正文占位符")
            parts.append(f"导出 {' / '.join(formats_upper) or '交付文件'}")
            workflow_steps.append(
                {
                    "id": step_id,
                    "order": idx,
                    "title": "回填模板、更新图表表格并导出交付件",
                    "stage": "assemble",
                    "channels": ch,
                    "tool": str(raw.get("tool") or "report_template_assemble"),
                    "workbook": "",
                    "instruction": "，".join(parts) + "。",
                    "targets": (
                        template_assets[:2]
                        + [c["title"] for c in charts_list[:3]]
                        + [t["title"] for t in tables_list[:2]]
                    )[:10],
                }
            )
        elif step_type == "delivery_check":
            ch = ["合规与完整性校验", "RWB MCP 回传"]
            req_files = list(manifest.delivery.required_artifacts) or [
                f"*.{fmt.lower()}" for fmt in formats_upper
            ]
            check_note = (
                f"核查禁用词（{'/'.join(forbidden_terms[:4])}等）、未替换占位符、图表零值与日期一致性"
                if forbidden_terms
                else "核查必交格式齐全、口径与日期一致、无编造数据"
            )
            workflow_steps.append(
                {
                    "id": step_id,
                    "order": idx,
                    "title": "合规自检、回传交付物并提交人工审阅",
                    "stage": "validate",
                    "channels": ch,
                    "tool": str(raw.get("tool") or "report_delivery_validate"),
                    "workbook": "",
                    "instruction": f"{check_note}；调用 submit_report_run_artifact 回传全部文件并更新状态为 awaiting_review。",
                    "targets": req_files[:8],
                }
            )
        else:
            workflow_steps.append(
                {
                    "id": step_id,
                    "order": idx,
                    "title": step_id,
                    "stage": step_type,
                    "channels": explicit_channels or ["Harness Agent"],
                    "tool": str(raw.get("tool") or ""),
                    "workbook": str(raw.get("workbook") or ""),
                    "instruction": explicit_instruction,
                    "targets": explicit_targets,
                }
            )

    # Synthesize clean default steps for workflows without explicit workflow.yaml steps
    if not workflow_steps:
        order = 1
        if manifest.skill_ids or manifest.datahub_tools:
            ch = []
            if manifest.datahub_tools:
                ch.append("DataHub MCP")
            if manifest.skill_ids:
                ch.append("RWB Skill")
            ch.append("Web Search")
            workflow_steps.append(
                {
                    "id": "step_data_fetch",
                    "order": order,
                    "title": "拉取行情/宏观数据与读取写作技能",
                    "stage": "data_extract",
                    "channels": ch,
                    "tool": "",
                    "workbook": "",
                    "instruction": (
                        f"调用 RWB MCP 读取绑定技能与 DataHub 工具（{', '.join(manifest.datahub_tools[:6]) or '按需调用'}），"
                        "收集本期核心指标并记录数据截至时间与来源口径。"
                    ),
                    "targets": list(manifest.datahub_tools[:6]) + list(manifest.skill_ids[:3]),
                }
            )
            order += 1
        workflow_steps.append(
            {
                "id": "step_compose",
                "order": order,
                "title": f"撰写与更新报告内容（{len(manifest.blocks)} 个章节）",
                "stage": "research_write",
                "channels": ["Web Search", "知识库检索", "表格/图表生成"],
                "tool": "",
                "workbook": "",
                "instruction": (
                    f"围绕 {'、'.join(b.title for b in manifest.blocks[:5]) or '报告章节大纲'} 完成分析撰写、表格整理与图表绘制。"
                ),
                "targets": [b.title for b in manifest.blocks[:8]],
            }
        )
        order += 1
        workflow_steps.append(
            {
                "id": "step_deliver",
                "order": order,
                "title": f"核验口径、回传 {' / '.join(formats_upper) or '交付文件'} 并提交审阅",
                "stage": "validate",
                "channels": ["口径自检", "RWB MCP 回传"],
                "tool": "",
                "workbook": "",
                "instruction": "核对数字、日期与缺口标注，调用 submit_report_run_artifact 回传全部必需格式并提交 awaiting_review。",
                "targets": formats_upper,
            }
        )

    return {
        "workflow_steps": workflow_steps,
        "workbook_policies_detail": workbook_policies_detail,
        "content_blueprint": {
            "charts": charts_list,
            "tables": tables_list,
            "narratives": narratives_list,
            "fields": fields_list,
            "retrieval": retrieval_summary,
            "compliance_constraints": constraints,
            "forbidden_terms": forbidden_terms,
            "template_assets": template_assets[:4],
        },
    }
