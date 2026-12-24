"""Live authorization for the four primary-tenant report handoff operations only."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import http.client
import json
import re
import secrets
import threading
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

import anyio
import httpx
from fastapi import Request
from starlette.responses import JSONResponse, Response

from core.observability import get_logger

from .multiuser.accounts import AccountError
from .shared_watchlists import SharedWatchlistsError
from .tenant_policy import GATEWAY_HEADER, report_handoff_route

log = get_logger(__name__)
CHECK_PATH = "/api/server/internal/report-handoff/check"
REQUEST_HEADER = "X-RWB-Report-Request"
_ID = re.compile(r"[A-Za-z0-9_-]{43}")
_MAX_BODY = 131072


BOUND_HEADERS = ("idempotency-key", "x-research-user-action")


def _binding(method, path, query, body, headers=()):
    digest = hashlib.sha256()
    for part in (method.encode(), path.encode(), query, body):
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    values = {name: [] for name in BOUND_HEADERS}
    for name, value in headers:
        key = name.decode("ascii").lower()
        if key in values:
            values[key].append(value.hex())
    if any(len(v) > 1 for v in values.values()):
        raise ValueError("duplicate_handoff_header")
    digest.update(json.dumps(values, sort_keys=True).encode())
    return digest.hexdigest()


async def _finish(cleanup):
    # A second asyncio cancellation or an enclosing AnyIO cancellation must not
    # interrupt aclose() or the matching request_finished().
    with anyio.CancelScope(shield=True):
        task = asyncio.create_task(cleanup)
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
        task.result()
        if cancelled:
            raise asyncio.CancelledError


def _matches(runs, session, actor, snapshot):
    from .multiuser.watchlist_runs import RunKey
    from .strategy_experiments import StrategyExperimentError, freeze_watchlist_sample

    if (
        not isinstance(snapshot, dict)
        or snapshot.get("source_contract") != "watchlist_run_snapshot"
    ):
        return False
    key = RunKey(purpose="experiment", execution_id=snapshot["execution_id"])
    row = runs.run(session, actor, snapshot["pool_id"], key, freeze=False)
    try:
        sample = freeze_watchlist_sample(
            {"id": row["pool_id"], "name": row["pool_id"], "symbols": row["symbols"]},
            pool_version=row["member_version"],
            frozen_at=datetime.fromtimestamp(row["frozen_at"], UTC),
        )
    except StrategyExperimentError:
        return False
    members = [m.symbol for m in sample.members]
    expected = {
        "pool_id": row["pool_id"],
        "snapshot_id": sample.pool_version,
        "as_of": sample.frozen_at,
        "members": members,
        "snapshot_sha256": sample.membership_sha256,
        "source_contract": "watchlist_run_snapshot",
        "execution_id": row["execution_id"],
    }
    if "member_count" in snapshot:
        if type(snapshot["member_count"]) is not int:
            return False
        expected["member_count"] = len(members)
    return expected == snapshot


def handlers(accounts, pool, runs):
    """Keep only callbacks in this gateway instance. Each callback closes over one session."""
    active = {}
    mutex = threading.Lock()

    async def check(request: Request):
        denied = JSONResponse({"allowed": False}, status_code=403)
        if (
            not request.client
            or request.client.host != "127.0.0.1"
            or request.url.query
            or any(k in request.headers for k in ("cookie", "origin", "forwarded", "authorization"))
            or any(k.startswith("x-forwarded-") for k in request.headers)
        ):
            return denied
        try:

            def single(name):
                (value,) = request.headers.getlist(name)
                return value

            actor = single("X-RWB-Tenant-User")
            key = single(GATEWAY_HEADER)
            ticket = single(REQUEST_HEADER)
            if not _ID.fullmatch(ticket) or not pool.verify_tenant_key(actor, key):
                return denied
            with mutex:
                verify = active.get(ticket)
            if not verify or not 0 < int(single("content-length")) <= _MAX_BODY:
                return denied
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > _MAX_BODY:
                    return denied
                raw.extend(chunk)
            if len(raw) != int(single("content-length")):
                return denied
            data = json.loads(raw)
            if not isinstance(data, dict) or set(data) != {
                "binding",
                "challenge",
                "claim",
                "snapshot",
            }:
                return denied
            if await asyncio.to_thread(verify, actor, key, **data):
                return {"allowed": True}
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            AccountError,
            SharedWatchlistsError,
            OverflowError,
            RecursionError,
        ) as exc:
            log.warning("report_handoff_callback_denied", error_type=type(exc).__name__)
        return denied

    async def forward(client, outbound, request, actor, session, backend, response_headers=()):
        if not report_handoff_route(outbound.method, outbound.url.path):
            raise ValueError("unexpected_report_operation")
        ticket = secrets.token_urlsafe(32)
        expected = _binding(
            outbound.method,
            outbound.url.path,
            outbound.url.query,
            outbound.content,
            outbound.headers.raw,
        )
        original_key = backend.key
        expiry = time.monotonic() + 60
        claimed = None

        def valid(*, final=False):
            try:
                return live(final)
            except (AccountError, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                log.warning("report_handoff_session_denied", error_type=type(exc).__name__)
                return False

        def live(final):
            user = accounts.authenticate(session)
            if (
                not user
                or user.id != actor
                or user.role != "admin"
                or accounts.get_user_governance(actor)["must_change_password"]
            ):
                return False
            with mutex:
                return (
                    (final or active.get(ticket) is verify)
                    and time.monotonic() < expiry
                    and backend.service_only is True
                    and getattr(
                        pool,
                        "service_only",
                        getattr(getattr(pool, "config", None), "service_only", False),
                    )
                    is True
                    and pool.primary_user_id == actor
                    and pool.verify_tenant_key(actor, original_key)
                )

        def verify(user, key, *, binding, challenge, claim, snapshot):
            nonlocal claimed
            if (
                user != actor
                or not hmac.compare_digest(key, original_key)
                or binding != expected
                or not _ID.fullmatch(challenge)
                or type(claim) is not bool
                or not valid()
            ):
                return False
            with mutex:
                if claim:
                    if claimed is not None or snapshot is not None:
                        return False
                    claimed = challenge
                elif claimed is None or not hmac.compare_digest(challenge, claimed):
                    return False
            return (snapshot is None or _matches(runs, session, actor, snapshot)) and valid()

        async def disconnect():
            while True:
                if (await request.receive())["type"] == "http.disconnect":
                    return

        response = None
        runtime_ticket = None
        tasks = []

        async def receive_body():
            nonlocal response
            response = await client.send(outbound, stream=True, follow_redirects=False)
            if response.is_stream_consumed:
                data = response.content
                if len(data) > 32 * 1024 * 1024:
                    raise httpx.RequestError("report_response_too_large")
                return data
            data = bytearray()
            # Read the raw stream. Only the shielded cleanup owns aclose().
            async for chunk in response.stream:
                if len(data) + len(chunk) > 32 * 1024 * 1024:
                    raise httpx.RequestError("report_response_too_large")
                data.extend(chunk)
            return bytes(data)

        async def cleanup():
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
                if response is not None and not response.is_closed:
                    await response.aclose()
            finally:
                if runtime_ticket is not None:
                    await pool.request_finished(actor, runtime_ticket)

        try:
            try:
                async with asyncio.timeout(60):
                    if outbound.method == "POST" and hasattr(pool, "request_started"):
                        runtime_ticket = await pool.request_started(actor, backend)
                    outbound.headers[REQUEST_HEADER] = ticket
                    with mutex:
                        active[ticket] = verify
                    tasks.append(asyncio.create_task(receive_body()))
                    tasks.append(asyncio.create_task(disconnect()))
                    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    if tasks[1] in done:
                        raise httpx.RequestError("report_request_disconnected")
                    body = tasks[0].result()
            except TimeoutError as exc:
                raise httpx.TimeoutException("report_request_timeout") from exc
            finally:
                with mutex:
                    active.pop(ticket, None)
                outbound.headers.pop(REQUEST_HEADER, None)
                for task in tasks:
                    task.cancel()
                await _finish(cleanup())
            if (response.status_code < 400 and claimed is None) or not await asyncio.to_thread(
                valid, final=True
            ):
                return JSONResponse({"error": {"code": "report_session_revoked"}}, status_code=403)
            headers = {
                k: v
                for k, v in response.headers.items()
                if k.lower() in response_headers and k.lower() != "content-length"
            }
            if response.is_stream_consumed:
                headers = {k: v for k, v in headers.items() if k.lower() != "content-encoding"}
            return Response(body, status_code=response.status_code, headers=headers)
        finally:
            session = None

    return check, forward


def _post(url, headers, body):
    port = urlsplit(url).port
    if not port or url != f"http://127.0.0.1:{port}":
        return False
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("POST", CHECK_PATH, body=body, headers=headers)
        response = conn.getresponse()
        return response.status == 200 and json.loads(response.read(128)).get("allowed") is True
    finally:
        conn.close()


async def attach(request, actor):
    """Claim an opaque request once. All subsequent checks use this tenant request's nonce."""
    from .datahub.bridge_client import _endpoint

    tickets = request.headers.getlist(REQUEST_HEADER)
    if len(tickets) != 1 or not _ID.fullmatch(tickets[0]):
        return False
    try:
        binding = _binding(
            request.method,
            request.url.path,
            request.scope["query_string"],
            await request.body(),
            request.scope["headers"],
        )
    except ValueError:
        return False
    challenge = secrets.token_urlsafe(32)

    def authorize(*, claim=False, snapshot=None):
        try:
            endpoint = _endpoint()
            if not endpoint:
                return False
            url, host, user, key = endpoint
            if actor != user or request.headers.getlist(GATEWAY_HEADER) != [key]:
                return False
            headers = {
                "Host": host,
                GATEWAY_HEADER: key,
                "X-RWB-Tenant-User": user,
                REQUEST_HEADER: tickets[0],
                "Content-Type": "application/json",
            }
            body = json.dumps(
                {"binding": binding, "challenge": challenge, "claim": claim, "snapshot": snapshot},
                ensure_ascii=False,
                allow_nan=False,
            ).encode()
            return _post(url, headers, body)
        except (OSError, ValueError, TypeError, http.client.HTTPException, AttributeError) as exc:
            log.warning("report_handoff_callback_unavailable", error_type=type(exc).__name__)
            return False

    if not await asyncio.to_thread(authorize, claim=True):
        return False
    request.state.report_authorize = authorize
    return True
