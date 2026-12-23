"""Freeze a team watchlist once per authenticated user's execution."""

import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..shared_watchlists import SharedWatchlistsError, SharedWatchlistsStore, _clean_symbols
from .accounts import AccountStore

log = get_logger(__name__)
Purpose = Literal["experiment", "report"]
ExecutionId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]


class RunKey(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    purpose: Purpose
    execution_id: ExecutionId


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _publish(path: Path, record: dict):
    # Link the complete file once. A racing retry can only read the winner.
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8") as tmp:
        json.dump(record, tmp, ensure_ascii=False, allow_nan=False)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            pass


class WatchlistRuns:
    def __init__(self, accounts: AccountStore, pools: SharedWatchlistsStore):
        if pools.root != (accounts.root / "shared").absolute():
            raise ValueError("watchlist_space_mismatch")
        self.accounts = accounts
        self.pools = pools

    def _pool(self, token, actor, pool_id):
        user = self.accounts.authenticate(token)
        if user is None or user.id != actor:
            raise SharedWatchlistsError("login_required", 401)
        gov = self.accounts.get_user_governance(actor)
        visible = self.pools.list_watchlists(
            user_group=gov["user_group"], is_admin=user.role == "admin"
        )
        for pool in visible:
            if pool["id"] == pool_id:
                return pool
        raise SharedWatchlistsError("shared_watchlist_not_found", 404)

    def run(self, token, actor, pool_id, key: RunKey, *, freeze: bool):
        pool = self._pool(token, actor, pool_id)
        identity = dict(space_id="team", actor_id=actor, pool_id=pool_id, **key.model_dump())
        # Each gateway has one team space, physically rooted in its own account store.
        path = self.pools.root / ("run-" + _digest(identity) + ".json")
        receipt = path.with_suffix(".receipt")
        try:
            if receipt.is_symlink() or (receipt.exists() and not path.exists()):
                raise ValueError("missing_frozen_snapshot")
            if freeze and not path.exists():
                symbols = _clean_symbols(pool["symbols"])
                if not symbols:
                    raise SharedWatchlistsError("watchlist_empty", 409)
                record = dict(
                    **identity,
                    symbols=symbols,
                    member_version=_digest(symbols),
                    pool_updated_at=pool["updated_at"],
                    frozen_at=self.pools.clock(),
                )
                self._pool(token, actor, pool_id)
                _publish(path, record)
            if path.is_symlink() or (
                path.exists() and (not path.is_file() or path.stat().st_size > 512 * 1024)
            ):
                raise ValueError("invalid_run_file")
            if not path.exists():
                raise SharedWatchlistsError("watchlist_run_not_found", 404)
            record = json.loads(path.read_bytes())
            try:
                members = _clean_symbols(record["symbols"])
            except SharedWatchlistsError as exc:
                # This input came from the frozen file, not the caller.
                raise ValueError("invalid_frozen_members") from exc
            if (
                not isinstance(record, dict)
                or any(record.get(k) != v for k, v in identity.items())
                or any(
                    type(record[k]) not in (float, int)
                    or not math.isfinite(record[k])
                    or record[k] < 0
                    for k in ("pool_updated_at", "frozen_at")
                )
                or not record["symbols"]
                or record["symbols"] != members
                or record["member_version"] != _digest(record["symbols"])
                or set(record)
                != set(identity) | {"symbols", "member_version", "pool_updated_at", "frozen_at"}
            ):
                raise ValueError("invalid_watchlist_run")
            # Acknowledge a freeze only after its independent execution receipt exists.
            expected = {"snapshot_digest": _digest(record)}
            if freeze and not receipt.exists():
                self._pool(token, actor, pool_id)
                _publish(receipt, expected)
            if (
                receipt.is_symlink()
                or not receipt.is_file()
                or receipt.stat().st_size > 256
                or json.loads(receipt.read_bytes()) != expected
            ):
                raise ValueError("invalid_execution_receipt")
        except (OSError, KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
            log.error("watchlist_run_unavailable", error_type=type(exc).__name__)
            raise SharedWatchlistsError("watchlist_run_unavailable", 503) from exc
        self._pool(token, actor, pool_id)
        return record


router = APIRouter(prefix="/api/server/team-watchlists")


def configure(app, accounts, watchlists_store):
    app.state.watchlist_runs = WatchlistRuns(accounts, watchlists_store)


def _execute(request, pool_id, key, freeze):
    from .gateway import COOKIE, page_matches

    user = request.state.user
    if user is None or not page_matches(request, user):
        raise SharedWatchlistsError("login_required", 401)
    runs = request.app.state.watchlist_runs
    return runs.run(request.cookies.get(COOKIE, ""), user.id, pool_id, key, freeze=freeze)


@router.post("/{pool_id}/runs")
def freeze(request: Request, pool_id: str, body: RunKey):
    return _execute(request, pool_id, body, True)


@router.get("/{pool_id}/runs/{purpose}/{execution_id}")
def replay(request: Request, pool_id: str, purpose: Purpose, execution_id: ExecutionId):
    return _execute(request, pool_id, RunKey(purpose=purpose, execution_id=execution_id), False)
