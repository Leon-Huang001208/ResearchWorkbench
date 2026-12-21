"""4-Source Consensus Migration Radar for Logic OS.

Strict constraints:
- ZERO `research_engine` imports.
- ZERO `core.pit_time` or `core.symbols` imports.
- Strictly read-only PIT lake access via `LogicPitBridge._open_lake_ro()`.
- Honest degradation: never fabricate overseas quotes (`manual_only` / `unavailable`).
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any

from core.observability import get_logger

from .models import parse_iso_date_safe
from .pit_bridge import LogicPitBridge
from .storage import LogicStore, utc_now_iso

log = get_logger(__name__)

# Curated industry/branch consensus-migration keywords -> suggested theme slug
CURATED_RADAR_KEYWORDS: dict[str, str] = {
    "液冷": "model-hardware-chain",
    "灵巧手": "humanoid-robot",
    "HBM": "semi-memory",
    "消费级NAND": "semi-memory",
    "600V": "model-hardware-chain",
    "六氟化钨": "semi-memory",
    "硅光": "model-hardware-chain",
    "端侧AI": "ai-economy",
    "eSSD": "semi-memory",
    "模组存货": "semi-memory",
    "先进封装": "semi-memory",
    "丝杠": "humanoid-robot",
    "行星滚柱丝杠": "humanoid-robot",
    "减速器": "humanoid-robot",
    "人形机器人": "humanoid-robot",
    "具身智能": "humanoid-robot",
    "光模块": "model-hardware-chain",
    "CPO": "model-hardware-chain",
    "ASIC": "inference-chips-42",
    "推理算力": "inference-chips-42",
    "Token": "ai-economy",
    "央行购金": "gold",
    "实际利率": "gold",
    "TGA": "dollar",
    "期限利差": "bond-framework",
}

_LATIN_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9+._-]{2,15}\b")
_CN_TECH_PHRASE_RE = re.compile(r"[\u4e00-\u9fff]{2,6}")
_STOP_WORDS = {
    "公司",
    "行业",
    "市场",
    "预计",
    "增长",
    "同比",
    "环比",
    "数据",
    "报告",
    "研究",
    "建议",
    "投资",
    "关注",
    "风险",
    "提示",
    "主要",
    "目前",
    "持续",
    "核心",
    "业务",
    "产品",
    "客户",
    "需求",
    "订单",
    "营收",
    "净利润",
    "毛利率",
    "估值",
    "目标",
    "空间",
    "逻辑",
    "主题",
    "标的",
    "纪要",
    "研报",
    "公告",
    "中国",
    "全球",
    "国内",
    "海外",
    "年度",
    "季度",
    "通过",
    "同时",
    "以及",
    "实现",
    "推动",
    "带动",
    "我们",
    "认为",
    "维持",
    "买入",
    "增持",
    "中性",
    "http",
    "https",
    "json",
    "null",
    "true",
    "false",
}


def _today_date() -> date:
    return datetime.now(UTC).date()


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _compute_volume_and_price_metrics(bars: list[sqlite3.Row]) -> dict[str, Any]:
    """Compute price change, 5D/20D returns, and 5D volume ratio from DESC-ordered daily bars."""
    if not bars:
        return {}
    latest = bars[0]
    closes = [c for r in bars if (c := _to_float(r["close"])) is not None and c > 0]
    vols = [v for r in bars if (v := _to_float(r["volume"])) is not None and v >= 0]
    if not closes:
        return {}

    c0 = closes[0]
    pct_chg = _to_float(latest["pct_chg"])
    if pct_chg is None and len(closes) >= 2 and closes[1] > 0:
        pct_chg = round((c0 / closes[1] - 1.0) * 100.0, 2)
    elif pct_chg is not None:
        pct_chg = round(pct_chg, 2)

    ret_5d = round((c0 / closes[5] - 1.0) * 100.0, 2) if len(closes) > 5 else None
    ret_20d = round((c0 / closes[20] - 1.0) * 100.0, 2) if len(closes) > 20 else None

    vol_ratio_5d: float | None = None
    if len(vols) >= 6:
        recent_5 = sum(vols[:5]) / 5.0
        prior_slice = vols[5:20]
        base_avg = (sum(prior_slice) / len(prior_slice)) if prior_slice else 0.0
        ratio_window = (recent_5 / base_avg) if base_avg > 0 else None
        prior_5_for_1d = sum(vols[1:6]) / 5.0
        ratio_1d = (vols[0] / prior_5_for_1d) if prior_5_for_1d > 0 else None
        candidates = [x for x in (ratio_window, ratio_1d) if x is not None]
        if candidates:
            vol_ratio_5d = round(max(candidates), 2)
    elif len(vols) >= 2:
        prior_avg = sum(vols[1:]) / len(vols[1:])
        if prior_avg > 0:
            vol_ratio_5d = round(vols[0] / prior_avg, 2)

    prior_5_close_avg = sum(closes[1:6]) / len(closes[1:6]) if len(closes) >= 2 else c0
    positive_breakout = bool(
        (ret_5d is not None and ret_5d > 0)
        or (pct_chg is not None and pct_chg >= 2.0)
        or (c0 > prior_5_close_avg * 1.01)
    )

    return {
        "trade_date": str(latest["trade_date"]),
        "close": round(c0, 2),
        "pct_chg": pct_chg,
        "ret_5d_pct": ret_5d,
        "ret_20d_pct": ret_20d,
        "volume_ratio_5d": vol_ratio_5d,
        "positive_breakout": positive_breakout,
    }


def _scan_price_anomalies(
    *,
    store: LogicStore,
    pit: LogicPitBridge,
    entities: list[dict[str, Any]],
    themes_by_slug: dict[str, dict[str, Any]],
    claims: list[dict[str, Any]],
    intakes: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Source 1: Read-only PIT price/volume anomaly & sector divergence attribution."""
    conn, err = pit._open_lake_ro()
    if conn is None:
        return (
            {
                "status": "unavailable",
                "reason": err or "pit_lake_not_found",
                "as_of_date": None,
                "items": [],
            },
            {},
        )

    bar_metrics_by_symbol: dict[str, dict[str, Any]] = {}
    items: list[dict[str, Any]] = []
    latest_as_of: str | None = None

    claims_by_ent: dict[str, list[dict[str, Any]]] = {}
    for c in claims:
        if c["target_kind"] == "entity" and c["status"] in {"open", "overdue"}:
            claims_by_ent.setdefault(c["target_id"], []).append(c)

    latest_intake_by_sym: dict[str, dict[str, Any]] = {}
    latest_intake_by_theme: dict[str, dict[str, Any]] = {}
    for b in intakes:
        if b.get("review_status") == "discarded":
            continue
        if b.get("target_symbol") and b["target_symbol"] not in latest_intake_by_sym:
            latest_intake_by_sym[b["target_symbol"]] = b
        if b.get("target_theme_slug") and b["target_theme_slug"] not in latest_intake_by_theme:
            latest_intake_by_theme[b["target_theme_slug"]] = b

    try:
        has_bars = _table_exists(conn, "bars_daily_raw")
        has_membership = _table_exists(conn, "industry_membership_pit")
        has_dim = _table_exists(conn, "dim_assets")
        has_divergence = _table_exists(conn, "sector_divergence_events")

        if not has_bars:
            return (
                {
                    "status": "unavailable",
                    "reason": "bars_daily_raw_missing",
                    "as_of_date": None,
                    "items": [],
                },
                {},
            )

        for ent in entities:
            sym = ent["symbol"]
            b_rows = conn.execute(
                """
                SELECT trade_date, close, pct_chg, volume, turnover_rate_pct
                FROM bars_daily_raw
                WHERE symbol = ?
                ORDER BY trade_date DESC
                LIMIT 25
                """,
                (sym,),
            ).fetchall()
            metrics = _compute_volume_and_price_metrics(b_rows)
            if not metrics:
                continue
            bar_metrics_by_symbol[sym] = metrics
            t_date = metrics["trade_date"]
            if latest_as_of is None or t_date > latest_as_of:
                latest_as_of = t_date

            sector_sw1 = ""
            if has_membership:
                m_row = conn.execute(
                    """
                    SELECT industry_name
                    FROM industry_membership_pit
                    WHERE symbol = ?
                    ORDER BY effective_from DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
                if m_row and m_row["industry_name"]:
                    sector_sw1 = str(m_row["industry_name"])
            if not sector_sw1 and has_dim:
                d_row = conn.execute(
                    "SELECT sector_sw1 FROM dim_assets WHERE symbol = ? LIMIT 1", (sym,)
                ).fetchone()
                if d_row and d_row["sector_sw1"]:
                    sector_sw1 = str(d_row["sector_sw1"])

            div_role: str | None = None
            div_spread: float | None = None
            if has_divergence:
                dv = conn.execute(
                    """
                    SELECT trade_date, leader_symbol, laggard_symbol, spread_20d
                    FROM sector_divergence_events
                    WHERE leader_symbol = ? OR laggard_symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym, sym),
                ).fetchone()
                if dv is not None:
                    dv_dt = parse_iso_date_safe(str(dv["trade_date"]))
                    bar_dt = parse_iso_date_safe(t_date)
                    if dv_dt is None or bar_dt is None or abs((bar_dt - dv_dt).days) <= 45:
                        div_role = (
                            "sector_divergence_leader"
                            if str(dv["leader_symbol"] or "").upper() == sym
                            else "sector_divergence_laggard"
                        )
                        div_spread = _to_float(dv["spread_20d"])

            anomaly_types: list[str] = []
            vol_r = metrics.get("volume_ratio_5d")
            pct = metrics.get("pct_chg")
            ret5 = metrics.get("ret_5d_pct")
            if vol_r is not None and vol_r >= 1.8:
                anomaly_types.append("volume_spike")
            if (pct is not None and pct >= 5.0) or (ret5 is not None and ret5 >= 10.0):
                anomaly_types.append("price_breakout")
            elif (pct is not None and pct <= -5.0) or (ret5 is not None and ret5 <= -10.0):
                anomaly_types.append("price_breakdown")
            if div_role:
                anomaly_types.append(div_role)

            if not anomaly_types:
                continue

            theme_slug = ent.get("primary_theme_slug")
            theme = themes_by_slug.get(theme_slug or "") if theme_slug else None
            recent_intake = latest_intake_by_sym.get(sym) or (
                latest_intake_by_theme.get(theme_slug) if theme_slug else None
            )
            ent_claims = claims_by_ent.get(ent["id"], [])[:2]

            severity = "info"
            if (
                "price_breakdown" in anomaly_types
                or "sector_divergence_laggard" in anomaly_types
                or (
                    "volume_spike" in anomaly_types
                    and ent["lifecycle_stage"] in {"blocked_refuted", "beta_trade_only"}
                )
            ):
                severity = "danger"
            elif (
                "volume_spike" in anomaly_types
                and "price_breakout" in anomaly_types
                or "sector_divergence_leader" in anomaly_types
            ):
                severity = "warning"

            attr_bits: list[str] = []
            if theme:
                attr_bits.append(f"主线：{theme['name']}（{theme['beta_stage']}）")
            elif sector_sw1:
                attr_bits.append(f"申万一级：{sector_sw1}")
            if recent_intake:
                attr_bits.append(f"近期资料：{recent_intake['title'][:36]}")
            if ent_claims:
                attr_bits.append(f"挂钩命题：{ent_claims[0]['title'][:36]}")

            items.append(
                {
                    "symbol": sym,
                    "name": ent["name"],
                    "entity_id": ent["id"],
                    "lifecycle_stage": ent["lifecycle_stage"],
                    "verdict_tier": ent["verdict_tier"],
                    "primary_theme_slug": theme_slug,
                    "primary_theme_name": theme["name"] if theme else "",
                    "sector_sw1": sector_sw1,
                    "trade_date": t_date,
                    "close": metrics["close"],
                    "pct_chg": pct,
                    "ret_5d_pct": ret5,
                    "ret_20d_pct": metrics.get("ret_20d_pct"),
                    "volume_ratio_5d": vol_r,
                    "anomaly_types": anomaly_types,
                    "severity": severity,
                    "divergence_spread_20d": (
                        round(div_spread, 2) if div_spread is not None else None
                    ),
                    "attribution": {
                        "theme_slug": theme_slug,
                        "theme_name": theme["name"] if theme else "",
                        "recent_intake_id": recent_intake["id"] if recent_intake else None,
                        "recent_intake_title": recent_intake["title"] if recent_intake else "",
                        "recent_intake_date": (
                            recent_intake.get("doc_date")
                            or recent_intake.get("created_at", "")[:10]
                            if recent_intake
                            else None
                        ),
                        "recent_claims": [c["title"] for c in ent_claims],
                        "summary": " · ".join(attr_bits) or "等待补充主线归因",
                    },
                    "href": f"#/frameworks/entities/{ent['id']}",
                }
            )
    except sqlite3.Error as exc:
        log.warning("logic_radar_price_anomalies_failed", error_type=type(exc).__name__)
        return (
            {
                "status": "unavailable",
                "reason": "pit_lake_read_error",
                "as_of_date": None,
                "items": [],
            },
            bar_metrics_by_symbol,
        )
    finally:
        conn.close()

    sev_rank = {"danger": 0, "warning": 1, "info": 2}
    items.sort(
        key=lambda x: (
            sev_rank.get(x["severity"], 9),
            -(x.get("volume_ratio_5d") or 0.0),
            -abs(x.get("pct_chg") or 0.0),
        )
    )
    return (
        {
            "status": "live",
            "reason": None,
            "as_of_date": latest_as_of,
            "items": items[:20],
        },
        bar_metrics_by_symbol,
    )


def _collect_optional_local_intel_docs(research: Any | None) -> list[dict[str, Any]]:
    """Read-only probe of optional local discovery/intel cache without failing if absent."""
    docs: list[dict[str, Any]] = []
    if research is None:
        return docs
    store = getattr(research, "store", None)
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return docs
    try:
        # Optional local briefs or discovery track run results stored in research store
        for bucket_key in ("hot_briefs", "discovery_items", "intel_items"):
            bucket = data.get(bucket_key)
            if isinstance(bucket, dict):
                rows = list(bucket.values())[:40]
            elif isinstance(bucket, list):
                rows = bucket[:40]
            else:
                continue
            for item in rows:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or item.get("headline") or "").strip()
                body = str(item.get("summary") or item.get("excerpt") or "").strip()
                if not title and not body:
                    continue
                raw_dt = str(
                    item.get("date") or item.get("published_at") or item.get("created_at") or ""
                )[:10]
                docs.append(
                    {
                        "batch_id": str(item.get("id") or ""),
                        "title": title or body[:40],
                        "text": f"{title}\n{body}",
                        "doc_date": raw_dt,
                        "source_label": str(item.get("source") or bucket_key),
                        "target_theme_slug": None,
                        "origin": "local_intel_cache",
                    }
                )
    except Exception as exc:  # noqa: BLE001
        log.debug("logic_radar_optional_intel_skipped", error_type=type(exc).__name__)
    return docs


def _scan_keyword_mutations(
    *,
    intakes: list[dict[str, Any]],
    themes_by_slug: dict[str, dict[str, Any]],
    research: Any | None,
    lookback_days: int = 7,
) -> dict[str, Any]:
    """Source 2: Compare recent 7D vs prior 30D keyword frequency across intake batches (+ optional local cache)."""
    docs: list[dict[str, Any]] = []
    sources_scanned = ["logic_intake_batches"]

    for b in intakes:
        if b.get("review_status") == "discarded" or b.get("input_type") == "zip_parent":
            continue
        sep = b.get("separation") or {}
        parts = [
            str(b.get("title") or ""),
            str(b.get("raw_excerpt") or ""),
            " ".join(str(x) for x in (sep.get("facts") or [])[:10]),
            " ".join(str(x) for x in (sep.get("opinions") or [])[:10]),
            " ".join(str(it.get("title") or "") for it in (b.get("proposed_items") or [])[:10]),
        ]
        doc_date_raw = str(b.get("doc_date") or b.get("created_at") or "")[:10]
        docs.append(
            {
                "batch_id": b["id"],
                "title": str(b.get("title") or "未命名投料"),
                "text": "\n".join(p for p in parts if p),
                "doc_date": doc_date_raw,
                "source_label": str(b.get("source_label") or ""),
                "target_theme_slug": b.get("target_theme_slug"),
                "origin": "logic_intake_batches",
            }
        )

    extra_docs = _collect_optional_local_intel_docs(research)
    if extra_docs:
        sources_scanned.append("local_intel_cache")
        docs.extend(extra_docs)

    if not docs:
        return {
            "status": "empty",
            "window_recent_days": lookback_days,
            "window_prior_days": 30,
            "scanned_docs_count": 0,
            "sources_scanned": sources_scanned,
            "items": [],
        }

    # Build curated + theme-derived keyword map
    tracked_terms: dict[str, str | None] = {}
    for term, slug in CURATED_RADAR_KEYWORDS.items():
        tracked_terms[term] = slug if slug in themes_by_slug else None
    for slug, theme in themes_by_slug.items():
        for chain_term in theme.get("chain") or []:
            cleaned = str(chain_term).strip()
            if 2 <= len(cleaned) <= 14 and cleaned not in _STOP_WORDS:
                tracked_terms.setdefault(cleaned, slug)

    today = _today_date()
    parsed_dates = [d for doc in docs if (d := parse_iso_date_safe(doc["doc_date"])) is not None]
    recent_start = today - timedelta(days=lookback_days)
    # If all historical docs fall strictly before recent_start, anchor to latest doc date
    if parsed_dates and all(d < recent_start for d in parsed_dates):
        anchor_date = max(parsed_dates)
    else:
        anchor_date = today
    recent_cutoff = anchor_date - timedelta(days=lookback_days)
    prior_cutoff = recent_cutoff - timedelta(days=30)

    recent_docs: list[dict[str, Any]] = []
    prior_docs: list[dict[str, Any]] = []
    for doc in docs:
        dt = parse_iso_date_safe(doc["doc_date"])
        if dt is None or recent_cutoff <= dt <= anchor_date + timedelta(days=2):
            recent_docs.append(doc)
        elif prior_cutoff <= dt < recent_cutoff:
            prior_docs.append(doc)

    recent_counts: Counter[str] = Counter()
    prior_counts: Counter[str] = Counter()
    term_docs: dict[str, list[dict[str, Any]]] = {}
    term_theme_votes: dict[str, Counter[str]] = {}

    def _match_terms(doc: dict[str, Any], is_recent: bool) -> None:
        text = doc["text"]
        text_lower = text.lower()
        matched_in_doc: set[str] = set()

        for term in tracked_terms:
            if term.isascii():
                found = term.lower() in text_lower
            else:
                found = term in text
            if found:
                matched_in_doc.add(term)

        # Dynamic uppercase/technical Latin tokens (e.g. GB200, CoWoS, NVL72, HBM4)
        for tok in _LATIN_TOKEN_RE.findall(text):
            low = tok.lower()
            if low in _STOP_WORDS or tok.isdigit():
                continue
            if any(ch.isdigit() for ch in tok) or (tok.isupper() and len(tok) >= 3):
                matched_in_doc.add(tok)

        for term in matched_in_doc:
            if is_recent:
                recent_counts[term] += 1
                doc_list = term_docs.setdefault(term, [])
                if len(doc_list) < 3:
                    doc_list.append(
                        {
                            "batch_id": doc["batch_id"],
                            "title": doc["title"],
                            "doc_date": doc["doc_date"],
                            "source_label": doc["source_label"],
                        }
                    )
                if doc.get("target_theme_slug"):
                    term_theme_votes.setdefault(term, Counter())[doc["target_theme_slug"]] += 1
            else:
                prior_counts[term] += 1

    for doc in recent_docs:
        _match_terms(doc, True)
    for doc in prior_docs:
        _match_terms(doc, False)

    items: list[dict[str, Any]] = []
    for term, r_cnt in recent_counts.items():
        is_curated = term in CURATED_RADAR_KEYWORDS or term in tracked_terms
        if not is_curated and r_cnt < 2:
            continue
        p_cnt = prior_counts.get(term, 0)
        prior_avg = round((p_cnt / 30.0) * lookback_days, 2)
        if prior_avg > 0:
            velocity_ratio = round(r_cnt / prior_avg, 2)
            is_new_spike = False
        else:
            velocity_ratio = round(float(r_cnt) * 4.0, 2)
            is_new_spike = True
        if velocity_ratio < 1.5:
            continue

        mapped_slug = tracked_terms.get(term)
        if not mapped_slug and term in term_theme_votes:
            top_slug = term_theme_votes[term].most_common(1)[0][0]
            if top_slug in themes_by_slug:
                mapped_slug = top_slug
        theme = themes_by_slug.get(mapped_slug or "") if mapped_slug else None

        items.append(
            {
                "keyword": term,
                "recent_7d_count": r_cnt,
                "prior_30d_count": p_cnt,
                "prior_7d_avg": prior_avg,
                "velocity_ratio": velocity_ratio,
                "is_new_spike": is_new_spike,
                "is_curated": is_curated,
                "mapped_theme_slug": mapped_slug,
                "mapped_theme_name": theme["name"] if theme else "",
                "sample_docs": term_docs.get(term, []),
                "href": f"#/frameworks/themes/{mapped_slug}" if mapped_slug else "#/frameworks",
            }
        )

    items.sort(key=lambda x: (x["velocity_ratio"], x["recent_7d_count"]), reverse=True)
    return {
        "status": "live" if items else "empty",
        "window_recent_days": lookback_days,
        "window_prior_days": 30,
        "scanned_docs_count": len(docs),
        "sources_scanned": sources_scanned,
        "items": items[:15],
    }


def _scan_overseas_anchors(
    *,
    pit: LogicPitBridge,
    themes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Source 3: Evaluate all themes' global anchors, respecting manual_only honesty."""
    # Optional read-only 60D drawdown lookup from PIT bars_daily_raw
    drawdown_map: dict[str, float | None] = {}
    conn, _ = pit._open_lake_ro()
    if conn is not None:
        try:
            if _table_exists(conn, "bars_daily_raw"):
                unique_syms: set[str] = set()
                for t in themes:
                    for a in t.get("global_anchors") or []:
                        if not a.get("manual_only") and a.get("symbol"):
                            unique_syms.add(str(a["symbol"]).strip().upper())
                for sym in unique_syms:
                    candidates = [sym, sym[:-3]] if sym.endswith(".US") else [sym]
                    rows = []
                    for cand in candidates:
                        rows = conn.execute(
                            """
                            SELECT close FROM bars_daily_raw
                            WHERE symbol = ?
                            ORDER BY trade_date DESC
                            LIMIT 60
                            """,
                            (cand,),
                        ).fetchall()
                        if rows:
                            break
                    closes = [c for r in rows if (c := _to_float(r["close"])) is not None and c > 0]
                    if closes:
                        peak = max(closes)
                        if peak > 0:
                            drawdown_map[sym] = round((closes[0] / peak - 1.0) * 100.0, 2)
        except sqlite3.Error as exc:
            log.debug("logic_radar_anchor_drawdown_failed", error_type=type(exc).__name__)
        finally:
            conn.close()

    items: list[dict[str, Any]] = []
    suppressed_themes: list[str] = []
    live_count = 0
    manual_count = 0

    for t in themes:
        anchors = t.get("global_anchors") or []
        if not anchors:
            continue
        quotes = pit.get_global_anchor_quotes(anchors)
        theme_suppressed = False
        for q in quotes:
            sym = str(q.get("symbol") or "").strip().upper()
            q_status = str(q.get("status") or "unavailable")
            manual_trend = q.get("manual_trend")
            manual_note = str(q.get("manual_note") or "")
            above_ma60 = q.get("above_ma60")
            ret20 = _to_float(q.get("ret20_pct"))
            pct_chg = _to_float(q.get("pct_chg"))
            dd60 = drawdown_map.get(sym) if q_status == "live" else None

            overseas_suppressed = False
            alert_level = "ok"
            alert_reason = ""

            if q_status == "manual_only":
                manual_count += 1
                if manual_trend == "down":
                    overseas_suppressed = True
                    alert_level = "danger"
                    alert_reason = "人工跟踪趋势为下跌 (down)，触发海外龙头压制预警"
                else:
                    alert_level = "manual_only"
                    alert_reason = manual_note or "海外市场未接通自动行情源，保持手工跟踪"
            elif q_status == "live":
                live_count += 1
                reasons: list[str] = []
                if above_ma60 is False and ret20 is not None and ret20 <= -8.0:
                    overseas_suppressed = True
                    reasons.append(f"跌破MA60且20D回撤 {ret20:.1f}%")
                if dd60 is not None and dd60 <= -15.0:
                    overseas_suppressed = True
                    reasons.append(f"60D最大回撤 {dd60:.1f}%")
                if pct_chg is not None and pct_chg <= -6.0 and above_ma60 is False:
                    overseas_suppressed = True
                    reasons.append(f"单日大跌 {pct_chg:.1f}% 且处于MA60下方")
                if overseas_suppressed:
                    alert_level = "danger"
                    alert_reason = "；".join(reasons) + "，触发 overseas_suppressed"
                elif (
                    above_ma60 is False
                    or (ret20 is not None and ret20 <= -5.0)
                    or (pct_chg is not None and pct_chg <= -4.0)
                ):
                    alert_level = "warning"
                    alert_reason = "海外锚短线走弱，须观察A股映射压制风险"
                else:
                    alert_level = "ok"
                    alert_reason = "趋势健康，未触发海外压制"
            else:
                if manual_trend == "down":
                    overseas_suppressed = True
                    alert_level = "danger"
                    alert_reason = "行情源暂不可用，手工趋势标记为下跌 (down)"
                else:
                    alert_level = "unavailable"
                    alert_reason = "本地 PIT 湖暂无该海外锚行情数据"

            if overseas_suppressed:
                theme_suppressed = True

            items.append(
                {
                    "theme_slug": t["slug"],
                    "theme_name": t["name"],
                    "theme_beta_stage": t["beta_stage"],
                    "symbol": sym,
                    "name": str(q.get("name") or sym),
                    "market": str(q.get("market") or "US"),
                    "role": str(q.get("role") or ""),
                    "status": q_status,
                    "source": str(q.get("source") or q_status),
                    "as_of_date": q.get("as_of_date"),
                    "close": q.get("close"),
                    "pct_chg": pct_chg,
                    "ret20_pct": ret20,
                    "drawdown_60d_pct": dd60,
                    "above_ma60": above_ma60,
                    "manual_only": q_status == "manual_only",
                    "manual_trend": manual_trend,
                    "manual_note": manual_note,
                    "overseas_suppressed": overseas_suppressed,
                    "alert_level": alert_level,
                    "alert_reason": alert_reason,
                    "href": f"#/frameworks/themes/{t['slug']}",
                }
            )
        if theme_suppressed and t["slug"] not in suppressed_themes:
            suppressed_themes.append(t["slug"])

    level_rank = {"danger": 0, "warning": 1, "manual_only": 2, "unavailable": 3, "ok": 4}
    items.sort(key=lambda x: (level_rank.get(x["alert_level"], 9), x["theme_slug"], x["symbol"]))

    overall_status = (
        "live" if live_count > 0 else ("partial" if manual_count > 0 else "unavailable")
    )
    return {
        "status": overall_status,
        "suppressed_themes": suppressed_themes,
        "items": items,
    }


def _scan_watchlist_triggers(
    *,
    entities: list[dict[str, Any]],
    themes_by_slug: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    bar_metrics_by_symbol: dict[str, dict[str, Any]],
    pit_available: bool,
) -> dict[str, Any]:
    """Source 4: Auto-evaluate all watchlist_dormant / watchlist_triggered entities."""
    today = _today_date()
    items: list[dict[str, Any]] = []

    watchlist_entities = [
        e for e in entities if e["lifecycle_stage"] in {"watchlist_dormant", "watchlist_triggered"}
    ]

    for ent in watchlist_entities:
        sym = ent["symbol"]
        theme_slug = ent.get("primary_theme_slug")
        theme = themes_by_slug.get(theme_slug or "") if theme_slug else None
        wl = dict(ent.get("watchlist_rules") or {})

        event_evidence: list[str] = []
        event_hit = bool(wl.get("event_hit"))
        if event_hit:
            event_evidence.append(
                f"人工/规则确认事件触发：{wl.get('event_trigger') or '已勾选事件命中'}"
            )

        for ev in events:
            if ev["status"] == "passed":
                continue
            ev_sym = ev.get("symbol")
            ev_theme = ev.get("theme_slug")
            if ev_sym != sym and (not theme_slug or ev_theme != theme_slug):
                continue
            ev_dt = parse_iso_date_safe(ev.get("event_date"))
            if ev["status"] == "triggered":
                event_hit = True
                event_evidence.append(f"硬事件已触发：{ev['title']}（{ev['event_date']}）")
            elif ev_dt is not None and (today - timedelta(days=3)) <= ev_dt <= (
                today + timedelta(days=14)
            ):
                event_hit = True
                event_evidence.append(f"14日内硬事件窗口：{ev['title']}（{ev['event_date']}）")

        for c in claims:
            if (
                c["target_kind"] == "entity"
                and c["target_id"] == ent["id"]
                and c["status"] in {"open", "overdue"}
                and c["claim_kind"] in {"catalyst", "event_window", "milestone"}
                and c["stance"] != "bearish"
            ):
                c_dt = parse_iso_date_safe(c.get("source_date") or c.get("created_at", "")[:10])
                if c_dt is None or (today - c_dt).days <= 14:
                    event_hit = True
                    event_evidence.append(f"近期催化命题：{c['title'][:40]}")
                    break

        volume_hit = bool(wl.get("volume_hit"))
        metrics = bar_metrics_by_symbol.get(sym) or {}
        vol_r = metrics.get("volume_ratio_5d")
        ret5 = metrics.get("ret_5d_pct")
        positive_breakout = bool(metrics.get("positive_breakout"))

        volume_evidence = ""
        if vol_r is not None and vol_r >= 1.8 and positive_breakout:
            volume_hit = True
            ret_txt = f"{ret5:+.1f}%" if ret5 is not None else "正收益突破"
            volume_evidence = f"PIT 5日量比 {vol_r:.2f}x 且 {ret_txt}（满足放量突破 >=1.8x）"
        elif volume_hit:
            volume_evidence = (
                f"人工/规则确认量能触发：{wl.get('volume_trigger') or '已勾选量能命中'}"
            )
        elif vol_r is not None:
            volume_evidence = f"当前 5日量比 {vol_r:.2f}x（未达 1.8x 放量突破阈值）"
        else:
            volume_evidence = "暂无 PIT 日线量能数据（保持观察）"

        if event_hit and volume_hit:
            trigger_state = "dual_triggered"
        elif event_hit or volume_hit:
            trigger_state = "single_warn"
        else:
            trigger_state = "dormant"

        items.append(
            {
                "entity_id": ent["id"],
                "symbol": sym,
                "name": ent["name"],
                "primary_theme_slug": theme_slug,
                "primary_theme_name": theme["name"] if theme else "",
                "lifecycle_stage": ent["lifecycle_stage"],
                "trigger_state": trigger_state,
                "event_hit": event_hit,
                "volume_hit": volume_hit,
                "event_evidence": event_evidence,
                "volume_evidence": volume_evidence,
                "volume_ratio_5d": vol_r,
                "ret_5d_pct": ret5,
                "event_trigger_rule": str(wl.get("event_trigger") or ""),
                "volume_trigger_rule": str(wl.get("volume_trigger") or ""),
                "short_term_only": bool(wl.get("short_term_only", True)),
                "href": f"#/frameworks/entities/{ent['id']}",
            }
        )

    state_rank = {"dual_triggered": 0, "single_warn": 1, "dormant": 2}
    items.sort(key=lambda x: (state_rank.get(x["trigger_state"], 9), x["symbol"]))
    return {
        "status": "live" if pit_available else "partial",
        "pit_available": pit_available,
        "items": items,
    }


def compute_consensus_radar(
    *,
    store: LogicStore,
    pit: LogicPitBridge,
    research: Any | None = None,
    lookback_days: int = 7,
) -> dict[str, Any]:
    """Compute the full 4-source consensus migration radar snapshot (pure read-only)."""
    computed_at = utc_now_iso()
    themes = store.list_themes(include_archived=False)
    entities = store.list_entities(include_archived=False)
    claims = store.list_claims()
    intakes = store.list_intake_batches(limit=200)
    events = store.list_events()

    themes_by_slug = {t["slug"]: t for t in themes}

    price_anomalies, bar_metrics_by_symbol = _scan_price_anomalies(
        store=store,
        pit=pit,
        entities=entities,
        themes_by_slug=themes_by_slug,
        claims=claims,
        intakes=intakes,
    )
    pit_available = price_anomalies["status"] == "live"

    keyword_mutations = _scan_keyword_mutations(
        intakes=intakes,
        themes_by_slug=themes_by_slug,
        research=research,
        lookback_days=lookback_days,
    )
    overseas_anchors = _scan_overseas_anchors(pit=pit, themes=themes)
    watchlist_triggers = _scan_watchlist_triggers(
        entities=entities,
        themes_by_slug=themes_by_slug,
        events=events,
        claims=claims,
        bar_metrics_by_symbol=bar_metrics_by_symbol,
        pit_available=pit_available,
    )

    dual_cnt = sum(1 for x in watchlist_triggers["items"] if x["trigger_state"] == "dual_triggered")
    single_cnt = sum(1 for x in watchlist_triggers["items"] if x["trigger_state"] == "single_warn")
    suppressed_items = [x for x in overseas_anchors["items"] if x["overseas_suppressed"]]

    highlights: list[dict[str, Any]] = []
    for item in watchlist_triggers["items"]:
        if item["trigger_state"] == "dual_triggered":
            highlights.append(
                {
                    "channel": "watchlist_triggers",
                    "severity": "danger",
                    "title": f"观察池双触发：{item['name']} ({item['symbol']})",
                    "detail": item["volume_evidence"],
                    "target_kind": "entity",
                    "target_id": item["entity_id"],
                    "href": item["href"],
                }
            )
    for item in suppressed_items[:3]:
        highlights.append(
            {
                "channel": "overseas_anchors",
                "severity": "danger",
                "title": f"海外锚压制：{item['name']} -> {item['theme_name']}",
                "detail": item["alert_reason"],
                "target_kind": "theme",
                "target_id": item["theme_slug"],
                "href": item["href"],
            }
        )
    for item in price_anomalies["items"][:3]:
        highlights.append(
            {
                "channel": "price_anomalies",
                "severity": item["severity"],
                "title": f"盘面异动：{item['name']} ({item['symbol']})",
                "detail": item["attribution"]["summary"],
                "target_kind": "entity",
                "target_id": item["entity_id"],
                "href": item["href"],
            }
        )
    for item in keyword_mutations["items"][:3]:
        highlights.append(
            {
                "channel": "keyword_mutations",
                "severity": "info",
                "title": f"词频突变：{item['keyword']} ({item['velocity_ratio']}x)",
                "detail": f"近{lookback_days}日出现 {item['recent_7d_count']} 次（前30日 {item['prior_30d_count']} 次）",
                "target_kind": "theme" if item["mapped_theme_slug"] else None,
                "target_id": item["mapped_theme_slug"],
                "href": item["href"],
            }
        )

    honesty_notes: list[str] = []
    if not pit_available:
        honesty_notes.append("WorkDisk PIT 湖未连接，盘面异动与量能突破处于降级状态。")
    if any(x["manual_only"] for x in overseas_anchors["items"]):
        honesty_notes.append("韩股/日股等未覆盖海外龙头保持 manual_only 诚实标注，不伪造行情。")
    if not honesty_notes:
        honesty_notes.append("四源实时只读扫描完成（PIT 湖 + 投料语料 + 海外锚 + 观察池）。")

    total_signals = (
        len(price_anomalies["items"])
        + len(keyword_mutations["items"])
        + len(suppressed_items)
        + dual_cnt
        + single_cnt
    )

    return {
        "snapshot_id": None,
        "computed_at": computed_at,
        "cached": False,
        "coverage": {
            "pit_lake_available": pit_available,
            "pit_reason": price_anomalies.get("reason"),
            "intake_count": keyword_mutations["scanned_docs_count"],
            "tracked_entities_count": len(entities),
            "watchlist_entities_count": len(watchlist_triggers["items"]),
            "themes_count": len(themes),
            "honesty_note": " ".join(honesty_notes),
        },
        "summary": {
            "price_anomaly_count": len(price_anomalies["items"]),
            "keyword_mutation_count": len(keyword_mutations["items"]),
            "overseas_suppressed_count": len(suppressed_items),
            "watchlist_dual_triggered_count": dual_cnt,
            "watchlist_single_warn_count": single_cnt,
            "total_signals": total_signals,
            "highlights": highlights[:8],
        },
        "price_anomalies": price_anomalies,
        "keyword_mutations": keyword_mutations,
        "overseas_anchors": overseas_anchors,
        "watchlist_triggers": watchlist_triggers,
    }


def refresh_consensus_radar(
    *,
    store: LogicStore,
    pit: LogicPitBridge,
    research: Any | None = None,
    update_watchlist_flags: bool = True,
    lookback_days: int = 7,
) -> dict[str, Any]:
    """Compute a fresh radar snapshot, persist it, and optionally sync watchlist hit flags."""
    payload = compute_consensus_radar(
        store=store,
        pit=pit,
        research=research,
        lookback_days=lookback_days,
    )

    updated_watchlist_ids: list[str] = []
    if update_watchlist_flags:
        for item in payload["watchlist_triggers"]["items"]:
            ent = store.get_entity(item["entity_id"])
            if ent is None:
                continue
            wl = dict(ent.get("watchlist_rules") or {})
            prev_event = bool(wl.get("event_hit"))
            prev_vol = bool(wl.get("volume_hit"))
            new_event = prev_event or bool(item["event_hit"])
            new_vol = prev_vol or bool(item["volume_hit"])
            if (
                new_event != prev_event
                or new_vol != prev_vol
                or wl.get("trigger_state") != item["trigger_state"]
            ):
                wl["event_hit"] = new_event
                wl["volume_hit"] = new_vol
                wl["trigger_state"] = item["trigger_state"]
                wl["last_evaluated_at"] = payload["computed_at"]
                try:
                    updated_ent = store.update_entity(ent["id"], {"watchlist_rules": wl})
                    item["lifecycle_stage"] = updated_ent["lifecycle_stage"]
                    updated_watchlist_ids.append(ent["id"])
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "logic_radar_watchlist_sync_failed",
                        entity_id=ent["id"],
                        error_type=type(exc).__name__,
                    )

    saved = store.save_radar_snapshot(payload, computed_at=payload["computed_at"])
    payload["snapshot_id"] = saved["id"]
    payload["cached"] = False
    payload["updated_watchlist_ids"] = updated_watchlist_ids
    log.info(
        "logic_radar_refreshed",
        snapshot_id=saved["id"],
        total_signals=payload["summary"]["total_signals"],
        updated_watchlist_count=len(updated_watchlist_ids),
    )
    return payload
