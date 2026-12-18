# DSH 指数成分日期与分页

macOS 功能开发。固定 DSH 拒绝 minimum/maximum，原预检接受越界分页，同时把成分日期当成带时区的回测截止时间。两项回归先失败，修复后固定 DSH 下原生数据工具测试 50/50。HTTP 测试使用夹具，未查询供应商。安装锁、固定 DSH 和公开安装入口无改动。

<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"沿用 stableToolRequest 完成预检及参数分离，未改变原生会话、请求端点、策略和授权流程。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"执行端沿用现有指数成分业务模型和分页上限，生效日只在业务参数内传递，不产生历史时点证明。","diagrams":[]} -->
