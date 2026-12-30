"""Account-private research questions. No execution or handoff resources are created."""

import hashlib
import json
import re
from datetime import date, datetime
from urllib.parse import urlencode
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.observability import get_logger

from .research_rsi import simulation, sources
from .store import Store, StoreError

log = get_logger(__name__)
MAX_DRAFT_REQUESTS = 10_000


class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    source_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=128)


class DraftEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(min_length=1, max_length=128)
    as_of: str = Field(max_length=40)

    @field_validator("as_of")
    @classmethod
    def validate_as_of(cls, value: str) -> str:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            date.fromisoformat(value)
        elif re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-5][0-9]"
            r"(?::[0-5][0-9](?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            value,
        ):
            datetime.fromisoformat(value)
        else:
            raise ValueError("请选择日期或带时区的时间")
        return value


class DraftCreate(DraftEdit, SourceRef):
    pass


# Versioned reference cards authored for this workspace, readable by every verified
# account. They contain no vendor text or inferred authorization for other reports.
_SAMPLES = {
    ("dividend-sample", "A"): "初版示范，用于记录月末减仓规则的核验问题。",
    ("dividend-sample", "B"): "同名修订版示范，用于单独保存新问题并保留初版引用。",
}
_RESTRICTED = {"source_denied", "source_revoked", "source_missing"}


def resolve_source(owner: str, source_id: str, version: str) -> dict:
    if not owner:
        raise StoreError("未获材料授权", "source_denied", 403)
    note = _SAMPLES.get((source_id, version))
    if not note:
        raise StoreError("原件或所选版本缺失", "source_missing", 404)
    ref = {"source_id": source_id, "version": version}
    return {
        **ref,
        "title": "红利研究 · 月末减仓规则（测试材料）",
        "sample_note": note,
        "origin": "工作台本地测试材料",
        "href": "#/reports?view=local&" + urlencode(ref),
        "sample": True,
        "allowed_use": "仅用于草稿流程验证",
        "output_location": "研究项目 · 当前账号私有草稿",
    }


class ResearchDrafts:
    def __init__(self, store: Store, owner: str):
        self.store = store
        self.owner = owner

    def resolve(self, source_id: str, version: str) -> dict:
        if source_id == "dividend-sample":
            return resolve_source(self.owner, source_id, version)
        return sources.resolve_source(self.store, self.owner, source_id, version)

    def sources(self) -> list[dict]:
        result = []
        for key in _SAMPLES:
            try:
                result.append(resolve_source(self.owner, *key))
            except StoreError as exc:
                if exc.code not in _RESTRICTED:
                    raise
        return result + sources.list_sources(self.store, self.owner)

    @property
    def _account(self):
        return self.store.data.get("research_drafts", {}).get(self.owner, {})

    def _row(self, draft_id: str) -> dict:
        row = self._account.get("items", {}).get(draft_id)
        if row is None:
            raise StoreError("未找到研究项目", "draft_not_found", 404)
        return row

    @staticmethod
    def _view(row: dict, source: dict) -> dict:
        return {
            "id": row["id"],
            "status": "draft",
            "source": source,
            "question": row["question"],
            "as_of": row["as_of"],
            "next_step": "原文核验",
        }

    def _read(self, row: dict) -> dict:
        try:
            source = self.resolve(row["source_id"], row["version"])
        except StoreError as exc:
            if exc.code not in _RESTRICTED:
                raise
            return {"id": row["id"], "status": "draft", "reason": exc.code}
        return self._view(row, source)

    def get(self, draft_id: str) -> dict:
        with self.store.write_lock:
            return self._read(self._row(draft_id))

    def history(self) -> list[dict]:
        with self.store.write_lock:
            return [self._read(row) for row in self._account.get("items", {}).values()]

    def preview(self, ref: SourceRef) -> dict:
        with self.store.write_lock:
            source = self.resolve(ref.source_id, ref.version)
            matches = [
                self._view(row, source)
                for row in self._account.get("items", {}).values()
                if (row["source_id"], row["version"]) == (ref.source_id, ref.version)
            ]
            alternatives = [
                item
                for item in self.sources()
                if item["title"] == source["title"]
                and (item["source_id"], item["version"]) != (ref.source_id, ref.version)
            ]
            return {"source": source, "matches": matches, "alternatives": alternatives}

    def save(self, body: DraftEdit, draft_id: str | None = None) -> dict:
        # A retry binds the original intent, never a snapshot of the old response.
        intent = json.dumps([draft_id, body.model_dump()], sort_keys=True)
        fingerprint = hashlib.sha256(intent.encode()).hexdigest()
        with self.store.write_lock:
            account = self._account
            requests = account.get("requests", {})
            receipt = requests.get(body.request_id)
            if draft_id is not None:
                target = self._row(draft_id)
            elif isinstance(body, DraftCreate):
                target = body.model_dump()
            else:
                raise StoreError("请选择材料", "invalid_request", 422)
            replay = receipt is not None and receipt["fingerprint"] == fingerprint
            target = self._row(receipt["id"]) if replay else target
            source = self.resolve(target["source_id"], target["version"])
            if replay:
                return self._view(target, source)
            if receipt:
                raise StoreError("请求编号已用于其他操作", "request_conflict", 409)
            # Keep every accepted key replayable, including after reaching the limit.
            if len(requests) >= MAX_DRAFT_REQUESTS:
                log.warning("research_draft_capacity_reached")
                raise StoreError("当前账号的草稿保存次数已达上限", "draft_capacity", 409)
            key = draft_id or uuid4().hex
            changed = draft_id is not None and (target["question"], target["as_of"]) != (
                body.question,
                body.as_of,
            )
            if changed:
                project = self.store.data.get("research_rsi", {}).get(self.owner, {}).get(key, {})
                if simulation.unsettled(project.get("records", [])):
                    raise StoreError(
                        "模拟未结束、仍在途或尚未核清，请先完成对账或另存为新草稿",
                        "draft_running",
                        409,
                    )
            row = {
                "id": key,
                "source_id": target["source_id"],
                "version": target["version"],
                "generation": target.get("generation", 0) + int(changed),
                "question": body.question,
                "as_of": body.as_of,
            }
            receipt = {"id": key, "fingerprint": fingerprint}
            previous = self.store.data.get("research_drafts")
            self.store.data["research_drafts"] = {
                **(previous or {}),
                self.owner: {
                    "items": {**account.get("items", {}), key: row},
                    "requests": {**requests, body.request_id: receipt},
                },
            }
            try:
                self.store.save()
            except Exception as exc:
                if previous is None:
                    self.store.data.pop("research_drafts", None)
                else:
                    self.store.data["research_drafts"] = previous
                log.error("research_draft_save_failed", draft_id=key)
                raise StoreError("草稿保存失败，请重试", "draft_save_failed", 503) from exc
            log.info("research_draft_saved", draft_id=key)
            return self._view(row, source)
