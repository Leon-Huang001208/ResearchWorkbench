"""Business tools preserve fixed semantics and the existing account submission."""

import asyncio
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from mcp.server import MCPServer
from mcp.types import ListToolsResult

from app.research_web.datahub.contracts import stock_quote_query
from app.research_web.mcp_facade.domains import (
    DOMAINS,
    BusinessDomain,
    domain_of,
    domains,
    tools_in,
    validate_domains,
)
from app.research_web.mcp_facade.task_contracts import (
    TASKS,
    business_directory,
    business_query,
    domain_metadata,
)
from app.research_web.mcp_facade.tools import TASK_TOOL_ARGUMENTS, register_tools


class BusinessContractTests(unittest.TestCase):
    def test_market_filters_are_not_silently_dropped(self):
        def route(tool, **args):
            return business_query(tool, {"request_id": "filter", **args})[1]

        for asset in ("00700.HK", "AAPL.US", "600519.HK"):
            with (
                self.subTest(asset=asset),
                self.assertRaisesRegex(ValueError, "limit_up_pool_asset"),
            ):
                route("get_stock_board", dataset="limit_up_pool", date="2026-01-05", asset=asset)
            with self.subTest(asset=asset), self.assertRaisesRegex(ValueError, "invalid_asset"):
                route("search_announcements", view="zhiqiu", asset=asset)
        for field in ({"query": "并购"}, {"start_date": "2026-01-05"}, {"end_date": "2026-01-20"}):
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(ValueError, "disclosure_list_filter"),
            ):
                route("search_announcements", asset="600519.SH", **field)
        for field in (
            {"asset": "00700.HK"},
            {"asset": "AAPL.US"},
            {"end_date": "2026-01-20"},
            {"query": "调研"},
            {"report_id": "id"},
            {"source": "public", "asset": "AAPL.US"},
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                route("get_earnings_transcript", view="conf_calendar", **field)
        for asset in ("600519.SH", "600519"):
            query = route(
                "search_announcements", view="zhiqiu", asset=asset, start_date="2026-01-05"
            )
            self.assertEqual(query.parameters["asset"], asset)
            self.assertEqual(query.parameters["start_date"], "2026-01-05")
        self.assertEqual(route("search_announcements", query="并购").source, "zhiqiu_reports")
        calendar = route("get_earnings_transcript", view="conf_calendar", start_date="2026-01-05")
        self.assertEqual(calendar.parameters["start_date"], "2026-01-05")
        for asset in ("00700.HK", "AAPL.US"):
            self.assertEqual(
                route("get_earnings_transcript", asset=asset).source, "ext_earnings_transcripts"
            )

    def test_transcript_filters_follow_selected_source(self):
        def route(**args):
            return business_query("get_earnings_transcript", {"request_id": "meeting", **args})[1]

        filters = {"query": "cloud", "start_date": "2026-01-05", "end_date": "2026-01-20"}
        for source in ("auto", "public"):
            for asset in ("00700.HK", "AAPL.US"):
                query = route(source=source, asset=asset, limit=6)
                self.assertEqual(query.source, "ext_earnings_transcripts")
                self.assertEqual(query.parameters, {"asset": asset, "limit": 6})
                for key, value in filters.items():
                    with (
                        self.subTest(source=source, asset=asset, field=key),
                        self.assertRaisesRegex(ValueError, "public_transcript_filter_unsupported"),
                    ):
                        route(source=source, asset=asset, **{key: value})
        with self.assertRaisesRegex(ValueError, "public_transcript_filter_unsupported"):
            route(source="public", asset="AAPL.US", report_id="id")
        for source in ("zhiqiu", "auto"):
            query = route(source=source, **filters)
            self.assertEqual(query.source, "zhiqiu_transcript")
            self.assertLessEqual(filters.items(), query.parameters.items())
        detail = route(source="zhiqiu", view="meeting_detail", report_id="id")
        self.assertEqual(detail.parameters["report_id"], "id")

    def test_consensus_expect_requires_a_resolvable_stock_code(self):
        def consensus(**params):
            return business_query("get_stock_consensus", {"request_id": "c", **params})[1]

        for asset in ("00700.HK", "AAPL.US", "600519.HK", "600519.SZ", "600519.BJ"):
            with self.subTest(asset=asset), self.assertRaises(ValueError):
                consensus(asset=asset, query="600519")
        for text in ("AAPL.US", "00700.HK", "腾讯控股", "600519.HK", "000001.BJ"):
            with self.subTest(query=text), self.assertRaises(ValueError):
                consensus(query=text)
        for asset in ("600519.SH", "600519", "000001.SZ", "920001.BJ", "830001.BJ", "430001.BJ"):
            self.assertEqual(consensus(asset=asset).parameters["asset"], asset)
        self.assertEqual(consensus(query="600519.SH").source, "zhiqiu_reports")
        self.assertEqual(consensus(view="interaction", query="腾讯").source, "zhiqiu_wechat")

    def test_current_day_is_not_claimed_as_final_history(self):
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_kline",
                {
                    "request_id": "today-bar",
                    "asset": "600519.SH",
                    "start_date": today,
                    "end_date": today,
                },
            )

    def test_kline_fills_internal_identity(self):
        key, query = business_query(
            "get_stock_kline",
            {
                "request_id": "k1",
                "asset": "600519.SH",
                "start_date": "2026-01-01",
                "end_date": "2026-01-30",
            },
        )
        self.assertEqual(key, "k1")
        self.assertEqual(query.capability, "market_bars")
        self.assertEqual(query.source, "auto")
        self.assertEqual(query.parameters["asset_type"], "stock")
        self.assertEqual(query.parameters["adjustment"], "none")

    def test_caller_cannot_supply_a_source(self):
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_quote", {"request_id": "q", "assets": ["600519.SH"], "source": "wind"}
            )

    def test_wrong_market_identity_is_rejected(self):
        with self.assertRaises(ValueError):
            business_query("get_stock_quote", {"request_id": "q", "assets": ["600519.SZ"]})

    def test_duplicate_assets_are_rejected(self):
        with self.assertRaises(ValueError):
            business_query("get_stock_quote", {"request_id": "q", "assets": ["600519.SH"] * 2})

    def test_cashflow_requires_one_quarter(self):
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_financials",
                {"request_id": "f", "asset": "600519.SH", "dataset": "cash_flow", "periods": 4},
            )
        _, q = business_query(
            "get_stock_financials",
            {
                "request_id": "f",
                "asset": "600519.SH",
                "dataset": "cash_flow",
                "periods": ["2025-12-31"],
            },
        )
        self.assertEqual(q.parameters["statements"], ["cash_flow"])

    def test_income_period_limit_not_silently_truncated(self):
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_financials",
                {
                    "request_id": "f",
                    "asset": "600519.SH",
                    "dataset": "income_statement",
                    "periods": 9,
                },
            )

    def test_index_maps_to_native_single_index(self):
        _, q = business_query("get_index_quote", {"request_id": "i", "index": "000300.SH"})
        self.assertEqual(q.parameters, {"index": "000300.SH", "dataset": "quotes"})

    def test_default_quote_only_requests_price(self):
        _, q = business_query("get_stock_quote", {"request_id": "q", "assets": ["600519.SH"]})
        self.assertEqual(q.parameters["fields"], ["price"])

    def test_financial_news_defaults_and_bounds(self):
        key, q = business_query("get_financial_news", {"request_id": "news-1"})
        self.assertEqual(key, "news-1")
        self.assertEqual(q.capability, "search_news")
        self.assertEqual(q.source, "auto")
        self.assertEqual(q.parameters, {"limit": 30})
        _, q2 = business_query(
            "get_financial_news",
            {"request_id": "news-2", "limit": 10, "query": "茅台", "top_k": 5},
        )
        self.assertEqual(q2.parameters, {"limit": 10, "query": "茅台", "top_k": 5})
        for invalid in (
            {"request_id": "news-bad", "limit": 0},
            {"request_id": "news-bad", "limit": 101},
            {"request_id": "news-bad", "top_k": 101},
            {"request_id": "news-bad", "start_date": "2026-11-01"},
        ):
            with self.assertRaises(ValueError):
                business_query("get_financial_news", invalid)

    def test_economic_series_routes_us_fred_and_enforces_window(self):
        import json

        for series, expected_fred in (
            ("us_dff", "DFF"),
            ("us_dgs10", "DGS10"),
            ("us_cpi", "CPIAUCSL"),
            ("us_unrate", "UNRATE"),
        ):
            with self.subTest(series=series):
                key, q = business_query(
                    "get_economic_series",
                    {
                        "request_id": f"macro-{series}",
                        "series": series,
                        "start_date": "2024-01-02",
                        "end_date": "2024-01-08",
                    },
                )
                self.assertEqual(key, f"macro-{series}")
                self.assertEqual(q.capability, "external_data")
                self.assertEqual(q.source, "ext_fred")
                self.assertEqual(q.parameters["dataset"], "series")
                args = json.loads(q.parameters["arguments_json"])
                self.assertEqual(args["params"]["series"], expected_fred)
                self.assertEqual(args["query"], {"cosd": "2024-01-02", "coed": "2024-01-08"})
        with self.assertRaises(ValueError):
            business_query(
                "get_economic_series",
                {
                    "request_id": "macro-too-long",
                    "series": "us_dff",
                    "start_date": "2024-01-01",
                    "end_date": "2025-06-01",
                },
            )

    def test_search_markets_preserve_cn_default_and_validate_filters(self):
        base = {"request_id": "search", "query": "阿里巴巴"}
        _, cn = business_query("search_assets", base)
        self.assertEqual((cn.source, cn.parameters["market"]), ("auto", "CN"))
        for market, kind in (("ALL", "all"), ("HK", "index"), ("US", "stock")):
            args = {**base, "market": market, "asset_type": kind, "limit": 10}
            _, q = business_query("search_assets", args)
            self.assertEqual(q.source, "ext_gjresearch")
            self.assertEqual(q.parameters, {k: v for k, v in args.items() if k != "request_id"})
        for params in ({"market": "US", "query": "09988.HK"}, {"market": "HK", "board": "star"}):
            with self.assertRaises(ValueError):
                business_query("search_assets", {**base, **params})

    def test_overseas_history_auto_and_fixed_routes(self):
        base = {"request_id": "bars", "start_date": "20250102", "end_date": "20250110"}
        for symbol in ("BRK.B.US", "09988.HK"):
            for source in ("auto", "ext_gjresearch", "global_indices"):
                _, q = business_query(
                    "get_stock_kline", {**base, "asset": symbol, "price_source": source}
                )
                self.assertEqual((q.capability, q.source), ("market_bars", source))
                self.assertEqual(q.parameters["asset"], symbol)
                self.assertEqual(q.allow_fallback, source == "auto")
                self.assertIsNone(q.required_semantics)
        _, q = business_query(
            "get_stock_kline", {**base, "asset": "BABA.US", "price_source": "nasdaq"}
        )
        self.assertFalse(q.allow_fallback)
        self.assertEqual(json.loads(q.parameters["arguments_json"])["params"]["provider"], "nasdaq")
        for params in (
            {"price_source": "cboe"},
            {"adjustment": "qfq"},
            {"period": "1m"},
            {"windcode": "BABA.US"},
        ):
            with self.assertRaises(ValueError):
                business_query("get_stock_kline", {**base, "asset": "09988.HK", **params})

    def test_overseas_snapshot_profile_financials_and_calendar(self):
        base = {"request_id": "hk"}
        _, quote = business_query(
            "get_stock_quote", {**base, "assets": ["700.HK"], "refresh": True}
        )
        self.assertEqual(quote.parameters["assets"], ["00700.HK"])
        self.assertTrue(quote.refresh)
        for assets in (["700.HK", "00700.HK"], ["09988.HK", "BABA.US"]):
            with self.assertRaises(ValueError):
                business_query("get_stock_quote", {**base, "assets": assets})
        _, profile = business_query("get_stock_profile", {**base, "windcode": "BABA.US"})
        self.assertEqual(
            (profile.capability, profile.source), ("company_profile", "ext_gjresearch")
        )
        for market in ("HK", "US"):
            _, calendar = business_query(
                "get_trading_calendar",
                {**base, "market": market, "start_date": "20250101", "end_date": "20250107"},
            )
            self.assertEqual(
                (calendar.source, calendar.parameters["market"]), ("ext_gjresearch", market)
            )
        _, fin = business_query(
            "get_stock_financials",
            {**base, "asset": "700.HK", "dataset": "indicators", "period": "quarter", "periods": 3},
        )
        self.assertEqual(
            fin.parameters,
            {"asset": "00700.HK", "statements": ["ratios"], "period": "quarter", "periods": 3},
        )

    def test_overseas_index_contracts_and_constituent_pagination(self):
        base = {"request_id": "idx"}
        for symbol in ("TEST.HI", "TEST.GI"):
            for tool in ("get_index_quote", "get_index_profile", "get_index_kline"):
                dates = (
                    {"start_date": "20250102", "end_date": "20250107"}
                    if tool == "get_index_kline"
                    else {}
                )
                _, q = business_query(tool, {**base, "index": symbol, **dates})
                self.assertEqual(q.source, "ext_gjresearch")
                self.assertEqual(q.parameters.get("index", q.parameters.get("asset")), symbol)
        args = {"index": "HSI", "view": "changes", "page": 2, "page_size": 25, "as_of": "20250102"}
        _, q = business_query("get_index_constituents", {**base, **args})
        self.assertEqual(domain_of("get_index_constituents"), "index_data")
        self.assertEqual((q.capability, q.source), ("external_data", "ext_gjresearch"))
        self.assertEqual(q.parameters["dataset"], "index_constituents")
        self.assertEqual(
            json.loads(q.parameters["arguments_json"]), {**args, "as_of": "2025-01-02"}
        )
        self.assertIsNone(q.as_of)
        for params in (
            {"index": "AAPL.US"},
            {"page": 0},
            {"page_size": 501},
            {"as_of": "20250230"},
        ):
            with self.assertRaises(ValueError):
                business_query("get_index_constituents", {**base, **args, **params})
        with self.assertRaisesRegex(ValueError, "board_id_required"):
            business_query("get_index_profile", {**base, "index": "HSI", "dataset": "members"})

    def test_openbb_us_stock_kline_and_financials_routing(self):
        import json

        key, q = business_query(
            "get_stock_kline",
            {
                "request_id": "us-kline-1",
                "price_source": "cboe",
                "asset": "AAPL.US",
                "start_date": "2025-01-02",
                "end_date": "2025-01-10",
            },
        )
        self.assertEqual(key, "us-kline-1")
        self.assertEqual(q.capability, "external_data")
        self.assertEqual(q.source, "openbb")
        self.assertEqual(q.parameters["dataset"], "equity_daily")
        args = json.loads(q.parameters["arguments_json"])
        self.assertEqual(args["params"], {"symbol": "AAPL", "provider": "cboe"})
        self.assertEqual(args["query"], {"start_date": "2025-01-02", "end_date": "2025-01-10"})

        for dataset, expected_openbb in (
            ("income_statement", "equity_income"),
            ("balance_sheet", "equity_balance"),
            ("cash_flow", "equity_cash"),
            ("ratios", "equity_ratios"),
        ):
            with self.subTest(dataset=dataset):
                _, fq = business_query(
                    "get_stock_financials",
                    {
                        "request_id": f"us-fin-{dataset}",
                        "asset": "AAPL.US",
                        "dataset": dataset,
                        "periods": 2,
                        "period": "quarter",
                    },
                )
                self.assertEqual(fq.capability, "external_data")
                self.assertEqual(fq.source, "openbb")
                self.assertEqual(fq.parameters["dataset"], expected_openbb)
                fargs = json.loads(fq.parameters["arguments_json"])
                self.assertEqual(
                    fargs["params"],
                    {"symbol": "AAPL", "provider": "nasdaq", "period": "quarter", "limit": 2},
                )

        with self.assertRaises(ValueError):
            business_query(
                "get_stock_financials",
                {"request_id": "us-bad", "asset": "AAPL.US", "dataset": "summary"},
            )
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_financials",
                {"request_id": "cn-bad", "asset": "600519.SH", "dataset": "balance_sheet"},
            )

    def test_index_kline_and_official_macro_series_routing(self):
        import json

        key, q = business_query(
            "get_index_kline",
            {
                "request_id": "idx-kline-1",
                "index": "000300.SH",
                "start_date": "2026-01-01",
                "end_date": "2026-01-31",
            },
        )
        self.assertEqual(key, "idx-kline-1")
        self.assertEqual(q.capability, "market_bars")
        self.assertEqual(q.source, "auto")
        self.assertEqual(q.parameters["asset"], "000300.SH")
        self.assertEqual(q.parameters["asset_type"], "index")
        self.assertEqual(q.parameters["frequency"], "daily")
        self.assertEqual(q.parameters["adjustment"], "none")

        for series, expected_source, expected_dataset in (
            ("us_sofr", "ext_nyfed", "rates"),
            ("us_tga", "ext_treasury", "cash"),
            ("world_cpi", "ext_worldbank", "inflation"),
        ):
            with self.subTest(series=series):
                _, mq = business_query(
                    "get_economic_series",
                    {
                        "request_id": f"macro-{series}",
                        "series": series,
                        "start_date": "2024-03-01",
                        "end_date": "2024-03-10",
                    },
                )
                self.assertEqual(mq.capability, "external_data")
                self.assertEqual(mq.source, expected_source)
                self.assertEqual(mq.parameters["dataset"], expected_dataset)
                self.assertIsInstance(json.loads(mq.parameters["arguments_json"]), dict)

        with self.assertRaises(ValueError):
            business_query(
                "get_economic_series",
                {
                    "request_id": "sofr-too-long",
                    "series": "us_sofr",
                    "start_date": "2024-01-01",
                    "end_date": "2025-06-01",
                },
            )

    def test_reversed_dates_are_rejected(self):
        with self.assertRaises(ValueError):
            business_query(
                "get_trading_calendar",
                {"request_id": "c", "start_date": "2026-02-01", "end_date": "2026-01-01"},
            )

    def test_unverified_adjustment_is_not_claimed(self):
        for adj in ("qfq", "hfq"):
            _, query = business_query(
                "get_stock_kline",
                {
                    "request_id": f"k-{adj}",
                    "asset": "600519.SH",
                    "start_date": "2026-01-01",
                    "end_date": "2026-01-30",
                    "adjustment": adj,
                },
            )
            self.assertEqual(query.parameters["adjustment"], adj)
            self.assertIsNone(query.required_semantics)
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_kline",
                {
                    "request_id": "k-bad",
                    "asset": "600519.SH",
                    "start_date": "2026-01-01",
                    "end_date": "2026-01-30",
                    "adjustment": "split_only",
                },
            )

    def test_sdk_registers_business_tool_schemas(self):
        async def task_query(*args):
            return {}

        server = MCPServer("test")
        register_tools(server, None, None, SimpleNamespace(task_query=task_query))
        self.assertEqual(set(TASK_TOOL_ARGUMENTS), set(TASKS))
        self.assertTrue(all("request_id" in args for args in TASK_TOOL_ARGUMENTS.values()))
        self.assertEqual(
            {domain_of(name) for name in TASKS},
            {
                "stock_data",
                "fund_data",
                "index_data",
                "bond_data",
                "financial_docs",
                "economic_data",
                "analytics_data",
                "derivatives_data",
                "industry_alt_data",
                "quant_factor_data",
            },
        )
        tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
        for name in TASKS:
            self.assertEqual(tools[name].meta, domain_metadata(name))
        self.assertTrue(tools["search_assets"].description.startswith("[shared]"))
        self.assertTrue(tools["get_trading_calendar"].description.startswith("[shared]"))

    def test_scope_filter_keeps_domain_groups_and_unchanged_tool_metadata(self):
        from app.research_web.mcp_facade.server import tools_only

        async def task_query(*args):
            return {}

        server = MCPServer("test")
        register_tools(server, None, None, SimpleNamespace(task_query=task_query))
        listed = ListToolsResult(
            tools=[tool for tool in asyncio.run(server.list_tools()) if tool.name in TASKS]
        )
        token = SimpleNamespace(scopes=["rwb.read", "rwb.data.query", "rwb.data.configured"])

        async def call_next(_ctx):
            return listed

        with patch("app.research_web.mcp_facade.server.get_access_token", return_value=token):
            narrowed = asyncio.run(tools_only(SimpleNamespace(method="tools/list"), call_next))
        self.assertEqual(
            [tool.name for tool in narrowed.tools],
            list(TASKS),
        )
        self.assertEqual(
            [item["id"] for item in narrowed.meta["rwb.business_domains"]],
            [
                "stock_data",
                "fund_data",
                "index_data",
                "bond_data",
                "financial_docs",
                "economic_data",
                "analytics_data",
                "derivatives_data",
                "industry_alt_data",
                "quant_factor_data",
            ],
        )
        self.assertEqual(
            narrowed.meta["rwb.business_directory_format"], "rwb.business_directory.v1"
        )
        grouped = [
            tool["name"] for item in narrowed.meta["rwb.business_domains"] for tool in item["tools"]
        ]
        self.assertEqual(sorted(grouped), sorted(TASKS))
        registered = {tool.name: tool for tool in asyncio.run(server.list_tools())}
        for item in narrowed.meta["rwb.business_domains"]:
            for entry in item["tools"]:
                tool = registered[entry["name"]]
                self.assertEqual(entry["description"], tool.description)
                self.assertEqual(entry["input_schema"], tool.input_schema)
        for tool in narrowed.tools:
            self.assertEqual(tool.meta, domain_metadata(tool.name))
            self.assertEqual(tool.input_schema["additionalProperties"], False)
            self.assertEqual(
                set(tool.input_schema["properties"]), set(TASK_TOOL_ARGUMENTS[tool.name])
            )


class BusinessDomainTests(unittest.TestCase):
    def test_domains_have_stable_order_and_expected_status(self):
        self.assertEqual(
            [item.id for item in domains()],
            [
                "stock_data",
                "fund_data",
                "index_data",
                "bond_data",
                "financial_docs",
                "economic_data",
                "analytics_data",
                "derivatives_data",
                "industry_alt_data",
                "quant_factor_data",
            ],
        )
        self.assertEqual(len(domains()), 10)
        by_id = {item.id: item for item in domains()}
        expected_statuses = {
            "stock_data": "available",
            "fund_data": "available",
            "index_data": "available",
            "bond_data": "available",
            "financial_docs": "available",
            "economic_data": "available",
            "analytics_data": "credential_required",
            "derivatives_data": "available",
            "industry_alt_data": "available",
            "quant_factor_data": "credential_required",
        }
        for domain_id, expected_status in expected_statuses.items():
            self.assertEqual(by_id[domain_id].status, expected_status)
        self.assertEqual(
            by_id["bond_data"].tools,
            (
                "get_bond_market_data",
                "get_bond_basicinfo",
                "get_bond_issuer_financials",
            ),
        )
        self.assertEqual(
            by_id["analytics_data"].tools,
            ("get_database_schema", "query_database_table", "query_external_dataset"),
        )
        self.assertEqual(
            by_id["financial_docs"].tools,
            (
                "search_announcements",
                "get_financial_news",
                "get_intel_feed",
                "search_research_reports",
                "read_research_report",
                "get_earnings_transcript",
                "search_wechat_articles",
            ),
        )
        self.assertEqual(
            by_id["economic_data"].tools,
            ("get_economic_series", "get_economic_calendar", "get_macro_allocation_signals"),
        )

    def test_each_registered_tool_belongs_to_exactly_one_domain(self):
        owners = {tool: item.id for item in domains() for tool in item.tools}
        self.assertEqual(set(owners), set(TASKS))
        self.assertEqual(len(owners), sum(len(item.tools) for item in domains()))
        self.assertEqual(owners["get_stock_kline"], "stock_data")
        self.assertEqual(owners["get_fund_detail"], "fund_data")
        self.assertEqual(owners["get_index_quote"], "index_data")
        self.assertEqual(owners["get_index_kline"], "index_data")
        self.assertEqual(owners["get_financial_news"], "financial_docs")
        self.assertEqual(owners["get_economic_series"], "economic_data")
        self.assertEqual(owners["search_assets"], "stock_data")
        self.assertEqual(owners["get_trading_calendar"], "stock_data")
        for name in TASKS:
            self.assertEqual(domain_metadata(name)["rwb.business"]["domain"], owners[name])

    def test_all_domains_are_active_and_non_empty(self):
        from app.research_web.datahub.domains import domain_availability

        self.assertEqual(len(TASKS), 48)
        for item in domains():
            expected_status = (
                "credential_required"
                if item.id in {"analytics_data", "quant_factor_data"}
                else "available"
            )
            self.assertEqual(item.status, expected_status)
            self.assertEqual(domain_availability(item.id), item.status)
            self.assertTrue(len(item.tools) > 0)
            self.assertEqual(tools_in(item.id), item.tools)

    def test_directory_groups_every_task_once_in_domain_order(self):
        directory = business_directory()
        self.assertEqual(directory["format"], "rwb.business_directory.v1")
        self.assertEqual(
            [item["id"] for item in directory["domains"]], [item.id for item in DOMAINS]
        )
        groups = {
            item["id"]: {tool["name"] for tool in item["tools"]} for item in directory["domains"]
        }
        listed = [tool["name"] for item in directory["domains"] for tool in item["tools"]]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(set(listed), set(TASKS))
        for item in DOMAINS:
            self.assertEqual(groups[item.id], set(item.tools))
            for tool in item.tools:
                metadata = next(row for row in directory["domains"] if row["id"] == item.id)[
                    "tools"
                ]
                entry = next(row for row in metadata if row["name"] == tool)
                self.assertEqual(entry["capability"], TASKS[tool].capability)
                self.assertEqual(entry["description"], TASKS[tool].description)
                self.assertEqual(
                    entry["input_schema"],
                    TASKS[tool].schema.model_json_schema() | {"additionalProperties": False},
                )

    def test_directory_rejects_unknown_or_duplicate_tool_names(self):
        with self.assertRaisesRegex(ValueError, "unknown_business_tool"):
            business_directory(("get_stock_kline", "get_missing_tool"))
        with self.assertRaisesRegex(ValueError, "duplicate_business_tool"):
            business_directory(("get_stock_kline", "get_stock_kline"))

    def test_domain_catalog_with_an_unregistered_tool_fails(self):
        invalid = (
            BusinessDomain(
                id="stock_data",
                name="股票数据",
                description="测试域清单中的不存在工具。",
                tools=("get_stock_kline", "get_missing_tool"),
                status="available",
            ),
            *(item for item in DOMAINS if item.id != "stock_data"),
        )
        with self.assertRaisesRegex(ValueError, "unknown_domain_tools:get_missing_tool"):
            validate_domains(tuple(TASKS), invalid)

    def test_orphan_or_duplicate_ownership_fails_validation(self):
        orphan = (
            BusinessDomain(
                id="stock_data",
                name="股票数据",
                description="测试域清单遗漏已注册工具。",
                tools=("get_stock_kline",),
                status="available",
            ),
            *(item for item in DOMAINS if item.id != "stock_data"),
        )
        with self.assertRaisesRegex(ValueError, "unowned_business_tools"):
            validate_domains(tuple(TASKS), orphan)
        duplicated = (
            *DOMAINS,
            BusinessDomain(
                id="duplicate_data",
                name="重复域",
                description="测试跨域重复归属。",
                tools=("get_stock_kline",),
                status="available",
            ),
        )
        with self.assertRaisesRegex(ValueError, "duplicate_tool_ownership"):
            validate_domains(tuple(TASKS), duplicated)


class ProviderContractTests(unittest.TestCase):
    def test_each_macro_alias_passes_the_existing_provider_contract(self):
        from app.research_web.datahub.providers_akshare import validate_supported_query

        for public in ["cn_cpi", "cn_gdp", "cn_pmi", "cn_m2"]:
            with self.subTest(series=public):
                _, q = business_query(
                    "get_economic_series",
                    {
                        "request_id": "macro",
                        "series": public,
                        "start_date": "2025-01-01",
                        "end_date": "2025-12-31",
                    },
                )
                validate_supported_query(q)
                self.assertEqual(q.parameters["series"], public[3:])
        with self.assertRaises(ValueError):
            business_query("get_economic_series", {"request_id": "macro", "series": "cn_cpi"})

    def test_financial_quarters_match_the_existing_baostock_contract(self):
        from app.research_web.datahub.providers_baostock import validate_supported_query

        for dataset in ["profitability", "cash_flow"]:
            _, q = business_query(
                "get_stock_financials",
                {
                    "request_id": "financial",
                    "asset": "600519.SH",
                    "dataset": dataset,
                    "periods": ["2025-12-31"],
                },
            )
            validate_supported_query(q)

    def test_activity_tools_require_a_window(self):
        base = {"request_id": "activity", "asset": "002242.SZ"}
        for ds in ["fund_flow", "margin_trading"]:
            with self.subTest(dataset=ds), self.assertRaises(ValueError):
                business_query("get_stock_flow_margin", {**base, "dataset": ds})

    def test_shareholder_count_cannot_be_replaced_by_top_ten_holdings(self):
        base = {"request_id": "holders", "asset": "002242.SZ"}
        _, count = business_query("get_stock_holders_events", {**base, "dataset": "latest_count"})
        _, top10 = business_query(
            "get_stock_holders_events", {**base, "dataset": "latest_top10_summary"}
        )
        self.assertEqual((count.source, count.parameters["dataset"]), ("wind", "holder_data"))
        self.assertEqual((top10.source, top10.parameters["dataset"]), ("tinysoft", "holder_data"))

    def test_stock_view_parameters_follow_selected_dataset(self):
        stock = {"asset": "600519.SH"}
        cases = [
            ("get_stock_kline", stock),
            (
                "get_stock_kline",
                {**stock, "start_date": "2025-01-01", "end_date": "2025-01-03", "adjustment": None},
            ),
            ("get_stock_quote", {"assets": [stock["asset"]], "fields": None}),
            ("get_stock_financials", {**stock, "dataset": "summary", "period": None}),
            (
                "get_stock_financials",
                {**stock, "dataset": "financial_highlights", "periods": ["2024-12-31"]},
            ),
            ("get_stock_kline", {**stock, "view": "sina_recent", "start_date": "2025-01-01"}),
            ("get_stock_kline", {**stock, "view": "tencent_qfq_recent", "count": 5}),
            (
                "get_stock_quote",
                {"assets": [stock["asset"]], "view": "sina_source", "fields": ["price"]},
            ),
            ("get_stock_quote", {"assets": [stock["asset"], "002242.SZ"], "view": "sina_source"}),
            (
                "get_stock_financials",
                {**stock, "dataset": "financial_highlights", "period": "annual"},
            ),
            ("get_stock_financials", {**stock, "dataset": "summary", "page": 1}),
            ("get_stock_holders_events", {**stock, "dataset": "latest_count", "page": 1}),
        ]
        for name, args in cases:
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                business_query(name, {"request_id": "invalid-view", **args})

    def test_a_share_tools_route_to_fixed_datasets_and_reject_unrelated_options(self):
        stock = {"asset": "002242.SZ"}
        cases = [
            (
                "get_stock_quote",
                {"view": "sina_market_page"},
                "ext_sina",
                "cn-stock-market-page",
                {"page": 1},
            ),
            (
                "get_stock_kline",
                {"view": "sina_recent", **stock},
                "ext_sina",
                "cn-stock-daily-sample",
                {"symbol": "sz002242", "count": 20},
            ),
            (
                "get_stock_kline",
                {"view": "tencent_qfq_recent", **stock},
                "ext_tencent",
                "cn-stock-qfq-daily",
                {"symbol": "sz002242"},
            ),
            (
                "get_stock_quote",
                {"view": "sina_source", "assets": [stock["asset"]]},
                "ext_sina",
                "cn-stock-quote",
                {"symbol": "sz002242"},
            ),
            (
                "get_stock_board",
                {"dataset": "limit_up_pool", "date": "2026-11-30"},
                "ext_eastmoney",
                "stock-limit-up-pool",
                {"date": "20261130"},
            ),
            *[
                (
                    "get_stock_profile",
                    {"dataset": dataset, **stock},
                    "ext_eastmoney",
                    f"stock-company-{dataset}",
                    {"symbol": "SZ002242"},
                )
                for dataset in ("profile", "operations")
            ],
            (
                "get_stock_financials",
                {"dataset": "financial_highlights", **stock},
                "ext_eastmoney",
                "stock-financial-highlights",
                {"code": "002242", "page": 1},
            ),
            (
                "get_stock_holders_events",
                {"dataset": "historical_top10_free_float", "page": 2, **stock},
                "ext_eastmoney",
                "stock-free-float-holders",
                {"code": "002242", "page": 2},
            ),
            (
                "get_stock_board",
                {"dataset": "billboard", "page": 2, **stock},
                "ext_eastmoney",
                "stock-billboard",
                {"code": "002242", "page": 2},
            ),
            ("get_industry_classification", {}, "ext_sina", "cn-stock-industry-raw", {}),
            (
                "search_announcements",
                {"view": "disclosure_list", **stock},
                "ext_eastmoney",
                "stock-announcement-list",
                {"code": "002242", "page": 1},
            ),
            (
                "search_announcements",
                {"view": "disclosure_body", "article_id": "AN202611251832034504"},
                "ext_eastmoney",
                "stock-announcement-body",
                {"article_id": "AN202611251832034504"},
            ),
        ]
        for name, args, source, dataset, params in cases:
            request_id, query = business_query(name, {"request_id": "a-share", **args})
            self.assertEqual(request_id, "a-share")
            self.assertEqual((query.capability, query.source), ("external_data", source))
            self.assertEqual(query.parameters["dataset"], dataset)
            self.assertEqual(json.loads(query.parameters["arguments_json"]), {"params": params})
            self.assertFalse(query.allow_fallback)
        for name, args in [
            ("get_stock_board", {"dataset": "limit_up_pool", "date": "20261130"}),
            ("get_stock_kline", {"view": "sina_recent"}),
            ("get_stock_profile", {"dataset": "profile", "page": 2, **stock}),
            ("get_industry_classification", {"source": "ext_eastmoney"}),
            (
                "search_announcements",
                {"view": "disclosure_body"},
            ),
        ]:
            with self.assertRaises(ValueError):
                business_query(name, {"request_id": "a-share", **args})

    def test_holder_count_history_routes_to_fixed_eastmoney_report(self):
        base = {"request_id": "history", "asset": "002242.SZ", "dataset": "count_history"}
        for args, page in [(base, 1), ({**base, "page": 2}, 2)]:
            _, query = business_query("get_stock_holders_events", args)
            self.assertEqual((query.capability, query.source), ("external_data", "ext_eastmoney"))
            self.assertFalse(query.allow_fallback)
            self.assertEqual(query.parameters["dataset"], "stock-holder-count-history")
            self.assertEqual(
                json.loads(query.parameters["arguments_json"]),
                {"params": {"code": "002242", "page": page}},
            )
        for invalid in (
            {**base, "start_date": "2026-09-01"},
            {**base, "asset": "920001.BJ"},
            {**base, "dataset": "latest_count", "page": 2},
        ):
            with self.assertRaises(ValueError):
                business_query("get_stock_holders_events", invalid)

    def test_index_does_not_advertise_unsupported_historical_dates_or_stocks(self):
        for args in [{"index": "000300.SH", "date": "2025-12-31"}, {"index": "600519.SH"}]:
            with self.assertRaises(ValueError):
                business_query("get_index_quote", {"request_id": "index", **args})

    def test_search_does_not_return_stocks_for_a_fund_request(self):
        with self.assertRaises(ValueError):
            business_query(
                "search_assets", {"request_id": "search", "query": "000001", "asset_type": "fund"}
            )

    def resolve_quote(self, fields, assets=None, tinysoft=False):
        from app.research_web.datahub.broker import resolve

        _, q = business_query(
            "get_stock_quote",
            {"request_id": "quote", "assets": assets or ["600519.SH"], "fields": fields},
        )
        with patch(
            "app.research_web.datahub.catalog._dependency_status", return_value=(True, None)
        ):
            return resolve(
                q,
                environ={},
                connection_statuses={
                    "wind": {"configured": True, "preferred_adapter": "excel"},
                    "tinysoft": {"configured": tinysoft, "secret_configured": tinysoft},
                },
            )

    def test_wind_quote_translates_public_price_to_native_close(self):
        r = self.resolve_quote(["price"])
        self.assertEqual(r.provider_id, "wind")
        self.assertEqual(r.query.parameters["fields"], ["close"])
        from app.research_web.datahub.providers_wind import _requested_output_fields

        self.assertIn("price", _requested_output_fields(r.query))

    def test_amount_does_not_use_wind_turnover_rate(self):
        r = self.resolve_quote(["turnover"])
        self.assertEqual(r.provider_id, "akshare")

    def test_batch_quotes_skip_the_single_asset_tinysoft_binding(self):
        r = self.resolve_quote(["price"], ["600519.SH", "000001.SZ"], tinysoft=True)
        self.assertEqual(r.provider_id, "wind")

    def test_calendar_parameters_match_the_existing_provider(self):
        from app.research_web.datahub.providers_akshare import validate_supported_query

        _, q = business_query(
            "get_trading_calendar",
            {"request_id": "calendar", "start_date": "2025-01-01", "end_date": "2025-12-31"},
        )
        validate_supported_query(q)

    def test_fund_dataset_translates_through_the_existing_broker(self):
        from app.research_web.datahub.broker import resolve

        _, q = business_query(
            "get_fund_detail", {"request_id": "fund", "code": "000001", "dataset": "nav"}
        )
        r = resolve(q, environ={})
        self.assertEqual(r.query.source, "eastmoney_fund")
        self.assertEqual(r.query.parameters["dataset"], "nav")


class StockQuoteContractTests(unittest.TestCase):
    """The snapshot tool must share one contract with the asset page."""

    def test_beijing_stock_quote_profile_and_daily_history(self):
        from app.research_web.datahub.providers_akshare import (
            _normalize_assets,
            validate_supported_query,
        )
        from app.research_web.datahub.providers_external import stock_source_request

        asset = "920185.BJ"
        args = {"request_id": "bj"}
        _, quote = business_query("get_stock_quote", {**args, "assets": [asset]})
        self.assertEqual(quote.parameters["assets"], [asset])
        self.assertEqual(quote.parameters["asset_type"], "stock")
        validate_supported_query(quote)
        row = _normalize_assets([{"代码": "920185", "名称": "贝特瑞"}], quote)[0]
        self.assertEqual((row["asset_id"], row["asset_type"]), (asset, "stock"))
        _, profile = business_query("get_stock_profile", {**args, "asset": asset})
        params = json.loads(profile.parameters["arguments_json"])
        self.assertEqual(profile.source, "ext_eastmoney")
        self.assertEqual(params, {"params": {"symbol": "BJ920185"}})
        stock_source_request(params, profile)
        _, daily = business_query(
            "get_stock_kline",
            {**args, "asset": asset, "start_date": "2025-12-01", "end_date": "2025-12-02"},
        )
        self.assertEqual(daily.parameters["asset"], asset)
        self.assertEqual(daily.parameters["asset_type"], "stock")
        validate_supported_query(daily)

    def test_beijing_stock_contract_rejects_mismatch_and_index(self):
        for asset in ("920185", "920185.SH", "920185.SZ", "600000.BJ", "899050.BJ", "92018X.BJ"):
            with self.subTest(asset=asset), self.assertRaises(ValueError):
                stock_quote_query([asset])
            with self.assertRaises(ValueError):
                business_query("get_stock_profile", {"request_id": "bj", "asset": asset})
            with self.assertRaises(ValueError):
                business_query(
                    "get_stock_kline",
                    {
                        "request_id": "bj",
                        "asset": asset,
                        "start_date": "2025-12-01",
                        "end_date": "2025-12-02",
                    },
                )
        for foreign in ("00700.HK", "AAPL.US"):
            with self.assertRaises(ValueError):
                stock_quote_query(["920185.BJ", foreign])

    def test_quote_contract_fixes_capability_and_identity(self):
        q = stock_quote_query(["600519.SH", "000001.SZ"], ["price", "change_pct"])
        self.assertEqual(q.capability, "market_snapshot")
        self.assertEqual(q.parameters["asset_type"], "stock")
        self.assertEqual(q.parameters["assets"], ["600519.SH", "000001.SZ"])
        self.assertEqual(q.parameters["fields"], ["price", "change_pct"])

    def test_quote_contract_defaults_to_price_only(self):
        q = stock_quote_query(["600519.SH"])
        self.assertEqual(q.parameters["fields"], ["price"])

    def test_quote_contract_rejects_bad_input(self):
        for assets, fields in (
            ([], None),
            (["600519.SH"] * 2, None),
            (["600519"], None),
            (["600519.SH"], []),
            (["600519.SH"], ["close"]),
            (["600519.SH"], ["price", "price"]),
        ):
            with self.subTest(assets=assets, fields=fields), self.assertRaises(ValueError):
                stock_quote_query(assets, fields)

    def test_quote_contract_caps_asset_count(self):
        with self.assertRaises(ValueError):
            stock_quote_query(["600519.SH"] * 21)
        q = stock_quote_query([f"{code:06d}.SH" for code in range(600000, 600000 + 20)])
        self.assertEqual(len(q.parameters["assets"]), 20)

    def test_mcp_tool_uses_the_shared_quote_contract(self):
        request_id, q = business_query(
            "get_stock_quote",
            {"request_id": "quote", "assets": ["600519.SH"], "fields": ["price", "pb"]},
        )
        expected = stock_quote_query(["600519.SH"], ["price", "pb"])
        self.assertEqual(request_id, "quote")
        self.assertEqual(q.capability, expected.capability)
        self.assertEqual(q.parameters, expected.parameters)

    def test_mcp_tool_still_rejects_bad_assets(self):
        with self.assertRaises(ValueError):
            business_query("get_stock_quote", {"request_id": "q", "assets": ["600519"]})


class AkshareSnapshotDerivedFieldTests(unittest.TestCase):
    """The snapshot path must fill derivable fields instead of returning null."""

    def test_change_pct_and_market_cap_are_derived_from_daily_bars(self):
        from datetime import date

        import pandas as pd

        from app.research_web.datahub import providers_akshare

        frame = pd.DataFrame(
            [
                {
                    "date": date(2026, 11, 25),
                    "close": 1475.0,
                    "volume": 1.0,
                    "amount": 2.0,
                    "outstanding_share": 1_000.0,
                },
                {
                    "date": date(2026, 11, 26),
                    "close": 1469.0,
                    "volume": 3.0,
                    "amount": 4.0,
                    "outstanding_share": 1_000.0,
                },
            ]
        )
        query = stock_quote_query(["600519.SH"], ["price", "change_pct"])

        with patch("akshare.stock_zh_a_daily", create=True, return_value=frame):
            rows, _ = providers_akshare._invoke_sdk(query)

        self.assertEqual(len(rows), 1)
        row = rows.iloc[0].to_dict()
        self.assertEqual(row["涨跌幅"], -0.4068)
        self.assertEqual(row["总市值"], 1_469_000.0)
        self.assertEqual(row["最新价"], 1469.0)

    def test_missing_prior_close_does_not_invent_a_change(self):
        from datetime import date

        import pandas as pd

        from app.research_web.datahub import providers_akshare

        frame = pd.DataFrame(
            [
                {
                    "date": date(2026, 11, 26),
                    "close": 1469.0,
                    "volume": 3.0,
                    "amount": 4.0,
                    "outstanding_share": None,
                }
            ]
        )
        query = stock_quote_query(["600519.SH"], ["price"])

        with patch("akshare.stock_zh_a_daily", create=True, return_value=frame):
            rows, _ = providers_akshare._invoke_sdk(query)

        row = rows.iloc[0].to_dict()
        self.assertIsNone(row["涨跌幅"])
        self.assertIsNone(row["总市值"])


class WindSevenDomainExpansionTests(unittest.TestCase):
    """Strict Wind 7-domain contracts, canonical params, and new tool routing."""

    def test_wind_canonical_params_and_intraday_routing(self):
        _, kline = business_query(
            "get_stock_kline",
            {
                "request_id": "wind-kline-1",
                "windcode": "600519.SH",
                "begin_date": "20260101",
                "end_date": "20260110",
                "period": "11",
                "aftime": "0",
            },
        )
        self.assertEqual(kline.capability, "market_bars")
        self.assertEqual(kline.parameters["asset"], "600519.SH")
        self.assertEqual(kline.parameters["start_date"], "2026-01-01")
        self.assertEqual(kline.parameters["end_date"], "2026-01-10")
        self.assertEqual(kline.parameters["frequency"], "weekly")
        self.assertEqual(kline.parameters["aftime"], "0")

        _, intraday = business_query(
            "get_stock_quote",
            {
                "request_id": "wind-intraday-1",
                "windcode": "600519.SH",
                "begin": "2026-01-05 09:30:00",
                "end": "2026-01-05 15:00:00",
            },
        )
        self.assertEqual(intraday.capability, "market_intraday")
        self.assertEqual(intraday.parameters["asset"], "600519.SH")

        _, pool = business_query(
            "get_stock_quote",
            {"request_id": "pool-1", "exchange": "SH", "board": "main", "page": 2},
        )
        self.assertEqual((pool.capability, pool.source), ("market_snapshot", "eastmoney_market"))
        self.assertEqual(pool.parameters["exchange"], "SH")

        with self.assertRaises(ValueError):
            business_query(
                "get_stock_kline",
                {
                    "request_id": "multi-bad",
                    "windcode": "600519.SH,000001.SZ",
                    "begin_date": "2026-01-01",
                    "end_date": "2026-01-05",
                },
            )

    def test_index_sets_boards_flows_and_global_indices(self):
        _, g_quote = business_query(
            "get_index_quote", {"request_id": "g-q", "index_set": "global-v1"}
        )
        self.assertEqual((g_quote.capability, g_quote.source), ("index_data", "global_indices"))
        self.assertEqual(g_quote.parameters["index_set"], "global-v1")

        _, core_quote = business_query(
            "get_index_quote", {"request_id": "c-q", "index_set": "core-v1"}
        )
        self.assertEqual(
            (core_quote.capability, core_quote.source), ("index_data", "eastmoney_market")
        )

        _, g_kline = business_query(
            "get_index_kline",
            {
                "request_id": "g-k",
                "index": "SP500",
                "begin_date": "20260101",
                "end_date": "20260131",
            },
        )
        self.assertEqual((g_kline.capability, g_kline.source), ("market_bars", "global_indices"))

        _, members = business_query(
            "get_index_profile", {"request_id": "m-1", "board_id": "BK0475", "kind": "industry"}
        )
        self.assertEqual((members.capability, members.source), ("index_data", "eastmoney_market"))
        self.assertEqual(members.parameters["dataset"], "members")

        _, flows = business_query(
            "get_index_profile",
            {"request_id": "f-1", "dataset": "flows", "kind": "concept", "period": "5d"},
        )
        self.assertEqual((flows.capability, flows.source), ("index_data", "eastmoney_market"))
        self.assertEqual(flows.parameters, {"dataset": "flows", "kind": "concept", "period": "5d"})

    def test_intel_official_schedule_bonds_risk_and_analytics_routing(self):
        _, intel = business_query(
            "get_intel_feed",
            {"request_id": "intel-1", "feed": "radar", "impact": "high", "limit": 10},
        )
        self.assertEqual((intel.capability, intel.source), ("external_data", "ext_golddata_intel"))
        self.assertEqual(intel.parameters["dataset"], "radar")

        _, cal = business_query(
            "get_economic_calendar",
            {"request_id": "cal-1", "scope": "official_schedule", "source_id": "fed_fomc"},
        )
        self.assertEqual((cal.capability, cal.source), ("external_data", "ext_official_schedule"))
        self.assertEqual(cal.parameters["dataset"], "fed_fomc")

        _, bond = business_query(
            "get_bond_basicinfo", {"request_id": "bond-1", "windcode": "240004.IB"}
        )
        self.assertEqual(bond.capability, "bond_data")
        self.assertEqual(bond.parameters["asset"], "240004.IB")

        _, risk = business_query(
            "get_stock_risk_metrics", {"request_id": "risk-1", "windcode": "600519.SH"}
        )
        self.assertEqual(risk.capability, "risk_metrics")

        _, ext_q = business_query(
            "query_external_dataset",
            {
                "request_id": "alpha-1",
                "source": "ext_finance_mcp",
                "dataset": "alpha_query",
                "arguments_json": {"query": "查询沪深300最近ROE"},
            },
        )
        self.assertEqual((ext_q.capability, ext_q.source), ("external_data", "ext_finance_mcp"))
        self.assertEqual(ext_q.parameters["dataset"], "alpha_query")

        _, mysql_q = business_query(
            "query_database_table",
            {
                "request_id": "sql-1",
                "database": "research",
                "table": "bars",
                "columns": ["asset", "close"],
            },
        )
        self.assertEqual((mysql_q.capability, mysql_q.source), ("table_query", "mysql"))

        _, schema_q = business_query(
            "get_database_schema", {"request_id": "schema-1", "database": "astock"}
        )
        self.assertEqual((schema_q.capability, schema_q.source), ("database_schema", "mysql"))

        with self.assertRaises(ValueError):
            business_query("get_database_schema", {"request_id": "bad-sql", "table": "bars"})

    def test_nl_only_questions_never_fail_open_to_eastmoney_or_400(self):
        from app.research_web.datahub import catalog
        from app.research_web.datahub.broker import resolve
        from app.research_web.store import StoreError

        for tool, args in (
            ("get_stock_risk_metrics", {"request_id": "nl-r", "question": "查询茅台波动率"}),
            ("get_bond_basicinfo", {"request_id": "nl-b", "question": "240004.IB 票面利率"}),
            (
                "query_external_dataset",
                {
                    "request_id": "nl-fd",
                    "source": "ext_finance_mcp",
                    "dataset": "alpha_query",
                    "arguments_json": {"query": "查询沪深300最近ROE"},
                },
            ),
            ("get_economic_series", {"request_id": "edb-1", "metricIdsStr": "M0000545"}),
        ):
            with self.subTest(tool=tool):
                _, bq = business_query(tool, args)
                self.assertNotEqual(bq.source, "eastmoney_market")
                with (
                    patch.object(catalog, "find_spec", return_value=object()),
                    self.assertRaises(StoreError) as caught,
                ):
                    resolve(bq, environ={}, connection_statuses={})
                self.assertEqual(caught.exception.code, "data_capability_unavailable")
                self.assertEqual(caught.exception.status, 503)


class DatahubContractOwnershipAndFixesTests(unittest.TestCase):
    def test_canonical_datahub_ownership_and_compat_reexports(self):
        import ast
        from pathlib import Path

        from app.research_web.datahub import domains as canonical_domains
        from app.research_web.datahub import public_data as canonical_public_data
        from app.research_web.datahub import task_contracts as canonical_contracts
        from app.research_web.mcp_facade import domains as compat_domains
        from app.research_web.mcp_facade import task_contracts as compat_contracts

        self.assertEqual(
            canonical_domains.BusinessDomain.__module__, "app.research_web.datahub.domains"
        )
        self.assertEqual(
            canonical_contracts.TaskContract.__module__, "app.research_web.datahub.task_contracts"
        )
        self.assertEqual(
            canonical_public_data.public_data_query.__module__,
            "app.research_web.datahub.public_data",
        )
        self.assertIs(compat_contracts.TASKS, canonical_contracts.TASKS)
        self.assertIs(compat_contracts.business_query, canonical_contracts.business_query)
        self.assertIs(compat_domains.DOMAINS, canonical_domains.DOMAINS)
        self.assertIs(compat_domains.domain_of, canonical_domains.domain_of)

        root = Path(__file__).resolve().parents[2]
        datahub_files = sorted((root / "app" / "research_web" / "datahub").glob("*.py"))
        for py_file in [*datahub_files, root / "app" / "research_web" / "workbench.py"]:
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if "mcp_facade" in mod and any(
                        part in mod for part in ("task_contracts", "domains", "backend")
                    ):
                        self.fail(f"{py_file.name} still imports {mod}")

    def test_index_quote_refresh_is_a_query_flag_for_every_route(self):
        for target in (
            {"index": "DJI"},
            {"index": "HSI"},
            {"index": "SP500"},
            {"index_set": "global-v1"},
            {"index_set": "core-v1"},
            {"index_set": "terminal-v2"},
            {"assets": ["000300.SH"]},
            {"index": "HSI.HI"},
            {"index": "000300.SH", "fields": ["close"]},
            {"index": "000300.SH"},
            {
                "windcode": "000300.SH",
                "begin": "2026-01-05 09:30:00",
                "end": "2026-01-05 15:00:00",
            },
        ):
            with self.subTest(target=target):
                args = {"request_id": "index-refresh", **target}
                _, cached = business_query("get_index_quote", args)
                _, fresh = business_query("get_index_quote", {**args, "refresh": True})
                self.assertFalse(cached.refresh)
                self.assertEqual(fresh, cached.model_copy(update={"refresh": True}))

    def test_index_quote_accepts_global_ids_and_rejects_global_intraday(self):
        from app.research_web.datahub.task_contracts import _GLOBAL_INDEX_IDS

        for idx in sorted(_GLOBAL_INDEX_IDS):
            _, q = business_query("get_index_quote", {"request_id": f"idx-{idx}", "index": idx})
            self.assertEqual((q.capability, q.source), ("index_data", "global_indices"))
            self.assertEqual(
                q.parameters, {"dataset": "quotes", "index": idx, "index_set": "global-v1"}
            )
            with self.assertRaisesRegex(ValueError, "global_index_intraday_unsupported"):
                business_query(
                    "get_index_quote",
                    {
                        "request_id": f"idx-intra-{idx}",
                        "index": idx,
                        "begin": "2026-01-05 09:30:00",
                        "end": "2026-01-05 15:00:00",
                    },
                )
        _, cn_intra = business_query(
            "get_index_quote",
            {
                "request_id": "cn-intra",
                "windcode": "000300.SH",
                "begin": "2026-01-05 09:30:00",
                "end": "2026-01-05 15:00:00",
            },
        )
        self.assertEqual(cn_intra.capability, "market_intraday")
        _, bj_quote = business_query(
            "get_index_quote", {"request_id": "bj-idx", "index": "899050.BJ"}
        )
        self.assertEqual((bj_quote.capability, bj_quote.source), ("index_data", "auto"))
        self.assertEqual(bj_quote.parameters, {"index": "899050.BJ", "dataset": "quotes"})
        for bad in ("600519.SH", "920185.BJ", "INVALID"):
            with self.assertRaises(ValueError):
                business_query("get_index_quote", {"request_id": "bad-idx", "index": bad})

    def test_stock_price_indicators_excludes_index_set(self):
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_quote",
                {"request_id": "spi-bad", "assets": ["600519.SH"], "index_set": "core-v1"},
            )
        _, q = business_query(
            "get_stock_quote",
            {"request_id": "spi-ok", "windcode": "600519.SH", "indexes": "price,pe_ttm"},
        )
        self.assertEqual((q.capability, q.source), ("market_snapshot", "auto"))
        self.assertNotIn("index_set", q.parameters)
        self.assertEqual(q.parameters["assets"], ["600519.SH"])

    def test_stock_technicals_defaults_to_fund_flow_and_enforces_window(self):
        self.assertIn("fund_flow", TASKS["get_stock_flow_margin"].description)
        with self.assertRaises(ValueError):
            business_query(
                "get_stock_flow_margin", {"request_id": "st-missing", "asset": "600519.SH"}
            )
        with self.assertRaisesRegex(ValueError, "workload_too_large"):
            business_query(
                "get_stock_flow_margin",
                {
                    "request_id": "st-long",
                    "asset": "600519.SH",
                    "start_date": "2026-01-01",
                    "end_date": "2026-03-02",
                },
            )
        _, q = business_query(
            "get_stock_flow_margin",
            {
                "request_id": "st-ok",
                "asset": "600519.SH",
                "start_date": "2026-01-01",
                "end_date": "2026-01-15",
            },
        )
        self.assertEqual(q.capability, "market_activity")
        self.assertEqual(q.parameters["dataset"], "fund_flow")

    def test_stock_events_fills_30_day_default_and_guards_window(self):
        from datetime import date, timedelta

        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        _, q = business_query(
            "get_stock_holders_events",
            {"request_id": "ev-default", "windcode": "600519.SH", "dataset": "events"},
        )
        self.assertEqual(q.capability, "market_activity")
        self.assertEqual(q.parameters["dataset"], "events")
        self.assertEqual(q.parameters["end_date"], today.isoformat())
        self.assertEqual(q.parameters["start_date"], (today - timedelta(days=29)).isoformat())

        with self.assertRaisesRegex(ValueError, "workload_too_large"):
            business_query(
                "get_stock_holders_events",
                {
                    "request_id": "ev-long",
                    "windcode": "600519.SH",
                    "dataset": "events",
                    "start_date": "2025-01-01",
                    "end_date": "2025-03-02",
                },
            )
        future_day = (today + timedelta(days=2)).isoformat()
        with self.assertRaisesRegex(ValueError, "invalid_date_range"):
            business_query(
                "get_stock_holders_events",
                {
                    "request_id": "ev-future",
                    "windcode": "600519.SH",
                    "dataset": "events",
                    "end_date": future_day,
                },
            )
        assert date.fromisoformat(q.parameters["end_date"]) >= date.fromisoformat(
            q.parameters["start_date"]
        )

    def test_four_state_availability_derivation_counts_and_metadata(self):
        from collections import Counter

        from app.research_web.datahub.task_contracts import (
            tool_availability,
            tool_availability_detail,
        )

        counts = Counter(tool_availability(name) for name in TASKS)
        self.assertEqual(
            dict(counts),
            {"available": 31, "credential_required": 17},
        )
        self.assertEqual({name for name in TASKS if tool_availability(name) == "qa_only"}, set())
        self.assertEqual({name for name in TASKS if tool_availability(name) == "planned"}, set())
        self.assertEqual(
            tool_availability_detail("get_stock_consensus")["status"], "credential_required"
        )
        self.assertEqual(
            set(tool_availability_detail("get_stock_consensus")["implemented_sources"]),
            {"zhiqiu_reports", "zhiqiu_transcript", "zhiqiu_wechat"},
        )
        self.assertIn("availability", domain_metadata("get_stock_kline")["rwb.business"])
        directory = business_directory()
        for dom in directory["domains"]:
            for entry in dom["tools"]:
                self.assertEqual(entry["availability"], tool_availability(entry["name"]))

    def test_frontend_datahub_tool_calls_match_canonical_tasks(self):
        import re
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        canonical = set(TASKS.keys())
        patterns = (
            re.compile(r"""callTool\(\s*['"]([a-z][a-z0-9_]+)['"]"""),
            re.compile(r"""executeDataTool\([^,]+,\s*['"]([a-z][a-z0-9_]+)['"]"""),
            re.compile(r"""tool:\s*['"]([a-z][a-z0-9_]+)['"]"""),
            re.compile(r"""/data/tools/([a-z][a-z0-9_]+)/execute"""),
        )
        missing: list[str] = []
        for folder in (
            root / "app/research_web/ui",
            root / "app/research_web/ui_frontend/src",
        ):
            for path in sorted(folder.rglob("*")):
                if (
                    not path.is_file()
                    or path.suffix not in {".mjs", ".js", ".ts", ".tsx"}
                    or "shell-dist" in path.parts
                ):
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                for pattern in patterns:
                    for match in pattern.finditer(text):
                        tool_name = match.group(1)
                        # New topic metrics are FinGPT prompt metadata. Direct calls, including
                        # those in this same component, must still use canonical DataHub names.
                        if (
                            path == root / "app/research_web/ui_frontend/src/TopicsWorkspace.tsx"
                            and match.group().startswith("tool:")
                            and re.search(r"\{\s*name:\s*['\"]{2},\s*$", text[: match.start()])
                        ):
                            from app.research_web.fingpt_skills import translate

                            calls = translate(tool_name, {"code": "600000"}, datetime(2026, 1, 1))
                            self.assertEqual([name for name, _ in calls], ["get_stock_financials"])
                            tool_name = calls[0][0]
                        if tool_name not in canonical:
                            missing.append(f"{path.relative_to(root)}:{tool_name}")
        self.assertEqual(sorted(set(missing)), [])

    def test_contract_domains_package_split_preserves_exports_and_dsh_manifest(self):
        from pathlib import Path

        from app.research_web.datahub import contract_domains, task_contracts

        # All domain builders and TaskArguments live in contract_domains and are re-exported.
        for sym in (
            "TaskArguments",
            "SearchAssets",
            "StockQuote",
            "StockKline",
            "FundDetail",
            "IndexQuote",
            "DomainNLOrStructured",
            "SearchAnnouncements",
            "EconomicSeries",
            "QueryDatabaseTable",
            "CommoditySpot",
            "IndustryChainMetrics",
            "QuantFactorValues",
        ):
            self.assertIs(getattr(task_contracts, sym), getattr(contract_domains, sym))

        for builder in (
            "build_stock_data_query",
            "build_fund_index_bond_query",
            "build_docs_and_macro_query",
            "build_analytics_alt_quant_query",
        ):
            self.assertTrue(callable(getattr(contract_domains, builder)))

        # Runtime DSH schema manifest must remain 100% identical after modular extraction.
        root = Path(__file__).resolve().parents[2]
        checked_in = json.loads(
            (root / "app/research_web/runtime/datahub-tools-schema.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(task_contracts.dsh_tool_definitions(), checked_in)
        for name, contract in task_contracts.TASKS.items():
            doc = task_contracts.dsh_schema_document(contract.schema)
            self.assertEqual(doc, checked_in["tools"][name]["parameters"])
