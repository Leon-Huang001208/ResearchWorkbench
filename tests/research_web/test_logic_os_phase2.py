"""Offline backend tests for Logic OS Phase 2:
- 4-Source Consensus Migration Radar (Price/Volume, Keyword Velocity, Overseas Anchors, Watchlist)
- Cockpit Journal Enrichment, Beta/Alpha Attribution & Source Credit Flywheel
- Report Draft Handoff & Reverse Linked Reports
- Security (X-Research-User-Action: ?1) & Import Boundary Isolation
"""

from __future__ import annotations

import ast
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.dossiers import DossierService
from app.research_web.frameworks import FrameworkService
from app.research_web.logic import LogicService
from app.research_web.logic.routes import router as logic_router
from app.research_web.pit_cockpit_routes import router as cockpit_router
from app.research_web.store import Store, StoreError

USER_ACTION_HEADERS = {"X-Research-User-Action": "?1"}


def _build_phase2_pit_lake(root: Path) -> Path:
    """Create a rich offline PIT SQLite lake covering bars, SW1 indices, divergence & journal."""
    lake_dir = root / "lake"
    lake_dir.mkdir(parents=True, exist_ok=True)
    db_path = lake_dir / "research.sqlite3"
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            code TEXT,
            name TEXT,
            asset_type TEXT,
            exchange TEXT,
            board_type TEXT,
            sector_sw1 TEXT,
            sector_sw2 TEXT,
            is_st INTEGER DEFAULT 0
        );
        CREATE TABLE industry_membership_pit (
            index_code TEXT NOT NULL,
            symbol TEXT NOT NULL,
            effective_from TEXT NOT NULL,
            effective_to TEXT,
            business_date TEXT NOT NULL,
            available_at TEXT NOT NULL,
            pit_basis TEXT NOT NULL DEFAULT 'official_release',
            taxonomy TEXT NOT NULL DEFAULT 'SW2021',
            industry_name TEXT,
            weight REAL,
            source TEXT NOT NULL
        );
        CREATE TABLE sector_divergence_events (
            event_id TEXT PRIMARY KEY,
            sector_code TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            available_at TEXT NOT NULL,
            pit_basis TEXT NOT NULL DEFAULT 'derived_reference',
            leader_symbol TEXT,
            laggard_symbol TEXT,
            spread_20d REAL,
            details_json TEXT
        );
        CREATE TABLE veto_flags_daily (
            symbol TEXT,
            trade_date TEXT,
            is_vetoed INTEGER,
            veto_reasons_json TEXT
        );
        CREATE TABLE financial_records_pit (
            symbol TEXT,
            business_date TEXT,
            available_at TEXT,
            report_type TEXT,
            value_num REAL,
            roe_avg REAL,
            net_profit REAL,
            gp_margin REAL,
            yoy_ni REAL,
            raw_json TEXT,
            source TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT,
            trade_date TEXT,
            asset_type TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            turnover_rate_pct REAL,
            pct_chg REAL,
            pe_ttm REAL,
            pb_mrq REAL,
            ps_ttm REAL,
            is_st INTEGER DEFAULT 0
        );
        CREATE TABLE index_daily_bars (
            symbol TEXT,
            name TEXT,
            kind TEXT,
            trade_date TEXT,
            close REAL
        );
        CREATE TABLE trade_decision_journal (
            entry_id TEXT PRIMARY KEY,
            symbol TEXT NOT NULL,
            action TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            framework_id TEXT,
            stop_loss_price REAL,
            snapshot_7d_json TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
    """)

    today = datetime.now(UTC).date()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(65, -1, -1)]

    conn.executemany(
        "INSERT INTO dim_assets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("301550.SZ", "301550", "斯菱股份", "stock", "SZSE", "GEM", "机械设备", "通用设备", 0),
            ("301529.SZ", "301529", "福赛科技", "stock", "SZSE", "GEM", "汽车", "汽车零部件", 0),
            (
                "002290.SZ",
                "002290",
                "禾盛新材",
                "stock",
                "SZSE",
                "MAIN",
                "家用电器",
                "家电零部件",
                0,
            ),
            ("603986.SH", "603986", "兆易创新", "stock", "SSE", "MAIN", "电子", "半导体", 0),
            ("MU.US", "MU", "美光科技", "stock", "US", "US", "", "", 0),
            ("TSLA.US", "TSLA", "特斯拉", "stock", "US", "US", "", "", 0),
        ],
    )
    conn.executemany(
        "INSERT INTO industry_membership_pit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "801890.SI",
                "301550.SZ",
                "2024-01-01",
                None,
                "2024-01-01",
                "2024-01-01",
                "official_release",
                "SW2021",
                "机械设备",
                1.0,
                "pit",
            ),
            (
                "801080.SI",
                "603986.SH",
                "2024-01-01",
                None,
                "2024-01-01",
                "2024-01-01",
                "official_release",
                "SW2021",
                "电子",
                1.0,
                "pit",
            ),
        ],
    )

    # 301550.SZ: steady volume then huge 5-day volume spike (3x) and breakout (+16% in 5d, +7.5% last day)
    bar_rows = []
    for idx, dt in enumerate(dates):
        if idx < len(dates) - 5:
            close = 50.0 + idx * 0.1
            vol = 100000.0
            pct = 0.2
        else:
            step = idx - (len(dates) - 5) + 1
            close = 56.0 + step * 2.2
            vol = 320000.0
            pct = 7.5 if idx == len(dates) - 1 else 3.5
        bar_rows.append(
            (
                "301550.SZ",
                dt,
                "stock",
                close * 0.98,
                close * 1.02,
                close * 0.97,
                close,
                vol,
                5.2,
                pct,
                35.0,
                4.1,
                6.0,
                0,
            )
        )

    # 301529.SZ (watchlist_dormant): volume spike >= 2.4x + positive breakout
    for idx, dt in enumerate(dates):
        if idx < len(dates) - 5:
            close = 30.0
            vol = 50000.0
            pct = 0.0
        else:
            step = idx - (len(dates) - 5) + 1
            close = 30.0 + step * 0.9
            vol = 135000.0
            pct = 3.2
        bar_rows.append(
            (
                "301529.SZ",
                dt,
                "stock",
                close * 0.99,
                close * 1.01,
                close * 0.98,
                close,
                vol,
                4.0,
                pct,
                28.0,
                3.0,
                3.5,
                0,
            )
        )

    # 603986.SH: rises from 80 -> 104 (+30%) over the 65-day window (for attribution testing)
    for idx, dt in enumerate(dates):
        close = round(80.0 + (24.0 * idx / (len(dates) - 1)), 2)
        bar_rows.append(
            (
                "603986.SH",
                dt,
                "stock",
                close,
                close,
                close,
                close,
                200000.0,
                2.0,
                0.4,
                40.0,
                5.0,
                8.0,
                0,
            )
        )

    # MU.US: overseas anchor crashing below MA60 (-22% drawdown, -15% 20d) -> overseas_suppressed
    for idx, dt in enumerate(dates):
        if idx < len(dates) - 21:
            close = 120.0
            pct = 0.1
        else:
            step = idx - (len(dates) - 21) + 1
            close = round(120.0 - step * 1.35, 2)
            pct = -6.5 if idx == len(dates) - 1 else -1.1
        bar_rows.append(
            (
                "MU.US",
                dt,
                "stock",
                close,
                close,
                close,
                close,
                500000.0,
                1.0,
                pct,
                None,
                None,
                None,
                0,
            )
        )

    # TSLA.US: healthy uptrend above MA60
    for idx, dt in enumerate(dates):
        close = round(220.0 + idx * 0.8, 2)
        bar_rows.append(
            (
                "TSLA.US",
                dt,
                "stock",
                close,
                close,
                close,
                close,
                800000.0,
                1.0,
                1.2,
                None,
                None,
                None,
                0,
            )
        )

    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        bar_rows,
    )

    # SW1 index: 电子 rises from 4000 -> 4400 (+10%) over the 65-day window
    idx_rows = []
    for idx, dt in enumerate(dates):
        close = round(4000.0 + (400.0 * idx / (len(dates) - 1)), 2)
        idx_rows.append(("801080.SI", "电子", "sw1", dt, close))
        idx_rows.append(("801890.SI", "机械设备", "sw1", dt, round(2000.0 + idx * 1.5, 2)))
    conn.executemany("INSERT INTO index_daily_bars VALUES (?, ?, ?, ?, ?)", idx_rows)

    conn.execute(
        "INSERT INTO sector_divergence_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "div_001",
            "801890.SI",
            dates[-1],
            dates[-1],
            "derived_reference",
            "301550.SZ",
            "301529.SZ",
            21.5,
            json.dumps({"note": "人形机器人板块龙头领涨"}),
        ),
    )

    conn.execute(
        "INSERT INTO financial_records_pit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "603986.SH",
            "2026-09-30",
            "2026-10-28",
            "Q3",
            None,
            12.4,
            12.5e8,
            38.5,
            45.2,
            json.dumps({"revenue": 58.0e8, "parent_netprofit": 12.5e8, "gross_margin_pct": 38.5}),
            "pit_lake",
        ),
    )

    # Seed cockpit trade journal entries
    entry_start = dates[10]
    entry_end = dates[-1]
    conn.executemany(
        "INSERT INTO trade_decision_journal VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "tdj_semi_closed",
                "603986.SH",
                "buy",
                entry_start,
                "fw_semi",
                72.0,
                json.dumps(
                    {
                        "status": "CLOSED",
                        "planned_price": 80.0,
                        "fill_price": 80.0,
                        "exit_date": entry_end,
                        "exit_price": 104.0,
                        "realized_pnl_pct": 30.0,
                    }
                ),
                "存储周期主升段核心配置",
                f"{entry_start}T09:30:00Z",
            ),
            (
                "tdj_blocked_open",
                "002290.SZ",
                "buy",
                dates[-3],
                "fw_beta",
                14.5,
                json.dumps({"status": "OPEN", "planned_price": 16.0, "fill_price": 16.2}),
                "短线博弈测试拦截预警",
                f"{dates[-3]}T10:00:00Z",
            ),
        ],
    )

    conn.commit()
    conn.close()
    return db_path


def _make_phase2_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_pit_lake: bool = True,
    with_reports: bool = True,
) -> tuple[TestClient, LogicService, Path]:
    if with_pit_lake:
        lake_root = tmp_path / "pit_lake_root"
        _build_phase2_pit_lake(lake_root)
        monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake_root))
    else:
        lake_root = tmp_path / "missing_lake"
        monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake_root))

    store = Store(tmp_path / "web_store")
    research = SimpleNamespace(store=store, datahub=None)
    research.frameworks = FrameworkService(research, store.root / "frameworks")
    research.dossiers = DossierService(research)
    if with_reports:
        research.report_workflows = SimpleNamespace(
            list=lambda: [
                {
                    "id": "wf-semi-weekly",
                    "name": "半导体与存储周期周报",
                    "description": "跟踪 semi-memory 行业与 603986.SH 兆易创新合约价",
                    "status": "published",
                    "updated_at": "2026-12-20T08:00:00Z",
                }
            ]
        )
        research.report_studio = SimpleNamespace(
            list_projects=lambda: [
                {
                    "id": "proj-robot-01",
                    "title": "人形机器人 301550.SZ 深度调研",
                    "description": "humanoid-robot 灵巧手与丝杠定点跟踪",
                    "status": "draft",
                    "updated_at": "2026-12-19T10:00:00Z",
                }
            ]
        )
    research.logic = LogicService(research, store.root / "logic")

    app = FastAPI()

    @app.exception_handler(StoreError)
    async def handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"detail": str(exc), "code": exc.code},
        )

    app.state.research = research
    app.include_router(logic_router)
    app.include_router(cockpit_router)
    return TestClient(app), research.logic, lake_root


def test_phase2_schema_and_4source_radar_with_pit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client, _svc, _ = _make_phase2_app(tmp_path, monkeypatch, with_pit_lake=True)
    today = datetime.now(UTC).date()

    # Seed entities: tracked leader (301550.SZ) + dormant watchlist (301529.SZ)
    r_ent1 = client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={
            "symbol": "301550.SZ",
            "name": "斯菱股份",
            "primary_theme_slug": "humanoid-robot",
            "lifecycle_stage": "tracking",
            "verdict_tier": "core_alpha",
        },
    )
    assert r_ent1.status_code == 201

    r_ent2 = client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={
            "symbol": "301529.SZ",
            "name": "福赛科技",
            "primary_theme_slug": "humanoid-robot",
            "lifecycle_stage": "watchlist_dormant",
            "verdict_tier": "event_only",
            "watchlist_rules": {
                "event_trigger": "头部主机厂定点落地",
                "volume_trigger": "5日量比>=1.8且放量突破",
                "event_hit": False,
                "volume_hit": False,
            },
        },
    )
    assert r_ent2.status_code == 201
    ent2 = r_ent2.json()

    # Seed an upcoming event window within 14d for 301529.SZ so event_hit triggers automatically
    r_ev = client.post(
        "/api/research/logic/events",
        headers=USER_ACTION_HEADERS,
        json={
            "title": "福赛科技机器人执行器送样评审",
            "event_date": (today + timedelta(days=3)).isoformat(),
            "theme_slug": "humanoid-robot",
            "symbol": "301529.SZ",
            "severity": "high",
            "category": "catalyst",
        },
    )
    assert r_ev.status_code == 201

    # Seed recent 7d vs prior 30d intake batches for keyword velocity mutation (液冷, 灵巧手, GB200)
    for i in range(3):
        r_in = client.post(
            "/api/research/logic/intake/analyze",
            headers=USER_ACTION_HEADERS,
            data={
                "title": f"GB200 液冷与灵巧手深度纪要 #{i + 1}",
                "text": "近期云厂加速采购 GB200 机柜，液冷渗透率大幅提升；同时人形机器人灵巧手与丝杠放量。",
                "source_label": "天风电新团队",
                "evidence_tier": "L2",
                "doc_date": (today - timedelta(days=i)).isoformat(),
                "target_theme_slug": "humanoid-robot",
                "target_symbol": "301550.SZ",
            },
        )
        assert r_in.status_code == 201

    # One older batch in prior 30d window
    r_old = client.post(
        "/api/research/logic/intake/analyze",
        headers=USER_ACTION_HEADERS,
        data={
            "title": "月前液冷行业跟踪",
            "text": "传统液冷方案处于验证期，尚未起量。",
            "source_label": "天风电新团队",
            "evidence_tier": "L2",
            "doc_date": (today - timedelta(days=20)).isoformat(),
            "target_theme_slug": "model-hardware-chain",
        },
    )
    assert r_old.status_code == 201

    # 1. GET /radar (live read-only before any snapshot is saved)
    r_get = client.get("/api/research/logic/radar")
    assert r_get.status_code == 200
    radar = r_get.json()
    assert radar["cached"] is False
    assert radar["coverage"]["pit_lake_available"] is True

    # Source 1: price_anomalies
    pa = radar["price_anomalies"]
    assert pa["status"] == "live"
    syms_found = {item["symbol"]: item for item in pa["items"]}
    assert "301550.SZ" in syms_found
    assert "volume_spike" in syms_found["301550.SZ"]["anomaly_types"]
    assert "price_breakout" in syms_found["301550.SZ"]["anomaly_types"]
    assert "sector_divergence_leader" in syms_found["301550.SZ"]["anomaly_types"]
    assert syms_found["301550.SZ"]["attribution"]["theme_slug"] == "humanoid-robot"

    # Source 2: keyword_mutations
    km = radar["keyword_mutations"]
    assert km["status"] == "live"
    kw_map = {item["keyword"]: item for item in km["items"]}
    assert "液冷" in kw_map
    assert kw_map["液冷"]["recent_7d_count"] == 3
    assert kw_map["液冷"]["prior_30d_count"] == 1
    assert kw_map["液冷"]["velocity_ratio"] > 5.0
    assert "灵巧手" in kw_map
    assert kw_map["灵巧手"]["mapped_theme_slug"] == "humanoid-robot"

    # Source 3: overseas_anchors (MU.US suppressed, 000660.KS honest manual_only)
    oa = radar["overseas_anchors"]
    assert "semi-memory" in oa["suppressed_themes"]
    mu_items = [x for x in oa["items"] if x["symbol"] == "MU.US"]
    assert mu_items and mu_items[0]["overseas_suppressed"] is True
    assert mu_items[0]["alert_level"] == "danger"
    sk_items = [x for x in oa["items"] if x["symbol"] == "000660.KS"]
    assert sk_items
    assert sk_items[0]["status"] == "manual_only"
    assert sk_items[0]["close"] is None  # Never fake quotes for uncovered Korean stock!
    assert sk_items[0]["overseas_suppressed"] is False

    # Source 4: watchlist_triggers (301529.SZ dual_triggered via upcoming event + PIT volume spike)
    wt = radar["watchlist_triggers"]
    wt_map = {x["symbol"]: x for x in wt["items"]}
    assert "301529.SZ" in wt_map
    assert wt_map["301529.SZ"]["event_hit"] is True
    assert wt_map["301529.SZ"]["volume_hit"] is True
    assert wt_map["301529.SZ"]["trigger_state"] == "dual_triggered"

    # 2. POST /radar/refresh requires X-Research-User-Action: ?1
    r_forbidden = client.post("/api/research/logic/radar/refresh", json={})
    assert r_forbidden.status_code == 403

    r_ref = client.post(
        "/api/research/logic/radar/refresh",
        headers=USER_ACTION_HEADERS,
        json={"update_watchlist_flags": True, "lookback_days": 7},
    )
    assert r_ref.status_code == 200
    ref_data = r_ref.json()
    assert ref_data["snapshot_id"].startswith("rad_")
    assert ent2["id"] in ref_data["updated_watchlist_ids"]

    # Entity 301529.SZ auto-promoted to watchlist_triggered after dual hit sync
    ent2_after = client.get(f"/api/research/logic/entities/{ent2['id']}").json()["entity"]
    assert ent2_after["lifecycle_stage"] == "watchlist_triggered"

    # Subsequent GET /radar returns cached persisted snapshot
    r_cached = client.get("/api/research/logic/radar")
    assert r_cached.status_code == 200
    assert r_cached.json()["cached"] is True
    assert r_cached.json()["snapshot_id"] == ref_data["snapshot_id"]

    # 3. GET /pulse includes radar_summary and radar_highlights
    pulse = client.get("/api/research/logic/pulse").json()
    assert "radar_summary" in pulse
    assert "radar_highlights" in pulse
    assert pulse["kpis"]["radar_signal_count"] > 0

    # Verify manual_trend='down' triggers overseas_suppressed even on manual_only anchor
    t_mem = client.get("/api/research/logic/themes/semi-memory").json()["theme"]
    updated_anchors = []
    for a in t_mem["global_anchors"]:
        item = dict(a)
        if item["symbol"] == "000660.KS":
            item["manual_trend"] = "down"
        updated_anchors.append(item)
    r_patch = client.patch(
        "/api/research/logic/themes/semi-memory",
        headers=USER_ACTION_HEADERS,
        json={"global_anchors": updated_anchors},
    )
    assert r_patch.status_code == 200
    r_live = client.get("/api/research/logic/radar?refresh=true").json()
    sk_after = [
        x
        for x in r_live["overseas_anchors"]["items"]
        if x["theme_slug"] == "semi-memory" and x["symbol"] == "000660.KS"
    ]
    assert sk_after and sk_after[0]["manual_only"] is True
    assert sk_after[0]["close"] is None
    assert sk_after[0]["overseas_suppressed"] is True


def test_phase2_radar_graceful_fallback_without_workdisk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    client, _, _ = _make_phase2_app(tmp_path, monkeypatch, with_pit_lake=False)
    r = client.get("/api/research/logic/radar")
    assert r.status_code == 200
    data = r.json()
    assert data["coverage"]["pit_lake_available"] is False
    assert data["price_anomalies"]["status"] == "unavailable"
    assert data["price_anomalies"]["items"] == []
    assert "WorkDisk" in data["coverage"]["honesty_note"]


def test_phase2_cockpit_enrichment_attribution_and_source_flywheel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    client, _svc, _ = _make_phase2_app(tmp_path, monkeypatch, with_pit_lake=True)
    today = datetime.now(UTC).date()

    # Create healthy core entity (603986.SH) & blocked entity (002290.SZ)
    ent_semi = client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={
            "symbol": "603986.SH",
            "name": "兆易创新",
            "primary_theme_slug": "semi-memory",
            "lifecycle_stage": "core_holding",
            "verdict_tier": "core_alpha",
        },
    ).json()

    ent_blocked = client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={
            "symbol": "002290.SZ",
            "name": "禾盛新材",
            "primary_theme_slug": "humanoid-robot",
            "lifecycle_stage": "blocked_refuted",
            "verdict_tier": "high_risk_blocked",
            "beta_alpha_rule": {
                "compliance_block": True,
                "compliance_reason": "36个月不注入硬条款触发",
            },
        },
    ).json()

    # Create a supported claim from a named sellside source to link with the closed trade
    clm = client.post(
        "/api/research/logic/claims",
        headers=USER_ACTION_HEADERS,
        json={
            "target_kind": "entity",
            "target_id": ent_semi["id"],
            "claim_kind": "thesis",
            "evidence_tier": "L1",
            "stance": "bullish",
            "title": "NOR Flash 与利基 DRAM 价格上行带动毛利率扩张",
            "verify_metric": "Q3毛利率>35%",
            "verify_deadline": (today + timedelta(days=30)).isoformat(),
            "source_label": "中信电子团队",
            "source_type": "sellside",
            "source_date": (today - timedelta(days=50)).isoformat(),
        },
    ).json()
    client.patch(
        f"/api/research/logic/claims/{clm['id']}",
        headers=USER_ACTION_HEADERS,
        json={"status": "supported", "status_reason": "三季报毛利率 38.5% 兑现"},
    )

    # 1. Bind cockpit journal entry tdj_semi_closed via POST /cockpit-links (guard check first)
    assert (
        client.post(
            "/api/research/logic/cockpit-links",
            json={"entry_id": "tdj_semi_closed", "symbol": "603986.SH"},
        ).status_code
        == 403
    )
    r_link = client.post(
        "/api/research/logic/cockpit-links",
        headers=USER_ACTION_HEADERS,
        json={
            "entry_id": "tdj_semi_closed",
            "symbol": "603986.SH",
            "theme_slug": "semi-memory",
            "entity_id": ent_semi["id"],
            "claim_id": clm["id"],
        },
    )
    assert r_link.status_code == 201
    link = r_link.json()
    assert link["entry_id"] == "tdj_semi_closed"
    assert link["source_id"] == clm["source_id"]

    # GET /cockpit-links filters cleanly
    r_list = client.get(f"/api/research/logic/cockpit-links?entity_id={ent_semi['id']}")
    assert r_list.status_code == 200
    assert r_list.json()["total"] == 1

    # 2. Recompute attribution (requires X-Research-User-Action: ?1)
    assert client.post("/api/research/logic/attribution/recompute", json={}).status_code == 403
    r_attr = client.post(
        "/api/research/logic/attribution/recompute",
        headers=USER_ACTION_HEADERS,
        json={"include_claims": True, "horizon_days": 60},
    )
    assert r_attr.status_code == 200
    attr = r_attr.json()
    assert attr["pit_available"] is True
    assert attr["updated_links_count"] == 1
    updated_link = attr["links"][0]
    assert updated_link["stock_return_pct"] == pytest.approx(30.0, abs=0.1)
    # SW1 电子 rose ~8.4% over dates[10]..dates[-1], so alpha = stock_ret - sector_beta > 18%
    assert updated_link["sector_beta_pct"] > 5.0
    assert updated_link["alpha_return_pct"] == pytest.approx(
        round(updated_link["stock_return_pct"] - updated_link["sector_beta_pct"], 2), abs=0.05
    )

    # Verify source credit flywheel updated avg_alpha_60d_pct & win_rate_pct
    sources = client.get("/api/research/logic/sources").json()["items"]
    citic = next(s for s in sources if s["name"] == "中信电子团队")
    assert citic["claims_supported"] == 1
    assert citic["hit_rate"] == 1.0
    assert citic["win_rate_pct"] == 100.0
    assert citic["avg_alpha_60d_pct"] is not None
    assert citic["avg_alpha_60d_pct"] > 10.0

    # 3. GET /api/research/pit-cockpit/journal enriches entries with logic_link, logic_alert & beta_alpha
    r_j = client.get("/api/research/pit-cockpit/journal")
    assert r_j.status_code == 200
    j_entries = {e["entry_id"]: e for e in r_j.json()["entries"]}
    assert "tdj_semi_closed" in j_entries
    assert j_entries["tdj_semi_closed"]["logic_link"]["entity_id"] == ent_semi["id"]
    assert (
        j_entries["tdj_semi_closed"]["beta_alpha"]["alpha_return_pct"]
        == updated_link["alpha_return_pct"]
    )
    assert j_entries["tdj_semi_closed"]["logic_alert"]["tone"] == "ok"

    assert "tdj_blocked_open" in j_entries
    assert j_entries["tdj_blocked_open"]["logic_alert"]["tone"] == "danger"
    assert j_entries["tdj_blocked_open"]["logic_alert"]["entity_id"] == ent_blocked["id"]
    assert (
        j_entries["tdj_blocked_open"]["logic_alert"]["href"]
        == f"#/frameworks/entities/{ent_blocked['id']}"
    )
    assert j_entries["tdj_blocked_open"]["logic_alert"]["reasons"]

    # 4. Also verify attribution recompute works cleanly with snapshot_overrides when PIT is absent
    client_no_pit, _, _ = _make_phase2_app(
        tmp_path / "no_pit_attr", monkeypatch, with_pit_lake=False
    )
    ent_fb = client_no_pit.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={
            "symbol": "301550.SZ",
            "name": "斯菱股份",
            "primary_theme_slug": "humanoid-robot",
            "lifecycle_stage": "beta_trade_only",
            "verdict_tier": "beta_flawed",
        },
    ).json()
    clm_fb = client_no_pit.post(
        "/api/research/logic/claims",
        headers=USER_ACTION_HEADERS,
        json={
            "target_kind": "entity",
            "target_id": ent_fb["id"],
            "claim_kind": "thesis",
            "stance": "bullish",
            "title": "机器人丝杠送样进展",
            "source_label": "国泰机械团队",
            "source_type": "sellside",
        },
    ).json()
    client_no_pit.post(
        "/api/research/logic/cockpit-links",
        headers=USER_ACTION_HEADERS,
        json={
            "entry_id": "tdj_offline_1",
            "symbol": "301550.SZ",
            "entity_id": ent_fb["id"],
            "claim_id": clm_fb["id"],
        },
    )
    r_fb_attr = client_no_pit.post(
        "/api/research/logic/attribution/recompute",
        headers=USER_ACTION_HEADERS,
        json={
            "snapshot_overrides": {
                "tdj_offline_1": {"stock_return_pct": 18.5, "sector_beta_pct": 6.0}
            }
        },
    )
    assert r_fb_attr.status_code == 200
    fb_attr = r_fb_attr.json()
    assert fb_attr["pit_available"] is False
    assert fb_attr["updated_links_count"] == 1
    assert fb_attr["links"][0]["alpha_return_pct"] == pytest.approx(12.5, abs=0.01)
    fb_sources = client_no_pit.get("/api/research/logic/sources").json()["items"]
    gtja = next(s for s in fb_sources if s["name"] == "国泰机械团队")
    assert gtja["avg_alpha_60d_pct"] == pytest.approx(12.5, abs=0.01)


def test_phase2_cockpit_journal_isolated_without_logic_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Ensure isolated FastAPI apps mounting cockpit_router WITHOUT app.state.research.logic still work 100%."""
    lake_root = tmp_path / "isolated_lake"
    _build_phase2_pit_lake(lake_root)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake_root))

    isolated_app = FastAPI()
    isolated_app.include_router(cockpit_router)
    client = TestClient(isolated_app)
    r = client.get("/api/research/pit-cockpit/journal")
    assert r.status_code == 200
    payload = r.json()
    assert payload["available"] is True
    assert len(payload["entries"]) == 2
    assert "logic_alert" not in payload["entries"][0]


def test_phase2_report_draft_handoff_and_reverse_linked_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    client, _, _ = _make_phase2_app(tmp_path, monkeypatch, with_pit_lake=True, with_reports=True)

    ent = client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={
            "symbol": "603986.SH",
            "name": "兆易创新",
            "primary_theme_slug": "semi-memory",
            "lifecycle_stage": "core_holding",
            "verdict_tier": "core_alpha",
            "red_team_questions": [
                {
                    "id": "rtq_1",
                    "question": "消费级模组去库存是否会拖累利基DRAM定价？",
                    "category": "cycle",
                }
            ],
        },
    ).json()

    # Reverse linked_reports discovered on theme & entity
    theme_detail = client.get("/api/research/logic/themes/semi-memory").json()
    assert "linked_reports" in theme_detail
    assert any(r["id"] == "wf-semi-weekly" for r in theme_detail["linked_reports"])

    ent_detail = client.get(f"/api/research/logic/entities/{ent['id']}").json()
    assert "linked_reports" in ent_detail
    assert any(r["id"] == "wf-semi-weekly" for r in ent_detail["linked_reports"])

    # POST /handoff/report-draft requires X-Research-User-Action: ?1
    assert (
        client.post(
            "/api/research/logic/handoff/report-draft",
            json={"target_kind": "theme", "target_id": "semi-memory"},
        ).status_code
        == 403
    )

    # Theme report draft handoff
    r_tdraft = client.post(
        "/api/research/logic/handoff/report-draft",
        headers=USER_ACTION_HEADERS,
        json={"target_kind": "theme", "target_id": "semi-memory"},
    )
    assert r_tdraft.status_code == 201
    tdraft = r_tdraft.json()
    assert tdraft["draft_id"].startswith("drf_")
    assert tdraft["target_kind"] == "theme"
    assert tdraft["target_id"] == "semi-memory"
    assert tdraft["suggested_route"] == "#/reports?from=logic"
    assert "禁用低PE抄底" in tdraft["markdown"]
    assert len(tdraft["sections"]) >= 5

    # Entity report draft handoff
    r_edraft = client.post(
        "/api/research/logic/handoff/report-draft",
        headers=USER_ACTION_HEADERS,
        json={"target_kind": "entity", "target_id": ent["id"]},
    )
    assert r_edraft.status_code == 201
    edraft = r_edraft.json()
    assert edraft["target_kind"] == "entity"
    assert edraft["symbol"] == "603986.SH"
    assert edraft["suggested_route"] == "#/reports?from=logic"
    assert "消费级模组去库存" in edraft["markdown"]
    assert "L0_VERIFIED" in edraft["markdown"]

    # Graceful empty linked_reports when report services are absent
    client_no_rep, _, _ = _make_phase2_app(
        tmp_path / "no_rep", monkeypatch, with_pit_lake=False, with_reports=False
    )
    t_empty = client_no_rep.get("/api/research/logic/themes/semi-memory").json()
    assert t_empty["linked_reports"] == []


def test_phase2_zero_forbidden_imports():
    """Verify ZERO research_engine, core.pit_time, or core.symbols imports in Phase 2 modules."""
    logic_dir = Path(__file__).resolve().parents[2] / "app" / "research_web" / "logic"
    forbidden_prefixes = ("research_engine", "core.pit_time", "core.symbols")
    for py_file in logic_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), (py_file.name, alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith(forbidden_prefixes), (py_file.name, mod)
