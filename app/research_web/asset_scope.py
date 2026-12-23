"""Account-scoped, evidence-backed asset note references (R29-AssetRef-v1)."""

from copy import deepcopy
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.observability import get_logger

from .datahub.subject_identity import Resolution
from .store import StoreError

log = get_logger(__name__)
Scope = Literal["issuer", "security", "fund"]
StableId = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S+$")]


class AssetRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    scope: Scope
    issuer_id: StableId | None = None
    security_id: StableId | None = None
    fund_id: StableId | None = None
    match_status: Literal["matched", "pending"] = "pending"
    reference_version: StableId | None = None

    @property
    def target(self):
        return getattr(self, self.scope + "_id")

    @model_validator(mode="after")
    def check_ref(self):
        if self.match_status == "pending":
            if any((self.issuer_id, self.security_id, self.fund_id, self.reference_version)):
                raise ValueError("pending_asset_has_identity")
        elif (
            not self.reference_version
            or not self.target
            or (self.scope != "issuer" and self.issuer_id)
            or (self.scope != "fund" and self.fund_id)
        ):
            raise ValueError("invalid_asset_scope")
        return self

    def applies_to(self, current: "AssetRef") -> bool:
        return (
            self.target is not None
            and self.scope == current.scope
            and self.target == current.target
        )


def resolve_asset_scope(
    scope: Scope,
    resolution: Resolution,
    *,
    reference_version: str | None,
    fund_ids: frozenset[str] | None = None,
) -> AssetRef:
    """Use only a server-authorized PIT resolution and product mappings for this security.

    None means product classification is unknown. Empty means verified non-fund.
    A holding is never an issuance or a product mapping.
    """
    pending = AssetRef(scope=scope)
    subjects = {row.subject for row in resolution.matches}
    if resolution.status != "matched" or len(subjects) != 1 or not reference_version:
        return pending
    subject = subjects.pop()
    ids = {}
    if subject.kind == "company":
        if scope != "issuer":
            return pending
        ids["issuer_id"] = subject.uid
    else:
        ids["security_id"] = subject.uid
        if scope == "issuer":
            issuers = {
                edge.company.uid for edge in resolution.issuances if edge.security == subject
            }
            if fund_ids != frozenset() or len(issuers) != 1:
                return pending
            ids["issuer_id"] = issuers.pop()
        elif scope == "fund":
            if not fund_ids or len(fund_ids) != 1:
                return pending
            ids["fund_id"] = next(iter(fund_ids))
    return AssetRef(scope=scope, match_status="matched", reference_version=reference_version, **ids)


def _authorized(space_id, authorize):
    if (
        not isinstance(space_id, str)
        or not space_id.strip()
        or space_id.strip() != space_id
        or authorize(space_id) is not True
    ):
        raise StoreError("无权访问该空间", "asset_space_denied", 403)


def promote_asset_note(
    store, logic, note_id: str, *, space_id: str, authorize, resolve, scope: Scope, confirmed: bool
):
    """Server only. Store and Logic must belong to the authenticated account.

    resolve(space_id, symbol, scope) reloads current authorized evidence. No
    client-provided target, frozen identity, account or claim is accepted.
    """
    from .logic.models import ClaimCreate

    if confirmed is not True:
        raise StoreError("请确认提升为逻辑主张", "asset_confirmation_required", 409)
    _authorized(space_id, authorize)
    with store.write_lock:
        note = store.data["asset_notes"].get(note_id)
        if note is None or note["id"] != note_id:
            raise StoreError("笔记不存在", "asset_note_not_found", 404)
        ref = resolve(space_id, note["asset"], scope)
        if not isinstance(ref, AssetRef) or ref.scope != scope or ref.match_status != "matched":
            raise StoreError("标的待匹配", "asset_identity_pending", 409)
        text = note["text"].strip()
        if not text or len(text) > 8000:
            raise StoreError("主张正文需为 1 至 8000 字", "asset_note_length", 422)
        body = ClaimCreate(
            target_kind="entity",
            target_id=note["asset"],
            title=text[:240],
            body=text,
            source_type="internal",
            source_label="资产观察笔记",
            intake_batch_id=note_id,
        )
        frozen = ref.model_dump(mode="json")
        access = {
            "asset_scope": frozen,
            "space_id": space_id,
            "authorize": authorize,
            "account_root": store.root,
        }
        # Existing references are read-only. Never reconstruct a missing edited claim.
        links = store.data.get("asset_claim_links", {}).get(space_id, {})
        if note_id in links:
            link = links[note_id]
            if (
                not isinstance(link, dict)
                or set(link) != {"claim_id", "asset_ref"}
                or link.get("asset_ref") != frozen
                or not isinstance(link.get("claim_id"), str)
                or not link["claim_id"]
            ):
                raise StoreError("引用已变化", "asset_claim_conflict", 409)
            claim = logic.access_asset_claim(link["claim_id"], body, **access)
            _authorized(space_id, authorize)
            if claim["id"] != link["claim_id"]:
                raise StoreError("引用已变化", "asset_claim_conflict", 409)
            return deepcopy(link)
        claim = logic.create_asset_claim(body, **access)
        _authorized(space_id, authorize)
        link = {"asset_ref": frozen, "claim_id": claim["id"]}
        # Keep space-specific references outside the unfiltered legacy notes endpoint.
        links = store.data.setdefault("asset_claim_links", {}).setdefault(space_id, {})
        links[note_id] = deepcopy(link)
        try:
            store.save()
        except Exception:
            del links[note_id]
            log.error("asset_claim_reference_write_failed")
            raise
        log.info("asset_claim_reference_saved", scope=scope)
        return link
