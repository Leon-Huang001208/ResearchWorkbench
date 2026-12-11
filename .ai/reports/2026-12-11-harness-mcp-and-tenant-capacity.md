# 通用 Harness Agent MCP（`/mcp/harness`）与多用户租户上限扩容交付报告（2026-12-11）

- **范围**：
  1. **通用 Harness Agent 入站 MCP（`app/research_web/mcp_facade/harness.py`、`config.py`、`server.py`、`gateway.py`、`accounts.py`）**：
     - 新增无状态 Streamable HTTP MCP 入口 `/mcp/harness`（`POST` 执行 JSON-RPC 2.0，`GET` 返回 `405 Allow: POST`），兼容 `2025-11-25`、`2025-06-18`、`2025-03-26`、`2024-11-05` 全部主流 MCP 协议版本，适配国内外各类 Harness Agent（Claude Code / Codex / Cursor / Windsurf / Cline / Cherry Studio / Trae / Dify / Coze / OpenClaw 等）。
     - 在 `accounts.sqlite3` 增量新增 `mcp_api_tokens` 表，按账号签发可吊销个人 Bearer PAT（`rwb_pat_*`，库内仅存 SHA-256 哈希，停用/改密/重置密码自动吊销）；提供自助与管理员 Token 管理接口（`/api/server/me/mcp-tokens*`、`/api/server/users/{user_id}/mcp-tokens*`）。
     - 严格工具范围：仅暴露 **DataHub 业务工具**（`rwb_datahub_*` 与 7 域 `TASKS`）与 **Skills**（`list_skills` / `get_skill_guide`），禁止访问报告工作流写工具与私有冻结材料工具；严格执行策略 B（仅访问调用者本人的运行中租户实例，绝不回退主实例）及单 Token 60 次/分钟限流。
  2. **多用户活跃租户实例上限放宽至 10（`runtime.py`、`__main__.py`）**：
     - 将 `RuntimePool` 的 `max_instances` 校验上限、CLI `--max-instances` 选项与 `_configured_capacity`（`max_additional_instances`）校验上限由 4 放宽至 10，便于小团队多账号并行在线。
- **架构影响核查**：复用现有多用户网关进程与 `accounts.sqlite3`，未新增进程或外部依赖，未削弱原有 `/mcp` OAuth 或租户隔离边界。

<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"Added universal Streamable HTTP /mcp/harness endpoint (DataHub + Skills only) authenticated via revocable per-user SHA-256 Bearer PATs with strict per-user backend isolation (no primary fallback) and 60 req/min rate limiting while preserving existing /mcp OAuth routes and tests.","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Mounted /mcp/harness and per-user/admin MCP PAT management endpoints in gateway.py, cascaded PAT revocation on account disable/password changes in accounts.py, and raised RuntimePool/CLI max_instances and max_additional_instances upper bound from 4 to 10 without adding processes or dependencies.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered tests/research_web/test_mcp_facade_harness.py in scripts/select_ci_pytest_shard.py and updated the selector count assertion (298 -> 299) in tests/unit/test_select_ci_pytest_shard.py and tests/javascript/actions_quota_governance.test.mjs.","diagrams":[]} -->
