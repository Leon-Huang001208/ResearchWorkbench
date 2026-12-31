"""Shared constants, calendar/freshness checks, and primitives for market briefs."""

from __future__ import annotations

import logging
import math
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research

log = logging.getLogger("research_engine.ops.market_briefs")

BEIJING_TZ_OFFSET = timedelta(hours=8)


CROSS_ASSET_SPECS: tuple[tuple[str, str, str], ...] = (
    ("000001.SH", "上证指数", "bars"),
    ("399006.SZ", "创业板指", "bars"),
    ("000680.SH", "科创综指", "bars"),
    ("HSI.HK", "恒生指数", "bars"),
    ("HSTECH.HK", "恒生科技", "bars"),
    ("IXIC.US", "纳斯达克", "bars"),
    ("GC.CMX", "COMEX黄金", "bars"),
    ("CN_BOND_10Y", "10Y国债收益率", "yield"),
)


OVERNIGHT_INDEX_ORDER: tuple[tuple[str, str, bool, bool], ...] = (
    ("FTSE_A50", "富时A50期指", False, False),
    ("NASDAQ", "纳斯达克", False, False),
    ("SP500", "标普500", False, False),
    ("DJI", "道琼斯", False, False),
    ("HXC", "纳斯达克金龙", False, False),
    ("HSI", "恒生指数", False, False),
    ("HSTECH", "恒生科技", False, False),
    ("XAUUSD", "现货黄金", False, False),
    ("WTI", "WTI 原油", False, False),
    ("USDCNH", "离岸人民币", False, True),
)


MIDDAY_INDEX_ORDER: tuple[tuple[str, str], ...] = (
    ("SSE", "上证指数"),
    ("SZSE", "深证成指"),
    ("CHINEXT", "创业板指"),
    ("STAR_ALL", "科创综指"),
    ("HSI", "恒生指数"),
    ("HSTECH", "恒生科技"),
)


_INDEX_ALIAS_TO_CANONICAL: dict[str, str] = {
    "000001.SH": "SSE",
    "SH000001": "SSE",
    "SSE": "SSE",
    "399001.SZ": "SZSE",
    "SZ399001": "SZSE",
    "SZSE": "SZSE",
    "399006.SZ": "CHINEXT",
    "SZ399006": "CHINEXT",
    "CHINEXT": "CHINEXT",
    "000680.SH": "STAR_ALL",
    "SH000680": "STAR_ALL",
    "STAR_ALL": "STAR_ALL",
    "HSI.HK": "HSI",
    "HKHSI": "HSI",
    "HSI": "HSI",
    "HSTECH.HK": "HSTECH",
    "HKHSTECH": "HSTECH",
    "HSTECH": "HSTECH",
    "IXIC.US": "NASDAQ",
    "USIXIC": "NASDAQ",
    "NASDAQ": "NASDAQ",
    "SPX.US": "SP500",
    "USINX": "SP500",
    "SP500": "SP500",
    "DJI.US": "DJI",
    "USDJI": "DJI",
    "DJI": "DJI",
    "HXC.US": "HXC",
    "USHXC": "HXC",
    "HXC": "HXC",
    "CHA50.SGX": "FTSE_A50",
    "FTSE_A50": "FTSE_A50",
    "GC.CMX": "XAUUSD",
    "COMEXGC": "XAUUSD",
    "XAUUSD": "XAUUSD",
    "XAU": "XAUUSD",
    "WTI": "WTI",
    "CL": "WTI",
    "USOIL": "WTI",
    "CRUDE_WTI": "WTI",
    "USDCNH": "USDCNH",
}


def _beijing_now() -> datetime:
    return datetime.now(UTC) + BEIJING_TZ_OFFSET


def _resolve_datahub_client(datahub_client: Any = None) -> Any:
    """Return injected DataHubToolClient or construct the official default client lazily."""
    if datahub_client is not None:
        return datahub_client
    try:
        from research_engine.ops.datahub_client import DataHubToolClient

        return DataHubToolClient()
    except Exception as exc:  # noqa: BLE001
        log.warning("datahub_client_unavailable error=%s", exc)
        return None


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, name: str) -> set[str]:
    if not _table_exists(conn, name):
        return set()
    try:
        return {str(r[1]) for r in conn.execute(f'PRAGMA table_info("{name}")').fetchall()}
    except sqlite3.Error:
        return set()


def _business_days_between(d_old: str, d_new: str) -> int:
    try:
        a = date.fromisoformat(d_old[:10])
        b = date.fromisoformat(d_new[:10])
    except ValueError:
        return 0
    if b <= a:
        return 0
    days = 0
    cur = a + timedelta(days=1)
    while cur <= b:
        if cur.weekday() < 5:
            days += 1
        cur += timedelta(days=1)
    return days


def is_a_share_trading_day(
    target_date: str | date | None = None,
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> bool:
    """Return True if `target_date` (default Beijing today) is an A-share trading day.

    Checks DataHub `get_trading_calendar` when a client is supplied, then local PIT
    `trading_calendar`, and always returns False on weekends.
    """
    if isinstance(target_date, date):
        dt = target_date
    elif isinstance(target_date, str) and len(target_date) >= 10:
        dt = date.fromisoformat(target_date[:10])
    else:
        dt = _beijing_now().date()
    if dt.weekday() >= 5:
        return False
    iso = dt.isoformat()

    if datahub_client is not None:
        try:
            env = datahub_client.execute_tool_sync(
                "get_trading_calendar",
                {"market": "CN", "start_date": iso, "end_date": iso},
            )
            if isinstance(env, dict) and env.get("ok"):
                rows = env.get("rows") or []
                for r in rows:
                    r_dt = str(r.get("trade_date") or r.get("date") or "")[:10]
                    if r_dt == iso:
                        flag = r.get("is_trading_day")
                        if flag is None:
                            flag = r.get("is_open")
                        if flag is not None:
                            return (
                                bool(int(flag))
                                if isinstance(flag, (int, float, str))
                                else bool(flag)
                            )
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_trading_calendar_check_failed date=%s error=%s", iso, exc)

    if db_path.is_file():
        try:
            with connect_research(db_path=db_path, readonly=True) as conn:
                if _table_exists(conn, "trading_calendar"):
                    row = conn.execute(
                        "SELECT is_trading_day FROM trading_calendar WHERE trade_date = ? ORDER BY market ASC LIMIT 1",
                        (iso,),
                    ).fetchone()
                    if row is not None:
                        return int(row[0]) == 1
        except sqlite3.Error as exc:
            log.warning("trading_calendar_check_failed date=%s error=%s", iso, exc)
    return True


def evaluate_data_freshness(
    as_of_date: str | None,
    *,
    ref_date: str | None = None,
    stale_after_bdays: int = 1,
) -> dict[str, Any]:
    ref = ref_date or _beijing_now().date().isoformat()
    if not as_of_date:
        return {
            "as_of_date": None,
            "ref_date": ref,
            "lag_business_days": None,
            "is_stale": True,
            "warning_text": "研究湖尚无可用行情日期，请先运行盘后增量同步。",
        }
    lag = _business_days_between(as_of_date, ref)
    is_stale = lag > stale_after_bdays
    warn = (
        f"A股行情停留在 {as_of_date}（较 {ref} 已滞后约 {lag} 个工作日），以下结论基于最近入库截面。"
        if is_stale
        else ""
    )
    return {
        "as_of_date": as_of_date,
        "ref_date": ref,
        "lag_business_days": lag,
        "is_stale": is_stale,
        "warning_text": warn,
    }


def compose_action_discipline(
    ms: dict[str, Any],
    *,
    regime_headline: str = "",
) -> str:
    """Synthesize a contradiction-free execution guideline combining soil + fan + bubble."""
    regime = str(ms.get("regime") or "range_chop")
    fan = _f(ms.get("fan_rotation_speed"))
    bub = _f(ms.get("bubble_temp_score"))
    gvv = _f(ms.get("growth_vs_value_20d"))

    parts: list[str] = []
    if regime == "bear_defensive":
        parts.append("熊市防御主导，严控权益暴露，以国债/黄金/现金盾保护本金")
    elif regime == "bubble_overheat" or (bub is not None and bub >= 85.0):
        parts.append("泡沫温度进入警戒区，锁定总仓位上限并逢高兑现高波仓位")
    elif regime == "bull_main_wave":
        parts.append("右侧主升浪确认，积极配置顺风主线与高弹性量化框架")
    elif regime == "rebound_rotation":
        parts.append("结构反弹轮动期，可保留右侧弹性与红利哑铃")
    else:
        parts.append("箱体震荡防抖，保持均衡仓位、高抛低吸不恋战")

    if fan is not None and fan >= 80.0:
        parts.append(
            f"但电风扇轮动高达 {fan:.1f}（≥80 警戒线），严禁追高打板，仅逢回踩低吸分批执行"
        )
    elif fan is not None and fan >= 70.0:
        parts.append(f"电风扇速度 {fan:.1f} 偏快，切忌追涨当日领涨板块")

    if gvv is not None and gvv <= -4.0 and regime in {"rebound_rotation", "range_chop"}:
        parts.append("近 20 日价值/红利明显占优，进攻仓位优先依托低波红利底仓")
    elif gvv is not None and gvv >= 4.0 and regime in {"bull_main_wave", "rebound_rotation"}:
        parts.append("成长风格占优，右侧弹性可适度向景气主线倾斜")

    if not parts and regime_headline:
        return regime_headline
    return "；".join(parts) + "。"


def _clean_theme_name(raw: str) -> str:
    txt = str(raw or "").strip()
    for suffix in ("III", "II", "Ⅲ", "Ⅱ"):
        if txt.endswith(suffix) and len(txt) > len(suffix) + 1:
            txt = txt[: -len(suffix)].strip()
    return txt


def _short_lhb_tag(interpretation: str, reason: str) -> str:
    blob = f"{interpretation} {reason}"
    if "机构" in blob and "买" in blob:
        return "机构净买"
    if "机构" in blob and "卖" in blob:
        return "机构净卖"
    if "实力游资" in blob or "知名游资" in blob:
        return "实力游资"
    if "北向" in blob or "深股通" in blob or "沪股通" in blob:
        return "外资席位"
    if "连续三个交易日" in reason:
        return "3日强势异动"
    if "换手率" in reason:
        return "高换手博弈"
    if "跌幅偏离" in reason:
        return "大跌异动"
    if "涨幅偏离" in reason:
        return "大涨上榜"
    if interpretation:
        return interpretation.split("，")[0].split(",")[0][:12]
    return "资金上榜"
