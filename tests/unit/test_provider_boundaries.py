"""Offline contracts for vendor failures and batch isolation."""

import os
import subprocess
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest

from app.research_web.datahub.wind_client.wind_adapter import WindAdapter
from research_workbench_entrypoint import bootstrap, hot_manager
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


def test_daily_quotes_fall_back_without_wsd():
    client = Mock(spec=["execute_batch"])
    adapter = WindAdapter(client)
    client.execute_batch.return_value = [1] * len(adapter._DQ_FIELD_KEYS)
    rows = adapter.fetch_daily_quotes(["A"], "2026-01-05", "2026-01-05")
    client.execute_batch.assert_called_once()
    assert len(rows) == 1


@pytest.mark.skipif(os.name != "posix", reason="Hot native startup requires POSIX")
@pytest.mark.parametrize("timeout", [False, True])
def test_start_interrupt_reaps_worker(tmp_path: Path, timeout: bool):
    backend = Mock()
    backend.get_password.return_value = "fixture"
    manager = HotManager(tmp_path, tmp_path, backend)
    config = {
        "enabled": True,
        "database": {
            "mode": "external",
            "secretRef": "worker",
            "controllerUser": "controller",
            "controllerSecretRef": "controller",
        },
    }
    identity = {"projectRoot": str(tmp_path), "instanceId": "fixture"}
    child = Mock()
    child.poll.return_value = None
    if timeout:
        child.wait.side_effect = [subprocess.TimeoutExpired("fixture", 5), 0]
    interrupt = KeyboardInterrupt()
    with (
        patch.object(manager, "_state", return_value=None),
        patch.object(manager, "_config", return_value=config),
        patch.object(manager, "_runtime_mode", return_value="native"),
        patch.object(hot_manager, "_read", return_value=identity),
        patch.object(hot_manager, "_node", return_value="fixture"),
        patch.object(bootstrap, "native_python", return_value="fixture"),
        patch.object(subprocess, "Popen", return_value=child),
        patch.object(os, "set_blocking", side_effect=interrupt),
        pytest.raises(KeyboardInterrupt) as caught,
    ):
        manager._start()
    assert caught.value is interrupt
    expected = [call.poll(), call.terminate(), call.wait(timeout=5)]
    if timeout:
        expected.extend([call.kill(), call.wait(timeout=5)])
    assert child.method_calls[-len(expected) :] == expected
