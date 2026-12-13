"""Standardized Excel research model template library with Option-A mirror, ExcelRelay & wiki writeback.

Implements V2-3.7:
- 4 standard institutional Excel workbook templates:
  1. `company_three_statement_forecast` (公司三表盈利预测与配平底稿)
  2. `industry_supply_demand_balance` (行业供需平衡表底稿)
  3. `macro_allocation_indicators` (宏观指标与大类资产配置底稿)
  4. `report_chart_reproduction` (研报核心图表复现底稿)
- All `balance_pairs` point to real formula cells (never static literals that mask broken models).
- Provides `evaluate_template_balance_offline` to independently recompute template accounting
  identities from live `Assumptions` inputs before ExcelRelay recalculation, and blocks wiki
  writeback whenever formula audit, offline balance, or ExcelRelay fails.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import openpyxl

from core.observability import get_logger

from ..llm_wiki.graph_schema import AtomicIntelCard, compute_atom_id, utc_today_str
from ..llm_wiki.graph_vault import apply_one_hop_update, submit_intake_atom
from ..research_skills.unified_store_adapter import UnifiedStoreAdapter, normalize_a_share_symbol
from .updater import (
    AssumptionUpdate,
    ExcelRelayClient,
    apply_assumption_updates,
    audit_workbook_formulas,
)

log = get_logger(__name__)

DEFAULT_TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "templates" / "excel_models"


@dataclass(frozen=True)
class ExcelTemplateSpec:
    template_id: str
    filename: str
    title: str
    category: str
    description: str
    # Real formula cells (post-Excel-recalc balance pairs)
    balance_pairs: tuple[tuple[str, str, str, float], ...]
    wind_formula_examples: tuple[str, ...]


EXCEL_TEMPLATE_REGISTRY: dict[str, ExcelTemplateSpec] = {
    "company_three_statement_forecast": ExcelTemplateSpec(
        template_id="company_three_statement_forecast",
        filename="company_three_statement_forecast.xlsx",
        title="公司三表盈利预测底稿",
        category="公司研究",
        description="包含 Assumptions 假设区、Three_Statements 利润/资产负债/现金流公式配平表、Wind_Refresh 与 Option-A 统一仓回填区。",
        balance_pairs=(("Three_Statements", "B8", "B9", 1e-4),),
        wind_formula_examples=('=WSD("600519.SH","close","2025-01-01","2026-12-31")',),
    ),
    "industry_supply_demand_balance": ExcelTemplateSpec(
        template_id="industry_supply_demand_balance",
        filename="industry_supply_demand_balance.xlsx",
        title="行业供需平衡表底稿",
        category="行业研究",
        description="包含产能/开工率/需求假设区、Supply_Demand_Balance 供需缺口与库存守恒公式表及 Wind EDB 刷新区。",
        balance_pairs=(("Supply_Demand_Balance", "B8", "B9", 1e-4),),
        wind_formula_examples=('=EDB("S5116622","2025-01-01","2026-12-31")',),
    ),
    "macro_allocation_indicators": ExcelTemplateSpec(
        template_id="macro_allocation_indicators",
        filename="macro_allocation_indicators.xlsx",
        title="宏观指标与大类资产配置底稿",
        category="宏观策略",
        description="包含大类权重假设区、Macro_Dashboard 利率/利差公式区、Wind EDB 刷新区与 Option-A macro_series_pit 回填区。",
        balance_pairs=(("Assumptions", "B6", "B8", 1e-4),),
        wind_formula_examples=('=EDB("S0059749","2025-01-01","2026-12-31")',),
    ),
    "report_chart_reproduction": ExcelTemplateSpec(
        template_id="report_chart_reproduction",
        filename="report_chart_reproduction.xlsx",
        title="研报核心图表复现底稿",
        category="研报验真",
        description="绑定 chart_spec.json 四要素（横纵轴/底层字段/因果领先滞后/失效条件），按绑定字段动态生成 Wind 公式。",
        balance_pairs=(),
        wind_formula_examples=('=EDB("S0059749","2025-01-01","2026-12-31")',),
    ),
}


def list_excel_templates() -> list[dict[str, Any]]:
    """Return catalog metadata for all standardized Excel research templates."""
    return [
        {
            "template_id": spec.template_id,
            "filename": spec.filename,
            "title": spec.title,
            "category": spec.category,
            "description": spec.description,
            "balance_pairs": list(spec.balance_pairs),
            "wind_formula_examples": list(spec.wind_formula_examples),
        }
        for spec in EXCEL_TEMPLATE_REGISTRY.values()
    ]


def _wind_formula_from_spec(wind_field: str) -> str:
    """Convert chart_spec `wind_field` descriptor (e.g. `EDB:S0059749` or `WSD:300308.SZ,CLOSE`) to Excel formula."""
    primary = str(wind_field or "").split("/")[0].strip()
    if primary.upper().startswith("EDB:"):
        code = primary.split(":", 1)[1].strip()
        if code:
            return f'=EDB("{code}","2025-01-01","2026-12-31")'
    if primary.upper().startswith("WSD:"):
        rest = primary.split(":", 1)[1].strip()
        parts = [p.strip() for p in rest.split(",") if p.strip()]
        if len(parts) >= 2:
            return f'=WSD("{parts[0]}","{parts[1]}","2025-01-01","2026-12-31")'
        if parts:
            return f'=WSD("{parts[0]}","close","2025-01-01","2026-12-31")'
    if primary.upper().startswith("WSS:"):
        rest = primary.split(":", 1)[1].strip()
        parts = [p.strip() for p in rest.split(",") if p.strip()]
        if len(parts) >= 2:
            return f'=WSS("{parts[0]}","{parts[1]}","tradeDate=20261211")'
    return '=EDB("S0059749","2025-01-01","2026-12-31")'


def _build_company_three_statement(
    wb: openpyxl.Workbook,
    *,
    symbol: str = "600519.SH",
    adapter: UnifiedStoreAdapter | None = None,
) -> None:
    canonical = normalize_a_share_symbol(symbol) or "600519.SH"
    ws_a = wb.active
    assert ws_a is not None
    ws_a.title = "Assumptions"
    ws_a.append(["Parameter", "Value", "Unit", "Note"])
    ws_a.append(["Symbol", canonical, "code", "研究标的"])
    ws_a.append(["Base_Revenue", 1500.0, "亿元", "基期营业收入"])
    ws_a.append(["Revenue_Growth", 0.12, "ratio", "预测收入增速"])
    ws_a.append(["Gross_Margin", 0.90, "ratio", "预测毛利率"])
    ws_a.append(["OpEx_Ratio", 0.18, "ratio", "期间费用率"])
    ws_a.append(["Tax_Rate", 0.25, "ratio", "有效所得税率"])
    ws_a.append(["Initial_Cash", 1800.0, "亿元", "期初货币资金"])
    ws_a.append(["Other_Assets", 1200.0, "亿元", "其他资产"])
    ws_a.append(["Total_Liabilities", 600.0, "亿元", "总负债"])
    ws_a.append(["Initial_Equity", 2400.0, "亿元", "期初所有者权益"])

    ws_s = wb.create_sheet("Three_Statements")
    ws_s.append(["Line_Item", "Forecast_T1", "Formula_Description"])
    ws_s.append(["Revenue", "=Assumptions!B3*(1+Assumptions!B4)", "预测营业收入"])
    ws_s.append(["Gross_Profit", "=B2*Assumptions!B5", "预测毛利"])
    ws_s.append(["EBIT", "=B3-B2*Assumptions!B6", "息税前利润"])
    ws_s.append(["Net_Profit", "=B4*(1-Assumptions!B7)", "归母净利润"])
    ws_s.append(["Ending_Cash", "=Assumptions!B8+B5", "期末货币资金（假设经营净现流近似净利）"])
    ws_s.append(["Other_Assets", "=Assumptions!B9", "其他资产"])
    ws_s.append(["Total_Assets", "=B6+B7", "资产总计（真实公式 B8）"])
    ws_s.append(
        [
            "Total_Liab_Plus_Equity",
            "=Assumptions!B10+(Assumptions!B11+B5)",
            "负债+权益（真实公式 B9）",
        ]
    )
    ws_s.append(["Balance_Diff", "=B8-B9", "资产负债表配平差额（真实公式，必须为0）"])

    ws_w = wb.create_sheet("Wind_Refresh")
    ws_w.append(["Metric", "Wind_Formula", "Description"])
    ws_w.append(
        ["Latest_Close", f'=WSD("{canonical}","close","2025-01-01","2026-12-31")', "Wind 日收盘价"]
    )
    ws_w.append(
        [
            "ROE_and_PE",
            f'=WSS("{canonical}","roe_avg,pe_ttm","tradeDate=20261211")',
            "Wind 截面 ROE 与 PE",
        ]
    )

    ws_m = wb.create_sheet("Local_Warehouse_Mirror")
    ws_m.append(["Field", "Value", "Source"])
    if adapter is not None and adapter.lake_available:
        fin = adapter.read_pit_financials(canonical)
        for key in (
            "latest_trade_date",
            "latest_close",
            "pe_ttm",
            "pb",
            "roe",
            "yoy_ni",
            "np_margin",
            "gp_margin",
        ):
            ws_m.append([key, fin.get(key), "option_a_unified_lake"])
    else:
        ws_m.append(["status", "template_seed_offline", "option_a_unified_lake"])


def _build_industry_supply_demand(wb: openpyxl.Workbook, *, industry: str = "存储芯片") -> None:
    ws_a = wb.active
    assert ws_a is not None
    ws_a.title = "Assumptions"
    ws_a.append(["Parameter", "Value", "Unit", "Note"])
    ws_a.append(["Industry", industry, "text", "研究行业"])
    ws_a.append(["Capacity_Base", 1000.0, "万片/年", "基期名义产能"])
    ws_a.append(["Utilization_Rate", 0.85, "ratio", "平均产能利用率"])
    ws_a.append(["Import_Net", 50.0, "万片/年", "净进口量"])
    ws_a.append(["Demand_Base", 820.0, "万片/年", "基期总需求"])
    ws_a.append(["Demand_Growth", 0.10, "ratio", "需求同比增速"])
    ws_a.append(["Beginning_Inventory", 120.0, "万片", "期初库存"])

    ws_b = wb.create_sheet("Supply_Demand_Balance")
    ws_b.append(["Metric", "Value", "Note"])
    ws_b.append(["Effective_Supply", "=Assumptions!B3*Assumptions!B4+Assumptions!B5", "有效总供给"])
    ws_b.append(["Forecast_Demand", "=Assumptions!B6*(1+Assumptions!B7)", "预测总需求"])
    ws_b.append(["Supply_Demand_Gap", "=B2-B3", "供需缺口（正=过剩，负=紧缺）"])
    ws_b.append(["Balance_Ratio", "=B2/B3", "供需比"])
    ws_b.append(["Beginning_Inventory", "=Assumptions!B8", "期初库存"])
    ws_b.append(["Ending_Inventory", "=B6+B4", "期末库存"])
    ws_b.append(["Conservation_LHS", "=B6+B2", "期初库存+供给（真实公式 B8）"])
    ws_b.append(["Conservation_RHS", "=B3+B7", "需求+期末库存（真实公式 B9）"])

    ws_w = wb.create_sheet("Wind_Refresh")
    ws_w.append(["Indicator", "Wind_Formula", "Note"])
    ws_w.append(["Spot_Price", '=EDB("S5116622","2025-01-01","2026-12-31")', "行业现货价格指数"])
    ws_w.append(
        ["Industry_Inventory", '=EDB("S5116623","2025-01-01","2026-12-31")', "行业显性库存"]
    )


def _build_macro_allocation(
    wb: openpyxl.Workbook,
    *,
    adapter: UnifiedStoreAdapter | None = None,
) -> None:
    ws_a = wb.active
    assert ws_a is not None
    ws_a.title = "Assumptions"
    ws_a.append(["Asset_Class", "Target_Weight", "Min_Weight", "Max_Weight"])
    ws_a.append(["A_Share_Equity", 0.35, 0.0, 0.70])
    ws_a.append(["CN_Treasury_Bond", 0.35, 0.10, 0.70])
    ws_a.append(["Gold_Commodities", 0.15, 0.0, 0.30])
    ws_a.append(["Cash_MoneyMarket", 0.15, 0.05, 0.60])
    ws_a.append(["Weight_Sum_Formula", "=SUM(B2:B5)", "", "权重总和公式 B6（必须等于 1.0）"])
    ws_a.append(["Rebalance_Band", 0.05, "", "偏离再平衡阈值"])
    ws_a.append(["Weight_Target", 1.0, "", "目标权重和基准 B8"])

    ws_d = wb.create_sheet("Macro_Dashboard")
    ws_d.append(["Indicator", "Latest_Value", "Unit", "Formula_Or_Source"])
    cn10y = 2.0
    us10y = 4.2
    if adapter is not None and adapter.lake_available:
        cn_rows = adapter.read_macro_series("CN_BOND_10Y", limit=1)
        us_rows = adapter.read_macro_series("US_BOND_10Y", limit=1)
        if cn_rows:
            cn10y = float(cn_rows[-1]["value"])
        if us_rows:
            us10y = float(us_rows[-1]["value"])
    ws_d.append(["CN_BOND_10Y", round(cn10y, 4), "%", "option_a_unified_lake:macro_series_pit"])
    ws_d.append(["US_BOND_10Y", round(us10y, 4), "%", "option_a_unified_lake:macro_series_pit"])
    ws_d.append(["CN_US_Spread_10Y", "=B2-B3", "%", "中美10Y利差"])

    ws_w = wb.create_sheet("Wind_Refresh")
    ws_w.append(["Series", "Wind_Formula", "Note"])
    ws_w.append(["CN_10Y", '=EDB("S0059749","2025-01-01","2026-12-31")', "中债10Y国债到期收益率"])
    ws_w.append(["US_10Y", '=EDB("G0000891","2025-01-01","2026-12-31")', "美债10Y收益率"])
    ws_w.append(["CN_M1_YOY", '=EDB("M0001383","2025-01-01","2026-12-31")', "中国M1同比"])


def _build_report_chart_reproduction(
    wb: openpyxl.Workbook,
    *,
    chart_spec: dict[str, Any] | None = None,
    adapter: UnifiedStoreAdapter | None = None,
) -> None:
    spec = chart_spec or {
        "spec_id": "cs_live_bond_cn10y",
        "title": "中国 10Y 国债收益率复现底稿",
        "axes": {"x_axis": "日期", "y_axis": "10Y收益率", "unit": "%", "frequency": "daily"},
        "data_binding": {
            "lake_table": "macro_series_pit",
            "series_id_or_symbol": "CN_BOND_10Y",
            "wind_field": "EDB:S0059749",
        },
        "causal_logic": {
            "chain": "信用脉冲领先长端利率",
            "lead_lag_months": 6,
            "direction": "positive",
        },
        "invalidation_conditions": ["宽信用持续受阻"],
    }
    ws_m = wb.active
    assert ws_m is not None
    ws_m.title = "Chart_Spec_Meta"
    ws_m.append(["Element", "Field", "Value"])
    ws_m.append(["Identity", "spec_id", str(spec.get("spec_id") or "")])
    ws_m.append(["Identity", "title", str(spec.get("title") or "")])
    axes = spec.get("axes") or {}
    ws_m.append(
        ["1_Axes", "x_axis / y_axis", f"{axes.get('x_axis', '')} / {axes.get('y_axis', '')}"]
    )
    ws_m.append(
        ["1_Axes", "unit / frequency", f"{axes.get('unit', '')} / {axes.get('frequency', '')}"]
    )
    binding = spec.get("data_binding") or {}
    ws_m.append(["2_DataBinding", "lake_table", str(binding.get("lake_table") or "")])
    ws_m.append(
        ["2_DataBinding", "series_id_or_symbol", str(binding.get("series_id_or_symbol") or "")]
    )
    ws_m.append(["2_DataBinding", "wind_field", str(binding.get("wind_field") or "")])
    causal = spec.get("causal_logic") or {}
    ws_m.append(["3_CausalLogic", "chain", str(causal.get("chain") or "")])
    ws_m.append(["3_CausalLogic", "lead_lag_months", int(causal.get("lead_lag_months") or 0)])
    ws_m.append(
        ["4_Invalidation", "conditions", "；".join(spec.get("invalidation_conditions") or [])]
    )

    ws_d = wb.create_sheet("Series_Data")
    ws_d.append(["Date", "Value", "Diff_Prev"])
    rows: list[tuple[str, float]] = []
    if adapter is not None and adapter.lake_available:
        tbl = str(binding.get("lake_table") or "")
        key = str(binding.get("series_id_or_symbol") or "")
        if tbl == "macro_series_pit" and key:
            rows = [
                (str(r["date"]), float(r["value"]))
                for r in adapter.read_macro_series(key, limit=24)
                if r.get("value") is not None
            ]
        elif tbl == "bars_daily_raw" and key:
            rows = [
                (str(r["trade_date"]), float(r["close"]))
                for r in adapter.read_adjusted_bars(key, adjust="qfq", limit=24)
                if r.get("close") is not None
            ]
    if not rows:
        rows = [("2026-10-01", 2.10), ("2026-11-01", 2.05), ("2026-12-01", 1.98)]
    for idx, (dt, val) in enumerate(rows, start=2):
        diff_formula = f"=B{idx}-B{idx - 1}" if idx > 2 else 0.0
        ws_d.append([dt, round(val, 4), diff_formula])

    ws_w = wb.create_sheet("Wind_Refresh")
    ws_w.append(["Field", "Wind_Formula"])
    ws_w.append(["Primary_Series", _wind_formula_from_spec(str(binding.get("wind_field") or ""))])


def _num_cell(ws: Any, coord: str) -> float | None:
    val = ws[coord].value
    if isinstance(val, (int, float)):
        return float(val)
    return None


def evaluate_template_balance_offline(
    workbook_path: Path,
    template_id: str,
    *,
    tolerance: float = 1e-4,
) -> list[dict[str, Any]]:
    """Independently recompute template accounting/weight identities from live Assumptions cells.

    Prevents false-positive balance checks on un-recalculated openpyxl workbooks while detecting
    broken assumptions (e.g. Initial_Cash != Liabilities+Equity - Other_Assets or weights != 1.0).
    """
    wb = openpyxl.load_workbook(workbook_path, data_only=False)
    checks: list[dict[str, Any]] = []

    if template_id == "company_three_statement_forecast" and "Assumptions" in wb.sheetnames:
        ws = wb["Assumptions"]
        vals = [_num_cell(ws, c) for c in ("B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11")]
        if all(v is not None for v in vals):
            base_rev, g, gm, opex, tax, init_cash, other_a, liab, init_eq = [
                float(v) for v in vals if v is not None
            ]
            rev = base_rev * (1.0 + g)
            ebit = rev * gm - rev * opex
            net_profit = ebit * (1.0 - tax)
            total_assets = (init_cash + net_profit) + other_a
            total_liab_eq = liab + (init_eq + net_profit)
            diff = abs(total_assets - total_liab_eq)
            checks.append(
                {
                    "sheet": "Three_Statements",
                    "lhs": "B8(Total_Assets)",
                    "rhs": "B9(Total_Liab_Plus_Equity)",
                    "lhs_value": round(total_assets, 6),
                    "rhs_value": round(total_liab_eq, 6),
                    "diff": round(diff, 6),
                    "tolerance": tolerance,
                    "passed": diff <= tolerance,
                    "mode": "offline_formula_recompute",
                }
            )
        else:
            checks.append(
                {
                    "sheet": "Three_Statements",
                    "lhs": "B8",
                    "rhs": "B9",
                    "diff": None,
                    "tolerance": tolerance,
                    "passed": False,
                    "mode": "offline_formula_recompute",
                }
            )
    elif template_id == "industry_supply_demand_balance" and "Assumptions" in wb.sheetnames:
        ws = wb["Assumptions"]
        vals = [_num_cell(ws, c) for c in ("B3", "B4", "B5", "B6", "B7", "B8")]
        if all(v is not None for v in vals):
            cap, util, imp, dem_base, dem_g, beg_inv = [float(v) for v in vals if v is not None]
            eff_sup = cap * util + imp
            fc_dem = dem_base * (1.0 + dem_g)
            end_inv = beg_inv + (eff_sup - fc_dem)
            lhs = beg_inv + eff_sup
            rhs = fc_dem + end_inv
            diff = abs(lhs - rhs)
            ok = diff <= tolerance and end_inv >= 0.0
            checks.append(
                {
                    "sheet": "Supply_Demand_Balance",
                    "lhs": "B8(Conservation_LHS)",
                    "rhs": "B9(Conservation_RHS)",
                    "lhs_value": round(lhs, 6),
                    "rhs_value": round(rhs, 6),
                    "ending_inventory": round(end_inv, 6),
                    "diff": round(diff, 6),
                    "tolerance": tolerance,
                    "passed": ok,
                    "mode": "offline_formula_recompute",
                }
            )
    elif template_id == "macro_allocation_indicators" and "Assumptions" in wb.sheetnames:
        ws = wb["Assumptions"]
        weights = [_num_cell(ws, c) for c in ("B2", "B3", "B4", "B5")]
        target = _num_cell(ws, "B8")
        if all(v is not None for v in weights) and target is not None:
            w_sum = sum(float(v) for v in weights if v is not None)
            diff = abs(w_sum - target)
            checks.append(
                {
                    "sheet": "Assumptions",
                    "lhs": "B6(SUM(B2:B5))",
                    "rhs": "B8(Weight_Target)",
                    "lhs_value": round(w_sum, 6),
                    "rhs_value": round(target, 6),
                    "diff": round(diff, 6),
                    "tolerance": tolerance,
                    "passed": diff <= tolerance,
                    "mode": "offline_formula_recompute",
                }
            )
        else:
            checks.append(
                {
                    "sheet": "Assumptions",
                    "lhs": "B6",
                    "rhs": "B8",
                    "diff": None,
                    "tolerance": tolerance,
                    "passed": False,
                    "mode": "offline_formula_recompute",
                }
            )
    return checks


def build_template_workbook(
    template_id: str,
    output_path: Path,
    *,
    symbol: str = "600519.SH",
    industry: str = "存储芯片",
    chart_spec: dict[str, Any] | None = None,
    adapter: UnifiedStoreAdapter | None = None,
) -> Path:
    """Atomically create a standardized Excel research workbook template on disk."""
    if template_id not in EXCEL_TEMPLATE_REGISTRY:
        raise KeyError(f"unknown_excel_template:{template_id}")
    wb = openpyxl.Workbook()
    if template_id == "company_three_statement_forecast":
        _build_company_three_statement(wb, symbol=symbol, adapter=adapter)
    elif template_id == "industry_supply_demand_balance":
        _build_industry_supply_demand(wb, industry=industry)
    elif template_id == "macro_allocation_indicators":
        _build_macro_allocation(wb, adapter=adapter)
    elif template_id == "report_chart_reproduction":
        _build_report_chart_reproduction(wb, chart_spec=chart_spec, adapter=adapter)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=output_path.parent,
        prefix=f".{output_path.name}.",
        suffix=".xlsx.tmp",
        delete=False,
    ) as tmp:
        tmp_path = Path(tmp.name)
    try:
        wb.save(tmp_path)
        os.replace(tmp_path, output_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    log.info("model_updater_template_built", template_id=template_id, path=str(output_path))
    return output_path


def materialize_all_templates(
    output_dir: Path | None = None,
    *,
    adapter: UnifiedStoreAdapter | None = None,
) -> dict[str, Path]:
    """Generate all 4 standard institutional Excel research templates into `output_dir`."""
    target_dir = output_dir or DEFAULT_TEMPLATE_DIR
    written: dict[str, Path] = {}
    for tid, spec in EXCEL_TEMPLATE_REGISTRY.items():
        path = target_dir / spec.filename
        build_template_workbook(tid, path, adapter=adapter)
        written[tid] = path
    return written


async def run_model_update_and_wiki_writeback(
    workbook_path: Path,
    output_path: Path,
    updates: list[AssumptionUpdate],
    *,
    template_id: str | None = None,
    balance_pairs: list[tuple[str, str, str, float]] | None = None,
    relay_client: ExcelRelayClient | None = None,
    refresh_wind: bool = True,
    wiki_root: Path | None = None,
    wiki_target_node_ids: list[str] | None = None,
    summary_title: str = "投研底稿更新回写",
) -> dict[str, Any]:
    """Execute full model update loop: update -> audit -> optional ExcelRelay -> gated 1-Hop wiki writeback.

    Never writes a passing receipt to research-wiki when formula errors, balance failures, or relay errors occur.
    """
    changes = apply_assumption_updates(workbook_path, updates, output_path)
    pairs = list(balance_pairs or [])
    if not pairs and template_id and template_id in EXCEL_TEMPLATE_REGISTRY:
        pairs = list(EXCEL_TEMPLATE_REGISTRY[template_id].balance_pairs)

    # 1. Pre-relay formula token scan + offline independent accounting identity verification
    pre_audit = audit_workbook_formulas(output_path)
    offline_checks = (
        evaluate_template_balance_offline(output_path, template_id) if template_id else []
    )
    offline_passed = all(c["passed"] for c in offline_checks) if offline_checks else True

    relay_receipt: dict[str, Any] | None = None
    relay_error: str | None = None
    final_path = output_path
    balance_checks = list(offline_checks)
    balance_mode = "offline_formula_recompute_pending_excel_relay"

    # 2. Optional ExcelRelayClient(refresh_wind=True) recalculation with structured error handling
    if relay_client is not None and pre_audit.needs_excel_relay:
        recalc_path = output_path.with_name(f"{output_path.stem}.recalc{output_path.suffix}")
        try:
            relay_receipt = await relay_client.recalculate_workbook(
                output_path,
                recalc_path,
                refresh_wind=refresh_wind,
            )
            final_path = recalc_path
        except (httpx.HTTPError, RuntimeError, OSError, ValueError) as exc:
            relay_error = str(exc)
            relay_receipt = {"status": "relay_failed", "error": relay_error}
            log.warning(
                "model_updater_excel_relay_error", workbook=output_path.name, error=relay_error
            )

    # 3. Post-relay formula & cached balance verification (if relay returned cached values)
    post_audit = audit_workbook_formulas(
        final_path, balance_pairs=pairs if relay_receipt and relay_error is None else None
    )
    if relay_receipt and relay_error is None:
        # If ExcelRelay actually populated cached formula values, enforce them; if mock returned
        # un-evaluated formula cells (None), combine with offline recompute and mark honestly.
        cached_populated = all(
            c.get("lhs_value") is not None and c.get("rhs_value") is not None
            for c in post_audit.balance_checks
        )
        if post_audit.balance_checks and cached_populated:
            balance_checks = post_audit.balance_checks
            balance_mode = "post_excel_relay_verified"
            balance_ok = all(c["passed"] for c in balance_checks)
        else:
            rechecked_offline = (
                evaluate_template_balance_offline(final_path, template_id) if template_id else []
            )
            balance_checks = rechecked_offline or post_audit.balance_checks
            balance_mode = "offline_formula_recompute_cached_values_missing"
            balance_ok = (
                all(c["passed"] for c in rechecked_offline)
                if rechecked_offline
                else post_audit.passed
            )
    else:
        balance_ok = offline_passed

    overall_passed = (
        not post_audit.formula_errors
        and balance_ok
        and relay_error is None
        and (relay_receipt is None or relay_receipt.get("status") == "completed")
    )

    # 4. Gated 1-Hop writeback to research-wiki ONLY when overall audit strictly passes
    wiki_receipt: dict[str, Any] | None = None
    if wiki_root is not None and wiki_target_node_ids:
        if not overall_passed:
            wiki_receipt = {
                "skipped_reason": "audit_or_relay_failed",
                "touched_nodes": [],
            }
            log.warning(
                "model_updater_wiki_writeback_blocked",
                workbook=final_path.name,
                formula_errors=len(post_audit.formula_errors),
                balance_ok=balance_ok,
                relay_error=relay_error or "",
            )
        else:
            change_desc = "; ".join(
                f"{c.sheet}!{c.cell}: {c.old_value}->{c.new_value}" for c in changes
            )
            claim = (
                f"Excel 底稿 `{final_path.name}` 更新并审计通过（模式 {balance_mode}，公式错误 0、"
                f"Wind 公式 {len(post_audit.wind_formulas)}、配平检查 {len(balance_checks)} 项通过）："
                f"{change_desc[:180]}"
            )
            atom = AtomicIntelCard(
                source_id=f"excel_model:{final_path.stem}",
                source_tier="datahub_snapshot",
                claim=claim,
                event_date=utc_today_str(),
                title=summary_title,
                evidence=f"workbook={final_path.name}; mode={balance_mode}",
                suggested_route="Reinforce",
                atom_id=compute_atom_id(
                    source_id=f"excel_model:{final_path.stem}",
                    claim=claim,
                    event_date=utc_today_str(),
                    target_hint=",".join(wiki_target_node_ids),
                ),
            )
            submit_intake_atom(wiki_root, atom)
            hop = apply_one_hop_update(
                wiki_root,
                atom,
                wiki_target_node_ids,
                route="Reinforce",
                hop_depth=0,
                max_targets=2,
                rebuild_index=True,
            )
            wiki_receipt = {
                "atom_id": hop.atom_id,
                "touched_nodes": list(hop.touched_nodes),
                "skipped_idempotent": list(hop.skipped_idempotent),
            }

    log.info(
        "model_updater_closed_loop_finished",
        workbook=final_path.name,
        audit_passed=overall_passed,
        balance_mode=balance_mode,
        relay_used=relay_receipt is not None,
        wiki_writeback=bool(wiki_receipt and wiki_receipt.get("touched_nodes")),
    )
    return {
        "final_workbook_path": str(final_path),
        "changes_count": len(changes),
        "audit": {
            "passed": overall_passed,
            "balance_mode": balance_mode,
            "formula_errors": post_audit.formula_errors,
            "wind_formula_count": len(post_audit.wind_formulas),
            "needs_excel_relay": post_audit.needs_excel_relay,
            "balance_checks": balance_checks,
        },
        "relay_receipt": relay_receipt,
        "wiki_writeback": wiki_receipt,
    }
