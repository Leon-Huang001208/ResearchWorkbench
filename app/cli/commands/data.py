"""Unified DataHub CLI (`rwb data domains|tools|describe|run|catalog`).

Executes DataHub contracts in-process via ``Store`` + ``DataHub`` without
requiring a running Web server or legacy connector registry handlers.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import sys
import types
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal, Union, get_args, get_origin

import click

from core.observability import get_logger

logger = get_logger(__name__)

_VALID_AVAILABILITY_STATUSES = frozenset({"available", "credential_required", "qa_only", "planned"})


class _CliDataError(Exception):
    """Fail-closed CLI validation or capability gating error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _emit_json(payload: Any) -> None:
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


@contextmanager
def _json_output_guard(enabled: bool) -> Iterator[None]:
    """Keep all stdlib/structlog logging and accidental stdout writes off stdout."""
    if not enabled:
        yield
        return

    from app.cli.main import _machine_output_logging

    try:
        import structlog
    except ImportError:
        structlog = None  # type: ignore[assignment]

    prev_cfg: dict[str, Any] | None = None
    prev_levels: list[tuple[logging.Handler, int]] = []
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler) and not isinstance(
            handler, logging.FileHandler
        ):
            prev_levels.append((handler, handler.level))
            handler.setLevel(logging.CRITICAL)

    if structlog is not None:
        try:
            prev_cfg = structlog.get_config()
            structlog.configure(
                processors=[structlog.processors.JSONRenderer()],
                logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
                wrapper_class=structlog.make_filtering_bound_logger(logging.CRITICAL),
                cache_logger_on_first_use=False,
            )
        except (TypeError, ValueError, RuntimeError):
            prev_cfg = None

    try:
        with _machine_output_logging(True):
            yield
    finally:
        for handler, lvl in prev_levels:
            handler.setLevel(lvl)
        if structlog is not None and prev_cfg is not None:
            try:
                structlog.reset_defaults()
                if prev_cfg:
                    structlog.configure(**prev_cfg)
            except (TypeError, ValueError, RuntimeError) as exc:
                sys.stderr.write(f"structlog restore skipped: {type(exc).__name__}\n")


def _handle_error(exc: Exception, *, as_json: bool) -> None:
    from app.research_web.store import StoreError

    if isinstance(exc, _CliDataError):
        code, message = exc.code, exc.message
    elif isinstance(exc, StoreError):
        code = exc.code or "datahub_store_error"
        message = str(exc) or code
    elif isinstance(exc, ValueError):
        code = "invalid_data_query"
        message = str(exc) or code
    elif isinstance(exc, click.BadParameter):
        code = "invalid_data_query"
        message = exc.format_message()
    elif isinstance(exc, click.ClickException):
        if not as_json:
            raise exc
        code = "invalid_data_query"
        message = exc.format_message()
    else:
        code = "datahub_cli_error"
        message = f"DataHub CLI execution failed ({type(exc).__name__})"

    with _json_output_guard(as_json):
        logger.warning("rwb_data_command_failed", error_code=code, error_type=type(exc).__name__)
    if as_json:
        _emit_json({"ok": False, "error": {"code": code, "message": message}})
        raise SystemExit(1) from exc
    raise click.ClickException(f"[{code}] {message}") from exc


def _resolve_data_root(data_home: Path | None = None) -> Path:
    """Resolve Research Web data root: --data-home > RESEARCH_DATA_HOME > default."""
    if data_home is not None:
        return Path(data_home).expanduser()
    env_home = os.environ.get("RESEARCH_DATA_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".research-workbench" / "research-web"


def _build_datahub(data_home: Path | None = None) -> Any:
    """Construct Store + DataHub in-process (no running Web server required)."""
    from app.research_web.datahub import DataHub
    from app.research_web.store import Store

    data_root = _resolve_data_root(data_home)
    store = Store(data_root)
    return DataHub(store)


def _availability_detail(tool_name: str, *, static_catalog: dict[str, Any] | None = None) -> dict:
    from app.research_web.datahub.task_contracts import tool_availability_detail

    if (
        static_catalog is not None
        and "_catalog" in inspect.signature(tool_availability_detail).parameters
    ):
        return tool_availability_detail(tool_name, _catalog=static_catalog)
    return tool_availability_detail(tool_name)


def _annotation_types(annotation: Any) -> set[type[Any]]:
    if annotation is None or annotation is type(None):
        return {type(None)}
    origin = get_origin(annotation)
    if origin is Annotated:
        args = get_args(annotation)
        return _annotation_types(args[0]) if args else set()
    if origin in (Union, types.UnionType):
        found: set[type[Any]] = set()
        for arg in get_args(annotation):
            found |= _annotation_types(arg)
        return found
    if origin is Literal:
        return {type(val) for val in get_args(annotation)}
    if origin in (list, tuple, set, frozenset):
        return {list}
    if origin is dict:
        return {dict}
    if isinstance(annotation, type):
        return {annotation}
    return set()


def _coerce_param_value(schema: Any, key: str, raw_value: str) -> Any:
    """Coerce CLI --param string using Pydantic field types while preserving zero-padded codes."""
    field = schema.model_fields.get(key)
    if field is None:
        return raw_value

    expected = _annotation_types(field.annotation)
    stripped = raw_value.strip()

    if type(None) in expected and stripped == "null":
        return None

    if str in expected:
        if dict in expected and stripped.startswith("{"):
            try:
                parsed = json.loads(raw_value)
            except ValueError as exc:
                raise _CliDataError("invalid_data_query", f"参数 {key} 不是合法 JSON 对象") from exc
            if isinstance(parsed, dict):
                return parsed
        if list in expected and stripped.startswith("["):
            try:
                parsed = json.loads(raw_value)
            except ValueError as exc:
                raise _CliDataError("invalid_data_query", f"参数 {key} 不是合法 JSON 数组") from exc
            if isinstance(parsed, list):
                return parsed
        # Preserve string fields verbatim (e.g. code="000001", asset="000001.SH", aftime="0").
        return raw_value

    if bool in expected:
        lowered = stripped.lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False

    if list in expected and stripped.startswith("["):
        try:
            parsed = json.loads(raw_value)
        except ValueError as exc:
            raise _CliDataError("invalid_data_query", f"参数 {key} 不是合法 JSON 数组") from exc
        if not isinstance(parsed, list):
            raise _CliDataError("invalid_data_query", f"参数 {key} 必须是 JSON 数组")
        return parsed

    if dict in expected and stripped.startswith("{"):
        try:
            parsed = json.loads(raw_value)
        except ValueError as exc:
            raise _CliDataError("invalid_data_query", f"参数 {key} 不是合法 JSON 对象") from exc
        if not isinstance(parsed, dict):
            raise _CliDataError("invalid_data_query", f"参数 {key} 必须是 JSON 对象")
        return parsed

    if int in expected and re.fullmatch(r"[+-]?[0-9]+", stripped):
        return int(stripped)

    if float in expected:
        try:
            return float(stripped)
        except ValueError:
            pass

    if list in expected:
        return [item.strip() for item in raw_value.split(",") if item.strip()]

    return raw_value


def _parse_run_arguments(
    schema: Any,
    params_json: str | None,
    param_items: tuple[str, ...],
) -> dict[str, Any]:
    arguments: dict[str, Any] = {}
    if params_json is not None:
        try:
            parsed = json.loads(params_json)
        except ValueError as exc:
            raise _CliDataError("invalid_data_query", "--params 不是合法 JSON") from exc
        if not isinstance(parsed, dict):
            raise _CliDataError("invalid_data_query", "--params 必须是 JSON 对象")
        arguments.update(parsed)

    for item in param_items:
        if "=" not in item:
            raise _CliDataError("invalid_data_query", f"--param 格式非法，应为 key=value: {item}")
        key, raw_value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise _CliDataError("invalid_data_query", "--param 参数名不能为空")
        arguments[key] = _coerce_param_value(schema, key, raw_value)

    return arguments


# =============================================================================
# data 命令组
# =============================================================================


@click.group(name="data")
def data_group() -> None:
    """统一 DataHub CLI — 域目录、工具发现、Schema 说明、取数与本地就绪检查。

    \b
    常用命令:
      rwb data domains [--json]                   查看 DataHub 业务域目录
      rwb data tools [--domain ...] [--json]      按域或 4 态可用性筛选 工具
      rwb data describe <tool_name> [--json]      查看工具元信息与参数 Schema
      rwb data run <tool_name> [options]          进程内直接调用 DataHub 取数
      rwb data catalog [--data-home ...] [--json] 本地数据源与工具就绪摘要（只读）
    """


@data_group.command(name="domains")
@click.option("--json", "as_json", is_flag=True, help="以 JSON 格式输出")
def data_domains_command(as_json: bool) -> None:
    """列出 DataHub 业务域及所辖工具清单。"""
    try:
        with _json_output_guard(as_json):
            from app.research_web.datahub.task_contracts import business_directory

            directory = business_directory()
            domains_payload = [
                {
                    "id": dom["id"],
                    "name": dom["name"],
                    "description": dom["description"],
                    "status": dom["status"],
                    "tool_count": len(dom["tools"]),
                    "tools": [tool["name"] for tool in dom["tools"]],
                }
                for dom in directory["domains"]
            ]
            payload = {
                "ok": True,
                "format": directory["format"],
                "domain_count": len(domains_payload),
                "tool_count": sum(item["tool_count"] for item in domains_payload),
                "domains": domains_payload,
            }
        if as_json:
            _emit_json(payload)
            return
        click.echo(
            f"\nDataHub Domains ({payload['domain_count']} domains, {payload['tool_count']} tools)"
        )
        click.echo("=" * 72)
        for item in domains_payload:
            click.echo(
                f"  [{item['status']:19s}] {item['id']:16s} {item['name']} ({item['tool_count']} tools)"
            )
            click.echo(f"    {item['description']}")
        click.echo("=" * 72)
    except Exception as exc:  # noqa: BLE001
        _handle_error(exc, as_json=as_json)


@data_group.command(name="tools")
@click.option("--domain", "domain_id", default=None, help="按业务域 ID 过滤")
@click.option(
    "--status",
    default=None,
    help="按可用性状态过滤 (available|credential_required|qa_only|planned)",
)
@click.option("--json", "as_json", is_flag=True, help="以 JSON 格式输出")
def data_tools_command(domain_id: str | None, status: str | None, as_json: bool) -> None:
    """列出并筛选 规范 DataHub 业务工具（纯本地离线检查）。"""
    try:
        with _json_output_guard(as_json):
            from app.research_web.datahub.catalog import build_catalog
            from app.research_web.datahub.task_contracts import business_directory

            directory = business_directory()
            valid_domains = {dom["id"] for dom in directory["domains"]}
            if domain_id is not None and domain_id not in valid_domains:
                raise _CliDataError("invalid_domain", f"未知业务域: {domain_id}")
            if status is not None and status not in _VALID_AVAILABILITY_STATUSES:
                raise _CliDataError("invalid_status", f"未知可用性状态: {status}")

            static_catalog = build_catalog(environ={}, connection_statuses={})
            tools_payload: list[dict[str, Any]] = []
            for dom in directory["domains"]:
                if domain_id is not None and dom["id"] != domain_id:
                    continue
                for tool in dom["tools"]:
                    detail = _availability_detail(tool["name"], static_catalog=static_catalog)
                    if status is not None and detail["status"] != status:
                        continue
                    tools_payload.append(
                        {
                            "name": tool["name"],
                            "domain": dom["id"],
                            "domain_name": dom["name"],
                            "capability": tool["capability"],
                            "availability": detail["status"],
                            "badge_label": detail["badge_label"],
                            "supports_qa": detail["supports_qa"],
                            "implemented_sources": detail["implemented_sources"],
                            "public_sources": detail["public_sources"],
                            "credential_sources": detail["credential_sources"],
                            "description": tool["description"],
                        }
                    )
            payload = {
                "ok": True,
                "count": len(tools_payload),
                "filters": {"domain": domain_id, "status": status},
                "tools": tools_payload,
            }
        if as_json:
            _emit_json(payload)
            return
        click.echo(f"\nDataHub Tools ({payload['count']} matched)")
        click.echo("=" * 72)
        for item in tools_payload:
            click.echo(f"  [{item['availability']:19s}] {item['name']} ({item['domain']})")
            click.echo(f"    {item['description']}")
        click.echo("=" * 72)
    except Exception as exc:  # noqa: BLE001
        _handle_error(exc, as_json=as_json)


@data_group.command(name="describe")
@click.argument("tool_name")
@click.option("--json", "as_json", is_flag=True, help="以 JSON 格式输出")
def data_describe_command(tool_name: str, as_json: bool) -> None:
    """查看指定 DataHub 工具的域归属、来源就绪态与完整输入 Schema。"""
    try:
        with _json_output_guard(as_json):
            from app.research_web.datahub.domains import DOMAINS
            from app.research_web.datahub.task_contracts import TASKS, _schema_document

            if tool_name not in TASKS:
                raise _CliDataError("unknown_business_tool", f"未知 DataHub 业务工具: {tool_name}")

            task = TASKS[tool_name]
            dom = next(item for item in DOMAINS if item.id == task.domain)
            detail = _availability_detail(tool_name)
            schema_doc = _schema_document(task.schema)
            payload = {
                "ok": True,
                "name": tool_name,
                "domain": dom.id,
                "domain_name": dom.name,
                "domain_status": dom.status,
                "capability": task.capability,
                "availability": detail["status"],
                "badge_label": detail["badge_label"],
                "implemented_sources": detail["implemented_sources"],
                "public_sources": detail["public_sources"],
                "credential_sources": detail["credential_sources"],
                "supports_qa": detail["supports_qa"],
                "description": task.description,
                "parameters": schema_doc,
            }
        if as_json:
            _emit_json(payload)
            return
        click.echo(f"\nTool: {payload['name']}")
        click.echo("=" * 72)
        click.echo(f"  Domain:              {payload['domain']} ({payload['domain_name']})")
        click.echo(f"  Capability:          {payload['capability']}")
        click.echo(f"  Availability:        {payload['availability']} ({payload['badge_label']})")
        click.echo(f"  Supports QA:         {payload['supports_qa']}")
        click.echo(f"  Implemented sources: {', '.join(payload['implemented_sources']) or 'none'}")
        click.echo(f"  Public sources:      {', '.join(payload['public_sources']) or 'none'}")
        click.echo(f"  Credential sources:  {', '.join(payload['credential_sources']) or 'none'}")
        click.echo(f"  Description:         {payload['description']}")
        click.echo("  Parameters:")
        required = set(schema_doc.get("required") or [])
        for prop_name, prop_schema in (schema_doc.get("properties") or {}).items():
            req_tag = "required" if prop_name in required else "optional"
            desc = prop_schema.get("description", "")
            click.echo(f"    - {prop_name} ({req_tag}){': ' + desc if desc else ''}")
        click.echo("=" * 72)
    except Exception as exc:  # noqa: BLE001
        _handle_error(exc, as_json=as_json)


def _overseas_kline_trace(result: dict[str, Any]) -> dict[str, Any]:
    """Expose only broker decisions and safe execution codes from the same snapshot."""
    from app.research_web.datahub.reliability import TRANSIENT_CODES

    trace: dict[str, Any] = {}
    reasons = {
        "runtime_source_exhausted",
        "capability_not_integrated",
        "not_integrated",
        "blocked_config",
        "blocked_dependency",
        "disabled",
        "probe_unavailable",
        "data_not_equivalent",
        "price_units_unverified",
    }
    metadata = result.get("provider_metadata")
    execution = metadata.get("execution_attempts") if isinstance(metadata, dict) else None

    def collect(
        key: str,
        records: Any,
        *,
        field: str,
        codes: set[str] | frozenset[str],
        statuses: tuple[str, ...],
    ) -> None:
        if not isinstance(records, list):
            return
        attempts = []
        for record in records:
            if not isinstance(record, dict):
                continue
            source, status = record.get("source"), record.get("status")
            if (
                source not in ("ext_gjresearch", "global_indices", "openbb")
                or status not in statuses
            ):
                continue
            item = {"source": source, "status": status}
            code = record.get(field)
            if isinstance(code, str) and code in codes:
                item[field] = code
            attempts.append(item)
        if attempts:
            trace[key] = attempts

    collect(
        "attempted_sources",
        result.get("attempted_sources"),
        field="reason",
        codes=reasons,
        statuses=("selected", "skipped"),
    )
    collect(
        "execution_attempts",
        execution,
        field="failure_code",
        codes=TRANSIENT_CODES,
        statuses=("complete", "snapshot", "partial", "empty", "failed"),
    )
    span = result.get("actual_range")
    if isinstance(span, dict):
        start, end = span.get("start_date"), span.get("end_date")
        if (
            isinstance(start, str)
            and isinstance(end, str)
            and all(re.fullmatch(r"[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2}", d) for d in (start, end))
        ):
            try:
                if date.fromisoformat(start) <= date.fromisoformat(end):
                    trace["actual_range"] = {"start_date": start, "end_date": end}
            except ValueError:
                logger.warning("cli_kline_invalid_actual_range")
    return trace


@data_group.command(name="run")
@click.argument("tool_name")
@click.option("--params", "params_json", default=None, help="JSON 对象格式的查询参数")
@click.option(
    "--param",
    "param_items",
    multiple=True,
    help="单个参数 key=value（可重复，覆盖 --params）",
)
@click.option(
    "--source",
    default=None,
    help="DataHub 路由来源覆盖 ID（不影响 get_economic_series/query_external_dataset 等工具的业务 source 参数）",
)
@click.option("--refresh", is_flag=True, default=False, help="忽略缓存强制重新取数")
@click.option(
    "--limit",
    type=click.IntRange(1, 500),
    default=50,
    show_default=True,
    help="最多返回行数 (1-500)",
)
@click.option(
    "--data-home",
    type=click.Path(path_type=Path),
    default=None,
    help="Research Web 数据根目录",
)
@click.option("--json", "as_json", is_flag=True, help="以 JSON 格式输出")
def data_run_command(
    tool_name: str,
    params_json: str | None,
    param_items: tuple[str, ...],
    source: str | None,
    refresh: bool,
    limit: int,
    data_home: Path | None,
    as_json: bool,
) -> None:
    """进程内执行指定 DataHub 业务工具并返回有界结果行。"""
    try:
        with _json_output_guard(as_json):
            from app.research_web.datahub.task_contracts import TASKS
            from app.research_web.store import StoreError

            if tool_name not in TASKS:
                raise _CliDataError("unknown_business_tool", f"未知 DataHub 业务工具: {tool_name}")

            task = TASKS[tool_name]
            arguments = _parse_run_arguments(task.schema, params_json, param_items)

            availability = _availability_detail(tool_name)
            if availability["status"] == "planned":
                raise _CliDataError(
                    "data_capability_not_integrated",
                    f"工具 {tool_name} 尚处于规划待接入状态，暂不可调用",
                )

            overrides: dict[str, Any] = {}
            if source is not None:
                overrides["source"] = source
            if refresh:
                overrides["refresh"] = True

            hub = _build_datahub(data_home)
            result = asyncio.run(
                hub.query_system(
                    "cli",
                    tool_name,
                    arguments,
                    refresh=refresh,
                    overrides=overrides or None,
                )
            )

            dataset_id = result.get("dataset_id")
            rows: list[Any] = []
            total_rows = int(result.get("row_count") or 0)
            if isinstance(dataset_id, str) and dataset_id:
                try:
                    raw_rows = hub.snapshots.read("cli", dataset_id, "rows.json")
                    parsed_rows = json.loads(raw_rows)
                    if isinstance(parsed_rows, list):
                        total_rows = len(parsed_rows)
                        rows = parsed_rows[:limit]
                    else:
                        rows = list(result.get("sample") or [])[:limit]
                except (StoreError, ValueError, TypeError):
                    rows = list(result.get("sample") or [])[:limit]
            else:
                rows = list(result.get("sample") or [])[:limit]

            payload = {
                "ok": True,
                "tool": tool_name,
                "domain": task.domain,
                "capability": result.get("capability", task.capability),
                "dataset_id": dataset_id,
                "status": result.get("status"),
                "source": result.get("provider") or result.get("source"),
                "cache_hit": bool(result.get("cache_hit", False)),
                "data_success": bool(result.get("data_success", True)),
                "row_count": total_rows,
                "returned_count": len(rows),
                "pagination_complete": result.get("pagination_complete"),
                "provider_total": result.get("provider_total"),
                "pages_fetched": result.get("pages_fetched"),
                "limit": limit,
                "as_of": result.get("as_of"),
                "limitations": list(result.get("limitations") or []),
                "missing": list(result.get("missing") or []),
                "rows": rows,
            }
            trace = {}
            if tool_name == "get_stock_kline":
                from app.research_web.datahub.contracts import foreign_equity

                if foreign_equity(arguments.get("asset") or arguments.get("windcode") or ""):
                    trace = _overseas_kline_trace(result)
                    payload.update(trace)
        if as_json:
            _emit_json(payload)
            return
        click.echo(
            f"\n{payload['tool']} -> status={payload['status']} source={payload['source']} "
            f"rows={payload['returned_count']}/{payload['row_count']} "
            f"cache_hit={payload['cache_hit']}"
        )
        for key, value in trace.items():
            click.echo(f"  {key}={json.dumps(value, ensure_ascii=False)}")
        for row in payload["rows"][:10]:
            click.echo(f"  {json.dumps(row, ensure_ascii=False, default=str)}")
    except Exception as exc:  # noqa: BLE001
        _handle_error(exc, as_json=as_json)


@data_group.command(name="catalog")
@click.option(
    "--data-home",
    type=click.Path(path_type=Path),
    default=None,
    help="Research Web 数据根目录",
)
@click.option("--json", "as_json", is_flag=True, help="以 JSON 格式输出")
def data_catalog_command(data_home: Path | None, as_json: bool) -> None:
    """只读检查本地 DataHub 源配置、凭据就绪态与工具可用性摘要（不触发上游探针）。"""
    try:
        with _json_output_guard(as_json):
            from app.research_web.datahub.task_contracts import business_directory

            hub = _build_datahub(data_home)
            catalog = hub.catalog()
            directory = business_directory()

            tool_counts = {
                "available": 0,
                "credential_required": 0,
                "qa_only": 0,
                "planned": 0,
            }
            domains_summary = []
            for dom in directory["domains"]:
                tools = []
                for tool in dom["tools"]:
                    avail = tool["availability"]
                    tool_counts[avail] = tool_counts.get(avail, 0) + 1
                    tools.append(
                        {
                            "name": tool["name"],
                            "capability": tool["capability"],
                            "availability": avail,
                        }
                    )
                domains_summary.append(
                    {
                        "id": dom["id"],
                        "name": dom["name"],
                        "status": dom["status"],
                        "tool_count": len(tools),
                        "tools": tools,
                    }
                )

            sources_summary = [
                {
                    "id": src["id"],
                    "name": src["name"],
                    "family": src["family"],
                    "source_type": src["source_type"],
                    "auth_type": src["auth_type"],
                    "config_keys": list(src.get("config_keys") or []),
                    "dependencies": list(src.get("dependencies") or []),
                    "readiness": dict(src["readiness"]),
                }
                for src in catalog.get("sources", [])
            ]

            payload: dict[str, Any] = {
                "ok": True,
                "summary": {
                    **dict(catalog.get("summary") or {}),
                    "domains": len(domains_summary),
                    "tools": sum(item["tool_count"] for item in domains_summary),
                    "tool_availability": tool_counts,
                },
                "domains": domains_summary,
                "sources": sources_summary,
                "runtime_health": dict(catalog.get("runtime_health") or {}),
            }
        if as_json:
            _emit_json(payload)
            return
        summary = payload["summary"]
        click.echo("\nDataHub Local Catalog Summary")
        click.echo("=" * 72)
        click.echo(
            f"  Domains: {summary['domains']} | Tools: {summary['tools']} "
            f"(available={tool_counts['available']}, "
            f"credential_required={tool_counts['credential_required']}, "
            f"qa_only={tool_counts['qa_only']}, planned={tool_counts['planned']})"
        )
        click.echo(
            f"  Sources: {summary.get('sources', len(sources_summary))} | "
            f"Callable: {summary.get('callable_sources', 0)} | "
            f"Needs config: {summary.get('needs_configuration', 0)}"
        )
        click.echo("-" * 72)
        for src in sources_summary:
            readiness = src["readiness"]
            click.echo(
                f"  [{readiness.get('integration_state', 'unknown'):18s}] "
                f"{src['id']:22s} configured={readiness.get('configured')} "
                f"callable={readiness.get('callable')}"
            )
        click.echo("=" * 72)
    except Exception as exc:  # noqa: BLE001
        _handle_error(exc, as_json=as_json)
