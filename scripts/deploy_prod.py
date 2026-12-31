#!/usr/bin/env python3
"""Zero-network local-packed-delta production release staging & deploy CLI.

Design invariants:
- Pure Python stdlib (zero `pydantic`, zero third-party deps) with lazy import of
  `research_workbench_entrypoint.resident.deploy` so CLI preflight/dry-run works
  with minimal overhead.
- Reads only Git objects from `--repo` (`rev-parse`, `diff`, `show`, `bundle create`);
  NEVER mutates `--repo` working tree, index, HEAD, or dirty/untracked files.
- Stages an isolated, clean local Git repository from a zero-network packed bundle
  at the exact resolved commit SHA, computes delta metadata against `--prev-release`,
  and delegates cutover to `research_workbench_entrypoint.resident.deploy.deploy`.
- Enforces strict isolation from the `18088` dev-preview environment and runs
  post-deploy live smoke verification with automatic rollback on regression.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

log = logging.getLogger("rwb.deploy_prod")

DEFAULT_HOME = Path("/Users/leon/.research-workbench")
DEFAULT_REF = "origin/master"
DEFAULT_KEEP_RELEASES = 3
DEFAULT_SMOKE_TIMEOUT = 5.0
FORBIDDEN_DEV_PORT = 18088
FORBIDDEN_DEV_HOME_NAMES = frozenset({".research-workbench-dev"})
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
RELEASE_META_FILE = ".rwb-release.json"
WEB_LOCK_REL = "requirements/web.lock"
SHELL_LOCK_REL = "app/research_web/ui_frontend/package-lock.json"


class DeployProdError(RuntimeError):
    """Fail-closed operational error with a stable machine-readable code."""

    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _git_binary() -> str:
    if os.name == "posix" and Path("/usr/bin/git").is_file():
        return "/usr/bin/git"
    return "git"


def _run_git(
    cwd: Path,
    *args: str,
    timeout: int = 120,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    cmd = [_git_binary(), "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args]
    try:
        completed = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise DeployProdError("git_invocation_failed", f"git failed: {exc}") from exc
    if check and completed.returncode != 0:
        stderr = (completed.stderr or completed.stdout or "").strip()[-400:]
        raise DeployProdError(
            "git_command_failed",
            f"git {' '.join(args[:3])} exited {completed.returncode}: {stderr}",
        )
    return completed


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str | None:
    if not path.is_file() or path.is_symlink():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_blob_sha256(repo: Path, sha: str, rel_path: str) -> str | None:
    res = subprocess.run(
        [
            _git_binary(),
            "-c",
            "gc.auto=0",
            "-c",
            "maintenance.auto=false",
            "show",
            f"{sha}:{rel_path}",
        ],
        cwd=repo,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if res.returncode != 0:
        return None
    return _sha256_bytes(res.stdout)


def _guard_not_dev_preview(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
) -> None:
    resolved = home.expanduser().absolute()
    if resolved.name in FORBIDDEN_DEV_HOME_NAMES:
        raise DeployProdError(
            "dev_preview_home_forbidden",
            f"Refusing to deploy into dev-preview home: {resolved}",
        )
    dev_state = resolved / "dev-preview.json"
    if dev_state.exists() or dev_state.is_symlink():
        raise DeployProdError(
            "dev_preview_home_forbidden",
            f"Refusing to touch dev-preview directory containing {dev_state.name}: {resolved}",
        )
    for label, port in (
        ("web_port", web_port),
        ("runtime_port", runtime_port),
        ("gateway_port", gateway_port),
    ):
        if port == FORBIDDEN_DEV_PORT:
            raise DeployProdError(
                "dev_preview_port_forbidden",
                f"Refusing to touch forbidden dev-preview port {FORBIDDEN_DEV_PORT} ({label})",
            )
    service_cfg = resolved / "resident" / "service.json"
    if service_cfg.is_file() and not service_cfg.is_symlink():
        try:
            cfg = json.loads(service_cfg.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cfg = {}
        if isinstance(cfg, dict):
            for key in ("web_port", "runtime_port", "gateway_port"):
                if cfg.get(key) == FORBIDDEN_DEV_PORT:
                    raise DeployProdError(
                        "dev_preview_port_forbidden",
                        f"Home service.json binds forbidden dev-preview port {FORBIDDEN_DEV_PORT} ({key})",
                    )


def _resolve_prev_release(home: Path, explicit_prev: Path | None) -> Path | None:
    if explicit_prev is not None:
        candidate = explicit_prev.expanduser().resolve()
        if not candidate.is_dir():
            raise DeployProdError(
                "prev_release_missing",
                f"Previous release directory not found: {candidate}",
            )
        return candidate
    current_link = home.expanduser().absolute() / "current"
    if current_link.is_symlink():
        try:
            return current_link.resolve(strict=True)
        except OSError:
            return None
    return None


def _read_release_meta(release_dir: Path | None) -> dict[str, Any]:
    if release_dir is None:
        return {}
    meta_path = release_dir / RELEASE_META_FILE
    if not meta_path.is_file() or meta_path.is_symlink():
        return {}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _resolve_target_commit(repo: Path, ref: str, *, allow_unpushed: bool) -> str:
    if not repo.is_dir() or not (repo / ".git").exists():
        raise DeployProdError("repo_invalid", f"Not a git repository: {repo}")
    try:
        target_sha = _run_git(
            repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"
        ).stdout.strip()
    except DeployProdError as exc:
        raise DeployProdError("invalid_ref", f"Unable to resolve ref {ref!r} in {repo}") from exc
    if not SHA_RE.fullmatch(target_sha):
        raise DeployProdError("invalid_ref", f"Resolved ref {ref!r} is not a valid commit SHA")

    if not allow_unpushed:
        remotes = _run_git(repo, "remote").stdout.strip()
        if remotes:
            remote_branches = _run_git(
                repo, "branch", "-r", "--contains", target_sha
            ).stdout.strip()
            if not remote_branches:
                raise DeployProdError(
                    "revision_not_pushed",
                    f"Commit {target_sha[:12]} is not present on any remote-tracking branch "
                    f"(pass --allow-unpushed to override)",
                )
    return target_sha


def compute_local_delta(
    repo: Path,
    target_sha: str,
    prev_release: Path | None,
) -> dict[str, Any]:
    """Compute read-only local delta metrics between `--prev-release` and `target_sha`."""
    prev_meta = _read_release_meta(prev_release)
    prev_sha = str(prev_meta.get("revision") or "").strip() or None
    if prev_sha and not SHA_RE.fullmatch(prev_sha):
        prev_sha = None

    target_web_lock = _git_blob_sha256(repo, target_sha, WEB_LOCK_REL)
    target_shell_lock = _git_blob_sha256(repo, target_sha, SHELL_LOCK_REL)

    prev_web_lock = prev_meta.get("web_lock_sha256")
    if not prev_web_lock and prev_release is not None:
        prev_web_lock = _sha256_file(prev_release / WEB_LOCK_REL)
    prev_shell_lock = (
        _sha256_file(prev_release / SHELL_LOCK_REL) if prev_release is not None else None
    )

    changed_files: list[str] = []
    delta_computed = False
    if prev_sha:
        check_prev = _run_git(repo, "cat-file", "-e", f"{prev_sha}^{{commit}}", check=False)
        if check_prev.returncode == 0:
            diff_res = _run_git(
                repo, "diff", "--name-status", f"{prev_sha}..{target_sha}", check=False
            )
            if diff_res.returncode == 0:
                changed_files = [
                    line.strip() for line in diff_res.stdout.splitlines() if line.strip()
                ]
                delta_computed = True

    repo_dirty_count = len(
        [
            line
            for line in _run_git(
                repo, "status", "--porcelain=v1", "--untracked-files=all", check=False
            ).stdout.splitlines()
            if line.strip()
        ]
    )

    web_lock_unchanged = bool(
        prev_web_lock and target_web_lock and prev_web_lock == target_web_lock
    )
    shell_lock_unchanged = bool(
        prev_shell_lock and target_shell_lock and prev_shell_lock == target_shell_lock
    )

    return {
        "prev_release": str(prev_release) if prev_release else None,
        "prev_revision": prev_sha,
        "target_revision": target_sha,
        "same_revision": bool(prev_sha and prev_sha == target_sha),
        "delta_computed": delta_computed,
        "changed_file_count": len(changed_files),
        "changed_files_sample": changed_files[:50],
        "web_lock_sha256": target_web_lock,
        "web_lock_unchanged": web_lock_unchanged,
        "shell_lock_unchanged": shell_lock_unchanged,
        "fast_reuse_eligible": web_lock_unchanged,
        "repo_dirty_entries_untouched": repo_dirty_count,
    }


def stage_clean_local_packed_repo(
    repo: Path,
    target_sha: str,
    staging_root: Path,
) -> tuple[Path, dict[str, Any]]:
    """Pack `target_sha` locally with zero network and materialize a clean Git repo.

    Uses `git bundle create` from `--repo` (read-only) so dirty working-tree files
    in `--repo` are never copied, modified, or staged.
    """
    bundle_path = staging_root / f"delta-{target_sha[:12]}.bundle"
    staged_repo = staging_root / f"src-{target_sha[:12]}"
    staged_repo.mkdir(parents=True, exist_ok=True)
    os.chmod(staged_repo, 0o700)

    # Create a single-commit-history packed bundle at a synthetic local ref in zero-network mode.
    # git bundle create accepts a ref or HEAD; to avoid mutating `--repo` refs, pass a range
    # or temporary ref-free rev? git bundle requires a refname, so use a lightweight local clone
    # with `--local --no-checkout` OR resolve an existing ref pointing at target_sha.
    bundle_bytes = 0
    stage_method = "local_packed_bundle"
    matching_refs = [
        line.strip()
        for line in _run_git(
            repo,
            "for-each-ref",
            "--points-at",
            target_sha,
            "--format=%(refname)",
            check=False,
        ).stdout.splitlines()
        if line.strip()
    ]
    if matching_refs:
        chosen_ref = matching_refs[0]
        _run_git(repo, "bundle", "create", str(bundle_path), chosen_ref, timeout=300)
        bundle_bytes = bundle_path.stat().st_size
        _run_git(staged_repo, "init", "--quiet")
        _run_git(staged_repo, "config", "gc.auto", "0")
        _run_git(staged_repo, "config", "maintenance.auto", "false")
        _run_git(staged_repo, "fetch", "--no-tags", str(bundle_path), chosen_ref, timeout=300)
        _run_git(staged_repo, "checkout", "--detach", target_sha, timeout=180)
        bundle_path.unlink(missing_ok=True)
    else:
        stage_method = "local_object_clone"
        _run_git(
            staging_root,
            "clone",
            "--local",
            "--no-checkout",
            "--no-hardlinks",
            str(repo),
            str(staged_repo),
            timeout=300,
        )
        _run_git(staged_repo, "config", "gc.auto", "0")
        _run_git(staged_repo, "config", "maintenance.auto", "false")
        _run_git(staged_repo, "checkout", "--detach", target_sha, timeout=180)

    staged_sha = _run_git(staged_repo, "rev-parse", "HEAD").stdout.strip()
    if staged_sha != target_sha:
        raise DeployProdError(
            "staged_sha_mismatch",
            f"Staged HEAD {staged_sha} does not match target {target_sha}",
        )
    dirty_staged = _run_git(
        staged_repo, "status", "--porcelain=v1", "--untracked-files=all"
    ).stdout.strip()
    if dirty_staged:
        raise DeployProdError(
            "staged_repo_dirty",
            "Staged release source unexpectedly contains dirty files",
        )
    return staged_repo, {
        "stage_method": stage_method,
        "bundle_bytes": bundle_bytes,
        "staged_sha": staged_sha,
    }


def deploy_prod(
    *,
    repo: Path,
    ref: str = DEFAULT_REF,
    home: Path = DEFAULT_HOME,
    prev_release: Path | None = None,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
    keep_releases: int = DEFAULT_KEEP_RELEASES,
    wait: bool = False,
    wait_timeout: float | None = None,
    no_launchd: bool = False,
    allow_unpushed: bool = False,
    verify_ci: bool = False,
    smoke_timeout: float = DEFAULT_SMOKE_TIMEOUT,
    dry_run: bool = False,
) -> tuple[dict[str, Any], int]:
    """Execute zero-network local-delta production deploy with post-deploy smoke & auto-rollback."""
    home_resolved = home.expanduser().absolute()
    repo_resolved = repo.expanduser().resolve()

    _guard_not_dev_preview(
        home_resolved,
        web_port=web_port,
        runtime_port=runtime_port,
        gateway_port=gateway_port,
    )

    resolved_prev = _resolve_prev_release(home_resolved, prev_release)
    target_sha = _resolve_target_commit(repo_resolved, ref, allow_unpushed=allow_unpushed)
    delta = compute_local_delta(repo_resolved, target_sha, resolved_prev)

    if dry_run:
        return (
            {
                "ok": True,
                "status": "dry_run",
                "dry_run": True,
                "zero_network": True,
                "repo": str(repo_resolved),
                "ref": ref,
                "home": str(home_resolved),
                "target_revision": target_sha,
                "delta": delta,
                "guards": {
                    "dev_preview_18088_isolated": True,
                    "repo_working_tree_untouched": True,
                },
                "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
            },
            0,
        )

    from research_workbench_entrypoint.resident import deploy as resident_deploy

    with tempfile.TemporaryDirectory(prefix="rwb-prod-stage-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        os.chmod(tmp_path, 0o700)
        staged_repo, stage_info = stage_clean_local_packed_repo(repo_resolved, target_sha, tmp_path)
        log.info(
            "deploy_prod_staged method=%s revision=%s bundle_bytes=%d dirty_repo_untouched=%d",
            stage_info["stage_method"],
            target_sha[:12],
            stage_info["bundle_bytes"],
            delta["repo_dirty_entries_untouched"],
        )

        # Notice: pushed status was already enforced on `--repo` above unless allow_unpushed=True;
        # the isolated zero-network staged repo has no remote branches, so pass allow_unpushed=True.
        try:
            result, rc = resident_deploy.deploy(
                home_resolved,
                source=staged_repo,
                ref=target_sha,
                web_port=web_port,
                runtime_port=runtime_port,
                gateway_port=gateway_port,
                no_launchd=no_launchd,
                verify_ci=verify_ci,
                allow_unpushed=True,
                wait=wait,
                wait_timeout=wait_timeout,
                keep_releases=keep_releases,
            )
        except resident_deploy.UpdateBlocked as exc:
            raise DeployProdError(
                str(exc),
                f"Resident deploy blocked: {exc}",
                details={"target_revision": target_sha, "delta": delta},
            ) from exc

    if not result.get("ok"):
        return (
            {
                **result,
                "zero_network": True,
                "stage": stage_info,
                "delta": delta,
            },
            rc,
        )

    # Post-deploy live smoke verification (runs even on unchanged or when live_smoke absent)
    smoke_result = result.get("live_smoke")
    if not isinstance(smoke_result, dict) or not smoke_result.get("ok"):
        effective_port = web_port or resident_deploy.DEFAULT_WEB_PORT
        service_cfg_path = home_resolved / "resident" / resident_deploy.SERVICE_CONFIG_FILE
        if web_port is None and service_cfg_path.is_file() and not service_cfg_path.is_symlink():
            try:
                cfg = json.loads(service_cfg_path.read_text(encoding="utf-8"))
                if isinstance(cfg, dict) and isinstance(cfg.get("web_port"), int):
                    effective_port = int(cfg["web_port"])
            except (OSError, json.JSONDecodeError):
                pass
        try:
            smoke_result = resident_deploy._verify_deployed_live_smoke(
                f"http://127.0.0.1:{effective_port}",
                target_sha,
                timeout=smoke_timeout,
            )
        except (resident_deploy.UpdateBlocked, OSError, RuntimeError, ValueError) as smoke_exc:
            log.error(
                "deploy_prod_post_smoke_failed revision=%s error=%s — triggering rollback",
                target_sha[:12],
                smoke_exc,
            )
            rollback_payload: dict[str, Any]
            try:
                rollback_payload, rollback_rc = resident_deploy.rollback(
                    home_resolved,
                    web_port=web_port,
                    runtime_port=runtime_port,
                    gateway_port=gateway_port,
                    no_launchd=no_launchd,
                    wait=wait,
                    wait_timeout=wait_timeout,
                )
            except (resident_deploy.UpdateBlocked, OSError, RuntimeError, ValueError) as rb_exc:
                raise DeployProdError(
                    "post_deploy_smoke_and_rollback_failed",
                    f"Post-deploy smoke failed ({smoke_exc}) and rollback failed ({rb_exc})",
                    details={"target_revision": target_sha},
                ) from rb_exc
            return (
                {
                    "ok": False,
                    "status": "rolled_back",
                    "reason": str(smoke_exc),
                    "target_revision": target_sha,
                    "rollback": rollback_payload,
                    "rollback_rc": rollback_rc,
                    "zero_network": True,
                    "stage": stage_info,
                    "delta": delta,
                },
                1,
            )

    return (
        {
            **result,
            "live_smoke": smoke_result,
            "zero_network": True,
            "stage": stage_info,
            "delta": delta,
            "guards": {
                "dev_preview_18088_isolated": True,
                "repo_working_tree_untouched": True,
            },
        },
        rc,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Zero-network local-packed-delta production release staging & deploy CLI "
            "(invokes resident/deploy.py with post-deploy smoke & auto-rollback)."
        )
    )
    parser.add_argument(
        "--prev-release",
        type=Path,
        default=None,
        help="Previous release directory for local delta analysis (default: <home>/current).",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=REPO_ROOT,
        help="Local Git repository to read target commit objects from (working tree is never modified).",
    )
    parser.add_argument(
        "--ref",
        default=DEFAULT_REF,
        help=f"Git ref or commit SHA to stage & deploy (default: {DEFAULT_REF}).",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=DEFAULT_HOME,
        help=f"Production resident home directory (default: {DEFAULT_HOME}).",
    )
    parser.add_argument(
        "--web-port", type=int, default=None, help="Override Web port (18088 forbidden)."
    )
    parser.add_argument("--runtime-port", type=int, default=None, help="Override runtime port.")
    parser.add_argument("--gateway-port", type=int, default=None, help="Override gateway port.")
    parser.add_argument(
        "--keep-releases",
        type=int,
        default=DEFAULT_KEEP_RELEASES,
        help=f"Number of immutable release slots to retain (default: {DEFAULT_KEEP_RELEASES}).",
    )
    parser.add_argument(
        "--wait", action="store_true", help="Wait for resident idle window before cutover."
    )
    parser.add_argument("--wait-timeout", type=float, default=None, help="Max idle wait seconds.")
    parser.add_argument(
        "--no-launchd", action="store_true", help="Skip macOS launchd gateway management."
    )
    parser.add_argument(
        "--allow-unpushed",
        action="store_true",
        help="Allow deploying a local commit not yet present on any remote-tracking branch.",
    )
    parser.add_argument(
        "--verify-ci", action="store_true", help="Require passing CI for target commit."
    )
    parser.add_argument(
        "--smoke-timeout",
        type=float,
        default=DEFAULT_SMOKE_TIMEOUT,
        help=f"Post-deploy live HTTP smoke timeout in seconds (default: {DEFAULT_SMOKE_TIMEOUT}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute local delta and verify safety guards without mutating disk or restarting services.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        payload, rc = deploy_prod(
            repo=args.repo,
            ref=args.ref,
            home=args.home,
            prev_release=args.prev_release,
            web_port=args.web_port,
            runtime_port=args.runtime_port,
            gateway_port=args.gateway_port,
            keep_releases=args.keep_releases,
            wait=args.wait,
            wait_timeout=args.wait_timeout,
            no_launchd=args.no_launchd,
            allow_unpushed=args.allow_unpushed,
            verify_ci=args.verify_ci,
            smoke_timeout=args.smoke_timeout,
            dry_run=args.dry_run,
        )
    except DeployProdError as exc:
        err_payload = {
            "ok": False,
            "status": "blocked",
            "error_code": exc.code,
            "error": exc.message,
            **({"details": exc.details} if exc.details else {}),
        }
        if args.as_json:
            print(json.dumps(err_payload, ensure_ascii=False, sort_keys=True))
        else:
            print(f"ERROR [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        if payload.get("dry_run"):
            delta = payload.get("delta") or {}
            print(
                f"DRY-RUN target={payload['target_revision'][:12]} "
                f"prev={str(delta.get('prev_revision') or 'none')[:12]} "
                f"changed={delta.get('changed_file_count', 0)} "
                f"fast_reuse={delta.get('fast_reuse_eligible')} "
                f"dirty_untouched={delta.get('repo_dirty_entries_untouched', 0)}"
            )
        elif payload.get("ok"):
            print(
                f"DEPLOYED revision={str(payload.get('revision') or '')[:12]} "
                f"slot={payload.get('slot')} mode={payload.get('install_mode')}"
            )
        else:
            print(
                f"STATUS={payload.get('status')} reason={payload.get('reason')}",
                file=sys.stderr,
            )
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
