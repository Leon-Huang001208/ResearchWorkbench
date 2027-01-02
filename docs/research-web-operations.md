# Research Web 运行与用量

`app/research_web/operations.py` 提供只读聚合，前端位于 `app/research_web/ui/operations.mjs`。它不维护第二套监控数据库，不读取问题正文、附件内容、凭据或上游原始异常。

## 数据来源

- 模型与回合：DSH `session.list`、历史事件和 `projection.py` 中的原生 usage。没有 usage 的历史记录为未知，不记作零。
- Agent 与工具：真实 Claw 会话、`subagent.list/history`、工具开始/结束事件，以及产品审批/取消审计。
- DataHub：查询审计、私有 manifest 和公开快照文件；失败只暴露安全化错误码。
- 服务：只有 `rwb web` 状态文件、命令指纹、项目/数据根与实际 PID 命令签名同时匹配时才显示“进程存在”；实时 `/host.describe` 健康检查单独显示。
- 存储：只遍历 `~/.research-workbench/research-web` 和项目私有 `dsh-source` 的允许分类，不扫描用户磁盘其他位置。
- 报告 Workflow：从版本化运行记录聚合状态、Excel 刷新次数、共享快照、真实子 Agent、实际产物数量和字节数。旧历史产物不计入新运行，损坏 manifest 只返回安全化缺失状态。

## API 与读取策略

`/api/research/operations/usage|tools|datahub|services|storage` 支持分别读取；`/summary` 生成同一页面快照，并在 usage 与 tools 之间复用一次 DSH 会话历史投影。Web 页面使用 `/summary`，避免多个并发历史聚合相互争用 DSH RPC。

时间范围支持今天、7 天、30 天和显式自定义日期。费用只在后端配置模型单价时计算；当前未配置，因此返回 `not_configured`。聚合失败显示明确错误，不回退假数据。

## 边界

页面默认只读观察，不提供强制停止、服务重启或清库；显式用户确认（`X-Research-User-Action: ?1`）下支持通过 `GET /api/research/operations/storage?include_items=true&min_log_age_hours=24|168|720` 与 `POST /api/research/operations/storage/cleanup` 按严格服务端白名单选择清理可再生缓存、超时旧日志及已结束历史产物，始终保护活跃日志、模板/版本定义、运行中任务与 `DSH 源码`。历史中旧工具名按原生事件原样展示，避免改写审计记录；新任务只使用当前品牌无关工具名。服务状态不把最近成功通信等同于当前健康检查，也不把端口占用等同于受管进程。

> **2026-12-25 V3-M1 去内置化**：`operations.py` 与 `service_manager.py` 仅监测 Web (`8088`) 与非阻塞 `external_harnesses`，移除内置 DSH (`3081`) 进程探针。

> **2027-01-01 实时架构自省与数据流观测（`architecture_topology.py`）**：在 `/api/research/operations/` 下新增 6 个只读观测端点（`architecture-topology`、`architecture-topology/module/{node_id}`、`architecture-topology/history`、`architecture-topology/code-peek`、`architecture-flow/recent`、`architecture-flow/stream`），基于实时路由、Python AST 依赖与运行态内存事件环提供 19 模块全景拓扑、单模块内部钻取、沙箱限域源码预览及过滤被动轮询噪音的多跳 SSE 脉冲流，并拆分核心已启用源异常与可选扩展源状态以避免告警疲劳。2027-01-02 将 `architecture-topology/history` 的 `git log` 子进程超时由 `2s` 放宽至 `8s` 以避免并行冷启动抖动。回归见 `tests/research_web/test_architecture_topology.py`。
