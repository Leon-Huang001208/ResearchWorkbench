"""Retire owned pytest temp roots while preserving the real test outcome."""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import logging
import os
import posixpath
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

try:
    import fcntl
except ImportError:
    fcntl = None

log = logging.getLogger(__name__)
TASK_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")
MAX_EVIDENCE_BYTES = 64 * 1024 * 1024
MAX_ACTIVE_ROOT_BYTES = 512 * 1024 * 1024
MAX_BATCH_CASES = 20
FREE_FLOOR_BYTES = 3 * 1024**3


class RetentionError(RuntimeError):
    """A stable fail-closed reason for an unretired test root."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _free(path: Path) -> int:
    status = os.statvfs(path)
    return status.f_bavail * status.f_frsize


@contextmanager
def _task_lock(parent: Path, task_id: str):
    if fcntl is None:
        raise RetentionError("platform_lock_unavailable")
    lock = parent / f".rwb-test-{task_id}.lock"
    try:
        descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as error:
        raise RetentionError("task_lock_busy_or_invalid") from error
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) & 0o077
        ):
            raise RetentionError("task_lock_identity")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as error:
            raise RetentionError("task_lock_busy_or_invalid") from error
        try:
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


def _save(path: Path, record: dict) -> None:
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    except (OSError, ValueError, TypeError):
        temporary.unlink(missing_ok=True)
        raise


def _phase(path: Path, record: dict, status: str) -> None:
    record["status"] = status
    record.setdefault("history", []).append({"status": status, "at": _now()})
    _save(path, record)
    log.info("test_temp_retention status=%s task=%s", status, record["taskId"])


def _load(receipt: Path) -> dict:
    info = receipt.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        raise RetentionError("receipt_identity")
    try:
        record = json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RetentionError("receipt_invalid") from error
    if record.get("schemaVersion") != 1 or not TASK_ID.fullmatch(record.get("taskId", "")):
        raise RetentionError("receipt_invalid")
    return record


def _owner(record: dict, root: Path) -> None:
    try:
        info = root.lstat()
        marker = root / "owner.json"
        mark = marker.lstat()
        value = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RetentionError("root_identity") from error
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or (info.st_dev, info.st_ino) != (record["device"], record["inode"])
        or not root.name.startswith(f"rwb-test-{record['taskId']}-")
        or not stat.S_ISREG(mark.st_mode)
        or mark.st_nlink != 1
        or value
        != {
            key: record[key]
            for key in (
                "taskId",
                "candidate",
                "root",
                "uid",
                "device",
                "inode",
                "nonce",
                "batchId",
                "nodeIds",
                "exactCheckout",
            )
        }
    ):
        raise RetentionError("root_identity")


def _evidence(path: Path, proof_root: Path, *, failed: bool = False) -> dict:
    path = path.absolute()
    try:
        if path.resolve() != path or not path.is_relative_to(proof_root):
            raise RetentionError("evidence_identity")
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or (not failed and info.st_size > MAX_EVIDENCE_BYTES)
        ):
            raise RetentionError("evidence_identity")
        if failed:
            digest = _bounded_hash(path)
        else:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as error:
        raise RetentionError("evidence_identity") from error
    return {"path": str(path), "sha256": digest, "bytes": info.st_size}


def _subtest_totals_match(
    stdout: Path, *, cases: int, skipped: int, missing: int, collection_recorded: bool
) -> bool:
    if missing < 1:
        return False
    with stdout.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, os.SEEK_END) - 4096))
        lines = re.sub(rb"\x1b\[[0-9;]*m", b"", stream.read()).rstrip().splitlines()
    summary = (
        re.fullmatch(rb"(?:=+ )?(.+) in [0-9.]+s(?: \([^)]*\))?(?: =+)?", lines[-1])
        if lines
        else None
    )
    if summary is None:
        return False
    totals = {}
    for item in summary[1].split(b", "):
        entry = re.fullmatch(
            rb"([1-9][0-9]*) (passed|skipped|xfailed|xpassed|warnings?|subtests passed)", item
        )
        if entry is None or entry[2] in totals:
            return False
        totals[entry[2]] = int(entry[1])
    passed = totals.get(b"passed", 0) + totals.get(b"xpassed", 0)
    subtests_passed = totals.get(b"subtests passed", 0)
    return (
        subtests_passed <= missing <= subtests_passed + (skipped if collection_recorded else 0)
        and passed + subtests_passed + skipped == cases + missing
        and totals.get(b"skipped", 0) + totals.get(b"xfailed", 0) == skipped
    )


COLLECTION_PREFIX = b"rwb-managed-pytest-collection "


def _collected_node_ids(stdout: Path) -> list[str] | None:
    nodes = None
    with stdout.open("rb") as stream:
        for line in stream:
            if not line.startswith(COLLECTION_PREFIX):
                continue
            if nodes is not None:
                raise RetentionError("junit_not_passed")
            nodes = json.loads(line[len(COLLECTION_PREFIX) :])
            if (
                not isinstance(nodes, list)
                or not 1 <= len(nodes) <= MAX_BATCH_CASES
                or any(not isinstance(node, str) or "::" not in node for node in nodes)
                or len(set(nodes)) != len(nodes)
            ):
                raise RetentionError("junit_not_passed")
    return nodes


def _junit_cases_match(
    cases: list[ElementTree.Element], node_ids: list[str], *, exact: bool = False
) -> bool:
    identities = [(case.get("classname", ""), case.get("name", "")) for case in cases]
    if len(set(identities)) != len(cases) or (exact and len(node_ids) != len(cases)):
        return False
    covered = set()
    for node_id in node_ids:
        path, _, address = node_id.partition("::")
        test, bracket, params = address.partition("[")
        *parents, name = test.split("::")
        module = posixpath.normpath(path).removesuffix(".py").replace("/", ".")
        classname = ".".join([module, *parents])
        class_selector = f"{classname}.{name}"
        pattern = re.escape(name + bracket + params)
        if not exact and not bracket:
            pattern += r"(?:\[.*\])?"
        matched = {
            (case_class, case_name)
            for case_class, case_name in identities
            if (case_class == classname and re.fullmatch(pattern, case_name, re.DOTALL))
            or (
                not exact
                and not bracket
                and (case_class == class_selector or case_class.startswith(class_selector + "."))
            )
        }
        if not matched:
            return False
        covered.update(matched)
    return len(covered) == len(cases)


def _junit_passed(path: Path, stdout: Path, node_ids: list[str]) -> dict:
    try:
        xml = ElementTree.parse(path).getroot()
        suites = list(xml.iter("testsuite"))
        counts = {
            name: sum(int(suite.attrib.get(name, "0")) for suite in suites)
            for name in ("tests", "failures", "errors", "skipped")
        }
        cases = list(xml.iter("testcase"))
        embedded_failures = any(node.tag in {"failure", "error"} for node in xml.iter())
        missing = counts["tests"] - len(cases)
        collected = _collected_node_ids(stdout)
        if (
            not 1 <= len(cases) <= MAX_BATCH_CASES
            or counts["failures"]
            or counts["errors"]
            or embedded_failures
            or counts["skipped"] != sum(1 for case in cases for _ in case.iter("skipped"))
            or not _junit_cases_match(cases, node_ids)
            or (collected is not None and not _junit_cases_match(cases, collected, exact=True))
            or (
                missing
                and not _subtest_totals_match(
                    stdout,
                    cases=len(cases),
                    skipped=counts["skipped"],
                    missing=missing,
                    collection_recorded=collected is not None,
                )
            )
        ):
            raise RetentionError("junit_not_passed")
    except (OSError, ValueError, ElementTree.ParseError) as error:
        raise RetentionError("junit_invalid") from error
    return counts


def _batch_result(path: Path, proof_root: Path, record: dict, files: dict, *, failed=False) -> dict:
    identity = _evidence(path, proof_root, failed=failed)
    try:
        value = json.loads(Path(identity["path"]).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RetentionError("batch_result_invalid") from error
    required = {
        "schemaVersion",
        "taskId",
        "candidate",
        "rootNonce",
        "batchId",
        "nodeIds",
        "exitCode",
        "junitSha256",
        "stdoutSha256",
        "stderrSha256",
    }
    if (
        not isinstance(value, dict)
        or set(value) != required
        or value["schemaVersion"] != 1
        or value["taskId"] != record["taskId"]
        or value["candidate"] != record["candidate"]
        or value["rootNonce"] != record["nonce"]
        or value["batchId"] != record["batchId"]
        or value["nodeIds"] != record["nodeIds"]
        or type(value["exitCode"]) is not int
        or (not failed and value["exitCode"] != 0)
        or value["junitSha256"] != files["junit"]["sha256"]
        or value["stdoutSha256"] != files["stdout"]["sha256"]
        or value["stderrSha256"] != files["stderr"]["sha256"]
    ):
        raise RetentionError("batch_result_not_passed")
    return {**identity, "batchId": value["batchId"], "nodeIds": value["nodeIds"]}


def _has_open_files(root: Path, *other: Path) -> bool:
    try:
        result = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-Fn"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RetentionError("open_file_inventory") from error
    if result.returncode != 0:
        raise RetentionError("open_file_inventory")
    names = {str(path) for path in (root, *other)}
    prefix = str(root) + "/"
    return any(
        line.startswith("n") and (line[1:] in names or line[1:].startswith(prefix))
        for line in result.stdout.splitlines()
    )


def _scan(root: Path, device: int) -> dict:
    counts: Counter[tuple[int, int]] = Counter()
    links = {}
    bytes_by_inode = {}
    entries = {}
    folders = 0
    symlinks = 0

    def onerror(error: OSError) -> None:
        raise error

    try:
        for folder, dirs, files in os.walk(root, followlinks=False, onerror=onerror):
            directory = Path(folder)
            paths = ([directory] if directory == root else []) + [
                directory / item for item in dirs + files
            ]
            for name in paths:
                info = name.lstat()
                if (
                    info.st_uid != os.getuid()
                    or info.st_dev != device
                    or getattr(info, "st_flags", 0) != 0
                ):
                    raise RetentionError("nested_identity")
                relative = "." if name == root else name.relative_to(root).as_posix()
                entry: dict[str, int | str] = {"device": info.st_dev, "inode": info.st_ino}
                if stat.S_ISDIR(info.st_mode):
                    folders += 1
                    entry["kind"] = "directory"
                elif stat.S_ISLNK(info.st_mode):
                    symlinks += 1
                    entry.update(kind="symlink", target=os.readlink(name))
                elif stat.S_ISREG(info.st_mode):
                    identity = (info.st_dev, info.st_ino)
                    counts[identity] += 1
                    links[identity] = info.st_nlink
                    bytes_by_inode[identity] = info.st_size
                    with name.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    entry.update(kind="file", bytes=info.st_size, sha256=digest)
                else:
                    raise RetentionError("nested_special_file")
                entries[relative] = entry
    except OSError as error:
        raise RetentionError("nested_inventory") from error
    if any(counts[identity] != links[identity] for identity in counts):
        raise RetentionError("external_hardlink")
    return {
        "files": sum(counts.values()),
        "uniqueFiles": len(counts),
        "directories": folders,
        "symlinks": symlinks,
        "logicalBytes": sum(bytes_by_inode.values()),
        "entries": entries,
    }


def _assert_contents(root: Path, record: dict, *, allow_removed: bool) -> None:
    expected = record["contents"]["entries"]
    current = _scan(root, record["device"])["entries"]
    if not allow_removed and current != expected:
        raise RetentionError("root_contents_changed")
    if allow_removed and (
        "." not in current or any(expected.get(path) != value for path, value in current.items())
    ):
        raise RetentionError("root_contents_changed")


def _require_absent_result(result: Path) -> None:
    with os.scandir(result.parent) as entries:
        if any(
            entry.name == result.name or entry.name.startswith(result.name + ".")
            for entry in entries
        ):
            raise RetentionError("interrupted_result_present")


def _require_stopped(root: Path, batch_id: str, outputs: tuple[Path, ...]) -> None:
    # Older controllers did not hold the task lock after starting a worker.
    batch = re.escape(batch_id)
    base = re.escape(str(root / "active"))
    pattern = rf"test_artifact_retention[.]py (run .*--batch-id[ =]{batch}( |$)|--pytest-worker .*--basetemp={base}( |$))"
    probe = subprocess.run(
        ["/usr/bin/pgrep", "-f", pattern], capture_output=True, timeout=30, check=False
    )
    if probe.returncode != 1 or probe.stderr or _has_open_files(root, *outputs):
        raise RetentionError("interrupted_execution_unconfirmed")


def _web_controller(record: dict, proof: Path) -> dict:
    batch, candidate = record["batchId"], record["candidate"]
    offset = batch.split("-")[1]
    summary = proof / f"interrupted-{offset}-summary.txt"
    controller = Path.cwd() / "logs" / "verification" / candidate / "business-python.log"
    summary_id = _evidence(summary, proof)
    controller_id = _evidence(controller, controller.parent)
    lines = summary.read_text(encoding="utf-8").splitlines()
    entries = [
        line
        for line in controller.read_text(encoding="utf-8").splitlines()
        if batch in line.split()
    ]
    if (
        len(entries) != 1
        or not re.fullmatch(
            rf"{int(offset)} +{batch} +1 +[0-9]+(?:[.][0-9]+)? +test_temp_retention status=blocked code=retention_io_error *",
            entries[0],
        )
        or len(lines) < 4
        or lines[0]
        != f"Task {record['taskId']} candidate {candidate} batch {batch} root {record['root']}"
        or not lines[1].startswith(
            "run exit 1 retention_io_error. Worker exit unknown. Original result absent."
        )
        or not lines[2].startswith("admit blocked active_root_budget.")
        or lines[3:] != record["nodeIds"]
    ):
        raise RetentionError("interruption_unproven")
    return {"controller": controller_id, "summary": summary_id}


def _controller_lines(record: dict, controller: Path, digest: str) -> tuple[dict, list[str]]:
    if (
        record.get("exactCheckout") is not True
        or Path.cwd().name != record["taskId"]
        or not controller.is_absolute()
        or controller.parent.parts[-2:] != (".system_generated", "tasks")
        or not re.fullmatch(r"task-[0-9]+[.]log", controller.name)
        or controller.is_relative_to(Path(record["parent"]))
        or controller.is_relative_to(Path.cwd())
    ):
        raise RetentionError("interrupted_identity")
    controller_id = _evidence(controller, controller.parent)
    if controller_id["sha256"] != digest:
        raise RetentionError("interrupted_controller_changed")
    lines = [line for line in controller.read_text(encoding="utf-8").splitlines() if line]
    return controller_id, lines


def _research_controller(record: dict, proof: Path, controller: Path, digest: str) -> dict:
    """Only accept the original exact WeKnora runner and its independently pinned log."""
    task, batch = record["taskId"], record["batchId"]
    if (
        not re.fullmatch(r"rwb-research-batch-[0-9]{8}", task)
        or _checkout_identity(record["candidate"], mode="exact") != Path.cwd()
    ):
        raise RetentionError("interrupted_identity")
    controller_id, lines = _controller_lines(record, controller, digest)
    blocked = 'test_temp_retention status=blocked code=retention_io_error\n{"status": "blocked", "code": "retention_io_error"}\n'
    if (
        len(lines) < 4
        or sum(batch in line for line in lines) != 1
        or not re.fullmatch(rf"{batch} 1 [0-9]+(?:[.][0-9]+)? [0-9]+(?:[.][0-9]+)?", lines[-4])
        or lines[-3] != "Traceback (most recent call last):"
        or not re.fullmatch(r'  File "<stdin>", line [0-9]+, in <module>', lines[-2])
        or lines[-1] != f"AssertionError: {(blocked, '')!r}"
    ):
        raise RetentionError("interruption_unproven")
    summary = proof / "interrupted.json"
    nodes = proof / "research-web-weknora-formal-scope.nodes.json"
    summary_id, nodes_id = _evidence(summary, proof), _evidence(nodes, proof)
    data, scope = json.loads(summary.read_text()), json.loads(nodes.read_text())
    offset = int(batch.split("-")[2])
    if (
        not isinstance(scope, list)
        or len(scope) != 141  # Original runner checked the full list before taking 18-node slices.
        or not all(isinstance(node, str) for node in scope)
        or len(scope) != len(set(scope))
        or offset % 18
        or scope[offset : offset + 18] != record["nodeIds"]
    ):
        raise RetentionError("interrupted_selection")
    observed = (
        record["contents"]["logicalBytes"]
        if "contents" in record
        else _scan(Path(record["root"]), record["device"])["logicalBytes"]
    )
    expected = {
        "task": task,
        "candidate": record["candidate"],
        "batch": batch,
        "lease": (proof / f"{batch}-lease.json").relative_to(Path.cwd()).as_posix(),
        "root": record["root"],
        "status": "active",
        "controllerExitCode": 1,
        "error": "retention_io_error",
        "pytestExitCode": None,
        "resultMissing": True,
        "observedLogicalFileBytes": observed,
    }
    if (
        not isinstance(data, dict)
        or observed <= MAX_ACTIVE_ROOT_BYTES
        or any(
            key not in data or type(data[key]) is not type(value) or data[key] != value
            for key, value in expected.items()
        )
    ):
        raise RetentionError("interruption_unproven")
    return {
        "controller": controller_id,
        "summary": summary_id,
        "scope": nodes_id,
        "observedLogicalFileBytes": observed,
        "junit": data.get("junit"),
    }


def _backrefs_controller(record: dict, proof: Path, controller: Path, digest: str) -> dict:
    """An exact0 controller return code never supplies a missing worker wait."""
    task, candidate, nodes = record["taskId"], record["candidate"], record["nodeIds"]
    controller_id, lines = _controller_lines(record, controller, digest)
    head = _checkout_git("rev-parse", "HEAD")
    common = Path(_checkout_git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    gitdir = Path(_checkout_git("rev-parse", "--absolute-git-dir"))
    if (
        not re.fullmatch(r"rwb-knowledge-backrefs-[0-9]{8}", task)
        or not SHA.fullmatch(head)
        or _checkout_identity(head) != Path.cwd()
        or _checkout_git("branch", "--show-current") != f"codex/{task}-knowledge-backrefs"
        or gitdir != common / "worktrees" / task
        or (gitdir / "gitdir").read_text().strip() != str(Path.cwd() / ".git")
    ):
        raise RetentionError("interrupted_identity")
    _checkout_git("merge-base", "--is-ancestor", candidate, head)
    commands = proof / "commands.json"
    command_id = _evidence(commands, proof)
    data = json.loads(commands.read_text())
    match data:
        case [[code, [str(python), *args]]] if (
            type(code) is int and code == 1 and Path(python).is_absolute()
        ):
            pass
        case _:
            raise RetentionError("interruption_unproven")
    expected = [
        "scripts/test_artifact_retention.py",
        "run",
        "--parent",
        record["parent"],
        "--receipt",
        str((proof / "exact0-lease.json").relative_to(Path.cwd())),
        "--task-id",
        task,
        "--candidate",
        candidate,
        "--batch-id",
        "exact0",
    ]
    for node in nodes:
        expected.extend(["--node-id", node])
    if (
        len(nodes) != 20
        or len(set(nodes)) != 20
        or args != expected
        or len(lines) < 5
        or lines.count("test_temp_retention status=blocked code=retention_io_error") != 1
        or sum(line.startswith("subprocess.CalledProcessError:") for line in lines) != 1
        or lines[-1]
        != f"subprocess.CalledProcessError: Command '{data[0][1]!r}' returned non-zero exit status 1."
    ):
        raise RetentionError("interruption_unproven")
    index = lines.index("test_temp_retention status=blocked code=retention_io_error")
    if lines[index + 1 : index + 3] != [
        '{"status": "blocked", "code": "retention_io_error"}',
        "Traceback (most recent call last):",
    ] or not re.fullmatch(r'  File "/.+/module[.]py", line [0-9]+, in <module>', lines[index + 3]):
        raise RetentionError("interruption_unproven")
    return {"controller": controller_id, "commands": command_id, "checkoutHead": head}


# One audited controller cancellation. No caller-supplied replacement digests.
_CANCEL_SESSION = "83a4e9f9-6fec-48a0-b6d6-c2b1acff0396"
_CANCEL_BASE = Path.home() / ".t3/userdata/providers/antigravity"
_CANCEL_LINES = (1739, 1748, 1749, 1752)
_CANCEL_EVENTS = "0a00d488ab5fbcfb11a18b1fefcacea368fc87a6ca80c8026c2cfe973d107e11"
_CANCEL_LOG = "cf21edfdb41009b8b41fe6c510ad6ee28968957ae20bd761da844833ab0068d6"
_CANCEL_FILES = {
    "commands.txt": "cca5189b86759791da070936a7954db61fb39329236411d4275cdf6293ead2b3",
    "exits.jsonl": "7b3780696bd15ab1a5e227e9c128aa0b666039942817e3c727269c3521ecd373",
    "risk-002.log": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "risk-002.stdout": "010e1bf149bf34edd39e5e4c080b9046e21f319b96ef309b62d2650fd40f60e9",
    "risk-002.stderr": "f3889f1a4b86c8a4c6e5ce915326cad1cec4c2c4b3d5785c06bb536c1e58ad7d",
}
_CANCEL_LEASE = "24a86ee3588a9bacba56a4033072b030ac7d56ff2d89d3e87ee61c42b378b6c2"


def _cancel_events(controller: Path) -> str:
    directory = controller.parent.parent
    if (
        controller != directory / "tasks/task-17031.log"
        or directory.parts[-4:]
        != ("antigravity-acp", "brain", _CANCEL_SESSION, ".system_generated")
        or directory.parents[4] != _CANCEL_BASE
        or _evidence(controller, directory)["sha256"] != _CANCEL_LOG
    ):
        raise RetentionError("cancel_controller_identity")
    transcript = directory / "logs/transcript_full.jsonl"
    _evidence(transcript, directory)
    # The full launch script, kill request, completed acknowledgement and SYSTEM
    # cancellation event are byte-pinned in order. Later turns can append freely.
    digest = hashlib.sha256()
    with transcript.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            if number in _CANCEL_LINES:
                digest.update(line)
            if number == _CANCEL_LINES[-1]:
                break
        else:
            raise RetentionError("cancel_events_missing")
    if digest.hexdigest() != _CANCEL_EVENTS:
        raise RetentionError("cancel_events_changed")
    return digest.hexdigest()


def _cancel_proof(record: dict, proof: Path, controller: Path, digest: str) -> dict:
    task = record["taskId"]
    head = _checkout_git("rev-parse", "HEAD")
    common = Path(_checkout_git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    gitdir = Path(_checkout_git("rev-parse", "--absolute-git-dir"))
    if (
        task != "risk-merge-1224"
        or record["candidate"] != "9116e734a77d001cd2501ad40dfb5f291e9fa5ee"
        or record["batchId"] != "risk-002"
        or record["exactCheckout"] is not True
        or digest != _CANCEL_LOG
        or not SHA.fullmatch(head)
        or _checkout_identity(head) != Path.cwd()
        or Path.cwd().name != task
        or _checkout_git("branch", "--show-current") != f"codex/{task}"
        or gitdir != common / "worktrees" / task
        or (gitdir / "gitdir").read_text().strip() != str(Path.cwd() / ".git")
    ):
        raise RetentionError("cancel_checkout_identity")
    _checkout_git("merge-base", "--is-ancestor", record["candidate"], head)
    initial = {
        key: record[key]
        for key in (
            "schemaVersion",
            "taskId",
            "candidate",
            "root",
            "parent",
            "parentDevice",
            "parentInode",
            "uid",
            "device",
            "inode",
            "nonce",
            "batchId",
            "nodeIds",
            "exactCheckout",
        )
    }
    initial.update(history=record["history"][:1], status="active")
    if hashlib.sha256(
        json.dumps(initial, sort_keys=True).encode()
    ).hexdigest() != _CANCEL_LEASE or (record["status"] == "active" and record != initial):
        raise RetentionError("cancel_lease_changed")
    events = _cancel_events(controller)
    _require_absent_result(proof / "risk-002.xml")
    _require_absent_result(proof / "risk-002.result.json")
    for name, expected in _CANCEL_FILES.items():
        if _evidence(proof / name, proof)["sha256"] != expected:
            raise RetentionError("cancel_files_changed")
    # commands.txt binds the full argv including Python, mode, receipt and ordered selectors.
    argv = shlex.split((proof / "commands.txt").read_text().splitlines()[-1])
    expected_args = [
        "scripts/test_artifact_retention.py",
        "run",
        "--mode",
        "exact",
        "--task-id",
        task,
        "--parent",
        record["parent"],
        "--candidate",
        record["candidate"],
        "--batch-id",
        "risk-002",
        "--receipt",
        "logs/risk/accept/risk-002-lease.json",
        "--python",
        argv[0],
    ]
    for node in record["nodeIds"]:
        expected_args.extend(["--node-id", node])
    if (
        argv[1:] != expected_args
        or _collected_node_ids(proof / "risk-002.stdout") != record["nodeIds"]
    ):
        raise RetentionError("interrupted_selection")
    return {
        "controller": {"path": str(controller), "sha256": digest},
        "controllerTask": f"{_CANCEL_SESSION}/task-17031",
        "controllerStatus": "cancelled",
        "controllerExitCode": None,
        "checkoutHead": head,
        "commands": dict(_CANCEL_FILES),
        "eventsSha256": events,
        "initialLeaseSha256": _CANCEL_LEASE,
        "outputHashes": {
            "stdout": _CANCEL_FILES["risk-002.stdout"],
            "stderr": _CANCEL_FILES["risk-002.stderr"],
            "junit": None,
        },
    }


def _legacy_proof(
    record: dict,
    proof: Path,
    outputs: dict[str, Path],
    controller_log: Path | None = None,
    controller_sha256: str | None = None,
) -> dict:
    if record["batchId"] == "risk-002":
        if controller_log is None or controller_sha256 is None:
            raise RetentionError("interrupted_controller_required")
        return _cancel_proof(record, proof, controller_log, controller_sha256)
    if record["batchId"] == "exact0" or record["batchId"].startswith("research-weknora-"):
        if controller_log is None or controller_sha256 is None:
            raise RetentionError("interrupted_controller_required")
        validate = _backrefs_controller if record["batchId"] == "exact0" else _research_controller
        evidence = validate(record, proof, controller_log, controller_sha256)
    else:
        if controller_log is not None or controller_sha256 is not None:
            raise RetentionError("interrupted_identity")
        evidence = _web_controller(record, proof)
    hashes = {key: _evidence(path, proof)["sha256"] for key, path in outputs.items()}
    if _collected_node_ids(outputs["stdout"]) != record["nodeIds"]:
        raise RetentionError("interrupted_selection")
    _junit_passed(outputs["junit"], outputs["stdout"], record["nodeIds"])
    if "scope" in evidence:
        suites = list(ElementTree.parse(outputs["junit"]).iter("testsuite"))
        if len(suites) != 1 or suites[0].attrib != evidence.pop("junit"):
            raise RetentionError("interrupted_junit_changed")
    return {
        **evidence,
        "controllerExitCode": 1,
        "outputHashes": hashes,
    }


def _verify_legacy_checkpoint(
    receipt: Path, record: dict, path: Path, *, allow_removed: bool = False
) -> None:
    """Recheck the frozen legacy inventory and independent evidence before destructive steps."""
    batch = record["batchId"]
    if batch == "risk-002" and allow_removed:
        try:
            (path / "owner.json").lstat()
        except FileNotFoundError:
            pass
        else:
            _owner(record, path)
    _assert_contents(path, record, allow_removed=allow_removed)
    proof = receipt.parent
    outputs = {
        key: proof / f"{batch}.{ext}"
        for key, ext in (("junit", "xml"), ("stdout", "stdout"), ("stderr", "stderr"))
    }
    frozen = record["legacyFailure"]
    controller = frozen["controller"] if "scope" in frozen or "commands" in frozen else None
    checked = _legacy_proof(
        record,
        proof,
        outputs,
        Path(controller["path"]) if controller else None,
        controller["sha256"] if controller else None,
    )
    if checked != frozen or _load(receipt) != record:
        raise RetentionError("interrupted_evidence_changed")
    _require_absent_result(proof / f"{batch}.result.json")


def retire_interrupted(
    receipt: Path,
    *,
    parent: Path,
    task_id: str,
    candidate: str,
    batch_id: str,
    controller_log: Path | None = None,
    controller_sha256: str | None = None,
) -> dict:
    """Retire only legacy batches with an independently logged controller failure."""
    if not callable(globals().get("recover_interrupted")):
        raise RetentionError("managed_recovery_unavailable")
    receipt, parent = receipt.absolute(), parent.absolute()
    cancelled = batch_id == "risk-002"
    proof = Path.cwd() / "logs" / task_id / ("exact" if batch_id == "exact0" else candidate)
    if cancelled:
        proof = Path.cwd() / "logs/risk/accept"
    if (
        not TASK_ID.fullmatch(task_id)
        or not SHA.fullmatch(candidate)
        or not re.fullmatch(
            r"(?:risk-002|exact0|web-[0-9]{3,6}-[0-9]{1,20}|research-weknora-(?:0|[1-9][0-9]{0,5})-[0-9]{19})",
            batch_id,
        )
        or receipt != proof / f"{batch_id}-lease.json"
        or receipt.resolve(strict=True) != receipt
        or parent.resolve(strict=True) != parent
        or receipt.is_relative_to(parent)
    ):
        raise RetentionError("interrupted_identity")
    with _task_lock(parent, task_id):
        record = _load(receipt)
        root = Path(record["root"])
        info = parent.stat()
        if (
            record["taskId"] != task_id
            or record["candidate"] != candidate
            or record["batchId"] != batch_id
            or record["parent"] != str(parent)
            or root.parent != parent
            or record["uid"] != os.getuid()
            or (record["parentDevice"], record["parentInode"]) != (info.st_dev, info.st_ino)
            or any(
                k in record
                for k in (
                    "keepFailedReason",
                    "waitedWorker",
                    "resultWriteError",
                    "sourceDrifted",
                    "junitCounts",
                )
            )
        ):
            raise RetentionError("interrupted_identity")
        outputs = {
            key: proof / f"{batch_id}.{ext}"
            for key, ext in (("junit", "xml"), ("stdout", "stdout"), ("stderr", "stderr"))
        }
        result = proof / f"{batch_id}.result.json"
        _require_absent_result(result)
        if record["status"] == "active":
            _owner(record, root)
            if any(
                k in record
                for k in (
                    "outcome",
                    "actualExitCode",
                    "batchResult",
                    "failure",
                    "failureReason",
                    "quarantine",
                    "evidence",
                    "legacyFailure",
                    "contents",
                    "outputHashes",
                    "junitMissing",
                )
            ):
                raise RetentionError("interrupted_state")
        _require_stopped(root, batch_id, tuple(outputs.values()))
        evidence = _legacy_proof(record, proof, outputs, controller_log, controller_sha256)
        reason = "controller_cancelled" if cancelled else "interrupted_missing_result"
        failure = {
            "outcome": "failed",
            "actualExitCode": None,
            "failureReason": reason,
            "junitMissing": cancelled,
            "outputHashes": evidence["outputHashes"],
            "legacyFailure": evidence,
        }
        if (
            cancelled
            and record["status"] != "active"
            and set(record["contents"]["entries"]) != {".", "owner.json"}
        ):
            raise RetentionError("cancel_owner_only")
        if record["status"] == "active":
            if (not cancelled and _usage_bytes(root) <= MAX_ACTIVE_ROOT_BYTES) or _load(
                receipt
            ) != record:
                raise RetentionError("interruption_unproven")
            _owner(record, root)
            _require_absent_result(result)
            record_before_scan = record.copy()
            if cancelled and set(root.iterdir()) != {root / "owner.json"}:
                raise RetentionError("cancel_owner_only")
            record["contents"] = _scan(root, record["device"])
            if (
                "scope" in evidence
                and record["contents"]["logicalBytes"] != evidence["observedLogicalFileBytes"]
            ):
                raise RetentionError("root_contents_changed")
            if cancelled and set(record["contents"]["entries"]) != {".", "owner.json"}:
                raise RetentionError("cancel_owner_only")
            if cancelled:
                _require_stopped(
                    root,
                    batch_id,
                    (*outputs.values(), receipt, result, *(proof / name for name in _CANCEL_FILES)),
                )
                if (
                    evidence
                    != _legacy_proof(
                        record_before_scan, proof, outputs, controller_log, controller_sha256
                    )
                    or _load(receipt) != record_before_scan
                ):
                    raise RetentionError("interrupted_evidence_changed")
            record.update(failure)
            _phase(receipt, record, "failed")
        elif (
            record["status"]
            not in {"failed", "sealed", "intent", "quarantined", "delete_intent", "retired"}
            or any(
                key not in record or record[key] != expected for key, expected in failure.items()
            )
            or not isinstance(record.get("contents"), dict)
            or not isinstance(record["contents"].get("entries"), dict)
            or record.get("batchResult") is not None
            or (
                record["status"] != "failed"
                and record.get("failure")
                != {"reason": reason, "exitCode": None, "junitPresent": not cancelled}
            )
        ):
            raise RetentionError("interrupted_state")
        if record["status"] == "retired":
            if root.exists() or root.is_symlink():
                raise RetentionError("root_reappeared")
            return record

        def busy(path: Path) -> bool:
            _require_absent_result(result)
            if cancelled:
                _require_stopped(
                    root,
                    batch_id,
                    (*outputs.values(), receipt, result, *(proof / name for name in _CANCEL_FILES)),
                )
            return _has_open_files(path, *outputs.values())

        return _retire_root_under_lock(
            receipt,
            outputs["junit"],
            outputs["stdout"],
            outputs["stderr"],
            result,
            interrupted=record,
            open_files=busy,
        )


def _make_writable(root: Path, device: int) -> int:
    repaired = 0

    def onerror(error: OSError) -> None:
        raise error

    try:
        for folder, dirs, _files in os.walk(root, topdown=True, followlinks=False, onerror=onerror):
            for path in [Path(folder), *(Path(folder) / name for name in dirs)]:
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode):
                    continue
                if (
                    not stat.S_ISDIR(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_dev != device
                ):
                    raise RetentionError("nested_identity")
                mode = stat.S_IMODE(info.st_mode)
                if not mode & stat.S_IWUSR:
                    os.chmod(path, mode | stat.S_IWUSR, follow_symlinks=False)
                    repaired += 1
    except OSError as error:
        raise RetentionError("permission_repair_failed") from error
    return repaired


def create_root(
    parent: Path,
    receipt: Path,
    *,
    task_id: str,
    candidate: str,
    batch_id: str,
    node_ids: list[str],
    _exact_checkout: bool = False,
) -> Path:
    parent, receipt = Path(parent).absolute(), Path(receipt).absolute()
    if not TASK_ID.fullmatch(task_id) or not SHA.fullmatch(candidate):
        raise RetentionError("task_or_candidate_invalid")
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", batch_id)
        or not isinstance(node_ids, list)
        or not 1 <= len(node_ids) <= MAX_BATCH_CASES
        or any(
            not isinstance(node, str) or not node.startswith("tests/") or "::" not in node
            for node in node_ids
        )
        or len(node_ids) != len(set(node_ids))
    ):
        raise RetentionError("batch_identity_invalid")
    if _exact_checkout:
        _checkout_identity(candidate, mode="exact")
    if receipt.exists() or receipt.is_symlink():
        raise RetentionError("receipt_already_exists")
    parent.mkdir(parents=True, exist_ok=True)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    if (
        parent.resolve() != parent
        or receipt.parent.resolve() != receipt.parent
        or receipt.is_relative_to(parent)
    ):
        raise RetentionError("parent_alias")
    with _task_lock(parent, task_id):
        if _free(parent) < FREE_FLOOR_BYTES:
            raise RetentionError("disk_floor")
        if (
            receipt.exists()
            or receipt.is_symlink()
            or any(
                path.exists() or path.is_symlink() for path in parent.glob(f"rwb-test-{task_id}-*")
            )
        ):
            raise RetentionError("task_root_active")
        root = Path(tempfile.mkdtemp(prefix=f"rwb-test-{task_id}-", dir=parent))
        info = root.lstat()
        record = {
            "schemaVersion": 1,
            "taskId": task_id,
            "candidate": candidate,
            "root": str(root),
            "parent": str(parent),
            "parentDevice": parent.stat().st_dev,
            "parentInode": parent.stat().st_ino,
            "uid": os.getuid(),
            "device": info.st_dev,
            "inode": info.st_ino,
            "nonce": uuid.uuid4().hex,
            "batchId": batch_id,
            "nodeIds": list(node_ids),
            "exactCheckout": _exact_checkout,
            "history": [],
        }
        marker = {
            key: record[key]
            for key in (
                "taskId",
                "candidate",
                "root",
                "uid",
                "device",
                "inode",
                "nonce",
                "batchId",
                "nodeIds",
                "exactCheckout",
            )
        }
        try:
            descriptor = os.open(
                root / "owner.json",
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(marker, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            _phase(receipt, record, "active")
        except (OSError, ValueError, TypeError):
            shutil.rmtree(root)
            raise
    return root


def admit_batch(receipt: Path) -> dict:
    receipt = Path(receipt).absolute()
    record = _load(receipt)
    parent = Path(record["parent"])
    with _task_lock(parent, record["taskId"]):
        if record["status"] != "active":
            raise RetentionError("root_not_active")
        root = Path(record["root"])
        _owner(record, root)
        size = _scan(root, record["device"])["logicalBytes"]
        if size > MAX_ACTIVE_ROOT_BYTES:
            raise RetentionError("active_root_budget")
        free = _free(parent)
        if free < FREE_FLOOR_BYTES:
            raise RetentionError("disk_floor")
        return {"status": "admitted", "logicalBytes": size, "freeBytes": free}


def _usage_bytes(root: Path) -> int:
    root = Path(os.path.abspath(root))
    before = root.lstat()
    if not stat.S_ISDIR(before.st_mode):
        raise RetentionError("usage_root_changed")
    seen = set()
    total = 0

    def onerror(error: OSError) -> None:
        # Passed tmp_path fixtures may disappear while the producer is running.
        # Only a missing descendant is safe to omit; the root and all other
        # scan failures remain unknown and must stop the managed test process.
        if (
            isinstance(error, FileNotFoundError)
            and error.errno == errno.ENOENT
            and error.filename is not None
        ):
            missing = Path(os.path.abspath(error.filename))
            if missing != root and missing.is_relative_to(root):
                return
        raise error

    for folder, _dirs, files in os.walk(root, followlinks=False, onerror=onerror):
        for name in files:
            try:
                info = (Path(folder) / name).lstat()
            except FileNotFoundError:
                continue
            identity = (info.st_dev, info.st_ino)
            if stat.S_ISREG(info.st_mode) and identity not in seen:
                seen.add(identity)
                total += info.st_size
                if total > MAX_ACTIVE_ROOT_BYTES:
                    break
        if total > MAX_ACTIVE_ROOT_BYTES:
            break
    after = root.lstat()
    if not stat.S_ISDIR(after.st_mode) or (before.st_dev, before.st_ino) != (
        after.st_dev,
        after.st_ino,
    ):
        raise RetentionError("usage_root_changed")
    return total


def _bounded_hash(path: Path, *, missing: str | None = None) -> str | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return missing
    except OSError:
        return None
    try:
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_EVIDENCE_BYTES:
            return None
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as stream:
            while chunk := stream.read(65536):
                total += len(chunk)
                if total > MAX_EVIDENCE_BYTES:
                    return None
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _capacity_reason(root: Path, files: dict[str, Path]) -> str | None:
    try:
        if _free(root.parent) < FREE_FLOOR_BYTES:
            return "disk_floor_during_test"
        if _usage_bytes(root) > MAX_ACTIVE_ROOT_BYTES:
            return "active_root_budget_during_test"
        output_bytes = 0
        for name in ("junit", "stdout", "stderr"):
            path = files[name]
            if path.is_symlink():
                return "capacity_probe_failed"
            if path.exists():
                size = path.lstat().st_size
                if size > MAX_EVIDENCE_BYTES:
                    return "batch_output_budget_during_test"
                output_bytes += size
        if output_bytes > MAX_EVIDENCE_BYTES:
            return "batch_output_budget_during_test"
    except (OSError, RetentionError):
        return "capacity_probe_failed"
    return None


def _checkout_git(*args: str) -> str:
    try:
        completed = subprocess.run(
            [
                "/usr/bin/git",
                "--no-optional-locks",
                "-c",
                "gc.auto=0",
                "-c",
                "maintenance.auto=false",
                *args,
            ],
            cwd=Path.cwd(),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RetentionError("checkout_identity_unknown") from error
    if completed.returncode != 0:
        raise RetentionError("checkout_identity_unknown")
    return completed.stdout.strip()


def _checkout_identity(candidate: str, *, mode: str = "exact") -> Path:
    if mode not in {"exact", "wip"}:
        raise RetentionError("checkout_mode_invalid")

    root = Path(_checkout_git("rev-parse", "--show-toplevel"))
    if root.resolve() != root or _checkout_git("rev-parse", "HEAD") != candidate:
        raise RetentionError("candidate_head_mismatch")
    if mode == "exact" and _checkout_git("status", "--porcelain=v1", "--untracked-files=all"):
        raise RetentionError("candidate_worktree_dirty")
    return root


def _terminate_owned(process: subprocess.Popen) -> int:
    for signal_number, timeout in ((signal.SIGTERM, 20), (signal.SIGKILL, 10)):
        try:
            os.killpg(process.pid, signal_number)
        except ProcessLookupError:
            pass
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            continue
    raise RetentionError("pytest_process_unstoppable")


def pytest_collection_finish(session):
    """Enforce the managed batch size after pytest expands selectors."""
    import pytest

    if len(session.items) > MAX_BATCH_CASES:
        pytest.exit(f"Managed batch collected more than {MAX_BATCH_CASES} tests", returncode=4)
    nodes = json.dumps([item.nodeid for item in session.items])
    print(f"\n{COLLECTION_PREFIX.decode('ascii')}{nodes}", flush=True)


def _run_pytest(args: list[str]) -> int:
    # Preserve the checkout import path provided by `python -m pytest`.
    sys.path.insert(0, str(Path.cwd()))
    import pytest

    return pytest.main(args, plugins=[sys.modules[__name__]])


def run_batch(
    parent: Path,
    receipt: Path,
    *,
    task_id: str,
    candidate: str,
    batch_id: str,
    node_ids: list[str],
    python: Path,
    mode: str = "exact",
    keep_failed: str | None = None,
) -> dict:
    if keep_failed is not None and not keep_failed.strip():
        raise RetentionError("keep_failed_reason_required")
    receipt = Path(receipt).absolute()
    checkout = _checkout_identity(candidate, mode=mode)
    proof = receipt.parent
    files = {
        "junit": proof / f"{batch_id}.xml",
        "stdout": proof / f"{batch_id}.stdout",
        "stderr": proof / f"{batch_id}.stderr",
        "result": proof / f"{batch_id}.result.json",
    }
    if any(path.exists() or path.is_symlink() for path in files.values()):
        raise RetentionError("batch_evidence_already_exists")
    root = create_root(
        parent,
        receipt,
        task_id=task_id,
        candidate=candidate,
        batch_id=batch_id,
        node_ids=node_ids,
        _exact_checkout=mode == "exact",
    )
    initial = _load(receipt)
    _owner(initial, root)
    command = [
        str(python),
        str(Path(__file__).resolve()),
        "--pytest-worker",
        "-p",
        "no:cacheprovider",
        "--confcutdir=tests/research_web",
        "-q",
        "--tb=short",
        f"--basetemp={root / 'active'}",
        f"--junitxml={files['junit']}",
        *node_ids,
    ]
    with files["stdout"].open("wb") as stdout, files["stderr"].open("wb") as stderr:
        process = subprocess.Popen(
            command,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
            cwd=checkout,
        )
        deadline = time.monotonic() + 900
        stop_reason = None
        try:
            while True:
                try:
                    exit_code = process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    stop_reason = (
                        "pytest_timeout"
                        if time.monotonic() >= deadline
                        else _capacity_reason(root, files)
                    )
                    if stop_reason is None:
                        continue
                    exit_code = _terminate_owned(process)
                break
            if stop_reason is None:
                stop_reason = _capacity_reason(root, files)
        finally:
            if process.poll() is None:
                _terminate_owned(process)
    if stop_reason is None and exit_code == 0:
        try:
            if _collected_node_ids(files["stdout"]) is None:
                stop_reason = "pytest_collection_missing"
        except (OSError, ValueError, RetentionError):
            stop_reason = "pytest_collection_invalid"
    if stop_reason is None and exit_code == 0 and mode == "exact":
        try:
            _checkout_identity(candidate, mode="exact")
        except RetentionError:
            stop_reason = "source_changed_during_test"
    owner = _load(receipt)
    junit_digest = _bounded_hash(files["junit"], missing="absent")
    result = {
        "schemaVersion": 1,
        "taskId": task_id,
        "candidate": candidate,
        "rootNonce": owner["nonce"],
        "batchId": batch_id,
        "nodeIds": node_ids,
        "exitCode": exit_code,
        "junitSha256": None if junit_digest == "absent" else junit_digest,
        "stdoutSha256": _bounded_hash(files["stdout"]),
        "stderrSha256": _bounded_hash(files["stderr"]),
    }
    with _task_lock(root.parent, task_id):
        if owner != initial or _load(receipt) != initial or initial["root"] != str(root):
            raise RetentionError("runner_identity_changed")
        _owner(owner, root)
        # A zero exit does not override a capacity stop. Commit the failure before
        # a result can become visible, even if its directory fsync later fails.
        reason = stop_reason or ("pytest_failed" if exit_code != 0 else None)
        if reason is not None:
            owner.update(outcome="failed", failureReason=reason, actualExitCode=exit_code)
            if stop_reason == "source_changed_during_test":
                owner["sourceDrifted"] = True
            if keep_failed:
                owner["keepFailedReason"] = keep_failed.strip()
            _phase(receipt, owner, "retained" if keep_failed else "failed")
        try:
            _save(files["result"], result)
        except OSError as error:
            # Only the launcher can attest to wait(). Never reconstruct a result.
            owner.update(
                junitMissing=junit_digest == "absent",
                outcome="failed",
                actualExitCode=exit_code,
                failureReason=reason or "result_write_failed",
                resultWriteError=error.errno,
                waitedWorker={
                    "pid": process.pid,
                    "nonce": owner["nonce"],
                    "receipt": str(receipt),
                    "at": _now(),
                },
                outputHashes={
                    name: result[name + "Sha256"] for name in ("junit", "stdout", "stderr")
                },
            )
            if keep_failed:
                owner["keepFailedReason"] = keep_failed.strip()
            # A directory fsync can fail after replace. Preserve that result for retire.
            _phase(receipt, owner, "retained" if keep_failed else "failed")
            raise RetentionError("result_write_failed") from error
    if reason is not None:
        if not keep_failed:
            retire_root(receipt, files["junit"], files["stdout"], files["stderr"], files["result"])
        raise RetentionError(reason)
    return retire_root(
        receipt,
        files["junit"],
        files["stdout"],
        files["stderr"],
        files["result"],
    )


def _require_missing_junit(evidence: dict) -> None:
    missing_path = evidence.get("path")
    if not isinstance(missing_path, str) or not missing_path:
        raise RetentionError("interrupted_evidence_changed")
    try:
        Path(missing_path).lstat()
    except FileNotFoundError:
        return
    raise RetentionError("interrupted_evidence_changed")


def _retire_root_under_lock(
    receipt: Path,
    junit: Path | None,
    stdout: Path,
    stderr: Path,
    result: Path,
    *,
    open_files=None,
    interrupted: dict | None = None,
) -> dict:
    receipt = Path(receipt).absolute()
    record = _load(receipt)
    if interrupted is not None and record != interrupted:
        raise RetentionError("runner_identity_changed")
    if not shutil.rmtree.avoids_symlink_attacks:
        raise RetentionError("safe_rmtree_unavailable")
    root = Path(record["root"])
    parent = Path(record["parent"])
    quarantine_path = Path(record["quarantine"]) if record.get("quarantine") else None
    if receipt.is_relative_to(root) or any(
        Path(path).absolute().is_relative_to(root)
        or (quarantine_path is not None and Path(path).absolute().is_relative_to(quarantine_path))
        for path in (junit, stdout, stderr, result)
        if path is not None
    ):
        raise RetentionError("evidence_inside_root")
    if (
        parent.resolve() != parent
        or (parent.stat().st_dev, parent.stat().st_ino)
        != (record["parentDevice"], record["parentInode"])
        or root.parent != parent
    ):
        raise RetentionError("parent_identity")
    if record["status"] not in {
        "active",
        "failed",
        "retained",
        "source_changed",
        "sealed",
        "intent",
        "quarantined",
        "delete_intent",
    }:
        raise RetentionError("receipt_status")
    proof_root = receipt.parent
    if interrupted is None:
        result_identity = _evidence(result, proof_root, failed=True)
        actual = json.loads(Path(result_identity["path"]).read_text())
    else:
        actual = {"exitCode": record["actualExitCode"]}
    failed = (
        actual.get("exitCode") != 0
        or record.get("outcome") == "failed"
        or record.get("sourceDrifted") is True
    )
    if record.get("exactCheckout") is True and not failed:
        _checkout_identity(record["candidate"], mode="exact")
    files = {}
    for name, filename in (("junit", junit), ("stdout", stdout), ("stderr", stderr)):
        if failed and (
            filename is None or not Path(filename).exists() and not Path(filename).is_symlink()
        ):
            files[name] = {
                "path": str(filename) if filename is not None else None,
                "sha256": None,
                "bytes": 0,
            }
        elif filename is None:
            raise RetentionError("junit_required")
        else:
            files[name] = _evidence(Path(filename), proof_root, failed=failed)
    if interrupted is None:
        batch = _batch_result(result, proof_root, record, files, failed=failed)
    else:
        for name, evidence in files.items():
            if name == "junit" and record.get("junitMissing") is True:
                _require_missing_junit(evidence)
                continue
            if evidence["sha256"] is None or (
                name == "junit" and record.get("junitMissing") is not False
            ):
                raise RetentionError("interrupted_evidence_changed")
        if record["outputHashes"] != {k: v["sha256"] for k, v in files.items()}:
            raise RetentionError("interrupted_evidence_changed")
        batch = None
    counts = None
    if not failed:
        if junit is None:
            raise RetentionError("junit_required")
        counts = _junit_passed(junit.absolute(), stdout.absolute(), record["nodeIds"])
    if record["status"] in {"active", "failed", "retained", "source_changed"}:
        _owner(record, root)
        record["evidence"] = files
        record["batchResult"] = batch
        record["outcome"] = "failed" if failed else "passed"
        if failed:
            record["failure"] = {
                "exitCode": actual["exitCode"],
                "reason": record.get("failureReason", "execution_nonzero"),
                "junitPresent": junit is not None and Path(junit).exists(),
            }
        else:
            record["junitCounts"] = counts
        _phase(receipt, record, "sealed")
    elif (
        record.get("evidence") != files
        or record.get("batchResult") != batch
        or (not failed and record.get("junitCounts") != counts)
    ):
        raise RetentionError("sealed_evidence_changed")

    legacy = "legacyFailure" in record
    cancelled = legacy and record["batchId"] == "risk-002"
    checker = open_files or _has_open_files
    if record["status"] == "sealed":
        _owner(record, root)
        if checker(root):
            raise RetentionError("root_in_use")
        if legacy:
            _verify_legacy_checkpoint(receipt, record, root)
        elif not failed:
            record["contents"] = _scan(root, record["device"])
        quarantine = Path(tempfile.mkdtemp(prefix=".rwb-test-retire-", dir=parent))
        record["quarantine"] = str(quarantine)
        record["quarantineDevice"] = quarantine.stat().st_dev
        record["quarantineInode"] = quarantine.stat().st_ino
        record["freeBefore"] = _free(parent)
        _phase(receipt, record, "intent")

    quarantine = Path(record["quarantine"])
    if (
        quarantine.parent != parent
        or not quarantine.name.startswith(".rwb-test-retire-")
        or (quarantine.lstat().st_dev, quarantine.lstat().st_ino)
        != (record["quarantineDevice"], record["quarantineInode"])
    ):
        raise RetentionError("quarantine_identity")
    target = quarantine / root.name
    if cancelled and (root.is_symlink() or target.is_symlink()):
        raise RetentionError("quarantine_transition")
    if record["status"] == "intent":
        if root.exists() and not target.exists():
            _owner(record, root)
            if checker(root):
                raise RetentionError("root_in_use")
            if legacy:
                _verify_legacy_checkpoint(receipt, record, root)
            elif not failed:
                _assert_contents(root, record, allow_removed=False)
            parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            quarantine_fd = os.open(quarantine, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.rename(root.name, root.name, src_dir_fd=parent_fd, dst_dir_fd=quarantine_fd)
                os.fsync(parent_fd)
                os.fsync(quarantine_fd)
            finally:
                os.close(quarantine_fd)
                os.close(parent_fd)
        elif root.exists() or not target.exists():
            raise RetentionError("quarantine_transition")
        _owner(record, target)
        if not failed:
            _assert_contents(target, record, allow_removed=False)
        _phase(receipt, record, "quarantined")

    if root.exists() or (cancelled and root.is_symlink()):
        raise RetentionError("root_reappeared")
    if target.exists():
        if record["status"] == "delete_intent":
            remaining_root = target.lstat()
            if (
                not stat.S_ISDIR(remaining_root.st_mode)
                or remaining_root.st_uid != os.getuid()
                or (remaining_root.st_dev, remaining_root.st_ino)
                != (record["device"], record["inode"])
            ):
                raise RetentionError("quarantine_identity")
        else:
            _owner(record, target)
        if checker(target):
            raise RetentionError("root_in_use")
        resuming_delete = record["status"] == "delete_intent"
        if legacy:
            _verify_legacy_checkpoint(receipt, record, target, allow_removed=resuming_delete)
        elif not failed:
            _assert_contents(target, record, allow_removed=resuming_delete)
        record["permissionRepairs"] = _make_writable(target, record["device"])
        _phase(receipt, record, "delete_intent")
        quarantine_fd = os.open(quarantine, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            current = os.stat(root.name, dir_fd=quarantine_fd, follow_symlinks=False)
            if (current.st_dev, current.st_ino) != (record["device"], record["inode"]):
                raise RetentionError("quarantine_identity")
            if legacy:
                if checker(target):
                    raise RetentionError("root_in_use")
                _verify_legacy_checkpoint(receipt, record, target, allow_removed=resuming_delete)
            elif not failed:
                _assert_contents(target, record, allow_removed=True)
            if cancelled:
                if root.exists() or root.is_symlink():
                    raise RetentionError("root_reappeared")
                # Never recursively remove files that appeared after the final inventory.
                fd = os.open(
                    root.name, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=quarantine_fd
                )
                try:
                    info = os.fstat(fd)
                    if (info.st_dev, info.st_ino) != (record["device"], record["inode"]):
                        raise RetentionError("quarantine_identity")
                    names = os.listdir(fd)
                    if names == ["owner.json"]:
                        _owner(record, target)
                        marker = os.stat("owner.json", dir_fd=fd, follow_symlinks=False)
                        entry = record["contents"]["entries"]["owner.json"]
                        if (marker.st_dev, marker.st_ino, marker.st_nlink) != (
                            entry["device"],
                            entry["inode"],
                            1,
                        ):
                            raise RetentionError("root_identity")
                        os.unlink("owner.json", dir_fd=fd)
                    elif names or not resuming_delete:
                        raise RetentionError("cancel_owner_only")
                finally:
                    os.close(fd)
                os.rmdir(root.name, dir_fd=quarantine_fd)
            else:
                shutil.rmtree(root.name, dir_fd=quarantine_fd)
            os.fsync(quarantine_fd)
        finally:
            os.close(quarantine_fd)
    elif cancelled or record["status"] != "delete_intent":
        raise RetentionError("quarantine_missing")
    if cancelled and (root.exists() or root.is_symlink()):
        raise RetentionError("root_reappeared")
    quarantine.rmdir()
    record["freeAfter"] = _free(parent)
    record["physicalReclaimedBytes"] = record["freeAfter"] - record["freeBefore"]
    _phase(receipt, record, "retired")
    return record


def retire_root(
    receipt: Path,
    junit: Path | None,
    stdout: Path,
    stderr: Path,
    result: Path,
    *,
    open_files=None,
) -> dict:
    receipt = Path(receipt).absolute()
    record = _load(receipt)
    with _task_lock(Path(record["parent"]), record["taskId"]):
        return _retire_root_under_lock(
            receipt, junit, stdout, stderr, result, open_files=open_files
        )


def recover_interrupted(
    receipt: Path, *, parent: Path, task_id: str, candidate: str, batch_id: str
) -> dict:
    receipt, parent = receipt.absolute(), parent.absolute()
    if (
        not TASK_ID.fullmatch(task_id)
        or not SHA.fullmatch(candidate)
        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", batch_id)
        or parent.resolve(strict=True) != parent
        or receipt.resolve(strict=True) != receipt
        or receipt.is_relative_to(parent)
    ):
        raise RetentionError("recovery_identity")
    with _task_lock(parent, task_id):
        record = _load(receipt)
        worker = record.get("waitedWorker")
        if (
            record["taskId"] != task_id
            or record["candidate"] != candidate
            or record["batchId"] != batch_id
            or record["parent"] != str(parent)
            or record["uid"] != os.getuid()
            or record["status"]
            not in {"failed", "sealed", "intent", "quarantined", "delete_intent"}
            or record.get("keepFailedReason")
            or record.get("outcome") != "failed"
            or record.get("batchResult") is not None
            or "resultWriteError" not in record
            or type(record.get("actualExitCode")) is not int
            or not isinstance(worker, dict)
            or worker.get("nonce") != record["nonce"]
            or worker.get("receipt") != str(receipt)
            or type(worker.get("pid")) is not int
            or not 1 < worker["pid"] < 2**31
        ):
            raise RetentionError("interruption_unproven")
        try:
            os.killpg(worker["pid"], 0)
        except ProcessLookupError:
            pass
        else:
            raise RetentionError("worker_group_active")
        proof = receipt.parent
        result = proof / f"{batch_id}.result.json"
        try:
            result.lstat()
        except FileNotFoundError:
            pass
        else:
            raise RetentionError("native_result_present")
        return _retire_root_under_lock(
            receipt,
            proof / f"{batch_id}.xml",
            proof / f"{batch_id}.stdout",
            proof / f"{batch_id}.stderr",
            result,
            interrupted=record,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    interrupted = sub.add_parser("retire-interrupted")
    interrupted.add_argument("--controller-log", type=Path)
    interrupted.add_argument("--controller-sha256")
    interrupted.add_argument("--parent", type=Path, required=True)
    interrupted.add_argument("--receipt", type=Path, required=True)
    interrupted.add_argument("--task-id", required=True)
    interrupted.add_argument("--candidate", required=True)
    interrupted.add_argument("--batch-id", required=True)
    create = sub.add_parser("create")
    create.add_argument("--parent", type=Path, required=True)
    create.add_argument("--receipt", type=Path, required=True)
    create.add_argument("--task-id", required=True)
    create.add_argument("--candidate", required=True)
    create.add_argument("--batch-id", required=True)
    create.add_argument("--node-id", action="append", required=True)
    run = sub.add_parser("run")
    run.add_argument("--parent", type=Path, required=True)
    run.add_argument("--receipt", type=Path, required=True)
    run.add_argument("--task-id", required=True)
    run.add_argument("--candidate", required=True)
    run.add_argument("--batch-id", required=True)
    run.add_argument("--node-id", action="append", required=True)
    run.add_argument("--python", type=Path, default=Path(sys.executable))
    run.add_argument("--mode", choices=("exact", "wip"), default="exact")
    run.add_argument(
        "--keep-failed", metavar="REASON", help="Keep a failed root for this reproduction purpose."
    )
    admit = sub.add_parser("admit")
    admit.add_argument("--receipt", type=Path, required=True)
    retire = sub.add_parser("retire")
    retire.add_argument("--receipt", type=Path, required=True)
    retire.add_argument("--junit", type=Path)
    retire.add_argument("--stdout", type=Path, required=True)
    retire.add_argument("--stderr", type=Path, required=True)
    retire.add_argument("--result", type=Path, required=True)
    recover = sub.add_parser("recover-interrupted")
    recover.add_argument("--parent", type=Path, required=True)
    recover.add_argument("--receipt", type=Path, required=True)
    recover.add_argument("--task-id", required=True)
    recover.add_argument("--candidate", required=True)
    recover.add_argument("--batch-id", required=True)
    args = parser.parse_args()
    try:
        if args.action == "recover-interrupted":
            record = recover_interrupted(
                args.receipt,
                parent=args.parent,
                task_id=args.task_id,
                candidate=args.candidate,
                batch_id=args.batch_id,
            )
            print(
                json.dumps(
                    {
                        "status": record["status"],
                        "outcome": "failed",
                        "testExitCode": record["actualExitCode"],
                        "resultPresent": False,
                    }
                )
            )
            return 1
        if args.action == "create":
            root = create_root(
                args.parent,
                args.receipt,
                task_id=args.task_id,
                candidate=args.candidate,
                batch_id=args.batch_id,
                node_ids=args.node_id,
            )
            print(json.dumps({"status": "active", "root": str(root)}))
        elif args.action == "retire-interrupted":
            record = retire_interrupted(
                args.receipt,
                controller_log=args.controller_log,
                controller_sha256=args.controller_sha256,
                parent=args.parent,
                task_id=args.task_id,
                candidate=args.candidate,
                batch_id=args.batch_id,
            )
            print(
                json.dumps(
                    {
                        "status": record["status"],
                        "outcome": "failed",
                        "testExitCode": None,
                        "controllerExitCode": record["legacyFailure"]["controllerExitCode"],
                        "physicalReclaimedBytes": record["physicalReclaimedBytes"],
                    }
                )
            )
            return 1
        elif args.action == "admit":
            print(json.dumps(admit_batch(args.receipt)))
        elif args.action == "run":
            record = run_batch(
                args.parent,
                args.receipt,
                task_id=args.task_id,
                candidate=args.candidate,
                batch_id=args.batch_id,
                node_ids=args.node_id,
                python=args.python,
                mode=args.mode,
                keep_failed=args.keep_failed,
            )
            print(
                json.dumps(
                    {
                        "status": record["status"],
                        "outcome": record.get("outcome", "passed"),
                        "physicalReclaimedBytes": record["physicalReclaimedBytes"],
                    }
                )
            )
        else:
            record = retire_root(args.receipt, args.junit, args.stdout, args.stderr, args.result)
            print(
                json.dumps(
                    {
                        "status": record["status"],
                        "outcome": record.get("outcome", "passed"),
                        "testExitCode": record.get("failure", {}).get("exitCode", 0),
                        "physicalReclaimedBytes": record["physicalReclaimedBytes"],
                    }
                )
            )
        return 1 if args.action in {"run", "retire"} and record.get("outcome") == "failed" else 0
    except (RetentionError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        code = str(error) if isinstance(error, RetentionError) else "retention_io_error"
        log.error("test_temp_retention status=blocked code=%s", code)
        print(json.dumps({"status": "blocked", "code": code}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pytest-worker"]:
        raise SystemExit(_run_pytest(sys.argv[2:]))
    raise SystemExit(main())
