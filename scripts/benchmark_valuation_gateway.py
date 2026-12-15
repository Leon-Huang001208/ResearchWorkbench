"""Small offline valuation comparison. Run with python -m scripts.benchmark_valuation_gateway.

No listener, vendor SDK or external target. One ASGI process, synthetic suppliers,
fixed waves and no retries. Latencies cover gateway requests, not a browser/network.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import os
import resource
import secrets
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI

ORIGIN = "http://127.0.0.1"
OBS = "/api/research/assets/observations"
BRIDGE = "/api/server/data-bridge/"
VALUATION = "/api/server/me/valuation/"
SYMBOL = "600000.SH"
DAY = "2026-12-11"
STAMP = DAY + "T08:00:00Z"
MEMBERS = ("reader1", "reader2", "reader3", "reader4")
MARKERS = {name: 815463000 + i for i, name in enumerate(MEMBERS)}


class InvalidSample(Exception):
    """Only fixed diagnostic labels, never response data or request headers."""


def require(condition: bool, label: str) -> None:
    if not condition:
        raise InvalidSample(label)


def check(response: httpx.Response, status: int = 200) -> None:
    require(
        response.status_code == status, f"{response.request.method} HTTP {response.status_code}"
    )


def latency(values: list[float]) -> dict:
    ordered = sorted(values)
    return {
        "n": len(values),
        **{
            f"p{p}_ms": round(ordered[math.ceil(len(values) * p / 100) - 1], 3)
            for p in (50, 95, 100)
            if values
        },
    }


async def benchmark(root: Path, rounds: int, report: dict) -> None:
    scenarios = [("admin", 0)] + [(m, n) for m in ("shared", "personal") for n in (1, 2, 4)]
    for mode, count in scenarios:
        result = {
            "mode": mode,
            "readers": count,
            "sampled_queued_peak": 0,
            "sampled_active_peak": 0,
            "failed_waves": 0,
        }
        report["scenarios"].append(result)
        directory = root / f"{mode}-{count}"
        directory.mkdir(mode=0o700)
        await scenario(directory, mode, MEMBERS[:count], rounds, result)


async def scenario(
    root: Path, mode: str, members: tuple[str, ...], rounds: int, result: dict
) -> None:
    from app.research_web import asset_routes, valuation
    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.multiuser.accounts import AccountStore
    from app.research_web.multiuser.gateway import COOKIE, _valuation_session, create_gateway
    from app.research_web.multiuser.runtime import Backend
    from app.research_web.store import Store
    from scripts.rwb_data_bridge import BRIDGE_CLIENT_VERSION

    server = root / "server"
    server.mkdir(mode=0o700)
    accounts = AccountStore(server)
    pages, users = {}, {}
    tokens: dict[str, dict[str, str]] = {}
    for name in ("admin", *MEMBERS):
        password = secrets.token_urlsafe(24)
        user = accounts.create_user(name, password, role="admin" if name == "admin" else "user")
        users[name] = user.id
        session, _ = accounts.login(name, password)
        pages[name] = {
            "Cookie": f"{COOKIE}={session}",
            "Origin": ORIGIN,
            "X-RWB-Page-User": user.id,
            "X-RWB-Valuation-Session": _valuation_session(session),
        }
    snapshot = valuation.SharedSnapshot(
        SYMBOL, "stock_valuation", DAY, STAMP, "synthetic", {"close": 0}
    )
    pilot = valuation.ValuationPilot()
    for n in MEMBERS:
        pilot.publish(
            valuation.SharedGrant(
                users[n],
                SYMBOL,
                snapshot.dataset,
                DAY,
                frozenset({"close"}),
                datetime.now(UTC) + timedelta(hours=1),
                snapshot,
            )
        )
    calls: Counter[str] = Counter()

    async def query(*args, **kwargs):
        calls["admin"] += 1
        return {"status": "complete", "dataset_id": "admin-marker"}

    async def backend_for(user_id):
        require(user_id == users["admin"], "ordinary user reached tenant proxy")
        return Backend(ORIGIN, "synthetic")

    store = Store(root / "admin")
    session_id = store.create("fingpt", "synthetic")["id"]
    pool = SimpleNamespace(
        primary_user_id=users["admin"],
        backend_for=backend_for,
        binding=SimpleNamespace(data_root=store.root),
    )
    workspace = AssetWorkspace(
        SimpleNamespace(store=store, datahub=SimpleNamespace(query=query), notify=lambda: None)
    )
    tenant = FastAPI()
    tenant.include_router(asset_routes.router)
    tenant.state.research = SimpleNamespace(asset_workspace=workspace)

    def local_client(app):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN, trust_env=False
        )

    async with contextlib.AsyncExitStack() as stack:
        upstream = await stack.enter_async_context(local_client(tenant))
        gateway = create_gateway(
            accounts,
            pool,
            origin=ORIGIN,
            upstream=upstream,
            mcp_enabled=True,
            valuation_pilot=pilot,
        )
        client = await stack.enter_async_context(local_client(gateway))
        broker = gateway.state.data_bridge
        observation = ""

        async def admin():
            nonlocal observation
            start = time.perf_counter()
            headers = {**pages["admin"], "Idempotency-Key": secrets.token_hex(12)}
            if observation:
                response = await client.post(
                    observation + "/blocks/valuation/refresh", headers=headers
                )
            else:
                response = await client.post(
                    OBS,
                    headers=headers,
                    json={
                        "session_id": session_id,
                        "asset": SYMBOL,
                        "asset_type": "stock",
                        "source": "wind",
                        "sections": ["valuation"],
                    },
                )
            check(response, 202)
            observation = OBS + "/" + response.json()["id"]
            await asyncio.gather(*tuple(workspace.tasks.values()))
            response = await client.get(observation, headers=pages["admin"])
            check(response)
            require(response.json()["dataset_ids"] == ["admin-marker"], "admin marker")
            return (time.perf_counter() - start) * 1000

        async def poll(name, wait):
            return await client.post(
                BRIDGE + "poll",
                headers=tokens[name],
                json={
                    "client_id": name + "-mac",
                    "client_version": BRIDGE_CLIENT_VERSION,
                    "sources": ["wind"],
                    "wait_seconds": wait,
                },
            )

        def queues():
            states = broker._users.values()
            return sum(len(s.queue) for s in states), sum(len(s.in_flight) for s in states)

        async def assistant(name):
            response = await poll(name, 3)
            check(response)
            job = response.json()
            require(job["query"] == valuation.personal_query(SYMBOL, "wind"), "unexpected query")
            sample()
            confirmed = await client.post(
                BRIDGE + "confirm",
                headers=tokens[name],
                json={"client_id": name + "-mac", "job_id": job["job_id"]},
            )
            check(confirmed)
            require(confirmed.json().get("ok") is True, "confirmation rejected")
            calls[name] += 1
            check(
                await client.post(
                    BRIDGE + "result",
                    headers=tokens[name],
                    json={
                        "client_id": name + "-mac",
                        "job_id": job["job_id"],
                        "ok": True,
                        "result": {
                            "fields": {"close": {"status": "ok", "value": MARKERS[name]}},
                            "data_date": None,
                            "collected_at": STAMP,
                        },
                    },
                )
            )

        async def reader(name, mode):
            start = time.perf_counter()
            if mode == "personal":
                response = await client.post(
                    VALUATION + mode, headers=pages[name], json={"symbol": SYMBOL, "source": "wind"}
                )
                expected = MARKERS[name]
            else:
                response = await client.get(
                    VALUATION + mode, headers=pages[name], params={"symbol": SYMBOL}
                )
                expected = 0
            elapsed = (time.perf_counter() - start) * 1000
            check(response)
            require(response.headers.get("cache-control") == "no-store", "cache policy")
            require(
                response.json()["fields"]["close"] == {"status": "ok", "value": expected},
                "reader marker",
            )
            require(
                "admin-marker" not in response.text
                and not any(
                    str(marker) in response.text
                    for marker in MARKERS.values()
                    if marker != expected
                ),
                "foreign marker",
            )
            return elapsed

        await admin()
        require(calls == {"admin": 1}, "admin positive control")
        calls.clear()
        result["admin_positive_control"] = 1
        for name in MEMBERS:
            response = await client.post(
                "/api/server/me/mcp-tokens", headers=pages[name], json={"label": "synthetic"}
            )
            check(response, 201)
            tokens[name] = {"Authorization": f"Bearer {response.json()['token']}"}
            pilot.allow_personal(
                users[name], response.json()["item"]["id"], datetime.now(UTC) + timedelta(hours=1)
            )
            check(await poll(name, 0), 204)

        def sample():
            queued, active = queues()
            result["sampled_queued_peak"] = max(result["sampled_queued_peak"], queued)
            result["sampled_active_peak"] = max(result["sampled_active_peak"], active)

        async def monitor():
            while True:
                sample()
                await asyncio.sleep(0.001)

        admins: list[float] = []
        readers: list[float] = []
        before = resource.getrusage(resource.RUSAGE_SELF)
        watcher = asyncio.create_task(monitor())
        try:
            for _ in range(rounds):
                calls.clear()
                async with asyncio.timeout(8), asyncio.TaskGroup() as wave:
                    jobs = [wave.create_task(reader(n, mode)) for n in members]
                    foreground = wave.create_task(admin())
                    if mode == "personal":
                        for name in members:
                            wave.create_task(assistant(name))
                expected = {n: 1 for n in members} if mode == "personal" else {}
                require(calls == {"admin": 1, **expected}, "source count")
                require(queues() == (0, 0), "bridge not drained")
                admins.append(foreground.result())
                readers.extend(job.result() for job in jobs)
        except Exception:
            result["failed_waves"] += 1
            raise
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
            after = resource.getrusage(resource.RUSAGE_SELF)
            result.update(
                admin=latency(admins),
                reader=latency(readers),
                process_peak_rss_mib=round(
                    after.ru_maxrss / (1024**2 if sys.platform == "darwin" else 1024), 2
                ),
                inblock=after.ru_inblock - before.ru_inblock,
                oublock=after.ru_oublock - before.ru_oublock,
            )

        result["verified_source_calls"] = {
            "admin": rounds,
            "personal": len(readers) if mode == "personal" else 0,
        }
        if mode == "personal" and len(members) == 1:
            # Fill this account's remaining allowance outside the latency sample.
            name = members[0]
            calls.clear()
            for _ in range(10 - rounds):
                async with asyncio.timeout(8), asyncio.TaskGroup() as wave:
                    wave.create_task(reader(name, mode))
                    wave.create_task(assistant(name))
            require(calls == {name: 10 - rounds}, "rate control source count")
            calls.clear()
            async with asyncio.timeout(4):
                denied = await client.post(
                    VALUATION + mode, headers=pages[name], json={"symbol": SYMBOL, "source": "wind"}
                )
            check(denied, 429)
            require(denied.json()["error"]["code"] == "rate_limited", "unexpected rate rejection")
            check(await poll(name, 0), 204)
            require(not calls and queues() == (0, 0), "over-limit dispatch")
            result["rate_control"] = {"confirmed": 10, "attempt_11_status": 429, "extra_calls": 0}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    report = {
        "scope": "synthetic ASGI only",
        "rounds": args.rounds,
        "scenarios": [],
        "disk_wait": "NOT_RUN: getrusage only reports block operations, not wait duration",
        "metrics": "Nearest rank, failed waves stop immediately. RSS is process lifetime peak. Queue sampled at 1ms and claim.",
    }
    with (
        # AccountStore requires every ancestor to be a real directory (macOS /var is a symlink).
        tempfile.TemporaryDirectory(
            prefix="rwb-synthetic-", dir=Path(tempfile.gettempdir()).resolve(strict=True)
        ) as temp,
        patch.dict(
            os.environ,
            {"HOME": temp, "TMPDIR": temp, "RWB_TENANT_PRIMARY": "1", "RWB_TENANT_MODE": "1"},
            clear=True,
        ),
        contextlib.chdir(temp),
        contextlib.redirect_stdout(sys.stderr),
    ):
        from core.observability import get_logger

        try:
            asyncio.run(benchmark(Path(temp), args.rounds, report))
        except Exception as exc:  # noqa: BLE001 - redact all diagnostics at CLI boundary
            while isinstance(exc, ExceptionGroup):
                exc = exc.exceptions[0]
            report["failure"] = str(exc) if isinstance(exc, InvalidSample) else type(exc).__name__
            get_logger(__name__).error("valuation_benchmark_failed", error_type=type(exc).__name__)
    print(json.dumps(report, indent=2))
    return int("failure" in report)


if __name__ == "__main__":
    raise SystemExit(main())
