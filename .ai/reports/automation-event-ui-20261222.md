# 自动化事件组件

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用原计划页、同源 Automation 事件接口和共享按钮及状态组件。本候选只提供独立组件与请求适配，不增加导航入口、执行器、存储或跨服务调用。","diagrams":[]} -->

Product-Progress: not-required — 独立事件组件尚未挂载，集成任务在接入计划页时统一维护进展。

依赖事件后端。请求契约测试覆盖分页、权限、失败重试、冲突和回执。共享计划页及预览由集成任务接手，未发起实际业务操作。
