"""Shared constants, sanitization helpers, proxy validation, and Windows Job object support."""

from __future__ import annotations

import errno
import ipaddress
import os
import re
import socket
import time
from typing import Any
from urllib.parse import urlsplit

MAX_OUTPUT = 65536
BUILD_MAX_OUTPUT = 2 * 1024 * 1024
IMAGE = "research-workbench:local"
_ID = re.compile(r"[a-f0-9]{64}")
_IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}")
_IMAGE_FORMAT = (
    '{"id":{{json .Id}},"runtime":'
    '{{json (index .Config.Labels "io.research-workbench.runtime")}}}'
)
_CONTAINER_FORMAT = (
    '{"id":{{json .Id}},"image":{{json .Image}},'
    '"project":{{json (index .Config.Labels "com.docker.compose.project")}},'
    '"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
    '"installation":{{json (index .Config.Labels "io.research-workbench.installation")}},'
    '"runtime":{{json (index .Config.Labels "io.research-workbench.runtime")}},'
    '"launch":{{json (index .Config.Labels "io.research-workbench.launch")}},'
    '"working_dir":{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},'
    '"running":{{json .State.Running}},"state":{{json .State.Status}},'
    '"health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}"none"{{end}},'
    '"ports":{{json .NetworkSettings.Ports}},'
    '"mounts":[{{range $i,$m := .Mounts}}{{if $i}},{{end}}'
    '{"Source":{{json $m.Source}},"Destination":{{json $m.Destination}},'
    '"Type":{{json $m.Type}},"RW":{{json $m.RW}}}{{end}}],'
    '"tmpfs":{{json .HostConfig.Tmpfs}}}'
)
_PREPARER_FORMAT = (
    '{"id":{{json .Id}},"image":{{json .Image}},'
    '"installation":{{json (index .Config.Labels "io.research-workbench.installation")}},'
    '"runtime":{{json (index .Config.Labels "io.research-workbench.runtime")}},'
    '"launch":{{json (index .Config.Labels "io.research-workbench.launch")}},'
    '"running":{{json .State.Running}},"state":{{json .State.Status}},'
    '"exit_code":{{json .State.ExitCode}},"ports":{{json .NetworkSettings.Ports}},'
    '"entrypoint":{{json .Config.Entrypoint}},"command":{{json .Config.Cmd}},'
    '"mounts":[{{range $i,$m := .Mounts}}{{if $i}},{{end}}'
    '{"Source":{{json $m.Source}},"Destination":{{json $m.Destination}},'
    '"Type":{{json $m.Type}},"RW":{{json $m.RW}}}{{end}}],'
    '"tmpfs":{{json .HostConfig.Tmpfs}}}'
)


class ControlError(RuntimeError):
    """Path-free issue code suitable for CLI output."""

    def __init__(self, code: str, *related: str):
        self.code = code
        self.related = related
        super().__init__(code)


def _tmpfs_options(value: Any) -> dict[str, str | int]:
    """Compare explicit mount semantics; reject unknown and repeated options."""
    if not isinstance(value, str):
        raise ControlError("docker_ownership_mismatch")
    parsed: dict[str, str | int] = {}
    for option in value.split(","):
        key, separator, raw = option.partition("=")
        if key in parsed:
            raise ControlError("docker_ownership_mismatch")
        if key in {"rw", "nosuid", "nodev", "noexec"} and not separator:
            parsed[key] = "enabled"
        elif key in {"uid", "gid", "mode", "size"} and separator:
            pattern = r"[0-7]+" if key == "mode" else r"[0-9]+"
            multiplier = 1
            if key == "size" and raw[-1:].lower() in {"k", "m", "g"}:
                multiplier = {"k": 1024, "m": 1024**2, "g": 1024**3}[raw[-1].lower()]
                raw = raw[:-1]
            if len(raw) > 20 or not re.fullmatch(pattern, raw):
                raise ControlError("docker_ownership_mismatch")
            parsed[key] = int(raw, 8 if key == "mode" else 10) * multiplier
        else:
            raise ControlError("docker_ownership_mismatch")
    return parsed


def result(*issues: str, **facts: Any) -> dict[str, Any]:
    return {"schema_version": 1, "ok": not issues, "issues": list(issues), **facts}


def safe_log_text(value: str) -> str:
    """Suppress authentication-bearing lines and terminal controls before display."""
    output = []
    value = "".join(c for c in value if c == "\n" or c.isprintable())
    for line in value.splitlines():
        if len(line) > 4096 or re.search(
            r"token|cookie|authorization|bearer|password|secret|api[_ -]?key|credential",
            line,
            re.IGNORECASE,
        ):
            output.append("[sensitive or oversized log line omitted]\n")
        else:

            def redact_url(match, *, line=line):
                raw = match.group(0)
                try:
                    parsed = urlsplit(raw)
                    host = parsed.hostname or ""
                    local = host in {"localhost", "host.docker.internal"}
                    try:
                        local = local or ipaddress.ip_address(host).is_loopback
                    except ValueError:
                        pass
                    sensitive = (
                        parsed.scheme.startswith("socks")
                        or "@" in raw
                        or local
                        or "proxy" in line.lower()
                    )
                except ValueError:
                    sensitive = True
                return "[transport URL omitted]" if sensitive else raw

            output.append(
                re.sub(r"\b(?:https?|socks[45]h?)://\S+", redact_url, line, flags=re.IGNORECASE)
                + "\n"
            )
    return "".join(output)


class _WindowsProcessJob:
    """Own descendants before a suspended command can execute any user code."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("ProcessTime", ctypes.c_longlong),
                ("JobTime", ctypes.c_longlong),
                ("Flags", wintypes.DWORD),
                ("MinWorkingSet", ctypes.c_size_t),
                ("MaxWorkingSet", ctypes.c_size_t),
                ("ActiveProcesses", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("Priority", wintypes.DWORD),
                ("Scheduling", wintypes.DWORD),
            ]

        class Counters(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_ulonglong)
                for name in (
                    "ReadOps",
                    "WriteOps",
                    "OtherOps",
                    "ReadBytes",
                    "WriteBytes",
                    "OtherBytes",
                )
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("Basic", BasicLimits),
                ("IO", Counters),
                ("ProcessMemory", ctypes.c_size_t),
                ("JobMemory", ctypes.c_size_t),
                ("PeakProcessMemory", ctypes.c_size_t),
                ("PeakJobMemory", ctypes.c_size_t),
            ]

        class Accounting(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_longlong)
                for name in ("TotalUser", "TotalKernel", "PeriodUser", "PeriodKernel")
            ] + [
                (name, wintypes.DWORD)
                for name in (
                    "PageFaults",
                    "TotalProcesses",
                    "ActiveProcesses",
                    "TerminatedProcesses",
                )
            ]

        self.accounting_type = Accounting
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        self.kernel.SetInformationJobObject.restype = wintypes.BOOL
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        self.kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.kernel.TerminateJobObject.restype = wintypes.BOOL
        self.kernel.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        self.kernel.QueryInformationJobObject.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ControlError("runtime_process_tree_unavailable")
        limits = ExtendedLimits()
        limits.Basic.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
        if not self.kernel.SetInformationJobObject(
            self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            self.close()
            raise ControlError("runtime_process_tree_unavailable")

    def attach_and_resume(self, process) -> None:
        import ctypes
        from ctypes import wintypes

        if not self.kernel.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ControlError("runtime_process_tree_unavailable")
        resume = ctypes.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = [wintypes.HANDLE]
        resume.restype = wintypes.LONG
        if resume(int(process._handle)) < 0:
            raise ControlError("runtime_process_tree_unavailable")

    def terminate(self) -> None:
        import ctypes

        if not self.kernel.TerminateJobObject(self.handle, 1):
            raise ControlError("runtime_process_tree_cleanup_failed")
        deadline = time.monotonic() + 5
        while True:
            accounting = self.accounting_type()
            if not self.kernel.QueryInformationJobObject(
                self.handle, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None
            ):
                raise ControlError("runtime_process_tree_cleanup_failed")
            if accounting.ActiveProcesses == 0:
                break
            if time.monotonic() >= deadline:
                raise ControlError("runtime_process_tree_cleanup_failed")
            time.sleep(0.02)

    def close(self) -> None:
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def minimal_environment() -> dict[str, str]:
    # Docker CLI discovers Desktop context under HOME. Do not inherit Docker
    # endpoint/TLS/Compose overrides or arbitrary credential-valued variables.
    keys = ("PATH", "HOME", "USERPROFILE", "SystemRoot", "WINDIR", "PATHEXT")
    return {**{key: os.environ[key] for key in keys if key in os.environ}, "LC_ALL": "C"}


def _checked_cli_proxy(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 1024
        or any(ord(c) < 33 or ord(c) > 126 for c in value)
    ):
        raise ValueError("proxy")
    parsed = urlsplit(value)
    if not re.fullmatch(
        r"https?://(?:[A-Za-z0-9.]+|\[[0-9A-Fa-f:.]+\]):[0-9]{1,5}", value, re.IGNORECASE
    ):
        raise ValueError("proxy")
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or "?" in value
        or "#" in value
        or "\\" in value
        or "%" in value
        or not parsed.hostname
        or parsed.port is None
        or not 1 <= parsed.port <= 65535
    ):
        raise ValueError("proxy")
    host = parsed.hostname
    if host != "localhost":
        address = ipaddress.ip_address(host)
        if not address.is_loopback:
            raise ValueError("proxy")
        host = str(address)
    authority = f"[{host}]" if ":" in host else host
    return f"{parsed.scheme}://{authority}:{parsed.port}"


def _checked_no_proxy(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 2048
        or any(ord(c) < 32 or ord(c) > 126 for c in value)
    ):
        raise ValueError("bypass")
    tokens = [token.strip() for token in value.split(",")]
    if len(tokens) > 64 or any(not token or len(token) > 253 for token in tokens):
        raise ValueError("bypass")
    for token in tokens:
        if token == "*":
            continue
        try:
            if "/" in token:
                ipaddress.ip_network(token, strict=False)
            else:
                ipaddress.ip_address(token)
            continue
        except ValueError:
            if "/" in token:
                raise ValueError("bypass") from None
        domain = token.removeprefix("*.") if token.startswith("*.") else token.removeprefix(".")
        if not domain or any(
            not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in domain.split(".")
        ):
            raise ValueError("bypass")
    return ",".join(tokens)


def _docker_cli_proxies():
    """Docker-only validated transport settings; never log supplied values."""
    environment, issues = {}, []
    for upper, checker in (
        ("HTTP_PROXY", _checked_cli_proxy),
        ("HTTPS_PROXY", _checked_cli_proxy),
        ("NO_PROXY", _checked_no_proxy),
    ):
        values = [os.environ[key] for key in (upper, upper.lower()) if key in os.environ]
        if not values or all(value == "" for value in values):
            continue
        try:
            checked = [checker(value) for value in values]
            if len(set(checked)) != 1:
                raise ValueError("conflict")
            environment[upper] = environment[upper.lower()] = checked[0]
        except (ValueError, TypeError, OverflowError):
            issues.append(
                "docker_no_proxy_invalid" if upper == "NO_PROXY" else "docker_proxy_invalid"
            )
    if any(key in environment for key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY")):
        bypass = list(
            dict.fromkeys(
                [*environment.get("NO_PROXY", "").split(","), "localhost", "127.0.0.1", "::1"]
            )
        )
        environment["NO_PROXY"] = environment["no_proxy"] = ",".join(
            token for token in bypass if token
        )
    return environment, list(dict.fromkeys(issues))


def port_busy(port: int) -> bool:
    # Bind also detects non-listening reservations; connect-only checks miss them.
    for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.bind((address, port))
        except OSError as error:
            if error.errno in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL):
                continue
            return True
    return False
