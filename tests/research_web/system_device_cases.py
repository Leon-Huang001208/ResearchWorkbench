import asyncio
import sqlite3
import time
from dataclasses import replace
from unittest.mock import Mock

import pytest

from app.research_web.mcp_facade.harness import HarnessTokenInfo
from app.research_web.multiuser.data_bridge import (
    LocalDataBridgeBroker,
    _DeviceBridgeState,
    _PendingJob,
)
from app.research_web.multiuser.system_device import DevicePolicy, observe_devices

TOKEN = HarnessTokenInfo(
    "grant-private", "a", "secret-label", "secret-prefix", (), 1, None, None, False
)


def fixture():
    broker = LocalDataBridgeBroker()
    dev = _DeviceBridgeState(
        "unit",
        grant_id=TOKEN.id,
        connected=True,
        last_seen_monotonic=time.monotonic(),
        sources=("wind",),
    )
    broker._state_unlocked("a").devices["unit"] = dev
    return broker, dev


def approved(binding):
    return DevicePolicy(
        binding, "approved", False, False, True, True, True, True, True, True, "wind"
    )


async def observe(broker, tokens=(TOKEN,), policy=approved):
    async def read(binding):
        assert not broker._lock.locked()
        return policy(binding)

    return await observe_devices(
        broker, "a", list_tokens=lambda user: list(tokens), read_policy=read
    )


class SystemDeviceCases:
    def test_capability_evidence(self):
        broker, dev = fixture()

        def check(**changes):
            bridge, assessments = asyncio.run(
                observe(broker, policy=lambda b: replace(approved(b), **changes))
            )
            assert (
                bridge["connected"]
                and "private" not in repr((bridge, assessments))
                and "secret" not in repr((bridge, assessments))
            )
            return assessments["unit"]

        assert check() == {
            "grant": "approved",
            "busy": False,
            "maintenance": False,
            "capable": True,
        }
        for key in (
            "service_ready",
            "licensed",
            "compatible",
            "session_ready",
            "location_allowed",
            "task_allowed",
        ):
            assert check(**{key: False})["capable"] is False
            assert check(**{key: 1})["capable"] is None
        assert check(busy=True)["busy"] is True
        assert check(maintenance=True)["maintenance"] is True
        assert check(approval="pending") == {"grant": "pending"}
        dev.sources = ()
        assert check()["capable"] is False

    def test_grant_recheck(self):
        broker, _ = fixture()
        for tokens, expected in [
            ([], {}),
            ([TOKEN, TOKEN], {}),
            ([replace(TOKEN, revoked=True)], {"grant": "revoked"}),
            ([replace(TOKEN, expires_at=1)], {"grant": "revoked"}),
            ([replace(TOKEN, expires_at=float("nan"))], {}),
        ]:
            assert asyncio.run(observe(broker, tokens))[1]["unit"] == expected
        assert asyncio.run(observe(broker, policy=lambda b: None))[1]["unit"] == {}
        with pytest.raises(PermissionError):
            asyncio.run(observe(broker, [replace(TOKEN, user_id="b")]))
        with pytest.raises(PermissionError):
            asyncio.run(observe(broker, policy=lambda b: approved(replace(b, user_id="b"))))

    def test_connection_change(self):
        for key, value in [
            ("generation", object()),
            ("grant_id", "other"),
            ("sources", ()),
            ("reports_mounted", True),
        ]:
            broker, dev = fixture()

            def change(binding, device=dev, attr=key, new=value):
                setattr(device, attr, new)
                return approved(binding)

            bridge, assessments = asyncio.run(observe(broker, policy=change))
            assert bridge["connected"] and assessments == {}

    def test_no_prune_or_mutation(self, monkeypatch):
        broker, dev = fixture()
        dev.last_seen_monotonic = -1000
        prune = Mock(side_effect=AssertionError("must not prune"))
        monkeypatch.setattr(broker, "_prune_expired_unlocked", prune)

        async def run():
            job = _PendingJob("pending", {}, asyncio.get_running_loop().create_future())
            dev.queue.append(job)
            before = vars(dev).copy()
            for _ in range(2):
                bridge, _ = await observe(broker)
                assert not bridge["connected"]
            assert (
                vars(dev) == before
                and list(dev.queue) == [job]
                and not job.future.done()
                and not job.confirmed
            )
            prune.assert_not_called()
            assert await observe_devices(broker, "b", list_tokens=prune, read_policy=prune) == (
                {},
                {},
            )
            assert set(broker._users) == {"a"}

        asyncio.run(run())

    def test_account_store_failure(self):
        broker, _ = fixture()

        async def read(binding):
            return approved(binding)

        with pytest.raises(RuntimeError, match="^device_evidence_unavailable$"):
            asyncio.run(
                observe_devices(
                    broker,
                    "a",
                    read_policy=read,
                    list_tokens=Mock(side_effect=sqlite3.OperationalError("private")),
                )
            )
