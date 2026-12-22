"""External Harness Agent control-plane coordinator for fixed report workflows.

RWB manages specifications, schedules, run tracking, artifact storage, and review/finalization.
Execution is delegated exclusively to external Harness Agents (via Inbound MCP, Webhook, or brief copy).
"""

from __future__ import annotations

import base64
import calendar
import copy
import hashlib
import json
import mimetypes
import os
import tempfile
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import yaml

from core.observability import get_logger

from .models import ReportWorkflowManifest, WorkflowError

log = get_logger(__name__)
SHANGHAI = ZoneInfo("Asia/Shanghai")

ALLOWED_ARTIFACT_EXTENSIONS = frozenset(
    {
        "md",
        "html",
        "htm",
        "pdf",
        "docx",
        "xlsx",
        "pptx",
        "png",
        "jpg",
        "jpeg",
        "svg",
        "csv",
        "json",
        "txt",
    }
)
INLINE_PREVIEW_EXTENSIONS = frozenset(
    {"md", "html", "htm", "pdf", "png", "jpg", "jpeg", "svg", "txt"}
)
FORMAT_ALIASES = {
    "htm": "html",
    "jpeg": "png",
    "jpg": "png",
    "markdown": "md",
}
MAX_ARTIFACT_BYTES = 32 * 1024 * 1024
MAX_TEXT_TEMPLATE_EXCERPT = 4000
MAX_TOTAL_TEMPLATE_EXCERPT = 12000
OPEN_HARNESS_STATUSES = frozenset({"dispatched", "revision_requested", "running"})
VALID_STEP_STATUSES = frozenset({"pending", "running", "completed", "skipped", "failed"})
_PROVIDER_CHANNEL_LABELS = {
    "wind_excel": "Wind Excel",
    "ifind_excel": "iFinD Excel",
    "datahub": "DataHub MCP",
}
_CHART_TYPE_LABELS = {
    "column_bar": "柱状图",
    "dual_axis_line": "双轴折线图",
    "line": "折线图",
    "bar": "条形图",
    "area": "面积图",
    "pie": "饼图",
}


def _summarize_cell_groups(cells: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    for cell in cells:
        sheet = cell.split("!", 1)[0].strip() if "!" in cell else "默认工作表"
        counts[sheet] = counts.get(sheet, 0) + 1
    return [f"{sheet}（{count} 格）" for sheet, count in counts.items()]


def _normalize_step_channels(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = [str(item).strip()[:40] for item in raw if str(item).strip()]
    elif isinstance(raw, str):
        items = [part.strip()[:40] for part in raw.replace("，", ",").split(",") if part.strip()]
    else:
        items = []
    seen: list[str] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen[:8]


class _BlockPayload(TypedDict):
    id: str
    title: str
    kind: str
    required: bool
    source_refs: list[str]


def _config_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sanitize_custom_steps(steps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for idx, raw in enumerate(steps or [], 1):
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()[:160]
        if not title:
            continue
        step_id = str(raw.get("id") or f"step_{idx:02d}").strip()[:64] or f"step_{idx:02d}"
        stage = str(raw.get("stage") or raw.get("type") or "custom").strip()[:48] or "custom"
        channels = _normalize_step_channels(raw.get("channels"))
        instruction = str(raw.get("instruction") or "").strip()[:2000]
        targets = [str(t).strip()[:160] for t in (raw.get("targets") or []) if str(t).strip()][:20]
        entry: dict[str, Any] = {
            "id": step_id,
            "title": title,
            "type": stage,
            "stage": stage,
            "channels": channels,
            "instruction": instruction,
        }
        if targets:
            entry["targets"] = targets
        if raw.get("workbook"):
            entry["workbook"] = str(raw["workbook"]).strip()[:200]
        if raw.get("tool"):
            entry["tool"] = str(raw["tool"]).strip()[:120]
        cleaned.append(entry)
    return cleaned[:32]


def _zone(name: str | None) -> ZoneInfo:
    if name:
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            pass
    return SHANGHAI


def compute_next_run(schedule: dict[str, Any], now: datetime) -> str | None:
    """Compute the next scheduled UTC ISO timestamp for once/daily/weekly/monthly schedules."""
    if not schedule.get("enabled"):
        return None
    kind = schedule.get("kind")
    tz = _zone(schedule.get("timezone"))
    if kind == "once":
        once_at = schedule.get("once_at")
        if not isinstance(once_at, str) or not once_at.strip():
            return None
        value = datetime.fromisoformat(once_at)
        if value.tzinfo is None:
            value = value.replace(tzinfo=tz)
        return value.astimezone(UTC).isoformat()

    local = now.astimezone(tz)
    hour = int(schedule.get("hour") or 0)
    minute = int(schedule.get("minute") or 0)

    if kind == "daily":
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= local:
            target += timedelta(days=1)
        return target.astimezone(UTC).isoformat()

    if kind == "weekly":
        raw_weekday = schedule.get("weekday")
        weekday = int(raw_weekday if raw_weekday is not None else 4)
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        target += timedelta(days=(weekday - target.weekday()) % 7)
        if target <= local:
            target += timedelta(days=7)
        return target.astimezone(UTC).isoformat()

    if kind == "monthly":
        desired_day = max(1, min(31, int(schedule.get("day_of_month") or 1)))
        year, month = local.year, local.month
        day = min(desired_day, calendar.monthrange(year, month)[1])
        target = local.replace(
            year=year, month=month, day=day, hour=hour, minute=minute, second=0, microsecond=0
        )
        if target <= local:
            if month == 12:
                year += 1
                month = 1
            else:
                month += 1
            day = min(desired_day, calendar.monthrange(year, month)[1])
            target = target.replace(year=year, month=month, day=day)
        return target.astimezone(UTC).isoformat()

    return None


def default_period_label(
    schedule: dict[str, Any] | None = None, now: datetime | None = None
) -> str:
    local = (now or datetime.now(UTC)).astimezone(_zone((schedule or {}).get("timezone")))
    kind = (schedule or {}).get("kind") or "manual"
    if kind == "weekly":
        iso_year, iso_week, _ = local.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    if kind == "monthly":
        return f"{local.year}-{local.month:02d}"
    return local.strftime("%Y-%m-%d")


def _safe_filename(raw: str) -> tuple[str, str]:
    name = Path(str(raw or "").replace("\\", "/")).name.strip()
    if not name or name in {".", ".."} or any(ord(ch) < 32 for ch in name):
        raise WorkflowError("产物文件名无效", "invalid_artifact_filename", 422)
    if len(name) > 160 or "/" in name or "\\" in name:
        raise WorkflowError("产物文件名过长或包含非法字符", "invalid_artifact_filename", 422)
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in ALLOWED_ARTIFACT_EXTENSIONS:
        raise WorkflowError(
            f"不支持的报告产物格式（.{ext or '无后缀'}）",
            "unsupported_artifact_format",
            422,
        )
    return name, ext


def _canonical_format(ext: str, hint: str | None = None) -> str:
    candidate = (hint or ext or "").strip().lower().lstrip(".")
    return FORMAT_ALIASES.get(candidate, candidate)


def _validate_webhook_url(url: str) -> str:
    cleaned = str(url or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WorkflowError("Webhook 地址无效，仅支持 http/https URL", "invalid_webhook_url", 422)
    return cleaned


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            with suppress(OSError):
                os.unlink(tmp)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ExternalHarnessCoordinator:
    """Coordinate fixed report dispatches, MCP pull/claim, artifact ingestion, and review."""

    def __init__(self, service, catalog, runtime) -> None:
        self.service = service
        self.catalog = catalog
        self.runtime = runtime

    def _effective_manifest(
        self, workflow_id: str, version: int | None = None
    ) -> tuple[int, ReportWorkflowManifest]:
        row = self.catalog._row(workflow_id)
        selected = version if version is not None else row.get("current_version")
        if selected is not None:
            return int(selected), self.catalog.manifest(workflow_id, int(selected))
        manifest = ReportWorkflowManifest.model_validate(row["draft_manifest"])
        return 0, manifest

    @staticmethod
    def _read_yaml_safe(path: Path) -> dict[str, Any]:
        if not path.is_file() or path.is_symlink():
            return {}
        try:
            if path.stat().st_size > 512 * 1024:
                return {}
            loaded = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
            return loaded if isinstance(loaded, dict) else {}
        except (OSError, yaml.YAMLError):
            return {}

    def _package_dir(self, workflow_id: str, version: int | None) -> Path | None:
        with suppress(WorkflowError):
            if version and version > 0:
                return self.catalog._version_path(workflow_id, int(version))
            return self.catalog._draft(workflow_id)
        return None

    def extract_blueprint(
        self,
        workflow_id: str,
        *,
        version: int | None = None,
        manifest: ReportWorkflowManifest | None = None,
    ) -> dict[str, Any]:
        """Extract concrete execution steps, workbook refresh policies, and content update items."""
        if manifest is None:
            ver_num, manifest = self._effective_manifest(workflow_id, version)
        else:
            ver_num = int(version or 0)
        package_dir = self._package_dir(workflow_id, ver_num)

        workflow_doc = self._read_yaml_safe(package_dir / "workflow.yaml") if package_dir else {}
        report_cfg: dict[str, Any] = {}
        if package_dir:
            for candidate in (
                package_dir / "assets" / "config" / "report_config.yaml",
                package_dir / "assets" / "report_config.yaml",
            ):
                loaded = self._read_yaml_safe(candidate)
                if loaded:
                    report_cfg = loaded
                    break

        policy_map: dict[str, dict[str, Any]] = {}
        workbook_policies_detail: list[dict[str, Any]] = []
        for policy in manifest.workbook_policies:
            providers = [p.provider.value for p in policy.providers]
            provider_labels = [_PROVIDER_CHANNEL_LABELS.get(p, p) for p in providers] or [
                "无需插件"
            ]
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
                    "native_part": str(
                        cfg.get("native_chart_part") or cfg.get("source_chart") or ""
                    ),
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
            explicit_targets = [
                str(t).strip() for t in (raw.get("targets") or []) if str(t).strip()
            ]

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

    def _schedule_due_info(
        self, workflow_id: str, row: dict[str, Any], now: datetime
    ) -> tuple[bool, str | None, list[dict[str, Any]]]:
        runs = [
            item
            for item in self.catalog.data.get("runs", {}).values()
            if item.get("workflow_id") == workflow_id
        ]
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

    def list_workflows(
        self,
        *,
        due_only: bool = False,
        include_drafts: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current = now or datetime.now(UTC)
        items: list[dict[str, Any]] = []
        with self.catalog._exclusive():
            for workflow_id, row in sorted(self.catalog.data.get("workflows", {}).items()):
                status = row.get("status", "draft")
                if not include_drafts and status != "enabled":
                    continue
                is_due, due_reason, pending_runs = self._schedule_due_info(
                    workflow_id, row, current
                )
                if due_only and not is_due:
                    continue
                version_num = row.get("current_version")
                manifest_dict = (
                    json.loads(
                        self.catalog.manifest(workflow_id, int(version_num)).model_dump_json()
                    )
                    if version_num is not None
                    else row.get("draft_manifest", {})
                )
                schedule = copy.deepcopy(
                    row.get("schedule") or {"kind": "manual", "enabled": False}
                )
                latest_run = None
                latest_id = row.get("latest_run")
                if latest_id and latest_id in self.catalog.data.get("runs", {}):
                    latest_raw = self.catalog.data["runs"][latest_id]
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

    def build_brief(
        self,
        workflow_id: str,
        *,
        version: int | None = None,
        run_id: str | None = None,
        period_label: str | None = None,
        revision_notes: str | None = None,
        include_templates: bool = True,
    ) -> dict[str, Any]:
        with self.catalog._exclusive():
            row = self.catalog._row(workflow_id)
            run_row = self.catalog.data.get("runs", {}).get(run_id) if run_id else None
            if run_id and (run_row is None or run_row.get("workflow_id") != workflow_id):
                raise WorkflowError("报告运行不存在或归属不匹配", "run_not_found", 404)
            target_version = version or (run_row.get("version") if run_row else None)
            ver_num, manifest = self._effective_manifest(workflow_id, target_version)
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
                    and res.path.lower().endswith(
                        (".md", ".txt", ".yaml", ".yml", ".json", ".html")
                    )
                ):
                    with suppress(Exception):
                        fpath = self.catalog.resource_path(workflow_id, ver_num, res.path)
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
        blueprint = self.extract_blueprint(workflow_id, version=ver_num, manifest=manifest)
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
                refs = (
                    f"（数据参考：{', '.join(blk['source_refs'])}）" if blk["source_refs"] else ""
                )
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
        from . import orchestration as _orchestration
        from . import production_control as _production_control

        orch_summary = _orchestration.orchestration_summary_for_brief(
            Path(self.catalog.root).parent,
            workflow_id,
            run_row=run_row,
        )
        lines.extend(_orchestration.render_orchestration_brief_lines(orch_summary))
        ctrl_summary = _production_control.control_summary_for_brief(
            Path(self.catalog.root).parent,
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

    def _advance_schedule_window_locked(self, row: dict[str, Any], now: datetime) -> None:
        schedule = row.get("schedule")
        if not isinstance(schedule, dict) or not schedule.get("enabled"):
            return
        due_str = schedule.get("next_run_at")
        is_due = False
        if isinstance(due_str, str):
            with suppress(ValueError):
                due_dt = datetime.fromisoformat(due_str)
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=UTC)
                is_due = due_dt <= now
        if not is_due:
            return
        schedule["last_triggered_at"] = now.astimezone(UTC).isoformat()
        schedule["last_error_code"] = None
        schedule["last_error_at"] = None
        if schedule.get("kind") == "once":
            schedule["enabled"] = False
            schedule["next_run_at"] = None
        else:
            schedule["next_run_at"] = compute_next_run(schedule, now)

    def create_dispatched_run(
        self,
        workflow_id: str,
        *,
        grant_id: str | None = None,
        trigger: str = "manual",
        handoff_pending: str | None = None,
        period_label: str = "",
        agent_name: str = "",
        revision_of: str | None = None,
        revision_notes: str = "",
        auto_claim: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current = now or datetime.now(UTC)
        with self.catalog._exclusive():
            row = self.catalog._row(workflow_id)
            if row.get("status") == "disabled":
                raise WorkflowError("报告项目已停用", "workflow_disabled", 409)
            version_num = row.get("current_version")
            if version_num is None:
                raise WorkflowError("请先发布报告版本后再创建生产单", "version_required", 409)
            version_num = int(version_num)
            manifest = self.catalog.manifest(workflow_id, version_num)
            schedule = row.get("schedule") or {}
            resolved_period = (period_label or "").strip() or default_period_label(
                schedule, current
            )

            workspace = self.catalog.create_run_workspace(workflow_id, version_num)
            run_id = workspace["run_id"]
            outputs_dir = Path(workspace["path"]) / "outputs"
            outputs_dir.mkdir(parents=True, exist_ok=True)

            ts = time.time()
            blueprint = self.extract_blueprint(workflow_id, version=version_num, manifest=manifest)
            initial_step_states = [
                {
                    "id": step["id"],
                    "order": step["order"],
                    "title": step["title"],
                    "stage": step["stage"],
                    "channels": list(step.get("channels") or []),
                    "instruction": step.get("instruction") or "",
                    "targets": list(step.get("targets") or []),
                    "status": "pending",
                    "note": "",
                    "updated_at": None,
                }
                for step in blueprint["workflow_steps"]
            ]
            run_row = {
                "id": run_id,
                "workflow_id": workflow_id,
                "version": version_num,
                "trigger": trigger,
                "execution_mode": "external_harness",
                "execution_purpose": "formal",
                "status": (
                    "editing"
                    if trigger in {"editor", "handoff"}
                    else ("running" if auto_claim else "dispatched")
                ),
                "period_label": resolved_period,
                "agent_name": (agent_name or "").strip(),
                "claimed_at": ts if auto_claim else None,
                "revision_of": revision_of,
                "revision_notes": (revision_notes or "").strip(),
                "summary": "",
                "evidence": [],
                "step_states": initial_step_states,
                "data_status": "pending",
                "quality_status": "pending",
                "delivery_status": "pending",
                "finalization_status": "pending",
                "review_notes": "",
                "reviewed_at": None,
                "session_id": None,
                "refresh_manifests": [],
                "artifacts": [],
                "missing": [fmt.value for fmt in manifest.delivery.formats],
                "failure_code": None,
                "webhook_delivery": None,
                "created_at": ts,
                "updated_at": ts,
                "run_ref": f"runs/{run_id}",
                "path": workspace["path"],
            }
            if handoff_pending:
                run_row["handoff_pending"] = handoff_pending
            if auto_claim and grant_id:
                run_row["claim_grant"] = grant_id
            self.catalog.data["runs"][run_id] = run_row
            row["latest_run"] = run_id
            row["updated_at"] = ts
            if trigger in {"schedule", "mcp_schedule"} or auto_claim:
                self._advance_schedule_window_locked(row, current)
            self.catalog._save()

        brief = self.build_brief(
            workflow_id,
            version=version_num,
            run_id=run_id,
            period_label=resolved_period,
            revision_notes=revision_notes,
        )
        run_root = self.catalog.run_path(run_id)
        _atomic_write(
            run_root / "dispatch-brief.json",
            json.dumps(brief, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        log.info(
            "report_workflow_external_run_dispatched",
            workflow_id=workflow_id,
            run_id=run_id,
            trigger=trigger,
            auto_claim=auto_claim,
        )
        return {"run": self.runtime.public_run(self.runtime._run(run_id)), "brief": brief}

    async def dispatch_with_webhook(
        self,
        workflow_id: str,
        *,
        trigger: str = "manual",
        period_label: str = "",
        agent_name: str = "",
        revision_of: str | None = None,
        revision_notes: str = "",
        webhook_url: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        target_url = (webhook_url or "").strip()
        if not target_url:
            schedule = self.runtime.schedule(workflow_id)
            if schedule.get("dispatch_mode") == "webhook" and schedule.get("webhook_url"):
                target_url = str(schedule["webhook_url"]).strip()
        if target_url:
            target_url = _validate_webhook_url(target_url)

        result = self.create_dispatched_run(
            workflow_id,
            trigger=trigger,
            period_label=period_label,
            agent_name=agent_name,
            revision_of=revision_of,
            revision_notes=revision_notes,
            auto_claim=False,
            now=now,
        )
        if not target_url:
            return result

        run_id = result["run"]["id"]
        delivery_info: dict[str, Any] = {"url": target_url, "attempted_at": time.time()}
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
                resp = await client.post(
                    target_url,
                    json={
                        "event": "rwb.report_workflow.dispatched",
                        "run": result["run"],
                        "brief": result["brief"],
                    },
                    headers={"Content-Type": "application/json"},
                )
            delivery_info["status_code"] = resp.status_code
            delivery_info["status"] = "delivered" if 200 <= resp.status_code < 300 else "rejected"
            if delivery_info["status"] != "delivered":
                delivery_info["error"] = f"http_{resp.status_code}"
        except httpx.HTTPError as exc:
            delivery_info["status"] = "failed"
            delivery_info["error"] = type(exc).__name__
            log.warning(
                "report_workflow_webhook_failed",
                workflow_id=workflow_id,
                run_id=run_id,
                error_type=type(exc).__name__,
            )
        updated = self.runtime._update_run(run_id, webhook_delivery=delivery_info)
        result["run"] = self.runtime.public_run(updated)
        return result

    @staticmethod
    def _check_claim(row: dict[str, Any], grant_id: str | None, *, claiming: bool = False) -> None:
        owner = row.get("claim_grant")
        available = (
            claiming
            and not owner
            and not row.get("pending_submission")
            and row.get("status") in {"dispatched", "revision_requested"}
        )
        if owner != grant_id and not available:
            log.warning("report_claim_denied", run_id=row["id"])
            raise WorkflowError("请使用领取该任务的连接", "report_grant_denied", 403)
        if claiming and grant_id:
            row["claim_grant"] = grant_id

    def claim_run(
        self,
        workflow_id: str,
        *,
        grant_id: str | None = None,
        run_id: str | None = None,
        agent_name: str = "codex",
        period_label: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current = now or datetime.now(UTC)
        clean_agent = (agent_name or "external-harness").strip()[:80]
        target_id: str | None = None

        with self.catalog._exclusive():
            row = self.catalog._row(workflow_id)
            if row.get("status") == "disabled":
                raise WorkflowError("报告项目已停用", "workflow_disabled", 409)
            if row.get("current_version") is None:
                raise WorkflowError("报告尚未发布版本，无法认领", "version_required", 409)

            runs = self.catalog.data.get("runs", {})
            if run_id:
                existing = runs.get(run_id)
                if existing is None or existing.get("workflow_id") != workflow_id:
                    raise WorkflowError("指定的生产单不存在", "run_not_found", 404)
                if existing.get("editor") or existing.get("execution_mode") != "external_harness":
                    raise WorkflowError("该运行不是外部 Harness 生产单", "run_not_claimable", 409)
                if existing.get("status") not in {"dispatched", "revision_requested", "running"}:
                    raise WorkflowError(
                        f"当前状态 {existing.get('status')} 不可认领", "run_not_claimable", 409
                    )
                self._check_claim(existing, grant_id, claiming=True)
                if existing.get("status") != "running":
                    existing.update(
                        status="running",
                        agent_name=clean_agent,
                        claimed_at=existing.get("claimed_at") or time.time(),
                        updated_at=time.time(),
                    )
                    self._advance_schedule_window_locked(row, current)
                    self.catalog._save()
                target_id = run_id
            else:
                workflow_runs = sorted(
                    (
                        item
                        for item in runs.values()
                        if item.get("workflow_id") == workflow_id
                        and item.get("execution_mode") == "external_harness"
                        and not item.get("editor")
                    ),
                    key=lambda item: item.get("created_at", 0),
                    reverse=True,
                )
                # Prefer claiming an open dispatched / revision_requested run first.
                open_run = next(
                    (
                        r
                        for r in workflow_runs
                        if r.get("status") in {"dispatched", "revision_requested"}
                    ),
                    None,
                )
                if open_run is not None:
                    self._check_claim(open_run, grant_id, claiming=True)
                    open_run.update(
                        status="running",
                        agent_name=clean_agent,
                        claimed_at=time.time(),
                        updated_at=time.time(),
                    )
                    self._advance_schedule_window_locked(row, current)
                    self.catalog._save()
                    target_id = open_run["id"]
                else:
                    # Idempotent return if already running for same period/agent.
                    running_run = next(
                        (r for r in workflow_runs if r.get("status") == "running"), None
                    )
                    if running_run is not None:
                        self._check_claim(running_run, grant_id, claiming=True)
                        target_id = running_run["id"]
                    else:
                        is_due, due_reason, _ = self._schedule_due_info(workflow_id, row, current)
                        trigger = (
                            "mcp_schedule" if is_due and due_reason == "schedule_due" else "mcp"
                        )
                        return self.create_dispatched_run(
                            workflow_id,
                            trigger=trigger,
                            period_label=period_label,
                            agent_name=clean_agent,
                            auto_claim=True,
                            grant_id=grant_id,
                            now=current,
                        )

        assert target_id is not None
        claimed = self.runtime._run(target_id)
        brief = self.build_brief(
            workflow_id,
            version=claimed.get("version"),
            run_id=target_id,
            period_label=claimed.get("period_label"),
            revision_notes=claimed.get("revision_notes"),
        )
        log.info(
            "report_workflow_external_run_claimed",
            workflow_id=workflow_id,
            run_id=target_id,
            agent=clean_agent,
        )
        return {"run": self.runtime.public_run(claimed), "brief": brief}

    def update_run_status(
        self,
        run_id: str,
        *,
        grant_id: str | None = None,
        status: str | None = None,
        summary: str | None = None,
        data_status: str | None = None,
        quality_status: str | None = None,
        missing: list[str] | None = None,
        evidence: list[dict[str, Any]] | None = None,
        step_updates: list[dict[str, Any]] | None = None,
        failure_code: str | None = None,
        agent_name: str | None = None,
    ) -> dict[str, Any]:
        allowed_statuses = {"dispatched", "running", "awaiting_review", "failed"}
        if status is not None and status not in allowed_statuses:
            raise WorkflowError(f"不支持的运行状态：{status}", "invalid_run_status", 422)
        with self.catalog._exclusive():
            row = self.catalog.data.get("runs", {}).get(run_id)
            if row is None:
                raise WorkflowError("报告运行不存在", "run_not_found", 404)
            if row.get("editor") or row.get("execution_mode") != "external_harness":
                raise WorkflowError(
                    "仅支持更新外部 Harness 生产单状态", "invalid_execution_mode", 409
                )
            self._check_claim(row, grant_id)
            if row.get("pending_submission"):
                raise WorkflowError("请先重试未完成的提交", "submission_pending", 409)
            if grant_id and row.get("status") not in {"running", "awaiting_review"}:
                raise WorkflowError("任务已结束或待重新领取", "run_not_claimed", 409)
            if grant_id and status == "dispatched":
                raise WorkflowError("执行连接不能重新派单", "invalid_run_status", 409)
            if row.get("finalization_status") == "finalized":
                raise WorkflowError(
                    "该期报告已正式定稿，不可修改状态", "run_already_finalized", 409
                )

            if status is not None:
                row["status"] = status
            if summary is not None:
                row["summary"] = str(summary)[:4000]
            if data_status is not None:
                if data_status not in {"pending", "passed", "blocked_data"}:
                    raise WorkflowError("无效的 data_status", "invalid_status", 422)
                row["data_status"] = data_status
            if quality_status is not None:
                if quality_status not in {"pending", "passed", "incomplete"}:
                    raise WorkflowError("无效的 quality_status", "invalid_status", 422)
                row["quality_status"] = quality_status
            if missing is not None:
                row["missing"] = [str(item)[:300] for item in missing[:50]]
            if evidence is not None:
                sanitized_ev = []
                for entry in evidence[:40]:
                    if isinstance(entry, dict):
                        sanitized_ev.append(
                            {
                                "source": str(entry.get("source") or "")[:120],
                                "tool": str(entry.get("tool") or "")[:120],
                                "as_of": str(entry.get("as_of") or "")[:80],
                                "note": str(entry.get("note") or "")[:400],
                            }
                        )
                row["evidence"] = sanitized_ev
            if step_updates is not None:
                states = list(row.get("step_states") or [])
                if not states:
                    blueprint = self.extract_blueprint(
                        row["workflow_id"], version=row.get("version")
                    )
                    states = [
                        {
                            "id": step["id"],
                            "order": step["order"],
                            "title": step["title"],
                            "stage": step["stage"],
                            "channels": list(step.get("channels") or []),
                            "instruction": step.get("instruction") or "",
                            "targets": list(step.get("targets") or []),
                            "status": "pending",
                            "note": "",
                            "updated_at": None,
                        }
                        for step in blueprint["workflow_steps"]
                    ]
                index_by_id = {str(item.get("id")): idx for idx, item in enumerate(states)}
                now_ts = time.time()
                for upd in step_updates[:32]:
                    if not isinstance(upd, dict):
                        continue
                    sid = str(upd.get("step_id") or upd.get("id") or "").strip()[:64]
                    if not sid:
                        continue
                    next_status = str(upd.get("status") or "").strip()
                    if next_status and next_status not in VALID_STEP_STATUSES:
                        raise WorkflowError(
                            f"无效的步骤状态：{next_status}", "invalid_step_status", 422
                        )
                    note_val = upd.get("note")
                    if sid in index_by_id:
                        target_step = states[index_by_id[sid]]
                        if next_status:
                            target_step["status"] = next_status
                        if note_val is not None:
                            target_step["note"] = str(note_val)[:600]
                        target_step["updated_at"] = now_ts
                    else:
                        states.append(
                            {
                                "id": sid,
                                "order": len(states) + 1,
                                "title": str(upd.get("title") or sid)[:160],
                                "stage": str(upd.get("stage") or "custom")[:48],
                                "channels": _normalize_step_channels(upd.get("channels")),
                                "instruction": str(upd.get("instruction") or "")[:600],
                                "targets": [],
                                "status": next_status or "running",
                                "note": str(note_val or "")[:600],
                                "updated_at": now_ts,
                            }
                        )
                        index_by_id[sid] = len(states) - 1
                row["step_states"] = states
            if failure_code is not None:
                row["failure_code"] = str(failure_code)[:120] or None
            if agent_name is not None and agent_name.strip():
                row["agent_name"] = agent_name.strip()[:80]
            if status == "awaiting_review":
                if row.get("data_status") == "pending":
                    row["data_status"] = "passed"
                if row.get("quality_status") == "pending":
                    row["quality_status"] = "passed" if not row.get("missing") else "incomplete"
            row["updated_at"] = time.time()
            self.catalog._save()
            updated = copy.deepcopy(row)
        log.info(
            "report_workflow_external_run_updated", run_id=run_id, status=updated.get("status")
        )
        return self.runtime.public_run(updated)

    def ingest_artifact(
        self,
        run_id: str,
        *,
        grant_id: str | None = None,
        submission_id: str | None = None,
        filename: str,
        content_bytes: bytes,
        format_hint: str | None = None,
        append: bool = False,
        mark_ready_for_review: bool = False,
        source_label: str = "external_harness",
        editor_write: bool = False,
    ) -> dict[str, Any]:
        safe_name, ext = _safe_filename(filename)
        if len(content_bytes) > MAX_ARTIFACT_BYTES:
            raise WorkflowError("单个报告产物不能超过 32 MiB", "artifact_too_large", 413)

        with self.catalog._exclusive():
            row = self.catalog.data.get("runs", {}).get(run_id)
            if row is None:
                raise WorkflowError("报告运行不存在", "run_not_found", 404)
            if row.get("editor") and not editor_write:
                raise WorkflowError("请通过本期编辑器保存修订", "editor_revision_required", 409)
            self._check_claim(row, grant_id)
            fingerprint = None
            if submission_id:
                fingerprint = _sha256_bytes(
                    json.dumps(
                        [
                            safe_name,
                            _sha256_bytes(content_bytes),
                            format_hint,
                            append,
                            mark_ready_for_review,
                        ]
                    ).encode()
                )
                receipts = row.get("submission_receipts", {})
                if submission_id in receipts:
                    previous = receipts[submission_id]
                    if previous["fingerprint"] != fingerprint:
                        raise WorkflowError("提交标识已用于其他内容", "submission_conflict", 409)
                    return {
                        "artifact": copy.deepcopy(previous["artifact"]),
                        "run": self.runtime.public_run(row),
                        "receipt": {
                            "status": "received",
                            "submission_id": submission_id,
                            "replayed": True,
                        },
                    }
            if grant_id and row.get("status") not in {"running", "awaiting_review"}:
                raise WorkflowError("任务已结束或待重新领取", "run_not_claimed", 409)
            if row.get("finalization_status") == "finalized":
                raise WorkflowError(
                    "已正式定稿的运行不能再追加或覆盖产物", "run_already_finalized", 409
                )
            workflow_id = row["workflow_id"]
            version = int(row.get("version") or 1)
            manifest = self.catalog.manifest(workflow_id, version)

            run_root = self.catalog.run_path(run_id)
            outputs_dir = (run_root / "outputs").resolve()
            outputs_dir.mkdir(parents=True, exist_ok=True)
            dest = (outputs_dir / safe_name).resolve()
            if not dest.is_relative_to(outputs_dir) or dest.is_symlink():
                raise WorkflowError("产物保存路径无效", "invalid_artifact_path", 422)

            pending = row.get("pending_submission")
            if pending and (
                pending["id"] != submission_id or pending["fingerprint"] != fingerprint
            ):
                raise WorkflowError("请先重试未完成的提交", "submission_pending", 409)
            current = dest.read_bytes() if dest.exists() and (append or submission_id) else None
            before = _sha256_bytes(current) if current is not None else None
            recovered = pending is not None and before == pending["after"]
            if recovered and current is not None:
                final_bytes = current
            else:
                if pending and before != pending["before"]:
                    raise WorkflowError("未完成提交的产物已变化", "submission_diverged", 409)
                final_bytes = (current or b"") + content_bytes if append else content_bytes
                if len(final_bytes) > MAX_ARTIFACT_BYTES:
                    raise WorkflowError("追加后的产物超过 32 MiB 上限", "artifact_too_large", 413)
            digest = _sha256_bytes(final_bytes)
            if submission_id and not pending:
                # Persist intent before replacing bytes. A retry can finish either side of the rename.
                row["pending_submission"] = {
                    "id": submission_id,
                    "fingerprint": fingerprint,
                    "before": before,
                    "after": digest,
                }
                self.catalog._save()
            if not recovered:
                _atomic_write(dest, final_bytes)
            else:
                log.info("report_submission_recovered", run_id=run_id)
            row.pop("pending_submission", None)
            canonical_fmt = _canonical_format(ext, format_hint)
            encoded_name = quote(safe_name, safe="")
            artifact_url = (
                f"/api/research/report-runs/{quote(run_id, safe='')}/artifacts/{encoded_name}"
            )
            preview_url = f"{artifact_url}/preview" if ext in INLINE_PREVIEW_EXTENSIONS else None

            artifact_entry = {
                "name": safe_name,
                "format": canonical_fmt,
                "size": len(final_bytes),
                "sha256": digest,
                "url": artifact_url,
                "preview_url": preview_url,
                "valid": True,
                "source": source_label,
                "uploaded_at": time.time(),
            }

            required_formats = [fmt.value for fmt in manifest.delivery.formats]

            existing_list = [
                item for item in row.get("artifacts", []) if item.get("name") != safe_name
            ]
            existing_list.append(artifact_entry)
            row["artifacts"] = existing_list
            present_formats = {
                _canonical_format(Path(item.get("name", "")).suffix.lstrip("."), item.get("format"))
                for item in existing_list
                if item.get("valid", True)
            }
            missing_formats = [fmt for fmt in required_formats if fmt not in present_formats]
            row["missing"] = [f"缺少交付格式：{fmt.upper()}" for fmt in missing_formats]
            row["delivery_status"] = "complete" if not missing_formats else "incomplete"
            if row.get("execution_mode") == "external_harness":
                if mark_ready_for_review:
                    row["status"] = "awaiting_review"
                    if row.get("data_status") == "pending":
                        row["data_status"] = "passed"
                    if row.get("quality_status") == "pending":
                        row["quality_status"] = "passed" if not missing_formats else "incomplete"
                elif row.get("status") == "dispatched":
                    row["status"] = "running"
            if submission_id:
                row.setdefault("submission_receipts", {})[submission_id] = {
                    "fingerprint": fingerprint,
                    "artifact": copy.deepcopy(artifact_entry),
                }
            row["updated_at"] = time.time()
            self.catalog._save()
            updated = copy.deepcopy(row)

        log.info(
            "report_workflow_artifact_ingested",
            run_id=run_id,
            artifact_name=safe_name,
            artifact_format=canonical_fmt,
            byte_size=len(final_bytes),
            delivery_status=updated.get("delivery_status"),
        )
        return {
            "artifact": artifact_entry,
            "receipt": {"status": "received", "submission_id": submission_id, "replayed": False},
            "run": self.runtime.public_run(updated),
        }

    def ingest_artifact_encoded(
        self,
        run_id: str,
        *,
        grant_id: str | None = None,
        submission_id: str | None = None,
        filename: str,
        content: str,
        encoding: str = "utf-8",
        format_hint: str | None = None,
        append: bool = False,
        mark_ready_for_review: bool = False,
        source_label: str = "mcp_harness",
    ) -> dict[str, Any]:
        if encoding == "utf-8":
            raw = content.encode("utf-8")
        elif encoding == "base64":
            try:
                raw = base64.b64decode(content, validate=True)
            except Exception as exc:
                raise WorkflowError(
                    "base64 产物内容解码失败", "invalid_artifact_encoding", 422
                ) from exc
        else:
            raise WorkflowError("encoding 仅支持 utf-8 或 base64", "invalid_artifact_encoding", 422)
        return self.ingest_artifact(
            run_id,
            filename=filename,
            content_bytes=raw,
            grant_id=grant_id,
            submission_id=submission_id,
            format_hint=format_hint,
            append=append,
            mark_ready_for_review=mark_ready_for_review,
            source_label=source_label,
        )

    def artifact_file(self, run_id: str, filename: str) -> tuple[Path, str]:
        safe_name, ext = _safe_filename(filename)
        run_root = self.catalog.run_path(run_id)
        outputs_dir = (run_root / "outputs").resolve()
        candidate = (outputs_dir / safe_name).resolve()
        if (
            not candidate.is_relative_to(outputs_dir)
            or candidate.is_symlink()
            or not candidate.is_file()
        ):
            raise WorkflowError("报告产物文件不存在", "artifact_not_found", 404)
        media_type = mimetypes.guess_type(safe_name)[0] or (
            "text/markdown; charset=utf-8" if ext == "md" else "application/octet-stream"
        )
        if ext in {"md", "txt"}:
            media_type = "text/plain; charset=utf-8"
        elif ext in {"html", "htm"}:
            media_type = "text/html; charset=utf-8"
        return candidate, media_type

    def verify_external_finalization(self, row: dict[str, Any]) -> bool:
        """Verify stored artifact sha256 digests for finalized external-harness runs."""
        binding = row.get("external_finalization_binding")
        if not isinstance(binding, dict):
            return False
        expected = binding.get("artifacts")
        if not isinstance(expected, list) or not expected:
            return False
        try:
            run_root = self.catalog.run_path(row["id"])
            outputs_dir = (run_root / "outputs").resolve()
            for item in expected:
                name = item.get("name")
                sha = item.get("sha256")
                if not name or not sha:
                    return False
                fpath = (outputs_dir / name).resolve()
                if (
                    not fpath.is_relative_to(outputs_dir)
                    or fpath.is_symlink()
                    or not fpath.is_file()
                ):
                    return False
                if _sha256_bytes(fpath.read_bytes()) != sha:
                    return False
            return True
        except (OSError, ValueError, KeyError, TypeError, WorkflowError):
            return False

    def review_run(
        self,
        run_id: str,
        *,
        decision: str,
        notes: str = "",
        redispatch: bool = False,
        expected_updated_at: float | None = None,
    ) -> dict[str, Any]:
        if decision not in {"approve", "reject"}:
            raise WorkflowError("审阅决定仅支持 approve 或 reject", "invalid_review_decision", 422)
        clean_notes = (notes or "").strip()[:4000]

        with self.catalog._exclusive():
            row = self.catalog.data.get("runs", {}).get(run_id)
            if row is None:
                raise WorkflowError("报告运行不存在", "run_not_found", 404)
            if row.get("execution_mode") != "external_harness":
                raise WorkflowError("仅支持审阅外部 Harness 生产单", "invalid_execution_mode", 409)
            workflow_id = row["workflow_id"]
            period_label = row.get("period_label") or ""
            if row.get("pending_submission"):
                raise WorkflowError("请先重试未完成的提交", "submission_pending", 409)

            if row.get("editor"):
                if row["updated_at"] != expected_updated_at:
                    raise WorkflowError(
                        "送审版本已变化，请重新核对", "report_revision_conflict", 409
                    )
                if row.get("status") != "awaiting_review":
                    raise WorkflowError("请先提交当前版本审阅", "review_required", 409)
                if decision == "approve" and (
                    row.get("missing") or row.get("data_status") == "blocked_data"
                ):
                    raise WorkflowError("请先补齐交付文件和数据缺口", "report_incomplete", 409)
                review = {
                    "at": time.time(),
                    "decision": decision,
                    "notes": clean_notes,
                    "versions": {k: v[-1]["sha"] for k, v in row["editor"]["versions"].items()},
                }
                redispatch = False

            if decision == "approve":
                from . import quality_gates as _quality_gates

                _quality_gates.assert_can_finalize(row)
                artifacts = [item for item in row.get("artifacts", []) if item.get("valid", True)]
                if not artifacts:
                    raise WorkflowError(
                        "尚无已回传的报告产物，不能正式定稿", "artifacts_required", 409
                    )
                # Verify files on disk and lock their sha256 digests.
                run_root = self.catalog.run_path(run_id)
                outputs_dir = (run_root / "outputs").resolve()
                locked = []
                for art in artifacts:
                    fpath = (outputs_dir / art["name"]).resolve()
                    if not fpath.is_file() or not fpath.is_relative_to(outputs_dir):
                        raise WorkflowError(f"产物文件丢失：{art['name']}", "artifact_missing", 409)
                    digest = _sha256_bytes(fpath.read_bytes())
                    if row.get("editor") and art.get("sha256") != digest:
                        raise WorkflowError(
                            "送审后文件已变化，请复核", "report_revision_conflict", 409
                        )
                    art["sha256"] = digest
                    locked.append(
                        {"name": art["name"], "sha256": digest, "size": fpath.stat().st_size}
                    )
                ts = time.time()
                if row.get("editor"):
                    row["editor"]["reviews"].append(review)
                else:
                    if row.get("data_status") != "blocked_data":
                        row["data_status"] = "passed"
                    row["quality_status"] = "passed"
                row.update(
                    status="completed",
                    finalization_status="finalized",
                    review_notes=clean_notes,
                    reviewed_at=ts,
                    external_finalization_binding={"finalized_at": ts, "artifacts": locked},
                    updated_at=ts,
                )
                self.catalog._save()
                approved = copy.deepcopy(row)
                log.info(
                    "report_workflow_external_run_finalized", run_id=run_id, workflow_id=workflow_id
                )
                return {"run": self.runtime.public_run(approved), "redispatched": None}

            # Reject path
            if row.get("editor"):
                row["editor"]["reviews"].append(review)
            ts = time.time()
            row.update(
                status="revision_requested",
                quality_status="incomplete",
                finalization_status="rejected",
                review_notes=clean_notes,
                reviewed_at=ts,
                updated_at=ts,
            )
            self.catalog._save()
            rejected = copy.deepcopy(row)

        redispatched = None
        if redispatch:
            redispatched = self.create_dispatched_run(
                workflow_id,
                trigger="revision",
                period_label=period_label,
                revision_of=run_id,
                revision_notes=clean_notes or "审阅退回，请修订后重新回传。",
                auto_claim=False,
            )
        log.info(
            "report_workflow_external_run_rejected",
            run_id=run_id,
            workflow_id=workflow_id,
            redispatch=redispatch,
        )
        return {"run": self.runtime.public_run(rejected), "redispatched": redispatched}

    def quick_create_workflow(
        self,
        *,
        workflow_id: str,
        name: str,
        description: str = "",
        institute_group: str = "",
        skill_ids: list[str] | None = None,
        datahub_tools: list[str] | None = None,
        instructions: str = "",
        blocks: list[dict[str, Any]] | None = None,
        steps: list[dict[str, Any]] | None = None,
        delivery_formats: list[str] | None = None,
        schedule: dict[str, Any] | None = None,
        publish: bool = True,
        manager=None,
    ) -> dict[str, Any]:
        """Create a fixed report workflow draft, optionally configure schedule & publish v1."""
        clean_formats = [str(f).lower() for f in (delivery_formats or ["html", "md"])]
        clean_blocks = blocks or [
            {
                "id": "exec_summary",
                "title": "核心结论与要点",
                "kind": "narrative",
                "required": True,
                "source_refs": [],
            },
            {
                "id": "data_review",
                "title": "核心数据复盘与表格",
                "kind": "table",
                "required": True,
                "source_refs": [],
            },
            {
                "id": "outlook_risks",
                "title": "下期展望与风险提示",
                "kind": "narrative",
                "required": True,
                "source_refs": [],
            },
        ]
        manifest_body = {
            "schema_version": 1,
            "workflow_id": workflow_id,
            "name": name,
            "description": description,
            "version": 1,
            "execution_mode": "external_harness",
            "institute_group": institute_group,
            "skill_ids": list(skill_ids or []),
            "datahub_tools": list(datahub_tools or []),
            "instructions": instructions,
            "providers": [],
            "resources": [],
            "workbook_policies": [],
            "excluded_workbooks": [],
            "blocks": clean_blocks,
            "minimum_subagents": 0,
            "delivery": {
                "formats": clean_formats,
                "required_artifacts": [],
                "primary_workbook": None,
                "block_on_data_failure": True,
            },
            "schedule": {"kind": "manual", "enabled": False, "timezone": "Asia/Shanghai"},
        }
        validated = ReportWorkflowManifest.model_validate(manifest_body)
        assert manager is not None
        manager.create_draft(json.loads(validated.model_dump_json()))
        clean_steps = _sanitize_custom_steps(steps)
        if clean_steps:
            manager.update_draft(workflow_id, workflow={"steps": clean_steps})
        if publish:
            ver = manager.create_version(workflow_id)
            manager.publish(workflow_id, int(ver["version"]))
        if schedule:
            sched_payload = dict(schedule)
            sched_payload.setdefault("dispatch_mode", "mcp_pull")
            self.runtime.put_schedule(workflow_id, sched_payload)
        return manager.detail(workflow_id)
