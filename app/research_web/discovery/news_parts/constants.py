"""Constants, feed specs, taxonomy, text/time/scoring helpers, and RSS parsing for News Center."""

from __future__ import annotations

import hashlib
import html
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from ...datahub.external_sources import EXTERNAL_SOURCES
from ..sources import safe_url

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
