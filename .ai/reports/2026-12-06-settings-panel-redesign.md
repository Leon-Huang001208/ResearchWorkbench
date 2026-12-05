# 2026-12-06 设置中心全 11 页原生组件重构与后端兼容修复

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将设置中心全部 11 个子页（通用/外观/图表偏好/数据源/知识库与数据仓/通知渠道/本机应用/热点与事件/模型服务/运行与用量/研发进展）重构为统一原生 React .rwb-sp-* 分组卡片布局，修复侧栏泄漏、搜索关键词索引与弹窗模糊背景保持，并引入官方图标与 0ms 缓存，未改变底层路由协议或前后端接口边界。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"放宽 OpenAI 兼容模型服务端点校验以支持私有远端 HTTP 地址（保留 credential_mode=none 仅限本机回环约束），并在 DSHClient.list_subagents(activityOnly=True) 对缺失历史父会话且无孤儿子会话返回空列表，不改变鉴权或持久化架构。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"在 runtime/compatible-model.mjs 同步允许带 API Key 的远端 HTTP 兼容服务地址（无密钥模式仍强制本机回环），未改变 Runtime 执行管线、取消对账或工具安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"local-integrations","structure":"unchanged","reason":"将 Wind Excel 插件验证证据 TTL 从 5 分钟延长至 24 小时，减少重复自动化验证开销，保持显式授权与验证证据模型不变。","diagrams":[]} -->

## 宿主平台与验收范围
- 宿主平台：macOS（Mac mini）
- 任务类型：功能开发（设置中心 UI 重构与模型/本机集成兼容修复）
- 本平台验收范围：macOS 本地前端构建（`tsc --noEmit && vite build` + `shell-dist/build.json`）、JS 契约测试、项目约束检查、GitHub PR CI（`Research Web Checks` / `Project Constraints` / `Clean Web install (macos-15)`）及本机常驻 `8088/3081` 部署健康验收；Windows / Linux 原生验收保持 `NOT_RUN`。

## 变更要点
1. **设置中心壳层与导航修复**：弹窗模糊背景保留打开设置前的页面与侧栏（`workbench.tsx` `lastBackgroundRef`）；修复退出设置时 `运行时与协作` / `项目` 泄漏至主侧栏的问题（`module-navigation.mjs`、`SecondarySidebar.tsx`）；补全侧栏中英文搜索关键词索引与 `项目文档 ↗` 入口；样式文件由 `t3-style-settings.css` 更名为 `settings-panel.css`。
2. **全部 11 个设置子页原生化**：通用、外观、图表偏好（新增已保存配置方案覆盖更新）、数据源（本地高清图标 + 52 个公开来源双栏筛选）、知识库与数据仓、通知渠道、本机应用（入页自动验证与 24h Wind TTL）、热点与事件、模型服务（卡片式服务商切换、预加载缓存、品牌 SVG 与快速预设）、运行与用量（按区间缓存 0ms 切换）、研发进展（弹窗内原地切换与月份真实过滤）。
3. **后端与 Runtime 兼容修复**：`app/research_web/client.py` 避免历史父会话缺失时阻塞模型配置保存；`main.py` / `model_profile_registry.py` / `compatible-model.mjs` 允许带 API Key 的远端 `http://` OpenAI 兼容端点；`local_integrations/manager.py` 延长 Wind 验证 TTL 至 24 小时。
