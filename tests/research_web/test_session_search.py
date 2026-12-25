"""Read-only full-text search across owned active external harness sessions (zero DSH RPC)."""

from __future__ import annotations

import copy
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_api import isolated_keyring  # noqa: F401

from app.research_web.client import ExternalHarnessRuntimeClient, RuntimeFailure
from app.research_web.fingpt_harness.events import SessionLedgerStore
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError


def _create_external_session(
    store: Store,
    mode: str,
    title: str,
    *,
    messages: list[dict] | None = None,
    turns: list[dict] | None = None,
    deleted: bool = False,
) -> dict:
    row = store.create(mode, title)
    row.update(
        session_family="external_harness",
        execution_engine="external_harness",
        fingpt_terminal=True,
        created=True,
        status="idle",
    )
    store.save()
    ledger_store = SessionLedgerStore()
    ledger = ledger_store.load(row["id"], store.directory(row["id"]))
    if messages is not None:
        ledger["messages"] = messages
    if turns is not None:
        ledger["turns"] = turns
    ledger_store.save(row["id"], store.directory(row["id"]), ledger)
    if deleted:
        row["deleted_at"] = 1.0
        store.save()
    return row


def search_fixture(tmp_path: Path, *, owned: bool = True):
    store = Store(tmp_path)
    claw = _create_external_session(
        store,
        "claw",
        "本地 Claw 标题",
        messages=[{"role": "assistant", "text": "这是一条正文匹配，不是标题"}],
    )
    fingpt = _create_external_session(
        store,
        "fingpt",
        "本地 FinGPT 标题",
        messages=[{"role": "assistant", "text": "FinGPT 外置正文内容匹配"}],
    )
    deleted = _create_external_session(
        store,
        "claw",
        "已删除会话",
        messages=[{"role": "assistant", "text": "禁止泄露已删除正文"}],
        deleted=True,
    )
    # A legacy built-in session row must NEVER be returned by search
    legacy = store.create("fingpt", "老内置会话正文匹配")
    legacy["created"] = True
    store.save()

    rpc_calls = []

    async def rpc(method, payload):
        rpc_calls.append((method, payload))
        raise AssertionError(f"DSH RPC {method} must never be called for session search")

    owner = SimpleNamespace(
        store=store,
        client=SimpleNamespace(rpc=rpc),
        owned=owned,
        expected_cwd=None,
        service_only=False,
        _is_external_harness_client=lambda: False,
    )
    owner.ensure_owned = MethodType(ResearchService.ensure_owned, owner)
    owner.search_sessions = MethodType(ResearchService.search_sessions, owner)
    return owner, rpc_calls, claw, fingpt, deleted


@pytest.mark.asyncio
async def test_search_filters_owned_active_external_sessions_without_dsh_rpc(tmp_path: Path):
    owner, rpc_calls, claw, fingpt, _deleted = search_fixture(tmp_path)
    before = copy.deepcopy(owner.store.data)

    result = await owner.search_sessions("  正文匹配  ", mode="claw")
    assert result == {
        "items": [
            {
                "id": claw["id"],
                "title": claw["title"],
                "mode": "claw",
                "snippet": "这是一条正文匹配，不是标题",
            }
        ],
        "has_more": False,
        "source": "research_web",
        "unavailable_count": 0,
    }
    assert rpc_calls == []
    assert owner.store.data == before

    all_result = await owner.search_sessions("匹配")
    assert all_result["source"] == "research_web"
    assert {item["id"] for item in all_result["items"]} == {claw["id"], fingpt["id"]}
    assert rpc_calls == []

    # Deleted and legacy rows are never leaked
    deleted_result = await owner.search_sessions("禁止泄露")
    assert deleted_result["items"] == []
    legacy_result = await owner.search_sessions("老内置会话")
    assert legacy_result["items"] == []


@pytest.mark.asyncio
async def test_search_matches_title_and_turn_fallback(tmp_path: Path):
    store = Store(tmp_path)
    title_only = _create_external_session(store, "fingpt", "宁德时代深度跟踪", messages=[])
    turn_only = _create_external_session(
        store,
        "fingpt",
        "未命中标题",
        messages=[],
        turns=[{"turn_id": "t1", "prompt": "请分析贵州茅台渠道库存周期"}],
    )
    service = ResearchService(ExternalHarnessRuntimeClient(), store, owned=True)
    try:
        res_title = await service.search_sessions("宁德时代")
        assert res_title["source"] == "research_web"
        assert [i["id"] for i in res_title["items"]] == [title_only["id"]]

        res_turn = await service.search_sessions("渠道库存周期")
        assert res_turn["source"] == "research_web"
        assert [i["id"] for i in res_turn["items"]] == [turn_only["id"]]
        assert "渠道库存周期" in res_turn["items"][0]["snippet"]
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query", ["", " \n\t ", "a\x00b", "a" * 501, "😀" * 251, "\ud800", None, 1]
)
async def test_search_invalid_query_rejected(tmp_path: Path, query):
    owner, rpc_calls, *_ = search_fixture(tmp_path)
    with pytest.raises(StoreError) as failure:
        await owner.search_sessions(query)
    assert failure.value.code == "invalid_request" and failure.value.status == 422
    assert rpc_calls == []


@pytest.mark.asyncio
async def test_search_query_utf16_boundary_and_snippet_cap(tmp_path: Path):
    store = Store(tmp_path)
    _create_external_session(
        store,
        "fingpt",
        "超长片段",
        messages=[{"role": "assistant", "text": "😀" * 300}],
    )
    service = ResearchService(ExternalHarnessRuntimeClient(), store, owned=True)
    try:
        res = await service.search_sessions("😀" * 250)
        assert res["source"] == "research_web"
        assert len(res["items"]) == 1
        assert len(res["items"][0]["snippet"]) <= 240
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_search_unowned_fails_closed(tmp_path: Path):
    owner, rpc_calls, *_ = search_fixture(tmp_path, owned=False)
    with pytest.raises(RuntimeFailure) as failure:
        await owner.search_sessions("secret-query")
    assert failure.value.code == "read_only_runtime"
    assert rpc_calls == []


def test_http_session_search_endpoint_returns_research_web_source(tmp_path: Path):
    store = Store(tmp_path)
    session = _create_external_session(
        store,
        "fingpt",
        "中际旭创光模块纪要",
        messages=[{"role": "assistant", "text": "1.6T 光模块出货量超预期"}],
    )
    service = ResearchService(ExternalHarnessRuntimeClient(), store, owned=True)
    app = create_app(service)
    with TestClient(app) as client:
        resp = client.post("/api/research/sessions/search", json={"query": "光模块"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["source"] == "research_web"
        assert body["unavailable_count"] == 0
        assert body["has_more"] is False
        assert len(body["items"]) == 1
        assert body["items"][0]["id"] == session["id"]
