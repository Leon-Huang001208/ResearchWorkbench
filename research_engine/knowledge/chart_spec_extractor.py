"""L0/L1 deterministic deconstructor for P0 deep-framework broker reports & 4-element chart specs.

Implements V2-3.5b:
- Parses C1-derived Markdown (`00-intake/derived/*/content.md`) for `P0_deep_framework` reports.
- Extracts standardized 4-element `ChartSpec` (`chart_spec.json`):
  1. `axes` (x_axis, y_axis, unit, frequency)
  2. `data_binding` (Option-A lake_table, series_id/symbol, DataHub tool, Wind/EDB field)
  3. `causal_logic` (transmission chain, lead_lag_months, direction)
  4. `invalidation_conditions` (failure triggers & risk boundaries)
- Enforces an explicit L2 LLM budget guard (`L2ExtractionBudget`, default `allow_l2_llm=False`)
  so bulk LLM refinement never runs without explicit user approval and token caps.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from app.research_web.llm_wiki.graph_schema import (
    SW1_NAME_TO_ID,
    AtomicIntelCard,
    compute_atom_id,
    utc_now_iso,
    utc_today_str,
)
from app.research_web.llm_wiki.graph_vault import (
    apply_one_hop_update,
    submit_intake_atom,
    verify_workdisk_volume_uuid,
)
from core.observability import get_logger

log = get_logger(__name__)

ExtractionTier = Literal["L0_deterministic", "L1_template", "L2_llm_pending"]

_CHART_CAPTION_RE = re.compile(
    r"(?:^|\n)\s*(?:图表?|Figure|Fig\.?)\s*[0-9一二三四五六七八九十]+(?:\.[0-9]+)?\s*[:：.\s]\s*([^\n]{4,90})",
    re.IGNORECASE,
)
_LEAD_LAG_RE = re.compile(
    r"(领先|滞后)[^\n。；;]{0,12}?(\d{1,2})\s*(?:[-~至到]\s*(\d{1,2}))?\s*(个月|月|季度|季|周|天)"
)
_RISK_SECTION_RE = re.compile(r"(?:风险提示|风险因素|失效条件|证伪条件)\s*[:：]?\s*([^\n]{8,220})")

# Deterministic indicator mapping rules connecting report chart titles to Option-A lake / DataHub / Wind
_INDICATOR_BINDING_RULES: tuple[dict[str, Any], ...] = (
    {
        "key": "gold_real_rate",
        "keywords": ("黄金", "金价", "央行购金", "TIPS", "实际利率", "伦敦金", "COMEX"),
        "framework_slug": "gold",
        "y_axis": "黄金价格 / 10Y TIPS 实际利率",
        "unit": "USD/oz · %",
        "frequency": "daily",
        "lake_table": "macro_series_pit",
        "series_id": "US_BOND_10Y",
        "datahub_tool": "get_economic_series",
        "wind_field": "EDB:S0031645 / G0000891",
        "chain": "实际利率下行 + 央行持续购金 → 黄金信用与金融双属性重估",
        "lead_lag_months": 3,
        "direction": "negative",
        "invalidation": (
            "主要央行转为连续净抛售黄金",
            "美国实际利率快速突破周期上沿且财政赤字收敛",
        ),
    },
    {
        "key": "dollar_liquidity",
        "keywords": ("美元", "美联储", "流动性", "SOFR", "TGA", "逆回购", "ON RRP", "美债", "降息"),
        "framework_slug": "dollar",
        "y_axis": "美元流动性 / 美债 10Y 收益率",
        "unit": "% / 亿美元",
        "frequency": "daily",
        "lake_table": "macro_series_pit",
        "series_id": "US_BOND_10Y",
        "datahub_tool": "get_economic_series",
        "wind_field": "EDB:G0000891 / FRED:DFF",
        "chain": "美联储资产负债表 − TGA − ON RRP → 美元净流动性扩张 → 全球风险资产估值抬升",
        "lead_lag_months": 2,
        "direction": "positive",
        "invalidation": (
            "美国核心通胀二次反弹迫使美联储重启紧缩",
            "离岸美元融资基差出现流动性挤兑",
        ),
    },
    {
        "key": "cn_bond_credit",
        "keywords": ("国债", "利率债", "社融", "M1", "M2", "LPR", "信用利差", "债市", "MLF"),
        "framework_slug": "bond-framework",
        "y_axis": "中国 10Y 国债收益率 / 信用脉冲",
        "unit": "%",
        "frequency": "daily",
        "lake_table": "macro_series_pit",
        "series_id": "CN_BOND_10Y",
        "datahub_tool": "get_economic_series",
        "wind_field": "EDB:S0059749 / M0001385",
        "chain": "社融与 M1-M2 剪刀差见底回升 → 实体信用扩张 → 长端利率中枢上移与顺周期占优",
        "lead_lag_months": 6,
        "direction": "positive",
        "invalidation": (
            "宽信用政策受地产与地方化债拖累连续两季不及预期",
            "资金面超预期收紧引发债市负反馈",
        ),
    },
    {
        "key": "a_share_erp_regime",
        "keywords": (
            "ERP",
            "股债性价比",
            "市场宽度",
            "拥挤度",
            "成交额",
            "估值分位",
            "风格轮动",
            "沪深300",
        ),
        "framework_slug": "fund-track-selection",
        "y_axis": "全 A 股债性价比 ERP / 市场宽度",
        "unit": "%",
        "frequency": "daily",
        "lake_table": "market_regime_daily",
        "series_id": "erp_spread",
        "datahub_tool": "get_stock_kline",
        "wind_field": "WSD:000300.SH,PE_TTM",
        "chain": "ERP 升至历史高位 + 市场宽度极度压缩 → 权益中长期赔率打开",
        "lead_lag_months": 3,
        "direction": "positive",
        "invalidation": ("企业盈利周期持续下修导致估值陷阱", "流动性抽血使高 ERP 长期钝化"),
    },
    {
        "key": "ai_capex_compute",
        "keywords": (
            "算力",
            "光模块",
            "CapEx",
            "资本开支",
            "英伟达",
            "GPU",
            "大模型",
            "AI",
            "推理",
            "具身智能",
            "机器人",
        ),
        "framework_slug": "ai-economy",
        "y_axis": "云厂 CapEx / 算力链龙头营收与股价动量",
        "unit": "亿元 / %",
        "frequency": "quarterly",
        "lake_table": "bars_daily_raw",
        "series_id": "300308.SZ",
        "datahub_tool": "get_industry_chain_metrics",
        "wind_field": "WSD:300308.SZ,CLOSE / EDB:AI_CAPEX",
        "chain": "北美云厂 CapEx 指引上修 → 800G/1.6T 光模块与算力硬件订单放量 → 业绩兑现驱动估值扩张",
        "lead_lag_months": 2,
        "direction": "positive",
        "invalidation": (
            "北美头部云厂下调年度 CapEx 增速指引",
            "技术路线迭代导致单卡光模块配比大幅下降",
        ),
    },
    {
        "key": "memory_semiconductor_cycle",
        "keywords": (
            "存储",
            "DRAM",
            "NAND",
            "HBM",
            "半导体",
            "晶圆",
            "费城半导体",
            "芯片",
            "产能利用率",
        ),
        "framework_slug": "memory-chips-60",
        "y_axis": "存储/半导体景气度与现货价格周期",
        "unit": "指数 / %",
        "frequency": "monthly",
        "lake_table": "bars_daily_raw",
        "series_id": "688981.SH",
        "datahub_tool": "get_industry_chain_metrics",
        "wind_field": "EDB:DRAM_SPOT / WSD:688981.SH,CLOSE",
        "chain": "原厂减产控产 + 渠道库存出清 → DRAM/HBM 合约价反转 → 存储板块股价提前 1-2 季度见底",
        "lead_lag_months": 4,
        "direction": "positive",
        "invalidation": ("原厂提前扩产引发新一轮价格战", "下游消费电子与服务器需求同时走弱"),
    },
    {
        "key": "commodity_cycle_supply",
        "keywords": (
            "铜",
            "铝",
            "煤炭",
            "原油",
            "生猪",
            "能繁母猪",
            "库存",
            "开工率",
            "锂",
            "稀土",
            "化工",
        ),
        "framework_slug": "elnino",
        "y_axis": "大宗商品现货/期货价格与库存周期",
        "unit": "元/吨 · 万吨",
        "frequency": "daily",
        "lake_table": "derivatives_daily_raw",
        "series_id": "commodity_cycle",
        "datahub_tool": "get_commodity_fundamentals",
        "wind_field": "EDB:COMMODITY_INVENTORY",
        "chain": "资本开支不足 + 显性库存低位 → 需求边际回暖触发涨价弹性与盈利重估",
        "lead_lag_months": 3,
        "direction": "positive",
        "invalidation": ("海外衰退导致全球工业需求断崖下跌", "高价刺激非计划供给快速复产"),
    },
)


@dataclass(frozen=True)
class L2ExtractionBudget:
    """Explicit human-approval gate and hard token cap for L2 LLM chart/logic extraction."""

    allow_l2_llm: bool = False
    max_l2_reports: int = 20
    max_token_budget: int = 200_000
    approval_note: str = "MANUAL_REQUIRED: 大批量 L2 LLM 精读须经用户显式批准并锁定预算上限"


@dataclass(frozen=True)
class ChartSpec:
    spec_id: str
    title: str
    framework_slug: str
    axes: dict[str, str]
    data_binding: dict[str, Any]
    causal_logic: dict[str, Any]
    invalidation_conditions: list[str]
    provenance: dict[str, Any]
    verified: bool = False
    version: str = "1.0.0"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReportDeconstructionResult:
    doc_id: str
    title: str
    broker: str
    sw1: str
    publish_date: str
    logic_chain: list[str]
    chart_specs: list[ChartSpec]
    risk_warnings: list[str]
    extraction_tier: ExtractionTier


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as tmp:
        tmp.write(text)
        tmp_name = tmp.name
    os.replace(tmp_name, path)


def _match_indicator_rule(text: str) -> dict[str, Any] | None:
    best_rule: dict[str, Any] | None = None
    best_hits = 0
    for rule in _INDICATOR_BINDING_RULES:
        hits = sum(1 for kw in rule["keywords"] if kw.lower() in text.lower())
        if hits > best_hits:
            best_hits = hits
            best_rule = rule
    return best_rule if best_hits > 0 else None


def _parse_lead_lag_months(text: str, default_months: int) -> int:
    match = _LEAD_LAG_RE.search(text)
    if not match:
        return default_months
    direction_word = match.group(1)
    num1 = int(match.group(2))
    num2 = int(match.group(3)) if match.group(3) else num1
    unit = match.group(4)
    avg = (num1 + num2) / 2.0
    if "季" in unit:
        months = round(avg * 3)
    elif "周" in unit:
        months = max(1, round(avg / 4.0))
    elif "天" in unit:
        months = max(1, round(avg / 30.0))
    else:
        months = round(avg)
    return -months if direction_word == "滞后" else months


def _extract_logic_chain(markdown_text: str, *, max_points: int = 4) -> list[str]:
    """Deterministically extract core thesis / conclusion bullets from report Markdown."""
    points: list[str] = []
    for raw_line in markdown_text[:8000].splitlines():
        line = " ".join(raw_line.split()).strip()
        if len(line) < 16 or len(line) > 220:
            continue
        if any(
            line.startswith(prefix)
            for prefix in (
                "核心观点",
                "投资建议",
                "主要结论",
                "逻辑",
                "1.",
                "2.",
                "3.",
                "一、",
                "二、",
                "•",
                "◼",
                "◆",
            )
        ):
            if "免责声明" in line or "证券分析师" in line or "请务必阅读" in line:
                continue
            points.append(line)
            if len(points) >= max_points:
                break
    return points


def _extract_risk_warnings(markdown_text: str) -> list[str]:
    warnings: list[str] = []
    for match in _RISK_SECTION_RE.finditer(markdown_text[:25000]):
        snippet = " ".join(match.group(1).split()).strip("；;。 ")
        if len(snippet) >= 8 and snippet not in warnings:
            warnings.append(snippet[:180])
        if len(warnings) >= 3:
            break
    return warnings


def deconstruct_report_markdown(
    *,
    doc_id: str,
    title: str,
    markdown_text: str,
    broker: str = "",
    sw1: str = "",
    publish_date: str = "",
    max_charts_per_report: int = 3,
    available_lake_series: set[str] | None = None,
) -> ReportDeconstructionResult:
    """L0 zero-token deconstruction of a single deep report into logic chain + 4-element ChartSpecs."""
    logic_chain = _extract_logic_chain(markdown_text)
    risks = _extract_risk_warnings(markdown_text)

    captions: list[str] = []
    for m in _CHART_CAPTION_RE.finditer(markdown_text[:60000]):
        cap = " ".join(m.group(1).split()).strip("：: ")
        if len(cap) >= 5 and "资料来源" not in cap and cap not in captions:
            captions.append(cap)
        if len(captions) >= max_charts_per_report * 3:
            break

    chart_specs: list[ChartSpec] = []
    seen_rules: set[str] = set()
    candidates = captions or [title]
    for cap in candidates:
        rule = _match_indicator_rule(f"{cap} {title} {sw1}")
        if rule is None:
            continue
        rule_key = str(rule["key"])
        # Allow up to one chart spec per distinct binding rule per report to stay concise
        if rule_key in seen_rules:
            continue
        seen_rules.add(rule_key)
        lead_lag = _parse_lead_lag_months(
            f"{cap}\n{markdown_text[:4000]}", int(rule["lead_lag_months"])
        )
        digest = hashlib.sha256(f"{doc_id}|{rule_key}|{cap}".encode()).hexdigest()[:12]
        series_id = str(rule["series_id"])
        verified_in_lake = available_lake_series is not None and series_id in available_lake_series
        invalidation = list(rule["invalidation"])
        if risks:
            invalidation.append(f"研报原文风险提示：{risks[0]}")
        chart_specs.append(
            ChartSpec(
                spec_id=f"cs_{digest}",
                title=cap[:80],
                framework_slug=str(rule["framework_slug"]),
                axes={
                    "x_axis": "日期 / 观测周期 (PIT)",
                    "y_axis": str(rule["y_axis"]),
                    "unit": str(rule["unit"]),
                    "frequency": str(rule["frequency"]),
                },
                data_binding={
                    "lake_table": str(rule["lake_table"]),
                    "series_id_or_symbol": series_id,
                    "datahub_tool": str(rule["datahub_tool"]),
                    "wind_field": str(rule["wind_field"]),
                    "verified_in_lake": verified_in_lake,
                },
                causal_logic={
                    "chain": str(rule["chain"]),
                    "lead_lag_months": lead_lag,
                    "direction": str(rule["direction"]),
                },
                invalidation_conditions=invalidation,
                provenance={
                    "source_doc_id": doc_id,
                    "broker": broker,
                    "report_title": title,
                    "publish_date": publish_date,
                    "sw1": sw1,
                    "extraction_tier": "L0_deterministic",
                    "source_tier": "broker_report",
                },
                verified=verified_in_lake,
            )
        )
        if len(chart_specs) >= max_charts_per_report:
            break

    return ReportDeconstructionResult(
        doc_id=doc_id,
        title=title,
        broker=broker,
        sw1=sw1,
        publish_date=publish_date,
        logic_chain=logic_chain,
        chart_specs=chart_specs,
        risk_warnings=risks,
        extraction_tier="L0_deterministic",
    )


def run_p0_chart_spec_pipeline(
    wiki_root: Path | str,
    *,
    triage_queue_path: Path | str | None = None,
    output_dir: Path | str | None = None,
    max_reports: int = 837,
    write_wiki_one_hop_limit: int = 12,
    l2_budget: L2ExtractionBudget | None = None,
    available_lake_series: set[str] | None = None,
    require_workdisk_uuid: bool = True,
) -> dict[str, Any]:
    """Run L0 deterministic chart-spec extraction across C1 P0_deep_framework reports.

    Writes standardized `chart_spec.json` artifacts to `<wiki_root>/00-intake/chart_specs/`
    and optionally fans out top specs via strict 1-Hop updates to matching SW1 leaf pages.
    """
    wiki_path = Path(wiki_root)
    if require_workdisk_uuid:
        verify_workdisk_volume_uuid(wiki_path)
    budget = l2_budget or L2ExtractionBudget()
    if budget.allow_l2_llm:
        raise PermissionError(
            "l2_llm_execution_requires_explicit_interactive_runner_and_budget_approval"
        )

    queue_file = (
        Path(triage_queue_path)
        if triage_queue_path is not None
        else wiki_path / "00-intake" / "value-triage-queue.json"
    )
    if not queue_file.is_file():
        raise FileNotFoundError(f"value_triage_queue_missing:{queue_file}")
    queue_data = json.loads(queue_file.read_text(encoding="utf-8"))
    p0_items = queue_data.get("P0_deep_framework") or []
    selected = p0_items[: max(0, int(max_reports))]

    specs_root = (
        Path(output_dir) if output_dir is not None else wiki_path / "00-intake" / "chart_specs"
    )
    specs_root.mkdir(parents=True, exist_ok=True)

    all_specs: list[ChartSpec] = []
    by_framework: dict[str, int] = {}
    l2_candidates: list[dict[str, Any]] = []
    processed_reports = 0
    missing_markdown = 0

    for item in selected:
        if not isinstance(item, dict):
            continue
        md_path = Path(str(item.get("markdown_path") or ""))
        if not md_path.is_file():
            missing_markdown += 1
            continue
        md_text = md_path.read_text(encoding="utf-8", errors="replace")
        res = deconstruct_report_markdown(
            doc_id=str(item.get("doc_id") or ""),
            title=str(item.get("title") or ""),
            markdown_text=md_text,
            broker=str(item.get("broker") or ""),
            sw1=str(item.get("sw1") or ""),
            publish_date=str(item.get("publish_date") or ""),
            available_lake_series=available_lake_series,
        )
        processed_reports += 1
        for spec in res.chart_specs:
            all_specs.append(spec)
            by_framework[spec.framework_slug] = by_framework.get(spec.framework_slug, 0) + 1

        # Queue top-depth reports for optional user-approved L2 refinement
        if int(item.get("page_count") or 0) >= 30 and len(l2_candidates) < budget.max_l2_reports:
            l2_candidates.append(
                {
                    "doc_id": res.doc_id,
                    "title": res.title,
                    "broker": res.broker,
                    "sw1": res.sw1,
                    "page_count": int(item.get("page_count") or 0),
                    "l0_chart_specs": len(res.chart_specs),
                    "status": "L2_MANUAL_APPROVAL_REQUIRED",
                }
            )

    # Write deduplicated per-framework & master catalog chart_spec.json files
    catalog_payload = {
        "generated_at": utc_now_iso(),
        "extraction_tier": "L0_deterministic",
        "tokens_consumed": 0,
        "p0_reports_total": len(p0_items),
        "p0_reports_processed": processed_reports,
        "missing_markdown": missing_markdown,
        "chart_specs_count": len(all_specs),
        "by_framework": by_framework,
        "l2_budget_guard": asdict(budget),
        "specs": [spec.to_dict() for spec in all_specs],
    }
    catalog_path = specs_root / "catalog.json"
    _atomic_write_text(catalog_path, json.dumps(catalog_payload, ensure_ascii=False, indent=2))

    # Also write individual chart_spec.json for top specs per framework for fast targeted loading
    per_fw_written: dict[str, int] = {}
    for spec in all_specs:
        cnt = per_fw_written.get(spec.framework_slug, 0)
        if cnt >= 5:
            continue
        per_fw_written[spec.framework_slug] = cnt + 1
        spec_file = specs_root / f"{spec.spec_id}.chart_spec.json"
        _atomic_write_text(spec_file, json.dumps(spec.to_dict(), ensure_ascii=False, indent=2))

    l2_queue_path = specs_root / "l2-approval-queue.json"
    _atomic_write_text(
        l2_queue_path,
        json.dumps(
            {
                "generated_at": utc_now_iso(),
                "budget_guard": asdict(budget),
                "candidates": l2_candidates,
            },
            ensure_ascii=False,
            indent=2,
        ),
    )

    # Optional bounded 1-Hop writeback of representative specs into research-wiki SW1 leaf pages
    wiki_updated_nodes: list[str] = []
    if write_wiki_one_hop_limit > 0:
        seen_sw1: set[str] = set()
        written_hops = 0
        for spec in all_specs:
            sw1 = str(spec.provenance.get("sw1") or "")
            node_id = SW1_NAME_TO_ID.get(sw1)
            if not node_id or sw1 in seen_sw1:
                continue
            target_file = wiki_path / "03-industries" / f"{node_id}.md"
            if not target_file.is_file():
                continue
            seen_sw1.add(sw1)
            claim = (
                f"图表四要素沉淀 [{spec.spec_id}] {spec.title}："
                f"绑定 {spec.data_binding['lake_table']}:{spec.data_binding['series_id_or_symbol']}，"
                f"因果链「{spec.causal_logic['chain']}」（领先/滞后 {spec.causal_logic['lead_lag_months']} 月）"
            )
            card = AtomicIntelCard(
                source_id=str(spec.provenance.get("source_doc_id") or spec.spec_id),
                source_tier="broker_report",
                claim=claim,
                event_date=str(spec.provenance.get("publish_date") or utc_today_str()),
                title=f"L0 图表规格沉淀：{spec.title}",
                evidence=f"chart_spec={spec.spec_id}; wind={spec.data_binding['wind_field']}",
                sw1=sw1,
                suggested_route="Reinforce",
                atom_id=compute_atom_id(
                    source_id=spec.spec_id,
                    claim=claim,
                    event_date=str(spec.provenance.get("publish_date") or ""),
                    target_hint=node_id,
                ),
            )
            submit_intake_atom(wiki_path, card)
            res_hop = apply_one_hop_update(
                wiki_path,
                card,
                [node_id],
                route="Reinforce",
                hop_depth=0,
                max_targets=1,
                rebuild_index=False,
            )
            wiki_updated_nodes.extend(res_hop.touched_nodes)
            written_hops += 1
            if written_hops >= write_wiki_one_hop_limit:
                break
        if wiki_updated_nodes:
            from app.research_web.llm_wiki.wiki_index import rebuild_wiki_index

            rebuild_wiki_index(wiki_path)

    log.info(
        "p0_chart_spec_pipeline_completed",
        processed=processed_reports,
        specs=len(all_specs),
        wiki_hops=len(wiki_updated_nodes),
    )
    return {
        "p0_reports_total": len(p0_items),
        "p0_reports_processed": processed_reports,
        "missing_markdown": missing_markdown,
        "chart_specs_count": len(all_specs),
        "by_framework": by_framework,
        "catalog_path": str(catalog_path),
        "l2_queue_path": str(l2_queue_path),
        "l2_candidates_count": len(l2_candidates),
        "wiki_updated_nodes": wiki_updated_nodes,
        "tokens_consumed": 0,
    }
