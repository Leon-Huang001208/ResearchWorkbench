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
    assert _classify_news_topic("美联储宣布维持利率不变") == "央行"
    assert _classify_news_topic("英伟达发布新一代AI算力芯片") == "科技AI"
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

    # 5. Extended launchd templates include pre-market (08:30), midday (11:35), post-close (17:15), weekly (Sun 19:30)
    ext_dir = tmp_path / "launchd_ext"
    ext_res = render_launchd_plist_templates(ext_dir, include_extended_briefs=True)
    assert len(ext_res["templates_written"]) == 6
    by_label = {
        plistlib.loads(Path(p).read_bytes())["Label"]: plistlib.loads(Path(p).read_bytes())
        for p in ext_res["templates_written"]
    }
    assert by_label["com.rwb.pit-lake.pre-market"]["StartCalendarInterval"][0]["Hour"] == 8
    assert by_label["com.rwb.pit-lake.midday-brief"]["StartCalendarInterval"][0]["Minute"] == 35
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
