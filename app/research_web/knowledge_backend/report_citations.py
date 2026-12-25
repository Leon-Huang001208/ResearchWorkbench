"""Live authorization of one pinned Knowledge excerpt for an account-bound report Host."""

from __future__ import annotations

import hashlib

from anyio import from_thread

from core.observability import get_logger

from ..store import StoreError
from .service import KnowledgeService, bounded, chunk_fingerprint
from .storage import SHA, canonical, digest, fail

log = get_logger(__name__)


def knowledge_source_id(evidence_id: str, excerpt: dict) -> str:
    """Bind both the immutable manifest and the exact frozen quote and locator."""
    return f"{evidence_id}:{digest(canonical(excerpt))}"


class KnowledgeCitationChecker:
    """Create per authenticated request with the principal's own KnowledgeService."""

    def __init__(self, service: KnowledgeService, *, principal_id: str):
        if not isinstance(principal_id, str) or not principal_id.strip():
            fail("knowledge_citation_denied", 403)
        self.service = service
        self.principal_id = principal_id

    def __call__(self, *, principal, source_kind, source_run_id):
        # FastAPI synchronous report handlers run on an AnyIO worker thread.
        try:
            return from_thread.run(self.verify, principal.principal_id, source_kind, source_run_id)
        except RuntimeError:
            log.warning("knowledge_citation_worker_unavailable")
            return False

    async def verify(self, principal_id, source_kind, source_id) -> bool:
        if principal_id != self.principal_id or source_kind != "knowledge_evidence":
            return False
        if not isinstance(source_id, str) or len(source_id) != 129:
            return False
        key, _, locator = source_id.partition(":")
        if not SHA.fullmatch(key) or not SHA.fullmatch(locator):
            return False
        try:
            return await self._check(key, locator)
        except (StoreError, OSError, KeyError, TypeError, ValueError, AttributeError):
            log.warning("knowledge_citation_unverified")
            return False

    @bounded
    async def _check(self, key, locator):
        service = self.service
        async with service.lock:
            evidence = service.store.read("evidence", key)
            matches = [e for e in evidence["excerpts"] if digest(canonical(e)) == locator]
            if len(matches) != 1:
                return False
            excerpt = matches[0]
            current = evidence.get("purpose") == "current_research"
            if current:
                sid = evidence["session_id"]
                client, binding, kb = await service._current_authorized(sid)
                if (
                    evidence["origin"] != binding["origin"]
                    or excerpt["hit_id"] not in evidence["receipt_ids"]
                ):
                    return False
                row = service._receipt(sid, excerpt["hit_id"], binding, kb)
                if (
                    row["document_version"] != excerpt["document_version"]
                    or excerpt["source_status"] != "current"
                ):
                    return False
                if not service.sync.status().get("enabled"):
                    return False
                published = service.sync.current_documents()
                if service._published_status(row, "current", published) != "current":
                    return False
            else:
                client, binding = await service._authorized()
                scope = service._scope(evidence["scope_id"], binding)
                rows = [r for r in scope["documents"] if r["document_id"] == excerpt["document_id"]]
                if len(rows) != 1 or rows[0] not in evidence["documents"]:
                    return False
                row = rows[0]
            if any(evidence[k] != binding[k] for k in ("user_id", "workspace_id")):
                return False
            if excerpt["original_sha256"] != row["sha256"] or excerpt["kb_id"] != row["kb_id"]:
                return False
            if row["kb_id"] not in {b["id"] for b in await client.knowledge_bases()}:
                return False
            doc = row["document_id"]
            meta = await client.document(doc)
            if meta["kb_id"] != row["kb_id"] or meta["id"] != doc:
                return False
            service._ready(meta)
            await service._verify_document(client, row)
            raw = await client.original(doc)
            if digest(raw) != row["sha256"]:
                return False
            chunks = await client.chunks(doc)
            if chunk_fingerprint(chunks) != row["chunks_sha256"]:
                return False
            keys = (
                "document_id",
                "kb_id",
                "chunk_id",
                "chunk_index",
                "start_at",
                "end_at",
                "content",
            )
            if not any(all(c[k] == excerpt[k] for k in keys) for c in chunks):
                return False
            meta = await client.document(doc)
            service._ready(meta)
            # WeKnora exposes MD5 as an advisory change indicator alongside our SHA-256.
            if meta.get("file_hash") and meta["file_hash"] != hashlib.md5(raw).hexdigest():
                return False
            if meta["id"] != doc or meta["kb_id"] != row["kb_id"]:
                return False
            if row["kb_id"] not in {b["id"] for b in await client.knowledge_bases()}:
                return False
            await service._still_authorized(binding)
            if current:
                service._session(sid)
                service._current_config(binding, kb, published)
                if (
                    not service.sync.status().get("enabled")
                    or service._receipt(sid, excerpt["hit_id"], binding, kb) != row
                ):
                    return False
            elif service._scope(evidence["scope_id"], binding) != scope:
                return False
            return service.store.read("evidence", key) == evidence
