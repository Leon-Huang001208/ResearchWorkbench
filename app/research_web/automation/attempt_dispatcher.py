"""Explicit transport for existing revision-bound attempt histories only."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx

from core.observability import get_logger

from ..market_store import MarketStoreCancelled

log = get_logger(__name__)
RETRY_DELAYS = (5, 30, 120)


class AttemptDispatcher:
    """Retry delivery separately from the immutable research outcome."""

    def __init__(
        self,
        *,
        transport: Callable[[dict, dict], Awaitable[None]],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.transport = transport
        self.sleep = sleep

    async def deliver(
        self,
        run: dict,
        channel: dict,
        event: dict,
        *,
        checkpoint: Callable[[str], None] | None = None,
    ) -> dict:
        for attempt in range(1, len(RETRY_DELAYS) + 2):
            if checkpoint:
                checkpoint("sending")
            try:
                await self.transport(channel, event)
            except MarketStoreCancelled:
                raise
            except httpx.ConnectError:
                status = "not_sent"
            except Exception as exc:  # noqa: BLE001 - never replay an ambiguous transport failure.
                log.warning("automation_delivery_uncertain", error_type=type(exc).__name__)
                status = "unknown"
            else:
                status = "accepted"
            if checkpoint:
                checkpoint(status)
            log.info("automation_delivery_attempt", status=status, attempt=attempt)
            if status == "not_sent" and attempt <= len(RETRY_DELAYS):
                await self.sleep(RETRY_DELAYS[attempt - 1])
                continue
            return {
                "status": status,
                "attempts": attempt,
                "failure_code": {"unknown": "delivery_unknown", "not_sent": "delivery_failed"}.get(
                    status
                ),
            }
        raise RuntimeError("delivery_retry_state_invalid")
