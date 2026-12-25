"""Read-only PIT lake market anchors and post-market brief push helpers.

Pure-stdlib SQLite (`mode=ro`) for local WorkDisk PIT lake reads; ZERO
`research_engine` imports and ZERO outbound network calls on anchor reads.
Post-market brief push reuses the existing DeliveryChannelStore / DeliveryTransport
infrastructure without logging secrets or exposing monetary holding sizes.
"""

from __future__ import annotations

import math
import re
import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import fastapi

from core.observability import get_logger

from .datahub import pit_facade

# Backward-compatible attribute alias for callers/tests patching `market_brief.pit_lake`.
pit_lake = pit_facade

log = get_logger(__name__)

_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SECRET_LINE_RE = re.compile(
    r"(?i)(?:rwb_pat_[A-Za-z0-9._-]+|sk-[A-Za-z0-9._-]{8,}|bearer\s+[A-Za-z0-9._-]+|https?://[^\s]*?(?:token|secret|hook|key)=[^\s&]+)"
)
_REGIME_LABELS: dict[str, str] = {
    "bull_main_wave": "主升浪",
    "rebound_rotation": "反弹轮动",
    "range_chop": "震荡",
    "sideways_rotation": "震荡轮动",
    "bubble_overheat": "过热",
    "bear_defensive": "防御",
    "bull": "主升浪",
    "range": "震荡",
    "bear": "防御",
}


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _beijing_today_iso() -> str:
    return datetime.now(_SHANGHAI_TZ).date().isoformat()


def _to_float(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    num = _to_float(val)
    return round(num) if num is not None else None


def _sanitize_text(val: Any, *, max_len: int = 120) -> str:
    text = str(val or "").strip()
    if not text:
        return ""
    text = text.replace("\r", " ").replace("\n", " ")
    text = _SECRET_LINE_RE.sub("[redacted]", text)
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text


def _fmt_signed_pct(val: Any, digits: int = 2) -> str:
    num = _to_float(val)
    if num is None:
        return "—"
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.{digits}f}%"


def _fmt_signed_bp(val: Any) -> str:
    num = _to_float(val)
    if num is None:
        return "—"
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.2f}bp"


def _fmt_money_cn(val: Any) -> str:
    num = _to_float(val)
    if num is None:
        return "—"
    abs_val = abs(num)
    if abs_val >= 1e12:
        return f"{num / 1e12:.2f}万亿"
    if abs_val >= 1e8:
        return f"{num / 1e8:.1f}亿"
    if abs_val >= 1e4:
        return f"{num / 1e4:.1f}万"
    return f"{num:.0f}"


def _fmt_signed_money_cn(val: Any) -> str:
    num = _to_float(val)
    if num is None:
        return "—"
    sign = "+" if num > 0 else ""
    return f"{sign}{_fmt_money_cn(num)}"


def _empty_lake_anchors() -> dict[str, Any]:
    return {
        "available": False,
        "as_of": None,
        "prev_a_share_turnover": {
            "trade_date": None,
            "total_amount": None,
        },
        "yields": {
            "cn_10y": {"value": None, "change_bp": None, "date": None},
            "us_10y": {"value": None, "change_bp": None, "date": None},
        },
    }


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {str(c["name"]) for c in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _read_yield_anchor(conn: sqlite3.Connection, series_id: str) -> dict[str, Any]:
    empty = {"value": None, "change_bp": None, "date": None}
    if not _table_exists(conn, "macro_series_pit"):
        return empty
    rows = conn.execute(
        """
        SELECT business_date, value
        FROM macro_series_pit
        WHERE series_id = ? AND value IS NOT NULL
        ORDER BY business_date DESC
        LIMIT 2
        """,
        (series_id,),
    ).fetchall()
    if not rows:
        return empty
    latest_val = _to_float(rows[0]["value"])
    latest_dt = str(rows[0]["business_date"] or "").strip() or None
    if latest_val is None:
        return empty
    prev_val = _to_float(rows[1]["value"]) if len(rows) >= 2 else None
    change_bp = round((latest_val - prev_val) * 100.0, 2) if prev_val is not None else None
    return {
        "value": round(latest_val, 4),
        "change_bp": change_bp,
        "date": latest_dt,
    }


def _read_southbound_anchor(conn: sqlite3.Connection) -> dict[str, Any]:
    empty = {"net_buy": None, "date": None, "unit": None}
    if not _table_exists(conn, "macro_series_pit"):
        return empty
    row = conn.execute("""
        SELECT business_date, value
        FROM macro_series_pit
        WHERE series_id = 'HK_SOUTHBOUND_NET_BUY' AND value IS NOT NULL
        ORDER BY business_date DESC
        LIMIT 1
        """).fetchone()
    if row is None:
        return empty
    val = _to_float(row["value"])
    dt = str(row["business_date"] or "").strip() or None
    if val is None:
        return empty
    return {
        "net_buy": round(val, 2),
        "date": dt,
        "unit": "亿元",
    }


def _read_margin_anchor(conn: sqlite3.Connection) -> dict[str, Any]:
    empty = {"balance": None, "change": None, "date": None, "unit": None}
    if not _table_exists(conn, "macro_series_pit"):
        return empty
    rows = conn.execute("""
        SELECT business_date, value
        FROM macro_series_pit
        WHERE series_id = 'CN_MARGIN_BALANCE_TOTAL_YI' AND value IS NOT NULL
        ORDER BY business_date DESC
        LIMIT 2
        """).fetchall()
    if not rows:
        return empty
    latest_val = _to_float(rows[0]["value"])
    latest_dt = str(rows[0]["business_date"] or "").strip() or None
    if latest_val is None:
        return empty
    prev_val = _to_float(rows[1]["value"]) if len(rows) >= 2 else None
    change = round(latest_val - prev_val, 2) if prev_val is not None else None
    return {
        "balance": round(latest_val, 2),
        "change": change,
        "date": latest_dt,
        "unit": "亿元",
    }


def _read_prev_a_share_turnover(
    conn: sqlite3.Connection,
    *,
    before_date: str | None = None,
) -> dict[str, Any]:
    empty = {"trade_date": None, "total_amount": None}
    if not _table_exists(conn, "bars_daily_raw"):
        return empty
    cols = _table_columns(conn, "bars_daily_raw")
    if not {"trade_date", "amount"} <= cols:
        return empty
    has_asset_type = "asset_type" in cols
    valid_before = before_date if (before_date and _ISO_DATE_RE.fullmatch(before_date)) else None

    clauses: list[str] = []
    params: list[Any] = []
    if has_asset_type:
        clauses.append("asset_type = 'stock'")
    if valid_before is not None:
        clauses.append("trade_date < ?")
        params.append(valid_before)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    date_rows = conn.execute(
        f"SELECT DISTINCT trade_date FROM bars_daily_raw {where_sql} ORDER BY trade_date DESC LIMIT 5",
        tuple(params),
    ).fetchall()
    for row in date_rows:
        dt = str(row["trade_date"] or "").strip()
        if not dt:
            continue
        if has_asset_type:
            agg = conn.execute(
                """
                SELECT SUM(amount) AS total_amount, COUNT(amount) AS cnt
                FROM bars_daily_raw
                WHERE asset_type = 'stock' AND trade_date = ? AND amount IS NOT NULL
                """,
                (dt,),
            ).fetchone()
        else:
            agg = conn.execute(
                """
                SELECT SUM(amount) AS total_amount, COUNT(amount) AS cnt
                FROM bars_daily_raw
                WHERE trade_date = ? AND amount IS NOT NULL
                """,
                (dt,),
            ).fetchone()
        total_amount = _to_float(agg["total_amount"]) if agg is not None else None
        cnt = int(agg["cnt"]) if (agg is not None and agg["cnt"] is not None) else 0
        if cnt > 0 and total_amount is not None and total_amount > 0:
            return {
                "trade_date": dt,
                "total_amount": round(total_amount, 2),
            }
    return empty


def read_lake_anchors(*, before_date: str | None = None) -> dict[str, Any]:
    """Read local PIT lake anchors (prev A-share turnover + CN/US 10Y yields) in strict read-only mode.

    Never imports `research_engine` and never makes outbound network requests.
    Degrades silently to `available=False` with null fields if WorkDisk is unmounted,
    the tenant is not granted local lake access, or the SQLite file is unavailable.
    """
    try:
        root = pit_facade.select_root()
        db_path = root / pit_facade.DB
        if not db_path.is_file():
            return _empty_lake_anchors()
        conn = pit_facade.open_readonly(db_path)
    except pit_facade.LakeDenied:
        log.info("market_lake_anchors_denied")
        return _empty_lake_anchors()
    except (sqlite3.Error, OSError) as exc:
        log.warning("market_lake_anchors_open_failed", error_type=type(exc).__name__)
        return _empty_lake_anchors()

    try:
        turnover = _read_prev_a_share_turnover(conn, before_date=before_date)
        cn_10y = _read_yield_anchor(conn, "CN_BOND_10Y")
        us_10y = _read_yield_anchor(conn, "US_BOND_10Y")
        southbound = _read_southbound_anchor(conn)
        margin = _read_margin_anchor(conn)
    except sqlite3.Error as exc:
        log.warning("market_lake_anchors_query_failed", error_type=type(exc).__name__)
        return _empty_lake_anchors()
    finally:
        conn.close()

    dates = [
        d
        for d in (
            turnover.get("trade_date"),
            cn_10y.get("date"),
            us_10y.get("date"),
            southbound.get("date"),
            margin.get("date"),
        )
        if isinstance(d, str) and d
    ]
    available = any(
        v is not None
        for v in (
            turnover.get("total_amount"),
            cn_10y.get("value"),
            us_10y.get("value"),
            southbound.get("net_buy"),
            margin.get("balance"),
        )
    )
    return {
        "available": available,
        "as_of": max(dates) if dates else None,
        "prev_a_share_turnover": turnover,
        "yields": {
            "cn_10y": cn_10y,
            "us_10y": us_10y,
        },
        "southbound": southbound,
        "margin": margin,
    }


def resolve_delivery_channel_store(request: fastapi.Request) -> Any | None:
    """Resolve the account-scoped DeliveryChannelStore from app state."""
    research = getattr(request.app.state, "research", None)
    if research is None:
        return None
    store = getattr(research, "delivery_channels", None)
    if store is not None:
        return store
    automations = getattr(research, "automations", None)
    if automations is None:
        return None
    return getattr(automations, "channels", None) or getattr(automations, "channel_store", None)


def list_delivery_channels_safe(request: fastapi.Request) -> list[dict[str, Any]]:
    """Return delivery channel metadata (`id`, `name`, `kind`, `enabled`) without secrets."""
    channel_store = resolve_delivery_channel_store(request)
    if channel_store is None or not callable(getattr(channel_store, "list", None)):
        return []
    try:
        raw = channel_store.list()
    except Exception as exc:  # noqa: BLE001 - degrade cleanly if store unavailable
        log.warning("market_brief_channels_list_failed", error_type=type(exc).__name__)
        return []
    items = raw.get("items") if isinstance(raw, dict) else []
    if not isinstance(items, list):
        return []
    safe_rows: list[dict[str, Any]] = []
    for row in items:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        safe_rows.append(
            {
                "id": str(row["id"]),
                "name": str(row.get("name") or row["id"]),
                "kind": str(row.get("kind") or "unknown"),
                "enabled": bool(row.get("enabled", False)),
            }
        )
    return safe_rows


def _iter_dict_list(value: Any, *, limit: int = 20) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value[:limit] if isinstance(item, dict)]


def build_market_brief_markdown(snapshot: dict[str, Any] | None) -> tuple[str, str]:
    """Build a sanitized 6-section Markdown post-market brief from a frontend snapshot.

    Strict privacy contract: for holdings, ONLY symbol/code, name, and daily
    change_pct are ever emitted. Monetary amounts, share counts, cost basis,
    account balances, and credentials are never read or rendered.
    """
    data = snapshot if isinstance(snapshot, dict) else {}
    as_of = _sanitize_text(
        data.get("as_of") or data.get("trade_date") or _beijing_today_iso(),
        max_len=32,
    )
    title = f"【盘后市场速报】{as_of[:10] if as_of else _beijing_today_iso()}"
    lines: list[str] = [f"# {title}", ""]

    # 1. 全球核心指数与跨资产
    lines.append("## 1. 全球核心指数与跨资产")
    global_rows = _iter_dict_list(data.get("global_indices") or data.get("indices"), limit=14)
    if global_rows:
        for row in global_rows:
            name = _sanitize_text(
                row.get("name") or row.get("index_id") or row.get("code"), max_len=32
            )
            price = _to_float(row.get("price") or row.get("close"))
            pct = _fmt_signed_pct(
                row.get("change_pct") if row.get("change_pct") is not None else row.get("pct_chg")
            )
            price_str = f"{price:,.2f}" if price is not None else "—"
            if name:
                lines.append(f"- **{name}**：{price_str}（{pct}）")
    else:
        lines.append("- 全球核心指数：暂无实盘快照")

    cross_rows = _iter_dict_list(
        data.get("cross_assets") or data.get("cross_asset_items"), limit=14
    )
    if cross_rows:
        lines.append("")
        lines.append("**跨资产实时锚点**")
        for item in cross_rows:
            label = _sanitize_text(
                item.get("label") or item.get("name") or item.get("code"), max_len=32
            )
            px = _to_float(
                item.get("price") if item.get("price") is not None else item.get("value")
            )
            unit = _sanitize_text(item.get("unit"), max_len=16)
            digits = _to_int(item.get("digits"))
            if digits is None or not 0 <= digits <= 4:
                digits = 4 if unit == "%" else 2
            px_str = f"{px:,.{digits}f}{unit}" if px is not None else "—"
            if item.get("change_bp") is not None:
                delta_str = _fmt_signed_bp(item.get("change_bp"))
            else:
                delta_str = _fmt_signed_pct(
                    item.get("change_pct")
                    if item.get("change_pct") is not None
                    else item.get("pct_chg")
                )
            if label:
                lines.append(f"- {label}：{px_str}（{delta_str}）")
    lines.append("")

    # 2. A股广度与放缩量
    lines.append("## 2. A股广度与放缩量")
    breadth = data.get("breadth") if isinstance(data.get("breadth"), dict) else {}
    turnover = (
        data.get("turnover_comparison")
        if isinstance(data.get("turnover_comparison"), dict)
        else (data.get("turnover") if isinstance(data.get("turnover"), dict) else {})
    )
    up_cnt = _to_int(breadth.get("up") if breadth.get("up") is not None else breadth.get("rise"))
    down_cnt = _to_int(
        breadth.get("down") if breadth.get("down") is not None else breadth.get("fall")
    )
    flat_cnt = _to_int(breadth.get("flat"))
    median_pct = _to_float(
        breadth.get("median_change_pct")
        if breadth.get("median_change_pct") is not None
        else breadth.get("median")
    )
    total_amt = _to_float(
        breadth.get("total_amount")
        if breadth.get("total_amount") is not None
        else turnover.get("total_amount")
    )
    delta_amt = _to_float(
        turnover.get("delta_amount")
        if turnover.get("delta_amount") is not None
        else turnover.get("deltaAmount")
    )
    delta_pct = _to_float(
        turnover.get("delta_pct")
        if turnover.get("delta_pct") is not None
        else turnover.get("deltaPct")
    )
    est_amt = _to_float(
        turnover.get("estimated_full_day_amount")
        if turnover.get("estimated_full_day_amount") is not None
        else turnover.get("estimatedFullDayAmount")
    )
    is_est = bool(turnover.get("is_intraday_estimate") or turnover.get("isIntradayEstimate"))

    if up_cnt is not None or down_cnt is not None:
        flat_part = f" / 平 {flat_cnt}" if flat_cnt is not None else ""
        med_part = f" · 中位数 {_fmt_signed_pct(median_pct)}" if median_pct is not None else ""
        lines.append(
            f"- 涨跌分布：涨 {up_cnt if up_cnt is not None else '—'} / 跌 {down_cnt if down_cnt is not None else '—'}{flat_part}{med_part}"
        )
    if total_amt is not None:
        comp_part = ""
        if delta_amt is not None or delta_pct is not None:
            comp_part = (
                f"（较前日 {_fmt_signed_money_cn(delta_amt)} / {_fmt_signed_pct(delta_pct)}）"
            )
        est_part = (
            f"；盘中预估全天 ≈ {_fmt_money_cn(est_amt)}" if (is_est and est_amt is not None) else ""
        )
        lines.append(f"- 两市成交额：{_fmt_money_cn(total_amt)}{comp_part}{est_part}")
    if up_cnt is None and down_cnt is None and total_amt is None:
        lines.append("- A股广度与成交额：暂无快照数据")

    southbound = data.get("southbound") if isinstance(data.get("southbound"), dict) else {}
    margin = data.get("margin") if isinstance(data.get("margin"), dict) else {}
    sb_net = _to_float(southbound.get("net_buy"))
    mg_bal = _to_float(margin.get("balance"))
    mg_chg = _to_float(margin.get("change"))
    anchor_parts: list[str] = []
    if sb_net is not None:
        sb_unit = _sanitize_text(southbound.get("unit") or "亿元", max_len=12)
        sb_sign = "+" if sb_net > 0 else ""
        sb_dt = _sanitize_text(southbound.get("date"), max_len=16)
        dt_part = f"（截至 {sb_dt}）" if sb_dt else ""
        anchor_parts.append(f"南向净买 {sb_sign}{sb_net:.2f}{sb_unit}{dt_part}")
    if mg_bal is not None:
        mg_unit = _sanitize_text(margin.get("unit") or "亿元", max_len=12)
        mg_dt = _sanitize_text(margin.get("date"), max_len=16)
        chg_part = f"{'+' if mg_chg > 0 else ''}{mg_chg:.2f}{mg_unit}" if mg_chg is not None else ""
        meta = "，".join(p for p in (chg_part, f"截至 {mg_dt}" if mg_dt else "") if p)
        meta_part = f"（{meta}）" if meta else ""
        anchor_parts.append(f"两融余额 {mg_bal:.2f}{mg_unit}{meta_part}")
    if anchor_parts:
        lines.append(f"- 资金锚点：{' · '.join(anchor_parts)}")
    lines.append("")

    # 3. 短线情绪
    lines.append("## 3. 短线情绪")
    sentiment = data.get("sentiment") if isinstance(data.get("sentiment"), dict) else {}
    lu = _to_int(
        sentiment.get("limit_up_count")
        if sentiment.get("limit_up_count") is not None
        else breadth.get("limit_up")
    )
    ld = _to_int(
        sentiment.get("limit_down_count")
        if sentiment.get("limit_down_count") is not None
        else breadth.get("limit_down")
    )
    broken = _to_int(sentiment.get("broken_count"))
    seal_rate = _to_float(
        sentiment.get("true_seal_rate_pct")
        if sentiment.get("true_seal_rate_pct") is not None
        else sentiment.get("seal_rate_pct")
    )
    prev_lu_avg = _to_float(sentiment.get("prev_limit_up_avg_pct"))
    max_boards = _to_int(
        sentiment.get("max_consecutive_boards")
        if sentiment.get("max_consecutive_boards") is not None
        else sentiment.get("max_boards")
    )
    if any(v is not None for v in (lu, ld, broken, seal_rate, prev_lu_avg, max_boards)):
        parts: list[str] = []
        if lu is not None or ld is not None:
            parts.append(
                f"涨停 {lu if lu is not None else '—'} 家 / 跌停 {ld if ld is not None else '—'} 家"
            )
        if broken is not None:
            parts.append(f"炸板 {broken} 家")
        if seal_rate is not None:
            rate_label = "真封板率" if sentiment.get("true_seal_rate_pct") is not None else "封板率"
            parts.append(f"{rate_label} {seal_rate:.1f}%")
        if prev_lu_avg is not None:
            parts.append(f"昨涨停均涨 {_fmt_signed_pct(prev_lu_avg)}")
        if max_boards is not None:
            parts.append(f"最高连板 {max_boards} 板")
        lines.append(f"- {' · '.join(parts)}")
    else:
        lines.append("- 短线情绪：暂无涨跌停统计")
    lines.append("")

    # 4. 主力资金方向
    lines.append("## 4. 主力资金方向")
    flows = _iter_dict_list(
        data.get("sector_flows") or data.get("main_flows") or data.get("top_inflows"),
        limit=8,
    )
    if flows:
        for row in flows[:6]:
            name = _sanitize_text(
                row.get("name") or row.get("board_name") or row.get("sector"), max_len=32
            )
            net = _to_float(
                row.get("main_net") if row.get("main_net") is not None else row.get("net_inflow")
            )
            pct = _fmt_signed_pct(
                row.get("change_pct") if row.get("change_pct") is not None else row.get("pct_chg")
            )
            if name:
                net_str = _fmt_signed_money_cn(net) if net is not None else "—"
                lines.append(f"- {name}：主力净额 {net_str}（{pct}）")
    else:
        lines.append("- 主力资金方向：暂无板块资金流快照")
    lines.append("")

    # 5. PIT 五态土壤
    lines.append("## 5. PIT 五态土壤")
    pit = (
        data.get("pit_overview")
        if isinstance(data.get("pit_overview"), dict)
        else (data.get("pit_soil") if isinstance(data.get("pit_soil"), dict) else {})
    )
    raw_regime = _sanitize_text(
        pit.get("regime_label_cn")
        or pit.get("regime_cn")
        or pit.get("regime_label")
        or pit.get("regime"),
        max_len=32,
    )
    regime_cn = _REGIME_LABELS.get(raw_regime.lower(), raw_regime) if raw_regime else ""
    pit_date = _sanitize_text(
        pit.get("as_of_date") or pit.get("trade_date") or pit.get("date"), max_len=24
    )
    hint = _sanitize_text(
        pit.get("style_hint") or pit.get("position_hint") or pit.get("summary"), max_len=100
    )
    if regime_cn:
        dt_part = f"（截至 {pit_date}）" if pit_date else ""
        hint_part = f" · {hint}" if hint else ""
        lines.append(f"- 当前土壤：**{regime_cn}**{dt_part}{hint_part}")
    else:
        lines.append("- PIT 五态土壤：当前未挂载或暂无最新评估")
    lines.append("")

    # 6. 活跃持仓当日涨跌概览（严禁输出持仓金额/市值/股数/成本等敏感数字）
    lines.append("## 6. 活跃持仓当日涨跌概览")
    holdings = _iter_dict_list(
        data.get("holdings") or data.get("active_holdings"),
        limit=30,
    )
    if holdings:
        pcts: list[float] = []
        up_h = 0
        down_h = 0
        rendered_rows: list[str] = []
        for h in holdings:
            sym = _sanitize_text(h.get("symbol") or h.get("code"), max_len=20)
            name = _sanitize_text(h.get("name"), max_len=24)
            pct_val = _to_float(
                h.get("change_pct") if h.get("change_pct") is not None else h.get("pct_chg")
            )
            if not sym and not name:
                continue
            if pct_val is not None:
                pcts.append(pct_val)
                if pct_val > 0:
                    up_h += 1
                elif pct_val < 0:
                    down_h += 1
            label = f"{name}（{sym}）" if (name and sym) else (name or sym)
            rendered_rows.append(f"- {label}：{_fmt_signed_pct(pct_val)}")
        if rendered_rows:
            if pcts:
                avg_pct = sum(pcts) / len(pcts)
                lines.append(
                    f"- 持仓汇总：共 {len(rendered_rows)} 只（涨 {up_h} / 跌 {down_h}，等权均值 {_fmt_signed_pct(avg_pct)}）"
                )
            lines.extend(rendered_rows)
        else:
            lines.append("- 活跃持仓：暂无有效持仓标的")
    else:
        lines.append("- 活跃持仓：暂无活跃持仓记录")

    markdown = "\n".join(lines).strip() + "\n"
    return title, markdown


async def push_market_brief(
    request: fastapi.Request,
    *,
    dry_run: bool = True,
    channel_id: str | None = None,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Preview (`dry_run=True`) or deliver (`dry_run=False`) a post-market brief."""
    title, markdown = build_market_brief_markdown(snapshot)
    channels = list_delivery_channels_safe(request)
    enabled_channels = [c for c in channels if c.get("enabled")]
    selected_channel_id = channel_id or (
        str(enabled_channels[0]["id"]) if enabled_channels else None
    )

    if dry_run:
        return {
            "pushed": False,
            "dry_run": True,
            "title": title,
            "markdown": markdown,
            "channel_id": selected_channel_id,
            "channels": channels,
        }

    channel_store = resolve_delivery_channel_store(request)
    if channel_store is None:
        return {
            "pushed": False,
            "dry_run": False,
            "title": title,
            "markdown": markdown,
            "channel_id": selected_channel_id,
            "channels": channels,
            "reason": "channel_not_configured",
            "message": "当前运行实例未启用交付渠道存储，请前往设置页配置通知渠道。",
        }

    target_channel: dict[str, Any] | None = None
    if selected_channel_id:
        try:
            row = channel_store.get(selected_channel_id)
            if isinstance(row, dict) and row.get("enabled"):
                target_channel = row
        except Exception:  # noqa: BLE001 - handled cleanly as unconfigured
            target_channel = None

    if target_channel is None:
        return {
            "pushed": False,
            "dry_run": False,
            "title": title,
            "markdown": markdown,
            "channel_id": selected_channel_id,
            "channels": channels,
            "reason": "channel_not_configured",
            "message": "未找到已启用的交付渠道，请先在「设置 → 投递渠道」完成配置并启用。",
        }

    from .automation.models import AutomationError
    from .automation.transport import DeliveryTransport

    research = getattr(request.app.state, "research", None)
    transport = getattr(
        getattr(getattr(research, "automations", None), "dispatcher", None),
        "transport",
        None,
    )
    active_transport = transport if transport is not None else DeliveryTransport(channel_store)

    event = {
        "event_id": f"market-brief-{uuid.uuid4().hex}",
        "kind": "market_post_close_brief",
        "status": title,
        "summary": markdown,
        "channel_name": str(target_channel.get("name") or target_channel["id"]),
        "sent_at": _utc_now_iso(),
    }

    try:
        await active_transport(target_channel, event)
    except AutomationError as exc:
        log.warning(
            "market_brief_push_failed",
            code=exc.code,
            channel_kind=target_channel.get("kind"),
        )
        err_msg = _sanitize_text(getattr(exc, "message", None) or str(exc), max_len=160)
        if exc.code in {
            "delivery_channel_unconfigured",
            "delivery_channel_not_found",
            "delivery_credential_store_unavailable",
        }:
            return {
                "pushed": False,
                "dry_run": False,
                "title": title,
                "markdown": markdown,
                "channel_id": str(target_channel["id"]),
                "channels": channels,
                "reason": "channel_not_configured",
                "message": err_msg or "通知渠道尚未配置或凭据不可用。",
            }
        return {
            "pushed": False,
            "dry_run": False,
            "title": title,
            "markdown": markdown,
            "channel_id": str(target_channel["id"]),
            "channels": channels,
            "reason": "delivery_failed",
            "message": err_msg or "通知渠道推送失败。",
        }
    except Exception as exc:  # noqa: BLE001 - outbound transport errors must not leak internals
        log.warning(
            "market_brief_push_transport_error",
            error_type=type(exc).__name__,
            channel_kind=target_channel.get("kind"),
        )
        return {
            "pushed": False,
            "dry_run": False,
            "title": title,
            "markdown": markdown,
            "channel_id": str(target_channel["id"]),
            "channels": channels,
            "reason": "delivery_failed",
            "message": "通知渠道推送失败，请检查网络连通性或渠道凭据配置。",
        }

    log.info(
        "market_brief_pushed",
        channel_kind=target_channel.get("kind"),
    )
    return {
        "pushed": True,
        "dry_run": False,
        "title": title,
        "markdown": markdown,
        "channel_id": str(target_channel["id"]),
        "channels": channels,
        "message": f"盘后市场速报已推送至「{target_channel.get('name') or target_channel['id']}」。",
    }
