"""Independent Automation delivery attempts with stable signed webhook events."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable
from typing import Any

from core.observability import get_logger

from ..market_store import MarketStoreCancelled

log = get_logger(__name__)
RETRY_DELAYS = (5, 30, 120)


def signed_webhook(body: dict[str, Any], event_id: str, timestamp: int, secret: str) -> dict:
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    signature = hmac.new(
        secret.encode("utf-8"),
        f"{event_id}.{timestamp}.{canonical}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return {
        "body": canonical,
        "headers": {
            "Content-Type": "application/json",
            "X-Research-Event-Id": event_id,
            "X-Research-Timestamp": str(timestamp),
            "X-Research-Signature": f"sha256={signature}",
        },
    }


class BeforeSendError(Exception):
    """Connection setup failed before any HTTP request was attempted."""


class DeliveryDispatcher:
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
        before_attempt: Callable[[int], dict] | None = None,
        before_business: Callable[[], dict] | None = None,
        on_unsent: Callable[[bool], None] | None = None,
    ) -> dict:
        for attempt in range(1, len(RETRY_DELAYS) + 2):
            if before_attempt is not None:
                channel = before_attempt(attempt)
            guarded = getattr(self.transport, "deliver_guarded", None)
            try:
                if guarded is not None:
                    await guarded(channel, event, before_business)
                else:
                    await self.transport(channel, event)
                log.info(
                    "automation_delivery_succeeded",
                    status="delivered",
                    attempt=attempt,
                )
                return {"status": "delivered", "attempts": attempt, "failure_code": None}
            except MarketStoreCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - transports expose backend errors.
                if getattr(exc, "code", None) == "smtp_partial_refusal":
                    log.warning("automation_smtp_partial_refusal", attempt=attempt)
                    return {
                        "status": "failed",
                        "attempts": attempt,
                        "failure_code": "smtp_partial_refusal",
                    }
                if (before_attempt is not None or guarded is not None) and not isinstance(
                    exc, BeforeSendError
                ):
                    log.warning(
                        "automation_delivery_unconfirmed",
                        attempt=attempt,
                        error_type=type(exc).__name__,
                    )
                    return {
                        "status": "unknown",
                        "attempts": attempt,
                        "failure_code": "delivery_unconfirmed",
                    }
                log.warning(
                    "automation_delivery_attempt_failed",
                    status="retrying" if attempt <= len(RETRY_DELAYS) else "failed",
                    error_type=type(exc).__name__,
                    attempt=attempt,
                )
                exhausted = attempt > len(RETRY_DELAYS)
                if on_unsent is not None and isinstance(exc, BeforeSendError):
                    on_unsent(exhausted)
                if exhausted:
                    return {
                        "status": "failed",
                        "attempts": attempt,
                        "failure_code": "delivery_failed",
                    }
                await self.sleep(RETRY_DELAYS[attempt - 1])
        raise RuntimeError("delivery_retry_state_invalid")
