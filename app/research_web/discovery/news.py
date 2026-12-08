"""Bounded raw Intel news identities; no URL fetching, model or event fabrication."""

import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from core.observability import get_logger

from .models import DiscoveryError
from .sources import (
    canonical_assets,
    digest,
    display_fields,
    evidence_projection,
    objects,
    safe_url,
    stamp,
    string,
)

log = get_logger(__name__)
MAX_NEWS = 180
CLOCK_FIELDS = {"retrieved_at", "acquired_at", "fetched_at"}
RADAR_TIMEZONE = ZoneInfo("Asia/Shanghai")

# Aligned 1:1 with SkillsWorkspace INSTITUTE_GROUPS_CATALOG (总量 3 组 + 产业 6 组)
_SECTOR_REGEX_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "策略研究",
        re.compile(
            r"(?:大宗交易|资金净流[出入]|北向资金|融资融券|两融|股票市场|债券市场|"
            r"美股|港股|a股|沪指|深成指|创业板|科创板|纳斯达克|标普|道指|罗素\d+|恒生指数|恒生科技|"
            r"策略师|年末行情|盈利担忧|估值|风格轮动|牛市|熊市|涨停|跌停|回购|分红|"
            r"\b(?:etf|s&p\s*500|nasdaq|dow\s*jones|russell\s*2000|equities|bond\s*market|stock\s*market|market\s*rally|wall\s*street)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "宏观经济",
        re.compile(
            r"(?:央行|美联储|欧央行|欧洲央行|日本央行|英国央行|通胀|降息|降准|社融|财政|"
            r"外汇储备|非农|失业率|就业|货币政策|利率|国债|收益率|汇率|人民币|美元指数|经济增长|"
            r"\b(?:fomc|cpi|ppi|gdp|pmi|fed|ecb|boj|pce|inflation|central\s*bank|federal\s*reserve|interest\s*rate|payroll|treasury|macro)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "地缘与政策",
        re.compile(
            r"(?:地缘|关税|制裁|贸易战|外交|大使|领事|国新办|国务院|发改委|商务部|证监会|"
            r"欧盟|北约|联合国|中东|俄乌|霍尔木兹|军事|军演|冲突|选举|国会|白宫|监管|反垄断|法案|"
            r"\b(?:tariff|sanction|geopolitic|embargo|nato|diplomat|election|congress|white\s*house|wto|regulation|antitrust|ministry)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "医药保健",
        re.compile(
            r"(?:医药|创新药|医疗|生物制药|生物科技|疫苗|医保|临床|器械|药企|医院|癌症|肿瘤|基因|"
            r"\b(?:pharma|biotech|fda|adc|clinical\s*trial|drug|vaccine|medical|healthcare|hospital|glp-1|oncology)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "能源与基建",
        re.compile(
            r"(?:原油|石油|油价|油轮|天然气|液化气|氢气管道|煤炭|钢铁|有色|黄金|白银|铜价|铝|"
            r"稀土|矿业|铁矿|钻石|化工|航运|港口|港区|集装箱|海运|管道|公用事业|基建|水泥|电力供应|"
            r"\b(?:crude|oil\s*price|oil|opec|lng|natural\s*gas|coal|mining|diamond|copper|gold|silver|shipping|tanker|port|pipeline|freight|utility|refinery)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "制造与新能源",
        re.compile(
            r"(?:新能源车|电动车|车企|汽车|智驾|智能驾驶|无人驾驶|自动驾驶|电池|锂电|固态电池|换电|"
            r"光伏|储能|风电|核聚变|核电|电网|特高压|机器人|具身智能|低空|无人机|军工|航空|造船|"
            r"工业设备|制造业|奥迪|大众|宝马|奔驰|丰田|本田|特斯拉|比亚迪|蔚来|小鹏|理想|宁德时代|"
            r"\b(?:ev|evs|electric\s*vehicle|battery|battery\s*swap|solar|pv|energy\s*storage|wind\s*power|robotics|humanoid|automaker|auto|car|tesla|byd|audi|volkswagen|ford|gm|aerospace|defense|manufacturing)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "大科技",
        re.compile(
            r"(?:人工智能|大模型|智能体|算力|智算|光模块|液冷|芯片|半导体|晶圆|光刻|存储|"
            r"软件|云计算|数据中心|数据要素|互联网|网络安全|网络攻击|防火墙|卫星|商业航天|火箭|通信|电信|5g|6g|"
            r"\b(?:ai|llm|gpu|cpu|hbm|npu|tpu|openai|nvidia|anthropic|deepseek|microsoft|google|meta|apple|amazon|tsmc|asml|amd|intel|spacex|starlink|semiconductor|chip|chips|cloud|datacenter|data\s*center|cybersecurity|satellite|saas|agent|agents)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "金融与地产",
        re.compile(
            r"(?:银行|网银|券商|证券|保险|信托|基金公司|资管|期货|并购|收购|重组|房企|房地产|地产|楼市|房贷|金融科技|支付|"
            r"\b(?:bank|banking|insurer|insurance|mortgage|real\s*estate|property|ipo|acquires|acquisition|merger|fintech|brokerage|private\s*equity|wealth\s*management)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "大消费",
        re.compile(
            r"(?:白酒|茅台|五粮液|啤酒|乳业|食品|饮料|消费|零售|电商|餐饮|酒店|旅游|免税|"
            r"家电|鞋服|运动品牌|耐克|阿迪|奢侈品|影视|游戏|教育|农林牧渔|生猪|养殖|"
            r"\b(?:retail|consumer|nike|adidas|beverage|food|apparel|e-commerce|hotel|tourism|luxury|gaming|restaurant|supermarket)\b)",
            re.IGNORECASE,
        ),
    ),
)

_HIGH_PRIORITY_TERMS: tuple[str, ...] = (
    "重磅",
    "突发",
    "央行",
    "美联储",
    "fomc",
    "降息",
    "降准",
    "关税",
    "cpi",
    "非农",
    "gdp",
    "业绩预告",
    "业绩快报",
    "重大合同",
    "中标",
    "资本开支",
    "capex",
    "并购",
    "重组",
    "回购",
    "增持",
    "涨停",
    "跌停",
    "证监会",
    "国务院",
    "突破",
    "获批",
    "ipo",
    "fed",
    "tariff",
    "earnings",
    "billion",
    "guidance",
    "acquires",
    "nvidia",
    "openai",
    "rate cut",
    "central bank",
    "下跌逾",
    "上涨逾",
    "涨超",
    "跌超",
    "涨近",
    "跌近",
    "大涨",
    "大跌",
    "暴涨",
    "暴跌",
    "新高",
    "新低",
    "财报",
    "超预期",
)

_GLOBAL_TERMS: tuple[str, ...] = (
    "美联储",
    "fomc",
    "fed",
    "美股",
    "纳斯达克",
    "标普",
    "道指",
    "欧央行",
    "日本央行",
    "英国央行",
    "美国",
    "欧洲",
    "japan",
    "u.s.",
    "bloomberg",
    "reuters",
    "wsj",
    "federal reserve",
)

_EXPLICIT_CN_CODE_RE = re.compile(r"[（(]\s*(\d{6})\s*[）)]")
_EXPLICIT_QUALIFIED_CODE_RE = re.compile(r"\b(\d{6}\.(?:SH|SZ|BJ)|\d{4,5}\.HK)\b", re.IGNORECASE)


def classify_sector(title: str, description: str = "", raw_category: str = "") -> str:
    """Deterministic zero-token classifier aligned 1:1 with Skill Institute groups."""
    raw = (raw_category or "").strip().casefold()
    text = f"{title} {description[:260]}"

    # 1. Respect clean upstream industry categories first when unambiguous
    if any(k in raw for k in ("生物医药", "医药", "健康")):
        return "医药保健"
    if any(k in raw for k in ("汽车", "新能源车", "机器人", "自动化")):
        return "制造与新能源"
    if any(k in raw for k in ("半导体", "芯片", "ai / 大模型", "ai/大模型", "科技 / 互联网")):
        return "大科技"
    if "能源" in raw:
        if re.search(
            r"(?:储能|光伏|电池|风电|锂电|solar|battery|storage|wind|pv)", text, re.IGNORECASE
        ):
            return "制造与新能源"
        return "能源与基建"

    # 2. Strict word-boundary regex classification on headline + snippet
    for sector, pattern in _SECTOR_REGEX_RULES:
        if pattern.search(text):
            return sector

    # 3. Fallback for upstream macro/finance category if no more specific match
    if any(k in raw for k in ("财经", "宏观")):
        return "宏观经济"
    return "其他"


def is_global_news(title: str, description: str = "", publisher: str = "") -> bool:
    haystack = f"{publisher} {title} {description[:200]}".casefold()
    if any(term in haystack for term in _GLOBAL_TERMS):
        return True
    ascii_letters = sum(1 for ch in title if "a" <= ch.lower() <= "z")
    return len(title) >= 24 and ascii_letters / max(len(title), 1) >= 0.45


def score_priority(
    title: str,
    description: str = "",
    raw_importance: str = "",
    publisher: str = "",
) -> tuple[int, bool]:
    """Deterministic 0-100 rule-based priority score (zero LLM token cost)."""
    imp = raw_importance.strip().casefold()
    score = 54
    if imp in {"high", "urgent", "critical", "高", "重要", "1", "a"}:
        score = 88
    elif imp in {"medium_high", "中高"}:
        score = 78
    elif imp in {"medium", "中", "2", "b"}:
        score = 64
    haystack = f"{title} {description[:260]}".casefold()
    hits = sum(1 for term in _HIGH_PRIORITY_TERMS if term in haystack)
    score = min(98, score + hits * 14)
    if publisher == "财联社 7×24" and hits >= 1:
        score = min(98, score + 8)
    return score, score >= 74


def extract_explicit_assets(text: str) -> list[str]:
    """Extract only explicit exchange-qualified tickers or parenthesized 6-digit CN codes."""
    if not isinstance(text, str) or not text:
        return []
    found: list[str] = []
    for match in _EXPLICIT_QUALIFIED_CODE_RE.findall(text):
        found.append(match.upper())
    for digits in _EXPLICIT_CN_CODE_RE.findall(text):
        if digits.startswith(("60", "68")):
            found.append(f"{digits}.SH")
        elif digits.startswith(("00", "30")):
            found.append(f"{digits}.SZ")
        elif digits.startswith(("43", "83", "87", "92")):
            found.append(f"{digits}.BJ")
    return canonical_assets(found)


def _cls_title(row: dict) -> str:
    raw_title = string(row.get("title"), 300).strip()
    if raw_title:
        return raw_title
    content = string(row.get("content"), 1200).strip()
    if content.startswith("【") and "】" in content[:140]:
        bracketed = content[1 : content.index("】")].strip()
        if bracketed:
            return bracketed
    first_sentence = re.split(r"[。！？!?]", content, maxsplit=1)[0].strip()
    return (first_sentence or content)[:120]


def collect_cls(rows) -> dict:
    """Normalize CLS 7x24 telegraph rows into bounded discovery news records."""
    if not isinstance(rows, list):
        raise DiscoveryError("财联社资讯结构暂不可核验", "discovery_cls_invalid", 502)
    result = {}
    for row in objects(rows):
        content = string(row.get("content"), 2000).strip()
        title = _cls_title(row)
        if not title:
            continue
        url = safe_url(row.get("source_url") or row.get("url"))
        source = "财联社 7×24"
        identity = {"source": source, "url": url}
        canonical_row = {
            "id": string(row.get("id"), 80),
            "title": title,
            "summary": content[:600],
            "raw_content": content,
            "source": source,
            "url": url,
            "ts": row.get("published_at"),
            "asset_codes": extract_explicit_assets(f"{title} {content}"),
        }
        identifier = "news-" + digest(identity if url else stable(canonical_row))[:48]
        if identifier in result:
            continue
        sector = classify_sector(title, content)
        result[identifier] = {
            "id": identifier,
            "identity": identity,
            "record": canonical_row,
            "canonical": stable(canonical_row),
            "published_at": published(row.get("published_at")),
            "groups": [sector],
            "ambiguous": False,
            "origin": "cls",
        }
    return result


def stable(value):
    if isinstance(value, dict):
        return {key: stable(item) for key, item in value.items() if key not in CLOCK_FIELDS}
    if isinstance(value, list):
        return [stable(item) for item in value]
    return value


def published(value):
    result = stamp(value)
    if not result or len(result) == 10:
        return None
    try:
        if datetime.fromisoformat(result) > datetime.now(UTC) + timedelta(minutes=5):
            return None
    except ValueError:
        return None
    return result


def observation(payload):
    observation = {
        "cache_status": (
            "expired"
            if payload.get("cache_stale") is True
            else "not_expired" if payload.get("cache_stale") is False else "not_reported"
        ),
        "source_as_of": stamp(payload.get("as_of")) or stamp(payload.get("generated_at")),
        "source_generated_at_label": string(payload.get("generated_at"), 200),
        "coverage": payload.get("stats") if isinstance(payload.get("stats"), dict) else {},
    }
    # Radar reports this batch clock in Beijing time at minute precision.
    label = payload.get("generated_at")
    if (
        "cache_stale" not in payload
        and isinstance(label, str)
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}", label)
    ):
        try:
            batch_time = datetime.strptime(label, "%Y-%m-%d %H:%M").replace(tzinfo=RADAR_TIMEZONE)
            observation["radar_generated_at"] = batch_time.astimezone(UTC).isoformat()
        except (ValueError, OverflowError):
            log.warning("radar_generated_at_invalid")
    return observation


def collect(payload):
    """Keep full returned records private; reject conflicting same-source URL versions."""
    if not isinstance(payload, dict) or not isinstance(payload.get("industries"), list):
        raise DiscoveryError("原始资讯结构暂不可核验", "discovery_news_invalid", 502)
    result = {}
    for group in objects(payload["industries"]):
        for row in objects(group.get("items")):
            title = string(row.get("title"), 1000)
            if not title.strip():
                continue
            source, url = string(row.get("source"), 200), safe_url(row.get("url"))
            identity = {"source": source, "url": url}
            identifier = "news-" + digest(identity if source and url else stable(row))[:48]
            # A human-relative label is archived but cannot manufacture evidence novelty.
            canonical = {key: value for key, value in stable(row).items() if key != "time"}
            if identifier in result:
                existing = result[identifier]
                existing["ambiguous"] |= digest(existing["canonical"]) != digest(canonical)
                existing["groups"].add(string(group.get("name") or group.get("key"), 200))
                continue
            result[identifier] = {
                "id": identifier,
                "identity": identity,
                "record": row,
                "canonical": canonical,
                "published_at": published(row.get("ts")),
                "groups": {string(group.get("name") or group.get("key"), 200)},
                "ambiguous": False,
            }
    for item in result.values():
        item["groups"] = sorted(filter(None, item["groups"]))
    return result


def projection(item):
    return {
        "source_kind": "news",
        "news_id": item["id"],
        "identity": item["identity"],
        "canonical": item["canonical"],
        "groups": item["groups"],
        "ambiguous": item["ambiguous"],
    }


def theme(item, acquired):
    row, identifier = item["record"], item["id"]
    actionable = bool(all(item["identity"].values()) and not item["ambiguous"])
    limitations = []
    if not item["published_at"]:
        limitations.append("原始发布时间未知或不可核验，不以读取时间补造")
    if not actionable:
        limitations.append("来源身份缺失或同一地址存在冲突版本，仅供阅读，不能冻结或跟踪")
    material = {
        "id": "raw-" + digest(projection(item))[:48],
        "source_kind": "news",
        "news_id": identifier,
        "label": "N1",
        "title": string(row.get("title"), 1000),
        "publisher": item["identity"]["source"] or "来源未报告",
        "url": item["identity"]["url"],
        "kind": "原始资讯归档",
        "note": "现有资讯源的标题、摘要与归档正文；未独立抓取或核验链接网页全文",
        "published_at": item["published_at"],
        "acquired_at": acquired,
        "revision": None,
        "content_sha256": digest(projection(item)),
    }
    title = material["title"]
    description = string(row.get("summary") or row.get("raw_content"), 600)
    raw_category = item["groups"][0] if item["groups"] else "未分类"
    raw_importance = string(row.get("importance") or row.get("priority"), 80)
    sector_bucket = classify_sector(title, description, raw_category)
    priority_score, high_priority = score_priority(
        title, description, raw_importance, material["publisher"]
    )
    source_channel = item.get("origin") or "golddata_radar"
    explicit_assets = canonical_assets(row.get("asset_codes"))
    if not explicit_assets:
        explicit_assets = extract_explicit_assets(f"{title} {description}")
    return {
        "id": identifier,
        "source_kind": "news",
        "name": title,
        "title": title,
        "category": raw_category,
        "sector_bucket": sector_bucket,
        "publisher": material["publisher"],
        "source_channel": source_channel,
        "importance": raw_importance,
        "priority_score": priority_score,
        "high_priority": high_priority,
        "is_global": is_global_news(title, description, material["publisher"]),
        "published_at": item["published_at"],
        "judgment_as_of": None,
        "state": "未形成研判",
        "description": description,
        "change": "原始资讯，尚未关联本条RWB研判",
        "next": "核对原始来源、关键事实与反证",
        "counter": [],
        "invalidation": [],
        "assets": explicit_assets,
        "chain": [],
        "limitations": limitations,
        "materials": [material],
        "actionable": actionable,
        "evidence_state": "unverified_news",
        "related_events": [],
        "is_counter": False,
    }


def fingerprint(detail):
    """Published time/content and verified links count; source display clocks do not."""
    associations = [
        {**row, "detail": evidence_projection(row["detail"])}
        for row in detail.get("associations", [])
    ]
    return digest({"news": projection(detail["news"]), "associations": stable(associations)})


def source_state(detail, acquired):
    """Freeze the latest read status without treating it as content novelty."""
    return {
        **detail["observation"],
        "status": "ready",
        "retrieved_at": acquired,
        "last_attempt_at": acquired,
        "latest_published_at": detail["news"]["published_at"],
        "association_cache_expired": any(
            row["detail"].get("cache_stale") is True for row in detail["associations"]
        ),
    }


def source_stale(state):
    return state["cache_status"] == "expired" or state["association_cache_expired"]


def verified_association(item, detail, event_id):
    event = detail.get("event") if isinstance(detail, dict) else None
    if not isinstance(event, dict) or event.get("id") != event_id:
        raise DiscoveryError("关联事件身份不可核验", "discovery_association_invalid", 409)
    articles = objects(detail.get("articles"))
    matched = [row for row in articles if safe_url(row.get("url")) == item["identity"]["url"]]
    if not item["identity"]["url"] or not matched:
        raise DiscoveryError("未通过归档报道地址关联核对", "discovery_association_unverified", 409)
    # Freeze the full event archive too; a relation does not promote its quality.
    return {
        "event_id": event_id,
        "title": string(event.get("title"), 1000),
        "matched_url": item["identity"]["url"],
        "matched_article_sha256": sorted(digest(stable(row)) for row in matched),
        "judgment_as_of": stamp(event.get("judgment_as_of")),
        "event_updated_at": stamp(event.get("updated_at")),
        "judgment": display_fields(event),
        "detail": detail,
    }


def observed(records, identifier):
    item = records.get(identifier)
    if item is None:
        log.warning("discovery_news_not_observable")
        raise DiscoveryError(
            "原始资讯本次不可观察，可能已滚出来源窗口；未判为无变化",
            "discovery_news_not_observable",
            409,
        )
    if item["ambiguous"] or not all(item["identity"].values()):
        raise DiscoveryError(
            "原始资讯身份或版本存在歧义", "discovery_news_identity_unverified", 409
        )
    return item
