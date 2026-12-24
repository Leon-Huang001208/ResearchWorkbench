import asyncio
import json
from urllib.parse import urlsplit

import httpx
import pytest

from app.research_web.datahub.broker import resolve
from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.external_sources import EXTERNAL_SOURCES, inventory_rows
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.providers_external import arguments, endpoint_request, fetch


def query(source="ext_fred", dataset="series", **params):
    return BusinessQuery(
        capability="external_data",
        source=source,
        parameters={
            "dataset": dataset,
            "arguments_json": json.dumps(params or {"params": {"series": "DFF"}}),
        },
    )


def test_inventory_preserves_all_sources_and_reference_boundary():
    assert len(EXTERNAL_SOURCES) == 76
    assert EXTERNAL_SOURCES["ext_alphadesk"]["status"] == "local_only"
    assert "ext_golddata_intel" in EXTERNAL_SOURCES and "ext_official_schedule" in EXTERNAL_SOURCES
    for media_source in (
        "ext_cls",
        "ext_wallstreetcn",
        "ext_jin10",
        "ext_gelonghui",
        "ext_eastmoney",
        "ext_ths",
        "ext_sina",
        "ext_gov_cn",
        "ext_hkex",
        "ext_coindesk",
        "ext_cointelegraph",
        "ext_cnbc",
        "ext_marketwatch",
        "ext_wsj",
        "ext_ft",
        "ext_investing",
        "ext_bbc",
        "ext_fed",
        "ext_fed_text",
        "ext_ecb",
        "ext_bls",
        "ext_bea",
        "ext_eia",
        "ext_boj",
        "ext_nvidia",
        "ext_sogou_weixin",
    ):
        assert media_source in EXTERNAL_SOURCES
    assert len(inventory_rows()) == 86
    assert len([row for row in inventory_rows() if row["status"] == "reference_only"]) == 10
    catalog = build_catalog(environ={}, connection_statuses={})
    by_id = {source["id"]: source for source in catalog["sources"]}
    assert not by_id["ext_morningstar"]["readiness"]["callable"]
    assert not by_id["ext_daole"]["readiness"]["callable"]
    assert by_id["ext_fred"]["readiness"]["health"] == "untested"
    assert resolve(BusinessQuery(capability="external_data")).provider_id == "ext_registry"


def test_a_share_source_inventory_assigns_datasets_to_business_domains():
    from app.research_web.mcp_facade.domains import DOMAINS

    domains = {domain.id for domain in DOMAINS}
    entries = {
        (source["source"], endpoint["dataset"]): endpoint["business_domain"]
        for source in inventory_rows()
        for endpoint in source.get("endpoints", [])
        if "business_domain" in endpoint
    }
    assert set(entries.values()) <= domains
    assert entries["ext_eastmoney", "stock-holder-count-history"] == "stock_data"
    assert entries["ext_eastmoney", "stock-announcement-body"] == "financial_docs"
    assert entries["ext_sina", "cn-stock-industry-raw"] == "index_data"


@pytest.mark.asyncio
async def test_eastmoney_holder_history_keeps_report_and_disclosure_dates():
    row = {
        "SECURITY_CODE": "002242",
        "END_DATE": "2026-06-30 00:00:00",
        "HOLD_NOTICE_DATE": "2026-08-22 00:00:00",
        "HOLDER_NUM": 41195,
        "HOLDER_NUM_RATIO": -10.53,
    }

    async def reply(request):
        assert request.url.host == "datacenter-web.eastmoney.com"
        assert request.url.params["reportName"] == "RPT_HOLDERNUM_DET"
        assert request.url.params["filter"] == '(SECURITY_CODE="002242")'
        assert request.url.params["pageNumber"] == "1"
        assert "HOLD_NOTICE_DATE" in request.url.params["columns"].split(",")
        return httpx.Response(
            200,
            json={"code": 0, "success": True, "result": {"count": 21, "data": [row] * 20}},
            headers={"content-type": "text/plain;charset=UTF-8"},
        )

    result = await fetch(
        query("ext_eastmoney", "stock-holder-count-history", params={"code": "002242", "page": 1}),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "snapshot"
    assert result.rows[0] == row
    assert result.provider_total == 21
    assert result.metadata["next_page"] == 2
    assert not result.pagination_complete
    assert result.raw and not result.metadata["formal_backtest_eligible"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "report",
    [
        None,
        {"count": 1, "data": [{"SECURITY_CODE": "002242", "END_DATE": None}]},
        {
            "count": 1,
            "data": [
                {
                    "SECURITY_CODE": "002242",
                    "END_DATE": "2026-06-30 00:00:00",
                    "HOLD_NOTICE_DATE": "2026-08-22 00:00:00",
                    "HOLDER_NUM": -1,
                    "HOLDER_NUM_RATIO": 0,
                }
            ],
        },
    ],
    ids=["unreported-coverage", "missing-fields", "negative-count"],
)
async def test_eastmoney_holder_history_rejects_invalid_native_report(report):
    result = await fetch(
        query("ext_eastmoney", "stock-holder-count-history", params={"code": "002242", "page": 1}),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"code": 0, "success": True, "result": report})
        ),
    )
    assert result.status == "failed"
    assert not result.rows and not result.raw


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code,key,success",
    [("sz002242", "qfqday", True), ("sz002242", "day", False), ("sh600519", "qfqday", False)],
)
async def test_tencent_named_daily_read_requires_expected_symbol_and_qfq(code, key, success):
    bars = [["2026-11-30", "40", "42", "43", "39", "100"]]
    result = await fetch(
        query("ext_tencent", "cn-stock-qfq-daily", params={"symbol": "sz002242"}),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"code": 0, "data": {code: {key: bars}}})
        ),
    )
    assert (result.status == "snapshot") is success
    if success:
        assert result.rows == [{"data": {code: {key: bars}}}]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "quote,success",
    [('var hq_str_sz002242="九阳股份,40,41,42,43,39";', True), ('var hq_str_sz002242="";', False)],
)
async def test_sina_named_quote_requires_nonempty_gb18030_quote(quote, success):
    result = await fetch(
        query("ext_sina", "cn-stock-quote", params={"symbol": "sz002242"}),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=quote.encode("gb18030"))
        ),
    )
    assert (result.status == "snapshot") is success
    if success:
        assert result.rows == [{"text": quote, "format": "source_text"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("returned_code", ["002242", "600519"])
async def test_eastmoney_operations_only_accepts_requested_company(returned_code):
    row = {"SECURITY_CODE": returned_code, "MAINPOINT_CONTENT": "公司经营说明"}

    def reply(request):
        assert request.url.path.endswith("/OperationsRequired/PageAjax")
        assert request.url.params["code"] == "SZ002242"
        return httpx.Response(200, json={"hxtc": [row], "unrelated": [{"value": 1}]})

    result = await fetch(
        query("ext_eastmoney", "stock-company-operations", params={"symbol": "SZ002242"}),
        transport=httpx.MockTransport(reply),
    )
    if returned_code == "002242":
        assert result.status == "snapshot"
        assert result.rows == [row]
        assert result.raw and not result.metadata["historical_point_in_time"]
    else:
        assert result.status == "failed"
        assert not result.rows and not result.raw


@pytest.mark.asyncio
async def test_eastmoney_announcement_body_rejects_mismatched_page():
    def reply(request):
        assert request.url.params["page_index"] == "1"
        return httpx.Response(
            200,
            json={
                "success": 1,
                "data": {
                    "art_code": "AN202611251832034504",
                    "page_index": 2,
                    "notice_content": "<p>Page two</p>",
                },
            },
        )

    result = await fetch(
        query(
            "ext_eastmoney",
            "stock-announcement-body",
            params={"article_id": "AN202611251832034504"},
        ),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "failed"
    assert not result.rows and not result.raw


@pytest.mark.asyncio
async def test_eastmoney_limit_up_pool_preserves_price_scale_and_total():
    async def reply(request):
        assert request.url.host == "push2ex.eastmoney.com"
        assert request.url.params["date"] == "20261130"
        return httpx.Response(
            200,
            json={
                "rc": 0,
                "data": {
                    "qdate": 20261130,
                    "tc": 1,
                    "pool": [
                        {"c": "002242", "p": 12870, "lbc": 2},
                    ],
                },
            },
        )

    result = await fetch(
        query("ext_eastmoney", "stock-limit-up-pool", params={"date": "20261130"}),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "snapshot"
    assert result.rows == [{"c": "002242", "p": 12870, "lbc": 2}]
    assert result.provider_total == 1


@pytest.mark.asyncio
async def test_eastmoney_limit_up_pool_accepts_previous_trading_day_when_qdate_is_current_day():
    async def reply(request):
        assert request.url.params["date"] == "20261210"
        return httpx.Response(
            200,
            json={
                "rc": 0,
                "data": {
                    "qdate": 20261211,
                    "tc": 1,
                    "pool": [{"c": "002786", "p": 7740, "lbc": 3}],
                },
            },
        )

    result = await fetch(
        query("ext_eastmoney", "stock-limit-up-pool", params={"date": "20261210"}),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "snapshot"
    assert result.rows == [{"c": "002786", "p": 7740, "lbc": 3}]
    assert result.provider_total == 1

    rejected = await fetch(
        query("ext_eastmoney", "stock-limit-up-pool", params={"date": "20261215"}),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"rc": 0, "data": {"qdate": 20261211, "tc": 0, "pool": []}}
            )
        ),
    )
    assert rejected.status == "failed"
    assert "stock_source_payload_invalid" in rejected.limitations


@pytest.mark.asyncio
async def test_fixed_stock_report_rejects_report_override_without_network():
    async def reply(_):
        pytest.fail("rejected input must not reach the source")

    result = await fetch(
        query(
            "ext_eastmoney",
            "stock-holder-count-history",
            params={"code": "002242", "page": 1},
            query={"reportName": "RPT_LICO_FN_CPD"},
        ),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "failed"
    assert result.limitations == ["stock_source_arguments_unsupported"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [{"code": 503}, {"status": False}], ids=["code", "status"])
async def test_golddata_stock_news_rejects_error_envelope_with_empty_data(failure):
    result = await fetch(
        query("ext_golddata", "stock-news", params={"code": "600519"}),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={**failure, "data": []})),
    )
    assert result.status == "failed"
    assert result.rows == []
    assert result.limitations == ["stock_news_upstream_failed"]


def test_registered_endpoints_avoid_retired_origins():
    """A retired API origin breaks every call that still names it."""
    retired_hosts = {"api-one.wallstcn.com"}
    offenders = [
        (source_id, endpoint["id"], urlsplit(endpoint["url"]).netloc)
        for source_id, source in EXTERNAL_SOURCES.items()
        for endpoint in source.get("endpoints", [])
        if urlsplit(endpoint["url"]).netloc in retired_hosts
    ]
    assert offenders == []


def test_wallstreetcn_endpoints_share_the_live_origin():
    hosts = {
        urlsplit(endpoint["url"]).netloc
        for endpoint in EXTERNAL_SOURCES["ext_wallstreetcn"]["endpoints"]
    }
    assert hosts == {"api-one-wscn.awtmt.com"}


@pytest.mark.asyncio
@pytest.mark.parametrize("dataset", ["lives", "articles"])
async def test_wallstreetcn_accepts_vendor_success_code(dataset):
    """20000 is this vendor's success code; the generic 0/200 check must not reject it."""
    item = {"id": 1, "display_time": 1795694968, "content_text": "synthetic", "title": "synthetic"}

    async def reply(request):
        assert request.url.host == "api-one-wscn.awtmt.com"
        return httpx.Response(
            200,
            json={"code": 20000, "message": "OK", "data": {"items": [item]}},
            headers={"content-type": "application/json"},
        )

    result = await fetch(
        query("ext_wallstreetcn", dataset, params={}), transport=httpx.MockTransport(reply)
    )
    assert result.status == "snapshot"
    assert [row["id"] for row in result.rows] == [1]


@pytest.mark.parametrize(
    "body",
    [
        {"code": 10001, "message": "rejected", "data": {"items": []}},
        {"code": 20000, "data": {"items": "not-a-list"}},
        {
            "code": 20000,
            "data": {"items": [{"id": "1", "display_time": 1, "content_text": "x", "title": "x"}]},
        },
        {"code": 20000, "data": {"items": [{"id": 1, "content_text": "x", "title": "x"}]}},
    ],
)
@pytest.mark.asyncio
async def test_wallstreetcn_rejects_unusable_envelopes(body):
    async def reply(_request):
        return httpx.Response(200, json=body, headers={"content-type": "application/json"})

    result = await fetch(
        query("ext_wallstreetcn", "lives", params={}), transport=httpx.MockTransport(reply)
    )
    assert result.status == "failed"
    assert result.rows == []
    assert result.limitations


@pytest.mark.parametrize(
    "value",
    [
        "[]",
        "{",
        '{"url":"https://evil.test"}',
        '{"query":{"api_key":"x"}}',
        '{"body":{"registrationkey":"synthetic-bls-secret"}}',
        '{"body":{"nested":{"callback":"x"}}}',
    ],
)
def test_credentials_and_destinations_are_never_model_arguments(value):
    with pytest.raises(ProviderError):
        arguments(value)


@pytest.mark.parametrize("value", ["../secret", "%2e%2e", ".", "a/b"])
def test_path_parameters_cannot_change_registered_endpoint(value):
    with pytest.raises(ProviderError):
        endpoint_request("ext_daole", "data", {"params": {"dataset": value}})


@pytest.mark.asyncio
async def test_source_catalog_is_offline_and_does_not_fetch_credentials():
    async def reject(_request):
        raise AssertionError("catalog must be offline")

    result = await fetch(query("ext_registry", "catalog"), transport=httpx.MockTransport(reject))
    assert result.status == "snapshot"
    assert len(result.rows) == 86


@pytest.mark.asyncio
async def test_fred_csv_keeps_observation_dates_and_missing_values():
    async def reply(request):
        assert request.url.host == "fred.stlouisfed.org"
        assert request.url.params["id"] == "DFF"
        assert "authorization" not in request.headers
        return httpx.Response(
            200,
            text="observation_date,DFF\n2026-10-01,3.64\n2026-10-02,.\n",
            headers={"content-type": "text/csv"},
        )

    result = await fetch(query(), transport=httpx.MockTransport(reply))
    assert result.status == "snapshot"
    assert result.rows == [
        {"observation_date": "2026-10-01", "DFF": "3.64"},
        {"observation_date": "2026-10-02", "DFF": "."},
    ]
    assert not result.pagination_complete


@pytest.mark.asyncio
async def test_redirect_and_http_200_vendor_errors_are_not_success():
    for response, reason in [
        (httpx.Response(302, headers={"location": "https://evil.test/"}), "redirect_denied"),
        (
            httpx.Response(200, json={"errorcode": -1, "errmsg": "private supplier detail"}),
            "vendor_rejected",
        ),
    ]:
        result = await fetch(
            query(), transport=httpx.MockTransport(lambda req, response=response: response)
        )
        assert result.status == "failed"
        assert result.rows == [] and result.raw == []
        assert result.limitations == [reason]


@pytest.mark.asyncio
async def test_cancel_interrupts_network_and_never_publishes_a_snapshot():
    entered = asyncio.Event()

    async def reply(_request):
        entered.set()
        await asyncio.Future()

    task = asyncio.create_task(fetch(query(), transport=httpx.MockTransport(reply)))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_authenticated_responses_cannot_reflect_credentials():
    class Secrets:
        def read_source_secret(self, source):
            assert source == "ext_tikhub"
            return "private-test-credential"

    async def reply(request):
        assert request.headers["authorization"] == "Bearer private-test-credential"
        return httpx.Response(200, json={"data": "private-test-credential"})

    result = await fetch(
        query("ext_tikhub", "douyin", params={}),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "failed" and result.limitations == ["credential_reflection"]
    assert not result.raw and not result.rows


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 401])
async def test_ths_existing_access_is_used_without_exchange_or_retry(status):
    class Secrets:
        def read_source_secret(self, _source):
            return json.dumps(
                {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh"}
            )

    calls = []

    def reply(request):
        calls.append(request)
        assert request.url.path.endswith("real_time_quotation")
        assert request.headers["access_token"] == "synthetic-access"
        assert "refresh_token" not in request.headers
        return httpx.Response(status, json={"errorcode": 0, "tables": [{"latest": 4000}]})

    result = await fetch(
        query("ext_ths", "real_time_quotation", body={}),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert len(calls) == 1
    assert result.status == ("snapshot" if status == 200 else "failed")


@pytest.mark.asyncio
async def test_ths_refresh_response_never_becomes_research_data():
    class Secrets:
        def read_source_secret(self, _source):
            return json.dumps({"refresh_token": "refresh-test-secret"})

    async def reply(request):
        if request.url.path.endswith("get_access_token"):
            assert request.headers["refresh_token"] == "refresh-test-secret"
            return httpx.Response(
                200, json={"errorcode": 0, "data": {"access_token": "short-lived-secret"}}
            )
        assert request.headers["access_token"] == "short-lived-secret"
        return httpx.Response(200, json={"errorcode": 0, "tables": [{"latest": 4000}]})

    result = await fetch(
        query(
            "ext_ths", "real_time_quotation", body={"codes": "000001.SH", "indicators": "latest"}
        ),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "snapshot"
    assert "secret" not in json.dumps(result.rows)
    assert all(b"secret" not in raw for raw in result.raw)
    refused = await fetch(query("ext_ths", "refresh", params={}), connections=Secrets())
    assert refused.status == "failed"


def test_external_json_payloads_flatten_primary_lists_into_rows():
    from app.research_web.datahub.providers_external import response_rows

    rates = response_rows(
        b'{"refRates":[{"effectiveDate":"2025-01-09","type":"SOFR"},{"effectiveDate":"2025-01-08","type":"EFFR"}]}',
        "application/json",
    )
    assert [row["type"] for row in rates] == ["SOFR", "EFFR"]
    bls = response_rows(
        b'{"status":"REQUEST_SUCCEEDED","Results":{"series":[{"seriesID":"CUUR0000SA0"}]}}',
        "application/json",
    )
    assert bls == [{"seriesID": "CUUR0000SA0"}]
    page = response_rows(
        json.dumps({"text": "x" * 40000, "format": "page_text"}).encode(), "application/json"
    )
    assert len(page) == 1 and page[0]["format"] == "page_text"


def test_model_facing_sample_is_bounded_while_small_samples_are_untouched():
    from app.research_web.datahub import bounded_sample

    small = [{"a": 1}, {"b": 2}]
    assert bounded_sample(small) == small
    huge = bounded_sample([{"text": "y" * 100000}])
    encoded = json.dumps(huge, ensure_ascii=False).encode()
    assert len(encoded) <= 32768
    assert "样例截断" in encoded.decode()
    medium = bounded_sample([{"pad": "z" * 12000} for _ in range(3)])
    assert len(json.dumps(medium, ensure_ascii=False).encode()) <= 32768
    assert len(medium) <= 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "dataset,params",
    [
        ("summary", {}),
        ("datasets", {}),
        ("data", {"dataset": "safe"}),
        ("schema", {"dataset": "safe"}),
        ("batches", {}),
    ],
)
async def test_http_auth_is_blocked_before_secret_read_or_network(dataset, params):
    class Secrets:
        def read_source_secret(self, _source):
            raise AssertionError("HTTP must not read credentials")

    requests = []

    def reply(request):
        requests.append(request)
        raise AssertionError("HTTP must not issue a request")

    result = await fetch(
        query("ext_daole", dataset, params=params),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "failed"
    assert result.limitations == ["credential_transport_blocked"]
    assert requests == [] and not result.raw and not result.rows


@pytest.mark.asyncio
async def test_http_auth_probe_does_not_read_credentials():
    from app.research_web.datahub.providers import probe

    class Secrets:
        def source_status(self, _source):
            raise AssertionError("blocked HTTP probe must not inspect credentials")

    result = await probe("ext_daole", connections=Secrets())
    assert result == {"health": "unavailable", "failure_code": "credential_transport_blocked"}
    catalog = build_catalog(
        environ={}, connection_statuses={"ext_daole": {"secret_configured": True}}
    )
    descriptor = next(source for source in catalog["sources"] if source["id"] == "ext_daole")
    assert descriptor["readiness"]["integration_state"] == "credential_transport_blocked"
    assert not descriptor["readiness"]["callable"]
    assert inventory_rows("ext_daole")[0]["status"] == "credential_transport_blocked"


@pytest.mark.asyncio
async def test_https_auth_mock_can_return_business_data():
    class Secrets:
        def read_source_secret(self, source):
            assert source == "ext_tikhub"
            return "synthetic-test-secret"

    def reply(request):
        assert request.url.scheme == "https"
        assert request.headers["authorization"] == "Bearer synthetic-test-secret"
        return httpx.Response(200, json={"data": [{"id": "synthetic"}]})

    result = await fetch(
        query("ext_tikhub", "douyin", params={}),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "snapshot" and result.rows == [{"id": "synthetic"}]


def test_sample_budget_counts_json_array_overhead_and_utf8():
    from app.research_web.datahub import bounded_sample

    rows = [{"pad": "x" * 10912} for _ in range(3)]
    assert len(json.dumps(bounded_sample(rows), ensure_ascii=False).encode()) <= 32768
    unicode_rows = [{"pad": "中" * 20000}]
    assert len(json.dumps(bounded_sample(unicode_rows), ensure_ascii=False).encode()) <= 32768


@pytest.mark.asyncio
async def test_https_probe_reads_configuration_record_without_credentials():
    from app.research_web.datahub.providers import probe

    class Connections:
        def source_configuration(self, source):
            assert source == "ext_tikhub"
            return object()

        def source_status(self, _source):
            raise AssertionError("status may read secret")

        def read_source_secret(self, _source):
            raise AssertionError("probe must not read secret")

    result = await probe("ext_tikhub", connections=Connections())
    assert result == {"health": "degraded", "failure_code": "not_live_verified"}


@pytest.mark.asyncio
async def test_ths_business_response_cannot_reflect_refresh_secret():
    class Secrets:
        def read_source_secret(self, _source):
            return json.dumps({"refresh_token": "synthetic-refresh-secret"})

    def reply(request):
        if request.url.path.endswith("get_access_token"):
            return httpx.Response(
                200, json={"errorcode": 0, "data": {"access_token": "synthetic-access-secret"}}
            )
        return httpx.Response(200, json={"data": [{"text": "synthetic-refresh-secret"}]})

    result = await fetch(
        query(
            "ext_ths", "real_time_quotation", body={"codes": "000001.SH", "indicators": "latest"}
        ),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "failed" and result.limitations == ["credential_reflection"]
    assert not result.raw and not result.rows


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload", [[], {"errorcode": 0, "data": []}, {"errorcode": 0, "data": {"access_token": 123}}]
)
async def test_ths_invalid_auth_payload_fails_closed(payload):
    class Secrets:
        def read_source_secret(self, _source):
            return json.dumps({"refresh_token": "synthetic-refresh-secret"})

    calls = []

    def reply(request):
        calls.append(request.url.path)
        assert request.url.path.endswith("get_access_token")
        return httpx.Response(200, json=payload)

    result = await fetch(
        query("ext_ths", "real_time_quotation", body={}),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert len(calls) == 1
    assert result.status == "failed" and result.limitations == ["vendor_auth_failed"]
    assert not result.raw and not result.rows


@pytest.mark.asyncio
@pytest.mark.parametrize("location", ["key", "nested_value", "list_value", "html_text"])
async def test_encoded_credential_reflection_is_rejected_after_parsing(location):
    secret = "synthetic-test-secret"

    class Secrets:
        def read_source_secret(self, source):
            assert source == "ext_tikhub"
            return secret

    if location == "html_text":
        raw = b"<html><body>&#115;ynthetic-test-secret</body></html>"
        content_type = "text/html"
    else:
        payloads = {
            "key": {"data": [{secret: "value"}]},
            "nested_value": {"data": [{"nested": {"value": secret}}]},
            "list_value": {"data": [{"nested": ["ordinary", {"value": secret}]}]},
        }
        raw = json.dumps(payloads[location]).replace(secret, r"\u0073ynthetic-test-secret").encode()
        content_type = "application/json"
    assert secret.encode() not in raw

    def reply(request):
        assert request.url.scheme == "https"
        return httpx.Response(200, content=raw, headers={"content-type": content_type})

    result = await fetch(
        query("ext_tikhub", "douyin", params={}),
        connections=Secrets(),
        transport=httpx.MockTransport(reply),
    )
    assert result.status == "failed"
    assert result.limitations == ["credential_reflection"]
    assert result.rows == [] and result.raw == []
