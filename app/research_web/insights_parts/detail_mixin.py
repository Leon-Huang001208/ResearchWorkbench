"""On-demand document detail reader mixin for ResearchInsightsService."""

from __future__ import annotations

import asyncio
import copy
import time
from typing import Any

from ..discovery.sources import safe_url, string


def _extract_detail_rows(
    datahub: Any, res: dict[str, Any], *, limit: int = 5
) -> list[dict[str, Any]]:
    if isinstance(res.get("rows"), list):
        return [r for r in res["rows"] if isinstance(r, dict)]
    if isinstance(res.get("dataset_id"), str) and res["dataset_id"] and hasattr(datahub, "rows"):
        page = datahub.rows("discovery", res["dataset_id"], 0, limit)
        return list(page.get("items") or []) if isinstance(page, dict) else []
    if isinstance(res.get("sample"), list):
        return [r for r in res["sample"] if isinstance(r, dict)]
    return []


async def _read_eastmoney_announcement_detail(research: Any, clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    datahub = getattr(research, "datahub", None)
    if datahub is None or not hasattr(datahub, "query_system"):
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "公告读取通道未就绪。",
        }
    try:
        res = await datahub.query_system(
            "discovery",
            "search_announcements",
            {"view": "disclosure_body", "article_id": clean_id},
            refresh=True,
        )
        ds_id = res.get("dataset_id")
        rows: list[dict[str, Any]] = []
        if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
            page = datahub.rows("discovery", ds_id, 0, 5)
            rows = list(page.get("items") or []) if isinstance(page, dict) else []
        elif isinstance(res.get("sample"), list):
            rows = list(res["sample"])
        first = rows[0] if rows and isinstance(rows[0], dict) else {}
        content = string(
            first.get("notice_content") or first.get("content") or first.get("text"),
            16000,
        ).strip()
        pdf_url = safe_url(first.get("pdf_url") or first.get("attach_url"))
        return {
            "status": "ready" if content else "empty",
            "title": string(first.get("notice_title") or first.get("title"), 240),
            "body": content,
            "sections": [],
            "pdf_url": pdf_url,
            "note": "" if content else "该公告未返回纯文本正文，请点击原文链接查看 PDF 原件。",
        }
    except Exception as exc:  # noqa: BLE001
        _m.log.warning("research_insights_ann_detail_failed", error_type=type(exc).__name__)
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "公告正文暂时读取失败，请打开原文链接核验。",
        }


async def _read_datahub_report_detail(research: Any, clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    datahub = getattr(research, "datahub", None)
    if datahub is None or not hasattr(datahub, "query_system"):
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "研报正文通道未就绪。",
        }
    try:
        res = await datahub.query_system(
            "discovery",
            "read_research_report",
            {"report_id": clean_id},
            refresh=True,
        )
        ds_id = res.get("dataset_id")
        rows: list[dict[str, Any]] = []
        if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
            page = datahub.rows("discovery", ds_id, 0, 5)
            rows = list(page.get("items") or []) if isinstance(page, dict) else []
        elif isinstance(res.get("sample"), list):
            rows = list(res["sample"])
        first = rows[0] if rows and isinstance(rows[0], dict) else {}
        content = string(
            first.get("content")
            or first.get("markdown")
            or first.get("summary")
            or first.get("text"),
            16000,
        ).strip()
        return {
            "status": "ready" if content else "empty",
            "title": string(first.get("title"), 240),
            "body": content,
            "sections": [],
            "pdf_url": safe_url(first.get("url")),
            "note": "" if content else "该研报未返回全文内容，请点击原文链接或带入 Harness 检索。",
        }
    except Exception as exc:  # noqa: BLE001
        _m.log.warning("research_insights_dh_report_detail_failed", error_type=type(exc).__name__)
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "内资研报全文暂不可读取。",
        }


async def _read_golddata_report_detail(research: Any, clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    try:
        payload = await research.discovery.reader(f"/report-records/{clean_id}")
        proc = payload.get("processing")
        if not isinstance(proc, dict):
            proc = {}
        raw_secs = proc.get("sections")
        if not isinstance(raw_secs, list):
            raw_secs = []
        sections: list[dict[str, str]] = []
        for sec in raw_secs[:20]:
            if not isinstance(sec, dict):
                continue
            analysis = sec.get("analysis")
            text = ""
            if isinstance(analysis, dict):
                text = string(analysis.get("summary"), 1200)
            elif isinstance(analysis, str):
                text = string(analysis, 1200)
            else:
                text = string(sec.get("content") or sec.get("original"), 1200)
            sections.append(
                {
                    "title": string(sec.get("title") or sec.get("name"), 160) or "章节",
                    "text": text,
                }
            )
        body = string(payload.get("content") or payload.get("summary"), 16000).strip()
        return {
            "status": "ready" if (body or sections) else "empty",
            "title": string(payload.get("title"), 240),
            "body": body,
            "sections": sections,
            "pdf_url": safe_url(payload.get("source_url")),
            "note": (
                ""
                if (body or sections)
                else "上游研报尚未完成正文解析，可直接带入 Harness 检索相关资料。"
            ),
        }
    except Exception as exc:  # noqa: BLE001
        _m.log.warning("research_insights_report_detail_failed", error_type=type(exc).__name__)
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "研报详情暂时不可读取。",
        }


async def _read_wechat_detail(research: Any, clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    datahub = getattr(research, "datahub", None)
    if not _m.DETAIL_ID_RE.fullmatch(clean_id):
        return {
            "status": "empty",
            "body": "",
            "sections": [],
            "note": "该公众号条目暂无详情编号，可点击原文链接阅读。",
        }
    if datahub is None or not hasattr(datahub, "query_system"):
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "知丘公众号详情通道未就绪。",
        }
    try:
        res = await asyncio.wait_for(
            datahub.query_system(
                "discovery",
                "search_wechat_articles",
                {"view": "news_detail", "report_id": clean_id},
                refresh=False,
            ),
            timeout=18.0,
        )
        if _m.is_quiet_hours_failure(None, res):
            return {
                "status": "unavailable",
                "body": "",
                "sections": [],
                "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可读取公众号全文。",
            }
        rows = _extract_detail_rows(datahub, res, limit=5)
        first = rows[0] if rows else {}
        content = string(
            first.get("content")
            or first.get("text")
            or first.get("summary")
            or first.get("abstract"),
            24000,
        ).strip()
        return {
            "status": "ready" if content else "empty",
            "title": string(first.get("title"), 240),
            "author": string(
                first.get("org")
                or first.get("openName")
                or first.get("broker")
                or first.get("author"),
                80,
            ).strip(),
            "published_at": _m._shanghai_stamp(first.get("published_at")),
            "body": content,
            "sections": [],
            "pdf_url": None,
            "url": safe_url(first.get("url")),
            "note": "" if content else "该公众号文章暂未返回纯文本正文，可点击原文链接查看。",
        }
    except Exception as exc:  # noqa: BLE001
        if _m.is_quiet_hours_failure(exc):
            return {
                "status": "unavailable",
                "body": "",
                "sections": [],
                "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可读取公众号全文。",
            }
        _m.log.warning("research_insights_wechat_detail_failed", error_type=type(exc).__name__)
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "公众号正文暂时不可读取，请稍后重试或点击原文链接查看。",
        }


async def _read_zhiqiu_detail(research: Any, kind: str, clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    datahub = getattr(research, "datahub", None)
    if datahub is None or not hasattr(datahub, "query_system"):
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "知丘正文通道未就绪。",
        }
    try:
        tool = "read_research_report" if kind == "zhiqiu_report" else "get_earnings_transcript"
        args = (
            {"source": "zhiqiu", "view": "detail", "report_id": clean_id}
            if kind == "zhiqiu_report"
            else {"source": "zhiqiu", "view": "meeting_detail", "report_id": clean_id}
        )
        res = await asyncio.wait_for(
            datahub.query_system("discovery", tool, args, refresh=False),
            timeout=18.0,
        )
        if _m.is_quiet_hours_failure(None, res):
            return {
                "status": "unavailable",
                "body": "",
                "sections": [],
                "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可读取正文。",
            }
        rows = _extract_detail_rows(datahub, res, limit=5)
        first = rows[0] if rows else {}
        content = string(
            first.get("content")
            or first.get("text")
            or first.get("markdown")
            or first.get("summary")
            or first.get("abstract"),
            18000,
        ).strip()
        raw_atts = first.get("attachments")
        if not isinstance(raw_atts, list):
            raw_atts = []
        attachments: list[dict[str, Any]] = []

        def _is_pdf_name(name: str) -> bool:
            low_name = name.lower().strip()
            if not low_name or "." not in low_name:
                return True
            return low_name.endswith(".pdf")

        for a in raw_atts[:8]:
            if not isinstance(a, dict):
                continue
            fname = string(a.get("filename") or a.get("name"), 200).strip()
            att_id = string(
                a.get("attach_obj_id") or a.get("OBJID") or a.get("objId") or a.get("id"),
                64,
            ).strip()
            is_pdf = _is_pdf_name(fname)
            ext_url = safe_url(a.get("url") or a.get("download_url"))
            preview_url = ext_url if is_pdf else None
            download_url = ext_url
            if is_pdf and not preview_url and att_id and _m._ATTACH_ID_RE.fullmatch(att_id):
                preview_url = _m._zhiqiu_pdf_preview_url(att_id, fname, download=False)
                download_url = _m._zhiqiu_pdf_preview_url(att_id, fname, download=True)
            attachments.append(
                {
                    "attach_obj_id": att_id or None,
                    "filename": fname,
                    "is_pdf": is_pdf,
                    "url": preview_url,
                    "download_url": download_url,
                    "pages": a.get("pages") if isinstance(a.get("pages"), int) else None,
                    "size_bytes": (
                        a.get("size_bytes") if isinstance(a.get("size_bytes"), int) else None
                    ),
                }
            )
        # Put PDF attachments first so preview and attachment list prioritize the main report PDF
        attachments.sort(key=lambda a: (0 if a.get("is_pdf") else 1))
        top_attach_id = string(first.get("attach_obj_id"), 64).strip()
        has_pdf_att = any(a.get("is_pdf") and a.get("attach_obj_id") for a in attachments)
        if (
            not has_pdf_att
            and top_attach_id
            and _m._ATTACH_ID_RE.fullmatch(top_attach_id)
            and not any(a.get("attach_obj_id") == top_attach_id for a in attachments)
        ):
            attachments.insert(
                0,
                {
                    "attach_obj_id": top_attach_id,
                    "filename": f"report_{top_attach_id}.pdf",
                    "is_pdf": True,
                    "url": _m._zhiqiu_pdf_preview_url(top_attach_id, download=False),
                    "download_url": _m._zhiqiu_pdf_preview_url(top_attach_id, download=True),
                    "pages": None,
                    "size_bytes": None,
                },
            )
        pdf_url = next(
            (a["url"] for a in attachments if a.get("is_pdf") and a.get("url")), None
        ) or safe_url(first.get("pdf_url") or first.get("url"))
        primary_attach_id = next(
            (a["attach_obj_id"] for a in attachments if a.get("is_pdf") and a.get("attach_obj_id")),
            None,
        ) or (
            top_attach_id
            if _m._ATTACH_ID_RE.fullmatch(top_attach_id)
            and not any(
                a.get("attach_obj_id") == top_attach_id and not a.get("is_pdf") for a in attachments
            )
            else None
        )
        raw_analysts = first.get("analysts")
        if not isinstance(raw_analysts, list):
            raw_analysts = []
        analysts = [
            string(a.get("name"), 40).strip()
            for a in raw_analysts[:6]
            if isinstance(a, dict) and string(a.get("name"), 40).strip()
        ]
        raw_speakers = first.get("speakers")
        if not isinstance(raw_speakers, list):
            raw_speakers = []
        raw_qa = first.get("qa")
        sections: list[dict[str, str]] = []
        for sp in raw_speakers[:12]:
            if isinstance(sp, dict):
                sp_name = string(sp.get("speaker") or sp.get("name"), 80)
                sp_text = string(sp.get("content") or sp.get("text"), 2400)
                if sp_text:
                    sections.append({"title": sp_name or "发言纪要", "text": sp_text})
        if isinstance(raw_qa, list):
            for qa in raw_qa[:12]:
                if isinstance(qa, dict):
                    q_text = string(qa.get("question") or qa.get("q"), 300)
                    a_text = string(qa.get("answer") or qa.get("a"), 2400)
                    if q_text or a_text:
                        sections.append(
                            {
                                "title": f"Q：{q_text}" if q_text else "问答记录",
                                "text": a_text,
                            }
                        )
        elif isinstance(raw_qa, str) and raw_qa.strip():
            sections.append({"title": "问答记录", "text": string(raw_qa, 6000)})
        return {
            "status": "ready" if (content or sections or attachments) else "empty",
            "title": string(first.get("title"), 240),
            "body": content,
            "sections": sections,
            "attachments": attachments,
            "attach_obj_id": primary_attach_id,
            "analysts": analysts,
            "pdf_url": pdf_url,
            "note": (
                ""
                if (content or sections or attachments)
                else "暂未返回正文，可带入 Harness 检索或稍后重试。"
            ),
        }
    except Exception as exc:  # noqa: BLE001
        _m.log.warning("research_insights_zhiqiu_detail_failed", error_type=type(exc).__name__)
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "知丘正文暂时不可读取，请稍后重试。",
        }


async def _read_gjresearch_detail(research: Any, clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    datahub = getattr(research, "datahub", None)
    if datahub is None or not hasattr(datahub, "query_system"):
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "国金研报读取通道未就绪。",
        }
    rep_src = "domestic"
    actual_id = clean_id
    if ":" in clean_id:
        prefix, rest = clean_id.split(":", 1)
        if prefix in {"domestic", "foreign"} and rest:
            rep_src, actual_id = prefix, rest
    try:
        res = await asyncio.wait_for(
            datahub.query_system(
                "discovery",
                "read_research_report",
                {
                    "source": "gjresearch",
                    "report_id": actual_id,
                    "report_source": rep_src,
                },
                refresh=False,
            ),
            timeout=18.0,
        )
        rows = _extract_detail_rows(datahub, res, limit=5)
        first = rows[0] if rows else {}
        content = string(
            first.get("markdown")
            or first.get("content")
            or first.get("text")
            or first.get("summary")
            or first.get("abstract"),
            24000,
        ).strip()
        return {
            "status": "ready" if content else "empty",
            "title": string(first.get("title"), 240),
            "body": content,
            "sections": [],
            "pdf_url": safe_url(first.get("url")),
            "note": "" if content else "国金研报暂未返回正文，可带入 Harness 检索。",
        }
    except Exception as exc:  # noqa: BLE001
        _m.log.warning("research_insights_gjresearch_detail_failed", error_type=type(exc).__name__)
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "国金研报全文暂时不可读取，请稍后重试。",
        }


def _read_zhiqiu_investor_detail(clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    has_att = bool(_m._ATTACH_ID_RE.fullmatch(clean_id))
    preview_url = (
        _m._zhiqiu_pdf_preview_url(
            clean_id, f"investor_{clean_id}.pdf", kind="investor", download=False
        )
        if has_att
        else None
    )
    download_url = (
        _m._zhiqiu_pdf_preview_url(
            clean_id, f"investor_{clean_id}.pdf", kind="investor", download=True
        )
        if has_att
        else None
    )
    attachments = (
        [
            {
                "attach_obj_id": clean_id,
                "filename": f"investor_{clean_id}.pdf",
                "url": preview_url,
                "download_url": download_url,
                "pages": None,
                "size_bytes": None,
            }
        ]
        if has_att
        else []
    )
    return {
        "status": "ready" if has_att else "empty",
        "title": "",
        "body": "",
        "sections": [],
        "attachments": attachments,
        "attach_obj_id": clean_id if has_att else None,
        "pdf_url": preview_url,
        "note": "" if has_att else "该调研记录暂无可预览 PDF 附件。",
    }


async def _read_quant_paper_detail(research: Any, clean_id: str) -> dict[str, Any]:
    import app.research_web.research_insights as _m

    datahub = getattr(research, "datahub", None)
    if datahub is None or not hasattr(datahub, "query_system"):
        return {
            "status": "empty",
            "body": "",
            "sections": [],
            "note": "量化论文知识图谱通道未就绪，可直接点击原文链接或带入 Harness 研读。",
        }
    try:
        res = await asyncio.wait_for(
            datahub.query_system(
                "discovery",
                "search_quant_papers",
                {"view": "concepts", "paper_id": clean_id, "limit": 30},
                refresh=False,
            ),
            timeout=12.0,
        )
        rows = _extract_detail_rows(datahub, res, limit=30)
        grouped: dict[str, list[str]] = {}
        for row in rows:
            cname = string(row.get("concept_name") or row.get("concept_key"), 120).strip()
            ctype = string(row.get("concept_type"), 48).strip() or "核心概念"
            conf = row.get("confidence")
            if not cname:
                continue
            label = (
                f"{cname}（置信度 {float(conf):.2f}）" if isinstance(conf, (int, float)) else cname
            )
            grouped.setdefault(ctype, []).append(label)
        sections = [
            {"title": f"知识图谱 · {ctype}", "text": "、".join(items[:20])}
            for ctype, items in grouped.items()
        ]
        return {
            "status": "ready" if sections else "empty",
            "title": "",
            "body": "",
            "sections": sections,
            "pdf_url": None,
            "note": (
                ""
                if sections
                else "该论文暂未抽取图谱概念标签，可点击右上角原文链接查看完整论文，或一键带入 Harness 拆解公式与复现思路。"
            ),
        }
    except Exception as exc:  # noqa: BLE001
        _m.log.warning(
            "research_insights_quant_paper_detail_failed",
            paper_id=clean_id,
            error_type=type(exc).__name__,
        )
        return {
            "status": "unavailable",
            "body": "",
            "sections": [],
            "note": "暂未能读取论文知识图谱标签，可点击原文链接或带入 Harness 研读。",
        }


def _read_local_dossier_detail(research: Any, clean_id: str) -> dict[str, Any]:
    row = None
    dossier_svc = getattr(research, "dossiers", None)
    if dossier_svc is not None and hasattr(dossier_svc, "get"):
        try:
            row = dossier_svc.get(clean_id)
        except Exception:  # noqa: BLE001
            row = None
    if not isinstance(row, dict):
        store = getattr(research, "store", None)
        dossiers = (getattr(store, "data", None) or {}).get("dossiers") or {}
        row = dossiers.get(clean_id) if isinstance(dossiers, dict) else None
    if not isinstance(row, dict):
        return {
            "status": "empty",
            "body": "",
            "sections": [],
            "note": "未找到该本地研究档案。",
        }
    sections = [
        {
            "title": f"[{string(rec.get('kind'), 24)}] {string(rec.get('title'), 160)}",
            "text": string(rec.get("body"), 2000),
        }
        for rec in (row.get("records") or [])[:20]
        if isinstance(rec, dict)
    ]
    return {
        "status": "ready" if sections else "empty",
        "title": string(row.get("title"), 240),
        "body": "",
        "sections": sections,
        "pdf_url": None,
        "note": "" if sections else "该研究档案暂无结构化观点记录。",
    }


class InsightsDetailMixin:
    """Mixin implementing ResearchInsightsService.read_detail."""

    _lock: asyncio.Lock
    _detail_cache: dict[str, tuple[float, dict[str, Any]]]

    async def read_detail(self, research: Any, *, kind: str, doc_id: str) -> dict[str, Any]:
        import app.research_web.research_insights as _m

        clean_id = string(doc_id, 160).strip()
        if not clean_id:
            return {"status": "empty", "body": "", "sections": [], "note": "缺少文档标识。"}

        cache_key = f"{kind}:{clean_id}"
        async with self._lock:
            cached = self._detail_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < _m.DETAIL_CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        result: dict[str, Any] = {"status": "empty", "body": "", "sections": [], "note": ""}

        if kind == "eastmoney_announcement":
            result = await _read_eastmoney_announcement_detail(research, clean_id)
        elif kind == "datahub_report":
            result = await _read_datahub_report_detail(research, clean_id)
        elif kind == "golddata_report":
            result = await _read_golddata_report_detail(research, clean_id)
        elif kind in {"wechat", "zhiqiu_wechat"}:
            result = await _read_wechat_detail(research, clean_id)
        elif kind in {"zhiqiu_report", "zhiqiu_meeting"}:
            result = await _read_zhiqiu_detail(research, kind, clean_id)
        elif kind == "gjresearch_report":
            result = await _read_gjresearch_detail(research, clean_id)
        elif kind == "zhiqiu_investor":
            result = _read_zhiqiu_investor_detail(clean_id)
        elif kind == "quant_paper":
            result = await _read_quant_paper_detail(research, clean_id)
        elif kind == "local_dossier":
            result = _read_local_dossier_detail(research, clean_id)

        if result.get("status") == "ready":
            async with self._lock:
                self._detail_cache[cache_key] = (time.monotonic(), result)
                if len(self._detail_cache) > 40:
                    self._detail_cache.pop(next(iter(self._detail_cache)))
        return copy.deepcopy(result)
