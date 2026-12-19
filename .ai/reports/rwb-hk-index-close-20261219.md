# 港股指数收盘序列

macOS Web。原先缺一个开盘价即整批返回 `missing_required_number`，直接把空值交给旧图表又会补造开高低价。新增回归先复现两处问题及 52 周极值错误。首次开发端实测 HSUST.HI 返回 766 行，严格质量未通过导致没有图表。保留 DataHub 质量标志，单独核验可展示的收盘序列，拒绝额外限制、错码、重复日期、无效价格和分页不完整的结果。参见[实测窗口](../../docs/overseas-indices.md#恒生价格指数别名)。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用国金指数日线与报价请求，保留原身份、分页及严格质量判定，明确缺少的价格字段。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"资产工作区沿用既有 F5 和 F9 数据通道，按实际收盘展示，缺少高低价时不推断年度极值。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用现有图表收盘线和历史状态提示，不增加组件、接口或依赖。","diagrams":[]} -->
