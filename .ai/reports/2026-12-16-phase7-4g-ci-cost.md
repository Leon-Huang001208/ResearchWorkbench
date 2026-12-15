# 第七阶段第四批 · 4G 基于真实数据的开发、验证、评审与 CI 成本优化

本批为 macOS 交付效率治理（原始第 13 问），基于 `1990d8e8` 在独立工作树实施。严格遵守授权边界：**未修改 `.github/workflows/`**、未删除必要测试、未降低安全或验证标准。

Product-Progress: not-required — 纯内部 CI 选路脚本、本地快环工具与测试权重审计优化，无用户可见产品界面变更。

## 真实基线数据（2026-12-14 至 2026-12-15）

1. **近期 PR / master 实测 CI 耗时**（来源：`gh run list` / `gh pr checks`）：
   - `Project Constraints / check`：约 **2m25s–3m05s**（PR #459 `3m12s`、PR #460 `3m04s`、PR #461 `2m25s`、PR #462 `2m48s`）。
   - `Research Web Checks`（全量 4 路分片）：总墙钟 **14m–18m**（PR #461 各路：`primary 8m49s`、`secondary 16m59s`、`tertiary 14m24s`、`quaternary 8m01s`，最大/最小分片极差达 **8m58s / 2.1x**）。
   - `Research Web Bootstrap / Clean Web install (macos-15)`：约 **15m–18m**（PR #461 重跑成功 `17m40s`）。
2. **权重失衡根因**（`python3 scripts/update_ci_pytest_weights.py --audit`）：
   - 全量 `FULL_CI_SELECTORS` 共 322 个模块，其中 **103 个（32.0%）** 在 `scripts/ci_pytest_weights.json` 中缺失实测权重，统一回退至 `DEFAULT_SECONDS = 10.0`，导致 LPT 分片估算失真，实际 `secondary`/`tertiary` 耗时达到 `quaternary` 的两倍以上。
3. **前端纯 TSX 改动误触发全量 4 路 Python**：
   - 改造前 `app/research_web/ui_frontend/src/*.tsx` 与 `app/research_web/qa_frontend/src/*.tsx` 未被 `ci_scope.py` 识别，直接落入 `_full_decision()`（4 路 322 个 Python 模块，消耗 ~48 分钟 runner 计算时间）。

## 本批已落地改造（无需 CI/CD 单独授权）

1. **`scripts/ci_scope.py`**：
   - 将 `app/research_web/ui_frontend/src/` 精准路由至 `scoped`（单路 `primary`，运行 `test_shell_assets.py`、`test_static_delivery.py` 与全量 JS 合同），`package.json`/锁文件仍保持强制 `full`。
   - 将 `app/research_web/qa_frontend/src/` 精准路由至 `scoped`（单路 `primary`，运行 `test_qa_assets.py`、`test_static_delivery.py` 与全量 JS 合同）。
   - 新增 `--local-diff --base <ref>` 本地快环模式，开发者与 AI Agent 可一键获取当前差异对应的最小必要 pytest/JS 范围。
2. **`scripts/update_ci_pytest_weights.py`**：
   - 提供纯标准库 `--audit` 权重覆盖审计与 `--junit <path> [--write]` 实测 JUnit 耗时聚合能力，便于持续校准 `scripts/ci_pytest_weights.json`。
3. **测试**：新增 `tests/unit/test_ci_cost_optimization.py`，覆盖前端精准选路、`package.json` 仍全量、权重审计与 JUnit 聚合。

## 需单独授权的 CI/CD 优化提案（本批保持未修改）

以下变更涉及 `.github/workflows/`，按项目授权边界暂停，待用户明确授权后执行：
1. 在 `.github/workflows/project-constraints.yml` 接入 `python3 scripts/check_layer_boundaries.py --project .`（预计增量 < 2s）。
2. 在 `.github/workflows/research-web-checks.yml` 中将 4 路分片的 JUnit 耗时汇总为轻量 JSON 摘要，便于自动回填缺失的 103 个模块权重，将分片极差从 ~9 分钟压低至 ~2 分钟。

## 结构复核

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","diagrams":[],"reason":"仅优化 ci_scope.py 前端源码选路与新增本地差异/权重审计脚本，未修改任何 GitHub Actions 工作流、作业拓扑或必需门禁。"} -->
