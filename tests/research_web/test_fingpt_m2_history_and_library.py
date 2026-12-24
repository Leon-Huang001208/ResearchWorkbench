"""Offline unit & contract tests for FinGPT M2 history store and library picker."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.research_web.fingpt_harness.events import (
    LEDGER_FILENAME,
    SESSION_FAMILY_BUILTIN,
    SESSION_FAMILY_EXTERNAL,
    HarnessRuntimeError,
    empty_ledger,
)
from app.research_web.fingpt_harness.history_store import (
    ORGANIZATION_FILENAME,
    FinGPTHistoryStore,
)
from app.research_web.fingpt_harness.library_picker import FinGPTLibraryPicker
from app.research_web.fingpt_harness.workspace import SessionWorkspace
from app.research_web.knowledge_backend.sync_storage import SyncStore
from app.research_web.report_workflows import collaboration_acl, knowledge_views
from app.research_web.report_workflows.catalog import ReportWorkflowService
from app.research_web.store import Store, StoreError


def _make_external_session(
    store: Store,
    *,
    title: str,
    mode: str = "deep",
    status: str = "idle",
    harness_id: str = "builtin-codex",
    harness_name: str = "Codex CLI",
    model: str = "gpt-5.4",
    updated_at: float | None = None,
    messages: list[dict[str, Any]] | None = None,
    sources: list[dict[str, Any]] | None = None,
    workspace_files: list[dict[str, Any]] | None = None,
) -> str:
    row = store.create("fingpt", title)
    now = updated_at if updated_at is not None else time.time()
    row.update(
        session_family=SESSION_FAMILY_EXTERNAL,
        execution_engine=SESSION_FAMILY_EXTERNAL,
        fingpt_terminal=True,
        created=True,
        harness_id=harness_id,
        harness_name=harness_name,
        model=model,
        research_mode=mode,
        harness_mode=mode,
        status=status,
        created_at=now,
        updated_at=now,
    )
    store.save()
    sid = row["id"]
    session_root = store.directory(sid)
    control_dir = session_root / ".control"
    control_dir.mkdir(parents=True, exist_ok=True)
    ledger = empty_ledger()
    ledger["messages"] = messages or []
    ledger["sources"] = sources or []
    ledger["workspace_files"] = workspace_files or []
    (control_dir / LEDGER_FILENAME).write_text(
        json.dumps(ledger, ensure_ascii=False), encoding="utf-8"
    )
    return sid


def _make_builtin_session(
    store: Store, *, title: str, mode: str = "fingpt", research_mode: str = "quick"
) -> str:
    row = store.create(mode, title)
    row["research_mode"] = research_mode
    row["created"] = True
    store.save()
    return row["id"]


# ---------------------------------------------------------------------------
# 1. FinGPTHistoryStore: folders CRUD & non-destructive delete
# ---------------------------------------------------------------------------


def test_folders_crud_and_non_destructive_delete(tmp_path: Path) -> None:
    store = Store(tmp_path / "rwb")
    history = FinGPTHistoryStore(store.root, store)

    assert history.list_folders() == []

    # Blank / duplicate validation -> 422
    with pytest.raises(HarnessRuntimeError) as blank_exc:
        history.create_folder("   ")
    assert blank_exc.value.status == 422

    f1 = history.create_folder("AI 算力链")
    assert f1["id"].startswith("fld_")
    assert f1["name"] == "AI 算力链"
    assert f1["session_count"] == 0
    assert (store.root / "fingpt-harness" / ORGANIZATION_FILENAME).is_file()

    with pytest.raises(HarnessRuntimeError) as dup_exc:
        history.create_folder("ai 算力链")
    assert dup_exc.value.status == 422

    f2 = history.create_folder("宏观策略")
    assert [f["name"] for f in history.list_folders()] == ["AI 算力链", "宏观策略"]

    # Rename folder
    renamed = history.rename_folder(f1["id"], "半导体与算力")
    assert renamed["name"] == "半导体与算力"
    assert renamed["id"] == f1["id"]

    with pytest.raises(HarnessRuntimeError) as missing_exc:
        history.rename_folder("fld_missing", "不存在")
    assert missing_exc.value.status == 404

    with pytest.raises(HarnessRuntimeError) as dup_rename_exc:
        history.rename_folder(f1["id"], "宏观策略")
    assert dup_rename_exc.value.status == 422

    # Bind two sessions (one external, one transitional built-in)
    s_ext = _make_external_session(store, title="英伟达财报复盘")
    s_bi = _make_builtin_session(store, title="内置半导体速览")
    history.update_organization(s_ext, folder_id=f1["id"], pinned=True)
    history.update_organization(s_bi, folder_id=f1["id"])

    folders = {f["id"]: f for f in history.list_folders()}
    assert folders[f1["id"]]["session_count"] == 2
    assert folders[f2["id"]]["session_count"] == 0

    # Delete folder -> unbinds sessions, NEVER deletes sessions
    deleted = history.delete_folder(f1["id"])
    assert deleted["deleted"] == f1["id"]
    assert set(deleted["unbound_session_ids"]) == {s_ext, s_bi}

    assert [f["id"] for f in history.list_folders()] == [f2["id"]]
    assert s_ext in store.data["sessions"]
    assert s_bi in store.data["sessions"]
    assert store.data["sessions"][s_ext].get("deleted_at") is None
    assert store.data["sessions"][s_bi].get("deleted_at") is None
    assert history.get_organization(s_ext) == {
        "pinned": True,
        "archived": False,
        "folder_id": None,
    }
    assert history.get_organization(s_bi) == {
        "pinned": False,
        "archived": False,
        "folder_id": None,
    }

    with pytest.raises(HarnessRuntimeError) as del_missing:
        history.delete_folder(f1["id"])
    assert del_missing.value.status == 404


def test_session_organization_updates_and_persistence(tmp_path: Path) -> None:
    store = Store(tmp_path / "rwb")
    history = FinGPTHistoryStore(store.root, store)
    folder = history.create_folder("消费龙头")
    sid = _make_external_session(store, title="贵州茅台跟踪")
    s_builtin = _make_builtin_session(store, title="过渡内置会话")

    # Initial defaults
    assert history.get_organization(sid) == {
        "pinned": False,
        "archived": False,
        "folder_id": None,
    }

    # Update title, pin, folder
    res = history.update_organization(
        sid,
        title="贵州茅台 2026Q3 跟踪",
        pinned=True,
        folder_id=folder["id"],
    )
    assert res["session_id"] == sid
    assert res["title"] == "贵州茅台 2026Q3 跟踪"
    assert res["organization"] == {
        "pinned": True,
        "archived": False,
        "folder_id": folder["id"],
    }
    assert store.data["sessions"][sid]["title"] == "贵州茅台 2026Q3 跟踪"

    # Partial update omits folder_id -> preserves existing folder_id
    res2 = history.update_organization(sid, archived=True)
    assert res2["organization"] == {
        "pinned": True,
        "archived": True,
        "folder_id": folder["id"],
    }

    # Unbind via folder_id=""
    res3 = history.update_organization(sid, folder_id="")
    assert res3["organization"]["folder_id"] is None

    # Re-bind then unbind via folder_id=None and clear_folder=True
    history.update_organization(sid, folder_id=folder["id"])
    res4 = history.update_organization(sid, folder_id=None)
    assert res4["organization"]["folder_id"] is None

    history.update_organization(sid, folder_id=folder["id"])
    res5 = history.update_organization(sid, clear_folder=True)
    assert res5["organization"]["folder_id"] is None

    # Transitional built-in session can also be pinned/archived safely
    bi_res = history.update_organization(s_builtin, pinned=True, folder_id=folder["id"])
    assert bi_res["organization"]["pinned"] is True
    assert bi_res["organization"]["folder_id"] == folder["id"]

    # Reload from disk
    reloaded = FinGPTHistoryStore(store.root, Store(tmp_path / "rwb"))
    assert reloaded.get_organization(sid) == {
        "pinned": True,
        "archived": True,
        "folder_id": None,
    }
    assert reloaded.get_organization(s_builtin) == {
        "pinned": True,
        "archived": False,
        "folder_id": folder["id"],
    }

    # Errors: missing session, blank title, unknown folder
    with pytest.raises(HarnessRuntimeError) as no_sess:
        history.update_organization("missing-sid", pinned=True)
    assert no_sess.value.status == 404

    with pytest.raises(HarnessRuntimeError) as bad_title:
        history.update_organization(sid, title="   ")
    assert bad_title.value.status == 422

    with pytest.raises(HarnessRuntimeError) as bad_folder:
        history.update_organization(sid, folder_id="fld_nonexistent")
    assert bad_folder.value.status == 404


# ---------------------------------------------------------------------------
# 2. FinGPTHistoryStore: full-text, ticker, source, attachment search & filters
# ---------------------------------------------------------------------------


def test_history_full_text_ticker_source_file_search_and_filters(tmp_path: Path) -> None:
    store = Store(tmp_path / "rwb")
    history = FinGPTHistoryStore(store.root, store)
    f_ai = history.create_folder("AI 算力")
    f_cons = history.create_folder("消费")

    now = time.time()
    s_nvda = _make_external_session(
        store,
        title="NVDA 数据中心毛利率拆解",
        mode="deep",
        status="idle",
        updated_at=now - 10,
        messages=[
            {"role": "user", "text": "分析 NVDA Blackwell 放量对毛利率的影响"},
            {
                "role": "assistant",
                "text": "预计 NVDA 下季度毛利率维持在 74.5% 附近，机柜良率爬坡是核心观察指标。",
            },
        ],
        sources=[
            {
                "id": "S1",
                "source_kind": "web",
                "title": "NVIDIA FY26 Earnings Call Transcript",
                "provider": "Web",
                "url": "https://investor.nvidia.com/fy26",
                "excerpt": "Blackwell rack shipments ramped across hyperscalers",
            }
        ],
    )
    ws_nvda = SessionWorkspace(s_nvda, store.directory(s_nvda))
    (ws_nvda.root / "uploads" / "NVDA_FY26_model.xlsx").write_bytes(b"fake-xlsx")

    s_moutai = _make_external_session(
        store,
        title="白酒渠道库存调研",
        mode="agent",
        status="running",
        updated_at=now - 20,
        messages=[
            {"role": "user", "text": "核对飞天批价与经销商回款进度"},
        ],
        sources=[
            {
                "id": "S1",
                "source_kind": "datahub",
                "title": "贵州茅台 600519.SH 季度财务摘要",
                "provider": "DataHub",
                "dataset_id": "equity.financials:600519.SH",
                "excerpt": "600519.SH 合同负债环比回升",
            }
        ],
    )
    ws_moutai = SessionWorkspace(s_moutai, store.directory(s_moutai))
    (ws_moutai.root / "references" / "moutai_channel_2026Q3.pdf").write_bytes(b"%PDF-1.4")
    (store.directory(s_moutai) / ".control" / "fingpt_inputs.json").write_text(
        json.dumps(
            {
                "references/moutai_channel_2026Q3.pdf": {
                    "path": "references/moutai_channel_2026Q3.pdf",
                    "name": "moutai_channel_2026Q3.pdf",
                    "title": "高端白酒渠道深度纪要",
                    "source_id": "kb-doc-moutai-01",
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    s_archived = _make_external_session(
        store,
        title="旧版宏观点评",
        mode="quick",
        status="idle",
        updated_at=now - 5,
        messages=[{"role": "assistant", "text": "去年降准对长端利率的阶段性影响"}],
    )

    # Non-FinGPT claw session must be excluded from FinGPT search
    _make_builtin_session(store, title="Claw 自动化任务", mode="claw")
    # Built-in FinGPT session should still be searchable
    s_builtin = _make_builtin_session(store, title="内建快速研究", mode="fingpt")

    history.update_organization(s_nvda, folder_id=f_ai["id"])
    history.update_organization(s_moutai, folder_id=f_cons["id"], pinned=True)
    history.update_organization(s_archived, archived=True)

    # Active default hides archived, ranks pinned first
    active = history.search_sessions(status="active")
    active_ids = [item["id"] for item in active["items"]]
    assert s_archived not in active_ids
    assert active_ids[0] == s_moutai
    assert s_nvda in active_ids
    assert s_builtin in active_ids
    assert len(active_ids) == 3

    # Archived filter
    archived = history.search_sessions(status="archived")
    assert [item["id"] for item in archived["items"]] == [s_archived]

    # Running filter
    running = history.search_sessions(status="running")
    assert [item["id"] for item in running["items"]] == [s_moutai]

    # Mode filter
    deep_only = history.search_sessions(status="all", mode="deep")
    assert [item["id"] for item in deep_only["items"]] == [s_nvda]

    # Folder filter + unfiled filter
    ai_only = history.search_sessions(status="all", folder_id=f_ai["id"])
    assert [item["id"] for item in ai_only["items"]] == [s_nvda]

    unfiled = history.search_sessions(status="active", folder_id="__unfiled__")
    assert [item["id"] for item in unfiled["items"]] == [s_builtin]

    # Multi-token full-text search across title + message
    hit_nvda = history.search_sessions("NVDA 74.5%", status="active")
    assert hit_nvda["total"] == 1
    assert hit_nvda["items"][0]["id"] == s_nvda
    assert "title" in hit_nvda["items"][0]["match_fields"]
    assert "message" in hit_nvda["items"][0]["match_fields"]
    assert "74.5%" in hit_nvda["items"][0]["snippet"]

    # Ticker / DataHub source search
    hit_ticker = history.search_sessions("600519.SH", status="active")
    assert hit_ticker["total"] == 1
    assert hit_ticker["items"][0]["id"] == s_moutai
    assert "source" in hit_ticker["items"][0]["match_fields"]
    assert "600519.SH" in hit_ticker["items"][0]["snippet"]

    # Attachment & reference filename search
    hit_upload = history.search_sessions("NVDA_FY26_model.xlsx", status="active")
    assert hit_upload["total"] == 1
    assert hit_upload["items"][0]["id"] == s_nvda
    assert hit_upload["items"][0]["match_fields"] == ["file"]
    assert "NVDA_FY26_model.xlsx" in hit_upload["items"][0]["snippet"]

    hit_ref = history.search_sessions("moutai_channel_2026Q3.pdf", status="active")
    assert hit_ref["total"] == 1
    assert hit_ref["items"][0]["id"] == s_moutai
    assert hit_ref["items"][0]["match_fields"] == ["file"]

    hit_ref_title = history.search_sessions("高端白酒渠道深度纪要", status="active")
    assert hit_ref_title["total"] == 1
    assert hit_ref_title["items"][0]["id"] == s_moutai
    assert hit_ref_title["items"][0]["match_fields"] == ["file"]

    # Built-in session family tag & limit/total check
    limited = history.search_sessions(status="all", limit=2)
    assert limited["total"] == 4
    assert len(limited["items"]) == 2
    all_hits = {item["id"]: item for item in history.search_sessions(status="all")["items"]}
    assert all_hits[s_builtin]["session_family"] == SESSION_FAMILY_BUILTIN
    assert all_hits[s_nvda]["session_family"] == SESSION_FAMILY_EXTERNAL

    # Invalid filters -> 422
    with pytest.raises(HarnessRuntimeError) as bad_status:
        history.search_sessions(status="bogus")
    assert bad_status.value.status == 422

    with pytest.raises(HarnessRuntimeError) as bad_mode:
        history.search_sessions(mode="turbo")
    assert bad_mode.value.status == 422


# ---------------------------------------------------------------------------
# 3. FinGPTLibraryPicker: Knowledge library search, permission & safe freeze
# ---------------------------------------------------------------------------


class _FakeWeKnoraClient:
    def __init__(
        self,
        *,
        bases: list[dict[str, Any]],
        docs: dict[str, dict[str, Any]],
        originals: dict[str, bytes],
        chunks: dict[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self._bases = bases
        self._docs = docs
        self._originals = originals
        self._chunks = chunks or {}
        self.mutated = False

    async def knowledge_bases(self) -> list[dict[str, Any]]:
        return list(self._bases)

    async def documents_in_base(self, kb_id: str) -> list[dict[str, Any]]:
        return [doc for doc in self._docs.values() if doc.get("kb_id") == kb_id]

    async def search(
        self, query: str, kb_ids: list[str], document_ids: list[str] | None = None, limit: int = 8
    ) -> list[dict[str, Any]]:
        q = query.lower()
        hits: list[dict[str, Any]] = []
        for doc_id, chunk_list in self._chunks.items():
            doc = self._docs.get(doc_id)
            if not doc or doc.get("kb_id") not in kb_ids:
                continue
            for ch in chunk_list:
                if q in str(ch.get("content") or "").lower():
                    hits.append(ch)
        return hits[:limit]

    async def document(self, identifier: str) -> dict[str, Any]:
        doc = self._docs.get(identifier)
        if doc is None:
            raise StoreError("文档不存在", "weknora_not_found", 404)
        return dict(doc)

    async def original(self, identifier: str) -> bytes:
        raw = self._originals.get(identifier)
        if raw is None:
            raise StoreError("原件不可用", "weknora_original_missing", 404)
        return raw

    async def chunks(self, identifier: str) -> list[dict[str, Any]]:
        return list(self._chunks.get(identifier) or [])


class _FakeKnowledgeService:
    def __init__(
        self,
        client: _FakeWeKnoraClient | None,
        *,
        binding: dict[str, Any] | None = None,
        sync: Any = None,
        auth_error: StoreError | None = None,
    ) -> None:
        self._client_obj = client
        self._binding = binding or {
            "origin": "http://127.0.0.1:8080",
            "user_id": "u-primary",
            "workspace_id": "1001",
        }
        self._auth_error = auth_error
        self.sync = sync
        self.store = SimpleNamespace(binding=lambda: self._binding if not auth_error else None)

    async def _authorized(self) -> tuple[_FakeWeKnoraClient, dict[str, Any]]:
        if self._auth_error is not None:
            raise self._auth_error
        if self._client_obj is None:
            raise StoreError("知识库未配置", "knowledge_backend_disabled", 409)
        return self._client_obj, dict(self._binding)

    async def _still_authorized(self, binding: dict[str, Any]) -> None:
        if self._auth_error is not None:
            raise self._auth_error
        if binding != self._binding:
            raise StoreError("授权变更", "knowledge_binding_changed", 409)


@pytest.mark.asyncio
async def test_library_picker_graceful_empty_when_unconfigured() -> None:
    picker_none = FinGPTLibraryPicker(None)
    assert await picker_none.search_knowledge("半导体") == {"items": []}
    assert picker_none.search_reports("半导体") == {"items": []}

    broken_knowledge = _FakeKnowledgeService(
        None, auth_error=StoreError("未绑定", "knowledge_binding_required", 401)
    )
    picker_unauth = FinGPTLibraryPicker(SimpleNamespace(knowledge=broken_knowledge))
    assert await picker_unauth.search_knowledge("anything") == {"items": []}
    assert picker_unauth.search_reports("anything") == {"items": []}


@pytest.mark.asyncio
async def test_knowledge_search_permission_freeze_and_traversal_guard(tmp_path: Path) -> None:
    raw_doc = b"# AI Server Supply Chain\n\nHBM3E capacity remains tight in 2026.\n"
    raw_sha = hashlib.sha256(raw_doc).hexdigest()
    raw_md5 = hashlib.md5(raw_doc).hexdigest()

    client = _FakeWeKnoraClient(
        bases=[{"id": "kb-allowed", "name": "半导体深度库"}],
        docs={
            "doc-1": {
                "id": "doc-1",
                "kb_id": "kb-allowed",
                "title": "AI 服务器产业链纪要",
                "file_type": "md",
                "file_hash": raw_md5,
                "parse_status": "completed",
                "enable_status": "enabled",
                "raw": {
                    "file_name": "../../evil/../../HBM3E_2026.md",
                    "updated_at": "2026-12-20T09:00:00Z",
                },
            },
            "doc-forbidden": {
                "id": "doc-forbidden",
                "kb_id": "kb-other-tenant",
                "title": "其他租户机密文档",
                "file_type": "md",
                "file_hash": raw_md5,
                "parse_status": "completed",
                "enable_status": "enabled",
                "raw": {"file_name": "secret.md"},
            },
        },
        originals={
            "doc-1": raw_doc,
            "doc-forbidden": b"TOP SECRET",
        },
        chunks={
            "doc-1": [
                {
                    "chunk_id": "c1",
                    "document_id": "doc-1",
                    "kb_id": "kb-allowed",
                    "content": "HBM3E capacity remains tight in 2026 across hyperscalers.",
                }
            ]
        },
    )
    knowledge = _FakeKnowledgeService(client)
    picker = FinGPTLibraryPicker(SimpleNamespace(knowledge=knowledge))

    # Search only returns authorized KB documents (never leaks kb-other-tenant)
    res = await picker.search_knowledge("HBM3E")
    assert len(res["items"]) == 1
    item = res["items"][0]
    assert item["source_type"] == "knowledge"
    assert item["source_id"] == "doc-1"
    assert item["kb_name"] == "半导体深度库"
    assert item["format"] == "md"
    assert item["available"] is True
    assert "HBM3E" in item["excerpt"]

    # Freeze authorized doc -> sanitizes traversal filename, freezes sha256/version
    ws = SessionWorkspace("sess-k1", tmp_path / "session-k1")
    frozen = await picker.freeze_reference_to_workspace(
        ws,
        source_type="knowledge",
        source_id="doc-1",
        version=item["version"],
    )
    assert frozen["category"] == "references"
    assert frozen["path"] == "references/HBM3E_2026.md"
    assert frozen["name"] == "HBM3E_2026.md"
    assert frozen["source_type"] == "knowledge"
    assert frozen["source_id"] == "doc-1"
    assert frozen["sha256"] == raw_sha
    assert frozen["size_bytes"] == len(raw_doc)
    assert frozen["included_in_turn"] is True
    assert frozen["added_at"] > 0

    copied = ws.resolve_safe_path(frozen["path"])
    assert copied.read_bytes() == raw_doc
    assert copied.parent == ws.root / "references"

    # Re-freezing with different content under the same filename avoids clobbering
    raw_doc_v2 = b"# AI Server Supply Chain v2\n\nUpdated HBM4 timeline.\n"
    client._originals["doc-1"] = raw_doc_v2
    frozen_v2 = await picker.freeze_reference_to_workspace(
        ws,
        source_type="knowledge",
        source_id="doc-1",
    )
    assert frozen_v2["path"] != frozen["path"]
    assert frozen_v2["sha256"] == hashlib.sha256(raw_doc_v2).hexdigest()
    assert copied.read_bytes() == raw_doc  # prior snapshot intact!

    # Permission check: document outside authorized KB -> 403
    with pytest.raises(HarnessRuntimeError) as forbidden_exc:
        await picker.freeze_reference_to_workspace(
            ws,
            source_type="knowledge",
            source_id="doc-forbidden",
        )
    assert forbidden_exc.value.status == 403
    assert forbidden_exc.value.code == "knowledge_access_denied"

    # Missing document -> 404
    with pytest.raises(HarnessRuntimeError) as missing_exc:
        await picker.freeze_reference_to_workspace(
            ws,
            source_type="knowledge",
            source_id="doc-missing",
        )
    assert missing_exc.value.status == 404

    # Path traversal in source_id -> 422
    with pytest.raises(HarnessRuntimeError) as bad_id:
        await picker.freeze_reference_to_workspace(
            ws,
            source_type="knowledge",
            source_id="../etc/passwd",
        )
    assert bad_id.value.status == 422


@pytest.mark.asyncio
async def test_knowledge_local_sync_snapshot_freeze_respects_binding(tmp_path: Path) -> None:
    account_root = tmp_path / "account"
    account_root.mkdir(mode=0o700)
    sync_store = SyncStore(account_root)
    binding = {
        "origin": "http://127.0.0.1:8080",
        "user_id": "u-local",
        "workspace_id": "2001",
    }
    sync_store.save_config({**binding, "knowledge_base_id": "kb-sync", "enabled": True})
    raw = b"Local synced macro note about PBOC liquidity."
    sha = hashlib.sha256(raw).hexdigest()
    md5 = hashlib.md5(raw).hexdigest()
    sync_store.observe(
        {"macro/pboc_note.md": {"sha256": sha, "md5": md5, "size": len(raw)}},
        present={"macro/pboc_note.md"},
    )
    row = sync_store.rows(path="macro/pboc_note.md")[0]
    sync_store.stage(row, raw)
    sync_store.pin_snapshot(sha, raw)
    sync_store.update(row, state="published", document_id="sync-doc-1", promote=True)

    sync_wrapper = SimpleNamespace(
        store=sync_store,
        matches_binding=lambda b: all(
            (sync_store.config() or {}).get(k) == b.get(k)
            for k in ("origin", "user_id", "workspace_id")
        ),
        current_documents=lambda: [
            {**r, "kb_id": "kb-sync"} for r in sync_store.rows(current=True)
        ],
        history=lambda path=None: sync_store.rows(path=path),
    )

    # Remote offline, but binding matches local sync store -> searchable & freezable
    knowledge = _FakeKnowledgeService(
        None,
        binding=binding,
        sync=sync_wrapper,
        auth_error=None,
    )
    picker = FinGPTLibraryPicker(SimpleNamespace(knowledge=knowledge))
    found = await picker.search_knowledge("pboc")
    assert len(found["items"]) == 1
    assert found["items"][0]["source_id"] == "sync-doc-1"
    assert found["items"][0]["available"] is True

    ws = SessionWorkspace("sess-sync", tmp_path / "sess-sync")
    frozen = await picker.freeze_reference_to_workspace(
        ws, source_type="knowledge", source_id="sync-doc-1"
    )
    assert frozen["sha256"] == sha
    assert ws.resolve_safe_path(frozen["path"]).read_bytes() == raw

    # Mismatched binding -> fail-closed 403!
    wrong_knowledge = _FakeKnowledgeService(
        None,
        binding={"origin": "http://127.0.0.1:8080", "user_id": "u-other", "workspace_id": "9999"},
        sync=sync_wrapper,
    )
    wrong_picker = FinGPTLibraryPicker(SimpleNamespace(knowledge=wrong_knowledge))
    assert await wrong_picker.search_knowledge("pboc") == {"items": []}
    with pytest.raises(HarnessRuntimeError) as denied:
        await wrong_picker.freeze_reference_to_workspace(
            ws, source_type="knowledge", source_id="sync-doc-1"
        )
    assert denied.value.status == 403


# ---------------------------------------------------------------------------
# 4. FinGPTLibraryPicker: Report library search, ACL & zero-mutation freeze
# ---------------------------------------------------------------------------


def _build_report_fixture(tmp_path: Path) -> tuple[Any, str, str, Path]:
    catalog = ReportWorkflowService(tmp_path)
    now = time.time()
    wf_id = "wf-etf-weekly"
    run_id = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    with catalog._exclusive():
        catalog.data["workflows"][wf_id] = {
            "id": wf_id,
            "name": "ETF 资金流向周报",
            "created_at": now,
            "updated_at": now,
        }
        catalog.data["runs"][run_id] = {
            "id": run_id,
            "workflow_id": wf_id,
            "period_label": "2026W50",
            "status": "completed",
            "finalization_status": "finalized",
            "created_at": now,
            "updated_at": now,
            "artifacts": [{"name": "ETF_2026W50.md", "kind": "markdown"}],
        }
        catalog._save()

    out_dir = catalog.root / "runs" / run_id / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    assert catalog.run_path(run_id) == out_dir.parent
    report_file = out_dir / "ETF_2026W50.md"
    report_bytes = (
        "# ETF 资金流向周报 (2026W50)\n\n"
        "预计未来两周沪深300 ETF (510300.SH) 净流入高于此前四周均值。\n"
    ).encode()
    report_file.write_bytes(report_bytes)

    manager = SimpleNamespace(catalog=catalog)
    research = SimpleNamespace(report_workflows=manager)

    # Set personal space owned by alice so ACL can be tested
    acl_store = collaboration_acl._load_store(manager)
    acl_store["policies"][wf_id] = {
        "workflow_id": wf_id,
        "space_type": "personal",
        "owner_id": "alice",
        "admin_personal_access": "explicit_only",
        "default_member_actions": ["read"],
        "members": [],
        "updated_at": now,
    }
    collaboration_acl._save_store(manager, acl_store)

    # Ingest into report-knowledge store using existing knowledge_views helper
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(research=research)))
    knowledge_views.ingest_run_to_knowledge(
        run_id,
        knowledge_views.IngestRunRequest(
            filename="ETF_2026W50.md",
            author="alice",
            symbols=["510300.SH"],
            sector="指数策略",
            tags=["ETF", "资金流"],
        ),
        req,
    )
    return research, wf_id, run_id, report_file


@pytest.mark.asyncio
async def test_report_library_search_acl_and_zero_mutation_freeze(tmp_path: Path) -> None:
    research, wf_id, run_id, report_file = _build_report_fixture(tmp_path)
    picker = FinGPTLibraryPicker(research)

    source_before_bytes = report_file.read_bytes()
    source_before_sha = hashlib.sha256(source_before_bytes).hexdigest()
    source_before_mtime = report_file.stat().st_mtime_ns
    kb_store_path = (
        Path(research.report_workflows.catalog.root).parent / "report-knowledge" / "store.json"
    )
    kb_store_before = kb_store_path.read_bytes()

    # Default (no principal / single-user primary) searches via knowledge_views::search_report_library
    found = picker.search_reports("510300.SH")
    assert len(found["items"]) == 1
    item = found["items"][0]
    assert item["source_type"] == "report"
    assert item["source_id"] == run_id
    assert item["workflow_id"] == wf_id
    assert item["period_label"] == "2026W50"
    assert item["format"] == "md"
    assert item["available"] is True
    assert item["version"] == source_before_sha[:12]

    # Unauthorized principal ("bob") cannot see or freeze alice's personal report
    bob_req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(research=research)),
        state=SimpleNamespace(user={"id": "bob", "role": "viewer", "groups": []}),
    )
    assert picker.search_reports("510300.SH", request=bob_req) == {"items": []}

    ws = SessionWorkspace("sess-rpt", tmp_path / "sess-rpt")
    with pytest.raises(HarnessRuntimeError) as denied_exc:
        await picker.freeze_reference_to_workspace(
            ws,
            source_type="report",
            source_id=run_id,
            request=bob_req,
        )
    assert denied_exc.value.status == 403
    assert denied_exc.value.code == "report_access_denied"

    # Authorized owner ("alice") freezes read-only copy into workspace/references/
    alice_req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(research=research)),
        state=SimpleNamespace(user={"id": "alice", "role": "member", "groups": []}),
    )
    frozen = await picker.freeze_reference_to_workspace(
        ws,
        source_type="report",
        source_id=run_id,
        request=alice_req,
    )
    assert frozen["category"] == "references"
    assert frozen["path"] == "references/ETF_2026W50.md"
    assert frozen["source_type"] == "report"
    assert frozen["source_id"] == run_id
    assert frozen["version"] == source_before_sha[:12]
    assert frozen["sha256"] == source_before_sha
    assert frozen["size_bytes"] == len(source_before_bytes)
    assert frozen["included_in_turn"] is True

    copied = ws.resolve_safe_path(frozen["path"])
    assert copied.read_bytes() == source_before_bytes

    # Mutating workspace copy NEVER affects source report library
    copied.write_text("session-local edit", encoding="utf-8")
    assert report_file.read_bytes() == source_before_bytes
    assert report_file.stat().st_mtime_ns == source_before_mtime
    assert kb_store_path.read_bytes() == kb_store_before


@pytest.mark.asyncio
async def test_report_freeze_synthesizes_markdown_from_kb_sections_when_file_absent(
    tmp_path: Path,
) -> None:
    research, _wf_id, run_id, report_file = _build_report_fixture(tmp_path)
    # Remove physical artifact file while keeping ingested report-knowledge record
    report_file.unlink()

    picker = FinGPTLibraryPicker(research)
    ws = SessionWorkspace("sess-kb-fallback", tmp_path / "sess-kb-fallback")
    frozen = await picker.freeze_reference_to_workspace(
        ws,
        source_type="report",
        source_id=run_id,
    )
    assert frozen["path"].startswith("references/")
    assert frozen["path"].endswith(".md")
    text = ws.resolve_safe_path(frozen["path"]).read_text(encoding="utf-8")
    assert "ETF 资金流向周报" in text
    assert "510300.SH" in text
    assert frozen["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
