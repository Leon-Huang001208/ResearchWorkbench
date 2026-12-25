"""Immutable process commands shared without taking lifecycle ownership.

This module only describes processes; managers own spawning, authentication,
logging under logs/, and error handling at their existing process boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True, slots=True)
class ProcessSpec:
    role: Literal["web"]
    port: int
    command: tuple[str, ...]
    signature: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WebProcessSpecs:
    web: ProcessSpec


def build_process_specs(
    *,
    python: str,
    project_root: Path,
    web_host: str,
    web_port: int,
) -> WebProcessSpecs:
    """Describe the shared Research Web Host process for Native and container supervisors."""
    return WebProcessSpecs(
        web=build_web_process_spec(
            python=python, project_root=project_root, web_host=web_host, web_port=web_port
        ),
    )


def build_web_process_spec(
    *, python: str, project_root: Path, web_host: str, web_port: int
) -> ProcessSpec:
    return ProcessSpec(
        role="web",
        port=web_port,
        command=(
            python,
            "-m",
            "uvicorn",
            "app.research_web.main:app",
            "--app-dir",
            str(project_root),
            "--host",
            web_host,
            "--port",
            str(web_port),
        ),
        signature=("app.research_web.main:app", str(project_root), str(web_port)),
    )
