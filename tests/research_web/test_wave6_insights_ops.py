"""Wave 6 Track H tests: megafiles split (<1000L, zero reverse imports, monkeypatch compat),
Dockerfile hardening, zero-network deploy_prod CLI, launchd hot-backup template, and resident/ flatness.
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import plistlib
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. Megafile split line-budget, zero reverse imports, and resident/ flatness
# ---------------------------------------------------------------------------

SPLIT_TARGETS = [
    (
        REPO_ROOT / "app/research_web/calendar_insights.py",
        REPO_ROOT / "app/research_web/calendar_insights_parts",
        "calendar_insights",
    ),
    (
        REPO_ROOT / "app/research_web/hot_insights.py",
        REPO_ROOT / "app/research_web/hot_insights_parts",
        "hot_insights",
    ),
    (
        REPO_ROOT / "research_workbench_entrypoint/docker_runtime.py",
        REPO_ROOT / "research_workbench_entrypoint/docker_runtime_parts",
        "docker_runtime",
    ),
    (
        REPO_ROOT / "research_workbench_entrypoint/hot_manager.py",
        REPO_ROOT / "research_workbench_entrypoint/hot_manager_parts",
        "hot_manager",
    ),
]


@pytest.mark.parametrize("facade_path,parts_dir,facade_stem", SPLIT_TARGETS)
def test_split_files_under_1000_lines_and_zero_reverse_imports(
    facade_path: Path, parts_dir: Path, facade_stem: str
) -> None:
    facade_lines = len(facade_path.read_text(encoding="utf-8").splitlines())
    assert facade_lines < 1000, f"{facade_path} has {facade_lines} lines (must be < 1000)"
    assert parts_dir.is_dir(), f"Missing parts directory: {parts_dir}"

    part_files = sorted(p for p in parts_dir.glob("*.py") if p.is_file())
    assert len(part_files) >= 3, f"Expected modular split in {parts_dir}, got {part_files}"

    for part in part_files:
        src = part.read_text(encoding="utf-8")
        line_count = len(src.splitlines())
        assert line_count < 1000, f"{part} has {line_count} lines (must be < 1000)"

        tree = ast.parse(src, filename=str(part))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert (
                        not alias.name.endswith(f".{facade_stem}") and alias.name != facade_stem
                    ), f"Reverse import {alias.name} in {part}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert mod != facade_stem and not mod.endswith(
                    f".{facade_stem}"
                ), f"Reverse from-import {mod} in {part}"
                for alias in node.names:
                    assert (
                        alias.name != facade_stem
                    ), f"Reverse imported name {alias.name} in {part}"


def test_parts_do_not_use_sys_modules_facade_lookup() -> None:
    for _, parts_dir, _ in SPLIT_TARGETS:
        for part in sorted(parts_dir.glob("*.py")):
            src = part.read_text(encoding="utf-8")
            assert "sys.modules" not in src, f"Reverse sys.modules lookup found in {part}"
            assert "import_module" not in src, f"Dynamic reverse import_module found in {part}"


def test_resident_directory_remains_flat_33_files() -> None:
    resident_dir = REPO_ROOT / "research_workbench_entrypoint/resident"
    entries = [p for p in resident_dir.iterdir() if p.name != "__pycache__"]
    subdirs = [p for p in entries if p.is_dir()]
    files = [p for p in entries if p.is_file()]
    assert subdirs == [], f"resident/ must remain flat with 0 subdirs, found: {subdirs}"
    assert len(files) == 33, f"resident/ must remain 33 files, found: {len(files)}"


# ---------------------------------------------------------------------------
# 2. Public symbol & monkeypatch compatibility + thread-pool offloading
# ---------------------------------------------------------------------------


def test_calendar_insights_public_api_and_threadpool_offload() -> None:
    from app.research_web import calendar_insights as ci

    for sym in (
        "CalendarInsightsService",
        "build_calendar_feed_response",
        "build_calendar_push_brief",
        "get_macro_historical_trend",
        "get_calendar_related_news",
        "list_delivery_channels_safe",
        "beijing_today",
        "parse_week_anchor",
        "week_bounds",
        "month_grid_bounds",
    ):
        assert hasattr(ci, sym), f"Missing symbol {sym}"

    async def _run_offloaded() -> dict:
        return await asyncio.to_thread(
            ci.build_calendar_feed_response,
            all_items=[
                {
                    "id": "m1",
                    "date": "2026-12-31",
                    "time_label": "09:30",
                    "title": "中国制造业 PMI",
                    "category": "macro",
                    "importance": "high",
                }
            ],
            anchor=date(2026, 12, 31),
            today=date(2026, 12, 31),
            sources_status=[{"id": "test", "status": "ready", "count": 1}],
        )

    resp = asyncio.run(_run_offloaded())
    assert resp["summary"]["week_total"] == 1
    assert resp["items"][0]["title"] == "中国制造业 PMI"


def test_hot_insights_public_api() -> None:
    from app.research_web import hot_insights as hi

    for sym in (
        "HotInsightsCache",
        "HotThemeEnrichmentCache",
        "build_hot_insights",
        "match_themes_for_news",
        "is_quiet_hours_failure",
        "list_tracked_themes",
        "save_tracked_theme",
        "delete_tracked_theme",
    ):
        assert hasattr(hi, sym), f"Missing symbol {sym}"

    out = hi.build_hot_insights({"trading": [], "reading": []})
    assert out["clusters"] == []
    assert isinstance(out["briefings"], list)


def test_docker_runtime_monkeypatch_compatibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from research_workbench_entrypoint import docker_runtime as dr

    controller = dr.DockerRuntime(REPO_ROOT, tmp_path / "home")
    observed: list[int] = []

    def fake_port_busy(port: int) -> bool:
        observed.append(port)
        return True

    monkeypatch.setattr(dr, "port_busy", fake_port_busy)
    with pytest.raises(dr.ControlError, match="docker_port_8088_occupied"):
        controller._ports_free()
    assert observed == [8088]


def test_hot_manager_rpc_monkeypatch_compatibility(tmp_path: Path) -> None:
    from research_workbench_entrypoint.hot_manager import HotManager

    creds = SimpleNamespace(get_password=lambda _s, _a: "secret-key")
    manager = HotManager(REPO_ROOT, tmp_path / "home", creds)
    with (
        patch.object(
            manager, "_state", return_value={"pid": 4242, "port": 9999, "owner": {"id": "o1"}}
        ),
        patch(
            "research_workbench_entrypoint.hot_manager.rpc", return_value={"healthy": True}
        ) as mock_rpc,
    ):
        status = manager.status()
    assert status == {"state": "initialized", "pid": 4242, "healthy": True}
    mock_rpc.assert_called_once()


# ---------------------------------------------------------------------------
# 3. Dockerfile hardening contract
# ---------------------------------------------------------------------------


def test_dockerfile_multistage_non_root_hardening() -> None:
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM ${NODE_IMAGE} AS node-runtime" in text
    assert "FROM node-runtime AS shell-builder" in text
    assert "FROM ${PYTHON_IMAGE} AS python-builder" in text
    assert "FROM ${PYTHON_IMAGE} AS runtime" in text
    assert "--shell /usr/sbin/nologin rwb" in text
    assert "USER rwb" in text
    assert "assert os.geteuid() == 10001 and os.getegid() == 10001" in text
    assert "STOPSIGNAL SIGTERM" in text
    assert "HEALTHCHECK " in text
    assert "org.opencontainers.image.title=" in text
    assert "apt-get clean" in text


# ---------------------------------------------------------------------------
# 4. Zero-network local-delta prod deploy CLI (scripts/deploy_prod.py)
# ---------------------------------------------------------------------------


def _init_git_repo(repo: Path) -> tuple[str, str]:
    repo.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }

    def git(*args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()

    git("init", "-b", "master")
    (repo / "requirements").mkdir(parents=True, exist_ok=True)
    (repo / "requirements/web.lock").write_text("pkg==1.0.0\n", encoding="utf-8")
    (repo / "app.py").write_text("VERSION = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "v1")
    sha1 = git("rev-parse", "HEAD")

    (repo / "app.py").write_text("VERSION = 2\n", encoding="utf-8")
    git("add", "app.py")
    git("commit", "-m", "v2")
    sha2 = git("rev-parse", "HEAD")
    return sha1, sha2


def test_deploy_prod_has_zero_pydantic_imports() -> None:
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import scripts.deploy_prod as dp; "
        "assert 'pydantic' not in sys.modules, list(sys.modules); "
        "print('zero_pydantic_ok')"
    )
    res = subprocess.run(
        [sys.executable, "-I", "-c", code, str(REPO_ROOT)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "zero_pydantic_ok" in res.stdout


def test_deploy_prod_forbids_18088_dev_preview(tmp_path: Path) -> None:
    from scripts import deploy_prod as dp

    repo = tmp_path / "repo"
    _init_git_repo(repo)

    with pytest.raises(dp.DeployProdError) as exc1:
        dp.deploy_prod(
            repo=repo,
            ref="HEAD",
            home=tmp_path / ".research-workbench-dev",
            allow_unpushed=True,
            dry_run=True,
        )
    assert exc1.value.code == "dev_preview_home_forbidden"

    with pytest.raises(dp.DeployProdError) as exc2:
        dp.deploy_prod(
            repo=repo,
            ref="HEAD",
            home=tmp_path / "prod-home",
            web_port=18088,
            allow_unpushed=True,
            dry_run=True,
        )
    assert exc2.value.code == "dev_preview_port_forbidden"

    dev_marker_home = tmp_path / "marked-home"
    dev_marker_home.mkdir()
    (dev_marker_home / "dev-preview.json").write_text("{}", encoding="utf-8")
    with pytest.raises(dp.DeployProdError) as exc3:
        dp.deploy_prod(
            repo=repo,
            ref="HEAD",
            home=dev_marker_home,
            allow_unpushed=True,
            dry_run=True,
        )
    assert exc3.value.code == "dev_preview_home_forbidden"


def test_deploy_prod_dry_run_and_staging_never_touch_dirty_working_tree(tmp_path: Path) -> None:
    from scripts import deploy_prod as dp

    repo = tmp_path / "repo"
    sha1, sha2 = _init_git_repo(repo)

    # Dirty working tree + untracked file in main repo
    dirty_tracked = repo / "app.py"
    dirty_tracked.write_text("DIRTY_LOCAL_EDIT = True\n", encoding="utf-8")
    dirty_untracked = repo / "untracked_notes.txt"
    dirty_untracked.write_text("keep me untouched\n", encoding="utf-8")

    # Simulated previous release slot at sha1 with matching web.lock
    prev_slot = tmp_path / "prod-home/releases/prev-slot"
    prev_slot.mkdir(parents=True)
    (prev_slot / "requirements").mkdir()
    (prev_slot / "requirements/web.lock").write_text("pkg==1.0.0\n", encoding="utf-8")
    (prev_slot / ".rwb-release.json").write_text(json.dumps({"revision": sha1}), encoding="utf-8")

    payload, rc = dp.deploy_prod(
        repo=repo,
        ref="HEAD",
        home=tmp_path / "prod-home",
        prev_release=prev_slot,
        allow_unpushed=True,
        dry_run=True,
    )
    assert rc == 0
    assert payload["ok"] is True
    assert payload["dry_run"] is True
    assert payload["zero_network"] is True
    assert payload["target_revision"] == sha2
    assert payload["delta"]["prev_revision"] == sha1
    assert payload["delta"]["changed_file_count"] == 1
    assert payload["delta"]["web_lock_unchanged"] is True
    assert payload["delta"]["fast_reuse_eligible"] is True
    assert payload["delta"]["repo_dirty_entries_untouched"] >= 2

    # Stage clean packed repo and prove dirty files are excluded & untouched
    staging_root = tmp_path / "stage"
    staging_root.mkdir()
    staged_repo, info = dp.stage_clean_local_packed_repo(repo, sha2, staging_root)
    assert info["staged_sha"] == sha2
    assert (staged_repo / "app.py").read_text(encoding="utf-8") == "VERSION = 2\n"
    assert not (staged_repo / "untracked_notes.txt").exists()

    # Main repo dirty files remain 100% untouched
    assert dirty_tracked.read_text(encoding="utf-8") == "DIRTY_LOCAL_EDIT = True\n"
    assert dirty_untracked.read_text(encoding="utf-8") == "keep me untouched\n"


def test_deploy_prod_invokes_resident_deploy_and_auto_rollbacks_on_smoke_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from research_workbench_entrypoint.resident import deploy as resident_deploy
    from scripts import deploy_prod as dp

    repo = tmp_path / "repo"
    _, sha2 = _init_git_repo(repo)
    home = tmp_path / "prod-home"
    home.mkdir()

    deploy_calls: list[dict] = []
    rollback_calls: list[Path] = []

    def fake_deploy(target_home: Path, **kwargs):
        deploy_calls.append({"home": target_home, **kwargs})
        # Return ok without live_smoke to trigger deploy_prod's post-deploy smoke verification
        return (
            {
                "ok": True,
                "status": "deployed",
                "revision": kwargs["ref"],
                "slot": "slot-new",
                "install_mode": "fast_reuse",
            },
            0,
        )

    def fail_smoke(base_url: str, expected_revision: str, *, timeout: float = 5.0):
        raise resident_deploy.UpdateBlocked("resident_live_smoke_failed")

    def fake_rollback(target_home: Path, **kwargs):
        rollback_calls.append(target_home)
        return ({"ok": True, "status": "rolled_back"}, 0)

    monkeypatch.setattr(resident_deploy, "deploy", fake_deploy)
    monkeypatch.setattr(resident_deploy, "_verify_deployed_live_smoke", fail_smoke)
    monkeypatch.setattr(resident_deploy, "rollback", fake_rollback)

    payload, rc = dp.deploy_prod(
        repo=repo,
        ref="HEAD",
        home=home,
        allow_unpushed=True,
        no_launchd=True,
    )
    assert rc == 1
    assert payload["ok"] is False
    assert payload["status"] == "rolled_back"
    assert payload["reason"] == "resident_live_smoke_failed"
    assert len(deploy_calls) == 1
    assert deploy_calls[0]["ref"] == sha2
    assert rollback_calls == [home.absolute()]


def test_deploy_prod_cli_dry_run_json(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _, sha2 = _init_git_repo(repo)
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts/deploy_prod.py"),
            "--repo",
            str(repo),
            "--ref",
            "HEAD",
            "--home",
            str(tmp_path / "prod-home"),
            "--allow-unpushed",
            "--dry-run",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    parsed = json.loads(proc.stdout)
    assert parsed["ok"] is True
    assert parsed["target_revision"] == sha2
    assert parsed["guards"]["dev_preview_18088_isolated"] is True


# ---------------------------------------------------------------------------
# 5. Automated Lake Hot-Backup launchd template
# ---------------------------------------------------------------------------


def test_lake_hot_backup_launchd_plist_template() -> None:
    plist_path = REPO_ROOT / "deploy/launchd/com.rwb.lake-hot-backup.plist.example"
    assert plist_path.is_file()
    raw = plist_path.read_bytes()
    doc = plistlib.loads(raw)

    assert doc["Label"] == "com.rwb.lake-hot-backup"
    assert doc["RunAtLoad"] is False
    interval = doc["StartCalendarInterval"]
    assert interval == {"Hour": 16, "Minute": 30}
    env = doc["EnvironmentVariables"]
    assert env["TZ"] == "Asia/Shanghai"
    assert env["PYTHONUNBUFFERED"] == "1"

    argv = doc["ProgramArguments"]
    assert any(str(a).endswith("scripts/lake_hot_backup.py") for a in argv)
    keep_idx = argv.index("--keep")
    assert argv[keep_idx + 1] == "7"
    assert "--integrity-mode" in argv
    assert argv[argv.index("--integrity-mode") + 1] == "full"
    assert doc["StandardOutPath"].endswith("lake_hot_backup.out.log")
    assert doc["StandardErrorPath"].endswith("lake_hot_backup.err.log")
