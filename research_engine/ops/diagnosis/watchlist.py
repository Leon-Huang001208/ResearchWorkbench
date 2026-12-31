"""Mixed stock/index/benchmark/SW1 watchlist radar evaluator."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from core.symbols import normalize_a_share_symbol
from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research
from research_engine.ops.diagnosis.index_diag import diagnose_native_index
from research_engine.ops.diagnosis.metrics import _compute_stock_7dim_quick
from research_engine.ops.diagnosis.registry import (
    DEFAULT_WATCHLIST_QUICK_ADD,
    SEMANTIC_THEMES,
    _clamp,
    _dist_pct,
    _f,
    _resolve_native_spec,
    _resolve_sw1_spec,
    _table_exists,
    classify_asset_query,
)
from research_engine.ops.diagnosis.sector_diag import diagnose_sw1_sector

log = logging.getLogger("research_engine.ops.asset_diagnosis")


def _evaluate_buy_zone_flag(
    *,
    price: float | None,
    ma20: float | None,
    boll_lower: float | None,
    target_buy_price: float | None,
    alert_price: float | None,
    score: float | None,
    is_vetoed: bool,
    is_yield: bool = False,
) -> tuple[bool, str, bool]:
    """Return `(buy_zone_triggered, buy_zone_reason, alert_triggered)`."""
    if price is None:
        return False, "暂无最新价格", False

    alert_hit = (
        alert_price is not None
        and alert_price > 0
        and ((price >= alert_price) if is_yield else (price <= alert_price))
    )

    if is_vetoed:
        return False, "触发排雷一票否决，禁止买入", alert_hit

    if target_buy_price is not None and target_buy_price > 0:
        if is_yield:
            if price >= target_buy_price - 0.03:
                return True, f"利率触及配置目标区（≥{target_buy_price:.2f}%）", alert_hit
            return False, f"距目标利率 {target_buy_price:.2f}% 尚有空间", alert_hit
        if price <= target_buy_price * 1.015:
            dist = (price / target_buy_price - 1.0) * 100.0
            return (
                True,
                f"已进入目标买点区（目标 {target_buy_price:.2f}，偏离 {dist:+.1f}%）",
                alert_hit,
            )
        dist = (price / target_buy_price - 1.0) * 100.0
        return False, f"高于目标买点 {dist:+.1f}%，继续等待回踩", alert_hit

    if alert_hit and alert_price is not None:
        return True, f"触发自选价格预警位（≤{alert_price:.2f}）", True

    if not is_yield and ma20 is not None and ma20 > 0:
        dist_ma20 = (price / ma20 - 1.0) * 100.0
        near_ma20_pullback = -3.0 <= dist_ma20 <= 1.5
        near_boll_low = boll_lower is not None and boll_lower > 0 and price <= boll_lower * 1.01
        if (near_ma20_pullback or near_boll_low) and (score is None or score >= 55.0):
            hint = "回踩 MA20 支撑区" if near_ma20_pullback else "触及布林下轨支撑区"
            return True, f"{hint}（距 MA20 {dist_ma20:+.1f}%）", alert_hit

    return False, "暂未触发理想买点", alert_hit


def evaluate_mixed_watchlist(
    items: Sequence[dict[str, Any]],
    *,
    db_path: Path = DB_PATH,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate mixed `stock + index + benchmark + sector` watchlist entries."""
    raw_items = [it for it in (items or []) if isinstance(it, dict) and it.get("symbol")]
    if not raw_items:
        return {
            "available": True,
            "is_empty": True,
            "total_count": 0,
            "buy_zone_count": 0,
            "alert_count": 0,
            "counts_by_type": {"stock": 0, "index": 0, "benchmark": 0, "sector": 0},
            "items": [],
            "buy_zone_items": [],
            "quick_add_suggestions": [dict(x) for x in DEFAULT_WATCHLIST_QUICK_ADD],
            "summary_text": "当前自选观察池为空，可一键加入科创综指、恒生科技或纳斯达克开始盯盘。",
        }

    # Normalize & classify every item first
    normalized_entries: list[dict[str, Any]] = []
    stock_syms: list[str] = []
    for it in raw_items:
        raw_sym = str(it["symbol"]).strip()
        exp_type = str(it.get("asset_type") or "").strip().lower()
        if exp_type in {"stock", "index", "benchmark", "sector"}:
            atype = exp_type
            if atype in {"index", "benchmark"}:
                ns = _resolve_native_spec(raw_sym)
                canon = ns.canonical_id if ns else raw_sym.upper()
                disp = str(it.get("name") or (ns.display_name if ns else canon))
            elif atype == "sector":
                sw = _resolve_sw1_spec(raw_sym)
                canon = sw.index_code if sw else raw_sym.upper()
                disp = str(it.get("name") or (sw.name if sw else canon))
            else:
                canon = normalize_a_share_symbol(raw_sym)
                disp = str(it.get("name") or canon)
        else:
            atype, canon, guessed_name = classify_asset_query(raw_sym, db_path=db_path)
            if atype == "unknown":
                atype = "stock"
                canon = normalize_a_share_symbol(raw_sym)
            disp = str(it.get("name") or guessed_name or canon)

        if atype == "stock":
            stock_syms.append(canon)
        normalized_entries.append(
            {
                "raw_symbol": raw_sym,
                "symbol": canon,
                "name": disp,
                "asset_type": atype,
                "target_buy_price": _f(it.get("target_buy_price")),
                "alert_price": _f(it.get("alert_price")),
                "note": str(it.get("note") or "").strip(),
            }
        )

    # Batch evaluate stocks against SQLite once
    stock_metrics: dict[str, dict[str, Any]] = {}
    stock_names: dict[str, str] = {}
    if stock_syms and db_path and Path(db_path).is_file():
        with connect_research(db_path=Path(db_path), readonly=True) as conn:
            stock_metrics = _compute_stock_7dim_quick(conn, stock_syms, live_quotes=live_quotes)
            if _table_exists(conn, "dim_assets"):
                ph = ",".join("?" for _ in stock_syms)
                for r in conn.execute(
                    f"SELECT symbol, name FROM dim_assets WHERE symbol IN ({ph})",
                    tuple(stock_syms),
                ).fetchall():
                    stock_names[str(r[0])] = str(r[1] or r[0])

    evaluated: list[dict[str, Any]] = []
    counts = {"stock": 0, "index": 0, "benchmark": 0, "sector": 0}
    lq_map = live_quotes or {}

    for entry in normalized_entries:
        sym = entry["symbol"]
        atype = entry["asset_type"]
        counts[atype] = counts.get(atype, 0) + 1
        lq = lq_map.get(sym) or lq_map.get(entry["raw_symbol"])

        if atype == "stock":
            st = stock_metrics.get(sym)
            disp = entry["name"] if entry["name"] != sym else stock_names.get(sym, entry["name"])
            if st is not None:
                px = st["close"]
                pct1d = st["pct_chg_1d"]
                ret20d = st.get("ret_20d_pct")
                ma20 = st["ma20"]
                boll_lower = st["boll_lower"]
                score = st["resonance_score"]
                rating = st["rating"]
                short_tag = st["short_tag"]
                theme = st["theme"]
                is_vetoed = bool(st["is_vetoed"])
                as_of = st["as_of_date"]
                is_live = bool(st["is_live"])
            else:
                px = _f((lq or {}).get("price") or (lq or {}).get("close"))
                pct1d = _f((lq or {}).get("change_pct") or (lq or {}).get("pct_chg"))
                ret20d = None
                ma20 = None
                boll_lower = None
                score = None
                rating = "数据待同步"
                short_tag = "待同步"
                theme = dict(SEMANTIC_THEMES["neutral"])
                is_vetoed = False
                as_of = str((lq or {}).get("as_of") or "待同步")[:10]
                is_live = px is not None
            is_yield = False

        elif atype in {"index", "benchmark"}:
            diag = diagnose_native_index(sym, db_path=db_path, live_quote=lq)
            disp = str(diag.get("name") or entry["name"])
            if diag.get("available"):
                px = _f(diag.get("close"))
                pct1d = _f(diag.get("pct_chg_1d"))
                ret20d = _f(diag.get("ret_20d_pct"))
                ma20 = _f((diag.get("price_ladder") or {}).get("ma20"))
                boll_lower = _f((diag.get("price_ladder") or {}).get("boll_lower"))
                score = _f(diag.get("trend_score"))
                rating = str(diag.get("rating") or "箱体震荡")
                short_tag = str(diag.get("short_tag") or "均衡标配")
                theme = dict(diag.get("theme") or SEMANTIC_THEMES["neutral"])
                as_of = str(diag.get("as_of_date") or "最新")
                is_live = "live_quote" in str(diag.get("source_note") or "")
                is_yield = bool(diag.get("is_yield"))
            else:
                px = _f((lq or {}).get("price") or (lq or {}).get("close"))
                pct1d = _f((lq or {}).get("change_pct") or (lq or {}).get("pct_chg"))
                ret20d = None
                ma20 = None
                boll_lower = None
                score = None
                rating = "数据待同步"
                short_tag = "待同步"
                theme = dict(SEMANTIC_THEMES["neutral"])
                as_of = "待同步"
                is_live = False
                is_yield = False
            is_vetoed = False

        else:  # sector
            sdiag = diagnose_sw1_sector(sym, db_path=db_path, live_quote=lq)
            disp = str(sdiag.get("sector_name") or entry["name"])
            if sdiag.get("available"):
                px = _f(sdiag.get("close"))
                pct1d = _f(sdiag.get("pct_chg_1d"))
                ret20d = _f(sdiag.get("ret_20d_pct"))
                ma20 = _f((sdiag.get("price_ladder") or {}).get("ma20"))
                boll_lower = _f((sdiag.get("price_ladder") or {}).get("boll_lower"))
                # Derive 0-100 sector radar score from 20D/60D return & low crowding
                r20 = ret20d or 0.0
                crd = _f(sdiag.get("crowding_score")) or 0.0
                score = round(_clamp(58.0 + r20 * 1.3 - crd * 8.0, 15.0, 95.0), 1)
                rating = str(sdiag.get("cycle_stage") or "震荡轮动期")
                short_tag = rating
                theme = dict(sdiag.get("theme") or SEMANTIC_THEMES["neutral"])
                as_of = str(sdiag.get("as_of_date") or "最新")
                is_live = lq is not None
            else:
                px = None
                pct1d = None
                ret20d = None
                ma20 = None
                boll_lower = None
                score = None
                rating = "数据待同步"
                short_tag = "待同步"
                theme = dict(SEMANTIC_THEMES["neutral"])
                as_of = "待同步"
                is_live = False
            is_vetoed = False
            is_yield = False

        dist_ma20 = (
            _dist_pct(px, ma20)
            if not is_yield
            else (round((px - ma20) * 100.0, 1) if (px is not None and ma20 is not None) else None)
        )
        dist_target = (
            _dist_pct(px, entry["target_buy_price"])
            if (not is_yield and entry["target_buy_price"] is not None)
            else (
                round((px - entry["target_buy_price"]) * 100.0, 1)
                if (is_yield and px is not None and entry["target_buy_price"] is not None)
                else None
            )
        )

        buy_hit, buy_reason, alert_hit = _evaluate_buy_zone_flag(
            price=px,
            ma20=ma20,
            boll_lower=boll_lower,
            target_buy_price=entry["target_buy_price"],
            alert_price=entry["alert_price"],
            score=score,
            is_vetoed=is_vetoed,
            is_yield=is_yield,
        )

        evaluated.append(
            {
                "symbol": sym,
                "name": disp,
                "asset_type": atype,
                "asset_type_zh": {
                    "stock": "个股",
                    "index": "原生指数",
                    "benchmark": "宏观基准",
                    "sector": "申万行业",
                }.get(atype, "标的"),
                "as_of_date": as_of,
                "is_live": is_live,
                "is_yield": is_yield,
                "price": px,
                "pct_chg_1d": pct1d,
                "ret_20d_pct": round(ret20d, 1) if ret20d is not None else None,
                "ma20": ma20,
                "dist_to_ma20_pct": dist_ma20,
                "target_buy_price": entry["target_buy_price"],
                "dist_to_target_pct": dist_target,
                "alert_price": entry["alert_price"],
                "score": score,
                "rating": rating,
                "short_tag": short_tag,
                "theme": theme,
                "is_vetoed": is_vetoed,
                "buy_zone_triggered": buy_hit,
                "buy_zone_reason": buy_reason,
                "alert_triggered": alert_hit,
                "note": entry["note"],
            }
        )

    # Sort: buy-zone triggered first, then alert triggered, then higher score
    evaluated.sort(
        key=lambda x: (
            not bool(x["buy_zone_triggered"]),
            not bool(x["alert_triggered"]),
            -(float(x["score"]) if x["score"] is not None else -1.0),
            x["symbol"],
        )
    )
    buy_zone_items = [x for x in evaluated if x["buy_zone_triggered"]]
    alert_count = sum(1 for x in evaluated if x["alert_triggered"])

    summary = (
        f"共监控 {len(evaluated)} 只自选（个股 {counts['stock']} · 指数 {counts['index']} · "
        f"基准 {counts['benchmark']} · 行业 {counts['sector']}），"
        + (
            f"其中 {len(buy_zone_items)} 只已进入理想买点区"
            if buy_zone_items
            else "今日暂无触发买点标的，继续耐心跟踪"
        )
    )

    return {
        "available": True,
        "is_empty": False,
        "total_count": len(evaluated),
        "buy_zone_count": len(buy_zone_items),
        "alert_count": alert_count,
        "counts_by_type": counts,
        "items": evaluated,
        "buy_zone_items": buy_zone_items,
        "quick_add_suggestions": [dict(x) for x in DEFAULT_WATCHLIST_QUICK_ADD],
        "summary_text": summary,
    }
