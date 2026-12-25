"""Submission receipts live in the same atomic store as their delivery executions."""

import hashlib
import json
from dataclasses import dataclass

from .models import WorkflowError


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def submission_key(request):
    values = request.headers.getlist("Idempotency-Key")
    if not values:
        return None
    key = values[0].strip()
    if len(values) != 1 or not key or len(values[0]) > 128 or "," in key:
        raise WorkflowError("请提供一个有效的幂等键", "delivery_key_invalid", 422)
    return key


@dataclass(frozen=True)
class Submission:
    key: str
    fingerprint: str

    @classmethod
    def bind(cls, key, principal, run_id, delivery_id, body, plan, source):
        return cls(
            digest([principal, run_id, delivery_id, key]),
            digest([body.model_dump(mode="json"), plan, source]),
        )

    def lookup(self, store, run_id, delivery_id=""):
        index = store.get("submissions", {})
        if self.key not in index:
            return None
        receipt = index[self.key]
        if isinstance(receipt, dict) and receipt.get("fingerprint") == self.fingerprint:
            uid = receipt.get("id")
            ex = store["executions"].get(uid) if isinstance(uid, str) else None
            if (
                isinstance(ex, dict)
                and ex.get("id") == uid
                and ex.get("run_id") == run_id
                and (not delivery_id or uid == delivery_id)
            ):
                return ex
        raise WorkflowError(
            "登记内容、方案或批准版本已变化，请重新确认", "delivery_key_conflict", 409
        )

    def record(self, store, execution):
        store.setdefault("submissions", {})[self.key] = {
            "id": execution["id"],
            "fingerprint": self.fingerprint,
        }
