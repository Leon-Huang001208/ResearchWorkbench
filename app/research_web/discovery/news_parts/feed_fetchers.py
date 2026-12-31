"""HTTP fetch helpers and per-source feed adapters for News Center."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from ..sources import safe_url
from .constants import (
    GLH_PREFIX_RE,
    PREFIX_BRACKET_RE,
    SHANGHAI_TZ,
    UA,
    MediaFeedSpec,
    _cls_sign,
    _endpoint_url,
    _parse_ts_ms,
    _split_title,
    _strip_html,
    parse_rss_xml,
)


def _facade() -> Any:
    from .. import news_center

    return news_center


async def _fetch_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> str:
    max_bytes = int(_facade().MAX_RESPONSE_BYTES)
    req_headers = {"User-Agent": UA, **(headers or {})}
    async with client.stream("GET", url, headers=req_headers, timeout=timeout) as resp:
        resp.raise_for_status()
        raw = bytearray()
        async for chunk in resp.aiter_bytes():
            raw.extend(chunk[: max_bytes - len(raw)])
            if len(raw) >= max_bytes:
                break
        return raw.decode(resp.encoding or "utf-8", errors="replace")


async def _fetch_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> Any:
    text = await _facade()._fetch_text(client, url, headers=headers, timeout=timeout)
    return json.loads(text)


async def fetch_feed_items(client: httpx.AsyncClient, spec: MediaFeedSpec) -> list[dict[str, Any]]:
    nc = _facade()
    base_url = _endpoint_url(spec.datahub_source, spec.datahub_dataset)
    sid = spec.id

    if sid == "cls":
        q = "app=CailianpressWeb&category=&last_time=&os=web&refresh_type=1&rn=50&sv=8.4.6"
        url = f"{base_url}?{q}&sign={_cls_sign(q)}"
        data = await nc._fetch_json(
            client, url, headers={"Referer": "https://www.cls.cn/telegraph"}
        )
        out = []
        for x in (data.get("data") or {}).get("roll_data") or []:
            raw_title = x.get("title")
            raw_content = x.get("content") or ""
            if raw_title:
                title = _strip_html(raw_title)
                text = PREFIX_BRACKET_RE.sub("", _strip_html(raw_content)).strip()
            else:
                title, text = _split_title(raw_content)
            level = str(x.get("level") or "")
            hi = level in ("A", "B")
            flag = 2 if level == "A" else (1 if level == "B" or x.get("recommend") == 1 else 0)
            item_id = x.get("id")
            out.append(
                {
                    "id": f"cls:{item_id}",
                    "ts": _parse_ts_ms(x.get("ctime")),
                    "title": title,
                    "text": text,
                    "url": safe_url(x.get("shareurl")) or f"https://www.cls.cn/detail/{item_id}",
                    "flag": flag,
                    "flagNote": f"财联社{level}级" if hi else "",
                }
            )
        return out

    if sid == "cls-hot":
        q = "app=cailianpress&os=android&sv=850"
        url = f"{base_url}?{q}&sign={_cls_sign(q)}"
        data = await nc._fetch_json(
            client, url, headers={"Referer": f"https://api3.cls.cn/quote/toplist?{q}"}
        )
        out = []
        for idx, x in enumerate(data.get("data") or []):
            item_id = x.get("id")
            title = re.sub(r"^【|】$", "", _strip_html(x.get("title")))
            out.append(
                {
                    "id": f"clsh:{item_id}",
                    "ts": _parse_ts_ms(x.get("ctime")),
                    "title": title,
                    "text": _strip_html(x.get("brief")),
                    "url": f"https://www.cls.cn/detail/{item_id}",
                    "flag": 1 if idx < 5 else 0,
                    "flagNote": f"财联社热榜 #{idx + 1}",
                    "rank": idx + 1,
                }
            )
        return out

    if sid == "wscn":
        data = await nc._fetch_json(
            client,
            base_url,
            headers={"Referer": "https://wallstreetcn.com/live/global"},
        )
        out = []
        for x in (data.get("data") or {}).get("items") or []:
            raw_title = x.get("title")
            raw_text = x.get("content_text") or ""
            if raw_title:
                title, text = _strip_html(raw_title), _strip_html(raw_text)
            else:
                title, text = _split_title(raw_text)
            score_v = int(x.get("score") or 0)
            out.append(
                {
                    "id": f"wscn:{x.get('id')}",
                    "ts": _parse_ts_ms(x.get("display_time")),
                    "title": title,
                    "text": text,
                    "url": safe_url(x.get("uri")) or "",
                    "flag": 2 if score_v > 1 else 0,
                    "flagNote": "见闻加红" if score_v > 1 else "",
                }
            )
        return out

    if sid == "wscn-hot":
        data = await nc._fetch_json(
            client,
            base_url,
            headers={
                "X-Client-Type": "pc",
                "X-Ivanka-Platform": "wscn-platform",
                "X-Ivanka-App": "wscn|web|0.40.47|0.0|0",
                "Referer": "https://wallstreetcn.com/news/most-read",
            },
        )
        out = []
        for idx, it in enumerate((data.get("data") or {}).get("items") or []):
            x = (
                it.get("resource")
                if isinstance(it, dict) and isinstance(it.get("resource"), dict)
                else it
            )
            if not isinstance(x, dict):
                continue
            title = _strip_html(x.get("title"))
            if not title:
                continue
            item_id = x.get("id")
            out.append(
                {
                    "id": f"wscnh:{item_id}",
                    "ts": _parse_ts_ms(x.get("display_time")),
                    "title": title,
                    "text": _strip_html(x.get("content_short")),
                    "url": safe_url(x.get("uri")) or f"https://wallstreetcn.com/articles/{item_id}",
                    "flag": 1 if idx < 5 else 0,
                    "flagNote": f"见闻最热 #{idx + 1}",
                    "rank": idx + 1,
                }
            )
        return out

    if sid == "wscn-articles":
        data = await nc._fetch_json(
            client,
            base_url,
            headers={
                "X-Client-Type": "pc",
                "Referer": "https://wallstreetcn.com/news/global",
            },
        )
        out = []
        article_idx = 0
        for it in (data.get("data") or {}).get("items") or []:
            if not isinstance(it, dict):
                continue
            if it.get("resource_type") and it.get("resource_type") != "article":
                continue
            x = it.get("resource") if isinstance(it.get("resource"), dict) else it
            if not isinstance(x, dict):
                continue
            title = _strip_html(x.get("title"))
            if not title:
                continue
            item_id = x.get("id")
            article_idx += 1
            out.append(
                {
                    "id": f"wscna:{item_id}",
                    "ts": _parse_ts_ms(x.get("display_time")),
                    "title": title,
                    "text": _strip_html(x.get("content_short")),
                    "url": safe_url(x.get("uri")) or f"https://wallstreetcn.com/articles/{item_id}",
                    "flag": 1 if article_idx <= 5 else 0,
                    "flagNote": "见闻要闻",
                }
            )
        return out

    if sid == "jin10":
        data = await nc._fetch_json(
            client,
            base_url,
            headers={
                "x-app-id": "bVBF4FyRTn5NJF5n",
                "x-version": "1.0.0",
                "Referer": "https://www.jin10.com/",
            },
        )
        out = []
        for x in data.get("data") or []:
            inner = x.get("data") if isinstance(x, dict) else None
            if not isinstance(inner, dict) or not (inner.get("content") or inner.get("title")):
                continue
            if inner.get("title"):
                title, text = _strip_html(inner.get("title")), _strip_html(inner.get("content"))
            else:
                title, text = _split_title(inner.get("content"))
            if not title:
                continue
            imp = bool(x.get("important"))
            item_id = x.get("id")
            out.append(
                {
                    "id": f"jin10:{item_id}",
                    "ts": _parse_ts_ms(x.get("time")),
                    "title": title,
                    "text": text,
                    "url": f"https://flash.jin10.com/detail/{item_id}",
                    "flag": 2 if imp else 0,
                    "flagNote": "金十重要" if imp else "",
                }
            )
        return out

    if sid == "jin10-top":
        data = await nc._fetch_json(
            client,
            base_url,
            headers={
                "x-version": "1.0.0",
                "x-app-id": "EzF2s2HxxU0U5bYa",
                "Referer": "https://topic17z2k407.jin10.com/topic/jin10_important_news.html",
            },
        )
        out = []
        for it in data.get("data") or []:
            c_raw = it.get("data") if isinstance(it, dict) else None
            c: dict[str, Any] = c_raw if isinstance(c_raw, dict) else {}
            inner_raw = c.get("data")
            top_inner: dict[str, Any] = inner_raw if isinstance(inner_raw, dict) else {}
            if top_inner.get("title"):
                title = _strip_html(top_inner.get("title"))
                text = PREFIX_BRACKET_RE.sub("", _strip_html(top_inner.get("content"))).strip()
            else:
                title, text = _split_title(top_inner.get("content"))
            if not title:
                continue
            item_id = c.get("id") or it.get("item_id")
            link = safe_url(top_inner.get("link")) or f"https://flash.jin10.com/detail/{item_id}"
            out.append(
                {
                    "id": f"jin10:{item_id}",
                    "ts": _parse_ts_ms(c.get("time")),
                    "title": title,
                    "text": text,
                    "url": link,
                    "flag": 2,
                    "flagNote": "金十重要事件",
                }
            )
        return out

    if sid == "glh":
        data = await nc._fetch_json(
            client,
            base_url,
            headers={"Referer": "https://www.gelonghui.com/live"},
        )
        out = []
        for x in data.get("result") or []:
            if not isinstance(x, dict):
                continue
            item_id = x.get("id")
            raw_title = _strip_html(x.get("title"))
            raw_content = GLH_PREFIX_RE.sub("", _strip_html(x.get("content"))).strip()
            if raw_title:
                title, text = raw_title, raw_content
            else:
                title, text = _split_title(raw_content)
            if not title:
                continue
            try:
                level_num = int(x.get("level") or 0)
            except (TypeError, ValueError):
                level_num = 0
            flag = 2 if level_num >= 2 else (1 if level_num == 1 else 0)
            out.append(
                {
                    "id": f"glh:{item_id}",
                    "ts": _parse_ts_ms(x.get("createTimestamp") or x.get("updateTimestamp")),
                    "title": title,
                    "text": text,
                    "url": safe_url(x.get("route")) or f"https://www.gelonghui.com/live/{item_id}",
                    "flag": flag,
                    "flagNote": "格隆汇重点" if flag else "",
                }
            )
        return out

    if sid == "em":
        raw_text = await nc._fetch_text(
            client, base_url, headers={"Referer": "https://kuaixun.eastmoney.com/"}
        )
        lbrace = raw_text.find("{")
        rbrace = raw_text.rfind("}")
        if lbrace < 0 or rbrace <= lbrace:
            return []
        payload = json.loads(raw_text[lbrace : rbrace + 1])
        out = []
        for x in payload.get("LivesList") or []:
            title = re.sub(r"^【|】$", "", _strip_html(x.get("title")))
            text = PREFIX_BRACKET_RE.sub("", _strip_html(x.get("digest"))).strip()
            out.append(
                {
                    "id": f"em:{x.get('newsid')}",
                    "ts": _parse_ts_ms(x.get("showtime")),
                    "title": title,
                    "text": text,
                    "url": safe_url(x.get("url_w")) or "",
                    "flag": 0,
                    "flagNote": "",
                }
            )
        return out

    if sid == "ths":
        url = base_url.replace("{page}", "1")
        data = await nc._fetch_json(client, url, headers={"Referer": "https://news.10jqka.com.cn/"})
        out = []
        for x in (data.get("data") or {}).get("list") or []:
            try:
                imp_num = int(x.get("import") or 0)
            except (TypeError, ValueError):
                imp_num = 0
            hi = imp_num >= 3 or str(x.get("color") or "") == "2"
            out.append(
                {
                    "id": f"ths:{x.get('id')}",
                    "ts": _parse_ts_ms(x.get("ctime")),
                    "title": _strip_html(x.get("title")),
                    "text": _strip_html(x.get("digest")),
                    "url": safe_url(x.get("url")) or safe_url(x.get("shareUrl")) or "",
                    "flag": 1 if hi else 0,
                    "flagNote": "同花顺重要" if hi else "",
                }
            )
        return out

    if sid == "sina":
        day = datetime.now(SHANGHAI_TZ).strftime("%Y%m%d")
        qs = urlencode(
            {
                "top_type": "day",
                "top_cat": "finance_0_suda",
                "top_time": day,
                "top_show_num": "20",
                "top_order": "DESC",
                "js_var": "all_1_data",
                "get_new": "1",
            }
        )
        raw_text = await nc._fetch_text(
            client,
            f"{base_url}?{qs}",
            headers={"Referer": "https://finance.sina.com.cn/topnews/index.html"},
        )
        match = re.search(r"=\s*(\{[\s\S]*\})\s*;?\s*$", raw_text)
        payload = json.loads(match.group(1)) if match else {"data": []}
        out = []
        for idx, x in enumerate(payload.get("data") or []):
            date_str = str(x.get("create_date") or "").strip()
            time_str = str(x.get("create_time") or "00:00:00").strip()
            out.append(
                {
                    "id": f"sina:{x.get('id') or x.get('url')}",
                    "ts": _parse_ts_ms(f"{date_str} {time_str}") if date_str else 0,
                    "title": _strip_html(x.get("title")),
                    "text": "",
                    "url": safe_url(x.get("url")) or "",
                    "flag": 0,
                    "rank": idx + 1,
                    "flagNote": f"新浪热门 #{idx + 1}",
                }
            )
        return out

    if sid in ("gov-policy", "gov-news"):
        rows = await nc._fetch_json(
            client,
            base_url,
            headers={"Referer": "https://www.gov.cn/"},
        )
        if not isinstance(rows, list):
            return []
        out = []
        for x in rows[:30]:
            if not isinstance(x, dict):
                continue
            title = _strip_html(x.get("TITLE"))
            if not title:
                continue
            url = safe_url(x.get("URL")) or ""
            pub_ts = _parse_ts_ms(x.get("DOCRELPUBTIME"))
            item_key = url or title
            out.append(
                {
                    "id": f"{sid}:{hashlib.md5(item_key.encode()).hexdigest()[:16]}",
                    "ts": pub_ts,
                    "title": title,
                    "text": _strip_html(x.get("SUB_TITLE")),
                    "url": url,
                    "flag": spec.flag,
                    "flagNote": spec.flag_note,
                    "lang": "zh",
                }
            )
        return out

    # All remaining overseas & tier-1 official sources are public RSS feeds.
    timeout = 15.0 if sid.startswith("fed") else 12.0
    xml_text = await nc._fetch_text(client, base_url, timeout=timeout)
    return parse_rss_xml(xml_text, sid, flag=spec.flag, flag_note=spec.flag_note, lang=spec.lang)
