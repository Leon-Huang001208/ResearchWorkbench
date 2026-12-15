# 第七阶段第四批 · 4H 技术选型、重复依赖与扩展机制治理

本批为 macOS 技术选型与扩展治理（原始第 18 问），基于 `1990d8e8` 在独立工作树实施。严格遵守项目授权边界：**未修改 `pyproject.toml`、`requirements/web.in` 或 `requirements/web.lock`**，未安装或卸载任何包。

Product-Progress: not-required — 纯依赖体检工具与扩展机制边界治理契约，无用户可见产品界面变更。

## 改造内容

1. 新增纯标准库 AST 依赖体检工具 `scripts/check_dependency_hygiene.py`，自动交叉核对 `pyproject.toml`、`requirements/web.in` 与全仓静态及动态 `importlib.import_module` 导入，精准识别零直接导入候选（`python-json-logger`、`pgvector`、`urllib3`）、4 类重复技术栈与仅遗留包引用的重型基础依赖（并排除 `pillow`/`PIL` 与动态加载的 `anthropic` 误报）。
2. 新增扩展机制与技术选型治理权威契约 `docs/architecture/research-web/extension-governance.md`，明确数据源（`datahub/`）、能力/技能/插件（`capabilities/`）、入站/出站 MCP 与运行时的唯一现役入口，冻结 5 套遗留扩展体系。
3. 新增单元测试 `tests/unit/test_dependency_hygiene.py`，在真实仓库与合成仓库上验证死依赖与重复依赖识别。
4. 依赖移除与 `pyproject.toml` 分组迁移清单已记录在 `extension-governance.md`，待用户明确授权后执行并同步刷新锁文件与 macOS 干净安装验证。
