"""Small explicit contracts; report approval cannot be supplied by a tool callback."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Binding(StrictModel):
    token: SecretStr
    workspace_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")


class Login(StrictModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    password: SecretStr = Field(min_length=6, max_length=1024)


class Search(StrictModel):
    query: str = Field(min_length=1, max_length=2000)
    knowledge_base_ids: list[str] = Field(min_length=1, max_length=10)
    document_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    scope_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class SourceApproval(StrictModel):
    document_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    available_at: str = Field(max_length=40)
    time_evidence: str = Field(min_length=8, max_length=1000)

    @field_validator("available_at")
    @classmethod
    def aware_time(cls, value):
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            raise ValueError("explicit time zone required")
        return value


class Scope(StrictModel):
    report_period: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    cutoff: str = Field(max_length=40)
    documents: list[SourceApproval] = Field(min_length=1, max_length=100)
    # This records an authenticated operator approval, never vendor metadata inferred by a model.
    confirm_source_times: bool

    _cutoff_time = field_validator("cutoff")(SourceApproval.aware_time.__func__)


class Read(StrictModel):
    document_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    scope_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Freeze(StrictModel):
    scope_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    chunks: dict[str, list[str]] = Field(min_length=1, max_length=8)


class CurrentQuery(StrictModel):
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    query: str = Field(min_length=1, max_length=2000)


class CurrentRead(StrictModel):
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    hit_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class PendingRelation(StrictModel):
    predicate: str = Field(max_length=100, pattern=r"\S")
    target: str = Field(max_length=200, pattern=r"\S")
    product: str | None = Field(default=None, max_length=200, pattern=r"\S")
    scope: str | None = Field(default=None, max_length=500, pattern=r"\S")
    basis: Literal["disclosure", "corroboration", "institution_view", "inference", "dispute"]
    valid_from: str = Field(max_length=40)
    valid_to: str | None = Field(default=None, max_length=40)
    known_at: str = Field(max_length=40)
    time_evidence: str = Field(max_length=1000, pattern=r"\S")

    _times = field_validator("valid_from", "known_at")(SourceApproval.aware_time.__func__)

    @field_validator("valid_to")
    @classmethod
    def end(cls, value, info):
        if value is not None:
            SourceApproval.aware_time(value)
            start = info.data.get("valid_from")
            if start and datetime.fromisoformat(value) <= datetime.fromisoformat(start):
                raise ValueError("empty relation interval")
        return value


class Attribution(StrictModel):
    relation: PendingRelation | None = None
    hit_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    subject: str = Field(min_length=1, max_length=200)
    relay_hit_ids: list[str] = Field(default_factory=list, max_length=7)
    proposer: str = Field(min_length=1, max_length=200)
    statement: str = Field(min_length=1, max_length=2000)
    category: Literal[
        "event",
        "disclosure",
        "statement",
        "target",
        "statistic",
        "forecast",
        "institution_view",
        "ai_inference",
        "user_view",
        "assumption",
        "calculation",
        "counterevidence",
        "conclusion",
        "experience",
    ]
    stance: Literal["supports", "challenges", "context"]
    paths: list[list[str]] = Field(min_length=1, max_length=16)
    conditions: str | None = Field(default=None, max_length=1000)
    verify_by: str | None = Field(default=None, max_length=40)

    @field_validator("verify_by")
    @classmethod
    def deadline(cls, value):
        return SourceApproval.aware_time(value) if value is not None else None

    @field_validator("subject", "proposer", "statement")
    @classmethod
    def meaningful(cls, value):
        if not value.strip():
            raise ValueError("blank attribution")
        return value.strip()

    @field_validator("paths")
    @classmethod
    def transmission(cls, value):
        for path in value:
            if (
                len(path) > 8
                or len(set(path)) != len(path)
                or any(not name or name != name.strip() or len(name) > 100 for name in path)
            ):
                raise ValueError("invalid relay path")
        if len(set(map(tuple, value))) != len(value):
            raise ValueError("duplicate relay path")
        return value


class SecurityCandidates(StrictModel):
    mode: Literal["security_candidates"]
    query: str = Field(min_length=1, max_length=80, pattern=r"\S")
    limit: int = Field(default=20, ge=1, le=50)


class AttributionRead(StrictModel):
    cited_hit_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    relation_at: str | None = Field(default=None, max_length=40)

    @field_validator("relation_at")
    @classmethod
    def relation_time(cls, value):
        return SourceApproval.aware_time(value) if value is not None else None

    mode: Literal["attribution"]
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    evidence_ids: list[str] = Field(min_length=1, max_length=8)

    @field_validator("evidence_ids")
    @classmethod
    def distinct(cls, value):
        return CurrentFreeze.receipt_ids(value)


class ResearchReuse(StrictModel):
    mode: Literal["reuse"]
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    evidence_ids: list[str] = Field(min_length=1, max_length=8)

    @field_validator("evidence_ids")
    @classmethod
    def distinct(cls, value):
        return CurrentFreeze.receipt_ids(value)


class CurrentFreeze(StrictModel):
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    hit_ids: list[str] = Field(min_length=1, max_length=8)

    attributions: list[Attribution] = Field(default_factory=list, max_length=8)

    @field_validator("attributions")
    @classmethod
    def cited(cls, value, info):
        selected = set(info.data.get("hit_ids", []))
        for item in value:
            cited = [item.hit_id, *item.relay_hit_ids]
            if len(cited) != len(set(cited)) or not selected.issuperset(cited):
                raise ValueError("attribution must cite distinct selected receipts")
        return value

    @field_validator("hit_ids")
    @classmethod
    def receipt_ids(cls, value):
        import re

        if len(set(value)) != len(value) or any(
            not re.fullmatch(r"[a-f0-9]{64}", key) for key in value
        ):
            raise ValueError("invalid receipt identifiers")
        return value


class SyncConfiguration(StrictModel):
    knowledge_base_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    enabled: bool


class Scan(StrictModel):
    pass


class Intake(StrictModel):
    mode: Literal["inventory", "register"]
    paths: list[str] = Field(min_length=1, max_length=128)


class IntakeBatch(StrictModel):
    mode: Literal["batch", "undo"]
    source_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    batch_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class ParseText(StrictModel):
    mode: Literal["parse"]
    source_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    path: str = Field(min_length=1, max_length=1024)
    version: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    offset: int = Field(default=0, ge=0, le=8388608)
    limit: int = Field(default=20, ge=1, le=50)
