"""Import only the source inputs actually selected for the container image."""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def test_final_image_python_source_closure_imports_without_checkout_fallback(tmp_path):
    stage = tmp_path / "image"
    stage.mkdir()
    builder = (
        (PROJECT / "Dockerfile")
        .read_text()
        .split("FROM ${PYTHON_IMAGE} AS python-builder\n", 1)[1]
        .split("FROM ${PYTHON_IMAGE} AS runtime", 1)[0]
    )
    for line in builder.splitlines():
        if not line.startswith("COPY "):
            continue
        parts = shlex.split(line)[1:]
        for name in parts[:-1]:
            if not name.startswith(
                ("app/", "core/", "data_layer/", "runtimes/", "research_workbench_entrypoint")
            ):
                continue
            source = PROJECT / name
            target = stage / (parts[-1] if len(parts) == 2 else str(Path(parts[-1]) / source.name))
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(source, target)
    code = """
import importlib.abc, importlib.machinery, pathlib, sys
root = pathlib.Path(sys.argv[1])
class ImageOnly(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'app', 'core', 'data_layer', 'runtimes', 'research_workbench_entrypoint'}:
            spec = importlib.machinery.PathFinder.find_spec(fullname, path or [str(root)])
            if spec is None or (spec.origin and not pathlib.Path(spec.origin).is_relative_to(root)):
                raise ModuleNotFoundError('image_module_missing: ' + fullname)
            return spec
sys.meta_path.insert(0, ImageOnly())
import app.research_web.main
import app.cli.main
from app.research_web.datahub.ifind_client.http_client import IFinDHTTPClient
print('image_import_smoke_passed')
"""
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "RESEARCH_RUN_MODE": "web-prod",
        "LOG_DIR": str(tmp_path / "logs"),
        "OBJECT_STORAGE_PATH": str(tmp_path / "objects"),
        "PDF_MARKDOWN_DIR": str(tmp_path / "markdown"),
        "PDF_RAW_TEXT_DIR": str(tmp_path / "raw"),
    }
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, str(stage)],
        cwd=stage,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "image_import_smoke_passed" in result.stdout


def test_prod_docker_compose_template_hardening_contract():
    import yaml

    compose_path = PROJECT / "deploy" / "docker-compose.prod.yml"
    assert compose_path.is_file(), "deploy/docker-compose.prod.yml must exist"
    raw = compose_path.read_text(encoding="utf-8")
    doc = yaml.safe_load(raw)
    assert isinstance(doc, dict)
    services = doc.get("services")
    assert isinstance(services, dict) and "research-web" in services
    svc = services["research-web"]

    # Restart policy & non-root / read-only hardening
    assert svc["restart"] == "unless-stopped"
    assert svc["user"] == "10001:10001"
    assert svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in svc["security_opt"]
    assert svc.get("privileged") is None

    # Resource bounds (memory & PID limits)
    assert svc.get("mem_limit")
    assert svc.get("pids_limit")

    # Loopback-only publication
    ports = svc.get("ports") or []
    assert len(ports) == 1 and str(ports[0]).startswith("127.0.0.1:")

    # Healthcheck wired to container healthcheck.py
    hc = svc.get("healthcheck")
    assert isinstance(hc, dict)
    assert "/opt/rwb/docker/healthcheck.py" in " ".join(str(x) for x in hc.get("test", []))
    assert hc.get("interval") and hc.get("timeout") and hc.get("retries") and hc.get("start_period")

    # Named volumes for /data and /backups declared at top level
    declared_volumes = set((doc.get("volumes") or {}).keys())
    mounts = [str(v) for v in (svc.get("volumes") or [])]
    data_mount = next((m for m in mounts if m.endswith(":/data")), None)
    backup_mount = next((m for m in mounts if m.endswith(":/backups")), None)
    assert data_mount is not None, f"expected named volume mounted at /data, got {mounts}"
    assert backup_mount is not None, f"expected named volume mounted at /backups, got {mounts}"
    assert data_mount.split(":", 1)[0] in declared_volumes
    assert backup_mount.split(":", 1)[0] in declared_volumes

    # Non-root/read-only guidance documented and no hardcoded secrets
    assert "read_only" in raw and "10001" in raw
    for forbidden in ("API_KEY=", "PASSWORD=", "SECRET_KEY=", "TOKEN="):
        assert forbidden not in raw
