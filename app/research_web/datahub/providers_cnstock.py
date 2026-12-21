"""Read Market Pulse's published SQLite archive. Never invoke its collector."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from datetime import date

from core.observability import get_logger

from . import catalog
from .contracts import CNSTOCK_SOURCE, BusinessQuery
from .providers import ProviderError, Result

log = get_logger(__name__)


def _filters(query: BusinessQuery):
    p = query.parameters
    if (
        query.capability != "search_news"
        or query.source != CNSTOCK_SOURCE
        or query.as_of is not None
        or p.keys()
        - {"dataset", "query", "entity", "channel", "limit", "top_k", "start_date", "end_date"}
        or p.get("dataset", "all") not in ("all", "news", "flash")
    ):
        raise ProviderError("cnstock_unsupported_query")
    limit = p.get("top_k", p.get("limit", 30))
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ProviderError("cnstock_invalid_limit")
    args: dict = {"limit": limit + 1, "kind": p.get("dataset", "all")}
    for key in ("query", "entity", "channel", "start_date", "end_date"):
        value = p.get(key, "")
        if not isinstance(value, str) or len(value) > 256:
            raise ProviderError("cnstock_invalid_filter")
        args[key] = value.strip()
    try:
        for key in ("start_date", "end_date"):
            if args[key]:
                args[key] = date.fromisoformat(args[key]).isoformat()
        if args["end_date"] and args["start_date"] > args["end_date"]:
            raise ValueError
    except ValueError as exc:
        raise ProviderError("cnstock_invalid_date") from exc
    return args


# Legacy records only store the channel in the Markdown header. Never open
# row-supplied file paths or use the relative publication label as an instant.
_SQL = """
WITH posts AS (
 SELECT url_hash AS id,title,url AS source_url,ingested_at,body_coverage,
        CASE WHEN julianday(published_at) IS NOT NULL AND published_at LIKE '____-__-__%'
             THEN published_at END AS published_at,
        published_at AS publication_label,
        substr(content_md,instr(content_md,char(10)||char(10)) + length(char(10)||char(10)||'- 频道：上海证券报·')) AS tail
 FROM kol_posts WHERE platform='cnstock' AND kol_id='direct_cnstock'
 AND content_md LIKE '# %' AND instr(content_md,char(10)||char(10))>0
 AND instr(content_md,char(10)||char(10)||'- 频道：上海证券报·')=instr(content_md,char(10)||char(10))
), docs AS (
 SELECT *,substr(tail,1,instr(tail,char(10))-1) AS channel,
        substr(tail,instr(tail,char(10)||char(10))+2) AS content,
        date(coalesce(published_at,ingested_at),'+8 hours') AS day
 FROM posts WHERE instr(tail,char(10)||char(10))>0
), classified AS (
 SELECT *, CASE WHEN channel IN ('快讯','快讯·公司','盯盘') THEN 'flash' ELSE 'news' END AS content_type
 FROM docs
)
SELECT id,title,source_url,ingested_at,body_coverage,published_at,publication_label,channel,content,content_type
FROM classified WHERE (:kind='all' OR content_type=:kind)
 AND (:channel='' OR channel=:channel)
 AND (:start_date='' OR day>=:start_date) AND (:end_date='' OR day<=:end_date)
 AND instr(lower(title||char(10)||content),lower(:query))>0
 AND instr(lower(title||char(10)||content),lower(:entity))>0
ORDER BY julianday(coalesce(published_at,ingested_at)) DESC,id LIMIT :limit
"""


def fetch(query: BusinessQuery) -> Result:
    args = _filters(query)
    result = Result(provider_id=query.source, source_url="https://www.cnstock.com/")
    try:
        with closing(
            sqlite3.connect(catalog.CNSTOCK_ARCHIVE.as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            deadline = time.monotonic() + 5
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
            db.execute("BEGIN")
            state = db.execute(
                "SELECT status,last_ok_at,updated_at FROM sources_registry WHERE source_id='cnstock_depth'"
            ).fetchone()
            rows = db.execute(_SQL, args).fetchall()
    except (OSError, sqlite3.Error) as exc:
        log.warning("cnstock_archive_unavailable", reason=type(exc).__name__)
        result.limitations.append("cnstock_archive_unavailable")
        return result
    result.metadata = {
        "archive_only": True,
        "collector_status": state["status"] if state else "unknown",
        "last_ok_at": state["last_ok_at"] if state else None,
        "last_attempt_at": state["updated_at"] if state else None,
    }
    result.as_of = result.metadata["last_ok_at"]
    result.limitations.append(
        "本地归档，非实时。缺少绝对发布时间时按上海时区入库日期筛选。股票代码仅作文本匹配。"
    )
    if result.metadata["collector_status"] != "ok":
        result.limitations.append("采集状态异常或未知，历史数据可能过期。")
    result.pages_fetched = 1
    result.pagination_complete = len(rows) < args["limit"]
    if not result.pagination_complete:
        result.limitations.append("已达到查询条数上限。")
    for row in rows[: args["limit"] - 1]:
        item = dict(
            row,
            source=query.source,
            doc_type="news_flash" if row["content_type"] == "flash" else "news",
            date_basis="published_at" if row["published_at"] else "ingested_at",
        )
        result.rows.append(item)
    result.status = "snapshot" if result.rows else "empty"
    if not result.rows:
        result.limitations.append("本地归档暂无匹配记录，不代表市场没有相关资讯。")
    result.fields = (
        {key: {"unit": None, "currency": None} for key in result.rows[0]} if result.rows else {}
    )
    raw = json.dumps(
        {"rows": result.rows, "metadata": result.metadata}, ensure_ascii=False
    ).encode()
    result.raw = [raw]
    result.raw_bytes = len(raw)
    return result
