# 海外标的 F5 金额单位待核与 F9 季报时效提示

macOS Web。`BABA.US` 等海外标的在 F9 已提示金额单位待核并展示原值，但 F5 右侧栏（`asset-wind-rail.mjs`、`AssetWindRail.tsx`、`shell-bridge.mjs`、`AssetWorkspace.tsx`）及旧 HTML 回退（`asset-f9-view.mjs`）仍沿用 `fmtAmount` / `formatAmountYuan` 将来源原值缩放为「亿/万」，易造成基础货币误读。同时，`BABA.US` OpenBB 季报四表最新截止日为 `2014-06-30`，远早于同来源年报 `2026-03-31`，原有页面仅有笼统的季度不完整提示。

本次修复：
- 海外标的（`.HK` / `.US`）在 F5 财务摘要表、终端快照摘要与微型柱图中统一保留来源原值（千分位格式），附加「来源原值，金额单位待核」提示与单元格 `data-tooltip`，不按基础货币「亿/万」换算；A 股展示口径不变。
- 在 `asset-f9-model.ts` 新增 `buildStatementFreshnessNotice` 纯函数并在 `AssetF9View.tsx` 季度明细展开区内接入：当同证券同来源季度报表最新截止日早于同来源年报最新截止日时，明确显示两者的实际日期差异，并说明该差异仅反映当前来源返回范围、不能推定发行人未披露最新季报。

Product-Progress: not-required — 本次为港美股 F5/F9 既有财报展示口径的局部修正，不新增功能模块或对外入口。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 F5 财务摘要与 F9 报表组件中统一海外金额原值展示及同源季报时效告警，复用既有 StatusBanner 与全局 CSS Token，不新增组件、路由或依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"资产工作区沿用既有 F5/F9 快照字段，仅在投影与格式化层对海外标的不做基础货币亿/万换算并补充单位待核说明。","diagrams":[]} -->
