"""Successful test fixtures retire early without weakening evidence or ownership checks."""

import errno
import hashlib
import io
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from scripts import test_artifact_retention as retention
from scripts.test_artifact_retention import (
    RetentionError,
    admit_batch,
)
from scripts.test_artifact_retention import create_root as product_create_root
from scripts.test_artifact_retention import retire_root as product_retire_root

CANDIDATE = "a" * 40


@pytest.mark.parametrize("evidence", [{}, {"path": None}, {"path": 0}, {"path": ""}])
def test_interrupted_missing_junit_requires_a_path(evidence):
    with pytest.raises(RetentionError, match="interrupted_evidence_changed"):
        retention._require_missing_junit(evidence)


def test_usage_probe_accepts_disappeared_child_but_counts_remaining_files(tmp_path, monkeypatch):
    root = tmp_path / "scan"
    root.mkdir()
    (root / "kept").write_bytes(b"still-counted")

    def walk(path, *, followlinks, onerror):
        assert path == root and followlinks is False
        onerror(FileNotFoundError(errno.ENOENT, "disappeared", str(root / "gone")))
        yield str(root), [], ["kept"]

    monkeypatch.setattr(retention.os, "walk", walk)
    assert retention._usage_bytes(root) == len(b"still-counted")


@pytest.mark.parametrize("kind", ["root-missing", "permission", "io", "outside"])
def test_usage_probe_keeps_unknown_walk_errors_closed(tmp_path, monkeypatch, kind):
    root = tmp_path / "scan"
    root.mkdir()
    error = {
        "root-missing": FileNotFoundError(errno.ENOENT, "missing", str(root)),
        "permission": PermissionError(errno.EACCES, "denied", str(root / "child")),
        "io": OSError(errno.EIO, "io", str(root / "child")),
        "outside": FileNotFoundError(errno.ENOENT, "missing", str(tmp_path / "outside")),
    }[kind]

    def walk(path, *, followlinks, onerror):
        onerror(error)
        yield str(path), [], []

    monkeypatch.setattr(retention.os, "walk", walk)
    with pytest.raises(OSError):
        retention._usage_bytes(root)


def test_usage_probe_rejects_root_replacement_during_scan(tmp_path, monkeypatch):
    root = tmp_path / "scan"
    root.mkdir()

    def walk(path, *, followlinks, onerror):
        root.rename(tmp_path / "previous")
        root.mkdir()
        yield str(path), [], []

    monkeypatch.setattr(retention.os, "walk", walk)
    with pytest.raises(RetentionError, match="usage_root_changed"):
        retention._usage_bytes(root)


def create_root(parent, receipt, *, task_id, candidate):
    return product_create_root(
        parent,
        receipt,
        task_id=task_id,
        candidate=candidate,
        batch_id="batch-01",
        node_ids=["tests/test_fixture.py::test_safe"],
    )


def evidence(folder: Path, *, failed: bool = False) -> tuple[Path, Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    junit = folder / "batch.xml"
    junit.write_text(
        f'<testsuites><testsuite tests="1" failures="{int(failed)}" errors="0">'
        '<testcase classname="tests.test_fixture" name="test_safe"/></testsuite></testsuites>',
        encoding="utf-8",
    )
    stdout = folder / "stdout.log"
    stdout.write_text("1 passed\n", encoding="utf-8")
    stderr = folder / "stderr.log"
    stderr.write_text("", encoding="utf-8")
    return junit, stdout, stderr


def retire_root(receipt, junit, stdout, stderr, *, open_files, exit_code=0):
    owner = json.loads(receipt.read_text())
    result = receipt.parent / "batch-result.json"
    result.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "taskId": owner["taskId"],
                "candidate": owner["candidate"],
                "rootNonce": owner["nonce"],
                "batchId": "batch-01",
                "nodeIds": owner["nodeIds"],
                "exitCode": exit_code,
                "junitSha256": hashlib.sha256(junit.read_bytes()).hexdigest(),
                "stdoutSha256": hashlib.sha256(stdout.read_bytes()).hexdigest(),
                "stderrSha256": hashlib.sha256(stderr.read_bytes()).hexdigest(),
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return product_retire_root(receipt, junit, stdout, stderr, result, open_files=open_files)


def test_passed_root_with_internal_hardlinks_and_read_only_directory_retires(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    nested = root / "active" / "fixture"
    nested.mkdir(parents=True)
    (nested / "original.txt").write_text("proof", encoding="utf-8")
    os.link(nested / "original.txt", nested / "second-view.txt")
    nested.chmod(0o555)
    files = evidence(receipt.parent)

    result = retire_root(receipt, *files, open_files=lambda _path: False)

    assert result["status"] == "retired"
    assert result["permissionRepairs"] >= 1
    assert not root.exists()
    assert all(path.exists() for path in files)
    assert json.loads(receipt.read_text())["status"] == "retired"


def test_external_hardlink_keeps_root_and_sealed_evidence(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    outside = tmp_path / "outside.txt"
    outside.write_text("shared", encoding="utf-8")
    os.link(outside, root / "shared.txt")
    files = evidence(receipt.parent)

    with pytest.raises(RetentionError, match="external_hardlink"):
        retire_root(receipt, *files, open_files=lambda _path: False)

    assert root.exists()
    assert outside.read_text() == "shared"
    assert json.loads(receipt.read_text())["status"] == "sealed"


@pytest.mark.parametrize(
    ("second_case", "suite_tests", "summary", "error"),
    [
        ("test_safe[b]", 3, "2 passed, 1 subtests passed in 0.02s", None),
        ("test_safe[b]", 2, "2 passed in 0.02s", None),
        ("test_safe[b]", 4, "2 passed, 1 skipped, 1 subtests passed in 0.02s", None),
        ("test_safe[b]", 4, "2 passed, 1 subtests passed in 0.02s", "junit_not_passed"),
        ("test_safe[b]", 3, "1 passed, 1 subtests passed in 0.02s", "junit_not_passed"),
        ("test_other[b]", 3, "2 passed, 1 subtests passed in 0.02s", "junit_not_passed"),
        ("test_safe[a]", 3, "2 passed, 1 subtests passed in 0.02s", "junit_not_passed"),
    ],
)
def test_parameterized_junit_reconciles_subtest_totals(
    tmp_path, second_case, suite_tests, summary, error
):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    junit, stdout, stderr = evidence(receipt.parent)
    skipped = int(" skipped" in summary)
    skip_detail = '<skipped type="pytest.skip"/>' if skipped else ""
    junit.write_text(
        f'<testsuites><testsuite tests="{suite_tests}" failures="0" errors="0" skipped="{skipped}">'
        f'<testcase classname="tests.test_fixture" name="test_safe[a]">{skip_detail}</testcase>'
        f'<testcase classname="tests.test_fixture" name="{second_case}"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    collection = ""
    if skipped:
        nodes = ["tests/test_fixture.py::test_safe[a]", "tests/test_fixture.py::test_safe[b]"]
        collection = retention.COLLECTION_PREFIX.decode("ascii") + json.dumps(nodes) + "\n"
    stdout.write_text(f"{collection}.. [100%]\n{summary}\n", encoding="utf-8")

    if error:
        with pytest.raises(RetentionError, match=error):
            retire_root(receipt, junit, stdout, stderr, open_files=lambda _path: False)
        assert root.exists()
    else:
        result = retire_root(receipt, junit, stdout, stderr, open_files=lambda _path: False)
        assert result["status"] == "retired"
        assert json.loads(receipt.read_text())["junitCounts"]["tests"] == suite_tests
        assert not root.exists()


def test_same_number_of_junit_cases_cannot_hide_a_missing_selection(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = product_create_root(
        tmp_path / "test-temp",
        receipt,
        task_id="retention-test",
        candidate=CANDIDATE,
        batch_id="batch-01",
        node_ids=["tests/test_fixture.py::test_safe", "tests/test_fixture.py::test_other"],
    )
    junit, stdout, stderr = evidence(receipt.parent)
    junit.write_text(
        '<testsuites><testsuite tests="2" failures="0" errors="0">'
        '<testcase classname="tests.test_fixture" name="test_safe[a]"/>'
        '<testcase classname="tests.test_fixture" name="test_safe[b]"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    with pytest.raises(RetentionError, match="junit_not_passed"):
        retire_root(receipt, junit, stdout, stderr, open_files=lambda _path: False)
    assert root.exists()


def test_ordinary_pass_totals_cannot_hide_a_missing_junit_case(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    junit, stdout, stderr = evidence(receipt.parent)
    junit.write_text(
        '<testsuites><testsuite tests="2" failures="0" errors="0" skipped="0">'
        '<testcase classname="tests.test_fixture" name="test_safe[a]"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    stdout.write_text(".. [100%]\n2 passed in 0.02s\n", encoding="utf-8")

    with pytest.raises(RetentionError, match="junit_not_passed"):
        retire_root(receipt, junit, stdout, stderr, open_files=lambda _path: False)
    assert root.exists()


def test_recorded_collection_catches_missing_case_even_with_subtest_skips(tmp_path):
    junit, stdout, _ = evidence(tmp_path)
    junit.write_text(
        '<testsuites><testsuite tests="4" failures="0" errors="0" skipped="1">'
        '<testcase classname="tests.test_fixture" name="test_safe[a]"><skipped/></testcase>'
        '<testcase classname="tests.test_fixture" name="test_safe[b]"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    nodes = [f"tests/test_fixture.py::test_safe[{value}]" for value in "abc"]
    stdout.write_bytes(
        retention.COLLECTION_PREFIX
        + json.dumps(nodes).encode()
        + b"\n2 passed, 1 skipped, 1 subtests passed in 0.02s\n"
    )

    with pytest.raises(RetentionError, match="junit_not_passed"):
        retention._junit_passed(junit, stdout, ["tests/test_fixture.py::test_safe"])


def test_class_selector_and_normalized_pytest_path_reconcile(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_fixture.py").write_text(
        "print('collecting fixture', end='')\n"
        "class TestSafe:\n    def test_one(self):\n        pass\n    def test_two(self):\n        pass\n",
        encoding="utf-8",
    )
    node_id = "tests/./test_fixture.py::TestSafe"
    junit = tmp_path / "class.xml"
    stdout = tmp_path / "class.stdout"
    with stdout.open("wb") as stream:
        subprocess.run(
            [
                sys.executable,
                retention.__file__,
                "--pytest-worker",
                "-q",
                "-s",
                f"--junitxml={junit}",
                node_id,
            ],
            cwd=tmp_path,
            stdout=stream,
            check=True,
        )
    assert retention._collected_node_ids(stdout) == [
        "tests/test_fixture.py::TestSafe::test_one",
        "tests/test_fixture.py::TestSafe::test_two",
    ]
    assert retention._junit_passed(junit, stdout, [node_id])["tests"] == 2


def test_managed_pytest_rejects_oversized_collection_before_running(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_fixture.py").write_text(
        "import pytest\n\n"
        '@pytest.mark.parametrize("value", range(21))\n'
        "def test_safe(value):\n"
        '    raise AssertionError("test was executed")\n',
        encoding="utf-8",
    )
    process = subprocess.run(
        [
            sys.executable,
            retention.__file__,
            "--pytest-worker",
            "-q",
            "tests/test_fixture.py::test_safe",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert process.returncode == 4
    assert "Managed batch collected more than 20 tests" in process.stdout + process.stderr
    assert "test was executed" not in process.stdout + process.stderr


def test_failed_junit_cannot_retire_root(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    files = evidence(receipt.parent, failed=True)

    with pytest.raises(RetentionError, match="junit_not_passed"):
        retire_root(receipt, *files, open_files=lambda _path: False)

    assert root.exists()
    assert json.loads(receipt.read_text())["status"] == "active"


def test_replaced_root_inode_is_rejected(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    root.rename(root.with_name("kept-original"))
    root.mkdir()
    files = evidence(receipt.parent)

    with pytest.raises(RetentionError, match="root_identity"):
        retire_root(receipt, *files, open_files=lambda _path: False)

    assert root.exists()
    assert root.with_name("kept-original").exists()


def test_symlinked_evidence_is_rejected(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    junit, stdout, stderr = evidence(receipt.parent)
    other = tmp_path / "outside.log"
    other.write_text("untrusted", encoding="utf-8")
    stdout.unlink()
    stdout.symlink_to(other)

    with pytest.raises(RetentionError, match="evidence_identity"):
        retire_root(receipt, junit, stdout, stderr, open_files=lambda _path: False)

    assert root.exists()


def test_evidence_inside_deleted_root_is_not_mistaken_for_external_proof(tmp_path):
    receipt = tmp_path / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    files = evidence(root / "active" / "proof")

    with pytest.raises(RetentionError, match="evidence_inside_root"):
        retire_root(receipt, *files, open_files=lambda _path: False)

    assert root.exists()
    assert all(path.exists() for path in files)


def test_junit_summary_cannot_hide_embedded_failure(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    junit, stdout, stderr = evidence(receipt.parent)
    junit.write_text(
        '<testsuites><testsuite tests="1" failures="0" errors="0">'
        '<testcase name="test_failed"><failure>real failure</failure></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    with pytest.raises(RetentionError, match="junit_not_passed"):
        retire_root(receipt, junit, stdout, stderr, open_files=lambda _path: False)

    assert root.exists()


def test_second_active_root_for_same_task_is_refused(tmp_path):
    parent = tmp_path / "test-temp"
    first = create_root(
        parent, tmp_path / "proof" / "first.json", task_id="retention-test", candidate=CANDIDATE
    )

    with pytest.raises(RetentionError, match="task_root_active"):
        create_root(
            parent,
            tmp_path / "proof" / "second.json",
            task_id="retention-test",
            candidate=CANDIDATE,
        )

    assert first.exists()


def test_create_refuses_insufficient_physical_space(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "_free", lambda _path: 3 * 1024**3 - 1)

    with pytest.raises(RetentionError, match="disk_floor"):
        create_root(
            tmp_path / "test-temp",
            tmp_path / "proof" / "lease.json",
            task_id="retention-test",
            candidate=CANDIDATE,
        )


def test_batch_admission_checks_size_and_current_free_space(tmp_path, monkeypatch):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    (root / "fixture.txt").write_text("data", encoding="utf-8")

    with monkeypatch.context() as patch:
        patch.setattr(retention, "MAX_ACTIVE_ROOT_BYTES", 1)
        with pytest.raises(RetentionError, match="active_root_budget"):
            admit_batch(receipt)

    with monkeypatch.context() as patch:
        patch.setattr(retention, "_free", lambda _path: 3 * 1024**3 - 1)
        with pytest.raises(RetentionError, match="disk_floor"):
            admit_batch(receipt)

    assert admit_batch(receipt)["status"] == "admitted"


def test_old_pass_junit_does_not_turn_nonzero_cleanup_into_a_pass(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    files = evidence(receipt.parent)

    record = retire_root(receipt, *files, open_files=lambda _path: False, exit_code=1)
    assert not root.exists()
    assert record["status"] == "retired"
    assert record["outcome"] == "failed"
    assert record["failure"]["exitCode"] == 1
    assert "junitCounts" not in record


def test_run_requires_real_clean_checkout_matching_candidate(tmp_path, monkeypatch):
    repository = tmp_path / "checkout"
    repository.mkdir()
    subprocess.run(["/usr/bin/git", "init", "-q", str(repository)], check=True)
    (repository / "source.txt").write_text("frozen", encoding="utf-8")
    subprocess.run(["/usr/bin/git", "-C", str(repository), "add", "source.txt"], check=True)
    subprocess.run(
        [
            "/usr/bin/git",
            "-C",
            str(repository),
            "-c",
            "user.name=RWB Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture",
        ],
        check=True,
    )
    head = subprocess.check_output(
        ["/usr/bin/git", "-C", str(repository), "rev-parse", "HEAD"], text=True
    ).strip()
    monkeypatch.chdir(repository)

    with pytest.raises(RetentionError, match="candidate_head_mismatch"):
        retention._checkout_identity("a" * 40)
    (repository / "untracked.txt").write_text("dirty", encoding="utf-8")
    with pytest.raises(RetentionError, match="candidate_worktree_dirty"):
        retention._checkout_identity(head)
    assert retention._checkout_identity(head, mode="wip") == repository
    (repository / "untracked.txt").unlink()
    assert retention._checkout_identity(head) == repository


def test_low_level_exact_flag_cannot_be_asserted_without_matching_checkout(tmp_path):
    parent = tmp_path / "test-temp"
    with pytest.raises(RetentionError, match="candidate_head_mismatch"):
        product_create_root(
            parent,
            tmp_path / "proof" / "lease.json",
            task_id="retention-test",
            candidate="a" * 40,
            batch_id="batch-01",
            node_ids=["tests/test_fixture.py::test_safe"],
            _exact_checkout=True,
        )
    assert not parent.exists() or not list(parent.glob("rwb-test-*"))


@pytest.fixture
def interrupted_batch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    proof = tmp_path / "logs" / "retention-test" / CANDIDATE
    receipt = proof / "web-060-12345-lease.json"
    nodes = [f"tests/test_fixture.py::test_safe_{i}" for i in range(20)]
    root = product_create_root(
        tmp_path / "temp",
        receipt,
        task_id="retention-test",
        candidate=CANDIDATE,
        batch_id="web-060-12345",
        node_ids=nodes,
    )
    monkeypatch.setattr(retention, "MAX_ACTIVE_ROOT_BYTES", 8192)
    (root / "oversize").write_bytes(b"x" * 8193)
    cases = "".join(
        f'<testcase classname="tests.test_fixture" name="test_safe_{i}"/>' for i in range(20)
    )
    (proof / "web-060-12345.xml").write_text(
        f'<testsuite tests="20" failures="0" errors="0">{cases}</testsuite>'
    )
    (proof / "web-060-12345.stdout").write_text(
        "rwb-managed-pytest-collection " + json.dumps(nodes) + "\n20 passed\n"
    )
    (proof / "web-060-12345.stderr").touch()
    (proof / "interrupted-060-summary.txt").write_text(
        f"Task retention-test candidate {CANDIDATE} batch web-060-12345 root {root}\n"
        "run exit 1 retention_io_error. Worker exit unknown. Original result absent. JUnit tests=20 failures=0 errors=0 skipped=0. stdout 20 passed. No failing node. Not accepted.\n"
        "admit blocked active_root_budget. Lease active.\n" + "\n".join(nodes) + "\n"
    )
    log = tmp_path / "logs" / "verification" / CANDIDATE / "business-python.log"
    log.parent.mkdir(parents=True)
    log.write_text(
        '60 web-060-12345 1 21.99  test_temp_retention status=blocked code=retention_io_error\n{"status": "blocked", "code": "retention_io_error"}\n'
    )
    monkeypatch.setattr(retention, "_has_open_files", lambda *_paths: False)
    monkeypatch.setattr(
        retention.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 1)
    )
    return (
        root,
        receipt,
        {
            "parent": root.parent,
            "task_id": "retention-test",
            "candidate": CANDIDATE,
            "batch_id": "web-060-12345",
        },
    )


@pytest.fixture
def research_interruption(tmp_path, monkeypatch):
    task = "rwb-research-batch-20261223"
    worktree = tmp_path / task
    worktree.mkdir()
    monkeypatch.chdir(worktree)
    monkeypatch.setattr(retention, "_checkout_identity", lambda *a, **kw: worktree)
    monkeypatch.setattr(retention, "_has_open_files", lambda *_: False)
    monkeypatch.setattr(
        retention.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 1)
    )
    monkeypatch.setattr(retention, "MAX_ACTIVE_ROOT_BYTES", 8192)
    proof = worktree / "logs" / task / CANDIDATE
    batch = "research-weknora-72-1798062385402912000"
    receipt = proof / f"{batch}-lease.json"
    scope = [f"tests/test_fixture.py::test_case_{i}" for i in range(141)]
    kwargs = {"task_id": task, "candidate": CANDIDATE, "batch_id": batch}
    root = product_create_root(
        tmp_path / "temp", receipt, **kwargs, node_ids=scope[72:90], _exact_checkout=True
    )
    (root / "oversize").write_bytes(b"x" * 8193)
    (proof / "research-web-weknora-formal-scope.nodes.json").write_text(json.dumps(scope))
    cases = "".join(
        f'<testcase classname="tests.test_fixture" name="test_case_{i}"/>' for i in range(72, 90)
    )
    (proof / f"{batch}.xml").write_text(
        f'<testsuites><testsuite tests="18" failures="0" errors="0" skipped="0">{cases}</testsuite></testsuites>'
    )
    (proof / f"{batch}.stdout").write_text(
        "rwb-managed-pytest-collection " + json.dumps(scope[72:90]) + "\n18 passed\n"
    )
    (proof / f"{batch}.stderr").touch()
    summary = {
        "task": task,
        "candidate": CANDIDATE,
        "batch": batch,
        "lease": receipt.relative_to(worktree).as_posix(),
        "root": str(root),
        "status": "active",
        "controllerExitCode": 1,
        "error": "retention_io_error",
        "pytestExitCode": None,
        "resultMissing": True,
        "observedLogicalFileBytes": retention._scan(root, root.lstat().st_dev)["logicalBytes"],
        "junit": {"tests": "18", "failures": "0", "errors": "0", "skipped": "0"},
    }
    (proof / "interrupted.json").write_text(json.dumps(summary))
    controller = tmp_path / ".system_generated/tasks/task-111.log"
    controller.parent.mkdir(parents=True)
    blocked = 'test_temp_retention status=blocked code=retention_io_error\n{"status": "blocked", "code": "retention_io_error"}\n'
    controller.write_bytes(
        (
            f'{batch} 1 14.55 27.12\r\r\nTraceback (most recent call last):\r\r\n  File "<stdin>", line 11, in <module>\r\r\nAssertionError: {(blocked, "")!r}\r\r\n'
        ).encode()
    )
    kwargs.update(
        parent=root.parent,
        controller_log=controller,
        controller_sha256=hashlib.sha256(controller.read_bytes()).hexdigest(),
    )
    return root, receipt, kwargs


def test_research_interrupted_does_not_infer_wait(research_interruption):
    root, receipt, kwargs = research_interruption
    record = retention.retire_interrupted(receipt, **kwargs)
    assert record["status"] == "retired" and record["outcome"] == "failed"
    assert record["failure"]["exitCode"] is None and record["batchResult"] is None
    assert record["legacyFailure"]["controller"]["sha256"] == kwargs["controller_sha256"]
    assert not root.exists() and not list(receipt.parent.glob("*.result.json"))


@pytest.mark.parametrize(
    "change",
    [
        "missing_wait",
        "zero_wait",
        "boolean_exit",
        "wrong_root",
        "wrong_lease",
        "wrong_bytes",
        "wrong_junit",
        "missing_hash",
        "wrong_hash",
        "other_batch",
        "repeat",
        "wrong_error",
        "selection",
        "result",
        "wrong_checkout",
        "phase_log",
        "phase_scope",
        "short_scope",
        "wrong_directory",
        "missing_log",
    ],
)
def test_research_interrupted_requires_original_proof(research_interruption, monkeypatch, change):
    root, receipt, kwargs = research_interruption
    proof = receipt.parent
    original = receipt.read_bytes()
    summary = proof / "interrupted.json"
    data = json.loads(summary.read_text())
    controller = kwargs["controller_log"]
    scope = proof / "research-web-weknora-formal-scope.nodes.json"
    if change == "missing_wait":
        del data["pytestExitCode"]
    elif change == "zero_wait":
        data["pytestExitCode"] = 0
    elif change == "boolean_exit":
        data["controllerExitCode"] = True
    elif change == "wrong_root":
        data["root"] += "-other"
    elif change == "wrong_lease":
        data["lease"] += "-other"
    elif change == "wrong_bytes":
        data["observedLogicalFileBytes"] += 1
    elif change == "wrong_junit":
        data["junit"]["tests"] = "19"
    elif change == "missing_hash":
        del kwargs["controller_sha256"]
    elif change == "wrong_hash":
        kwargs["controller_sha256"] = "0" * 64
    elif change in {"other_batch", "repeat", "wrong_error"}:
        raw = controller.read_bytes()
        if change == "other_batch":
            raw = raw.replace(b"weknora-72", b"weknora-54")
        elif change == "repeat":
            raw += raw
        else:
            raw = raw.replace(b"retention_io_error", b"other_error")
        controller.write_bytes(raw)
        kwargs["controller_sha256"] = hashlib.sha256(raw).hexdigest()
    elif change == "wrong_directory":
        monkeypatch.setattr(retention, "_checkout_identity", lambda *a, **kw: Path.cwd().parent)
    elif change == "missing_log":
        del kwargs["controller_log"]
    elif change == "short_scope":
        scope.write_text(json.dumps(json.loads(scope.read_text())[:90]))
    elif change == "selection":
        scope.write_text(json.dumps(json.loads(scope.read_text())[::-1]))
    elif change == "result":
        (proof / (data["batch"] + ".result.json.tmp")).touch()
    elif change == "wrong_checkout":

        def reject(*a, **kw):
            raise RetentionError("checkout_identity_unknown")

        monkeypatch.setattr(retention, "_checkout_identity", reject)
    else:
        phase = retention._phase

        def drift(path, record, status):
            phase(path, record, status)
            if status == "intent":
                with (controller if change == "phase_log" else scope).open("a") as stream:
                    stream.write(" ")

        monkeypatch.setattr(retention, "_phase", drift)
    summary.write_text(json.dumps(data))
    with pytest.raises(RetentionError):
        retention.retire_interrupted(receipt, **kwargs)
    assert (root / "owner.json").is_file()
    if not change.startswith("phase_"):
        assert receipt.read_bytes() == original


def test_interrupted_cli_never_certifies_worker(interrupted_batch, monkeypatch):
    root, receipt, kwargs = interrupted_batch
    junit, stdout, stderr, result = [
        receipt.parent / f"web-060-12345.{ext}"
        for ext in ("xml", "stdout", "stderr", "result.json")
    ]
    with pytest.raises(RetentionError, match="evidence_identity"):
        product_retire_root(receipt, junit, stdout, stderr, result)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "retention",
            "retire-interrupted",
            "--parent",
            str(root.parent),
            "--receipt",
            str(receipt),
            "--task-id",
            kwargs["task_id"],
            "--candidate",
            CANDIDATE,
            "--batch-id",
            kwargs["batch_id"],
        ],
    )
    output_stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", output_stream)
    assert retention.main() == 1
    output = json.loads(output_stream.getvalue())
    assert output["status"] == "retired" and output["outcome"] == "failed"
    assert output["testExitCode"] is None
    summary = json.loads(receipt.read_text())
    assert summary["failure"] == {
        "reason": "interrupted_missing_result",
        "exitCode": None,
        "junitPresent": True,
    }
    assert summary["batchResult"] is None and "junitCounts" not in summary
    assert not result.exists() and not root.exists()
    assert stdout.read_text().endswith("20 passed\n") and stderr.is_file()
    assert summary["actualExitCode"] is None and "waitedWorker" not in summary
    assert summary["legacyFailure"]["controllerExitCode"] == 1
    assert retention.retire_interrupted(receipt, **kwargs) == summary
    assert (
        summary["evidence"]["stdout"]["sha256"] == hashlib.sha256(stdout.read_bytes()).hexdigest()
    )


@pytest.mark.parametrize(
    "guard",
    [
        "summary",
        "controller",
        "size",
        "junit",
        "taskId",
        "candidate",
        "batchId",
        "nonce",
        "inode",
        "outcome",
        "result",
        "partial",
        "link",
        "missing",
        "busy",
        "process",
        "inventory",
        "lock",
    ],
)
def test_interrupted_preserves_unconfirmed_root(interrupted_batch, monkeypatch, guard):
    root, receipt, kwargs = interrupted_batch
    result = receipt.parent / "web-060-12345.result.json"
    if guard in {"taskId", "candidate", "batchId", "nonce", "inode", "outcome"}:
        record = json.loads(receipt.read_text())
        record[guard] = "other" if guard != "inode" else 123
        receipt.write_text(json.dumps(record))
    elif guard == "summary":
        (receipt.parent / "interrupted-060-summary.txt").write_text("worker failed")
    elif guard == "controller":
        (Path.cwd() / "logs" / "verification" / CANDIDATE / "business-python.log").write_text(
            "60 web-060-12345 0 21.99  passed"
        )
    elif guard == "size":
        (root / "oversize").unlink()
    elif guard == "junit":
        (receipt.parent / "web-060-12345.xml").unlink()
    elif guard == "result":
        result.write_text('{"exitCode":0}')
    elif guard == "partial":
        result.with_suffix(".json.pending.tmp").touch()
    elif guard == "link":
        result.symlink_to(root / "missing")
    elif guard == "missing":
        (receipt.parent / "web-060-12345.stdout").unlink()
    elif guard == "busy":
        monkeypatch.setattr(
            retention,
            "_has_open_files",
            lambda *paths: receipt.parent / "web-060-12345.stderr" in paths,
        )
    elif guard in {"process", "inventory"}:
        monkeypatch.setattr(
            retention.subprocess,
            "run",
            lambda *a, **kw: subprocess.CompletedProcess(a, 0 if guard == "process" else 2),
        )
    before = receipt.read_bytes()
    if guard == "lock":
        with (
            retention._task_lock(root.parent, kwargs["task_id"]),
            pytest.raises(RetentionError, match="task_lock_busy_or_invalid"),
        ):
            retention.retire_interrupted(receipt, **kwargs)
    else:
        with pytest.raises(RetentionError):
            retention.retire_interrupted(receipt, **kwargs)
    assert (root / "owner.json").is_file() and receipt.read_bytes() == before


@pytest.mark.parametrize("stage", ["intent", "quarantined", "delete_intent"])
def test_interrupted_evidence_changed_during_phase(interrupted_batch, monkeypatch, stage):
    root, receipt, kwargs = interrupted_batch
    phase = retention._phase
    frozen = {}

    def drift(path, record, status):
        phase(path, record, status)
        if status == stage:
            frozen.update(json.loads(receipt.read_text())["legacyFailure"])
            evidence = {
                "intent": receipt.parent / "web-060-12345.stderr",
                "quarantined": Path("logs/verification") / CANDIDATE / "business-python.log",
                "delete_intent": receipt.parent / "interrupted-060-summary.txt",
            }[stage]
            with evidence.open("a") as stream:
                stream.write("\n" if stage == "delete_intent" else "changed\n")

    monkeypatch.setattr(retention, "_phase", drift)
    with pytest.raises(RetentionError, match="interrupted_evidence_changed|interruption_unproven"):
        retention.retire_interrupted(receipt, **kwargs)
    record = json.loads(receipt.read_text())
    assert record["status"] == stage and record["legacyFailure"] == frozen
    target = root if stage == "intent" else Path(record["quarantine"]) / root.name
    assert (target / "owner.json").is_file()


@pytest.mark.parametrize("stage", ["quarantined", "delete_intent"])
@pytest.mark.parametrize("change", ["added", "replaced", "removed"])
def test_interrupted_resume_checks_inventory(interrupted_batch, monkeypatch, stage, change):
    root, receipt, kwargs = interrupted_batch
    phase = retention._phase

    def pause(path, record, status):
        phase(path, record, status)
        if status == stage:
            raise InterruptedError("phase paused")

    with monkeypatch.context() as patch:
        patch.setattr(retention, "_phase", pause)
        with pytest.raises(InterruptedError, match="phase paused"):
            retention.retire_interrupted(receipt, **kwargs)
    frozen = json.loads(receipt.read_text())
    target = Path(frozen["quarantine"]) / root.name
    item = target / "oversize"
    if change == "added":
        item = target / "foreign.txt"
        item.write_text("retain")
    elif change == "replaced":
        replacement = target / "new"
        replacement.write_bytes(item.read_bytes())
        replacement.replace(item)
    else:
        item.unlink()
        if stage == "delete_intent":
            assert retention.retire_interrupted(receipt, **kwargs)["status"] == "retired"
            assert not target.exists()
            return
    before = item.read_bytes() if item.exists() else None
    with pytest.raises(RetentionError, match="root_contents_changed"):
        retention.retire_interrupted(receipt, **kwargs)
    assert json.loads(receipt.read_text()) == frozen and (target / "owner.json").is_file()
    if before is not None:
        assert item.read_bytes() == before


@pytest.mark.parametrize("stage", ["sealed", "quarantined"])
def test_interrupted_resume_verifies_original_outputs(interrupted_batch, monkeypatch, stage):
    root, receipt, kwargs = interrupted_batch
    with monkeypatch.context() as patch:
        patch.setattr(
            retention,
            "_has_open_files",
            lambda path, *other: json.loads(receipt.read_text())["status"] == stage,
        )
        with pytest.raises(RetentionError, match="root_in_use"):
            retention.retire_interrupted(receipt, **kwargs)
    frozen = json.loads(receipt.read_text())
    assert frozen["status"] == stage and frozen["failure"]["exitCode"] is None
    target = root if stage == "sealed" else Path(frozen["quarantine"]) / root.name
    stderr = receipt.parent / "web-060-12345.stderr"
    stderr.write_text("changed")
    with pytest.raises(RetentionError, match="interrupted_state"):
        retention.retire_interrupted(receipt, **kwargs)
    assert target.is_dir()
    stderr.write_text("")
    resumed = retention.retire_interrupted(receipt, **kwargs)
    assert resumed["status"] == "retired" and resumed["outcome"] == "failed"
    assert not target.exists()


@pytest.mark.parametrize("role", ["run", "--pytest-worker"])
def test_interrupted_live_legacy_command(tmp_path, monkeypatch, role):
    monkeypatch.setattr(retention, "_has_open_files", lambda *_paths: False)
    batch_id = f"web-060-{os.getpid()}"
    script = tmp_path / "test_artifact_retention.py"
    script.write_text('print("ready", flush=True)\ninput()\n')
    args = (
        ["--task-id", "retention-test", "--batch-id", batch_id]
        if role == "run"
        else ["-p", "no:cacheprovider", f"--basetemp={tmp_path / 'active'}"]
    )
    with subprocess.Popen(
        [sys.executable, str(script), role, *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            assert process.stdout.readline() == "ready\n"
            with pytest.raises(RetentionError, match="interrupted_execution_unconfirmed"):
                retention._require_stopped(tmp_path, batch_id, ())
        finally:
            process.communicate("done\n", timeout=10)
    assert process.returncode == 0
    retention._require_stopped(tmp_path, batch_id, ())


def test_interrupted_missing_quarantine_cannot_certify_retirement(interrupted_batch, monkeypatch):
    root, receipt, kwargs = interrupted_batch
    phase = retention._phase

    def stop_before_final_write(path, record, status):
        if status == "retired":
            raise OSError("final write failed")
        phase(path, record, status)

    with monkeypatch.context() as patch:
        patch.setattr(retention, "_phase", stop_before_final_write)
        with pytest.raises(OSError, match="final write failed"):
            retention.retire_interrupted(receipt, **kwargs)
    frozen = json.loads(receipt.read_text())
    assert frozen["status"] == "delete_intent" and frozen["outcome"] == "failed"
    assert not root.exists() and not Path(frozen["quarantine"]).exists()
    with pytest.raises(FileNotFoundError):
        retention.retire_interrupted(receipt, **kwargs)
    assert json.loads(receipt.read_text()) == frozen


def test_open_test_root_remains_available_for_diagnosis(tmp_path):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    files = evidence(receipt.parent)

    with pytest.raises(RetentionError, match="root_in_use"):
        retire_root(receipt, *files, open_files=lambda _path: True)

    assert root.exists()
    assert json.loads(receipt.read_text())["status"] == "sealed"


def test_interrupted_delete_can_resume_without_replacing_evidence(tmp_path, monkeypatch):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    (root / "fixture.txt").write_text("reproducible", encoding="utf-8")
    files = evidence(receipt.parent)
    actual_rmtree = retention.shutil.rmtree

    def interrupted_rmtree(path, *args, **kwargs):
        if kwargs.get("dir_fd") is not None:
            frozen = json.loads(receipt.read_text())
            (Path(frozen["quarantine"]) / root.name / "owner.json").unlink()
            raise PermissionError("simulated interrupted deletion")
        return actual_rmtree(path, *args, **kwargs)

    interrupted_rmtree.avoids_symlink_attacks = actual_rmtree.avoids_symlink_attacks
    with monkeypatch.context() as patch:
        patch.setattr(retention.shutil, "rmtree", interrupted_rmtree)
        with pytest.raises(PermissionError, match="simulated interrupted deletion"):
            retire_root(receipt, *files, open_files=lambda _path: False)

    interrupted = json.loads(receipt.read_text())
    assert interrupted["status"] == "delete_intent"
    assert not root.exists()
    quarantined = Path(interrupted["quarantine"]) / root.name
    assert quarantined.exists()
    (quarantined / "unregistered.txt").write_text("must not be deleted", encoding="utf-8")

    with pytest.raises(RetentionError, match="root_contents_changed"):
        retire_root(receipt, *files, open_files=lambda _path: False)

    assert (quarantined / "unregistered.txt").read_text() == "must not be deleted"
    (quarantined / "unregistered.txt").unlink()

    completed = retire_root(receipt, *files, open_files=lambda _path: False)
    assert completed["status"] == "retired"
    assert not Path(interrupted["quarantine"]).exists()
    assert all(path.exists() for path in files)


def test_file_added_after_quarantine_rename_blocks_delete(tmp_path, monkeypatch):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    files = evidence(receipt.parent)
    actual_rename = retention.os.rename

    def injected_rename(source, destination, **kwargs):
        actual_rename(source, destination, **kwargs)
        if kwargs.get("dst_dir_fd") is not None:
            record = json.loads(receipt.read_text())
            target = Path(record["quarantine"]) / root.name
            (target / "new-after-rename.txt").write_text("unsealed", encoding="utf-8")

    with monkeypatch.context() as patch:
        patch.setattr(retention.os, "rename", injected_rename)
        with pytest.raises(RetentionError, match="root_contents_changed"):
            retire_root(receipt, *files, open_files=lambda _path: False)

    record = json.loads(receipt.read_text())
    assert record["status"] == "intent"
    assert (Path(record["quarantine"]) / root.name / "new-after-rename.txt").exists()


def test_concurrent_retirement_cannot_split_one_root_across_quarantines(tmp_path, monkeypatch):
    receipt = tmp_path / "proof" / "lease.json"
    root = create_root(
        tmp_path / "test-temp", receipt, task_id="retention-test", candidate=CANDIDATE
    )
    files = evidence(receipt.parent)
    with pytest.raises(RetentionError, match="root_in_use"):
        retire_root(receipt, *files, open_files=lambda _path: True)
    result = receipt.parent / "batch-result.json"
    entered = threading.Event()
    release = threading.Event()
    actual_scan = retention._scan
    outcomes = []

    def held_scan(path, device):
        if path == root:
            entered.set()
            assert release.wait(timeout=5)
        return actual_scan(path, device)

    def first_retirement():
        try:
            outcomes.append(
                product_retire_root(receipt, *files, result, open_files=lambda _path: False)[
                    "status"
                ]
            )
        except (OSError, RetentionError) as error:
            outcomes.append(type(error).__name__ + ":" + str(error))

    with monkeypatch.context() as patch:
        patch.setattr(retention, "_scan", held_scan)
        thread = threading.Thread(target=first_retirement)
        thread.start()
        assert entered.wait(timeout=5)
        with pytest.raises(RetentionError, match="task_lock_busy_or_invalid"):
            product_retire_root(receipt, *files, result, open_files=lambda _path: False)
        release.set()
        thread.join(timeout=5)

    assert not thread.is_alive()
    assert outcomes == ["retired"]
    assert not root.exists()
    assert json.loads(receipt.read_text())["status"] == "retired"


@pytest.mark.parametrize(
    ("usage", "reason"),
    [
        ("oversize", "active_root_budget_during_test"),
        ("unreadable", "capacity_probe_failed"),
        ("output", "batch_output_budget_during_test"),
    ],
)
def test_running_batch_stops_on_capacity_growth_and_cleans_failed_root(
    tmp_path, monkeypatch, usage, reason
):
    class FakeProcess:
        pid = 4242

        def __init__(self):
            self.calls = 0
            self.returncode = None

        def wait(self, timeout):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired("pytest", timeout)
            self.returncode = -15
            return self.returncode

        def poll(self):
            return self.returncode

    process = FakeProcess()
    signalled = []
    monkeypatch.setattr(retention, "_checkout_identity", lambda _candidate, **_kwargs: Path.cwd())

    def popen(_command, **kwargs):
        if usage == "output":
            kwargs["stdout"].write(b"xx")
            kwargs["stdout"].flush()
        return process

    monkeypatch.setattr(retention.subprocess, "Popen", popen)
    monkeypatch.setattr(retention, "_has_open_files", lambda _root: False)

    def usage_probe(_root):
        if usage == "unreadable":
            raise PermissionError("simulated unreadable fixture")
        if usage == "output":
            return 0
        return retention.MAX_ACTIVE_ROOT_BYTES + 1

    monkeypatch.setattr(retention, "_usage_bytes", usage_probe)
    if usage == "output":
        monkeypatch.setattr(retention, "MAX_EVIDENCE_BYTES", 1)
    monkeypatch.setattr(retention.os, "killpg", lambda pid, sig: signalled.append((pid, sig)))
    receipt = tmp_path / "proof" / "lease.json"

    with pytest.raises(RetentionError, match=reason):
        retention.run_batch(
            tmp_path / "test-temp",
            receipt,
            task_id="retention-test",
            candidate=CANDIDATE,
            batch_id="batch-01",
            node_ids=["tests/test_fixture.py::test_safe"],
            python=Path("/usr/bin/python3"),
        )

    record = json.loads(receipt.read_text())
    assert record["status"] == "retired"
    assert record["outcome"] == "failed"
    assert record["failure"]["exitCode"] == -15
    assert record["failure"]["junitPresent"] is False
    assert "contents" not in record
    assert not Path(record["root"]).exists()
    result = json.loads((receipt.parent / "batch-01.result.json").read_text())
    assert result["exitCode"] == -15
    if usage == "output":
        assert result["stdoutSha256"] is None
    assert signalled == [(4242, retention.signal.SIGTERM)]


def test_exact_source_drift_cleans_temp_root_without_certifying_the_test(tmp_path, monkeypatch):
    class CompletedProcess:
        pid = 4343

        def wait(self, timeout):
            return 0

        def poll(self):
            return 0

    checks = 0

    def checkout(_candidate, *, mode):
        nonlocal checks
        assert mode == "exact"
        checks += 1
        if checks == 3:
            raise RetentionError("candidate_worktree_dirty")
        return Path.cwd()

    def popen(command, **kwargs):
        junit = next(value.split("=", 1)[1] for value in command if value.startswith("--junitxml="))
        Path(junit).write_text(
            '<testsuites><testsuite tests="1" failures="0" errors="0">'
            '<testcase name="test_safe"/></testsuite></testsuites>'
        )
        kwargs["stdout"].write(
            retention.COLLECTION_PREFIX + b'["tests/test_fixture.py::test_safe"]\n1 passed\n'
        )
        return CompletedProcess()

    monkeypatch.setattr(retention, "_checkout_identity", checkout)
    monkeypatch.setattr(retention.subprocess, "Popen", popen)
    monkeypatch.setattr(retention, "_has_open_files", lambda _root: False)
    receipt = tmp_path / "proof" / "lease.json"

    with pytest.raises(RetentionError, match="source_changed_during_test"):
        retention.run_batch(
            tmp_path / "test-temp",
            receipt,
            task_id="retention-test",
            candidate=CANDIDATE,
            batch_id="batch-01",
            node_ids=["tests/test_fixture.py::test_safe"],
            python=Path("/usr/bin/python3"),
        )

    record = json.loads(receipt.read_text())
    assert checks == 3
    assert record["status"] == "retired"
    assert record["outcome"] == "failed"
    assert record["sourceDrifted"] is True
    assert record["failure"]["reason"] == "source_changed_during_test"
    assert record["failure"]["exitCode"] == 0
    assert not Path(record["root"]).exists()
    assert json.loads((receipt.parent / "batch-01.result.json").read_text())["exitCode"] == 0


@pytest.mark.parametrize("keep_failed", [None, "Reproduce the intermittent parser failure"])
def test_failed_run_cleans_by_default_or_keeps_for_an_explicit_reason(
    tmp_path, monkeypatch, keep_failed
):
    class FailedProcess:
        pid = 4545

        def wait(self, timeout):
            return 1

        def poll(self):
            return 1

    monkeypatch.setattr(retention, "_checkout_identity", lambda *_args, **_kwargs: Path.cwd())
    monkeypatch.setattr(retention.subprocess, "Popen", lambda *_args, **_kwargs: FailedProcess())
    monkeypatch.setattr(retention, "_has_open_files", lambda _root: False)
    receipt = tmp_path / "proof/owner.json"
    with pytest.raises(RetentionError, match="pytest_failed"):
        retention.run_batch(
            tmp_path / "temp",
            receipt,
            task_id="retention-test",
            candidate=CANDIDATE,
            batch_id="batch-01",
            node_ids=["tests/test_fixture.py::test_safe"],
            python=Path("/usr/bin/python3"),
            keep_failed=keep_failed,
        )
    owner = json.loads(receipt.read_text())
    assert owner["outcome"] == "failed"
    assert owner["actualExitCode"] == 1
    assert "contents" not in owner
    assert Path(owner["root"]).exists() is bool(keep_failed)
    assert owner["status"] == ("retained" if keep_failed else "retired")
    if keep_failed:
        assert owner["keepFailedReason"] == keep_failed
    else:
        assert owner["failure"]["junitPresent"] is False


@pytest.mark.parametrize("guard", ["busy", "identity"])
def test_failed_cleanup_does_not_delete_an_occupied_or_replaced_root(tmp_path, guard):
    receipt = tmp_path / "proof/owner.json"
    root = create_root(tmp_path / "temp", receipt, task_id="retention-test", candidate=CANDIDATE)
    files = evidence(receipt.parent, failed=True)
    if guard == "identity":
        root.rename(root.with_name(root.name + "-original"))
        root.mkdir()
    with pytest.raises(RetentionError, match="root_in_use" if guard == "busy" else "root_identity"):
        retire_root(receipt, *files, open_files=lambda _root: guard == "busy", exit_code=1)
    assert root.exists()
    assert json.loads(receipt.read_text())["status"] != "retired"


@pytest.fixture
def backrefs_interruption(tmp_path, monkeypatch):
    task = "rwb-knowledge-backrefs-20261223"
    tree = tmp_path / task
    tree.mkdir()
    monkeypatch.chdir(tree)
    monkeypatch.setattr(retention, "_checkout_identity", lambda *a, **kw: tree)
    monkeypatch.setattr(retention, "_has_open_files", lambda *_: False)
    monkeypatch.setattr(retention, "MAX_ACTIVE_ROOT_BYTES", 8192)
    gitdir = tmp_path / ".git/worktrees" / task
    gitdir.mkdir(parents=True)
    (gitdir / "gitdir").write_text(str(tree / ".git") + "\n")
    refs = {
        ("rev-parse", "HEAD"): "b" * 40,
        ("branch", "--show-current"): f"codex/{task}-knowledge-backrefs",
        ("rev-parse", "--absolute-git-dir"): str(gitdir),
        ("rev-parse", "--path-format=absolute", "--git-common-dir"): str(tmp_path / ".git"),
        ("merge-base", "--is-ancestor", CANDIDATE, "b" * 40): "",
    }

    def probe(cmd, **kw):
        if cmd[0] == "/usr/bin/pgrep":
            return subprocess.CompletedProcess(cmd, 1)
        assert cmd[0] == "/usr/bin/git"
        args = tuple(cmd[cmd.index("maintenance.auto=false") + 1 :])
        return subprocess.CompletedProcess(cmd, int(args not in refs), stdout=refs.get(args, ""))

    monkeypatch.setattr(retention.subprocess, "run", probe)
    proof = tree / "logs" / task / "exact"
    receipt = proof / "exact0-lease.json"
    nodes = [f"tests/test_fixture.py::test_case_{i}" for i in range(20)]
    kwargs = {"task_id": task, "candidate": CANDIDATE, "batch_id": "exact0"}
    root = product_create_root(
        tmp_path / "temp", receipt, **kwargs, node_ids=nodes, _exact_checkout=True
    )
    (root / "large").write_bytes(b"x" * 8193)
    cases = "".join(
        f'<testcase classname="tests.test_fixture" name="test_case_{i}"/>' for i in range(20)
    )
    (proof / "exact0.xml").write_text(
        f'<testsuites><testsuite tests="20" failures="0" errors="0" skipped="0">{cases}</testsuite></testsuites>'
    )
    (proof / "exact0.stdout").write_text(
        "rwb-managed-pytest-collection " + json.dumps(nodes) + "\n20 passed\n"
    )
    (proof / "exact0.stderr").touch()
    argv = [
        sys.executable,
        "scripts/test_artifact_retention.py",
        "run",
        "--parent",
        str(root.parent),
        "--receipt",
        str(receipt.relative_to(tree)),
        "--task-id",
        task,
        "--candidate",
        CANDIDATE,
        "--batch-id",
        "exact0",
    ]
    for node in nodes:
        argv.extend(["--node-id", node])
    (proof / "commands.json").write_text(json.dumps([[1, argv]]))
    controller = tmp_path / ".system_generated/tasks/task-1413.log"
    controller.parent.mkdir(parents=True)
    controller.write_text(
        'test_temp_retention status=blocked code=retention_io_error\r\r\n{"status": "blocked", "code": "retention_io_error"}\r\r\nTraceback (most recent call last):\r\r\n  File "/scratch/module.py", line 16, in <module>\r\r\n'
        + f"subprocess.CalledProcessError: Command '{argv!r}' returned non-zero exit status 1.\r\r\n"
    )
    kwargs.update(
        parent=root.parent,
        controller_log=controller,
        controller_sha256=hashlib.sha256(controller.read_bytes()).hexdigest(),
    )
    return root, receipt, kwargs, refs


def test_backrefs_controller_failure_is_not_worker_wait(backrefs_interruption):
    root, receipt, kwargs, _ = backrefs_interruption
    result = retention.retire_interrupted(receipt, **kwargs)
    assert result["status"] == "retired" and result["outcome"] == "failed"
    assert result["legacyFailure"]["controllerExitCode"] == 1
    assert result["legacyFailure"]["checkoutHead"] == "b" * 40
    assert result["failure"]["exitCode"] is None and result["actualExitCode"] is None
    assert not root.exists() and not (receipt.parent / "exact0.result.json").exists()


@pytest.mark.parametrize(
    "change",
    [
        "branch",
        "registration",
        "ancestry",
        "tree",
        "digest",
        "exit",
        "bool",
        "argv",
        "node",
        "other_error",
        "other_command",
        "busy",
        "result",
        "lease",
        "phase_commands",
        "phase_head",
    ],
)
def test_backrefs_rejects_unproven_interruption(backrefs_interruption, monkeypatch, change):
    root, receipt, kwargs, refs = backrefs_interruption
    commands = receipt.parent / "commands.json"
    data = json.loads(commands.read_text())
    controller = kwargs["controller_log"]
    if change == "branch":
        refs[("branch", "--show-current")] = "master"
    elif change == "registration":
        (Path(refs[("rev-parse", "--absolute-git-dir")]) / "gitdir").write_text("/another/.git")
    elif change == "ancestry":
        del refs[("merge-base", "--is-ancestor", CANDIDATE, "b" * 40)]
    elif change == "tree":
        monkeypatch.setattr(retention, "_checkout_identity", lambda *a, **kw: root)
    elif change == "digest":
        kwargs["controller_sha256"] = "f" * 64
    elif change in ("exit", "bool", "argv", "node"):
        if change in ("exit", "bool"):
            data[0][0] = 0 if change == "exit" else True
        else:
            data[0][1][-1 if change == "node" else 10] = "invalid"
        commands.write_text(json.dumps(data))
    elif change in ("other_error", "other_command"):
        controller.write_text(
            controller.read_text().replace(
                "retention_io_error" if change == "other_error" else "exact0", "other"
            )
        )
        kwargs["controller_sha256"] = hashlib.sha256(controller.read_bytes()).hexdigest()
    elif change == "busy":
        monkeypatch.setattr(retention, "_has_open_files", lambda *_: True)
    elif change == "result":
        (receipt.parent / "exact0.result.json.tmp").touch()
    elif change == "lease":
        receipt.write_text(json.dumps(dict(json.loads(receipt.read_text()), nonce="x")))
    else:
        phase = retention._phase

        def drift(path, record, status):
            phase(path, record, status)
            if status == "intent":
                if change == "phase_commands":
                    commands.write_text("[]")
                else:
                    refs[("rev-parse", "HEAD")] = "d" * 40

        monkeypatch.setattr(retention, "_phase", drift)
    with pytest.raises(RetentionError):
        retention.retire_interrupted(receipt, **kwargs)
    assert root.exists() and json.loads(receipt.read_text())["status"] != "retired"


@pytest.fixture
def cancelled_batch(tmp_path, monkeypatch):
    import shlex

    task = "risk-merge-1224"
    sha = "9116e734a77d001cd2501ad40dfb5f291e9fa5ee"
    cwd = tmp_path / task
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    proof = cwd / "logs/risk/accept"
    receipt = proof / "risk-002-lease.json"
    parent = tmp_path / "roots"
    nodes = ["tests/unit/test_ci_scope.py::test_example[one two]"]
    kwargs = {"task_id": task, "candidate": sha, "batch_id": "risk-002"}
    gitdir = tmp_path / "worktrees" / task
    gitdir.mkdir(parents=True)
    (gitdir / "gitdir").write_text(str(cwd / ".git"))

    def git(*args):
        return {
            ("rev-parse", "HEAD"): sha,
            ("rev-parse", "--show-toplevel"): str(cwd),
            ("status", "--porcelain=v1", "--untracked-files=all"): "",
            ("rev-parse", "--path-format=absolute", "--git-common-dir"): str(tmp_path),
            ("rev-parse", "--absolute-git-dir"): str(gitdir),
            ("branch", "--show-current"): "codex/" + task,
            ("merge-base", "--is-ancestor", sha, sha): "",
        }[args]

    monkeypatch.setattr(retention, "_checkout_git", git)
    monkeypatch.setattr(retention, "_has_open_files", lambda *a: False)
    monkeypatch.setattr(
        retention.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 1, b"", b"")
    )
    root = product_create_root(parent, receipt, node_ids=nodes, _exact_checkout=True, **kwargs)

    def sha256(data):
        return hashlib.sha256(data).hexdigest()

    monkeypatch.setattr(
        retention,
        "_CANCEL_LEASE",
        sha256(json.dumps(json.loads(receipt.read_text()), sort_keys=True).encode()),
    )
    directory = (
        tmp_path
        / "provider/antigravity-acp/brain"
        / retention._CANCEL_SESSION
        / ".system_generated"
    )
    log = directory / "tasks/task-17031.log"
    transcript = directory / "logs/transcript_full.jsonl"
    for file in (log, transcript):
        file.parent.mkdir(parents=True)
    log.write_bytes(b"risk-002.log /python\n")
    transcript.write_bytes(b"launch\nkill\nack\nsystem\n")
    monkeypatch.setattr(retention, "_CANCEL_BASE", tmp_path)
    monkeypatch.setattr(retention, "_CANCEL_LINES", (1, 2, 3, 4))
    monkeypatch.setattr(retention, "_CANCEL_EVENTS", sha256(transcript.read_bytes()))
    monkeypatch.setattr(retention, "_CANCEL_LOG", sha256(log.read_bytes()))
    cmd = [
        "/python",
        "scripts/test_artifact_retention.py",
        "run",
        "--mode",
        "exact",
        "--task-id",
        task,
        "--parent",
        str(parent),
        "--candidate",
        sha,
        "--batch-id",
        "risk-002",
        "--receipt",
        str(receipt.relative_to(cwd)),
        "--python",
        "/python",
        "--node-id",
        *nodes,
    ]
    (proof / "commands.txt").write_text(shlex.join(cmd) + "\n")
    (proof / "exits.jsonl").write_text('["risk-001.log",0,1]\n')
    (proof / "risk-002.stdout").write_bytes(
        retention.COLLECTION_PREFIX + json.dumps(nodes).encode() + b"\n"
    )
    for name in ("risk-002.stderr", "risk-002.log"):
        (proof / name).touch()
    monkeypatch.setattr(
        retention,
        "_CANCEL_FILES",
        {name: sha256((proof / name).read_bytes()) for name in retention._CANCEL_FILES},
    )
    kwargs.update(parent=parent, controller_log=log, controller_sha256=retention._CANCEL_LOG)
    return root, receipt, kwargs, transcript


def test_cancelled_failure_only(cancelled_batch, monkeypatch):
    root, receipt, kw, transcript = cancelled_batch
    with transcript.open("a") as stream:
        stream.write("later turn\n")
    args = ["retention", "retire-interrupted", "--receipt", str(receipt)]
    for key, value in kw.items():
        args.extend(["--" + key.replace("_", "-"), str(value)])
    monkeypatch.setattr(sys, "argv", args)
    output_stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", output_stream)
    assert retention.main() == 1
    report = json.loads(output_stream.getvalue())
    assert report["controllerExitCode"] is report["testExitCode"] is None
    assert report["status"] == "retired" and report["outcome"] == "failed"
    record = json.loads(receipt.read_text())
    assert record["failure"] == {
        "reason": "controller_cancelled",
        "exitCode": None,
        "junitPresent": False,
    }
    assert record["junitMissing"] and not root.exists()
    assert record["actualExitCode"] is record["batchResult"] is None
    assert "waitedWorker" not in record and "junitCounts" not in record
    frozen = record["legacyFailure"]
    assert frozen["controllerStatus"] == "cancelled" and frozen["controllerExitCode"] is None
    assert frozen["eventsSha256"] == retention._CANCEL_EVENTS
    assert frozen["initialLeaseSha256"] == retention._CANCEL_LEASE
    assert frozen["commands"] == retention._CANCEL_FILES
    assert frozen["controller"]["sha256"] == retention._CANCEL_LOG
    assert retention.retire_interrupted(receipt, **kw) == record


@pytest.mark.parametrize(
    "change",
    [
        "launch",
        "forged_digest",
        "kill",
        "ack",
        "system",
        "summary",
        "command",
        "exit",
        "xml",
        "tmp",
        "extra",
        "owner",
        "busy",
        "process",
        "candidate",
        "log",
        "selection",
        "lock",
    ],
)
def test_cancelled_rejects_unproven(cancelled_batch, monkeypatch, change):
    root, receipt, kw, transcript = cancelled_batch
    before = receipt.read_bytes()
    proof = receipt.parent
    if change in ("launch", "kill", "ack", "system"):
        transcript.write_text(transcript.read_text().replace(change, "other"))
    elif change == "forged_digest":
        kw["controller_log"].write_bytes(b"forged")
        kw["controller_sha256"] = hashlib.sha256(b"forged").hexdigest()
    elif change == "summary":
        (proof / "interrupted.txt").write_text("cancelled")
        transcript.unlink()
    elif change == "log":
        kw["controller_log"].write_text("cancelled")
    elif change == "candidate":
        kw["candidate"] = "c" * 40
    elif change == "extra":
        (root / "active").mkdir()
    elif change == "owner":
        (root / "owner.json").write_text("{}")
    elif change == "busy":
        monkeypatch.setattr(retention, "_has_open_files", lambda *a: True)
    elif change == "process":
        monkeypatch.setattr(
            retention.subprocess,
            "run",
            lambda *a, **k: subprocess.CompletedProcess(a, 0, b"123", b""),
        )
    elif change == "lock":
        with retention._task_lock(kw["parent"], kw["task_id"]), pytest.raises(RetentionError):
            retention.retire_interrupted(receipt, **kw)
        assert root.exists() and receipt.read_bytes() == before
        return
    else:
        name = {
            "command": "commands.txt",
            "exit": "exits.jsonl",
            "xml": "risk-002.xml",
            "tmp": "risk-002.result.json.tmp",
            "selection": "risk-002.stdout",
        }[change]
        (proof / name).write_text("changed")
    with pytest.raises(RetentionError):
        retention.retire_interrupted(receipt, **kw)
    assert root.exists() and receipt.read_bytes() == before


def test_cancelled_checkpoint(cancelled_batch, monkeypatch):
    root, receipt, kw, transcript = cancelled_batch
    phase = retention._phase

    def mutate(path, record, status):
        phase(path, record, status)
        if status == "delete_intent":
            transcript.write_text("changed")

    with monkeypatch.context() as patch:
        patch.setattr(retention, "_phase", mutate)
        with pytest.raises(RetentionError):
            retention.retire_interrupted(receipt, **kw)
    record = json.loads(receipt.read_text())
    assert (Path(record["quarantine"]) / root.name / "owner.json").is_file()
    transcript.write_bytes(b"launch\nkill\nack\nsystem\n")
    assert retention.retire_interrupted(receipt, **kw)["outcome"] == "failed"


@pytest.mark.parametrize("change", ["forged_owner", "moved", "dangling", "removed_marker"])
def test_cancelled_delete_reentry(cancelled_batch, monkeypatch, change):
    root, receipt, kw, _ = cancelled_batch
    phase = retention._phase

    def interrupt(path, record, status):
        phase(path, record, status)
        if status == "delete_intent":
            raise InterruptedError("before unlink")

    with monkeypatch.context() as patch:
        patch.setattr(retention, "_phase", interrupt)
        with pytest.raises(InterruptedError):
            retention.retire_interrupted(receipt, **kw)
    record = json.loads(receipt.read_text())
    target = Path(record["quarantine"]) / root.name
    marker = target / "owner.json"
    if change == "removed_marker":
        marker.unlink()
        result = retention.retire_interrupted(receipt, **kw)
        assert result["status"] == "retired" and result["outcome"] == "failed"
        return
    if change == "forged_owner":
        marker.write_text("{}")
        record["contents"] = retention._scan(target, record["device"])
        receipt.write_text(json.dumps(record))
    elif change == "moved":
        target = target.rename(target.parent.parent / "moved")
    else:
        root.symlink_to(root.parent / "absent")
    before = receipt.read_bytes()
    with pytest.raises(
        RetentionError, match="root_identity|quarantine_missing|quarantine_transition"
    ):
        retention.retire_interrupted(receipt, **kw)
    assert (target / "owner.json").is_file() and receipt.read_bytes() == before


@pytest.mark.parametrize(
    "guard",
    [
        "recover",
        "legacy",
        "lock",
        "group",
        "busy",
        "identity",
        "result",
        "hash",
        "task",
        "keep",
        "output-removed",
        "output-replaced",
        "junit-removed",
        "junit-during-write",
        "double-io",
        "after-replace",
        "before-result",
        "resume",
    ],
)
def test_interrupted_result_requires_managed_wait(tmp_path, monkeypatch, guard):
    parent = tmp_path / "temp"
    receipt = tmp_path / "proof/lease.json"
    result = receipt.parent / "fixture.result.json"
    identity = {"task_id": "retention-test", "candidate": CANDIDATE, "batch_id": "fixture"}
    nodes = ["tests/test_fixture.py::test_safe"]
    if guard == "legacy":
        root = product_create_root(parent, receipt, **identity, node_ids=nodes)
    else:
        save = retention._save

        class Worker:
            pid = 4242

            def wait(self, timeout):
                return 0

            def poll(self):
                return 0

        def fail_result(path, record):
            if path == result:
                if guard == "junit-during-write":
                    (receipt.parent / "fixture.xml").unlink()
                if guard in {"result", "after-replace"}:
                    save(path, record)
                raise OSError(errno.EIO, "simulated result failure")
            if (guard in {"double-io", "after-replace"} and "resultWriteError" in record) or (
                guard == "before-result" and record["status"] == "failed"
            ):
                raise OSError(errno.EIO, "simulated lease failure")
            save(path, record)

        with monkeypatch.context() as patch:
            patch.setattr(retention, "_checkout_identity", lambda *a, **kw: Path.cwd())

            def launch(*args, **kwargs):
                if guard.startswith("output-"):
                    kwargs["stdout"].write(b"xx")
                if guard in {"junit-removed", "junit-during-write"}:
                    (receipt.parent / "fixture.xml").write_bytes(b"xx")
                return Worker()

            monkeypatch.setattr(retention, "MAX_EVIDENCE_BYTES", 1)
            patch.setattr(retention.subprocess, "Popen", launch)
            patch.setattr(
                retention, "_usage_bytes", lambda root: retention.MAX_ACTIVE_ROOT_BYTES + 1
            )
            patch.setattr(retention, "_save", fail_result)
            lease_error = guard in {"double-io", "after-replace", "before-result"}
            with pytest.raises(
                OSError if lease_error else RetentionError,
                match="simulated lease failure" if lease_error else "result_write_failed",
            ):
                retention.run_batch(
                    parent,
                    receipt,
                    **identity,
                    node_ids=nodes,
                    python=Path(sys.executable),
                    keep_failed="inspect" if guard == "keep" else None,
                )
        root = Path(json.loads(receipt.read_text())["root"])

    def probe(pid, sig):
        assert (pid, sig) == (4242, 0)
        if guard != "group":
            raise ProcessLookupError

    monkeypatch.setattr(retention.os, "killpg", probe)
    monkeypatch.setattr(retention, "_has_open_files", lambda path: guard == "busy")

    def recover():
        return retention.recover_interrupted(receipt, parent=parent, **identity)

    if guard == "after-replace":
        record = product_retire_root(
            receipt,
            receipt.parent / "fixture.xml",
            receipt.parent / "fixture.stdout",
            receipt.parent / "fixture.stderr",
            result,
        )
        assert record["status"] == "retired" and record["outcome"] == "failed"
        assert record["failure"]["exitCode"] == 0
        assert record["failure"]["reason"] == "active_root_budget_during_test"
        return
    if guard == "lock":
        with (
            retention._task_lock(parent, identity["task_id"]),
            pytest.raises(RetentionError, match="task_lock_busy"),
        ):
            recover()
    elif guard in ("recover", "resume"):
        if guard == "resume":
            with monkeypatch.context() as patch:
                patch.setattr(retention, "_has_open_files", lambda path: True)
                with pytest.raises(RetentionError, match="root_in_use"):
                    recover()
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "retention",
                "recover-interrupted",
                "--receipt",
                str(receipt),
                "--parent",
                str(parent),
                "--task-id",
                identity["task_id"],
                "--candidate",
                CANDIDATE,
                "--batch-id",
                "fixture",
            ],
        )
        assert retention.main() == 1
        record = json.loads(receipt.read_text())
        assert record["failure"] == {
            "exitCode": 0,
            "reason": "active_root_budget_during_test",
            "junitPresent": False,
        }
        assert record["status"] == "retired" and record["outcome"] == "failed"
        assert record["batchResult"] is None and not result.exists() and not root.exists()
        return
    else:
        if guard == "identity":
            root.rename(root.with_name("original"))
            root.mkdir()
        if guard == "hash":
            (receipt.parent / "fixture.stdout").write_text("changed")
        if guard == "output-removed":
            (receipt.parent / "fixture.stdout").unlink()
        if guard == "output-replaced":
            (receipt.parent / "fixture.stdout").write_bytes(b"yy")
        if guard == "junit-removed":
            (receipt.parent / "fixture.xml").unlink()
        if guard == "task":
            identity["task_id"] = "wrong"
        reason = {
            "identity": "root_identity",
            "busy": "root_in_use",
            "hash": "interrupted_evidence_changed",
            "output-removed": "interrupted_evidence_changed",
            "output-replaced": "interrupted_evidence_changed",
            "junit-removed": "interrupted_evidence_changed",
            "junit-during-write": "interrupted_evidence_changed",
            "group": "worker_group_active",
            "result": "native_result_present",
        }.get(guard, "interruption_unproven")
        with pytest.raises(RetentionError, match=reason):
            recover()
    assert root.exists() and result.exists() == (guard == "result")


def test_budget_probe_stops_after_limit(tmp_path, monkeypatch):
    (tmp_path / "large").write_bytes(b"xx")

    def walk(*args, **kwargs):
        yield str(tmp_path), [], ["large"]
        pytest.fail("continued scanning after budget was exceeded")

    monkeypatch.setattr(retention, "MAX_ACTIVE_ROOT_BYTES", 1)
    monkeypatch.setattr(retention.os, "walk", walk)
    assert retention._usage_bytes(tmp_path) == 2
