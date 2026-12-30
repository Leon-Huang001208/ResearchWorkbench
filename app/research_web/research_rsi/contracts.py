"""Shared API envelope, receipts and copy-on-write persistence."""

import hashlib
import json
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.observability import get_logger

from ..store import StoreError

log = get_logger(__name__)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    request_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=0)
    action: str = Field(min_length=1, max_length=48)
    payload: dict

    @field_validator("payload")
    @classmethod
    def bounded(cls, value: dict) -> dict:
        if len(canonical(value)) > 512 * 1024:
            raise ValueError("操作内容过长")
        return value

    def replay(self, requests: dict, key: str, revision: int) -> dict | None:
        receipt = requests.get(key)
        if receipt:
            if receipt["fingerprint"] != digest(self.model_dump()):
                raise StoreError("请求编号已用于其他操作", "request_conflict", 409)
            return receipt
        if self.expected_revision != revision:
            raise StoreError("版本已更新，请刷新后重试", "revision_conflict", 409)
        return None


def persist(store, section: str, owner: str, account: dict) -> None:
    """Caller holds write_lock. Never mutate a nested object reachable from the old root."""
    previous = store.data.get(section)
    store.data[section] = {**(previous or {}), owner: account}
    try:
        store.save()
    except Exception as exc:
        if previous is None:
            store.data.pop(section, None)
        else:
            store.data[section] = previous
        log.error("research_rsi_save_failed", section=section)
        raise StoreError("研究记录保存失败，请重试", "rsi_save_failed", 503) from exc
