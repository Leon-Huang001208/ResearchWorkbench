"""Generate empirical PIT-backed Skill directories & probability ledgers aligned with RWB institute.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH
from research_engine.ingest.lake_store import connect_knowledge, connect_research, utc_now_iso

REPO_ROOT = Path(__file__).resolve().parents[2]
EMPIRICAL_SKILLS_ROOT = REPO_ROOT / "app" / "research_web" / "skills" / "empirical-institute"
MASTERS_ROOT = REPO_ROOT / "app" / "research_web" / "skills" / "investor-perspectives"


def _fmt_pct(v: Any) -> str:
    if v is None or pd.isna(v):
        return "N/A"
    return f"{float(v) * 100.0:.1f}%"


def generate_empirical_skills_and_ledgers(
    analysis_bundle: dict[str, Any],
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
) -> dict[str, Any]:
    """Write empirical SKILL.md + references/empirical-stats.md for core specialist modules & 33 master appendices."""
    EMPIRICAL_SKILLS_ROOT.mkdir(parents=True, exist_ok=True)
    with connect_research(db_path=db_path, readonly=True) as conn:
        cards_df = pd.read_sql_query("SELECT * FROM pattern_probability_cards ORDER BY category, barrier_success_prob DESC", conn)
        waves_count = int(conn.execute("SELECT COUNT(*) FROM waves_dual_level").fetchone()[0])

    now = utc_now_iso()
    created_skills: list[str] = []

    def _write_skill(slug: str, title: str, agent_cluster: str, description: str, body: str, stats_md: str) -> None:
        sdir = EMPIRICAL_SKILLS_ROOT / slug
        rdir = sdir / "references"
        rdir.mkdir(parents=True, exist_ok=True)
        skill_md = f"""---
name: {slug}
description: {description}
---

# {title}

- **所属研究所集群**：{agent_cluster}
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **实证统计更新**：{now}（明细概率账本见 [empirical-stats.md](references/empirical-stats.md)）

{body}
"""
        (sdir / "SKILL.md").write_text(skill_md, encoding="utf-8")
        (rdir / "empirical-stats.md").write_text(stats_md, encoding="utf-8")
        created_skills.append(slug)

    def _cards_table(sub: pd.DataFrame) -> str:
        if sub.empty:
            return "_当前样本池暂无触发记录（扩全市场后自动刷新）。_\n"
        lines = [
            "| 形态/信号 ID | 中文名称 | 方向 | 样本数 | 覆盖股数 | 20日胜率 | 60日胜率 | 60日均收益 | 触及成功概率 | 触及失败概率 | 耗散概率 | 样本外稳定 | 七维过滤后60日胜率 |",
            "| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: |",
        ]
        for _, r in sub.iterrows():
            lift = json.loads(r["seven_dim_lift_json"]) if r["seven_dim_lift_json"] else {}
            oos_tag = "✅" if int(r["oos_stability_pass"] or 0) == 1 else "⚠️"
            lines.append(
                f"| `{r['pattern_id']}` | {r['pattern_name']} | {r['direction']} | {int(r['sample_count'])} | {int(r['stock_count'])} "
                f"| {_fmt_pct(r['win_rate_20d'])} | {_fmt_pct(r['win_rate_60d'])} | {_fmt_pct(r['avg_ret_60d'])} "
                f"| {_fmt_pct(r['barrier_success_prob'])} | {_fmt_pct(r['barrier_fail_prob'])} | {_fmt_pct(r['barrier_dissipation_prob'])} "
                f"| {oos_tag} | {_fmt_pct(lift.get('filtered_win_60d'))} |"
            )
        return "\n".join(lines) + "\n"

    # 1. Pure Technical Indicator & Chip Skills (F5 aligned)
    _write_skill(
        "indicator-chip-distribution",
        "筹码峰纯视角实证 Skill（rwb-chip-turnover-1）",
        "集群三 · 技术面·指标与筹码专员",
        "纯粹从 RWB F5 筹码峰模型（获利盘、套牢盘、90%集中度、上方套牢压制、筹码出清）评估个股阻力与支撑胜率。",
        "## 纯视角研判清单\n1. **低位单峰密集**：90%筹码集中度 <= 14% 且价格位于近一年低分位。\n2. **上方套牢压制（死亡循环核心阻力）**：现价上方 +3%~+30% 区间套牢筹码占比 >= 45% 时，反弹极易遭解套盘砸死。\n3. **获利盘派发预警**：获利盘 >= 90% 且放量滞涨，警惕高位派发。\n4. **失真盲区**：连续一字涨跌停或极低换手庄股对倒期，换手衰减模型会产生滞后偏差。",
        "# 筹码峰全历史 PIT 实证概率账本\n\n" + _cards_table(cards_df[cards_df["category"].isin(["chip", "bottom"]) & cards_df["pattern_id"].str.contains("chip")]),
    )
    _write_skill(
        "indicator-bollinger-bands",
        "布林带纯视角实证 Skill（BOLL 20,2）",
        "集群三 · 技术面·指标与筹码专员",
        "纯粹从 BOLL(20,2) 带宽极限缩口变盘、开口沿上轨加速、中轨支撑与贴下轨阴跌飞刀评估个股状态与历史胜率。",
        "## 纯视角研判清单\n1. **极限缩口向上变盘**：布林带宽跌至近120日15%低分位后放量站上上轨。\n2. **贴下轨阴跌飞刀（严防抄底！）**：布林开口放大且连续贴下轨运行，历史胜率显著低于常态。\n3. **中轨多头支撑**：中轨向上且缩量回踩企稳。",
        "# 布林带全历史 PIT 实证概率账本\n\n" + _cards_table(cards_df[cards_df["category"] == "boll"]),
    )
    _write_skill(
        "indicator-macd",
        "MACD 纯视角实证 Skill（12, 26, 9）",
        "集群三 · 技术面·指标与筹码专员",
        "1:1 复刻 RWB F5 MACD(12,26,9) 参数，量化零轴上二次金叉、水上翻红与水下底背离在牛/震荡/熊市中的真实胜率。",
        "## 纯视角研判清单\n1. **零轴上二次金叉**：趋势延续性最强的右侧确认信号。\n2. **水下底背离**：需配合放量阳线或站上 MA20 确认，熊市主跌期单靠底背离极易连续钝化。\n3. **失真盲区**：窄幅横盘箱体内 MACD 频繁零轴粘合假交叉。",
        "# MACD 全历史 PIT 实证概率账本\n\n" + _cards_table(cards_df[cards_df["pattern_id"].str.contains("macd")]),
    )
    _write_skill(
        "indicator-kdj-rsi-bias",
        "KDJ / RSI / BIAS 超买超卖摆动指标实证 Skill",
        "集群三 · 技术面·指标与筹码专员",
        "1:1 复刻 RWB F5 KDJ(9,3,3)、RSI(6,12,24) 与 BIAS(6,12,24) 参数，量化短线极值反抽与高位超买预警的牛熊边界。",
        "## 纯视角研判清单\n1. **震荡市高胜率反抽**：KDJ 低位金叉、RSI6 超卖与负乖离 BIAS 在非主跌震荡箱体中反弹胜率显著高于常态。\n2. **强趋势钝化警告**：牛市主升浪中 KDJ/RSI6 长期 > 80 属强势钝化，不可机械卖飞；熊市阴跌中长期 < 20 属弱势钝化，不可机械抄底。",
        "# KDJ / RSI / BIAS 全历史 PIT 实证概率账本\n\n" + _cards_table(cards_df[cards_df["pattern_id"].str.contains("kdj|rsi|bias")]),
    )
    _write_skill(
        "indicator-ma-ribbon-obv",
        "均线系统（MA5–250）与 OBV / VR 量能先行指标实证 Skill",
        "集群三 · 技术面·指标与筹码专员",
        "1:1 复刻 RWB F5 MA5–250 与 OBV/VR 量能体系，量化均线粘合发散、多头回踩 MA20 及 OBV 领先股价新高的胜率。",
        "## 纯视角研判清单\n1. **均线粘合向上发散**：长期筹码成本趋同后的方向选择，配合放量阳线与非熊市环境胜率跃升。\n2. **OBV 先行创新高**：股价未过前高而 OBV 率先突破 60 日高点，反映暗中吸筹资金先行。",
        "# 均线与 OBV/VR 全历史 PIT 实证概率账本\n\n" + _cards_table(cards_df[cards_df["pattern_id"].str.contains("ma_|obv|ground_vol")]),
    )
    _write_skill(
        "pattern-long-flat-and-breakout-library",
        "全谱系 K 线形态历史概率 Skill（含长横盘+间歇试盘涨停、VCP、杯柄与顶部预警）",
        "集群三 · 技术面·K 线形态专员",
        "基于严格 PIT 全历史扫描的 42 种底部潜伏、趋势突破、涨停反包与顶部派发预警形态概率库。",
        "## 核心实战要点\n1. **长横盘+间歇试盘涨停**（`long_flat_limit_up_probe`）须严格结合上方筹码套牢与大盘非熊市过滤，剔除僵尸假突破。\n2. **顶部派发预警**（高位天量滞涨、墓碑线、断板巨阴）用于主动锁利与回避 A 杀。",
        "# 42 种技术形态全历史 PIT 概率总账\n\n" + _cards_table(cards_df[cards_df["category"].isin(["bottom", "breakout", "top_warning"])]),
    )
    _write_skill(
        "macro-bubbles-crises-liquidity",
        "宏观四周期嵌套、流动性枯竭、中/美/港差异与“这次不一样”辨伪 Skill",
        "集群一 · 总量研究部（宏观/地缘/固收）",
        "整合康波/库兹涅茨/朱格拉/基钦四周期、ERP 股债性价比、泡沫温度计、IPO/国债抽血流动性枯竭与 10 本经典危机书 PIT 验真。",
        "## 核心宏观裁决协议\n1. **泡沫温度计 >= 85**：强制执行“这次不一样”辨伪检查（估值分位、杠杆/换手拥挤、龙头滞涨），收紧仓位上限。\n2. **中/美/港市场制度分化**：美股长牛受回购与盈利复利驱动，A 股受流动性和筹码博弈驱动必须执行 L1 股债金周期切换。\n3. **黄金双锚定价**：同时监控美债实际利率与 2022 后全球央行购金结构性需求。",
        f"# 经典宏观/周期/危机书籍 A 股 PIT 验真账本\n\n```json\n{json.dumps(analysis_bundle.get('books_10_audit', []), ensure_ascii=False, indent=2)}\n```\n",
    )
    _write_skill(
        "fundamental-valuation-pe-pb-roe-dividend",
        "基本面估值（PE/PB/PS/PB-ROE/股息率）与盈利预期修正实证 Skill",
        "集群三 · 基本面与估值专员",
        "严格遵循财报公告日 `available_at <= T`，基于 PB-ROE、PE/PS 历史分位、高股息安全垫与第二盈利曲线评估长期底仓价值。",
        "## 估值与基本面铁律\n1. **绝不以报告期代替公告日**：所有 ROE/YOY 必须取 `available_at <= T` 最新已披露值。\n2. **戴维斯双击 vs 杀估值不杀业绩**：业绩增速上修叠加合理估值锚是熊转牛与大跌后强反新高的核心判别器。\n3. **成长拥挤踩踏例外**：即使分析师盈利预测仍在上修，若筹码上方套牢盘 ≥ 45% 且板块拥挤度极高，短期仍可能发生资金踩踏，须待筹码出清。",
        f"# 大波段启动前严格 PIT 估值与基本面特征对比\n\n```json\n{json.dumps(analysis_bundle.get('latent_pre_rally_features', {}), ensure_ascii=False, indent=2)}\n```\n",
    )
    for c_slug, c_title, c_keys, c_body in [
        (
            "cycle-hog-agriculture",
            "猪周期与农业周期实证 Skill（产能去化、股价领先现货与标的选择）",
            ("猪", "鸡蛋"),
            "## 猪周期阶段投资纪律\n1. **左侧去化期**：能繁母猪去化/行业深度亏损期，优选头均市值最低、资产负债表扛寒冬的弹性标的。\n2. **右侧兑现期**：猪价反转向上后切换完全成本最低的绝对龙头（如牧原股份）；猪价创历史新高后警惕股价提前见顶。",
        ),
        (
            "cycle-gold-precious-metals",
            "黄金与有色金属周期实证 Skill（实际利率、央行购金与铜金周期）",
            ("黄金", "铜"),
            "## 贵金属与工业金属周期纪律\n1. **黄金双锚**：美债实际利率下行 + 全球央行购金构成双驱动；熊市避险直配黄金 ETF（`518880.SH`），主升扩张配高储量弹性矿企。\n2. **铜周期**：锚定全球制造业 PMI 与新能源/电网资本开支共振。",
        ),
        (
            "cycle-energy-materials-lithium",
            "能源与中游材料周期实证 Skill（原油/煤炭/钢铁/碳酸锂）",
            ("原油", "煤炭", "钢铁", "锂"),
            "## 能源与材料周期纪律\n1. **高股息煤炭**：从纯弹性周期切换为高现金流红利防御资产时，锚定股息率与长协煤占比。\n2. **锂电与黑色系**：严防产能扩张尾声的高估值陷阱，紧盯库存与资本开支拐点。",
        ),
        (
            "cycle-ai-semiconductor-optical",
            "硬科技周期与海外链/国产链分化实证 Skill（半导体/存储/光模块/AI）",
            ("半导体", "光模块", "科技"),
            "## 硬科技周期与双链分化纪律\n1. **大周期叠加小周期**：新需求爆发（AI 算力）叠加传统半导体库存周期触底，产生最高弹性超级主升浪。\n2. **海外链 vs 国产链**：海外链锚定北美云厂 CapEx、英伟达新品节奏与关税风险；国产链锚定自主可控招标与外部制裁反向催化。\n3. **大跌后三分法**：区分业绩兑现的真龙头（强反新高）与纯概念蹭热点（持续阴跌）。",
        ),
    ]:
        matched_cycles = [cy for cy in analysis_bundle.get("cycle_lead_lag", []) if any(k in cy.get("cycle_name", "") for k in c_keys)]
        _write_skill(
            c_slug,
            c_title,
            "集群二 · 产业研究部周期专员",
            f"{c_title}，内置严格 PIT 商品期货与股市股价领先月数实证及阶段选股法则。",
            c_body,
            f"# {c_title} 实证领先滞后账本\n\n```json\n{json.dumps(matched_cycles or analysis_bundle.get('cycle_lead_lag', []), ensure_ascii=False, indent=2)}\n```\n",
        )
    _write_skill(
        "chief-orchestrator-three-horizon-verdict",
        "首席投研总控裁决 Skill（L1–L4 多 Agent 冲突消解与短/中/长三维度实战指令）",
        "集群六 · 总控首席裁决",
        "汇总 L1 宏观大类、L2 风格宽基、L3 行业与电风扇、L4 七维个股共振与风控审查，输出单一可执行的短/中/长三维度仓位与止损指令。",
        "## 冲突消解优先级（自上而下硬约束）\n1. **L1 宏观与泡沫风控一票否决**：当市场处于熊市主跌或泡沫温度 >= 85 时，总仓位上限直接锁死，个股技术买点降权。\n2. **L3 电风扇与筹码踩踏否决**：当电风扇速度 >= 80 或个股上方套牢压制 >= 45% 时，禁止追高，仅允许低吸或等待出清。\n3. **L4 实战诊断输出标准**：必须明确给出 7 档状态（强买点/轻仓潜伏/箱体观望/主升持有/超买警惕/筹码踩踏退潮/绝对回避）、短/中/长三维度结论、三档风险偏好仓位建议及逻辑证伪止损位。",
        f"# 卖出/止损规则与三档风险偏好 PIT 实证摘要\n\n```json\n{json.dumps({'tiers': analysis_bundle.get('backtest', {}).get('tiers', {}), 'exit_rules': analysis_bundle.get('backtest', {}).get('exit_rule_comparison', {}), 'decay_monitor': analysis_bundle.get('backtest', {}).get('decay_monitor', {})}, ensure_ascii=False, indent=2)}\n```\n",
    )

    # 2. Capital Flow, Sentiment, Sector Divergence, Industry Cycles & L1-L3 Allocation Skills
    hm_meta = analysis_bundle.get("metaphysics_and_hot_money", {})
    _write_skill(
        "flow-hot-money-and-metaphysics",
        "游资行为、玄学字辈乱炒与龙虎榜博弈 Skill",
        "集群三 · 纯粹资金面 & 纯粹情绪面",
        "基于 2015–2026 全市场龙虎榜实证提炼的游资画像（流通市值/换手/净买门槛）与玄学字辈（阳/龙/马等）无主线聚集识别。",
        "## 实证要点\n1. 区分传统游资席位（高换手、中小流通市值、连板接力）与机构席位趋势资金。\n2. 当简称共字（如“阳”“龙”“马”“华”等）同日出现 ≥3 只涨停且无共同基本面/行业催化时，结合电风扇轮动速度识别主线真空期乱炒与退潮 A 杀风险。",
        f"# 游资与玄学字辈实证账本\n\n```json\n{json.dumps(hm_meta, ensure_ascii=False, indent=2)}\n```\n",
    )

    trif = analysis_bundle.get("post_drawdown_trifurcation", {})
    _write_skill(
        "sector-divergence-recovery",
        "同赛道大跌后走势三分法实证 Skill（强反新高 vs 弱反弹 vs 持续阴跌）",
        "集群二 · 产业研究部跨赛道专题",
        "针对大幅回撤（>=30%）个股，基于当下 PIT 业绩增速、估值锚与筹码压制给出强反创新高/死猫跳/持续阴跌三分概率。",
        "## 核心判别器\n1. **杀估值不杀业绩**（业绩正增 + 估值回到合理锚 + 非熊市）显著提升强反创新高概率。\n2. **业绩负增 + 无估值锚 + 上方套牢重** 极易坠入持续阴跌无反弹深渊，严禁闭眼抄“跌幅最大”。",
        f"# 大跌后三分法实证账本\n\n```json\n{json.dumps(trif, ensure_ascii=False, indent=2)}\n```\n",
    )

    cycles = analysis_bundle.get("cycle_lead_lag", [])
    _write_skill(
        "industry-cycle-lead-lag",
        "万物皆周期：大宗/农业/硬科技股价领先现货月数与板块选股 Skill",
        "集群二 · 产业研究部（31 申万一级 + 重点二级周期）",
        "基于商品期货主连与 A 股周期龙头/申万行业全历史交叉相关，量化猪周期、黄金、铜、钢、煤、原油、鸡蛋、碳酸锂的股价领先月数与阶段选股锚。",
        "## 周期铁律\n1. 周期股核心定价在于**产能周期与库存周期的预期拐点**，股价往往领先现货价格拐点数月启动，亦在现货价格创极值前提前见顶。\n2. 左侧去化期选低头均市值/高安全垫标的，右侧兑现期选成本最低绝对龙头。",
        f"# 核心周期行业股价领先现货实证账本\n\n```json\n{json.dumps(cycles, ensure_ascii=False, indent=2)}\n```\n",
    )

    bt = analysis_bundle.get("backtest", {})
    bt_clean = {k: v for k, v in bt.items() if k != "nav_curves"}
    _write_skill(
        "l1-l3-asset-allocation-and-fan-shield",
        "L1 周频大类配置、L3 调仓频率实证与三档风险偏好仓位 Skill",
        "集群一 · 总量研究部（策略/固收/金工） & 集群五 · 风控审查",
        "基于严格 PIT 全历史扣成本回测的股/债/黄金/现金周频配置、1/3/5/10/20 日行业轮动与电风扇降频保护、三档风险偏好仓位与衰减监控。",
        "## 仓位配置纪律\n1. **大牛市/泡沫未极值**：提高权益与成长权重；\n2. **电风扇高速轮动期（Fan >= 80）**：严禁高频追涨行业轮动，切换哑铃防御或缩容低吸；\n3. **熊市/成长踩踏期**：大幅降权益，重配国债 ETF + 黄金 ETF + 现金主盾。",
        f"# L1–L3 与三档风险偏好全历史 PIT 回测成绩单\n\n```json\n{json.dumps(bt_clean, ensure_ascii=False, indent=2)}\n```\n",
    )

    # 3. Write A-share PIT empirical appendix for all 33 existing investor-perspectives masters
    masters_res = analysis_bundle.get("masters_33_audit", [])
    masters_updated = 0
    for m in masters_res:
        mdir = MASTERS_ROOT / m["slug"] / "references"
        if mdir.exists():
            app_md = f"""# {m['name']} · A 股全历史 PIT 实证水土服帖度附录

- **映射层级**：{m['layer']}
- **量化检验原型规则**：`{m['quantified_rule']}`
- **全历史 PIT 验真结论**：**{m.get('grade', '⏳')}**（样本数 `N={m.get('n')}`）
- **60 日胜率 / 平均收益**：`{m.get('win_60d_pct')}%` / `{m.get('avg_60d_pct')}%`
- **120 日胜率 / 平均收益**：`{m.get('win_120d_pct')}%` / `{m.get('avg_120d_pct')}%`
- **牛市 vs 熊市 60 日胜率**：牛市 `{m.get('bull_win_60d_pct')}%` ｜ 熊市 `{m.get('bear_win_60d_pct')}%`
- **A 股本土化适配说明**：{m.get('a_share_note')}
- **生成时间**：{now}
"""
            (mdir / "a-share-pit-empirical.md").write_text(app_md, encoding="utf-8")
            masters_updated += 1

    # Also write an index manifest of the full institute routing table
    manifest = {
        "updated_at": now,
        "empirical_skills_created": created_skills,
        "existing_33_masters_calibrated": masters_updated,
        "pattern_cards_count": int(len(cards_df)),
        "waves_attributed_count": waves_count,
    }
    (EMPIRICAL_SKILLS_ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
