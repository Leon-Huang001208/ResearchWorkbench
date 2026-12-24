from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.research_web.multiuser.accounts import Account
from app.research_web.system_business import business_snapshot_reader

ADMIN = Account("a", "private", "admin", True)
SOURCE = SimpleNamespace(tenant_id="a")


def reader(tasks, *, accounts=None, base=None, impact=None):
    return business_snapshot_reader(
        accounts or SimpleNamespace(get_user=lambda _: ADMIN),
        AsyncMock(return_value=base if base is not None else {}),
        impact or AsyncMock(return_value=SOURCE),
        Mock(return_value={"tasks": tasks}),
    )


def item(key, status="failed", stage="research"):
    return {
        "run_id": key,
        "stage": stage,
        "status": status,
        "responsible": "private",
        "technical": {"delivery_attempts": 17},
    }


class SystemBusinessCases:
    @pytest.mark.asyncio
    async def test_projection(self):
        tasks = [item("x"), item("y", "blocked_version"), item("z", stage="delivery")]
        before = deepcopy(tasks)
        result = await reader(tasks)("a")
        assert result == {
            "business": {
                "automation": {"count": 2, "state": "unknown"},
                "delivery": {"count": 1, "state": "failed"},
            }
        }
        assert tasks == before
        for status in (
            "blocked",
            "blocked_version",
            "action_required",
            "interrupted",
            "disconnected",
            "invalid",
            "incomplete",
        ):
            state = (
                "waiting"
                if status in ("blocked", "blocked_version", "action_required")
                else "unknown"
            )
            assert (await reader([item("x", status)])("a"))["business"]["automation"] == {
                "count": 1,
                "state": state,
            }

    @pytest.mark.asyncio
    async def test_scope(self):
        denied = AsyncMock()
        for other in (
            replace(ADMIN, id="b"),
            replace(ADMIN, role="user"),
            replace(ADMIN, enabled=False),
        ):
            with pytest.raises(PermissionError):
                await reader(
                    [],
                    accounts=SimpleNamespace(get_user=lambda _, account=other: account),
                    impact=denied,
                )("a")
            with pytest.raises(PermissionError):
                await reader(
                    [item("x")], accounts=SimpleNamespace(get_user=Mock(side_effect=[ADMIN, other]))
                )("a")
        denied.assert_not_awaited()
        with pytest.raises(PermissionError):
            await reader([], impact=AsyncMock(return_value=SimpleNamespace(tenant_id="b")))("a")

    @pytest.mark.asyncio
    async def test_freshness(self):
        impact = AsyncMock(
            side_effect=[SOURCE, PermissionError("private"), httpx.ConnectError("private"), None]
        )
        base = {"environment": "testing"}
        read = reader([item("x")], base=base, impact=impact)
        assert "business" in await read("a")
        with pytest.raises(PermissionError):
            await read("a")
        for _ in range(2):
            assert await read("a") == {"environment": "testing"}
        assert base == {"environment": "testing"} and impact.await_count == 4

    @pytest.mark.asyncio
    async def test_explicit_observation(self):
        base = {
            "business": {"automation": {"state": "delayed", "depends_on": ["service.scheduler"]}}
        }
        before = deepcopy(base)
        result = await reader([item("x"), item("y", stage="delivery")], base=base)("a")
        assert (
            result["business"]["automation"] == before["business"]["automation"] and base == before
        )
        assert result["business"]["delivery"]["count"] == 1
        assert await reader([])("a") == {}

    @pytest.mark.asyncio
    async def test_malformed(self):
        for tasks in ([item("x"), item("x")], [item(" ")], [item("x", stage="other")], None):
            with pytest.raises(RuntimeError, match="invalid_impact_projection"):
                await reader(tasks)("a")
