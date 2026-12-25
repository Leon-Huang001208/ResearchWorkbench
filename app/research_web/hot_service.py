"""Bounded lazy Host bridge; local services/hot runtime has been retired."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from threading import Lock

from core.observability import get_logger

log = get_logger(__name__)


class HotWebError(RuntimeError):
    """Stable, content-free HTTP error."""

    def __init__(self, code: str, message: str, status_code: int = 503):
        super().__init__(message)
        self.code, self.status = code, status_code


class HotWebService:
    def __init__(
        self,
        project: Path,
        home: Path,
        *,
        manager_factory=None,
        capacity: int = 4,
        deadline: float = 20,
    ):
        self.project, self.home = project, home
        self._manager_factory = manager_factory
        self._manager_instance = None
        self._manager_lock = Lock()
        self._capacity = asyncio.Semaphore(capacity)
        self._deadline = deadline
        self._inflight: set[asyncio.Task] = set()
        self._closed = False

    def _manager(self):
        with self._manager_lock:
            if self._manager_instance is None:
                if self._manager_factory is None:
                    raise HotWebError(
                        "hot_local_runtime_removed",
                        "本地 Hot 运行时已下线，请使用远程热点与情报中心。",
                        503,
                    )
                self._manager_instance = self._manager_factory()
        return self._manager_instance

    def _perform(self, operation: str, args: tuple):
        if operation == "status" and not (self.home / "hot" / "process.json").exists():
            return {"enabled": False, "state": "disabled", "service": "stopped"}
        if self._manager_factory is None:
            raise HotWebError(
                "hot_local_runtime_removed",
                "本地 Hot 运行时已下线，请使用远程热点与情报中心。",
                503,
            )
        if operation == "brief_docx":
            from .hot_documents import brief_docx, retain_brief_docx

            saved = self._manager().brief_detail(*args)
            try:
                data = brief_docx(saved)
                retain_brief_docx(self.home, saved, data)
            except Exception:  # noqa: BLE001 - docx renderer errors are isolated
                raise HotWebError("hot_docx_render_failed", "简报导出失败。") from None
            return {
                "briefId": saved["briefId"],
                "version": saved["version"],
                "contentHash": saved["contentHash"],
                "data": data,
                "artifactHash": hashlib.sha256(data).hexdigest(),
            }
        allowed = {
            "status",
            "configuration",
            "configure",
            "channels",
            "events",
            "event_detail",
            "sources",
            "configure_channel",
            "correct_event",
            "configure_source",
            "start",
            "stop",
            "restart",
            "periodic_plans",
            "periodic_runs",
            "periodic_report",
            "configure_periodic_plan",
            "follows",
            "configure_follow",
            "briefs",
            "brief_detail",
            "brief_export",
            "create_brief",
            "research_run",
            "research_evidence",
            "prepare_research_run",
            "advance_research_run",
            "research_model",
        }
        if operation not in allowed:
            raise HotWebError("hot_web_operation_invalid", "请求格式或范围不正确。", 400)
        return getattr(self._manager(), operation)(*args)

    async def call(self, operation: str, *args, request_id: str | None = None):
        if self._closed:
            raise HotWebError("hot_host_closed", "热点服务桥接已关闭。")
        try:
            await asyncio.wait_for(self._capacity.acquire(), timeout=0.1)
        except TimeoutError:
            raise HotWebError("hot_host_busy", "热点请求较多，请稍后重试。") from None
        if self._closed:
            self._capacity.release()
            raise HotWebError("hot_host_closed", "热点服务桥接已关闭。")
        task = asyncio.create_task(asyncio.to_thread(self._perform, operation, args))
        self._inflight.add(task)

        def finished(completed):
            self._inflight.discard(completed)
            self._capacity.release()
            # Consume late exceptions without logging inputs or backend diagnostics.
            if not completed.cancelled() and completed.exception() is not None:
                log.warning("hot_host_operation_failed")

        task.add_done_callback(finished)
        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout=self._deadline)
        except TimeoutError:
            log.warning("hot_host_deadline")
            if request_id:
                return {
                    "state": "outcome_unknown",
                    "code": "hot_host_outcome_unknown",
                    "requestId": request_id,
                }
            raise HotWebError("hot_host_timeout", "热点服务响应超时，基础研究仍可使用。") from None
        except HotWebError:
            raise
        except (OSError, ValueError, TypeError, KeyError):
            raise HotWebError("hot_host_unavailable", "热点服务暂时不可用。") from None
        except Exception:  # noqa: BLE001 - hot faults never leak raw diagnostics
            log.warning("hot_host_backend_failed")
            raise HotWebError("hot_host_unavailable", "热点服务暂时不可用。") from None

    async def close(self):
        self._closed = True
        # Stop admitting requests, not the independently managed Hot daemon.
        if self._inflight:
            await asyncio.wait(set(self._inflight), timeout=2)
