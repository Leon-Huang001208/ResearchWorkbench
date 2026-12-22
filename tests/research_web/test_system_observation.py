import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from app.research_web.local_store import WORKDISK_UUID, WorkDiskStatus
from app.research_web.service_diagnostics import ServiceProbe
from app.research_web.system_observation import (
    Observation,
    environment_from_launch,
    snapshot_reader,
)

DISK = WorkDiskStatus(
    "/Volumes/WorkDisk/private",
    True,
    True,
    True,
    WORKDISK_UUID,
    "apfs",
    "/Volumes/WorkDisk",
    100,
    0,
    True,
)
WEB = ServiceProbe(
    "web", 8088, "valid", "alive", "owned", "listening", "passed", True, 123, ("private",)
)


def project(**kwargs):
    return asyncio.run(snapshot_reader(AsyncMock(return_value=Observation("a", **kwargs)))("a"))


def test_environment_conflict():
    env = {
        "RWB_DEV_PREVIEW": "1",
        "RWB_DEV_PREVIEW_HOME": "/dev-home",
        "RESEARCH_HOME": "/dev-home",
        "RESEARCH_RUN_MODE": "web-prod",
    }
    assert environment_from_launch(env) == "development"
    assert environment_from_launch(env, "production") == "unknown"
    assert environment_from_launch({**env, "RESEARCH_HOME": "/other"}) == "unknown"
    assert (
        environment_from_launch(
            {"RESEARCH_RUN_MODE": "web-prod", "RWB_DEV_PREVIEW_WEB_PORT": "18088"}
        )
        == "unknown"
    )
    for mode in ("testing", "production", "sandbox", "development"):
        assert environment_from_launch({}, mode) == mode
    assert project(environment="private")["environment"] == "unknown"


def test_fresh_service_evidence_only():
    rt = replace(WEB, role="runtime", ready=False)
    assert project(probes=(WEB, rt))["services"] == {
        "web": {"ready": True},
        "runtime": {"ready": False},
    }
    for pair in ((WEB, WEB), (replace(WEB, ownership="foreign"),), (replace(WEB, ready=1),)):
        assert project(probes=pair)["services"] == {"web": {}}


def test_volume_identity_and_redaction():
    def zone(**changes):
        return project(warehouse=replace(DISK, **changes), reserve_bytes=1)["storage"]["warehouse"]

    assert zone() == {
        "mounted": True,
        "identity_verified": True,
        "free_bytes": 0,
        "reserve_bytes": 1,
    }
    assert zone(is_mount=False) == {"mounted": False}
    for patch in ({"filesystem_type": "other"}, {"volume_uuid": "other"}, {"mount_point": "/else"}):
        assert zone(**patch) == {"mounted": True, "identity_verified": False}
    for patch in (
        {"from_cache": True},
        {"verified": False},
        {"exists": False},
        {"volume_uuid": None},
        {"root": "/Volumes/WorkDisk/../other"},
        {"root": "/Volumes/WorkDisk2/private"},
        {"is_workdisk_required": False},
        {"free_bytes": True},
        {"free_bytes": 101},
    ):
        assert "free_bytes" not in zone(**patch)


def test_recheck_and_deny_cross_tenant():
    read = AsyncMock(side_effect=[Observation("a", warehouse=DISK), None, Observation("b")])
    snapshot = snapshot_reader(read)
    with pytest.raises(PermissionError):
        asyncio.run(snapshot(""))
    assert "storage" in asyncio.run(snapshot("a"))
    assert asyncio.run(snapshot("a")) == {}
    with pytest.raises(PermissionError):
        asyncio.run(snapshot("a"))
    assert read.await_count == 3


def test_gateway_observation_rechecks_primary_admin(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.research_web import system_observation as obs

    admin = SimpleNamespace(id="a", enabled=True, role="admin")
    accounts = SimpleNamespace(get_user=Mock(return_value=admin))
    monitor = obs.gateway_snapshot_reader(accounts, SimpleNamespace(primary_user_id="a"))
    monkeypatch.setenv("RWB_LOCAL_DATA_ROOT", DISK.root)
    verify = Mock(return_value=DISK)
    monkeypatch.setattr(obs, "verify_workdisk_root", verify)
    assert asyncio.run(monitor("b")) == {}
    verify.assert_not_called()
    assert asyncio.run(monitor("a"))["storage"]["warehouse"]["free_bytes"] == 0
    assert verify.call_args.kwargs["use_cache"] is False
    accounts.get_user.side_effect = [admin, SimpleNamespace(id="a", enabled=False, role="admin")]
    assert asyncio.run(monitor("a")) == {}
