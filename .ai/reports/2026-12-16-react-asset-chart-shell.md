# 2026-12-16 资产 K 线 / 分时 / 筹码终端壳层原生 React 迁移

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将资产详情页 K 线/分时/筹码终端的 DOM 壳层（工具栏、周期/复权/主图叠加 Tight B 精雕下拉、对比/标注浮层、顶部读数条、互斥骨架屏、副图标题/底栏、筹码统计/筹码龄面板及指标管理/指标参数/筹码设置三套弹窗）迁移为原生 React 组件 AssetChartTerminal.tsx / AssetChipPanel.tsx / AssetChartModals.tsx，通过受控视图模型与 ref 生命周期桥接 asset-chart.mjs 既有纯计算、ECharts 选项构建、区间统计与主题同步内核，ECharts 仅独占 [data-asset-echarts] 与 [data-asset-chip-chart] 画布节点；保留 asset-chart.mjs 原 renderMarketTerminal 与 createAssetChartController 导出供既有 50+ 单测兼容，不改动后端接口、权限边界或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"资产研究工作台的 DataHub 历史行情、复权、分时、筹码估算、区间统计、指标参数持久化与自选桥接均沿用 asset-page-bridge.mjs / asset-chart.mjs 既有纯计算与 API 契约，仅将终端 DOM 壳层交由原生 React AssetChartTerminal 渲染，不改动后端查询路由、快照隔离或存储结构。","diagrams":[]} -->

Product-Progress: not-required — 资产终端既有 K 线/分时/筹码 UI 壳层原生 React 迁移与 `UI_STANDARDS.md` 对齐，无新增产品模块、后端接口或依赖变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端原生 React 迁移（功能开发 / UI 重构）；验收范围为本机 macOS 构建、UI Token 预算门禁、路由与内联宿主守门、文档治理、项目约束检查、全量相关前端单测（含无 `shell-dist/` 预构建模式）及无头 Chrome 明暗实机验收；Windows / Linux 保持 `NOT_RUN`。
- **核心改动**：
  - 新增 `app/research_web/ui_frontend/src/AssetChartTerminal.tsx`、`app/research_web/ui_frontend/src/AssetChipPanel.tsx` 与 `app/research_web/ui_frontend/src/AssetChartModals.tsx` 并经 `entry.tsx` 导出，实现 100% 原生 React 的 K 线/分时/筹码终端壳层（零 `innerHTML`、零 `dangerouslySetInnerHTML`、零手写内联 `<svg>`、零状态圆点）：
    - 锁定 `34px` 顶部工具栏，左侧周期切换与 `1日..10日` 2 列紧凑精雕下拉，右侧 `.kline-toolbar-tools` 收拢 `前复权/后复权/不复权` 下拉、`MA/BOLL/裸K` 下拉（保留 `.rwb-sr-only` `<select>`、`data-kline-dropdown`、`data-asset-chart-action` 契约、4px 悬浮光学投影、纯明暗磁吸滑块、触发器零 `:active` 缩放与切值微滚字）、`对比` 标的检索/常用指数/自选浮层及 `标注` 多选浮层。
    - 顶部历史/分时读数条（含行内加载骨架胶囊）、主图指标读数与副图标题栏（加载态强制隐藏清空并与 `.asset-kline-loading-skel` / `.asset-chip-loading-skel` 严格互斥，同步调用 `main.clear()` 与 `chips.clear()`）、主图高度拖拽与纵轴缩放热区、底部副图指标开关条及配置方案快捷切换。
    - 原生 React 筹码面板（`筹码统计` / `筹码龄分析` / `设置` 页签与组成柱状条），以及全部改用标准 `<GlassModal>` 的指标管理、指标参数与筹码分布设置三套弹窗。
  - 更新 `app/research_web/ui/asset-chart.mjs`、`app/research_web/ui/asset-page-bridge.mjs`、`app/research_web/ui/shell-bridge.mjs`、`app/research_web/ui_frontend/src/AssetWorkspace.tsx`、`app/research_web/ui_frontend/src/workspace-types.ts` 与 `app/research_web/ui_frontend/src/styles/workspace-polish.css`：为 `createAssetChartController` 新增 `attachReactHost` / `syncReactChipHost` / `subscribe` / `getViewModel` / `actions` 桥接，React 挂载 `[data-rwb-react-chart="true"]` 时自动跳过旧版 `slot.innerHTML` 覆写并完整保留全部既有导出与计算逻辑。
  - 新增 `tests/javascript/research_web_asset_chart_react.test.mjs`，覆盖源码护栏、React 桥接生命周期、工具栏精雕下拉与浮层、读数条、互斥加载骨架、筹码面板与三套 `<GlassModal>` 弹窗交互，并在缺失 `shell-dist/` 时按 `RWB_REQUIRE_SHELL_DIST` 规范安全跳过构建态用例。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收保持 `NOT_RUN`。
