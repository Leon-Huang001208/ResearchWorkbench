"""Beta/Alpha Attribution & Source Credit Flywheel for Logic OS.

Strict constraints:
- ZERO `research_engine` imports.
- ZERO `core.pit_time` or `core.symbols` imports.
- Read-only PIT lake access via `LogicPitBridge._open_lake_ro()`.
- Never break `GET /api/research/pit-cockpit/journal` if Logic DB is empty or unavailable.
"""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any

from core.observability import get_logger

from .models import normalize_logic_symbol, parse_iso_date_safe
from .pit_bridge import LogicPitBridge
from .storage import LogicStore, utc_now_iso

log = get_logger(__name__)

_TONE_RANK = {"danger": 3, "warning": 2, "info": 1, "ok": 0}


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


def _safe_json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _calc_window_return_pct(
    conn: sqlite3.Connection,
    *,
    table: str,
    where_sql: str,
    where_params: tuple[Any, ...],
    start_date: str,
    end_date: str | None,
    horizon_days: int,
) -> float | None:
    """Compute percentage return from first bar >= start_date to last bar <= end_date (or horizon)."""
    if not _table_exists(conn, table):
        return None
    start_row = conn.execute(
        f"""
        SELECT trade_date, close
        FROM {table}
        WHERE {where_sql} AND trade_date >= ? AND close IS NOT NULL AND close > 0
        ORDER BY trade_date ASC
        LIMIT 1
        """,
        (*where_params, start_date),
    ).fetchone()
    if start_row is None:
        return None
    start_close = _to_float(start_row["close"])
    if start_close is None or start_close <= 0:
        return None

    eff_end = end_date
    if not eff_end:
        st_dt = parse_iso_date_safe(str(start_row["trade_date"]))
        if st_dt is not None:
            eff_end = (st_dt + timedelta(days=horizon_days)).isoformat()

    if eff_end:
        end_row = conn.execute(
            f"""
            SELECT trade_date, close
            FROM {table}
            WHERE {where_sql} AND trade_date <= ? AND trade_date >= ? AND close IS NOT NULL AND close > 0
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            (*where_params, eff_end, str(start_row["trade_date"])),
        ).fetchone()
    else:
        end_row = conn.execute(
            f"""
            SELECT trade_date, close
            FROM {table}
            WHERE {where_sql} AND trade_date >= ? AND close IS NOT NULL AND close > 0
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            (*where_params, str(start_row["trade_date"])),
        ).fetchone()

    if end_row is None or str(end_row["trade_date"]) == str(start_row["trade_date"]):
        return None
    end_close = _to_float(end_row["close"])
    if end_close is None or end_close <= 0:
        return None
    return round((end_close / start_close - 1.0) * 100.0, 2)


def _resolve_sw1_name(
    conn: sqlite3.Connection | None,
    *,
    symbol: str,
    theme: dict[str, Any] | None,
) -> str | None:
    if theme:
        sw1_list = theme.get("sw1_industries") or []
        if sw1_list and str(sw1_list[0]).strip():
            return str(sw1_list[0]).strip()
    if conn is None:
        return None
    if _table_exists(conn, "industry_membership_pit"):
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
    if _table_exists(conn, "dim_assets"):
        row = conn.execute(
            "SELECT sector_sw1 FROM dim_assets WHERE symbol = ? LIMIT 1",
            (symbol,),
        ).fetchone()
        if row and row["sector_sw1"]:
            return str(row["sector_sw1"]).strip()
    return None


def enrich_cockpit_journal_entries(
    *,
    store: LogicStore,
    entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attach `logic_link`, `logic_alert`, and `beta_alpha` onto PIT cockpit journal entries."""
    if not entries:
        return entries

    try:
        entry_ids = [str(e.get("entry_id") or "") for e in entries if e.get("entry_id")]
        links_by_entry = {
            item["entry_id"]: item for item in store.list_journal_links(entry_ids=entry_ids)
        }
        entities = store.list_entities(include_archived=False)
        entities_by_id = {e["id"]: e for e in entities}
        entities_by_sym = {e["symbol"]: e for e in entities}
        themes_by_slug = {t["slug"]: t for t in store.list_themes(include_archived=True)}
        claims = store.list_claims(target_kind="entity")
    except Exception as exc:  # noqa: BLE001 - never break cockpit journal
        log.warning("logic_cockpit_enrich_failed", error_type=type(exc).__name__)
        return entries

    today = _today_date()
    overdue_by_ent: dict[str, int] = {}
    for c in claims:
        if c["status"] in {"open", "overdue"} and c.get("verify_deadline"):
            dl = parse_iso_date_safe(c["verify_deadline"])
            if dl is not None and dl < today:
                overdue_by_ent[c["target_id"]] = overdue_by_ent.get(c["target_id"], 0) + 1

    enriched: list[dict[str, Any]] = []
    for raw_entry in entries:
        entry = dict(raw_entry)
        entry_id = str(entry.get("entry_id") or "")
        raw_sym = str(entry.get("symbol") or "")
        try:
            norm_sym = normalize_logic_symbol(raw_sym)
        except ValueError:
            norm_sym = raw_sym.upper()

        link = links_by_entry.get(entry_id)
        ent: dict[str, Any] | None = None
        if link and link.get("entity_id"):
            ent = entities_by_id.get(link["entity_id"])
        if ent is None:
            ent = entities_by_sym.get(norm_sym)

        theme_slug = (link.get("theme_slug") if link else None) or (
            ent.get("primary_theme_slug") if ent else None
        )
        theme = themes_by_slug.get(theme_slug or "") if theme_slug else None

        if link or ent:
            entry["logic_link"] = {
                "linked": link is not None,
                "entry_id": entry_id,
                "symbol": norm_sym,
                "entity_id": ent["id"] if ent else (link.get("entity_id") if link else None),
                "entity_name": ent["name"] if ent else None,
                "theme_slug": theme["slug"] if theme else theme_slug,
                "theme_name": theme["name"] if theme else None,
                "claim_id": link.get("claim_id") if link else None,
                "source_id": link.get("source_id") if link else None,
                "lifecycle_stage": ent["lifecycle_stage"] if ent else None,
                "verdict_tier": ent["verdict_tier"] if ent else None,
            }
        else:
            entry["logic_link"] = None

        # Compute Logic Alert badge + reasons
        if ent or theme:
            tone = "ok"
            label = "逻辑跟踪正常"
            reasons: list[str] = []

            def _upgrade(
                new_tone: str,
                new_label: str,
                reason: str,
                _reasons: list[str] = reasons,
            ) -> None:
                nonlocal tone, label
                _reasons.append(reason)
                if _TONE_RANK[new_tone] > _TONE_RANK[tone]:
                    tone = new_tone
                    label = new_label

            if ent:
                rule = ent.get("beta_alpha_rule") or {}
                l2 = ent.get("forensic_layer2") or {}
                danger_l2 = [
                    v.get("label") or k
                    for k, v in l2.items()
                    if isinstance(v, dict) and v.get("status") == "danger"
                ]
                if (
                    ent["lifecycle_stage"] == "blocked_refuted"
                    or ent["verdict_tier"] == "high_risk_blocked"
                    or rule.get("compliance_block")
                ):
                    detail = rule.get("compliance_reason") or "高危拦截/已证伪"
                    _upgrade("danger", "逻辑红灯 · 高危拦截", f"标的处于高危拦截状态：{detail}")
                if (
                    ent["verdict_tier"] == "beta_flawed"
                    or ent["lifecycle_stage"] == "beta_trade_only"
                ):
                    _upgrade(
                        "warning",
                        "逻辑红灯 · 禁长拿" if danger_l2 else "逻辑黄灯 · 禁长拿",
                        "瑕疵沾Beta标的：仅限趋势博弈，严禁长拿或逆势补仓",
                    )
                if danger_l2 and tone != "danger":
                    _upgrade(
                        "danger",
                        "法证红灯 · 禁长拿",
                        f"二层法证红灯：{'、'.join(danger_l2[:2])}",
                    )
                overdue_cnt = overdue_by_ent.get(ent["id"], 0)
                if overdue_cnt > 0:
                    _upgrade(
                        "warning",
                        f"逾期命题 ({overdue_cnt})",
                        f"存在 {overdue_cnt} 条超过验证截止日的未裁决命题",
                    )

            if theme and theme["beta_stage"] in {"overseas_suppressed", "ebbing", "exhausted"}:
                stage_label = {
                    "overseas_suppressed": "海外锚压制",
                    "ebbing": "主线退潮",
                    "exhausted": "主线透支",
                }.get(theme["beta_stage"], theme["beta_stage"])
                _upgrade(
                    "warning",
                    stage_label,
                    f"归属主线「{theme['name']}」处于 {theme['beta_stage']} 阶段",
                )

            href = (
                f"#/frameworks/entities/{ent['id']}"
                if ent
                else f"#/frameworks/themes/{theme['slug']}"
            )
            entry["logic_alert"] = {
                "tone": tone,
                "label": label,
                "reasons": reasons,
                "entity_id": ent["id"] if ent else None,
                "theme_slug": theme["slug"] if theme else None,
                "href": href,
            }
        else:
            entry["logic_alert"] = None

        if link and (
            link.get("stock_return_pct") is not None
            or link.get("sector_beta_pct") is not None
            or link.get("alpha_return_pct") is not None
        ):
            entry["beta_alpha"] = {
                "stock_return_pct": link.get("stock_return_pct"),
                "sector_beta_pct": link.get("sector_beta_pct"),
                "alpha_return_pct": link.get("alpha_return_pct"),
                "computed_at": link.get("computed_at"),
            }
        else:
            entry["beta_alpha"] = None

        enriched.append(entry)

    return enriched


def recompute_beta_alpha_attribution(
    *,
    store: LogicStore,
    pit: LogicPitBridge,
    entry_ids: list[str] | None = None,
    include_claims: bool = True,
    horizon_days: int = 60,
    snapshot_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Decompose Alpha = Stock Return - SW1 Sector Beta and update source credit flywheel."""
    computed_at = utc_now_iso()
    overrides = snapshot_overrides or {}

    links = store.list_journal_links(entry_ids=entry_ids)
    themes_by_slug = {t["slug"]: t for t in store.list_themes(include_archived=True)}
    entities = store.list_entities(include_archived=True)
    entities_by_id = {e["id"]: e for e in entities}
    all_claims = store.list_claims()
    claims_by_id = {c["id"]: c for c in all_claims}

    conn, _ = pit._open_lake_ro()
    pit_available = conn is not None

    journal_rows_by_id: dict[str, dict[str, Any]] = {}
    if conn is not None:
        try:
            if _table_exists(conn, "trade_decision_journal"):
                rows = conn.execute("""
                    SELECT entry_id, symbol, action, trade_date, snapshot_7d_json
                    FROM trade_decision_journal
                    """).fetchall()
                for r in rows:
                    env = _safe_json_dict(r["snapshot_7d_json"])
                    journal_rows_by_id[str(r["entry_id"])] = {
                        "entry_id": str(r["entry_id"]),
                        "symbol": str(r["symbol"]),
                        "action": str(r["action"] or "buy").lower(),
                        "trade_date": str(r["trade_date"]),
                        "status": str(
                            env.get("status")
                            or ("CLOSED" if env.get("exit_price") is not None else "OPEN")
                        ).upper(),
                        "fill_price": _to_float(env.get("fill_price")),
                        "planned_price": _to_float(env.get("planned_price")),
                        "exit_price": _to_float(env.get("exit_price")),
                        "exit_date": env.get("exit_date"),
                        "realized_pnl_pct": _to_float(env.get("realized_pnl_pct")),
                    }
        except sqlite3.Error as exc:
            log.warning("logic_attribution_journal_read_failed", error_type=type(exc).__name__)

    source_alpha_samples: dict[str, list[float]] = {}
    updated_links: list[dict[str, Any]] = []
    evaluated_claims_count = 0

    try:
        # 1. Decompose linked cockpit journal entries
        for link in links:
            eid = link["entry_id"]
            sym = link["symbol"]
            jrow = journal_rows_by_id.get(eid)
            ov = overrides.get(eid) if isinstance(overrides.get(eid), dict) else {}

            ent = entities_by_id.get(link.get("entity_id") or "")
            theme_slug = link.get("theme_slug") or (ent.get("primary_theme_slug") if ent else None)
            theme = themes_by_slug.get(theme_slug or "") if theme_slug else None

            stock_ret = _to_float(ov.get("stock_return_pct"))
            sector_beta = _to_float(ov.get("sector_beta_pct"))

            trade_date = (
                str(ov.get("trade_date") or "")
                or (jrow["trade_date"] if jrow else "")
                or str(link.get("created_at") or "")[:10]
            )
            exit_date = str(ov.get("exit_date") or "") or (
                str(jrow["exit_date"]) if jrow and jrow.get("exit_date") else None
            )
            action = (jrow["action"] if jrow else "buy") or "buy"
            direction_mult = -1.0 if action == "sell" else 1.0

            if stock_ret is None and jrow is not None:
                if jrow["realized_pnl_pct"] is not None:
                    stock_ret = round(jrow["realized_pnl_pct"], 2)
                elif jrow["exit_price"] is not None:
                    ref_px = jrow["fill_price"] or jrow["planned_price"]
                    if ref_px and ref_px > 0:
                        stock_ret = round(
                            ((jrow["exit_price"] / ref_px) - 1.0) * 100.0 * direction_mult, 2
                        )

            if stock_ret is None and conn is not None and trade_date:
                raw_ret = _calc_window_return_pct(
                    conn,
                    table="bars_daily_raw",
                    where_sql="symbol = ?",
                    where_params=(sym,),
                    start_date=trade_date,
                    end_date=exit_date,
                    horizon_days=horizon_days,
                )
                if raw_ret is not None:
                    stock_ret = round(raw_ret * direction_mult, 2)

            if stock_ret is None:
                stock_ret = _to_float(link.get("stock_return_pct"))

            if sector_beta is None and conn is not None and trade_date:
                sw1_name = _resolve_sw1_name(conn, symbol=sym, theme=theme)
                if sw1_name:
                    raw_beta = _calc_window_return_pct(
                        conn,
                        table="index_daily_bars",
                        where_sql="kind = 'sw1' AND name = ?",
                        where_params=(sw1_name,),
                        start_date=trade_date,
                        end_date=exit_date,
                        horizon_days=horizon_days,
                    )
                    if raw_beta is not None:
                        sector_beta = round(raw_beta * direction_mult, 2)

            if sector_beta is None:
                prev_beta = _to_float(link.get("sector_beta_pct"))
                sector_beta = (
                    prev_beta if prev_beta is not None else (0.0 if stock_ret is not None else None)
                )

            if stock_ret is not None and sector_beta is not None:
                alpha_ret = round(stock_ret - sector_beta, 2)
                updated = store.update_journal_link_attribution(
                    eid,
                    stock_return_pct=stock_ret,
                    sector_beta_pct=sector_beta,
                    alpha_return_pct=alpha_ret,
                    computed_at=computed_at,
                )
                if updated is not None:
                    updated_links.append(updated)

                src_id = link.get("source_id")
                if not src_id and link.get("claim_id") and link["claim_id"] in claims_by_id:
                    src_id = claims_by_id[link["claim_id"]].get("source_id")
                if src_id:
                    source_alpha_samples.setdefault(str(src_id), []).append(alpha_ret)

        # 2. Decompose resolved/dated claims to feed source credit flywheel
        if include_claims:
            for c in all_claims:
                if c["target_kind"] != "entity":
                    continue
                src_id = c.get("source_id")
                if not src_id:
                    continue
                if c["status"] not in {"supported", "refuted"} and not c.get("source_date"):
                    continue
                ent = entities_by_id.get(c["target_id"])
                if ent is None:
                    continue
                sym = ent["symbol"]
                theme = themes_by_slug.get(ent.get("primary_theme_slug") or "")
                snap = c.get("metrics_snapshot") or {}

                c_alpha = _to_float(snap.get("alpha_return_pct"))
                if c_alpha is None:
                    c_stock = _to_float(snap.get("stock_return_pct"))
                    c_beta = _to_float(snap.get("sector_beta_pct"))
                    start_dt = str(c.get("source_date") or c.get("created_at") or "")[:10]
                    end_dt = c.get("verify_deadline")
                    if c_stock is None and conn is not None and start_dt:
                        c_stock = _calc_window_return_pct(
                            conn,
                            table="bars_daily_raw",
                            where_sql="symbol = ?",
                            where_params=(sym,),
                            start_date=start_dt,
                            end_date=end_dt,
                            horizon_days=horizon_days,
                        )
                    if c_beta is None and conn is not None and start_dt:
                        sw1_name = _resolve_sw1_name(conn, symbol=sym, theme=theme)
                        if sw1_name:
                            c_beta = _calc_window_return_pct(
                                conn,
                                table="index_daily_bars",
                                where_sql="kind = 'sw1' AND name = ?",
                                where_params=(sw1_name,),
                                start_date=start_dt,
                                end_date=end_dt,
                                horizon_days=horizon_days,
                            )
                    if c_stock is not None:
                        eff_beta = c_beta if c_beta is not None else 0.0
                        mult = -1.0 if c.get("stance") == "bearish" else 1.0
                        c_alpha = round((c_stock - eff_beta) * mult, 2)

                if c_alpha is not None:
                    source_alpha_samples.setdefault(str(src_id), []).append(c_alpha)
                    evaluated_claims_count += 1
    finally:
        if conn is not None:
            conn.close()

    # 3. Recompute source credit win rates + avg_alpha_60d_pct
    sources = store.list_sources()
    supported_by_src: dict[str, int] = {}
    refuted_by_src: dict[str, int] = {}
    name_to_src_id = {s["name"]: s["id"] for s in sources}
    for c in all_claims:
        sid = c.get("source_id") or name_to_src_id.get(c.get("source_label") or "")
        if not sid:
            continue
        if c["status"] == "supported":
            supported_by_src[sid] = supported_by_src.get(sid, 0) + 1
        elif c["status"] == "refuted":
            refuted_by_src[sid] = refuted_by_src.get(sid, 0) + 1

    updated_sources_count = 0
    for s in sources:
        sid = s["id"]
        samples = source_alpha_samples.get(sid) or []
        avg_alpha = round(sum(samples) / len(samples), 2) if samples else s.get("avg_alpha_60d_pct")
        sup_cnt = supported_by_src.get(sid, 0)
        ref_cnt = refuted_by_src.get(sid, 0)
        store.update_source_credit_metrics(
            sid,
            avg_alpha_60d_pct=avg_alpha,
            claims_supported=sup_cnt,
            claims_refuted=ref_cnt,
        )
        updated_sources_count += 1

    refreshed_sources = store.list_sources()
    log.info(
        "logic_attribution_recomputed",
        pit_available=pit_available,
        updated_links=len(updated_links),
        evaluated_claims=evaluated_claims_count,
        updated_sources=updated_sources_count,
    )
    return {
        "computed_at": computed_at,
        "pit_available": pit_available,
        "updated_links_count": len(updated_links),
        "evaluated_claims_count": evaluated_claims_count,
        "updated_sources_count": updated_sources_count,
        "links": updated_links,
        "sources": refreshed_sources,
    }
