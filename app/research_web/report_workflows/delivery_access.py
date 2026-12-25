"""Controlled delivery of a pinned customer PDF inside one account catalog."""

from __future__ import annotations

import hashlib
import math
import stat
import time
from collections.abc import Callable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from ..store import StoreError
from . import collaboration_acl, weekly_quality
from .delivery_window import NOTICE, protection_id, protection_record, window_state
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
    file_identity: str
    protection: str = Field(pattern="^[a-f0-9]{64}$")


def _denied():
    return WorkflowError("交付链接不可用", "delivery_link_unavailable", 403)


def _identity(root, link):
    info = (root / "outputs" / link.filename).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_ARTIFACT_BYTES:
        raise _denied()
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


def _verified_pdf(root, link):
    data = weekly_quality._read(root, "outputs/" + link.filename, limit=MAX_ARTIFACT_BYTES)
    if (
        type(data) is not bytes
        or len(data) > MAX_ARTIFACT_BYTES
        or not data.startswith(b"%PDF-")
        or hashlib.sha256(data).hexdigest() != link.revision
    ):
        raise _denied()
    return data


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
        if (
            protection_id(protection_record(row, link.filename, link.revision, link.session_id))
            != link.protection
        ):
            raise _denied()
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
        identity = _identity(root, link)
        if link.file_identity and link.file_identity != identity:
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
        for action in ("read", "download"):
            acl = collaboration_acl.evaluate_run_access(
                self.manager,
                view,
                principal_id=principal,
                action=action,
                resource_scope="customer_pdf",
            )
            if acl.get("allowed") is not True:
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

        state, sequence = window_state(self.catalog, link.run_id, link.revision)
        if state == "sealed" or identity != _identity(root, link):
            raise _denied()
        return root, sequence, identity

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
                record = protection_record(
                    row,
                    grant["filename"],
                    grant.get("pinned_revision"),
                    (
                        None
                        if row.get("execution_mode") == "external_harness"
                        else row.get("session_id")
                    ),
                )
                link = _Link(
                    protection=protection_id(record),
                    file_identity="",
                    run_id=run_id,
                    session_id=record["session_id"],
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
                snapshot = self._check(link, principal)
                link.file_identity = snapshot[2]
            except (OSError, StoreError):
                log.warning("delivery_link_issue_unavailable")
                raise _denied() from None
        # Let a concurrent revocation or correction commit while the PDF is read.
        try:
            _verified_pdf(snapshot[0], link)
        except (OSError, StoreError):
            log.warning("delivery_link_issue_read_failed")
            raise _denied() from None
        with self.catalog._exclusive():
            try:
                if self._check(link, principal) != snapshot:
                    raise _denied()
            except (OSError, StoreError):
                raise _denied() from None
            key = uuid4().hex
            links = self.catalog.data.setdefault("delivery_links", {})
            records = self.catalog.data.setdefault("delivery_protections", {})
            created = link.protection not in records
            if records.setdefault(link.protection, record) != record:
                raise _denied()
            links[key] = link.model_dump()
            try:
                self.catalog._save()
            except Exception:
                links.pop(key, None)
                if created:
                    records.pop(link.protection, None)
                log.error("delivery_link_save_failed")
                raise
            return key

    def _still_active(self, key, link):
        current = self.catalog.data.get("delivery_links", {}).get(key)
        record = self.catalog.data.get("delivery_protections", {}).get(link.protection)
        if (
            not link.file_identity
            or current != link.model_dump()
            or not record
            or protection_id(record) != link.protection
        ):
            raise _denied()

    def notice(self, key: str, principal: str) -> tuple[str, int]:
        """Host displays the message before binding its sequence to this reader and key."""
        with self.catalog._exclusive():
            try:
                link = _Link.model_validate(self.catalog.data.get("delivery_links", {}).get(key))
                _, sequence, _ = self._check(link, principal)
                self._still_active(key, link)
            except (OSError, StoreError, ValidationError):
                raise _denied() from None
            return (NOTICE if sequence else ""), sequence

    def download(self, key: str, principal: str, *, shown_sequence: int = 0) -> bytes:
        try:
            with self.catalog._exclusive():
                link = _Link.model_validate(self.catalog.data.get("delivery_links", {}).get(key))
                snapshot = self._check(link, principal)
                self._still_active(key, link)
                if type(shown_sequence) is not int or shown_sequence != snapshot[1]:
                    raise _denied()
            data = _verified_pdf(snapshot[0], link)
            with self.catalog._exclusive():
                if self._check(link, principal) != snapshot:
                    raise _denied()
                self._still_active(key, link)
                return data
        except (OSError, StoreError, ValidationError):
            log.warning("delivery_link_read_failed")
            raise _denied() from None
