"""Phase 4: Four External Wisdom Verification Engines (Reports, 33 Masters, Books, XHS Social KOLs)."""

from __future__ import annotations

import glob
import json
import os
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH
from research_engine.ingest.lake_store import connect_knowledge, connect_research, read_stock_bars, upsert_many, utc_now_iso

ZQ_ARCHIVE_DIR = Path("/Volumes/WorkDisk/Data/RWB/crawlers-zq-archive-20261127")
XHS_DB_PATH = Path("/Volumes/WorkDisk/Data/财经博主资料库/资料索引.sqlite")
MASTERS_DIR = Path(__file__).resolve().parents[2] / "app" / "research_web" / "skills" / "investor-perspectives"


def verify_local_broker_reports(
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
) -> dict[str, Any]:
    """Ingest & PIT-audit local ZQ broker reports (1,896 PDFs + report_*.json metadata)."""
    rfiles = sorted(glob.glob(str(ZQ_ARCHIVE_DIR / "report_*.json")))
    with connect_research(db_path=db_path, readonly=True) as conn:
        avail_syms = {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM stock_daily_bars").fetchall()}

    cards = []
    matched_tested = 0
    grade_counts = {"✅": 0, "⚠️": 0, "❌": 0, "🔄": 0, "⏳": 0}
    broker_stats: dict[str, list[float]] = {}
    seen = set()
    now = utc_now_iso()

    for rf in rfiles:
        m_dt = re.search(r"report_(\d{4}-\d{2}-\d{2})\.json", os.path.basename(rf))
        pub_date = m_dt.group(1) if m_dt else None
        try:
            items = json.loads(Path(rf).read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        for rec in items:
            doc_id = str(rec.get("DOCID") or rec.get("OBJID") or "")
            if not doc_id or doc_id in seen:
                continue
            seen.add(doc_id)
            title = str(rec.get("title") or "").strip()
            broker = str(rec.get("brokerName") or "").strip()
            author = str(rec.get("author") or "").strip()
            doc_type = str(rec.get("docTypeName") or "").strip()
            core_vp = str(rec.get("coreViewpoint") or rec.get("viewpoint") or "").strip()
            pdf_name = str(rec.get("pdfNAME") or "")

            # Detect stock code from pdf_name or title
            m_code = re.search(r"(?<!\d)(60\d{4}|688\d{3}|00\d{4}|30\d{4}|92\d{4})(?!\d)", f"{pdf_name} {title}")
            sym = None
            if m_code:
                c6 = m_code.group(1)
                ex = "SH" if c6.startswith("6") else ("BJ" if c6.startswith("92") else "SZ")
                sym = f"{c6}.{ex}"

            pit_res: dict[str, Any] = {"matched_symbol": sym, "pub_date": pub_date}
            grade = "⏳"
            fw_grade = "框架待提取" if not core_vp else "框架可读(含核心论点)"

            if sym and sym in avail_syms and pub_date:
                bdf = read_stock_bars(sym, db_path=db_path)
                after = bdf[bdf["trade_date"] >= pub_date]
                if len(after) >= 21:
                    p0 = float(after.iloc[0]["close_qfq"])
                    r5 = float(after.iloc[min(5, len(after) - 1)]["close_qfq"] / p0 - 1.0)
                    r20 = float(after.iloc[min(20, len(after) - 1)]["close_qfq"] / p0 - 1.0)
                    r60 = float(after.iloc[min(60, len(after) - 1)]["close_qfq"] / p0 - 1.0) if len(after) >= 61 else None
                    pit_res.update({"ret_5d": round(r5, 4), "ret_20d": round(r20, 4), "ret_60d": round(r60, 4) if r60 is not None else None})
                    matched_tested += 1
                    broker_stats.setdefault(broker or "未知券商", []).append(r20)
                    if (r60 is not None and r60 >= 0.10) or r20 >= 0.08:
                        grade = "✅"
                    elif r20 <= -0.10:
                        grade = "🔄"  # potential contrarian
                    elif r20 < 0:
                        grade = "❌"
                    else:
                        grade = "⚠️"

            grade_counts[grade] += 1
            cards.append(
                (
                    f"report:{doc_id}", "report", doc_id, title[:200],
                    f"{broker} / {author}".strip(" /"), pub_date, doc_type,
                    core_vp[:600] if core_vp else title,
                    json.dumps({"pdf_name": pdf_name}, ensure_ascii=False),
                    json.dumps([], ensure_ascii=False),
                    json.dumps(pit_res, ensure_ascii=False),
                    fw_grade, grade, now,
                )
            )

    cols = [
        "card_id", "source_type", "source_id", "title", "author_or_broker",
        "published_at", "sector_or_topic", "logic_chain", "chart_metrics_json",
        "testable_rules_json", "pit_test_result_json", "framework_grade",
        "conclusion_grade", "updated_at",
    ]
    with connect_knowledge(db_path=knowledge_path) as conn:
        upsert_many(conn, "wisdom_verification_cards", cols, cards)

    broker_summary = {
        b: {"n": len(vs), "avg_20d_pct": round(float(np.mean(vs) * 100.0), 2), "win_20d_pct": round(float(np.mean([v > 0 for v in vs]) * 100.0), 1)}
        for b, vs in broker_stats.items() if len(vs) >= 2
    }
    return {
        "total_report_records_indexed": len(cards),
        "pit_price_verified_count": matched_tested,
        "grade_distribution": grade_counts,
        "broker_20d_audit": broker_summary,
    }


def verify_33_investment_masters_a_share(
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
) -> list[dict[str, Any]]:
    """Quantitatively PIT-test the core quantifiable rules of all 33 existing investment master skills on A-shares."""
    # Load panel data cleanly across Golden 50 + stratified cross-market sample (bounded memory at 5584-stock scale)
    with connect_research(db_path=db_path, readonly=True) as conn:
        golden = [r[0] for r in conn.execute("SELECT symbol FROM stock_universe WHERE is_golden_50 = 1 ORDER BY symbol").fetchall()]
        all_non_g = [r[0] for r in conn.execute("SELECT symbol FROM stock_universe WHERE is_golden_50 = 0 ORDER BY symbol").fetchall()]
        step = max(1, len(all_non_g) // 350)
        sample_syms = list(dict.fromkeys(golden + all_non_g[::step][:350]))
        fin_df = pd.read_sql_query(
            "SELECT symbol, available_at, report_type, roe_avg, yoy_ni, cash_div_ps FROM financials_pit ORDER BY available_at",
            conn,
        )
        reg_df = pd.read_sql_query("SELECT trade_date, regime_label, erp_spread FROM market_regime_daily", conn)

    reg_map = dict(zip(reg_df["trade_date"], reg_df["regime_label"]))

    # Precompute strictly PIT 20d-spaced stock panel for master factor rules
    panel_rows = []
    fin_by_sym = {s: g for s, g in fin_df.groupby("symbol")} if not fin_df.empty else {}
    with connect_research(db_path=db_path, readonly=True) as conn:
        for sym in sample_syms:
            g = pd.read_sql_query(
                "SELECT trade_date, close_qfq, pe_ttm, pb_mrq FROM stock_daily_bars WHERE symbol = ? ORDER BY trade_date ASC",
                conn,
                params=(sym,),
            )
            if len(g) < 260:
                continue
            c = g["close_qfq"].to_numpy(dtype=np.float64)
            ma200 = pd.Series(c).rolling(200, min_periods=200).mean().to_numpy()
            hh250 = pd.Series(c).rolling(250, min_periods=200).max().shift(1).to_numpy()
            ret20 = pd.Series(c).pct_change(20).to_numpy()
            ret60 = pd.Series(c).pct_change(60).to_numpy()
            ret250 = pd.Series(c).pct_change(250).to_numpy()
            fwd60 = np.r_[c[60:] / np.maximum(c[:-60], 1e-9) - 1.0, np.full(60, np.nan)]
            fwd120 = np.r_[c[120:] / np.maximum(c[:-120], 1e-9) - 1.0, np.full(120, np.nan)]
            s_fin = fin_by_sym.get(sym, pd.DataFrame())
            prof_f = s_fin[s_fin["report_type"] == "profit"].dropna(subset=["roe_avg"]).sort_values("available_at") if not s_fin.empty else pd.DataFrame()
            grow_f = s_fin[s_fin["report_type"] == "growth"].dropna(subset=["yoy_ni"]).sort_values("available_at") if not s_fin.empty else pd.DataFrame()

            # Sample every 20 trading days (strictly PIT) to avoid overlapping bloat
            for i in range(250, len(g) - 60, 20):
                dt = str(g.loc[i, "trade_date"])
                roe = float(prof_f[prof_f["available_at"] <= dt]["roe_avg"].iloc[-1]) if (not prof_f.empty and (prof_f["available_at"] <= dt).any()) else np.nan
                yoy = float(grow_f[grow_f["available_at"] <= dt]["yoy_ni"].iloc[-1]) if (not grow_f.empty and (grow_f["available_at"] <= dt).any()) else np.nan
                panel_rows.append(
                    {
                        "symbol": sym,
                        "trade_date": dt,
                        "regime": reg_map.get(dt, "range"),
                        "close": c[i],
                        "above_ma200": bool(c[i] > ma200[i]),
                        "near_high_250": bool(c[i] >= hh250[i] * 0.92),
                        "ret20": ret20[i],
                        "ret60": ret60[i],
                        "ret250": ret250[i],
                        "pe": g.loc[i, "pe_ttm"],
                        "pb": g.loc[i, "pb_mrq"],
                        "roe": roe,
                        "yoy_ni": yoy,
                        "fwd60": fwd60[i],
                        "fwd120": fwd120[i],
                    }
                )
    pdf = pd.DataFrame(panel_rows)

    # Define archetype rule tests mapped to all 33 master directories
    def _eval_rule(mask: pd.Series) -> dict[str, Any]:
        sub = pdf[mask].dropna(subset=["fwd60"])
        if len(sub) < 10:
            return {"n": int(len(sub)), "win_60d": None, "avg_60d": None, "bull_win": None, "bear_win": None, "grade": "⏳"}
        w60 = float((sub["fwd60"] > 0).mean())
        a60 = float(sub["fwd60"].mean())
        w120 = float((sub["fwd120"].dropna() > 0).mean()) if sub["fwd120"].notna().any() else None
        a120 = float(sub["fwd120"].dropna().mean()) if sub["fwd120"].notna().any() else None
        bw = float((sub[sub["regime"] == "bull"]["fwd60"] > 0).mean()) if (sub["regime"] == "bull").sum() >= 5 else None
        rw = float((sub[sub["regime"] == "bear"]["fwd60"] > 0).mean()) if (sub["regime"] == "bear").sum() >= 5 else None
        grade = "✅" if (w60 >= 0.56 and a60 >= 0.05) else ("⚠️" if (w60 >= 0.48 and a60 > 0) else "❌")
        return {
            "n": int(len(sub)),
            "win_60d_pct": round(w60 * 100.0, 1),
            "avg_60d_pct": round(a60 * 100.0, 2),
            "win_120d_pct": round(w120 * 100.0, 1) if w120 is not None else None,
            "avg_120d_pct": round(a120 * 100.0, 2) if a120 is not None else None,
            "bull_win_60d_pct": round(bw * 100.0, 1) if bw is not None else None,
            "bear_win_60d_pct": round(rw * 100.0, 1) if rw is not None else None,
            "grade": grade,
        }

    archetypes = {
        "quality_moat": ("高质量护城河(ROE>=15% & 0<PE<=30)", (pdf["roe"] >= 0.15) & (pdf["pe"] > 0) & (pdf["pe"] <= 30)),
        "deep_value_pb": ("深度安全边际(0<PB<=1.5 & 0<PE<=15)", (pdf["pb"] > 0) & (pdf["pb"] <= 1.5) & (pdf["pe"] > 0) & (pdf["pe"] <= 15)),
        "magic_formula": ("神奇公式(ROE>=15% & PE<=20)", (pdf["roe"] >= 0.15) & (pdf["pe"] > 0) & (pdf["pe"] <= 20)),
        "peg_growth": ("PEG成长(YOY>=25% & PE/YOY<=1.2)", (pdf["yoy_ni"] >= 0.25) & (pdf["pe"] > 0) & ((pdf["pe"] / (pdf["yoy_ni"] * 100.0)) <= 1.2)),
        "ma200_trend": ("200日均线顺势(Close>MA200 & 60日动量>0)", pdf["above_ma200"] & (pdf["ret60"] > 0)),
        "canslim_high": ("欧奈尔强势突破(近1年新高 & YOY>=20%)", pdf["near_high_250"] & (pdf["yoy_ni"] >= 0.20)),
        "contrarian_low": ("极度悲观逆向(1年跌幅<-30% & PE<=20 & ROE>=8%)", (pdf["ret250"] <= -0.30) & (pdf["pe"] > 0) & (pdf["pe"] <= 20) & (pdf["roe"] >= 0.08)),
        "weak_system_low": ("弱者体系赔率(低位PB<=2.5 & 短期企稳)", (pdf["ret250"] <= -0.20) & (pdf["pb"] > 0) & (pdf["pb"] <= 2.5) & (pdf["ret20"] > 0)),
        "bear_cash_shield": ("熊市防守/逆周期低估(熊市 & PE<=12 & PB<=1.5)", (pdf["regime"] == "bear") & (pdf["pe"] > 0) & (pdf["pe"] <= 12) & (pdf["pb"] > 0) & (pdf["pb"] <= 1.5)),
        "macro_momentum": ("宏观趋势共振(牛市 & Close>MA200 & YOY>0)", (pdf["regime"] == "bull") & pdf["above_ma200"] & (pdf["yoy_ni"] > 0)),
        "buy_hold_index": ("纯买入持有对照(全样本无择时基准)", pd.Series(True, index=pdf.index)),
    }
    eval_cache = {k: (desc, _eval_rule(m)) for k, (desc, m) in archetypes.items()}

    master_map = {
        "warren-buffett-perspective": ("巴菲特", "L4 基本面护城河", "quality_moat"),
        "munger-perspective": ("查理·芒格", "L4 质量与多元思维", "quality_moat"),
        "benjamin-graham-perspective": ("格雷厄姆", "L4 深度安全边际", "deep_value_pb"),
        "walter-schloss-perspective": ("沃尔特·施洛斯", "L4 破净烟蒂分散", "deep_value_pb"),
        "seth-klarman-perspective": ("塞思·克拉曼", "L1/L4 安全边际与现金期权", "bear_cash_shield"),
        "joel-greenblatt-perspective": ("乔尔·格林布拉特", "L4 神奇公式ROIC+EY", "magic_formula"),
        "peter-lynch-perspective": ("彼得·林奇", "L4 PEG与十倍成长", "peg_growth"),
        "philip-fisher-perspective": ("菲利普·费雪", "L4 成长股与第二曲线", "peg_growth"),
        "william-oneil-perspective": ("威廉·欧奈尔", "L4 CANSLIM+杯柄突破", "canslim_high"),
        "jesse-livermore-perspective": ("杰西·利弗莫尔", "L4 关键点突破与情绪", "ma200_trend"),
        "paul-tudor-jones-perspective": ("保罗·都铎·琼斯", "L4/风控 200日均线+5:1止损", "ma200_trend"),
        "jim-simons-perspective": ("吉姆·西蒙斯", "L4 统计量化因子", "magic_formula"),
        "george-soros-perspective": ("乔治·索罗斯", "L1/L3 反身性与趋势", "macro_momentum"),
        "stanley-druckenmiller-perspective": ("德鲁肯米勒", "L1/L3 宏观流动性重仓趋势", "macro_momentum"),
        "ray-dalio-perspective": ("瑞·达利欧", "L1 全天候大类资产配置", "bear_cash_shield"),
        "howard-marks-perspective": ("霍华德·马克斯", "L1 周期钟摆与逆向", "contrarian_low"),
        "john-templeton-perspective": ("约翰·邓普顿", "L1 极度悲观逆向与警惕这次不一样", "contrarian_low"),
        "taleb-perspective": ("纳西姆·塔勒布", "L1/风控 黑天鹅与反脆弱", "bear_cash_shield"),
        "michael-burry-perspective": ("迈克尔·伯里", "L1/L4 深度逆向与泡沫做空", "deep_value_pb"),
        "david-tepper-perspective": ("大卫·泰珀", "L1 困境反转与政策底", "contrarian_low"),
        "prem-watsa-perspective": ("普雷姆·瓦察", "L1 宏观对冲+价值防御", "bear_cash_shield"),
        "bill-ackman-perspective": ("比尔·阿克曼", "L4 集中质量与事件驱动", "quality_moat"),
        "chris-hohn-perspective": ("克里斯·霍恩", "L4 垄断现金流质量", "quality_moat"),
        "john-bogle-perspective": ("约翰·博格", "L2 无择时指数躺赢(A股需本土化择时)", "buy_hold_index"),
        "zhou-jintao-perspective": ("周金涛", "L1 康波与四周期嵌套", "macro_momentum"),
        "deng-xiaofeng-perspective": ("邓晓峰", "L3/L4 周期逆向+产业成长", "contrarian_low"),
        "feng-liu-perspective": ("冯柳", "L3/L4 弱者体系与低位赔率", "weak_system_low"),
        "qiu-guolu-perspective": ("邱国鹭", "L3/L4 行业格局与低估值", "magic_formula"),
        "jiang-jinzhi-perspective": ("蒋锦志", "L4 基本面深度价值成长", "quality_moat"),
        "duan-yongping-perspective": ("段永平", "L4 商业模式现金流护城河", "quality_moat"),
        "li-lu-perspective": ("李录", "L1/L4 现代化长周期+价值", "quality_moat"),
        "zhang-lei-perspective": ("张磊", "L4 长期结构成长", "peg_growth"),
        "dan-bin-perspective": ("但斌", "L4 顶级消费/科技龙头长期持有", "quality_moat"),
    }

    dirs = sorted(p.name for p in MASTERS_DIR.iterdir() if p.is_dir()) if MASTERS_DIR.exists() else list(master_map.keys())
    results = []
    cards = []
    now = utc_now_iso()
    for slug in dirs:
        cname, layer, arch_key = master_map.get(slug, (slug, "L4", "quality_moat"))
        rule_desc, metrics = eval_cache[arch_key]
        # Special A-share localization note for Bogle (US long-bull vs CN bull-bear cycles)
        local_note = "A股强牛熊周期下无择时买入持有回撤巨大，必须叠加 L1 周频大类择时改造" if slug == "john-bogle-perspective" else f"按 {rule_desc} 在 A 股样本上 PIT 实测"
        rec = {
            "slug": slug,
            "name": cname,
            "layer": layer,
            "quantified_rule": rule_desc,
            **metrics,
            "a_share_note": local_note,
        }
        results.append(rec)
        cards.append(
            (
                f"master:{slug}", "master", slug, f"{cname} ({layer})", cname,
                "historical", layer, local_note, "[]",
                json.dumps([rule_desc], ensure_ascii=False),
                json.dumps(metrics, ensure_ascii=False),
                "完整体系Skill", metrics["grade"], now,
            )
        )

    cols = [
        "card_id", "source_type", "source_id", "title", "author_or_broker",
        "published_at", "sector_or_topic", "logic_chain", "chart_metrics_json",
        "testable_rules_json", "pit_test_result_json", "framework_grade",
        "conclusion_grade", "updated_at",
    ]
    with connect_knowledge(db_path=knowledge_path) as conn:
        upsert_many(conn, "wisdom_verification_cards", cols, cards)
    return results


def audit_and_route_xhs_bloggers(knowledge_path: Path = KNOWLEDGE_DB_PATH) -> dict[str, Any]:
    """Read-only quality gate, crawl_gap detection & 3-way routing for WorkDisk XHS blogger DB."""
    if not XHS_DB_PATH.exists():
        return {"status": "missing"}
    con = sqlite3.connect(f"file:{XHS_DB_PATH}?mode=ro", uri=True)
    cur = con.cursor()
    total_authors = cur.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
    total_posts = cur.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    total_claims = cur.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
    obs_rows = cur.execute(
        "SELECT post_id, published_raw, published_value, published_precision, body_coverage FROM post_observations"
    ).fetchall()

    # Check how many published_raw strings can be deterministically normalized to YYYY-MM-DD
    raw_parseable = 0
    valid_pit_dates = []
    for _, praw, pval, pprec, _ in obs_rows:
        if pval and re.match(r"^\d{4}-\d{2}-\d{2}", str(pval)):
            valid_pit_dates.append(str(pval)[:10])
        elif praw and re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", str(praw)):
            raw_parseable += 1
            m = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", str(praw))
            valid_pit_dates.append(f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}")

    # Monthly density to flag crawl_gap months
    ym_counts = Counter(d[:7] for d in valid_pit_dates)
    months_sorted = sorted(ym_counts.keys())
    crawl_gaps = []
    if months_sorted:
        all_ym = pd.period_range(months_sorted[0], months_sorted[-1], freq="M").astype(str).tolist()
        for ym in all_ym:
            if ym_counts.get(ym, 0) < 5:
                crawl_gaps.append(ym)

    # Top claims summary & outcomes
    outcomes = dict(cur.execute("SELECT status, COUNT(*) FROM claim_outcomes GROUP BY status").fetchall())
    cat_dist = dict(cur.execute("SELECT category, COUNT(*) FROM authors GROUP BY category").fetchall())
    finished_authors = cur.execute("SELECT COUNT(DISTINCT author_id) FROM author_inventory_runs WHERE history_end_reached = 1").fetchone()[0]
    con.close()

    summary = {
        "total_authors": total_authors,
        "history_finished_authors": finished_authors,
        "in_progress_authors": total_authors - finished_authors,
        "total_posts": total_posts,
        "total_claims": total_claims,
        "pit_valid_date_obs": len(valid_pit_dates),
        "raw_parseable_bonus": raw_parseable,
        "pit_span": f"{min(valid_pit_dates)}..{max(valid_pit_dates)}" if valid_pit_dates else None,
        "crawl_gap_months_lt5_posts": len(crawl_gaps),
        "existing_claim_outcomes": outcomes,
        "category_distribution": cat_dist,
        "routing_decision": {
            "to_verification_agent": f"{total_claims} 条 claims 全部进入战法/逻辑打假队列（不要求时间连续）",
            "to_industry_agents": f"{cat_dist.get('A 股、港美股、个股与行业研究', 0) + cat_dist.get('财务、商业与产业延伸', 0)} 位产业/个股博主进入草根边际线索雷达",
            "to_sentiment_agent": f"仅 {len(valid_pit_dates)} 条带精确发帖时间观察进入近端情绪/反指体检，{len(crawl_gaps)} 个低密度月强制标记 crawl_gap",
        },
    }

    now = utc_now_iso()
    with connect_knowledge(db_path=knowledge_path) as kconn:
        upsert_many(
            kconn,
            "wisdom_verification_cards",
            [
                "card_id", "source_type", "source_id", "title", "author_or_broker",
                "published_at", "sector_or_topic", "logic_chain", "chart_metrics_json",
                "testable_rules_json", "pit_test_result_json", "framework_grade",
                "conclusion_grade", "updated_at",
            ],
            [
                (
                    "social:xhs_blogger_db_audit", "social", "xhs_sqlite",
                    "小红书一级/二级财经博主资料库(157位博主/3227帖/3323观点)", "小红书多博主聚合",
                    summary["pit_span"], "社媒情绪与草根战法",
                    "经清洗体检闸门三路分流：战法打假/产业草根线索/近端情绪反指",
                    "[]", "[]", json.dumps(summary, ensure_ascii=False),
                    "高结构化但未抓完(需防crawl_gap误判)", "⚠️", now,
                )
            ],
        )
    return summary
