# FinGPT 外置 Harness 架构迭代（M1–M3 与长程韧性收尾）

macOS 功能集成交付（分支 `codex/fingpt-m1-harness`，基于最新 `origin/master` 同步合入）。实现细节与回归索引见[问答说明](../../docs/research-web-ai-qa.md)、[前端文档](../../docs/research-web-ui.md)与[接口清单](../../docs/architecture/research-web/04-api.md)。

## 范围与安全边界

- **共享外部 Harness 注册表**：上提原报告工作流外部 Agent 注册与发现逻辑至 `app/research_web/harness_registry/`（`/api/research/harnesses*`），`report_workflows/agent_executors.py` 委托复用；非主租户 fail-closed 返回 `403 external_harness_forbidden`，不引入新 Python 依赖。
- **FinGPT 外置运行与统一投影**：`app/research_web/fingpt_harness/` 落地 5 类过程产物与真实 `turn_meta`、会话隔离工作区、短时效 per-turn Bearer Token 受控单用户 `/mcp/harness`（fail-closed 401/403）、外置/过渡内置 409 隔离、SSE `seq` 环形缓冲断线续传、`POST /steer` 运行中纠偏、来源去重与 `[S<n>]` 自动对齐及图表血缘。
- **后端导出与跨模块沉淀**：基于既有 `python-docx`、`Pillow` 与 `reportlab` 直出研报级 `.docx`、标准 A4 `.pdf` 与 `.zip` 成果包（严格拒绝路径穿越、符号链接、SSRF 与 zip-slip）；跨模块写操作均校验 `X-Research-User-Action: ?1`，Automation 预填保持严格只读，绝不静默创建定时任务。
- **前端与预览验收**：`ui_frontend/src/` 与 `ui/fingpt-harness-client.mjs` 完成 3 栏秒切选择器、4 Tab 研究空间、3 Tab 选材弹窗、统一导出与沉淀弹窗、内嵌图表审计条与浅/深双主题校准；`app.mjs <= 256 KiB`，零新增 Token 违规，并在 Mac mini `18088` 完成实机长程 Codex（含阿里云 DeepSeek）/ Claude Code / Antigravity ACP 联调与截图验证。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"外置 Harness 共享注册表与 FinGPT 运行/导出/联动模块按既有单进程 FastAPI 域包边界组织，复用 Store 持久化、MCP Facade 与既有依赖锁文件，未新增常驻进程或外部存储层。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"FinGPT 4 Tab 研究空间、秒切选择器、统一导出弹窗及设置页外置 Harness 管理沿用既有 React 19 shell-dist 管线与同源 API 桥接，保持 app.mjs 256 KiB 与设计 Token 约束。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"main.py 仅新增外置 Harness 注册表、FinGPT 运行/导出/联动及受控本地 /mcp/harness 路由挂载，并隔离外置会话不触发旧 DSH RPC，未改变认证、多租户或运行时进程拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"FinGPT 定期跟踪仅提供只读预填并经 sessionStorage 跳转至既有 #/automations 确认表单，交付渠道沿用现有 DeliveryChannelStore 与 DeliveryTransport，未新增调度器或静默建计划路径。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"service.py、fingpt_live.py 与 model_profiles.py 仅挂载外置编排器并隔离外置会话与旧内置 DSH/模型空闲锁路径，不改变现有 DSH 运行时生命周期或锁模型。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"report_workflows/agent_executors.py 委托至共享 harness_registry，ReportsWorkspace 复用既有 rwb.reports.logic_draft_handoff.v1 草稿横幅与 upload_resource 接口，保持原有报告工作流边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅将新增的 7 个 FinGPT 回归测试模块登记至 select_ci_pytest_shard.py、ci_scope.py、ci_pytest_weights.json 与相关单测/治理校验，不改变 CI 分片模型或门禁拓扑。","diagrams":[]} -->
