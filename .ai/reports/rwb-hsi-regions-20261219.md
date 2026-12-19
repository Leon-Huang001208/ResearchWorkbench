# 恒生跨市场及海外九版目录

macOS Web 功能开发。范围及依据见[三系列编码表](../../docs/overseas-indices.md#恒生跨市场及海外目录)。2026-12-19 按恒生英文目录解析香港 560 和跨市场及海外 9 项，与香港组共同排序，官方代码、简称、全名及内部标识合计 36 次均首位命中。未重新核验 Nasdaq 工作簿。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用已有授权搜索与业务参数校验，目录标识不进入行情源。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"已有账号内目录共享恒生下载并独立校验和筛选，不增加持久化或外部接口。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"复用现有 F5、F9 和自选，按目录身份显示真实地区与版本，屏蔽行情缓存。","diagrams":[]} -->

离线复现批量报价及档案误转行情源，增加选源前拒绝和回归校验。受管本地测试覆盖入口、去重、授权、上游异常、单次下载、自选与查询路由。前端控制器检查 F5/F9、预览及基准叠加。跨平台与远端 CI 另行验收。
