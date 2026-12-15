"""V3-B.2: 112-Factor Strictly PIT Candidate Catalog & Fast DuckDB/SQLite Panel Builder.

Provides:
- `FACTOR_REGISTRY_V2` (12 canonical V2 core factors for 100% backward compatibility)
- `FACTOR_REGISTRY_V3` (112 economically grounded, strictly PIT A-share candidate factors across
  10 families: value/yield, quality/profitability, growth/earnings-forecast, reversal/intraday-overnight,
  right-side momentum/VCP breakout, volatility/skew/tail-risk, liquidity/turnover microstructure,
  price-volume/candle microstructure, chips/institution/LHB/industry-strength, and pitfall controls)
- `FACTOR_SELF_EXCLUDE_CONTROLS`: exact collinear style controls excluded when neutralizing each factor
- `build_v3_pit_factor_panel_duckdb` & `build_v3_pit_factor_panel_sqlite`: strictly causal (`<= trade_date`,
  `available_at <= trade_date`, T+1 executable `LEAD(open, horizon+1)/LEAD(open, 1) - 1`) panel builders.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine.ingest.lake_store import connect_research

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FactorDefinition:
    factor_id: str
    factor_name: str
    category: str
    direction: int  # +1 higher is better, -1 lower is better
    formula_desc: str
    source_family: str = "pit_lake_native"
    neutralize_against: tuple[str, ...] = ("sw1", "log_amount20", "vol20", "ret20")
    paper_theme: str = "classic_multifactor"


FACTOR_REGISTRY_V2: tuple[FactorDefinition, ...] = (
    FactorDefinition(
        factor_id="ep_ttm_pit",
        factor_name="盈利收益率 EP(TTM)",
        category="value",
        direction=1,
        formula_desc="1 / PE_TTM（亏损股截断至 0 下方惩罚，严格当日收盘可获得估值）",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        factor_id="bp_mrq_pit",
        factor_name="账面市值比 BP(MRQ)",
        category="value",
        direction=1,
        formula_desc="1 / PB_MRQ（严格剔除负净资产与排雷标的后截面标准化）",
        paper_theme="value_bp",
    ),
    FactorDefinition(
        factor_id="roe_pit_quality",
        factor_name="严格 PIT 净资产收益率 ROE",
        category="quality",
        direction=1,
        formula_desc="ASOF JOIN financial_records_pit (available_at <= trade_date) 最新已披露 ROE",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        factor_id="earnings_growth_pit",
        factor_name="严格 PIT 归母净利润同比增速",
        category="growth",
        direction=1,
        formula_desc="ASOF JOIN financial_records_pit (available_at <= trade_date) 最新已披露 yoy_ni 缩尾值",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        factor_id="rev_20d_reversal",
        factor_name="A 股 20 日短期反转",
        category="reversal",
        direction=-1,
        formula_desc="-1 * (close_qfq(t) / close_qfq(t-20) - 1)，捕捉 A 股情绪过冲均值回归",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        factor_id="mom_60_skip20",
        factor_name="剔除近 1 月的 60 日中期动量",
        category="momentum",
        direction=1,
        formula_desc="close_qfq(t-20) / close_qfq(t-80) - 1，避开短期反转污染",
        paper_theme="medium_momentum",
    ),
    FactorDefinition(
        factor_id="low_vol_20d",
        factor_name="20 日低波动率异象",
        category="low_vol",
        direction=-1,
        formula_desc="-1 * std(pct_chg, 20d)，验证 A 股低波稳健防御 Alpha",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        factor_id="amihud_illiq_20d",
        factor_name="20 日 Amihud 非流动性因子",
        category="liquidity",
        direction=1,
        formula_desc="log1p(mean(|ret| / amount, 20d))，在满足日均成交额门槛池内度量流动性溢价",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        factor_id="turnover_stability_20d",
        factor_name="低异常换手率因子",
        category="liquidity",
        direction=-1,
        formula_desc="-1 * (mean(turnover, 5d) / mean(turnover, 60d))，规避高位放量派发与散户拥挤",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        factor_id="price_vol_corr_20d",
        factor_name="20 日量价背离相关性",
        category="microstructure",
        direction=-1,
        formula_desc="-1 * corr(close_qfq, log1p(volume), 20d)，识别缩量企稳与放量滞涨",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        factor_id="holder_concentration_pit",
        factor_name="PIT 股东户数筹码集中度变化",
        category="capital_flow",
        direction=-1,
        formula_desc="-1 * holder_chg_pct (available_at <= trade_date)，股东户数收缩反映筹码集中",
        paper_theme="chips_and_holders",
    ),
    FactorDefinition(
        factor_id="high_turnover_chase_pitfall",
        factor_name="高位放量追涨因子（反面/避坑对照）",
        category="pitfall_control",
        direction=1,
        formula_desc="ret_5d * (turnover_5d / turnover_60d)，检验无风控追高在 A 股的负向 Alpha",
        paper_theme="behavioral_pitfall",
    ),
)

FACTOR_REGISTRY_V3_EXTRA: tuple[FactorDefinition, ...] = (
    # --- Value & Yield (10) ---
    FactorDefinition(
        "sp_ttm_pit",
        "市销率倒数 SP(TTM)",
        "value",
        1,
        "1 / PS_TTM，刻画营收估值安全垫",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        "div_yield_pit",
        "PIT 现金股息率",
        "value",
        1,
        "ASOF cash_div_ps / close，高股息防御因子",
        "huayuan_value",
        paper_theme="dividend_yield",
    ),
    FactorDefinition(
        "ep_chg_20d",
        "20 日盈利收益率变动",
        "value",
        1,
        "EP(t) - EP(t-20)，估值压缩或盈利上修改善",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        "ep_chg_60d",
        "60 日盈利收益率变动",
        "value",
        1,
        "EP(t) - EP(t-60)，季度级估值性价比修复",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        "bp_chg_60d",
        "60 日账面市值比变动",
        "value",
        1,
        "BP(t) - BP(t-60)，PB 压缩均值回归",
        "huayuan_value",
        paper_theme="value_bp",
    ),
    FactorDefinition(
        "ep_x_bp_value",
        "EP×sqrt(BP) 深度价值复合",
        "value",
        1,
        "EP_TTM * sqrt(max(BP_MRQ, 0))，双估值锚交叉验证",
        "huayuan_value",
        paper_theme="value_bp",
    ),
    FactorDefinition(
        "ep_vol_adj_20d",
        "波动率调整盈利收益率",
        "value",
        1,
        "EP_TTM / (vol20 + 0.01)，单位风险估值安全垫",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        "bp_vol_adj_20d",
        "波动率调整账面市值比",
        "value",
        1,
        "BP_MRQ / (vol20 + 0.01)，低波深度价值",
        "huayuan_value",
        paper_theme="value_bp",
    ),
    FactorDefinition(
        "value_liq_composite",
        "低拥挤深度价值因子",
        "value",
        1,
        "EP_TTM / (turnover_mean_20d + 0.5)，低换手低估值共振",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        "earnings_yield_to_pb",
        "EP/PB 隐含质量估值比",
        "value",
        1,
        "EP_TTM / max(PB_MRQ, 0.2)，隐含高 ROE 低估值",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    # --- Quality & Profitability (10) ---
    FactorDefinition(
        "np_margin_pit",
        "严格 PIT 销售净利率",
        "quality",
        1,
        "ASOF financial_records_pit.np_margin",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "gp_margin_pit",
        "严格 PIT 销售毛利率",
        "quality",
        1,
        "ASOF financial_records_pit.gp_margin（护城河定价权）",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "eps_ttm_pit",
        "PIT 财报 EPS/股价盈利锚",
        "quality",
        1,
        "ASOF financial_records_pit.eps_ttm / close",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "roe_x_gp_margin",
        "ROE×毛利率护城河复合",
        "quality",
        1,
        "roe_avg * gp_margin，高盈利能力+高毛利护城河",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "roe_x_np_margin",
        "ROE×净利率盈利质量复合",
        "quality",
        1,
        "roe_avg * np_margin，核心白马质量锚",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "margin_efficiency_pit",
        "净利率/毛利率费用管控效率",
        "quality",
        1,
        "np_margin / (gp_margin + 0.05)",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "roe_delta_pit",
        "PIT 单季 ROE 环比/同比改善",
        "quality",
        1,
        "roe_avg(curr) - roe_avg(prev)，盈利能力拐点",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "gp_margin_delta_pit",
        "PIT 毛利率边际扩张",
        "quality",
        1,
        "gp_margin(curr) - gp_margin(prev)",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "np_margin_delta_pit",
        "PIT 净利率边际扩张",
        "quality",
        1,
        "np_margin(curr) - np_margin(prev)",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "roe_to_vol_quality",
        "低波高 ROE 质量因子",
        "quality",
        1,
        "roe_avg / (vol20 + 0.01)",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    # --- Growth & Earnings Forecast Catalyst (9) ---
    FactorDefinition(
        "forecast_chg_mid_pit",
        "PIT 业绩预告净利增速中值",
        "growth",
        1,
        "ASOF 0.5*(forecast_chg_up + forecast_chg_down)（7.4万条严格公告日预告）",
        "pit_forecast",
        paper_theme="earnings_surprise",
    ),
    FactorDefinition(
        "forecast_upside_spread_pit",
        "PIT 业绩预告上限弹性",
        "growth",
        1,
        "ASOF forecast_chg_up，捕捉业绩大幅预增催化",
        "pit_forecast",
        paper_theme="earnings_surprise",
    ),
    FactorDefinition(
        "growth_delta_pit",
        "PIT 净利润增速加速度",
        "growth",
        1,
        "yoy_ni(curr) - yoy_ni(prev)，二阶盈利动量",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "garp_ep_growth_pit",
        "GARP 合理估值成长复合",
        "growth",
        1,
        "EP_TTM * (1 + clip(yoy_ni, -0.5, 2.0))",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "roe_x_growth_pit",
        "高 ROE × 高成长复合",
        "growth",
        1,
        "roe_avg * clip(yoy_ni, -0.5, 2.0)",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "growth_low_to_pit",
        "低拥挤盈利高增长",
        "growth",
        1,
        "clip(yoy_ni, -0.5, 2.0) / (turnover_stability_20d + 0.2)",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "growth_low_vol_pit",
        "稳健低波成长因子",
        "growth",
        1,
        "clip(yoy_ni, -0.5, 2.0) / (vol20 + 0.01)",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "forecast_x_low_to_pit",
        "低拥挤业绩预告催化",
        "growth",
        1,
        "forecast_chg_mid / (turnover_stability_20d + 0.2)",
        "pit_forecast",
        paper_theme="earnings_surprise",
    ),
    FactorDefinition(
        "quality_growth_value_anchor",
        "盈利增速×估值安全锚",
        "growth",
        1,
        "case(yoy_ni>0 & roe>0.08) * EP_TTM",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    # --- Reversal & Intraday/Overnight Split (12) ---
    FactorDefinition(
        "rev_5d_reversal",
        "5 日超短期反转",
        "reversal",
        -1,
        "-1 * ret5，周频均值回归",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "rev_10d_reversal",
        "10 日双周短期反转",
        "reversal",
        -1,
        "-1 * ret10，双周情绪过冲反转",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "rev_40d_reversal",
        "40 日双月均值回归",
        "reversal",
        -1,
        "-1 * ret40，A 股双月波段回归",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "intraday_rev_5d",
        "5 日日内收益反转（散户日内情绪过冲）",
        "reversal",
        -1,
        "-1 * mean((close-open)/open, 5d)",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "intraday_rev_20d",
        "20 日日内收益反转（经典隔夜日内拆分）",
        "reversal",
        -1,
        "-1 * mean((close-open)/open, 20d)",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "overnight_rev_5d",
        "5 日隔夜跳空知情动量",
        "reversal",
        1,
        "mean((open-preclose)/preclose, 5d)，集合竞价机构知情流",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "overnight_rev_20d",
        "20 日隔夜跳空累计因子",
        "reversal",
        1,
        "mean((open-preclose)/preclose, 20d)",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "intraday_minus_overnight_20d",
        "20 日隔夜-日内剪刀差（华源/国盛经典）",
        "reversal",
        -1,
        "-(intraday_20d - overnight_20d)，做多隔夜强势+日内洗盘",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "vwap_dev_5d",
        "5 日收盘偏离日内均价反转",
        "reversal",
        -1,
        "-1 * mean(close / ((high+low+2*close)/4) - 1, 5d)",
        "huayuan_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "vwap_dev_20d",
        "20 日收盘偏离日内均价反转",
        "reversal",
        -1,
        "-1 * mean(close / ((high+low+2*close)/4) - 1, 20d)",
        "huayuan_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "high_dist_20d",
        "距 20 日高点回撤深度",
        "reversal",
        -1,
        "-1 * (close / max_high_20d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "low_dist_20d",
        "距 20 日低点反弹幅度反转",
        "reversal",
        -1,
        "-1 * (close / min_low_20d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    # --- Right-Side Momentum & VCP Breakout (12) ---
    FactorDefinition(
        "mom_120_skip20",
        "剔除近 1 月的 120 日半年动量",
        "momentum",
        1,
        "close(t-20) / close(t-120) - 1",
        "rightside_momentum",
        paper_theme="medium_momentum",
    ),
    FactorDefinition(
        "mom_250_skip20",
        "剔除近 1 月的 250 日年度动量",
        "momentum",
        1,
        "close(t-20) / close(t-250) - 1",
        "rightside_momentum",
        paper_theme="medium_momentum",
    ),
    FactorDefinition(
        "price_pos_60d",
        "60 日价格通道分位",
        "momentum",
        1,
        "(close - min60) / (max60 - min60)",
        "rightside_momentum",
        paper_theme="breakout_vcp",
    ),
    FactorDefinition(
        "price_pos_120d",
        "120 日价格通道分位",
        "momentum",
        1,
        "(close - min120) / (max120 - min120)",
        "rightside_momentum",
        paper_theme="breakout_vcp",
    ),
    FactorDefinition(
        "price_pos_250d",
        "52 周新高临近度（George-Hwang）",
        "momentum",
        1,
        "(close - min250) / (max250 - min250)",
        "rightside_momentum",
        paper_theme="breakout_vcp",
    ),
    FactorDefinition(
        "ma_align_20_60",
        "20/60 日均线多头扩张度",
        "momentum",
        1,
        "ma20 / ma60 - 1",
        "rightside_momentum",
        paper_theme="trend_following",
    ),
    FactorDefinition(
        "ma_align_60_120",
        "60/120 日中长均线趋势度",
        "momentum",
        1,
        "ma60 / ma120 - 1",
        "rightside_momentum",
        paper_theme="trend_following",
    ),
    FactorDefinition(
        "ma_ribbon_bull_score",
        "多周期均线多头排列共振分",
        "momentum",
        1,
        "I(c>ma20)+I(ma20>ma60)+I(ma60>ma120)+(c/ma60-1)",
        "rightside_momentum",
        paper_theme="trend_following",
    ),
    FactorDefinition(
        "vcp_vol_contraction",
        "Minervini VCP 波动收敛比(5d/20d)",
        "momentum",
        -1,
        "-1 * (vol5 / (vol20 + 1e-4))，突破前波动率剧烈收窄",
        "rightside_vcp",
        paper_theme="breakout_vcp",
    ),
    FactorDefinition(
        "vcp_range_contraction",
        "Minervini VCP 振幅收口比(5d/20d)",
        "momentum",
        -1,
        "-1 * (hl_range_5d / (hl_range_20d + 1e-4))，平台收口蓄势",
        "rightside_vcp",
        paper_theme="breakout_vcp",
    ),
    FactorDefinition(
        "risk_adj_mom_60_skip20",
        "60 日风险调整动量（夏普动量）",
        "momentum",
        1,
        "mom_60_skip20 / (vol60 + 0.01)",
        "rightside_momentum",
        paper_theme="medium_momentum",
    ),
    FactorDefinition(
        "risk_adj_mom_120_skip20",
        "120 日风险调整动量",
        "momentum",
        1,
        "mom_120_skip20 / (vol60 + 0.01)",
        "rightside_momentum",
        paper_theme="medium_momentum",
    ),
    # --- Volatility, Skewness & Tail Risk (14) ---
    FactorDefinition(
        "low_vol_10d",
        "10 日短期低波动因子",
        "low_vol",
        -1,
        "-1 * std(ret, 10d)",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        "low_vol_60d",
        "60 日季度低波动因子",
        "low_vol",
        -1,
        "-1 * std(ret, 60d)",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        "hl_range_5d",
        "5 日 Parkinson 日内低振幅",
        "low_vol",
        -1,
        "-1 * mean((high-low)/close, 5d)",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        "hl_range_20d",
        "20 日 Parkinson 日内低振幅",
        "low_vol",
        -1,
        "-1 * mean((high-low)/close, 20d)",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        "hl_range_60d",
        "60 日 Parkinson 日内低振幅",
        "low_vol",
        -1,
        "-1 * mean((high-low)/close, 60d)",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        "atr_pct_20d",
        "20 日归一化 ATR 低波动",
        "low_vol",
        -1,
        "-1 * mean(TR/close, 20d)",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        "max_ret_20d",
        "20 日最大单日涨幅异象（MAX 彩票效应）",
        "low_vol",
        -1,
        "-1 * max(ret, 20d)（Bali-Cakici-Whitelaw 2011）",
        "huayuan_vol",
        paper_theme="lottery_max_skew",
    ),
    FactorDefinition(
        "max_ret_60d",
        "60 日最大单日涨幅异象（季度 MAX）",
        "low_vol",
        -1,
        "-1 * max(ret, 60d)",
        "huayuan_vol",
        paper_theme="lottery_max_skew",
    ),
    FactorDefinition(
        "min_ret_20d",
        "20 日抗跌下尾韧性（MIN 因子）",
        "low_vol",
        1,
        "min(ret, 20d)，回避近期闪崩跌停标的",
        "huayuan_vol",
        paper_theme="lottery_max_skew",
    ),
    FactorDefinition(
        "downside_vol_20d",
        "20 日下行半方差低波",
        "low_vol",
        -1,
        "-1 * sqrt(mean(min(ret,0)^2, 20d))",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    FactorDefinition(
        "upside_vol_20d",
        "20 日上行脉冲波动惩罚",
        "low_vol",
        -1,
        "-1 * sqrt(mean(max(ret,0)^2, 20d))",
        "huayuan_vol",
        paper_theme="lottery_max_skew",
    ),
    FactorDefinition(
        "vol_asym_20d",
        "上下行波动不对称因子",
        "low_vol",
        1,
        "downside_vol_20d - upside_vol_20d（规避上行彩票脉冲）",
        "huayuan_vol",
        paper_theme="lottery_max_skew",
    ),
    FactorDefinition(
        "skew_20d",
        "20 日收益率偏度异象",
        "low_vol",
        -1,
        "-1 * skew(ret, 20d)（Amaya et al. 负偏度溢价）",
        "huayuan_vol",
        paper_theme="lottery_max_skew",
    ),
    FactorDefinition(
        "vol_of_vol_20d",
        "20 日波动率的波动率（VoV）",
        "low_vol",
        -1,
        "-1 * std((high-low)/close, 20d)（Baltussen VoV）",
        "huayuan_vol",
        paper_theme="low_volatility",
    ),
    # --- Liquidity & Turnover Microstructure (12) ---
    FactorDefinition(
        "amihud_illiq_60d",
        "60 日 Amihud 非流动性因子",
        "liquidity",
        1,
        "log1p(mean(|ret|/amount, 60d)*1e9)",
        "huayuan_liq",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        "turnover_mean_5d",
        "5 日低换手率异象",
        "liquidity",
        -1,
        "-1 * mean(turnover, 5d)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "turnover_mean_20d",
        "20 日月均低换手率（Datar-Naik）",
        "liquidity",
        -1,
        "-1 * mean(turnover, 20d)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "turnover_mean_60d",
        "60 日季均低换手率",
        "liquidity",
        -1,
        "-1 * mean(turnover, 60d)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "turnover_std_20d",
        "20 日换手率波动率（STR 经典）",
        "liquidity",
        -1,
        "-1 * std(turnover, 20d)（Liu-Stambaugh-Yuan）",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "turnover_std_60d",
        "60 日换手率波动率",
        "liquidity",
        -1,
        "-1 * std(turnover, 60d)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "turnover_cv_20d",
        "20 日换手率变异系数",
        "liquidity",
        -1,
        "-1 * std(turnover, 20d) / (mean(turnover, 20d) + 0.05)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "turnover_decay_10_60",
        "10/60 日换手率衰减比",
        "liquidity",
        -1,
        "-1 * (mean(turnover, 10d) / (mean(turnover, 60d) + 0.05))",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "amount_ratio_5_20",
        "5/20 日成交额缩量比",
        "liquidity",
        -1,
        "-1 * (mean(amount, 5d) / (mean(amount, 20d) + 1))",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "amount_std_20d",
        "20 日对数成交额稳定性",
        "liquidity",
        -1,
        "-1 * std(log1p(amount), 20d)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "amihud_shock_20_60",
        "非流动性边际冲击（20d vs 60d）",
        "liquidity",
        1,
        "amihud_20d - amihud_60d",
        "huayuan_liq",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        "volume_cv_20d",
        "20 日成交量变异系数",
        "liquidity",
        -1,
        "-1 * std(volume, 20d) / (mean(volume, 20d) + 1)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    # --- Price-Volume & Candle Microstructure (12) ---
    FactorDefinition(
        "price_vol_corr_10d",
        "10 日短期量价背离相关性",
        "microstructure",
        -1,
        "-1 * corr(close, log1p(volume), 10d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "price_vol_corr_60d",
        "60 日中期量价相关性",
        "microstructure",
        -1,
        "-1 * corr(close, log1p(volume), 60d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "ret_vol_corr_20d",
        "20 日涨跌幅-成交量相关性（国盛经典）",
        "microstructure",
        -1,
        "-1 * corr(ret, log1p(volume), 20d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "ret_to_corr_20d",
        "20 日涨跌幅-换手率相关性",
        "microstructure",
        -1,
        "-1 * corr(ret, turnover, 20d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "price_to_corr_20d",
        "20 日收盘价-换手率相关性",
        "microstructure",
        -1,
        "-1 * corr(close, turnover, 20d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "hl_vol_corr_20d",
        "20 日振幅-成交量相关性",
        "microstructure",
        -1,
        "-1 * corr((high-low)/close, log1p(volume), 20d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "upper_shadow_20d",
        "20 日上影线抛压均值",
        "microstructure",
        -1,
        "-1 * mean((high - max(open,close))/close, 20d)",
        "huayuan_micro",
        paper_theme="candle_microstructure",
    ),
    FactorDefinition(
        "lower_shadow_20d",
        "20 日下影线承接支撑均值",
        "microstructure",
        1,
        "mean((min(open,close) - low)/close, 20d)",
        "huayuan_micro",
        paper_theme="candle_microstructure",
    ),
    FactorDefinition(
        "shadow_balance_20d",
        "20 日上下影线博弈净支撑",
        "microstructure",
        1,
        "lower_shadow_20d - upper_shadow_20d",
        "huayuan_micro",
        paper_theme="candle_microstructure",
    ),
    FactorDefinition(
        "close_loc_value_20d",
        "20 日日内收盘位置 CLV 反转",
        "microstructure",
        -1,
        "-1 * mean((2*close-high-low)/(high-low+eps), 20d)",
        "huayuan_micro",
        paper_theme="candle_microstructure",
    ),
    FactorDefinition(
        "smart_money_ret_to_20d",
        "20 日换手加权收益反转（聪明钱经典）",
        "microstructure",
        -1,
        "-1 * mean(ret * turnover, 20d) / (mean(turnover, 20d) + 0.05)",
        "guosheng_micro",
        paper_theme="smart_money_microstructure",
    ),
    FactorDefinition(
        "pv_weighted_ret_5d",
        "5 日异常换手加权短期反转",
        "microstructure",
        -1,
        "-1 * mean(ret * (turnover / (to20 + 0.05)), 5d)",
        "guosheng_micro",
        paper_theme="smart_money_microstructure",
    ),
    # --- Chips, Institution, LHB, Beta & SW1 Industry Strength (7) ---
    FactorDefinition(
        "holder_avg_shares_pit",
        "PIT 户均持股对数（筹码集中锚）",
        "capital_flow",
        1,
        "ASOF log1p(avg_shares) from holders_events_pit",
        "pit_chips",
        paper_theme="chips_and_holders",
    ),
    FactorDefinition(
        "inst_holder_ratio_pit",
        "PIT 十大流通机构持股合计比例",
        "capital_flow",
        1,
        "ASOF 社保/国家队/公募/险资QFII/北向 合计持股比例",
        "pit_chips",
        paper_theme="chips_and_holders",
    ),
    FactorDefinition(
        "lhb_net_buy_20d_pit",
        "20 日龙虎榜净买入占成交比",
        "capital_flow",
        1,
        "rolling 20d sum(lhb net_buy) / (avg_amount20 * 20)",
        "pit_flow",
        paper_theme="capital_flow_lhb",
    ),
    FactorDefinition(
        "lhb_freq_60d_pit",
        "60 日低龙虎榜游资炒作频次",
        "capital_flow",
        -1,
        "-1 * count(lhb appearances, 60d)（规避游资击鼓传花）",
        "pit_flow",
        paper_theme="capital_flow_lhb",
    ),
    FactorDefinition(
        "sw1_rel_mom_20d",
        "申万行业内 20 日相对收益反转",
        "reversal",
        -1,
        "-1 * (ret20 - sw1_ret20)，行业中性超跌补涨",
        "sw1_rotation",
        paper_theme="industry_rotation",
    ),
    FactorDefinition(
        "sw1_rel_mom_60d",
        "申万一级行业 60 日主线景气动量",
        "momentum",
        1,
        "sw1_ret60（主线行业景气贝塔）",
        "sw1_rotation",
        paper_theme="industry_rotation",
    ),
    FactorDefinition(
        "beta_60d_low_beta",
        "60 日低 Beta 异象（BAB 经典）",
        "low_vol",
        -1,
        "-1 * cov(ret, mkt_ret, 60d) / var(mkt_ret, 60d)（Frazzini-Pedersen）",
        "huayuan_vol",
        paper_theme="low_beta_bab",
    ),
    # --- Additional Pitfall Controls (2) ---
    FactorDefinition(
        "lottery_max5_pitfall",
        "【反面避坑】20日单日暴涨彩票追高因子",
        "pitfall_control",
        1,
        "max(ret, 20d) 正向追高（验证追涨彩票股负 Alpha）",
        "pitfall_control",
        paper_theme="behavioral_pitfall",
    ),
    FactorDefinition(
        "extreme_vol_chase_pitfall",
        "【反面避坑】高波短线暴涨追高因子",
        "pitfall_control",
        1,
        "ret5 * vol20 正向追高（验证高波追涨负 Alpha）",
        "pitfall_control",
        paper_theme="behavioral_pitfall",
    ),
    # --- Multi-Horizon & Cross-Dimensional Alpha Expansion (48 -> 160 total candidates) ---
    FactorDefinition(
        "amihud_illiq_10d",
        "10 日短期 Amihud 非流动性",
        "liquidity",
        1,
        "log1p(mean(|ret|/amount, 10d)*1e9)",
        "huayuan_liq",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        "amihud_illiq_40d",
        "40 日双月 Amihud 非流动性",
        "liquidity",
        1,
        "log1p(mean(|ret|/amount, 40d)*1e9)",
        "huayuan_liq",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        "amihud_illiq_120d",
        "120 日半年 Amihud 非流动性",
        "liquidity",
        1,
        "log1p(mean(|ret|/amount, 120d)*1e9)",
        "huayuan_liq",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        "amihud_vol_adj_20d",
        "波动率调整 Amihud 非流动性",
        "liquidity",
        1,
        "amihud_illiq_20d / (vol20 + 0.01)",
        "huayuan_liq",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        "amihud_low_to_20d",
        "低换手 Amihud 非流动性复合",
        "liquidity",
        1,
        "amihud_illiq_20d / (turnover_mean_20d + 0.5)",
        "huayuan_liq",
        paper_theme="illiquidity_amihud",
    ),
    FactorDefinition(
        "amihud_x_ep_value",
        "流动性溢价×盈利收益率复合",
        "value",
        1,
        "amihud_illiq_20d * ep_ttm_pit",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        "amihud_x_roe_quality",
        "流动性溢价×ROE 质量复合",
        "quality",
        1,
        "amihud_illiq_20d * roe_avg",
        "huayuan_quality",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "intraday_rev_10d",
        "10 日日内收益反转",
        "reversal",
        -1,
        "-1 * mean((close-open)/open, 10d)",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "intraday_rev_40d",
        "40 日双月日内收益反转",
        "reversal",
        -1,
        "-1 * mean((close-open)/open, 40d)",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "intraday_rev_60d",
        "60 日季度日内收益反转",
        "reversal",
        -1,
        "-1 * mean((close-open)/open, 60d)",
        "huayuan_intraday_overnight",
        paper_theme="overnight_intraday",
    ),
    FactorDefinition(
        "rev_15d_reversal",
        "15 日三周均值回归",
        "reversal",
        -1,
        "-1 * ret15",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "rev_30d_reversal",
        "30 日月度半平滑反转",
        "reversal",
        -1,
        "-1 * ret30",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "rev_60d_reversal",
        "60 日季度均值回归",
        "reversal",
        -1,
        "-1 * ret60",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "high_dist_10d",
        "距 10 日高点回撤深度",
        "reversal",
        -1,
        "-1 * (close / max_high_10d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "high_dist_40d",
        "距 40 日高点回撤深度",
        "reversal",
        -1,
        "-1 * (close / max_high_40d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "high_dist_60d",
        "距 60 日高点回撤深度",
        "reversal",
        -1,
        "-1 * (close / max_high_60d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "low_dist_10d",
        "距 10 日低点反弹幅度反转",
        "reversal",
        -1,
        "-1 * (close / min_low_10d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "low_dist_40d",
        "距 40 日低点反弹幅度反转",
        "reversal",
        -1,
        "-1 * (close / min_low_40d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "low_dist_60d",
        "距 60 日低点反弹幅度反转",
        "reversal",
        -1,
        "-1 * (close / min_low_60d - 1)",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "vwap_dev_10d",
        "10 日收盘偏离均价反转",
        "reversal",
        -1,
        "-1 * mean(vwap_dev, 10d)",
        "huayuan_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "vwap_dev_40d",
        "40 日收盘偏离均价反转",
        "reversal",
        -1,
        "-1 * mean(vwap_dev, 40d)",
        "huayuan_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "vwap_dev_60d",
        "60 日收盘偏离均价反转",
        "reversal",
        -1,
        "-1 * mean(vwap_dev, 60d)",
        "huayuan_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "smart_money_ret_to_10d",
        "10 日换手加权收益反转（聪明钱）",
        "microstructure",
        -1,
        "-1 * mean(ret*to, 10d)/(to10+0.05)",
        "guosheng_micro",
        paper_theme="smart_money_microstructure",
    ),
    FactorDefinition(
        "smart_money_ret_to_40d",
        "40 日换手加权收益反转（聪明钱）",
        "microstructure",
        -1,
        "-1 * mean(ret*to, 40d)/(to40+0.05)",
        "guosheng_micro",
        paper_theme="smart_money_microstructure",
    ),
    FactorDefinition(
        "smart_money_ret_to_60d",
        "60 日换手加权收益反转（聪明钱）",
        "microstructure",
        -1,
        "-1 * mean(ret*to, 60d)/(to60+0.05)",
        "guosheng_micro",
        paper_theme="smart_money_microstructure",
    ),
    FactorDefinition(
        "price_vol_corr_40d",
        "40 日量价背离相关性",
        "microstructure",
        -1,
        "-1 * corr(close, log1p(vol), 40d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "price_to_corr_10d",
        "10 日收盘价-换手率相关性",
        "microstructure",
        -1,
        "-1 * corr(close, turnover, 10d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "price_to_corr_60d",
        "60 日收盘价-换手率相关性",
        "microstructure",
        -1,
        "-1 * corr(close, turnover, 60d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "ret_vol_corr_10d",
        "10 日涨跌幅-成交量相关性",
        "microstructure",
        -1,
        "-1 * corr(ret, log1p(vol), 10d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "ret_vol_corr_60d",
        "60 日涨跌幅-成交量相关性",
        "microstructure",
        -1,
        "-1 * corr(ret, log1p(vol), 60d)",
        "guosheng_micro",
        paper_theme="price_volume_microstructure",
    ),
    FactorDefinition(
        "sw1_rel_mom_10d",
        "申万行业内 10 日相对收益反转",
        "reversal",
        -1,
        "-1 * (ret10 - sw1_ret10)",
        "sw1_rotation",
        paper_theme="industry_rotation",
    ),
    FactorDefinition(
        "sw1_rel_mom_40d",
        "申万行业内 40 日相对收益反转",
        "reversal",
        -1,
        "-1 * (ret40 - sw1_ret40)",
        "sw1_rotation",
        paper_theme="industry_rotation",
    ),
    FactorDefinition(
        "turnover_std_120d",
        "120 日半年换手率稳定性",
        "liquidity",
        -1,
        "-1 * std(turnover, 120d)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "turnover_mean_120d",
        "120 日半年低换手率因子",
        "liquidity",
        -1,
        "-1 * mean(turnover, 120d)",
        "huayuan_liq",
        paper_theme="turnover_anomaly",
    ),
    FactorDefinition(
        "ep_x_roe_quality",
        "EP×ROE 质量估值共振",
        "value",
        1,
        "ep_ttm_pit * roe_avg",
        "huayuan_value",
        paper_theme="value_ep",
    ),
    FactorDefinition(
        "bp_x_roe_quality",
        "BP×ROE 深度质量价值",
        "value",
        1,
        "bp_mrq_pit * roe_avg",
        "huayuan_value",
        paper_theme="value_bp",
    ),
    FactorDefinition(
        "sp_x_gp_margin",
        "SP×毛利率营收质量锚",
        "value",
        1,
        "sp_ttm_pit * gp_margin",
        "huayuan_value",
        paper_theme="quality_profitability",
    ),
    FactorDefinition(
        "ep_x_growth_delta",
        "盈利收益率×增速加速度",
        "growth",
        1,
        "ep_ttm_pit * (1 + clip(yoy_ni_delta, -0.5, 2.0))",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "garp_amihud_combo",
        "GARP×非流动性溢价复合",
        "growth",
        1,
        "garp_ep_growth_pit * amihud_illiq_20d",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "growth_x_margin_delta",
        "净利增速×毛利率扩张共振",
        "growth",
        1,
        "clip(yoy_ni, -0.5, 2.0) * (1 + clip(gp_delta, -0.2, 0.5))",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "np_margin_x_growth",
        "净利率×盈利增速成长质量",
        "growth",
        1,
        "np_margin * clip(yoy_ni, -0.5, 2.0)",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "gp_margin_x_growth",
        "毛利率×盈利增速护城河成长",
        "growth",
        1,
        "gp_margin * clip(yoy_ni, -0.5, 2.0)",
        "huayuan_growth",
        paper_theme="earnings_growth",
    ),
    FactorDefinition(
        "inst_x_roe_quality",
        "机构持股×高 ROE 共振",
        "capital_flow",
        1,
        "log1p(inst_ratio) * roe_avg",
        "pit_chips",
        paper_theme="chips_and_holders",
    ),
    FactorDefinition(
        "inst_x_ep_value",
        "机构持股×低估值共振",
        "capital_flow",
        1,
        "log1p(inst_ratio) * ep_ttm_pit",
        "pit_chips",
        paper_theme="chips_and_holders",
    ),
    FactorDefinition(
        "holder_conc_x_roe",
        "筹码集中×盈利质量共振",
        "capital_flow",
        1,
        "-holder_chg_pct * max(roe_avg, 0)",
        "pit_chips",
        paper_theme="chips_and_holders",
    ),
    FactorDefinition(
        "div_yield_x_roe",
        "股息率×ROE 红利质量锚",
        "value",
        1,
        "div_yield_pit * max(roe_avg, 0)",
        "huayuan_value",
        paper_theme="dividend_yield",
    ),
    FactorDefinition(
        "rev20_x_roe_quality",
        "质量托底 20 日超跌反转",
        "reversal",
        1,
        "(-ret20) * (1 + clip(roe_avg, 0, 0.5))",
        "huayuan_reversal",
        paper_theme="short_term_reversal",
    ),
    FactorDefinition(
        "intraday20_x_amihud",
        "非流动性加权日内反转",
        "microstructure",
        1,
        "(-intraday_rev_20d) * amihud_illiq_20d",
        "guosheng_micro",
        paper_theme="smart_money_microstructure",
    ),
)

FACTOR_REGISTRY_V3: tuple[FactorDefinition, ...] = FACTOR_REGISTRY_V2 + FACTOR_REGISTRY_V3_EXTRA
FACTOR_DEF_BY_ID_V3: dict[str, FactorDefinition] = {f.factor_id: f for f in FACTOR_REGISTRY_V3}

# Collinear style controls excluded per factor to avoid regressing a factor on itself
FACTOR_SELF_EXCLUDE_CONTROLS: dict[str, set[str]] = {
    "low_vol_20d": {"vol20"},
    "low_vol_10d": {"vol20"},
    "low_vol_60d": {"vol20"},
    "hl_range_5d": {"vol20"},
    "hl_range_20d": {"vol20"},
    "hl_range_60d": {"vol20"},
    "atr_pct_20d": {"vol20"},
    "downside_vol_20d": {"vol20"},
    "upside_vol_20d": {"vol20"},
    "vol_of_vol_20d": {"vol20"},
    "beta_60d_low_beta": {"vol20"},
    "rev_20d_reversal": {"ret20"},
    "rev_5d_reversal": {"ret20"},
    "rev_10d_reversal": {"ret20"},
    "rev_40d_reversal": {"ret20"},
    "sw1_rel_mom_20d": {"ret20"},
    "intraday_rev_20d": {"ret20"},
    "high_dist_20d": {"ret20"},
    "low_dist_20d": {"ret20"},
    "amihud_illiq_20d": {"log_amount20"},
    "amihud_illiq_60d": {"log_amount20"},
    "amihud_illiq_10d": {"log_amount20"},
    "amihud_illiq_40d": {"log_amount20"},
    "amihud_illiq_120d": {"log_amount20"},
    "amihud_vol_adj_20d": {"log_amount20", "vol20"},
    "amihud_low_to_20d": {"log_amount20", "turnover_mean_20d"},
    "rev_15d_reversal": {"ret20"},
    "rev_30d_reversal": {"ret20"},
    "rev_60d_reversal": {"ret20"},
    "high_dist_10d": {"ret20"},
    "high_dist_40d": {"ret20"},
    "high_dist_60d": {"ret20"},
    "low_dist_10d": {"ret20"},
    "low_dist_40d": {"ret20"},
    "low_dist_60d": {"ret20"},
    "intraday_rev_10d": {"ret20"},
    "intraday_rev_40d": {"ret20"},
    "intraday_rev_60d": {"ret20"},
    "sw1_rel_mom_10d": {"ret20"},
    "sw1_rel_mom_40d": {"ret20"},
    "rev20_x_roe_quality": {"ret20"},
    "turnover_mean_20d": {"turnover_mean_20d"},
    "turnover_mean_5d": {"turnover_mean_20d"},
    "turnover_mean_60d": {"turnover_mean_20d"},
    "turnover_mean_120d": {"turnover_mean_20d"},
    "turnover_std_20d": {"turnover_mean_20d"},
    "turnover_std_60d": {"turnover_mean_20d"},
    "turnover_std_120d": {"turnover_mean_20d"},
    "ep_ttm_pit": {"ep_ttm_pit"},
    "bp_mrq_pit": {"bp_mrq_pit"},
}


def financial_panel_sql(con: Any, fin_pq: str) -> str:
    """Normalize disclosed ratios and Shanghai availability before both ASOF joins."""
    roe = "roe_avg"
    if "unit_scale" in con.read_parquet(fin_pq).columns:
        roe = (
            "CASE WHEN lower(trim(unit_scale)) IN ('pct','percent','%') "
            "THEN roe_avg / 100.0 ELSE roe_avg END"
        )
    return f"""
        SELECT * REPLACE (
            {roe} AS roe_avg,
            CASE
                WHEN length(stamp) = 10 THEN try_cast(stamp AS DATE) + TIME '23:59:59.999999'
                WHEN regexp_matches(stamp, '([+-][0-9]{{2}}:?[0-9]{{2}}|[Zz])$')
                    THEN timezone('Asia/Shanghai', try_cast(stamp AS TIMESTAMPTZ))
                WHEN length(stamp) >= 16 THEN try_cast(stamp AS TIMESTAMP)
            END AS available_at
        ) FROM (
            SELECT *, CAST(available_at AS VARCHAR) AS stamp FROM read_parquet('{fin_pq}')
            WHERE report_type IN ('profit', 'growth')
        )
    """


def build_v3_pit_factor_panel_duckdb(
    *,
    lake_dir: Path,
    start_date: str,
    end_date: str | None,
    frequency: str,
    horizon_days: int,
    min_avg_amount_20d: float,
) -> pd.DataFrame:
    """Single-pass 8-core DuckDB SQL extractor computing all 112 strictly PIT factors over Parquet."""
    import duckdb

    end_clause = f"AND b.trade_date <= '{end_date}'" if end_date else ""
    step_mod = 5 if frequency == "weekly" else 1
    bars_pq = (lake_dir / "bronze" / "bars_daily_raw.parquet").as_posix()
    adj_pq = (lake_dir / "bronze" / "adjustment_factors.parquet").as_posix()
    dim_pq = (lake_dir / "bronze" / "dim_assets.parquet").as_posix()
    fin_pq = (lake_dir / "bronze" / "financial_records_pit.parquet").as_posix()
    hld_pq = (lake_dir / "bronze" / "holders_events_pit.parquet").as_posix()
    veto_pq = (lake_dir / "gold" / "veto_flags_daily.parquet").as_posix()
    reg_pq = (lake_dir / "silver" / "market_regime_daily.parquet").as_posix()
    flow_pq_path = lake_dir / "bronze" / "flow_margin_pit.parquet"
    has_flow_pq = flow_pq_path.is_file()

    # Load market benchmark returns (HS300) and SW1 returns in same DuckDB query (strictly causal)
    flow_cte = (
        f"""
        lhb_daily AS (
            SELECT symbol, business_date AS trade_date,
                   SUM(COALESCE(net_buy, 0.0)) AS lhb_net_buy,
                   COUNT(*) AS lhb_cnt
            FROM read_parquet('{flow_pq_path.as_posix()}')
            WHERE record_type = 'lhb' AND available_at <= business_date
            GROUP BY symbol, business_date
        ),
        """
        if has_flow_pq
        else """
        lhb_daily AS (
            SELECT CAST(NULL AS VARCHAR) AS symbol, CAST(NULL AS VARCHAR) AS trade_date,
                   0.0 AS lhb_net_buy, 0 AS lhb_cnt WHERE 1 = 0
        ),
        """
    )

    con = duckdb.connect(":memory:")
    try:
        con.execute("PRAGMA threads=8;")
        query = f"""
        WITH factor_bounds AS (
            SELECT symbol,
                   arg_min(cum_factor, trade_date) AS first_cf,
                   arg_max(cum_factor, trade_date) AS last_cf
            FROM read_parquet('{adj_pq}')
            GROUP BY symbol
        ),
        mkt_bench AS (
            SELECT trade_date,
                   COALESCE(pct_chg, 0.0) / 100.0 AS mkt_ret
            FROM read_parquet('{bars_pq}')
            WHERE symbol = '000300.SH' AND asset_type = 'benchmark'
              AND trade_date >= '{start_date}'
              {end_clause.replace('b.trade_date', 'trade_date')}
        ),
        sw1_bars AS (
            SELECT d.name AS sector_sw1, b.trade_date,
                   b.close / NULLIF(LAG(b.close, 10) OVER (PARTITION BY b.symbol ORDER BY b.trade_date), 0.0) - 1.0 AS sw1_ret10,
                   b.close / NULLIF(LAG(b.close, 20) OVER (PARTITION BY b.symbol ORDER BY b.trade_date), 0.0) - 1.0 AS sw1_ret20,
                   b.close / NULLIF(LAG(b.close, 40) OVER (PARTITION BY b.symbol ORDER BY b.trade_date), 0.0) - 1.0 AS sw1_ret40,
                   b.close / NULLIF(LAG(b.close, 60) OVER (PARTITION BY b.symbol ORDER BY b.trade_date), 0.0) - 1.0 AS sw1_ret60
            FROM read_parquet('{bars_pq}') b
            JOIN read_parquet('{dim_pq}') d ON d.symbol = b.symbol
            WHERE b.asset_type = 'sw1' AND b.close > 0
              AND b.trade_date >= '{start_date}'
              {end_clause}
        ),
        {flow_cte}
        raw_bars AS (
            SELECT
                b.symbol,
                b.trade_date,
                b.open,
                b.high,
                b.low,
                b.close,
                COALESCE(NULLIF(b.preclose, 0.0), LAG(b.close, 1) OVER (PARTITION BY b.symbol ORDER BY b.trade_date)) AS preclose_eff,
                b.volume,
                b.amount,
                COALESCE(b.turnover_rate_pct, 0.0) AS turnover_rate_pct,
                COALESCE(b.pct_chg, 0.0) / 100.0 AS ret1,
                COALESCE(b.pct_chg, 0.0) AS pct_chg,
                b.pe_ttm,
                b.pb_mrq,
                b.ps_ttm,
                COALESCE(b.is_st, 0) AS is_st,
                b.close * COALESCE(COALESCE(a.cum_factor, f.first_cf) / NULLIF(f.last_cf, 0.0), 1.0) AS close_qfq,
                b.open  * COALESCE(COALESCE(a.cum_factor, f.first_cf) / NULLIF(f.last_cf, 0.0), 1.0) AS open_qfq,
                b.high  * COALESCE(COALESCE(a.cum_factor, f.first_cf) / NULLIF(f.last_cf, 0.0), 1.0) AS high_qfq,
                b.low   * COALESCE(COALESCE(a.cum_factor, f.first_cf) / NULLIF(f.last_cf, 0.0), 1.0) AS low_qfq,
                CASE WHEN b.pe_ttm > 0 THEN 1.0 / b.pe_ttm WHEN b.pe_ttm < 0 THEN -0.02 ELSE NULL END AS ep_raw,
                CASE WHEN b.pb_mrq > 0 THEN 1.0 / b.pb_mrq ELSE NULL END AS bp_raw,
                CASE WHEN b.ps_ttm > 0 THEN 1.0 / b.ps_ttm ELSE NULL END AS sp_raw,
                COALESCE(lhb.lhb_net_buy, 0.0) AS lhb_net_buy_d,
                COALESCE(lhb.lhb_cnt, 0) AS lhb_cnt_d,
                COALESCE(mb.mkt_ret, 0.0) AS mkt_ret
            FROM read_parquet('{bars_pq}') b
            ASOF LEFT JOIN read_parquet('{adj_pq}') a
                ON b.symbol = a.symbol AND b.trade_date >= a.trade_date
            LEFT JOIN factor_bounds f ON b.symbol = f.symbol
            LEFT JOIN lhb_daily lhb ON b.symbol = lhb.symbol AND b.trade_date = lhb.trade_date
            LEFT JOIN mkt_bench mb ON b.trade_date = mb.trade_date
            WHERE b.asset_type = 'stock'
              AND b.trade_date >= '{start_date}'
              {end_clause}
              AND b.close > 0
              AND b.volume > 0
        ),
        trade_dates_ranked AS (
            SELECT trade_date,
                   ROW_NUMBER() OVER (ORDER BY trade_date) AS dt_rn
            FROM (SELECT DISTINCT trade_date FROM raw_bars)
        ),
        daily_feats AS (
            SELECT
                r.*,
                (r.close - r.open) / NULLIF(r.open, 0.0) AS intraday_ret,
                (r.open - r.preclose_eff) / NULLIF(r.preclose_eff, 0.0) AS overnight_ret,
                (r.high - r.low) / NULLIF(r.close, 0.0) AS hl_range,
                GREATEST(r.high - r.low, ABS(r.high - COALESCE(r.preclose_eff, r.close)), ABS(r.low - COALESCE(r.preclose_eff, r.close))) / NULLIF(r.close, 0.0) AS tr_pct,
                (r.high - GREATEST(r.open, r.close)) / NULLIF(r.close, 0.0) AS up_sh,
                (LEAST(r.open, r.close) - r.low) / NULLIF(r.close, 0.0) AS lo_sh,
                (2.0 * r.close - r.high - r.low) / GREATEST(r.high - r.low, r.close * 1e-4) AS clv,
                r.close / NULLIF((r.high + r.low + 2.0 * r.close) / 4.0, 0.0) - 1.0 AS vwap_dev,
                LN(1.0 + GREATEST(r.volume, 0.0)) AS log_vol,
                LN(1.0 + GREATEST(r.amount, 0.0)) AS log_amt,
                LEAST(r.ret1, 0.0) * LEAST(r.ret1, 0.0) AS neg_ret_sq,
                GREATEST(r.ret1, 0.0) * GREATEST(r.ret1, 0.0) AS pos_ret_sq
            FROM raw_bars r
        ),
        enriched AS (
            SELECT
                r.symbol,
                r.trade_date,
                r.close,
                r.pb_mrq,
                r.is_st,
                COALESCE(d.sector_sw1, 'UNKNOWN') AS sector_sw1,
                td.dt_rn,
                -- Strict T+1 open to T+horizon+1 open executable return
                LEAD(r.open_qfq, {horizon_days + 1}) OVER w / NULLIF(LEAD(r.open_qfq, 1) OVER w, 0.0) - 1.0 AS fwd_ret,
                CASE WHEN ABS(LEAD(r.high, 1) OVER w - LEAD(r.low, 1) OVER w) <= GREATEST(LEAD(r.open, 1) OVER w * 1e-4, 1e-6)
                          AND LEAD(r.pct_chg, 1) OVER w >= 9.6 THEN 1 ELSE 0 END AS next_one_word_up,
                -- Value & change
                r.ep_raw AS ep_ttm_pit,
                r.bp_raw AS bp_mrq_pit,
                r.sp_raw AS sp_ttm_pit,
                r.ep_raw - LAG(r.ep_raw, 20) OVER w AS ep_chg_20d,
                r.ep_raw - LAG(r.ep_raw, 60) OVER w AS ep_chg_60d,
                r.bp_raw - LAG(r.bp_raw, 60) OVER w AS bp_chg_60d,
                -- Returns & Momentum
                r.close_qfq / NULLIF(LAG(r.close_qfq, 5) OVER w, 0.0) - 1.0 AS ret5,
                r.close_qfq / NULLIF(LAG(r.close_qfq, 10) OVER w, 0.0) - 1.0 AS ret10,
                r.close_qfq / NULLIF(LAG(r.close_qfq, 15) OVER w, 0.0) - 1.0 AS ret15,
                r.close_qfq / NULLIF(LAG(r.close_qfq, 20) OVER w, 0.0) - 1.0 AS ret20,
                r.close_qfq / NULLIF(LAG(r.close_qfq, 30) OVER w, 0.0) - 1.0 AS ret30,
                r.close_qfq / NULLIF(LAG(r.close_qfq, 40) OVER w, 0.0) - 1.0 AS ret40,
                r.close_qfq / NULLIF(LAG(r.close_qfq, 60) OVER w, 0.0) - 1.0 AS ret60,
                LAG(r.close_qfq, 20) OVER w / NULLIF(LAG(r.close_qfq, 80) OVER w, 0.0) - 1.0 AS mom_60_skip20,
                LAG(r.close_qfq, 20) OVER w / NULLIF(LAG(r.close_qfq, 120) OVER w, 0.0) - 1.0 AS mom_120_skip20,
                LAG(r.close_qfq, 20) OVER w / NULLIF(LAG(r.close_qfq, 250) OVER w, 0.0) - 1.0 AS mom_250_skip20,
                -- Moving averages & channel positions
                AVG(r.close_qfq) OVER w20 AS ma20,
                AVG(r.close_qfq) OVER w60 AS ma60,
                AVG(r.close_qfq) OVER w120 AS ma120,
                MAX(r.high_qfq) OVER w10 AS max_h10,
                MIN(r.low_qfq) OVER w10 AS min_l10,
                MAX(r.high_qfq) OVER w20 AS max_h20,
                MIN(r.low_qfq) OVER w20 AS min_l20,
                MAX(r.high_qfq) OVER w40 AS max_h40,
                MIN(r.low_qfq) OVER w40 AS min_l40,
                MAX(r.high_qfq) OVER w60 AS max_h60,
                MIN(r.low_qfq) OVER w60 AS min_l60,
                MAX(r.high_qfq) OVER w120 AS max_h120,
                MIN(r.low_qfq) OVER w120 AS min_l120,
                MAX(r.high_qfq) OVER w250 AS max_h250,
                MIN(r.low_qfq) OVER w250 AS min_l250,
                r.close_qfq,
                -- Intraday vs Overnight
                AVG(r.intraday_ret) OVER w5 AS intraday_rev_5d,
                AVG(r.intraday_ret) OVER w10 AS intraday_rev_10d,
                AVG(r.intraday_ret) OVER w20 AS intraday_rev_20d,
                AVG(r.intraday_ret) OVER w40 AS intraday_rev_40d,
                AVG(r.intraday_ret) OVER w60 AS intraday_rev_60d,
                AVG(r.overnight_ret) OVER w5 AS overnight_rev_5d,
                AVG(r.overnight_ret) OVER w20 AS overnight_rev_20d,
                AVG(r.vwap_dev) OVER w5 AS vwap_dev_5d,
                AVG(r.vwap_dev) OVER w10 AS vwap_dev_10d,
                AVG(r.vwap_dev) OVER w20 AS vwap_dev_20d,
                AVG(r.vwap_dev) OVER w40 AS vwap_dev_40d,
                AVG(r.vwap_dev) OVER w60 AS vwap_dev_60d,
                -- Volatility, Skew, Tail
                STDDEV_SAMP(r.ret1) OVER w5 AS vol5,
                STDDEV_SAMP(r.ret1) OVER w10 AS low_vol_10d,
                STDDEV_SAMP(r.ret1) OVER w20 AS vol20,
                STDDEV_SAMP(r.ret1) OVER w60 AS vol60,
                AVG(r.hl_range) OVER w5 AS hl_range_5d,
                AVG(r.hl_range) OVER w20 AS hl_range_20d,
                AVG(r.hl_range) OVER w60 AS hl_range_60d,
                AVG(r.tr_pct) OVER w20 AS atr_pct_20d,
                MAX(r.ret1) OVER w20 AS max_ret_20d,
                MAX(r.ret1) OVER w60 AS max_ret_60d,
                MIN(r.ret1) OVER w20 AS min_ret_20d,
                SQRT(GREATEST(AVG(r.neg_ret_sq) OVER w20, 0.0)) AS downside_vol_20d,
                SQRT(GREATEST(AVG(r.pos_ret_sq) OVER w20, 0.0)) AS upside_vol_20d,
                AVG(r.ret1) OVER w20 AS ret_mean20,
                AVG(POWER(r.ret1, 3)) OVER w20 AS ret_m3_20,
                STDDEV_SAMP(r.hl_range) OVER w20 AS vol_of_vol_20d,
                COVAR_SAMP(r.ret1, r.mkt_ret) OVER w60 / NULLIF(VAR_SAMP(r.mkt_ret) OVER w60, 0.0) AS beta_60d_low_beta,
                -- Liquidity & Turnover
                AVG(r.amount) OVER w5 AS avg_amount5,
                AVG(r.amount) OVER w20 AS avg_amount20,
                AVG(ABS(r.ret1) / GREATEST(r.amount, 1.0)) OVER w10 AS amihud_raw10,
                AVG(ABS(r.ret1) / GREATEST(r.amount, 1.0)) OVER w20 AS amihud_raw20,
                AVG(ABS(r.ret1) / GREATEST(r.amount, 1.0)) OVER w40 AS amihud_raw40,
                AVG(ABS(r.ret1) / GREATEST(r.amount, 1.0)) OVER w60 AS amihud_raw60,
                AVG(ABS(r.ret1) / GREATEST(r.amount, 1.0)) OVER w120 AS amihud_raw120,
                AVG(r.turnover_rate_pct) OVER w5 AS to5,
                AVG(r.turnover_rate_pct) OVER w10 AS to10,
                AVG(r.turnover_rate_pct) OVER w20 AS to20,
                AVG(r.turnover_rate_pct) OVER w40 AS to40,
                AVG(r.turnover_rate_pct) OVER w60 AS to60,
                AVG(r.turnover_rate_pct) OVER w120 AS to120,
                STDDEV_SAMP(r.turnover_rate_pct) OVER w20 AS to_std20,
                STDDEV_SAMP(r.turnover_rate_pct) OVER w60 AS to_std60,
                STDDEV_SAMP(r.turnover_rate_pct) OVER w120 AS to_std120,
                STDDEV_SAMP(r.log_amt) OVER w20 AS amount_std_20d,
                STDDEV_SAMP(r.volume) OVER w20 / NULLIF(AVG(r.volume) OVER w20, 0.0) AS volume_cv_20d,
                -- Price-Volume & Candle Microstructure
                CORR(r.close_qfq, r.log_vol) OVER w10 AS price_vol_corr_10d,
                CORR(r.close_qfq, r.log_vol) OVER w20 AS price_vol_corr_20d,
                CORR(r.close_qfq, r.log_vol) OVER w40 AS price_vol_corr_40d,
                CORR(r.close_qfq, r.log_vol) OVER w60 AS price_vol_corr_60d,
                CORR(r.ret1, r.log_vol) OVER w10 AS ret_vol_corr_10d,
                CORR(r.ret1, r.log_vol) OVER w20 AS ret_vol_corr_20d,
                CORR(r.ret1, r.log_vol) OVER w60 AS ret_vol_corr_60d,
                CORR(r.ret1, r.turnover_rate_pct) OVER w20 AS ret_to_corr_20d,
                CORR(r.close_qfq, r.turnover_rate_pct) OVER w10 AS price_to_corr_10d,
                CORR(r.close_qfq, r.turnover_rate_pct) OVER w20 AS price_to_corr_20d,
                CORR(r.close_qfq, r.turnover_rate_pct) OVER w60 AS price_to_corr_60d,
                CORR(r.hl_range, r.log_vol) OVER w20 AS hl_vol_corr_20d,
                AVG(r.up_sh) OVER w20 AS upper_shadow_20d,
                AVG(r.lo_sh) OVER w20 AS lower_shadow_20d,
                AVG(r.clv) OVER w20 AS close_loc_value_20d,
                AVG(r.ret1 * r.turnover_rate_pct) OVER w10 AS ret_x_to10,
                AVG(r.ret1 * r.turnover_rate_pct) OVER w20 AS ret_x_to20,
                AVG(r.ret1 * r.turnover_rate_pct) OVER w40 AS ret_x_to40,
                AVG(r.ret1 * r.turnover_rate_pct) OVER w60 AS ret_x_to60,
                AVG(r.ret1 * r.turnover_rate_pct) OVER w5 AS ret_x_to5,
                -- LHB rolling
                SUM(r.lhb_net_buy_d) OVER w20 AS lhb_net20,
                SUM(r.lhb_cnt_d) OVER w60 AS lhb_freq_60d_pit
            FROM daily_feats r
            LEFT JOIN read_parquet('{dim_pq}') d ON d.symbol = r.symbol
            JOIN trade_dates_ranked td ON td.trade_date = r.trade_date
            WINDOW
                w AS (PARTITION BY r.symbol ORDER BY r.trade_date),
                w5 AS (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW),
                w10 AS (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW),
                w20 AS (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW),
                w40 AS (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 39 PRECEDING AND CURRENT ROW),
                w60 AS (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 59 PRECEDING AND CURRENT ROW),
                w120 AS (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 119 PRECEDING AND CURRENT ROW),
                w250 AS (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 249 PRECEDING AND CURRENT ROW)
        ),
        sampled AS (
            SELECT
                e.symbol,
                e.trade_date,
                e.close,
                e.sector_sw1,
                e.fwd_ret,
                LN(1.0 + GREATEST(e.avg_amount20, 0.0)) AS log_amount20,
                e.vol20,
                e.ret10,
                e.ret20,
                e.ret40,
                -- Core & Value
                e.ep_ttm_pit,
                e.bp_mrq_pit,
                e.sp_ttm_pit,
                e.ep_chg_20d,
                e.ep_chg_60d,
                e.bp_chg_60d,
                e.ep_ttm_pit * SQRT(GREATEST(COALESCE(e.bp_mrq_pit, 0.0), 0.0)) AS ep_x_bp_value,
                e.ep_ttm_pit / (GREATEST(COALESCE(e.vol20, 0.02), 0.005) + 0.01) AS ep_vol_adj_20d,
                e.bp_mrq_pit / (GREATEST(COALESCE(e.vol20, 0.02), 0.005) + 0.01) AS bp_vol_adj_20d,
                e.ep_ttm_pit / (GREATEST(COALESCE(e.to20, 1.0), 0.0) + 0.5) AS value_liq_composite,
                e.ep_ttm_pit / GREATEST(COALESCE(e.pb_mrq, 1.0), 0.2) AS earnings_yield_to_pb,
                -- Reversal
                e.ret5 AS rev_5d_reversal,
                e.ret10 AS rev_10d_reversal,
                e.ret15 AS rev_15d_reversal,
                e.ret20 AS rev_20d_reversal,
                e.ret30 AS rev_30d_reversal,
                e.ret40 AS rev_40d_reversal,
                e.ret60 AS rev_60d_reversal,
                e.intraday_rev_5d,
                e.intraday_rev_10d,
                e.intraday_rev_20d,
                e.intraday_rev_40d,
                e.intraday_rev_60d,
                e.overnight_rev_5d,
                e.overnight_rev_20d,
                (e.intraday_rev_20d - e.overnight_rev_20d) AS intraday_minus_overnight_20d,
                e.vwap_dev_5d,
                e.vwap_dev_10d,
                e.vwap_dev_20d,
                e.vwap_dev_40d,
                e.vwap_dev_60d,
                (e.close_qfq / NULLIF(e.max_h10, 0.0) - 1.0) AS high_dist_10d,
                (e.close_qfq / NULLIF(e.max_h20, 0.0) - 1.0) AS high_dist_20d,
                (e.close_qfq / NULLIF(e.max_h40, 0.0) - 1.0) AS high_dist_40d,
                (e.close_qfq / NULLIF(e.max_h60, 0.0) - 1.0) AS high_dist_60d,
                (e.close_qfq / NULLIF(e.min_l10, 0.0) - 1.0) AS low_dist_10d,
                (e.close_qfq / NULLIF(e.min_l20, 0.0) - 1.0) AS low_dist_20d,
                (e.close_qfq / NULLIF(e.min_l40, 0.0) - 1.0) AS low_dist_40d,
                (e.close_qfq / NULLIF(e.min_l60, 0.0) - 1.0) AS low_dist_60d,
                -- Momentum & VCP
                e.mom_60_skip20,
                e.mom_120_skip20,
                e.mom_250_skip20,
                (e.close_qfq - e.min_l60) / GREATEST(e.max_h60 - e.min_l60, e.close_qfq * 1e-4) AS price_pos_60d,
                (e.close_qfq - e.min_l120) / GREATEST(e.max_h120 - e.min_l120, e.close_qfq * 1e-4) AS price_pos_120d,
                (e.close_qfq - e.min_l250) / GREATEST(e.max_h250 - e.min_l250, e.close_qfq * 1e-4) AS price_pos_250d,
                e.ma20 / NULLIF(e.ma60, 0.0) - 1.0 AS ma_align_20_60,
                e.ma60 / NULLIF(e.ma120, 0.0) - 1.0 AS ma_align_60_120,
                (CASE WHEN e.close_qfq > e.ma20 THEN 1.0 ELSE 0.0 END
                 + CASE WHEN e.ma20 > e.ma60 THEN 1.0 ELSE 0.0 END
                 + CASE WHEN e.ma60 > e.ma120 THEN 1.0 ELSE 0.0 END
                 + COALESCE(e.close_qfq / NULLIF(e.ma60, 0.0) - 1.0, 0.0)) AS ma_ribbon_bull_score,
                e.vol5 / NULLIF(e.vol20 + 1e-4, 0.0) AS vcp_vol_contraction,
                e.hl_range_5d / NULLIF(e.hl_range_20d + 1e-4, 0.0) AS vcp_range_contraction,
                e.mom_60_skip20 / (GREATEST(COALESCE(e.vol60, 0.02), 0.005) + 0.01) AS risk_adj_mom_60_skip20,
                e.mom_120_skip20 / (GREATEST(COALESCE(e.vol60, 0.02), 0.005) + 0.01) AS risk_adj_mom_120_skip20,
                -- Volatility, Skew & Tail
                e.low_vol_10d,
                e.vol20 AS low_vol_20d,
                e.vol60 AS low_vol_60d,
                e.hl_range_5d,
                e.hl_range_20d,
                e.hl_range_60d,
                e.atr_pct_20d,
                e.max_ret_20d,
                e.max_ret_60d,
                e.min_ret_20d,
                e.downside_vol_20d,
                e.upside_vol_20d,
                (e.downside_vol_20d - e.upside_vol_20d) AS vol_asym_20d,
                (e.ret_m3_20 - 3.0 * e.ret_mean20 * POWER(COALESCE(e.vol20, 0.02), 2)) / POWER(GREATEST(COALESCE(e.vol20, 0.01), 0.005), 3) AS skew_20d,
                e.vol_of_vol_20d,
                e.beta_60d_low_beta,
                -- Liquidity & Turnover
                LN(1.0 + GREATEST(e.amihud_raw10 * 1e9, 0.0)) AS amihud_illiq_10d,
                LN(1.0 + GREATEST(e.amihud_raw20 * 1e9, 0.0)) AS amihud_illiq_20d,
                LN(1.0 + GREATEST(e.amihud_raw40 * 1e9, 0.0)) AS amihud_illiq_40d,
                LN(1.0 + GREATEST(e.amihud_raw60 * 1e9, 0.0)) AS amihud_illiq_60d,
                LN(1.0 + GREATEST(e.amihud_raw120 * 1e9, 0.0)) AS amihud_illiq_120d,
                LN(1.0 + GREATEST(e.amihud_raw20 * 1e9, 0.0)) / (GREATEST(COALESCE(e.vol20, 0.02), 0.005) + 0.01) AS amihud_vol_adj_20d,
                LN(1.0 + GREATEST(e.amihud_raw20 * 1e9, 0.0)) / (GREATEST(COALESCE(e.to20, 1.0), 0.0) + 0.5) AS amihud_low_to_20d,
                LN(1.0 + GREATEST(e.amihud_raw20 * 1e9, 0.0)) * e.ep_ttm_pit AS amihud_x_ep_value,
                e.to5 / NULLIF(e.to60, 0.0) AS turnover_stability_20d,
                e.to5 AS turnover_mean_5d,
                e.to20 AS turnover_mean_20d,
                e.to60 AS turnover_mean_60d,
                e.to120 AS turnover_mean_120d,
                e.to_std20 AS turnover_std_20d,
                e.to_std60 AS turnover_std_60d,
                e.to_std120 AS turnover_std_120d,
                e.to_std20 / (GREATEST(COALESCE(e.to20, 0.0), 0.0) + 0.05) AS turnover_cv_20d,
                e.to10 / (GREATEST(COALESCE(e.to60, 0.0), 0.0) + 0.05) AS turnover_decay_10_60,
                e.avg_amount5 / NULLIF(e.avg_amount20 + 1.0, 0.0) AS amount_ratio_5_20,
                e.amount_std_20d,
                LN(1.0 + GREATEST(e.amihud_raw20 * 1e9, 0.0)) - LN(1.0 + GREATEST(e.amihud_raw60 * 1e9, 0.0)) AS amihud_shock_20_60,
                e.volume_cv_20d,
                -- Microstructure & Candle
                e.price_vol_corr_10d,
                e.price_vol_corr_20d,
                e.price_vol_corr_40d,
                e.price_vol_corr_60d,
                e.ret_vol_corr_10d,
                e.ret_vol_corr_20d,
                e.ret_vol_corr_60d,
                e.ret_to_corr_20d,
                e.price_to_corr_10d,
                e.price_to_corr_20d,
                e.price_to_corr_60d,
                e.hl_vol_corr_20d,
                e.upper_shadow_20d,
                e.lower_shadow_20d,
                (e.lower_shadow_20d - e.upper_shadow_20d) AS shadow_balance_20d,
                e.close_loc_value_20d,
                e.ret_x_to10 / (GREATEST(COALESCE(e.to10, 0.0), 0.0) + 0.05) AS smart_money_ret_to_10d,
                e.ret_x_to20 / (GREATEST(COALESCE(e.to20, 0.0), 0.0) + 0.05) AS smart_money_ret_to_20d,
                e.ret_x_to40 / (GREATEST(COALESCE(e.to40, 0.0), 0.0) + 0.05) AS smart_money_ret_to_40d,
                e.ret_x_to60 / (GREATEST(COALESCE(e.to60, 0.0), 0.0) + 0.05) AS smart_money_ret_to_60d,
                e.ret_x_to5 / (GREATEST(COALESCE(e.to20, 0.0), 0.0) + 0.05) AS pv_weighted_ret_5d,
                (-e.intraday_rev_20d) * LN(1.0 + GREATEST(e.amihud_raw20 * 1e9, 0.0)) AS intraday20_x_amihud,
                -- LHB & Pitfall controls
                e.lhb_net20 / NULLIF(e.avg_amount20 * 20.0, 0.0) AS lhb_net_buy_20d_pit,
                CAST(e.lhb_freq_60d_pit AS DOUBLE) AS lhb_freq_60d_pit,
                e.ret5 * (e.to5 / NULLIF(e.to60, 0.0)) AS high_turnover_chase_pitfall,
                e.max_ret_20d AS lottery_max5_pitfall,
                e.ret5 * e.vol20 AS extreme_vol_chase_pitfall
            FROM enriched e
            WHERE (e.dt_rn % {step_mod} = 0)
              AND e.avg_amount20 >= {float(min_avg_amount_20d)}
              AND e.is_st = 0
              AND e.next_one_word_up = 0
              AND e.fwd_ret IS NOT NULL
        ),
        fin_normalized AS ({financial_panel_sql(con, fin_pq)}),
        fin_profit AS (
            SELECT symbol, available_at, roe_avg, np_margin, gp_margin, eps_ttm,
                   roe_avg - LAG(roe_avg, 1) OVER (PARTITION BY symbol ORDER BY available_at, business_date) AS roe_delta,
                   gp_margin - LAG(gp_margin, 1) OVER (PARTITION BY symbol ORDER BY available_at, business_date) AS gp_delta,
                   np_margin - LAG(np_margin, 1) OVER (PARTITION BY symbol ORDER BY available_at, business_date) AS np_delta
            FROM (
                SELECT symbol, business_date, available_at, roe_avg, np_margin, gp_margin, eps_ttm
                FROM fin_normalized
                WHERE report_type = 'profit' AND available_at IS NOT NULL
                QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
            )
        ),
        fin_growth AS (
            SELECT symbol, available_at, yoy_ni,
                   yoy_ni - LAG(yoy_ni, 1) OVER (PARTITION BY symbol ORDER BY available_at, business_date) AS yoy_ni_delta
            FROM (
                SELECT symbol, business_date, available_at, yoy_ni
                FROM fin_normalized
                WHERE report_type = 'growth' AND yoy_ni IS NOT NULL AND available_at IS NOT NULL
                QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
            )
        ),
        fin_div AS (
            SELECT symbol, available_at, cash_div_ps
            FROM read_parquet('{fin_pq}')
            WHERE report_type = 'dividend' AND cash_div_ps IS NOT NULL AND available_at IS NOT NULL
            QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
        ),
        fin_fcst AS (
            SELECT symbol, available_at,
                   0.5 * (COALESCE(forecast_chg_up, forecast_chg_down) + COALESCE(forecast_chg_down, forecast_chg_up)) AS fcst_mid,
                   COALESCE(forecast_chg_up, forecast_chg_down) AS fcst_up
            FROM read_parquet('{fin_pq}')
            WHERE report_type = 'forecast' AND available_at IS NOT NULL
              AND (forecast_chg_up IS NOT NULL OR forecast_chg_down IS NOT NULL)
            QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
        ),
        hld_chg AS (
            SELECT symbol, available_at, holder_chg_pct, avg_shares
            FROM read_parquet('{hld_pq}')
            WHERE record_type = 'holder_count' AND available_at IS NOT NULL
            QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
        ),
        hld_inst AS (
            SELECT symbol, available_at, SUM(COALESCE(hold_ratio_pct, 0.0)) AS inst_ratio
            FROM read_parquet('{hld_pq}')
            WHERE record_type = 'top10_float'
              AND holder_category IN ('mutual_fund', 'national_team', 'social_security', 'insurance_qfii', 'northbound')
              AND available_at IS NOT NULL
            GROUP BY symbol, available_at
        )
        SELECT
            s.*,
            fd.cash_div_ps / NULLIF(s.close, 0.0) AS div_yield_pit,
            fp.roe_avg AS roe_pit_quality,
            fp.np_margin AS np_margin_pit,
            fp.gp_margin AS gp_margin_pit,
            fp.eps_ttm / NULLIF(s.close, 0.0) AS eps_ttm_pit,
            fp.roe_avg * fp.gp_margin AS roe_x_gp_margin,
            fp.roe_avg * fp.np_margin AS roe_x_np_margin,
            fp.np_margin / NULLIF(fp.gp_margin + 0.05, 0.0) AS margin_efficiency_pit,
            fp.roe_delta AS roe_delta_pit,
            fp.gp_delta AS gp_margin_delta_pit,
            fp.np_delta AS np_margin_delta_pit,
            fp.roe_avg / (GREATEST(COALESCE(s.vol20, 0.02), 0.005) + 0.01) AS roe_to_vol_quality,
            fg.yoy_ni AS earnings_growth_pit,
            fg.yoy_ni_delta AS growth_delta_pit,
            ff.fcst_mid AS forecast_chg_mid_pit,
            ff.fcst_up AS forecast_upside_spread_pit,
            s.ep_ttm_pit * (1.0 + LEAST(GREATEST(COALESCE(fg.yoy_ni, 0.0), -0.5), 2.0)) AS garp_ep_growth_pit,
            fp.roe_avg * LEAST(GREATEST(COALESCE(fg.yoy_ni, 0.0), -0.5), 2.0) AS roe_x_growth_pit,
            LEAST(GREATEST(fg.yoy_ni, -0.5), 2.0) / (GREATEST(COALESCE(s.turnover_stability_20d, 1.0), 0.0) + 0.2) AS growth_low_to_pit,
            LEAST(GREATEST(fg.yoy_ni, -0.5), 2.0) / (GREATEST(COALESCE(s.vol20, 0.02), 0.005) + 0.01) AS growth_low_vol_pit,
            ff.fcst_mid / (GREATEST(COALESCE(s.turnover_stability_20d, 1.0), 0.0) + 0.2) AS forecast_x_low_to_pit,
            CASE WHEN fg.yoy_ni > 0 AND fp.roe_avg > 0.08 THEN s.ep_ttm_pit ELSE 0.0 END AS quality_growth_value_anchor,
            hc.holder_chg_pct AS holder_concentration_pit,
            LN(1.0 + GREATEST(COALESCE(hc.avg_shares, 0.0), 0.0)) AS holder_avg_shares_pit,
            hi.inst_ratio AS inst_holder_ratio_pit,
            (s.ret10 - sw.sw1_ret10) AS sw1_rel_mom_10d,
            (s.ret20 - sw.sw1_ret20) AS sw1_rel_mom_20d,
            (s.ret40 - sw.sw1_ret40) AS sw1_rel_mom_40d,
            sw.sw1_ret60 AS sw1_rel_mom_60d,
            -- Cross-dimensional quality/value/growth/chips/liquidity composites
            s.amihud_illiq_20d * fp.roe_avg AS amihud_x_roe_quality,
            s.ep_ttm_pit * fp.roe_avg AS ep_x_roe_quality,
            s.bp_mrq_pit * fp.roe_avg AS bp_x_roe_quality,
            s.sp_ttm_pit * fp.gp_margin AS sp_x_gp_margin,
            s.ep_ttm_pit * (1.0 + LEAST(GREATEST(COALESCE(fg.yoy_ni_delta, 0.0), -0.5), 2.0)) AS ep_x_growth_delta,
            (s.ep_ttm_pit * (1.0 + LEAST(GREATEST(COALESCE(fg.yoy_ni, 0.0), -0.5), 2.0))) * s.amihud_illiq_20d AS garp_amihud_combo,
            LEAST(GREATEST(fg.yoy_ni, -0.5), 2.0) * (1.0 + LEAST(GREATEST(COALESCE(fp.gp_delta, 0.0), -0.2), 0.5)) AS growth_x_margin_delta,
            fp.np_margin * LEAST(GREATEST(COALESCE(fg.yoy_ni, 0.0), -0.5), 2.0) AS np_margin_x_growth,
            fp.gp_margin * LEAST(GREATEST(COALESCE(fg.yoy_ni, 0.0), -0.5), 2.0) AS gp_margin_x_growth,
            LN(1.0 + GREATEST(COALESCE(hi.inst_ratio, 0.0), 0.0)) * fp.roe_avg AS inst_x_roe_quality,
            LN(1.0 + GREATEST(COALESCE(hi.inst_ratio, 0.0), 0.0)) * s.ep_ttm_pit AS inst_x_ep_value,
            (-hc.holder_chg_pct) * GREATEST(COALESCE(fp.roe_avg, 0.0), 0.0) AS holder_conc_x_roe,
            (fd.cash_div_ps / NULLIF(s.close, 0.0)) * GREATEST(COALESCE(fp.roe_avg, 0.0), 0.0) AS div_yield_x_roe,
            (-s.ret20) * (1.0 + LEAST(GREATEST(COALESCE(fp.roe_avg, 0.0), 0.0), 0.5)) AS rev20_x_roe_quality,
            COALESCE(v.is_vetoed, 0) AS is_vetoed,
            COALESCE(reg.regime_label, 'range_chop') AS regime_label,
            COALESCE(reg.bubble_temp_score, 50.0) AS bubble_temp_score,
            COALESCE(reg.fan_rotation_speed, 50.0) AS fan_rotation_speed
        FROM sampled s
        ASOF LEFT JOIN fin_profit fp ON s.symbol = fp.symbol AND (CAST(s.trade_date AS DATE) + TIME '15:00:00') >= fp.available_at
        ASOF LEFT JOIN fin_growth fg ON s.symbol = fg.symbol AND (CAST(s.trade_date AS DATE) + TIME '15:00:00') >= fg.available_at
        ASOF LEFT JOIN fin_div fd ON s.symbol = fd.symbol AND s.trade_date >= fd.available_at
        ASOF LEFT JOIN fin_fcst ff ON s.symbol = ff.symbol AND s.trade_date >= ff.available_at
        ASOF LEFT JOIN hld_chg hc ON s.symbol = hc.symbol AND s.trade_date >= hc.available_at
        ASOF LEFT JOIN hld_inst hi ON s.symbol = hi.symbol AND s.trade_date >= hi.available_at
        LEFT JOIN sw1_bars sw ON s.sector_sw1 = sw.sector_sw1 AND s.trade_date = sw.trade_date
        LEFT JOIN read_parquet('{veto_pq}') v ON s.symbol = v.symbol AND s.trade_date = v.trade_date
        LEFT JOIN read_parquet('{reg_pq}') reg ON s.trade_date = reg.trade_date
        ORDER BY s.trade_date ASC, s.symbol ASC
        """
        df = con.execute(query).df()
        log.info(
            "duckdb_v3_factor_panel_built rows=%d dates=%d symbols=%d cols=%d",
            len(df),
            df["trade_date"].nunique() if not df.empty else 0,
            df["symbol"].nunique() if not df.empty else 0,
            df.shape[1],
        )
        return df
    finally:
        con.close()


def enrich_sqlite_panel_with_v3_factors(
    base_panel: pd.DataFrame,
    *,
    db_path: Path,
    start_date: str,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Compute V3 extended factors in pure Pandas/NumPy for isolated SQLite unit tests."""
    if base_panel.empty:
        return base_panel
    with connect_research(db_path=db_path, readonly=True) as conn:
        end_sql = "AND trade_date <= ?" if end_date else ""
        params: list[Any] = [start_date] + ([end_date] if end_date else [])
        bars = pd.read_sql_query(
            f"""
            SELECT symbol, trade_date, open, high, low, close, preclose, volume, amount,
                   turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm
            FROM bars_daily_raw
            WHERE asset_type = 'stock' AND trade_date >= ? {end_sql}
            ORDER BY symbol ASC, trade_date ASC
            """,
            conn,
            params=params,
        )
    if bars.empty:
        return base_panel

    extra_parts: list[pd.DataFrame] = []
    keep_keys = set(zip(base_panel["symbol"].astype(str), base_panel["trade_date"].astype(str)))
    for sym, g in bars.groupby("symbol", sort=False):
        g = g.sort_values("trade_date").reset_index(drop=True)
        c = g["close"].astype(float)
        o = g["open"].astype(float)
        h = g["high"].astype(float)
        lo = g["low"].astype(float)
        pre = g["preclose"].replace(0.0, np.nan).fillna(c.shift(1)).astype(float)
        ret1 = g["pct_chg"].fillna(0.0).astype(float) / 100.0
        to = g["turnover_rate_pct"].fillna(0.0).astype(float)
        amt = g["amount"].fillna(0.0).astype(float)
        vol = g["volume"].fillna(0.0).astype(float)
        hl = (h - lo) / c.replace(0.0, np.nan)
        intraday = (c - o) / o.replace(0.0, np.nan)
        overnight = (o - pre) / pre.replace(0.0, np.nan)

        vol5 = ret1.rolling(5, min_periods=3).std()
        vol20 = ret1.rolling(20, min_periods=10).std()
        vol60 = ret1.rolling(60, min_periods=20).std()
        to5 = to.rolling(5, min_periods=3).mean()
        to10 = to.rolling(10, min_periods=5).mean()
        to20 = to.rolling(20, min_periods=10).mean()
        to60 = to.rolling(60, min_periods=15).mean()
        to_std20 = to.rolling(20, min_periods=10).std()
        ma20 = c.rolling(20, min_periods=10).mean()
        ma60 = c.rolling(60, min_periods=20).mean()
        ma120 = c.rolling(120, min_periods=30).mean()

        ef = pd.DataFrame({"symbol": sym, "trade_date": g["trade_date"]})
        ef["sp_ttm_pit"] = np.where(g["ps_ttm"] > 0, 1.0 / g["ps_ttm"], np.nan)
        ef["rev_5d_reversal"] = c / c.shift(5) - 1.0
        ef["rev_10d_reversal"] = c / c.shift(10) - 1.0
        ef["rev_40d_reversal"] = c / c.shift(40) - 1.0
        ef["intraday_rev_5d"] = intraday.rolling(5, min_periods=3).mean()
        ef["intraday_rev_20d"] = intraday.rolling(20, min_periods=10).mean()
        ef["overnight_rev_5d"] = overnight.rolling(5, min_periods=3).mean()
        ef["overnight_rev_20d"] = overnight.rolling(20, min_periods=10).mean()
        ef["intraday_minus_overnight_20d"] = ef["intraday_rev_20d"] - ef["overnight_rev_20d"]
        ef["price_pos_60d"] = (c - lo.rolling(60, min_periods=15).min()) / (
            (h.rolling(60, min_periods=15).max() - lo.rolling(60, min_periods=15).min()).clip(
                lower=1e-4
            )
        )
        ef["price_pos_120d"] = (c - lo.rolling(120, min_periods=20).min()) / (
            (h.rolling(120, min_periods=20).max() - lo.rolling(120, min_periods=20).min()).clip(
                lower=1e-4
            )
        )
        ef["ma_align_20_60"] = ma20 / ma60.replace(0.0, np.nan) - 1.0
        ef["ma_ribbon_bull_score"] = (
            (c > ma20).astype(float)
            + (ma20 > ma60).astype(float)
            + (ma60 > ma120).astype(float)
            + (c / ma60.replace(0.0, np.nan) - 1.0).fillna(0.0)
        )
        ef["vcp_vol_contraction"] = vol5 / (vol20 + 1e-4)
        ef["hl_range_5d"] = hl.rolling(5, min_periods=3).mean()
        ef["hl_range_20d"] = hl.rolling(20, min_periods=10).mean()
        ef["vcp_range_contraction"] = ef["hl_range_5d"] / (ef["hl_range_20d"] + 1e-4)
        ef["max_ret_20d"] = ret1.rolling(20, min_periods=10).max()
        ef["min_ret_20d"] = ret1.rolling(20, min_periods=10).min()
        ef["low_vol_10d"] = ret1.rolling(10, min_periods=5).std()
        ef["low_vol_60d"] = vol60
        ef["turnover_mean_5d"] = to5
        ef["turnover_mean_20d"] = to20
        ef["turnover_mean_60d"] = to60
        ef["turnover_std_20d"] = to_std20
        ef["turnover_cv_20d"] = to_std20 / (to20 + 0.05)
        ef["turnover_decay_10_60"] = to10 / (to60 + 0.05)
        ef["amount_ratio_5_20"] = amt.rolling(5, min_periods=3).mean() / (
            amt.rolling(20, min_periods=5).mean() + 1.0
        )
        ef["ret_vol_corr_20d"] = ret1.rolling(20, min_periods=10).corr(
            np.log1p(vol.clip(lower=0.0))
        )
        ef["smart_money_ret_to_20d"] = (ret1 * to).rolling(20, min_periods=10).mean() / (
            to20 + 0.05
        )
        ef["pv_weighted_ret_5d"] = (ret1 * to).rolling(5, min_periods=3).mean() / (to20 + 0.05)
        ef["lottery_max5_pitfall"] = ef["max_ret_20d"]
        ef["extreme_vol_chase_pitfall"] = ef["rev_5d_reversal"] * vol20

        mask = [((sym, str(dt)) in keep_keys) for dt in ef["trade_date"]]
        sub = ef.loc[mask]
        if not sub.empty:
            extra_parts.append(sub)

    if not extra_parts:
        return base_panel
    extra_df = pd.concat(extra_parts, ignore_index=True)
    new_cols = [
        c for c in extra_df.columns if c not in base_panel.columns or c in {"symbol", "trade_date"}
    ]
    return base_panel.merge(extra_df[new_cols], on=["symbol", "trade_date"], how="left")
