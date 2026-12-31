"""Common constants, formatting, SQLite metadata, and domain helper functions for PIT cockpit."""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any, Literal

from ._facade import _facade


def _normalize_symbol(raw: str, *, strict: bool = False) -> str:
    from core.symbols import normalize_pit_symbol

    return normalize_pit_symbol(raw, strict=strict)


def _validate_iso_date(raw: str) -> str:
    from core.pit_time import validate_iso_date

    return validate_iso_date(raw)


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def _safe_json_dict(raw: Any) -> dict[str, Any]:
    parsed = _facade()._safe_json_loads(raw, {})
    return parsed if isinstance(parsed, dict) else {}


def _num_sort_key(val: Any) -> tuple[bool, float]:
    if val is None or val == "":
        return (False, 0.0)
    try:
        return (True, float(val))
    except (TypeError, ValueError):
        return (False, 0.0)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _facade()._table_exists(conn, table_name):
        return set()
    return {str(c["name"]) for c in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _to_float(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _round_float(val: Any, digits: int = 2) -> float | None:
    num = _facade()._to_float(val)
    return round(num, digits) if num is not None else None


def _fmt_num(val: Any, suffix: str = "", signed: bool = False, digits: int = 2) -> str:
    num = _facade()._to_float(val)
    if num is None:
        return "N/A"
    fmt = f"{num:+.{digits}f}" if signed else f"{num:.{digits}f}"
    return f"{fmt}{suffix}"


_MACRO_PULSE_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("CN_BOND_10Y", "中债10Y收益率", "rates", "%"),
    ("CN_BOND_30Y", "中债30Y收益率", "rates", "%"),
    ("CN_BOND_10Y_2Y", "中债10Y-2Y利差", "rates", "%"),
    ("CN_US_10Y_SPREAD", "中美10Y利差", "rates", "%"),
    ("US_HY_CREDIT_OAS", "美高收益信用利差", "risk", "%"),
    ("US_VIX_INDEX", "VIX恐慌指数", "risk", ""),
    ("CN_M1_M2_SCISSORS", "M1-M2剪刀差", "liquidity", "%"),
    ("CN_MARGIN_BALANCE_TOTAL_YI", "两融余额", "liquidity", "亿元"),
    ("HK_SOUTHBOUND_NET_BUY", "南向资金净买入", "liquidity", "亿元"),
)


_CNE6_CORE_STYLES: tuple[tuple[str, str], ...] = (
    ("size", "市值 (Size)"),
    ("midcap", "中盘 (MidCap)"),
    ("momentum", "动量 (Momentum)"),
    ("btop", "价值 (BTOP)"),
    ("value", "价值 (Value)"),
    ("earnyild", "盈利收益 (EarnYield)"),
    ("dividend_yield", "股息率 (Dividend)"),
    ("growth", "成长 (Growth)"),
    ("profitability", "盈利质量 (Profit)"),
    ("beta", "贝塔 (Beta)"),
    ("resvol", "波动率 (ResVol)"),
    ("volatility", "波动率 (Volatility)"),
    ("liquidity", "流动性 (Liquidity)"),
    ("leverage", "杠杆 (Leverage)"),
    ("short_term_reversal", "短期反转 (STRev)"),
)


_REGIME_TO_LEGACY: dict[str, str] = {
    "bull_main_wave": "bull",
    "bubble_overheat": "bull",
    "bull": "bull",
    "rebound_rotation": "range",
    "range_chop": "range",
    "sideways_rotation": "range",
    "range": "range",
    "bear_defensive": "bear",
    "bear": "bear",
}


_SW1_TO_CITIC_NAME: dict[str, str] = {
    "家用电器": "家电",
    "纺织服饰": "纺织服装",
    "医药生物": "医药",
    "公用事业": "电力及公用事业",
    "房地产": "地产",
    "社会服务": "消费者服务",
    "建筑材料": "建材",
    "建筑装饰": "建筑",
    "电力设备": "电力设备及新能源",
    "非银金融": "非银",
    "机械设备": "机械",
}


def _compound_return_pct(daily_returns: list[float]) -> float | None:
    if not daily_returns:
        return None
    acc = 1.0
    for r in daily_returns:
        acc *= 1.0 + r
    if not math.isfinite(acc):
        return None
    return round((acc - 1.0) * 100.0, 2)


def _compute_pattern_status(
    *,
    oos_is_win_rate: float | None,
    oos_out_win_rate: float | None,
    oos_stability_pass: bool,
) -> Literal["GREEN", "YELLOW", "RED"]:
    delta = (
        (oos_out_win_rate - oos_is_win_rate)
        if (oos_is_win_rate is not None and oos_out_win_rate is not None)
        else 0.0
    )
    if not oos_stability_pass and delta <= -0.10:
        return "RED"
    if not oos_stability_pass:
        return "YELLOW"
    return "GREEN"


def _extract_regime_win_rate(
    regime_matrix: dict[str, Any],
    *,
    current_regime: str | None,
    legacy_regime: str | None,
) -> float | None:
    fac = _facade()
    if not regime_matrix:
        return None
    candidates: list[str] = []
    for raw in (
        current_regime,
        legacy_regime,
        fac._REGIME_TO_LEGACY.get((current_regime or "").lower()),
    ):
        if raw and raw not in candidates:
            candidates.append(raw)
    lower_map = {str(k).lower(): v for k, v in regime_matrix.items()}
    for key in candidates:
        entry = regime_matrix.get(key)
        if entry is None:
            entry = lower_map.get(key.lower())
        if entry is None:
            continue
        direct = fac._to_float(entry)
        if direct is not None:
            return round(direct, 4)
        if isinstance(entry, dict):
            for field in ("win_20d", "win_rate_20d", "win_60d", "win_rate_60d", "win_rate"):
                fv = fac._to_float(entry.get(field))
                if fv is not None:
                    return round(fv, 4)
    return None


def _compute_industry_quadrant(
    ret_20d: float | None,
    ret_60d: float | None,
) -> str | None:
    if ret_20d is None or ret_60d is None:
        return None
    if ret_20d > 0 and ret_60d > 0:
        return "主升强势"
    if ret_20d > 0 and ret_60d <= 0:
        return "超跌反弹"
    if ret_20d <= 0 and ret_60d > 0:
        return "高位回撤"
    return "弱势寻底"


def _resolve_stock_sw1_industry(
    conn: sqlite3.Connection,
    symbol: str,
    *,
    has_ind_member: bool,
    has_dim_sector_sw1: bool,
    ind_member_cols: set[str] | None = None,
) -> str | None:
    fac = _facade()
    if has_ind_member:
        cols = (
            ind_member_cols
            if ind_member_cols is not None
            else fac._table_columns(conn, "industry_membership_pit")
        )
        row = None
        if "taxonomy" in cols and "index_code" in cols:
            row = conn.execute(
                """
                SELECT industry_name
                FROM industry_membership_pit
                WHERE symbol = ?
                  AND industry_name IS NOT NULL AND industry_name != ''
                  AND (UPPER(COALESCE(taxonomy, '')) LIKE 'SW%' OR index_code LIKE '801%')
                ORDER BY effective_from DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        elif "taxonomy" in cols:
            row = conn.execute(
                """
                SELECT industry_name
                FROM industry_membership_pit
                WHERE symbol = ?
                  AND industry_name IS NOT NULL AND industry_name != ''
                  AND UPPER(COALESCE(taxonomy, '')) LIKE 'SW%'
                ORDER BY effective_from DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT industry_name
                FROM industry_membership_pit
                WHERE symbol = ? AND industry_name IS NOT NULL AND industry_name != ''
                ORDER BY effective_from DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        if row and row["industry_name"]:
            return str(row["industry_name"]).strip()
    if has_dim_sector_sw1:
        row = conn.execute(
            "SELECT sector_sw1 FROM dim_assets WHERE symbol = ? AND asset_type = 'stock' LIMIT 1",
            (symbol,),
        ).fetchone()
        if row and row["sector_sw1"]:
            val = str(row["sector_sw1"]).strip()
            if val:
                return val
    return None


_DEFENSIVE_SHIELD_KEYWORDS = (
    "bond_gold",
    "crisis_shield",
    "all_weather",
    "bond_shield",
    "危机避险",
    "宏观全天候",
    "债金",
)


def _compute_decay_light(
    *,
    oos_cagr: float | None,
    oos_sharpe: float | None,
    oos_max_dd: float | None,
    is_max_dd: float | None,
    audit_ok: bool,
    framework_id: str = "",
    school: str = "",
    risk_archetype: str | None = None,
) -> tuple[str, float, str]:
    fac = _facade()
    cagr = float(oos_cagr) if oos_cagr is not None else 0.0
    sharpe = float(oos_sharpe) if oos_sharpe is not None else 0.0
    oos_dd = float(oos_max_dd) if oos_max_dd is not None else 0.0
    is_dd = float(is_max_dd) if is_max_dd is not None else (oos_dd or -10.0)
    abs_oos_dd = abs(oos_dd)
    dd_ratio = abs_oos_dd / max(abs(is_dd), 5.0)
    arch = risk_archetype
    if arch not in {"defensive_shield", "equity_offensive"}:
        blob = f"{framework_id} {school}".lower()
        arch = (
            "defensive_shield"
            if any(kw in blob for kw in fac._DEFENSIVE_SHIELD_KEYWORDS)
            else "equity_offensive"
        )
    if arch == "defensive_shield":
        if not audit_ok or sharpe < 0.0 or cagr <= -2.0 or abs_oos_dd > 16.0:
            return (
                "RED_SUSPEND",
                0.0,
                "【债金防御红灯】避险保护失效（负夏普或回撤 >16%），强制归零切换纯现金货币基金",
            )
        if sharpe < 0.30 or cagr <= 0.0 or abs_oos_dd > 12.0:
            return (
                "YELLOW_DECAY_WATCH",
                0.5,
                "【债金防御黄灯】绝对收益动能偏弱或回撤超 12%，防御预算降权 50% 并增配现金",
            )
        return (
            "GREEN_HEALTHY",
            1.0,
            "【债金防御绿灯】低回撤正夏普避险有效，维持全额防御/危机盾预算",
        )
    if not audit_ok or sharpe < 0.05 or cagr <= -3.0 or abs_oos_dd > 35.0:
        return (
            "RED_SUSPEND",
            0.0,
            "【权益进攻红灯】触发红灯停用：建议权重降至 0% 并切换现金/国债黄金盾，复核因子/逻辑是否结构性失效",
        )
    if (
        sharpe < 0.35
        or cagr <= 0.0
        or abs_oos_dd > 28.0
        or (abs_oos_dd > 18.0 and dd_ratio >= 1.45)
    ):
        return (
            "YELLOW_DECAY_WATCH",
            0.5,
            "【权益进攻黄灯】触发黄灯衰减观察：建议风险预算降权 50%，持续观察近 60 日样本外修复情况",
        )
    return (
        "GREEN_HEALTHY",
        1.0,
        "【权益进攻绿灯】绿灯健康：维持 Meta-Regime 正常动态风险预算",
    )


def _derive_asset_allocation(
    *,
    profile: Literal["aggressive", "balanced"],
    meta_schedule: dict[str, Any],
    db_weights: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    profiles_map = meta_schedule.get("profiles")
    if isinstance(profiles_map, dict) and isinstance(profiles_map.get(profile), dict):
        chosen = profiles_map[profile]
        return {
            "profile": profile,
            "equity_pct": round(float(chosen.get("equity_pct", 0.0)), 1),
            "bond_pct": round(float(chosen.get("bond_pct", 0.0)), 1),
            "gold_pct": round(float(chosen.get("gold_pct", 0.0)), 1),
            "cash_pct": round(float(chosen.get("cash_pct", 0.0)), 1),
            "risk_multiplier": float(
                chosen.get("risk_multiplier", 1.0 if profile == "aggressive" else 0.7)
            ),
        }

    risk_mult = 1.0 if profile == "aggressive" else 0.70

    if isinstance(db_weights, dict):
        w_eq = db_weights.get("equity_weight")
        w_bd = db_weights.get("bond_weight")
        w_au = db_weights.get("gold_weight")
        w_cs = db_weights.get("cash_weight")
        if any(x is not None for x in (w_eq, w_bd, w_au, w_cs)):
            raw_eq = max(0.0, float(w_eq or 0.0))
            raw_bd = max(0.0, float(w_bd or 0.0))
            raw_au = max(0.0, float(w_au or 0.0))
            raw_cs = max(0.0, float(w_cs or 0.0))
            total_raw = raw_eq + raw_bd + raw_au + raw_cs
            scale = 100.0 if total_raw <= 1.5 else 1.0
            base_eq = raw_eq * scale
            base_bd = raw_bd * scale
            base_au = raw_au * scale
            base_cs = raw_cs * scale
            if profile == "aggressive":
                eq_pct = round(base_eq, 1)
                bd_pct = round(base_bd, 1)
                au_pct = round(base_au, 1)
                cs_pct = round(max(0.0, 100.0 - eq_pct - bd_pct - au_pct), 1)
            else:
                target_eq = base_eq * risk_mult
                delta_eq = max(0.0, base_eq - target_eq)
                shield_sum = base_bd + base_au + base_cs
                if shield_sum > 0:
                    grow = (shield_sum + delta_eq) / shield_sum
                    bd_pct = round(base_bd * grow, 1)
                    au_pct = round(base_au * grow, 1)
                else:
                    bd_pct = round(base_bd, 1)
                    au_pct = round(base_au, 1)
                eq_pct = round(target_eq, 1)
                cs_pct = round(max(0.0, 100.0 - eq_pct - bd_pct - au_pct), 1)
            return {
                "profile": profile,
                "equity_pct": eq_pct,
                "bond_pct": bd_pct,
                "gold_pct": au_pct,
                "cash_pct": cs_pct,
                "risk_multiplier": risk_mult,
            }

    raw_active = meta_schedule.get("active_frameworks") or []
    active_sum = sum(
        max(0.0, float(fw.get("suggested_weight") or 0.0))
        for fw in raw_active
        if isinstance(fw, dict)
    )
    if active_sum <= 0.0:
        cash_shield = float(meta_schedule.get("cash_and_shield_weight", 1.0))
        active_sum = max(0.0, min(1.0, 1.0 - cash_shield))
    equity_weight = round(min(1.0, active_sum * risk_mult), 4)
    shield_weight = max(0.0, round(1.0 - equity_weight, 4))

    bond_pct = round(shield_weight * 55.0, 1)
    gold_pct = round(shield_weight * 25.0, 1)
    cash_pct = round(max(0.0, 100.0 - round(equity_weight * 100.0, 1) - bond_pct - gold_pct), 1)
    equity_pct = round(100.0 - bond_pct - gold_pct - cash_pct, 1)
    return {
        "profile": profile,
        "equity_pct": equity_pct,
        "bond_pct": bond_pct,
        "gold_pct": gold_pct,
        "cash_pct": cash_pct,
        "risk_multiplier": risk_mult,
    }


_ALERT_SEVERITY_RANK: dict[str, int] = {"critical": 0, "warning": 1, "info": 2}


_ALERT_SEVERITY_TAG: dict[str, str] = {"critical": "严重", "warning": "预警", "info": "提示"}


def _build_alerts_markdown(
    alerts_payload: dict[str, Any],
    filtered_alerts: list[dict[str, Any]],
    *,
    min_severity: str,
) -> tuple[str, str]:
    fac = _facade()
    as_of = alerts_payload.get("as_of_date") or "最新"
    counts = alerts_payload.get("counts") or {}
    title = f"策略风控预警简报（{as_of} · {len(filtered_alerts)}条）"
    lines = [
        f"# {title}",
        "",
        (
            f"- **数据截至**：`{as_of}` ｜ **筛选阈值**：`>={min_severity}` ｜ "
            f"**全量统计**：严重 {counts.get('critical', 0)} / 预警 {counts.get('warning', 0)} / 提示 {counts.get('info', 0)}"
        ),
        "",
    ]
    if not filtered_alerts:
        lines.append("当前无满足阈值的策略风控预警，持仓止损、排雷与市场土壤均处于正常观察区间。")
    else:
        lines.append("## 预警明细")
        lines.append("")
        for idx, item in enumerate(filtered_alerts, start=1):
            sev = str(item.get("severity") or "info")
            sev_tag = fac._ALERT_SEVERITY_TAG.get(sev, sev)
            sym_part = f" `{item['symbol']}`" if item.get("symbol") else ""
            dt_part = f"（{item['trade_date']}）" if item.get("trade_date") else ""
            lines.append(f"{idx}. **[{sev_tag}]{sym_part} {item['title']}**{dt_part}")
            lines.append(f"   - {item['detail']}")
    return title, "\n".join(lines).strip()
