"""V2-6.2: Rolling Strategy Decay Monitor & Weekly Macro/Framework Switching Brief Generator.

Monitors out-of-sample health of all curated evergreen frameworks and PIT technical patterns:
- GREEN_HEALTHY: OOS Sharpe >= 0.40, OOS CAGR > 0, no severe drawdown breach -> keep full risk budget
- YELLOW_DECAY_WATCH: OOS Sharpe in [0.10, 0.40) or OOS drawdown > 1.15x IS drawdown -> downweight 50%
- RED_SUSPEND: OOS Sharpe < 0.10 or OOS CAGR <= -5% or audit failed -> suspend to cash/shield

External push channels (Feishu / WeChat) strictly stay dry-run + `MANUAL_REQUIRED` — never sends
unauthorized external messages.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    utc_now_iso,
    verify_workdisk_identity,
)

log = logging.getLogger(__name__)


def evaluate_strategy_decay(*, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Evaluate GREEN / YELLOW / RED decay health across evergreen frameworks and pattern cards."""
    if not db_path.is_file():
        return {
            "available": False,
            "reason": f"lake_db_not_found:{db_path}",
            "frameworks": [],
            "patterns": [],
            "summary": {"green": 0, "yellow": 0, "red": 0},
        }

    fw_statuses: list[dict[str, Any]] = []
    pat_statuses: list[dict[str, Any]] = []

    with connect_research(db_path=db_path, readonly=True) as conn:
        try:
            fw_rows = conn.execute("""
                SELECT framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd,
                       quant_audit_pass, details_json
                FROM framework_backtest_ledgers
                ORDER BY oos_sharpe DESC
                """).fetchall()
        except sqlite3.Error as exc:
            log.warning("decay_monitor_ledgers_read_failed error=%s", exc)
            fw_rows = []

        try:
            pat_rows = conn.execute("""
                SELECT pattern_id, pattern_name, category, direction, sample_count,
                       oos_is_win_rate, oos_out_win_rate, oos_stability_pass
                FROM pattern_probability_cards
                ORDER BY sample_count DESC
                """).fetchall()
        except sqlite3.Error as exc:
            log.warning("decay_monitor_patterns_read_failed error=%s", exc)
            pat_rows = []

    for r in fw_rows:
        det = json.loads(r["details_json"]) if r["details_json"] else {}
        if not det.get("selected_evergreen", False):
            continue
        fid = str(r["framework_id"])
        name = str(det.get("name") or fid)
        oos_cagr = float(r["oos_cagr"]) if r["oos_cagr"] is not None else 0.0
        oos_sharpe = float(r["oos_sharpe"]) if r["oos_sharpe"] is not None else 0.0
        oos_dd = float(r["oos_max_dd"]) if r["oos_max_dd"] is not None else 0.0
        is_dd = float((det.get("is_metrics") or {}).get("max_dd_pct") or oos_dd or -10.0)
        audit_ok = bool(r["quant_audit_pass"])

        dd_ratio = abs(oos_dd) / max(abs(is_dd), 5.0)
        if not audit_ok or oos_sharpe < 0.10 or oos_cagr <= -5.0 or dd_ratio >= 1.50:
            light = "RED_SUSPEND"
            action = (
                "触发红灯停用：建议权重降至 0% 并切换现金/国债黄金盾，复核因子/逻辑是否结构性失效"
            )
            weight_mult = 0.0
        elif oos_sharpe < 0.40 or oos_cagr <= 0.0 or dd_ratio >= 1.15:
            light = "YELLOW_DECAY_WATCH"
            action = "触发黄灯衰减观察：建议风险预算降权 50%，持续观察近 60 日样本外修复情况"
            weight_mult = 0.5
        else:
            light = "GREEN_HEALTHY"
            action = "绿灯健康：维持 Meta-Regime 正常动态风险预算"
            weight_mult = 1.0

        fw_statuses.append(
            {
                "framework_id": fid,
                "name": name,
                "as_of_date": r["as_of_date"],
                "oos_cagr_pct": round(oos_cagr, 2),
                "oos_sharpe": round(oos_sharpe, 2),
                "oos_max_dd_pct": round(oos_dd, 2),
                "is_max_dd_pct": round(is_dd, 2),
                "dd_breach_ratio": round(dd_ratio, 2),
                "status": light,
                "recommended_weight_multiplier": weight_mult,
                "action": action,
            }
        )

    for p in pat_rows:
        is_w = float(p["oos_is_win_rate"]) if p["oos_is_win_rate"] is not None else None
        out_w = float(p["oos_out_win_rate"]) if p["oos_out_win_rate"] is not None else None
        stable = bool(p["oos_stability_pass"])
        delta = (out_w - is_w) if (is_w is not None and out_w is not None) else 0.0
        if not stable and delta <= -0.10:
            light = "RED_SUSPEND"
            action = "样本外胜率大幅衰减(>10pp)，暂停单独采信该形态"
        elif not stable:
            light = "YELLOW_DECAY_WATCH"
            action = "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
        else:
            light = "GREEN_HEALTHY"
            action = "样本外稳定，可正常接入共振评分"
        pat_statuses.append(
            {
                "pattern_id": str(p["pattern_id"]),
                "pattern_name": str(p["pattern_name"]),
                "category": str(p["category"]),
                "sample_count": int(p["sample_count"] or 0),
                "oos_is_win_pct": round(is_w * 100.0, 1) if is_w is not None else None,
                "oos_out_win_pct": round(out_w * 100.0, 1) if out_w is not None else None,
                "status": light,
                "action": action,
            }
        )

    summary = {
        "frameworks_total": len(fw_statuses),
        "frameworks_green": sum(1 for x in fw_statuses if x["status"] == "GREEN_HEALTHY"),
        "frameworks_yellow": sum(1 for x in fw_statuses if x["status"] == "YELLOW_DECAY_WATCH"),
        "frameworks_red": sum(1 for x in fw_statuses if x["status"] == "RED_SUSPEND"),
        "patterns_total": len(pat_statuses),
        "patterns_green": sum(1 for x in pat_statuses if x["status"] == "GREEN_HEALTHY"),
        "patterns_yellow": sum(1 for x in pat_statuses if x["status"] == "YELLOW_DECAY_WATCH"),
        "patterns_red": sum(1 for x in pat_statuses if x["status"] == "RED_SUSPEND"),
    }
    log.info(
        "decay_monitor_evaluated fw_green=%d fw_yellow=%d fw_red=%d",
        summary["frameworks_green"],
        summary["frameworks_yellow"],
        summary["frameworks_red"],
    )
    return {
        "available": True,
        "generated_at": utc_now_iso(),
        "summary": summary,
        "frameworks": fw_statuses,
        "patterns": pat_statuses,
    }


def generate_weekly_allocation_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    external_channel: str | None = None,
) -> dict[str, Any]:
    """Generate structured + Markdown weekly allocation & dynamic framework switching brief."""
    decay = evaluate_strategy_decay(db_path=db_path)
    now = utc_now_iso()

    market_state: dict[str, Any] = {}
    meta_schedule: dict[str, Any] = {}
    sw1_top: list[dict[str, Any]] = []
    sw1_bot: list[dict[str, Any]] = []
    veto_latest_cnt = 0

    if db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            reg = conn.execute(
                "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
            ).fetchone()
            if reg is not None:
                market_state = {
                    "as_of_date": str(reg["trade_date"]),
                    "regime": str(reg["regime_label"]),
                    "trend_score": reg["trend_score"],
                    "fan_rotation_speed": reg["fan_rotation_speed"],
                    "bubble_temp_score": reg["bubble_temp_score"],
                    "growth_vs_value_20d": reg["growth_vs_value_20d"],
                    "sentiment_phase": reg["sentiment_phase"],
                }
            try:
                sig = conn.execute(
                    "SELECT signals_json FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if sig is not None and sig["signals_json"]:
                    meta_schedule = json.loads(sig["signals_json"])
            except (sqlite3.Error, json.JSONDecodeError, ValueError, TypeError) as exc:
                log.warning("weekly_brief_signal_read_failed error=%s", exc)
                meta_schedule = {}
            try:
                vrow = conn.execute("""
                    SELECT COUNT(*) FROM veto_flags_daily
                    WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)
                    """).fetchone()
                veto_latest_cnt = int(vrow[0]) if vrow else 0
            except (sqlite3.Error, ValueError, TypeError) as exc:
                log.warning("weekly_brief_veto_read_failed error=%s", exc)
                veto_latest_cnt = 0
            try:
                sw_rows = conn.execute(
                    "SELECT symbol, name, trade_date, close FROM index_daily_bars WHERE kind='sw1' ORDER BY symbol, trade_date DESC"
                ).fetchall()
                by_s: dict[str, list[Any]] = {}
                for r in sw_rows:
                    lst = by_s.setdefault(str(r["symbol"]), [])
                    if len(lst) < 25:
                        lst.append(r)
                ranked = []
                for sym, lst in by_s.items():
                    cs = [float(x["close"]) for x in lst if x["close"] is not None]
                    if len(cs) >= 21 and cs[20] > 0:
                        ranked.append(
                            {
                                "symbol": sym,
                                "name": str(lst[0]["name"]),
                                "ret20_pct": round((cs[0] / cs[20] - 1.0) * 100.0, 2),
                            }
                        )
                ranked.sort(key=lambda x: x["ret20_pct"], reverse=True)
                sw1_top = ranked[:5]
                sw1_bot = list(reversed(ranked[-5:]))
            except (sqlite3.Error, ValueError, TypeError) as exc:
                log.warning("weekly_brief_sw1_read_failed error=%s", exc)

    as_of = market_state.get("as_of_date") or now[:10]
    active_fws = meta_schedule.get("active_frameworks") or []
    dormant_fws = meta_schedule.get("dormant_frameworks") or []

    md_lines = [
        f"# 下周大类资产配置与动态常胜框架切换简报（截至 {as_of}）",
        f"\n> **生成时间**：{now} ｜ **外部推送模式**：`dry_run / MANUAL_REQUIRED`（不自动外发飞书/微信）\n",
        "## 一、本周市场土壤诊断",
        f"- **市场状态**：`{market_state.get('regime', '--')}` ｜ **趋势分**：`{market_state.get('trend_score', '--')}` ｜ **电风扇速度**：`{market_state.get('fan_rotation_speed', '--')}` ｜ **泡沫温度**：`{market_state.get('bubble_temp_score', '--')}`",
        f"- **最新排雷一票否决股票数**：`{veto_latest_cnt}` 股（强制 0% 仓位）",
        f"- **总控定调**：{meta_schedule.get('regime_headline', '待运行 Meta-Regime 调度器')}",
        "\n## 二、下周激活框架与建议风险预算权重",
        "| 框架 ID | 名称 | 状态 | 建议权重 | 激活依据 |",
        "| :--- | :--- | :---: | ---: | :--- |",
    ]
    for fw in active_fws:
        md_lines.append(
            f"| `{fw.get('framework_id')}` | {fw.get('name')} | `{fw.get('status')}` | {float(fw.get('suggested_weight', 0))*100:.1f}% | {fw.get('activation_reason', '--')} |"
        )
    if not active_fws:
        md_lines.append("| -- | 暂无激活框架（建议全现金/国债黄金盾防御） | -- | 0.0% | -- |")

    md_lines += [
        f"\n- **现金 / 债金避险缓冲权重**：`{float(meta_schedule.get('cash_and_shield_weight', 1.0))*100:.1f}%`",
        f"- **红灯强制休眠框架数**：`{len(dormant_fws)}` 套",
        "\n## 三、策略衰减监控告警（Decay Monitor）",
        f"- 常胜框架：绿灯 `{decay['summary'].get('frameworks_green', 0)}` ｜ 黄灯降权 `{decay['summary'].get('frameworks_yellow', 0)}` ｜ 红灯停用 `{decay['summary'].get('frameworks_red', 0)}`",
    ]
    for alert in [f for f in decay.get("frameworks", []) if f["status"] != "GREEN_HEALTHY"]:
        md_lines.append(
            f"- **[{alert['status']}]** `{alert['framework_id']}` ({alert['name']}): OOS年化 `{alert['oos_cagr_pct']}%`, 夏普 `{alert['oos_sharpe']}` — {alert['action']}"
        )

    if sw1_top:
        md_lines += [
            "\n## 四、申万 31 行业近 20 日动量领涨 / 领跌前五",
            "- **领涨 Top 5**："
            + "、".join(f"{x['name']}({x['ret20_pct']:+.2f}%)" for x in sw1_top),
            "- **领跌 Bottom 5**："
            + "、".join(f"{x['name']}({x['ret20_pct']:+.2f}%)" for x in sw1_bot),
        ]

    markdown = "\n".join(md_lines) + "\n"
    written_file: str | None = None
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"weekly-allocation-brief-{as_of}.md"
        out_path.write_text(markdown, encoding="utf-8")
        written_file = str(out_path)

    push_status = {
        "channel": external_channel or "none",
        "executed": False,
        "mode": "dry_run",
        "status": "MANUAL_REQUIRED",
        "reason": "外部飞书/微信推送须用户明确授权通道与接收目标，当前保持只读 dry-run 不外发。",
    }
    return {
        "available": True,
        "as_of_date": as_of,
        "generated_at": now,
        "market_state": market_state,
        "meta_schedule": meta_schedule,
        "decay_summary": decay["summary"],
        "sw1_top5": sw1_top,
        "sw1_bottom5": sw1_bot,
        "veto_latest_count": veto_latest_cnt,
        "written_file": written_file,
        "external_push": push_status,
        "markdown": markdown,
    }
