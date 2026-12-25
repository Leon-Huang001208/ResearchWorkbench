# P3 AI Autonomous Data-Source Onboarding（R1 / R2 / R19）

本批在独立工作树 `codex/p3-ai-onboarding` 完成 R1、R2 与 R19 AI 自主数据源接入引擎、HTTP 契约、可断点恢复工作区 UI 及 CI 分片同步：

1. **后端自包含包（`app/research_web/datahub/onboarding/`）**：
   - `discovery_triage.py`：候选来源许可/费用/存储/再分发权利自动分诊（绝不自动接纳付费/受限/未知许可源）、能力增益查重、待决队列去重与主动缺口发现。
   - `doc_mapping.py`：带精确出处（`doc_url`/`section`/`extracted_at`/`excerpt_hash`）的结构化文档解析、外部文档提示注入中和、候选语义映射与金标样本等价性核验。
   - `admission.py` & `drift_monitor.py`：四层最小维护实现规划（`reuse -> declarative_config -> adapter -> hot_pluggable_plugin`）、L1–L4 分层准入门（通过 L4 立即参与自动选源且不改长期默认源）及结构/缺失字段/空值/延迟/单位量级持续漂移监测。
   - `workspace.py`：严格惰性 SQLite 状态机（`__init__` 零文件系统 I/O）、步骤检查点断点恢复与长期默认源显式审批门禁（`403`/`409`）。
2. **HTTP 路由与文档同步**：`app/research_web/datahub/onboarding_routes.py` 挂载于 `/api/research/datahub/onboarding/*`，受 `X-Research-User-Action: ?1` 与 `64 KiB` 写保护，参数说明写入 `api_parameter_docs.py`，并同步 `architecture-map.json`、`api-reference.json`、API Atlas 与 `py_file_index.md`（761 操作 / 853 参数）。
3. **前端工作区（`OnboardingWorkspacePanel.tsx`）**：遵循 `UI_STANDARDS.md` 挂载至 `DataHubCenterWorkspace.tsx`（完整保留既有八模块页签），配套 `tests/javascript/research_web_p3_ai_onboarding.test.mjs`（含 clean-checkout `shell-dist` 守卫）。
4. **CI 分片与校验**：登记 `tests/research_web/test_p3_ai_onboarding.py`（`357 -> 358`）。

<!-- architecture-review {"group": "datahub", "structure": "unchanged", "reason": "新增 app/research_web/datahub/onboarding/ 自包含包与惰性 SQLite 工作区均收敛在既有 DataHub L1 域边界内，零新增外部依赖、零 core.contracts.* 顶层导入、不改变跨模块单向依赖方向。", "diagrams": []} -->
<!-- architecture-review {"group": "research-api", "structure": "unchanged", "reason": "在现有 FastAPI 应用 main.py 挂载 /api/research/datahub/onboarding/* 路由并复用既有 X-Research-User-Action: ?1 与 64 KiB 写保护及 OpenAPI 参数文档机制，不新增进程、端口或鉴权拓扑。", "diagrams": []} -->
<!-- architecture-review {"group": "ui", "structure": "unchanged", "reason": "OnboardingWorkspacePanel.tsx 构建于既有 React 壳层 datahub-center 目录与统一 Design Tokens 内，以可展开工作区挂载于 DataHubCenterWorkspace.tsx，完整保留既有八大模块页签与路由表。", "diagrams": []} -->
<!-- architecture-review {"group": "documentation", "structure": "unchanged", "reason": "仅扩展既有 documentation_center.py 与 build_research_web_api_atlas.mjs 中的 datahub 路由前缀匹配（/datahub/ -> datahub），同步 SSOT 快照与静态页面，未变更文档中心页面清单或 CSP 隔离边界。", "diagrams": []} -->
<!-- architecture-review {"group": "verification-workflow", "structure": "unchanged", "reason": "仅将新增 tests/research_web/test_p3_ai_onboarding.py 登记入既有 4 路 LPT 分片（357 -> 358）、权重表与 ci_scope.py 映射，不修改 CI workflow 拓扑或平台派发门禁。", "diagrams": []} -->
