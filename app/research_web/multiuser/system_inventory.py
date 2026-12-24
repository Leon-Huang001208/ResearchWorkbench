"""Read immutable server publications without opening tenant files or starting a backend."""

import asyncio
import json
import math
import sqlite3
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from core.observability import get_logger

from .accounts import Account, AccountError
from .quota import resolve_user_storage_dir

log = get_logger(__name__)


@dataclass(frozen=True)
class Grant:
    user_id: str
    root: Path
    workspace: str
    volume: str
    version: str
    revision: str
    day: date
    objects: frozenset[tuple[date, str]]
    history_days: frozenset[date] = frozenset()

    @property
    def scope(self) -> str:
        return json.dumps([self.workspace, self.volume, self.version, str(self.root)])


@dataclass(frozen=True)
class Sample:
    inventory: object
    count: int
    total_bytes: int
    complete: bool


@dataclass(frozen=True)
class Publication:
    grant: Grant
    expires_at: float
    current: Sample
    history: tuple[Sample, ...] = ()


def _identifier(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _size(value):
    return type(value) is int and 0 <= value < 2**63


def _scope(accounts, pool, authorize, uid):
    user = accounts.get_user(uid)
    if (
        not isinstance(user, Account)
        or user.id != uid
        or user.enabled is not True
        or user.role != "admin"
    ):
        raise PermissionError("administrator_required")
    grant = authorize(uid)
    if not isinstance(grant, Grant) or grant.user_id != uid:
        raise PermissionError("inventory_denied")
    if (
        not isinstance(grant.root, Path)
        or not grant.root.is_absolute()
        or ".." in grant.root.parts
        or grant.root != resolve_user_storage_dir(pool, uid)
        or not all(map(_identifier, (grant.workspace, grant.volume, grant.version, grant.revision)))
        or type(grant.day) is not date
        or type(grant.objects) is not frozenset
        or type(grant.history_days) is not frozenset
        or any(type(day) is not date or day >= grant.day for day in grant.history_days)
    ):
        raise PermissionError("inventory_scope_denied")
    return grant


def _project(pub, grant, model):
    if not isinstance(pub, Publication) or type(pub.history) is not tuple:
        raise ValueError("missing_publication")
    if pub.grant != grant:
        raise PermissionError("inventory_denied")
    objects = set()
    days = set()
    for index, sample in enumerate((pub.current, *pub.history)):
        if not isinstance(sample, Sample) or sample.complete is not True:
            raise ValueError("incomplete_inventory")
        row = sample.inventory
        if type(row) is not model.Inventory or type(row.assets) is not tuple:
            raise TypeError("invalid_inventory")
        if row.tenant_id != grant.user_id or row.scope != grant.scope:
            raise PermissionError("inventory_denied")
        if (
            type(row.day) is not date
            or row.day in days
            or row.day > grant.day
            or (index == 0 and row.day != grant.day)
        ):
            raise ValueError("invalid_inventory_date")
        if index and row.day not in grant.history_days:
            raise PermissionError("history_denied")
        days.add(row.day)
        total = 0
        for asset in row.assets:
            if (
                type(asset) is not model.Asset
                or not _identifier(asset.key)
                or not _identifier(asset.kind)
                or not _size(asset.size)
            ):
                raise ValueError("invalid_asset")
            key = (row.day, asset.key)
            if key not in grant.objects:
                raise PermissionError("asset_denied")
            if key in objects:
                raise ValueError("duplicate_asset")
            objects.add(key)
            total += asset.size
        if (
            not _size(sample.count)
            or sample.count != len(row.assets)
            or not _size(sample.total_bytes)
            or sample.total_bytes != total
            or (row.cache_budget is not None and not _size(row.cache_budget))
        ):
            raise ValueError("inventory_mismatch")
    if objects != grant.objects or days != grant.history_days | {grant.day}:
        raise ValueError("missing_assets")
    return model.RetentionSource(pub.current.inventory, tuple(s.inventory for s in pub.history))


def inventory_reader(accounts, pool, authorize, publications, model):
    """Bind the gateway's retention model and independent, synchronous server readers."""

    def read(uid):
        if not _identifier(uid):
            raise PermissionError("account_required")
        try:
            grant = _scope(accounts, pool, authorize, uid)
            publication = publications.get(uid)
            result = _project(publication, grant, model)
            if _scope(accounts, pool, authorize, uid) != grant:
                raise PermissionError("inventory_revoked")
            expiry = publication.expires_at
            if (
                publications.get(uid) is not publication
                or type(expiry) not in (float, int)
                or not math.isfinite(expiry)
                or expiry <= time.time()
            ):
                raise ValueError("stale_inventory")
            return result
        except PermissionError:
            raise
        except AccountError as exc:
            if exc.status < 500:
                raise PermissionError("account_denied") from None
            raise RuntimeError("account_unavailable") from None
        except (
            sqlite3.Error,
            OSError,
            RuntimeError,
            LookupError,
            ValueError,
            TypeError,
            AttributeError,
            OverflowError,
        ):
            log.warning("system_inventory_unavailable")
            raise RuntimeError("inventory_unavailable") from None

    async def source(user_id):
        return await asyncio.to_thread(read, user_id)

    return source
