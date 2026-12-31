"""PDF preview, DocQA, and research chart media mixin for ResearchInsightsService."""

from __future__ import annotations

import asyncio
import copy
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from ..discovery.sources import stamp, string


class InsightsMediaMixin:
    """Mixin implementing PDF, DocQA, and chart search/image/excel methods."""

    _lock: asyncio.Lock
    _pdf_cache: dict[str, tuple[float, bytes]]
    _docqa_cache: dict[str, tuple[float, dict[str, Any]]]
    _chart_search_cache: dict[str, tuple[float, dict[str, Any]]]
    _chart_image_cache: dict[str, tuple[float, tuple[bytes, str]]]
    _chart_excel_cache: dict[str, tuple[float, tuple[bytes, str, str]]]

    async def read_pdf_bytes(self, research: Any, *, attach_id: str, kind: str = "report") -> bytes:
        import app.research_web.research_insights as _m

        clean_id = string(attach_id, 64).strip()
        if not clean_id or not _m._ATTACH_ID_RE.fullmatch(clean_id):
            raise _m.StoreError("研报附件编号无效", "invalid_attach_id", 400)
        clean_kind = "investor" if kind == "investor" else "report"
        pdf_cache_key = f"{clean_kind}:{clean_id}"

        async with self._lock:
            cached = self._pdf_cache.get(pdf_cache_key)
            if cached and time.monotonic() - cached[0] < _m.DETAIL_CACHE_SECONDS:
                return cached[1]

        datahub = getattr(research, "datahub", None)
        snapshots = getattr(datahub, "snapshots", None)
        if (
            datahub is None
            or not hasattr(datahub, "query_system")
            or snapshots is None
            or not hasattr(snapshots, "read_system_raw")
        ):
            raise _m.StoreError("研报 PDF 下载通道未就绪", "pdf_channel_unavailable", 503)

        try:
            if clean_kind == "investor":
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "query_external_dataset",
                        {
                            "source": "zhiqiu_transcript",
                            "dataset": "investor_pdf",
                            "arguments_json": {"report_id": clean_id},
                        },
                        refresh=False,
                    ),
                    timeout=25.0,
                )
            else:
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "read_research_report",
                        {"source": "zhiqiu", "view": "pdf", "report_id": clean_id},
                        refresh=False,
                    ),
                    timeout=25.0,
                )
        except TimeoutError as exc:
            _m.log.warning("research_insights_pdf_timeout", attach_id=clean_id, kind=clean_kind)
            raise _m.StoreError(
                "原版 PDF 下载超时，请稍后重试", "pdf_download_timeout", 504
            ) from exc
        except _m.StoreError:
            raise
        except Exception as exc:
            _m.log.warning(
                "research_insights_pdf_query_failed",
                attach_id=clean_id,
                kind=clean_kind,
                error_type=type(exc).__name__,
            )
            raise _m.StoreError(
                "原版 PDF 暂时不可读取，请稍后重试", "pdf_download_failed", 502
            ) from exc

        if not isinstance(res, dict) or _m.is_quiet_hours_failure(None, res):
            raise _m.StoreError(
                "知丘处于夜间静默窗口（22:30–07:30），07:30 后可预览原版 PDF",
                "pdf_quiet_hours",
                503,
            )
        if not res.get("data_success"):
            _m.log.warning(
                "research_insights_pdf_data_unsuccessful",
                attach_id=clean_id,
                kind=clean_kind,
                status=res.get("status"),
            )
            raise _m.StoreError("当前账号暂未获取到该 PDF 原件", "pdf_unavailable", 502)

        dataset_id = res.get("dataset_id")
        if not isinstance(dataset_id, str) or not dataset_id:
            raise _m.StoreError("未生成有效的 PDF 缓存快照", "pdf_snapshot_missing", 502)

        try:
            pdf_bytes = snapshots.read_system_raw("discovery", dataset_id, "raw-0001.bin")
        except Exception as exc:
            _m.log.warning(
                "research_insights_pdf_snapshot_read_failed",
                attach_id=clean_id,
                kind=clean_kind,
                dataset_id=dataset_id,
                error_type=type(exc).__name__,
            )
            raise _m.StoreError("PDF 缓存校验读取失败", "pdf_snapshot_unreadable", 502) from exc

        if not pdf_bytes or b"%PDF" not in pdf_bytes[:16]:
            _m.log.warning(
                "research_insights_pdf_magic_invalid",
                attach_id=clean_id,
                kind=clean_kind,
                size_bytes=len(pdf_bytes) if pdf_bytes else 0,
            )
            raise _m.StoreError("返回文件不是有效的 PDF 文档", "pdf_invalid_payload", 502)

        async with self._lock:
            self._pdf_cache[pdf_cache_key] = (time.monotonic(), pdf_bytes)
            if len(self._pdf_cache) > _m.PDF_CACHE_MAX_ITEMS:
                self._pdf_cache.pop(next(iter(self._pdf_cache)))

        _m.log.info(
            "research_insights_pdf_served",
            attach_id=clean_id,
            kind=clean_kind,
            size_bytes=len(pdf_bytes),
        )
        return pdf_bytes

    async def ask_docqa(self, research: Any, *, attach_id: str, question: str) -> dict[str, Any]:
        import app.research_web.research_insights as _m

        clean_id = string(attach_id, 64).strip()
        clean_q = string(question, 500).strip()
        if not clean_id or not _m._ATTACH_ID_RE.fullmatch(clean_id):
            raise _m.StoreError("研报附件编号无效", "invalid_attach_id", 400)
        if not clean_q:
            raise _m.StoreError("请输入要向该研报提问的问题", "docqa_question_required", 400)

        cache_key = f"{clean_id}:{clean_q}"
        async with self._lock:
            cached = self._docqa_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < _m.DETAIL_CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        datahub = getattr(research, "datahub", None)
        if datahub is None or not hasattr(datahub, "query_system"):
            raise _m.StoreError("研报 AI 问答通道未就绪", "docqa_channel_unavailable", 503)

        def _extract_docqa_answer(payload_res: dict[str, Any]) -> str:
            rows: list[dict[str, Any]] = []
            if isinstance(payload_res.get("rows"), list):
                rows = [r for r in payload_res["rows"] if isinstance(r, dict)]
            elif (
                isinstance(payload_res.get("dataset_id"), str)
                and payload_res["dataset_id"]
                and hasattr(datahub, "rows")
            ):
                page = datahub.rows("discovery", payload_res["dataset_id"], 0, 5)
                rows = list(page.get("items") or []) if isinstance(page, dict) else []
            elif isinstance(payload_res.get("sample"), list):
                rows = [r for r in payload_res["sample"] if isinstance(r, dict)]
            first = rows[0] if rows else {}
            return string(
                first.get("answer") or first.get("content") or first.get("text"), 8000
            ).strip()

        answer = ""
        for attempt, force_refresh in enumerate((False, True)):
            try:
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "read_research_report",
                        {
                            "source": "zhiqiu",
                            "view": "docqa",
                            "report_id": clean_id,
                            "question": clean_q,
                        },
                        refresh=force_refresh,
                    ),
                    timeout=40.0,
                )
            except TimeoutError as exc:
                _m.log.warning(
                    "research_insights_docqa_timeout", attach_id=clean_id, attempt=attempt + 1
                )
                raise _m.StoreError("研报 AI 问答超时，请稍后重试", "docqa_timeout", 504) from exc
            except _m.StoreError:
                raise
            except Exception as exc:
                _m.log.warning(
                    "research_insights_docqa_failed",
                    attach_id=clean_id,
                    attempt=attempt + 1,
                    error_type=type(exc).__name__,
                )
                raise _m.StoreError(
                    "研报 AI 问答调用失败，请稍后重试", "docqa_failed", 502
                ) from exc

            if not isinstance(res, dict) or _m.is_quiet_hours_failure(None, res):
                raise _m.StoreError(
                    "知丘处于夜间静默窗口（22:30–07:30），07:30 后可使用研报问答",
                    "docqa_quiet_hours",
                    503,
                )

            answer = _extract_docqa_answer(res)
            if answer:
                break
            if attempt == 0:
                _m.log.info("research_insights_docqa_empty_retry", attach_id=clean_id)
                await asyncio.sleep(0.5)

        if not answer:
            raise _m.StoreError(
                "上游未返回该研报的问答内容，可改用右侧 AI 提炼要点", "docqa_empty", 502
            )

        payload = {
            "status": "ready",
            "attach_id": clean_id,
            "question": clean_q,
            "answer": answer,
        }
        async with self._lock:
            self._docqa_cache[cache_key] = (time.monotonic(), payload)
            if len(self._docqa_cache) > 32:
                self._docqa_cache.pop(next(iter(self._docqa_cache)))
        _m.log.info("research_insights_docqa_completed", attach_id=clean_id, answer_len=len(answer))
        return copy.deepcopy(payload)

    async def search_charts(
        self,
        research: Any,
        *,
        query: str,
        limit: int = 24,
        refresh: bool = False,
    ) -> dict[str, Any]:
        import app.research_web.research_insights as _m

        clean_q = string(query, 120).strip()
        if not clean_q:
            raise _m.StoreError("请输入要检索的研报图表关键词", "chart_query_required", 400)
        safe_limit = max(1, min(int(limit or 24), 48))
        cache_key = f"{clean_q}:{safe_limit}"

        if not refresh:
            async with self._lock:
                cached = self._chart_search_cache.get(cache_key)
                if cached and time.monotonic() - cached[0] < _m.CACHE_SECONDS:
                    return copy.deepcopy(cached[1])

        datahub = getattr(research, "datahub", None)
        if datahub is None or not hasattr(datahub, "query_system"):
            raise _m.StoreError("研报图表检索通道未就绪", "chart_channel_unavailable", 503)

        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "chart",
                        "arguments_json": {"query": clean_q, "limit": safe_limit},
                    },
                    refresh=refresh,
                ),
                timeout=22.0,
            )
        except TimeoutError as exc:
            _m.log.warning("research_insights_chart_search_timeout", query=clean_q)
            raise _m.StoreError(
                "研报图表检索超时，请稍后重试", "chart_search_timeout", 504
            ) from exc
        except _m.StoreError:
            raise
        except Exception as exc:
            _m.log.warning(
                "research_insights_chart_search_failed",
                query=clean_q,
                error_type=type(exc).__name__,
            )
            raise _m.StoreError("研报图表检索失败，请稍后重试", "chart_search_failed", 502) from exc

        now_iso = datetime.now(UTC).isoformat()
        if not isinstance(res, dict) or _m.is_quiet_hours_failure(None, res):
            return {
                "items": [],
                "total": 0,
                "query": clean_q,
                "status": "quiet_hours",
                "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可检索研报图表。",
                "retrieved_at": now_iso,
            }

        rows: list[dict[str, Any]] = []
        if isinstance(res.get("rows"), list):
            rows = [r for r in res["rows"] if isinstance(r, dict)]
        elif (
            isinstance(res.get("dataset_id"), str)
            and res["dataset_id"]
            and hasattr(datahub, "rows")
        ):
            page = datahub.rows("discovery", res["dataset_id"], 0, safe_limit)
            rows = list(page.get("items") or []) if isinstance(page, dict) else []
        elif isinstance(res.get("sample"), list):
            rows = [r for r in res["sample"] if isinstance(r, dict)]

        items: list[dict[str, Any]] = []
        seen_pics: set[str] = set()
        for row in rows[:safe_limit]:
            pic_id = string(row.get("pic_id") or row.get("pic"), 64).strip()
            if not pic_id or not _m._ATTACH_ID_RE.fullmatch(pic_id) or pic_id in seen_pics:
                continue
            seen_pics.add(pic_id)
            src_doc_id = string(row.get("source_doc_id") or row.get("doc_id"), 64).strip()
            if src_doc_id and not _m._ATTACH_ID_RE.fullmatch(src_doc_id):
                src_doc_id = ""
            title = string(row.get("title"), 240).strip() or f"研报图表 {pic_id}"
            org = string(row.get("org"), 80).strip() or "卖方研报"
            raw_authors = row.get("authors")
            if not isinstance(raw_authors, list):
                raw_authors = []
            authors = [string(a, 40).strip() for a in raw_authors[:5] if string(a, 40).strip()]
            doc_category = string(row.get("doc_category"), 60).strip()
            published_at = stamp(row.get("published_at"))
            preview_url = (
                f"/api/research/discovery/research-charts/image?pic_id={quote(pic_id, safe='')}"
                + (f"&doc_id={quote(src_doc_id, safe='')}" if src_doc_id else "")
            )
            excel_url = (
                f"/api/research/discovery/research-charts/excel?pic_id={quote(pic_id, safe='')}"
                f"&filename={quote(title[:80], safe='')}"
            )
            items.append(
                {
                    "chart_id": string(row.get("chart_id"), 64).strip() or pic_id,
                    "pic_id": pic_id,
                    "source_doc_id": src_doc_id or None,
                    "title": title,
                    "org": org,
                    "authors": authors,
                    "doc_category": doc_category,
                    "published_at": published_at,
                    "preview_url": preview_url,
                    "excel_download_url": excel_url,
                    "source_channel": "zhiqiu",
                    "source_label": _m._CHANNEL_LABELS["zhiqiu"],
                }
            )

        payload = {
            "items": items,
            "total": len(items),
            "query": clean_q,
            "status": "ready" if items else "empty",
            "note": (
                ""
                if items
                else f"未找到与「{clean_q}」匹配的研报图表，可尝试更通用的行业或指标关键词。"
            ),
            "retrieved_at": now_iso,
        }
        async with self._lock:
            self._chart_search_cache[cache_key] = (time.monotonic(), payload)
            if len(self._chart_search_cache) > 24:
                self._chart_search_cache.pop(next(iter(self._chart_search_cache)))
        _m.log.info("research_insights_chart_search_ok", query=clean_q, count=len(items))
        return copy.deepcopy(payload)

    async def read_chart_image_bytes(
        self, research: Any, *, pic_id: str, doc_id: str = ""
    ) -> tuple[bytes, str]:
        import app.research_web.research_insights as _m

        clean_pic = string(pic_id, 64).strip()
        clean_doc = string(doc_id, 64).strip()
        if not clean_pic or not _m._ATTACH_ID_RE.fullmatch(clean_pic):
            raise _m.StoreError("图表编号无效", "invalid_chart_pic_id", 400)
        if clean_doc and not _m._ATTACH_ID_RE.fullmatch(clean_doc):
            clean_doc = ""
        cache_key = f"{clean_pic}:{clean_doc}"

        async with self._lock:
            cached = self._chart_image_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < _m.DETAIL_CACHE_SECONDS:
                return cached[1]

        datahub = getattr(research, "datahub", None)
        snapshots = getattr(datahub, "snapshots", None)
        if (
            datahub is None
            or not hasattr(datahub, "query_system")
            or snapshots is None
            or not hasattr(snapshots, "read_system_raw")
        ):
            raise _m.StoreError("图表图片通道未就绪", "chart_image_channel_unavailable", 503)

        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "chart_image",
                        "arguments_json": {"report_id": clean_pic, "query": clean_doc},
                    },
                    refresh=False,
                ),
                timeout=22.0,
            )
        except TimeoutError as exc:
            _m.log.warning("research_insights_chart_image_timeout", pic_id=clean_pic)
            raise _m.StoreError("图表原图加载超时，请稍后重试", "chart_image_timeout", 504) from exc
        except _m.StoreError:
            raise
        except Exception as exc:
            _m.log.warning(
                "research_insights_chart_image_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise _m.StoreError("图表原图暂时不可读取", "chart_image_failed", 502) from exc

        if not isinstance(res, dict) or _m.is_quiet_hours_failure(None, res):
            raise _m.StoreError("知丘处于夜间静默窗口（22:30–07:30）", "chart_quiet_hours", 503)
        dataset_id = res.get("dataset_id")
        if not res.get("data_success") or not isinstance(dataset_id, str) or not dataset_id:
            raise _m.StoreError("暂未获取到该图表原图", "chart_image_unavailable", 502)

        try:
            img_bytes = snapshots.read_system_raw("discovery", dataset_id, "raw-0001.bin")
        except Exception as exc:
            _m.log.warning(
                "research_insights_chart_image_snapshot_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise _m.StoreError("图表原图缓存校验读取失败", "chart_image_unreadable", 502) from exc

        # Strictly sniff raster image magic bytes; never serve HTML/SVG
        media_type = ""
        if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            media_type = "image/png"
        elif img_bytes.startswith(b"\xff\xd8\xff"):
            media_type = "image/jpeg"
        elif img_bytes.startswith((b"GIF87a", b"GIF89a")):
            media_type = "image/gif"
        elif len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
            media_type = "image/webp"
        if not media_type:
            _m.log.warning(
                "research_insights_chart_image_magic_invalid",
                pic_id=clean_pic,
                size_bytes=len(img_bytes) if img_bytes else 0,
            )
            raise _m.StoreError("返回内容不是有效的图片格式", "chart_image_invalid_payload", 502)

        result_pair = (img_bytes, media_type)
        async with self._lock:
            self._chart_image_cache[cache_key] = (time.monotonic(), result_pair)
            if len(self._chart_image_cache) > 48:
                self._chart_image_cache.pop(next(iter(self._chart_image_cache)))
        return result_pair

    async def read_chart_excel_bytes(self, research: Any, *, pic_id: str) -> tuple[bytes, str, str]:
        import app.research_web.research_insights as _m

        clean_pic = string(pic_id, 64).strip()
        if not clean_pic or not _m._ATTACH_ID_RE.fullmatch(clean_pic):
            raise _m.StoreError("图表编号无效", "invalid_chart_pic_id", 400)

        async with self._lock:
            cached = self._chart_excel_cache.get(clean_pic)
            if cached and time.monotonic() - cached[0] < _m.DETAIL_CACHE_SECONDS:
                return cached[1]

        datahub = getattr(research, "datahub", None)
        snapshots = getattr(datahub, "snapshots", None)
        if (
            datahub is None
            or not hasattr(datahub, "query_system")
            or snapshots is None
            or not hasattr(snapshots, "read_system_raw")
        ):
            raise _m.StoreError("图表 Excel 下载通道未就绪", "chart_excel_channel_unavailable", 503)

        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "chart_excel",
                        "arguments_json": {"report_id": clean_pic},
                    },
                    refresh=False,
                ),
                timeout=22.0,
            )
        except TimeoutError as exc:
            _m.log.warning("research_insights_chart_excel_timeout", pic_id=clean_pic)
            raise _m.StoreError(
                "图表 Excel 下载超时，请稍后重试", "chart_excel_timeout", 504
            ) from exc
        except _m.StoreError as exc:
            if "quiet" in str(getattr(exc, "code", "")).lower():
                raise
            _m.log.warning(
                "research_insights_chart_excel_store_error",
                pic_id=clean_pic,
                code=getattr(exc, "code", ""),
            )
            raise _m.StoreError(
                "该图表暂未提供可下载的原始 Excel 数据表", "chart_excel_unavailable", 404
            ) from exc
        except Exception as exc:
            _m.log.warning(
                "research_insights_chart_excel_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise _m.StoreError(
                "该图表暂未提供可下载的原始 Excel 数据表", "chart_excel_unavailable", 502
            ) from exc

        if not isinstance(res, dict) or _m.is_quiet_hours_failure(None, res):
            raise _m.StoreError("知丘处于夜间静默窗口（22:30–07:30）", "chart_quiet_hours", 503)
        dataset_id = res.get("dataset_id")
        if not res.get("data_success") or not isinstance(dataset_id, str) or not dataset_id:
            raise _m.StoreError("该图表暂未附带原始 Excel 数据表", "chart_excel_unavailable", 404)

        try:
            excel_bytes = snapshots.read_system_raw("discovery", dataset_id, "raw-0001.bin")
        except Exception as exc:
            _m.log.warning(
                "research_insights_chart_excel_snapshot_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise _m.StoreError("图表 Excel 缓存读取失败", "chart_excel_unreadable", 502) from exc

        if not excel_bytes:
            raise _m.StoreError("该图表暂未附带原始 Excel 数据表", "chart_excel_empty", 404)

        head = excel_bytes[:16]
        if head.startswith(b"PK\x03\x04"):
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ext = ".xlsx"
        elif head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            media_type = "application/vnd.ms-excel"
            ext = ".xls"
        else:
            head_low = excel_bytes[:64].lstrip().lower()
            if head_low.startswith((b"<html", b"<!doctype", b"{", b"[")):
                _m.log.warning(
                    "research_insights_chart_excel_non_spreadsheet",
                    pic_id=clean_pic,
                    size_bytes=len(excel_bytes),
                )
                raise _m.StoreError("该图表暂未附带原始 Excel 数据表", "chart_excel_not_found", 404)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ext = ".xlsx"

        result_triple = (excel_bytes, media_type, ext)
        async with self._lock:
            self._chart_excel_cache[clean_pic] = (time.monotonic(), result_triple)
            if len(self._chart_excel_cache) > 24:
                self._chart_excel_cache.pop(next(iter(self._chart_excel_cache)))
        _m.log.info(
            "research_insights_chart_excel_served",
            pic_id=clean_pic,
            size_bytes=len(excel_bytes),
            ext=ext,
        )
        return result_triple
