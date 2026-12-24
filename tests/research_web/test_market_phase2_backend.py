"""Offline deterministic backend tests for Market Module Phase 2.

Covers:
1. Extended `get_stock_board` datasets: `broken_limit_pool`, `limit_down_pool`,
   `prev_limit_up_pool`, `daily_billboard`, plus 100% backward compatibility
   for `limit_up_pool` and `billboard`.
2. Batch HK/US quotes via `get_stock_quote(view="tencent_overseas")` on
   `ext_tencent/overseas-stock-quote-batch` (`qt.gtimg.cn`), verifying GB18030
   parsing, unit normalization, `BRK-B.US` -> `usBRK.B` mapping, 50-stock cap,
   mixed-market/CN rejection, and preservation of standard 20-stock `snapshot`.
3. Extended `GET /api/research/market/lake-anchors` with read-only WorkDisk PIT
   lake `southbound` (`HK_SOUTHBOUND_NET_BUY`) and `margin`
   (`CN_MARGIN_BALANCE_TOTAL_YI`) anchors, graceful null fallback when series
   are missing or disk is unmounted, and Phase 2 brief formatting.
4. External source registration & DSH runtime tool manifest alignment.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web import market_brief, market_routes
from app.research_web.datahub import providers_external
from app.research_web.datahub.external_sources import readable_endpoints
from app.research_web.datahub.task_contracts import business_query, dsh_tool_definitions

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_hk_quote_line(
    code: str,
    name: str,
    eng: str,
    price: str,
    prev_close: str,
    change: str,
    change_pct: str,
    amount: str,
    mcap_yi: str,
    turnover_pct: str = "0.11",
    currency: str = "HKD",
) -> str:
    fields = ["0"] * 78
    fields[0] = "100"
    fields[1] = name
    fields[2] = code
    fields[3] = price
    fields[4] = prev_close
    fields[5] = prev_close
    fields[6] = "10113183.0"
    fields[30] = "2026/12/24 11:59:59"
    fields[31] = change
    fields[32] = change_pct
    fields[33] = price
    fields[34] = prev_close
    fields[36] = "10113183.0"
    fields[37] = amount
    fields[39] = "13.11"
    fields[43] = "1.61"
    fields[44] = mcap_yi
    fields[45] = mcap_yi
    fields[46] = eng
    fields[59] = turnover_pct
    fields[75] = currency
    return f'v_hk{code}="' + "~".join(fields) + '";'


def _make_us_quote_line(
    code: str,
    exch_code: str,
    name: str,
    eng: str,
    price: str,
    prev_close: str,
    change: str,
    change_pct: str,
    amount: str,
    mcap_yi: str,
    turnover_pct: str = "0.17",
    currency: str = "USD",
) -> str:
    fields = ["0"] * 73
    fields[0] = "200"
    fields[1] = name
    fields[2] = exch_code
    fields[3] = price
    fields[4] = prev_close
    fields[5] = prev_close
    fields[6] = "24437843"
    fields[30] = "2026-12-23 16:00:01"
    fields[31] = change
    fields[32] = change_pct
    fields[33] = price
    fields[34] = prev_close
    fields[35] = currency
    fields[36] = "24437843"
    fields[37] = amount
    fields[38] = turnover_pct
    fields[39] = "38.13"
    fields[43] = "0.80"
    fields[44] = mcap_yi
    fields[45] = mcap_yi
    fields[46] = eng
    return f'v_us{code}="' + "~".join(fields) + '";'


def _create_phase2_mock_lake(
    lake_root: Path,
    *,
    include_southbound: bool = True,
    margin_rows: list[tuple[str, float]] | None = None,
) -> Path:
    db_path = lake_root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE bars_daily_raw (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            amount REAL
        );
        CREATE TABLE macro_series_pit (
            series_id TEXT NOT NULL,
            business_date TEXT NOT NULL,
            value REAL
        );
        INSERT INTO bars_daily_raw(symbol, trade_date, asset_type, amount) VALUES
            ('600519.SH', '2026-12-23', 'stock', 5200000000.0),
            ('000001.SZ', '2026-12-23', 'stock', 3800000000.0);
        INSERT INTO macro_series_pit(series_id, business_date, value) VALUES
            ('CN_BOND_10Y', '2026-12-23', 1.5211),
            ('CN_BOND_10Y', '2026-12-22', 1.5207),
            ('US_BOND_10Y', '2026-12-23', 5.0300),
            ('US_BOND_10Y', '2026-12-22', 5.0200);
        """)
    if include_southbound:
        conn.execute(
            "INSERT INTO macro_series_pit(series_id, business_date, value) VALUES (?, ?, ?)",
            ("HK_SOUTHBOUND_NET_BUY", "2026-12-11", 88.1853),
        )
    if margin_rows is None:
        margin_rows = [("2026-12-17", 22255.0234), ("2026-12-16", 22226.5403)]
    for dt, val in margin_rows:
        conn.execute(
            "INSERT INTO macro_series_pit(series_id, business_date, value) VALUES (?, ?, ?)",
            ("CN_MARGIN_BALANCE_TOTAL_YI", dt, val),
        )
    conn.commit()
    conn.close()
    return db_path


# ---------------------------------------------------------------------------
# 1. Extended get_stock_board datasets & backward compatibility
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dataset", "endpoint_id", "expected_path", "sample_row"),
    [
        (
            "broken_limit_pool",
            "stock-broken-limit-pool",
            "/getTopicZBPool",
            {
                "c": "002918",
                "m": 0,
                "n": "蒙娜丽莎",
                "p": 9650,
                "ztp": 11030,
                "zdp": -3.79,
                "amount": 596304656,
                "hs": 27.94,
                "fbt": 92500,
                "zbc": 1,
                "zf": 18.25,
                "hybk": "家居用品",
            },
        ),
        (
            "limit_down_pool",
            "stock-limit-down-pool",
            "/getTopicDTPool",
            {
                "c": "600533",
                "m": 1,
                "n": "栖霞建设",
                "p": 1350,
                "zdp": -10.0,
                "amount": 58179898,
                "hs": 4.0,
                "fund": 3551679,
                "lbt": 140920,
                "days": 1,
                "oc": 10,
                "hybk": "房地产开",
            },
        ),
        (
            "prev_limit_up_pool",
            "stock-prev-limit-up-pool",
            "/getYesterdayZTPool",
            {
                "c": "000573",
                "m": 0,
                "n": "粤宏远Ａ",
                "p": 7360,
                "ztp": 7430,
                "zdp": 9.04,
                "amount": 1756941776,
                "hs": 38.06,
                "yfbt": 93000,
                "ylbc": 5,
                "hybk": "房地产开",
            },
        ),
    ],
)
async def test_get_stock_board_new_topic_pools(dataset, endpoint_id, expected_path, sample_row):
    req_id, query = business_query(
        "get_stock_board",
        {"request_id": f"req-{dataset}", "dataset": dataset, "date": "2026-12-24"},
    )
    assert req_id == f"req-{dataset}"
    assert query.capability == "external_data"
    assert query.source == "ext_eastmoney"
    assert query.allow_fallback is False
    assert query.parameters["dataset"] == endpoint_id
    assert json.loads(query.parameters["arguments_json"]) == {"params": {"date": "20261224"}}

    async def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "push2ex.eastmoney.com"
        assert request.url.path == expected_path
        assert request.url.params["date"] == "20261224"
        return httpx.Response(
            200,
            json={"rc": 0, "data": {"qdate": 20261224, "tc": 1, "pool": [sample_row]}},
        )

    result = await providers_external.fetch(query, transport=httpx.MockTransport(reply))
    assert result.status == "snapshot"
    assert result.rows == [sample_row]
    assert result.provider_total == 1
    assert result.pagination_complete is True

    # Empty null data degrades cleanly to empty snapshot
    empty_res = await providers_external.fetch(
        query,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"rc": 0, "data": None})),
    )
    assert empty_res.status == "empty"
    assert empty_res.rows == []

    # Stale qdate < requested date is rejected
    stale_res = await providers_external.fetch(
        query,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"rc": 0, "data": {"qdate": 20261220, "tc": 0, "pool": []}}
            )
        ),
    )
    assert stale_res.status == "failed"
    assert "stock_source_payload_invalid" in stale_res.limitations


@pytest.mark.asyncio
async def test_get_stock_board_daily_billboard_success_empty_and_validation():
    _, query = business_query(
        "get_stock_board",
        {
            "request_id": "req-daily-bb",
            "dataset": "daily_billboard",
            "date": "2026-12-24",
            "page": 1,
            "page_size": 50,
        },
    )
    assert query.source == "ext_eastmoney"
    assert query.parameters["dataset"] == "stock-daily-billboard"
    assert json.loads(query.parameters["arguments_json"]) == {
        "params": {"trade_date": "2026-12-24", "page": 1, "page_size": 50}
    }

    row = {
        "SECURITY_CODE": "002017",
        "SECUCODE": "002017.SZ",
        "SECURITY_NAME_ABBR": "东信和平",
        "TRADE_DATE": "2026-12-24 00:00:00",
        "CLOSE_PRICE": 20.88,
        "CHANGE_RATE": 10.0105,
        "TURNOVERRATE": 18.6606,
        "FREE_MARKET_CAP": 12113999482.32,
        "BILLBOARD_NET_AMT": 188614526.31,
        "BILLBOARD_BUY_AMT": 575952538.81,
        "BILLBOARD_SELL_AMT": 387338012.5,
        "EXPLANATION": "连续三个交易日内，涨幅偏离值累计达到20%的证券",
        "EXPLAIN": "1家机构买入，成功率42.63%",
        "TRADE_MARKET": "深交所主板",
    }

    async def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "datacenter-web.eastmoney.com"
        assert request.url.params["reportName"] == "RPT_DAILYBILLBOARD_DETAILSNEW"
        assert "2026-12-24" in request.url.params["filter"]
        assert request.url.params["pageSize"] == "50"
        assert request.url.params["pageNumber"] == "1"
        return httpx.Response(
            200,
            json={"success": True, "code": 0, "result": {"count": 1, "data": [row]}},
        )

    res = await providers_external.fetch(query, transport=httpx.MockTransport(reply))
    assert res.status == "snapshot"
    assert res.rows == [row]
    assert res.provider_total == 1
    assert res.pagination_complete is True

    # EastMoney returns code=9201 & result=None on weekends/non-trading days -> clean empty
    empty_res = await providers_external.fetch(
        query,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "version": None,
                    "result": None,
                    "success": False,
                    "message": "返回数据为空",
                    "code": 9201,
                },
            )
        ),
    )
    assert empty_res.status == "empty"
    assert empty_res.rows == []
    assert empty_res.provider_total == 0
    assert empty_res.pagination_complete is True

    # Mismatched TRADE_DATE is rejected
    bad_date_res = await providers_external.fetch(
        query,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "success": True,
                    "code": 0,
                    "result": {
                        "count": 1,
                        "data": [{**row, "TRADE_DATE": "2026-12-20 00:00:00"}],
                    },
                },
            )
        ),
    )
    assert bad_date_res.status == "failed"
    assert "stock_source_payload_invalid" in bad_date_res.limitations


def test_get_stock_board_validation_and_backward_compat():
    # Backward compatibility: limit_up_pool & billboard unchanged
    _, q_lu = business_query(
        "get_stock_board",
        {"request_id": "compat-1", "dataset": "limit_up_pool", "date": "2026-12-24"},
    )
    assert q_lu.parameters["dataset"] == "stock-limit-up-pool"
    assert json.loads(q_lu.parameters["arguments_json"]) == {"params": {"date": "20261224"}}

    _, q_bb = business_query(
        "get_stock_board",
        {"request_id": "compat-2", "dataset": "billboard", "asset": "600519.SH", "page": 2},
    )
    assert q_bb.parameters["dataset"] == "stock-billboard"
    assert json.loads(q_bb.parameters["arguments_json"]) == {
        "params": {"code": "600519", "page": 2}
    }

    # Error preservation & new dataset guards
    for invalid_args in (
        {"dataset": "limit_up_pool"},
        {"dataset": "limit_up_pool", "date": "2026-12-24", "asset": "600519.SH"},
        {"dataset": "limit_up_pool", "date": "2026-12-24", "page_size": 50},
        {"dataset": "broken_limit_pool"},
        {"dataset": "broken_limit_pool", "date": "2026-12-24", "asset": "600519.SH"},
        {"dataset": "limit_down_pool"},
        {"dataset": "prev_limit_up_pool"},
        {"dataset": "daily_billboard"},
        {"dataset": "daily_billboard", "date": "2026-12-24", "asset": "600519.SH"},
        {"dataset": "daily_billboard", "date": "2026-12-24", "page_size": 201},
        {"dataset": "billboard"},
    ):
        with pytest.raises(ValueError):
            business_query("get_stock_board", {"request_id": "bad", **invalid_args})


# ---------------------------------------------------------------------------
# 2. Batch HK/US quotes via get_stock_quote(view="tencent_overseas")
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_stock_quote_tencent_overseas_hk_batch():
    _, query = business_query(
        "get_stock_quote",
        {
            "request_id": "hk-batch",
            "view": "tencent_overseas",
            "assets": ["00700.HK", "09988.HK"],
            "refresh": True,
        },
    )
    assert query.capability == "external_data"
    assert query.source == "ext_tencent"
    assert query.refresh is True
    assert query.parameters["dataset"] == "overseas-stock-quote-batch"
    assert json.loads(query.parameters["arguments_json"]) == {
        "params": {"codes": "hk00700,hk09988"}
    }

    payload = "\n".join(
        [
            _make_hk_quote_line(
                "00700",
                "腾讯控股",
                "TENCENT",
                "359.000",
                "360.600",
                "-1.600",
                "-0.44",
                "3621857086.630",
                "32635.1037",
            ),
            _make_hk_quote_line(
                "09988",
                "阿里巴巴-W",
                "BABA-W",
                "83.750",
                "83.850",
                "-0.100",
                "-0.12",
                "1655959517.850",
                "16679.7849",
            ),
        ]
    ).encode("gb18030")

    async def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "qt.gtimg.cn"
        assert "hk00700" in str(request.url) and "hk09988" in str(request.url)
        return httpx.Response(200, content=payload)

    res = await providers_external.fetch(query, transport=httpx.MockTransport(reply))
    assert res.status == "snapshot"
    assert res.provider_total == 2
    assert res.pagination_complete is True
    assert len(res.rows) == 2

    tencent = res.rows[0]
    assert tencent["symbol"] == "00700.HK"
    assert tencent["code"] == "00700"
    assert tencent["market"] == "HK"
    assert tencent["name"] == "腾讯控股"
    assert tencent["english_name"] == "TENCENT"
    assert tencent["price"] == 359.0
    assert tencent["prev_close"] == 360.6
    assert tencent["change"] == -1.6
    assert tencent["change_pct"] == -0.44
    assert tencent["amount"] == 3621857086.63
    assert tencent["turnover_pct"] == 0.11
    assert tencent["total_market_cap"] == 3263510370000.0
    assert tencent["currency"] == "HKD"
    assert tencent["quote_time"] == "2026-12-24 11:59:59"
    assert tencent["source"] == "tencent"


@pytest.mark.asyncio
async def test_get_stock_quote_tencent_overseas_us_batch_and_partial_skip():
    _, query = business_query(
        "get_stock_quote",
        {
            "request_id": "us-batch",
            "view": "tencent_overseas",
            "assets": ["AAPL.US", "BRK-B.US", "NVDA.US"],
        },
    )
    assert json.loads(query.parameters["arguments_json"]) == {
        "params": {"codes": "usAAPL,usBRK.B,usNVDA"}
    }

    # Include an empty body for NVDA to ensure graceful skip of missing ticker
    payload = "\n".join(
        [
            _make_us_quote_line(
                "AAPL",
                "AAPL.OQ",
                "苹果",
                "Apple Inc.",
                "342.43",
                "341.54",
                "0.89",
                "0.26",
                "8362866443",
                "49762.55082",
            ),
            _make_us_quote_line(
                "BRK.B",
                "BRK.B.N",
                "伯克希尔B",
                "Berkshire Hathaway",
                "585.42",
                "584.20",
                "1.22",
                "0.21",
                "1234567890",
                "12437.36049",
            ),
            'v_usNVDA="";',
        ]
    ).encode("gb18030")

    res = await providers_external.fetch(
        query, transport=httpx.MockTransport(lambda _: httpx.Response(200, content=payload))
    )
    assert res.status == "snapshot"
    assert [row["symbol"] for row in res.rows] == ["AAPL.US", "BRK.B.US"]
    assert res.rows[0]["currency"] == "USD"
    assert res.rows[0]["turnover_pct"] == 0.17
    assert res.rows[0]["total_market_cap"] == 4976255082000.0
    assert res.rows[1]["code"] == "BRK.B"
    assert res.rows[1]["market"] == "US"

    # Unexpected symbol in response must fail closed
    spoofed = _make_us_quote_line(
        "MSFT",
        "MSFT.OQ",
        "微软",
        "Microsoft",
        "460.21",
        "458.91",
        "1.30",
        "0.28",
        "5732277444",
        "34176.08995",
    ).encode("gb18030")
    spoof_res = await providers_external.fetch(
        query, transport=httpx.MockTransport(lambda _: httpx.Response(200, content=spoofed))
    )
    assert spoof_res.status == "failed"
    assert "stock_source_payload_invalid" in spoof_res.limitations


def test_get_stock_quote_tencent_overseas_validation_and_snapshot_cap():
    # 50 HK stocks allowed under tencent_overseas
    hk50 = [f"{i:05d}.HK" for i in range(1, 51)]
    _, q50 = business_query(
        "get_stock_quote", {"request_id": "hk50", "view": "tencent_overseas", "assets": hk50}
    )
    assert len(json.loads(q50.parameters["arguments_json"])["params"]["codes"].split(",")) == 50

    # Standard snapshot still enforces <= 20 assets and routes overseas to ext_gjresearch
    _, q_std_hk = business_query(
        "get_stock_quote", {"request_id": "std-hk", "assets": ["00700.HK"]}
    )
    assert q_std_hk.capability == "market_snapshot"
    assert q_std_hk.source == "ext_gjresearch"

    for invalid_args in (
        {"view": "tencent_overseas"},
        {"view": "tencent_overseas", "assets": [f"{i:05d}.HK" for i in range(1, 52)]},
        {"view": "tencent_overseas", "assets": ["00700.HK", "AAPL.US"]},
        {"view": "tencent_overseas", "assets": ["600519.SH"]},
        {"view": "tencent_overseas", "assets": ["00700.HK", "00700.HK"]},
        {"view": "tencent_overseas", "assets": ["BRK-B.US", "BRK.B.US"]},
        {"view": "tencent_overseas", "assets": ["00700.HK"], "fields": ["price"]},
        {"view": "tencent_overseas", "assets": ["00700.HK"], "exchange": "SH"},
        {"view": "snapshot", "assets": [f"6000{i:02d}.SH" for i in range(1, 22)]},
    ):
        with pytest.raises(ValueError):
            business_query("get_stock_quote", {"request_id": "bad", **invalid_args})


# ---------------------------------------------------------------------------
# 3. Lake anchors: southbound & margin (mounted + partial + unmounted)
# ---------------------------------------------------------------------------


def test_lake_anchors_exposes_southbound_and_margin(tmp_path: Path, monkeypatch):
    _create_phase2_mock_lake(tmp_path)
    monkeypatch.setattr(market_brief.pit_lake, "select_root", lambda: tmp_path)

    app = FastAPI()
    app.include_router(market_routes.router)
    client = TestClient(app)

    resp = client.get("/api/research/market/lake-anchors")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert body["southbound"] == {
        "net_buy": 88.19,
        "date": "2026-12-11",
        "unit": "亿元",
    }
    assert body["margin"] == {
        "balance": 22255.02,
        "change": 28.48,
        "date": "2026-12-17",
        "unit": "亿元",
    }
    # Phase 1 fields remain intact
    assert body["prev_a_share_turnover"]["total_amount"] == 9000000000.0
    assert body["yields"]["cn_10y"]["value"] == 1.5211
    assert body["yields"]["us_10y"]["value"] == 5.03


def test_lake_anchors_missing_series_and_unmounted_fallback(tmp_path: Path, monkeypatch):
    # Mounted lake without southbound and with only 1 margin observation
    _create_phase2_mock_lake(
        tmp_path, include_southbound=False, margin_rows=[("2026-12-17", 22255.02)]
    )
    monkeypatch.setattr(market_brief.pit_lake, "select_root", lambda: tmp_path)
    partial = market_brief.read_lake_anchors()
    assert partial["available"] is True
    assert partial["southbound"] == {"net_buy": None, "date": None, "unit": None}
    assert partial["margin"] == {
        "balance": 22255.02,
        "change": None,
        "date": "2026-12-17",
        "unit": "亿元",
    }

    # Unmounted lake -> silent fallback (optional southbound/margin omitted, Phase 1 shape preserved)
    missing_dir = tmp_path / "does_not_exist"
    monkeypatch.setattr(market_brief.pit_lake, "select_root", lambda: missing_dir)
    empty = market_brief.read_lake_anchors()
    assert empty["available"] is False
    assert empty.get("southbound") is None
    assert empty.get("margin") is None


def test_market_brief_markdown_renders_phase2_anchors_and_sentiment():
    _, md = market_brief.build_market_brief_markdown(
        {
            "as_of": "2026-12-24",
            "breadth": {"up": 3100, "down": 1800, "total_amount": 1.6e12},
            "southbound": {"net_buy": 88.19, "date": "2026-12-11", "unit": "亿元"},
            "margin": {"balance": 22255.02, "change": 28.48, "date": "2026-12-17", "unit": "亿元"},
            "sentiment": {
                "limit_up_count": 62,
                "limit_down_count": 14,
                "broken_count": 23,
                "true_seal_rate_pct": 72.9,
                "prev_limit_up_avg_pct": 2.35,
                "max_consecutive_boards": 5,
            },
        }
    )
    assert "南向净买 +88.19亿元（截至 2026-12-11）" in md
    assert "两融余额 22255.02亿元（+28.48亿元，截至 2026-12-17）" in md
    assert "真封板率 72.9%" in md
    assert "昨涨停均涨 +2.35%" in md


# ---------------------------------------------------------------------------
# 4. External sources & DSH tool manifest alignment
# ---------------------------------------------------------------------------


def test_external_sources_and_dsh_manifest_register_phase2_endpoints():
    em_ids = {ep["id"] for ep in readable_endpoints("ext_eastmoney")}
    assert {
        "stock-limit-up-pool",
        "stock-broken-limit-pool",
        "stock-limit-down-pool",
        "stock-prev-limit-up-pool",
        "stock-billboard",
        "stock-daily-billboard",
    } <= em_ids

    tc_ids = {ep["id"] for ep in readable_endpoints("ext_tencent")}
    assert "overseas-stock-quote-batch" in tc_ids

    checked_in = json.loads(
        (_REPO_ROOT / "app/research_web/runtime/datahub-tools-schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert checked_in == dsh_tool_definitions()

    board_props = checked_in["tools"]["get_stock_board"]["parameters"]["properties"]
    assert set(board_props["dataset"]["enum"]) == {
        "limit_up_pool",
        "broken_limit_pool",
        "limit_down_pool",
        "prev_limit_up_pool",
        "billboard",
        "daily_billboard",
    }
    assert "page_size" in board_props

    quote_props = checked_in["tools"]["get_stock_quote"]["parameters"]["properties"]
    assert "tencent_overseas" in quote_props["view"]["enum"]
