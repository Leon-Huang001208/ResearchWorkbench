"""Unit tests for pre-open market fallback to previous valid trading session."""

from __future__ import annotations

import json
from pathlib import Path

from app.research_web.datahub import DataHub
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.store import Store, StoreError


def test_preopen_detectors_distinguish_preopen_call_auction_and_live():
    # 09:10 pre-open: price None, amount 0.0
    assert DataHub._is_preopen_empty_market_quotes(
        [{"asset": "600000.SH", "price": None, "change_pct": 0.0, "amount": 0.0}]
    )
    # 09:20 call auction: indicative price present, amount None (zero matched turnover)
    assert DataHub._is_preopen_empty_market_quotes(
        [{"asset": "600000.SH", "price": 10.28, "change_pct": 0.1, "amount": None}]
    )
    # 09:30+ live trading: positive turnover
    assert not DataHub._is_preopen_empty_market_quotes(
        [{"asset": "600000.SH", "price": 10.28, "change_pct": 0.1, "amount": 52_000_000.0}]
    )
    # Pre-open flows: main_net all None
    assert DataHub._is_preopen_empty_sector_flows(
        [{"board_id": "BK0420", "name": "航空机场", "change_pct": 0.0, "main_net": None}]
    )
    # Live flows: main_net populated
    assert not DataHub._is_preopen_empty_sector_flows(
        [{"board_id": "BK0420", "name": "航空机场", "change_pct": 1.2, "main_net": -68_939_312.0}]
    )


def test_last_valid_session_persists_survives_prune_and_switches_to_live(tmp_path: Path):
    store = Store(tmp_path)
    hub = DataHub(store)
    q_quotes = BusinessQuery(
        capability="market_snapshot",
        source="eastmoney_market",
        parameters={"asset_type": "stock", "exchange": "ALL"},
    )
    q_flows = BusinessQuery(
        capability="index_data",
        source="eastmoney_market",
        parameters={"dataset": "flows", "kind": "industry", "period": "today"},
    )

    # 1. Day 1 valid session is persisted to last-valid-sessions
    prev_quote_rows = [
        {
            "asset": "600519.SH",
            "name": "贵州茅台",
            "price": 1520.0,
            "change_pct": 1.8,
            "amount": 4.5e9,
        }
    ]
    prev_flow_rows = [
        {"board_id": "BK0420", "name": "航空机场", "change_pct": 2.1, "main_net": 1.8e8}
    ]
    hub._read_snapshot_rows = lambda _sid, did: {
        "did-day1-quotes": prev_quote_rows,
        "did-day1-flows": prev_flow_rows,
        "did-day2-preopen-quotes": [
            {
                "asset": "600519.SH",
                "name": "贵州茅台",
                "price": None,
                "change_pct": 0.0,
                "amount": 0.0,
            }
        ],
        "did-day2-preopen-flows": [
            {"board_id": "BK0420", "name": "航空机场", "change_pct": 0.0, "main_net": None}
        ],
        "did-day2-live-quotes": [
            {
                "asset": "600519.SH",
                "name": "贵州茅台",
                "price": 1535.0,
                "change_pct": 0.99,
                "amount": 1.2e9,
            }
        ],
    }[did]

    day1_q = hub._apply_market_preopen_session_policy(
        "market",
        q_quotes,
        {
            "dataset_id": "did-day1-quotes",
            "provider": "eastmoney_market",
            "authorization_fingerprint": hub.source_configuration_digest("eastmoney_market"),
            "source": "eastmoney_market",
            "as_of": "2026-12-10T15:00:00+08:00",
            "status": "complete",
            "provider_metadata": {},
            "limitations": [],
        },
    )
    assert day1_q["dataset_id"] == "did-day1-quotes"
    hub._apply_market_preopen_session_policy(
        "market",
        q_flows,
        {
            "dataset_id": "did-day1-flows",
            "provider": "eastmoney_market",
            "authorization_fingerprint": hub.source_configuration_digest("eastmoney_market"),
            "source": "eastmoney_market",
            "as_of": "2026-12-10T15:00:00+08:00",
            "status": "complete",
            "provider_metadata": {},
            "limitations": [],
        },
    )

    # 2. Day 2 pre-open returns Day 1 closing data even with zero snapshots in rolling list()
    day2_pre_q = hub._apply_market_preopen_session_policy(
        "market",
        q_quotes,
        {
            "dataset_id": "did-day2-preopen-quotes",
            "provider": "eastmoney_market",
            "authorization_fingerprint": hub.source_configuration_digest("eastmoney_market"),
            "source": "eastmoney_market",
            "as_of": "2026-12-11T09:10:00+08:00",
            "status": "complete",
            "provider_metadata": {},
            "limitations": [],
        },
    )
    assert day2_pre_q["provider_metadata"]["previous_session_fallback"] is True
    assert day2_pre_q["provider_metadata"]["fallback_trade_date"] == "2026-12-10"
    assert day2_pre_q["_fallback_rows"] == prev_quote_rows

    day2_pre_f = hub._apply_market_preopen_session_policy(
        "market",
        q_flows,
        {
            "dataset_id": "did-day2-preopen-flows",
            "provider": "eastmoney_market",
            "authorization_fingerprint": hub.source_configuration_digest("eastmoney_market"),
            "source": "eastmoney_market",
            "as_of": "2026-12-11T09:10:00+08:00",
            "status": "complete",
            "provider_metadata": {},
            "limitations": [],
        },
    )
    assert day2_pre_f["provider_metadata"]["previous_session_fallback"] is True
    assert day2_pre_f["provider_metadata"]["fallback_trade_date"] == "2026-12-10"
    assert day2_pre_f["_fallback_rows"] == prev_flow_rows

    # 3. Day 2 live trading switches seamlessly back to live data and updates persisted file
    day2_live_q = hub._apply_market_preopen_session_policy(
        "market",
        q_quotes,
        {
            "dataset_id": "did-day2-live-quotes",
            "provider": "eastmoney_market",
            "authorization_fingerprint": hub.source_configuration_digest("eastmoney_market"),
            "source": "eastmoney_market",
            "as_of": "2026-12-11T09:31:00+08:00",
            "status": "complete",
            "provider_metadata": {},
            "limitations": [],
        },
    )
    assert "previous_session_fallback" not in day2_live_q["provider_metadata"]
    saved_path = hub._last_valid_session_path(q_quotes.fingerprint())
    assert saved_path is not None and saved_path.is_file()
    saved_json = json.loads(saved_path.read_text(encoding="utf-8"))
    assert saved_json["trade_date"] == "2026-12-11"
    assert saved_json["rows"][0]["price"] == 1535.0


def test_preopen_rechecks_saved_and_rolling_authority(tmp_path, monkeypatch):
    hub = DataHub(Store(tmp_path))
    query = BusinessQuery(
        capability="market_snapshot", parameters={"asset_type": "stock", "exchange": "ALL"}
    )
    live = {
        "dataset_id": "live",
        "provider": "eastmoney_market",
        "status": "complete",
        "query_fingerprint": query.fingerprint(),
        "authorization_fingerprint": hub.source_configuration_digest("eastmoney_market"),
    }
    blank = {"dataset_id": "blank", "provider": "wind", "status": "empty"}
    monkeypatch.setattr(
        hub,
        "_read_snapshot_rows",
        lambda sid, did: [{"price": 10, "amount": 100}] if did == "live" else [],
    )
    monkeypatch.setattr(hub, "list", lambda sid: [live])
    apply = hub._apply_market_preopen_session_policy
    apply("market", query, live)
    assert apply("market", query, blank)["provider"] == "eastmoney_market"
    with monkeypatch.context() as patch:
        patch.setattr(hub, "source_configuration_digest", lambda source: "changed")
        assert apply("market", query, blank) is blank
    seen = []

    def deny(sid, q, **kwargs):
        seen.append(kwargs["provider"])
        raise StoreError("撤权", "data_outside_declared_scope", 403)

    with monkeypatch.context() as patch:
        patch.setattr(hub, "_authorize_query", deny)
        assert apply("market", query, blank) is blank
        assert seen == ["eastmoney_market", "eastmoney_market"]
    live.pop("authorization_fingerprint")
    apply("market", query, live)
    assert apply("market", query, blank) is blank
