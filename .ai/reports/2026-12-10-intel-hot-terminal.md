# 2026-12-10 实时资讯与热点洞察买方终端升级结构决定

宿主为 macOS Mac mini；本记录对应 PR #428（实时资讯双模式与热点洞察 27 条主线无框买方终端升级），不涉及部署、常驻服务切换或 Windows/Linux 原生平台验收。

## 变更范围

- 后端：`app/research_web/hot_insights.py`、`app/research_web/hot_routes.py`、`app/research_web/aihot_remote.py`、`app/research_web/discovery/opinions.py`、`app/research_web/discovery/routes.py`
- 前端：`app/research_web/ui/app.mjs`、`app/research_web/ui/intel-bridge.mjs`、`app/research_web/ui_frontend/src/IntelWorkspace.tsx`、`app/research_web/ui_frontend/src/workspace-types.ts`、`app/research_web/ui_frontend/src/styles/phase3-intel.css`
- 回归：`tests/research_web/test_hot_insights.py`

## 结构决定

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 IntelWorkspace 与 shell 入口内扩展无框四象限/热力图、主线矩阵/表格、对比抽屉与 shell.js 瞬态 503 重试，不改变顶层路由、React 外壳边界或 256 KiB 入口预算，原 UI 架构拓扑保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"hot","structure":"unchanged","reason":"在既有 hot_routes 与 hot_insights 只读聚合层内扩展 27 条全量主线合并、按需卖方增强、轻量主线追踪 CRUD 与免部署 aihot.news 远程只读适配器（aihot_remote.py），原本地 Hot 引擎进程隔离与安全边界保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"仅在 discovery 路由下新增只读机构观点聚合端点（opinions.py）与内存主线匹配投影，复用既有 DataHub 只读查询与静默窗口降级，不改变跟踪调度、权限或持久化架构。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"仅在 api_parameter_docs.py 补齐新增热点/AIHOT 路由参数说明并重建 OpenAPI 快照，不改变既有 API 认证、响应结构或服务边界。","diagrams":[]} -->
