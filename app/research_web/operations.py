"""Read-only, content-free operations projections over existing Research Web evidence."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import stat
import subprocess
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from core.observability import get_logger

from .client import RuntimeFailure
from .projection import project
from .report_workflows.models import WorkflowError
from .store import StoreError

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/operations")


def _window(value: str, start: date | None, end: date | None) -> tuple[float, float, dict]:
    today = datetime.now(UTC).date()
    if value == "custom":
        if start is None or end is None or start > end or (end - start).days > 366:
            raise ValueError("自定义日期范围非法")
        left, right = start, end
    else:
        days = {"today": 1, "7d": 7, "30d": 30}.get(value)
        if days is None:
            raise ValueError("时间范围非法")
        left, right = today - timedelta(days=days - 1), today
    return (
        datetime.combine(left, datetime.min.time(), tzinfo=UTC).timestamp(),
        datetime.combine(right + timedelta(days=1), datetime.min.time(), tzinfo=UTC).timestamp(),
        {"range": value, "start": left.isoformat(), "end": right.isoformat()},
    )


def _timestamp(value) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    # Native DSH events may use milliseconds; product index uses seconds.
    return value / 1000 if value > 10_000_000_000 else float(value)


async def _projections(service, start_at: float, end_at: float):
    semaphore = asyncio.Semaphore(4)

    async def load(row):
        if not start_at <= float(row.get("updated_at", 0)) < end_at:
            return None
        async with semaphore:
            try:
                detail = await service.detail(row["id"])
                entries = list(service.events.get(row["id"], {}).values())
                relevant = []
                for entry in entries:
                    event_time = _timestamp(entry.get("event", {}).get("time"))
                    if event_time is None or start_at <= event_time < end_at:
                        relevant.append(entry)
                return row, project(relevant), detail
            except (
                RuntimeFailure,
                StoreError,
                OSError,
                ValueError,
                KeyError,
                TypeError,
            ) as exc:
                log.warning(
                    "operations_session_projection_unavailable",
                    error_type=type(exc).__name__,
                )
                return None

    projected = await asyncio.gather(
        *(load(row) for row in service.store.data["sessions"].values())
    )
    return [item for item in projected if item is not None]


def _audit(service, start_at: float, end_at: float):
    return [
        item
        for item in service.store.data.get("operation_audit", [])
        if start_at <= float(item.get("at", 0)) < end_at
    ]


async def usage_projection(service, start_at, end_at, window, rows=None):
    rows = rows if rows is not None else await _projections(service, start_at, end_at)
    totals = {
        "input": 0,
        "output": 0,
        "total": 0,
        "known_sessions": 0,
        "unknown_sessions": 0,
    }
    models = Counter()
    statuses = Counter()
    turns = 0
    durations = []
    for row, view, _detail in rows:
        usage = view.get("usage") or {}
        if usage:
            totals["input"] += int(usage.get("input_tokens", 0))
            totals["output"] += int(usage.get("output_tokens", 0))
            totals["total"] += int(usage.get("tokens", 0))
            totals["known_sessions"] += 1
        else:
            totals["unknown_sessions"] += 1
        models[row.get("model") or "未知模型"] += 1
        statuses[view.get("status") or row.get("status") or "unknown"] += 1
        turns += sum(1 for message in view.get("messages", []) if message.get("role") == "user")
        if view.get("duration_ms") is not None:
            durations.append(view["duration_ms"])
    return {
        "window": window,
        "sessions": len(rows),
        "turns": turns,
        "average_duration_ms": round(sum(durations) / len(durations)) if durations else None,
        "tokens": {**totals, "known": totals["known_sessions"] > 0},
        "models": [{"model": name, "sessions": count} for name, count in models.most_common()],
        "outcomes": dict(statuses),
        "cost": {"status": "not_configured", "amount": None, "currency": None},
    }


async def tools_projection(service, start_at, end_at, window, rows=None):
    rows = rows if rows is not None else await _projections(service, start_at, end_at)
    calls = Counter()
    failures = Counter()
    durations = defaultdict(list)
    subagents = Counter()
    subagent_durations = []
    claw_tasks = 0
    running = []
    for row, view, detail in rows:
        if row.get("mode") == "claw":
            claw_tasks += 1
        if view.get("status") == "running":
            running.append({"session_id": row["id"], "title": row["title"], "mode": row["mode"]})
        for item in view.get("activities", []):
            name = item.get("title") or "未知工具"
            calls[name] += 1
            if item.get("status") == "failed":
                failures[name] += 1
            if item.get("duration_ms") is not None:
                durations[name].append(item["duration_ms"])
        # detail() enriches subagents, while project intentionally does not duplicate them.
        for agent in detail.get("subagents", []):
            subagents[agent.get("status", "unknown")] += 1
            if isinstance(agent.get("duration_ms"), (int, float)):
                subagent_durations.append(agent["duration_ms"])
    approvals = Counter(
        item.get("outcome", "unknown")
        for item in _audit(service, start_at, end_at)
        if item.get("kind") == "approval"
    )
    return {
        "window": window,
        "calls": sum(calls.values()),
        "tools": [
            {
                "name": name,
                "calls": count,
                "failures": failures[name],
                "average_duration_ms": (
                    round(sum(durations[name]) / len(durations[name])) if durations[name] else None
                ),
            }
            for name, count in calls.most_common()
        ],
        "approvals": {
            "approved": approvals["approved"],
            "denied": approvals["denied"],
            "cancelled": approvals["cancelled"],
            "historical_completeness": "从本版本起记录；此前决策为未知",
        },
        "claw_tasks": claw_tasks,
        "subagents": {
            "total": sum(subagents.values()),
            "outcomes": dict(subagents),
            "success_rate": (
                round(subagents["completed"] / sum(subagents.values()) * 100, 1)
                if subagents
                else None
            ),
            "failure_rate": (
                round(subagents["failed"] / sum(subagents.values()) * 100, 1) if subagents else None
            ),
            "average_duration_ms": (
                round(sum(subagent_durations) / len(subagent_durations))
                if subagent_durations
                else None
            ),
        },
        "running": running,
    }


def datahub_projection(service, start_at, end_at, window):
    manifests = []
    for row in service.store.data["sessions"].values():
        try:
            manifests.extend(service.datahub.list(row["id"]))
        except (StoreError, OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("operations_dataset_manifest_unavailable", error_type=type(exc).__name__)
    manifests = [
        item
        for item in manifests
        if start_at <= (datetime.fromisoformat(item["retrieved_at"]).timestamp()) < end_at
    ]
    outcomes = Counter(item.get("status", "unknown") for item in manifests)
    sources = Counter(item.get("provider") or item.get("source") or "unknown" for item in manifests)
    bytes_total = sum(
        int(file.get("size", 0))
        for item in manifests
        for file in item.get("files", [])
        if file.get("name") != "manifest.json"
    )
    audit = [item for item in _audit(service, start_at, end_at) if item.get("kind") == "datahub"]
    durations = [item["duration_ms"] for item in audit if isinstance(item.get("duration_ms"), int)]
    capabilities = Counter(item.get("capability", "unknown") for item in audit)
    recent_errors = [
        {
            "at": item["at"],
            "capability": item.get("capability", "unknown"),
            "source": item.get("source"),
            "failure_code": item.get("failure_code", "unknown"),
        }
        for item in reversed(audit)
        if item.get("outcome") == "failed"
    ][:5]
    catalog = service.datahub.catalog()
    return {
        "window": window,
        "calls": len(audit) if audit else len(manifests),
        "outcomes": dict(outcomes),
        "average_duration_ms": round(sum(durations) / len(durations)) if durations else None,
        "sources": [
            {"source": source, "snapshots": count} for source, count in sources.most_common()
        ],
        "capabilities": [
            {"capability": capability, "calls": count}
            for capability, count in capabilities.most_common()
        ],
        "recent_errors": recent_errors,
        "snapshots": {
            "count": len(manifests),
            "bytes": bytes_total,
            "rows": sum(item.get("row_count", 0) for item in manifests),
        },
        "readiness": catalog["summary"],
    }


def reports_projection(service, start_at, end_at, window):
    legacy_rows = [
        row
        for row in service.store.data.get("report_runs", {}).values()
        if start_at <= float(row.get("created_at", 0)) < end_at
    ]
    workflow_rows = []
    workflow_schedules = []
    manager = getattr(service, "report_workflows", None)
    if manager is not None:
        with manager.catalog._exclusive():
            workflow_rows = [
                dict(row)
                for row in manager.catalog.data.get("runs", {}).values()
                if start_at <= float(row.get("created_at", 0)) < end_at
            ]
            workflow_schedules = [
                dict(row.get("schedule") or {})
                for row in manager.catalog.data.get("workflows", {}).values()
            ]
    rows = [*legacy_rows, *workflow_rows]
    outcomes = Counter(row.get("status", "unknown") for row in rows)
    delivery = Counter(row.get("delivery_status", "unknown") for row in rows)
    projects = Counter(row.get("workflow_id") or row.get("project_id", "unknown") for row in rows)
    schedules = [
        row.get("schedule", {}) for row in service.store.data.get("report_projects", {}).values()
    ] + workflow_schedules
    return {
        "window": window,
        "runs": len(rows),
        "active": sum(
            row.get("status") in {"queued", "preparing_data", "running", "validating"}
            for row in rows
        ),
        "outcomes": dict(outcomes),
        "delivery": dict(delivery),
        "artifacts": sum(len(row.get("artifacts", [])) for row in rows),
        "artifact_bytes": sum(
            int(item.get("size", 0))
            for row in rows
            for item in row.get("artifacts", [])
            if isinstance(item, dict)
        ),
        "dataset_snapshots": sum(
            len(row.get("dataset_ids", [])) + bool(row.get("dataset_snapshot")) for row in rows
        ),
        "excel_refreshes": sum(len(row.get("refresh_manifests", [])) for row in rows),
        "subagents": sum(len(row.get("subagents", [])) for row in rows),
        "enabled_schedules": sum(bool(row.get("enabled")) for row in schedules),
        "projects": [
            {"project_id": project_id, "runs": count}
            for project_id, count in projects.most_common()
        ],
    }


def _managed_state(root: Path, role: str, port: int) -> dict:
    path = root.parent / "run" / f"{role}.json"
    state = None
    try:
        if path.is_file() and not path.is_symlink():
            candidate = json.loads(path.read_text())
            command = candidate.get("command")
            signature = candidate.get("signature")
            pid = candidate.get("pid")
            fingerprint = hashlib.sha256(
                json.dumps(command, ensure_ascii=False, separators=(",", ":")).encode()
            ).hexdigest()
            valid = (
                candidate.get("version") == 1
                and candidate.get("role") == role
                and candidate.get("port") == port
                and candidate.get("data_root") == str(root.resolve())
                and candidate.get("project_root") == str(Path(__file__).parents[2].resolve())
                and isinstance(command, list)
                and all(isinstance(item, str) for item in command)
                and candidate.get("fingerprint") == fingerprint
                and isinstance(signature, list)
                and signature
                and all(isinstance(item, str) for item in signature)
                and isinstance(pid, int)
                and pid > 1
            )
            if valid:
                os.kill(pid, 0)
                result = subprocess.run(
                    ["ps", "-p", str(pid), "-o", "command="],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if result.returncode == 0 and all(item in result.stdout for item in signature):
                    state = candidate
    except (
        OSError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
        subprocess.SubprocessError,
    ):
        state = None
        log.warning("operations_managed_state_unavailable", role=role)
    started = state.get("started_at") if state else None
    return {
        "id": role,
        "port": port,
        "process_running": state is not None,
        "pid": state.get("pid") if state else None,
        "started_at": started,
        "uptime_seconds": (
            max(0, round(time.time() - started)) if isinstance(started, (int, float)) else None
        ),
    }


async def services_projection(service):
    runtime = await service.runtime()
    web = _managed_state(service.store.root, "web", 8088)
    dsh = _managed_state(service.store.root, "runtime", 3081)
    # Serving this response is the Web health proof even when started outside rwb CLI.
    web.update(process_running=True, health_passed=True)
    dsh.update(health_passed=runtime.get("health_check_passed") is True)
    active = [
        {"session_id": row["id"], "title": row["title"], "mode": row["mode"]}
        for row in service.store.data["sessions"].values()
        if service.running.get(row["id"]) is True
    ]
    return {
        "services": [web, dsh],
        "runtime": {
            "model": runtime.get("model"),
            "connected": runtime.get("connected", False),
            "health_check_passed": runtime.get("health_check_passed", False),
            "version": runtime.get("version"),
            "last_successful_communication_at": runtime.get("last_successful_communication_at"),
        },
        "sse_connections": len(service.listeners),
        "running_research": active,
    }


def _measure(path: Path, *, include=None, exclude=None):
    count = size = recent = 0
    if not path.exists() or path.is_symlink():
        return {"files": 0, "bytes": 0, "last_24h_bytes": 0}
    cutoff = time.time() - 86400
    try:
        candidates = path.rglob("*") if path.is_dir() else [path]
        for item in candidates:
            if item.is_symlink() or not item.is_file():
                continue
            relative = item.relative_to(path) if path.is_dir() else Path(item.name)
            if include and not include(relative):
                continue
            if exclude and exclude(relative):
                continue
            stat = item.stat()
            count += 1
            size += stat.st_size
            if stat.st_mtime >= cutoff:
                recent += stat.st_size
    except OSError as exc:
        log.warning("operations_storage_scan_partial", error_type=type(exc).__name__)
    return {"files": count, "bytes": size, "last_24h_bytes": recent}


_OLD_LOG_AGE_SECONDS = 86400.0
_ALLOWED_LOG_AGE_HOURS = frozenset({24, 168, 720})
_CLEANABLE_PREVIEW_ITEM_LIMIT = 200
_CLEANABLE_CACHE_DIRS = (
    ("market_cache", "行情缓存", "market-cache"),
    ("calendar_cache", "日历缓存", "calendar_cache"),
)
CleanableCategoryId = Literal[
    "old_logs",
    "market_cache",
    "calendar_cache",
    "datasets",
    "report_workflow_history",
    "report_project_history",
]
_CLEANABLE_CATEGORY_SPECS: tuple[tuple[str, str, str, str, bool], ...] = (
    (
        "old_logs",
        "历史日志",
        "仅清理超过保留期的顶层旧 .log 文件，自动跳过活跃日志与基线 JSON",
        "safe",
        True,
    ),
    (
        "market_cache",
        "行情缓存",
        "可再生的本地行情缓存，清理后按需自动重建",
        "safe",
        True,
    ),
    (
        "calendar_cache",
        "日历缓存",
        "可再生的财经日历缓存，清理后按需自动重建",
        "safe",
        True,
    ),
    (
        "datasets",
        "历史数据集快照",
        "非运行中会话的 DataHub 冻结快照，清理后需重新查询获取",
        "caution",
        False,
    ),
    (
        "report_workflow_history",
        "报告 Workflow 历史运行与渲染产物",
        "仅清理已结束运行目录与 history 渲染文件，保留模板与版本定义",
        "caution",
        False,
    ),
    (
        "report_project_history",
        "报告项目历史产物",
        "仅清理项目 history 导出与预览文件，保留模板与版本定义",
        "caution",
        False,
    ),
)
_SAFE_DEFAULT_CATEGORIES = frozenset({"old_logs", "market_cache", "calendar_cache"})


def _has_symlink_between(anchor: Path, target: Path) -> bool:
    """Return True if anchor, target, or any intermediate path component is a symlink."""
    if anchor.is_symlink() or target.is_symlink():
        return True
    try:
        rel = target.relative_to(anchor)
    except ValueError:
        return True
    current = anchor
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _measure_entry_no_symlinks(path: Path) -> tuple[int, int, float]:
    """Measure non-symlink regular files under path without ever traversing symlinks."""
    try:
        st = path.lstat()
    except OSError:
        return 0, 0, 0.0
    if stat.S_ISLNK(st.st_mode):
        return 0, 0, 0.0
    if stat.S_ISREG(st.st_mode):
        return 1, st.st_size, st.st_mtime
    if not stat.S_ISDIR(st.st_mode):
        return 0, 0, 0.0
    files = 0
    total_bytes = 0
    latest_mtime = st.st_mtime
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            est = entry.stat(follow_symlinks=False)
                            if not stat.S_ISREG(est.st_mode):
                                continue
                            files += 1
                            total_bytes += est.st_size
                            latest_mtime = max(latest_mtime, est.st_mtime)
                    except OSError:
                        continue
        except OSError as exc:
            log.warning("operations_storage_measure_partial", error_type=type(exc).__name__)
    return files, total_bytes, latest_mtime


def _read_dataset_manifest_meta(dataset_dir: Path) -> tuple[str | None, str | None]:
    """Read only non-sensitive metadata fields (capability, provider) from manifest.json."""
    manifest = dataset_dir / "manifest.json"
    if manifest.is_symlink() or not manifest.is_file():
        return None, None
    try:
        if manifest.stat().st_size > 262144:
            return None, None
        raw = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None, None
        capability = raw.get("capability") or raw.get("tool_name") or raw.get("query_kind")
        provider = raw.get("provider") or raw.get("source")
        cap_text = (
            str(capability).strip()[:48]
            if isinstance(capability, str) and capability.strip()
            else None
        )
        prov_text = (
            str(provider).strip()[:32] if isinstance(provider, str) and provider.strip() else None
        )
        return cap_text, prov_text
    except (OSError, ValueError, TypeError):
        return None, None


def _snapshot_active_session_ids(service) -> frozenset[str]:
    running_map = getattr(service, "running", None)
    if not isinstance(running_map, dict):
        return frozenset()
    return frozenset(sid for sid, is_running in list(running_map.items()) if is_running is True)


def _collect_cleanable_catalog(
    service,
    *,
    min_log_age_hours: int = 24,
    include_caution: bool = True,
    active_session_ids: frozenset[str] | None = None,
    now: float | None = None,
) -> tuple[dict[str, dict], dict[str, list[dict]], int]:
    """Enumerate strictly allowlisted cleanable items across 6 categories without symlinks."""
    root = service.store.root
    ts = time.time() if now is None else float(now)
    cutoff = ts - max(1, int(min_log_age_hours)) * 3600.0
    items_by_id: dict[str, dict] = {}
    grouped: dict[str, list[dict]] = {spec[0]: [] for spec in _CLEANABLE_CATEGORY_SPECS}
    skipped_active_logs = 0

    def register(item: dict) -> None:
        items_by_id[item["id"]] = item
        grouped[item["category"]].append(item)

    # 1. Top-level old .log files under root.parent / "logs"
    logs_dir = root.parent / "logs"
    if logs_dir.exists() and not logs_dir.is_symlink() and logs_dir.is_dir():
        try:
            with os.scandir(logs_dir) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                            continue
                        if not entry.name.lower().endswith(".log"):
                            continue
                        st = entry.stat(follow_symlinks=False)
                        if st.st_mtime < cutoff:
                            register(
                                {
                                    "id": f"old_logs:{entry.name}",
                                    "category": "old_logs",
                                    "label": entry.name,
                                    "meta": "历史日志",
                                    "bytes": st.st_size,
                                    "files": 1,
                                    "modified_at": st.st_mtime,
                                    "path": Path(entry.path),
                                    "allowed_root": logs_dir,
                                    "is_dir": False,
                                }
                            )
                        else:
                            skipped_active_logs += 1
                    except OSError:
                        continue
        except OSError as exc:
            log.warning("operations_storage_cleanup_logs_partial", error_type=type(exc).__name__)

    # 2 & 3. Regenerable caches: market-cache & calendar_cache
    for cid, cat_label, rel_dir in _CLEANABLE_CACHE_DIRS:
        base = root / rel_dir
        if not base.exists() or base.is_symlink() or not base.is_dir():
            continue
        try:
            with os.scandir(base) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        entry_path = Path(entry.path)
                        if entry.is_file(follow_symlinks=False):
                            st = entry.stat(follow_symlinks=False)
                            register(
                                {
                                    "id": f"{cid}:{entry.name}",
                                    "category": cid,
                                    "label": entry.name,
                                    "meta": cat_label,
                                    "bytes": st.st_size,
                                    "files": 1,
                                    "modified_at": st.st_mtime,
                                    "path": entry_path,
                                    "allowed_root": base,
                                    "is_dir": False,
                                }
                            )
                        elif entry.is_dir(follow_symlinks=False):
                            files, size, mtime = _measure_entry_no_symlinks(entry_path)
                            if files > 0:
                                register(
                                    {
                                        "id": f"{cid}:{entry.name}",
                                        "category": cid,
                                        "label": entry.name,
                                        "meta": f"{cat_label} · {files} 个文件",
                                        "bytes": size,
                                        "files": files,
                                        "modified_at": mtime,
                                        "path": entry_path,
                                        "allowed_root": base,
                                        "is_dir": True,
                                    }
                                )
                    except OSError:
                        continue
        except OSError as exc:
            log.warning(
                "operations_storage_cleanup_scan_partial",
                category=cid,
                error_type=type(exc).__name__,
            )

    if not include_caution:
        for cat_items in grouped.values():
            cat_items.sort(key=lambda item: (-item["bytes"], -item["modified_at"], item["label"]))
        return items_by_id, grouped, skipped_active_logs

    # 4. Historical DataHub dataset snapshots under non-running sessions
    sessions_dir = root / "sessions"
    active_sids = (
        active_session_ids
        if active_session_ids is not None
        else _snapshot_active_session_ids(service)
    )
    raw_sessions = (getattr(service.store, "data", None) or {}).get("sessions", {})
    sessions_index = dict(list(raw_sessions.items())) if isinstance(raw_sessions, dict) else {}
    if sessions_dir.exists() and not sessions_dir.is_symlink() and sessions_dir.is_dir():
        try:
            with os.scandir(sessions_dir) as s_entries:
                for s_entry in s_entries:
                    try:
                        if s_entry.is_symlink() or not s_entry.is_dir(follow_symlinks=False):
                            continue
                        sid = s_entry.name
                        if sid in active_sids:
                            continue
                        inputs_dir = Path(s_entry.path) / "inputs"
                        if (
                            not inputs_dir.exists()
                            or inputs_dir.is_symlink()
                            or not inputs_dir.is_dir()
                        ):
                            continue
                        ds_root = inputs_dir / "datasets"
                        if (
                            not ds_root.exists()
                            or ds_root.is_symlink()
                            or not ds_root.is_dir()
                            or _has_symlink_between(root, ds_root)
                        ):
                            continue
                        session_row = (
                            sessions_index.get(sid) if isinstance(sessions_index, dict) else None
                        )
                        raw_title = (
                            str(session_row.get("title") or "").strip()[:28]
                            if isinstance(session_row, dict)
                            else ""
                        )
                        session_tag = raw_title or f"会话 {sid[:8]}"
                        with os.scandir(ds_root) as d_entries:
                            for d_entry in d_entries:
                                try:
                                    if d_entry.is_symlink() or not d_entry.is_dir(
                                        follow_symlinks=False
                                    ):
                                        continue
                                    did = d_entry.name
                                    d_path = Path(d_entry.path)
                                    if _has_symlink_between(root, d_path):
                                        continue
                                    files, size, mtime = _measure_entry_no_symlinks(d_path)
                                    if files <= 0:
                                        continue
                                    cap_text, prov_text = _read_dataset_manifest_meta(d_path)
                                    label = (
                                        f"{cap_text} · {did[:8]}"
                                        if cap_text
                                        else f"快照 {did[:12]}"
                                    )
                                    meta_parts = [session_tag]
                                    if prov_text:
                                        meta_parts.append(prov_text)
                                    meta_parts.append(f"{files} 个文件")
                                    register(
                                        {
                                            "id": f"datasets:{sid}:{did}",
                                            "category": "datasets",
                                            "session_id": sid,
                                            "label": label,
                                            "meta": " · ".join(meta_parts),
                                            "bytes": size,
                                            "files": files,
                                            "modified_at": mtime,
                                            "path": d_path,
                                            "allowed_root": ds_root,
                                            "anchor_root": root,
                                            "is_dir": True,
                                        }
                                    )
                                except OSError:
                                    continue
                    except OSError:
                        continue
        except OSError as exc:
            log.warning(
                "operations_storage_cleanup_scan_partial",
                category="datasets",
                error_type=type(exc).__name__,
            )

    # 5. Report workflow historical runs & history/ artifacts (NEVER draft/, versions/, catalog)
    wf_root = root / "report-workflows"
    if wf_root.exists() and not wf_root.is_symlink() and wf_root.is_dir():
        active_run_ids: set[str] = set()
        run_wf_names: dict[str, str] = {}
        workflow_runs_safe = True
        manager = getattr(service, "report_workflows", None)
        if manager is not None:
            try:
                with manager.catalog._exclusive():
                    for rid, row in list((manager.catalog.data.get("runs") or {}).items()):
                        if not isinstance(row, dict):
                            continue
                        if row.get("status") in {
                            "queued",
                            "preparing_data",
                            "running",
                            "validating",
                        }:
                            active_run_ids.add(str(rid))
                        wf_id = str(row.get("workflow_id") or "").strip()
                        if wf_id:
                            run_wf_names[str(rid)] = wf_id
            except (StoreError, WorkflowError, OSError, ValueError, TypeError, AttributeError):
                workflow_runs_safe = False
                log.warning("operations_storage_workflow_catalog_unavailable")

        runs_dir = wf_root / "runs"
        if (
            workflow_runs_safe
            and runs_dir.exists()
            and not runs_dir.is_symlink()
            and runs_dir.is_dir()
            and not _has_symlink_between(root, runs_dir)
        ):
            try:
                with os.scandir(runs_dir) as r_entries:
                    for r_entry in r_entries:
                        try:
                            if r_entry.is_symlink() or not r_entry.is_dir(follow_symlinks=False):
                                continue
                            rid = r_entry.name
                            if rid in active_run_ids:
                                continue
                            r_path = Path(r_entry.path)
                            files, size, mtime = _measure_entry_no_symlinks(r_path)
                            if files <= 0:
                                continue
                            wf_name = run_wf_names.get(rid)
                            label = (
                                f"运行记录 {wf_name} ({rid[:8]})"
                                if wf_name
                                else f"运行记录 {rid[:12]}"
                            )
                            register(
                                {
                                    "id": f"report_workflow_history:run:{rid}",
                                    "category": "report_workflow_history",
                                    "label": label,
                                    "meta": f"工作流运行目录 · {files} 个文件",
                                    "bytes": size,
                                    "files": files,
                                    "modified_at": mtime,
                                    "path": r_path,
                                    "allowed_root": runs_dir,
                                    "is_dir": True,
                                }
                            )
                        except OSError:
                            continue
            except OSError as exc:
                log.warning(
                    "operations_storage_cleanup_scan_partial",
                    category="report_workflow_history",
                    error_type=type(exc).__name__,
                )

        try:
            with os.scandir(wf_root) as wf_entries:
                for wf_entry in wf_entries:
                    try:
                        if (
                            wf_entry.is_symlink()
                            or not wf_entry.is_dir(follow_symlinks=False)
                            or wf_entry.name == "runs"
                        ):
                            continue
                        hist_dir = Path(wf_entry.path) / "history"
                        if not hist_dir.exists() or hist_dir.is_symlink() or not hist_dir.is_dir():
                            continue
                        with os.scandir(hist_dir) as h_entries:
                            for h_entry in h_entries:
                                try:
                                    if h_entry.is_symlink() or not h_entry.is_file(
                                        follow_symlinks=False
                                    ):
                                        continue
                                    st = h_entry.stat(follow_symlinks=False)
                                    register(
                                        {
                                            "id": (
                                                f"report_workflow_history:history:"
                                                f"{wf_entry.name}:{h_entry.name}"
                                            ),
                                            "category": "report_workflow_history",
                                            "label": f"{wf_entry.name} / {h_entry.name}",
                                            "meta": "工作流历史产物",
                                            "bytes": st.st_size,
                                            "files": 1,
                                            "modified_at": st.st_mtime,
                                            "path": Path(h_entry.path),
                                            "allowed_root": hist_dir,
                                            "is_dir": False,
                                        }
                                    )
                                except OSError:
                                    continue
                    except OSError:
                        continue
        except OSError as exc:
            log.warning(
                "operations_storage_cleanup_scan_partial",
                category="report_workflow_history",
                error_type=type(exc).__name__,
            )

    # 6. Legacy report project history/ files (NEVER versions/ or definitions)
    proj_root = root / "report-projects"
    if proj_root.exists() and not proj_root.is_symlink() and proj_root.is_dir():
        try:
            with os.scandir(proj_root) as p_entries:
                for p_entry in p_entries:
                    try:
                        if p_entry.is_symlink() or not p_entry.is_dir(follow_symlinks=False):
                            continue
                        hist_dir = Path(p_entry.path) / "history"
                        if not hist_dir.exists() or hist_dir.is_symlink() or not hist_dir.is_dir():
                            continue
                        with os.scandir(hist_dir) as h_entries:
                            for h_entry in h_entries:
                                try:
                                    if h_entry.is_symlink() or not h_entry.is_file(
                                        follow_symlinks=False
                                    ):
                                        continue
                                    st = h_entry.stat(follow_symlinks=False)
                                    register(
                                        {
                                            "id": (
                                                f"report_project_history:"
                                                f"{p_entry.name}:{h_entry.name}"
                                            ),
                                            "category": "report_project_history",
                                            "label": f"{p_entry.name} / {h_entry.name}",
                                            "meta": "报告项目历史产物",
                                            "bytes": st.st_size,
                                            "files": 1,
                                            "modified_at": st.st_mtime,
                                            "path": Path(h_entry.path),
                                            "allowed_root": hist_dir,
                                            "is_dir": False,
                                        }
                                    )
                                except OSError:
                                    continue
                    except OSError:
                        continue
        except OSError as exc:
            log.warning(
                "operations_storage_cleanup_scan_partial",
                category="report_project_history",
                error_type=type(exc).__name__,
            )

    for cat_items in grouped.values():
        cat_items.sort(key=lambda item: (-item["bytes"], -item["modified_at"], item["label"]))

    return items_by_id, grouped, skipped_active_logs


def _unlink_tree_no_follow(dir_path: Path) -> tuple[int, int]:
    """Delete regular non-symlink files inside dir_path using O_NOFOLLOW + dir_fd where available."""
    o_nofollow = getattr(os, "O_NOFOLLOW", 0)
    o_directory = getattr(os, "O_DIRECTORY", 0)
    removed_files = 0
    reclaimed_bytes = 0

    def _walk_fd(dir_fd: int) -> None:
        nonlocal removed_files, reclaimed_bytes
        entries_list: list[tuple[str, bool]] = []
        with os.scandir(dir_fd) as entries:
            for entry in entries:
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        entries_list.append((entry.name, True))
                    elif entry.is_file(follow_symlinks=False):
                        est = os.stat(entry.name, dir_fd=dir_fd, follow_symlinks=False)
                        if not stat.S_ISREG(est.st_mode):
                            continue
                        os.unlink(entry.name, dir_fd=dir_fd)
                        removed_files += 1
                        reclaimed_bytes += est.st_size
                except OSError as exc:
                    log.warning(
                        "operations_storage_cleanup_unlink_failed",
                        error_type=type(exc).__name__,
                    )
        for name, _is_sub in entries_list:
            sub_fd = None
            try:
                sub_fd = os.open(name, os.O_RDONLY | o_directory | o_nofollow, dir_fd=dir_fd)
                _walk_fd(sub_fd)
            except OSError as exc:
                log.warning(
                    "operations_storage_cleanup_scan_partial",
                    error_type=type(exc).__name__,
                )
            finally:
                if sub_fd is not None:
                    os.close(sub_fd)
            try:
                os.rmdir(name, dir_fd=dir_fd)
            except OSError:
                continue

    if (
        o_nofollow
        and o_directory
        and hasattr(os, "supports_dir_fd")
        and os.open in os.supports_dir_fd
    ):
        root_fd = None
        try:
            root_fd = os.open(str(dir_path), os.O_RDONLY | o_directory | o_nofollow)
            _walk_fd(root_fd)
        except OSError as exc:
            log.warning(
                "operations_storage_cleanup_scan_partial",
                error_type=type(exc).__name__,
            )
            return removed_files, reclaimed_bytes
        finally:
            if root_fd is not None:
                os.close(root_fd)
        try:
            if not dir_path.is_symlink() and dir_path.is_dir():
                dir_path.rmdir()
        except OSError:
            pass
        return removed_files, reclaimed_bytes

    # Portable fallback (e.g., Windows without O_NOFOLLOW/dir_fd)
    dirs_to_remove: list[Path] = []
    stack = [dir_path]
    resolved_base = dir_path.resolve()
    while stack:
        current = stack.pop()
        if current.is_symlink():
            continue
        try:
            if not current.resolve().is_relative_to(resolved_base):
                continue
        except OSError:
            continue
        dirs_to_remove.append(current)
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        ep = Path(entry.path)
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(ep)
                        elif entry.is_file(follow_symlinks=False):
                            est = entry.stat(follow_symlinks=False)
                            if not stat.S_ISREG(est.st_mode):
                                continue
                            ep.unlink()
                            removed_files += 1
                            reclaimed_bytes += est.st_size
                    except OSError as exc:
                        log.warning(
                            "operations_storage_cleanup_unlink_failed",
                            error_type=type(exc).__name__,
                        )
        except OSError as exc:
            log.warning("operations_storage_cleanup_scan_partial", error_type=type(exc).__name__)
    for directory in reversed(dirs_to_remove):
        try:
            if not directory.is_symlink() and directory.is_dir():
                directory.rmdir()
        except OSError:
            continue
    return removed_files, reclaimed_bytes


def _safe_delete_entry(
    path: Path,
    allowed_root: Path,
    *,
    anchor_root: Path | None = None,
    is_dir: bool,
) -> tuple[int, int]:
    """Delete a verified non-symlink file or directory strictly inside allowed_root and anchor."""
    anchor = anchor_root or allowed_root
    if (
        anchor.is_symlink()
        or not anchor.exists()
        or allowed_root.is_symlink()
        or not allowed_root.exists()
        or path.is_symlink()
        or _has_symlink_between(anchor, allowed_root)
        or _has_symlink_between(anchor, path)
    ):
        return 0, 0
    try:
        resolved_anchor = anchor.resolve()
        resolved_root = allowed_root.resolve()
        resolved_path = path.resolve()
    except OSError:
        return 0, 0
    if not resolved_root.is_relative_to(resolved_anchor):
        return 0, 0
    if resolved_path == resolved_root or not resolved_path.is_relative_to(resolved_root):
        return 0, 0

    if not is_dir:
        try:
            st = path.lstat()
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                return 0, 0
            path.unlink()
            return 1, st.st_size
        except OSError as exc:
            log.warning("operations_storage_cleanup_unlink_failed", error_type=type(exc).__name__)
            return 0, 0

    try:
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return 0, 0
    except OSError:
        return 0, 0
    return _unlink_tree_no_follow(path)


def cleanup_storage(
    service,
    *,
    scope: Literal["caches_only", "caches_and_logs"] = "caches_and_logs",
    categories: list[CleanableCategoryId] | None = None,
    item_ids: list[str] | None = None,
    min_log_age_hours: int = 24,
    active_session_ids: frozenset[str] | None = None,
    dry_run: bool = False,
) -> dict:
    items_by_id, grouped, skipped_active_logs = _collect_cleanable_catalog(
        service,
        min_log_age_hours=min_log_age_hours,
        include_caution=categories is not None or item_ids is not None,
        active_session_ids=active_session_ids,
    )

    selected_ids: list[str] = []
    seen: set[str] = set()
    rejected_item_ids_count = 0

    if categories is not None or item_ids is not None:
        for cid in categories or []:
            for entry in grouped.get(cid, []):
                eid = entry["id"]
                if eid not in seen:
                    seen.add(eid)
                    selected_ids.append(eid)
        for raw_id in item_ids or []:
            if raw_id in items_by_id:
                if raw_id not in seen:
                    seen.add(raw_id)
                    selected_ids.append(raw_id)
            else:
                rejected_item_ids_count += 1
    else:
        legacy_cats = (
            ("market_cache", "calendar_cache")
            if scope == "caches_only"
            else ("market_cache", "calendar_cache", "old_logs")
        )
        for cid in legacy_cats:
            for entry in grouped.get(cid, []):
                eid = entry["id"]
                if eid not in seen:
                    seen.add(eid)
                    selected_ids.append(eid)

    reclaimed_bytes = 0
    removed_files = 0
    removed_items = 0
    cleaned_cats: dict[str, int] = defaultdict(int)
    root = service.store.root
    logs_anchor = root.parent / "logs"
    for eid in selected_ids:
        entry = items_by_id[eid]
        cid = entry["category"]
        if cid == "datasets":
            sid = entry.get("session_id")
            if sid and (getattr(service, "running", None) or {}).get(sid) is True:
                rejected_item_ids_count += 1
                continue
        if dry_run:
            reclaimed_bytes += entry["bytes"]
            removed_files += entry["files"]
            removed_items += 1
            cleaned_cats[cid] += entry["bytes"]
            continue
        anchor = entry.get("anchor_root") or (logs_anchor if cid == "old_logs" else root)
        cnt, size = _safe_delete_entry(
            entry["path"],
            entry["allowed_root"],
            anchor_root=anchor,
            is_dir=bool(entry["is_dir"]),
        )
        if cnt > 0:
            removed_files += cnt
            reclaimed_bytes += size
            removed_items += 1
            cleaned_cats[cid] += size

    log.info(
        "operations_storage_cleanup_completed",
        scope=scope,
        categories=categories,
        selected_items=len(selected_ids),
        rejected_item_ids_count=rejected_item_ids_count,
        min_log_age_hours=min_log_age_hours,
        dry_run=dry_run,
        removed_items=removed_items,
        removed_files=removed_files,
        reclaimed_bytes=reclaimed_bytes,
    )
    return {
        "ok": True,
        "dry_run": dry_run,
        "scope": scope,
        "min_log_age_hours": min_log_age_hours,
        "reclaimed_bytes": reclaimed_bytes,
        "removed_files": removed_files,
        "removed_items": removed_items,
        "skipped_active_logs": skipped_active_logs,
        "rejected_item_ids_count": rejected_item_ids_count,
        "categories_cleaned": dict(cleaned_cats),
        "storage": storage_projection(
            service,
            min_log_age_hours=min_log_age_hours,
            active_session_ids=active_session_ids,
        ),
    }


def _serialize_cleanup_groups(
    grouped: dict[str, list[dict]], skipped_active_logs: int
) -> list[dict]:
    groups: list[dict] = []
    for cid, name, description, risk, default_selected in _CLEANABLE_CATEGORY_SPECS:
        entries = grouped.get(cid, [])
        preview = entries[:_CLEANABLE_PREVIEW_ITEM_LIMIT]
        groups.append(
            {
                "id": cid,
                "name": name,
                "description": description,
                "risk": risk,
                "default_selected": default_selected,
                "bytes": sum(item["bytes"] for item in entries),
                "files": sum(item["files"] for item in entries),
                "item_count": len(entries),
                "truncated_count": max(0, len(entries) - len(preview)),
                "skipped_active_logs": skipped_active_logs if cid == "old_logs" else 0,
                "items": [
                    {
                        "id": item["id"],
                        "label": item["label"],
                        "meta": item["meta"],
                        "bytes": item["bytes"],
                        "files": item["files"],
                        "modified_at": item["modified_at"],
                    }
                    for item in preview
                ],
            }
        )
    return groups


def storage_projection(
    service,
    *,
    include_items: bool = False,
    min_log_age_hours: int = 24,
    active_session_ids: frozenset[str] | None = None,
):
    root = service.store.root
    sessions = root / "sessions"
    categories = [
        (
            "attachments",
            "附件",
            sessions,
            lambda p: "inputs" in p.parts and "datasets" not in p.parts,
        ),
        ("datasets", "数据集", sessions, lambda p: "datasets" in p.parts),
        ("artifacts", "报告与产物", sessions, lambda p: "outputs" in p.parts),
        ("report_projects", "报告项目、模板与历史产物", root / "report-projects", None),
        (
            "report_workflows",
            "报告 Workflow、模板与运行产物",
            root / "report-workflows",
            None,
        ),
        ("logs", "日志", root.parent / "logs", None),
        ("dsh_source", "DSH 源码", root.parent / "dsh-source", None),
    ]
    _, grouped, skipped_active_logs = _collect_cleanable_catalog(
        service,
        min_log_age_hours=min_log_age_hours,
        include_caution=include_items,
        active_session_ids=active_session_ids,
    )
    safe_entries = [item for cid in _SAFE_DEFAULT_CATEGORIES for item in grouped.get(cid, [])]
    result = {
        "scope": str(root),
        "categories": [
            {"id": cid, "name": name, **_measure(path, include=predicate)}
            for cid, name, path, predicate in categories
        ],
        "cleanable": {
            "reclaimable_bytes": sum(item["bytes"] for item in safe_entries),
            "reclaimable_files": sum(item["files"] for item in safe_entries),
            "skipped_active_logs": skipped_active_logs,
        },
        "read_only": True,
    }
    if include_items:
        result["min_log_age_hours"] = min_log_age_hours
        result["cleanup_groups"] = _serialize_cleanup_groups(grouped, skipped_active_logs)
    return result


def _params(range_value, start, end):
    try:
        return _window(range_value, start, end)
    except ValueError as exc:
        raise StoreError(str(exc)) from exc


@router.get("/usage")
async def usage(
    request: Request,
    range_value: Literal["today", "7d", "30d", "custom"] = Query("7d", alias="range"),
    start: date | None = None,
    end: date | None = None,
):
    left, right, window = _params(range_value, start, end)
    return await usage_projection(request.app.state.research, left, right, window)


@router.get("/tools")
async def tools(
    request: Request,
    range_value: Literal["today", "7d", "30d", "custom"] = Query("7d", alias="range"),
    start: date | None = None,
    end: date | None = None,
):
    left, right, window = _params(range_value, start, end)
    return await tools_projection(request.app.state.research, left, right, window)


@router.get("/datahub")
async def datahub(
    request: Request,
    range_value: Literal["today", "7d", "30d", "custom"] = Query("7d", alias="range"),
    start: date | None = None,
    end: date | None = None,
):
    left, right, window = _params(range_value, start, end)
    return datahub_projection(request.app.state.research, left, right, window)


@router.get("/services")
async def services(request: Request):
    return await services_projection(request.app.state.research)


@router.get("/storage")
async def storage(
    request: Request,
    include_items: bool = Query(
        False, description="是否返回可清理分组下的逐条候选明细（默认 false）"
    ),
    min_log_age_hours: int = Query(
        24, description="历史日志清理的最小保留时长（小时，支持 24、168、720，默认 24）"
    ),
):
    if min_log_age_hours not in _ALLOWED_LOG_AGE_HOURS:
        raise StoreError("日志保留阈值仅支持 24、168 或 720 小时")
    service = request.app.state.research
    active_sids = _snapshot_active_session_ids(service)
    return await asyncio.to_thread(
        storage_projection,
        service,
        include_items=include_items,
        min_log_age_hours=min_log_age_hours,
        active_session_ids=active_sids,
    )


class StorageCleanupRequest(BaseModel):
    scope: Literal["caches_only", "caches_and_logs"] = "caches_and_logs"
    categories: list[CleanableCategoryId] | None = None
    item_ids: list[str] | None = Field(default=None, max_length=2000)
    min_log_age_hours: Literal[24, 168, 720] = 24
    dry_run: bool = False


@router.post("/storage/cleanup")
async def storage_cleanup(
    request: Request,
    payload: StorageCleanupRequest | None = None,
):
    if request.headers.get("X-Research-User-Action") != "?1":
        return JSONResponse(
            {
                "error": {
                    "code": "explicit_user_action_required",
                    "message": "清理缓存和历史日志需要显式用户操作确认。",
                }
            },
            status_code=403,
        )
    req = payload or StorageCleanupRequest()
    service = request.app.state.research
    active_sids = _snapshot_active_session_ids(service)
    return await asyncio.to_thread(
        cleanup_storage,
        service,
        scope=req.scope,
        categories=req.categories,
        item_ids=req.item_ids,
        min_log_age_hours=req.min_log_age_hours,
        active_session_ids=active_sids,
        dry_run=req.dry_run,
    )


@router.get("/summary")
async def summary(
    request: Request,
    range_value: Literal["today", "7d", "30d", "custom"] = Query("7d", alias="range"),
    start: date | None = None,
    end: date | None = None,
):
    left, right, window = _params(range_value, start, end)
    service = request.app.state.research
    rows = await _projections(service, left, right)
    return {
        "window": window,
        "usage": await usage_projection(service, left, right, window, rows),
        "tools": await tools_projection(service, left, right, window, rows),
        "datahub": datahub_projection(service, left, right, window),
        "reports": reports_projection(service, left, right, window),
        "services": await services_projection(service),
        "storage": storage_projection(service),
    }
