"""WeKnora material facade; current user authorization precedes every upstream read."""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime
from functools import wraps
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import Field, StringConstraints

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import MaintenanceBusy, admission

from ..asset_directory import ranked_hits
from ..credential_backend import default_credential_backend
from ..store import StoreError
from .client import WeKnoraClient
from .configuration import checked_origin
from .current import CurrentResearch
from .models import StrictModel
from .storage import KnowledgeStore, canonical, digest, fail

log = get_logger(__name__)
RELEASE = "v0.9.0"
SOURCE_COMMIT = "f17ee8a8da901bd658a4cb25f40b5fd41adbfdd7"
OPERATION_TIMEOUT = 60


def bounded(operation):
    @wraps(operation)
    async def execute(*args, **kwargs):
        try:
            with admission():
                async with asyncio.timeout(OPERATION_TIMEOUT):
                    return await operation(*args, **kwargs)
        except TimeoutError:
            fail("knowledge_operation_timeout", 504)
        except MaintenanceBusy:
            fail("knowledge_maintenance_busy", 409)

    return execute


def _security_candidates(body, directory):
    insufficient = {
        "status": "insufficient_evidence",
        "subject_status": "unverified",
        "matched_count": None,
        "items": [],
    }
    snapshot = directory.offline_snapshot()
    if snapshot["status"] != "ready" or not snapshot.get("digest") or not snapshot.get("items"):
        return insufficient
    if any(not isinstance(row.get("code"), str) for row in snapshot["items"]):
        log.warning("knowledge_directory_invalid_code")
        return insufficient
    hits = ranked_hits(snapshot["items"], body.query)
    current = directory.offline_snapshot()
    if current["status"] != "ready" or current["digest"] != snapshot["digest"]:
        return insufficient
    count = len(hits)
    return {
        "status": "ambiguous" if count > 1 else "candidate" if count else "no_directory_match",
        "subject_status": "unverified",
        "provider": directory.provider,
        "market": "CN",
        "digest": snapshot["digest"],
        "matched_count": count,
        "items": [
            {key: row[key] for key in ("asset", "name", "asset_type", "exchange")}
            for _, row in hits[: body.limit]
        ],
    }


def chunk_fingerprint(chunks):
    keys = ("chunk_id", "document_id", "kb_id", "content", "chunk_index", "start_at", "end_at")
    rows = [{key: row[key] for key in keys} for row in chunks]
    if not rows or len({row["chunk_id"] for row in rows}) != len(rows):
        fail("knowledge_chunk_manifest_invalid", 502)
    return digest(canonical(sorted(rows, key=lambda row: row["chunk_id"])))


def timestamp(value: str):
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is None:
            raise ValueError("zone")
        return result
    except (ValueError, TypeError, AttributeError):
        fail("knowledge_source_time_unknown", 422)


class KnowledgeService(CurrentResearch):
    def __init__(self, store, *, credentials=None, client_factory=WeKnoraClient, origin=None):
        self.owner_store = store
        self.store = KnowledgeStore(store.root)
        self.credentials = credentials
        self.client_factory = client_factory
        self.origin = (
            origin if origin is not None else os.environ.get("RESEARCH_WEKNORA_ORIGIN", "")
        )
        self.namespace = "ResearchWorkbench.WeKnora." + self.store.owner
        self.lock = asyncio.Lock()
        from .sync import KnowledgeSyncService

        self.sync = KnowledgeSyncService(store.root, self._authorized)

    def status(self):
        binding = self.store.binding()
        try:
            origin = checked_origin(self.origin) if self.origin else None
        except StoreError:
            origin = None
        connection = self.store.connection()
        if binding and any(
            connection.get(key) != binding[key] for key in ("origin", "user_id", "workspace_id")
        ):
            connection = {}
        return {
            "enabled": origin is not None,
            "configured": binding is not None,
            "expected_release": RELEASE,
            "expected_source_commit": SOURCE_COMMIT,
            "workspace_id": binding["workspace_id"] if binding else None,
            "user_id": binding["user_id"] if binding else None,
            "connectivity": connection.get("connectivity", "not_verified"),
            "last_verified_at": connection.get("last_verified_at"),
            "live_acceptance": "NOT_RUN",
            "report_acceptance": "NOT_RUN",
            "management_url": origin,
            "credential_cleanup_pending": bool(binding and binding.get("retained_credentials")),
            "sync": self.sync_status(),
        }

    def sync_status(self):
        state = self.sync.status()
        binding = self.store.binding()
        if state.get("configured") and (not binding or not self.sync.matches_binding(binding)):
            from .sync import DEFAULT_ROOT

            return {
                "configured": False,
                "enabled": False,
                "reconfiguration_required": True,
                "source_root": str(DEFAULT_ROOT),
                "knowledge_base_id": None,
                "kb_id": None,
                "running": False,
                "last_scan_at": None,
                "last_scan_result": "not_run",
                "last_error": "knowledge_sync_binding_changed",
                "connectivity": "authentication_required",
                "current_count": 0,
                "pending_count": 0,
                "error_count": 0,
                "document_count": 0,
                "items": [],
            }
        return {**state, "reconfiguration_required": False}

    def _credentials(self):
        return self.credentials if self.credentials is not None else default_credential_backend()

    def _client(self, binding=None):
        if not self.origin:
            fail("knowledge_backend_disabled", 409)
        checked_origin(self.origin)
        binding = binding or self.store.binding()
        if not binding or binding.get("origin") != self.origin:
            fail("knowledge_binding_required", 401)
        try:
            token = self._credentials().get_password(self.namespace, binding["credential_ref"])
        except Exception:  # noqa: BLE001 - credential backends do not share exception types.
            fail("knowledge_credentials_unavailable", 503)
        if not token:
            fail("knowledge_reauthentication_required", 401)
        return self.client_factory(self.origin, token, binding["workspace_id"]), binding

    async def _authorized(self):
        try:
            client, binding = self._client()
            identity = await client.identity()
        except StoreError as exc:
            self.store.save_connection(
                {
                    "connectivity": (
                        "authentication_required" if exc.status in {401, 403} else "unavailable"
                    ),
                    "code": exc.code,
                }
            )
            raise
        if (
            identity.get("user_id") != binding["user_id"]
            or identity.get("workspace_id") != binding["workspace_id"]
        ):
            self.store.save_connection(
                {"connectivity": "authentication_required", "code": "knowledge_identity_changed"}
            )
            fail("knowledge_identity_changed", 403)
        self.store.save_connection(
            {
                "origin": binding["origin"],
                "user_id": binding["user_id"],
                "workspace_id": binding["workspace_id"],
                "connectivity": "verified",
                "last_verified_at": time.time(),
            }
        )
        return client, binding

    async def _still_authorized(self, binding):
        _, current = await self._authorized()
        if current != binding:
            fail("knowledge_binding_changed", 409)

    @bounded
    async def bind(self, token: str, workspace_id: str, *, expected_user_id=None):
        if not self.origin:
            fail("knowledge_backend_disabled", 409)
        async with self.lock:
            client = self.client_factory(self.origin, token, workspace_id)
            identity = await client.identity()
            if identity.get("workspace_id") != workspace_id:
                fail("knowledge_workspace_mismatch", 403)
            if expected_user_id is not None and identity.get("user_id") != expected_user_id:
                fail("knowledge_identity_changed", 403)
            reference = uuid4().hex
            old = self.store.binding()
            retained = list(
                dict.fromkeys(
                    [
                        *(old.get("retained_credentials", []) if old else []),
                        *([old["credential_ref"]] if old else []),
                    ]
                )
            )
            new_binding = {
                "origin": self.origin,
                "user_id": identity["user_id"],
                "workspace_id": workspace_id,
                "credential_ref": reference,
                "retained_credentials": retained,
                **({"sso_email": identity["sso_email"]} if identity.get("sso_email") else {}),
            }
            self.store.check_binding_budget(new_binding)
            backend = self._credentials()
            try:
                backend.set_password(self.namespace, reference, token)
                if backend.get_password(self.namespace, reference) != token:
                    fail("knowledge_credentials_unavailable", 503)
                self.store.save_binding(new_binding)
            except StoreError:
                try:
                    backend.delete_password(self.namespace, reference)
                except Exception:  # noqa: BLE001 - preserve an explicit recovery state.
                    fail("knowledge_binding_recovery_required", 503)
                raise
            except Exception:  # noqa: BLE001 - never include keychain messages or secrets.
                try:
                    backend.delete_password(self.namespace, reference)
                except Exception:  # noqa: BLE001
                    fail("knowledge_binding_recovery_required", 503)
                fail("knowledge_binding_failed", 503)
            # Successful replacement invalidates the prior credential slot; failures remain visible.
            remaining = []
            for old_ref in retained:
                try:
                    if backend.get_password(self.namespace, old_ref) is not None:
                        backend.delete_password(self.namespace, old_ref)
                except Exception:  # noqa: BLE001
                    log.warning("knowledge_previous_credential_retained")
                    remaining.append(old_ref)
            if remaining != retained:
                self.store.save_binding({**new_binding, "retained_credentials": remaining})
            self.store.save_connection(
                {
                    "origin": self.origin,
                    "user_id": identity["user_id"],
                    "workspace_id": workspace_id,
                    "connectivity": "verified",
                    "last_verified_at": time.time(),
                }
            )
            log.info("knowledge_user_bound")
            return self.status()

    @bounded
    async def login(self, email, password):
        if not self.origin:
            fail("knowledge_backend_disabled", 409)
        checked_origin(self.origin)
        try:
            result = await WeKnoraClient.login(self.origin, email, password)
            return await self.bind(
                result["token"], result["workspace_id"], expected_user_id=result["user_id"]
            )
        except StoreError as exc:
            if exc.status in {401, 403}:
                fail("knowledge_login_failed", 401)
            raise

    @bounded
    async def current_query(self, body, *, host=None, caller_session_id=None):
        grant = await self._formal_grant(body.session_id, host, caller_session_id)
        if grant is None:
            return await self._current_query(body)
        return await self._formal_query(body, grant, host)

    @bounded
    async def current_read(self, body, *, host=None, caller_session_id=None):
        grant = await self._formal_grant(body.session_id, host, caller_session_id)
        if grant is None:
            return await self._current_read(body)
        return await self._formal_read(body, grant, host)

    @bounded
    async def security_candidates(self, body, directory):
        result = await asyncio.to_thread(_security_candidates, body, directory)
        log.info("knowledge_security_candidates", status=result["status"])
        return result

    @bounded
    async def attribution(self, body):
        result = await self._attribution(body)
        log.info("knowledge_attribution_read", originals=result["distinct_originals"])
        return result

    @bounded
    async def reuse(self, body):
        from .models import AttributionRead

        verified = await self._attribution(
            AttributionRead(
                mode="attribution", session_id=body.session_id, evidence_ids=body.evidence_ids
            )
        )
        now = datetime.now(ZoneInfo("UTC"))
        groups = {}
        for item in verified["items"]:
            group = groups.setdefault(
                item["subject"],
                {
                    "subject": item["subject"],
                    "subject_status": "unverified",
                    "items": [],
                    "candidate_indices": [],
                    "challenge_indices": [],
                },
            )
            index = len(group["items"])
            if item["category"] in ("conclusion", "experience"):
                group["candidate_indices"].append(index)
                deadline = item.get("verify_by")
                item["review_due"] = datetime.fromisoformat(deadline) <= now if deadline else None
                item["conditions_missing"] = not (item.get("conditions") or "").strip()
            if item["category"] == "counterevidence" or item["stance"] == "challenges":
                group["challenge_indices"].append(index)
            group["items"].append(item)
        candidates = [group for group in groups.values() if group["candidate_indices"]]
        log.info("knowledge_reuse_read", groups=len(candidates))
        return {
            "groups": candidates,
            "checked_at": now.isoformat(),
            "historical_eligible": verified["historical_eligible"],
            "formal_report_status": verified["formal_report_status"],
        }

    @bounded
    async def current_freeze(self, body):
        return await self._current_freeze(body)

    @bounded
    async def configure_sync(self, body):
        return await self.sync.configure(body.knowledge_base_id, body.enabled)

    @bounded
    async def intake(self, body):
        from .intake import intake

        async with self.lock, self.sync.lock:
            return await intake(self.sync, body)

    @bounded
    async def parse_text(self, body):
        from .passages import parse_text

        async with self.lock, self.sync.lock:
            return await parse_text(self.sync, body)

    @bounded
    async def scan_sync(self):
        _, binding = await self._authorized()
        if self.sync.status().get("configured") and not self.sync.matches_binding(binding):
            fail("knowledge_sync_binding_changed", 403)
        return await self.sync.scan(force=True)

    @bounded
    async def bases(self):
        client, _ = await self._authorized()
        return {"items": await client.knowledge_bases()}

    def _scope(self, identifier, binding):
        scope = self.store.read("scopes", identifier)
        if any(scope.get(key) != binding[key] for key in ("user_id", "workspace_id", "origin")):
            fail("knowledge_scope_identity_mismatch", 403)
        return scope

    def _preserved_session(self, record, binding):
        self._session(record["session_id"])
        if not self.sync.status().get("enabled"):
            fail("knowledge_sync_disabled", 409)
        self._current_config(binding, record["documents"][0]["kb_id"])

    @bounded
    async def preserved(self, identifier: str, sha: str | None = None):
        """Authorize the requested representation without changing the frozen record."""
        async with self.lock:
            client, binding = await self._authorized()
            record = self.store.read("evidence", identifier)
            documents = record["documents"]
            if not documents or any(
                record.get(key) != binding[key] for key in ("user_id", "workspace_id")
            ):
                fail("knowledge_evidence_identity_mismatch", 403)
            current = record.get("purpose") == "current_research"
            libraries = {row["kb_id"] for row in documents}
            if current:
                if record.get("origin") != binding["origin"] or len(libraries) != 1:
                    fail("knowledge_evidence_identity_mismatch", 403)
                self._preserved_session(record, binding)
            elif record.get("scope_id"):
                scope = self._scope(record["scope_id"], binding)
                if any(row not in scope["documents"] for row in documents):
                    fail("knowledge_document_outside_scope", 403)
            else:
                fail("knowledge_evidence_identity_mismatch", 403)

            selected = [row for row in documents if sha is None or row["sha256"] == sha]
            if not selected:
                fail("knowledge_file_not_found", 404)
            if not libraries <= {item["id"] for item in await client.knowledge_bases()}:
                fail("knowledge_library_access_revoked", 403)
            for row in selected:
                doc_id = row["document_id"]
                meta = await client.document(doc_id)
                if meta["kb_id"] != row["kb_id"]:
                    fail("knowledge_library_access_revoked", 403)
                self._ready(meta)
                if sha is None:
                    if chunk_fingerprint(await client.chunks(doc_id)) != row["chunks_sha256"]:
                        fail("knowledge_chunks_changed")
                elif digest(await client.original(doc_id)) != sha:
                    fail("knowledge_original_changed")

            if not libraries <= {item["id"] for item in await client.knowledge_bases()}:
                fail("knowledge_library_access_revoked", 403)
            await self._still_authorized(binding)
            if current:
                self._preserved_session(record, binding)
            log.info("knowledge_preserved_authorized", download=sha is not None)
            if sha is None:
                return {key: value for key, value in record.items() if key != "attributions"}
            raw = self.store.original(identifier, sha)
            if digest(raw) != sha:
                fail("knowledge_evidence_integrity")
            return raw

    @bounded
    async def research_scope(self, identifier, as_of=None):
        client, binding = await self._authorized()
        scope = self._scope(identifier, binding)
        if (
            as_of
            and timestamp(scope["cutoff"]).astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
            > as_of
        ):
            fail("knowledge_scope_after_research_cutoff", 422)
        if len({row["kb_id"] for row in scope["documents"]}) > 10:
            fail("knowledge_research_scope_too_wide", 422)
        available = {item["id"] for item in await client.knowledge_bases()}
        if not {row["kb_id"] for row in scope["documents"]} <= available:
            fail("knowledge_library_access_revoked", 403)
        for row in scope["documents"]:
            meta = await client.document(row["document_id"])
            self._ready(meta)
            if meta["kb_id"] != row["kb_id"]:
                fail("knowledge_upstream_scope_violation", 502)
        await self._still_authorized(binding)
        return scope

    @bounded
    async def create_scope(self, body):
        if body.confirm_source_times is not True:
            fail("knowledge_source_approval_required", 403)
        cutoff = timestamp(body.cutoff)
        if len({row.document_id for row in body.documents}) != len(body.documents):
            fail("knowledge_duplicate_document", 422)
        # Reject future/unknown material before any remote retrieval or embedding request.
        if any(timestamp(row.available_at) > cutoff for row in body.documents):
            fail("knowledge_source_after_cutoff", 422)
        async with self.lock:
            client, binding = await self._authorized()
            documents = []
            for approval in body.documents:
                meta = await client.document(approval.document_id)
                self._ready(meta)
                raw = await client.original(approval.document_id)
                chunks = await client.chunks(approval.document_id)
                documents.append(
                    {
                        "document_id": approval.document_id,
                        "kb_id": meta["kb_id"],
                        "title": meta["title"],
                        "sha256": digest(raw),
                        "chunks_sha256": chunk_fingerprint(chunks),
                        "available_at": approval.available_at,
                        "time_evidence": approval.time_evidence,
                    }
                )
            await self._still_authorized(binding)
            return self.store.create(
                "scopes",
                {
                    "origin": self.origin,
                    "user_id": binding["user_id"],
                    "workspace_id": binding["workspace_id"],
                    "report_period": body.report_period,
                    "cutoff": body.cutoff,
                    "documents": documents,
                    "time_approval": "authenticated_user",
                },
            )

    @staticmethod
    def _ready(meta):
        if meta.get("parse_status") != "completed" or meta.get("enable_status") != "enabled":
            fail("knowledge_document_not_ready", 409)

    async def _verify_document(self, client, row):
        raw = await client.original(row["document_id"])
        chunks = await client.chunks(row["document_id"])
        if digest(raw) != row["sha256"]:
            fail("knowledge_original_changed")
        if chunk_fingerprint(chunks) != row["chunks_sha256"]:
            fail("knowledge_chunks_changed")
        return raw, chunks

    @bounded
    async def search(self, body, *, canonical_hits=False):
        client, binding = await self._authorized()
        ids = body.document_ids
        bases = body.knowledge_base_ids
        scope = self._scope(body.scope_id, binding) if body.scope_id else None
        if scope:
            allowed = {row["document_id"]: row for row in scope["documents"]}
            if ids is not None and not set(ids) <= set(allowed):
                fail("knowledge_document_outside_scope", 403)
            ids = list(allowed) if ids is None else ids
            if not set(bases) <= {row["kb_id"] for row in allowed.values()}:
                fail("knowledge_library_outside_scope", 403)
            # Recheck original bytes prior to admitting any hits from the frozen corpus.
            approved_chunks = {}
            for identifier in ids:
                _, chunks = await self._verify_document(client, allowed[identifier])
                approved_chunks.update(
                    {(chunk["document_id"], chunk["chunk_id"]): chunk for chunk in chunks}
                )
        hits = await client.search(body.query, bases, ids, limit=8)
        if scope and any(
            hit["document_id"] not in ids or hit["kb_id"] != allowed[hit["document_id"]]["kb_id"]
            for hit in hits
        ):
            fail("knowledge_upstream_scope_violation", 502)
        if scope:
            for hit in hits:
                original = approved_chunks.get((hit["document_id"], hit["chunk_id"]))
                if (
                    original is None
                    or hit["document_id"] != original["document_id"]
                    or not hit["content"]
                    or hit["content"] not in original["content"]
                ):
                    fail("knowledge_chunks_changed")
        if scope and canonical_hits:
            hits = [approved_chunks[(hit["document_id"], hit["chunk_id"])] for hit in hits]
        await self._still_authorized(binding)
        return {"items": hits, "scope_id": body.scope_id, "generated_answer": False}

    @bounded
    async def read(self, body):
        client, binding = await self._authorized()
        if body.scope_id:
            scope = self._scope(body.scope_id, binding)
            row = next(
                (row for row in scope["documents"] if row["document_id"] == body.document_id), None
            )
            if not row:
                fail("knowledge_document_outside_scope", 403)
            _, approved_chunks = await self._verify_document(client, row)
        meta = await client.document(body.document_id)
        self._ready(meta)
        chunks = approved_chunks if body.scope_id else await client.chunks(body.document_id)
        await self._still_authorized(binding)
        return {"document": meta, "chunks": chunks}

    @bounded
    async def freeze(self, body):
        async with self.lock:
            client, binding = await self._authorized()
            scope = self._scope(body.scope_id, binding)
            allowed = {row["document_id"]: row for row in scope["documents"]}
            if not set(body.chunks) <= set(allowed):
                fail("knowledge_document_outside_scope", 403)
            documents, excerpts, files = [], [], {}
            for identifier, selection in sorted(body.chunks.items()):
                if not selection or len(selection) > 20 or len(set(selection)) != len(selection):
                    fail("knowledge_chunk_selection_invalid", 422)
                row = allowed[identifier]
                raw, current_chunks = await self._verify_document(client, row)
                chunks = {item["chunk_id"]: item for item in current_chunks}
                if not set(selection) <= set(chunks):
                    fail("knowledge_chunk_not_found", 404)
                if digest(await client.original(identifier)) != row["sha256"]:
                    fail("knowledge_original_changed")
                files[row["sha256"] + ".bin"] = raw
                documents.append(row)
                for key in selection:
                    chunk = chunks[key]
                    if chunk["document_id"] != identifier or chunk["kb_id"] != row["kb_id"]:
                        fail("knowledge_upstream_scope_violation", 502)
                    excerpts.append(
                        {
                            **chunk,
                            "content_sha256": digest(chunk["content"].encode()),
                            "original_sha256": row["sha256"],
                        }
                    )
            await self._still_authorized(binding)
            return self.store.create(
                "evidence",
                {
                    "scope_id": body.scope_id,
                    "report_period": scope["report_period"],
                    "cutoff": scope["cutoff"],
                    "workspace_id": binding["workspace_id"],
                    "user_id": binding["user_id"],
                    "documents": documents,
                    "excerpts": excerpts,
                    "formal_report_status": "NOT_ACCEPTED",
                },
                files,
            )


StableId = Annotated[str, StringConstraints(min_length=1, max_length=512, pattern=r"^\S+$")]


class TeamEvidenceSource(StrictModel):
    kb_id: StableId
    document_id: StableId
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    chunks_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TeamEvidence(StrictModel):
    visibility: Literal["team"]
    kind: Literal["knowledge_evidence"]
    team_id: StableId
    project_id: StableId
    object_id: StableId
    version: StableId
    author_id: StableId
    owner_id: StableId | None
    sources: list[TeamEvidenceSource] = Field(min_length=1)


class TeamEvidenceIndex(StrictModel):
    actor_id: StableId
    team_id: StableId
    project_id: StableId
    origin: StableId
    workspace_id: StableId
    user_id: StableId
    items: list[TeamEvidence]


class KnowledgeTeamItems:
    """Read only server-published project references with the current actor's client."""

    def __init__(self, service: KnowledgeService, index=None):
        self.service = service
        self.index = index

    def _snapshot(self, request, binding):
        if self.index is None:
            fail("knowledge_team_index_unavailable", 503)
        try:
            raw = self.index(**request)
            # Validate a fresh copy, never retain a live reference through network reads.
            snapshot = TeamEvidenceIndex.model_validate(raw) if isinstance(raw, dict) else None
        except Exception:  # noqa: BLE001 - redact provider errors.
            snapshot = None
        if snapshot is None:
            fail("knowledge_team_index_unavailable", 503)
        expected = {**request, **{k: binding[k] for k in ("origin", "user_id", "workspace_id")}}
        if any(getattr(snapshot, k) != v for k, v in expected.items()):
            fail("knowledge_team_identity_mismatch", 403)
        if any(
            (item.team_id, item.project_id) != (snapshot.team_id, snapshot.project_id)
            for item in snapshot.items
        ):
            fail("knowledge_team_index_mismatch", 403)
        return snapshot.model_copy(deep=True)

    async def _visible(self, client, item, libraries, *, recheck):
        for source in item.sources:
            if source.kb_id not in libraries:
                return False
            try:
                meta = await client.document(source.document_id)
                if meta["kb_id"] != source.kb_id or meta["id"] != source.document_id:
                    return False
                self.service._ready(meta)
                if recheck:
                    chunks = await client.chunks(source.document_id)
                    if chunk_fingerprint(chunks) != source.chunks_sha256:
                        return False
                    if digest(await client.original(source.document_id)) != source.sha256:
                        return False
                    meta = await client.document(source.document_id)
                    if meta["kb_id"] != source.kb_id or meta["id"] != source.document_id:
                        return False
                    self.service._ready(meta)
                else:
                    await self.service._verify_document(client, source.model_dump())
            except StoreError as exc:
                if exc.status in (403, 404) or exc.code in {
                    "knowledge_document_not_ready",
                    "knowledge_original_changed",
                    "knowledge_chunks_changed",
                }:
                    return False
                raise
        return True

    @bounded
    async def list_team_items(self, *, actor_id, team_id, project_id):
        request = {"actor_id": actor_id, "team_id": team_id, "project_id": project_id}
        if not all(isinstance(v, str) and v.strip() for v in request.values()):
            fail("knowledge_team_identity_mismatch", 403)
        async with self.service.lock:
            client, binding = await self.service._authorized()
            snapshot = self._snapshot(request, binding)
            libraries = {row["id"] for row in await client.knowledge_bases()}
            candidates = [
                item
                for item in snapshot.items
                if await self._visible(client, item, libraries, recheck=False)
            ]
            # A later download can revoke an earlier document in the same list.
            await self.service._still_authorized(binding)
            if self._snapshot(request, binding) != snapshot:
                fail("knowledge_team_index_changed", 409)
            libraries = {row["id"] for row in await client.knowledge_bases()}
            visible = [
                item
                for item in candidates
                if await self._visible(client, item, libraries, recheck=True)
            ]
            libraries = {row["id"] for row in await client.knowledge_bases()}
            await self.service._still_authorized(binding)
            if self._snapshot(request, binding) != snapshot:
                fail("knowledge_team_index_changed", 409)
            return [
                item.model_dump(
                    include={
                        "kind",
                        "team_id",
                        "project_id",
                        "object_id",
                        "version",
                        "author_id",
                        "owner_id",
                    }
                )
                for item in visible
                if all(source.kb_id in libraries for source in item.sources)
            ]
