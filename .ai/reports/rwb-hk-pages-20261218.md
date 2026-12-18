# DSH 指数成分日期与分页

macOS 功能开发。固定 DSH 拒绝 minimum/maximum，原预检接受越界分页，同时把成分日期当成带时区的回测截止时间。两项回归先失败，修复后固定 DSH 下原生数据工具测试 50/50。HTTP 测试使用夹具，未查询供应商。安装锁、固定 DSH 和公开安装入口无改动。

国金适配器曾把 5000 行上限用于页码，本地直接调用 `HSCI.HI` 第 9999 页、每页 500 条复现 `gjresearch_index_page_invalid`。页码已与业务模型对齐至 1–9999，保留原有每页、请求行数、上游 3000 条及完整性校验。完整数据超末页返回空集并保留总数。共享 Python 受管 `pagebound` 批次（WIP，夹具）14 项通过，临时根已回收。

<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"沿用 stableToolRequest 完成预检及参数分离，未改变原生会话、请求端点、策略和授权流程。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"执行端沿用现有指数成分业务模型和分页上限，生效日只在业务参数内传递，不产生历史时点证明。","diagrams":[]} -->
