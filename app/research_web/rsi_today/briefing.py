"""Today Command Deck backend aggregator (Q39, Q56, Q217–Q224, Q329–Q336, Q581).

Aggregates live read-only signals from existing tenant stores when present:
- Overdue / open forecasts from `rsi_forecast_ledger.sqlite3` (fail-closed if absent)
- Kill-switch / pause controls & budget pressure from `research_rsi_controls` / `research_rsi_budget`
- Pending research drafts & unsettled RSI simulation records from `store.data`
- Persisted decisions, deduplicated change events, and interrupt checkpoints from
  `rsi_today_command.sqlite3`

Always produces the exact 4 fixed zones (Q217/Q329), explicit coverage blind-spot
disclosures (Q218), synchronized 3-level reading views (Q223), cadence-specific
questions (Q224/Q336), and a buffer-aware time budget plan (Q331).
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from ..research_rsi import controls as rsi_controls
from ..research_rsi import forecast_ledger
from . import decision_queue as dq

log = logging.getLogger(__name__)

VALID_CADENCES: tuple[str, ...] = ("daily", "weekly", "monthly")
VALID_DEPTHS: tuple[str, ...] = ("1m", "5m", "deep")
VALID_SESSION_SLOTS: tuple[str, ...] = (
    "auto",
    "pre_market",
    "intraday",
    "post_market",
    "evening",
)

_SEVERITY_ORDER: dict[str, int] = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
}

_CADENCE_TEMPLATES: dict[str, dict[str, Any]] = {
    "daily": {
        "cadence": "daily",
        "label": "日度指挥",
        "focus_label": "变化与硬风险优先",
        "review_order": ["硬风险与急停", "同源合并变化", "独立待决拍板", "中断续接"],
        "core_questions": [
            "今日有哪些硬风险、急停或逾期关键项必须先处置？",
            "哪些同源重发已吸收合并、哪些实质修订波及在研项目与假设链？",
            "在当前可用时长内，哪些独立决定不拍板会触发不利默认后果？",
        ],
    },
    "weekly": {
        "cadence": "weekly",
        "label": "周度检视",
        "focus_label": "核心假设校验与覆盖盲区排查",
        "review_order": ["假设松动与证伪到期", "盲区与缺口核查", "暂缓项重启评估", "下周研究排期"],
        "core_questions": [
            "本周核心投资假设、预测区间与证伪条件有哪些发生松动或临近到期？",
            "哪些数据源、覆盖盲区或依赖缺口在本周尚未纳入监控？",
            "此前暂缓或退回补证的决定项是否已满足重启条件？",
        ],
    },
    "monthly": {
        "cadence": "monthly",
        "label": "月度复盘",
        "focus_label": "先流程后结果复盘与制度校准",
        "review_order": [
            "决策流程纪律审计",
            "预测误差与归因校准",
            "研究预算与停机对账",
            "规则沉淀",
        ],
        "core_questions": [
            "本月决策流程（先风控、先证伪、独立审批）是否严格执行，避免事后以结果倒推？",
            "已核销预测的归因分布与误差来源暴露了哪类研究盲点？",
            "下月研究预算上界、数据覆盖口径与急停对账规则需要做哪些制度级校准？",
        ],
    },
}


def _resolve_session_slot(requested: str, now_dt: datetime) -> str:
    if requested != "auto":
        return requested
    # Convert to UTC+8 (A-share institutional trading desk clock)
    cn_dt = now_dt + timedelta(hours=8)
    minutes = cn_dt.hour * 60 + cn_dt.minute
    if minutes < 9 * 60 + 30:
        return "pre_market"
    if minutes < 15 * 60:
        return "intraday"
    if minutes < 19 * 60:
        return "post_market"
    return "evening"


def _select_reading_view(reading_layers: dict[str, dict[str, Any]], depth: str) -> dict[str, Any]:
    return dict(reading_layers[depth])


def _safe_read_forecasts(
    store: Any,
    *,
    owner: str,
    as_of_date: str,
    blind_spots: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    try:
        db_path = forecast_ledger.ledger_db_path(store)
    except ValueError as exc:
        log.warning("rsi_today_forecast_ledger_path_invalid owner=%s err=%s", owner, exc)
        blind_spots.append(
            {
                "source": "forecast_ledger",
                "code": "ledger_path_invalid",
                "severity": "warning",
                "message": "预测台账路径校验未通过，逾期预测监控已按 fail-closed 暂停。",
                "remediation_href": "#/frameworks",
            }
        )
        return [], None

    if not db_path.is_file():
        blind_spots.append(
            {
                "source": "forecast_ledger",
                "code": "ledger_not_initialized",
                "severity": "info",
                "message": "预测台账尚未初始化，逾期预测与证伪到期暂未纳入自动告警。",
                "remediation_href": "#/frameworks",
            }
        )
        return [], None

    try:
        payload = forecast_ledger.list_forecasts(store, owner=owner, limit=200, as_of=as_of_date)
        return list(payload.get("items") or []), payload.get("summary")
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError) as exc:
        log.error(
            "rsi_today_forecast_ledger_read_failed owner=%s err=%s",
            owner,
            type(exc).__name__,
        )
        blind_spots.append(
            {
                "source": "forecast_ledger",
                "code": "ledger_read_failed",
                "severity": "warning",
                "message": f"预测台账读取失败（{type(exc).__name__}），逾期预测状态暂不可信。",
                "remediation_href": "#/frameworks",
            }
        )
        return [], None


def _safe_read_controls(
    store: Any,
    *,
    owner: str,
    blind_spots: list[dict[str, str]],
) -> dict[str, Any] | None:
    if not isinstance(getattr(store, "data", None), dict):
        blind_spots.append(
            {
                "source": "rsi_controls",
                "code": "store_data_unavailable",
                "severity": "warning",
                "message": "风控与急停状态索引不可读，未能确认全局及项目急停开关。",
                "remediation_href": "#/settings",
            }
        )
        return None
    try:
        return rsi_controls.audit(store, owner)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        log.error("rsi_today_controls_read_failed owner=%s err=%s", owner, type(exc).__name__)
        blind_spots.append(
            {
                "source": "rsi_controls",
                "code": "controls_read_failed",
                "severity": "warning",
                "message": f"风控急停状态读取异常（{type(exc).__name__}），请人工核对停机开关。",
                "remediation_href": "#/settings",
            }
        )
        return None


def _safe_read_drafts(
    store: Any,
    *,
    owner: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return [], []
    account = data.get("research_drafts", {}).get(owner, {})
    items_map = account.get("items", {}) if isinstance(account, dict) else {}
    rsi_projects = data.get("research_rsi", {}).get(owner, {})
    if not isinstance(rsi_projects, dict):
        rsi_projects = {}

    draft_items: list[dict[str, Any]] = []
    unsettled_sims: list[dict[str, Any]] = []
    for draft_id, row in items_map.items():
        if not isinstance(row, dict):
            continue
        project = rsi_projects.get(draft_id, {})
        records = project.get("records", []) if isinstance(project, dict) else []
        has_unsettled = any(
            isinstance(r, dict)
            and r.get("action") in ("start", "resume")
            and isinstance(r.get("result"), dict)
            and r["result"].get("status") != "complete"
            for r in records
        )
        question = str(row.get("question") or f"研究草稿 {draft_id}")
        draft_as_of = str(row.get("as_of") or "")
        draft_items.append(
            {
                "draft_id": str(draft_id),
                "title": question,
                "as_of": draft_as_of,
                "source_id": str(row.get("source_id") or ""),
                "version": str(row.get("version") or ""),
                "has_unsettled_simulation": has_unsettled,
                "href": f"#/reports?draft={draft_id}",
            }
        )
        if has_unsettled:
            unsettled_sims.append(
                {
                    "draft_id": str(draft_id),
                    "title": question,
                    "as_of": draft_as_of,
                    "href": f"#/reports?draft={draft_id}",
                }
            )
    draft_items.sort(key=lambda item: (item["as_of"], item["draft_id"]), reverse=True)
    return draft_items, unsettled_sims


def _build_time_budget_plan(
    *,
    available_minutes: int,
    critical_risks: list[dict[str, Any]],
    pending_decisions: list[dict[str, Any]],
    continue_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Pack highest-priority next actions inside `available_minutes` with buffer (Q331)."""
    buffer_minutes = max(3, min(10, round(available_minutes * 0.15)))
    if buffer_minutes >= available_minutes:
        buffer_minutes = max(1, available_minutes // 5)
    usable_minutes = max(1, available_minutes - buffer_minutes)

    candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for risk in critical_risks:
        if risk.get("severity") not in ("critical", "high"):
            continue
        cid = f"risk:{risk['id']}"
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        candidates.append(
            {
                "item_id": risk["id"],
                "zone": "critical_risks",
                "title": risk["title"],
                "priority_reason": "硬风险 / 逾期优先",
                "estimated_minutes": int(risk.get("estimated_minutes") or 5),
                "href": risk.get("href") or "#/today",
            }
        )

    for dec in pending_decisions:
        cid = f"decision:{dec['decision_id']}"
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        candidates.append(
            {
                "item_id": dec["decision_id"],
                "zone": "awaiting_my_decision",
                "title": dec["title"],
                "priority_reason": "独立待决（按风险与期限排序）",
                "estimated_minutes": int(dec.get("estimated_minutes") or 5),
                "deadline_at": dec.get("deadline_at"),
                "default_consequence": dec.get("default_consequence") or "",
                "href": "#/today",
            }
        )

    for work in continue_items:
        cid = f"work:{work['id']}"
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        candidates.append(
            {
                "item_id": work["id"],
                "zone": "continue_work",
                "title": work["title"],
                "priority_reason": (
                    "中断恢复点续接" if work.get("kind") == "checkpoint" else "在研工作推进"
                ),
                "estimated_minutes": int(work.get("estimated_minutes") or 10),
                "href": work.get("href") or "#/today",
            }
        )

    scheduled_now: list[dict[str, Any]] = []
    deferred_items: list[dict[str, Any]] = []
    planned_minutes = 0

    for cand in candidates:
        est = max(1, int(cand["estimated_minutes"]))
        if planned_minutes + est <= usable_minutes:
            planned_minutes += est
            scheduled_now.append(cand)
        else:
            deferred_items.append(
                {
                    **cand,
                    "defer_reason": (
                        f"超出本次可用预算（剩余 {max(0, usable_minutes - planned_minutes)} 分钟，"
                        f"需 {est} 分钟，已预留 {buffer_minutes} 分钟缓冲）"
                    ),
                }
            )

    return {
        "available_minutes": available_minutes,
        "buffer_minutes": buffer_minutes,
        "usable_minutes": usable_minutes,
        "planned_minutes": planned_minutes,
        "remaining_minutes": max(0, usable_minutes - planned_minutes),
        "fits_all": len(deferred_items) == 0,
        "scheduled_now": scheduled_now,
        "deferred_items": deferred_items,
    }


def _build_cadence_summary(
    *,
    cadence: str,
    critical_risks: list[dict[str, Any]],
    key_changes: list[dict[str, Any]],
    pending_decisions: list[dict[str, Any]],
    resolved_decisions: list[dict[str, Any]],
    blind_spots: list[dict[str, str]],
    forecast_summary: dict[str, Any] | None,
    budget_info: dict[str, Any] | None,
) -> dict[str, Any]:
    template = dict(_CADENCE_TEMPLATES[cadence])
    if cadence == "daily":
        metrics = {
            "critical_or_high_risks": sum(
                1 for r in critical_risks if r.get("severity") in ("critical", "high")
            ),
            "material_revisions": sum(1 for ev in key_changes if ev.get("resurfaced")),
            "pending_decisions": len(pending_decisions),
            "overdue_decisions": sum(1 for d in pending_decisions if d.get("overdue")),
        }
    elif cadence == "weekly":
        metrics = {
            "open_forecasts": int((forecast_summary or {}).get("open_count") or 0),
            "overdue_forecasts": int((forecast_summary or {}).get("overdue_count") or 0),
            "blind_spots_count": len(blind_spots),
            "deferred_or_need_evidence": sum(
                1 for d in resolved_decisions if d.get("status") in ("deferred", "need_evidence")
            ),
        }
    else:
        metrics = {
            "resolved_decisions_count": len(resolved_decisions),
            "settled_forecasts": int((forecast_summary or {}).get("settled_count") or 0),
            "direction_hit_rate": (forecast_summary or {}).get("direction_hit_rate"),
            "mean_abs_pct_error": (forecast_summary or {}).get("mean_abs_pct_error"),
            "budget_charged": int((budget_info or {}).get("charged") or 0),
            "budget_reserved": int((budget_info or {}).get("reserved") or 0),
        }

    return {
        **template,
        "metrics": metrics,
    }


def build_today_command_deck(
    store: Any,
    *,
    owner: str,
    session_slot: str = "auto",
    cadence: str = "daily",
    depth: str = "1m",
    available_minutes: int = 30,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Build the 4-zone institutional Today Command Deck strictly scoped to `owner`."""
    clean_owner = dq._require_text(owner, "owner", max_len=128)
    clean_cadence = dq._require_text(cadence, "cadence", max_len=16).lower()
    if clean_cadence not in VALID_CADENCES:
        raise ValueError(f"unsupported cadence: {clean_cadence}")
    clean_depth = dq._require_text(depth, "depth", max_len=16).lower()
    if clean_depth not in VALID_DEPTHS:
        raise ValueError(f"unsupported reading depth: {clean_depth}")
    clean_slot_req = dq._require_text(session_slot, "session_slot", max_len=32).lower()
    if clean_slot_req not in VALID_SESSION_SLOTS:
        raise ValueError(f"unsupported session_slot: {clean_slot_req}")
    clean_minutes = dq._validate_int_range(
        available_minutes, "available_minutes", min_value=5, max_value=480
    )

    now_dt = dq._parse_iso_datetime(as_of, "as_of") if as_of else datetime.now(UTC)
    now_iso = now_dt.isoformat(timespec="seconds")
    today_iso = now_dt.date().isoformat()
    resolved_slot = _resolve_session_slot(clean_slot_req, now_dt)

    blind_spots: list[dict[str, str]] = []
    critical_risks: list[dict[str, Any]] = []

    # 1. Read-only live aggregation from optional Forecast Ledger
    forecasts, forecast_summary = _safe_read_forecasts(
        store, owner=clean_owner, as_of_date=today_iso, blind_spots=blind_spots
    )
    overdue_forecasts = [f for f in forecasts if f.get("overdue")]
    for fc in overdue_forecasts:
        fc_title = (
            f"逾期未核销预测：{fc['symbol']} {fc.get('entity_name') or ''} ({fc['metric']})".strip()
        )
        fc_1m = f"原定到期 {fc['horizon_date']}，基准值 {fc['base_value']}{fc.get('unit') or ''}，需尽快录入实际值并归因核销。"
        fc_5m = f"{fc_1m} 核心逻辑：{fc.get('thesis') or '未填写'}。"
        layers = dq._build_reading_layers(
            summary_1m=fc_1m,
            brief_5m=fc_5m,
            deep_evidence={
                "forecast_id": fc["id"],
                "symbol": fc["symbol"],
                "horizon_date": fc["horizon_date"],
                "base_value": fc["base_value"],
                "bull_value": fc.get("bull_value"),
                "bear_value": fc.get("bear_value"),
                "assumptions": fc.get("assumptions") or {},
                "evidence_refs": fc.get("evidence_refs") or [],
            },
            as_of=now_iso,
            status="overdue",
        )
        critical_risks.append(
            {
                "id": f"overdue_fc_{fc['id']}",
                "severity": "high",
                "category": "forecast_overdue",
                "title": fc_title,
                "summary_1m": fc_1m,
                "brief_5m": fc_5m,
                "deep_evidence": layers["deep"]["evidence"],
                "reading_layers": layers,
                "reading_view": _select_reading_view(layers, clean_depth),
                "as_of": now_iso,
                "status": "overdue",
                "source": "forecast_ledger",
                "estimated_minutes": 8,
                "href": "#/frameworks",
            }
        )

    # 2. Read-only live aggregation from RSI Controls (kill-switch & budget)
    controls_audit = _safe_read_controls(store, owner=clean_owner, blind_spots=blind_spots)
    budget_info = (controls_audit or {}).get("budget") if controls_audit else None
    if controls_audit:
        global_ctrl = controls_audit.get("global") or {}
        if global_ctrl.get("research_paused") or global_ctrl.get("simulation_paused"):
            reason = str(global_ctrl.get("reason") or "未记录原因")
            stop_at = str(global_ctrl.get("stop_at") or now_iso)
            g_1m = f"全局急停已触发（原因：{reason}），研究与模拟派发已锁定。"
            g_5m = f"{g_1m} 停止时间：{stop_at}。恢复前必须完成对账并独立审批。"
            layers = dq._build_reading_layers(
                summary_1m=g_1m,
                brief_5m=g_5m,
                deep_evidence={"scope": "global", **global_ctrl},
                as_of=stop_at,
                status="stopped",
            )
            critical_risks.append(
                {
                    "id": "ctrl_global_stop",
                    "severity": "critical",
                    "category": "kill_switch",
                    "title": "全局研究/模拟急停生效",
                    "summary_1m": g_1m,
                    "brief_5m": g_5m,
                    "deep_evidence": layers["deep"]["evidence"],
                    "reading_layers": layers,
                    "reading_view": _select_reading_view(layers, clean_depth),
                    "as_of": stop_at,
                    "status": "stopped",
                    "source": "rsi_controls",
                    "estimated_minutes": 10,
                    "href": "#/simulation",
                }
            )
        for proj_id, proj_ctrl in sorted((controls_audit.get("projects") or {}).items()):
            if not isinstance(proj_ctrl, dict):
                continue
            if proj_ctrl.get("research_paused") or proj_ctrl.get("simulation_paused"):
                reason = str(proj_ctrl.get("reason") or "未记录原因")
                stop_at = str(proj_ctrl.get("stop_at") or now_iso)
                p_1m = f"项目 {proj_id} 急停生效（原因：{reason}）。"
                p_5m = f"{p_1m} 需完成停止后对账方可恢复运行。"
                layers = dq._build_reading_layers(
                    summary_1m=p_1m,
                    brief_5m=p_5m,
                    deep_evidence={"scope": "project", "draft_id": proj_id, **proj_ctrl},
                    as_of=stop_at,
                    status="stopped",
                )
                critical_risks.append(
                    {
                        "id": f"ctrl_project_stop_{proj_id}",
                        "severity": "critical",
                        "category": "kill_switch",
                        "title": f"项目急停生效：{proj_id}",
                        "summary_1m": p_1m,
                        "brief_5m": p_5m,
                        "deep_evidence": layers["deep"]["evidence"],
                        "reading_layers": layers,
                        "reading_view": _select_reading_view(layers, clean_depth),
                        "as_of": stop_at,
                        "status": "stopped",
                        "source": "rsi_controls",
                        "estimated_minutes": 8,
                        "href": f"#/reports?draft={proj_id}",
                    }
                )
        if isinstance(budget_info, dict):
            entries = budget_info.get("entries") or {}
            unknown_entries = [
                k
                for k, v in entries.items()
                if isinstance(v, dict) and v.get("status") == "unknown"
            ]
            if unknown_entries:
                u_1m = f"存在 {len(unknown_entries)} 笔待对账未知结算费用预留，占用额度未释放。"
                layers = dq._build_reading_layers(
                    summary_1m=u_1m,
                    brief_5m=f"{u_1m} 涉及请求：{', '.join(unknown_entries[:5])}。",
                    deep_evidence={"unknown_request_ids": unknown_entries, **budget_info},
                    as_of=now_iso,
                    status="unknown_settlement",
                )
                critical_risks.append(
                    {
                        "id": "ctrl_budget_unknown",
                        "severity": "high",
                        "category": "budget_reconciliation",
                        "title": f"待对账费用预留（{len(unknown_entries)} 笔）",
                        "summary_1m": u_1m,
                        "brief_5m": layers["5m"]["brief"],
                        "deep_evidence": layers["deep"]["evidence"],
                        "reading_layers": layers,
                        "reading_view": _select_reading_view(layers, clean_depth),
                        "as_of": now_iso,
                        "status": "unknown_settlement",
                        "source": "rsi_controls",
                        "estimated_minutes": 5,
                        "href": "#/settings",
                    }
                )

    # 3. Read-only scan of tenant research drafts & unsettled simulation records
    draft_items, unsettled_sims = _safe_read_drafts(store, owner=clean_owner)
    for sim in unsettled_sims:
        s_1m = f"草稿「{sim['title']}」存在未完结或在途模拟运行，修改假设前需先完成对账。"
        layers = dq._build_reading_layers(
            summary_1m=s_1m,
            brief_5m=s_1m,
            deep_evidence=sim,
            as_of=sim["as_of"] or now_iso,
            status="unsettled",
        )
        critical_risks.append(
            {
                "id": f"unsettled_sim_{sim['draft_id']}",
                "severity": "high",
                "category": "simulation_unsettled",
                "title": f"在途模拟待核清：{sim['title']}",
                "summary_1m": s_1m,
                "brief_5m": s_1m,
                "deep_evidence": layers["deep"]["evidence"],
                "reading_layers": layers,
                "reading_view": _select_reading_view(layers, clean_depth),
                "as_of": sim["as_of"] or now_iso,
                "status": "unsettled",
                "source": "research_drafts",
                "estimated_minutes": 10,
                "href": sim["href"],
            }
        )

    # 4. Persisted Today Decisions, Events & Checkpoints (strictly read-only if DB missing)
    all_decisions = dq.list_decisions(store, owner=clean_owner, limit=200, as_of=now_iso)
    pending_decisions: list[dict[str, Any]] = []
    resolved_decisions: list[dict[str, Any]] = []
    for dec in all_decisions:
        enriched = {
            **dec,
            "reading_view": _select_reading_view(dec["reading_layers"], clean_depth),
        }
        if dec["status"] == "pending":
            pending_decisions.append(enriched)
            if dec["hard_risk_level"] >= 2 or dec["overdue"]:
                critical_risks.append(
                    {
                        "id": f"risk_dec_{dec['decision_id']}",
                        "severity": (
                            "critical" if dec["hard_risk_level"] >= 3 or dec["overdue"] else "high"
                        ),
                        "category": dec["category"],
                        "title": dec["title"],
                        "summary_1m": dec["summary_1m"],
                        "brief_5m": dec["brief_5m"],
                        "deep_evidence": dec["deep_evidence"],
                        "reading_layers": dec["reading_layers"],
                        "reading_view": _select_reading_view(dec["reading_layers"], clean_depth),
                        "as_of": dec["as_of"],
                        "status": dec["status"],
                        "source": "today_decisions",
                        "decision_id": dec["decision_id"],
                        "deadline_at": dec["deadline_at"],
                        "default_consequence": dec["default_consequence"],
                        "estimated_minutes": dec["estimated_minutes"],
                        "href": "#/today",
                    }
                )
        else:
            resolved_decisions.append(enriched)

    raw_events = dq.list_change_events(
        store, owner=clean_owner, include_superseded=False, limit=100
    )
    key_changes: list[dict[str, Any]] = []
    merged_duplicate_count = 0
    resurfaced_count = 0
    unmapped_events_count = 0
    for ev in raw_events:
        merged_duplicate_count += max(0, int(ev["merge_count"]) - 1)
        if ev["resurfaced"]:
            resurfaced_count += 1
        if not ev["impacted_links"]:
            unmapped_events_count += 1
        enriched_ev = {
            **ev,
            "reading_view": _select_reading_view(ev["reading_layers"], clean_depth),
        }
        key_changes.append(enriched_ev)
        if ev["severity"] == "critical":
            critical_risks.append(
                {
                    "id": f"risk_evt_{ev['event_id']}",
                    "severity": "critical",
                    "category": ev["category"],
                    "title": ev["title"],
                    "summary_1m": ev["summary_1m"],
                    "brief_5m": ev["brief_5m"],
                    "deep_evidence": ev["deep_evidence"],
                    "reading_layers": ev["reading_layers"],
                    "reading_view": _select_reading_view(ev["reading_layers"], clean_depth),
                    "as_of": ev["as_of"],
                    "status": ev["status"],
                    "source": "today_events",
                    "event_id": ev["event_id"],
                    "estimated_minutes": 6,
                    "href": (
                        ev["impacted_links"][0]["href"]
                        if ev["impacted_links"] and ev["impacted_links"][0].get("href")
                        else "#/intel"
                    ),
                }
            )

    if unmapped_events_count > 0:
        blind_spots.append(
            {
                "source": "today_events",
                "code": "unmapped_event_impact",
                "severity": "warning",
                "message": f"有 {unmapped_events_count} 条变化事件尚未绑定受影响项目/资产链，可能存在影响面漏报。",
                "remediation_href": "#/intel",
            }
        )

    # Always disclose real-time quote / external feed boundary honestly when not attached (Q218)
    blind_spots.append(
        {
            "source": "external_live_feed",
            "code": "snapshot_boundary",
            "severity": "info",
            "message": "本指挥台基于本地已落盘账本、风控开关与已接入事件聚合；未接入的盘中实时异动或线下口径不在此覆盖范围。",
            "remediation_href": "#/settings/data",
        }
    )

    # Sort critical risks: critical -> high -> medium -> low
    critical_risks.sort(
        key=lambda r: (
            _SEVERITY_ORDER.get(str(r.get("severity")), 9),
            str(r.get("id")),
        )
    )

    # 5. Zone 4: Continue Work (Interrupt checkpoints first -> active drafts -> upcoming open forecasts)
    active_checkpoints = dq.list_checkpoints(store, owner=clean_owner, status="active", limit=30)
    continue_items: list[dict[str, Any]] = []
    for chk in active_checkpoints:
        continue_items.append(
            {
                "id": chk["checkpoint_id"],
                "kind": "checkpoint",
                "work_kind": chk["work_kind"],
                "work_ref_id": chk["work_ref_id"],
                "title": chk["title"],
                "summary": chk["next_action"]
                or chk["context_note"]
                or "上次中断位置已保存，可一键续接。",
                "context_note": chk["context_note"],
                "next_action": chk["next_action"],
                "state_snapshot": chk["state_snapshot"],
                "as_of": chk["updated_at"],
                "status": chk["status"],
                "estimated_minutes": chk["estimated_minutes"],
                "href": chk["route_href"],
            }
        )

    for draft in draft_items[:15]:
        continue_items.append(
            {
                "id": f"draft_{draft['draft_id']}",
                "kind": "draft",
                "work_kind": "draft",
                "work_ref_id": draft["draft_id"],
                "title": draft["title"],
                "summary": (
                    "存在未完结模拟，需先对账再继续编辑。"
                    if draft["has_unsettled_simulation"]
                    else "研究草稿待继续推进（原文核验 / 策略验证）。"
                ),
                "as_of": draft["as_of"] or now_iso,
                "status": "attention" if draft["has_unsettled_simulation"] else "draft",
                "estimated_minutes": 15,
                "href": draft["href"],
            }
        )

    # Upcoming (non-overdue) open forecasts due within 14 days
    horizon_cutoff = (now_dt.date() + timedelta(days=14)).isoformat()
    for fc in forecasts:
        if (
            fc.get("status") == "open"
            and not fc.get("overdue")
            and fc["horizon_date"] <= horizon_cutoff
        ):
            continue_items.append(
                {
                    "id": f"upcoming_fc_{fc['id']}",
                    "kind": "forecast",
                    "work_kind": "forecast",
                    "work_ref_id": fc["id"],
                    "title": f"临近到期预测：{fc['symbol']} ({fc['metric']})",
                    "summary": f"到期日 {fc['horizon_date']}，基准值 {fc['base_value']}{fc.get('unit') or ''}。",
                    "as_of": fc["created_at"],
                    "status": "open",
                    "estimated_minutes": 8,
                    "href": "#/frameworks",
                }
            )

    # Build the 4 fixed zones (Q217/Q329)
    zone_critical_risks = {
        "zone_key": "critical_risks",
        "title": "重要风险",
        "count": len(critical_risks),
        "items": critical_risks,
        "coverage_blind_spots": blind_spots,
    }
    zone_key_changes = {
        "zone_key": "key_changes",
        "title": "关键变化",
        "count": len(key_changes),
        "merged_duplicate_count": merged_duplicate_count,
        "resurfaced_count": resurfaced_count,
        "items": key_changes,
    }
    zone_awaiting_decision = {
        "zone_key": "awaiting_my_decision",
        "title": "等我决定",
        "count": len(pending_decisions),
        "items": pending_decisions,
        "resolved_recent": resolved_decisions[:10],
    }
    zone_continue_work = {
        "zone_key": "continue_work",
        "title": "待续工作",
        "count": len(continue_items),
        "checkpoint_count": len(active_checkpoints),
        "draft_count": len(draft_items),
        "items": continue_items,
    }

    time_budget_plan = _build_time_budget_plan(
        available_minutes=clean_minutes,
        critical_risks=critical_risks,
        pending_decisions=pending_decisions,
        continue_items=continue_items,
    )
    cadence_summary = _build_cadence_summary(
        cadence=clean_cadence,
        critical_risks=critical_risks,
        key_changes=key_changes,
        pending_decisions=pending_decisions,
        resolved_decisions=resolved_decisions,
        blind_spots=blind_spots,
        forecast_summary=forecast_summary,
        budget_info=budget_info,
    )

    log.info(
        "rsi_today_command_deck_built owner=%s cadence=%s depth=%s slot=%s risks=%d changes=%d decisions=%d continue=%d",
        clean_owner,
        clean_cadence,
        clean_depth,
        resolved_slot,
        len(critical_risks),
        len(key_changes),
        len(pending_decisions),
        len(continue_items),
    )

    return {
        "owner": clean_owner,
        "as_of": now_iso,
        "session_slot": resolved_slot,
        "cadence": clean_cadence,
        "reading_depth": clean_depth,
        "available_minutes": clean_minutes,
        "kpis": {
            "critical_risks_count": len(critical_risks),
            "key_changes_count": len(key_changes),
            "awaiting_decisions_count": len(pending_decisions),
            "continue_work_count": len(continue_items),
            "blind_spots_count": len(blind_spots),
            "merged_duplicates_count": merged_duplicate_count,
        },
        "zones": {
            "critical_risks": zone_critical_risks,
            "key_changes": zone_key_changes,
            "awaiting_my_decision": zone_awaiting_decision,
            "continue_work": zone_continue_work,
        },
        "critical_risks": zone_critical_risks,
        "key_changes": zone_key_changes,
        "awaiting_my_decision": zone_awaiting_decision,
        "continue_work": zone_continue_work,
        "coverage_blind_spots": blind_spots,
        "cadence_summary": cadence_summary,
        "time_budget_plan": time_budget_plan,
    }
