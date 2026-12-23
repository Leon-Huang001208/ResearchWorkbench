"""Multi-source News Center aggregator backed by registered DataHub external media sources.

All 25 feeds resolve their upstream endpoints directly from ``EXTERNAL_SOURCES`` in
``app.research_web.datahub.external_sources`` (single source of truth). No LLM calls,
no separate database, no captcha bypass. Items are retained in a 48-hour sliding window
persisted atomically per account store root and clustered via inverted-bigram Jaccard
similarity with 24-hour half-life independent-source heat scoring.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import math
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import httpx

from core.observability import get_logger

from .. import tenant_policy
from ..datahub.external_sources import EXTERNAL_SOURCES
from ..store import StoreError
from .sources import safe_url

log = get_logger(__name__)

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
KEEP_MS = 48 * 3600 * 1000
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_STORE_ITEMS = 6000
MAX_EVENTS_RETURNED = 600
CACHE_FILENAME = "news-center-cache.json"

TAXONOMY: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "央行与利率",
        re.compile(
            r"央行|人民银行|美联储|联储|欧洲央行|日本央行|英国央行|降息|加息|降准|LPR|MLF|"
            r"逆回购|公开市场|利率决议|FOMC|鲍威尔|潘功胜|沃什|点阵图|SOFR|准备金"
        ),
    ),
    (
        "宏观·数据",
        re.compile(
            r"CPI|PPI|PMI|GDP|社融|M2|M1|非农|失业率|零售销售|工业增加值|进出口|贸易顺差|"
            r"通胀|就业|初请|经济数据|统计局|景气|消费者信心"
        ),
    ),
    (
        "政策·监管",
        re.compile(
            r"国常会|国务院|政治局|发改委|财政部|证监会|金融监管总局|监管|新规|办法|意见|"
            r"征求意见|处罚|立案|规范|指导意见|印发|部署|专项债|财政|赤字|减税|补贴|以旧换新"
        ),
    ),
    (
        "地产",
        re.compile(r"房地产|楼市|房价|住建|土拍|公积金|限购|房企|保交楼|商品房|万科|碧桂园|融创"),
    ),
    (
        "地缘政治",
        re.compile(
            r"关税|制裁|贸易战|出口管制|俄乌|乌克兰|俄罗斯|以色列|伊朗|中东|朝鲜|台海|"
            r"特朗普|北约|停火|冲突|袭击|地缘"
        ),
    ),
    (
        "A股",
        re.compile(
            r"A股|沪指|上证|深成指|创业板|科创板|北证|沪深|两市|涨停|跌停|成交额|北向|融资余额"
        ),
    ),
    ("港股", re.compile(r"港股|恒指|恒生|港交所|南向|H股|恒科")),
    (
        "美股",
        re.compile(
            r"美股|道指|纳指|标普|纳斯达克|道琼斯|英伟达|苹果|特斯拉|微软|Meta|亚马逊|谷歌|七巨头"
        ),
    ),
    ("欧日及全球", re.compile(r"欧股|斯托克|DAX|富时|CAC|日经|韩国综合|KOSPI|印度|全球股市")),
    (
        "债券·信用",
        re.compile(r"国债|债市|收益率|美债|地方债|城投|信用债|违约|评级|利差|可转债|债券"),
    ),
    ("汇率", re.compile(r"人民币|美元指数|汇率|离岸|在岸|日元|欧元|英镑|中间价|外汇")),
    (
        "大宗商品",
        re.compile(
            r"原油|布伦特|WTI|OPEC|黄金|白银|铜|铝|铁矿|螺纹|煤炭|天然气|大豆|玉米|期货|大宗|锂价|稀土"
        ),
    ),
    (
        "加密",
        re.compile(
            r"比特币|以太坊|加密货币|BTC|ETH|稳定币|币安|Coinbase|bitcoin|crypto|ethereum|stablecoin",
            re.IGNORECASE,
        ),
    ),
    ("基金·ETF", re.compile(r"基金|ETF|公募|私募|QDII|LOF")),
    ("IPO·融资", re.compile(r"IPO|招股|定增|配股|募资|过会|注册生效|递表|首发")),
    ("公司·财报", re.compile(r"财报|业绩|营收|净利润|季报|年报|半年报|预增|预亏|分红|回购|指引")),
    (
        "公司·公告",
        re.compile(r"公告|并购|重组|收购|增持|减持|股权|控制权|中标|签约|合同|停牌|复牌|举牌|退市"),
    ),
    (
        "资金流向",
        re.compile(r"主力资金|净流入|净流出|北向资金|南向资金|融资融券|资金面|龙虎榜|大宗交易"),
    ),
    (
        "策略·观点",
        re.compile(
            r"策略|研报|券商|目标价|上调|下调|看好|配置|展望|首席|分析师|观点|高盛|摩根|中金|中信证券"
        ),
    ),
    (
        "科技·AI",
        re.compile(
            r"人工智能|AI|大模型|算力|GPU|OpenAI|数据中心|机器人|智能驾驶|云计算|光模块|CPO|服务器"
        ),
    ),
    ("半导体", re.compile(r"半导体|芯片|晶圆|光刻|台积电|中芯|存储|HBM|封装|EDA")),
    ("新能源", re.compile(r"新能源|光伏|储能|锂电|电池|宁德|风电|氢能|电动车|充电")),
    ("医药", re.compile(r"医药|创新药|药企|医保|集采|医疗|生物|疫苗|CXO|FDA")),
    ("消费", re.compile(r"消费|白酒|茅台|零售|餐饮|旅游|免税|家电|电商|食品|饮料")),
    ("金融业", re.compile(r"银行|保险|证券公司|信托|理财|不良|净息差")),
    ("周期·资源", re.compile(r"钢铁|有色|化工|水泥|航运|港口|石油|电力|公用事业")),
    ("军工·航天", re.compile(r"军工|国防|导弹|航天|卫星|低空|无人机")),
)

EXTRA_CATS: tuple[str, ...] = ("海外", "公众号")
CATS: tuple[str, ...] = tuple(c for c, _ in TAXONOMY) + EXTRA_CATS

HOT_WORDS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (
        5,
        re.compile(
            r"降准|降息|加息|利率决议|FOMC|政治局会议|国常会|中央经济工作会议|"
            r"非农|重大资产重组|熔断|突发|战争|停火|制裁|加征关税"
        ),
    ),
    (
        3,
        re.compile(
            r"央行|美联储|财政部|证监会|国务院|发改委|CPI|PMI|GDP|社融|LPR|MLF|"
            r"特别国债|鲍威尔|潘功胜|特朗普|关税"
        ),
    ),
    (2, re.compile(r"涨停潮|暴跌|跳水|创历史新高|历史新高|闪崩|涨超5%|跌超5%")),
)

AD_RE = re.compile(r"广告|推广|直播间|开户|福利|扫码")
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
BRACKET_TITLE_RE = re.compile(r"^【([^】]{4,80})】")
PREFIX_BRACKET_RE = re.compile(r"^【[^】]+】")
NORM_PREFIX_RE = re.compile(r"财联社|华尔街见闻|金十数据|东方财富|同花顺|\d+月\d+日电")
BASE_SRC_RE = re.compile(r"·(?:热榜|最热|重要事件|热门)$")
HOT_KW_RE = re.compile(
    r"降准|降息|加息|美联储|央行|关税|特朗普|原油|黄金|白银|比特币|英伟达|算力|芯片|半导体|"
    r"机器人|光伏|储能|锂电|创新药|白酒|房地产|国债|人民币|美元|港股|恒生科技|A股|美股|财报|"
    r"回购|减持|并购|IPO|ETF|稀土|军工|低空|商业航天|非农|CPI|PMI|GDP|社融|大模型|OpenAI|特斯拉|苹果"
)
WX_WORDS: tuple[str, ...] = (
    "央行",
    "降准降息",
    "A股",
    "港股",
    "美联储",
    "宏观经济",
    "债市",
    "黄金",
    "新能源",
    "半导体",
    "基金",
    "房地产",
)
WX_BLOCK_RE = re.compile(r"antispider|请输入验证码|seccodeImage", re.IGNORECASE)
WX_ITEM_RE = re.compile(
    r'<h3>[\s\S]*?<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>[\s\S]*?'
    r'<p class="txt-info"[^>]*>([\s\S]*?)</p>[\s\S]*?'
    r'class="all-time-y2">([^<]*)<[\s\S]*?timeConvert\(\'(\d+)\'\)',
    re.IGNORECASE,
)


def _cls_sign(query: str) -> str:
    sha1_hex = hashlib.sha1(query.encode("utf-8")).hexdigest()
    return hashlib.md5(sha1_hex.encode("utf-8")).hexdigest()


def _strip_html(raw: Any) -> str:
    text = TAG_RE.sub("", str(raw or ""))
    text = html.unescape(text)
    return WS_RE.sub(" ", text).strip()


def _split_title(content: Any) -> tuple[str, str]:
    clean = _strip_html(content)
    match = BRACKET_TITLE_RE.match(clean)
    if match:
        return match.group(1).strip(), clean[match.end() :].strip()
    if len(clean) > 60:
        return clean[:58] + "…", clean
    return clean, ""


def _parse_ts_ms(raw: Any) -> int:
    if raw is None or raw == "":
        return 0
    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val) or val <= 0:
            return 0
        return int(val if val > 1e12 else val * 1000)
    text = str(raw).strip()
    if not text:
        return 0
    if text.isdigit():
        return _parse_ts_ms(int(text))
    # Shanghai local datetime strings such as "2026-12-22 14:25:00"
    if re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?$", text):
        try:
            iso = text.replace(" ", "T")
            if len(iso) == 16:
                iso += ":00"
            dt = datetime.fromisoformat(iso + "+08:00")
            return int(dt.timestamp() * 1000)
        except ValueError:
            pass
    try:
        iso = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp() * 1000)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp() * 1000)
    except (TypeError, ValueError, IndexError):
        return 0


def _classify(text: str) -> list[str]:
    return [cat for cat, pattern in TAXONOMY if pattern.search(text)]


def _score_of(item: dict[str, Any]) -> int:
    combined = f"{item.get('title', '')} {item.get('text', '')}"
    score = int(item.get("flag") or 0) * 3 + (2 if item.get("tier") == 1 else 0)
    for weight, pattern in HOT_WORDS:
        if pattern.search(combined):
            score += weight
    rank = item.get("rank")
    if isinstance(rank, int) and 0 < rank <= 3:
        score += 2
    return score


def _norm_title(text: str) -> str:
    cleaned = NORM_PREFIX_RE.sub("", str(text or ""))
    chars = []
    for ch in cleaned.lower():
        if ch.isspace():
            continue
        cat = unicodedata.category(ch)
        if cat and cat[0] in ("P", "S"):
            continue
        chars.append(ch)
    return "".join(chars)


def _bigrams(text: str) -> set[str]:
    normed = _norm_title(text)
    if len(normed) < 2:
        return set()
    return {normed[i : i + 2] for i in range(len(normed) - 1)}


def _endpoint_url(source_id: str, dataset_id: str) -> str:
    source = EXTERNAL_SOURCES.get(source_id)
    if not source:
        raise KeyError(f"Unregistered DataHub external source: {source_id}")
    for ep in source.get("endpoints", []):
        if ep.get("id") == dataset_id:
            url = str(ep.get("url") or "").strip()
            if url:
                return url
    raise KeyError(f"Unregistered DataHub dataset: {source_id}/{dataset_id}")


def parse_rss_xml(
    xml_text: str,
    source_id: str,
    *,
    flag: int = 0,
    flag_note: str = "",
) -> list[dict[str, Any]]:
    """Parse RSS 2.0 / RDF / Atom feeds safely without external entity expansion."""
    if not xml_text or "<!DOCTYPE" in xml_text.upper() or "<!ENTITY" in xml_text.upper():
        return []
    items: list[dict[str, Any]] = []
    try:
        root = ElementTree.fromstring(xml_text)
        entries = [
            node for node in root.iter() if node.tag.rsplit("}", 1)[-1].lower() in {"item", "entry"}
        ]
        for entry in entries[:30]:
            title = ""
            desc = ""
            link = ""
            guid = ""
            pub_date = ""
            for child in entry:
                tag = child.tag.rsplit("}", 1)[-1].lower()
                val = "".join(child.itertext()).strip()
                if tag == "title" and not title:
                    title = _strip_html(val)
                elif tag in {"description", "summary", "content"} and not desc:
                    desc = _strip_html(val)[:300]
                elif tag == "link" and not link:
                    href = (child.get("href") or "").strip()
                    link = href or _strip_html(val)
                elif tag in {"guid", "id"} and not guid:
                    guid = val.strip()
                elif tag in {"pubdate", "published", "updated", "date"} and not pub_date:
                    pub_date = val.strip()
            url = safe_url(link) or safe_url(guid) or ""
            ts = _parse_ts_ms(pub_date)
            if not title or not ts:
                continue
            item_key = url or guid or title
            items.append(
                {
                    "id": f"{source_id}:{item_key}",
                    "ts": ts,
                    "title": title,
                    "text": desc,
                    "url": url,
                    "flag": flag,
                    "flagNote": flag_note,
                    "lang": "en",
                }
            )
        if items:
            return items
    except ElementTree.ParseError:
        pass

    # Fallback regex extraction for loosely formatted RSS XML (e.g. unescaped ampersands).
    for match in list(re.finditer(r"<item\b[\s\S]*?</item>", xml_text, re.IGNORECASE))[:30]:
        block = match.group(0)

        def _field(name: str, block: str = block) -> str:
            m = re.search(rf"<{name}[^>]*>([\s\S]*?)</{name}>", block, re.IGNORECASE)
            if not m:
                return ""
            val = re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))
            return _strip_html(val)

        title = _field("title")
        link = _field("link")
        if not link:
            gm = re.search(r"<guid[^>]*>([^<]+)</guid>", block, re.IGNORECASE)
            link = gm.group(1).strip() if gm else ""
        url = safe_url(link) or ""
        ts = _parse_ts_ms(_field("pubDate") or _field("date"))
        if not title or not ts:
            continue
        items.append(
            {
                "id": f"{source_id}:{url or title}",
                "ts": ts,
                "title": title,
                "text": _field("description")[:300],
                "url": url,
                "flag": flag,
                "flagNote": flag_note,
                "lang": "en",
            }
        )
    return items


@dataclass(frozen=True)
class MediaFeedSpec:
    id: str
    name: str
    tier: int
    every_ms: int
    datahub_source: str
    datahub_dataset: str
    overseas: bool = False
    flag: int = 0
    flag_note: str = ""


MEDIA_FEED_SPECS: tuple[MediaFeedSpec, ...] = (
    MediaFeedSpec("cls", "财联社", 2, 60_000, "ext_cls", "roll-list"),
    MediaFeedSpec("cls-hot", "财联社·热榜", 2, 10 * 60_000, "ext_cls", "hot-list"),
    MediaFeedSpec("wscn", "华尔街见闻", 2, 60_000, "ext_wallstreetcn", "lives"),
    MediaFeedSpec("wscn-hot", "华尔街见闻·最热", 2, 15 * 60_000, "ext_wallstreetcn", "popular"),
    MediaFeedSpec("jin10", "金十数据", 2, 60_000, "ext_jin10", "flash-list"),
    MediaFeedSpec("jin10-top", "金十·重要事件", 2, 10 * 60_000, "ext_jin10", "priority-flash"),
    MediaFeedSpec("em", "东方财富", 2, 60_000, "ext_eastmoney", "news"),
    MediaFeedSpec("ths", "同花顺", 2, 2 * 60_000, "ext_ths", "news"),
    MediaFeedSpec("sina", "新浪财经·热门", 3, 15 * 60_000, "ext_sina", "news"),
    MediaFeedSpec(
        "coindesk", "海外·CoinDesk", 3, 10 * 60_000, "ext_coindesk", "rss", overseas=True
    ),
    MediaFeedSpec(
        "cointelegraph",
        "海外·CoinTelegraph",
        3,
        10 * 60_000,
        "ext_cointelegraph",
        "rss",
        overseas=True,
    ),
    MediaFeedSpec("cnbc", "海外·CNBC", 3, 10 * 60_000, "ext_cnbc", "rss", overseas=True),
    MediaFeedSpec(
        "marketwatch", "海外·MarketWatch", 3, 10 * 60_000, "ext_marketwatch", "rss", overseas=True
    ),
    MediaFeedSpec("wsj", "海外·WSJ 市场", 3, 10 * 60_000, "ext_wsj", "rss", overseas=True),
    MediaFeedSpec("ft", "海外·FT 市场", 3, 10 * 60_000, "ext_ft", "rss", overseas=True),
    MediaFeedSpec(
        "investing", "海外·Investing.com", 3, 10 * 60_000, "ext_investing", "rss", overseas=True
    ),
    MediaFeedSpec("bbc", "海外·BBC 商业", 3, 10 * 60_000, "ext_bbc", "rss", overseas=True),
    MediaFeedSpec(
        "fed",
        "海外·美联储",
        1,
        30 * 60_000,
        "ext_fed",
        "news",
        overseas=True,
        flag=2,
        flag_note="美联储官方发布",
    ),
    MediaFeedSpec("ecb", "一手·欧洲央行", 1, 30 * 60_000, "ext_ecb", "rss", overseas=True),
    MediaFeedSpec("bls", "一手·美国劳工统计局", 1, 30 * 60_000, "ext_bls", "rss", overseas=True),
    MediaFeedSpec("bea", "一手·美国经济分析局", 1, 30 * 60_000, "ext_bea", "rss", overseas=True),
    MediaFeedSpec("eia", "一手·美国能源信息署", 1, 30 * 60_000, "ext_eia", "rss", overseas=True),
    MediaFeedSpec("boj", "一手·日本央行", 1, 30 * 60_000, "ext_boj", "rss", overseas=True),
    MediaFeedSpec("nvidia", "一手·NVIDIA 官方", 1, 30 * 60_000, "ext_nvidia", "rss", overseas=True),
    MediaFeedSpec("wx", "公众号", 3, 30 * 60_000, "ext_sogou_weixin", "search"),
)


def build_events(items: list[dict[str, Any]], *, now_ms: int | None = None) -> list[dict[str, Any]]:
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

        events.append(
            {
                "id": lead_id,
                "ts": int(cl["last"]),
                "first": int(cl["first"]),
                "title": str(lead.get("title") or ""),
                "titleEn": str(lead.get("titleEn") or ""),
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
            }
        )

    events.sort(key=lambda e: e["ts"], reverse=True)
    return events


def build_snapshot(
    items: list[dict[str, Any]],
    source_states: dict[str, dict[str, Any]],
    *,
    wx_blocked_until_ms: int = 0,
    wx_status: str = "",
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Project clustered events, top hot cards, 6h category trend, 24h words, digest and source health."""
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    events = build_events(items, now_ms=now)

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

    trend = sorted(
        ({"cat": c, "n": cc.get(c, 0), "prev": pc.get(c, 0)} for c in CATS if cc.get(c, 0) > 0),
        key=lambda x: x["n"],
        reverse=True,
    )[:12]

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
        "wx": {
            "blocked": now < wx_blocked_until_ms,
            "status": wx_status,
        },
        "sources": sources_out,
    }


async def _fetch_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> str:
    req_headers = {"User-Agent": UA, **(headers or {})}
    async with client.stream("GET", url, headers=req_headers, timeout=timeout) as resp:
        resp.raise_for_status()
        raw = bytearray()
        async for chunk in resp.aiter_bytes():
            raw.extend(chunk[: MAX_RESPONSE_BYTES - len(raw)])
            if len(raw) >= MAX_RESPONSE_BYTES:
                break
        return raw.decode(resp.encoding or "utf-8", errors="replace")


async def _fetch_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> Any:
    text = await _fetch_text(client, url, headers=headers, timeout=timeout)
    return json.loads(text)


class _AccountNewsCenter:
    """Per-account 48h cache and SWR refresh coordinator for the News Center."""

    def __init__(self, cache_path: Path, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.cache_path = cache_path
        self._transport = transport
        self._store: dict[str, dict[str, Any]] = {}
        self._store_version = 1
        self._snap: dict[str, Any] | None = None
        self._snap_version = 0
        self._last_build_ms = 0
        self._last_save_ms = 0
        self._wx_cursor = 0
        self._wx_blocked_until_ms = 0
        self._wx_status = ""
        self._refresh_task: asyncio.Task[None] | None = None
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._source_states: dict[str, dict[str, Any]] = {
            spec.id: {"last": 0, "ok": None, "count": 0, "error": ""} for spec in MEDIA_FEED_SPECS
        }
        self._load_cache()
        self._trim_store()

    def _trim_store(self) -> bool:
        if len(self._store) <= MAX_STORE_ITEMS:
            return False
        newest = sorted(self._store, key=lambda k: int(self._store[k].get("ts") or 0), reverse=True)
        for key in newest[MAX_STORE_ITEMS:]:
            del self._store[key]
        return True

    def _load_cache(self) -> None:
        if not self.cache_path.is_file():
            return
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            now_ms = int(time.time() * 1000)
            for item in payload.get("items") or []:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("id") or "")
                ts = int(item.get("ts") or 0)
                if item_id and ts > 0 and now_ms - ts < KEEP_MS:
                    self._store[item_id] = item
            saved_sources = payload.get("source_states")
            if isinstance(saved_sources, dict):
                for sid, st in saved_sources.items():
                    if sid in self._source_states and isinstance(st, dict):
                        self._source_states[sid].update(
                            {
                                "ok": st.get("ok"),
                                "count": int(st.get("count") or 0),
                                "error": str(st.get("error") or ""),
                            }
                        )
        except (OSError, ValueError, TypeError) as exc:
            log.warning("news_center_cache_load_failed", error_type=type(exc).__name__)

    def _save_cache(self, *, force: bool = False) -> None:
        now_ms = int(time.time() * 1000)
        if not force and now_ms - self._last_save_ms < 25_000:
            return
        self._last_save_ms = now_ms
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            items = sorted(self._store.values(), key=lambda x: int(x.get("ts") or 0), reverse=True)[
                :MAX_STORE_ITEMS
            ]
            payload = {
                "schema_version": 1,
                "saved_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "items": items,
                "source_states": {
                    sid: {"ok": st["ok"], "count": st["count"], "error": st["error"]}
                    for sid, st in self._source_states.items()
                },
            }
            tmp = self.cache_path.with_name(f".{self.cache_path.name}.{os.getpid()}.{now_ms}.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.cache_path)
        except OSError as exc:
            log.warning("news_center_cache_save_failed", error_type=type(exc).__name__)

    def _rebuild_snapshot(self) -> dict[str, Any]:
        self._snap = build_snapshot(
            list(self._store.values()),
            self._source_states,
            wx_blocked_until_ms=self._wx_blocked_until_ms,
            wx_status=self._wx_status,
        )
        self._last_build_ms = int(time.time() * 1000)
        self._snap_version = self._store_version
        return self._snap

    async def _fetch_feed(
        self, client: httpx.AsyncClient, spec: MediaFeedSpec
    ) -> list[dict[str, Any]]:
        base_url = _endpoint_url(spec.datahub_source, spec.datahub_dataset)
        sid = spec.id

        if sid == "cls":
            q = "app=CailianpressWeb&category=&last_time=&os=web&refresh_type=1&rn=50&sv=8.4.6"
            url = f"{base_url}?{q}&sign={_cls_sign(q)}"
            data = await _fetch_json(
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
                        "url": safe_url(x.get("shareurl"))
                        or f"https://www.cls.cn/detail/{item_id}",
                        "flag": flag,
                        "flagNote": f"财联社{level}级" if hi else "",
                    }
                )
            return out

        if sid == "cls-hot":
            q = "app=cailianpress&os=android&sv=850"
            url = f"{base_url}?{q}&sign={_cls_sign(q)}"
            data = await _fetch_json(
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
            data = await _fetch_json(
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
            data = await _fetch_json(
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
                        "url": safe_url(x.get("uri"))
                        or f"https://wallstreetcn.com/articles/{item_id}",
                        "flag": 1 if idx < 5 else 0,
                        "flagNote": f"见闻最热 #{idx + 1}",
                        "rank": idx + 1,
                    }
                )
            return out

        if sid == "jin10":
            data = await _fetch_json(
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
            data = await _fetch_json(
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
                c = (
                    it.get("data")
                    if isinstance(it, dict) and isinstance(it.get("data"), dict)
                    else {}
                )
                inner = c.get("data") if isinstance(c.get("data"), dict) else {}
                if inner.get("title"):
                    title = _strip_html(inner.get("title"))
                    text = PREFIX_BRACKET_RE.sub("", _strip_html(inner.get("content"))).strip()
                else:
                    title, text = _split_title(inner.get("content"))
                if not title:
                    continue
                item_id = c.get("id") or it.get("item_id")
                link = safe_url(inner.get("link")) or f"https://flash.jin10.com/detail/{item_id}"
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

        if sid == "em":
            raw_text = await _fetch_text(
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
            data = await _fetch_json(
                client, url, headers={"Referer": "https://news.10jqka.com.cn/"}
            )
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
            raw_text = await _fetch_text(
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

        if sid == "wx":
            return await self._fetch_sogou_weixin(client, base_url)

        # All remaining overseas & tier-1 official sources are public RSS feeds.
        timeout = 15.0 if sid == "fed" else 12.0
        xml_text = await _fetch_text(client, base_url, timeout=timeout)
        return parse_rss_xml(xml_text, sid, flag=spec.flag, flag_note=spec.flag_note)

    async def _fetch_sogou_weixin(
        self, client: httpx.AsyncClient, url_template: str
    ) -> list[dict[str, Any]]:
        now_ms = int(time.time() * 1000)
        if now_ms < self._wx_blocked_until_ms:
            raise RuntimeError(self._wx_status or "搜狗出现验证码，暂停 2 小时")
        now_bj = datetime.now(SHANGHAI_TZ)
        dstr = f"{now_bj.month}月{now_bj.day}日"
        out: list[dict[str, Any]] = []
        for idx in range(3):
            word = WX_WORDS[self._wx_cursor % len(WX_WORDS)]
            self._wx_cursor += 1
            query_str = quote(f"{word} {dstr}")
            url = url_template.replace("{query}", query_str)
            page = await _fetch_text(
                client, url, headers={"Referer": "https://weixin.sogou.com/"}, timeout=10.0
            )
            if WX_BLOCK_RE.search(page):
                self._wx_blocked_until_ms = int(time.time() * 1000) + 2 * 3600 * 1000
                self._wx_status = "搜狗出现验证码，暂停 2 小时"
                if not out:
                    raise RuntimeError(self._wx_status)
                break
            for m in WX_ITEM_RE.finditer(page):
                href, raw_title, raw_desc, raw_acct, ts_sec = m.groups()
                title = _strip_html(raw_title)
                acct = _strip_html(raw_acct)
                key = hashlib.md5(f"{acct}{title}".encode()).hexdigest()[:16]
                full_url = "https://weixin.sogou.com" + href.replace("&amp;", "&")
                out.append(
                    {
                        "id": f"wx:{key}",
                        "ts": _parse_ts_ms(ts_sec),
                        "title": title,
                        "text": _strip_html(raw_desc),
                        "url": safe_url(full_url) or "",
                        "flag": 0,
                        "flagNote": "",
                        "srcName": f"公众号·{acct}" if acct else "公众号",
                    }
                )
            if idx < 2:
                await asyncio.sleep(4.0)
        return out

    async def refresh(self, *, force: bool = False) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            await self._refresh_task
            return

        async def _run() -> None:
            now_ms = int(time.time() * 1000)
            due = [
                spec
                for spec in MEDIA_FEED_SPECS
                if force or (now_ms - int(self._source_states[spec.id]["last"])) >= spec.every_ms
            ]
            if not due:
                return
            previous_states = {spec.id: self._source_states[spec.id].copy() for spec in due}
            dirty = False
            client_kwargs: dict[str, Any] = {
                "follow_redirects": True,
                "max_redirects": 5,
            }
            if self._transport is not None:
                client_kwargs["transport"] = self._transport

            async with httpx.AsyncClient(**client_kwargs) as client:

                async def _poll_one(spec: MediaFeedSpec) -> None:
                    nonlocal dirty
                    self._source_states[spec.id]["last"] = int(time.time() * 1000)
                    try:
                        raw_items = await self._fetch_feed(client, spec)
                        now_poll = int(time.time() * 1000)
                        valid_count = 0
                        for x in raw_items:
                            title = str(x.get("title") or "").strip()
                            ts = int(x.get("ts") or 0)
                            if (
                                not title
                                or not ts
                                or AD_RE.search(title)
                                or (now_poll - ts) >= KEEP_MS
                                or ts > now_poll + 600_000
                            ):
                                continue
                            valid_count += 1
                            item_id = str(x["id"])
                            prev = self._store.get(item_id)
                            item: dict[str, Any] = {
                                **x,
                                "src": spec.id,
                                "srcName": x.get("srcName") or spec.name,
                                "datahubSource": spec.datahub_source,
                                "tier": spec.tier,
                                "overseas": spec.overseas,
                                "lang": x.get("lang") or "zh",
                                "firstSeen": (prev or {}).get("firstSeen") or now_poll,
                            }
                            item["flag"] = max(
                                int(item.get("flag") or 0), int((prev or {}).get("flag") or 0)
                            )
                            if not item.get("flagNote") and (prev or {}).get("flagNote"):
                                item["flagNote"] = prev["flagNote"]
                            cats = _classify(f"{item['title']} {item.get('text', '')}")
                            if item["overseas"] and "海外" not in cats:
                                cats.append("海外")
                            if item["src"] == "wx" and "公众号" not in cats:
                                cats.append("公众号")
                            item["cats"] = cats
                            item["score"] = _score_of(item)
                            if (
                                prev is None
                                or prev.get("title") != item["title"]
                                or prev.get("ts") != item["ts"]
                                or prev.get("flag") != item["flag"]
                            ):
                                dirty = True
                            self._store[item_id] = item
                        self._source_states[spec.id].update(
                            {"ok": True, "count": valid_count, "error": ""}
                        )
                    except httpx.HTTPStatusError as exc:
                        err_msg = f"HTTP {exc.response.status_code}"
                        self._source_states[spec.id].update({"ok": False, "error": err_msg})
                        log.info(
                            "news_center_source_poll_failed",
                            source=spec.id,
                            datahub_source=spec.datahub_source,
                            error=err_msg,
                        )
                    except (
                        httpx.HTTPError,
                        OSError,
                        RuntimeError,
                        ValueError,
                        TypeError,
                        LookupError,
                        ArithmeticError,
                        ElementTree.ParseError,
                    ) as exc:
                        err_msg = str(exc).partition("\n")[0].strip()[:80] or type(exc).__name__
                        self._source_states[spec.id].update({"ok": False, "error": err_msg})
                        log.info(
                            "news_center_source_poll_failed",
                            source=spec.id,
                            datahub_source=spec.datahub_source,
                            error=err_msg,
                        )

                await asyncio.gather(*(_poll_one(spec) for spec in due))

            expire_now = int(time.time() * 1000)
            expired_ids = [
                k for k, v in self._store.items() if expire_now - int(v.get("ts") or 0) > KEEP_MS
            ]
            for k in expired_ids:
                del self._store[k]
                dirty = True
            if self._trim_store():
                dirty = True
            if dirty or any(
                self._source_states[sid][key] != previous[key]
                for sid, previous in previous_states.items()
                for key in ("ok", "count", "error")
            ):
                self._store_version += 1
                self._save_cache(force=force)

        task = asyncio.create_task(_run())
        self._refresh_task = task
        try:
            await task
        finally:
            if self._refresh_task is task:
                self._refresh_task = None

    def _schedule_background_refresh(self, *, force: bool = False) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            return

        async def _bg() -> None:
            try:
                await self.refresh(force=force)
                if self._snap_version != self._store_version:
                    self._rebuild_snapshot()
            except (
                httpx.HTTPError,
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
                LookupError,
                ArithmeticError,
                ElementTree.ParseError,
            ) as exc:
                log.warning("news_center_bg_refresh_failed", error_type=type(exc).__name__)

        task = asyncio.create_task(_bg())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def get_feed(self, *, refresh: bool = False) -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        if refresh:
            await self.refresh(force=True)
            return self._rebuild_snapshot()

        if (
            self._snap is not None
            and (now_ms - self._last_build_ms) < 30_000
            and self._snap_version == self._store_version
        ):
            return self._snap

        # SWR cold-start: return persisted snapshot immediately while refreshing in background.
        if self._snap is None and self._store:
            snap = self._rebuild_snapshot()
            self._schedule_background_refresh(force=True)
            return snap

        if self._snap is not None and (now_ms - self._last_build_ms) >= 30_000:
            # Time-dependent heat and Shanghai calendar counts change without new items.
            self._rebuild_snapshot()
            self._schedule_background_refresh(force=False)
            return self._snap

        await self.refresh(force=True)
        return self._rebuild_snapshot()


class NewsCenterService:
    """Account-scoped coordinator for the multi-source News Center."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._instances: dict[Path, _AccountNewsCenter] = {}

    def _for_research(self, research: Any) -> _AccountNewsCenter:
        root = Path(research.store.root) / "discovery" / CACHE_FILENAME
        instance = self._instances.get(root)
        if instance is None:
            instance = _AccountNewsCenter(root, transport=self._transport)
            self._instances[root] = instance
        return instance

    async def get_feed(self, research: Any, *, refresh: bool = False) -> dict[str, Any]:
        if tenant_policy.local_data_bridge_required():
            raise StoreError(
                "当前多用户租户模式需通过本机数据桥访问外部资讯源",
                "local_data_bridge_required",
                403,
            )
        return await self._for_research(research).get_feed(refresh=refresh)


def registered_media_sources() -> list[dict[str, Any]]:
    """Return every News Center feed bound to its registered DataHub external source."""
    return [
        {
            "id": spec.id,
            "name": spec.name,
            "tier": spec.tier,
            "overseas": spec.overseas,
            "datahub_source": spec.datahub_source,
            "datahub_dataset": spec.datahub_dataset,
            "url": _endpoint_url(spec.datahub_source, spec.datahub_dataset),
        }
        for spec in MEDIA_FEED_SPECS
    ]
