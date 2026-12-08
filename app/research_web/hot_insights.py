"""Hot Insights aggregator: real buy-side hot clusters, briefings, and 3-column detail data."""

from __future__ import annotations

import asyncio
import copy
import json
import math
import re
import time
from datetime import UTC, datetime
from typing import Any

from core.observability import get_logger

from .discovery.news import classify_sector
from .discovery.sources import stamp, string

log = get_logger(__name__)
CACHE_SECONDS = 90

_SUPPORT_SCORE = {"高": 16, "中高": 12, "中": 8, "低": 2}
_CN_6DIGIT_RE = re.compile(r"^\d{6}$")


def _normalize_symbol(raw: str, market_hint: str = "") -> str:
    code = string(raw, 40).strip().upper()
    if not code:
        return ""
    if "." in code:
        return code
    if _CN_6DIGIT_RE.fullmatch(code):
        if code.startswith(("60", "68")):
            return f"{code}.SH"
        if code.startswith(("00", "30")):
            return f"{code}.SZ"
        if code.startswith(("43", "83", "87", "92")):
            return f"{code}.BJ"
    if market_hint.upper() == "US":
        return f"{code}.US"
    if market_hint.upper() == "HK" and code.isdigit():
        return f"{code.zfill(5)}.HK"
    return code


def _safe_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
        return round(num, 2) if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _channels_for_theme(group: str, name: str, chain: str) -> list[str]:
    sector = classify_sector(name)
    if sector == "其他":
        sector = classify_sector(f"{group} {name}", chain)
    return ["全市场", sector]


def _extract_beneficiaries(market: dict[str, Any]) -> list[dict[str, Any]]:
    quotes_by_sym: dict[str, dict[str, Any]] = {}
    raw_quotes = market.get("live_quotes")
    if isinstance(raw_quotes, list):
        for q in raw_quotes:
            if isinstance(q, dict) and q.get("symbol"):
                quotes_by_sym[str(q["symbol"]).upper()] = q

    leaders_map = market.get("leaders") if isinstance(market.get("leaders"), dict) else {}
    entries: dict[str, dict[str, Any]] = {}

    for opp in market.get("opportunities") or []:
        if not isinstance(opp, dict):
            continue
        raw_sym = string(opp.get("symbol"), 40).strip()
        if not raw_sym:
            continue
        mkt = string(opp.get("market"), 16)
        norm = _normalize_symbol(raw_sym, mkt)
        q = quotes_by_sym.get(raw_sym.upper()) or quotes_by_sym.get(norm) or {}
        links = opp.get("links") if isinstance(opp.get("links"), list) else []
        first_quote = ""
        if links and isinstance(links[0], dict):
            first_quote = string(links[0].get("quote"), 180)
        role = string(opp.get("role"), 60) or "关联标的"
        entries[norm] = {
            "symbol": norm,
            "raw_symbol": raw_sym,
            "name": string(opp.get("name"), 80) or raw_sym,
            "market": mkt or ("CN" if norm.endswith((".SH", ".SZ", ".BJ")) else ""),
            "role": role,
            "is_core": "龙头" in role or "核心" in role or raw_sym.upper() in leaders_map,
            "pct_1d": _safe_float(q.get("pct")),
            "pct_5d": None,
            "price": _safe_float(q.get("price")),
            "currency": string(opp.get("currency") or q.get("currency"), 16),
            "logic": first_quote or string(opp.get("association"), 180) or role,
            "source": string(q.get("source"), 60),
        }

    for mem in market.get("members") or []:
        if not isinstance(mem, dict):
            continue
        raw_code = string(mem.get("code"), 40).strip()
        if not raw_code:
            continue
        norm = _normalize_symbol(raw_code, "CN")
        returns = mem.get("returns") if isinstance(mem.get("returns"), dict) else {}
        pct_1d = _safe_float(returns.get("1"))
        pct_5d = _safe_float(returns.get("5"))
        existing = entries.get(norm)
        if existing:
            if existing["pct_1d"] is None:
                existing["pct_1d"] = pct_1d
            existing["pct_5d"] = pct_5d
            continue
        entries[norm] = {
            "symbol": norm,
            "raw_symbol": raw_code,
            "name": string(mem.get("name"), 80) or raw_code,
            "market": "CN",
            "role": "A股核心成分",
            "is_core": True,
            "pct_1d": pct_1d,
            "pct_5d": pct_5d,
            "price": None,
            "currency": "CNY",
            "logic": f"A股主线代表标的 · 5日涨跌 {f'{pct_5d:+.2f}%' if pct_5d is not None else '待核验'}",
            "source": string(mem.get("source"), 60),
        }

    for sym, label in leaders_map.items():
        norm = _normalize_symbol(str(sym), "US" if str(sym).isalpha() else "")
        if norm in entries:
            entries[norm]["is_core"] = True
            continue
        q = quotes_by_sym.get(str(sym).upper()) or {}
        entries[norm] = {
            "symbol": norm,
            "raw_symbol": str(sym),
            "name": string(label, 80) or str(sym),
            "market": "US" if str(sym).isalpha() else "",
            "role": "产业龙头",
            "is_core": True,
            "pct_1d": _safe_float(q.get("pct")),
            "pct_5d": None,
            "price": _safe_float(q.get("price")),
            "currency": string(q.get("currency"), 16),
            "logic": "产业链海外/行业核心风向标",
            "source": string(q.get("source"), 60),
        }

    if not entries and market.get("proxy_code"):
        proxy_code = _normalize_symbol(str(market.get("proxy_code")))
        horizons = market.get("horizons") if isinstance(market.get("horizons"), dict) else {}
        h1 = horizons.get("1") if isinstance(horizons.get("1"), dict) else {}
        h5 = horizons.get("5") if isinstance(horizons.get("5"), dict) else {}
        entries[proxy_code] = {
            "symbol": proxy_code,
            "raw_symbol": str(market.get("proxy_code")),
            "name": string(market.get("proxy_name"), 80) or proxy_code,
            "market": "INDEX",
            "role": "指数代理",
            "is_core": True,
            "pct_1d": _safe_float(h1.get("return_pct")),
            "pct_5d": _safe_float(h5.get("return_pct")),
            "price": None,
            "currency": "CNY",
            "logic": string(market.get("summary") or market.get("mapping_note"), 180)
            or "公开指数行情代理（个股成分待补充）",
            "source": string(market.get("proxy_source"), 60),
        }

    ordered = sorted(
        entries.values(),
        key=lambda x: (
            0 if x["is_core"] else 1,
            0 if x["pct_1d"] is not None or x["pct_5d"] is not None else 1,
        ),
    )
    return ordered[:8]


def _extract_milestones(theme: dict[str, Any]) -> list[dict[str, str]]:
    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    next_check = string(theme.get("next_check"), 240).strip()
    if next_check:
        seen.add(next_check)
        rows.append({"window": "下一关键窗口", "event": next_check, "check": "主线核心验证节点"})
    for obs in theme.get("observations") or []:
        text = string(obs, 240).strip()
        if text and text not in seen:
            seen.add(text)
            rows.append({"window": "持续跟踪", "event": text, "check": "景气/基本面验证口径"})
    for exp in theme.get("explanations") or []:
        if not isinstance(exp, dict):
            continue
        ver = string(exp.get("verify"), 240).strip()
        if ver and ver not in seen:
            seen.add(ver)
            rows.append({"window": "分歧验证", "event": ver, "check": "预期差证伪/证实"})
    return rows[:6]


def _extract_divergences(theme: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for exp in theme.get("explanations") or []:
        if not isinstance(exp, dict):
            continue
        text = string(exp.get("explanation"), 400).strip()
        if not text:
            continue
        has_counter = bool(exp.get("counter_ids"))
        has_support = bool(exp.get("support_ids"))
        kind = (
            "counter"
            if has_counter and not has_support
            else "support" if has_support else "neutral"
        )
        rows.append(
            {
                "thesis": text,
                "verify": string(exp.get("verify"), 260).strip() or "待后续数据与公告核验",
                "kind": kind,
            }
        )
    return rows[:6]


def _heat_score(theme: dict[str, Any], market: dict[str, Any], doc_count: int) -> int:
    score = 56
    score += _SUPPORT_SCORE.get(string(theme.get("support_level"), 16), 4)
    activity = theme.get("activity") if isinstance(theme.get("activity"), dict) else {}
    if activity.get("active"):
        score += 12
    horizons = market.get("horizons") if isinstance(market.get("horizons"), dict) else {}
    h5 = horizons.get("5") if isinstance(horizons.get("5"), dict) else {}
    excess = _safe_float(h5.get("market_excess_pp"))
    if excess is not None:
        score += min(12, int(abs(excess) * 1.5))
    score += min(10, doc_count // 4)
    return max(50, min(98, score))


def build_hot_insights(
    payload: dict[str, Any],
    *,
    retrieved_at: str | None = None,
    aihot_summary: dict[str, Any] | None = None,
    local_hot_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project Golddata overview payload into structured Hot Insights channels, briefings, and clusters."""
    now_iso = retrieved_at or datetime.now(UTC).isoformat()
    reading_rows = payload.get("reading") if isinstance(payload.get("reading"), list) else []
    reading_by_id: dict[str, dict[str, Any]] = {}
    for row in reading_rows:
        if isinstance(row, dict) and row.get("id"):
            reading_by_id[str(row["id"])] = row

    trading_rows = payload.get("trading") if isinstance(payload.get("trading"), list) else []
    clusters: list[dict[str, Any]] = []
    for raw in trading_rows:
        if not isinstance(raw, dict):
            continue
        theme_id = string(raw.get("id") or raw.get("group"), 120).strip()
        name = string(raw.get("name"), 160).strip()
        if not theme_id or not name:
            continue
        group = string(raw.get("group") or theme_id, 120)
        chain_raw = string(raw.get("chain"), 400).strip()
        chain_steps = [step.strip() for step in re.split(r"[→\->]+", chain_raw) if step.strip()]
        market = raw.get("market") if isinstance(raw.get("market"), dict) else {}
        horizons = market.get("horizons") if isinstance(market.get("horizons"), dict) else {}
        h1 = horizons.get("1") if isinstance(horizons.get("1"), dict) else {}
        h5 = horizons.get("5") if isinstance(horizons.get("5"), dict) else {}
        h20 = horizons.get("20") if isinstance(horizons.get("20"), dict) else {}
        activity = raw.get("activity") if isinstance(raw.get("activity"), dict) else {}

        support_ids = [str(x) for x in (raw.get("support_ids") or []) if x]
        counter_ids = [str(x) for x in (raw.get("counter_ids") or []) if x]
        fp_map = (
            raw.get("event_fingerprints") if isinstance(raw.get("event_fingerprints"), dict) else {}
        )
        candidate_ids = list(dict.fromkeys([*support_ids, *counter_ids, *list(fp_map.keys())[:20]]))

        related_events: list[dict[str, Any]] = []
        for eid in candidate_ids:
            ev = reading_by_id.get(eid)
            if not ev:
                continue
            kind = "反证" if eid in counter_ids else "支撑" if eid in support_ids else "动态"
            related_events.append(
                {
                    "id": eid,
                    "title": string(ev.get("title"), 240) or "关联事件",
                    "published_at": stamp(ev.get("first_public_at") or ev.get("updated_at")),
                    "impact": string(ev.get("impact"), 40),
                    "kind": kind,
                    "summary": string(ev.get("last_change") or ev.get("priority_reason"), 260),
                    "source": "Golddata 事件库",
                }
            )
            if len(related_events) >= 10:
                break
        related_events.sort(key=lambda x: x.get("published_at") or "", reverse=True)

        doc_count = max(len(fp_map), len(related_events), len(support_ids) + len(counter_ids))
        heat = _heat_score(raw, market, doc_count)
        channels = _channels_for_theme(group, name, chain_raw)
        beneficiaries = _extract_beneficiaries(market)
        reason = string(raw.get("reason"), 420).strip()
        recent_change = string(raw.get("recent_change"), 420).strip()
        headline = f"{name}：{chain_steps[0]}" if chain_steps else name

        clusters.append(
            {
                "id": theme_id,
                "name": name,
                "title": headline,
                "group": group,
                "channel_buckets": channels,
                "heat_score": heat,
                "status": string(raw.get("status"), 40) or "跟踪中",
                "support_level": string(raw.get("support_level"), 20) or "中",
                "activity_label": string(activity.get("label"), 40),
                "activity_summary": string(activity.get("summary") or raw.get("market_quote"), 280),
                "thesis": reason or recent_change or "主线逻辑持续跟踪中，详见关联证据与预期差。",
                "recent_change": recent_change,
                "chain_raw": chain_raw,
                "chain_steps": chain_steps,
                "market": {
                    "as_of": string(market.get("as_of"), 40) or None,
                    "benchmark": string(market.get("benchmark"), 40) or "000300.SH",
                    "proxy_code": string(market.get("proxy_code"), 40) or None,
                    "proxy_name": string(market.get("proxy_name"), 80) or None,
                    "return_1d": _safe_float(h1.get("return_pct")),
                    "return_5d": _safe_float(h5.get("return_pct")),
                    "return_20d": _safe_float(h20.get("return_pct")),
                    "excess_1d": _safe_float(h1.get("market_excess_pp")),
                    "excess_5d": _safe_float(h5.get("market_excess_pp")),
                    "excess_20d": _safe_float(h20.get("market_excess_pp")),
                },
                "beneficiaries": beneficiaries,
                "divergences": _extract_divergences(raw),
                "milestones": _extract_milestones(raw),
                "related_events": related_events,
                "doc_count": doc_count,
                "updated_at": stamp(raw.get("updated_at") or raw.get("last_verified_at")),
            }
        )

    clusters.sort(
        key=lambda c: (
            c["heat_score"],
            1 if c["activity_label"] else 0,
            c["doc_count"],
        ),
        reverse=True,
    )
    for idx, cluster in enumerate(clusters, start=1):
        cluster["rank"] = f"{idx:02d}"

    channel_order = [
        "全市场",
        "宏观经济",
        "地缘与政策",
        "策略研究",
        "大科技",
        "制造与新能源",
        "大消费",
        "医药保健",
        "能源与基建",
        "金融与地产",
        "其他",
    ]
    channel_counts = {
        ch: sum(1 for c in clusters if ch in c["channel_buckets"]) for ch in channel_order
    }
    channels = [
        {"id": ch, "label": ch, "count": channel_counts[ch]}
        for ch in channel_order
        if ch == "全市场" or channel_counts[ch] > 0
    ]

    # Briefings (100% real data from daily_reading, AIHOT status, challenges/potential)
    daily_raw = (
        payload.get("daily_reading") if isinstance(payload.get("daily_reading"), dict) else {}
    )
    daily_items = [
        {
            "event_id": string(item.get("event_id"), 120),
            "title": string(
                (reading_by_id.get(str(item.get("event_id"))) or {}).get("title")
                or item.get("quote"),
                180,
            ),
            "quote": string(item.get("quote"), 240),
            "reason": string(item.get("reason"), 280),
        }
        for item in (daily_raw.get("items") or [])[:6]
        if isinstance(item, dict)
    ]

    challenges = [
        {
            "event_id": string(c.get("id"), 120),
            "title": string(c.get("title"), 180),
            "reason": string(c.get("last_change") or c.get("priority_reason"), 220),
            "kind": "反证挑战",
        }
        for c in (payload.get("challenges") or [])[:4]
        if isinstance(c, dict)
    ]
    potentials = [
        {
            "event_id": string(p.get("id"), 120),
            "title": string(p.get("title"), 180),
            "reason": string(p.get("last_change") or p.get("priority_reason"), 220),
            "kind": "潜在催化",
        }
        for p in (payload.get("potential") or [])[:4]
        if isinstance(p, dict)
    ]

    aihot_ready = bool(aihot_summary and aihot_summary.get("available"))
    briefings = [
        {
            "id": "daily_reading",
            "title": "每日精选研读",
            "badge": f"{len(daily_items)} 条精选" if daily_items else "待更新",
            "summary": (
                daily_items[0]["reason"]
                if daily_items
                else "当前时段暂无新增精选研读，点击下方热点主线查看产业链拆解。"
            ),
            "items": daily_items,
            "href": None,
        },
        {
            "id": "aihot",
            "title": "AIHOT 专题引擎",
            "badge": "已运行" if aihot_ready else "可前往配置",
            "summary": (
                string(aihot_summary.get("summary"), 200)
                if aihot_ready and aihot_summary
                else "AI 频道已聚合本机算力/光模块/存储/机器人主线；启用 AIHOT 后自动合并 AI 日报、周报与话题榜。"
            ),
            "items": [],
            "href": "#/aihot/daily" if aihot_ready else "#/aihot/manage",
        },
        {
            "id": "challenges_potential",
            "title": "反证与潜在催化",
            "badge": f"{len(challenges)} 反证 · {len(potentials)} 催化",
            "summary": (
                (challenges[0]["title"] if challenges else potentials[0]["title"])
                if (challenges or potentials)
                else "当前暂无显著反证或潜在催化告警。"
            ),
            "items": [*challenges, *potentials],
            "href": None,
        },
    ]

    return {
        "as_of": stamp(payload.get("as_of")),
        "retrieved_at": now_iso,
        "cache_stale": Boolean_or_false(payload.get("cache_stale")),
        "source_label": "Golddata 主线研判 · 产业链热点",
        "channels": channels,
        "briefings": briefings,
        "clusters": clusters,
        "local_hot_status": local_hot_status or {"state": "disabled"},
        "aihot_status": {"available": aihot_ready},
    }


def Boolean_or_false(value: Any) -> bool:
    return value is True


class HotInsightsCache:
    """Per-app bounded cache for Hot Insights to avoid hammering upstream."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._cached: dict[str, Any] | None = None
        self._cached_at: float = 0.0

    async def get(
        self, research: Any, hot_service: Any = None, *, refresh: bool = False
    ) -> dict[str, Any]:
        async with self._lock:
            now_mono = time.monotonic()
            if (
                self._cached is not None
                and not refresh
                and now_mono - self._cached_at < CACHE_SECONDS
            ):
                return copy.deepcopy(self._cached)

            local_status: dict[str, Any] = {"state": "disabled"}
            if hot_service is not None:
                try:
                    local_status = await hot_service.call("status")
                except Exception as exc:  # noqa: BLE001
                    log.warning("hot_insights_local_status_failed", error_type=type(exc).__name__)

            aihot_summary: dict[str, Any] | None = None
            ai_news_svc = getattr(research, "ai_news", None)
            if ai_news_svc is not None and hasattr(ai_news_svc, "status"):
                try:
                    st = ai_news_svc.status()
                    if isinstance(st, dict) and st.get("configured"):
                        aihot_summary = {
                            "available": True,
                            "summary": "AIHOT 自主资讯服务已就绪，点击可直达 AI 日报/周报/话题榜。",
                        }
                except Exception as exc:  # noqa: BLE001
                    log.warning("hot_insights_aihot_status_failed", error_type=type(exc).__name__)

            def _latest_disk_overview() -> dict[str, Any] | None:
                datahub = getattr(research, "datahub", None)
                snapshots = getattr(datahub, "snapshots", None)
                if datahub is None or snapshots is None or not hasattr(snapshots, "ids"):
                    return None
                candidates: list[tuple[str, str]] = []
                try:
                    for did in snapshots.ids("discovery"):
                        try:
                            meta = snapshots.detail("discovery", did)
                        except Exception as meta_exc:  # noqa: BLE001
                            log.debug(
                                "hot_insights_snapshot_detail_skipped",
                                error_type=type(meta_exc).__name__,
                            )
                            continue
                        if (
                            meta.get("provider") != "ext_golddata_intel"
                            or meta.get("status") not in {"snapshot", "complete"}
                            or int(meta.get("row_count") or 0) < 1
                        ):
                            continue
                        params = (meta.get("query") or {}).get("parameters") or {}
                        if params.get("dataset") != "overview":
                            continue
                        candidates.append((str(meta.get("retrieved_at") or ""), str(did)))
                    candidates.sort(reverse=True)
                    for _, ds_id in candidates[:5]:
                        try:
                            page = datahub.rows("discovery", ds_id, 0, 1)
                            items = page.get("items") if isinstance(page, dict) else None
                            if (
                                isinstance(items, list)
                                and items
                                and isinstance(items[0], dict)
                                and isinstance(items[0].get("trading"), list)
                                and items[0]["trading"]
                            ):
                                return items[0]
                        except Exception as row_exc:  # noqa: BLE001
                            log.debug(
                                "hot_insights_snapshot_row_skipped",
                                error_type=type(row_exc).__name__,
                            )
                            continue
                except Exception as disk_exc:  # noqa: BLE001
                    log.warning(
                        "hot_insights_disk_fallback_failed",
                        error_type=type(disk_exc).__name__,
                    )
                return None

            async def _load_overview(force_refresh: bool) -> dict[str, Any]:
                datahub = getattr(research, "datahub", None)
                if datahub is not None and hasattr(datahub, "query_system"):
                    res = await datahub.query_system(
                        "discovery",
                        "get_intel_feed",
                        {"feed": "overview", "impact": "medium_high"},
                        refresh=force_refresh,
                    )
                    if res.get("data_success"):
                        meta = res.get("provider_metadata") or {}
                        payload = meta.get("payload")
                        if isinstance(payload, dict):
                            return payload
                        dataset_id = res.get("dataset_id")
                        if isinstance(dataset_id, str) and dataset_id:
                            if hasattr(datahub, "rows"):
                                page = datahub.rows("discovery", dataset_id, 0, 1)
                                items = page.get("items") if isinstance(page, dict) else None
                                if isinstance(items, list) and items and isinstance(items[0], dict):
                                    return items[0]
                            raw_rows = datahub.snapshots.read("discovery", dataset_id, "rows.json")
                            rows = json.loads(raw_rows)
                            if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                                return rows[0]
                return await research.discovery.reader(
                    "/intelligence", {"impact": "medium_high", "view": "compact"}
                )

            try:
                payload = await _load_overview(refresh)
                result = build_hot_insights(
                    payload,
                    aihot_summary=aihot_summary,
                    local_hot_status=local_status,
                )
                if not result["clusters"] and not refresh:
                    payload = await _load_overview(True)
                    result = build_hot_insights(
                        payload,
                        aihot_summary=aihot_summary,
                        local_hot_status=local_status,
                    )
                if not result["clusters"]:
                    disk_payload = _latest_disk_overview()
                    if disk_payload is not None:
                        result = build_hot_insights(
                            disk_payload,
                            aihot_summary=aihot_summary,
                            local_hot_status=local_status,
                        )
                        result["cache_stale"] = True
                if result["clusters"]:
                    self._cached = result
                    self._cached_at = time.monotonic()
                log.info("hot_insights_built", clusters=len(result["clusters"]))
                return copy.deepcopy(result)
            except Exception as exc:  # noqa: BLE001
                log.warning("hot_insights_fetch_failed", error_type=type(exc).__name__)
                if self._cached is not None:
                    fallback = copy.deepcopy(self._cached)
                    fallback["cache_stale"] = True
                    return fallback
                disk_payload = _latest_disk_overview()
                if disk_payload is not None:
                    result = build_hot_insights(
                        disk_payload,
                        aihot_summary=aihot_summary,
                        local_hot_status=local_status,
                    )
                    result["cache_stale"] = True
                    self._cached = result
                    self._cached_at = time.monotonic()
                    return copy.deepcopy(result)
                if refresh:
                    try:
                        payload = await _load_overview(False)
                        result = build_hot_insights(
                            payload,
                            aihot_summary=aihot_summary,
                            local_hot_status=local_status,
                        )
                        if result["clusters"]:
                            result["cache_stale"] = True
                            return result
                    except Exception as fallback_exc:  # noqa: BLE001
                        log.warning(
                            "hot_insights_cache_fallback_failed",
                            error_type=type(fallback_exc).__name__,
                        )
                return build_hot_insights(
                    {
                        "trading": [],
                        "reading": [],
                        "daily_reading": {},
                        "challenges": [],
                        "potential": [],
                    },
                    aihot_summary=aihot_summary,
                    local_hot_status=local_status,
                )
