# 港股指数收盘序列

macOS Web。原先缺一个开盘价即整批返回 `missing_required_number`，直接把空值交给旧图表又会补造开高低价。新增回归先复现两处问题及 52 周极值错误。首次开发端实测 HSUST.HI 返回 766 行，严格质量未通过导致没有图表。保留 DataHub 质量标志，单独核验可展示的收盘序列，拒绝额外限制、错码、重复日期、无效价格和分页不完整的结果。参见[实测窗口](../../docs/overseas-indices.md#恒生价格指数别名)。

开发端复核发现 HSUST.HI 在 2026-12-18 公布的前收 6393.83 与上一条收盘 6509.01 不同。保留两条原始记录，读数从相邻差额 −2.89 修正为当日公布的 +112.29（+1.76%）。收盘线周月读数分别标记周期。复审另发现重试后可能读取被拒绝的报价，且重复缺项会误过校验，已添加负例和日频报价校验。四组图表、境外行情、DataHub 和 F9 测试共 212 项通过。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用国金指数日线与报价请求，保留原身份、分页及严格质量判定，明确缺少的价格字段。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"资产工作区沿用既有 F5 和 F9 数据通道，按实际收盘展示，缺少高低价时不推断年度极值。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用现有图表收盘线和历史状态提示，不增加组件、接口或依赖。","diagrams":[]} -->
