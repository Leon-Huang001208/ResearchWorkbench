# DataHub 工具目录复核

macOS 本地功能开发。`DOMAINS`、`TASKS`、DSH schema 和手册目录一致，共 10 域 48 项业务工具，其中 31 项标记为 `available`，17 项为 `credential_required`。协议工具另计。保留历史阶段记录。

首轮 11 项聚焦测试通过。首次仓库约束检查发现模块说明、首页与架构复核记录缺失，随本次补齐。未执行部署或其他平台验收。

<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"OAuth 同意页从现有域目录读取业务工具数量，原有 scope、授权校验、账号绑定及任务控制路径保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"命令行帮助从现有 TASKS 读取数量，仅更新目录说明与测试，不改变业务契约、Broker 选源或快照存储。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"修正内置工具迁移说明中的历史数量，能力版本绑定、工具选择及工作流迁移顺序保持不变。","diagrams":[]} -->

运行时说明初次生成未收录刷新重试规则，移至工具概览后已核对输出。业务工具逐名核对时单列冻结读取协议工具 `rwb_dataset_read`。项目约束提示缺少运行时模块说明，已补充 Tabbit、前端说明和复核记录。北交所说明依赖对应股票修复，集成时需复验。

<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"从工具参考页重新生成运行时说明，沿用现有 JSON 格式和加载路径，研究会话的工具筛选、Tabbit 授权与业务查询流程保持不变。","diagrams":[]} -->
