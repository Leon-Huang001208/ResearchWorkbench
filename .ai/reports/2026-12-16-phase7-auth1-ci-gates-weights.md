# 2026-12-16 Phase 7 Auth 1: CI 门禁接入与分片权重回填

Product-Progress: not-required — 纯内部 CI 门禁接入与 pytest 分片权重回填，无用户可见产品界面变更。

- **宿主平台与任务类型**：macOS 工程基础设施改造（用户 2026-12-16 明确授权「授权 123」）。
- **核心改动**：
  - 在 `.github/workflows/project-constraints.yml` 的 `check` 作业新增纯标准库治理步骤（总耗时 `< 2s`）：执行 `scripts/check_layer_boundaries.py --project .`、`scripts/check_doc_health.py --project . --enforce-ratchet` 与 `scripts/check_dependency_hygiene.py --project .`。
  - 通过单批次真实 `pytest --junitxml` 实测补齐 `scripts/ci_pytest_weights.json` 中 103 个缺失权重模块（覆盖率 `219/322 → 322/322 = 100%`），四路 LPT 均衡度收敛至 `< 1.5%`（`primary 45.3m / secondary 46.8m / tertiary 46.4m / quaternary 47.1m` 估算单位）。
- **验证证据**：
  - `pytest tests/unit/test_{ci_scope,ci_cost_optimization,select_ci_pytest_shard,layer_boundaries,doc_governance_health,dependency_hygiene}.py -q`：50 passed。
  - `node --test tests/javascript/{research_web_architecture,documentation_governance,actions_quota_governance,verification_policy}.test.mjs`：310 passed。
  - `check_documentation_governance.mjs`、`check_layer_boundaries.py`、`check_doc_health.py --enforce-ratchet`、`check_dependency_hygiene.py`、`project-constraints.mjs`：0 violations。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收为 `NOT_RUN`。

## 结构复核

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","diagrams":[],"reason":"仅在既有 Project Constraints 作业中串联三项纯标准库静态治理步骤，并回填 ci_pytest_weights.json 实测耗时，未新增工作流、作业拓扑或放宽既有门禁。"} -->
