"""Obsidian bidirectional Markdown vault export & candidate annotation intake.

Covers Q23, Q70:
- `export_obsidian_vault_bundle(store, *, owner)` generates a deterministic list of
  `{ filename, markdown, node_id, node_type }` notes with YAML frontmatter
  (`id`, `type`, `as_of`, `evidence_level`, `source_ref`) and `[[wikilink]]` cross-references.
- `import_obsidian_annotation(store, *, owner, target_id, markdown_note, author)` parses
  proposed method/parameter edits or annotations strictly into a `candidate_review` queue
  and NEVER mutates formal approved nodes directly (Q23).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from typing import Any

from .intake_pipeline import open_db, store_write_lock, utc_now_iso, validate_owner

log = logging.getLogger(__name__)

_WIKILINK_RE = re.compile(r"\[\[([^\[\]]+)\]\]")
_PARAM_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\[\s*\]\s*)?(param|parameter|formula|threshold|exposure_ratio|lag_days|proposal)\s*[:：]\s*(.+)$",
    re.IGNORECASE,
)


def _yaml_scalar(value: Any) -> str:
    text = str(value if value is not None else "")
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def _format_frontmatter(fields: list[tuple[str, Any]]) -> str:
    lines = ["---"]
    for key, val in fields:
        lines.append(f"{key}: {_yaml_scalar(val)}")
    lines.append("---")
    return "\n".join(lines)


def _report_evidence_level(row: sqlite3.Row) -> str:
    tier = str(row["tier"])
    if tier in ("L2_reproduced", "L3_tracked") and bool(row["full_text_available"]):
        return "reproduced_full_text"
    if bool(row["full_text_available"]):
        return "full_text_indexed"
    return "abstract_only"


def _parse_annotation_proposals(markdown_note: str) -> list[dict[str, Any]]:
    proposals: list[dict[str, Any]] = []
    for lineno, raw_line in enumerate(markdown_note.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        match = _PARAM_LINE_RE.match(line)
        if match:
            proposals.append(
                {
                    "kind": match.group(1).lower(),
                    "value": match.group(2).strip(),
                    "line": lineno,
                }
            )
        elif line.startswith("> ") and len(line) > 2:
            proposals.append(
                {
                    "kind": "callout_note",
                    "value": line[2:].strip(),
                    "line": lineno,
                }
            )
    wikilinks = [
        m.group(1).strip() for m in _WIKILINK_RE.finditer(markdown_note) if m.group(1).strip()
    ]
    if wikilinks:
        proposals.append(
            {
                "kind": "referenced_wikilinks",
                "value": list(dict.fromkeys(wikilinks)),
                "line": 0,
            }
        )
    return proposals


def export_obsidian_vault_bundle(
    store: Any,
    *,
    owner: str,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Generate deterministic Obsidian Markdown notes with YAML frontmatter & [[wikilinks]]."""
    clean_owner = validate_owner(owner)
    resolved_as_of = str(as_of).strip() if as_of else utc_now_iso()[:10]

    with open_db(store) as conn:
        reports = conn.execute(
            "SELECT * FROM knowledge_reports WHERE owner = ? ORDER BY report_id ASC",
            (clean_owner,),
        ).fetchall()
        methods = conn.execute(
            "SELECT * FROM knowledge_methods WHERE owner = ? ORDER BY method_id ASC",
            (clean_owner,),
        ).fetchall()
        entities = conn.execute(
            "SELECT * FROM knowledge_entities WHERE owner = ? AND status = 'active' ORDER BY entity_id ASC",
            (clean_owner,),
        ).fetchall()
        links = conn.execute(
            "SELECT * FROM knowledge_lineage_links WHERE owner = ? ORDER BY link_id ASC",
            (clean_owner,),
        ).fetchall()
        edges = conn.execute(
            "SELECT * FROM knowledge_edges WHERE owner = ? ORDER BY edge_id ASC",
            (clean_owner,),
        ).fetchall()

    report_names = {str(r["report_id"]): str(r["title"]) for r in reports}
    method_names = {str(m["method_id"]): str(m["name"]) for m in methods}
    entity_names = {str(e["entity_id"]): str(e["canonical_name"]) for e in entities}

    def _node_wikilink(node_id: str, node_type: str) -> str:
        if node_type == "report":
            label = report_names.get(node_id, node_id)
            return f"[[reports/{node_id}|{label}]]"
        if node_type == "method":
            label = method_names.get(node_id, node_id)
            return f"[[methods/{node_id}|{label}]]"
        label = entity_names.get(node_id, node_id)
        return f"[[entities/{node_id}|{label}]]"

    links_by_src: dict[str, list[sqlite3.Row]] = {}
    links_by_tgt: dict[str, list[sqlite3.Row]] = {}
    for lnk in links:
        links_by_src.setdefault(str(lnk["source_node_id"]), []).append(lnk)
        links_by_tgt.setdefault(str(lnk["target_node_id"]), []).append(lnk)

    edges_by_src: dict[str, list[sqlite3.Row]] = {}
    edges_by_tgt: dict[str, list[sqlite3.Row]] = {}
    for edg in edges:
        edges_by_src.setdefault(str(edg["source_entity_id"]), []).append(edg)
        edges_by_tgt.setdefault(str(edg["target_entity_id"]), []).append(edg)

    notes: list[dict[str, Any]] = []

    for rpt in reports:
        rid = str(rpt["report_id"])
        ev_level = _report_evidence_level(rpt)
        src_ref = str(rpt["source_ref"]) or f"report:{rid}"
        note_as_of = as_of or str(rpt["published_date"]) or resolved_as_of
        fm = _format_frontmatter(
            [
                ("id", rid),
                ("type", "report"),
                ("as_of", note_as_of),
                ("evidence_level", ev_level),
                ("source_ref", src_ref),
                ("category", str(rpt["category"])),
                ("tier", str(rpt["tier"])),
                ("status", str(rpt["status"])),
                ("full_text_available", str(bool(rpt["full_text_available"])).lower()),
            ]
        )
        body_lines = [
            fm,
            "",
            f"# {rpt['title']}",
            "",
            f"- 分类: `{rpt['category']}` | 层级: `{rpt['tier']}` | 状态: `{rpt['status']}`",
            f"- 作者: {rpt['author']} | 发布日期: {rpt['published_date']}",
            f"- 去重判定: `{rpt['dedup_status']}`",
        ]
        if rpt["canonical_report_id"]:
            cid = str(rpt["canonical_report_id"])
            body_lines.append(f"- 规范母本: {_node_wikilink(cid, 'report')}")
        if rpt["abstract"]:
            body_lines.extend(["", "## 摘要", "", str(rpt["abstract"])])

        claims = json.loads(rpt["extracted_claims_json"] or "[]")
        if claims:
            body_lines.extend(["", "## 抽取论断", ""])
            body_lines.extend(f"- {c}" for c in claims)

        related_links = [*links_by_src.get(rid, []), *links_by_tgt.get(rid, [])]
        if related_links:
            body_lines.extend(["", "## 谱系双向链接", ""])
            for lnk in related_links:
                if str(lnk["source_node_id"]) == rid:
                    peer_wl = _node_wikilink(
                        str(lnk["target_node_id"]), str(lnk["target_node_type"])
                    )
                    body_lines.append(f"- -> `{lnk['relation_type']}` {peer_wl}")
                else:
                    peer_wl = _node_wikilink(
                        str(lnk["source_node_id"]), str(lnk["source_node_type"])
                    )
                    body_lines.append(f"- <- `{lnk['relation_type']}` {peer_wl}")

        notes.append(
            {
                "filename": f"reports/{rid}.md",
                "node_id": rid,
                "node_type": "report",
                "markdown": "\n".join(body_lines) + "\n",
            }
        )

    for mth in methods:
        mid = str(mth["method_id"])
        src_ref = (
            f"report:{mth['source_report_id']}" if mth["source_report_id"] else f"method:{mid}"
        )
        note_as_of = as_of or str(mth["updated_at"])[:10] or resolved_as_of
        fm = _format_frontmatter(
            [
                ("id", mid),
                ("type", "method"),
                ("as_of", note_as_of),
                ("evidence_level", str(mth["evidence_level"])),
                ("source_ref", src_ref),
                ("method_type", str(mth["method_type"])),
                ("validity_status", str(mth["validity_status"])),
                ("approval_status", str(mth["approval_status"])),
            ]
        )
        body_lines = [
            fm,
            "",
            f"# {mth['name']}",
            "",
            f"- 类型: `{mth['method_type']}` | 有效性: `{mth['validity_status']}` | 审批: `{mth['approval_status']}`",
        ]
        if mth["source_report_id"]:
            body_lines.append(
                f"- 来源研报: {_node_wikilink(str(mth['source_report_id']), 'report')}"
            )
        if mth["formula"]:
            body_lines.extend(["", "## 公式定义", "", f"`{mth['formula']}`"])
        if mth["summary"]:
            body_lines.extend(["", "## 方法说明", "", str(mth["summary"])])

        related_links = [*links_by_src.get(mid, []), *links_by_tgt.get(mid, [])]
        if related_links:
            body_lines.extend(["", "## 谱系双向链接", ""])
            for lnk in related_links:
                if str(lnk["source_node_id"]) == mid:
                    peer_wl = _node_wikilink(
                        str(lnk["target_node_id"]), str(lnk["target_node_type"])
                    )
                    body_lines.append(
                        f"- -> `{lnk['relation_type']}` {peer_wl} (validity_inherited={bool(lnk['validity_inherited'])})"
                    )
                else:
                    peer_wl = _node_wikilink(
                        str(lnk["source_node_id"]), str(lnk["source_node_type"])
                    )
                    body_lines.append(
                        f"- <- `{lnk['relation_type']}` {peer_wl} (validity_inherited={bool(lnk['validity_inherited'])})"
                    )

        notes.append(
            {
                "filename": f"methods/{mid}.md",
                "node_id": mid,
                "node_type": "method",
                "markdown": "\n".join(body_lines) + "\n",
            }
        )

    for ent in entities:
        eid = str(ent["entity_id"])
        incident = [*edges_by_src.get(eid, []), *edges_by_tgt.get(eid, [])]
        ev_levels = [str(e["evidence_level"]) for e in incident]
        primary_ev = ev_levels[0] if ev_levels else "fact"
        src_ref = (
            str(incident[0]["source_ref"])
            if incident and incident[0]["source_ref"]
            else f"entity:{eid}"
        )
        note_as_of = as_of or str(ent["updated_at"])[:10] or resolved_as_of
        fm = _format_frontmatter(
            [
                ("id", eid),
                ("type", "entity"),
                ("as_of", note_as_of),
                ("evidence_level", primary_ev),
                ("source_ref", src_ref),
                ("entity_type", str(ent["entity_type"])),
                ("ticker_or_code", str(ent["ticker_or_code"])),
            ]
        )
        body_lines = [
            fm,
            "",
            f"# {ent['canonical_name']}",
            "",
            f"- 实体类型: `{ent['entity_type']}` | 代码: `{ent['ticker_or_code'] or '--'}`",
        ]
        if ent["description"]:
            body_lines.extend(["", str(ent["description"])])
        if incident:
            body_lines.extend(["", "## 产业链传导关系", ""])
            for edg in incident:
                exp_label = (
                    "unknown"
                    if edg["exposure_ratio"] is None
                    else f"{float(edg['exposure_ratio']):.4f}"
                )
                if str(edg["source_entity_id"]) == eid:
                    peer_wl = _node_wikilink(str(edg["target_entity_id"]), "entity")
                    body_lines.append(
                        f"- -> `{edg['relation_type']}` {peer_wl} | dir=`{edg['direction']}` | exposure=`{exp_label}` | lag={edg['lag_days']}d | evidence=`{edg['evidence_level']}`"
                    )
                else:
                    peer_wl = _node_wikilink(str(edg["source_entity_id"]), "entity")
                    body_lines.append(
                        f"- <- `{edg['relation_type']}` {peer_wl} | dir=`{edg['direction']}` | exposure=`{exp_label}` | lag={edg['lag_days']}d | evidence=`{edg['evidence_level']}`"
                    )

        notes.append(
            {
                "filename": f"entities/{eid}.md",
                "node_id": eid,
                "node_type": "entity",
                "markdown": "\n".join(body_lines) + "\n",
            }
        )

    notes.sort(key=lambda item: item["filename"])
    log.info(
        "rsi_knowledge_obsidian_exported owner=%s note_count=%d",
        clean_owner,
        len(notes),
    )
    return {
        "owner": clean_owner,
        "as_of": resolved_as_of,
        "note_count": len(notes),
        "notes": notes,
    }


def import_obsidian_annotation(
    store: Any,
    *,
    owner: str,
    target_id: str,
    markdown_note: str,
    author: str,
) -> dict[str, Any]:
    """Queue Obsidian Markdown annotations/proposals into `candidate_review` (NEVER mutates formal nodes)."""
    clean_owner = validate_owner(owner)
    clean_target = str(target_id or "").strip()
    clean_note = str(markdown_note or "").strip()
    clean_author = str(author or "").strip() or clean_owner

    if not clean_target:
        raise ValueError("target_id 不能为空")
    if not clean_note:
        raise ValueError("markdown_note 不能为空")

    with store_write_lock(store), open_db(store) as conn:
        target_type: str | None = None
        if conn.execute(
            "SELECT 1 FROM knowledge_reports WHERE owner = ? AND report_id = ?",
            (clean_owner, clean_target),
        ).fetchone():
            target_type = "report"
        elif conn.execute(
            "SELECT 1 FROM knowledge_methods WHERE owner = ? AND method_id = ?",
            (clean_owner, clean_target),
        ).fetchone():
            target_type = "method"
        elif conn.execute(
            "SELECT 1 FROM knowledge_entities WHERE owner = ? AND entity_id = ?",
            (clean_owner, clean_target),
        ).fetchone():
            target_type = "entity"

        if target_type is None:
            raise KeyError(f"未找到目标知识节点: {clean_target}")

        proposals = _parse_annotation_proposals(clean_note)
        now = utc_now_iso()
        annotation_id = f"obs_{uuid.uuid4().hex[:12]}"

        # Q23 hard rule: strictly insert into candidate_review queue; ZERO mutation to formal node tables.
        conn.execute(
            """
            INSERT INTO knowledge_obsidian_annotations (
                annotation_id, owner, target_id, target_type, author,
                markdown_note, parsed_proposals_json, queue_status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'candidate_review', ?, ?)
            """,
            (
                annotation_id,
                clean_owner,
                clean_target,
                target_type,
                clean_author,
                clean_note,
                json.dumps(proposals, ensure_ascii=False),
                now,
                now,
            ),
        )

    log.info(
        "rsi_knowledge_obsidian_annotation_queued owner=%s annotation_id=%s target=%s type=%s proposals=%d",
        clean_owner,
        annotation_id,
        clean_target,
        target_type,
        len(proposals),
    )
    return {
        "annotation_id": annotation_id,
        "owner": clean_owner,
        "target_id": clean_target,
        "target_type": target_type,
        "author": clean_author,
        "markdown_note": clean_note,
        "parsed_proposals": proposals,
        "queue_status": "candidate_review",
        "formal_node_mutated": False,
        "created_at": now,
    }


def list_obsidian_annotations(
    store: Any,
    *,
    owner: str,
    queue_status: str | None = None,
    target_id: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    clean_owner = validate_owner(owner)
    safe_limit = max(1, min(int(limit), 500))
    clauses = ["owner = ?"]
    params: list[Any] = [clean_owner]
    if queue_status:
        clauses.append("queue_status = ?")
        params.append(queue_status.strip())
    if target_id:
        clauses.append("target_id = ?")
        params.append(target_id.strip())
    where_sql = " AND ".join(clauses)

    with open_db(store) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM knowledge_obsidian_annotations
            WHERE {where_sql}
            ORDER BY created_at DESC LIMIT ?
            """,
            (*params, safe_limit),
        ).fetchall()

    items = [
        {
            "annotation_id": str(r["annotation_id"]),
            "owner": str(r["owner"]),
            "target_id": str(r["target_id"]),
            "target_type": str(r["target_type"]),
            "author": str(r["author"]),
            "markdown_note": str(r["markdown_note"]),
            "parsed_proposals": json.loads(r["parsed_proposals_json"] or "[]"),
            "queue_status": str(r["queue_status"]),
            "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
        }
        for r in rows
    ]
    return {"items": items}
