"""Unified financial knowledge graph & multi-hop supply-chain propagation engine.

Covers Q161–Q168:
- Stable entity registry (`company`, `group`, `security`, `industry`, `product`,
  `macro_indicator`, `method`) with time-bounded aliases (`valid_from`/`valid_to`)
  and reversible merge audit (Q162).
- Directed typed edges (`supplies`, `customer_of`, `competes_with`, `macro_drives`,
  `cost_input`, `depends_on`, `contradicts`) carrying `direction` (`+1`/`-1`/`mixed`),
  `exposure_ratio` (`float | None` — `None` stays explicitly `"unknown"`, NEVER coerced to 0),
  `lag_days`, `offset_factors`, `evidence_level` (`fact` | `statistical` |
  `mechanism_hypothesis` | `conditional_causal`), `source_ref`, `valid_from`, `conflict_status`.
- Multi-hop shock propagation (`simulate_propagation`, Q165) with cycle detection,
  double-counting detection, cumulative lag, offsetting factors, and automatic halt
  of numerical extrapolation whenever `exposure_ratio is None` or
  `evidence_level == "mechanism_hypothesis"`.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import uuid
from collections import deque
from typing import Any

from .intake_pipeline import open_db, store_write_lock, utc_now_iso, validate_owner

log = logging.getLogger(__name__)

ENTITY_TYPES: tuple[str, ...] = (
    "company",
    "group",
    "security",
    "industry",
    "product",
    "macro_indicator",
    "method",
)

EDGE_RELATION_TYPES: tuple[str, ...] = (
    "supplies",
    "customer_of",
    "competes_with",
    "macro_drives",
    "cost_input",
    "depends_on",
    "contradicts",
)

EDGE_DIRECTIONS: tuple[str, ...] = ("+1", "-1", "mixed")

EVIDENCE_LEVELS: tuple[str, ...] = (
    "fact",
    "statistical",
    "mechanism_hypothesis",
    "conditional_causal",
)

CONFLICT_STATUSES: tuple[str, ...] = ("none", "detected", "under_review", "resolved")


def _serialize_alias(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "alias_id": str(row["alias_id"]),
        "entity_id": str(row["entity_id"]),
        "alias_name": str(row["alias_name"]),
        "valid_from": str(row["valid_from"]),
        "valid_to": row["valid_to"],
        "source_ref": str(row["source_ref"]),
        "created_at": str(row["created_at"]),
    }


def _serialize_entity(
    row: sqlite3.Row, aliases: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "entity_id": str(row["entity_id"]),
        "owner": str(row["owner"]),
        "entity_type": str(row["entity_type"]),
        "canonical_name": str(row["canonical_name"]),
        "ticker_or_code": str(row["ticker_or_code"]),
        "description": str(row["description"]),
        "metadata": json.loads(row["metadata_json"] or "{}"),
        "status": str(row["status"]),
        "merged_into_id": row["merged_into_id"],
        "aliases": aliases if aliases is not None else [],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _serialize_edge(row: sqlite3.Row) -> dict[str, Any]:
    raw_exposure = row["exposure_ratio"]
    exposure_val = None if raw_exposure is None else float(raw_exposure)
    return {
        "edge_id": str(row["edge_id"]),
        "owner": str(row["owner"]),
        "source_entity_id": str(row["source_entity_id"]),
        "target_entity_id": str(row["target_entity_id"]),
        "relation_type": str(row["relation_type"]),
        "direction": str(row["direction"]),
        "exposure_ratio": exposure_val,
        "exposure_status": "unknown" if exposure_val is None else "known",
        "lag_days": int(row["lag_days"]),
        "offset_factors": json.loads(row["offset_factors_json"] or "[]"),
        "evidence_level": str(row["evidence_level"]),
        "source_ref": str(row["source_ref"]),
        "valid_from": str(row["valid_from"]),
        "valid_to": row["valid_to"],
        "conflict_status": str(row["conflict_status"]),
        "note": str(row["note"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _serialize_merge(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "merge_id": str(row["merge_id"]),
        "owner": str(row["owner"]),
        "source_entity_id": str(row["source_entity_id"]),
        "target_entity_id": str(row["target_entity_id"]),
        "reason": str(row["reason"]),
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "reverted_at": row["reverted_at"],
    }


def _is_date_active(valid_from: str, valid_to: str | None, as_of: str | None) -> bool:
    if not as_of:
        return True
    if valid_from and as_of < valid_from:
        return False
    return not (valid_to and as_of > valid_to)


def _load_aliases_map(conn: sqlite3.Connection, owner: str) -> dict[str, list[dict[str, Any]]]:
    rows = conn.execute(
        "SELECT * FROM knowledge_entity_aliases WHERE owner = ? ORDER BY valid_from ASC, created_at ASC",
        (owner,),
    ).fetchall()
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        out.setdefault(str(row["entity_id"]), []).append(_serialize_alias(row))
    return out


def create_entity(
    store: Any,
    *,
    owner: str,
    entity_type: str,
    canonical_name: str,
    ticker_or_code: str = "",
    description: str = "",
    metadata: dict[str, Any] | None = None,
    aliases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a stable graph entity with optional time-bounded aliases."""
    clean_owner = validate_owner(owner)
    clean_type = str(entity_type or "").strip()
    if clean_type not in ENTITY_TYPES:
        raise ValueError(f"不支持的实体类型 {clean_type!r}，可选: {', '.join(ENTITY_TYPES)}")
    clean_name = str(canonical_name or "").strip()
    if not clean_name:
        raise ValueError("实体规范名称 canonical_name 不能为空")

    meta_obj = dict(metadata) if isinstance(metadata, dict) else {}
    now = utc_now_iso()
    entity_id = f"ent_{uuid.uuid4().hex[:12]}"

    with store_write_lock(store), open_db(store) as conn:
        conn.execute(
            """
            INSERT INTO knowledge_entities (
                entity_id, owner, entity_type, canonical_name, ticker_or_code,
                description, metadata_json, status, merged_into_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', NULL, ?, ?)
            """,
            (
                entity_id,
                clean_owner,
                clean_type,
                clean_name,
                str(ticker_or_code or "").strip(),
                str(description or "").strip(),
                json.dumps(meta_obj, ensure_ascii=False),
                now,
                now,
            ),
        )
        created_aliases: list[dict[str, Any]] = []
        for item in aliases or []:
            alias_name = str(item.get("alias_name", "")).strip()
            if not alias_name:
                continue
            v_from = str(item.get("valid_from") or now[:10]).strip()
            v_to_raw = item.get("valid_to")
            v_to = str(v_to_raw).strip() if v_to_raw is not None and str(v_to_raw).strip() else None
            if v_to is not None and v_to < v_from:
                raise ValueError("别名结束日期 valid_to 不能早于 valid_from")
            alias_id = f"als_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO knowledge_entity_aliases (
                    alias_id, owner, entity_id, alias_name, valid_from, valid_to, source_ref, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alias_id,
                    clean_owner,
                    entity_id,
                    alias_name,
                    v_from,
                    v_to,
                    str(item.get("source_ref") or "").strip(),
                    now,
                ),
            )
            a_row = conn.execute(
                "SELECT * FROM knowledge_entity_aliases WHERE owner = ? AND alias_id = ?",
                (clean_owner, alias_id),
            ).fetchone()
            assert a_row is not None
            created_aliases.append(_serialize_alias(a_row))

        saved = conn.execute(
            "SELECT * FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
            (clean_owner, entity_id),
        ).fetchone()
        assert saved is not None
        log.info(
            "rsi_knowledge_entity_created owner=%s entity_id=%s type=%s name=%s",
            clean_owner,
            entity_id,
            clean_type,
            clean_name,
        )
        return _serialize_entity(saved, created_aliases)


def add_entity_alias(
    store: Any,
    *,
    owner: str,
    entity_id: str,
    alias_name: str,
    valid_from: str,
    valid_to: str | None = None,
    source_ref: str = "",
) -> dict[str, Any]:
    """Attach a time-bounded alias to an entity."""
    clean_owner = validate_owner(owner)
    clean_alias = str(alias_name or "").strip()
    if not clean_alias:
        raise ValueError("别名 alias_name 不能为空")
    v_from = str(valid_from or "").strip()
    if not v_from:
        raise ValueError("别名生效日期 valid_from 不能为空")
    v_to = str(valid_to).strip() if valid_to is not None and str(valid_to).strip() else None
    if v_to is not None and v_to < v_from:
        raise ValueError("别名结束日期 valid_to 不能早于 valid_from")

    with store_write_lock(store), open_db(store) as conn:
        ent = conn.execute(
            "SELECT entity_id FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
            (clean_owner, entity_id.strip()),
        ).fetchone()
        if ent is None:
            raise KeyError(f"未找到实体: {entity_id}")

        now = utc_now_iso()
        alias_id = f"als_{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO knowledge_entity_aliases (
                alias_id, owner, entity_id, alias_name, valid_from, valid_to, source_ref, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                alias_id,
                clean_owner,
                entity_id.strip(),
                clean_alias,
                v_from,
                v_to,
                str(source_ref or "").strip(),
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM knowledge_entity_aliases WHERE owner = ? AND alias_id = ?",
            (clean_owner, alias_id),
        ).fetchone()
        assert row is not None
        return _serialize_alias(row)


def resolve_entity_alias(
    store: Any,
    *,
    owner: str,
    name: str,
    as_of: str | None = None,
) -> dict[str, Any] | None:
    """Resolve an entity by canonical name or time-bounded alias active at `as_of`."""
    clean_owner = validate_owner(owner)
    query = str(name or "").strip()
    if not query:
        return None
    check_date = str(as_of).strip() if as_of else None

    with open_db(store) as conn:
        aliases_map = _load_aliases_map(conn, clean_owner)

        def _follow_merge(ent_row: sqlite3.Row) -> sqlite3.Row:
            seen: set[str] = {str(ent_row["entity_id"])}
            curr = ent_row
            while curr["status"] == "merged" and curr["merged_into_id"]:
                nxt_id = str(curr["merged_into_id"])
                if nxt_id in seen:
                    break
                seen.add(nxt_id)
                nxt = conn.execute(
                    "SELECT * FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
                    (clean_owner, nxt_id),
                ).fetchone()
                if nxt is None:
                    break
                curr = nxt
            return curr

        direct = conn.execute(
            """
            SELECT * FROM knowledge_entities
            WHERE owner = ? AND (LOWER(canonical_name) = LOWER(?) OR LOWER(ticker_or_code) = LOWER(?))
            ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, created_at ASC
            LIMIT 1
            """,
            (clean_owner, query, query),
        ).fetchone()
        if direct is not None:
            resolved = _follow_merge(direct)
            eid = str(resolved["entity_id"])
            return _serialize_entity(resolved, aliases_map.get(eid, []))

        alias_rows = conn.execute(
            """
            SELECT * FROM knowledge_entity_aliases
            WHERE owner = ? AND LOWER(alias_name) = LOWER(?)
            ORDER BY valid_from DESC
            """,
            (clean_owner, query),
        ).fetchall()
        for a_row in alias_rows:
            if _is_date_active(str(a_row["valid_from"]), a_row["valid_to"], check_date):
                ent = conn.execute(
                    "SELECT * FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
                    (clean_owner, str(a_row["entity_id"])),
                ).fetchone()
                if ent is not None:
                    resolved = _follow_merge(ent)
                    eid = str(resolved["entity_id"])
                    return _serialize_entity(resolved, aliases_map.get(eid, []))
    return None


def merge_entities(
    store: Any,
    *,
    owner: str,
    source_entity_id: str,
    target_entity_id: str,
    reason: str,
) -> dict[str, Any]:
    """Merge source entity into target entity with a reversible audit snapshot (Q162)."""
    clean_owner = validate_owner(owner)
    src_id = str(source_entity_id or "").strip()
    tgt_id = str(target_entity_id or "").strip()
    clean_reason = str(reason or "").strip()
    if not clean_reason:
        raise ValueError("实体合并原因 reason 不能为空")
    if src_id == tgt_id:
        raise ValueError("不能将实体合并到自身")

    with store_write_lock(store), open_db(store) as conn:
        src = conn.execute(
            "SELECT * FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
            (clean_owner, src_id),
        ).fetchone()
        tgt = conn.execute(
            "SELECT * FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
            (clean_owner, tgt_id),
        ).fetchone()
        if src is None or tgt is None:
            raise KeyError("待合并的源实体或目标实体不存在")
        if str(src["status"]) != "active" or str(tgt["status"]) != "active":
            raise ValueError("仅允许合并处于 active 状态的实体")

        incident_edges = conn.execute(
            """
            SELECT edge_id, source_entity_id, target_entity_id
            FROM knowledge_edges
            WHERE owner = ? AND (source_entity_id = ? OR target_entity_id = ?)
            """,
            (clean_owner, src_id, src_id),
        ).fetchall()

        now = utc_now_iso()
        merge_id = f"mrg_{uuid.uuid4().hex[:12]}"
        alias_id = f"als_{uuid.uuid4().hex[:12]}"

        redirected_edges: list[dict[str, str]] = []
        for edge in incident_edges:
            old_src = str(edge["source_entity_id"])
            old_tgt = str(edge["target_entity_id"])
            new_src = tgt_id if old_src == src_id else old_src
            new_tgt = tgt_id if old_tgt == src_id else old_tgt
            if new_src == new_tgt:
                # Skip self-loop rewrite; keep original endpoints recorded in snapshot
                continue
            conn.execute(
                """
                UPDATE knowledge_edges
                SET source_entity_id = ?, target_entity_id = ?, updated_at = ?
                WHERE owner = ? AND edge_id = ?
                """,
                (new_src, new_tgt, now, clean_owner, str(edge["edge_id"])),
            )
            redirected_edges.append(
                {
                    "edge_id": str(edge["edge_id"]),
                    "old_source_entity_id": old_src,
                    "old_target_entity_id": old_tgt,
                    "new_source_entity_id": new_src,
                    "new_target_entity_id": new_tgt,
                }
            )

        conn.execute(
            """
            UPDATE knowledge_entities
            SET status = 'merged', merged_into_id = ?, updated_at = ?
            WHERE owner = ? AND entity_id = ?
            """,
            (tgt_id, now, clean_owner, src_id),
        )
        conn.execute(
            """
            INSERT INTO knowledge_entity_aliases (
                alias_id, owner, entity_id, alias_name, valid_from, valid_to, source_ref, created_at
            ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                alias_id,
                clean_owner,
                tgt_id,
                str(src["canonical_name"]),
                now[:10],
                f"merge:{merge_id}",
                now,
            ),
        )
        snapshot = {
            "source_entity_prev_status": str(src["status"]),
            "source_canonical_name": str(src["canonical_name"]),
            "merge_created_alias_id": alias_id,
            "redirected_edges": redirected_edges,
        }
        conn.execute(
            """
            INSERT INTO knowledge_entity_merges (
                merge_id, owner, source_entity_id, target_entity_id,
                reason, snapshot_json, status, created_at, reverted_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'merged', ?, NULL)
            """,
            (
                merge_id,
                clean_owner,
                src_id,
                tgt_id,
                clean_reason,
                json.dumps(snapshot, ensure_ascii=False),
                now,
            ),
        )

    log.info(
        "rsi_knowledge_entity_merged owner=%s merge_id=%s src=%s tgt=%s redirected=%d",
        clean_owner,
        merge_id,
        src_id,
        tgt_id,
        len(redirected_edges),
    )
    return {
        "merge_id": merge_id,
        "owner": clean_owner,
        "source_entity_id": src_id,
        "target_entity_id": tgt_id,
        "reason": clean_reason,
        "status": "merged",
        "redirected_edge_count": len(redirected_edges),
        "created_at": now,
    }


def revert_entity_merge(store: Any, *, owner: str, merge_id: str) -> dict[str, Any]:
    """Revert a previous entity merge using its persisted audit snapshot (Q162)."""
    clean_owner = validate_owner(owner)
    clean_mid = str(merge_id or "").strip()

    with store_write_lock(store), open_db(store) as conn:
        row = conn.execute(
            "SELECT * FROM knowledge_entity_merges WHERE owner = ? AND merge_id = ?",
            (clean_owner, clean_mid),
        ).fetchone()
        if row is None:
            raise KeyError(f"未找到合并审计记录: {clean_mid}")
        if str(row["status"]) == "reverted":
            raise ValueError(f"合并记录 {clean_mid} 已回滚")

        snapshot = json.loads(row["snapshot_json"] or "{}")
        now = utc_now_iso()
        src_id = str(row["source_entity_id"])
        conn.execute(
            """
            UPDATE knowledge_entities
            SET status = ?, merged_into_id = NULL, updated_at = ?
            WHERE owner = ? AND entity_id = ?
            """,
            (snapshot.get("source_entity_prev_status", "active"), now, clean_owner, src_id),
        )

        merge_alias_id = snapshot.get("merge_created_alias_id")
        if merge_alias_id:
            conn.execute(
                "DELETE FROM knowledge_entity_aliases WHERE owner = ? AND alias_id = ?",
                (clean_owner, str(merge_alias_id)),
            )

        restored_edges = 0
        for edge_snap in snapshot.get("redirected_edges", []):
            conn.execute(
                """
                UPDATE knowledge_edges
                SET source_entity_id = ?, target_entity_id = ?, updated_at = ?
                WHERE owner = ? AND edge_id = ?
                """,
                (
                    edge_snap["old_source_entity_id"],
                    edge_snap["old_target_entity_id"],
                    now,
                    clean_owner,
                    edge_snap["edge_id"],
                ),
            )
            restored_edges += 1

        conn.execute(
            """
            UPDATE knowledge_entity_merges
            SET status = 'reverted', reverted_at = ?
            WHERE owner = ? AND merge_id = ?
            """,
            (now, clean_owner, clean_mid),
        )

    log.info(
        "rsi_knowledge_entity_merge_reverted owner=%s merge_id=%s restored_edges=%d",
        clean_owner,
        clean_mid,
        restored_edges,
    )
    return {
        "merge_id": clean_mid,
        "owner": clean_owner,
        "source_entity_id": src_id,
        "target_entity_id": str(row["target_entity_id"]),
        "status": "reverted",
        "restored_edge_count": restored_edges,
        "reverted_at": now,
    }


def create_edge(
    store: Any,
    *,
    owner: str,
    source_entity_id: str,
    target_entity_id: str,
    relation_type: str,
    direction: str,
    exposure_ratio: float | None = None,
    lag_days: int = 0,
    offset_factors: list[str] | None = None,
    evidence_level: str = "fact",
    source_ref: str = "",
    valid_from: str | None = None,
    valid_to: str | None = None,
    conflict_status: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Create a directed typed graph edge.

    Strict rules:
    - `exposure_ratio=None` stays SQL NULL (`exposure_status="unknown"`), NEVER coerced to 0!
    - Automatic opposite-direction / `contradicts` conflict detection.
    """
    clean_owner = validate_owner(owner)
    src_id = str(source_entity_id or "").strip()
    tgt_id = str(target_entity_id or "").strip()
    if not src_id or not tgt_id:
        raise ValueError("source_entity_id 与 target_entity_id 不能为空")
    if src_id == tgt_id:
        raise ValueError("图谱边不允许自环")

    clean_rel = str(relation_type or "").strip()
    if clean_rel not in EDGE_RELATION_TYPES:
        raise ValueError(
            f"不支持的图谱边关系 {clean_rel!r}，可选: {', '.join(EDGE_RELATION_TYPES)}"
        )
    clean_dir = str(direction or "").strip()
    if clean_dir not in EDGE_DIRECTIONS:
        raise ValueError(f"不支持的传导方向 {clean_dir!r}，可选: {', '.join(EDGE_DIRECTIONS)}")
    clean_ev = str(evidence_level or "").strip()
    if clean_ev not in EVIDENCE_LEVELS:
        raise ValueError(f"不支持的证据级别 {clean_ev!r}，可选: {', '.join(EVIDENCE_LEVELS)}")

    if type(exposure_ratio) is bool:
        raise ValueError("exposure_ratio 不能为布尔值")
    if exposure_ratio is not None:
        exp_val = float(exposure_ratio)
        if not math.isfinite(exp_val) or exp_val < 0.0:
            raise ValueError("exposure_ratio 必须为非负有限数值或 None (unknown)")
    else:
        exp_val = None

    if type(lag_days) is bool:
        raise ValueError("lag_days 不能为布尔值")
    lag_int = int(lag_days)
    if lag_int < 0:
        raise ValueError("lag_days 不能为负数")

    clean_offsets = [str(item).strip() for item in (offset_factors or []) if str(item).strip()]
    now = utc_now_iso()
    v_from = str(valid_from or now[:10]).strip()
    v_to = str(valid_to).strip() if valid_to is not None and str(valid_to).strip() else None
    if v_to is not None and v_to < v_from:
        raise ValueError("边有效截止日期 valid_to 不能早于 valid_from")

    with store_write_lock(store), open_db(store) as conn:
        for check_id in (src_id, tgt_id):
            exists = conn.execute(
                "SELECT entity_id FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
                (clean_owner, check_id),
            ).fetchone()
            if exists is None:
                raise KeyError(f"图谱实体不存在: {check_id}")

        # Auto-detect opposite-direction or explicit contradiction conflict between same entity pair
        existing_pair = conn.execute(
            """
            SELECT edge_id, direction, relation_type, conflict_status
            FROM knowledge_edges
            WHERE owner = ? AND source_entity_id = ? AND target_entity_id = ?
            """,
            (clean_owner, src_id, tgt_id),
        ).fetchall()

        detected_conflict = clean_rel == "contradicts"
        conflicting_ids: list[str] = []
        for ex in existing_pair:
            ex_dir = str(ex["direction"])
            if (
                (clean_dir == "+1" and ex_dir == "-1")
                or (clean_dir == "-1" and ex_dir == "+1")
                or clean_rel == "contradicts"
                or str(ex["relation_type"]) == "contradicts"
            ):
                detected_conflict = True
                conflicting_ids.append(str(ex["edge_id"]))

        if conflict_status is not None:
            resolved_conflict = str(conflict_status).strip()
            if resolved_conflict not in CONFLICT_STATUSES:
                raise ValueError(f"不支持的冲突状态: {resolved_conflict}")
        else:
            resolved_conflict = "detected" if detected_conflict else "none"

        if conflicting_ids:
            for cid in conflicting_ids:
                conn.execute(
                    """
                    UPDATE knowledge_edges
                    SET conflict_status = 'detected', updated_at = ?
                    WHERE owner = ? AND edge_id = ? AND conflict_status = 'none'
                    """,
                    (now, clean_owner, cid),
                )

        edge_id = f"edg_{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO knowledge_edges (
                edge_id, owner, source_entity_id, target_entity_id,
                relation_type, direction, exposure_ratio, lag_days,
                offset_factors_json, evidence_level, source_ref,
                valid_from, valid_to, conflict_status, note,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                edge_id,
                clean_owner,
                src_id,
                tgt_id,
                clean_rel,
                clean_dir,
                exp_val,
                lag_int,
                json.dumps(clean_offsets, ensure_ascii=False),
                clean_ev,
                str(source_ref or "").strip(),
                v_from,
                v_to,
                resolved_conflict,
                str(note or "").strip(),
                now,
                now,
            ),
        )
        saved = conn.execute(
            "SELECT * FROM knowledge_edges WHERE owner = ? AND edge_id = ?",
            (clean_owner, edge_id),
        ).fetchone()
        assert saved is not None
        log.info(
            "rsi_knowledge_edge_created owner=%s edge_id=%s src=%s tgt=%s rel=%s dir=%s exp=%s ev=%s conflict=%s",
            clean_owner,
            edge_id,
            src_id,
            tgt_id,
            clean_rel,
            clean_dir,
            "unknown" if exp_val is None else exp_val,
            clean_ev,
            resolved_conflict,
        )
        return _serialize_edge(saved)


def get_graph(store: Any, *, owner: str, include_merged: bool = False) -> dict[str, Any]:
    """Return the tenant's full entity/edge/merge graph."""
    clean_owner = validate_owner(owner)
    with open_db(store) as conn:
        aliases_map = _load_aliases_map(conn, clean_owner)
        if include_merged:
            ent_rows = conn.execute(
                "SELECT * FROM knowledge_entities WHERE owner = ? ORDER BY created_at ASC",
                (clean_owner,),
            ).fetchall()
        else:
            ent_rows = conn.execute(
                "SELECT * FROM knowledge_entities WHERE owner = ? AND status = 'active' ORDER BY created_at ASC",
                (clean_owner,),
            ).fetchall()
        edge_rows = conn.execute(
            "SELECT * FROM knowledge_edges WHERE owner = ? ORDER BY created_at ASC",
            (clean_owner,),
        ).fetchall()
        merge_rows = conn.execute(
            "SELECT * FROM knowledge_entity_merges WHERE owner = ? ORDER BY created_at DESC",
            (clean_owner,),
        ).fetchall()

    entities = [_serialize_entity(r, aliases_map.get(str(r["entity_id"]), [])) for r in ent_rows]
    edges = [_serialize_edge(r) for r in edge_rows]
    merges = [_serialize_merge(r) for r in merge_rows]
    conflicts = [e for e in edges if e["conflict_status"] in ("detected", "under_review")]
    return {
        "entities": entities,
        "edges": edges,
        "merges": merges,
        "conflicts": conflicts,
    }


def _combine_direction(current_dir: str, edge_dir: str, relation_type: str) -> str:
    if current_dir == "mixed" or edge_dir == "mixed" or relation_type == "contradicts":
        return "mixed"
    sign_a = 1 if current_dir == "+1" else -1
    sign_b = 1 if edge_dir == "+1" else -1
    return "+1" if (sign_a * sign_b) > 0 else "-1"


def simulate_propagation(
    store: Any,
    *,
    owner: str,
    start_entity_id: str,
    shock_direction: str = "+1",
    shock_magnitude: float = 1.0,
    max_hops: int = 3,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Simulate multi-hop supply-chain / causal shock propagation (Q165).

    Enforces:
    - Cycle detection (never loops infinitely; records `cycles_detected`)
    - Double-counting detection when multiple distinct paths converge on the same entity
    - Automatic halt of numerical extrapolation whenever any edge along a path has
      `exposure_ratio is None` (unknown — NEVER treated as 0!) or
      `evidence_level == "mechanism_hypothesis"` (or mixed/contradictory direction),
      preserving the qualitative path + `numerical_extrapolation_stopped_reason`.
    """
    clean_owner = validate_owner(owner)
    clean_start = str(start_entity_id or "").strip()
    clean_dir = str(shock_direction or "+1").strip()
    if clean_dir not in ("+1", "-1"):
        raise ValueError("冲击方向 shock_direction 仅支持 '+1' 或 '-1'")
    if type(shock_magnitude) is bool:
        raise ValueError("shock_magnitude 不能为布尔值")
    mag = float(shock_magnitude)
    if not math.isfinite(mag) or mag <= 0.0:
        raise ValueError("shock_magnitude 必须为正有限数值")
    if type(max_hops) is bool:
        raise ValueError("max_hops 不能为布尔值")
    hops_limit = int(max_hops)
    if hops_limit < 1 or hops_limit > 6:
        raise ValueError("max_hops 必须在 1 到 6 之间")

    with open_db(store) as conn:
        ent_rows = conn.execute(
            "SELECT * FROM knowledge_entities WHERE owner = ?",
            (clean_owner,),
        ).fetchall()
        entities_by_id = {str(r["entity_id"]): dict(r) for r in ent_rows}
        if clean_start not in entities_by_id:
            raise KeyError(f"起始实体不存在: {clean_start}")

        edge_rows = conn.execute(
            "SELECT * FROM knowledge_edges WHERE owner = ? ORDER BY created_at ASC",
            (clean_owner,),
        ).fetchall()

    adj: dict[str, list[dict[str, Any]]] = {}
    for r in edge_rows:
        edge = _serialize_edge(r)
        if not _is_date_active(edge["valid_from"], edge["valid_to"], as_of):
            continue
        src_ent = entities_by_id.get(edge["source_entity_id"])
        tgt_ent = entities_by_id.get(edge["target_entity_id"])
        if not src_ent or not tgt_ent:
            continue
        if src_ent["status"] != "active" or tgt_ent["status"] != "active":
            continue
        adj.setdefault(edge["source_entity_id"], []).append(edge)

    paths: list[dict[str, Any]] = []
    cycles_detected: list[dict[str, Any]] = []
    arrivals_by_entity: dict[str, list[dict[str, Any]]] = {}

    # Queue state:
    # (curr_id, hop, path_ids, path_names, edge_ids, relations, direction,
    #  cum_lag, offsets, evidence_levels, num_active, est_mag, stop_reasons)
    start_name = str(entities_by_id[clean_start]["canonical_name"])
    queue: deque[tuple[Any, ...]] = deque(
        [
            (
                clean_start,
                0,
                [clean_start],
                [start_name],
                [],
                [],
                clean_dir,
                0,
                [],
                [],
                True,
                mag,
                [],
            )
        ]
    )

    while queue:
        (
            curr_id,
            hop,
            path_ids,
            path_names,
            edge_ids,
            relations,
            curr_dir,
            cum_lag,
            offsets,
            ev_levels,
            num_active,
            est_mag,
            stop_reasons,
        ) = queue.popleft()

        if hop >= hops_limit:
            continue

        for edge in adj.get(curr_id, []):
            nxt_id = edge["target_entity_id"]
            nxt_name = str(entities_by_id[nxt_id]["canonical_name"])

            if nxt_id in path_ids:
                cycles_detected.append(
                    {
                        "cycle_entity_ids": [*path_ids, nxt_id],
                        "cycle_entity_names": [*path_names, nxt_name],
                        "closing_edge_id": edge["edge_id"],
                        "reason": "检测到循环传导环路，已截断以防无限放大与重复计数",
                    }
                )
                continue

            next_dir = _combine_direction(curr_dir, edge["direction"], edge["relation_type"])
            next_lag = cum_lag + int(edge["lag_days"])
            next_offsets = list(dict.fromkeys([*offsets, *edge["offset_factors"]]))
            next_ev_levels = [*ev_levels, edge["evidence_level"]]

            next_stop_reasons = list(stop_reasons)
            next_num_active = num_active

            if edge["exposure_ratio"] is None:
                next_num_active = False
                if "unknown_exposure_ratio" not in next_stop_reasons:
                    next_stop_reasons.append("unknown_exposure_ratio")
            if edge["evidence_level"] == "mechanism_hypothesis":
                next_num_active = False
                if "mechanism_hypothesis_only" not in next_stop_reasons:
                    next_stop_reasons.append("mechanism_hypothesis_only")
            if next_dir == "mixed":
                next_num_active = False
                if "mixed_or_contradictory_direction" not in next_stop_reasons:
                    next_stop_reasons.append("mixed_or_contradictory_direction")

            if next_num_active and est_mag is not None and edge["exposure_ratio"] is not None:
                next_mag: float | None = round(est_mag * float(edge["exposure_ratio"]), 6)
                stopped_reason: str | None = None
            else:
                next_mag = None
                stopped_reason = (
                    "; ".join(next_stop_reasons) if next_stop_reasons else "numerical_unavailable"
                )

            next_path_ids = [*path_ids, nxt_id]
            next_path_names = [*path_names, nxt_name]
            next_edge_ids = [*edge_ids, edge["edge_id"]]
            next_relations = [*relations, edge["relation_type"]]

            path_record = {
                "target_entity_id": nxt_id,
                "target_entity_name": nxt_name,
                "hop_count": hop + 1,
                "path_entity_ids": next_path_ids,
                "path_entity_names": next_path_names,
                "edge_ids": next_edge_ids,
                "relations": next_relations,
                "qualitative_direction": next_dir,
                "cumulative_lag_days": next_lag,
                "offset_factors": next_offsets,
                "evidence_levels": next_ev_levels,
                "estimated_magnitude": next_mag,
                "numerical_extrapolation_stopped": not next_num_active,
                "numerical_extrapolation_stopped_reason": stopped_reason,
                "has_conflict_edge": edge["conflict_status"] in ("detected", "under_review"),
            }
            paths.append(path_record)
            arrivals_by_entity.setdefault(nxt_id, []).append(path_record)

            if hop + 1 < hops_limit:
                queue.append(
                    (
                        nxt_id,
                        hop + 1,
                        next_path_ids,
                        next_path_names,
                        next_edge_ids,
                        next_relations,
                        next_dir,
                        next_lag,
                        next_offsets,
                        next_ev_levels,
                        next_num_active,
                        next_mag,
                        next_stop_reasons,
                    )
                )

    double_counting_warnings: list[dict[str, Any]] = []
    affected_entities: list[dict[str, Any]] = []

    for ent_id, ent_paths in arrivals_by_entity.items():
        ent_name = str(entities_by_id[ent_id]["canonical_name"])
        directions = sorted({p["qualitative_direction"] for p in ent_paths})
        overall_dir = directions[0] if len(directions) == 1 else "mixed"
        min_hop = min(p["hop_count"] for p in ent_paths)
        min_lag = min(p["cumulative_lag_days"] for p in ent_paths)
        max_lag = max(p["cumulative_lag_days"] for p in ent_paths)
        all_stopped = all(p["numerical_extrapolation_stopped"] for p in ent_paths)
        any_stopped = any(p["numerical_extrapolation_stopped"] for p in ent_paths)
        is_multi_path = len(ent_paths) > 1

        if is_multi_path:
            double_counting_warnings.append(
                {
                    "entity_id": ent_id,
                    "entity_name": ent_name,
                    "path_count": len(ent_paths),
                    "paths": [p["path_entity_names"] for p in ent_paths],
                    "warning": (
                        f"实体 {ent_name} 被 {len(ent_paths)} 条传导路径同时到达，"
                        "禁止直接线性叠加数值敞口以免重复计数"
                    ),
                }
            )

        affected_entities.append(
            {
                "entity_id": ent_id,
                "entity_name": ent_name,
                "min_hop": min_hop,
                "path_count": len(ent_paths),
                "qualitative_direction": overall_dir,
                "min_lag_days": min_lag,
                "max_lag_days": max_lag,
                "double_counting_risk": is_multi_path,
                "numerical_extrapolation_stopped": any_stopped or is_multi_path,
                "all_paths_qualitative_only": all_stopped,
            }
        )

    log.info(
        "rsi_knowledge_propagation_simulated owner=%s start=%s dir=%s hops=%d paths=%d cycles=%d double_count=%d",
        clean_owner,
        clean_start,
        clean_dir,
        hops_limit,
        len(paths),
        len(cycles_detected),
        len(double_counting_warnings),
    )
    return {
        "start_entity_id": clean_start,
        "start_entity_name": start_name,
        "shock_direction": clean_dir,
        "shock_magnitude": mag,
        "max_hops": hops_limit,
        "as_of": as_of,
        "paths": paths,
        "affected_entities": affected_entities,
        "cycles_detected": cycles_detected,
        "double_counting_warnings": double_counting_warnings,
    }
