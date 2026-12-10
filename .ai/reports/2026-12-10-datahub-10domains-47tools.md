# 2026-12-10 DataHub 十域 47 工具重构与多源供应商接入结构决定

宿主为 macOS Mac mini；本记录对应 DataHub 10 域 47 规范工具收敛（移除全部 `qa_only`/`planned` 占位并统一工具命名）、华源金工只读 MySQL / 国盛金工 GSDatabase / 知丘 31 数据集与多账号池接入、文档中心与 Skills 全量同步，不涉及部署、常驻服务切换或 Windows/Linux 原生平台验收。

## 结构决定

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在既有 DataHub Broker/Catalog/Contracts 边界内收敛为 10 域 47 规范业务工具，接入华源 MySQL、国盛 GSDatabase 与知丘只读供应商并保持原有 fail-closed 凭据与快照隔离，不改变跨模块依赖拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"入站 MCP 任务契约同步映射到 10 域 47 规范工具清单，OAuth 权限范围与只读协议边界保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅同步 SkillsWorkspace 10 域 47 工具目录标签、SettingsWorkbench 数据源图标/说明、connections.mjs 账号池表单以及既有行情/资产脚本的工具名切换，不改变 React 外壳与路由结构。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"仅将 market_service/calendar_insights/research_insights 等既有服务中的旧工具标识符切换至 47 规范工具名，HTTP 路由与响应边界保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"files","structure":"unchanged","reason":"仅同步 research_evidence 等模块的规范工具名引用，不改变文件存储路径、快照格式或沙箱隔离规则。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"同步刷新 runtime/datahub-tools-schema.json、datahub-tools-docs.json 与 research-tools.mjs 47 项工具清单，原有 DSH 运行时与安全执行协议保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"同步更新 45 项内置 Skill 与 seeds/tools 中的 DataHub 规范工具名引用，能力目录架构与审批模型保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"同步更新 scenarios/contracts.json 与工作台测试中的规范工具名，不改变会话、交接或研究包工作流结构。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"将文档中心工具参考页由旧 7 域 reference-mcp 重命名为 10 域 reference-datahub-tools 并重建静态 HTML 与导航清单，文档中心阅读器架构保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"frameworks","structure":"unchanged","reason":"仅更新 frameworks/sources.py 与 framework_evolution/registry.py 中的规范工具名引用，框架演进状态机保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅更新 documentation_ci_scope.py 与文档构建脚本中的固定页面白名单以匹配 10 域 47 工具参考页，不新增 CI 作业、runner 或超时。","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"仅同步发现/研究聚合层中的 DataHub 规范工具名引用，原有发现管道与权限模型保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"仅同步 event_timeline/sources.py 中的规范工具名引用，事件时间轴与研究隔离边界保持不变。","diagrams":[]} -->
