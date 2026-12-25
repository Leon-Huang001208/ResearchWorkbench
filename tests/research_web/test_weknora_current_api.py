"""Host HTTP keeps the DataKey read lane separate from explicit user writes."""

import sqlite3

import pytest

from app.research_web import service as host_module
from app.research_web.main import _service_only_route_allowed
from tests.research_web import test_weknora_api as api_fixtures
from tests.research_web.test_weknora_current import CurrentSync


@pytest.fixture
def api(tmp_path, monkeypatch):
    yield from api_fixtures.api.__wrapped__(tmp_path, monkeypatch)


def session(client, host, upstream):
    assert (
        client.post(
            "/api/research/knowledge/binding",
            json={"token": "user-jwt-a", "workspace_id": "101"},
            headers={"X-Research-User-Action": "?1"},
        ).status_code
        == 200
    )
    host.knowledge.sync = CurrentSync(upstream)
    row = host.store.create("fingpt", "Current research")
    row.update(created=True, source_scope=["uploads"])
    host.store.save()
    return row["id"]


def test_login_requires_user_action_and_hides_invalid_input(api):
    client, _, _, _ = api
    payload = {"email": "real-user@example.test", "password": "password-canary"}
    assert client.post("/api/research/knowledge/login", json=payload).status_code == 403
    result = client.post(
        "/api/research/knowledge/login",
        json={**payload, "email": ["secret-email"]},
        headers={"X-Research-User-Action": "?1"},
    )
    assert (
        result.status_code == 422
        and "secret-email" not in result.text
        and "password-canary" not in result.text
    )


def test_login_stores_only_verified_token_and_never_password(api, monkeypatch, caplog):
    from app.research_web.knowledge_backend.client import WeKnoraClient

    client, host, _, _ = api

    async def login(origin, email, password):
        assert origin == "https://knowledge.example.test"
        assert email == "real-user@example.test" and password == "password-canary"
        return {"token": "user-jwt-a", "workspace_id": "101", "user_id": "user-a"}

    monkeypatch.setattr(WeKnoraClient, "login", login, raising=False)
    result = client.post(
        "/api/research/knowledge/login",
        json={"email": "real-user@example.test", "password": "password-canary"},
        headers={"X-Research-User-Action": "?1"},
    )
    assert result.status_code == 200, result.text
    assert result.json()["configured"] is True
    assert _service_only_route_allowed("POST", "/api/research/knowledge/login")
    assert (
        "real-user" not in result.text
        and "password-canary" not in result.text
        and "user-jwt-a" not in result.text
    )
    stored = (host.store.root / "knowledge-backend/binding.json").read_text()
    assert (
        "password-canary" not in stored and "real-user" not in stored and "user-jwt-a" not in stored
    )
    assert "password-canary" not in caplog.text and "real-user@example.test" not in caplog.text


def test_login_failure_preserves_prior_binding_without_error_details(api, monkeypatch):
    from app.research_web.knowledge_backend.client import WeKnoraClient
    from app.research_web.store import StoreError

    client, host, upstream, _ = api
    session(client, host, upstream)
    previous = host.knowledge.store.binding()

    async def denied(*args):
        raise StoreError(
            "real-user@example.test password-canary token-canary", "weknora_auth_denied", 401
        )

    monkeypatch.setattr(WeKnoraClient, "login", denied, raising=False)
    result = client.post(
        "/api/research/knowledge/login",
        json={"email": "real-user@example.test", "password": "password-canary"},
        headers={"X-Research-User-Action": "?1"},
    )
    assert result.status_code == 401 and result.json()["error"]["code"] == "knowledge_login_failed"
    assert "canary" not in result.text and "real-user" not in result.text
    assert host.knowledge.store.binding() == previous


def test_login_identity_change_hides_old_sync_configuration(api, monkeypatch):
    from app.research_web.knowledge_backend.client import WeKnoraClient

    client, host, upstream, _ = api
    session(client, host, upstream)
    original_status = host.knowledge.sync.status
    host.knowledge.sync.status = lambda: {
        **original_status(),
        "items": [{"path": "private-old-path"}],
        "knowledge_base_id": "old-private-kb",
    }

    async def login(*args):
        upstream.user = "user-b"
        return {"token": "user-jwt-b", "workspace_id": "101", "user_id": "user-b"}

    monkeypatch.setattr(WeKnoraClient, "login", login, raising=False)
    result = client.post(
        "/api/research/knowledge/login",
        json={"email": "real-user@example.test", "password": "password-canary"},
        headers={"X-Research-User-Action": "?1"},
    )
    assert result.status_code == 200, result.text
    status = result.json()["sync"]
    assert status["reconfiguration_required"] is True and status["enabled"] is False
    assert status["knowledge_base_id"] is None and status["items"] == []
    assert "private-old" not in client.get("/api/research/knowledge/sync").text


def test_login_identity_mismatch_cannot_replace_prior_binding(api, monkeypatch):
    from app.research_web.knowledge_backend.client import WeKnoraClient

    client, host, upstream, _ = api
    session(client, host, upstream)
    previous = host.knowledge.store.binding()

    async def login(*args):
        return {"token": "user-jwt-b", "workspace_id": "101", "user_id": "other-user"}

    monkeypatch.setattr(WeKnoraClient, "login", login, raising=False)
    result = client.post(
        "/api/research/knowledge/login",
        json={"email": "real-user@example.test", "password": "password-canary"},
        headers={"X-Research-User-Action": "?1"},
    )
    assert result.status_code == 401 and host.knowledge.store.binding() == previous


def test_internal_current_query_read_only_and_user_selected_freeze(api):
    client, host, upstream, _ = api
    sid = session(client, host, upstream)
    headers = {"X-Research-Data-Key": host.datahub.control["token"]}
    response = client.post(
        "/api/research/internal/data/knowledge-query",
        json={"session_id": sid, "query": "q"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    hit_id = response.json()["items"][0]["hit_id"]
    result = client.post(
        "/api/research/internal/data/knowledge-read",
        json={"session_id": sid, "hit_id": hit_id},
        headers=headers,
    )
    assert result.status_code == 200 and result.json()["content"] == "A cited paragraph"
    selected = {"session_id": sid, "hit_ids": [hit_id]}
    assert client.post("/api/research/knowledge/freeze", json=selected).status_code == 403
    frozen = client.post(
        "/api/research/knowledge/freeze", json=selected, headers={"X-Research-User-Action": "?1"}
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["historical_eligible"] is False


def test_current_callback_rejects_caller_chosen_account_kb_or_path(api):
    client, host, upstream, _ = api
    sid = session(client, host, upstream)
    headers = {"X-Research-Data-Key": host.datahub.control["token"]}
    for field, value in (
        ("knowledge_base_ids", ["other"]),
        ("owner", "other"),
        ("path", "/private"),
    ):
        response = client.post(
            "/api/research/internal/data/knowledge-query",
            json={"session_id": sid, "query": "q", field: value},
            headers=headers,
        )
        assert response.status_code == 422
    assert not (host.store.root / "knowledge-backend/receipts").exists()


def test_sync_routes_require_user_action_and_keep_external_host_supported(api):
    client, _, _, _ = api
    assert client.get("/api/research/knowledge/sync").status_code == 200
    assert (
        client.post(
            "/api/research/knowledge/sync/config",
            json={"knowledge_base_id": "kb1", "enabled": True},
        ).status_code
        == 403
    )
    assert client.post("/api/research/knowledge/sync/scan", json={}).status_code == 403
    assert _service_only_route_allowed("GET", "/api/research/knowledge/sync")
    assert _service_only_route_allowed("POST", "/api/research/knowledge/sync/config")
    assert _service_only_route_allowed("POST", "/api/research/knowledge/sync/scan")


class Scheduler:
    def __init__(self):
        self.running = False
        self.jobs = {}

    def add_job(self, callback, trigger, **kwargs):
        self.jobs[kwargs["id"]] = {"callback": callback, "trigger": trigger, **kwargs}

    def start(self):
        self.running = True

    def get_job(self, name):
        return self.jobs.get(name)

    def remove_job(self, name):
        self.jobs.pop(name)


@pytest.mark.asyncio
async def test_service_only_start_arms_existing_scheduler_without_automation_history():
    class Sync:
        def status(self):
            return {"enabled": True}

    class Automations:
        scheduler = Scheduler()

        async def start(self):
            raise AssertionError("must not resume unrelated automations")

    host = object.__new__(host_module.ResearchService)
    host.service_only = True
    host.automations = Automations()
    host.knowledge = type(
        "Knowledge", (), {"sync": Sync(), "sync_status": lambda self: self.sync.status()}
    )()
    await host.start()
    job = host.automations.scheduler.get_job("knowledge-directory-sync")
    assert job["seconds"] == 60 and job["max_instances"] == 1 and job["coalesce"] is True
    assert host.automations.scheduler.running


@pytest.mark.asyncio
@pytest.mark.parametrize("service_only", [False, True])
async def test_knowledge_start_preserves_tenant_discovery_recovery(
    tmp_path, monkeypatch, service_only
):
    from app.research_web.store import Store
    from tests.research_web import test_discovery_tracking as tracking_fixtures
    from tests.research_web.test_api import NativeFixture

    tracking, previous, discovery = tracking_fixtures.setup(tmp_path / "owner")
    saved = await tracking.save(tracking_fixtures.body(discovery))
    tracking.enable(saved["id"], saved["definition_version"])
    assert tracking.has_enabled()
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_DISCOVERY_TRACKING_ENABLED", "1")
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    monkeypatch.setenv("RESEARCH_MCP_RUNTIME_ENABLED", "0")
    monkeypatch.setenv("RESEARCH_FRAMEWORK_COLLECTORS_ENABLED", "0")
    host = host_module.ResearchService(NativeFixture(), Store(previous.store.root))
    host.service_only = service_only
    host.automations.now = previous.automations.now

    class Sync:
        def status(self):
            return {"enabled": True}

        def close(self):
            pass

    host.knowledge.sync = Sync()
    try:
        await host.start()
        assert host.automations.scheduler.get_job("knowledge-directory-sync") is not None
        restored = host.automations.scheduler.get_job("automation:" + saved["id"])
        assert (restored is not None) is (not service_only)
        assert host.automations.list_runs()["items"] == []
    finally:
        await host.close()


@pytest.fixture
def intake_api(api, tmp_path):
    client, host, upstream, native = api
    sync = host.knowledge.sync
    inbox = tmp_path / "synthetic"
    inbox.mkdir()
    sync.default_root = inbox
    headers = {"X-Research-User-Action": "?1"}
    for route, payload in [
        ("binding", {"token": "user-jwt-a", "workspace_id": "101"}),
        ("sync/config", {"knowledge_base_id": "kb1", "enabled": False}),
    ]:
        response = client.post("/api/research/knowledge/" + route, json=payload, headers=headers)
        assert response.status_code == 200, response.text

    def request(paths, mode="register", **extra):
        return client.post(
            "/api/research/knowledge/sync/scan",
            json={"mode": mode, "paths": paths, **extra},
            headers=headers,
        )

    def parse(ref, **options):
        return client.post(
            "/api/research/knowledge/sync/scan",
            json={"mode": "parse", **ref, **options},
            headers=headers,
        )

    def batch(record, mode="batch", action=True, **extra):
        return client.post(
            "/api/research/knowledge/sync/scan",
            json={
                "mode": mode,
                "source_id": record["source_id"],
                "batch_id": record["batch_id"],
                **extra,
            },
            headers=headers if action else {},
        )

    request.batch = batch
    request.parse = parse
    return request, sync, inbox, upstream, native


def test_l0_inventory_registration_replay_and_revision(intake_api):
    request, sync, inbox, upstream, native = intake_api
    (inbox / "reports").mkdir()
    original = inbox / "reports/a.md"
    original.write_bytes(b"private evidence")
    copy = inbox / "b.txt"
    copy.write_bytes(original.read_bytes())
    paths = ["reports/a.md", "b.txt", "b.txt"]
    preview = request(paths, "inventory").json()
    assert preview["counts"] == {"new": 2, "unchanged": 1}
    assert preview["duplicate_count"] == 2
    assert preview["items"][1]["duplicate_of"] == paths[0]
    assert sync.history() == []
    first = request(paths).json()
    assert first["items"] == preview["items"]
    assert request(paths).json()["counts"] == {"unchanged": 3}
    assert len(sync.history()) == 2
    assert sync.status()["items"] == []
    assert all(row["stable"] == 0 for row in sync.history())
    original.write_bytes(b"revision")
    updated = request(paths[:1]).json()["items"][0]
    assert updated["status"] == "revision" and updated["previous_version"] == 1
    assert [row["version"] for row in sync.history(paths[0])] == [1, 2]
    assert not sync.history("b.txt")[0]["tombstone"]
    assert copy.read_bytes() == b"private evidence" and original.read_bytes() == b"revision"
    assert not sync.current_documents() and not sync.status()["enabled"]
    assert all(call == "identity" for call in upstream.calls)
    assert not any(call[0] == "session.prompt" for call in native.calls)


def test_l0_bad_items_do_not_hide_success_or_escape_source(intake_api):
    request, sync, inbox, _, _ = intake_api
    (inbox / "ok.txt").write_text("ok")
    (inbox / "empty.txt").touch()
    (inbox / "alias.txt").symlink_to(inbox / "ok.txt")
    (inbox / "link").symlink_to(inbox, target_is_directory=True)
    invalid = [
        "../ok.txt",
        "/outside.md",
        "alias.txt",
        "link/ok.txt",
        "empty.txt",
        "a.zip",
        "missing.md",
        ".hidden.txt",
    ]
    result = request(invalid + ["ok.txt"])
    assert result.status_code == 200, result.text
    assert result.json()["counts"] == {"failed": len(invalid), "new": 1}
    assert all(item["error"] for item in result.json()["items"][:-1])
    assert [row["path"] for row in sync.history()] == ["ok.txt"]
    assert request(["ok.txt"], root="/").status_code == 422
    assert request(["ok.txt"] * 129).status_code == 422


def test_l0_rechecks_library_and_owner_before_commit(intake_api, monkeypatch):
    request, sync, inbox, upstream, _ = intake_api
    (inbox / "private.txt").write_text("private")
    grants = iter([[{"id": "kb1"}], [], [{"id": "kb1", "tenant_id": 902}], [{"id": "kb1"}]])

    async def bases():
        return next(grants)

    monkeypatch.setattr(upstream, "knowledge_bases", bases)
    for _ in range(2):
        response = request(["private.txt"])
        assert response.status_code == 403 and "private.txt" not in response.text
    marker = inbox / ".rwb-knowledge-owner.json"
    marker.write_text("other owner")
    assert request(["private.txt"]).status_code == 409
    assert marker.read_text() == "other owner" and not sync.history()


def test_l0_replacement_during_grant_check_is_not_registered(intake_api, monkeypatch):
    request, sync, inbox, upstream, _ = intake_api
    path = inbox / "changing.md"
    path.write_text("before")
    calls = 0

    async def bases():
        nonlocal calls
        calls += 1
        if calls == 2:
            path.write_text("after grant")
        return [{"id": "kb1"}]

    monkeypatch.setattr(upstream, "knowledge_bases", bases)
    item = request([path.name]).json()["items"][0]
    assert item["error"] == "knowledge_sync_source_changing" and not sync.history()


def test_l0_rejects_directory_and_file_aliases(intake_api):
    request, sync, inbox, _, _ = intake_api
    folder = inbox / "Reports"
    folder.mkdir()
    (folder / "Café.md").write_bytes(b"original")
    name = next(folder.iterdir()).name
    alternate = "Cafe\u0301.md" if name == "Café.md" else "Café.md"
    exact = f"Reports/{name}"
    aliases = [f"reports/{name}", f"Reports/{name.lower()}", f"Reports/{alternate}"]
    result = request([*aliases, exact]).json()
    assert result["counts"] == {"failed": 3, "new": 1}
    assert [row["path"] for row in sync.history()] == [exact]


def test_l0_existing_duplicate_is_independent_of_request_order(intake_api):
    request, _, inbox, _, _ = intake_api
    for name in ("a.md", "b.md"):
        (inbox / name).write_bytes(b"identical")
    assert request(["a.md"]).status_code == 200
    for paths in (["b.md", "a.md"], ["a.md", "b.md"]):
        result = request(paths, "inventory").json()
        assert result["duplicate_count"] == 2
        assert [item["duplicate_of"] for item in result["items"]] == ["a.md", "a.md"]


def _registered_text(request, path, raw):
    path.write_bytes(raw)
    registration = request([path.name]).json()
    item = registration["items"][0]
    return {
        "source_id": registration["source_id"],
        **{key: item[key] for key in ("path", "version", "sha256")},
    }


def test_local_passages_exact_markdown_and_reference(intake_api):
    request, sync, inbox, upstream, native = intake_api
    text = "# 产能\r\n一季度\r\n二季度\r\n\r\n```md\r\n# 示例\r\n```\r\n## 修订\r\n待核"
    ref = _registered_text(request, inbox / "note.md", text.encode("utf-8-sig"))
    result = request.parse(ref).json()
    assert result["level"] == "L1" and not result["historical_eligible"]
    items = result["items"]
    assert [item["kind"] for item in items] == [
        "heading",
        "paragraph",
        "code",
        "heading",
        "paragraph",
    ]
    assert items[-1]["section"] == ["产能", "修订"]
    assert (items[1]["line_start"], items[1]["line_end"]) == (2, 3)
    assert all(text[x["start"] : x["end"]] == x["text"] for x in items)
    assert request.parse(ref, offset=items[-1]["start"]).json()["items"] == items[-1:]
    assert len(sync.history()) == 1 and all(x == "identity" for x in upstream.calls)
    assert not any(x[0] == "session.prompt" for x in native.calls)


def test_local_passages_pagination(intake_api):
    request, _, inbox, _, _ = intake_api
    text = "甲" * 4095 + "\r\n# 保留原文"
    ref = _registered_text(request, inbox / "note.txt", text.encode())
    first = request.parse(ref, limit=1).json()
    second = request.parse(ref, offset=first["next_offset"]).json()
    tail = second["items"][0]
    assert first["items"][0]["text"] + tail["text"] == text
    assert tail["line_start"] == 1 and tail["line_end"] == 2 and not tail["section"]
    assert second["next_offset"] is None
    assert request.parse(ref, offset=3).status_code == 422
    ref = _registered_text(request, inbox / "gap.txt", b"\nfirst\n\nsecond")
    first = request.parse(ref, limit=1).json()
    assert first["next_offset"] == 8
    assert request.parse(ref, offset=7).status_code == 422
    assert request.parse(ref, offset=8).json()["items"][0]["text"] == "second"


def test_local_passages_reject_changed_or_revoked(intake_api, monkeypatch):
    request, sync, inbox, upstream, _ = intake_api
    path = inbox / "note.md"
    ref = _registered_text(request, path, b"private text")
    assert request.parse(ref, source_id="0" * 64).status_code == 403
    assert request.parse(ref, version=2).status_code == 409
    path.write_bytes(b"changed")
    assert request.parse(ref).status_code == 409
    path.write_bytes(b"private text")
    grants = iter([[{"id": "kb1"}], []])

    async def bases():
        return next(grants)

    monkeypatch.setattr(upstream, "knowledge_bases", bases)
    response = request.parse(ref)
    assert response.status_code == 403 and "private text" not in response.text
    assert len(sync.history()) == 1


def test_local_passages_review_invalid_inputs(intake_api):
    request, _, inbox, _, _ = intake_api
    valid = _registered_text(request, inbox / "tabs.txt", b"one\ttwo\r\nthree")
    assert request.parse(valid).json()["items"][0]["text"] == "one\ttwo\r\nthree"
    for name, raw in [
        ("binary.txt", b"\x00abc"),
        ("control.txt", b"\x01\x02\x03\x04"),
        ("del.md", b"before\x7fafter"),
        ("c1.md", "mixed\u009btext".encode()),
        ("legacy.md", b"\xff"),
        ("other.pdf", b"pdf"),
    ]:
        ref = _registered_text(request, inbox / name, raw)
        assert request.parse(ref).status_code == 422
    ref = _registered_text(request, inbox / "draft.md", b"~~~\n# open")
    assert request.parse(ref).json()["items"][0]["review_required"]


def test_local_passages_replacement_during_final_check(intake_api, monkeypatch):
    request, sync, inbox, upstream, _ = intake_api
    path = inbox / "reading.txt"
    ref = _registered_text(request, path, b"private before")
    calls = 0

    async def bases():
        nonlocal calls
        calls += 1
        if calls == 2:
            path.write_bytes(b"new revision")
        return [{"id": "kb1"}]

    monkeypatch.setattr(upstream, "knowledge_bases", bases)
    response = request.parse(ref)
    assert response.status_code == 409 and "private before" not in response.text
    assert path.read_bytes() == b"new revision" and len(sync.history()) == 1


def test_local_passages_reject_alias_and_withdrawn_reference(intake_api):
    request, sync, inbox, _, _ = intake_api
    path = inbox / "registered.txt"
    ref = _registered_text(request, path, b"original excerpt")
    original = path.rename(inbox.parent / "outside.txt")
    path.symlink_to(original)
    denied = request.parse(ref)
    assert denied.status_code == 400 and "original excerpt" not in denied.text
    path.unlink()
    original.rename(path)
    sync.store.observe({}, present=set())
    assert sync.history(path.name)[0]["tombstone"]
    withdrawn = request.parse(ref)
    assert withdrawn.status_code == 409 and "original excerpt" not in withdrawn.text


def _attributed(api):
    client, host, upstream, _ = api
    sid = session(client, host, upstream)
    response = client.post(
        "/api/research/internal/data/knowledge-query",
        json={"session_id": sid, "query": "q"},
        headers={"X-Research-Data-Key": host.datahub.control["token"]},
    )
    hit = response.json()["items"][0]["hit_id"]
    headers = {"X-Research-User-Action": "?1"}
    claim = {
        "hit_id": hit,
        "proposer": "研究机构",
        "category": "forecast",
        "stance": "supports",
        "paths": [["甲"], ["甲", "乙"], ["丙"]],
        "statement": "明年收入预计增长",
        "subject": "示例企业",
    }
    payload = {"session_id": sid, "hit_ids": [hit], "attributions": [claim]}
    result = client.post("/api/research/knowledge/freeze", json=payload, headers=headers)
    assert result.status_code == 200, result.text
    assert "attributions" not in result.json()
    return (
        payload,
        {"mode": "attribution", "session_id": sid, "evidence_ids": [result.json()["id"]]},
        headers,
    )


def test_backrefs_preserve_frozen_positions_and_bound_scope(api):
    client = api[0]
    payload, read, headers = _attributed(api)
    claim = payload["attributions"][0]
    payload["attributions"].append({**claim, "stance": "challenges"})
    frozen = client.post("/api/research/knowledge/freeze", json=payload, headers=headers)
    read.update(evidence_ids=[frozen.json()["id"]], cited_hit_id=claim["hit_id"])
    url = "/api/research/knowledge/read"
    assert client.post(url, json=read).status_code == 403
    result = client.post(url, json=read, headers=headers).json()
    assert [(i["claim_index"], i["citation_role"]) for i in result["items"]] == [
        (0, "original"),
        (1, "original"),
    ]
    assert result["distinct_documents"] == result["distinct_originals"] == 1
    for extra in ({"relation_at": "2026-01-01T00:00:00Z"}, {"cited_hit_id": "b" * 64}):
        empty = client.post(url, json={**read, **extra}, headers=headers).json()
        assert (
            empty["items"] == [] and empty["distinct_documents"] == empty["distinct_originals"] == 0
        )
    read["cited_hit_id"] = "invalid"
    assert client.post(url, json=read, headers=headers).status_code == 422


def test_attribution_common_origin_and_type(api):
    client, host, _, _ = api
    payload, read, headers = _attributed(api)
    claim = payload["attributions"][0]
    second = client.post(
        "/api/research/knowledge/freeze",
        json={**payload, "attributions": [{**claim, "paths": [["丁"]], "stance": "challenges"}]},
        headers=headers,
    )
    read["evidence_ids"].append(second.json()["id"])
    response = client.post("/api/research/knowledge/read", json=read, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["distinct_originals"] == 1 and len(result["items"]) == 2
    assert result["items"][0]["paths"] == claim["paths"]
    assert {row["stance"] for row in result["items"]} == {"supports", "challenges"}
    assert all(
        row["category"] == "forecast" and row["subject_status"] == "unverified"
        for row in result["items"]
    )
    assert not result["historical_eligible"] and result["formal_report_status"] == "NOT_ACCEPTED"
    assert result["items"][0]["content"] == "A cited paragraph"
    assert client.post("/api/research/knowledge/read", json=read).status_code == 403
    assert client.post(
        "/api/research/internal/data/knowledge-read",
        json=read,
        headers={**headers, "X-Research-Data-Key": host.datahub.control["token"]},
    ).status_code in (403, 422)


def test_attribution_rejects_unbound_claim_and_upgrade(api):
    client, _, _, _ = api
    payload, _, headers = _attributed(api)
    for invalid in [
        {"hit_id": "a" * 64},
        {"paths": [["甲", "甲"]]},
        {"category": "unknown"},
        {"subject": "   "},
        {"historical_eligible": True},
    ]:
        response = client.post(
            "/api/research/knowledge/freeze",
            json={**payload, "attributions": [{**payload["attributions"][0], **invalid}]},
            headers=headers,
        )
        assert response.status_code == 422, response.text


def test_report_freeze_does_not_grant_history(api):
    from tests.research_web.test_weknora_service import approved

    client, host, upstream, _ = api
    session(client, host, upstream)
    base = "/api/research/knowledge/"
    headers = {"X-Research-User-Action": "?1"}
    scope = client.post(base + "scopes", headers=headers, json=approved().model_dump()).json()
    body = {"scope_id": scope["id"], "chunks": {"d1": ["c1"]}}
    rejected = client.post(
        base + "freeze", headers=headers, json={**body, "historical_eligible": True}
    )
    assert rejected.status_code == 422
    frozen = client.post(base + "freeze", headers=headers, json=body).json()
    restored = client.get(base + "evidence/" + frozen["id"]).json()
    assert restored == frozen
    assert restored["historical_eligible"] is False
    assert restored["formal_report_status"] == "NOT_ACCEPTED"


def test_readable_versions_do_not_grant_historical_eligibility(api):
    client, host, _, _ = api
    payload, read, headers = _attributed(api)
    base = "/api/research/knowledge/"
    sid = payload["session_id"]

    def post(route, body, status=200):
        response = client.post(base + route, json=body, headers=headers)
        assert response.status_code == status
        return response.json()

    payload["attributions"][0]["category"] = "conclusion"
    frozen = post("freeze", payload)
    read["evidence_ids"] = [frozen["id"]]
    reuse = {**read, "mode": "reuse"}
    reviewed = post("read", reuse)
    assert reviewed["groups"][0]["items"][0]["status"] == "pending_review"
    for result in (frozen, post("read", read), reviewed):
        assert result["historical_eligible"] is False
        assert result["formal_report_status"] == "NOT_ACCEPTED"
    post("read", {**reuse, "historical_eligible": True}, 422)

    host.knowledge.sync.rows[0]["version"] = 2
    current = post("search", {"session_id": sid, "query": "q"})["items"][0]
    for hit, version, status in (
        (payload["hit_ids"][0], 1, "superseded"),
        (current["hit_id"], 2, "current"),
    ):
        item = post("read", {"session_id": sid, "hit_id": hit})
        assert item["document_version"] == version and item["source_status"] == status
        assert item["content"] == "A cited paragraph" and item["sha256"] == current["sha256"]
        assert item["historical_eligible"] is False and "source_time_unknown" in item["limitations"]
    for body in (read, reuse):
        assert post("read", body, 409)["error"]["code"] == "knowledge_current_version_changed"
    assert host.knowledge.store.read("evidence", frozen["id"])["historical_eligible"] is False


def test_attribution_rechecks_source_and_session(api):
    client, host, upstream, _ = api
    _, read, headers = _attributed(api)
    other = host.store.create("fingpt", "Other")
    other.update(created=True, source_scope=["uploads"])
    host.store.save()
    url = "/api/research/knowledge/read"
    assert (
        client.post(url, json={**read, "session_id": other["id"]}, headers=headers).status_code
        == 403
    )
    upstream.download_allowed = False
    response = client.post(url, json=read, headers=headers)
    assert response.status_code == 403 and "研究机构" not in response.text
    upstream.download_allowed = True
    host.knowledge.sync.rows[0]["version"] += 1
    assert client.post(url, json=read, headers=headers).status_code == 409


def test_attribution_revoke_during_read(api):
    client, _host, upstream, _ = api
    _, read, headers = _attributed(api)
    original = upstream.original

    async def revoke(identifier):
        data = await original(identifier)
        upstream.active = False
        return data

    upstream.original = revoke
    response = client.post("/api/research/knowledge/read", json=read, headers=headers)
    assert response.status_code == 403 and "A cited paragraph" not in response.text


def test_attribution_disabled_during_read(api):
    client, host, upstream, _ = api
    _, read, headers = _attributed(api)
    original = upstream.original
    sync = host.knowledge.sync
    state = sync.status()
    sync.status = lambda: state

    async def disable(identifier):
        data = await original(identifier)
        state["enabled"] = False
        return data

    upstream.original = disable
    response = client.post("/api/research/knowledge/read", json=read, headers=headers)
    assert response.status_code == 409 and "A cited paragraph" not in response.text
    assert (
        client.post("/api/research/knowledge/read", json=read, headers=headers).status_code == 409
    )


@pytest.mark.parametrize("lane", ["search", "hit", "attribution", "reuse"])
def test_document_disabled_during_content_read(api, lane):
    client, host, upstream, _ = api
    payload, read, headers = _attributed(api)
    base = "/api/research/knowledge/"
    payload["attributions"][0]["category"] = "conclusion"
    frozen = client.post(base + "freeze", json=payload, headers=headers)
    assert frozen.status_code == 200
    identifier = frozen.json()["id"]
    read["evidence_ids"].append(identifier)
    store = host.knowledge.store
    record = store.read("evidence", identifier)
    receipts = list(store.records("receipts"))
    document, chunks = upstream.document, upstream.chunks
    disabled = False

    async def metadata(key):
        meta = await document(key)
        return {**meta, "enable_status": "disabled"} if disabled else meta

    async def disable(key):
        nonlocal disabled
        data = await chunks(key)
        disabled = True
        return data

    upstream.document = metadata
    upstream.chunks = disable
    body = {"session_id": payload["session_id"]}
    if lane == "search":
        body["query"] = "q"
    elif lane == "hit":
        body["hit_id"] = payload["hit_ids"][0]
    else:
        body = {**read, "mode": lane}
    endpoint = "search" if lane == "search" else "read"
    response = client.post(base + endpoint, json=body, headers=headers)
    assert disabled and response.status_code == 409
    assert "knowledge_document_not_ready" in response.text
    assert "A cited paragraph" not in response.text
    assert payload["attributions"][0]["statement"] not in response.text
    assert store.read("evidence", identifier) == record
    assert list(store.records("receipts")) == receipts


@pytest.mark.parametrize("endpoint", ["original", "chunks"])
@pytest.mark.parametrize("status", ["disabled", "reparsing", "deleted"])
def test_hit_rechecks_document_on_missing_content(api, endpoint, status):
    from app.research_web.store import StoreError

    client, _, upstream, _ = api
    payload, _, headers = _attributed(api)
    document = upstream.document
    missing = False

    async def metadata(key):
        meta = await document(key)
        if not missing:
            return meta
        if status == "deleted":
            raise StoreError("missing", "weknora_not_found", 404)
        if status == "disabled":
            return {**meta, "enable_status": "disabled"}
        return {**meta, "parse_status": "processing"}

    async def unavailable(key):
        nonlocal missing
        missing = True
        raise StoreError("missing", "weknora_not_found", 404)

    upstream.document = metadata
    setattr(upstream, endpoint, unavailable)
    body = {"session_id": payload["session_id"], "hit_id": payload["hit_ids"][0]}
    response = client.post("/api/research/knowledge/read", json=body, headers=headers)
    assert missing
    if status == "disabled":
        assert response.status_code == 409 and "knowledge_document_not_ready" in response.text
        assert "A cited paragraph" not in response.text
    else:
        assert response.status_code == 200
        assert response.json()["source_status"] == ("deleted" if status == "deleted" else "changed")
        assert response.json()["content"] == "A cited paragraph"


def _relay_evidence(api):
    import hashlib

    client, host, upstream, _ = api
    payload, read, headers = _attributed(api)
    root = payload["hit_ids"][0]
    sync = host.knowledge.sync
    files = {"d1": upstream.original_bytes, "d2": b"relay B", "d3": b"relay C"}
    for key in ("d2", "d3"):
        sync.rows.append(
            {
                **sync.rows[0],
                "document_id": key,
                "path": key + ".txt",
                "sha256": hashlib.sha256(files[key]).hexdigest(),
            }
        )

    async def original(identifier):
        return files[identifier]

    async def chunks(identifier):
        return [
            {
                **upstream.hit,
                "document_id": identifier,
                "content": (
                    files[identifier].decode() if identifier != "d1" else upstream.hit["content"]
                ),
            }
        ]

    async def search(*args, **kwargs):
        return [(await chunks(k))[0] for k in ("d2", "d3")]

    old_document = upstream.document

    async def document(identifier):
        return {
            **await old_document(identifier),
            "file_hash": hashlib.md5(files[identifier]).hexdigest(),
        }

    upstream.original, upstream.chunks, upstream.search, upstream.document = (
        original,
        chunks,
        search,
        document,
    )
    response = client.post(
        "/api/research/internal/data/knowledge-query",
        json={"session_id": payload["session_id"], "query": "relay"},
        headers={"X-Research-Data-Key": host.datahub.control["token"]},
    )
    hits = [item["hit_id"] for item in response.json()["items"]]
    assert len(hits) == 2
    payload["attributions"][0].update(category="conclusion", relay_hit_ids=hits)
    assert (
        client.post("/api/research/knowledge/freeze", json=payload, headers=headers).status_code
        == 422
    )
    payload["hit_ids"] = [root, *hits]
    frozen = client.post("/api/research/knowledge/freeze", json=payload, headers=headers)
    assert frozen.status_code == 200, frozen.text
    read["evidence_ids"].append(frozen.json()["id"])
    return read, headers, hits


@pytest.mark.parametrize(
    "change, expected",
    [
        ("download", 403),
        ("original", 409),
        ("chunks", 409),
        ("disabled", 409),
        ("version", 409),
        ("offline", 503),
    ],
)
def test_reuse_rechecks_sources_after_relay_read(api, change, expected):
    from app.research_web.store import StoreError

    client, host, upstream, _ = api
    read, headers, hits = _relay_evidence(api)
    read["mode"] = "reuse"
    url = "/api/research/knowledge/read"
    response = client.post(url, json=read, headers=headers)
    assert response.status_code == 200, response.text
    items = response.json()["groups"][0]["items"]
    assert [item["evidence_id"] for item in items] == read["evidence_ids"]
    assert [row["hit_id"] for row in items[1]["relays"]] == hits
    assert all(row["document_version"] == 1 for row in [*items, *items[1]["relays"]])
    original, chunks, document = upstream.original, upstream.chunks, upstream.document
    changed = False

    async def read_chunks(identifier):
        nonlocal changed
        rows = await chunks(identifier)
        if identifier == "d3" and not changed:
            changed = True
            if change == "version":
                host.knowledge.sync.rows[0]["version"] += 1
        if changed and identifier == "d2" and change == "chunks":
            rows[0]["content"] = "revised relay"
        return rows

    async def download(identifier):
        if changed and identifier == "d1":
            if change == "download":
                raise StoreError("denied", "weknora_scope_denied", 403)
            if change == "original":
                return b"revised original"
        return await original(identifier)

    async def metadata(identifier):
        if changed and identifier == "d2" and change == "offline":
            raise StoreError("offline", "weknora_unavailable", 503)
        row = await document(identifier)
        if changed and identifier == "d2" and change == "disabled":
            row["enable_status"] = "disabled"
        return row

    upstream.original, upstream.chunks, upstream.document = download, read_chunks, metadata
    rejected = client.post(url, json=read, headers=headers)
    assert changed and rejected.status_code == expected, rejected.text
    for private in ("Source", "A cited paragraph", "明年收入预计增长", "示例企业", *hits):
        assert private not in rejected.text


def test_attribution_distinct_relay_files_share_original(api):
    client, host, _, _ = api
    read, headers, hits = _relay_evidence(api)
    sync = host.knowledge.sync
    response = client.post("/api/research/knowledge/read", json=read, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["distinct_originals"] == 1 and result["distinct_documents"] == 3
    assert [r["hit_id"] for r in result["items"][1]["relays"]] == hits
    url = "/api/research/knowledge/read"
    read["cited_hit_id"] = hits[1]
    cited = client.post(url, json=read, headers=headers).json()
    assert cited["distinct_documents"] == 3
    (item,) = cited["items"]
    assert item["evidence_id"] == read["evidence_ids"][-1]
    assert item["citation_role"] == "relay" and item["relay_position"] == 2
    read["cited_hit_id"] = "a" * 64
    sync.rows.pop()
    assert (
        client.post("/api/research/knowledge/read", json=read, headers=headers).status_code == 409
    )


def test_attribution_not_exposed_by_preservation_get(api):
    client, _, upstream, _ = api
    payload, read, headers = _attributed(api)
    identifier = read["evidence_ids"][0]
    url = f"/api/research/knowledge/evidence/{identifier}"
    upstream.active = False
    assert (
        client.post("/api/research/knowledge/read", json=read, headers=headers).status_code == 403
    )
    denied = client.get(url)
    assert denied.status_code == 403 and "A cited paragraph" not in denied.text
    upstream.active = True
    response = client.get(url)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    manifest = response.json()
    assert "attributions" not in manifest
    assert payload["attributions"][0]["statement"] not in response.text
    assert (
        manifest["id"] == identifier and manifest["excerpts"][0]["content"] == "A cited paragraph"
    )
    sha = manifest["documents"][0]["sha256"]
    download = f"{url}/original/{sha}"
    upstream.active = False
    denied = client.get(download)
    assert denied.status_code == 403 and upstream.original_bytes not in denied.content
    upstream.active = True
    assert client.get(download).content == upstream.original_bytes
    assert (
        client.post("/api/research/knowledge/read", json=read, headers=headers).json()["items"][0][
            "category"
        ]
        == "forecast"
    )


def test_preserved_content_requires_separate_live_permissions(api):
    client, host, upstream, _ = api
    payload, read, headers = _attributed(api)
    url = f"/api/research/knowledge/evidence/{read['evidence_ids'][0]}"
    sha = client.get(url).json()["documents"][0]["sha256"]
    download = f"{url}/original/{sha}"
    upstream.calls.clear()
    for foreign in ("capture_ref", "0" * 64):
        assert client.get(f"{url}/original/{foreign}").status_code == 404
    assert ("original", "d1") not in upstream.calls
    invalid = client.post(
        "/api/research/knowledge/freeze", json={**payload, "capture_ref": sha}, headers=headers
    )
    assert invalid.status_code == 422
    upstream.download_allowed = False
    assert client.get(url).status_code == 200
    denied = client.get(download)
    assert denied.status_code == 403 and upstream.original_bytes not in denied.content
    upstream.download_allowed = True
    upstream.hit["content"] = "replacement"
    denied = client.get(url)
    assert denied.status_code == 409 and "A cited paragraph" not in denied.text
    receipt = client.post("/api/research/knowledge/freeze", json=payload, headers=headers)
    assert receipt.status_code == 200 and receipt.json()["id"] == read["evidence_ids"][0]
    assert "excerpts" not in receipt.json() and "A cited paragraph" not in receipt.text
    upstream.original_bytes = b"replacement"
    assert client.get(download).status_code == 409
    host.store.session(payload["session_id"])["source_scope"] = []
    assert client.get(url).status_code == client.get(download).status_code == 403


def test_preserved_rechecks_permissions_after_upstream_read(api):
    client, _, upstream, _ = api
    _, read, _ = _attributed(api)
    url = f"/api/research/knowledge/evidence/{read['evidence_ids'][0]}"
    sha = client.get(url).json()["documents"][0]["sha256"]
    original = upstream.original

    async def revoke(identifier):
        data = await original(identifier)
        upstream.active = False
        return data

    upstream.original = revoke
    denied = client.get(f"{url}/original/{sha}")
    assert denied.status_code == 403 and upstream.original_bytes not in denied.content
    upstream.active = True
    bases = upstream.knowledge_bases
    chunks = upstream.chunks

    async def revoked():
        return []

    async def revoke_library(identifier):
        upstream.knowledge_bases = revoked
        return await chunks(identifier)

    upstream.chunks = revoke_library
    assert client.get(url).status_code == 403
    upstream.knowledge_bases = bases
    upstream.chunks = chunks
    assert client.get(url).status_code == 200


def test_preserved_scope_uses_original_grant_and_download_right(api):
    from tests.research_web.test_weknora_service import approved

    client, host, upstream, _ = api
    session(client, host, upstream)
    headers = {"X-Research-User-Action": "?1"}
    scope = client.post(
        "/api/research/knowledge/scopes", json=approved().model_dump(), headers=headers
    ).json()
    data = {"scope_id": scope["id"], "chunks": {"d1": ["c1"]}}
    record = client.post("/api/research/knowledge/freeze", json=data, headers=headers).json()
    url = f"/api/research/knowledge/evidence/{record['id']}"
    download = f"{url}/original/{record['documents'][0]['sha256']}"
    assert client.get(download).content == upstream.original_bytes
    upstream.download_allowed = False
    assert client.get(url).json()["excerpts"] == record["excerpts"]
    assert client.get(download).status_code == 403
    upstream.user = "other"
    assert client.get(url).status_code == 403


def test_attribution_offline_candidates(api, monkeypatch):
    client, host, _, _ = api
    directory = host.asset_workspace.directory
    rows = directory.validate_items(
        {
            "items": [
                {
                    "code": code,
                    "asset": code + ".SH",
                    "exchange": "SH",
                    "name": "合成甲",
                    "asset_type": "stock",
                }
                for code in ("600001", "600002")
            ]
        }
    )
    snapshot = {"status": "ready", "digest": "a" * 64, "items": rows}
    monkeypatch.setattr(directory, "offline_snapshot", lambda: snapshot)
    monkeypatch.setattr(directory, "snapshot", lambda: pytest.fail("online refresh"))
    headers = {"X-Research-User-Action": "?1"}
    url = "/api/research/knowledge/read"
    body = {"mode": "security_candidates", "query": "合成甲", "limit": 1}
    assert client.post(url, json=body).status_code == 403
    assert client.post(
        "/api/research/internal/data/knowledge-read",
        json=body,
        headers={**headers, "X-Research-Data-Key": host.datahub.control["token"]},
    ).status_code in (403, 422)

    def search(q):
        res = client.post(url, json={**body, "query": q}, headers=headers)
        assert res.status_code == 200, res.text
        return res.json()

    result = search("合成甲")
    assert (
        result["status"] == "ambiguous"
        and result["matched_count"] == 2
        and len(result["items"]) == 1
    )
    assert result["digest"] == snapshot["digest"] and result["subject_status"] == "unverified"
    one = search("600001.SH")
    assert one["status"] == "candidate" and one["subject_status"] == "unverified"
    assert one["items"][0]["asset"] == "600001.SH" and one["provider"] == "tinysoft"
    assert search("合成乙")["status"] == "no_directory_match"
    snapshot["items"] = [rows[0], {**rows[1], "code": 600002}]
    invalid = search("600001.SH")
    assert invalid["status"] == "insufficient_evidence" and invalid["matched_count"] is None
    assert not invalid["items"] and "digest" not in invalid
    snapshot["items"] = rows
    for state in ("stale", "unavailable"):
        snapshot["status"] = state
        result = search("合成甲")
        assert result["status"] == "insufficient_evidence" and result["matched_count"] is None
        assert not result["items"] and not result.get("digest")
    snapshot["status"] = "ready"
    sequence = iter([snapshot, {"status": "unavailable"}])
    monkeypatch.setattr(directory, "offline_snapshot", lambda: next(sequence))
    assert search("合成甲")["status"] == "insufficient_evidence"


def test_attribution_pending_relation_times(api):
    client, _, _, _ = api
    payload, read, headers = _attributed(api)
    relation = {
        "predicate": "供应",
        "target": "合成乙",
        "scope": "华东",
        "product": "合成材料",
        "valid_from": "2026-01-01T00:00:00+08:00",
        "valid_to": "2026-06-01T00:00:00+08:00",
        "known_at": "2026-02-01T00:00:00+08:00",
        "time_evidence": "原件第二节披露日期",
        "basis": "disclosure",
    }

    def freeze(value):
        payload["attributions"][0]["relation"] = value
        return client.post("/api/research/knowledge/freeze", json=payload, headers=headers)

    for invalid in (
        {"valid_to": relation["valid_from"]},
        {"known_at": "2026-01-01"},
        {"target": " "},
        {"confirmed": True},
    ):
        assert freeze({**relation, **invalid}).status_code == 422
    result = freeze(relation)
    assert result.status_code == 200, result.text
    read["evidence_ids"].append(result.json()["id"])
    read["relation_at"] = "2026-01-31T16:00:00Z"

    def view():
        response = client.post("/api/research/knowledge/read", json=read, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    visible = view()
    assert len(visible["items"]) == 1 and visible["items"][0]["relation"] == relation
    assert visible["items"][0]["status"] == "pending_review" and not visible["historical_eligible"]
    for stamp in ("2026-01-31T15:59:59Z", "2026-05-31T16:00:00Z"):
        read["relation_at"] = stamp
        hidden = view()
        assert (
            hidden["items"] == []
            and hidden["distinct_originals"] == hidden["distinct_documents"] == 0
        )
    future = {**relation, "valid_from": "2026-03-01T00:00:00+08:00", "valid_to": None}
    read["evidence_ids"].append(freeze(future).json()["id"])
    read["relation_at"] = "2026-02-28T15:59:59Z"
    assert [item["relation"] for item in view()["items"]] == [relation]
    read["relation_at"] = "2026-02-28T16:00:00Z"
    assert [item["relation"] for item in view()["items"]] == [relation, future]
    read["relation_at"] = "2026-06-01T00:00:00+08:00"
    assert [item["relation"] for item in view()["items"]] == [future]


def test_l0_batch_undo_only_new_references(intake_api):
    request, sync, inbox, upstream, _ = intake_api
    for name in ["existing.txt", "changed.txt", "added.txt"]:
        (inbox / name).write_bytes(name.encode())
    request(["existing.txt", "changed.txt"])
    (inbox / "changed.txt").write_bytes(b"updated")
    batch = request(["added.txt", "added.txt", "existing.txt", "changed.txt", "missing.txt"]).json()
    ref = {k: batch["items"][0][k] for k in ("path", "version", "sha256")}
    ref["source_id"] = batch["source_id"]
    config = sync.store.config()
    sync.store.save_config(config)
    sync.store = type(sync.store)(sync.store.root)
    assert sync.store.config() == config
    record = request.batch(batch).json()
    assert record["counts"] == {"new": 1, "revision": 1, "failed": 1, "unchanged": 2}
    assert [i["path"] for i in record["added"]] == ["added.txt"]
    assert request.parse(ref).status_code == 200
    result = request.batch(batch, "undo").json()
    assert result["removed"] == ["added.txt"] and result["undone"]
    assert request.batch(batch, "undo").json() == result == request.batch(batch).json()
    assert request.parse(ref).status_code == 409
    assert (inbox / "added.txt").read_bytes() == b"added.txt"
    assert (inbox / "changed.txt").read_bytes() == b"updated"
    assert not sync.history("changed.txt")[-1]["tombstone"]
    assert not sync.history("existing.txt")[0]["tombstone"]
    again = request(["added.txt"]).json()
    assert again["items"][0]["version"] == 2
    assert again["items"][0]["sha256"] == ref["sha256"]
    assert request.parse(ref).status_code == 409
    current = request.parse({**ref, "version": 2})
    assert current.status_code == 200 and current.json()["historical_eligible"] is False
    assert request.batch(batch, "undo").json() == result
    assert not sync.history("added.txt")[-1]["tombstone"]
    assert request.batch(again, "undo").json()["removed"] == ["added.txt"]
    assert all(call == "identity" for call in upstream.calls)


def test_l0_batch_protects_revision_and_scan(intake_api):
    request, sync, inbox, _, _ = intake_api
    for name in ["a.txt", "b.txt"]:
        (inbox / name).write_bytes(b"initial")
    batch = request(["a.txt", "b.txt"]).json()
    (inbox / "a.txt").write_bytes(b"updated")
    revision = request(["a.txt"]).json()
    row = sync.history("b.txt")[0]
    sync.store.observe({"b.txt": row}, present={"a.txt", "b.txt"})
    assert request.batch(revision, "undo").json()["removed"] == []
    result = request.batch(batch, "undo").json()
    assert result["removed"] == [] and result["undone"]
    assert not any(row["tombstone"] for row in sync.history())


def test_l0_batch_authorization(intake_api, monkeypatch):
    request, sync, inbox, upstream, _ = intake_api
    (inbox / "private.txt").write_bytes(b"private")
    preview = request(["private.txt"], "inventory").json()
    batch = request(["private.txt"]).json()
    assert request.batch(preview, "undo").status_code == 404
    assert request.batch(batch, "undo", action=False).status_code == 403
    assert request.batch(batch, "undo", paths=["private.txt"]).status_code == 422
    assert request.batch(batch, "undo", source_id="0" * 64).status_code == 403
    assert request.batch(batch, "undo", batch_id="0" * 32).status_code == 404

    async def revoked():
        return []

    with monkeypatch.context() as patch:
        patch.setattr(upstream, "knowledge_bases", revoked)
        for mode in ["batch", "undo"]:
            response = request.batch(batch, mode)
            assert response.status_code == 403 and "private.txt" not in response.text
    (inbox / ".rwb-knowledge-owner.json").write_text("other")
    assert request.batch(batch, "undo").status_code == 409
    assert not sync.history()[0]["tombstone"]


@pytest.mark.parametrize("error,status", [(OSError, 400), (sqlite3.OperationalError, 503)])
def test_l0_batch_transaction_rollback(intake_api, monkeypatch, error, status):
    request, sync, inbox, _, _ = intake_api
    (inbox / "a.txt").write_bytes(b"initial")

    def failed(*args):
        raise error("disk")

    with monkeypatch.context() as patch:
        patch.setattr(sync.store, "_save_settings", failed)
        assert request(["a.txt"]).status_code == status
        assert not sync.history()
    batch = request(["a.txt"]).json()
    with monkeypatch.context() as patch:
        patch.setattr(sync.store, "_save_settings", failed)
        assert request.batch(batch, "undo").status_code == status
    assert not sync.history()[0]["tombstone"]
    assert not request.batch(batch).json()["undone"]


def test_l0_batch_expiration_preserves_references(intake_api):
    request, sync, inbox, _, _ = intake_api
    (inbox / "first.txt").write_bytes(b"original")
    first = request(["first.txt"]).json()
    for _ in range(31):
        last = request(["missing.txt"]).json()
    assert request.batch(first).status_code == 200
    assert request.batch(last).json()["counts"] == {"failed": 1}
    request(["first.txt"])
    assert request.batch(first, "undo").status_code == 404
    assert not sync.history()[0]["tombstone"]


def test_l0_batch_concurrent_registration(intake_api, monkeypatch):
    request, sync, inbox, _, _ = intake_api
    for name in ("a.txt", "b.txt"):
        (inbox / name).write_bytes(b"initial")
    observe = sync.store.observe

    def concurrent(observations, **kwargs):
        other = type(sync.store)(sync.store.root)
        other.observe({"b.txt": observations["b.txt"]}, present=None)
        observe(observations, **kwargs)

    monkeypatch.setattr(sync.store, "observe", concurrent)
    assert request(["a.txt", "b.txt"]).status_code == 409
    assert not sync.history("a.txt")
    assert len(sync.history("b.txt")) == 1


def test_reuse_preserves_challenges_and_due_conditions(api):
    client, host, upstream, _ = api
    payload, read, headers = _attributed(api)
    read["mode"] = "reuse"
    url = "/api/research/knowledge/read"
    assert client.post(url, json=read, headers=headers).json()["groups"] == []
    claim = payload["attributions"][0]
    payload["attributions"] = [
        {
            **claim,
            "category": "conclusion",
            "conditions": "库存下降",
            "verify_by": "2000-01-01T01:00:00+08:00",
        },
        {
            **claim,
            "category": "experience",
            "subject": "另一企业",
            "verify_by": "2099-01-01T00:00:00Z",
        },
        {**claim, "category": "counterevidence", "stance": "context"},
        {**claim, "category": "assumption", "stance": "challenges"},
        {**claim, "category": "experience", "subject": "另一企业", "conditions": "  "},
    ]
    frozen = client.post("/api/research/knowledge/freeze", json=payload, headers=headers).json()
    read["evidence_ids"].append(frozen["id"])
    response = client.post(url, json=read, headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    first, second = data["groups"]
    assert first["subject"] == claim["subject"] and first["subject_status"] == "unverified"
    assert first["candidate_indices"] == [1] and first["challenge_indices"] == [2, 3]
    assert first["items"][0]["category"] == "forecast"
    candidate = first["items"][1]
    assert candidate["conditions"] == "库存下降" and candidate["review_due"] is True
    assert candidate["content"] == "A cited paragraph" and candidate["evidence_id"] == frozen["id"]
    assert candidate["status"] == "pending_review" and candidate["document_version"] == 1
    assert second["candidate_indices"] == [0, 1] and second["challenge_indices"] == []
    assert second["items"][0]["review_due"] is False and second["items"][1]["review_due"] is None
    assert second["items"][1]["conditions_missing"] is True
    assert not data["historical_eligible"] and data["formal_report_status"] == "NOT_ACCEPTED"
    assert client.post(url, json=read).status_code == 403
    assert (
        client.post(
            url, json={**read, "relation_at": "2026-01-01T00:00:00Z"}, headers=headers
        ).status_code
        == 422
    )
    assert client.post(
        "/api/research/internal/data/knowledge-read",
        json=read,
        headers={**headers, "X-Research-Data-Key": host.datahub.control["token"]},
    ).status_code in (403, 422)
    upstream.download_allowed = False
    rejected = client.post(url, json=read, headers=headers)
    assert rejected.status_code == 403 and "库存下降" not in rejected.text
