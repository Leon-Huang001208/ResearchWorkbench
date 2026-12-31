"""Toolchain discovery, cache reuse, and hardened git clone helpers for resident deploy."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


def _facade():
    module = sys.modules.get(f"{__package__}.deploy")
    if module is not None:
        return module
    from . import deploy

    return deploy


def _discover_python312(preferred: Path | None = None) -> Path:
    _m = _facade()
    expected = (_m.RUNTIME_CONTRACT.python_major, _m.RUNTIME_CONTRACT.python_minor)
    candidates: list[Path] = []
    if preferred is not None:
        candidates.append(preferred)
    env_py = os.environ.get("RESEARCH_PYTHON_BINARY")
    if env_py:
        candidates.append(Path(env_py).expanduser())
    if sys.version_info[:2] == expected:
        candidates.append(Path(sys.executable))
    which_312 = shutil.which(f"python{expected[0]}.{expected[1]}")
    if which_312:
        candidates.append(Path(which_312))
    candidates.extend(
        [
            Path(f"/opt/homebrew/bin/python{expected[0]}.{expected[1]}"),
            Path(
                f"/opt/homebrew/opt/python@{expected[0]}.{expected[1]}/bin/python{expected[0]}.{expected[1]}"
            ),
            Path(f"/usr/local/bin/python{expected[0]}.{expected[1]}"),
            Path(
                f"/Library/Frameworks/Python.framework/Versions/{expected[0]}.{expected[1]}/bin/python3"
            ),
        ]
    )
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = Path(os.path.abspath(candidate))
        if resolved in seen:
            continue
        seen.add(resolved)
        version = _m._command_version(candidate)
        if not version:
            continue
        match = re.search(r"(?<!\d)(\d+)\.(\d+)", version)
        if match and (int(match.group(1)), int(match.group(2))) == expected:
            return candidate
    raise _m.UpdateBlocked("resident_python_missing")


def _discover_node24(home: Path, service_cfg: dict[str, Any] | None = None) -> Path:
    _m = _facade()
    candidates: list[Path] = []
    env_node = os.environ.get("RESEARCH_NODE_BINARY")
    if env_node:
        candidates.append(Path(env_node).expanduser())
    if service_cfg and isinstance(service_cfg.get("node"), str) and service_cfg["node"]:
        candidates.append(Path(service_cfg["node"]).expanduser())
    candidates.append(
        _m.Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
    )
    for base in (home,):
        toolchain = base / "toolchain"
        if toolchain.is_dir():
            for entry in sorted(toolchain.glob("node-v24.*"), reverse=True):
                candidates.append(entry / "bin/node")
    which_node = shutil.which("node")
    if which_node:
        candidates.append(Path(which_node))
    real_home = _m._resolve_real_user_home()
    if real_home is not None:
        real_toolchain = real_home / ".research-workbench/toolchain"
        if real_toolchain.is_dir():
            for entry in sorted(real_toolchain.glob("node-v24.*"), reverse=True):
                candidates.append(entry / "bin/node")
        candidates.append(
            real_home / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
        )
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        version = _m._command_version(resolved)
        if version and _m.node_version_issue(version) is None:
            return resolved
    raise _m.UpdateBlocked("resident_node_missing")


def _copy_dir_fast(src: Path, dst: Path) -> None:
    _m = _facade()
    if dst.exists() or dst.is_symlink():
        raise _m.UpdateBlocked("resident_staging_collision")
    if sys.platform == "darwin":
        completed = _m.subprocess.run(
            ["/bin/cp", "-cR", str(src), str(dst)],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        if completed.returncode == 0:
            return
        if dst.exists() or dst.is_symlink():
            shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, symlinks=True)


def _plain_file_sha256(path: Path) -> str | None:
    _m = _facade()
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return None
    try:
        return _m._sha256_file(path)
    except OSError:
        return None


def _shell_node_modules_cache_root(home: Path) -> Path:
    _m = _facade()
    runtime_dir = home / "runtime"
    _m.private_root(runtime_dir)
    cache_root = runtime_dir / _m.SHELL_NODE_MODULES_CACHE_DIR
    _m.private_root(cache_root)
    return cache_root


def _shell_node_modules_cache_valid(
    cache_entry: Path, *, lock_sha256: str, node_version: str
) -> bool:
    _m = _facade()
    try:
        entry_info = cache_entry.lstat()
        if stat.S_ISLNK(entry_info.st_mode) or not stat.S_ISDIR(entry_info.st_mode):
            return False
        nm_dir = cache_entry / "node_modules"
        nm_info = nm_dir.lstat()
        if stat.S_ISLNK(nm_info.st_mode) or not stat.S_ISDIR(nm_info.st_mode):
            return False
        meta = _m._read_private_json(cache_entry / _m.SHELL_NODE_MODULES_CACHE_META)
    except (OSError, _m.UpdateBlocked):
        return False
    return (
        meta.get("schema_version") == 1
        and meta.get("package_lock_sha256") == lock_sha256
        and meta.get("node_version") == node_version
    )


def _prune_shell_node_modules_caches(
    cache_root: Path,
    *,
    keep_entry: Path,
    keep: int | None = None,
) -> None:
    _m = _facade()
    keep_count = _m.DEFAULT_KEEP_NODE_MODULES_CACHES if keep is None else keep
    try:
        entries = sorted(
            (
                p
                for p in cache_root.iterdir()
                if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")
            ),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
    except OSError:
        return
    kept: set[Path] = {keep_entry.resolve()}
    for entry in entries:
        if len(kept) >= max(keep_count, 1):
            break
        kept.add(entry.resolve())
    for entry in entries:
        if entry.resolve() not in kept:
            shutil.rmtree(entry, ignore_errors=True)


def _store_shell_node_modules_cache(
    cache_root: Path,
    workspace_node_modules: Path,
    *,
    lock_sha256: str,
    node_version: str,
) -> None:
    _m = _facade()
    staging: Path | None = None
    try:
        nm_info = workspace_node_modules.lstat()
        if stat.S_ISLNK(nm_info.st_mode) or not stat.S_ISDIR(nm_info.st_mode):
            return
        target = cache_root / lock_sha256
        if _m._shell_node_modules_cache_valid(
            target, lock_sha256=lock_sha256, node_version=node_version
        ):
            _m._prune_shell_node_modules_caches(cache_root, keep_entry=target)
            return
        staging = cache_root / f".tmp-{lock_sha256[:12]}-{uuid4().hex}"
        staging.mkdir(mode=0o700)
        _m._copy_dir_fast(workspace_node_modules, staging / "node_modules")
        _m._atomic_json(
            staging / _m.SHELL_NODE_MODULES_CACHE_META,
            {
                "schema_version": 1,
                "package_lock_sha256": lock_sha256,
                "node_version": node_version,
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        if target.exists() or target.is_symlink():
            if target.is_symlink() or target.is_file():
                target.unlink(missing_ok=True)
            else:
                shutil.rmtree(target, ignore_errors=True)
        try:
            os.replace(staging, target)
            staging = None
        except OSError:
            if not _m._shell_node_modules_cache_valid(
                target, lock_sha256=lock_sha256, node_version=node_version
            ):
                raise
        _m._prune_shell_node_modules_caches(cache_root, keep_entry=target)
    except Exception as exc:  # noqa: BLE001
        _m.log.warning(
            "resident_shell_node_modules_cache_store_failed lock_sha256=%s error=%s",
            lock_sha256[:12],
            type(exc).__name__,
        )
    finally:
        if staging is not None and (staging.exists() or staging.is_symlink()):
            shutil.rmtree(staging, ignore_errors=True)


def _build_shell_assets_with_cache(
    home: Path,
    slot_resolved: Path,
    installer: Any,
    *,
    node_version: str,
) -> bool:
    """Build shell assets while reusing an isolated node_modules cache keyed by package-lock.json SHA-256."""
    _m = _facade()
    if not hasattr(installer, "build_shell_assets"):
        return False
    orig_run_checked = getattr(installer, "_run_checked", None)
    lock_file = slot_resolved / "app" / "research_web" / "ui_frontend" / "package-lock.json"
    lock_sha256 = _m._plain_file_sha256(lock_file)
    if not callable(orig_run_checked) or not lock_sha256:
        installer.build_shell_assets()
        return False

    cache_root = _m._shell_node_modules_cache_root(home)
    cache_entry = cache_root / lock_sha256
    state: dict[str, Any] = {"reused": False, "ci_call": None}

    def _cached_run_checked(
        command: list[str],
        *,
        cwd: Path,
        failure_code: str,
        timeout: int,
        environment: dict[str, str] | None = None,
    ) -> None:
        workspace = Path(cwd)
        if failure_code == "shell_dependency_install_failed" and "ci" in command:
            state["ci_call"] = (command, workspace, failure_code, timeout, environment)
            workspace_lock_sha = _m._plain_file_sha256(workspace / "package-lock.json")
            if workspace_lock_sha == lock_sha256 and _m._shell_node_modules_cache_valid(
                cache_entry, lock_sha256=lock_sha256, node_version=node_version
            ):
                target_nm = workspace / "node_modules"
                try:
                    _m._copy_dir_fast(cache_entry / "node_modules", target_nm)
                    state["reused"] = True
                    _m.log.info(
                        "resident_shell_node_modules_cache_hit lock_sha256=%s",
                        lock_sha256[:12],
                    )
                    return
                except Exception as exc:  # noqa: BLE001
                    shutil.rmtree(target_nm, ignore_errors=True)
                    _m.log.warning(
                        "resident_shell_node_modules_cache_copy_failed lock_sha256=%s error=%s",
                        lock_sha256[:12],
                        type(exc).__name__,
                    )
            orig_run_checked(
                command,
                cwd=workspace,
                failure_code=failure_code,
                timeout=timeout,
                environment=environment,
            )
            _m._store_shell_node_modules_cache(
                cache_root,
                workspace / "node_modules",
                lock_sha256=lock_sha256,
                node_version=node_version,
            )
            return

        if failure_code == "shell_frontend_build_failed":
            try:
                orig_run_checked(
                    command,
                    cwd=workspace,
                    failure_code=failure_code,
                    timeout=timeout,
                    environment=environment,
                )
                return
            except RuntimeError:
                if not state["reused"] or state["ci_call"] is None:
                    raise
                _m.log.warning(
                    "resident_shell_node_modules_cache_build_fallback lock_sha256=%s",
                    lock_sha256[:12],
                )
                state["reused"] = False
                shutil.rmtree(workspace / "node_modules", ignore_errors=True)
                shutil.rmtree(cache_entry, ignore_errors=True)
                ci_cmd, ci_cwd, ci_fail, ci_timeout, ci_env = state["ci_call"]
                orig_run_checked(
                    ci_cmd,
                    cwd=ci_cwd,
                    failure_code=ci_fail,
                    timeout=ci_timeout,
                    environment=ci_env,
                )
                _m._store_shell_node_modules_cache(
                    cache_root,
                    ci_cwd / "node_modules",
                    lock_sha256=lock_sha256,
                    node_version=node_version,
                )
                orig_run_checked(
                    command,
                    cwd=workspace,
                    failure_code=failure_code,
                    timeout=timeout,
                    environment=environment,
                )
                return

        orig_run_checked(
            command,
            cwd=workspace,
            failure_code=failure_code,
            timeout=timeout,
            environment=environment,
        )

    installer._run_checked = _cached_run_checked
    try:
        installer.build_shell_assets()
    finally:
        installer._run_checked = orig_run_checked
    return bool(state["reused"])


def _rewrite_venv_paths(old_venv: Path, new_venv: Path, new_slot: Path) -> None:
    _m = _facade()
    old_variants = list(dict.fromkeys([str(old_venv), str(old_venv.resolve())]))
    new_venv_str = str(new_venv)
    bin_dir = new_venv / "bin"
    if bin_dir.is_dir():
        for entry in bin_dir.iterdir():
            if entry.is_symlink() or not entry.is_file():
                continue
            raw = entry.read_bytes()
            if not raw.startswith(b"#!"):
                continue
            newline = raw.find(b"\n")
            first_line = raw if newline == -1 else raw[:newline]
            updated_first = first_line
            for old_str in old_variants:
                old_bytes = old_str.encode("utf-8")
                if old_bytes in updated_first:
                    updated_first = updated_first.replace(old_bytes, new_venv_str.encode("utf-8"))
            if updated_first != first_line:
                entry.write_bytes(updated_first + (b"" if newline == -1 else raw[newline:]))
    pyvenv_cfg = new_venv / "pyvenv.cfg"
    if pyvenv_cfg.is_file() and not pyvenv_cfg.is_symlink():
        text = pyvenv_cfg.read_text(encoding="utf-8", errors="replace")
        updated = text
        for old_str in old_variants:
            updated = updated.replace(old_str, new_venv_str)
        if updated != text:
            pyvenv_cfg.write_text(updated, encoding="utf-8")
    marker_path = new_venv / _m.ENVIRONMENT_MARKER
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    marker["project_root_sha256"] = hashlib.sha256(str(new_slot.resolve()).encode()).hexdigest()
    marker["created_at"] = datetime.now(UTC).isoformat()
    marker_path.write_text(
        json.dumps(marker, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _seed_local_caches(home: Path) -> dict[str, str]:
    _m = _facade()
    runtime_dir = home / "runtime"
    _m.private_root(runtime_dir)
    real_home = _m._resolve_real_user_home()
    pip_cache = runtime_dir / "pip-cache"
    if not pip_cache.exists():
        if real_home is not None:
            host_pip = real_home / "Library/Caches/pip"
            if host_pip.is_dir():
                try:
                    _m._copy_dir_fast(host_pip, pip_cache)
                except Exception:  # noqa: BLE001
                    shutil.rmtree(pip_cache, ignore_errors=True)
                    pip_cache.mkdir(mode=0o700, exist_ok=True)
            else:
                pip_cache.mkdir(mode=0o700, exist_ok=True)
        else:
            pip_cache.mkdir(mode=0o700, exist_ok=True)
    if real_home is not None:
        for name in ("npm-cache", "corepack"):
            target = runtime_dir / name
            source = real_home / ".research-workbench/runtime" / name
            if not target.exists() and source.is_dir():
                try:
                    _m._copy_dir_fast(source, target)
                except Exception:  # noqa: BLE001
                    shutil.rmtree(target, ignore_errors=True)
    return {"PIP_CACHE_DIR": str(pip_cache)}


@contextmanager
def _temp_environ(updates: dict[str, str]):
    previous = {key: os.environ.get(key) for key in updates}
    os.environ.update(updates)
    try:
        yield
    finally:
        for key, old in previous.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def _resolve_clone_timeout() -> int:
    _m = _facade()
    raw = os.environ.get(_m.CLONE_TIMEOUT_ENV)
    if raw is None or not raw.strip():
        return int(_m.DEFAULT_CLONE_TIMEOUT)
    try:
        parsed = int(raw.strip())
        if parsed > 0:
            return parsed
    except ValueError:
        pass
    _m.log.warning(
        "resident_clone_timeout_env_invalid env=%s value=%r fallback=%d",
        _m.CLONE_TIMEOUT_ENV,
        raw,
        int(_m.DEFAULT_CLONE_TIMEOUT),
    )
    return int(_m.DEFAULT_CLONE_TIMEOUT)


def _resolve_loose_object_warn_threshold() -> int:
    _m = _facade()
    raw = os.environ.get(_m.LOOSE_OBJECT_WARN_ENV)
    if raw is None or not raw.strip():
        return int(_m.LOOSE_OBJECT_WARN_THRESHOLD)
    try:
        parsed = int(raw.strip())
        if parsed > 0:
            return parsed
    except ValueError:
        pass
    return int(_m.LOOSE_OBJECT_WARN_THRESHOLD)


def _resolve_git_objects_dir(source: Path) -> Path | None:
    dot_git = source / ".git"
    if dot_git.is_dir():
        objects = dot_git / "objects"
        return objects if objects.is_dir() else None
    if dot_git.is_file():
        try:
            text = dot_git.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if text.startswith("gitdir:"):
            raw_dir = text.split(":", 1)[1].strip()
            gitdir = Path(raw_dir)
            if not gitdir.is_absolute():
                gitdir = (source / gitdir).resolve()
            commondir_file = gitdir / "commondir"
            if commondir_file.is_file():
                try:
                    rel = commondir_file.read_text(encoding="utf-8").strip()
                    common = Path(rel)
                    if not common.is_absolute():
                        common = (gitdir / common).resolve()
                    objects = common / "objects"
                    if objects.is_dir():
                        return objects
                except OSError:
                    pass
            objects = gitdir / "objects"
            return objects if objects.is_dir() else None
    return None


def _count_loose_git_objects(source: Path, *, limit: int | None = None) -> int:
    """Count loose objects in `.git/objects/??/*`, stopping early once `limit` is reached."""
    objects_dir = _resolve_git_objects_dir(source)
    if objects_dir is None:
        return 0
    count = 0
    hex_chars = frozenset("0123456789abcdefABCDEF")
    try:
        with os.scandir(objects_dir) as top_iter:
            for entry in top_iter:
                name = entry.name
                if len(name) != 2 or name[0] not in hex_chars or name[1] not in hex_chars:
                    continue
                if not entry.is_dir(follow_symlinks=False):
                    continue
                try:
                    with os.scandir(entry.path) as sub_iter:
                        for _ in sub_iter:
                            count += 1
                            if limit is not None and count >= limit:
                                return count
                except OSError:
                    continue
    except OSError:
        return count
    return count


def _preflight_source_clone_check(source: Path, *, timeout: int) -> int:
    _m = _facade()
    threshold = _m._resolve_loose_object_warn_threshold()
    count = _m._count_loose_git_objects(source, limit=threshold)
    if count >= threshold:
        _m.log.warning(
            "resident_clone_high_loose_objects source=%s loose_objects_at_least=%d threshold=%d timeout_s=%d hint='consider running git gc during maintenance window'",
            source,
            count,
            threshold,
            timeout,
        )
    return count


def _clone_source_slot(source: Path, slot: Path) -> None:
    _m = _facade()
    timeout = _m._resolve_clone_timeout()
    _m._preflight_source_clone_check(source, timeout=timeout)
    try:
        completed = _m.subprocess.run(
            [
                "/usr/bin/git",
                "clone",
                "--no-local",
                "--no-checkout",
                str(source),
                str(slot),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        _m.log.error(
            "resident_clone_timeout source=%s timeout_s=%d",
            source,
            timeout,
        )
        raise _m.UpdateBlocked("resident_clone_timeout") from exc
    if completed.returncode != 0:
        _m.log.error(
            "resident_clone_failed source=%s returncode=%s stderr=%s",
            source,
            completed.returncode,
            (completed.stderr or "")[-500:],
        )
        raise _m.UpdateBlocked("resident_clone_failed")
