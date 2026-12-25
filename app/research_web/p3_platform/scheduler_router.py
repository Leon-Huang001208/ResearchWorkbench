"""R26.5 Unified Scheduler Plane & Multi-Device Capability Router (fail-closed)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from . import PlatformV3Error

log = get_logger(__name__)

VALID_HOST_TYPES = frozenset({"macos_mini", "windows_workstation", "linux_worker", "docker_worker"})
VALID_NODE_STATUSES = frozenset({"online", "offline", "draining"})
VALID_PRIORITIES = frozenset({"P0", "P1", "P2", "P3", "P4", "P5"})


def _parse_utc(raw: str | datetime | None) -> datetime:
    if raw is None:
        return datetime.now(UTC)
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise PlatformV3Error("无效时间戳格式", code="invalid_timestamp", status=400) from exc
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


class SchedulerCapabilityRouter:
    """Unified multi-device control plane and fail-closed capability router."""

    def __init__(self, root: Path) -> None:
        self.db_path = Path(root) / "scheduler_router.sqlite3"

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS host_nodes (
                node_id TEXT PRIMARY KEY,
                host_type TEXT NOT NULL,
                capabilities_json TEXT NOT NULL,
                status TEXT NOT NULL,
                last_heartbeat_at TEXT NOT NULL,
                heartbeat_ttl_seconds INTEGER NOT NULL,
                current_load REAL NOT NULL,
                max_concurrency INTEGER NOT NULL,
                active_tasks INTEGER NOT NULL,
                allowed_data_scopes_json TEXT NOT NULL,
                metadata_json TEXT NOT NULL
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS routing_audit (
                decision_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                task_type TEXT NOT NULL,
                priority TEXT NOT NULL,
                required_capabilities_json TEXT NOT NULL,
                routed INTEGER NOT NULL,
                selected_node_id TEXT,
                error_code TEXT,
                decided_at TEXT NOT NULL
            )
            """)
        return conn

    def register_node(
        self,
        *,
        node_id: str,
        host_type: str,
        capabilities: list[str],
        status: str = "online",
        heartbeat_at: str | datetime | None = None,
        heartbeat_ttl_seconds: int = 120,
        current_load: float = 0.0,
        max_concurrency: int = 4,
        active_tasks: int = 0,
        allowed_data_scopes: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        nid = node_id.strip()
        if not nid:
            raise PlatformV3Error("node_id 不能为空", code="invalid_node_id", status=400)
        if host_type not in VALID_HOST_TYPES:
            raise PlatformV3Error(
                f"不支持的宿主类型: {host_type}", code="invalid_host_type", status=400
            )
        if status not in VALID_NODE_STATUSES:
            raise PlatformV3Error(
                f"不支持的节点状态: {status}", code="invalid_node_status", status=400
            )
        if heartbeat_ttl_seconds < 1:
            raise PlatformV3Error("heartbeat_ttl_seconds 必须 >= 1", code="invalid_ttl")
        if not (0.0 <= float(current_load) <= 1.0):
            raise PlatformV3Error("current_load 必须在 [0, 1]", code="invalid_load")
        if max_concurrency < 1 or active_tasks < 0:
            raise PlatformV3Error("并发配额或活跃任务数非法", code="invalid_concurrency")

        caps = sorted({c.strip() for c in capabilities if c and c.strip()})
        scopes = sorted({s.strip() for s in (allowed_data_scopes or []) if s and s.strip()})
        hb = _iso_utc(_parse_utc(heartbeat_at))

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO host_nodes (
                    node_id, host_type, capabilities_json, status, last_heartbeat_at,
                    heartbeat_ttl_seconds, current_load, max_concurrency, active_tasks,
                    allowed_data_scopes_json, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    nid,
                    host_type,
                    json.dumps(caps, ensure_ascii=False),
                    status,
                    hb,
                    int(heartbeat_ttl_seconds),
                    round(float(current_load), 4),
                    int(max_concurrency),
                    int(active_tasks),
                    json.dumps(scopes, ensure_ascii=False),
                    json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
                ),
            )
        return {
            "node_id": nid,
            "host_type": host_type,
            "capabilities": caps,
            "status": status,
            "last_heartbeat_at": hb,
            "heartbeat_ttl_seconds": int(heartbeat_ttl_seconds),
            "current_load": round(float(current_load), 4),
            "max_concurrency": int(max_concurrency),
            "active_tasks": int(active_tasks),
            "allowed_data_scopes": scopes,
            "metadata": metadata or {},
        }

    def list_nodes(self, *, as_of: str | datetime | None = None) -> list[dict[str, Any]]:
        if not self.db_path.exists():
            return []
        now = _parse_utc(as_of)
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM host_nodes ORDER BY node_id ASC").fetchall()

        nodes: list[dict[str, Any]] = []
        for row in rows:
            hb = _parse_utc(row["last_heartbeat_at"])
            age_seconds = max(0.0, (now - hb).total_seconds())
            stale = age_seconds > float(row["heartbeat_ttl_seconds"])
            stored_status = row["status"]
            if stored_status == "online" and stale:
                effective = "stale_offline"
            else:
                effective = stored_status
            nodes.append(
                {
                    "node_id": row["node_id"],
                    "host_type": row["host_type"],
                    "capabilities": json.loads(row["capabilities_json"]),
                    "status": stored_status,
                    "effective_status": effective,
                    "last_heartbeat_at": row["last_heartbeat_at"],
                    "heartbeat_ttl_seconds": row["heartbeat_ttl_seconds"],
                    "heartbeat_age_seconds": round(age_seconds, 2),
                    "heartbeat_fresh": not stale,
                    "current_load": row["current_load"],
                    "max_concurrency": row["max_concurrency"],
                    "active_tasks": row["active_tasks"],
                    "allowed_data_scopes": json.loads(row["allowed_data_scopes_json"]),
                    "metadata": json.loads(row["metadata_json"]),
                }
            )
        return nodes

    def route_task(
        self,
        *,
        task_id: str,
        task_type: str,
        required_capabilities: list[str],
        priority: str = "P3",
        preferred_host_type: str | None = None,
        required_data_scope: str | None = None,
        as_of: str | datetime | None = None,
        record_audit: bool = True,
    ) -> dict[str, Any]:
        tid = task_id.strip()
        if not tid or not task_type.strip():
            raise PlatformV3Error("task_id 与 task_type 不能为空", code="invalid_task", status=400)
        if priority not in VALID_PRIORITIES:
            raise PlatformV3Error("priority 必须为 P0-P5", code="invalid_priority", status=400)
        req_caps = sorted({c.strip() for c in required_capabilities if c and c.strip()})
        if not req_caps:
            raise PlatformV3Error(
                "required_capabilities 不能为空", code="missing_required_capabilities", status=400
            )
        if preferred_host_type is not None and preferred_host_type not in VALID_HOST_TYPES:
            raise PlatformV3Error("preferred_host_type 无效", code="invalid_host_type", status=400)

        now = _parse_utc(as_of)
        nodes = self.list_nodes(as_of=now)

        eligible: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        offline_capable: list[str] = []

        for node in nodes:
            node_caps = set(node["capabilities"])
            missing_caps = sorted(set(req_caps) - node_caps)
            reasons: list[str] = []
            if missing_caps:
                reasons.append("missing_capabilities")
            if node["effective_status"] == "stale_offline":
                reasons.append("heartbeat_stale")
            elif node["effective_status"] != "online":
                reasons.append(f"node_{node['effective_status']}")
            if node["active_tasks"] >= node["max_concurrency"]:
                reasons.append("at_capacity")
            if required_data_scope and required_data_scope not in set(node["allowed_data_scopes"]):
                reasons.append("data_scope_denied")

            if not missing_caps and node["effective_status"] != "online":
                offline_capable.append(node["node_id"])

            if reasons:
                rejected.append(
                    {
                        "node_id": node["node_id"],
                        "host_type": node["host_type"],
                        "effective_status": node["effective_status"],
                        "reasons": reasons,
                        "missing_capabilities": missing_caps,
                    }
                )
            else:
                eligible.append(node)

        decision_id = f"route-{uuid4().hex[:16]}"
        decided_at = _iso_utc(now)

        if not eligible:
            # Fail closed: never misroute or fabricate execution!
            result = {
                "decision_id": decision_id,
                "task_id": tid,
                "task_type": task_type.strip(),
                "priority": priority,
                "required_capabilities": req_caps,
                "routed": False,
                "fail_closed": True,
                "error_code": "host_capability_unavailable",
                "selected_node_id": None,
                "selected_host_type": None,
                "offline_capable_nodes": offline_capable,
                "rejected_nodes": rejected,
                "decided_at": decided_at,
                "message": "所需平台能力当前无在线可用节点，已按 fail-closed 拒绝派发",
            }
            log.warning(
                "p3_scheduler_route_fail_closed",
                task_id=tid,
                required_capabilities=req_caps,
                offline_capable_count=len(offline_capable),
            )
        else:
            eligible.sort(
                key=lambda n: (
                    0 if (preferred_host_type and n["host_type"] == preferred_host_type) else 1,
                    float(n["current_load"]),
                    n["active_tasks"] / max(1, n["max_concurrency"]),
                    n["node_id"],
                )
            )
            chosen = eligible[0]
            result = {
                "decision_id": decision_id,
                "task_id": tid,
                "task_type": task_type.strip(),
                "priority": priority,
                "required_capabilities": req_caps,
                "routed": True,
                "fail_closed": False,
                "error_code": None,
                "selected_node_id": chosen["node_id"],
                "selected_host_type": chosen["host_type"],
                "eligible_count": len(eligible),
                "offline_capable_nodes": offline_capable,
                "rejected_nodes": rejected,
                "decided_at": decided_at,
                "message": "已路由至具备所需能力的在线节点",
            }

        if record_audit:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO routing_audit (
                        decision_id, task_id, task_type, priority, required_capabilities_json,
                        routed, selected_node_id, error_code, decided_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        decision_id,
                        tid,
                        task_type.strip(),
                        priority,
                        json.dumps(req_caps, ensure_ascii=False),
                        1 if result["routed"] else 0,
                        result["selected_node_id"],
                        result["error_code"],
                        decided_at,
                    ),
                )
        return result


__all__ = ["SchedulerCapabilityRouter"]
