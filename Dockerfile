# syntax=docker/dockerfile:1
ARG NODE_IMAGE=node:24.19.0-bookworm-slim
ARG PYTHON_IMAGE=python:3.12.13-slim-bookworm
FROM ${NODE_IMAGE} AS node-runtime

FROM node-runtime AS shell-builder
WORKDIR /opt/rwb/app/research_web/ui_frontend
COPY app/research_web/ui_frontend/package.json app/research_web/ui_frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund && rm -rf /root/.npm
COPY app/research_web/ui_frontend ./
RUN npm --ignore-scripts run build -- --outDir /opt/rwb/shell-dist

FROM ${PYTHON_IMAGE} AS python-builder
WORKDIR /opt/rwb
ENV VIRTUAL_ENV=/opt/rwb/venv \
    PATH=/opt/rwb/venv/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
COPY requirements/web.lock requirements/web.lock
RUN python -m venv /opt/rwb/venv \
    && python -m pip install --require-hashes -r requirements/web.lock \
    && python -m pip check
COPY pyproject.toml ./
COPY app/__init__.py app/__init__.py
COPY app/research_web app/research_web
COPY --from=shell-builder /opt/rwb/shell-dist app/research_web/ui/shell-dist
COPY app/cli app/cli
COPY core/__init__.py core/__init__.py
COPY core/settings core/settings
COPY core/observability core/observability
COPY core/asset_registry.py core/lake_common.py core/roe_history.py core/units.py core/
COPY research_workbench_entrypoint research_workbench_entrypoint
COPY runtimes/__init__.py runtimes/research_web.json runtimes/
COPY vendor/cjpy vendor/cjpy
COPY scripts/setup_web.py scripts/setup_web.py
COPY docker/entrypoint.sh docker/supervisor.py docker/healthcheck.py docker/
RUN python - <<'PY'
import json
from pathlib import Path
from app.research_web.shell_assets import (
    SHELL_ASSET_PATH,
    SHELL_FRONTEND,
    SHELL_MANIFEST,
    shell_build_manifest,
)

component = Path('app/research_web')
shell_assets = component / SHELL_ASSET_PATH
(shell_assets / SHELL_MANIFEST).write_text(json.dumps(shell_build_manifest(component / SHELL_FRONTEND, shell_assets)), encoding='utf-8')
PY
RUN python -c 'from pathlib import Path; from scripts.setup_web import SetupWebInstaller; SetupWebInstaller(project_root=Path.cwd(), data_home=Path("/tmp/rwb-build")).verify_cjpy_bundle()' \
    && python -m pip install --no-build-isolation --no-deps . \
    && python -m pip install --no-index --no-deps vendor/cjpy/0.5.2/cjpy-0.5.2-py3-none-any.whl \
    && rm -r app/research_web/ui_frontend \
    && rm -rf /tmp/rwb-build build *.egg-info \
    && find /opt/rwb/venv -type d -name '__pycache__' -exec rm -rf {} + \
    && find /opt/rwb/venv -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete

FROM ${PYTHON_IMAGE} AS runtime
RUN sed -i 's@http://deb.debian.org/@https://deb.debian.org/@g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends git ca-certificates libstdc++6 libgomp1 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/* \
    && groupadd --gid 10001 rwb \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin rwb \
    && install -d -m 700 -o rwb -g rwb /data/research-web /state /run/rwb-secrets
WORKDIR /opt/rwb
ENV HOME=/home/rwb \
    VIRTUAL_ENV=/opt/rwb/venv \
    PATH=/opt/rwb/venv/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    NODE_ENV=production \
    RWB_DATA_ROOT=/data/research-web \
    RWB_RUNTIME_STATE=/state/runtime \
    RESEARCH_CREDENTIAL_HOME=/run/rwb-secrets/private \
    LOG_DIR=/state/logs \
    OBJECT_STORAGE_PATH=/data/research-web/objects \
    PDF_MARKDOWN_DIR=/data/research-web/markdown \
    PDF_RAW_TEXT_DIR=/data/research-web/raw_text \
    RESEARCH_RUN_MODE=web-prod
LABEL org.opencontainers.image.title="Research Workbench Web" \
      org.opencontainers.image.description="Multi-stage non-root Research Workbench web runtime" \
      org.opencontainers.image.vendor="Research Workbench" \
      io.research-workbench.runtime="docker" \
      io.research-workbench.model-credentials="aes-gcm-v1"
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node-runtime /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
COPY --from=python-builder /opt/rwb/venv /opt/rwb/venv
COPY --from=python-builder /opt/rwb/app /opt/rwb/app
COPY --from=python-builder /opt/rwb/core /opt/rwb/core
COPY --from=python-builder /opt/rwb/research_workbench_entrypoint /opt/rwb/research_workbench_entrypoint
COPY --from=python-builder /opt/rwb/runtimes /opt/rwb/runtimes
COPY --from=python-builder --chmod=755 /opt/rwb/docker/entrypoint.sh /opt/rwb/docker/entrypoint.sh
COPY --from=python-builder /opt/rwb/docker/supervisor.py /opt/rwb/docker/supervisor.py
COPY --from=python-builder /opt/rwb/docker/healthcheck.py /opt/rwb/docker/healthcheck.py
COPY --from=python-builder /opt/rwb/pyproject.toml /opt/rwb/pyproject.toml
COPY outputs/research-web-architecture /opt/rwb/outputs/research-web-architecture
COPY docker/credential_probe.mjs /opt/rwb/docker/credential_probe.mjs
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
USER rwb
RUN python -I - <<'PY'
import importlib
import os
import sys
import tempfile
from pathlib import Path

root = Path('/opt/rwb')
assert os.geteuid() == 10001 and os.getegid() == 10001, (os.geteuid(), os.getegid())
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as temporary:
    for key in ('LOG_DIR', 'OBJECT_STORAGE_PATH', 'PDF_MARKDOWN_DIR', 'PDF_RAW_TEXT_DIR'):
        os.environ[key] = str(Path(temporary) / key)
    for name in ('app.research_web.main', 'app.cli.main',
                 'docker.supervisor', 'docker.healthcheck',
                 'app.research_web.datahub.ifind_client.http_client'):
        module = importlib.import_module(name)
        assert Path(module.__file__).is_relative_to(root / name.split('.')[0]), name
    from app.research_web.shell_assets import shell_assets_root
    assert shell_assets_root(root / 'app/research_web') is not None
    print('docker_final_image_import_smoke_passed')
PY
VOLUME ["/data/research-web", "/state", "/run/rwb-secrets"]
EXPOSE 8088
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=3 CMD ["/opt/rwb/venv/bin/python", "/opt/rwb/docker/healthcheck.py"]
ENTRYPOINT ["/opt/rwb/docker/entrypoint.sh"]
