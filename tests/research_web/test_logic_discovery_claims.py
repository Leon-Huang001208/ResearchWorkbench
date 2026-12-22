"""Account-local candidate to claim persistence with real Store, HTTP and SQLite."""

from concurrent.futures import ThreadPoolExecutor

from test_logic_os_backend import USER_ACTION_HEADERS, _build_test_app

from app.research_web.logic.discovery_claims import DiscoveryClaim, promote
from app.research_web.store import StoreError

PATH = "/api/research/logic/discovery-claims"
TABLE = "discovery_candidates"


def setup_candidate(tmp_path, monkeypatch):
    client, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    entity = research.logic.store.ensure_entity("600519.SH")
    body = {
        "event_id": "event_one",
        "group_id": "a" * 32,
        "task_id": "b" * 32,
        "version": "c" * 64,
        "target_id": entity["id"],
        "title": "毛利率",
        "body": "研究员主张",
        "verify_metric": "gross_margin_two_increases",
    }
    source = {
        "id": "d" * 64,
        "publisher": "通讯社",
        "title": "原公告",
        "content_sha256": "e" * 64,
        "published_at": "2024-01-02T00:00:00Z",
        "url": "https://example.org/1",
    }
    task = {
        "id": body["task_id"],
        "source_ids": [source["id"]],
        "status": "open",
        "rule": "verified_archive_v1",
        "version": body["version"],
    }
    group = {
        "id": body["group_id"],
        "task": task,
        "authorized": True,
        "read": True,
        "processed": False,
        "sources": [source],
        "reasons": [],
    }
    research.store.data[TABLE] = {
        "event_one": {
            "event_id": "event_one",
            "revision": 2,
            "version": body["version"],
            "verified": True,
            "scheduled": False,
            "stale": False,
            "first_public_at": source["published_at"],
            "groups": [group],
        }
    }
    research.store.save()
    return client, research, body


def test_claim_handoff_failure_reload_and_retry(tmp_path, monkeypatch):
    client, research, body = setup_candidate(tmp_path, monkeypatch)

    def fail(*args, **kwargs):
        raise StoreError("模拟中断", "interrupted", 503)

    with monkeypatch.context() as patch:
        insert = research.logic.store._insert_claim_in_tx

        def rollback(*args, **kwargs):
            insert(*args, **kwargs)
            fail()

        patch.setattr(research.logic.store, "_insert_claim_in_tx", rollback)
        assert client.post(PATH, json=body, headers=USER_ACTION_HEADERS).status_code == 503
    assert research.logic.store.list_claims() == []
    with monkeypatch.context() as patch:
        patch.setattr(research.store, "save", fail)
        response = client.post(PATH, json=body, headers=USER_ACTION_HEADERS)
        assert (
            response.status_code == 503
            and response.json()["error"]["code"] == "discovery_claim_link_pending"
        )
    assert "claim_id" not in research.store.data[TABLE]["event_one"]["groups"][0]["task"]
    (claim,) = research.logic.store.list_claims()
    research.logic.store.update_claim(claim["id"], {"body": "后续修订"})
    client, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    request = DiscoveryClaim(**body)
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda _: promote(research.logic, request), range(8)))
    assert all(row["id"] == claim["id"] and row["body"] == "后续修订" for row in rows)
    client, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    event = research.store.data[TABLE]["event_one"]
    group = event["groups"][0]
    assert event["revision"] == 3 and group["task"]["claim_id"] == claim["id"]
    assert group["read"] and not group["processed"]
    assert len(research.logic.store.list_claims()) == 1
    assert (
        client.post(PATH, json=dict(body, body="请求变化"), headers=USER_ACTION_HEADERS).status_code
        == 409
    )
    group["sources"][0]["content_sha256"] = "f" * 64
    assert client.post(PATH, json=body, headers=USER_ACTION_HEADERS).status_code == 409
    group["authorized"] = False
    assert client.post(PATH, json=body, headers=USER_ACTION_HEADERS).status_code == 403
    assert (
        research.logic.store.list_claims()[0]["metrics_snapshot"]["_discovery"]["sources"][0][
            "content_sha256"
        ]
        == "e" * 64
    )


def test_claim_handoff_permissions_and_provenance(tmp_path, monkeypatch):
    client, research, body = setup_candidate(tmp_path, monkeypatch)
    other, _ = _build_test_app(tmp_path / "other", monkeypatch, with_pit_lake=False)
    assert other.post(PATH, json=body, headers=USER_ACTION_HEADERS).status_code == 403
    assert client.post(PATH, json=body).status_code == 403
    assert (
        client.post(PATH, json=dict(body, sources=[]), headers=USER_ACTION_HEADERS).status_code
        == 422
    )
    forged = {
        "target_kind": "entity",
        "target_id": body["target_id"],
        "title": "冒用",
        "metrics_snapshot": {"_discovery": {}},
    }
    assert (
        client.post(
            "/api/research/logic/claims", json=forged, headers=USER_ACTION_HEADERS
        ).status_code
        == 422
    )
    event = research.store.data[TABLE]["event_one"]
    for field, value in [
        ("verified", False),
        ("stale", True),
        ("scheduled", True),
        ("version", "d" * 64),
    ]:
        with monkeypatch.context() as patch:
            patch.setitem(event, field, value)
            assert client.post(PATH, json=body, headers=USER_ACTION_HEADERS).status_code == 409
    event["groups"][0]["task"]["status"] = "needs_review"
    assert client.post(PATH, json=body, headers=USER_ACTION_HEADERS).status_code == 409
    assert not [c for c in research.logic.store.list_claims() if c["id"].startswith("intel_")]
