"""Vibe-Trading On-Demand Skill Router.

Selects only the most relevant investment research skills for a user query instead of injecting
a monolithic prompt containing every workflow, measurably cutting system prompt token overhead
and redundant MCP tool calls.
"""

from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger(__name__)

BASE_WRAPPER_TOKENS = 180
MONOLITHIC_OVERHEAD_TOKENS = 420

SKILL_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "skill_id": "dividend_reproduction",
        "name": "红利策略复现与派息核验",
        "domain": "strategy",
        "description": "复现高股息/红利低波策略，核验分红率、自由现金流覆盖率与股息陷阱。",
        "keywords": (
            "红利",
            "高股息",
            "股息",
            "派息",
            "分红",
            "dividend",
            "yield",
            "红利低波",
            "复现",
            "reproduction",
        ),
        "required_mcp_tools": (
            "get_stock_financials",
            "get_dividend_history",
            "run_strategy_backtest",
        ),
        "sop_steps": (
            "1. 拉取成分股 PIT 历史分红、归母净利润与自由现金流，核验现金分红覆盖率。",
            "2. 剔除一次性特殊分红与资本开支透支标的，防止高股息价值陷阱。",
            "3. 按严格 T-1 调仓口径复现净值曲线，对比基准超额与最大回撤。",
        ),
        "estimated_tokens": 240,
    },
    {
        "skill_id": "three_statement_valuation",
        "name": "三表勾稽与估值建模",
        "domain": "fundamental",
        "description": "核对利润表/资产负债表/现金流量表勾稽关系并构建 DCF 与可比估值区间。",
        "keywords": (
            "三表",
            "估值",
            "dcf",
            "现金流",
            "资产负债表",
            "利润表",
            "pe",
            "pb",
            "ev/ebitda",
            "valuation",
            "three statement",
            "财报",
            "fcf",
        ),
        "required_mcp_tools": (
            "get_stock_financials",
            "get_peer_multiples",
            "get_consensus_estimates",
        ),
        "sop_steps": (
            "1. 抽取近 5 年利润表、资产负债表与现金流量表，校验应收/存货与经营现金流背离。",
            "2. 拆解收入量价驱动、毛利率与资本开支假设，建立敏感性估值矩阵。",
            "3. 输出保守/中性/乐观目标区间与对应论点失效触发阈值。",
        ),
        "estimated_tokens": 290,
    },
    {
        "skill_id": "earnings_call_diff",
        "name": "业绩会与公告口径 Diff",
        "domain": "intel",
        "description": "逐段对比连续两期业绩会纪要、年报 MD&A 与指引口径的边际变化。",
        "keywords": (
            "业绩会",
            "纪要",
            "口径",
            "diff",
            "管理层",
            "指引",
            "guidance",
            "earnings",
            "earnings call",
            "电话会",
            "年报",
            "季报",
            "md&a",
        ),
        "required_mcp_tools": (
            "search_company_filings",
            "get_earnings_transcript",
            "diff_text_snapshots",
        ),
        "sop_steps": (
            "1. 锁定本期与上期公告/业绩会原文快照，按指引、需求、毛利与资本开支分栏对齐。",
            "2. 标出措辞弱化、新增风险项与定量指引上下调幅度，保留原文页码引证。",
            "3. 输出边际预期差清单及需管理层后续验证的关键问题。",
        ),
        "estimated_tokens": 230,
    },
    {
        "skill_id": "factor_purification",
        "name": "因子提纯与过拟合排雷",
        "domain": "quant",
        "description": "对候选 Alpha 因子执行行业/市值/风格中性化、IC 衰减与 OOS 稳健性审计。",
        "keywords": (
            "因子",
            "提纯",
            "中性化",
            "barra",
            "cne6",
            "ic",
            "过拟合",
            "factor",
            "purification",
            "alpha",
            "多因子",
            "风格暴露",
        ),
        "required_mcp_tools": (
            "rwb_pit_quant_factors",
            "run_factor_ic_audit",
            "get_style_exposures",
        ),
        "sop_steps": (
            "1. 执行行业与市值正交化，检验纯因子 RankIC、ICIR 与多空分位单调性。",
            "2. 校验换手率、交易成本侵蚀与滚动 OOS 样本外衰减，排除数据偷窥。",
            "3. 输出因子入库/避坑结论及与其他在架因子的相关性矩阵。",
        ),
        "estimated_tokens": 260,
    },
    {
        "skill_id": "shadow_account_audit",
        "name": "影子账户对账与归因审计",
        "domain": "portfolio",
        "description": "审计影子组合持仓净值、换手滑点、Beta/Alpha 拆解与偏离告警。",
        "keywords": (
            "影子账户",
            "对账",
            "归因",
            "滑点",
            "shadow",
            "audit",
            "持仓",
            "组合",
            "换手",
            "回撤",
            "净值",
            "paper",
        ),
        "required_mcp_tools": (
            "get_shadow_portfolio_ledger",
            "run_portfolio_attribution",
            "get_execution_slippage",
        ),
        "sop_steps": (
            "1. 核对影子账户逐日成交、分红配股与净值曲线，定位异常偏离交易日。",
            "2. 拆解行业配置、选股 Alpha 与冲击成本/滑点损耗占比。",
            "3. 输出组合纠偏清单与再平衡仓位约束建议。",
        ),
        "estimated_tokens": 250,
    },
    {
        "skill_id": "supply_chain_shock",
        "name": "产业链冲击与传导映射",
        "domain": "industry",
        "description": "追踪上游原料、关税或产能供给冲击沿上中下游毛利与订单的传导路径。",
        "keywords": (
            "产业链",
            "供应链",
            "冲击",
            "传导",
            "涨价",
            "缺口",
            "关税",
            "supply chain",
            "shock",
            "上游",
            "下游",
            "产能",
            "库存",
        ),
        "required_mcp_tools": (
            "get_industry_chain_graph",
            "get_commodity_spot_series",
            "search_industry_news",
        ),
        "sop_steps": (
            "1. 定位冲击源头（价格、产能、政策或物流）并量化供需缺口持续窗口。",
            "2. 按成本占比与定价权梳理上中下游受益/受损标的梯队。",
            "3. 设定高频跟踪观测指标（库存、开工率、现货价差）作为验证锚。",
        ),
        "estimated_tokens": 245,
    },
    {
        "skill_id": "prelive_readiness",
        "name": "实盘准备度与熔断闸门核查",
        "domain": "risk",
        "description": "核验策略上实盘前的风控熔断、流动性容量、极端情景压力测试与人工审批门。",
        "keywords": (
            "实盘",
            "准备度",
            "风控",
            "熔断",
            "压测",
            "压力测试",
            "prelive",
            "readiness",
            "kill switch",
            "流动性",
            "准入",
            "上线",
        ),
        "required_mcp_tools": (
            "get_prelive_gate_status",
            "run_stress_scenarios",
            "check_liquidity_capacity",
        ),
        "sop_steps": (
            "1. 逐项核对样本外稳定性、流动性冲击上限、集中度红线与排雷一票否决门。",
            "2. 运行历史极端回撤与流动性枯竭情景压测，确认熔断阈值触发有效。",
            "3. 输出人类最终审批单（绝不自动开启实盘交易）。",
        ),
        "estimated_tokens": 255,
    },
)

MONOLITHIC_BASELINE_TOKENS = (
    BASE_WRAPPER_TOKENS
    + MONOLITHIC_OVERHEAD_TOKENS
    + sum(int(item["estimated_tokens"]) for item in SKILL_CATALOG)
)


def list_skill_catalog() -> list[dict[str, Any]]:
    """Return a JSON-serializable snapshot of all available on-demand research skills."""
    return [
        {
            "skill_id": item["skill_id"],
            "name": item["name"],
            "domain": item["domain"],
            "description": item["description"],
            "keywords": list(item["keywords"]),
            "required_mcp_tools": list(item["required_mcp_tools"]),
            "sop_steps": list(item["sop_steps"]),
            "estimated_tokens": int(item["estimated_tokens"]),
        }
        for item in SKILL_CATALOG
    ]


def _score_skill(
    query_lower: str, query_tokens: set[str], skill: dict[str, Any]
) -> tuple[int, list[str]]:
    score = 0
    matched: list[str] = []
    skill_id = str(skill["skill_id"]).lower()
    if skill_id in query_lower:
        score += 10
        matched.append(skill_id)
    for kw in skill["keywords"]:
        kw_lower = str(kw).lower()
        if not kw_lower:
            continue
        if kw_lower in query_tokens:
            score += 5
            matched.append(str(kw))
        elif kw_lower in query_lower:
            score += 3 if len(kw_lower) >= 2 else 1
            matched.append(str(kw))
    return score, matched


def route_query_to_skills(query: str, *, max_skills: int = 2) -> dict[str, Any]:
    """Deterministically route a research query to only the minimal set of relevant skills."""
    cleaned = query.strip() if isinstance(query, str) else ""
    bounded_max = max(1, min(int(max_skills), len(SKILL_CATALOG)))
    query_lower = cleaned.lower()
    query_tokens = {tok for tok in re.findall(r"[a-z0-9_/]+|[\u4e00-\u9fff]{2,}", query_lower)}

    scored: list[tuple[int, int, dict[str, Any], list[str]]] = []
    for idx, skill in enumerate(SKILL_CATALOG):
        score, matched = _score_skill(query_lower, query_tokens, skill)
        if score > 0:
            scored.append((score, idx, skill, matched))

    scored.sort(key=lambda item: (-item[0], item[1]))
    chosen = scored[:bounded_max]

    selected_skills: list[dict[str, Any]] = []
    required_tools: list[str] = []
    prompt_lines: list[str] = []
    skill_tokens = 0

    for score, _idx, skill, matched in chosen:
        skill_tokens += int(skill["estimated_tokens"])
        for tool in skill["required_mcp_tools"]:
            if tool not in required_tools:
                required_tools.append(tool)
        selected_skills.append(
            {
                "skill_id": skill["skill_id"],
                "name": skill["name"],
                "domain": skill["domain"],
                "description": skill["description"],
                "score": score,
                "matched_keywords": matched,
                "required_mcp_tools": list(skill["required_mcp_tools"]),
                "sop_steps": list(skill["sop_steps"]),
                "estimated_tokens": int(skill["estimated_tokens"]),
            }
        )
        prompt_lines.append(f"## Skill: {skill['skill_id']} ({skill['name']})")
        prompt_lines.append(f"Tools: {', '.join(skill['required_mcp_tools'])}")
        prompt_lines.extend(skill["sop_steps"])

    selected_tokens = BASE_WRAPPER_TOKENS + skill_tokens
    tokens_saved = max(0, MONOLITHIC_BASELINE_TOKENS - selected_tokens)
    savings_pct = round((tokens_saved / MONOLITHIC_BASELINE_TOKENS) * 100.0, 1)

    if prompt_lines:
        prompt_snippet = "\n".join(prompt_lines)
    else:
        prompt_snippet = (
            "未命中专用投研技能，保持最小化基础提示词（不加载多余技能与冗余工具定义）。"
        )

    log.info(
        "vibe_skill_routed selected=%s saved_tokens=%d savings_pct=%.1f",
        [s["skill_id"] for s in selected_skills],
        tokens_saved,
        savings_pct,
    )
    return {
        "query": cleaned,
        "max_skills": bounded_max,
        "selected_skills": selected_skills,
        "selected_skill_ids": [s["skill_id"] for s in selected_skills],
        "required_mcp_tools": required_tools,
        "prompt_snippet": prompt_snippet,
        "budget": {
            "selected_tokens": selected_tokens,
            "monolithic_baseline_tokens": MONOLITHIC_BASELINE_TOKENS,
            "tokens_saved": tokens_saved,
            "savings_pct": savings_pct,
        },
        "catalog_size": len(SKILL_CATALOG),
    }
