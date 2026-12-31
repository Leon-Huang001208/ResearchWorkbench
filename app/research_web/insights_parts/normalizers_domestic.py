"""Domestic sell-side report, announcement, transcript, brief, and WeChat normalizers."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..discovery.sources import safe_url, stamp, string


def _normalize_golddata_reports(payload: dict[str, Any]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raw_items = []
    docs: list[dict[str, Any]] = []
    for row in raw_items[:40]:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        rid = string(row.get("id"), 120)
        title = string(row.get("title"), 240).strip() or "未命名研报"
        proc = row.get("processing")
        if not isinstance(proc, dict):
            proc = {}
        total_sections = proc.get("total")
        pages = (
            int(total_sections) if isinstance(total_sections, int) and total_sections > 0 else None
        )
        status = string(proc.get("status"), 40)
        summary = string(row.get("summary"), 420).strip()
        published = stamp(row.get("published_at") or row.get("received_at"))
        source_url = safe_url(row.get("source_url"))
        docs.append(
            {
                "id": f"rep:{rid}",
                "doc_type": "卖方研报",
                "tab_key": "report",
                "source_channel": "golddata",
                "source_label": _m._CHANNEL_LABELS["golddata"],
                "title": title,
                "source": _m._clean_report_source(string(row.get("source"), 160)),
                "stock_code": "",
                "stock_name": "",
                "published_at": published,
                "pages": pages,
                "is_deep": bool(pages is not None and pages >= 15),
                "is_watchlist": False,
                "status_label": (
                    "已解析"
                    if status in {"complete", "completed"}
                    else "原文归档" if not status else "待解析归档"
                ),
                "summary": summary,
                "url": source_url,
                "detail_kind": "golddata_report",
                "detail_id": rid,
            }
        )
    return docs


def _normalize_eastmoney_announcements(
    rows: list[dict[str, Any]],
    *,
    asset: str,
    stock_name_fallback: str = "",
    is_watchlist: bool = False,
) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:25]:
        if not isinstance(row, dict):
            continue
        art_code = string(row.get("art_code"), 80).strip()
        title = string(row.get("title") or row.get("title_ch"), 260).strip()
        if not art_code or not title:
            continue
        codes = row.get("codes")
        if not isinstance(codes, list):
            codes = []
        first_code = codes[0] if codes and isinstance(codes[0], dict) else {}
        sname = string(first_code.get("short_name"), 60) or stock_name_fallback
        columns = row.get("columns")
        if not isinstance(columns, list):
            columns = []
        col_names = [
            string(c.get("column_name"), 40)
            for c in columns[:2]
            if isinstance(c, dict) and c.get("column_name")
        ]
        col_label = " · ".join(col_names) if col_names else "上市公司公告"
        display_time = string(row.get("display_time") or row.get("notice_date"), 40)
        published_iso = None
        if len(display_time) >= 19 and display_time[4] == "-":
            try:
                published_iso = (
                    datetime.strptime(display_time[:19], "%Y-%m-%d %H:%M:%S")
                    .replace(tzinfo=_m._SHANGHAI_TZ)
                    .isoformat()
                )
            except ValueError:
                published_iso = _m._shanghai_stamp(display_time[:10])
        elif len(display_time) >= 10:
            published_iso = _m._shanghai_stamp(display_time[:10])
        is_deep = any(
            k in f"{title} {col_label}"
            for k in ("年度报告", "半年度报告", "季度报告", "分配预案", "重大", "重组", "募集")
        )
        docs.append(
            {
                "id": f"ann:{art_code}",
                "doc_type": "公司公告",
                "tab_key": "announcement",
                "source_channel": "eastmoney",
                "source_label": _m._CHANNEL_LABELS["eastmoney"],
                "title": title,
                "source": f"东方财富公告 · {col_label}",
                "stock_code": asset,
                "stock_name": sname,
                "published_at": published_iso,
                "pages": None,
                "is_deep": is_deep,
                "is_watchlist": is_watchlist,
                "status_label": "官方公告",
                "summary": "",
                "url": f"https://data.eastmoney.com/notices/detail/{asset.split('.')[0]}/{art_code}.html",
                "detail_kind": "eastmoney_announcement",
                "detail_id": art_code,
            }
        )
    return docs


def _normalize_transcripts(rows: list[dict[str, Any]], *, asset: str) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:10]):
        if not isinstance(row, dict):
            continue
        url = safe_url(row.get("url"))
        excerpt = string(row.get("excerpt") or row.get("content"), 500).strip()
        title = string(row.get("title"), 200).strip() or f"{asset} 业绩电话会纪要与转录索引"
        docs.append(
            {
                "id": f"trn:{asset}:{idx}",
                "doc_type": "业绩纪要",
                "tab_key": "transcript",
                "source_channel": "public",
                "source_label": _m._CHANNEL_LABELS["public"],
                "title": title,
                "source": "Earnings Transcripts",
                "stock_code": asset,
                "stock_name": asset.split(".")[0],
                "published_at": stamp(row.get("published_at")),
                "pages": None,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "纪要索引",
                "summary": excerpt[:280]
                or f"{asset} 业绩电话会纪要索引，点击查看摘要或带入 Harness 深度解读。",
                "body_preview": excerpt,
                "url": url,
                "detail_kind": "inline",
                "detail_id": f"trn:{asset}:{idx}",
            }
        )
    return docs


def _normalize_datahub_reports(
    rows: list[dict[str, Any]], *, asset_fallback: str = ""
) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:20]):
        if not isinstance(row, dict):
            continue
        rid = (
            string(row.get("id") or row.get("report_id"), 120).strip() or f"{asset_fallback}:{idx}"
        )
        title = string(row.get("title"), 240).strip()
        if not title:
            continue
        asset = string(row.get("asset") or asset_fallback, 32).upper()
        publisher = (
            string(row.get("publisher") or row.get("org_name") or row.get("source"), 120)
            or "卖方研报"
        )
        summary = string(row.get("summary") or row.get("abstract"), 420).strip()
        published = stamp(row.get("published_at") or row.get("document_date") or row.get("date"))
        url = safe_url(row.get("url"))
        docs.append(
            {
                "id": f"dhrep:{rid}",
                "doc_type": "卖方研报",
                "tab_key": "report",
                "source_channel": "gangtise",
                "source_label": _m._CHANNEL_LABELS["gangtise"],
                "title": title,
                "source": publisher,
                "stock_code": asset,
                "stock_name": string(row.get("stock_name") or row.get("name"), 60),
                "published_at": published,
                "pages": None,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "内资研报",
                "summary": summary,
                "url": url,
                "detail_kind": "datahub_report",
                "detail_id": rid,
            }
        )
    return docs


def _normalize_zhiqiu_reports(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:24]:
        if not isinstance(row, dict):
            continue
        rid = string(row.get("id") or row.get("report_id") or row.get("doc_id"), 120).strip()
        title = string(row.get("title") or row.get("headline") or row.get("name"), 240).strip()
        if not rid or not title:
            continue
        broker = (
            string(
                row.get("broker")
                or row.get("brokerName")
                or row.get("org")
                or row.get("org_name")
                or row.get("publisher"),
                80,
            ).strip()
            or "卖方研究所"
        )
        industry = string(row.get("industry") or row.get("cj_industry"), 40).strip()
        raw_pages = row.get("pages") or row.get("page_count")
        pages: int | None = None
        if isinstance(raw_pages, int) and raw_pages > 0:
            pages = raw_pages
        elif isinstance(raw_pages, str) and raw_pages.strip().isdigit():
            parsed_p = int(raw_pages.strip())
            pages = parsed_p if parsed_p > 0 else None
        has_pdf = bool(row.get("has_pdf") or row.get("attach_obj_id"))
        stock_code = _m.normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        summary = string(
            row.get("summary") or row.get("abstract") or row.get("digest") or row.get("remark"),
            420,
        ).strip()
        published = _m._shanghai_stamp(
            row.get("published_at") or row.get("publish_time") or row.get("date")
        )
        docs.append(
            {
                "id": f"zqrep:{rid}",
                "doc_type": "卖方研报",
                "tab_key": "report",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": (
                    f"{broker} · {industry}" if industry and industry not in broker else broker
                ),
                "broker": broker,
                "industry": industry,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": pages,
                "has_pdf": has_pdf,
                "is_deep": bool((pages is not None and pages >= 12) or has_pdf),
                "is_watchlist": False,
                "status_label": "PDF 原文" if has_pdf else "卖方研报",
                "summary": summary,
                "url": safe_url(row.get("url") or row.get("source_url")),
                "detail_kind": "zhiqiu_report",
                "detail_id": rid,
            }
        )
    return docs


def _normalize_zhiqiu_meetings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        mid = string(row.get("id") or row.get("meeting_id") or row.get("doc_id"), 120).strip()
        title = string(row.get("title") or row.get("headline") or row.get("name"), 240).strip()
        if not mid or not title:
            continue
        broker = (
            string(
                row.get("broker")
                or row.get("brokerName")
                or row.get("org")
                or row.get("org_name")
                or row.get("authors"),
                80,
            ).strip()
            or "机构路演"
        )
        industry = string(row.get("industry") or row.get("cj_industry"), 40).strip()
        stock_code = _m.normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        summary = string(
            row.get("summary") or row.get("abstract") or row.get("digest") or row.get("remark"),
            420,
        ).strip()
        published = _m._shanghai_stamp(
            row.get("published_at") or row.get("publish_time") or row.get("date")
        )
        docs.append(
            {
                "id": f"zqmtg:{mid}",
                "doc_type": "业绩纪要",
                "tab_key": "transcript",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": (
                    f"{broker} · {industry}" if industry and industry not in broker else broker
                ),
                "broker": broker,
                "industry": industry,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "路演/电话会",
                "summary": summary,
                "url": safe_url(row.get("url") or row.get("source_url")),
                "detail_kind": "zhiqiu_meeting",
                "detail_id": mid,
            }
        )
    return docs


def _normalize_zhiqiu_investors(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        rid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not rid or not title:
            continue
        attach_id = string(row.get("attach_obj_id") or row.get("attid"), 64).strip()
        has_pdf = bool(attach_id and _m._ATTACH_ID_RE.fullmatch(attach_id))
        stock_code = _m.normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        org = (
            string(row.get("org") or row.get("broker") or stock_name, 80).strip() or "上市公司调研"
        )
        summary = string(row.get("summary"), 420).strip()
        published = _m._shanghai_stamp(row.get("published_at"))
        pdf_preview = (
            _m._zhiqiu_pdf_preview_url(
                attach_id, f"{title[:48]}.pdf", kind="investor", download=False
            )
            if has_pdf
            else safe_url(row.get("url"))
        )
        docs.append(
            {
                "id": f"zqinv:{rid}",
                "doc_type": "调研纪要",
                "tab_key": "transcript",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": org,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": has_pdf,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "调研 PDF" if has_pdf else "调研记录",
                "summary": summary,
                "body_preview": summary,
                "attach_obj_id": attach_id if has_pdf else None,
                "url": pdf_preview,
                "detail_kind": "zhiqiu_investor",
                "detail_id": attach_id if has_pdf else rid,
            }
        )
    return docs


def _normalize_zhiqiu_mornings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:15]:
        if not isinstance(row, dict):
            continue
        mid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not mid or not title:
            continue
        published = _m._shanghai_stamp(row.get("published_at"))
        txt_url = safe_url(row.get("txt_url"))
        docs.append(
            {
                "id": f"zqmorn:{mid}",
                "doc_type": "券商晨会",
                "tab_key": "brief",
                "sub_type": "morning",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": "券商晨会集萃",
                "stock_code": "",
                "stock_name": "",
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": False,
                "is_watchlist": False,
                "status_label": "晨会集萃",
                "summary": f"{title}，点击原文查看完整晨会纪要或带入 Harness 提炼主线。",
                "body_preview": f"{title}\n\n可点击上方原文链接查看完整晨会内容，或点击「AI 提炼要点」汇总今日券商共识。",
                "url": txt_url,
                "detail_kind": "inline",
                "detail_id": f"zqmorn:{mid}",
            }
        )
    return docs


def _normalize_zhiqiu_comments(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        cid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not cid or not title:
            continue
        org = string(row.get("org") or row.get("broker"), 80).strip() or "卖方点评"
        summary = string(row.get("summary"), 600).strip()
        stock_code = _m.normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        published = _m._shanghai_stamp(row.get("published_at"))
        docs.append(
            {
                "id": f"zqcms:{cid}",
                "doc_type": "卖方点评",
                "tab_key": "brief",
                "sub_type": "comment",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": org,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": False,
                "is_watchlist": False,
                "status_label": "即时点评",
                "summary": summary[:320],
                "body_preview": summary,
                "url": safe_url(row.get("url")),
                "detail_kind": "inline",
                "detail_id": f"zqcms:{cid}",
            }
        )
    return docs


def _normalize_zhiqiu_concept_dailies(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:10]:
        if not isinstance(row, dict):
            continue
        cid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("question") or row.get("title"), 240).strip()
        if not cid or not title:
            continue
        content = string(row.get("content") or row.get("outline"), 4000).strip()
        published = _m._shanghai_stamp(row.get("published_at"))
        docs.append(
            {
                "id": f"zqcd:{cid}",
                "doc_type": "概念日报",
                "tab_key": "brief",
                "sub_type": "concept_daily",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": "热门概念深度日报",
                "stock_code": "",
                "stock_name": "",
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "题材日报",
                "summary": content[:300],
                "body_preview": content,
                "url": None,
                "detail_kind": "inline",
                "detail_id": f"zqcd:{cid}",
            }
        )
    return docs


def _normalize_zhiqiu_wechat(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:24]:
        if not isinstance(row, dict):
            continue
        norm = _m._normalize_opinion(row, "wechat")
        if not norm:
            continue
        raw_id = string(norm.get("detail_id") or norm.get("id"), 120).strip()
        has_detail = bool(norm.get("has_detail") and norm.get("detail_id"))
        stock_code = _m.normalize_lookup_asset(
            string(
                norm.get("stock_code")
                or ((norm.get("asset_codes") or [""])[0] if norm.get("asset_codes") else ""),
                32,
            )
        )
        stock_name = string(norm.get("stock_name"), 60).strip()
        broker = string(norm.get("broker"), 80).strip()
        author = string(norm.get("author"), 80).strip() or "投研公众号"
        industry = string(norm.get("industry"), 40).strip()
        source_text = f"{author} · {industry}" if industry and industry not in author else author
        summary = string(norm.get("summary"), 420).strip()
        docs.append(
            {
                "id": f"zqwx:{raw_id}",
                "doc_type": "投研公众号",
                "tab_key": "wechat",
                "sub_type": "wechat",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": norm["title"],
                "source": source_text,
                "broker": broker,
                "industry": industry,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": norm.get("published_at"),
                "pages": None,
                "has_pdf": False,
                "is_deep": False,
                "is_watchlist": False,
                "is_holding": False,
                "status_label": "公众号全文" if has_detail else "投研公众号",
                "summary": summary,
                "body_preview": summary,
                "tags": list(norm.get("tags") or []),
                "url": norm.get("url"),
                "detail_kind": "wechat" if has_detail else "inline",
                "detail_id": str(norm["detail_id"]) if has_detail else f"zqwx:{raw_id}",
            }
        )
    return docs


def _apply_holding_tags(
    docs: list[dict[str, Any]],
    holdings: list[dict[str, str]] | None,
) -> None:
    """Deterministically tag ``is_holding: bool`` on every research doc (zero LLM)."""
    import app.research_web.research_insights as _m

    holding_codes: set[str] = set()
    holding_bare_cn: set[str] = set()
    holding_names: set[str] = set()
    for entry in holdings or []:
        if not isinstance(entry, dict):
            continue
        sym = _m.normalize_lookup_asset(str(entry.get("symbol") or entry.get("asset") or ""))
        if not sym:
            sym = string(entry.get("symbol") or entry.get("asset"), 32).strip().upper()
        if sym:
            holding_codes.add(sym)
            bare = sym.split(".", 1)[0]
            if _m._BARE_CN_RE.fullmatch(bare):
                holding_bare_cn.add(bare)
        name = string(entry.get("name"), 60).strip()
        if name and name.upper() != sym and not _m._is_blocked_short_name(name):
            holding_names.add(name.casefold())

    for doc in docs:
        if doc.get("is_holding"):
            doc["is_holding"] = True
            continue
        matched = False
        raw_code = string(doc.get("stock_code"), 40).strip().upper()
        norm_code = _m.normalize_lookup_asset(raw_code) or raw_code
        if norm_code and (
            norm_code in holding_codes or norm_code.split(".", 1)[0] in holding_bare_cn
        ):
            matched = True
        if not matched and holding_names:
            sname = string(doc.get("stock_name"), 60).strip().casefold()
            if sname and sname in holding_names:
                matched = True
            else:
                haystack = f"{doc.get('title', '')} {doc.get('summary', '')}".casefold()
                if any(nm in haystack for nm in holding_names):
                    matched = True
        doc["is_holding"] = matched


def _normalize_zhiqiu_announcements(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        aid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not aid or not title:
            continue
        stock_code = _m.normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        summary = string(row.get("summary"), 420).strip()
        published = _m._shanghai_stamp(row.get("published_at"))
        docs.append(
            {
                "id": f"zqann:{aid}",
                "doc_type": "公司公告",
                "tab_key": "announcement",
                "source_channel": "zhiqiu",
                "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": string(row.get("org") or stock_name, 80) or "交易所公告",
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": any(
                    k in title for k in ("年度报告", "半年度报告", "季度报告", "重大", "重组")
                ),
                "is_watchlist": False,
                "status_label": "知丘公告",
                "summary": summary,
                "body_preview": summary,
                "url": safe_url(row.get("url")),
                "detail_kind": "inline",
                "detail_id": f"zqann:{aid}",
            }
        )
    return docs


def _normalize_gangtise_announcements(
    rows: list[dict[str, Any]], *, asset_fallback: str = ""
) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:20]):
        if not isinstance(row, dict):
            continue
        title = string(row.get("title") or row.get("name"), 240).strip()
        if not title:
            continue
        aid = (
            string(row.get("id") or row.get("announcement_id"), 120).strip()
            or f"{asset_fallback}:{idx}"
        )
        asset = _m.normalize_lookup_asset(string(row.get("asset") or asset_fallback, 32))
        summary = string(
            row.get("summary") or row.get("abstract") or row.get("content"), 420
        ).strip()
        published = stamp(row.get("published_at") or row.get("document_date") or row.get("date"))
        docs.append(
            {
                "id": f"gtann:{aid}",
                "doc_type": "公司公告",
                "tab_key": "announcement",
                "source_channel": "gangtise",
                "source_label": _m._CHANNEL_LABELS["gangtise"],
                "title": title,
                "source": string(row.get("publisher") or row.get("source"), 100) or "岗底斯公告",
                "stock_code": asset,
                "stock_name": string(row.get("stock_name") or row.get("name"), 60),
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": any(
                    k in title for k in ("年度报告", "半年度报告", "季度报告", "分配", "重大")
                ),
                "is_watchlist": False,
                "status_label": "岗底斯公告",
                "summary": summary,
                "body_preview": summary,
                "url": safe_url(row.get("url")),
                "detail_kind": "inline",
                "detail_id": f"gtann:{aid}",
            }
        )
    return docs


def _normalize_gjresearch_reports(
    rows: list[dict[str, Any]], *, report_source: str = "domestic"
) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:20]):
        if not isinstance(row, dict):
            continue
        low = {str(k).lower(): v for k, v in row.items()}
        rid = string(
            low.get("report_id") or low.get("reportid") or low.get("id") or low.get("doc_id"),
            120,
        ).strip()
        title = string(
            low.get("title") or low.get("report_title") or low.get("headline") or low.get("name"),
            240,
        ).strip()
        if not title:
            continue
        if not rid:
            rid = f"{report_source}:{idx}"
        broker = string(
            low.get("org_name")
            or low.get("orgname")
            or low.get("broker")
            or low.get("institution")
            or low.get("publisher")
            or low.get("source"),
            80,
        ).strip() or ("外资机构" if report_source == "foreign" else "卖方研报")
        stock_code = _m.normalize_lookup_asset(
            string(
                low.get("stock_code")
                or low.get("secu_code")
                or low.get("stkcode")
                or low.get("asset"),
                32,
            )
        )
        stock_name = string(
            low.get("stock_name") or low.get("secu_name") or low.get("stkname"),
            60,
        ).strip()
        summary = string(
            low.get("summary") or low.get("abstract") or low.get("snippet") or low.get("content"),
            420,
        ).strip()
        published = stamp(
            low.get("published_at")
            or low.get("publish_date")
            or low.get("pub_date")
            or low.get("report_date")
            or low.get("date")
        )
        docs.append(
            {
                "id": f"gjrep:{report_source}:{rid}",
                "doc_type": "外资研报" if report_source == "foreign" else "卖方研报",
                "tab_key": "report",
                "source_channel": "gjresearch",
                "source_label": _m._CHANNEL_LABELS["gjresearch"],
                "title": title,
                "source": broker,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "外资摘要" if report_source == "foreign" else "国金全文",
                "summary": summary,
                "url": safe_url(low.get("url")),
                "detail_kind": "gjresearch_report",
                "detail_id": f"{report_source}:{rid}",
            }
        )
    return docs
