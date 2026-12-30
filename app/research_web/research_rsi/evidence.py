"""Version-bound, replayable evidence inventories and explicit human decisions."""

import re
import unicodedata
from collections import defaultdict
from copy import deepcopy
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core.observability import get_logger

from ..store import StoreError
from .contracts import digest

log = get_logger(__name__)


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    strategy: Literal["pb_lf_60_inclusive_full"] | None = None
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
    r"pb\(?lf\)?分位[=为](?:近|过去)?60个月中?pb(?:不高于|小于等于|≤|<=)当期的?月数(?:/|除以)60",
    r"(?:包)?含当期",
    r"其余模块满仓",
    r"pb分位(?:≥|>=|达到)80%时(?:由100%)?减仓20个百分点",
    r"(?:否则|未触发时|pb分位(?:<|低于)80%时)(?:仓位)?(?:维持|保持|为)100%",
    r"下期执行",
)
_PB_TERM = re.compile(
    r"(?:pb(?:\(?lf\)?)?分位|含当期|其余模块|其他模块|减仓|仓位|满仓|未触发|不触发|"
    r"否则|默认持仓|默认配置|下期执行|当期执行|立即执行|规则(?:已)?(?:无效|作废|废止|失效))"
)


def _normalize(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).lower())


def _pb_clauses(texts):
    """Return supported statements, failing closed on competing instructions."""
    found = set()
    for text in texts:
        for clause in re.split(r"[。,;]", _normalize(text)):
            if not clause:
                continue
            for pattern in _PB_CLAUSES:
                if re.fullmatch(pattern, clause):
                    found.add(pattern)
                    break
            else:
                if _PB_TERM.search(clause):
                    return False
    return len(found) == len(_PB_CLAUSES)


def _supported(rule, confirmed, pages):
    """The executable PB rule needs positive, quoted evidence for each parameter."""
    quotes = [_normalize(i["quote"]) for i in confirmed]
    year, month = rule["end_month"].split("-")
    window = (
        rf"(?<!\d){rule['months']}个月",
        rf"{year}[-年./]0?{int(month)}(?!\d)",
        r"utc",
        r"月末",
    )
    if not all(any(re.search(pattern, q) for q in quotes) for pattern in window):
        return False
    if rule.get("market") and not any(rule["market"].lower() in q for q in quotes):
        return False
    aliases = {"pb": ("pb", "市净率"), "volatility": ("volatility", "波动率")}
    if any(
        not any(name in quote for name in aliases.get(field, (field,)) for quote in quotes)
        for field in rule["fields"]
    ):
        return False
    if not rule.get("strategy"):
        return True
    if rule.get("market") != "H00922.CSI" or rule["months"] < 60 or "pb" not in rule["fields"]:
        return False
    # Re-read complete page contexts too. Selecting only a positive substring
    # must not hide a negation, a correction or a conflicting default elsewhere.
    return _pb_clauses(quotes) and _pb_clauses(page["text"] for page in pages)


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
        if payload and (
            set(payload) != {"items"} or context["mode"] != "real" or not payload["items"]
        ):
            raise StoreError("请核对手工登记清单", "invalid_inventory", 422)
        method = "manual" if payload else ("sample" if context["mode"] == "sample" else "ai")
        result["method"] = method
        extractor = context.get("extract")
        if payload:
            raw = payload["items"]
        elif callable(extractor) and any(p["text"].strip() for p in pages):
            raw = extractor(document)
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
