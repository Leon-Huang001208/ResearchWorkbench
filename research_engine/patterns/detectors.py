"""42 strictly-PIT objective chart pattern & F5 indicator/chip/BOLL signal detectors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PatternSpec:
    pattern_id: str
    name: str
    category: str       # bottom | breakout | boll | chip | indicator | top_warning
    direction: str      # bullish | bearish | warning
    cooldown_days: int = 10


PATTERN_CATALOG: tuple[PatternSpec, ...] = (
    # A. 底部筑底与潜伏试盘类 (8)
    PatternSpec("long_flat_limit_up_probe", "长横盘+间歇试盘涨停", "bottom", "bullish", 15),
    PatternSpec("vcp_contraction", "VCP波动率递减收敛突破", "bottom", "bullish", 15),
    PatternSpec("box_compression_breakout", "长期箱体压缩放量突破", "bottom", "bullish", 15),
    PatternSpec("double_bottom_w", "双底(W底)颈线突破", "bottom", "bullish", 20),
    PatternSpec("golden_pit_rebound", "黄金坑挖坑洗盘反包", "bottom", "bullish", 15),
    PatternSpec("ma_ribbon_convergence_fan", "多周期均线粘合向上发散", "bottom", "bullish", 15),
    PatternSpec("ground_vol_gentle_rise", "地量见地价+温和堆量启动", "bottom", "bullish", 15),
    PatternSpec("chip_low_single_peak", "低位筹码单峰密集潜伏", "bottom", "bullish", 20),
    # B. 趋势突破与中继加速类 (9)
    PatternSpec("platform_breakout_60d", "60日平台放量突破", "breakout", "bullish", 15),
    PatternSpec("platform_breakout_250d", "创一年新高放量突破", "breakout", "bullish", 20),
    PatternSpec("cup_and_handle", "杯柄形态右侧突破", "breakout", "bullish", 20),
    PatternSpec("ma_bull_pullback_ma20", "多头排列缩量回踩MA20企稳", "breakout", "bullish", 10),
    PatternSpec("mid_air_refuel", "空中加油上涨中继突破", "breakout", "bullish", 15),
    PatternSpec("gap_up_no_fill", "向上跳空突破3日不回补", "breakout", "bullish", 15),
    PatternSpec("limit_up_double_cannon", "涨停双响炮(涨停-洗盘-再涨停)", "breakout", "bullish", 10),
    PatternSpec("n_shape_rebound", "涨停N字反包", "breakout", "bullish", 10),
    PatternSpec("first_yin_rebound", "强势首阴次日弱转强反包", "breakout", "bullish", 10),
    # C. 布林带全状态专题 (6)
    PatternSpec("boll_extreme_squeeze_up", "布林极限缩口向上变盘", "boll", "bullish", 15),
    PatternSpec("boll_extreme_squeeze_down", "布林极限缩口向下破位", "boll", "warning", 15),
    PatternSpec("boll_walk_upper", "布林开口沿上轨主升加速", "boll", "bullish", 12),
    PatternSpec("boll_mid_support", "多头回踩布林中轨企稳", "boll", "bullish", 10),
    PatternSpec("boll_touch_lower_rebound", "触及布林下轨阳线止跌", "boll", "bullish", 10),
    PatternSpec("boll_hug_lower_knife", "布林开口贴下轨阴跌飞刀", "boll", "warning", 12),
    # D. 筹码峰全状态专题 (5)
    PatternSpec("chip_break_peak_low_overhead", "放量突破主筹码峰且上方套牢轻", "chip", "bullish", 15),
    PatternSpec("chip_profit_90_high_vol", "获利盘>90%高位放量派发预警", "chip", "warning", 15),
    PatternSpec("chip_heavy_overhead_trap", "上方套牢峰沉重压制反弹受阻", "chip", "warning", 15),
    PatternSpec("chip_bottom_washout_clear", "深跌后低位筹码出清转强", "chip", "bullish", 20),
    PatternSpec("chip_price_cross_avg_cost", "放量站上市场平均成本线", "chip", "bullish", 15),
    # E. F5 经典技术指标与背离专题 (8)
    PatternSpec("macd_zero_golden_cross", "MACD零轴上方二次金叉", "indicator", "bullish", 12),
    PatternSpec("macd_bottom_divergence", "MACD底背离转强", "indicator", "bullish", 15),
    PatternSpec("macd_top_divergence", "MACD顶背离预警", "indicator", "warning", 15),
    PatternSpec("kdj_oversold_golden_cross", "KDJ超卖区(<20)低位金叉", "indicator", "bullish", 10),
    PatternSpec("kdj_overbought_dead_cross", "KDJ超买区(>80)高位死叉预警", "indicator", "warning", 10),
    PatternSpec("rsi_oversold_rebound", "RSI6超卖(<20)拐头修复", "indicator", "bullish", 10),
    PatternSpec("bias_extreme_oversold", "BIAS24极端负乖离超跌修复", "indicator", "bullish", 12),
    PatternSpec("obv_new_high_before_price", "OBV先于股价创60日新高(吸筹)", "indicator", "bullish", 15),
    # F. 盘口异动与顶部派发预警类 (6)
    PatternSpec("volume_surge_start", "低位倍量/堆量阳线启动", "top_warning", "bullish", 12),
    PatternSpec("immortal_guide_confirm", "仙人指路长上影次日承接反包", "top_warning", "bullish", 12),
    PatternSpec("red_three_soldiers", "低位红三兵连续小阳推升", "top_warning", "bullish", 12),
    PatternSpec("high_vol_stagnation_top", "高位天量滞涨见顶预警", "top_warning", "warning", 12),
    PatternSpec("tombstone_shooting_star_top", "高位长上影/墓碑线见顶预警", "top_warning", "warning", 12),
    PatternSpec("limit_up_break_big_yin_top", "连涨/涨停后断板巨阴A杀预警", "top_warning", "warning", 12),
)

PATTERN_BY_ID = {p.pattern_id: p for p in PATTERN_CATALOG}


def _apply_cooldown(mask: np.ndarray, cooldown: int) -> np.ndarray:
    """Strictly causal cooldown: once fired at t, suppress t+1..t+cooldown-1."""
    out = np.zeros_like(mask, dtype=bool)
    last = -10**9
    for i in range(len(mask)):
        if mask[i] and (i - last >= cooldown):
            out[i] = True
            last = i
    return out


def detect_all_patterns_pit(df: pd.DataFrame, board_type: str = "MAIN") -> dict[str, np.ndarray]:
    """Run all 42 strictly-PIT detectors on enriched DataFrame (F5 indicators + chips).

    EVERY calculation uses ONLY rows `<= t` (strictly prefix-causal).
    """
    n = len(df)
    if n < 65:
        return {p.pattern_id: np.zeros(n, dtype=bool) for p in PATTERN_CATALOG}

    c = df["close_qfq"].to_numpy(dtype=np.float64) if "close_qfq" in df.columns else df["close"].to_numpy(dtype=np.float64)
    # Adjust o/h/l proportionally to qfq for scale-consistent pattern checks
    raw_c = df["close"].to_numpy(dtype=np.float64)
    adj = np.where(raw_c > 0, c / raw_c, 1.0)
    o = df["open"].to_numpy(dtype=np.float64) * adj
    h = df["high"].to_numpy(dtype=np.float64) * adj
    lo = df["low"].to_numpy(dtype=np.float64) * adj
    v = np.nan_to_num(df["volume"].to_numpy(dtype=np.float64), nan=0.0)
    pct = np.nan_to_num(df["pct_chg"].to_numpy(dtype=np.float64), nan=0.0) if "pct_chg" in df.columns else np.r_[0.0, np.diff(c) / np.maximum(c[:-1], 1e-9) * 100.0]

    lu_th = 4.7 if board_type == "ST" else (19.5 if board_type in {"STAR", "CHINEXT"} else (29.0 if board_type == "BJ" else 9.6))
    is_lu = pct >= lu_th
    is_yang = c > o

    s_c = pd.Series(c)
    s_h = pd.Series(h)
    s_l = pd.Series(lo)
    s_v = pd.Series(v)
    s_lu = pd.Series(is_lu.astype(float))

    ma5 = s_c.rolling(5, min_periods=5).mean().to_numpy()
    ma10 = s_c.rolling(10, min_periods=10).mean().to_numpy()
    ma20 = s_c.rolling(20, min_periods=20).mean().to_numpy()
    ma60 = s_c.rolling(60, min_periods=60).mean().to_numpy()
    ma120 = s_c.rolling(120, min_periods=120).mean().to_numpy()
    vma5 = s_v.rolling(5, min_periods=5).mean().to_numpy()
    vma20 = s_v.rolling(20, min_periods=20).mean().to_numpy()
    vol_ratio = np.divide(v, vma20, out=np.ones_like(v), where=(np.isfinite(vma20) & (vma20 > 0) & np.isfinite(v)))

    hh20 = s_h.rolling(20, min_periods=20).max().shift(1).to_numpy()
    ll20 = s_l.rolling(20, min_periods=20).min().shift(1).to_numpy()
    hh60 = s_h.rolling(60, min_periods=60).max().shift(1).to_numpy()
    ll60 = s_l.rolling(60, min_periods=60).min().shift(1).to_numpy()
    hh120 = s_h.rolling(120, min_periods=120).max().shift(1).to_numpy()
    ll120 = s_l.rolling(120, min_periods=120).min().shift(1).to_numpy()
    hh250 = s_h.rolling(250, min_periods=120).max().shift(1).to_numpy()
    ll250 = s_l.rolling(250, min_periods=120).min().shift(1).to_numpy()

    span250 = hh250 - ll250
    pos250 = np.divide(c - ll250, span250, out=np.full_like(c, 0.5), where=(np.isfinite(span250) & (span250 > 1e-9)))
    ret20 = s_c.pct_change(20).to_numpy()
    ret60 = s_c.pct_change(60).to_numpy()

    # Indicators (from F5 exact columns)
    dif = df["panel_macd_dif"].to_numpy(dtype=np.float64) if "panel_macd_dif" in df.columns else np.full(n, np.nan)
    dea = df["panel_macd_dea"].to_numpy(dtype=np.float64) if "panel_macd_dea" in df.columns else np.full(n, np.nan)
    k_val = df["panel_kdj_k"].to_numpy(dtype=np.float64) if "panel_kdj_k" in df.columns else np.full(n, np.nan)
    d_val = df["panel_kdj_d"].to_numpy(dtype=np.float64) if "panel_kdj_d" in df.columns else np.full(n, np.nan)
    rsi6 = df["panel_rsi_rsi1"].to_numpy(dtype=np.float64) if "panel_rsi_rsi1" in df.columns else np.full(n, np.nan)
    bias24 = df["panel_bias_b3"].to_numpy(dtype=np.float64) if "panel_bias_b3" in df.columns else np.full(n, np.nan)
    obv = df["panel_obv_obv"].to_numpy(dtype=np.float64) if "panel_obv_obv" in df.columns else np.full(n, np.nan)

    # BOLL on qfq-consistent scale
    b_mid = ma20
    b_sig = s_c.rolling(20, min_periods=20).std(ddof=1).to_numpy()
    b_up = b_mid + 2.0 * b_sig
    b_lo = b_mid - 2.0 * b_sig
    b_width = np.where(b_mid > 0, (b_up - b_lo) / b_mid, np.nan)
    b_width_p20 = pd.Series(b_width).rolling(120, min_periods=40).quantile(0.15).to_numpy()

    # Chips (strictly PIT)
    chip_prof = df["chip_profit_frac"].to_numpy(dtype=np.float64) if "chip_profit_frac" in df.columns else np.full(n, np.nan)
    chip_conc90 = df["chip_conc90"].to_numpy(dtype=np.float64) if "chip_conc90" in df.columns else np.full(n, np.nan)
    chip_over = df["chip_overhead_pressure"].to_numpy(dtype=np.float64) if "chip_overhead_pressure" in df.columns else np.full(n, np.nan)
    chip_peak = df["chip_peak_price"].to_numpy(dtype=np.float64) * adj if "chip_peak_price" in df.columns else np.full(n, np.nan)
    chip_avg = df["chip_avg_cost"].to_numpy(dtype=np.float64) * adj if "chip_avg_cost" in df.columns else np.full(n, np.nan)

    raw_signals: dict[str, np.ndarray] = {}

    # --- A. 底部筑底与潜伏试盘类 ---
    # 1. 长横盘 + 间歇试盘涨停 (用户核心点名形态!)
    amp120 = np.where(ll120 > 0, (hh120 - ll120) / ll120, np.nan)
    lu_cnt_120 = s_lu.rolling(120, min_periods=60).sum().to_numpy()
    lu_cnt_5 = s_lu.rolling(5, min_periods=5).sum().to_numpy()
    raw_signals["long_flat_limit_up_probe"] = (
        (amp120 <= 0.48) & (pos250 <= 0.55) & (lu_cnt_120 >= 2) & (lu_cnt_120 <= 8)
        & (is_lu | ((pct >= 4.0) & (vol_ratio >= 1.8))) & (lu_cnt_5 <= 2)
    )

    # 2. VCP 波动率递减收敛突破
    amp60 = np.where(ll60 > 0, (hh60 - ll60) / ll60, np.nan)
    amp20 = np.where(ll20 > 0, (hh20 - ll20) / ll20, np.nan)
    amp10 = (s_h.rolling(10).max().shift(1) - s_l.rolling(10).min().shift(1)).to_numpy() / np.maximum(s_l.rolling(10).min().shift(1).to_numpy(), 1e-9)
    raw_signals["vcp_contraction"] = (
        (amp60 > amp20 * 1.25) & (amp20 > amp10 * 1.15) & (amp10 < 0.14)
        & (c > hh20) & (vol_ratio >= 1.5) & is_yang
    )

    # 3. 长期箱体压缩突破
    raw_signals["box_compression_breakout"] = (amp120 <= 0.35) & (c > hh120) & (vol_ratio >= 1.6) & is_yang

    # 4. 双底 W 底颈线突破
    ll30_recent = s_l.rolling(30).min().to_numpy()
    ll30_prev = s_l.rolling(30).min().shift(30).to_numpy()
    mid_neck = s_h.rolling(30).max().shift(10).to_numpy()
    raw_signals["double_bottom_w"] = (
        (np.abs(ll30_recent / np.maximum(ll30_prev, 1e-9) - 1.0) <= 0.08)
        & (c > mid_neck) & (np.r_[False, c[:-1] <= mid_neck[:-1]]) & (pos250 <= 0.55) & (vol_ratio >= 1.3)
    )

    # 5. 黄金坑挖坑洗盘反包
    min10 = s_l.rolling(10).min().to_numpy()
    raw_signals["golden_pit_rebound"] = (
        (min10 < ll60 * 0.96) & (c > ll60 * 1.01) & (c > ma20) & (vol_ratio >= 1.4) & is_yang
    )

    # 6. 多周期均线粘合向上发散 (zero-warning vectorized min/max where all 4 MAs are valid)
    ma_valid = np.isfinite(ma5) & np.isfinite(ma10) & np.isfinite(ma20) & np.isfinite(ma60)
    ma_stack_max = np.where(ma_valid, np.maximum(np.maximum(ma5, ma10), np.maximum(ma20, ma60)), np.nan)
    ma_stack_min = np.where(ma_valid, np.minimum(np.minimum(ma5, ma10), np.minimum(ma20, ma60)), np.nan)
    ma_spread = np.where(ma_valid & (ma_stack_min > 0), (ma_stack_max - ma_stack_min) / ma_stack_min, np.nan)
    prev_spread = np.r_[np.nan, ma_spread[:-1]]
    raw_signals["ma_ribbon_convergence_fan"] = (
        (prev_spread <= 0.05) & (c > ma_stack_max) & (ma5 > ma10) & (pct >= 3.0) & (vol_ratio >= 1.5)
    )

    # 7. 地量见地价 + 温和堆量
    vmin60 = s_v.rolling(60, min_periods=40).quantile(0.15).shift(5).to_numpy()
    vma5_prev = pd.Series(vma5).shift(5).to_numpy()
    raw_signals["ground_vol_gentle_rise"] = (
        (pos250 <= 0.30) & (vma5_prev <= vmin60 * 1.3) & (vma5 >= vma5_prev * 1.6) & (c > ma10) & is_yang
    )

    # 8. 低位筹码单峰密集
    raw_signals["chip_low_single_peak"] = (
        (pos250 <= 0.40) & (chip_conc90 <= 0.14) & (chip_prof >= 0.45) & (chip_prof <= 0.85) & (vol_ratio >= 1.3) & is_yang
    )

    # --- B. 趋势突破与中继加速类 ---
    raw_signals["platform_breakout_60d"] = (c > hh60) & (np.r_[False, c[:-1] <= hh60[:-1]]) & (vol_ratio >= 1.5) & is_yang
    raw_signals["platform_breakout_250d"] = (c > hh250) & (np.r_[False, c[:-1] <= hh250[:-1]]) & (vol_ratio >= 1.4) & is_yang
    # Cup & handle: prior 60-120d cup, recent 15d handle < 15% drawdown, breakout
    raw_signals["cup_and_handle"] = (
        (amp120 >= 0.25) & (amp120 <= 0.65) & (amp20 <= 0.16) & (c > hh60) & (vol_ratio >= 1.5) & is_yang
    )
    ma_bull = (ma5 > ma10) & (ma10 > ma20) & (ma20 > ma60)
    raw_signals["ma_bull_pullback_ma20"] = (
        ma_bull & (lo <= ma20 * 1.015) & (c >= ma20) & (vol_ratio <= 0.85) & is_yang
    )
    raw_signals["mid_air_refuel"] = (
        (ret60 >= 0.25) & (amp20 <= 0.16) & (c > hh20) & (vol_ratio >= 1.4) & is_yang
    )
    gap_up = lo > np.r_[np.inf, h[:-1]] * 1.005
    # 3-day unclosed gap (check at t if t-2 was gap_up and min(lo[t-2..t]) > h[t-3])
    gap_hold = np.zeros(n, dtype=bool)
    for i in range(3, n):
        if gap_up[i - 2] and min(lo[i - 2], lo[i - 1], lo[i]) > h[i - 3] and c[i] >= o[i - 2]:
            gap_hold[i] = True
    raw_signals["gap_up_no_fill"] = gap_hold

    # Limit-up double cannon (LU at t-2 or t-3, small pullback, LU again at t)
    lu_p2 = np.r_[False, False, is_lu[:-2]]
    lu_p3 = np.r_[False, False, False, is_lu[:-3]]
    lu_p1 = np.r_[False, is_lu[:-1]]
    raw_signals["limit_up_double_cannon"] = is_lu & (~lu_p1) & (lu_p2 | lu_p3)

    # N-shape rebound (LU 4-10 days ago, pullback without breaking start low, strong surge/LU at t)
    lu_4_10 = s_lu.rolling(7).sum().shift(3).to_numpy()
    raw_signals["n_shape_rebound"] = (lu_4_10 >= 1) & (c > hh20 * 0.98) & (pct >= 6.0) & (vol_ratio >= 1.5) & is_yang

    # First yin rebound (t-2 LU, t-1 negative close, t strong yang closing above t-1 open)
    raw_signals["first_yin_rebound"] = (
        lu_p2 & (np.r_[False, (c[:-1] < o[:-1])]) & is_yang & (c > np.r_[np.inf, o[:-1]]) & (pct >= 4.0)
    )

    # --- C. 布林带全状态专题 ---
    prev_bw = np.r_[np.nan, b_width[:-1]]
    raw_signals["boll_extreme_squeeze_up"] = (prev_bw <= b_width_p20) & (c > b_up) & (vol_ratio >= 1.3) & is_yang
    raw_signals["boll_extreme_squeeze_down"] = (prev_bw <= b_width_p20) & (c < b_lo) & (~is_yang)
    raw_signals["boll_walk_upper"] = (c >= b_up * 0.99) & (np.r_[False, c[:-1] >= b_up[:-1] * 0.99]) & (b_width > prev_bw)
    raw_signals["boll_mid_support"] = (b_mid > np.r_[np.nan, b_mid[:-1]]) & (lo <= b_mid * 1.01) & (c >= b_mid) & is_yang
    raw_signals["boll_touch_lower_rebound"] = (lo <= b_lo) & is_yang & (c > b_lo) & (pos250 <= 0.60)
    raw_signals["boll_hug_lower_knife"] = (c <= b_lo * 1.01) & (np.r_[False, c[:-1] <= b_lo[:-1] * 1.01]) & (b_width > prev_bw)

    # --- D. 筹码峰全状态专题 ---
    raw_signals["chip_break_peak_low_overhead"] = (
        (c > chip_peak) & (np.r_[False, c[:-1] <= chip_peak[:-1]]) & (chip_over <= 0.15) & (vol_ratio >= 1.4) & is_yang
    )
    raw_signals["chip_profit_90_high_vol"] = (chip_prof >= 0.90) & (vol_ratio >= 2.2) & (pos250 >= 0.75) & (pct <= 3.0)
    raw_signals["chip_heavy_overhead_trap"] = (chip_over >= 0.45) & (pct >= 2.0) & (c < ma60)
    raw_signals["chip_bottom_washout_clear"] = (
        (ret60 <= -0.25) & (chip_conc90 <= 0.16) & (chip_over <= 0.25) & (c > ma10) & is_yang
    )
    raw_signals["chip_price_cross_avg_cost"] = (
        (c > chip_avg) & (np.r_[False, c[:-1] <= chip_avg[:-1]]) & (vol_ratio >= 1.3) & is_yang
    )

    # --- E. F5 经典技术指标与背离专题 ---
    raw_signals["macd_zero_golden_cross"] = (
        (dif > dea) & (np.r_[False, dif[:-1] <= dea[:-1]]) & (dif > 0) & (dea > 0)
    )
    # MACD bottom divergence: price makes 30d low, DIF > 30d min DIF significantly, and turning up
    dif_min30 = pd.Series(dif).rolling(30).min().to_numpy()
    dif_max30 = pd.Series(dif).rolling(30).max().to_numpy()
    raw_signals["macd_bottom_divergence"] = (
        (lo <= s_l.rolling(30).min().to_numpy() * 1.02) & (dif > dif_min30 * 0.70) & (dif < 0)
        & (dif > np.r_[np.nan, dif[:-1]]) & is_yang
    )
    raw_signals["macd_top_divergence"] = (
        (h >= s_h.rolling(30).max().to_numpy() * 0.98) & (dif < dif_max30 * 0.75) & (dif > 0)
        & (dif < np.r_[np.nan, dif[:-1]]) & (~is_yang)
    )
    raw_signals["kdj_oversold_golden_cross"] = (
        (k_val > d_val) & (np.r_[False, k_val[:-1] <= d_val[:-1]]) & (k_val < 25.0)
    )
    raw_signals["kdj_overbought_dead_cross"] = (
        (k_val < d_val) & (np.r_[False, k_val[:-1] >= d_val[:-1]]) & (k_val > 78.0)
    )
    raw_signals["rsi_oversold_rebound"] = (
        (np.r_[np.nan, rsi6[:-1]] < 20.0) & (rsi6 > np.r_[np.nan, rsi6[:-1]]) & is_yang
    )
    raw_signals["bias_extreme_oversold"] = (bias24 <= -12.0) & is_yang
    obv_hh60 = pd.Series(obv).rolling(60, min_periods=40).max().shift(1).to_numpy()
    raw_signals["obv_new_high_before_price"] = (obv > obv_hh60) & (c < hh60 * 0.96) & is_yang

    # --- F. 盘口异动与顶部派发预警类 ---
    raw_signals["volume_surge_start"] = (pos250 <= 0.45) & (vol_ratio >= 2.2) & (pct >= 4.0) & is_yang
    # Immortal guide: yesterday upper shadow > 3.5% with high vol, today yang closes above yesterday close
    upper_sh = np.where(c > 0, (h - np.maximum(o, c)) / c, 0.0)
    body = np.where(c > 0, np.abs(c - o) / c, 0.0)
    raw_signals["immortal_guide_confirm"] = (
        np.r_[False, (upper_sh[:-1] >= 0.035) & (vol_ratio[:-1] >= 1.5)] & is_yang & (c > np.r_[np.inf, c[:-1]]) & (pos250 <= 0.65)
    )
    # Red three soldiers: 3 consecutive small/medium yang bars at low/mid position
    y1 = np.r_[False, is_yang[:-1]]
    y2 = np.r_[False, False, is_yang[:-2]]
    raw_signals["red_three_soldiers"] = (
        is_yang & y1 & y2 & (c > np.r_[np.inf, c[:-1]]) & (np.r_[False, c[:-1] > np.r_[np.inf, c[:-2]]])
        & (pos250 <= 0.50) & (pct <= 7.0)
    )
    raw_signals["high_vol_stagnation_top"] = (
        (pos250 >= 0.78) & (ret20 >= 0.18) & (vol_ratio >= 2.5) & (pct <= 1.5) & (pct >= -4.0)
    )
    raw_signals["tombstone_shooting_star_top"] = (
        (pos250 >= 0.75) & (upper_sh >= 0.045) & (body <= 0.025) & (vol_ratio >= 1.8)
    )
    raw_signals["limit_up_break_big_yin_top"] = (
        (lu_p1 | (ret20 >= 0.30)) & (~is_yang) & (pct <= -5.0) & (vol_ratio >= 2.0)
    )

    out: dict[str, np.ndarray] = {}
    for spec in PATTERN_CATALOG:
        sig = np.nan_to_num(raw_signals[spec.pattern_id], nan=False).astype(bool)
        # Never fire in first 60 warmup bars
        sig[:60] = False
        out[spec.pattern_id] = _apply_cooldown(sig, spec.cooldown_days)
    return out
