"""Offline black-box acceptance & regression tests for Milestone D (Track V3-D):
1. Feishu Official WebSocket (`pbbp2.Frame`) codec, 0600 credential hygiene, strict owner-only
   gate, event/message deduplication, and 4 natural-language command handlers.
2. Persistent P0 L2 deep-read priority queue (`p0_l2_queue.py`) deduplication, SW1 coverage-gap +
   recency + broker-depth ranking, budget cap, state transitions, and Zhiqiu/XHS incremental sync.
3. Launchd plist template validation (`RunAtLoad=false`, RWB Python, no V3-E handoff artifacts).
4. All 4 `templates/excel_models/*.xlsx` offline formula & balance audits on temp copies.

100% isolated on `tmp_path` — passes under `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` (Linux CI).
"""

from __future__ import annotations

import asyncio
import json
import os
import plistlib
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.research_web.llm_wiki import init_research_wiki
from app.research_web.model_updater import (
    EXCEL_TEMPLATE_REGISTRY,
    audit_workbook_formulas,
    evaluate_template_balance_offline,
)
from app.research_web.research_skills.intake_pipeline import HotFolderIntakePipeline
from research_engine.knowledge.p0_l2_queue import (
    mark_p0_l2_item_status,
    schedule_daily_p0_l2_batch,
    sync_daily_zhiqiu_and_xhs_incremental,
)
from scripts import feishu_personal_bot as bot

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_feishu_config(
    path: Path,
    *,
    app_id: str = "cli_test_app_001",
    app_secret: str = "super_secret_should_never_leak_999",
    receive_id: str = "ou_owner_open_id_001",
    receive_id_type: str = "open_id",
    mode: int = 0o600,
) -> Path:
    payload = {
        "app_id": app_id,
        "app_secret": app_secret,
        "receive_id": receive_id,
        "receive_id_type": receive_id_type,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.chmod(path, mode)
    return path


def _create_isolated_pit_lake(tmp_path: Path) -> Path:
    """Create a self-contained SQLite PIT lake under `tmp_path` matching `pit_research_bridge`."""
    root = tmp_path / "isolated_lake"
    db = root / "lake" / "research.sqlite3"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY, code TEXT, name TEXT, asset_type TEXT,
            exchange TEXT, board_type TEXT, sector_sw1 TEXT, sector_sw2 TEXT, is_st INTEGER DEFAULT 0
        );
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
        CREATE TABLE adjustment_factors (
            symbol TEXT, trade_date TEXT, adj_factor REAL, cum_factor REAL, available_at TEXT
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
    conn.execute(
        "INSERT INTO dim_assets VALUES ('300308.SZ','300308','中际旭创','stock','SZ','CHINEXT','通信','光通信',0)"
    )
    conn.execute(
        "INSERT INTO dim_assets VALUES ('600519.SH','600519','贵州茅台','stock','SH','MAIN','食品饮料','白酒',0)"
    )
    conn.execute("INSERT INTO stock_universe VALUES ('300308.SZ','中际旭创','CHINEXT','通信','AI')")
    conn.execute(
        "INSERT INTO stock_universe VALUES ('600519.SH','贵州茅台','MAIN','食品饮料','白酒')"
    )
    for i in range(25):
        dt = f"2026-11-{i + 1:02d}"
        px = 110.0 + i
        conn.execute(
            "INSERT INTO stock_daily_bars VALUES ('300308.SZ',?,?,?,?,?,?,1000000,2.5,1.0,22.0,4.1,5.0,0)",
            (dt, px, px + 1, px - 1, px, px),
        )
        conn.execute(
            "INSERT INTO stock_daily_bars VALUES ('600519.SH',?,?,?,?,?,?,500000,0.8,0.5,24.0,7.2,8.5,0)",
            (dt, 1450.0 + i, 1460.0 + i, 1440.0 + i, 1450.0 + i, 1450.0 + i),
        )
        conn.execute(
            "INSERT INTO bars_daily_raw VALUES ('300308.SZ',?,'stock',?,?,?,?,1000000)",
            (dt, px, px + 1, px - 1, px),
        )
        conn.execute(
            "INSERT INTO bars_daily_raw VALUES ('518880.SH',?,'etf',?,?,?,?,1000000)",
            (dt, 5.0 + i * 0.05, 5.1 + i * 0.05, 4.9 + i * 0.05, 5.0 + i * 0.05),
        )
        conn.execute(
            "INSERT INTO bars_daily_raw VALUES ('511260.SH',?,'etf',?,?,?,?,1000000)",
            (dt, 100.0 - i * 0.2, 100.5 - i * 0.2, 99.5 - i * 0.2, 100.0 - i * 0.2),
        )
        conn.execute(
            "INSERT INTO index_daily_bars VALUES ('801770.SI','通信','sw1',?,?)",
            (dt, 2000.0 + i * 5),
        )
    conn.execute(
        "INSERT INTO market_regime_daily VALUES ('2026-11-25','2026-11-25','range',58.0,0.52,0.55,0.50,45,8,'neutral',62.0,52.0,4.2,1.5,0.5)"
    )
    conn.execute("INSERT INTO veto_flags_daily VALUES ('300308.SZ','2026-11-25',0,'[]')")
    conn.execute("INSERT INTO veto_flags_daily VALUES ('600519.SH','2026-11-25',0,'[]')")
    fw_details = {
        "name": "深度价值低波红利左侧框架",
        "school": "深度价值",
        "selected_evergreen": True,
        "with_kill_switch": {"cagr_pct": 14.5, "max_dd_pct": -9.8, "calmar": 1.48},
        "always_invested": {"cagr_pct": 10.2, "max_dd_pct": -22.5, "calmar": 0.45},
    }
    conn.execute(
        "INSERT INTO framework_backtest_ledgers VALUES ('v2:fw_01','fw_01_deep_value_low_vol_dividend','2026-11-25',12.4,1.15,-8.5,1,?,'2026-12-13')",
        (json.dumps(fw_details, ensure_ascii=False),),
    )
    sched_payload = {
        "as_of_date": "2026-11-25",
        "active_frameworks": [
            {
                "framework_id": "fw_01_deep_value_low_vol_dividend",
                "name": "深度价值低波红利左侧框架",
                "status": "GREEN_ACTIVE",
                "suggested_weight": 0.45,
            }
        ],
        "dormant_frameworks": [{"framework_id": "fw_02", "status": "RED_DORMANT"}],
        "total_active_weight": 0.45,
        "cash_and_shield_weight": 0.55,
    }
    conn.execute(
        "INSERT INTO macro_allocation_signals VALUES ('2026-11-25','2026-11-25','2026-11-25','derived_reference','range',0.45,0.25,0.10,0.20,?,'test')",
        (json.dumps(sched_payload, ensure_ascii=False),),
    )
    conn.commit()
    conn.close()
    return root


def _make_feishu_event(
    *,
    open_id: str,
    text: str,
    event_id: str = "evt_001",
    message_id: str = "om_msg_001",
    event_type: str = "im.message.receive_v1",
    chat_type: str = "p2p",
    message_type: str = "text",
) -> dict[str, Any]:
    return {
        "schema": "2.0",
        "header": {
            "event_id": event_id,
            "event_type": event_type,
        },
        "event": {
            "sender": {
                "sender_id": {
                    "open_id": open_id,
                }
            },
            "message": {
                "message_id": message_id,
                "chat_type": chat_type,
                "message_type": message_type,
                "content": json.dumps({"text": text}, ensure_ascii=False),
            },
        },
    }


def test_pbbp2_protobuf_frame_roundtrip_ping_ack_and_event() -> None:
    ping = bot.build_ping_frame(service_id=42, seq_id=7)
    ping_decoded = bot.Pbbp2Frame.decode(ping.encode())
    assert ping_decoded.seq_id == 7
    assert ping_decoded.service == 42
    assert ping_decoded.method == 0
    assert ping_decoded.get_header("type") == "ping"

    event_payload = json.dumps({"header": {"event_id": "evt_pb_1"}}, ensure_ascii=False).encode(
        "utf-8"
    )
    event_frame = bot.Pbbp2Frame(
        seq_id=99,
        log_id=123456,
        service=77,
        method=1,
        headers=[
            bot.Pbbp2Header(key="type", value="event"),
            bot.Pbbp2Header(key="message_id", value="msg_pb_1"),
            bot.Pbbp2Header(key="sum", value="1"),
            bot.Pbbp2Header(key="seq", value="0"),
        ],
        payload_encoding="utf-8",
        payload_type="application/json",
        payload=event_payload,
        log_id_new="log_new_abc",
    )
    decoded_event = bot.Pbbp2Frame.decode(event_frame.encode())
    assert decoded_event.seq_id == 99
    assert decoded_event.log_id == 123456
    assert decoded_event.service == 77
    assert decoded_event.method == 1
    assert decoded_event.header_map() == {
        "type": "event",
        "message_id": "msg_pb_1",
        "sum": "1",
        "seq": "0",
    }
    assert decoded_event.payload_encoding == "utf-8"
    assert decoded_event.payload_type == "application/json"
    assert decoded_event.payload == event_payload
    assert decoded_event.log_id_new == "log_new_abc"

    ack = bot.build_ack_frame(decoded_event, code=200, biz_rt_ms=15)
    ack_decoded = bot.Pbbp2Frame.decode(ack.encode())
    assert ack_decoded.seq_id == 99
    assert ack_decoded.service == 77
    assert ack_decoded.method == 1
    assert ack_decoded.get_header("biz_rt") == "15"
    assert json.loads(ack_decoded.payload.decode("utf-8")) == {"code": 200}


def test_load_feishu_config_security_hygiene_and_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_val = "sec_very_sensitive_token_xyz123"
    cfg_path = _write_feishu_config(tmp_path / "feishu_app.json", app_secret=secret_val, mode=0o600)

    monkeypatch.setenv("RWB_FEISHU_CONFIG_PATH", str(cfg_path))
    cfg = bot.load_feishu_config()
    assert cfg.bound_open_id == "ou_owner_open_id_001"
    assert cfg.file_mode == "0o600"
    assert secret_val not in repr(cfg)
    assert secret_val not in json.dumps(cfg.redacted_summary())
    assert cfg.redacted_summary()["has_app_secret"] is True

    # Non-0600 permissions rejected
    bad_perm = _write_feishu_config(tmp_path / "bad_perm.json", app_secret=secret_val, mode=0o644)
    with pytest.raises(PermissionError, match="requires_0600"):
        bot.load_feishu_config(bad_perm)

    # Symlink rejected even if target is 0600
    link_path = tmp_path / "symlink_cfg.json"
    link_path.symlink_to(cfg_path)
    with pytest.raises(PermissionError, match="regular_file"):
        bot.load_feishu_config(link_path)

    # Missing required keys rejected
    missing_keys = tmp_path / "missing.json"
    missing_keys.write_text(json.dumps({"app_id": "a_only"}), encoding="utf-8")
    os.chmod(missing_keys, 0o600)
    with pytest.raises(ValueError, match="missing_required_keys"):
        bot.load_feishu_config(missing_keys)

    # Self-check succeeds cleanly without leaking secret
    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)
    sc = bot.run_self_check(config_path=cfg_path, lake_root=lake, wiki_root=wiki)
    assert sc["status"] == "PASS"
    assert secret_val not in json.dumps(sc)


def test_strict_owner_gate_and_event_deduplication(tmp_path: Path) -> None:
    cfg_path = _write_feishu_config(tmp_path / "feishu_app.json", receive_id="ou_true_owner")
    cfg = bot.load_feishu_config(cfg_path)
    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    sent_replies: list[dict[str, Any]] = []

    def _feishu_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "t-ok", "expire": 7200}
            )
        if "/im/v1/messages" in request.url.path:
            sent_replies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_reply_1"}})
        return httpx.Response(404)

    api_client = bot.FeishuOpenApiClient(cfg, transport=httpx.MockTransport(_feishu_handler))
    ctx = bot.BotContext(lake_root=lake, wiki_root=wiki, require_workdisk_uuid=False, dry_run=False)
    ws_bot = bot.FeishuPersonalWsBot(cfg, ctx, api_client=api_client)

    # 1. Unauthorized sender attempting write command MUST be rejected before execution or reply
    assert (
        bot.is_authorized_owner(
            _make_feishu_event(open_id="ou_attacker", text="/rwb buy 300308 120"), "ou_true_owner"
        )
        is False
    )
    intruder_evt = _make_feishu_event(
        open_id="ou_attacker",
        text="/rwb buy 300308 120 --stop 108",
        event_id="evt_intruder_1",
        message_id="om_intruder_1",
    )
    res_bad = asyncio.run(ws_bot.process_event_payload(intruder_evt, send_reply=True))
    assert res_bad["status"] == "rejected_unauthorized_sender"
    assert res_bad["handled"] is False
    assert sent_replies == []
    with sqlite3.connect(lake / "lake" / "research.sqlite3") as conn:
        assert conn.execute("SELECT COUNT(*) FROM trade_decision_journal").fetchone()[0] == 0

    # 1b. Non-p2p (group) message even from owner MUST be rejected silently (zero reply, zero write)
    group_evt = _make_feishu_event(
        open_id="ou_true_owner",
        text="/rwb buy 300308 120 --stop 108",
        event_id="evt_group_1",
        message_id="om_group_1",
        chat_type="group",
    )
    res_group = asyncio.run(ws_bot.process_event_payload(group_evt, send_reply=True))
    assert res_group["status"] == "rejected_non_p2p"
    assert res_group["handled"] is False
    assert sent_replies == []

    # 1c. Plain chat & unknown slash commands are silently ignored (while direct mobile shortcuts are supported)
    for idx, non_rwb_text in enumerate(
        (
            "/other new 修复登录接口",
            "/任务 帮我总结今天会议",
            "明天几点开会",
            "这是一段超过四十个字的普通聊天内容，不应该在没有显式 /rwb intake 前缀时被误触发入库，避免与日常对话冲突。",
        ),
        start=1,
    ):
        ign_evt = _make_feishu_event(
            open_id="ou_true_owner",
            text=non_rwb_text,
            event_id=f"evt_ign_{idx}",
            message_id=f"om_ign_{idx}",
        )
        res_ign = asyncio.run(ws_bot.process_event_payload(ign_evt, send_reply=True))
        assert res_ign["status"] == "ignored_non_rwb"
        assert res_ign["intent"] == "ignored"
        assert res_ign["handled"] is False
    assert sent_replies == []

    # 1d. Direct mobile shortcuts (prefixless code, single-letter shortcuts, positional buy, direct URL)
    from scripts.feishu_personal_bot import parse_bot_command

    db_path = lake / "lake" / "research.sqlite3"
    assert parse_bot_command("m", db_path=db_path).intent == "help"
    assert parse_bot_command("?", db_path=db_path).intent == "help"
    assert parse_bot_command("p", db_path=db_path).intent == "journal_list"
    assert parse_bot_command("w", db_path=db_path).intent == "watchlist_show"
    assert parse_bot_command("am", db_path=db_path).brief_tier == "pre_market"
    assert parse_bot_command("mid", db_path=db_path).brief_tier == "midday"
    assert parse_bot_command("pm", db_path=db_path).brief_tier == "daily_post_close"
    assert parse_bot_command("wk", db_path=db_path).intent == "allocation_brief"
    assert parse_bot_command("300308", db_path=db_path).intent == "stock_diagnose"
    assert parse_bot_command("/rwb 300308", db_path=db_path).intent == "stock_diagnose"
    assert parse_bot_command("+ 300308", db_path=db_path).intent == "watchlist_add"
    assert parse_bot_command("- 300308", db_path=db_path).intent == "watchlist_del"
    buy_cmd = parse_bot_command("b 300308 445 100 410", db_path=db_path)
    assert buy_cmd.intent == "journal_buy" and buy_cmd.price == 445.0
    assert buy_cmd.shares == 100.0 and buy_cmd.stop_loss_price == 410.0
    buy_no_stop = parse_bot_command("b 300308 445 100", db_path=db_path)
    assert buy_no_stop.intent == "journal_buy" and buy_no_stop.shares == 100.0
    assert buy_no_stop.stop_loss_price is None
    assert parse_bot_command("sl 300308 420", db_path=db_path).intent == "journal_update_stop"
    assert parse_bot_command("s 300308 480", db_path=db_path).intent == "journal_sell"
    url_cmd = parse_bot_command("https://example.com/research/16t", db_path=db_path)
    assert url_cmd.intent == "research_intake" and url_cmd.intake_kind == "url"
    assert parse_bot_command("in my opinion this is good", db_path=db_path).intent == "ignored"

    # 2. Authorized owner executes once, duplicate event_id & duplicate message_id are skipped
    owner_evt = _make_feishu_event(
        open_id="ou_true_owner",
        text="/rwb brief",
        event_id="evt_owner_1",
        message_id="om_owner_1",
    )

    class _FakeWs:
        def __init__(self) -> None:
            self.sent_frames: list[bytes] = []

        async def send(self, data: bytes) -> None:
            self.sent_frames.append(data)

    fake_ws = _FakeWs()
    ws_frame = bot.Pbbp2Frame(
        seq_id=10,
        service=1,
        method=1,
        headers=[bot.Pbbp2Header("type", "event"), bot.Pbbp2Header("message_id", "om_owner_1")],
        payload=json.dumps(owner_evt, ensure_ascii=False).encode("utf-8"),
    )
    first_res = asyncio.run(ws_bot.handle_ws_frame(ws_frame.encode(), fake_ws))
    assert first_res["status"] == "ok"
    assert first_res["handled"] is True
    assert first_res["intent"] == "allocation_brief"
    assert len(fake_ws.sent_frames) == 1
    assert json.loads(bot.Pbbp2Frame.decode(fake_ws.sent_frames[0]).payload) == {"code": 200}
    assert len(sent_replies) == 1

    dup_res = asyncio.run(ws_bot.process_event_payload(owner_evt, send_reply=True))
    assert dup_res["status"] == "skipped_duplicate"
    assert dup_res["handled"] is False
    assert len(sent_replies) == 1


def test_four_natural_language_commands_and_sqlite_hotfolder_persistence(tmp_path: Path) -> None:
    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    # 1a. Stock query via mocked 8088 HTTP
    http_calls: list[str] = []

    def _mock_8088(request: httpx.Request) -> httpx.Response:
        http_calls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "available": True,
                "found": True,
                "symbol": "300308.SZ",
                "name": "中际旭创",
                "as_of_date": "2026-11-25",
                "close": 134.0,
                "headline_status": "趋势共振偏强",
                "three_horizon_verdict": {
                    "short_term_1_15d": "站上MA20",
                    "medium_term_1_6m": "景气上行",
                    "long_term_6m_2y": "算力需求扩张",
                },
                "key_pit_metrics": {"ma20": 124.5, "ma60": 115.0, "boll": {"lower": 112.0}},
                "action_and_risk_plan": {"suggested_action": "分批持有", "position_cap": "10%"},
                "seven_dim_resonance": {"composite_score": 76, "scored_count": 7},
                "veto_gate": {"is_vetoed": False, "reasons": []},
                "wiki_era_slot": {"era_id": "2024_2026"},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(_mock_8088)) as client_ok:
        ctx_http = bot.BotContext(
            lake_root=lake,
            wiki_root=wiki,
            api_base_url="http://127.0.0.1:8088",
            require_workdisk_uuid=False,
            http_client=client_ok,
        )
        q1 = bot.handle_owner_message(text="/rwb stock 300308", ctx=ctx_http)
        assert q1["intent"] == "stock_diagnose"
        assert q1["symbol"] == "300308.SZ"
        assert q1["source"] == "http_8088"
        assert "中际旭创 (300308.SZ)" in q1["reply_text"]
        assert len(http_calls) == 1

    # 1b. Stock query with unreachable 8088 -> falls back to local SQLite `pit_diagnose_stock`
    def _mock_8088_down(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("8088 offline")

    with httpx.Client(transport=httpx.MockTransport(_mock_8088_down)) as client_down:
        ctx_fallback = bot.BotContext(
            lake_root=lake,
            wiki_root=wiki,
            api_base_url="http://127.0.0.1:8088",
            require_workdisk_uuid=False,
            http_client=client_down,
        )
        q2 = bot.handle_owner_message(text="/rwb 查 600519", ctx=ctx_fallback)
        assert q2["intent"] == "stock_diagnose"
        assert q2["symbol"] == "600519.SH"
        assert q2["source"] == "stdlib_fallback"
        assert "贵州茅台 (600519.SH)" in q2["reply_text"]

        # Supports case-insensitive `/RWB`, full-width `／rwb`, and Chinese stock names
        q_name = bot.handle_owner_message(text="／RWB 诊断 中际旭创", ctx=ctx_fallback)
        assert q_name["intent"] == "stock_diagnose"
        assert q_name["symbol"] == "300308.SZ"
        assert q_name["source"] == "stdlib_fallback"

    # 2. Allocation & frameworks (`/rwb brief`, `/rwb 周报`, `/rwb 框架`)
    for phrase in ("/rwb brief", "/rwb 周报", "/rwb 框架"):
        alloc_res = bot.handle_owner_message(text=phrase, ctx=ctx_fallback)
        assert alloc_res["intent"] == "allocation_brief"
        assert "深度价值低波红利左侧框架" in alloc_res["reply_text"]
        assert "range" in alloc_res["reply_text"]

    # 2b. Help menu (`/rwb`, `m`, `/rwb help`, `/rwb 帮助`)
    for help_phrase in ("/rwb", "m", "/rwb help", "/rwb 帮助"):
        help_res = bot.handle_owner_message(text=help_phrase, ctx=ctx_fallback)
        assert help_res["intent"] == "help"
        assert "600519" in help_res["reply_text"] and "/rwb" in help_res["reply_text"]

    # 3. Position & stop-loss CRUD (`buy` -> `stop` -> `positions` -> `sell`, bilingual aliases)
    buy_res = bot.handle_owner_message(
        text="/rwb buy 300308 120 --stop 108", ctx=ctx_fallback, event_id="e_buy"
    )
    assert buy_res["intent"] == "journal_buy"
    assert buy_res["record"]["symbol"] == "300308.SZ"
    assert buy_res["record"]["stop_loss_price"] == pytest.approx(108.0)

    upd_res = bot.handle_owner_message(
        text="/rwb 改止损 300308 112", ctx=ctx_fallback, event_id="e_upd"
    )
    assert upd_res["intent"] == "journal_update_stop"
    assert upd_res["update"]["updated"] is True
    assert upd_res["update"]["old_stop_loss_price"] == pytest.approx(108.0)
    assert upd_res["update"]["new_stop_loss_price"] == pytest.approx(112.0)

    list_res = bot.handle_owner_message(text="/rwb positions", ctx=ctx_fallback)
    assert list_res["intent"] == "journal_list"
    assert len(list_res["items"]) == 1
    assert list_res["items"][0]["stop_loss_price"] == pytest.approx(112.0)

    sell_res = bot.handle_owner_message(
        text="/rwb sell 300308 135", ctx=ctx_fallback, event_id="e_sell"
    )
    assert sell_res["intent"] == "journal_sell"
    assert sell_res["record"]["action"] == "sell"

    with sqlite3.connect(lake / "lake" / "research.sqlite3") as conn:
        rows = conn.execute(
            "SELECT action, symbol, stop_loss_price FROM trade_decision_journal ORDER BY created_at ASC"
        ).fetchall()
    assert len(rows) == 2
    assert rows[0] == ("buy", "300308.SZ", 112.0)
    assert rows[1][0] == "sell" and rows[1][1] == "300308.SZ"

    # 4. Research intake (`/rwb intake <url>`, `/rwb 入库 <text>`, and direct PDF attachment bytes)
    url_res = bot.handle_owner_message(
        text="/rwb intake https://example.com/research/optical-module-800g-2026",
        ctx=ctx_fallback,
    )
    assert url_res["intent"] == "research_intake"
    assert url_res["intake_kind"] == "url"
    assert Path(url_res["dropped_file"]).is_file()
    assert "/rwb intake" not in Path(url_res["dropped_file"]).read_text(encoding="utf-8")
    assert url_res["report"]["ingested_files"] == 1

    long_note = (
        "/rwb 入库 通信光模块 800G/1.6T 海外算力链需求超预期，北美云厂商资本开支持续上修，"
        "300308.SZ 订单能见度延伸至明年下半年，毛利率维持高位。"
    )
    text_res = bot.handle_owner_message(text=long_note, ctx=ctx_fallback)
    assert text_res["intent"] == "research_intake"
    assert text_res["intake_kind"] == "text"
    assert "/rwb 入库" not in Path(text_res["dropped_file"]).read_text(encoding="utf-8")
    assert text_res["report"]["ingested_files"] == 1

    # PDF attachment (direct file drop still routes to research_intake without needing /rwb text)
    pdf_res = bot.handle_owner_message(
        text="ai_compute_deep.pdf",
        ctx=ctx_fallback,
        attachment_name="ai_compute_deep.pdf",
        attachment_bytes=b"%PDF-1.4\n%fake-pdf-payload\n%%EOF\n",
    )
    assert pdf_res["intent"] == "research_intake"
    assert pdf_res["intake_kind"] == "pdf"
    assert Path(pdf_res["dropped_file"]).name == "ai_compute_deep.pdf"

    # Direct verification of HotFolderIntakePipeline on hotfolder
    rescan = HotFolderIntakePipeline(
        ctx_fallback.hot_folder, wiki, require_workdisk_uuid=False
    ).scan_once()
    assert rescan.scanned_files >= 3
    assert rescan.ingested_files == 0  # idempotent after handle_owner_message scan_once()


def test_p0_l2_queue_dedup_priority_budget_transitions_and_daily_sync(tmp_path: Path) -> None:
    lake = _create_isolated_pit_lake(tmp_path)
    lake_db = lake / "lake" / "research.sqlite3"
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    # Seed existing L2 brief completion for `src_aaaa000011112222`
    briefs_dir = wiki / "00-intake" / "daily-briefs"
    briefs_dir.mkdir(parents=True, exist_ok=True)
    (briefs_dir / "2026-12-13.md").write_text(
        "## L2 深度精读：已完成报告\n- **来源**: `src_aaaa000011112222`\n",
        encoding="utf-8",
    )

    # Seed existing deep-read coverage for `通信` (2 hits), whereas `医药生物` has 0 hits
    ind_dir = wiki / "03-industries"
    ind_dir.mkdir(parents=True, exist_ok=True)
    (ind_dir / "ind_sw1_communications.md").write_text(
        "# 通信\nL2 深度精读 `src_0123456789abcdef` `src_fedcba9876543210`\n",
        encoding="utf-8",
    )

    triage_items = [
        {
            "doc_id": "src_aaaa000011112222",
            "title": "已完成精读报告",
            "value_tier": "P0_deep_framework",
            "sw1": "电子",
            "publish_date": "2026-12-12",
            "broker": "中信证券",
            "page_count": 50,
            "char_count": 90000,
            "status": "ok",
        },
        {
            "doc_id": "src_gap_pharma",
            "title": "创新药行业深度框架",
            "value_tier": "P0_deep_framework",
            "sw1": "医药生物",
            "publish_date": "2026-12-10",
            "broker": "中信证券",
            "page_count": 40,
            "char_count": 80000,
            "status": "ok",
        },
        {
            "doc_id": "src_covered_comm",
            "title": "通信光模块追踪",
            "value_tier": "P0_deep_framework",
            "sw1": "通信",
            "publish_date": "2026-12-11",
            "broker": "中金公司",
            "page_count": 40,
            "char_count": 80000,
            "status": "ok",
        },
        {
            "doc_id": "src_older_pharma",
            "title": "医药前期框架",
            "value_tier": "P0_deep_framework",
            "sw1": "医药生物",
            "publish_date": "2022-01-01",
            "broker": "普通机构",
            "page_count": 10,
            "char_count": 12000,
            "status": "ok",
        },
        {
            "doc_id": "src_non_p0",
            "title": "晨会早报",
            "value_tier": "P3_morning_noise",
            "sw1": "电子",
            "publish_date": "2026-12-13",
            "status": "ok",
        },
    ]
    (wiki / "00-intake" / "value-triage-queue.json").write_text(
        json.dumps({"P0_deep_framework": triage_items}, ensure_ascii=False),
        encoding="utf-8",
    )

    # Dry-run writes nothing
    dry = schedule_daily_p0_l2_batch(wiki_root=wiki, db_path=lake_db, budget=2, dry_run=True)
    assert dry["status"] == "DRY_RUN"
    assert dry["total_p0"] == 4
    assert dry["already_completed_count"] == 1
    assert dry["pending_count"] == 3
    assert dry["scheduled_count"] == 2
    assert dry["scheduled_items"][0]["doc_id"] == "src_gap_pharma"
    assert not (wiki / "00-intake" / "p0_l2_queue.sqlite").exists()

    # Non-dry-run persists SQLite & JSON manifest and obeys budget=2
    batch1 = schedule_daily_p0_l2_batch(wiki_root=wiki, db_path=lake_db, budget=2, dry_run=False)
    assert batch1["status"] == "SCHEDULED"
    assert [it["doc_id"] for it in batch1["scheduled_items"]] == [
        "src_gap_pharma",
        "src_covered_comm",
    ]
    assert (wiki / "00-intake" / "p0_l2_queue.sqlite").is_file()
    assert (wiki / "00-intake" / "p0-l2-queue-manifest.json").is_file()

    # Re-running does NOT re-schedule already-scheduled items; only remaining pending item runs
    batch2 = schedule_daily_p0_l2_batch(wiki_root=wiki, db_path=lake_db, budget=2, dry_run=False)
    assert [it["doc_id"] for it in batch2["scheduled_items"]] == ["src_older_pharma"]

    # State transitions
    t1 = mark_p0_l2_item_status(wiki_root=wiki, doc_id="src_gap_pharma", status="in_progress")
    assert t1["previous_status"] == "scheduled"
    t2 = mark_p0_l2_item_status(wiki_root=wiki, doc_id="src_gap_pharma", status="completed")
    assert t2["status"] == "completed"
    with pytest.raises(ValueError, match="illegal_queue_transition"):
        mark_p0_l2_item_status(wiki_root=wiki, doc_id="src_gap_pharma", status="pending")

    t_fail = mark_p0_l2_item_status(
        wiki_root=wiki, doc_id="src_covered_comm", status="failed", error="timeout"
    )
    assert t_fail["status"] == "failed"
    t_retry = mark_p0_l2_item_status(wiki_root=wiki, doc_id="src_covered_comm", status="pending")
    assert t_retry["status"] == "pending"

    # Synthetic XHS SQLite + Zhiqiu daily incremental sync
    xhs_db = tmp_path / "xhs_fixture.sqlite"
    xcon = sqlite3.connect(xhs_db)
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
    xcon.execute("INSERT INTO authors VALUES (1, '黄金测试博主', '宏观')")
    xcon.execute("INSERT INTO author_inventory_runs VALUES (1, 1)")
    for idx in range(1, 6):
        xcon.execute("INSERT INTO posts VALUES (?, 1)", (idx,))
        xcon.execute(
            "INSERT INTO post_observations VALUES (?, ?, '2026-11-25T10:00:00+08:00', ?, NULL, 'relative', '黄金观察')",
            (idx, idx, f"11-0{idx} 上海"),
        )
        xcon.execute(
            "INSERT INTO market_contexts VALUES (?, ?, '黄金', NULL, 'forward_looking')",
            (idx, idx),
        )
        xcon.execute(
            "INSERT INTO claims VALUES (?, ?, '黄金大周期看涨有望继续走强创新高', '黄金')",
            (idx, idx),
        )
    xcon.commit()
    xcon.close()

    zhiqiu_reports = [
        {
            "doc_id": "zq_deep_001",
            "title": "半导体设备深度研究框架",
            "broker": "国泰君安",
            "publish_date": "2026-12-13",
            "page_count": 38,
            "char_count": 65000,
        },
        {
            "doc_id": "zq_noise_001",
            "title": "每日晨会早报",
            "broker": "测试证券",
            "publish_date": "2026-12-13",
        },
    ]
    sync_res = sync_daily_zhiqiu_and_xhs_incremental(
        wiki_root=wiki,
        db_path=lake_db,
        zhiqiu_reports=zhiqiu_reports,
        xhs_db_path=xhs_db,
        l2_budget=2,
        dry_run=False,
        require_workdisk_uuid=False,
    )
    assert sync_res["status"] == "SYNCED"
    assert sync_res["zhiqiu_triage"]["reports_inspected"] == 2
    assert sync_res["zhiqiu_triage"]["new_p0_candidates"] == 1
    assert sync_res["p0_l2_queue"]["scheduled_count"] >= 1
    assert sync_res["xhs_incremental"]["status"] == "REFRESHED"
    assert sync_res["xhs_incremental"]["current_posts"] == 5
    assert (wiki / "06-methodology" / "xhs-audit" / "xhs_audit_summary.json").is_file()


def test_launchd_plist_template_and_no_v3_e_handoff_files() -> None:
    plist_path = REPO_ROOT / "deploy" / "launchd" / "com.rwb.feishu-personal-bot.plist"
    assert plist_path.is_file()

    parsed = plistlib.loads(plist_path.read_bytes())
    assert parsed["Label"] == "com.rwb.feishu-personal-bot"
    assert parsed["RunAtLoad"] is False
    prog_args = parsed["ProgramArguments"]
    assert isinstance(prog_args, list) and len(prog_args) >= 2
    python_bin = str(prog_args[0])
    assert ".research-workbench" in python_bin
    assert "a_share_research_lake/.venv" not in python_bin
    assert str(prog_args[1]).endswith("scripts/feishu_personal_bot.py")

    # V3-E Windows handoff package was dropped; ensure no V3-E artifacts exist
    assert not (REPO_ROOT / "scripts" / "verify_windows_v3_handoff.py").exists()
    assert not (
        REPO_ROOT / "docs" / "plans" / "2026-12-14-v3-windows-handoff-checklist.md"
    ).exists()


def test_all_four_excel_templates_offline_formula_and_balance_audits(tmp_path: Path) -> None:
    tpl_dir = REPO_ROOT / "templates" / "excel_models"
    assert tpl_dir.is_dir()

    for tid, spec in EXCEL_TEMPLATE_REGISTRY.items():
        src_xlsx = tpl_dir / spec.filename
        assert src_xlsx.is_file(), f"missing template: {src_xlsx}"

        # Audit temp copy so repo files are never mutated
        copy_xlsx = tmp_path / spec.filename
        shutil.copy2(src_xlsx, copy_xlsx)

        audit = audit_workbook_formulas(copy_xlsx)
        assert audit.passed is True, f"{tid} formula audit failed: {audit.formula_errors}"
        assert audit.formula_errors == []
        assert audit.needs_excel_relay is True
        assert len(audit.wind_formulas) >= 1

        offline = evaluate_template_balance_offline(copy_xlsx, tid)
        if spec.balance_pairs:
            assert len(offline) == len(spec.balance_pairs)
            assert all(
                item["passed"] for item in offline
            ), f"{tid} offline balance failed: {offline}"
        else:
            assert offline == []


def test_challenger_boundary_probes_protobuf_security_and_path_traversal(tmp_path: Path) -> None:
    # 1. Large varint (> 2^32), negative int32 service, empty/unicode headers, malformed wire bytes
    big_seq = (1 << 63) + 123456789
    big_log = (1 << 48) + 987654321
    frame = bot.Pbbp2Frame(
        seq_id=big_seq,
        log_id=big_log,
        service=-42,
        method=0,
        headers=[
            bot.Pbbp2Header(key="", value=""),
            bot.Pbbp2Header(key="中文键", value="值"),
            bot.Pbbp2Header(key="type", value="pong"),
        ],
        log_id_new="日志_new",
    )
    decoded = bot.Pbbp2Frame.decode(frame.encode())
    assert decoded.seq_id == big_seq
    assert decoded.log_id == big_log
    assert decoded.service == -42
    assert decoded.headers[0] == bot.Pbbp2Header(key="", value="")
    assert decoded.headers[1] == bot.Pbbp2Header(key="中文键", value="值")
    assert decoded.get_header("type") == "pong"

    for bad_bytes in (
        b"\x08\x80",
        b"\x08" + b"\x80" * 10 + b"\x01",
        b"\x42\x10abc",
        b"\x2a\x05\x0a\x03a",
        b"\x0b",
    ):
        with pytest.raises(ValueError, match="protobuf_"):
            bot.Pbbp2Frame.decode(bad_bytes)

    # 2. Config receive_id_type != "open_id" requires owner_open_id; spoofing via user_id fails
    cfg_no_owner = tmp_path / "chat_no_owner.json"
    cfg_no_owner.write_text(
        json.dumps(
            {
                "app_id": "cli_x",
                "app_secret": "sec_x",
                "receive_id": "oc_chat_1",
                "receive_id_type": "chat_id",
            }
        ),
        encoding="utf-8",
    )
    os.chmod(cfg_no_owner, 0o600)
    with pytest.raises(ValueError, match="missing_bound_open_id"):
        bot.load_feishu_config(cfg_no_owner)

    assert bot.is_authorized_owner({}, "ou_owner") is False
    assert (
        bot.is_authorized_owner(
            {"event": {"sender": {"sender_id": {"user_id": "ou_owner", "open_id": "ou_spoof"}}}},
            "ou_owner",
        )
        is False
    )
    assert (
        bot.is_authorized_owner(
            {"event": {"sender": {"sender_id": {"open_id": "ou_owner"}}}},
            "",
        )
        is False
    )

    # 3. PDF attachment filename path traversal stays inside hotfolder
    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)
    ctx = bot.BotContext(lake_root=lake, wiki_root=wiki, require_workdisk_uuid=False)
    res_pdf = bot.handle_owner_message(
        text="入库",
        ctx=ctx,
        attachment_name="../../evil.pdf",
        attachment_bytes=b"%PDF-1.4\n%%EOF\n",
    )
    dropped = Path(res_pdf["dropped_file"]).resolve()
    assert dropped.is_relative_to(ctx.hot_folder.resolve())
    assert dropped.name == "evil.pdf"


def test_regression_zero_price_commands_do_not_crash_or_write_zero_to_journal(
    tmp_path: Path,
) -> None:
    """Zero/non-positive prices must not raise uncaught ValueError or persist 0.0 prices."""
    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    def _offline_8088(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    with httpx.Client(transport=httpx.MockTransport(_offline_8088)) as offline_client:
        ctx = bot.BotContext(
            lake_root=lake,
            wiki_root=wiki,
            require_workdisk_uuid=False,
            http_client=offline_client,
        )
        # Must not crash WS handler with uncaught ValueError("stop_loss_price_must_be_positive")
        res_stop_zero = bot.handle_owner_message(text="/rwb stop 600519 0", ctx=ctx)
        assert res_stop_zero["intent"] == "invalid_command"
        assert res_stop_zero["error_code"] == "RWB_INVALID_STOP_PRICE"

        # Must not persist 0.0 buy/sell/stop_loss_price entries
        res_buy_zero = bot.handle_owner_message(
            text="/rwb buy 600519 0", ctx=ctx, event_id="e_zero_buy"
        )
        assert res_buy_zero["intent"] == "invalid_command"
        res_stop_inline_zero = bot.handle_owner_message(
            text="/rwb buy 600519 1500 --stop=0", ctx=ctx, event_id="e_zero_stop"
        )
        assert res_stop_inline_zero["intent"] == "invalid_command"
        res_sell_zero = bot.handle_owner_message(
            text="/rwb sell 600519 0", ctx=ctx, event_id="e_zero_sell"
        )
        assert res_sell_zero["intent"] == "invalid_command"

        # Invalid actions, missing args, unexpected args, control chars & >16000 chars fail closed
        assert (
            bot.handle_owner_message(text="/rwb unknown_action", ctx=ctx)["error_code"]
            == "RWB_COMMAND_UNKNOWN_ACTION"
        )
        assert (
            bot.handle_owner_message(text="/rwb stock", ctx=ctx)["error_code"]
            == "RWB_COMMAND_MISSING_ARG"
        )
        assert (
            bot.handle_owner_message(text="/rwb brief extra", ctx=ctx)["error_code"]
            == "RWB_COMMAND_UNEXPECTED_ARGS"
        )
        assert (
            bot.handle_owner_message(text="/rwb intake", ctx=ctx)["error_code"]
            == "RWB_COMMAND_MISSING_ARG"
        )
        assert (
            bot.handle_owner_message(text="/rwb intake hello\x00world", ctx=ctx)["error_code"]
            == "RWB_FEISHU_CONTROL_CHAR_REJECTED"
        )
        assert (
            bot.handle_owner_message(text="/rwb intake " + ("a" * 16_001), ctx=ctx)["error_code"]
            == "RWB_FEISHU_MESSAGE_TOO_LONG"
        )
        # Prefix boundary: `/rwbfoo` is NOT `/rwb` namespace -> silently ignored
        assert bot.handle_owner_message(text="/rwbfoo brief", ctx=ctx)["intent"] == "ignored"

    with sqlite3.connect(lake / "lake" / "research.sqlite3") as conn:
        count = conn.execute("SELECT COUNT(*) FROM trade_decision_journal").fetchone()[0]
    assert count == 0


def test_regression_malformed_fragment_headers_do_not_crash_ws_handler(tmp_path: Path) -> None:
    """Out-of-range fragment seq or non-numeric sum/seq must not crash handle_ws_frame."""
    cfg_path = _write_feishu_config(tmp_path / "feishu_app.json", receive_id="ou_owner")
    cfg = bot.load_feishu_config(cfg_path)
    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)
    ctx = bot.BotContext(lake_root=lake, wiki_root=wiki, require_workdisk_uuid=False)
    ws_bot = bot.FeishuPersonalWsBot(cfg, ctx)

    class _FakeWs:
        async def send(self, _data: bytes) -> None:
            return None

    f1 = bot.Pbbp2Frame(
        seq_id=1,
        method=1,
        headers=[
            bot.Pbbp2Header("type", "event"),
            bot.Pbbp2Header("message_id", "msg_bad_frag"),
            bot.Pbbp2Header("sum", "2"),
            bot.Pbbp2Header("seq", "99"),
        ],
        payload=b"{",
    )
    f2 = bot.Pbbp2Frame(
        seq_id=2,
        method=1,
        headers=[
            bot.Pbbp2Header("type", "event"),
            bot.Pbbp2Header("message_id", "msg_bad_frag"),
            bot.Pbbp2Header("sum", "2"),
            bot.Pbbp2Header("seq", "0"),
        ],
        payload=b"}",
    )
    asyncio.run(ws_bot.handle_ws_frame(f1.encode(), _FakeWs()))
    res = asyncio.run(ws_bot.handle_ws_frame(f2.encode(), _FakeWs()))
    assert isinstance(res, dict)


def test_regression_sync_daily_lake_zhiqiu_enqueue_corrupt_xhs_and_untiered_manifest(
    tmp_path: Path,
) -> None:
    """1. zhiqiu_reports=None must enqueue P0 rows read from doc_metadata_index.
    2. 0-byte/schema-less xhs_db_path must not crash sync_daily_zhiqiu_and_xhs_incremental.
    3. Untiered manifest items without value_tier/priority must not bypass P0 filter.
    """
    lake = _create_isolated_pit_lake(tmp_path)
    lake_db = lake / "lake" / "research.sqlite3"
    with sqlite3.connect(lake_db) as conn:
        conn.execute(
            "CREATE TABLE doc_metadata_index (doc_id TEXT PRIMARY KEY, title TEXT, "
            "source_or_broker TEXT, publish_date TEXT, doc_type TEXT, sw1 TEXT)"
        )
        conn.execute(
            "INSERT INTO doc_metadata_index VALUES "
            "('zq_lake_p0_1', '算力深度专题框架', '中信证券', '2026-12-13', '深度', '通信')"
        )
        conn.commit()

    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    # Untiered item in pdf-intake-manifest.json must not be admitted as P0_deep_framework
    (wiki / "00-intake" / "pdf-intake-manifest.json").write_text(
        json.dumps(
            {
                "documents": [
                    {
                        "doc_id": "src_untiered_noise",
                        "title": "晨会早报_无分级字段",
                        "status": "ok",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    empty_xhs = tmp_path / "corrupt_empty_xhs.sqlite"
    empty_xhs.write_bytes(b"")

    sync_res = sync_daily_zhiqiu_and_xhs_incremental(
        wiki_root=wiki,
        db_path=lake_db,
        zhiqiu_reports=None,
        xhs_db_path=empty_xhs,
        l2_budget=3,
        dry_run=False,
        require_workdisk_uuid=False,
    )
    assert sync_res["zhiqiu_triage"]["new_p0_candidates"] == 1
    scheduled_ids = {item["doc_id"] for item in sync_res["p0_l2_queue"]["scheduled_items"]}
    assert "zq_lake_p0_1" in scheduled_ids
    assert "src_untiered_noise" not in scheduled_ids
    assert sync_res["xhs_incremental"]["status"] != "REFRESHED"


def test_regression_closed_position_stop_loss_rejected_even_within_same_second(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When buy and sell share identical trade_date and 1s-granularity created_at,
    _update_stop_loss_direct must use rowid DESC tie-breaker and reject closed positions.
    """
    monkeypatch.setattr(
        "research_engine.backtest.trade_journal.utc_now_iso",
        lambda: "2026-12-13T18:00:00+00:00",
    )

    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    with httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(503))
    ) as offline_client:
        ctx = bot.BotContext(
            lake_root=lake,
            wiki_root=wiki,
            require_workdisk_uuid=False,
            http_client=offline_client,
        )
        buy_res = bot.handle_owner_message(
            text="/rwb 买 600519 1500 止损 1350", ctx=ctx, event_id="e_b1"
        )
        assert buy_res["record"]["action"] == "buy"

        sell_res = bot.handle_owner_message(text="/rwb 卖 600519 1600", ctx=ctx, event_id="e_s1")
        assert sell_res["record"]["action"] == "sell"

        upd_res = bot.handle_owner_message(text="/rwb 改止损 600519 1400", ctx=ctx, event_id="e_u1")
        assert upd_res["update"]["updated"] is False
        assert upd_res["update"]["reason"] == "position_already_closed"


def test_personal_bot_emits_feishu_cards_for_brief_stock_and_journal(tmp_path: Path) -> None:
    from research_engine.ops.feishu_cards import validate_feishu_card_payload

    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    with httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(503))
    ) as offline_client:
        ctx = bot.BotContext(
            lake_root=lake,
            wiki_root=wiki,
            require_workdisk_uuid=False,
            http_client=offline_client,
        )
        stock_res = bot.handle_owner_message(text="/rwb stock 600519", ctx=ctx, event_id="card_s1")
        assert isinstance(stock_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(stock_res["reply_card"])["valid"] is True

        brief_res = bot.handle_owner_message(text="/rwb brief", ctx=ctx, event_id="card_b1")
        assert isinstance(brief_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(brief_res["reply_card"])["valid"] is True

        bot.handle_owner_message(text="/rwb 买 600519 1500 止损 1380", ctx=ctx, event_id="card_j1")
        list_res = bot.handle_owner_message(text="/rwb list", ctx=ctx, event_id="card_l1")
        assert isinstance(list_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(list_res["reply_card"])["valid"] is True

        # Interactive Card 2.0 callback (`card.action.trigger`) honors strict owner-only gate
        cfg = bot.FeishuBotConfig(
            app_id="cli_test",
            app_secret="sec_test",
            receive_id="ou_owner_card",
            receive_id_type="open_id",
            bound_open_id="ou_owner_card",
            config_path=tmp_path / "feishu_test.json",
            file_mode=0o600,
        )
        ws_bot = bot.FeishuPersonalWsBot(cfg, ctx)
        owner_cb = {
            "header": {"event_id": "cb_1", "event_type": "card.action.trigger"},
            "event": {
                "operator": {"open_id": "ou_owner_card"},
                "action": {"value": {"rwb_action": "stock", "symbol": "600519.SH"}},
            },
        }
        cb_res = asyncio.run(ws_bot.process_event_payload(owner_cb, send_reply=False))
        assert cb_res["status"] == "ok" and cb_res["card_action"] == "stock"
        assert isinstance(cb_res.get("reply_card"), dict)

        stranger_cb = {
            "header": {"event_id": "cb_2", "event_type": "card.action.trigger"},
            "event": {
                "operator": {"open_id": "ou_stranger"},
                "action": {"value": {"rwb_action": "positions"}},
            },
        }
        rej = asyncio.run(ws_bot.process_event_payload(stranger_cb, send_reply=False))
        assert rej["status"] == "rejected_unauthorized_sender" and rej["handled"] is False

        # Verify pbbp2 WS ACK frame envelope (`code=200` + base64 `data` toast)
        import base64

        sent_frames: list[bytes] = []

        class _FakeWs:
            async def send(self, payload: bytes) -> None:
                sent_frames.append(payload)

        ctx.dry_run = True
        raw_cb_frame = bot.Pbbp2Frame(
            seq_id=7,
            log_id=7,
            service=1,
            method=1,
            headers=[
                bot.Pbbp2Header(key="type", value="event"),
                bot.Pbbp2Header(key="message_id", value="cb_ws_1"),
            ],
            payload=json.dumps(
                {
                    "header": {"event_id": "cb_ws_1", "event_type": "card.action.trigger"},
                    "event": {
                        "operator": {"open_id": "ou_owner_card"},
                        "action": {"value": {"rwb_action": "positions"}},
                    },
                },
                ensure_ascii=False,
            ).encode("utf-8"),
        ).encode()
        ws_res = asyncio.run(ws_bot.handle_ws_frame(raw_cb_frame, _FakeWs()))
        assert ws_res["status"] == "ok" and ws_res["card_action"] == "positions"
        assert len(sent_frames) == 1
        ack_frame = bot.Pbbp2Frame.decode(sent_frames[0])
        ack_env = json.loads(ack_frame.payload.decode("utf-8"))
        assert ack_env["code"] == 200
        toast_body = json.loads(base64.b64decode(ack_env["data"]).decode("utf-8"))
        assert toast_body["toast"]["type"] == "info"


def test_v4_bot_commands_hub_smart_router_watch_mandate_receipts_and_debounce(
    tmp_path: Path,
) -> None:
    from research_engine.ops.feishu_cards import validate_feishu_card_payload

    lake = _create_isolated_pit_lake(tmp_path)
    wiki = tmp_path / "wiki"
    init_research_wiki(wiki, dry_run=False)

    with httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(503))
    ) as offline_client:
        ctx = bot.BotContext(
            lake_root=lake,
            wiki_root=wiki,
            require_workdisk_uuid=False,
            http_client=offline_client,
            enable_live_network=False,
        )

        # 1. `/rwb` emits 6-button Command Hub Card
        hub_res = bot.handle_owner_message(text="/rwb", ctx=ctx)
        assert hub_res["intent"] == "help"
        assert isinstance(hub_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(hub_res["reply_card"])["valid"] is True
        assert "盘前早参" in json.dumps(hub_res["reply_card"], ensure_ascii=False)

        # 2. Full-tier brief commands: 盘前 / 午盘 / 盘后 / 周报
        for cmd_txt, expected_tier in (
            ("/rwb 盘前", "pre_market"),
            ("/rwb 午盘", "midday"),
            ("/rwb 盘后", "daily_post_close"),
        ):
            t_res = bot.handle_owner_message(text=cmd_txt, ctx=ctx)
            assert t_res["intent"] == "brief_tier"
            assert t_res["tier"] == expected_tier
            assert isinstance(t_res.get("reply_card"), dict)
            assert validate_feishu_card_payload(t_res["reply_card"])["valid"] is True

        # 3. Smart `/rwb 查` router across index / benchmark / sector / stock
        idx_res = bot.handle_owner_message(text="/rwb 查 科创综指", ctx=ctx)
        assert idx_res["intent"] == "index_diagnose"
        assert idx_res["symbol"] == "000680.SH"
        assert validate_feishu_card_payload(idx_res["reply_card"])["valid"] is True

        bm_res = bot.handle_owner_message(text="/rwb 查 COMEX黄金", ctx=ctx)
        assert bm_res["intent"] == "index_diagnose"
        assert bm_res["asset_type"] == "benchmark"
        assert validate_feishu_card_payload(bm_res["reply_card"])["valid"] is True

        sec_res = bot.handle_owner_message(text="/rwb 行业 通信", ctx=ctx)
        assert sec_res["intent"] == "sector_diagnose"
        assert validate_feishu_card_payload(sec_res["reply_card"])["valid"] is True

        sec_via_query = bot.handle_owner_message(text="/rwb 查 通信", ctx=ctx)
        assert sec_via_query["intent"] == "sector_diagnose"

        # 4. Watchlist commands: `/rwb 自选`, `/rwb 加自选`, `/rwb 删自选`
        wl_res = bot.handle_owner_message(text="/rwb 自选", ctx=ctx)
        assert wl_res["intent"] == "watchlist_show"
        assert validate_feishu_card_payload(wl_res["reply_card"])["valid"] is True

        wl_add = bot.handle_owner_message(text="/rwb 加自选 科创综指", ctx=ctx)
        assert wl_add["intent"] == "watchlist_add" and wl_add["symbol"] == "000680.SH"
        assert validate_feishu_card_payload(wl_add["reply_card"])["valid"] is True

        wl_del = bot.handle_owner_message(text="/rwb 删自选 科创综指", ctx=ctx)
        assert wl_del["intent"] == "watchlist_del"
        assert validate_feishu_card_payload(wl_del["reply_card"])["valid"] is True

        # 5. 7-Mandate commands: `/rwb 组合 全天候`, `/rwb 组合 默认 大类战术`
        m_res = bot.handle_owner_message(text="/rwb 组合 全天候", ctx=ctx)
        assert m_res["intent"] == "mandate_view" and m_res["mandate_id"] == "all_weather"
        assert validate_feishu_card_payload(m_res["reply_card"])["valid"] is True

        m_def = bot.handle_owner_message(text="/rwb 组合 默认 大类战术", ctx=ctx)
        assert m_def["intent"] == "mandate_set_default" and m_def["mandate_id"] == "macro_tactical"
        assert validate_feishu_card_payload(m_def["reply_card"])["valid"] is True

        # 6. `/rwb buy` with optional shares (`100股`) + compact receipt cards for buy/stop/sell/intake
        buy_res = bot.handle_owner_message(
            text="/rwb buy 300308 120 100股 止损 108", ctx=ctx, event_id="v4_buy"
        )
        assert buy_res["intent"] == "journal_buy"
        assert isinstance(buy_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(buy_res["reply_card"])["valid"] is True
        with sqlite3.connect(lake / "lake" / "research.sqlite3") as conn:
            snap_raw = conn.execute(
                "SELECT snapshot_7d_json FROM trade_decision_journal WHERE entry_id = ?",
                (buy_res["record"]["entry_id"],),
            ).fetchone()[0]
        assert json.loads(snap_raw)["shares"] == pytest.approx(100.0)

        stop_res = bot.handle_owner_message(text="/rwb 改止损 300308 112", ctx=ctx)
        assert isinstance(stop_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(stop_res["reply_card"])["valid"] is True

        sell_res = bot.handle_owner_message(text="/rwb sell 300308 132", ctx=ctx)
        assert isinstance(sell_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(sell_res["reply_card"])["valid"] is True
        assert "+10.00%" in json.dumps(sell_res["reply_card"], ensure_ascii=False)

        intake_res = bot.handle_owner_message(
            text="/rwb 入库 300308 光模块景气度超预期，海外资本开支上修。", ctx=ctx
        )
        assert isinstance(intake_res.get("reply_card"), dict)
        assert validate_feishu_card_payload(intake_res["reply_card"])["valid"] is True

        # 7. New callback actions + `post_close` alias + 3-second debounce lock
        cfg = bot.FeishuBotConfig(
            app_id="cli_test",
            app_secret="sec_test",
            receive_id="ou_owner_v4",
            receive_id_type="open_id",
            bound_open_id="ou_owner_v4",
            config_path=tmp_path / "feishu_v4.json",
            file_mode=0o600,
        )
        ws_bot = bot.FeishuPersonalWsBot(cfg, ctx, debounce_seconds=3.0)

        def _cb(eid: str, val: dict[str, Any]) -> dict[str, Any]:
            return {
                "header": {"event_id": eid, "event_type": "card.action.trigger"},
                "event": {
                    "operator": {"open_id": "ou_owner_v4"},
                    "action": {"value": val},
                },
            }

        # Both `post_close` alias and `daily_post_close` work; rapid duplicate within 3s is debounced
        cb_post = asyncio.run(
            ws_bot.process_event_payload(
                _cb("v4_cb_post_1", {"rwb_action": "refresh_brief", "tier": "post_close"}),
                send_reply=False,
            )
        )
        assert cb_post["status"] == "ok" and cb_post["tier"] == "daily_post_close"
        assert validate_feishu_card_payload(cb_post["reply_card"])["valid"] is True

        cb_post_dup = asyncio.run(
            ws_bot.process_event_payload(
                _cb("v4_cb_post_2", {"rwb_action": "refresh_brief", "tier": "daily_post_close"}),
                send_reply=False,
            )
        )
        assert cb_post_dup["status"] == "debounced_duplicate_click"
        assert cb_post_dup["handled"] is False

        # Other new callback actions proceed without being blocked by post_close debounce
        for eid, val in (
            ("v4_cb_watch", {"rwb_action": "watch"}),
            (
                "v4_cb_wtog",
                {
                    "rwb_action": "watch_toggle",
                    "symbol": "000680.SH",
                    "name": "科创综指",
                    "asset_type": "index",
                    "op": "add",
                },
            ),
            ("v4_cb_sec", {"rwb_action": "sector", "sector": "通信"}),
            ("v4_cb_man", {"rwb_action": "mandate", "mandate_id": "all_weather"}),
            ("v4_cb_idx", {"rwb_action": "index", "symbol": "000680.SH"}),
        ):
            r = asyncio.run(ws_bot.process_event_payload(_cb(eid, val), send_reply=False))
            assert r["status"] == "ok", (eid, r)
            assert isinstance(r.get("reply_card"), dict)
            assert validate_feishu_card_payload(r["reply_card"])["valid"] is True
