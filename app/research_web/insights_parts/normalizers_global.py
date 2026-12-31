"""Quantitative paper/factor and overseas (SEC EDGAR, Fed/ECB) normalizers."""

from __future__ import annotations

import re
from typing import Any

from ..discovery.sources import safe_url, stamp, string


def _normalize_huayuan_papers(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:40]:
        if not isinstance(row, dict):
            continue
        pid = string(row.get("paper_id") or row.get("id"), 80).strip()
        title_zh = string(row.get("title_zh"), 240).strip()
        title_en = string(row.get("title"), 240).strip()
        title = title_zh or title_en
        if not pid or not title:
            continue
        authors = string(row.get("authors"), 120).strip()
        journal = string(row.get("journal") or row.get("source_provider"), 80).strip()
        domain = string(row.get("domain") or row.get("primary_category"), 60).strip()
        methodology = string(row.get("methodology"), 60).strip()
        market = string(row.get("market"), 40).strip()
        cites_raw = row.get("citation_count")
        cites = int(cites_raw) if isinstance(cites_raw, (int, float)) and cites_raw > 0 else 0
        meta_parts = [
            title_en if (title_zh and title_en and title_en != title_zh) else "",
            f"作者：{authors}" if authors else "",
            f"领域：{domain}" if domain else "",
            f"方法：{methodology}" if methodology else "",
            f"市场：{market}" if market else "",
            f"引用：{cites} 次" if cites else "",
        ]
        summary = " · ".join(p for p in meta_parts if p)[:420]
        source_label = " · ".join(p for p in (journal or "金工论文库", domain) if p)
        docs.append(
            {
                "id": f"hyqp:{pid}",
                "doc_type": "量化论文",
                "tab_key": "quant",
                "source_channel": "huayuan_quant",
                "source_label": _m._CHANNEL_LABELS["huayuan_quant"],
                "title": title,
                "source": source_label,
                "stock_code": "",
                "stock_name": "",
                "published_at": stamp(row.get("publication_date")),
                "pages": cites or None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": (
                    methodology
                    if methodology and methodology.lower() != "others"
                    else (domain if domain and domain.lower() != "others" else "金工论文")
                ),
                "summary": summary,
                "url": safe_url(row.get("source_url")),
                "detail_kind": "quant_paper",
                "detail_id": pid,
            }
        )
    return docs


def _normalize_guosheng_reports(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:30]:
        if not isinstance(row, dict):
            continue
        fname = string(row.get("filename"), 240).strip()
        schema_name = string(row.get("schema_name"), 80).strip()
        if not fname:
            continue
        title = re.sub(r"\.pdf$", "", fname, flags=re.IGNORECASE).strip() or fname
        size_b = row.get("size_bytes")
        size_mb = (
            f"{size_b / (1024 * 1024):.1f} MB"
            if isinstance(size_b, (int, float)) and size_b > 0
            else ""
        )
        summary = " · ".join(
            p
            for p in (
                f"因子簇库：{schema_name}" if schema_name else "",
                f"文件：{fname}",
                f"大小：{size_mb}" if size_mb else "",
                "高频因子簇系列量化 PDF 研报。",
            )
            if p
        )
        docs.append(
            {
                "id": f"gsrep:{schema_name}:{fname}",
                "doc_type": "因子研报",
                "tab_key": "quant",
                "source_channel": "guosheng_quant",
                "source_label": _m._CHANNEL_LABELS["guosheng_quant"],
                "title": title,
                "source": f"高频因子 · {schema_name}" if schema_name else "高频因子",
                "stock_code": "",
                "stock_name": "",
                "published_at": "",
                "pages": None,
                "has_pdf": True,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": size_mb or "因子 PDF",
                "summary": summary,
                "body_preview": summary,
                "url": safe_url(row.get("download_path")),
                "detail_kind": "inline",
                "detail_id": f"{schema_name}:{fname}",
            }
        )
    return docs


def _normalize_sec_edgar_submissions(
    rows: list[dict[str, Any]], *, ticker: str, company_name: str, cik: str
) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    if not rows or not isinstance(rows[0], dict):
        return docs
    payload = rows[0]
    entity_name = string(payload.get("name"), 120).strip() or company_name or ticker
    recent = (payload.get("filings") or {}).get("recent")
    if not isinstance(recent, dict):
        return docs
    forms = recent.get("form")
    if not isinstance(forms, list):
        forms = []
    dates = recent.get("filingDate")
    if not isinstance(dates, list):
        dates = []
    acc_nums = recent.get("accessionNumber")
    if not isinstance(acc_nums, list):
        acc_nums = []
    primary_docs = recent.get("primaryDocument")
    if not isinstance(primary_docs, list):
        primary_docs = []
    descriptions = recent.get("primaryDocDescription")
    if not isinstance(descriptions, list):
        descriptions = []
    report_dates = recent.get("reportDate")
    if not isinstance(report_dates, list):
        report_dates = []
    cik_num = str(int(cik)) if cik.isdigit() else cik.lstrip("0")

    for i, raw_form in enumerate(forms):
        form = string(raw_form, 24).strip().upper()
        if form not in _m._SEC_KEY_FORMS:
            continue
        fdate = string(dates[i] if i < len(dates) else "", 24).strip()
        rdate = string(report_dates[i] if i < len(report_dates) else "", 24).strip()
        acc = string(acc_nums[i] if i < len(acc_nums) else "", 40).strip()
        pdoc = string(primary_docs[i] if i < len(primary_docs) else "", 160).strip()
        desc = string(descriptions[i] if i < len(descriptions) else "", 160).strip()
        if not acc:
            continue
        acc_clean = acc.replace("-", "")
        sec_url = (
            f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/{pdoc}"
            if cik_num and acc_clean and pdoc
            else f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type={form}"
        )
        title = f"{entity_name} ({ticker}) · Form {form}" + (
            f" · {desc}" if desc and desc.upper() != form else ""
        )
        summary = " · ".join(
            p
            for p in (
                f"官方申报表：{form}",
                f"申报日期：{fdate}" if fdate else "",
                f"报告期：{rdate}" if rdate else "",
                f"Accession：{acc}",
            )
            if p
        )
        docs.append(
            {
                "id": f"sec:{cik}:{acc}",
                "doc_type": f"SEC {form}",
                "tab_key": "overseas",
                "source_channel": "sec_edgar",
                "source_label": _m._CHANNEL_LABELS["sec_edgar"],
                "title": title,
                "source": f"SEC EDGAR · {entity_name}",
                "stock_code": ticker,
                "stock_name": company_name or entity_name,
                "published_at": stamp(fdate),
                "pages": None,
                "has_pdf": False,
                "is_deep": form in {"10-K", "10-Q", "20-F", "13F-HR"},
                "is_watchlist": False,
                "status_label": f"Form {form}",
                "summary": summary,
                "body_preview": (
                    f"点击下方官方直链或右上角「原文 ↗」阅读完整 SEC 申报正文：\n\n- [打开 SEC EDGAR 官方申报文件（Form {form}）]({sec_url})"
                ),
                "url": safe_url(sec_url),
                "detail_kind": "inline",
                "detail_id": acc,
            }
        )
        if len(docs) >= 12:
            break
    return docs


def _normalize_sec_edgar_fulltext(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        src = row.get("_source")
        if not isinstance(src, dict):
            src = row
        form = string(src.get("form") or src.get("root_forms"), 24).strip().upper() or "Filing"
        names = src.get("display_names")
        if not isinstance(names, list):
            names = []
        entity = string(names[0] if names else src.get("entity"), 120).strip() or "SEC Registrant"
        fdate = string(src.get("file_date") or src.get("filing_date"), 24).strip()
        desc = string(src.get("file_description") or src.get("file_type"), 180).strip()
        adsh = string(src.get("adsh") or row.get("_id"), 64).strip()
        ciks = src.get("ciks")
        if not isinstance(ciks, list):
            ciks = []
        cik_raw = string(ciks[0] if ciks else "", 20).strip()
        cik_num = cik_raw.lstrip("0") if cik_raw else ""
        doc_part = ""
        if ":" in adsh:
            adsh_part, doc_part = adsh.split(":", 1)
        else:
            adsh_part = adsh
        acc_clean = adsh_part.replace("-", "")
        sec_url = (
            f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/{doc_part}"
            if cik_num and acc_clean and doc_part
            else (
                f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/"
                if cik_num and acc_clean
                else None
            )
        )
        title = f"{entity} · Form {form}" + (f" · {desc}" if desc else "")
        summary = " · ".join(
            p
            for p in (
                f"SEC 全文命中 · Form {form}",
                f"主体：{entity}",
                f"申报日期：{fdate}" if fdate else "",
                f"描述：{desc}" if desc else "",
            )
            if p
        )
        docs.append(
            {
                "id": f"secft:{adsh or fdate}:{len(docs)}",
                "doc_type": f"SEC {form}",
                "tab_key": "overseas",
                "source_channel": "sec_edgar",
                "source_label": _m._CHANNEL_LABELS["sec_edgar"],
                "title": title,
                "source": f"SEC EDGAR · {entity}",
                "stock_code": "",
                "stock_name": "",
                "published_at": stamp(fdate),
                "pages": None,
                "has_pdf": False,
                "is_deep": form in {"10-K", "10-Q", "20-F", "13F-HR"},
                "is_watchlist": False,
                "status_label": f"Form {form}",
                "summary": summary,
                "body_preview": (
                    f"点击下方官方直链或右上角「原文 ↗」阅读完整 SEC 申报正文：\n\n- [打开 SEC EDGAR 官方申报文件（Form {form}）]({sec_url})"
                    if sec_url
                    else ""
                ),
                "url": safe_url(sec_url),
                "detail_kind": "inline",
                "detail_id": adsh or str(len(docs)),
            }
        )
    return docs


def _normalize_fed_ecb_rss(rows: list[dict[str, Any]], *, feed_key: str) -> list[dict[str, Any]]:
    import app.research_web.research_insights as _m

    meta_map = {
        "fed_press_monetary": ("美联储声明", "Federal Reserve · Monetary Policy"),
        "fed_speeches": ("美联储演讲", "Federal Reserve · Speeches"),
        "ecb_press": ("欧央行决议", "European Central Bank · Press"),
    }
    doc_type, source_name = meta_map.get(feed_key, ("央行原文", "Central Bank"))
    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:15]):
        if not isinstance(row, dict):
            continue
        title = string(row.get("title"), 240).strip()
        if not title:
            continue
        link = safe_url(row.get("link"))
        pub = _m._parse_rss_or_iso_date(row.get("published_at"))
        raw_sum = re.sub(r"<[^>]+>", " ", string(row.get("summary"), 1600))
        summary = re.sub(r"\s+", " ", raw_sum).strip()[:420]
        docs.append(
            {
                "id": f"cb:{feed_key}:{idx}:{pub[:10]}",
                "doc_type": doc_type,
                "tab_key": "overseas",
                "source_channel": "fed_ecb",
                "source_label": _m._CHANNEL_LABELS["fed_ecb"],
                "title": title,
                "source": source_name,
                "stock_code": "",
                "stock_name": "",
                "published_at": pub,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "央行官方",
                "summary": summary or f"{source_name} 官方发布原文。",
                "body_preview": summary or title,
                "url": link,
                "detail_kind": "inline",
                "detail_id": f"{feed_key}:{idx}",
            }
        )
    return docs
