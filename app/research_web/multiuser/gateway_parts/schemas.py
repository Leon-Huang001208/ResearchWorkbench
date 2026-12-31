"""Pydantic request body schemas for the multiuser Research Web gateway."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..quota import QUOTA_MAX_MB, QUOTA_MIN_MB


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(StrictBody):
    username: str = Field(max_length=254)
    password: str = Field(max_length=1024)
    return_to: str | None = Field(default=None, max_length=8192)


class NewUser(StrictBody):
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    role: str = "user"
    email: str | None = Field(default=None, max_length=254)
    must_change_password: bool = False


class UserStatus(StrictBody):
    enabled: bool | None = Field(default=None, strict=True)
    email: str | None = Field(default=None, max_length=254)


class BatchUserItem(StrictBody):
    username: str = Field(max_length=64)
    email: str | None = Field(default=None, max_length=254)
    role: str = "user"
    password: str | None = Field(default=None, max_length=1024)


class BatchCreateUsers(StrictBody):
    items: list[BatchUserItem] | None = Field(default=None, max_length=100)
    csv_text: str | None = Field(default=None, max_length=65536)
    must_change_password: bool = False


class ChangePassword(StrictBody):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=8, max_length=1024)


class NewPassword(StrictBody):
    password: str = Field(max_length=1024)
    must_change_password: bool = False


class UpdateUserGovernance(StrictBody):
    quota_mb: int | None = Field(default=None, ge=QUOTA_MIN_MB, le=QUOTA_MAX_MB, strict=True)
    allow_mcp_harness: bool | None = Field(default=None, strict=True)
    allow_custom_models: bool | None = Field(default=None, strict=True)
    expires_at: float | None = Field(default=None)
    user_group: str | None = Field(default=None, max_length=32)
    must_change_password: bool | None = Field(default=None, strict=True)


class UnbanIpBody(StrictBody):
    ip: str = Field(min_length=1, max_length=64)


class UnlockAccountBody(StrictBody):
    username: str = Field(min_length=1, max_length=254)


class SharedTemplateCreate(StrictBody):
    kind: Literal["skill", "report_template"]
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(default="", max_length=400)
    category: str = Field(default="", max_length=64)
    target_groups: list[str] = Field(default_factory=list, max_length=20)
    content: str = Field(min_length=1, max_length=131072)


class TeamWatchlistCreate(StrictBody):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    target_groups: list[str] = Field(default_factory=list, max_length=20)
    symbols: list[Any] = Field(default_factory=list, max_length=200)


class TeamWatchlistPatch(StrictBody):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=240)
    target_groups: list[str] | None = Field(default=None, max_length=20)
    symbols: list[Any] | None = Field(default=None, max_length=200)


class TeamReportPublish(StrictBody):
    title: str | None = Field(default=None, max_length=140)
    summary: str = Field(default="", max_length=300)
    symbols: list[str] = Field(default_factory=list, max_length=12)
    target_groups: list[str] = Field(default_factory=list, max_length=20)
    local_rel_path: str | None = Field(default=None, max_length=512)
    kind: Literal["markdown", "pdf"] | None = None
    filename: str = Field(default="", max_length=140)
    content: str | None = None
    content_base64: str | None = None


class DiscoveryTrackingControl(StrictBody):
    action: Literal["refresh_status", "pause", "resume"]
    target_user_id: str | None = Field(default=None, min_length=1, max_length=128)


class CreateMCPToken(StrictBody):
    label: str = Field(default="harness", min_length=1, max_length=64)
    ttl_days: int | None = Field(default=None, ge=1, le=365)


class PersonalValuationBody(StrictBody):
    symbol: str = Field(strict=True, max_length=16)
    source: str = Field(strict=True, max_length=16)


class DataBridgePollBody(StrictBody):
    client_id: str = Field(min_length=4, max_length=80)
    client_version: str | None = Field(default=None, max_length=32)
    device_name: str | None = Field(default=None, max_length=64)
    device_role: str | None = Field(default=None, max_length=16)
    host_platform: str = Field(default="darwin", min_length=3, max_length=16)
    mode: str = Field(default="standalone", min_length=3, max_length=16)
    sources: list[str] = Field(default_factory=list, max_length=128)
    wait_seconds: float = Field(default=25.0, ge=0.0, le=25.0)
    cache_stats: dict[str, Any] | None = None
    reports_mounted: bool = False
    reports_root_name: str | None = Field(default=None, max_length=128)
    disk_free_bytes: int | None = Field(default=None, ge=0)


class DataBridgeTargetBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)


class DataBridgeSelfUpdateBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    all_devices: bool = False


class DataBridgePreferencesBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    cache_max_mb: int | None = Field(default=None, ge=64, le=102400)
    reports_dir: str | None = Field(default=None, max_length=512)


class DataBridgePickDirBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    purpose: Literal["reports_dir"] = "reports_dir"


class DataBridgeSourceConfigBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    broadcast: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)


class DataBridgeSourceDeleteBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    broadcast: bool = False


class DataBridgeSourceProbeBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    mode: Literal["probe", "verify"] = "probe"


class DataBridgeConfirmBody(StrictBody):
    client_id: str = Field(min_length=4, max_length=80)
    job_id: str = Field(min_length=8, max_length=80)


class DataBridgeResultBody(DataBridgeConfirmBody):
    ok: bool = Field(strict=True)
    result: dict[str, Any] | None = None
    error_code: str | None = Field(default=None, max_length=64)


class DataBridgeDisconnectBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)


class DataBridgeQueryBody(StrictBody):
    query: dict[str, Any]
    timeout_seconds: float = Field(default=25.0, ge=1.0, le=60.0)


class AdminAlertConfigBody(StrictBody):
    enabled: bool | None = None
    provider: str | None = Field(default=None, max_length=32)
    webhook_url: str | None = Field(default=None, max_length=1024)
    clear_webhook: bool = False
    cooldown_seconds: int | None = Field(default=None, ge=30, le=86400)
    events: dict[str, bool] | None = None
