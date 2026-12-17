"""Stdlib-only Windows NTFS owner and protected-DACL verification (fail closed)."""

from __future__ import annotations

import ctypes
import logging
import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SYSTEM_SID = "S-1-5-18"
ADMINISTRATORS_SID = "S-1-5-32-544"
CREATOR_OWNER_SID = "S-1-3-0"

SE_FILE_OBJECT = 1
OWNER_SECURITY_INFORMATION = 0x00000001
DACL_SECURITY_INFORMATION = 0x00000004
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000

READ_CONTROL = 0x00020000
WRITE_DAC = 0x00040000
FILE_READ_ATTRIBUTES = 0x00000080
FILE_SHARE_ALL = 0x00000007
OPEN_EXISTING = 3
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
REPARSE_POINT_ATTRIBUTE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

TOKEN_QUERY = 0x0008
TOKEN_USER_CLASS = 1
TOKEN_OWNER_CLASS = 4

ACL_SIZE_INFORMATION_CLASS = 2
ACL_REVISION = 2
ACCESS_ALLOWED_ACE_TYPE = 0
ACCESS_DENIED_ACE_TYPE = 1
OBJECT_INHERIT_ACE = 0x1
CONTAINER_INHERIT_ACE = 0x2
INHERIT_ONLY_ACE = 0x8
FILE_ALL_ACCESS = 0x001F01FF
ERROR_INSUFFICIENT_BUFFER = 122


class WindowsAclError(OSError):
    """Fail-closed Windows NTFS ownership or DACL validation error."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class WindowsAceFact:
    """One parsed ACE entry from a Windows NTFS DACL."""

    ace_type: int
    sid: str
    mask: int
    ace_flags: int = 0


@dataclass(frozen=True, slots=True)
class WindowsAclSnapshot:
    """Owner SID and DACL entries observed on a Windows NTFS object."""

    owner_sid: str
    dacl_aces: tuple[WindowsAceFact, ...] | None


def validate_acl_snapshot(
    snapshot: WindowsAclSnapshot,
    *,
    current_user_sid: str,
    current_owner_sid: str,
) -> None:
    """Validate owner SID and DACL trustees against strict private boundaries.

    Allows only the current process user/default-owner as object owner, rejects
    NULL DACLs, rejects unknown ACE types, and rejects any ACCESS_ALLOWED ACE
    granting access to any principal outside {current_user, SYSTEM, Administrators}
    (plus inherit-only CREATOR OWNER metadata that grants no access to this object).
    """
    if not current_user_sid or not current_owner_sid or not snapshot.owner_sid:
        raise WindowsAclError("windows_acl_identity_missing")
    allowed_owners = {current_user_sid}
    if current_owner_sid in {current_user_sid, ADMINISTRATORS_SID}:
        allowed_owners.add(current_owner_sid)
    if snapshot.owner_sid not in allowed_owners:
        raise WindowsAclError("windows_acl_owner_mismatch")
    if snapshot.dacl_aces is None:
        raise WindowsAclError("windows_acl_null_dacl")
    allowed_trustees = {current_user_sid, SYSTEM_SID, ADMINISTRATORS_SID}
    user_has_allow = False
    admin_has_allow = False
    for ace in snapshot.dacl_aces:
        if ace.ace_type == ACCESS_DENIED_ACE_TYPE:
            continue
        if ace.ace_type != ACCESS_ALLOWED_ACE_TYPE:
            raise WindowsAclError("windows_acl_unsupported_ace")
        if ace.sid == CREATOR_OWNER_SID and bool(ace.ace_flags & INHERIT_ONLY_ACE):
            continue
        if ace.sid not in allowed_trustees:
            raise WindowsAclError("windows_acl_broad_trustee")
        if not (ace.ace_flags & INHERIT_ONLY_ACE):
            if ace.sid == current_user_sid:
                user_has_allow = True
            elif ace.sid == ADMINISTRATORS_SID:
                admin_has_allow = True
    if not user_has_allow and not (current_owner_sid == ADMINISTRATORS_SID and admin_has_allow):
        raise WindowsAclError("windows_acl_owner_access_missing")


class _FileTime(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", ctypes.c_uint32),
        ("dwHighDateTime", ctypes.c_uint32),
    ]


class _ByHandleFileInformation(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", ctypes.c_uint32),
        ("ftCreationTime", _FileTime),
        ("ftLastAccessTime", _FileTime),
        ("ftLastWriteTime", _FileTime),
        ("dwVolumeSerialNumber", ctypes.c_uint32),
        ("nFileSizeHigh", ctypes.c_uint32),
        ("nFileSizeLow", ctypes.c_uint32),
        ("nNumberOfLinks", ctypes.c_uint32),
        ("nFileIndexHigh", ctypes.c_uint32),
        ("nFileIndexLow", ctypes.c_uint32),
    ]


class _AclSizeInformation(ctypes.Structure):
    _fields_ = [
        ("AceCount", ctypes.c_uint32),
        ("AclBytesInUse", ctypes.c_uint32),
        ("AclBytesFree", ctypes.c_uint32),
    ]


class _AceHeader(ctypes.Structure):
    _fields_ = [
        ("AceType", ctypes.c_ubyte),
        ("AceFlags", ctypes.c_ubyte),
        ("AceSize", ctypes.c_uint16),
    ]


class _AccessAce(ctypes.Structure):
    _fields_ = [
        ("Header", _AceHeader),
        ("Mask", ctypes.c_uint32),
        ("SidStart", ctypes.c_uint32),
    ]


def _win32_libs():
    if os.name != "nt":
        raise WindowsAclError("windows_acl_unavailable")
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except (AttributeError, OSError) as exc:
        raise WindowsAclError("windows_acl_unavailable") from exc

    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.GetFileInformationByHandle.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_ByHandleFileInformation),
    ]
    kernel32.GetFileInformationByHandle.restype = ctypes.c_int

    advapi32.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.OpenProcessToken.restype = ctypes.c_int
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    advapi32.GetTokenInformation.restype = ctypes.c_int
    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.ConvertSidToStringSidW.restype = ctypes.c_int
    advapi32.ConvertStringSidToSidW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.ConvertStringSidToSidW.restype = ctypes.c_int
    advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
    advapi32.GetLengthSid.restype = ctypes.c_uint32
    advapi32.GetSecurityInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetSecurityInfo.restype = ctypes.c_uint32
    advapi32.SetSecurityInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.SetSecurityInfo.restype = ctypes.c_uint32
    advapi32.GetAclInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    advapi32.GetAclInformation.restype = ctypes.c_int
    advapi32.GetAce.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetAce.restype = ctypes.c_int
    advapi32.InitializeAcl.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    advapi32.InitializeAcl.restype = ctypes.c_int
    advapi32.AddAccessAllowedAceEx.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    advapi32.AddAccessAllowedAceEx.restype = ctypes.c_int
    return advapi32, kernel32


def _sid_to_string(advapi32, kernel32, psid: int | ctypes.c_void_p) -> str:
    if not psid:
        raise WindowsAclError("windows_acl_sid_missing")
    raw_ptr = ctypes.c_void_p()
    if not advapi32.ConvertSidToStringSidW(psid, ctypes.byref(raw_ptr)):
        raise WindowsAclError("windows_acl_sid_convert_failed")
    try:
        value = ctypes.wstring_at(raw_ptr.value)
        if not value:
            raise WindowsAclError("windows_acl_sid_convert_failed")
        return value
    finally:
        if raw_ptr.value:
            kernel32.LocalFree(raw_ptr)


def _token_sid(advapi32, kernel32, token: ctypes.c_void_p, info_class: int) -> str:
    required = ctypes.c_uint32(0)
    ctypes.set_last_error(0)
    probe_ok = advapi32.GetTokenInformation(token, info_class, None, 0, ctypes.byref(required))
    if (
        probe_ok != 0
        or ctypes.get_last_error() != ERROR_INSUFFICIENT_BUFFER
        or required.value < ctypes.sizeof(ctypes.c_void_p)
    ):
        raise WindowsAclError("windows_acl_token_query_failed")
    buf = ctypes.create_string_buffer(required.value)
    if not advapi32.GetTokenInformation(
        token, info_class, buf, required.value, ctypes.byref(required)
    ):
        raise WindowsAclError("windows_acl_token_query_failed")
    psid = ctypes.c_void_p.from_buffer(buf).value
    return _sid_to_string(advapi32, kernel32, psid)


def current_process_sids() -> tuple[str, str]:
    """Return (TokenUser SID, TokenOwner SID) for the current Windows process."""
    advapi32, kernel32 = _win32_libs()
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)
    ):
        raise WindowsAclError("windows_acl_token_open_failed")
    try:
        user_sid = _token_sid(advapi32, kernel32, token, TOKEN_USER_CLASS)
        owner_sid = _token_sid(advapi32, kernel32, token, TOKEN_OWNER_CLASS)
        return user_sid, owner_sid
    finally:
        if token.value:
            kernel32.CloseHandle(token)


def _open_no_reparse_handle(path: Path, *, access: int, is_dir: bool) -> int:
    import _winapi

    _advapi32, kernel32 = _win32_libs()
    before = path.lstat()
    if (
        stat.S_ISLNK(before.st_mode)
        or bool(getattr(before, "st_file_attributes", 0) & REPARSE_POINT_ATTRIBUTE)
        or (not stat.S_ISDIR(before.st_mode) if is_dir else not stat.S_ISREG(before.st_mode))
        or (not is_dir and before.st_nlink != 1)
    ):
        raise WindowsAclError("windows_acl_unsafe_target")
    flags = FILE_FLAG_OPEN_REPARSE_POINT | (FILE_FLAG_BACKUP_SEMANTICS if is_dir else 0)
    handle = _winapi.CreateFile(
        str(path), access | FILE_READ_ATTRIBUTES, FILE_SHARE_ALL, 0, OPEN_EXISTING, flags, 0
    )
    try:
        info = _ByHandleFileInformation()
        if not kernel32.GetFileInformationByHandle(ctypes.c_void_p(handle), ctypes.byref(info)):
            raise WindowsAclError("windows_acl_handle_query_failed")
        attrs = int(info.dwFileAttributes)
        if (
            bool(attrs & REPARSE_POINT_ATTRIBUTE)
            or bool(attrs & FILE_ATTRIBUTE_DIRECTORY) != is_dir
            or (not is_dir and int(info.nNumberOfLinks) != 1)
        ):
            raise WindowsAclError("windows_acl_unsafe_target")
        after = path.lstat()
        if (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino):
            raise WindowsAclError("windows_acl_target_changed")
    except BaseException:
        _winapi.CloseHandle(handle)
        raise
    return handle


def inspect_windows_acl(path: Path, *, is_dir: bool) -> WindowsAclSnapshot:
    """Read Owner SID and DACL directly from a no-reparse Windows handle."""
    advapi32, kernel32 = _win32_libs()
    import _winapi

    handle = _open_no_reparse_handle(path, access=READ_CONTROL, is_dir=is_dir)
    sd = ctypes.c_void_p()
    try:
        owner_sid_ptr = ctypes.c_void_p()
        dacl_ptr = ctypes.c_void_p()
        status = advapi32.GetSecurityInfo(
            ctypes.c_void_p(handle),
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            ctypes.byref(owner_sid_ptr),
            None,
            ctypes.byref(dacl_ptr),
            None,
            ctypes.byref(sd),
        )
        if status != 0:
            log.warning("windows_acl_query_failed status=%s", int(status))
            raise WindowsAclError("windows_acl_query_failed")
        owner_sid = _sid_to_string(advapi32, kernel32, owner_sid_ptr.value)
        if not dacl_ptr.value:
            return WindowsAclSnapshot(owner_sid=owner_sid, dacl_aces=None)
        info = _AclSizeInformation()
        if not advapi32.GetAclInformation(
            dacl_ptr,
            ctypes.byref(info),
            ctypes.sizeof(info),
            ACL_SIZE_INFORMATION_CLASS,
        ):
            raise WindowsAclError("windows_acl_dacl_info_failed")
        aces: list[WindowsAceFact] = []
        sid_offset = _AccessAce.SidStart.offset
        for index in range(info.AceCount):
            ace_ptr = ctypes.c_void_p()
            if not advapi32.GetAce(dacl_ptr, index, ctypes.byref(ace_ptr)) or not ace_ptr.value:
                raise WindowsAclError("windows_acl_ace_read_failed")
            header = _AceHeader.from_address(ace_ptr.value)
            if header.AceType in (ACCESS_ALLOWED_ACE_TYPE, ACCESS_DENIED_ACE_TYPE):
                if header.AceSize < sid_offset + 8:
                    raise WindowsAclError("windows_acl_ace_corrupt")
                access_ace = _AccessAce.from_address(ace_ptr.value)
                trustee_sid = _sid_to_string(advapi32, kernel32, ace_ptr.value + sid_offset)
                aces.append(
                    WindowsAceFact(
                        ace_type=int(header.AceType),
                        sid=trustee_sid,
                        mask=int(access_ace.Mask),
                        ace_flags=int(header.AceFlags),
                    )
                )
            else:
                aces.append(
                    WindowsAceFact(
                        ace_type=int(header.AceType),
                        sid="",
                        mask=0,
                        ace_flags=int(header.AceFlags),
                    )
                )
        return WindowsAclSnapshot(owner_sid=owner_sid, dacl_aces=tuple(aces))
    finally:
        if sd.value:
            kernel32.LocalFree(sd)
        _winapi.CloseHandle(handle)


def validate_windows_private_path(path: Path, *, is_dir: bool) -> None:
    """Verify Windows NTFS ownership and DACL fail-closed for one private path."""
    try:
        user_sid, owner_sid = current_process_sids()
        snapshot = inspect_windows_acl(path, is_dir=is_dir)
        validate_acl_snapshot(
            snapshot,
            current_user_sid=user_sid,
            current_owner_sid=owner_sid,
        )
    except WindowsAclError:
        raise
    except (ImportError, AttributeError, OSError, TypeError, ValueError) as exc:
        log.warning("windows_acl_validation_failed error_type=%s", type(exc).__name__)
        raise WindowsAclError("windows_acl_validation_failed") from exc


def validate_windows_owner(path: Path, *, is_dir: bool) -> None:
    """Verify only that the object owner SID belongs to the current Windows process."""
    try:
        user_sid, owner_sid = current_process_sids()
        snapshot = inspect_windows_acl(path, is_dir=is_dir)
        allowed_owners = {user_sid}
        if owner_sid in {user_sid, ADMINISTRATORS_SID}:
            allowed_owners.add(owner_sid)
        if not snapshot.owner_sid or snapshot.owner_sid not in allowed_owners:
            raise WindowsAclError("windows_acl_owner_mismatch")
    except WindowsAclError:
        raise
    except (ImportError, AttributeError, OSError, TypeError, ValueError) as exc:
        log.warning("windows_acl_owner_check_failed error_type=%s", type(exc).__name__)
        raise WindowsAclError("windows_acl_validation_failed") from exc


def protect_windows_private_path(path: Path, *, is_dir: bool) -> None:
    """Apply an explicit protected DACL allowing only current user, SYSTEM, Administrators."""
    try:
        advapi32, kernel32 = _win32_libs()
        import _winapi

        # Refuse to mutate DACL on a foreign-owned object before calling SetSecurityInfo.
        validate_windows_owner(path, is_dir=is_dir)
        user_sid, _owner_sid = current_process_sids()
        trustees: Sequence[str] = tuple(dict.fromkeys((user_sid, SYSTEM_SID, ADMINISTRATORS_SID)))
        sid_ptrs: list[ctypes.c_void_p] = []
        try:
            acl_bytes = 8  # sizeof(ACL)
            for sid_str in trustees:
                ptr = ctypes.c_void_p()
                if not advapi32.ConvertStringSidToSidW(sid_str, ctypes.byref(ptr)) or not ptr.value:
                    raise WindowsAclError("windows_acl_sid_parse_failed")
                sid_ptrs.append(ptr)
                sid_len = advapi32.GetLengthSid(ptr)
                if sid_len == 0:
                    raise WindowsAclError("windows_acl_sid_length_failed")
                # sizeof(ACCESS_ALLOWED_ACE) - sizeof(DWORD) == 8
                acl_bytes += 8 + int(sid_len)
            acl_size = ((acl_bytes + 3) // 4) * 4
            acl_buf = ctypes.create_string_buffer(acl_size)
            if not advapi32.InitializeAcl(acl_buf, acl_size, ACL_REVISION):
                raise WindowsAclError("windows_acl_init_failed")
            ace_flags = (OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE) if is_dir else 0
            for ptr in sid_ptrs:
                if not advapi32.AddAccessAllowedAceEx(
                    acl_buf, ACL_REVISION, ace_flags, FILE_ALL_ACCESS, ptr
                ):
                    raise WindowsAclError("windows_acl_add_ace_failed")
            handle = _open_no_reparse_handle(path, access=WRITE_DAC | READ_CONTROL, is_dir=is_dir)
            try:
                status = advapi32.SetSecurityInfo(
                    ctypes.c_void_p(handle),
                    SE_FILE_OBJECT,
                    DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                    None,
                    None,
                    acl_buf,
                    None,
                )
                if status != 0:
                    log.warning("windows_acl_set_failed status=%s", int(status))
                    raise WindowsAclError("windows_acl_set_failed")
            finally:
                _winapi.CloseHandle(handle)
        finally:
            for ptr in sid_ptrs:
                if ptr.value:
                    kernel32.LocalFree(ptr)
        validate_windows_private_path(path, is_dir=is_dir)
    except WindowsAclError:
        raise
    except (ImportError, AttributeError, OSError, TypeError, ValueError) as exc:
        log.warning("windows_acl_protect_failed error_type=%s", type(exc).__name__)
        raise WindowsAclError("windows_acl_set_failed") from exc
