"""Hot Insights theme clustering, 2-way flash matching, and briefing projection."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from ..discovery.sources import stamp, string
from .scoring import _build_trend_points, _classify_trading_stage, _clean_theme_thesis
from .taxonomy import (
    _channels_for_theme,
    _clean_catalyst_label,
    _extract_beneficiaries,
    _extract_divergences,
    _extract_milestones,
    _extract_source_and_zh_headline,
    _heat_score,
    _match_citic_industry,
    _normalize_symbol,
    _safe_float,
    _theme_keywords,
)


def Boolean_or_false(value: Any) -> bool:
    return value is True


def match_themes_for_news(
    news_item: dict[str, Any],
    clusters: list[dict[str, Any]],
    *,
    limit: int = 2,
) -> list[dict[str, Any]]:
    """Deterministically link a discovery news item to cached active Hot clusters."""
    if not clusters or not isinstance(news_item, dict):
        return []
    raw_codes = news_item.get("asset_codes") or news_item.get("assets") or []
    news_symbols = {
        _normalize_symbol(str(c)) for c in raw_codes if isinstance(c, str) and c.strip()
    }
    news_symbols.discard("")
    title = string(news_item.get("title") or news_item.get("name"), 240)
    summary = string(
        news_item.get("summary")
        or news_item.get("description")
        or news_item.get("change")
        or news_item.get("content"),
        400,
    )
    haystack = f"{title} {summary}".lower()

    scored: list[tuple[int, dict[str, Any]]] = []
    for cluster in clusters:
        c_syms = {
            str(b.get("symbol") or "").upper()
            for b in (cluster.get("beneficiaries") or [])
            if isinstance(b, dict) and b.get("symbol")
        }
        c_names = {
            str(b.get("name") or "").strip().lower()
            for b in (cluster.get("beneficiaries") or [])
            if isinstance(b, dict) and len(str(b.get("name") or "").strip()) >= 2
        }
        score = 0
        if news_symbols and (news_symbols & c_syms):
            score += 10
        if any(nm in haystack for nm in c_names):
            score += 6
        keywords = cluster.get("match_keywords") or _theme_keywords(
            str(cluster.get("name") or ""), str(cluster.get("chain_raw") or "")
        )
        matched_kw = 0
        for kw in keywords:
            if len(kw) >= 2 and kw.lower() in haystack:
                matched_kw += 1
                if kw == cluster.get("name") or len(kw) >= 3:
                    score += 6
                else:
                    score += 3
        if score >= 6 or matched_kw >= 2:
            stage = cluster.get("trading_stage") or {}
            mkt = cluster.get("market") or {}
            scored.append(
                (
                    score,
                    {
                        "id": cluster["id"],
                        "rank": cluster.get("rank") or "",
                        "name": cluster["name"],
                        "return_5d": mkt.get("return_5d"),
                        "stage_code": stage.get("code"),
                        "stage_label": stage.get("label"),
                    },
                )
            )
    scored.sort(key=lambda pair: (-pair[0], pair[1]["rank"]))
    return [item for _, item in scored[:limit]]


def _match_flashes_for_cluster(
    cluster_name: str,
    keywords: list[str],
    beneficiaries: list[dict[str, Any]],
    flashes: list[dict[str, Any]],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    if not flashes:
        return []
    c_syms = {
        str(b.get("symbol") or "").upper()
        for b in beneficiaries
        if isinstance(b, dict) and b.get("symbol")
    }
    c_names = {
        str(b.get("name") or "").strip().lower()
        for b in beneficiaries
        if isinstance(b, dict) and len(str(b.get("name") or "").strip()) >= 2
    }
    matched: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in flashes:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("id") or "")
        if fid and fid in seen_ids:
            continue
        raw_codes = item.get("asset_codes") or item.get("assets") or []
        item_syms = {
            _normalize_symbol(str(c)) for c in raw_codes if isinstance(c, str) and c.strip()
        }
        title = string(item.get("title") or item.get("name"), 240)
        summary = string(item.get("summary") or item.get("description") or item.get("change"), 300)
        haystack = f"{title} {summary}".lower()
        hit = False
        reason = ""
        if c_syms and (c_syms & item_syms):
            hit = True
            reason = "命中受益标的"
        elif any(nm in haystack for nm in c_names):
            hit = True
            reason = "提及核心标的"
        elif cluster_name.lower() in haystack:
            hit = True
            reason = "命中主线词"
        else:
            kw_hits = [kw for kw in keywords if len(kw) >= 2 and kw.lower() in haystack]
            if len(kw_hits) >= 2 or (len(kw_hits) == 1 and len(kw_hits[0]) >= 3):
                hit = True
                reason = f"命中「{kw_hits[0]}」"
        if not hit:
            continue
        if fid:
            seen_ids.add(fid)
        channel = string(item.get("source_channel") or item.get("origin"), 24) or "radar"
        matched.append(
            {
                "id": fid,
                "title": title,
                "summary": summary,
                "published_at": item.get("published_at"),
                "source": (
                    "财联社电报"
                    if channel == "cls"
                    else string(item.get("publisher") or item.get("source"), 60) or "实时快讯"
                ),
                "origin": channel,
                "match_reason": reason,
                "url": item.get("url")
                or (
                    (item.get("materials") or [{}])[0].get("url")
                    if isinstance(item.get("materials"), list) and item.get("materials")
                    else None
                ),
            }
        )
        if len(matched) >= limit:
            break
    matched.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    return matched


def build_hot_insights(
    payload: dict[str, Any],
    *,
    retrieved_at: str | None = None,
    aihot_summary: dict[str, Any] | None = None,
    local_hot_status: dict[str, Any] | None = None,
    quant_industries: dict[str, dict[str, Any]] | None = None,
    recent_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Project Golddata overview payload into structured Hot Insights channels, briefings, and clusters."""
    now_iso = retrieved_at or datetime.now(UTC).isoformat()
    reading_rows = payload.get("reading")
    if not isinstance(reading_rows, list):
        reading_rows = []
    reading_by_id: dict[str, dict[str, Any]] = {}
    for row in reading_rows:
        if isinstance(row, dict) and row.get("id"):
            reading_by_id[str(row["id"])] = row

    trading_rows = payload.get("trading")
    if not isinstance(trading_rows, list):
        trading_rows = []
    focus_rows = payload.get("focuses")
    if not isinstance(focus_rows, list):
        focus_rows = []
    logic_rows = payload.get("logics")
    if not isinstance(logic_rows, list):
        logic_rows = []
    market_rows = payload.get("market")
    if not isinstance(market_rows, list):
        market_rows = []

    trading_by_id: dict[str, dict[str, Any]] = {}
    for r in trading_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                trading_by_id[tid] = r

    focus_by_id: dict[str, dict[str, Any]] = {}
    for r in focus_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                focus_by_id[tid] = r

    logic_by_id: dict[str, dict[str, Any]] = {}
    for r in logic_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                logic_by_id[tid] = r

    market_by_id: dict[str, dict[str, Any]] = {}
    for r in market_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                market_by_id[tid] = r

    ordered_ids = list(dict.fromkeys([*trading_by_id.keys(), *focus_by_id.keys()]))
    clusters: list[dict[str, Any]] = []
    for theme_id in ordered_ids:
        raw = trading_by_id.get(theme_id) or focus_by_id.get(theme_id) or {}
        is_trading_active = theme_id in trading_by_id
        logic = logic_by_id.get(theme_id) or {}
        name = string(raw.get("name") or logic.get("name"), 160).strip()
        if not theme_id or not name:
            continue
        group = string(raw.get("group") or theme_id, 120)
        chain_raw = string(raw.get("chain"), 400).strip()
        chain_steps = [step.strip() for step in re.split(r"[→\->]+", chain_raw) if step.strip()]
        raw_market = raw.get("market")
        if not isinstance(raw_market, dict):
            raw_market = {}
        top_market = market_by_id.get(theme_id) or {}
        market = {**top_market, **raw_market}
        if not market.get("members") and isinstance(logic.get("assets"), dict):
            market["members"] = [
                {"code": code, "name": cname, "returns": {}, "source": "主题研究篮子"}
                for code, cname in list(logic["assets"].items())[:8]
            ]
        horizons = market.get("horizons")
        if not isinstance(horizons, dict):
            horizons = {}
        h1 = horizons.get("1")
        if not isinstance(h1, dict):
            h1 = {}
        h5 = horizons.get("5")
        if not isinstance(h5, dict):
            h5 = {}
        h20 = horizons.get("20")
        if not isinstance(h20, dict):
            h20 = {}
        activity = raw.get("activity")
        if not isinstance(activity, dict):
            activity = {}

        support_ids = [str(x) for x in (raw.get("support_ids") or []) if x]
        counter_ids = [str(x) for x in (raw.get("counter_ids") or []) if x]
        fp_map = raw.get("event_fingerprints")
        if not isinstance(fp_map, dict):
            fp_map = {}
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
        channels = _channels_for_theme(group, name, chain_raw)
        beneficiaries = _extract_beneficiaries(market)
        logic_aliases = [
            string(a, 40).strip()
            for a in (logic.get("aliases") or [])
            if isinstance(a, str) and 2 <= len(a.strip()) <= 18
        ]
        keywords = list(dict.fromkeys([*_theme_keywords(name, chain_raw), *logic_aliases]))[:10]
        matched_flashes = _match_flashes_for_cluster(
            name, keywords, beneficiaries, recent_news or []
        )
        heat = min(
            98,
            _heat_score(raw, doc_count, recent_flash_count=len(matched_flashes))
            + (4 if is_trading_active else 0),
        )
        reason = string(raw.get("reason"), 420).strip()
        recent_change = string(raw.get("recent_change"), 420).strip()
        hypothesis = string(logic.get("hypothesis"), 400).strip()
        catalyst_label = _clean_catalyst_label(name, chain_steps)
        headline = f"{name}：{catalyst_label}" if catalyst_label else name
        support_level = string(raw.get("support_level"), 20) or "中"
        market_view = {
            "as_of": string(market.get("as_of"), 40) or None,
            "benchmark": string(market.get("benchmark"), 40) or "000300.SH",
            "proxy_code": string(market.get("proxy_code"), 40) or None,
            "proxy_name": string(
                market.get("proxy_name") or logic.get("industry_benchmark_name"), 80
            )
            or None,
            "return_1d": _safe_float(h1.get("return_pct")),
            "return_5d": _safe_float(h5.get("return_pct")),
            "return_20d": _safe_float(h20.get("return_pct")),
            "excess_1d": _safe_float(h1.get("market_excess_pp")),
            "excess_5d": _safe_float(h5.get("market_excess_pp")),
            "excess_20d": _safe_float(h20.get("market_excess_pp")),
            "trend_points": _build_trend_points(
                _safe_float(h1.get("return_pct")),
                _safe_float(h5.get("return_pct")),
                _safe_float(h20.get("return_pct")),
            ),
        }
        quant_ind = _match_citic_industry(name, chain_raw, channels, quant_industries)
        divergences = _extract_divergences(raw)
        if len(divergences) < 3 and isinstance(logic.get("falsifiers"), list):
            for fls in logic["falsifiers"]:
                f_txt = string(fls, 180).strip()
                if f_txt and len(divergences) < 5:
                    divergences.append(
                        {
                            "thesis": f"证伪条件：{f_txt}",
                            "verify": "触发即重新评估主线",
                            "kind": "counter",
                        }
                    )
        milestones = _extract_milestones(raw)
        if len(milestones) < 4 and isinstance(logic.get("indicators"), list):
            existing_ms = {m["event"] for m in milestones}
            for ind in logic["indicators"]:
                i_txt = string(ind, 180).strip()
                if i_txt and i_txt not in existing_ms and len(milestones) < 6:
                    existing_ms.add(i_txt)
                    milestones.append(
                        {"window": "高频指标", "event": i_txt, "check": "景气度与兑现跟踪"}
                    )
        display_thesis, evidence_note = _clean_theme_thesis(
            reason, recent_change, chain_steps, milestones, related_events, hypothesis=hypothesis
        )
        counter_count = len(counter_ids) + sum(
            1 for d in _extract_divergences(raw) if d.get("kind") == "counter"
        )
        trading_stage, catalyst_priority = _classify_trading_stage(
            market=market_view,
            active=bool(activity.get("active")) or is_trading_active,
            support_level=support_level,
            counter_count=counter_count,
            recent_flash_count=len(matched_flashes),
            quant_industry=quant_ind,
        )

        clusters.append(
            {
                "id": theme_id,
                "name": name,
                "title": headline,
                "group": group,
                "is_trading_active": is_trading_active,
                "channel_buckets": channels,
                "heat_score": heat,
                "catalyst_priority": catalyst_priority,
                "trading_stage": trading_stage,
                "status": string(raw.get("status"), 40) or "跟踪中",
                "support_level": support_level,
                "activity_label": string(activity.get("label"), 40),
                "activity_summary": string(activity.get("summary") or raw.get("market_quote"), 280),
                "thesis": display_thesis,
                "hypothesis": hypothesis,
                "evidence_note": evidence_note,
                "recent_change": recent_change,
                "chain_raw": chain_raw,
                "chain_steps": chain_steps,
                "match_keywords": keywords,
                "market": market_view,
                "beneficiaries": beneficiaries,
                "divergences": divergences,
                "milestones": milestones,
                "related_events": related_events,
                "recent_flashes": matched_flashes,
                "recent_flash_count": len(matched_flashes),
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
    channel_summaries = [
        {"id": ch, "label": ch, "count": channel_counts[ch]}
        for ch in channel_order
        if ch == "全市场" or channel_counts[ch] > 0
    ]

    daily_raw = payload.get("daily_reading")
    if not isinstance(daily_raw, dict):
        daily_raw = {}
    daily_items: list[dict[str, Any]] = []
    cluster_by_id = {c["id"]: c for c in clusters}
    for item in (daily_raw.get("items") or [])[:6]:
        if not isinstance(item, dict):
            continue
        title_txt = string(
            (reading_by_id.get(str(item.get("event_id"))) or {}).get("title") or item.get("quote"),
            180,
        )
        reason_txt = string(item.get("reason"), 280)
        zh_title, orig_en, source_badge, display_reason = _extract_source_and_zh_headline(
            title_txt, reason_txt
        )
        quote_txt = orig_en
        matched = match_themes_for_news(
            {"title": f"{zh_title} {title_txt}", "summary": reason_txt}, clusters, limit=2
        )
        eid = string(item.get("event_id"), 120)
        daily_items.append(
            {
                "event_id": eid,
                "title": zh_title or title_txt,
                "quote": quote_txt,
                "reason": display_reason,
                "kind": source_badge or None,
                "matched_themes": matched,
            }
        )
        for mt in matched:
            target = cluster_by_id.get(mt["id"])
            if target is None:
                continue
            existing_ids = {ev.get("id") for ev in target.get("related_events") or []}
            ev_key = eid or f"daily-{len(daily_items)}"
            if ev_key not in existing_ids:
                target.setdefault("related_events", []).insert(
                    0,
                    {
                        "id": ev_key,
                        "title": zh_title or title_txt,
                        "published_at": stamp(payload.get("as_of")),
                        "impact": "high",
                        "kind": "动态",
                        "summary": reason_txt or orig_en,
                        "source": source_badge or "全球精选研读",
                    },
                )

    challenges = []
    for c in (payload.get("challenges") or [])[:4]:
        if not isinstance(c, dict):
            continue
        c_title = string(c.get("title"), 180)
        c_reason = string(c.get("last_change") or c.get("priority_reason"), 220)
        challenges.append(
            {
                "event_id": string(c.get("id"), 120),
                "title": c_title,
                "reason": c_reason,
                "kind": "反证挑战",
                "matched_themes": match_themes_for_news(
                    {"title": c_title, "summary": c_reason}, clusters, limit=2
                ),
            }
        )
    potentials = []
    for p in (payload.get("potential") or [])[:4]:
        if not isinstance(p, dict):
            continue
        p_title = string(p.get("title"), 180)
        p_reason = string(p.get("last_change") or p.get("priority_reason"), 220)
        potentials.append(
            {
                "event_id": string(p.get("id"), 120),
                "title": p_title,
                "reason": p_reason,
                "kind": "潜在催化",
                "matched_themes": match_themes_for_news(
                    {"title": p_title, "summary": p_reason}, clusters, limit=2
                ),
            }
        )

    aihot_ready = bool(aihot_summary and aihot_summary.get("available"))
    aihot_mode = (
        string(aihot_summary.get("mode"), 32) if aihot_ready and aihot_summary else "unconfigured"
    )
    raw_aihot_items = (
        aihot_summary.get("items", [])
        if aihot_ready
        and isinstance(aihot_summary, dict)
        and isinstance(aihot_summary.get("items"), list)
        else []
    )
    aihot_items = [
        {
            **it,
            "matched_themes": match_themes_for_news(
                {"title": str(it.get("title") or ""), "summary": str(it.get("reason") or "")},
                clusters,
                limit=2,
            ),
        }
        for it in raw_aihot_items
        if isinstance(it, dict)
    ]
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
            "title": "AIHOT 科技热点",
            "badge": (
                string(aihot_summary.get("daily_date"), 20)[-5:]
                if aihot_ready and aihot_summary and aihot_summary.get("daily_date")
                else ("实时" if aihot_ready else "可配置")
            ),
            "summary": (
                string(aihot_summary.get("summary"), 200)
                if aihot_ready and aihot_summary
                else "AI 频道已聚合算力/光模块/存储/机器人主线；直连 aihot.news 后自动同步 AI 日报与 Top 10 热点。"
            ),
            "items": aihot_items,
            "mode": aihot_mode,
            "daily_date": (
                aihot_summary.get("daily_date") if aihot_ready and aihot_summary else None
            ),
            "href": (
                None
                if aihot_mode == "remote_mcp"
                else ("#/aihot/daily" if aihot_ready else "#/aihot/manage")
            ),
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
        "source_label": "Golddata 主线研判 · 国盛拥挤度 · 财联社实时脉冲",
        "channels": channel_summaries,
        "briefings": briefings,
        "clusters": clusters,
        "local_hot_status": local_hot_status or {"state": "disabled"},
        "aihot_status": {
            "available": aihot_ready,
            "mode": aihot_mode,
            "daily_date": (
                aihot_summary.get("daily_date") if aihot_ready and aihot_summary else None
            ),
            "source_url": (
                aihot_summary.get("source_url") if aihot_ready and aihot_summary else None
            ),
        },
        "quant_enrichment_ready": bool(quant_industries),
    }
