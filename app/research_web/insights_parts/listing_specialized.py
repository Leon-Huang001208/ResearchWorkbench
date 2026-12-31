"""Dedicated tab fetchers (Quant & Overseas) and shared DataHub row query helper."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from ..discovery.sources import string


async def _query_datahub_rows(
    datahub: Any,
    tool: str,
    args: dict[str, Any],
    *,
    refresh: bool = False,
    timeout: float = 12.0,
    limit: int = 24,
) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    if datahub is None or not hasattr(datahub, "query_system"):
        return []
    try:
        res = await asyncio.wait_for(
            datahub.query_system("discovery", tool, args, refresh=refresh),
            timeout=timeout,
        )
        if not isinstance(res, dict) or _m.is_quiet_hours_failure(None, res):
            return []
        if not res.get("data_success"):
            return []
        rows_raw = res.get("rows")
        if isinstance(rows_raw, list):
            return [r for r in rows_raw if isinstance(r, dict)][:limit]
        ds_id = res.get("dataset_id")
        if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
            page = datahub.rows("discovery", ds_id, 0, limit)
            items = page.get("items") if isinstance(page, dict) else None
            if isinstance(items, list):
                return [r for r in items if isinstance(r, dict)]
        sample = res.get("sample")
        if isinstance(sample, list):
            return [r for r in sample if isinstance(r, dict)][:limit]
    except Exception as exc:  # noqa: BLE001
        if not _m.is_quiet_hours_failure(exc):
            _m.log.debug(
                "research_insights_channel_query_skipped",
                tool=tool,
                error_type=type(exc).__name__,
            )
    return []


async def _fetch_quant_dedicated(
    datahub: Any,
    *,
    clean_query: str,
    clean_source: str,
    clean_sort: str,
    active_holdings: list[dict[str, str]],
    refresh: bool,
) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    paper_args: dict[str, Any] = {
        "view": "papers",
        "sort_by": clean_sort,
        "limit": 40,
    }
    if clean_query:
        paper_args["query"] = clean_query

    async def _fetch_gs_reports() -> list[dict[str, Any]]:
        schemas: list[str] = []
        flist = await _query_datahub_rows(
            datahub,
            "search_quant_factors",
            {"source": "gsdatabase", "limit": 30},
            refresh=refresh,
            timeout=10.0,
            limit=30,
        )
        for row in flist:
            sc = string(row.get("schema_name") or row.get("schema"), 64).strip()
            if sc and sc not in schemas:
                schemas.append(sc)
        if not schemas:
            schemas = ["corr_alpha_set1"]
        rep_results = await asyncio.gather(
            *[
                _query_datahub_rows(
                    datahub,
                    "search_quant_papers",
                    {"view": "gs_reports", "schema_name": sc, "limit": 12},
                    refresh=refresh,
                    timeout=10.0,
                    limit=12,
                )
                for sc in schemas[:3]
            ],
            return_exceptions=True,
        )
        merged_gs: list[dict[str, Any]] = []
        for out in rep_results:
            if isinstance(out, list):
                merged_gs.extend(out)
        docs_gs = _m._normalize_guosheng_reports(merged_gs)
        if clean_query:
            ql = clean_query.casefold()
            docs_gs = [
                d
                for d in docs_gs
                if ql
                in f"{d.get('title', '')} {d.get('source', '')} {d.get('summary', '')}".casefold()
            ]
        return docs_gs

    hy_rows, gs_docs = await asyncio.gather(
        _query_datahub_rows(
            datahub,
            "search_quant_papers",
            paper_args,
            refresh=refresh,
            timeout=14.0,
            limit=40,
        ),
        _fetch_gs_reports(),
    )
    hy_docs = _m._normalize_huayuan_papers(hy_rows)
    all_quant = [*hy_docs, *gs_docs]
    if clean_sort == "citations":
        all_quant.sort(
            key=lambda d: (d.get("pages") or 0, d.get("published_at") or ""), reverse=True
        )
    else:
        all_quant.sort(
            key=lambda d: (d.get("published_at") or "", d.get("pages") or 0), reverse=True
        )
    ch_counts: dict[str, int] = {"all": len(all_quant)}
    for ch in ("huayuan_quant", "guosheng_quant"):
        cnt = sum(1 for d in all_quant if d.get("source_channel") == ch)
        if cnt > 0:
            ch_counts[ch] = cnt
    visible = (
        [d for d in all_quant if d.get("source_channel") == clean_source]
        if clean_source != "all"
        else all_quant
    )
    _m._apply_holding_tags(visible, active_holdings)
    now_iso = datetime.now(UTC).isoformat()
    return {
        "items": visible,
        "featured": visible[:6],
        "counts": {
            "all": len(visible),
            "holding": sum(1 for d in visible if d.get("is_holding")),
            "watchlist": 0,
            "portfolio": sum(1 for d in visible if d.get("is_holding")),
            "report": 0,
            "announcement": 0,
            "transcript": 0,
            "brief": 0,
            "wechat": 0,
            "quant": len(visible),
            "overseas": 0,
            "local": 0,
        },
        "channel_counts": ch_counts,
        "query_text": clean_query,
        "active_source": clean_source,
        "sources_status": [
            {
                "id": "huayuan_quant",
                "label": "金工论文库",
                "status": "ready" if hy_docs else "empty",
                "count": len(hy_docs),
            },
            {
                "id": "guosheng_quant",
                "label": "高频因子研报",
                "status": "ready" if gs_docs else "empty",
                "count": len(gs_docs),
            },
        ],
        "knowledge_status": {"configured": False, "enabled": False},
        "watchlist_assets": [],
        "retrieved_at": now_iso,
    }


async def _fetch_overseas_dedicated(
    datahub: Any,
    *,
    clean_query: str,
    clean_source: str,
    us_target: str,
    active_holdings: list[dict[str, str]],
    refresh: bool,
) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    tasks: list[tuple[str, Any]] = []
    # 1. SEC EDGAR: fulltext search when query provided, else company submissions
    if clean_query:
        tasks.append(
            (
                "sec_ft",
                _query_datahub_rows(
                    datahub,
                    "query_external_dataset",
                    {
                        "source": "ext_sec_edgar",
                        "dataset": "fulltext_search",
                        "arguments_json": {"query": clean_query, "limit": 20},
                    },
                    refresh=refresh,
                    timeout=14.0,
                    limit=20,
                ),
            )
        )
    else:
        sec_targets: list[tuple[str, str, str]] = []
        if us_target and us_target in _m._SEC_TICKER_CIKS:
            cik, cname = _m._SEC_TICKER_CIKS[us_target]
            sec_targets.append((us_target, cname, cik))
        elif us_target:
            tasks.append(
                (
                    "sec_ft",
                    _query_datahub_rows(
                        datahub,
                        "query_external_dataset",
                        {
                            "source": "ext_sec_edgar",
                            "dataset": "fulltext_search",
                            "arguments_json": {
                                "query": us_target.removesuffix(".US"),
                                "limit": 16,
                            },
                        },
                        refresh=refresh,
                        timeout=14.0,
                        limit=16,
                    ),
                )
            )
        else:
            for tk in ("NVDA.US", "AAPL.US", "MSFT.US"):
                cik, cname = _m._SEC_TICKER_CIKS[tk]
                sec_targets.append((tk, cname, cik))
        for tk, cname, cik in sec_targets:
            tasks.append(
                (
                    f"sec_sub:{tk}:{cname}:{cik}",
                    _query_datahub_rows(
                        datahub,
                        "query_external_dataset",
                        {
                            "source": "ext_sec_edgar",
                            "dataset": "submissions",
                            "arguments_json": {"asset": cik, "limit": 12},
                        },
                        refresh=refresh,
                        timeout=14.0,
                        limit=2,
                    ),
                )
            )

    # 2. Federal Reserve & ECB official RSS feeds
    if not us_target:
        for feed_key in ("fed_press_monetary", "fed_speeches", "ecb_press"):
            tasks.append(
                (
                    f"cb:{feed_key}",
                    _query_datahub_rows(
                        datahub,
                        "query_external_dataset",
                        {
                            "source": "ext_fed_text",
                            "dataset": feed_key,
                            "arguments_json": {"limit": 12},
                        },
                        refresh=refresh,
                        timeout=12.0,
                        limit=12,
                    ),
                )
            )

    raw_results = await asyncio.gather(*(c for _, c in tasks), return_exceptions=True)
    sec_docs: list[dict[str, Any]] = []
    cb_docs: list[dict[str, Any]] = []
    for (tag, _), rows in zip(tasks, raw_results, strict=False):
        if not isinstance(rows, list) or not rows:
            continue
        if tag == "sec_ft":
            sec_docs.extend(_m._normalize_sec_edgar_fulltext(rows))
        elif tag.startswith("sec_sub:"):
            _, tk, cname, cik = tag.split(":", 3)
            sec_docs.extend(
                _m._normalize_sec_edgar_submissions(rows, ticker=tk, company_name=cname, cik=cik)
            )
        elif tag.startswith("cb:"):
            fkey = tag.split(":", 1)[1]
            parsed = _m._normalize_fed_ecb_rss(rows, feed_key=fkey)
            if clean_query:
                ql = clean_query.casefold()
                parsed = [
                    d
                    for d in parsed
                    if ql in f"{d.get('title', '')} {d.get('summary', '')}".casefold()
                ]
            cb_docs.extend(parsed)

    all_overseas = [*sec_docs, *cb_docs]
    all_overseas.sort(key=lambda d: d.get("published_at") or "", reverse=True)
    ch_counts: dict[str, int] = {"all": len(all_overseas)}
    for ch in ("sec_edgar", "fed_ecb"):
        cnt = sum(1 for d in all_overseas if d.get("source_channel") == ch)
        if cnt > 0:
            ch_counts[ch] = cnt
    visible = (
        [d for d in all_overseas if d.get("source_channel") == clean_source]
        if clean_source != "all"
        else all_overseas
    )
    _m._apply_holding_tags(visible, active_holdings)
    now_iso = datetime.now(UTC).isoformat()
    return {
        "items": visible,
        "featured": visible[:6],
        "counts": {
            "all": len(visible),
            "holding": sum(1 for d in visible if d.get("is_holding")),
            "watchlist": 0,
            "portfolio": sum(1 for d in visible if d.get("is_holding")),
            "report": 0,
            "announcement": 0,
            "transcript": 0,
            "brief": 0,
            "wechat": 0,
            "quant": 0,
            "overseas": len(visible),
            "local": 0,
        },
        "channel_counts": ch_counts,
        "query_text": clean_query,
        "active_source": clean_source,
        "sources_status": [
            {
                "id": "sec_edgar",
                "label": "SEC EDGAR",
                "status": "ready" if sec_docs else "empty",
                "count": len(sec_docs),
            },
            {
                "id": "fed_ecb",
                "label": "美联储/欧央行",
                "status": "ready" if cb_docs else "empty",
                "count": len(cb_docs),
            },
        ],
        "knowledge_status": {"configured": False, "enabled": False},
        "watchlist_assets": [],
        "retrieved_at": now_iso,
    }
