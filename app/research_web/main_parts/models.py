"""Pydantic request models and upload constants for ``app.research_web.main``."""

from __future__ import annotations

from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.observability import get_logger

from ..specialists.contracts import Budget as SpecialistBudget

log = get_logger(__name__)

UPLOAD_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".md",
    ".csv",
    ".xlsx",
    ".docx",
    ".pptx",
}


class NewSession(BaseModel):
    fingpt_terminal: bool = Field(default=False, strict=True)
    fingpt_engine: Literal["dsh", "alphadesk"] | None = None
    mode: Literal["fingpt", "claw"] = "fingpt"
    research_depth: Literal["instant", "deep"] = "instant"
    research_mode: Literal["quick", "deep", "agent", "specialist"] | None = None
    source_scope: list[Literal["datahub", "web", "uploads"]] = Field(
        default=["datahub", "web", "uploads"], min_length=1, max_length=3
    )
    title: str | None = Field(default=None, min_length=1, max_length=120)
    workspace_id: Literal["research"] = "research"
    project_id: str | None = Field(default=None, pattern=r"^(default|project-[a-f0-9]{32})$")


class SessionSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str
    mode: Literal["claw", "fingpt"] | None = None


class TabbitTabRef(BaseModel):
    tab_id: int = Field(ge=0, strict=True)
    instance_id: str = Field(pattern=r"^[A-F0-9]{16}$")


class DeskSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,120}$")
    arguments: dict[str, object] = Field(default_factory=dict, max_length=12)


class Prompt(BaseModel):
    desk_skill: DeskSelection | None = None
    knowledge_scope_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    dossier_handoff_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    text: str = Field(min_length=1, max_length=100000)
    research_mode: Literal["quick", "deep", "agent", "specialist"] | None = None
    research_requirements: list[str] | None = Field(default=None, min_length=1, max_length=30)
    research_as_of: date | None = None
    specialist_budget: SpecialistBudget | None = None

    @field_validator("research_requirements")
    @classmethod
    def bounded_requirements(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and any(not item.strip() or len(item) > 4000 for item in value):
            raise ValueError("研究要求须为非空且不超过4000字符")
        return value

    attachment_ids: list[str] = Field(default_factory=list, max_length=20)
    skill_id: str | None = None
    capability_id: str | None = None
    capability_version: int | None = Field(default=None, ge=1, strict=True)
    tool_ids: list[str] = Field(default_factory=list, max_length=3)
    method_ids: list[str] = Field(default_factory=list, max_length=3)
    expected_formats: list[Literal["md", "html", "docx", "xlsx", "pptx", "png", "pdf"]] | None = (
        Field(default=None, max_length=5)
    )
    tabbit_tabs: list[TabbitTabRef] = Field(default_factory=list, max_length=8)
    tabbit_live_confirmed: bool = False


class TabbitConfig(BaseModel):
    browser_enabled: bool
    web_fetch_enabled: bool
    instance_id: str | None = Field(default=None, pattern=r"^[A-F0-9]{16}$")


class TabbitAccess(BaseModel):
    decision: Literal["approve", "deny"]


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class Approval(BaseModel):
    decision: Literal["approve", "deny"]


class AnswerItem(BaseModel):
    id: str
    selected: list[str] = Field(default_factory=list, max_length=20)
    custom: str = Field(max_length=10000)


class Answers(BaseModel):
    answers: list[AnswerItem] = Field(min_length=1, max_length=20)


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["deepseek-official", "openai-compatible"] = "deepseek-official"
    model: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9._:/-]+$")
    api_key: str | None = Field(default=None, min_length=1, max_length=1024, repr=False)
    clear_api_key: bool = False
    base_url: str | None = Field(default=None, min_length=1, max_length=2048, repr=False)
    protocol: Literal["openai-completions"] | None = None
    credential_mode: Literal["api_key", "none"] = "api_key"

    @model_validator(mode="after")
    def declared_connection(self) -> ModelConfig:
        """Validate one route contract; Runtime support is checked independently."""
        try:
            if self.provider == "deepseek-official":
                if self.base_url is not None or self.protocol is not None:
                    raise ValueError("official endpoint is fixed")
                if self.credential_mode != "api_key":
                    raise ValueError("official credentials are required")
                return self
            if self.base_url is None:
                raise ValueError("compatible endpoint is required")
            endpoint = urlsplit(self.base_url)
            if (
                self.base_url != self.base_url.strip()
                or any(ord(char) < 33 or 127 <= ord(char) <= 159 for char in self.base_url)
                or endpoint.scheme not in {"http", "https"}
                or not endpoint.hostname
                or endpoint.username is not None
                or endpoint.password is not None
                or "?" in self.base_url
                or "#" in self.base_url
                or endpoint.port == 0
            ):
                raise ValueError("endpoint is not an unauthenticated network address")
            local = endpoint.hostname in {"localhost", "127.0.0.1", "::1"}
            if self.credential_mode == "none" and (
                not local or self.api_key is not None or self.clear_api_key
            ):
                raise ValueError("keyless local route must not carry credentials")
            self.protocol = "openai-completions"
            return self
        except ValueError:
            log.warning("research_model_connection_request_rejected")
            raise ValueError("model connection contract is invalid") from None

    @field_validator("api_key")
    @classmethod
    def reject_masked_key(cls, value: str | None) -> str | None:
        if value is not None:
            stripped = value.strip()
            if (
                not stripped
                or set(stripped) <= {"*", "•", "●"}
                or stripped.casefold() in {"[redacted]", "<redacted>", "[hidden]", "<hidden>"}
            ):
                raise ValueError("credential placeholder is not a new key")
        return value


class ModelProfileConfig(ModelConfig):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def profile_name(cls, value: str) -> str:
        if not value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError("model_profile_name_invalid")
        return value.strip()


class AppearanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    themePreference: Literal["system", "light", "dark"] | None = None
    glass: Literal["frosted", "solid", "clear"] | None = None
    motion: Literal["system", "reduced"] | None = None
    density: Literal["comfortable", "compact"] | None = None
    contrast: Literal["standard", "high"] | None = None
    fontScale: Literal["default", "compact", "large"] | None = None
    railMode: Literal["standard", "compact"] | None = None
    reset: bool = False

    @model_validator(mode="after")
    def reject_explicit_null_preferences(self) -> AppearanceUpdate:
        for field_name in (
            "themePreference",
            "glass",
            "motion",
            "density",
            "contrast",
            "fontScale",
            "railMode",
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError("appearance_preference_cannot_be_null")
        return self
