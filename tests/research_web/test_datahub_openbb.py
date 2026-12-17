"""OpenBB stays a fixed, separately installed SDK behind the DataHub boundary."""

import asyncio
import json
import subprocess
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.research_web.datahub import BusinessQuery, DataHub, providers_openbb
from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.providers import ProviderError, Result
from app.research_web.store import Store


def arguments(**overrides):
    value = {
        "params": {"symbol": "AAPL", "provider": "nasdaq"},
        "query": {"start_date": "2026-11-20", "end_date": "2026-11-25"},
    }
    value.update(overrides)
    return json.dumps(value)


def query(**parameters):
    return BusinessQuery(
        capability="external_data",
        source="openbb",
        purpose="display",
        parameters={"dataset": "equity_daily", "arguments_json": arguments(), **parameters},
    )


def payload(status="snapshot", rows=None):
    result = Result(
        rows=[{"date": "2026-11-25", "close": 355.58}] if rows is None else rows,
        raw=[b"date,close\n2026-11-25,355.58\n"],
        status=status,
        provider_id="openbb",
        fields={"date": {"type": "date", "unit": "date"}},
        metadata={"schema_version": providers_openbb.CONTRACT},
    )
    encoded = asdict(result)
    encoded["raw"] = ["ZGF0ZSxjbG9zZQoyMDI2LTExLTI1LDM1NS41OAo="]
    return encoded


def test_fixed_arguments_reject_unreviewed_sdk_inputs():
    for value in (
        '{"params": {"symbol": "AAPL", "provider": "arbitrary"}}',
        '{"params": {"symbol": "AAPL", "provider": "nasdaq"}, "body": {}}',
        (
            '{"params": {"symbol": "AAPL; rm -rf /", "provider": "nasdaq"},'
            ' "query": {"start_date": "2026-11-20", "end_date": "2026-11-25"}}'
        ),
        (
            '{"params": {"symbol": "AAPL", "provider": "nasdaq"},'
            ' "query": {"start_date": "2026-11-25", "end_date": "2026-11-20"}}'
        ),
        (
            '{"params": {"symbol": "AAPL", "provider": "nasdaq"},'
            ' "query": {"start_date": "2026-11-20", "end_date": "2026-11-25"},'
            ' "headers": {"x": "y"}}'
        ),
    ):
        with pytest.raises(ProviderError):
            providers_openbb._arguments(value)


def test_fixed_arguments_accept_the_reviewed_contract():
    assert providers_openbb._arguments(arguments()) == {
        "symbol": "AAPL",
        "provider": "nasdaq",
        "period": "annual",
        "limit": 4,
        "start": "2026-11-20",
        "end": "2026-11-25",
    }


def test_optional_statement_gaps_preserve_periods_but_reject_infinite_or_invalid_keys():
    record = {"symbol": "AAPL", "period_ending": "2026-09-26", "intangible_assets": float("nan")}
    frame = SimpleNamespace(to_csv=lambda **kw: "", to_dict=lambda **kw: [record])
    output = SimpleNamespace(to_dataframe=lambda: SimpleNamespace(reset_index=lambda: frame))
    equity = SimpleNamespace(fundamental=SimpleNamespace(balance=lambda *args, **kw: output))
    sdk = SimpleNamespace(obb=SimpleNamespace(equity=equity))
    request = query(dataset="equity_balance", arguments_json=arguments(query={}))
    with patch.dict("sys.modules", {"openbb": sdk}):
        result = providers_openbb.invoke(request)
        assert result.rows == [dict(record, intangible_assets=None)]
        record["intangible_assets"] = float("inf")
        with pytest.raises(ProviderError, match="vendor_schema_invalid"):
            providers_openbb.invoke(request)
        record.update(intangible_assets=0, fiscal_year=float("nan"))
        with pytest.raises(ProviderError, match="vendor_schema_invalid"):
            providers_openbb.invoke(request)


def test_fundamental_arguments_use_fixed_period_and_limit():
    value = json.dumps({"params": {"symbol": "AAPL", "provider": "nasdaq"}})
    assert providers_openbb._arguments(value) == {
        "symbol": "AAPL",
        "provider": "nasdaq",
        "period": "annual",
        "limit": 4,
    }
    value = json.dumps(
        {"params": {"symbol": "AAPL", "provider": "nasdaq", "period": "quarter", "limit": 2}}
    )
    assert providers_openbb._arguments(value)["period"] == "quarter"
    assert providers_openbb._arguments(value)["limit"] == 2
    for invalid in (
        {"period": "monthly"},
        {"limit": 0},
        {"limit": 21},
        {"limit": True},
        {"period": "annual", "start_date": "2026-01-01"},
    ):
        with pytest.raises(ProviderError):
            providers_openbb._arguments(json.dumps({"params": {"symbol": "AAPL", **invalid}}))


def test_fundamental_datasets_are_reviewed_and_priced_by_the_contract():
    for dataset in ("equity_income", "equity_balance", "equity_cash", "equity_ratios"):
        assert dataset in providers_openbb.FUNDAMENTAL_DATASETS
        assert dataset in providers_openbb.DATASETS
    assert providers_openbb.PRICE_DATASET in providers_openbb.DATASETS
    assert "equity_snapshot" not in providers_openbb.DATASETS


def test_backtest_and_historical_semantics_are_rejected_before_start():
    with pytest.raises(ProviderError, match="openbb_historical_semantics_unsupported"):
        providers_openbb.validate(
            BusinessQuery(
                capability="external_data",
                source="openbb",
                parameters={"dataset": "equity_daily", "arguments_json": arguments()},
                purpose="backtest",
                as_of="2026-11-25T00:00:00+08:00",
            )
        )
    with pytest.raises(ProviderError, match="data_operation_unsupported"):
        providers_openbb.validate(
            BusinessQuery(
                capability="external_data",
                source="ext_fred",
                parameters={"dataset": "equity_daily", "arguments_json": arguments()},
            )
        )


def test_missing_interpreter_is_a_dependency_failure(monkeypatch):
    monkeypatch.setenv(providers_openbb.PYTHON_ENV, "/nonexistent/python")
    assert providers_openbb.interpreter() is None
    with pytest.raises(ProviderError, match="missing_dependency"):
        asyncio.run(providers_openbb.fetch(query()))


def test_worker_command_and_environment_are_fixed(monkeypatch, tmp_path):
    interpreter = tmp_path / "python"
    interpreter.write_text("#!/bin/sh\n")
    interpreter.chmod(0o755)
    monkeypatch.setenv(providers_openbb.PYTHON_ENV, str(interpreter))
    encoded = payload()
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"ok": True, "result": encoded}).encode(),
        )

    with patch("app.research_web.datahub.providers_openbb.subprocess.run", run):
        result = providers_openbb._invoke(query())

    command, kwargs = calls[0]
    assert command[1:] == ["-m", "app.research_web.datahub.public_worker", "openbb"]
    assert command[0] == str(interpreter)
    assert kwargs["timeout"] == providers_openbb.DEADLINE
    assert kwargs["env"]["HOME"] == kwargs["cwd"]
    assert kwargs["env"]["RESEARCH_PROJECT_ROOT"] == kwargs["cwd"]
    assert "OPENBB" not in kwargs["env"]
    assert result.provider_id == "openbb"
    assert result.rows == encoded["rows"]
    assert result.raw == [b"date,close\n2026-11-25,355.58\n"]


def test_deadline_and_malformed_output_fail_closed(monkeypatch, tmp_path):
    interpreter = tmp_path / "python"
    interpreter.write_text("#!/bin/sh\n")
    interpreter.chmod(0o755)
    monkeypatch.setenv(providers_openbb.PYTHON_ENV, str(interpreter))

    with (
        patch(
            "app.research_web.datahub.providers_openbb.subprocess.run",
            side_effect=subprocess.TimeoutExpired("openbb", providers_openbb.DEADLINE),
        ),
        pytest.raises(ProviderError, match="deadline"),
    ):
        providers_openbb._invoke(query())

    with (
        patch(
            "app.research_web.datahub.providers_openbb.subprocess.run",
            return_value=SimpleNamespace(
                returncode=0, stdout=b'{"ok": true, "result": {"rows": []}}'
            ),
        ),
        pytest.raises(ProviderError, match="vendor_schema_invalid"),
    ):
        providers_openbb._invoke(query())

    with (
        patch(
            "app.research_web.datahub.providers_openbb.subprocess.run",
            return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps({"ok": False, "code": "secret text"}).encode()
            ),
        ),
        pytest.raises(ProviderError, match="vendor_unreachable"),
    ):
        providers_openbb._invoke(query())


def test_catalog_exposes_openbb_only_when_the_interpreter_is_configured(monkeypatch):
    monkeypatch.setattr(providers_openbb, "interpreter", lambda: None)
    catalog = build_catalog(environ={})
    openbb = next(source for source in catalog["sources"] if source["id"] == "openbb")
    assert openbb["readiness"]["integration_state"] == "blocked_dependency"
    assert openbb["readiness"]["callable"] is False
    external = [
        binding
        for binding in catalog["bindings"]
        if binding["capability_id"] == "external_data" and binding["source_id"] == "openbb"
    ]
    assert len(external) == 1
    assert external[0]["datasets"] == [
        "equity_daily",
        "equity_income",
        "equity_balance",
        "equity_cash",
        "equity_ratios",
        "etf_top_holdings",
    ]

    monkeypatch.setattr(providers_openbb, "interpreter", lambda: "/opt/openbb/python")
    catalog = build_catalog(environ={})
    openbb = next(source for source in catalog["sources"] if source["id"] == "openbb")
    assert openbb["readiness"]["integration_state"] == "ready"
    assert openbb["readiness"]["callable"] is True
    external = [
        binding
        for binding in catalog["bindings"]
        if binding["capability_id"] == "external_data" and binding["source_id"] == "openbb"
    ]
    assert len(external) == 1
    assert external[0]["datasets"] == [
        "equity_daily",
        "equity_income",
        "equity_balance",
        "equity_cash",
        "equity_ratios",
        "etf_top_holdings",
    ]
    assert external[0]["implemented"] is True


@pytest.mark.asyncio
async def test_end_to_end_query_publishes_a_source_qualified_snapshot(monkeypatch, tmp_path):
    interpreter = tmp_path / "python"
    interpreter.write_text("#!/bin/sh\n")
    interpreter.chmod(0o755)
    monkeypatch.setenv(providers_openbb.PYTHON_ENV, str(interpreter))
    encoded = payload()

    with patch(
        "app.research_web.datahub.providers_openbb.subprocess.run",
        return_value=SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"ok": True, "result": encoded}).encode(),
        ),
    ):
        store = Store(tmp_path / "store")
        sid = store.create("claw", "test")["id"]
        hub = DataHub(store)
        try:
            result = await hub.query(sid, "openbb-1", query())
            snapshots = hub.list(sid)
        finally:
            await hub.close()

    assert result["status"] == "snapshot"
    assert result["data_success"] is True
    assert result["status"] == "snapshot"
    assert result["attempted_sources"] == [
        {"source": "openbb", "status": "selected", "reason": None}
    ]
    assert len(snapshots) == 1
    assert snapshots[0]["provider"] == "openbb"
    assert snapshots[0]["row_count"] == 1


@pytest.mark.asyncio
async def test_broker_rejects_dataset_outside_the_fixed_contract(monkeypatch, tmp_path):
    monkeypatch.setenv(providers_openbb.PYTHON_ENV, "/opt/openbb/python")
    store = Store(tmp_path)
    sid = store.create("claw", "test")["id"]
    hub = DataHub(store)
    try:
        with pytest.raises(ProviderError, match="data_operation_unsupported"):
            await hub.query(
                sid,
                "openbb-2",
                BusinessQuery(
                    capability="external_data",
                    source="openbb",
                    parameters={"dataset": "arbitrary"},
                ),
            )
    finally:
        await hub.close()


def test_etf_reference_is_explicit_and_has_no_index_weights():
    from app.research_web.datahub.task_contracts import business_query

    args = {
        "request_id": "ref",
        "index": "NDX.GI",
        "fund": "QQQ",
        "view": "etf_reference",
        "page_size": 1,
    }
    _, q = business_query("get_index_constituents", args)
    assert q.source == "openbb" and q.parameters["dataset"] == "etf_top_holdings"
    providers_openbb.validate(q)
    params = providers_openbb._etf_arguments(q)
    output = SimpleNamespace(
        results=[
            SimpleNamespace(symbol="AAPL", name="Apple", weight=0.08),
            SimpleNamespace(symbol=None, name="Cash", weight=None),
        ]
    )
    result = providers_openbb._etf_reference(params, output)
    assert result.rows[0]["fund_weight"] == 0.08 and "weight" not in result.rows[0]
    assert result.metadata["has_more"] and not result.metadata["complete_portfolio"]
    assert not result.metadata["formal_backtest_eligible"]
    assert (
        providers_openbb._etf_reference({**params, "page": 2}, output).rows[0]["holding_name"]
        == "Cash"
    )
    for override in (
        {"index": "NASDAQ"},
        {"fund": "SPY"},
        {"as_of": "20241209"},
        {"view": "weights"},
    ):
        with pytest.raises(ValueError):
            business_query("get_index_constituents", {**args, **override})
    with pytest.raises(ProviderError):
        providers_openbb.validate(q.model_copy(update={"purpose": "backtest"}))
    output.results[1].weight = 0.95
    with pytest.raises(ProviderError, match="vendor_schema_invalid"):
        providers_openbb._etf_reference(params, output)
    output.results[1].weight = None
    output.results[0].weight = 8
    with pytest.raises(ProviderError):
        providers_openbb._etf_reference(params, output)


@pytest.mark.asyncio
async def test_etf_reference_broker_snapshot_is_scoped_to_session(tmp_path, monkeypatch):
    from app.research_web.datahub.task_contracts import business_query

    interpreter = tmp_path / "python"
    interpreter.write_text("#!/bin/sh\n")
    interpreter.chmod(0o755)
    monkeypatch.setenv(providers_openbb.PYTHON_ENV, str(interpreter))
    rid, request = business_query(
        "get_index_constituents",
        {"request_id": "ref", "index": "NDX.GI", "fund": "QQQ", "view": "etf_reference"},
    )
    store = Store(tmp_path / "store")
    sid = store.create("claw", "test")["id"]
    other = store.create("claw", "other")["id"]
    hub = DataHub(store)
    output = SimpleNamespace(results=[SimpleNamespace(symbol="AAPL", name="Apple", weight=0.08)])
    try:
        with patch("app.research_web.datahub.providers_openbb._invoke") as invoke:
            invoke.return_value = providers_openbb._etf_reference(
                providers_openbb._etf_arguments(request), output
            )
            result = await hub.query(sid, rid, request)
        assert result["data_success"] and result["status"] == "snapshot"
        assert hub.list(sid)[0]["provider"] == "openbb"
        assert not hub.list(other)
    finally:
        await hub.close()
