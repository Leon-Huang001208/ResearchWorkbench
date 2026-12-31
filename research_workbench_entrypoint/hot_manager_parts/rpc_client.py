"""Authenticated loopback RPC client for the Native Hot worker."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import socket
import time
from uuid import uuid4

from ..hot import HotError

KNOWN_RPC_ERROR_CODES: tuple[str, ...] = (
    "hot_periodic_config_invalid",
    "hot_periodic_due_invalid",
    "hot_periodic_request_invalid",
    "hot_periodic_enable_required",
    "hot_periodic_control_denied",
    "hot_periodic_request_conflict",
    "hot_periodic_version_conflict",
    "hot_periodic_channel_invalid",
    "hot_periodic_limit",
    "hot_periodic_save_failed",
    "hot_periodic_read_failed",
    "hot_periodic_schedule_failed",
    "hot_periodic_run_invalid",
    "hot_periodic_plan_changed",
    "hot_periodic_brief_failed",
    "hot_follow_request_invalid",
    "hot_follow_control_denied",
    "hot_follow_version_conflict",
    "hot_follow_target_conflict",
    "hot_follow_target_invalid",
    "hot_follow_request_conflict",
    "hot_follow_limit",
    "hot_follow_read_failed",
    "hot_follow_save_failed",
    "hot_source_config_invalid",
    "hot_source_request_invalid",
    "hot_source_revision_conflict",
    "hot_source_request_conflict",
    "hot_source_unknown",
    "hot_source_catalog_permission_missing",
    "hot_owner_stale",
    "hot_rpc_denied",
    "hot_channel_request_invalid",
    "hot_channel_request_conflict",
    "hot_channel_revision_conflict",
    "hot_channel_control_denied",
    "hot_channel_invalid",
    "hot_channel_rule_invalid",
    "hot_channel_source_unknown",
    "hot_channel_unknown",
    "hot_event_identity_invalid",
    "hot_event_revision_invalid",
    "hot_event_revision_conflict",
    "hot_event_unknown",
    "hot_event_correction_invalid",
    "hot_event_request_conflict",
    "hot_event_control_denied",
    "hot_event_text_invalid",
    "hot_event_time_invalid",
    "hot_event_time_evidence_invalid",
    "hot_event_split_invalid",
    "hot_event_merge_invalid",
    "hot_event_reassign_invalid",
    "hot_event_manual_conflict",
    "hot_event_link_cycle",
    "hot_event_link_depth",
    "hot_event_graph_limit",
    "hot_event_alias_requires_canonical",
    "hot_projection_params_invalid",
    "hot_projection_cutoff_invalid",
    "hot_projection_cutoff_required",
    "hot_projection_sort_invalid",
    "hot_projection_channel_invalid",
    "hot_projection_channel_unknown",
    "hot_projection_event_invalid",
    "hot_projection_event_unknown",
    "hot_brief_identity_invalid",
    "hot_brief_params_invalid",
    "hot_brief_limit",
    "hot_brief_persist_limit",
    "hot_brief_window_invalid",
    "hot_brief_timezone_invalid",
    "hot_brief_unknown",
    "hot_brief_channel_unknown",
    "hot_brief_selection_invalid",
    "hot_brief_selection_alias_duplicate",
    "hot_brief_selection_outside_window",
    "hot_brief_evidence_missing",
    "hot_brief_integrity_invalid",
    "hot_brief_request_conflict",
    "hot_brief_version_conflict",
    "hot_brief_control_denied",
    "hot_brief_cutoff_required",
    "hot_brief_cutoff_invalid",
    "hot_brief_cancelled",
    "hot_research_selection_invalid",
    "hot_research_offset_invalid",
    "hot_research_evidence_invalid",
    "hot_research_evidence_conflict",
    "hot_research_evidence_changed",
    "hot_research_evidence_limit",
    "hot_research_material_not_selected",
    "hot_research_original_integrity_invalid",
    "hot_research_instance_invalid",
    "hot_research_manifest_limit",
    "hot_research_manifest_changed",
    "hot_research_cancelled",
    "hot_research_object_invalid",
    "hot_research_object_not_selected",
    "hot_research_evidence_failed",
    "hot_research_original_failed",
    "hot_research_run_invalid",
    "hot_research_run_unknown",
    "hot_research_run_failed",
    "hot_research_control_denied",
    "hot_research_request_conflict",
    "hot_research_revision_conflict",
    "hot_research_transition_invalid",
    "hot_research_mapping_conflict",
    "hot_research_snapshot_required",
    "hot_research_delivery_required",
    "hot_research_input_integrity_invalid",
)

MODEL_RPC_ERROR_CODES: frozenset[str] = frozenset(
    {
        "hot_research_model_invalid",
        "hot_research_control_denied",
        "hot_research_session_invalid",
        "hot_research_request_conflict",
        "hot_research_model_attempt_changed",
        "hot_research_execution_not_active",
        "hot_research_model_denied",
        "hot_research_model_failed",
        "hot_research_model_binding_denied",
        "hot_research_receipt_invalid",
        "hot_pricing_invalid",
        "hot_model_budget_invalid",
        "hot_model_spec_invalid",
        "hot_model_scope_invalid",
        "hot_model_ticket_invalid",
        "hot_model_authorization_missing",
        "hot_model_budget_exhausted",
        "hot_model_daily_budget_exhausted",
        "hot_model_dispatch_denied",
        "hot_model_attempt_state_conflict",
        "hot_model_cancel_denied",
        "hot_model_receipt_invalid",
        "hot_model_ticket_denied",
        "hot_model_receipt_conflict",
    }
)


def rpc(
    port: int,
    owner: dict,
    key: str,
    operation: str,
    params: dict | None = None,
    request_id: str | None = None,
) -> dict | list:
    request_id = request_id or str(uuid4())
    body = {
        "protocol": "rwb-hot/v1",
        "id": request_id,
        **owner,
        "op": operation,
        "params": params or {},
        "sentAt": int(time.time() * 1000),
    }
    try:
        data = (
            base64.urlsafe_b64encode(
                json.dumps(
                    body, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ).encode()
            )
            .decode()
            .rstrip("=")
        )
    except (ValueError, TypeError):
        raise HotError("hot_rpc_request_invalid") from None
    proof = hmac.new(key.encode(), data.encode(), hashlib.sha256).hexdigest()
    payload = json.dumps({"data": data, "proof": proof}).encode() + b"\n"
    if len(payload) > (2097152 if operation == "research.model.receipt" else 65536):
        raise HotError("hot_rpc_request_limit")
    try:
        deadline = time.monotonic() + 5
        with socket.create_connection(("127.0.0.1", port), timeout=5) as peer:
            peer.sendall(payload)
            received = b""
            while b"\n" not in received:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise HotError("hot_rpc_timeout")
                peer.settimeout(remaining)
                chunk = peer.recv(65536)
                if not chunk or len(received) + len(chunk) > (
                    2097152 if operation == "research.model.reserve" else 1048576
                ):
                    raise HotError("hot_rpc_incomplete")
                received += chunk
        frame = json.loads(received.split(b"\n")[0])
        if (
            not isinstance(frame, dict)
            or not isinstance(frame.get("data"), str)
            or not isinstance(frame.get("proof"), str)
        ):
            raise HotError("hot_rpc_response_untrusted")
        expected = hmac.new(key.encode(), frame["data"].encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, frame["proof"]):
            raise HotError("hot_rpc_response_untrusted")
        result = json.loads(
            base64.urlsafe_b64decode(frame["data"] + "=" * (-len(frame["data"]) % 4))
        )
        if not isinstance(result, dict) or type(result.get("ok")) is not bool:
            raise HotError("hot_rpc_response_untrusted")
        if result.get("id") != request_id or result.get("protocol") != "rwb-hot/v1":
            raise HotError("hot_rpc_response_untrusted")
        if not result.get("ok"):
            code = result.get("code")
            raise HotError(
                code
                if code in KNOWN_RPC_ERROR_CODES
                or operation.startswith("research.model.")
                and code in MODEL_RPC_ERROR_CODES
                else "hot_rpc_unavailable"
            )
        return result["result"]
    except HotError:
        raise
    except (OSError, ValueError, KeyError, TypeError):
        raise HotError("hot_rpc_unavailable") from None
