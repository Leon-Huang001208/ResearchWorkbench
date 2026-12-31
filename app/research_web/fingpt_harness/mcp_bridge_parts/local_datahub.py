"""Local DataHub business tool validation, RSI telemetry, and execution for /mcp/harness."""

from __future__ import annotations

import time
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from ...datahub.contract_policy import (
    ContractViolationError,
    build_fallback_guidance,
    concise_tool_schema,
    prepare_business_tool_arguments,
    validate_business_tool_arguments,
)
from ...datahub.task_contracts import TASKS
from ...store import StoreError
from .constants import (
    _MACRO_TOOL_NAMES,
    _MARKET_ARG_KEYS,
    MCPToolError,
    _load_conditional_default_fields,
    _summarize_tool_title,
)
from .token_registry import TurnTokenRecord

log = get_logger(__name__)


def _validate_business_tool_args(
    tool_name: str,
    cleaned: dict[str, Any],
    *,
    call_id: str = "tool-exec",
) -> None:
    """Delegate business tool validation to contract_policy and wrap violations into MCPToolError."""
    try:
        validate_business_tool_arguments(tool_name, cleaned, call_id=call_id)
    except ContractViolationError as exc:
        raise MCPToolError(
            exc.message,
            "invalid_tool_arguments",
            400,
            details=exc.to_details(),
        ) from exc


def _detect_market_hint(tool_name: str, arguments: dict[str, Any]) -> str:
    """Best-effort market hint (CN/HK/US/MACRO/UNKNOWN) from tool name and raw arguments."""
    explicit_market = str(arguments.get("market") or "").strip().upper()
    if explicit_market in {"CN", "HK", "US", "MACRO"}:
        return explicit_market
    candidates: list[str] = []
    for key in _MARKET_ARG_KEYS:
        val = arguments.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())
        elif isinstance(val, list):
            candidates.extend(
                str(item).strip() for item in val if isinstance(item, str) and item.strip()
            )
    for raw in candidates:
        upper = raw.upper()
        if upper.endswith(".HK"):
            return "HK"
        if upper.endswith(".US"):
            return "US"
        if upper.endswith((".SH", ".SZ", ".BJ")):
            return "CN"
        if len(upper) == 6 and upper.isdigit():
            return "CN"
    if tool_name in _MACRO_TOOL_NAMES or tool_name.startswith(("get_economic_", "get_macro_")):
        return "MACRO"
    return "UNKNOWN"


def _record_rsi_telemetry(
    research: Any,
    *,
    tool_name: str,
    outcome: str,
    error_code: str = "",
    missing_fields: list[str] | tuple[str, ...] = (),
    unknown_fields: list[str] | tuple[str, ...] = (),
    invalid_fields: list[str] | tuple[str, ...] = (),
    adjustments: list[str] | tuple[str, ...] = (),
    arg_keys: list[str] | tuple[str, ...] = (),
    sample_args: dict[str, Any] | None = None,
    provider: str = "",
    market_hint: str = "UNKNOWN",
    client_hint: str = "FinGPT",
    latency_ms: int = 0,
    trigger_auto_evaluate: bool = False,
) -> None:
    """Record tool invocation friction telemetry to DataHubRSIService (best-effort, never raises)."""
    rsi = getattr(research, "datahub_rsi", None)
    if rsi is None:
        return
    record_fn = getattr(rsi, "record_invocation", None)
    if not callable(record_fn):
        return
    try:
        record_fn(
            tool_name=tool_name,
            outcome=outcome,
            error_code=error_code,
            missing_fields=tuple(missing_fields),
            unknown_fields=tuple(unknown_fields),
            invalid_fields=tuple(invalid_fields),
            adjustments=tuple(adjustments),
            arg_keys=tuple(arg_keys),
            sample_args=sample_args or {},
            provider=provider,
            market_hint=market_hint,
            client_hint=client_hint,
            latency_ms=max(0, int(latency_ms)),
        )
        if trigger_auto_evaluate:
            auto_fn = getattr(rsi, "maybe_auto_evaluate", None)
            if callable(auto_fn):
                auto_fn(tool_name)
    except Exception as exc:  # noqa: BLE001 - RSI telemetry must never impact tool execution
        log.debug(
            "fingpt_local_mcp_rsi_telemetry_failed",
            tool_name=tool_name,
            error_type=type(exc).__name__,
        )


async def _execute_local_datahub_tool(
    research: Any,
    record: TurnTokenRecord,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    datahub = getattr(research, "datahub", None)
    if datahub is None:
        raise StoreError("DataHub 服务未就绪", "datahub_unavailable", 503)

    started_mono = time.monotonic()
    raw_args = dict(arguments)
    raw_arg_keys = sorted(str(k) for k in raw_args)
    market_hint = _detect_market_hint(tool_name, raw_args)
    client_hint = str(getattr(record, "harness_id", None) or "FinGPT")

    cleaned = dict(arguments)
    conditional_field = _load_conditional_default_fields().get(tool_name)
    if conditional_field is not None and cleaned.get(conditional_field) is None:
        cleaned.pop(conditional_field, None)
    task_spec = TASKS[tool_name]
    if (
        record.as_of
        and "as_of" not in cleaned
        and "as_of" in getattr(task_spec.schema, "model_fields", {})
    ):
        cleaned["as_of"] = record.as_of

    call_id = f"mcp-{record.turn_id[:16]}-{uuid4().hex[:8]}"
    cleaned, _adjustments = prepare_business_tool_arguments(tool_name, cleaned, as_of=record.as_of)
    try:
        _validate_business_tool_args(tool_name, cleaned, call_id=call_id)
    except MCPToolError as exc:
        cause = exc.__cause__
        if isinstance(cause, ContractViolationError):
            err_code = cause.code
            missing_fields = list(cause.missing_fields)
            unknown_fields = list(cause.unknown_fields)
            invalid_fields = [
                (
                    f"{item.get('field', '')}:{item.get('type', '')}"
                    if isinstance(item, dict)
                    else str(item)
                )
                for item in cause.invalid_fields
            ]
        else:
            err_code = exc.code
            missing_fields = []
            unknown_fields = []
            invalid_fields = []
        _record_rsi_telemetry(
            research,
            tool_name=tool_name,
            outcome="contract_violation",
            error_code=err_code,
            missing_fields=missing_fields,
            unknown_fields=unknown_fields,
            invalid_fields=invalid_fields,
            adjustments=_adjustments,
            arg_keys=raw_arg_keys,
            sample_args=raw_args,
            market_hint=market_hint,
            client_hint=client_hint,
            latency_ms=int((time.monotonic() - started_mono) * 1000),
            trigger_auto_evaluate=True,
        )
        raise

    try:
        outcome = await datahub.execute_tool(record.session_id, call_id, tool_name, cleaned)
    except StoreError as exc:
        _record_rsi_telemetry(
            research,
            tool_name=tool_name,
            outcome="runtime_error",
            error_code=exc.code,
            adjustments=_adjustments,
            arg_keys=raw_arg_keys,
            sample_args=raw_args,
            market_hint=market_hint,
            client_hint=client_hint,
            latency_ms=int((time.monotonic() - started_mono) * 1000),
            trigger_auto_evaluate=True,
        )
        fallback = build_fallback_guidance(exc.code, str(exc), tool_name)
        details: dict[str, Any] = {"tool_name": tool_name}
        msg = str(exc)
        if exc.code == "invalid_data_query":
            details["schema"] = concise_tool_schema(tool_name)
        if fallback:
            details["fallback_guidance"] = fallback
            if fallback not in msg:
                msg = f"{msg}。{fallback}"
        raise MCPToolError(msg, exc.code, exc.status, details=details) from exc

    if not isinstance(outcome, dict):
        outcome = {"result": outcome}

    err_code = str(outcome.get("error_code") or outcome.get("failure_code") or "")
    err_msg = str(outcome.get("error") or outcome.get("message") or "")
    fallback_note = build_fallback_guidance(err_code, err_msg, tool_name)

    dataset_id = str(outcome.get("dataset_id") or "")
    rows_preview: list[dict[str, Any]] = []
    if dataset_id and callable(getattr(datahub, "rows", None)):
        try:
            page = datahub.rows(record.session_id, dataset_id, 0, 20)
            if isinstance(page, dict) and isinstance(page.get("items"), list):
                rows_preview = [r for r in page["items"] if isinstance(r, dict)]
        except (StoreError, OSError, ValueError):
            rows_preview = []
    if not rows_preview and isinstance(outcome.get("sample"), list):
        rows_preview = [r for r in outcome["sample"] if isinstance(r, dict)]

    columns = list(outcome.get("columns") or [])
    if not columns and rows_preview:
        columns = list(rows_preview[0].keys())

    row_count = int(outcome.get("row_count") or len(rows_preview))
    result_payload: dict[str, Any] = {
        **outcome,
        "tool_name": tool_name,
        "title": _summarize_tool_title(tool_name, cleaned),
        "columns": columns,
        "rows": rows_preview,
        "row_count": row_count,
    }
    status_low = str(outcome.get("status") or "").lower()
    is_failed = (
        outcome.get("data_success") is False
        or status_low in {"failed", "error", "quiet_hours"}
        or bool(err_code)
    )
    if fallback_note and is_failed:
        result_payload["fallback_guidance"] = fallback_note

    provider_name = str(outcome.get("provider") or outcome.get("source") or "")
    latency_ms = int((time.monotonic() - started_mono) * 1000)
    if is_failed:
        _record_rsi_telemetry(
            research,
            tool_name=tool_name,
            outcome="runtime_error",
            error_code=err_code or status_low or "runtime_error",
            adjustments=_adjustments,
            arg_keys=raw_arg_keys,
            sample_args=raw_args,
            provider=provider_name,
            market_hint=market_hint,
            client_hint=client_hint,
            latency_ms=latency_ms,
            trigger_auto_evaluate=True,
        )
    elif row_count == 0:
        _record_rsi_telemetry(
            research,
            tool_name=tool_name,
            outcome="empty_result",
            adjustments=_adjustments,
            arg_keys=raw_arg_keys,
            sample_args=raw_args,
            provider=provider_name,
            market_hint=market_hint,
            client_hint=client_hint,
            latency_ms=latency_ms,
            trigger_auto_evaluate=True,
        )
    elif _adjustments:
        _record_rsi_telemetry(
            research,
            tool_name=tool_name,
            outcome="normalized_ok",
            adjustments=_adjustments,
            arg_keys=raw_arg_keys,
            sample_args=raw_args,
            provider=provider_name,
            market_hint=market_hint,
            client_hint=client_hint,
            latency_ms=latency_ms,
        )
    else:
        _record_rsi_telemetry(
            research,
            tool_name=tool_name,
            outcome="ok",
            arg_keys=raw_arg_keys,
            sample_args=raw_args,
            provider=provider_name,
            market_hint=market_hint,
            client_hint=client_hint,
            latency_ms=latency_ms,
        )
    return result_payload
