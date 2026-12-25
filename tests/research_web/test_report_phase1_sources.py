"""Offline unit tests for Reports Phase 1 cross-module research sources aggregation."""

from __future__ import annotations

import ast
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import pit_lake
from app.research_web import report_workflow_routes as routes
from app.research_web.logic.storage import LogicStore
from app.research_web.report_workflows import editor as editor_mod
from app.research_web.report_workflows import research_sources as sources_mod
from app.research_web.report_workflows.manager import ReportWorkflowManager
from app.research_web.report_workflows.models import WorkflowError
from app.research_web.store import Store, StoreError
from app.research_web.strategy_validation.storage import StrategyStore


class _FakeDossiers:
    def __init__(self, items: list[dict]):
        self._items = items

    def list(self, *, include_archived: bool = False, limit: int = 40):
        return {"items": self._items[:limit]}

    def get(self, did: str):
        for item in self._items:
            if item["id"] == did:
                return item
        return None


class _FakeAssetWorkspace:
    def __init__(self, items: list[dict]):
        self._items = items

    def list_observations(self):
        return list(self._items)


class _FakeFrameworks:
    def __init__(self, items: list[dict]):
        self._items = items

    def catalog(self):
        return {"items": list(self._items)}


class _FakeMarket:
    def __init__(self, overview_payload: dict, analysis_payload: dict | None = None):
        self._overview = overview_payload
        self._analysis = analysis_payload or {}

    def overview(self):
        return self._overview

    def analysis(self, horizon: str = "swing"):
        return self._analysis


class _FakeKnowledgeStore:
    def __init__(self, evidence_records: list[dict]):
        self._records = evidence_records

    def records(self, kind: str):
        if kind == "evidence":
            yield from self._records


class _FakeSnapshots:
    def __init__(self, data: dict[str, dict[str, dict[str, str]]]):
        # data[namespace][dataset_id][filename] = text
        self._data = data

    def ids(self, namespace: str):
        return list(self._data.get(namespace, {}).keys())

    def read(self, namespace: str, did: str, filename: str):
        return self._data[namespace][did][filename]


def _seed_pit_lake(root: Path) -> Path:
    db_path = root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript("""
            CREATE TABLE market_regime_daily (
                trade_date TEXT PRIMARY KEY,
                regime_label TEXT,
                trend_score REAL,
                breadth_score REAL,
                bubble_temp_score REAL,
                sentiment_phase TEXT
            );
            CREATE TABLE macro_allocation_signals (
                trade_date TEXT PRIMARY KEY,
                regime_label TEXT,
                equity_weight REAL,
                bond_weight REAL,
                gold_weight REAL,
                cash_weight REAL,
                signals_json TEXT
            );
            CREATE TABLE index_daily_bars (
                symbol TEXT,
                name TEXT,
                kind TEXT,
                trade_date TEXT,
                close REAL
            );
            CREATE TABLE rotation_signals_daily (
                trade_date TEXT,
                target_code TEXT,
                odds_score REAL,
                trend_score REAL,
                crowding_score REAL,
                composite_score REAL
            );
            CREATE TABLE dim_assets (
                symbol TEXT,
                name TEXT,
                asset_type TEXT
            );
            CREATE TABLE trade_decision_journal (
                entry_id TEXT PRIMARY KEY,
                symbol TEXT,
                action TEXT,
                trade_date TEXT,
                framework_id TEXT,
                stop_loss_price REAL,
                snapshot_7d_json TEXT,
                notes TEXT,
                created_at TEXT
            );
            """)
        conn.execute("""
            INSERT INTO market_regime_daily
            VALUES ('2026-12-23', 'rebound_rotation', 68.5, 62.0, 41.2, '温热修复')
            """)
        conn.execute("""
            INSERT INTO macro_allocation_signals
            VALUES ('2026-12-23', 'rebound_rotation', 0.65, 0.20, 0.10, 0.05, '{}')
            """)
        # Seed 6 SW1 industries with 22 trading days so 5d & 20d returns compute cleanly
        sw_specs = [
            ("801080.SI", "电子", 100.0, 118.0),
            ("801770.SI", "通信", 100.0, 112.0),
            ("801750.SI", "计算机", 100.0, 108.0),
            ("801150.SI", "医药生物", 100.0, 101.0),
            ("801120.SI", "食品饮料", 100.0, 96.0),
            ("801180.SI", "房地产", 100.0, 91.0),
        ]
        for sym, name, start_px, end_px in sw_specs:
            for day in range(22):
                dt = f"2026-12-{day + 1:02d}"
                close = start_px + (end_px - start_px) * (day / 21.0)
                conn.execute(
                    "INSERT INTO index_daily_bars VALUES (?, ?, 'sw1', ?, ?)",
                    (sym, name, dt, round(close, 2)),
                )
        conn.execute(
            "INSERT INTO rotation_signals_daily VALUES ('2026-12-22', '801080.SI', 78.0, 82.0, 45.0, 80.5)"
        )

        conn.executemany(
            "INSERT INTO dim_assets VALUES (?, ?, 'stock')",
            [
                ("600519.SH", "贵州茅台"),
                ("300750.SZ", "宁德时代"),
                ("000001.SZ", "平安银行"),
            ],
        )
        # Sensitive financial numbers & private notes in snapshot_7d_json / stop_loss_price / notes
        open_snap_1 = json.dumps(
            {
                "status": "OPEN",
                "position_size_pct": 18.5,
                "account_balance": 9876543.21,
                "position_amount_cny": 1827160.49,
                "fill_price": 1520.50,
            }
        )
        open_snap_2 = json.dumps(
            {
                "status": "OPEN",
                "position_size_pct": 12.0,
                "market_value": 1185185.18,
            }
        )
        closed_snap = json.dumps({"status": "CLOSED", "realized_pnl": 55000.0})
        conn.executemany(
            "INSERT INTO trade_decision_journal VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "j-open-1",
                    "600519.SH",
                    "buy",
                    "2026-12-20",
                    "fw-core",
                    1488.88,
                    open_snap_1,
                    "SECRET_NOTE_PRIVATE_AMOUNT_1827160",
                    "2026-12-20T09:30:00Z",
                ),
                (
                    "j-open-2",
                    "300750.SZ",
                    "watch",
                    "2026-12-21",
                    "fw-growth",
                    210.25,
                    open_snap_2,
                    "PRIVATE_BROKER_NOTE",
                    "2026-12-21T10:00:00Z",
                ),
                (
                    "j-closed-1",
                    "000001.SZ",
                    "buy",
                    "2026-12-10",
                    "fw-value",
                    10.50,
                    closed_snap,
                    "CLOSED_POSITION",
                    "2026-12-10T10:00:00Z",
                ),
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


@pytest.fixture
def phase1_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "xlwings", None)
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)

    store = Store(tmp_path / "account_a")

    # 1. Seed FinGPT session + output artifact + secret text + soft-deleted session + note
    sess = store.create("fingpt", "AI 算力链深度研判")
    sid = sess["id"]
    sess["status"] = "completed"
    sess["research_mode"] = "deep"
    sess["final_conclusion"] = (
        "光模块 1.6T 需求加速释放，token=super_secret_token_999 与 sk-abcdef1234567890abcd 不应泄露。"
    )
    out_md = store.directory(sid) / "outputs" / "算力测算.md"
    out_md.write_text(
        "# 测算结论\n\n头部厂商资本开支维持高增。\nBearer eyJhbGciOiJIUzI1NiJ9.secretpayload\n",
        encoding="utf-8",
    )
    out_png = store.directory(sid) / "outputs" / "capex_chart.png"
    out_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    store.files(sid)  # register output file ids

    deleted_sess = store.create("fingpt", "已删除的敏感会话")
    deleted_sess["deleted_at"] = time.time()

    data_only_sess = store.create("fingpt", "内部数据通道会话")
    data_only_sess["data_only"] = True

    store.data["asset_notes"]["note-1"] = {
        "id": "note-1",
        "asset": "300308.SZ",
        "scope": "security",
        "text": "中际旭创订单能见度高，api_key=MY_PRIVATE_KEY_123 需脱敏。",
        "updated_at": time.time(),
    }
    store.save()

    # 2. Seed Logic OS active theme, archived theme, active entity, archived entity + claim
    logic_storage = LogicStore(store.root / "logic")
    logic_storage.create_theme(
        {
            "slug": "ai-infra-cycle",
            "name": "AI 算力基础设施周期",
            "domain": "tech",
            "question": "海外云厂资本开支能否延续至 2027 年？",
            "beta_stage": "expansion",
            "beta_note": "北美四大云厂指引连续上修",
            "pricing_power_stage": "strong",
            "valuation_anchor": "PE 25-35x",
            "forbidden_anchor": "PS 盲目扩张",
            "sw1_industries": ["通信", "电子"],
        }
    )
    logic_storage.create_theme(
        {
            "slug": "archived-old-theme",
            "name": "已归档旧主线",
            "domain": "macro",
            "question": "旧问题",
        }
    )
    logic_storage.update_theme("archived-old-theme", {"archived": True})
    ent = logic_storage.create_entity(
        {
            "symbol": "300308.SZ",
            "name": "中际旭创",
            "primary_theme_slug": "ai-infra-cycle",
            "lifecycle_stage": "tracking",
            "verdict_tier": "A",
            "red_team_questions": [{"question": "若 1.6T 良率爬坡低于预期会如何影响毛利率？"}],
        }
    )
    logic_storage.create_claim(
        {
            "target_kind": "theme",
            "target_id": "ai-infra-cycle",
            "claim_kind": "falsifier",
            "title": "北美云厂 CapEx 增速回落至 10% 以下",
            "body": "若连续两季指引下调则触发主线降级",
            "verify_metric": "CSP CapEx YoY",
            "status": "open",
        }
    )

    # 3. Seed Market cached snapshot (no network I/O)
    market_overview = {
        "market_state": {
            "state": "closed",
            "trade_date": "2026-12-23",
            "quote_trade_date": "2026-12-23",
        },
        "sections": {
            "quotes": {
                "status": "ready",
                "stale": False,
                "row_count": 5000,
                "retrieved_at": "2026-12-23T07:10:00Z",
                "summary": {
                    "up_count": 3420,
                    "down_count": 1480,
                    "total_amount": 1.42e12,
                },
            },
            "indices": {
                "status": "ready",
                "stale": False,
                "row_count": 2,
                "retrieved_at": "2026-12-23T07:10:00Z",
                "rows": [
                    {"symbol": "000300.SH", "name": "沪深300", "close": 4125.5, "change_pct": 1.15},
                    {
                        "symbol": "399006.SZ",
                        "name": "创业板指",
                        "close": 2380.2,
                        "change_pct": 1.85,
                    },
                ],
            },
            "indices:global-v1": {
                "status": "ready",
                "stale": False,
                "row_count": 2,
                "retrieved_at": "2026-12-23T07:10:00Z",
                "rows": [
                    {"symbol": "NDX", "name": "纳斯达克100", "change_pct": 0.92},
                    {"symbol": "XAU", "name": "现货黄金", "change_pct": 0.45},
                ],
            },
            "industry": {
                "status": "ready",
                "stale": False,
                "row_count": 2,
                "retrieved_at": "2026-12-23T07:10:00Z",
                "rows": [
                    {"name": "通信", "change_pct": 3.2},
                    {"name": "电子", "change_pct": 2.4},
                ],
            },
        },
    }
    market_analysis = {
        "axes": {
            "breadth": {"score": 69.8, "status": "ok"},
            "sentiment": {"score": 64.0, "status": "ok"},
        }
    }

    # 4. Seed Intel: Knowledge originals + news cache + DataHub discovery insights + calendar events
    knowledge_sha = hashlib.sha256(b"knowledge-original-doc").hexdigest()
    knowledge_store = _FakeKnowledgeStore(
        [
            {
                "id": knowledge_sha,
                "manifest_sha256": knowledge_sha,
                "title": "半导体设备国产替代深度纪要（原件）",
                "summary": "刻蚀与薄膜沉积环节订单饱满，本地知识库原件归档。",
                "documents": [{"title": "semicap-2026.pdf"}],
                "created_at": "2026-12-22T10:00:00Z",
            }
        ]
    )

    news_cache_path = store.root / "discovery" / "news-center-cache.json"
    news_cache_path.parent.mkdir(parents=True, exist_ok=True)
    news_cache_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "items": [
                    {
                        "id": "news-cls-001",
                        "title": "央行开展 3000 亿元逆回购操作维护年末流动性",
                        "source_label": "财联社",
                        "category": "央行与利率",
                        "summary": "年末资金面保持平稳宽松。",
                        "ts": int(time.time() * 1000),
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    snapshots = _FakeSnapshots(
        {
            "discovery": {
                "ds-ins-001": {
                    "manifest.json": json.dumps(
                        {
                            "status": "snapshot",
                            "retrieved_at": "2026-12-23T06:00:00Z",
                            "query": {"tool": "zhiqiu_reports"},
                        }
                    ),
                    "rows.json": json.dumps(
                        [
                            {
                                "title": "2027 年光通信行业景气度展望",
                                "org_name": "中信建投",
                                "summary": "800G 放量与 1.6T 迭代共振。",
                                "publish_date": "2026-12-22",
                            }
                        ],
                        ensure_ascii=False,
                    ),
                }
            },
            "calendar": {
                "ds-cal-001": {
                    "manifest.json": json.dumps(
                        {
                            "status": "snapshot",
                            "retrieved_at": "2026-12-23T06:30:00Z",
                            "query": {"dataset": "macro_calendar"},
                        }
                    ),
                    "rows.json": json.dumps(
                        [
                            {
                                "title": "中国 12 月官方制造业 PMI",
                                "event_date": "2026-12-31",
                                "country": "CN",
                                "importance": "high",
                                "forecast": "50.4",
                                "previous": "50.3",
                            }
                        ],
                        ensure_ascii=False,
                    ),
                }
            },
        }
    )

    # 5. Seed Strategy PIT lake on tmp_path
    pit_root = tmp_path / "pit_lake"
    _seed_pit_lake(pit_root)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(pit_root))

    # 6. Seed legacy sources (observation, dossier, strategy_run, framework)
    strat_store = StrategyStore(store.root)
    strat_db = store.root / "strategy-validation" / "research.sqlite3"
    strat_db.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    sconn = sqlite3.connect(str(strat_db))
    try:
        from app.research_web.strategy_validation.storage import SCHEMA as STRAT_SCHEMA

        sconn.executescript(STRAT_SCHEMA)
        run_summary = {
            "id": "srun-001",
            "name": "沪深300动量轮动回测",
            "status": "completed",
            "start_date": "2024-01-01",
            "end_date": "2026-12-01",
            "metrics": {"annual_return": "16.4%"},
            "updated_at": 1735000000,
        }
        sconn.execute(
            "INSERT INTO runs (id, detail, summary) VALUES (?, ?, ?)",
            (
                "srun-001",
                json.dumps(run_summary, ensure_ascii=False),
                json.dumps(run_summary, ensure_ascii=False),
            ),
        )
        sconn.commit()
    finally:
        sconn.close()
    strat_db.chmod(0o600)
    assert strat_store.list()["runs"]

    service = NS(
        store=store,
        asset_workspace=_FakeAssetWorkspace(
            [
                {
                    "id": "obs-001",
                    "asset": "510300.SH",
                    "display_name": "沪深300ETF",
                    "asset_type": "etf",
                    "blocks": {"valuation": {"status": "ready"}},
                    "notes": "资金持续净流入",
                    "updated_at": 1735000100,
                }
            ]
        ),
        dossiers=_FakeDossiers(
            [
                {
                    "id": "dos-001",
                    "title": "宽基 ETF 资金流观察档案",
                    "status": "active",
                    "summary": "机构配置资金稳步增持宽基 ETF。",
                    "subject": {"key": "broad-etf", "label": "宽基 ETF"},
                    "updated_at": 1735000200,
                }
            ]
        ),
        frameworks=_FakeFrameworks(
            [
                {
                    "slug": "macro-liquidity",
                    "title": "宏观流动性跟踪框架",
                    "summary": "以社融与 M1-M2 剪刀差为核心锚点。",
                    "updated_at": 1735000300,
                }
            ]
        ),
        logic=NS(store=logic_storage),
        market=_FakeMarket(market_overview, market_analysis),
        knowledge=NS(store=knowledge_store),
        datahub=NS(snapshots=snapshots),
    )
    service.report_workflows = ReportWorkflowManager(service)

    app = FastAPI()
    app.state.research = service

    @app.exception_handler(WorkflowError)
    async def _wf_err(_request, exc: WorkflowError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    @app.exception_handler(StoreError)
    async def _store_err(_request, exc: StoreError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    app.include_router(routes.router)
    client = TestClient(app)

    return NS(
        client=client,
        service=service,
        store=store,
        pit_root=pit_root,
        session_id=sid,
        entity_id=ent["id"],
        knowledge_sha=knowledge_sha,
    )


def test_sources_aggregates_all_9_kinds_and_preserves_legacy_contract(phase1_env):
    resp = phase1_env.client.get("/api/research/report-runs/editor/sources")
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    assert set(payload.keys()) >= {"items", "counts", "total", "filters"}
    assert payload["total"] == len(payload["items"])
    assert payload["filters"] == {"kind": None, "q": ""}

    # All 9 source kinds present in counts and populated
    for kind in (
        "fingpt",
        "logic",
        "market",
        "intel",
        "strategy",
        "observation",
        "dossier",
        "strategy_run",
        "framework",
    ):
        assert payload["counts"][kind] >= 1, f"expected >=1 items for {kind}"

    # Every item has the full Phase 1 schema and NO content_markdown bloat on list endpoint
    for item in payload["items"]:
        assert set(item.keys()) >= {
            "kind",
            "kind_label",
            "id",
            "title",
            "summary",
            "updated_at",
            "source_module",
            "meta",
            "citation_hint",
        }
        assert "content_markdown" not in item
        assert isinstance(item["meta"], dict)
        assert isinstance(item["updated_at"], (int, float))

    # Legacy compatibility assertions
    ids_by_kind = {(it["kind"], it["id"]) for it in payload["items"]}
    assert ("observation", "obs-001") in ids_by_kind
    assert ("dossier", "dos-001") in ids_by_kind
    assert ("strategy_run", "srun-001") in ids_by_kind
    assert ("framework", "macro-liquidity") in ids_by_kind

    # Soft-deleted & data_only FinGPT sessions and archived Logic themes are excluded
    all_titles = " ".join(it["title"] for it in payload["items"])
    assert "已删除的敏感会话" not in all_titles
    assert "内部数据通道会话" not in all_titles
    assert "已归档旧主线" not in all_titles


def test_fingpt_sources_scrub_secrets_and_expose_workspace_artifacts(phase1_env):
    resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "fingpt"}
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    subkinds = {it["meta"].get("subkind") for it in items}
    assert {"session", "workspace_artifact", "work_note"}.issubset(subkinds)

    serialized = json.dumps(items, ensure_ascii=False)
    for leaked in (
        "super_secret_token_999",
        "sk-abcdef1234567890abcd",
        "MY_PRIVATE_KEY_123",
        "eyJhbGciOiJIUzI1NiJ9",
    ):
        assert leaked not in serialized


def test_intel_distinguishes_knowledge_original_vs_capture_snapshot(phase1_env):
    resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "intel"}
    )
    assert resp.status_code == 200
    items = resp.json()["items"]

    by_subkind = {it["meta"].get("subkind"): it for it in items}
    assert "knowledge_evidence" in by_subkind
    assert "news" in by_subkind
    assert "research_insight" in by_subkind
    assert "calendar_event" in by_subkind

    assert by_subkind["knowledge_evidence"]["meta"]["source_kind"] == "knowledge_original"
    assert by_subkind["news"]["meta"]["source_kind"] == "capture_snapshot"
    assert by_subkind["research_insight"]["meta"]["source_kind"] == "capture_snapshot"
    assert by_subkind["calendar_event"]["meta"]["source_kind"] == "capture_snapshot"


def test_strategy_pit_sources_desensitize_holdings_and_degrade_when_workdisk_unmounted(
    phase1_env, monkeypatch: pytest.MonkeyPatch
):
    resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "strategy"}
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    subkinds = {it["meta"].get("subkind"): it for it in items}
    assert {"pit_soil", "sw31_rotation", "active_holdings_desensitized"} == set(subkinds.keys())

    # Active holdings must include ONLY symbol / name / direction and exclude CLOSED trades
    holdings_item = subkinds["active_holdings_desensitized"]
    assert holdings_item["meta"]["desensitized"] is True
    holdings = holdings_item["meta"]["holdings"]
    assert len(holdings) == 2
    assert {h["symbol"] for h in holdings} == {"600519.SH", "300750.SZ"}
    assert "000001.SZ" not in {h["symbol"] for h in holdings}
    for h in holdings:
        assert set(h.keys()) == {"symbol", "name", "direction"}

    # Strict desensitization: ZERO absolute amounts / balances / prices / private notes leaked
    serialized = json.dumps(items, ensure_ascii=False)
    for forbidden in (
        "9876543",
        "1827160",
        "1185185",
        "1488.88",
        "1520.5",
        "18.5",
        "55000",
        "SECRET_NOTE_PRIVATE",
        "PRIVATE_BROKER_NOTE",
    ):
        assert forbidden not in serialized

    # WorkDisk unmounted (missing path) silently degrades to empty strategy list
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(phase1_env.pit_root.parent / "unmounted-workdisk"))
    degraded = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "strategy"}
    )
    assert degraded.status_code == 200
    assert degraded.json()["items"] == []
    assert degraded.json()["counts"]["strategy"] == 0

    # LakeDenied also silently degrades to empty strategy list
    def _deny():
        raise pit_lake.LakeDenied("tenant_denied")

    monkeypatch.setattr(pit_lake, "select_root", _deny)
    denied_resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "strategy"}
    )
    assert denied_resp.status_code == 200
    assert denied_resp.json()["items"] == []


def test_market_gracefully_empty_when_cache_unavailable(phase1_env):
    phase1_env.service.market = _FakeMarket(
        {
            "market_state": {"state": "unknown"},
            "sections": {"quotes": {"status": "unavailable", "row_count": 0, "summary": {}}},
        }
    )
    resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "market"}
    )
    assert resp.status_code == 200
    assert resp.json()["items"] == []
    assert resp.json()["counts"]["market"] == 0


def test_filtering_by_kind_and_query(phase1_env):
    # Single kind filter
    logic_resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "logic"}
    )
    assert logic_resp.status_code == 200
    logic_data = logic_resp.json()
    assert logic_data["items"]
    assert all(it["kind"] == "logic" for it in logic_data["items"])
    # Counts still reflect other kinds available for pill badges
    assert logic_data["counts"]["fingpt"] >= 1
    assert logic_data["total"] == len(logic_data["items"])

    # Multi-kind comma-separated filter
    multi_resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "market,strategy"}
    )
    assert multi_resp.status_code == 200
    assert {it["kind"] for it in multi_resp.json()["items"]} == {"market", "strategy"}

    # Keyword query filter (case-insensitive)
    q_resp = phase1_env.client.get("/api/research/report-runs/editor/sources", params={"q": "pmi"})
    assert q_resp.status_code == 200
    q_items = q_resp.json()["items"]
    assert len(q_items) == 1
    assert q_items[0]["kind"] == "intel"
    assert "PMI" in q_items[0]["title"]

    # Unknown kind returns empty list cleanly
    unknown_resp = phase1_env.client.get(
        "/api/research/report-runs/editor/sources", params={"kind": "nonexistent_kind"}
    )
    assert unknown_resp.status_code == 200
    assert unknown_resp.json()["items"] == []


def test_create_editable_draft_from_all_5_new_source_kinds(phase1_env):
    all_items = phase1_env.client.get("/api/research/report-runs/editor/sources").json()["items"]

    def _pick(kind: str, subkind: str | None = None) -> dict:
        for it in all_items:
            if it["kind"] == kind and (subkind is None or it["meta"].get("subkind") == subkind):
                return it
        raise AssertionError(f"Missing source for kind={kind} subkind={subkind}")

    selected = [
        _pick("fingpt", "session"),
        _pick("fingpt", "workspace_artifact"),
        _pick("logic", "theme"),
        _pick("market", "market_snapshot"),
        _pick("intel", "knowledge_evidence"),
        _pick("intel", "news"),
        _pick("strategy", "pit_soil"),
        _pick("strategy", "active_holdings_desensitized"),
    ]

    create_resp = phase1_env.client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "research",
            "title": "2026 年末全站跨模块综合策略周报",
            "period": "2026-W52",
            "research_sources": [{"kind": it["kind"], "id": it["id"]} for it in selected],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()

    provenance = created["editor"]["creation"]["research_sources"]
    assert len(provenance) == len(selected)
    for ref, saved in zip(selected, provenance, strict=True):
        assert saved["kind"] == ref["kind"]
        assert saved["id"] == ref["id"]
        assert saved["source_module"] == ref["source_module"]
        assert saved["citation_hint"] == ref["citation_hint"]

    # Open generated report.docx via editor endpoint and verify resolved structured content
    doc_resp = phase1_env.client.get(
        f"/api/research/report-runs/{created['id']}/editor/report.docx"
    )
    assert doc_resp.status_code == 200, doc_resp.text
    texts = [item["value"] for item in doc_resp.json()["items"] if item["kind"] == "text"]
    joined = "\n".join(texts)

    # Resolved content from all 5 new modules is present
    assert "AI 算力链深度研判" in joined
    assert "AI 算力基础设施周期" in joined
    assert "北美云厂 CapEx 增速回落" in joined
    assert "沪深300" in joined
    assert "来源性质：知识库原件" in joined
    assert "来源性质：抓取快照" in joined
    assert "反弹轮动" in joined
    assert "600519.SH" in joined
    assert "脱敏声明" in joined

    # Secrets and sensitive amounts STILL never leak into the generated docx!
    for forbidden in (
        "super_secret_token_999",
        "sk-abcdef1234567890abcd",
        "eyJhbGciOiJIUzI1NiJ9",
        "9876543",
        "1827160",
        "1488.88",
        "SECRET_NOTE_PRIVATE",
    ):
        assert forbidden not in joined

    # Missing source returns 404
    missing_resp = phase1_env.client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "research",
            "period": "2026-W52-err",
            "research_sources": [{"kind": "logic", "id": "theme:does-not-exist"}],
        },
    )
    assert missing_resp.status_code == 404


def test_research_sources_module_has_zero_research_engine_imports():
    path = Path(sources_mod.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for mod in imported:
        assert not mod.startswith("research_engine"), f"forbidden import: {mod}"
        assert not mod.startswith("data_layer"), f"forbidden import: {mod}"
    # Verify editor still exports SOURCE_KIND_LABELS & _collect_research_sources
    assert "fingpt" in editor_mod.SOURCE_KIND_LABELS
    assert callable(editor_mod._collect_research_sources)
