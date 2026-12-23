# 业务批接口与结构核对

报告普通详情曾返回受限引用标签。剥离通用响应中的引用并逐项核对专用接口后，报告和快照共 13 项本地开发测试通过。真实来源接入与远端检查仍待验证。

<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"技能列表和指南复用既有只读工具，增加组合过滤和版本核验，不引入写入通道。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"报告引用与更正复用期次目录、现有研究路由和文件存储，定稿修订交由原审批流程。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"在现有能力目录内筛选公开技能，按当前版本读取指南，未增加独立服务。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"资产笔记扩展归属字段，置顶会话复核原项目权限，继续使用账号存储。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"恢复与版本预览挂载在既有管理员网关内，读取 Host 快照，不启动新进程。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"从研究服务 OpenAPI 刷新手册，网关路由单列在现有架构清单中。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"日线比对复用已授权的仓库读取器和回执历史，不增设供应商连接、独立服务或公开接口。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"沿用协作权限判定并为整篇操作排除局部授权，普通期次响应移除引用明细，专用接口复核来源并在原分析账本记录引用摘要，继续复用报告运行时与既有修订流程。","diagrams":[]} -->

指定旧版本的更正曾误选两个其他版本的段落，历史分析也可错误写入。补齐分析筛选和写入前复核后，报告更正模块 WIP 15 项通过。未指定旧版本时保留跨版本分析。

独评复核发现同一对象的不同引用可能互相覆盖，实测冲突请求错误返回 200。按文件和对象合并一致文本，在渲染前拒绝冲突，保留逐条引用明细。报告更正 WIP 16 项通过，含建议冲突、人工覆盖冲突、拒绝后原稿与引用不变及统一文本重试。合成模块加载下三版回放通过，未代替正式合树验收。

原集成头 15af9616e 上新增的 Web 项目任务可见性测试 10 项全部失败。历史列表、撤回和拒绝响应复核访问权限并保留存储故障后，WIP 同组 10 项通过。迟到回执与重启恢复新增 13 项在修复前已通过。
