"""Administrator-only Docker instance ledger; business containers have no socket.

The outer shell holds one machine ledger lock across admission and mutations.
Never import application state, model credentials, or legacy Native identities.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

GIB = 1024**3
MEMORY = {"dev": 3 * GIB, "stage": 2 * GIB, "prod": 2 * GIB}
POOL = {"dev": 3 * GIB, "stage": 2 * GIB, "prod": 6 * GIB - 256 * 1024**2}
PREFIX = "io.research-workbench."
LOG = logging.getLogger("rwb.docker.manager")


class Refusal(RuntimeError):
    """Stable, non-secret administrative failure code."""


def command(*args: str, timeout: int = 60) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        # Daemon errors may contain private paths; retain only command category.
        LOG.error("command_failed category=%s exit=%s", args[0], result.returncode)
        raise Refusal("docker_command_failed")
    return result.stdout.strip()


def inspect(kind: str, name: str) -> dict:
    return json.loads(command("docker", kind, "inspect", name))[0]


def atomic_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".pending")
    if path.is_symlink() or temporary.is_symlink():
        raise Refusal("ledger_alias")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, indent=2)
        stream.flush()
        os.fchmod(stream.fileno(), 0o600)
        os.fsync(stream.fileno())
    temporary.replace(path)
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def validate_name(value: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", value):
        raise argparse.ArgumentTypeError("instance_name_invalid")
    return value


def identity_projection(container: dict) -> dict:
    """Exclude changing process/health facts; include all authority-bearing config."""
    projection = {key: container[key] for key in ("Id", "Image", "Config", "HostConfig", "Mounts")}
    if isinstance(projection["HostConfig"], dict):
        host = dict(projection["HostConfig"])
        # Docker materializes the enabled OOM killer's unset default at start.
        # Null and false have identical policy; true remains a mismatch.
        if host.get("OomKillDisable") is None:
            host["OomKillDisable"] = False
        # The Engine also materializes the unset default DNS list as [].
        # Nonempty DNS lists retain their exact values and still fail closed.
        if host.get("Dns") is None:
            host["Dns"] = []
        projection["HostConfig"] = host
    return projection


class Manager:
    def __init__(self, ledger: Path, host_root: str, worktree: str):
        self.ledger, self.host_root, self.worktree = ledger, host_root, worktree
        self.owner = hashlib.sha256(host_root.encode()).hexdigest()[:16]

    def labels(self, environment: str, instance: str) -> dict:
        return {
            PREFIX + "manager": self.owner,
            PREFIX + "environment": environment,
            PREFIX + "instance": instance,
        }

    def path(self, environment: str, instance: str) -> Path:
        return self.ledger / f"{environment}-{instance}.json"

    def read(self, environment: str, instance: str) -> dict:
        path = self.path(environment, instance)
        if path.is_symlink():
            raise Refusal("ledger_alias")
        record = json.loads(path.read_text())
        if record["labels"] != self.labels(environment, instance):
            raise Refusal("ledger_ownership_mismatch")
        return record

    def admission(self, environment: str, memory: int) -> None:
        reservations = [
            json.loads(path.read_text()) for path in self.ledger.glob(f"{environment}-*.json")
        ]
        reserved = sum(record["memory"] for record in reservations if not record.get("retired"))
        if reserved + memory > POOL[environment]:
            raise Refusal("environment_pool_exceeded")
        # Reject managed containers absent from this ledger (including alternate homes).
        identifiers = command(
            "docker", "ps", "-aq", "--filter", f"label={PREFIX}environment={environment}"
        ).splitlines()
        known = {
            json.loads(path.read_text()).get("container_id")
            for path in self.ledger.glob(f"{environment}-*.json")
        }
        for identifier in identifiers:
            if inspect("container", identifier)["Id"] not in known:
                raise Refusal("unregistered_environment_container")

    def verify_resources(self, record: dict) -> None:
        for volume in record["volumes"].values():
            if inspect("volume", volume).get("Labels") != record["labels"]:
                raise Refusal("volume_ownership_mismatch")
        if inspect("network", record["network"]).get("Labels") != record["labels"]:
            raise Refusal("network_ownership_mismatch")

    def owned(self, record: dict, *, replacing_pre_model: bool = False) -> dict:
        self.verify_resources(record)
        container = inspect("container", record["container_id"])
        if identity_projection(container) != identity_projection(record["projection"]):
            raise Refusal("container_ownership_mismatch")
        if container["Name"] != "/" + record["name"]:
            raise Refusal("container_name_mismatch")
        if set(container["NetworkSettings"]["Networks"]) != {record["network"]}:
            raise Refusal("container_network_mismatch")
        mounts = {mount["Destination"]: mount for mount in container["Mounts"]}
        for key, target in {
            "data": "/data/research-web",
            "logs": "/state/logs",
            "credentials": "/run/rwb-secrets",
            "cache": "/cache",
        }.items():
            if mounts.get(target, {}).get("Name") != record["volumes"][key]:
                raise Refusal("container_mounts_mismatch")
        if any("docker.sock" in str(mount) for mount in container["Mounts"]):
            raise Refusal("business_socket_forbidden")
        if record.get("model_instance"):
            master = mounts.get("/run/rwb-model-key", {})
            if (
                master.get("Name") != record["volumes"]["model_key"]
                or master.get("RW") is not False
            ):
                # Explicit replacement may retire an exactly registered, stopped
                # pre-AES container. Ordinary status/up/stop retain strict mounts.
                old_image = inspect("image", container["Image"]) if replacing_pre_model else None
                environment = container["Config"].get("Env", [])
                legacy = (
                    replacing_pre_model
                    and record["environment"] == "stage"
                    and record.get("model_store_state") == "ready"
                    and container["State"].get("Running") is False
                    and container["State"].get("Status") in {"created", "exited"}
                    and container["Image"] == record["image"]
                    and old_image["Config"].get("Labels", {}).get(PREFIX + "model-credentials")
                    is None
                    and set(mounts)
                    == {"/data/research-web", "/state/logs", "/run/rwb-secrets", "/cache"}
                    and isinstance(environment, list)
                    and all(
                        isinstance(value, str) and not value.startswith("RWB_MODEL_")
                        for value in environment
                    )
                )
                if not legacy:
                    raise Refusal("model_master_mount_mismatch")
                LOG.info("stopped_pre_model_candidate_verified")
        host = container["HostConfig"]
        if (host["Memory"], host["MemorySwap"], host["NanoCpus"], host["PidsLimit"]) != (
            record["memory"],
            record["memory"],
            2_000_000_000,
            256,
        ) or not host["ReadonlyRootfs"]:
            raise Refusal("container_limits_mismatch")
        return container

    def register(self, arguments: argparse.Namespace) -> dict:
        environment, instance = arguments.environment, arguments.instance
        subnet = getattr(arguments, "subnet", None)
        resume = getattr(arguments, "resume_registration", False)
        if subnet:
            try:
                network = ipaddress.IPv4Network(subnet)
                if not network.is_private:
                    raise ValueError("private IPv4 subnet required")
                subnet = str(network)
            except ValueError as error:
                raise Refusal("registration_ipv4_subnet_invalid") from error
        if resume and (environment != "stage" or not subnet):
            raise Refusal("registration_resume_requires_stage_and_subnet")
        path = self.path(environment, instance)
        if path.exists():
            record = self.read(environment, instance)
            if (
                (arguments.image and arguments.image != record["image"])
                or (arguments.port and arguments.port != record["port"])
                or (environment == "dev" and record["worktree"] != self.worktree)
            ):
                raise Refusal("instance_registration_mismatch")
            self.verify_resources(record)
            if subnet and {
                item.get("Subnet")
                for item in inspect("network", record["network"])["IPAM"]["Config"]
            } != {subnet}:
                raise Refusal("registration_subnet_mismatch")
            if record["container_id"]:
                self.owned(record)
            if record.get("retired"):
                self.admission(environment, record["memory"])
                record["retired"] = False
                atomic_json(path, record)
            return record
        memory = MEMORY[environment]
        self.admission(environment, memory)
        image = arguments.image
        if not image:
            image = (
                (self.ledger / ("dev.image" if environment == "dev" else "runtime.image"))
                .read_text()
                .strip()
            )
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise Refusal("immutable_image_id_required")
        image_info = inspect("image", image)
        if image_info["Architecture"] != "arm64" or image_info["Os"] != "linux":
            raise Refusal("image_platform_mismatch")
        if (
            environment != "dev"
            and image_info["Config"].get("Labels", {}).get(PREFIX + "runtime") != "docker"
        ):
            raise Refusal("runtime_image_required")
        if (image_info["Config"].get("Labels", {}).get(PREFIX + "role") == "development") != (
            environment == "dev"
        ):
            raise Refusal("image_role_mismatch")
        labels = self.labels(environment, instance)
        name = f"rwb-{environment}-{instance}-{self.owner[:8]}"
        label_args = [
            part for key, value in labels.items() for part in ("--label", f"{key}={value}")
        ]
        # Preflight the entire namespace before creating anything. No existing adoption.
        if command("docker", "ps", "-aq", "--filter", f"name=^/{name}$"):
            raise Refusal("container_unregistered")
        volumes = {key: name + "-" + key for key in ("data", "logs", "credentials", "cache")}
        existing_volumes = command("docker", "volume", "ls", "--format", "{{.Name}}").splitlines()
        existing_networks = command("docker", "network", "ls", "--format", "{{.Name}}").splitlines()
        if resume:
            if not all(volume in existing_volumes for volume in volumes.values()):
                raise Refusal("registration_resume_requires_all_volumes")
            for volume in volumes.values():
                if inspect("volume", volume).get("Labels") != labels:
                    raise Refusal("volume_ownership_mismatch")
                if command("docker", "ps", "-aq", "--filter", f"volume={volume}"):
                    raise Refusal("registration_volume_in_use")
            if name in existing_networks:
                network = inspect("network", name)
                if network.get("Labels") != labels:
                    raise Refusal("network_ownership_mismatch")
                if network.get("Containers") or command(
                    "docker", "ps", "-aq", "--filter", f"network={name}"
                ):
                    raise Refusal("registration_network_in_use")
                if {item.get("Subnet") for item in network["IPAM"]["Config"]} != {subnet}:
                    raise Refusal("registration_subnet_mismatch")
        elif (
            any(volume in existing_volumes for volume in volumes.values())
            or name in existing_networks
        ):
            raise Refusal("resource_unregistered")
        if environment != "dev" and not arguments.port:
            raise Refusal("explicit_port_required")
        if not resume:
            for volume in volumes.values():
                command("docker", "volume", "create", *label_args, volume)
        if not resume or name not in existing_networks:
            command(
                "docker",
                "network",
                "create",
                *label_args,
                *(("--subnet", subnet) if subnet else ()),
                name,
            )
        # A fixed, bounded root initializer only for new owned volumes; no socket/source.
        mounts = [
            part
            for volume in volumes.values()
            for part in ("--mount", f"type=volume,src={volume},dst=/init/{volume}")
        ]
        initialized = command(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--user",
            "0:0",
            "--memory",
            "128m",
            "--memory-swap",
            "128m",
            "--cpus",
            ".5",
            "--pids-limit",
            "32",
            "--log-opt",
            "max-size=10m",
            "--log-opt",
            "max-file=3",
            *mounts,
            "--entrypoint",
            "/bin/sh",
            image,
            "-c",
            (
                'for dir in /init/*; do contents=$(find "$dir" -mindepth 1 -maxdepth 1 -print -quit) || exit 1; if [ -n "$contents" ]; then '
                "echo registration_volumes_not_empty; exit 0; fi; done; "
                "chown 10001:10001 /init/* && chmod 700 /init/*"
                if resume
                else "chown 10001:10001 /init/* && chmod 700 /init/*"
            ),
        )
        if initialized == "registration_volumes_not_empty":
            raise Refusal("registration_volumes_not_empty")
        source = command(
            "git", "-c", f"safe.directory={self.worktree}", "-C", self.worktree, "rev-parse", "HEAD"
        )
        record = {
            "schema_version": 1,
            "environment": environment,
            "instance": instance,
            "labels": labels,
            "name": name,
            "image": image,
            "memory": memory,
            "network": name,
            "volumes": volumes,
            "port": arguments.port,
            "worktree": self.worktree if environment == "dev" else None,
            "source_sha": image_info["Config"]
            .get("Labels", {})
            .get("org.opencontainers.image.revision"),
            "registration_source_sha": source,
            "container_id": None,
            "projection": None,
            "purpose": getattr(arguments, "purpose", None),
        }
        atomic_json(path, record)
        if resume:
            LOG.info("stage_registration_resumed instance=%s subnet=%s", instance, subnet)
        return record

    def create(self, record: dict) -> None:
        self.verify_resources(record)
        if command("docker", "ps", "-aq", "--filter", f"name=^/{record['name']}$"):
            raise Refusal("container_unregistered")
        args = [
            "docker",
            "create",
            "--name",
            record["name"],
            "--user",
            "10001:10001",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--memory",
            str(record["memory"]),
            "--memory-swap",
            str(record["memory"]),
            "--cpus",
            "2",
            "--pids-limit",
            "256",
            "--network",
            record["network"],
            "--oom-kill-disable=false",
            "--stop-timeout",
            "35",
            "--log-driver",
            "json-file",
            "--log-opt",
            "max-size=10m",
            "--log-opt",
            "max-file=3",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,mode=1777,size=256m,"
            + ("exec" if record["environment"] == "dev" else "noexec"),
            "--tmpfs",
            "/home/rwb:rw,nosuid,nodev,uid=10001,gid=10001,mode=700,size=128m",
            "--tmpfs",
            "/state:rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=700,size=1m",
        ]
        for key, target in {
            "data": "/data/research-web",
            "logs": "/state/logs",
            "credentials": "/run/rwb-secrets",
            "cache": "/cache",
        }.items():
            args += ["--mount", f"type=volume,src={record['volumes'][key]},dst={target}"]
        for key, value in record["labels"].items():
            args += ["--label", f"{key}={value}"]
        if record.get("model_instance"):
            if record.get("model_store_state") != "ready":
                raise Refusal("model_store_initialization_incomplete")
            args += [
                "--mount",
                f"type=volume,src={record['volumes']['model_key']},dst=/run/rwb-model-key,readonly",
                "--env",
                "RWB_MODEL_BACKEND=docker-encrypted",
                "--env",
                f"RWB_MODEL_INSTANCE_ID={record['model_instance']}",
            ]
        args += ["--env", "PIP_CACHE_DIR=/cache/pip", "--env", "XDG_CACHE_HOME=/cache"]
        if (
            inspect("image", record["image"])["Config"]
            .get("Labels", {})
            .get(PREFIX + "release-control")
            == "release-v1"
        ):
            args += ["--env", "RWB_RELEASE_MANAGED=1"]
        if record["environment"] != "prod":
            args += ["--env", "RESEARCH_AUTOMATIONS_ENABLED=0"]
        if record["environment"] == "dev":
            args += ["--init"]
            args += ["--mount", f"type=bind,src={record['worktree']},dst=/workspace"]
            args += [
                "--env",
                "GIT_CONFIG_COUNT=1",
                "--env",
                "GIT_CONFIG_KEY_0=safe.directory",
                "--env",
                "GIT_CONFIG_VALUE_0=/workspace",
            ]
            # Git worktree .git is a pointer to the common directory at an absolute path.
            common = command(
                "git",
                "-c",
                f"safe.directory={self.worktree}",
                "-C",
                self.worktree,
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            )
            args += ["--mount", f"type=bind,src={common},dst={common}"]
        else:
            args += ["--publish", f"127.0.0.1:{record['port']}:8088"]
        args += [record["image"]]
        identifier = command(*args)
        record["container_id"] = identifier
        record["projection"] = identity_projection(inspect("container", identifier))
        atomic_json(self.path(record["environment"], record["instance"]), record)

    def up(self, record: dict) -> dict:
        if (
            record.get("purpose") == "rehearsal"
            and not record.get("accepted_release")
            and not record.get("deployment")
        ):
            raise Refusal("managed_deploy_required")
        if record.get("retired"):
            raise Refusal("instance_retired_register_first")
        if record["environment"] == "stage" and command(
            "docker", "ps", "-q", "--filter", "name=^/buildx_buildkit_rwb-dev-builder0$"
        ):
            raise Refusal("cold_build_active_stop_builder_first")
        if not record["container_id"]:
            self.create(record)
        container = self.owned(record)
        if not container["State"]["Running"]:
            used = 0
            for identifier in command("docker", "ps", "-q").splitlines():
                limit = inspect("container", identifier)["HostConfig"]["Memory"]
                if limit <= 0:
                    raise Refusal("unbounded_running_container")
                used += limit
            vm_memory = int(command("docker", "info", "--format", "{{.MemTotal}}"))
            if used + record["memory"] + 2 * GIB > vm_memory:
                raise Refusal("vm_memory_budget_exceeded")
            command("docker", "start", record["container_id"])
        if record["environment"] != "dev":
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                state = self.owned(record)["State"]
                if state.get("Health", {}).get("Status") == "healthy":
                    return self.status(record)
                if not state["Running"]:
                    raise Refusal("candidate_exited")
                time.sleep(2)
            raise Refusal("candidate_health_timeout")
        return self.status(record)

    def status(self, record: dict) -> dict:
        self.verify_resources(record)
        container = self.owned(record) if record["container_id"] else None
        return {
            key: record[key]
            for key in (
                "environment",
                "instance",
                "image",
                "source_sha",
                "worktree",
                "volumes",
                "network",
                "port",
                "memory",
            )
        } | {
            "data_root": {"volume": record["volumes"]["data"], "guest_path": "/data/research-web"},
            "container_id": record["container_id"],
            "state": (
                container["State"]["Status"]
                if container
                else ("retired" if record.get("retired") else "registered")
            ),
            "health": container["State"].get("Health", {}).get("Status") if container else None,
            "docker_socket": False,
            "runtime_limits": (
                {
                    key: container["HostConfig"][key]
                    for key in (
                        "Memory",
                        "MemorySwap",
                        "NanoCpus",
                        "PidsLimit",
                        "ReadonlyRootfs",
                        "LogConfig",
                        "Tmpfs",
                    )
                }
                if container
                else None
            ),
        }

    def stop(self, record: dict) -> None:
        if not record["container_id"]:
            self.verify_resources(record)
            if command("docker", "ps", "-aq", "--filter", f"name=^/{record['name']}$"):
                raise Refusal("container_unregistered")
            return
        container = self.owned(record)
        if container["State"]["Running"]:
            command("docker", "stop", record["container_id"], timeout=60)
        if self.owned(record)["State"]["Running"]:
            raise Refusal("container_stop_unverified")

    def release_stage(self, record: dict, expected: tuple[str, str, str], task: str) -> dict:
        """Release only the reservation; retain the stopped container and every volume."""
        if record["environment"] != "stage":
            raise Refusal("only_stage_reservation_release_allowed")
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,95}", task):
            raise Refusal("completed_task_required")
        if not record.get("container_id") or expected != (
            record["container_id"],
            record["image"],
            record["source_sha"],
        ):
            raise Refusal("stage_release_identity_mismatch")
        original = self.read("stage", record["instance"])
        if original != record:
            raise Refusal("stage_release_ledger_changed")
        if record.get("retired"):
            raise Refusal("stage_reservation_already_released")
        for _ in range(2):
            container = self.owned(record)
            state = container["State"]
            if state.get("Running") is not False or state.get("Status") not in {
                "exited",
                "created",
            }:
                raise Refusal("stage_release_requires_stopped_container")
            for volume in record["volumes"].values():
                users = command("docker", "ps", "-aq", "--no-trunc", "--filter", f"volume={volume}")
                if set(users.splitlines()) - {record["container_id"]}:
                    raise Refusal("stage_release_volume_in_use")
        # The enclosing administrator entrypoint holds operation.lock throughout.
        # Archive the exact original record before changing its reservation flag.
        archive_root = self.ledger / "releases"
        if archive_root.is_symlink():
            raise Refusal("stage_release_archive_alias")
        archive_root.mkdir(mode=0o700, exist_ok=True)
        digest = hashlib.sha256(json.dumps(original, sort_keys=True).encode()).hexdigest()
        archive = archive_root / f"stage-{record['instance']}-{digest}.json"
        if archive.is_symlink():
            raise Refusal("stage_release_archive_alias")
        if archive.exists():
            if json.loads(archive.read_text()) != original:
                raise Refusal("stage_release_archive_mismatch")
        else:
            atomic_json(archive, original)
        if (
            json.loads(archive.read_text()) != original
            or self.read("stage", record["instance"]) != original
        ):
            raise Refusal("stage_release_archive_or_ledger_changed")
        # Recheck live identity immediately before committing the ledger update.
        if self.owned(record)["State"].get("Running") is not False:
            raise Refusal("stage_release_requires_stopped_container")
        record = dict(
            record,
            retired=True,
            reservation_release={
                "completed_task": task,
                "archive": archive.name,
                "container_and_volumes_preserved": True,
            },
        )
        atomic_json(self.path("stage", record["instance"]), record)
        LOG.info(
            "stage_reservation_released instance=%s completed_task=%s", record["instance"], task
        )
        return {
            "retired": True,
            "container_id": record["container_id"],
            "archive": archive.name,
            "container_and_volumes_preserved": True,
        }

    def owner_handoff(
        self,
        record: dict,
        expected: tuple[str, str, str],
        *,
        expected_record_sha256: str,
        audit_name: str,
        expected_audit_sha256: str,
        authorization: str,
        apply: bool = False,
        expected_plan_sha256: str | None = None,
    ) -> dict:
        """Preview or retire a stage reservation under the outer operation lock."""
        if record["environment"] != "stage":
            raise Refusal("stage_handoff_requires_stage")
        if record.get("retired"):
            raise Refusal("stage_handoff_already_retired")
        if (
            not re.fullmatch(r"[0-9a-f]{64}", expected[0])
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", expected[1])
            or not re.fullmatch(r"[0-9a-f]{40}", expected[2])
            or expected != (record.get("container_id"), record["image"], record["source_sha"])
        ):
            raise Refusal("stage_handoff_identity_mismatch")
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,95}", authorization):
            raise Refusal("stage_handoff_authorization_required")
        if not re.fullmatch(r"[a-z][a-z0-9.-]{0,95}\.json", audit_name):
            raise Refusal("stage_handoff_audit_name_invalid")
        path = self.path("stage", record["instance"])
        if self.read("stage", record["instance"]) != record:
            raise Refusal("stage_handoff_ledger_changed")
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != expected_record_sha256:
            raise Refusal("stage_handoff_record_digest_mismatch")
        audit_path = self.ledger / audit_name
        if audit_path.is_symlink():
            raise Refusal("stage_handoff_audit_alias")
        audit_raw = audit_path.read_bytes()
        if hashlib.sha256(audit_raw).hexdigest() != expected_audit_sha256:
            raise Refusal("stage_handoff_audit_digest_mismatch")
        audit = json.loads(audit_raw)
        binding = {
            "instance": record["instance"],
            "container_id": expected[0],
            "image": expected[1],
            "source_sha": expected[2],
            "ledger_sha256": expected_record_sha256,
            "registration_task_status": "unknown",
            "business_status": "INCOMPLETE",
        }
        if not isinstance(audit, dict) or any(
            audit.get(key) != value for key, value in binding.items()
        ):
            raise Refusal("stage_handoff_audit_binding_mismatch")
        plan = dict(
            binding,
            action="owner_handoff",
            schema=1,
            authorization=authorization,
            audit_name=audit_name,
            audit_sha256=expected_audit_sha256,
            reservation_bytes=record["memory"],
            volumes=record["volumes"],
            container_and_volumes_preserved=True,
        )
        plan_sha256 = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
        if (apply and expected_plan_sha256 != plan_sha256) or (not apply and expected_plan_sha256):
            raise Refusal("stage_handoff_plan_digest_mismatch")
        self.verify_handoff_stopped(record)
        result = {"status": "preview", "applied": False, "plan": plan, "plan_sha256": plan_sha256}
        if not apply:
            return result
        archive_root = self.ledger / "releases"
        if archive_root.is_symlink():
            raise Refusal("stage_handoff_archive_alias")
        archive_root.mkdir(mode=0o700, exist_ok=True)
        archive = archive_root / f"owner-handoff-{record['instance']}-{expected_record_sha256}.json"
        if archive.exists() or archive.is_symlink():
            raise Refusal("stage_handoff_partial_archive_requires_review")
        with archive.open("xb") as stream:
            archive.chmod(0o600)
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        if archive.read_bytes() != original:
            raise Refusal("stage_handoff_archive_mismatch")
        # The administrator lock covers the second live check and ledger commit.
        self.verify_handoff_stopped(record)
        if (
            self.read("stage", record["instance"]) != record
            or path.read_bytes() != original
            or audit_path.is_symlink()
            or audit_path.read_bytes() != audit_raw
        ):
            raise Refusal("stage_handoff_evidence_changed")
        handoff = dict(plan, plan_sha256=plan_sha256, archive=archive.name, audit=audit)
        atomic_json(path, dict(record, retired=True, reservation_handoff=handoff))
        LOG.info(
            "stage_owner_handoff instance=%s authorization=%s", record["instance"], authorization
        )
        return dict(result, status="applied", applied=True, archive=archive.name)

    def verify_handoff_stopped(self, record: dict) -> None:
        """Revalidate registered resource ownership and exclusive stopped-stage use."""
        state = self.owned(record)["State"]
        if state.get("Running") is not False or state.get("Status") not in {"exited", "created"}:
            raise Refusal("stage_handoff_requires_stopped_container")
        for volume in record["volumes"].values():
            users = command("docker", "ps", "-aq", "--no-trunc", "--filter", f"volume={volume}")
            if set(users.splitlines()) - {record["container_id"]}:
                raise Refusal("stage_handoff_volume_in_use")

    def cleanup(self, record: dict) -> None:
        if record["environment"] != "dev":
            raise Refusal("only_dev_cleanup_allowed")
        self.verify_resources(record)
        if record["container_id"]:
            if self.owned(record)["State"]["Running"]:
                raise Refusal("stop_dev_before_cleanup")
            self.owned(record)
            command("docker", "rm", record["container_id"])
        else:
            self.stop(record)
        record.update(container_id=None, projection=None, retired=True)
        atomic_json(self.path(record["environment"], record["instance"]), record)

    def replace_stage_image(self, record: dict, image: str) -> None:
        """Explicit candidate refresh; production promotion remains a G2 contract."""
        if record["environment"] != "stage" or not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise Refusal("only_stage_immutable_replace_allowed")
        replacement = inspect("image", image)
        labels = replacement["Config"].get("Labels", {})
        if (
            replacement["Architecture"] != "arm64"
            or replacement["Os"] != "linux"
            or labels.get(PREFIX + "runtime") != "docker"
            or labels.get(PREFIX + "role") == "development"
        ):
            raise Refusal("runtime_image_required")
        if (
            record.get("model_instance")
            and labels.get(PREFIX + "model-credentials") != "aes-gcm-v1"
        ):
            raise Refusal("encrypted_model_image_required")
        self.verify_resources(record)
        if record["container_id"]:
            if self.owned(record, replacing_pre_model=True)["State"]["Running"]:
                raise Refusal("stop_stage_before_replace")
            self.owned(record, replacing_pre_model=True)
            command("docker", "rm", record["container_id"])
        else:
            self.stop(record)
        record.update(
            previous_image=record["image"],
            image=replacement["Id"],
            source_sha=labels.get("org.opencontainers.image.revision"),
            container_id=None,
            projection=None,
        )
        atomic_json(self.path(record["environment"], record["instance"]), record)

    def enable_model_credentials(self, record: dict) -> None:
        """Explicit one-time stage provisioning; never regenerate existing secrets."""
        if record["environment"] != "stage" and not (
            record["environment"] == "prod" and record.get("purpose") == "rehearsal"
        ):
            raise Refusal("model_credentials_stage_only")
        self.verify_resources(record)
        if record["container_id"] and self.owned(record)["State"]["Running"]:
            raise Refusal("stop_stage_before_model_initialization")
        image = inspect("image", record["image"])
        if image["Config"].get("Labels", {}).get(PREFIX + "model-credentials") != "aes-gcm-v1":
            raise Refusal("encrypted_model_image_required")
        if record.get("model_instance"):
            if record.get("model_store_state") != "ready":
                raise Refusal("model_store_initialization_incomplete")
            return
        # Account for the bounded initializer and the running administrative controller.
        used = sum(
            inspect("container", i)["HostConfig"]["Memory"]
            for i in command("docker", "ps", "-q").splitlines()
        )
        if any(
            inspect("container", i)["HostConfig"]["Memory"] <= 0
            for i in command("docker", "ps", "-q").splitlines()
        ):
            raise Refusal("unbounded_running_container")
        if used + 128 * 1024**2 + 2 * GIB > int(
            command("docker", "info", "--format", "{{.MemTotal}}")
        ):
            raise Refusal("vm_memory_budget_exceeded")
        volume = record["name"] + "-model-key"
        if volume in command("docker", "volume", "ls", "--format", "{{.Name}}").splitlines():
            raise Refusal("resource_unregistered")
        labels = [part for k, v in record["labels"].items() for part in ("--label", f"{k}={v}")]
        command("docker", "volume", "create", *labels, volume)
        if record["container_id"]:
            self.owned(record)
            command("docker", "rm", record["container_id"])
        record.update(
            model_instance=uuid.uuid4().hex,
            model_store_state="initializing",
            container_id=None,
            projection=None,
        )
        record["volumes"]["model_key"] = volume
        atomic_json(self.path(record["environment"], record["instance"]), record)
        command(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--user",
            "0:0",
            "--cap-drop",
            "ALL",
            "--cap-add",
            "CHOWN",
            "--cap-add",
            "SETUID",
            "--cap-add",
            "SETGID",
            "--security-opt",
            "no-new-privileges:true",
            "--memory",
            "128m",
            "--memory-swap",
            "128m",
            "--cpus",
            ".5",
            "--pids-limit",
            "32",
            "--log-opt",
            "max-size=10m",
            "--log-opt",
            "max-file=3",
            "--mount",
            f"type=volume,src={volume},dst=/run/rwb-model-key",
            "--mount",
            f"type=volume,src={record['volumes']['credentials']},dst=/run/rwb-secrets",
            "--entrypoint",
            "/opt/rwb/venv/bin/python",
            record["image"],
            "-I",
            "-B",
            "-c",
            "import os; os.chmod('/run/rwb-model-key',0o700); os.chown('/run/rwb-model-key',10001,10001); "
            "os.setgid(10001); os.setuid(10001); "
            "os.execv('/opt/rwb/venv/bin/python',['python','-I','-B','/opt/rwb/app/research_web/model_credentials.py',"
            "'--backend','docker-encrypted','--data-home','/run/rwb-secrets',"
            "'--credential-root','/run/rwb-secrets/models','--key-root','/run/rwb-model-key',"
            f"'--instance','{record['model_instance']}','--initialize'])",
        )
        record["model_store_state"] = "ready"
        atomic_json(self.path(record["environment"], record["instance"]), record)

    def credential_probe(self, record: dict) -> dict:
        """Serial 128MiB fixtures inside the stopped candidate's reservation."""
        if record["environment"] != "stage":
            raise Refusal("credential_probe_stage_only")
        self.verify_resources(record)
        if record["container_id"] and self.owned(record)["State"]["Running"]:
            raise Refusal("stop_stage_before_credential_probe")
        if command("docker", "ps", "-q", "--filter", "name=^/buildx_buildkit_rwb-dev-builder0$"):
            raise Refusal("cold_build_active_stop_builder_first")
        running = [inspect("container", i) for i in command("docker", "ps", "-q").splitlines()]
        limits = [c["HostConfig"]["Memory"] for c in running]
        if any(limit <= 0 for limit in limits):
            raise Refusal("unbounded_running_container")
        if sum(limits) + 128 * 1024**2 + 2 * GIB > int(
            command("docker", "info", "--format", "{{.MemTotal}}")
        ):
            raise Refusal("vm_memory_budget_exceeded")
        image = inspect("image", record["image"])
        if image["Config"].get("Labels", {}).get(PREFIX + "model-credentials") != "aes-gcm-v1":
            raise Refusal("encrypted_model_image_required")
        identity = uuid.uuid4().hex
        labels = {**record["labels"], PREFIX + "credential-probe": identity}
        volumes = {
            key: record["name"] + "-probe-" + identity[:8] + "-" + key
            for key in ("a-records", "a-key", "b-records", "b-key")
        }
        existing = command("docker", "volume", "ls", "--format", "{{.Name}}").splitlines()
        if any(v in existing for v in volumes.values()):
            raise Refusal("resource_unregistered")
        label_args = [part for k, v in labels.items() for part in ("--label", f"{k}={v}")]
        for volume in volumes.values():
            command("docker", "volume", "create", *label_args, volume)
        base = [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--network",
            "none",
            "--memory",
            "128m",
            "--memory-swap",
            "128m",
            "--cpus",
            ".5",
            "--pids-limit",
            "32",
            "--log-opt",
            "max-size=10m",
            "--log-opt",
            "max-file=3",
            "--security-opt",
            "no-new-privileges:true",
        ]
        mounts = [
            part
            for k, v in volumes.items()
            for part in ("--mount", f"type=volume,src={v},dst=/init/{k}")
        ]
        command(
            *base,
            "--user",
            "0:0",
            "--cap-drop",
            "ALL",
            "--cap-add",
            "CHOWN",
            *mounts,
            "--entrypoint",
            "/bin/sh",
            record["image"],
            "-c",
            "chmod 700 /init/* && chown 10001:10001 /init/*",
        )
        instances = {"a": uuid.uuid4().hex, "b": uuid.uuid4().hex}
        receipt: dict = {
            "memory": 128 * 1024**2,
            "reservation": "stopped-stage",
            "volumes": volumes,
            "labels": labels,
            "instances": instances,
            "assertions": {},
        }
        record.setdefault("credential_probes", []).append(receipt)
        atomic_json(self.path(record["environment"], record["instance"]), record)
        for phase, records, keys, instance in (
            ("init-a", "a-records", "a-key", instances["a"]),
            ("init-b", "b-records", "b-key", instances["b"]),
            ("check-a-before-clear", "a-records", "a-key", instances["a"]),
            ("clear-b", "b-records", "b-key", instances["b"]),
            ("check-a-after-clear", "a-records", "a-key", instances["a"]),
            ("negative", "a-records", "b-key", instances["a"]),
        ):
            for volume in volumes.values():
                if inspect("volume", volume).get("Labels") != labels:
                    raise Refusal("probe_volume_ownership_mismatch")
            result = json.loads(
                command(
                    *base,
                    "--user",
                    "10001:10001",
                    "--cap-drop",
                    "ALL",
                    "--tmpfs",
                    "/tmp:rw,nosuid,nodev,mode=1777,size=32m",
                    "--mount",
                    f"type=volume,src={volumes[records]},dst=/run/rwb-secrets",
                    "--mount",
                    f"type=volume,src={volumes[keys]},dst=/run/rwb-model-key"
                    + (",readonly" if not phase.startswith("init") else ""),
                    "--entrypoint",
                    "/usr/local/bin/node",
                    record["image"],
                    "/opt/rwb/docker/credential_probe.mjs",
                    phase,
                    instance,
                )
            )
            if result != {"phase": phase, "assertions_passed": True}:
                raise Refusal("credential_probe_failed")
            receipt["assertions"][phase] = True
            atomic_json(self.path(record["environment"], record["instance"]), record)
        return {
            "assertions": receipt["assertions"],
            "memory": receipt["memory"],
            "same_internal_paths": True,
            "full_stage_instances": False,
        }


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("environment", choices=MEMORY)
    parser.add_argument("instance", type=validate_name)
    parser.add_argument(
        "action",
        choices=(
            "register",
            "up",
            "status",
            "doctor",
            "stop",
            "rebuild",
            "exec",
            "cleanup",
            "replace-image",
            "enable-model-credentials",
            "credential-probe",
            "release-reservation",
            "owner-handoff",
        ),
    )
    parser.add_argument("--image")
    parser.add_argument("--port", type=int)
    parser.add_argument("--purpose", choices=("rehearsal",))
    parser.add_argument("--subnet")
    parser.add_argument("--resume-registration", action="store_true")
    parser.add_argument("--expected-container")
    parser.add_argument("--expected-image")
    parser.add_argument("--expected-source")
    parser.add_argument("--completed-task")
    parser.add_argument("--expected-record-sha256")
    parser.add_argument("--handoff-audit")
    parser.add_argument("--expected-audit-sha256")
    parser.add_argument("--owner-authorization")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--expected-plan-sha256")
    arguments, extra = parser.parse_known_args()
    arguments.command = extra
    release_options = (
        arguments.expected_container,
        arguments.expected_image,
        arguments.expected_source,
        arguments.completed_task,
    )
    if arguments.action == "release-reservation":
        if not all(release_options):
            parser.error("release_identity_and_completed_task_required")
    elif arguments.action == "owner-handoff":
        if (
            not all(release_options[:3])
            or not all(
                (
                    arguments.expected_record_sha256,
                    arguments.handoff_audit,
                    arguments.expected_audit_sha256,
                    arguments.owner_authorization,
                )
            )
            or arguments.completed_task
        ):
            parser.error("handoff_identity_audit_and_authorization_required")
        if arguments.apply != bool(arguments.expected_plan_sha256):
            parser.error("handoff_apply_requires_plan_digest")
    elif any(release_options):
        parser.error("release_options_only")
    if arguments.action != "owner-handoff" and any(
        (
            arguments.expected_record_sha256,
            arguments.handoff_audit,
            arguments.expected_audit_sha256,
            arguments.owner_authorization,
            arguments.apply,
            arguments.expected_plan_sha256,
        )
    ):
        parser.error("handoff_options_only")
    if arguments.purpose and (arguments.action != "register" or arguments.environment != "prod"):
        parser.error("purpose_is_prod_registration_only")
    if extra and arguments.action != "exec":
        parser.error("unexpected_arguments")
    if arguments.port is not None and arguments.action != "register":
        parser.error("port_is_registration_only")
    if (arguments.subnet or arguments.resume_registration) and arguments.action != "register":
        parser.error("subnet_and_resume_are_registration_only")
    if arguments.image and arguments.action not in {"register", "rebuild", "replace-image"}:
        parser.error("image_is_registration_or_dev_rebuild_only")
    if arguments.port is not None and not 1024 <= arguments.port <= 65535:
        parser.error("port_must_be_1024_to_65535")
    ledger = Path("/ledger")
    logging.basicConfig(
        filename=ledger / "logs/manager.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    manager = Manager(ledger, os.environ["RWB_MANAGER_ROOT"], os.environ["RWB_WORKTREE"])
    try:
        record = (
            manager.register(arguments)
            if arguments.action == "register"
            else manager.read(arguments.environment, arguments.instance)
        )
        LOG.info(
            "operation environment=%s instance=%s action=%s",
            arguments.environment,
            arguments.instance,
            arguments.action,
        )
        if arguments.action not in {"status", "doctor", "exec"}:
            print(
                json.dumps(
                    {
                        "action": arguments.action,
                        "target": {
                            "environment": record["environment"],
                            "instance": record["instance"],
                            "image": record["image"],
                            "data_volume": record["volumes"]["data"],
                            "guest_data_root": "/data/research-web",
                            "container_id": record["container_id"],
                        },
                    },
                    sort_keys=True,
                ),
                file=sys.stderr,
            )
        if arguments.action == "up":
            output = manager.up(record)
        elif arguments.action == "rebuild":
            if arguments.environment != "dev":
                raise Refusal("only_dev_rebuild_allowed")
            replacement = None
            if arguments.image:
                if not re.fullmatch(r"sha256:[0-9a-f]{64}", arguments.image):
                    raise Refusal("immutable_image_id_required")
                replacement = inspect("image", arguments.image)
                if (
                    replacement["Architecture"] != "arm64"
                    or replacement["Os"] != "linux"
                    or replacement["Config"].get("Labels", {}).get(PREFIX + "role") != "development"
                ):
                    raise Refusal("development_image_required")
            manager.stop(record)
            manager.owned(record)
            command("docker", "rm", record["container_id"])
            record.update(container_id=None, projection=None)
            if replacement:
                record["previous_image"] = record["image"]
                record["image"] = replacement["Id"]
                record["source_sha"] = (
                    replacement["Config"].get("Labels", {}).get("org.opencontainers.image.revision")
                )
            atomic_json(manager.path(arguments.environment, arguments.instance), record)
            output = manager.up(record)
        elif arguments.action == "stop":
            manager.stop(record)
            output = manager.status(record)
        elif arguments.action == "enable-model-credentials":
            manager.enable_model_credentials(record)
            output = manager.status(record)
        elif arguments.action == "credential-probe":
            output = manager.credential_probe(record)
        elif arguments.action == "cleanup":
            manager.cleanup(record)
            output = manager.status(record)
        elif arguments.action == "release-reservation":
            output = manager.release_stage(record, release_options[:3], arguments.completed_task)
        elif arguments.action == "owner-handoff":
            output = manager.owner_handoff(
                record,
                release_options[:3],
                expected_record_sha256=arguments.expected_record_sha256,
                audit_name=arguments.handoff_audit,
                expected_audit_sha256=arguments.expected_audit_sha256,
                authorization=arguments.owner_authorization,
                apply=arguments.apply,
                expected_plan_sha256=arguments.expected_plan_sha256,
            )
        elif arguments.action == "replace-image":
            if not arguments.image:
                raise Refusal("explicit_image_required")
            manager.replace_stage_image(record, arguments.image)
            output = manager.status(record)
        elif arguments.action == "exec":
            if arguments.environment != "dev" or not arguments.command:
                raise Refusal("dev_command_required")
            manager.owned(record)
            cmd = arguments.command
            if cmd[0] == "--":
                cmd = cmd[1:]
            return subprocess.run(
                ["docker", "exec", "--workdir", "/workspace", record["container_id"], *cmd],
                check=False,
            ).returncode
        else:
            output = manager.status(record)
            if arguments.action == "doctor":
                output["capability_gaps"] = {
                    "model_credentials": (
                        "encrypted_backend_bound_generation_not_verified"
                        if record.get("model_store_state") == "ready"
                        else "model_credential_backend_unavailable"
                    ),
                    "linux_research_sandbox": "research_sandbox_unsupported",
                    "invited_user_authentication": "NOT_IMPLEMENTED_G4",
                    "public_ingress": "NOT_IMPLEMENTED_G5",
                    "vendor_calls": "NOT_RUN",
                }
        print(json.dumps(output, sort_keys=True))
        return 0
    except (Refusal, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        code = str(error) if isinstance(error, Refusal) else "manager_state_or_command_failed"
        LOG.error("operation_refused code=%s", code)
        print(json.dumps({"ok": False, "issue": code}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
