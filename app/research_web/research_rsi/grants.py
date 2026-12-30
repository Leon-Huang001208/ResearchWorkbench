"""Server-side operator grants and revocations for RSI model extraction."""

import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from core.observability import get_logger

from ..store import StoreError
from . import controls
from .contracts import now, persist

log = get_logger(__name__)
GRANT_SECTION = "research_rsi_grants"
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _require_text(value: object, label: str, *, max_len: int = 128) -> str:
    if not isinstance(value, str):
        raise StoreError(f"{label}须为字符串", "invalid_grant", 422)
    text = value.strip()
    if not text or len(text) > max_len or _CONTROL_RE.search(text):
        raise StoreError(f"{label}无效", "invalid_grant", 422)
    return text


def _validate_owner(owner: object) -> str:
    value = _require_text(owner, "账号标识", max_len=128)
    if value in {"local_primary", "__unidentified_tenant__"}:
        raise StoreError("不能为未核实或本机默认账号授予提取权限", "invalid_grant", 422)
    return value


def _validate_source(version: object, source_id: object = None) -> tuple[str, str]:
    ver = _require_text(version, "材料版本", max_len=64)
    if not _SHA256_RE.fullmatch(ver):
        raise StoreError("材料版本须为 64 位小写 SHA-256 摘要", "invalid_grant", 422)
    expected_source_id = f"upload:{ver}"
    if source_id is None:
        return expected_source_id, ver
    sid = _require_text(source_id, "来源标识", max_len=128)
    if sid != expected_source_id:
        raise StoreError("来源标识须与上传版本一致（upload:<sha256>）", "invalid_grant", 422)
    return sid, ver


def _validate_recipient(recipient: object) -> str:
    url = _require_text(recipient, "接收方地址", max_len=512)
    if any(ch.isspace() for ch in url):
        raise StoreError("接收方地址不能包含空白字符", "invalid_grant", 422)
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise StoreError("接收方地址须为有效的 HTTP/HTTPS URL", "invalid_grant", 422)
    return url


def _validate_expiry(expires_at: object) -> str:
    raw = _require_text(expires_at, "到期时间", max_len=64)
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise StoreError("到期时间须为带时区的 ISO-8601 时间", "invalid_grant", 422) from exc
    if parsed.tzinfo is None:
        raise StoreError("到期时间必须显式包含时区", "invalid_grant", 422)
    utc_time = parsed.astimezone(UTC)
    if utc_time <= datetime.now(UTC):
        raise StoreError("到期时间必须晚于当前 UTC 时间", "invalid_grant", 422)
    return utc_time.isoformat()


def _has_owner_upload(store, owner: str, version: str) -> bool:
    rsi_uploads = store.data.get("research_rsi_uploads", {}).get(owner, {})
    if version in rsi_uploads:
        return True
    for session in store.data.get("sessions", {}).values():
        if session.get("deleted_at") is not None or "uploads" not in session.get(
            "source_scope", ["uploads"]
        ):
            continue
        for receipt in session.get("upload_receipts", {}).values():
            if receipt.get("principal") == owner and receipt.get("sha256") == version:
                return True
    return False


def validate_grant_terms(
    *,
    owner: str,
    version: str,
    recipient: str,
    model: str,
    preference_version: str,
    expires_at: str,
    source_id: str | None = None,
    free: bool = False,
    limit: int | None = None,
    upper_bound: int | None = None,
    fixed_charge: int | None = None,
    failure_charge: int | None = None,
    note: str = "",
) -> tuple[str, str, str, dict]:
    """Validate and normalize an operator extraction grant before persistence."""
    clean_owner = _validate_owner(owner)
    clean_source_id, clean_version = _validate_source(version, source_id)
    clean_recipient = _validate_recipient(recipient)
    clean_model = _require_text(model, "模型名称", max_len=128)
    clean_pref = _require_text(preference_version, "偏好版本", max_len=64)
    clean_expiry = _validate_expiry(expires_at)
    if type(free) is not bool:
        raise StoreError("free 参数须为布尔值", "invalid_grant", 422)
    if not isinstance(note, str) or len(note.strip()) > 500 or _CONTROL_RE.search(note):
        raise StoreError("备注无效或超长", "invalid_grant", 422)

    grant: dict = {
        "allowed": True,
        "recipient": clean_recipient,
        "model": clean_model,
        "preference_version": clean_pref,
        "expires_at": clean_expiry,
        "free": free,
        "granted_at": now(),
    }
    if note.strip():
        grant["note"] = note.strip()

    paid_fields = (limit, upper_bound, fixed_charge, failure_charge)
    if free:
        if any(value is not None for value in paid_fields):
            raise StoreError("免费授权不得同时设置付费额度参数", "invalid_grant", 422)
    else:
        if not all(type(value) is int for value in paid_fields):
            raise StoreError(
                "付费授权必须以整数分设置 limit、upper_bound、fixed_charge 和 failure_charge",
                "invalid_grant",
                422,
            )
        terms = controls.terms_for(limit, upper_bound, failure_charge)
        assert upper_bound is not None and limit is not None and fixed_charge is not None
        if upper_bound > limit:
            raise StoreError("单次计费上界不得超过总额度", "invalid_grant", 422)
        if not 0 <= fixed_charge <= upper_bound:
            raise StoreError("固定费用必须在 0 与计费上界之间", "invalid_grant", 422)
        grant.update(
            limit=terms["limit"],
            upper_bound=terms["upper_bound"],
            fixed_charge=fixed_charge,
            failure_charge=terms["failure_charge"],
        )

    return clean_owner, clean_source_id, clean_version, grant


def grant_extraction(
    store,
    *,
    owner: str,
    version: str,
    recipient: str,
    model: str,
    preference_version: str,
    expires_at: str,
    source_id: str | None = None,
    free: bool = False,
    limit: int | None = None,
    upper_bound: int | None = None,
    fixed_charge: int | None = None,
    failure_charge: int | None = None,
    note: str = "",
    require_upload: bool = False,
) -> dict:
    """Atomically write a server-side extraction grant under store.write_lock."""
    clean_owner, clean_source_id, clean_version, grant = validate_grant_terms(
        owner=owner,
        version=version,
        recipient=recipient,
        model=model,
        preference_version=preference_version,
        expires_at=expires_at,
        source_id=source_id,
        free=free,
        limit=limit,
        upper_bound=upper_bound,
        fixed_charge=fixed_charge,
        failure_charge=failure_charge,
        note=note,
    )
    with store.write_lock:
        if require_upload and not _has_owner_upload(store, clean_owner, clean_version):
            raise StoreError("目标账号尚未上传该版本原件", "upload_missing", 404)
        owner_grants = store.data.get(GRANT_SECTION, {}).get(clean_owner, {})
        source_grants = owner_grants.get(clean_source_id, {})
        updated_owner = {
            **owner_grants,
            clean_source_id: {**source_grants, clean_version: grant},
        }
        persist(store, GRANT_SECTION, clean_owner, updated_owner)
    log.info(
        "research_rsi_grant_saved",
        owner=clean_owner,
        source_id=clean_source_id,
        version=clean_version,
        model=grant["model"],
        free=grant["free"],
    )
    return {
        "owner": clean_owner,
        "source_id": clean_source_id,
        "version": clean_version,
        "grant": dict(grant),
    }


def revoke_extraction(
    store,
    *,
    owner: str,
    version: str,
    source_id: str | None = None,
    reason: str = "",
) -> dict:
    """Atomically revoke an existing server-side extraction grant under store.write_lock."""
    clean_owner = _validate_owner(owner)
    clean_source_id, clean_version = _validate_source(version, source_id)
    if not isinstance(reason, str) or len(reason.strip()) > 500 or _CONTROL_RE.search(reason):
        raise StoreError("撤权原因无效或超长", "invalid_grant", 422)
    with store.write_lock:
        owner_grants = store.data.get(GRANT_SECTION, {}).get(clean_owner, {})
        source_grants = owner_grants.get(clean_source_id, {})
        existing = source_grants.get(clean_version)
        if not isinstance(existing, dict):
            raise StoreError("未找到对应的模型提取授权", "grant_not_found", 404)
        revoked = {
            **existing,
            "allowed": False,
            "revoked_at": now(),
        }
        if reason.strip():
            revoked["revoke_reason"] = reason.strip()
        updated_owner = {
            **owner_grants,
            clean_source_id: {**source_grants, clean_version: revoked},
        }
        persist(store, GRANT_SECTION, clean_owner, updated_owner)
    log.info(
        "research_rsi_grant_revoked",
        owner=clean_owner,
        source_id=clean_source_id,
        version=clean_version,
    )
    return {
        "owner": clean_owner,
        "source_id": clean_source_id,
        "version": clean_version,
        "grant": dict(revoked),
    }


def list_grants(store, *, owner: str | None = None, include_revoked: bool = False) -> list[dict]:
    """List persisted extraction grants without mutating store state."""
    filter_owner = _validate_owner(owner) if owner is not None else None
    current_utc = datetime.now(UTC)
    results: list[dict] = []
    with store.write_lock:
        section = store.data.get(GRANT_SECTION, {})
        for acct, by_source in sorted(section.items()):
            if filter_owner is not None and acct != filter_owner:
                continue
            if not isinstance(by_source, dict):
                continue
            for sid, by_version in sorted(by_source.items()):
                if not isinstance(by_version, dict):
                    continue
                for ver, grant in sorted(by_version.items()):
                    if not isinstance(grant, dict):
                        continue
                    allowed = grant.get("allowed") is True
                    if not allowed and not include_revoked:
                        continue
                    try:
                        expired = datetime.fromisoformat(str(grant["expires_at"])) <= current_utc
                    except (KeyError, ValueError, TypeError):
                        expired = True
                    results.append(
                        {
                            "owner": acct,
                            "source_id": sid,
                            "version": ver,
                            "active": allowed and not expired,
                            "expired": expired,
                            "grant": dict(grant),
                        }
                    )
    return results
