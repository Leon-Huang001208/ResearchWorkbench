"""Launch only an owned DSH instance with a fixed build and clean environment."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Literal, NotRequired, TypedDict

from core.observability import get_logger, setup_logging

from . import PINNED_DSH_COMMIT, RUNTIME_CONTRACT
from .capabilities.catalog import CapabilityCatalog
from .datahub.security import directory, load_control, read_file
from .datahub.task_contracts import TASKS
from .mcp_runtime.authorization import (
    AuthorizationError,
    AuthorizationManager,
    ExactToolAllowlist,
)
from .plugins import PluginService
from .runtime_state import runtime_state_directory
from .staged_runtime import verify_staged_runtime
from .store import StoreError

log = get_logger(__name__)
PINNED_COMMIT = PINNED_DSH_COMMIT
TABBIT_VERSION = "0.3.4"
TABBIT_SOURCE_COMMIT = "361ef61f4d42ae51d657ca1351acacd6b5db5d44"
TABBIT_VENDOR = Path(__file__).parents[2] / "vendor" / "dsh-tabbit" / TABBIT_VERSION
TABBIT_INSTANCE_PATTERN = re.compile(r"^[A-F0-9]{16}$")
MCP_INSTALLATION_PATTERN = re.compile(r"^mcp-installation-[a-f0-9]{32}$")
RESEARCH_PACKAGES = ("numpy", "pandas", "matplotlib", "openpyxl")


def _esm_specifier(path: Path, *, posix_style: bool = False) -> str:
    """Return a Node ESM module specifier safe on Windows (file:// URI) and POSIX."""
    if os.name == "nt":
        return path.resolve().as_uri()
    return path.as_posix() if posix_style else str(path)


def _clean_windows_env(
    *,
    node: str | None = None,
    include_profile: bool = True,
) -> dict[str, str]:
    """Build a minimal allowlisted Windows environment without ambient secrets."""
    import ntpath

    system_root = os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR") or r"C:\Windows"
    path_parts: list[str] = []
    if node:
        node_dir = ntpath.dirname(node)
        if node_dir:
            path_parts.append(node_dir)
    path_parts.extend((rf"{system_root}\System32", system_root))
    env: dict[str, str] = {
        "PATH": ";".join(dict.fromkeys(path_parts)),
        "LANG": "en_US.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "SYSTEMROOT": system_root,
        "WINDIR": os.environ.get("WINDIR") or system_root,
    }
    keys = ["COMSPEC", "PATHEXT", "TEMP", "TMP"]
    if include_profile:
        keys.extend(("USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA"))
    for key in keys:
        if value := os.environ.get(key):
            env[key] = value
    return env


def validate_research_python(python: Path) -> None:
    """Fail closed unless the configured runtime is Python 3.12 with CPU libraries."""
    if not python.is_absolute() or not python.is_file():
        raise RuntimeError("runtime_not_ready")
    probe = (
        "import json,sys;"
        f"packages={RESEARCH_PACKAGES!r};"
        "[__import__(name) for name in packages];"
        "print(json.dumps({'version':list(sys.version_info[:2]),'packages':list(packages)}))"
    )
    probe_env = (
        _clean_windows_env(include_profile=False)
        if os.name == "nt"
        else {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"}
    )
    probe_cwd = str(python.parent) if os.name == "nt" else "/"
    try:
        completed = subprocess.run(
            [str(python), "-I", "-B", "-c", probe],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
            env=probe_env,
            cwd=probe_cwd,
        )
        payload = json.loads(completed.stdout)
        if (
            completed.returncode != 0
            or not isinstance(payload, dict)
            or payload.get("version")
            != [RUNTIME_CONTRACT.python_major, RUNTIME_CONTRACT.python_minor]
            or payload.get("packages") != list(RESEARCH_PACKAGES)
        ):
            raise ValueError("unready")
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
    ) as exc:
        log.warning("research_runtime_readiness_failed", error_type=type(exc).__name__)
        raise RuntimeError("runtime_not_ready") from exc


def mcp_runtime_enabled() -> bool:
    if os.environ.get("RWB_TENANT_MODE") == "1":
        return False
    return os.environ.get("RESEARCH_MCP_RUNTIME_ENABLED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def model_credential_binding(staged: bool = False) -> list[str]:
    """The managed Docker launcher supplies public binding, never secret values."""
    backend = os.environ.get("RWB_MODEL_BACKEND")
    if backend is None:
        if staged:
            home = os.environ.get("RESEARCH_CREDENTIAL_HOME")
            if home != "/run/rwb-secrets/private":
                raise RuntimeError("docker_model_credential_binding_invalid")
            return [
                '        backend: "docker-encrypted-file"',
                f"        credentialHome: {json.dumps(home)}",
            ]
        return ['        backend: "native-keychain"']
    if backend != "docker-encrypted" or not staged or os.environ.get("RWB_DSH_STAGED") != "1":
        raise RuntimeError("model_credential_binding_invalid")
    instance = os.environ.get("RWB_MODEL_INSTANCE_ID", "")
    if not re.fullmatch(r"[0-9a-f]{32}", instance):
        raise RuntimeError("model_credential_binding_invalid")
    root = Path("/run/rwb-secrets/models")
    keys = Path("/run/rwb-model-key")
    # Validate loaded identity, key, permissions and aliases before publishing config.
    from .model_credentials import docker_backend

    docker_backend(root, keys, instance)
    return [
        "        backend: docker-encrypted",
        f"        instance: {json.dumps(instance)}",
        f"        credentialRoot: {json.dumps(str(root))}",
        f"        keyRoot: {json.dumps(str(keys))}",
    ]


def load_mcp_runtime_bindings(data: Path) -> list[dict[str, object]]:
    """Load exact Host-verified bindings for the next dedicated DSH start."""

    if not mcp_runtime_enabled():
        return []
    runtime_path = data / "mcp-runtime"
    if not runtime_path.exists():
        return []
    try:
        with directory(data, ("mcp-runtime",), private=True) as folder:
            try:
                raw = read_file(folder, "active.json", private=True, limit=256 * 1024)
            except StoreError:
                # A missing activation file is the normal installed-but-disabled state.
                if not (runtime_path / "active.json").exists():
                    return []
                raise
        value = json.loads(raw)
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != 1
            or not isinstance(value.get("installation_ids"), list)
        ):
            raise ValueError("invalid active manifest")
        installation_ids = value["installation_ids"]
        if (
            len(installation_ids) > 64
            or len(set(installation_ids)) != len(installation_ids)
            or any(
                not isinstance(item, str) or MCP_INSTALLATION_PATTERN.fullmatch(item) is None
                for item in installation_ids
            )
        ):
            raise ValueError("invalid active manifest")
        bindings = AuthorizationManager(data).active_bindings(set(installation_ids))
        if os.environ.get("RWB_TENANT_MODE") == "1" and installation_ids:
            from .mcp_runtime.installation_store import InstallationStore
            from .plugins.mcp_policy import managed_binding

            # Reject legacy/unmanaged activation before reading native credential
            # metadata or allowing a DSH process to advertise these Tools.
            plugin_index = data / "plugins/index.json"
            if plugin_index.is_symlink() or not plugin_index.is_file():
                raise ValueError("managed plugin approval required")
            plugins = json.loads(plugin_index.read_bytes())
            allowed = {
                iid
                for digest in plugins["active"].values()
                for iid in plugins["versions"][digest].get("mcp_bindings", {}).values()
            }
            if not set(installation_ids) <= allowed:
                raise ValueError("unmanaged MCP activation")
            manifests = InstallationStore(data)
            authorization = AuthorizationManager(data)
            snapshots = authorization.list_tools()
            for installation in installation_ids:
                managed_binding(
                    data,
                    manifests.get(installation),
                    [
                        tool
                        for tool in snapshots
                        if tool["installation_id"] == installation
                        and tool.get("status") == "active"
                    ],
                )
        if len(bindings) > 256:
            raise ValueError("too many MCP tool bindings")
        # Reuse the Host authorization contract so the DSH projection cannot
        # accidentally become more permissive than per-call admission.
        ExactToolAllowlist(bindings)
        return bindings
    except (
        AuthorizationError,
        OSError,
        StoreError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        log.error("mcp_runtime_bindings_load_failed", error_type=type(exc).__name__)
        raise RuntimeError("MCP Runtime 激活清单无效") from exc


def load_tabbit_config(data: Path) -> dict[str, object]:
    """Read the non-secret Tabbit switches used for the next Runtime start."""
    if os.environ.get("RWB_TENANT_MODE") == "1":
        return {"browser_enabled": False, "web_fetch_enabled": False, "instance_id": None}
    defaults: dict[str, object] = {
        "browser_enabled": True,
        "web_fetch_enabled": False,
        "instance_id": None,
    }
    path = data / ".control" / "tabbit.json"
    if not path.exists():
        return defaults
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError("Tabbit 配置文件无效") from exc
    if not isinstance(raw, dict):
        raise TypeError("Tabbit 配置文件无效")
    value = {**defaults, **raw}
    browser_enabled = value.get("browser_enabled")
    web_fetch_enabled = value.get("web_fetch_enabled")
    instance_id = value.get("instance_id")
    if not isinstance(browser_enabled, bool) or not isinstance(web_fetch_enabled, bool):
        raise TypeError("Tabbit 开关配置无效")
    if web_fetch_enabled and not browser_enabled:
        raise RuntimeError("Tabbit web_fetch 要求浏览器自动化同时开启")
    if instance_id is not None and (
        not isinstance(instance_id, str) or TABBIT_INSTANCE_PATTERN.fullmatch(instance_id) is None
    ):
        raise RuntimeError("Tabbit 实例 ID 无效")
    return value


def _atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    descriptor_open = True
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            descriptor_open = False
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except Exception:
        if descriptor_open:
            try:
                os.close(fd)
            except OSError as close_error:
                log.warning(
                    "runtime_atomic_descriptor_close_failed",
                    error_type=type(close_error).__name__,
                )
        try:
            Path(temporary).unlink(missing_ok=True)
        except OSError as cleanup_error:
            log.warning(
                "runtime_atomic_cleanup_failed",
                error_type=type(cleanup_error).__name__,
            )
        raise


def _tabbit_archive_parts(name: str) -> tuple[str, ...]:
    """Interpret npm tar member names with archive-native POSIX semantics."""
    if "\\" in name:
        raise RuntimeError("Tabbit 供应归档包含不安全路径")
    archive_path = PurePosixPath(name)
    parts = archive_path.parts
    if (
        archive_path.is_absolute()
        or len(parts) < 2
        or parts[0] != "package"
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise RuntimeError("Tabbit 供应归档包含不安全路径")
    return parts


def _profile_manifest(home: Path) -> tuple[Path, dict]:
    path = home / "profiles" / "web" / "package.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError("DSH Web Profile 清单无效") from exc
    if not isinstance(manifest, dict):
        raise TypeError("DSH Web Profile 清单无效")
    return path, manifest


def _append_profile_bundle(home: Path, name: str, version: str) -> None:
    path, manifest = _profile_manifest(home)
    dependencies = manifest.setdefault("dependencies", {})
    profile = manifest.setdefault("dsh", {}).setdefault("profile", {})
    bundles = profile.setdefault("bundles", [])
    if not isinstance(dependencies, dict) or not isinstance(bundles, list):
        raise TypeError("DSH Web Profile bundle 配置无效")
    dependencies[name] = version
    bundles[:] = [bundle for bundle in bundles if bundle != name]
    bundles.append(name)
    _atomic_json(path, manifest)


def stage_tabbit_package(vendor: Path, home: Path) -> dict:
    """Verify and extract the reviewed Tabbit archive into the private profile."""
    try:
        manifest = json.loads((vendor / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError("Tabbit 供应清单无效") from exc
    expected = {
        "name": "dsh-tabbit",
        "version": TABBIT_VERSION,
        "source_commit": TABBIT_SOURCE_COMMIT,
    }
    if not isinstance(manifest, dict) or any(
        manifest.get(key) != value for key, value in expected.items()
    ):
        raise RuntimeError("Tabbit 供应版本或来源不符")
    archive_name = f"dsh-tabbit-{TABBIT_VERSION}.tgz"
    if manifest.get("archive") != archive_name:
        raise RuntimeError("Tabbit 供应归档名称不符")
    archive = vendor / archive_name
    if not archive.is_file():
        raise RuntimeError("Tabbit 供应归档缺失")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != manifest.get("sha256"):
        raise RuntimeError("Tabbit 供应归档完整性校验失败")
    license_path = vendor / "LICENSE"
    license_digest = (
        hashlib.sha256(license_path.read_bytes()).hexdigest() if license_path.is_file() else None
    )
    if manifest.get("license") != "MIT" or license_digest != manifest.get("license_sha256"):
        raise RuntimeError("Tabbit 许可证完整性校验失败")
    expected_files = manifest.get("files")
    if (
        not isinstance(expected_files, list)
        or not expected_files
        or any(not isinstance(item, str) for item in expected_files)
    ):
        raise RuntimeError("Tabbit 供应文件清单无效")
    destination = home / "profiles" / "node_modules" / "dsh-tabbit"
    temporary = destination.with_name(".dsh-tabbit-staging")
    if temporary.exists():
        shutil.rmtree(temporary)
    temporary.mkdir(parents=True, mode=0o700)
    try:
        with tarfile.open(archive, "r:gz") as bundle:
            members = bundle.getmembers()
            if len(members) > 4096 or sum(item.size for item in members) > 16 * 1024 * 1024:
                raise RuntimeError("Tabbit 供应归档超过安全上限")
            checked_members = [(member, _tabbit_archive_parts(member.name)) for member in members]
            actual_files = sorted(
                PurePosixPath(*parts[1:]).as_posix()
                for member, parts in checked_members
                if member.isfile()
            )
            if actual_files != sorted(expected_files):
                raise RuntimeError("Tabbit 供应文件清单不匹配")
            for member, parts in checked_members:
                if member.issym() or member.islnk():
                    raise RuntimeError("Tabbit 供应归档包含不安全路径")
                relative = Path(*parts[1:])
                target = (temporary / relative).resolve()
                if not target.is_relative_to(temporary.resolve()):
                    raise RuntimeError("Tabbit 供应归档包含越界路径")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True, mode=0o700)
                    continue
                if not member.isfile():
                    raise RuntimeError("Tabbit 供应归档包含不支持的文件类型")
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                source = bundle.extractfile(member)
                if source is None:
                    raise RuntimeError("Tabbit 供应归档读取失败")
                with target.open("wb") as stream:
                    shutil.copyfileobj(source, stream)
        package = json.loads((temporary / "package.json").read_text(encoding="utf-8"))
        if package.get("name") != "dsh-tabbit" or package.get("version") != TABBIT_VERSION:
            raise RuntimeError("Tabbit 供应包身份校验失败")
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if destination.is_symlink():
            raise RuntimeError("Tabbit Profile 目标不可为符号链接")
        if destination.exists():
            shutil.rmtree(destination)
        os.replace(temporary, destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    _append_profile_bundle(home, "dsh-tabbit", TABBIT_VERSION)
    return manifest


def stage_tabbit_adapter(source: Path, home: Path) -> Path:
    """Stage the project adapter as the final private profile bundle."""
    if not source.is_file():
        raise RuntimeError("Research Tabbit adapter 缺失")
    destination = home / "profiles" / "node_modules" / "research-tabbit-adapter"
    if destination.is_symlink():
        raise RuntimeError("Research Tabbit adapter 目标不可为符号链接")
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    shutil.copyfile(source, destination / "index.mjs")
    (destination / "cordis.patch.yml").write_text(
        "- insert:\n" "    - id: research-tabbit-adapter\n" "      name: research-tabbit-adapter\n",
        encoding="utf-8",
    )
    _atomic_json(
        destination / "package.json",
        {
            "name": "research-tabbit-adapter",
            "version": "1.0.0",
            "private": True,
            "type": "module",
            "main": "./index.mjs",
            "exports": {".": "./index.mjs"},
            "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
        },
    )
    _append_profile_bundle(home, "research-tabbit-adapter", "1.0.0")
    return destination / "index.mjs"


def tabbit_overlay(config: dict[str, object], adapter_path: Path) -> str:
    """Build the startup-only overrides that prevent installation and updates."""
    browser = config["browser_enabled"] is True
    web_fetch = config["web_fetch_enabled"] is True
    return "\n".join(
        [
            "- id: tabbit-installer",
            "  disabled: true",
            "- id: tabbit-tool-browser",
            f"  disabled: {'false' if browser else 'true'}",
            "- id: tabbit-web-fetch",
            f"  disabled: {'false' if web_fetch else 'true'}",
            "- id: tool-web",
            "  config:",
            f"    fetch: {'true' if web_fetch else 'false'}",
            "    searchTimeoutMs: 60000",
            "- id: web",
            "  config:",
            "    searchProvider: deepseek-official",
            f"    fetchProvider: {'tabbit-browser' if web_fetch else 'http'}",
            "- id: research-tabbit-adapter",
            f"  name: {json.dumps(_esm_specifier(adapter_path, posix_style=True))}",
            "  config:",
            f"    browserEnabled: {'true' if browser else 'false'}",
            f"    webFetchEnabled: {'true' if web_fetch else 'false'}",
        ]
    )


def validate_tabbit_node(node: str) -> str:
    """Enforce the reviewed package's exact Node engine floor."""
    try:
        version = subprocess.check_output([node, "--version"], text=True, timeout=5).strip()
        match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("无法确认 Tabbit Runtime 的 Node.js 版本") from exc
    if match is None:
        raise RuntimeError("Tabbit Runtime 的 Node.js 版本格式无效")
    major, minor, _ = map(int, match.groups())
    if not (
        (major == RUNTIME_CONTRACT.node_major and minor >= RUNTIME_CONTRACT.node_minimum_minor)
        or (major == 22 and minor >= 19)
    ):
        raise RuntimeError("dsh-tabbit 0.3.4 要求 Node.js 22.19.x+ 或 24.x")
    return version.removeprefix("v")


def enabled_datahub_tools(data: Path | None = None) -> list[str]:
    """Keep all 52 canonical tools registered; the Broker decides availability per call."""

    del data
    return list(TASKS)


def prepare_runtime_module_fallback(source: Path, home: Path, node: str) -> int:
    """Heal DSH profile module links and reject dependencies outside the pinned tree."""
    module = source / "packages/boot/app-boot/lib/index.js"
    anchor = source / "apps/cli/package.json"
    if not module.is_file() or not anchor.is_file():
        raise RuntimeError("DSH 构建缺少 profile 模块；请重新构建固定源码")
    script = """
import { pathToFileURL } from 'node:url';
const [modulePath, anchor, home] = process.argv.slice(1);
const runtime = await import(pathToFileURL(modulePath).href);
const profile = runtime.loadProfile('dsh', 'web', anchor, home);
const resolution = await runtime.createRuntimeResolution({ installAnchor: anchor, profile, home });
console.log(JSON.stringify(resolution.entries.map(entry => entry.packageDir)));
"""
    if os.name == "nt":
        environment = {
            **_clean_windows_env(node=node),
            "HOME": str(home),
            "DSH_HOME": str(home),
            "DSH_TELEMETRY_DISABLED": "1",
        }
    else:
        environment = {
            "PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "LANG": "en_US.UTF-8",
            "HOME": str(home),
            "DSH_HOME": str(home),
            "DSH_TELEMETRY_DISABLED": "1",
        }
    try:
        result = subprocess.run(
            [
                node,
                "--input-type=module",
                "--eval",
                script,
                str(module),
                str(anchor),
                str(home),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("DSH profile 模块初始化失败") from exc

    try:
        packages = json.loads(result.stdout)
        if (
            not isinstance(packages, list)
            or not packages
            or not all(isinstance(item, str) for item in packages)
        ):
            raise ValueError("invalid module table")
        owned = (
            source.resolve(strict=True),
            home / "profiles/node_modules/dsh-tabbit",
            home / "profiles/node_modules/research-tabbit-adapter",
        )
        for item in packages:
            target = type(source)(item).resolve(strict=True)
            if not any(target.is_relative_to(root) for root in owned):
                raise RuntimeError("DSH profile 模块越出项目私有源码目录")
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError("DSH profile 模块目录无效") from exc
    log.info("research_runtime_module_resolution_verified", packages=len(packages))
    return len(packages)


class AcceptanceBudgetBridge(TypedDict):
    python: str
    bridge: str


class AcceptanceControl(TypedDict):
    modelCalls: int
    tool: NotRequired[str]
    profile: NotRequired[Literal["docker-text"]]
    installationId: NotRequired[str]
    maxOutputTokens: NotRequired[int]
    budgetBridge: NotRequired[AcceptanceBudgetBridge]


def validated_model_instance(staged: bool) -> str:
    """Authenticate only the managed AES binding with a stable instance identity."""
    if (
        sys.platform != "linux"
        or not staged
        or os.environ.get("RWB_DSH_STAGED") != "1"
        or os.environ.get("RWB_MODEL_BACKEND") != "docker-encrypted"
    ):
        log.warning("research_acceptance_model_binding_unavailable")
        raise RuntimeError("acceptance_control_invalid")
    # Reuse the current credential contract; never infer a Fernet instance from env.
    model_credential_binding(True)
    return os.environ["RWB_MODEL_INSTANCE_ID"]


def read_acceptance_budget(installation_id: str) -> Mapping[str, object]:
    """Read explicit, existing authorization; never discover or initialize it."""
    from .live_acceptance_budget import BudgetError, BudgetStore

    try:
        return BudgetStore(
            Path("/run/rwb-secrets/private/live-acceptance") / installation_id,
            installation_id,
        ).describe()
    except BudgetError as error:
        log.warning("research_acceptance_budget_rejected")
        raise RuntimeError(str(error)) from None


def live_acceptance_control(
    data: Path, port: int, *, staged: bool = False
) -> AcceptanceControl | None:
    """Bind optional, non-secret acceptance limits to one explicit owned acceptance instance."""
    raw = os.environ.get("RESEARCH_ACCEPTANCE_CONTROL")
    if raw is None:
        return None
    try:
        if len(raw) > 4096:
            raise ValueError()
        value = json.loads(raw)
        if not isinstance(value, dict) or value.get("dataHome") != str(data.resolve()):
            raise ValueError()
        docker_text = value.get("profile") == "docker-text"
        if docker_text:
            if (
                set(value)
                != {"dataHome", "profile", "installationId", "modelCalls", "maxOutputTokens"}
                or not staged
                or not isinstance(value["installationId"], str)
                or re.fullmatch(r"[a-f0-9]{32}", value["installationId"]) is None
                or type(value["modelCalls"]) is not int
                or not 1 <= value["modelCalls"] <= 3
                or type(value["maxOutputTokens"]) is not int
                or not 1 <= value["maxOutputTokens"] <= 512
            ):
                raise ValueError()
            if validated_model_instance(staged) != value["installationId"]:
                raise ValueError()
        elif (
            set(value) != {"dataHome", "modelCalls", "tool"}
            or port == 3081
            or type(value["modelCalls"]) is not int
            or not 1 <= value["modelCalls"] <= 6
            or value["tool"] != "get_fund_detail"
        ):
            raise ValueError()
    except (ValueError, TypeError):
        log.warning("research_acceptance_control_invalid")
        raise RuntimeError("acceptance_control_invalid") from None
    if docker_text:
        authorized = read_acceptance_budget(value["installationId"])
        if any(authorized[key] != value[key] for key in ("modelCalls", "maxOutputTokens")):
            log.warning("research_acceptance_control_invalid")
            raise RuntimeError("acceptance_control_invalid")
        log.info("research_acceptance_control_enabled", model_calls=value["modelCalls"])
        return {
            "profile": "docker-text",
            "installationId": value["installationId"],
            "modelCalls": value["modelCalls"],
            "maxOutputTokens": value["maxOutputTokens"],
            "budgetBridge": {
                "python": sys.executable,
                "bridge": str(Path(__file__).with_name("live_acceptance_budget.py")),
            },
        }
    log.info("research_acceptance_control_enabled", model_calls=value["modelCalls"])
    return {"modelCalls": value["modelCalls"], "tool": value["tool"]}


def hot_zero_retry(data: Path, project: Path | None = None) -> bool:
    """Read a private local model-enable intent; never authorizes calls or loads Node."""
    from research_workbench_entrypoint.hot import HotError, _read

    file = data / "hot/settings.json"
    try:
        if not file.exists():
            return False
        value = _read(file, private=True)
        expected = (project or Path(__file__).resolve().parents[2]).resolve()
        if value.get("schemaVersion") != 1 or value.get("projectRoot") != str(expected):
            raise ValueError()
        config = value["config"]
        model = config.get("model", {})
        if not isinstance(config, dict) or not isinstance(model, dict):
            raise TypeError()
        enabled, paid = config.get("enabled", False), model.get("enabled", False)
        if type(enabled) is not bool or type(paid) is not bool:
            raise ValueError()
        active = enabled and paid
        if active:
            log.info("hot_research_zero_retry_enabled")
        return active
    except (HotError, OSError, ValueError, KeyError, TypeError, AttributeError):
        log.warning("hot_research_retry_configuration_unavailable")
        return False


def prepare(
    source: Path,
    data: Path,
    node: str,
    port: int,
    source_mode=False,
    research_tools=False,
    datahub_url: str | None = None,
    *,
    state_root: Path | None = None,
) -> tuple[list[str], dict, Path]:
    staged_source = None
    if os.environ.get("RWB_DSH_STAGED") == "1":
        staged_source = verify_staged_runtime(source, required=True)
    if staged_source is not None and source_mode:
        raise RuntimeError("staged_runtime_invalid")
    state = state_root if state_root is not None else data.resolve() / "runtime"
    with runtime_state_directory(state, create=True, native_data_root=data.resolve()):
        return _prepare_runtime(
            source,
            data,
            node,
            port,
            source_mode,
            research_tools,
            datahub_url,
            state_root=state,
            staged_source=staged_source,
        )


def _prepare_runtime(
    source: Path,
    data: Path,
    node: str,
    port: int,
    source_mode=False,
    research_tools=False,
    datahub_url: str | None = None,
    *,
    state_root: Path,
    staged_source: dict | None = None,
) -> tuple[list[str], dict, Path]:
    source, data = source.resolve(), data.resolve()
    acceptance = live_acceptance_control(data, port, staged=staged_source is not None)
    zero_retry = acceptance is not None or hot_zero_retry(data)
    docker_text = acceptance is not None and acceptance.get("profile") == "docker-text"
    tabbit_config: dict[str, object] = (
        {"browser_enabled": False, "web_fetch_enabled": False}
        if docker_text
        else load_tabbit_config(data)
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if commit != PINNED_COMMIT:
        raise RuntimeError("DSH 源码提交与已验证版本不符；未自动升级")
    executable = source / ("apps/cli/src/bin.ts" if source_mode else "apps/cli/lib/bin.js")
    if not executable.is_file():
        raise RuntimeError("DSH 构建不存在；请先授权构建依赖")
    runtime = data / "runtime"
    state = state_root.resolve()
    home, work, temp = (runtime / name for name in ("home", "work", "tmp"))
    for path in (home, work, temp):
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.is_symlink():
            raise RuntimeError("Runtime 目录不可为符号链接")
    if (work / ".env").exists() or (home / ".env").exists():
        raise RuntimeError("专属 Runtime 中存在未授权 .env，拒绝隐式导入")
    preset_root = home / ".agent-presets"
    preset = preset_root / "research-web"
    explain_preset = preset_root / "framework-explain"
    verify_preset = preset_root / "framework-verify"
    hot_preset = preset_root / "research-hot-frozen"
    for path in (preset, explain_preset, verify_preset, hot_preset):
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    package = Path(__file__).parent / "runtime"
    explain_content = (package / "framework-explain.cordis.yml").read_text(encoding="utf-8")
    (explain_preset / "agent.cordis.yml").write_text(explain_content, encoding="utf-8")
    mcp_bindings: list[dict[str, object]] = []
    tenant_skill_names: list[str] = []
    if research_tools:
        validate_research_python(Path(sys.executable))
        plugin_catalog = CapabilityCatalog(data)
        approved_plugin_roots = [
            Path(value)
            for name in ("RWB_SHARED_PLUGINS_ROOT", "RWB_PERSONAL_PLUGINS_ROOT")
            if (value := os.environ.get(name))
        ]
        if approved_plugin_roots:
            # The owned launcher composes the next DSH before starting it;
            # online mutations use ResearchService's actual idle gate instead.
            asyncio.run(
                PluginService(data, plugin_catalog, idle_gate=lambda: True).synchronize(
                    approved_plugin_roots
                )
            )
        load_control(data, datahub_url)
        public_data_tools = enabled_datahub_tools(data)
        mcp_bindings = load_mcp_runtime_bindings(data)
        if os.environ.get("RWB_TENANT_MODE") == "1":
            approved_plugins = PluginService(data, plugin_catalog)
            plugin_versions = approved_plugins.data.get("versions")
            if not isinstance(plugin_versions, dict):
                raise ValueError("plugin_index_invalid")
            plugin_ids = {
                binding["id"]
                for digest in plugin_versions
                if approved_plugins.version_authorized(digest)
                for binding in approved_plugins._reviewed(digest)["bindings"].values()
            }
            tenant_skill_names = [
                row["native_name"]
                for row in plugin_catalog.list()["items"]
                if (row["builtin"] or row["id"] in plugin_ids)
                and row["enabled"]
                and row["native_name"]
            ]
        runner = package.parent / "sandbox.py"
        if not runner.exists() or not (package / "research-tools.mjs").exists():
            raise RuntimeError("安全脚本运行器尚未完成，禁止启用研究工具")
        content = (package / "research.cordis.yml").read_text(encoding="utf-8")
        hot_content = (package / "hot-frozen.cordis.yml").read_text(encoding="utf-8")
        for key, value in {
            "__TOOLS_MODULE__": _esm_specifier(package / "research-tools.mjs"),
            "__PYTHON__": str(Path(sys.executable)),
            "__RUNNER__": str(runner),
            "__RESEARCH_ROOT__": str(data),
        }.items():
            hot_content = hot_content.replace(key, json.dumps(value))
        (hot_preset / "agent.cordis.yml").write_text(hot_content, encoding="utf-8")
        for key, value in {
            "__SKILL_ROOT__": str(CapabilityCatalog(data).prepare_native_root()),
            "__TOOLS_MODULE__": _esm_specifier(package / "research-tools.mjs"),
            "__PUBLIC_DATA_MODULE__": _esm_specifier(package / "public-data.mjs"),
            "__MCP_TOOLS_MODULE__": _esm_specifier(package / "mcp-adapter.mjs"),
            "__PLUGINS_MODULE__": _esm_specifier(package / "plugins.mjs"),
            "__SPECIALISTS_MODULE__": _esm_specifier(package / "specialists.mjs"),
            "__NATIVE_LLM_MODULE__": str(source / "packages/llm/llm/lib/index.js"),
            "__PYTHON__": str(Path(sys.executable)),
            "__RUNNER__": str(runner),
            "__RESEARCH_ROOT__": str(data),
        }.items():
            content = content.replace(key, json.dumps(value))
        content = content.replace("__PUBLIC_DATA_ENABLED_TOOLS__", json.dumps(public_data_tools))
        content = content.replace("__MCP_TOOL_BINDINGS__", json.dumps(mcp_bindings))
        content = content.replace(
            "__PLUGIN_APPROVAL_ROOTS__", json.dumps([str(path) for path in approved_plugin_roots])
        )
        content = content.replace(
            "fetch: false",
            f"fetch: {'true' if tabbit_config['web_fetch_enabled'] is True else 'false'}",
        )
        (preset / "agent.cordis.yml").write_text(content, encoding="utf-8")
        verify_content = (package / "framework-verify.cordis.yml").read_text(encoding="utf-8")
        for key, value in {
            "__SKILL_ROOT__": str(CapabilityCatalog(data).prepare_native_root()),
            "__PUBLIC_DATA_MODULE__": _esm_specifier(package / "public-data.mjs"),
            "__RESEARCH_ROOT__": str(data),
        }.items():
            verify_content = verify_content.replace(key, json.dumps(value))
        verify_content = verify_content.replace(
            "__PUBLIC_DATA_ENABLED_TOOLS__", json.dumps(public_data_tools)
        )
        (verify_preset / "agent.cordis.yml").write_text(verify_content, encoding="utf-8")
        log.info(
            "datahub_runtime_tools_prepared",
            enabled_tool_count=len(public_data_tools),
            enabled_tool_ids=public_data_tools,
        )
        log.info("mcp_runtime_tools_prepared", enabled_tool_count=len(mcp_bindings))
    else:
        (hot_preset / "agent.cordis.yml").write_text(explain_content, encoding="utf-8")
        content = (package / "agent.cordis.yml").read_text(encoding="utf-8")
        if tabbit_config["browser_enabled"] is True:
            content = content.replace(
                "当前处于真实聊天接入阶段，没有网页检索、文件读取、脚本或文件生成工具。",
                "当前已启用受控 Tabbit 浏览器自动化；没有文件读取、脚本或文件生成工具。",
            )
        (preset / "agent.cordis.yml").write_text(content, encoding="utf-8")
        (verify_preset / "agent.cordis.yml").write_text(
            explain_content.replace(
                "框架解释助手",
                "框架深度验证助手",
            ).replace(
                "用户需要补证时，说明可显式切换到深度验证模式。",
                "当前 Runtime 未启用研究工具，必须明确说明本次无法执行外部验证。",
            ),
            encoding="utf-8",
        )
    guard = (package / "guard.mjs").resolve()
    overlay = state / "overlay.yml"
    # Native 0.2 presets are declarations, not filesystem discovery.
    preset_overlay = "- insert:\n"
    for identity, folder in (
        ("research-web", preset),
        ("framework-explain", explain_preset),
        ("framework-verify", verify_preset),
        ("research-hot-frozen", hot_preset),
    ):
        rows = (folder / "agent.cordis.yml").read_text(encoding="utf-8")
        if not rows.strip():
            raise RuntimeError("DSH preset composition is empty")
        preset_overlay += (
            f"    - id: rwb-preset-{identity}\n"
            "      name: '@deepseek-ai/dsh-agent-preset'\n"
            "      config:\n"
            f"        id: {identity}\n"
            "        plugins:\n" + "".join("          " + line + "\n" for line in rows.splitlines())
        )
    log.info("research_runtime_presets_declared", count=4)
    adapter = home / "profiles" / "node_modules" / "research-tabbit-adapter" / "index.mjs"
    overlay.write_text(
        "\n".join(
            [
                "- id: credentials",
                "  disabled: true",
                # The fixed base mounts this provider with search disabled. Reuse
                # it lazily; its disposable index must never become a second store.
                "- id: session-query-sqlite",
                "  config:",
                "    path: ':memory:'",
                "    openAt: first-search",
                "- insert:",
                "    - id: research-model-credentials",
                f"      name: {json.dumps(_esm_specifier(package / 'model-credentials.mjs'))}",
                "      config:",
                f"        python: {json.dumps(sys.executable)}",
                f"        bridge: {json.dumps(str(package.parent / 'model_credentials.py'))}",
                f"        dataHome: {json.dumps(str(data))}",
                *model_credential_binding(staged_source is not None),
                f"        recordsPath: {json.dumps(str(home / '.browser-credentials.yaml'))}",
                f"        localProvider: {json.dumps(str(source / 'packages/credentials/credentials-local/lib/index.js'))}",
                "- insert:",
                "    - id: research-compatible-model",
                f"      name: {json.dumps(_esm_specifier(package / 'compatible-model.mjs'))}",
                "      config:",
                f"        dataHome: {json.dumps(str(data))}",
                f"        nativeLlmModule: {json.dumps(str(source / 'packages/llm/llm/lib/index.js'))}",
                "        contextWindow: 32768",
                "- id: llm-deepseek",
                "  config:",
                "    apiKeyEnv: RESEARCH_DSH_API_KEY",
                "    thinking: disabled",
                # Preserve the explicit Docker acceptance budget; ordinary file research needs native script headroom.
                f"    maxTokens: {acceptance['maxOutputTokens'] if acceptance is not None and docker_text else 16384}",
                *(['    baseURL: "https://api.deepseek.com/anthropic"'] if docker_text else []),
                *(
                    ["    retryPolicy:", "      mode: normal", "      maxRetries: 0"]
                    if zero_retry
                    else []
                ),
                *(["- id: llm-retry", "  disabled: true"] if acceptance else []),
                "- id: web-search-deepseek",
                "  config:",
                "    apiKeyEnv: RESEARCH_DSH_API_KEY",
                "- id: agent-default-model",
                "  config:",
                "    provider: deepseek-official",
                "    model: deepseek-flash",
                "- id: agent-preset-registry",
                "  config:",
                "    default: research-web",
                "- id: session-title-llm",
                "  disabled: true",
                "- id: tools",
                "  config:",
                "    mode: native",
                "- insert:",
                "    - id: research-tool-guard",
                f"      name: {json.dumps(_esm_specifier(guard))}",
                "      config:",
                f"        enabled: {'true' if research_tools else 'false'}",
                f"        tenantMode: {'true' if os.environ.get('RWB_TENANT_MODE') == '1' else 'false'}",
                f"        tenantSkillNames: {json.dumps(tenant_skill_names)}",
                f"        researchRoot: {json.dumps(str(data))}",
                *(
                    [
                        f"        nativeLlmModule: {json.dumps(str(source / 'packages/llm/llm/lib/index.js'))}"
                    ]
                    if docker_text
                    else []
                ),
                *(
                    [
                        "        acceptance:",
                        f"          modelCalls: {acceptance['modelCalls']}",
                        *(
                            [
                                "          profile: docker-text",
                                f"          installationId: {json.dumps(acceptance['installationId'])}",
                                f"          maxOutputTokens: {acceptance['maxOutputTokens']}",
                                "          budgetBridge:",
                                f"            python: {json.dumps(acceptance['budgetBridge']['python'])}",
                                f"            bridge: {json.dumps(acceptance['budgetBridge']['bridge'])}",
                            ]
                            if docker_text
                            else ["          tool: get_fund_detail"]
                        ),
                    ]
                    if acceptance
                    else []
                ),
                f"        tabbitBrowserEnabled: {'true' if tabbit_config['browser_enabled'] is True else 'false'}",
                f"        tabbitWebFetchEnabled: {'true' if tabbit_config['web_fetch_enabled'] is True else 'false'}",
                f"        mcpTools: {json.dumps([item['name'] for item in mcp_bindings])}",
                "- insert:",
                "    - id: research-hot-model",
                f"      name: {json.dumps(_esm_specifier(package / 'hot-model.mjs'))}",
                "      config:",
                f"        researchRoot: {json.dumps(str(data))}",
                "",
            ]
        )
        + preset_overlay
        + tabbit_overlay(tabbit_config, adapter)
        + "\n",
        encoding="utf-8",
    )
    log.info("research_runtime_search_configured", open_at="first-search", storage="memory")
    # Pin the actual JS/config closure, not just the top-level CLI version.
    if staged_source is None:
        closure_sha256, closure_files = calculate_build_closure(source)
    else:
        closure_sha256 = staged_source["closure_sha256"]
        closure_files = staged_source["closure_files"]
    manifest = {
        "source_commit": commit,
        "closure_sha256": closure_sha256,
        "closure_files": closure_files,
        "mode": "source" if source_mode else "build",
    }
    manifest_path = state / ("source-lock.json" if source_mode else "build-lock.json")
    if manifest_path.exists() and json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
        raise RuntimeError("DSH 构建发生变化，请重新审核后更新专属构建锁")
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    base_env = (
        _clean_windows_env(node=node)
        if os.name == "nt"
        else {
            "PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "LANG": "en_US.UTF-8",
        }
    )
    env = {
        **base_env,
        "HOME": str(home if os.environ.get("RWB_TENANT_MODE") == "1" else Path.home()),
        "DSH_HOME": str(home),
        "DSH_TELEMETRY_DISABLED": "1",
        "TMPDIR": str(temp),
        "RESEARCH_RUNTIME_AUTH": str(state / "auth.json"),
        "RWB_RUNTIME_STATE": str(state),
        "RESEARCH_DSH_SOURCE": str(source),
        "RESEARCH_RUNTIME_PORT": str(port),
    }
    if os.name == "nt":
        env["TEMP"] = str(temp)
        env["TMP"] = str(temp)
    for name in ("USERPROFILE", "LOCALAPPDATA"):
        if value := os.environ.get(name):
            env[name] = value
    if os.environ.get("RWB_SUPERVISOR_ROLE") == "runtime":
        env["RWB_SUPERVISOR_ROLE"] = "runtime"
    if isinstance(tabbit_config.get("instance_id"), str):
        env["TABBIT_PLAYWRIGHT_INSTANCE"] = str(tabbit_config["instance_id"])
    command = [
        node,
        "--import",
        _esm_specifier(package / "auth-bootstrap.mjs"),
        str(executable),
        "--profile",
        "web",
        "--patch",
        str(overlay.resolve()),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-open",
    ]
    if source_mode:
        env["TSX_TSCONFIG_PATH"] = str(source / "tsconfig.json")
        command[1:1] = ["--import", _esm_specifier(source / "node_modules/tsx/dist/loader.mjs")]
    return command, env, work


def calculate_build_closure(source: Path) -> tuple[str, int]:
    """Hash the platform-neutral DSH runtime source/build closure."""
    digest = hashlib.sha256()
    count = 0
    for root in (source / "packages", source / "apps/cli", source / "vendor"):
        for path in sorted(root.rglob("*")):
            if (
                path.is_file()
                and "node_modules" not in path.parts
                and ("lib" in path.parts or path.suffix in {".yml", ".json", ".ts"})
            ):
                digest.update(path.relative_to(source).as_posix().encode())
                digest.update(path.read_bytes())
                count += 1
    return digest.hexdigest(), count


def prepare_dsh_launch(
    *,
    source: Path,
    data: Path,
    node: str,
    port: int,
    source_mode: bool = False,
    research_tools: bool = False,
    datahub_url: str | None = None,
    state_root: Path | None = None,
) -> tuple[list[str], dict[str, str], Path]:
    """Run all pre-exec DSH preparation steps and return (command, env, work_dir)."""
    node_version = validate_tabbit_node(node)
    resolved_state = state_root if state_root is not None else data.resolve() / "runtime"
    command, env, work = prepare(
        source,
        data,
        node,
        port,
        source_mode,
        research_tools,
        datahub_url,
        state_root=resolved_state,
    )
    module_count = prepare_runtime_module_fallback(
        source.resolve(), data.resolve() / "runtime/home", node
    )
    tabbit_manifest = stage_tabbit_package(TABBIT_VENDOR, data.resolve() / "runtime/home")
    stage_tabbit_adapter(
        Path(__file__).parent / "runtime" / "tabbit-adapter.mjs",
        data.resolve() / "runtime/home",
    )
    _atomic_json(
        data.resolve() / ".control" / "tabbit-applied.json",
        load_tabbit_config(data.resolve()),
    )
    log.info(
        "owned_dsh_launch",
        port=port,
        commit=PINNED_COMMIT,
        module_count=module_count,
        tabbit_version=tabbit_manifest["version"],
        tabbit_source_commit=tabbit_manifest["source_commit"],
        node_version=node_version,
    )
    return command, env, work


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument(
        "--state", type=Path, help="Runtime state directory; default <data>/runtime"
    )
    parser.add_argument("--node", default="/usr/local/bin/node")
    parser.add_argument("--port", type=int, default=3081)
    parser.add_argument(
        "--datahub-url",
        default=None,
        help="Trusted loopback BFF origin; default 127.0.0.1:8088",
    )
    parser.add_argument(
        "--source-mode",
        action="store_true",
        help="Use pinned source with existing tsx; no installation",
    )
    parser.add_argument(
        "--research-tools",
        action="store_true",
        help="Enable verified research runner, native Skills and subagents",
    )
    args = parser.parse_args()
    setup_logging()
    stage = "launcher_node"
    try:
        node_version = validate_tabbit_node(args.node)
        stage = "launcher_prepare"
        command, env, work = prepare(
            args.source,
            args.data,
            args.node,
            args.port,
            args.source_mode,
            args.research_tools,
            args.datahub_url,
            state_root=args.state if args.state is not None else args.data.resolve() / "runtime",
        )
        stage = "launcher_modules"
        module_count = prepare_runtime_module_fallback(
            args.source.resolve(), args.data.resolve() / "runtime/home", args.node
        )
        stage = "launcher_tabbit_package"
        tabbit_manifest = stage_tabbit_package(TABBIT_VENDOR, args.data.resolve() / "runtime/home")
        stage = "launcher_tabbit_adapter"
        stage_tabbit_adapter(
            Path(__file__).parent / "runtime" / "tabbit-adapter.mjs",
            args.data.resolve() / "runtime/home",
        )
        stage = "launcher_config"
        _atomic_json(
            args.data.resolve() / ".control" / "tabbit-applied.json",
            load_tabbit_config(args.data.resolve()),
        )
        log.info(
            "owned_dsh_launch",
            port=args.port,
            commit=PINNED_COMMIT,
            module_count=module_count,
            tabbit_version=tabbit_manifest["version"],
            tabbit_source_commit=tabbit_manifest["source_commit"],
            node_version=node_version,
        )
        stage = "launcher_exec"
        if os.name == "nt":
            raise SystemExit(subprocess.call(command, cwd=work, env=env))
        os.chdir(work)
        os.execve(args.node, command, env)
    except (
        OSError,
        ValueError,
        RuntimeError,
        StoreError,
        subprocess.SubprocessError,
    ) as exc:
        name = type(exc).__name__
        allowed = {
            "OSError",
            "PermissionError",
            "FileNotFoundError",
            "ProcessLookupError",
            "RuntimeStateError",
            "ValueError",
            "RuntimeError",
            "StoreError",
            "TimeoutExpired",
            "CalledProcessError",
            "SubprocessError",
        }
        kind = name if name in allowed else "Other"
        number = exc.errno if isinstance(exc, OSError) else None
        number = number if type(number) is int and 0 <= number <= 4095 else None
        log.error(
            "container_startup_failure "
            + json.dumps(
                {
                    "stage": stage,
                    "exception_class": kind,
                    "errno": number,
                    "runtime_returncode": None,
                    "web_returncode": None,
                },
                sort_keys=True,
            )
        )
        log.error("owned_dsh_launch_failed", stage=stage, error_type=kind)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
