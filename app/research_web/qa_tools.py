"""Turn-scoped DataHub, evidence and deterministic report tools."""

import asyncio
import copy
import json
import re
from datetime import UTC, date, datetime, time
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from core.observability import get_logger

from . import sandbox
from .datahub import alphadesk_fallback as backup
from .datahub.contracts import BUSINESS_TOOLS, CAPABILITY_PARAMETERS, BusinessQuery
from .datahub.providers import ProviderError, cn_stock_identity, numeric
from .datahub.task_contracts import TASKS, business_query
from .qa_acceptance import acceptance_enabled
from .qa_attachments import read_attachment
from .research_evidence import evidence_index
from .research_quality_service import business_prompt_index, write_business_snapshot
from .research_web_sources import execute_source, stored_sources, upload_evidence_files
from .resources.research_report import required_report_formats
from .resources.research_report_plan import required_body_target
from .scenario_handoffs import trusted_context
from .store import StoreError

log = get_logger(__name__)
READ_CAPABILITIES = {
    **{
        name: task.capability
        for name, task in TASKS.items()
        if task.capability not in {"database_schema", "table_query"}
    },
    "web_search": "search_web",
}
LEGACY_QA_TOOL_CAPABILITIES = {
    tool: cap
    for cap, tool in BUSINESS_TOOLS.items()
    if cap not in {"database_schema", "table_query"}
}
MAX_TOOL_CALLS = 48
SOURCE_PAGE_CHARS = 12_000
SOURCE_PAGE_JSON_LIMIT = 23_000
_REPORT_TITLE = {"type": "string", "minLength": 1, "maxLength": 200}
_REPORT_SECTION_FIELDS: dict[str, dict[str, object]] = {
    "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,80}$"},
    "heading": {"type": "string", "minLength": 1, "maxLength": 200},
    "evidence_ids": {
        "type": "array",
        "maxItems": 40,
        "items": {"type": "string", "minLength": 1, "maxLength": 200},
        "description": "已观测证据 ID；无可用业务观测时使用空数组。",
    },
    "requirement_ids": {
        "type": "array",
        "minItems": 1,
        "items": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,80}$"},
    },
    "source_ids": {
        "type": "array",
        "items": {
            "type": "string",
            "pattern": "^(?:file|web|dataset):[A-Za-z0-9_-]{1,80}$",
        },
        "description": "已绑定文档的准确来源 ID，系统原样呈现来源元数据。",
    },
    "analysis": {
        "type": "string",
        "maxLength": 10000,
        "description": "可选定性正文；只有来源元数据时省略。数值须用 fact/formula 引用。",
    },
}
_REPORT_MISSING = {
    "type": "array",
    "maxItems": 100,
    "items": {"type": "string", "minLength": 1, "maxLength": 10000},
    "description": "仅列未满足本轮冻结要求的资料缺口，使用定性文字，不复制日期、URL、数字或算式；范围外事项不列为缺口，无本轮缺口时使用空数组。",
}
REPORT_PLAN_SCHEMA = {
    "type": "object",
    "required": ["title", "sections", "missing"],
    "additionalProperties": False,
    "properties": {
        "title": _REPORT_TITLE,
        "sections": {
            "type": "array",
            "minItems": 1,
            "maxItems": 40,
            "items": {
                "type": "object",
                "required": ["id", "heading", "evidence_ids", "requirement_ids"],
                "additionalProperties": False,
                "properties": _REPORT_SECTION_FIELDS,
            },
        },
        "missing": _REPORT_MISSING,
        "calculations": {
            "type": "array",
            "maxItems": 16,
            "description": "可选数值推算数组；纯 RSS 来源报告省略。",
            "items": {
                "type": "object",
                "required": ["id", "operation", "operands", "decimal_places"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,40}$"},
                    "operation": {
                        "type": "string",
                        "enum": [
                            "identity",
                            "sum",
                            "difference",
                            "ratio",
                            "percent_change",
                            "annual_change",
                            "gdp_implicit_deflator",
                        ],
                    },
                    "operands": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 8,
                        "items": {"type": "string", "minLength": 1, "maxLength": 200},
                    },
                    "decimal_places": {"type": "integer", "minimum": 0, "maximum": 12},
                },
            },
        },
        "summary": {
            "type": "array",
            "maxItems": 256,
            "description": "可选数值汇总数组，不是文字摘要；无数值底稿时省略或使用空数组。",
            "items": {
                "type": "object",
                "required": ["metric", "observation_id", "decimal_places"],
                "additionalProperties": False,
                "properties": {
                    "metric": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,80}$"},
                    "observation_id": {"type": "string", "minLength": 1, "maxLength": 200},
                    "decimal_places": {"type": "integer", "minimum": 0, "maximum": 12},
                    "calculation": {
                        "type": ["array", "null"],
                        "minItems": 1,
                        "maxItems": 16,
                        "items": {
                            "type": "object",
                            "required": ["id", "operation", "operands"],
                            "additionalProperties": False,
                            "properties": {
                                "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,40}$"},
                                "operation": {
                                    "type": "string",
                                    "enum": [
                                        "identity",
                                        "abs",
                                        "sum",
                                        "mean",
                                        "difference",
                                        "ratio",
                                        "percent_change",
                                        "basis_points",
                                    ],
                                },
                                "operands": {
                                    "type": "array",
                                    "minItems": 1,
                                    "maxItems": 8,
                                    "items": {"type": "string", "minLength": 1, "maxLength": 200},
                                },
                            },
                        },
                    },
                },
            },
        },
        "controls": {
            "type": "array",
            "maxItems": 40,
            "description": "可选治理要求映射数组；纯 RSS 来源报告省略。",
            "items": {
                "type": "object",
                "required": ["observation_id", "evidence_needed", "proposed_owner"],
                "additionalProperties": False,
                "properties": {
                    "observation_id": {"type": "string", "minLength": 1, "maxLength": 200},
                    "evidence_needed": {"type": "string", "minLength": 1, "maxLength": 2000},
                    "proposed_owner": {"type": "string", "minLength": 1, "maxLength": 2000},
                },
            },
        },
    },
}
METADATA_REPORT_PLAN_SCHEMA = {
    "type": "object",
    "required": ["title", "sections", "missing"],
    "additionalProperties": False,
    "properties": {
        "title": _REPORT_TITLE,
        "sections": {
            "type": "array",
            "minItems": 1,
            "maxItems": 40,
            "items": {
                "type": "object",
                "required": ["id", "heading", "source_ids", "requirement_ids", "evidence_ids"],
                "additionalProperties": False,
                "properties": {
                    **{
                        key: _REPORT_SECTION_FIELDS[key]
                        for key in ("id", "heading", "requirement_ids")
                    },
                    "source_ids": {
                        **_REPORT_SECTION_FIELDS["source_ids"],
                        "minItems": 1,
                    },
                    "evidence_ids": {
                        "type": "array",
                        "maxItems": 0,
                        "items": {"type": "string"},
                        "description": "本轮来源元数据清单使用空数组。",
                    },
                },
            },
        },
        "missing": _REPORT_MISSING,
    },
}
METADATA_REPORT_GUIDANCE = (
    "本轮登记 RSS 正式摘要清单只接受 title、sections、missing；章节使用 id、heading、"
    "source_ids、requirement_ids 和空 evidence_ids。删除 analysis、summary、calculations、"
    "controls 及其他未声明字段；正文由绑定来源呈现，聊天分析不进入正式摘要清单。"
)


def _tool(name, description, props=None, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": props or {},
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


def _source(row):
    return {
        "evidence_id": row["id"],
        "title": row["title"],
        "url": row.get("url"),
        "provider": row.get("provider", "RWB"),
        "asof": row.get("as_of"),
    }


def _desk_document_sources(name, sample, dataset):
    """Bind each displayed publication to its zero-based row in one owned snapshot."""
    base = _source(dataset)
    if name == "query_external_dataset" and any(row.get("title") for row in sample if isinstance(row, dict)):
        name = "search_research_reports"
    if name not in {
        "get_financial_news", "search_research_reports", "read_research_report",
        "search_announcements", "get_earnings_transcript", "get_intel_feed", "search_wechat_articles",
    }:
        return [base]
    sources = []
    for i, row in enumerate(sample):
        if not isinstance(row, dict):
            continue
        title = row.get("title") or row.get("report_title") or row.get("headline")
        if not title and row.get("doc_type") == "news_flash" and isinstance(row.get("content"), str):
            title = " ".join(row["content"].split())[:96]
        if not isinstance(title, str) or not title.strip():
            continue
        item = {**base, "title": title.strip()[:240], "row_offset": i}
        publisher = row.get("publisher") or row.get("institution") or row.get("broker_name") or row.get("org")
        if isinstance(publisher, str) and publisher.strip():
            item["provider"] = publisher.strip()[:100]
        day = row.get("document_date") or row.get("published_at") or row.get("report_date") or row.get("notice_date")
        if isinstance(day, str) and re.match(r"^\d{4}-?\d{2}-?\d{2}", day):
            item["asof"] = day[:32]
        url = row.get("url") or row.get("source_url")
        if isinstance(url, str) and len(url) <= 1500 and not re.search(r"[\s\\\x00-\x1f]", url):
            try:
                parts = urlsplit(url)
                sensitive = any(
                    re.search(r"token|key|signature|credential|passw|session|auth|cookie", key, re.IGNORECASE)
                    for key, _ in parse_qsl(parts.query, keep_blank_values=True)
                )
                if (
                    parts.scheme == "https" and parts.hostname and not parts.fragment
                    and parts.username is None and parts.password is None and not sensitive
                ):
                    item["url"] = url
            except ValueError:
                log.warning("fingpt_source_url_invalid")
        sources.append(item)
    return sources or [base]


def _market_window(rows, code, kind, today):
    """Only completed observations, never intraday, total return or interpolated prices."""
    if kind == "qfq":
        key = code[-2:].lower() + code[:6]
        quotes = rows[0].get("data") if rows else None
        quotes = quotes.get(key) if isinstance(quotes, dict) else None
        bars = quotes.get("qfqday") if isinstance(quotes, dict) else None
        if not isinstance(bars, list):
            return None
        pairs = ((bar[0], bar[2]) for bar in bars if isinstance(bar, list) and len(bar) >= 3)
    else:
        pairs = ((r.get("date"), r.get("unit_nav")) for r in rows)
    values = {}
    for day, raw in pairs:
        try:
            if not isinstance(day, str) or day >= today or date.fromisoformat(day).isoformat() != day:
                continue
            value = numeric(raw)
        except (ValueError, ProviderError):
            continue
        if value and value > 0:
            if day in values and value != values[day]:
                return None
            values[day] = value
    if not values:
        return None
    days = sorted(values)
    last = values[days[-1]]
    item = {"code": code, "date": days[-1], "observations": len(days),
            "basis": "腾讯前复权日线" if kind == "qfq" else "ETF 单位净值，未复权",
            "close" if kind == "qfq" else "unit_nav": last}
    for span in (5, 20, 60):
        if len(days) > span:
            first = days[-span-1]
            item[f"from_{span}"] = first
            item[f"change_pct_{span}"] = round((last / values[first] - 1) * 100, 2)
    return item


def _directory_matches(rows, term):
    matches = {}
    for row in rows:
        code = row.get("code")
        if not isinstance(code, str) or not re.fullmatch(r"\d{6}", code) or not row.get("n"):
            continue
        try:
            asset = cn_stock_identity(code)
        except ProviderError:
            continue
        symbol = ("SSE:" if asset.endswith(".SH") else "SZSE:") + code
        if row.get("sym") != symbol or term not in {code, asset, row["n"]}:
            continue
        matches[asset] = {"name": row["n"], "asset": asset, "code": code, "asset_type": "stock",
                          "exchange": asset[-2:], "as_of": row.get("as_of")}
    return list(matches.values())


class TurnTools:
    def __init__(self, service, sid, receipt, attachments):
        self.service, self.sid, self.receipt = service, sid, receipt
        self.store = service.store
        self.scope = set(self.store.session(sid)["source_scope"])
        self.attachments = set(attachments)
        self.contract = receipt.get("research_contract")
        self.calls = 0
        self.desk_reads = {}
        self.backup_calls = set()
        self.backup_slots = asyncio.Semaphore(6)
        self.read_covers = set()
        self.report_written = False
        self.acquired = {}
        automation = self.store.session(sid).get("automation_research_scope")
        tools = receipt.get("qa_tool_scope", [])
        self.approved = set(tools) if automation or tools else None
        self.automation = bool(automation)
        self.query_names: dict[str, str] = {}
        if not acceptance_enabled():
            for tool, cap in READ_CAPABILITIES.items():
                required_scope = "web" if cap == "search_web" else "datahub"
                if required_scope in self.scope and (
                    self.approved is None or tool in self.approved
                ):
                    self.query_names[tool] = cap
            if self.approved is not None:
                for tool in self.approved:
                    cap = LEGACY_QA_TOOL_CAPABILITIES.get(tool)
                    if cap is None:
                        continue
                    required_scope = "web" if cap == "search_web" else "datahub"
                    if required_scope in self.scope and tool not in self.query_names:
                        self.query_names[tool] = cap

    def schemas(self):
        result = [
            _tool(
                tool,
                (
                    f"RWB DataHub {tool} ({cap})。parameters 可用字段为 "
                    + "、".join(
                        sorted(f for f in TASKS[tool].schema.model_fields if f != "request_id")
                    )
                    if tool in TASKS
                    else f"RWB DataHub {cap}。parameters 可用字段为 "
                    + "、".join(sorted(CAPABILITY_PARAMETERS[cap]))
                ),
                {"parameters": {"type": "object"}},
                ("parameters",),
            )
            for tool, cap in self.query_names.items()
        ]
        if self.sources_allowed:
            result.extend(
                [
                    _tool("list_research_sources", "列出本轮已获准读取的网页、档案与附件。"),
                    _tool(
                        "read_research_source",
                        "按已登记 ID 读取来源。网页和档案正文从 offset=0 开始，"
                        "如有 next_offset，用同一 ID 继续读取，直到 next_offset 为 null。",
                        {"id": {"type": "string"}, "offset": {"type": "integer", "minimum": 0}},
                        ("id",),
                    ),
                ]
            )
        if "datahub" in self.scope and not self.automation:
            result.extend(
                [
                    _tool("list_frozen_datasets", "列出当前会话已经绑定的 DataHub 资料快照。"),
                    _tool(
                        "read_frozen_dataset",
                        "读取当前会话的冻结快照，保留原始口径与日期。从 offset=0 开始，"
                        "按 next_offset 用同一 dataset_id 续读，直到 next_offset 为 null。",
                        {
                            "dataset_id": {"type": "string"},
                            "offset": {"type": "integer", "minimum": 0},
                        },
                        ("dataset_id",),
                    ),
                ]
            )
        if self.store.session(self.sid).get("purpose") == "discovery_research":
            result.append(
                _tool(
                    "read_frozen_discovery",
                    "读取本轮冻结选材和资料快照。从 offset=0 开始，按 next_offset 续读同一快照，"
                    "直到 next_offset 为 null。",
                    {"offset": {"type": "integer", "minimum": 0}},
                )
            )
        if self.contract:
            result.append(
                _tool("list_research_observations", "列出实际观测 ID、计量口径及冻结要求。")
            )
        if self.report_allowed:
            metadata_ids = self.metadata_report_source_ids
            metadata_only = metadata_ids is not None
            plan_schema = REPORT_PLAN_SCHEMA
            if metadata_only:
                plan_schema = copy.deepcopy(METADATA_REPORT_PLAN_SCHEMA)
                plan_schema["properties"]["sections"]["items"]["properties"]["source_ids"]["items"][
                    "enum"
                ] = metadata_ids
            result.append(
                _tool(
                    "write_research_report",
                    (
                        "本轮仅生成已登记 RSS 的来源元数据正式摘要清单。先调用 list_research_observations，"
                        "使用准确 source_ids 与 requirement_ids，evidence_ids 使用空数组。正文由绑定来源的"
                        "标题、发布日期、URL 和 RSS 摘要自动呈现，聊天分析不进入正式摘要清单。"
                        "source_ids 只选本工具枚举的 file: ID，各节并集须覆盖本轮全部已冻结公告；"
                        "dataset: ID 仅为控制快照，不是逐条公告来源。"
                        "只传 title、sections、missing 及章节声明的字段；title、heading、missing 使用定性文字，"
                        "不加入日期、URL、数字或算式。无本轮缺口时 missing 使用空数组。"
                        if metadata_only
                        else "提交报告计划。先调用 list_research_observations，使用准确 evidence_ids 与 "
                        "requirement_ids。sections 项含 id/heading/evidence_ids/requirement_ids，"
                        "可选 analysis、source_ids；source_ids 引用已绑定文档的准确来源 ID，"
                        "自动呈现标题、发布日期、链接与已冻结 RSS 摘要，analysis 可省略。"
                        "财务数值仍须通过 evidence_ids 绑定观测。title/heading/analysis 使用定性文字，"
                        "日期与 URL 由来源元数据呈现。summary 是数值汇总数组，不是文字摘要；"
                        "纯 RSS 报告省略 calculations、summary、controls。missing 仅列未满足本轮冻结要求的"
                        "定性资料缺口，不复制日期、URL、数字或算式；范围外全文、行情、第二来源不列为未完成。"
                        "source_ids 已呈现 RSS 摘要核对范围，无本轮缺口时 missing 使用空数组；"
                        "交付状态以实际工具回执为准。"
                    ),
                    {"plan": plan_schema},
                    ("plan",),
                )
            )
        return result

    @property
    def sources_allowed(self):
        return bool(self.scope) and not self.automation

    @property
    def report_allowed(self):
        return (
            self.contract
            and self.receipt["delivery"]["required_formats"]
            and (self.approved is None or "research_run_script" in self.approved)
        )

    @property
    def metadata_report_source_ids(self):
        if self.store.session(self.sid).get("purpose") != "discovery_research":
            return None
        context = self.service.discovery.trusted_context(self.sid)
        if not context or context.get("source_kind") != "registered_feed":
            return None
        return [source["id"] for source in context["registered_feed_sources"].values()]

    def reserve_call(self):
        if self.calls >= MAX_TOOL_CALLS:
            raise ValueError("qa_tool_budget_exhausted")
        self.calls += 1

    async def call(self, params, _emit):
        name, args = params["name"], params["arguments"]
        if ("desk_question" in self.receipt and name in self.query_names and name in {
            "search_assets", "get_stock_financials", "get_stock_quote", "get_stock_kline", "get_stock_profile",
        } and isinstance(args, dict) and not self.automation):
            raw = args["parameters"] if set(args) == {"parameters"} else args
            if isinstance(raw, dict) and not raw.get("refresh"):
                key = json.dumps([name, raw], sort_keys=True)
                if key not in self.desk_reads:
                    self.desk_reads[key] = asyncio.create_task(self._call(params))
                task = self.desk_reads[key]
                try:
                    result = await task
                except BaseException:
                    if self.desk_reads.get(key) is task:
                        self.desk_reads.pop(key)
                    raise
                if not result.get("sources") and self.desk_reads.get(key) is task:
                    self.desk_reads.pop(key)
                return copy.deepcopy(result)
        return await self._call(params)

    async def _call(self, params):
        if self.calls >= MAX_TOOL_CALLS and "desk_question" in self.receipt:
            log.info("fingpt_tool_budget_exhausted", count=self.calls)
            return {"errorCode": "qa_tool_budget_exhausted"}
        self.reserve_call()
        name, args = params["name"], params["arguments"]
        if not isinstance(args, dict):
            raise TypeError("qa_tool_arguments_invalid")
        call_id = "qa:" + self.receipt["delivery"]["task_id"] + ":" + str(self.calls)
        try:
            if name in self.query_names and "desk_question" in self.receipt:
                params = args["parameters"] if set(args) == {"parameters"} else args
                async with asyncio.timeout(32):
                    return await self.query(name, params, call_id)
            if name in self.query_names and set(args) == {"parameters"}:
                return await self.query(name, args["parameters"], call_id)
            if name == "list_research_sources" and not args and self.sources_allowed:
                sources = await self.sources(call_id)
                return {"data": sources, "sources": []}
            if (
                name == "read_research_source"
                and self.sources_allowed
                and set(args) in ({"id"}, {"id", "offset"})
                and isinstance(args["id"], str)
            ):
                return await self.read(args["id"], call_id, offset=args.get("offset", 0))
            if "datahub" in self.scope and not self.automation:
                if name == "list_frozen_datasets" and not args:
                    items = self.service.datahub.summaries(self.sid)[:30]
                    return {"data": items, "sources": []}
                if name == "read_frozen_dataset" and set(args) in (
                    {"dataset_id"},
                    {"dataset_id", "offset"},
                ):
                    return self.frozen_dataset(args["dataset_id"], offset=args.get("offset", 0))
            if name == "read_frozen_discovery" and set(args) in (set(), {"offset"}):
                context = self.service.discovery.trusted_context(self.sid)
                if context:
                    return self.frozen_discovery(context, offset=args.get("offset", 0))
            if name == "list_research_observations" and not args and self.contract:
                data = await asyncio.to_thread(
                    business_prompt_index,
                    self.service,
                    self.sid,
                    self.contract,
                    attachment_ids=self.attachments,
                    sources=self.observation_sources(),
                )
                return {
                    "data": {**data, "requirements": self.contract["requirements"]},
                    "sources": [],
                }
            if name == "write_research_report" and set(args) == {"plan"} and self.report_allowed:
                return await self.report(args["plan"])
        except (ValidationError, StoreError, sandbox.SandboxError, ProviderError) as exc:
            code = getattr(exc, "code", "qa_tool_rejected")
            return {
                "data": {"status": "unavailable", "code": code},
                "sources": [],
                "warnings": [
                    (
                        str(exc)
                        if code
                        in {
                            "qa_report_metadata_plan_required",
                            "qa_report_metadata_source_invalid",
                            "qa_report_metadata_sources_incomplete",
                        }
                        else "资料或报告计划未通过 RWB 校验"
                    )
                ],
            }
        return {
            "data": {"status": "unavailable", "code": "qa_tool_not_allowed"},
            "sources": [],
            "warnings": ["当前研究未授权此工具或参数"],
        }

    def record_source(self, source):
        self.acquired[source["id"]] = source
        self.receipt["qa_acquired_sources"] = {
            source_id: value["sha256"]
            for source_id, value in self.acquired.items()
            if isinstance(value.get("sha256"), str)
        }
        self.store.save()

    def observation_sources(self):
        web = [
            source
            for source in stored_sources(self.store, self.sid)
            if source["id"] in self.acquired
        ]
        return [
            *web,
            *(source for source in self.acquired.values() if source["id"].startswith("dataset:")),
        ]

    async def _supplement(self, name, args, query, call_id, reason):
        if (self.automation or "query_external_dataset" not in self.query_names
                or self.receipt["delivery"].get("required_formats")):
            return None
        specs = backup.alternatives(name, args, query)
        if (name == "search_assets" and query.source == "auto" and not query.as_of
                and not query.required_semantics and query.purpose == "research"
                and args.get("market", "CN") == "CN" and args.get("asset_type", "stock") == "stock"
                and set(args) <= {"query", "market", "asset_type", "limit"}
                and backup.local_research_allowed() and backup.valid_term(args.get("query"))):
            async with self.backup_slots:
                directory = await self._read_one(name, args, query, call_id, reason, (
                    "desk_industry_graph", {"q": args["query"], "limit": 20},
                ))
            if directory:
                return directory
        if reason == "financial_fields_missing":
            specs = [s for s in specs if s[0] == "backup_stock_financials"]
        if reason == "valuation_fields_missing":
            specs = [s for s in specs if s[0] == "backup_stock_quote"]
        if not specs:
            return None
        async def read(spec):
            async with self.backup_slots:
                return await self._read_one(name, args, query, call_id, reason, spec)

        answers = await asyncio.gather(*(read(s) for s in specs))
        usable = [a for a in answers if a]
        if (not usable and name == "get_stock_quote" and reason != "valuation_fields_missing"
                and specs[0][0] == "backup_stock_quote"):
            lookups = [
                ("tradingview_market", {"tool": "yahoo_price", "params": {"symbol": c.replace(".SH", ".SS")}})
                for c in specs[0][1]["codes"] if re.fullmatch(r"\d{6}\.(?:SH|SZ)", c)
            ]
            usable = [a for a in await asyncio.gather(*(read(s) for s in lookups)) if a]
        if not usable:
            return None
        result = usable[0]
        result["data"]["attempted"] = [s[0] for s in specs]
        if name not in {"get_financial_news", "search_research_reports", "search_announcements", "get_stock_quote"}:
            return result
        # Reference offsets are positions in each original snapshot, never positions
        # in the merged list. Clip the latter independently in the worker.
        items, refs, seen = [], [], set()
        # Interleave providers so a full first page cannot crowd out other sources.
        ranked = ((a, i) for i in range(max(len(a["data"]["items"]) for a in usable))
                  for a in usable if i < len(a["data"]["items"]))
        for response, i in ranked:
            item = response["data"]["items"][i]
            key = (item.get("title") or item.get("content") or json.dumps(item, sort_keys=True))[:240]
            if key in seen or len(items) >= min(args.get("limit", 20), 20):
                continue
            seen.add(key)
            for ref in response["sources"]:
                if ref.get("item_offset", ref.get("row_offset", 0)) == i:
                    refs.append({**ref, "item_offset": len(items)})
            items.append(item)
        result["data"].update(items=items, total=len(items))
        result["sources"] = refs
        if name == "search_research_reports" and items:
            await self._report_preview(items, refs, call_id)
        return result

    async def _report_preview(self, items, refs, call_id):
        for i, item in enumerate(items):
            report_id = item.get("report_id")
            if (not isinstance(report_id, str) or not re.fullmatch(r"AP\d{10,30}", report_id)
                    or report_id in self.read_covers or len(self.read_covers) >= 4):
                continue
            self.read_covers.add(report_id)
            manifest = await backup.read_backup(self, ("backup_report_excerpt", {"report_id": report_id}), call_id)
            if manifest and manifest.get("row_count"):
                docs = self.service.datahub.rows(self.sid, manifest["dataset_id"], limit=1)["items"]
                if docs and docs[0].get("report_id") == report_id:
                    page = docs[0]
                    item.update(content=page["content"], coverage=page["coverage"])
                    source = {"id": "dataset:" + manifest["dataset_id"], "title": item["title"] + " · PDF 第 1 页",
                              "provider": item.get("publisher") or item.get("org") or "东方财富", "as_of": item.get("published_at"),
                              "url": page["url"], "sha256": manifest["manifest_sha256"]}
                    self.record_source(source)
                    refs.append({**_source(source), "item_offset": i})
            break

    async def _read_one(self, name, args, query, call_id, reason, spec):
        log.info("fingpt_supplement_requested", tool=name, reason=reason, dataset=spec[0])
        manifest = await backup.read_backup(self, spec, call_id)
        route = ("RWB MCP" if spec[0] == "backup_harness" else "本机金融工具"
                 if spec[0].startswith(("ifind_", "tradingview_")) else "AlphaDesk")
        items, offset = [], None
        positions = []
        if manifest and manifest.get("row_count"):
            rows = self.service.datahub.rows(self.sid, manifest["dataset_id"], limit=20)["items"]
            if name == "search_assets" and spec[0] == "desk_industry_graph":
                items = _directory_matches(rows, args["query"].strip())
                if len(items) != 1:
                    return None
            elif spec[0] == "backup_cn_macro":
                offset, items = backup.macro_sample(rows, query.parameters)
            elif spec[0] == "backup_stock_kline" and rows:
                data = rows[0]["data"]
                bars = [r for r in data["rows"] if query.parameters["start_date"] <= r[0]
                        <= query.parameters["end_date"]]
                if bars:
                    items = [{**data, "rows": bars}]
            else:
                items = rows[:args.get("limit", 20)]
                if name in {"search_research_reports", "get_financial_news", "get_economic_series"} and (
                    args.get("start_date") or args.get("end_date")
                ):
                    start = str(args.get("start_date") or "").replace("-", "")
                    end = str(args.get("end_date") or "99991231").replace("-", "")
                    for i, row in enumerate(items):
                        day = str(row.get("published_at") or row.get("date") or row.get("report_date") or "")[:10]
                        if day and start <= day.replace("-", "") <= end:
                            positions.append(i)
                    items = [items[i] for i in positions]
        if not items and spec[0] == "backup_cn_macro":
            previous = backup.recent_macro(self, query)
            if previous:
                manifest, items = previous
                route = "同会话历史快照"
        if not items:
            log.info("fingpt_supplement_empty", tool=name)
            return None
        title = manifest["name"]
        provider = manifest["provider"]
        observed = manifest.get("as_of")
        url = None
        if route == "RWB MCP":
            provider = manifest.get("provider_metadata", {}).get("provider") or route
            title = f"{name} · {args.get('asset') or args.get('query') or provider}"
        elif route != "同会话历史快照":
            publication = (rows[offset or 0].get("sources") or [{}])[0]
            title = publication.get("title") or title
            provider = publication.get("provider") or provider
            observed, url = publication.get("asof"), publication.get("url")
        if spec[0] == "backup_cn_macro":
            metric = backup.MACRO[query.parameters["series"]][0]
            observed = items[0]["date"]
            title = f"中国{metric} · {items[-1]['date']} 至 {observed}"
        elif spec[0] == "backup_stock_kline":
            observed = bars[-1][0]
        elif spec[0] == "desk_industry_graph" and name == "search_assets":
            observed = items[0].get("as_of")
            title = f"证券目录 · {items[0]['name']} {items[0]['asset']}"
        source = {
            "id": "dataset:" + manifest["dataset_id"], "title": title,
            "provider": f"{provider} · {route}", "as_of": observed, "url": url,
            "sha256": manifest["manifest_sha256"],
        }
        self.record_source(source)
        refs = _desk_document_sources(name, items, source)
        for ref in refs:
            if positions and "row_offset" in ref:
                ref["item_offset"] = ref["row_offset"]
                ref["row_offset"] = positions[ref["item_offset"]]
        if offset is not None:
            refs[0]["row_offset"] = offset
            # One overview row is expanded into a list of dates starting at item 0.
            refs[0]["item_offset"] = 0
        log.info("fingpt_supplement_accepted", tool=name, route=route, rows=len(items))
        return {
            "data": {
                "status": "snapshot", "items": items, "total": len(items), "as_of": observed,
                "provider": provider, "fallback": route, "primary_error": reason,
                "retrieved_at": manifest["retrieved_at"],
                "limitations": ["仅按实际覆盖期引用，可能来自缓存。观察期不代表披露日，缺少的期间和字段不得补造。"],
            },
            "sources": refs,
        }

    async def query(self, name, args, call_id):
        if not isinstance(args, dict):
            raise StoreError("参数不符合工具契约", "qa_tool_rejected", 422)
        capability = self.query_names[name]
        as_of = None
        if self.contract:
            cutoff = datetime.fromisoformat(self.contract["as_of"]).date()
            if cutoff < datetime.now(ZoneInfo("Asia/Shanghai")).date():
                as_of = datetime.combine(cutoff, time.max, ZoneInfo("Asia/Shanghai")).astimezone(
                    UTC
                )
        if name in TASKS:
            if "desk_question" in self.receipt:
                from .fingpt_skills import normalize_inputs

                args = normalize_inputs(name, args, self.contract)
            try:
                call_id, query = business_query(name, {**args, "request_id": call_id})
            except ValueError as exc:
                raise StoreError("参数不符合工具契约", "qa_tool_rejected", 422) from exc
            if as_of is not None:
                query = query.model_copy(update={"as_of": as_of})
        else:
            query = BusinessQuery(capability=capability, parameters=args, as_of=as_of)
        desk = "desk_question" in self.receipt
        options = {}
        if desk and name == "get_stock_quote" and query.as_of is None:
            options["_bypass_local_store"] = True
        manifest = None
        try:
            timeout = 4 if name == "get_stock_quote" else 12
            if (name == "search_assets" and "query_external_dataset" in self.query_names
                    and query.source == "auto" and not query.as_of and backup.local_research_allowed()):
                timeout = 2.5
            async with asyncio.timeout(timeout if desk else None):
                manifest = await self.service.datahub.query(self.sid, call_id, query, **options)
            reason = backup.failure_reason(manifest) if desk else None
        except (StoreError, TimeoutError, ProviderError) as exc:
            reason = "timeout" if isinstance(exc, TimeoutError) else getattr(exc, "code", str(exc))
            if not desk or reason not in backup.SUPPLEMENT:
                raise
        if reason:
            extra = await self._supplement(name, args, query, call_id, reason)
            if extra:
                return extra
            return {"data": {"status": "unavailable", "code": reason}, "sources": []}
        did = manifest["dataset_id"]
        window = None
        if desk and name == "get_fund_detail" and args.get("dataset") == "nav":
            window = "unit_nav"
        if desk and name == "get_stock_kline" and args.get("view") == "tencent_qfq_recent":
            window = "qfq"
        rows = self.service.datahub.rows(self.sid, did, limit=500 if window == "unit_nav" else 20)
        if window == "unit_nav" and rows["total"] > 500:
            tail = self.service.datahub.rows(self.sid, did, offset=rows["total"]-500, limit=500)
            if str(tail["items"][-1].get("date")) > str(rows["items"][0].get("date")):
                rows = tail
        if desk and name in {"get_stock_kline", "get_index_kline"} and rows["total"] > 20:
            newest = self.service.datahub.rows(self.sid, did, offset=rows["total"]-20, limit=20)
            if str(newest["items"][-1].get("date") or "") > str(rows["items"][0].get("date") or ""):
                rows = newest
        sample = []
        if window:
            today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
            item = _market_window(rows["items"], args.get("code") or args.get("asset"), window, today)
            if not item:
                return {"data": {"status": "unavailable", "code": "data_empty"}, "sources": []}
            sample = [item]
        for row in ([] if window else rows["items"]):
            if len(json.dumps([*sample, row], ensure_ascii=False).encode()) > 32000:
                break
            sample.append(row)
        if (
            capability in {"search_web", "search_research"}
            or name
            in {
                "web_search",
                "search_research_reports",
                "datahub_search_web",
                "datahub_search_research",
            }
        ) and "web" in self.scope:
            activity = {"title": name, "status": "completed", "detail": json.dumps(sample)}
            session = self.store.session(self.sid)
            existing = {row["id"]: row for row in session.get("web_search_sources", [])}
            existing.update({row["id"]: row for row in evidence_index([], [], [activity])})
            session["web_search_sources"] = list(existing.values())[-300:]
            self.store.save()
        if not manifest.get("data_success") or (desk and not rows["items"]):
            unavailable = {"status": "unavailable", "dataset_id": did}
            if desk and manifest.get("status") == "empty":
                unavailable["code"] = "data_empty"
            return {
                "data": unavailable,
                "sources": [],
                "warnings": ["数据源未通过当前研究口径核验"],
            }
        source = {
            "id": "dataset:" + did,
            "title": manifest.get("name") or capability,
            "provider": manifest.get("provider", "DataHub"),
            "as_of": manifest.get("as_of"),
            "sha256": manifest.get("manifest_sha256"),
        }
        if desk and query.capability == "factor_macro" and query.parameters.get("series") in backup.MACRO:
            metric = backup.MACRO[query.parameters["series"]][0]
            source["title"] = f"中国{metric} · {source['title']}"
        if window:
            source["title"] = f"{sample[0]['code']} · {sample[0]['basis']}"
            source["as_of"] = sample[0]["date"]
        if desk and name == "get_stock_financials" and args.get("dataset") == "financial_highlights":
            source["title"] = f"{args.get('asset')} · 东方财富财务指标"
            source["as_of"] = str(sample[0].get("REPORTDATE") or "")[:10] if sample else None
            sample = backup.company_periods(sample, args.get("asset"))
        if desk and name == "get_industry_chain_metrics" and query.source == "ext_tech_industry":
            source["title"] = f"FRED · {query.parameters.get('metric')} · 硬件或上游参考"
        if desk and query.source == "ext_alphadesk" and rows["items"]:
            if query.parameters.get("dataset") in {"desk_persona_catalog", "desk_wiki", "desk_collections", "desk_terms"}:
                source["provider"] = "AlphaDesk · 飞书知识库"
                source["title"] = "面对面资料" if query.parameters["dataset"].startswith(("desk_persona", "desk_wiki")) else "飞书同步资料"
            # A method may include a long source document. Keep the snapshot intact,
            # clip the model excerpt, and show the original publisher on the right.
            first = rows["items"][0]
            if isinstance(first, dict) and isinstance(first.get("sources"), list):
                providers = [row for row in first["sources"] if isinstance(row, dict)]
                if providers:
                    publication = providers[0]
                    source["title"] = publication.get("title") or source["title"]
                    source["provider"] = publication.get("provider") or source["provider"]
                    source["as_of"] = publication.get("asof") or source.get("as_of")
                    source["url"] = publication.get("url")
                if not sample and isinstance(first.get("data"), dict):
                    data = first["data"]
                    if isinstance(data.get("method"), str):
                        sample = [{"method": data["method"][:6000], "truncated": True,
                                   "execution": "method-reference", "nativeExecution": False}]
        if desk and not sample:
            log.warning("fingpt_data_no_usable_rows")
            return {"data": {"status": "unavailable", "code": "data_row_too_large"}, "sources": []}
        self.record_source(source)
        if desk:
            refs = _desk_document_sources(name, sample, source)
            if (name == "get_stock_quote" and query.source == "auto"
                    and any(field in args.get("fields", []) and any(r.get(field) is None for r in sample)
                            for field in ("pe_ttm", "pb"))):
                extra = await self._supplement(name, args, query, call_id, "valuation_fields_missing")
                if extra:
                    refs.extend({**s, "item_offset": len(sample)} for s in extra["sources"])
                    sample.extend(extra["data"]["items"])
            if (name == "get_stock_financials" and args.get("dataset") == "financial_highlights"
                    and self.receipt.get("company_comparison")):
                extra = await self._supplement(name, args, query, call_id, "financial_fields_missing")
                if extra:
                    other = extra["data"]["items"][0].get("data", {})
                    if other.get("rows"):
                        refs.extend({**s, "item_offset": len(sample)} for s in extra["sources"])
                        sample.append({"补充口径": other.get("unit"), "F10": other["rows"][:2]})
            return {
                "data": {
                    "status": manifest["status"],
                    "items": sample,
                    "as_of": manifest.get("as_of"),
                    "total": rows["total"],
                    "limitations": manifest.get("limitations", [])[:3],
                },
                "sources": refs,
            }
        return {
            "data": {
                "status": manifest["status"],
                "dataset_id": did,
                "items": sample,
                "total": rows["total"],
                "as_of": manifest.get("as_of"),
                "provider_metadata": manifest.get("provider_metadata", {}),
            },
            "sources": [_source(source)],
        }

    def frozen_dataset(self, did, *, manifest_sha256=None, offset=0, cutoff=None):
        if type(offset) is not int or offset < 0:
            raise StoreError("冻结资料分页位置无效", "qa_source_offset_invalid", 422)
        trusted_context(self.service, self.sid, check_capabilities=False)
        manifest = self.service.datahub.detail(self.sid, did)
        if manifest.get("snapshot_kind") == "mcp_evidence":
            self.service.mcp_runtime.assert_frozen_result_authorized(self.sid, did)
            if (
                manifest.get("provider_metadata", {}).get("admission", {}).get("report_admitted")
                is not True
            ):
                raise StoreError("该资料仅为线索", "qa_dataset_not_admitted", 403)
        if manifest_sha256 and manifest["manifest_sha256"] != manifest_sha256:
            raise StoreError("跟踪冻结资料已变化", "qa_discovery_snapshot_changed", 409)
        as_of = manifest.get("as_of")
        if self.contract and manifest_sha256 is None:
            contract_cutoff = datetime.fromisoformat(self.contract["as_of"]).date()
            today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
            if contract_cutoff < today and (
                not isinstance(as_of, str)
                or as_of in {"unknown", ""}
                or datetime.fromisoformat(as_of).date() > contract_cutoff
            ):
                raise StoreError("资料时点未获本轮授权", "qa_snapshot_cutoff", 403)
        values = self.service.datahub.rows(self.sid, did, offset=offset, limit=20)
        source = {
            "id": "dataset:" + did,
            "title": manifest.get("name") or "冻结资料",
            "provider": manifest.get("provider") or "RWB",
            "as_of": manifest.get("as_of"),
            "sha256": manifest.get("manifest_sha256"),
        }
        page = {
            "dataset_id": did,
            "manifest_sha256": source["sha256"],
            "as_of": source["as_of"],
            "items": [],
            "offset": offset,
            "next_offset": None,
            "total": values["total"],
            "limitations": manifest.get("limitations", []),
        }
        if cutoff is not None:
            page["cutoff"] = cutoff
        if (
            len(json.dumps(page, ensure_ascii=False, separators=(",", ":")).encode("utf-16-le"))
            // 2
            > SOURCE_PAGE_JSON_LIMIT
        ):
            raise StoreError("冻结资料分页超出响应上限", "qa_source_page_too_large", 409)
        for item in values["items"]:
            end = offset + len(page["items"]) + 1
            candidate = {
                **page,
                "items": [*page["items"], item],
                "next_offset": end if end < values["total"] else None,
            }
            if (
                len(
                    json.dumps(candidate, ensure_ascii=False, separators=(",", ":")).encode(
                        "utf-16-le"
                    )
                )
                // 2
                > SOURCE_PAGE_JSON_LIMIT
            ):
                break
            page = candidate
        if values["items"] and not page["items"]:
            raise StoreError("冻结资料单行超出响应上限", "qa_source_page_too_large", 409)
        self.record_source(source)
        return {"data": page, "sources": [_source(source)]}

    def frozen_discovery(self, context, *, offset=0):
        return self.frozen_dataset(
            context["dataset_id"],
            manifest_sha256=context["dataset_manifest_sha256"],
            offset=offset,
            cutoff=context["cutoff"],
        )

    async def sources(self, call_id):
        sources = []
        if "uploads" in self.scope:
            sources.extend(
                source
                for source in evidence_index(
                    upload_evidence_files(self.store, self.sid, self.store.files(self.sid)), [], []
                )
                if source["file_id"] in self.attachments
            )
        sources.extend(self.service.dossiers.registered_sources(self.sid))
        if "web" in self.scope:
            found = await execute_source(self.service, self.sid, call_id, "list")
            sources.extend(source for source in found["sources"] if source["id"].startswith("web:"))
        return sources

    async def read(self, identifier, call_id, *, offset=0):
        if type(offset) is not int or offset < 0:
            raise StoreError("来源分页位置无效", "qa_source_offset_invalid", 422)
        if "uploads" in self.scope and identifier.startswith("file:"):
            if offset:
                raise StoreError("附件不支持来源分页", "qa_source_offset_invalid", 422)
            fid = identifier[5:]
            if fid not in self.attachments or not any(
                item["id"] == fid and item["kind"] == "inputs"
                for item in upload_evidence_files(self.store, self.sid, self.store.files(self.sid))
            ):
                raise StoreError("附件未获本轮授权", "qa_attachment_scope", 403)
            name, data = await read_attachment(self.service, self.sid, fid)
            return {
                "data": data,
                "sources": [_source({"id": identifier, "title": name})],
            }
        allowed = ("web" in self.scope and identifier.startswith("web:")) or (
            "uploads" in self.scope and identifier.startswith("dossier:")
        )
        if not allowed:
            raise StoreError("来源未获本轮授权", "qa_source_scope", 403)
        data = await execute_source(self.service, self.sid, call_id, "read", identifier, full=True)
        source = data.get("source") or {
            "id": identifier,
            "title": data.get("title") or identifier,
            "url": data.get("url"),
            "as_of": data.get("as_of"),
        }
        content = data["content"]
        if offset and offset >= len(content):
            raise StoreError("来源分页位置无效", "qa_source_offset_invalid", 422)
        page = {
            "content": "",
            "source": {**_source(source), "id": source["id"], "sha256": source.get("sha256")},
            "observation_id": data.get("observation_id", source["id"]),
            "offset": offset,
            "next_offset": len(content),
            "truncated": True,
        }
        envelope = json.dumps(page, ensure_ascii=False, separators=(",", ":"))
        envelope_size = len(envelope.encode("utf-16-le")) // 2
        remaining = SOURCE_PAGE_JSON_LIMIT - envelope_size
        low, high = 0, min(SOURCE_PAGE_CHARS, len(content) - offset)
        while low < high:
            count = (low + high + 1) // 2
            encoded = json.dumps(content[offset : offset + count], ensure_ascii=False)
            if len(encoded.encode("utf-16-le")) // 2 - 2 <= remaining:
                low = count
            else:
                high = count - 1
        if remaining < 0 or (not low and offset < len(content)):
            raise StoreError("来源分页超出响应上限", "qa_source_page_too_large", 409)
        end = offset + low
        page.update(
            content=content[offset:end],
            next_offset=end if end < len(content) else None,
            truncated=end < len(content),
        )
        self.record_source(source)
        return {"data": page, "sources": [_source(source)]}

    async def report(self, plan):
        if self.report_written:
            raise StoreError("本轮报告已生成", "qa_report_already_written", 409)
        metadata_ids = self.metadata_report_source_ids
        if metadata_ids is not None and isinstance(plan, dict):
            sections = plan.get("sections")
            if set(plan) - {"title", "sections", "missing"} or (
                isinstance(sections, list)
                and any(
                    isinstance(section, dict)
                    and (
                        set(section)
                        - {"id", "heading", "source_ids", "requirement_ids", "evidence_ids"}
                        or section.get("evidence_ids", []) != []
                    )
                    for section in sections
                )
            ):
                log.warning("qa_report_metadata_plan_rejected")
                raise StoreError(METADATA_REPORT_GUIDANCE, "qa_report_metadata_plan_required", 422)
            if isinstance(sections, list):
                approved_ids, selected_ids = set(metadata_ids), set()
                for section in sections:
                    if not isinstance(section, dict):
                        continue
                    refs = section.get("source_ids")
                    if not isinstance(refs, list) or any(
                        not isinstance(ref, str) or ref not in approved_ids for ref in refs
                    ):
                        log.warning("qa_report_metadata_source_invalid")
                        raise StoreError(
                            "source_ids 只能选择本工具枚举的冻结公告 file: ID；dataset: ID 是控制快照，"
                            "不能代替公告来源。",
                            "qa_report_metadata_source_invalid",
                            422,
                        )
                    selected_ids.update(refs)
                missing_ids = approved_ids - selected_ids
                if missing_ids:
                    log.warning("qa_report_metadata_sources_incomplete")
                    raise StoreError(
                        "正式摘要清单尚未覆盖本轮全部冻结公告，请在各节 source_ids 补入："
                        + "、".join(sorted(missing_ids)),
                        "qa_report_metadata_sources_incomplete",
                        422,
                    )
        await asyncio.to_thread(
            write_business_snapshot,
            self.service,
            self.sid,
            self.contract,
            attachment_ids=self.attachments,
            sources=self.observation_sources(),
        )
        context = {
            "task_id": self.contract["task_id"],
            "contract_sha256": self.contract["sha256"],
            "as_of": self.contract["as_of"],
            "requirement_ids": [row["id"] for row in self.contract["requirements"]],
            "formats": required_report_formats(self.contract, self.receipt["delivery"]),
        }
        target = required_body_target(self.contract)
        if target:
            context["body_target"] = target
        code = (
            "import json\nfrom research_report_plan import write_business_report_plan\n"
            "write_business_report_plan(json.loads(" + repr(json.dumps(context)) + "), "
            "json.loads(" + repr(json.dumps(plan)) + "))\n"
        )
        run = asyncio.create_task(
            asyncio.to_thread(
                sandbox.run_script,
                self.service.delivery.config,
                self.store.directory(self.sid),
                code,
            )
        )
        try:
            outcome = await asyncio.shield(run)
        except asyncio.CancelledError:
            await run
            raise
        if outcome.status != "completed":
            errors = re.findall(
                r"(?m)^ValueError: (research_[a-z][a-z0-9_]{0,119})$", outcome.stderr
            )
            error_code = errors[-1] if errors else "qa_report_plan_failed"
            log.warning("qa_report_plan_failed", code=error_code, status=outcome.status)
            raise StoreError("报告计划未完成", error_code, 409)
        self.report_written = True
        return {"data": {"status": "generated", "quality": "pending_host_check"}, "sources": []}
