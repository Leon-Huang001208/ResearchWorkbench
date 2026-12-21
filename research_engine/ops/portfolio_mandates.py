"""Phase 2 & 3 Deterministic Quant Engine: 7 MECE Native-Benchmark Model Portfolios.

Implements all 7 institutional MECE standard model portfolios on 100% native index and
macro-benchmark allocations (never using ETFs as primary protagonists):

Cross-Asset Layer (`cross_asset`):
1. `macro_tactical`      - 宏观大类资产战术配置 (ERP + macro cycle + market soil)
2. `all_weather`         - 全天候风险平价组合 (60D inverse-volatility 1/sigma)
3. `global_multi_asset`  - 全球多资产配置 (60D momentum + 1/sigma, <=35%/market cap)
4. `fixed_income_plus`   - 固收+ / 偏债稳健增强 (75%-85% bond+gold floor, 15%-25% low-vol equity)

Equity Structure Layer (`equity_structure`):
5. `equity_mixed`        - 偏股混合核心组合 (soil-dynamic equity core + bond/gold cushion)
6. `dividend_barbell`    - 红利+科技哑铃组合 (40%-60% dividend low-vol + 20%-40% STAR growth + buffer)
7. `sector_rotation`     - 纯权益行业轮动组合 (SW1 Top-4 prosperity/low-crowding/momentum,
                           Kill-Switch to 100% cash at fan_speed >= 80 or bear/bubble)

Design guarantees:
- ZERO imports of `app.research_web` (strictly complies with `layer-boundaries.json`).
- 100% deterministic, auditable math using local PIT SQLite + optional injected DataHub dicts.
- Never emits bare `"--"` or raw English regime enums in Chinese user-facing text fields.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from core.symbols import normalize_a_share_symbol
from research_engine import DB_PATH
from research_engine.features.market_regime_and_fan import normalize_regime_5state
from research_engine.ingest.lake_store import connect_research
from research_engine.knowledge.sw31_cycles import SW31_INDUSTRY_SPECS

log = logging.getLogger(__name__)

BEIJING_TZ_OFFSET = timedelta(hours=8)

# ---------------------------------------------------------------------------
# Unified semantic colors & regime translations (zero raw English enums)
# ---------------------------------------------------------------------------

REGIME_ZH_MAP: dict[str, str] = {
    "bull_main_wave": "右侧主升浪",
    "bull": "右侧主升浪",
    "rebound_rotation": "结构反弹轮动",
    "range_chop": "箱体震荡",
    "range": "箱体震荡",
    "bubble_overheat": "泡沫过热警戒",
    "bear_defensive": "熊市防御",
    "bear": "熊市防御",
}

ASSET_CLASS_ZH: dict[str, str] = {
    "equity": "权益",
    "bond": "利率债",
    "gold": "黄金",
    "cash": "现金货币",
}

WIND_LIGHT_THEMES: dict[str, dict[str, str]] = {
    "tailwind": {
        "code": "tailwind",
        "label": "顺风进攻",
        "short_label": "顺风",
        "color": "#EF4444",
        "badge_color": "red",
        "template": "red",
    },
    "caution": {
        "code": "caution",
        "label": "偏热控速",
        "short_label": "控速",
        "color": "#F59E0B",
        "badge_color": "orange",
        "template": "orange",
    },
    "neutral": {
        "code": "neutral",
        "label": "中性均衡",
        "short_label": "均衡",
        "color": "#38BDF8",
        "badge_color": "blue",
        "template": "blue",
    },
    "headwind": {
        "code": "headwind",
        "label": "逆风防守",
        "short_label": "防守",
        "color": "#64748B",
        "badge_color": "grey",
        "template": "grey",
    },
    "kill_switch": {
        "code": "kill_switch",
        "label": "熔断防守",
        "short_label": "熔断",
        "color": "#DC2626",
        "badge_color": "red",
        "template": "red",
    },
}

# Canonical native index & benchmark metadata (NO ETFs as protagonists!)
NATIVE_ASSET_META: dict[str, dict[str, str]] = {
    "000300.SH": {
        "name": "沪深300",
        "asset_class": "equity",
        "market": "CN",
        "asset_type": "index",
        "tracking_ref": "沪深300ETF (510300.SH)",
    },
    "000905.SH": {
        "name": "中证500",
        "asset_class": "equity",
        "market": "CN",
        "asset_type": "index",
        "tracking_ref": "中证500ETF (510500.SH)",
    },
    "000852.SH": {
        "name": "中证1000",
        "asset_class": "equity",
        "market": "CN",
        "asset_type": "index",
        "tracking_ref": "中证1000ETF (512100.SH)",
    },
    "000922.CSI": {
        "name": "中证红利",
        "asset_class": "equity",
        "market": "CN",
        "asset_type": "index",
        "tracking_ref": "红利ETF (510880.SH)",
    },
    "000680.SH": {
        "name": "科创综指",
        "asset_class": "equity",
        "market": "CN",
        "asset_type": "index",
        "tracking_ref": "科创50ETF (588000.SH)",
    },
    "399006.SZ": {
        "name": "创业板指",
        "asset_class": "equity",
        "market": "CN",
        "asset_type": "index",
        "tracking_ref": "创业板ETF (159915.SZ)",
    },
    "HSI.HK": {
        "name": "恒生指数",
        "asset_class": "equity",
        "market": "HK",
        "asset_type": "index",
        "tracking_ref": "恒生ETF (159920.SZ)",
    },
    "HSTECH.HK": {
        "name": "恒生科技",
        "asset_class": "equity",
        "market": "HK",
        "asset_type": "index",
        "tracking_ref": "恒生科技ETF (513180.SH)",
    },
    "IXIC.US": {
        "name": "纳斯达克",
        "asset_class": "equity",
        "market": "US",
        "asset_type": "index",
        "tracking_ref": "纳指ETF (513100.SH)",
    },
    "SPX.US": {
        "name": "标普500",
        "asset_class": "equity",
        "market": "US",
        "asset_type": "index",
        "tracking_ref": "标普500ETF (513500.SH)",
    },
    "GC.CMX": {
        "name": "COMEX黄金",
        "asset_class": "gold",
        "market": "GOLD",
        "asset_type": "benchmark",
        "tracking_ref": "黄金ETF (518880.SH)",
    },
    "CN_BOND_10Y": {
        "name": "10Y中国国债",
        "asset_class": "bond",
        "market": "BOND",
        "asset_type": "benchmark",
        "tracking_ref": "十年国债ETF (511260.SH)",
    },
    "US_BOND_10Y": {
        "name": "10Y美国国债",
        "asset_class": "bond",
        "market": "BOND",
        "asset_type": "benchmark",
        "tracking_ref": "美债基准收益率",
    },
    "CASH_CNY": {
        "name": "现金/货币基准",
        "asset_class": "cash",
        "market": "CASH",
        "asset_type": "benchmark",
        "tracking_ref": "银华日利 / 场内货币",
    },
}

# Known ETF-to-asset-class mapping strictly for personal holdings classification
_HOLDING_BOND_SYMBOLS: frozenset[str] = frozenset(
    {"511010.SH", "511090.SH", "511260.SH", "511380.SH", "CN_BOND_10Y", "US_BOND_10Y"}
)
_HOLDING_GOLD_SYMBOLS: frozenset[str] = frozenset(
    {"518880.SH", "159934.SZ", "159937.SZ", "GC.CMX", "AU0.FUT", "XAUUSD", "COMEXGC"}
)
_HOLDING_CASH_SYMBOLS: frozenset[str] = frozenset({"511880.SH", "511990.SH", "CASH_CNY", "CASH"})

SW1_BY_CODE: dict[str, Any] = {s.index_code: s for s in SW31_INDUSTRY_SPECS}
SW1_BY_NAME: dict[str, Any] = {s.name: s for s in SW31_INDUSTRY_SPECS}


@dataclass(frozen=True)
class MandateSpec:
    mandate_id: str
    name: str
    short_name: str
    group: str  # cross_asset | equity_structure
    group_zh: str
    positioning: str
    formula_summary: str
    kill_switch_rule: str
    aliases: tuple[str, ...]


MANDATE_SPECS: tuple[MandateSpec, ...] = (
    MandateSpec(
        mandate_id="macro_tactical",
        name="宏观大类资产战术配置",
        short_name="大类战术",
        group="cross_asset",
        group_zh="跨资产大类层",
        positioning="主动周期择时",
        formula_summary="ERP股债性价比 + 宏观周期信号 + 市场土壤分动态超低配股/债/金/现金",
        kill_switch_rule="熊市防御或泡沫温度 ≥85 时权益压至 ≤20%，切入10Y国债/黄金/现金盾",
        aliases=("macro_tactical", "macro", "大类战术", "宏观大类", "战术配置", "大类配置", "1"),
    ),
    MandateSpec(
        mandate_id="all_weather",
        name="全天候风险平价组合",
        short_name="全天候",
        group="cross_asset",
        group_zh="跨资产大类层",
        positioning="低波穿越",
        formula_summary="60日实现波动率倒数（1/σ）风险平价配置股票、10Y国债、COMEX黄金与现金",
        kill_switch_rule="单类资产波动飙升时按 1/σ 自动降权，泡沫/熊市下股票上限收紧至 ≤20%",
        aliases=("all_weather", "risk_parity", "全天候", "风险平价", "2"),
    ),
    MandateSpec(
        mandate_id="global_multi_asset",
        name="全球多资产配置",
        short_name="全球配置",
        group="cross_asset",
        group_zh="跨资产大类层",
        positioning="跨境分散",
        formula_summary="A股/港股/美股/黄金/利率债按 60日动量 × 波动率倒数加权，单市场硬上限 35%",
        kill_switch_rule="单一市场严格封顶 35%，负动量市场自动缩权至下限并由黄金/国债承接",
        aliases=("global_multi_asset", "global", "全球配置", "全球多资产", "跨境配置", "3"),
    ),
    MandateSpec(
        mandate_id="fixed_income_plus",
        name="固收+ / 偏债稳健增强",
        short_name="固收+",
        group="cross_asset",
        group_zh="跨资产大类层",
        positioning="绝对收益底仓",
        formula_summary="10Y国债+COMEX黄金底仓硬锁定 75%–85%，剩余 15%–25% 权益偏重低波红利",
        kill_switch_rule="任何环境债金底仓不低于 75%；熊市/过热时权益收紧至 15% 下限且偏向中证红利",
        aliases=("fixed_income_plus", "fi_plus", "固收+", "固收加", "偏债稳健", "4"),
    ),
    MandateSpec(
        mandate_id="equity_mixed",
        name="偏股混合核心组合",
        short_name="偏股混合",
        group="equity_structure",
        group_zh="偏股与权益结构层",
        positioning="动态择时权益",
        formula_summary="市场土壤分动态调节 60%–90% 权益中枢（成长/价值切换）+ 10%–40% 债金安全垫",
        kill_switch_rule="熊市防御或泡沫 ≥85 触发安全垫扩容，权益压缩至 45% 防守线并增配债金",
        aliases=("equity_mixed", "mixed", "偏股混合", "核心权益", "动态择时", "5"),
    ),
    MandateSpec(
        mandate_id="dividend_barbell",
        name="红利+科技哑铃组合",
        short_name="红利哑铃",
        group="equity_structure",
        group_zh="偏股与权益结构层",
        positioning="震荡市经典结构",
        formula_summary="左翼中证红利低波（40%–60%）+ 右翼科创综指/创业板高弹性（20%–40%）+ 债金缓冲",
        kill_switch_rule="电风扇 ≥75 或熊市/泡沫时右翼收至 20% 底线，左翼红利+债金缓冲升至 80%",
        aliases=("dividend_barbell", "barbell", "红利哑铃", "哑铃", "红利科技", "6"),
    ),
    MandateSpec(
        mandate_id="sector_rotation",
        name="纯权益行业轮动组合",
        short_name="行业轮动",
        group="equity_structure",
        group_zh="偏股与权益结构层",
        positioning="高弹性进攻",
        formula_summary="申万一级 31 行业按「景气度 + 低拥挤 + 动量」精选 Top 4 等权轮动",
        kill_switch_rule="电风扇轮动 ≥80 或熊市防御/泡沫 ≥85 触发硬熔断，100% 切现金防守",
        aliases=("sector_rotation", "rotation", "行业轮动", "板块轮动", "轮动", "7"),
    ),
)

MANDATE_ORDER: tuple[str, ...] = tuple(s.mandate_id for s in MANDATE_SPECS)
MANDATE_SPEC_BY_ID: dict[str, MandateSpec] = {s.mandate_id: s for s in MANDATE_SPECS}
DEFAULT_PINNED_MANDATES: tuple[str, ...] = (
    "macro_tactical",
    "global_multi_asset",
    "all_weather",
    "sector_rotation",
)

_MANDATE_ALIAS_INDEX: dict[str, str] = {}
for _spec in MANDATE_SPECS:
    for _alias in _spec.aliases:
        _MANDATE_ALIAS_INDEX[_alias.strip().lower()] = _spec.mandate_id
    _MANDATE_ALIAS_INDEX[_spec.name.strip().lower()] = _spec.mandate_id


def resolve_mandate_id(query: str | None) -> str | None:
    """Resolve canonical mandate_id from English ID, Chinese name/alias, or 1-7 index."""
    cleaned = str(query or "").strip().lower()
    if not cleaned:
        return None
    if cleaned in _MANDATE_ALIAS_INDEX:
        return _MANDATE_ALIAS_INDEX[cleaned]
    for alias, mid in _MANDATE_ALIAS_INDEX.items():
        if len(alias) >= 2 and (alias in cleaned or cleaned in alias):
            return mid
    return None


# ---------------------------------------------------------------------------
# Numeric & SQLite Helpers
# ---------------------------------------------------------------------------


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        out = float(val)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _normalize_weights_pct(raw_pcts: dict[str, float]) -> dict[str, float]:
    """Normalize non-negative weights so rounded 0.1% percentages sum to exactly 100.0."""
    clean = {
        k: max(0.0, float(v)) for k, v in raw_pcts.items() if _f(v) is not None and float(v) > 0
    }
    total = sum(clean.values())
    if total <= 1e-12:
        return {"CASH_CNY": 100.0}
    scaled = {k: v * 100.0 / total for k, v in clean.items()}
    rounded = {k: round(v, 1) for k, v in scaled.items()}
    # Adjust largest weight by rounding residual so sum == 100.0 exactly
    residual = round(100.0 - sum(rounded.values()), 1)
    if abs(residual) > 1e-9 and rounded:
        top_key = max(rounded, key=lambda k: rounded[k])
        rounded[top_key] = round(max(0.0, rounded[top_key] + residual), 1)
    return {k: v for k, v in rounded.items() if v > 0.0}


def _apply_market_cap(
    raw_weights: dict[str, float],
    market_by_symbol: dict[str, str],
    *,
    max_market_weight: float = 0.35,
) -> dict[str, float]:
    """Iteratively cap both each market's aggregate weight and each symbol at `max_market_weight`."""
    weights = {k: max(0.0, float(v)) for k, v in raw_weights.items() if float(v) > 0.0}
    if not weights:
        return {"CASH_CNY": 1.0}
    total = sum(weights.values())
    weights = {k: v / total for k, v in weights.items()}

    locked_markets: set[str] = set()
    for _ in range(12):
        market_sums: dict[str, float] = {}
        for sym, w in weights.items():
            mkt = market_by_symbol.get(sym, sym)
            market_sums[mkt] = market_sums.get(mkt, 0.0) + w

        excess_total = 0.0
        newly_locked = False
        for mkt, msum in market_sums.items():
            if msum > max_market_weight + 1e-9:
                scale = max_market_weight / msum
                for sym in list(weights):
                    if market_by_symbol.get(sym, sym) == mkt:
                        weights[sym] *= scale
                excess_total += msum - max_market_weight
                locked_markets.add(mkt)
                newly_locked = True

        if not newly_locked or excess_total <= 1e-9:
            break

        free_syms = [s for s in weights if market_by_symbol.get(s, s) not in locked_markets]
        free_sum = sum(weights[s] for s in free_syms)
        if free_sum <= 1e-12:
            # Spill any unabsorbable excess into CASH_CNY so market caps are NEVER breached
            weights["CASH_CNY"] = weights.get("CASH_CNY", 0.0) + excess_total
            market_by_symbol["CASH_CNY"] = "CASH"
            break
        for sym in free_syms:
            weights[sym] += excess_total * (weights[sym] / free_sum)

    tot = sum(weights.values())
    if tot > 1e-12:
        weights = {k: v / tot for k, v in weights.items()}
    return weights


def _compute_series_stats(
    closes: Sequence[float],
    *,
    is_yield: bool = False,
    bond_duration: float = 8.5,
    vol_floor_ann: float = 0.03,
) -> dict[str, float | None]:
    """Compute 20D/60D return and 60D annualized realized volatility from ascending closes."""
    vals = [float(x) for x in closes if _f(x) is not None and (is_yield or float(x) > 0)]
    if len(vals) < 2:
        return {
            "latest": vals[-1] if vals else None,
            "ret_20d_pct": None,
            "ret_60d_pct": None,
            "vol_60d_ann": None,
            "sample_days": len(vals),
        }

    tail = vals[-61:]
    rets: list[float] = []
    for i in range(1, len(tail)):
        if is_yield:
            # Bond price approximation: delta_P / P ~= -Duration * delta_yield_pct / 100
            dy = tail[i] - tail[i - 1]
            rets.append(-bond_duration * dy / 100.0)
        elif tail[i - 1] > 0:
            rets.append(tail[i] / tail[i - 1] - 1.0)

    if not rets:
        vol_ann = vol_floor_ann
    else:
        mean_r = sum(rets) / len(rets)
        var = sum((r - mean_r) ** 2 for r in rets) / max(1, len(rets) - 1)
        vol_ann = max(vol_floor_ann, math.sqrt(max(0.0, var)) * math.sqrt(252.0))

    if is_yield:
        ret_20d = (
            round(-bond_duration * (vals[-1] - vals[-21]), 2)
            if len(vals) >= 21
            else round(-bond_duration * (vals[-1] - vals[0]), 2)
        )
        ret_60d = (
            round(-bond_duration * (vals[-1] - vals[-61]), 2)
            if len(vals) >= 61
            else round(-bond_duration * (vals[-1] - vals[0]), 2)
        )
    else:
        ret_20d = (
            round((vals[-1] / vals[-21] - 1.0) * 100.0, 2)
            if len(vals) >= 21 and vals[-21] > 0
            else round((vals[-1] / vals[0] - 1.0) * 100.0, 2)
        )
        ret_60d = (
            round((vals[-1] / vals[-61] - 1.0) * 100.0, 2)
            if len(vals) >= 61 and vals[-61] > 0
            else round((vals[-1] / vals[0] - 1.0) * 100.0, 2)
        )

    return {
        "latest": vals[-1],
        "ret_20d_pct": ret_20d,
        "ret_60d_pct": ret_60d,
        "vol_60d_ann": round(vol_ann, 4),
        "sample_days": len(vals),
    }


def _query_symbol_closes(
    conn: sqlite3.Connection | None,
    symbol: str,
    *,
    as_of_date: str | None = None,
    limit: int = 80,
) -> tuple[list[float], bool]:
    """Return `(ascending_closes, is_yield)` from local PIT SQLite for a native benchmark."""
    if conn is None:
        return [], False

    is_yield = symbol in {"CN_BOND_10Y", "US_BOND_10Y"}
    date_filter = " AND trade_date <= ?" if as_of_date else ""
    macro_date_filter = " AND business_date <= ?" if as_of_date else ""
    date_params: tuple[Any, ...] = (as_of_date,) if as_of_date else ()

    if is_yield:
        # Prefer bond_daily_raw yield/close or macro_series_pit yield series
        if _table_exists(conn, "macro_series_pit"):
            rows = conn.execute(
                f"""
                SELECT value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL{macro_date_filter}
                ORDER BY business_date DESC LIMIT ?
                """,
                (symbol, *date_params, limit),
            ).fetchall()
            vals = [float(r[0]) for r in reversed(rows) if _f(r[0]) is not None]
            if len(vals) >= 5:
                return vals, True
        if _table_exists(conn, "bond_daily_raw"):
            rows = conn.execute(
                f"""
                SELECT close FROM bond_daily_raw
                WHERE symbol = ? AND close IS NOT NULL{date_filter}
                ORDER BY trade_date DESC LIMIT ?
                """,
                (symbol, *date_params, limit),
            ).fetchall()
            vals = [float(r[0]) for r in reversed(rows) if _f(r[0]) is not None]
            if len(vals) >= 5:
                return vals, True
        return [], True

    # Native index / commodity from bars_daily_raw
    if _table_exists(conn, "bars_daily_raw"):
        rows = conn.execute(
            f"""
            SELECT close FROM bars_daily_raw
            WHERE symbol = ? AND close IS NOT NULL{date_filter}
            ORDER BY trade_date DESC LIMIT ?
            """,
            (symbol, *date_params, limit),
        ).fetchall()
        vals = [float(r[0]) for r in reversed(rows) if _f(r[0]) is not None and float(r[0]) > 0]
        if len(vals) >= 10:
            return vals, False

    # Gold fallback chain: GC.CMX -> AU0.FUT (derivatives_daily_raw) -> CN_SGE_GOLD_SPOT
    if symbol == "GC.CMX":
        if _table_exists(conn, "derivatives_daily_raw"):
            rows = conn.execute(
                f"""
                SELECT close FROM derivatives_daily_raw
                WHERE symbol = 'AU0.FUT' AND close IS NOT NULL{date_filter}
                ORDER BY trade_date DESC LIMIT ?
                """,
                (*date_params, limit),
            ).fetchall()
            vals = [float(r[0]) for r in reversed(rows) if _f(r[0]) is not None and float(r[0]) > 0]
            if len(vals) >= 10:
                return vals, False
        if _table_exists(conn, "macro_series_pit"):
            rows = conn.execute(
                f"""
                SELECT value FROM macro_series_pit
                WHERE series_id = 'CN_SGE_GOLD_SPOT' AND value IS NOT NULL{macro_date_filter}
                ORDER BY business_date DESC LIMIT ?
                """,
                (*date_params, limit),
            ).fetchall()
            vals = [float(r[0]) for r in reversed(rows) if _f(r[0]) is not None and float(r[0]) > 0]
            if len(vals) >= 10:
                return vals, False

    return [], False


def _load_market_context(
    conn: sqlite3.Connection | None,
    *,
    as_of_date: str | None = None,
    market_context: dict[str, Any] | None = None,
    macro_signals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble deterministic soil, ERP, macro, and style context from SQLite + injected dicts."""
    ctx: dict[str, Any] = {
        "as_of_date": as_of_date or (datetime.now(UTC) + BEIJING_TZ_OFFSET).date().isoformat(),
        "regime": "range_chop",
        "soil_score": 50.0,
        "fan_speed": 50.0,
        "bubble_temp": 45.0,
        "erp_spread": 4.2,
        "growth_vs_value_20d": 0.0,
        "large_vs_small_20d": 0.0,
        "cn_bond_10y": 1.8,
        "pmi_mfg": None,
        "m1_m2_scissors": None,
        "macro_equity_anchor": None,
        "macro_bond_anchor": None,
        "macro_gold_anchor": None,
        "macro_cash_anchor": None,
        "macro_cycle_score": 0.0,
        "source_mode": "default_fallback",
    }

    if conn is not None:
        if _table_exists(conn, "market_regime_daily"):
            q = (
                "SELECT * FROM market_regime_daily WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1"
                if as_of_date
                else "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
            )
            row = conn.execute(q, (as_of_date,) if as_of_date else ()).fetchone()
            if row is not None:
                d = dict(row)
                ctx["as_of_date"] = str(d.get("trade_date") or ctx["as_of_date"])
                ctx["regime"] = normalize_regime_5state(str(d.get("regime_label") or "range_chop"))
                details = {}
                if d.get("details_json"):
                    try:
                        details = json.loads(str(d["details_json"]))
                    except (TypeError, ValueError):
                        details = {}
                soil = _f(details.get("soil_score"))
                if soil is None:
                    soil = _f(d.get("trend_score"))
                if soil is not None:
                    ctx["soil_score"] = soil
                fan = _f(d.get("fan_rotation_speed"))
                if fan is not None:
                    ctx["fan_speed"] = fan
                bub = _f(d.get("bubble_temp_score"))
                if bub is not None:
                    ctx["bubble_temp"] = bub
                erp = _f(d.get("erp_spread"))
                if erp is not None:
                    ctx["erp_spread"] = erp
                gvv = _f(d.get("growth_vs_value_20d"))
                if gvv is not None:
                    ctx["growth_vs_value_20d"] = gvv
                lvs = _f(d.get("large_vs_small_20d"))
                if lvs is not None:
                    ctx["large_vs_small_20d"] = lvs
                cn10 = _f(details.get("cn_bond_10y"))
                if cn10 is not None:
                    ctx["cn_bond_10y"] = cn10
                ctx["source_mode"] = "pit_sqlite"

        if _table_exists(conn, "macro_allocation_signals"):
            q = (
                "SELECT * FROM macro_allocation_signals WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1"
                if as_of_date
                else "SELECT * FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
            )
            mrow = conn.execute(q, (as_of_date,) if as_of_date else ()).fetchone()
            if mrow is not None:
                md = dict(mrow)
                ctx["macro_equity_anchor"] = _f(md.get("equity_weight"))
                ctx["macro_bond_anchor"] = _f(md.get("bond_weight"))
                ctx["macro_gold_anchor"] = _f(md.get("gold_weight"))
                ctx["macro_cash_anchor"] = _f(md.get("cash_weight"))

        if _table_exists(conn, "macro_series_pit"):
            for sid, key in (
                ("CN_PMI_MFG", "pmi_mfg"),
                ("CN_M1_M2_SCISSORS", "m1_m2_scissors"),
                ("CN_BOND_10Y", "cn_bond_10y"),
            ):
                q = (
                    "SELECT value FROM macro_series_pit WHERE series_id = ? AND value IS NOT NULL AND business_date <= ? ORDER BY business_date DESC LIMIT 1"
                    if as_of_date
                    else "SELECT value FROM macro_series_pit WHERE series_id = ? AND value IS NOT NULL ORDER BY business_date DESC LIMIT 1"
                )
                params = (sid, as_of_date) if as_of_date else (sid,)
                r = conn.execute(q, params).fetchone()
                if r is not None and _f(r[0]) is not None:
                    ctx[key] = float(r[0])

    # Apply injected overrides cleanly
    if isinstance(market_context, dict):
        if market_context.get("as_of_date"):
            ctx["as_of_date"] = str(market_context["as_of_date"])
        if market_context.get("regime") or market_context.get("regime_label"):
            ctx["regime"] = normalize_regime_5state(
                str(market_context.get("regime") or market_context.get("regime_label"))
            )
        for src_k, dst_k in (
            ("soil_score", "soil_score"),
            ("trend_score", "soil_score"),
            ("fan_speed", "fan_speed"),
            ("fan_rotation_speed", "fan_speed"),
            ("bubble_temp", "bubble_temp"),
            ("bubble_temp_score", "bubble_temp"),
            ("erp_spread", "erp_spread"),
            ("erp", "erp_spread"),
            ("growth_vs_value_20d", "growth_vs_value_20d"),
            ("large_vs_small_20d", "large_vs_small_20d"),
            ("cn_bond_10y", "cn_bond_10y"),
        ):
            val = _f(market_context.get(src_k))
            if val is not None:
                ctx[dst_k] = val
        ctx["source_mode"] = "injected_and_sqlite"

    if isinstance(macro_signals, dict):
        for src_k, dst_k in (
            ("erp_spread", "erp_spread"),
            ("erp", "erp_spread"),
            ("pmi_mfg", "pmi_mfg"),
            ("m1_m2_scissors", "m1_m2_scissors"),
            ("macro_cycle_score", "macro_cycle_score"),
            ("cycle_score", "macro_cycle_score"),
            ("equity_weight", "macro_equity_anchor"),
            ("bond_weight", "macro_bond_anchor"),
            ("gold_weight", "macro_gold_anchor"),
            ("cash_weight", "macro_cash_anchor"),
        ):
            val = _f(macro_signals.get(src_k))
            if val is not None:
                ctx[dst_k] = val

    # Derive deterministic macro_cycle_score in [-1.0, +1.0] if not explicitly injected
    if not (
        isinstance(macro_signals, dict)
        and (
            _f(macro_signals.get("macro_cycle_score")) is not None
            or _f(macro_signals.get("cycle_score")) is not None
        )
    ):
        cycle_parts: list[float] = []
        if ctx["pmi_mfg"] is not None:
            cycle_parts.append(_clamp((float(ctx["pmi_mfg"]) - 50.0) / 3.0, -1.0, 1.0))
        if ctx["m1_m2_scissors"] is not None:
            cycle_parts.append(_clamp((float(ctx["m1_m2_scissors"]) + 2.0) / 6.0, -1.0, 1.0))
        ctx["macro_cycle_score"] = (
            round(sum(cycle_parts) / len(cycle_parts), 3) if cycle_parts else 0.0
        )

    return ctx


def _load_prev_snapshot_weights(
    conn: sqlite3.Connection | None,
    mandate_id: str,
    as_of_date: str,
) -> tuple[dict[str, float] | None, str | None]:
    """Read most recent prior snapshot from `portfolio_mandate_snapshots` if table exists."""
    if conn is None or not _table_exists(conn, "portfolio_mandate_snapshots"):
        return None, None
    try:
        row = conn.execute(
            """
            SELECT as_of_date, weights_json FROM portfolio_mandate_snapshots
            WHERE mandate_id = ? AND as_of_date < ?
            ORDER BY as_of_date DESC LIMIT 1
            """,
            (mandate_id, as_of_date),
        ).fetchone()
    except sqlite3.Error as exc:
        log.warning("mandate_snapshot_query_failed mandate=%s error=%s", mandate_id, exc)
        return None, None
    if row is None or not row[1]:
        return None, None
    try:
        parsed = json.loads(str(row[1]))
    except (TypeError, ValueError):
        return None, None
    return _coerce_weight_map_pct(parsed), str(row[0])


def _find_prev_weekly_pit_date(
    conn: sqlite3.Connection | None,
    as_of_date: str,
) -> str | None:
    """Find the latest PIT trading date at least 5 calendar days before `as_of_date`."""
    if conn is None or not as_of_date or not _table_exists(conn, "market_regime_daily"):
        return None
    try:
        dt = datetime.strptime(as_of_date[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    cutoff = (dt - timedelta(days=5)).isoformat()
    try:
        row = conn.execute(
            """
            SELECT MAX(trade_date) FROM market_regime_daily
            WHERE trade_date <= ?
            """,
            (cutoff,),
        ).fetchone()
    except sqlite3.Error as exc:
        log.warning("mandate_prev_pit_date_query_failed as_of=%s error=%s", as_of_date, exc)
        return None
    val = str(row[0]) if row and row[0] else None
    return val if (val and val < as_of_date[:10]) else None


def _coerce_weight_map_pct(raw: Any) -> dict[str, float] | None:
    """Accept dict[symbol, pct_or_fraction] or list[{symbol, weight_pct|weight}] -> dict[sym, pct]."""
    if raw is None:
        return None
    out: dict[str, float] = {}
    if isinstance(raw, dict):
        # Could be full mandate payload containing "weights"
        if isinstance(raw.get("weights"), list):
            return _coerce_weight_map_pct(raw["weights"])
        vals = [(str(k), _f(v)) for k, v in raw.items()]
        nums = [v for _, v in vals if v is not None and v >= 0]
        is_fraction = bool(nums) and max(nums) <= 1.01 and sum(nums) <= 1.05
        for k, v in vals:
            if v is None or v < 0:
                continue
            out[k] = round(v * 100.0, 2) if is_fraction else round(v, 2)
        return out
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict) or not item.get("symbol"):
                continue
            sym = str(item["symbol"])
            wp = _f(item.get("weight_pct"))
            if wp is None:
                wf = _f(item.get("weight"))
                if wf is not None:
                    wp = wf * 100.0 if wf <= 1.01 else wf
            if wp is not None and wp >= 0:
                out[sym] = round(wp, 2)
        return out
    return None


def _build_weight_rows(
    weights_pct: dict[str, float],
    *,
    extra_meta: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build sorted, 100%-native allocation entries with display names and asset classes."""
    rows: list[dict[str, Any]] = []
    em = extra_meta or {}
    for sym, wpct in weights_pct.items():
        if wpct <= 0.0:
            continue
        meta = dict(NATIVE_ASSET_META.get(sym) or {})
        if sym in SW1_BY_CODE:
            spec = SW1_BY_CODE[sym]
            meta.setdefault("name", spec.name)
            meta.setdefault("asset_class", "equity")
            meta.setdefault("market", "CN_SW1")
            meta.setdefault("asset_type", "sector")
            meta.setdefault("tracking_ref", f"申万一级行业指数 ({sym})")
        if sym in em:
            meta.update(em[sym])
        ac = str(meta.get("asset_class") or "equity")
        rows.append(
            {
                "symbol": sym,
                "name": str(meta.get("name") or sym),
                "asset_class": ac,
                "asset_class_zh": ASSET_CLASS_ZH.get(ac, "权益"),
                "market": str(meta.get("market") or "CN"),
                "asset_type": str(meta.get("asset_type") or "index"),
                "weight_pct": round(float(wpct), 1),
                "weight": round(float(wpct) / 100.0, 4),
                "tracking_ref": str(meta.get("tracking_ref") or ""),
                "rationale": str(meta.get("rationale") or ""),
            }
        )
    rows.sort(key=lambda x: (-x["weight_pct"], x["symbol"]))
    return rows


def _aggregate_asset_classes(weight_rows: Sequence[dict[str, Any]]) -> dict[str, float]:
    totals = {"equity": 0.0, "bond": 0.0, "gold": 0.0, "cash": 0.0}
    for row in weight_rows:
        ac = str(row.get("asset_class") or "equity")
        if ac not in totals:
            totals[ac] = 0.0
        totals[ac] += float(row.get("weight_pct") or 0.0)
    return {k: round(v, 1) for k, v in totals.items()}


# ---------------------------------------------------------------------------
# Pure Rebalance Diff & Holdings Deviation Engines
# ---------------------------------------------------------------------------


def compute_rebalance_diff(
    prev_weights: dict[str, float] | list[dict[str, Any]] | None,
    curr_weights: dict[str, float] | list[dict[str, Any]],
    *,
    threshold_pct: float = 1.0,
    name_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compute real weekly rebalance diff (`prev -> curr`, `delta_pct`, `action` in 加仓/减仓/维持)."""
    curr_map = _coerce_weight_map_pct(curr_weights) or {}
    prev_map = _coerce_weight_map_pct(prev_weights)
    has_prev = prev_map is not None and len(prev_map) > 0
    names = dict(name_map or {})
    if isinstance(curr_weights, list):
        for item in curr_weights:
            if isinstance(item, dict) and item.get("symbol") and item.get("name"):
                names.setdefault(str(item["symbol"]), str(item["name"]))
    if isinstance(prev_weights, list):
        for item in prev_weights:
            if isinstance(item, dict) and item.get("symbol") and item.get("name"):
                names.setdefault(str(item["symbol"]), str(item["name"]))

    all_syms = sorted(
        set(curr_map.keys()) | (set(prev_map.keys()) if has_prev and prev_map else set()),
        key=lambda s: (-curr_map.get(s, 0.0), -(prev_map.get(s, 0.0) if prev_map else 0.0), s),
    )

    rows: list[dict[str, Any]] = []
    turnover_sum = 0.0
    add_count = 0
    cut_count = 0
    hold_count = 0

    for sym in all_syms:
        cw = round(float(curr_map.get(sym, 0.0)), 1)
        pw = round(float(prev_map.get(sym, 0.0)), 1) if (has_prev and prev_map is not None) else cw
        delta = round(cw - pw, 1)
        if not has_prev:
            action = "维持"
            hold_count += 1
        elif delta >= threshold_pct:
            action = "加仓"
            add_count += 1
        elif delta <= -threshold_pct:
            action = "减仓"
            cut_count += 1
        else:
            action = "维持"
            hold_count += 1
        turnover_sum += abs(delta)
        disp = (
            names.get(sym)
            or (NATIVE_ASSET_META.get(sym) or {}).get("name")
            or (SW1_BY_CODE[sym].name if sym in SW1_BY_CODE else sym)
        )
        rows.append(
            {
                "symbol": sym,
                "name": disp,
                "prev_weight_pct": pw,
                "curr_weight_pct": cw,
                "delta_pct": delta,
                "action": action,
            }
        )

    one_way_turnover = round(turnover_sum / 2.0, 1) if has_prev else 0.0

    # Derive plain-Chinese weekly direction summary
    if not has_prev:
        direction = "首次建仓基准"
    elif add_count == 0 and cut_count == 0:
        direction = "仓位维持不变"
    else:
        eq_delta = sum(
            r["delta_pct"]
            for r in rows
            if (NATIVE_ASSET_META.get(r["symbol"], {}).get("asset_class") == "equity")
            or (r["symbol"] in SW1_BY_CODE)
        )
        if eq_delta >= 3.0:
            direction = f"加仓权益 {eq_delta:+.1f}%"
        elif eq_delta <= -3.0:
            direction = f"防御减权益 {eq_delta:+.1f}%"
        else:
            direction = f"结构换仓（单边换手 {one_way_turnover:.1f}%）"

    return {
        "has_prev_snapshot": has_prev,
        "one_way_turnover_pct": one_way_turnover,
        "add_count": add_count,
        "cut_count": cut_count,
        "hold_count": hold_count,
        "summary_direction": direction,
        "items": rows,
    }


def _classify_holding_asset(
    symbol: str,
    explicit_asset_class: str | None,
    explicit_sector: str | None,
    dim_meta: dict[str, tuple[str, str, str]],
) -> tuple[str, str, str]:
    """Return `(asset_class, sector_sw1, display_name)` for a personal holding."""
    raw = str(symbol or "").strip().upper()
    norm = raw
    if raw not in NATIVE_ASSET_META and raw not in SW1_BY_CODE:
        norm = normalize_a_share_symbol(raw)

    name_from_db = ""
    sec_from_db = ""
    atype_from_db = ""
    if norm in dim_meta:
        name_from_db, atype_from_db, sec_from_db = dim_meta[norm]
    elif raw in dim_meta:
        name_from_db, atype_from_db, sec_from_db = dim_meta[raw]

    if explicit_asset_class in {"equity", "bond", "gold", "cash"}:
        ac = explicit_asset_class
    elif raw in _HOLDING_BOND_SYMBOLS or norm in _HOLDING_BOND_SYMBOLS or atype_from_db == "bond":
        ac = "bond"
    elif raw in _HOLDING_GOLD_SYMBOLS or norm in _HOLDING_GOLD_SYMBOLS:
        ac = "gold"
    elif raw in _HOLDING_CASH_SYMBOLS or norm in _HOLDING_CASH_SYMBOLS:
        ac = "cash"
    elif raw in NATIVE_ASSET_META:
        ac = NATIVE_ASSET_META[raw]["asset_class"]
    else:
        ac = "equity"

    sector = str(explicit_sector or sec_from_db or "").strip()
    if not sector:
        if raw in SW1_BY_CODE:
            sector = SW1_BY_CODE[raw].name
        elif ac == "bond":
            sector = "利率债"
        elif ac == "gold":
            sector = "黄金避险"
        elif ac == "cash":
            sector = "现金货币"
        elif raw in NATIVE_ASSET_META:
            sector = "宽基指数"
        else:
            sector = "未归类权益"

    disp = name_from_db or (NATIVE_ASSET_META.get(raw) or {}).get("name") or raw
    return ac, sector, disp


def compute_holdings_deviation(
    holdings: Sequence[dict[str, Any]] | None,
    target_mandate: dict[str, Any],
    *,
    db_path: Path | None = None,
    tolerance_pct: float = 5.0,
    sector_concentration_limit_pct: float = 40.0,
) -> dict[str, Any]:
    """Compare personal real holdings vs target mandate by asset class and SW1 sector."""
    target_ac = dict(
        target_mandate.get("asset_class_weights")
        or _aggregate_asset_classes(target_mandate.get("weights") or [])
    )
    for k in ("equity", "bond", "gold", "cash"):
        target_ac.setdefault(k, 0.0)

    target_equity_cap = round(float(target_ac.get("equity", 0.0)), 1)
    mandate_name = str(target_mandate.get("name") or target_mandate.get("mandate_id") or "目标组合")

    items = [h for h in (holdings or []) if isinstance(h, dict) and h.get("symbol")]
    if not items:
        return {
            "is_empty_portfolio": True,
            "mandate_id": target_mandate.get("mandate_id", ""),
            "mandate_name": mandate_name,
            "valuation_basis": "空仓",
            "real_asset_weights": {"equity": 0.0, "bond": 0.0, "gold": 0.0, "cash": 100.0},
            "target_asset_weights": target_ac,
            "asset_class_diffs": [
                {
                    "asset_class": ac,
                    "asset_class_zh": ASSET_CLASS_ZH[ac],
                    "real_pct": 100.0 if ac == "cash" else 0.0,
                    "target_pct": round(float(target_ac.get(ac, 0.0)), 1),
                    "delta_pct": round(
                        (100.0 if ac == "cash" else 0.0) - float(target_ac.get(ac, 0.0)), 1
                    ),
                    "status": (
                        "达标"
                        if abs((100.0 if ac == "cash" else 0.0) - float(target_ac.get(ac, 0.0)))
                        <= tolerance_pct
                        else ("超配" if ac == "cash" else "低配")
                    ),
                }
                for ac in ("equity", "bond", "gold", "cash")
            ],
            "equity_deviation_pct": round(-target_equity_cap, 1),
            "sector_weights": [],
            "sector_diffs": [],
            "concentration_warnings": [],
            "summary_text": f"当前空仓（现金 100%），{mandate_name}建议权益上限 {target_equity_cap:.1f}%，可按纪律分批建仓。",
        }

    # Lookup dim_assets metadata if db_path provided
    dim_meta: dict[str, tuple[str, str, str]] = {}
    if db_path is not None and Path(db_path).is_file():
        try:
            with connect_research(db_path=Path(db_path), readonly=True) as conn:
                if _table_exists(conn, "dim_assets"):
                    syms = set()
                    for h in items:
                        s = str(h["symbol"]).strip().upper()
                        syms.add(s)
                        syms.add(normalize_a_share_symbol(s))
                    placeholders = ",".join("?" for _ in syms)
                    rows = conn.execute(
                        f"SELECT symbol, name, asset_type, sector_sw1 FROM dim_assets WHERE symbol IN ({placeholders})",
                        tuple(syms),
                    ).fetchall()
                    for r in rows:
                        dim_meta[str(r["symbol"])] = (
                            str(r["name"] or r["symbol"]),
                            str(r["asset_type"] or ""),
                            str(r["sector_sw1"] or ""),
                        )
        except sqlite3.Error as exc:
            log.warning("holdings_dim_lookup_failed error=%s", exc)

    # Determine holding weights (market_value / amount / shares*price, else explicit equal-weight)
    raw_values: list[float | None] = []
    for h in items:
        mv = _f(h.get("market_value")) or _f(h.get("amount")) or _f(h.get("cost_amount"))
        if mv is None:
            sh = _f(h.get("shares")) or _f(h.get("quantity"))
            px = (
                _f(h.get("current_price"))
                or _f(h.get("price"))
                or _f(h.get("avg_cost"))
                or _f(h.get("cost"))
            )
            if sh is not None and px is not None and sh > 0 and px > 0:
                mv = sh * px
        if mv is None:
            w_direct = _f(h.get("weight_pct")) or _f(h.get("weight"))
            if w_direct is not None and w_direct > 0:
                mv = w_direct
        raw_values.append(mv if (mv is not None and mv > 0) else None)

    has_all_mv = all(v is not None for v in raw_values)
    if has_all_mv:
        values = [float(v) for v in raw_values if v is not None]
        basis = "市值加权"
    else:
        values = [1.0] * len(items)
        basis = "等权估算"

    total_val = sum(values) or 1.0
    real_ac = {"equity": 0.0, "bond": 0.0, "gold": 0.0, "cash": 0.0}
    sector_real: dict[str, float] = {}

    for h, val in zip(items, values, strict=True):
        w_pct = val * 100.0 / total_val
        ac, sector, _ = _classify_holding_asset(
            str(h["symbol"]),
            str(h.get("asset_class") or "").strip().lower() or None,
            str(h.get("sector_sw1") or h.get("sector") or "").strip() or None,
            dim_meta,
        )
        real_ac[ac] = real_ac.get(ac, 0.0) + w_pct
        if ac == "equity":
            sector_real[sector] = sector_real.get(sector, 0.0) + w_pct

    real_ac = {k: round(v, 1) for k, v in real_ac.items()}
    ac_diffs: list[dict[str, Any]] = []
    for ac in ("equity", "bond", "gold", "cash"):
        rp = real_ac.get(ac, 0.0)
        tp = round(float(target_ac.get(ac, 0.0)), 1)
        delta = round(rp - tp, 1)
        status = "达标" if abs(delta) <= tolerance_pct else ("超配" if delta > 0 else "低配")
        ac_diffs.append(
            {
                "asset_class": ac,
                "asset_class_zh": ASSET_CLASS_ZH[ac],
                "real_pct": rp,
                "target_pct": tp,
                "delta_pct": delta,
                "status": status,
            }
        )

    # Target SW1 sector map (populated for sector_rotation or any SW1-weighted mandate)
    sector_target: dict[str, float] = {}
    for wrow in target_mandate.get("weights") or []:
        sym = str(wrow.get("symbol") or "")
        if sym in SW1_BY_CODE:
            sname = SW1_BY_CODE[sym].name
            sector_target[sname] = sector_target.get(sname, 0.0) + float(
                wrow.get("weight_pct") or 0.0
            )

    sector_weights_list = [
        {"sector": sec, "real_pct": round(pct, 1)}
        for sec, pct in sorted(sector_real.items(), key=lambda x: -x[1])
    ]
    concentration_warnings = [
        f"单一行业「{sec}」占比 {pct:.1f}%，超过 {sector_concentration_limit_pct:.0f}% 集中度警戒线"
        for sec, pct in sorted(sector_real.items(), key=lambda x: -x[1])
        if pct > sector_concentration_limit_pct and sec not in {"宽基指数", "未归类权益"}
    ]

    all_sectors = sorted(
        set(sector_real.keys()) | set(sector_target.keys()),
        key=lambda s: (-(sector_real.get(s, 0.0) + sector_target.get(s, 0.0)), s),
    )
    sector_diffs = [
        {
            "sector": sec,
            "real_pct": round(sector_real.get(sec, 0.0), 1),
            "target_pct": round(sector_target.get(sec, 0.0), 1),
            "delta_pct": round(sector_real.get(sec, 0.0) - sector_target.get(sec, 0.0), 1),
        }
        for sec in all_sectors
    ]

    eq_delta = round(real_ac.get("equity", 0.0) - target_equity_cap, 1)
    if eq_delta > tolerance_pct:
        eq_hint = f"权益超配 {eq_delta:+.1f}%（高于目标上限，建议逢高控仓）"
    elif eq_delta < -tolerance_pct:
        eq_hint = f"权益低配 {eq_delta:+.1f}%（防御充足，回踩可按纪律补仓）"
    else:
        eq_hint = f"权益偏离 {eq_delta:+.1f}%（处于目标±{tolerance_pct:.0f}%合规区间）"

    summary = (
        f"实盘权益 {real_ac.get('equity', 0.0):.1f}%（{basis}） vs {mandate_name}目标 "
        f"{target_equity_cap:.1f}%：{eq_hint}"
    )

    return {
        "is_empty_portfolio": False,
        "mandate_id": target_mandate.get("mandate_id", ""),
        "mandate_name": mandate_name,
        "valuation_basis": basis,
        "real_asset_weights": real_ac,
        "target_asset_weights": target_ac,
        "asset_class_diffs": ac_diffs,
        "equity_deviation_pct": eq_delta,
        "sector_weights": sector_weights_list,
        "sector_diffs": sector_diffs,
        "concentration_warnings": concentration_warnings,
        "summary_text": summary,
    }


# ---------------------------------------------------------------------------
# Individual 7 MECE Portfolio Computation Functions
# ---------------------------------------------------------------------------


def _compute_macro_tactical(
    ctx: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any], dict[str, Any], str]:
    """① Macro Tactical: ERP + macro cycle signals + market soil active tilt."""
    regime = ctx["regime"]
    soil = float(ctx["soil_score"])
    erp = float(ctx["erp_spread"])
    bub = float(ctx["bubble_temp"])
    lvs = float(ctx["large_vs_small_20d"])
    cycle = float(ctx["macro_cycle_score"])

    # Baseline from macro_allocation_signals if present, else neutral 40/30/15/15
    eq_base = float(ctx["macro_equity_anchor"] or 0.40) * 100.0
    bond_base = float(ctx["macro_bond_anchor"] or 0.30) * 100.0
    gold_base = float(ctx["macro_gold_anchor"] or 0.15) * 100.0
    cash_base = float(ctx["macro_cash_anchor"] or 0.15) * 100.0
    base_tot = eq_base + bond_base + gold_base + cash_base
    if base_tot > 0:
        eq_base, bond_base, gold_base, cash_base = (
            eq_base * 100.0 / base_tot,
            bond_base * 100.0 / base_tot,
            gold_base * 100.0 / base_tot,
            cash_base * 100.0 / base_tot,
        )

    # 1. ERP tilt
    if erp >= 5.5:
        erp_tilt = 12.0
    elif erp >= 4.0:
        erp_tilt = 6.0
    elif erp <= 2.0:
        erp_tilt = -12.0
    elif erp <= 3.0:
        erp_tilt = -6.0
    else:
        erp_tilt = 0.0

    # 2. Soil & regime tilt
    regime_tilt_map = {
        "bull_main_wave": 16.0,
        "rebound_rotation": 7.0,
        "range_chop": 0.0,
        "bubble_overheat": -24.0,
        "bear_defensive": -28.0,
    }
    soil_tilt = regime_tilt_map.get(regime, 0.0) + (soil - 50.0) * 0.20

    # 3. Macro cycle tilt
    macro_tilt = cycle * 8.0

    kill_triggered = regime in {"bear_defensive", "bubble_overheat"} or bub >= 85.0
    eq_cap = 20.0 if kill_triggered else 75.0
    eq_floor = 10.0 if kill_triggered else 15.0
    eq_pct = _clamp(eq_base + erp_tilt + soil_tilt + macro_tilt, eq_floor, eq_cap)

    rem = max(0.0, 100.0 - eq_pct)
    # Allocate defensive sleeve among bond, gold, cash
    if kill_triggered:
        bond_share, gold_share, cash_share = 0.45, 0.30, 0.25
    elif cycle < -0.2:
        bond_share, gold_share, cash_share = 0.52, 0.28, 0.20
    elif cycle > 0.2:
        bond_share, gold_share, cash_share = 0.40, 0.35, 0.25
    else:
        bond_share, gold_share, cash_share = 0.48, 0.30, 0.22

    # Split equity between large-cap (000300.SH) and mid-cap (000905.SH)
    large_ratio = _clamp(0.60 + lvs * 0.015, 0.40, 0.80)
    raw = {
        "000300.SH": eq_pct * large_ratio,
        "000905.SH": eq_pct * (1.0 - large_ratio),
        "CN_BOND_10Y": rem * bond_share,
        "GC.CMX": rem * gold_share,
        "CASH_CNY": rem * cash_share,
    }
    weights_pct = _normalize_weights_pct(raw)

    kill_switch = {
        "triggered": kill_triggered,
        "level": "hard" if kill_triggered else "normal",
        "rule": MANDATE_SPEC_BY_ID["macro_tactical"].kill_switch_rule,
        "reason": (
            f"土壤进入{REGIME_ZH_MAP.get(regime, '防御状态')}（泡沫 {bub:.1f}），权益上限压缩至 ≤20%"
            if kill_triggered
            else "宏观测度与土壤均在常态运行区间"
        ),
    }
    wind = (
        "kill_switch"
        if kill_triggered
        else ("tailwind" if eq_pct >= 55.0 else ("neutral" if eq_pct >= 35.0 else "headwind"))
    )
    audit = {
        "formula": "equity = clamp(base + erp_tilt + soil_tilt + macro_tilt, floor, cap)",
        "erp_spread_pct": round(erp, 2),
        "erp_tilt_pct": round(erp_tilt, 1),
        "soil_score": round(soil, 1),
        "soil_tilt_pct": round(soil_tilt, 1),
        "macro_cycle_score": round(cycle, 3),
        "macro_tilt_pct": round(macro_tilt, 1),
        "large_cap_share": round(large_ratio, 2),
    }
    return weights_pct, kill_switch, audit, wind


def _compute_all_weather(
    conn: sqlite3.Connection | None,
    ctx: dict[str, Any],
    *,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, float], dict[str, Any], dict[str, Any], str]:
    """② All-Weather Risk Parity: 60D inverse realized volatility (1/sigma)."""
    as_of = ctx["as_of_date"]
    regime = ctx["regime"]
    bub = float(ctx["bubble_temp"])

    default_vols = {
        "000300.SH": 0.19,
        "CN_BOND_10Y": 0.055,
        "GC.CMX": 0.145,
    }
    vols: dict[str, float] = {}
    sample_days: dict[str, int] = {}

    for sym, fallback_vol in default_vols.items():
        injected_vol = _f(((live_quotes or {}).get(sym) or {}).get("vol_60d_ann"))
        if injected_vol is not None and injected_vol > 0:
            vols[sym] = max(0.035, injected_vol)
            sample_days[sym] = 60
            continue
        closes, is_yield = _query_symbol_closes(conn, sym, as_of_date=as_of, limit=75)
        stats = _compute_series_stats(
            closes,
            is_yield=is_yield,
            vol_floor_ann=0.045 if sym == "CN_BOND_10Y" else 0.06,
        )
        vols[sym] = float(stats["vol_60d_ann"] or fallback_vol)
        sample_days[sym] = int(stats["sample_days"] or 0)

    # Pure inverse volatility weights on the 3 risky assets + 10% structural cash buffer
    inv_vols = {sym: 1.0 / max(v, 0.035) for sym, v in vols.items()}
    inv_sum = sum(inv_vols.values()) or 1.0
    cash_pct = 12.0 if (regime in {"bear_defensive", "bubble_overheat"} or bub >= 85.0) else 10.0
    risk_budget = 100.0 - cash_pct

    raw_eq = risk_budget * (inv_vols["000300.SH"] / inv_sum)
    raw_bond = risk_budget * (inv_vols["CN_BOND_10Y"] / inv_sum)
    raw_gold = risk_budget * (inv_vols["GC.CMX"] / inv_sum)

    # Apply institutional risk-parity guardrails so low-vol bond does not crowd out gold/equity
    kill_triggered = regime in {"bear_defensive", "bubble_overheat"} or bub >= 85.0
    eq_cap = 20.0 if kill_triggered else 35.0
    eq_pct = _clamp(raw_eq, 10.0, eq_cap)
    gold_pct = _clamp(raw_gold, 14.0, 30.0)
    bond_pct = _clamp(raw_bond, 35.0, 62.0)

    weights_pct = _normalize_weights_pct(
        {
            "000300.SH": eq_pct,
            "CN_BOND_10Y": bond_pct,
            "GC.CMX": gold_pct,
            "CASH_CNY": cash_pct,
        }
    )

    kill_switch = {
        "triggered": kill_triggered,
        "level": "soft" if kill_triggered else "normal",
        "rule": MANDATE_SPEC_BY_ID["all_weather"].kill_switch_rule,
        "reason": (
            "防御土壤触发股票上限 ≤20%，其余按 1/σ 风险平价均衡配比"
            if kill_triggered
            else "按 60 日实现波动率倒数 1/σ 正常运行"
        ),
    }
    wind = "caution" if kill_triggered else "neutral"
    audit = {
        "formula": "w_i ∝ 1 / sigma_60d_i (bounded institutional risk parity + 10% cash buffer)",
        "vol_60d_ann_pct": {k: round(v * 100.0, 2) for k, v in vols.items()},
        "inv_vol_raw": {k: round(v, 3) for k, v in inv_vols.items()},
        "sample_days": sample_days,
    }
    return weights_pct, kill_switch, audit, wind


def _compute_global_multi_asset(
    conn: sqlite3.Connection | None,
    ctx: dict[str, Any],
    *,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, float], dict[str, Any], dict[str, Any], str]:
    """③ Global Multi-Asset: 60D momentum + 1/sigma, strictly capped at 35% per market."""
    as_of = ctx["as_of_date"]
    # 5 distinct global markets with 6 native benchmarks (each market capped at <= 35%)
    universe: tuple[tuple[str, str, float, float], ...] = (
        ("000300.SH", "CN", 2.0, 0.19),
        ("HSI.HK", "HK", 3.0, 0.22),
        ("IXIC.US", "US", 6.0, 0.20),
        ("GC.CMX", "GOLD", 5.0, 0.145),
        ("CN_BOND_10Y", "BOND", 2.0, 0.055),
        ("US_BOND_10Y", "BOND", 1.5, 0.085),
    )

    raw_scores: dict[str, float] = {}
    market_map: dict[str, str] = {}
    metrics_audit: dict[str, dict[str, float | int]] = {}

    for sym, mkt, fallback_ret60, fallback_vol in universe:
        market_map[sym] = mkt
        q = (live_quotes or {}).get(sym) or {}
        inj_ret60 = _f(q.get("ret_60d_pct"))
        inj_vol = _f(q.get("vol_60d_ann"))

        if inj_ret60 is not None and inj_vol is not None and inj_vol > 0:
            ret60 = inj_ret60
            vol_ann = max(0.045, inj_vol)
            days = 60
        else:
            closes, is_yield = _query_symbol_closes(conn, sym, as_of_date=as_of, limit=75)
            stats = _compute_series_stats(
                closes,
                is_yield=is_yield,
                vol_floor_ann=0.05 if mkt == "BOND" else 0.07,
            )
            ret60 = float(
                inj_ret60
                if inj_ret60 is not None
                else (stats["ret_60d_pct"] if stats["ret_60d_pct"] is not None else fallback_ret60)
            )
            vol_ann = float(
                max(0.045, inj_vol)
                if (inj_vol is not None and inj_vol > 0)
                else (stats["vol_60d_ann"] or fallback_vol)
            )
            days = int(stats["sample_days"] or 0)

        # Momentum factor: smoothly maps [-25%, +30%] -> [0.15, 1.50]
        mom_factor = _clamp(0.65 + ret60 / 35.0, 0.15, 1.50)
        # Risk-adjusted score: momentum / vol^0.85 (prevents ultra-low bond vol from dominating)
        score = mom_factor / (max(vol_ann, 0.045) ** 0.85)
        raw_scores[sym] = score
        metrics_audit[sym] = {
            "market": mkt,
            "ret_60d_pct": round(ret60, 2),
            "vol_60d_ann_pct": round(vol_ann * 100.0, 2),
            "mom_factor": round(mom_factor, 3),
            "sample_days": days,
        }

    # Apply strict 35% per-market cap via iterative water-filling
    capped = _apply_market_cap(raw_scores, market_map, max_market_weight=0.35)
    weights_pct = _normalize_weights_pct({k: v * 100.0 for k, v in capped.items()})

    # Re-verify strict <=35.0% per-market cap after 0.1% rounding
    mkt_totals: dict[str, float] = {}
    for sym, wp in weights_pct.items():
        mkt = market_map.get(sym, "CASH")
        mkt_totals[mkt] = round(mkt_totals.get(mkt, 0.0) + wp, 1)
    for mkt, mtot in list(mkt_totals.items()):
        if mtot > 35.0 and mkt != "CASH":
            excess = round(mtot - 35.0, 1)
            mkt_syms = [s for s in weights_pct if market_map.get(s) == mkt]
            top_s = max(mkt_syms, key=lambda s: weights_pct[s])
            weights_pct[top_s] = round(weights_pct[top_s] - excess, 1)
            weights_pct["CASH_CNY"] = round(weights_pct.get("CASH_CNY", 0.0) + excess, 1)
            mkt_totals[mkt] = 35.0
            mkt_totals["CASH"] = round(mkt_totals.get("CASH", 0.0) + excess, 1)

    usdcnh_val = _f(((live_quotes or {}).get("USDCNH") or {}).get("price"))
    neg_markets = [
        m
        for m in ("CN", "HK", "US")
        if any(
            metrics_audit[s]["market"] == m and float(metrics_audit[s]["ret_60d_pct"]) < -5.0
            for s in metrics_audit
        )
    ]
    kill_switch = {
        "triggered": len(neg_markets) >= 2,
        "level": "soft" if len(neg_markets) >= 2 else "normal",
        "rule": MANDATE_SPEC_BY_ID["global_multi_asset"].kill_switch_rule,
        "reason": (
            f"多地权益动量转负（{', '.join(neg_markets)}），权重自动向黄金与利率债倾斜"
            if len(neg_markets) >= 2
            else "单市场严格封顶 35%，跨市场分散结构正常"
        ),
    }
    eq_tot = sum(
        wp
        for sym, wp in weights_pct.items()
        if (NATIVE_ASSET_META.get(sym) or {}).get("asset_class") == "equity"
    )
    wind = "tailwind" if eq_tot >= 58.0 else ("neutral" if eq_tot >= 42.0 else "headwind")
    audit = {
        "formula": "raw_i = clamp(0.65 + ret60_i/35, 0.15, 1.50) / sigma_60d_i^0.85; per_market_cap <= 35%",
        "per_market_weights_pct": mkt_totals,
        "max_market_cap_pct": 35.0,
        "usdcnh_ref": usdcnh_val,
        "assets": metrics_audit,
    }
    return weights_pct, kill_switch, audit, wind


def _compute_fixed_income_plus(
    ctx: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any], dict[str, Any], str]:
    """④ Fixed Income+: Strictly 75%-85% bond+gold floor, 15%-25% low-vol dividend equity."""
    regime = ctx["regime"]
    soil = float(ctx["soil_score"])
    erp = float(ctx["erp_spread"])
    bub = float(ctx["bubble_temp"])

    kill_triggered = regime in {"bear_defensive", "bubble_overheat"} or bub >= 85.0
    if kill_triggered:
        eq_pct = 15.0
    else:
        # Smooth mapping within [15%, 25%] driven by soil & ERP
        soil_component = _clamp((soil - 30.0) / 50.0, 0.0, 1.0) * 7.0
        erp_component = _clamp((erp - 2.5) / 3.5, 0.0, 1.0) * 3.0
        eq_pct = round(_clamp(15.0 + soil_component + erp_component, 15.0, 25.0), 1)

    defensive_pct = round(100.0 - eq_pct, 1)  # Guaranteed in [75.0%, 85.0%]!
    # Bond dominates (~78% of defensive sleeve), gold provides inflation/tail hedge (~22%)
    gold_share = 0.24 if kill_triggered else 0.20
    gold_pct = round(defensive_pct * gold_share, 1)
    bond_pct = round(defensive_pct - gold_pct, 1)

    # Equity sleeve tilts heavily to low-vol high-dividend (000922.CSI)
    div_share = 0.80 if (kill_triggered or regime == "range_chop") else 0.65
    div_pct = round(eq_pct * div_share, 1)
    core_pct = round(eq_pct - div_pct, 1)

    weights_pct = _normalize_weights_pct(
        {
            "CN_BOND_10Y": bond_pct,
            "GC.CMX": gold_pct,
            "000922.CSI": div_pct,
            "000300.SH": core_pct,
        }
    )

    bg_floor = round(weights_pct.get("CN_BOND_10Y", 0.0) + weights_pct.get("GC.CMX", 0.0), 1)
    kill_switch = {
        "triggered": kill_triggered,
        "level": "soft" if kill_triggered else "normal",
        "rule": MANDATE_SPEC_BY_ID["fixed_income_plus"].kill_switch_rule,
        "reason": (
            f"防御土壤触发权益收紧至 15% 下限，债金底仓抬升至 {bg_floor:.1f}%"
            if kill_triggered
            else f"债金底仓锁定 {bg_floor:.1f}%（合规 75%–85% 区间），低波红利做收益增强"
        ),
    }
    wind = "caution" if kill_triggered else ("tailwind" if eq_pct >= 22.0 else "neutral")
    audit = {
        "formula": "bond+gold = clamp(100 - eq, 75, 85); eq = clamp(15 + soil_term + erp_term, 15, 25)",
        "bond_plus_gold_pct": bg_floor,
        "equity_sleeve_pct": round(100.0 - bg_floor, 1),
        "dividend_share_of_equity": div_share,
    }
    return weights_pct, kill_switch, audit, wind


def _compute_equity_mixed(
    ctx: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any], dict[str, Any], str]:
    """⑤ Equity Mixed Core: Upgrades `pit_allocate` soil-dynamic equity timing + growth/value tilt."""
    regime = ctx["regime"]
    soil = float(ctx["soil_score"])
    bub = float(ctx["bubble_temp"])
    gvv = float(ctx["growth_vs_value_20d"])

    kill_triggered = regime in {"bear_defensive", "bubble_overheat"} or bub >= 85.0
    if kill_triggered:
        eq_pct = 45.0 if regime == "bear_defensive" else 50.0
    elif regime == "bull_main_wave":
        eq_pct = round(_clamp(80.0 + (soil - 65.0) * 0.4, 80.0, 90.0), 1)
    elif regime == "rebound_rotation":
        eq_pct = round(_clamp(72.0 + (soil - 50.0) * 0.35, 70.0, 82.0), 1)
    else:
        # range_chop: 60% - 72%
        eq_pct = round(_clamp(60.0 + (soil - 35.0) * 0.35, 60.0, 72.0), 1)

    cushion_pct = round(100.0 - eq_pct, 1)
    # Growth vs Value internal equity split driven by 20D style spread
    growth_share = _clamp(0.42 + gvv * 0.025, 0.20, 0.65)
    if kill_triggered:
        growth_share = min(growth_share, 0.25)
    value_share = 1.0 - growth_share

    raw = {
        "000300.SH": eq_pct * value_share * 0.65,
        "000922.CSI": eq_pct * value_share * 0.35,
        "399006.SZ": eq_pct * growth_share * 0.55,
        "000680.SH": eq_pct * growth_share * 0.45,
        "CN_BOND_10Y": cushion_pct * 0.60,
        "GC.CMX": cushion_pct * 0.25,
        "CASH_CNY": cushion_pct * 0.15,
    }
    weights_pct = _normalize_weights_pct(raw)

    kill_switch = {
        "triggered": kill_triggered,
        "level": "hard" if kill_triggered else "normal",
        "rule": MANDATE_SPEC_BY_ID["equity_mixed"].kill_switch_rule,
        "reason": (
            f"土壤处于{REGIME_ZH_MAP.get(regime, '防御')}（泡沫 {bub:.1f}），权益主动压缩至 {eq_pct:.1f}% 并增配债金垫"
            if kill_triggered
            else f"土壤分 {soil:.1f} 驱动动态权益中枢 {eq_pct:.1f}%（成长占比 {growth_share * 100:.0f}%）"
        ),
    }
    wind = (
        "kill_switch"
        if kill_triggered
        else ("tailwind" if regime in {"bull_main_wave", "rebound_rotation"} else "neutral")
    )
    audit = {
        "formula": "soil-dynamic equity core (60%-90% normal, 45%-50% defensive) + growth_vs_value_20d tilt",
        "soil_score": round(soil, 1),
        "regime_zh": REGIME_ZH_MAP.get(regime, "箱体震荡"),
        "equity_target_pct": eq_pct,
        "growth_share_of_equity": round(growth_share, 2),
        "growth_vs_value_20d": round(gvv, 2),
    }
    return weights_pct, kill_switch, audit, wind


def _compute_dividend_barbell(
    ctx: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any], dict[str, Any], str]:
    """⑥ Dividend + STAR Tech Barbell: Left 40%-60% dividend low-vol + Right 20%-40% STAR growth + buffer."""
    regime = ctx["regime"]
    soil = float(ctx["soil_score"])
    fan = float(ctx["fan_speed"])
    bub = float(ctx["bubble_temp"])
    gvv = float(ctx["growth_vs_value_20d"])

    kill_triggered = regime in {"bear_defensive", "bubble_overheat"} or bub >= 85.0 or fan >= 75.0
    if kill_triggered:
        left_wing = 52.0  # 中证红利
        right_wing = 20.0  # 科创/创业板收至底线
        buffer_pct = 28.0
    elif regime == "bull_main_wave" and gvv >= 2.0:
        left_wing = 42.0
        right_wing = 40.0
        buffer_pct = 18.0
    elif gvv <= -3.0 or soil < 45.0:
        left_wing = 56.0
        right_wing = 22.0
        buffer_pct = 22.0
    else:
        # Balanced classic barbell
        right_wing = round(_clamp(30.0 + gvv * 1.2 + (soil - 50.0) * 0.2, 22.0, 38.0), 1)
        left_wing = round(_clamp(50.0 - (right_wing - 30.0) * 0.6, 42.0, 58.0), 1)
        buffer_pct = round(max(10.0, 100.0 - left_wing - right_wing), 1)

    raw = {
        "000922.CSI": left_wing,
        "000680.SH": right_wing * 0.65,
        "399006.SZ": right_wing * 0.35,
        "CN_BOND_10Y": buffer_pct * 0.55,
        "GC.CMX": buffer_pct * 0.30,
        "CASH_CNY": buffer_pct * 0.15,
    }
    weights_pct = _normalize_weights_pct(raw)

    kill_switch = {
        "triggered": kill_triggered,
        "level": "soft" if kill_triggered else "normal",
        "rule": MANDATE_SPEC_BY_ID["dividend_barbell"].kill_switch_rule,
        "reason": (
            f"高轮动/防御环境（电风扇 {fan:.1f} · {REGIME_ZH_MAP.get(regime, '防御')}），右翼成长收至 20% 底线"
            if kill_triggered
            else f"哑铃平衡：左翼红利 {left_wing:.0f}% + 右翼科创成长 {right_wing:.0f}% + 防御缓冲 {buffer_pct:.0f}%"
        ),
    }
    wind = (
        "caution"
        if kill_triggered
        else ("tailwind" if regime in {"range_chop", "rebound_rotation"} else "neutral")
    )
    audit = {
        "formula": "left_dividend(40%-60%) + right_star_growth(20%-40%) + bond_gold_cash_buffer(10%-30%)",
        "left_wing_pct": round(weights_pct.get("000922.CSI", 0.0), 1),
        "right_wing_pct": round(
            weights_pct.get("000680.SH", 0.0) + weights_pct.get("399006.SZ", 0.0), 1
        ),
        "buffer_pct": round(
            weights_pct.get("CN_BOND_10Y", 0.0)
            + weights_pct.get("GC.CMX", 0.0)
            + weights_pct.get("CASH_CNY", 0.0),
            1,
        ),
        "fan_speed": round(fan, 1),
    }
    return weights_pct, kill_switch, audit, wind


def _rank_sw1_sectors_for_rotation(
    conn: sqlite3.Connection | None,
    *,
    as_of_date: str,
    sector_overrides: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Rank SW1 industries by prosperity + low-crowding + momentum deterministically."""
    if sector_overrides:
        ranked = sorted(
            sector_overrides,
            key=lambda x: float(x.get("composite_score") or 0.0),
            reverse=True,
        )
        return ranked

    if conn is None or not _table_exists(conn, "bars_daily_raw"):
        return []

    # Load optional institutional rotation_signals_daily enrichment (matched by Chinese display_name)
    rot_by_name: dict[str, dict[str, float]] = {}
    if _table_exists(conn, "rotation_signals_daily"):
        try:
            r_rows = conn.execute(
                """
                SELECT target_code, odds_score, trend_score, crowding_score, composite_score, extra_json
                FROM rotation_signals_daily
                WHERE target_type IN ('sw1', 'citic_industry')
                  AND trade_date = (
                      SELECT MAX(trade_date) FROM rotation_signals_daily
                      WHERE target_type IN ('sw1', 'citic_industry') AND trade_date <= ?
                  )
                """,
                (as_of_date,),
            ).fetchall()
            for r in r_rows:
                ex = {}
                if r["extra_json"]:
                    try:
                        ex = json.loads(str(r["extra_json"]))
                    except (TypeError, ValueError):
                        ex = {}
                nm = str(ex.get("display_name") or "").strip()
                if not nm:
                    continue
                rot_by_name[nm] = {
                    "prosperity_score": _f(ex.get("prosperity_score"))
                    or _f(r["composite_score"])
                    or 0.0,
                    "crowding_score": _f(r["crowding_score"]) or 0.0,
                    "trend_score": _f(r["trend_score"]) or 0.0,
                }
        except sqlite3.Error as exc:
            log.warning("rotation_signals_query_failed error=%s", exc)

    rows = conn.execute(
        """
        SELECT symbol, trade_date, close, amount
        FROM bars_daily_raw
        WHERE asset_type = 'sw1' AND close IS NOT NULL AND trade_date <= ?
        ORDER BY symbol, trade_date DESC
        """,
        (as_of_date,),
    ).fetchall()

    by_sym: dict[str, list[tuple[float, float]]] = {}
    for r in rows:
        sym = str(r["symbol"])
        lst = by_sym.setdefault(sym, [])
        if len(lst) < 65:
            c = _f(r["close"])
            if c is not None and c > 0:
                lst.append((c, _f(r["amount"]) or 0.0))

    raw_items: list[dict[str, Any]] = []
    for sym, desc_pts in by_sym.items():
        if len(desc_pts) < 10:
            continue
        asc = list(reversed(desc_pts))
        closes = [p[0] for p in asc]
        amts = [p[1] for p in asc]
        c0 = closes[-1]
        ret20 = (
            (c0 / closes[-21] - 1.0) * 100.0
            if len(closes) >= 21
            else (c0 / closes[0] - 1.0) * 100.0
        )
        ret60 = (
            (c0 / closes[-61] - 1.0) * 100.0
            if len(closes) >= 61
            else (c0 / closes[0] - 1.0) * 100.0
        )
        ma20 = sum(closes[-20:]) / len(closes[-20:])
        ma60 = sum(closes[-60:]) / len(closes[-60:])
        trend_above = (1.0 if c0 > ma20 else -0.5) + (1.0 if c0 > ma60 else -0.5)

        # Amount crowding proxy when rotation_signals_daily doesn't cover the sector
        avg5_amt = sum(amts[-5:]) / max(1, len(amts[-5:]))
        avg60_amt = sum(amts[-60:]) / max(1, len(amts[-60:]))
        amt_ratio = (avg5_amt / avg60_amt) if avg60_amt > 0 else 1.0

        spec = SW1_BY_CODE.get(sym)
        name = spec.name if spec else sym
        rot = rot_by_name.get(name) or {}

        crowding = (
            float(rot["crowding_score"]) if "crowding_score" in rot else (amt_ratio - 1.0) * 1.5
        )
        prosperity_raw = (
            float(rot["prosperity_score"])
            if "prosperity_score" in rot
            else (ret60 * 0.15 + trend_above)
        )

        # Deterministic composite: 40% prosperity + 35% momentum/trend + 25% low-crowding
        mom_score = _clamp(50.0 + ret20 * 1.6 + ret60 * 0.6 + trend_above * 8.0, 0.0, 100.0)
        prosp_score = _clamp(50.0 + prosperity_raw * 6.0, 0.0, 100.0)
        low_crowd_score = _clamp(65.0 - crowding * 20.0, 0.0, 100.0)
        composite = round(0.40 * prosp_score + 0.35 * mom_score + 0.25 * low_crowd_score, 2)

        raw_items.append(
            {
                "symbol": sym,
                "name": name,
                "ret_20d_pct": round(ret20, 2),
                "ret_60d_pct": round(ret60, 2),
                "crowding_score": round(crowding, 2),
                "prosperity_score": round(prosp_score, 1),
                "momentum_score": round(mom_score, 1),
                "low_crowding_score": round(low_crowd_score, 1),
                "composite_score": composite,
            }
        )

    raw_items.sort(key=lambda x: (-x["composite_score"], x["symbol"]))
    return raw_items


def _compute_sector_rotation(
    conn: sqlite3.Connection | None,
    ctx: dict[str, Any],
    *,
    sector_overrides: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, float], dict[str, Any], dict[str, Any], str, dict[str, dict[str, Any]]]:
    """⑦ SW1 Sector Rotation: Top-4 prosperity+low-crowding+momentum; Kill-Switch at fan>=80 or bear."""
    as_of = ctx["as_of_date"]
    regime = ctx["regime"]
    fan = float(ctx["fan_speed"])
    bub = float(ctx["bubble_temp"])

    ranked = _rank_sw1_sectors_for_rotation(
        conn, as_of_date=as_of, sector_overrides=sector_overrides
    )
    top4 = ranked[:4]

    kill_reasons: list[str] = []
    if fan >= 80.0:
        kill_reasons.append(f"电风扇轮动速度 {fan:.1f} ≥ 80 警戒线")
    if regime in {"bear_defensive", "bubble_overheat"}:
        kill_reasons.append(f"市场土壤处于{REGIME_ZH_MAP.get(regime, '防御状态')}")
    if bub >= 85.0:
        kill_reasons.append(f"泡沫温度 {bub:.1f} ≥ 85 熔断线")

    kill_triggered = bool(kill_reasons)
    extra_meta: dict[str, dict[str, Any]] = {}

    if kill_triggered or not top4:
        weights_pct = {"CASH_CNY": 100.0}
        reason = (
            "触发行业轮动硬熔断（" + "；".join(kill_reasons) + "），强制 100% 切换现金防守"
            if kill_triggered
            else "研究湖缺少申万一级行业截面数据，暂切 100% 现金待数据补齐"
        )
        kill_switch = {
            "triggered": True,
            "level": "hard",
            "rule": MANDATE_SPEC_BY_ID["sector_rotation"].kill_switch_rule,
            "reason": reason,
        }
        wind = "kill_switch"
    else:
        raw = {item["symbol"]: 25.0 for item in top4}
        weights_pct = _normalize_weights_pct(raw)
        for item in top4:
            extra_meta[item["symbol"]] = {
                "name": item["name"],
                "asset_class": "equity",
                "market": "CN_SW1",
                "asset_type": "sector",
                "rationale": (
                    f"景气 {item['prosperity_score']:.0f} · 低拥挤 {item['low_crowding_score']:.0f} · "
                    f"20日 {item['ret_20d_pct']:+.1f}%"
                ),
            }
        kill_switch = {
            "triggered": False,
            "level": "normal",
            "rule": MANDATE_SPEC_BY_ID["sector_rotation"].kill_switch_rule,
            "reason": f"电风扇 {fan:.1f} < 80 且土壤允许轮动，等权配置 Top 4 申万一级行业",
        }
        wind = (
            "tailwind"
            if regime in {"bull_main_wave", "rebound_rotation"} and fan < 70.0
            else "caution" if fan >= 70.0 else "neutral"
        )

    audit = {
        "formula": "0.40*prosperity + 0.35*momentum + 0.25*low_crowding; Top-4 equal weight; Kill-Switch at fan>=80 or bear/bubble",
        "fan_speed": round(fan, 1),
        "regime_zh": REGIME_ZH_MAP.get(regime, "箱体震荡"),
        "ranked_top_sectors": top4,
        "total_sectors_evaluated": len(ranked),
    }
    return weights_pct, kill_switch, audit, wind, extra_meta


# ---------------------------------------------------------------------------
# Public Entrypoints
# ---------------------------------------------------------------------------


def evaluate_mandate(
    mandate_id: str,
    *,
    db_path: Path = DB_PATH,
    as_of_date: str | None = None,
    market_context: dict[str, Any] | None = None,
    live_quotes: dict[str, dict[str, Any]] | None = None,
    macro_signals: dict[str, Any] | None = None,
    prev_weights: dict[str, float] | list[dict[str, Any]] | None = None,
    holdings: Sequence[dict[str, Any]] | None = None,
    sector_overrides: list[dict[str, Any]] | None = None,
    _allow_pit_prev_fallback: bool = True,
) -> dict[str, Any]:
    """Evaluate a single standard model portfolio with weights, rebalance diff, Kill-Switch & deviation."""
    resolved = resolve_mandate_id(mandate_id)
    if resolved is None:
        raise ValueError(f"unknown_mandate_id:{mandate_id!r}")
    spec = MANDATE_SPEC_BY_ID[resolved]

    with ExitStack() as stack:
        conn: sqlite3.Connection | None = None
        if db_path and Path(db_path).is_file():
            conn = stack.enter_context(connect_research(db_path=Path(db_path), readonly=True))

        ctx = _load_market_context(
            conn,
            as_of_date=as_of_date,
            market_context=market_context,
            macro_signals=macro_signals,
        )
        eff_as_of = str(ctx["as_of_date"])

        extra_meta: dict[str, dict[str, Any]] = {}
        if resolved == "macro_tactical":
            weights_pct, kill_switch, audit, wind_code = _compute_macro_tactical(ctx)
        elif resolved == "all_weather":
            weights_pct, kill_switch, audit, wind_code = _compute_all_weather(
                conn, ctx, live_quotes=live_quotes
            )
        elif resolved == "global_multi_asset":
            weights_pct, kill_switch, audit, wind_code = _compute_global_multi_asset(
                conn, ctx, live_quotes=live_quotes
            )
        elif resolved == "fixed_income_plus":
            weights_pct, kill_switch, audit, wind_code = _compute_fixed_income_plus(ctx)
        elif resolved == "equity_mixed":
            weights_pct, kill_switch, audit, wind_code = _compute_equity_mixed(ctx)
        elif resolved == "dividend_barbell":
            weights_pct, kill_switch, audit, wind_code = _compute_dividend_barbell(ctx)
        else:
            weights_pct, kill_switch, audit, wind_code, extra_meta = _compute_sector_rotation(
                conn, ctx, sector_overrides=sector_overrides
            )

        weight_rows = _build_weight_rows(weights_pct, extra_meta=extra_meta)
        ac_weights = _aggregate_asset_classes(weight_rows)

        # Previous snapshot lookup if prev_weights not explicitly injected;
        # fall back to deterministic PIT evaluation from ~1 week prior so diffs are live.
        prev_snapshot_date: str | None = None
        eff_prev = prev_weights
        if eff_prev is None:
            eff_prev, prev_snapshot_date = _load_prev_snapshot_weights(conn, resolved, eff_as_of)
        if (
            eff_prev is None
            and _allow_pit_prev_fallback
            and conn is not None
            and market_context is None
            and live_quotes is None
            and macro_signals is None
            and sector_overrides is None
        ):
            prev_pit_dt = _find_prev_weekly_pit_date(conn, eff_as_of)
            if prev_pit_dt:
                try:
                    prev_eval = evaluate_mandate(
                        resolved,
                        db_path=db_path,
                        as_of_date=prev_pit_dt,
                        _allow_pit_prev_fallback=False,
                    )
                    if prev_eval.get("available") and prev_eval.get("weights_map_pct"):
                        eff_prev = prev_eval["weights_map_pct"]
                        prev_snapshot_date = str(prev_eval.get("as_of_date") or prev_pit_dt)
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "mandate_pit_prev_fallback_failed mandate=%s prev=%s error=%s",
                        resolved,
                        prev_pit_dt,
                        exc,
                    )

        name_map = {r["symbol"]: r["name"] for r in weight_rows}
        rebalance_diff = compute_rebalance_diff(eff_prev, weight_rows, name_map=name_map)
        rebalance_diff["prev_snapshot_date"] = prev_snapshot_date

        wind_theme = dict(WIND_LIGHT_THEMES.get(wind_code, WIND_LIGHT_THEMES["neutral"]))
        regime_zh = REGIME_ZH_MAP.get(ctx["regime"], "箱体震荡")

        # Actionable underlying native benchmarks for 1-click index/sector diagnosis buttons
        diagnosable_underlyings = [
            {
                "symbol": r["symbol"],
                "name": r["name"],
                "asset_type": r["asset_type"],
                "weight_pct": r["weight_pct"],
            }
            for r in weight_rows
            if r["symbol"] != "CASH_CNY"
        ][:4]

        payload: dict[str, Any] = {
            "available": True,
            "mandate_id": spec.mandate_id,
            "name": spec.name,
            "short_name": spec.short_name,
            "group": spec.group,
            "group_zh": spec.group_zh,
            "positioning": spec.positioning,
            "formula_summary": spec.formula_summary,
            "as_of_date": eff_as_of,
            "regime_zh": regime_zh,
            "soil_score": round(float(ctx["soil_score"]), 1),
            "fan_speed": round(float(ctx["fan_speed"]), 1),
            "bubble_temp": round(float(ctx["bubble_temp"]), 1),
            "erp_spread": round(float(ctx["erp_spread"]), 2),
            "wind_light": wind_theme,
            "kill_switch": kill_switch,
            "weights": weight_rows,
            "weights_map_pct": {r["symbol"]: r["weight_pct"] for r in weight_rows},
            "asset_class_weights": ac_weights,
            "equity_cap_pct": ac_weights.get("equity", 0.0),
            "rebalance_diff": rebalance_diff,
            "diagnosable_underlyings": diagnosable_underlyings,
            "formula_audit": audit,
            "spec": asdict(spec),
            "holdings_deviation": None,
        }

        if holdings is not None:
            payload["holdings_deviation"] = compute_holdings_deviation(
                holdings,
                payload,
                db_path=db_path,
            )

        return payload


def evaluate_all_mandates(
    *,
    db_path: Path = DB_PATH,
    as_of_date: str | None = None,
    market_context: dict[str, Any] | None = None,
    live_quotes: dict[str, dict[str, Any]] | None = None,
    macro_signals: dict[str, Any] | None = None,
    prev_snapshots: dict[str, dict[str, float] | list[dict[str, Any]]] | None = None,
    holdings: Sequence[dict[str, Any]] | None = None,
    default_mandate: str = "equity_mixed",
    pinned_mandates: Sequence[str] | None = None,
    sector_overrides: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate all 7 MECE standard model portfolios and build the Weekly 7-Mandate Switchboard."""
    resolved_default = resolve_mandate_id(default_mandate) or "equity_mixed"
    mandates: dict[str, dict[str, Any]] = {}
    matrix_rows: list[dict[str, Any]] = []

    for mid in MANDATE_ORDER:
        res = evaluate_mandate(
            mid,
            db_path=db_path,
            as_of_date=as_of_date,
            market_context=market_context,
            live_quotes=live_quotes,
            macro_signals=macro_signals,
            prev_weights=(prev_snapshots or {}).get(mid),
            holdings=holdings if mid == resolved_default else None,
            sector_overrides=sector_overrides if mid == "sector_rotation" else None,
        )
        mandates[mid] = res
        ac = res["asset_class_weights"]
        matrix_rows.append(
            {
                "mandate_id": mid,
                "name": res["name"],
                "short_name": res["short_name"],
                "group": res["group"],
                "group_zh": res["group_zh"],
                "is_default": mid == resolved_default,
                "equity_pct": ac.get("equity", 0.0),
                "bond_pct": ac.get("bond", 0.0),
                "gold_pct": ac.get("gold", 0.0),
                "cash_pct": ac.get("cash", 0.0),
                "allocation_summary": (
                    f"股{ac.get('equity', 0.0):.0f}/债{ac.get('bond', 0.0):.0f}/"
                    f"金{ac.get('gold', 0.0):.0f}/现{ac.get('cash', 0.0):.0f}"
                ),
                "rebalance_direction": res["rebalance_diff"]["summary_direction"],
                "wind_light": res["wind_light"],
                "kill_switch_triggered": bool(res["kill_switch"]["triggered"]),
            }
        )

    pins = [
        m
        for m in (resolve_mandate_id(x) for x in (pinned_mandates or DEFAULT_PINNED_MANDATES))
        if m is not None
    ]
    if len(pins) < 4:
        for fallback in DEFAULT_PINNED_MANDATES:
            if fallback not in pins:
                pins.append(fallback)
            if len(pins) == 4:
                break
    pins = pins[:4]

    anchor = mandates[resolved_default]
    return {
        "available": True,
        "as_of_date": anchor["as_of_date"],
        "regime_zh": anchor["regime_zh"],
        "soil_score": anchor["soil_score"],
        "fan_speed": anchor["fan_speed"],
        "bubble_temp": anchor["bubble_temp"],
        "default_mandate_id": resolved_default,
        "default_mandate": anchor,
        "pinned_mandates": [
            {
                "mandate_id": pid,
                "short_name": MANDATE_SPEC_BY_ID[pid].short_name,
                "name": MANDATE_SPEC_BY_ID[pid].name,
            }
            for pid in pins
        ],
        "matrix_rows": matrix_rows,
        "mandates": mandates,
    }


__all__ = [
    "ASSET_CLASS_ZH",
    "DEFAULT_PINNED_MANDATES",
    "MANDATE_ORDER",
    "MANDATE_SPECS",
    "MANDATE_SPEC_BY_ID",
    "NATIVE_ASSET_META",
    "REGIME_ZH_MAP",
    "WIND_LIGHT_THEMES",
    "MandateSpec",
    "compute_holdings_deviation",
    "compute_rebalance_diff",
    "evaluate_all_mandates",
    "evaluate_mandate",
    "resolve_mandate_id",
]
