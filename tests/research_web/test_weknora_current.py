"""Current material queries keep the authenticated session and exact cited version."""

import copy
import hashlib

import pytest

from app.research_web.knowledge_backend import models
from app.research_web.store import StoreError
from tests.research_web import test_weknora_service as fixtures


class CurrentSync:
    def __init__(self, upstream):
        self.original_bytes = upstream.original_bytes
        self.pins = {}
        self.rows = [
            {
                "document_id": "d1",
                "kb_id": "kb1",
                "path": "paper.pdf",
                "version": 1,
                "sha256": hashlib.sha256(upstream.original_bytes).hexdigest(),
                "md5": hashlib.md5(upstream.original_bytes).hexdigest(),
            }
        ]

    def status(self):
        return {"configured": True, "enabled": True, "knowledge_base_id": "kb1"}

    def current_documents(self):
        return copy.deepcopy(self.rows)

    def matches_binding(self, binding):
        return binding["user_id"] == "user-a"

    def close(self):
        pass

    def snapshot(self, sha):
        if sha not in self.pins:
            raise StoreError("missing", "knowledge_sync_snapshot_unavailable", 404)
        return self.pins[sha]

    def pin_snapshot(self, sha, raw):
        assert hashlib.sha256(raw).hexdigest() == sha
        assert sha not in self.pins or self.pins[sha] == raw
        self.pins[sha] = raw


@pytest.fixture(autouse=True)
def stable_storage_capacity(monkeypatch):
    from app.research_web.knowledge_backend import storage

    monkeypatch.setattr(storage, "_available_bytes", lambda root: 100 * 1024**3, raising=False)


@pytest.fixture
async def current(tmp_path, monkeypatch):
    service, upstream, _ = await fixtures.knowledge.__wrapped__(tmp_path, monkeypatch)
    row = service.owner_store.create("fingpt", "Current research")
    row.update(created=True, source_scope=["uploads"])
    service.owner_store.save()
    service.sync = CurrentSync(upstream)
    return service, upstream, row["id"]


@pytest.mark.asyncio
async def test_current_query_uses_saved_ids_without_report_scope(current):
    service, upstream, sid = current
    result = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert ("search", "q", ["kb1"], ["d1"], 8) in upstream.calls
    assert not (service.store.root / "knowledge-backend/scopes").exists()
    item = result["items"][0]
    assert item["source_id"] == "knowledge:" + item["hit_id"]
    assert item["historical_eligible"] is False
    assert "document_id" not in item and "kb_id" not in item
    assert service.store.read("receipts", item["hit_id"])["session_id"] == sid


@pytest.mark.asyncio
async def test_current_query_batches_current_ids_then_ranks_global_top8(current):
    service, upstream, sid = current
    service.sync.rows = [dict(service.sync.rows[0], document_id=f"d{i}") for i in range(130)]

    async def search(query, bases, identifiers, limit):
        upstream.calls.append(("batch", identifiers))
        identifier = max(identifiers, key=lambda key: int(key[1:]))
        return [dict(upstream.hit, document_id=identifier, score=float(identifier[1:]))]

    async def chunks(identifier):
        return [dict(upstream.hit, document_id=identifier)]

    upstream.search, upstream.chunks = search, chunks
    result = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert [
        len(call[1]) for call in upstream.calls if isinstance(call, tuple) and call[0] == "batch"
    ] == [128, 2]
    assert result["items"][0]["document_version"] == 1
    receipt = service.store.read("receipts", result["items"][0]["hit_id"])
    assert receipt["document_id"] == "d129"


@pytest.mark.asyncio
async def test_current_query_rejects_foreign_or_excluded_session_before_network(current):
    service, upstream, sid = current
    upstream.calls.clear()
    for other in ("00000000-0000-0000-0000-000000000000",):
        with pytest.raises(StoreError):
            await service.current_query(models.CurrentQuery(session_id=other, query="q"))
    service.owner_store.session(sid)["source_scope"] = ["web"]
    with pytest.raises(StoreError) as error:
        await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert error.value.code == "research_source_excluded"
    assert upstream.calls == []


@pytest.mark.asyncio
async def test_current_read_preserves_original_chunk_when_upstream_changes(current):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    upstream.original_bytes = b"new version"
    upstream.hit["content"] = "new paragraph"
    result = await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
    assert result["content"] == "A cited paragraph"
    assert result["source_status"] == "changed"
    assert result["sha256"] == hit["sha256"]


@pytest.mark.asyncio
async def test_current_read_deleted_source_keeps_receipt_but_revocation_denies(current):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]

    async def missing(_identifier):
        raise StoreError("missing", "weknora_not_found", 404)

    upstream.document = missing
    result = await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
    assert result["source_status"] == "deleted"
    upstream.active = False
    with pytest.raises(StoreError) as error:
        await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
    assert error.value.code == "weknora_auth_denied"


@pytest.mark.asyncio
async def test_current_read_rejects_cross_session_receipt(current):
    service, _, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    other = service.owner_store.create("fingpt", "Other")
    other["created"] = True
    with pytest.raises(StoreError) as error:
        await service.current_read(models.CurrentRead(session_id=other["id"], hit_id=hit["hit_id"]))
    assert error.value.code == "knowledge_hit_session_mismatch"


@pytest.mark.asyncio
async def test_current_freeze_uses_receipt_bytes_and_never_grants_pit(current):
    service, upstream, sid = current
    original = upstream.original_bytes
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    upstream.original_bytes = b"replacement"
    result = await service.current_freeze(
        models.CurrentFreeze(session_id=sid, hit_ids=[hit["hit_id"]])
    )
    assert service.store.original(result["id"], hit["sha256"]) == original
    assert result["historical_eligible"] is False
    assert result["excerpts"][0]["content"] == "A cited paragraph"


@pytest.mark.asyncio
async def test_current_query_rejects_sync_hash_drift_and_kb_revoke(current):
    service, upstream, sid = current
    upstream.original_bytes = b"changed without directory sync"
    with pytest.raises(StoreError) as error:
        await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert error.value.code == "knowledge_current_version_changed"

    async def denied():
        return []

    upstream.knowledge_bases = denied
    with pytest.raises(StoreError) as error:
        await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert error.value.code == "knowledge_library_access_revoked"


@pytest.mark.asyncio
async def test_current_query_deduplicates_copies_of_same_verified_document(current):
    service, upstream, sid = current
    service.sync.rows.append(dict(service.sync.rows[0], path="duplicate.pdf"))
    result = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert len(result["items"]) == 1
    assert ("search", "q", ["kb1"], ["d1"], 8) in upstream.calls


@pytest.mark.asyncio
async def test_current_query_revocation_before_commit_publishes_no_receipt(current):
    service, upstream, sid = current
    original_chunks = upstream.chunks

    async def revoke(identifier):
        result = await original_chunks(identifier)
        upstream.active = False
        return result

    upstream.chunks = revoke
    with pytest.raises(StoreError) as error:
        await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert error.value.code == "weknora_auth_denied"
    assert not (service.store.root / "knowledge-backend/receipts").exists()
    assert service.status()["connectivity"] == "authentication_required"


@pytest.mark.asyncio
async def test_current_query_sync_change_before_commit_publishes_no_receipt(current):
    service, upstream, sid = current
    original_chunks = upstream.chunks

    async def supersede(identifier):
        result = await original_chunks(identifier)
        service.sync.rows[0]["version"] = 2
        return result

    upstream.chunks = supersede
    with pytest.raises(StoreError) as error:
        await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert error.value.code == "knowledge_current_version_changed"
    assert not (service.store.root / "knowledge-backend/receipts").exists()


@pytest.mark.asyncio
async def test_current_read_retains_chunk_when_reparse_is_pending(current):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    original_document = upstream.document

    async def pending(identifier):
        return {**(await original_document(identifier)), "parse_status": "pending"}

    upstream.document = pending
    result = await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
    assert result["source_status"] == "changed" and result["content"] == "A cited paragraph"


@pytest.mark.asyncio
async def test_current_query_keeps_published_version_while_new_desired_version_is_pending(current):
    service, upstream, sid = current
    original_chunks = upstream.chunks

    async def pending(identifier):
        result = await original_chunks(identifier)
        service.sync.rows[0].update(desired_version=2, stable=1)
        return result

    upstream.chunks = pending
    result = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert result["items"][0]["document_version"] == 1
    hit = result["items"][0]["hit_id"]
    read = await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit))
    assert read["source_status"] == "current"


@pytest.mark.asyncio
async def test_doctor_reports_last_verified_connection_without_new_network(current):
    from app.research_web.knowledge_backend.diagnostics import knowledge_diagnostic

    service, upstream, _ = current
    upstream.calls.clear()
    result = knowledge_diagnostic(service.store.root)
    assert result["connectivity"] == "verified" and result["last_verified_at"] is not None
    assert upstream.calls == []


@pytest.mark.asyncio
async def test_receipt_record_budget_preserves_readable_history_and_idempotence(
    current, monkeypatch
):
    from app.research_web.knowledge_backend import storage

    service, upstream, sid = current
    monkeypatch.setattr(storage, "MANIFEST_LIMIT", 4096)
    first = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    upstream.hit["chunk_id"] = "c2"
    second = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert (await service.current_query(models.CurrentQuery(session_id=sid, query="q"))) == second
    upstream.hit["chunk_id"] = "c3"
    upstream.hit["content"] = "x" * 10000
    with pytest.raises(StoreError) as error:
        await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert error.value.code == "knowledge_manifest_budget"
    assert len(list(service.store.records("receipts"))) == 2
    assert service.store.preservation() is not None
    assert service.store.read("receipts", first["items"][0]["hit_id"])


@pytest.mark.asyncio
async def test_query_pins_verified_original_before_publishing_receipt(current, monkeypatch):
    service, upstream, sid = current
    create = service.store.create

    def publish(kind, payload, *args):
        assert payload["sha256"] in service.sync.pins
        return create(kind, payload, *args)

    monkeypatch.setattr(service.store, "create", publish)
    result = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert service.sync.snapshot(result["items"][0]["sha256"]) == upstream.original_bytes


@pytest.mark.asyncio
async def test_query_keeps_all_top8_fullsize_originals(current):
    service, upstream, sid = current
    raw = b"a" * (8 * 1024 * 1024)
    upstream.original_bytes = raw
    sha = hashlib.sha256(raw).hexdigest()
    service.sync.rows = [
        dict(service.sync.rows[0], document_id=f"d{i}", sha256=sha) for i in range(8)
    ]

    async def search(*args, **kwargs):
        return [dict(upstream.hit, document_id=f"d{i}", chunk_id=f"c{i}") for i in range(8)]

    async def chunks(identifier):
        return [dict(upstream.hit, document_id=identifier, chunk_id="c" + identifier[1:])]

    upstream.search, upstream.chunks = search, chunks
    result = await service.current_query(models.CurrentQuery(session_id=sid, query="q"))
    assert len(result["items"]) == 8 and all(item["sha256"] == sha for item in result["items"])
    assert service.sync.snapshot(sha) == raw


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", ["original", "document"])
async def test_freeze_uses_pinned_bytes_when_source_endpoint_is_unavailable(current, endpoint):
    service, upstream, sid = current
    original = upstream.original_bytes
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    service.sync.rows = []
    calls = []

    async def unavailable(identifier):
        calls.append(identifier)
        raise StoreError("unavailable", "weknora_unavailable", 503)

    setattr(upstream, endpoint, unavailable)
    frozen = await service.current_freeze(
        models.CurrentFreeze(session_id=sid, hit_ids=[hit["hit_id"]])
    )
    assert service.store.original(frozen["id"], hit["sha256"]) == original
    if endpoint == "original":
        assert calls == []
    assert frozen["historical_eligible"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [503, 401, 403])
async def test_freeze_keeps_live_authorization_required_for_pinned_bytes(current, status):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]

    async def unavailable():
        raise StoreError(
            "unavailable", "weknora_unavailable" if status == 503 else "weknora_auth_denied", status
        )

    upstream.identity = unavailable
    with pytest.raises(StoreError):
        await service.current_freeze(models.CurrentFreeze(session_id=sid, hit_ids=[hit["hit_id"]]))
    assert not (service.store.root / "knowledge-backend/evidence").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation,change",
    [
        ("query", "exclude"),
        ("query", "disable_first"),
        ("read", "disable_first"),
        ("freeze", "disable_first"),
        ("query", "disable"),
        ("read", "disable"),
        ("freeze", "disable"),
        ("read", "rebind"),
        ("read", "disabled_at_start"),
        ("freeze", "disabled_at_start"),
    ],
)
async def test_current_rechecks_grants_before_return_or_commit(current, operation, change):
    service, upstream, sid = current
    query = models.CurrentQuery(session_id=sid, query="q")
    if operation != "query":
        hit = (await service.current_query(query))["items"][0]["hit_id"]
    state = service.sync.status()
    service.sync.status = lambda: state
    if change == "disabled_at_start":
        state["enabled"] = False
    bases = upstream.knowledge_bases
    checks = 0

    async def revoke_before_return():
        nonlocal checks
        checks += 1
        if checks == (1 if change == "disable_first" else 2):
            if change == "rebind":
                before = service.store.binding()
                await service.bind("user-jwt-replacement", "101")
                assert service.store.binding() != before
            elif change == "exclude":
                service.owner_store.session(sid)["source_scope"] = ["web"]
            else:
                state["enabled"] = False
        return await bases()

    upstream.knowledge_bases = revoke_before_return
    upstream.calls.clear()
    with pytest.raises(StoreError) as error:
        if operation == "query":
            await service.current_query(query)
        elif operation == "read":
            await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit))
        else:
            await service.current_freeze(models.CurrentFreeze(session_id=sid, hit_ids=[hit]))
    assert error.value.code == {
        "exclude": "research_source_excluded",
        "rebind": "knowledge_current_version_changed",
    }.get(change, "knowledge_sync_disabled")
    if change in {"disabled_at_start", "disable_first"}:
        assert not any(isinstance(call, tuple) for call in upstream.calls)
    if operation == "query":
        assert not service.sync.pins and not list(service.store.records("receipts"))
    assert not list(service.store.records("evidence"))


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["read", "freeze"])
async def test_disabled_document_cannot_replay_pinned_receipt(current, operation):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    document = upstream.document

    async def disabled(identifier):
        return {**await document(identifier), "enable_status": "disabled"}

    upstream.document = disabled
    with pytest.raises(StoreError) as error:
        if operation == "read":
            await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
        else:
            await service.current_freeze(
                models.CurrentFreeze(session_id=sid, hit_ids=[hit["hit_id"]])
            )
    assert error.value.code == "knowledge_document_not_ready"
    assert not list(service.store.records("evidence"))
    assert service.sync.snapshot(hit["sha256"]) == upstream.original_bytes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["disabled", "library", "withdrawn", "version", "path", "digest"]
)
async def test_registered_sources_require_current_publication(current, change):
    service, _, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    sync = service.sync
    assert [item["id"] for item in service.registered_sources(sid)] == [hit["source_id"]]
    if change in {"disabled", "library"}:
        state = sync.status()
        state.update({"enabled": False} if change == "disabled" else {"knowledge_base_id": "kb2"})
        sync.status = lambda: state
    elif change == "withdrawn":
        sync.rows.clear()
    else:
        sync.rows[0].update(
            {
                "version": {"version": 2},
                "path": {"path": "other.pdf"},
                "digest": {"sha256": "0" * 64},
            }[change]
        )
    assert service.registered_sources(sid) == []
    assert service.store.read("receipts", hit["hit_id"])["sha256"] == hit["sha256"]


@pytest.mark.asyncio
async def test_offline_registry_does_not_replay_cached_text_after_remote_revocation(current):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    upstream.active = False
    with pytest.raises(StoreError) as error:
        await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
    assert error.value.status == 403
    (source,) = service.registered_sources(sid)
    assert source["id"] == hit["source_id"] and source["sha256"] == hit["sha256"]
    assert "content" not in source and source["title"] != hit["title"]
    assert hit["snippet"] not in str(source)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"version": 2}, {"path": "moved.pdf"}, {"kb_id": "kb2"}])
async def test_same_bytes_do_not_upgrade_receipts(current, change):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    service.sync.rows[0].update(change)
    result = await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
    assert result["source_status"] == "superseded"
    assert "source_superseded" in result["limitations"]
    assert result["document_version"] == 1
    frozen = await service.current_freeze(
        models.CurrentFreeze(session_id=sid, hit_ids=[hit["hit_id"]])
    )
    assert frozen["excerpts"][0]["source_status"] == "superseded"
    assert service.store.original(frozen["id"], hit["sha256"]) == upstream.original_bytes


@pytest.mark.asyncio
@pytest.mark.parametrize("freeze", [False, True])
async def test_recheck_publication_after_final_authorization(current, freeze):
    service, upstream, sid = current
    hit = (await service.current_query(models.CurrentQuery(session_id=sid, query="q")))["items"][0]
    bases = upstream.knowledge_bases
    calls = 0

    async def replace_on_recheck():
        nonlocal calls
        calls += 1
        if calls == 2:
            service.sync.rows[0]["version"] += 1
        return await bases()

    upstream.knowledge_bases = replace_on_recheck
    if freeze:
        result = await service.current_freeze(
            models.CurrentFreeze(session_id=sid, hit_ids=[hit["hit_id"]])
        )
        row = result["excerpts"][0]
    else:
        row = await service.current_read(models.CurrentRead(session_id=sid, hit_id=hit["hit_id"]))
    assert row["source_status"] == "superseded"


@pytest.mark.asyncio
async def test_freeze_retains_both_versions_of_identical_file(current):
    service, _, sid = current
    query = models.CurrentQuery(session_id=sid, query="q")
    first = (await service.current_query(query))["items"][0]
    service.sync.rows[0]["version"] += 1
    second = (await service.current_query(query))["items"][0]
    frozen = await service.current_freeze(
        models.CurrentFreeze(session_id=sid, hit_ids=[first["hit_id"], second["hit_id"]])
    )
    assert [d["document_version"] for d in frozen["documents"]] == [1, 2]
    assert [e["document_version"] for e in frozen["excerpts"]] == [1, 2]
    assert [e["source_status"] for e in frozen["excerpts"]] == ["superseded", "current"]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["rename", "reparse", "unchanged"])
async def test_freeze_distinguishes_publications_and_chunk_manifests(current, change):
    service, upstream, sid = current
    query = models.CurrentQuery(session_id=sid, query="q")
    if change == "unchanged":
        chunks = [dict(upstream.hit), dict(upstream.hit, chunk_id="c2", chunk_index=1)]

        async def read_chunks(identifier):
            return copy.deepcopy(chunks)

        upstream.chunks = read_chunks
    first = (await service.current_query(query))["items"][0]
    if change == "rename":
        service.sync.rows[0]["path"] = "renamed.pdf"
    else:
        upstream.hit["chunk_id"] = "c2"
    second = (await service.current_query(query))["items"][0]
    hits = [first["hit_id"], second["hit_id"]]
    frozen = await service.current_freeze(models.CurrentFreeze(session_id=sid, hit_ids=hits))
    documents = frozen["documents"]
    assert len(documents) == (1 if change == "unchanged" else 2)
    assert all("path" not in doc for doc in documents)
    refs = {doc["document_ref"]: doc for doc in documents}
    assert len(refs) == len(documents)
    assert len(frozen["excerpts"]) == 2
    for excerpt in frozen["excerpts"]:
        receipt = service.store.read("receipts", excerpt["hit_id"])
        assert refs[excerpt["document_ref"]]["chunks_sha256"] == receipt["chunks_sha256"]
    assert len({item["document_ref"] for item in frozen["excerpts"]}) == len(documents)
    assert service.store.original(frozen["id"], first["sha256"]) == upstream.original_bytes
