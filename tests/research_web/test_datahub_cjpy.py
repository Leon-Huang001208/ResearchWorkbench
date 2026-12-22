"""Closed adjustment series through the real Broker/Provider, replacing only the SDK."""

import asyncio
import json
import sys
import threading
from datetime import date, timedelta
from types import ModuleType, SimpleNamespace

import pytest

from app.research_web.datahub import BusinessQuery, DataHub
from app.research_web.datahub import providers_cjpy as provider
from app.research_web.datahub.contracts import stock_quote_query
from app.research_web.store import Store, StoreError


def test_effective_token_normalizes_bare_uuid_with_braces_and_redacts_both():
    bare = "01234567-89AB-CDEF-0123-456789ABCDEF"
    braced = f"{{{bare}}}"
    assert provider._effective_token(bare) == braced
    assert provider._effective_token(f"  {bare}\n") == braced
    assert provider._effective_token(braced) == braced
    assert provider._effective_token("custom-non-uuid-token") == "custom-non-uuid-token"
    assert provider._contains_secret({"msg": f"echo {braced}"}, braced) is True
    assert provider._contains_secret({"msg": f"echo {bare}"}, braced) is True
    assert provider._contains_secret({"msg": "clean"}, braced) is False


@pytest.mark.asyncio
async def test_intraday_workspace_broker_provider_and_frozen_units(tmp_path, monkeypatch, sdk):
    from app.research_web.asset_routes import ObservationRequest
    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.datahub import catalog
    from app.research_web.datahub.intraday_contract import DEFINITIONS

    package, calls, _ = sdk
    package.__version__ = "0.5.2"
    package.list_market_fields = lambda **kw: DEFINITIONS

    def market(**kw):
        calls.append(("market", kw))
        if kw["cycle"] == "1m":
            assert kw["fields"] == [
                "open",
                "high",
                "low",
                "close",
                "vol",
                "amount",
                "sectional_yclose",
                "sectional_vol",
                "sectional_amount",
            ]
            return [
                {
                    "代码": "SH603986",
                    "时间": "2026-10-23 09:31:00",
                    "open": 10,
                    "high": 12,
                    "low": 9,
                    "close": 11,
                    "vol": 100,
                    "amount": 1100,
                    "sectional_yclose": 10,
                    "sectional_vol": 100,
                    "sectional_amount": 1100,
                }
            ]
        return [
            {
                "代码": kw["code"],
                "时间": "2026-10-23",
                "close": 11,
                "open": 10,
                "high": 12,
                "low": 9,
                "vol": 100,
                "amount": 1100,
            }
        ]

    package.get_market_data = market
    monkeypatch.setattr(catalog, "_dependency_status", lambda *_: (True, None))
    store = Store(tmp_path)
    sid = store.create("fingpt", "synthetic intraday integration")["id"]
    hub = DataHub(store)
    status = {"configured": True, "secret_configured": True}
    monkeypatch.setattr(hub.connections, "statuses", lambda: {"tinysoft": status})
    monkeypatch.setattr(hub.connections, "source_status", lambda _: dict(status))
    monkeypatch.setattr(hub.connections, "configuration_revision", lambda _: "synthetic-v1")
    monkeypatch.setattr(hub.connections, "read_source_secret", lambda _: "synthetic-token")
    workspace = AssetWorkspace(SimpleNamespace(store=store, datahub=hub, notify=lambda: None))
    try:
        observation = await workspace.create_observation(
            ObservationRequest(
                session_id=sid,
                asset="603986.SH",
                asset_type="stock",
                source="tinysoft",
                sections=["overview"],
            ),
            "synthetic-intraday-integration",
        )
        await asyncio.gather(*list(workspace.tasks.values()))
        result = await workspace.intraday.load(observation["id"])
        assert result["previous_close"] == 10
        assert result["rows"][0]["volume_lots"] == 1
        assert result["rows"][0]["mean"] == 11
        frozen = hub.snapshots.detail(sid, result["dataset_id"])
        assert frozen["fields"]["vol"]["unit"] == "share"
        assert frozen["provider_metadata"]["intraday_field_dictionary"]["applied"] is True
        assert not workspace.tasks
        before = len(calls)

        def deny_admission(*_args):
            raise StoreError("Synthetic frozen capability", "plugin_runtime_frozen", 409)

        hub.admission = deny_admission
        with pytest.raises(StoreError, match="Synthetic frozen capability"):
            await workspace.intraday.load(observation["id"])
        assert len(calls) == before
    finally:
        await workspace.close()
        await hub.close()


@pytest.fixture(autouse=True)
def isolated_credentials(monkeypatch):
    import keyring

    from app.research_web import credential_backend
    from app.research_web.datahub import connections

    class MemoryCredentials:
        def __init__(self):
            self.values = {}

        def get_password(self, service, account):
            return self.values.get((service, account))

        def set_password(self, service, account, value):
            self.values[(service, account)] = value

        def delete_password(self, service, account):
            self.values.pop((service, account), None)

    def deny(*_args, **_kwargs):
        pytest.fail("CJPY tests must not access host credentials")

    monkeypatch.setattr(connections, "default_credential_backend", MemoryCredentials)
    for backend in (
        credential_backend.SystemKeyringBackend,
        credential_backend.PrivateFileCredentialBackend,
    ):
        monkeypatch.setattr(backend, "__init__", deny)
        for method in ("get_password", "set_password", "delete_password"):
            monkeypatch.setattr(backend, method, deny)
    for method in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, method, deny)


@pytest.fixture
def sdk(monkeypatch):
    # Each fake SDK owns its responses. Python may reuse a previous callable id.
    provider.clear_short_cache()
    package = ModuleType("cjpy")
    calls = []
    definitions = [
        {
            "因子名称": "复权因子",
            "公式": "stock_Adjust_ForwardPriceFactor_Cal(EndT,firstday(), 1)",
            "说明": "",
        },
        {"因子名称": "上市日期", "公式": "datetostr(Firstday())", "说明": ""},
    ]

    def metadata(**kwargs):
        assert threading.current_thread().name.startswith("datahub-tinysoft")
        calls.append(("metadata", kwargs))
        return definitions

    def factors(**kwargs):
        assert threading.current_thread().name.startswith("datahub-tinysoft")
        calls.append(("factors", kwargs))
        dates = kwargs["date"]
        if isinstance(dates, str):
            dates = [dates]
        return [
            {
                "截止日": day.replace("-", ""),
                "代码": "SZ000001",
                "名称": "合成证券",
                "复权因子": 2.0,
                "上市日期": "2020-01-02",
            }
            for day in dates
        ]

    package.list_factors = metadata
    package.get_factor_data = factors
    monkeypatch.setitem(sys.modules, "cjpy", package)
    monkeypatch.setattr(provider, "_client", lambda _token: "synthetic-client")
    return package, calls, definitions


def query(series="adjustment_factors", **parameters):
    return BusinessQuery(
        capability="factor_macro",
        source="tinysoft",
        parameters={"series": series, **parameters},
    )


@pytest.mark.asyncio
async def test_calendar_expands_open_days_into_explicit_daily_verdicts(sdk):
    package, _calls, _definitions = sdk
    package.get_trading_days = lambda **kwargs: ["20261124", "20261126"]
    result = await provider.fetch(
        BusinessQuery(
            capability="trading_calendar",
            source="tinysoft",
            parameters={"market": "CN", "start_date": "2026-11-24", "end_date": "2026-11-26"},
        ),
        token="synthetic-token",
    )
    assert result.status == "complete"
    assert result.rows == [
        {"date": "2026-11-24", "market": "CN", "is_trading_day": True},
        {"date": "2026-11-25", "market": "CN", "is_trading_day": False},
        {"date": "2026-11-26", "market": "CN", "is_trading_day": True},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("latest_day", ["2026-11-27", None])
async def test_index_quote_uses_latest_index_close_with_identity_check(sdk, latest_day):
    package, _calls, _definitions = sdk
    package.get_market_data = lambda **kwargs: [
        {"代码": "SH000300", "简称": "沪深300", "时间": "2026-11-26", "close": 3900.55},
        {"代码": "SH000300", "简称": "沪深300", "时间": latest_day, "close": 3890.06},
    ]
    result = await provider.fetch(
        BusinessQuery(
            capability="index_data",
            source="tinysoft",
            parameters={"index": "000300.SH", "dataset": "quotes"},
        ),
        token="synthetic-token",
    )
    assert result.status == "complete"
    assert result.rows == [
        {"代码": "SH000300", "简称": "沪深300", "时间": latest_day, "close": 3890.06}
    ]

    assert result.as_of == latest_day


@pytest.mark.asyncio
async def test_closed_factor_series_normalizes_exact_days_and_keeps_original_evidence(sdk):
    _package, calls, _definitions = sdk
    request = query(assets=["000001.SZ"], dates=["2024-01-03", "2024-01-02"])
    result = await provider.fetch(request, token="synthetic-token")
    assert result.status == "complete"
    assert result.rows == [
        {"asset": "000001.SZ", "date": "2024-01-02", "factor": 2.0, "listing_date": "2020-01-02"},
        {"asset": "000001.SZ", "date": "2024-01-03", "factor": 2.0, "listing_date": "2020-01-02"},
    ]
    assert [item[0] for item in calls] == ["metadata", "factors"]
    assert calls[1][1]["factors"] == ["复权因子", "上市日期"]
    assert calls[1][1]["code"] == "SZ000001"
    assert "repo" not in calls[1][1]
    assert json.loads(result.raw[-1])[0]["复权因子"] == 2.0
    assert result.fields["factor"]["unit"] == "dimensionless"
    assert result.metadata["adjustment_contract"]["vendor_guarantee"] is False
    assert len(result.metadata["adjustment_contract"]["definition_sha256"]) == 64


@pytest.mark.asyncio
async def test_metadata_and_listing_are_fixed_closed_subseries(sdk):
    _package, calls, _definitions = sdk
    metadata = await provider.fetch(query("adjustment_metadata"), token="synthetic-token")
    assert metadata.status == "complete"
    contract = metadata.rows[0]
    assert contract["contract_version"] == "tinysoft-adjustment-v1"
    assert contract["qfq_formula"] == "P(t)*A(t)/A(as_of)"
    assert contract["hfq_formula"] == "P(t)*A(t)/A(listing_date)"
    assert [item[0] for item in calls] == ["metadata"]
    listing = await provider.fetch(
        query("listing_date", assets=["000001.SZ"]), token="synthetic-token"
    )
    assert listing.rows == [{"asset": "000001.SZ", "listing_date": "2020-01-02"}]
    assert calls[-1][1]["factors"] == ["上市日期"]


@pytest.mark.parametrize(
    "parameters",
    [
        {"series": "CPI"},
        {"series": "adjustment_metadata", "assets": ["000001.SZ"]},
        {"series": "listing_date", "assets": ["000001.SZ"], "dates": ["2024-01-02"]},
        {
            "series": "adjustment_factors",
            "assets": ["000001.SZ"],
            "dates": ["2024-01-02"],
            "start_date": "2024-01-02",
        },
        {
            "series": "adjustment_factors",
            "assets": ["000001.SZ"],
            "dates": ["2024-01-02", "2024-01-02"],
        },
        {"series": "adjustment_factors", "assets": ["000001.SZ"], "dates": ["20240102"]},
        {"series": "listing_date", "assets": ["510300.SH"]},
        {"series": "listing_date", "assets": ["000001.SH"]},
        {"series": "listing_date", "assets": ["920001.BJ"]},
        {"series": "listing_date", "assets": ["SH600000"]},
        {"series": "listing_date", "assets": ["000001.SZ", "600000.SH"]},
    ],
)
def test_tinysoft_factor_parameters_reject_nonclosed_requests(parameters):
    with pytest.raises(ValueError):
        BusinessQuery(capability="factor_macro", source="tinysoft", parameters=parameters)


@pytest.mark.asyncio
async def test_factor_dates_500_are_complete_and_501_are_rejected_before_sdk(sdk):
    days = [(date(2022, 1, 1) + timedelta(days=index)).isoformat() for index in range(501)]
    result = await provider.fetch(
        query(assets=["000001.SZ"], dates=days[:500]), token="synthetic-token"
    )
    assert result.status == "complete" and len(result.rows) == 500
    with pytest.raises(ValueError):
        query(assets=["000001.SZ"], dates=days)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "defect",
    [
        "zero",
        "negative",
        "boolean",
        "nan",
        "infinity",
        "duplicate",
        "extra",
        "missing",
        "asset",
        "date_conflict",
        "listing_conflict",
        "ipo_not_one",
    ],
)
async def test_factor_rows_fail_closed_for_invalid_or_inexact_evidence(sdk, defect):
    package, _calls, _definitions = sdk
    valid = package.get_factor_data

    def broken(**kwargs):
        rows = valid(**kwargs)
        if defect in {"zero", "negative", "boolean", "nan", "infinity"}:
            rows[0]["复权因子"] = {
                "zero": 0,
                "negative": -1,
                "boolean": True,
                "nan": float("nan"),
                "infinity": float("inf"),
            }[defect]
        elif defect == "duplicate":
            rows.append(dict(rows[0]))
        elif defect == "extra":
            rows.append({**rows[0], "截止日": "20240104"})
        elif defect == "missing":
            rows.pop()
        elif defect == "asset":
            rows[0]["代码"] = "SH600000"
        elif defect == "date_conflict":
            rows[0]["date"] = "2024-01-04"
        elif defect == "listing_conflict":
            rows[0]["上市日期"] = "2020-01-03"
        elif defect == "ipo_not_one":
            rows[0]["上市日期"] = "2024-01-02"
        return rows

    package.get_factor_data = broken
    result = await provider.fetch(
        query(assets=["000001.SZ"], dates=["2024-01-02", "2024-01-03"]), token="synthetic-token"
    )
    assert result.status == "failed"
    assert result.rows == [] and result.raw == []


@pytest.mark.asyncio
async def test_changed_or_absent_metadata_blocks_factor_sdk_call(sdk):
    package, calls, definitions = sdk
    definitions[0]["公式"] = "changed()"
    changed = await provider.fetch(
        query(assets=["000001.SZ"], dates=["2024-01-02"]), token="synthetic-token"
    )
    assert changed.limitations == ["factor_contract_unverified"]
    assert [item[0] for item in calls] == ["metadata"]
    package.list_factors = lambda **_kwargs: []
    missing = await provider.fetch(query("adjustment_metadata"), token="synthetic-token")
    assert missing.limitations == ["factor_contract_unverified"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "defect", ["missing_call", "schema", "duplicate", "description", "unhashable_name"]
)
async def test_unverified_metadata_has_one_stable_failure_and_no_factor_call(sdk, defect):
    package, calls, definitions = sdk
    if defect == "missing_call":
        del package.list_factors
    elif defect == "schema":
        package.list_factors = lambda **_kwargs: None
    elif defect == "duplicate":
        definitions.append(dict(definitions[0]))
    elif defect == "description":
        definitions[0]["说明"] = "changed semantics"
    else:
        definitions[0]["因子名称"] = []
    result = await provider.fetch(query("adjustment_metadata"), token="synthetic-token")
    assert result.status == "failed"
    assert result.limitations == ["factor_contract_unverified"]
    assert all(operation != "factors" for operation, _ in calls)


@pytest.mark.asyncio
async def test_metadata_deadline_holds_single_sdk_capacity_until_real_completion(sdk, monkeypatch):
    package, calls, _definitions = sdk
    started, release = threading.Event(), threading.Event()
    original = package.list_factors

    def blocked(**kwargs):
        started.set()
        release.wait(timeout=2)
        return original(**kwargs)

    package.list_factors = blocked
    monkeypatch.setattr(provider, "DEADLINE", 0.01)
    try:
        result = await provider.fetch(query("adjustment_metadata"), token="synthetic-token")
        assert started.is_set()
        assert result.limitations == ["deadline"]
        assert len(provider.active_futures()) == 1
        assert all(operation != "factors" for operation, _ in calls)
        blocked_result = await provider.fetch(query("adjustment_metadata"), token="synthetic-token")
        assert blocked_result.limitations == ["provider_busy"]
    finally:
        release.set()
        assert await provider.wait_for_idle(timeout=1) is True


@pytest.mark.asyncio
async def test_cancelled_wait_retains_real_future_witness_until_drain(sdk):
    package, _calls, _definitions = sdk
    started, release = threading.Event(), threading.Event()

    def blocked(**_kwargs):
        started.set()
        release.wait(timeout=2)
        return []

    package.list_factors = blocked
    task = asyncio.create_task(
        provider.fetch(query("adjustment_metadata"), token="synthetic-token")
    )
    try:
        for _ in range(100):
            if started.is_set():
                break
            await asyncio.sleep(0.001)
        assert started.is_set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(provider.active_futures()) == 1
        assert await provider.wait_for_idle(timeout=0.005) is False
        busy = await provider.fetch(query("adjustment_metadata"), token="synthetic-token")
        assert busy.limitations == ["provider_busy"]
    finally:
        release.set()
        assert await provider.wait_for_idle(timeout=1) is True
    assert provider.active_futures() == ()


@pytest.mark.asyncio
async def test_factor_real_datahub_snapshot_cache_copy_and_grant_recheck(
    tmp_path, monkeypatch, sdk
):
    from app.research_web.datahub import catalog

    _package, calls, _definitions = sdk
    monkeypatch.setattr(catalog, "_dependency_status", lambda *_args: (True, None))
    store = Store(tmp_path)
    sid = store.create("claw", "synthetic adjustment")["id"]
    copied_sid = store.create("claw", "copied adjustment")["id"]
    hub = DataHub(store)
    status = {"configured": True, "secret_configured": True}
    monkeypatch.setattr(hub.connections, "statuses", lambda: {"tinysoft": dict(status)})
    monkeypatch.setattr(hub.connections, "source_status", lambda _source: dict(status))
    monkeypatch.setattr(hub.connections, "configuration_revision", lambda _source: "synthetic-v1")
    monkeypatch.setattr(hub.connections, "read_source_secret", lambda _source: "synthetic-token")
    try:
        request = query(assets=["000001.SZ"], dates=["2024-01-02"])
        first = await hub.query(sid, "factor-first", request)
        assert first["provider"] == "tinysoft"
        assert first["status"] == "complete"
        assert first["row_count"] == 1
        contract = first["provider_metadata"]["adjustment_contract"]
        assert first["fields"]["factor"]["unit"] == "dimensionless"
        cached = await hub.query(sid, "factor-cached", request)
        assert cached["cache_hit"] is True
        assert cached["provider_metadata"]["adjustment_contract"] == contract
        assert len(calls) == 2
        copied = hub.copy_selected(sid, copied_sid, [first["dataset_id"]])
        assert copied[0]["provider_metadata"]["adjustment_contract"] == contract
        assert copied[0]["fields"] == first["fields"]
        status["configured"] = False
        with pytest.raises(StoreError) as denied:
            await hub.query(sid, "factor-denied", request)
        assert denied.value.code == "data_capability_unavailable"
        assert len(calls) == 2
    finally:
        await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sdk_version,asset_type,frequency,applied",
    [
        ("0.5.2", "stock", "daily", True),
        ("0.3.6", "stock", "daily", False),
        (None, "stock", "daily", False),
        ("0.5.2", "etf", "daily", False),
        ("0.5.2", "index", "daily", False),
        ("0.5.2", None, "daily", False),
        ("0.5.2", "stock", "weekly", False),
        ("0.5.2", "stock", None, False),
    ],
)
async def test_market_dictionary_units_are_sdk_and_explicit_stock_daily_scoped(
    sdk, sdk_version, asset_type, frequency, applied
):
    from app.research_web.asset_history import normalize_raw_rows

    package, calls, _ = sdk
    package.__version__ = sdk_version
    rows = [
        {
            "asset": "600000.SH",
            "date": "2026-10-20",
            "open": 10,
            "high": 12,
            "low": 9,
            "close": 11,
            "vol": 100,
            "volume": 100,
            "amount": 1100,
        }
    ]

    def market(**kwargs):
        calls.append(("bars", kwargs))
        return rows

    package.get_market_data = market
    parameters = {
        "asset": "600000.SH",
        "adjustment": "none",
        "start_date": "2026-10-01",
        "end_date": "2026-10-20",
    }
    if asset_type is not None:
        parameters["asset_type"] = asset_type
    if frequency is not None:
        parameters["frequency"] = frequency
    result = await provider.fetch(
        BusinessQuery(capability="market_bars", source="tinysoft", parameters=parameters),
        token="synthetic-token",
    )
    assert result.status == "complete"
    assert result.rows == rows and json.loads(result.raw[0]) == rows
    assert len(calls) == 1 and calls[0][0] == "bars"
    assert result.fields["vol"] == {"unit": "share" if applied else None, "currency": None}

    assert result.fields["volume"] == {"unit": None, "currency": None}
    assert result.fields["amount"] == {"unit": "元" if applied else None, "currency": None}
    assert all(
        result.fields[name] == {"unit": None, "currency": None}
        for name in ("open", "high", "low", "close")
    )
    evidence = result.metadata["field_dictionary_evidence"]
    assert evidence["contract_version"] == "tinysoft-stock-daily-fields-v1"
    assert evidence["observed_sdk_version"] == "0.5.2"
    assert (
        evidence["dictionary_sha256"]
        == "27df9e431be417c522e65151179dcc476822f38e792f8ea497bd19733ac4d829"
    )
    assert evidence["method"] == "markettable_columns" and evidence["applied"] is applied
    assert evidence["price_currency_verified"] is False
    with pytest.raises(StoreError) as error:
        normalize_raw_rows(
            rows, "600000.SH", {"start_date": "2026-10-01", "end_date": "2026-10-20"}, result.fields
        )
    assert error.value.code == "history_unit_unverified"


def test_volume_dictionary_does_not_restore_tinysoft_canonical_warehouse_bridge(
    tmp_path, monkeypatch
):
    from app.research_web.datahub.research_warehouse import ResearchWarehouse

    warehouse = ResearchWarehouse(tmp_path, keyring=object())
    monkeypatch.setattr(warehouse, "_profile", lambda: {"enabled": True, "id": "memory"})
    request = BusinessQuery(
        capability="market_bars",
        source="tinysoft",
        parameters={
            "asset": "600000.SH",
            "asset_type": "stock",
            "frequency": "daily",
            "adjustment": "none",
            "start_date": "2026-10-01",
            "end_date": "2026-10-20",
        },
    )
    assert warehouse._bridge(request, "tinysoft", "a" * 64) is None


@pytest.mark.asyncio
async def test_stock_label_cannot_apply_volume_units_to_index_identity(sdk):
    package, _, _ = sdk
    package.__version__ = "0.5.2"
    package.get_market_data = lambda **_: [
        {"date": "2026-10-20", "vol": 100, "amount": 1100, "close": 10}
    ]
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="tinysoft",
            parameters={
                "asset": "000001.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "none",
                "start_date": "2026-10-01",
                "end_date": "2026-10-20",
            },
        ),
        token="synthetic-token",
    )
    assert result.fields["vol"] == {"unit": None, "currency": None}
    assert result.metadata["field_dictionary_evidence"]["applied"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "identity,applied",
    [
        ({"代码": "SH510050"}, False),
        ({"asset": "600000.SH", "code": "000001.SZ"}, False),
        ({}, True),
        ({"代码": None}, False),
        ({"asset": "600000.SH", "代码": "SH600000"}, True),
    ],
)
async def test_stock_units_require_every_returned_identity_to_match_request(sdk, identity, applied):
    package, _, _ = sdk
    package.__version__ = "0.5.2"
    original = [{"date": "2026-10-20", "vol": 100, "amount": 1100, **identity}]
    package.get_market_data = lambda **_: original
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="tinysoft",
            parameters={
                "asset": "600000.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "none",
                "start_date": "2026-10-01",
                "end_date": "2026-10-20",
            },
        ),
        token="synthetic-token",
    )
    assert result.rows == original and json.loads(result.raw[0]) == original
    assert result.metadata["field_dictionary_evidence"]["applied"] is applied
    if not identity:
        assert (
            result.metadata["field_dictionary_evidence"]["identity_basis"]
            == "single_security_request"
        )
        assert result.metadata["field_dictionary_evidence"]["response_identity_observed"] is False
        assert not any(
            key in result.rows[0] for key in ("asset", "code", "stock_code", "证券代码", "代码")
        )
    elif applied:
        assert result.metadata["field_dictionary_evidence"]["identity_basis"] == "row_aliases"
    assert result.fields["vol"] == {"unit": "share" if applied else None, "currency": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("shared", [False, True], ids=["legacy", "shared-quote"])
async def test_stock_snapshot_native_volume_has_verified_dictionary_units(sdk, shared):
    package, calls, _ = sdk
    package.__version__ = "0.5.2"
    # Synthetic fixture matching the separately archived live field layout.
    rows = [
        {
            "代码": "SH603986",
            "时间": "2026-10-23",
            "close": 292,
            "vol": 46027129,
            "amount": 12917512995,
        }
    ]

    def market(**kwargs):
        assert kwargs["fields"] is None
        calls.append(("market", kwargs))
        return rows

    package.get_market_data = market
    request = (
        stock_quote_query(["603986.SH"], source="tinysoft")
        if shared
        else BusinessQuery(
            capability="market_snapshot",
            source="tinysoft",
            parameters={"assets": ["603986.SH"], "asset_type": "stock"},
        )
    )
    result = await provider.fetch(request, token="synthetic-token")
    assert result.status == "complete"
    assert result.fields["vol"] == {"unit": "share", "currency": None}
    assert result.fields["amount"] == {"unit": "元", "currency": None}
    assert result.fields["close"] == {"unit": None, "currency": None}
    assert result.rows == rows and json.loads(result.raw[0]) == rows
    assert len(calls) == 1 and calls[0][1]["cycle"] == "day"
    evidence = result.metadata["field_dictionary_evidence"]
    assert evidence["contract_version"] == "tinysoft-stock-daily-snapshot-fields-v1"
    assert (
        evidence["dictionary_sha256"]
        == "458a5aaf5495d776d9391ac246daa360808fe2ce5c35be057e235451b28b8705"
    )
    assert evidence["applied"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sdk_version,asset_type,asset,identity,field,expected",
    [
        ("0.5.2", "stock", "603986.SH", None, "vol", "share"),
        ("0.5.1", "stock", "603986.SH", "SH603986", "vol", None),
        (None, "stock", "603986.SH", "SH603986", "vol", None),
        ("0.5.2", None, "603986.SH", "SH603986", "vol", None),
        ("0.5.2", "etf", "603986.SH", "SH603986", "vol", None),
        ("0.5.2", "index", "000001.SH", "SH000001", "vol", None),
        ("0.5.2", "stock", "603986.SH", "SZ000001", "vol", None),
        ("0.5.2", "stock", "833000.BJ", "BJ833000", "vol", None),
        ("0.5.2", "stock", "603986.SH", "SH603986", "volume", None),
    ],
)
async def test_snapshot_unit_scope_does_not_guess_aliases_or_identity(
    sdk, sdk_version, asset_type, asset, identity, field, expected
):
    package, calls, _ = sdk
    if sdk_version is not None:
        package.__version__ = sdk_version
    rows = [{"时间": "2026-10-23", field: 0}]
    if identity is not None:
        rows[0]["代码"] = identity
    package.get_market_data = lambda **kw: (calls.append(("market", kw)) or rows)
    parameters = {"assets": [asset]}
    if asset_type is not None:
        parameters["asset_type"] = asset_type
    result = await provider.fetch(
        BusinessQuery(capability="market_snapshot", source="tinysoft", parameters=parameters),
        token="synthetic-token",
    )
    assert result.fields[field] == {"unit": expected, "currency": None}
    assert result.rows == rows and result.rows[0][field] == 0
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_snapshot_units_cross_real_broker_and_keep_old_frozen_bytes(
    tmp_path, monkeypatch, sdk
):
    from app.research_web.asset_routes import ObservationRequest
    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.datahub import catalog

    package, calls, _ = sdk
    rows = [
        {
            "代码": "SH603986",
            "时间": "2026-10-23",
            "close": 292,
            "vol": 46027129,
            "amount": 12917512995,
        }
    ]
    package.get_market_data = lambda **kw: (calls.append(("market", kw)) or rows)
    monkeypatch.setattr(catalog, "_dependency_status", lambda *_a: (True, None))
    store = Store(tmp_path)
    sid = store.create("claw", "synthetic quote unit regression")["id"]
    hub = DataHub(store)
    status = {"configured": True, "secret_configured": True}
    monkeypatch.setattr(hub.connections, "statuses", lambda: {"tinysoft": dict(status)})
    monkeypatch.setattr(hub.connections, "source_status", lambda _s: dict(status))
    monkeypatch.setattr(hub.connections, "configuration_revision", lambda _s: "synthetic-v1")
    monkeypatch.setattr(hub.connections, "read_source_secret", lambda _s: "synthetic-token")
    workspace = AssetWorkspace(SimpleNamespace(store=store, datahub=hub, notify=lambda: None))
    try:
        package.__version__ = "0.5.1"
        observation = await workspace.create_observation(
            ObservationRequest(
                session_id=sid,
                asset="603986.SH",
                asset_type="stock",
                source="tinysoft",
                sections=["overview"],
            ),
            "quote-unit-observation",
        )
        await asyncio.gather(*list(workspace.tasks.values()))
        old = workspace.observation(observation["id"])["blocks"]["overview"]["dataset"]
        assert old["fields"]["vol"]["unit"] is None
        manifest = tmp_path / ".control" / "snapshots" / sid / old["dataset_id"] / "manifest.json"
        old_bytes = manifest.read_bytes()
        old_rows = hub.snapshots.read(sid, old["dataset_id"], "rows.json")
        package.__version__ = "0.5.2"
        await workspace.refresh_block(observation["id"], "overview", "quote-unit-refresh")
        await asyncio.gather(*list(workspace.tasks.values()))
        fresh = workspace.observation(observation["id"])["blocks"]["overview"]["dataset"]
        assert fresh["provider"] == "tinysoft" and fresh["fields"]["vol"]["unit"] == "share"
        assert fresh["fields"]["amount"]["unit"] == "元"
        assert fresh["dataset_id"] != old["dataset_id"] and len(calls) == 2
        assert manifest.read_bytes() == old_bytes
        assert hub.snapshots.read(sid, old["dataset_id"], "rows.json") == old_rows
    finally:
        await workspace.close()
        await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("cycle", ["1m", "5m", "15m", "30m", "60m", "120m"])
@pytest.mark.parametrize("mode", ["none", "qfq", "hfq"])
async def test_minute_k_real_workspace_broker_provider_and_cache_isolation(
    tmp_path, monkeypatch, sdk, cycle, mode
):
    """Replace only SDK/network credentials; keep actual authorization and snapshots."""
    from app.research_web.asset_routes import ObservationRequest
    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.datahub import catalog
    from app.research_web.datahub.intraday_contract import DEFINITIONS

    package, calls, _ = sdk
    package.__version__ = "0.5.2"
    package.list_market_fields = lambda **kw: DEFINITIONS

    def market(**kw):
        calls.append(("minute-market", kw))
        base = {
            "代码": kw["code"],
            "时间": "2026-10-23",
            "open": 10,
            "high": 12,
            "low": 9,
            "close": 11,
            "vol": 100,
            "amount": 1100,
        }
        if kw["cycle"] != "day":
            assert kw["cycle"] == cycle and kw["rate"] == "不复权"
            return [
                {
                    **base,
                    "时间": "2026-10-23 11:30:00",
                    "sectional_yclose": 10,
                    "sectional_vol": 100,
                    "sectional_amount": 1100,
                }
            ]
        return [base]

    def factors(**kw):
        days = kw["date"] if isinstance(kw["date"], list) else [kw["date"]]
        return [
            {
                "代码": "SZ000001",
                "截止日": day.replace("-", ""),
                "上市日期": "2020-01-02",
                "复权因子": 1 if day == "2020-01-02" else 2,
            }
            for day in days
        ]

    package.get_factor_data = factors
    package.get_market_data = market
    monkeypatch.setattr(catalog, "_dependency_status", lambda *_: (True, None))
    store = Store(tmp_path)
    sid = store.create("fingpt", "synthetic minute k")["id"]
    hub = DataHub(store)
    status = {"configured": True, "secret_configured": True}
    monkeypatch.setattr(hub.connections, "statuses", lambda: {"tinysoft": status})
    monkeypatch.setattr(hub.connections, "source_status", lambda _: dict(status))
    monkeypatch.setattr(hub.connections, "configuration_revision", lambda _: "synthetic-v1")
    monkeypatch.setattr(hub.connections, "read_source_secret", lambda _: "synthetic-token")
    workspace = AssetWorkspace(SimpleNamespace(store=store, datahub=hub, notify=lambda: None))
    try:
        observation = await workspace.create_observation(
            ObservationRequest(
                session_id=sid,
                asset="000001.SZ",
                asset_type="stock",
                source="tinysoft",
                sections=["overview"],
            ),
            "synthetic-minute-k",
        )
        await asyncio.gather(*list(workspace.tasks.values()))
        first, second = await asyncio.gather(
            workspace.minute_k.load(observation["id"], cycle, mode),
            workspace.minute_k.load(observation["id"], cycle, mode),
        )
        assert first == second and first["rows"][0]["date"] == "2026-10-23T11:30:00+08:00"
        frozen = hub.snapshots.detail(sid, first["dataset_id"])
        assert frozen["snapshot_kind"] == "asset_history"
        assert frozen["asset_history"]["canonical_version"] == "asset-minute-k-v1"
        assert frozen["fields"]["volume"]["unit"] == "share"
        assert first["rows"][0]["close"] == (22 if mode == "hfq" else 11)
        assert first["rows"][0]["volume"] == 100
        assert not workspace.tasks
        # Ordinary Provider queries must not reuse normalized derived rows.
        request = BusinessQuery.model_validate(frozen["query"])
        ordinary = await hub.query(
            sid,
            "ordinary-minute-query",
            request.model_copy(
                update={
                    "refresh": False,
                    "parameters": {**request.parameters, "adjustment": "none"},
                }
            ),
        )
        native = json.loads(hub.snapshots.read(sid, ordinary["dataset_id"], "rows.json"))
        assert "时间" in native[0] and "date" not in native[0]
        first["rows"].clear()
        assert len((await workspace.minute_k.load(observation["id"], cycle, mode))["rows"]) == 1

        def deny(*_args):
            raise StoreError("Synthetic frozen capability", "plugin_runtime_frozen", 409)

        hub.admission = deny
        with pytest.raises(StoreError, match="Synthetic frozen"):
            await workspace.minute_k.load(observation["id"], cycle, mode)
    finally:
        await workspace.close()
        await hub.close()


@pytest.mark.asyncio
async def test_tinysoft_coalesces_concurrent_same_requests_and_queues_distinct_ones(sdk):
    package, calls, _ = sdk
    provider.clear_short_cache()
    first_entered = threading.Event()
    release_first = threading.Event()

    def slow_market(**kw):
        calls.append(("market", kw))
        if kw.get("code") == "SZ000858":
            first_entered.set()
            release_first.wait(timeout=1.5)
        return [
            {
                "代码": kw.get("code"),
                "时间": "2026-12-09",
                "open": 76.5,
                "high": 77.2,
                "low": 76.3,
                "close": 77.0,
                "vol": 120000,
                "amount": 9240000,
            }
        ]

    package.get_market_data = slow_market
    q_a = BusinessQuery(
        capability="market_snapshot",
        source="tinysoft",
        parameters={"assets": ["000858.SZ"], "asset_type": "stock"},
    )
    q_b = BusinessQuery(
        capability="market_snapshot",
        source="tinysoft",
        parameters={"assets": ["600519.SH"], "asset_type": "stock"},
    )
    t1 = asyncio.create_task(provider.fetch(q_a, token="synthetic-token"))
    for _ in range(100):
        if first_entered.is_set():
            break
        await asyncio.sleep(0.005)
    assert first_entered.is_set()
    # Second identical request coalesces; distinct request queues behind healthy worker.
    t2 = asyncio.create_task(provider.fetch(q_a, token="synthetic-token"))
    t3 = asyncio.create_task(provider.fetch(q_b, token="synthetic-token"))
    await asyncio.sleep(0.03)
    release_first.set()
    r1, r2, r3 = await asyncio.gather(t1, t2, t3)
    assert r1.status == "complete"
    assert r2.status == "complete"
    assert r3.status == "complete"
    market_codes = [kw.get("code") for op, kw in calls if op == "market"]
    assert market_codes.count("SZ000858") == 1
    assert market_codes.count("SH600519") == 1
    # Immediate follow-up hits 3s short cache without another SDK call.
    r4 = await provider.fetch(q_a, token="synthetic-token")
    assert r4.status == "complete"
    assert [kw.get("code") for op, kw in calls if op == "market"].count("SZ000858") == 1


def test_exchange_etf_and_bond_task_contracts_route_to_market_capabilities():
    from app.research_web.datahub.task_contracts import business_query

    _, etf_ts = business_query(
        "get_fund_quote",
        {
            "request_id": "test-etf-ts",
            "windcode": "510300.SH",
            "begin": "2026-12-09 09:25:00",
            "end": "2026-12-09 15:00:00",
        },
    )
    assert etf_ts.capability == "market_intraday"
    assert etf_ts.parameters["asset"] == "510300.SH"
    assert etf_ts.parameters["asset_type"] == "etf"

    _, etf_5m = business_query(
        "get_fund_kline",
        {
            "request_id": "test-etf-5m",
            "windcode": "510300.SH",
            "start_date": "2026-12-01",
            "end_date": "2026-12-09",
            "period": "5m",
        },
    )
    assert etf_5m.capability == "market_bars"
    assert etf_5m.parameters["frequency"] == "5m"
    assert etf_5m.parameters["asset_type"] == "etf"

    _, bond_day = business_query(
        "get_bond_market_data",
        {
            "request_id": "test-bond-day",
            "asset": "113052.SH",
            "start_date": "2026-11-01",
            "end_date": "2026-12-09",
        },
    )
    assert bond_day.capability == "market_bars"
    assert bond_day.parameters["asset"] == "113052.SH"
    assert bond_day.parameters["asset_type"] == "bond"
