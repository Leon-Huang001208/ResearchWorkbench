"""Local snapshot/dossier collectors, watchlist extractor, and response assembly."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from ..discovery.sources import stamp, string


def _latest_disk_reports_payload(datahub: Any) -> dict[str, Any] | None:
    import app.research_web.research_insights as _m

    snapshots = getattr(datahub, "snapshots", None)
    if snapshots is None or not hasattr(snapshots, "ids"):
        return None
    best_ts = ""
    best_payload: dict[str, Any] | None = None
    for scope in ("discovery", "intel"):
        try:
            sids = list(snapshots.ids(scope))
        except Exception as exc:  # noqa: BLE001
            _m.log.debug(
                "research_insights_snapshot_scope_skipped",
                scope=scope,
                error_type=type(exc).__name__,
            )
            continue
        for did in sids:
            try:
                manifest = json.loads(snapshots.read(scope, did, "manifest.json"))
            except Exception as exc:  # noqa: BLE001
                _m.log.debug(
                    "research_insights_snapshot_manifest_skipped",
                    scope=scope,
                    error_type=type(exc).__name__,
                )
                continue
            if not isinstance(manifest, dict):
                continue
            params = (manifest.get("query") or {}).get("parameters") or {}
            if params.get("feed") != "reports":
                continue
            if manifest.get("status") not in {"complete", "snapshot", "partial"}:
                continue
            ts = str(manifest.get("retrieved_at") or "")
            if ts <= best_ts:
                continue
            payload = (manifest.get("provider_metadata") or {}).get("payload")
            if payload is None:
                try:
                    raw = json.loads(snapshots.read(scope, did, "rows.json"))
                    payload = raw[0] if isinstance(raw, list) and len(raw) == 1 else raw
                except Exception:  # noqa: BLE001
                    payload = None
            if isinstance(payload, dict) and isinstance(payload.get("items"), list):
                best_ts = ts
                best_payload = payload
    return best_payload


def _collect_local_docs(research: Any) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    dossier_svc = getattr(research, "dossiers", None)
    if dossier_svc is not None and hasattr(dossier_svc, "list"):
        try:
            listed = dossier_svc.list(limit=20)
            rows = listed.get("items") if isinstance(listed, dict) else listed
            for row in (rows or [])[:20]:
                if not isinstance(row, dict) or row.get("archived"):
                    continue
                did = string(row.get("id"), 120)
                if not did or did in seen_ids:
                    continue
                seen_ids.add(did)
                subject = row.get("subject")
                if not isinstance(subject, dict):
                    subject = {}
                title = (
                    string(row.get("title"), 200)
                    or string(subject.get("label"), 120)
                    or "本地研究档案"
                )
                rev = row.get("revision")
                docs.append(
                    {
                        "id": f"loc:dossier:{did}",
                        "doc_type": "本地知识库",
                        "tab_key": "local",
                        "source_channel": "local",
                        "source_label": _m._CHANNEL_LABELS["local"],
                        "title": f"【研究档案】{title}",
                        "source": f"本地档案 · rev.{rev}" if rev else "本地研究档案",
                        "stock_code": (
                            string(subject.get("key"), 40).upper()
                            if subject.get("kind") in {"stock", "company", "index", "fund"}
                            else ""
                        ),
                        "stock_name": string(subject.get("label"), 60),
                        "published_at": stamp(row.get("updated_at") or row.get("created_at")),
                        "pages": int(rev) if isinstance(rev, int) and rev > 0 else 1,
                        "is_deep": True,
                        "is_watchlist": False,
                        "status_label": "本地沉淀",
                        "summary": f"本地研究档案：{title}。点击右侧可阅读结构化观点、风险与证据记录。",
                        "url": None,
                        "detail_kind": "local_dossier",
                        "detail_id": did,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            _m.log.warning("research_insights_dossiers_list_failed", error_type=type(exc).__name__)

    store = getattr(research, "store", None)
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return docs

    dossiers = data.get("dossiers")
    if isinstance(dossiers, dict):
        for did, row in list(dossiers.items())[:20]:
            if str(did) in seen_ids or not isinstance(row, dict) or row.get("archived"):
                continue
            seen_ids.add(str(did))
            subject = row.get("subject")
            if not isinstance(subject, dict):
                subject = {}
            records = row.get("records")
            if not isinstance(records, list):
                records = []
            title = (
                string(row.get("title"), 200) or string(subject.get("label"), 120) or "本地研究档案"
            )
            first_body = ""
            if records and isinstance(records[0], dict):
                first_body = string(records[0].get("body") or records[0].get("title"), 300)
            docs.append(
                {
                    "id": f"loc:dossier:{did}",
                    "doc_type": "本地知识库",
                    "tab_key": "local",
                    "source_channel": "local",
                    "source_label": _m._CHANNEL_LABELS["local"],
                    "title": f"【研究档案】{title}",
                    "source": f"本地档案 · {len(records)} 条记录",
                    "stock_code": (
                        string(subject.get("key"), 40).upper()
                        if subject.get("kind") in {"stock", "company", "index", "fund"}
                        else ""
                    ),
                    "stock_name": string(subject.get("label"), 60),
                    "published_at": stamp(row.get("updated_at") or row.get("created_at")),
                    "pages": len(records) or 1,
                    "is_deep": len(records) >= 2,
                    "is_watchlist": False,
                    "status_label": "本地沉淀",
                    "summary": first_body
                    or f"本地研究档案，包含 {len(records)} 条结构化观点/风险/催化剂记录。",
                    "url": None,
                    "detail_kind": "local_dossier",
                    "detail_id": str(did),
                }
            )
    return docs


def _watchlist_assets(store: Any) -> list[tuple[str, str]]:
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return []
    watchlists = data.get("watchlists")
    items_iter = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else (watchlists if isinstance(watchlists, list) else [])
    )
    seen: dict[str, str] = {}
    for wl in items_iter:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            code = string(entry.get("asset") or entry.get("code"), 32).strip().upper()
            name = string(entry.get("name"), 60).strip()
            if code and code not in seen:
                seen[code] = name
    return list(seen.items())


def build_research_docs_response(
    *,
    reports: list[dict[str, Any]],
    announcements: list[dict[str, Any]],
    transcripts: list[dict[str, Any]],
    local_docs: list[dict[str, Any]],
    watchlist_pairs: list[tuple[str, str]],
    sources_status: list[dict[str, Any]],
    knowledge_status: dict[str, Any],
    briefs: list[dict[str, Any]] | None = None,
    wechat: list[dict[str, Any]] | None = None,
    holdings: list[dict[str, str]] | None = None,
    active_tab: str = "all",
    query_text: str = "",
    active_source: str = "all",
    retrieved_at: str | None = None,
) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    now_iso = retrieved_at or datetime.now(UTC).isoformat()
    wl_codes = {_m.normalize_lookup_asset(code) or code.upper() for code, _ in watchlist_pairs}
    wl_names = {
        name.casefold()
        for _, name in watchlist_pairs
        if len(name) >= 2 and not _m._is_blocked_short_name(name)
    }

    raw_docs = [
        *announcements,
        *reports,
        *transcripts,
        *(briefs or []),
        *(wechat or []),
        *local_docs,
    ]

    # Cross-source deduplication: prefer items with PDF / richer summary / ZhiQiu or GJResearch full text
    def _richness_score(doc: dict[str, Any]) -> tuple[int, int, int]:
        return (
            1 if doc.get("has_pdf") else 0,
            1 if doc.get("source_channel") in {"zhiqiu", "gjresearch", "eastmoney"} else 0,
            len(string(doc.get("summary"), 500)),
        )

    dedup_map: dict[str, dict[str, Any]] = {}
    for doc in raw_docs:
        if not doc.get("source_channel"):
            doc["source_channel"] = "local" if doc.get("tab_key") == "local" else "golddata"
        if not doc.get("source_label"):
            doc["source_label"] = _m._CHANNEL_LABELS.get(str(doc["source_channel"]), "研究源")
        key = _m._dedup_title_key(doc)
        prev = dedup_map.get(key)
        if prev is None or _richness_score(doc) > _richness_score(prev):
            dedup_map[key] = doc

    all_docs = list(dedup_map.values())
    _m._apply_holding_tags(all_docs, holdings)
    for doc in all_docs:
        if not doc.get("is_watchlist"):
            raw_code = string(doc.get("stock_code"), 40).upper()
            code = _m.normalize_lookup_asset(raw_code) or raw_code
            text = f"{doc.get('title', '')} {doc.get('summary', '')}".casefold()
            if (code and code in wl_codes) or any(nm in text for nm in wl_names):
                doc["is_watchlist"] = True

    def _is_low_signal(doc: dict[str, Any]) -> bool:
        title_clean = string(doc.get("title"), 80).strip().lower()
        return (
            doc.get("detail_kind") == "golddata_report"
            and not string(doc.get("summary"), 40).strip()
            and title_clean in _m._LOW_SIGNAL_REPORT_TITLES
        )

    def _parse_shanghai_date(raw_ts: Any) -> datetime | None:
        text = string(raw_ts, 40).strip()
        if not text:
            return None
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            try:
                return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=_m._SHANGHAI_TZ)
            except ValueError:
                return None
        try:
            iso = text[:-1] + "+00:00" if text.endswith("Z") else text
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_m._SHANGHAI_TZ)
            return dt.astimezone(_m._SHANGHAI_TZ)
        except ValueError:
            if len(text) >= 10:
                try:
                    return datetime.strptime(text[:10], "%Y-%m-%d").replace(tzinfo=_m._SHANGHAI_TZ)
                except ValueError:
                    return None
            return None

    now_sh_dt = _parse_shanghai_date(now_iso) or datetime.now(_m._SHANGHAI_TZ)
    now_sh_date = now_sh_dt.date()

    def _doc_day_key(doc: dict[str, Any]) -> str:
        dt = _parse_shanghai_date(doc.get("published_at"))
        return dt.date().isoformat() if dt is not None else ""

    def _freshness_tier(doc: dict[str, Any]) -> int:
        dt = _parse_shanghai_date(doc.get("published_at"))
        if dt is None:
            return 0
        age_days = max(0, (now_sh_date - dt.date()).days)
        if age_days <= 14:
            return 2
        if age_days <= 30:
            return 1
        return 0

    def _primary_doc_tier(doc: dict[str, Any]) -> int:
        return (
            1
            if doc.get("tab_key") in {"report", "transcript", "announcement", "quant", "overseas"}
            else 0
        )

    clean_tab = string(active_tab, 32).strip().lower() or "all"
    if clean_tab in {"watchlist", "portfolio"}:
        all_docs.sort(
            key=lambda d: (
                0 if _is_low_signal(d) else 1,
                1 if d.get("is_holding") else 0,
                _doc_day_key(d),
                1 if d.get("is_watchlist") else 0,
                _primary_doc_tier(d),
                string(d.get("published_at"), 32),
            ),
            reverse=True,
        )
    else:
        all_docs.sort(
            key=lambda d: (
                0 if _is_low_signal(d) else 1,
                _doc_day_key(d),
                1 if d.get("is_holding") else 0,
                1 if d.get("is_watchlist") else 0,
                _primary_doc_tier(d),
                string(d.get("published_at"), 32),
            ),
            reverse=True,
        )

    channel_counts: dict[str, int] = {"all": len(all_docs)}
    for ch in _m._CHANNEL_LABELS:
        cnt = sum(1 for d in all_docs if d.get("source_channel") == ch)
        if cnt > 0:
            channel_counts[ch] = cnt

    clean_source = string(active_source, 32).strip().lower() or "all"
    visible_docs = (
        [d for d in all_docs if d.get("source_channel") == clean_source]
        if clean_source != "all"
        else all_docs
    )

    featured_candidates = sorted(
        visible_docs,
        key=lambda d: (
            0 if _is_low_signal(d) else 1,
            _freshness_tier(d),
            1 if d.get("is_holding") else 0,
            1 if d.get("is_watchlist") else 0,
            1 if d.get("is_deep") else 0,
            _doc_day_key(d),
            _primary_doc_tier(d),
            string(d.get("published_at"), 32),
        ),
        reverse=True,
    )
    featured: list[dict[str, Any]] = []
    stock_counts: dict[str, int] = {}
    ann_count = 0
    for doc in featured_candidates:
        if len(featured) >= 6:
            break
        raw_code = string(doc.get("stock_code"), 40).strip().upper()
        norm_code = _m.normalize_lookup_asset(raw_code) or raw_code
        if norm_code and stock_counts.get(norm_code, 0) >= 2:
            continue
        is_ann = doc.get("tab_key") == "announcement"
        if is_ann and ann_count >= 2:
            continue
        featured.append(doc)
        if norm_code:
            stock_counts[norm_code] = stock_counts.get(norm_code, 0) + 1
        if is_ann:
            ann_count += 1

    counts = {
        "all": len(visible_docs),
        "holding": sum(1 for d in visible_docs if d.get("is_holding")),
        "watchlist": sum(1 for d in visible_docs if d.get("is_watchlist")),
        "portfolio": sum(1 for d in visible_docs if d.get("is_holding") or d.get("is_watchlist")),
        "report": sum(1 for d in visible_docs if d.get("tab_key") == "report"),
        "announcement": sum(1 for d in visible_docs if d.get("tab_key") == "announcement"),
        "transcript": sum(1 for d in visible_docs if d.get("tab_key") == "transcript"),
        "brief": sum(1 for d in visible_docs if d.get("tab_key") == "brief"),
        "wechat": sum(1 for d in visible_docs if d.get("tab_key") == "wechat"),
        "quant": sum(1 for d in visible_docs if d.get("tab_key") == "quant"),
        "overseas": sum(1 for d in visible_docs if d.get("tab_key") == "overseas"),
        "local": sum(1 for d in visible_docs if d.get("tab_key") == "local"),
    }

    return {
        "items": visible_docs,
        "featured": featured,
        "counts": counts,
        "channel_counts": channel_counts,
        "query_text": query_text,
        "active_source": clean_source,
        "sources_status": sources_status,
        "knowledge_status": knowledge_status,
        "holding_assets": [
            {"asset": h["symbol"], "name": h["name"]}
            for h in (holdings or [])[:12]
            if isinstance(h, dict) and h.get("symbol")
        ],
        "watchlist_assets": [{"asset": code, "name": name} for code, name in watchlist_pairs[:12]],
        "retrieved_at": now_iso,
    }
