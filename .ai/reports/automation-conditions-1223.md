# 自动化组合准入与在途修订

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"独立内部准入复用现有维护门、运行锁、计划版本、运行记录与执行队列，不新增路由、调度器或持久层。","diagrams":[]} -->

Product-Progress: not-required — 本批仅提供内部调用和离线验收，等待父任务调度接线。

macOS 离线场景包括全量条件、授权阻断、取消传播、运行中修订、重复提交和重启。待定不占用请求键，下次需重新授权查询。未实现持久修订队列或生产回执来源，未运行真实计划。共享 README 与 CI 由父任务复核。
