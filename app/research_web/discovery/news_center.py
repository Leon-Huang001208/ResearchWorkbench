"""Multi-source News Center aggregator backed by registered DataHub external media sources.

All feeds resolve their upstream endpoints directly from ``EXTERNAL_SOURCES`` in
``app.research_web.datahub.external_sources`` (single source of truth). Items are
retained in a 48-hour sliding window persisted atomically per account store root and
clustered via inverted-bigram Jaccard similarity with 24-hour half-life independent-
source heat scoring.

Phase 1 enhancements:
- Streamlined live-verified source roster (removed crypto, Sogou Weixin, HTTP-403
  BLS/EIA; added Gelonghui 7x24, WSCN global articles, Gov.cn policy/news, HKEX RSS,
  and Fed speeches/FOMC monetary policy statements).
- Zero-LLM deterministic matching for active holdings (read-only WorkDisk PIT lake
  ``trade_decision_journal``), user watchlist (``research.store``), explicit A/HK/US
  codes, and Logic OS active themes (read-only ``logic_themes``/``logic_entities``).
- Non-blocking background headline translation for overseas English items (cached in
  the 48h cache file by stable item ID) and on-demand fulltext translation helper.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import math
import os
import re
import sqlite3
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import httpx

from core.observability import get_logger

from .. import tenant_policy
from ..datahub import pit_facade
from ..datahub.external_sources import EXTERNAL_SOURCES
from ..model_credentials import execute as execute_model_credential
from ..model_credentials import resolve_runtime_credential_context
from ..store import StoreError
from .sources import safe_url


def _resolve_model_credential(root: Path, ref: str) -> Any:
    resolved_root, backend = resolve_runtime_credential_context(root)
    return execute_model_credential(resolved_root, {"op": "resolve", "ref": ref}, backend)["value"]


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
TRANSLATE_BATCH_SIZE = 20
TRANSLATE_ERROR_COOLDOWN_MS = 10 * 60 * 1000
TRANSLATE_RATE_LIMIT_COOLDOWN_MS = 15 * 60 * 1000
MAX_BODY_TRANSLATE_CACHE = 64

_BODY_TRANSLATE_CACHE: OrderedDict[str, dict[str, str]] = OrderedDict()
_DIM_ASSET_NAMES_CACHE: dict[Path, tuple[int, dict[str, str]]] = {}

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
            r"国常会|国务院|政治局|发改委|财政部|证监会|金融监管总局|工信部|商务部|国家统计局|"
            r"上交所|深交所|北交所|港交所|监管|新规|办法|意见|征求意见|处罚|立案|规范|"
            r"指导意见|印发|部署|专项债|财政|赤字|减税|补贴|以旧换新"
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

EXTRA_CATS: tuple[str, ...] = ("海外",)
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
GLH_PREFIX_RE = re.compile(r"^格隆汇\d{1,2}月\d{1,2}日[｜|]\s*")
NORM_PREFIX_RE = re.compile(
    r"财联社|华尔街见闻|金十数据|东方财富|同花顺|格隆汇|\d+月\d+日(?:电|[｜|])"
)
BASE_SRC_RE = re.compile(r"·(?:热榜|最热|重要事件|热门|要闻)$")
HOT_KW_RE = re.compile(
    r"降准|降息|加息|美联储|央行|关税|特朗普|原油|黄金|白银|英伟达|算力|芯片|半导体|"
    r"机器人|光伏|储能|锂电|创新药|白酒|房地产|国债|人民币|美元|港股|恒生科技|A股|美股|财报|"
    r"回购|减持|并购|IPO|ETF|稀土|军工|低空|商业航天|非农|CPI|PMI|GDP|社融|大模型|OpenAI|特斯拉|苹果"
)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
ASCII_LETTER_RE = re.compile(r"[A-Za-z]")
CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

# Explicit A/HK/US ticker matchers (zero-LLM, strictly bounded to avoid numbers/common words).
_EXPLICIT_CN_SUFFIX_RE = re.compile(
    r"(?<![A-Za-z0-9])([036]\d{5}|920\d{3}|[48]\d{5})\.(SH|SZ|BJ)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_EXPLICIT_CN_BARE_RE = re.compile(
    r"(?:^|[（(\s:：/【\[])((?:60[0135]|68[89]|00[0123]|30[01]|920)\d{3})(?=$|[）)\s,，.。、;；\]】])"
)
_EXPLICIT_HK_SUFFIX_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d{4,5})\.HK(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_EXPLICIT_US_SUFFIX_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,5})\.US(?![A-Za-z0-9])")
_EXPLICIT_US_EXCHANGE_RE = re.compile(r"(?:NASDAQ|NYSE|AMEX)\s*[:：]\s*([A-Z]{1,5})(?![A-Za-z0-9])")
_EXPLICIT_US_CASHTAG_RE = re.compile(r"\$([A-Z]{2,5})(?![A-Za-z0-9])")

# Common English / financial acronyms that must never be matched as bare US stock tickers.
_US_TICKER_STOPWORDS: frozenset[str] = frozenset(
    {
        "A",
        "I",
        "AI",
        "AM",
        "AN",
        "AS",
        "AT",
        "BE",
        "BY",
        "DO",
        "GO",
        "HE",
        "IF",
        "IN",
        "IS",
        "IT",
        "ME",
        "MY",
        "NO",
        "OF",
        "ON",
        "OR",
        "SO",
        "TO",
        "UP",
        "US",
        "WE",
        "ALL",
        "AND",
        "ARE",
        "BIG",
        "BUT",
        "CAN",
        "DAY",
        "FOR",
        "HAS",
        "HER",
        "HIM",
        "HIS",
        "HOW",
        "LOW",
        "MAN",
        "MAY",
        "NEW",
        "NOT",
        "NOW",
        "OLD",
        "ONE",
        "OUR",
        "OUT",
        "OWN",
        "RUN",
        "SAY",
        "SEE",
        "SET",
        "SHE",
        "THE",
        "TOO",
        "TOP",
        "TWO",
        "USE",
        "WAY",
        "WHO",
        "WHY",
        "WIN",
        "YOU",
        "BEST",
        "FAST",
        "GOOD",
        "HIGH",
        "HOLD",
        "LAST",
        "LIVE",
        "LONG",
        "MAKE",
        "MORE",
        "MOST",
        "NEXT",
        "OPEN",
        "OVER",
        "PLAN",
        "RATE",
        "REAL",
        "RISK",
        "SELL",
        "TECH",
        "TIME",
        "YEAR",
        "GDP",
        "CPI",
        "PPI",
        "PMI",
        "PCE",
        "NFP",
        "ETF",
        "LOF",
        "IPO",
        "FED",
        "ECB",
        "BOJ",
        "BOE",
        "IMF",
        "WTO",
        "OPEC",
        "FOMC",
        "SOFR",
        "MLF",
        "LPR",
        "RRR",
        "TGA",
        "SEC",
        "FDA",
        "FTC",
        "DOJ",
        "DOD",
        "DOE",
        "EIA",
        "BLS",
        "BEA",
        "USA",
        "USD",
        "CNY",
        "CNH",
        "HKD",
        "EUR",
        "JPY",
        "GBP",
        "WTI",
        "LNG",
        "HBM",
        "GPU",
        "CPU",
        "NPU",
        "CPO",
        "EDA",
        "CXO",
        "API",
        "LLM",
        "SaaS",
        "QDII",
        "REIT",
        "ESG",
        "CEO",
        "CFO",
        "CTO",
        "COO",
        "WSJ",
        "FT",
        "BBC",
        "CNBC",
        "HKEX",
        "SSE",
        "SZSE",
        "CSRC",
        "PBC",
        "NBS",
        "MOF",
        "BTC",
        "ETH",
        "USDT",
        "USDC",
        "NFT",
        "DEFI",
    }
)

# 2-character generic Chinese words that must NEVER trigger company or theme matching alone.
_GENERIC_ZH_2CHAR_BLOCKLIST: frozenset[str] = frozenset(
    {
        "中国",
        "中华",
        "中资",
        "国际",
        "全球",
        "世界",
        "环球",
        "亚洲",
        "欧洲",
        "美国",
        "科技",
        "技术",
        "信息",
        "数据",
        "智能",
        "网络",
        "软件",
        "硬件",
        "电子",
        "芯片",
        "能源",
        "电力",
        "石油",
        "煤炭",
        "燃气",
        "热电",
        "水务",
        "环保",
        "化工",
        "材料",
        "新材",
        "有色",
        "金属",
        "钢铁",
        "矿业",
        "资源",
        "黄金",
        "白银",
        "稀土",
        "锂电",
        "光伏",
        "储能",
        "风电",
        "氢能",
        "电池",
        "汽车",
        "制造",
        "工业",
        "机械",
        "装备",
        "银行",
        "证券",
        "保险",
        "金融",
        "信托",
        "资本",
        "投资",
        "资产",
        "基金",
        "期货",
        "地产",
        "置业",
        "建设",
        "建筑",
        "工程",
        "交通",
        "高速",
        "航空",
        "海运",
        "航运",
        "港口",
        "物流",
        "铁路",
        "通信",
        "传媒",
        "文化",
        "旅游",
        "酒店",
        "零售",
        "商业",
        "消费",
        "食品",
        "饮料",
        "白酒",
        "农业",
        "医药",
        "医疗",
        "健康",
        "生物",
        "制药",
        "控股",
        "集团",
        "股份",
        "实业",
        "发展",
        "企业",
        "公司",
        "产业",
        "行业",
        "市场",
        "东方",
        "南方",
        "北方",
        "西部",
        "华东",
        "华南",
        "华北",
        "华中",
        "中原",
        "上海",
        "北京",
        "深圳",
        "广东",
        "浙江",
        "江苏",
        "山东",
        "四川",
        "香港",
        "台湾",
        "海南",
        "时代",
        "未来",
        "创新",
        "先进",
        "现代",
        "大众",
        "联合",
        "通用",
        "标准",
        "中心",
        "和平",
        "平安",
        "民生",
        "光大",
        "招商",
        "兴业",
        "华夏",
        "国泰",
        "红利",
        "成长",
        "价值",
        "算力",
        "大宗",
        "商品",
        "债券",
        "汇率",
        "利率",
        "央行",
        "政策",
        "监管",
        "问题",
        "趋势",
        "周期",
        "宏观",
        "经济",
        "增长",
        "需求",
        "供给",
        "价格",
        "上涨",
        "下跌",
        "变化",
        "影响",
        "研究",
        "分析",
        "报告",
        "逻辑",
        "主线",
        "方向",
        "机会",
        "风险",
        "预期",
        "业绩",
        "盈利",
        "估值",
        "景气",
        "复苏",
        "扩张",
        "收缩",
        "出口",
        "进口",
        "贸易",
        "国内",
        "海外",
        "主要",
        "核心",
        "重点",
        "重要",
        "重大",
        "最新",
        "当前",
        "长期",
        "短期",
        "中期",
        "结构",
        "体系",
        "格局",
        "路径",
        "模式",
        "策略",
        "配置",
        "轮动",
        "板块",
        "个股",
        "龙头",
        "资金",
        "情绪",
    }
)

_CORP_SUFFIX_RE = re.compile(
    r"(?:股份有限公司|有限责任公司|集团有限公司|控股有限公司|有限公司|"
    r"科技股份|控股|集团|股份|-SW|-W|-B|-S|（A）|\(A\)|A股|H股)$"
)

# High-precision unambiguous global flagship aliases for explicit US/HK detection.
_KNOWN_GLOBAL_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("NVDA.US", ("英伟达", "NVIDIA")),
    ("AAPL.US", ("苹果公司", "Apple")),
    ("TSLA.US", ("特斯拉", "Tesla")),
    ("MSFT.US", ("微软", "Microsoft")),
    ("AMZN.US", ("亚马逊", "Amazon")),
    ("GOOGL.US", ("谷歌", "Alphabet")),
    ("META.US", ("Meta Platforms",)),
    ("TSM.US", ("台积电", "TSMC")),
    ("AVGO.US", ("博通", "Broadcom")),
    ("AMD.US", ("超威半导体",)),
    ("MU.US", ("美光科技", "Micron")),
    ("INTC.US", ("英特尔", "Intel")),
)

_KNOWN_GLOBAL_DISPLAY_NAMES: dict[str, str] = {
    "NVDA.US": "英伟达",
    "AAPL.US": "苹果",
    "TSLA.US": "特斯拉",
    "MSFT.US": "微软",
    "AMZN.US": "亚马逊",
    "GOOGL.US": "谷歌",
    "META.US": "Meta",
    "TSM.US": "台积电",
    "AVGO.US": "博通",
    "AMD.US": "AMD",
    "MU.US": "美光科技",
    "INTC.US": "英特尔",
}

_INLINE_NAME_CODE_RE = re.compile(
    r"([\u4e00-\u9fffA-Za-z*·]{2,14})\s*[（(]\s*"
    r"(?:(?:SH|SZ|BJ|HK|NASDAQ|NYSE|AMEX)\s*[:：]\s*|\$)?"
    r"((?:60[0135]|68[89]|00[0123]|30[01]|920)\d{3}(?:\.(?:SH|SZ|BJ))?|"
    r"[036]\d{5}\.(?:SH|SZ|BJ)|[48]\d{5}\.BJ|"
    r"\d{4,5}\.HK|[A-Z]{1,5}\.US|[A-Z]{2,5})\s*[）)]"
)
_INLINE_PREFIX_NOISE_RE = re.compile(
    r"^(?:公告称|消息称|报道称|记者获悉|上市公司|股份公司|公告|公司|证券|股票|个股|标的|龙头|"
    r"据悉|此外|同时|其中|包括|涉及|推荐|看好|关注|调研|增持|减持|买入|卖出|加仓|减仓|清仓|"
    r"重仓|持有|持股|投资|收购|参股|控股|入股|认购|中标|签约|发布|披露|表示|指出|预计|"
    r"称|如|及|和|与|对|向|为|将|把|被|由|从|在|获|拟)"
)

_THEME_SPLIT_RE = re.compile(r"[/·、，,\s与及和—\-:：()（）]+")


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
    # Date-only strings such as "2026-12-24" (e.g. gov.cn DOCRELPUBTIME) -> 00:00:00+08:00
    if re.match(r"^\d{4}-\d{2}-\d{2}$", text):
        try:
            dt = datetime.fromisoformat(text + "T00:00:00+08:00")
            return int(dt.timestamp() * 1000)
        except ValueError:
            pass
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


def _canonical_symbol(raw: Any) -> str:
    text = str(raw or "").strip().upper()
    if not text:
        return ""
    if text.endswith(".HK"):
        head = text[:-3]
        if head.isdigit():
            return f"{head.zfill(5)}.HK"
        return text
    if re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ)", text):
        return text
    if re.fullmatch(r"\d{6}", text):
        if text.startswith(("60", "68")):
            return f"{text}.SH"
        if text.startswith(("00", "30")):
            return f"{text}.SZ"
        if text.startswith(("4", "8", "920")):
            return f"{text}.BJ"
    return text


def _is_english_text(text: str) -> bool:
    if not text:
        return False
    return bool(ASCII_LETTER_RE.search(text)) and not bool(CJK_RE.search(text))


def parse_rss_xml(
    xml_text: str,
    source_id: str,
    *,
    flag: int = 0,
    flag_note: str = "",
    lang: str = "en",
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
                    "lang": lang,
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
                "lang": lang,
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
    lang: str = "zh"


MEDIA_FEED_SPECS: tuple[MediaFeedSpec, ...] = (
    MediaFeedSpec("cls", "财联社", 2, 60_000, "ext_cls", "roll-list"),
    MediaFeedSpec("cls-hot", "财联社·热榜", 2, 10 * 60_000, "ext_cls", "hot-list"),
    MediaFeedSpec("wscn", "华尔街见闻", 2, 60_000, "ext_wallstreetcn", "lives"),
    MediaFeedSpec("wscn-hot", "华尔街见闻·最热", 2, 15 * 60_000, "ext_wallstreetcn", "popular"),
    MediaFeedSpec(
        "wscn-articles", "华尔街见闻·要闻", 2, 10 * 60_000, "ext_wallstreetcn", "global-articles"
    ),
    MediaFeedSpec("jin10", "金十数据", 2, 60_000, "ext_jin10", "flash-list"),
    MediaFeedSpec("jin10-top", "金十·重要事件", 2, 10 * 60_000, "ext_jin10", "priority-flash"),
    MediaFeedSpec("glh", "格隆汇", 2, 60_000, "ext_gelonghui", "live-flash"),
    MediaFeedSpec("em", "东方财富", 2, 60_000, "ext_eastmoney", "news"),
    MediaFeedSpec("ths", "同花顺", 2, 2 * 60_000, "ext_ths", "news"),
    MediaFeedSpec("sina", "新浪财经·热门", 3, 15 * 60_000, "ext_sina", "news"),
    MediaFeedSpec(
        "gov-policy",
        "一手·国务院政策",
        1,
        30 * 60_000,
        "ext_gov_cn",
        "latest-policy",
        flag=2,
        flag_note="国务院最新政策",
    ),
    MediaFeedSpec(
        "gov-news",
        "一手·中国政府网要闻",
        1,
        30 * 60_000,
        "ext_gov_cn",
        "news",
        flag=1,
        flag_note="中国政府网要闻",
    ),
    MediaFeedSpec(
        "hkex",
        "一手·港交所",
        1,
        30 * 60_000,
        "ext_hkex",
        "news-releases",
        flag=1,
        flag_note="港交所官方",
        lang="zh",
    ),
    MediaFeedSpec("cnbc", "海外·CNBC", 3, 10 * 60_000, "ext_cnbc", "rss", overseas=True, lang="en"),
    MediaFeedSpec(
        "marketwatch",
        "海外·MarketWatch",
        3,
        10 * 60_000,
        "ext_marketwatch",
        "rss",
        overseas=True,
        lang="en",
    ),
    MediaFeedSpec(
        "wsj", "海外·WSJ 市场", 3, 10 * 60_000, "ext_wsj", "rss", overseas=True, lang="en"
    ),
    MediaFeedSpec("ft", "海外·FT 市场", 3, 10 * 60_000, "ext_ft", "rss", overseas=True, lang="en"),
    MediaFeedSpec(
        "investing",
        "海外·Investing.com",
        3,
        10 * 60_000,
        "ext_investing",
        "rss",
        overseas=True,
        lang="en",
    ),
    MediaFeedSpec(
        "bbc", "海外·BBC 商业", 3, 10 * 60_000, "ext_bbc", "rss", overseas=True, lang="en"
    ),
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
        lang="en",
    ),
    MediaFeedSpec(
        "fed-speeches",
        "一手·美联储讲话",
        1,
        30 * 60_000,
        "ext_fed_text",
        "fed_speeches",
        overseas=True,
        flag=2,
        flag_note="美联储官员讲话",
        lang="en",
    ),
    MediaFeedSpec(
        "fed-monetary",
        "一手·FOMC声明",
        1,
        30 * 60_000,
        "ext_fed_text",
        "fed_press_monetary",
        overseas=True,
        flag=2,
        flag_note="FOMC货币政策声明",
        lang="en",
    ),
    MediaFeedSpec(
        "ecb", "一手·欧洲央行", 1, 30 * 60_000, "ext_ecb", "rss", overseas=True, lang="en"
    ),
    MediaFeedSpec(
        "bea", "一手·美国经济分析局", 1, 30 * 60_000, "ext_bea", "rss", overseas=True, lang="en"
    ),
    MediaFeedSpec(
        "boj", "一手·日本央行", 1, 30 * 60_000, "ext_boj", "rss", overseas=True, lang="en"
    ),
    MediaFeedSpec(
        "nvidia",
        "一手·NVIDIA 官方",
        1,
        30 * 60_000,
        "ext_nvidia",
        "rss",
        overseas=True,
        lang="en",
    ),
)


# ---------------------------------------------------------------------------
# Zero-LLM Deterministic Context Loaders (Holdings / Watchlist / Logic OS)
# ---------------------------------------------------------------------------


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def _sqlite_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _load_dim_asset_names(*, db_path: Path | None = None) -> dict[str, str]:
    """Read ``symbol -> name`` map read-only from WorkDisk PIT lake ``dim_assets`` (mtime-cached)."""
    try:
        resolved = db_path if db_path is not None else (pit_facade.select_root() / pit_facade.DB)
    except (pit_facade.LakeDenied, OSError):
        return {}
    if not resolved.is_file():
        return {}
    try:
        mtime_ns = resolved.stat().st_mtime_ns
    except OSError:
        return {}
    cached = _DIM_ASSET_NAMES_CACHE.get(resolved)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]
    try:
        conn = pit_facade.open_readonly(resolved)
    except (pit_facade.LakeDenied, sqlite3.Error, OSError):
        return {}
    try:
        if not _sqlite_table_exists(conn, "dim_assets"):
            _DIM_ASSET_NAMES_CACHE[resolved] = (mtime_ns, {})
            return {}
        rows = conn.execute(
            "SELECT symbol, name FROM dim_assets WHERE name IS NOT NULL AND name != ''"
        ).fetchall()
        mapping: dict[str, str] = {}
        for row in rows:
            sym = _canonical_symbol(row["symbol"])
            name = str(row["name"] or "").strip()
            if sym and name and name.upper() != sym:
                mapping[sym] = name
        _DIM_ASSET_NAMES_CACHE[resolved] = (mtime_ns, mapping)
        return mapping
    except sqlite3.Error as exc:
        log.warning("news_center_dim_assets_read_failed", error_type=type(exc).__name__)
        return {}
    finally:
        conn.close()


def _load_active_holdings(*, db_path: Path | None = None) -> list[dict[str, str]]:
    """Read active (OPEN) holdings read-only from WorkDisk PIT lake ``trade_decision_journal``."""
    try:
        resolved = db_path if db_path is not None else (pit_facade.select_root() / pit_facade.DB)
    except (pit_facade.LakeDenied, OSError):
        return []
    if not resolved.is_file():
        return []
    try:
        conn = pit_facade.open_readonly(resolved)
    except (pit_facade.LakeDenied, sqlite3.Error, OSError):
        return []
    try:
        if not _sqlite_table_exists(conn, "trade_decision_journal"):
            return []
        rows = conn.execute("""
            SELECT symbol, action, snapshot_7d_json
            FROM trade_decision_journal
            ORDER BY trade_date DESC, created_at DESC
            LIMIT 200
            """).fetchall()
        has_dim = _sqlite_table_exists(conn, "dim_assets")
        seen: dict[str, dict[str, str]] = {}
        for row in rows:
            sym = _canonical_symbol(row["symbol"])
            if not sym or sym in seen:
                continue
            action = str(row["action"] or "buy").strip().lower()
            env = _safe_json_loads(row["snapshot_7d_json"], {})
            if not isinstance(env, dict):
                env = {}
            status_val = str(
                env.get("status") or ("CLOSED" if env.get("exit_price") is not None else "OPEN")
            ).upper()
            if status_val == "CLOSED" or action in {"sell", "skip"}:
                continue
            name = str(env.get("name") or "").strip()
            if not name and has_dim:
                drow = conn.execute(
                    "SELECT name FROM dim_assets WHERE symbol = ? LIMIT 1", (sym,)
                ).fetchone()
                if drow and drow["name"]:
                    name = str(drow["name"]).strip()
            seen[sym] = {"symbol": sym, "name": name or sym}
        return list(seen.values())
    except sqlite3.Error as exc:
        log.warning("news_center_holdings_read_failed", error_type=type(exc).__name__)
        return []
    finally:
        conn.close()


def _load_watchlist_items(research: Any) -> list[dict[str, str]]:
    """Extract current user's watchlist items from ``research.store`` (zero I/O)."""
    store = getattr(research, "store", None)
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return []
    watchlists = data.get("watchlists")
    iter_wl = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else watchlists if isinstance(watchlists, list) else []
    )
    seen: dict[str, dict[str, str]] = {}
    for wl in iter_wl:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            sym = _canonical_symbol(entry.get("asset") or entry.get("code"))
            if not sym:
                continue
            name = str(entry.get("name") or entry.get("label") or entry.get("title") or "").strip()
            existing = seen.get(sym)
            if existing is None:
                seen[sym] = {"symbol": sym, "name": name or sym}
            elif existing["name"] == sym and name:
                existing["name"] = name
    return list(seen.values())


def _load_active_logic_themes(research: Any) -> list[dict[str, Any]]:
    """Read active Logic OS themes and linked entity aliases read-only from ``logic.sqlite3``."""
    store = getattr(research, "store", None)
    root = getattr(store, "root", None)
    if not root:
        return []
    db_path = Path(root) / "logic" / "logic.sqlite3"
    if not db_path.is_file():
        return []
    try:
        conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
    except (sqlite3.Error, OSError):
        return []
    try:
        if not _sqlite_table_exists(conn, "logic_themes"):
            return []
        theme_rows = conn.execute("""
            SELECT slug, name, domain, global_anchors_json, sw1_industries_json,
                   chain_json, nodes_json
            FROM logic_themes
            WHERE archived = 0
            """).fetchall()
        entities_by_slug: dict[str, list[tuple[str, str]]] = {}
        if _sqlite_table_exists(conn, "logic_entities"):
            ent_rows = conn.execute("""
                SELECT symbol, name, primary_theme_slug, secondary_themes_json
                FROM logic_entities
                WHERE archived = 0
                """).fetchall()
            for er in ent_rows:
                esym = _canonical_symbol(er["symbol"])
                ename = str(er["name"] or "").strip()
                slugs: list[str] = []
                p_slug = str(er["primary_theme_slug"] or "").strip()
                if p_slug:
                    slugs.append(p_slug)
                for sec in _safe_json_loads(er["secondary_themes_json"], []):
                    if isinstance(sec, str) and sec.strip():
                        slugs.append(sec.strip())
                for slug in slugs:
                    entities_by_slug.setdefault(slug, []).append((esym, ename))

        themes: list[dict[str, Any]] = []
        for row in theme_rows:
            slug = str(row["slug"] or "").strip()
            name = str(row["name"] or "").strip()
            if not slug or not name:
                continue
            symbols: set[str] = set()
            terms: set[str] = set()
            _add_theme_term(terms, name)
            for token in _THEME_SPLIT_RE.split(name):
                _add_theme_term(terms, token)
            for anchor in _safe_json_loads(row["global_anchors_json"], []):
                if isinstance(anchor, dict):
                    asym = _canonical_symbol(anchor.get("symbol"))
                    if asym:
                        symbols.add(asym)
                    _add_theme_term(terms, str(anchor.get("name") or ""))
            for ind in _safe_json_loads(row["sw1_industries_json"], []):
                if isinstance(ind, str) and len(ind.strip()) >= 3:
                    _add_theme_term(terms, ind)
            for coll_key in ("nodes_json", "chain_json"):
                for node in _safe_json_loads(row[coll_key], []):
                    if isinstance(node, dict):
                        for field in ("name", "title", "label"):
                            val = str(node.get(field) or "").strip()
                            if len(val) >= 3:
                                _add_theme_term(terms, val)
                    elif isinstance(node, str) and len(node.strip()) >= 3:
                        _add_theme_term(terms, node)
            for esym, ename in entities_by_slug.get(slug, []):
                if esym:
                    symbols.add(esym)
                _add_theme_term(terms, ename)
            themes.append(
                {
                    "slug": slug,
                    "name": name,
                    "symbols": sorted(symbols),
                    "terms": sorted(terms),
                }
            )
        return themes
    except sqlite3.Error as exc:
        log.warning("news_center_logic_themes_read_failed", error_type=type(exc).__name__)
        return []
    finally:
        conn.close()


def _is_blocked_short_name(name: str) -> bool:
    clean = name.strip()
    if len(clean) < 2:
        return True
    if len(clean) == 2 and clean in _GENERIC_ZH_2CHAR_BLOCKLIST:
        return True
    return bool(clean.isascii() and clean.upper() in _US_TICKER_STOPWORDS)


def _add_theme_term(bucket: set[str], raw: str) -> None:
    term = raw.strip()
    if not term or _is_blocked_short_name(term):
        return
    if term.isascii() and len(term) < 3:
        return
    bucket.add(term)


def _company_name_aliases(name: str) -> list[str]:
    """Return exact company full name and safe unambiguous stripped short name(s)."""
    clean = str(name or "").strip()
    if not clean:
        return []
    out: list[str] = []
    if not _is_blocked_short_name(clean):
        out.append(clean)
    # Strip trailing corporate suffixes iteratively (e.g. "腾讯控股" -> "腾讯", "小米集团-W" -> "小米")
    stripped = clean
    for _ in range(3):
        nxt = _CORP_SUFFIX_RE.sub("", stripped).strip()
        if not nxt or nxt == stripped:
            break
        stripped = nxt
    if (
        stripped
        and stripped != clean
        and not _is_blocked_short_name(stripped)
        and (not stripped.isascii() or len(stripped) >= 4)
    ):
        out.append(stripped)
    return out


@dataclass(frozen=True)
class _CompiledAssetRule:
    symbol: str
    name: str
    bare_cn_code: str
    bare_hk5_code: str
    bare_us_ticker: str
    zh_names: tuple[str, ...]
    ascii_patterns: tuple[re.Pattern[str], ...]


def _compile_asset_rule(entry: dict[str, Any]) -> _CompiledAssetRule | None:
    sym = _canonical_symbol(entry.get("symbol"))
    if not sym:
        return None
    name = str(entry.get("name") or sym).strip() or sym
    bare = sym.split(".", 1)[0]
    bare_cn = bare if re.fullmatch(r"\d{6}", bare) and sym.endswith((".SH", ".SZ", ".BJ")) else ""
    bare_hk5 = bare if re.fullmatch(r"\d{5}", bare) and sym.endswith(".HK") else ""
    bare_us = ""
    if (
        (sym.endswith(".US") or "." not in sym)
        and re.fullmatch(r"[A-Z]{2,5}", bare)
        and bare not in _US_TICKER_STOPWORDS
    ):
        bare_us = bare

    zh_names: list[str] = []
    ascii_pats: list[re.Pattern[str]] = []
    aliases = _company_name_aliases(name) if name != sym else []
    for known_sym, known_aliases in _KNOWN_GLOBAL_ALIASES:
        if sym == known_sym:
            for ka in known_aliases:
                if ka not in aliases:
                    aliases.append(ka)
    for alias in aliases:
        if alias.isascii():
            ascii_pats.append(
                re.compile(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", re.IGNORECASE)
            )
        else:
            zh_names.append(alias)
    if bare_us:
        ascii_pats.append(re.compile(rf"(?<![A-Za-z0-9]){re.escape(bare_us)}(?![A-Za-z0-9])"))
    return _CompiledAssetRule(
        symbol=sym,
        name=name,
        bare_cn_code=bare_cn,
        bare_hk5_code=bare_hk5,
        bare_us_ticker=bare_us,
        zh_names=tuple(dict.fromkeys(zh_names)),
        ascii_patterns=tuple(ascii_pats),
    )


def _clean_inline_company_name(raw: str) -> str:
    """Strip leading narrative/verb/punctuation prefixes from an inline name before ``(code)``."""
    name = str(raw or "").strip("·* \t\n\r")
    if raw.startswith(("*ST", "ST", "*st", "st")):
        name = raw.strip()
    for _ in range(3):
        m = _INLINE_PREFIX_NOISE_RE.match(name)
        if not m:
            break
        rest = name[m.end() :].strip()
        if len(rest) < 2:
            break
        name = rest
    if len(name) < 2 or len(name) > 12 or name.isdigit():
        return ""
    if _is_blocked_short_name(name):
        return ""
    if name.isascii() and len(name) < 3:
        return ""
    return name


def _extract_inline_asset_names(text: str) -> dict[str, str]:
    """Extract deterministic ``symbol -> company name`` pairs from patterns like ``伟明环保(603568.SH)``."""
    names: dict[str, str] = {}
    for m in _INLINE_NAME_CODE_RE.finditer(text):
        raw_name = m.group(1)
        raw_code = m.group(2).strip().upper()
        if re.fullmatch(r"[A-Z]{2,5}", raw_code):
            if raw_code in _US_TICKER_STOPWORDS:
                continue
            sym = f"{raw_code}.US"
        else:
            sym = _canonical_symbol(raw_code)
        if not sym or sym in names:
            continue
        clean_name = _clean_inline_company_name(raw_name)
        if clean_name and clean_name.upper() != sym and clean_name.upper() != sym.split(".", 1)[0]:
            names[sym] = clean_name
    return names


def _extract_explicit_symbols(text: str) -> list[str]:
    """Deterministically extract explicit A/HK/US securities mentioned in text."""
    found: list[str] = []
    seen: set[str] = set()

    def _add(sym: str) -> None:
        canon = _canonical_symbol(sym)
        if canon and canon not in seen:
            seen.add(canon)
            found.append(canon)

    for m in _EXPLICIT_CN_SUFFIX_RE.finditer(text):
        _add(f"{m.group(1)}.{m.group(2).upper()}")
    for m in _EXPLICIT_CN_BARE_RE.finditer(text):
        _add(m.group(1))
    for m in _EXPLICIT_HK_SUFFIX_RE.finditer(text):
        _add(f"{m.group(1).zfill(5)}.HK")
    for m in _EXPLICIT_US_SUFFIX_RE.finditer(text):
        ticker = m.group(1)
        if ticker not in _US_TICKER_STOPWORDS:
            _add(f"{ticker}.US")
    for m in _EXPLICIT_US_EXCHANGE_RE.finditer(text):
        ticker = m.group(1)
        if ticker not in _US_TICKER_STOPWORDS:
            _add(f"{ticker}.US")
    for m in _EXPLICIT_US_CASHTAG_RE.finditer(text):
        ticker = m.group(1)
        if ticker not in _US_TICKER_STOPWORDS:
            _add(f"{ticker}.US")
    for sym, aliases in _KNOWN_GLOBAL_ALIASES:
        for alias in aliases:
            if alias.isascii():
                if re.search(
                    rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text, re.IGNORECASE
                ):
                    _add(sym)
                    break
            elif alias in text:
                _add(sym)
                break
    return found


def _rule_matches_text(rule: _CompiledAssetRule, text: str, explicit_set: set[str]) -> bool:
    if rule.symbol in explicit_set:
        return True
    if rule.bare_cn_code and re.search(rf"(?<!\d){rule.bare_cn_code}(?!\d)", text):
        return True
    if rule.bare_hk5_code and re.search(rf"(?<!\d){rule.bare_hk5_code}(?!\d)", text):
        return True
    for zh in rule.zh_names:
        if zh in text:
            return True
    for pat in rule.ascii_patterns:
        if pat.search(text):
            return True
    return False


@dataclass(frozen=True)
class _CompiledThemeRule:
    slug: str
    name: str
    symbols: frozenset[str]
    zh_terms: tuple[str, ...]
    ascii_patterns: tuple[re.Pattern[str], ...]


def _compile_theme_rule(theme: dict[str, Any]) -> _CompiledThemeRule | None:
    slug = str(theme.get("slug") or "").strip()
    name = str(theme.get("name") or "").strip()
    if not slug or not name:
        return None
    raw_terms = list(theme.get("terms") or [])
    if not raw_terms:
        tmp: set[str] = set()
        _add_theme_term(tmp, name)
        for token in _THEME_SPLIT_RE.split(name):
            _add_theme_term(tmp, token)
        raw_terms = sorted(tmp)
    zh_terms: list[str] = []
    ascii_pats: list[re.Pattern[str]] = []
    for term in raw_terms:
        clean = str(term or "").strip()
        if not clean or _is_blocked_short_name(clean):
            continue
        if clean.isascii():
            if len(clean) >= 3:
                ascii_pats.append(
                    re.compile(rf"(?<![A-Za-z0-9]){re.escape(clean)}(?![A-Za-z0-9])", re.IGNORECASE)
                )
        else:
            zh_terms.append(clean)
    symbols = frozenset(_canonical_symbol(s) for s in (theme.get("symbols") or []) if s)
    return _CompiledThemeRule(
        slug=slug,
        name=name,
        symbols=symbols,
        zh_terms=tuple(dict.fromkeys(zh_terms)),
        ascii_patterns=tuple(ascii_pats),
    )


def _match_logic_themes(
    compiled_themes: list[_CompiledThemeRule],
    text: str,
    matched_assets: set[str],
) -> list[dict[str, str]]:
    if not compiled_themes:
        return []
    hits: list[dict[str, str]] = []
    for theme in compiled_themes:
        matched = bool(theme.symbols and (theme.symbols & matched_assets))
        if not matched:
            for zh in theme.zh_terms:
                if zh in text:
                    matched = True
                    break
        if not matched:
            for pat in theme.ascii_patterns:
                if pat.search(text):
                    matched = True
                    break
        if matched:
            hits.append({"slug": theme.slug, "name": theme.name})
    hits.sort(key=lambda item: item["slug"])
    return hits[:4]


def _annotate_events_context(
    events: list[dict[str, Any]],
    *,
    holdings: list[dict[str, Any]] | None = None,
    watchlist: list[dict[str, Any]] | None = None,
    logic_themes: list[dict[str, Any]] | None = None,
    asset_names: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically attach holding, watchlist, asset, name, and Logic OS theme matches."""
    holding_rules = [
        rule for entry in (holdings or []) if (rule := _compile_asset_rule(entry)) is not None
    ]
    holding_symbols = {rule.symbol for rule in holding_rules}
    watchlist_rules = [
        rule
        for entry in (watchlist or [])
        if (rule := _compile_asset_rule(entry)) is not None and rule.symbol not in holding_symbols
    ]
    theme_rules = [
        rule for entry in (logic_themes or []) if (rule := _compile_theme_rule(entry)) is not None
    ]

    holding_hits: dict[str, int] = {rule.symbol: 0 for rule in holding_rules}
    holding_names: dict[str, str] = {rule.symbol: rule.name for rule in holding_rules}
    watchlist_hits: dict[str, int] = {rule.symbol: 0 for rule in watchlist_rules}
    watchlist_names: dict[str, str] = {rule.symbol: rule.name for rule in watchlist_rules}
    dim_names = asset_names or {}

    for ev in events:
        combined = " ".join(
            part
            for part in (
                str(ev.get("title") or ""),
                str(ev.get("titleEn") or ""),
                str(ev.get("text") or ""),
            )
            if part
        )
        explicit_syms = _extract_explicit_symbols(combined)
        explicit_set = set(explicit_syms)
        inline_names = _extract_inline_asset_names(combined) if explicit_syms else {}

        ev_holdings: list[dict[str, str]] = []
        for rule in holding_rules:
            if _rule_matches_text(rule, combined, explicit_set):
                ev_holdings.append({"symbol": rule.symbol, "name": rule.name})
                holding_hits[rule.symbol] += 1

        ev_watchlist: list[dict[str, str]] = []
        for rule in watchlist_rules:
            if _rule_matches_text(rule, combined, explicit_set):
                ev_watchlist.append({"symbol": rule.symbol, "name": rule.name})
                watchlist_hits[rule.symbol] += 1

        assets_ordered: list[str] = []
        assets_seen: set[str] = set()
        for sym in (
            [item["symbol"] for item in ev_holdings]
            + [item["symbol"] for item in ev_watchlist]
            + explicit_syms
        ):
            if sym not in assets_seen:
                assets_seen.add(sym)
                assets_ordered.append(sym)

        ev_asset_names: dict[str, str] = {}
        for sym in assets_ordered:
            resolved_name = ""
            h_name = holding_names.get(sym, "")
            if h_name and h_name.upper() != sym:
                resolved_name = h_name
            if not resolved_name:
                w_name = watchlist_names.get(sym, "")
                if w_name and w_name.upper() != sym:
                    resolved_name = w_name
            if not resolved_name:
                resolved_name = inline_names.get(sym, "")
            if not resolved_name:
                d_name = dim_names.get(sym, "")
                if d_name and d_name.upper() != sym:
                    resolved_name = d_name
            if not resolved_name:
                resolved_name = _KNOWN_GLOBAL_DISPLAY_NAMES.get(sym, "")
            if resolved_name:
                ev_asset_names[sym] = resolved_name

        ev_themes = _match_logic_themes(theme_rules, combined, assets_seen)

        ev["matched_holdings"] = ev_holdings
        ev["matched_watchlist"] = ev_watchlist
        ev["matched_assets"] = assets_ordered
        ev["matched_asset_names"] = ev_asset_names
        ev["matched_logic_themes"] = ev_themes

    holdings_stats = [
        {"symbol": sym, "name": holding_names[sym], "hits": hits}
        for sym, hits in sorted(holding_hits.items(), key=lambda pair: (-pair[1], pair[0]))
        if hits > 0
    ]
    watchlist_stats = [
        {"symbol": sym, "name": watchlist_names[sym], "hits": hits}
        for sym, hits in sorted(watchlist_hits.items(), key=lambda pair: (-pair[1], pair[0]))
        if hits > 0
    ]
    return holdings_stats, watchlist_stats


# ---------------------------------------------------------------------------
# Lightweight Model Resolution & Translation Helpers (Non-blocking + On-demand)
# ---------------------------------------------------------------------------


async def _resolve_lightweight_model(research: Any) -> tuple[str, str, str | None] | None:
    """Resolve user's configured lightweight chat-completions endpoint without raising."""
    if research is None:
        return None
    store = getattr(research, "store", None)
    store_data = getattr(store, "data", None)
    store_root = getattr(store, "root", None)
    default_model = getattr(research, "default_model", None)
    if not isinstance(default_model, dict) or not isinstance(store_data, dict) or not store_root:
        return None

    provider = str(default_model.get("provider") or "").strip()
    model = str(default_model.get("model") or "").strip()
    if not provider or not model:
        return None

    if provider == "deepseek-official":
        if store_data.get("model_configuration_uncertain") or store_data.get(
            "model_credential_cleared"
        ):
            return None
        try:
            key = await asyncio.to_thread(
                _resolve_model_credential, store_root, "RESEARCH_DSH_API_KEY"
            )
        except Exception:  # noqa: BLE001 - credential backend details are private
            return None
        if not key:
            return None
        light_model = "deepseek-chat" if "reasoner" in model.lower() else model
        return "https://api.deepseek.com/chat/completions", light_model, str(key)

    if provider == "openai-compatible":
        if store_data.get("compatible_model_configuration_uncertain"):
            return None
        compat_fn = getattr(research, "compatible_connection", None)
        if not callable(compat_fn):
            return None
        try:
            config = compat_fn()
        except Exception:  # noqa: BLE001 - invalid/unconfigured compatible connection
            return None
        if not isinstance(config, dict) or not config.get("base_url"):
            return None
        key: str | None = None
        if config.get("credential_mode") == "api_key":
            if store_data.get("compatible_model_credential_cleared"):
                return None
            try:
                resolved = await asyncio.to_thread(
                    _resolve_model_credential, store_root, "RESEARCH_COMPAT_API_KEY"
                )
            except Exception:  # noqa: BLE001 - credential backend details are private
                return None
            if not resolved:
                return None
            key = str(resolved)
        endpoint = str(config["base_url"]).rstrip("/") + "/chat/completions"
        return endpoint, str(config.get("model") or model), key

    return None


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = CODE_FENCE_RE.sub("", cleaned).strip()
    return cleaned


async def _call_chat_json(
    endpoint: str,
    model: str,
    api_key: str | None,
    *,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 1200,
    timeout: float = 20.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": max_tokens,
        "stream": False,
    }
    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(timeout, connect=8.0),
        "follow_redirects": False,
    }
    if transport is not None:
        client_kwargs["transport"] = transport
    async with httpx.AsyncClient(**client_kwargs) as client:
        resp = await client.post(endpoint, headers=headers, json=payload)
        resp.raise_for_status()
        body = resp.json()
    choices = body.get("choices") if isinstance(body, dict) else None
    if not isinstance(choices, list) or not choices:
        raise ValueError("empty_model_choices")
    content = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip()
    if not content:
        raise ValueError("empty_model_content")
    parsed = json.loads(_strip_json_fences(content))
    if not isinstance(parsed, dict):
        raise TypeError("invalid_json_object")
    return parsed


async def _translate_headline_batch_via_llm(
    research: Any,
    batch: dict[str, str],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, str] | None:
    """Translate ``{item_id: english_headline}`` into Chinese headlines; returns ``None`` if unconfigured."""
    if not batch:
        return {}
    resolved = await _resolve_lightweight_model(research)
    if resolved is None:
        return None
    endpoint, model, api_key = resolved
    system_prompt = (
        "你是买方投研资讯编辑。请将输入的英文财经新闻标题逐条译为简洁、专业、准确的中文标题。"
        "保留公司名、机构名、代码和关键数字，不编造事实。"
        "仅返回一个 JSON 对象，键与输入 ID 完全一致，值为对应中文标题，不要输出任何额外文字。"
    )
    parsed = await _call_chat_json(
        endpoint,
        model,
        api_key,
        system_prompt=system_prompt,
        user_prompt=json.dumps(batch, ensure_ascii=False),
        max_tokens=1600,
        timeout=20.0,
        transport=transport,
    )
    out: dict[str, str] = {}
    for item_id in batch:
        val = parsed.get(item_id)
        if isinstance(val, str):
            clean = WS_RE.sub(" ", val).strip()[:160]
            if clean:
                out[item_id] = clean
    return out


async def translate_event_body(
    research: Any,
    title: str,
    text: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, str]:
    """On-demand fulltext translation helper for the News Center reader drawer."""
    clean_title = str(title or "").strip()[:500]
    clean_text = str(text or "").strip()[:6000]
    if not clean_title and not clean_text:
        raise StoreError("待翻译内容不能为空", "news_center_translate_empty", 422)

    cache_key = hashlib.sha256(f"{clean_title}\n---\n{clean_text}".encode()).hexdigest()
    cached = _BODY_TRANSLATE_CACHE.get(cache_key)
    if cached is not None:
        _BODY_TRANSLATE_CACHE.move_to_end(cache_key)
        return dict(cached)

    resolved = await _resolve_lightweight_model(research)
    if resolved is None:
        return {
            "translated_title": clean_title,
            "translated_text": clean_text,
            "status": "unconfigured",
        }
    endpoint, model, api_key = resolved
    system_prompt = (
        "你是买方投研财经翻译编辑。请将给定的英文财经新闻标题与正文译为自然、准确、简洁的中文。"
        "保留公司名、机构名、股票代码、数值与时间，不增删事实。"
        '严格返回 JSON 对象：{"translated_title": "...", "translated_text": "..."}，不要输出多余说明。'
    )
    user_payload = json.dumps({"title": clean_title, "text": clean_text}, ensure_ascii=False)
    try:
        parsed = await _call_chat_json(
            endpoint,
            model,
            api_key,
            system_prompt=system_prompt,
            user_prompt=user_payload,
            max_tokens=2048,
            timeout=25.0,
            transport=transport,
        )
        tr_title = WS_RE.sub(" ", str(parsed.get("translated_title") or clean_title)).strip()[:500]
        tr_text = str(parsed.get("translated_text") or clean_text).strip()[:6000]
        result = {
            "translated_title": tr_title or clean_title,
            "translated_text": tr_text or clean_text,
            "status": "ok",
        }
        _BODY_TRANSLATE_CACHE[cache_key] = result
        while len(_BODY_TRANSLATE_CACHE) > MAX_BODY_TRANSLATE_CACHE:
            _BODY_TRANSLATE_CACHE.popitem(last=False)
        return dict(result)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        status = "rate_limited" if code == 429 else "unavailable"
        log.warning("news_center_translate_body_http_failed", status_code=code)
        return {
            "translated_title": clean_title,
            "translated_text": clean_text,
            "status": status,
        }
    except (httpx.HTTPError, ValueError, TypeError, OSError) as exc:
        log.warning("news_center_translate_body_failed", error_type=type(exc).__name__)
        return {
            "translated_title": clean_title,
            "translated_text": clean_text,
            "status": "unavailable",
        }


# ---------------------------------------------------------------------------
# Event Clustering & Snapshot Projection
# ---------------------------------------------------------------------------


def build_events(
    items: list[dict[str, Any]],
    *,
    now_ms: int | None = None,
    holdings: list[dict[str, Any]] | None = None,
    watchlist: list[dict[str, Any]] | None = None,
    logic_themes: list[dict[str, Any]] | None = None,
    asset_names: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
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

        lead_title = str(lead.get("title") or "")
        lead_title_en = str(lead.get("titleEn") or "")
        if not lead_title_en and lead.get("lang") == "en" and _is_english_text(lead_title):
            lead_title_en = lead_title

        events.append(
            {
                "id": lead_id,
                "ts": int(cl["last"]),
                "first": int(cl["first"]),
                "title": lead_title,
                "titleEn": lead_title_en,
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
                "matched_holdings": [],
                "matched_watchlist": [],
                "matched_assets": [],
                "matched_asset_names": {},
                "matched_logic_themes": [],
            }
        )

    events.sort(key=lambda e: e["ts"], reverse=True)
    _annotate_events_context(
        events,
        holdings=holdings,
        watchlist=watchlist,
        logic_themes=logic_themes,
        asset_names=asset_names,
    )
    return events


def build_snapshot(
    items: list[dict[str, Any]],
    source_states: dict[str, dict[str, Any]],
    *,
    now_ms: int | None = None,
    holdings: list[dict[str, Any]] | None = None,
    watchlist: list[dict[str, Any]] | None = None,
    logic_themes: list[dict[str, Any]] | None = None,
    asset_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Project clustered events, top hot cards, 6h category trend, 24h words, digest, and stats."""
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    events = build_events(items, now_ms=now)
    holdings_stats, watchlist_stats = _annotate_events_context(
        events,
        holdings=holdings,
        watchlist=watchlist,
        logic_themes=logic_themes,
        asset_names=asset_names,
    )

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
        "holdings_stats": holdings_stats,
        "watchlist_stats": watchlist_stats,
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


HeadlineTranslator = Callable[[Any, dict[str, str]], Awaitable[dict[str, str] | None]]


class _AccountNewsCenter:
    """Per-account 48h cache, SWR refresh coordinator, and async headline translator."""

    def __init__(
        self,
        cache_path: Path,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        headline_translator: HeadlineTranslator | None = None,
    ) -> None:
        self.cache_path = cache_path
        self._transport = transport
        self._headline_translator = headline_translator
        self._store: dict[str, dict[str, Any]] = {}
        self._translations: dict[str, str] = {}
        self._translate_cooldown: dict[str, int] = {}
        self._translate_task: asyncio.Task[None] | None = None
        self._store_version = 1
        self._snap: dict[str, Any] | None = None
        self._snap_version = 0
        self._snap_context_sig = ""
        self._last_build_ms = 0
        self._last_save_ms = 0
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
            self._translations.pop(key, None)
        return True

    def _apply_cached_translation(self, item: dict[str, Any]) -> None:
        item_id = str(item.get("id") or "")
        raw_title = str(item.get("title") or "")
        if (
            (item.get("lang") == "en" or item.get("overseas"))
            and not item.get("titleEn")
            and _is_english_text(raw_title)
        ):
            item["titleEn"] = raw_title
        translated = self._translations.get(item_id)
        if translated:
            if not item.get("titleEn") and _is_english_text(str(item.get("title") or "")):
                item["titleEn"] = str(item.get("title") or "")
            item["title"] = translated

    def _load_cache(self) -> None:
        if not self.cache_path.is_file():
            return
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            saved_translations = payload.get("translations")
            if isinstance(saved_translations, dict):
                for k, v in saved_translations.items():
                    if isinstance(k, str) and isinstance(v, str) and v.strip():
                        self._translations[k] = v.strip()[:160]
            now_ms = int(time.time() * 1000)
            for item in payload.get("items") or []:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("id") or "")
                ts = int(item.get("ts") or 0)
                if item_id and ts > 0 and now_ms - ts < KEEP_MS:
                    self._apply_cached_translation(item)
                    self._store[item_id] = item
            # Prune orphaned translation entries
            self._translations = {k: v for k, v in self._translations.items() if k in self._store}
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
            active_ids = {str(it.get("id") or "") for it in items}
            translations = {k: v for k, v in self._translations.items() if k in active_ids and v}
            payload = {
                "schema_version": 2,
                "saved_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "items": items,
                "translations": translations,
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

    def _collect_context(
        self, research: Any
    ) -> tuple[
        list[dict[str, str]], list[dict[str, str]], list[dict[str, Any]], dict[str, str], str
    ]:
        holdings = _load_active_holdings() if research is not None else []
        watchlist = _load_watchlist_items(research) if research is not None else []
        logic_themes = _load_active_logic_themes(research) if research is not None else []
        asset_names = _load_dim_asset_names() if research is not None else {}
        sig = hashlib.sha256(
            json.dumps(
                {"h": holdings, "w": watchlist, "t": logic_themes, "dn": len(asset_names)},
                ensure_ascii=False,
                sort_keys=True,
            ).encode()
        ).hexdigest()
        return holdings, watchlist, logic_themes, asset_names, sig

    def _rebuild_snapshot(self, research: Any = None) -> dict[str, Any]:
        holdings, watchlist, logic_themes, asset_names, sig = self._collect_context(research)
        self._snap = build_snapshot(
            list(self._store.values()),
            self._source_states,
            holdings=holdings,
            watchlist=watchlist,
            logic_themes=logic_themes,
            asset_names=asset_names,
        )
        self._last_build_ms = int(time.time() * 1000)
        self._snap_version = self._store_version
        self._snap_context_sig = sig
        return self._snap

    def _collect_untranslated_batch(self, *, now_ms: int) -> dict[str, str]:
        candidates = sorted(
            self._store.values(),
            key=lambda x: int(x.get("ts") or 0),
            reverse=True,
        )
        batch: dict[str, str] = {}
        for item in candidates:
            if len(batch) >= TRANSLATE_BATCH_SIZE:
                break
            item_id = str(item.get("id") or "")
            if not item_id or item_id in self._translations:
                continue
            if now_ms < int(self._translate_cooldown.get(item_id) or 0):
                continue
            raw_title = str(item.get("title") or "").strip()
            if not raw_title or not item.get("overseas"):
                continue
            if not _is_english_text(raw_title):
                continue
            batch[item_id] = str(item.get("titleEn") or raw_title)
        return batch

    def _schedule_headline_translation(self, research: Any) -> None:
        """Kick off a bounded, non-blocking background task to translate overseas English titles."""
        if research is None and self._headline_translator is None:
            return
        if self._translate_task is not None and not self._translate_task.done():
            return
        now_ms = int(time.time() * 1000)
        batch = self._collect_untranslated_batch(now_ms=now_ms)
        if not batch:
            return

        async def _run_translate() -> None:
            try:
                if self._headline_translator is not None:
                    translated = await self._headline_translator(research, batch)
                else:
                    translated = await _translate_headline_batch_via_llm(research, batch)
                if translated is None:
                    # Model unconfigured -> silent graceful no-op with cooldown
                    until = int(time.time() * 1000) + TRANSLATE_ERROR_COOLDOWN_MS
                    for item_id in batch:
                        self._translate_cooldown[item_id] = until
                    return
                changed = False
                for item_id, zh_title in translated.items():
                    clean_zh = WS_RE.sub(" ", str(zh_title or "")).strip()[:160]
                    if not clean_zh:
                        continue
                    self._translations[item_id] = clean_zh
                    self._translate_cooldown.pop(item_id, None)
                    item = self._store.get(item_id)
                    if item is not None:
                        if not item.get("titleEn") and _is_english_text(
                            str(item.get("title") or "")
                        ):
                            item["titleEn"] = str(item.get("title") or "")
                        if item.get("title") != clean_zh:
                            item["title"] = clean_zh
                            cats = _classify(
                                f"{item['title']} {item.get('titleEn', '')} {item.get('text', '')}"
                            )
                            if item.get("overseas") and "海外" not in cats:
                                cats.append("海外")
                            item["cats"] = cats
                            item["score"] = _score_of(item)
                            changed = True
                if changed:
                    self._store_version += 1
                    self._save_cache(force=True)
            except httpx.HTTPStatusError as exc:
                cooldown = (
                    TRANSLATE_RATE_LIMIT_COOLDOWN_MS
                    if exc.response.status_code == 429
                    else TRANSLATE_ERROR_COOLDOWN_MS
                )
                until = int(time.time() * 1000) + cooldown
                for item_id in batch:
                    self._translate_cooldown[item_id] = until
                log.warning(
                    "news_center_headline_translate_http_failed",
                    status_code=exc.response.status_code,
                )
            except Exception as exc:  # noqa: BLE001 - translation is strictly best-effort
                until = int(time.time() * 1000) + TRANSLATE_ERROR_COOLDOWN_MS
                for item_id in batch:
                    self._translate_cooldown[item_id] = until
                log.warning(
                    "news_center_headline_translate_failed",
                    error_type=type(exc).__name__,
                )

        task = asyncio.create_task(_run_translate())
        self._translate_task = task
        self._background_tasks.add(task)

        def _cleanup(done_task: asyncio.Task[None]) -> None:
            self._background_tasks.discard(done_task)
            if self._translate_task is done_task:
                self._translate_task = None

        task.add_done_callback(_cleanup)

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

        if sid == "wscn-articles":
            data = await _fetch_json(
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
                        "url": safe_url(x.get("uri"))
                        or f"https://wallstreetcn.com/articles/{item_id}",
                        "flag": 1 if article_idx <= 5 else 0,
                        "flagNote": "见闻要闻",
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

        if sid == "glh":
            data = await _fetch_json(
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
                    level = int(x.get("level") or 0)
                except (TypeError, ValueError):
                    level = 0
                flag = 2 if level >= 2 else (1 if level == 1 else 0)
                out.append(
                    {
                        "id": f"glh:{item_id}",
                        "ts": _parse_ts_ms(x.get("createTimestamp") or x.get("updateTimestamp")),
                        "title": title,
                        "text": text,
                        "url": safe_url(x.get("route"))
                        or f"https://www.gelonghui.com/live/{item_id}",
                        "flag": flag,
                        "flagNote": "格隆汇重点" if flag else "",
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

        if sid in ("gov-policy", "gov-news"):
            rows = await _fetch_json(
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
        xml_text = await _fetch_text(client, base_url, timeout=timeout)
        return parse_rss_xml(
            xml_text, sid, flag=spec.flag, flag_note=spec.flag_note, lang=spec.lang
        )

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
                                "lang": x.get("lang") or spec.lang or "zh",
                                "firstSeen": (prev or {}).get("firstSeen") or now_poll,
                            }
                            if item["lang"] == "en" and _is_english_text(item["title"]):
                                item["titleEn"] = item.get("titleEn") or item["title"]
                            self._apply_cached_translation(item)
                            item["flag"] = max(
                                int(item.get("flag") or 0), int((prev or {}).get("flag") or 0)
                            )
                            if not item.get("flagNote") and (prev or {}).get("flagNote"):
                                item["flagNote"] = prev["flagNote"]
                            cats = _classify(
                                f"{item['title']} {item.get('titleEn', '')} {item.get('text', '')}"
                            )
                            if item["overseas"] and "海外" not in cats:
                                cats.append("海外")
                            if spec.id in ("gov-policy", "gov-news") and "政策·监管" not in cats:
                                cats.append("政策·监管")
                            if spec.id == "hkex" and "港股" not in cats:
                                cats.append("港股")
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
                self._translations.pop(k, None)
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

    def _schedule_background_refresh(self, *, force: bool = False, research: Any = None) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            return

        async def _bg() -> None:
            try:
                await self.refresh(force=force)
                self._schedule_headline_translation(research)
                if self._snap_version != self._store_version:
                    self._rebuild_snapshot(research)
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

    def _needs_rebuild(self, *, now_ms: int, sig: str) -> tuple[bool, bool]:
        stale_time = (now_ms - self._last_build_ms) >= 30_000
        stale_data = self._snap_version != self._store_version
        stale_ctx = self._snap_context_sig != sig
        return (stale_time or stale_data or stale_ctx), stale_time

    async def get_feed(self, *, refresh: bool = False, research: Any = None) -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        if refresh:
            await self.refresh(force=True)
            self._schedule_headline_translation(research)
            return self._rebuild_snapshot(research)

        holdings, watchlist, logic_themes, asset_names, sig = self._collect_context(research)
        if self._snap is not None:
            needs_rebuild, stale_time = self._needs_rebuild(now_ms=now_ms, sig=sig)
            if not needs_rebuild:
                self._schedule_headline_translation(research)
                return self._snap
            snap = build_snapshot(
                list(self._store.values()),
                self._source_states,
                holdings=holdings,
                watchlist=watchlist,
                logic_themes=logic_themes,
                asset_names=asset_names,
            )
            self._snap = snap
            self._last_build_ms = now_ms
            self._snap_version = self._store_version
            self._snap_context_sig = sig
            if stale_time:
                self._schedule_background_refresh(force=False, research=research)
            self._schedule_headline_translation(research)
            return snap

        # SWR cold-start: return persisted snapshot immediately while refreshing in background.
        if self._store:
            snap = build_snapshot(
                list(self._store.values()),
                self._source_states,
                holdings=holdings,
                watchlist=watchlist,
                logic_themes=logic_themes,
                asset_names=asset_names,
            )
            self._snap = snap
            self._last_build_ms = now_ms
            self._snap_version = self._store_version
            self._snap_context_sig = sig
            self._schedule_background_refresh(force=True, research=research)
            self._schedule_headline_translation(research)
            return snap

        await self.refresh(force=True)
        self._schedule_headline_translation(research)
        return self._rebuild_snapshot(research)


class NewsCenterService:
    """Account-scoped coordinator for the multi-source News Center."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        headline_translator: HeadlineTranslator | None = None,
    ) -> None:
        self._transport = transport
        self._headline_translator = headline_translator
        self._instances: dict[Path, _AccountNewsCenter] = {}

    def _for_research(self, research: Any) -> _AccountNewsCenter:
        root = Path(research.store.root) / "discovery" / CACHE_FILENAME
        instance = self._instances.get(root)
        if instance is None:
            instance = _AccountNewsCenter(
                root,
                transport=self._transport,
                headline_translator=self._headline_translator,
            )
            self._instances[root] = instance
        return instance

    async def get_feed(self, research: Any, *, refresh: bool = False) -> dict[str, Any]:
        if tenant_policy.local_data_bridge_required():
            raise StoreError(
                "当前多用户租户模式需通过本机数据桥访问外部资讯源",
                "local_data_bridge_required",
                403,
            )
        return await self._for_research(research).get_feed(refresh=refresh, research=research)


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
