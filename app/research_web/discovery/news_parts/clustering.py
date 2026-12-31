"""Event clustering and snapshot projection helpers for News Center."""

from __future__ import annotations

import math
import time
from datetime import UTC, datetime
from typing import Any

from ..sources import safe_url
from .constants import (
    BASE_SRC_RE,
    CATS,
    EXTRA_CATS,
    HOT_KW_RE,
    KEEP_MS,
    MAX_EVENTS_RETURNED,
    MEDIA_FEED_SPECS,
    SHANGHAI_TZ,
    _bigrams,
    _is_english_text,
)
from .context_matching import _annotate_events_context


def build_events(
    items: list[dict[str, Any]],
    *,
    now_ms: int | None = None,
    holdings: list[dict[str, Any]] | None = None,
    watchlist: list[dict[str, Any]] | None = None,
    logic_themes: list[dict[str, Any]] | None = None,
    asset_names: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Cluster items by inverted-bigram Jaccard similarity (>=0.45, 12h window) and score heat."""
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    sorted_items = sorted(items, key=lambda x: int(x.get("ts") or 0))
    clusters: list[dict[str, Any]] = []
    bigram_index: dict[str, list[int]] = {}
    win_ms = 12 * 3600 * 1000

    for item in sorted_items:
        title = str(item.get("title") or "")
        text = str(item.get("text") or "")
        ts = int(item.get("ts") or 0)
        key_text = title + (text[:40] if len(title) < 20 else "")
        grams = _bigrams(key_text)
        g_size = len(grams)
        best: dict[str, Any] | None = None
        best_score = 0.0

        if g_size > 0:
            min_idx = max(0, len(clusters) - 500)
            min_size = math.ceil(g_size * 0.45)
            max_size = math.floor(g_size / 0.45)
            overlap: dict[int, int] = {}
            for bg in grams:
                posting = bigram_index.get(bg)
                if not posting:
                    continue
                if len(posting) > 32 and posting[0] < min_idx:
                    lo = 0
                    while lo < len(posting) and posting[lo] < min_idx:
                        lo += 1
                    if lo > 0:
                        del posting[:lo]
                for ci in reversed(posting):
                    if ci < min_idx:
                        break
                    cl = clusters[ci]
                    if (
                        cl["g_size"] < min_size
                        or cl["g_size"] > max_size
                        or ts - cl["last"] > win_ms
                    ):
                        continue
                    overlap[ci] = overlap.get(ci, 0) + 1
            for ci, k in overlap.items():
                cl = clusters[ci]
                sc = k / (g_size + cl["g_size"] - k)
                if sc > best_score or (sc == best_score and best is not None and ci > best["idx"]):
                    best_score = sc
                    best = cl

        if best is not None and best_score >= 0.45:
            best["items"].append(item)
            best["last"] = max(best["last"], ts)
            if int(item.get("score") or 0) > int(best["lead"].get("score") or 0):
                best["lead"] = item
        else:
            idx = len(clusters)
            node = {
                "idx": idx,
                "g_size": g_size,
                "items": [item],
                "lead": item,
                "first": ts,
                "last": ts,
            }
            clusters.append(node)
            for bg in grams:
                bigram_index.setdefault(bg, []).append(idx)

    events: list[dict[str, Any]] = []
    half_life_ms = 24 * 3600 * 1000
    six_h_ms = 6 * 3600 * 1000
    twenty_min_ms = 20 * 60 * 1000

    for cl in clusters:
        cl_items: list[dict[str, Any]] = cl["items"]
        first_by_src: dict[str, int] = {}
        for x in cl_items:
            src_base = BASE_SRC_RE.sub("", str(x.get("srcName") or x.get("src") or ""))
            x_ts = int(x.get("ts") or 0)
            if src_base not in first_by_src or x_ts < first_by_src[src_base]:
                first_by_src[src_base] = x_ts
        srcs = list(first_by_src.keys())

        def _heat_at(t0: int, times: tuple[int, ...] = tuple(first_by_src.values())) -> float:
            return sum(math.pow(0.5, (t0 - t) / half_life_ms) for t in times if t <= t0)

        heat = _heat_at(now)
        heat6 = _heat_at(now - six_h_ms)
        flag = max((int(x.get("flag") or 0) for x in cl_items), default=0)
        score = max((int(x.get("score") or 0) for x in cl_items), default=0) + min(
            6, max(0, len(srcs) - 1) * 2
        )
        seen_cats: list[str] = []
        for x in cl_items:
            for c in x.get("cats") or []:
                if c not in seen_cats:
                    seen_cats.append(c)
        notes: list[str] = []
        for x in cl_items:
            note = str(x.get("flagNote") or "").strip()
            if note and note not in notes:
                notes.append(note)

        lead = cl["lead"]
        primary_cat = next((c for c in seen_cats if c not in EXTRA_CATS), None) or (
            seen_cats[0] if seen_cats else "综合"
        )
        lead_id = str(lead.get("id") or "")
        reports = [
            {
                "src": str(x.get("srcName") or x.get("src") or ""),
                "ts": int(x.get("ts") or 0),
                "title": str(x.get("title") or ""),
                "url": safe_url(x.get("url")) or "",
            }
            for x in sorted(
                (x for x in cl_items if str(x.get("id") or "") != lead_id),
                key=lambda x: int(x.get("ts") or 0),
                reverse=True,
            )[:6]
        ]

        lead_title = str(lead.get("title") or "")
        lead_title_en = str(lead.get("titleEn") or "")
        if not lead_title_en and lead.get("lang") == "en" and _is_english_text(lead_title):
            lead_title_en = lead_title

        events.append(
            {
                "id": lead_id,
                "ts": int(cl["last"]),
                "first": int(cl["first"]),
                "title": lead_title,
                "titleEn": lead_title_en,
                "text": str(lead.get("text") or ""),
                "url": safe_url(lead.get("url")) or "",
                "src": str(lead.get("srcName") or lead.get("src") or ""),
                "datahubSource": str(lead.get("datahubSource") or ""),
                "cats": seen_cats,
                "cat": primary_cat,
                "score": score,
                "important": flag >= 2 or score >= 8,
                "flag": flag,
                "notes": notes,
                "sources": srcs,
                "n": len(cl_items),
                "heat": round(heat, 2),
                "rising": len(srcs) >= 2 and (heat - heat6) >= 1.0,
                "isNew": (now - int(cl["first"])) < twenty_min_ms,
                "reports": reports,
                "matched_holdings": [],
                "matched_watchlist": [],
                "matched_assets": [],
                "matched_asset_names": {},
                "matched_logic_themes": [],
            }
        )

    events.sort(key=lambda e: e["ts"], reverse=True)
    _annotate_events_context(
        events,
        holdings=holdings,
        watchlist=watchlist,
        logic_themes=logic_themes,
        asset_names=asset_names,
    )
    return events


def build_snapshot(
    items: list[dict[str, Any]],
    source_states: dict[str, dict[str, Any]],
    *,
    now_ms: int | None = None,
    holdings: list[dict[str, Any]] | None = None,
    watchlist: list[dict[str, Any]] | None = None,
    logic_themes: list[dict[str, Any]] | None = None,
    asset_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Project clustered events, top hot cards, 6h category trend, 24h words, digest, and stats."""
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    events = build_events(items, now_ms=now)
    holdings_stats, watchlist_stats = _annotate_events_context(
        events,
        holdings=holdings,
        watchlist=watchlist,
        logic_themes=logic_themes,
        asset_names=asset_names,
    )

    dt_now = datetime.fromtimestamp(now / 1000, tz=SHANGHAI_TZ)
    day0_dt = dt_now.replace(hour=0, minute=0, second=0, microsecond=0)
    day0_ms = int(day0_dt.timestamp() * 1000)

    cat_count = {c: 0 for c in CATS}
    for ev in events:
        for c in ev["cats"]:
            if c in cat_count:
                cat_count[c] += 1

    six_h = 6 * 3600 * 1000
    twelve_h = 12 * 3600 * 1000
    cc: dict[str, int] = {}
    pc: dict[str, int] = {}
    for ev in events:
        ts = ev["ts"]
        if now - six_h <= ts <= now + 1:
            for c in ev["cats"]:
                cc[c] = cc.get(c, 0) + 1
        elif now - twelve_h <= ts < now - six_h:
            for c in ev["cats"]:
                pc[c] = pc.get(c, 0) + 1

    trend_items: list[dict[str, Any]] = [
        {"cat": c, "n": cc.get(c, 0), "prev": pc.get(c, 0)} for c in CATS if cc.get(c, 0) > 0
    ]
    trend = sorted(trend_items, key=lambda x: int(x["n"]), reverse=True)[:12]

    kw_weights: dict[str, int] = {}
    day_window = now - 24 * 3600 * 1000
    for ev in events:
        if ev["ts"] <= day_window:
            continue
        text = ev["title"] + " " + ev["text"]
        src_weight = max(1, len(ev["sources"]))
        for word in set(HOT_KW_RE.findall(text)):
            kw_weights[word] = kw_weights.get(word, 0) + src_weight
    words = [
        {"w": w, "v": v}
        for w, v in sorted(kw_weights.items(), key=lambda pair: (-pair[1], pair[0]))[:24]
    ]

    hot_window = now - KEEP_MS
    hot = sorted(
        (ev for ev in events if ev["ts"] > hot_window),
        key=lambda ev: (-ev["heat"], -ev["score"], -ev["ts"]),
    )[:15]

    today_events = [ev for ev in events if ev["ts"] >= day0_ms]
    digest: dict[str, list[dict[str, Any]]] = {}
    for ev in sorted(
        (ev for ev in today_events if ev["important"]),
        key=lambda ev: (-ev["score"], -ev["ts"]),
    ):
        bucket = digest.setdefault(ev["cat"], [])
        if len(bucket) < 4:
            bucket.append(
                {
                    "id": ev["id"],
                    "title": ev["title"],
                    "ts": ev["ts"],
                    "sources": ev["sources"],
                    "url": ev["url"],
                }
            )
    if "综合" in digest:
        misc = digest.pop("综合")
        digest["综合"] = misc

    sources_out = []
    for spec in MEDIA_FEED_SPECS:
        st = source_states.get(spec.id) or {}
        sources_out.append(
            {
                "id": spec.id,
                "name": spec.name,
                "tier": spec.tier,
                "ok": st.get("ok"),
                "count": int(st.get("count") or 0),
                "error": str(st.get("error") or ""),
                "every": spec.every_ms,
                "datahubSource": spec.datahub_source,
                "datahubDataset": spec.datahub_dataset,
            }
        )

    return {
        "asOf": datetime.fromtimestamp(now / 1000, tz=UTC).isoformat().replace("+00:00", "Z"),
        "total": len(events),
        "raw": len(items),
        "today": len(today_events),
        "todayImportant": sum(1 for ev in today_events if ev["important"]),
        "cats": [{"cat": c, "n": cat_count[c]} for c in CATS],
        "events": events[:MAX_EVENTS_RETURNED],
        "hot": hot,
        "trend": trend,
        "words": words,
        "digest": digest,
        "holdings_stats": holdings_stats,
        "watchlist_stats": watchlist_stats,
        "sources": sources_out,
    }
