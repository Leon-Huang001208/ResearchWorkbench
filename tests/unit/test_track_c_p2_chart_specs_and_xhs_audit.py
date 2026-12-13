"""Offline unit tests for Track C-P2 knowledge pipelines: V2-3.5b chart specs & V2-3.8 XHS auditor."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.research_web.llm_wiki import audit_research_wiki, init_research_wiki
from research_engine.knowledge.chart_spec_extractor import (
    L2ExtractionBudget,
    deconstruct_report_markdown,
    run_p0_chart_spec_pipeline,
)
from research_engine.knowledge.xhs_auditor import (
    audit_xhs_bloggers,
    detect_crawl_gap_months,
    infer_claim_direction,
    parse_xhs_published_date,
)


def test_v2_3_5b_chart_spec_extraction_and_l2_budget_guard(tmp_path: Path) -> None:
    wiki_root = tmp_path / "wiki"
    init_research_wiki(wiki_root, dry_run=False)

    derived_dir = wiki_root / "00-intake" / "derived" / "abc123"
    derived_dir.mkdir(parents=True)
    md_path = derived_dir / "content.md"
    md_path.write_text(
        "# 债市与宏观流动性深度框架\n"
        "核心观点：社融与 M1-M2 剪刀差见底回升，通常领先 6 个月传导至中国 10Y 国债收益率上行。\n"
        "图表1：中国 10Y 国债收益率与社融增速剪刀差走势\n"
        "图表2：北美云厂 CapEx 与 800G 光模块景气度追踪（领先 2 个季度）\n"
        "风险提示：海外衰退超预期及国内宽信用政策不及预期。\n",
        encoding="utf-8",
    )

    single = deconstruct_report_markdown(
        doc_id="src_test01",
        title="宏观流动性与算力链深度专题",
        markdown_text=md_path.read_text(encoding="utf-8"),
        broker="测试证券",
        sw1="通信",
        publish_date="2026-10-01",
        available_lake_series={"CN_BOND_10Y", "300308.SZ"},
    )
    assert len(single.chart_specs) == 2
    assert single.chart_specs[0].data_binding["verified_in_lake"] is True
    assert single.chart_specs[0].causal_logic["lead_lag_months"] == 6
    assert single.risk_warnings

    queue_file = wiki_root / "00-intake" / "value-triage-queue.json"
    queue_file.write_text(
        json.dumps(
            {
                "P0_deep_framework": [
                    {
                        "doc_id": "src_test01",
                        "title": "宏观流动性与算力链深度专题",
                        "broker": "测试证券",
                        "sw1": "通信",
                        "publish_date": "2026-10-01",
                        "page_count": 48,
                        "markdown_path": str(md_path),
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Guard must reject unapproved bulk L2 execution
    with pytest.raises(PermissionError, match="l2_llm_execution_requires_explicit"):
        run_p0_chart_spec_pipeline(
            wiki_root,
            l2_budget=L2ExtractionBudget(allow_l2_llm=True),
            require_workdisk_uuid=False,
        )

    summary = run_p0_chart_spec_pipeline(
        wiki_root,
        available_lake_series={"CN_BOND_10Y", "300308.SZ"},
        write_wiki_one_hop_limit=5,
        require_workdisk_uuid=False,
    )
    assert summary["p0_reports_processed"] == 1
    assert summary["chart_specs_count"] == 2
    assert summary["tokens_consumed"] == 0
    assert summary["l2_candidates_count"] == 1
    assert summary["wiki_updated_nodes"] == ["ind_sw1_communications"]
    assert Path(summary["catalog_path"]).is_file()
    assert audit_research_wiki(wiki_root).passed is True


def test_v2_3_8_xhs_date_repair_crawl_gap_and_strict_pit_audit(tmp_path: Path) -> None:
    # 1. Strict date parsing (no future +1d leak, Feb 29 leap year fallback, no-date isolation)
    assert (
        parse_xhs_published_date("昨天 12:14 广东", None, "2026-12-04T14:21:00+08:00").iso_date
        == "2026-12-03"
    )
    assert (
        parse_xhs_published_date("4天前 浙江", None, "2026-12-04T14:21:00+08:00").iso_date
        == "2026-11-30"
    )
    assert (
        parse_xhs_published_date("11-16 广东", None, "2026-12-04T14:21:00+08:00").iso_date
        == "2026-11-16"
    )
    # Cross-year boundary: 01-02 observed on 2025-01-01 MUST map to 2024-01-02 (never future 2025-01-02)
    assert (
        parse_xhs_published_date("01-02 广东", None, "2025-01-01T10:00:00+08:00").iso_date
        == "2024-01-02"
    )
    # Leap year Feb 29 observed in non-leap year 2025 MUST fall back to 2024-02-29
    assert (
        parse_xhs_published_date("02-29 广东", None, "2025-01-15T10:00:00+08:00").iso_date
        == "2024-02-29"
    )
    assert (
        parse_xhs_published_date(None, None, "2026-12-04T14:21:00+08:00").origin
        == "missing_isolated"
    )
    assert infer_claim_direction("看好黄金后续有望上涨并创新高") == "bullish"
    assert infer_claim_direction("超长债基面临回调风险建议谨慎减仓") == "bearish"

    gaps, _ = detect_crawl_gap_months(
        ["2025-01-02"] * 6 + ["2025-02-05"] * 2 + ["2025-03-10"] * 6,
        min_posts_per_month=5,
    )
    assert gaps == ["2025-02"]

    # 2. Synthetic Option-A lake (30 trading days: rising Gold ETF, falling Bond ETF)
    lake_db = tmp_path / "research.sqlite3"
    lcon = sqlite3.connect(str(lake_db))
    lcon.executescript("""
        CREATE TABLE bars_daily_raw (
            symbol TEXT, trade_date TEXT, asset_type TEXT,
            open REAL, high REAL, low REAL, close REAL, preclose REAL,
            volume REAL, amount REAL, turnover_rate_pct REAL, pct_chg REAL,
            pe_ttm REAL, pb_mrq REAL, ps_ttm REAL, is_st INTEGER,
            available_at TEXT, pit_basis TEXT, source TEXT
        );
        CREATE TABLE adjustment_factors (
            symbol TEXT, trade_date TEXT, adj_factor REAL, cum_factor REAL, available_at TEXT
        );
        """)
    for i in range(30):
        day = f"2026-10-{i + 1:02d}"
        lcon.execute(
            "INSERT INTO bars_daily_raw VALUES ('518880.SH',?,'etf',5.0,5.1,4.9,?,5.0,1e6,5e6,1,0.5,NULL,NULL,NULL,0,?,'exchange_close','akshare')",
            (day, 5.0 + i * 0.05, day),
        )
        lcon.execute(
            "INSERT INTO bars_daily_raw VALUES ('511260.SH',?,'etf',100.0,100.5,99.5,?,100.0,1e6,1e8,1,-0.2,NULL,NULL,NULL,0,?,'exchange_close','akshare')",
            (day, 100.0 - i * 0.2, day),
        )
    lcon.commit()
    lcon.close()

    # 3. Synthetic XHS SQLite:
    # - Author 1: 4 early gold posts (T+5 & T+20 valid) + 1 late gold post on 10-20 (T+5 valid, T+20 NOT valid!)
    # - Author 2: 3 dated bond posts (T+5 & T+20 valid) + 1 no-date isolated post
    xhs_db = tmp_path / "xhs.sqlite"
    xcon = sqlite3.connect(str(xhs_db))
    xcon.executescript("""
        CREATE TABLE authors (id INTEGER PRIMARY KEY, display_name TEXT, category TEXT);
        CREATE TABLE author_scope_exclusions (author_id INTEGER);
        CREATE TABLE author_inventory_runs (author_id INTEGER, history_end_reached INTEGER);
        CREATE TABLE posts (id INTEGER PRIMARY KEY, author_id INTEGER);
        CREATE TABLE post_observations (
            id INTEGER PRIMARY KEY, post_id INTEGER, observed_at TEXT,
            published_raw TEXT, published_value TEXT, published_precision TEXT, title TEXT
        );
        CREATE TABLE market_contexts (
            id INTEGER PRIMARY KEY, observation_id INTEGER, market TEXT,
            market_date TEXT, stance_time TEXT
        );
        CREATE TABLE claims (
            id INTEGER PRIMARY KEY, market_context_id INTEGER, original_claim TEXT, subject TEXT
        );
        CREATE TABLE claim_outcomes (id INTEGER PRIMARY KEY, claim_id INTEGER, status TEXT);
        """)
    xcon.execute("INSERT INTO authors VALUES (1, '黄金趋势观察', '宏观大类')")
    xcon.execute("INSERT INTO authors VALUES (2, '超长债反向达人', '债基配置')")
    xcon.execute("INSERT INTO author_inventory_runs VALUES (1, 1)")
    for idx, raw_dt in [
        (1, "10-01 广东"),
        (2, "10-02 广东"),
        (3, "10-03 广东"),
        (4, "10-04 广东"),
        (9, "10-20 广东"),
    ]:
        xcon.execute("INSERT INTO posts VALUES (?, 1)", (idx,))
        xcon.execute(
            "INSERT INTO post_observations VALUES (?, ?, '2026-10-25T10:00:00+08:00', ?, NULL, 'relative', '黄金观察')",
            (idx, idx, raw_dt),
        )
        xcon.execute(
            "INSERT INTO market_contexts VALUES (?, ?, '黄金', NULL, 'forward_looking')", (idx, idx)
        )
        xcon.execute(
            "INSERT INTO claims VALUES (?, ?, '黄金大周期看涨有望继续走强创新高', '黄金')",
            (idx, idx),
        )

    for idx in range(5, 9):
        xcon.execute("INSERT INTO posts VALUES (?, 2)", (idx,))
        praw = None if idx == 8 else f"10-0{idx - 4} 上海"
        xcon.execute(
            "INSERT INTO post_observations VALUES (?, ?, '2026-10-25T10:00:00+08:00', ?, NULL, 'relative', '债市早盘')",
            (idx, idx, praw),
        )
        xcon.execute(
            "INSERT INTO market_contexts VALUES (?, ?, '中国债市', NULL, 'forward_looking')",
            (idx, idx),
        )
        xcon.execute(
            "INSERT INTO claims VALUES (?, ?, '超长债基今天看涨有望收大蛋', '超长债')", (idx, idx)
        )
    xcon.commit()
    xcon.close()

    wiki_root = tmp_path / "wiki"
    init_research_wiki(wiki_root, dry_run=False)

    res = audit_xhs_bloggers(
        xhs_db_path=xhs_db,
        lake_db_path=lake_db,
        wiki_root=wiki_root,
        write_wiki_outputs=True,
        require_workdisk_uuid=False,
    )
    assert res["total_authors"] == 2
    assert res["isolated_no_date_posts"] == 1
    # Strict T+5 vs T+20 separation: post 9 (10-20) has T+5 (entry 10-21 -> exit 10-26) but NO T+20!
    assert res["pit_tested_5d_claims"] == 8
    assert res["pit_tested_20d_claims"] == 7
    by_name = {b["display_name"]: b for b in res["bloggers"]}
    assert by_name["黄金趋势观察"]["pit_tested_5d"] == 5
    assert by_name["黄金趋势观察"]["pit_tested_20d"] == 4
    assert by_name["黄金趋势观察"]["combined_verdict"] == "RED_WORTH_TRACKING"
    assert by_name["黄金趋势观察"]["pit_win_rate_20d_pct"] == 100.0
    assert by_name["超长债反向达人"]["combined_verdict"] == "BLACK_LOW_WIN_OR_CONTRARIAN"
    assert by_name["超长债反向达人"]["pit_win_rate_20d_pct"] == 0.0
    ranking_md = (
        wiki_root / "06-methodology" / "xhs-audit" / "xhs_red_black_ranking.md"
    ).read_text(encoding="utf-8")
    assert "小红书 2 财经博主 PIT 打假红黑榜" in ranking_md
    assert audit_research_wiki(wiki_root).passed is True
