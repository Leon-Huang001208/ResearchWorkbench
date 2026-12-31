"""Docker environment, manifest validation, container inspection, status, and doctor mixin."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import subprocess
import sys

from ..platform_capabilities import platform_capabilities
from ..runtime_endpoints import EndpointError
from ..runtime_mode import RuntimeModeError, _read_bytes, _unique_object
from .common import (
    _CONTAINER_FORMAT,
    _ID,
    _IMAGE_FORMAT,
    _IMAGE_ID,
    BUILD_MAX_OUTPUT,
    IMAGE,
    MAX_OUTPUT,
    ControlError,
    _docker_cli_proxies,
    _tmpfs_options,
    minimal_environment,
    result,
)

log = logging.getLogger("research_workbench_entrypoint.docker_runtime")


class DockerInspectionMixin:
    """Environment construction, image/manifest verification, container inspection, and diagnostics."""

    ports: tuple[int, ...]

    def _environment(self, image: str = IMAGE, *, strict_proxy=False) -> dict[str, str]:
        proxies, issues = _docker_cli_proxies()
        if strict_proxy and issues:
            raise ControlError("docker_proxy_configuration_invalid", *issues)
        warned: set[str] = getattr(self, "_proxy_warning_codes", set())
        for issue in issues:
            if issue not in warned:
                log.warning("docker_runtime code=%s", issue)
        self._proxy_warning_codes = warned | set(issues)
        return {
            **minimal_environment(),
            **proxies,
            "RWB_DATA_DIR": str(self.data_dir),
            "RWB_STATE_DIR": str(self.state_dir),
            "RWB_CREDENTIAL_DIR": str(self.credential_dir),
            "RWB_INSTALLATION_ID": self.installation_id,
            "RWB_WEB_PORT": str(self.ports[0]),
            "RWB_IMAGE": image,
            "RWB_RESOURCE_PROJECT": "research-workbench",
            "RWB_RESOURCE_PURPOSE": "research-web",
            "RWB_RESOURCE_LIFETIME": "persistent",
            "RWB_BUILD_ID": getattr(self, "_build_id", "unknown"),
            "RWB_CODE_COMMIT": getattr(self, "_build_commit", "unknown"),
            "COMPOSE_DISABLE_ENV_FILE": "1",
        }

    def _call(self, argv, code, *, timeout=20, stream=False, check=True, image=IMAGE):
        if self._foreign_attempted and not self._foreign_safe():
            raise ControlError("runtime_ownership_unknown")
        build = (
            tuple(argv[:2]) == ("docker", "compose")
            and tuple(argv[-2:]) == ("build", "research-web")
            and tuple(argv) == (*self.compose_prefix, "build", "research-web")
        )
        budget = BUILD_MAX_OUTPUT if build else MAX_OUTPUT
        try:
            completed = self.runner(
                list(argv),
                cwd=self.project_root,
                env=self._environment(image, strict_proxy=build),
                timeout=timeout,
                max_output=budget,
                stream=stream or build,
            )
        except FileNotFoundError:
            raise ControlError("docker_cli_missing") from None
        except (OSError, subprocess.SubprocessError):
            raise ControlError(code) from None
        if len(completed.stdout.encode()) > budget or len(completed.stderr.encode()) > budget:
            raise ControlError("runtime_output_limit")
        if check and completed.returncode:
            if code == "docker_start_failed" and "up" in argv:
                diagnostic = completed.stderr.lower()
                if "port is already allocated" in diagnostic or (
                    "bind" in diagnostic and "address already in use" in diagnostic
                ):
                    raise ControlError("docker_bind_race")
            raise ControlError(code)
        return completed

    def _json(self, argv, code):
        try:
            return json.loads(self._call(argv, code).stdout)
        except (ValueError, TypeError):
            raise ControlError(code) from None

    def _safe_home(self) -> None:
        self.store.read()
        for path in (
            self.home,
            self.data_dir,
            self.state_dir,
            self.state_dir / "logs",
            self.credential_dir,
        ):
            for component in (*reversed(path.parents), path):
                try:
                    identity = component.lstat()
                except FileNotFoundError:
                    break
                if (
                    not stat.S_ISDIR(identity.st_mode)
                    or getattr(identity, "st_file_attributes", 0) & 0x400
                ):
                    raise ControlError("docker_data_home_unsafe")
                if os.name == "posix":
                    sticky = identity.st_uid == 0 and identity.st_mode & stat.S_ISVTX
                    if identity.st_uid not in (0, os.getuid()) or (
                        identity.st_mode & 0o022 and not sticky
                    ):
                        raise ControlError("docker_data_home_unsafe")
                    if component == path and (
                        identity.st_uid != os.getuid() or identity.st_mode & 0o077
                    ):
                        raise ControlError("docker_data_home_unsafe")

    def _availability(self) -> None:
        self._safe_home()
        self._call(["docker", "--version"], "docker_cli_missing")
        architecture = self._json(
            ["docker", "info", "--format", "{{json .Architecture}}"], "docker_daemon_unavailable"
        )
        if architecture not in ("x86_64", "amd64", "aarch64", "arm64"):
            raise ControlError("docker_architecture_unsupported")
        self._call(["docker", "compose", "version", "--short"], "docker_compose_missing")

    def _image(self, reference=IMAGE) -> dict:
        value = self._json(
            ["docker", "image", "inspect", "--format", _IMAGE_FORMAT, reference],
            "docker_build_not_ready",
        )
        if not isinstance(value, dict) or not _IMAGE_ID.fullmatch(str(value.get("id", ""))):
            raise ControlError("docker_build_not_ready")
        if value.get("runtime") != "docker":
            raise ControlError("docker_ownership_mismatch")
        return value

    def _manifest(self, *, allow_missing=False, check_contract=True) -> dict | None:
        """Read only a private bounded accepted receipt; never infer it from a tag."""
        try:
            raw, _ = _read_bytes(self.home / "install/docker-manifest.json")
            value = json.loads(raw, object_pairs_hook=_unique_object)
        except FileNotFoundError:
            if allow_missing and self.store.read().mode != "docker":
                return None
            raise ControlError("docker_manifest_missing") from None
        except (OSError, ValueError, RuntimeModeError):
            raise ControlError("docker_manifest_invalid") from None
        self._validate_manifest(value, check_contract=check_contract)
        return value

    def _validate_manifest(self, value, *, check_contract=True) -> None:
        from app.research_web.runtime_contract import RuntimeContractError, load_runtime_contract

        keys = {
            "schema_version",
            "status",
            "runtime",
            "code_commit",
            "image_id",
            "python_version",
            "node_major",
            "web_lock_sha256",
            "cjpy_version",
            "cjpy_sha256",
            "compose_sha256",
            "installed_at",
        }
        if (
            not isinstance(value, dict)
            or set(value) != keys
            or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1
            or value.get("status") != "installed"
            or value.get("runtime") != "docker"
            or not isinstance(value.get("image_id"), str)
            or not _IMAGE_ID.fullmatch(value["image_id"])
        ):
            raise ControlError("docker_manifest_invalid")
        if (
            type(value["node_major"]) is not int
            or value["node_major"] < 1
            or not all(
                isinstance(value[key], str) and value[key]
                for key in ("python_version", "cjpy_version", "installed_at")
            )
            or (
                value["code_commit"] is not None
                and (
                    not isinstance(value["code_commit"], str)
                    or not re.fullmatch("[a-f0-9]{40}", value["code_commit"])
                )
            )
        ):
            raise ControlError("docker_manifest_invalid")
        for key, length in (
            ("web_lock_sha256", 64),
            ("compose_sha256", 64),
            ("cjpy_sha256", 64),
        ):
            if not isinstance(value.get(key), str) or not re.fullmatch(
                rf"[a-f0-9]{{{length}}}", value[key]
            ):
                raise ControlError("docker_manifest_invalid")
        if not check_contract:
            return
        try:
            contract = load_runtime_contract()
        except RuntimeContractError:
            raise ControlError("docker_build_contract_mismatch") from None
        expected = {
            "python_version": f"{contract.python_major}.{contract.python_minor}",
            "node_major": contract.node_major,
            "cjpy_version": contract.cjpy_version,
            "cjpy_sha256": contract.cjpy_sha256,
        }
        try:
            expected.update(
                {
                    key: hashlib.sha256((self.project_root / path).read_bytes()).hexdigest()
                    for key, path in (
                        ("web_lock_sha256", "requirements/web.lock"),
                        ("compose_sha256", "compose.yaml"),
                    )
                }
            )
        except OSError:
            raise ControlError("docker_build_contract_mismatch") from None
        if any(value.get(key) != expected_value for key, expected_value in expected.items()):
            raise ControlError("docker_build_contract_mismatch")

    def _accepted_image(self) -> dict:
        manifest = self._manifest()
        if manifest is None:
            raise ControlError("docker_manifest_missing")
        image = self._image(manifest["image_id"])
        if image["id"] != manifest["image_id"]:
            raise ControlError("docker_image_mismatch")
        return image

    @staticmethod
    def _match_image(containers, image_id):
        if any(container["image"] != image_id for container in containers):
            raise ControlError("docker_image_mismatch")

    def _containers(self) -> list[dict]:
        if not self.installation_id:
            return []
        ids: set[str] = set()
        for label in (
            "com.docker.compose.project=" + self.project_name,
            "io.research-workbench.installation=" + self.installation_id,
        ):
            raw = self._call(
                [
                    "docker",
                    "ps",
                    "--all",
                    "--no-trunc",
                    "--filter",
                    "label=" + label,
                    "--format",
                    "{{.ID}}",
                ],
                "docker_status_failed",
            ).stdout
            for identity in raw.splitlines():
                if not _ID.fullmatch(identity):
                    raise ControlError("docker_ownership_mismatch")
                ids.add(identity)
        if len(ids) > 1:
            raise ControlError("docker_ownership_mismatch")
        return [self._inspect(identity) for identity in sorted(ids)]

    def _inspect(self, identity: str) -> dict:
        value = self._json(
            ["docker", "container", "inspect", "--format", _CONTAINER_FORMAT, identity],
            "docker_ownership_mismatch",
        )
        observed_project = value.get("project") if isinstance(value, dict) else None
        if observed_project not in {self.project_name, "rwb-" + self.installation_id[:12]}:
            raise ControlError("docker_ownership_mismatch")
        expected = {
            "id": identity,
            "project": observed_project,
            "service": "research-web",
            "installation": self.installation_id,
            "runtime": "docker",
            "working_dir": str(self.project_root),
        }
        if not isinstance(value, dict) or any(
            value.get(key) != item for key, item in expected.items()
        ):
            raise ControlError("docker_ownership_mismatch")
        if (
            type(value.get("running")) is not bool
            or value.get("state")
            not in ("created", "running", "paused", "restarting", "removing", "exited", "dead")
            or value.get("health") not in ("none", "starting", "healthy", "unhealthy")
        ):
            raise ControlError("docker_ownership_mismatch")
        mounts = value.get("mounts")
        expected_mounts = {
            "/data/research-web": str(self.data_dir),
            "/state/logs": str(self.state_dir / "logs"),
            "/run/rwb-secrets": str(self.credential_dir),
        }
        if not isinstance(mounts, list) or any(
            not isinstance(item, dict)
            or any(not isinstance(item.get(key), str) for key in ("Source", "Destination", "Type"))
            or item.get("RW") is not True
            for item in mounts
        ):
            raise ControlError("docker_ownership_mismatch")
        binds = [item for item in mounts if item.get("Type") == "bind"]
        ephemeral = [item for item in mounts if item.get("Type") != "bind"]
        actual = {item.get("Destination"): item.get("Source") for item in binds}
        if len(binds) != len(expected_mounts) or actual != expected_mounts:
            raise ControlError("docker_ownership_mismatch")
        expected_tmpfs = {
            "/state": "rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=700,size=1m",
            "/tmp": "rw,nosuid,nodev,mode=1777",
            "/home/rwb": "rw,nosuid,nodev,uid=10001,gid=10001,mode=700",
        }
        if (
            (ephemeral and len(ephemeral) != len(expected_tmpfs))
            or len({item.get("Destination") for item in ephemeral}) != len(ephemeral)
            or any(
                item.get("Type") != "tmpfs"
                or item.get("Source") != ""
                or item.get("Destination") not in expected_tmpfs
                for item in ephemeral
            )
        ):
            raise ControlError("docker_ownership_mismatch")
        tmpfs = value.get("tmpfs")
        if (
            not isinstance(tmpfs, dict)
            or set(tmpfs) != set(expected_tmpfs)
            or any(
                _tmpfs_options(tmpfs[name]) != _tmpfs_options(options)
                for name, options in expected_tmpfs.items()
            )
        ):
            raise ControlError("docker_ownership_mismatch")
        image = value.get("image")
        if (
            not isinstance(image, str)
            or not _IMAGE_ID.fullmatch(image)
            or self._image(image)["id"] != image
        ):
            raise ControlError("docker_ownership_mismatch")
        self._observed_project_name = observed_project
        return value

    def _guard(self, operation, function):
        try:
            value = function()
            log.info("docker_runtime operation=%s code=ok", operation)
            return value
        except (ControlError, RuntimeModeError, EndpointError) as error:
            code = "docker_data_home_unsafe" if isinstance(error, RuntimeModeError) else error.code
            log.warning("docker_runtime operation=%s code=%s", operation, code)
            return result(code, *getattr(error, "related", ()), mode="docker")
        except OSError:
            log.warning("docker_runtime operation=%s code=docker_io", operation)
            return result("docker_io", mode="docker")

    @staticmethod
    def _pid_exists(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def preflight(self, *, require_image=True) -> dict:
        def check():
            self._credential_mount_boundary()
            self._availability()
            image = self._accepted_image() if require_image else None
            containers = self._containers()
            if image:
                self._match_image(containers, image["id"])
            return result(
                mode="docker",
                image_id=image["id"] if image else None,
                container_image_id=containers[0]["image"] if containers else None,
            )

        return self._guard("preflight", check)

    def _status(self, containers) -> dict:
        for container in containers:
            ports = container.get("ports")
            bindings = (
                {key: value for key, value in ports.items() if value}
                if isinstance(ports, dict)
                else None
            )
            if (
                self.endpoint_snapshot is None
                and not self._legacy_ports_explicit
                and not self._allocating
                and bindings
            ):
                web_bindings = bindings.get("8088/tcp")
                if (
                    set(bindings) != {"8088/tcp"}
                    or not isinstance(web_bindings, list)
                    or len(web_bindings) != 1
                    or not isinstance(web_bindings[0], dict)
                    or set(web_bindings[0]) != {"HostIp", "HostPort"}
                    or web_bindings[0]["HostIp"] != "127.0.0.1"
                ):
                    raise ControlError("docker_ports_mismatch")
                raw_port = web_bindings[0]["HostPort"]
                if (
                    not isinstance(raw_port, str)
                    or not raw_port.isascii()
                    or not raw_port.isdecimal()
                ):
                    raise ControlError("docker_ports_mismatch")
                actual_port = int(raw_port)
                if not 1 <= actual_port <= 65535 or str(actual_port) != raw_port:
                    raise ControlError("docker_ports_mismatch")
                self.ports = (actual_port,)
            expected = {"8088/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(self.ports[0])}]}
            if (container["running"] or bindings) and bindings != expected:
                raise ControlError("docker_ports_mismatch")
        running = bool(containers and containers[0]["running"])
        healthy = bool(
            running and containers[0]["state"] == "running" and containers[0]["health"] == "healthy"
        )
        return result(
            mode="docker",
            ownership="verified" if containers else "absent",
            url=f"http://127.0.0.1:{self.ports[0]}/#/fingpt",
            container_state=containers[0]["state"] if containers else "absent",
            services={
                "web": {"running": running, "healthy": healthy, "pid": None, "port": self.ports[0]}
            },
        )

    def status(self) -> dict:
        def inspect():
            self._availability()
            return self._status(self._containers())

        return self._guard("status", inspect)

    def doctor(self) -> dict:
        proxies, proxy_issues = _docker_cli_proxies()
        facts = {
            "runtime_mode": "docker",
            "mode": "docker",
            "proxy": {
                "state": "unsafe" if proxy_issues else "configured" if proxies else "unset",
                "configured": bool(proxies),
                "local_bypass": "NO_PROXY" in proxies,
                "issues": proxy_issues,
            },
            "warnings": proxy_issues,
            "engine": {"ready": False},
            "compose": {"ready": False},
            "container": {"state": "unknown", "ownership_id": None},
            "image": {"ready": False, "id": None},
            "ports": {"web": self.ports[0], "verified": False},
            "volumes": {
                "verified": False,
                "data": "bind",
                "state": "tmpfs",
                "logs": "bind",
                "credentials": "bind",
            },
            "data": {"ready": False},
            "python": {"applicable": False},
            "node": {"applicable": False},
            "cjpy": {"applicable": False},
            "services": {
                "web": {"running": False, "healthy": False, "pid": None, "port": self.ports[0]}
            },
            "capabilities": platform_capabilities("docker"),
        }

        def diagnose():
            self._availability()
            facts["engine"]["ready"] = True
            facts["compose"]["ready"] = True
            image = self._accepted_image()
            facts["image"] = {"ready": True, "id": image["id"]}
            containers = self._containers()
            self._match_image(containers, image["id"])
            status = self._status(containers)
            facts["ports"].update(web=self.ports[0])
            facts["services"] = status["services"]
            facts["container"] = {
                "state": status["container_state"],
                "ownership_id": (
                    hashlib.sha256(
                        (self.installation_id + containers[0]["id"]).encode()
                    ).hexdigest()
                    if containers
                    else None
                ),
            }
            facts["volumes"]["verified"] = bool(containers)
            facts["data"]["ready"] = all(
                path.is_dir() for path in (self.data_dir, self.state_dir, self.credential_dir)
            )
            issues = []
            if containers:
                ports = containers[0].get("ports")
                bindings = (
                    {key: value for key, value in ports.items() if value}
                    if isinstance(ports, dict)
                    else None
                )
                facts["ports"]["verified"] = bindings == {
                    "8088/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(self.ports[0])}]
                }
                if not facts["ports"]["verified"]:
                    issues.append("docker_ports_mismatch")
            if not containers:
                issues.append("docker_container_absent")
            elif not all(service["healthy"] for service in facts["services"].values()):
                issues.append("docker_services_unhealthy")
            if not facts["data"]["ready"]:
                issues.append("docker_data_unavailable")
            self._credential_mount_boundary()
            return result(*issues)

        report = self._guard("doctor", diagnose)
        return {**report, **facts}

    def _credential_mount_boundary(self) -> None:
        if sys.platform == "win32":
            raise ControlError("docker_credentials_acl_unverified")
