"""Comprehensive offline backend tests for Logic OS (S1–S5, parsing, L0, Diff, conflicts, guards)."""

from __future__ import annotations

import io
import json
import sqlite3
import stat
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from xml.sax.saxutils import escape as xml_escape

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.asset_routes import router as asset_router
from app.research_web.dossiers import DossierService
from app.research_web.frameworks import FrameworkService
from app.research_web.logic import LogicService
from app.research_web.logic.discovery_claims import DiscoveryClaim, promote
from app.research_web.logic.intake_parser import parse_pptx_bytes, parse_zip_archive
from app.research_web.logic.routes import router as logic_router
from app.research_web.store import Store, StoreError

USER_ACTION_HEADERS = {"X-Research-User-Action": "?1"}


def _build_pptx_bytes(
    slides: list[tuple[str, list[list[str]] | None, str | None]],
) -> bytes:
    """Create a valid minimal .pptx archive in memory using stdlib zipfile + XML."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        for idx, (body_text, table_rows, notes_text) in enumerate(slides, start=1):
            paras = "".join(
                f"<a:p><a:r><a:t>{xml_escape(line)}</a:t></a:r></a:p>"
                for line in body_text.splitlines()
                if line.strip()
            )
            tbl_xml = ""
            if table_rows:
                rows_xml = "".join(
                    "<a:tr>"
                    + "".join(
                        f"<a:tc><a:txBody><a:p><a:r><a:t>{xml_escape(cell)}</a:t></a:r></a:p></a:txBody></a:tc>"
                        for cell in row
                    )
                    + "</a:tr>"
                    for row in table_rows
                )
                tbl_xml = f"<a:tbl>{rows_xml}</a:tbl>"
            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                f"<p:cSld><p:spTree><p:sp><p:txBody>{paras}</p:txBody></p:sp>{tbl_xml}</p:spTree></p:cSld>"
                "</p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml.encode("utf-8"))
            if notes_text:
                notes_xml = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                    f"<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{xml_escape(notes_text)}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld>"
                    "</p:notes>"
                )
                zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", notes_xml.encode("utf-8"))
    return buf.getvalue()


def _create_mock_pit_lake(root: Path) -> Path:
    """Create a realistic offline mock PIT SQLite lake matching real WorkDisk schema."""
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
            is_st INTEGER DEFAULT 0,
            tag TEXT
        );
        CREATE TABLE veto_flags_daily (
            symbol TEXT,
            trade_date TEXT,
            available_at TEXT,
            pit_basis TEXT,
            is_vetoed INTEGER,
            veto_reasons_json TEXT,
            source TEXT
        );
        CREATE TABLE financial_records_pit (
            symbol TEXT,
            business_date TEXT,
            available_at TEXT,
            pit_basis TEXT,
            report_type TEXT,
            metric_key TEXT,
            value_num REAL,
            roe_avg REAL,
            net_profit REAL,
            np_margin REAL,
            gp_margin REAL,
            eps_ttm REAL,
            yoy_ni REAL,
            cash_div_ps REAL,
            forecast_type TEXT,
            forecast_chg_up REAL,
            raw_json TEXT,
            source TEXT
        );
        CREATE TABLE holders_events_pit (
            symbol TEXT,
            business_date TEXT,
            available_at TEXT,
            record_type TEXT,
            holder_name TEXT,
            holder_count REAL,
            holder_chg_pct REAL,
            avg_shares REAL,
            hold_ratio_pct REAL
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
        CREATE TABLE market_regime_daily (
            trade_date TEXT,
            regime_label TEXT,
            trend_score REAL,
            sentiment_phase TEXT,
            fan_rotation_speed REAL,
            bubble_temp_score REAL,
            erp_spread REAL,
            growth_vs_value_20d REAL
        );
        CREATE TABLE dragon_tiger_pit (
            symbol TEXT,
            trade_date TEXT,
            net_buy REAL,
            turnover_pct REAL,
            reason TEXT,
            interpretation TEXT
        );
        CREATE TABLE pattern_events_pit (
            symbol TEXT,
            trade_date TEXT,
            pattern_id TEXT,
            category TEXT,
            direction TEXT,
            chip_profit_frac REAL,
            chip_conc90 REAL,
            details_json TEXT
        );
        CREATE TABLE pattern_probability_cards (
            pattern_id TEXT PRIMARY KEY,
            pattern_name TEXT,
            sample_count INTEGER,
            win_rate_20d REAL,
            win_rate_60d REAL,
            barrier_success_prob REAL,
            barrier_fail_prob REAL,
            oos_stability_pass INTEGER
        );
        CREATE TABLE waves_dual_level (
            symbol TEXT,
            level TEXT,
            direction TEXT,
            t_start TEXT,
            t_end TEXT,
            trading_days INTEGER,
            start_price REAL,
            end_price REAL,
            ret_total REAL,
            ret_market_beta REAL,
            ret_industry_beta REAL,
            ret_alpha REAL,
            regime_at_start TEXT,
            era_id TEXT,
            dominant_drivers_json TEXT,
            capital_type TEXT,
            is_signal_led INTEGER,
            confidence REAL
        );
        CREATE VIEW stock_universe AS
            SELECT symbol, name, board_type, sector_sw1, tag FROM dim_assets WHERE asset_type='stock';
        CREATE VIEW stock_daily_bars AS
            SELECT symbol, trade_date, open, high, low, close, close AS close_qfq, volume,
                   turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm, is_st
            FROM bars_daily_raw WHERE asset_type='stock';
        CREATE VIEW financials_pit AS
            SELECT symbol, business_date AS stat_date, available_at, report_type, roe_avg,
                   yoy_ni, eps_ttm, cash_div_ps, forecast_type, forecast_chg_up
            FROM financial_records_pit;
        CREATE VIEW holder_count_pit AS
            SELECT symbol, business_date AS stat_date, available_at, holder_count,
                   holder_chg_pct, avg_shares
            FROM holders_events_pit WHERE record_type='holder_count';
        """)

    conn.executemany(
        "INSERT INTO dim_assets(symbol, code, name, asset_type, exchange, board_type, sector_sw1, sector_sw2, is_st, tag) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "002290.SZ",
                "002290",
                "禾盛新材",
                "stock",
                "SZ",
                "MAIN",
                "家用电器",
                "家电零部件Ⅱ",
                0,
                "",
            ),
            (
                "603682.SH",
                "603682",
                "锦和商管",
                "stock",
                "SH",
                "MAIN",
                "商贸零售",
                "一般零售",
                0,
                "",
            ),
            (
                "301529.SZ",
                "301529",
                "福赛科技",
                "stock",
                "SZ",
                "CHINEXT",
                "汽车",
                "汽车零部件",
                0,
                "",
            ),
            (
                "301550.SZ",
                "301550",
                "斯菱智驱",
                "stock",
                "SZ",
                "CHINEXT",
                "汽车",
                "汽车零部件",
                0,
                "",
            ),
            (
                "301575.SZ",
                "301575",
                "艾芬达",
                "stock",
                "SZ",
                "CHINEXT",
                "轻工制造",
                "家居用品",
                0,
                "",
            ),
        ],
    )

    conn.executemany(
        "INSERT INTO veto_flags_daily(symbol, trade_date, available_at, pit_basis, is_vetoed, veto_reasons_json, source) VALUES (?,?,?,?,?,?,?)",
        [
            ("002290.SZ", "2026-12-21", "2026-12-21", "exchange_close", 0, "[]", "mock"),
            (
                "603682.SH",
                "2026-12-21",
                "2026-12-21",
                "exchange_close",
                1,
                '["商誉及业绩亏损预警"]',
                "mock",
            ),
        ],
    )

    # S1: 禾盛新材 2025 audited revenue = 7883万 (0.7883亿) to verify 1.5亿 vs 7883万 (1.90x) L0 mismatch!
    conn.executemany(
        """
        INSERT INTO financial_records_pit(
            symbol, business_date, available_at, pit_basis, report_type, metric_key,
            value_num, roe_avg, net_profit, yoy_ni, raw_json, source
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (
                "002290.SZ",
                "2025-12-31",
                "2026-04-20",
                "official_release",
                "profit",
                "summary",
                9500000.0,
                0.082,
                9500000.0,
                -0.091,
                json.dumps(
                    {
                        "revenue": 78830000.0,
                        "parent_netprofit": 9500000.0,
                        "weightavg_roe_pct": 8.2,
                        "yoy_ni_pct": -9.1,
                        "qdate": "2025Q4",
                    }
                ),
                "pit_audited",
            ),
            (
                "603682.SH",
                "2026-09-30",
                "2026-10-30",
                "official_release",
                "profit",
                "summary",
                -42000000.0,
                -0.065,
                -42000000.0,
                -1.85,
                json.dumps(
                    {
                        "revenue": 420000000.0,
                        "parent_netprofit": -42000000.0,
                        "weightavg_roe_pct": -6.5,
                        "yoy_ni_pct": -185.0,
                        "qdate": "2026Q3",
                    }
                ),
                "pit_audited",
            ),
        ],
    )

    conn.execute(
        "INSERT INTO holders_events_pit(symbol, business_date, available_at, record_type, holder_name, holder_count, holder_chg_pct, avg_shares, hold_ratio_pct) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            "002290.SZ",
            "2026-06-30",
            "2026-08-25",
            "holder_count",
            "__ALL__",
            26541.0,
            48.2,
            9350.0,
            None,
        ),
    )

    conn.execute(
        "INSERT INTO market_regime_daily VALUES ('2026-12-21', 'range', 55.0, 'neutral', 62.0, 48.0, 3.2, 1.5)"
    )

    # 30 days of bars for 002290.SZ, 603682.SH, and MU.US + SW1 电子
    for i in range(30):
        dt = f"2026-11-{i + 1:02d}"
        conn.execute(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "002290.SZ",
                dt,
                "stock",
                20.0,
                21.0,
                19.5,
                20.0 + i * 0.1,
                1e6,
                2.5,
                1.2,
                32.0,
                3.8,
                4.1,
                0,
            ),
        )
        conn.execute(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "603682.SH",
                dt,
                "stock",
                5.0,
                5.2,
                4.8,
                5.0 - i * 0.02,
                5e5,
                1.1,
                -0.8,
                -15.0,
                2.2,
                3.1,
                0,
            ),
        )
        conn.execute(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "MU.US",
                dt,
                "us_stock",
                100.0,
                105.0,
                99.0,
                100.0 + i * 0.8,
                2e7,
                0.0,
                4.6 if i == 29 else 0.5,
                18.0,
                2.4,
                3.5,
                0,
            ),
        )
        conn.execute(
            "INSERT INTO index_daily_bars VALUES ('801080.SI', '电子', 'sw1', ?, ?)",
            (dt, 4000.0 + i * 25.0),
        )

    conn.commit()
    conn.close()
    return root


def _build_test_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_pit_lake: bool = True,
    seed_legacy_dossier: bool = False,
) -> tuple[TestClient, SimpleNamespace]:
    if with_pit_lake:
        lake_root = _create_mock_pit_lake(tmp_path / "pit_lake")
        monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake_root))
    else:
        monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(tmp_path / "missing_workdisk_lake"))

    store = Store(tmp_path / "account_root")
    research = SimpleNamespace(store=store)
    research.dossiers = DossierService(research)
    research.frameworks = FrameworkService(research, store.root / "frameworks")

    if seed_legacy_dossier:
        created_dos = research.dossiers.create(
            {
                "title": "贵州茅台老档案",
                "subject": {"kind": "company", "key": "600519.SH", "label": "贵州茅台"},
                "idempotency_key": "legacy-dos-0001",
            }
        )
        research.dossiers.add_record(
            created_dos["id"],
            {
                "expected_revision": created_dos["revision"],
                "idempotency_key": "legacy-rec-0001",
                "kind": "opinion",
                "title": "批价企稳回升",
                "body": "飞天散瓶批价稳在2200元以上",
                "reason": "渠道批价跟踪验证",
                "state": "open",
                "watch_until": "2026-06-30T00:00:00Z",
                "evidence_ids": [],
            },
        )

    research.logic = LogicService(research, store.root / "logic")

    app = FastAPI()

    @app.exception_handler(StoreError)
    async def _store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    app.state.research = research
    app.include_router(logic_router)
    app.include_router(asset_router)
    return TestClient(app), research


def test_bootstrap_tables_frameworks_starters_and_legacy_dossier_migration(tmp_path, monkeypatch):
    client, research = _build_test_app(tmp_path, monkeypatch, seed_legacy_dossier=True)

    # Trigger bootstrap via GET /themes
    resp = client.get("/api/research/logic/themes")
    assert resp.status_code == 200
    items = resp.json()["items"]
    slugs = {item["slug"] for item in items}

    # All 11 builtin frameworks + 2 starter themes mounted
    assert {
        "gold",
        "dollar",
        "ai-economy",
        "bond-framework",
        "elnino",
        "fund-track-selection",
        "memory-chips-60",
        "inference-chips-42",
        "model-hardware-chain",
        "gold-cycle",
        "ainvest",
        "semi-memory",
        "humanoid-robot",
    }.issubset(slugs)

    # Verify all 6 SQLite tables + WAL mode
    db_path = research.store.root / "logic" / "logic.sqlite3"
    assert db_path.is_file()
    conn = sqlite3.connect(str(db_path))
    journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert journal_mode.lower() == "wal"
    tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    conn.close()
    assert {
        "logic_themes",
        "logic_entities",
        "logic_claims",
        "logic_intake_batches",
        "logic_source_credits",
        "logic_event_windows",
    }.issubset(tables)

    # Legacy dossier migrated idempotently with watch_until -> verify_deadline
    ent_resp = client.get("/api/research/logic/entities/600519.SH")
    assert ent_resp.status_code == 200
    detail = ent_resp.json()
    assert detail["entity"]["name"] == "贵州茅台"
    assert detail["entity"]["legacy_dossier_id"] is not None
    assert any(c["verify_deadline"] == "2026-06-30" for c in detail["claims"])

    # Re-running bootstrap does not duplicate migrated records or starter themes
    research.logic._bootstrapped = False
    research.logic.ensure_bootstrapped()
    ent_resp2 = client.get("/api/research/logic/entities/600519.SH")
    assert len(ent_resp2.json()["claims"]) == len(detail["claims"])


def test_user_action_header_403_guard_and_optimistic_locking(tmp_path, monkeypatch):
    client, _ = _build_test_app(tmp_path, monkeypatch)

    # Missing X-Research-User-Action returns 403 on all mutating routes
    r1 = client.post(
        "/api/research/logic/themes",
        json={"slug": "commercial-space", "name": "商业航天", "domain": "industry"},
    )
    assert r1.status_code == 403
    assert r1.json()["error"]["code"] == "explicit_user_action_required"

    r2 = client.post(
        "/api/research/logic/entities",
        json={"symbol": "002290", "name": "禾盛新材"},
    )
    assert r2.status_code == 403

    r3 = client.put(
        "/api/research/logic/entities/002290.SZ/resonance",
        json={"overrides": {"fundamental": {"stance": "bullish", "note": "test"}}},
    )
    assert r3.status_code == 403

    r4 = client.post(
        "/api/research/logic/intake/analyze",
        data={"text": "测试文本"},
    )
    assert r4.status_code == 403

    # With header -> succeeds
    ok = client.post(
        "/api/research/logic/themes",
        headers=USER_ACTION_HEADERS,
        json={"slug": "commercial-space", "name": "商业航天", "domain": "industry"},
    )
    assert ok.status_code == 201
    rev1 = ok.json()["revision"]
    assert rev1 == 1

    # Optimistic lock succeeds with matching revision, fails 409 on stale revision
    patched = client.patch(
        "/api/research/logic/themes/commercial-space",
        headers=USER_ACTION_HEADERS,
        json={"expected_revision": 1, "beta_stage": "startup"},
    )
    assert patched.status_code == 200
    assert patched.json()["revision"] == 2

    stale = client.patch(
        "/api/research/logic/themes/commercial-space",
        headers=USER_ACTION_HEADERS,
        json={"expected_revision": 1, "beta_stage": "resonance"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "logic_revision_conflict"


def test_pptx_and_zip_parser_and_security_guards():
    # 1. Valid PPTX with slides, tables, and speaker notes
    pptx_bytes = _build_pptx_bytes(
        [
            (
                "Agentic AI 算力爆发\n去年营收1.5亿",
                [["指标", "数值"], ["PE", "30x"]],
                "备注：8-9月第三次增资并表",
            ),
            ("11月大厂意向订单落地", None, None),
        ]
    )
    parsed = parse_pptx_bytes(pptx_bytes, "sample.pptx")
    assert parsed.page_count == 2
    assert "[Slide 1]" in parsed.text
    assert "[Slide 1 Notes]" in parsed.text
    assert "8-9月第三次增资并表" in parsed.text
    assert "PE | 30x" in parsed.text

    # 2. Path traversal blocked
    bad_trav = io.BytesIO()
    with zipfile.ZipFile(bad_trav, "w") as zf:
        zf.writestr("../escape.txt", b"boom")
    with pytest.raises(StoreError) as exc_trav:
        parse_zip_archive(bad_trav.getvalue(), "evil.zip")
    assert exc_trav.value.code == "logic_intake_path_traversal"

    # 3. Symlink entry blocked
    bad_sym = io.BytesIO()
    with zipfile.ZipFile(bad_sym, "w") as zf:
        info = zipfile.ZipInfo("link.txt")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, b"/etc/passwd")
    with pytest.raises(StoreError) as exc_sym:
        parse_zip_archive(bad_sym.getvalue(), "sym.zip")
    assert exc_sym.value.code == "logic_intake_symlink_blocked"

    # 4. >100 items blocked
    many_zip = io.BytesIO()
    with zipfile.ZipFile(many_zip, "w") as zf:
        for i in range(105):
            zf.writestr(f"doc_{i}.txt", b"hello")
    with pytest.raises(StoreError) as exc_many:
        parse_zip_archive(many_zip.getvalue(), "many.zip")
    assert exc_many.value.code == "logic_intake_zip_too_many_items"

    # 5. Zip bomb (>20 MiB single entry compressed tiny) blocked
    bomb_zip = io.BytesIO()
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("huge.txt", b"A" * (21 * 1024 * 1024))
    with pytest.raises(StoreError) as exc_bomb:
        parse_zip_archive(bomb_zip.getvalue(), "bomb.zip")
    assert exc_bomb.value.code in {"logic_intake_file_too_large", "logic_intake_zip_bomb"}


def test_s1_hesheng_trilogy_l0_mismatch_fake_underval_diff_and_pit_enrichment(
    tmp_path, monkeypatch
):
    client, _ = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)

    # Step 1: 2026-05-20 PPTX for 禾盛新材 (002290.SZ)
    pptx_v1 = _build_pptx_bytes(
        [
            (
                (
                    "禾盛新材（002290.SZ）重大&牛股推荐 2026-05-20\n"
                    "行业趋势：Agentic AI 时代推理算力与硬件需求全面爆发。\n"
                    "个股测算：子公司去年实现1.5亿收入，尚无意向订单，拟增资持股17%，对标15x PS目标市值。\n"
                    "现价40元，2027年预计营收10亿。"
                ),
                None,
                "关键节点：8-9月第三次增资并表；11月大厂意向订单落地。",
            )
        ]
    )
    r_v1 = client.post(
        "/api/research/logic/intake/analyze",
        headers=USER_ACTION_HEADERS,
        files={
            "file": (
                "禾盛新材重大&牛股推荐-20260520.pptx",
                pptx_v1,
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
        data={
            "source_label": "某券商电子团队",
            "evidence_tier": "L2",
            "target_theme_slug": "ai-economy",
        },
    )
    assert r_v1.status_code == 201
    b1 = r_v1.json()
    assert b1["target_symbol"] == "002290.SZ"
    assert b1["doc_date"] == "2026-05-20"
    # Industry vs company multiplier separation
    assert len(b1["separation"]["industry_logic"]) >= 1
    assert len(b1["separation"]["fragile_multipliers"]) >= 2
    assert b1["separation"]["multiplier_risk_level"] == "danger"
    # L0 crosscheck detects 1.5亿 vs 0.7883亿 (~1.90x > 1.35x)
    danger_l0 = [
        c
        for c in b1["l0_crosscheck"]
        if c["field"].startswith("revenue:") and c["severity"] == "danger"
    ]
    assert len(danger_l0) == 1
    assert danger_l0[0]["ratio"] >= 1.85
    # Dated milestones extracted (2026-09-30 & 2026-11-30)
    deadlines = {
        item.get("verify_deadline") for item in b1["proposed_items"] if item.get("verify_deadline")
    }
    assert "2026-09-30" in deadlines
    assert "2026-11-30" in deadlines

    # Commit v1
    c1 = client.post(
        f"/api/research/logic/intake/{b1['id']}/commit",
        headers=USER_ACTION_HEADERS,
        json={"target_name": "禾盛新材"},
    )
    assert c1.status_code == 200
    assert c1.json()["review_status"] == "committed"

    # Step 2: 2026-07-29 PPTX — price halved (40 -> 20, -50%) while forward revenue unchanged (10亿, 0%)
    pptx_v2 = _build_pptx_bytes(
        [
            (
                (
                    "禾盛新材26H1点评 2026-07-29\n"
                    "现价20元，股价腰斩后PS不到2x，严重低估进入左侧区间。\n"
                    "维持2027年预计营收10亿假设不变。"
                ),
                None,
                None,
            )
        ]
    )
    r_v2 = client.post(
        "/api/research/logic/intake/analyze",
        headers=USER_ACTION_HEADERS,
        files={
            "file": (
                "禾盛新材26H1点评-20260729.pptx",
                pptx_v2,
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
        data={"source_label": "某券商电子团队"},
    )
    assert r_v2.status_code == 201
    b2 = r_v2.json()
    assert b2["version_diff"]["fake_undervaluation_flag"] is True
    assert b2["version_diff"]["price_chg_pct"] == -50.0
    assert b2["version_diff"]["rev_assumption_chg_pct"] == 0.0

    # Step 3: Set entity verdict & sync 7D resonance, then verify asset pit-insights enrichment
    patch_ent = client.patch(
        "/api/research/logic/entities/002290.SZ",
        headers=USER_ACTION_HEADERS,
        json={
            "lifecycle_stage": "beta_trade_only",
            "verdict_tier": "beta_flawed",
        },
    )
    assert patch_ent.status_code == 200

    res_put = client.put(
        "/api/research/logic/entities/002290.SZ/resonance",
        headers=USER_ACTION_HEADERS,
        json={
            "overrides": {
                "fundamental": {
                    "stance": "bearish",
                    "note": "主业增速一般，AI业务未并表",
                    "score": 32,
                },
                "sentiment": {"stance": "bullish", "note": "跟随算力主线Beta弹性", "score": 76},
            }
        },
    )
    assert res_put.status_code == 200
    assert res_put.json()["seven_dim_resonance"]["dimensions"]["fundamental"]["overridden"] is True

    pit_ins = client.get("/api/research/assets/pit-insights?asset=002290.SZ")
    assert pit_ins.status_code == 200
    ins_data = pit_ins.json()
    assert ins_data["wiki_era_slot"]["status"] == "linked"
    assert ins_data["wiki_era_slot"]["lifecycle_stage"] == "beta_trade_only"
    assert ins_data["wiki_era_slot"]["primary_theme_slug"] == "ai-economy"
    assert ins_data["seven_dim_resonance"]["dimensions"]["fundamental"]["stance"] == "bearish"
    assert (
        ins_data["seven_dim_resonance"]["dimensions"]["fundamental"]["source"] == "logic_override"
    )
    assert ins_data["logic_resonance_overrides"]["fundamental"]["score"] == 32


def test_s2_semi_memory_theme_global_anchors_and_event_window(tmp_path, monkeypatch):
    client, _ = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)

    resp = client.get("/api/research/logic/themes/semi-memory")
    assert resp.status_code == 200
    data = resp.json()
    assert "PB历史分位" in data["theme"]["valuation_anchor"]
    assert "禁用低PE" in data["theme"]["forbidden_anchor"]

    anchors_by_sym = {a["symbol"]: a for a in data["global_anchor_quotes"]}
    assert anchors_by_sym["MU.US"]["status"] == "live"
    assert anchors_by_sym["MU.US"]["source"] == "pit_lake"
    assert anchors_by_sym["000660.KS"]["status"] == "manual_only"
    assert anchors_by_sym["000660.KS"]["source"] == "manual_only"

    # SW1 momentum live & gsdatabase honestly degraded
    assert data["industry_metrics"]["sw1_momentum"][0]["name"] == "电子"
    assert data["industry_metrics"]["sw1_momentum"][0]["status"] == "live"
    assert data["industry_metrics"]["gs_crowding"]["status"] == "unavailable"

    # Pulse contains seeded 2027-01-31 inventory event window + MU.US global anchor alert (+4.6%)
    pulse = client.get("/api/research/logic/pulse").json()
    assert any("800亿+存货" in ev["title"] for ev in pulse["event_windows"])
    assert any(
        a["alert_type"] == "global_anchor_move" and a["symbol"] == "MU.US"
        for a in pulse["watchlist_alerts"]
    )


def test_s3_humanoid_robot_cross_source_conflict_and_resolution(tmp_path, monkeypatch):
    client, _ = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)

    # Report 1: 丁柔茵团队 bullish on 福赛科技 (301529.SZ)
    r1 = client.post(
        "/api/research/logic/intake/analyze",
        headers=USER_ACTION_HEADERS,
        data={
            "title": "机器人产业链周报-20261213",
            "text": "强烈推荐福赛科技（301529.SZ），人形机器人定点核心标的，空间大、弹性大，看好主升浪。",
            "source_label": "丁柔茵团队",
            "target_theme_slug": "humanoid-robot",
            "doc_date": "2026-12-13",
        },
    )
    assert r1.status_code == 201
    b1 = r1.json()
    c1 = client.post(
        f"/api/research/logic/intake/{b1['id']}/commit",
        headers=USER_ACTION_HEADERS,
        json={"target_name": "福赛科技"},
    )
    assert c1.status_code == 200

    # Report 2: 倪文凡团队 bearish on 福赛科技 (301529.SZ)
    r2 = client.post(
        "/api/research/logic/intake/analyze",
        headers=USER_ACTION_HEADERS,
        data={
            "title": "机器人降温警示-20261213",
            "text": "警惕福赛科技（301529.SZ）估值高估无空间，板块顶部确认，建议回避减持排除。",
            "source_label": "倪文凡团队",
            "target_theme_slug": "humanoid-robot",
            "doc_date": "2026-12-13",
        },
    )
    assert r2.status_code == 201
    b2 = r2.json()
    assert len(b2["detected_conflicts"]) >= 1
    assert b2["detected_conflicts"][0]["existing_stance"] == "bullish"
    assert b2["detected_conflicts"][0]["new_stance"] == "bearish"

    c2 = client.post(
        f"/api/research/logic/intake/{b2['id']}/commit",
        headers=USER_ACTION_HEADERS,
        json={},
    )
    assert c2.status_code == 200

    # Appears in pulse.conflicts
    pulse = client.get("/api/research/logic/pulse").json()
    assert pulse["kpis"]["conflict_count"] >= 1
    conflict = pulse["conflicts"][0]
    assert len(conflict["bullish_claims"]) >= 1
    assert len(conflict["bearish_claims"]) >= 1

    # Adjudicate conflict -> resolves group & updates source credits
    bear_claim_id = conflict["bearish_claims"][0]["id"]
    res_patch = client.patch(
        f"/api/research/logic/claims/{bear_claim_id}",
        headers=USER_ACTION_HEADERS,
        json={
            "status": "supported",
            "conflict_resolved": True,
            "resolution_note": "核验公告与订单进度后采信谨慎视角",
        },
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["conflict_resolved"] is True

    pulse_after = client.get("/api/research/logic/pulse").json()
    assert pulse_after["kpis"]["conflict_count"] == 0

    sources = {s["name"]: s for s in client.get("/api/research/logic/sources").json()["items"]}
    assert sources["倪文凡团队"]["claims_supported"] == 1


def test_s4_aifenda_watchlist_dormant_triggered_and_promote(tmp_path, monkeypatch):
    client, _ = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)

    created = client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={
            "symbol": "301575",
            "name": "艾芬达",
            "primary_theme_slug": "humanoid-robot",
            "lifecycle_stage": "watchlist_dormant",
            "watchlist_rules": {
                "footprints": ["跨界机器人概念"],
                "event_trigger": "大厂合作公告",
                "volume_trigger": "放量突破年线",
                "event_hit": False,
                "volume_hit": False,
            },
        },
    )
    assert created.status_code == 201
    ent = created.json()
    assert ent["symbol"] == "301575.SZ"
    assert ent["watchlist_rules"]["short_term_only"] is True

    # Add a claim before promotion to prove zero data loss on promotion
    clm = client.post(
        "/api/research/logic/claims",
        headers=USER_ACTION_HEADERS,
        json={
            "target_kind": "entity",
            "target_id": ent["id"],
            "claim_kind": "catalyst",
            "evidence_tier": "L2",
            "stance": "bullish",
            "title": "跨界合作传闻跟踪",
        },
    )
    assert clm.status_code == 201

    # Hit both event + volume triggers -> auto-awakens to watchlist_triggered & shows in pulse
    awaken = client.patch(
        f"/api/research/logic/entities/{ent['id']}",
        headers=USER_ACTION_HEADERS,
        json={
            "expected_revision": ent["revision"],
            "watchlist_rules": {
                **ent["watchlist_rules"],
                "event_hit": True,
                "volume_hit": True,
            },
        },
    )
    assert awaken.status_code == 200
    assert awaken.json()["lifecycle_stage"] == "watchlist_triggered"

    pulse = client.get("/api/research/logic/pulse").json()
    assert any(
        a["alert_type"] == "watchlist_entity" and a["symbol"] == "301575.SZ"
        for a in pulse["watchlist_alerts"]
    )

    # Promote to tracking -> same entity ID and claim preserved
    promoted = client.patch(
        f"/api/research/logic/entities/{ent['id']}",
        headers=USER_ACTION_HEADERS,
        json={
            "expected_revision": awaken.json()["revision"],
            "lifecycle_stage": "tracking",
        },
    )
    assert promoted.status_code == 200
    assert promoted.json()["id"] == ent["id"]
    detail = client.get(f"/api/research/logic/entities/{ent['id']}").json()
    assert len(detail["claims"]) == 1


def test_s5_jinhe_forensic_scan_hard_clauses_and_compliance_block(tmp_path, monkeypatch):
    client, _ = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)

    created = client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={"symbol": "603682.SH", "name": "锦和商管"},
    )
    assert created.status_code == 201

    scan = client.post(
        "/api/research/logic/entities/603682.SH/forensic-scan",
        headers=USER_ACTION_HEADERS,
        json={
            "extra_text": (
                "大股东明确承诺36个月不注入资产；前期存在清仓式分红抽血，"
                "控股股东将股权质押给小贷公司，同时存在关联方受让老股、关联采购及体外不并表问题。"
            ),
            "auto_update_entity": True,
        },
    )
    assert scan.status_code == 200
    report = scan.json()
    assert report["compliance_block"] is True
    assert report["recommended_verdict_tier"] == "high_risk_blocked"
    assert report["recommended_lifecycle_stage"] == "blocked_refuted"
    l2 = report["forensic_layer2"]
    for key in (
        "no_injection_36m",
        "cash_dividend_drain",
        "pledge_microfinance",
        "old_share_cashout",
        "related_party_procurement",
        "non_consolidation",
        "profit_loss_quality",
    ):
        assert l2[key]["status"] == "danger"

    # Switch to blocked_refuted and confirm asset pit-insights reflects compliance block
    client.patch(
        "/api/research/logic/entities/603682.SH",
        headers=USER_ACTION_HEADERS,
        json={"lifecycle_stage": "blocked_refuted", "verdict_tier": "high_risk_blocked"},
    )
    ins = client.get("/api/research/assets/pit-insights?asset=603682.SH").json()
    assert ins["wiki_era_slot"]["status"] == "linked"
    assert ins["wiki_era_slot"]["compliance_block"] is True
    assert ins["wiki_era_slot"]["lifecycle_stage"] == "blocked_refuted"


def test_zip_batch_intake_harness_apply_and_workdisk_absent_fallback(tmp_path, monkeypatch):
    # WorkDisk / PIT lake completely absent -> graceful degradation everywhere
    client, _ = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)

    # 1. Theme view degrades honestly without crashing
    th = client.get("/api/research/logic/themes/semi-memory")
    assert th.status_code == 200
    anchors = {a["symbol"]: a for a in th.json()["global_anchor_quotes"]}
    assert anchors["MU.US"]["status"] == "unavailable"
    assert anchors["000660.KS"]["status"] == "manual_only"

    # 2. ZIP batch intake with 1 pptx + 1 txt
    pptx = _build_pptx_bytes(
        [("禾盛新材 002290.SZ 去年营收1.5亿，存在36个月不注入硬条款", None, None)]
    )
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("report1.pptx", pptx)
        zf.writestr("notes.txt", "存储模组厂2027年1月抛售存货窗口，警惕价格回调".encode())
        zf.writestr("__MACOSX/._report1.pptx", b"junk")

    zresp = client.post(
        "/api/research/logic/intake/analyze",
        headers=USER_ACTION_HEADERS,
        files={"file": ("batch.zip", zbuf.getvalue(), "application/zip")},
        data={"source_label": "批量投料包"},
    )
    assert zresp.status_code == 201
    zdata = zresp.json()
    assert zdata["input_type"] == "zip_parent"
    assert len(zdata["children"]) == 2
    child_pptx = next(c for c in zdata["children"] if c["input_type"] == "pptx")
    # Without PIT lake, L0 crosscheck honestly degrades to L0_UNVERIFIED
    assert any(c.get("status") == "L0_UNVERIFIED" for c in child_pptx["l0_crosscheck"])
    assert any(i["claim_kind"] == "hard_clause" for i in child_pptx["proposed_items"])

    # 3. Harness structured apply adds proposed items + entity red_team_questions
    client.post(
        "/api/research/logic/entities",
        headers=USER_ACTION_HEADERS,
        json={"symbol": "002290.SZ", "name": "禾盛新材"},
    )
    hresp = client.post(
        f"/api/research/logic/intake/{child_pptx['id']}/harness-apply",
        headers=USER_ACTION_HEADERS,
        json={
            "perspective": "value-defense",
            "markdown": (
                "投委会精拆结果：\n```json\n"
                + json.dumps(
                    {
                        "proposed_items": [
                            {
                                "title": "红队做空核查：应收账款周转天数异常",
                                "claim_kind": "risk",
                                "stance": "bearish",
                            }
                        ],
                        "red_team_questions": [
                            {"question": "子公司大客户真实回款周期是多少？", "category": "forensic"}
                        ],
                    },
                    ensure_ascii=False,
                )
                + "\n```"
            ),
        },
    )
    assert hresp.status_code == 200
    assert hresp.json()["added_items"] == 1
    assert hresp.json()["added_questions"] == 1
    ent_detail = client.get("/api/research/logic/entities/002290.SZ").json()
    assert any("回款周期" in q["question"] for q in ent_detail["red_team_questions"])


def test_asset_promotion_retry_authorization_and_transaction(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from app.research_web.logic.models import ClaimCreate, ClaimPatch

    _, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    svc = research.logic
    entity = svc.store.ensure_entity("600519.SH")
    body = ClaimCreate(
        target_kind="entity",
        target_id=entity["id"],
        title="初稿",
        body="原文",
        intake_batch_id="note-a",
    )
    ref = {
        "scope": "issuer",
        "issuer_id": "company",
        "security_id": "security",
        "fund_id": None,
        "reference_version": "v1",
        "match_status": "matched",
    }
    calls = []

    def authorize(space):
        calls.append(space)
        return True

    def promote(request=body, scope=ref, space="a", auth=authorize):
        return svc.create_asset_claim(
            request,
            account_root=tmp_path / "account_root",
            asset_scope=scope,
            space_id=space,
            authorize=auth,
        )

    original = svc.store._insert_claim_in_tx

    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise sqlite3.OperationalError("before commit")

    with monkeypatch.context() as m:
        m.setattr(svc.store, "_insert_claim_in_tx", fail)
        with pytest.raises(StoreError) as err:
            promote()
        assert err.value.status == 503
    assert svc.store.list_claims() == []
    first = promote()  # caller loses the successful response before writing its reference
    assert svc.store.list_claims() == []
    with pytest.raises(StoreError) as err:
        svc.update_claim(first["id"], ClaimPatch(body="blocked"))
    assert err.value.status == 404
    svc.access_asset_claim(
        first["id"],
        body,
        asset_scope=ref,
        space_id="a",
        authorize=authorize,
        account_root=tmp_path / "account_root",
        patch=ClaimPatch(body="研究员修订"),
    )
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda _: promote(), range(8)))
    assert len(calls) == 11 and {r["id"] for r in rows} == {first["id"]}
    assert all(r["body"] == "研究员修订" for r in rows)
    assert svc.store.list_claims() == []
    for args, status in [
        ({"auth": lambda _: False}, 403),
        ({"scope": dict(ref, match_status="pending")}, 403),
        ({"request": body.model_copy(update={"body": "不同"})}, 409),
        ({"scope": dict(ref, reference_version="v2")}, 409),
    ]:
        with pytest.raises(StoreError) as err:
            promote(**args)
        assert err.value.status == status
    assert promote(space="b")["id"] != first["id"]
    other = LogicService(SimpleNamespace(), tmp_path / "other" / "logic")
    other.store.ensure_entity("600519.SH")
    assert (
        other.create_asset_claim(
            body,
            account_root=tmp_path / "other",
            asset_scope=ref,
            space_id="a",
            authorize=authorize,
        )["body"]
        == "原文"
    )


def test_condition_filters_future_corrections_before_limit(tmp_path, monkeypatch):
    _, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)
    with sqlite3.connect(tmp_path / "pit_lake/lake/research.sqlite3") as conn:
        conn.executemany(
            "INSERT INTO financial_records_pit(symbol,business_date,available_at,gp_margin,source) VALUES ('002290.SZ','2025-12-31',?,?, 'pit')",
            [("2026-04-21", 0.15), ("invalid", 0.9)] + [("2099-01-01T00:00:00Z", 0.88)] * 50,
        )
    layer = research.logic.pit.get_layer1_forensic("002290.SZ")
    point = layer["financial_periods"]["2025-12-31"]
    assert point["margin_available_at"] == "2026-04-21" and point["gross_margin_pct"] == 15


def test_condition_correction_and_human_review(tmp_path, monkeypatch):
    client, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    svc = research.logic
    svc.ensure_bootstrapped()
    entity = svc.store.ensure_entity("600519.SH")
    claim = svc.store.create_claim(
        {
            "target_kind": "entity",
            "target_id": entity["id"],
            "title": "利润改善",
            "body": "原判断",
            "verify_metric": "gross_margin_two_increases",
            "status": "supported",
        }
    )
    periods = {
        day: {"gross_margin_pct": val, "margin_source": "pit", "margin_available_at": "2025-12-01"}
        for day, val in [("2025-03-31", 10), ("2025-06-30", 11), ("2025-09-30", 12)]
    }
    monkeypatch.setattr(
        svc.pit, "get_layer1_forensic", lambda _: {"available": True, "financial_periods": periods}
    )
    path = "/api/research/logic/claims/" + claim["id"]

    def check():
        return client.post(path + "/condition", headers=USER_ACTION_HEADERS).json()

    def review(row, decision, **values):
        return client.post(
            path + "/review",
            headers=USER_ACTION_HEADERS,
            json=dict(
                expected_version=row["review_version"],
                decision=decision,
                reason="核实口径",
                **values,
            ),
        )

    assert client.post(path + "/condition").status_code == 403
    a = check()
    assert a["condition"]["observation"]["result"] == "met" and a["needs_review"]
    assert (
        client.patch(path, json={"status": "refuted"}, headers=USER_ACTION_HEADERS).status_code
        == 409
    )
    assert review(a, "maintain").status_code == 200
    assert not check()["needs_review"]
    periods["2025-09-30"].update(gross_margin_pct=9, margin_available_at="2025-12-02")
    b = check()
    assert b["needs_review"] and b["body"] == "原判断" and b["status"] == "supported"
    obs = b["condition"]["observation"]
    assert obs["result"] == "unmet" and obs["support"] and obs["opposition"]
    assert review(a, "withdraw").status_code == 409
    assert review(b, "revise", revised_body="修订判断").json()["body"] == "修订判断"
    periods["2025-09-30"]["margin_available_at"] = "2099-01-01T08:00:00+08:00"
    future = check()["condition"]["observation"]
    assert future["result"] == "insufficient" and future["points"][-1]["value"] is None
    del periods["2025-06-30"]
    c = check()
    assert c["condition"]["observation"]["result"] == "insufficient"
    assert c["condition"]["superseded"][-1]["observation"] == future
    result = review(c, "withdraw").json()
    assert result["status"] == "dismissed" and len(result["condition"]["history"]) == 3


def test_asset_note_real_logic_retry_and_space_isolation(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import Mock

    from app.research_web.asset_scope import promote_asset_note
    from app.research_web.logic.models import ClaimCreate, ClaimPatch
    from tests.research_web.test_asset_workspace import mapped

    store = Store(tmp_path)
    logic = LogicService(SimpleNamespace(), tmp_path / "logic")
    note = {"id": "n", "asset": "600519.SH", "text": "sample"}
    store.data["asset_notes"]["n"] = note
    store.save()
    spaces = {"one", "two"}

    def promote(space="one", scope="issuer"):
        return promote_asset_note(
            store,
            logic,
            "n",
            space_id=space,
            authorize=lambda current: current in spaces,
            resolve=lambda _, symbol, kind: mapped(symbol, kind),
            confirmed=True,
            scope=scope,
        )

    with pytest.raises(StoreError) as exc:
        promote()
    assert exc.value.status == 404
    entity = logic.store.ensure_entity(note["asset"])
    with monkeypatch.context() as patch:
        patch.setattr(store, "save", Mock(side_effect=OSError("lost writeback")))
        with pytest.raises(OSError, match="lost writeback"):
            promote()
    assert "n" not in store.data["asset_claim_links"]["one"]
    assert logic.store.list_claims() == []
    original = ClaimCreate(
        target_kind="entity",
        target_id=note["asset"],
        title="sample",
        body="sample",
        source_type="internal",
        source_label="资产观察笔记",
        intake_batch_id="n",
    )
    ref = mapped(note["asset"], "issuer").model_dump(mode="json")
    claim = logic.create_asset_claim(
        original,
        account_root=store.root,
        asset_scope=ref,
        space_id="one",
        authorize=spaces.__contains__,
    )
    assert claim["target_id"] == entity["id"]

    def access(space="one", patch=None):
        return logic.access_asset_claim(
            claim["id"],
            original,
            asset_scope=ref,
            space_id=space,
            authorize=spaces.__contains__,
            account_root=store.root,
            patch=patch,
        )

    access(patch=ClaimPatch(body="edited"))
    with ThreadPoolExecutor(4) as pool:
        links = list(pool.map(lambda _: promote(), range(8)))
    assert {link["claim_id"] for link in links} == {claim["id"]}
    retried = access()
    assert retried["body"] == "edited"
    assert links[0]["asset_ref"] == mapped(note["asset"], "issuer").model_dump(mode="json")

    spaces.remove("one")
    for request in (
        access,
        lambda: access(patch=ClaimPatch(body="blocked")),
        lambda: access("two"),
    ):
        with pytest.raises(StoreError) as exc:
            request()
        assert exc.value.status == 403
    with pytest.raises(StoreError) as exc:
        promote()
    assert exc.value.status == 403
    spaces.add("one")
    with pytest.raises(StoreError) as exc:
        promote(scope="security")
    assert exc.value.status == 409
    with monkeypatch.context() as patch:
        patch.setitem(note, "text", "changed")
        with pytest.raises(StoreError) as exc:
            promote()
    assert exc.value.status == 409

    other = promote("two")
    assert other["claim_id"] != claim["id"]
    saved = Store(tmp_path).data["asset_claim_links"]
    assert saved["one"]["n"] == links[0]
    assert saved["two"]["n"] == other
    assert logic.store.list_claims() == []
    assert logic.store.list_sources() == []
    assert access()["body"] == "edited"
    with pytest.raises(StoreError):
        logic.create_asset_claim(
            original,
            asset_scope=ref,
            space_id="one",
            authorize=spaces.__contains__,
            account_root=tmp_path / "other",
        )


@pytest.mark.parametrize("order", ["forward", "reverse", "boundary"])
def test_margin_conflict_at_same_instant(tmp_path, monkeypatch, order):
    from app.research_web.logic.adjudication import observation

    _, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)
    values = [("2026-04-21T00:00:00Z", 0.12), ("2026-04-21T08:00:00+08:00", 0.09)]
    if order == "reverse":
        values.reverse()
    if order == "boundary":
        values = values[1:] * 48 + values[:1]
    with sqlite3.connect(tmp_path / "pit_lake/lake/research.sqlite3") as conn:
        conn.executemany(
            "INSERT INTO financial_records_pit(symbol,business_date,available_at,gp_margin,source) VALUES ('002290.SZ','2025-12-31',?,?, 'pit')",
            values + [("2026-04-20", 0.18)],
        )
    layer = research.logic.pit.get_layer1_forensic("002290.SZ")
    point = layer["financial_periods"]["2025-12-31"]
    assert point["gross_margin_pct"] is None
    assert observation(layer)["result"] == "insufficient"


@pytest.mark.parametrize("legacy", [{}, {"pending": True}, "old"])
def test_legacy_condition_is_not_a_review(tmp_path, monkeypatch, legacy):
    _, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    svc = research.logic
    svc.ensure_bootstrapped()
    store = svc.store
    entity = store.ensure_entity("600519.SH")
    row = store.create_claim(
        {
            "target_kind": "entity",
            "target_id": entity["id"],
            "title": "old",
            "body": "v1",
            "verify_metric": "gross_margin_two_increases",
        }
    )
    with store.write_tx() as conn:
        conn.execute(
            "UPDATE logic_claims SET metrics_snapshot_json=? WHERE id=?",
            (json.dumps({"_condition": legacy}), row["id"]),
        )
    item = next(c for c in store.list_claims() if c["id"] == row["id"])
    assert not item.get("needs_review") and "condition" not in item
    assert store.update_claim(row["id"], {"body": "v2"})["body"] == "v2"
    checked = store.update_claim(
        row["id"],
        {},
        observed={
            "rule": "gross_margin_two_increases",
            "result": "insufficient",
            "points": [],
            "support": [],
            "opposition": [],
        },
    )
    assert checked["needs_review"] and checked["metrics_snapshot"]["_condition"] == legacy


@pytest.mark.parametrize(
    "sources, expected",
    [
        (("alpha", "beta"), "alpha"),
        (("beta", "alpha"), "alpha"),
        ((" ", "alpha"), "alpha"),
        ((" ", "  "), ""),
    ],
    ids=["forward", "reverse", "blank", "missing"],
)
def test_same_margin_stable_source(tmp_path, monkeypatch, sources, expected):
    _, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=True)
    with sqlite3.connect(tmp_path / "pit_lake/lake/research.sqlite3") as conn:
        conn.executemany(
            "INSERT INTO financial_records_pit(symbol,business_date,available_at,gp_margin,source) VALUES ('002290.SZ','2025-12-31','2026-04-21',0.12,?)",
            [(source,) for source in sources],
        )
    point = research.logic.pit.get_layer1_forensic("002290.SZ")["financial_periods"]["2025-12-31"]
    assert point["gross_margin_pct"] == 12
    assert point["margin_source"] == expected


def test_asset_claim_ordinary_paths_and_legacy_replay(tmp_path, monkeypatch):
    from app.research_web.logic.models import ClaimCreate
    from tests.research_web.test_asset_workspace import mapped

    client, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    logic = research.logic
    logic.ensure_bootstrapped()
    store = logic.store
    entity = store.ensure_entity("600519.SH")
    target = {"target_kind": "entity", "target_id": entity["id"]}
    body = ClaimCreate(
        **target,
        title="private-title",
        body="private-body",
        stance="bullish",
        intake_batch_id="note",
        source_label="private-source",
    )
    scope = {
        "account_root": tmp_path / "account_root",
        "asset_scope": mapped(entity["symbol"], "issuer").model_dump(mode="json"),
        "space_id": "one",
        "authorize": lambda _: True,
    }
    private = logic.create_asset_claim(body, **scope)
    cid = private["id"]
    assert not store.find_opposite_open_claims(**target, stance="bearish")
    ordinary = store.create_claim(dict(**target, title="visible", stance="bearish"))
    assert not ordinary["conflict_group_id"]
    assert [c["id"] for c in store.list_claims(**target)] == [ordinary["id"]]
    assert "private-" not in json.dumps(
        [logic.get_entity(entity["id"]), logic.get_pulse(), store.list_sources()]
    )
    path = "/api/research/logic/claims/" + cid
    assert (
        client.patch(path, headers=USER_ACTION_HEADERS, json={"body": "forbidden"}).status_code
        == 404
    )
    assert client.post(path + "/condition", headers=USER_ACTION_HEADERS).status_code == 404
    assert (
        client.post(
            path + "/review",
            headers=USER_ACTION_HEADERS,
            json={"expected_version": "a" * 64, "decision": "maintain", "reason": "no"},
        ).status_code
        == 404
    )
    journal = {"entry_id": "j", "symbol": entity["symbol"]}
    for values in ({"claim_id": cid}, {"claim_id": cid, "source_id": "src_x"}, {"source_id": cid}):
        with pytest.raises(StoreError):
            store.upsert_journal_link(dict(journal, **values))
    store.upsert_journal_link(journal)
    with store.write_tx() as conn:
        src = store._upsert_source_in_tx(conn, "private-source", inc_supported=1)
        conn.execute(
            "UPDATE logic_claims SET conflict_group_id='old', resolution_note='private-resolution' WHERE target_id=?",
            (entity["id"],),
        )
        conn.execute(
            "UPDATE logic_claims SET source_id=?, metrics_snapshot_json='{}' WHERE id=?", (src, cid)
        )
        conn.execute(
            "UPDATE logic_journal_links SET claim_id=?, source_id=? WHERE entry_id='j'", (cid, src)
        )
        conn.execute(
            "INSERT INTO logic_radar_snapshots VALUES ('rad_old','2026',?)",
            (json.dumps({"recent_claims": ["private-title"]}),),
        )
        conn.execute(
            "UPDATE logic_entities SET forensic_layer2_json=?, beta_alpha_rule_json=? WHERE id=?",
            (
                json.dumps({"note": "private-body"}),
                json.dumps({"compliance_reason": "private-title"}),
                entity["id"],
            ),
        )
    with pytest.raises(StoreError):
        logic.create_asset_claim(body, **scope)
    assert not store.list_journal_links()
    assert (
        store.update_journal_link_attribution(
            "j", stock_return_pct=1, sector_beta_pct=2, alpha_return_pct=-1
        )
        is None
    )
    for values in ({}, {"source_id": src, "entry_id": "new"}):
        with pytest.raises(StoreError):
            store.upsert_journal_link(dict(journal, **values))
    assert store.get_latest_radar_snapshot() is None
    assert "private-" not in json.dumps([logic.get_entity(entity["id"]), store.list_sources()])
    batch = store.save_intake_batch(
        {
            "title": "visible",
            "input_type": "text",
            "content_sha256": "h",
            "detected_conflicts": [{"existing_claim_id": cid, "title": "private-title"}],
            "proposed_items": [{"conflict_claim_ids": [cid]}],
        }
    )
    assert not batch["detected_conflicts"] and not batch["proposed_items"][0]["conflict_claim_ids"]
    assert not store.list_claims(**target, unresolved_conflicts_only=True)
    with pytest.raises(StoreError) as err:
        store.update_claim(
            ordinary["id"], {"conflict_resolved": True, "resolution_note": "overwrite"}
        )
    assert err.value.status == 409
    assert not store.update_claim(ordinary["id"], {"title": "public"})["resolution_note"]
    with store.read_conn() as conn:
        assert not conn.execute(
            "SELECT conflict_resolved FROM logic_claims WHERE id=?", (cid,)
        ).fetchone()[0]
    fresh = store.create_claim(dict(**target, title="fresh", stance="bullish"))
    assert "private-resolution" not in json.dumps(logic.get_entity(entity["id"]))
    assert fresh["conflict_group_id"] is None
    assert not store.find_opposite_open_claims(**target, stance="bullish")
    with store.read_conn() as conn:
        assert tuple(
            conn.execute(
                "SELECT conflict_group_id, resolution_note FROM logic_claims WHERE id=?",
                (ordinary["id"],),
            ).fetchone()
        ) == ("old", "private-resolution")
    clean = store.create_claim(dict(**target, title="clean", stance="bearish"))
    assert clean["conflict_group_id"]
    assert {row["id"] for row in store.list_claims(**target, unresolved_conflicts_only=True)} == {
        fresh["id"],
        clean["id"],
    }


def test_legacy_forensic_rescan_restores_public_compliance(tmp_path, monkeypatch):
    client, research = _build_test_app(tmp_path, monkeypatch, with_pit_lake=False)
    logic = research.logic
    logic.ensure_bootstrapped()
    store = logic.store
    entity = store.ensure_entity("600519.SH")
    target = {"target_kind": "entity", "target_id": entity["id"]}
    legacy = store.create_claim(dict(**target, title="private-text"))
    with store.write_tx() as conn:
        conn.execute("UPDATE logic_claims SET id='asset_legacy' WHERE id=?", (legacy["id"],))
        conn.execute(
            "UPDATE logic_entities SET forensic_layer2_json=?, beta_alpha_rule_json=? WHERE id=?",
            (
                json.dumps({"profit_loss_quality": {"note": "private-text"}}),
                json.dumps({"compliance_reason": "private-text"}),
                entity["id"],
            ),
        )
    endpoint = "/api/research/logic/entities/600519.SH"
    assert not store.get_entity(entity["id"])["forensic_layer2"]
    store.create_claim(dict(**target, title="大股东明确承诺36个月不注入资产", body="普通证据"))
    response = client.post(
        endpoint + "/forensic-scan", headers=USER_ACTION_HEADERS, json={"auto_update_entity": True}
    )
    assert response.status_code == 200
    report = response.json()
    assert report["compliance_block"] is True
    for row in (
        report["entity"],
        store.get_entity(entity["id"]),
        logic.get_entity(entity["id"])["entity"],
    ):
        assert row["beta_alpha_rule"].get("compliance_block") is True
        assert row["beta_alpha_rule"]["allow_add_on_dip"] is False
        assert "36个月" in row["forensic_layer2"]["no_injection_36m"]["evidence"]
        assert "private-text" not in json.dumps(row)
    forged = client.patch(
        endpoint,
        headers=USER_ACTION_HEADERS,
        json={"forensic_layer2": ["ordinary_scan_v1", {}, {}]},
    )
    assert forged.status_code == 422
    assert (
        client.patch(
            endpoint,
            headers=USER_ACTION_HEADERS,
            json={"forensic_layer2": {"ordinary_scan_v1": True}},
        ).status_code
        == 409
    )
    assert store.get_entity(entity["id"])["beta_alpha_rule"]["compliance_block"] is True


def test_asset_claim_same_note_different_accounts(tmp_path):
    from app.research_web.logic.models import ClaimCreate, ClaimPatch
    from tests.research_web.test_asset_workspace import mapped

    a, b = tmp_path / "a", tmp_path / "b"
    left, right = (LogicService(SimpleNamespace(), root / "logic") for root in (a, b))
    for logic in (left, right):
        logic.store.ensure_entity("600519.SH")
    body = ClaimCreate(
        target_kind="entity", target_id="600519.SH", title="same", intake_batch_id="same"
    )
    scope = {
        "space_id": "same",
        "asset_scope": mapped("600519.SH", "issuer").model_dump(mode="json"),
        "authorize": lambda space: space == "same",
    }
    first = left.create_asset_claim(body, account_root=a, **scope)
    second = right.create_asset_claim(body, account_root=b, **scope)
    right.access_asset_claim(
        second["id"], body, account_root=b, patch=ClaimPatch(body="private-b"), **scope
    )
    with pytest.raises(StoreError):
        right.access_asset_claim(first["id"], body, **scope)
    assert first["id"] != second["id"]
    for root in (None, a):
        with pytest.raises(StoreError):
            right.create_asset_claim(body, account_root=root, **scope)
        with pytest.raises(StoreError):
            right.access_asset_claim(second["id"], body, account_root=root, **scope)
    with pytest.raises(StoreError):
        right.access_asset_claim(first["id"], body, account_root=b, **scope)
    from app.research_web.logic.adjudication import fingerprint

    old_id = "asset_" + fingerprint(["same", "same"])[:40]
    with right.store.write_tx() as conn:
        conn.execute("UPDATE logic_claims SET id=? WHERE id=?", (old_id, second["id"]))
    with pytest.raises(StoreError):
        right.create_asset_claim(body, account_root=b, **scope)
    with right.store.read_conn() as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM logic_claims")] == [old_id]


def test_asset_missing_link_target_is_not_recreated(tmp_path):
    from app.research_web.asset_scope import promote_asset_note
    from tests.research_web.test_asset_workspace import mapped

    store = Store(tmp_path)
    logic = LogicService(SimpleNamespace(), tmp_path / "logic")
    logic.store.ensure_entity("600519.SH")
    store.data["asset_notes"]["n"] = {"id": "n", "asset": "600519.SH", "text": "original"}

    def replay(scope):
        return promote_asset_note(
            store,
            logic,
            "n",
            space_id="one",
            authorize=lambda _: True,
            resolve=lambda _, symbol, kind: mapped(symbol, kind),
            scope=scope,
            confirmed=True,
        )

    link = replay("issuer")
    with logic.store.write_tx() as conn:
        conn.execute("DELETE FROM logic_claims WHERE id=?", (link["claim_id"],))
    for scope in ("security", "issuer"):
        with pytest.raises(StoreError):
            replay(scope)
        with logic.store.read_conn() as conn:
            assert not conn.execute("SELECT id FROM logic_claims").fetchall()
        assert store.data["asset_claim_links"]["one"]["n"] == link


def test_legacy_intake_nonstandard_promoted_id(tmp_path):
    store = LogicService(SimpleNamespace(), tmp_path / "logic").store
    ent = store.ensure_entity("600519.SH")
    row = store.create_claim({"title": "old", "target_kind": "entity", "target_id": ent["id"]})
    with store.write_tx() as conn:
        conn.execute(
            "UPDATE logic_claims SET metrics_snapshot_json=? WHERE id=?",
            (json.dumps({"_promotion": {}}), row["id"]),
        )
    batch = store.save_intake_batch(
        {
            "title": "normal",
            "input_type": "text",
            "content_sha256": "test",
            "detected_conflicts": [{"existing_claim_id": row["id"], "title": "private-title"}],
            "proposed_items": [
                {"conflict_claim_ids": [row["id"]], "severity": "high", "claim_kind": "thesis"}
            ],
            "committed_refs": {"claim_ids": [row["id"]]},
        }
    )
    for value in (batch, store.get_intake_batch(batch["id"]), store.list_intake_batches()[0]):
        assert not value["detected_conflicts"] and not value["committed_refs"]["claim_ids"]
        assert (
            not value["proposed_items"][0]["conflict_claim_ids"]
            and value["proposed_items"][0]["severity"] == "medium"
        )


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
