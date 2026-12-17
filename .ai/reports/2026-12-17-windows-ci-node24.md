# 2026-12-17 Windows Verify CI 对齐 Node 24.19.0

Product-Progress: not-required — 经用户授权对齐 `.github/workflows/research-web-windows-verify.yml` 的 Node 版本至 `24.19.0`，无产品代码或界面改动。

- **背景与实测依据**：`windows-2022` 复验（[run 49995868125](https://github.com/Leon-Huang001208/ResearchWorkbench/actions/runs/49995868125)，`fac1197f`）确认 `setup_web.py` 的 Windows `npm.cmd -> npm-cli.js` 修复已生效，但该 workflow 仍停留在旧配置 `node-version: "22.19.0"`，导致 `services/hot`（要求 `node >=24.11 <25`）报 `EBADENGINE`。而 `research-web-bootstrap.yml` 与 `research-web-checks.yml` 均已升级为 `node-version: "24.19.0"`。
- **核心改动**：
  - `.github/workflows/research-web-windows-verify.yml`：将 `node-version` 由 `"22.19.0"` 对齐为 `"24.19.0"`，不改变触发方式（仅 `workflow_dispatch` + `expected_sha`）、runner、步骤或时限。
  - `tests/research_web/test_local_integrations.py`：同步更新对应 workflow 合同断言至 `node-version: "24.19.0"`。
  - `docs/actions-budget.md`：登记本次授权 CI 版本对齐说明。
- **验证证据**：`pytest tests/research_web/test_local_integrations.py -k "windows_conditional_workflow"`、`node --test tests/javascript/actions_quota_governance.test.mjs tests/javascript/verification_policy.test.mjs`、`ruff`/`black`/`isort`、`check_doc_health --enforce-ratchet`、`check_documentation_governance`、`.agents/project-constraints` 全部 0 违规。

## 结构复核

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","diagrams":[],"reason":"仅经用户授权将 .github/workflows/research-web-windows-verify.yml 的 node-version 从 22.19.0 对齐为与 macOS Bootstrap 一致的 24.19.0 并更新对应合同断言，未新增 workflow/job/runner/依赖或放宽触发边界。"} -->
