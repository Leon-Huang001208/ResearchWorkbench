"""Real Host routing, explicit consent and original quality contracts; no model calls."""

import copy
from uuid import uuid4

import pytest
from test_api import api, isolated_keyring
from test_discovery import ARTICLE, EVENT

__all__ = ["api", "isolated_keyring"]
ACTION = {"X-Research-User-Action": "?1"}


@pytest.fixture
def discovery_api(api, monkeypatch):
    client, native, service = api
    known = {}
    original = native.rpc

    async def rpc(method, payload):
        if method == "session.create":
            known[payload["sessionId"]] = {
                "sessionId": payload["sessionId"],
                "cwd": payload["cwd"],
                "running": False,
            }
        if method == "session.list":
            native.calls.append((method, payload))
            return {"items": list(known.values())}
        return await original(method, payload)

    async def reader(path, params=None):
        if path == "/intelligence":
            return {"reading": [copy.deepcopy(EVENT)], "cache_stale": True, "as_of": None}
        return {"event": copy.deepcopy(EVENT), "articles": [copy.deepcopy(ARTICLE)]}

    monkeypatch.setattr(native, "rpc", rpc)
    monkeypatch.setattr(service, "_model_tools_verified", lambda _sid: True)
    service.discovery.reader = reader
    return client, native, service


def prepare_body(client, mode="fingpt"):
    response = client.get("/api/research/discovery/feed")
    assert response.status_code == 200, response.text
    feed = response.json()
    theme = feed["themes"][0]
    return {
        "request_id": str(uuid4()),
        "feed_id": feed["feed_id"],
        "horizon": "medium",
        "theme_id": theme["id"],
        "material_ids": [theme["materials"][0]["id"]],
        "target_mode": mode,
        "question": "核查事件的来源、反证、传导和失效条件。",
    }


def test_feed_and_history_are_read_only_and_do_not_create_sessions(discovery_api):
    client, native, service = discovery_api
    before = set(service.store.data)
    response = client.get("/api/research/discovery/feed")
    assert response.json()["stale"] is True
    assert client.get("/api/research/discovery/handoffs").json() == {"items": []}
    assert client.get("/api/research/discovery/tracks").json()["items"] == []
    assert not service.store.data["sessions"]
    assert set(service.store.data) == before
    assert not any(name in {"session.create", "session.prompt"} for name, _ in native.calls)


def test_current_selection_is_read_only_and_can_be_frozen(discovery_api):
    client, native, service = discovery_api
    body = prepare_body(client)
    before = copy.deepcopy(service.store.data)
    selected = client.get(
        "/api/research/discovery/selection",
        params={key: body[key] for key in ("feed_id", "theme_id", "horizon")},
    )
    assert selected.status_code == 200, selected.text
    preview = selected.json()
    assert preview["feed_id"] != body["feed_id"]
    assert service.store.data == before
    assert not any(name in {"session.create", "session.prompt"} for name, _ in native.calls)
    theme = preview["themes"][0]
    response = client.post(
        "/api/research/discovery/prepare",
        json={
            **body,
            "feed_id": preview["feed_id"],
            "theme_id": theme["id"],
            "material_ids": [item["id"] for item in theme["materials"]],
        },
        headers=ACTION,
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "snapshot_ready"
    assert not any(name == "session.prompt" for name, _ in native.calls)
    rejected = client.get(
        "/api/research/discovery/selection",
        params={"feed_id": str(uuid4()), "theme_id": body["theme_id"], "horizon": "medium"},
    )
    assert rejected.status_code == 409


@pytest.mark.parametrize("mode", ["fingpt", "claw"])
def test_two_step_real_host_handoff_uses_same_quality_gate(discovery_api, mode):
    client, native, service = discovery_api
    body = prepare_body(client, mode)
    denied = client.post("/api/research/discovery/prepare", json=body)
    assert denied.status_code == 403
    response = client.post("/api/research/discovery/prepare", json=body, headers=ACTION)
    assert response.status_code == 200, response.text
    prepared = response.json()
    assert prepared["state"] == "snapshot_ready"
    assert prepared["execution_started"] is False
    assert not any(name == "session.prompt" for name, _ in native.calls)
    recovered = client.get(f"/api/research/discovery/requests/{body['request_id']}")
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["handoff_id"] == prepared["handoff_id"]
    rows = client.get("/api/research/discovery/handoffs").json()["items"]
    assert isinstance(rows, list) and len(rows) == 1
    execute = f"/api/research/discovery/handoffs/{prepared['handoff_id']}/execute"
    response = client.post(execute, json={"request_id": str(uuid4())}, headers=ACTION)
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "running", response.json()
    sid = prepared["session_id"]
    receipt = next(
        value
        for key, value in service.store.data["receipts"].items()
        if key.startswith(sid + ":") and value.get("research_contract")
    )
    assert receipt["research_contract"]["as_of"] == prepared["cutoff"]
    assert receipt["research_contract"]["mode"] == "deep"
    assert len(receipt["research_contract"]["requirements"]) >= 4
    assert receipt.get("quality_last_result", {}).get("status") != "passed"
    again = client.post(execute, json={"request_id": str(uuid4())}, headers=ACTION)
    assert again.status_code == 200
    assert len([1 for name, _ in native.calls if name == "session.prompt"]) == 1


def test_strict_inputs_do_not_accept_owner_url_or_permissions(discovery_api):
    client, native, _ = discovery_api
    body = prepare_body(client)
    for extra in [{"owner": "other"}, {"url": "https://example.com"}, {"source_scope": ["web"]}]:
        response = client.post(
            "/api/research/discovery/prepare", json={**body, **extra}, headers=ACTION
        )
        assert response.status_code == 422
    response = client.post(
        "/api/research/discovery/tracks",
        json={
            "request_id": str(uuid4()),
            "feed_id": body["feed_id"],
            "horizon": "medium",
            "theme_id": body["theme_id"],
            "condition": "观察新证据",
            "frequency": "daily",
            "time": "08:30",
            "mcp_tools": ["arbitrary"],
        },
        headers=ACTION,
    )
    assert response.status_code == 422
    assert not any(name in {"session.create", "session.prompt"} for name, _ in native.calls)


def test_generic_composer_cannot_bypass_unready_discovery_session(discovery_api):
    client, native, service = discovery_api
    body = prepare_body(client)
    prepared = client.post("/api/research/discovery/prepare", json=body, headers=ACTION).json()
    row = service.store.session(prepared["session_id"])
    row["discovery_creation_state"] = "configuration_required"
    service.store.save()
    response = client.post(
        f"/api/research/sessions/{row['id']}/messages",
        json={"text": "不能跳过准备", "expected_formats": []},
        headers={"Idempotency-Key": "discovery-not-ready"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "discovery_session_not_ready"
    assert not any(name == "session.prompt" for name, _ in native.calls)


def test_tenant_tracking_requires_manager_flag_and_keeps_general_api_denied(monkeypatch):
    import asyncio

    from starlette.requests import Request

    from app.research_web import tenant_policy
    from app.research_web.service import ResearchService

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    monkeypatch.delenv("RWB_DISCOVERY_TRACKING_ENABLED", raising=False)
    assert ResearchService.discovery_tracking_allowed() is False
    monkeypatch.setenv("RWB_DISCOVERY_TRACKING_ENABLED", "1")
    assert ResearchService.discovery_tracking_allowed() is True
    monkeypatch.setattr(tenant_policy, "_gateway_key", lambda: "fixture-gateway")
    for path, denied in [
        ("/api/research/automations", True),
        ("/api/research/sessions/id/automation-drafts", True),
        ("/api/research/discovery/feed", False),
    ]:
        request = Request(
            {
                "type": "http",
                "path": path,
                "method": "GET",
                "headers": [(b"x-rwb-tenant-gateway-key", b"fixture-gateway")],
            }
        )
        result = asyncio.run(tenant_policy.check_request(request))
        assert (result is not None) is denied


def test_registered_feed_and_track_run_routes_keep_tenant_scope(discovery_api, monkeypatch):
    client, native, service = discovery_api
    selection = prepare_body(client)
    saved = client.post(
        "/api/research/discovery/tracks",
        json={
            "request_id": str(uuid4()),
            "feed_id": selection["feed_id"],
            "horizon": "medium",
            "theme_id": selection["theme_id"],
            "condition": "核对冻结资料",
            "frequency": "daily",
            "time": "09:00",
        },
        headers=ACTION,
    )
    assert saved.status_code == 200, saved.text
    track = saved.json()
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_DISCOVERY_TRACKING_ENABLED", "1")
    monkeypatch.setattr("app.research_web.tenant_policy._gateway_key", lambda: "fixture-gateway")
    client.headers["X-RWB-Tenant-Gateway-Key"] = "fixture-gateway"
    # Test route admission only; no model or provider execution is dispatched.
    calls = []

    async def run(identifier, **kwargs):
        calls.append((identifier, kwargs))
        return {"id": "owned-run"}

    monkeypatch.setattr(service.automations, "run", run)
    payload = {"request_id": str(uuid4()), "expected_version": 1}
    path = f"/api/research/discovery/tracks/{track['id']}/run"
    assert client.post(path, json=payload).status_code == 403
    response = client.post(path, json=payload, headers=ACTION)
    assert response.status_code == 202, response.text
    assert calls == [(track["id"], {"expected_version": 1, "request_id": payload["request_id"]})]
    assert client.get(f"/api/research/discovery/tracks/{track['id']}/runs").status_code == 200
    assert client.get("/api/research/discovery/tracks/automation-foreign/runs").status_code == 404
    assert client.get("/api/research/automations").status_code == 403
    assert (
        client.post(
            "/api/research/discovery/registered-feeds/fed",
            json={
                "session_id": str(uuid4()),
                "url": "https://example.com/",
            },
            headers=ACTION,
        ).status_code
        == 422
    )
    assert not any(name == "session.prompt" for name, _ in native.calls)


@pytest.mark.asyncio
async def test_registered_invalid_discovery_never_falls_through_to_generic_model_executor(
    discovery_api,
):
    from app.research_web.store import StoreError

    _, native, service = discovery_api
    service.store.data.setdefault("discovery_tracks", {})["owned-invalid"] = {"schema": "invalid"}
    with pytest.raises(StoreError, match="批准范围不可核验"):
        await service.automations.executor({"id": "owned-invalid"}, {"id": "no-model-run"})
    assert not any(name in {"session.create", "session.prompt"} for name, _ in native.calls)


def test_real_host_raw_preview_association_is_owned_readonly_and_typed(discovery_api):
    client, native, service = discovery_api
    original = service.discovery.reader
    raw = {
        "title": "原始报道",
        "source": "公开发布者",
        "url": ARTICLE["url"],
        "ts": 1792742307,
        "raw_content": "归档正文",
    }

    async def reader(path, params=None):
        if path == "/radar":
            return {
                "industries": [{"name": "行业", "items": [raw]}],
                "cache_stale": False,
                "stats": {},
            }
        return await original(path, params)

    service.discovery.reader = reader
    feed = client.get("/api/research/discovery/feed").json()
    item = feed["news"][0]
    before = copy.deepcopy(service.store.data)
    args = {
        "feed_id": feed["feed_id"],
        "news_id": item["id"],
        "event_id": EVENT["id"],
        "horizon": "medium",
    }
    result = client.get("/api/research/discovery/association", params=args)
    assert result.status_code == 200, result.text
    assert result.json()["themes"][0]["related_events"][0]["matched_url"] == ARTICLE["url"]
    assert (
        client.get(
            "/api/research/discovery/association", params={**args, "feed_id": str(uuid4())}
        ).status_code
        == 409
    )
    assert (
        client.get(
            "/api/research/discovery/association", params={**args, "event_id": "not-in-feed"}
        ).status_code
        == 409
    )
    assert (
        client.get(
            "/api/research/discovery/association",
            params={**args, "news_id": "https://arbitrary.test"},
        ).status_code
        == 422
    )
    assert service.store.data == before
    assert not any(name in {"session.create", "session.prompt"} for name, _ in native.calls)


@pytest.mark.asyncio
async def test_discovery_opinions_quiet_hours_graceful():
    from types import SimpleNamespace

    from app.research_web.discovery.opinions import DiscoveryOpinionsCache

    class QuietHub:
        async def query_system(self, scope, tool, args, refresh=False):
            raise RuntimeError("quiet_hours")

    research = SimpleNamespace(datahub=QuietHub())
    opinions = await DiscoveryOpinionsCache().get(research, clusters=[])
    assert opinions["quiet_hours"] is True
    assert opinions["status"] == "quiet_hours"


def test_candidate_grouping_rule_split_and_correction(discovery_api):
    client, _native, service = discovery_api
    selection = {
        k: v for k, v in prepare_body(client).items() if k in ("feed_id", "theme_id", "horizon")
    }
    event = dict(EVENT, verification={"closed_loop": True, "blockers": []})
    articles = [
        dict(
            ARTICLE,
            id=str(i),
            source=f"出版者{i}",
            url=f"https://example.org/{i}",
            published_at=1680000000,
        )
        for i in range(3)
    ]

    async def reader(path, params=None):
        assert path == "/intelligence/events/event_one"
        return {"event": event, "articles": articles}

    service.discovery.reader = reader
    path = "/api/research/discovery/candidates"

    def refresh():
        response = client.post(path, json=selection, headers=ACTION)
        assert response.status_code == 200, response.text
        return response.json()

    def act(row, action, **kwargs):
        response = client.post(
            path + "/event_one/actions",
            json=dict(
                expected_revision=row["revision"],
                group_id=row["groups"][0]["id"],
                action=action,
                **kwargs,
            ),
            headers=ACTION,
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert client.post(path, json=selection).status_code == 403
    assert client.post(path, json=dict(selection, articles=[]), headers=ACTION).status_code == 422
    row = refresh()
    assert len(row["groups"]) == 1 and len(row["groups"][0]["sources"]) == 3
    assert not row["groups"][0]["task"]
    row = act(row, "read")
    assert not row["groups"][0]["processed"]
    row = act(row, "authorize")
    task = row["groups"][0]["task"]
    assert task["status"] == "open"
    articles.reverse()
    assert refresh() == row
    row = act(row, "split", source_ids=task["source_ids"][:1])
    assert row["groups"][0]["task"]["status"] == "needs_review"
    assert not row["groups"][1]["authorized"] and not row["groups"][1]["task"]
    row = act(row, "authorize")
    current = row["groups"][0]
    assert current["task_history"] == [dict(task, status="needs_review")]
    assert current["task"]["source_ids"] == task["source_ids"][1:]
    assert current["task"]["status"] == "open" and current["task"]["id"] != task["id"]
    assert act(row, "authorize") == row
    row = act(row, "read")
    articles[0]["content"] = "更正"
    updated = refresh()
    assert updated["previous_version"] == row["version"] and not updated["groups"][0]["read"]
    assert [len(g["sources"]) for g in updated["groups"]] == [2, 1]
    assert client.get(path).json()["items"] == [updated]
    assert not service.store.data["sessions"]


def test_candidate_schedule_and_incomplete_evidence_disallow_upgrade(discovery_api):
    client, _, service = discovery_api
    selection = {
        k: v for k, v in prepare_body(client).items() if k in ("feed_id", "theme_id", "horizon")
    }
    event = dict(EVENT, lifecycle="announced", verification={"closed_loop": True, "blockers": []})

    async def reader(path, params=None):
        return {"event": event, "articles": [ARTICLE]}

    service.discovery.reader = reader
    path = "/api/research/discovery/candidates"
    row = client.post(path, json=selection, headers=ACTION).json()
    body = {"action": "authorize", "expected_revision": 1, "group_id": row["groups"][0]["id"]}
    response = client.post(path + "/event_one/actions", headers=ACTION, json=body)
    group = response.json()["groups"][0]
    assert (
        "check_only" in group["reasons"]
        and "incomplete_sources" in group["reasons"]
        and group["task"] is None
    )
    assert client.post(path + "/event_one/actions", headers=ACTION, json=body).status_code == 409


@pytest.fixture
def promoted_intel(discovery_api, monkeypatch):
    client, _, service = discovery_api
    selection = {
        k: v for k, v in prepare_body(client).items() if k in ("feed_id", "theme_id", "horizon")
    }
    article = dict(ARTICLE, published_at=1680000000)

    async def reader(path, params=None):
        event = dict(
            EVENT, first_public_at=1680000000, verification={"closed_loop": True, "blockers": []}
        )
        return {"event": event, "articles": [article]}

    service.discovery.reader = reader

    def post(path, payload=None, status=200):
        response = client.post("/api/research/" + path, json=payload, headers=ACTION)
        assert response.status_code == status, response.text
        return response.json()

    candidates = "discovery/candidates"
    row = post(candidates, selection)

    def act(row, action):
        return post(
            candidates + "/event_one/actions",
            {
                "expected_revision": row["revision"],
                "group_id": row["groups"][0]["id"],
                "action": action,
            },
        )

    row = act(row, "authorize")
    group = row["groups"][0]
    entity = service.logic.store.ensure_entity("600519.SH")
    request = {
        "event_id": "event_one",
        "group_id": group["id"],
        "task_id": group["task"]["id"],
        "version": row["version"],
        "target_id": entity["id"],
        "title": "毛利率",
        "body": "原判断",
        "verify_metric": "gross_margin_two_increases",
    }
    claim = post("logic/discovery-claims", request)
    path = "logic/claims/" + claim["id"]
    periods = {
        day: {
            "gross_margin_pct": value,
            "margin_source": "pit",
            "margin_available_at": "2025-12-01",
        }
        for day, value in [("2025-03-31", 10), ("2025-06-30", 11), ("2025-09-30", 12)]
    }
    monkeypatch.setattr(
        service.logic.pit,
        "get_layer1_forensic",
        lambda _: {"available": True, "financial_periods": periods},
    )
    return (
        post,
        path,
        request,
        periods,
        article,
        lambda: post(candidates, selection),
        act,
        service.logic,
    )


def test_intel_condition_repeat_and_review(promoted_intel):
    post, path, request, periods, _, refresh, _, logic = promoted_intel
    linked = refresh()
    first = post(path + "/condition")
    assert first["needs_review"] and first["condition"]["observation"]["result"] == "met"
    review = {
        "expected_version": first["review_version"],
        "decision": "maintain",
        "reason": "核对来源",
    }
    assert not post(path + "/review", review)["needs_review"]
    post(path + "/review", review, 409)
    assert not post(path + "/condition")["needs_review"]
    assert refresh() == linked
    periods["2025-09-30"]["gross_margin_pct"] = 9
    changed = post(path + "/condition")
    assert changed["needs_review"] and changed["condition"]["observation"]["result"] == "unmet"
    assert changed["body"] == "原判断"
    post(path + "/review", review, 409)
    revised = post(
        path + "/review",
        dict(
            review,
            expected_version=changed["review_version"],
            decision="revise",
            revised_body="修订判断",
        ),
    )
    replay = post("logic/discovery-claims", request)
    assert replay == revised and replay["body"] == "修订判断" and not replay["needs_review"]
    assert len(replay["condition"]["history"]) == 2 and len(logic.store.list_claims()) == 1
    assert replay["metrics_snapshot"]["_discovery"] == first["metrics_snapshot"]["_discovery"]


def test_intel_revocation_and_replacement(promoted_intel, monkeypatch):
    post, path, request, periods, _, refresh, act, logic = promoted_intel
    first = post(path + "/condition")
    review = {
        "expected_version": first["review_version"],
        "decision": "withdraw",
        "reason": "核对来源",
    }
    revoked = act(refresh(), "revoke")
    post(path + "/review", review, 403)
    with monkeypatch.context() as patch:
        patch.setattr(logic.pit, "get_layer1_forensic", lambda _: pytest.fail("revoked PIT read"))
        post(path + "/condition", status=403)
    periods["2025-09-30"]["gross_margin_pct"] = 9
    post("logic/entities/" + request["target_id"] + "/forensic-scan", {})
    assert logic.store.list_claims() == [first]
    replacement = act(revoked, "authorize")
    assert replacement["groups"][0]["task"]["id"] != request["task_id"]
    post(path + "/review", review, 409)
    post(path + "/condition", status=409)
    assert logic.store.list_claims() == [first]


def test_intel_archive_change_during_condition(promoted_intel, monkeypatch):
    from app.research_web.store import StoreError

    post, path, _, _, article, refresh, _, logic = promoted_intel
    first = post(path + "/condition")

    def correct(_):
        article["content"] = "归档更正"
        assert refresh()["groups"][0]["task"]["status"] == "needs_review"
        return {"available": False}

    monkeypatch.setattr(logic.pit, "get_layer1_forensic", correct)
    with pytest.raises(StoreError) as error:
        logic.check_condition(first["id"])
    assert error.value.code == "discovery_claim_conflict"
    post(
        path + "/review",
        {"expected_version": first["review_version"], "decision": "maintain", "reason": "旧观察"},
        409,
    )
    assert logic.store.list_claims() == [first]


@pytest.mark.parametrize("replace_task", [False, True])
def test_intel_archive_invalid_pending(promoted_intel, discovery_api, replace_task):
    client, _, _ = discovery_api
    post, path, _, periods, _, refresh, act, _ = promoted_intel
    first = post(path + "/condition")
    review = {
        "expected_version": first["review_version"],
        "decision": "maintain",
        "reason": "核对原件",
    }
    prior = post(path + "/review", review)
    periods["2025-09-30"]["gross_margin_pct"] = 9
    pending = post(path + "/condition")
    archive = {
        "expected_version": pending["review_version"],
        "decision": "archive_invalid",
        "reason": "旧关联已失效",
    }
    post(path + "/review", archive, 409)
    revoked = act(refresh(), "revoke")
    if replace_task:
        act(revoked, "authorize")
    post(path + "/review", dict(archive, expected_version=first["review_version"]), 409)
    post(path + "/review", dict(archive, revised_body="非法修订"), 422)
    url = "/api/research/" + path
    assert client.patch(url, json={"body": "未退出"}, headers=ACTION).status_code == 409
    closed = post(path + "/review", archive)
    assert (
        not closed["needs_review"]
        and closed["condition"]["history"] == prior["condition"]["history"]
    )
    assert (
        closed["condition"]["archived_invalid"][-1]["observation"]
        == pending["condition"]["observation"]
    )
    assert closed["condition"]["archived_invalid"][-1]["reason"] == archive["reason"]
    for field in ("status", "status_reason", "body", "title", "stance"):
        assert closed[field] == pending[field]
    post(path + "/review", archive, 409)
    changed = client.patch(url, json={"body": "后续人工修订"}, headers=ACTION)
    assert changed.status_code == 200 and changed.json()["body"] == "后续人工修订"
    assert changed.json()["condition"] == closed["condition"]


def test_intel_link_recovery_reopens_same_observation(promoted_intel, monkeypatch):
    post, path, request, _, _, _, _, logic = promoted_intel
    first = post(path + "/condition")
    archive = {
        "expected_version": first["review_version"],
        "decision": "archive_invalid",
        "reason": "关联待恢复",
    }
    task = logic.research.store.data["discovery_candidates"]["event_one"]["groups"][0]["task"]
    with monkeypatch.context() as patch:
        patch.delitem(task, "claim_id")
        post(path + "/condition", status=409)
        assert post(path + "/review", archive)["condition"]["invalidated"]
    reopened = post(path + "/condition")
    assert reopened["needs_review"] and reopened["review_version"] != first["review_version"]
    assert reopened["condition"]["observation"] == first["condition"]["observation"]
    assert len(reopened["condition"]["archived_invalid"]) == 1
    ordinary = logic.store.create_claim(
        {
            "target_kind": "entity",
            "target_id": request["target_id"],
            "title": "独立判断",
            "body": "原文",
            "verify_metric": request["verify_metric"],
        }
    )
    other = "logic/claims/" + ordinary["id"]
    current = post(other + "/condition")
    post(other + "/review", dict(archive, expected_version=current["review_version"]), 409)
    assert post(other + "/condition") == current


@pytest.mark.parametrize("scan", [False, True])
def test_intel_out_of_order_condition(promoted_intel, monkeypatch, scan):
    from app.research_web.logic.models import ForensicScanRequest
    from app.research_web.store import StoreError

    _, path, _, periods, _, _, _, logic = promoted_intel
    claim_id = path.split("/")[-1]
    read = logic.pit.get_layer1_forensic
    latest = []

    def delayed(symbol):
        old = copy.deepcopy(read(symbol))
        monkeypatch.setattr(logic.pit, "get_layer1_forensic", read)
        periods["2025-09-30"]["gross_margin_pct"] = 9
        latest.append(logic.check_condition(claim_id))
        return old

    monkeypatch.setattr(logic.pit, "get_layer1_forensic", delayed)
    with pytest.raises(StoreError) as error:
        if scan:
            logic.forensic_scan("600519.SH", ForensicScanRequest())
        else:
            logic.check_condition(claim_id)
    assert error.value.code == "logic_review_conflict"
    assert latest[0]["condition"]["observation"]["result"] == "unmet"
    assert logic.store.list_claims() == latest


def test_candidate_claim_condition_review_journey(promoted_intel, monkeypatch):
    from app.research_web.logic import storage as logic_storage

    post, path, request, periods, _, refresh, _, logic = promoted_intel
    # Freeze clock to verify monotonic check_seq advances review_version even within one tick
    monkeypatch.setattr(logic_storage, "utc_now_iso", lambda: "2026-12-24T08:00:00+00:00")
    first = post(path + "/condition")
    assert first["needs_review"] and first["condition"]["check_seq"] == 1
    assert first["condition"]["observation"]["result"] == "met"

    # Unchanged observation does not bump check_seq or reopen after review
    maintained = post(
        path + "/review",
        {
            "expected_version": first["review_version"],
            "decision": "maintain",
            "reason": "初审通过",
        },
    )
    assert not maintained["needs_review"] and maintained["condition"]["check_seq"] == 1
    repeated = post(path + "/condition")
    assert repeated == maintained

    # Changed PIT observation bumps check_seq to 2 under identical timestamp
    periods["2025-09-30"]["gross_margin_pct"] = 9
    second = post(path + "/condition")
    assert second["needs_review"] and second["condition"]["check_seq"] == 2
    assert second["review_version"] != first["review_version"]

    # Temporary link loss -> archive_invalid records check_seq=2 -> recovery reopens at check_seq=3
    task = logic.research.store.data["discovery_candidates"]["event_one"]["groups"][0]["task"]
    with monkeypatch.context() as patch:
        patch.delitem(task, "claim_id")
        archived = post(
            path + "/review",
            {
                "expected_version": second["review_version"],
                "decision": "archive_invalid",
                "reason": "回写暂断，先归档待复核观察",
            },
        )
        assert not archived["needs_review"]
        assert archived["condition"]["archived_invalid"][-1]["check_seq"] == 2
    reopened = post(path + "/condition")
    assert reopened["needs_review"] and reopened["condition"]["check_seq"] == 3
    assert reopened["review_version"] != second["review_version"]

    # Final manual revision closes review and idempotent candidate promotion replay returns latest
    revised = post(
        path + "/review",
        {
            "expected_version": reopened["review_version"],
            "decision": "revise",
            "reason": "复查后修订",
            "revised_body": "修订后的研究判断",
        },
    )
    assert not revised["needs_review"] and revised["body"] == "修订后的研究判断"
    assert post("logic/discovery-claims", request) == revised
    assert refresh()["groups"][0]["task"]["claim_id"] == revised["id"]
