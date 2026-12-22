# 固定报告外部研究任务交接

macOS Web 后端改动。复用生产单、版本简报、入站 MCP 和报告目录锁。未接入新模型、外部服务或通用执行器。未领取的 `mcp_pull` 项目等待外部执行。

离线验收入口为 `test_report_workflow_external_harness.py`。覆盖合成生产单、并发领取、跨连接拒绝、分块回放与冲突、退修和定稿。接收仅证明写入，真实客户端、外发、送达和部署均未运行。旧客户端不传 `submission_id` 时仍按原追加语义处理。

<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"沿用报告运行目录、目录锁、简报和审阅状态，在已有记录中保存领取归属与回执。","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"固定报告写工具复用原账户后端与受信网关连接头，未增加路由、权限范围或执行服务。","diagrams":[]} -->
