"""Offline contracts for vendor failures and batch isolation."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from data_layer.adapters.wind.wind_adapter import WindAdapter
from research_workbench_entrypoint.hot import HotError
from research_workbench_entrypoint.hot_manager import HotManager


class VendorFailure(Exception):
    pass


def test_batch_fields_are_local_and_consensus_is_strict():
    client = Mock()
    failure = VendorFailure("formula")
    client.execute_batch.side_effect = [[n, failure, 3, 4, 5, 6] for n in (1, 2, 3)]
    adapter = WindAdapter(client)
    rows = adapter.fetch_margin_trading(["A", "B"], "2026-01-05", "2026-01-05")
    assert rows.margin_balance.tolist() == [1, 2]
    assert rows.short_balance.isna().all()
    with pytest.raises(VendorFailure) as caught:
        adapter.fetch_consensus_estimates(["C"])
    assert caught.value is failure


def test_optional_excel_queries_degrade_on_vendor_error():
    client = Mock()
    client.heartbeat.side_effect = VendorFailure()
    client.execute_batch.side_effect = VendorFailure()
    client.execute_wsd.side_effect = VendorFailure()
    adapter = WindAdapter(client)
    assert not adapter.is_available()
    rows = adapter.fetch_index_quotes(["A"], names_by_code={"A": "fixture"})
    assert rows.name.tolist() == ["fixture"]
    assert rows.close.isna().all()
    client.execute_batch.side_effect = None
    client.execute_batch.return_value = [1] * len(adapter._DQ_FIELD_KEYS)
    adapter.fetch_daily_quotes(["A"], "2026-01-05", "2026-01-05")
    client.execute_wsd.assert_called_once()
    assert client.execute_batch.call_count == 2


@pytest.mark.parametrize("operation", ["read", "create"])
def test_credential_errors_do_not_expose_vendor_details(tmp_path: Path, operation: str):
    backend = Mock()
    manager = HotManager(tmp_path, tmp_path, backend)
    failure = VendorFailure("private fixture")
    if operation == "read":
        backend.get_password.side_effect = failure
        lookup = manager._secret
    else:
        backend.get_password.return_value = None
        backend.set_password.side_effect = failure
        lookup = manager._ensure_secret
    with pytest.raises(HotError, match="^hot_credentials_unavailable$") as caught:
        lookup("fixture")
    assert caught.value.__context__ is None
