"""Canonical Strategy IR, DAG validator, 5-view bidirectional projector, and SQLite store.

Covers Q14-Q16, Q19, Q54, Q76, Q89-Q96, Q584:
- Single canonical Strategy IR persisted in WAL-mode SQLite with immutable version history
  and strict ``owner`` tenant isolation.
- Deterministic DAG validation: node types, cycle detection, frequency compatibility,
  and point-in-time ``available_lag`` lookahead prevention.
- Bidirectional 5-view projection (natural_language, canvas, form, code, results) where
  edits from any view mutate the same canonical IR into a new version.
- Built-in seed presets: ``dividend_five_dim_v1`` and ``sector_rotation_four_dim_v1``
  (explicitly declaring shared components and domain adaptations per Q19/Q584).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
from collections import defaultdict, deque
from contextlib import nullcontext
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

DB_FILENAME = "rsi_strategy_studio.sqlite3"

VALID_NODE_TYPES: tuple[str, ...] = (
    "data_source",
    "indicator",
    "factor",
    "signal",
    "risk_guard",
    "portfolio_weight",
)
_NODE_TYPE_SET = frozenset(VALID_NODE_TYPES)

NODE_TYPE_LABELS: dict[str, str] = {
    "data_source": "数据源",
    "indicator": "指标计算",
    "factor": "因子加工",
    "signal": "择时/选股信号",
    "risk_guard": "风控护栏",
    "portfolio_weight": "组合权重",
}

NODE_TYPE_COLUMN: dict[str, int] = {
    "data_source": 0,
    "indicator": 1,
    "factor": 2,
    "signal": 3,
    "risk_guard": 4,
    "portfolio_weight": 5,
}

LIFECYCLE_STAGES: tuple[str, ...] = ("R0", "R1", "R2", "R3", "R4", "R5", "R6")
_STAGE_SET = frozenset(LIFECYCLE_STAGES)
LIFECYCLE_STAGE_LABELS: dict[str, str] = {
    "R0": "R0 构思立项",
    "R1": "R1 规则原型",
    "R2": "R2 样本内验",
    "R3": "R3 样本外滚动验",
    "R4": "R4 风险与合规审计",
    "R5": "R5 纸面模拟跟踪",
    "R6": "R6 生产实盘运行",
}

VALID_FREQUENCIES: tuple[str, ...] = ("daily", "weekly", "monthly", "quarterly")
FREQUENCY_RANK: dict[str, int] = {
    "daily": 1,
    "weekly": 2,
    "monthly": 3,
    "quarterly": 4,
}
FREQUENCY_LABELS: dict[str, str] = {
    "daily": "日频",
    "weekly": "周频",
    "monthly": "月频",
    "quarterly": "季频",
}

VALID_RESAMPLE_MODES: tuple[str, ...] = ("none", "downsample", "pit_ffill")
VALID_PATCH_VIEWS: tuple[str, ...] = ("form", "canvas", "natural_language", "code_snippet")
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,80}$")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_valid_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _ensure_int(value: Any, field: str, *, min_value: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field} 必须为整数")
    if value < min_value:
        raise ValueError(f"{field} 不能小于 {min_value}")
    return value


def _normalize_node(raw: dict[str, Any], idx: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise TypeError(f"nodes[{idx}] 必须为对象")
    node_id = str(raw.get("id") or "").strip()
    if not node_id or not _ID_RE.match(node_id):
        raise ValueError(f"节点 ID 无效: {node_id!r}")
    node_type = str(raw.get("type") or "").strip()
    if node_type not in _NODE_TYPE_SET:
        raise ValueError(f"节点 {node_id} 类型不受支持: {node_type!r}")
    label = str(raw.get("label") or node_id).strip()[:120]
    frequency = str(raw.get("frequency") or "monthly").strip().lower()
    if frequency not in FREQUENCY_RANK:
        raise ValueError(f"节点 {node_id} 频率不受支持: {frequency!r}")
    raw_lag = raw.get("available_lag", 1)
    if isinstance(raw_lag, bool) or not isinstance(raw_lag, int):
        raise TypeError(f"节点 {node_id} 的 available_lag 必须为整数")
    params = raw.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise TypeError(f"节点 {node_id} 的 params 必须为对象")
    clean_params = json.loads(_canonical_json(params))
    x = raw.get("x")
    y = raw.get("y")
    col = NODE_TYPE_COLUMN.get(node_type, 0)
    pos_x = int(x) if _is_valid_number(x) else 60 + col * 210
    pos_y = int(y) if _is_valid_number(y) else 70 + (idx % 3) * 115
    code_snippet = raw.get("code_snippet")
    if code_snippet is not None and not isinstance(code_snippet, str):
        raise ValueError(f"节点 {node_id} 的 code_snippet 必须为字符串")
    ports = raw.get("ports")
    if not isinstance(ports, dict):
        ports = {
            "in": [] if node_type == "data_source" else ["in"],
            "out": [] if node_type == "portfolio_weight" else ["out"],
        }
    return {
        "id": node_id,
        "type": node_type,
        "label": label,
        "frequency": frequency,
        "available_lag": raw_lag,
        "x": pos_x,
        "y": pos_y,
        "params": clean_params,
        "ports": {
            "in": [str(p) for p in (ports.get("in") or [])],
            "out": [str(p) for p in (ports.get("out") or [])],
        },
        "description": str(raw.get("description") or "").strip()[:500],
        "code_snippet": code_snippet if code_snippet is not None else "",
    }


def _normalize_edge(raw: dict[str, Any], idx: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise TypeError(f"edges[{idx}] 必须为对象")
    source = str(raw.get("source") or "").strip()
    target = str(raw.get("target") or "").strip()
    if not source or not target:
        raise ValueError(f"edges[{idx}] 必须包含 source 和 target")
    edge_id = str(raw.get("id") or f"e_{source}_to_{target}").strip()
    raw_lag_offset = raw.get("lag_offset", 0)
    if isinstance(raw_lag_offset, bool) or not isinstance(raw_lag_offset, int):
        raise TypeError(f"边 {edge_id} 的 lag_offset 必须为整数")
    resample = str(raw.get("resample") or "none").strip().lower()
    if resample not in VALID_RESAMPLE_MODES:
        raise ValueError(f"边 {edge_id} 的 resample 不受支持: {resample!r}")
    return {
        "id": edge_id,
        "source": source,
        "target": target,
        "source_port": str(raw.get("source_port") or "out"),
        "target_port": str(raw.get("target_port") or "in"),
        "lag_offset": raw_lag_offset,
        "resample": resample,
        "label": str(raw.get("label") or "").strip()[:80],
    }


def normalize_strategy_ir(raw_ir: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw strategy payload into canonical Strategy IR structure."""
    if not isinstance(raw_ir, dict):
        raise TypeError("策略 IR 必须为对象")
    title = str(raw_ir.get("title") or "").strip()
    if not title:
        raise ValueError("策略名称 title 不能为空")
    rebalance_freq = str(raw_ir.get("rebalance_freq") or "monthly").strip().lower()
    if rebalance_freq not in FREQUENCY_RANK:
        raise ValueError(f"调仓频率不受支持: {rebalance_freq!r}")
    lifecycle_stage = str(raw_ir.get("lifecycle_stage") or "R1").strip().upper()
    if lifecycle_stage not in _STAGE_SET:
        raise ValueError(f"生命周期阶段不受支持: {lifecycle_stage!r}")
    universe = raw_ir.get("universe")
    if isinstance(universe, str):
        universe_list = [u.strip() for u in universe.split(",") if u.strip()]
    elif isinstance(universe, list):
        universe_list = [str(u).strip() for u in universe if str(u).strip()]
    else:
        universe_list = ["CSI_DIVIDEND"]
    if not universe_list:
        raise ValueError("资产池 universe 不能为空")

    raw_nodes = raw_ir.get("nodes")
    raw_edges = raw_ir.get("edges")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError("策略 DAG 必须至少包含一个节点")
    if not isinstance(raw_edges, list):
        raise TypeError("edges 必须为列表")

    nodes = [_normalize_node(n, i) for i, n in enumerate(raw_nodes)]
    edges = [_normalize_edge(e, i) for i, e in enumerate(raw_edges)]

    params = raw_ir.get("params") or {}
    if not isinstance(params, dict):
        raise TypeError("params 必须为对象")
    risk_guards = raw_ir.get("risk_guards") or {}
    if not isinstance(risk_guards, dict):
        raise TypeError("risk_guards 必须为对象")

    version = _ensure_int(raw_ir.get("version", 1), "version", min_value=1)
    parent_version = raw_ir.get("parent_version")
    if parent_version is not None:
        parent_version = _ensure_int(parent_version, "parent_version", min_value=1)

    reuse_provenance = raw_ir.get("reuse_provenance")
    if reuse_provenance is not None and not isinstance(reuse_provenance, dict):
        raise ValueError("reuse_provenance 必须为对象或为空")

    return {
        "strategy_id": str(raw_ir.get("strategy_id") or "").strip(),
        "preset_key": str(raw_ir.get("preset_key") or "").strip() or None,
        "title": title[:160],
        "description": str(raw_ir.get("description") or "").strip()[:1000],
        "universe": universe_list,
        "rebalance_freq": rebalance_freq,
        "lifecycle_stage": lifecycle_stage,
        "version": version,
        "parent_version": parent_version,
        "params": json.loads(_canonical_json(params)),
        "risk_guards": json.loads(_canonical_json(risk_guards)),
        "nodes": nodes,
        "edges": edges,
        "assumptions": [
            str(a).strip() for a in (raw_ir.get("assumptions") or []) if str(a).strip()
        ],
        "reuse_provenance": deepcopy(reuse_provenance) if reuse_provenance else None,
    }


def validate_strategy_dag(ir: dict[str, Any]) -> dict[str, Any]:
    """Validate Strategy IR DAG for node types, cycles, frequency, and PIT lookahead (Q90).

    Point-in-time (PIT) available_lag rule:
    - Every node declares ``available_lag >= 0`` (periods after bar end until observable).
    - Every edge declares ``lag_offset >= 0`` (explicit additional lookback shift).
    - Along any edge ``source -> target``, the earliest availability of the shifted signal
      is ``propagated_avail[source] - edge.lag_offset``.
    - If ``propagated_avail[source] - edge.lag_offset > target.available_lag``, the
      consumer is reading data BEFORE it becomes observable -> LOOKAHEAD VIOLATION!
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    edge_annotations: list[dict[str, Any]] = []

    raw_nodes = ir.get("nodes") if isinstance(ir, dict) else None
    raw_edges = ir.get("edges") if isinstance(ir, dict) else None
    if not isinstance(raw_nodes, list) or not raw_nodes:
        return {
            "valid": False,
            "errors": [{"code": "empty_dag", "message": "策略 DAG 缺少节点"}],
            "warnings": [],
            "topological_order": [],
            "max_effective_lag": 0,
            "edge_annotations": [],
        }
    if not isinstance(raw_edges, list):
        return {
            "valid": False,
            "errors": [{"code": "invalid_edges", "message": "edges 必须为列表"}],
            "warnings": [],
            "topological_order": [],
            "max_effective_lag": 0,
            "edge_annotations": [],
        }

    node_map: dict[str, dict[str, Any]] = {}
    for idx, node in enumerate(raw_nodes):
        if not isinstance(node, dict):
            errors.append({"code": "invalid_node", "message": f"nodes[{idx}] 非对象"})
            continue
        nid = str(node.get("id") or "").strip()
        if not nid:
            errors.append({"code": "missing_node_id", "message": f"nodes[{idx}] 缺少 id"})
            continue
        if nid in node_map:
            errors.append(
                {"code": "duplicate_node_id", "node_id": nid, "message": f"重复节点 {nid}"}
            )
            continue
        ntype = str(node.get("type") or "").strip()
        if ntype not in _NODE_TYPE_SET:
            errors.append(
                {
                    "code": "invalid_node_type",
                    "node_id": nid,
                    "message": f"节点 {nid} 类型 {ntype!r} 不在允许集合内",
                }
            )
        freq = str(node.get("frequency") or "monthly").strip().lower()
        if freq not in FREQUENCY_RANK:
            errors.append(
                {
                    "code": "invalid_frequency",
                    "node_id": nid,
                    "message": f"节点 {nid} 频率 {freq!r} 无效",
                }
            )
        lag = node.get("available_lag", 1)
        if isinstance(lag, bool) or not isinstance(lag, int) or lag < 0:
            errors.append(
                {
                    "code": "lookahead_negative_lag",
                    "node_id": nid,
                    "message": f"节点 {nid} 的 available_lag={lag!r} 必须为非负整数",
                }
            )
        node_map[nid] = node

    adj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    in_degree: dict[str, int] = {nid: 0 for nid in node_map}
    out_degree: dict[str, int] = {nid: 0 for nid in node_map}

    for idx, edge in enumerate(raw_edges):
        if not isinstance(edge, dict):
            errors.append({"code": "invalid_edge", "message": f"edges[{idx}] 非对象"})
            continue
        eid = str(edge.get("id") or f"edge_{idx}")
        src = str(edge.get("source") or "").strip()
        dst = str(edge.get("target") or "").strip()
        if src not in node_map or dst not in node_map:
            errors.append(
                {
                    "code": "dangling_edge",
                    "edge_id": eid,
                    "message": f"边 {eid} 引用了不存在的节点 ({src!r} -> {dst!r})",
                }
            )
            continue
        if src == dst:
            errors.append(
                {
                    "code": "dag_cycle_detected",
                    "edge_id": eid,
                    "message": f"检测到自环边: {src} -> {dst}",
                }
            )
            continue
        lag_offset = edge.get("lag_offset", 0)
        if isinstance(lag_offset, bool) or not isinstance(lag_offset, int) or lag_offset < 0:
            errors.append(
                {
                    "code": "lookahead_negative_lag",
                    "edge_id": eid,
                    "message": f"边 {eid} 的 lag_offset={lag_offset!r} 不能为负（禁止前视引用）",
                }
            )
            continue

        src_node = node_map[src]
        dst_node = node_map[dst]
        if dst_node.get("type") == "data_source":
            errors.append(
                {
                    "code": "invalid_topology",
                    "edge_id": eid,
                    "message": f"数据源节点 {dst} 不允许接收上游输入边",
                }
            )
        if src_node.get("type") == "portfolio_weight":
            errors.append(
                {
                    "code": "invalid_topology",
                    "edge_id": eid,
                    "message": f"组合权重终节点 {src} 不允许继续向下游连边",
                }
            )

        # Frequency compatibility check
        src_freq = str(src_node.get("frequency") or "monthly").lower()
        dst_freq = str(dst_node.get("frequency") or "monthly").lower()
        resample = str(edge.get("resample") or "none").lower()
        if (
            src_freq in FREQUENCY_RANK
            and dst_freq in FREQUENCY_RANK
            and FREQUENCY_RANK[src_freq] > FREQUENCY_RANK[dst_freq]
        ):
            # Coarser producer -> finer consumer requires explicit pit_ffill + positive lag
            src_lag_int = (
                int(src_node.get("available_lag", 0))
                if isinstance(src_node.get("available_lag"), int)
                else 0
            )
            if resample != "pit_ffill" or (src_lag_int + lag_offset) < 1:
                errors.append(
                    {
                        "code": "frequency_incompatible",
                        "edge_id": eid,
                        "source": src,
                        "target": dst,
                        "message": (
                            f"低频节点 {src}({src_freq}) 连向高频节点 {dst}({dst_freq}) "
                            "需显式声明 resample='pit_ffill' 且具备正滞后期"
                        ),
                    }
                )

        adj[src].append(edge)
        in_degree[dst] += 1
        out_degree[src] += 1

    # Topological sort (Kahn's algorithm) for cycle detection
    queue = deque(sorted(nid for nid, deg in in_degree.items() if deg == 0))
    topo_order: list[str] = []
    in_deg_copy = dict(in_degree)
    while queue:
        curr = queue.popleft()
        topo_order.append(curr)
        for edge in adj.get(curr, []):
            nxt = str(edge["target"])
            in_deg_copy[nxt] -= 1
            if in_deg_copy[nxt] == 0:
                queue.append(nxt)

    if len(topo_order) != len(node_map):
        cycle_nodes = sorted(nid for nid in node_map if nid not in set(topo_order))
        errors.append(
            {
                "code": "dag_cycle_detected",
                "nodes": cycle_nodes,
                "message": f"策略 DAG 存在环路，涉及节点: {', '.join(cycle_nodes)}",
            }
        )

    # Point-in-time available_lag propagation & lookahead check along topological order
    propagated_avail: dict[str, int] = {}
    for nid in topo_order:
        raw_lag = node_map[nid].get("available_lag", 1)
        propagated_avail[nid] = (
            raw_lag
            if isinstance(raw_lag, int) and not isinstance(raw_lag, bool) and raw_lag >= 0
            else 0
        )

    for src in topo_order:
        src_avail = propagated_avail[src]
        for edge in adj.get(src, []):
            eid = str(edge.get("id") or f"e_{src}_{edge['target']}")
            dst = str(edge["target"])
            dst_node = node_map[dst]
            dst_lag = dst_node.get("available_lag", 1)
            dst_lag_val = (
                dst_lag if isinstance(dst_lag, int) and not isinstance(dst_lag, bool) else 0
            )
            lag_offset = int(edge.get("lag_offset", 0))
            effective_source_avail = src_avail - lag_offset
            edge_ok = effective_source_avail <= dst_lag_val
            if not edge_ok:
                errors.append(
                    {
                        "code": "lookahead_violation",
                        "edge_id": eid,
                        "source": src,
                        "target": dst,
                        "source_available_lag": src_avail,
                        "lag_offset": lag_offset,
                        "target_available_lag": dst_lag_val,
                        "message": (
                            f"未来函数阻断: {src}(T+{src_avail} 可见, shift={lag_offset}) "
                            f"早于可见时点被 {dst}(T+{dst_lag_val} 决策) 使用"
                        ),
                    }
                )
            elif dst in propagated_avail:
                propagated_avail[dst] = max(propagated_avail[dst], max(0, effective_source_avail))

            edge_annotations.append(
                {
                    "edge_id": eid,
                    "source": src,
                    "target": dst,
                    "source_available_lag": src_avail,
                    "lag_offset": lag_offset,
                    "target_available_lag": dst_lag_val,
                    "valid": edge_ok,
                    "annotation": (
                        f"PIT 安全 (T-{max(0, dst_lag_val + lag_offset)})"
                        if edge_ok
                        else f"前视违规 (需滞后≥{src_avail - dst_lag_val})"
                    ),
                }
            )

    # Helpful structural warnings (non-blocking)
    types_present = {str(n.get("type")) for n in node_map.values()}
    if "risk_guard" not in types_present:
        warnings.append(
            {
                "code": "missing_risk_guard",
                "message": "当前 DAG 未包含风控护栏节点 (risk_guard)，建议在实盘前补充回撤/换手约束",
            }
        )
    if "portfolio_weight" not in types_present:
        warnings.append(
            {
                "code": "missing_portfolio_weight",
                "message": "当前 DAG 缺少组合权重输出节点 (portfolio_weight)",
            }
        )
    for nid, node in node_map.items():
        if len(node_map) > 1 and in_degree[nid] == 0 and out_degree[nid] == 0:
            warnings.append(
                {
                    "code": "isolated_node",
                    "node_id": nid,
                    "message": f"节点 {nid} 未连接到主链路",
                }
            )

    max_lag = max(propagated_avail.values(), default=0)
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "topological_order": topo_order,
        "max_effective_lag": max_lag,
        "edge_annotations": edge_annotations,
    }


def diff_strategy_versions(
    base_ir: dict[str, Any] | None, target_ir: dict[str, Any]
) -> dict[str, Any]:
    """Compute deterministic structural diff between two strategy IR versions (Q96)."""
    if not base_ir:
        return {
            "has_parent": False,
            "has_changes": False,
            "from_version": None,
            "to_version": target_ir.get("version", 1),
            "meta_changes": [],
            "param_changes": [],
            "risk_guard_changes": [],
            "nodes_added": [],
            "nodes_removed": [],
            "nodes_modified": [],
            "edges_added": [],
            "edges_removed": [],
            "summary_lines": ["初始版本，无父版本差异"],
        }

    meta_changes: list[dict[str, Any]] = []
    for key in ("title", "rebalance_freq", "lifecycle_stage", "universe", "description"):
        if base_ir.get(key) != target_ir.get(key):
            meta_changes.append(
                {"field": key, "before": base_ir.get(key), "after": target_ir.get(key)}
            )

    param_changes: list[dict[str, Any]] = []
    base_params = base_ir.get("params") or {}
    target_params = target_ir.get("params") or {}
    for key in sorted(set(base_params) | set(target_params)):
        if base_params.get(key) != target_params.get(key):
            param_changes.append(
                {"key": key, "before": base_params.get(key), "after": target_params.get(key)}
            )

    risk_changes: list[dict[str, Any]] = []
    base_rg = base_ir.get("risk_guards") or {}
    target_rg = target_ir.get("risk_guards") or {}
    for key in sorted(set(base_rg) | set(target_rg)):
        if base_rg.get(key) != target_rg.get(key):
            risk_changes.append(
                {"key": key, "before": base_rg.get(key), "after": target_rg.get(key)}
            )

    base_nodes = {n["id"]: n for n in (base_ir.get("nodes") or [])}
    target_nodes = {n["id"]: n for n in (target_ir.get("nodes") or [])}
    nodes_added = [
        {"id": nid, "label": target_nodes[nid].get("label"), "type": target_nodes[nid].get("type")}
        for nid in sorted(set(target_nodes) - set(base_nodes))
    ]
    nodes_removed = [
        {"id": nid, "label": base_nodes[nid].get("label"), "type": base_nodes[nid].get("type")}
        for nid in sorted(set(base_nodes) - set(target_nodes))
    ]
    nodes_modified: list[dict[str, Any]] = []
    for nid in sorted(set(base_nodes) & set(target_nodes)):
        bn = base_nodes[nid]
        tn = target_nodes[nid]
        changed_fields = []
        for field in ("label", "type", "frequency", "available_lag", "params", "code_snippet"):
            if bn.get(field) != tn.get(field):
                changed_fields.append(
                    {"field": field, "before": bn.get(field), "after": tn.get(field)}
                )
        if changed_fields:
            nodes_modified.append({"id": nid, "label": tn.get("label"), "changes": changed_fields})

    base_edges = {
        (e["source"], e["target"], e.get("lag_offset", 0)) for e in (base_ir.get("edges") or [])
    }
    target_edges = {
        (e["source"], e["target"], e.get("lag_offset", 0)) for e in (target_ir.get("edges") or [])
    }
    edges_added = [
        {"source": s, "target": t, "lag_offset": lag}
        for s, t, lag in sorted(target_edges - base_edges)
    ]
    edges_removed = [
        {"source": s, "target": t, "lag_offset": lag}
        for s, t, lag in sorted(base_edges - target_edges)
    ]

    summary_lines: list[str] = []
    for item in meta_changes:
        summary_lines.append(f"元信息 {item['field']}: {item['before']} → {item['after']}")
    for item in param_changes:
        summary_lines.append(f"策略参数 {item['key']}: {item['before']} → {item['after']}")
    for item in risk_changes:
        summary_lines.append(f"风控护栏 {item['key']}: {item['before']} → {item['after']}")
    if nodes_added:
        summary_lines.append(f"新增节点: {', '.join(n['id'] for n in nodes_added)}")
    if nodes_removed:
        summary_lines.append(f"移除节点: {', '.join(n['id'] for n in nodes_removed)}")
    if nodes_modified:
        summary_lines.append(f"变更节点: {', '.join(n['id'] for n in nodes_modified)}")
    if edges_added:
        summary_lines.append(f"新增连边: {len(edges_added)} 条")
    if edges_removed:
        summary_lines.append(f"移除连边: {len(edges_removed)} 条")

    has_changes = bool(
        meta_changes
        or param_changes
        or risk_changes
        or nodes_added
        or nodes_removed
        or nodes_modified
        or edges_added
        or edges_removed
    )
    return {
        "has_parent": True,
        "has_changes": has_changes,
        "from_version": base_ir.get("version"),
        "to_version": target_ir.get("version"),
        "meta_changes": meta_changes,
        "param_changes": param_changes,
        "risk_guard_changes": risk_changes,
        "nodes_added": nodes_added,
        "nodes_removed": nodes_removed,
        "nodes_modified": nodes_modified,
        "edges_added": edges_added,
        "edges_removed": edges_removed,
        "summary_lines": summary_lines or ["版本结构无实质变更"],
    }


def _project_code_view(ir: dict[str, Any], validation: dict[str, Any]) -> dict[str, Any]:
    """Deterministically render read-only Python strategy module projection (never eval'd)."""
    topo = validation.get("topological_order") or [n["id"] for n in ir["nodes"]]
    node_map = {n["id"]: n for n in ir["nodes"]}
    custom_snippets: list[dict[str, str]] = []

    lines = [
        f'"""Auto-projected Strategy Module: {ir["title"]} (v{ir["version"]}).',
        "",
        f'Lifecycle: {ir["lifecycle_stage"]} | Rebalance: {ir["rebalance_freq"]} | Universe: {", ".join(ir["universe"])}',
        "Read-only deterministic projection from Canonical Strategy IR. Never executed via eval().",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        f"STRATEGY_ID = {ir.get('strategy_id')!r}",
        f"STRATEGY_VERSION = {ir['version']!r}",
        f"LIFECYCLE_STAGE = {ir['lifecycle_stage']!r}",
        f"REBALANCE_FREQ = {ir['rebalance_freq']!r}",
        f"UNIVERSE = {tuple(ir['universe'])!r}",
        "",
        f"STRATEGY_PARAMS = {json.dumps(ir['params'], ensure_ascii=False, indent=4, sort_keys=True)}",
        "",
        f"RISK_GUARDS = {json.dumps(ir['risk_guards'], ensure_ascii=False, indent=4, sort_keys=True)}",
        "",
        "DAG_EDGES = [",
    ]
    for edge in ir["edges"]:
        lines.append(
            f"    ({edge['source']!r}, {edge['target']!r}, "
            f"{{'lag_offset': {edge['lag_offset']}, 'resample': {edge['resample']!r}}}),"
        )
    lines.append("]")
    lines.append("")
    lines.append("def evaluate_pipeline(pit_snapshot: dict[str, object]) -> dict[str, object]:")
    lines.append('    """Deterministic PIT execution blueprint following DAG topological order."""')
    lines.append("    state: dict[str, object] = {}")

    for nid in topo:
        node = node_map.get(nid)
        if not node:
            continue
        lines.append(
            f"    # [{node['type']}] {node['label']} "
            f"(freq={node['frequency']}, available_lag=T-{node['available_lag']})"
        )
        lines.append(
            f"    state[{nid!r}] = {{'type': {node['type']!r}, 'lag': {node['available_lag']}, "
            f"'params': {json.dumps(node['params'], ensure_ascii=False, sort_keys=True)}}}"
        )
        snippet = str(node.get("code_snippet") or "").strip()
        if snippet:
            custom_snippets.append(
                {"node_id": nid, "label": node["label"], "code_snippet": snippet}
            )
            lines.append(
                f"    # --- custom_code_snippet ({nid}, preserved verbatim, not eval'd) ---"
            )
            for raw_line in snippet.splitlines():
                lines.append(f"    # | {raw_line}")
    lines.append("    return state")

    return {
        "language": "python",
        "readonly": True,
        "execution_notice": "纯确定性投影视图，绝不执行 eval()/exec()；自定义节点代码段原样保留以供审计",
        "source": "\n".join(lines),
        "custom_snippets": custom_snippets,
        "ir_hash": _sha256_hex(_canonical_json(ir))[:16],
    }


def _project_natural_language_view(
    ir: dict[str, Any], validation: dict[str, Any]
) -> dict[str, Any]:
    topo = validation.get("topological_order") or [n["id"] for n in ir["nodes"]]
    node_map = {n["id"]: n for n in ir["nodes"]}
    freq_cn = FREQUENCY_LABELS.get(ir["rebalance_freq"], ir["rebalance_freq"])
    stage_cn = LIFECYCLE_STAGE_LABELS.get(ir["lifecycle_stage"], ir["lifecycle_stage"])

    step_by_step: list[dict[str, Any]] = []
    for idx, nid in enumerate(topo, start=1):
        node = node_map.get(nid)
        if not node:
            continue
        type_cn = NODE_TYPE_LABELS.get(node["type"], node["type"])
        params_desc = (
            "、".join(f"{k}={v}" for k, v in sorted(node["params"].items()))
            if node["params"]
            else "默认配置"
        )
        step_by_step.append(
            {
                "step": idx,
                "node_id": nid,
                "node_type": node["type"],
                "text": (
                    f"第 {idx} 步 [{type_cn}] {node['label']}：按{FREQUENCY_LABELS.get(node['frequency'], node['frequency'])}"
                    f"以 T-{node['available_lag']} 严格时点滞后运行（参数：{params_desc}）。"
                ),
            }
        )

    rg = ir.get("risk_guards") or {}
    fee_bps = ir.get("params", {}).get("fee_bps")
    ambiguity_checklist = [
        {
            "id": "pit_lag",
            "severity": "high" if not validation["valid"] else "ok",
            "item": "PIT 时点滞后与未来函数拦截",
            "status": "已通过" if validation["valid"] else "存在阻断",
            "note": (
                f"全部 {len(ir['edges'])} 条连边通过 T-k 可见性校验，最大滞后 T-{validation['max_effective_lag']}"
                if validation["valid"]
                else f"发现 {len(validation['errors'])} 项 DAG/前视错误，必须修正后方可进入回测"
            ),
        },
        {
            "id": "transaction_cost",
            "severity": "ok" if fee_bps is not None else "warn",
            "item": "交易成本与双边滑点口径",
            "status": f"已声明 ({fee_bps} bps)" if fee_bps is not None else "待明确",
            "note": "月度/周度调仓必须按真实换手扣减冲击成本与印花税/佣金",
        },
        {
            "id": "risk_guard_limits",
            "severity": (
                "ok" if rg.get("max_drawdown_stop") and rg.get("max_single_weight") else "warn"
            ),
            "item": "单资产集中度与回撤熔断边界",
            "status": (
                f"单资产上限 {rg.get('max_single_weight', '--')} / 回撤熔断 {rg.get('max_drawdown_stop', '--')}"
            ),
            "note": "需在模拟盘前明确触发熔断后的降仓比例与恢复条件",
        },
        {
            "id": "custom_code_audit",
            "severity": "info",
            "item": "自定义代码片段安全边界",
            "status": (
                f"含 {sum(1 for n in ir['nodes'] if n.get('code_snippet'))} 处自定义代码段（仅审计不执行）"
            ),
            "note": "平台绝不对自定义代码执行 eval/exec，生产化前需经确定性模板或独立沙箱评审",
        },
    ]

    summary = (
        f"策略「{ir['title']}」（版本 v{ir['version']}，处于 {stage_cn}）面向资产池 "
        f"{' / '.join(ir['universe'])}，以{freq_cn}节奏调仓。"
        f"共由 {len(ir['nodes'])} 个有向节点与 {len(ir['edges'])} 条时点受控连边构成，"
        f"{'全部通过 PIT 零前视与无环校验。' if validation['valid'] else '当前存在 DAG 校验告警，需先修复。'}"
    )
    if ir.get("description"):
        summary = f"{summary} {ir['description']}"

    return {
        "summary": summary,
        "step_by_step": step_by_step,
        "ambiguity_checklist": ambiguity_checklist,
        "assumptions": list(ir.get("assumptions") or []),
        "reuse_summary": ir.get("reuse_provenance"),
    }


def _project_form_view(ir: dict[str, Any]) -> dict[str, Any]:
    param_fields: list[dict[str, Any]] = []
    for key, val in sorted((ir.get("params") or {}).items()):
        field_type = (
            "boolean"
            if isinstance(val, bool)
            else ("number" if isinstance(val, (int, float)) else "string")
        )
        param_fields.append(
            {
                "scope": "strategy",
                "node_id": None,
                "node_label": "全局策略参数",
                "key": key,
                "label": key,
                "type": field_type,
                "value": val,
            }
        )
    for node in ir["nodes"]:
        for key, val in sorted((node.get("params") or {}).items()):
            field_type = (
                "boolean"
                if isinstance(val, bool)
                else ("number" if isinstance(val, (int, float)) else "string")
            )
            param_fields.append(
                {
                    "scope": "node",
                    "node_id": node["id"],
                    "node_label": node["label"],
                    "key": key,
                    "label": f"{node['label']} · {key}",
                    "type": field_type,
                    "value": val,
                }
            )
    return {
        "strategy_meta": {
            "title": ir["title"],
            "description": ir["description"],
            "universe": list(ir["universe"]),
            "rebalance_freq": ir["rebalance_freq"],
            "lifecycle_stage": ir["lifecycle_stage"],
        },
        "param_fields": param_fields,
        "risk_guards": deepcopy(ir["risk_guards"]),
    }


def _project_canvas_view(ir: dict[str, Any], validation: dict[str, Any]) -> dict[str, Any]:
    ann_map = {a["edge_id"]: a for a in validation.get("edge_annotations", [])}
    canvas_nodes = []
    for node in ir["nodes"]:
        canvas_nodes.append(
            {
                "id": node["id"],
                "type": node["type"],
                "type_label": NODE_TYPE_LABELS.get(node["type"], node["type"]),
                "label": node["label"],
                "x": node["x"],
                "y": node["y"],
                "frequency": node["frequency"],
                "frequency_label": FREQUENCY_LABELS.get(node["frequency"], node["frequency"]),
                "available_lag": node["available_lag"],
                "lag_badge": f"T-{node['available_lag']}",
                "params": deepcopy(node.get("params") or {}),
                "ports": deepcopy(
                    node.get("ports")
                    or {
                        "in": [] if node["type"] == "data_source" else ["in"],
                        "out": [] if node["type"] == "portfolio_weight" else ["out"],
                    }
                ),
                "description": node.get("description", ""),
                "code_snippet": node.get("code_snippet", ""),
                "has_custom_code": bool(str(node.get("code_snippet") or "").strip()),
            }
        )
    canvas_edges = []
    for edge in ir["edges"]:
        ann = ann_map.get(edge["id"], {})
        canvas_edges.append(
            {
                **deepcopy(edge),
                "valid": ann.get("valid", True),
                "lag_annotation": ann.get("annotation", f"PIT 安全 (shift={edge['lag_offset']})"),
            }
        )
    return {
        "nodes": canvas_nodes,
        "edges": canvas_edges,
        "validation": validation,
    }


def project_five_views(
    ir: dict[str, Any],
    *,
    parent_ir: dict[str, Any] | None = None,
    experiments: list[dict[str, Any]] | None = None,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministically project all 5 synchronized views from one canonical Strategy IR (Q15/Q76)."""
    validation = validate_strategy_dag(ir)
    version_diff = diff_strategy_versions(parent_ir, ir)
    return {
        "natural_language": _project_natural_language_view(ir, validation),
        "canvas": _project_canvas_view(ir, validation),
        "form": _project_form_view(ir),
        "code": _project_code_view(ir, validation),
        "results": {
            "current_version": ir["version"],
            "parent_version": ir.get("parent_version"),
            "lifecycle_stage": ir["lifecycle_stage"],
            "lifecycle_label": LIFECYCLE_STAGE_LABELS.get(
                ir["lifecycle_stage"], ir["lifecycle_stage"]
            ),
            "version_diff": version_diff,
            "experiments": list(experiments or []),
            "history_count": len(history or []),
        },
    }


def apply_strategy_patch(
    current_ir: dict[str, Any], patch: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """Apply an edit from form, canvas, natural_language, or code_snippet to produce a new validated IR."""
    if not isinstance(patch, dict):
        raise TypeError("patch 必须为对象")
    source_view = str(patch.get("source_view") or "form").strip().lower()
    if source_view not in VALID_PATCH_VIEWS:
        raise ValueError(f"source_view 不受支持: {source_view!r}")

    updated = deepcopy(current_ir)
    change_notes: list[str] = []

    # Shared metadata updates
    for field in ("title", "description", "rebalance_freq", "lifecycle_stage", "universe"):
        if field in patch and patch[field] is not None:
            updated[field] = patch[field]
            change_notes.append(f"更新 {field}")

    # Form updates: top-level params, risk_guards, node_params
    if isinstance(patch.get("params"), dict):
        updated["params"].update(patch["params"])
        change_notes.append(f"更新策略参数({len(patch['params'])}项)")
    if isinstance(patch.get("risk_guards"), dict):
        updated["risk_guards"].update(patch["risk_guards"])
        change_notes.append(f"更新风控护栏({len(patch['risk_guards'])}项)")
    if isinstance(patch.get("node_params"), dict):
        node_by_id = {n["id"]: n for n in updated["nodes"]}
        for nid, kv in patch["node_params"].items():
            if nid not in node_by_id:
                raise ValueError(f"node_params 引用了不存在的节点: {nid}")
            if not isinstance(kv, dict):
                raise TypeError(f"node_params[{nid}] 必须为对象")
            node_by_id[nid]["params"].update(kv)
            change_notes.append(f"更新节点 {nid} 参数")

    # Canvas structural updates
    if isinstance(patch.get("nodes"), list):
        updated["nodes"] = patch["nodes"]
        change_notes.append("替换画布节点")
    if isinstance(patch.get("edges"), list):
        updated["edges"] = patch["edges"]
        change_notes.append("替换画布连边")

    if isinstance(patch.get("add_nodes"), list):
        for raw_node in patch["add_nodes"]:
            updated["nodes"].append(raw_node)
            change_notes.append(f"新增节点 {raw_node.get('id', '')}")
    if isinstance(patch.get("update_nodes"), list):
        node_by_id = {n["id"]: n for n in updated["nodes"]}
        for upd in patch["update_nodes"]:
            nid = str(upd.get("id") or "")
            if nid not in node_by_id:
                raise ValueError(f"update_nodes 引用了不存在的节点: {nid}")
            target_node = node_by_id[nid]
            for k in (
                "label",
                "frequency",
                "available_lag",
                "x",
                "y",
                "description",
                "code_snippet",
                "type",
            ):
                if k in upd and upd[k] is not None:
                    target_node[k] = upd[k]
            if isinstance(upd.get("params"), dict):
                target_node["params"].update(upd["params"])
            change_notes.append(f"编辑节点 {nid}")
    if isinstance(patch.get("remove_node_ids"), list):
        rm_ids = {str(x) for x in patch["remove_node_ids"]}
        updated["nodes"] = [n for n in updated["nodes"] if n["id"] not in rm_ids]
        updated["edges"] = [
            e for e in updated["edges"] if e["source"] not in rm_ids and e["target"] not in rm_ids
        ]
        change_notes.append(f"移除节点({len(rm_ids)}个)")
    if isinstance(patch.get("add_edges"), list):
        for raw_edge in patch["add_edges"]:
            updated["edges"].append(raw_edge)
            change_notes.append(
                f"新增连边 {raw_edge.get('source', '')}->{raw_edge.get('target', '')}"
            )
    if isinstance(patch.get("remove_edge_ids"), list):
        rm_edges = {str(x) for x in patch["remove_edge_ids"]}
        updated["edges"] = [e for e in updated["edges"] if e.get("id") not in rm_edges]
        change_notes.append(f"移除连边({len(rm_edges)}条)")

    # Code snippet view patch (stored verbatim, never eval'd)
    if source_view == "code_snippet" or patch.get("code_snippet_patch"):
        snippet_patch = patch.get("code_snippet_patch") or {}
        if isinstance(snippet_patch, dict) and snippet_patch.get("node_id"):
            nid = str(snippet_patch["node_id"])
            node_by_id = {n["id"]: n for n in updated["nodes"]}
            if nid not in node_by_id:
                raise ValueError(f"code_snippet_patch 引用了不存在的节点: {nid}")
            node_by_id[nid]["code_snippet"] = str(snippet_patch.get("code_snippet") or "")
            change_notes.append(f"更新节点 {nid} 自定义代码段")

    # Natural language deterministic directive parser (zero LLM dependency)
    nl_instruction = str(patch.get("nl_instruction") or "").strip()
    if nl_instruction:
        if "周频" in nl_instruction or "weekly" in nl_instruction.lower():
            updated["rebalance_freq"] = "weekly"
            change_notes.append("NL: 调仓频率→周频")
        elif "月频" in nl_instruction or "monthly" in nl_instruction.lower():
            updated["rebalance_freq"] = "monthly"
            change_notes.append("NL: 调仓频率→月频")
        elif "季频" in nl_instruction or "quarterly" in nl_instruction.lower():
            updated["rebalance_freq"] = "quarterly"
            change_notes.append("NL: 调仓频率→季频")

        m_weight = re.search(
            r"(?:最大单(?:资产|行业)权重|max_single_weight)[^\d]*([0-9]*\.?[0-9]+)", nl_instruction
        )
        if m_weight:
            val = float(m_weight.group(1))
            if 0 < val <= 1.0:
                updated["risk_guards"]["max_single_weight"] = round(val, 4)
                change_notes.append(f"NL: 单资产上限→{val:.2f}")

        m_dd = re.search(
            r"(?:止损线|回撤熔断|max_drawdown_stop)[^\d]*([0-9]*\.?[0-9]+)", nl_instruction
        )
        if m_dd:
            val = float(m_dd.group(1))
            if 0 < val < 1.0:
                updated["risk_guards"]["max_drawdown_stop"] = round(val, 4)
                change_notes.append(f"NL: 回撤熔断→{val:.2f}")

        m_topk = re.search(
            r"(?:top[_ -]?k|精选行业数)[^\d]*([0-9]+)", nl_instruction, flags=re.IGNORECASE
        )
        if m_topk:
            k_val = int(m_topk.group(1))
            if 1 <= k_val <= 15:
                updated["params"]["top_k"] = k_val
                change_notes.append(f"NL: top_k→{k_val}")

        m_stage = re.search(r"(?<![A-Za-z0-9_])(R[0-6])(?![A-Za-z0-9_])", nl_instruction)
        if m_stage:
            updated["lifecycle_stage"] = m_stage.group(1)
            change_notes.append(f"NL: 阶段→{m_stage.group(1)}")

        assumptions = list(updated.get("assumptions") or [])
        assumptions.append(f"[NL修订] {nl_instruction[:200]}")
        updated["assumptions"] = assumptions[-12:]
        if not change_notes:
            change_notes.append("NL: 记录策略假设补充")

    updated["parent_version"] = current_ir["version"]
    updated["version"] = current_ir["version"] + 1
    normalized = normalize_strategy_ir(updated)
    validation = validate_strategy_dag(normalized)
    if not validation["valid"]:
        first_err = validation["errors"][0]
        raise ValueError(f"DAG 校验失败 [{first_err['code']}]: {first_err['message']}")

    summary = str(patch.get("change_summary") or "").strip() or (
        "；".join(change_notes) if change_notes else f"经 {source_view} 视图创建新版本"
    )
    return normalized, summary


BUILTIN_STRATEGY_PRESETS: dict[str, dict[str, Any]] = {
    "dividend_five_dim_v1": {
        "preset_key": "dividend_five_dim_v1",
        "title": "红利五维度择时 (一期基线)",
        "description": "基于宏观利率、红利估值分位、交易拥挤度、趋势动量与盈利质量五维度合成月度择时仓位。",
        "universe": ["000922.CSI", "510880.SH", "512890.SH"],
        "rebalance_freq": "monthly",
        "lifecycle_stage": "R4",
        "version": 1,
        "parent_version": None,
        "params": {
            "fee_bps": 10.0,
            "lookback_months": 60,
            "bull_threshold": 0.65,
            "bear_threshold": 0.35,
            "target_full_weight": 1.0,
            "defensive_weight": 0.25,
        },
        "risk_guards": {
            "max_single_weight": 1.0,
            "max_drawdown_stop": 0.15,
            "max_turnover_pct": 0.80,
            "min_cash_buffer": 0.0,
        },
        "nodes": [
            {
                "id": "ds_macro_rates",
                "type": "data_source",
                "label": "十年国债与信用利差",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 40,
                "y": 40,
                "params": {"series": "cn10y_credit_spread", "window_m": 36},
                "description": "月度宏观无风险利率与信用利差，严格按 T-1 可见口径对齐",
            },
            {
                "id": "ds_dividend_val",
                "type": "data_source",
                "label": "红利估值与股息率面板",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 40,
                "y": 155,
                "params": {"fields": "pb_lf,dividend_yield_ttm", "window_m": 60},
                "description": "中证红利历史 PB 分位与股息率减国债利差",
            },
            {
                "id": "ds_crowding_flow",
                "type": "data_source",
                "label": "拥挤度与趋势量价",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 40,
                "y": 270,
                "params": {"turnover_z_window": 24, "mom_window_m": 6},
                "description": "红利板块成交占比拥挤度与中期动量",
            },
            {
                "id": "fac_five_dim_score",
                "type": "factor",
                "label": "五维度等权综合评分",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 300,
                "y": 155,
                "params": {
                    "w_macro": 0.2,
                    "w_val": 0.25,
                    "w_crowd": 0.2,
                    "w_mom": 0.2,
                    "w_qual": 0.15,
                },
                "description": "汇总宏观、估值、拥挤度、动量、盈利质量五个标准化维度",
            },
            {
                "id": "sig_regime_timing",
                "type": "signal",
                "label": "红利仓位择时信号",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 540,
                "y": 155,
                "params": {"upper": 0.65, "lower": 0.35},
                "description": "高于上阈值满配，低于下阈值切换防御仓位",
            },
            {
                "id": "rg_drawdown_cap",
                "type": "risk_guard",
                "label": "回撤熔断与换手护栏",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 760,
                "y": 155,
                "params": {"max_dd": 0.15, "max_turnover": 0.8},
                "description": "通用可复用风控护栏：限制回撤与单月过度换手",
            },
            {
                "id": "pw_dividend_alloc",
                "type": "portfolio_weight",
                "label": "红利/现金目标权重",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 980,
                "y": 155,
                "params": {"cash_proxy": "money_market"},
                "description": "输出下月红利 ETF 与现金盾目标配置权重",
            },
        ],
        "edges": [
            {
                "id": "e1",
                "source": "ds_macro_rates",
                "target": "fac_five_dim_score",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "e2",
                "source": "ds_dividend_val",
                "target": "fac_five_dim_score",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "e3",
                "source": "ds_crowding_flow",
                "target": "fac_five_dim_score",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "e4",
                "source": "fac_five_dim_score",
                "target": "sig_regime_timing",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "e5",
                "source": "sig_regime_timing",
                "target": "rg_drawdown_cap",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "e6",
                "source": "rg_drawdown_cap",
                "target": "pw_dividend_alloc",
                "lag_offset": 0,
                "resample": "none",
            },
        ],
        "assumptions": [
            "所有宏观与红利估值因子均按 T-1 月末已知口径对齐，绝不使用当月收盘前视信息",
            "回测按 10 bps 双边交易成本计提换手费用",
        ],
        "reuse_provenance": None,
    },
    "sector_rotation_four_dim_v1": {
        "preset_key": "sector_rotation_four_dim_v1",
        "title": "行业轮动四维复用版 (二期多资产复用)",
        "description": (
            "Q19/Q584 二期多资产复用范例：直接复用一期红利择时的 PIT T-1 对齐框架、分位标准化、"
            "动量过滤与回撤换手护栏，扩展为横截面 10 行业四维（景气/盈利上修/估值分位/动量）Top-K 轮动。"
        ),
        "universe": [
            "SW_POWER",
            "SW_BANK",
            "SW_COAL",
            "SW_ELECTRONICS",
            "SW_PHARMA",
            "SW_FOOD",
            "SW_NONBANK",
            "SW_METALS",
            "SW_DEFENSE",
            "SW_TELECOM",
        ],
        "rebalance_freq": "monthly",
        "lifecycle_stage": "R3",
        "version": 1,
        "parent_version": None,
        "params": {
            "top_k": 3,
            "fee_bps": 15.0,
            "w_prosperity": 0.30,
            "w_earnings_revision": 0.25,
            "w_valuation_pct": 0.25,
            "w_momentum": 0.20,
            "weighting_mode": "equal",
        },
        "risk_guards": {
            "max_single_weight": 0.40,
            "max_drawdown_stop": 0.18,
            "max_turnover_pct": 1.0,
            "min_sectors": 2,
        },
        "nodes": [
            {
                "id": "ds_sector_prosperity",
                "type": "data_source",
                "label": "行业景气与盈利上修面板",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 40,
                "y": 75,
                "params": {"fields": "prosperity,earnings_revision", "universe_size": 10},
                "description": "行业专属扩展数据源：高频景气度扩散指数与分析师一致预期上修率（T-1）",
            },
            {
                "id": "ds_sector_val_mom",
                "type": "data_source",
                "label": "行业估值分位与动量面板",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 40,
                "y": 225,
                "params": {"fields": "valuation_pct,momentum", "window_m": 60},
                "description": "复用一期估值分位与中期动量口径，扩展至全行业横截面",
            },
            {
                "id": "fac_sector_four_dim",
                "type": "factor",
                "label": "四维截面行业打分引擎",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 300,
                "y": 150,
                "params": {
                    "prosperity": 0.30,
                    "earnings_revision": 0.25,
                    "valuation_pct": 0.25,
                    "momentum": 0.20,
                },
                "description": "横截面秩次归一化（估值低分位占优），加权合成行业总分",
            },
            {
                "id": "sig_top_k_rank",
                "type": "signal",
                "label": "Top-K 行业横截面优选",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 540,
                "y": 150,
                "params": {"top_k": 3, "min_score_spread": 0.0},
                "description": "按 T-1 四维总分降序挑选 Top-K 行业进入下月持仓",
            },
            {
                "id": "rg_sector_limits",
                "type": "risk_guard",
                "label": "复用回撤护栏+单行业上限",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 760,
                "y": 150,
                "params": {
                    "max_single_weight": 0.40,
                    "max_dd": 0.18,
                    "inherited_from": "rg_drawdown_cap",
                },
                "description": "继承红利择时回撤/换手护栏，并新增单行业权重上限约束",
            },
            {
                "id": "pw_sector_portfolio",
                "type": "portfolio_weight",
                "label": "行业轮动组合权重输出",
                "frequency": "monthly",
                "available_lag": 1,
                "x": 980,
                "y": 150,
                "params": {"weighting_mode": "equal", "benchmark": "all_sector_equal_weight"},
                "description": "输出下月 Top-K 行业等权/得分加权目标权重并记录月度换手",
            },
        ],
        "edges": [
            {
                "id": "se1",
                "source": "ds_sector_prosperity",
                "target": "fac_sector_four_dim",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "se2",
                "source": "ds_sector_val_mom",
                "target": "fac_sector_four_dim",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "se3",
                "source": "fac_sector_four_dim",
                "target": "sig_top_k_rank",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "se4",
                "source": "sig_top_k_rank",
                "target": "rg_sector_limits",
                "lag_offset": 0,
                "resample": "none",
            },
            {
                "id": "se5",
                "source": "rg_sector_limits",
                "target": "pw_sector_portfolio",
                "lag_offset": 0,
                "resample": "none",
            },
        ],
        "assumptions": [
            "严格使用 T-1 月末行业四维因子排名决策 T 月持仓，杜绝当月收益前视泄漏",
            "按真实双边换手扣除 15 bps 交易成本，并与全行业等权基准横向对比",
        ],
        "reuse_provenance": {
            "base_preset_id": "dividend_five_dim_v1",
            "base_preset_title": "红利五维度择时 (一期基线)",
            "reuse_ratio_pct": 62.5,
            "shared_components": [
                {
                    "id": "pit_t1_alignment",
                    "name": "PIT T-1 零前视对齐与滞后校验器",
                    "origin": "dividend_five_dim_v1",
                },
                {
                    "id": "percentile_normalizer",
                    "name": "滚动估值分位标准化口径",
                    "origin": "dividend_five_dim_v1",
                },
                {
                    "id": "momentum_filter",
                    "name": "中期趋势动量因子计算框架",
                    "origin": "dividend_five_dim_v1",
                },
                {
                    "id": "rg_drawdown_cap",
                    "name": "回撤熔断与换手费用扣减护栏",
                    "origin": "dividend_five_dim_v1",
                },
                {
                    "id": "five_view_ir_protocol",
                    "name": "五视图双向联动 IR 与版本不可变账本",
                    "origin": "dividend_five_dim_v1",
                },
            ],
            "sector_specific_differences": [
                {
                    "dimension": "资产结构",
                    "dividend_v1": "单宽基红利择时（风险/现金二元切换）",
                    "sector_v2": "10+ 行业横截面相对强弱排序与 Top-K 组合",
                },
                {
                    "dimension": "核心因子",
                    "dividend_v1": "宏观利率 + 股息率 + 拥挤度 + 动量 + 质量",
                    "sector_v2": "新增行业景气度 (prosperity) 与盈利预期上修 (earnings_revision)",
                },
                {
                    "dimension": "组合约束",
                    "dividend_v1": "单标的 0%–100% 仓位档位",
                    "sector_v2": "单行业权重上限 (40%)、最少分散行业数与月度换手追踪",
                },
                {
                    "dimension": "基准对照",
                    "dividend_v1": "买入持有中证红利",
                    "sector_v2": "全行业等权月度再平衡基准",
                },
            ],
        },
    },
}


class StrategyStudioStore:
    """SQLite-backed (WAL mode) persistent store for canonical Strategy IRs and versions."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self._db_path = Path(store.root) / DB_FILENAME
        self._lock = getattr(store, "write_lock", nullcontext())
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript("""
                    CREATE TABLE IF NOT EXISTS studio_strategies (
                        strategy_id TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        title TEXT NOT NULL,
                        preset_key TEXT,
                        current_version INTEGER NOT NULL,
                        lifecycle_stage TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (strategy_id, owner)
                    );

                    CREATE TABLE IF NOT EXISTS studio_strategy_versions (
                        strategy_id TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        version INTEGER NOT NULL,
                        parent_version INTEGER,
                        source_view TEXT NOT NULL,
                        change_summary TEXT NOT NULL,
                        ir_json TEXT NOT NULL,
                        ir_hash TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        PRIMARY KEY (strategy_id, owner, version),
                        FOREIGN KEY (strategy_id, owner)
                            REFERENCES studio_strategies (strategy_id, owner)
                            ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS studio_strategy_experiments (
                        experiment_id TEXT NOT NULL,
                        strategy_id TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        strategy_version INTEGER NOT NULL,
                        kind TEXT NOT NULL,
                        label TEXT NOT NULL,
                        metrics_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        PRIMARY KEY (experiment_id, owner)
                    );

                    CREATE INDEX IF NOT EXISTS idx_studio_strategies_owner
                        ON studio_strategies (owner, updated_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_studio_experiments_owner_strategy
                        ON studio_strategy_experiments (owner, strategy_id, created_at DESC);
                    """)

    def ensure_owner_presets(self, owner: str) -> None:
        """Idempotently seed built-in presets for a tenant owner without cross-tenant sharing."""
        clean_owner = owner.strip()
        if not clean_owner:
            raise ValueError("owner 不能为空")
        with self._lock, self._connect() as conn:
            existing = {
                row["preset_key"]
                for row in conn.execute(
                    "SELECT preset_key FROM studio_strategies WHERE owner = ? AND preset_key IS NOT NULL",
                    (clean_owner,),
                ).fetchall()
            }
            now = _utc_now()
            for preset_key, preset_ir in BUILTIN_STRATEGY_PRESETS.items():
                if preset_key in existing:
                    continue
                ir_copy = deepcopy(preset_ir)
                ir_copy["strategy_id"] = preset_key
                normalized = normalize_strategy_ir(ir_copy)
                validation = validate_strategy_dag(normalized)
                if not validation["valid"]:
                    logger.error(
                        "builtin_preset_invalid preset=%s errors=%s",
                        preset_key,
                        validation["errors"],
                    )
                    continue
                ir_json = _canonical_json(normalized)
                conn.execute(
                    """
                    INSERT INTO studio_strategies
                        (strategy_id, owner, title, preset_key, current_version, lifecycle_stage, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        preset_key,
                        clean_owner,
                        normalized["title"],
                        preset_key,
                        1,
                        normalized["lifecycle_stage"],
                        now,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO studio_strategy_versions
                        (strategy_id, owner, version, parent_version, source_view, change_summary, ir_json, ir_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        preset_key,
                        clean_owner,
                        1,
                        None,
                        "preset",
                        "内置基准预设初始化",
                        ir_json,
                        _sha256_hex(ir_json),
                        now,
                    ),
                )

    def list_strategies(self, owner: str) -> dict[str, Any]:
        self.ensure_owner_presets(owner)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.strategy_id, s.title, s.preset_key, s.current_version,
                       s.lifecycle_stage, s.created_at, s.updated_at, v.ir_json
                FROM studio_strategies s
                JOIN studio_strategy_versions v
                  ON s.strategy_id = v.strategy_id
                 AND s.owner = v.owner
                 AND s.current_version = v.version
                WHERE s.owner = ?
                ORDER BY CASE WHEN s.preset_key IS NOT NULL THEN 0 ELSE 1 END, s.updated_at DESC
                """,
                (owner,),
            ).fetchall()
        items = []
        for row in rows:
            ir = json.loads(row["ir_json"])
            items.append(
                {
                    "strategy_id": row["strategy_id"],
                    "title": row["title"],
                    "preset_key": row["preset_key"],
                    "is_preset": bool(row["preset_key"]),
                    "current_version": row["current_version"],
                    "lifecycle_stage": row["lifecycle_stage"],
                    "lifecycle_label": LIFECYCLE_STAGE_LABELS.get(
                        row["lifecycle_stage"], row["lifecycle_stage"]
                    ),
                    "rebalance_freq": ir.get("rebalance_freq"),
                    "universe": ir.get("universe", []),
                    "node_count": len(ir.get("nodes", [])),
                    "edge_count": len(ir.get("edges", [])),
                    "has_reuse_provenance": bool(ir.get("reuse_provenance")),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            )
        return {
            "items": items,
            "presets": list(BUILTIN_STRATEGY_PRESETS.keys()),
            "total": len(items),
        }

    def create_strategy(
        self,
        owner: str,
        raw_ir: dict[str, Any] | None = None,
        *,
        fork_from_id: str | None = None,
        title_override: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_owner_presets(owner)
        if fork_from_id:
            source = self.get_strategy(owner, fork_from_id)
            base_ir = deepcopy(source["ir"])
            base_ir["strategy_id"] = (
                str(raw_ir.get("strategy_id") or "").strip() if isinstance(raw_ir, dict) else ""
            )
            base_ir["preset_key"] = None
            base_ir["version"] = 1
            base_ir["parent_version"] = None
            if title_override:
                base_ir["title"] = title_override.strip()
            else:
                base_ir["title"] = f"{base_ir['title']} (分支副本)"
            if isinstance(raw_ir, dict):
                for key, val in raw_ir.items():
                    if val is not None and key not in ("strategy_id", "version", "parent_version"):
                        base_ir[key] = val
            candidate = base_ir
        else:
            if not isinstance(raw_ir, dict):
                raise ValueError("创建策略必须提供 IR 定义或 fork_from_id")
            candidate = deepcopy(raw_ir)
            if title_override:
                candidate["title"] = title_override.strip()
            candidate["version"] = 1
            candidate["parent_version"] = None
            candidate["preset_key"] = None

        strategy_id = str(candidate.get("strategy_id") or "").strip() or f"stg_{uuid4().hex[:10]}"
        if not _ID_RE.match(strategy_id):
            raise ValueError(f"strategy_id 格式无效: {strategy_id!r}")
        candidate["strategy_id"] = strategy_id
        normalized = normalize_strategy_ir(candidate)
        validation = validate_strategy_dag(normalized)
        if not validation["valid"]:
            first = validation["errors"][0]
            raise ValueError(f"DAG 校验失败 [{first['code']}]: {first['message']}")

        now = _utc_now()
        ir_json = _canonical_json(normalized)
        with self._lock, self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM studio_strategies WHERE strategy_id = ? AND owner = ?",
                (strategy_id, owner),
            ).fetchone()
            if exists:
                raise ValueError(f"策略 {strategy_id} 已存在")
            conn.execute(
                """
                INSERT INTO studio_strategies
                    (strategy_id, owner, title, preset_key, current_version, lifecycle_stage, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    strategy_id,
                    owner,
                    normalized["title"],
                    normalized.get("preset_key"),
                    1,
                    normalized["lifecycle_stage"],
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO studio_strategy_versions
                    (strategy_id, owner, version, parent_version, source_view, change_summary, ir_json, ir_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    strategy_id,
                    owner,
                    1,
                    None,
                    "fork" if fork_from_id else "create",
                    f"从 {fork_from_id} 分叉创建" if fork_from_id else "新建策略 IR",
                    ir_json,
                    _sha256_hex(ir_json),
                    now,
                ),
            )
        logger.info("rsi_studio_strategy_created owner=%s strategy_id=%s", owner, strategy_id)
        return self.get_strategy(owner, strategy_id)

    def get_strategy(
        self, owner: str, strategy_id: str, *, version: int | None = None
    ) -> dict[str, Any]:
        self.ensure_owner_presets(owner)
        with self._connect() as conn:
            strat = conn.execute(
                "SELECT * FROM studio_strategies WHERE strategy_id = ? AND owner = ?",
                (strategy_id, owner),
            ).fetchone()
            if not strat:
                raise KeyError(strategy_id)
            target_version = version if version is not None else int(strat["current_version"])
            ver_row = conn.execute(
                """
                SELECT * FROM studio_strategy_versions
                WHERE strategy_id = ? AND owner = ? AND version = ?
                """,
                (strategy_id, owner, target_version),
            ).fetchone()
            if not ver_row:
                raise KeyError(f"{strategy_id}@v{target_version}")
            ir = json.loads(ver_row["ir_json"])

            parent_ir = None
            if ver_row["parent_version"] is not None:
                p_row = conn.execute(
                    """
                    SELECT ir_json FROM studio_strategy_versions
                    WHERE strategy_id = ? AND owner = ? AND version = ?
                    """,
                    (strategy_id, owner, int(ver_row["parent_version"])),
                ).fetchone()
                if p_row:
                    parent_ir = json.loads(p_row["ir_json"])

            hist_rows = conn.execute(
                """
                SELECT version, parent_version, source_view, change_summary, ir_hash, created_at
                FROM studio_strategy_versions
                WHERE strategy_id = ? AND owner = ?
                ORDER BY version DESC
                """,
                (strategy_id, owner),
            ).fetchall()
            history = [dict(r) for r in hist_rows]

            exp_rows = conn.execute(
                """
                SELECT experiment_id, strategy_version, kind, label, metrics_json, created_at
                FROM studio_strategy_experiments
                WHERE strategy_id = ? AND owner = ?
                ORDER BY created_at DESC
                LIMIT 50
                """,
                (strategy_id, owner),
            ).fetchall()
            experiments = [
                {
                    "experiment_id": r["experiment_id"],
                    "strategy_version": r["strategy_version"],
                    "kind": r["kind"],
                    "label": r["label"],
                    "metrics": json.loads(r["metrics_json"]),
                    "created_at": r["created_at"],
                }
                for r in exp_rows
            ]

        views = project_five_views(
            ir, parent_ir=parent_ir, experiments=experiments, history=history
        )
        return {
            "strategy": {
                "strategy_id": strat["strategy_id"],
                "title": strat["title"],
                "preset_key": strat["preset_key"],
                "current_version": strat["current_version"],
                "viewing_version": target_version,
                "lifecycle_stage": strat["lifecycle_stage"],
                "lifecycle_label": LIFECYCLE_STAGE_LABELS.get(
                    strat["lifecycle_stage"], strat["lifecycle_stage"]
                ),
                "created_at": strat["created_at"],
                "updated_at": strat["updated_at"],
            },
            "ir": ir,
            "views": views,
            "history": history,
            "experiments": experiments,
        }

    def patch_strategy(self, owner: str, strategy_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.get_strategy(owner, strategy_id)
        current_ir = current["ir"]
        new_ir, change_summary = apply_strategy_patch(current_ir, patch)
        source_view = str(patch.get("source_view") or "form").strip().lower()
        now = _utc_now()
        ir_json = _canonical_json(new_ir)
        ir_hash = _sha256_hex(ir_json)

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO studio_strategy_versions
                    (strategy_id, owner, version, parent_version, source_view, change_summary, ir_json, ir_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    strategy_id,
                    owner,
                    new_ir["version"],
                    new_ir["parent_version"],
                    source_view,
                    change_summary,
                    ir_json,
                    ir_hash,
                    now,
                ),
            )
            conn.execute(
                """
                UPDATE studio_strategies
                SET title = ?, current_version = ?, lifecycle_stage = ?, updated_at = ?
                WHERE strategy_id = ? AND owner = ?
                """,
                (
                    new_ir["title"],
                    new_ir["version"],
                    new_ir["lifecycle_stage"],
                    now,
                    strategy_id,
                    owner,
                ),
            )
        logger.info(
            "rsi_studio_strategy_patched owner=%s strategy_id=%s version=%s source_view=%s",
            owner,
            strategy_id,
            new_ir["version"],
            source_view,
        )
        return self.get_strategy(owner, strategy_id)

    def record_experiment(
        self,
        owner: str,
        strategy_id: str,
        *,
        kind: str,
        label: str,
        metrics: dict[str, Any],
    ) -> dict[str, Any]:
        current = self.get_strategy(owner, strategy_id)
        exp_id = f"exp_{uuid4().hex[:10]}"
        now = _utc_now()
        metrics_json = _canonical_json(metrics)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO studio_strategy_experiments
                    (experiment_id, strategy_id, owner, strategy_version, kind, label, metrics_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exp_id,
                    strategy_id,
                    owner,
                    current["ir"]["version"],
                    kind,
                    label[:200],
                    metrics_json,
                    now,
                ),
            )
        return {
            "experiment_id": exp_id,
            "strategy_id": strategy_id,
            "strategy_version": current["ir"]["version"],
            "kind": kind,
            "label": label[:200],
            "metrics": json.loads(metrics_json),
            "created_at": now,
        }
