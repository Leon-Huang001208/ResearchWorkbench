"""Read-only Pre-Live Readiness Evaluator & Monthly Observation Audit Pack Generator.

Evaluates any RSI draft snapshot against acceptance gates A03-A20:
1. source_authenticity (A03): non-sample real PDF source + version bound
2. data_coverage (A06/A07): monthly store coverage completeness without blocking gaps
3. reproduction_verified (A08/A09): zero-lookahead M3 reproduction pass for current version
4. independent_review (A10/A11): independent reviewer approval without conflict or expiry
5. account_backtest (A12/A13): M5 account & PIT vehicle backtest eligibility pass
6. simulation_observation (A15/A16): M6 freeze terms & monthly paper-live observation progress
7. revision_isolation (A18): stale/superseded prior-version records cleanly isolated
8. improvement_isolation (A20): unapproved improvements never alter frozen params; adopted ones require re-review

Strict invariants:
- Pure Python stdlib + logging.getLogger(__name__), zero new third-party dependencies.
- 100% read-only: never mutates draft, ledger, simulation, or store state.
- Fail-closed: any blocked gate or active global kill-switch yields overall_status="blocked".
- Strict owner tenant isolation on store-backed evaluation.
"""

from __future__ import annotations

import logging
import math
import re
from datetime import UTC, datetime
from typing import Any

from ..research_drafts import ResearchDrafts
from ..store import StoreError
from . import controls as rsi_controls
from . import simulation as rsi_simulation
from .service import Research

log = logging.getLogger(__name__)

DISCLAIMER_TEXT = "仅供研究与模拟观察核对，不构成投资建议或自动实盘下单授权"

_SAMPLE_SOURCE_IDS = frozenset({"dividend-sample", "rsi-sample"})
_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_LOOKAHEAD_TOKENS = ("前视", "未来", "lookahead", "after_cutoff", "future")
_VALID_VEHICLE_KINDS = frozenset({"etf", "stock", "fund"})
_PROGRESS_REMINDER_COMPLETED = "已记录模拟进度"
_PROGRESS_REMINDER_BLOCKED = "连续观察尚未完成或存在缺期"
_OVERALL_LABELS = {
    "ready_for_live_review": "可进入实盘前评审",
    "observing": "模拟观察中",
    "blocked": "存在阻断项",
}
_GATE_STATUS_LABELS = {
    "pass": "通过",
    "observing": "观察中",
    "blocked": "阻断",
}
_RUN_STATE_LABELS = {
    "running": "运行中",
    "paused": "已暂停",
    "stopped": "已停止",
    "ended": "已结束",
    "missing": "未启动",
    "unknown": "状态未知",
}


def _validate_min_months(value: Any) -> int:
    if type(value) is not int or not (1 <= value <= 60):
        raise StoreError("最小模拟观察月数必须为 1 至 60 之间的整数", "invalid_prelive_params", 422)
    return value


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            parsed = datetime.fromisoformat(f"{text}T00:00:00+00:00")
        else:
            parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.utcoffset() is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _is_finite_positive(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) > 0
    )


def _as_non_neg_int(value: Any) -> int | None:
    if type(value) is int and value >= 0:
        return value
    return None


def _month_key_from_str(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    candidate = raw.strip()[:7]
    if _PERIOD_RE.fullmatch(candidate):
        return candidate
    return None


def _next_month_key(period: str) -> str:
    year = int(period[:4])
    month = int(period[5:7])
    idx = year * 12 + (month - 1) + 1
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def _consecutive_month_streak(months: set[str]) -> int:
    if not months:
        return 0
    ordered = sorted(months)
    streak = 1
    for i in range(len(ordered) - 1, 0, -1):
        if _next_month_key(ordered[i - 1]) == ordered[i]:
            streak += 1
        else:
            break
    return streak


def _normalize_controls(
    snapshot: dict[str, Any], controls: dict[str, Any] | None, draft_id: str
) -> dict[str, Any]:
    raw = controls if isinstance(controls, dict) else snapshot.get("controls")
    if not isinstance(raw, dict):
        return {
            "research_paused": False,
            "simulation_paused": False,
            "global_research_paused": False,
            "global_simulation_paused": False,
            "stop_at": None,
            "reason": "",
        }

    global_block = raw.get("global") if isinstance(raw.get("global"), dict) else None
    projects_block = raw.get("projects") if isinstance(raw.get("projects"), dict) else {}
    project_block = projects_block.get(draft_id) if isinstance(projects_block, dict) else None
    if not isinstance(project_block, dict):
        project_block = {}

    if global_block is not None:
        global_research = bool(global_block.get("research_paused"))
        global_sim = bool(global_block.get("simulation_paused"))
        research_paused = bool(
            raw.get("research_paused") or global_research or project_block.get("research_paused")
        )
        simulation_paused = bool(
            raw.get("simulation_paused") or global_sim or project_block.get("simulation_paused")
        )
        stop_candidates = [
            s
            for s in (
                raw.get("stop_at"),
                global_block.get("stop_at"),
                project_block.get("stop_at"),
            )
            if isinstance(s, str) and s.strip()
        ]
        stop_at = max(stop_candidates) if stop_candidates else None
        reason = str(
            raw.get("reason") or global_block.get("reason") or project_block.get("reason") or ""
        ).strip()
    else:
        research_paused = bool(raw.get("research_paused"))
        simulation_paused = bool(raw.get("simulation_paused"))
        global_research = research_paused
        global_sim = simulation_paused
        stop_at = (
            raw.get("stop_at")
            if isinstance(raw.get("stop_at"), str) and raw.get("stop_at").strip()
            else None
        )
        reason = str(raw.get("reason") or "").strip()

    return {
        "research_paused": research_paused,
        "simulation_paused": simulation_paused,
        "global_research_paused": global_research,
        "global_simulation_paused": global_sim,
        "stop_at": stop_at,
        "reason": reason,
    }


def _gate(
    gate_id: str,
    acceptance_id: str,
    title: str,
    status: str,
    summary: str,
    next_action: str,
    evidence_ids: list[str] | None = None,
) -> dict[str, Any]:
    deduped_evidence = list(
        dict.fromkeys(e for e in (evidence_ids or []) if isinstance(e, str) and e)
    )
    return {
        "id": gate_id,
        "acceptance_id": acceptance_id,
        "title": title,
        "status": status,
        "summary": summary,
        "next_action": next_action,
        "evidence_ids": deduped_evidence,
    }


def _extract_source_info(
    snapshot: dict[str, Any],
    draft_meta: dict[str, Any] | None,
    usable_records: list[dict[str, Any]],
) -> tuple[str | None, str | None, bool, str | None]:
    """Return (source_id, version, is_sample, title)."""
    source_id: str | None = None
    version: str | None = None
    is_sample = snapshot.get("mode") == "sample"
    title: str | None = None

    for container in (draft_meta, snapshot):
        if not isinstance(container, dict):
            continue
        src = container.get("source")
        if isinstance(src, dict):
            if src.get("sample") is True:
                is_sample = True
            if not source_id and isinstance(src.get("source_id"), str) and src["source_id"].strip():
                source_id = src["source_id"].strip()
            if not version and isinstance(src.get("version"), str) and src["version"].strip():
                version = src["version"].strip()
            if not title and isinstance(src.get("title"), str) and src["title"].strip():
                title = src["title"].strip()

    for row in reversed(usable_records):
        res = row.get("result")
        if not isinstance(res, dict):
            continue
        action = row.get("action")
        if action in ("verify", "extract"):
            if not source_id and isinstance(res.get("source_id"), str) and res["source_id"].strip():
                source_id = res["source_id"].strip()
            if not version and isinstance(res.get("version"), str) and res["version"].strip():
                version = res["version"].strip()
        elif action == "reproduce":
            src = res.get("source")
            if isinstance(src, dict):
                if (
                    not source_id
                    and isinstance(src.get("source_id"), str)
                    and src["source_id"].strip()
                ):
                    source_id = src["source_id"].strip()
                if not version and isinstance(src.get("version"), str) and src["version"].strip():
                    version = src["version"].strip()

    if source_id in _SAMPLE_SOURCE_IDS:
        is_sample = True
    return source_id, version, is_sample, title


def _select_active_simulation_run(
    current_records: list[dict[str, Any]],
    superseded_ids: set[str],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Return (start_record, ordered_run_records) for the active or latest simulation run."""
    runs: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for row in current_records:
        action = row.get("action")
        res = row.get("result")
        if not isinstance(res, dict):
            continue
        if action == "start":
            rid = row.get("id")
            if isinstance(rid, str) and rid:
                runs[rid] = [row]
                order.append(rid)
        elif action in ("event", "reconcile", "resume"):
            rid = res.get("start_id")
            if isinstance(rid, str) and rid in runs:
                runs[rid].append(row)

    if not order:
        return None, []

    usable_order = [rid for rid in order if rid not in superseded_ids]
    candidates = usable_order if usable_order else order

    active_id = next(
        (
            rid
            for rid in reversed(candidates)
            if (runs[rid][-1].get("result") or {}).get("state") != "ended"
        ),
        None,
    )
    chosen_id = active_id or candidates[-1]
    history = runs[chosen_id]
    return history[0], history


def _select_current_reproduction(
    usable_records: list[dict[str, Any]],
    active_run_start: dict[str, Any] | None,
) -> dict[str, Any] | None:
    repros = [r for r in usable_records if r.get("action") == "reproduce"]
    if not repros:
        return None
    if active_run_start is not None:
        bound_ver = (active_run_start.get("result") or {}).get("version")
        if isinstance(bound_ver, str) and bound_ver:
            matched = next((r for r in reversed(repros) if r.get("id") == bound_ver), None)
            if matched is not None:
                return matched
    complete_repros = [r for r in repros if (r.get("result") or {}).get("status") == "complete"]
    return complete_repros[-1] if complete_repros else repros[-1]


def _evaluate_source_authenticity(
    snapshot: dict[str, Any],
    draft_meta: dict[str, Any] | None,
    usable_records: list[dict[str, Any]],
) -> dict[str, Any]:
    if "reason" in snapshot:
        reason = str(snapshot.get("reason") or "source_denied")
        return _gate(
            "source_authenticity",
            "A03",
            "真实研报源件核验",
            "blocked",
            f"原件访问受限（{reason}），无法核实真实研报来源。",
            "恢复原件访问授权并重新绑定有效研报版本。",
            [],
        )

    source_id, source_version, is_sample, title = _extract_source_info(
        snapshot, draft_meta, usable_records
    )
    verify_rows = [r for r in usable_records if r.get("action") == "verify"]
    extract_rows = [r for r in usable_records if r.get("action") == "extract"]
    evidence_ids = [r["id"] for r in verify_rows[-1:] if isinstance(r.get("id"), str)]
    if not evidence_ids:
        evidence_ids = [r["id"] for r in extract_rows[-1:] if isinstance(r.get("id"), str)]
    if not evidence_ids and source_id and source_version:
        evidence_ids = [f"{source_id}@{source_version}"]

    if is_sample or snapshot.get("mode") != "real":
        mode_desc = str(snapshot.get("mode") or "unknown")
        return _gate(
            "source_authenticity",
            "A03",
            "真实研报源件核验",
            "blocked",
            f"当前项目处于非真实样本模式（mode={mode_desc}），禁止用演示材料进入实盘前评审。",
            "上传或导入真实研报 PDF 原件并重新建立研究项目。",
            evidence_ids,
        )

    if not source_id or not source_version:
        return _gate(
            "source_authenticity",
            "A03",
            "真实研报源件核验",
            "blocked",
            "缺少已绑定的真实研报原件标识（source_id）或版本（version）。",
            "绑定真实研报原件与版本后再执行证据提取与核验。",
            evidence_ids,
        )

    if verify_rows:
        latest_verify = verify_rows[-1].get("result") or {}
        if latest_verify.get("status") != "complete":
            return _gate(
                "source_authenticity",
                "A03",
                "真实研报源件核验",
                "blocked",
                f"原件 {source_id}（v{source_version}）的 M1 核验尚未全部确认（status={latest_verify.get('status') or 'unknown'}）。",
                "完成全部关键规则条目的人工原文核验确认。",
                evidence_ids,
            )
    elif extract_rows and not any(
        r.get("action") in ("check_data", "reproduce") for r in usable_records
    ):
        return _gate(
            "source_authenticity",
            "A03",
            "真实研报源件核验",
            "blocked",
            f"原件 {source_id}（v{source_version}）已提取证据，但尚未提交人工核验确认。",
            "在 M1 阶段逐条核验并确认关键策略规则。",
            evidence_ids,
        )

    label = f"{title}（{source_id}@{source_version}）" if title else f"{source_id}@{source_version}"
    return _gate(
        "source_authenticity",
        "A03",
        "真实研报源件核验",
        "pass",
        f"已绑定真实非样例研报源件：{label}。",
        "保持原件版本冻结，若更换研报版本须另建新世代。",
        evidence_ids,
    )


def _evaluate_data_coverage(
    usable_records: list[dict[str, Any]],
    coverage_summary: dict[str, Any] | None,
) -> dict[str, Any]:
    cov_rows = [r for r in usable_records if r.get("action") == "check_data"]
    latest_cov = cov_rows[-1] if cov_rows else None
    evidence_ids = (
        [latest_cov["id"]] if latest_cov and isinstance(latest_cov.get("id"), str) else []
    )

    if latest_cov is None and not isinstance(coverage_summary, dict):
        return _gate(
            "data_coverage",
            "A06/A07",
            "月度数据覆盖与时点完整性",
            "blocked",
            "尚未执行 M2 月度数据覆盖核验，缺少可验证的月频时点快照。",
            "执行 M2 数据覆盖核验，确认全部必需字段月频完整且无未确认事后修订。",
            [],
        )

    # Check external coverage_summary first for explicit blocking issues
    summary_missing_fields: list[str] = []
    summary_status: str | None = None
    if isinstance(coverage_summary, dict):
        if coverage_summary.get("available") is False:
            return _gate(
                "data_coverage",
                "A06/A07",
                "月度数据覆盖与时点完整性",
                "blocked",
                "月度数据仓库当前不可用，无法核验历史覆盖。",
                "检查本地月度数据仓库与 DataHub 绑定状态后重试。",
                evidence_ids,
            )
        raw_mf = coverage_summary.get("missing_fields")
        if isinstance(raw_mf, list):
            summary_missing_fields = [str(x) for x in raw_mf if x]
        raw_st = coverage_summary.get("status")
        if isinstance(raw_st, str) and raw_st.strip():
            summary_status = raw_st.strip()

    if latest_cov is not None:
        res = latest_cov.get("result") or {}
        cov_status = str(res.get("status") or "blocked")
        fields = res.get("fields") if isinstance(res.get("fields"), list) else []
        gaps = res.get("gaps") if isinstance(res.get("gaps"), list) else []

        blocking_fields: list[str] = []
        pending_only_fields: list[str] = []
        unverified_post_hoc: list[str] = []
        total_expected = 0
        total_available = 0

        for field_row in fields:
            if not isinstance(field_row, dict):
                continue
            fname = str(field_row.get("field") or "unknown")
            expected = _as_non_neg_int(field_row.get("expected")) or 0
            available = _as_non_neg_int(field_row.get("available")) or 0
            missing = _as_non_neg_int(field_row.get("missing"))
            if missing is None:
                missing = max(0, expected - available)
            total_expected += expected
            total_available += available

            points = field_row.get("points") if isinstance(field_row.get("points"), list) else []
            for pt in points:
                if (
                    isinstance(pt, dict)
                    and pt.get("post_hoc_export_unverified") is True
                    and pt.get("post_hoc_acknowledged") is not True
                ):
                    unverified_post_hoc.append(fname)
                    break

            if missing > 0:
                reasons = field_row.get("missing_reasons")
                reason_keys = set(reasons.keys()) if isinstance(reasons, dict) else set()
                if reason_keys and reason_keys <= {"incomplete_period", "pending"}:
                    pending_only_fields.append(f"{fname}(待结期{missing})")
                else:
                    blocking_fields.append(f"{fname}(缺{missing}期)")

        if unverified_post_hoc:
            return _gate(
                "data_coverage",
                "A06/A07",
                "月度数据覆盖与时点完整性",
                "blocked",
                f"字段 {', '.join(sorted(set(unverified_post_hoc)))} 存在未确认的历史事后导出风险（post_hoc_export_unverified）。",
                "补齐原始时点历史版本或在管理员授权中显式确认修订风险后重验。",
                evidence_ids,
            )

        if summary_missing_fields or summary_status == "blocked":
            detail = (
                f"缺失字段：{', '.join(summary_missing_fields)}"
                if summary_missing_fields
                else "数据覆盖汇总存在阻断项"
            )
            return _gate(
                "data_coverage",
                "A06/A07",
                "月度数据覆盖与时点完整性",
                "blocked",
                f"月度数据覆盖不完整（{detail}）。",
                "补齐缺失字段的月频数据并重新运行 M2 数据核验。",
                evidence_ids,
            )

        if cov_status == "blocked" or blocking_fields:
            detail = "、".join(blocking_fields) if blocking_fields else f"status={cov_status}"
            return _gate(
                "data_coverage",
                "A06/A07",
                "月度数据覆盖与时点完整性",
                "blocked",
                f"月度覆盖存在阻断缺口：{detail}。",
                "补齐同口径月度事实与当期可见凭据，并另存新核验记录。",
                evidence_ids,
            )

        if cov_status == "partial" and pending_only_fields and not blocking_fields:
            return _gate(
                "data_coverage",
                "A06/A07",
                "月度数据覆盖与时点完整性",
                "observing",
                f"存在尚未完结的观察期字段：{'、'.join(pending_only_fields)}（已就绪 {total_available}/{total_expected} 点）。",
                "待月末结算数据入库后重新核验月度覆盖。",
                evidence_ids,
            )

        if cov_status != "complete" or gaps:
            return _gate(
                "data_coverage",
                "A06/A07",
                "月度数据覆盖与时点完整性",
                "blocked",
                f"数据核验未达完整状态（status={cov_status}，缺口 {len(gaps)} 项）。",
                "处理全部 M2 数据缺口并生成完整核验快照。",
                evidence_ids,
            )

        if summary_status in ("observing", "pending", "partial"):
            return _gate(
                "data_coverage",
                "A06/A07",
                "月度数据覆盖与时点完整性",
                "observing",
                "历史 M2 核验完整，但当期月度数据仓库仍在等待增量更新。",
                "等待当月完整行情与指标入库后复核覆盖摘要。",
                evidence_ids,
            )

        period_span = (
            f"{res.get('start_month')} 至 {res.get('end_month')}"
            if res.get("start_month") and res.get("end_month")
            else "完整窗口"
        )
        return _gate(
            "data_coverage",
            "A06/A07",
            "月度数据覆盖与时点完整性",
            "pass",
            f"月度数据核验完整（{len(fields)} 个字段，{total_available}/{total_expected} 点就绪，窗口 {period_span}）。",
            "前向模拟期间继续保持月末实时采集（realtime_captured）口径。",
            evidence_ids,
        )

    # Fallback: only coverage_summary provided without check_data record
    if summary_missing_fields or summary_status == "blocked":
        detail = (
            f"缺失字段：{', '.join(summary_missing_fields)}"
            if summary_missing_fields
            else "覆盖汇总阻断"
        )
        return _gate(
            "data_coverage",
            "A06/A07",
            "月度数据覆盖与时点完整性",
            "blocked",
            f"数据覆盖汇总未通过（{detail}）。",
            "补齐缺失字段并在项目内执行 M2 数据覆盖核验。",
            [],
        )
    if summary_status in ("observing", "pending", "partial"):
        return _gate(
            "data_coverage",
            "A06/A07",
            "月度数据覆盖与时点完整性",
            "observing",
            "月度数据覆盖摘要处于观察/待补齐状态，尚未落盘完整 M2 核验记录。",
            "补齐最新月度数据并执行 M2 覆盖核验。",
            [],
        )
    if summary_status == "complete" and not summary_missing_fields:
        return _gate(
            "data_coverage",
            "A06/A07",
            "月度数据覆盖与时点完整性",
            "pass",
            "月度数据覆盖摘要完整且无阻断缺失字段。",
            "建议保留 M2 覆盖核验记录以备后续审计回溯。",
            [],
        )
    return _gate(
        "data_coverage",
        "A06/A07",
        "月度数据覆盖与时点完整性",
        "observing",
        "已检测到月度数据摘要，但尚未在当前草稿中执行正式 M2 核验。",
        "在当前草稿中运行 check_data 生成不可变数据覆盖快照。",
        [],
    )


def _detect_lookahead_issues(repro_result: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    explicit_warnings = repro_result.get("lookahead_warnings")
    if isinstance(explicit_warnings, list) and explicit_warnings:
        issues.extend(str(w) for w in explicit_warnings if w)
    if repro_result.get("lookahead_detected") is True:
        issues.append("检测到前视偏差标记（lookahead_detected=True）")

    for gap_item in repro_result.get("gaps") or []:
        if not isinstance(gap_item, dict):
            continue
        blob = " ".join(
            str(gap_item.get(k) or "") for k in ("blocked", "impact", "completed")
        ).lower()
        if any(tok in blob for tok in _LOOKAHEAD_TOKENS):
            issues.append(str(gap_item.get("blocked") or "存在前视/截断时间警告"))

    periods = repro_result.get("periods")
    if isinstance(periods, list):
        for pt in periods:
            if not isinstance(pt, dict):
                continue
            eff = pt.get("effective")
            if isinstance(eff, str) and eff and eff != "next_tradable_time":
                issues.append(f"决策期 {pt.get('period') or '?'} 生效时点非次一可交易时点（{eff}）")
                break
    return issues


def _evaluate_reproduction(
    current_repro: dict[str, Any] | None,
) -> dict[str, Any]:
    if current_repro is None:
        return _gate(
            "reproduction_verified",
            "A08/A09",
            "零前视策略复现验证",
            "blocked",
            "当前版本尚无可用的 M3 策略复现记录。",
            "基于已核验数据快照运行 M3 零前视策略复现。",
            [],
        )

    rid = str(current_repro.get("id") or "")
    evidence_ids = [rid] if rid else []
    res = current_repro.get("result") or {}
    status = str(res.get("status") or "blocked")
    periods = res.get("periods") if isinstance(res.get("periods"), list) else []
    lookahead_issues = _detect_lookahead_issues(res)

    if status != "complete":
        return _gate(
            "reproduction_verified",
            "A08/A09",
            "零前视策略复现验证",
            "blocked",
            f"策略复现未通过（status={status}）。",
            "排查复现缺口与策略参数配置，重新生成完整 M3 复现版本。",
            evidence_ids,
        )

    if lookahead_issues:
        return _gate(
            "reproduction_verified",
            "A08/A09",
            "零前视策略复现验证",
            "blocked",
            f"存在零前视校验警告：{lookahead_issues[0]}。",
            "消除全部前视或未来数据引用并重新复现。",
            evidence_ids,
        )

    if not periods:
        return _gate(
            "reproduction_verified",
            "A08/A09",
            "零前视策略复现验证",
            "blocked",
            "策略复现缺少有效月度决策序列（periods 为空）。",
            "检查策略模板与月度数据窗口，确保输出连续决策序列。",
            evidence_ids,
        )

    template_name = str(
        res.get("strategy_label") or res.get("strategy_template") or res.get("rule") or "策略"
    )
    return _gate(
        "reproduction_verified",
        "A08/A09",
        "零前视策略复现验证",
        "pass",
        f"M3 复现通过（{template_name}，{len(periods)} 个决策期，零前视警告）。",
        "冻结该复现版本 ID 供独立复核与账户回测引用。",
        evidence_ids,
    )


def _evaluate_independent_review(
    usable_records: list[dict[str, Any]],
    current_repro: dict[str, Any] | None,
    now_utc: datetime,
) -> dict[str, Any]:
    reviews = [r for r in usable_records if r.get("action") == "review"]
    decides = [r for r in usable_records if r.get("action") == "decide"]
    assignments = {
        r["id"]: r
        for r in usable_records
        if r.get("action") == "assign_review" and isinstance(r.get("id"), str)
    }

    target_run_id = str(current_repro["id"]) if current_repro and current_repro.get("id") else None
    author = str(current_repro.get("actor") or "") if current_repro else ""

    if target_run_id:
        matching_reviews = [
            r
            for r in reviews
            if (r.get("result") or {}).get("run_id") == target_run_id
            or (r.get("result") or {}).get("version") == target_run_id
        ]
    else:
        matching_reviews = reviews

    if not matching_reviews:
        stale_note = (
            f"（存在 {len(reviews)} 条其他版本复核记录，但不匹配当前版本 {target_run_id}）"
            if reviews and target_run_id
            else ""
        )
        return _gate(
            "independent_review",
            "A10/A11",
            "独立复核与研究批准",
            "blocked",
            f"当前版本尚无有效的独立复核意见{stale_note}。",
            "委派未参与实验的独立复核人完成反例检查并提交通过意见。",
            [],
        )

    latest_review = matching_reviews[-1]
    rev_id = str(latest_review.get("id") or "")
    rev_res = latest_review.get("result") or {}
    evidence_ids = [rev_id] if rev_id else []

    reviewer = str(latest_review.get("actor") or rev_res.get("reviewer") or "").strip()
    if not reviewer:
        return _gate(
            "independent_review",
            "A10/A11",
            "独立复核与研究批准",
            "blocked",
            "复核记录缺少独立复核人身份标识。",
            "通过独立复核委派入口重新提交复核意见。",
            evidence_ids,
        )

    if author and reviewer == author:
        return _gate(
            "independent_review",
            "A10/A11",
            "独立复核与研究批准",
            "blocked",
            f"存在利益冲突：复核人（{reviewer}）与策略复现作者相同。",
            "更换未参与开发与调参的独立复核人重新复核。",
            evidence_ids,
        )

    if rev_res.get("independent") is False or bool(rev_res.get("overlapping_attempts")):
        return _gate(
            "independent_review",
            "A10/A11",
            "独立复核与研究批准",
            "blocked",
            "独立性核查未通过：样本与开发/调参期重叠或独立标记为否。",
            "重新冻结未参与调参的独立留出样本并由独立复核人重验。",
            evidence_ids,
        )

    conclusion = str(rev_res.get("conclusion") or "")
    if rev_res.get("status") != "complete" or conclusion != "pass":
        return _gate(
            "independent_review",
            "A10/A11",
            "独立复核与研究批准",
            "blocked",
            f"独立复核结论未通过（status={rev_res.get('status') or 'unknown'}，conclusion={conclusion or 'none'}）。",
            "针对复核反例整改策略，形成新版本后重新独立复核。",
            evidence_ids,
        )

    # Check matching owner decision (if present)
    matching_decides = [
        d
        for d in decides
        if (d.get("result") or {}).get("review_id") == rev_id
        or (target_run_id and (d.get("result") or {}).get("run_id") == target_run_id)
    ]
    latest_decide = matching_decides[-1] if matching_decides else None
    if latest_decide is not None:
        dec_id = str(latest_decide.get("id") or "")
        if dec_id:
            evidence_ids.append(dec_id)
        dec_res = latest_decide.get("result") or {}
        if dec_res.get("status") != "complete" or dec_res.get("decision") != "approve":
            return _gate(
                "independent_review",
                "A10/A11",
                "独立复核与研究批准",
                "blocked",
                f"研究决定未批准进入下一阶段（decision={dec_res.get('decision') or 'none'}）。",
                "项目所有人核对独立复核意见并记录正式批准决定。",
                evidence_ids,
            )

    # Check approval/review expiry
    rev_expires = _parse_iso_utc(rev_res.get("expires_at"))
    if rev_expires is not None and rev_expires <= now_utc:
        return _gate(
            "independent_review",
            "A10/A11",
            "独立复核与研究批准",
            "blocked",
            f"独立复核批准已于 {rev_res.get('expires_at')} 过期。",
            "重新发起独立复核委派并取得有效期内批准。",
            evidence_ids,
        )

    assignment_id = rev_res.get("assignment_id")
    if isinstance(assignment_id, str) and assignment_id in assignments:
        assign_row = assignments[assignment_id]
        assign_exp = _parse_iso_utc((assign_row.get("result") or {}).get("expires_at"))
        rev_created = _parse_iso_utc(latest_review.get("created_at"))
        if assign_exp is not None:
            if rev_created is not None and rev_created > assign_exp:
                return _gate(
                    "independent_review",
                    "A10/A11",
                    "独立复核与研究批准",
                    "blocked",
                    "复核意见提交时间晚于委派有效期，批准无效。",
                    "重新签发有效期内复核委派并重做独立复核。",
                    evidence_ids,
                )
            if latest_decide is None and assign_exp <= now_utc:
                return _gate(
                    "independent_review",
                    "A10/A11",
                    "独立复核与研究批准",
                    "blocked",
                    f"复核委派已于 {(assign_row.get('result') or {}).get('expires_at')} 过期且尚未形成研究批准。",
                    "延长或重新签发独立复核委派并完成研究批准。",
                    evidence_ids,
                )

    decide_note = "，且已记录研究批准决定" if latest_decide is not None else ""
    return _gate(
        "independent_review",
        "A10/A11",
        "独立复核与研究批准",
        "pass",
        f"独立复核人 {reviewer} 已出具通过意见（无冲突、有效期内{decide_note}）。",
        "保留复核反例与独立性记录备查。",
        evidence_ids,
    )


def _evaluate_account_backtest(
    usable_records: list[dict[str, Any]],
    current_repro: dict[str, Any] | None,
) -> dict[str, Any]:
    backtests = [r for r in usable_records if r.get("action") == "backtest"]
    target_run_id = str(current_repro["id"]) if current_repro and current_repro.get("id") else None

    if target_run_id:
        matching = [
            r
            for r in backtests
            if not (r.get("result") or {}).get("version")
            or (r.get("result") or {}).get("version") == target_run_id
        ]
    else:
        matching = backtests

    if not matching:
        return _gate(
            "account_backtest",
            "A12/A13",
            "实盘载体与账户回测校验",
            "blocked",
            "当前版本尚无可用的 M5 账户与实盘载体回测记录。",
            "绑定可交易 ETF/股票载体与模拟资金账户，完成 M5 历史回测。",
            [],
        )

    latest_bt = matching[-1]
    bt_id = str(latest_bt.get("id") or "")
    evidence_ids = [bt_id] if bt_id else []
    res = latest_bt.get("result") or {}
    status = str(res.get("status") or "blocked")
    gaps = res.get("gaps") if isinstance(res.get("gaps"), list) else []

    if status != "complete" or gaps:
        first_gap = ""
        if gaps and isinstance(gaps[0], dict):
            first_gap = str(gaps[0].get("blocked") or "")
        detail = f"：{first_gap}" if first_gap else f"（status={status}）"
        return _gate(
            "account_backtest",
            "A12/A13",
            "实盘载体与账户回测校验",
            "blocked",
            f"账户回测未完全通过{detail}。",
            "补齐可交易载体日历、成交与指数收益证据并重跑 M5 回测。",
            evidence_ids,
        )

    vehicle = res.get("vehicle")
    account = res.get("account")
    if not isinstance(vehicle, dict) or not str(vehicle.get("symbol") or "").strip():
        return _gate(
            "account_backtest",
            "A12/A13",
            "实盘载体与账户回测校验",
            "blocked",
            "回测缺少有效的可交易载体元数据（vehicle.symbol）。",
            "绑定合格的可交易 ETF/基金/股票载体并重新回测。",
            evidence_ids,
        )

    v_kind = vehicle.get("kind")
    if v_kind is not None and v_kind not in _VALID_VEHICLE_KINDS:
        return _gate(
            "account_backtest",
            "A12/A13",
            "实盘载体与账户回测校验",
            "blocked",
            f"回测载体类型不可交易（kind={v_kind}）。",
            "替换为合格的 ETF、股票或基金载体后重新回测。",
            evidence_ids,
        )

    if vehicle.get("eligible") is False:
        return _gate(
            "account_backtest",
            "A12/A13",
            "实盘载体与账户回测校验",
            "blocked",
            f"回测载体 {vehicle.get('symbol')} 当前标记为无交易资格（eligible=False）。",
            "核查载体上市/可交易资格或切换合格载体后重跑 M5 回测。",
            evidence_ids,
        )

    if account is None or (isinstance(account, dict) and not str(account.get("id") or "").strip()):
        return _gate(
            "account_backtest",
            "A12/A13",
            "实盘载体与账户回测校验",
            "blocked",
            "回测缺少已核验的模拟资金账户绑定。",
            "指定资金账户并补齐账户回测证明后重试。",
            evidence_ids,
        )

    acct_id = account["id"] if isinstance(account, dict) else str(account)
    symbol = str(vehicle["symbol"])
    kind_label = str(v_kind or "etf").upper()
    pit_note = "（PIT 载体已核验）" if vehicle.get("pit_verified") or res.get("pit_source") else ""
    return _gate(
        "account_backtest",
        "A12/A13",
        "实盘载体与账户回测校验",
        "pass",
        f"M5 回测通过：载体 {symbol}（{kind_label}），账户 {acct_id}{pit_note}。",
        "基于此回测记录冻结 M6 模拟观察条款。",
        evidence_ids,
    )


def _is_benign_progress_gap(gap_item: Any, run_state: str) -> bool:
    if not isinstance(gap_item, dict):
        return False
    return (
        run_state == "running"
        and gap_item.get("completed") == _PROGRESS_REMINDER_COMPLETED
        and gap_item.get("blocked") == _PROGRESS_REMINDER_BLOCKED
    )


def _evaluate_simulation_observation(
    current_records: list[dict[str, Any]],
    usable_records: list[dict[str, Any]],
    superseded_ids: set[str],
    active_run_start: dict[str, Any] | None,
    run_history: list[dict[str, Any]],
    ctrl: dict[str, Any],
    min_observation_months: int,
    now_utc: datetime,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None, bool]:
    """Return (gate, observation_progress, freeze_snapshot, kill_switch_active)."""
    # Determine whether global/project kill-switch is actively blocking this simulation
    stop_at = ctrl.get("stop_at")
    stop_dt = _parse_iso_utc(stop_at)
    resumed_after_stop = False
    if stop_dt is not None and run_history:
        for row in run_history:
            if row.get("action") in ("start", "resume"):
                row_dt = _parse_iso_utc(row.get("created_at"))
                row_res = row.get("result") or {}
                if (
                    row_dt is not None
                    and row_dt > stop_dt
                    and row_res.get("status") == "complete"
                    and row_res.get("state") == "running"
                ):
                    resumed_after_stop = True

    kill_switch_active = bool(
        ctrl.get("research_paused")
        or ctrl.get("global_research_paused")
        or (ctrl.get("simulation_paused") and not resumed_after_stop)
        or (ctrl.get("global_simulation_paused") and not resumed_after_stop)
    )

    if active_run_start is None or not run_history:
        freeze_rows = [r for r in usable_records if r.get("action") == "freeze"]
        freeze_snapshot = None
        if freeze_rows:
            fres = freeze_rows[-1].get("result") or {}
            freeze_snapshot = {
                "run_id": None,
                "freeze_id": freeze_rows[-1].get("id"),
                "account": fres.get("account"),
                "version": fres.get("version"),
                "vehicle": fres.get("vehicle"),
                "duration_days": fres.get("duration"),
                "required_events": fres.get("required_events") or [],
                "limits": fres.get("limits") or {},
                "started_at": None,
                "expires_at": None,
                "state": fres.get("state") or "frozen",
            }
        obs_progress = {
            "run_id": None,
            "status": "stopped" if kill_switch_active else "missing",
            "elapsed_months": 0,
            "target_months": min_observation_months,
            "reconciled_count": 0,
            "reconciled_streak": 0,
            "pending_count": 0,
            "unreconciled_gaps": 0,
            "next_rebalance_action": (
                "全局/项目暂停开关已触发，须解除暂停并重新冻结审批"
                if kill_switch_active
                else "尚未启动 M6 模拟运行，请先冻结条款并取得独立模拟审批"
            ),
        }
        reason_text = (
            "全局/项目急停开关处于激活状态，且尚未启动有效模拟观察。"
            if kill_switch_active
            else "尚无已启动的 M6 纸面模拟观察运行记录。"
        )
        gate = _gate(
            "simulation_observation",
            "A15/A16",
            "模拟盘冻结条款与月度连续观察",
            "blocked",
            reason_text,
            "完成冻结条款（freeze）、独立模拟审批（approve）并启动模拟运行（start）。",
            [freeze_rows[-1]["id"]] if freeze_rows else [],
        )
        return gate, obs_progress, freeze_snapshot, kill_switch_active

    run_id = str(active_run_start["id"])
    latest_row = run_history[-1]
    latest_res = latest_row.get("result") or {}
    start_res = active_run_start.get("result") or {}
    evidence_ids = [run_id]
    if latest_row.get("id") and latest_row["id"] != run_id:
        evidence_ids.append(str(latest_row["id"]))

    # Build freeze_snapshot from start_res / latest_res
    freeze_terms_ok = (
        bool(start_res.get("account"))
        and bool(start_res.get("version"))
        and isinstance(start_res.get("duration"), int)
        and not isinstance(start_res.get("duration"), bool)
        and start_res["duration"] >= 1
        and isinstance(start_res.get("required_events"), list)
        and len(start_res["required_events"]) > 0
        and isinstance(start_res.get("limits"), dict)
        and _is_finite_positive(start_res["limits"].get("max_order_value"))
    )

    freeze_snapshot = {
        "run_id": run_id,
        "account": start_res.get("account"),
        "version": start_res.get("version"),
        "vehicle": start_res.get("vehicle"),
        "duration_days": start_res.get("duration"),
        "required_events": list(start_res.get("required_events") or []),
        "limits": (
            dict(start_res.get("limits") or {}) if isinstance(start_res.get("limits"), dict) else {}
        ),
        "started_at": start_res.get("started_at") or active_run_start.get("created_at"),
        "expires_at": latest_res.get("expires_at") or start_res.get("expires_at"),
        "state": latest_res.get("state") or "unknown",
    }

    raw_state = str(latest_res.get("state") or "unknown")
    if kill_switch_active:
        effective_status = "stopped" if ctrl.get("research_paused") else "paused"
    else:
        effective_status = raw_state

    # Count distinct reconciled months and observed signal months
    reconciled_months: set[str] = set()
    signal_months: set[str] = set()
    credential_interrupted = False
    failed_reconcile_count = 0

    for row in run_history:
        r_res = row.get("result") or {}
        if r_res.get("status") == "blocked" and not r_res.get("signal_window"):
            credential_interrupted = True

        event = r_res.get("event") if isinstance(r_res.get("event"), dict) else None
        if event and event.get("kind") == "signal" and r_res.get("status") == "complete":
            sig = r_res.get("signal") if isinstance(r_res.get("signal"), dict) else {}
            m_key = (
                _month_key_from_str(sig.get("period"))
                or _month_key_from_str(sig.get("observation_month"))
                or _month_key_from_str(row.get("created_at"))
            )
            if m_key:
                signal_months.add(m_key)

        if row.get("action") == "reconcile":
            diffs = r_res.get("differences") if isinstance(r_res.get("differences"), dict) else {}
            pend = r_res.get("pending") if isinstance(r_res.get("pending"), list) else []
            if r_res.get("reconciled") is True and not diffs and not pend:
                sig = r_res.get("signal") if isinstance(r_res.get("signal"), dict) else {}
                m_key = (
                    _month_key_from_str(r_res.get("reconcile_period"))
                    or _month_key_from_str(r_res.get("period"))
                    or _month_key_from_str(sig.get("period"))
                    or _month_key_from_str(row.get("created_at"))
                )
                if m_key:
                    reconciled_months.add(m_key)
            else:
                failed_reconcile_count += 1

    # Compute elapsed_months conservatively without inflating reconciled_count
    explicit_elapsed = _as_non_neg_int(latest_res.get("elapsed_months"))
    elapsed_days = _as_non_neg_int(latest_res.get("elapsed_days"))
    days_months = (elapsed_days // 30) if elapsed_days is not None else 0

    span_months = 0
    started_dt = _parse_iso_utc(freeze_snapshot["started_at"])
    end_ref_dt = _parse_iso_utc(latest_res.get("ended_at") or latest_row.get("created_at"))
    if started_dt is not None and end_ref_dt is not None and end_ref_dt >= started_dt:
        span_months = (end_ref_dt - started_dt).days // 30

    elapsed_months = max(
        explicit_elapsed or 0,
        len(signal_months),
        len(reconciled_months),
        days_months,
        span_months,
    )

    if reconciled_months:
        reconciled_count = len(reconciled_months)
        reconciled_streak = _consecutive_month_streak(reconciled_months)
    else:
        explicit_rec = _as_non_neg_int(latest_res.get("reconciled_months"))
        if explicit_rec is None:
            explicit_rec = _as_non_neg_int(latest_res.get("reconciled_count"))
        if explicit_rec is not None:
            reconciled_count = explicit_rec
            reconciled_streak = _as_non_neg_int(latest_res.get("reconciled_streak")) or explicit_rec
        elif (
            latest_res.get("reconciled") is True
            and latest_res.get("observation_complete") is True
            and elapsed_months > 0
        ):
            reconciled_count = elapsed_months
            reconciled_streak = elapsed_months
        else:
            reconciled_count = 0
            reconciled_streak = 0

    pending_list = latest_res.get("pending") if isinstance(latest_res.get("pending"), list) else []
    pending_count = len(pending_list)

    # Compute unreconciled gaps accurately (excluding benign in-progress reminder)
    unreconciled_gaps = 0
    explicit_gaps_count = _as_non_neg_int(latest_res.get("unreconciled_gaps"))
    if explicit_gaps_count is not None:
        unreconciled_gaps += explicit_gaps_count
    elif isinstance(latest_res.get("unreconciled_gaps"), list):
        unreconciled_gaps += len(latest_res["unreconciled_gaps"])

    differences = latest_res.get("differences")
    if isinstance(differences, dict) and differences:
        unreconciled_gaps += len(differences)

    if credential_interrupted:
        unreconciled_gaps += 1

    raw_gaps = latest_res.get("gaps") if isinstance(latest_res.get("gaps"), list) else []
    for g in raw_gaps:
        if _is_benign_progress_gap(g, raw_state):
            continue
        unreconciled_gaps += 1

    if (
        latest_row.get("action") == "reconcile"
        and latest_res.get("reconciled") is not True
        and unreconciled_gaps == 0
    ):
        unreconciled_gaps += 1

    missing_periods = (
        latest_res.get("missing_periods")
        if isinstance(latest_res.get("missing_periods"), list)
        else []
    )
    if missing_periods and raw_state == "ended":
        unreconciled_gaps += len(missing_periods)

    # Check expiry & invalidation
    expires_dt = _parse_iso_utc(freeze_snapshot["expires_at"])
    is_expired = expires_dt is not None and expires_dt <= now_utc
    is_invalidated = bool(latest_res.get("invalidated")) or (run_id in superseded_ids)

    # Next rebalance advisory (read-only reuse of simulation.build_rebalance_advisory)
    advisory = rsi_simulation.build_rebalance_advisory(
        current_records, start_id=run_id, as_of=now_utc
    )
    if kill_switch_active:
        next_rebalance_action = "暂停/急停中，需先解除停止并重新对账"
    elif advisory.get("has_run"):
        action_label = str(advisory.get("action_label") or "等待月末信号")
        next_date = str(advisory.get("next_signal_date") or "")
        next_rebalance_action = (
            f"{action_label}（下次月末 {next_date}）" if next_date else action_label
        )
    else:
        next_rebalance_action = "等待月末信号"

    obs_progress = {
        "run_id": run_id,
        "status": effective_status,
        "elapsed_months": elapsed_months,
        "target_months": min_observation_months,
        "reconciled_count": reconciled_count,
        "reconciled_streak": reconciled_streak,
        "pending_count": pending_count,
        "unreconciled_gaps": unreconciled_gaps,
        "next_rebalance_action": next_rebalance_action,
    }

    # Gate decision (strictly fail-closed)
    if kill_switch_active:
        reason = ctrl.get("reason") or "已触发全局/项目急停开关"
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "blocked",
                f"风控急停激活（{reason}），模拟观察已阻断（已对账 {reconciled_count}/{min_observation_months} 月）。",
                "核查停止原因、完成停止后对账并单独恢复模拟运行。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            True,
        )

    if not freeze_terms_ok:
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "blocked",
                "模拟运行缺少完整冻结条款（账户、策略版本、观察天数、必经事件或单笔限额缺失）。",
                "补齐全部冻结条款并重新审批启动新模拟运行。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            False,
        )

    if is_invalidated or is_expired:
        detail = "模拟审批已过期" if is_expired else "模拟运行已失效或被取代"
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "blocked",
                f"{detail}，仅可善后对账与结束，不能通过实盘前观察门禁。",
                "核清在途与账单后结束本次运行，重新冻结并申请新模拟审批。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            False,
        )

    if effective_status in ("paused", "stopped"):
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "blocked",
                f"模拟运行当前处于{_RUN_STATE_LABELS.get(effective_status, effective_status)}状态（已对账 {reconciled_count}/{min_observation_months} 月，在途 {pending_count} 笔）。",
                "完成最新对账核清差异后恢复模拟运行，或结束并重开观察期。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            False,
        )

    if unreconciled_gaps > 0:
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "blocked",
                f"存在 {unreconciled_gaps} 项未核清对账差异或观察缺口（在途 {pending_count} 笔，已对账 {reconciled_count}/{min_observation_months} 月）。",
                "逐项核对账单差异、补齐缺失凭据/事件并重新提交对账。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            False,
        )

    if effective_status == "ended":
        ended_clean = (
            reconciled_count >= min_observation_months
            and pending_count == 0
            and latest_res.get("reconciled") is True
            and (
                latest_res.get("observation_complete") is True
                or (
                    latest_res.get("ended_from") == "running"
                    and not missing_periods
                    and not (latest_res.get("missing_events") or [])
                )
            )
        )
        if ended_clean:
            return (
                _gate(
                    "simulation_observation",
                    "A15/A16",
                    "模拟盘冻结条款与月度连续观察",
                    "pass",
                    f"模拟观察期已完整结束：连续对账 {reconciled_count}/{min_observation_months} 月，零差异、零在途。",
                    "归档月度审计包，进入实盘前人工评审。",
                    evidence_ids,
                ),
                obs_progress,
                freeze_snapshot,
                False,
            )
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "blocked",
                f"模拟运行已提前结束或未满观察目标（已对账 {reconciled_count}/{min_observation_months} 月，在途 {pending_count} 笔）。",
                "重新冻结条款并申请新模拟审批，补足完整连续观察月数。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            False,
        )

    if effective_status != "running":
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "blocked",
                f"模拟运行状态异常（state={effective_status}）。",
                "核查模拟运行流水状态并确认账单一致。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            False,
        )

    # Running cleanly with zero unreconciled gaps
    if reconciled_count >= min_observation_months:
        if pending_count > 0 or latest_res.get("reconciled") is False:
            return (
                _gate(
                    "simulation_observation",
                    "A15/A16",
                    "模拟盘冻结条款与月度连续观察",
                    "blocked",
                    f"已达 {reconciled_count}/{min_observation_months} 月观察门槛，但仍有 {pending_count} 笔在途委托或最新期未对账。",
                    "核清全部在途回执并完成最新对账后即可通过本门禁。",
                    evidence_ids,
                ),
                obs_progress,
                freeze_snapshot,
                False,
            )
        return (
            _gate(
                "simulation_observation",
                "A15/A16",
                "模拟盘冻结条款与月度连续观察",
                "pass",
                f"模拟盘运行正常且已连续对账 {reconciled_count}/{min_observation_months} 月（连续 {reconciled_streak} 月），零差异、零在途。",
                "导出月度审计包并提交实盘前人工评审。",
                evidence_ids,
            ),
            obs_progress,
            freeze_snapshot,
            False,
        )

    remaining = max(0, min_observation_months - reconciled_count)
    pending_suffix = f"，当前在途 {pending_count} 笔" if pending_count > 0 else ""
    return (
        _gate(
            "simulation_observation",
            "A15/A16",
            "模拟盘冻结条款与月度连续观察",
            "observing",
            f"模拟盘持续观察中：已历经 {elapsed_months} 月、完成对账 {reconciled_count}/{min_observation_months} 月（还需 {remaining} 个对账月{pending_suffix}）。",
            f"按月生成信号、登记成交/结算回执并逐期对账；{next_rebalance_action}。",
            evidence_ids,
        ),
        obs_progress,
        freeze_snapshot,
        False,
    )


def _evaluate_revision_isolation(
    all_records: list[dict[str, Any]],
    current_records: list[dict[str, Any]],
    usable_records: list[dict[str, Any]],
    superseded_ids: set[str],
    isolated_count: int,
) -> dict[str, Any]:
    prior_gen_ids = {
        r["id"] for r in all_records if r.get("current") is False and isinstance(r.get("id"), str)
    }
    stale_pool = prior_gen_ids | superseded_ids

    polluting_ids: list[str] = []
    reasons: list[str] = []

    # 1. Multiple distinct generations claiming current=True simultaneously
    current_gens = {r["generation"] for r in usable_records if type(r.get("generation")) is int}
    if len(current_gens) > 1:
        reasons.append(f"当前可用记录混杂多个世代（{sorted(current_gens)}）")
        polluting_ids.extend(str(r["id"]) for r in usable_records if isinstance(r.get("id"), str))

    # 2. Usable current record referencing prior-generation or superseded inputs / foreign keys
    ref_keys = (
        "extract_id",
        "coverage_id",
        "assignment_id",
        "run_id",
        "review_id",
        "decision_id",
        "backtest_id",
        "freeze_id",
        "approval_id",
        "start_id",
        "version",
    )
    for row in usable_records:
        rid = str(row.get("id") or "")
        action = str(row.get("action") or "")
        if action in ("correct", "verify"):
            # `correct` legitimately points to the superseded check_data record it invalidated;
            # `verify` chains to its prior verify record which is superseded by itself.
            continue
        inputs = [i for i in (row.get("inputs") or []) if isinstance(i, str)]
        leaked_inputs = [i for i in inputs if i in stale_pool]
        res = row.get("result") if isinstance(row.get("result"), dict) else {}
        leaked_refs = [
            f"{k}={res[k]}"
            for k in ref_keys
            if isinstance(res.get(k), str) and res[k] in stale_pool
        ]
        if leaked_inputs or leaked_refs:
            if rid:
                polluting_ids.append(rid)
            detail = ", ".join(leaked_inputs + leaked_refs)
            reasons.append(f"{action}({rid}) 引用了历史世代或已失效记录（{detail}）")

    # 3. Any `correct` record whose `affected` entries were not marked superseded
    for row in current_records:
        if row.get("action") != "correct":
            continue
        res = row.get("result") if isinstance(row.get("result"), dict) else {}
        affected = [a for a in (res.get("affected") or []) if isinstance(a, str)]
        unisolated = [
            a
            for a in affected
            if a not in superseded_ids and any(u.get("id") == a for u in usable_records)
        ]
        if unisolated:
            polluting_ids.extend(unisolated)
            reasons.append(
                f"更正记录 {row.get('id')} 影响条目未完全隔离（{', '.join(unisolated)}）"
            )

    if reasons:
        return _gate(
            "revision_isolation",
            "A18",
            "跨版本与失效记录隔离",
            "blocked",
            f"检测到跨版本/失效记录污染：{reasons[0]}。",
            "基于当前最新世代重新生成受影响的下游复现、复核、回测与模拟记录。",
            polluting_ids[:10],
        )

    superseded_in_current = sum(
        1 for r in current_records if isinstance(r.get("id"), str) and r["id"] in superseded_ids
    )
    if prior_gen_ids or superseded_in_current or isolated_count > 0:
        summary = (
            f"跨版本隔离正常：已安全隔离 {len(prior_gen_ids)} 条历史世代记录、"
            f"{superseded_in_current} 条当前世代失效记录与 {isolated_count} 条策略隔离记录，未污染当前版本。"
        )
    else:
        summary = "当前版本世代纯净，无历史世代或失效记录污染。"
    return _gate(
        "revision_isolation",
        "A18",
        "跨版本与失效记录隔离",
        "pass",
        summary,
        "后续修订原件或更正历史数据时，保持新旧世代严格隔离。",
        [],
    )


def _evaluate_improvement_isolation(
    usable_records: list[dict[str, Any]],
    active_run_start: dict[str, Any] | None,
    run_history: list[dict[str, Any]],
) -> dict[str, Any]:
    improve_rows = [r for r in usable_records if r.get("action") == "improve"]
    correct_rows = [r for r in usable_records if r.get("action") == "correct"]
    evidence_ids = [
        str(r["id"]) for r in (*improve_rows, *correct_rows) if isinstance(r.get("id"), str)
    ]

    # Check historical counterfactual corrections remain isolated
    for crow in correct_rows:
        cres = crow.get("result") or {}
        if cres.get("isolated") is False or cres.get("approved") is True:
            return _gate(
                "improvement_isolation",
                "A20",
                "复盘改进隔离与重验门禁",
                "blocked",
                f"历史数据更正记录 {crow.get('id')} 破坏了隔离标记（isolated/approved 异常）。",
                "禁止直接覆盖原始时点快照，须保持反事实更正隔离并重新核验。",
                [str(crow.get("id") or "")],
            )

    if not improve_rows:
        return _gate(
            "improvement_isolation",
            "A20",
            "复盘改进隔离与重验门禁",
            "pass",
            "当前无待审或未隔离的复盘改进提案，冻结模拟参数保持原样。",
            "后续提出策略改进时，须经配对对照与新版本独立复核后方可重新冻结。",
            evidence_ids,
        )

    # Verify frozen simulation terms did not mutate mid-run compared to start record
    active_run_version = None
    if active_run_start is not None:
        start_res = active_run_start.get("result") or {}
        active_run_version = start_res.get("version")
        start_limits = start_res.get("limits")
        start_duration = start_res.get("duration")
        start_req = start_res.get("required_events")
        for row in run_history[1:]:
            r_res = row.get("result") or {}
            if (
                (r_res.get("version") is not None and r_res.get("version") != active_run_version)
                or (r_res.get("limits") is not None and r_res.get("limits") != start_limits)
                or (r_res.get("duration") is not None and r_res.get("duration") != start_duration)
                or (
                    r_res.get("required_events") is not None
                    and r_res.get("required_events") != start_req
                )
            ):
                return _gate(
                    "improvement_isolation",
                    "A20",
                    "复盘改进隔离与重验门禁",
                    "blocked",
                    f"运行期模拟记录 {row.get('id')} 偏离了原始冻结条款（版本/限额/观察期被改动）。",
                    "立即停止当前运行并核查参数篡改，按新版本重新冻结审批。",
                    [str(row.get("id") or ""), *evidence_ids],
                )

    approved_runs = {
        (r.get("result") or {}).get("run_id")
        for r in usable_records
        if r.get("action") == "decide"
        and (r.get("result") or {}).get("status") == "complete"
        and (r.get("result") or {}).get("decision") == "approve"
    }
    reviewed_pass_runs = {
        (r.get("result") or {}).get("run_id")
        for r in usable_records
        if r.get("action") == "review"
        and (r.get("result") or {}).get("status") == "complete"
        and (r.get("result") or {}).get("conclusion") == "pass"
        and (r.get("result") or {}).get("independent") is not False
    }

    adopted_count = 0
    unapproved_count = 0
    for row in improve_rows:
        iid = str(row.get("id") or "")
        ires = row.get("result") or {}
        decision = ires.get("decision")
        activated = bool(ires.get("activated"))
        requires_revalidation = ires.get("requires_revalidation", True)
        control = ires.get("control") if isinstance(ires.get("control"), dict) else {}
        candidate_id = control.get("candidate_id") or ires.get("candidate_id")

        if activated:
            return _gate(
                "improvement_isolation",
                "A20",
                "复盘改进隔离与重验门禁",
                "blocked",
                f"改进提案 {iid} 被标记为直接生效（activated=True），违反模拟期冻结隔离原则。",
                "撤销直接激活，将改进候选作为新版本重新走完整独立复核与回测流程。",
                [iid],
            )

        if decision != "adopt" or ires.get("status") != "complete":
            unapproved_count += 1
            if (
                isinstance(candidate_id, str)
                and candidate_id
                and active_run_version == candidate_id
            ):
                return _gate(
                    "improvement_isolation",
                    "A20",
                    "复盘改进隔离与重验门禁",
                    "blocked",
                    f"未批准的改进候选（{candidate_id}）已污染当前运行中的冻结模拟版本。",
                    "结束当前模拟运行，恢复至经批准的基线版本或对候选完成全流程审批。",
                    [iid],
                )
        else:
            adopted_count += 1
            if requires_revalidation is False:
                return _gate(
                    "improvement_isolation",
                    "A20",
                    "复盘改进隔离与重验门禁",
                    "blocked",
                    f"已采纳改进提案 {iid} 未要求新版本重验（requires_revalidation=False）。",
                    "所有采纳的改进方案必须作为新版本重新执行独立复核与研究批准。",
                    [iid],
                )
            if (
                isinstance(candidate_id, str)
                and candidate_id
                and not (candidate_id in reviewed_pass_runs and candidate_id in approved_runs)
            ):
                return _gate(
                    "improvement_isolation",
                    "A20",
                    "复盘改进隔离与重验门禁",
                    "blocked",
                    f"已采纳改进候选（{candidate_id}）尚未完成新版本独立复核与研究批准，禁止跳过重验直接生效。",
                    "对改进候选版本完成独立复核通过（review）与正式研究批准（decide=approve），再重新回测冻结。",
                    [iid],
                )

    return _gate(
        "improvement_isolation",
        "A20",
        "复盘改进隔离与重验门禁",
        "pass",
        f"改进隔离合规：{unapproved_count} 项未批准提案未影响冻结模拟参数，{adopted_count} 项已采纳改进均满足新版本重验要求。",
        "继续确保任何新提案均与现役冻结模拟运行隔离。",
        evidence_ids,
    )


def evaluate_prelive_readiness(
    snapshot: dict[str, Any],
    *,
    controls: dict[str, Any] | None = None,
    coverage_summary: dict[str, Any] | None = None,
    min_observation_months: int = 3,
    draft_meta: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate an RSI snapshot deterministically against A03-A20 pre-live gates (read-only)."""
    target_months = _validate_min_months(min_observation_months)
    if not isinstance(snapshot, dict):
        raise StoreError("无效的研究快照", "invalid_snapshot", 422)

    resolved_now = (
        now_utc.astimezone(UTC)
        if isinstance(now_utc, datetime) and now_utc.tzinfo is not None
        else (now_utc.replace(tzinfo=UTC) if isinstance(now_utc, datetime) else datetime.now(UTC))
    )
    draft_id = str(
        snapshot.get("draft_id") or snapshot.get("id") or (draft_meta or {}).get("id") or ""
    )
    all_records = [r for r in (snapshot.get("records") or []) if isinstance(r, dict)]
    superseded_ids = {
        str(i) for i in (snapshot.get("superseded") or []) if isinstance(i, str) and i
    }
    isolated_count = _as_non_neg_int(snapshot.get("isolated_count")) or 0
    current_records = [r for r in all_records if r.get("current") is not False]
    usable_records = [r for r in current_records if str(r.get("id") or "") not in superseded_ids]

    ctrl = _normalize_controls(snapshot, controls, draft_id)
    active_run_start, run_history = _select_active_simulation_run(current_records, superseded_ids)
    current_repro = _select_current_reproduction(usable_records, active_run_start)

    g1 = _evaluate_source_authenticity(snapshot, draft_meta, usable_records)
    g2 = _evaluate_data_coverage(usable_records, coverage_summary)
    g3 = _evaluate_reproduction(current_repro)
    g4 = _evaluate_independent_review(usable_records, current_repro, resolved_now)
    g5 = _evaluate_account_backtest(usable_records, current_repro)
    g6, observation_progress, _freeze_snapshot, kill_switch_active = (
        _evaluate_simulation_observation(
            current_records,
            usable_records,
            superseded_ids,
            active_run_start,
            run_history,
            ctrl,
            target_months,
            resolved_now,
        )
    )
    g7 = _evaluate_revision_isolation(
        all_records, current_records, usable_records, superseded_ids, isolated_count
    )
    g8 = _evaluate_improvement_isolation(usable_records, active_run_start, run_history)

    gates = [g1, g2, g3, g4, g5, g6, g7, g8]
    total_gates = len(gates)
    passed_count = sum(1 for g in gates if g["status"] == "pass")
    observing_count = sum(1 for g in gates if g["status"] == "observing")
    blocked_count = sum(1 for g in gates if g["status"] == "blocked")
    readiness_score_pct = round((passed_count / total_gates) * 100.0, 1)

    if blocked_count > 0 or kill_switch_active:
        overall_status = "blocked"
    elif observing_count > 0:
        overall_status = "observing"
    else:
        overall_status = "ready_for_live_review"

    blocking_reasons: list[str] = []
    if kill_switch_active:
        ctrl_reason = ctrl.get("reason") or "已触发全局/项目急停开关"
        blocking_reasons.append(f"风控急停激活：{ctrl_reason}")
    for gate in gates:
        if gate["status"] == "blocked":
            entry = f"[{gate['acceptance_id']}] {gate['title']}：{gate['summary']}"
            if entry not in blocking_reasons:
                blocking_reasons.append(entry)

    log.debug(
        "prelive_readiness_evaluated draft_id=%s overall_status=%s passed=%d observing=%d blocked=%d",
        draft_id,
        overall_status,
        passed_count,
        observing_count,
        blocked_count,
    )
    return {
        "overall_status": overall_status,
        "passed_count": passed_count,
        "observing_count": observing_count,
        "blocked_count": blocked_count,
        "total_gates": total_gates,
        "readiness_score_pct": readiness_score_pct,
        "observation_progress": observation_progress,
        "gates": gates,
        "blocking_reasons": blocking_reasons,
    }


def _escape_md_cell(text: Any) -> str:
    return str(text or "--").replace("|", "\\|").replace("\n", " ").strip() or "--"


def _render_audit_markdown(
    *,
    draft_id: str,
    version: str,
    mode: str,
    generated_at: str,
    title: str | None,
    report: dict[str, Any],
    freeze_snapshot: dict[str, Any] | None,
) -> str:
    overall_label = _OVERALL_LABELS.get(report["overall_status"], report["overall_status"])
    obs = report["observation_progress"]
    run_state_label = _RUN_STATE_LABELS.get(
        str(obs.get("status") or ""), str(obs.get("status") or "--")
    )

    lines: list[str] = [
        "# 实盘前模拟观察月度审计包（A03–A20）",
        "",
        f"- **研究项目**：`{draft_id or '--'}`" + (f"（{title}）" if title else ""),
        f"- **当前版本**：`{version or '--'}` | **模式**：`{mode}`",
        f"- **综合状态**：**{overall_label}**（通过 {report['passed_count']}/{report['total_gates']} 项 · 就绪度 {report['readiness_score_pct']}%）",
        f"- **生成时间（UTC）**：`{generated_at}`",
        "",
        "## 一、核心观察指标",
        "",
        "| 指标 | 数值 | 说明 |",
        "| --- | --- | --- |",
        f"| 通过门数 | {report['passed_count']} / {report['total_gates']} | 观察中 {report['observing_count']} · 阻断 {report['blocked_count']} |",
        f"| 模拟观察月数 | {obs['elapsed_months']} / {obs['target_months']} 个月 | 连续对账 {obs['reconciled_count']} 月（连贯 {obs.get('reconciled_streak', obs['reconciled_count'])} 月） |",
        f"| 待对账项 | {obs['pending_count']} | 未核清缺口 {obs['unreconciled_gaps']} 项 |",
        f"| 模拟运行状态 | {run_state_label} | 运行号 `{obs['run_id'] or '--'}` |",
        f"| 下次调仓动作 | {_escape_md_cell(obs['next_rebalance_action'])} | 月末复核纪律参考 |",
        "",
        "## 二、A03–A20 门禁逐项核验",
        "",
        "| 验收编号 | 门禁项 | 状态 | 核验摘要 | 下一步动作 | 证据编号 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    for gate in report["gates"]:
        st_label = _GATE_STATUS_LABELS.get(gate["status"], gate["status"])
        ev_text = (
            ", ".join(f"`{e}`" for e in gate["evidence_ids"]) if gate["evidence_ids"] else "--"
        )
        lines.append(
            f"| {_escape_md_cell(gate['acceptance_id'])} "
            f"| {_escape_md_cell(gate['title'])} "
            f"| {st_label} "
            f"| {_escape_md_cell(gate['summary'])} "
            f"| {_escape_md_cell(gate['next_action'])} "
            f"| {ev_text} |"
        )

    lines.extend(["", "## 三、冻结条款与月度对账快照", ""])
    if freeze_snapshot:
        veh = (
            freeze_snapshot.get("vehicle")
            if isinstance(freeze_snapshot.get("vehicle"), dict)
            else {}
        )
        limits = (
            freeze_snapshot.get("limits") if isinstance(freeze_snapshot.get("limits"), dict) else {}
        )
        req_events = freeze_snapshot.get("required_events") or []
        lines.extend(
            [
                f"- **模拟账户**：`{freeze_snapshot.get('account') or '--'}` | **交易载体**：`{veh.get('symbol') or '--'}`",
                f"- **绑定策略版本**：`{freeze_snapshot.get('version') or '--'}` | **观察天数**：`{freeze_snapshot.get('duration_days') or '--'}` 天",
                f"- **单笔限额上限**：`{limits.get('max_order_value') or '--'}` | **必经事件**：`{', '.join(str(x) for x in req_events) or '--'}`",
                f"- **启动时间**：`{freeze_snapshot.get('started_at') or '--'}` | **审批有效期至**：`{freeze_snapshot.get('expires_at') or '--'}`",
            ]
        )
    else:
        lines.append("- 尚未冻结模拟观察条款。")

    lines.extend(["", "## 四、阻断项与待办清单", ""])
    if report["blocking_reasons"]:
        for reason in report["blocking_reasons"]:
            lines.append(f"- [ ] {reason}")
    else:
        if report["overall_status"] == "ready_for_live_review":
            lines.append("- [x] 当前无阻断项，全部 A03–A20 门禁已通过，可提交实盘前人工评审。")
        else:
            lines.append("- [ ] 当前无阻断项，继续按月完成模拟观察与逐期对账。")

    lines.extend(["", "---", "", f"> **免责声明**：{DISCLAIMER_TEXT}", ""])
    return "\n".join(lines)


def build_prelive_audit_pack(
    snapshot: dict[str, Any],
    *,
    draft_meta: dict[str, Any] | None = None,
    controls: dict[str, Any] | None = None,
    coverage_summary: dict[str, Any] | None = None,
    min_observation_months: int = 3,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Evaluate readiness and build deterministic JSON + Markdown monthly audit pack (read-only)."""
    now_dt = _parse_iso_utc(generated_at) or datetime.now(UTC)
    resolved_generated_at = (
        generated_at.strip()
        if isinstance(generated_at, str) and generated_at.strip()
        else now_dt.isoformat(timespec="seconds")
    )

    report = evaluate_prelive_readiness(
        snapshot,
        controls=controls,
        coverage_summary=coverage_summary,
        min_observation_months=min_observation_months,
        draft_meta=draft_meta,
        now_utc=now_dt,
    )

    draft_id = str(
        snapshot.get("draft_id") or snapshot.get("id") or (draft_meta or {}).get("id") or ""
    )
    mode = str(
        snapshot.get("mode")
        or ("sample" if (draft_meta or {}).get("source", {}).get("sample") else "unknown")
    )
    all_records = [r for r in (snapshot.get("records") or []) if isinstance(r, dict)]
    superseded_ids = {
        str(i) for i in (snapshot.get("superseded") or []) if isinstance(i, str) and i
    }
    current_records = [r for r in all_records if r.get("current") is not False]
    usable_records = [r for r in current_records if str(r.get("id") or "") not in superseded_ids]

    active_run_start, run_history = _select_active_simulation_run(current_records, superseded_ids)
    current_repro = _select_current_reproduction(usable_records, active_run_start)
    source_id, source_version, _is_sample, title = _extract_source_info(
        snapshot, draft_meta, usable_records
    )

    resolved_version = (
        str(current_repro["id"])
        if current_repro and current_repro.get("id")
        else (
            str((active_run_start.get("result") or {}).get("version") or "")
            if active_run_start
            else ""
        )
        or (
            f"{source_id}@{source_version}"
            if source_id and source_version
            else source_version or ""
        )
    )

    freeze_snapshot: dict[str, Any] | None = None
    if active_run_start is not None and run_history:
        start_res = active_run_start.get("result") or {}
        latest_res = run_history[-1].get("result") or {}
        freeze_snapshot = {
            "run_id": active_run_start.get("id"),
            "account": start_res.get("account"),
            "version": start_res.get("version"),
            "vehicle": start_res.get("vehicle"),
            "duration_days": start_res.get("duration"),
            "required_events": list(start_res.get("required_events") or []),
            "limits": (
                dict(start_res.get("limits") or {})
                if isinstance(start_res.get("limits"), dict)
                else {}
            ),
            "started_at": start_res.get("started_at") or active_run_start.get("created_at"),
            "expires_at": latest_res.get("expires_at") or start_res.get("expires_at"),
            "state": latest_res.get("state") or "unknown",
        }
    else:
        freeze_rows = [r for r in usable_records if r.get("action") == "freeze"]
        if freeze_rows:
            fres = freeze_rows[-1].get("result") or {}
            freeze_snapshot = {
                "run_id": None,
                "freeze_id": freeze_rows[-1].get("id"),
                "account": fres.get("account"),
                "version": fres.get("version"),
                "vehicle": fres.get("vehicle"),
                "duration_days": fres.get("duration"),
                "required_events": list(fres.get("required_events") or []),
                "limits": (
                    dict(fres.get("limits") or {}) if isinstance(fres.get("limits"), dict) else {}
                ),
                "started_at": None,
                "expires_at": None,
                "state": fres.get("state") or "frozen",
            }

    json_pack = {
        "generated_at": resolved_generated_at,
        "draft_id": draft_id,
        "version": resolved_version,
        "mode": mode,
        "overall_status": report["overall_status"],
        "passed_count": report["passed_count"],
        "observing_count": report["observing_count"],
        "blocked_count": report["blocked_count"],
        "total_gates": report["total_gates"],
        "readiness_score_pct": report["readiness_score_pct"],
        "blocking_reasons": list(report["blocking_reasons"]),
        "gates": list(report["gates"]),
        "observation_progress": dict(report["observation_progress"]),
        "freeze_snapshot": freeze_snapshot,
        "disclaimer": DISCLAIMER_TEXT,
    }

    markdown = _render_audit_markdown(
        draft_id=draft_id,
        version=resolved_version,
        mode=mode,
        generated_at=resolved_generated_at,
        title=title,
        report=report,
        freeze_snapshot=freeze_snapshot,
    )

    return {
        "report": report,
        "json_pack": json_pack,
        "markdown": markdown,
    }


def evaluate_draft_prelive(
    store: Any,
    draft_id: str,
    *,
    owner: str,
    min_observation_months: int = 3,
    daily_host: Any = None,
) -> dict[str, Any]:
    """Load owner-scoped Research snapshot + controls (read-only, fail-closed) and build audit pack."""
    if not isinstance(owner, str) or not owner.strip():
        raise StoreError("未获有效账号身份", "auth_required", 403)
    if not isinstance(draft_id, str) or not draft_id.strip():
        raise StoreError("请指定研究项目标识", "draft_not_found", 404)
    target_months = _validate_min_months(min_observation_months)
    resolved_owner = owner.strip()
    resolved_draft_id = draft_id.strip()

    drafts = ResearchDrafts(store, resolved_owner)
    draft_meta = drafts.get(resolved_draft_id)
    research = Research(drafts, daily_host=daily_host)
    snapshot = research.view(resolved_draft_id)

    with store.write_lock:
        eff_controls = rsi_controls.effective(store, resolved_owner, resolved_draft_id)
        full_controls = rsi_controls.state(store, resolved_owner)

    combined_controls = {
        **eff_controls,
        "global": full_controls.get("global", {}),
        "projects": full_controls.get("projects", {}),
    }

    log.info(
        "evaluate_draft_prelive owner=%s draft_id=%s min_months=%d",
        resolved_owner,
        resolved_draft_id,
        target_months,
    )
    return build_prelive_audit_pack(
        snapshot,
        draft_meta=draft_meta,
        controls=combined_controls,
        min_observation_months=target_months,
    )
