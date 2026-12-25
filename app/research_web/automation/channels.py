"""Delivery-channel metadata with operational configuration in private storage."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import smtplib
import ssl
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import keyring.errors

from core.observability import get_logger

from ..credential_backend import default_credential_backend
from .delivery import BeforeSendError
from .models import AutomationError, DeliveryChannelPut
from .transport import DeliveryTransport

log = get_logger(__name__)
KEYRING_SERVICE = "ResearchWorkbench.Delivery"
_IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")
TEST_RATE_LIMIT_MAX = 5
TEST_RATE_LIMIT_WINDOW_SECONDS = 60.0
TEST_IDEMPOTENCY_WINDOW_SECONDS = 300.0
MAX_IDEMPOTENCY_RECEIPTS = 256
MAX_RATE_LIMIT_CHANNELS = 256


def _channel_digest(channel_id: str) -> str:
    return hashlib.sha256(channel_id.encode()).hexdigest()[:16]


def _safe_endpoint(value: str) -> str:
    parsed = urlsplit(value)
    try:
        literal = ipaddress.ip_address(parsed.hostname or "")
    except ValueError:
        literal = None
    loopback = literal is not None and literal.is_loopback
    if parsed.username or parsed.password or not parsed.hostname or parsed.fragment:
        raise AutomationError("交付地址格式不安全", "delivery_endpoint_invalid", 422)
    if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
        raise AutomationError(
            "交付地址必须使用 HTTPS 或字面 loopback", "delivery_endpoint_invalid", 422
        )
    return value


class DeliveryChannelStore:
    def __init__(
        self,
        store,
        *,
        keyring_backend=None,
        monotonic_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.keyring = default_credential_backend() if keyring_backend is None else keyring_backend
        self._monotonic = monotonic_clock
        self._test_timestamps: OrderedDict[str, deque[float]] = OrderedDict()
        self._idempotency_receipts: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.store.data.setdefault("delivery_channels", {})

    _validated_endpoint = staticmethod(_safe_endpoint)

    @staticmethod
    def _account(channel_id: str, revision: str | None = None) -> str:
        base = f"channel:{channel_id}:configuration"
        return f"{base}:{revision}" if revision else base

    @staticmethod
    def _validate_idempotency_key(idempotency_key: str | None) -> str | None:
        if idempotency_key is None:
            return None
        if not isinstance(idempotency_key, str) or not _IDEMPOTENCY_PATTERN.fullmatch(
            idempotency_key
        ):
            raise AutomationError("幂等键格式不正确", "delivery_idempotency_key_invalid", 400)
        return idempotency_key

    def _record_idempotency(
        self, key: str, operation: str, channel_id: str, result: dict[str, Any], recorded_at: float
    ) -> None:
        self._idempotency_receipts[key] = {
            "operation": operation,
            "channel_id": channel_id,
            "result": dict(result),
            "recorded_at": recorded_at,
        }
        self._idempotency_receipts.move_to_end(key)
        while len(self._idempotency_receipts) > MAX_IDEMPOTENCY_RECEIPTS:
            self._idempotency_receipts.popitem(last=False)

    def list(self) -> dict:
        rows = sorted(
            self.store.data["delivery_channels"].values(),
            key=lambda item: (item["name"].casefold(), item["id"]),
        )
        return {"items": [dict(row) for row in rows]}

    def get(self, channel_id: str) -> dict:
        try:
            return dict(self.store.data["delivery_channels"][channel_id])
        except KeyError as exc:
            raise AutomationError("交付渠道不存在", "delivery_channel_not_found", 404) from exc

    def configuration(self, channel_id: str) -> dict:
        return self.configuration_for(self.get(channel_id))

    def configuration_for(self, channel: dict) -> dict:
        channel_id = channel["id"]
        revision = channel.get("configuration_revision")
        if self.get(channel_id).get("configuration_revision") != revision:
            raise AutomationError("交付目标版本已变更", "delivery_target_changed", 409)
        try:
            raw = self.keyring.get_password(KEYRING_SERVICE, self._account(channel_id, revision))
        except Exception as exc:
            log.warning(
                "delivery_credential_read_failed",
                channel_id_digest=_channel_digest(channel_id),
                error_type=type(exc).__name__,
            )
            raise AutomationError(
                "交付渠道凭据不可读取", "delivery_credential_store_unavailable", 503
            ) from exc
        if not raw:
            raise AutomationError("交付渠道尚未配置", "delivery_channel_unconfigured", 409)
        try:
            value = json.loads(raw)
        except (ValueError, TypeError) as exc:
            log.warning(
                "delivery_credential_corrupt",
                channel_id_digest=_channel_digest(channel_id),
                error_type=type(exc).__name__,
            )
            raise AutomationError(
                "交付渠道凭据已损坏", "delivery_channel_unconfigured", 409
            ) from exc
        if not isinstance(value, dict):
            raise AutomationError("交付渠道尚未配置", "delivery_channel_unconfigured", 409)
        return value

    def _retire_account(self, channel_id, account):
        try:
            self.keyring.delete_password(KEYRING_SERVICE, account)
        except Exception as exc:  # noqa: BLE001 - backend cleanup is best effort.
            log.warning(
                "delivery_credential_cleanup_failed",
                channel_id_digest=_channel_digest(channel_id),
                error_type=type(exc).__name__,
            )

    def put(self, body: DeliveryChannelPut) -> dict:
        channel_id = body.id or f"delivery-{uuid4().hex}"
        existing = self.store.data["delivery_channels"].get(channel_id)
        previous_row = dict(existing) if existing else None
        previous_configuration = self.configuration(channel_id) if existing else None
        payload = body.model_dump(mode="json", exclude_none=True)
        endpoint = payload.get("endpoint")
        if endpoint:
            payload["endpoint"] = _safe_endpoint(endpoint)
        if body.secret is None and previous_configuration and previous_configuration.get("secret"):
            payload["secret"] = previous_configuration["secret"]
        if body.kind == "webhook" and not payload.get("secret"):
            raise AutomationError("Webhook 签名秘密未配置", "delivery_channel_unconfigured", 422)
        if body.kind == "feishu_app":
            payload.setdefault("receive_id_type", "open_id")
            if not payload.get("secret"):
                raise AutomationError(
                    "飞书自建应用 App Secret 未配置", "delivery_channel_unconfigured", 422
                )
        revision = uuid4().hex
        account = self._account(channel_id, revision)
        try:
            self.keyring.set_password(
                KEYRING_SERVICE,
                account,
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            )
        except Exception as exc:
            log.warning(
                "delivery_credential_write_failed",
                channel_id_digest=_channel_digest(channel_id),
                error_type=type(exc).__name__,
            )
            raise AutomationError(
                "交付渠道凭据无法保存", "delivery_credential_store_unavailable", 503
            ) from exc
        row = {
            "id": channel_id,
            "name": body.name,
            "kind": body.kind,
            "enabled": body.enabled,
            "configured": True,
            "configuration_revision": revision,
            "credential_ref": {"service": KEYRING_SERVICE, "account": account},
        }
        self.store.data["delivery_channels"][channel_id] = row
        try:
            self.store.save()
        except Exception:
            if previous_row is None:
                self.store.data["delivery_channels"].pop(channel_id, None)
            else:
                self.store.data["delivery_channels"][channel_id] = previous_row
            self._retire_account(channel_id, account)
            raise
        if previous_row:
            self._retire_account(
                channel_id, self._account(channel_id, previous_row.get("configuration_revision"))
            )
        log.info(
            "delivery_channel_saved",
            channel_id_digest=_channel_digest(channel_id),
            status="configured",
        )
        return dict(row)

    def delete(self, channel_id: str, *, idempotency_key: str | None = None) -> dict:
        key = self._validate_idempotency_key(idempotency_key)
        if key is not None and key in self._idempotency_receipts:
            entry = self._idempotency_receipts[key]
            if entry["operation"] != "delete" or entry["channel_id"] != channel_id:
                raise AutomationError("幂等键与已有操作冲突", "delivery_idempotency_conflict", 409)
            self._idempotency_receipts.move_to_end(key)
            return dict(entry["result"])

        existing = self.get(channel_id)
        for automation in self.store.data.get("automations", {}).values():
            if not isinstance(automation, dict):
                continue
            delivery = automation.get("delivery")
            channel_ids = delivery.get("channel_ids") if isinstance(delivery, dict) else None
            if isinstance(channel_ids, list) and channel_id in channel_ids:
                raise AutomationError(
                    "该投递渠道正被自动化任务引用，请先解除关联",
                    "delivery_channel_in_use",
                    409,
                )

        try:
            configuration: dict | None = self.configuration(channel_id)
        except AutomationError as exc:
            if exc.code != "delivery_channel_unconfigured":
                raise
            log.warning(
                "delivery_channel_secret_missing_or_corrupt",
                channel_id_digest=_channel_digest(channel_id),
                code=exc.code,
            )
            configuration = None

        account = self._account(channel_id, existing.get("configuration_revision"))
        try:
            self.keyring.delete_password(KEYRING_SERVICE, account)
        except (keyring.errors.PasswordDeleteError, KeyError):
            log.warning(
                "delivery_channel_secret_already_absent",
                channel_id_digest=_channel_digest(channel_id),
            )
        except Exception as exc:
            log.warning(
                "delivery_credential_delete_failed",
                channel_id_digest=_channel_digest(channel_id),
                error_type=type(exc).__name__,
            )
            raise AutomationError(
                "交付渠道凭据无法删除", "delivery_credential_store_unavailable", 503
            ) from exc

        self.store.data["delivery_channels"].pop(channel_id)
        try:
            self.store.save()
        except Exception:
            self.store.data["delivery_channels"][channel_id] = existing
            if configuration is not None:
                try:
                    self.keyring.set_password(
                        KEYRING_SERVICE,
                        account,
                        json.dumps(configuration, ensure_ascii=False, separators=(",", ":")),
                    )
                except Exception as cleanup_exc:  # noqa: BLE001 - preserve original failure.
                    log.warning(
                        "delivery_credential_restore_failed",
                        channel_id_digest=_channel_digest(channel_id),
                        error_type=type(cleanup_exc).__name__,
                    )
            raise

        self._test_timestamps.pop(channel_id, None)
        result = {"ok": True, "deleted": True, "channel_id": channel_id}
        if key is not None:
            self._record_idempotency(key, "delete", channel_id, result, float(self._monotonic()))
        log.info("delivery_channel_deleted", channel_id_digest=_channel_digest(channel_id))
        return result

    async def test(
        self,
        channel_id: str,
        *,
        transport: Any = None,
        idempotency_key: str | None = None,
        now: Callable[[], float] | None = None,
    ) -> dict:
        key = self._validate_idempotency_key(idempotency_key)
        clock = self._monotonic if now is None else now
        current_mono = float(clock())

        if key is not None and key in self._idempotency_receipts:
            entry = self._idempotency_receipts[key]
            if entry["operation"] != "test" or entry["channel_id"] != channel_id:
                raise AutomationError("幂等键与已有操作冲突", "delivery_idempotency_conflict", 409)
            if current_mono - entry["recorded_at"] <= TEST_IDEMPOTENCY_WINDOW_SECONDS:
                self._idempotency_receipts.move_to_end(key)
                return dict(entry["result"])
            self._idempotency_receipts.pop(key, None)

        channel = self.get(channel_id)
        timestamps = self._test_timestamps.get(channel_id)
        if timestamps is None:
            timestamps = deque()
            self._test_timestamps[channel_id] = timestamps
        else:
            self._test_timestamps.move_to_end(channel_id)
        cutoff = current_mono - TEST_RATE_LIMIT_WINDOW_SECONDS
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()
        if len(timestamps) >= TEST_RATE_LIMIT_MAX:
            log.warning(
                "delivery_channel_test_rate_limited",
                channel_id_digest=_channel_digest(channel_id),
            )
            raise AutomationError(
                "投递渠道测试过于频繁，请稍后再试",
                "delivery_channel_test_rate_limited",
                429,
            )
        timestamps.append(current_mono)
        while len(self._test_timestamps) > MAX_RATE_LIMIT_CHANNELS:
            self._test_timestamps.popitem(last=False)

        sent_at = datetime.now(UTC).isoformat()
        event = {
            "event_id": f"channel-test-{uuid4().hex}",
            "kind": "test_notification",
            "status": "test_notification",
            "channel_name": channel["name"],
            "summary": f"投递渠道连通性测试：{channel['name']}",
            "sent_at": sent_at,
        }
        active_transport = DeliveryTransport(self) if transport is None else transport
        started = float(clock())
        try:
            await active_transport(channel, event)
        except AutomationError as exc:
            log.warning(
                "delivery_channel_tested",
                channel_id_digest=_channel_digest(channel_id),
                kind=channel["kind"],
                ok=False,
                code=exc.code,
            )
            if exc.code in {
                "delivery_channel_unsafe_target",
                "delivery_channel_unconfigured",
                "delivery_channel_not_found",
                "delivery_credential_store_unavailable",
            }:
                raise
            raise AutomationError(
                "投递渠道测试发送失败", "delivery_channel_test_failed", 502
            ) from None
        except (
            BeforeSendError,
            httpx.HTTPError,
            smtplib.SMTPException,
            OSError,
            TimeoutError,
            ssl.SSLError,
        ) as exc:
            log.warning(
                "delivery_channel_tested",
                channel_id_digest=_channel_digest(channel_id),
                kind=channel["kind"],
                ok=False,
                error_type=type(exc).__name__,
            )
            raise AutomationError(
                "投递渠道测试发送失败", "delivery_channel_test_failed", 502
            ) from None

        elapsed_ms = max(0, round((float(clock()) - started) * 1000))
        result = {
            "ok": True,
            "channel_id": channel_id,
            "kind": channel["kind"],
            "status": "sent",
            "delivered_at": datetime.now(UTC).isoformat(),
            "latency_ms": elapsed_ms,
        }
        if key is not None:
            self._record_idempotency(key, "test", channel_id, result, current_mono)
        log.info(
            "delivery_channel_tested",
            channel_id_digest=_channel_digest(channel_id),
            kind=channel["kind"],
            ok=True,
        )
        return result
