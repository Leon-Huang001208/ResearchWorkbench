# 中国证券网本地归档接入

macOS 功能开发。通过已有 `get_financial_news` 显式读取新闻与快讯，归档缺失时不可用。查询不登录、不联网、不修改原库。使用已有租户桥接，保留默认路由。撤回本次接入无需迁移数据。

本地快照核验得到新闻 47 条，含全文 18 条，快讯为空。采集端状态为 error，探测降级。离线测试覆盖日期、频道、股票文本匹配、空结果、缺库和桥接。独立评审发现桥接客户端拒收非空快照，已限定来源兼容并补充本地执行器到客户端解码回归。Mac CI 待验证，其他平台未执行，未部署。

Product-Progress: not-required — 已有新闻工具的本地数据源适配，覆盖与限制已更新到数据源清单及工具手册。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"使用已有 search_news 的 Provider 接口、选源和快照机制读取本地公开资讯归档，无新增服务、表结构或权限边界。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"仅同步既有 get_financial_news 的参数与来源说明，工具调用协议和运行时执行路径不变。","diagrams":[]} -->
