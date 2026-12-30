"""Version-bound, replayable evidence inventories and explicit human decisions."""

import math
import re
import unicodedata
from collections import defaultdict
from copy import deepcopy
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core.observability import get_logger

from ..store import StoreError
from .contracts import canonical, digest
from .strategy_templates import (
    RULE_COMPOSITE_SCORE_TIMING,
    RULE_PB_LF_60,
    RULE_SECTOR_ROTATION_TOP_K,
    RULE_TECH_INDICATOR,
    validate_template_rule,
)

log = get_logger(__name__)

RULE_GF_FIVE_DIM_DIVIDEND = "gf_five_dim_dividend"
_GF_FIVE_DIM_DIMENSIONS = frozenset(
    {"macro", "valuation", "crowding", "volatility", "price_volume"}
)
_GF_FIVE_DIM_ALLOWED_PARAMS = frozenset(
    {
        "enabled_dimensions",
        "pct_threshold",
        "window_months",
        "mfi_oversold",
        "active_only_equal_weight",
    }
)


def _is_finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and -1e308 < value < 1e308
    )


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    strategy: (
        Literal[
            "pb_lf_60_inclusive_full",
            "composite_score_timing",
            "sector_rotation_top_k",
            "gf_five_dim_dividend",
            "technical_indicator_timing",
        ]
        | None
    ) = None
    strategy_params: dict[str, Any] | None = None
    market: str | None = Field(default=None, min_length=1, max_length=64)
    fields: list[str] = Field(min_length=1, max_length=8)
    end_month: str = Field(pattern=r"^\d{4}-\d{2}$")
    months: int = Field(ge=1, le=240)
    frequency: str = Field(pattern="^monthly$")
    decision: str = Field(pattern="^month_end_utc$")

    @field_validator("fields")
    @classmethod
    def check_fields(cls, fields):
        if len(set(fields)) != len(fields) or any(
            not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", f) for f in fields
        ):
            raise ValueError("invalid field")
        return fields

    @field_validator("end_month")
    @classmethod
    def valid_month(cls, month):
        date.fromisoformat(month + "-01")
        return month

    @field_validator("strategy_params")
    @classmethod
    def check_strategy_params(cls, value):
        if value is None:
            return None
        if any(not isinstance(k, str) or not k or len(k) > 64 for k in value):
            raise ValueError("invalid strategy_params key")
        try:
            encoded = canonical(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid strategy_params value") from exc
        if len(encoded) > 16 * 1024:
            raise ValueError("strategy_params too large")
        return value


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str = Field(min_length=1, max_length=48)
    page: int = Field(ge=1)
    locator: str = Field(min_length=1, max_length=256)
    quote: str = Field(min_length=1, max_length=4000)
    rule: str = Field(min_length=1, max_length=2000)
    key: bool
    inputs: str = Field(default="", max_length=1000)
    dependencies: str = Field(default="", max_length=1000)
    method: str = Field(default="", max_length=1000)
    data_rule: Window | None = None

    @field_validator("kind", "locator", "quote", "rule")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("blank evidence")
        return value


def locate(document: dict, page: int, quote: str) -> int:
    """Find an exact excerpt in one page, never across page boundaries."""
    if not quote.strip() or type(page) is not int:
        return -1
    return next((p["text"].find(quote) for p in document["pages"] if p["page"] == page), -1)


def _gap(completed, blocked, resume):
    return {
        "completed": completed,
        "blocked": blocked,
        "impact": "不能据此确认完整原文或晋升复现",
        "resume": resume,
    }


def _candidates(document, raw):
    if not isinstance(raw, list) or len(raw) > 500:
        raise StoreError("请核实提取清单及条数", "invalid_inventory", 422)
    items = []
    seen = set()
    for candidate in raw:
        try:
            item = Candidate.model_validate(candidate).model_dump(exclude_none=True)
        except ValidationError:
            raise StoreError("缺少原文定位、原意或规则格式有误", "invalid_evidence", 422) from None
        identity = (item["page"], item["kind"], item["quote"], item["locator"])
        if identity in seen:
            raise StoreError("原文清单含重复项", "duplicate_evidence", 422)
        seen.add(identity)
        offset = locate(document, item["page"], item["quote"])
        items.append(
            dict(
                **item,
                id=digest(item)[:24],
                offset=offset,
                verification={"decision": "pending", "actor": None, "at": None, "reason": ""},
            )
        )
    return items


def _verify(payload, context, version_hash, document):
    if (
        set(payload) != {"extract_id", "item_id", "decision", "reason"}
        or not all(isinstance(v, str) and v.strip() and len(v) <= 1000 for v in payload.values())
        or payload["decision"] not in ("confirmed", "rejected", "uncertain")
    ):
        raise StoreError("请核对清单编号、核验决定及理由", "invalid_verification", 422)
    extract_id = payload["extract_id"]
    latest = None
    for record in context["records"]:
        if record["action"] == "extract":
            latest = record if record["id"] == extract_id else None
        elif (
            record["action"] == "verify"
            and latest
            and record["result"].get("extract_id") == extract_id
        ):
            latest = record
    if not latest or latest.get("mode", context["mode"]) != context["mode"]:
        raise StoreError("请从最新提取清单核验", "inventory_conflict", 409)
    prior = latest["result"]
    if prior.get("document_hash") != version_hash:
        raise StoreError("原件或版本已变化，请重新提取", "source_changed", 409)
    items = deepcopy(prior["items"])
    target = next((item for item in items if item["id"] == payload["item_id"]), None)
    if not target:
        raise StoreError("未找到待核验条目", "item_missing", 404)
    if payload["decision"] == "confirmed" and locate(document, target["page"], target["quote"]) < 0:
        raise StoreError("所选页与引文不符，不能确认", "quote_mismatch", 422)
    target["verification"] = {
        "decision": payload["decision"],
        "reason": payload["reason"].strip(),
        "actor": context["actor"],
        "at": context["now"],
    }
    return items, prior["method"]


# This executable strategy only supports unambiguous affirmative clauses. An
# occurrence inside a denial, example or exception cannot justify an action.
_PB_CLAUSES = (
    r"pb(?:\(lf\))?分位(?:[=为]|定义为|等于)(?:近|过去)?60个月中?pb(?:不高于|小于等于|≤|<=)当期的?月数(?:/|除以)60",
    r"(?:包)?含当期",
    r"(?:其余|其他)模块(?:保持|维持|均为|为)?满仓",
    r"pb(?:\(lf\))?分位(?:≥|>=|达到|高于等于|不低于)80%时(?:由100%)?减仓20个百分点",
    r"(?:否则|未触发时?|pb(?:\(lf\))?分位(?:<|低于)80%时)(?:仓位)?(?:维持|保持|为)100%",
    r"下期执行",
)
_NEGATION_PREFIX = re.compile(r"(?:并非|不是|不再|不可|不得|无需|未|不|非|取消|禁止|否定)$")
_INVALIDATION_RE = re.compile(r"规则(?:已)?(?:无效|作废|废止|失效)")
_PB_CONFLICTS = (
    _INVALIDATION_RE,
    re.compile(r"(?:模型|策略|规则)(?:已)?(?:无效|作废|废止|失效|停用|暂停|禁止使用)"),
    re.compile(
        r"(?:并非|不是|不再|不可|不得|禁止|取消|否定)(?:使用|采用|执行|按)(?:该|此|上述)?(?:模型|策略|规则)"
    ),
    re.compile(r"(?:相互矛盾|规则冲突|口径冲突|规则矛盾)"),
    re.compile(r"(?:不(?:包)?含|剔除|排除)当期"),
    re.compile(r"(?:当期|立即|当日)执行"),
    re.compile(r"(?:当月|本月|立即|当日)(?:空仓|清仓|减仓|降仓|执行)"),
    re.compile(
        r"(?:否则|未触发时?|pb(?:\(lf\))?分位(?:<|低于)80%时)(?:仓位)?(?:维持|保持|为|降至|减至)"
        r"(?!100%(?!\d))(?:\d+(?:\.\d+)?%|空仓)"
    ),
    re.compile(
        r"(?:否则|未触发时?|pb(?:\(lf\))?分位(?:<|低于)80%时)(?:仓位)?"
        r"(?:不再|不可|不得|无需|未|不|非)(?:维持|保持|为)?100%"
    ),
    re.compile(
        r"默认(?:持仓|配置|仓位)(?:维持|保持|为)?(?!100%(?!\d)|满仓)(?:\d+(?:\.\d+)?%|空仓)"
    ),
    re.compile(r"(?:其余|其他)模块(?:维持|保持|为)?(?:空仓|(?!100%(?!\d))\d+(?:\.\d+)?%)"),
    re.compile(r"(?:其余|其他)模块(?:不再|不可|不得|无需|未|不|非)(?:保持|维持|均为|为)?满仓"),
    re.compile(
        r"pb(?:\(lf\))?分位(?:≥|>=|达到|高于等于|不低于)(?!80%(?!\d))\d+(?:\.\d+)?%时(?:由100%)?减仓"
    ),
    re.compile(
        r"pb(?:\(lf\))?分位(?:≥|>=|达到|高于等于|不低于)80%时(?:由100%)?"
        r"(?:不再|不可|不得|无需|未|不|非)(?:由100%)?减仓"
    ),
    re.compile(r"(?:不再|不可|不得|无需|未|不|非)由100%减仓(?:20个百分点)?"),
    re.compile(r"(?:不再|不可|不得|无需|未|不|非)下期执行"),
    re.compile(r"pb(?:\(lf\))?分位(?:[=为]|定义为|等于)(?:近|过去)?(?!60个月)\d+个月"),
    re.compile(
        r"pb(?:\(lf\))?分位(?:不再|不可|不得|无需|未|不|非)(?:按|以|为|=)(?:近|过去)?60个月"
    ),
    re.compile(
        r"(?:下一个月|下个月|下月|次月|下期)(?:则|即)?(?:该(?:模块|维度|部分)|估值(?:模块|维度)|仓位)?"
        r"(?:并非|不是|不再|不可|不得|无需|未|不|非|取消|禁止|否定)(?:空仓|清仓|降为0%|降至0%|减至0%|减仓|降仓)"
    ),
    re.compile(
        r"(?:并非|不是|不再|不可|不得|无需|未|不|非|取消|禁止|否定)"
        r"(?:下一个月|下个月|下月|次月|下期)?(?:空仓|清仓)"
    ),
    re.compile(
        r"(?:月末|月底|月度|分位|pb(?:\(lf\))?分位|市净率(?:lf|\(lf\))?分位)?"
        r"(?:达到|≥|>=|高于等于|不低于)80%时?"
        r"(?:并非|不是|不再|不可|不得|无需|未|不|非|取消|禁止|否定)(?:触发|空仓|清仓|减仓|降仓)"
    ),
    re.compile(r"(?:改为|调整为|修正为|变更为)(?:滚动|近|过去)?(?!60个月)\d+个月分位"),
)
_PB_REDUCTION_VALUE_RE = re.compile(
    r"pb(?:\(lf\))?分位(?:≥|>=|达到|高于等于|不低于)80%时(?:由100%)?减仓"
    r"(\d+(?:\.\d+)?)(?:个百分点|%)"
)
_PB_TRANSITION_80_RE = re.compile(r"(?:由)?100%(?:->|→|降至|减至)80%(?!\d)")
_PB_SENTENCE_CONFLICTS = (
    re.compile(
        r"(?:(?:pb(?:\(lf\))?|市净率(?:lf|\(lf\))?)?分位(?:数)?|月末|月底)"
        r"(?:≥|>=|达到|高于等于|不低于|大于等于|超过)(?!80%(?!\d))\d+(?:\.\d+)?%"
        r"[^。;!?]{0,16}(?:空仓|清仓|减仓|降仓|降至)"
    ),
    re.compile(
        r"(?:滚动|近|过去)(?!60个月)\d+个月(?:历史)?(?:pb(?:\(lf\))?|市净率(?:lf|\(lf\))?)分位"
    ),
    re.compile(r"(?:市净率|pb)[^。;!?]{0,24}(?:滚动|近|过去)(?!60个月)\d+个月分位"),
)
_BROKER_PB_REQUIRED_PATTERNS = (
    re.compile(r"(?:pb(?:\(lf\))?|市净率(?:lf|\(lf\))?)"),
    re.compile(
        r"(?:(?:滚动|近|过去)?60个月(?:历史)?(?:pb(?:\(lf\))?|市净率(?:lf|\(lf\))?)?分位(?:数)?"
        r"|pb(?:\(lf\))?分位(?:[=为]|定义为|等于)(?:近|过去)?60个月)"
    ),
    re.compile(
        r"(?:(?:pb(?:\(lf\))?|市净率(?:lf|\(lf\))?)?分位(?:数)?|月末|月底|月度|当)?"
        r"(?:≥|>=|达到|高于等于|不低于|大于等于|超过)80%(?!\d)"
    ),
    re.compile(
        r"(?:"
        r"(?:下一个月|下个月|下月|次月|下期)(?:则|即)?"
        r"(?:该(?:模块|维度|部分)|估值(?:模块|维度)|仓位)?"
        r"(?:空仓|清仓|降为0%|降至0%|减至0%|转为现金|持有现金|持现金)"
        r"|(?:空仓|清仓|降为0%|降至0%|减至0%|转为现金)"
        r"(?:下一个月|下个月|下月|次月|下期)执行"
        r"|(?:下一个月|下个月|下月|次月|下期)(?:则|即)?"
        r"(?:仓位)?(?:由)?100%(?:->|→|降至|减至)(?:0%|80%)(?!\d)"
        r"|(?:仓位)?(?:由)?100%(?:->|→|降至|减至)(?:0%|80%)(?!\d)"
        r"(?:下一个月|下个月|下月|次月|下期)(?:执行|生效)"
        r")"
    ),
)
_MARKET_ALIASES = {
    "H00922.CSI": ("h00922.csi", "h00922", "000922", "中证红利"),
    "HSSCSOY": ("hsscsoy", "港股通高股息", "恒生港股通高股息"),
}
_FIELD_ALIASES = {
    "pb": ("pb", "市净率"),
    "pb_lf": ("pb_lf", "pb(lf)", "市净率lf", "市净率(lf)", "市净率", "pb"),
    "volatility": ("volatility", "波动率"),
}
_MONTHLY_CADENCE_RE = re.compile(r"(?:月末|月度|每月|月底|月频|monthly)")
_COMPOSITE_AFFIRMATIVE_RE = re.compile(
    r"(?:综合得分|多因子|择时|打分|因子|看多|看空|中性|仓位|composite|timing|score)"
)
_SECTOR_AFFIRMATIVE_RE = re.compile(
    r"(?:行业轮动|板块轮动|轮动|top\d+|前\d+(?:个|大)?行业|等权|预期共振|rotation)"
)
_GF_FIVE_DIM_AFFIRMATIVE_RE = re.compile(
    r"(?:五维度|五类(?:指标|维度|各占)|仓位管理|择时|分位(?:数)?|空仓|减仓|等权|各占20%|mfi|five_dim)"
)
_TECH_INDICATOR_AFFIRMATIVE_RE = re.compile(
    r"(?:mfi(?:\(?\d+\)?)?|资金流量(?:指标)?|rsi(?:\(?\d+\)?)?|相对强弱(?:指标)?|"
    r"macd|指数平滑异同移动平均|双均线|均线(?:偏离|择时|交叉|多头|空头)?|ma_?spread|"
    r"技术指标(?:择时)?|金叉|死叉|超买|超卖|technical_indicator)"
)
_COMMON_TEMPLATE_CONFLICTS = (
    _INVALIDATION_RE,
    re.compile(r"(?:模型|策略|规则)(?:已)?(?:无效|作废|废止|失效|停用|暂停|禁止使用)"),
    re.compile(
        r"(?:不再|不可|不得|禁止|取消|否定)(?:使用|采用|执行|按)(?:该|此|上述)?(?:模型|策略|规则)"
    ),
    re.compile(r"(?:当期|立即|当日)执行"),
    re.compile(r"(?:并非|不是|不再|不可|不得|无需|未|不|非)下期执行"),
    re.compile(r"(?:相互矛盾|规则冲突|口径冲突|规则矛盾|不适用该模型|不适用于该策略)"),
)
_COMPOSITE_CONFLICTS = (
    *_COMMON_TEMPLATE_CONFLICTS,
    re.compile(r"(?:择时|打分|综合得分|多因子)(?:模型|策略)?(?:已)?(?:失效|作废|废止|无效|停用)"),
    re.compile(
        r"(?:并非|不是|不再|不可|不得|禁止|取消|否定)(?:使用|采用|执行|按)?(?:多因子|综合得分|择时)"
    ),
)
_SECTOR_CONFLICTS = (
    *_COMMON_TEMPLATE_CONFLICTS,
    re.compile(r"(?:行业轮动|板块轮动|轮动)(?:模型|策略)?(?:已)?(?:失效|作废|废止|无效|停用)"),
    re.compile(
        r"(?:并非|不是|不再|不可|不得|禁止|取消|否定)(?:使用|采用|执行|按)?(?:行业轮动|板块轮动|轮动|等权)"
    ),
    re.compile(r"(?:并非|不是|不再|不可|不得|非|不)等权"),
)
_GF_FIVE_DIM_CONFLICTS = (
    *_COMMON_TEMPLATE_CONFLICTS,
    re.compile(
        r"(?:五维度|五类|红利择时|仓位管理)(?:模型|框架|策略|规则)?(?:已)?(?:失效|作废|废止|无效|停用)"
    ),
    re.compile(
        r"(?:并非|不是|不再|不可|不得|禁止|取消|否定)(?:使用|采用|执行|按)?(?:五维度|五类|红利择时|仓位管理|等权|空仓)"
    ),
    re.compile(r"(?:并非|不是|不再|不可|不得|非|不)等权"),
    re.compile(
        r"(?:下一个月|下个月|下月|次月|下期)(?:则|即)?(?:该(?:模块|维度|部分)|估值(?:模块|维度)|仓位)?"
        r"(?:并非|不是|不再|不可|不得|无需|未|不|非|取消|禁止|否定)(?:空仓|清仓|减仓|降仓)"
    ),
    re.compile(r"(?:当月|本月|立即|当日)(?:空仓|清仓|减仓|降仓|执行)"),
)
_TECH_INDICATOR_CONFLICTS = (
    *_COMMON_TEMPLATE_CONFLICTS,
    re.compile(
        r"(?:技术指标|mfi(?:\(?\d+\)?)?|rsi(?:\(?\d+\)?)?|macd|双均线|均线|超买|超卖|金叉|死叉)"
        r"(?:择时)?(?:模型|指标|策略|信号|规则)?(?:已)?(?:失效|作废|废止|无效|停用)"
    ),
    re.compile(
        r"(?:并非|不是|不再|不可|不得|禁止|取消|否定)(?:使用|采用|执行|按)?"
        r"(?:技术指标|mfi(?:\(?\d+\)?)?|rsi(?:\(?\d+\)?)?|macd|双均线|均线|超买|超卖|金叉|死叉)"
    ),
    re.compile(r"(?:当月|本月|立即|当日)(?:空仓|清仓|减仓|降仓|买入|卖出|开仓|平仓|执行)"),
    re.compile(
        r"(?:下一个月|下个月|下月|次月|下期)(?:则|即)?(?:仓位|信号)?"
        r"(?:并非|不是|不再|不可|不得|无需|未|不|非|取消|禁止|否定)(?:空仓|清仓|减仓|降仓|满仓|买入|卖出|执行)"
    ),
    re.compile(r"(?:invalidated|deprecated|disabled|revoked|donotuse)"),
    re.compile(r"(?:samedayexecution|same-dayexecution|immediateexecution|intradayexecution)"),
)


def _normalize(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).lower())


def _iter_clauses(texts):
    for text in texts:
        for clause in re.split(r"[。,;!?]", _normalize(text)):
            if clause:
                yield clause


def _iter_sentences(texts):
    for text in texts:
        for sentence in re.split(r"[。;!?]", _normalize(text)):
            if sentence:
                yield sentence


def _has_pb_conflict(texts, *, reduction: float = 0.2) -> bool:
    """Return True if any clause or sentence contains explicit negation, invalidation or competing PB rules."""
    text_list = list(texts)
    expected_pct = reduction * 100.0
    for sentence in _iter_sentences(text_list):
        if any(pattern.search(sentence) for pattern in _PB_SENTENCE_CONFLICTS):
            return True
    for clause in _iter_clauses(text_list):
        if any(pattern.search(clause) for pattern in _PB_CONFLICTS):
            return True
        for match in _PB_REDUCTION_VALUE_RE.finditer(clause):
            if not math.isclose(float(match.group(1)), expected_pct, abs_tol=1e-6):
                return True
        if _PB_TRANSITION_80_RE.search(clause) and not math.isclose(
            expected_pct, 20.0, abs_tol=1e-6
        ):
            return True
        for pattern in _PB_CLAUSES:
            for match in re.finditer(pattern, clause):
                if _NEGATION_PREFIX.search(clause[: match.start()]):
                    return True
        for pattern in _BROKER_PB_REQUIRED_PATTERNS[1:]:
            for match in pattern.finditer(clause):
                if _NEGATION_PREFIX.search(clause[: match.start()]):
                    return True
    return False


def _has_template_conflict(texts, conflicts) -> bool:
    """Return True if any clause invalidates, contradicts, or negates the template rule."""
    for clause in _iter_clauses(texts):
        if any(pattern.search(clause) for pattern in conflicts):
            return True
    return False


def _has_affirmative(texts, pattern) -> bool:
    for clause in _iter_clauses(texts):
        for match in pattern.finditer(clause):
            if not _NEGATION_PREFIX.search(clause[: match.start()]):
                return True
    return False


def _pb_clauses(texts, *, reduction: float = 0.2):
    """Return True when all required affirmative PB clauses appear without competing instructions."""
    text_list = list(texts)
    if _has_pb_conflict(text_list, reduction=reduction):
        return False
    found = set()
    for clause in _iter_clauses(text_list):
        for pattern in _PB_CLAUSES:
            if pattern in found:
                continue
            match = re.search(pattern, clause)
            if match and not _NEGATION_PREFIX.search(clause[: match.start()]):
                found.add(pattern)
    return len(found) == len(_PB_CLAUSES)


def _pb_broker_clauses(texts, *, reduction: float = 0.2) -> bool:
    """Accept real broker PB phrasing (e.g. GF p.10 60m rolling pct >=80% -> next month cash)."""
    text_list = list(texts)
    if _has_pb_conflict(text_list, reduction=reduction):
        return False
    found: set[int] = set()
    for clause in _iter_clauses(text_list):
        for idx, pattern in enumerate(_BROKER_PB_REQUIRED_PATTERNS):
            if idx in found:
                continue
            match = pattern.search(clause)
            if match and not _NEGATION_PREFIX.search(clause[: match.start()]):
                found.add(idx)
    return len(found) == len(_BROKER_PB_REQUIRED_PATTERNS)


def _validate_pb_strategy_params(rule: dict[str, Any]) -> tuple[float, bool]:
    """Validate optional strategy_params for pb_lf_60_inclusive_full (`reduction` in (0, 1])."""
    raw = rule.get("strategy_params")
    if raw in (None, {}):
        return 0.2, True
    if not isinstance(raw, dict) or set(raw) != {"reduction"}:
        return 0.2, False
    val = raw["reduction"]
    if not _is_finite_number(val) or not (0.0 < float(val) <= 1.0):
        return 0.2, False
    return float(val), True


def _validate_gf_five_dim_params(rule: dict[str, Any]) -> bool:
    """Validate structured rule & optional strategy_params for gf_five_dim_dividend."""
    if not rule.get("market"):
        return False
    raw = rule.get("strategy_params")
    if raw is None:
        return True
    if not isinstance(raw, dict) or not (set(raw) <= _GF_FIVE_DIM_ALLOWED_PARAMS):
        return False
    if "enabled_dimensions" in raw:
        dims = raw["enabled_dimensions"]
        if (
            not isinstance(dims, list)
            or not dims
            or len(set(dims)) != len(dims)
            or any(not isinstance(d, str) or d not in _GF_FIVE_DIM_DIMENSIONS for d in dims)
        ):
            return False
    if "pct_threshold" in raw:
        val = raw["pct_threshold"]
        if not _is_finite_number(val) or not (0.0 < float(val) <= 1.0):
            return False
    if "window_months" in raw:
        val = raw["window_months"]
        if type(val) is not int or not (1 <= val <= 240):
            return False
    if "mfi_oversold" in raw:
        val = raw["mfi_oversold"]
        if not _is_finite_number(val) or not (0.0 <= float(val) <= 100.0):
            return False
    return not (
        "active_only_equal_weight" in raw and type(raw["active_only_equal_weight"]) is not bool
    )


def _market_supported(market: str, quotes: list[str]) -> bool:
    candidates = set(_MARKET_ALIASES.get(market, ()))
    lower = market.lower()
    candidates.add(lower)
    if "." in lower:
        candidates.add(lower.split(".", 1)[0])
    return any(alias in quote for alias in candidates for quote in quotes)


def _supported(rule, confirmed, pages):
    """Validate confirmed evidence support for structured data_rule and executable strategies."""
    quotes = [_normalize(i["quote"]) for i in confirmed]
    strategy = rule.get("strategy")
    if not strategy:
        # Human-confirmed structured data_rule without an executable strategy:
        # fail closed on explicit rule invalidation anywhere in quotes or full pages,
        # without rejecting real broker prose for lacking literal "utc" or exact ticker codes.
        if rule.get("strategy_params"):
            return False
        page_texts = [_normalize(page["text"]) for page in pages]
        return bool(quotes) and not any(
            _INVALIDATION_RE.search(text) for text in (*quotes, *page_texts)
        )

    if strategy == RULE_PB_LF_60:
        reduction, params_ok = _validate_pb_strategy_params(rule)
        if not params_ok:
            return False
        if (
            rule.get("market") != "H00922.CSI"
            or rule["months"] < 60
            or not ({"pb", "pb_lf"} & set(rule["fields"]))
        ):
            return False

        year, month = rule["end_month"].split("-")
        month_patterns = [rf"(?<!\d){rule['months']}个?月"]
        if rule["months"] % 12 == 0:
            years = rule["months"] // 12
            month_patterns.append(rf"(?<!\d){years}年")
        window = (
            "(?:" + "|".join(month_patterns) + ")",
            rf"{year}[-年./]?0?{int(month)}(?!\d)",
            r"(?:月末|月度|每月|月底|月频)",
        )
        if not all(any(re.search(pattern, q) for q in quotes) for pattern in window):
            return False
        if rule.get("market") and not _market_supported(rule["market"], quotes):
            return False
        if any(
            not any(
                name in quote for name in _FIELD_ALIASES.get(field, (field,)) for quote in quotes
            )
            for field in rule["fields"]
        ):
            return False
        # Re-read complete page contexts too. Selecting only a positive substring
        # must not hide a negation, a correction or a conflicting default elsewhere.
        raw_quotes = [i["quote"] for i in confirmed]
        raw_pages = [page["text"] for page in pages]
        if _has_pb_conflict(raw_pages, reduction=reduction):
            return False
        return _pb_clauses(raw_quotes, reduction=reduction) or _pb_broker_clauses(
            raw_quotes, reduction=reduction
        )

    if strategy == RULE_GF_FIVE_DIM_DIVIDEND:
        if not quotes or not _validate_gf_five_dim_params(rule):
            return False
        if not _market_supported(rule["market"], quotes):
            return False
        if not any(_MONTHLY_CADENCE_RE.search(q) for q in quotes):
            return False
        raw_quotes = [i["quote"] for i in confirmed]
        raw_pages = [page["text"] for page in pages]
        if not _has_affirmative(raw_quotes, _GF_FIVE_DIM_AFFIRMATIVE_RE):
            return False
        return not _has_template_conflict((*raw_quotes, *raw_pages), _GF_FIVE_DIM_CONFLICTS)

    if strategy in (
        RULE_COMPOSITE_SCORE_TIMING,
        RULE_SECTOR_ROTATION_TOP_K,
        RULE_TECH_INDICATOR,
    ):
        if not quotes or validate_template_rule(rule):
            return False
        if not _market_supported(rule["market"], quotes):
            return False
        if not any(_MONTHLY_CADENCE_RE.search(q) for q in quotes):
            return False
        raw_quotes = [i["quote"] for i in confirmed]
        raw_pages = [page["text"] for page in pages]
        all_texts = (*raw_quotes, *raw_pages)
        if strategy == RULE_COMPOSITE_SCORE_TIMING:
            affirmative = _COMPOSITE_AFFIRMATIVE_RE
            conflicts = _COMPOSITE_CONFLICTS
        elif strategy == RULE_SECTOR_ROTATION_TOP_K:
            affirmative = _SECTOR_AFFIRMATIVE_RE
            conflicts = _SECTOR_CONFLICTS
        else:
            affirmative = _TECH_INDICATOR_AFFIRMATIVE_RE
            conflicts = _TECH_INDICATOR_CONFLICTS
        if not _has_affirmative(raw_quotes, affirmative):
            return False
        return not _has_template_conflict(all_texts, conflicts)

    return False


def _text_coverage(pages, items):
    # A heading on every page cannot stand for an entire report. Count each
    # non-whitespace character at most once, including overlapping excerpts.
    intervals = defaultdict(list)
    for item in items:
        start = item["offset"]
        if start >= 0:
            intervals[item["page"]].append((start, start + len(item["quote"])))
    covered = total = 0
    for page in pages:
        text = page["text"]
        total += len("".join(text.split()))
        cursor = 0
        for start, end in sorted(intervals[page["page"]]):
            covered += len("".join(text[max(cursor, start) : end].split()))
            cursor = max(cursor, end)
    return covered, total


def _summarize(result, document):
    items = result["items"]
    pages = document["pages"]
    total = document.get("page_count", len(pages))
    addressed = {i["page"] for i in items if i["offset"] >= 0}
    missing = [n for n in range(1, total + 1) if n not in addressed]
    keys = [i for i in items if i["key"]]
    confirmed = [i for i in items if i["verification"]["decision"] == "confirmed"]
    gaps = result["gaps"]
    covered, characters = _text_coverage(pages, items)
    unknown = (
        not document.get("page_count")
        or document.get("incomplete")
        or len(pages) != total
        or any(not p["text"].strip() for p in pages)
    )
    result.update(
        coverage={
            "numerator": covered,
            "denominator": None if unknown else characters,
            "unit": "非空白字符",
            "pages": document.get("page_count"),
            "addressed": len(addressed),
            "missing": missing,
        },
        key_verification={
            "numerator": sum(i["key"] for i in confirmed),
            "denominator": len(keys) or None,
        },
    )
    if missing or unknown:
        gaps.append(
            _gap(
                f"已定位 {len(addressed)} 页",
                "原文页数不明、缺页、图文不可解析或页面尚无引文",
                "核实原件页数并补齐逐页清单",
            )
        )
    if not keys or len(confirmed) != len(items):
        gaps.append(
            _gap(
                f"人工已确认 {len(confirmed)} 项",
                "关键项未确定或仍有条目待核、存在疑义",
                "回看原页，逐项确认原意，存疑时补证",
            )
        )
    if any(i["offset"] < 0 for i in items):
        gaps.append(_gap("保留未匹配候选", "引文与原页不符", "重新定位并登记逐字引文"))
    rules = [i["data_rule"] for i in confirmed if i.get("data_rule")]
    if rules and any(rule != rules[0] for rule in rules):
        gaps.append(_gap("已登记多个窗口", "窗口口径存在冲突", "按原件消除歧义后重列清单"))
    if not gaps and rules:
        if _supported(rules[0], confirmed, pages):
            result["data_rule"] = deepcopy(rules[0])
        else:
            gaps.append(
                _gap(
                    "已核对引文",
                    "窗口或策略参数缺少明确原文依据，或存在冲突、否定说明",
                    "逐项核对窗口、触发及未触发时的仓位和执行时点，消除歧义后补录原文",
                )
            )
    result["status"] = "complete" if not gaps else ("partial" if items else "blocked")
    return result


def apply(action: str, payload: dict, context: dict) -> dict:
    if action not in ("extract", "verify") or not isinstance(payload, dict):
        raise StoreError("请核对原文操作", "invalid_evidence_action", 422)
    source = context["draft"]["source"]
    ref = {k: source[k] for k in ("source_id", "version")}
    result = dict(
        **ref,
        status="blocked",
        gaps=[],
        items=[],
        coverage={"numerator": 0, "denominator": None},
        key_verification={"numerator": 0, "denominator": None},
    )
    reader = context.get("read_source")
    if not callable(reader):
        result["gaps"].append(_gap("已登记引用", "原件读取不可用", "恢复账号读权和原件版本"))
        return result
    document = reader(context["draft"])
    if any(document.get(k) != v for k, v in ref.items()):
        raise StoreError("原件版本与项目不一致", "source_changed", 409)
    pages = document["pages"]
    total = document.get("page_count", len(pages))
    if (
        type(total) is not int
        or not 0 <= total <= 1000
        or len(pages) > total
        or any(
            type(p.get("page")) is not int
            or not 1 <= p["page"] <= total
            or not isinstance(p.get("text"), str)
            for p in pages
        )
        or len({p["page"] for p in pages}) != len(pages)
    ):
        raise StoreError("原件页码或范围无效", "invalid_pages", 422)
    result["document_hash"] = digest(document)
    if action == "verify":
        result["extract_id"] = payload.get("extract_id")
        result["items"], result["method"] = _verify(
            payload, context, result["document_hash"], document
        )
    else:
        manual_items = None
        extract_page_range = None
        extract_chunk_pages = None
        if payload:
            if context["mode"] != "real":
                raise StoreError("请核对手工登记清单", "invalid_inventory", 422)
            keys = set(payload)
            if keys == {"items"}:
                if not payload["items"]:
                    raise StoreError("请核对手工登记清单", "invalid_inventory", 422)
                manual_items = payload["items"]
            else:
                from .sources import normalize_chunk_pages, normalize_page_range

                range_keys = keys - {"chunk_pages"}
                if not keys <= {"page_range", "start_page", "end_page", "chunk_pages"}:
                    raise StoreError("请核对手工登记清单", "invalid_inventory", 422)
                if range_keys not in (set(), {"page_range"}, {"start_page", "end_page"}):
                    raise StoreError("请核对手工登记清单", "invalid_inventory", 422)
                if "chunk_pages" in keys:
                    extract_chunk_pages = normalize_chunk_pages(payload["chunk_pages"])
                if range_keys == {"page_range"}:
                    extract_page_range = normalize_page_range(payload["page_range"], total)
                elif range_keys == {"start_page", "end_page"}:
                    extract_page_range = normalize_page_range(
                        {"start_page": payload["start_page"], "end_page": payload["end_page"]},
                        total,
                    )
        method = (
            "manual"
            if manual_items is not None
            else ("sample" if context["mode"] == "sample" else "ai")
        )
        result["method"] = method
        extractor = context.get("extract")
        if manual_items is not None:
            raw = manual_items
        elif callable(extractor) and any(p["text"].strip() for p in pages):
            scoped_doc = document
            if extract_page_range is not None:
                start, end = extract_page_range
                scoped_pages = [p for p in pages if start <= p["page"] <= end]
                scoped_doc = {**scoped_doc, "pages": scoped_pages, "page_range": [start, end]}
                result["page_range"] = [start, end]
            if extract_chunk_pages is not None:
                scoped_doc = {**scoped_doc, "chunk_pages": extract_chunk_pages}
                result["chunk_pages"] = extract_chunk_pages
            raw = extractor(scoped_doc)
        else:
            raw = []
        if not raw:
            result["gaps"].append(
                _gap(
                    f"可读取 {len(pages)} 页",
                    "没有获准的提取结果",
                    "核对 AI 授权、预算及原件，或手工登记原文",
                )
            )
        result["items"] = _candidates(document, raw)
    log.info("rsi_inventory", action=action, count=len(result["items"]))
    return _summarize(result, document)
