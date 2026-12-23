import json
import stat
from pathlib import Path

import pytest

from app.research_web.data_migration import (
    DataMigrationError,
    archive_source,
    migrate_data,
)
from app.research_web.migration_audit import supports_audit_reads


def _seed_legacy_data(root: Path) -> None:
    files = {
        "index.json": b'{"sessions": []}',
        "sessions/s-1/inputs/report.pdf": b"pdf",
        "sessions/s-1/outputs/report.xlsx": b"xlsx",
        "sessions/s-1/resources/dataset.json": b"[]",
        "capabilities/catalog.json": b"{}",
        "capabilities/versions/fund/v1/SKILL.md": b"# fund",
        ".control/calls/s-1/call.json": b"{}",
        ".control/snapshots/s-1/snapshot.json": b"{}",
        "runtime/home/storages/workspace.json": b"{}",
        "runtime/home/storages/session_projcache.json": b"{}",
        "runtime/home/sessions/native-session.json": b"{}",
        "runtime/home/.credentials.yaml": b"secret: must-not-copy",
        "runtime/home/settings.yaml": b"credentialRef: old-key",
        ".control/datahub.json": b'{"token": "must-not-copy"}',
        "runtime/overlay.yml": b"absolute: old-path",
        "runtime/tmp/cache": b"temporary",
        "logs/sandbox.log": b"private log",
    }
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def test_migration_preserves_research_state_and_excludes_credentials(tmp_path: Path):
    source = tmp_path / "legacy"
    target = tmp_path / "new" / "research-web"
    _seed_legacy_data(source)

    result = migrate_data(source, target)

    assert result["status"] == "migrated"
    assert (target / "sessions/s-1/inputs/report.pdf").read_bytes() == b"pdf"
    assert (target / "sessions/s-1/outputs/report.xlsx").read_bytes() == b"xlsx"
    assert (target / "runtime/home/sessions/native-session.json").exists()
    assert not (target / "runtime/home/.credentials.yaml").exists()
    assert not (target / ".control/datahub.json").exists()
    assert not (target / "runtime/overlay.yml").exists()
    manifest = json.loads((target / "migration-manifest.json").read_text())
    assert manifest["file_count"] == result["file_count"]
    assert manifest["content_sha256"] == result["content_sha256"]


def test_migration_dry_run_is_read_only(tmp_path: Path):
    source = tmp_path / "legacy"
    target = tmp_path / "target"
    _seed_legacy_data(source)
    result = migrate_data(source, target, dry_run=True)
    assert result["status"] == "dry_run"
    assert result["file_count"] > 0
    assert not target.exists()


def test_migration_is_idempotent_when_manifest_matches(tmp_path: Path):
    source = tmp_path / "legacy"
    target = tmp_path / "target"
    _seed_legacy_data(source)
    migrate_data(source, target)
    result = migrate_data(source, target)
    assert result["status"] == "already_migrated"


def test_migration_rejects_symlink_inside_allowed_tree(tmp_path: Path):
    source = tmp_path / "legacy"
    target = tmp_path / "target"
    _seed_legacy_data(source)
    (source / "sessions/s-1/inputs/link").symlink_to(source / "index.json")
    with pytest.raises(DataMigrationError, match="符号链接"):
        migrate_data(source, target)


def test_migration_refuses_unverified_existing_target(tmp_path: Path):
    source = tmp_path / "legacy"
    target = tmp_path / "target"
    _seed_legacy_data(source)
    target.mkdir()
    (target / "unknown").write_text("do not overwrite")
    with pytest.raises(DataMigrationError, match="没有可验证"):
        migrate_data(source, target)


def test_archive_source_moves_and_makes_backup_read_only(tmp_path: Path):
    source = tmp_path / "legacy"
    _seed_legacy_data(source)
    archived = archive_source(source)
    assert not source.exists()
    assert archived.is_dir()
    assert stat.S_IMODE(archived.stat().st_mode) == 0o500
    assert stat.S_IMODE((archived / "index.json").stat().st_mode) == 0o400


requires_audit_reads = pytest.mark.skipif(
    not supports_audit_reads(), reason="requires openat, O_NOFOLLOW, O_DIRECTORY and O_NONBLOCK"
)


def _audit_fixture(tmp_path):
    import hashlib

    tmp_path = tmp_path.resolve()
    source = tmp_path / "old"
    source.mkdir()

    def proof(name):
        path = source / "sessions" / "s-1" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        return {"path": f"sessions/s-1/{name}", "sha256": hashlib.sha256(name.encode()).hexdigest()}

    record = {
        name: proof(name)
        for name in ("original", "read_basis", "snapshot", "time_evidence", "report_approval")
    }
    record.update(
        author="researcher",
        written_on="2020-05-02",
        version="v1",
        available_at="2020-05-02T08:00:00+08:00",
    )
    key = {
        "account": "a",
        "workspace": "team",
        "object_type": "security",
        "source": "old",
        "legacy_id": "42",
    }
    target = {
        "account": "a",
        "workspace": "team",
        "object_type": "security",
        "stable_id": "private-id",
    }
    payload = {
        "cutoff": "2020-05-02T00:00:00Z",
        "records": [record],
        "mappings": [{"key": key, "target": target}],
        "links": [{"key": key}],
    }
    return source, tmp_path / "audit.json", payload


@requires_audit_reads
def test_migration_audit_cli_read_only(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from app.cli import main

    def forbidden(*args, **kwargs):
        pytest.fail("preflight called a write path")

    monkeypatch.setattr(main, "migrate_data", forbidden)
    monkeypatch.setattr(main, "archive_legacy_source", forbidden)
    source, manifest, payload = _audit_fixture(tmp_path)
    manifest.write_text(json.dumps(payload))
    target = tmp_path / "new"
    runner = CliRunner()
    base = ["migrate-research-data", "--audit-manifest", str(manifest), "--target", str(target)]
    args = [*base, "--source", str(source)]
    for invalid in (args, [*base, "--dry-run"], [*args, "--dry-run", "--archive-source"]):
        assert runner.invoke(main.cli, invalid).exit_code == 2
    result = runner.invoke(main.cli, [*args, "--dry-run"])
    assert result.exit_code == 0, result.exception
    out = json.loads(result.stdout)
    assert out["links"] == ["requires_authorization"]
    assert all(item["evidence_complete"] for item in out["records"][0].values())
    assert "private-id" not in result.stdout and "researcher" not in result.stdout
    assert not target.exists() and source.is_dir() and json.loads(manifest.read_text()) == payload


@requires_audit_reads
def test_migration_audit_evidence_gaps(tmp_path):
    from app.research_web.migration_audit import audit_migration

    source, manifest, payload = _audit_fixture(tmp_path)
    record = payload["records"][0]
    for field, invalid in [
        ("available_at", None),
        ("available_at", "2020-05-02T00:00:01Z"),
        ("available_at", "2020-05-02T00:00:00"),
        ("snapshot", None),
        ("version", None),
        ("time_evidence", None),
    ]:
        payload["records"].append({**record, field: invalid})
    payload["records"].append({**record, "report_approval": None})
    manifest.write_text(json.dumps(payload))
    rows = audit_migration(source, manifest)["records"]
    for row in rows[1:-1]:
        assert (
            row["opinion"]["evidence_complete"]
            and row["historical"]["missing"]
            and row["formal"]["missing"]
        )
    assert rows[-1]["historical"]["evidence_complete"] and rows[-1]["formal"]["missing"] == [
        "report_approval"
    ]
    for proof in (
        None,
        {**record["original"], "sha256": "0" * 64},
        {**record["original"], "path": "../outside"},
        {**record["original"], "path": "/sessions/s-1/original"},
    ):
        payload["records"] = [{**record, "original": proof}]
        manifest.write_text(json.dumps(payload))
        assert all(
            "original" in use["missing"]
            for use in audit_migration(source, manifest)["records"][0].values()
        )
    payload["cutoff"] = "2020-05-02"
    manifest.write_text(json.dumps(payload))
    with pytest.raises(DataMigrationError):
        audit_migration(source, manifest)


@requires_audit_reads
def test_migration_audit_link_scope_and_reauthorization(tmp_path):
    from app.research_web.migration_audit import AuditManifest, LegacyIndex, audit_migration

    source, manifest, payload = _audit_fixture(tmp_path)
    alias = payload["mappings"][0]
    key = alias["key"]
    payload["links"].extend({"key": {**key, field: "other"}} for field in key)
    payload["links"].append({"original": "ambiguous name"})
    manifest.write_text(json.dumps(payload))
    audit = audit_migration(source, manifest)
    assert audit["review_rows"] == [2, 3, 4, 5, 6, 7]
    assert "ambiguous name" not in str(audit)
    data = AuditManifest.model_validate(payload)
    index = LegacyIndex(data.mappings)
    entry = data.mappings[0]
    decisions = iter([True, False, "true"])

    def authorize(old, target):
        assert (old, target) == (entry.key, entry.target)
        return next(decisions)

    assert index.resolve(entry.key, authorize=authorize) == entry.target
    assert index.resolve(entry.key, authorize=authorize) is None
    assert index.resolve(entry.key, authorize=authorize) is None

    def unavailable(old, target):
        raise PermissionError

    with pytest.raises(PermissionError):
        index.resolve(entry.key, authorize=unavailable)
    for field in ("account", "workspace", "object_type"):
        payload["mappings"] = [{"key": key, "target": {**alias["target"], field: "other"}}]
        manifest.write_text(json.dumps(payload))
        assert audit_migration(source, manifest)["links"][0] == "scope_mismatch"
    payload["mappings"] = [
        alias,
        {"key": key, "target": {**alias["target"], "stable_id": "another"}},
    ]
    index = LegacyIndex(AuditManifest.model_validate(payload).mappings)
    assert index.status(entry.key) == "ambiguous"
    assert index.resolve(entry.key, authorize=authorize) is None


@requires_audit_reads
def test_migration_audit_rejects_unsafe_inputs(tmp_path):
    from app.research_web.migration_audit import audit_migration

    source, manifest, payload = _audit_fixture(tmp_path)
    manifest.write_text("invalid")
    with pytest.raises(DataMigrationError):
        audit_migration(source, manifest)
    manifest.write_text(json.dumps(payload))
    manifest.write_text(
        manifest.read_text().replace('"legacy_id": "42"', '"legacy_id": "41", "legacy_id": "42"')
    )
    with pytest.raises(DataMigrationError, match="重复"):
        audit_migration(source, manifest)
    manifest.write_text(json.dumps(payload))
    link = tmp_path / "link"
    link.symlink_to(manifest)
    with pytest.raises(DataMigrationError):
        audit_migration(source, link)
    (source / "sessions" / "link").symlink_to(manifest)
    assert audit_migration(source, manifest)["records"][0]["read"]["evidence_complete"]
    for bad in ("sessions/link", "sessions/alias/original"):
        payload["records"][0]["original"]["path"] = bad
        manifest.write_text(json.dumps(payload))
        if "alias" in bad:
            (source / "sessions" / "alias").symlink_to(source / "sessions" / "s-1")
        with pytest.raises(DataMigrationError):
            audit_migration(source, manifest)


@requires_audit_reads
def test_migration_audit_fresh_process(tmp_path):
    import subprocess
    import sys

    source, manifest, payload = _audit_fixture(tmp_path)
    manifest.write_text(json.dumps(payload))
    log = tmp_path / "should-not-exist.log"
    target = tmp_path / "new"
    command = [
        sys.executable,
        "-B",
        "-m",
        "app.cli.main",
        "--log-file",
        str(log),
        "migrate-research-data",
        "--source",
        str(source),
        "--target",
        str(target),
        "--audit-manifest",
    ]
    for extra, expected in [([str(manifest), "--dry-run"], 0), ([str(manifest)], 2), ([], 2)]:
        result = subprocess.run(
            [*command, *extra], check=False, capture_output=True, text=True, timeout=30
        )
        assert result.returncode == expected, result.stderr
        if expected == 0:
            assert json.loads(result.stdout)["status"] == "evidence_only"
        assert not log.exists() and not target.exists()


@requires_audit_reads
def test_migration_audit_strict_times_and_partial_key(tmp_path):
    from app.research_web.migration_audit import audit_migration

    source, manifest, payload = _audit_fixture(tmp_path)
    valid = payload["cutoff"]
    for suffix in ("+00:60", ".0000009Z", "+24:00", "+08:01:12", "-02:99"):
        bad = valid[:-1] + suffix
        payload["cutoff"] = bad
        manifest.write_text(json.dumps(payload))
        with pytest.raises(DataMigrationError):
            audit_migration(source, manifest)
        payload["cutoff"] = valid
        payload["records"][0]["available_at"] = bad
        manifest.write_text(json.dumps(payload))
        assert (
            "available_at"
            in audit_migration(source, manifest)["records"][0]["historical"]["missing"]
        )
    payload["links"] = [{"key": {"legacy_id": "42"}}]
    manifest.write_text(json.dumps(payload))
    with pytest.raises(DataMigrationError):
        audit_migration(source, manifest)


@requires_audit_reads
def test_migration_audit_no_undeclared_reads(tmp_path, monkeypatch):
    from app.research_web import migration_audit

    source, manifest, payload = _audit_fixture(tmp_path)
    paths = []
    reader = migration_audit._regular_file

    def trace(path):
        paths.append(path)
        return reader(path)

    monkeypatch.setattr(migration_audit, "_regular_file", trace)
    monkeypatch.setattr(Path, "rglob", lambda *args: pytest.fail("tree scan"))
    original = payload["records"][0]["original"]
    payload["records"] = [{}]
    manifest.write_text(json.dumps(payload))
    migration_audit.audit_migration(source, manifest)
    assert paths == [manifest]
    paths.clear()
    payload["records"] = [
        {
            "original": original,
            "snapshot": original,
            "read_basis": {**original, "path": "sessions/secrets/a"},
            "report_approval": {**original, "path": "runtime/home/settings.yaml"},
        }
    ]
    manifest.write_text(json.dumps(payload))
    row = migration_audit.audit_migration(source, manifest)["records"][0]
    assert paths == [manifest, source / original["path"]]
    assert row["read"]["missing"] == ["read_basis"]


def test_migration_audit_unavailable_platform(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from click.testing import CliRunner

    from app.cli import main
    from app.research_web import migration_audit

    def forbidden(*args, **kwargs):
        pytest.fail("unsupported platform attempted to access files")

    monkeypatch.setattr(migration_audit, "_regular_file", forbidden)
    monkeypatch.setattr(main, "migrate_data", forbidden)
    monkeypatch.setattr(main, "archive_legacy_source", forbidden)
    log = tmp_path / "private-log"
    args = [
        "--log-file",
        str(log),
        "migrate-research-data",
        "--source",
        str(tmp_path / "private-source"),
        "--target",
        str(tmp_path / "private-target"),
        "--dry-run",
        "--audit-manifest",
        str(tmp_path / "private-manifest"),
    ]
    flags = {"O_NOFOLLOW": 1, "O_DIRECTORY": 2, "O_NONBLOCK": 4}
    for missing in ("dir_fd", *flags):
        api = SimpleNamespace(
            open=forbidden,
            supports_dir_fd=set() if missing == "dir_fd" else {forbidden},
            **{k: v for k, v in flags.items() if k != missing},
        )
        monkeypatch.setattr(migration_audit, "os", api)
        result = CliRunner().invoke(main.cli, args)
        assert result.exit_code == 1
        assert "本平台不支持安全逐级打开预检材料" in result.output
        assert "private-" not in result.output and str(tmp_path) not in result.output
        assert list(tmp_path.iterdir()) == []


@requires_audit_reads
def test_audit_batch_counts(tmp_path):
    from app.research_web.migration_audit import audit_migration

    source, manifest, payload = _audit_fixture(tmp_path)
    record = payload["records"][0]
    payload["records"].extend([{}, {**record, "snapshot": None}])
    alias = payload["mappings"][0]
    foreign = {**alias["key"], "legacy_id": "43"}
    payload["mappings"].append(
        {"key": foreign, "target": {**alias["target"], "workspace": "other"}}
    )
    payload["links"].extend([{}, {"key": foreign}, {"key": {**foreign, "legacy_id": "44"}}])
    manifest.write_text(json.dumps(payload))
    summary = audit_migration(source, manifest)["summary"]
    assert summary["records"] == 3
    assert summary["complete_by_use"] == {"read": 2, "opinion": 2, "historical": 1, "formal": 1}
    assert summary["links_by_status"] == {
        "requires_authorization": 1,
        "incomplete": 1,
        "unmapped": 1,
        "scope_mismatch": 1,
        "ambiguous": 0,
    }
    assert "private-id" not in str(summary)


@requires_audit_reads
def test_audit_requires_source_even_without_proofs(tmp_path):
    from app.research_web.migration_audit import audit_migration

    source, manifest, payload = _audit_fixture(tmp_path)
    payload["records"] = [{}]
    manifest.write_text(json.dumps(payload))
    alias = source.parent / "alias"
    alias.symlink_to(source)
    for invalid in (source / "missing", manifest, alias):
        with pytest.raises(DataMigrationError):
            audit_migration(invalid, manifest)


@requires_audit_reads
def test_audit_counts_repeated_ambiguous_links_without_material(tmp_path):
    from app.research_web.migration_audit import audit_migration

    source, manifest, payload = _audit_fixture(tmp_path)
    alias = payload["mappings"][0]
    payload["mappings"].append(
        {"key": alias["key"], "target": {**alias["target"], "stable_id": "second"}}
    )
    payload["records"] = []
    payload["links"] *= 2
    manifest.write_text(json.dumps(payload))
    audit = audit_migration(source, manifest)
    assert audit["review_rows"] == [1, 2]
    summary = audit["summary"]
    assert summary["records"] == 0
    assert list(summary["complete_by_use"].values()) == [0] * 4
    assert summary["links_by_status"]["ambiguous"] == sum(summary["links_by_status"].values()) == 2


def _migration_bytes(root: Path):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("change", ["missing", "changed", "added", "manifest"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_migration_rechecks_target(tmp_path, change, dry_run):
    source, target = tmp_path / "legacy", tmp_path / "target"
    _seed_legacy_data(source)
    result = migrate_data(source, target)
    report = target / "sessions/s-1/inputs/report.pdf"
    if change == "missing":
        report.unlink()
    elif change == "changed":
        report.write_bytes(b"PDF")
    elif change == "added":
        (target / ".control/calls/s-1/new.json").write_bytes(b"{}")
    else:
        (target / "migration-manifest.json").write_text(
            json.dumps({"content_sha256": result["content_sha256"]})
        )
    before = _migration_bytes(tmp_path)
    with pytest.raises(DataMigrationError):
        migrate_data(source, target, dry_run=dry_run)
    assert _migration_bytes(tmp_path) == before


def test_migration_copy_failure(tmp_path, monkeypatch):
    import shutil

    source, target = tmp_path / "legacy", tmp_path / "target"
    _seed_legacy_data(source)
    before = _migration_bytes(source)
    copy = shutil.copy2

    def fail_after_first(src, dst, **kwargs):
        if src == source / ".control/snapshots/s-1/snapshot.json":
            raise OSError("copy interrupted")
        return copy(src, dst, **kwargs)

    monkeypatch.setattr(shutil, "copy2", fail_after_first)
    with pytest.raises(OSError, match="copy interrupted"):
        migrate_data(source, target)
    assert list(tmp_path.iterdir()) == [source]
    assert _migration_bytes(source) == before


def test_migration_publish_conflict(tmp_path, monkeypatch):
    import os

    source, target = tmp_path / "legacy", tmp_path / "target"
    _seed_legacy_data(source)
    before = _migration_bytes(source)
    replace = os.replace

    def publish(stage, destination):
        target.mkdir()
        (target / "receipt.json").write_bytes(b"new")
        replace(stage, destination)

    monkeypatch.setattr(os, "replace", publish)
    with pytest.raises(OSError):
        migrate_data(source, target)
    assert set(tmp_path.iterdir()) == {source, target}
    assert _migration_bytes(source) == before
    assert _migration_bytes(target) == {Path("receipt.json"): b"new"}


def test_changed_target_prevents_cli_archive(tmp_path):
    from click.testing import CliRunner

    from app.cli.main import cli

    source, target = tmp_path / "legacy", tmp_path / "target"
    _seed_legacy_data(source)
    migrate_data(source, target)
    (target / "sessions/s-1/inputs/report.pdf").write_bytes(b"PDF")
    before = _migration_bytes(source)
    result = CliRunner().invoke(
        cli,
        [
            "--log-file",
            str(tmp_path / "migration.log"),
            "migrate-research-data",
            "--source",
            str(source),
            "--target",
            str(target),
            "--archive-source",
        ],
    )
    assert result.exit_code == 1, result.output
    assert "目标目录当前内容与迁移清单不一致" in result.output
    assert source.is_dir() and _migration_bytes(source) == before
