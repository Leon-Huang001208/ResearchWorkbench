# 第七阶段第四批 · 4F 文档治理与自动维护机制

本批为 macOS 文档治理（原始第 12 问），基于 `1990d8e8` 在独立工作树实施。未修改任何运行时代码、CI 工作流或依赖锁。

Product-Progress: not-required — 纯文档治理分类规则与文档健康防膨胀巡检工具，无用户可见产品界面变更。

## 改造内容

1. **精准分类 `docs/documentation-governance.json`**：
   - 在宽泛兜底规则 `docs/` 之前显式登记 `docs/plans/`（`historical`）、`docs/superpowers/`（`historical`）、`docs/research_manuals/`（`generated`）、`docs/finance-encyclopedia/`（`package-internal`）与 `docs/super-agent/`（`package-internal`），将误标为 `current` 的历史/生成/参考文档移出活跃文档集合（`current` 从 280 份精准收敛至实际现役文档）。
2. **新增文档健康与防膨胀巡检器 `scripts/check_doc_health.py`**：
   - 统计文档治理分布、审计 `docs/` 根目录未进入 `docs/README.md` 的文档清单，并对 `AGENTS.md`、`UI_STANDARDS.md`、`docs/ARCHITECTURE.md`、`docs/DEVELOPMENT_MAP.md`、`docs/AGENT_WORKFLOW.md`、`docs/actions-budget.md` 设置字节棘轮上限（`--enforce-ratchet` 超限时 fail-closed）。
3. **测试**：新增 `tests/unit/test_doc_governance_health.py`，并全量通过 `check_documentation_governance.mjs` 与 `tests/javascript/documentation_governance.test.mjs`。
