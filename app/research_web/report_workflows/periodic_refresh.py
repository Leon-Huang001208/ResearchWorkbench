"""Phase 3: 3-route periodic data refresh engine (Mac-native DataHub/PIT, Excel upload, honest Wind probe)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import sqlite3
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..datahub import pit_facade
from . import collaboration_acl, correction_impact, production_control
from .models import WorkflowError

log = get_logger(__name__)

RefreshRouteId = Literal["datahub_pit", "excel_upload", "wind_excel"]

_SNAPSHOT_FILENAME = "datahub-refresh-snapshot.json"

_REGIME_LABELS: dict[str, str] = {
    "bull_main_wave": "主升浪（牛市）",
    "bubble_overheat": "泡沫过热",
    "rebound_rotation": "反弹轮动",
    "range_chop": "震荡整理",
    "sideways_rotation": "箱体轮动",
    "bear_defensive": "熊市防御",
    "bull": "牛市",
    "range": "震荡",
    "bear": "熊市防御",
}

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:bearer|token|api[_-]?key|secret|password|passwd|cookie|authorization)\s*[:=]\s*[^\s,;\"']+"
    ),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)


class TriggerPeriodicRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route: RefreshRouteId = "datahub_pit"
    workbook: str = Field(default="", max_length=160)


def _manager_and_service(request: Request) -> tuple[Any, Any]:
    research = getattr(request.app.state, "research", None)
    manager = getattr(research, "report_workflows", None) if research is not None else None
    if manager is None:
        raise WorkflowError("报告工作流服务未就绪", "report_workflows_unavailable", 503)
    return manager, research


def _scrub(value: Any, *, max_len: int = 240) -> str:
    text = str(value or "").strip()
    for pat in _SECRET_PATTERNS:
        text = pat.sub("[REDACTED]", text)
    if max_len > 0 and len(text) > max_len:
        return text[:max_len].rstrip() + "…"
    return text


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {str(c["name"]) for c in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _probe_pit_lake() -> tuple[bool, Path | None, str]:
    """Read-only probe of WorkDisk PIT lake without importing research_engine."""
    try:
        root = pit_facade.select_root()
        db_path = root / pit_facade.DB
        if not db_path.is_file():
            return False, None, "PIT 湖数据库未挂载或尚未初始化"
        with pit_facade.open_readonly(db_path) as conn:
            conn.execute("SELECT 1").fetchone()
        return True, db_path, ""
    except (pit_facade.LakeDenied, sqlite3.Error, OSError, ValueError) as exc:
        log.debug("report_periodic_refresh_pit_unavailable", error_type=type(exc).__name__)
        return False, None, "外接 PIT 湖当前未挂载或不可读，已自动降级"


def _probe_market_cache(service: Any) -> tuple[bool, dict[str, Any]]:
    """Read-only probe of cached market overview (zero external network fetches)."""
    market_svc = getattr(service, "market", None)
    if market_svc is None or not hasattr(market_svc, "overview"):
        return False, {}
    try:
        overview = market_svc.overview()
        if not isinstance(overview, dict):
            return False, {}
        sections = overview.get("sections")
        if isinstance(sections, dict):
            ready = {
                k: v
                for k, v in sections.items()
                if isinstance(v, dict) and (v.get("rows") or v.get("summary") or v.get("items"))
            }
            if ready:
                return True, overview
        if overview.get("market_state"):
            return True, overview
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        log.debug("report_periodic_refresh_market_unavailable", error_type=type(exc).__name__)
    return False, {}


def _probe_wind_excel(service: Any = None) -> tuple[bool, str]:
    """Honest platform capability check for Wind Excel refresh — never fakes PASS."""
    override = getattr(service, "wind_excel_probe", None)
    if callable(override):
        try:
            res = override()
            if isinstance(res, tuple) and len(res) == 2:
                return bool(res[0]), str(res[1])
            if isinstance(res, bool):
                return res, "" if res else "Wind Excel 刷新环境不可用"
        except Exception as exc:  # noqa: BLE001
            log.debug("report_periodic_refresh_wind_probe_err", error_type=type(exc).__name__)

    plat = sys.platform
    if plat != "win32":
        host_label = "macOS" if plat == "darwin" else plat
        return (
            False,
            f"当前 {host_label} 宿主无 Wind Excel 刷新环境，请上传新期 .xlsx 底稿或在 Windows 真机执行回放",
        )
    has_wind = importlib.util.find_spec("WindPy") is not None
    if not has_wind:
        return (
            False,
            "当前 Windows 宿主未检测到 WindPy / Wind Excel 插件，请安装客户端或上传新期 .xlsx 底稿",
        )
    return True, "Windows 宿主已检测到 WindPy 环境，可执行受控回放"


def _workflow_workbook_requirements(manager, workflow_id: str) -> tuple[list[str], bool]:
    """Read-only inspection of workflow workbook_policies to detect Wind .xlsx requirements."""
    wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
    if not isinstance(wf_row, dict):
        return [], False
    cur_ver = wf_row.get("current_version")
    versions = wf_row.get("versions") if isinstance(wf_row.get("versions"), dict) else {}
    ver_entry = versions.get(str(cur_ver)) if cur_ver is not None else None
    manifest = (
        ver_entry.get("manifest")
        if isinstance(ver_entry, dict) and isinstance(ver_entry.get("manifest"), dict)
        else wf_row.get("draft_manifest")
    )
    if not isinstance(manifest, dict):
        return [], False
    policies = manifest.get("workbook_policies") or []
    expected: list[str] = []
    requires_wind = False
    for pol in policies:
        if not isinstance(pol, dict):
            continue
        wb_path = str(pol.get("workbook") or "").strip()
        if wb_path:
            wb_name = Path(wb_path).name
            if wb_name and wb_name not in expected:
                expected.append(wb_name)
        providers = pol.get("providers") or []
        for prov in providers:
            if isinstance(prov, dict):
                p_name = str(prov.get("provider") or "").lower()
                if p_name in {"wind_excel", "ifind_excel"} and prov.get("required", True):
                    requires_wind = True
            elif isinstance(prov, str) and prov.lower() in {"wind_excel", "ifind_excel"}:
                requires_wind = True
    return expected, requires_wind


def _build_workbook_blocker(
    manager,
    row: dict[str, Any],
    workbooks: list[str],
    *,
    wind_ok: bool,
    wind_reason: str,
) -> dict[str, Any]:
    """Structured missing-Wind-.xlsx blocker & drag-drop upload resume readiness."""
    workflow_id = str(row.get("workflow_id") or "")
    expected, requires_wind = _workflow_workbook_requirements(manager, workflow_id)

    missing_from_run: list[str] = []
    for item in row.get("missing") or []:
        text = str(item or "").strip()
        if text.lower().endswith(".xlsx"):
            name = Path(text).name
            if name not in missing_from_run:
                missing_from_run.append(name)
        elif ".xlsx" in text.lower():
            for match in re.findall(r"[^\s/\\:：,，;；()]+\.xlsx", text, flags=re.IGNORECASE):
                if match not in missing_from_run:
                    missing_from_run.append(match)

    for m_name in missing_from_run:
        if m_name not in expected:
            expected.append(m_name)

    attached_lower = {w.lower() for w in workbooks}
    missing_workbooks = [w for w in expected if w.lower() not in attached_lower]

    is_finalized = str(row.get("finalization_status") or "") == "finalized"
    is_cancelled = str(row.get("status") or "") == "cancelled"
    can_drag_drop_resume = not is_finalized and not is_cancelled

    status_blocked = str(row.get("status") or "") == "blocked_data" or (
        str(row.get("data_status") or "") == "blocked_data"
    )
    blocked = bool(
        can_drag_drop_resume
        and (
            bool(missing_workbooks)
            or (requires_wind and not wind_ok and not workbooks)
            or (status_blocked and not workbooks)
        )
    )

    if blocked:
        reason_code = "missing_wind_workbook"
        names_hint = (
            "、".join(missing_workbooks[:2]) if missing_workbooks else "最新 Wind .xlsx 底稿"
        )
        message = (
            f"缺少 Wind 底稿（{names_hint}），当前宿主无法自动刷新 Wind 公式；"
            "拖入 Windows 端刷好的 .xlsx 底稿校验通过后即可从卡点无缝续跑"
            if not wind_ok
            else f"缺少配套底稿（{names_hint}），拖入最新 .xlsx 底稿即可从卡点续跑"
        )
    else:
        reason_code = "ready"
        message = (
            f"配套底稿（{workbooks[0]}）已就绪，可继续出稿或执行智能更新"
            if workbooks
            else "当前期次无缺失 Wind 底稿卡点"
        )

    if is_finalized:
        resume_stage = "finalized"
    elif blocked:
        resume_stage = "data_refresh"
    elif str(row.get("status") or "") == "awaiting_review":
        resume_stage = "review"
    else:
        resume_stage = "draft_generation"

    return {
        "blocked": blocked,
        "reason_code": reason_code,
        "requires_wind_workbook": bool(requires_wind or missing_from_run),
        "host_wind_available": wind_ok,
        "host_wind_reason": wind_reason,
        "expected_workbooks": expected,
        "missing_workbooks": missing_workbooks,
        "attached_workbooks": workbooks,
        "can_drag_drop_resume": can_drag_drop_resume,
        "resume_ready": bool(can_drag_drop_resume and not blocked),
        "resume_stage": resume_stage,
        "accepted_extensions": [".xlsx"],
        "message": message,
    }


def _build_scheduled_auto_draft(manager, workflow_id: str) -> dict[str, Any]:
    """Default-OFF scheduled auto-draft config semantics with mandatory human confirm gate."""
    wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
    schedule = wf_row.get("schedule") if isinstance(wf_row.get("schedule"), dict) else {}
    raw_kind = str(schedule.get("kind") or "manual").strip().lower() or "manual"
    raw_enabled = bool(schedule.get("enabled", False))
    enabled = bool(raw_enabled and raw_kind != "manual")
    dispatch_mode = str(schedule.get("dispatch_mode") or "mcp_pull").strip() or "mcp_pull"

    return {
        "enabled": enabled,
        "default_enabled": False,
        "opt_in_required": True,
        "mode": "scheduled_auto_draft" if enabled else "manual_one_click",
        "schedule_kind": raw_kind,
        "dispatch_mode": dispatch_mode,
        "human_confirm_required_for_finalize": True,
        "human_confirm_required_for_delivery": True,
        "summary": (
            "已按需开启定时自动出草稿（仅生成待审草稿，最终定稿与外发必须经人工显式确认）"
            if enabled
            else "默认关闭（采用手动一键「生成新一期」，杜绝后台静默消耗 token；可按需在「流程与治理」中显式开启）"
        ),
    }


def _build_stage_progress(row: dict[str, Any], workbook_blocker: dict[str, Any]) -> dict[str, Any]:
    """Compact 4-stage topbar progress: 数据 -> 成稿 -> 审阅 -> 定稿."""
    is_finalized = str(row.get("finalization_status") or "") == "finalized"
    status = str(row.get("status") or "").lower()
    has_artifacts = bool(row.get("artifacts"))
    data_blocked = bool(workbook_blocker.get("blocked"))
    data_done = is_finalized or (
        not data_blocked
        and bool(row.get("periodic_refresh") or row.get("data_status") == "passed" or has_artifacts)
    )

    if is_finalized:
        current_stage = "finalize"
        states = ("completed", "completed", "completed", "completed")
    elif status == "awaiting_review":
        current_stage = "review"
        states = ("completed" if not data_blocked else "blocked", "completed", "active", "pending")
    elif data_blocked:
        current_stage = "data"
        states = ("blocked", "pending", "pending", "pending")
    elif has_artifacts or status in {"running", "completed", "revision_requested"}:
        current_stage = "draft"
        states = ("completed" if data_done else "active", "active", "pending", "pending")
    else:
        current_stage = "data"
        states = ("active", "pending", "pending", "pending")

    labels = (("data", "数据"), ("draft", "成稿"), ("review", "审阅"), ("finalize", "定稿"))
    return {
        "current_stage": current_stage,
        "stages": [
            {"id": sid, "label": slabel, "status": sstate}
            for (sid, slabel), sstate in zip(labels, states, strict=True)
        ],
    }


def _attached_workbooks(manager, row: dict[str, Any]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for art in row.get("artifacts") or []:
        if not isinstance(art, dict):
            continue
        aname = str(art.get("name") or "").strip()
        if aname.lower().endswith(".xlsx") and aname not in seen:
            seen.add(aname)
            names.append(aname)
    run_id = str(row.get("id") or "")
    if run_id:
        run_root = manager.catalog.run_path(run_id)
        for sub in ("outputs", "inputs"):
            sub_dir = run_root / sub
            if sub_dir.is_dir():
                for child in sorted(sub_dir.iterdir()):
                    if (
                        child.is_file()
                        and child.suffix.lower() == ".xlsx"
                        and child.name not in seen
                    ):
                        seen.add(child.name)
                        names.append(child.name)
    return names


def _build_automation_summary(manager, row: dict[str, Any], service: Any = None) -> dict[str, Any]:
    """Read-only summary of production_control triggers & correction window (zero new daemons)."""
    workflow_id = str(row.get("workflow_id") or "")
    data_dir = Path(manager.catalog.root).parent
    policy = production_control._policy_for(data_dir, workflow_id)
    conditions = [c for c in (policy.get("trigger_conditions") or []) if isinstance(c, dict)]
    trigger_labels = [
        str(c.get("label") or c.get("kind") or "").strip()
        for c in conditions
        if str(c.get("label") or c.get("kind") or "").strip()
    ]
    run_ctrl = (
        row.get("production_control") if isinstance(row.get("production_control"), dict) else {}
    )
    satisfied = set(run_ctrl.get("satisfied_condition_kinds") or [])
    required_kinds = [str(c.get("kind") or "") for c in conditions if c.get("required", True)]
    unmet_count = sum(1 for k in required_kinds if k and k not in satisfied) if satisfied else 0

    correction_active = False
    correction_reason = ""
    cscope = row.get("correction_scope")
    if isinstance(cscope, dict) and str(cscope.get("verdict") or "") in {"hit", "unknown"}:
        correction_active = True
        correction_reason = str(cscope.get("reason") or "存在待复核来源更正窗口")
    elif row.get("whole_report_review_required"):
        correction_active = True
        correction_reason = "存在整篇待复核的来源更正影响"

    if not correction_active and service is not None:
        store = getattr(service, "store", None)
        sdata = getattr(store, "data", None)
        if isinstance(sdata, dict):
            automations = sdata.get("automations")
            if isinstance(automations, dict):
                for auto in automations.values():
                    if not isinstance(auto, dict):
                        continue
                    cwin = auto.get("correction_window")
                    if isinstance(cwin, dict) and cwin.get("active"):
                        correction_active = True
                        correction_reason = _scrub(
                            cwin.get("reason") or "全站自动化更正窗口激活，暂停自动放行"
                        )
                        break

    if correction_active:
        dep_status = "blocked_correction_window"
    elif unmet_count > 0:
        dep_status = "waiting"
    else:
        dep_status = "ready"

    return {
        "combine_mode": str(policy.get("combine_mode") or "all"),
        "trigger_conditions_count": len(conditions),
        "trigger_labels": trigger_labels[:8],
        "correction_window_active": correction_active,
        "correction_window_reason": correction_reason,
        "pending_signals_count": unmet_count,
        "dependency_status": dep_status,
    }


def _collect_pit_metrics(db_path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Read-only PIT soil, allocation %, and SW 31 industry snapshot (zero amounts/secrets)."""
    metrics: list[dict[str, Any]] = []
    sources: list[str] = []
    try:
        with pit_facade.open_readonly(db_path) as conn:
            if _table_exists(conn, "market_regime_daily"):
                reg = conn.execute(
                    "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if reg is not None:
                    sources.append("pit_lake:market_regime_daily")
                    reg_cols = set(reg.keys())
                    as_of = str(reg["trade_date"])
                    regime_raw = str(reg["regime_label"] or "unknown")
                    regime_cn = _REGIME_LABELS.get(regime_raw, regime_raw)
                    metrics.append(
                        {
                            "key": "pit_regime_label",
                            "label": "PIT 五态土壤",
                            "value": regime_cn,
                            "unit": "",
                            "as_of": as_of,
                            "source": "pit_lake",
                        }
                    )
                    for col, label in (
                        ("trend_score", "趋势得分"),
                        ("breadth_score", "市场广度得分"),
                        ("bubble_temp_score", "泡沫温度得分"),
                    ):
                        if col in reg_cols:
                            val = _to_float(reg[col])
                            if val is not None:
                                metrics.append(
                                    {
                                        "key": f"pit_{col}",
                                        "label": label,
                                        "value": round(val, 2),
                                        "unit": "分",
                                        "as_of": as_of,
                                        "source": "pit_lake",
                                    }
                                )

            if _table_exists(conn, "macro_allocation_signals"):
                sig_cols = _table_columns(conn, "macro_allocation_signals")
                wcols = [
                    c
                    for c in ("equity_weight", "bond_weight", "gold_weight", "cash_weight")
                    if c in sig_cols
                ]
                if wcols:
                    sig = conn.execute(
                        f"SELECT trade_date, {', '.join(wcols)} FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
                    ).fetchone()
                    if sig is not None:
                        sources.append("pit_lake:macro_allocation_signals")
                        sig_date = str(sig["trade_date"])
                        for col, label in (
                            ("equity_weight", "宏观配置·权益比例"),
                            ("bond_weight", "宏观配置·债券比例"),
                            ("gold_weight", "宏观配置·黄金比例"),
                            ("cash_weight", "宏观配置·现金比例"),
                        ):
                            if col in wcols:
                                raw_w = _to_float(sig[col])
                                if raw_w is not None:
                                    pct = (
                                        round(raw_w * 100.0, 1) if raw_w <= 1.0 else round(raw_w, 1)
                                    )
                                    metrics.append(
                                        {
                                            "key": f"pit_{col}_pct",
                                            "label": label,
                                            "value": pct,
                                            "unit": "%",
                                            "as_of": sig_date,
                                            "source": "pit_lake",
                                        }
                                    )

            if _table_exists(conn, "index_daily_bars"):
                bar_rows = conn.execute("""
                    SELECT symbol, name, trade_date, close
                    FROM index_daily_bars
                    WHERE kind = 'sw1'
                    ORDER BY symbol ASC, trade_date DESC
                    """).fetchall()
                by_sym: dict[str, list[sqlite3.Row]] = {}
                for r in bar_rows:
                    lst = by_sym.setdefault(str(r["symbol"]), [])
                    if len(lst) < 22:
                        lst.append(r)
                sw_ranked: list[tuple[float, str, str, str]] = []
                for sym, lst in by_sym.items():
                    closes = [_to_float(x["close"]) for x in lst]
                    valid = [c for c in closes if c is not None and c > 0]
                    if len(valid) > 5:
                        ret5 = round((valid[0] / valid[5] - 1.0) * 100.0, 2)
                        sw_ranked.append(
                            (ret5, str(lst[0]["name"] or sym), sym, str(lst[0]["trade_date"]))
                        )
                if sw_ranked:
                    sources.append("pit_lake:sw1_industries")
                    sw_ranked.sort(key=lambda t: t[0], reverse=True)
                    top_items = sw_ranked[:5]
                    for rank_idx, (ret5, sname, sym, dt) in enumerate(top_items, 1):
                        metrics.append(
                            {
                                "key": f"sw1_top_{rank_idx}_{sym}",
                                "label": f"申万一级领涨 #{rank_idx} · {_scrub(sname, max_len=40)}",
                                "value": ret5,
                                "unit": "%",
                                "as_of": dt,
                                "source": "pit_lake",
                            }
                        )
    except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
        log.warning("report_periodic_refresh_pit_read_failed", error_type=type(exc).__name__)
    return metrics, sources


def _collect_market_metrics(overview: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract read-only market index/breadth metrics from cached overview."""
    metrics: list[dict[str, Any]] = []
    sources: list[str] = []
    if not isinstance(overview, dict):
        return metrics, sources
    sections = overview.get("sections")
    if not isinstance(sections, dict):
        return metrics, sources
    trade_date = str(overview.get("trade_date") or overview.get("as_of") or "").strip()

    for sec_key in ("indices", "indices:cn-v1", "indices:global-v1", "etf", "breadth"):
        sec = sections.get(sec_key)
        if not isinstance(sec, dict):
            continue
        sec_date = str(sec.get("trade_date") or sec.get("as_of") or trade_date or "").strip()
        rows = sec.get("rows")
        if isinstance(rows, list) and rows:
            sources.append(f"market_cache:{sec_key}")
            for row in rows[:6]:
                if not isinstance(row, dict):
                    continue
                name = _scrub(row.get("name") or row.get("symbol") or "", max_len=48)
                chg = _to_float(row.get("change_pct") or row.get("pct_chg"))
                close = _to_float(row.get("close") or row.get("price") or row.get("last"))
                if name and chg is not None:
                    metrics.append(
                        {
                            "key": f"mkt_{sec_key}_{row.get('symbol') or name}",
                            "label": f"{name} 涨跌幅",
                            "value": round(chg, 2),
                            "unit": "%",
                            "as_of": sec_date,
                            "source": "market_cache",
                        }
                    )
                elif name and close is not None:
                    metrics.append(
                        {
                            "key": f"mkt_{sec_key}_{row.get('symbol') or name}",
                            "label": f"{name} 点位",
                            "value": round(close, 2),
                            "unit": "点",
                            "as_of": sec_date,
                            "source": "market_cache",
                        }
                    )
    return metrics, list(dict.fromkeys(sources))


def _atomic_write_bytes(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".refresh-", suffix=".json", dir=str(path.parent))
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


def _check_run_access(
    manager,
    row: dict[str, Any],
    *,
    principal: correction_impact.PrincipalContext,
    action: str,
) -> None:
    acl = collaboration_acl.evaluate_run_access(
        manager,
        row,
        principal_id=principal.principal_id,
        principal_groups=list(principal.principal_groups),
        is_admin=principal.is_admin,
        action=action,
        resource_scope="report_body",
    )
    if not acl.get("allowed"):
        raise WorkflowError("当前账号无权访问该报告刷新状态", "report_access_denied", 403)


def get_refresh_status(
    manager,
    run_id: str,
    *,
    principal: correction_impact.PrincipalContext,
    service: Any = None,
) -> dict[str, Any]:
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        _check_run_access(manager, row, principal=principal, action="read")
        workflow_id = str(row["workflow_id"])
        period = str(row.get("period_label") or "")
        last_refresh = (
            dict(row["periodic_refresh"]) if isinstance(row.get("periodic_refresh"), dict) else None
        )
        workbooks = _attached_workbooks(manager, row)
        automation_summary = _build_automation_summary(manager, row, service=service)

    pit_ok, _db_path, pit_reason = _probe_pit_lake()
    market_ok, _overview = _probe_market_cache(service)
    wind_ok, wind_reason = _probe_wind_excel(service)

    with manager.catalog._exclusive():
        live_row = manager.catalog.data.get("runs", {}).get(run_id) or {}
        workbook_blocker = _build_workbook_blocker(
            manager,
            live_row,
            workbooks,
            wind_ok=wind_ok,
            wind_reason=wind_reason,
        )
        scheduled_auto_draft = _build_scheduled_auto_draft(manager, workflow_id)
        stage_progress = _build_stage_progress(live_row, workbook_blocker)

    datahub_status = "ready" if (pit_ok or market_ok) else "degraded"
    if pit_ok and market_ok:
        datahub_reason = "PIT 湖只读库与市场缓存均已就绪，支持 Mac 原生一键快照刷新"
    elif pit_ok:
        datahub_reason = "PIT 湖只读库已就绪（市场缓存为空），可直接生成 PIT 快照"
    elif market_ok:
        datahub_reason = f"{pit_reason}；当前使用市场缓存生成只读快照"
    else:
        datahub_reason = f"{pit_reason}，市场缓存亦为空；刷新仍会生成带降级标注的审计快照"

    routes = [
        {
            "id": "datahub_pit",
            "label": "DataHub / PIT 自动刷新",
            "available": True,
            "status": datahub_status,
            "reason": datahub_reason,
            "mac_native": True,
            "pit_available": pit_ok,
            "market_cache_available": market_ok,
            "last_snapshot_sha256": (
                str(last_refresh.get("snapshot_sha256") or "")
                if last_refresh and last_refresh.get("route") == "datahub_pit"
                else ""
            ),
            "last_refreshed_at": (
                last_refresh.get("refreshed_at")
                if last_refresh and last_refresh.get("route") == "datahub_pit"
                else None
            ),
        },
        {
            "id": "excel_upload",
            "label": "上传新期 Excel 智能更新",
            "available": True,
            "status": "ready",
            "reason": (
                f"已关联 {len(workbooks)} 份底稿（{', '.join(workbooks[:2])}），可直接智能更新或上传新期 .xlsx"
                if workbooks
                else "上传本机最新 .xlsx 底稿后自动比对数值变化与方向翻转"
            ),
            "mac_native": True,
            "attached_workbooks": workbooks,
        },
        {
            "id": "wind_excel",
            "label": "Wind Excel 受控回放",
            "available": wind_ok,
            "status": "ready" if wind_ok else "platform_unavailable",
            "reason": wind_reason,
            "mac_native": False,
        },
    ]

    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "period": period,
        "host_platform": sys.platform,
        "routes": routes,
        "automation_summary": automation_summary,
        "last_refresh": last_refresh,
        "workbook_blocker": workbook_blocker,
        "scheduled_auto_draft": scheduled_auto_draft,
        "stage_progress": stage_progress,
    }


def trigger_periodic_refresh(
    manager,
    run_id: str,
    body: TriggerPeriodicRefreshRequest,
    *,
    principal: correction_impact.PrincipalContext,
    service: Any = None,
) -> dict[str, Any]:
    correction_impact.enforce_report_write_boundary(principal)
    now = time.time()

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        _check_run_access(manager, row, principal=principal, action="edit")
        if row.get("status") == "cancelled":
            raise WorkflowError("已取消的报告期次不可刷新数据", "report_run_cancelled", 409)
        if row.get("finalization_status") == "finalized":
            raise WorkflowError(
                "已定稿报告不可直接刷新覆盖，请先派生新期次",
                "run_already_finalized",
                409,
            )
        workflow_id = str(row["workflow_id"])
        period = str(row.get("period_label") or "")
        workbooks = _attached_workbooks(manager, row)

    if body.route == "wind_excel":
        wind_ok, wind_reason = _probe_wind_excel(service)
        if not wind_ok:
            log.info(
                "report_periodic_refresh_wind_unavailable",
                run_id=run_id,
                platform=sys.platform,
            )
            raise WorkflowError(wind_reason, "platform_unavailable", 409)
        return {
            "ok": True,
            "run_id": run_id,
            "route": "wind_excel",
            "snapshot_file": "",
            "snapshot_sha256": "",
            "refreshed_at": now,
            "metrics_count": 0,
            "metrics": [],
            "sources": ["wind_excel"],
            "degraded": False,
            "degraded_reason": "",
            "smart_update_hint": "已验证 Windows Wind Excel 宿主就绪，请通过受控工作簿刷新任务回放并提交哈希清单。",
        }

    if body.route == "excel_upload":
        selected_wb = body.workbook.strip()
        if selected_wb and selected_wb not in workbooks:
            workbooks = [selected_wb, *workbooks]
        wind_ok, wind_reason = _probe_wind_excel(service)
        with manager.catalog._exclusive():
            live_row = manager.catalog.data.get("runs", {}).get(run_id) or {}
            workbook_blocker = _build_workbook_blocker(
                manager,
                live_row,
                workbooks,
                wind_ok=wind_ok,
                wind_reason=wind_reason,
            )
        ready = bool(workbooks) and not workbook_blocker["blocked"]
        if workbook_blocker["blocked"]:
            hint = workbook_blocker["message"]
        elif ready:
            hint = f"已检测到配套底稿 {workbooks[0]}，底稿卡点已解除，可直接从当前卡点续跑或调用跨期智能更新。"
        else:
            hint = "当前期次尚未关联 .xlsx 底稿，请拖入最新 Excel 底稿后继续。"
        return {
            "ok": True,
            "run_id": run_id,
            "route": "excel_upload",
            "snapshot_file": "",
            "snapshot_sha256": "",
            "refreshed_at": now,
            "metrics_count": 0,
            "metrics": [],
            "sources": ["excel_upload"],
            "degraded": False,
            "degraded_reason": "",
            "attached_workbooks": workbooks,
            "smart_update_ready": ready,
            "resume_ready": workbook_blocker["resume_ready"] and bool(workbooks),
            "can_drag_drop_resume": workbook_blocker["can_drag_drop_resume"],
            "missing_workbooks": workbook_blocker["missing_workbooks"],
            "workbook_blocker": workbook_blocker,
            "smart_update_hint": hint,
        }

    # Route: datahub_pit (Mac-native read-only aggregation + immutable JSON snapshot)
    pit_ok, db_path, pit_reason = _probe_pit_lake()
    market_ok, overview = _probe_market_cache(service)

    metrics: list[dict[str, Any]] = []
    sources: list[str] = []
    if pit_ok and db_path is not None:
        pit_metrics, pit_sources = _collect_pit_metrics(db_path)
        metrics.extend(pit_metrics)
        sources.extend(pit_sources)
    if market_ok:
        mkt_metrics, mkt_sources = _collect_market_metrics(overview)
        metrics.extend(mkt_metrics)
        sources.extend(mkt_sources)

    degraded = not bool(metrics)
    degraded_reason = ""
    if degraded:
        degraded_reason = pit_reason or "PIT 湖与市场缓存均暂无可用指标，已记录空降级快照"
    elif not pit_ok:
        degraded_reason = pit_reason

    snapshot_payload = {
        "schema_version": 1,
        "run_id": run_id,
        "workflow_id": workflow_id,
        "period": period,
        "route": "datahub_pit",
        "refreshed_at": now,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "sources": list(dict.fromkeys(sources)),
        "metrics_count": len(metrics),
        "metrics": metrics,
    }
    raw_bytes = (json.dumps(snapshot_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    snap_sha = hashlib.sha256(raw_bytes).hexdigest()

    snap_path = manager.catalog.run_path(run_id) / "outputs" / _SNAPSHOT_FILENAME
    _atomic_write_bytes(snap_path, raw_bytes)

    refresh_meta = {
        "route": "datahub_pit",
        "snapshot_file": _SNAPSHOT_FILENAME,
        "snapshot_sha256": snap_sha,
        "refreshed_at": now,
        "metrics_count": len(metrics),
        "sources": list(dict.fromkeys(sources)),
        "degraded": degraded,
    }
    with manager.catalog._exclusive():
        live_row = manager.catalog.data.get("runs", {}).get(run_id)
        if live_row is not None:
            live_row["periodic_refresh"] = refresh_meta
            live_row["updated_at"] = now
            manager.catalog._save()

    log.info(
        "report_periodic_refresh_completed",
        run_id=run_id,
        route="datahub_pit",
        metrics_count=len(metrics),
        degraded=degraded,
        snapshot_sha_prefix=snap_sha[:12],
    )
    return {
        "ok": True,
        "run_id": run_id,
        "route": "datahub_pit",
        "snapshot_file": _SNAPSHOT_FILENAME,
        "snapshot_sha256": snap_sha,
        "refreshed_at": now,
        "metrics_count": len(metrics),
        "metrics": metrics,
        "sources": list(dict.fromkeys(sources)),
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "smart_update_hint": (
            f"已生成 DataHub/PIT 只读快照（{len(metrics)} 项指标，SHA-256 {snap_sha[:12]}），可在工作室内运行规则核验或结合底稿更新正文。"
            if not degraded
            else f"已记录降级快照（SHA-256 {snap_sha[:12]}）：{degraded_reason}"
        ),
    }


def get_refresh_status_route(run_id: str, request: Request) -> dict[str, Any]:
    manager, service = _manager_and_service(request)
    principal = correction_impact.resolve_request_principal(request)
    return get_refresh_status(manager, run_id, principal=principal, service=service)


def trigger_periodic_refresh_route(
    run_id: str, body: TriggerPeriodicRefreshRequest, request: Request
) -> dict[str, Any]:
    correction_impact.require_explicit_user_action(request)
    manager, service = _manager_and_service(request)
    principal = correction_impact.resolve_request_principal(request)
    return trigger_periodic_refresh(manager, run_id, body, principal=principal, service=service)
