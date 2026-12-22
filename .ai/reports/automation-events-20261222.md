# 自动化事件与独立重试

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"事件记录和订阅状态仍由现有账号 Host 内的 Automation 路由与 Store 原子索引保存。没有新增服务、存储系统、跨模块执行边或通知通道。","diagrams":[]} -->

Product-Progress: not-required — 本批仅提供内部业务事件登记与受限接口，尚未挂载用户页面或接入真实生产者，页面集成时统一记录。

macOS Web 本机验证。源码 `0b87ce60a5f33b05b0d00165356070e162ab886e` 的受管 pytest 五项通过，含重开、并发、回滚、更正、循环、独立重试、旧路由与租户限制。首次索引检查发现缺项，已用官方生成器更新并复查。架构测试 165 项和治理测试 41 项通过。首次项目约束检查缺少架构决策、模块文档、共享 README 复核与两条 API 登记，后两类由父任务统一维护。未接外发、真实计划、部署或迁移。独立评审与 CI 待集成。

[事件协议](../../docs/research-web-automation-events.md)记录首次订阅冻结、回执核对与单 Host 范围。回退代码时保留原账号索引，旧版 Store 仍保存附加键。
