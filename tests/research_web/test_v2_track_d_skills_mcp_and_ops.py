"""Offline deterministic tests for Track D M5+M6: 100+ public atomic skills, 31 SW1 specialist routing,
4 GJ PPTX report skills registration, MCP harness / pit-insights dynamic framework bridge,
L0/L1/L2 ops scheduler dry-run & launchd template safety, and Strategy Decay Monitor + Weekly Brief.

100% isolated on tmp_path — safe under RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk (Linux CI).
"""

from __future__ import annotations

import json
import plistlib
import sqlite3
from pathlib import Path

import pytest

from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.capabilities.institute import (
    ATOMIC_INSTITUTE_SLUGS,
    GJ_REPORT_SKILL_SLUGS,
    SPECIALIST_MAX_SKILLS_PER_AGENT,
    SW31_INDUSTRY_SKILL_ROUTES,
    resolve_specialist_committee,
)
from app.research_web.mcp_facade.pit_research_bridge import (
    pit_allocate,
    pit_diagnose_stock,
    pit_dynamic_frameworks,
    pit_quant_factors,
)
from app.research_web.research_skills.report_skills import CAPABILITY_REGISTRATION_MANIFEST
from research_engine.ops.decay_monitor import (
    evaluate_strategy_decay,
    generate_weekly_allocation_brief,
)
from scripts.pit_lake_schedule import (
    render_launchd_plist_templates,
    run_daily_post_close,
    run_intraday_l0,
    run_weekend_dag,
)


def _create_mini_pit_lake(tmp_path: Path) -> Path:
    root = tmp_path / "mini_lake"
    db = root / "lake" / "research.sqlite3"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE stock_universe (
            symbol TEXT PRIMARY KEY, name TEXT, board_type TEXT, sector_sw1 TEXT, tag TEXT
        );
        CREATE TABLE stock_daily_bars (
            symbol TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, close_qfq REAL,
            volume REAL, turnover_rate_pct REAL, pct_chg REAL, pe_ttm REAL, pb_mrq REAL, ps_ttm REAL, is_st INTEGER
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT, trade_date TEXT, asset_type TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL
        );
        CREATE TABLE index_daily_bars (
            symbol TEXT, name TEXT, kind TEXT, trade_date TEXT, close REAL
        );
        CREATE TABLE market_regime_daily (
            trade_date TEXT PRIMARY KEY, available_at TEXT, regime_label TEXT, trend_score REAL,
            breadth_up_ratio REAL, pct_above_ma20 REAL, pct_above_ma60 REAL, limit_up_count INTEGER,
            limit_down_count INTEGER, sentiment_phase TEXT, fan_rotation_speed REAL,
            bubble_temp_score REAL, erp_spread REAL, growth_vs_value_20d REAL, large_vs_small_20d REAL
        );
        CREATE TABLE financials_pit (
            symbol TEXT, stat_date TEXT, available_at TEXT, report_type TEXT,
            roe_avg REAL, yoy_ni REAL, eps_ttm REAL, cash_div_ps REAL, forecast_type TEXT, forecast_chg_up REAL
        );
        CREATE TABLE holder_count_pit (
            symbol TEXT, stat_date TEXT, available_at TEXT, holder_count INTEGER, holder_chg_pct REAL, avg_shares REAL
        );
        CREATE TABLE dragon_tiger_pit (
            symbol TEXT, trade_date TEXT, net_buy REAL, turnover_pct REAL, reason TEXT, interpretation TEXT
        );
        CREATE TABLE pattern_events_pit (
            symbol TEXT, trade_date TEXT, pattern_id TEXT, category TEXT, direction TEXT,
            chip_profit_frac REAL, chip_conc90 REAL, details_json TEXT
        );
        CREATE TABLE pattern_probability_cards (
            pattern_id TEXT PRIMARY KEY, pattern_name TEXT, category TEXT, direction TEXT,
            sample_count INTEGER, stock_count INTEGER, era_span TEXT,
            win_rate_20d REAL, win_rate_60d REAL, avg_ret_60d REAL,
            barrier_success_prob REAL, barrier_fail_prob REAL, barrier_dissipation_prob REAL,
            payoff_ratio REAL, oos_is_win_rate REAL, oos_out_win_rate REAL, oos_stability_pass INTEGER,
            regime_matrix_json TEXT, seven_dim_lift_json TEXT
        );
        CREATE TABLE waves_dual_level (
            symbol TEXT, level TEXT, direction TEXT, t_start TEXT, t_end TEXT, trading_days INTEGER,
            start_price REAL, end_price REAL, ret_total REAL, ret_market_beta REAL,
            ret_industry_beta REAL, ret_alpha REAL, regime_at_start TEXT, era_id TEXT,
            dominant_drivers_json TEXT, capital_type TEXT, is_signal_led INTEGER, confidence REAL
        );
        CREATE TABLE veto_flags_daily (
            symbol TEXT, trade_date TEXT, is_vetoed INTEGER, veto_reasons_json TEXT
        );
        CREATE TABLE dq_quarantine (quarantine_id INTEGER PRIMARY KEY);
        CREATE TABLE quant_factor_catalog (
            factor_id TEXT PRIMARY KEY, factor_name TEXT, category TEXT, formula_desc TEXT,
            oos_ic REAL, oos_rank_ic REAL, oos_icir REAL, quant_audit_status TEXT,
            updated_at TEXT, metadata_json TEXT
        );
        CREATE TABLE framework_backtest_ledgers (
            ledger_id TEXT PRIMARY KEY, framework_id TEXT, as_of_date TEXT,
            oos_cagr REAL, oos_sharpe REAL, oos_max_dd REAL, quant_audit_pass INTEGER,
            details_json TEXT, updated_at TEXT
        );
        CREATE TABLE macro_allocation_signals (
            trade_date TEXT PRIMARY KEY, business_date TEXT, available_at TEXT, pit_basis TEXT,
            regime_label TEXT, equity_weight REAL, bond_weight REAL, gold_weight REAL,
            cash_weight REAL, signals_json TEXT, source TEXT
        );
        CREATE TABLE trade_decision_journal (
            entry_id TEXT PRIMARY KEY, symbol TEXT, action TEXT, trade_date TEXT,
            framework_id TEXT, stop_loss_price REAL, snapshot_7d_json TEXT, notes TEXT, created_at TEXT
        );
        """)
    conn.execute("INSERT INTO stock_universe VALUES ('300308.SZ','中际旭创','CHINEXT','通信','AI')")
    for i in range(25):
        dt = f"2026-11-{i + 1:02d}"
        px = 100.0 + i
        conn.execute(
            "INSERT INTO stock_daily_bars VALUES ('300308.SZ',?,?,?,?,?,?,1000000,2.5,1.0,22.0,4.1,5.0,0)",
            (dt, px, px + 1, px - 1, px, px),
        )
        conn.execute(
            "INSERT INTO bars_daily_raw VALUES ('300308.SZ',?,'stock',?,?,?,?,1000000)",
            (dt, px, px + 1, px - 1, px),
        )
        conn.execute(
            "INSERT INTO index_daily_bars VALUES ('801770.SI','通信','sw1',?,?)",
            (dt, 2000.0 + i * 5),
        )
    conn.execute(
        "INSERT INTO market_regime_daily VALUES ('2026-11-25','2026-11-25','range',58.0,0.52,0.55,0.50,45,8,'neutral',62.0,52.0,4.2,1.5,0.5)"
    )
    conn.execute("INSERT INTO veto_flags_daily VALUES ('300308.SZ','2026-11-25',0,'[]')")
    conn.execute(
        "INSERT INTO quant_factor_catalog VALUES ('low_vol_20d','20日低波','low_vol','desc',0.04,0.042,1.35,'passed','2026-12-13','{\"neutral_rank_ic_mean\":0.035,\"monotonicity_spearman\":0.9}')"
    )
    fw_details = {
        "name": "深度价值低波红利左侧框架",
        "school": "深度价值",
        "selected_evergreen": True,
        "is_metrics": {"max_dd_pct": -12.0},
        "with_kill_switch": {"cagr_pct": 14.5, "max_dd_pct": -9.8, "calmar": 1.48},
        "always_invested": {"cagr_pct": 10.2, "max_dd_pct": -22.5, "calmar": 0.45},
        "kill_switch_ablation": {"dd_reduction_pct": 12.7},
        "four_dim_manual": {
            "tailwind_soil": "震荡/低波",
            "kill_switch_rule": "泡沫>=86",
            "persona_and_execution": "低频",
            "decay_monitor": "120d",
        },
    }
    conn.execute(
        "INSERT INTO framework_backtest_ledgers VALUES ('v2:fw_01','fw_01_deep_value_low_vol_dividend','2026-11-25',12.4,1.15,-8.5,1,?,'2026-12-13')",
        (json.dumps(fw_details, ensure_ascii=False),),
    )
    fw_red = {**fw_details, "name": "衰减测试红灯框架"}
    conn.execute(
        "INSERT INTO framework_backtest_ledgers VALUES ('v2:fw_red','fw_red_decay','2026-11-25',-6.5,-0.20,-28.0,1,?,'2026-12-13')",
        (json.dumps(fw_red, ensure_ascii=False),),
    )
    sched_payload = {
        "as_of_date": "2026-11-25",
        "soil_diagnosis": {
            "regime": "range",
            "fan_rotation_speed": 62.0,
            "bubble_temp_score": 52.0,
        },
        "active_frameworks": [
            {
                "framework_id": "fw_01_deep_value_low_vol_dividend",
                "name": "深度价值低波红利左侧框架",
                "status": "GREEN_ACTIVE",
                "suggested_weight": 0.45,
                "activation_reason": "土壤=range",
            }
        ],
        "dormant_frameworks": [
            {
                "framework_id": "fw_02_extreme_panic_ice_contrarian",
                "status": "RED_DORMANT",
                "sleep_reason": "非恐慌区",
            }
        ],
        "total_active_weight": 0.45,
        "cash_and_shield_weight": 0.55,
        "regime_headline": "箱体震荡结构期",
    }
    conn.execute(
        "INSERT INTO macro_allocation_signals VALUES ('2026-11-25','2026-11-25','2026-11-25','derived_reference','range',0.45,0.25,0.10,0.20,?,'test')",
        (json.dumps(sched_payload, ensure_ascii=False),),
    )
    conn.execute(
        "INSERT INTO trade_decision_journal VALUES ('t1','300308.SZ','buy','2026-11-20','fw_01_deep_value_low_vol_dividend',130.0,'{}','stop loss test','2026-11-20')"
    )
    conn.execute(
        "INSERT INTO pattern_probability_cards VALUES ('vcp_contraction','VCP波动率收敛','breakout','bullish',500,200,'2015..2026',0.58,0.62,0.08,0.45,0.20,0.35,2.2,0.61,0.60,1,'{}','{}')"
    )
    conn.commit()
    conn.close()
    return root


def test_hundred_plus_public_atomic_skills_gj_manifest_and_sw31_routing(tmp_path: Path):
    catalog = CapabilityCatalog(tmp_path)
    listed = catalog.list()
    items = listed["items"]
    by_id = {item["id"]: item for item in items}

    public_skills = [
        i for i in items if i["kind"] == "skill" and i["catalog_visibility"] == "public"
    ]
    assert len(public_skills) >= 100
    assert len(ATOMIC_INSTITUTE_SLUGS) == 57

    # All 4 Track C-P2 GJ PPTX report skills from CAPABILITY_REGISTRATION_MANIFEST are formally registered
    manifest_ids = {row["skill_id"] for row in CAPABILITY_REGISTRATION_MANIFEST}
    assert manifest_ids == set(GJ_REPORT_SKILL_SLUGS)
    for slug in manifest_ids:
        assert slug in by_id
        assert by_id[slug]["catalog_visibility"] == "public"
        assert by_id[slug]["status"] == "enabled"

    # All 31 Shenwan Level-1 industries route deterministically while obeying <= 3 skills/agent
    assert len(SW31_INDUSTRY_SKILL_ROUTES) == 31
    for route in SW31_INDUSTRY_SKILL_ROUTES:
        slug = route["slug"]
        assert slug in by_id
        assert by_id[slug]["institute_group"] == route["group_id"]
        plan = resolve_specialist_committee(
            sector=route["name"], question=f"{route['name']} 周期位置"
        )
        assert plan["sw1_industry"] == route["name"]
        assert plan["sw1_industry_skill"] == slug
        for agent in plan["agents"]:
            assert 1 <= len(agent["skills"]) <= SPECIALIST_MAX_SKILLS_PER_AGENT


def test_pit_bridge_dynamic_frameworks_quant_factors_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    lake = _create_mini_pit_lake(tmp_path)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake))

    fw_res = pit_dynamic_frameworks()
    assert fw_res["available"] is True
    assert fw_res["returned"] == 2
    assert fw_res["meta_regime_schedule"]["total_active_weight"] == 0.45

    qf_res = pit_quant_factors(status="passed")
    assert qf_res["available"] is True
    assert qf_res["returned"] == 1
    assert qf_res["items"][0]["factor_id"] == "low_vol_20d"

    alloc = pit_allocate()
    assert alloc["available"] is True
    assert alloc["meta_regime_schedule"]["as_of_date"] == "2026-11-25"

    diag = pit_diagnose_stock("300308.SZ")
    assert diag["available"] is True
    assert diag["veto_gate"]["is_vetoed"] is False
    assert diag["meta_regime_schedule"] is not None

    # Fail-closed when lake root points to missing / non-WorkDisk path (simulating Linux CI)
    monkeypatch.delenv("RWB_PIT_LAKE_ROOT", raising=False)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", "/dev/null/no-workdisk")
    assert pit_dynamic_frameworks()["available"] is False
    assert pit_quant_factors()["available"] is False


def test_m6_ops_scheduler_decay_monitor_weekly_brief_and_launchd_guard(tmp_path: Path):
    lake = _create_mini_pit_lake(tmp_path)
    db_path = lake / "lake" / "research.sqlite3"
    wiki_root = tmp_path / "mini_wiki"
    (wiki_root / "00-intake" / "chart_specs").mkdir(parents=True)
    (wiki_root / "00-intake" / "value-triage-queue.json").write_text(
        json.dumps(
            [{"id": f"r{i}", "priority": "P0_deep_framework" if i < 5 else "P1"} for i in range(30)]
        ),
        encoding="utf-8",
    )
    wdb = sqlite3.connect(wiki_root / "wiki_index.sqlite")
    wdb.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY)")
    wdb.execute("CREATE TABLE edges (src TEXT, dst TEXT)")
    wdb.execute("INSERT INTO nodes VALUES ('n1')")
    wdb.commit()
    wdb.close()

    # Tier 1: Intraday L0 (0 token, detects stop-loss breach since close 124 <= stop_loss 130)
    t1 = run_intraday_l0(db_path=db_path, dry_run=True)
    assert t1["token_cost"] == 0
    assert t1["alert_count"] == 1
    assert t1["alerts"][0]["type"] == "STOP_LOSS_BREACHED"

    # Tier 2: Daily post-close enforces hard L1/L2 budget caps
    t2 = run_daily_post_close(
        db_path=db_path,
        wiki_root=wiki_root,
        l1_budget_max_items=10,
        l2_budget_max_items=2,
        dry_run=True,
    )
    assert t2["l1_stage"]["scheduled_1hop_items"] == 10
    assert t2["l2_stage"]["scheduled_deep_items"] == 2

    # Tier 3: Weekend DAG + Decay Monitor + Weekly Brief (external push strictly MANUAL_REQUIRED)
    t3 = run_weekend_dag(db_path=db_path, wiki_root=wiki_root, dry_run=True)
    assert t3["wiki_audit"]["sqlite_quick_check"] == "ok"
    assert t3["decay_monitor_summary"]["frameworks_green"] == 1
    assert t3["decay_monitor_summary"]["frameworks_red"] == 1
    assert t3["weekly_brief"]["external_push"]["status"] == "MANUAL_REQUIRED"
    assert t3["weekly_brief"]["external_push"]["executed"] is False

    # Direct Decay Monitor + Weekly Brief file generation
    dec = evaluate_strategy_decay(db_path=db_path)
    assert dec["summary"]["frameworks_green"] == 1
    assert dec["summary"]["frameworks_red"] == 1
    brief = generate_weekly_allocation_brief(db_path=db_path, output_dir=tmp_path / "briefs")
    assert brief["written_file"] is not None
    assert Path(brief["written_file"]).is_file()
    assert brief["external_push"]["status"] == "MANUAL_REQUIRED"

    # Launchd plist rendering into safe dir works & validates XML; installing into ~/Library/LaunchAgents is blocked
    plist_dir = tmp_path / "launchd_templates"
    res = render_launchd_plist_templates(plist_dir)
    assert res["install_status"] == "MANUAL_REQUIRED"
    assert res["installed_to_launch_agents"] is False
    assert len(res["templates_written"]) == 3
    for p in res["templates_written"]:
        parsed = plistlib.loads(Path(p).read_bytes())
        assert parsed["RunAtLoad"] is False

    with pytest.raises(PermissionError, match="launchd_install_blocked"):
        render_launchd_plist_templates(Path.home() / "Library" / "LaunchAgents")


def test_feishu_card_2_0_four_tiers_and_extended_launchd_templates(tmp_path: Path):
    from research_engine.ops.feishu_cards import (
        extract_card_fallback_text,
        validate_feishu_card_payload,
    )
    from research_engine.ops.market_briefs import (
        generate_daily_post_close_brief,
        generate_midday_brief,
        generate_pre_market_brief,
    )
    from scripts.pit_lake_schedule import (
        run_midday_brief,
        run_pre_market,
        run_weekly_brief,
    )

    lake = _create_mini_pit_lake(tmp_path)
    db_path = lake / "lake" / "research.sqlite3"
    wiki_root = tmp_path / "mini_wiki"
    (wiki_root / "00-intake").mkdir(parents=True)

    # 1. Weekly brief card 2.0 validates schema, dual profiles, narrative & zero backticks
    wbrief = generate_weekly_allocation_brief(
        db_path=db_path, output_dir=tmp_path / "briefs", ref_date="2026-12-11"
    )
    assert wbrief["available"] is True
    w_check = validate_feishu_card_payload(wbrief["feishu_card"])
    assert w_check["valid"] is True, w_check
    assert "进攻主档" in wbrief["markdown"]
    assert "稳健均衡档" in wbrief["markdown"]
    assert wbrief["narrative"]["market_tone"]
    assert wbrief["narrative"]["execution_stance"]
    w_fallback = extract_card_fallback_text(wbrief["feishu_card"])
    assert w_fallback
    assert "`" not in w_fallback

    # 2. Daily post-close brief card 2.0 + Markdown archive
    dbrief = generate_daily_post_close_brief(
        db_path=db_path, output_dir=tmp_path / "briefs", ref_date="2026-12-11"
    )
    assert dbrief["available"] is True
    assert dbrief["written_file"] and Path(dbrief["written_file"]).is_file()
    assert validate_feishu_card_payload(dbrief["feishu_card"])["valid"] is True
    assert "`" not in extract_card_fallback_text(dbrief["feishu_card"])

    # 3. Pre-market & Midday brief cards (offline deterministic, zero network)
    pbrief = generate_pre_market_brief(
        db_path=db_path, trade_date="2026-12-14", enable_live_network=False
    )
    assert validate_feishu_card_payload(pbrief["feishu_card"])["valid"] is True
    assert "`" not in extract_card_fallback_text(pbrief["feishu_card"])

    mbrief = generate_midday_brief(db_path=db_path, enable_live_network=False)
    assert validate_feishu_card_payload(mbrief["feishu_card"])["valid"] is True
    assert "`" not in extract_card_fallback_text(mbrief["feishu_card"])

    # 3b. V3/V4 executive formatting, news tagging & calendar cleaning helpers
    from research_engine.ops.feishu_cards import (
        _crowd_badge,
        _fmt_wan_smart,
        _fmt_yi_smart,
        _format_calendar_line,
        _humanize_sleep_reason,
    )
    from research_engine.ops.market_briefs import (
        _classify_news_topic,
        _clean_calendar_theme_title,
        _clean_theme_name,
        _extract_news_speaker,
        _short_lhb_tag,
    )

    assert _clean_theme_name("IT服务II") == "IT服务"
    assert _clean_theme_name("通用设备III") == "通用设备"
    assert _fmt_wan_smart(125383.1, signed=True) == "+12.54 亿"
    assert _fmt_wan_smart(-36438.0, signed=True) == "-3.64 亿"
    assert _fmt_wan_smart(8500.0, signed=True) == "+8,500 万"
    assert _fmt_yi_smart(22255.0) == "2.23 万亿"
    assert "极低拥挤" in _crowd_badge(-1.43)
    assert _short_lhb_tag("机构买入2.1亿元", "") == "机构净买"
    assert _classify_news_topic("美联储宣布维持利率不变") == "宏观"
    assert _classify_news_topic("英伟达发布新一代AI算力芯片") == "科技"
    assert _extract_news_speaker("付鹏：美国经济放缓") == "付鹏"
    assert _clean_calendar_theme_title("2026人工智能大会将于12月21日在北京举行") == "人工智能大会"
    assert "12-21" in _format_calendar_line("12-21  中国 LPR 报价")
    hr = _humanize_sleep_reason(
        "红灯休眠：当前土壤 range_chop 不满足顺风环境 ['bull_main_wave', 'rebound_rotation', 'bull']"
    )
    assert (
        "箱体震荡" in hr and "右侧主升浪" in hr and "range_chop" not in hr and "红灯休眠" not in hr
    )
    assert wbrief["cio_verdict"]["mainline"] and wbrief["cio_verdict"]["risk_and_action"]
    assert isinstance(wbrief["anomaly_radar"], list)
    assert isinstance(wbrief["personal_risk_events"], list)
    assert isinstance(dbrief["sentiment_cycle"], dict)
    assert isinstance(dbrief["soil_trend_20d"], list)

    # 4. Scheduler tiers dry-run
    assert run_pre_market(db_path=db_path, wiki_root=wiki_root, dry_run=True)["status"] == "OK"
    assert run_midday_brief(db_path=db_path, dry_run=True)["status"] == "OK"
    wk = run_weekly_brief(db_path=db_path, wiki_root=wiki_root, dry_run=True)
    assert wk["status"] == "OK"
    assert validate_feishu_card_payload(wk["feishu_card"])["valid"] is True

    # 5. Extended launchd templates include pre-market (08:30), midday (11:35), portfolio-1430 (14:30), post-close (17:15), weekly (Sun 19:30)
    ext_dir = tmp_path / "launchd_ext"
    ext_res = render_launchd_plist_templates(ext_dir, include_extended_briefs=True)
    assert len(ext_res["templates_written"]) == 7
    by_label = {
        plistlib.loads(Path(p).read_bytes())["Label"]: plistlib.loads(Path(p).read_bytes())
        for p in ext_res["templates_written"]
    }
    assert by_label["com.rwb.pit-lake.pre-market"]["StartCalendarInterval"][0]["Hour"] == 8
    assert by_label["com.rwb.pit-lake.midday-brief"]["StartCalendarInterval"][0]["Minute"] == 35
    assert by_label["com.rwb.pit-lake.portfolio-1430"]["StartCalendarInterval"][0]["Hour"] == 14
    assert by_label["com.rwb.pit-lake.portfolio-1430"]["StartCalendarInterval"][0]["Minute"] == 30
    assert by_label["com.rwb.pit-lake.daily-post-close"]["StartCalendarInterval"][0]["Hour"] == 17
    assert by_label["com.rwb.pit-lake.daily-post-close"]["StartCalendarInterval"][0]["Minute"] == 15
    assert by_label["com.rwb.pit-lake.weekly-brief"]["StartCalendarInterval"] == {
        "Weekday": 0,
        "Hour": 19,
        "Minute": 30,
    }


def test_stock_diagnosis_card_renders_pit_schema_and_radar() -> None:
    import json

    from research_engine.ops.feishu_cards import (
        build_stock_diagnosis_card,
        validate_feishu_card_payload,
    )

    payload = {
        "available": True,
        "symbol": "600519.SH",
        "name": "贵州茅台",
        "sector": "食品饮料",
        "as_of_date": "2026-12-18",
        "close": 1516.44,
        "headline_status": "超买过热/筹码拥挤（警惕卖点或移动止盈）",
        "headline_tone": "warning",
        "veto_gate": {"is_vetoed": False, "reasons": [], "position_rule": "通过五大排雷硬红线"},
        "three_horizon_verdict": {
            "short_term_1_15d": "短期站上布林中轨偏强运行",
            "medium_term_1_6m": "中期站稳 MA60 且上方套牢压力轻",
            "long_term_6m_2y": "长期基本面与估值有锚",
        },
        "key_pit_metrics": {
            "pe_ttm": 23.09,
            "pb_mrq": 6.99,
            "latest_pit_roe_pct": 24.5,
            "latest_pit_yoy_ni_pct": -0.2,
            "chip_profit_pct": 97.6,
            "chip_overhead_pressure_pct": 0.2,
            "chip_conc90_pct": 8.7,
            "ma20": 1486.49,
            "ma60": 1384.4,
            "boll": {"lower": 1427.39, "mid": 1486.49, "upper": 1545.58},
        },
        "seven_dim_resonance": {
            "composite_score": 68,
            "scored_count": 7,
            "dimensions": {
                "fundamental": {"score": 69, "evidence": "ROE 24.5%"},
                "prosperity": {"score": 73, "evidence": "行业偏强"},
                "capital": {"score": 72, "evidence": "获利盘 97.6%"},
                "policy": {"score": 60, "evidence": "财报窗口"},
                "sentiment": {"score": 55, "evidence": "中性"},
                "technical": {"score": 68, "evidence": "多头排列"},
                "macro_risk": {"score": 80, "evidence": "稳健"},
            },
        },
        "recent_patterns": [
            {
                "trade_date": "2026-12-08",
                "name": "KDJ超买区(>80)高位死叉预警",
                "direction": "warning",
                "hist_60d_win_pct": 53.0,
            }
        ],
        "valuation_history": [
            {"pe_ttm": 20.0},
            {"pe_ttm": 21.5},
            {"pe_ttm": 22.8},
            {"pe_ttm": 23.5},
            {"pe_ttm": 24.2},
        ],
        "holder_history": [{"holder_chg_pct": -6.09}],
    }
    card = build_stock_diagnosis_card(payload, source="pit_lake")
    v = validate_feishu_card_payload(card)
    assert v["valid"] is True
    raw = json.dumps(card, ensure_ascii=False)
    assert "--" not in raw
    assert "1516.44" in raw
    assert "持有 / 止盈 · 勿追高" in raw
    assert "2年分位" in raw
    assert "股东 -6.1%集中" in raw
    assert "现价盈亏比" in raw
    assert "+1.9%" in raw
    assert "-5.9%" in raw
    assert "#F59E0B" in raw
    assert "刷新诊断" in raw
    assert '"type": "radar"' in raw
    radar_els = [
        el
        for el in (card.get("body") or {}).get("elements") or []
        if el.get("tag") == "chart" and (el.get("chart_spec") or {}).get("type") == "radar"
    ]
    assert radar_els and radar_els[0].get("preview") is False
    radar_spec = radar_els[0]["chart_spec"]
    assert (radar_spec.get("tooltip") or {}).get("visible") is False
    assert ((radar_spec.get("crosshair") or {}).get("categoryField") or {}).get("visible") is False
    assert ((radar_spec.get("crosshair") or {}).get("valueField") or {}).get("visible") is False
    assert "KDJ超买区" in raw

    # Dynamic theme switches to high-prosperity buyable red when strong & non-overbought
    bull_payload = dict(payload)
    bull_payload["headline_tone"] = "bullish"
    bull_payload["key_pit_metrics"] = dict(payload["key_pit_metrics"], chip_profit_pct=65.0)
    bull_payload["seven_dim_resonance"] = dict(payload["seven_dim_resonance"], composite_score=76)
    bull_card = build_stock_diagnosis_card(bull_payload, source="pit_lake")
    bull_raw = json.dumps(bull_card, ensure_ascii=False)
    assert "强烈关注 · 逢低可买" in bull_raw
    assert "#EF4444" in bull_raw

    # Dynamic theme switches to defensive cool slate when weak
    weak_payload = dict(payload)
    weak_payload["headline_tone"] = "bearish"
    weak_payload["key_pit_metrics"] = dict(payload["key_pit_metrics"], chip_profit_pct=20.0)
    weak_payload["seven_dim_resonance"] = dict(payload["seven_dim_resonance"], composite_score=42)
    weak_card = build_stock_diagnosis_card(weak_payload, source="pit_lake")
    weak_raw = json.dumps(weak_card, ensure_ascii=False)
    assert "弱势回避 · 观望为主" in weak_raw
    assert "#64748B" in weak_raw


def test_v4_feishu_cards_design_system_all_types_portfolio_1430_and_degraded_guard(
    tmp_path: Path,
) -> None:
    from research_engine.ops.feishu_cards import (
        CARD_THEME,
        MAX_CARD_UTF8_BYTES,
        build_command_hub_card,
        build_daily_post_close_card,
        build_index_diagnosis_card,
        build_intraday_alert_card,
        build_journal_list_card,
        build_mandate_allocation_card,
        build_midday_card,
        build_pre_market_card,
        build_research_intake_card,
        build_sector_diagnosis_card,
        build_trade_receipt_card,
        build_watchlist_radar_card,
        build_weekly_allocation_card,
        validate_feishu_card_payload,
    )
    from research_engine.ops.market_briefs import (
        generate_midday_brief,
        generate_pre_market_brief,
    )
    from scripts.pit_lake_schedule import run_portfolio_1430

    assert MAX_CARD_UTF8_BYTES == 26_000
    assert CARD_THEME["semantic"]["strong_red"]["hex"] == "#EF4444"
    assert CARD_THEME["semantic"]["warn_amber"]["hex"] == "#F59E0B"
    assert CARD_THEME["semantic"]["neutral_cyan"]["hex"] == "#38BDF8"
    assert CARD_THEME["semantic"]["weak_slate"]["hex"] == "#64748B"
    assert CARD_THEME["semantic"]["veto_crimson"]["hex"] == "#DC2626"
    assert CARD_THEME["chart"]["label_line_width"] == 0

    def _assert_card_strict(card: dict) -> str:
        res = validate_feishu_card_payload(card)
        assert res["valid"] is True, res
        assert res["utf8_bytes"] <= 26_000
        assert res["table_count"] <= 5
        assert res["max_buttons_in_row"] <= 3

        def _walk_charts(node: object) -> None:
            if isinstance(node, dict):
                if node.get("tag") == "chart":
                    assert node.get("preview") is False, node
                for val in node.values():
                    _walk_charts(val)
            elif isinstance(node, list):
                for item in node:
                    _walk_charts(item)

        _walk_charts(card)
        raw = json.dumps(card, ensure_ascii=False)
        assert "range_chop" not in raw
        assert "bull_main_wave" not in raw
        return raw

    # 1. Pre-market card: slimmed (no LHB / hot-themes), closed-market badge & degraded banner
    pre_raw = _assert_card_strict(
        build_pre_market_card(
            {
                "trade_date": "2026-12-19",
                "data_degraded": True,
                "degraded_reason": "DataHub 8088 维护中",
                "market_state": {
                    "regime": "range_chop",
                    "as_of_date": "2026-12-18",
                    "trend_score": 48.0,
                },
                "overnight_markets": [
                    {
                        "symbol": "CHA50.SGX",
                        "name": "富时A50期指",
                        "price": 13500.0,
                        "pct_chg": 0.65,
                        "as_of": "2026-12-19",
                    },
                    {
                        "symbol": "IXIC.US",
                        "name": "纳斯达克",
                        "price": 19500.0,
                        "pct_chg": 0.42,
                        "as_of": "2026-12-17",
                    },
                ],
                "overnight_news": [{"tag": "科技AI", "title": "海外算力需求持续超预期"}],
                "today_calendar": {
                    "themes": ["12-20  人工智能峰会"],
                    "macro": ["12-20  中国 LPR 报价"],
                },
                "capital_flow": {
                    "margin": {
                        "available": True,
                        "as_of_date": "2026-12-18",
                        "balance_bn": 18500.0,
                        "change_bn": 32.5,
                    }
                },
                "portfolio_check": {"positions": []},
            }
        )
    )
    assert "数据降级" in pre_raw
    assert "休·12-17" in pre_raw
    assert "全量龙虎榜" not in pre_raw

    # 2. Midday card: 100% live morning data + clean 2-column Top 5 / Bottom 5 grey panel
    mid_card = build_midday_card(
        {
            "as_of_time": "2026-12-19 11:35",
            "market_pulse": {
                "up_count": 3200,
                "down_count": 1800,
                "amount_bn": 8200.0,
                "estimated_full_day_bn": 14350.0,
                "limit_up_count": 52,
                "limit_down_count": 4,
            },
            "indices": [
                {"symbol": "000001.SH", "name": "上证指数", "price": 3420.5, "pct_chg": 0.48},
                {"symbol": "000680.SH", "name": "科创综指", "price": 1150.2, "pct_chg": 1.35},
            ],
            "sectors_top5": [
                {"name": "通信", "pct_chg": 2.8, "ret5_pct": 4.5},
                {"name": "电子", "pct_chg": 1.9},
                {"name": "计算机", "pct_chg": 1.4},
            ],
            "sectors_bottom5": [
                {"name": "煤炭", "pct_chg": -1.2},
                {"name": "银行", "pct_chg": -0.8},
            ],
            "afternoon_discipline": "早盘温和放量，沿均线低吸不追高。",
            "portfolio_check": {"positions": []},
        }
    )
    mid_raw = _assert_card_strict(mid_card)
    assert "早盘行业轮动" in mid_raw
    assert "早盘实时涨跌" in mid_raw
    assert "▲ 领涨 Top 5" in mid_raw and "▼ 领跌 Bottom 5" in mid_raw
    assert "(5日" not in mid_raw
    assert "1. **通信**" not in mid_raw
    assert "+4.5%" in mid_raw
    assert '"text_align": "right"' in mid_raw
    assert "核心 ETF 强势" not in mid_raw
    assert "涨停热点主线" not in mid_raw
    assert not any(
        el.get("tag") == "chart" for el in (mid_card.get("body") or {}).get("elements") or []
    )
    # Midday without 5d values gracefully falls back to 2 inner columns
    mid_no5d = build_midday_card(
        {
            "as_of_time": "2026-12-19 11:35",
            "sectors_top5": [{"name": "通信", "pct_chg": 2.8}],
            "sectors_bottom5": [{"name": "煤炭", "pct_chg": -1.2}],
            "portfolio_check": {"positions": []},
        }
    )
    mid_no5d_raw = _assert_card_strict(mid_no5d)
    assert "<font color='grey'>早盘</font>" in mid_no5d_raw
    assert "<font color='grey'>5日</font>" not in mid_no5d_raw

    # 3. Post-close card: refresh_tier fixed to daily_post_close + nested 3-col SW1 panel (方案 1)
    post_card = build_daily_post_close_card(
        {
            "as_of_date": "2026-12-18",
            "market_state": {
                "regime": "rebound_rotation",
                "trend_score": 56.0,
                "fan_rotation_speed": 60.0,
            },
            "sw1_top5_1d": [
                {"name": "通信", "ret1_pct": 2.9, "ret5_pct": 5.4},
                {"name": "电子", "ret1_pct": 2.1, "ret5_pct": 3.8},
            ],
            "sw1_bottom5_1d": [
                {"name": "煤炭", "ret1_pct": -1.6, "ret5_pct": -2.7},
                {"name": "银行", "ret1_pct": -0.9, "ret5_pct": -1.2},
            ],
            "etf_top3_1d": [{"name": "芯片ETF", "ret1_pct": 2.4}],
            "dual_profiles": {
                "aggressive": {"equity_pct": 65.0},
                "balanced": {"equity_pct": 45.0},
            },
            "portfolio_check": {"positions": []},
        }
    )
    post_raw = _assert_card_strict(post_card)
    assert '"tier": "daily_post_close"' in post_raw
    assert '"tier": "post_close"' not in post_raw
    assert "二、申万行业轮动" in post_raw
    assert "今日涨跌 · 近5日累计" in post_raw
    assert "括号为近5日累计" not in post_raw
    assert "▲ 领涨 Top 5" in post_raw and "▼ 领跌 Bottom 5" in post_raw
    assert "(5日" not in post_raw
    assert "1. **通信**" not in post_raw
    assert "+5.4%" in post_raw and "-2.7%" in post_raw
    assert "核心 ETF 强势" not in post_raw
    assert "近 5 日主线：" not in post_raw
    sector_panel = next(
        el
        for el in (post_card.get("body") or {}).get("elements") or []
        if el.get("tag") == "column_set"
        and el.get("background_style") == "grey"
        and el.get("flex_mode") == "none"
        and len(el.get("columns") or []) == 1
        and any(c.get("tag") == "column_set" for c in (el["columns"][0].get("elements") or []))
    )
    panel_els = sector_panel["columns"][0]["elements"]
    assert [c["tag"] for c in panel_els] == ["column_set", "hr", "column_set"]
    left_inner = panel_els[0]
    assert left_inner["tag"] == "column_set" and len(left_inner["columns"]) == 3
    assert left_inner["columns"][1]["elements"][0]["text_align"] == "right"
    assert left_inner["columns"][2]["elements"][0]["text_align"] == "right"
    assert not any(
        el.get("tag") == "chart" and (el.get("chart_spec") or {}).get("direction") == "horizontal"
        for el in (post_card.get("body") or {}).get("elements") or []
    )

    # 4. Weekly card with 7-Mandate Switchboard + 2x2 pinned buttons (< 20 KB)
    wk_card = build_weekly_allocation_card(
        {
            "as_of_date": "2026-12-18",
            "market_state": {"regime": "range_chop", "trend_score": 52.0},
            "dual_profiles": {
                "aggressive": {
                    "equity_pct": 55.0,
                    "bond_pct": 25.0,
                    "gold_pct": 10.0,
                    "cash_pct": 10.0,
                    "risk_multiplier": 1.0,
                    "cash_and_shield_weight": 0.45,
                },
                "balanced": {
                    "equity_pct": 38.0,
                    "bond_pct": 37.0,
                    "gold_pct": 15.0,
                    "cash_pct": 10.0,
                    "risk_multiplier": 0.7,
                    "cash_and_shield_weight": 0.62,
                },
            },
            "seven_mandates": {
                "default_mandate_id": "equity_mixed",
                "matrix_rows": [
                    {
                        "mandate_id": "macro_tactical",
                        "short_name": "大类战术",
                        "group_zh": "跨资产",
                        "allocation_summary": "股45/债30/金15/现10",
                        "rebalance_direction": "加仓权益 +5%",
                        "wind_light": {"label": "顺风", "text_color": "red"},
                    },
                    {
                        "mandate_id": "all_weather",
                        "short_name": "全天候",
                        "group_zh": "跨资产",
                        "allocation_summary": "股25/债45/金20/现10",
                        "rebalance_direction": "维持",
                        "wind_light": {"label": "中性", "text_color": "blue"},
                    },
                ],
                "pinned_mandates": [
                    {"mandate_id": "macro_tactical", "short_name": "大类战术"},
                    {"mandate_id": "global_multi_asset", "short_name": "全球配置"},
                    {"mandate_id": "all_weather", "short_name": "全天候"},
                    {"mandate_id": "sector_rotation", "short_name": "行业轮动"},
                ],
            },
            "decay_meta_consistency": {"verified": True},
            "portfolio_check": {"positions": []},
        }
    )
    wk_raw = _assert_card_strict(wk_card)
    assert "CIO 7 大标准模型组合总控台" in wk_raw
    assert '"rwb_action": "mandate"' in wk_raw
    assert len(wk_raw.encode("utf-8")) < 20_000

    # 5. Live Portfolio Card (empty + active)
    empty_port_raw = _assert_card_strict(build_journal_list_card([]))
    assert "当前空仓（安全 100%）" in empty_port_raw
    active_port_raw = _assert_card_strict(
        build_journal_list_card(
            portfolio={
                "open_positions": [
                    {
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "avg_cost": 120.0,
                        "current_price": 128.4,
                        "day_change_pct": 1.8,
                        "unrealized_pnl_pct": 7.0,
                        "stop_loss_price": 112.0,
                        "stop_cushion_pct": 14.64,
                        "risk_light": "green",
                        "sizing_label": "实盘股数",
                    }
                ],
                "closed_trades": [
                    {
                        "symbol": "600519.SH",
                        "name": "贵州茅台",
                        "avg_cost": 1480.0,
                        "sell_price": 1560.0,
                        "realized_pnl_pct": 5.41,
                        "close_date": "2026-12-10",
                    }
                ],
                "summary": {
                    "open_count": 1,
                    "closed_count": 1,
                    "equal_weight_mode": False,
                    "portfolio_pnl_pct": 7.0,
                    "today_pnl_pct": 1.8,
                    "min_stop_cushion_pct": 14.64,
                    "worst_risk_light": "green",
                    "concentration_warnings": [],
                },
            }
        )
    )
    assert "中际旭创" in active_port_raw and "历史已平仓记录" in active_port_raw

    # 6. Intraday Alert Card (2-tier: hard red & near orange)
    hard_alert_raw = _assert_card_strict(
        build_intraday_alert_card(
            {
                "checked_positions": 2,
                "executed_at": "2026-12-19T10:30:00Z",
                "alerts": [
                    {
                        "type": "STOP_LOSS_BREACHED",
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "close": 106.5,
                        "avg_cost": 120.0,
                        "stop_loss_price": 108.0,
                    }
                ],
            }
        )
    )
    assert '"template": "red"' in hard_alert_raw and "严禁向下摊平" in hard_alert_raw
    near_alert_raw = _assert_card_strict(
        build_intraday_alert_card(
            {
                "checked_positions": 2,
                "executed_at": "2026-12-19T10:30:00Z",
                "alerts": [
                    {
                        "type": "STOP_LOSS_NEAR",
                        "symbol": "600519.SH",
                        "name": "贵州茅台",
                        "close": 1470.0,
                        "stop_loss_price": 1450.0,
                        "cushion_pct": 1.38,
                    }
                ],
            }
        )
    )
    assert '"template": "orange"' in near_alert_raw

    # 7. Native Index, SW1 Sector, Mixed Watchlist (empty + populated), Mandate Diff, Intake, Hub & Receipt
    idx_raw = _assert_card_strict(
        build_index_diagnosis_card(
            {
                "available": True,
                "symbol": "000680.SH",
                "name": "科创综指",
                "asset_type": "index",
                "as_of_date": "2026-12-18",
                "close": 1152.3,
                "pct_chg_1d": 1.25,
                "ret_20d_pct": 6.4,
                "ret_60d_pct": 14.2,
                "rating": "偏多跟踪 · 回踩低吸",
                "short_tag": "回踩低吸",
                "price_ladder": {
                    "boll_upper": 1210.0,
                    "ma20": 1120.0,
                    "boll_lower": 1055.0,
                    "ma60": 1030.0,
                },
                "series_60d": [
                    {"date": f"2026-11-{i+1:02d}", "close": 1080.0 + i * 3} for i in range(12)
                ],
                "top_constituents": [
                    {
                        "symbol": "688981.SH",
                        "name": "中芯国际",
                        "weight_pct": 4.2,
                        "pct_chg_1d": 2.1,
                    }
                ],
                "tracking_footnote": "科创综指 ETF（高流动性场内跟踪工具）",
            }
        )
    )
    assert "科创综指" in idx_raw and "场内参考工具" in idx_raw

    sec_raw = _assert_card_strict(
        build_sector_diagnosis_card(
            {
                "available": True,
                "index_code": "801770.SI",
                "sector_name": "通信",
                "as_of_date": "2026-12-18",
                "ret_20d_pct": 8.2,
                "ret_60d_pct": 19.5,
                "crowding_label": "拥挤中性",
                "cycle_stage": "景气上行期",
                "top_leaders": [
                    {
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "close": 134.0,
                        "ret_20d_pct": 12.1,
                        "resonance_score": 78,
                        "ref_stop_loss": 118.0,
                    }
                ],
            }
        )
    )
    assert "通信 · 行业诊断" in sec_raw and "中际旭创" in sec_raw

    wl_empty_raw = _assert_card_strict(build_watchlist_radar_card({"is_empty": True, "items": []}))
    assert (
        "一键加入 科创综指" in wl_empty_raw
        and "一键加入 恒生科技" in wl_empty_raw
        and "一键加入 纳斯达克" in wl_empty_raw
    )
    wl_full_raw = _assert_card_strict(
        build_watchlist_radar_card(
            {
                "is_empty": False,
                "total_count": 2,
                "buy_zone_count": 1,
                "alert_count": 0,
                "items": [
                    {
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "asset_type": "stock",
                        "price": 122.0,
                        "pct_chg_1d": -1.2,
                        "score": 76,
                        "short_tag": "逢低可买",
                        "buy_zone_triggered": True,
                        "buy_zone_reason": "回踩MA20",
                    },
                    {
                        "symbol": "000680.SH",
                        "name": "科创综指",
                        "asset_type": "index",
                        "price": 1152.3,
                        "pct_chg_1d": 1.25,
                        "score": 68,
                        "short_tag": "偏多跟踪",
                        "dist_to_ma20_pct": 2.9,
                    },
                ],
            }
        )
    )
    assert "可买区" in wl_full_raw

    mandate_raw = _assert_card_strict(
        build_mandate_allocation_card(
            {
                "available": True,
                "mandate_id": "all_weather",
                "name": "全天候风险平价组合",
                "short_name": "全天候",
                "group_zh": "跨资产大类",
                "as_of_date": "2026-12-18",
                "regime_zh": "箱体震荡",
                "asset_class_weights": {"equity": 25.0, "bond": 45.0, "gold": 20.0, "cash": 10.0},
                "weights": [
                    {"symbol": "CN_BOND_10Y", "name": "10Y国债", "weight_pct": 45.0},
                    {"symbol": "000300.SH", "name": "沪深300", "weight_pct": 25.0},
                    {"symbol": "GC.CMX", "name": "COMEX黄金", "weight_pct": 20.0},
                    {"symbol": "CASH_CNY", "name": "现金", "weight_pct": 10.0},
                ],
                "rebalance_diff": {
                    "summary_direction": "结构换仓",
                    "one_way_turnover_pct": 4.0,
                    "items": [
                        {
                            "symbol": "GC.CMX",
                            "name": "COMEX黄金",
                            "prev_weight_pct": 16.0,
                            "curr_weight_pct": 20.0,
                            "delta_pct": 4.0,
                            "action": "加仓",
                        }
                    ],
                },
                "kill_switch": {
                    "triggered": False,
                    "rule": "股债金同步回撤>8%切现金",
                    "reason": "常态运行",
                },
                "diagnosable_underlyings": [
                    {"symbol": "000300.SH", "name": "沪深300", "asset_type": "index"}
                ],
            },
            is_default=True,
        )
    )
    assert "全天候风险平价组合" in mandate_raw and "加仓 +4.0%" in mandate_raw

    intake_raw = _assert_card_strict(
        build_research_intake_card(
            {
                "intake_kind": "pdf",
                "filename": "optical_800g.pdf",
                "report": {
                    "scanned_files": 1,
                    "ingested_files": 1,
                    "total_atoms": 6,
                    "touched_nodes": ["ind_sw1_communications"],
                },
                "key_points": ["北美云厂商资本开支持续上修", "800G/1.6T 光模块放量"],
                "linked_symbols": [{"symbol": "300308.SZ", "name": "中际旭创"}],
            }
        )
    )
    assert "optical_800g.pdf" in intake_raw and "中际旭创" in intake_raw

    hub_raw = _assert_card_strict(
        build_command_hub_card(
            default_mandate_name="全天候", open_positions_count=2, watchlist_count=5
        )
    )
    assert "盘前早参" in hub_raw and "自选雷达" in hub_raw

    for act in ("buy", "stop", "sell"):
        _assert_card_strict(
            build_trade_receipt_card(
                {
                    "action": act,
                    "symbol": "300308.SZ",
                    "name": "中际旭创",
                    "price": 128.0,
                    "shares": 100,
                    "stop_loss_price": 115.0,
                    "old_stop_loss_price": 108.0,
                    "avg_cost": 120.0,
                    "realized_pnl_pct": 6.67,
                    "entry_id": "tdj_test",
                }
            )
        )

    # 8. Trading-day 14:30 scheduler: pushes when open positions exist, silently skips when 0 open positions
    lake = _create_mini_pit_lake(tmp_path)
    db_path = lake / "lake" / "research.sqlite3"
    p1430_active = run_portfolio_1430(db_path=db_path, dry_run=True)
    assert p1430_active["status"] == "OK" and p1430_active["should_push"] is True
    assert validate_feishu_card_payload(p1430_active["feishu_card"])["valid"] is True

    with sqlite3.connect(db_path) as conn:
        conn.execute("DELETE FROM trade_decision_journal")
        conn.commit()
    p1430_empty = run_portfolio_1430(db_path=db_path, dry_run=True)
    assert p1430_empty["status"] == "SKIPPED_NO_OPEN_POSITIONS"
    assert p1430_empty["should_push"] is False
    assert p1430_empty["feishu_card"] is None

    # 9. Degraded DataHub failure test (NEVER falls back to raw external urllib)
    class _FailingDataHubClient:
        def execute_tool_sync(self, tool_name, arguments=None, **kwargs):
            return {
                "ok": False,
                "degraded": True,
                "source_tool": tool_name,
                "rows": [],
                "error": "connection_refused",
            }

        def execute_many_sync(self, calls, **kwargs):
            return {
                c.get("key", c["tool_name"]): {
                    "ok": False,
                    "degraded": True,
                    "source_tool": c["tool_name"],
                    "rows": [],
                    "error": "connection_refused",
                }
                for c in calls
            }

    deg_pre = generate_pre_market_brief(
        db_path=db_path,
        trade_date="2026-12-19",
        enable_live_network=True,
        datahub_client=_FailingDataHubClient(),
    )
    assert deg_pre["data_degraded"] is True
    assert "数据降级" in json.dumps(deg_pre["feishu_card"], ensure_ascii=False)

    deg_mid = generate_midday_brief(
        db_path=db_path,
        enable_live_network=True,
        datahub_client=_FailingDataHubClient(),
    )
    assert deg_mid["data_degraded"] is True
    assert "数据降级" in json.dumps(deg_mid["feishu_card"], ensure_ascii=False)


def test_pre_market_datahub_official_schedule_commodities_and_yield_flags(tmp_path: Path):
    """Verify official_schedule source_id routing, XAUUSD/WTI multi-bar spot normalization, and yield/FX flags."""
    from research_engine.ops.feishu_cards import build_pre_market_card, validate_feishu_card_payload
    from research_engine.ops.market_briefs import (
        fetch_overnight_markets_via_datahub,
        fetch_today_calendar_summary,
    )

    recorded_calls: list[dict] = []

    class _MockDataHub:
        def execute_many_sync(self, calls, **kwargs):
            recorded_calls.extend(calls)
            out = {}
            for c in calls:
                key = c.get("key", c["tool_name"])
                args = c.get("arguments") or {}
                if c["tool_name"] == "get_index_quote" and args.get("index_set") == "global-v1":
                    out[key] = {
                        "ok": True,
                        "degraded": False,
                        "rows": [
                            {
                                "index_id": "NASDAQ",
                                "price": 24888.18,
                                "change_pct": 1.92,
                                "as_of": "2026-12-18",
                            }
                        ],
                    }
                elif c["tool_name"] == "get_index_quote" and args.get("index") == "USDCNH":
                    out[key] = {
                        "ok": True,
                        "degraded": False,
                        "rows": [
                            {
                                "index_id": "USDCNH",
                                "price": 7.285,
                                "change_pct": -0.12,
                                "as_of": "2026-12-18",
                            }
                        ],
                    }
                elif c["tool_name"] == "get_commodity_spot" and args.get("asset") == "XAUUSD":
                    out[key] = {
                        "ok": True,
                        "degraded": False,
                        "rows": [
                            {
                                "asset": "XAUUSD",
                                "date": "2026-12-17",
                                "close": 3694.65,
                                "pct_chg": 1.0,
                            },
                            {
                                "asset": "XAUUSD",
                                "date": "2026-12-18",
                                "close": 3658.02,
                                "pct_chg": -0.9914,
                            },
                        ],
                    }
                elif c["tool_name"] == "get_commodity_spot" and args.get("asset") == "WTI":
                    out[key] = {
                        "ok": True,
                        "degraded": False,
                        "rows": [
                            {"asset": "WTI", "date": "2026-12-17", "close": 80.0, "pct_chg": None},
                            {"asset": "WTI", "date": "2026-12-18", "close": 81.2, "pct_chg": None},
                        ],
                    }
                elif (
                    c["tool_name"] == "get_economic_calendar"
                    and args.get("scope") == "official_schedule"
                    and args.get("source_id") == "fed_fomc"
                ):
                    out[key] = {
                        "ok": True,
                        "degraded": False,
                        "rows": [
                            {
                                "occurrence_start": "2026-12-30",
                                "title": "FOMC meeting",
                                "category": "macro",
                            }
                        ],
                    }
                else:
                    out[key] = {"ok": False, "degraded": True, "rows": [], "error": "http_400"}
            return out

    client = _MockDataHub()
    ov_rows, degraded, _ = fetch_overnight_markets_via_datahub(
        db_path=tmp_path / "missing.sqlite3", datahub_client=client
    )
    assert degraded is False
    by_sym = {row["symbol"]: row for row in ov_rows}
    assert by_sym["XAUUSD"]["name"] == "现货黄金"
    assert by_sym["XAUUSD"]["price"] == 3658.02
    assert by_sym["XAUUSD"]["pct_chg"] == -0.99
    assert by_sym["WTI"]["name"] == "WTI 原油"
    assert by_sym["WTI"]["price"] == 81.2
    assert by_sym["WTI"]["pct_chg"] == 1.5  # derived from 81.2 / 80.0 - 1
    assert by_sym["USDCNH"]["is_fx"] is True

    cal = fetch_today_calendar_summary(
        "2026-12-20",
        horizon_days=7,
        datahub_client=client,
        db_path=tmp_path / "missing.sqlite3",
    )
    # All 3 official_schedule calls passed explicit source_id
    off_source_ids = {
        (c.get("arguments") or {}).get("source_id")
        for c in recorded_calls
        if c["tool_name"] == "get_economic_calendar"
        and (c.get("arguments") or {}).get("scope") == "official_schedule"
    }
    assert off_source_ids == {"fed_fomc", "bls_cpi", "bls_jobs"}
    # 14D expansion caught 2026-12-30 FOMC and localized its title
    assert cal["macro"] == ["12-30  美联储 FOMC 议息会议"]

    # Yield (%) / bp & FX (4dp) rendering + non-blank empty calendar fallback
    card = build_pre_market_card(
        {
            "trade_date": "2026-12-20",
            "market_state": {"as_of_date": "2026-12-18", "regime": "range_chop"},
            "overnight_markets": [
                by_sym["XAUUSD"],
                by_sym["WTI"],
                by_sym["USDCNH"],
                {
                    "symbol": "US_BOND_10Y",
                    "name": "10Y美债收益率",
                    "price": 4.98,
                    "pct_chg": -1.0,
                    "as_of": "2026-12-18",
                    "is_yield": True,
                },
            ],
            "today_calendar": {"macro": [], "themes": [], "corporate": []},
            "portfolio_check": {"positions": []},
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    raw = json.dumps(card, ensure_ascii=False)
    assert "4.98%" in raw and "-1.0bp" in raw
    assert "7.2850" in raw
    assert "未来 7 日暂无重磅宏观/产业排期。" in raw
    assert "核心催化精选" in raw
    assert "已去重同人发言与调研水讯" not in raw
    assert "两融资金风向" not in raw
    assert "四、今日策略观察机会（Top 5）" in raw
    assert not any(
        el.get("tag") == "chart" for el in (card.get("body") or {}).get("elements") or []
    )


def test_kpi_strip_single_row_flow_and_mode_differentiation():
    """Verify single 4-col flow KPI row and tailored labels across pre_market, post_close, and weekly."""
    from research_engine.ops.feishu_cards import (
        build_daily_post_close_card,
        build_pre_market_card,
        build_weekly_allocation_card,
        validate_feishu_card_payload,
    )

    ms = {
        "as_of_date": "2026-12-18",
        "regime": "range_chop",
        "trend_score": 36.9,
        "fan_rotation_speed": 66.0,
        "bubble_temp_score": 28.2,
        "erp_spread": 2.45,
        "volume_expansion_ratio": 1.18,
        "limit_up_count": 72,
        "limit_down_count": 3,
        "consec_limit_up_count": 11,
        "broken_board_rate": 0.24,
        "median_pe": 23.4,
        "breadth_up_ratio": 0.62,
        "pct_above_ma20": 0.54,
        "pct_above_ma60": 0.48,
        "sentiment_phase": "ferment",
    }

    def _find_flow_kpi(card: dict, *, expected_count: int = 1) -> dict:
        assert validate_feishu_card_payload(card)["valid"] is True
        raw = json.dumps(card, ensure_ascii=False)
        assert "quadsect" not in raw
        assert "--" not in raw
        matches = [
            el
            for el in (card.get("body") or {}).get("elements") or []
            if el.get("tag") == "column_set"
            and el.get("background_style") == "grey"
            and el.get("flex_mode") == "flow"
            and len(el.get("columns") or []) == 4
        ]
        assert len(matches) == expected_count
        assert all(c.get("weight") == 1 for c in matches[0]["columns"])
        return matches[0]

    pre_card = build_pre_market_card(
        {
            "trade_date": "2026-12-20",
            "market_state": ms,
            "overnight_markets": [
                {
                    "name": "富时A50期指",
                    "price": 12805.42,
                    "pct_chg": 0.23,
                    "as_of": "2026-12-19",
                },
                {
                    "name": "纳斯达克",
                    "price": 21622.98,
                    "pct_chg": 1.92,
                    "as_of": "2026-12-18",
                },
                {
                    "name": "现货黄金",
                    "price": 3658.02,
                    "pct_chg": -0.99,
                    "as_of": "2026-12-18",
                },
                {
                    "name": "日经225",
                    "price": 39100.0,
                    "pct_chg": 0.4,
                    "as_of": "2026-12-16",
                },
                {
                    "name": "10Y美债收益率",
                    "price": 4.98,
                    "pct_chg": -1.0,
                    "as_of": "2026-12-18",
                    "is_yield": True,
                },
                {
                    "name": "10Y国债收益率",
                    "price": 1.51,
                    "pct_chg": 1.5,
                    "as_of": "2026-12-18",
                    "is_yield": True,
                },
            ],
            "portfolio_check": {"positions": []},
        }
    )
    pre_kpi = _find_flow_kpi(pre_card)
    pre_txt = json.dumps(pre_kpi, ensure_ascii=False)
    for token in (
        "大盘趋势",
        "<font color='orange'>**36.9**</font>",
        "量能水位",
        "<font color='red'>**1.18x**</font>",
        "放量承接",
        "板块轮动",
        "<font color='orange'>**66.0**</font>",
        "偏快·少追高",
        "赚钱效应",
        "<font color='red'>**72 涨停**</font>",
        "<font color='red'>炸板 24.0%</font>",
    ):
        assert token in pre_txt
    assert "大盘趋势分" not in pre_txt
    pre_tables = [
        el for el in (pre_card.get("body") or {}).get("elements") or [] if el.get("tag") == "table"
    ]
    assert len(pre_tables) == 1
    assert pre_tables[0]["page_size"] == 10
    assert len(pre_tables[0]["rows"]) == 4  # excludes 2 yield rows
    row_names = [r["name"] for r in pre_tables[0]["rows"]]
    assert "现货黄金" in row_names and "纳斯达克" in row_names
    assert all("12-18" not in nm for nm in row_names)
    assert "日经225 (休·12-16)" in row_names
    pre_card_raw = json.dumps(pre_card, ensure_ascii=False)
    assert "利率锚" in pre_card_raw and "10Y美债 **4.98%**" in pre_card_raw
    assert "10Y国债 **1.51%**" in pre_card_raw
    assert [c["display_name"] for c in pre_tables[0]["columns"]] == [
        "跨资产基准",
        "最新价",
        "涨跌幅",
    ]
    assert [c["width"] for c in pre_tables[0]["columns"]] == ["122px", "90px", "82px"]

    post_card = build_daily_post_close_card(
        {
            "as_of_date": "2026-12-18",
            "market_state": ms,
            "cross_asset_perf": [
                {"name": "上证指数", "close": 3400.0, "pct_chg": 1.2, "ret5_pct": 2.5},
            ],
            "portfolio_check": {"positions": []},
        }
    )
    post_kpi = _find_flow_kpi(post_card)
    post_txt = json.dumps(post_kpi, ensure_ascii=False)
    for token in ("大盘趋势", "板块轮动", "量能水位", "赚钱效应", "**72 涨停**", "炸板 24.0%"):
        assert token in post_txt
    assert "涨停 / 炸板" not in post_txt
    post_tables = [
        el for el in (post_card.get("body") or {}).get("elements") or [] if el.get("tag") == "table"
    ]
    assert post_tables and [c["width"] for c in post_tables[0]["columns"]] == [
        "116px",
        "92px",
        "92px",
    ]
    post_full = json.dumps(post_card, ensure_ascii=False)
    assert "连板" in post_full and "跌停" in post_full
    assert "盘后复盘 12-18 · PIT 研究湖 · 仅供参考" in post_full
    assert "近45日~未来14日无解禁、质押爆仓及业绩变脸雷" in post_full

    wk_kpi = _find_flow_kpi(
        build_weekly_allocation_card(
            {
                "as_of_date": "2026-12-18",
                "market_state": ms,
                "dual_profiles": {"aggressive": {"equity_pct": 55}, "balanced": {"equity_pct": 40}},
                "portfolio_check": {"positions": []},
            }
        ),
        expected_count=1,
    )
    wk_txt = json.dumps(wk_kpi, ensure_ascii=False)
    for token in (
        "大盘趋势",
        "估值温度",
        "股债ERP",
        "2.45%",
        "全A估值",
        "23.4x",
        "低估区间",
    ):
        assert token in wk_txt
    assert "股债 ERP" not in wk_txt and "全A中位数PE" not in wk_txt

    # Executive box slimming, zero duplicate overnight/LHB, unified broken-board rate, operational subtitle
    from research_engine.ops.market_briefs import synthesize_cio_verdict

    unified_ms = dict(ms, broken_board_rate=0.395)
    ctx_for_cio = {
        "market_state": unified_ms,
        "sentiment_cycle": {
            "available": True,
            "cycle_phase": "分歧",
            "max_streak": 4,
            "broken_board_rate_pct": 39.5,
        },
        "hot_themes": [{"theme": "算力"}],
        "sw1_top5_1d": [{"name": "通信"}],
        "sw1_bottom5_1d": [{"name": "煤炭"}],
        "dual_profiles": {"aggressive": {"equity_pct": 35.0}},
        "default_mandate_equity_cap": 37.0,
        "capital_flow": {"lhb": {"net_buy_total_mn": 120_000.0}},
        "anomaly_radar": ["龙虎榜席位净买合计达 +12.00 亿元", "申万行业异动：通信跃升 12 位"],
    }
    cio = synthesize_cio_verdict(
        ctx_for_cio, live_lead="美股偏暖（纳斯达克 +1.92% / 标普500 +1.46%）; 黄金微跌"
    )
    assert "39.5%" in cio["core_tension"]
    assert "龙虎榜" not in cio["mainline"]
    assert ";" not in cio["mainline"]
    assert "日内防御回流通信；微观涨停聚焦算力" in cio["mainline"]
    assert "权益上限压至 37%" in cio["risk_and_action"]
    assert "35%" not in cio["risk_and_action"]

    sample_cands = [
        {
            "symbol": "601766.SH",
            "name": "中国中车",
            "strategy_tag": "低波价值红利",
            "close": 7.62,
            "ret20_pct": 4.2,
            "sector": "轨道交通",
            "resonance_score": 77,
            "pe_ttm": 15.1,
            "ref_stop_loss": 7.01,
            "rr_ratio": 2.3,
        },
        {
            "symbol": "601390.SH",
            "name": "中国中铁",
            "strategy_tag": "低波价值红利",
            "close": 6.18,
            "ret20_pct": 2.1,
            "sector": "建筑装饰",
            "resonance_score": 75,
            "ref_stop_loss": 5.69,
            "rr_ratio": 2.1,
        },
        {
            "symbol": "601668.SH",
            "name": "中国建筑",
            "strategy_tag": "低波价值红利",
            "close": 5.84,
            "ret20_pct": -1.3,
            "sector": "建筑装饰",
            "resonance_score": 74,
            "pe_ttm": 6.0,
        },
        {
            "symbol": "300308.SZ",
            "name": "中际旭创",
            "strategy_tag": "动量精选",
            "close": 142.5,
            "ret20_pct": 18.4,
            "sector": "通信",
            "resonance_score": 82,
            "rr_ratio": 2.4,
        },
    ]

    pre_card_cio = build_pre_market_card(
        {
            "trade_date": "2026-12-20",
            "market_state": unified_ms,
            "dual_profiles": {"aggressive": {"equity_pct": 35.0}},
            "default_mandate_name": "大类战术",
            "default_mandate_equity_cap": 37.0,
            "narrative": {
                "market_tone": "箱体震荡",
                "live_lead": "美股偏暖（纳斯达克 +1.92% / 标普500 +1.46%）",
            },
            "cio_verdict": cio,
            "anomaly_radar": ctx_for_cio["anomaly_radar"],
            "overnight_news": [
                {
                    "tag": "宏观",
                    "title": "中国社科院预测基准情形下明年我国GDP增速约为4.5%至4.6%，财政与货币政策将协同发力稳增长并扩大有效投资需求",
                },
                {
                    "tag": "科技AI",
                    "title": "国家数据局深化数算融合应用发展可信公共云",
                },
            ],
            "strategy_candidates": sample_cands,
            "portfolio_check": {
                "positions": [
                    {"symbol": "600519.SH", "name": "贵州茅台", "stop_cushion_pct": 6.5},
                ],
                "summary": {"portfolio_pnl_pct": 2.4, "min_stop_cushion_pct": 6.5},
            },
            "personal_risk_events": [],
        }
    )
    assert validate_feishu_card_payload(pre_card_cio)["valid"] is True
    subtitle_txt = pre_card_cio["header"]["subtitle"]["content"]
    assert subtitle_txt == "承接 12-18 基线 · 权益上限 37%，控仓轮动"
    assert "箱体震荡" not in subtitle_txt
    exec_box_txt = pre_card_cio["body"]["elements"][0]["columns"][0]["elements"][0]["content"]
    assert exec_box_txt.count("美股偏暖") == 1
    assert "核心定性：" not in exec_box_txt
    assert "隔夜外盘定调" not in exec_box_txt
    assert "**主线**" in exec_box_txt and "**矛盾**" in exec_box_txt and "**策略**" in exec_box_txt
    assert "**异动**" in exec_box_txt
    assert "权益上限压至 37%" in exec_box_txt
    pre_full = json.dumps(pre_card_cio, ensure_ascii=False)
    assert "炸板率 39.5%" in pre_full and "<font color='orange'>炸板 39.5%</font>" in pre_full
    assert "7维共振 · 已排雷" in pre_full
    assert "🟢" not in pre_full and "●" not in pre_full

    # Verify candidates table explicit pixel widths (110/84/106 = 300px) & compact cells
    body_els = (pre_card_cio.get("body") or {}).get("elements") or []
    cand_tables = [el for el in body_els if el.get("tag") == "table"]
    assert len(cand_tables) == 1
    assert [c["display_name"] for c in cand_tables[0]["columns"]] == [
        "标的/策略",
        "现价/20日",
        "行业 / PE·止损",
    ]
    assert [c["width"] for c in cand_tables[0]["columns"]] == ["96px", "80px", "124px"]
    assert "低波红利" in cand_tables[0]["rows"][0]["stock"]
    assert "PE15·损7.01" in cand_tables[0]["rows"][0]["meta"]
    assert "损5.69·2.1:1" in cand_tables[0]["rows"][1]["meta"]

    # Verify 3 quick-diagnose buttons (cross-strategy round-robin) & 3-button symmetrical footer
    three_btn_sets = [
        el
        for el in body_els
        if el.get("tag") == "column_set"
        and el.get("flex_mode") == "none"
        and len(el.get("columns") or []) == 3
        and all(
            (c.get("elements") or [{}])[0].get("tag") == "button" for c in (el.get("columns") or [])
        )
    ]
    assert len(three_btn_sets) == 2
    assert [c["elements"][0]["text"]["content"] for c in three_btn_sets[0]["columns"]] == [
        "诊·中国中车",
        "诊·中际旭创",
        "诊·中国中铁",
    ]
    assert [c["elements"][0]["text"]["content"] for c in three_btn_sets[1]["columns"]] == [
        "刷新简报",
        "持仓账本",
        "自选雷达",
    ]
    assert three_btn_sets[1]["columns"][2]["elements"][0]["behaviors"][0]["value"] == {
        "rwb_action": "watch"
    }

    # Verify bottom portfolio + risk sweep grey box parity (37% matches top executive box & subtitle)
    port_boxes = [
        el
        for el in body_els
        if el.get("tag") == "column_set"
        and el.get("background_style") == "grey"
        and len(el.get("columns") or []) == 1
        and "持仓" in str((el["columns"][0].get("elements") or [{}])[0].get("content", ""))
        and "扫雷" in str((el["columns"][0].get("elements") or [{}])[0].get("content", ""))
    ]
    assert len(port_boxes) == 1
    port_box_txt = port_boxes[0]["columns"][0]["elements"][0]["content"]
    assert "盈亏" in port_box_txt and "上限 **37%**" in port_box_txt
    assert "通过" in port_box_txt and "｜" not in port_box_txt
    assert "35%" not in pre_full

    # Verify ZERO cockpit web URL button, compact 1-line footer, tag-led news
    assert "打开 PIT 投研指挥舱" not in pre_full
    assert "打开指挥舱" not in pre_full
    assert "open_url" not in pre_full
    assert "盘前早参 12-20 · 基线 12-18 · 仅供参考" in pre_full
    assert "1. <font" not in pre_full
    assert "<font color='orange'>**[宏观]**</font>" in pre_full
    assert "…" in pre_full


def test_pre_market_partial_news_cache_and_45d_calendar_anchors(tmp_path):
    """Verify DataHub partial-row acceptance, overnight news cache fallback, 45D anchor & telegraph radar."""
    import sqlite3

    from research_engine.ops.datahub_client import _extract_error_code
    from research_engine.ops.feishu_cards import _render_calendar_columns
    from research_engine.ops.market_briefs import (
        _classify_news_topic,
        _compute_anomaly_radar,
        fetch_overnight_news,
        fetch_today_calendar_summary,
    )

    assert _classify_news_topic("中国社科院：基准情形下明年我国GDP增速约为4.5%") == "宏观"
    assert _classify_news_topic("维信诺ViP中尺寸已量产 总投资550亿元") == "科技"
    assert _classify_news_topic("2026年长三角国际科技创新中心建设工作会议召开") == "政策"
    assert _classify_news_topic("上海机场：11月浦东机场旅客吞吐量同比增长0.85%") == "公司"
    assert _classify_news_topic("科德教育：参股公司被立案 已提请回购") == "公司"

    assert (
        _extract_error_code(
            {
                "status": "partial",
                "data_success": False,
                "rows": [{"title": "央行宣布下调LPR 10个基点支持实体经济"}],
            }
        )
        is None
    )
    assert (
        _extract_error_code({"status": "partial", "data_success": False, "rows": []}) == "partial"
    )

    class _PartialNewsClient:
        def __init__(self, rows: list[dict]):
            self._rows = rows

        def execute_tool_sync(self, tool_name: str, arguments: dict, timeout: float = 6.0):
            if self._rows:
                return {"ok": True, "error": None, "rows": self._rows}
            return {"ok": False, "error": "timeout", "rows": []}

    cache_file = tmp_path / "overnight_news.json"
    live_rows = [
        {
            "title": "以军袭击加沙地带中部，致2人死亡多人受伤",
            "published_at": "2026-12-20 06:35",
            "source": "财联社",
        },
        {
            "title": "上海发布中心城区低温蓝色预警，市民注意防寒保暖",
            "published_at": "2026-12-20 06:34",
            "source": "财联社",
        },
        {
            "title": "美联储最新纪要释放温和信号，算力与芯片板块隔夜领涨美股",
            "published_at": "2026-12-20 06:30",
            "source": "财联社",
        },
    ]
    fetched = fetch_overnight_news(
        limit=5,
        datahub_client=_PartialNewsClient(live_rows),
        cache_path=cache_file,
    )
    assert len(fetched) == 1 and "美联储" in fetched[0]["title"]
    assert all("袭击" not in x["title"] and "低温蓝色预警" not in x["title"] for x in fetched)
    assert cache_file.is_file()

    fallback = fetch_overnight_news(
        limit=5,
        datahub_client=_PartialNewsClient([]),
        cache_path=cache_file,
    )
    assert len(fallback) == 1 and fallback[0]["title"] == fetched[0]["title"]

    class _AnchorCalendarClient:
        def execute_many_sync(self, calls: list[dict]):
            return {
                "official_fomc": {
                    "ok": True,
                    "rows": [
                        {
                            "occurrence_start": "2027-01-26",
                            "title": "FOMC meeting",
                            "source_id": "fed_fomc",
                        }
                    ],
                },
                "china": {"ok": True, "rows": []},
            }

    cal = fetch_today_calendar_summary(
        "2026-12-20",
        horizon_days=7,
        datahub_client=_AnchorCalendarClient(),
        db_path=tmp_path / "empty.sqlite3",
    )
    assert cal["macro"] == [] and cal["themes"] == [] and cal["corporate"] == []
    assert cal["next_anchors"] == ["01-26 美联储 FOMC 议息会议"]
    rendered_cal = json.dumps(_render_calendar_columns(cal), ensure_ascii=False)
    assert "未来 7 日暂无重磅排期 · 下一关键节点：</font>01-26 美联储 FOMC 议息会议" in rendered_cal

    stacked_cal = _render_calendar_columns(
        {
            "themes": ["12-21  人工智能与资本市场研究会议"],
            "macro": ["12-21  中国 LPR 报价（1Y前3% / 5Y前3.5%）"],
            "corporate": ["新股申购：宇隆科技（301698）(12-22)"],
        }
    )
    assert len(stacked_cal) == 1
    assert stacked_cal[0]["tag"] == "column_set"
    assert stacked_cal[0]["flex_mode"] == "none"
    assert stacked_cal[0]["background_style"] == "grey"
    assert len(stacked_cal[0]["columns"]) == 1
    col_els = stacked_cal[0]["columns"][0]["elements"]
    assert [e["tag"] for e in col_els] == ["markdown", "hr", "markdown"]
    assert "定期热点 / 产业峰会" in col_els[0]["content"]
    assert "重磅宏观 & 新股排期" in col_els[2]["content"]

    macro_only_cal = _render_calendar_columns(
        {"themes": [], "macro": ["12-21  中国 LPR 报价"], "corporate": []}
    )
    assert len(macro_only_cal[0]["columns"][0]["elements"]) == 1
    assert "定期热点" not in macro_only_cal[0]["columns"][0]["elements"][0]["content"]

    conn = sqlite3.connect(":memory:")
    radar = _compute_anomaly_radar(
        {
            "market_state": {"regime": "range_chop", "trend_score": 41.2},
            "market_delta_dod": {"prev_regime": "rebound_rotation", "trend_score": 4.2},
            "market_delta_wow": {},
            "capital_flow": {
                "margin": {"change_bn": 150.0},
                "lhb": {"net_buy_total_mn": 120_000.0},
            },
            "sentiment_cycle": {"available": True, "broken_board_rate_pct": 42.5},
            "portfolio_check": {"positions": []},
        },
        conn,
    )
    conn.close()
    assert radar[0] == "土壤切换：反弹→箱体"
    assert radar[1] == "土壤分单日 +4.2"
    assert radar[2] == "两融单日 +150.0 亿"


def test_unified_14_card_header_color_system():
    """Verify the locked 14-card Feishu header template color grammar across all card builders."""
    from research_engine.ops.feishu_cards import (
        build_command_hub_card,
        build_daily_post_close_card,
        build_index_diagnosis_card,
        build_intraday_alert_card,
        build_journal_list_card,
        build_mandate_allocation_card,
        build_midday_card,
        build_pre_market_card,
        build_research_intake_card,
        build_sector_diagnosis_card,
        build_stock_diagnosis_card,
        build_trade_receipt_card,
        build_watchlist_radar_card,
        build_weekly_allocation_card,
    )

    def _tpl(card: dict) -> str:
        return str((card.get("header") or {}).get("template") or "")

    ms = {"as_of_date": "2026-12-18", "regime": "range_chop", "trend_score": 48.0}
    # 1. Scheduled briefs (time-of-day axis; red strictly reserved for critical/degraded)
    assert _tpl(build_pre_market_card({"trade_date": "2026-12-20", "market_state": ms})) == "blue"
    assert (
        _tpl(
            build_pre_market_card(
                {"trade_date": "2026-12-20", "market_state": ms, "data_degraded": True}
            )
        )
        == "red"
    )
    assert _tpl(build_midday_card({"as_of_time": "11:35", "market_state": ms})) == "yellow"
    assert (
        _tpl(build_daily_post_close_card({"as_of_date": "2026-12-18", "market_state": ms}))
        == "indigo"
    )
    assert (
        _tpl(build_weekly_allocation_card({"as_of_date": "2026-12-18", "market_state": ms}))
        == "purple"
    )

    # 2. Portfolio, Mandates & Watchlist
    assert _tpl(build_journal_list_card(portfolio={"open_positions": []})) == "blue"
    assert (
        _tpl(
            build_journal_list_card(
                portfolio={"open_positions": [{"symbol": "600519.SH", "stop_near": True}]}
            )
        )
        == "orange"
    )
    assert (
        _tpl(
            build_journal_list_card(
                portfolio={"open_positions": [{"symbol": "600519.SH", "stop_breached": True}]}
            )
        )
        == "red"
    )
    assert (
        _tpl(build_mandate_allocation_card({"available": True, "mandate_id": "all_weather"}))
        == "violet"
    )
    assert (
        _tpl(
            build_mandate_allocation_card(
                {"available": True, "mandate_id": "all_weather", "kill_switch": {"triggered": True}}
            )
        )
        == "red"
    )
    assert _tpl(build_watchlist_radar_card({"items": [{"symbol": "600519.SH"}]})) == "blue"
    assert (
        _tpl(
            build_watchlist_radar_card(
                {"items": [{"symbol": "600519.SH", "buy_zone_triggered": True}]}
            )
        )
        == "orange"
    )
    assert (
        _tpl(
            build_watchlist_radar_card({"data_degraded": True, "items": [{"symbol": "600519.SH"}]})
        )
        == "red"
    )

    # 3. 3 Deep Diagnosis Cards (4-tier score bands: >=75 carmine, 60..75 orange, 45..60 blue, <45 grey)
    for score, expected in ((82.0, "carmine"), (66.0, "orange"), (52.0, "blue"), (32.0, "grey")):
        assert (
            _tpl(
                build_stock_diagnosis_card(
                    {
                        "available": True,
                        "symbol": "600519.SH",
                        "name": "贵州茅台",
                        "seven_dim_resonance": {"composite_score": score},
                    }
                )
            )
            == expected
        )
        assert (
            _tpl(
                build_index_diagnosis_card(
                    {
                        "available": True,
                        "symbol": "000680.SH",
                        "name": "科创综指",
                        "trend_score": score,
                    }
                )
            )
            == expected
        )
        assert (
            _tpl(
                build_sector_diagnosis_card(
                    {"available": True, "sector_name": "通信", "score": score}
                )
            )
            == expected
        )

    # 4. Alerts, Intake & Light Utilities
    assert _tpl(build_intraday_alert_card({"alerts": [{"type": "STOP_LOSS_BREACHED"}]})) == "red"
    assert _tpl(build_intraday_alert_card({"alerts": [{"type": "STOP_NEAR"}]})) == "orange"
    assert (
        _tpl(build_research_intake_card({"report": {"ingested_files": 1}, "filename": "a.pdf"}))
        == "blue"
    )
    assert (
        _tpl(build_research_intake_card({"report": {"skipped_duplicates": 1}, "filename": "a.pdf"}))
        == "orange"
    )
    assert (
        _tpl(build_research_intake_card({"report": {"failed_files": 1}, "filename": "a.pdf"}))
        == "red"
    )
    assert (
        _tpl(build_research_intake_card({"report": {"ingested_files": 0}, "filename": "a.pdf"}))
        == "blue"
    )
    assert _tpl(build_command_hub_card()) == "blue"
    assert _tpl(build_trade_receipt_card({"action": "buy", "symbol": "600519.SH"})) == "blue"
    assert _tpl(build_trade_receipt_card({"action": "stop", "symbol": "600519.SH"})) == "orange"
    assert _tpl(build_trade_receipt_card({"action": "sell", "symbol": "600519.SH"})) == "green"


def test_midday_card_v6_mobile_polish_tinysoft_quotes_and_no_hs300():
    """Verify Card #2 midday 7 upgrades: Tinysoft Chinese keys, 5 native indices (no HS300), 4-col flow KPI, 122/90/82px table, non-empty Section 2, slim Section 3, 1-line footer."""
    from research_engine.ops.feishu_cards import build_midday_card, validate_feishu_card_payload
    from research_engine.ops.market_briefs import (
        MIDDAY_INDEX_ORDER,
        fetch_stock_quotes_via_datahub,
    )

    assert [name for _, name in MIDDAY_INDEX_ORDER] == [
        "上证指数",
        "深证成指",
        "创业板指",
        "科创综指",
        "恒生指数",
        "恒生科技",
    ]
    assert all("沪深300" not in name for _, name in MIDDAY_INDEX_ORDER)

    class _TinysoftQuoteClient:
        def execute_tool_sync(self, tool_name: str, arguments: dict, timeout: float = 5.0):
            return {
                "ok": True,
                "degraded": False,
                "rows": [
                    {
                        "代码": "SH600519",
                        "简称": "XD贵州茅",
                        "时间": "2026-12-18",
                        "yclose": 1486.4,
                        "close": 1516.44,
                    }
                ],
            }

    q_map, q_deg, q_reason = fetch_stock_quotes_via_datahub(
        ["600519.SH"], datahub_client=_TinysoftQuoteClient()
    )
    assert q_deg is False and q_reason == ""
    assert "600519.SH" in q_map
    assert q_map["600519.SH"]["price"] == 1516.44
    assert q_map["600519.SH"]["pct_chg"] == 2.02

    card = build_midday_card(
        {
            "as_of_time": "2026-12-20 11:35",
            "market_state": {
                "as_of_date": "2026-12-18",
                "regime": "range_chop",
                "trend_score": 36.9,
                "fan_rotation_speed": 66.0,
            },
            "default_mandate_equity_cap": 37.0,
            "market_pulse": {
                "amount_bn": 13559.9,
                "estimated_full_day_bn": 13559.9,
                "is_baseline_turnover": True,
                "up_count": 1631,
                "down_count": 3725,
                "limit_up_count": 50,
                "limit_down_count": 34,
            },
            "indices": [
                {"symbol": "000001.SH", "name": "上证指数", "price": 3619.74, "pct_chg": 0.10},
                {"symbol": "399001.SZ", "name": "深证成指", "price": 10722.55, "pct_chg": -0.84},
                {"symbol": "399006.SZ", "name": "创业板指", "price": 2338.39, "pct_chg": -1.19},
                {"symbol": "000680.SH", "name": "科创综指", "price": 1531.37, "pct_chg": -0.34},
                {"symbol": "HSI.HK", "name": "恒生指数", "price": 22006.64, "pct_chg": 0.61},
            ],
            "sectors_top5": [
                {"name": "交通运输", "pct_chg": 1.0, "ret5_pct": 0.2},
                {"name": "石油石化", "pct_chg": 0.7, "ret5_pct": 1.3},
                {"name": "煤炭", "pct_chg": 0.5, "ret5_pct": 1.7},
            ],
            "sectors_bottom5": [
                {"name": "通信", "pct_chg": -1.7, "ret5_pct": 3.8},
                {"name": "房地产", "pct_chg": -1.3, "ret5_pct": -3.5},
            ],
            "sectors_is_baseline": True,
            "narrative": {"live_lead": "上证指数 +0.10% / 创业板 -1.19%"},
            "portfolio_check": {
                "positions": [{"symbol": "600519.SH", "name": "贵州茅台", "stop_cushion_pct": 6.8}],
                "summary": {"portfolio_pnl_pct": -1.7, "min_stop_cushion_pct": 6.8},
            },
            "personal_risk_events": [],
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["template"] == "yellow"
    assert "暂无" not in card["header"]["subtitle"]["content"]
    assert "1.36 万亿" in card["header"]["subtitle"]["content"]

    els = (card.get("body") or {}).get("elements") or []
    flow_kpis = [
        e
        for e in els
        if e.get("tag") == "column_set"
        and e.get("flex_mode") == "flow"
        and len(e.get("columns") or []) == 4
    ]
    assert len(flow_kpis) == 1
    kpi_txt = json.dumps(flow_kpis[0], ensure_ascii=False)
    for tok in (
        "早盘量能",
        "<font color='blue'>**1.36 万亿**</font>",
        "基线温和",
        "涨跌分布",
        "<font color='green'>**30% 涨**</font>",
        "涨停跌停",
        "<font color='red'>**50**</font> <font color='grey'>/</font> <font color='green'>**34**</font>",
        "亏钱扩散",
        "板块轮动",
        "<font color='orange'>**66.0**</font>",
        "偏快·少追高",
    ):
        assert tok in kpi_txt
    assert "个人持仓" not in kpi_txt

    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 1
    assert [c["display_name"] for c in tables[0]["columns"]] == ["宽基指数", "早盘现价", "早盘涨跌"]
    assert [c["width"] for c in tables[0]["columns"]] == ["122px", "90px", "82px"]
    assert "沪深300" not in json.dumps(tables[0], ensure_ascii=False)

    raw = json.dumps(card, ensure_ascii=False)
    assert "一、核心宽基早盘表现" in raw
    assert "权重护盘、成长杀跌（上证强于创业板 1.3pp）；港股独立走强修复" in raw
    assert "二、早盘行业轮动" in raw and "基线涨跌 · 近5日累计" in raw and "交通运输" in raw
    assert "高股息防御领涨，资金避险切换" in raw
    assert "通信属高位回吐（5日仍红）" in raw and "房地产延续阴跌" in raw
    assert "**定性**" in raw and "**条件**" in raw and "**操作**" in raw
    assert "创业板未翻红且量能未放大前不加仓，严守权益上限 37%" in raw
    assert "核心定性：" not in raw
    assert "持仓" in raw and "扫雷" in raw and "上限 **37%**" in raw
    assert "午盘快报 12-20 11:35 · DataHub · 仅供参考" in raw
    assert "自选雷达" in raw and "刷新简报" in raw and "持仓账本" in raw

    # Verify _render_sector_dual_columns vertically stacked single-column grey container + nested 3-col flex_mode="none" + hr
    sec_boxes = [
        e
        for e in els
        if e.get("tag") == "column_set"
        and e.get("background_style") == "grey"
        and e.get("flex_mode") == "none"
        and len(e.get("columns") or []) == 1
        and any(el.get("tag") == "column_set" for el in (e["columns"][0].get("elements") or []))
    ]
    assert len(sec_boxes) == 1
    inner_els = sec_boxes[0]["columns"][0]["elements"]
    assert [el["tag"] for el in inner_els] == ["column_set", "hr", "column_set"]
    assert inner_els[0]["flex_mode"] == "none" and len(inner_els[0]["columns"]) == 3
    assert inner_els[2]["flex_mode"] == "none" and len(inner_els[2]["columns"]) == 3

    # Verify no English semicolon in playbook box
    playbook_boxes = [
        e["columns"][0]["elements"][0]["content"]
        for e in els
        if e.get("tag") == "column_set"
        and e.get("background_style") == "grey"
        and len(e.get("columns") or []) == 1
        and "**定性**" in str((e["columns"][0].get("elements") or [{}])[0].get("content", ""))
    ]
    assert len(playbook_boxes) == 1 and ";" not in playbook_boxes[0]


def test_live_portfolio_card_v6_mobile_polish_and_playbook():
    """Verify Card #3 live portfolio upgrades: 4-col semantic KPI, 3-col 300px table, adaptive 浮亏, no false +63% alert, ↳ takeaway & If-Then playbook."""
    from research_engine.ops.feishu_cards import (
        build_journal_list_card,
        validate_feishu_card_payload,
    )

    card = build_journal_list_card(
        portfolio={
            "open_positions": [
                {
                    "symbol": "600519.SH",
                    "name": "贵州茅台",
                    "avg_cost": 1542.0,
                    "current_price": 1516.44,
                    "day_change_pct": 2.0,
                    "unrealized_pnl_pct": -1.66,
                    "stop_loss_price": 1420.0,
                    "stop_cushion_pct": 6.8,
                    "risk_light": "green",
                    "equal_weight": True,
                }
            ],
            "closed_trades": [],
            "summary": {
                "open_count": 1,
                "closed_count": 0,
                "equal_weight_mode": True,
                "portfolio_pnl_pct": -1.66,
                "today_pnl_pct": 2.0,
                "min_stop_cushion_pct": 6.8,
                "worst_risk_light": "green",
                "concentration_warnings": [],
            },
        },
        mandate_reconcile={
            "mandate_name": "大类战术",
            "summary_text": "实盘权益 100.0% vs 36.8%：权益超配 +63.2%",
        },
        default_mandate_name="大类战术",
        target_equity_cap=37.0,
        risk_events=[],
        as_of_time="2026-12-21 01:02",
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["template"] == "blue"
    assert card["header"]["title"]["content"] == "RWB 持仓风控 · 1 只"
    assert "组合浮亏 -1.7%" in card["header"]["subtitle"]["content"]
    assert "组合浮盈 -" not in card["header"]["subtitle"]["content"]

    els = (card.get("body") or {}).get("elements") or []
    flow_kpis = [
        e
        for e in els
        if e.get("tag") == "column_set"
        and e.get("flex_mode") == "flow"
        and len(e.get("columns") or []) == 4
    ]
    assert len(flow_kpis) == 1
    kpi_txt = json.dumps(flow_kpis[0], ensure_ascii=False)
    for tok in (
        "组合盈亏",
        "<font color='green'>**-1.7%**</font>",
        "安全垫距",
        "<font color='blue'>**+6.8%**</font>",
        "安全充裕",
        "权益上限",
        "**37%**",
        "风控状态",
        "<font color='blue'>**运行安全**</font>",
    ):
        assert tok in kpi_txt
    assert "●" not in kpi_txt and "沪深300" not in kpi_txt

    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 1
    assert [c["display_name"] for c in tables[0]["columns"]] == [
        "标的/现价",
        "盈亏/成本",
        "止损/垫距",
    ]
    assert [c["width"] for c in tables[0]["columns"]] == ["114px", "84px", "102px"]
    assert tables[0]["page_size"] == 10
    row0 = tables[0]["rows"][0]
    assert "1516" in row0["stock"] and "+2.0%" in row0["stock"]
    assert "本1542" in row0["pnl"]
    assert "损1420" in row0["cush"] and "●" not in row0["cush"]

    raw = json.dumps(card, ensure_ascii=False)
    assert (
        "↳" in raw and "今日反弹 +2.0% 修复" in raw and "距最近止损 1420 仍有 +6.8% 安全垫" in raw
    )
    assert "二、尾盘风控与仓位纪律" in raw
    assert "**操作**" in raw and "**仓位**" in raw and "**扫雷**" in raw
    assert "跌破 **1420** 按纪律止损，反弹突破成本 **1542** 可上移止损至保本位" in raw
    assert "建议单票控在 **20%** 以内" in raw
    assert "近45日~未来14日无解禁、质押爆仓及业绩变脸雷" in raw
    assert "权益超配 +63.2%" not in raw
    assert "持仓风控 12-21 01:02 · 1 只在持 · 仅供参考" in raw
    assert "刷新持仓" in raw and "自选雷达" in raw and "午盘快报" in raw


def test_post_close_card_v6_mobile_polish_and_takeaways():
    """Verify Card #4 post-close upgrades: 300px 3-col tables, 2-line breadth/emotion box, intuitive style spreads & per-block takeaways."""
    from research_engine.ops.feishu_cards import (
        build_daily_post_close_card,
        validate_feishu_card_payload,
    )

    card = build_daily_post_close_card(
        {
            "as_of_date": "2026-12-18",
            "default_mandate_name": "大类战术",
            "default_mandate_equity_cap": 37.0,
            "dual_profiles": {"aggressive": {"equity_pct": 35.0}, "balanced": {"equity_pct": 18.0}},
            "market_state": {
                "as_of_date": "2026-12-18",
                "regime": "range_chop",
                "trend_score": 36.9,
                "fan_rotation_speed": 66.0,
                "volume_expansion_ratio": 1.0,
                "limit_up_count": 52,
                "limit_down_count": 34,
                "consec_limit_up_count": 10,
                "broken_board_rate": 0.395,
                "breadth_up_ratio": 0.292,
                "pct_above_ma20": 0.588,
                "pct_above_ma60": 0.217,
                "growth_vs_value_20d": 5.1,
                "large_vs_small_20d": -7.6,
                "dividend_vs_micro_20d": -4.6,
            },
            "sentiment_cycle": {
                "available": True,
                "cycle_phase": "发酵",
                "max_streak": 3,
                "streak_leaders": ["国光电器", "汇源通信"],
                "promotion_rate_pct": 21.3,
                "broken_board_rate_pct": 39.5,
                "prev_lu_premium_pct": 1.95,
            },
            "cross_asset_perf": [
                {"name": "上证指数", "close": 3619.74, "pct_chg": 0.10, "ret5_pct": -0.26},
                {"name": "创业板指", "close": 2338.39, "pct_chg": -1.19, "ret5_pct": 0.92},
                {"name": "恒生指数", "close": 22006.64, "pct_chg": 0.61, "ret5_pct": -0.99},
            ],
            "sw1_top5_1d": [
                {"name": "交通运输", "ret1_pct": 1.0, "ret5_pct": 0.2},
                {"name": "石油石化", "ret1_pct": 0.7, "ret5_pct": 1.3},
                {"name": "煤炭", "ret1_pct": 0.5, "ret5_pct": 1.7},
            ],
            "sw1_bottom5_1d": [
                {"name": "通信", "ret1_pct": -1.7, "ret5_pct": 3.8},
                {"name": "房地产", "ret1_pct": -1.3, "ret5_pct": -3.5},
            ],
            "hot_themes": [
                {
                    "theme": "电力",
                    "limit_up": 4,
                    "strong_cnt": 9,
                    "leaders": ["梅雁吉祥", "大连热电"],
                },
                {
                    "theme": "IT服务",
                    "limit_up": 4,
                    "strong_cnt": 5,
                    "leaders": ["思创智联", "捷顺科技"],
                },
            ],
            "capital_flow": {
                "margin": {
                    "available": True,
                    "as_of_date": "2026-12-17",
                    "balance_bn": 22300.0,
                    "change_bn": 28.5,
                },
                "lhb": {
                    "available": True,
                    "as_of_date": "2026-12-18",
                    "row_count": 83,
                    "net_buy_total_mn": 1254.0,
                    "top_net_buy": [
                        {
                            "name": "荣联科技",
                            "net_buy_mn": 364.0,
                            "pct_chg": 10.0,
                            "tag": "机构净买",
                        }
                    ],
                    "top_net_sell": [{"name": "冰轮环境", "net_buy_mn": -258.0}],
                },
                "etf_flow": {
                    "available": True,
                    "top_inflow": [{"name": "沪深300ETF", "vol_ratio": 2.1, "amount_yi": 147.0}],
                    "top_outflow": [{"name": "中证500ETF", "vol_ratio": 6.7, "amount_yi": 34.0}],
                },
            },
            "strategy_candidates": [
                {
                    "symbol": "601766.SH",
                    "name": "中国中车",
                    "strategy_tag": "低波价值红利",
                    "close": 6.83,
                    "ret20_pct": 1.0,
                    "sector": "机械设备",
                    "pe_ttm": 15.0,
                    "ref_stop_loss": 6.28,
                    "rr_ratio": 2.3,
                }
            ],
            "portfolio_check": {"positions": []},
            "personal_risk_events": [],
            "soil_trend_20d": [
                {"date": "11-23", "score": 20.1},
                {"date": "11-25", "score": 17.6},
                {"date": "12-03", "score": 43.8},
                {"date": "12-11", "score": 39.5},
                {"date": "12-15", "score": 36.2},
                {"date": "12-18", "score": 36.9},
            ],
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["template"] == "indigo"
    els = (card.get("body") or {}).get("elements") or []
    charts = [e for e in els if e.get("tag") == "chart"]
    assert len(charts) == 1
    spec = charts[0]["chart_spec"]
    assert spec["title"]["text"] == "近 20 日大盘趋势走势（最新 36.9）"
    assert spec["axes"][0]["min"] == 10
    ml_labels = [m["label"]["text"] for m in spec["markLine"]]
    assert ml_labels == ["防御线 28", "震荡中轴 40", "主升线 55"]
    assert all(m["endSymbol"]["visible"] is False for m in spec["markLine"])
    mp_labels = [m["itemContent"]["text"]["text"] for m in spec["markPoint"]]
    assert mp_labels == ["高 43.8", "低 17.6", "36.9"]
    # Latest 36.9 sits just below 震荡中轴 40 -> shifted below dot to prevent overlap
    assert spec["markPoint"][-1]["itemContent"]["offsetY"] == 14
    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 4
    # Every table strictly 3 cols summing to 300px (all >= 80px)
    for tbl in tables:
        widths = [int(str(c["width"]).replace("px", "")) for c in tbl["columns"]]
        assert len(widths) == 3 and sum(widths) == 300 and all(w >= 80 for w in widths)

    raw = json.dumps(card, ensure_ascii=False)
    assert "**广度**" in raw and "**短线**" in raw
    assert "成长跑赢价值" in raw and "小盘跑赢大盘" in raw and "微盘跑赢红利" in raw
    assert "(-7.6%)" not in raw and "(-4.6%)" not in raw
    assert "进攻参考" not in raw and "均衡参考" not in raw
    assert "梅雁吉祥\\n大连热电" in raw
    assert "**ETF流入**" in raw and "**ETF流出**" in raw and "　" not in raw
    assert "近20日自 20.1 修复至 36.9" in raw
    assert raw.count("↳") >= 6
    assert "盘后复盘 12-18 · PIT 研究湖 · 仅供参考" in raw


def test_weekly_allocation_card_v6_polish_and_scheme_a():
    """Verify Card #5 (weekly): 300px tables, badge_color fix, no bar chart, Scheme A health KPI."""
    from research_engine.ops.feishu_cards import (
        build_weekly_allocation_card,
        validate_feishu_card_payload,
    )

    card = build_weekly_allocation_card(
        {
            "as_of_date": "2026-12-18",
            "market_state": {
                "regime": "range_chop",
                "trend_score": 36.9,
                "bubble_temp_score": 25.0,
                "erp_spread": 2.45,
                "median_pe": 23.4,
                "growth_vs_value_20d": 5.1,
                "large_vs_small_20d": -7.6,
                "dividend_vs_micro_20d": -4.6,
            },
            "dual_profiles": {
                "aggressive": {"equity_pct": 34.8, "cash_and_shield_weight": 0.35},
                "balanced": {"equity_pct": 18.1, "cash_and_shield_weight": 0.521},
            },
            "seven_mandates": {
                "default_mandate_id": "macro_tactical",
                "default_mandate": {"short_name": "大类战术", "equity_cap_pct": 36.8},
                "matrix_rows": [
                    {
                        "mandate_id": "macro_tactical",
                        "short_name": "大类战术",
                        "group_zh": "跨资产大类层",
                        "is_default": True,
                        "equity_pct": 36.8,
                        "bond_pct": 30.3,
                        "gold_pct": 19.0,
                        "cash_pct": 13.9,
                        "rebalance_direction": "首次建仓基准",
                        "wind_light": {
                            "code": "neutral",
                            "label": "中性均衡",
                            "badge_color": "blue",
                        },
                    },
                    {
                        "mandate_id": "dividend_barbell",
                        "short_name": "红利哑铃",
                        "group_zh": "偏股与权益结构层",
                        "is_default": False,
                        "equity_pct": 78.0,
                        "bond_pct": 12.1,
                        "gold_pct": 6.6,
                        "cash_pct": 3.3,
                        "rebalance_direction": "首次建仓基准",
                        "wind_light": {
                            "code": "tailwind",
                            "label": "顺风进攻",
                            "badge_color": "red",
                        },
                    },
                ],
            },
            "active_frameworks_matrix": [
                {
                    "short_name": "国债 + 黄金危机避险盾",
                    "decay_status": "GREEN_HEALTHY",
                    "agg_weight_pct": 17.5,
                    "bal_weight_pct": 17.0,
                    "oos_cagr_pct": 8.36,
                    "oos_sharpe": 1.04,
                    "oos_max_dd_pct": -7.67,
                },
                {
                    "short_name": "七维共振右侧趋势 + 5:1 盈亏比",
                    "decay_status": "YELLOW_DECAY_WATCH",
                    "agg_weight_pct": 2.4,
                    "bal_weight_pct": 0.9,
                    "oos_cagr_pct": 5.39,
                    "oos_sharpe": 0.24,
                    "oos_max_dd_pct": -20.73,
                    "kill_switch_rule": "熊市（regime=bear）、电风扇高速期（fan >= 80）或泡沫温度 >= 85 强制空仓切防御。",
                },
            ],
            "decay_summary": {
                "frameworks_total": 10,
                "patterns_total": 42,
                "patterns_green": 15,
                "patterns_yellow": 23,
                "patterns_red": 4,
            },
            "dormant_breakdown": {"env_dormant": [{}], "decay_suspended": [{}, {}, {}, {}]},
            "decay_meta_consistency": {"verified": True},
            "sw1_top5": [{"name": "交通运输", "ret20_pct": 6.2, "ret5_pct": 0.03}],
            "sw1_bottom5": [{"name": "通信", "ret20_pct": -9.4, "ret5_pct": -1.7}],
            "capital_flow": {
                "margin": {
                    "available": True,
                    "balance_bn": 22300.0,
                    "change_bn": 28.5,
                }
            },
            "strategy_candidates": [
                {
                    "symbol": "600717.SH",
                    "name": "天津港",
                    "strategy_tag": "低波价值红利",
                    "close": 4.57,
                    "ret20_pct": 5.3,
                    "sector": "交通运输",
                    "pe_ttm": 13.0,
                    "ref_stop_loss": 4.20,
                    "rr_ratio": 2.3,
                }
            ],
            "portfolio_check": {"positions": []},
            "personal_risk_events": [],
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["template"] == "purple"
    assert card["header"]["title"]["content"] == "RWB 周度配置 · 12-18"
    assert "权益上限 37% · 债金缓冲 49% · 股债ERP 2.45%" in card["header"]["subtitle"]["content"]
    assert "默认" not in json.dumps(card, ensure_ascii=False)

    els = (card.get("body") or {}).get("elements") or []
    # Redundant allocation bar chart removed; only 1 compact 300px 7-mandate table on main viewport
    assert not any(
        e.get("tag") == "chart" and (e.get("chart_spec") or {}).get("type") == "bar" for e in els
    )
    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 1
    widths = [int(str(c["width"]).replace("px", "")) for c in tables[0]["columns"]]
    assert len(widths) == 3 and sum(widths) == 300 and all(w >= 80 for w in widths)

    raw = json.dumps(card, ensure_ascii=False)
    # Weekly executive voice (no single-day 3-board noise), compact 2-line stock/bond + gold/cash
    assert "**定调**" in raw and "大盘趋势 36.9" in raw
    assert "**股37 债30**" in raw and "金19 现14" in raw
    assert "<font color='red'>+0.0%</font>" not in raw
    assert "<font color='grey'>0.0%</font>" in raw
    assert "<font color='red'>**顺风进攻**</font>" in raw
    # Valuation temp < 40 uses Scheme A blue (never green)
    assert "<font color='blue'>低位安全</font>" in raw
    assert "<font color='green'>低位安全</font>" not in raw
    # Dynamic section numbering (no skipped 四、 or 五、) and watchlist cut from weekly
    assert "二、中期行业主线、风格与资金" in raw
    assert "五、下周策略观察池" not in raw
    assert "策略库健康汇总" not in raw
    assert "展开查看：策略引擎明细（2上场·1暂休·4停用）与风控红线" in raw
    assert "**本周上场（" in raw and "**撤退风控红线**" in raw
    assert "**A." not in raw and "**B." not in raw and "**C." not in raw and "**D." not in raw
    assert "实测年化" in raw and "最大回撤" in raw
    assert "国债黄金盾" in raw and "国债黄金危机避险" not in raw and "七维共振" in raw
    assert "regime=bear" not in raw and "fan >= 80" not in raw
    assert "板块轮动过快（≥ 80）" in raw
    assert "●" not in raw
    assert "<font color='green'>健康</font>" not in raw
    assert "周度配置 12-18 · PIT 研究湖 · 仅供参考" in raw
    assert "扫雷" in raw and "近45日~未来14日" in raw
    assert raw.count("↳") >= 3


def test_mandate_allocation_card_v6_polish_and_scheme_a():
    """Verify Card #6 (mandate): badge_color fix, 300px 3-col table, flow KPI, no bar chart, Scheme A."""
    from research_engine.ops.feishu_cards import (
        build_mandate_allocation_card,
        validate_feishu_card_payload,
    )

    card = build_mandate_allocation_card(
        {
            "available": True,
            "mandate_id": "dividend_barbell",
            "name": "红利低波 + 科技成长哑铃",
            "short_name": "红利哑铃",
            "group_zh": "偏股与权益结构层",
            "positioning": "震荡市经典结构",
            "formula_summary": "市场土壤分动态配比，电风扇过快时切防御",
            "as_of_date": "2026-12-18",
            "regime_zh": "箱体震荡",
            "soil_score": 36.9,
            "wind_light": {"code": "tailwind", "label": "顺风进攻", "badge_color": "red"},
            "asset_class_weights": {"equity": 78.0, "bond": 12.1, "gold": 6.6, "cash": 3.3},
            "rebalance_diff": {
                "has_prev_snapshot": True,
                "prev_snapshot_date": "2026-12-11",
                "one_way_turnover_pct": 5.4,
                "summary_direction": "防御减权益 -5.4%",
                "items": [
                    {
                        "symbol": "000922.CSI",
                        "name": "中证红利",
                        "prev_weight_pct": 52.0,
                        "curr_weight_pct": 56.0,
                        "delta_pct": 4.0,
                        "action": "加仓",
                    },
                    {
                        "symbol": "CN_BOND_10Y",
                        "name": "10Y中国国债",
                        "prev_weight_pct": 12.1,
                        "curr_weight_pct": 12.1,
                        "delta_pct": 0.0,
                        "action": "维持",
                    },
                ],
            },
            "kill_switch": {
                "triggered": False,
                "rule": "电风扇 >=75 或泡沫温度 >=85 时右翼收至 20%",
                "reason": "宏观测度与土壤均在常态运行区间",
            },
            "diagnosable_underlyings": [
                {"symbol": "000922.CSI", "name": "中证红利", "asset_type": "index"},
                {"symbol": "CN_BOND_10Y", "name": "10Y中国国债", "asset_type": "benchmark"},
            ],
        },
        is_default=True,
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["template"] == "violet"
    assert card["header"]["title"]["content"] == "RWB 组合 · 红利哑铃"
    assert "偏股结构 · 权益 78% / 防御 22% · 减权益 -5.4%" == card["header"]["subtitle"]["content"]

    els = (card.get("body") or {}).get("elements") or []
    assert not any(e.get("tag") == "chart" for e in els)
    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 1
    widths = [int(str(c["width"]).replace("px", "")) for c in tables[0]["columns"]]
    assert len(widths) == 3 and sum(widths) == 300 and all(w >= 80 for w in widths)

    raw = json.dumps(card, ensure_ascii=False)
    assert "<font color='red'>**顺风进攻**</font>" in raw
    assert "<font color='blue'>**常态运行**</font>" in raw
    assert "<font color='green'>**常态运行**</font>" not in raw
    assert "默认" not in raw and "●" not in raw and "Kill-Switch" not in raw and "Diff" not in raw
    assert "土壤" not in raw and "电风扇" not in raw and "泡沫温度" not in raw
    assert "维持 +0.0%" not in raw and "建仓" not in raw
    assert "一、当前权重与下期调仓" not in raw
    assert "当前权重" in raw and "下期调仓" in raw
    assert "52.0%" in raw and "加仓 +4.0%" in raw
    assert "诊·10Y国债" in raw and "持仓账本" in raw
    assert "组合配置 12-18 · PIT 研究湖 · 仅供参考" in raw
    assert "↳" in raw


def test_stock_diagnosis_card_v6_polish_and_scheme_a():
    """Verify Card #7 (stock): no http_8088 leak, flow KPIs, Scheme A blue veto, radar ↳, clean terms."""
    from research_engine.ops.feishu_cards import (
        build_stock_diagnosis_card,
        validate_feishu_card_payload,
    )

    card = build_stock_diagnosis_card(
        {
            "available": True,
            "symbol": "600519.SH",
            "name": "贵州茅台",
            "sector": "食品饮料",
            "as_of_date": "2026-12-18",
            "close": 1516.44,
            "headline_status": "超买过热/筹码拥挤（警惕卖点或移动止盈）",
            "headline_tone": "warning",
            "key_pit_metrics": {
                "close": 1516.44,
                "pe_ttm": 23.1,
                "pb_mrq": 6.99,
                "latest_pit_roe_pct": 24.5,
                "latest_pit_yoy_ni_pct": -0.2,
                "ma20": 1498.71,
                "ma60": 1401.32,
                "boll": {"upper": 1556.62, "lower": 1440.80},
                "chip_profit_pct": 97.6,
                "chip_conc90_pct": 8.7,
            },
            "verdict": {
                "execution_plan": {
                    "suggested_action": "分批锁利，推荐执行 -10% 移动止盈（历史实证盈亏比 2.77）",
                    "position_cap": "降仓至轻仓",
                }
            },
            "seven_dim_resonance": {
                "composite_score": 68.0,
                "scored_count": 7,
                "dimensions": {
                    "fundamental": {"score": 69, "evidence": "PIT ROE 24.5%"},
                    "prosperity": {
                        "score": 73,
                        "evidence": "食品饮料20日 +3.9% · 行业60日 +10.8% · 个股60日 +19.7%",
                    },
                    "capital": {"score": 72, "evidence": "获利筹码 97.6%"},
                    "policy": {"score": 60, "evidence": "PIT 财报窗口 2026-10-31"},
                    "sentiment": {"score": 55, "evidence": "5日 -1.7% · 20日 +2.1% · 电风扇 66"},
                    "technical": {"score": 68, "evidence": "站稳 MA20/MA60"},
                    "macro_risk": {"score": 80, "evidence": "泡沫温度 28"},
                },
            },
            "three_horizon_verdict": {
                "short_term_1_15d": "短期偏强",
                "medium_term_1_6m": "中期站稳 MA60",
                "long_term_6m_2y": "长期估值有锚",
            },
            "veto_gate": {"is_vetoed": False},
        },
        source="http_8088",
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["title"]["content"] == "贵州茅台 · 个股诊断"
    tags = card["header"]["text_tag_list"]
    assert tags[1]["text"]["content"] == "排雷通过" and tags[1]["color"] == "blue"

    els = (card.get("body") or {}).get("elements") or []
    bisect_sets = [
        e
        for e in els
        if e.get("tag") == "column_set"
        and e.get("flex_mode") == "bisect"
        and len(e.get("columns") or []) == 4
    ]
    assert len(bisect_sets) == 2

    raw = json.dumps(card, ensure_ascii=False)
    assert "http_8088" not in raw and "●" not in raw
    assert "净-0%" not in raw and "ROE24.5%·净-0.2%" in raw
    assert "20日 +2.1% / 60日 +19.7%" in card["header"]["subtitle"]["content"]
    assert "短期</font> <font color='grey'>1-15日</font>  短期" not in raw
    assert "近5日 -1.7%" in raw and "跑赢行业 8.9pp" in raw
    assert "电风扇" not in raw and "泡沫温度" not in raw and "MA60" not in raw
    assert "历史实证盈亏比" not in raw
    assert "强项：宏观(80)、景气(73)、资金(72)；短板：情绪(55)偏弱" in raw
    assert "个股诊断 12-18 · PIT 研究湖 · 仅供参考" in raw
    assert raw.count("↳") >= 2


def test_index_diagnosis_card_v6_polish_and_scheme_a():
    """Verify Card #8 (index): accurate MA60 direction, no pit_bars_daily leak, flow KPIs, 60D chart ↳."""
    from research_engine.ops.feishu_cards import (
        build_index_diagnosis_card,
        validate_feishu_card_payload,
    )

    card = build_index_diagnosis_card(
        {
            "available": True,
            "symbol": "000300.SH",
            "name": "沪深300",
            "asset_type": "index",
            "as_of_date": "2026-12-18",
            "close": 3990.70,
            "pct_chg_1d": -0.05,
            "ret_20d_pct": 0.9,
            "ret_60d_pct": -10.5,
            "vol_60d_ann_pct": 16.3,
            "max_dd_60d_pct": -14.2,
            "trend_score": 22.0,
            "rating": "破位下行 · 严格回避",
            "short_tag": "破位回避",
            "action_advice": "跌破中期牛熊线且趋势空头排列，保持防守观望",
            "price_ladder": {
                "boll_upper": 4111.71,
                "ma20": 4005.04,
                "boll_lower": 3898.37,
                "ma60": 4111.80,
            },
            "risk_reward": {"summary_text": "现价盈亏比 1.3:1（赔率适中），防守止损参考 3898.37"},
            "series_60d": [
                {"date": "2026-11-01", "close": 4450.0},
                {"date": "2026-11-15", "close": 4200.0},
                {"date": "2026-12-01", "close": 4050.0},
                {"date": "2026-12-10", "close": 3934.0},
                {"date": "2026-12-18", "close": 3990.7},
            ],
            "tracking_footnote": "参考场内流动性跟踪工具：沪深300ETF (510300.SH)（仅供交易参考，诊断以原生指数为准）",
            "source_note": "pit_bars_daily",
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["title"]["content"] == "沪深300 · 指数诊断"
    assert card["header"]["subtitle"]["content"] == "000300.SH · 20日 +0.9% / 60日 -10.5%"
    assert card["header"]["text_tag_list"][1]["color"] == "grey"

    els = (card.get("body") or {}).get("elements") or []
    bisect_sets = [
        e
        for e in els
        if e.get("tag") == "column_set"
        and e.get("flex_mode") == "bisect"
        and len(e.get("columns") or []) == 4
    ]
    assert len(bisect_sets) == 2

    raw = json.dumps(card, ensure_ascii=False)
    assert "低于60日线 2.9%" in raw and "距 MA60 +3.0%" not in raw
    assert "pit_bars_daily" not in raw and "配角备注" not in raw and "●" not in raw
    assert "场内参考工具：沪深300ETF (510300.SH)" in raw
    assert "指数诊断 12-18 · PIT 研究湖 · 仅供参考" in raw
    assert raw.count("↳") >= 2


def test_index_diagnosis_card_bottom_up_lookthrough_and_macro():
    """Verify Card #8 bottom-up sector breakdown, constituent health, top weights, and futures/macro."""
    from research_engine.ops.feishu_cards import (
        build_index_diagnosis_card,
        validate_feishu_card_payload,
    )

    card = build_index_diagnosis_card(
        {
            "available": True,
            "symbol": "000300.SH",
            "name": "沪深300",
            "asset_type": "index",
            "as_of_date": "2026-12-18",
            "close": 3990.70,
            "pct_chg_1d": -0.05,
            "ret_20d_pct": 0.9,
            "ret_60d_pct": -10.5,
            "vol_60d_ann_pct": 16.3,
            "max_dd_60d_pct": -14.2,
            "pe_ttm": 15.2,
            "pb_mrq": 1.58,
            "trend_score": 22.0,
            "rating": "破位下行 · 严格回避",
            "short_tag": "破位回避",
            "action_advice": "跌破中期牛熊线且趋势空头排列，保持防守观望",
            "price_ladder": {
                "boll_upper": 4111.71,
                "ma20": 4005.04,
                "boll_lower": 3898.37,
                "ma60": 4111.80,
            },
            "risk_reward": {"summary_text": "现价盈亏比 1.3:1（赔率适中），防守止损参考 3898.37"},
            "series_60d": [
                {"date": "2026-11-01", "close": 4450.0},
                {"date": "2026-11-15", "close": 4200.0},
                {"date": "2026-12-01", "close": 4050.0},
                {"date": "2026-12-10", "close": 3934.0},
                {"date": "2026-12-18", "close": 3990.7},
            ],
            "constituent_health": {
                "total_count": 300,
                "weight_as_of": "2026-11-30",
                "pct_above_ma20": 47.0,
                "pct_above_ma60": 41.3,
                "weighted_pe_ttm": 15.2,
                "weighted_pb_mrq": 1.58,
                "weighted_roe_pct": 12.6,
                "median_yoy_ni_pct": 4.2,
                "vetoed_count": 0,
                "vetoed_weight_pct": 0.0,
                "erp_pct": 5.09,
                "cn_bond_10y_pct": 1.491,
            },
            "sector_breakdown": [
                {
                    "sector_name": "电子",
                    "weight_pct": 16.8,
                    "member_count": 35,
                    "ret_20d_pct": 6.2,
                    "contrib_20d_pp": 1.04,
                },
                {
                    "sector_name": "银行",
                    "weight_pct": 13.7,
                    "member_count": 21,
                    "ret_20d_pct": -3.4,
                    "contrib_20d_pp": -0.47,
                },
                {
                    "sector_name": "非银金融",
                    "weight_pct": 9.3,
                    "member_count": 28,
                    "ret_20d_pct": -3.2,
                    "contrib_20d_pp": -0.30,
                },
                {
                    "sector_name": "食品饮料",
                    "weight_pct": 6.7,
                    "member_count": 14,
                    "ret_20d_pct": 3.2,
                    "contrib_20d_pp": 0.21,
                },
                {
                    "sector_name": "通信",
                    "weight_pct": 6.6,
                    "member_count": 12,
                    "ret_20d_pct": 13.1,
                    "contrib_20d_pp": 0.86,
                },
                {
                    "sector_name": "电力设备",
                    "weight_pct": 6.2,
                    "member_count": 20,
                    "ret_20d_pct": -8.5,
                    "contrib_20d_pp": -0.53,
                },
            ],
            "sector_attribution": {
                "top5_weight_pct": 53.1,
                "summary_text": "前5大行业合计占 53.1%；近20日主要拉动：电子(+1.04pp)、通信(+0.86pp)；主要拖累：银行(-0.47pp)",
            },
            "top_constituents": [
                {
                    "symbol": "600519.SH",
                    "name": "贵州茅台",
                    "sector_sw1": "食品饮料",
                    "weight_pct": 3.91,
                    "ret_20d_pct": 2.1,
                    "pe_ttm": 23.1,
                    "roe_pct": 24.5,
                },
                {
                    "symbol": "601318.SH",
                    "name": "中国平安",
                    "sector_sw1": "非银金融",
                    "weight_pct": 2.54,
                    "ret_20d_pct": -3.2,
                    "pe_ttm": 7.0,
                    "roe_pct": 12.8,
                },
                {
                    "symbol": "300308.SZ",
                    "name": "中际旭创",
                    "sector_sw1": "通信",
                    "weight_pct": 2.54,
                    "ret_20d_pct": 15.0,
                    "pe_ttm": 46.1,
                    "roe_pct": 35.2,
                },
            ],
            "macro_context": {
                "futures": {
                    "symbol": "IF0.FUT",
                    "basis_label": "贴水 -1.94%",
                    "open_interest_wan": 14.6,
                },
                "market_style": {
                    "large_vs_small_20d": -7.6,
                    "growth_vs_value_20d": 5.1,
                    "bubble_temp_score": 28.2,
                },
                "margin": {"balance_yi": 22255.0, "chg_20d_yi": 157.0},
            },
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    els = (card.get("body") or {}).get("elements") or []
    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 2
    for tb in tables:
        widths = [int(str(c["width"]).replace("px", "")) for c in tb["columns"]]
        assert sum(widths) == 300
        assert all(w >= 80 for w in widths)

    raw = json.dumps(card, ensure_ascii=False)
    assert "行业构成穿透" in raw and "权重龙头与成分体检" in raw
    assert "PE 15.2x" in raw and "ERP +5.1%" in raw and "47% 站20日" in raw
    assert "IF0贴水 -1.94%" in raw and "两融 2.23万亿" in raw
    assert "估值性价比偏高（ERP +5.1%）" in raw
    assert "前5大行业合计占 53.1%；" not in raw and "近20日主要拉动" in raw
    assert len(tables[0]["rows"]) == 6
    assert "展开查看：其余行业分布与宏观估值明细" in raw
    assert raw.count("↳") >= 3


def test_sector_diagnosis_card_v6_subsector_and_top10():
    """Verify Card #9 (SW1 sector): SW2 look-through, Top 10 leaders, 300px >=80px tables, Scheme A."""
    from research_engine.ops.feishu_cards import (
        build_sector_diagnosis_card,
        validate_feishu_card_payload,
    )

    leaders = [
        {
            "symbol": f"00200{i}.SZ",
            "name": f"电子龙头{i}",
            "sector_sw2": "半导体" if i % 2 == 0 else "消费电子",
            "close": 25.0 + i,
            "ret_20d_pct": 12.5 - i * 0.8,
            "resonance_score": 76.0 - i,
            "ref_stop_loss": 21.0 + i,
            "roe_pct": 18.5,
            "rating_tag": "逢低可买",
        }
        for i in range(10)
    ]
    card = build_sector_diagnosis_card(
        {
            "available": True,
            "index_code": "801080.SI",
            "sector_name": "电子",
            "as_of_date": "2026-12-18",
            "close": 6424.47,
            "pct_chg_1d": -0.73,
            "ret_5d_pct": 0.73,
            "ret_20d_pct": 6.18,
            "ret_60d_pct": -24.78,
            "rank_20d": 2,
            "total_sectors": 31,
            "crowding_score": 1.41,
            "crowding_label": "拥挤过热",
            "pe_ttm": 56.7,
            "cycle_stage": "左侧筑底修复期",
            "cycle_stage_reason": "短期企稳站回 20日线",
            "price_ladder": {
                "boll_upper": 6800.0,
                "ma20": 6350.0,
                "boll_lower": 5900.0,
                "ma60": 7200.0,
            },
            "risk_reward": {"summary_text": "现价盈亏比 1.2:1，防守止损参考 5900.00"},
            "series_60d": [
                {"date": "2026-11-01", "close": 7500.0},
                {"date": "2026-11-15", "close": 6900.0},
                {"date": "2026-12-01", "close": 6200.0},
                {"date": "2026-12-10", "close": 6300.0},
                {"date": "2026-12-18", "close": 6424.47},
            ],
            "sector_health": {
                "total_count": 488,
                "pct_above_ma20": 55.1,
                "pct_above_ma60": 22.7,
                "median_pe_ttm": 65.9,
                "median_pb_mrq": 3.91,
                "median_roe_pct": 4.6,
                "median_yoy_ni_pct": 16.6,
                "vetoed_count": 2,
            },
            "subsector_breakdown": [
                {
                    "subsector_name": "半导体",
                    "member_count": 177,
                    "ret_20d_pct": 12.5,
                    "pct_above_ma20": 62.7,
                    "median_pe_ttm": 80.1,
                },
                {
                    "subsector_name": "消费电子",
                    "member_count": 85,
                    "ret_20d_pct": 11.7,
                    "pct_above_ma20": 68.2,
                    "median_pe_ttm": 43.7,
                },
            ],
            "subsector_summary": "细分强弱：半导体(+12.5%，177只)领涨；消费电子(+11.7%)跟涨",
            "top_leaders": leaders,
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["title"]["content"] == "电子 · 行业诊断"
    assert "801080.SI · 20日 +6.2%(第2/31) / 60日 -24.8%" == card["header"]["subtitle"]["content"]

    els = (card.get("body") or {}).get("elements") or []
    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 2
    assert len(tables[1]["rows"]) == 10
    for tb in tables:
        widths = [int(str(c["width"]).replace("px", "")) for c in tb["columns"]]
        assert sum(widths) == 300
        assert all(w >= 80 for w in widths)

    raw = json.dumps(card, ensure_ascii=False)
    assert "细分赛道穿透" in raw and "7 维共振龙头 Top 10" in raw
    assert "高于20日线 1.2%" in raw and "距 MA20 -1.2%" not in raw
    assert "●" not in raw and "拥挤度 拥挤过热" not in raw
    assert "行业诊断 12-18 · PIT 研究湖 · 仅供参考" in raw
    assert raw.count("↳") >= 3


def test_index_4dim_composite_rating_and_card_breakdown():
    """Verify Card #8 4-dim composite rating incorporates sector breadth, valuation ERP & quality."""
    from research_engine.ops.asset_diagnosis import _resolve_index_composite_rating
    from research_engine.ops.feishu_cards import (
        build_index_diagnosis_card,
        validate_feishu_card_payload,
    )

    comp = _resolve_index_composite_rating(
        tech_info={"score": 22.3, "tier": "veto_danger"},
        close=3990.7,
        ma20=4005.0,
        ma60=4111.8,
        health={
            "total_count": 300,
            "pct_above_ma20": 47.0,
            "pct_above_ma60": 41.3,
            "weighted_pe_ttm": 15.2,
            "weighted_roe_pct": 13.6,
            "median_yoy_ni_pct": 4.2,
            "vetoed_weight_pct": 0.0,
            "erp_pct": 5.09,
        },
        sector_breakdown=[
            {"sector_name": "电子", "weight_pct": 16.8, "ret_20d_pct": 6.2, "contrib_20d_pp": 1.04},
            {
                "sector_name": "银行",
                "weight_pct": 13.7,
                "ret_20d_pct": -3.4,
                "contrib_20d_pp": -0.47,
            },
        ],
        macro_ctx={"futures": {"basis_pct": -1.94}},
    )
    assert comp["score_mode"] == "composite_4dim"
    assert 48.0 <= comp["score"] <= 60.0
    assert comp["rating"] == "低估磨底 · 左侧观察"

    card = build_index_diagnosis_card(
        {
            "available": True,
            "symbol": "000300.SH",
            "name": "沪深300",
            "asset_type": "index",
            "as_of_date": "2026-12-18",
            "close": 3990.7,
            "ret_20d_pct": 0.9,
            "ret_60d_pct": -10.5,
            "pe_ttm": 15.2,
            "pb_mrq": 1.58,
            "trend_score": comp["score"],
            "rating": comp["rating"],
            "short_tag": comp["short_tag"],
            "action_advice": comp["action"],
            "score_breakdown": comp["score_breakdown"],
            "constituent_health": {
                "total_count": 300,
                "pct_above_ma20": 47.0,
                "erp_pct": 5.09,
                "cn_bond_10y_pct": 1.49,
                "weighted_pe_ttm": 15.2,
            },
            "price_ladder": {
                "boll_upper": 4111.7,
                "ma20": 4005.0,
                "boll_lower": 3898.4,
                "ma60": 4111.8,
            },
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    raw = json.dumps(card, ensure_ascii=False)
    assert "综合评分" in raw and "低估磨底 · 左侧观察" in raw and "四维综合" in raw

    # Sitewide 3D / iOS emoji guardrail: U+25AA square & standard emojis must be stripped/rejected
    from research_engine.ops.feishu_cards import _sanitize_text

    assert _sanitize_text("▪ 测试 🔴 🟢 ▶ ▫") == " 测试    "


def test_watchlist_radar_card_v6_mobile_3col_and_scheme_a():
    """Verify Card #10 (watchlist): one-screen layout (no redundant 4-KPI), 300px 3-col, target dist, 20D summary."""
    from research_engine.ops.feishu_cards import (
        build_watchlist_radar_card,
        validate_feishu_card_payload,
    )

    card = build_watchlist_radar_card(
        {
            "is_empty": False,
            "total_count": 4,
            "buy_zone_count": 1,
            "alert_count": 0,
            "items": [
                {
                    "symbol": "000300.SH",
                    "name": "沪深300",
                    "asset_type": "index",
                    "price": 3990.7,
                    "pct_chg_1d": -0.05,
                    "ret_20d_pct": 0.9,
                    "ma20": 4005.0,
                    "target_buy_price": 3850.0,
                    "score": 50.6,
                    "short_tag": "左侧观察",
                },
                {
                    "symbol": "600519.SH",
                    "name": "贵州茅台",
                    "asset_type": "stock",
                    "price": 1501.8,
                    "pct_chg_1d": -1.02,
                    "ret_20d_pct": 2.1,
                    "ma20": 1498.7,
                    "target_buy_price": 1500.0,
                    "dist_to_target_pct": 0.1,
                    "score": 74.2,
                    "short_tag": "逢低可买",
                    "buy_zone_triggered": True,
                    "buy_zone_reason": "已进入目标买点区（目标 1500.00，偏离 +0.1%）",
                },
                {
                    "symbol": "801080.SI",
                    "name": "电子",
                    "asset_type": "sector",
                    "price": 6424.47,
                    "pct_chg_1d": -0.73,
                    "ret_20d_pct": 6.2,
                    "ma20": 6347.24,
                    "score": 54.8,
                    "short_tag": "左侧筑底修复期",
                },
                {
                    "symbol": "GC.CMX",
                    "name": "COMEX黄金",
                    "asset_type": "benchmark",
                    "price": 3662.7,
                    "pct_chg_1d": -0.34,
                    "ret_20d_pct": 0.8,
                    "ma20": 3700.0,
                    "score": 21.0,
                    "short_tag": "破位回避",
                },
            ],
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["title"]["content"] == "自选雷达 · 4 只"

    els = (card.get("body") or {}).get("elements") or []
    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 1
    widths = [int(str(c["width"]).replace("px", "")) for c in tables[0]["columns"]]
    assert sum(widths) == 300 and all(w >= 80 for w in widths)

    # Redundant 4-col KPI bar removed for crisp one-screen mobile experience
    bisect_4 = [e for e in els if e.get("tag") == "column_set" and len(e.get("columns") or []) == 4]
    assert len(bisect_4) == 0

    raw = json.dumps(card, ensure_ascii=False)
    assert "MA20" not in raw and "turquoise" not in raw and "●" not in raw
    assert "COMEX黄金" in raw and "左侧修复" in raw and "左侧筑底修" not in raw
    assert "距目标 +3.7%" in raw and "20日领涨" in raw
    assert "诊·贵州茅台" in raw and "↳" in raw and "近目标价" in raw


def test_intraday_alert_card_v6_mobile_3col_and_loss_copy():
    """Verify Card #11 (intraday alert): UTC->BJ time, 300px >=80px 3-col, 浮亏, weight, veto reason & dedup tag."""
    from research_engine.ops.feishu_cards import (
        build_intraday_alert_card,
        validate_feishu_card_payload,
    )

    card = build_intraday_alert_card(
        {
            "checked_positions": 5,
            "suppressed_count": 1,
            "executed_at": "2026-12-21T06:15:00+00:00",  # UTC -> 14:15 Beijing time
            "alerts": [
                {
                    "type": "STOP_LOSS_BREACHED",
                    "symbol": "300750.SZ",
                    "name": "宁德时代",
                    "close": 238.50,
                    "avg_cost": 258.00,
                    "weight_pct": 18.0,
                    "stop_loss_price": 242.00,
                },
                {
                    "type": "STOP_LOSS_NEAR",
                    "symbol": "600519.SH",
                    "name": "贵州茅台",
                    "close": 1468.00,
                    "avg_cost": 1510.00,
                    "weight_pct": 22.0,
                    "stop_loss_price": 1450.00,
                    "cushion_pct": 1.24,
                },
            ],
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["title"]["content"] == "盘中风控告警 · 2 条"
    assert card["header"]["subtitle"]["content"] == "1 硬击穿 · 1 临近止损 · 巡检 14:15"
    tag_texts = [t["text"]["content"] for t in (card["header"].get("text_tag_list") or [])]
    assert "在持 5 只" in tag_texts and "2 条告警" not in tag_texts

    els = (card.get("body") or {}).get("elements") or []
    tables = [e for e in els if e.get("tag") == "table"]
    assert len(tables) == 1
    widths = [int(str(c["width"]).replace("px", "")) for c in tables[0]["columns"]]
    assert sum(widths) == 300 and all(w >= 80 for w in widths)

    raw = json.dumps(card, ensure_ascii=False)
    assert "<font color='green'>**-1.4%**</font>" in raw
    assert "<font color='green'>浮亏 -7.6%</font>" in raw and "浮盈 -7.6%" not in raw
    assert "·18%" in raw
    assert "优先关注 宁德时代" in raw and "另有 1 条同级告警在 60 分钟静默中" in raw
    assert "L0 盘中风控巡检" not in raw and "[告警]" not in raw
    assert "盘中风控 12-21 14:15 · 同级60分钟防轰炸" in raw
    assert "严禁向下摊平" in raw and "诊·宁德时代" in raw

    # Verify VETO_TRIGGERED surfaces parsed veto reasons in ↳ takeaway
    veto_card = build_intraday_alert_card(
        {
            "checked_positions": 3,
            "executed_at": "2026-12-21T02:30:00Z",
            "alerts": [
                {
                    "type": "VETO_TRIGGERED",
                    "symbol": "000001.SZ",
                    "name": "测试标的",
                    "close": 10.50,
                    "detail": '["ST风险", "现金流恶化"]',
                }
            ],
        }
    )
    assert validate_feishu_card_payload(veto_card)["valid"] is True
    v_raw = json.dumps(veto_card, ensure_ascii=False)
    assert "排雷命中：测试标的（ST风险、现金流恶化）" in v_raw
    assert "巡检 10:30" in v_raw


def test_research_intake_card_v6_scheme_a_and_no_jargon():
    """Verify Card #12 (research intake): Scheme A blue success, 5-state mapping, clean copy, even buttons."""
    from research_engine.ops.feishu_cards import (
        build_research_intake_card,
        validate_feishu_card_payload,
    )

    card = build_research_intake_card(
        {
            "intake_kind": "pdf",
            "filename": "2026Q4_中际旭创_1.6T光模块深度跟踪.pdf",
            "ingested_at": "2026-12-21T12:15:00+00:00",
            "report": {
                "scanned_files": 1,
                "ingested_files": 1,
                "total_atoms": 14,
                "touched_nodes": ["光模块", "AI算力链", "中际旭创"],
            },
            "key_points": [
                "北美四大云厂 2027 年 AI CapEx 指引上修 18%。",
                "硅光方案良率突破 92%。",
            ],
            "linked_symbols": [
                {"symbol": "300308.SZ", "name": "中际旭创"},
                {"symbol": "300502.SZ", "name": "新易盛"},
                {"symbol": "002371.SZ", "name": "北方华创"},
            ],
        }
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["template"] == "blue"
    assert card["header"]["title"]["content"] == "投研入库 · PDF 研报"
    assert card["header"]["subtitle"]["content"] == "抽取 14 条要点 · 关联 3 个主题"
    tag_texts = [t["text"]["content"] for t in (card["header"].get("text_tag_list") or [])]
    assert tag_texts == ["已入库"]
    raw = json.dumps(card, ensure_ascii=False)
    for forbidden in (
        "RWB 研报入库",
        "抽取原子",
        "Wiki 节点",
        "00-intake",
        "Research Wiki",
        "仅供参考",
    ):
        assert forbidden not in raw
    assert "精选 2 条" in raw and "投研入库 12-21 20:15 · 已纳入知识库" in raw
    assert "诊·中际旭创" in raw and "诊·新易盛" in raw and "诊·北方华创" in raw

    # Failed & noise-filtered states
    fail_card = build_research_intake_card(
        {"intake_kind": "pdf", "filename": "bad.pdf", "report": {"failed_files": 1}}
    )
    assert fail_card["header"]["template"] == "red"
    assert "入库失败" in json.dumps(fail_card, ensure_ascii=False)

    noise_card = build_research_intake_card(
        {"intake_kind": "url", "filename": "ad.html", "report": {"filtered_noise_files": 1}}
    )
    assert noise_card["header"]["template"] == "grey"
    assert "已过滤噪声" in json.dumps(noise_card, ensure_ascii=False)


def test_command_hub_card_v6_mobile_2x3_grid_and_no_chief():
    """Verify Card #13 (command hub): strict 2x3 flex_mode=none grid, collapsible manual, zero /chief/RWB."""
    from research_engine.ops.feishu_cards import (
        build_command_hub_card,
        validate_feishu_card_payload,
    )

    card = build_command_hub_card(
        default_mandate_name="偏股混合",
        open_positions_count=4,
        watchlist_count=6,
    )
    assert validate_feishu_card_payload(card)["valid"] is True
    assert card["header"]["title"]["content"] == "投研快捷入口"
    assert card["header"]["subtitle"]["content"] == "主组合 偏股混合 · 在持 4 只 · 自选 6 只"
    tag_texts = [t["text"]["content"] for t in (card["header"].get("text_tag_list") or [])]
    assert tag_texts == ["发 m 呼出"]

    els = (card.get("body") or {}).get("elements") or []
    btn_rows = [
        e
        for e in els
        if e.get("tag") == "column_set"
        and len(e.get("columns") or []) == 3
        and e.get("flex_mode") == "none"
    ]
    assert len(btn_rows) == 2
    panels = [e for e in els if e.get("tag") == "collapsible_panel"]
    assert len(panels) == 1 and panels[0].get("expanded") is False
    panel_els = panels[0].get("elements") or []
    assert not any(e.get("tag") == "table" for e in panel_els)
    assert len(panel_els) == 4

    raw = json.dumps(card, ensure_ascii=False)
    for forbidden in ("chief", "RWB 快捷指挥入口", "6 枚直达", "RWB 个人投研助手"):
        assert forbidden not in raw.lower() if forbidden == "chief" else forbidden not in raw
    assert "发 m / ? 随时呼出 · 直发代码即诊断 · 兼容 /rwb" in raw
    assert (
        "600519" in raw and "大类战术" in raw and "行业轮动" in raw and "1. 直发诊断与看板" in raw
    )


def test_trade_receipt_card_v6_plan_a_risk_and_no_l0():
    """Verify Card #14 (trade receipt): Plan A ref stop hint, deal amount & max loss, no L0/entry_id leak."""
    from research_engine.ops.feishu_cards import (
        build_trade_receipt_card,
        validate_feishu_card_payload,
    )

    # 1. Buy WITH stop-loss: shows deal amount, drawdown %, max stop loss amount, clean footer
    buy_with_stop = build_trade_receipt_card(
        {
            "action": "buy",
            "symbol": "300308.SZ",
            "name": "中际旭创",
            "price": 445.0,
            "shares": 100,
            "stop_loss_price": 410.0,
            "executed_at": "2026-12-21T13:30:00+00:00",
            "entry_id": "jr_secret_hash_999",
        }
    )
    assert validate_feishu_card_payload(buy_with_stop)["valid"] is True
    assert buy_with_stop["header"]["title"]["content"] == "买入回执 · 中际旭创"
    raw1 = json.dumps(buy_with_stop, ensure_ascii=False)
    assert "4.45 万" in raw1 and "-7.9%" in raw1 and "3,500 元" in raw1
    assert "交易回执 12-21 21:30 · 已同步持仓账本" in raw1
    assert "L0" not in raw1 and "jr_secret_hash_999" not in raw1 and "诊·中际旭创" in raw1

    # 2. Buy WITHOUT stop-loss (Plan A): displays suggested technical stop + `sl` hint
    buy_no_stop = build_trade_receipt_card(
        {
            "action": "buy",
            "symbol": "300308.SZ",
            "name": "中际旭创",
            "price": 445.0,
            "shares": 100,
            "suggested_stop_price": 412.50,
            "veto_triggered": True,
        }
    )
    assert validate_feishu_card_payload(buy_no_stop)["valid"] is True
    raw2 = json.dumps(buy_no_stop, ensure_ascii=False)
    assert "未设止损" in raw2 and "参考防守位 **412.50**" in raw2 and "sl 300308 412.50" in raw2
    assert "[排雷提醒]" not in raw2 and "排雷一票否决红线" in raw2

    # 3. Stop update & Sell receipt
    stop_card = build_trade_receipt_card(
        {
            "action": "stop",
            "symbol": "600519.SH",
            "name": "贵州茅台",
            "price": 1500.0,
            "old_stop_loss_price": 1420.0,
            "stop_loss_price": 1450.0,
        }
    )
    assert validate_feishu_card_payload(stop_card)["valid"] is True
    assert "L0" not in json.dumps(stop_card, ensure_ascii=False)

    sell_card = build_trade_receipt_card(
        {
            "action": "sell",
            "symbol": "600519.SH",
            "name": "贵州茅台",
            "price": 1580.0,
            "avg_cost": 1500.0,
            "shares": 100,
            "realized_pnl_pct": 5.33,
        }
    )
    assert validate_feishu_card_payload(sell_card)["valid"] is True
    raw_sell = json.dumps(sell_card, ensure_ascii=False)
    assert "+5.33%" in raw_sell and "+8,000 元" in raw_sell and "L0" not in raw_sell


def test_report_drawdown_matches_versioned_window() -> None:
    from app.research_web.analytics_drawdown import MAX_DRAWDOWN
    from app.research_web.research_skills.report_skills import _calc_return_and_drawdown

    for window, expected_pct in [([80, 90], 0), ([100, 80, 90], -20), ([100, 120, 90], -25)]:
        result = MAX_DRAWDOWN.calculate(window, initial_nav=None, version="1.0.0")
        report = _calc_return_and_drawdown([{"close": value} for value in window])
        assert report["max_drawdown_pct"] == round(result.signed_ratio * 100, 2) == expected_pct
