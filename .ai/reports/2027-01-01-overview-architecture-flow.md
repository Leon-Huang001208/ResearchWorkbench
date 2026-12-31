# 总览实时 2D/3D 架构与数据流指挥台交付报告（2027-01-01）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：功能开发与 macOS 本平台验收（Windows / Linux 原生适配与跨平台 CI 保持 `NOT_RUN`，由对应设备接手）。
- **分支与合并基线**：`codex/today-live-architecture-flow`（已合入最新 `origin/master` 基线 `7be536235`）。
- **核心变更**：
  1. **只读架构自省与实时多跳流（`app/research_web/architecture_topology.py`、`main_parts/{routers,middleware}.py`）**：基于实时 FastAPI 路由表、Python AST 导入分析与运行态内存事件环，提供 19 模块分层拓扑、全 19 模块 3–4 层内部钻取（带线程安全静态 TTL 缓存，热响应 `<15ms`）、全中文 Git 架构演进与改动文件列表、严格限域只读 `code-peek` 预览、过滤被动 GET 轮询噪音的多跳 SSE 脉冲流，以及核心已启用源异常与可选扩展源告警分层降噪。
  2. **2D/3D 全对等总览指挥台（`ArchitectureFlowWorkspace.tsx`、`Architecture3DCanvas.tsx`、`architecture-topology-model.ts`、`styles/architecture-flow.css`、`TodayWorkspace.tsx`）**：全局将「今日总览 / 今日」统一更名为「总览」（保留 `#/today` 别名与单测受控模式兼容），实现 1:1 架构蓝图加载骨架、左栏去重 `态势`、2D/3D 全对等交互（宽屏满幅展开 3D 校园、统一底部 `-15m … 实时` 悬停预览与点击多跳回放、3D 悬停因果聚焦/角标 `i`/右键插图钉、大/小模块双入口自适应详情抽屉与只读源码预览、红/黄菱形门控悬停说明与真实阻塞清单、全中文演进历史展开改动文件、`/` 全局秒搜、FinGPT `queuePrompt` 预填且不自动发送），暗/亮双主题保持全站 `barePx=0/0`、`bareColor=0/0`。
  3. **治理与 CI 同步**：在 `docs/architecture/research-web/architecture-map.json` 登记 `architecture_topology.py` 及 6 项只读接口，在 `scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json` 与 `scripts/ci_scope.py` 登记 `test_architecture_topology.py`（`403 → 404`），并同步 Python 文件索引与相关模块文档。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有总览路由（#/overview，保留 #/today 别名兼容）下落地 2D/3D 实时架构与数据流指挥台，沿用既有 Vite 懒加载壳层、UI Token 契约（barePx=0/0、bareColor=0/0）、无 innerHTML 安全边界与 queuePrompt 预填协议。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 main_parts/routers.py 与 main_parts/middleware.py 挂载 6 项 /api/research/operations/architecture-* 只读端点与只读非侵入 HTTP 流观察器，保持既有单进程 FastAPI 拓扑、鉴权模型与隔离边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"operations","structure":"unchanged","reason":"新增只读架构拓扑自省模块 architecture_topology.py 与沙箱限域 code-peek，不引入任何破坏性运维操作或绕过既有观测权限边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"向既有四路加权分片与 ci_scope 登记离线测试 test_architecture_topology.py（403→404），不新增 workflow、job、runner 或修改作业时限。","diagrams":[]} -->
