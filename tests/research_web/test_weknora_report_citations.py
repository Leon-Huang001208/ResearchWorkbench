"""Synthetic frozen citations, reopened from disk with a fresh account Host."""

from dataclasses import replace

import pytest
from anyio import to_thread

from app.research_web.knowledge_backend import models
from app.research_web.knowledge_backend.report_citations import (
    KnowledgeCitationChecker,
    knowledge_source_id,
)
from app.research_web.knowledge_backend.service import KnowledgeService
from app.research_web.report_workflows import correction_impact as report
from app.research_web.store import Store, StoreError
from tests.research_web import delivery_presend_cases, test_weknora_service
from tests.research_web.test_weknora_current import CurrentSync

knowledge = test_weknora_service.knowledge


@pytest.fixture
def case():
    return delivery_presend_cases.DeliveryPresendCases().case.__wrapped__(
        delivery_presend_cases.DeliveryPresendCases()
    )


async def _prepare(knowledge, lane):
    service, upstream, credentials = knowledge
    if lane == "current":
        session = service.owner_store.create("fingpt", "Synthetic citation")
        session.update(created=True, source_scope=["uploads"])
        service.owner_store.save()
        service.sync = CurrentSync(upstream)
        sid = session["id"]
        query = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
        frozen = await service.current_freeze(
            models.CurrentFreeze(session_id=sid, hit_ids=[query["items"][0]["hit_id"]])
        )
    else:
        scope = await service.create_scope(test_weknora_service.approved())
        frozen = await service.freeze(models.Freeze(scope_id=scope["id"], chunks={"d1": ["c1"]}))
    source = knowledge_source_id(frozen["id"], frozen["excerpts"][0])
    assert await KnowledgeCitationChecker(service, principal_id="alice").verify(
        "alice", "knowledge_evidence", source
    )
    other = KnowledgeService(
        Store(service.store.root),
        credentials=credentials,
        client_factory=upstream.factory,
        origin=service.origin,
    )
    if lane == "current":
        other.sync = CurrentSync(upstream)
    return other, upstream, frozen, source, KnowledgeCitationChecker(other, principal_id="alice")


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", ["scope", "current"])
@pytest.mark.parametrize(
    "loss",
    [
        "original",
        "chunks",
        "account",
        "library",
        "download",
        "document",
        "offline",
        "missing",
        "file",
        "late",
        "mid_revoke",
        "binding",
        "manifest",
        "metadata",
    ],
)
async def test_report_citation_reopened(knowledge, lane, loss):
    service, upstream, frozen, source, checker = await _prepare(knowledge, lane)
    principal = report.PrincipalContext("alice")
    entry = report.CitationEntryInput(
        citation_id="c", source_kind="knowledge_evidence", source_id=source
    ).model_dump()

    def check():
        report._check_citations([entry], principal, checker)

    await to_thread.run_sync(check)
    assert not await checker.verify("bob", "knowledge_evidence", source)
    assert not await checker.verify("alice", "capture_ref", source)
    assert not await checker.verify("alice", "knowledge_evidence", source[:65] + "0" * 64)
    assert not await checker.verify("alice", "knowledge_evidence", "0" * 64 + source[64:])
    assert not await checker.verify("alice", "knowledge_evidence", frozen["id"])
    root = service.store.root / "knowledge-backend"
    if loss == "original":
        upstream.original_bytes = b"other"
    elif loss == "chunks":
        upstream.hit["content"] = "private revision"
    elif loss == "account":
        upstream.active = False
    elif loss == "library":

        async def revoked():
            return []

        upstream.knowledge_bases = revoked
    elif loss == "download":
        upstream.download_allowed = False
    elif loss in ("document", "offline"):

        async def missing(_identifier):
            raise StoreError(
                "private revision", "weknora_not_found", 404 if loss == "document" else 503
            )

        upstream.document = missing
    elif loss == "file":
        (root / "evidence" / frozen["id"] / (frozen["documents"][0]["sha256"] + ".bin")).unlink()
    elif loss == "missing":
        kind, key = (
            ("scopes", frozen["scope_id"])
            if lane == "scope"
            else ("receipts", frozen["receipt_ids"][0])
        )
        (root / kind / key / "manifest.json").unlink()
    elif loss == "manifest":
        (root / "evidence" / frozen["id"] / "manifest.json").unlink()
    elif loss == "metadata":
        original = upstream.original
        reads = 0

        async def revised(identifier):
            nonlocal reads
            raw = await original(identifier)
            reads += 1
            if reads == 2:
                upstream.original_bytes = b"private revision"
            return raw

        upstream.original = revised
    elif loss == "binding":
        (root / "binding.json").unlink()
    elif loss == "mid_revoke":
        chunks = upstream.chunks

        async def read(identifier):
            result = await chunks(identifier)
            upstream.download_allowed = False
            return result

        upstream.chunks = read
    else:
        download = upstream.original
        calls = 0

        async def changed(identifier):
            nonlocal calls
            data = await download(identifier)
            calls += 1
            if calls == 2:
                upstream.hit["content"] = "private revision"
            return data

        upstream.original = changed
    with pytest.raises(report.WorkflowError) as error:
        await to_thread.run_sync(check)
    assert error.value.status == 403 and error.value.code == "correction_source_denied"
    assert all(s not in str(error.value) for s in (source, "private revision", "A cited paragraph"))
    if loss not in ("file", "manifest"):
        assert service.store.read("evidence", frozen["id"]) == frozen


@pytest.mark.asyncio
async def test_report_same_bytes_new_publication(knowledge):
    service, _, _, source, checker = await _prepare(knowledge, "current")
    assert await checker.verify("alice", "knowledge_evidence", source)
    service.sync.rows[0]["version"] += 1
    assert not await checker.verify("alice", "knowledge_evidence", source)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["download", "chunks", "original"])
async def test_report_live_delivery(knowledge, case, change):
    _, upstream, _, source, checker = await _prepare(knowledge, "scope")
    run, live, _, _ = case

    def resolve():
        allowed = checker(
            principal=report.PrincipalContext("alice"),
            source_kind="knowledge_evidence",
            source_run_id=source,
        )
        return replace(live, authorized=live.authorized and allowed)

    def read():
        if change == "download":
            upstream.download_allowed = False
        elif change == "chunks":
            upstream.hit["content"] = "revised"
        else:
            upstream.original_bytes = b"revised"
        return b"%PDF-1.7\nfixture"

    assert await to_thread.run_sync(lambda: run(resolve=resolve)) == "ready"
    assert await to_thread.run_sync(lambda: run(resolve=resolve, read=read)) == "blocked"
