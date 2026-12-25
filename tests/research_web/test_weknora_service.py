"""Real local evidence IO with deterministic upstream permission failures, no models."""

import copy
import hashlib

import pytest

from app.research_web.knowledge_backend import models
from app.research_web.knowledge_backend.diagnostics import knowledge_diagnostic
from app.research_web.knowledge_backend.service import KnowledgeService
from app.research_web.knowledge_backend.storage import KnowledgeStore
from app.research_web.store import Store, StoreError


class Credentials:
    def __init__(self):
        self.values = {}

    def get_password(self, service, account):
        return self.values.get((service, account))

    def set_password(self, service, account, value):
        self.values[service, account] = value

    def delete_password(self, service, account):
        self.values.pop((service, account), None)


class Upstream:
    def __init__(self):
        self.active = True
        self.user = "user-a"
        self.original_bytes = b"original approved public research document"
        self.calls = []
        self.hit = {
            "chunk_id": "c1",
            "document_id": "d1",
            "kb_id": "kb1",
            "title": "Source",
            "content": "A cited paragraph",
            "chunk_index": 0,
            "start_at": 0,
            "end_at": 17,
        }
        self.download_allowed = True

    def factory(self, origin, token, workspace_id):
        assert origin == "https://knowledge.example.test"
        assert token.startswith("user-jwt-")
        assert workspace_id == "101"
        return self

    async def identity(self):
        self.calls.append("identity")
        if not self.active:
            raise StoreError("denied", "weknora_auth_denied", 403)
        return {"user_id": self.user, "workspace_id": "101", "role": "owner"}

    async def knowledge_bases(self):
        return [{"id": "kb1", "name": "Library"}]

    async def document(self, identifier):
        self.calls.append(("document", identifier))
        return {
            "id": identifier,
            "kb_id": "kb1",
            "title": "Source",
            "parse_status": "completed",
            "enable_status": "enabled",
            "file_hash": hashlib.md5(self.original_bytes).hexdigest(),
        }

    async def original(self, identifier):
        self.calls.append(("original", identifier))
        if not self.download_allowed:
            raise StoreError("denied", "weknora_scope_denied", 403)
        return self.original_bytes

    async def search(self, query, kb_ids, document_ids, limit):
        self.calls.append(("search", query, kb_ids, document_ids, limit))
        return [copy.deepcopy(self.hit)]

    async def chunks(self, identifier):
        return [copy.deepcopy(self.hit)]


@pytest.fixture
async def knowledge(tmp_path, monkeypatch):
    from app.research_web.knowledge_backend import storage

    monkeypatch.setattr(storage, "_available_bytes", lambda root: 100 * 1024**3)
    upstream = Upstream()
    credentials = Credentials()
    service = KnowledgeService(
        Store(tmp_path / "owner-a"),
        credentials=credentials,
        client_factory=upstream.factory,
        origin="https://knowledge.example.test",
    )
    await service.bind("user-jwt-a", "101")
    return service, upstream, credentials


def approved():
    return models.Scope(
        report_period="2026-10-30",
        cutoff="2026-10-30T23:59:59+08:00",
        confirm_source_times=True,
        documents=[
            models.SourceApproval(
                document_id="d1",
                available_at="2026-10-28T09:00:00+08:00",
                time_evidence="operator reviewed dated original publication",
            )
        ],
    )


@pytest.mark.asyncio
async def test_report_scope_injected_before_query_and_original_hashed(knowledge):
    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())
    assert scope["documents"][0]["sha256"] == hashlib.sha256(upstream.original_bytes).hexdigest()
    upstream.calls.clear()
    result = await service.search(
        models.Search(query="question", knowledge_base_ids=["kb1"], scope_id=scope["id"])
    )
    assert result["generated_answer"] is False
    call = ("search", "question", ["kb1"], ["d1"], 8)
    assert call in upstream.calls
    assert upstream.calls.index(("original", "d1")) < upstream.calls.index(call)


@pytest.mark.asyncio
async def test_future_material_rejected_before_any_upstream(knowledge):
    service, upstream, _ = knowledge
    body = approved()
    body.documents[0].available_at = "2026-11-01T09:00:00+08:00"
    upstream.calls.clear()
    with pytest.raises(StoreError, match="资料操作") as error:
        await service.create_scope(body)
    assert error.value.code == "knowledge_source_after_cutoff"
    assert upstream.calls == []


def test_unknown_or_naive_time_is_not_an_upload_date_fallback():
    with pytest.raises(ValueError):
        models.SourceApproval(
            document_id="d1", available_at="2026-10-30", time_evidence="unknown time"
        )
    with pytest.raises(ValueError):
        models.Search(query="q", knowledge_base_ids=["kb1"], document_ids=[])


@pytest.mark.asyncio
async def test_explicit_source_time_approval_is_required(knowledge):
    service, _, _ = knowledge
    body = approved()
    body.confirm_source_times = False
    with pytest.raises(StoreError) as error:
        await service.create_scope(body)
    assert error.value.code == "knowledge_source_approval_required"


@pytest.mark.asyncio
async def test_revocation_denies_every_new_operation(knowledge):
    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())
    upstream.active = False
    for operation in (
        service.bases(),
        service.read(models.Read(document_id="d1")),
        service.search(models.Search(query="q", knowledge_base_ids=["kb1"])),
        service.freeze(models.Freeze(scope_id=scope["id"], chunks={"d1": ["c1"]})),
    ):
        with pytest.raises(StoreError) as error:
            await operation
        assert error.value.status == 403


@pytest.mark.asyncio
async def test_identity_change_cannot_reuse_scope(knowledge):
    service, upstream, _ = knowledge
    await service.create_scope(approved())
    upstream.user = "user-b"
    with pytest.raises(StoreError) as error:
        await service.bases()
    assert error.value.code == "knowledge_identity_changed"


@pytest.mark.asyncio
async def test_report_cannot_request_another_document_or_library(knowledge):
    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())
    for args in ({"document_ids": ["other"]}, {"knowledge_base_ids": ["other"]}):
        upstream.calls.clear()
        with pytest.raises(StoreError):
            await service.search(
                models.Search(
                    query="q", scope_id=scope["id"], **{"knowledge_base_ids": ["kb1"], **args}
                )
            )
        assert not any(isinstance(call, tuple) and call[0] == "search" for call in upstream.calls)


@pytest.mark.asyncio
async def test_original_changes_refuse_search_and_freeze(knowledge):
    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())
    upstream.original_bytes = b"updated after report cutoff"
    with pytest.raises(StoreError) as error:
        await service.freeze(models.Freeze(scope_id=scope["id"], chunks={"d1": ["c1"]}))
    assert error.value.code == "knowledge_original_changed"


@pytest.mark.asyncio
async def test_upstream_scope_violation_does_not_leak_hits(knowledge):
    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())

    async def leaking_search(*_args, **_kwargs):
        return [{**upstream.hit, "document_id": "future-document"}]

    upstream.search = leaking_search
    with pytest.raises(StoreError) as error:
        await service.search(
            models.Search(query="q", knowledge_base_ids=["kb1"], scope_id=scope["id"])
        )
    assert error.value.code == "knowledge_upstream_scope_violation"


@pytest.mark.asyncio
async def test_shared_viewer_download_denied_without_escalation(knowledge):
    service, upstream, _ = knowledge
    upstream.download_allowed = False
    assert (await service.read(models.Read(document_id="d1")))["chunks"]
    with pytest.raises(StoreError) as error:
        await service.create_scope(approved())
    assert error.value.code == "weknora_scope_denied"


@pytest.mark.asyncio
async def test_freeze_survives_upstream_deletion_and_is_idempotent(knowledge):
    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())
    body = models.Freeze(scope_id=scope["id"], chunks={"d1": ["c1"]})
    evidence = await service.freeze(body)
    assert evidence["historical_eligible"] is False
    manifest = (
        service.store.root / "knowledge-backend" / "evidence" / evidence["id"] / "manifest.json"
    )
    original = manifest.read_bytes()
    assert b'"historical_eligible"' not in original
    assert hashlib.sha256(original).hexdigest() == evidence["id"]
    assert await service.freeze(body) == evidence
    assert manifest.read_bytes() == original
    upstream.active = False
    restored = KnowledgeStore(service.store.root)
    assert (
        restored.read("evidence", evidence["id"])["excerpts"][0]["content"] == "A cited paragraph"
    )
    assert (
        restored.original(evidence["id"], evidence["documents"][0]["sha256"])
        == upstream.original_bytes
    )


@pytest.mark.asyncio
async def test_corrupt_frozen_original_never_reads_as_valid(knowledge):
    service, _, _ = knowledge
    scope = await service.create_scope(approved())
    evidence = await service.freeze(models.Freeze(scope_id=scope["id"], chunks={"d1": ["c1"]}))
    path = (
        service.store.root
        / "knowledge-backend"
        / "evidence"
        / evidence["id"]
        / (evidence["documents"][0]["sha256"] + ".bin")
    )
    path.write_bytes(b"tampered")
    with pytest.raises(StoreError):
        service.store.read("evidence", evidence["id"])


@pytest.mark.asyncio
async def test_account_roots_have_separate_credentials_and_evidence(knowledge, tmp_path):
    service, upstream, credentials = knowledge
    other = KnowledgeService(
        Store(tmp_path / "owner-b"),
        credentials=credentials,
        client_factory=upstream.factory,
        origin=service.origin,
    )
    assert not other.status()["configured"]
    await other.bind("user-jwt-b", "101")
    assert service.namespace != other.namespace
    assert len(credentials.values) == 2
    scope = await service.create_scope(approved())
    with pytest.raises(StoreError):
        other.store.read("scopes", scope["id"])


def test_doctor_and_status_never_read_secrets_or_create_backend(tmp_path):
    store = Store(tmp_path / "owner")
    assert knowledge_diagnostic(store.root)["state"] == "unconfigured"
    assert not (store.root / "knowledge-backend").exists()
    service = KnowledgeService(store, origin="")
    assert service.status()["live_acceptance"] == "NOT_RUN"


@pytest.mark.asyncio
async def test_symlinked_backend_is_rejected_without_following(knowledge, tmp_path):
    _service, _, _ = knowledge
    folder = tmp_path / "attacker"
    folder.mkdir()
    (folder / "binding.json").write_text("{}")
    other = Store(tmp_path / "other-owner")
    link = other.root / "knowledge-backend"
    link.symlink_to(folder, target_is_directory=True)
    try:
        with pytest.raises(StoreError):
            KnowledgeService(other).status()
    finally:
        link.unlink()


@pytest.mark.asyncio
async def test_revocation_during_freeze_prevents_local_commit(knowledge):
    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())
    previous = upstream.chunks

    async def revoked_after_read(identifier):
        result = await previous(identifier)
        upstream.active = False
        return result

    upstream.chunks = revoked_after_read
    with pytest.raises(StoreError) as error:
        await service.freeze(models.Freeze(scope_id=scope["id"], chunks={"d1": ["c1"]}))
    assert error.value.status == 403
    assert not (service.store.root / "knowledge-backend/evidence").exists()


@pytest.mark.asyncio
async def test_failed_old_credential_retirement_is_explicit_and_recoverable(knowledge):
    service, _, credentials = knowledge
    old_ref = service.store.binding()["credential_ref"]

    def denied(_service, _account):
        raise RuntimeError("synthetic credential retirement denied")

    credentials.delete_password = denied
    status = await service.bind("user-jwt-replacement", "101")
    assert status["configured"] is True
    assert status["credential_cleanup_pending"] is True
    assert service.store.binding()["retained_credentials"] == [old_ref]


@pytest.fixture
async def team(knowledge):
    from app.research_web.knowledge_backend.service import KnowledgeTeamItems

    service, upstream, _ = knowledge
    scope = await service.create_scope(approved())
    frozen = await service.freeze(models.Freeze(scope_id=scope["id"], chunks={"d1": ["c1"]}))
    source = {
        k: frozen["documents"][0][k] for k in ("document_id", "kb_id", "sha256", "chunks_sha256")
    }
    request = {"actor_id": "alice", "team_id": "research", "project_id": "weekly"}
    item = {
        "team_id": "research",
        "project_id": "weekly",
        "kind": "knowledge_evidence",
        "object_id": "report-ref",
        "version": frozen["id"],
        "author_id": "alice",
        "owner_id": "alice",
        "visibility": "team",
        "sources": [source],
    }
    index = dict(
        **request, origin=service.origin, workspace_id="101", user_id="user-a", items=[item]
    )

    def lookup(**query):
        assert query == request
        return index

    adapter = KnowledgeTeamItems(service, lookup)
    return adapter, request, index, upstream


@pytest.mark.asyncio
async def test_team_handoff_keeps_original_credit_and_never_lists_private_data(
    team, monkeypatch, tmp_path
):
    adapter, request, index, upstream = team
    service = adapter.service
    item = index["items"][0]
    expected = {k: v for k, v in item.items() if k not in ("sources", "visibility")}
    original = service.store.read("evidence", item["version"])
    assert await adapter.list_team_items(**request) == [expected]
    reader = Upstream()
    reader.user = "user-b"
    adapter.service = KnowledgeService(
        Store(tmp_path / "owner-b"),
        credentials=Credentials(),
        client_factory=reader.factory,
        origin=service.origin,
    )
    await adapter.service.bind("user-jwt-b", "101")
    upstream.active = False
    monkeypatch.setattr(
        adapter.service.store, "records", lambda *_: pytest.fail("private enumeration")
    )
    monkeypatch.setattr(adapter.service.store, "read", lambda *_: pytest.fail("private read"))
    request["actor_id"] = index["actor_id"] = "bob"
    index["user_id"] = reader.user
    item["owner_id"] = None
    assert await adapter.list_team_items(**request) == [{**expected, "owner_id": None}]
    item["owner_id"] = "bob"
    assert await adapter.list_team_items(**request) == [{**expected, "owner_id": "bob"}]
    assert service.store.read("evidence", item["version"]) == original
    assert original["user_id"] == "user-a"
    index["items"] = []
    assert await adapter.list_team_items(**request) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field", ["actor_id", "team_id", "project_id", "origin", "user_id", "workspace_id"]
)
async def test_team_rejects_unrelated_binding(team, field):
    adapter, request, index, upstream = team
    index[field] = "someone-else"
    upstream.calls.clear()
    with pytest.raises(StoreError) as error:
        await adapter.list_team_items(**request)
    assert error.value.status == 403 and upstream.calls == ["identity"]


@pytest.mark.asyncio
async def test_team_missing_or_invalid_index_is_not_an_empty_inventory(team):
    adapter, request, index, _ = team

    def unavailable(**query):
        raise RuntimeError("private summary")

    for provider in [
        None,
        unavailable,
        lambda **kwargs: None,
        lambda **kwargs: {
            **index,
            "items": [{"visibility": "private", "title": "private summary"}],
        },
    ]:
        adapter.index = provider
        with pytest.raises(StoreError) as error:
            await adapter.list_team_items(**request)
        assert error.value.status == 503 and "private summary" not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "loss",
    [
        "account",
        "library",
        "project",
        "document",
        "download",
        "version",
        "mid_download",
        "mid_version",
        "mid_chunks",
    ],
)
async def test_team_revocation_before_or_during_read(team, loss, monkeypatch):
    adapter, request, index, upstream = team
    baseline = await adapter.list_team_items(**request)
    assert len(baseline) == 1
    chunks = upstream.chunks
    document = upstream.document

    async def disabled(identifier):
        return {**await document(identifier), "enable_status": "disabled", "title": "private title"}

    async def revoked():
        return []

    async def read(identifier):
        result = await chunks(identifier)
        if loss == "mid_download":
            upstream.download_allowed = False
        elif loss == "mid_version":
            upstream.original_bytes = b"replacement"
        elif loss == "mid_chunks":
            upstream.hit["content"] = "private replacement"
        elif loss == "account":
            upstream.active = False
        elif loss == "library":
            monkeypatch.setattr(upstream, "knowledge_bases", revoked)
        elif loss == "project":
            index["items"].clear()
        elif loss == "document":
            monkeypatch.setattr(upstream, "document", disabled)
        return result

    monkeypatch.setattr(upstream, "chunks", read)
    if loss == "download":
        upstream.download_allowed = False
    if loss == "version":
        upstream.original_bytes = b"replacement"
    if loss in ("account", "project"):
        with pytest.raises(StoreError) as error:
            await adapter.list_team_items(**request)
        assert error.value.status == (403 if loss == "account" else 409)
        assert all(
            s not in str(error.value)
            for s in ["Source", "A cited paragraph", "private summary", "report-ref"]
        )
    else:
        assert await adapter.list_team_items(**request) == []
        assert await adapter.list_team_items(**request) == []


@pytest.mark.asyncio
async def test_team_rechecks_earlier_item_after_last_read(team, monkeypatch):
    from app.research_web.knowledge_backend.service import chunk_fingerprint

    adapter, request, index, upstream = team
    second = copy.deepcopy(index["items"][0])
    second["object_id"] = "second"
    hit = {**upstream.hit, "document_id": "d2"}
    second["sources"][0].update(document_id="d2", chunks_sha256=chunk_fingerprint([hit]))
    index["items"].append(second)
    document = upstream.document

    async def changed(identifier):
        if identifier == "d1":
            raise StoreError("private title", "weknora_scope_denied", 403)
        return await document(identifier)

    async def chunks(identifier):
        if identifier == "d2":
            monkeypatch.setattr(upstream, "document", changed)
            return [hit]
        return [upstream.hit]

    monkeypatch.setattr(upstream, "chunks", chunks)
    result = await adapter.list_team_items(**request)
    assert [item["object_id"] for item in result] == ["second"]
