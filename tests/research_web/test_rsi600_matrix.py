"""Tests for Track B4: 600-Question RSI Traceability Matrix & Honest Runtime Self-Audit."""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_matrix import (
    PILLAR_BY_ID,
    PILLARS,
    load_rsi600_catalog,
    map_question_to_pillar,
    query_rsi600_questions,
    resolve_rsi_doc_path,
    router,
    run_live_rsi600_audit,
)
from app.research_web.store import Store, StoreError

MATRIX_API = "/api/research/rsi-matrix"


def _build_client(
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(store=store)
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
            headers={"Cache-Control": "private, no-store"},
        )

    return TestClient(app)


def _create_sqlite_with_owner_rows(
    db_path: Path,
    *,
    alice_rows: int,
    bob_rows: int,
    unscoped_rows: int = 0,
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE records (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, note TEXT)"
        )
        for idx in range(alice_rows):
            conn.execute(
                "INSERT INTO records (owner, note) VALUES (?, ?)",
                ("alice", f"alice-note-{idx}"),
            )
        for idx in range(bob_rows):
            conn.execute(
                "INSERT INTO records (owner, note) VALUES (?, ?)",
                ("bob", f"bob-note-{idx}"),
            )
        if unscoped_rows > 0:
            conn.execute("CREATE TABLE global_meta (id INTEGER PRIMARY KEY, val TEXT)")
            for idx in range(unscoped_rows):
                conn.execute("INSERT INTO global_meta (val) VALUES (?)", (f"meta-{idx}",))
        conn.commit()
    finally:
        conn.close()


def test_catalog_loads_exact_600_questions_from_live_doc_or_fallback() -> None:
    doc_path = resolve_rsi_doc_path()
    result = load_rsi600_catalog(doc_path=doc_path)

    if doc_path.is_file():
        assert result.parsed_from_doc is True
        assert result.source_mode == "markdown_doc"
    else:
        assert result.parsed_from_doc is False
        assert result.source_mode == "embedded_fallback"

    assert len(result.entries) == 600

    numbers = [entry.number for entry in result.entries]
    qids = [entry.qid for entry in result.entries]
    assert numbers == list(range(1, 601))
    assert qids == [f"Q{n}" for n in range(1, 601)]

    seen_pillars = {entry.pillar_id for entry in result.entries}
    assert seen_pillars == set(PILLAR_BY_ID.keys())
    assert len(PILLARS) == 8

    for entry in result.entries:
        assert entry.topic
        assert entry.choice
        assert entry.requirement
        assert entry.pillar_title
        assert entry.backend_module.startswith("app.research_web.")
        assert entry.api_prefix.startswith("/api/research/")
        assert entry.ui_view

    by_num = {entry.number: entry for entry in result.entries}
    if doc_path.is_file():
        assert by_num[1].topic == "研究范围"
    assert by_num[48].boundary_category == "no_live_broker_execution"
    assert by_num[590].boundary_category == "no_live_broker_execution"
    assert by_num[594].boundary_category == "natural_time_accumulation"
    assert by_num[600].backend_module == "app.research_web.rsi_matrix"
    assert by_num[600].api_prefix == "/api/research/rsi-matrix"


def test_catalog_parses_synthetic_600_row_markdown_fixture(tmp_path: Path) -> None:
    lines = [
        "# Synthetic RSI 600 Plan",
        "",
        "## 1. 已确认的六百项决定",
        "",
        "| 问题 | 用户选择 | 需求含义 |",
        "|---|---|---|",
    ]
    for n in range(1, 601):
        lines.append(f"| Q{n} 决策主题{n} | C | 第 {n} 项需求规范与验收约束。 |")
    lines.extend(
        [
            "",
            "## 2. 章节复盘（不应覆盖第一节）",
            "",
            "| Q124 重复表 | **X** | 不应覆盖第一节的 Q124。 |",
        ]
    )
    fixture_doc = tmp_path / "synthetic-rwb-rsi.md"
    fixture_doc.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = load_rsi600_catalog(doc_path=fixture_doc)
    assert result.parsed_from_doc is True
    assert result.source_mode == "markdown_doc"
    assert len(result.entries) == 600
    assert [e.qid for e in result.entries] == [f"Q{n}" for n in range(1, 601)]
    assert {e.pillar_id for e in result.entries} == set(PILLAR_BY_ID.keys())

    by_num = {e.number: e for e in result.entries}
    assert by_num[1].topic == "决策主题1"
    assert by_num[124].topic == "决策主题124"
    assert by_num[124].choice == "C"
    assert by_num[48].boundary_category == "no_live_broker_execution"
    assert by_num[590].boundary_category == "no_live_broker_execution"
    assert by_num[594].boundary_category == "natural_time_accumulation"
    assert by_num[600].backend_module == "app.research_web.rsi_matrix"
    assert by_num[600].ui_view == "Rsi600MatrixPanel"


def test_catalog_graceful_embedded_fallback_when_doc_missing_or_incomplete(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "does-not-exist-2026-12-28-rwb-rsi.md"
    result = load_rsi600_catalog(doc_path=missing)
    assert result.parsed_from_doc is False
    assert result.source_mode == "embedded_fallback"
    assert result.doc_path is None
    assert len(result.entries) == 600
    assert [e.number for e in result.entries] == list(range(1, 601))
    assert {e.pillar_id for e in result.entries} == set(PILLAR_BY_ID.keys())

    by_num = {e.number: e for e in result.entries}
    assert by_num[48].boundary_note and "实盘" in by_num[48].boundary_note
    assert by_num[590].boundary_note and "实盘" in by_num[590].boundary_note
    assert by_num[594].boundary_note and "自然时间" in by_num[594].boundary_note

    truncated = tmp_path / "truncated.md"
    truncated.write_text(
        "## 1. 已确认的六百项决定\n| Q1 研究范围 | C | 仅一条 |\n", encoding="utf-8"
    )
    fallback_truncated = load_rsi600_catalog(doc_path=truncated)
    assert fallback_truncated.parsed_from_doc is False
    assert len(fallback_truncated.entries) == 600


def test_map_question_to_pillar_rejects_out_of_range() -> None:
    for bad in (0, -1, 601, True, False):
        with pytest.raises(ValueError):
            map_question_to_pillar(bad)  # type: ignore[arg-type]


def test_live_audit_strict_tenant_db_isolation_and_readonly(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    store_root = Path(store.root)
    store_root.mkdir(parents=True, exist_ok=True)

    _create_sqlite_with_owner_rows(
        store_root / "rsi_forecast_ledger.sqlite3",
        alice_rows=3,
        bob_rows=7,
        unscoped_rows=11,
    )
    _create_sqlite_with_owner_rows(
        store_root / "rsi_autopilot.sqlite3",
        alice_rows=2,
        bob_rows=5,
        unscoped_rows=4,
    )

    alice_audit = run_live_rsi600_audit(store, owner="alice")
    bob_audit = run_live_rsi600_audit(store, owner="bob")

    assert alice_audit["total_questions"] == 600
    assert sum(alice_audit["status_counts"].values()) == 600
    assert alice_audit["owner"] == "alice"
    assert alice_audit["owner_total_records"] == 5

    assert bob_audit["owner"] == "bob"
    assert bob_audit["owner_total_records"] == 12

    p1_alice = next(
        p for p in alice_audit["pillar_breakdown"] if p["pillar_id"] == "pillar_1_m1_m7_core"
    )
    assert p1_alice["owner_record_count"] == 3
    fc_probe = next(
        d for d in p1_alice["db_probes"] if d["db_filename"] == "rsi_forecast_ledger.sqlite3"
    )
    assert fc_probe["exists"] is True
    assert fc_probe["owner_row_count"] == 3
    assert fc_probe["owner_scoped_tables"] == 1
    assert fc_probe["unscoped_tables_skipped"] == 1

    # Read-only audit must NEVER create absent SQLite files on disk.
    assert not (store_root / "rsi_today_command.sqlite3").exists()
    assert not (store_root / "rsi_portfolio_center.sqlite3").exists()


def test_live_audit_honestly_flags_missing_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    real_find_spec = importlib.util.find_spec

    def _patched_find_spec(name: str, package: str | None = None):
        if name == "app.research_web.rsi_portfolio":
            return None
        if name == "app.research_web.research_rsi":
            return real_find_spec(name, package)
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", _patched_find_spec)

    audit = run_live_rsi600_audit(store, owner="alice")
    p1 = next(p for p in audit["pillar_breakdown"] if p["pillar_id"] == "pillar_1_m1_m7_core")
    p7 = next(
        p for p in audit["pillar_breakdown"] if p["pillar_id"] == "pillar_7_portfolio_decision"
    )
    assert p1["module_present"] is True
    assert p1["status"] == "implemented_verified"

    assert p7["module_present"] is False
    assert p7["status"] == "missing_module"
    assert p7["missing_module_count"] == p7["question_count"]
    assert p7["implemented_verified_count"] == 0
    assert p7["boundary_guarded_count"] == 0

    q_res = query_rsi600_questions(
        store, owner="alice", pillar="pillar_7_portfolio_decision", limit=600
    )
    assert q_res["filtered_total"] == p7["question_count"]
    assert all(item["status"] == "missing_module" for item in q_res["items"])
    assert all(item["module_present"] is False for item in q_res["items"])


def test_matrix_routes_enforce_auth_cache_control_and_pagination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    for path in (f"{MATRIX_API}/audit", f"{MATRIX_API}/questions"):
        res = anon.get(path)
        assert res.status_code == 403, f"{path} returned {res.status_code}: {res.text}"
        assert res.headers.get("cache-control") == "private, no-store"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    audit_res = alice.get(f"{MATRIX_API}/audit")
    assert audit_res.status_code == 200
    assert audit_res.headers.get("cache-control") == "private, no-store"
    audit_body = audit_res.json()
    assert audit_body["total_questions"] == 600
    assert audit_body["pillars_total"] == 8
    assert len(audit_body["pillar_breakdown"]) == 8
    assert len(audit_body["honest_boundaries"]) >= 3

    page1 = alice.get(f"{MATRIX_API}/questions?limit=25&offset=0")
    assert page1.status_code == 200
    assert page1.headers.get("cache-control") == "private, no-store"
    body1 = page1.json()
    assert body1["total_questions"] == 600
    assert body1["filtered_total"] == 600
    assert len(body1["items"]) == 25
    assert body1["items"][0]["qid"] == "Q1"
    assert body1["items"][-1]["qid"] == "Q25"

    page2 = alice.get(f"{MATRIX_API}/questions?limit=25&offset=25")
    assert page2.status_code == 200
    body2 = page2.json()
    assert body2["items"][0]["qid"] == "Q26"
    assert not ({i["qid"] for i in body1["items"]} & {i["qid"] for i in body2["items"]})

    search_q590 = alice.get(f"{MATRIX_API}/questions?q=Q590")
    assert search_q590.status_code == 200
    q590_items = search_q590.json()["items"]
    assert any(item["qid"] == "Q590" for item in q590_items)

    pillar_res = alice.get(f"{MATRIX_API}/questions?pillar=pillar_1_m1_m7_core&limit=200")
    assert pillar_res.status_code == 200
    assert pillar_res.json()["filtered_total"] > 0
    assert all(i["pillar_id"] == "pillar_1_m1_m7_core" for i in pillar_res.json()["items"])

    bad_pillar = alice.get(f"{MATRIX_API}/questions?pillar=nonexistent_pillar")
    assert bad_pillar.status_code == 400

    bad_status = alice.get(f"{MATRIX_API}/questions?status=invalid_status")
    assert bad_status.status_code == 422

    bad_limit = alice.get(f"{MATRIX_API}/questions?limit=999")
    assert bad_limit.status_code == 422
