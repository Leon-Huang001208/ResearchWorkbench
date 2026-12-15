"""Offline contract tests for Track C-P2: V2-3.2b, V2-3.3, V2-3.4, V2-3.6, V2-3.7 (real Option-A DDL)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import openpyxl
import pytest

from app.research_web.finboard import UnifiedLakeProvider
from app.research_web.framework_evolution import (
    distill_framework_from_wiki,
    route_frameworks_with_wiki,
)
from app.research_web.frameworks import LiveChartEngine
from app.research_web.llm_wiki import (
    audit_research_wiki,
    dump_frontmatter,
    init_research_wiki,
    rebuild_wiki_index,
)
from app.research_web.model_updater import (
    EXCEL_TEMPLATE_REGISTRY,
    AssumptionUpdate,
    ExcelRelayClient,
    audit_workbook_formulas,
    build_template_workbook,
    evaluate_template_balance_offline,
    list_excel_templates,
    materialize_all_templates,
    run_model_update_and_wiki_writeback,
)
from app.research_web.quant_audit import (
    StrategySpec,
    audit_strategy_with_unified_lake,
    verify_pit_source_against_unified_lake,
)
from app.research_web.research_skills import (
    CAPABILITY_REGISTRATION_MANIFEST,
    FeishuBotIntakeAdapter,
    HotFolderIntakePipeline,
    PdfExtractionResult,
    UnifiedStoreAdapter,
    WeChatExportAdapter,
    analyze_lhb_from_unified_store,
    bot_integration_readiness,
    detect_wyckoff_from_unified_store,
    evaluate_masters_from_unified_store,
    filter_announcements_from_unified_store,
    generate_report_skill,
    list_report_skills,
    reopen_report_skill,
)


def _create_synthetic_option_a_lake(db_path: Path) -> Path:
    """Create a minimal Option-A SQLite unified lake matching `lake_store.py` production DDL."""
    con = sqlite3.connect(str(db_path))
    con.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY, code TEXT, name TEXT, asset_type TEXT,
            exchange TEXT, board_type TEXT, sector_sw1 TEXT, sector_sw2 TEXT,
            is_st INTEGER DEFAULT 0
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT, trade_date TEXT, asset_type TEXT,
            open REAL, high REAL, low REAL, close REAL, preclose REAL,
            volume REAL, amount REAL, turnover_rate_pct REAL, pct_chg REAL,
            pe_ttm REAL, pb_mrq REAL, ps_ttm REAL, is_st INTEGER,
            available_at TEXT, pit_basis TEXT, source TEXT
        );
        CREATE TABLE adjustment_factors (
            symbol TEXT, trade_date TEXT, adj_factor REAL, cum_factor REAL,
            available_at TEXT, pit_basis TEXT, source TEXT
        );
        CREATE TABLE financial_records_pit (
            symbol TEXT, business_date TEXT, available_at TEXT, pit_basis TEXT,
            report_type TEXT, metric_key TEXT, value_num REAL, unit_scale TEXT,
            roe_avg REAL, net_profit REAL, np_margin REAL, gp_margin REAL,
            eps_ttm REAL, yoy_ni REAL, yoy_equity REAL, cash_div_ps REAL,
            forecast_type TEXT, forecast_chg_up REAL, forecast_chg_down REAL, source TEXT
        );
        CREATE TABLE flow_margin_pit (
            symbol TEXT, business_date TEXT, available_at TEXT, pit_basis TEXT,
            record_type TEXT, sub_key TEXT, name TEXT, close REAL, pct_chg REAL,
            net_buy REAL, buy_amt REAL, sell_amt REAL, lhb_amt REAL, mkt_amt REAL,
            net_buy_ratio REAL, reason TEXT, interpretation TEXT, source TEXT
        );
        CREATE TABLE doc_metadata_index (
            doc_id TEXT, doc_type TEXT, symbol TEXT, business_date TEXT,
            available_at TEXT, pit_basis TEXT, title TEXT, publisher TEXT,
            url TEXT, content_hash TEXT, wiki_node_id TEXT, metadata_json TEXT, source TEXT
        );
        CREATE TABLE event_timeline_pit (
            event_id TEXT, symbol TEXT, event_type TEXT, business_date TEXT,
            available_at TEXT, pit_basis TEXT, title TEXT, impact_direction TEXT,
            severity TEXT, metadata_json TEXT, source TEXT
        );
        CREATE TABLE fund_records_pit (
            symbol TEXT, business_date TEXT, available_at TEXT, pit_basis TEXT,
            record_type TEXT, item_key TEXT, unit_nav REAL, acc_nav REAL,
            shares REAL, payload_json TEXT, source TEXT
        );
        CREATE TABLE macro_series_pit (
            series_id TEXT, business_date TEXT, available_at TEXT, pit_basis TEXT,
            value REAL, frequency TEXT, release_lag_days INTEGER, source TEXT
        );
        CREATE TABLE market_regime_daily (
            trade_date TEXT, available_at TEXT, regime_label TEXT, trend_score REAL,
            breadth_up_ratio REAL, pct_above_ma20 REAL, pct_above_ma60 REAL,
            limit_up_count INTEGER, limit_down_count INTEGER, sentiment_phase TEXT,
            fan_rotation_speed REAL, bubble_temp_score REAL, erp_spread REAL,
            growth_vs_value_20d REAL, large_vs_small_20d REAL
        );
        CREATE TABLE holders_events_pit (
            symbol TEXT, business_date TEXT, available_at TEXT, holder_count INTEGER
        );
        CREATE TABLE waves_dual_level (
            wave_id TEXT, symbol TEXT, board_type TEXT, level TEXT, direction TEXT,
            t_start TEXT, t_end TEXT, trading_days INTEGER, start_price REAL, end_price REAL,
            ret_total REAL, ret_alpha REAL, max_drawdown_in_wave REAL,
            regime_at_start TEXT, era_id TEXT, confidence REAL
        );
        CREATE TABLE pattern_events_pit (
            event_id TEXT, symbol TEXT, trade_date TEXT, available_at TEXT, pattern_id TEXT
        );
        CREATE TABLE data_catalog (table_name TEXT PRIMARY KEY, row_count INTEGER);
        CREATE TABLE dq_quarantine (id INTEGER PRIMARY KEY, reason TEXT);
        """)

    con.execute(
        "INSERT INTO dim_assets VALUES ('300308.SZ','300308','中际旭创','stock','SZ','创业板','通信','光通信',0)"
    )
    con.execute(
        "INSERT INTO dim_assets VALUES ('000300.SH','000300','沪深300','benchmark','SH','指数','','',0)"
    )

    # 25 daily bars for 300308.SZ triggering SPRING (day 21) and SOS (day 22)
    for idx in range(25):
        day = f"2026-10-{idx + 1:02d}"
        high, low, close, vol = 105.0, 95.0, 100.0, 10000.0
        if idx == 20:  # SPRING
            high, low, close, vol = 102.0, 91.0, 98.0, 12000.0
        elif idx == 21:  # SOS
            high, low, close, vol = 114.0, 101.0, 112.0, 26000.0
        elif idx > 21:
            high, low, close, vol = 116.0, 110.0, 115.0, 15000.0
        con.execute(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "300308.SZ",
                day,
                "stock",
                close - 1.0,
                high,
                low,
                close,
                close - 0.5,
                vol,
                vol * close,
                2.5,
                1.0,
                18.5,
                3.2,
                4.1,
                0,
                f"{day}T15:30:00+08:00",
                "exchange_close",
                "baostock",
            ),
        )
        con.execute(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "000300.SH",
                day,
                "benchmark",
                3900.0,
                3950.0,
                3880.0,
                3900.0 + idx * 5.0,
                3895.0,
                1e8,
                1e11,
                1.0,
                0.2,
                12.5,
                1.4,
                1.2,
                0,
                f"{day}T15:30:00+08:00",
                "exchange_close",
                "baostock",
            ),
        )
    # Stock with split on day 15 ONLY (no pre-day-15 row) to verify no pre-split lookahead (M4)
    for idx in range(20):
        day = f"2026-10-{idx + 1:02d}"
        raw_px = 20.0 if idx < 14 else 10.0
        con.execute(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "600001.SH",
                day,
                "stock",
                raw_px,
                raw_px,
                raw_px,
                raw_px,
                raw_px,
                1000.0,
                raw_px * 1000.0,
                1.0,
                0.0,
                10.0,
                1.0,
                1.0,
                0,
                f"{day}T15:30:00+08:00",
                "exchange_close",
                "baostock",
            ),
        )
    con.execute(
        "INSERT INTO adjustment_factors VALUES ('600001.SH','2026-10-15',1.0,2.0,'2026-10-15','exchange_close','baostock')"
    )

    # PIT financials (explicit unit_scale, rev_growth separate from yoy_ni, plus future leak row)
    con.execute(
        "INSERT INTO financial_records_pit VALUES "
        "('300308.SZ','2026-09-30','2026-10-18','official_filing','profit','roe',NULL,'ratio',0.22,50e8,0.24,0.38,4.2,0.45,0.25,1.5,NULL,NULL,NULL,'baostock')"
    )
    con.execute(
        "INSERT INTO financial_records_pit VALUES "
        "('300308.SZ','2026-09-30','2026-10-18','official_filing','growth','rev_growth',32.5,'pct',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'baostock')"
    )
    con.execute(
        "INSERT INTO financial_records_pit VALUES "
        "('300308.SZ','2026-09-30','2026-10-18','official_filing','ratio','debt_to_equity',0.35,'ratio',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'baostock')"
    )
    con.execute(
        "INSERT INTO financial_records_pit VALUES "
        "('300308.SZ','2026-09-30','2026-10-18','official_filing','ratio','fcf_margin',16.0,'pct',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'baostock')"
    )
    con.execute(
        "INSERT INTO financial_records_pit VALUES "
        "('300308.SZ','2026-12-31','2026-10-30','official_filing','profit','roe',NULL,'ratio',0.99,99e8,0.50,0.60,9.9,0.99,0.50,5.0,NULL,NULL,NULL,'baostock')"
    )
    # Small percentage ROE (1.2% with unit_scale='pct') must NOT be multiplied by 100 (S1)
    con.execute(
        "INSERT INTO financial_records_pit VALUES "
        "('600001.SH','2026-09-30','2026-10-18','official_filing','profit','roe',NULL,'pct',1.2,1e8,2.0,5.0,0.1,1.5,1.0,0.0,NULL,NULL,NULL,'baostock')"
    )

    con.execute(
        "INSERT INTO flow_margin_pit VALUES "
        "('300308.SZ','2026-10-22','2026-10-22','exchange_close','dragon_tiger','机构专用','中际旭创',112.0,9.8,85000000.0,120000000.0,35000000.0,155000000.0,2e9,4.2,'涨幅偏离','机构净买','akshare')"
    )
    con.execute(
        "INSERT INTO doc_metadata_index VALUES "
        "('doc1','announcement','300308.SZ','2026-10-18','2026-10-18','official_filing','关于2026年三季度业绩预告大幅增长的公告','中际旭创','https://example.com','h1',NULL,'{}','cninfo')"
    )
    con.execute(
        "INSERT INTO event_timeline_pit VALUES "
        "('ev1','600001.SH','risk','2026-10-12','2026-10-12','official_filing','关于收到问询函的公告','negative','high','{}','cninfo')"
    )
    con.execute(
        "INSERT INTO fund_records_pit VALUES "
        "('110011.OF','2026-10-20','2026-10-20','official','nav','daily',3.4567,6.7890,1000000.0,'{\"name\":\"易方达中小盘\",\"aum_billion\":215.5}','eastmoney_fund')"
    )
    for idx in range(10):
        day = f"2026-10-{idx + 10:02d}"
        con.execute(
            "INSERT INTO macro_series_pit VALUES ('CN_BOND_10Y',?,?,'official',?,'daily',0,'akshare')",
            (day, day, 2.05 - idx * 0.01),
        )
        con.execute(
            "INSERT INTO macro_series_pit VALUES ('US_BOND_10Y',?,?,'official',?,'daily',0,'akshare')",
            (day, day, 4.30 - idx * 0.02),
        )
        con.execute(
            "INSERT INTO market_regime_daily VALUES (?,?,'bull_early',0.65,0.62,0.58,0.52,85,5,'warming',1.2,45.0,5.8,0.03,0.02)",
            (day, day),
        )
    con.execute(
        "INSERT INTO holders_events_pit VALUES ('300308.SZ','2026-09-30','2026-10-18',42000)"
    )
    con.execute(
        "INSERT INTO waves_dual_level VALUES "
        "('w1','300308.SZ','创业板','major','up','2026-10-01','2026-10-22',16,95.0,112.0,0.1789,0.12,-0.04,'bull_early','Era-1',0.9)"
    )
    con.execute(
        "INSERT INTO pattern_events_pit VALUES ('p1','300308.SZ','2026-10-22','2026-10-22','platform_breakout')"
    )
    con.execute("INSERT INTO data_catalog VALUES ('bars_daily_raw', 70)")
    con.commit()
    con.close()
    return db_path


def test_v2_3_2b_unified_store_skeleton_integrations(tmp_path: Path) -> None:
    lake_db = _create_synthetic_option_a_lake(tmp_path / "research.sqlite3")
    wiki_root = tmp_path / "wiki"
    init_research_wiki(wiki_root, dry_run=False)

    adapter = UnifiedStoreAdapter(db_path=lake_db, wiki_root=wiki_root)

    # 1. Dynamic QFQ adjustment: pre-first-split dates keep cum=1.0 (no lookahead, M4)
    split_bars = adapter.read_adjusted_bars("600001.SH", adjust="qfq", as_of="2026-10-20")
    assert len(split_bars) == 20
    # Pre-split raw 20.0 * (1.0 / 2.0) == 10.0, post-split raw 10.0 * (2.0 / 2.0) == 10.0
    assert split_bars[0]["close"] == pytest.approx(10.0, abs=1e-6)
    assert split_bars[-1]["close"] == pytest.approx(10.0, abs=1e-6)
    # Before split date `as_of="2026-10-10"`, future split factor on 2026-10-15 must not leak
    pre_split_only = adapter.read_adjusted_bars("600001.SH", adjust="qfq", as_of="2026-10-10")
    assert pre_split_only[0]["close"] == pytest.approx(20.0, abs=1e-6)

    # 2. Small percentage ROE with unit_scale='pct' must NOT be multiplied by 100 (S1)
    small_fin = adapter.read_pit_financials("600001.SH", as_of="2026-10-20")
    assert small_fin["roe"] == pytest.approx(1.2, abs=1e-4)
    assert small_fin["rev_growth"] is None  # yoy_ni must NOT impersonate rev_growth

    # 3. Wyckoff directly from unified lake + wiki context
    wkf = detect_wyckoff_from_unified_store(adapter, "300308.SZ", as_of="2026-10-25", lookback=20)
    ev_types = {e.event_type for e in wkf["events"]}
    assert "SPRING" in ev_types
    assert "SOS" in ev_types
    assert wkf["sector_sw1"] == "通信"

    # 4. Announcements (doc_metadata_index + event_timeline_pit fallback with date filter) & LHB
    ann = filter_announcements_from_unified_store(adapter, symbol="300308.SZ", as_of="2026-10-20")
    assert len(ann.matched) == 1
    assert ann.by_category["earnings"] == 1
    ev_ann = filter_announcements_from_unified_store(
        adapter,
        symbol="600001.SH",
        start_date="2026-10-10",
        end_date="2026-10-15",
        as_of="2026-10-20",
    )
    assert len(ev_ann.matched) == 1
    assert ev_ann.by_category["risk_regulatory"] == 1
    lhb = analyze_lhb_from_unified_store(adapter, symbol="300308.SZ", as_of="2026-10-25")
    assert lhb["summary"].total_net_buy == 85000000.0

    # 5. Waves (real t_start/t_end DDL)
    wp = adapter.read_waves_and_patterns("300308.SZ", as_of="2026-10-25")
    assert len(wp["waves"]) == 1
    assert wp["waves"][0]["t_end"] == "2026-10-22"
    assert wp["waves"][0]["retrospective_confirmed"] is True

    # 6. Investment masters strictly respects PIT cutoff (ignores 2026-10-30 roe=99%)
    masters = evaluate_masters_from_unified_store(adapter, "300308.SZ", as_of="2026-10-20")
    assert masters["metrics_used"]["roe"] == 22.0
    assert masters["metrics_used"]["rev_growth"] == 32.5
    assert masters["evaluation"].weighted_score >= 70.0
    assert masters["evaluation"].missing_metrics == []

    # 7. gj-framedistill V2 node_id distillation & wiki-augmented routing
    distilled = distill_framework_from_wiki(
        wiki_root,
        framework_id="v2-optical-framework",
        name="通信光模块蒸馏框架",
        source_pages=["ind_sw1_communications"],
        triggers=["光模块", "通信"],
    )
    assert distilled.id == "v2-optical-framework"
    assert len(distilled.checklist) >= 1
    routed = route_frameworks_with_wiki("分析通信与美联储利率流动性", wiki_root=wiki_root)
    assert len(routed["frameworks"]) >= 1
    assert len(routed["wiki_nodes"]) >= 1

    # 8. finboard UnifiedLakeProvider
    lake_prov = UnifiedLakeProvider(db_path=lake_db, wiki_root=wiki_root)
    macro_snap = lake_prov.load_macro_series("CN_BOND_10Y", as_of="2026-10-15")
    assert macro_snap.source == "option_a_unified_lake"
    assert len(macro_snap.rows) == 6

    # 9. quant_audit R9 linked to Option-A lake health
    health = verify_pit_source_against_unified_lake(db_path=lake_db)
    assert health["pit_verified"] is True
    spec = StrategySpec(
        strategy_id="s-unified-ok",
        is_start="2018-01-01",
        is_end="2022-12-31",
        oos_start="2023-01-01",
        oos_end="2025-12-31",
        author_context_id="ctx-a",
        auditor_context_id="ctx-b",
    )
    assert audit_strategy_with_unified_lake(spec, db_path=lake_db).passed is True
    assert (
        audit_strategy_with_unified_lake(spec, db_path=tmp_path / "missing.sqlite3").passed is False
    )


def test_v2_3_3_four_gj_pptx_report_skills(tmp_path: Path) -> None:
    lake_db = _create_synthetic_option_a_lake(tmp_path / "research.sqlite3")
    wiki_root = tmp_path / "wiki"
    init_research_wiki(wiki_root, dry_run=False)
    adapter = UnifiedStoreAdapter(db_path=lake_db, wiki_root=wiki_root)

    skills = list_report_skills()
    assert len(skills) == 4
    assert len(CAPABILITY_REGISTRATION_MANIFEST) == 4

    etf_rep = generate_report_skill(
        "etf-index-valuation-report", "000300.SH", adapter=adapter, as_of="2026-10-25"
    )
    assert len(etf_rep.sections) == 6
    assert "GJ-PPTX-S09" in etf_rep.markdown

    # Fund report reads real fund_records_pit DDL (unit_nav/acc_nav/payload_json)
    fund_rep = generate_report_skill(
        "fund-six-module-analysis", "110011.OF", adapter=adapter, as_of="2026-10-25"
    )
    assert len(fund_rep.sections) == 6
    assert "易方达中小盘" in fund_rep.markdown
    assert "3.4567" in fund_rep.markdown
    assert "215.50" in fund_rep.markdown

    stock_rep = generate_report_skill(
        "stock-review", "300308.SZ", adapter=adapter, as_of="2026-10-25"
    )
    assert len(stock_rep.sections) == 7
    assert "中际旭创" in stock_rep.markdown
    assert "SPRING" in stock_rep.markdown or "SOS" in stock_rep.markdown

    earn_rep = generate_report_skill(
        "earnings-comment",
        "300308.SZ",
        adapter=adapter,
        as_of="2026-10-20",
        extra_context={"consensus": {"expected_yoy_ni": 35.0}},
    )
    assert len(earn_rep.sections) == 6
    assert "超预期" in earn_rep.markdown

    with pytest.raises(KeyError, match="unknown_report_skill"):
        generate_report_skill("nonexistent-skill", "300308.SZ", adapter=adapter)


def test_v2_3_4_hot_folder_and_bot_intake_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wiki_root = tmp_path / "wiki"
    init_research_wiki(wiki_root, dry_run=False)
    hot_dir = tmp_path / "hot_folder"
    hot_dir.mkdir()

    # 1. Plain research note
    (hot_dir / "note_optical.md").write_text(
        "800G 光模块需求超预期，北美云厂商上修资本开支指引，300308.SZ 订单排期饱满，景气度持续验证。",
        encoding="utf-8",
    )
    # 2. Pure noise file should be filtered
    (hot_dir / "noise.txt").write_text("收到！", encoding="utf-8")
    # 3. Legal WeChat export JSON -> tagged social
    (hot_dir / "wechat_group.json").write_text(
        json.dumps(
            {
                "channel": "wechat",
                "chatroom": "半导体产业链交流群",
                "messages": [
                    {"sender": "A", "content": "好的"},
                    {
                        "sender": "草根调研员",
                        "date": "2026-12-10",
                        "content": "存储芯片现货合约价本周再度调涨，晶圆厂产能利用率持续回升至高位。",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # 4. Feishu Bot payload JSON
    (hot_dir / "feishu_event.json").write_text(
        json.dumps(
            {
                "channel": "feishu",
                "header": {"event_id": "evt_001", "token": "secret_ok"},
                "title": "医药创新药出海纪要",
                "text": "多家创新药企业披露海外 BD 授权进展，临床管线估值中枢抬升。",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # 5. Good PDF & Broken PDF (M2 regression without pdfplumber dependency)
    good_pdf = hot_dir / "optical_deep.pdf"
    good_pdf.write_bytes(b"%PDF-1.4 good sample")
    bad_pdf = hot_dir / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4 corrupt sample")

    seen_engines: list[str] = []

    def _fake_extract_pdf_local(
        pdf_path: Path, *, derived_dir: Path, engine: str = "auto_l0", **_kwargs: object
    ) -> PdfExtractionResult:
        seen_engines.append(engine)
        if pdf_path.name == "corrupt.pdf":
            return PdfExtractionResult(
                doc_id="src_corrupt",
                atom_id="atom_corrupt",
                source_path=str(pdf_path),
                source_sha256="deadbeef",
                title="corrupt",
                broker="",
                publish_date="",
                page_count=0,
                char_count=0,
                chars_per_page=0.0,
                is_scanned=False,
                engine_used=engine,
                status="failed",
                error="corrupted_pdf_stream",
            )
        derived_dir.mkdir(parents=True, exist_ok=True)
        md_file = derived_dir / "content.md"
        md_file.write_text("通信光模块 800G 订单持续景气度上行。", encoding="utf-8")
        return PdfExtractionResult(
            doc_id="src_goodpdf01",
            atom_id="atom_goodpdf01",
            source_path=str(pdf_path),
            source_sha256="cafebabe1234",
            title="光模块深度研报",
            broker="测试证券",
            publish_date="2026-12-10",
            page_count=28,
            char_count=18000,
            chars_per_page=642.8,
            is_scanned=False,
            engine_used=engine,
            sw1="通信",
            value_tier="P0_deep_framework",
            report_type="deep_framework",
            status="ok",
            markdown_path=str(md_file),
        )

    monkeypatch.setattr(
        "app.research_web.research_skills.intake_pipeline.extract_pdf_local",
        _fake_extract_pdf_local,
    )

    pipeline = HotFolderIntakePipeline(hot_dir, wiki_root, require_workdisk_uuid=False)
    first = pipeline.scan_once()
    assert first.scanned_files == 6
    assert first.ingested_files == 4  # note + wechat + feishu + good_pdf
    assert first.filtered_noise_files == 1
    assert first.failed_files == 1  # corrupt.pdf must fail and not be marked ingested
    assert all(eng == "auto_l0" for eng in seen_engines)
    assert first.index_rebuilt is True
    assert (wiki_root / "00-intake" / "dispatch-log.md").read_text(encoding="utf-8").strip()

    # Idempotent rescan: 5 succeeded/filtered files skipped, corrupt.pdf retried (still fails)
    second = pipeline.scan_once()
    assert second.skipped_duplicates == 5
    assert second.failed_files == 1
    assert second.ingested_files == 0

    # Feishu empty token must fail closed (S3) and mismatched token must raise
    assert FeishuBotIntakeAdapter.verify_token({"header": {"token": ""}}, "") is False
    with pytest.raises(PermissionError, match="feishu_verification_token_mismatch"):
        FeishuBotIntakeAdapter.parse_payload(
            {
                "channel": "feishu",
                "header": {"token": "wrong"},
                "text": "测试消息足够长度超过十二个字",
            },
            expected_verification_token="expected",
        )
    cards = WeChatExportAdapter.parse_export(
        {
            "channel": "wechat",
            "messages": [{"content": "银行板块高股息配置资金持续流入，估值安全边际凸显。"}],
        }
    )
    assert len(cards) == 1
    assert cards[0].source_tier == "social"
    readiness = bot_integration_readiness(hot_folder=hot_dir)
    assert readiness["hot_folder"]["status"] == "READY"
    assert readiness["wechat_export_adapter"]["status"] == "MANUAL_REQUIRED"
    assert readiness["feishu_bot_adapter"]["status"] == "MANUAL_REQUIRED"
    assert audit_research_wiki(wiki_root).passed is True


def test_v2_3_6_live_charts_upgrade_frameworks_and_finboard(tmp_path: Path) -> None:
    lake_db = _create_synthetic_option_a_lake(tmp_path / "research.sqlite3")
    wiki_root = tmp_path / "wiki"
    init_research_wiki(wiki_root, dry_run=False)

    engine = LiveChartEngine(db_path=lake_db, wiki_root=wiki_root)
    bundle = engine.build_live_bundle("bond-framework", as_of="2026-10-19")
    assert bundle.pit_verified is True
    assert bundle.audit.passed is True
    assert "--canvas:" in bundle.html
    assert ':root[data-theme="dark"]' in bundle.html
    assert "--chart-s1: #f4f4f5;" in bundle.html
    assert ':root[data-market-color="intl"]' in bundle.html
    assert "tabular-nums" in bundle.html
    assert "api.fontshare.com" not in bundle.html

    receipt = engine.write_live_snapshot(tmp_path / "live_out", "ai-economy", as_of="2026-10-25")
    assert receipt["pit_verified"] is True
    assert receipt["audit_passed"] is True
    assert Path(receipt["html_path"]).is_file()
    assert Path(receipt["json_path"]).is_file()


def test_v2_3_7_excel_templates_relay_and_negative_balance_gates(tmp_path: Path) -> None:
    lake_db = _create_synthetic_option_a_lake(tmp_path / "research.sqlite3")
    wiki_root = tmp_path / "wiki"
    init_research_wiki(wiki_root, dry_run=False)
    adapter = UnifiedStoreAdapter(db_path=lake_db, wiki_root=wiki_root)

    assert len(list_excel_templates()) == 4
    written = materialize_all_templates(tmp_path / "tpls", adapter=adapter)
    assert set(written.keys()) == set(EXCEL_TEMPLATE_REGISTRY.keys())
    for tid, wb_path in written.items():
        audit = audit_workbook_formulas(wb_path)
        assert audit.passed is True
        assert audit.needs_excel_relay is True
        offline = evaluate_template_balance_offline(wb_path, tid)
        assert all(item["passed"] for item in offline)

    # Dynamic Wind formula binding for report_chart_reproduction (M3)
    custom_chart_wb = build_template_workbook(
        "report_chart_reproduction",
        tmp_path / "custom_chart.xlsx",
        chart_spec={
            "spec_id": "cs_custom",
            "title": "光模块龙头复现",
            "data_binding": {
                "lake_table": "bars_daily_raw",
                "series_id_or_symbol": "300308.SZ",
                "wind_field": "WSD:300308.SZ,CLOSE",
            },
        },
        adapter=adapter,
    )
    wb_custom = openpyxl.load_workbook(custom_chart_wb, data_only=False)
    assert (
        wb_custom["Wind_Refresh"]["B2"].value
        == '=WSD("300308.SZ","CLOSE","2025-01-01","2026-12-31")'
    )

    # 1. Valid update + mock ExcelRelay -> audit passes & 1-Hop writes to research-wiki
    src_wb = build_template_workbook(
        "company_three_statement_forecast",
        tmp_path / "work" / "model.xlsx",
        symbol="300308.SZ",
        adapter=adapter,
    )
    out_wb = tmp_path / "work" / "model_v2.xlsx"

    def _relay_ok(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/recalculate"
        return httpx.Response(200, content=out_wb.read_bytes())

    relay_ok = ExcelRelayClient(
        "http://127.0.0.1:18999",
        token="test-token",
        transport=httpx.MockTransport(_relay_ok),
    )
    loop_ok = asyncio.run(
        run_model_update_and_wiki_writeback(
            src_wb,
            out_wb,
            [AssumptionUpdate("Assumptions", "B4", 0.15, "上修光模块收入增速假设")],
            template_id="company_three_statement_forecast",
            relay_client=relay_ok,
            refresh_wind=True,
            wiki_root=wiki_root,
            wiki_target_node_ids=["ind_sw1_communications"],
        )
    )
    assert loop_ok["audit"]["passed"] is True
    assert loop_ok["relay_receipt"]["status"] == "completed"
    assert loop_ok["wiki_writeback"]["touched_nodes"] == ["ind_sw1_communications"]

    # 2. Negative M3 regression: breaking macro weights sum (1.25 != 1.0) MUST fail audit & block wiki writeback
    macro_src = build_template_workbook(
        "macro_allocation_indicators",
        tmp_path / "work" / "macro.xlsx",
        adapter=adapter,
    )
    macro_broken = tmp_path / "work" / "macro_broken.xlsx"
    loop_broken = asyncio.run(
        run_model_update_and_wiki_writeback(
            macro_src,
            macro_broken,
            [AssumptionUpdate("Assumptions", "B2", 0.60, "破坏权重总和至1.25")],
            template_id="macro_allocation_indicators",
            wiki_root=wiki_root,
            wiki_target_node_ids=["macro_cn_credit"],
        )
    )
    assert loop_broken["audit"]["passed"] is False
    assert loop_broken["wiki_writeback"]["touched_nodes"] == []
    assert loop_broken["wiki_writeback"]["skipped_reason"] == "audit_or_relay_failed"

    # 3. Negative M3 regression: ExcelRelay HTTP 500 returns structured failure & blocks wiki writeback
    relay_fail = ExcelRelayClient(
        "http://127.0.0.1:18999",
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="relay down")),
    )
    out_wb_fail = tmp_path / "work" / "model_relay_fail.xlsx"
    loop_relay_fail = asyncio.run(
        run_model_update_and_wiki_writeback(
            src_wb,
            out_wb_fail,
            [AssumptionUpdate("Assumptions", "B4", 0.14, "测试中继失败")],
            template_id="company_three_statement_forecast",
            relay_client=relay_fail,
            wiki_root=wiki_root,
            wiki_target_node_ids=["ind_sw1_communications"],
        )
    )
    assert loop_relay_fail["audit"]["passed"] is False
    assert loop_relay_fail["relay_receipt"]["status"] == "relay_failed"
    assert loop_relay_fail["wiki_writeback"]["touched_nodes"] == []
    assert audit_research_wiki(wiki_root).passed is True


def _decision_card(root: Path, node: str, stamp: str, thesis: str, **extra: str) -> Path:
    path = root / "05-companies" / f"{node}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = dict(id=node, title="600001.SH 业绩 财报", updated_at=stamp, **extra)
    path.write_text(dump_frontmatter(meta) + "\n" + thesis, encoding="utf-8")
    return path


def test_earnings_replay_retains_versions_and_rechecks_access(tmp_path: Path) -> None:
    lake = _create_synthetic_option_a_lake(tmp_path / "lake.sqlite")
    root = tmp_path / "wiki"
    first = "2026-04-21T10:00:00+08:00"
    later = "2026-05-08T14:30:00+08:00"

    def offline(*args: object) -> dict:
        raise AssertionError("historical reports cannot fetch live data")

    adapter = UnifiedStoreAdapter(db_path=lake, wiki_root=root, datahub_executor=offline)
    with closing(sqlite3.connect(lake)) as conn:
        conn.execute("ALTER TABLE financial_records_pit ADD COLUMN raw_json TEXT")
        conn.execute("ALTER TABLE financial_records_pit ADD COLUMN currency TEXT DEFAULT 'CNY'")
        conn.execute("DELETE FROM financial_records_pit WHERE symbol='600001.SH'")
        conn.commit()

    def add(
        period: str, key: str, amount: int, version: str, published: str, received: str
    ) -> None:
        pit = {"version_id": version, "source_available_at": published, "received_at": received}
        with closing(sqlite3.connect(lake)) as conn:
            conn.execute(
                "INSERT INTO financial_records_pit(symbol,business_date,available_at,pit_basis,"
                "report_type,metric_key,value_num,unit_scale,net_profit,source,raw_json) "
                "VALUES ('600001.SH',?,?,'official_release',?,?,?,'yuan',?,'fixture',?)",
                (
                    period,
                    published,
                    "balance" if key == "parent_equity" else "profit",
                    key,
                    amount,
                    amount if key == "parent_net_profit_ytd" else None,
                    json.dumps({"pit": pit, "private_query": "never serialize"}),
                ),
            )
            conn.commit()

    for period, amount in [("2024-12-31", 80), ("2025-12-31", 120)]:
        add(period, "parent_equity", amount, "equity-" + period, period, period)
    add(
        "2025-12-31",
        "parent_net_profit_ytd",
        100,
        "profit-v1",
        "2026-04-20T18:00+08:00",
        "2026-04-21T09:00+08:00",
    )
    card = _decision_card(root, "thesis", "2026-04-21T09:00+08:00", "原观点")
    rebuild_wiki_index(root)

    def generate(at: str, visibility: str = "personal") -> dict:
        report = generate_report_skill(
            "earnings-comment",
            "600001.SH",
            adapter=adapter,
            as_of=at,
            visibility=visibility,
            extra_context={"consensus": {"expected_yoy_ni": 999}},
        )
        encoded = json.dumps(report.to_dict())
        for private in (
            "private_query",
            "never serialize",
            "received_at",
            "source_available_at",
            "999.00%",
        ):
            assert private not in encoded
        return json.loads(encoded)

    saved = generate(first)
    old = saved["decision_inputs"]
    assert old["net_profit"] == 100 and old["roe_ratio"] == 1.0
    assert old["roe_definition"] == "parent_net_profit_ttm_over_mean_parent_equity.v1"
    assert {"business_date": "2025-12-31", "source": "fixture", "version_id": "profit-v1"} in old[
        "financial_refs"
    ]
    assert old["net_profit_ref"]["version_id"] == "profit-v1"
    assert "profit-v1" in old["roe_versions"] and "原观点" in saved["markdown"]
    assert len(saved["wiki_refs"][0]["version_id"]) == 64

    add(
        "2025-12-31",
        "parent_net_profit_ytd",
        80,
        "profit-v2",
        "2026-05-08T12:00+08:00",
        "2026-05-08T14:00+08:00",
    )
    _decision_card(root, "revised", "2026-05-08T06:00Z", "修订观点", revision_of="thesis")
    rebuild_wiki_index(root)
    assert generate(first) == saved
    midday = "2026-05-08T13:00+08:00"
    assert generate(midday)["decision_inputs"]["net_profit"] == 100
    assert generate(midday, "public")["decision_inputs"]["net_profit"] == 80
    assert generate(midday, "source")["decision_inputs"]["net_profit"] == 80
    assert generate("2026-04-20")["decision_inputs"]["net_profit"] is None
    new = generate(later)
    assert new["decision_inputs"]["net_profit"] == 80 and new["decision_inputs"]["roe_ratio"] == 0.8
    assert "profit-v2" in new["decision_inputs"]["roe_versions"]
    assert "修订观点" in new["markdown"] and "原观点" not in new["markdown"]
    assert new["wiki_refs"][0]["node_id"] == "revised"
    reports = {"old": saved, "new": new, "legacy": {"markdown": "原格式"}}
    allowed = {"old", "new", "legacy"}

    def load(report_id: str) -> tuple[dict, UnifiedStoreAdapter] | None:
        return (reports[report_id], adapter) if report_id in allowed else None

    for key in ("old", "new"):
        result = reopen_report_skill(key, load_authorized=load)
        assert result["status"] == "verified" and result["recalculated"] == reports[key]
    legacy = reopen_report_skill("legacy", load_authorized=load)
    assert (
        legacy["status"] == "legacy" and legacy["original"] == reports["legacy"] and legacy["gaps"]
    )
    old["visibility"] = "public"
    assert reopen_report_skill("old", load_authorized=load)["status"] == "unverifiable"
    old["visibility"] = "personal"
    card.unlink()
    missing = reopen_report_skill("old", load_authorized=load)
    assert (
        missing["status"] == "unverifiable" and missing["gaps"] and missing["recalculated"] is None
    )
    assert missing["original"] == saved and "修订观点" not in str(missing)
    with closing(sqlite3.connect(lake)) as conn:
        conn.execute("DELETE FROM financial_records_pit WHERE net_profit=80 AND symbol='600001.SH'")
        conn.commit()
    assert reopen_report_skill("new", load_authorized=load)["status"] == "unverifiable"
    with closing(sqlite3.connect(lake)) as conn:
        conn.execute("DELETE FROM financial_records_pit WHERE metric_key='parent_equity'")
        conn.commit()
    reports["partial"] = generate(later)
    allowed.add("partial")
    partial = reopen_report_skill("partial", load_authorized=load)
    assert partial["status"] == "partial" and partial["gaps"]
    assert partial["recalculated"]["decision_inputs"]["net_profit"] == 100
    allowed.clear()
    for key in reports:
        with pytest.raises(PermissionError):
            reopen_report_skill(key, load_authorized=load)


def test_wiki_history_filters_before_ranking_and_checks_content(tmp_path: Path) -> None:
    adapter = UnifiedStoreAdapter(db_path=tmp_path / "none", wiki_root=tmp_path)
    cutoff = "2026-04-21T10:00+08:00"
    card = _decision_card(tmp_path, "old", cutoff, "原观点")
    for i in range(9):
        _decision_card(tmp_path, f"future{i}", "2026-04-21T10:01+08:00", "未来")
    _decision_card(tmp_path, "late", cutoff, "迟收", received_at="2026-04-21T11:00+08:00")
    _decision_card(tmp_path, "unknown", "", "未知")
    rebuild_wiki_index(tmp_path)
    hits = adapter.query_wiki_context("600001.SH", as_of=cutoff, limit=1)
    assert [hit.node_id for hit in hits] == ["old"]
    assert hits[0].active_thesis_excerpt == "原观点"
    card.write_text(card.read_text(encoding="utf-8") + "覆盖内容", encoding="utf-8")
    assert adapter.query_wiki_context("600001.SH", as_of=cutoff) == []
    for skill in (
        "etf-index-valuation-report",
        "fund-six-module-analysis",
        "stock-review",
        "earnings-comment",
    ):
        report = generate_report_skill(skill, "600001.SH", adapter=adapter, as_of=cutoff)
        assert not report.wiki_refs and "缺少可核验的历史知识版本" in report.markdown


def test_wiki_history_late_receipt_and_tied_revisions(tmp_path: Path) -> None:
    adapter = UnifiedStoreAdapter(db_path=tmp_path / "none", wiki_root=tmp_path)
    cutoff = "2026-05-08T14:30+08:00"
    _decision_card(
        tmp_path, "old", "2026-04-21T10:00", "迟到旧观点", received_at="2026-05-08T14:20"
    )
    _decision_card(tmp_path, "new", "2026-05-08T14:00", "新观点", revision_of="old")
    rebuild_wiki_index(tmp_path)
    hits = adapter.query_wiki_context("600001.SH", as_of=cutoff)
    assert [hit.node_id for hit in hits] == ["new"]
    _decision_card(tmp_path, "conflict", "2026-05-08T06:00Z", "同刻冲突", revision_of="old")
    rebuild_wiki_index(tmp_path)
    assert adapter.query_wiki_context("600001.SH", as_of=cutoff) == []


def test_earnings_replay_requires_explicit_stores(tmp_path: Path) -> None:
    for adapter in (
        UnifiedStoreAdapter(db_path=tmp_path / "none"),
        UnifiedStoreAdapter(wiki_root=tmp_path),
    ):
        with pytest.raises(PermissionError, match="authorized_report_stores_required"):
            generate_report_skill(
                "earnings-comment",
                "600001.SH",
                adapter=adapter,
                as_of="2026-04-21",
                visibility="personal",
            )
