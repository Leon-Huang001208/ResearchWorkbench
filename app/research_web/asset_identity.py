"""Tenant-only binding of a stored asset note to authorized DataHub evidence."""

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from core.observability import get_logger

from .datahub.subject_identity import (
    Evidence,
    Identifier,
    Issuance,
    Resolution,
    Subject,
    resolve_subject,
)
from .store import StoreError
from .tenant_policy import enabled

log = get_logger(__name__)


@dataclass(frozen=True)
class Product:
    security: Subject
    fund_id: str | None  # Explicit None is positive evidence of a non-fund.
    evidence: Evidence


@dataclass(frozen=True)
class IdentitySnapshot:
    account_id: str
    space_id: str
    version: str
    identifiers: tuple[Identifier, ...]
    issuances: tuple[Issuance, ...]
    products: tuple[Product, ...]
    covered: bool = False


def _stable(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and not any(c.isspace() for c in value)


def lookup(account, space, symbol, *, at, load_snapshot, can_read):
    """Return inputs for resolve_asset_scope. No identity may come from a display alias."""
    pending = (Resolution("insufficient_evidence"), None, None)
    if not _stable(account) or not _stable(space) or not _stable(symbol):
        return pending
    try:
        snap = load_snapshot(account, space, symbol, at)
        if (
            not isinstance(snap, IdentitySnapshot)
            or (snap.account_id, snap.space_id) != (account, space)
            or snap.covered is not True
            or not _stable(snap.version)
        ):
            return pending

        def allowed(proof):
            return can_read(account, space, symbol, proof) is True

        result = resolve_subject(
            symbol,
            at=at,
            identifiers=snap.identifiers,
            issuances=snap.issuances,
            authorized=allowed,
            covered=snap.covered,
        )
        if result.status != "matched" or not any(
            row.kind == "code" and row.subject.kind == "security" for row in result.matches
        ):
            return pending
        security = result.matches[0].subject
        if not _stable(security.uid) or any(
            not _stable(edge.company.uid) for edge in result.issuances
        ):
            return pending
        products = {
            row.fund_id
            for row in snap.products
            if row.security == security and row.evidence.visible(at) and allowed(row.evidence)
        }
        funds = None
        if len(products) == 1:
            product = products.pop()
            if product is None:
                funds = frozenset()
            elif _stable(product):
                funds = frozenset({product})
        return result, snap.version, funds
    except (
        OSError,
        ValueError,
        TypeError,
        RuntimeError,
        StoreError,
        LookupError,
        AttributeError,
    ) as exc:
        log.warning("asset_identity_unavailable", error_type=type(exc).__name__)
        return pending


def _tenant(service):
    user = os.environ.get("RWB_TENANT_USER", "")
    home = Path(os.environ.get("RESEARCH_DATA_HOME", ""))
    try:
        if (
            enabled()
            and str(UUID(user)) == user
            and home.is_absolute()
            and home.resolve(strict=True) == service.store.root
            and service.logic.research is service
            # Logic creates its directory on the first transaction.
            and service.logic.store.root.resolve() == service.store.root / "logic"
            and service.logic.store.db_path.resolve()
            == service.store.root / "logic" / "logic.sqlite3"
        ):
            return user
    except (OSError, RuntimeError, ValueError):
        log.warning("asset_tenant_binding_unavailable")
    raise StoreError("无法确认资产账号", "asset_account_denied", 403)


def promote_note(
    service, note_id, *, space_id, confirmed, can_promote, load_snapshot, can_read, scope_api
):
    """Server-only. Pass the asset_scope module and current, synchronous policy functions."""
    user = _tenant(service)
    frozen = None

    def authorize(space):
        try:
            return (
                _stable(space)
                and space == space_id
                and _tenant(service) == user
                and can_promote(user, space, note_id) is True
                and (frozen is None or current(space, note["asset"], scope) == frozen)
            )
        except (
            OSError,
            ValueError,
            TypeError,
            RuntimeError,
            StoreError,
            LookupError,
            AttributeError,
        ) as exc:
            log.warning("asset_authorization_unavailable", error_type=type(exc).__name__)
            return False

    def current(space, symbol, scope):
        result, version, funds = lookup(
            user,
            space,
            symbol,
            at=datetime.now(UTC),
            load_snapshot=load_snapshot,
            can_read=can_read,
        )
        return scope_api.resolve_asset_scope(
            scope, result, reference_version=version, fund_ids=funds
        )

    def resolve(space, symbol, scope):
        nonlocal frozen
        frozen = current(space, symbol, scope)
        return frozen

    if confirmed is not True:
        raise StoreError("请确认提升为逻辑主张", "asset_confirmation_required", 409)
    with service.store.write_lock:
        if not authorize(space_id):
            raise StoreError("无权提升笔记", "asset_space_denied", 403)
        note = service.store.data["asset_notes"].get(note_id)
        if not note or note.get("id") != note_id:
            raise StoreError("笔记不存在", "asset_note_not_found", 404)
        scope = note.get("scope")
        if scope not in ("security", "issuer", "fund"):
            raise StoreError("请先选择笔记范围", "asset_scope_required", 409)
        return scope_api.promote_asset_note(
            service.store,
            service.logic,
            note_id,
            space_id=space_id,
            authorize=authorize,
            resolve=resolve,
            scope=scope,
            confirmed=confirmed,
        )
