"""Authorization, controlled delivery, upload/origin verification, and PDF helpers."""

from __future__ import annotations

import hashlib
import re
import time
from contextlib import suppress
from copy import deepcopy
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any

from fastapi import Request
from fastapi.responses import Response

from .. import delivery_access, delivery_window, draft_handoff, editor
from ..models import WorkflowError
from ._facade import _facade
from .schemas import IndependentFile


def _authorize_handoff_content(request: Request) -> None:
    _facade()._authorize_source_run(request, request.path_params.get("run_id"))


def _authorize_source_run(request: Request, run_id: str | None) -> None:
    if not run_id:
        return
    manager = request.app.state.research.report_workflows
    facade = _facade()
    with manager.catalog._exclusive():
        runs = manager.catalog.data["runs"]
        if run_id not in runs:
            return
        chain: set[str] = set()
        current = run_id
        while current is not None:
            if not isinstance(current, str) or current in chain or current not in runs:
                raise WorkflowError("报告来源链无法核实", "report_access_denied", 403)
            chain.add(current)
            row = runs[current]
            if row.get("trigger") == "handoff" or "source_handoff" in row:
                for ancestor in chain:
                    if (
                        ancestor != run_id
                        or request.scope["endpoint"] is not facade.report_handoff_get_run
                    ):
                        draft_handoff.get_run_handoff_route(ancestor, request)
                return
            current = (row.get("editor") or {}).get("source")


def _report_grant(request: Request) -> str | None:
    grant = request.headers.get("X-RWB-Report-Grant")
    if grant is not None:
        editor._require_harness_grant(request, grant)
        if not grant.strip():
            raise WorkflowError("连接标识为空", "report_grant_denied", 403)
    return grant


def _delivery_denied():
    return WorkflowError("请通过有效的受控交付链接访问", "delivery_link_unavailable", 403)


def _records(data):
    for key, record in data.get("delivery_protections", {}).items():
        if not isinstance(record, dict) or delivery_window.protection_id(record) != key:
            raise _delivery_denied()
        yield record
    # Old live entries still block raw reads, but require reissue for controlled access.
    yield from data.get("delivery_links", {}).values()


def _protected_run(data, run_id):
    linked = {link["run_id"] for link in _facade()._records(data)}
    # The first correction may precede issuance. A window is never a raw-read grant.
    windows = data.get("delivery_windows", {})
    if not isinstance(windows, dict):
        raise _delivery_denied()
    linked.update(key.partition(":")[0] for key in windows)
    seen = set()
    pending = [(run_id, False)]
    active = set()
    while pending:
        current, exiting = pending.pop()
        if exiting:
            active.remove(current)
            continue
        if current in linked or current in active or (active and current not in data["runs"]):
            return True
        if current in seen:
            continue
        active.add(current)
        pending.append((current, True))
        seen.add(current)
        row = data["runs"].get(current, {})
        pending.extend(
            (x, False)
            for x in ((row.get("editor") or {}).get("source"), row.get("revision_of"))
            if x
        )
    return False


def _guard_editor_preview(request, run_id):
    catalog = request.app.state.research.report_workflows.catalog
    with catalog._exclusive():
        if _facade()._protected_run(catalog.data, run_id):
            actor = draft_handoff.resolve_request_principal(request)
            if actor.auth_source == "local_resident":
                raise _delivery_denied()
            draft_handoff.enforce_report_project_write_boundary(actor)
            valid = getattr(request.app.state, "delivery_session_valid", None)
            if not callable(valid) or valid(request, actor.principal_id) is not True:
                raise _delivery_denied()


def upload_principal(request):
    try:
        actor = draft_handoff.resolve_request_principal(request)
    except WorkflowError as exc:
        if exc.code != "handoff_identity_required":
            raise
        return None
    if actor.auth_source == "local_resident":
        return None
    if actor.auth_source == "tenant_gateway" and not actor.is_primary:
        return None
    return actor.principal_id


def _reject_related(service, data, sid, fid, relative, digest, version=None):
    facade = _facade()
    files = service.store.session(sid)["files"]
    if [k for k, v in files.items() if v == relative] != [fid] or files.get(fid) != relative:
        raise _delivery_denied()
    for rid, row in data["runs"].items():
        if (
            row.get("session_id") == sid
            and facade._protected_run(data, rid)
            and any(item.get("sha256") == digest for item in row.get("artifacts", []))
        ):
            raise _delivery_denied()
    for record in facade._records(data):
        if digest == record["revision"] or any(
            item["sha256"] == digest for item in record.get("archives", [])
        ):
            raise _delivery_denied()
        if record.get("session_id") != sid:
            continue
        if relative == "outputs/" + record["filename"] or (
            version is not None and version == record.get("version")
        ):
            raise _delivery_denied()
        for item in record.get("archives", []):
            if item["path"] == relative or item["id"] == fid:
                raise _delivery_denied()


def _verify_upload(request, service, data, sid, fid, relative, digest):
    facade = _facade()
    valid = getattr(request.app.state, "delivery_session_valid", None)
    principal = facade.upload_principal(request)
    if (
        not principal
        or not callable(valid)
        or valid(request, principal) is not True
        or facade.upload_principal(request) != principal
    ):
        raise _delivery_denied()
    session = service.store.session(sid)
    if (
        len(PurePosixPath(relative).parts) != 2
        or "uploads" not in session.get("source_scope", ["uploads"])
        or hashlib.sha256(relative.encode()).hexdigest()[:24] != fid
        or session.get("upload_receipts", {}).get(fid)
        != {"session_id": sid, "path": relative, "sha256": digest, "principal": principal}
    ):
        raise _delivery_denied()
    facade._reject_related(service, data, sid, fid, relative, digest)


def _verify_origin(request, service, data, sid, fid, relative, action, digest):
    facade = _facade()
    resolver = getattr(request.app.state, "delivery_independent_file", None)
    valid = getattr(request.app.state, "delivery_session_valid", None)
    if not callable(resolver) or not callable(valid):
        raise _delivery_denied()
    actor = draft_handoff.resolve_request_principal(request)
    if actor.auth_source == "local_resident":
        raise _delivery_denied()
    if actor.auth_source == "tenant_gateway" and not actor.is_primary:
        raise _delivery_denied()
    if valid(request, actor.principal_id) is not True:
        raise _delivery_denied()
    proof = resolver(request, actor, sid, fid, action)
    if not isinstance(proof, IndependentFile) or proof != resolver(
        request, actor, sid, fid, action
    ):
        raise _delivery_denied()
    if (
        valid(request, actor.principal_id) is not True
        or draft_handoff.resolve_request_principal(request) != actor
    ):
        raise _delivery_denied()
    if (
        proof.principal,
        proof.session_id,
        proof.file_id,
        proof.path,
        proof.sha256,
        proof.action,
    ) != (actor.principal_id, sid, fid, relative, digest, action) or time.time() >= proof.expires:
        raise _delivery_denied()
    source = data["runs"].get(proof.source_run, {})
    if (
        source.get("id") != proof.source_run
        or source.get("session_id") != sid
        or source.get("status") != "completed"
        or source.get("finalization_status") != "finalized"
        or facade._protected_run(data, proof.source_run)
    ):
        raise _delivery_denied()
    archive = (source.get("finalization_binding") or {}).get("archive") or {}
    if archive.get("version_id") != proof.version or archive.get("quality_status") != "passed":
        raise _delivery_denied()
    facade._reject_related(service, data, sid, fid, relative, digest, proof.version)
    if relative.startswith("outputs/report-versions/"):
        if [
            (f.get("id"), f.get("sha256"))
            for f in archive.get("files", [])
            if f.get("path") == relative
        ] != [(fid, digest)]:
            raise _delivery_denied()
        from ...research_quality_service import receipt_archives

        matches = []
        for key, receipt in service.store.data["receipts"].items():
            if key.startswith(sid + ":"):
                for anchor, quality in receipt_archives(receipt):
                    for item in anchor["files"]:
                        if relative == "outputs/" + anchor["directory"] + "/" + item["stored_name"]:
                            matches.append(
                                (anchor["version_id"], item["sha256"], quality.get("status"))
                            )
        if (
            not re.fullmatch(r"[a-f0-9]{24}-[a-f0-9]{24}-[a-f0-9]{12}", proof.version)
            or PurePosixPath(relative).parent.as_posix()
            != "outputs/report-versions/" + proof.version
            or matches != [(proof.version, digest, "passed")]
        ):
            raise _delivery_denied()
    elif [
        f.get("sha256")
        for f in (source.get("finalization_binding") or {}).get("artifacts", [])
        if f.get("name") == PurePosixPath(relative).name
    ] != [digest]:
        raise _delivery_denied()


def open_session_file(request, service, sid, fid, relative, action):
    facade = _facade()
    manager = getattr(service, "report_workflows", None)
    if manager is None:
        raise _delivery_denied()
    with manager.catalog._exclusive():
        data = manager.catalog.data
        if service.store.session(sid)["files"].get(fid, "") != relative:
            raise _delivery_denied()
        protected = any(r.get("session_id") == sid for r in facade._records(data)) or any(
            row.get("session_id") == sid and facade._protected_run(data, rid)
            for rid, row in data["runs"].items()
        )
        if not protected:
            return service.store.open_file(sid, fid)
        is_input = relative.startswith("inputs/")
        if not is_input and not callable(
            getattr(request.app.state, "delivery_independent_file", None)
        ):
            raise _delivery_denied()
        stream, name = service.store.open_file(sid, fid)
        with stream:
            raw = stream.read(delivery_access.MAX_ARTIFACT_BYTES + 1)
        if (
            len(raw) > delivery_access.MAX_ARTIFACT_BYTES
            or PurePosixPath(relative).as_posix() != relative
        ):
            raise _delivery_denied()
        digest = hashlib.sha256(raw).hexdigest()
        if is_input:
            facade._verify_upload(request, service, data, sid, fid, relative, digest)
        else:
            facade._verify_origin(request, service, data, sid, fid, relative, action, digest)
        return BytesIO(raw), name


def _controlled_pdf(request, run_id, filename, preview):
    facade = _facade()
    keys = request.headers.getlist("X-RWB-Delivery-Link")
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        data = manager.catalog.data
        links = data.get("delivery_links", {})
        if not keys:
            # Revisions do not inherit the original grant or its download URL.
            if facade._protected_run(data, run_id):
                raise _delivery_denied()
            return None
        link = links.get(keys[0]) if len(keys) == 1 else None
        if (
            not isinstance(link, dict)
            or link.get("run_id") != run_id
            or link.get("filename") != filename
        ):
            raise _delivery_denied()
        link = deepcopy(link)
        resolve = getattr(request.app.state, "delivery_retention_resolver", None)
        if not callable(resolve):
            raise _delivery_denied()
        actor = draft_handoff.resolve_request_principal(request)
        if actor.auth_source == "local_resident":
            raise _delivery_denied()
        if actor.auth_source == "tenant_gateway" and not actor.is_primary:
            raise _delivery_denied()
        session_valid = getattr(request.app.state, "delivery_session_valid", None)
        if not callable(session_valid) or session_valid(request, actor.principal_id) is not True:
            raise _delivery_denied()

        def current_policy(bound_run, principal, name):
            if (
                bound_run != run_id
                or name != filename
                or principal != actor.principal_id
                or manager.catalog.data.get("delivery_links", {}).get(keys[0]) != link
            ):
                raise _delivery_denied()
            sid = link.get("session_id")
            if sid:
                from ...scenario_handoffs import trusted_context

                trusted_context(request.app.state.research, sid, check_capabilities=False)
            facade._authorize_source_run(request, bound_run)
            policy = resolve(bound_run, principal, name)
            if (
                draft_handoff.resolve_request_principal(request) != actor
                or session_valid(request, principal) is not True
                or (sequence and shown(request, principal, keys[0]) != sequence)
            ):
                raise _delivery_denied()
            return policy

        if manager.catalog.data.get("delivery_links", {}).get(keys[0]) != link:
            raise _delivery_denied()
        # Only the authenticated Host can attest a notice shown for this exact session.
        shown = getattr(request.app.state, "delivery_notice_sequence", None)
        sequence = shown(request, actor.principal_id, keys[0]) if callable(shown) else 0

    # Allow a revoke or pause to commit between the two locked checks.
    body = delivery_access.DeliveryLinks(manager, current_policy).download(
        keys[0], actor.principal_id, shown_sequence=sequence
    )
    return Response(
        body,
        media_type="application/pdf",
        headers={
            "Content-Disposition": "inline" if preview else "attachment",
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'self'",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _read_staged_pdf(manager: Any, run_id: str, filename: str) -> bytes:
    if not filename.lower().endswith(".pdf") or any(
        c in filename for c in ("/", "\\", "\x00", "..")
    ):
        raise WorkflowError("非法 PDF 产物文件名", "delivery_presend_invalid", 400)
    run_root = manager.catalog.run_path(run_id).resolve()
    candidates = [run_root / "outputs" / filename, run_root / filename]
    harness = getattr(manager, "harness", None)
    if harness is not None and hasattr(harness, "artifact_file"):
        with suppress(WorkflowError, OSError, KeyError, ValueError):
            path, _ = harness.artifact_file(run_id, filename)
            candidates.insert(0, path)
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if (
                not candidate.is_symlink()
                and resolved.is_relative_to(run_root)
                and resolved.is_file()
            ):
                data = resolved.read_bytes()
                if len(data) <= 32 * 1024 * 1024:
                    return data
        except OSError:
            continue
    raise WorkflowError("未找到待核验的已定稿 PDF 产物", "delivery_artifact_not_found", 404)
