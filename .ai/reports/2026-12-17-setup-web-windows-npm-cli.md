# 2026-12-17 Setup Web Windows `npm.cmd` 解析修复

Product-Progress: not-required — 修复 `scripts/setup_web.py` 在 Windows 上安装 `hot`/`ai_news` 依赖时把 `npm.cmd` 传给 `node.exe` 的兼容缺陷，无产品界面或公开 API 变更。

- **背景与实测证据**：GitHub `windows-2022` CI（[run 49991657520](https://github.com/Leon-Huang001208/ResearchWorkbench/actions/runs/49991657520)，`61bc2a82`）在 PR #484 修复 `fcntl` 后已完整通过 90 个 Python 锁依赖、`import app.research_web.main` 与固定 DSH 构建（355 客户端资产），仅在 `install_hot_dependencies` 因把 `npm.cmd` 直接作为 JS 传给 `node.exe` 报 `SyntaxError: Unexpected token ':'`（`hot_dependency_install_failed`）；同文件 `install_ai_news_dependencies` 存在相同写法，而 `build_qa_assets`/`build_shell_assets` 已有 `.cmd/.bat/.ps1 → npm-cli.js` 解包逻辑。
- **核心改动**：
  - `scripts/setup_web.py` 抽取统一辅助方法 `_npm_cli_executable(missing_code)`，由 `install_hot_dependencies`、`build_qa_assets`、`build_shell_assets` 与 `install_ai_news_dependencies` 共用；缺失时按原错误码失败关闭。
  - `tests/research_web/test_setup_web.py` 新增 `test_hot_and_ai_news_resolve_windows_npm_cmd_to_npm_cli_js`，验证 Windows `npm.cmd` 解包与 `npm-cli.js` 缺失 fail-closed。
  - 更新 `docs/research-web-platform-support.md` 记录 `49991657520` 实测进展。
- **验证证据**：`pytest tests/research_web/test_setup_web.py -k "npm or hot or ai_news or qa_assets or shell_assets or pip_index_url"` 5 passed（及全部 115 项非代理依赖用例通过），`ruff`/`black`/`isort`/`generate_py_file_index --check`/`check_layer_boundaries`/`check_doc_health --enforce-ratchet`/`check_documentation_governance`/`.agents/project-constraints` 全部 0 违规。
- **未验证项**：修复后新 SHA 的 `windows-2022` CI 复验待合入 `master` 后按用户授权触发。

## 结构复核

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","diagrams":[],"reason":"仅在 scripts/setup_web.py 内抽取 _npm_cli_executable() 复用既有 qa/shell 的 Windows npm.cmd→npm-cli.js 解析逻辑到 hot 与 ai_news 依赖安装，双运行时拓扑、依赖锁与安全边界均保持不变。"} -->
