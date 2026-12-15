"""Transparent rewrite of the 4 high-frequency GJ PPTX (S09-S12) report skills.

All four report engines consume only owned Option-A unified local lake,
DataHub contracts, and research-wiki V2 Era graphs — zero black-box external
dependencies and strict honest reporting of missing data gaps (`--` / `证据缺失`).

Skills implemented:
- S09: `etf-index-valuation-report` (ETF / 指数投价报告)
- S10: `fund-six-module-analysis` (基金 6 模块深度分析)
- S11: `stock-review` (个股 7 章深度复盘)
- S12: `earnings-comment` (业绩点评)
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from core import financial_history
from core.observability import get_logger

from .announcements_lhb import (
    analyze_lhb_from_unified_store,
    filter_announcements_from_unified_store,
    filter_important_announcements,
)
from .investment_masters import evaluate_masters_from_unified_store
from .unified_store_adapter import UnifiedStoreAdapter, load_json_safe, normalize_a_share_symbol
from .wyckoff import detect_wyckoff_from_unified_store

log = get_logger(__name__)


@dataclass(frozen=True)
class ReportSkillSpec:
    skill_id: str
    name: str
    pptx_slide_ref: str
    recommended_institute_group: str
    chapters: tuple[str, ...]
    datahub_tools: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class ReportSection:
    index: int
    title: str
    summary: str
    metrics: dict[str, Any] = field(default_factory=dict)
    bullets: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StructuredResearchReport:
    skill_id: str
    skill_name: str
    pptx_slide_ref: str
    target: str
    as_of: str
    sections: list[ReportSection]
    data_provenance: list[str]
    missing_gaps: list[str]
    wiki_refs: list[dict[str, str]]
    markdown: str
    decision_inputs: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "skill_name": self.skill_name,
            "pptx_slide_ref": self.pptx_slide_ref,
            "target": self.target,
            "as_of": self.as_of,
            "sections": [
                {
                    "index": s.index,
                    "title": s.title,
                    "summary": s.summary,
                    "metrics": s.metrics,
                    "bullets": s.bullets,
                    "gaps": s.gaps,
                }
                for s in self.sections
            ],
            "data_provenance": self.data_provenance,
            "missing_gaps": self.missing_gaps,
            "wiki_refs": self.wiki_refs,
            "markdown": self.markdown,
            **(
                {"decision_inputs": self.decision_inputs}
                if self.decision_inputs is not None
                else {}
            ),
        }


REPORT_SKILL_REGISTRY: dict[str, ReportSkillSpec] = {
    "etf-index-valuation-report": ReportSkillSpec(
        skill_id="etf-index-valuation-report",
        name="ETF / 指数投价报告",
        pptx_slide_ref="GJ-PPTX-S09",
        recommended_institute_group="quant-and-funds",
        chapters=(
            "1. 标的概况与指数定位",
            "2. 历史走势、区间收益与最大回撤（动态复权）",
            "3. 估值分位与股债性价比（ERP）",
            "4. 宏观流动性与 research-wiki Era 锚定",
            "5. 资金面、情绪宽度与拥挤度",
            "6. 配置结论与证伪底线",
        ),
        datahub_tools=(
            "get_stock_kline",
            "get_economic_series",
            "get_global_fund_flows",
            "search_research_reports",
        ),
        description="对照国金 PPTX S09 章节体系，基于自有统一仓与 research-wiki 生成 ETF/宽基与行业指数投价报告。",
    ),
    "fund-six-module-analysis": ReportSkillSpec(
        skill_id="fund-six-module-analysis",
        name="基金 6 模块深度分析",
        pptx_slide_ref="GJ-PPTX-S10",
        recommended_institute_group="quant-and-funds",
        chapters=(
            "模块 1：基金基本档案、费率与规模容量",
            "模块 2：业绩收益、夏普与最大回撤",
            "模块 3：持仓穿透、行业分布与集中度",
            "模块 4：风格暴露、择时与选股归因",
            "模块 5：基金经理稳定性与言行一致性",
            "模块 6：同类对比、组合定位与风险边界",
        ),
        datahub_tools=(
            "get_fund_detail",
            "get_fund_kline",
            "get_global_fund_flows",
            "search_research_reports",
        ),
        description="对照国金 PPTX S10 六大模块框架，消费本地 PIT 基金仓/DataHub 与知识图谱输出基金深度分析。",
    ),
    "stock-review": ReportSkillSpec(
        skill_id="stock-review",
        name="个股 7 章深度复盘",
        pptx_slide_ref="GJ-PPTX-S11",
        recommended_institute_group="company-and-industry",
        chapters=(
            "第 1 章：公司画像、申万行业定位与主营标签",
            "第 2 章：历史价格结构、波段复盘与威科夫量价信号",
            "第 3 章：PIT 财务质量、估值位置与 10 大师加权评分",
            "第 4 章：资金筹码、股东户数变化与龙虎榜席位画像",
            "第 5 章：research-wiki 逻辑演变链（Active Era 与核心分歧）",
            "第 6 章：行业景气与市场土壤对照",
            "第 7 章：核心催化、排雷核查清单与证伪底线",
        ),
        datahub_tools=(
            "get_stock_profile",
            "get_stock_kline",
            "get_stock_financials",
            "get_stock_holders_events",
            "get_stock_board",
            "search_announcements",
        ),
        description="对照国金 PPTX S11 七章深度复盘体系，打通 Option-A 统一仓行情/财报/龙虎榜/威科夫/大师评分与 research-wiki Era 链。",
    ),
    "earnings-comment": ReportSkillSpec(
        skill_id="earnings-comment",
        name="财报业绩点评",
        pptx_slide_ref="GJ-PPTX-S12",
        recommended_institute_group="company-and-industry",
        chapters=(
            "1. 业绩快览与 PIT 披露时点核验",
            "2. 收入、利润、盈利能力与现金流拆解",
            "3. 一致预期对照与超/不及预期归因",
            "4. 重大公告、电话会纪要与边际变化",
            "5. 盈利预测调整与 Excel 底稿联动提示",
            "6. 估值定位与核心风险提示",
        ),
        datahub_tools=(
            "get_stock_financials",
            "search_announcements",
            "get_earnings_transcript",
            "read_research_report",
        ),
        description="对照国金 PPTX S12 业绩点评框架，严守 PIT 披露日期并对接 announcements_lhb、research-wiki 与 model_updater。",
    ),
}

# Handover manifest for Track B to register into capabilities/institute.py after Wave 2 merge
CAPABILITY_REGISTRATION_MANIFEST: tuple[dict[str, Any], ...] = tuple(
    {
        "skill_id": spec.skill_id,
        "name": spec.name,
        "pptx_slide_ref": spec.pptx_slide_ref,
        "institute_group": spec.recommended_institute_group,
        "visibility": "public",
        "entrypoint": "app.research_web.research_skills.report_skills:generate_report_skill",
        "datahub_tools": list(spec.datahub_tools),
        "mcp_harness_compatible": True,
    }
    for spec in REPORT_SKILL_REGISTRY.values()
)


def list_report_skills() -> list[dict[str, Any]]:
    """Return metadata for all 4 rewritten GJ PPTX report skills."""
    return [
        {
            "skill_id": spec.skill_id,
            "name": spec.name,
            "pptx_slide_ref": spec.pptx_slide_ref,
            "recommended_institute_group": spec.recommended_institute_group,
            "chapters": list(spec.chapters),
            "datahub_tools": list(spec.datahub_tools),
            "description": spec.description,
        }
        for spec in REPORT_SKILL_REGISTRY.values()
    ]


def _fmt_num(val: float | None, suffix: str = "", digits: int = 2) -> str:
    if val is None or (isinstance(val, float) and not math.isfinite(val)):
        return "--"
    return f"{val:.{digits}f}{suffix}"


def _calc_return_and_drawdown(bars: list[dict[str, Any]]) -> dict[str, float | None]:
    closes = [
        float(b["close"]) for b in bars if b.get("close") is not None and float(b["close"]) > 0
    ]
    if len(closes) < 2:
        return {
            "latest_close": closes[-1] if closes else None,
            "ret_20d_pct": None,
            "ret_60d_pct": None,
            "ret_250d_pct": None,
            "max_drawdown_pct": None,
            "annualized_vol_pct": None,
        }
    latest = closes[-1]
    ret_20 = (
        (latest / closes[max(0, len(closes) - 21)] - 1.0) * 100.0 if len(closes) >= 21 else None
    )
    ret_60 = (
        (latest / closes[max(0, len(closes) - 61)] - 1.0) * 100.0 if len(closes) >= 61 else None
    )
    ret_250 = (
        (latest / closes[max(0, len(closes) - 251)] - 1.0) * 100.0 if len(closes) >= 251 else None
    )
    peak = closes[0]
    max_dd = 0.0
    daily_rets: list[float] = []
    for idx, price in enumerate(closes):
        peak = max(peak, price)
        dd = (price / peak - 1.0) * 100.0
        max_dd = min(max_dd, dd)
        if idx > 0 and closes[idx - 1] > 0:
            daily_rets.append(price / closes[idx - 1] - 1.0)
    ann_vol: float | None = None
    if len(daily_rets) >= 5:
        mean_r = sum(daily_rets) / len(daily_rets)
        var = sum((r - mean_r) ** 2 for r in daily_rets) / len(daily_rets)
        ann_vol = math.sqrt(var) * math.sqrt(252.0) * 100.0
    return {
        "latest_close": round(latest, 4),
        "ret_20d_pct": round(ret_20, 2) if ret_20 is not None else None,
        "ret_60d_pct": round(ret_60, 2) if ret_60 is not None else None,
        "ret_250d_pct": round(ret_250, 2) if ret_250 is not None else None,
        "max_drawdown_pct": round(max_dd, 2),
        "annualized_vol_pct": round(ann_vol, 2) if ann_vol is not None else None,
    }


def _valuation_percentile(bars: list[dict[str, Any]], key: str) -> dict[str, float | None]:
    vals = [
        float(b[key])
        for b in bars
        if b.get(key) is not None and math.isfinite(float(b[key])) and float(b[key]) > 0
    ]
    if not vals:
        return {"current": None, "percentile_pct": None, "min": None, "max": None}
    current = vals[-1]
    rank = sum(1 for v in vals if v <= current) / len(vals) * 100.0
    return {
        "current": round(current, 2),
        "percentile_pct": round(rank, 1),
        "min": round(min(vals), 2),
        "max": round(max(vals), 2),
    }


def _render_markdown(
    spec: ReportSkillSpec,
    target: str,
    as_of: str,
    sections: list[ReportSection],
    provenance: list[str],
    missing_gaps: list[str],
    wiki_refs: list[dict[str, str]],
) -> str:
    lines = [
        f"# {spec.name} — {target}",
        "",
        f"- **Skill ID**: `{spec.skill_id}` | **参照框架**: `{spec.pptx_slide_ref}`",
        f"- **截止日期 (`as_of`)**: `{as_of or 'latest'}`",
        f"- **数据溯源**: {', '.join(provenance) if provenance else '无可用本地数据'}",
        f"- **缺失项声明**: {len(missing_gaps)} 项（缺失字段一律标 `--` 或 `证据缺失`，绝不编造）",
        "",
    ]
    for sec in sections:
        lines.append(f"## {sec.title}")
        lines.append("")
        lines.append(sec.summary)
        lines.append("")
        if sec.metrics:
            lines.append("| 指标 | 数值 |")
            lines.append("| :--- | ---: |")
            for k, v in sec.metrics.items():
                val_str = "--" if v is None else str(v)
                lines.append(f"| {k} | {val_str} |")
            lines.append("")
        for bullet in sec.bullets:
            lines.append(f"- {bullet}")
        if sec.gaps:
            for gap in sec.gaps:
                lines.append(f"- **[证据缺失]** {gap}")
        lines.append("")

    for gap in missing_gaps:
        if not any(gap in section.gaps for section in sections):
            lines.append(f"- **[证据缺失]** {gap}")
    if wiki_refs:
        lines.append("## 关联 `research-wiki` 节点")
        lines.append("")
        for ref in wiki_refs:
            lines.append(
                f"- `[[{ref['node_id']}|{ref['title']}]]`（域：`{ref['domain']}` · 范式：`{ref['active_era']}`）"
            )
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def generate_etf_index_report(
    target: str,
    *,
    adapter: UnifiedStoreAdapter | None = None,
    as_of: str | None = None,
    extra_context: dict[str, Any] | None = None,
) -> StructuredResearchReport:
    """S09: Transparent ETF / Index Investment Value Report on Option-A lake + wiki."""
    store = adapter or UnifiedStoreAdapter()
    spec = REPORT_SKILL_REGISTRY["etf-index-valuation-report"]
    canonical = normalize_a_share_symbol(target)
    profile = store.read_asset_profile(canonical)
    bars = store.read_adjusted_bars(canonical, adjust="qfq", as_of=as_of, limit=500)
    regimes = store.read_market_regime(as_of=as_of, limit=60)
    latest_regime = regimes[-1] if regimes else {}
    perf = _calc_return_and_drawdown(bars)
    pe_pct = _valuation_percentile(bars, "pe_ttm")
    pb_pct = _valuation_percentile(bars, "pb_mrq")

    query_str = " ".join(
        p
        for p in (
            canonical,
            str(profile.get("name") or ""),
            str(profile.get("sector_sw1") or ""),
            "宏观 流动性",
        )
        if p
    )
    wiki_hits = store.query_wiki_context(query_str, limit=4, as_of=as_of)
    wiki_refs = [h.reference() for h in wiki_hits]
    effective_as_of = as_of or (str(bars[-1]["trade_date"]) if bars else "")

    provenance = [
        "option_a_unified_lake:bars_daily_raw+adjustment_factors",
        "option_a_unified_lake:market_regime_daily",
    ]
    if wiki_refs:
        provenance.append("research_wiki:wiki_index.sqlite")
    gaps: list[str] = []
    if as_of and not wiki_refs:
        gaps.append("缺少可核验的历史知识版本，未使用当前观点。")
    if not bars:
        gaps.append(f"统一仓缺少 {canonical} 日线行情，收益率与回撤标为 `--`")
    if pe_pct["current"] is None and pb_pct["current"] is None:
        gaps.append("指数/ETF 历史 PE/PB 估值列缺失（需补接成分估值或 DataHub 指数估值快照）")
    if not latest_regime:
        gaps.append("缺少 market_regime_daily 市场土壤与 ERP 记录")
    extra_flows = (extra_context or {}).get("fund_flows")
    if not extra_flows:
        gaps.append(
            "ETF 份额申赎净流需由 DataHub `get_global_fund_flows` 或 `fund_records_pit` 补充"
        )

    sections = [
        ReportSection(
            index=1,
            title=spec.chapters[0],
            summary=f"标的 `{canonical}`（{profile.get('name') or '未登记名称'}），资产类型 `{profile.get('asset_type') or '--'}`，申万一级 `{profile.get('sector_sw1') or '--'}`。",
            metrics={
                "标准代码": canonical,
                "简称": profile.get("name") or "--",
                "交易所/板块": f"{profile.get('exchange') or '--'} / {profile.get('board_type') or '--'}",
                "有效行情行数": len(bars),
            },
        ),
        ReportSection(
            index=2,
            title=spec.chapters[1],
            summary="基于 Option-A 不复权日线 + 独立复权因子动态前复权（严格 PIT 截断）测算区间收益与回撤。",
            metrics={
                "最新收盘(QFQ)": _fmt_num(perf["latest_close"]),
                "近 20 日涨跌幅": _fmt_num(perf["ret_20d_pct"], "%"),
                "近 60 日涨跌幅": _fmt_num(perf["ret_60d_pct"], "%"),
                "近 250 日涨跌幅": _fmt_num(perf["ret_250d_pct"], "%"),
                "窗口最大回撤": _fmt_num(perf["max_drawdown_pct"], "%"),
                "年化波动率": _fmt_num(perf["annualized_vol_pct"], "%"),
            },
            gaps=[g for g in gaps if "日线行情" in g],
        ),
        ReportSection(
            index=3,
            title=spec.chapters[2],
            summary="核对历史 PE/PB 分位与全市场股债性价比（ERP）位置。",
            metrics={
                "PE(TTM) / 历史分位": f"{_fmt_num(pe_pct['current'])} / {_fmt_num(pe_pct['percentile_pct'], '%')}",
                "PB(MRQ) / 历史分位": f"{_fmt_num(pb_pct['current'])} / {_fmt_num(pb_pct['percentile_pct'], '%')}",
                "全市场 ERP 利差": _fmt_num(
                    (
                        float(latest_regime["erp_spread"])
                        if latest_regime.get("erp_spread") is not None
                        else None
                    ),
                    "%",
                ),
            },
            gaps=[g for g in gaps if "PE/PB" in g or "ERP" in g],
        ),
        ReportSection(
            index=4,
            title=spec.chapters[3],
            summary="结合 `research-wiki` 宏观与行业活逻辑区（Active Era）确定当下定价主锚。",
            bullets=[
                f"[{h.node_id}] {h.title}（{h.active_era}）：{h.active_thesis_excerpt[:180].replace(chr(10), ' ')}"
                for h in wiki_hits
            ]
            or ["当前知识库未检索到直接关联节点，建议通过 `00-intake/` 补充该标的逻辑卡片。"],
        ),
        ReportSection(
            index=5,
            title=spec.chapters[4],
            summary="监测市场土壤、上涨宽度、电风扇轮动与资金流状态。",
            metrics={
                "市场土壤标签": latest_regime.get("regime_label") or "--",
                "上涨宽度比例": _fmt_num(
                    (
                        float(latest_regime["breadth_up_ratio"]) * 100.0
                        if latest_regime.get("breadth_up_ratio") is not None
                        else None
                    ),
                    "%",
                ),
                "情绪阶段": latest_regime.get("sentiment_phase") or "--",
                "泡沫温度分": _fmt_num(
                    float(latest_regime["bubble_temp_score"])
                    if latest_regime.get("bubble_temp_score") is not None
                    else None
                ),
            },
            gaps=[g for g in gaps if "申赎净流" in g],
        ),
        ReportSection(
            index=6,
            title=spec.chapters[5],
            summary="输出基于确定性数据的配置观察与显式证伪条件（非自动交易建议）。",
            bullets=[
                f"趋势位置：近 60 日 {_fmt_num(perf['ret_60d_pct'], '%')}，窗口最大回撤 {_fmt_num(perf['max_drawdown_pct'], '%')}。",
                "证伪底线：若宏观流动性 Era 发生 `Regime_Shift` 或标的跌破长期趋势且 ERP 恶化，应触发防守/降仓复核。",
            ],
        ),
    ]
    md = _render_markdown(spec, canonical, effective_as_of, sections, provenance, gaps, wiki_refs)
    log.info("report_skill_generated", skill=spec.skill_id, target=canonical, gaps=len(gaps))
    return StructuredResearchReport(
        skill_id=spec.skill_id,
        skill_name=spec.name,
        pptx_slide_ref=spec.pptx_slide_ref,
        target=canonical,
        as_of=effective_as_of,
        sections=sections,
        data_provenance=provenance,
        missing_gaps=gaps,
        wiki_refs=wiki_refs,
        markdown=md,
    )


def generate_fund_six_module_report(
    fund_code: str,
    *,
    adapter: UnifiedStoreAdapter | None = None,
    as_of: str | None = None,
    extra_context: dict[str, Any] | None = None,
) -> StructuredResearchReport:
    """S10: Transparent 6-Module Deep Fund Analysis on Option-A lake / DataHub + wiki."""
    store = adapter or UnifiedStoreAdapter()
    spec = REPORT_SKILL_REGISTRY["fund-six-module-analysis"]
    cleaned = str(fund_code or "").strip().upper()
    fund_rows = store.read_fund_records(cleaned, as_of=as_of, limit=120)
    extra = extra_context or {}
    bars = store.read_adjusted_bars(cleaned, adjust="qfq", as_of=as_of, limit=260)
    perf = _calc_return_and_drawdown(bars)
    wiki_hits = store.query_wiki_context(
        f"基金 {cleaned} {extra.get('manager', '')}", limit=3, as_of=as_of
    )
    wiki_refs = [h.reference() for h in wiki_hits]
    effective_as_of = as_of or (
        str(fund_rows[0].get("business_date") or "")
        if fund_rows
        else (str(bars[-1]["trade_date"]) if bars else "")
    )
    provenance = ["option_a_unified_lake:fund_records_pit"]
    if bars:
        provenance.append("option_a_unified_lake:bars_daily_raw")
    if wiki_refs:
        provenance.append("research_wiki:wiki_index.sqlite")

    gaps: list[str] = []
    if as_of and not wiki_refs:
        gaps.append("缺少可核验的历史知识版本，未使用当前观点。")
    latest_fund = fund_rows[0] if fund_rows else {}
    fund_payload = load_json_safe(latest_fund.get("payload_json"))
    raw_nav = latest_fund.get("unit_nav")
    if raw_nav is None:
        raw_nav = latest_fund.get("nav")
    raw_acc_nav = latest_fund.get("acc_nav")
    raw_aum = (
        fund_payload.get("aum_billion")
        if fund_payload.get("aum_billion") is not None
        else (
            latest_fund.get("aum_billion")
            if latest_fund.get("aum_billion") is not None
            else extra.get("aum_billion")
        )
    )
    if not fund_rows:
        gaps.append(
            f"统一仓 `fund_records_pit` 暂无 {cleaned} 档案与净值明细（可由 DataHub `get_fund_detail`/`get_fund_kline` 补拉）"
        )
    holdings = extra.get("top_holdings") or fund_payload.get("top_holdings") or []
    if not holdings:
        gaps.append("季报重仓股穿透与行业分布缺失（需传入或通过 DataHub 读取最新季报持仓）")
    manager_info = extra.get("manager_profile") or fund_payload.get("manager_profile") or {}
    if not manager_info:
        gaps.append("基金经理任职年限、管理规模与季报观点一致性需补充历史季报文本")

    sections = [
        ReportSection(
            index=1,
            title=spec.chapters[0],
            summary=f"基金 `{cleaned}` 基本档案、规模与费率核验。",
            metrics={
                "基金代码": cleaned,
                "基金名称": fund_payload.get("name")
                or latest_fund.get("name")
                or extra.get("fund_name")
                or "--",
                "最新净值日期": latest_fund.get("business_date") or "--",
                "最新单位净值": _fmt_num(
                    float(raw_nav) if raw_nav is not None else None,
                    digits=4,
                ),
                "最新累计净值": _fmt_num(
                    float(raw_acc_nav) if raw_acc_nav is not None else None,
                    digits=4,
                ),
                "管理规模(亿)": _fmt_num(float(raw_aum) if raw_aum is not None else None),
            },
            gaps=[g for g in gaps if "fund_records_pit" in g],
        ),
        ReportSection(
            index=2,
            title=spec.chapters[1],
            summary="基于净值/复权行情测算多周期收益、回撤与波动特征。",
            metrics={
                "近 20 日收益": _fmt_num(perf["ret_20d_pct"], "%"),
                "近 60 日收益": _fmt_num(perf["ret_60d_pct"], "%"),
                "近 250 日收益": _fmt_num(perf["ret_250d_pct"], "%"),
                "最大回撤": _fmt_num(perf["max_drawdown_pct"], "%"),
                "年化波动率": _fmt_num(perf["annualized_vol_pct"], "%"),
            },
        ),
        ReportSection(
            index=3,
            title=spec.chapters[2],
            summary="穿透前十大重仓股、申万行业权重与持仓集中度。",
            bullets=[
                f"{item.get('name', '--')} ({item.get('symbol', '--')}): 占比 {item.get('weight_pct', '--')}%"
                for item in holdings[:10]
            ]
            or ["暂无持仓穿透行。"],
            gaps=[g for g in gaps if "重仓股穿透" in g],
        ),
        ReportSection(
            index=4,
            title=spec.chapters[3],
            summary="拆解市值/成长价值风格暴露、行业配置超额与择时贡献。",
            metrics={
                "风格标签": extra.get("style_label") or "--",
                "基准指数": extra.get("benchmark") or "000300.SH",
                "历史样本数": len(fund_rows) or len(bars),
            },
        ),
        ReportSection(
            index=5,
            title=spec.chapters[4],
            summary="评估基金经理任职稳定性、容量边界及季报观点与持仓的言行一致性。",
            metrics={
                "基金经理": manager_info.get("name") or extra.get("manager") or "--",
                "管理年限": manager_info.get("tenure_years") or "--",
            },
            gaps=[g for g in gaps if "基金经理" in g],
        ),
        ReportSection(
            index=6,
            title=spec.chapters[5],
            summary="综合 6 模块定位基金在组合中的角色与替换触发条件。",
            bullets=[
                "若连续两个季度出现显著风格漂移或管理规模突破容量阈值，触发组合复核。",
                "关联知识库节点数：" + str(len(wiki_refs)),
            ],
        ),
    ]
    md = _render_markdown(spec, cleaned, effective_as_of, sections, provenance, gaps, wiki_refs)
    log.info("report_skill_generated", skill=spec.skill_id, target=cleaned, gaps=len(gaps))
    return StructuredResearchReport(
        skill_id=spec.skill_id,
        skill_name=spec.name,
        pptx_slide_ref=spec.pptx_slide_ref,
        target=cleaned,
        as_of=effective_as_of,
        sections=sections,
        data_provenance=provenance,
        missing_gaps=gaps,
        wiki_refs=wiki_refs,
        markdown=md,
    )


def generate_stock_review_report(
    symbol: str,
    *,
    adapter: UnifiedStoreAdapter | None = None,
    as_of: str | None = None,
    extra_context: dict[str, Any] | None = None,
) -> StructuredResearchReport:
    """S11: Transparent 7-Chapter Deep Stock Review (`stock-review`) on Option-A lake + wiki."""
    store = adapter or UnifiedStoreAdapter()
    spec = REPORT_SKILL_REGISTRY["stock-review"]
    canonical = normalize_a_share_symbol(symbol)
    profile = store.read_asset_profile(canonical)
    bars = store.read_adjusted_bars(canonical, adjust="qfq", as_of=as_of, limit=500)
    perf = _calc_return_and_drawdown(bars)
    wyckoff_res = detect_wyckoff_from_unified_store(store, canonical, as_of=as_of, limit=260)
    masters_res = evaluate_masters_from_unified_store(store, canonical, as_of=as_of)
    lhb_res = analyze_lhb_from_unified_store(store, symbol=canonical, as_of=as_of, limit=50)
    holders = store.read_holders_events(canonical, as_of=as_of, limit=8)
    waves_pat = store.read_waves_and_patterns(canonical, as_of=as_of, limit=10)
    ann_res = filter_announcements_from_unified_store(
        store, symbol=canonical, as_of=as_of, limit=30
    )
    regimes = store.read_market_regime(as_of=as_of, limit=5)
    latest_regime = regimes[-1] if regimes else {}

    query_terms = " ".join(
        part
        for part in (
            canonical,
            str(profile.get("name") or ""),
            str(profile.get("sector_sw1") or ""),
        )
        if part
    )
    wiki_hits = store.query_wiki_context(
        query_terms, sw1=profile.get("sector_sw1") or None, limit=5, as_of=as_of
    )
    wiki_refs = [h.reference() for h in wiki_hits]
    effective_as_of = as_of or (str(bars[-1]["trade_date"]) if bars else "")

    provenance = [
        "option_a_unified_lake:dim_assets",
        "option_a_unified_lake:bars_daily_raw+adjustment_factors",
        "option_a_unified_lake:financial_records_pit",
        "option_a_unified_lake:flow_margin_pit",
        "option_a_unified_lake:holders_events_pit",
    ]
    if wiki_refs:
        provenance.append("research_wiki:wiki_index.sqlite")

    eval_obj = masters_res["evaluation"]
    lhb_summary = lhb_res["summary"]
    gaps: list[str] = []
    if as_of and not wiki_refs:
        gaps.append("缺少可核验的历史知识版本，未使用当前观点。")
    if not bars:
        gaps.append(f"统一仓缺少 {canonical} 日线行情")
    if eval_obj.missing_metrics:
        gaps.append(f"PIT 财务/估值指标缺项：{', '.join(eval_obj.missing_metrics)}")
    if not holders:
        gaps.append("股东户数/十大股东历史记录缺失")
    if ann_res.total == 0:
        gaps.append(
            "本地 `doc_metadata_index` 暂无该股公告记录（可通过 DataHub `search_announcements` 补拉）"
        )

    wyckoff_events = wyckoff_res["events"]
    latest_ev = wyckoff_res["latest_event"]

    sections = [
        ReportSection(
            index=1,
            title=spec.chapters[0],
            summary=f"{canonical}（{profile.get('name') or '--'}）归属申万一级 `{profile.get('sector_sw1') or '--'}` / 二级 `{profile.get('sector_sw2') or '--'}`。",
            metrics={
                "标准代码": canonical,
                "公司简称": profile.get("name") or "--",
                "板块类型": profile.get("board_type") or "--",
                "申万一级 / 二级": f"{profile.get('sector_sw1') or '--'} / {profile.get('sector_sw2') or '--'}",
                "ST 风险标识": "是" if profile.get("is_st") else "否",
            },
        ),
        ReportSection(
            index=2,
            title=spec.chapters[1],
            summary="结合动态前复权 K 线、波段记录与威科夫 SPRING/UPTHRUST/SOS/SOW 识别量价结构。",
            metrics={
                "最新收盘(QFQ)": _fmt_num(perf["latest_close"]),
                "近 20 / 60 / 250 日涨跌": f"{_fmt_num(perf['ret_20d_pct'], '%')} / {_fmt_num(perf['ret_60d_pct'], '%')} / {_fmt_num(perf['ret_250d_pct'], '%')}",
                "窗口最大回撤": _fmt_num(perf["max_drawdown_pct"], "%"),
                "威科夫事件数": len(wyckoff_events),
                "最近威科夫信号": (
                    f"{latest_ev.event_type} ({latest_ev.date})" if latest_ev else "--"
                ),
                "历史波段/形态条数": f"{len(waves_pat['waves'])} / {len(waves_pat['patterns'])}",
            },
            bullets=[
                f"{ev.date} [{ev.event_type}] 收盘 {ev.close:.2f}，量比 {ev.volume_ratio}x：{ev.note}"
                for ev in wyckoff_events[-5:]
            ]
            or ["近窗口未检测到显著威科夫突破/弹簧事件。"],
        ),
        ReportSection(
            index=3,
            title=spec.chapters[2],
            summary="严格按 `available_at <= as_of` 提取 PIT 财报与估值并运行 4 流派 10 大师评分。",
            metrics={
                "10 大师加权得分": _fmt_num(eval_obj.weighted_score),
                "价值 / 成长 / 质量 / 周期": (
                    f"{eval_obj.school_scores['value']} / {eval_obj.school_scores['growth']} / "
                    f"{eval_obj.school_scores['quality']} / {eval_obj.school_scores['cycle']}"
                ),
                "ROE(%)": _fmt_num(masters_res["metrics_used"]["roe"], "%"),
                "PE(TTM) / PB": f"{_fmt_num(masters_res['metrics_used']['pe_ttm'])} / {_fmt_num(masters_res['metrics_used']['pb'])}",
                "最新财报可用日": masters_res["latest_financial_available_at"] or "--",
            },
            gaps=[g for g in gaps if "PIT 财务" in g],
        ),
        ReportSection(
            index=4,
            title=spec.chapters[3],
            summary="汇总 Option-A `flow_margin_pit` 龙虎榜净买入与 `holders_events_pit` 股东筹码变化。",
            metrics={
                "龙虎榜记录数": lhb_summary.total_rows,
                "龙虎榜累计净买入": _fmt_num(lhb_summary.total_net_buy),
                "股东记录数": len(holders),
            },
            bullets=[
                f"买方席位 {s['seat'] or '未知'} ({s['date']}) 净买 {s['net_buy']:.2f}"
                for s in lhb_summary.top_buy_seats[:3]
            ]
            or ["近窗口无龙虎榜上榜记录。"],
            gaps=[g for g in gaps if "股东户数" in g],
        ),
        ReportSection(
            index=5,
            title=spec.chapters[4],
            summary="从 `research-wiki` 提取该公司及所属申万行业的当下活逻辑（Active Era）与演进分歧。",
            bullets=[
                f"[[{h.node_id}|{h.title}]] ({h.active_era})：{h.active_thesis_excerpt[:200].replace(chr(10), ' ')}"
                for h in wiki_hits
            ]
            or ["`research-wiki` 尚未沉淀该公司专属叶子页，建议通过 `00-intake/` 首次建档。"],
        ),
        ReportSection(
            index=6,
            title=spec.chapters[5],
            summary="将个股走势置于当前全市场土壤与行业景气度中做相对对照。",
            metrics={
                "全市场土壤": latest_regime.get("regime_label") or "--",
                "市场 ERP": _fmt_num(
                    (
                        float(latest_regime["erp_spread"])
                        if latest_regime.get("erp_spread") is not None
                        else None
                    ),
                    "%",
                ),
                "风格强弱(成长vs价值20d)": _fmt_num(
                    float(latest_regime["growth_vs_value_20d"])
                    if latest_regime.get("growth_vs_value_20d") is not None
                    else None
                ),
            },
        ),
        ReportSection(
            index=7,
            title=spec.chapters[6],
            summary="汇总重大公告触发器、风险排雷提示与逻辑证伪底线。",
            metrics={
                "扫描公告数 / 重大公告数": f"{ann_res.total} / {len(ann_res.matched)}",
                "风险监管类公告数": ann_res.by_category.get("risk_regulatory", 0),
                "资本运作类公告数": ann_res.by_category.get("capital_action", 0),
            },
            bullets=[
                f"排雷初检：ST={bool(profile.get('is_st'))}，风险监管公告={ann_res.by_category.get('risk_regulatory', 0)}。",
                "证伪底线：若后续财报 ROE/现金流显著低于当前 Era 假设或触发风险监管公告，立即执行 `Falsified` 路由复盘。",
            ],
            gaps=[g for g in gaps if "公告记录" in g],
        ),
    ]
    md = _render_markdown(spec, canonical, effective_as_of, sections, provenance, gaps, wiki_refs)
    log.info("report_skill_generated", skill=spec.skill_id, target=canonical, gaps=len(gaps))
    return StructuredResearchReport(
        skill_id=spec.skill_id,
        skill_name=spec.name,
        pptx_slide_ref=spec.pptx_slide_ref,
        target=canonical,
        as_of=effective_as_of,
        sections=sections,
        data_provenance=provenance,
        missing_gaps=gaps,
        wiki_refs=wiki_refs,
        markdown=md,
    )


def generate_earnings_comment_report(
    symbol: str,
    *,
    adapter: UnifiedStoreAdapter | None = None,
    as_of: str | None = None,
    extra_context: dict[str, Any] | None = None,
    visibility: str | None = None,
) -> StructuredResearchReport:
    """S12: Transparent Earnings Comment (`earnings-comment`) on Option-A PIT financials + wiki."""
    store = adapter if adapter is not None else UnifiedStoreAdapter()
    spec = REPORT_SKILL_REGISTRY["earnings-comment"]
    canonical = normalize_a_share_symbol(symbol)
    # Date-only requests retain the existing public, end-of-day contract. An
    # intraday decision needs receipt evidence, unavailable for live extras.
    decision = visibility is not None or (as_of is not None and len(as_of) > 10)
    if decision:
        if visibility is None:
            visibility = "personal"
        if visibility not in ("public", "source", "personal") or not as_of:
            raise ValueError("invalid_decision_visibility_or_cutoff")
        financial_history.shanghai_cutoff(as_of)
        if adapter is None or not adapter.explicit_report_stores:
            raise PermissionError("authorized_report_stores_required")
        profile: dict[str, Any] = {}
        fin = store.read_pit_financials(canonical, as_of=as_of, visibility=visibility)
        ann = filter_important_announcements([])
        consensus: dict[str, Any] = {}
    else:
        profile = store.read_asset_profile(canonical)
        fin = store.read_pit_financials(canonical, as_of=as_of)
        ann = filter_announcements_from_unified_store(
            store,
            symbol=canonical,
            as_of=as_of,
            categories={"earnings", "risk_regulatory"},
            limit=30,
        )
        consensus = (extra_context or {}).get("consensus") or {}
    wiki_hits = store.query_wiki_context(
        f"{canonical} {profile.get('name', '')} 业绩 财报",
        sw1=profile.get("sector_sw1") or None,
        limit=4,
        as_of=as_of,
    )
    wiki_refs = [h.reference() for h in wiki_hits]
    effective_as_of = as_of or str(
        fin.get("latest_available_at") or fin.get("latest_trade_date") or ""
    )

    provenance = ["option_a_unified_lake:financial_records_pit"]
    if not decision or visibility == "public":
        provenance.append("option_a_unified_lake:bars_daily_raw")
    if wiki_refs:
        provenance.append("research_wiki:wiki_index.sqlite")

    gaps: list[str] = []
    if as_of and not wiki_refs:
        gaps.append("缺少可核验的历史知识版本，未使用当前观点。")
    inputs = None
    roe = fin.get("roe_ttm") or {}
    if decision:
        # Only approved version references and computed results leave the adapter.
        # Never serialize the raw rows, receipt log, query or private context.
        inputs = {
            "schema": 1,
            "as_of": as_of,
            "target": canonical,
            "visibility": visibility,
            "financial_refs": fin.get("financial_refs", []),
            "history_gap": fin.get("history_gap"),
            "roe_gap": roe.get("gap"),
            "net_profit": fin.get("net_profit"),
            "net_profit_ref": fin.get("net_profit_ref"),
            "roe_definition": roe.get("definition_id"),
            "roe_ratio": roe.get("ratio"),
            "roe_business_date": roe.get("business_date"),
            "roe_versions": list(roe.get("version_ids") or []),
        }
        if fin.get("history_gap"):
            gaps.append(f"历史财报证据缺口：{fin['history_gap']}")
        if not _has_profit_evidence(inputs):
            gaps.append("缺少可核验的净利润及财报版本。")
        if roe.get("gap"):
            gaps.append(f"滚动归母 ROE 证据缺口：{roe['gap']}")
        gaps.append("公司档案、公告与一致预期缺少对应时点凭据，未纳入当时决策。")
    if not fin.get("records"):
        gaps.append(
            f"统一仓 `financial_records_pit` 暂无 {canonical} 在 `{as_of or 'latest'}` 前的 PIT 财报记录"
        )
    if not decision and not consensus:
        gaps.append(
            "`consensus_pit` 一致预期数据暂缺（需商业源 PAT 入湖或传入 `extra_context['consensus']` 对比超/不及预期）"
        )
    if not decision and ann.total == 0:
        gaps.append("未检索到业绩公告/纪要原文（建议经 `00-intake/` 导入业绩会纪要）")

    actual_ni_yoy = fin.get("yoy_ni")
    exp_ni_yoy = consensus.get("expected_yoy_ni")
    surprise_note = "证据缺失（缺少一致预期基准）"
    if actual_ni_yoy is not None and exp_ni_yoy is not None:
        diff = float(actual_ni_yoy) - float(exp_ni_yoy)
        if diff >= 5.0:
            surprise_note = f"超预期（实际净利同比 {actual_ni_yoy:.2f}% vs 预期 {float(exp_ni_yoy):.2f}%，+{diff:.2f} pct）"
        elif diff <= -5.0:
            surprise_note = f"不及预期（实际净利同比 {actual_ni_yoy:.2f}% vs 预期 {float(exp_ni_yoy):.2f}%，{diff:.2f} pct）"
        else:
            surprise_note = f"符合预期（实际 {actual_ni_yoy:.2f}% vs 预期 {float(exp_ni_yoy):.2f}%，差值 {diff:+.2f} pct）"

    sections = [
        ReportSection(
            index=1,
            title=spec.chapters[0],
            summary=f"{canonical}（{profile.get('name') or '--'}）业绩快览，严格按 PIT 披露可用日 `{fin.get('latest_available_at') or '--'}` 核验。",
            metrics={
                "报告期 (`business_date`)": fin.get("latest_business_date") or "--",
                "PIT 披露可用日 (`available_at`)": fin.get("latest_available_at") or "--",
                "财报可见范围": visibility or "public",
                "业绩记录条数": len(fin.get("records") or []),
            },
            gaps=[g for g in gaps if "financial_records_pit" in g],
        ),
        ReportSection(
            index=2,
            title=spec.chapters[1],
            summary="拆解盈利能力、成长增速与分红现金流核心财务指标。",
            metrics={
                "净利润": fin.get("net_profit"),
                "滚动四季归母 ROE(%)": _fmt_num(roe.get("percent"), "%"),
                "ROE(%)": _fmt_num(fin.get("roe"), "%"),
                "净利同比(%)": _fmt_num(fin.get("yoy_ni"), "%"),
                "毛利率(%)": _fmt_num(fin.get("gp_margin"), "%"),
                "净利率(%)": _fmt_num(fin.get("np_margin"), "%"),
                "EPS(TTM)": _fmt_num(fin.get("eps_ttm")),
                "每股现金分红": _fmt_num(fin.get("cash_div_ps")),
            },
        ),
        ReportSection(
            index=3,
            title=spec.chapters[2],
            summary=f"一致预期比对结论：{surprise_note}。",
            metrics={
                "实际净利同比": _fmt_num(actual_ni_yoy, "%"),
                "一致预期净利同比": _fmt_num(
                    float(exp_ni_yoy) if exp_ni_yoy is not None else None, "%"
                ),
            },
            gaps=[g for g in gaps if "consensus_pit" in g],
        ),
        ReportSection(
            index=4,
            title=spec.chapters[3],
            summary="汇总业绩相关重大公告与 `research-wiki` 现有 Era 分歧线索。",
            bullets=[
                f"[公告] {m.get('business_date') or '--'} {m.get('title') or ''}"
                for m in ann.matched[:5]
            ]
            + [f"[当时观点] {h.title}：{h.active_thesis_excerpt}" for h in wiki_hits]
            or ["本地暂无可核验的公告或观点。"],
            gaps=[g for g in gaps if "业绩公告" in g],
        ),
        ReportSection(
            index=5,
            title=spec.chapters[4],
            summary="提示如何经 `app/research_web/model_updater` 更新三表盈利预测底稿并回写知识库。",
            bullets=[
                "推荐模板：`templates/excel_models/company_three_statement_forecast.xlsx`。",
                "执行路径：`apply_assumption_updates`（公式防覆盖）→ `audit_workbook_formulas`（配平校验）→ `ExcelRelayClient(refresh_wind=True)` → 1-Hop 回写 `research-wiki`。",
            ],
        ),
        ReportSection(
            index=6,
            title=spec.chapters[5],
            summary="核对当前 PIT 估值位置与核心下行风险提示。",
            metrics={
                "最新收盘": _fmt_num(fin.get("latest_close")),
                "PE(TTM)": _fmt_num(fin.get("pe_ttm")),
                "PB(MRQ)": _fmt_num(fin.get("pb")),
                "PS(TTM)": _fmt_num(fin.get("ps_ttm")),
            },
            bullets=[
                "严禁以未披露或事后修正数据替代公告日快照；若盈利预测下修幅度超 15%，应评估是否触发 `Regime_Shift`。",
            ],
        ),
    ]
    md = _render_markdown(spec, canonical, effective_as_of, sections, provenance, gaps, wiki_refs)
    log.info("report_skill_generated", skill=spec.skill_id, target=canonical, gaps=len(gaps))
    return StructuredResearchReport(
        skill_id=spec.skill_id,
        skill_name=spec.name,
        pptx_slide_ref=spec.pptx_slide_ref,
        target=canonical,
        as_of=effective_as_of,
        sections=sections,
        data_provenance=provenance,
        missing_gaps=gaps,
        wiki_refs=wiki_refs,
        markdown=md,
        decision_inputs=inputs,
    )


def generate_report_skill(
    skill_id: str,
    target: str,
    *,
    adapter: UnifiedStoreAdapter | None = None,
    as_of: str | None = None,
    extra_context: dict[str, Any] | None = None,
    visibility: str | None = None,
) -> StructuredResearchReport:
    """Unified dispatcher for the 4 rewritten GJ PPTX report skills."""
    dispatch = {
        "etf-index-valuation-report": generate_etf_index_report,
        "fund-six-module-analysis": generate_fund_six_module_report,
        "stock-review": generate_stock_review_report,
        "earnings-comment": generate_earnings_comment_report,
    }
    if visibility is not None:
        if skill_id != "earnings-comment":
            raise ValueError("visibility_requires_earnings_comment")
        return generate_earnings_comment_report(
            target,
            adapter=adapter,
            as_of=as_of,
            extra_context=extra_context,
            visibility=visibility,
        )
    handler = dispatch.get(skill_id)
    if handler is None:
        raise KeyError(f"unknown_report_skill:{skill_id}")
    return handler(target, adapter=adapter, as_of=as_of, extra_context=extra_context)


def _has_profit_evidence(inputs: dict[str, Any]) -> bool:
    ref = inputs.get("net_profit_ref")
    refs = inputs.get("financial_refs")
    return bool(
        inputs.get("net_profit") is not None
        and isinstance(refs, list)
        and refs
        and isinstance(ref, dict)
        and ref.get("source")
        and ref.get("version_id")
        and ref.get("business_date")
        and ref.get("available_at")
        and {key: ref[key] for key in ("source", "version_id", "business_date")} in refs
    )


def reopen_report_skill(
    report_id: str,
    *,
    load_authorized: Callable[[str], tuple[dict[str, Any], UnifiedStoreAdapter] | None],
) -> dict[str, Any]:
    """Recheck a saved S12 decision against the caller's currently authorized stores.

    The trusted host must check report ownership AND current grants for its sources
    before loading by opaque id. Never accept an adapter or grants from saved JSON.
    """
    loaded = load_authorized(report_id)
    if loaded is None:
        raise PermissionError("report_access_denied")
    saved, adapter = loaded
    result: dict[str, Any] = {
        "original": saved,
        "recalculated": None,
        "status": "unverifiable",
        "gaps": ["历史引用缺失、失效或输入已改变，保留原报告，未用当前资料替代。"],
    }
    if "decision_inputs" not in saved:
        result.update(status="legacy", gaps=["旧格式未保存完整历史引用，仅供原文查阅，无法核验。"])
        return result
    inputs = saved["decision_inputs"]
    cutoff = saved.get("as_of")
    target = saved.get("target")
    if not (
        saved.get("skill_id") == "earnings-comment"
        and isinstance(inputs, dict)
        and inputs.get("schema") == 1
        and isinstance(cutoff, str)
        and cutoff
        and inputs.get("as_of") == cutoff
        and isinstance(target, str)
        and target
        and inputs.get("target") == target
        and inputs.get("visibility") in ("personal", "source", "public")
        and _has_profit_evidence(inputs)
        and inputs.get("roe_definition")
        and saved.get("wiki_refs")
    ):
        return result
    sections = saved.get("sections")
    if (
        not isinstance(sections, list)
        or not sections
        or any(not isinstance(section, dict) for section in sections)
    ):
        return result
    metrics = sections[0].get("metrics")
    if not isinstance(metrics, dict) or metrics.get("财报可见范围") != inputs["visibility"]:
        return result
    try:
        replay = generate_report_skill(
            "earnings-comment",
            target,
            adapter=adapter,
            as_of=cutoff,
            visibility=inputs["visibility"],
        ).to_dict()
    except PermissionError:
        raise
    except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
        log.warning("report_history_unavailable", error_type=type(exc).__name__)
        return result
    if (
        replay.get("decision_inputs") != inputs
        or replay["wiki_refs"] != saved["wiki_refs"]
        or replay["data_provenance"] != saved.get("data_provenance")
    ):
        return result
    if (
        len(sections) != len(replay["sections"])
        or sections[3].get("bullets") != replay["sections"][3]["bullets"]
    ):
        return result
    if [s.get("metrics") for s in sections] != [s["metrics"] for s in replay["sections"]]:
        return result
    # A reproducible gap present on day one differs from losing a reference
    # later. The latter has already failed the exact decision-input comparison.
    gaps = [inputs[key] for key in ("history_gap", "roe_gap") if inputs.get(key)]
    result.update(status="partial" if gaps else "verified", recalculated=replay, gaps=gaps)
    return result
