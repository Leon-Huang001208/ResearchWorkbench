# 2026-12-16 Phase 7 Auth 2: 废弃依赖清理与隐式依赖分类

Product-Progress: not-required — 清理 `pyproject.toml` 零导入废弃依赖并细化依赖卫生审计分类，无用户可见产品界面变更。

- **宿主平台与任务类型**：macOS 依赖与安装契约治理（用户 2026-12-16 明确授权「授权 123」）。
- **核心改动**：
  - 从 `pyproject.toml` `[project.dependencies]` 移除经全仓核验零导入的 3 个废弃依赖：`jinja2>=3.1.0`、`pgvector>=0.2.0`、`python-json-logger>=2.0.0`（同步消除 `logging` 重复栈，统一保留 `structlog` + 标准库 `logging`）。
  - 核验 `requirements/web.in` 全部 33 项均为真实运行/构建必需依赖（`hatchling` 供 PEP 517 `--no-build-isolation`、`python-multipart` 供 FastAPI `UploadFile`、`appscript` 供 macOS `xlwings`、`urllib3` 供 `setup_web.py:686` 显式校验、`click`/`matplotlib` 供 `app/cli` 与沙箱报告），保持 `requirements/web.in` 与 `requirements/web.lock` 不变。
  - 在 `scripts/check_dependency_hygiene.py` 中新增 `implicitRuntimeOrBuildDeps` 分类，使 `zeroImportDeclared` 收敛至 `0` 项，并同步更新 `tests/unit/test_dependency_hygiene.py`。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收为 `NOT_RUN`。

## 结构复核

<!-- architecture-review {"group":"web-bootstrap","structure":"unchanged","diagrams":[],"reason":"仅从 pyproject.toml 移除三项零导入废弃依赖并完善依赖卫生分类，保持 requirements/web.in、requirements/web.lock 与安装启动链路不变。"} -->
