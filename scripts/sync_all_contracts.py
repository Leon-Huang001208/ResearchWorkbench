#!/usr/bin/env python3
"""One-command contract syncer & drift verifier for Research Workbench.

Coordinates the three generated contract artifacts plus the architectural layer
boundary gate in a single deterministic CLI:
  1. `scripts/documentation_center.py` (`--sync` / `--check`)
  2. `scripts/build_research_web_api_atlas.mjs` (build / `--check`)
  3. `scripts/generate_py_file_index.py` (generate / `--check`)
  4. `scripts/check_layer_boundaries.py` (`--project`)

Pure standard-library implementation (zero pydantic / third-party dependencies).
Exits non-zero if any sync or verification step fails or detects drift.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TAIL_LIMIT = 400


@dataclass(frozen=True)
class ContractStep:
    """Single executable step in either the sync or verify phase."""

    name: str
    phase: str
    script_rel: str
    runtime: str  # "python" | "node"
    args_template: tuple[str, ...]


SYNC_STEPS: tuple[ContractStep, ...] = (
    ContractStep(
        name="documentation_center",
        phase="sync",
        script_rel="scripts/documentation_center.py",
        runtime="python",
        args_template=("--sync", "{root}"),
    ),
    ContractStep(
        name="api_atlas",
        phase="sync",
        script_rel="scripts/build_research_web_api_atlas.mjs",
        runtime="node",
        args_template=("{root}",),
    ),
    ContractStep(
        name="py_file_index",
        phase="sync",
        script_rel="scripts/generate_py_file_index.py",
        runtime="python",
        args_template=(),
    ),
)

VERIFY_STEPS: tuple[ContractStep, ...] = (
    ContractStep(
        name="documentation_center",
        phase="verify",
        script_rel="scripts/documentation_center.py",
        runtime="python",
        args_template=("--check", "{root}"),
    ),
    ContractStep(
        name="api_atlas",
        phase="verify",
        script_rel="scripts/build_research_web_api_atlas.mjs",
        runtime="node",
        args_template=("{root}", "--check"),
    ),
    ContractStep(
        name="py_file_index",
        phase="verify",
        script_rel="scripts/generate_py_file_index.py",
        runtime="python",
        args_template=("--check",),
    ),
    ContractStep(
        name="layer_boundaries",
        phase="verify",
        script_rel="scripts/check_layer_boundaries.py",
        runtime="python",
        args_template=("--project", "{root}"),
    ),
)


@dataclass(frozen=True)
class StepResult:
    name: str
    phase: str
    command: list[str]
    returncode: int
    duration_ms: int
    ok: bool
    stdout_tail: str
    stderr_tail: str


@dataclass(frozen=True)
class ContractRunReport:
    mode: str
    project_root: str
    ok: bool
    steps: list[StepResult]


def _tail(text: str, limit: int = TAIL_LIMIT) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return "..." + cleaned[-(limit - 3) :]


def build_command(
    step: ContractStep,
    *,
    root: Path,
    python_executable: str,
    node_executable: str,
) -> list[str]:
    """Resolve the concrete subprocess argv for `step` anchored at `root`."""
    interpreter = python_executable if step.runtime == "python" else node_executable
    script_path = str(root / step.script_rel)
    resolved_args = [arg.format(root=str(root)) for arg in step.args_template]
    return [interpreter, script_path, *resolved_args]


def execute_step(
    step: ContractStep,
    *,
    root: Path,
    python_executable: str,
    node_executable: str,
) -> StepResult:
    """Run one sync/verify step and return a structured `StepResult`."""
    script_file = root / step.script_rel
    command = build_command(
        step,
        root=root,
        python_executable=python_executable,
        node_executable=node_executable,
    )
    started = time.monotonic()
    if not script_file.is_file():
        elapsed_ms = int((time.monotonic() - started) * 1000)
        message = f"missing required contract script: {script_file}"
        log.error(
            "contract_step_missing phase=%s name=%s script=%s",
            step.phase,
            step.name,
            step.script_rel,
        )
        return StepResult(
            name=step.name,
            phase=step.phase,
            command=command,
            returncode=127,
            duration_ms=elapsed_ms,
            ok=False,
            stdout_tail="",
            stderr_tail=message,
        )

    try:
        completed = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        log.error(
            "contract_step_exec_failed phase=%s name=%s error=%s",
            step.phase,
            step.name,
            exc,
        )
        return StepResult(
            name=step.name,
            phase=step.phase,
            command=command,
            returncode=1,
            duration_ms=elapsed_ms,
            ok=False,
            stdout_tail="",
            stderr_tail=str(exc),
        )

    elapsed_ms = int((time.monotonic() - started) * 1000)
    ok = completed.returncode == 0
    if ok:
        log.info(
            "contract_step_passed phase=%s name=%s duration_ms=%s",
            step.phase,
            step.name,
            elapsed_ms,
        )
    else:
        log.warning(
            "contract_step_failed phase=%s name=%s returncode=%s duration_ms=%s",
            step.phase,
            step.name,
            completed.returncode,
            elapsed_ms,
        )
    return StepResult(
        name=step.name,
        phase=step.phase,
        command=command,
        returncode=completed.returncode,
        duration_ms=elapsed_ms,
        ok=ok,
        stdout_tail=_tail(completed.stdout or ""),
        stderr_tail=_tail(completed.stderr or ""),
    )


def run_contracts(
    *,
    mode: str,
    root: Path = PROJECT_ROOT,
    python_executable: str | None = None,
    node_executable: str | None = None,
) -> ContractRunReport:
    """Execute `--check` or `--sync` contract workflow and return the full report."""
    if mode not in {"check", "sync"}:
        raise ValueError(f"Unsupported mode: {mode!r} (expected 'check' or 'sync')")
    resolved_root = root.resolve()
    py_exe = python_executable or sys.executable
    node_exe = node_executable or shutil.which("node") or "node"

    planned: tuple[ContractStep, ...] = (
        (*SYNC_STEPS, *VERIFY_STEPS) if mode == "sync" else VERIFY_STEPS
    )
    results: list[StepResult] = [
        execute_step(
            step,
            root=resolved_root,
            python_executable=py_exe,
            node_executable=node_exe,
        )
        for step in planned
    ]
    return ContractRunReport(
        mode=mode,
        project_root=str(resolved_root),
        ok=all(item.ok for item in results),
        steps=results,
    )


def _format_human_summary(report: ContractRunReport) -> str:
    passed = sum(1 for step in report.steps if step.ok)
    header = (
        f"Contract {report.mode} ({report.project_root}): "
        f"{'PASS' if report.ok else 'FAIL'} ({passed}/{len(report.steps)} steps)"
    )
    lines = [header]
    for step in report.steps:
        status = "OK" if step.ok else f"FAIL(rc={step.returncode})"
        lines.append(f"  - [{step.phase}] {step.name}: {status} ({step.duration_ms}ms)")
        if not step.ok:
            detail = step.stderr_tail or step.stdout_tail
            if detail:
                lines.append(f"      {detail}")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument(
        "--check",
        action="store_true",
        help="Read-only verification of all generated contracts and layer boundaries.",
    )
    mode_group.add_argument(
        "--sync",
        action="store_true",
        help="Regenerate documentation center, API atlas, and py file index, then verify all contracts.",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=PROJECT_ROOT,
        help="Repository root directory (default: repo root).",
    )
    parser.add_argument(
        "--python",
        dest="python_executable",
        default=sys.executable,
        help="Python interpreter used for Python contract scripts.",
    )
    parser.add_argument(
        "--node",
        dest="node_executable",
        default=None,
        help="Node.js binary used for build_research_web_api_atlas.mjs.",
    )
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Emit machine-readable JSON summary to stdout.",
    )
    args = parser.parse_args(argv)

    mode = "sync" if args.sync else "check"
    try:
        report = run_contracts(
            mode=mode,
            root=args.project,
            python_executable=args.python_executable,
            node_executable=args.node_executable,
        )
    except (OSError, ValueError) as exc:
        log.error("sync_all_contracts_aborted mode=%s error=%s", mode, exc)
        sys.stderr.write(f"sync_all_contracts failed: {exc}\n")
        return 2

    if args.emit_json:
        sys.stdout.write(json.dumps(asdict(report), indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(_format_human_summary(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    raise SystemExit(main())
