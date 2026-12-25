"""Four account-bound readonly tools. Identity comes exclusively from SDK bearer context."""

import inspect
import json
from typing import Annotated, Literal

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from core.observability import get_logger

from ..datahub.task_contracts import (
    TASKS,
    browse_business_domains,
    business_directory,
    describe_business_tool,
    domain_metadata,
)
from ..multiuser.accounts import AccountError
from .backend import ReadError, canonical_id
from .config import RESPONSE_BYTES
from .models import CONFIGURED_DATA_SCOPE, SCOPE, has_data_scope

log = get_logger(__name__)

SKILL_LIST_DESCRIPTION = (
    "List enabled public skills. Combine space-separated keywords and filters in query "
    "(domain:, object:, industry:, chain:, method:, task:, tool:, package:, data:, dataset:, "
    "readiness:). All must match. Example: chain:算力链 readiness:available. "
    "Use the returned version as expected_version in get_skill_guide."
)
SKILL_GUIDE_DESCRIPTION = (
    "Read a public skill's current instructions, tools, inputs and optional references. "
    "Pass expected_version from list_skills to reject changes. On skill_version_conflict, "
    "list again and review the new version. Omit it to read the current version."
)

# These defaults only apply to the standard view. Preserve omission across the
# SDK's signature validation, which otherwise injects defaults into kwargs.
CONDITIONAL_DEFAULT_FIELDS = {
    "get_stock_kline": "adjustment",
    "get_stock_quote": "fields",
    "get_stock_financials": "period",
}
TOOL_ARGUMENTS = {
    "rwb_capabilities_list": frozenset(),
    "rwb_datasets_list": frozenset({"context_id"}),
    "rwb_dataset_read": frozenset({"context_id", "dataset_id", "view", "offset", "limit"}),
    "rwb_source_read": frozenset({"context_id", "file_id", "offset", "limit"}),
}
DATA_TOOL_ARGUMENTS = {
    "rwb_datahub_status": frozenset({"query_id", "offset", "limit"}),
    "rwb_datahub_cancel": frozenset({"query_id"}),
}
TOOL_ARGUMENTS.update(DATA_TOOL_ARGUMENTS)
CONFIGURED_TOOL_ARGUMENTS = {
    "rwb_datahub_catalog": frozenset(),
    "rwb_datahub_browse_domains": frozenset({"domain_id"}),
    "rwb_datahub_describe_tool": frozenset({"tool_name"}),
    "rwb_datahub_execute_tool": frozenset({"tool_name", "arguments"}),
    "list_skills": frozenset({"institute_group", "scope", "query"}),
    "get_skill_guide": frozenset({"skill_id", "include_references", "expected_version"}),
    "list_report_workflows": frozenset({"due_only", "include_drafts"}),
    "get_report_workflow_brief": frozenset(
        {"workflow_id", "run_id", "period_label", "include_templates"}
    ),
    "claim_report_run": frozenset({"workflow_id", "run_id", "period_label", "agent_name"}),
    "update_report_run_status": frozenset(
        {
            "run_id",
            "status",
            "summary",
            "data_status",
            "quality_status",
            "missing",
            "evidence",
            "failure_code",
            "agent_name",
        }
    ),
    "submit_report_run_artifact": frozenset(
        {
            "run_id",
            "filename",
            "content",
            "encoding",
            "format_hint",
            "append",
            "mark_ready_for_review",
            "submission_id",
        }
    ),
    "list_report_runs": frozenset({"workflow_id", "limit"}),
}
TOOL_ARGUMENTS.update(CONFIGURED_TOOL_ARGUMENTS)
TASK_TOOL_ARGUMENTS = {name: frozenset(task.schema.model_fields) for name, task in TASKS.items()}
CONFIGURED_TOOL_ARGUMENTS.update(TASK_TOOL_ARGUMENTS)
TOOL_ARGUMENTS.update(TASK_TOOL_ARGUMENTS)
UUIDArg = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
]
FileArg = Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")]
Offset = Annotated[int, Field(ge=0, le=100000000, strict=True)]
RowsLimit = Annotated[int, Field(ge=1, le=500, strict=True)]
TextLimit = Annotated[int, Field(ge=1, le=12000, strict=True)]


def register_tools(server, store, backend, datahub=None):
    annotations = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
    )

    def principal(*, query=False, configured=False):
        token = get_access_token()
        if token is None:
            raise ReadError("access_denied")
        try:
            record = store.verify_access(token.token, resource=store.resource)
        except AccountError as exc:
            log.warning("mcp_tool_authorization_denied")
            raise ToolError(
                "authorization_unavailable" if exc.status >= 500 else "access_denied"
            ) from None
        if (
            (record.user_id, record.client_id, record.issuer, record.scopes)
            != (
                token.subject,
                token.client_id,
                (token.claims or {}).get("iss"),
                tuple(token.scopes),
            )
            or SCOPE not in record.scopes
            or (query and not has_data_scope(record.scopes))
            or (configured and CONFIGURED_DATA_SCOPE not in record.scopes)
        ):
            raise ReadError("access_denied")
        return record

    def materials(record):
        try:
            return store.list_grant_materials(record.grant_id, user_id=record.user_id)
        except AccountError as exc:
            log.warning("mcp_material_authorization_denied")
            raise ToolError(
                "authorization_unavailable" if exc.status >= 500 else "access_denied"
            ) from None

    def bounded(value):
        # The HTTP gate additionally bounds the actual SDK response envelope.
        if len(json.dumps(value, ensure_ascii=False).encode()) > RESPONSE_BYTES // 2:
            raise ToolError("response_too_large")
        return value

    def describe(material):
        return {
            "context_id": material.context_id,
            "kind": material.kind,
            "object_id": material.object_id,
            "sha256": material.sha256,
            "digest_status": "approved_expected_original",
            "availability": "not_checked",
            "physical_verification": "not_checked",
            "classification": material.classification,
            "metadata": {
                "status": "missing",
                "title": None,
                "provider": None,
                "as_of": None,
                "url": None,
                "pit": "unknown",
            },
        }

    def checked_listing(context_id=None, kind=None):
        record = principal()
        selected = materials(record)
        usable = [m for m in selected if m.kind in {"dataset", "source"}]
        try:
            for material in usable:
                canonical_id(material.context_id)
                canonical_id(material.object_id, file=material.kind == "source")
            if context_id is not None:
                canonical_id(context_id)
        except ReadError:
            raise ToolError("unsupported_material_identifier") from None
        if context_id is not None and not any(m.context_id == context_id for m in usable):
            raise ToolError("access_denied")
        result = [
            describe(m)
            for m in usable
            if (context_id is None or m.context_id == context_id)
            and (kind is None or m.kind == kind)
        ]
        current = principal()
        if current != record or selected != materials(current):
            raise ToolError("access_denied")
        return result

    async def read(kind, context_id, object_id, offset, limit, view="rows"):
        try:
            canonical_id(context_id)
            canonical_id(object_id, file=kind == "source")
            record = principal()
            material = next(
                (
                    item
                    for item in materials(record)
                    if (item.context_id, item.kind, item.object_id) == (context_id, kind, object_id)
                ),
                None,
            )
            if material is None:
                raise ReadError("access_denied")
            result = await backend.read(
                record.user_id, material, offset=offset, limit=limit, view=view
            )
            current = principal()
            if current != record or material not in materials(current):
                raise ReadError("access_denied")
            log.info("mcp_frozen_read_completed", kind=kind)
            return bounded(
                {
                    "context_id": context_id,
                    "object_id": object_id,
                    "classification": material.classification,
                    **result,
                }
            )
        except (ReadError, AccountError) as exc:
            code = (
                str(exc)
                if isinstance(exc, ReadError)
                else "authorization_unavailable" if exc.status >= 500 else "access_denied"
            )
            log.warning("mcp_frozen_read_denied", code=code)
            raise ToolError(code) from None

    @server.tool(annotations=annotations)
    def rwb_capabilities_list() -> dict:
        """Discover approved frozen data capabilities and usable grant contexts without backend allocation."""
        approved = checked_listing()
        context_ids = sorted({m["context_id"] for m in approved})
        return bounded(
            {
                "tools": [
                    "rwb_capabilities_list",
                    "rwb_datasets_list",
                    "rwb_dataset_read",
                    "rwb_source_read",
                ],
                "scope": SCOPE,
                "execution": False,
                "rows_limit": 500,
                "text_limit": 12000,
                "materials": "explicit_grant_only",
                "contexts": [
                    {
                        "context_id": sid,
                        "metadata": {"status": "missing", "title": None},
                        "materials": [m for m in approved if m["context_id"] == sid],
                    }
                    for sid in context_ids
                ],
                "data_capabilities": [
                    {
                        "kind": kind,
                        "context_ids": sorted(
                            {m["context_id"] for m in approved if m["kind"] == kind}
                        ),
                        "views": (
                            ["manifest", "rows"] if kind == "dataset" else ["references", "text"]
                        ),
                        "source": "approved_material_registry",
                        "execution": False,
                    }
                    for kind in sorted({m["kind"] for m in approved})
                ],
            }
        )

    @server.tool(annotations=annotations)
    def rwb_datasets_list(context_id: UUIDArg) -> dict:
        """List only approved frozen datasets in one authorized grant context."""
        return bounded({"context_id": context_id, "items": checked_listing(context_id, "dataset")})

    @server.tool(annotations=annotations)
    async def rwb_dataset_read(
        context_id: UUIDArg,
        dataset_id: UUIDArg,
        offset: Offset = 0,
        limit: RowsLimit = 100,
        view: Literal["manifest", "rows"] = "rows",
    ) -> dict:
        """Read the original approved manifest or a page from fully hash-verified frozen rows."""
        return await read("dataset", context_id, dataset_id, offset, limit, view)

    @server.tool(annotations=annotations)
    async def rwb_source_read(
        context_id: UUIDArg,
        file_id: FileArg | None = None,
        offset: Offset = 0,
        limit: TextLimit = 12000,
    ) -> dict:
        """Omit file_id to list approved context sources; otherwise read verified frozen UTF8 text."""
        if file_id is None:
            return bounded(
                {"context_id": context_id, "items": checked_listing(context_id, "source")}
            )
        return await read("source", context_id, file_id, offset, limit)

    if datahub is None:
        return

    async def data_operation(operation, *args, configured=False, **kwargs):
        try:
            record = principal(query=True, configured=configured)
            result = await operation(record, *args, **kwargs)
            if principal(query=True, configured=configured) != record:
                raise ReadError("access_denied")
            return bounded(result)
        except (ReadError, AccountError, ValueError) as exc:
            code = (
                str(exc)
                if isinstance(exc, ReadError)
                else "invalid_data_query" if isinstance(exc, ValueError) else "access_denied"
            )
            log.warning("mcp_public_data_operation_rejected", code=code)
            raise ToolError(code) from None

    execution = ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True
    )

    @server.tool(annotations=annotations)
    async def rwb_datahub_status(
        query_id: UUIDArg, offset: Offset = 0, limit: RowsLimit = 100
    ) -> dict:
        """Read this grant's query status and verified frozen result, preserving source/units/missing/as_of/PIT and pagination. status=completed only means execution ended; check data_success separately."""
        return await data_operation(datahub.status, query_id, offset=offset, limit=limit)

    @server.tool(annotations=execution)
    async def rwb_datahub_cancel(query_id: UUIDArg) -> dict:
        """Cancel this grant's exact pending public-data query; completed data is retained and never refetched."""
        return await data_operation(datahub.cancel, query_id)

    @server.tool(annotations=annotations)
    async def rwb_datahub_catalog() -> CallToolResult:
        """List this account's callable DataHub sources, implemented bindings and business parameters. Reuses existing configuration and permissions; does not call suppliers or return credentials."""
        catalog = await data_operation(datahub.configured_catalog, configured=True)
        registered = (
            {tool.name: tool for tool in await server.list_tools()}
            if callable(getattr(datahub, "task_query", None))
            else {}
        )
        directory = (
            business_directory(registered_tools=registered)
            if registered
            else business_directory(())
        )
        raw_payload = {
            **catalog,
            "business_directory_format": directory["format"],
            "business_domains": directory["domains"],
        }
        if len(json.dumps(raw_payload, ensure_ascii=False).encode()) > RESPONSE_BYTES // 2:
            compact_domains = [
                {
                    **domain_entry,
                    "tools": [
                        {key: value for key, value in tool_entry.items() if key != "input_schema"}
                        for tool_entry in domain_entry.get("tools", [])
                    ],
                }
                for domain_entry in directory["domains"]
            ]
            raw_payload = {
                **catalog,
                "business_directory_format": directory["format"],
                "business_domains": compact_domains,
                "schema_discovery_tool": "rwb_datahub_describe_tool",
            }
        payload = bounded(raw_payload)
        return CallToolResult(
            content=[
                TextContent(
                    type="text",
                    text=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                )
            ]
        )

    @server.tool(annotations=annotations)
    async def rwb_datahub_browse_domains(domain_id: str | None = None) -> dict:
        """Browse DataHub business domains and compact tool summaries for hybrid discovery."""
        principal(query=True, configured=True)
        try:
            return bounded(browse_business_domains(domain_id))
        except KeyError:
            raise ToolError("unknown_business_domain") from None

    @server.tool(annotations=annotations)
    async def rwb_datahub_describe_tool(tool_name: str) -> dict:
        """Inspect full JSON schema and domain metadata for one DataHub business tool."""
        principal(query=True, configured=True)
        try:
            return bounded(describe_business_tool(tool_name))
        except KeyError:
            raise ToolError("unknown_business_tool") from None

    @server.tool(annotations=annotations, description=SKILL_LIST_DESCRIPTION)
    async def list_skills(
        institute_group: str | None = None,
        scope: Literal["shared", "dedicated"] | None = None,
        query: str | None = None,
    ) -> dict:
        if not callable(getattr(datahub, "list_skills", None)):
            raise ToolError("skills_unavailable")
        return await data_operation(
            datahub.list_skills,
            institute_group=institute_group,
            scope=scope,
            query=query,
            configured=True,
        )

    @server.tool(annotations=annotations, description=SKILL_GUIDE_DESCRIPTION)
    async def get_skill_guide(
        skill_id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,99}$")],
        include_references: bool = False,
        expected_version: Annotated[int, Field(ge=1, strict=True)] | None = None,
    ) -> dict:
        if not callable(getattr(datahub, "get_skill_guide", None)):
            raise ToolError("skills_unavailable")
        return await data_operation(
            datahub.get_skill_guide,
            skill_id,
            include_references=include_references,
            expected_version=expected_version,
            configured=True,
        )

    @server.tool(annotations=annotations)
    async def list_report_workflows(
        due_only: bool = False,
        include_drafts: bool = False,
    ) -> dict:
        """List fixed report workflows managed by RWB with schedule & due flags. For scheduled Codex/Harness runs, call list_report_workflows(due_only=true) first to discover due or dispatched reports."""
        if not callable(getattr(datahub, "list_report_workflows", None)):
            raise ToolError("report_workflows_unavailable")
        return await data_operation(
            datahub.list_report_workflows,
            due_only=due_only,
            include_drafts=include_drafts,
            configured=True,
        )

    @server.tool(annotations=annotations)
    async def get_report_workflow_brief(
        workflow_id: Annotated[
            str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
        ],
        run_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{1,119}$")] | None = None,
        period_label: Annotated[str, Field(max_length=80)] | None = None,
        include_templates: bool = True,
    ) -> dict:
        """Read the full fixed-report specification (rwb-report-dispatch-v1): section blocks, instructions, bound skills, DataHub tools, delivery contract, and template excerpts."""
        if not callable(getattr(datahub, "get_report_workflow_brief", None)):
            raise ToolError("report_workflows_unavailable")
        return await data_operation(
            datahub.get_report_workflow_brief,
            workflow_id,
            run_id=run_id,
            period_label=period_label,
            include_templates=include_templates,
            configured=True,
        )

    @server.tool(annotations=execution)
    async def claim_report_run(
        workflow_id: Annotated[
            str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
        ],
        run_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{1,119}$")] | None = None,
        period_label: Annotated[str, Field(max_length=80)] | None = None,
        agent_name: Annotated[str, Field(max_length=80)] = "codex",
    ) -> dict:
        """Claim a pending/dispatched/revision report run (or create & claim a new scheduled run) and return {run, brief}. Advances due schedule windows to prevent duplicate triggers."""
        if not callable(getattr(datahub, "claim_report_run", None)):
            raise ToolError("report_workflows_unavailable")
        return await data_operation(
            datahub.claim_report_run,
            workflow_id,
            run_id=run_id,
            period_label=period_label,
            agent_name=agent_name,
            configured=True,
        )

    @server.tool(annotations=execution)
    async def update_report_run_status(
        run_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{1,119}$")],
        status: Literal["running", "awaiting_review", "failed"] | None = None,
        summary: Annotated[str, Field(max_length=4000)] | None = None,
        data_status: Literal["pending", "passed", "blocked_data"] | None = None,
        quality_status: Literal["pending", "passed", "incomplete"] | None = None,
        missing: list[str] | None = None,
        evidence: list[dict] | None = None,
        step_updates: list[dict] | None = None,
        failure_code: Annotated[str, Field(max_length=120)] | None = None,
        agent_name: Annotated[str, Field(max_length=80)] | None = None,
    ) -> dict:
        """Report external Harness Agent progress, per-step updates (step_updates=[{step_id, status, note}]), data-source evidence, gaps, or mark a report run awaiting_review for human finalization in RWB."""
        if not callable(getattr(datahub, "update_report_run_status", None)):
            raise ToolError("report_workflows_unavailable")
        return await data_operation(
            datahub.update_report_run_status,
            run_id,
            status=status,
            summary=summary,
            data_status=data_status,
            quality_status=quality_status,
            missing=missing,
            evidence=evidence,
            step_updates=step_updates,
            failure_code=failure_code,
            agent_name=agent_name,
            configured=True,
        )

    @server.tool(annotations=execution)
    async def submit_report_run_artifact(
        run_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{1,119}$")],
        filename: Annotated[str, Field(min_length=1, max_length=160)],
        content: str,
        encoding: Literal["utf-8", "base64"] = "utf-8",
        format_hint: Annotated[str, Field(max_length=32)] | None = None,
        append: bool = False,
        mark_ready_for_review: bool = False,
        submission_id: Annotated[str, Field(min_length=1, max_length=96)] | None = None,
    ) -> dict:
        """Submit a produced report file (md/html/pdf/docx/xlsx/pptx/png/csv/json) to RWB. Use append=true for chunked uploads within the 64 KiB MCP envelope, using one unique submission_id per chunk and reusing it for retries. Receipt confirms storage only."""
        if not callable(getattr(datahub, "submit_report_run_artifact", None)):
            raise ToolError("report_workflows_unavailable")
        return await data_operation(
            datahub.submit_report_run_artifact,
            run_id,
            filename=filename,
            content=content,
            encoding=encoding,
            format_hint=format_hint,
            append=append,
            mark_ready_for_review=mark_ready_for_review,
            submission_id=submission_id,
            recheck=lambda: principal(query=True, configured=True),
            configured=True,
        )

    @server.tool(annotations=annotations)
    async def list_report_runs(
        workflow_id: Annotated[
            str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
        ],
        limit: Annotated[int, Field(ge=1, le=30, strict=True)] = 10,
    ) -> dict:
        """Inspect recent runs, review notes, and delivered artifacts for a fixed report workflow to preserve cross-period consistency."""
        if not callable(getattr(datahub, "list_report_runs", None)):
            raise ToolError("report_workflows_unavailable")
        return await data_operation(
            datahub.list_report_runs,
            workflow_id,
            limit=limit,
            configured=True,
        )

    @server.tool(annotations=execution)
    async def rwb_datahub_execute_tool(tool_name: str, arguments: dict | None = None) -> dict:
        """Execute any registered DataHub business tool by name under the same OAuth and snapshot gates."""
        if tool_name not in TASKS:
            raise ToolError("unknown_business_tool")
        if arguments is not None and not isinstance(arguments, dict):
            raise ToolError("invalid_data_query")
        if not callable(getattr(datahub, "task_query", None)):
            raise ToolError("data_query_unavailable")
        return await data_operation(
            datahub.task_query, tool_name, dict(arguments or {}), configured=True
        )

    if callable(getattr(datahub, "task_query", None)):
        for name, (domain, _, schema, description) in TASKS.items():

            def build_task(tool_name, argument_model, business_domain, text):
                conditional_field = CONDITIONAL_DEFAULT_FIELDS.get(tool_name)

                async def operation(**arguments) -> dict:
                    if conditional_field is not None:
                        arguments = {
                            key: value for key, value in arguments.items() if value is not None
                        }
                    return await data_operation(
                        datahub.task_query, tool_name, arguments, configured=True
                    )

                operation.__name__ = tool_name
                operation.__doc__ = (
                    f"[{business_domain}] {text} "
                    "返回原查询 id；使用 rwb_datahub_status(query_id=id)读取冻结结果与分页，"
                    "核对 data_success、单位、缺失与 PIT。request_id 同键同参复用。"
                )
                annotations_map = {"return": dict}
                parameters = []
                for key, field in argument_model.model_fields.items():
                    annotations_map[key] = field.rebuild_annotation()
                    if field.description:
                        annotations_map[key] = Annotated[
                            annotations_map[key], Field(description=field.description)
                        ]
                    default = inspect.Parameter.empty
                    if not field.is_required():
                        default = field.get_default(call_default_factory=True)
                    if key == conditional_field:
                        annotations_map[key] = Annotated[
                            annotations_map[key], Field(json_schema_extra={"default": default})
                        ]
                        default = None
                    parameters.append(
                        inspect.Parameter(
                            key,
                            inspect.Parameter.KEYWORD_ONLY,
                            default=default,
                            annotation=annotations_map[key],
                        )
                    )
                operation.__annotations__ = annotations_map
                operation.__signature__ = inspect.Signature(parameters, return_annotation=dict)
                return operation

            server.tool(
                annotations=execution,
                meta=domain_metadata(name),
            )(build_task(name, schema, domain, description))
