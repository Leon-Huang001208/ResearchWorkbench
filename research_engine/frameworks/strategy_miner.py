"""V2-5.3: Bottom-up cross-school evergreen framework mining + mandatory Kill-Switch ablation.

Design principles:
- Evaluates 22 genuinely distinct cross-school candidate frameworks (value/dividend, extreme-panic
  left-side, 7-dim resonance right-side + 5:1 payoff, institutional quality trend, expectation gap,
  turnaround chip clearing, commodity cycle lead-lag, ice-point leader rebound, macro all-weather,
  event-driven earnings surge, holder concentration, small-cap low-vol, STAR/BJ high-elasticity,
  VCP/platform breakout, BOLL squeeze expansion, SW1 odds x low-crowding rotation, Ridge multi-factor,
  GBDT-stump multi-factor, FCF high-dividend shield, bond+gold crisis shield, plus 2 naive pitfall controls).
- Enforces A-share T+1 execution, positive fees/slippage, liquidity floor, and hard `veto_flags_daily`
  zero-weight gate on every stock strategy.
- Runs mandatory Kill-Switch ablation (`with_kill_switch` vs `always_invested`) with explicit
  cash-period shading intervals (`cash_shading_windows`).
- Enforces `quant_audit` R1-R10 independent OOS gate + pairwise correlation deduplication (`|corr| < 0.78`)
  to curate 8–15 top evergreen frameworks, each equipped with a complete Four-Dimensional Operating Manual.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.research_web.quant_audit.gate import StrategySpec, audit_strategy_spec
from research_engine import DB_PATH
from research_engine.features.market_regime_and_fan import (
    is_defensive_regime,
    normalize_regime_5state,
    regime_to_legacy_3state,
)
from research_engine.ingest.lake_store import (
    connect_research,
    lake_write_lock,
    upsert_many,
    utc_now_iso,
)
from research_engine.ops.decay_monitor import classify_framework_archetype
from research_engine.quant.factor_engine import (
    _extract_cash_windows,
    _period_nav_from_returns,
    _winsorize_mad,
    build_pit_factor_panel_from_lake,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FourDimManual:
    tailwind_soil: str
    kill_switch_rule: str
    persona_and_execution: str
    decay_monitor: str


@dataclass(frozen=True)
class CandidateFrameworkSpec:
    framework_id: str
    name: str
    school: str
    universe_mode: str  # stock_panel | etf_macro | sw1_rotation
    rebalance_days: int
    top_n: int
    cost_bps_one_way: float
    max_allowed_turnover: float
    parameter_trials: int
    is_control_pitfall: bool
    kill_switch_mode: str  # bear_or_bubble | bear_or_fan | non_panic_sleep | bubble_only | none_shield | always_on_control
    allowed_regimes: tuple[str, ...]
    max_fan_speed: float
    max_bubble_temp: float
    min_breadth: float
    manual: FourDimManual
    risk_archetype: str = "equity_offensive"  # equity_offensive | defensive_shield
    style_profile: str = "balanced_core"  # right_side_high_beta | balanced_core | defensive_shield
    hold_buffer_mult: float = 2.5
    trailing_stop_pct: float | None = None
    hard_stop_pct: float | None = None


CANDIDATE_FRAMEWORKS: tuple[CandidateFrameworkSpec, ...] = (
    CandidateFrameworkSpec(
        framework_id="fw_01_deep_value_low_vol_dividend",
        name="深度价值低波红利左侧框架",
        school="深度价值 + 低波红利",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=10.0,
        max_allowed_turnover=18.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bubble_only",
        allowed_regimes=("bull", "range", "bear"),
        max_fan_speed=100.0,
        max_bubble_temp=86.0,
        min_breadth=0.0,
        manual=FourDimManual(
            tailwind_soil="震荡市、价值回归期、无风险利率下行及经济弱复苏；熊市尾部具极强抗跌安全垫。",
            kill_switch_rule="泡沫温度 >= 86 或持仓整体跌破长期估值/排雷底线时减仓至现金/国债。",
            persona_and_execution="适合稳健/低波型投资者；周/月低频调仓，持股 20–30 只，单票 <= 6%，容忍慢涨。",
            decay_monitor="滚动 120 日相对沪深300超额 < -6% 或红利拥挤度 > 90% 转黄灯降权。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_02_extreme_panic_ice_contrarian",
        name="极端恐慌冰点左侧反击框架",
        school="左侧逆向 + 情绪冰点",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=12.5,
        max_allowed_turnover=24.0,
        parameter_trials=5,
        is_control_pitfall=False,
        kill_switch_mode="non_panic_sleep",
        allowed_regimes=("range", "bear"),
        max_fan_speed=95.0,
        max_bubble_temp=42.0,
        min_breadth=0.0,
        manual=FourDimManual(
            tailwind_soil="市场情绪冰点（泡沫温度 <= 42 或站上 MA20 占比极低），优质高 ROE 标的遭错杀。",
            kill_switch_rule="非恐慌区（泡沫温度 > 55）自动强制休眠空仓吃货基收益，绝不在狂热期逆势买弱股。",
            persona_and_execution="适合耐心猎手型；平时 60%+ 时间空仓休眠，仅在恐慌踩踏后分批左侧出手，单笔硬止损 -10%。",
            decay_monitor="连续 3 次冰点反击 20 日胜率 < 45% 转黄灯复核流动性冲击。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_03_seven_dim_resonance_trend",
        name="七维共振右侧趋势 + 5:1 盈亏比框架",
        school="右侧趋势 + 多维共振",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=12.5,
        max_allowed_turnover=26.0,
        parameter_trials=6,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_fan",
        allowed_regimes=("bull", "range"),
        max_fan_speed=80.0,
        max_bubble_temp=85.0,
        min_breadth=0.35,
        manual=FourDimManual(
            tailwind_soil="牛市与主线清晰的震荡向上期（非电风扇、大盘趋势向上、基本面与量价筹码共振）。",
            kill_switch_rule="熊市（regime=bear）、电风扇高速期（fan >= 80）或泡沫温度 >= 85 强制空仓切防御。",
            persona_and_execution="适合趋势纪律型；追求高盈亏比（移动止盈 -10%、逻辑证伪即走），严禁熊市硬扛。",
            decay_monitor="滚动 60 日胜率跌破 42% 或回撤超过历史 MaxDD 85% 转黄/红灯。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_04_institutional_quality_trend",
        name="机构质量白马顺势框架",
        school="机构质量趋势",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=10.0,
        max_allowed_turnover=18.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=85.0,
        max_bubble_temp=84.0,
        min_breadth=0.30,
        manual=FourDimManual(
            tailwind_soil="盈利驱动的机构审美市（高 ROE + 正盈利增长 + 合理估值 + 低波动稳步走高）。",
            kill_switch_rule="熊市或泡沫温度 >= 84 强制切换现金/债盾，规避核心资产杀估值周期。",
            persona_and_execution="适合中线配置型；流动性容量极大（单票日均成交 > 5000万），低换手。",
            decay_monitor="滚动 120 日夏普 < 0.2 或机构抱团瓦解期转黄灯。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_05_earnings_expectation_gap",
        name="盈利预期差与业绩加速漂移框架",
        school="预期差 + 业绩驱动",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=12.5,
        max_allowed_turnover=24.0,
        parameter_trials=5,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=84.0,
        max_bubble_temp=85.0,
        min_breadth=0.30,
        manual=FourDimManual(
            tailwind_soil="财报季（1/4/7/8/10月）及业绩主线主导期，高净利同比 + 低异常换手（未提前透支）。",
            kill_switch_rule="熊市泥沙俱下期与泡沫极值期强制空仓休眠，防止杀估值吞噬业绩超预期。",
            persona_and_execution="适合基本面量化复合型；严守 available_at <= T 财报公告日，公告兑现放量滞涨即减仓。",
            decay_monitor="财报窗口 OOS RankIC < 0.005 连续两季转黄灯。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_06_turnaround_chip_clearing",
        name="困境反转与筹码出清框架",
        school="困境反转 + 筹码博弈",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=12.5,
        max_allowed_turnover=26.0,
        parameter_trials=5,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=86.0,
        max_bubble_temp=82.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="估值深度压缩 + 短期超跌反转 + 股东户数收缩/低异常换手确认卖盘出清。",
            kill_switch_rule="熊市主跌期与泡沫过热期强制空仓；排雷门 `veto_flags_daily` 0容忍过滤真退市风险。",
            persona_and_execution="适合赔率博弈型；分散持股 20 只降低单票困境未反转风险，设 -10% 硬止损。",
            decay_monitor="困境标的回撤超 -12% 或反转胜率跌破 48% 降权。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_07_commodity_cycle_lead_lag",
        name="周期与资源品轮动框架",
        school="周期轮动",
        universe_mode="sw1_rotation",
        rebalance_days=5,
        top_n=5,
        cost_bps_one_way=8.0,
        max_allowed_turnover=20.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_fan",
        allowed_regimes=("bull", "range"),
        max_fan_speed=80.0,
        max_bubble_temp=86.0,
        min_breadth=0.30,
        manual=FourDimManual(
            tailwind_soil="通胀回升、上游资源供给受限或库存周期向上拐点，周期板块动量与赔率共振。",
            kill_switch_rule="熊市或高速电风扇（fan >= 80）强制空仓避开周期品假突破 A 杀。",
            persona_and_execution="适合中观产业研究型；以 31 申万一级与对应 ETF/龙头执行，周频跟踪现货领先滞后。",
            decay_monitor="周期板块 60 日动量转负且现货库存累库转红灯休眠。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_08_sentiment_ice_leader_rebound",
        name="情绪冰点反转与缩量企稳框架",
        school="情绪周期 + 短期反转",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=12.5,
        max_allowed_turnover=30.0,
        parameter_trials=5,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=90.0,
        max_bubble_temp=84.0,
        min_breadth=0.20,
        manual=FourDimManual(
            tailwind_soil="震荡市或牛市急跌洗盘后（20日超跌 + 量价负相关缩量企稳 + 流动性充裕）。",
            kill_switch_rule="熊市主跌期与泡沫 >= 84 强制空仓，绝不接系统性下跌飞刀。",
            persona_and_execution="适合波段交易型；快进快出，周频再平衡，单票仓位 <= 5%。",
            decay_monitor="20日反转 RankIC 连续 12 周转负即转黄/红灯。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_09_macro_all_weather_parity",
        name="宏观全天候股债金动态平价框架",
        school="宏观全天候",
        universe_mode="etf_macro",
        rebalance_days=5,
        top_n=5,
        cost_bps_one_way=4.0,
        max_allowed_turnover=8.0,
        parameter_trials=3,
        is_control_pitfall=False,
        kill_switch_mode="none_shield",
        allowed_regimes=("bull", "range", "bear"),
        max_fan_speed=100.0,
        max_bubble_temp=100.0,
        min_breadth=0.0,
        manual=FourDimManual(
            tailwind_soil="全天候底座：牛市加权益、震荡市哑铃均衡、熊市自动重配国债 ETF(511010)+黄金 ETF(518880)。",
            kill_switch_rule="自带内生宏观状态切换开关：熊市权益自动压缩至 <= 10%，无需人工择时。",
            persona_and_execution="适合核心底仓配置（建议占总资产 40%–60%）；极低换手、极低回撤、省心稳健。",
            decay_monitor="滚动 120 日最大回撤超过历史 MaxDD 85% 时复核股债相关性漂移。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_10_event_driven_earnings_surge",
        name="高景气低拥挤事件催化框架",
        school="事件驱动",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=12.5,
        max_allowed_turnover=24.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=84.0,
        max_bubble_temp=84.0,
        min_breadth=0.30,
        manual=FourDimManual(
            tailwind_soil="盈利上修 + 低估值 + 筹码未拥挤，事件催化易引发戴维斯双击。",
            kill_switch_rule="熊市与高泡沫期强制休眠空仓，防利好兑现反手砸盘。",
            persona_and_execution="适合事件跟踪型；结合财报预告与公告排雷，禁止在放量滞涨后追入。",
            decay_monitor="事件窗 20 日超额胜率 < 50% 转黄灯。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_11_holder_concentration_inst",
        name="股东筹码集中 + 盈利锚框架",
        school="资金筹码",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=10.0,
        max_allowed_turnover=20.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=85.0,
        max_bubble_temp=85.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="中长期震荡筑底与结构牛市，股东户数持续收缩且 ROE/EP 有安全边际。",
            kill_switch_rule="熊市与泡沫极值期强制空仓休眠，避免机构抱团瓦解流动性踩踏。",
            persona_and_execution="适合中线潜伏型；严守股东户数公告日 `available_at <= T`，低频换仓。",
            decay_monitor="股东集中度因子 OOS RankIC < 0.005 连续 20 周降权。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_12_small_cap_low_vol_reversion",
        name="中小盘低波非流动性反转框架",
        school="中小盘量化",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=30,
        cost_bps_one_way=15.0,
        max_allowed_turnover=28.0,
        parameter_trials=5,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=88.0,
        max_bubble_temp=84.0,
        min_breadth=0.30,
        manual=FourDimManual(
            tailwind_soil="流动性宽裕、风险偏好回暖且小盘风格未进入极端微盘踩踏期。",
            kill_switch_rule="熊市、流动性危机或泡沫 >= 84 强制空仓；严格剔除 ST/排雷股与日均成交 < 2000 万僵尸股。",
            persona_and_execution="适合高分散量化型；持股 30 只以上，单票 <= 3.5%，严控流动性冲击。",
            decay_monitor="小盘流动性溢价回撤 > 12% 或微盘拥挤度告警即刻停用。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_13_high_elasticity_growth_swing",
        name="成长高弹性波段顺势框架",
        school="双创/弹性波段",
        universe_mode="etf_macro",
        rebalance_days=5,
        top_n=3,
        cost_bps_one_way=5.0,
        max_allowed_turnover=14.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_fan",
        allowed_regimes=("bull", "range"),
        max_fan_speed=78.0,
        max_bubble_temp=86.0,
        min_breadth=0.40,
        manual=FourDimManual(
            tailwind_soil="风险偏好上行、创业板/成长相对红利占优且电风扇未进入无主线乱转。",
            kill_switch_rule="熊市、电风扇 >= 78 或成长跌破 MA60 立即切换国债/黄金/现金防御。",
            persona_and_execution="适合进取波段型；仅在明确成长主线期启用，平时安心休眠。",
            decay_monitor="滚动 60 日卡玛比率 < 0.3 降档。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_14_vcp_platform_breakout",
        name="缩量低波平台突破（VCP）框架",
        school="形态突破",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=12.5,
        max_allowed_turnover=24.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_fan",
        allowed_regimes=("bull", "range"),
        max_fan_speed=80.0,
        max_bubble_temp=85.0,
        min_breadth=0.35,
        manual=FourDimManual(
            tailwind_soil="牛市与震荡蓄势突破期（低波动收敛 + 异常换手低 + 中期动量稳健）。",
            kill_switch_rule="熊市与高速电风扇（fan >= 80）假突破高发，强制空仓休眠。",
            persona_and_execution="适合技术+基本面结合型；配合 -10% 移动止盈保护右侧利润。",
            decay_monitor="突破后 20 日胜率跌破 45% 转黄灯。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_15_boll_squeeze_expansion",
        name="低波收口 + 量价背离启动框架",
        school="技术指标共振",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=12.5,
        max_allowed_turnover=26.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=84.0,
        max_bubble_temp=85.0,
        min_breadth=0.30,
        manual=FourDimManual(
            tailwind_soil="布林带宽低位收敛叠加缩量企稳、基本面无雷的个股启动窗口。",
            kill_switch_rule="熊市主跌段与泡沫过热期强制空仓，严禁抄贴下轨飞刀。",
            persona_and_execution="适合指标规则型；严格按收盘信号次日开盘执行，单票止损 -8% ~ -10%。",
            decay_monitor="60 日滚动超额低于 -5% 转黄灯复核。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_16_sw1_odds_low_crowding_rotation",
        name="申万 31 行业赔率 × 低拥挤反电风扇轮动框架",
        school="行业轮动 + 电风扇防御",
        universe_mode="sw1_rotation",
        rebalance_days=5,
        top_n=5,
        cost_bps_one_way=8.0,
        max_allowed_turnover=18.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_fan",
        allowed_regimes=("bull", "range"),
        max_fan_speed=80.0,
        max_bubble_temp=86.0,
        min_breadth=0.30,
        manual=FourDimManual(
            tailwind_soil="主线清晰期顺行业趋势，电风扇加速期自动降仓或切换低拥挤均值回归。",
            kill_switch_rule="熊市全空仓；电风扇速度 >= 80 强制降频减仓，绝不高频追涨龙头。",
            persona_and_execution="适合行业 ETF 轮动投资者；周频调仓 5 个行业，省心且滑点低。",
            decay_monitor="电风扇期相对等权申万跑输 > 4% 暂停追势分支。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_17_multifactor_ridge_cross_section",
        name="日周频多因子滚动 Ridge 截面框架",
        school="统计多因子量化",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=30,
        cost_bps_one_way=12.5,
        max_allowed_turnover=28.0,
        parameter_trials=5,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=90.0,
        max_bubble_temp=85.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="全市场截面分化充分期，融合价值/质量/低波/反转/量价/换手多因子线性降噪。",
            kill_switch_rule="熊市与泡沫温度 >= 85 强制空仓切货币防御，保留净值复利。",
            persona_and_execution="适合纯量化分散投资；持股 30 只等权或风险预算加权，周频自动调仓。",
            decay_monitor="滚动 12 周 OOS RankIC < 0.01 转黄灯，< 0 转红灯。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_18_multifactor_tree_cross_section",
        name="多因子非线性树模型（GBDT Stumps）框架",
        school="机器学习/树模型量化",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=30,
        cost_bps_one_way=12.5,
        max_allowed_turnover=28.0,
        parameter_trials=6,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull", "range"),
        max_fan_speed=90.0,
        max_bubble_temp=85.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="多因子存在非线性阈值效应（如极端高换手惩罚 + 低估值高 ROE 交集）的震荡与结构市。",
            kill_switch_rule="熊市与泡沫 >= 85 强制空仓；单层浅树防止过拟合。",
            persona_and_execution="适合量化进阶；与线性 Ridge 互补，持股 30 只分散控制单票风险。",
            decay_monitor="滚动 12 周 OOS RankIC 低于线性基准 -0.015 降权。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_19_fcf_high_dividend_shield",
        name="高盈利质量 + 低波动防御盾框架",
        school="绝对收益红利防御",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=10.0,
        max_allowed_turnover=16.0,
        parameter_trials=3,
        is_control_pitfall=False,
        kill_switch_mode="bubble_only",
        allowed_regimes=("bull", "range", "bear"),
        max_fan_speed=100.0,
        max_bubble_temp=88.0,
        min_breadth=0.0,
        manual=FourDimManual(
            tailwind_soil="宏观不确定、利率下行或成长拥挤退潮期，以高 EP + 高 ROE + 极低波动构建权益防御底仓。",
            kill_switch_rule="仅在全市场泡沫温度 >= 88 触发减仓，平时作为低波绝对收益压舱石。",
            persona_and_execution="适合厌恶回撤的绝对收益投资者；换手极低，持股稳定。",
            decay_monitor="120 日最大回撤 > 12% 触发防御降仓。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_20_bond_gold_crisis_shield",
        name="国债 + 黄金危机避险盾框架",
        school="危机避险绝对收益",
        universe_mode="etf_macro",
        rebalance_days=5,
        top_n=2,
        cost_bps_one_way=3.0,
        max_allowed_turnover=6.0,
        parameter_trials=2,
        is_control_pitfall=False,
        kill_switch_mode="none_shield",
        allowed_regimes=("bear", "range", "bull"),
        max_fan_speed=100.0,
        max_bubble_temp=100.0,
        min_breadth=0.0,
        manual=FourDimManual(
            tailwind_soil="股市熊市主跌、地缘冲突、衰退预期及央行购金周期；与权益资产低/负相关。",
            kill_switch_rule="黄金跌破 MA60 时自动降低黄金权重转入国债/现金，锁定极低回撤。",
            persona_and_execution="适合危机对冲与空仓资金停泊池；极低波动、随时可切换至权益进攻框架。",
            decay_monitor="黄金+国债双杀（120日回撤 > 6%）切纯货币现金。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_21_naive_daily_chase_fan_control",
        name="【反面对照】无开关高频追涨电风扇框架",
        school="反面避坑对照",
        universe_mode="sw1_rotation",
        rebalance_days=5,
        top_n=5,
        cost_bps_one_way=12.5,
        max_allowed_turnover=18.0,
        parameter_trials=2,
        is_control_pitfall=True,
        kill_switch_mode="always_on_control",
        allowed_regimes=("bull", "range", "bear"),
        max_fan_speed=100.0,
        max_bubble_temp=100.0,
        min_breadth=0.0,
        manual=FourDimManual(
            tailwind_soil="仅单边疯牛短暂有效；其余 85% 时间在电风扇与熊市中反复挨打。",
            kill_switch_rule="故意关闭空仓开关作为反证对照组，证明为何强制空仓开关不可或缺。",
            persona_and_execution="严禁实盘使用！仅作为 Meta-Regime 警示反例。",
            decay_monitor="永久红灯淘汰对照组。",
        ),
    ),
    CandidateFrameworkSpec(
        framework_id="fw_22_naive_micro_speculation_control",
        name="【反面对照】无风控高位放量追高博弈框架",
        school="反面避坑对照",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=20,
        cost_bps_one_way=15.0,
        max_allowed_turnover=25.0,
        parameter_trials=2,
        is_control_pitfall=True,
        kill_switch_mode="always_on_control",
        allowed_regimes=("bull", "range", "bear"),
        max_fan_speed=100.0,
        max_bubble_temp=100.0,
        min_breadth=0.0,
        manual=FourDimManual(
            tailwind_soil="无长期正期望土壤；模拟散户追涨高换手热门股的典型亏损路径。",
            kill_switch_rule="无空仓开关反面对照组。",
            persona_and_execution="严禁实盘使用！永久红灯淘汰。",
            decay_monitor="永久红灯淘汰对照组。",
        ),
    ),
)

# V3-B.4: 6 High-Elasticity Right-Side Main-Wave Offensive Frameworks (User Primary Account Anchor)
RIGHT_SIDE_HIGH_BETA_FRAMEWORKS: tuple[CandidateFrameworkSpec, ...] = (
    CandidateFrameworkSpec(
        framework_id="fw_23_rightside_vcp_breakout_high_beta",
        name="V3 右侧 VCP 缩量平台突破主升浪框架",
        school="右侧高弹性主升浪",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=12.5,
        max_allowed_turnover=22.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="right_side_only",
        allowed_regimes=("bull_main_wave", "rebound_rotation", "bull"),
        max_fan_speed=90.0,
        max_bubble_temp=85.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="右侧主升浪与结构反弹期：低拥挤流动性溢价 + VCP 振幅收口 + 盈利质量托底 + 均线多头。",
            kill_switch_rule="仅在右侧主升浪/结构反弹期出击；无主线磨底(range_chop)、熊市主跌(bear_defensive)或泡沫顶(>=85)强制停泊真实债金避险盾。",
            persona_and_execution="主账户右侧高弹性核心框架；4.5x 滞回持股缓冲大幅降换手，配合 -10% 硬止损 / -15% 移动止盈吃主升浪中段鱼身。",
            decay_monitor="按权益进攻型阈值：OOS 夏普 <0.35 或回撤 >28% 黄灯降权 50%，<0.05 或 >35% 红灯归零。",
        ),
        risk_archetype="equity_offensive",
        style_profile="right_side_high_beta",
        hold_buffer_mult=4.5,
        trailing_stop_pct=0.15,
        hard_stop_pct=0.10,
    ),
    CandidateFrameworkSpec(
        framework_id="fw_24_mainline_industry_leader_momentum",
        name="V3 行业主线景气 × 右侧龙头加速框架",
        school="右侧主线龙头",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=12.5,
        max_allowed_turnover=22.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="right_side_only",
        allowed_regimes=("bull_main_wave", "rebound_rotation", "bull"),
        max_fan_speed=88.0,
        max_bubble_temp=85.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="主线清晰的结构牛与主升浪：申万主线景气 + 盈利增长 + 日内洗盘缩量承接龙头。",
            kill_switch_rule="仅右侧土壤激活，箱体无主线/熊市主跌/泡沫过热强制切换真实债金避险盾。",
            persona_and_execution="主账户高弹性进攻矛；4.5x 持股缓冲控摩擦成本，吃主线戴维斯双击。",
            decay_monitor="权益进攻型阈值监控，衰减自动降权或归零并无缝交接债金盾。",
        ),
        risk_archetype="equity_offensive",
        style_profile="right_side_high_beta",
        hold_buffer_mult=4.5,
        trailing_stop_pct=0.15,
        hard_stop_pct=0.10,
    ),
    CandidateFrameworkSpec(
        framework_id="fw_25_earnings_catalyst_rightside_drift",
        name="V3 业绩加速 + 毛利扩张右侧趋势漂移框架",
        school="业绩催化右侧主升浪",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=25,
        cost_bps_one_way=12.5,
        max_allowed_turnover=20.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="right_side_only",
        allowed_regimes=("bull_main_wave", "rebound_rotation", "bull"),
        max_fan_speed=92.0,
        max_bubble_temp=85.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="严格 PIT 净利润同比加速 + 毛利率边际扩张 + 高 ROE×成长估值安全锚 + 右侧顺风土壤。",
            kill_switch_rule="非右侧/熊市/泡沫顶强制切真实债金避险盾；排雷硬否决 0 容忍；极低换手长持业绩主升浪。",
            persona_and_execution="兼顾基本面硬锚与右侧弹性；4.5x 滞回持股缓冲控换手，适合财报季与主升浪持有。",
            decay_monitor="权益进攻型阈值监控，严格闭环联动 Meta-Regime。",
        ),
        risk_archetype="equity_offensive",
        style_profile="right_side_high_beta",
        hold_buffer_mult=4.5,
        trailing_stop_pct=0.15,
        hard_stop_pct=0.10,
    ),
    CandidateFrameworkSpec(
        framework_id="fw_26_lgbm_rightside_alpha_high_beta",
        name="V3 LightGBM 滚动多因子右侧高弹性主升浪框架",
        school="机器学习右侧高弹性",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=35,
        cost_bps_one_way=12.5,
        max_allowed_turnover=24.0,
        parameter_trials=5,
        is_control_pitfall=False,
        kill_switch_mode="right_side_only",
        allowed_regimes=("bull_main_wave", "rebound_rotation", "bull"),
        max_fan_speed=94.0,
        max_bubble_temp=85.0,
        min_breadth=0.22,
        manual=FourDimManual(
            tailwind_soil="全市场截面分化期：严格动态 embargo + 样本内选特征的原生 LightGBM 滚动多因子合成（OOS RankIC ~0.08）。",
            kill_switch_rule="仅在右侧主升浪/结构反弹期释放高弹性多头，箱体磨底/熊市/泡沫顶强制停泊真实债金避险盾。",
            persona_and_execution="主账户量化 Alpha 底座；4.5x 滞回持股缓冲大幅压降周频换手成本，持股 35 只严控尾部风险。",
            decay_monitor="滚动 OOS 夏普与回撤按权益进攻阈值实时闭环监控。",
        ),
        risk_archetype="equity_offensive",
        style_profile="right_side_high_beta",
        hold_buffer_mult=4.5,
        trailing_stop_pct=None,
        hard_stop_pct=None,
    ),
    CandidateFrameworkSpec(
        framework_id="fw_27_high_beta_etf_sector_main_wave",
        name="V3 双创/科技主线高弹性 ETF 右侧主升浪框架",
        school="高弹性主线 ETF 右侧波段",
        universe_mode="etf_macro",
        rebalance_days=5,
        top_n=2,
        cost_bps_one_way=3.5,
        max_allowed_turnover=18.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="bear_or_bubble",
        allowed_regimes=("bull_main_wave", "rebound_rotation", "range_chop", "bull", "range"),
        max_fan_speed=92.0,
        max_bubble_temp=86.0,
        min_breadth=0.25,
        manual=FourDimManual(
            tailwind_soil="牛市主升浪与结构主线反弹期：在双创/半导体/通信/新能车/券商/中证1000/红利/煤炭高弹性 ETF 中精选站稳均线 Top-2 领涨主线。",
            kill_switch_rule="所选 ETF 跌破 MA20/MA60 或土壤转熊市/泡沫顶，立即无缝切入真实 bond_daily_raw 国债+黄金避险盾。",
            persona_and_execution="零印花税、极低滑点、带滞回持股缓冲防频繁切换；主账户高弹性抓主线核心武器。",
            decay_monitor="权益进攻型阈值闭环监控，回撤天然受均线与债金盾双层保护。",
        ),
        risk_archetype="equity_offensive",
        style_profile="right_side_high_beta",
    ),
    CandidateFrameworkSpec(
        framework_id="fw_28_smart_money_margin_breakout",
        name="V3 聪明钱量价 + 流动性溢价右侧主升浪框架",
        school="聪明钱资金筹码右侧",
        universe_mode="stock_panel",
        rebalance_days=5,
        top_n=30,
        cost_bps_one_way=12.5,
        max_allowed_turnover=22.0,
        parameter_trials=4,
        is_control_pitfall=False,
        kill_switch_mode="right_side_only",
        allowed_regimes=("bull_main_wave", "rebound_rotation", "bull"),
        max_fan_speed=92.0,
        max_bubble_temp=85.0,
        min_breadth=0.22,
        manual=FourDimManual(
            tailwind_soil="融合 Amihud 流动性溢价、聪明钱换手加权反转、日内洗盘反转与量价背离，在右侧主升浪/反弹期释放高弹性超额。",
            kill_switch_rule="仅右侧土壤激活，箱体磨底/熊市主跌/泡沫顶强制停泊真实债金避险盾。",
            persona_and_execution="与纯基本面/ETF 框架低相关互补，4.5x 滞回持股缓冲控换手。",
            decay_monitor="权益进攻型阈值闭环监控。",
        ),
        risk_archetype="equity_offensive",
        style_profile="right_side_high_beta",
        hold_buffer_mult=4.5,
        trailing_stop_pct=None,
        hard_stop_pct=None,
    ),
)

ALL_CANDIDATE_FRAMEWORKS_V3: tuple[CandidateFrameworkSpec, ...] = (
    CANDIDATE_FRAMEWORKS + RIGHT_SIDE_HIGH_BETA_FRAMEWORKS
)

FRAMEWORK_SPEC_BY_ID: dict[str, CandidateFrameworkSpec] = {
    f.framework_id: f for f in ALL_CANDIDATE_FRAMEWORKS_V3
}


@dataclass
class FrameworkEvaluation:
    framework_id: str
    name: str
    school: str
    universe_mode: str
    is_control_pitfall: bool
    selected_evergreen: bool
    selection_reason: str
    quant_audit_passed: bool
    quant_audit_failed_rules: dict[str, str]
    with_kill_switch: dict[str, Any]
    always_invested: dict[str, Any]
    is_metrics: dict[str, Any]
    oos_metrics: dict[str, Any]
    kill_switch_ablation: dict[str, Any]
    cash_period_ratio_pct: float
    cash_shading_windows: list[dict[str, str]]
    annual_turnover: float
    max_corr_with_selected: float
    four_dim_manual: dict[str, str]
    nav_series_sample: list[dict[str, Any]] = field(default_factory=list)
    risk_archetype: str = "equity_offensive"
    style_profile: str = "balanced_core"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _should_kill_switch(
    spec: CandidateFrameworkSpec,
    *,
    regime: str,
    bubble: float,
    fan: float,
) -> bool:
    mode = spec.kill_switch_mode
    if mode in {"none_shield", "always_on_control"}:
        return False
    canon = normalize_regime_5state(regime)
    defensive = is_defensive_regime(canon, bubble)
    if mode == "bubble_only":
        return bubble >= spec.max_bubble_temp or canon == "bubble_overheat"
    if mode == "non_panic_sleep":
        return bubble > spec.max_bubble_temp or canon in {"bull_main_wave", "bubble_overheat"}
    if mode == "right_side_only":
        return (canon not in {"bull_main_wave", "rebound_rotation"}) or (
            bubble >= spec.max_bubble_temp
        )
    if mode == "bear_or_fan":
        return defensive or (fan >= spec.max_fan_speed) or (bubble >= spec.max_bubble_temp)
    # Default: bear_or_bubble
    return defensive or (bubble >= spec.max_bubble_temp)


def _score_stock_cross_section(sub: pd.DataFrame, framework_id: str) -> np.ndarray:
    """Compute strictly PIT cross-sectional selection score for each stock-panel candidate."""

    def _z(col: str, sign: float = 1.0) -> np.ndarray:
        if col not in sub.columns:
            return np.zeros(len(sub), dtype=np.float64)
        arr = _winsorize_mad(sub[col].to_numpy(dtype=np.float64) * sign)
        return np.where(np.isfinite(arr), arr, 0.0)

    if framework_id == "fw_01_deep_value_low_vol_dividend":
        return (
            0.35 * _z("ep_ttm_pit", 1.0)
            + 0.25 * _z("bp_mrq_pit", 1.0)
            + 0.25 * _z("low_vol_20d", -1.0)
            + 0.15 * _z("roe_pit_quality", 1.0)
        )
    if framework_id == "fw_02_extreme_panic_ice_contrarian":
        return (
            0.40 * _z("rev_20d_reversal", -1.0)
            + 0.30 * _z("roe_pit_quality", 1.0)
            + 0.30 * _z("ep_ttm_pit", 1.0)
        )
    if framework_id == "fw_03_seven_dim_resonance_trend":
        return (
            0.25 * _z("roe_pit_quality", 1.0)
            + 0.20 * _z("earnings_growth_pit", 1.0)
            + 0.20 * _z("turnover_stability_20d", -1.0)
            + 0.20 * _z("price_vol_corr_20d", -1.0)
            + 0.15 * _z("low_vol_20d", -1.0)
        )
    if framework_id == "fw_04_institutional_quality_trend":
        return (
            0.35 * _z("roe_pit_quality", 1.0)
            + 0.25 * _z("log_amount20", 1.0)
            + 0.20 * _z("low_vol_20d", -1.0)
            + 0.20 * _z("ep_ttm_pit", 1.0)
        )
    if framework_id == "fw_05_earnings_expectation_gap":
        return (
            0.40 * _z("earnings_growth_pit", 1.0)
            + 0.25 * _z("roe_pit_quality", 1.0)
            + 0.20 * _z("turnover_stability_20d", -1.0)
            + 0.15 * _z("ep_ttm_pit", 1.0)
        )
    if framework_id == "fw_06_turnaround_chip_clearing":
        return (
            0.30 * _z("bp_mrq_pit", 1.0)
            + 0.30 * _z("rev_20d_reversal", -1.0)
            + 0.20 * _z("turnover_stability_20d", -1.0)
            + 0.20 * _z("holder_concentration_pit", -1.0)
        )
    if framework_id == "fw_08_sentiment_ice_leader_rebound":
        return (
            0.45 * _z("rev_20d_reversal", -1.0)
            + 0.35 * _z("price_vol_corr_20d", -1.0)
            + 0.20 * _z("turnover_stability_20d", -1.0)
        )
    if framework_id == "fw_10_event_driven_earnings_surge":
        return (
            0.35 * _z("earnings_growth_pit", 1.0)
            + 0.30 * _z("ep_ttm_pit", 1.0)
            + 0.20 * _z("price_vol_corr_20d", -1.0)
            + 0.15 * _z("holder_concentration_pit", -1.0)
        )
    if framework_id == "fw_11_holder_concentration_inst":
        return (
            0.45 * _z("holder_concentration_pit", -1.0)
            + 0.30 * _z("roe_pit_quality", 1.0)
            + 0.25 * _z("low_vol_20d", -1.0)
        )
    if framework_id == "fw_12_small_cap_low_vol_reversion":
        return (
            0.35 * _z("amihud_illiq_20d", 1.0)
            + 0.30 * _z("low_vol_20d", -1.0)
            + 0.35 * _z("rev_20d_reversal", -1.0)
        )
    if framework_id == "fw_14_vcp_platform_breakout":
        return (
            0.35 * _z("low_vol_20d", -1.0)
            + 0.30 * _z("turnover_stability_20d", -1.0)
            + 0.20 * _z("mom_60_skip20", 1.0)
            + 0.15 * _z("roe_pit_quality", 1.0)
        )
    if framework_id == "fw_15_boll_squeeze_expansion":
        return (
            0.40 * _z("low_vol_20d", -1.0)
            + 0.35 * _z("price_vol_corr_20d", -1.0)
            + 0.25 * _z("ep_ttm_pit", 1.0)
        )
    if framework_id == "fw_17_multifactor_ridge_cross_section":
        return (
            0.20 * _z("ep_ttm_pit", 1.0)
            + 0.18 * _z("roe_pit_quality", 1.0)
            + 0.18 * _z("low_vol_20d", -1.0)
            + 0.16 * _z("rev_20d_reversal", -1.0)
            + 0.14 * _z("turnover_stability_20d", -1.0)
            + 0.14 * _z("price_vol_corr_20d", -1.0)
        )
    if framework_id == "fw_18_multifactor_tree_cross_section":
        # Non-linear interaction proxy matching shallow GBDT decision thresholds
        low_to = (_z("turnover_stability_20d", -1.0) > 0.0).astype(np.float64)
        good_q = (_z("roe_pit_quality", 1.0) > 0.0).astype(np.float64)
        low_v = (_z("low_vol_20d", -1.0) > 0.0).astype(np.float64)
        val_pos = (_z("ep_ttm_pit", 1.0) > 0.0).astype(np.float64)
        return (
            0.35 * (low_to * low_v)
            + 0.30 * (good_q * val_pos)
            + 0.20 * _z("rev_20d_reversal", -1.0)
            + 0.15 * _z("price_vol_corr_20d", -1.0)
        )
    if framework_id == "fw_19_fcf_high_dividend_shield":
        return (
            0.40 * _z("low_vol_20d", -1.0)
            + 0.35 * _z("ep_ttm_pit", 1.0)
            + 0.25 * _z("roe_pit_quality", 1.0)
        )
    if framework_id == "fw_23_rightside_vcp_breakout_high_beta":
        # Right-side VCP + liquidity premium + quality-value anchor + trend alignment
        return (
            0.25 * _z("amihud_illiq_60d", 1.0)
            + 0.20 * _z("roe_x_growth_pit", 1.0)
            + 0.20 * _z("ep_ttm_pit", 1.0)
            + 0.15 * _z("vcp_range_contraction", -1.0)
            + 0.10 * _z("ma_align_20_60", 1.0)
            + 0.10 * _z("price_vol_corr_20d", -1.0)
        )
    if framework_id == "fw_24_mainline_industry_leader_momentum":
        # Mainline SW1 60d trend + fundamental growth + low-crowding intraday pullback entry
        return (
            0.24 * _z("sw1_rel_mom_60d", 1.0)
            + 0.22 * _z("earnings_growth_pit", 1.0)
            + 0.22 * _z("amihud_illiq_60d", 1.0)
            + 0.18 * _z("intraday_rev_20d", -1.0)
            + 0.14 * _z("price_vol_corr_20d", -1.0)
        )
    if framework_id == "fw_25_earnings_catalyst_rightside_drift":
        # Strictly PIT earnings growth + acceleration + gross-margin expansion + value-quality anchor
        return (
            0.25 * _z("earnings_growth_pit", 1.0)
            + 0.22 * _z("roe_x_growth_pit", 1.0)
            + 0.20 * _z("quality_growth_value_anchor", 1.0)
            + 0.18 * _z("gp_margin_delta_pit", 1.0)
            + 0.15 * _z("growth_delta_pit", 1.0)
        )
    if framework_id == "fw_26_lgbm_rightside_alpha_high_beta":
        # Strictly causal rolling LightGBM OOS prediction stabilized with low-turnover quality-liquidity anchor
        if "lgbm_oos_score" in sub.columns and sub["lgbm_oos_score"].notna().sum() >= 10:
            return (
                0.65 * _z("lgbm_oos_score", 1.0)
                + 0.20 * _z("amihud_illiq_60d", 1.0)
                + 0.15 * _z("roe_x_growth_pit", 1.0)
            )
        return (
            0.25 * _z("amihud_illiq_60d", 1.0)
            + 0.22 * _z("intraday_rev_20d", -1.0)
            + 0.20 * _z("roe_x_growth_pit", 1.0)
            + 0.18 * _z("smart_money_ret_to_20d", -1.0)
            + 0.15 * _z("price_vol_corr_20d", -1.0)
        )
    if framework_id == "fw_28_smart_money_margin_breakout":
        # Smart-money turnover-weighted reversal + illiquidity premium + intraday-overnight + price-vol divergence
        return (
            0.30 * _z("amihud_illiq_60d", 1.0)
            + 0.24 * _z("intraday_rev_20d", -1.0)
            + 0.20 * _z("smart_money_ret_to_20d", -1.0)
            + 0.14 * _z("price_vol_corr_20d", -1.0)
            + 0.12 * _z("inst_holder_ratio_pit", 1.0)
        )
    # fw_22_naive_micro_speculation_control
    return 0.65 * _z("high_turnover_chase_pitfall", 1.0) + 0.35 * _z("low_vol_20d", 1.0)


def _build_bond_gold_shield_series(
    etf_px: pd.DataFrame,
    bond_px: pd.DataFrame,
    yield_10y: pd.Series,
    horizon_days: int = 5,
) -> dict[str, float]:
    """Compute strictly causal T+1 forward return of the real bond+gold crisis shield for Kill-Switch parking."""
    # Combine real bond_daily_raw ETFs with index_daily_bars ETFs (bond_daily_raw takes priority)
    px = etf_px.copy() if not etf_px.empty else pd.DataFrame()
    if not bond_px.empty:
        for col in bond_px.columns:
            px[col] = bond_px[col] if col not in px.columns else bond_px[col].combine_first(px[col])
    if px.empty:
        return {}
    px = px.sort_index().ffill()
    needed = [c for c in ("511010.SH", "511260.SH", "518880.SH") if c in px.columns]
    if not needed:
        return {}
    sub = px[needed]
    ma60 = sub.rolling(60, min_periods=20).mean()
    fwd = sub.shift(-(horizon_days + 1)) / sub.shift(-1) - 1.0
    y10 = (
        yield_10y.reindex(sub.index).ffill()
        if not yield_10y.empty
        else pd.Series(np.nan, index=sub.index)
    )
    y10_ma60 = y10.rolling(60, min_periods=20).mean()
    rf_period = 0.022 / max(242.0 / max(horizon_days, 1), 1.0)

    out: dict[str, float] = {}
    for i in range(20, len(sub) - horizon_days - 1):
        dt = str(sub.index[i])
        r_row = fwd.iloc[i]
        gold_ok = (
            "518880.SH" in needed
            and pd.notna(sub.iloc[i]["518880.SH"])
            and pd.notna(ma60.iloc[i]["518880.SH"])
            and float(sub.iloc[i]["518880.SH"]) > float(ma60.iloc[i]["518880.SH"])
            and pd.notna(r_row.get("518880.SH"))
        )
        # Duration switch: falling 10Y yield -> prefer 10Y bond ETF 511260.SH when available
        rates_falling = bool(
            pd.notna(y10.iloc[i])
            and pd.notna(y10_ma60.iloc[i])
            and float(y10.iloc[i]) < float(y10_ma60.iloc[i])
        )
        bond_sym = (
            "511260.SH"
            if (rates_falling and "511260.SH" in needed and pd.notna(r_row.get("511260.SH")))
            else (
                "511010.SH" if "511010.SH" in needed and pd.notna(r_row.get("511010.SH")) else None
            )
        )
        w_gold = 0.35 if gold_ok else 0.05
        w_bond = 0.60 if bond_sym else 0.0
        w_cash = max(0.0, 1.0 - w_gold - w_bond)
        r_gold = (
            float(r_row["518880.SH"])
            if ("518880.SH" in needed and pd.notna(r_row.get("518880.SH")))
            else rf_period
        )
        r_bond = float(r_row[bond_sym]) if bond_sym else rf_period
        val = w_gold * r_gold + w_bond * r_bond + w_cash * rf_period
        if np.isfinite(val):
            out[dt] = float(np.clip(val, -0.15, 0.15))
    return out


def _simulate_stock_panel_candidate(
    spec: CandidateFrameworkSpec,
    panel: pd.DataFrame,
    *,
    horizon_days: int = 5,
    oos_split_date: str = "2022-01-01",
    shield_ret_by_date: dict[str, float] | None = None,
) -> tuple[FrameworkEvaluation, pd.Series]:
    """Run strictly PIT backtest for a stock-panel framework with Kill-Switch ablation, holding buffer & trailing stop."""
    clean = panel
    if "is_vetoed" in clean.columns and not spec.is_control_pitfall:
        clean = clean[clean["is_vetoed"].fillna(0).astype(int) == 0]

    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    rf_period = 0.022 / periods_per_year
    cost_rate = spec.cost_bps_one_way / 10000.0
    shield_map = shield_ret_by_date or {}
    use_buffer = (not spec.is_control_pitfall) and spec.hold_buffer_mult > 1.0

    dates: list[str] = []
    rets_ks: list[float] = []
    rets_ai: list[float] = []
    cash_flags: list[bool] = []
    turnovers: list[float] = []
    prev_picks_ai: set[str] = set()
    prev_picks_ks: set[str] = set()
    # Strictly causal per-stock cum_nav & peak_nav updated AFTER each holding period finishes
    pos_nav_ks: dict[str, float] = {}
    pos_peak_ks: dict[str, float] = {}

    for dt, grp in clean.groupby("trade_date", sort=True):
        fwd = grp["fwd_ret"].to_numpy(dtype=np.float64)
        valid = np.isfinite(fwd)
        if int(valid.sum()) < max(10, spec.top_n):
            continue
        sub = grp.loc[valid]
        rv = np.clip(fwd[valid], -0.55, 1.20)
        scores = _score_stock_cross_section(sub, spec.framework_id)
        k = min(spec.top_n, len(scores))
        order = np.argsort(scores)[::-1]
        syms = sub["symbol"].astype(str).to_numpy()
        sym_to_idx = {str(syms[idx]): idx for idx in range(len(syms))}

        def _select_with_buffer(
            prev_set: set[str],
            stopped_out: set[str],
            *,
            _order: np.ndarray = order,
            _syms: np.ndarray = syms,
            _sym_to_idx: dict[str, int] = sym_to_idx,
            _k: int = k,
        ) -> tuple[np.ndarray, set[str]]:
            if not use_buffer or not prev_set:
                top_i = _order[:_k]
                return top_i, set(_syms[top_i].tolist())
            buf_n = min(len(_order), round(_k * spec.hold_buffer_mult))
            buf_syms = set(_syms[_order[:buf_n]].tolist())
            kept = [
                s for s in prev_set if s in buf_syms and s in _sym_to_idx and s not in stopped_out
            ][:_k]
            chosen = list(kept)
            chosen_set = set(chosen)
            for idx in _order:
                if len(chosen) >= _k:
                    break
                s_c = str(_syms[idx])
                if s_c not in chosen_set and s_c not in stopped_out:
                    chosen.append(s_c)
                    chosen_set.add(s_c)
            if len(chosen) < _k:
                for idx in _order:
                    if len(chosen) >= _k:
                        break
                    s_c = str(_syms[idx])
                    if s_c not in chosen_set:
                        chosen.append(s_c)
                        chosen_set.add(s_c)
            return np.array([_sym_to_idx[s] for s in chosen], dtype=int), chosen_set

        # Causal stop-loss check using ONLY returns realized strictly BEFORE date `dt`
        stopped_ks: set[str] = set()
        if spec.hard_stop_pct is not None or spec.trailing_stop_pct is not None:
            for s_held in prev_picks_ks:
                cur_n = pos_nav_ks.get(s_held, 1.0)
                pk_n = pos_peak_ks.get(s_held, 1.0)
                hit_hard = spec.hard_stop_pct is not None and (cur_n - 1.0 <= -spec.hard_stop_pct)
                hit_trail = (
                    spec.trailing_stop_pct is not None
                    and pk_n > 1.0
                    and (cur_n / pk_n - 1.0 <= -spec.trailing_stop_pct)
                )
                if hit_hard or hit_trail:
                    stopped_ks.add(s_held)

        top_idx_ai, picks_ai = _select_with_buffer(prev_picks_ai, set())
        top_idx_ks, picks_ks = _select_with_buffer(prev_picks_ks, stopped_ks)

        # Independent turnover accounting for Always-Invested vs Kill-Switch portfolios
        if prev_picks_ai:
            to_ai = 1.0 - (len(prev_picks_ai & picks_ai) / max(len(picks_ai), 1))
            fee_ai = 2.0 * to_ai * cost_rate
        else:
            fee_ai = 1.0 * cost_rate
        prev_picks_ai = picks_ai

        reg = str(sub["regime_label"].iloc[0]) if "regime_label" in sub.columns else "range_chop"
        bub = (
            float(sub["bubble_temp_score"].iloc[0])
            if "bubble_temp_score" in sub.columns and pd.notna(sub["bubble_temp_score"].iloc[0])
            else 50.0
        )
        fan = (
            float(sub["fan_rotation_speed"].iloc[0])
            if "fan_rotation_speed" in sub.columns and pd.notna(sub["fan_rotation_speed"].iloc[0])
            else 50.0
        )
        kill = _should_kill_switch(spec, regime=reg, bubble=bub, fan=fan)

        r_ai = float(np.mean(rv[top_idx_ai])) - fee_ai
        dt_str = str(dt)
        shield_r = shield_map.get(dt_str, rf_period)

        if kill:
            exit_to = 1.0 if prev_picks_ks else 0.0
            r_ks = shield_r - exit_to * cost_rate
            turnovers.append(exit_to * 0.5)
            prev_picks_ks = set()
            pos_nav_ks.clear()
            pos_peak_ks.clear()
        else:
            if prev_picks_ks:
                to_ks = 1.0 - (len(prev_picks_ks & picks_ks) / max(len(picks_ks), 1))
                fee_ks = 2.0 * to_ks * cost_rate
                turnovers.append(to_ks)
            else:
                fee_ks = 1.0 * cost_rate
                turnovers.append(0.5)
            r_ks = float(np.mean(rv[top_idx_ks])) - fee_ks
            # Update causal holding NAV trackers AFTER period return is observed (used on NEXT period)
            next_nav: dict[str, float] = {}
            next_peak: dict[str, float] = {}
            for idx_p in top_idx_ks:
                s_p = str(syms[idx_p])
                prev_n = pos_nav_ks.get(s_p, 1.0)
                new_n = prev_n * (1.0 + float(rv[idx_p]))
                next_nav[s_p] = new_n
                next_peak[s_p] = max(pos_peak_ks.get(s_p, 1.0), new_n)
            pos_nav_ks = next_nav
            pos_peak_ks = next_peak
            prev_picks_ks = picks_ks

        dates.append(dt_str)
        rets_ai.append(r_ai)
        rets_ks.append(r_ks)
        cash_flags.append(kill)

    return _package_framework_eval(
        spec=spec,
        dates=dates,
        rets_ks=rets_ks,
        rets_ai=rets_ai,
        cash_flags=cash_flags,
        turnovers=turnovers,
        horizon_days=horizon_days,
        oos_split_date=oos_split_date,
    )


def _simulate_etf_or_sw1_candidate(
    spec: CandidateFrameworkSpec,
    *,
    etf_px: pd.DataFrame,
    sw_px: pd.DataFrame,
    reg_df: pd.DataFrame,
    bond_px: pd.DataFrame | None = None,
    yield_10y: pd.Series | None = None,
    shield_ret_by_date: dict[str, float] | None = None,
    horizon_days: int = 5,
    oos_split_date: str = "2022-01-01",
) -> tuple[FrameworkEvaluation, pd.Series]:
    """Run strictly PIT weekly backtest for macro ETF, high-beta sector ETF, or SW1 rotation candidates."""
    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    rf_period = 0.022 / periods_per_year
    cost_rate = spec.cost_bps_one_way / 10000.0
    shield_map = shield_ret_by_date or {}

    dates: list[str] = []
    rets_ks: list[float] = []
    rets_ai: list[float] = []
    cash_flags: list[bool] = []
    turnovers: list[float] = []

    if spec.universe_mode == "etf_macro":
        # Merge real bond_daily_raw ETF prices (511010/511260/518880/511380) with etf_px
        merged_px = etf_px.copy() if not etf_px.empty else pd.DataFrame()
        if bond_px is not None and not bond_px.empty:
            for bc in bond_px.columns:
                merged_px[bc] = (
                    bond_px[bc]
                    if bc not in merged_px.columns
                    else bond_px[bc].combine_first(merged_px[bc])
                )
        if spec.framework_id == "fw_27_high_beta_etf_sector_main_wave":
            high_beta_pool = (
                "159915.SZ",
                "588000.SH",
                "512480.SH",
                "515880.SH",
                "515030.SH",
                "512880.SH",
                "512100.SH",
                "510500.SH",
                "515220.SH",
                "512800.SH",
                "510880.SH",
                "510300.SH",
            )
            shield_pool = ("511010.SH", "511260.SH", "518880.SH")
            cols = [c for c in (*high_beta_pool, *shield_pool) if c in merged_px.columns]
            if len(cols) < 3:
                return _package_framework_eval(
                    spec, [], [], [], [], [], horizon_days, oos_split_date
                )
            # Do NOT drop early rows before newer sector ETFs (e.g. 588000.SH launched 2020) existed!
            px = merged_px[cols].sort_index()
            core_anchor = "159915.SZ" if "159915.SZ" in cols else cols[0]
            px = px.loc[px[core_anchor].notna()]
            if len(px) < 80:
                return _package_framework_eval(
                    spec, [], [], [], [], [], horizon_days, oos_split_date
                )
            ma20 = px.rolling(20, min_periods=15).mean()
            ma60 = px.rolling(60, min_periods=30).mean()
            mom20 = px.pct_change(20, fill_method=None)
            mom60 = px.pct_change(60, fill_method=None)
            vol20 = px.pct_change(fill_method=None).rolling(20, min_periods=15).std()
            fwd_px = px.shift(-(horizon_days + 1)) / px.shift(-1) - 1.0
            reg_a = reg_df.reindex(px.index).ffill()
            y10 = (
                yield_10y.reindex(px.index).ffill()
                if yield_10y is not None and not yield_10y.empty
                else pd.Series(np.nan, index=px.index)
            )
            y10_ma60 = y10.rolling(60, min_periods=20).mean()
            prev_w = np.zeros(len(cols), dtype=np.float64)
            eq_syms = [c for c in high_beta_pool if c in cols]

            for i in range(65, len(px) - horizon_days - 1, horizon_days):
                dt = str(px.index[i])
                reg = (
                    str(reg_a.iloc[i]["regime_label"])
                    if "regime_label" in reg_a.columns and pd.notna(reg_a.iloc[i]["regime_label"])
                    else "range_chop"
                )
                bub = (
                    float(reg_a.iloc[i]["bubble_temp_score"])
                    if "bubble_temp_score" in reg_a.columns
                    and pd.notna(reg_a.iloc[i]["bubble_temp_score"])
                    else 50.0
                )
                fan = (
                    float(reg_a.iloc[i]["fan_rotation_speed"])
                    if "fan_rotation_speed" in reg_a.columns
                    and pd.notna(reg_a.iloc[i]["fan_rotation_speed"])
                    else 50.0
                )
                r_vec = fwd_px.iloc[i].fillna(0.0).to_numpy(dtype=np.float64)

                # Always-invested equal-weight high-beta ETFs benchmark (only currently listed ETFs)
                avail_eq = [
                    s for s in eq_syms if pd.notna(px.iloc[i][s]) and pd.notna(fwd_px.iloc[i][s])
                ]
                w_ai = np.zeros(len(cols), dtype=np.float64)
                if avail_eq:
                    for s in avail_eq:
                        w_ai[cols.index(s)] = 1.0 / len(avail_eq)

                # Right-side qualified ETFs: strictly above MA20 & MA60 with positive 20d momentum
                scored: list[tuple[str, float]] = []
                for s in avail_eq:
                    p_i = float(px.iloc[i][s])
                    m20_i = ma20.iloc[i][s]
                    m60_i = ma60.iloc[i][s]
                    r20_i = mom20.iloc[i][s]
                    r60_i = mom60.iloc[i][s]
                    v20_i = vol20.iloc[i][s]
                    if (
                        pd.notna(m20_i)
                        and pd.notna(m60_i)
                        and pd.notna(r20_i)
                        and p_i > float(m20_i)
                        and p_i > float(m60_i)
                    ):
                        vol_eff = max(float(v20_i) if pd.notna(v20_i) else 0.02, 0.008)
                        r60_v = float(r60_i) if pd.notna(r60_i) else float(r20_i)
                        sc = (0.55 * float(r20_i) + 0.45 * r60_v) / vol_eff
                        if sc > 0:
                            scored.append((s, sc))
                scored.sort(key=lambda x: x[1], reverse=True)

                kill = _should_kill_switch(spec, regime=reg, bubble=bub, fan=fan) or (
                    len(scored) == 0
                )
                w_ks = np.zeros(len(cols), dtype=np.float64)
                gold_up = (
                    "518880.SH" in cols
                    and pd.notna(px.iloc[i]["518880.SH"])
                    and pd.notna(ma60.iloc[i]["518880.SH"])
                    and float(px.iloc[i]["518880.SH"]) > float(ma60.iloc[i]["518880.SH"])
                )
                rates_falling = bool(
                    pd.notna(y10.iloc[i])
                    and pd.notna(y10_ma60.iloc[i])
                    and float(y10.iloc[i]) < float(y10_ma60.iloc[i])
                )
                bond_sym = (
                    "511260.SH"
                    if (rates_falling and "511260.SH" in cols and pd.notna(px.iloc[i]["511260.SH"]))
                    else (
                        "511010.SH"
                        if "511010.SH" in cols and pd.notna(px.iloc[i]["511010.SH"])
                        else None
                    )
                )

                if kill:
                    if gold_up:
                        w_ks[cols.index("518880.SH")] = 0.35
                    if bond_sym is not None:
                        w_ks[cols.index(bond_sym)] = 0.60
                else:
                    # Hysteresis holding buffer on sector ETFs: keep prior held ETF if still top-4 & qualified
                    prev_held_eq = [s for s in eq_syms if prev_w[cols.index(s)] > 0.15]
                    top4_syms = {s for s, _ in scored[:4]}
                    kept = [s for s in prev_held_eq if s in top4_syms][: spec.top_n]
                    pick_syms = list(kept)
                    for s, _ in scored:
                        if len(pick_syms) >= spec.top_n:
                            break
                        if s not in pick_syms:
                            pick_syms.append(s)
                    canon_reg = normalize_regime_5state(reg)
                    eq_budget = (
                        0.95
                        if canon_reg == "bull_main_wave"
                        else (0.85 if canon_reg == "rebound_rotation" else 0.70)
                    )
                    per_w = eq_budget / len(pick_syms)
                    for s in pick_syms:
                        w_ks[cols.index(s)] = per_w
                    rem = max(0.0, 1.0 - eq_budget)
                    if gold_up and rem > 0.01:
                        w_ks[cols.index("518880.SH")] += rem * 0.5
                        if bond_sym is not None:
                            w_ks[cols.index(bond_sym)] += rem * 0.5
                    elif bond_sym is not None and rem > 0.01:
                        w_ks[cols.index(bond_sym)] += rem

                to = float(np.abs(w_ks - prev_w).sum()) * 0.5
                prev_w = w_ks.copy()
                cash_w_ks = max(0.0, 1.0 - float(w_ks.sum()))
                cash_w_ai = max(0.0, 1.0 - float(w_ai.sum()))
                r_ks = float(np.dot(w_ks, r_vec)) + cash_w_ks * rf_period - 2.0 * to * cost_rate
                r_ai = float(np.dot(w_ai, r_vec)) + cash_w_ai * rf_period - 0.05 * cost_rate
                dates.append(dt)
                rets_ks.append(r_ks)
                rets_ai.append(r_ai)
                cash_flags.append(kill)
                turnovers.append(to)
            return _package_framework_eval(
                spec, dates, rets_ks, rets_ai, cash_flags, turnovers, horizon_days, oos_split_date
            )

        cols = [
            c
            for c in ("510300.SH", "159915.SZ", "510880.SH", "511010.SH", "511260.SH", "518880.SH")
            if c in merged_px.columns
        ]
        if len(cols) < 2:
            return _package_framework_eval(spec, [], [], [], [], [], horizon_days, oos_split_date)
        core_cols = [
            c
            for c in ("510300.SH", "159915.SZ", "510880.SH", "511010.SH", "518880.SH")
            if c in cols
        ]
        px = merged_px[cols].sort_index()
        px = px.dropna(subset=core_cols) if core_cols else px.dropna()
        if len(px) < 80:
            return _package_framework_eval(spec, [], [], [], [], [], horizon_days, oos_split_date)
        ma60 = px.rolling(60, min_periods=20).mean()
        # Strict T+1 execution: signal observed at close(t) enters at t+1 and exits at t+horizon+1
        fwd_px = px.shift(-(horizon_days + 1)) / px.shift(-1) - 1.0
        reg_a = reg_df.reindex(px.index).ffill()
        y10 = (
            yield_10y.reindex(px.index).ffill()
            if yield_10y is not None and not yield_10y.empty
            else pd.Series(np.nan, index=px.index)
        )
        y10_ma60 = y10.rolling(60, min_periods=20).mean()
        prev_w = np.zeros(len(cols), dtype=np.float64)

        for i in range(65, len(px) - horizon_days - 1, horizon_days):
            dt = str(px.index[i])
            reg = (
                str(reg_a.iloc[i]["regime_label"])
                if "regime_label" in reg_a.columns and pd.notna(reg_a.iloc[i]["regime_label"])
                else "range_chop"
            )
            legacy_reg = regime_to_legacy_3state(reg)
            bub = (
                float(reg_a.iloc[i]["bubble_temp_score"])
                if "bubble_temp_score" in reg_a.columns
                and pd.notna(reg_a.iloc[i]["bubble_temp_score"])
                else 50.0
            )
            fan = (
                float(reg_a.iloc[i]["fan_rotation_speed"])
                if "fan_rotation_speed" in reg_a.columns
                and pd.notna(reg_a.iloc[i]["fan_rotation_speed"])
                else 50.0
            )
            r_vec = fwd_px.iloc[i].fillna(0.0).to_numpy(dtype=np.float64)
            gold_up = ("518880.SH" in cols) and bool(
                px.iloc[i]["518880.SH"] > ma60.iloc[i]["518880.SH"]
            )
            cyb_up = ("159915.SZ" in cols) and bool(
                px.iloc[i]["159915.SZ"] > ma60.iloc[i]["159915.SZ"]
            )
            div_up = ("510880.SH" in cols) and bool(
                px.iloc[i]["510880.SH"] > ma60.iloc[i]["510880.SH"]
            )
            rates_falling = bool(
                pd.notna(y10.iloc[i])
                and pd.notna(y10_ma60.iloc[i])
                and float(y10.iloc[i]) < float(y10_ma60.iloc[i])
            )
            pref_bond = (
                "511260.SH"
                if (
                    rates_falling
                    and "511260.SH" in cols
                    and pd.notna(px.iloc[i]["511260.SH"])
                    and pd.notna(fwd_px.iloc[i]["511260.SH"])
                )
                else "511010.SH"
            )

            w_ai = np.zeros(len(cols), dtype=np.float64)
            w_ks = np.zeros(len(cols), dtype=np.float64)
            kill = False

            def _set(w: np.ndarray, sym: str, val: float) -> None:
                if sym in cols:
                    w[cols.index(sym)] = val

            if spec.framework_id == "fw_09_macro_all_weather_parity":
                _set(w_ai, "510300.SH", 0.50)
                _set(w_ai, "511010.SH", 0.35)
                _set(w_ai, "518880.SH", 0.15)
                if legacy_reg == "bull" and bub < 85:
                    _set(w_ks, "510300.SH", 0.25)
                    _set(w_ks, "159915.SZ", 0.20 if cyb_up else 0.05)
                    _set(w_ks, "510880.SH", 0.20 if div_up else 0.10)
                    _set(w_ks, "518880.SH", 0.18 if gold_up else 0.08)
                    _set(w_ks, pref_bond, max(0.0, 1.0 - w_ks.sum()))
                elif legacy_reg == "range":
                    _set(w_ks, "510880.SH", 0.20 if div_up else 0.08)
                    _set(w_ks, "510300.SH", 0.12)
                    _set(w_ks, "518880.SH", 0.25 if gold_up else 0.10)
                    _set(w_ks, pref_bond, max(0.0, 0.95 - w_ks.sum()))
                else:
                    kill = True
                    _set(w_ks, "518880.SH", 0.28 if gold_up else 0.08)
                    _set(w_ks, pref_bond, 0.65)
            elif spec.framework_id == "fw_20_bond_gold_crisis_shield":
                # Real bond_daily_raw yield-curve duration switch + gold trend shield
                _set(w_ai, "518880.SH", 0.50)
                _set(w_ai, "511010.SH", 0.50)
                if gold_up:
                    _set(w_ks, "518880.SH", 0.35)
                    _set(w_ks, pref_bond, 0.62)
                else:
                    kill = True
                    _set(w_ks, "518880.SH", 0.05)
                    _set(w_ks, pref_bond, 0.75)
            else:  # fw_13_high_elasticity_growth_swing
                _set(w_ai, "159915.SZ", 0.70)
                _set(w_ai, "510300.SH", 0.30)
                kill = _should_kill_switch(spec, regime=reg, bubble=bub, fan=fan) or (not cyb_up)
                if kill:
                    _set(w_ks, pref_bond, 0.60)
                    _set(w_ks, "518880.SH", 0.25 if gold_up else 0.05)
                else:
                    _set(w_ks, "159915.SZ", 0.65)
                    _set(w_ks, "510300.SH", 0.20)
                    _set(w_ks, "518880.SH", 0.15 if gold_up else 0.0)

            to = float(np.abs(w_ks - prev_w).sum()) * 0.5
            prev_w = w_ks.copy()
            cash_w_ks = max(0.0, 1.0 - float(w_ks.sum()))
            cash_w_ai = max(0.0, 1.0 - float(w_ai.sum()))
            r_ks = float(np.dot(w_ks, r_vec)) + cash_w_ks * rf_period - 2.0 * to * cost_rate
            r_ai = float(np.dot(w_ai, r_vec)) + cash_w_ai * rf_period - 0.05 * cost_rate
            dates.append(dt)
            rets_ks.append(r_ks)
            rets_ai.append(r_ai)
            cash_flags.append(kill)
            turnovers.append(to)
    else:
        # SW1 industry rotation
        if sw_px.empty or len(sw_px) < 80:
            return _package_framework_eval(spec, [], [], [], [], [], horizon_days, oos_split_date)
        px = sw_px.dropna(axis=1, thresh=max(60, len(sw_px) // 2)).ffill()
        if px.shape[1] < 5:
            return _package_framework_eval(spec, [], [], [], [], [], horizon_days, oos_split_date)
        mom20 = px.pct_change(20)
        mom60 = px.pct_change(60)
        vol20 = px.pct_change().rolling(20).std()
        fwd_px = px.shift(-(horizon_days + 1)) / px.shift(-1) - 1.0
        reg_a = reg_df.reindex(px.index).ffill()
        prev_picks_ai: set[str] = set()
        prev_picks_ks: set[str] = set()
        cyc_cols = [
            c
            for c in px.columns
            if c
            in (
                "801050.SI",
                "801950.SI",
                "801960.SI",
                "801040.SI",
                "801030.SI",
                "801010.SI",
                "801170.SI",
                "801160.SI",
            )
        ]

        for i in range(65, len(px) - horizon_days - 1, horizon_days):
            dt = str(px.index[i])
            reg = (
                str(reg_a.iloc[i]["regime_label"])
                if "regime_label" in reg_a.columns and pd.notna(reg_a.iloc[i]["regime_label"])
                else "range_chop"
            )
            bub = (
                float(reg_a.iloc[i]["bubble_temp_score"])
                if "bubble_temp_score" in reg_a.columns
                and pd.notna(reg_a.iloc[i]["bubble_temp_score"])
                else 50.0
            )
            fan = (
                float(reg_a.iloc[i]["fan_rotation_speed"])
                if "fan_rotation_speed" in reg_a.columns
                and pd.notna(reg_a.iloc[i]["fan_rotation_speed"])
                else 50.0
            )
            f_row = fwd_px.iloc[i].dropna()
            if len(f_row) < 5:
                continue
            m20 = mom20.iloc[i].reindex(f_row.index).fillna(0.0)
            m60 = mom60.iloc[i].reindex(f_row.index).fillna(0.0)
            v20 = vol20.iloc[i].reindex(f_row.index).replace(0.0, np.nan).fillna(0.02)

            if spec.framework_id == "fw_07_commodity_cycle_lead_lag":
                pool = [c for c in cyc_cols if c in f_row.index] or list(f_row.index)
                score = (m60.loc[pool] - 0.3 * m20.loc[pool]) / v20.loc[pool]
                picks = set(score.nlargest(min(4, len(score))).index.tolist())
            elif spec.framework_id == "fw_16_sw1_odds_low_crowding_rotation":
                score = (0.5 * m60 - 0.5 * m20) / v20
                picks = set(score.nlargest(min(spec.top_n, len(score))).index.tolist())
            else:
                picks = set(m20.nlargest(min(spec.top_n, len(m20))).index.tolist())

            raw_r = float(f_row.loc[list(picks)].mean())
            if prev_picks_ai:
                to_ai = 1.0 - (len(prev_picks_ai & picks) / max(len(picks), 1))
                fee_ai = 2.0 * to_ai * cost_rate
            else:
                fee_ai = 1.0 * cost_rate
            prev_picks_ai = picks
            r_ai = raw_r - fee_ai

            kill = _should_kill_switch(spec, regime=reg, bubble=bub, fan=fan)
            shield_r = shield_map.get(dt, rf_period)
            if kill:
                exit_to = 1.0 if prev_picks_ks else 0.0
                r_ks = shield_r - exit_to * cost_rate
                turnovers.append(exit_to * 0.5)
                prev_picks_ks = set()
            else:
                if prev_picks_ks:
                    to_ks = 1.0 - (len(prev_picks_ks & picks) / max(len(picks), 1))
                    fee_ks = 2.0 * to_ks * cost_rate
                    turnovers.append(to_ks)
                else:
                    fee_ks = 1.0 * cost_rate
                    turnovers.append(0.5)
                r_ks = raw_r - fee_ks
                prev_picks_ks = picks

            dates.append(dt)
            rets_ai.append(r_ai)
            rets_ks.append(r_ks)
            cash_flags.append(kill)

    return _package_framework_eval(
        spec, dates, rets_ks, rets_ai, cash_flags, turnovers, horizon_days, oos_split_date
    )


def _package_framework_eval(
    spec: CandidateFrameworkSpec,
    dates: list[str],
    rets_ks: list[float],
    rets_ai: list[float],
    cash_flags: list[bool],
    turnovers: list[float],
    horizon_days: int,
    oos_split_date: str,
) -> tuple[FrameworkEvaluation, pd.Series]:
    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    ann_to = float(np.mean(turnovers) * periods_per_year) if turnovers else 0.0

    ks_perf = _period_nav_from_returns(dates, rets_ks, horizon_days)
    ai_perf = _period_nav_from_returns(dates, rets_ai, horizon_days)
    ks_curve = ks_perf.pop("nav_curve", [])
    ai_curve = ai_perf.pop("nav_curve", [])
    ai_map = {pt["date"]: pt for pt in ai_curve}
    flag_map = dict(zip(dates, cash_flags))
    nav_sample = [
        {
            "date": pt["date"],
            "nav_kill_switch": pt["nav"],
            "nav_always_in": ai_map.get(pt["date"], {}).get("nav", pt["nav"]),
            "dd_kill_switch_pct": pt["dd_pct"],
            "in_cash": bool(flag_map.get(pt["date"], False)),
        }
        for pt in ks_curve
    ]

    # Split IS vs OOS strictly
    is_idx = [i for i, d in enumerate(dates) if d < oos_split_date]
    oos_idx = [i for i, d in enumerate(dates) if d >= oos_split_date]
    if not is_idx or not oos_idx:
        mid = max(2, len(dates) * 2 // 3)
        is_idx = list(range(min(mid, len(dates))))
        oos_idx = list(range(min(mid, len(dates)), len(dates)))

    is_dates = [dates[i] for i in is_idx]
    oos_dates = [dates[i] for i in oos_idx]
    is_perf = _period_nav_from_returns(is_dates, [rets_ks[i] for i in is_idx], horizon_days)
    oos_perf = _period_nav_from_returns(oos_dates, [rets_ks[i] for i in oos_idx], horizon_days)
    is_perf.pop("nav_curve", None)
    oos_perf.pop("nav_curve", None)

    # Independent quant_audit R1-R10 gate
    if len(is_dates) >= 2 and len(oos_dates) >= 2:
        strat_spec = StrategySpec(
            strategy_id=f"framework:{spec.framework_id}",
            is_start=is_dates[0],
            is_end=is_dates[-1],
            oos_start=oos_dates[0],
            oos_end=oos_dates[-1],
            author_context_id="framework_miner_v2",
            auditor_context_id="quant_audit_independent_v2",
            uses_lookahead_features=False,
            includes_delisted_universe=True,
            commission_bps=max(1.0, spec.cost_bps_one_way * 0.4),
            slippage_bps=max(1.0, spec.cost_bps_one_way * 0.6),
            filters_limit_and_suspension=not spec.is_control_pitfall,
            annual_turnover=max(0.05, ann_to),
            max_allowed_turnover=spec.max_allowed_turnover,
            benchmark="000300.SH",
            parameter_trials=spec.parameter_trials,
            max_parameter_trials=50,
            pit_verified=True,
        )
        audit_rep = audit_strategy_spec(strat_spec)
    else:
        audit_rep = audit_strategy_spec(
            StrategySpec(
                strategy_id=f"framework:{spec.framework_id}",
                is_start="2015-01-01",
                is_end="2015-01-01",
                oos_start="2015-01-01",
                oos_end="2015-01-01",
                author_context_id="framework_miner_v2",
                auditor_context_id="quant_audit_independent_v2",
            )
        )

    dd_reduction = round(abs(float(ai_perf["max_dd_pct"])) - abs(float(ks_perf["max_dd_pct"])), 2)
    calmar_lift = round(float(ks_perf["calmar"]) - float(ai_perf["calmar"]), 2)
    cagr_diff = round(float(ks_perf["cagr_pct"]) - float(ai_perf["cagr_pct"]), 2)

    ev = FrameworkEvaluation(
        framework_id=spec.framework_id,
        name=spec.name,
        school=spec.school,
        universe_mode=spec.universe_mode,
        is_control_pitfall=spec.is_control_pitfall,
        selected_evergreen=False,
        selection_reason="pending_ranking",
        quant_audit_passed=audit_rep.passed,
        quant_audit_failed_rules=audit_rep.failed_rules,
        with_kill_switch=ks_perf,
        always_invested=ai_perf,
        is_metrics=is_perf,
        oos_metrics=oos_perf,
        kill_switch_ablation={
            "dd_reduction_pct": dd_reduction,
            "calmar_lift": calmar_lift,
            "cagr_diff_pct": cagr_diff,
            "summary": (
                f"带空仓开关最大回撤 {ks_perf['max_dd_pct']}% vs 满仓硬扛 {ai_perf['max_dd_pct']}%（回撤压降 {dd_reduction:+.2f}pct，Calmar {calmar_lift:+.2f}）"
            ),
        },
        cash_period_ratio_pct=round(float(np.mean(cash_flags) * 100.0), 1) if cash_flags else 0.0,
        cash_shading_windows=_extract_cash_windows(dates, cash_flags),
        annual_turnover=round(ann_to, 2),
        max_corr_with_selected=0.0,
        four_dim_manual=asdict(spec.manual),
        nav_series_sample=nav_sample,
        risk_archetype=classify_framework_archetype(
            spec.framework_id,
            school=spec.school,
            explicit_archetype=(
                spec.risk_archetype if spec.risk_archetype == "defensive_shield" else None
            ),
        ),
        style_profile=spec.style_profile,
    )
    ret_series = pd.Series(rets_ks, index=dates, name=spec.framework_id, dtype=np.float64)
    return ev, ret_series


def mine_evergreen_frameworks(
    *,
    db_path: Path = DB_PATH,
    panel: pd.DataFrame | None = None,
    start_date: str = "2015-01-01",
    end_date: str | None = None,
    oos_split_date: str = "2022-01-01",
    horizon_days: int = 5,
    min_avg_amount_20d: float = 2e7,
    max_pairwise_corr: float = 0.78,
    target_min_selected: int = 8,
    target_max_selected: int = 15,
    publish: bool = False,
    export_parquet: bool = False,
    include_v3_rightside: bool = False,
    lgbm_oos_scores: dict[tuple[str, str], float] | None = None,
) -> dict[str, Any]:
    """Scan cross-school frameworks (22 V2 or 28 V3 with right-side high-beta cluster), run Kill-Switch ablation, R1-R10 audit & corr deduplication."""
    if panel is None:
        panel = build_pit_factor_panel_from_lake(
            db_path=db_path,
            start_date=start_date,
            end_date=end_date,
            frequency="weekly",
            horizon_days=horizon_days,
            min_avg_amount_20d=min_avg_amount_20d,
            include_v3_factors=include_v3_rightside,
        )

    work_panel = panel
    if lgbm_oos_scores and not work_panel.empty:
        work_panel = work_panel.copy()
        work_panel["lgbm_oos_score"] = [
            lgbm_oos_scores.get((str(d), str(s)), np.nan)
            for d, s in zip(work_panel["trade_date"], work_panel["symbol"])
        ]

    with connect_research(db_path=db_path, readonly=True) as conn:
        try:
            idx_df = pd.read_sql_query(
                "SELECT symbol, kind, trade_date, close FROM index_daily_bars ORDER BY trade_date ASC",
                conn,
            )
        except (sqlite3.Error, ValueError, KeyError) as exc:
            log.warning("strategy_miner_index_read_failed error=%s", exc)
            idx_df = pd.DataFrame(columns=["symbol", "kind", "trade_date", "close"])
        try:
            reg_df = pd.read_sql_query(
                "SELECT * FROM market_regime_daily ORDER BY trade_date ASC",
                conn,
            ).set_index("trade_date")
        except (sqlite3.Error, ValueError, KeyError) as exc:
            log.warning("strategy_miner_regime_read_failed error=%s", exc)
            reg_df = pd.DataFrame()
        try:
            bond_df = pd.read_sql_query(
                "SELECT symbol, bond_type, trade_date, close, ytm FROM bond_daily_raw ORDER BY trade_date ASC",
                conn,
            )
        except (sqlite3.Error, ValueError, KeyError):
            bond_df = pd.DataFrame(columns=["symbol", "bond_type", "trade_date", "close", "ytm"])

    etf_px = (
        idx_df[idx_df["kind"] == "etf"]
        .pivot(index="trade_date", columns="symbol", values="close")
        .sort_index()
        if not idx_df.empty
        else pd.DataFrame()
    )
    sw_px = (
        idx_df[idx_df["kind"] == "sw1"]
        .pivot(index="trade_date", columns="symbol", values="close")
        .sort_index()
        if not idx_df.empty
        else pd.DataFrame()
    )
    bond_etf_rows = (
        bond_df[
            bond_df["symbol"].isin(
                ["511010.SH", "511260.SH", "511090.SH", "518880.SH", "511380.SH"]
            )
        ]
        if not bond_df.empty
        else pd.DataFrame()
    )
    bond_px = (
        bond_etf_rows.pivot_table(
            index="trade_date", columns="symbol", values="close", aggfunc="last"
        ).sort_index()
        if not bond_etf_rows.empty
        else pd.DataFrame()
    )
    y10_rows = bond_df[bond_df["symbol"] == "CN_BOND_10Y"] if not bond_df.empty else pd.DataFrame()
    yield_10y = (
        y10_rows.drop_duplicates("trade_date", keep="last")
        .set_index("trade_date")["ytm"]
        .fillna(
            y10_rows.drop_duplicates("trade_date", keep="last").set_index("trade_date")["close"]
        )
        .sort_index()
        if not y10_rows.empty
        else pd.Series(dtype=float)
    )

    if start_date:
        if not etf_px.empty:
            etf_px = etf_px.loc[start_date:]
        if not sw_px.empty:
            sw_px = sw_px.loc[start_date:]
        if not bond_px.empty:
            bond_px = bond_px.loc[start_date:]
    if end_date:
        if not etf_px.empty:
            etf_px = etf_px.loc[:end_date]
        if not sw_px.empty:
            sw_px = sw_px.loc[:end_date]
        if not bond_px.empty:
            bond_px = bond_px.loc[:end_date]

    shield_ret_by_date = _build_bond_gold_shield_series(
        etf_px, bond_px, yield_10y, horizon_days=horizon_days
    )

    evals: list[FrameworkEvaluation] = []
    ret_map: dict[str, pd.Series] = {}
    specs_to_scan = ALL_CANDIDATE_FRAMEWORKS_V3 if include_v3_rightside else CANDIDATE_FRAMEWORKS

    for spec in specs_to_scan:
        if spec.universe_mode == "stock_panel":
            if work_panel.empty:
                continue
            ev, r_ser = _simulate_stock_panel_candidate(
                spec,
                work_panel,
                horizon_days=horizon_days,
                oos_split_date=oos_split_date,
                shield_ret_by_date=shield_ret_by_date,
            )
        else:
            ev, r_ser = _simulate_etf_or_sw1_candidate(
                spec,
                etf_px=etf_px,
                sw_px=sw_px,
                reg_df=reg_df,
                bond_px=bond_px,
                yield_10y=yield_10y,
                shield_ret_by_date=shield_ret_by_date,
                horizon_days=horizon_days,
                oos_split_date=oos_split_date,
            )
        if ev.with_kill_switch.get("periods", 0) >= 6:
            evals.append(ev)
            ret_map[spec.framework_id] = r_ser

    # Composite quality score prioritizing OOS Sharpe/Calmar + Full Calmar + low drawdown
    def _rank_key(e: FrameworkEvaluation) -> float:
        if e.is_control_pitfall or not e.quant_audit_passed:
            return -1e6
        oos_sh = float(e.oos_metrics.get("sharpe", 0.0))
        full_cal = float(e.with_kill_switch.get("calmar", 0.0))
        oos_cagr = float(e.oos_metrics.get("cagr_pct", 0.0))
        return 0.45 * oos_sh + 0.35 * full_cal + 0.02 * oos_cagr

    ranked = sorted(evals, key=_rank_key, reverse=True)
    selected: list[FrameworkEvaluation] = []
    selected_series: list[pd.Series] = []
    corr_matrix: dict[str, dict[str, float]] = {}

    # Pass 1: strict R1-R10 pass + positive OOS + correlation deduplication
    for ev in ranked:
        if ev.is_control_pitfall:
            ev.selection_reason = "反面避坑对照组（不入选常胜库）"
            continue
        if not ev.quant_audit_passed:
            ev.selection_reason = (
                f"未通过 quant_audit R1-R10({','.join(ev.quant_audit_failed_rules)})"
            )
            continue

        ser = ret_map[ev.framework_id]
        max_corr = 0.0
        for s_prev in selected_series:
            common = ser.index.intersection(s_prev.index)
            if len(common) >= 8:
                a = ser.loc[common].to_numpy()
                b = s_prev.loc[common].to_numpy()
                if np.std(a) > 1e-9 and np.std(b) > 1e-9:
                    c = float(np.corrcoef(a, b)[0, 1])
                    if np.isfinite(c):
                        max_corr = max(max_corr, abs(c))
        ev.max_corr_with_selected = round(max_corr, 3)

        oos_cagr = float(ev.oos_metrics.get("cagr_pct", 0.0))
        full_cagr = float(ev.with_kill_switch.get("cagr_pct", 0.0))
        if len(selected) >= target_max_selected:
            ev.selection_reason = f"已达精品库上限({target_max_selected}套)，按综合评分顺位替补"
            continue
        if max_corr >= max_pairwise_corr:
            ev.selection_reason = f"相关性去冗余剔除（与已入选框架最高相关 {max_corr:.2f} >= {max_pairwise_corr:.2f}）"
            continue
        if oos_cagr <= -3.0 and full_cagr <= 0.0:
            ev.selection_reason = (
                f"样本外与全期收益双负（OOS {oos_cagr}%, Full {full_cagr}%），淘汰"
            )
            continue

        ev.selected_evergreen = True
        ev.selection_reason = (
            f"通过 R1-R10 独立门禁与相关性去冗余（max_corr={max_corr:.2f}），入选常胜框架库"
        )
        selected.append(ev)
        selected_series.append(ser)

    # Pass 2: if fewer than target_min_selected due to strict correlation threshold, relax only among R1-R10 passed non-pitfall candidates with distinct schools
    if len(selected) < target_min_selected:
        for ev in ranked:
            if ev.selected_evergreen or ev.is_control_pitfall or not ev.quant_audit_passed:
                continue
            if len(selected) >= target_min_selected:
                break
            if ev.max_corr_with_selected < 0.92:
                ev.selected_evergreen = True
                ev.selection_reason = f"通过 R1-R10 门禁，按跨流派多样性补位入选（max_corr={ev.max_corr_with_selected:.2f}）"
                selected.append(ev)
                selected_series.append(ret_map[ev.framework_id])

    # Build pairwise correlation matrix among selected frameworks
    for i, ei in enumerate(selected):
        corr_matrix[ei.framework_id] = {}
        si = ret_map[ei.framework_id]
        for j, ej in enumerate(selected):
            if i == j:
                corr_matrix[ei.framework_id][ej.framework_id] = 1.0
                continue
            sj = ret_map[ej.framework_id]
            common = si.index.intersection(sj.index)
            if len(common) >= 8 and np.std(si.loc[common]) > 1e-9 and np.std(sj.loc[common]) > 1e-9:
                c = float(np.corrcoef(si.loc[common], sj.loc[common])[0, 1])
                corr_matrix[ei.framework_id][ej.framework_id] = round(
                    c if np.isfinite(c) else 0.0, 3
                )
            else:
                corr_matrix[ei.framework_id][ej.framework_id] = 0.0

    publish_receipt = None
    if publish and evals:
        publish_receipt = publish_framework_ledgers_to_lake(
            evals,
            db_path=db_path,
            export_parquet=export_parquet,
        )

    return {
        "available": True,
        "generated_at": utc_now_iso(),
        "total_candidates_scanned": len(evals),
        "selected_count": len(selected),
        "selected_framework_ids": [e.framework_id for e in selected],
        "rejected_framework_ids": [e.framework_id for e in evals if not e.selected_evergreen],
        "selected_correlation_matrix": corr_matrix,
        "frameworks": [e.to_dict() for e in evals],
        "return_series": {
            fid: ser.to_dict()
            for fid, ser in ret_map.items()
            if fid in {e.framework_id for e in selected}
        },
        "publish_receipt": publish_receipt,
    }


def publish_framework_ledgers_to_lake(
    evals: list[FrameworkEvaluation],
    *,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
    export_parquet: bool = False,
) -> dict[str, Any]:
    """Atomically upsert framework backtest ledgers into `framework_backtest_ledgers`."""
    root = lake_root or db_path.parent.parent
    now = utc_now_iso()
    rows = []
    for ev in evals:
        span = str(ev.with_kill_switch.get("span", ""))
        as_of = span.split("..")[-1] if ".." in span else now[:10]
        ledger_prefix = (
            "v3"
            if ev.framework_id.startswith(("fw_23", "fw_24", "fw_25", "fw_26", "fw_27", "fw_28"))
            else "v2"
        )
        rows.append(
            (
                f"{ledger_prefix}:{ev.framework_id}",
                ev.framework_id,
                as_of,
                float(ev.oos_metrics.get("cagr_pct", 0.0)),
                float(ev.oos_metrics.get("sharpe", 0.0)),
                float(ev.oos_metrics.get("max_dd_pct", 0.0)),
                1 if ev.quant_audit_passed else 0,
                json.dumps(ev.to_dict(), ensure_ascii=False),
                now,
            )
        )

    with lake_write_lock(root):
        with connect_research(db_path=db_path, readonly=False) as conn:
            upsert_many(
                conn,
                "framework_backtest_ledgers",
                [
                    "ledger_id",
                    "framework_id",
                    "as_of_date",
                    "oos_cagr",
                    "oos_sharpe",
                    "oos_max_dd",
                    "quant_audit_pass",
                    "details_json",
                    "updated_at",
                ],
                rows,
            )
        exported_info: dict[str, Any] = {}
        if export_parquet:
            from research_engine.ingest.export_duckdb_parquet import (
                export_lake_to_parquet_and_duckdb,
            )

            exported_info = export_lake_to_parquet_and_duckdb(
                db_path=db_path,
                lake_root=root,
                tables=["framework_backtest_ledgers"],
            )

    return {
        "ledgers_upserted": len(rows),
        "exported_parquet": exported_info,
        "updated_at": now,
    }
