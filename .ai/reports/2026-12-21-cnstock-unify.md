# 中国证券网统一来源

macOS 功能开发。新闻与快讯共用 `cnstock`，原调用按类型传入 `content_type`。无需迁移归档。开发端默认读取 47 条新闻，快讯为空，采集器报错。混排与截断用离线样本验证。首次完整验证发现探测测试仍按十个来源断言，现按九个来源及唯一绑定核验，并补齐架构复核。正式服务未更新。

Product-Progress: not-required — 既有工具参数与设置目录调整，迁移说明随数据源清单和手册维护。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用设置页内置公开来源的资讯分类和探测行，仅调整中国证券网标签、搜索词与归档缺失时的可见性。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"运行时沿用 get_financial_news 的执行入口，仅同步来源枚举与内容筛选参数，工具数量和通信协议不变。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"同一只读归档改由一个 search_news 来源按内容类型筛选，复用已有桥接与快照，无新增存储或服务。","diagrams":[]} -->
