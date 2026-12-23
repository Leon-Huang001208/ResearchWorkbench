# Automation 就绪调度和恢复

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"复用 AutomationService、已有 DataHub 查询、账号 Store、原调度器与渠道，不新增外部入口或存储服务。","diagrams":[]} -->

Product-Progress: not-required — 本模块限内部 Host 接线与离线验证。

Host 在创建普通计划时传入 readiness_wait_minutes，按计划、定义版本和原到期时刻提供服务端绑定及目标日期。缺少绑定时阻断。等待窗口仅限制准入，已准入的执行、恢复与每次投递仍复核原数据和授权。相同事实与定义共用运行键。运行中的修订留待下次复查，过期不补。Bot 不接受等待参数。

渠道按配置版本隔离。旧固定账号可读，更新后降级须迁移或重新配置。硬中断可能遗留未引用配置。已受理目标不重发，结果未知按原尝试查询，无法核实转人工。仅明确未送达且重新授权才允许原目标重试。旧版普通计划没有逐目标回执的 pending 记录无法追溯发送状态。

生产 Host 绑定、外部回执查询与人工入口由集成方装配。本模块不启用真实计划、外发或跨平台 CI。
