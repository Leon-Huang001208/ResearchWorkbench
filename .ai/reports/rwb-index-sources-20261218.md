# 指数成分查询扩展

Mac mini 功能开发，基线 `494715de`。沿用 10 域 48 工具。国金实测 2024-12-06 与 12-09 恒指 82、83 项。2026-11-30 恒生科技 30 项。早于抽查范围的 2024-11-30 按约定拒绝。历史还原及基金参考隔离测试分两批通过。SPY 直连 SDK 超时，QQQ 和 SPY 产品子进程均达到时限。权重和基金来源限制见[数据源清单](../../docs/DATA_SOURCES.md)。

初次 Ruff 提示测试字典构造，修正后通过。首次目录生成缺脚本导入路径，按现有脚本目录重跑。治理检查提示接口页面、模块说明和 Python 索引待同步，随本次更新。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"原有 Broker 依据显式视图在国金和 OpenBB 之间选源，隔离解释器与用户连接保持原边界。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"四个入口继续使用同一业务注册表导出参数和说明，未增加新的工具或执行通道。","diagrams":[]} -->

独立复审发现已退出却没有退出日的区间可能被错误纳入。已对查询日之前或当日纳入的此类区间拒绝还原。四组原始区间共 2075 行，本次未见该缺失。Nasdaq SDK 的 `to_percent` 将百分数除以 100，增加前十持仓权重合计检查。首次模拟快照缺解释器夹具而失败，按现有隔离测试补齐后，历史边界、基金限制、Broker 会话隔离三项通过。模拟结果不证明实时持仓可用。

国金真实 Provider 经 `Snapshots.publish` 写入独立临时会话，再读回 2024-12-09 恒指 83 行，与标准化结果一致。退出日、当前标记均为空，原件数为零，2 行修订日晚于查询日。此项未经过 HTTP 或 MCP 客户端。华安工具目录初次缺 `provider` 和 `service`，按来源清单补齐后取得同花顺与通联指数目录。通联数据查询返回 402，未消费新额度。

首次登记返修时 `DELIVERY_RECORD_CHANGED`，原记录未被替换。候选 93c0d59d 的页面检查失败，补充 Wind 权重抽样后重新生成，再执行 `node scripts/build_research_web_api_atlas.mjs --check` 通过。
