# 2026-12-16 资产详情页右侧 Wind 栏与顶部搜索框原生 React 迁移

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将资产工作区右侧 Wind 高密度行情栏（asset-wind-rail.mjs DOM 拼接）与标的代码/简称/简拼搜索框（asset-search.mjs DOM 拼接）迁移为原生 React 组件 AssetWindRail.tsx 与 AssetSearchBox.tsx，接入 AssetWorkspace.tsx、asset-page-bridge.mjs、shell-bridge.mjs 与 workspace-types.ts，严格遵循 UI_STANDARDS.md（零 innerHTML / 零 dangerouslySetInnerHTML / 零业务内联 svg / 零状态圆点 / 互斥骨架 / 下方 4px 光学阴影下拉），保留 asset-wind-rail.mjs 与 asset-search.mjs 纯函数导出以兼容既有契约单测，不改动后端路由、拓扑、依赖或工作流。","diagrams":[]} -->

Product-Progress: not-required — 资产工作区既有右侧 Wind 行情栏与标的搜索框的原生 React 迁移及 UI_STANDARDS 对齐，无新增产品模块、后端接口或权限边界变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端原生 React 迁移（功能开发 / UI 重构）；验收范围为本机 macOS 构建、UI Token 预算门禁、路由完整性检查、文档治理、项目约束检查与全量相关前端单测（含 `RWB_REQUIRE_SHELL_DIST=1` 及无 `shell-dist/` 双态验证）；Windows / Linux 保持 `NOT_RUN`。
- **核心改动**：
  - 新增 `app/research_web/ui_frontend/src/AssetWindRail.tsx`（含 `AssetWindRail`、`AssetWindRailHeadTools`、`AssetWindRailLiveStamp`），消费 `buildWindRailViewModel` 结构化视图模型，实现双栏/单栏切换、五档盘口与手/额切换、行情/估值/均线量能/资金两融/核心财务及六期小柱图/一致预期/公司概况/最新公告与快讯、单栏「基本/资金/快讯」键盘可导航页签、F9 跳转与互斥加载骨架屏，严格零 `innerHTML`、零 `dangerouslySetInnerHTML`、零手写 `<svg>`、零装饰状态圆点。
  - 新增 `app/research_web/ui_frontend/src/AssetSearchBox.tsx`，原生 React 实现 A 股及多资产代码/名称/拼音首字母搜索、NFKC 归一化、防抖与 `loading`/`stale` 轮询、`AbortController` 切股/切账号竞态取消、最近浏览记录与清空、键盘 `↑`/`↓`/`Home`/`End`/`Enter`/`Esc` 巡航及下方 4px `--glass-menu-shadow` 光学阴影浮层，保留 `data-asset-search-slot` 契约并声明 `data-rwb-react-asset-search="true"`。
  - 更新 `AssetWorkspace.tsx`、`workspace-types.ts`、`entry.tsx`、`asset-page-bridge.mjs`、`shell-bridge.mjs`、`app.mjs`（仅增传 `assetBridge`，总字节保持 256 KiB 预算内）、`appearance.css` 与 `batch4-research-depth.css`：在 React 挂载 `[data-rwb-react-wind-rail="true"]` 与 `[data-rwb-react-asset-search="true"]` 时跳过旧版 `innerHTML` 渲染与重复点击监听（保留数据静默预取），避免双份挂载或 DOM 冲突；完整保留 `asset-wind-rail.mjs` 与 `asset-search.mjs` 纯函数导出兼容存量单测。
  - 新增 `tests/javascript/research_web_asset_rail_search_react.test.mjs`，使用规范 `RWB_REQUIRE_SHELL_DIST` 守卫，覆盖源码静态护栏、桥接防冲突守卫与 React 19 实挂载交互测试。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收保持 `NOT_RUN`。
