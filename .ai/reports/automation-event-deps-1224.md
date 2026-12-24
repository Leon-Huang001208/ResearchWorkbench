# R26 事件订阅依赖与幂等

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"在账号 Host 现有事件日志和 Store 锁内校验订阅关系，无新增执行进程、跨模块调用、路由或存储系统。","diagrams":[]} -->

Product-Progress: not-required — 本次仅扩展内部事件协议，未接生产者、真实任务或界面。

R26 主 2、5 与补充 2、7 的订阅领取部分。见[事件协议](../../docs/research-web-automation-events.md)。测试覆盖本事件及跨事件依赖、租户隔离、失败重试、并发领取、存储失败和重启重放。原有事件路由测试覆盖无依赖、修订和循环拦截。业务数据就绪和消费进程仍由所属模块负责。回退前需暂停相关消费者。
