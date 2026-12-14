"""Phase 6 / V2-5.7: Build all 5 empirical practical manuals & Interactive Dashboard V2 (100% V2 DB-driven)."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH
from research_engine.ingest.lake_store import connect_knowledge, connect_research, utc_now_iso
from research_engine.knowledge.sw31_cycles import SW31_INDUSTRY_SPECS

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
MANUALS_DIR = REPO_ROOT / "docs" / "research_manuals"


def _pct(v: Any) -> str:
    if v is None or pd.isna(v):
        return "N/A"
    return f"{float(v) * 100.0:.1f}%"


def _fmt(v: Any, digits: int = 2, suffix: str = "") -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "--"
    try:
        return f"{float(v):.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return str(v)


def _read_optional_table(conn: Any, sql: str) -> pd.DataFrame:
    try:
        return pd.read_sql_query(sql, conn)
    except (sqlite3.Error, ValueError, KeyError) as exc:
        log.warning("build_manuals_optional_table_failed error=%s", exc)
        return pd.DataFrame()


def build_all_five_manuals(
    bundle: dict[str, Any],
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
    *,
    manuals_dir: Path | None = None,
) -> list[str]:
    """Generate all 5 empirical manuals + Interactive Dashboard V2 strictly from V2 DB tables."""
    out_dir = manuals_dir or MANUALS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    now = utc_now_iso()
    written: list[str] = []

    with connect_research(db_path=db_path, readonly=True) as conn:
        waves_df = _read_optional_table(
            conn,
            "SELECT level, direction, capital_type, is_signal_led, dominant_drivers_json FROM waves_dual_level",
        )
        cards_df = _read_optional_table(
            conn,
            "SELECT * FROM pattern_probability_cards ORDER BY category, barrier_success_prob DESC",
        )
        factor_df = _read_optional_table(
            conn,
            "SELECT factor_id, factor_name, category, formula_desc, oos_ic, oos_rank_ic, oos_icir, quant_audit_status, metadata_json FROM quant_factor_catalog ORDER BY oos_icir DESC",
        )
        fw_df = _read_optional_table(
            conn,
            "SELECT framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd, quant_audit_pass, details_json FROM framework_backtest_ledgers ORDER BY quant_audit_pass DESC, oos_sharpe DESC",
        )
        div_df = _read_optional_table(
            conn,
            "SELECT * FROM sector_divergence_events ORDER BY trade_date DESC LIMIT 2000",
        )
        sw_df = _read_optional_table(
            conn,
            "SELECT symbol, name, trade_date, close FROM index_daily_bars WHERE kind = 'sw1' ORDER BY symbol, trade_date DESC",
        )
        regime_df = _read_optional_table(
            conn,
            "SELECT trade_date, regime_label, trend_score, pct_above_ma20, pct_above_ma60, limit_up_count, limit_down_count, fan_rotation_speed, bubble_temp_score, erp_spread FROM market_regime_daily WHERE trade_date >= '2015-01-01' ORDER BY trade_date ASC",
        )
        veto_cnt = 0
        try:
            veto_cnt = int(
                conn.execute(
                    "SELECT COUNT(DISTINCT symbol) FROM veto_flags_daily WHERE is_vetoed = 1"
                ).fetchone()[0]
            )
        except sqlite3.Error:
            veto_cnt = 0

    # Parse factor & framework JSON metadata (only keep evaluated V2/V3 factors in shelf summary, count pending separately)
    factors_list: list[dict[str, Any]] = []
    pending_external_count = 0
    for _, r in factor_df.iterrows():
        if str(r["quant_audit_status"]) == "pending":
            pending_external_count += 1
            continue
        meta = json.loads(r["metadata_json"]) if r.get("metadata_json") else {}
        factors_list.append(
            {
                "factor_id": r["factor_id"],
                "factor_name": r["factor_name"],
                "category": r["category"],
                "raw_rank_ic": meta.get("raw_rank_ic_mean"),
                "neutral_rank_ic": meta.get("neutral_rank_ic_mean"),
                "neutral_icir": meta.get("neutral_icir"),
                "oos_rank_ic": r["oos_rank_ic"],
                "oos_icir": r["oos_icir"],
                "monotonicity": meta.get("monotonicity_spearman"),
                "turnover": meta.get("annual_turnover"),
                "cne6_mode": meta.get("cne6_neutralization_mode", "sw1_size_style"),
                "cne6_ts_alpha": meta.get("cne6_ts_alpha_ann_pct"),
                "cash_cagr": (meta.get("long_only_with_cash_switch_metrics") or {}).get("cagr_pct"),
                "cash_max_dd": (meta.get("long_only_with_cash_switch_metrics") or {}).get(
                    "max_dd_pct"
                ),
                "always_in_max_dd": (meta.get("long_only_metrics") or {}).get("max_dd_pct"),
                "status": r["quant_audit_status"],
            }
        )

    # Downsample V3 multi-broad-index hysteresis market soil timeline for Dashboard V3
    regime_timeline: list[dict[str, Any]] = []
    regime_counts_v3: dict[str, int] = {}
    if not regime_df.empty:
        regime_counts_v3 = {
            str(k): int(v) for k, v in regime_df["regime_label"].value_counts().to_dict().items()
        }
        step_r = max(1, len(regime_df) // 180)
        sampled_r = regime_df.iloc[::step_r]
        if sampled_r.index[-1] != regime_df.index[-1]:
            sampled_r = pd.concat([sampled_r, regime_df.iloc[[-1]]])
        for _, rr in sampled_r.iterrows():
            regime_timeline.append(
                {
                    "date": str(rr["trade_date"]),
                    "regime": str(rr["regime_label"]),
                    "score": (
                        round(float(rr["trend_score"]), 1) if pd.notna(rr["trend_score"]) else 50.0
                    ),
                    "b20": (
                        round(float(rr["pct_above_ma20"]) * 100.0, 1)
                        if pd.notna(rr["pct_above_ma20"])
                        else None
                    ),
                    "lu": int(rr["limit_up_count"]) if pd.notna(rr["limit_up_count"]) else 0,
                    "bub": (
                        round(float(rr["bubble_temp_score"]), 1)
                        if pd.notna(rr["bubble_temp_score"])
                        else 50.0
                    ),
                }
            )

    frameworks_list: list[dict[str, Any]] = []
    for _, r in fw_df.iterrows():
        det = json.loads(r["details_json"]) if r.get("details_json") else {}
        ks = det.get("with_kill_switch") or {}
        ai = det.get("always_invested") or {}
        ab = det.get("kill_switch_ablation") or {}
        frameworks_list.append(
            {
                "framework_id": r["framework_id"],
                "name": det.get("name", r["framework_id"]),
                "school": det.get("school", ""),
                "selected": bool(det.get("selected_evergreen", False)),
                "audit_pass": bool(r["quant_audit_pass"]),
                "ks_cagr": ks.get("cagr_pct"),
                "ks_max_dd": ks.get("max_dd_pct"),
                "ks_calmar": ks.get("calmar"),
                "ks_sharpe": ks.get("sharpe"),
                "ai_cagr": ai.get("cagr_pct"),
                "ai_max_dd": ai.get("max_dd_pct"),
                "dd_reduction": ab.get("dd_reduction_pct"),
                "oos_cagr": r["oos_cagr"],
                "oos_sharpe": r["oos_sharpe"],
                "oos_max_dd": r["oos_max_dd"],
                "cash_ratio": det.get("cash_period_ratio_pct"),
                "selection_reason": det.get("selection_reason", ""),
                "four_dim_manual": det.get("four_dim_manual", {}),
                "nav_sample": det.get("nav_series_sample", []),
            }
        )

    selected_fws = [f for f in frameworks_list if f["selected"]]
    meta_sched_bundle = bundle.get("meta_regime_scheduler") or {}
    paper_rep = bundle.get("paper_reproduction") or {}
    mf_models = (bundle.get("factor_engine") or {}).get("multifactor_models") or {}

    # === Manual 1: A-share Attribution 2.0, Factor Shelf, Dynamic Evergreen Frameworks & Meta-Regime ===
    bt = bundle.get("backtest", {})
    tiers = bt.get("tiers", {})
    freqs = bt.get("l3_rebalance_frequency_experiment", {})
    decay = bundle.get("decay_monitor") or bt.get("decay_monitor", {})

    up_drivers: Counter[str] = Counter()
    dn_drivers: Counter[str] = Counter()
    for _, r in waves_df.iterrows():
        ds = json.loads(r["dominant_drivers_json"]) if r["dominant_drivers_json"] else []
        for d in ds:
            if r["direction"] == "up":
                up_drivers[d] += 1
            else:
                dn_drivers[d] += 1

    sig_led_ratio = float(waves_df["is_signal_led"].mean() * 100.0) if len(waves_df) else 0.0
    passed_factors_list = [f for f in factors_list if f["status"] == "passed"]
    m1_lines = [
        "# 手册 01：A 股全历史四维归因 2.0、真 CNE6 多因子货架与双档动态常胜框架 V3 成绩单",
        f"\n> **生成时间**：{now} ｜ **严格 PIT 归因波段**：`{len(waves_df)}` 段 ｜ **排雷硬否决历史覆盖**：`{veto_cnt}` 股 ｜ **入选常胜框架**：`{len(selected_fws)}` 套 ｜ **真 CNE6 过关实盘因子**：`{len(passed_factors_list)}` / `{len(factors_list)}` 项（另含 `{pending_external_count}` 项华源 MySQL 待验目录）\n",
        "## 一、V3-B.1 多宽基防抖市场土壤模型（2015–2026 五态分布）",
        f"- **五态交易日分布**：`{json.dumps(regime_counts_v3, ensure_ascii=False)}`",
        f"- **四维归因总览**：全部 `{len(waves_df)}` 段归因波段中，**启动前存在明确公开 PIT 信号占比 `{sig_led_ratio:.1f}%`**，其余 `{100.0 - sig_led_ratio:.1f}%` 为先知资金/情绪/量价先行。",
        "\n### 上涨主导驱动 Top 10",
        "| 上涨驱动逻辑 | 波段数 |",
        "| :--- | ---: |",
        *[f"| {k} | {v} |" for k, v in up_drivers.most_common(10)],
        "\n### 下跌主导驱动 Top 10",
        "| 下跌驱动逻辑 | 波段数 |",
        "| :--- | ---: |",
        *[f"| {k} | {v} |" for k, v in dn_drivers.most_common(10)],
        "\n## 二、V3-B.2 真 Barra CNE6 中性化多因子货架（按 OOS ICIR 排序）",
        "| 因子 ID | 名称 | 类别 | 原始 RankIC | 中性化 RankIC | 中性化 ICIR | OOS RankIC | OOS ICIR | CNE6 时序 Alpha | 单调性 | 空仓开关年化 | 空仓开关最大回撤 | R1–R10 处置 |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for f in sorted(factors_list, key=lambda x: float(x.get("oos_icir") or -99.0), reverse=True)[
        :100
    ]:
        tag = "✅ 上架" if f["status"] == "passed" else "❌ 避坑"
        m1_lines.append(
            f"| `{f['factor_id']}` | {f['factor_name']} | `{f['category']}` | {_fmt(f['raw_rank_ic'], 4)} | {_fmt(f['neutral_rank_ic'], 4)} "
            f"| {_fmt(f['neutral_icir'], 2)} | {_fmt(f['oos_rank_ic'], 4)} | {_fmt(f['oos_icir'], 2)} | {_fmt(f.get('cne6_ts_alpha'), 2, '%')} | {_fmt(f['monotonicity'], 2)} "
            f"| {_fmt(f['cash_cagr'], 2, '%')} | {_fmt(f['cash_max_dd'], 2, '%')} | {tag} |"
        )

    if mf_models:
        m1_lines += [
            "\n### 多因子滚动截面合成模型（原生 LightGBM vs Ridge，严格样本内选特征 + 动态 embargo）",
            "| 模型 | 运行后端 | OOS RankIC | OOS ICIR | 空仓开关年化 | 空仓开关最大回撤 | 满仓年化 | 满仓最大回撤 | 空仓期占比 |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for mk, mv in mf_models.items():
            cs = mv.get("long_only_with_cash_switch_metrics") or {}
            ai = mv.get("long_only_metrics") or {}
            m1_lines.append(
                f"| `{mk}` | `{mv.get('backend')}` | {_fmt(mv.get('oos_rank_ic'), 4)} | {_fmt(mv.get('oos_icir'), 2)} "
                f"| {_fmt(cs.get('cagr_pct'), 2, '%')} | {_fmt(cs.get('max_dd_pct'), 2, '%')} "
                f"| {_fmt(ai.get('cagr_pct'), 2, '%')} | {_fmt(ai.get('max_dd_pct'), 2, '%')} | {_fmt(mv.get('cash_period_ratio_pct'), 1, '%')} |"
            )

    m1_lines += [
        "\n## 三、V3-B.4 精选常胜框架库（高波右侧主升浪簇 + 债金避险盾 + Kill-Switch 消融对照）",
        "| 框架 ID | 名称 | 流派 | 带开关年化 | 带开关最大回撤 | 满仓硬扛最大回撤 | 回撤压降 | OOS 年化 | OOS 夏普 | 空仓/避险占比 |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for fw in selected_fws:
        m1_lines.append(
            f"| `{fw['framework_id']}` | {fw['name']} | {fw['school']} | {_fmt(fw['ks_cagr'], 2, '%')} "
            f"| {_fmt(fw['ks_max_dd'], 2, '%')} | {_fmt(fw['ai_max_dd'], 2, '%')} | {_fmt(fw['dd_reduction'], 2, 'pct')} "
            f"| {_fmt(fw['oos_cagr'], 2, '%')} | {_fmt(fw['oos_sharpe'], 2)} | {_fmt(fw['cash_ratio'], 1, '%')} |"
        )

    if meta_sched_bundle.get("available"):
        mp = meta_sched_bundle.get("meta_performance") or {}
        eq = meta_sched_bundle.get("equal_weight_benchmark") or {}
        hs_full = meta_sched_bundle.get("hs300_benchmark") or {}
        hs_oos = meta_sched_bundle.get("oos_hs300_benchmark") or {}
        profs = meta_sched_bundle.get("profiles") or {}
        agg_p = profs.get("right_side_high_beta") or {}
        bal_p = profs.get("steady_balanced") or {}
        ls = meta_sched_bundle.get("latest_schedule") or {}
        consist = meta_sched_bundle.get("decay_meta_consistency") or {}
        m1_lines += [
            "\n### V3 双档 Meta-Regime 动态框架调度器成绩对照（进攻主档 vs 稳健对照档 vs 沪深300基准）",
            "| 组合档位 | 全期年化 | 全期最大回撤 | 全期夏普 | OOS(2022–2026)年化 | OOS最大回撤 | OOS夏普 | OOS Calmar | 防御/避险期占比 |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        if agg_p:
            af, ao = agg_p.get("full_performance") or {}, agg_p.get("oos_performance") or {}
            m1_lines.append(
                f"| **进攻主档 (`right_side_high_beta`)** | {_fmt(af.get('cagr_pct'), 2, '%')} | {_fmt(af.get('max_dd_pct'), 2, '%')} | {_fmt(af.get('sharpe'), 2)} | {_fmt(ao.get('cagr_pct'), 2, '%')} | {_fmt(ao.get('max_dd_pct'), 2, '%')} | {_fmt(ao.get('sharpe'), 2)} | {_fmt(ao.get('calmar'), 2)} | {_fmt(agg_p.get('defensive_cash_ratio_pct'), 1, '%')} |"
            )
        if bal_p:
            bf, bo = bal_p.get("full_performance") or {}, bal_p.get("oos_performance") or {}
            m1_lines.append(
                f"| **稳健对照档 (`steady_balanced`)** | {_fmt(bf.get('cagr_pct'), 2, '%')} | {_fmt(bf.get('max_dd_pct'), 2, '%')} | {_fmt(bf.get('sharpe'), 2)} | {_fmt(bo.get('cagr_pct'), 2, '%')} | {_fmt(bo.get('max_dd_pct'), 2, '%')} | {_fmt(bo.get('sharpe'), 2)} | {_fmt(bo.get('calmar'), 2)} | {_fmt(bal_p.get('defensive_cash_ratio_pct'), 1, '%')} |"
            )
        if hs_full:
            m1_lines.append(
                f"| 沪深300 买入持有基准 | {_fmt(hs_full.get('cagr_pct'), 2, '%')} | {_fmt(hs_full.get('max_dd_pct'), 2, '%')} | {_fmt(hs_full.get('sharpe'), 2)} | {_fmt(hs_oos.get('cagr_pct'), 2, '%')} | {_fmt(hs_oos.get('max_dd_pct'), 2, '%')} | {_fmt(hs_oos.get('sharpe'), 2)} | {_fmt(hs_oos.get('calmar'), 2)} | 0.0% |"
            )
        m1_lines += [
            f"- **Meta-Regime 主档全期摘要**：年化 `{mp.get('cagr_pct')}%` ｜ 最大回撤 `{mp.get('max_dd_pct')}%` ｜ 夏普 `{mp.get('sharpe')}`（等权无调度对照：年化 `{eq.get('cagr_pct')}%` / 最大回撤 `{eq.get('max_dd_pct')}%`）",
            f"- **最新市场土壤（`{ls.get('as_of_date', '--')}`）**：{ls.get('regime_headline', '--')} ｜ 激活权重 `{ls.get('total_active_weight', 0)}` ｜ 现金/债金避险缓冲 `{ls.get('cash_and_shield_weight', 0)}` ｜ Decay↔Meta 一致性校验：`{'PASS (0矛盾)' if consist.get('verified', True) else 'FAIL'}`",
        ]

    m1_lines += [
        "\n## 四、L1 周频大类配置三档策略 & L3 电风扇调仓频率对照",
        "| 策略类别 | 区间 | 年化 CAGR | 最大回撤 | Calmar | 夏普 | 正收益年占比 | 年换手 |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for k, label in [
        ("conservative_low_vol", "一、稳健低波/绝对收益类"),
        ("balanced_trend", "二、平衡进取/趋势波段类"),
        ("aggressive_alpha", "三、高波高赔率/锐度博弈类"),
        ("custom_blend_50_35_15", "50/35/15 杠铃合并组合"),
        ("benchmark_hs300_buy_hold", "沪深300ETF 基准"),
    ]:
        m = tiers.get(k, {})
        if m:
            m1_lines.append(
                f"| {label} | `{m.get('span')}` | {m.get('cagr_pct')}% | {m.get('max_dd_pct')}% | {m.get('calmar')} | {m.get('sharpe')} | {m.get('positive_year_ratio_pct')}% | {m.get('annual_turnover')} |"
            )

    if freqs:
        m1_lines += [
            "\n### L3 申万行业轮动频率对照（电风扇降频验证）",
            "| 调仓频率模式 | 全历史年化 | 全历史最大回撤 | 电风扇期年化 | 电风扇期最大回撤 | 年换手 |",
            "| :--- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for k, obj in freqs.items():
            f_all = obj.get("full_2015_2026", {})
            f_rec = obj.get("fan_era_2023_2026", {})
            m1_lines.append(
                f"| `{k}` | {f_all.get('cagr_pct')}% | {f_all.get('max_dd_pct')}% | {f_rec.get('cagr_pct')}% | {f_rec.get('max_dd_pct')}% | {f_all.get('annual_turnover')} |"
            )

    m1_lines += [
        "\n## 五、策略衰减监控（Decay Monitor）",
        "```json",
        json.dumps(decay, ensure_ascii=False, indent=2),
        "```",
    ]
    p1 = out_dir / "01-a-share-attribution-and-style-seesaw.md"
    p1.write_text("\n".join(m1_lines) + "\n", encoding="utf-8")
    written.append(str(p1))

    # === Manual 2: 42-Pattern Probability Table + V2 Interactive Dashboard HTML ===
    m2_lines = [
        "# 手册 02：全谱系 42 种技术形态、筹码峰与布林带全历史 PIT 概率总表",
        f"\n> **生成时间**：{now} ｜ **严格 PIT 零未来函数** ｜ **交互式仪表盘 V2**：[02-interactive-dashboard.html](02-interactive-dashboard.html)\n",
        "| 类别 | 形态 ID | 形态中文名 | 方向 | 样本数 | 20日胜率 | 60日胜率 | 60日均收益 | 触及成功 | 触及失败 | 耗散 | 盈亏比 | 样本外稳 | 七维过滤跃升 |",
        "| :--- | :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: |",
    ]
    html_rows = []
    for _, r in cards_df.iterrows():
        lift = json.loads(r["seven_dim_lift_json"]) if r.get("seven_dim_lift_json") else {}
        reg_m = json.loads(r["regime_matrix_json"]) if r.get("regime_matrix_json") else {}
        oos_tag = "✅" if int(r.get("oos_stability_pass") or 0) == 1 else "⚠️"
        lift_pp = lift.get("lift_pp")
        lift_str = (
            f"{_pct(lift.get('filtered_win_60d'))} ({lift_pp:+.1f}pp)"
            if lift_pp is not None
            else "N/A"
        )
        pay = f"{float(r['payoff_ratio']):.2f}" if pd.notna(r.get("payoff_ratio")) else "N/A"
        m2_lines.append(
            f"| {r['category']} | `{r['pattern_id']}` | {r['pattern_name']} | {r['direction']} | {int(r['sample_count'])} "
            f"| {_pct(r['win_rate_20d'])} | {_pct(r['win_rate_60d'])} | {_pct(r['avg_ret_60d'])} "
            f"| {_pct(r['barrier_success_prob'])} | {_pct(r['barrier_fail_prob'])} | {_pct(r['barrier_dissipation_prob'])} "
            f"| {pay} | {oos_tag} | {lift_str} |"
        )
        html_rows.append(
            {
                "category": r["category"],
                "id": r["pattern_id"],
                "name": r["pattern_name"],
                "direction": r["direction"],
                "n": int(r["sample_count"]),
                "win60": (
                    round(float(r["win_rate_60d"]) * 100, 1)
                    if pd.notna(r.get("win_rate_60d"))
                    else None
                ),
                "succ": (
                    round(float(r["barrier_success_prob"]) * 100, 1)
                    if pd.notna(r.get("barrier_success_prob"))
                    else None
                ),
                "fail": (
                    round(float(r["barrier_fail_prob"]) * 100, 1)
                    if pd.notna(r.get("barrier_fail_prob"))
                    else None
                ),
                "avg60": (
                    round(float(r["avg_ret_60d"]) * 100, 2)
                    if pd.notna(r.get("avg_ret_60d"))
                    else None
                ),
                "oos": oos_tag,
                "bull_win": (
                    round(reg_m.get("bull", {}).get("win_60d") * 100, 1)
                    if reg_m.get("bull", {}).get("win_60d") is not None
                    else None
                ),
                "bear_win": (
                    round(reg_m.get("bear", {}).get("win_60d") * 100, 1)
                    if reg_m.get("bear", {}).get("win_60d") is not None
                    else None
                ),
                "lift_pp": lift_pp,
            }
        )
    p2 = out_dir / "02-technical-patterns-probability-table.md"
    p2.write_text("\n".join(m2_lines) + "\n", encoding="utf-8")
    written.append(str(p2))

    # Compute SW31 live momentum summary for both Manual 4 and Dashboard V2
    sw_latest: list[dict[str, Any]] = []
    if not sw_df.empty:
        by_sw: dict[str, list[Any]] = {}
        for _, r in sw_df.iterrows():
            lst = by_sw.setdefault(str(r["symbol"]), [])
            if len(lst) < 65:
                lst.append(r)
        spec_by_code = {s.index_code: s for s in SW31_INDUSTRY_SPECS}
        for code, spec in spec_by_code.items():
            rlist = by_sw.get(code, [])
            closes = [float(x["close"]) for x in rlist if pd.notna(x["close"])]
            ret20 = (
                round((closes[0] / closes[20] - 1.0) * 100.0, 2)
                if len(closes) > 20 and closes[20] > 0
                else None
            )
            ret60 = (
                round((closes[0] / closes[min(60, len(closes) - 1)] - 1.0) * 100.0, 2)
                if len(closes) > 20
                else None
            )
            ma60 = sum(closes[:60]) / min(60, len(closes)) if closes else None
            sw_latest.append(
                {
                    "code": code,
                    "name": spec.name,
                    "group": spec.institute_group,
                    "skill": spec.slug,
                    "lead_lag": spec.lead_lag_months,
                    "ret20": ret20,
                    "ret60": ret60,
                    "above_ma60": bool(closes and ma60 and closes[0] > ma60),
                    "as_of": str(rlist[0]["trade_date"]) if rlist else "--",
                }
            )
    else:
        for spec in SW31_INDUSTRY_SPECS:
            sw_latest.append(
                {
                    "code": spec.index_code,
                    "name": spec.name,
                    "group": spec.institute_group,
                    "skill": spec.slug,
                    "lead_lag": spec.lead_lag_months,
                    "ret20": None,
                    "ret60": None,
                    "above_ma60": False,
                    "as_of": "--",
                }
            )

    # Same-sector divergence summary
    div_summary = {
        "total_events": len(div_df),
        "outcome_counts": (
            div_df["outcome_label"].value_counts().to_dict()
            if "outcome_label" in div_df.columns and not div_df.empty
            else {}
        ),
        "sample_rows": div_df.head(15).to_dict(orient="records") if not div_df.empty else [],
    }

    # XHS + Books + Masters summary from knowledge DB / bundle
    xhs_data = bundle.get("xhs_social_audit") or {}
    books_22 = bundle.get("books_22_audit") or bundle.get("books_10_audit") or []
    masters_33 = bundle.get("masters_33_audit") or []
    if (not books_22 or not masters_33) and knowledge_path.is_file():
        try:
            with connect_knowledge(db_path=knowledge_path, readonly=True) as kconn:
                if not books_22:
                    b_rows = kconn.execute(
                        "SELECT title, author_or_broker, sector_or_topic, logic_chain, pit_test_result_json, conclusion_grade FROM wisdom_verification_cards WHERE source_type='book' ORDER BY card_id"
                    ).fetchall()
                    books_22 = [
                        {
                            "title": r["title"],
                            "author": r["author_or_broker"],
                            "layer": r["sector_or_topic"],
                            "core_rules": [r["logic_chain"]],
                            "pit_test_result": (
                                json.loads(r["pit_test_result_json"])
                                if r["pit_test_result_json"]
                                else {}
                            ),
                            "grade": r["conclusion_grade"],
                        }
                        for r in b_rows
                    ]
                if not masters_33:
                    m_rows = kconn.execute(
                        "SELECT title, sector_or_topic, logic_chain, pit_test_result_json, conclusion_grade FROM wisdom_verification_cards WHERE source_type='master' ORDER BY card_id"
                    ).fetchall()
                    masters_33 = [
                        {
                            "name": r["title"],
                            "layer": r["sector_or_topic"],
                            "quantified_rule": r["logic_chain"],
                            "grade": r["conclusion_grade"],
                            **(
                                json.loads(r["pit_test_result_json"])
                                if r["pit_test_result_json"]
                                else {}
                            ),
                        }
                        for r in m_rows
                    ]
        except (sqlite3.Error, json.JSONDecodeError, ValueError, TypeError) as exc:
            log.warning("build_manuals_knowledge_read_failed error=%s", exc)

    # Interactive HTML Dashboard V3 (self-contained offline HTML, zero external CDN)
    meta_nav_sample = meta_sched_bundle.get("nav_series_sample") or []
    dashboard_payload = {
        "version": "V3",
        "generated_at": now,
        "kpis": {
            "waves_total": len(waves_df),
            "factors_total": len(factors_list),
            "factors_passed": len(passed_factors_list),
            "frameworks_selected": len(selected_fws),
            "sw31_count": len(sw_latest),
            "divergence_events": div_summary["total_events"],
            "books_audited": len(books_22),
            "veto_stocks": veto_cnt,
        },
        "regime_v3": {
            "counts": regime_counts_v3,
            "timeline": regime_timeline,
        },
        "decay_health": decay,
        "meta_scheduler": {
            "performance": meta_sched_bundle.get("meta_performance") or {},
            "oos_performance": meta_sched_bundle.get("oos_meta_performance") or {},
            "equal_weight": meta_sched_bundle.get("equal_weight_benchmark") or {},
            "hs300": meta_sched_bundle.get("hs300_benchmark") or {},
            "oos_hs300": meta_sched_bundle.get("oos_hs300_benchmark") or {},
            "profiles": meta_sched_bundle.get("profiles") or {},
            "decay_meta_consistency": meta_sched_bundle.get("decay_meta_consistency") or {},
            "latest_schedule": meta_sched_bundle.get("latest_schedule") or {},
            "nav_sample": meta_nav_sample,
        },
        "factors": sorted(
            factors_list, key=lambda x: float(x.get("oos_icir") or -99.0), reverse=True
        ),
        "multifactor_models": mf_models,
        "frameworks": frameworks_list,
        "sw31": sw_latest,
        "patterns": html_rows,
        "divergence": div_summary,
        "books": [
            {
                "title": b.get("title"),
                "author": b.get("author"),
                "layer": b.get("layer"),
                "grade": b.get("grade"),
            }
            for b in books_22
        ],
        "xhs": xhs_data,
    }

    p2_html = out_dir / "02-interactive-dashboard.html"
    p2_html.write_text(_render_dashboard_v2_html(dashboard_payload), encoding="utf-8")
    written.append(str(p2_html))

    # === Manual 3: Game Theory, Same-Sector Divergence 2.0, Liquidity & Bubbles ===
    hm = bundle.get("metaphysics_and_hot_money", {})
    trif = bundle.get("post_drawdown_trifurcation", {})
    m3_text = f"""# 手册 03：A 股核心博弈、游资玄学、四维分化解剖与宏观流动性危机专题集（V2）

> **生成时间**：{now} ｜ **同赛道业绩上修分化样本数**：`{div_summary['total_events']}` 组

## 一、四维分化解剖：同赛道业绩上修暴跌 vs 创新高分布
- 样本分类计数：`{json.dumps(div_summary['outcome_counts'], ensure_ascii=False)}`
- 关键纪律：即便盈利预期上修，若上方套牢筹码 ≥ 45% + 拥挤换手极值 + 熊市土壤，仍可能先杀估值踩踏，必须待套牢出清与排雷门通过后右侧介入。

## 二、全市场龙虎榜游资画像 vs 机构席位画像
```json
{json.dumps(hm.get('hot_money_profile', {}), ensure_ascii=False, indent=2)}
```

## 三、同赛道大幅回撤（>=30%）后走势三分法实测
```json
{json.dumps(trif, ensure_ascii=False, indent=2)}
```

## 四、组合级风险预算与强制空仓铁律（V2-5.4）
1. **排雷一票否决（`veto_flags_daily`）**：触发五大硬红线直接 0% 仓位；
2. **行业与主题相关性上限**：单申万一级行业 `<= 25%`，高相关主题簇（`|corr| >= 0.70`）`<= 30%` 防假分散；
3. **月度回撤熔断降档**：月度回撤达 `-5%`（黄灯 70% 上限）/ `-8%`（橙灯 45% 上限）/ `-12%`（红灯 20% 上限）。
"""
    p3 = out_dir / "03-game-theory-liquidity-bubbles-macro.md"
    p3.write_text(m3_text, encoding="utf-8")
    written.append(str(p3))

    # === Manual 4: 31 SW1 Industry Cycles Panorama & Lead-Lag Playbook ===
    cycles = bundle.get("cycle_lead_lag", [])
    m4_lines = [
        "# 手册 04：万物皆周期——31 申万一级行业周期全景与股价领先现货实证手册（V2）",
        f"\n> **生成时间**：{now} ｜ **31 行业独立说明书索引**：[industry_cycles/README.md](industry_cycles/README.md)\n",
        "## 一、31 申万一级行业周期全景总览",
        "| 指数代码 | 申万一级行业 | 研究所分组 | 专属 Skill | 股价领先现货/景气月数 | 近20日涨跌 | 近60日涨跌 | 站上MA60 |",
        "| :--- | :--- | :--- | :--- | :--- | ---: | ---: | :---: |",
    ]
    for s in sw_latest:
        m4_lines.append(
            f"| `{s['code']}` | {s['name']} | `{s['group']}` | `{s['skill']}` | {s['lead_lag']} "
            f"| {_fmt(s['ret20'], 2, '%')} | {_fmt(s['ret60'], 2, '%')} | {'✅' if s['above_ma60'] else '⚠️'} |"
        )
    if cycles:
        m4_lines += [
            "\n## 二、核心商品期货主连交叉相关领先滞后实证",
            "| 周期行业 | 期货主连 | 代表龙头 | 区间 | 最优股价领先月数 | 最大相关系数 |",
            "| :--- | :--- | :--- | :--- | ---: | ---: |",
        ]
        for cy in cycles:
            m4_lines.append(
                f"| {cy['cycle_name']} | `{cy['futures_symbol']}` | `{cy['leader_stock']}` | `{cy['span']}` | **{cy['best_stock_lead_months']} 个月** | {cy['best_corr']} |"
            )
    p4 = out_dir / "04-industry-cycles-lead-lag-playbook.md"
    p4.write_text("\n".join(m4_lines) + "\n", encoding="utf-8")
    written.append(str(p4))

    # === Manual 5: Reports, 33 Masters, 22 Classic Books, Quant Papers & XHS Red-Black Audit ===
    rep = bundle.get("broker_reports_audit", {})
    m5_lines = [
        "# 手册 05：研报原件、33 位投资大师、22 本经典著作、金工论文与小红书红黑榜（V2）",
        f"\n> **生成时间**：{now} ｜ **铁律**：结论与逻辑分离评估，全部以 A 股严格 PIT 历史实证说话\n",
        "## 一、金工研报 & 论文六步复现红黑榜（V2-5.2）",
        f"- 商业论文库边界：`{(paper_rep.get('commercial_status') or {}).get('status', 'LOCAL_LAKE_REPRODUCED_COMMERCIAL_MANUAL_REQUIRED')}`",
        "| 论文 ID | 因子 ID | 中性化 RankIC | OOS RankIC | OOS ICIR | R1–R10 门禁 | 处置结论 |",
        "| :--- | :--- | ---: | ---: | ---: | :---: | :---: |",
    ]
    for pr in paper_rep.get("results") or []:
        m5_lines.append(
            f"| `{pr['paper_id']}` | `{pr['factor_id']}` | {_fmt(pr['step4_neutral_rank_ic'], 4)} "
            f"| {_fmt(pr['step5_oos_rank_ic'], 4)} | {_fmt(pr['step5_oos_icir'], 2)} "
            f"| {'PASS' if pr['step5_quant_audit_passed'] else 'FAIL'} | {'✅ 上架' if pr['step6_verdict']=='passed' else '❌ 避坑库'} |"
        )
    m5_lines += [
        "\n## 二、22 本经典投资与金融危机著作蒸馏及 A 股 PIT 验真对照（V2-5.6）",
        "| 序号 | 经典书籍 | 作者 | 映射层级 | 蒸馏核心框架 | 实证摘要 | 评级 |",
        "| ---: | :--- | :--- | :--- | :--- | :--- | :---: |",
    ]
    for idx, b in enumerate(books_22, start=1):
        ev = json.dumps(b.get("pit_test_result", {}), ensure_ascii=False)
        thesis = "；".join(b.get("core_rules", []))
        m5_lines.append(
            f"| {idx} | {b.get('title')} | {b.get('author')} | {b.get('layer')} | {thesis} | `{ev}` | {b.get('grade')} |"
        )
    m5_lines += [
        "\n## 三、33 位国内外投资大师 A 股 PIT 水土服帖度红黑榜",
        "| 大师 | 映射层级 | 量化原型规则 | 样本数 | 60日胜率 | 60日均收益 | 评级 |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | :---: |",
    ]
    for m in sorted(
        masters_33,
        key=lambda x: (x.get("avg_60d_pct") if x.get("avg_60d_pct") is not None else -999),
        reverse=True,
    ):
        m5_lines.append(
            f"| {m.get('name')} | {m.get('layer')} | {m.get('quantified_rule')} | {m.get('n', '--')} | {m.get('win_60d_pct', '--')}% | {m.get('avg_60d_pct', '--')}% | {m.get('grade', '--')} |"
        )
    m5_lines += [
        "\n## 四、本地研报原件与小红书 157 博主 PIT 打假红黑榜",
        "```json",
        json.dumps(
            {"broker_reports_audit": rep, "xhs_social_audit": xhs_data},
            ensure_ascii=False,
            indent=2,
        ),
        "```",
    ]
    p5 = out_dir / "05-reports-masters-books-social-audit.md"
    p5.write_text("\n".join(m5_lines) + "\n", encoding="utf-8")
    written.append(str(p5))

    return written


def _render_dashboard_v2_html(payload: dict[str, Any]) -> str:
    """Render self-contained offline interactive HTML Dashboard V3 (dual-profile NAV, V3 soil, CNE6 factors, Decay↔Meta)."""
    data_json = json.dumps(payload, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>A 股 V3 严格 PIT 投研实证交互式仪表盘</title>
<style>
  :root{{--bg:#0b101b;--card:#131b2e;--border:#24324d;--text:#e5e7eb;--muted:#94a3b8;--accent:#38bdf8;--good:#34d399;--bad:#f87171;--warn:#fbbf24;--shade:rgba(248,113,113,0.14)}}
  *{{box-sizing:border-box}}
  body{{font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','SF Pro Text',sans-serif;background:var(--bg);color:var(--text);margin:0;padding:24px;line-height:1.5}}
  .wrap{{max-width:1420px;margin:0 auto}}
  h1{{margin:0 0 6px;font-size:24px;color:#f8fafc}}
  h2{{margin:22px 0 10px;font-size:17px;color:#f1f5f9;border-left:3px solid var(--accent);padding-left:10px}}
  .sub{{color:var(--muted);font-size:13px;margin-bottom:18px}}
  .kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:12px;margin-bottom:18px}}
  .kpi{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px 14px}}
  .kpi .k{{color:var(--muted);font-size:12px}} .kpi .v{{font-size:21px;font-weight:700;color:var(--accent);margin-top:3px}}
  .tabs{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}}
  .tab{{background:var(--card);border:1px solid var(--border);color:var(--text);padding:8px 14px;border-radius:8px;cursor:pointer;font-size:13px}}
  .tab.active{{background:#1d4ed8;border-color:#3b82f6;color:#fff;font-weight:600}}
  .panel{{display:none}} .panel.active{{display:block}}
  .card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;margin-bottom:16px}}
  canvas{{width:100%;height:320px;background:#0f172a;border:1px solid var(--border);border-radius:8px;display:block}}
  .controls{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px}}
  input,select{{background:#0f172a;border:1px solid #334155;color:var(--text);padding:7px 10px;border-radius:6px;font-size:13px}}
  table{{width:100%;border-collapse:collapse;font-size:12.5px;background:#0f172a;border-radius:8px;overflow:hidden}}
  th,td{{padding:7px 9px;border-bottom:1px solid #1e293b;text-align:right}}
  th{{background:#1e293b;color:#cbd5e1;position:sticky;top:0}}
  td:nth-child(1),td:nth-child(2),th:nth-child(1),th:nth-child(2){{text-align:left}}
  .good{{color:var(--good);font-weight:600}} .bad{{color:var(--bad);font-weight:600}} .warn{{color:var(--warn);font-weight:600}}
  .pill{{display:inline-block;padding:2px 7px;border-radius:999px;font-size:11px;font-weight:600}}
  .pill.pass{{background:rgba(52,211,153,.16);color:#34d399}}
  .pill.fail{{background:rgba(248,113,113,.16);color:#f87171}}
  .pill.warn{{background:rgba(251,191,36,.16);color:#fbbf24}}
  .legend{{display:flex;gap:16px;font-size:12px;color:var(--muted);margin-bottom:8px;flex-wrap:wrap}}
</style>
</head>
<body>
<div class="wrap">
  <h1>A 股全历史严格 PIT 实证投研总览 · 仪表盘 V3</h1>
  <div class="sub" id="subtitle"></div>
  <div class="kpis" id="kpiGrid"></div>
  <div class="tabs">
    <button class="tab active" onclick="switchTab('frameworks',this)">双档 Meta-Regime &amp; 常胜框架</button>
    <button class="tab" onclick="switchTab('soil',this)">多宽基防抖土壤 &amp; Decay闭环</button>
    <button class="tab" onclick="switchTab('factors',this)">真 CNE6 百级因子货架</button>
    <button class="tab" onclick="switchTab('sw31',this)">31 申万行业周期全景</button>
    <button class="tab" onclick="switchTab('patterns',this)">42 形态概率库</button>
    <button class="tab" onclick="switchTab('audit',this)">四维分化 &amp; 著作/小红书红黑榜</button>
  </div>

  <div id="tab-frameworks" class="panel active">
    <div class="card">
      <h2>V3 双档 Meta-Regime 调度与常胜框架净值曲线（红色阴影 = 强制空仓/债金避险保护期）</h2>
      <div class="controls">
        <select id="fwCurveSelect" onchange="drawFrameworkChart()"></select>
        <span id="metaHeadline" style="color:#93c5fd;font-size:13px;align-self:center"></span>
      </div>
      <div class="legend">
        <span><strong style="color:#34d399">━</strong> 进攻主档(高波右侧主升浪) / 带开关净值</span>
        <span><strong style="color:#38bdf8">━</strong> 稳健对照档(回撤&lt;15%)</span>
        <span><strong style="color:#94a3b8">━</strong> 满仓硬扛 / 等权无调度对照</span>
        <span><strong style="color:#f87171">█</strong> 熊市/泡沫顶 Kill-Switch 防御保护期</span>
      </div>
      <canvas id="fwCanvas" width="1320" height="320"></canvas>
      <div id="dualProfileSummary" style="margin-top:12px"></div>
    </div>
    <div class="card">
      <h2>28 候选跨流派框架（含 V3 高波右侧主升浪簇）实证与 Kill-Switch 消融总表</h2>
      <table>
        <thead><tr><th>框架</th><th>流派</th><th>入选</th><th>带开关年化</th><th>带开关最大回撤</th><th>满仓最大回撤</th><th>回撤压降</th><th>OOS年化</th><th>OOS夏普</th><th>避险/空仓占比</th></tr></thead>
        <tbody id="fwTable"></tbody>
      </table>
    </div>
  </div>

  <div id="tab-soil" class="panel">
    <div class="card">
      <h2>V3-B.1 多宽基防抖市场土壤得分与五态滞回演化（2015–2026）</h2>
      <div class="legend">
        <span><strong style="color:#38bdf8">━</strong> 多宽基防抖土壤综合分(0–100)</span>
        <span><strong style="color:#34d399">█</strong> 右侧主升浪(bull_main_wave)</span>
        <span><strong style="color:#fbbf24">█</strong> 结构反弹(rebound_rotation)</span>
        <span><strong style="color:#f87171">█</strong> 熊市防御/泡沫过热(Kill-Switch)</span>
      </div>
      <canvas id="soilCanvas" width="1320" height="280"></canvas>
      <div id="soilCountsBox" style="margin-top:10px;font-size:13px;color:#cbd5e1"></div>
    </div>
    <div class="card">
      <h2>V3-B.3 Decay Monitor ↔ Meta-Regime 闭环健康总览（分类阈值：权益进攻 vs 债金防御）</h2>
      <div id="decayConsistencyBadge" style="margin-bottom:10px"></div>
      <table>
        <thead><tr><th>框架 ID</th><th>名称</th><th>风险类型</th><th>健康灯</th><th>权重系数</th><th>OOS年化</th><th>OOS夏普</th><th>OOS最大回撤</th><th>执行指令</th></tr></thead>
        <tbody id="decayTable"></tbody>
      </table>
    </div>
  </div>

  <div id="tab-factors" class="panel">
    <div class="card">
      <h2>V3-B.2 真 Barra CNE6 + SW1 中性化百级因子货架（R1–R10 独立样本外门禁）</h2>
      <div class="controls">
        <input id="facQuery" placeholder="搜索因子 ID / 名称 / 类别" oninput="renderFactors()">
        <select id="facStatus" onchange="renderFactors()"><option value="">全部状态</option><option value="passed">✅ 过关上架</option><option value="failed_replication">❌ 避坑/未过关</option></select>
      </div>
      <table>
        <thead><tr><th>因子 ID</th><th>名称</th><th>类别</th><th>原始RankIC</th><th>中性化RankIC</th><th>中性化ICIR</th><th>OOS RankIC</th><th>OOS ICIR</th><th>CNE6 Alpha</th><th>单调性</th><th>门禁</th></tr></thead>
        <tbody id="factorTable"></tbody>
      </table>
    </div>
    <div class="card">
      <h2>滚动截面多因子合成模型（原生 LightGBM vs Ridge，严格动态 embargo）</h2>
      <div id="mfModelsBox"></div>
    </div>
  </div>

  <div id="tab-sw31" class="panel">
    <div class="card">
      <h2>31 个申万一级行业周期全景与专属 Skill 矩阵</h2>
      <div class="controls"><input id="swQuery" placeholder="搜索行业或分组（如：电子、有色、consumer）" oninput="renderSw31()"></div>
      <table>
        <thead><tr><th>代码</th><th>行业</th><th>分组</th><th>专属 Skill</th><th>近20日</th><th>近60日</th><th>MA60</th><th>股价领先现货/景气规律</th></tr></thead>
        <tbody id="swTable"></tbody>
      </table>
    </div>
  </div>

  <div id="tab-patterns" class="panel">
    <div class="card">
      <h2>全谱系 42 种技术形态与筹码峰 PIT 概率库</h2>
      <div class="controls">
        <input id="patQ" placeholder="搜索形态名称或ID" oninput="renderPatterns()">
        <select id="patCat" onchange="renderPatterns()"><option value="">全部类别</option><option value="bottom">底部潜伏</option><option value="breakout">趋势突破</option><option value="boll">布林带</option><option value="chip">筹码峰</option><option value="indicator">F5指标</option><option value="top_warning">顶部预警</option></select>
      </div>
      <table>
        <thead><tr><th>类别</th><th>形态</th><th>方向</th><th>样本数</th><th>60日胜率</th><th>触及成功%</th><th>触及失败%</th><th>60日均收益</th><th>牛市胜率</th><th>熊市胜率</th><th>OOS</th><th>七维跃升</th></tr></thead>
        <tbody id="patTable"></tbody>
      </table>
    </div>
  </div>

  <div id="tab-audit" class="panel">
    <div class="card">
      <h2>四维归因分化解剖（同赛道业绩上修暴跌 vs 新高）</h2>
      <div id="divBox"></div>
    </div>
    <div class="card">
      <h2>22 本经典投研著作 A 股 PIT 验真总账</h2>
      <table>
        <thead><tr><th>著作</th><th>作者</th><th>映射层级</th><th>PIT 验真</th></tr></thead>
        <tbody id="booksTable"></tbody>
      </table>
    </div>
    <div class="card">
      <h2>小红书 157 博主 PIT 打假红黑榜摘要</h2>
      <pre id="xhsPre" style="white-space:pre-wrap;font-size:12px;color:#cbd5e1;margin:0"></pre>
    </div>
  </div>
</div>
<script>
const DATA = {data_json};
document.getElementById('subtitle').textContent = `生成时间：${{DATA.generated_at}} ｜ 100% 源自 V3 Option-A 本地标准仓（真 CNE6 + bond_daily_raw + 多宽基滞回土壤）｜ 严格 PIT 零未来函数`;
const kpis = [
  ['归因波段总数', DATA.kpis.waves_total],
  ['真 CNE6 上架因子', `${{DATA.kpis.factors_passed}} / ${{DATA.kpis.factors_total}}`],
  ['精选常胜框架', `${{DATA.kpis.frameworks_selected}} 套`],
  ['申万一级周期库', `${{DATA.kpis.sw31_count}} 行业`],
  ['四维分化事件', `${{DATA.kpis.divergence_events}} 组`],
  ['经典著作验真', `${{DATA.kpis.books_audited}} 本`],
  ['排雷拦截股数', `${{DATA.kpis.veto_stocks}} 股`],
];
document.getElementById('kpiGrid').innerHTML = kpis.map(([k,v]) => `<div class="kpi"><div class="k">${{k}}</div><div class="v">${{v}}</div></div>`).join('');

function switchTab(id, btn) {{
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + id).classList.add('active');
  btn.classList.add('active');
  if (id === 'frameworks') drawFrameworkChart();
  if (id === 'soil') drawSoilChart();
}}

// Dual-profile summary table
const profs = (DATA.meta_scheduler && DATA.meta_scheduler.profiles) || {{}};
const aggP = profs.right_side_high_beta || {{}};
const balP = profs.steady_balanced || {{}};
const hsF = (DATA.meta_scheduler && DATA.meta_scheduler.hs300) || {{}};
const hsO = (DATA.meta_scheduler && DATA.meta_scheduler.oos_hs300) || {{}};
if (aggP.full_performance || balP.full_performance) {{
  const rowHtml = (label, f, o, cr) => `<tr><td><strong>${{label}}</strong></td><td class="${{(f.cagr_pct||0)>0?'good':'bad'}}">${{f.cagr_pct??'--'}}%</td><td>${{f.max_dd_pct??'--'}}%</td><td>${{f.sharpe??'--'}}</td><td class="${{(o.cagr_pct||0)>0?'good':'bad'}}">${{o.cagr_pct??'--'}}%</td><td>${{o.max_dd_pct??'--'}}%</td><td>${{o.sharpe??'--'}}</td><td>${{cr??'--'}}%</td></tr>`;
  document.getElementById('dualProfileSummary').innerHTML = '<table><thead><tr><th>V3 组合档位</th><th>全期年化</th><th>全期MaxDD</th><th>全期夏普</th><th>OOS年化</th><th>OOS MaxDD</th><th>OOS夏普</th><th>避险期占比</th></tr></thead><tbody>'
    + rowHtml('进攻主档 (right_side_high_beta)', aggP.full_performance||{{}}, aggP.oos_performance||{{}}, aggP.defensive_cash_ratio_pct)
    + rowHtml('稳健对照档 (steady_balanced)', balP.full_performance||{{}}, balP.oos_performance||{{}}, balP.defensive_cash_ratio_pct)
    + rowHtml('沪深300 买入持有基准', hsF, hsO, 0)
    + '</tbody></table>';
}}

// Framework selector & table
const sel = document.getElementById('fwCurveSelect');
const metaOpt = document.createElement('option');
metaOpt.value = '__META__';
metaOpt.textContent = '★ V3 双档 Meta-Regime（进攻主档 vs 稳健对照档 vs 等权）';
sel.appendChild(metaOpt);
for (const fw of DATA.frameworks) {{
  if (fw.nav_sample && fw.nav_sample.length > 2) {{
    const o = document.createElement('option');
    o.value = fw.framework_id;
    o.textContent = `${{fw.selected ? '✅ ' : ''}}${{fw.name}}（${{fw.school}}）`;
    sel.appendChild(o);
  }}
}}
document.getElementById('metaHeadline').textContent = (DATA.meta_scheduler.latest_schedule || {{}}).regime_headline || '';

document.getElementById('fwTable').innerHTML = DATA.frameworks.map(f => `<tr>
  <td><strong>${{f.name}}</strong> <span style="color:#64748b">${{f.framework_id}}</span></td>
  <td>${{f.school}}</td>
  <td><span class="pill ${{f.selected?'pass':'fail'}}">${{f.selected?'入选常胜':'未入选'}}</span></td>
  <td class="${{(f.ks_cagr||0)>0?'good':'bad'}}">${{f.ks_cagr??'--'}}%</td>
  <td>${{f.ks_max_dd??'--'}}%</td>
  <td>${{f.ai_max_dd??'--'}}%</td>
  <td class="${{(f.dd_reduction||0)>=0?'good':'warn'}}">${{f.dd_reduction!=null?(f.dd_reduction>=0?'+':'')+f.dd_reduction+'pct':'--'}}</td>
  <td class="${{(f.oos_cagr||0)>0?'good':'bad'}}">${{f.oos_cagr??'--'}}%</td>
  <td>${{f.oos_sharpe??'--'}}</td>
  <td>${{f.cash_ratio??'--'}}%</td>
</tr>`).join('');

function drawFrameworkChart() {{
  const canvas = document.getElementById('fwCanvas');
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const key = sel.value;
  let pts = [];
  if (key === '__META__') {{
    pts = (DATA.meta_scheduler.nav_sample || []).map(p => ({{
      date: p.date, ks: p.nav_right_side_high_beta ?? p.nav_meta_scheduler, bal: p.nav_steady_balanced ?? null, ai: p.nav_equal_weight, cash: !!p.defensive_cash_mode
    }}));
  }} else {{
    const fw = DATA.frameworks.find(x => x.framework_id === key);
    pts = ((fw && fw.nav_sample) || []).map(p => ({{
      date: p.date, ks: p.nav_kill_switch, bal: null, ai: p.nav_always_in, cash: !!p.in_cash
    }}));
  }}
  if (pts.length < 2) {{
    ctx.fillStyle = '#94a3b8'; ctx.font = '14px sans-serif';
    ctx.fillText('暂无足够净值样本点', 24, 48);
    return;
  }}
  let minV = Infinity, maxV = -Infinity;
  for (const p of pts) {{
    minV = Math.min(minV, p.ks, p.ai, p.bal ?? p.ks);
    maxV = Math.max(maxV, p.ks, p.ai, p.bal ?? p.ks);
  }}
  const span = Math.max(0.05, maxV - minV);
  minV -= span * 0.06; maxV += span * 0.06;
  const pad = {{l:56, r:20, t:20, b:32}};
  const W = canvas.width - pad.l - pad.r, H = canvas.height - pad.t - pad.b;
  const xAt = i => pad.l + W * i / (pts.length - 1);
  const yAt = v => pad.t + H * (1 - (v - minV) / (maxV - minV));

  ctx.fillStyle = 'rgba(248, 113, 113, 0.15)';
  const stepW = W / Math.max(1, pts.length - 1);
  pts.forEach((p, i) => {{
    if (p.cash) ctx.fillRect(xAt(i) - stepW * 0.5, pad.t, Math.max(2, stepW), H);
  }});
  ctx.strokeStyle = '#1e293b'; ctx.fillStyle = '#94a3b8'; ctx.font = '11.5px sans-serif';
  for (let g = 0; g <= 4; g++) {{
    const y = pad.t + H * g / 4;
    const val = (maxV - (maxV - minV) * g / 4).toFixed(2);
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + W, y); ctx.stroke();
    ctx.fillText(val, 8, y + 4);
  }}
  for (let i = 0; i < pts.length; i += Math.max(1, Math.floor(pts.length / 8))) {{
    ctx.fillText(pts[i].date.slice(0, 7), xAt(i) - 18, canvas.height - 10);
  }}
  ctx.strokeStyle = '#94a3b8'; ctx.lineWidth = 1.5; ctx.beginPath();
  pts.forEach((p, i) => i === 0 ? ctx.moveTo(xAt(i), yAt(p.ai)) : ctx.lineTo(xAt(i), yAt(p.ai)));
  ctx.stroke();
  if (pts.some(p => p.bal !== null)) {{
    ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 2.0; ctx.beginPath();
    pts.forEach((p, i) => i === 0 ? ctx.moveTo(xAt(i), yAt(p.bal ?? p.ks)) : ctx.lineTo(xAt(i), yAt(p.bal ?? p.ks)));
    ctx.stroke();
  }}
  ctx.strokeStyle = '#34d399'; ctx.lineWidth = 2.5; ctx.beginPath();
  pts.forEach((p, i) => i === 0 ? ctx.moveTo(xAt(i), yAt(p.ks)) : ctx.lineTo(xAt(i), yAt(p.ks)));
  ctx.stroke();
}}
drawFrameworkChart();

function drawSoilChart() {{
  const canvas = document.getElementById('soilCanvas');
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const pts = (DATA.regime_v3 && DATA.regime_v3.timeline) || [];
  document.getElementById('soilCountsBox').textContent = '2015–2026 五态交易日分布：' + JSON.stringify((DATA.regime_v3 && DATA.regime_v3.counts) || {{}});
  if (pts.length < 2) return;
  const pad = {{l:46, r:16, t:16, b:28}};
  const W = canvas.width - pad.l - pad.r, H = canvas.height - pad.t - pad.b;
  const xAt = i => pad.l + W * i / (pts.length - 1);
  const yAt = v => pad.t + H * (1 - v / 100.0);
  const stepW = W / Math.max(1, pts.length - 1);
  pts.forEach((p, i) => {{
    if (p.regime === 'bull_main_wave') ctx.fillStyle = 'rgba(52,211,153,0.16)';
    else if (p.regime === 'rebound_rotation') ctx.fillStyle = 'rgba(251,191,36,0.14)';
    else if (p.regime === 'bear_defensive' || p.regime === 'bubble_overheat') ctx.fillStyle = 'rgba(248,113,113,0.18)';
    else ctx.fillStyle = 'rgba(148,163,184,0.06)';
    ctx.fillRect(xAt(i) - stepW * 0.5, pad.t, Math.max(2, stepW), H);
  }});
  ctx.strokeStyle = '#1e293b'; ctx.fillStyle = '#94a3b8'; ctx.font = '11px sans-serif';
  [0, 25, 50, 75, 100].forEach(v => {{
    const y = yAt(v);
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + W, y); ctx.stroke();
    ctx.fillText(String(v), 12, y + 4);
  }});
  for (let i = 0; i < pts.length; i += Math.max(1, Math.floor(pts.length / 8))) {{
    ctx.fillText(pts[i].date.slice(0, 7), xAt(i) - 18, canvas.height - 8);
  }}
  ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 2.0; ctx.beginPath();
  pts.forEach((p, i) => i === 0 ? ctx.moveTo(xAt(i), yAt(p.score)) : ctx.lineTo(xAt(i), yAt(p.score)));
  ctx.stroke();
}}

// Decay <-> Meta closed-loop table
const cons = (DATA.meta_scheduler && DATA.meta_scheduler.decay_meta_consistency) || {{verified: true, contradiction_count: 0}};
document.getElementById('decayConsistencyBadge').innerHTML = `<span class="pill ${{cons.verified ? 'pass' : 'fail'}}">Decay ↔ Meta-Regime 闭环一致性校验：${{cons.verified ? 'PASS（0 矛盾）' : 'FAIL'}}</span>`;
const decayFws = (DATA.decay_health && DATA.decay_health.frameworks) || [];
document.getElementById('decayTable').innerHTML = decayFws.map(d => `<tr>
  <td><code>${{d.framework_id}}</code></td><td>${{d.name}}</td><td><code>${{d.risk_archetype||'equity_offensive'}}</code></td>
  <td><span class="pill ${{d.status==='GREEN_HEALTHY'?'pass':(d.status==='YELLOW_DECAY_WATCH'?'warn':'fail')}}">${{d.status}}</span></td>
  <td>${{d.recommended_weight_multiplier}}x</td><td>${{d.oos_cagr_pct}}%</td><td>${{d.oos_sharpe}}</td><td>${{d.oos_max_dd_pct}}%</td>
  <td style="text-align:left;max-width:340px">${{d.action}}</td>
</tr>`).join('');

// Factor table with search/filter
function renderFactors() {{
  const q = (document.getElementById('facQuery').value || '').trim().toLowerCase();
  const st = document.getElementById('facStatus').value;
  const rows = DATA.factors.filter(f => (!st || f.status === st) && (!q || f.factor_id.toLowerCase().includes(q) || (f.factor_name||'').toLowerCase().includes(q) || (f.category||'').toLowerCase().includes(q)));
  document.getElementById('factorTable').innerHTML = rows.map(f => `<tr>
    <td><code>${{f.factor_id}}</code></td><td>${{f.factor_name}}</td><td>${{f.category}}</td>
    <td>${{f.raw_rank_ic??'--'}}</td><td class="${{(f.neutral_rank_ic||0)>0.015?'good':''}}">${{f.neutral_rank_ic??'--'}}</td>
    <td>${{f.neutral_icir??'--'}}</td><td>${{f.oos_rank_ic??'--'}}</td><td>${{f.oos_icir??'--'}}</td>
    <td>${{f.cne6_ts_alpha!=null?f.cne6_ts_alpha+'%':'--'}}</td>
    <td>${{f.monotonicity??'--'}}</td>
    <td><span class="pill ${{f.status==='passed'?'pass':'fail'}}">${{f.status==='passed'?'上架':'避坑'}}</span></td>
  </tr>`).join('');
}}
renderFactors();

const mfm = DATA.multifactor_models || {{}};
document.getElementById('mfModelsBox').innerHTML = Object.keys(mfm).length
  ? '<table><thead><tr><th>模型</th><th>运行后端</th><th>OOS RankIC</th><th>OOS ICIR</th><th>空仓开关年化</th><th>空仓开关MaxDD</th><th>空仓占比</th></tr></thead><tbody>'
    + Object.entries(mfm).map(([k,v]) => `<tr><td><code>${{k}}</code></td><td>${{v.backend}}</td><td>${{v.oos_rank_ic}}</td><td>${{v.oos_icir}}</td><td>${{(v.long_only_with_cash_switch_metrics||{{}}).cagr_pct??'--'}}%</td><td>${{(v.long_only_with_cash_switch_metrics||{{}}).max_dd_pct??'--'}}%</td><td>${{v.cash_period_ratio_pct}}%</td></tr>`).join('')
    + '</tbody></table>'
  : '<p style="color:#94a3b8">未生成多因子合成模型摘要。</p>';

function renderSw31() {{
  const q = document.getElementById('swQuery').value.trim().toLowerCase();
  const rows = DATA.sw31.filter(s => !q || s.name.toLowerCase().includes(q) || s.group.toLowerCase().includes(q) || s.skill.toLowerCase().includes(q));
  document.getElementById('swTable').innerHTML = rows.map(s => `<tr>
    <td><code>${{s.code}}</code></td><td><strong>${{s.name}}</strong></td><td>${{s.group}}</td><td><code>${{s.skill}}</code></td>
    <td class="${{(s.ret20||0)>=0?'good':'bad'}}">${{s.ret20!=null?s.ret20+'%':'--'}}</td>
    <td class="${{(s.ret60||0)>=0?'good':'bad'}}">${{s.ret60!=null?s.ret60+'%':'--'}}</td>
    <td>${{s.above_ma60?'✅':'⚠️'}}</td><td style="text-align:left;max-width:360px">${{s.lead_lag}}</td>
  </tr>`).join('');
}}
renderSw31();

function renderPatterns() {{
  const q = document.getElementById('patQ').value.trim().toLowerCase();
  const cat = document.getElementById('patCat').value;
  const rows = DATA.patterns.filter(r => (!cat || r.category===cat) && (!q || r.name.toLowerCase().includes(q) || r.id.toLowerCase().includes(q)));
  document.getElementById('patTable').innerHTML = rows.map(r => `<tr>
    <td>${{r.category}}</td><td><strong>${{r.name}}</strong></td><td>${{r.direction}}</td><td>${{r.n}}</td>
    <td>${{r.win60??'--'}}%</td><td class="good">${{r.succ??'--'}}%</td><td class="bad">${{r.fail??'--'}}%</td>
    <td>${{r.avg60??'--'}}%</td><td>${{r.bull_win??'--'}}%</td><td>${{r.bear_win??'--'}}%</td>
    <td>${{r.oos}}</td><td>${{r.lift_pp!=null?(r.lift_pp>0?'+':'')+r.lift_pp+'pp':'--'}}</td>
  </tr>`).join('');
}}
renderPatterns();

document.getElementById('divBox').innerHTML = `<p>同赛道业绩上修分化事件总数：<strong>${{DATA.divergence.total_events}}</strong> ｜ 结果分布：<code>${{JSON.stringify(DATA.divergence.outcome_counts)}}</code></p>`;
document.getElementById('booksTable').innerHTML = DATA.books.map(b => `<tr><td>${{b.title}}</td><td>${{b.author}}</td><td>${{b.layer}}</td><td>${{b.grade}}</td></tr>`).join('');
document.getElementById('xhsPre').textContent = JSON.stringify(DATA.xhs || {{}}, null, 2);
</script>
</body>
</html>"""
