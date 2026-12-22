"""Controlled delivery of a pinned customer PDF inside one account catalog."""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from ..store import StoreError
from . import collaboration_acl, weekly_quality
from .external_harness import MAX_ARTIFACT_BYTES
from .models import WorkflowError

log = get_logger(__name__)


class Retention(BaseModel):
    """Absolute Host-supplied deadlines. Missing permission means no visibility."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    original: float | None = Field(default=None, gt=0)
    summary: float | None = Field(default=None, gt=0)
    audit: float | None = Field(default=None, gt=0)

    def visible(self, current: Retention, now: float) -> set[str]:
        if type(now) not in (float, int) or not 0 < now < math.inf:
            return set()
        return {
            k
            for k in type(self).model_fields
            if now < min(getattr(self, k) or 0, getattr(current, k) or 0)
        }


class _Link(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    run_id: str = Field(pattern="^[a-f0-9]{32}$")
    session_id: str | None = Field(default=None, min_length=1)
    grant_id: str = Field(min_length=1)
    issued: float = Field(gt=0)
    expires: float = Field(gt=0)
    filename: str = Field(pattern=r"^[^/\\:\x00]+\.[pP][dD][fF]$")
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    principal: str = Field(pattern=r"\S")
    retention: Retention


def _denied():
    return WorkflowError("交付链接不可用", "delivery_link_unavailable", 403)


def _grant(row, grant_id, principal):
    grants = (row.get("collaboration") or {}).get("grants", [])
    found = [g for g in grants if g.get("id") == grant_id]
    if len(found) != 1:
        raise _denied()
    grant = found[0]
    if (
        not principal
        or grant.get("principal_type") != "user"
        or grant.get("principal_id") != principal
        or grant.get("status") != "active"
        or grant.get("resource_scope") != "customer_pdf"
        or grant.get("version_mode") != "pinned_version"
        or grant.get("section_ref")
        or not isinstance(grant.get("actions"), list)
        or not {"read", "download"}.issubset(grant["actions"])
    ):
        raise _denied()
    return grant


class DeliveryLinks:
    """Construct with one account's manager and its live source permission resolver."""

    def __init__(self, manager, resolve: Callable[[str, str, str], Retention]):
        self.manager = manager
        self.catalog = manager.catalog
        self.resolve = resolve

    def _bound_run(self, link, principal):
        if link.principal != principal or not link.issued <= time.time() < link.expires:
            raise _denied()
        row = self.catalog.data["runs"].get(link.run_id) or {}
        grant = _grant(row, link.grant_id, principal)
        if (
            row.get("id") != link.run_id
            or row.get("status") != "completed"
            or row.get("finalization_status") != "finalized"
            or grant.get("filename") != link.filename
            or grant.get("pinned_revision") != link.revision
            or [a.get("sha256") for a in row.get("artifacts", []) if a.get("name") == link.filename]
            != [link.revision]
        ):
            raise _denied()
        binding = (
            row.get(
                "external_finalization_binding"
                if row.get("execution_mode") == "external_harness"
                else "finalization_binding"
            )
            or {}
        )
        if [
            a.get("sha256") for a in binding.get("artifacts", []) if a.get("name") == link.filename
        ] != [link.revision]:
            raise _denied()
        external = row.get("execution_mode") == "external_harness"
        if external != (link.session_id is None) or (
            not external and row.get("session_id") != link.session_id
        ):
            raise _denied()
        return row, grant

    def _check(self, link, principal):
        row, grant = self._bound_run(link, principal)
        root = (
            self.catalog.run_path(link.run_id)
            if link.session_id is None
            else self.manager.runtime.service.store.directory(link.session_id)
        )
        path = root / "outputs" / link.filename
        if not path.is_file() or path.stat().st_size > MAX_ARTIFACT_BYTES:
            raise _denied()
        live = self.resolve(link.run_id, principal, link.filename)
        if not isinstance(live, Retention) or "original" not in link.retention.visible(
            live, time.time()
        ):
            raise _denied()
        # Check just this grant. Do not read unrelated excerpts or inherit a team role.
        view = {
            "id": row["id"],
            "workflow_id": row["workflow_id"],
            "collaboration": {"grants": [{**grant, "filename": ""}]},
        }
        acl = collaboration_acl.evaluate_run_access(
            self.manager,
            view,
            principal_id=principal,
            action="download",
            resource_scope="customer_pdf",
        )
        if not acl["allowed"]:
            raise _denied()
        if row.get("execution_mode") == "external_harness":
            harness = getattr(self.manager, "harness", None)
            if harness is None or not harness.verify_external_finalization(row):
                raise _denied()
        elif self.manager.runtime.public_run(row).get("finalization_status") != "finalized":
            raise _denied()
        self._bound_run(link, principal)
        now = time.time()
        if not link.issued <= now < link.expires or "original" not in link.retention.visible(
            live, now
        ):
            raise _denied()

        return root

    def issue(self, run_id: str, grant_id: str, principal: str, expires: float) -> str:
        with self.catalog._exclusive():
            row = self.catalog.data["runs"].get(run_id) or {}
            grant = _grant(row, grant_id, principal)
            if not grant.get("filename"):
                raise _denied()
            try:
                initial = self.resolve(run_id, principal, grant["filename"])
                if not isinstance(initial, Retention):
                    raise _denied()
                link = _Link(
                    run_id=run_id,
                    session_id=(
                        None
                        if row.get("execution_mode") == "external_harness"
                        else row.get("session_id")
                    ),
                    grant_id=grant_id,
                    principal=principal,
                    issued=time.time(),
                    expires=expires,
                    filename=grant.get("filename"),
                    revision=grant.get("pinned_revision"),
                    retention=initial.model_dump(),
                )
            except ValidationError:
                raise _denied() from None
            try:
                self._check(link, principal)
            except (OSError, StoreError):
                log.warning("delivery_link_issue_unavailable")
                raise _denied() from None
            key = uuid4().hex
            links = self.catalog.data.setdefault("delivery_links", {})
            links[key] = link.model_dump()
            try:
                self.catalog._save()
            except Exception:
                links.pop(key, None)
                log.error("delivery_link_save_failed")
                raise
            return key

    def download(self, key: str, principal: str) -> bytes:
        with self.catalog._exclusive():
            try:
                link = _Link.model_validate(self.catalog.data.get("delivery_links", {}).get(key))
                root = self._check(link, principal)
                data = weekly_quality._read(
                    root, "outputs/" + link.filename, limit=MAX_ARTIFACT_BYTES
                )
                if (
                    len(data) > MAX_ARTIFACT_BYTES
                    or not data.startswith(b"%PDF-")
                    or hashlib.sha256(data).hexdigest() != link.revision
                ):
                    raise _denied()
                self._check(link, principal)
            except (OSError, StoreError, ValidationError):
                log.warning("delivery_link_read_failed")
                raise _denied() from None
            return data
