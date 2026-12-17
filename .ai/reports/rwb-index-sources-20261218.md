# 指数成分查询扩展

Mac mini 功能开发，基线 `494715de`。沿用 10 域 48 工具。国金实测 2024-12-06 与 12-09 恒指 82、83 项。2026-11-30 恒生科技 30 项。早于抽查范围的 2024-11-30 按约定拒绝。历史还原及基金参考隔离测试分两批通过。SPY 直连 SDK 超时，QQQ 和 SPY 产品子进程均达到时限。权重和基金来源限制见[数据源清单](../../docs/DATA_SOURCES.md)。

初次 Ruff 提示测试字典构造，修正后通过。首次目录生成缺脚本导入路径，按现有脚本目录重跑。治理检查提示接口页面、模块说明和 Python 索引待同步，随本次更新。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"原有 Broker 依据显式视图在国金和 OpenBB 之间选源，隔离解释器与用户连接保持原边界。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"四个入口继续使用同一业务注册表导出参数和说明，未增加新的工具或执行通道。","diagrams":[]} -->
