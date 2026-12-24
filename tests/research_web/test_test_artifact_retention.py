"""Successful test fixtures retire early without weakening evidence or ownership checks."""

import errno
import hashlib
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
