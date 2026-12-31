"""Payload normalizers for Zhiqiu reports, articles, graphs, expectations, and meetings."""

from __future__ import annotations

from typing import Any

from ..providers import ProviderError
from .helpers import (
    _dict_or,
    _extract_authors,
    _extract_entity_stock,
    _extract_entity_tags,
    _extract_stock_field,
    _format_timestamp,
    _html_to_paragraphs,
    _list_or_empty,
    _optional_float,
    _optional_int,
    _strip_html,
    _strip_think_tags,
)


def _normalize_report_rows(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    container = payload.get("reports") if isinstance(payload.get("reports"), dict) else payload
    raw_rows = container.get("reports") if isinstance(container, dict) else []
    attach_map = container.get("reportAttachMap") if isinstance(container, dict) else {}
    if not isinstance(raw_rows, list):
        raise ProviderError("vendor_schema_invalid")
    if not isinstance(attach_map, dict):
        attach_map = {}

    rows: list[dict[str, Any]] = []
    for item in raw_rows[:limit]:
        if not isinstance(item, dict):
            continue
        doc_id = str(item.get("id") or item.get("objId") or item.get("OBJID") or "").strip()
        attachments = attach_map.get(doc_id) if doc_id else None
        primary_attach = (
            attachments[0]
            if isinstance(attachments, list) and attachments and isinstance(attachments[0], dict)
            else {}
        )
        attach_obj_id = str(
            primary_attach.get("OBJID")
            or primary_attach.get("objId")
            or primary_attach.get("id")
            or item.get("attid")
            or item.get("attId")
            or item.get("ATTID")
            or ""
        ).strip()
        org = _strip_html(
            item.get("brokerName")
            or item.get("organName")
            or item.get("orgName")
            or item.get("sourceName")
            or item.get("organ")
            or ""
        )
        stock_code, stock_name = _extract_stock_field(item)
        rating_raw = str(item.get("investrank") or "").strip()
        rating = rating_raw if rating_raw and rating_raw != "0" else None
        rows.append(
            {
                "doc_id": doc_id,
                "attach_obj_id": attach_obj_id or None,
                "title": _strip_html(item.get("title") or primary_attach.get("NAME") or ""),
                "authors": _extract_authors(item),
                "org": org or None,
                "industry": _strip_html(item.get("industry")) or None,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "rating": rating,
                "target_price": _optional_float(item.get("targetprice")),
                "doc_category": _strip_html(
                    item.get("docTypeName") or item.get("docColumnDesc") or ""
                )
                or None,
                "published_at": _format_timestamp(
                    item.get("createat")
                    or item.get("publishDate")
                    or item.get("pubDate")
                    or item.get("createDate")
                    or primary_attach.get("CREATETIMESTAMP")
                ),
                "doc_type": "report",
                "pages": _optional_int(
                    primary_attach.get("PAGENUM") or item.get("pageNum") or item.get("pages")
                ),
                "size_bytes": _optional_int(
                    primary_attach.get("CONTENTSIZE") or item.get("contentSize")
                ),
                "pdf_filename": _strip_html(primary_attach.get("NAME")) or None,
                "has_pdf": bool(attach_obj_id),
                "summary": _strip_html(
                    item.get("summary")
                    or item.get("hit")
                    or item.get("text")
                    or item.get("content")
                    or item.get("abstract")
                    or ""
                )[:600]
                or None,
            }
        )
    return rows


def _normalize_article_rows(
    payload: dict[str, Any], limit: int, *, doc_type: str
) -> list[dict[str, Any]]:
    raw_rows: Any = None
    if isinstance(payload.get("reports"), dict):
        raw_rows = payload["reports"].get("reports")
    else:
        for key in ("reports", "ggList", "investorList", "confList", "data", "list"):
            val = payload.get(key)
            if isinstance(val, list):
                raw_rows = val
                break
            if isinstance(val, dict) and isinstance(val.get("list"), list):
                raw_rows = val["list"]
                break
    if not isinstance(raw_rows, list):
        raise ProviderError("vendor_schema_invalid")
    rows: list[dict[str, Any]] = []
    for item in raw_rows[:limit]:
        if not isinstance(item, dict):
            continue
        doc_id = str(item.get("id") or item.get("objId") or item.get("OBJID") or "").strip()
        org = _strip_html(
            item.get("openName")
            or item.get("brokerName")
            or item.get("wxName")
            or item.get("organName")
            or item.get("orgName")
            or item.get("sourceName")
            or ""
        )
        authors = _extract_authors(item) or (_strip_html(item.get("openName")) or None)
        stock_code, stock_name = _extract_stock_field(item)
        if not stock_code:
            ent_code, ent_name = _extract_entity_stock(item)
            if ent_code:
                stock_code = ent_code
                if not stock_name and ent_name:
                    stock_name = ent_name
        att_id = str(item.get("attid") or item.get("attId") or item.get("ATTID") or "").strip()
        url = str(item.get("url") or "").strip() or None
        if not url and doc_type == "investor" and att_id and doc_id:
            url = (
                f"https://www.kanzhiqiu.com/imageserver/invrela/view.htm?id={att_id}&objid={doc_id}"
            )
        row: dict[str, Any] = {
            "doc_id": doc_id,
            "title": _strip_html(
                item.get("title") or item.get("original_title") or item.get("question") or ""
            ),
            "authors": authors,
            "org": org or None,
            "industry": _strip_html(item.get("industry") or item.get("cj_industry")) or None,
            "stock_code": stock_code,
            "stock_name": stock_name,
            "url": url,
            "published_at": _format_timestamp(
                item.get("createat")
                or item.get("dtime")
                or item.get("publishDate")
                or item.get("pubDate")
                or item.get("createDate")
                or item.get("meetingTime")
                or item.get("sharingTime")
                or item.get("time")
            ),
            "doc_type": doc_type,
            "summary": _strip_html(
                item.get("summary")
                or item.get("hit")
                or item.get("text")
                or item.get("content")
                or ""
            )[:800]
            or None,
        }
        if att_id:
            row["attach_obj_id"] = att_id
        if item.get("feel") not in (None, ""):
            row["sentiment"] = str(item.get("feel"))
        broker = _strip_html(item.get("brokerName") or "")
        if broker:
            row["broker"] = broker
        source_tag = _strip_html(
            item.get("remark") or item.get("docColumnDesc") or item.get("sub_type") or ""
        )
        if source_tag:
            row["source_tag"] = source_tag
        tags = _extract_entity_tags(item, stock_name=stock_name)
        if tags:
            row["tags"] = tags
        rows.append(row)
    return rows


def _normalize_report_detail(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    doc = _dict_or(payload.get("doc"))
    report = _dict_or(payload.get("report"))
    attachments_raw = _list_or_empty(payload.get("attachments"))
    analysts_raw = _list_or_empty(payload.get("analysts"))
    attachments = [
        {
            "attach_obj_id": str(a.get("OBJID") or a.get("objId") or a.get("id") or ""),
            "filename": _strip_html(a.get("NAME") or ""),
            "file_type": str(a.get("FILETYPE") or "").lower() or None,
            "pages": _optional_int(a.get("PAGENUM")),
            "size_bytes": _optional_int(a.get("CONTENTSIZE")),
            "created_at": _format_timestamp(a.get("CREATETIMESTAMP")),
        }
        for a in attachments_raw
        if isinstance(a, dict)
    ]
    analysts = [
        {
            "analyst_id": str(a.get("id") or a.get("ID") or ""),
            "name": _strip_html(a.get("name") or ""),
            "broker": _strip_html(a.get("brokerName") or "") or None,
            "industry": _strip_html(a.get("industryName") or a.get("area") or "") or None,
            "certificate": str(a.get("certificateNumber") or "").strip() or None,
            "covered_stocks": _optional_int(a.get("stkcount")),
            "total_reports": _optional_int(a.get("total")),
        }
        for a in analysts_raw
        if isinstance(a, dict)
    ]
    return {
        "doc_id": str(doc.get("OBJID") or doc.get("id") or report.get("OBJID") or doc_id),
        "title": _strip_html(
            doc.get("TITLE")
            or doc.get("title")
            or report.get("TITLE")
            or doc.get("ORIGINALTITLE")
            or ""
        )
        or None,
        "original_title": _strip_html(doc.get("ORIGINALTITLE") or "") or None,
        "authors": _strip_html(doc.get("ORIGINALAUTHOR") or "") or None,
        "org": _strip_html(
            doc.get("BROKERNAME") or doc.get("brokerName") or report.get("BROKERNAME") or ""
        )
        or None,
        "stock_code": _strip_html(doc.get("STKCODE") or report.get("STKCODE") or "") or None,
        "stock_name": _strip_html(doc.get("STKNAME") or report.get("STKNAME") or "") or None,
        "industry": _strip_html(doc.get("industryName") or report.get("DOCCOLUMNDESC") or "")
        or None,
        "rating": _strip_html(
            doc.get("INVESTRANKORIGIN") or doc.get("investrank") or report.get("INVESTRANK") or ""
        )
        or None,
        "published_at": _format_timestamp(
            doc.get("SHOWTIME")
            or doc.get("WRITETIME")
            or doc.get("DOCTIME")
            or doc.get("createat")
            or doc.get("publishDate")
            or report.get("DOCTIME")
        ),
        "has_read_right": bool(payload.get("hasReadRight")),
        "has_download_right": bool(payload.get("hasDownloadRight")),
        "attach_obj_id": attachments[0]["attach_obj_id"] if attachments else None,
        "attachments": attachments,
        "analysts": analysts,
        "summary": _strip_html(
            doc.get("SUMMARY") or doc.get("summary") or report.get("SUMMARY") or ""
        )[:1200]
        or None,
        "doc_type": "report_detail",
    }


def _normalize_stock_expectation(stkcode: str, payload: dict[str, Any]) -> dict[str, Any]:
    cover = _dict_or(payload.get("cover"))
    recomm = _dict_or(payload.get("recomm"))
    target_rate = recomm.get("TARGETPRICE_RATE")
    stock = _dict_or(payload.get("stock"))
    base_quote = _dict_or(stock.get("baseQuote"))
    eps_by_year = {
        k[4:]: _optional_float(v)
        for k, v in cover.items()
        if isinstance(k, str)
        and k.startswith("EPS_")
        and k[4:].isdigit()
        and _optional_float(v) is not None
    }
    profit_by_year = {
        k[7:]: _optional_float(v)
        for k, v in cover.items()
        if isinstance(k, str)
        and k.startswith("PROFIT_")
        and k[7:].isdigit()
        and _optional_float(v) is not None
    }
    return {
        "stock_code": str(recomm.get("STKCODE") or base_quote.get("stkCode") or stkcode),
        "stock_name": _strip_html(stock.get("name") or "") or None,
        "market": str(stock.get("market") or "").lower() or None,
        "price": _optional_float(base_quote.get("price") or cover.get("PRICE")),
        "target_price": _optional_float(recomm.get("TARGETPRICE")),
        "target_upside_pct": (
            round(float(target_rate) * 100.0, 2) if isinstance(target_rate, (int, float)) else None
        ),
        "rating_score": _optional_float(recomm.get("RECOMMVALUE")),
        "rating_code": _optional_int(recomm.get("RECOMMFORECAST")),
        "calc_date": str(recomm.get("CALCDATE") or "") or None,
        "eps_consensus": eps_by_year,
        "profit_consensus": profit_by_year,
        "base_quote": {
            "open": _optional_float(base_quote.get("priceOpen")),
            "high": _optional_float(base_quote.get("priceHigh")),
            "low": _optional_float(base_quote.get("priceLow")),
            "prev_close": _optional_float(base_quote.get("priceLast")),
            "avg_price": _optional_float(base_quote.get("avgPrice")),
        },
        "doc_type": "expect",
    }


def _normalize_stock_graph(stock_name: str, payload: dict[str, Any], limit: int) -> dict[str, Any]:
    nodes_raw = _list_or_empty(payload.get("nodes"))
    rels_raw = _list_or_empty(payload.get("relationships"))
    node_by_id: dict[str, dict[str, Any]] = {}
    for n in nodes_raw:
        if isinstance(n, dict) and n.get("id") is not None:
            node_by_id[str(n["id"])] = n

    grouped: dict[str, list[dict[str, Any]]] = {
        "SUPPLIER": [],
        "CUSTOMER": [],
        "COMPETITOR": [],
        "PARTNER": [],
        "OTHER": [],
    }
    seen_keys: set[tuple[str, str, str]] = set()
    for rel in rels_raw:
        if not isinstance(rel, dict):
            continue
        rel_type = str(rel.get("type") or "OTHER").upper()
        bucket = rel_type if rel_type in grouped else "OTHER"
        target_node = node_by_id.get(str(rel.get("target") or ""), {})
        props = _dict_or(rel.get("properties"))
        name = _strip_html(
            target_node.get("name") or props.get("companyName") or target_node.get("allName") or ""
        )
        if not name or name == stock_name:
            src_node = node_by_id.get(str(rel.get("source") or ""), {})
            alt_name = _strip_html(src_node.get("name") or "")
            if alt_name and alt_name != stock_name:
                target_node = src_node
                name = alt_name
        if not name:
            continue
        desc = _strip_html(rel.get("description") or props.get("description") or "") or None
        dedup_key = (bucket, name, desc or "")
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        grouped[bucket].append(
            {
                "name": name,
                "full_name": _strip_html(target_node.get("allName") or "") or None,
                "stock_code": _strip_html(target_node.get("value") or "") or None,
                "relation_type": rel_type,
                "description": desc,
            }
        )

    cap = max(limit, 10)
    return {
        "stock_name": stock_name,
        "nodes_count": len(nodes_raw),
        "relationships_count": len(rels_raw),
        "suppliers": grouped["SUPPLIER"][:cap],
        "customers": grouped["CUSTOMER"][:cap],
        "competitors": grouped["COMPETITOR"][:cap],
        "partners": grouped["PARTNER"][:cap],
        "other_relations": grouped["OTHER"][:cap],
        "doc_type": "graph",
    }


def _normalize_product_stocks(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    stocks = _list_or_empty(payload.get("STOCKS"))
    rows: list[dict[str, Any]] = []
    for item in stocks[:limit]:
        if not isinstance(item, dict):
            continue
        quote = _dict_or(item.get("quote"))
        rows.append(
            {
                "stock_code": str(item.get("id") or item.get("key") or "").strip(),
                "stock_name": _strip_html(item.get("name") or item.get("dispName") or ""),
                "market": str(item.get("market") or "").lower() or None,
                "report_count": _optional_int(item.get("total")),
                "last_doc_date": _format_timestamp(item.get("lastDocDate")),
                "price": _optional_float(quote.get("price")),
                "doc_type": "product_stocks",
            }
        )
    return rows


def _normalize_hot_products(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    items = _list_or_empty(payload.get("searchs"))
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "rank": _optional_int(item.get("RANK")),
                "pre_rank": _optional_int(item.get("PRE_RANK")),
                "product_id": str(item.get("PRODUCT_ID") or item.get("ID") or ""),
                "product_name": _strip_html(
                    item.get("PRODUCTNAME") or item.get("SEARCHTEXT") or ""
                ),
                "search_count": _optional_int(item.get("SEARCH_COUNT") or item.get("COUNT")),
                "pre_search_count": _optional_int(item.get("PRE_SEARCH_COUNT")),
                "calc_date": str(item.get("CALCDATE") or "") or None,
                "doc_type": "hot_products",
            }
        )
    return rows


def _normalize_charts(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    items = _list_or_empty(payload.get("data"))
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        pic = str(item.get("pic") or "").strip()
        src_doc_id = str(item.get("docid") or item.get("docId") or "").strip()
        rows.append(
            {
                "chart_id": str(item.get("id") or "").strip(),
                "pic_id": pic or None,
                "image_url": (
                    f"https://www.kanzhiqiu.com/newsadapter/uploader/download.htm"
                    f"?loadType=chartpicture&id={pic}&docId={src_doc_id}"
                    if pic
                    else None
                ),
                "excel_url": (
                    f"https://www.kanzhiqiu.com/chart/downloadExcel.htm?id={pic}" if pic else None
                ),
                "title": _strip_html(item.get("title") or item.get("zb_title") or ""),
                "org": _strip_html(item.get("brokerName") or item.get("organName") or "") or None,
                "authors": _extract_authors(item),
                "doc_category": _strip_html(
                    item.get("docTypeName") or item.get("docColumnDesc") or ""
                )
                or None,
                "published_at": _format_timestamp(item.get("createat") or item.get("publishDate")),
                "source_doc_id": src_doc_id or None,
                "doc_type": "chart",
            }
        )
    return rows


def _normalize_morning_reports(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    data = _dict_or(payload.get("data"), payload)
    items = _list_or_empty(data.get("reports"))
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "doc_id": str(item.get("ID") or item.get("id") or ""),
                "title": _strip_html(item.get("TITLE") or item.get("title") or ""),
                "published_at": _format_timestamp(item.get("DOCTIME") or item.get("CREATETIME")),
                "txt_url": str(item.get("TXTURL") or "").strip() or None,
                "audio_url": str(item.get("AUDIOURL") or item.get("MP3URL") or "").strip() or None,
                "doc_type": "morning",
            }
        )
    return rows


def _normalize_concept_daily(
    payload: dict[str, Any], limit: int, *, single: bool = False
) -> list[dict[str, Any]]:
    data = payload.get("data")
    items = (
        [data] if single and isinstance(data, dict) else (data if isinstance(data, list) else [])
    )
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        answer_clean = _strip_think_tags(item.get("answer") or "")
        rows.append(
            {
                "doc_id": str(item.get("id") or ""),
                "question": _strip_html(item.get("question") or ""),
                "outline": str(item.get("outline") or "").strip() or None,
                "published_at": _format_timestamp(item.get("createTime") or item.get("askTime")),
                "content": answer_clean if single else (answer_clean[:1200] or None),
                "doc_type": "concept_daily_detail" if single else "concept_daily",
            }
        )
    return rows


def _normalize_analyst_bundle(
    analyst_id: str,
    stocks_payload: dict[str, Any] | None,
    reports_payload: dict[str, Any] | None,
    limit: int,
) -> dict[str, Any]:
    analyst_raw = (
        _dict_or(stocks_payload.get("analyst")) if isinstance(stocks_payload, dict) else {}
    )
    stocks_list_raw: list[Any] = []
    if isinstance(stocks_payload, dict):
        pojo = stocks_payload.get("coverStocksPojo")
        if isinstance(pojo, dict) and isinstance(pojo.get("covers"), list):
            stocks_list_raw = pojo["covers"]
        if not stocks_list_raw:
            for key in ("coverStocks", "stocks", "list", "rows"):
                val = stocks_payload.get(key)
                if isinstance(val, list):
                    stocks_list_raw = val
                    break
        if not stocks_list_raw and isinstance(stocks_payload.get("pagedresult"), dict):
            pr = stocks_payload["pagedresult"]
            for key in ("resultList", "list", "rows", "stocks"):
                if isinstance(pr.get(key), list):
                    stocks_list_raw = pr[key]
                    break

    covered_stocks = []
    for st in stocks_list_raw[:limit]:
        if not isinstance(st, dict):
            continue
        eps_map = {
            k: _optional_float(v)
            for k, v in st.items()
            if isinstance(k, str)
            and k.startswith("EPS_")
            and k[4:].isdigit()
            and _optional_float(v) is not None
        }
        pe_map = {
            k: _optional_float(v)
            for k, v in st.items()
            if isinstance(k, str)
            and k.startswith("PE_")
            and k[3:].isdigit()
            and _optional_float(v) is not None
        }
        covered_stocks.append(
            {
                "stock_code": str(st.get("STKCODE") or st.get("stkcode") or "").strip(),
                "stock_name": _strip_html(st.get("STKNAME") or st.get("stkname") or ""),
                "rating": _strip_html(
                    st.get("INVESTRANKORIGIN") or st.get("INVESTRANK") or st.get("investrank") or ""
                )
                or None,
                "latest_doc_id": str(st.get("DOCID") or "").strip() or None,
                "latest_title": _strip_html(st.get("TITLE") or "") or None,
                "eps": eps_map,
                "pe": pe_map,
            }
        )

    reports_raw: list[Any] = []
    if isinstance(reports_payload, dict):
        res_obj = _dict_or(reports_payload.get("result"), reports_payload)
        if isinstance(res_obj.get("reports"), list):
            reports_raw = res_obj["reports"]
    covered_reports = [
        {
            "doc_id": str(r.get("OBJID") or r.get("DOCID") or r.get("id") or ""),
            "title": _strip_html(r.get("TITLE") or r.get("title") or ""),
            "org": _strip_html(r.get("BROKERNAME") or r.get("brokerName") or "") or None,
            "published_at": _format_timestamp(r.get("DOCTIME") or r.get("CREATETIME")),
            "doc_category": _strip_html(r.get("DOCTYPENAME") or "") or None,
        }
        for r in reports_raw[:limit]
        if isinstance(r, dict)
    ]

    return {
        "analyst_id": str(analyst_raw.get("id") or analyst_id),
        "name": _strip_html(analyst_raw.get("name") or "") or None,
        "broker": _strip_html(analyst_raw.get("brokerName") or "") or None,
        "total_reports": _optional_int(analyst_raw.get("total")),
        "last_doc_date": _format_timestamp(analyst_raw.get("lastDocDate")),
        "last_doc_id": str(analyst_raw.get("lastDocId") or "").strip() or None,
        "last_doc_title": _strip_html(analyst_raw.get("lastDocTitle") or "") or None,
        "covered_stocks": covered_stocks,
        "covered_reports": covered_reports,
        "doc_type": "analyst",
    }


def _normalize_rights(payload: dict[str, Any]) -> dict[str, Any]:
    data = _dict_or(payload.get("data"))
    brokers: list[dict[str, Any]] = []
    for group in data.values():
        if not isinstance(group, list):
            continue
        for b in group:
            if isinstance(b, dict):
                brokers.append(
                    {
                        "broker_id": b.get("brokerId"),
                        "broker_name": _strip_html(b.get("brokerName") or ""),
                        "readable": bool(b.get("readable")),
                        "downloadable": bool(b.get("downloadable")),
                        "auth_level": b.get("authLevel"),
                    }
                )
    return {
        "total_brokers": len(brokers),
        "readable_count": sum(1 for b in brokers if b["readable"]),
        "downloadable_count": sum(1 for b in brokers if b["downloadable"]),
        "brokers": brokers,
        "doc_type": "rights",
    }


def _normalize_news_detail(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    news = payload.get("news") if isinstance(payload.get("news"), dict) else payload
    if not isinstance(news, dict):
        raise ProviderError("vendor_schema_invalid")
    body = _html_to_paragraphs(
        news.get("body_simple_html") or news.get("body_html") or news.get("content") or ""
    )
    summary = _strip_html(news.get("summary") or "")
    return {
        "doc_id": str(news.get("id") or doc_id),
        "title": _strip_html(news.get("title") or "") or None,
        "org": _strip_html(news.get("openName") or news.get("source") or "") or None,
        "url": str(news.get("url") or "").strip() or None,
        "published_at": _format_timestamp(news.get("dtime") or news.get("createTime")),
        "read_count": _optional_int(news.get("readCount")),
        "doc_type": "news_detail",
        "summary": summary or None,
        "content": body or summary or None,
    }


def _normalize_meeting_detail(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    data = _dict_or(payload.get("data"), payload)
    if not isinstance(data, dict):
        raise ProviderError("vendor_schema_invalid")
    meeting = _dict_or(data.get("meeting"), data)
    person_list = _list_or_empty(data.get("personSummaryList"))
    entity_list = _list_or_empty(data.get("entityList"))

    title = _strip_html(
        meeting.get("name") or meeting.get("title") or meeting.get("meetingTitle") or ""
    )
    org = _strip_html(
        meeting.get("brokerName")
        or meeting.get("organName")
        or meeting.get("orgName")
        or meeting.get("company")
        or ""
    )

    sections: list[str] = []
    for key in ("argument", "summary", "content", "meetingContent", "aiSummary", "recordContent"):
        val = meeting.get(key)
        if isinstance(val, str) and val.strip():
            cleaned = _html_to_paragraphs(val)
            if cleaned and cleaned not in sections:
                sections.append(cleaned)

    qa_raw = meeting.get("extraQa")
    qa_text = _html_to_paragraphs(qa_raw) if isinstance(qa_raw, str) and qa_raw.strip() else None

    speakers: list[dict[str, str]] = []
    for item in person_list:
        if not isinstance(item, dict):
            continue
        speaker = _strip_html(item.get("SPEAKER") or item.get("speaker") or "")
        sp_summary = _html_to_paragraphs(item.get("SUMMARY") or item.get("summary") or "")
        if speaker or sp_summary:
            speakers.append({"speaker": speaker, "summary": sp_summary})

    entities = [
        _strip_html(e.get("keyWordCompany") or e.get("keyWord") or e.get("keyWordFull"))
        for e in entity_list
        if isinstance(e, dict)
        and (e.get("keyWordCompany") or e.get("keyWord") or e.get("keyWordFull"))
    ]

    full_parts = list(sections)
    if qa_text:
        full_parts.append(f"## 问答摘录\n{qa_text}")
    if speakers:
        speaker_blocks = [
            f"### {sp['speaker']}\n{sp['summary']}" if sp["speaker"] else sp["summary"]
            for sp in speakers
        ]
        full_parts.append("## 发言人纪要\n" + "\n\n".join(speaker_blocks))

    return {
        "doc_id": str(meeting.get("id") or doc_id),
        "title": title or None,
        "org": org or None,
        "duration": _strip_html(meeting.get("durationStr")) or None,
        "published_at": _format_timestamp(
            meeting.get("beginTime")
            or meeting.get("dTime")
            or meeting.get("meetingTime")
            or meeting.get("publishDate")
            or meeting.get("createTime")
        ),
        "doc_type": "meeting_detail",
        "entities": list(dict.fromkeys(e for e in entities if e)),
        "speakers": speakers,
        "qa": qa_text,
        "content": "\n\n".join(full_parts) if full_parts else None,
    }
