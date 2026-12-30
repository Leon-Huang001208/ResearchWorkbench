"""Server-side operator grants and revocations for RSI model extraction."""

import hashlib
import json
import os
import re
import stat
import tempfile
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None

from core.observability import get_logger

from ..store import StoreError
from . import controls
from .contracts import now

log = get_logger(__name__)
GRANT_SECTION = "research_rsi_grants"
GRANT_FILENAME = "research_rsi_grants.json"
_LOCK_FILENAME = ".research_rsi_grants.lock"
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_GRANT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,128}$")
HARNESS_URI_PREFIX = "harness://"
HARNESS_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
WILDCARD_SOURCE_ID = "upload:*"
WILDCARD_VERSION = "*"
SELF_SERVE_MIN_LIMIT_CENTS = 1
SELF_SERVE_MAX_LIMIT_CENTS = 100000
SELF_SERVE_DEFAULT_TTL_DAYS = 30
SELF_SERVE_MAX_TTL_DAYS = 365
SELF_SERVE_ALLOWED_RECIPIENTS: tuple[dict[str, str], ...] = (
    {
        "recipient": "harness://builtin-agy",
        "label": "AGY Neon（builtin-agy）",
        "default_model": "gemini-4-neon-high",
    },
    {
        "recipient": "harness://builtin-claude",
        "label": "Claude Code（builtin-claude）",
        "default_model": "claude-sonnet-4-6",
    },
    {
        "recipient": "harness://builtin-codex",
        "label": "Codex（builtin-codex）",
        "default_model": "gpt-5.4",
    },
)
_SELF_SERVE_ALLOWED_RECIPIENT_SET = frozenset(
    item["recipient"] for item in SELF_SERVE_ALLOWED_RECIPIENTS
)


def _is_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & reparse_flag)


def grants_file_path(store) -> Path:
    return Path(store.root) / GRANT_FILENAME


@contextmanager
def _grants_lock(store):
    lock_obj = getattr(store, "write_lock", None)
    lock_path = Path(store.root) / _LOCK_FILENAME
    if _is_reparse(lock_path):
        raise StoreError("授权锁文件非法", "invalid_grant_store", 500)
    if lock_obj is not None:
        lock_obj.acquire()
    lock_fd = None
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        os.chmod(lock_path, 0o600)
        if fcntl is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
        yield
    finally:
        if lock_fd is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)
        if lock_obj is not None:
            lock_obj.release()


def load_grants_sidecar(store) -> dict | None:
    """Read dedicated sidecar research_rsi_grants.json fresh from disk, or None if absent."""
    root = getattr(store, "root", None)
    if root is None:
        return None
    path = Path(root) / GRANT_FILENAME
    if _is_reparse(path):
        log.warning("research_rsi_grants_sidecar_symlink")
        return {}
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("research_rsi_grants_sidecar_unreadable", error_type=type(exc).__name__)
        return {}
    if not isinstance(raw, dict):
        log.warning("research_rsi_grants_sidecar_invalid")
        return {}
    return raw


def _write_grants_sidecar(store, data: dict) -> None:
    path = grants_file_path(store)
    if _is_reparse(path):
        raise StoreError("授权文件非法", "invalid_grant_store", 500)
    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="rsi-grants-", dir=store.root)
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
        tmp_name = None
    except OSError as exc:
        log.error("research_rsi_grants_write_failed", error_type=type(exc).__name__)
        raise StoreError("授权保存失败，请重试", "grant_save_failed", 503) from exc
    finally:
        if tmp_name is not None and os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def read_grant(store, owner: str, source_id: str, version: str) -> dict | None:
    """Resolve grant from live disk sidecar first, falling back to in-memory store.data.

    Exact per-upload grants (including explicit revocations) always take precedence over
    an account-level self-service wildcard grant (`upload:*` / `*`).
    """
    sidecar = load_grants_sidecar(store)
    if sidecar is not None:
        entry = sidecar.get(owner, {}).get(source_id, {}).get(version)
        if isinstance(entry, dict):
            return dict(entry)
    memory = store.data.get(GRANT_SECTION, {}).get(owner, {}).get(source_id, {}).get(version)
    if isinstance(memory, dict):
        return dict(memory)
    if (
        isinstance(source_id, str)
        and source_id.startswith("upload:")
        and isinstance(version, str)
        and _SHA256_RE.fullmatch(version)
    ):
        if sidecar is not None:
            wildcard = sidecar.get(owner, {}).get(WILDCARD_SOURCE_ID, {}).get(WILDCARD_VERSION)
            if isinstance(wildcard, dict):
                return dict(wildcard) if wildcard.get("allowed") is True else None
        mem_wildcard = (
            store.data.get(GRANT_SECTION, {})
            .get(owner, {})
            .get(WILDCARD_SOURCE_ID, {})
            .get(WILDCARD_VERSION)
        )
        if isinstance(mem_wildcard, dict) and mem_wildcard.get("allowed") is True:
            return dict(mem_wildcard)
    return None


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


def parse_harness_recipient(recipient: object) -> str:
    """Extract and strictly validate `<harness_id>` from a `harness://<harness_id>` URI."""
    if not isinstance(recipient, str):
        raise StoreError("Harness 接收方地址须为字符串", "invalid_grant", 422)
    if (
        any(ch.isspace() for ch in recipient)
        or _CONTROL_RE.search(recipient)
        or not recipient.startswith(HARNESS_URI_PREFIX)
    ):
        raise StoreError("Harness 接收方地址格式无效", "invalid_grant", 422)
    harness_id = recipient[len(HARNESS_URI_PREFIX) :]
    if not HARNESS_ID_RE.fullmatch(harness_id):
        raise StoreError(
            "Harness 接收方标识须匹配 harness://<harness_id>（仅小写字母、数字、下划线或连字符，1-64位）",
            "invalid_grant",
            422,
        )
    return harness_id


def _validate_recipient(recipient: object) -> str:
    url = _require_text(recipient, "接收方地址", max_len=512)
    if any(ch.isspace() for ch in url):
        raise StoreError("接收方地址不能包含空白字符", "invalid_grant", 422)
    if url.startswith(HARNESS_URI_PREFIX):
        parse_harness_recipient(url)
        return url
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise StoreError(
            "接收方地址须为有效的 HTTP/HTTPS URL 或 harness://<harness_id>",
            "invalid_grant",
            422,
        )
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
    with _grants_lock(store):
        if require_upload and not _has_owner_upload(store, clean_owner, clean_version):
            raise StoreError("目标账号尚未上传该版本原件", "upload_missing", 404)
        sidecar = load_grants_sidecar(store)
        current_all = (
            dict(sidecar) if sidecar is not None else dict(store.data.get(GRANT_SECTION, {}))
        )
        owner_grants = current_all.get(clean_owner, {})
        source_grants = owner_grants.get(clean_source_id, {})
        updated_owner = {
            **owner_grants,
            clean_source_id: {**source_grants, clean_version: grant},
        }
        updated_all = {**current_all, clean_owner: updated_owner}
        _write_grants_sidecar(store, updated_all)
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
    """Atomically revoke an existing server-side extraction grant in the sidecar store."""
    clean_owner = _validate_owner(owner)
    clean_source_id, clean_version = _validate_source(version, source_id)
    if not isinstance(reason, str) or len(reason.strip()) > 500 or _CONTROL_RE.search(reason):
        raise StoreError("撤权原因无效或超长", "invalid_grant", 422)
    with _grants_lock(store):
        sidecar = load_grants_sidecar(store)
        current_all = (
            dict(sidecar) if sidecar is not None else dict(store.data.get(GRANT_SECTION, {}))
        )
        owner_grants = current_all.get(clean_owner, {})
        source_grants = owner_grants.get(clean_source_id, {})
        existing = source_grants.get(clean_version)
        if not isinstance(existing, dict):
            existing = (
                store.data.get(GRANT_SECTION, {})
                .get(clean_owner, {})
                .get(clean_source_id, {})
                .get(clean_version)
            )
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
        updated_all = {**current_all, clean_owner: updated_owner}
        _write_grants_sidecar(store, updated_all)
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
    with _grants_lock(store):
        sidecar = load_grants_sidecar(store)
        section = sidecar if sidecar is not None else store.data.get(GRANT_SECTION, {})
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


def _deterministic_grant_id(owner: str, source_id: str, version: str) -> str:
    digest = hashlib.sha256(f"{owner}\0{source_id}\0{version}".encode()).hexdigest()[:16]
    return f"grt_{digest}"


def resolve_grant_id(owner: str, source_id: str, version: str, grant: dict) -> str:
    raw_id = grant.get("id")
    if isinstance(raw_id, str) and _GRANT_ID_RE.fullmatch(raw_id.strip()):
        return raw_id.strip()
    return _deterministic_grant_id(owner, source_id, version)


def validate_selfserve_recipient(
    recipient: object,
    *,
    allowed_recipients: set[str] | frozenset[str] | None = None,
) -> str:
    """Strictly validate a self-service admin recipient against an explicit allowlist."""
    value = _require_text(recipient, "接收方地址", max_len=256)
    if any(ch.isspace() for ch in value):
        raise StoreError("接收方地址不能包含空白字符", "invalid_grant", 422)
    allowset = (
        _SELF_SERVE_ALLOWED_RECIPIENT_SET
        if allowed_recipients is None
        else frozenset(allowed_recipients)
    )
    if value not in allowset:
        raise StoreError(
            "接收方不在管理员自助授权白名单中，禁止配置任意外部 URL",
            "invalid_grant",
            422,
        )
    if value.startswith(HARNESS_URI_PREFIX):
        parse_harness_recipient(value)
    return value


def validate_selfserve_model(model: object) -> str:
    value = _require_text(model, "模型名称", max_len=128)
    if not _MODEL_ID_RE.fullmatch(value):
        raise StoreError("模型标识格式无效", "invalid_grant", 422)
    return value


def serialize_admin_grant(
    owner: str,
    source_id: str,
    version: str,
    grant: dict,
    *,
    now_utc: datetime | None = None,
) -> dict:
    """Return an explicit non-secret view of an extraction grant (never exposes secrets/tokens)."""
    current = now_utc or datetime.now(UTC)
    allowed = grant.get("allowed") is True
    expires_at = str(grant.get("expires_at") or "")
    try:
        expired = datetime.fromisoformat(expires_at) <= current
    except (ValueError, TypeError):
        expired = True
    raw_limit = grant.get("limit")
    limit_cents = raw_limit if type(raw_limit) is int else None
    created_at = str(grant.get("created_at") or grant.get("granted_at") or "")
    revoked_at = grant.get("revoked_at")
    return {
        "id": resolve_grant_id(owner, source_id, version, grant),
        "owner": owner,
        "source_id": source_id,
        "version": version,
        "scope": "account" if version == WILDCARD_VERSION else "upload",
        "recipient": str(grant.get("recipient") or ""),
        "model": str(grant.get("model") or ""),
        "limit_cents": limit_cents,
        "free": bool(grant.get("free", False)),
        "active": allowed and not expired,
        "expired": expired,
        "allowed": allowed,
        "created_at": created_at,
        "expires_at": expires_at,
        "granted_by": str(grant.get("granted_by") or ""),
        "revoked_at": str(revoked_at) if isinstance(revoked_at, str) and revoked_at else None,
        "note": str(grant.get("note") or ""),
    }


def list_admin_grants(
    store,
    *,
    owner: str | None = None,
    include_revoked: bool = False,
) -> list[dict]:
    """List sanitized non-secret extraction grants for the admin self-service UI."""
    filter_owner = _validate_owner(owner) if owner is not None else None
    current_utc = datetime.now(UTC)
    items: list[dict] = []
    with _grants_lock(store):
        sidecar = load_grants_sidecar(store)
        section = sidecar if sidecar is not None else store.data.get(GRANT_SECTION, {})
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
                    if grant.get("allowed") is not True and not include_revoked:
                        continue
                    items.append(serialize_admin_grant(acct, sid, ver, grant, now_utc=current_utc))
    items.sort(key=lambda row: (not row["active"], row["created_at"]), reverse=False)
    return items


def grant_admin_extraction(
    store,
    *,
    owner: str,
    recipient: str,
    model: str,
    limit_cents: int,
    granted_by: str,
    version: str | None = None,
    ttl_days: int = SELF_SERVE_DEFAULT_TTL_DAYS,
    expires_at: str | None = None,
    preference_version: str = "admin-selfserve-v1",
    note: str = "",
    allowed_recipients: set[str] | frozenset[str] | None = None,
) -> dict:
    """Atomically write an admin self-service extraction grant to the 0o600 sidecar."""
    clean_owner = _validate_owner(owner)
    clean_granted_by = _validate_owner(granted_by)
    clean_recipient = validate_selfserve_recipient(recipient, allowed_recipients=allowed_recipients)
    clean_model = validate_selfserve_model(model)
    clean_pref = _require_text(preference_version, "偏好版本", max_len=64)
    if (
        type(limit_cents) is not int
        or not SELF_SERVE_MIN_LIMIT_CENTS <= limit_cents <= SELF_SERVE_MAX_LIMIT_CENTS
    ):
        raise StoreError(
            f"额度上限须为 {SELF_SERVE_MIN_LIMIT_CENTS} 至 {SELF_SERVE_MAX_LIMIT_CENTS} 的整数分",
            "invalid_grant",
            422,
        )
    if not isinstance(note, str) or len(note.strip()) > 500 or _CONTROL_RE.search(note):
        raise StoreError("备注无效或超长", "invalid_grant", 422)

    if expires_at is not None:
        clean_expiry = _validate_expiry(expires_at)
    else:
        if type(ttl_days) is not int or not 1 <= ttl_days <= SELF_SERVE_MAX_TTL_DAYS:
            raise StoreError(
                f"有效天数须为 1 至 {SELF_SERVE_MAX_TTL_DAYS} 的整数",
                "invalid_grant",
                422,
            )
        clean_expiry = (datetime.now(UTC) + timedelta(days=ttl_days)).isoformat()

    if version is not None:
        clean_source_id, clean_version = _validate_source(version)
    else:
        clean_source_id, clean_version = WILDCARD_SOURCE_ID, WILDCARD_VERSION

    terms = controls.terms_for(limit_cents, limit_cents, 0)
    created_ts = now()
    grant_id = f"grt_{uuid.uuid4().hex[:16]}"
    grant_entry: dict = {
        "id": grant_id,
        "allowed": True,
        "recipient": clean_recipient,
        "model": clean_model,
        "preference_version": clean_pref,
        "expires_at": clean_expiry,
        "free": False,
        "limit": terms["limit"],
        "upper_bound": terms["upper_bound"],
        "fixed_charge": 0,
        "failure_charge": terms["failure_charge"],
        "created_at": created_ts,
        "granted_at": created_ts,
        "granted_by": clean_granted_by,
    }
    if note.strip():
        grant_entry["note"] = note.strip()

    with _grants_lock(store):
        sidecar = load_grants_sidecar(store)
        current_all = (
            dict(sidecar) if sidecar is not None else dict(store.data.get(GRANT_SECTION, {}))
        )
        owner_grants = current_all.get(clean_owner, {})
        source_grants = owner_grants.get(clean_source_id, {})
        updated_owner = {
            **owner_grants,
            clean_source_id: {**source_grants, clean_version: grant_entry},
        }
        updated_all = {**current_all, clean_owner: updated_owner}
        _write_grants_sidecar(store, updated_all)

    log.info(
        "research_rsi_admin_grant_saved",
        grant_id=grant_id,
        owner=clean_owner,
        scope="account" if clean_version == WILDCARD_VERSION else "upload",
        recipient=clean_recipient,
        model=clean_model,
        limit_cents=limit_cents,
        granted_by=clean_granted_by,
    )
    return serialize_admin_grant(clean_owner, clean_source_id, clean_version, grant_entry)


def revoke_admin_extraction_grant(
    store,
    *,
    grant_id: str,
    revoked_by: str,
    reason: str = "",
) -> dict:
    """Atomically revoke an extraction grant by its ID in the 0o600 sidecar."""
    clean_id = _require_text(grant_id, "授权编号", max_len=128)
    if not _GRANT_ID_RE.fullmatch(clean_id):
        raise StoreError("授权编号格式无效", "invalid_grant", 422)
    clean_revoked_by = _validate_owner(revoked_by)
    if not isinstance(reason, str) or len(reason.strip()) > 500 or _CONTROL_RE.search(reason):
        raise StoreError("撤权原因无效或超长", "invalid_grant", 422)

    with _grants_lock(store):
        sidecar = load_grants_sidecar(store)
        current_all = (
            dict(sidecar) if sidecar is not None else dict(store.data.get(GRANT_SECTION, {}))
        )
        matched: tuple[str, str, str, dict] | None = None
        for acct, by_source in current_all.items():
            if not isinstance(by_source, dict):
                continue
            for sid, by_version in by_source.items():
                if not isinstance(by_version, dict):
                    continue
                for ver, entry in by_version.items():
                    if not isinstance(entry, dict):
                        continue
                    if resolve_grant_id(acct, sid, ver, entry) == clean_id:
                        matched = (acct, sid, ver, entry)
                        break
                if matched is not None:
                    break
            if matched is not None:
                break

        if matched is None:
            raise StoreError("未找到对应的模型提取授权", "grant_not_found", 404)

        acct, sid, ver, existing = matched
        if existing.get("allowed") is False:
            return serialize_admin_grant(acct, sid, ver, existing)

        revoked = {
            **existing,
            "id": clean_id,
            "allowed": False,
            "revoked_at": now(),
            "revoked_by": clean_revoked_by,
        }
        if reason.strip():
            revoked["revoke_reason"] = reason.strip()

        owner_grants = current_all.get(acct, {})
        source_grants = owner_grants.get(sid, {})
        updated_owner = {
            **owner_grants,
            sid: {**source_grants, ver: revoked},
        }
        updated_all = {**current_all, acct: updated_owner}
        _write_grants_sidecar(store, updated_all)

    log.info(
        "research_rsi_admin_grant_revoked",
        grant_id=clean_id,
        owner=acct,
        revoked_by=clean_revoked_by,
    )
    return serialize_admin_grant(acct, sid, ver, revoked)
