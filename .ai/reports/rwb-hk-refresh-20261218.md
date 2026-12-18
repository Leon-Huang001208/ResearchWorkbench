# 指数报价刷新参数

`get_index_quote` 的八条查询路径保留已声明的 `refresh` 参数。未传时保持原有缓存行为。市场快照缺失与供应商无数据分别处理，授权检查不变。

macOS 初次候选 `6674bbc4` 本地 21 项测试通过，但 #505 的 `check` 未通过。本地复现缺少模块说明、首页复核和结构决策，返修补齐并单独执行项目约束检查。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"沿用原有 BusinessQuery 刷新字段连接指数报价参数与执行层，未改变数据源路由、授权边界、快照存储或接口结构。","diagrams":[]} -->
