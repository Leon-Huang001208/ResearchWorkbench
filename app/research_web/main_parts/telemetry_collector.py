"""Event-loop lag and process RSS/FD telemetry collector feeding ``RuntimeTelemetry``."""

from __future__ import annotations

import asyncio
import math
import os
import resource
import sys
import threading
import time
from collections import deque
from typing import Any

from core.observability import get_logger

from ..runtime_telemetry import RuntimeTelemetry, read_rss_memory

log = get_logger(__name__)


def _count_open_fds() -> int | None:
    """Count open file descriptors for the current process without external dependencies."""
    for fd_dir in ("/dev/fd", "/proc/self/fd"):
        try:
            if os.path.isdir(fd_dir):
                # Subtract 1 for the directory handle opened by os.listdir itself when present.
                entries = os.listdir(fd_dir)
                return max(0, len(entries) - 1)
        except OSError:
            continue
    return None


def _read_fd_limits() -> tuple[int | None, int | None]:
    """Read soft/hard RLIMIT_NOFILE bounds on POSIX platforms."""
    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        soft_val = None if soft < 0 else int(soft)
        hard_val = None if hard < 0 else int(hard)
        return soft_val, hard_val
    except (AttributeError, OSError, ValueError):
        return None, None


def read_process_resource_snapshot() -> dict[str, Any]:
    """Capture current process RSS memory, open FD count, FD limit, and thread count."""
    mem = read_rss_memory()
    open_fds = _count_open_fds()
    soft_limit, hard_limit = _read_fd_limits()
    fd_utilization: float | None = None
    if open_fds is not None and soft_limit is not None and soft_limit > 0:
        fd_utilization = round(open_fds / float(soft_limit), 6)
    return {
        "pid": os.getpid(),
        "platform": sys.platform,
        "rss_bytes": mem["rss_bytes"],
        "rss_mb": mem["rss_mb"],
        "open_fds": open_fds,
        "fd_soft_limit": soft_limit,
        "fd_hard_limit": hard_limit,
        "fd_utilization": fd_utilization,
        "active_threads": threading.active_count(),
    }


class RuntimeTelemetryCollector:
    """Lightweight event-loop lag + process RSS/FD collector feeding ``RuntimeTelemetry``."""

    def __init__(
        self,
        telemetry: RuntimeTelemetry,
        *,
        history_size: int = 120,
    ) -> None:
        self._telemetry = telemetry
        self._lock = threading.Lock()
        self._history: deque[dict[str, Any]] = deque(maxlen=max(8, int(history_size)))
        self._task: asyncio.Task[None] | None = None
        self._peak_rss_mb: float = 0.0
        self._peak_open_fds: int | None = None
        self._max_lag_ms: float | None = None

    def _record_sample(self, sample: dict[str, Any]) -> None:
        rss_mb = float(sample.get("rss_mb") or 0.0)
        open_fds = sample.get("open_fds")
        lag_ms = sample.get("event_loop_lag_ms")
        with self._lock:
            self._history.append(sample)
            self._peak_rss_mb = max(self._peak_rss_mb, rss_mb)
            if isinstance(open_fds, int):
                self._peak_open_fds = (
                    open_fds if self._peak_open_fds is None else max(self._peak_open_fds, open_fds)
                )
            if isinstance(lag_ms, (int, float)) and math.isfinite(lag_ms):
                val = float(lag_ms)
                self._max_lag_ms = val if self._max_lag_ms is None else max(self._max_lag_ms, val)

    def sample_resources_sync(self) -> dict[str, Any]:
        """Collect a synchronous RSS/FD/thread sample without waiting on an event loop."""
        sample = {
            **read_process_resource_snapshot(),
            "event_loop_lag_ms": None,
            "monotonic_ts": round(time.monotonic(), 3),
        }
        self._record_sample(sample)
        return sample

    async def sample_once(self, interval_seconds: float = 0.05) -> dict[str, Any]:
        """Measure one event-loop lag tick, feed ``RuntimeTelemetry``, and capture RSS/FD."""
        interval = max(0.005, float(interval_seconds))
        started = time.perf_counter()
        await asyncio.sleep(interval)
        actual = time.perf_counter() - started
        lag_ms = round(max(0.0, (actual - interval) * 1000.0), 3)
        self._telemetry.record_event_loop_lag(lag_ms)
        sample = {
            **read_process_resource_snapshot(),
            "event_loop_lag_ms": lag_ms,
            "monotonic_ts": round(time.monotonic(), 3),
        }
        self._record_sample(sample)
        return sample

    def start(self, interval_seconds: float | None = None) -> None:
        """Start periodic background RSS/FD + event-loop lag sampling."""
        if self._task is not None and not self._task.done():
            return
        if interval_seconds is None:
            raw = os.environ.get("RWB_TELEMETRY_RESOURCE_PROBE_SECONDS", "5.0").strip()
            try:
                interval = float(raw)
            except ValueError:
                interval = 5.0
        else:
            interval = float(interval_seconds)
        if not math.isfinite(interval) or interval <= 0.0:
            return
        interval = max(0.05, min(interval, 60.0))

        async def _collector_loop() -> None:
            try:
                while True:
                    await self.sample_once(interval)
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001 - telemetry collector must never crash app
                log.warning("runtime_telemetry_collector_stopped", error_type=type(exc).__name__)

        self._task = asyncio.create_task(_collector_loop(), name="rwb-runtime-telemetry-collector")

    async def stop(self) -> None:
        """Cancel and await the background resource & lag collector cleanly."""
        task = self._task
        self._task = None
        if task is None:
            return
        if not task.done():
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def snapshot(self) -> dict[str, Any]:
        """Return current process RSS/FD/thread telemetry and bounded collector summary."""
        current = read_process_resource_snapshot()
        with self._lock:
            samples = len(self._history)
            latest_lag = self._history[-1].get("event_loop_lag_ms") if self._history else None
            peak_rss = max(self._peak_rss_mb, float(current["rss_mb"]))
            peak_fds = self._peak_open_fds
            if isinstance(current["open_fds"], int):
                peak_fds = (
                    current["open_fds"]
                    if peak_fds is None
                    else max(peak_fds, int(current["open_fds"]))
                )
            max_lag = self._max_lag_ms
        return {
            **current,
            "collector_samples": samples,
            "peak_rss_mb": round(peak_rss, 2),
            "peak_open_fds": peak_fds,
            "latest_lag_ms": latest_lag,
            "max_lag_ms": max_lag,
        }

    def combined_snapshot(self) -> dict[str, Any]:
        """Return ``RuntimeTelemetry.snapshot()`` enriched with live ``process_resources``."""
        base = self._telemetry.snapshot()
        base["process_resources"] = self.snapshot()
        return base
