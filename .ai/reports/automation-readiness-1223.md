# 自动化数据就绪检查

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"独立条件函数接收服务端注入的查询和受权 reader，复用现有运行请求去重，无新路由、持久层或执行器。","diagrams":[]} -->

Product-Progress: not-required — 本批仅提供内部判断与离线契约测试，待父任务接线。

macOS 离线范围包括就绪时间、缺失证据、授权失效、等待上限、修订和运行请求去重。查询异常只记固定错误，不输出主体、业务内容或异常原文。日程不产生数据事件。DataHub 实际查询、业务执行、共享 README 复核与 CI 留给集成验证。
