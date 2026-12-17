# 2026-12-17 运行与用量选择清理、DataHub 失败观测与资产看盘 UX 优化

Product-Progress: not-required — 在既有运行与用量页面、DataHub 失败审计和资产看盘/主导航细节上做体验与稳定性优化，未新增独立功能模块或版本里程碑。

- **宿主机与交付范围**：Mac mini（macOS）功能开发；本平台本地验证 + GitHub `macos-15` Clean Web install + 通用约束与合同检查；Windows / Linux 原生真机与同平台 CI 保持 `NOT_RUN`。
- **任务 ID**：`rwb-selective-storage-cleanup-20261217`

## 变更摘要

1. **运行与用量「选择清理」分类勾选 + 展开逐条勾选**
   - `app/research_web/operations.py`：扩展 `GET /api/research/operations/storage?include_items=true&min_log_age_hours=24|168|720` 与 `POST /api/research/operations/storage/cleanup`（新增 `categories`、`item_ids`、`min_log_age_hours`，兼容旧 `scope`）。严格服务端白名单重新枚举与非符号链接容器删除，保护模板 `draft/`、`versions/`、活跃日志、运行中会话/任务与 `DSH 源码`。
   - `app/research_web/ui_frontend/src/OperationsWorkspace.tsx` & `styles/phase3-ops-overlays.css`：拆分为「可安全清理」与「历史产物（按需勾选）」两段分组，新增快捷预设、释放占比条、左侧发丝引导线、组内占比微条、筛选清空按钮与底栏 `close` / `trash` 图标按钮（0 新增 bare `px > 3px` / `#hex`）。
2. **DataHub 最近失败记录时间戳与真实脱敏错误码**
   - `app/research_web/workbench.py`：失败查询审计按安全 snake_case 白名单从 `execution_attempts` 与 `limitations` 提取脱敏错误码（避免缺失时落为 `unknown`），异常分支准确透出 `StoreError.code` 与显式来源。
   - `app/research_web/ui/ops-bridge.mjs`、`workspace-types.ts`、`OperationsWorkspace.tsx`：透传并展示每条失败记录的发生时间。
3. **资产模块单入口与全市场看盘零位移**
   - `app/research_web/ui_frontend/src/PrimaryRail.tsx`：「资产」收敛为单入口直达全市场看盘（`#/assets/search`），取消冗余二级菜单拆分。
   - `app/research_web/ui_frontend/src/AssetWorkspace.tsx`：移除顶栏多余「搜索」页签，首帧直接渲染 6 项资产分类页签（`自选 / 股票 / 基金 / 债券 / 商品 / 衍生品`）。
   - `app/research_web/ui/appearance.css`、`asset-layout.css`、`styles/batch4-research-depth.css`、`styles/workspace-polish.css`：恢复 `#main` `scrollbar-gutter: stable`（锁定全屏终端保留 `auto`），`.asset-landing-page` 改为 `min-height: 100%`，并移除叠加的 `translateY` 入场位移动画。
4. **工程规范沉淀**
   - `AGENTS.md`：明确 Mac mini UI/交互开发改完并 `build-ui` 后必须及时将 `18088` 开发预览切到活动工作树以便实时验收，合并清理前再切回主仓库。

## 结构复核

<!-- architecture-review {"group":"operations","structure":"unchanged","diagrams":[],"reason":"在既有 GET /api/research/operations/storage 与 POST /api/research/operations/storage/cleanup 接口上扩展可选参数与白名单选择清理，不新增进程、端点、数据库或存储拓扑变化。"} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","diagrams":[],"reason":"仅在 app/research_web/workbench.py 的既有 DataHub 查询审计记录中补充脱敏 snake_case 错误码与显式来源字段，不改变查询执行链路、存储模式或外部调用边界。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"在既有 React 运维、主导航与资产工作区组件及样式中优化选择清理面板、失败时间展示、资产单入口与滚动条稳态，不新增一级路由、前端依赖或新的后端通道。"} -->
