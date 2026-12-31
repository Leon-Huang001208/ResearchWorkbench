"""Bidirectional report <-> method lineage and revision/invalidation impact propagation.

Covers Q20–Q22, Q68, Q348–Q352, Q521–Q528:
- Bidirectional links between `knowledge_reports` and `knowledge_methods`
- Explicit 7 relation types: `origin`, `secondary_cite`, `equivalent_reuse`, `variant`,
  `cross_market_migration`, `independent_verification`, `counter_evidence`
- Strict Q21 rule: `equivalent_reuse` NEVER inherits validity or approval status
  (`validity_inherited: False` enforced unconditionally)
- Strict Q22/Q521–Q522 revision & invalidation propagation: BFS with cycle guard flags
  all direct and indirect downstream dependencies as `needs_revalidation` while preserving
  immutable pre-event historical snapshots and leaving unaffected independent branches intact.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from collections import deque
from typing import Any

from .intake_pipeline import open_db, store_write_lock, utc_now_iso, validate_owner

log = logging.getLogger(__name__)

NODE_TYPES: tuple[str, ...] = ("report", "method")

METHOD_TYPES: tuple[str, ...] = (
    "factor",
    "strategy",
    "valuation",
    "macro_model",
    "risk_rule",
    "signal",
)

METHOD_VALIDITY_STATUSES: tuple[str, ...] = (
    "unverified",
    "reproduced",
    "approved",
    "needs_revalidation",
    "invalidated",
    "deprecated",
)

METHOD_APPROVAL_STATUSES: tuple[str, ...] = (
    "pending",
    "approved",
    "rejected",
    "revoked",
)

LINEAGE_RELATION_TYPES: tuple[str, ...] = (
    "origin",
    "secondary_cite",
    "equivalent_reuse",
    "variant",
    "cross_market_migration",
    "independent_verification",
    "counter_evidence",
)

# Relations along which an upstream revision or invalidation propagates downstream impact.
_IMPACT_PROPAGATION_RELATIONS = frozenset(
    {
        "origin",
        "secondary_cite",
        "equivalent_reuse",
        "variant",
        "cross_market_migration",
    }
)

REVISION_SEVERITIES: tuple[str, ...] = ("minor", "major", "critical", "invalidation")


def _serialize_method(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "method_id": str(row["method_id"]),
        "owner": str(row["owner"]),
        "name": str(row["name"]),
        "method_type": str(row["method_type"]),
        "summary": str(row["summary"]),
        "formula": str(row["formula"]),
        "parameters": json.loads(row["parameters_json"] or "{}"),
        "validity_status": str(row["validity_status"]),
        "approval_status": str(row["approval_status"]),
        "source_report_id": row["source_report_id"],
        "evidence_level": str(row["evidence_level"]),
        "revalidation_reason": str(row["revalidation_reason"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _serialize_link(row: sqlite3.Row) -> dict[str, Any]:
    relation_type = str(row["relation_type"])
    # Defense-in-depth: equivalent_reuse always surfaces validity_inherited=False.
    validity_inherited = (
        False if relation_type == "equivalent_reuse" else bool(row["validity_inherited"])
    )
    return {
        "link_id": str(row["link_id"]),
        "owner": str(row["owner"]),
        "source_node_id": str(row["source_node_id"]),
        "source_node_type": str(row["source_node_type"]),
        "target_node_id": str(row["target_node_id"]),
        "target_node_type": str(row["target_node_type"]),
        "relation_type": relation_type,
        "validity_inherited": validity_inherited,
        "evidence_anchor": str(row["evidence_anchor"]),
        "note": str(row["note"]),
        "created_at": str(row["created_at"]),
    }


def _resolve_node_in_conn(
    conn: sqlite3.Connection, *, owner: str, node_id: str, expected_type: str | None = None
) -> tuple[str, dict[str, Any]]:
    clean_id = str(node_id or "").strip()
    if expected_type in (None, "report"):
        rpt = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (owner, clean_id),
        ).fetchone()
        if rpt is not None:
            return "report", {
                "node_id": str(rpt["report_id"]),
                "node_type": "report",
                "title": str(rpt["title"]),
                "category": str(rpt["category"]),
                "tier": str(rpt["tier"]),
                "status": str(rpt["status"]),
                "full_text_available": bool(rpt["full_text_available"]),
                "revalidation_reason": str(rpt["revalidation_reason"]),
                "updated_at": str(rpt["updated_at"]),
            }
    if expected_type in (None, "method"):
        mth = conn.execute(
            "SELECT * FROM knowledge_methods WHERE owner = ? AND method_id = ?",
            (owner, clean_id),
        ).fetchone()
        if mth is not None:
            return "method", {
                "node_id": str(mth["method_id"]),
                "node_type": "method",
                "name": str(mth["name"]),
                "method_type": str(mth["method_type"]),
                "formula": str(mth["formula"]),
                "validity_status": str(mth["validity_status"]),
                "approval_status": str(mth["approval_status"]),
                "revalidation_reason": str(mth["revalidation_reason"]),
                "updated_at": str(mth["updated_at"]),
            }
    raise KeyError(f"未找到知识节点: {clean_id}")


def register_method(
    store: Any,
    *,
    owner: str,
    name: str,
    method_type: str = "factor",
    summary: str = "",
    formula: str = "",
    parameters: dict[str, Any] | None = None,
    source_report_id: str | None = None,
    validity_status: str = "unverified",
    approval_status: str = "pending",
    evidence_level: str = "statistical",
) -> dict[str, Any]:
    """Register a method node inside the tenant's method library."""
    clean_owner = validate_owner(owner)
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("方法名称不能为空")
    clean_type = str(method_type or "factor").strip()
    if clean_type not in METHOD_TYPES:
        raise ValueError(f"不支持的方法类型 {clean_type!r}，可选: {', '.join(METHOD_TYPES)}")
    clean_validity = str(validity_status or "unverified").strip()
    if clean_validity not in METHOD_VALIDITY_STATUSES:
        raise ValueError(f"不支持的有效性状态: {clean_validity}")
    clean_approval = str(approval_status or "pending").strip()
    if clean_approval not in METHOD_APPROVAL_STATUSES:
        raise ValueError(f"不支持的审批状态: {clean_approval}")

    clean_source_rpt = (
        source_report_id.strip()
        if isinstance(source_report_id, str) and source_report_id.strip()
        else None
    )
    params_obj = dict(parameters) if isinstance(parameters, dict) else {}

    with store_write_lock(store), open_db(store) as conn:
        if clean_source_rpt is not None:
            _resolve_node_in_conn(
                conn, owner=clean_owner, node_id=clean_source_rpt, expected_type="report"
            )

        now = utc_now_iso()
        method_id = f"mth_{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO knowledge_methods (
                method_id, owner, name, method_type, summary, formula,
                parameters_json, validity_status, approval_status,
                source_report_id, evidence_level, revalidation_reason,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)
            """,
            (
                method_id,
                clean_owner,
                clean_name,
                clean_type,
                str(summary or "").strip(),
                str(formula or "").strip(),
                json.dumps(params_obj, ensure_ascii=False),
                clean_validity,
                clean_approval,
                clean_source_rpt,
                str(evidence_level or "statistical").strip(),
                now,
                now,
            ),
        )
        saved = conn.execute(
            "SELECT * FROM knowledge_methods WHERE owner = ? AND method_id = ?",
            (clean_owner, method_id),
        ).fetchone()
        assert saved is not None
        log.info(
            "rsi_knowledge_method_registered owner=%s method_id=%s type=%s",
            clean_owner,
            method_id,
            clean_type,
        )
        return _serialize_method(saved)


def get_method(store: Any, *, owner: str, method_id: str) -> dict[str, Any]:
    clean_owner = validate_owner(owner)
    with open_db(store) as conn:
        row = conn.execute(
            "SELECT * FROM knowledge_methods WHERE owner = ? AND method_id = ?",
            (clean_owner, method_id.strip()),
        ).fetchone()
        if row is None:
            raise KeyError(f"未找到方法节点: {method_id}")
        return _serialize_method(row)


def list_methods(
    store: Any,
    *,
    owner: str,
    validity_status: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    clean_owner = validate_owner(owner)
    safe_limit = max(1, min(int(limit), 500))
    clauses = ["owner = ?"]
    params: list[Any] = [clean_owner]
    if validity_status:
        if validity_status not in METHOD_VALIDITY_STATUSES:
            raise ValueError(f"不支持的有效性状态: {validity_status}")
        clauses.append("validity_status = ?")
        params.append(validity_status)
    where_sql = " AND ".join(clauses)
    with open_db(store) as conn:
        rows = conn.execute(
            f"SELECT * FROM knowledge_methods WHERE {where_sql} ORDER BY updated_at DESC LIMIT ?",
            (*params, safe_limit),
        ).fetchall()
    return {"items": [_serialize_method(row) for row in rows]}


def create_lineage_link(
    store: Any,
    *,
    owner: str,
    source_node_id: str,
    target_node_id: str,
    relation_type: str,
    source_node_type: str | None = None,
    target_node_type: str | None = None,
    evidence_anchor: str = "",
    note: str = "",
    validity_inherited: bool = False,
) -> dict[str, Any]:
    """Create a bidirectional lineage edge between reports and/or methods.

    Q21 hard invariant: `equivalent_reuse` NEVER inherits validity or approval status
    from the source node (`validity_inherited` is forced to `False`).
    """
    clean_owner = validate_owner(owner)
    clean_relation = str(relation_type or "").strip()
    if clean_relation not in LINEAGE_RELATION_TYPES:
        raise ValueError(
            f"不支持的谱系关系 {clean_relation!r}，可选: {', '.join(LINEAGE_RELATION_TYPES)}"
        )
    clean_src = str(source_node_id or "").strip()
    clean_tgt = str(target_node_id or "").strip()
    if not clean_src or not clean_tgt:
        raise ValueError("source_node_id 与 target_node_id 不能为空")
    if clean_src == clean_tgt:
        raise ValueError("禁止节点自环引用")

    # Enforce Q21: equivalent_reuse NEVER inherits validity/approval.
    inheritance_blocked = False
    if clean_relation == "equivalent_reuse":
        if validity_inherited:
            inheritance_blocked = True
        effective_inherited = False
    else:
        effective_inherited = False

    with store_write_lock(store), open_db(store) as conn:
        resolved_src_type, _ = _resolve_node_in_conn(
            conn, owner=clean_owner, node_id=clean_src, expected_type=source_node_type
        )
        resolved_tgt_type, _ = _resolve_node_in_conn(
            conn, owner=clean_owner, node_id=clean_tgt, expected_type=target_node_type
        )

        now = utc_now_iso()
        link_id = f"lnk_{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO knowledge_lineage_links (
                link_id, owner, source_node_id, source_node_type,
                target_node_id, target_node_type, relation_type,
                validity_inherited, evidence_anchor, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                link_id,
                clean_owner,
                clean_src,
                resolved_src_type,
                clean_tgt,
                resolved_tgt_type,
                clean_relation,
                1 if effective_inherited else 0,
                str(evidence_anchor or "").strip(),
                str(note or "").strip(),
                now,
            ),
        )
        saved = conn.execute(
            "SELECT * FROM knowledge_lineage_links WHERE owner = ? AND link_id = ?",
            (clean_owner, link_id),
        ).fetchone()
        assert saved is not None
        result = _serialize_link(saved)
        result["validity_inheritance_blocked"] = inheritance_blocked
        log.info(
            "rsi_knowledge_lineage_linked owner=%s link_id=%s src=%s tgt=%s rel=%s inherited=%s",
            clean_owner,
            link_id,
            clean_src,
            clean_tgt,
            clean_relation,
            effective_inherited,
        )
        return result


def get_lineage(store: Any, *, owner: str, node_id: str) -> dict[str, Any]:
    """Return bidirectional upstream/downstream lineage and revision history for a node."""
    clean_owner = validate_owner(owner)
    clean_id = str(node_id or "").strip()

    with open_db(store) as conn:
        node_type, node_info = _resolve_node_in_conn(conn, owner=clean_owner, node_id=clean_id)
        in_rows = conn.execute(
            """
            SELECT * FROM knowledge_lineage_links
            WHERE owner = ? AND target_node_id = ?
            ORDER BY created_at ASC
            """,
            (clean_owner, clean_id),
        ).fetchall()
        out_rows = conn.execute(
            """
            SELECT * FROM knowledge_lineage_links
            WHERE owner = ? AND source_node_id = ?
            ORDER BY created_at ASC
            """,
            (clean_owner, clean_id),
        ).fetchall()

        upstream: list[dict[str, Any]] = []
        for row in in_rows:
            link = _serialize_link(row)
            try:
                _, peer = _resolve_node_in_conn(
                    conn,
                    owner=clean_owner,
                    node_id=link["source_node_id"],
                    expected_type=link["source_node_type"],
                )
            except KeyError:
                peer = {"node_id": link["source_node_id"], "node_type": link["source_node_type"]}
            upstream.append({"link": link, "node": peer})

        downstream: list[dict[str, Any]] = []
        for row in out_rows:
            link = _serialize_link(row)
            try:
                _, peer = _resolve_node_in_conn(
                    conn,
                    owner=clean_owner,
                    node_id=link["target_node_id"],
                    expected_type=link["target_node_type"],
                )
            except KeyError:
                peer = {"node_id": link["target_node_id"], "node_type": link["target_node_type"]}
            downstream.append({"link": link, "node": peer})

        ev_rows = conn.execute(
            """
            SELECT * FROM knowledge_revision_events
            WHERE owner = ?
            ORDER BY created_at DESC LIMIT 50
            """,
            (clean_owner,),
        ).fetchall()
        revision_events: list[dict[str, Any]] = []
        for ev in ev_rows:
            affected_ids = json.loads(ev["affected_node_ids_json"] or "[]")
            if str(ev["trigger_node_id"]) == clean_id or clean_id in affected_ids:
                revision_events.append(
                    {
                        "event_id": str(ev["event_id"]),
                        "trigger_node_id": str(ev["trigger_node_id"]),
                        "trigger_node_type": str(ev["trigger_node_type"]),
                        "reason": str(ev["reason"]),
                        "severity": str(ev["severity"]),
                        "affected_node_ids": affected_ids,
                        "traversal_paths": json.loads(ev["traversal_paths_json"] or "[]"),
                        "historical_snapshot": json.loads(ev["historical_snapshot_json"] or "{}"),
                        "created_at": str(ev["created_at"]),
                    }
                )

    linked_reports = [
        item["node"]
        for item in (*upstream, *downstream)
        if item["node"].get("node_type") == "report"
    ]
    linked_methods = [
        item["node"]
        for item in (*upstream, *downstream)
        if item["node"].get("node_type") == "method"
    ]

    return {
        "node_id": clean_id,
        "node_type": node_type,
        "node": node_info,
        "upstream": upstream,
        "downstream": downstream,
        "linked_reports": linked_reports,
        "linked_methods": linked_methods,
        "revision_events": revision_events,
    }


def record_revision_or_invalidation(
    store: Any,
    *,
    owner: str,
    node_id: str,
    reason: str,
    severity: str = "major",
) -> dict[str, Any]:
    """Propagate revision/invalidation impact downstream via BFS with cycle guard.

    Preserves full pre-event historical snapshots of trigger & affected nodes, marks
    all direct and indirect downstream dependencies as `needs_revalidation`, and leaves
    unaffected independent branches untouched (Q22, Q521–Q522).
    """
    clean_owner = validate_owner(owner)
    clean_id = str(node_id or "").strip()
    clean_reason = str(reason or "").strip()
    if not clean_reason:
        raise ValueError("修订或失效原因 reason 不能为空")
    clean_severity = str(severity or "major").strip()
    if clean_severity not in REVISION_SEVERITIES:
        raise ValueError(
            f"不支持的严重级别 {clean_severity!r}，可选: {', '.join(REVISION_SEVERITIES)}"
        )

    with store_write_lock(store), open_db(store) as conn:
        trigger_type, trigger_snapshot = _resolve_node_in_conn(
            conn, owner=clean_owner, node_id=clean_id
        )

        # Load adjacency list for this owner's impact-bearing links.
        link_rows = conn.execute(
            "SELECT * FROM knowledge_lineage_links WHERE owner = ? ORDER BY created_at ASC",
            (clean_owner,),
        ).fetchall()
        adj: dict[str, list[dict[str, Any]]] = {}
        for row in link_rows:
            link = _serialize_link(row)
            if link["relation_type"] in _IMPACT_PROPAGATION_RELATIONS:
                adj.setdefault(link["source_node_id"], []).append(link)

        visited: set[str] = {clean_id}
        queue: deque[tuple[str, list[str], list[str]]] = deque([(clean_id, [clean_id], [])])
        affected_order: list[str] = []
        affected_snapshots: dict[str, dict[str, Any]] = {}
        traversal_paths: list[dict[str, Any]] = []
        cycles_detected: list[list[str]] = []

        while queue:
            curr_id, path_nodes, path_rels = queue.popleft()
            for edge in adj.get(curr_id, []):
                nxt_id = edge["target_node_id"]
                rel = edge["relation_type"]
                if nxt_id in path_nodes:
                    cycles_detected.append([*path_nodes, nxt_id])
                    continue
                if nxt_id in visited:
                    continue
                visited.add(nxt_id)
                try:
                    _, peer_snap = _resolve_node_in_conn(conn, owner=clean_owner, node_id=nxt_id)
                except KeyError:
                    continue
                affected_order.append(nxt_id)
                affected_snapshots[nxt_id] = peer_snap
                new_path = [*path_nodes, nxt_id]
                new_rels = [*path_rels, rel]
                traversal_paths.append(
                    {
                        "target_node_id": nxt_id,
                        "target_node_type": peer_snap["node_type"],
                        "hop_depth": len(new_rels),
                        "path": new_path,
                        "relations": new_rels,
                    }
                )
                queue.append((nxt_id, new_path, new_rels))

        now = utc_now_iso()
        event_id = f"rev_{uuid.uuid4().hex[:12]}"
        historical_snapshot = {
            "captured_at": now,
            "trigger": trigger_snapshot,
            "affected": affected_snapshots,
        }

        # Update trigger node status
        trigger_new_status = (
            "invalidated" if clean_severity == "invalidation" else "needs_revalidation"
        )
        reason_tag = f"[{event_id}] {clean_reason}"
        if trigger_type == "report":
            conn.execute(
                """
                UPDATE knowledge_reports
                SET status = ?, revalidation_reason = ?, updated_at = ?
                WHERE owner = ? AND report_id = ?
                """,
                (trigger_new_status, reason_tag, now, clean_owner, clean_id),
            )
        else:
            if clean_severity == "invalidation":
                conn.execute(
                    """
                    UPDATE knowledge_methods
                    SET validity_status = 'invalidated',
                        approval_status = 'revoked',
                        revalidation_reason = ?,
                        updated_at = ?
                    WHERE owner = ? AND method_id = ?
                    """,
                    (reason_tag, now, clean_owner, clean_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE knowledge_methods
                    SET validity_status = 'needs_revalidation',
                        revalidation_reason = ?,
                        updated_at = ?
                    WHERE owner = ? AND method_id = ?
                    """,
                    (reason_tag, now, clean_owner, clean_id),
                )

        # Flag all direct and indirect downstream dependencies as needs_revalidation
        for aff_id in affected_order:
            snap = affected_snapshots[aff_id]
            if snap["node_type"] == "report":
                conn.execute(
                    """
                    UPDATE knowledge_reports
                    SET status = 'needs_revalidation',
                        revalidation_reason = ?,
                        updated_at = ?
                    WHERE owner = ? AND report_id = ?
                    """,
                    (reason_tag, now, clean_owner, aff_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE knowledge_methods
                    SET validity_status = 'needs_revalidation',
                        revalidation_reason = ?,
                        updated_at = ?
                    WHERE owner = ? AND method_id = ?
                    """,
                    (reason_tag, now, clean_owner, aff_id),
                )

        conn.execute(
            """
            INSERT INTO knowledge_revision_events (
                event_id, owner, trigger_node_id, trigger_node_type,
                reason, severity, historical_snapshot_json,
                affected_node_ids_json, traversal_paths_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                clean_owner,
                clean_id,
                trigger_type,
                clean_reason,
                clean_severity,
                json.dumps(historical_snapshot, ensure_ascii=False),
                json.dumps(affected_order, ensure_ascii=False),
                json.dumps(traversal_paths, ensure_ascii=False),
                now,
            ),
        )

    log.info(
        "rsi_knowledge_revision_propagated owner=%s event_id=%s trigger=%s severity=%s affected=%d cycles=%d",
        clean_owner,
        event_id,
        clean_id,
        clean_severity,
        len(affected_order),
        len(cycles_detected),
    )
    return {
        "event_id": event_id,
        "owner": clean_owner,
        "trigger_node_id": clean_id,
        "trigger_node_type": trigger_type,
        "trigger_new_status": trigger_new_status,
        "reason": clean_reason,
        "severity": clean_severity,
        "affected_node_ids": affected_order,
        "affected_count": len(affected_order),
        "traversal_paths": traversal_paths,
        "cycles_detected": cycles_detected,
        "historical_snapshot": historical_snapshot,
        "created_at": now,
    }
