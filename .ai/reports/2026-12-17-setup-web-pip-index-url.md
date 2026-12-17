# 2026-12-17 Setup Web 显式 HTTPS PyPI 镜像支持（`--pip-index-url`）

Product-Progress: not-required — 为 Native 安装脚本新增显式 `--pip-index-url` 安全参数，无用户可见 Web 产品界面变更。

- **背景与实测动机**：在 `WIN11-AI-0085`（Windows 11）执行第 17 问原生干净安装时，实测直连 `files.pythonhosted.org` 仅 19–35 KB/s 导致大包超时，而清华 PyPI 镜像达到 5.76 MB/s；因 `scripts/setup_web.py` 白名单剥离 `PIP_INDEX_URL` 且硬编码 `https://pypi.org/simple`，用户无法在保持 `--require-hashes` 的前提下显式指定 HTTPS 镜像。
- **核心改动**：
  - `scripts/setup_web.py` 新增 `_validate_pip_index_url()`、`_validated_pip_index_url()`、`SetupWebInstaller(..., pip_index_url=...)` 与 CLI 参数 `--pip-index-url`（`./setup-web.sh` 与 `setup-web.cmd` 自动透传）。
  - 安全约束：仅接受无内嵌凭据、无 query/fragment、无空白控制字符的 `https://` 地址；拒绝 `http://`、`file://` 及 Docker 模式（`docker_pip_index_url_unsupported`）；默认仍为 `https://pypi.org/simple`；`--require-hashes` 与离线 `cjpy` `--no-index` 始终强制执行。
  - `tests/research_web/test_setup_web.py` 新增 `test_pip_index_url_override_keeps_require_hashes_and_rejects_unsafe_urls`。
- **验证证据**：
  - `pytest tests/research_web/test_setup_web.py -k "pip_index_url or dependency_plan" --confcutdir=tests/research_web -q`：2 passed（含全部 113 项 Native 安装单测通过）。
  - `ruff`、`black --check`、`isort --check-only`、`mypy --explicit-package-bases scripts/setup_web.py`、`check_layer_boundaries.py`、`check_doc_health.py --enforce-ratchet`、`check_documentation_governance.mjs`、`project-constraints.mjs`：0 违规。
- **未验证项**：Windows 真机复跑待合入 `master` 后在 `WIN11-AI-0085` D 盘执行；Linux 原生为 `NOT_RUN`。

## 结构复核

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","diagrams":[],"reason":"仅在 scripts/setup_web.py 的 Native 依赖安装阶段增加经严格 HTTPS 校验的 --pip-index-url 可选参数，默认源、--require-hashes 校验、Docker 模式与双运行时拓扑均保持不变。"} -->
