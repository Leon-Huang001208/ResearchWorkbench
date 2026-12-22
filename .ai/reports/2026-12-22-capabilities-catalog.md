# 研究院目录与发布版指南

macOS Web 功能开发。账户目录沿用现有 ID 与发布版本，研究院按多维标签筛选。外部读取仅允许当前已启用、公开并获准的 Skill。依赖预检不启动执行器。接口合同和内置资产盘点见[能力目录](../../docs/architecture/research-web/07-capabilities.md)。

本机离线入口为 `test_mcp_skills_and_telemetry.py` 及 `test_mcp_facade_harness.py` 的协议发现用例。五项通过。首次文件级选择被测试管理器拒绝，后续批量选择分隔错误，修正后按节点验收。WIP 回归 195 项通过，其中第九批首次触发临时根容量限制（退出 -15，无 JUnit，失败根已回收），余下 35 项按每批五项重跑通过。补充缺发布标记、版本或可见性的拒绝案例后，五项定向测试再次通过。首次工程约束指出 API 图册和 README 复核未同步，补齐后无违规。Node 架构和治理测试共 206 项通过。未运行真实供应商、第三方客户端、部署或跨平台验收。后续行业组合与治理不计入本批。

<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"沿用账户能力目录、已发布版本和研究院映射，在原读接口提供按需筛选，无新增存储与执行器。","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"复用入站 MCP 技能工具、账户后端与原有读取范围，未增加路由、授权范围或写入。","diagrams":[]} -->

独立评审指出按 ID 授权会沿用旧插件批准。外部发现改为逐包核对已批准版本和能力 ID，覆盖新发布版本、未完成变更及草稿绑定。新增 Harness JSON-RPC 双份正文序列化预算检查。

<!-- architecture-review {"group":"mcp-runtime","structure":"unchanged","reason":"沿用插件包批准与版本绑定，只新增外部只读判定，不修改运行或安装流程。","diagrams":[]} -->

首次集成候选 `fde0d046d` 的本机 200 项 Python 和 206 项 Node 测试通过，独立评审仍发现上述权限问题，未发布。修订后的 WIP 定向 7 项通过，含本地测试包实际审批后发布新版本、草稿隔离和撤销。当前种子目录的 Harness JSON-RPC 结果同时携带文本与结构化内容时低于 4 MiB，不推断任意大小目录和外部客户端的限制。
