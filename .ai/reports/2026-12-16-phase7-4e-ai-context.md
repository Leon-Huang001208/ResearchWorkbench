# 第七阶段第四批 · 4E AI Coding 友好性与新会话上下文恢复效率

本批为 macOS 工程效能治理（原始第 11 问），基于 `1990d8e8` 在独立工作树实施。未修改任何运行时代码、CI 工作流或依赖锁。

Product-Progress: not-required — 纯 AI Coding 上下文恢复工具与单页开发导航索引，无用户可见产品界面变更。

## 问题基线

改造前，新会话若直接读取必读启动文档（`AGENTS.md`、`UI_STANDARDS.md`、`docs/ARCHITECTURE.md`、`docs/DEVELOPMENT_MAP.md`、`docs/AGENT_WORKFLOW.md`、`docs/actions-budget.md`、`docs/README.md`），合计需吞吐 **~575 KB**（约 140k–180k tokens）；单文件热点如 `IntelWorkspace.tsx`（15,322 行）、`SettingsWorkbench.tsx`（9,030 行）、`service.py`（4,708 行）易导致盲读挤占上下文。

## 本批改造

1. 新增 `docs/CONTEXT_INDEX.md`（`<6 KB`）：单页聚合必读边界、10 大子系统源码/文档/定点测试速查表与本地快环命令清单，使新会话可在 1 次读取内完成核心上下文恢复。
2. 新增纯标准库 `scripts/context_bootstrap.py`：提供 `--json`（`<8 KB` 机器可读摘要）、`--topic <keyword>`（按域精准切片）与 `--hotspots --top N`（自动列出超大源码/文档热点，提示行范围读取）。
3. 新增单元测试 `tests/unit/test_context_bootstrap.py`，锁定摘要体积上限（`<8 KB`）、主题切片与热点排序契约。
