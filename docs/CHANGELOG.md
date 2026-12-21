# Changelog

<!-- product-progress:generated:start -->
## 产品交付快照（自动生成）

进展截至 2026-12-19。以下记录来自版本内结构化内容；源码交付不等于当前环境已启用。

- 2026-11-05 **新增 · 事件时间线与日历研究**：将事件线索、人工确认和日历研究串联，明确展示证据覆盖与研究资格。（[交付依据](https://github.com/Leon-Huang001208/ResearchWorkbench/pull/264)）
- 2026-11-05 **新增 · 只读研究资料接入**：通过受控授权向兼容客户端提供只读研究资料，支持查看和撤销应用授权。（[交付依据](https://github.com/Leon-Huang001208/ResearchWorkbench/pull/268)）
- 2026-10-30 **新增 · 专业协作研究**：在 FinGPT 内提供有预算边界的专业协作入口，并分别显示节点、尝试与用量状态。（[交付依据](https://github.com/Leon-Huang001208/ResearchWorkbench/pull/246)）
- 2026-10-29 **新增 · 从本地 CSV 导入自选**：先预览、处理重复与同名证券，再确认批量追加到自选列表。（[交付依据](https://github.com/Leon-Huang001208/ResearchWorkbench/pull/247)）

<!-- product-progress:generated:end -->

- 2026-10-19 报告恢复：支持精确Decimal参数和JSON操作数、准确来源定位，增加task/contract绑定的只读证据便利投影；Host独立评分及真实失败状态保持。

本文件只记录用户可见的现役产品变化。实现过程、任务状态、架构评审流水和验收细节进入 `.ai/reports/`；2026-09-17 以前的完整历史流水保存在 [历史 Changelog](archive/history/changelog-through-2026-09-17.md)。

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)。仓库当前仍使用 `0.1.0` 包版本，因此未正式发布的变化统一记录在 `Unreleased`。

## [Unreleased]

- 2026-11-23：私网 MCP 候选新增独立授权的公开金融查询、快照状态与取消接口；原冻结资料只读权限不扩张。已验证隔离研究样本，生产接管、完整历史和 PIT 资格分别验收。

- 修复私网事件工作台手动操作的明确意图头转发，并恢复市场同页旧行情入口；身份、同源、Host拒绝及关闭开关保持，实际常驻补丁与页面验证另行记录。

### Added

- 2026-12-21：交付 Logic OS Phase 2 四源共识迁移雷达与全站闭环：新增 `radar_engine.py`（盘面异动反查、7D/30D 词频突变、海外龙头定价锚与观察池双触发自动巡检）与 `attribution_engine.py`（单点丰富 `GET /api/research/pit-cockpit/journal` 逻辑红灯告警与 Beta/Alpha 归因拆解，并反哺 `logic_source_credits` 胜率与 60D Alpha）；新增 `LogicRadarPanel.tsx`、今日裁决双页签与可折叠信源信用账本，打通情报 `送入逻辑拆解`、`PitCockpitWorkspace` 逻辑档案绑定/告警/归因重算及 `转报告草稿`→研报工作台预览与反向关联研报，零新增第三方依赖。

- 2026-12-21：交付「逻辑」模块 Logic OS Phase 1 与全站导航轻归位：新增 `app/research_web/logic/` 后端底座（主线图谱、统一标的生命周期与跨界观察池、命题/证伪日历与跨源冲突、三段式投料拆解与 L0 财报/PIT 撞库、跨版本假低估 Diff、信源信用账本与硬事件时间窗）及纯 React `LogicWorkspace` 三大视图与全局投料拆解抽屉；资产页 `StockResonancePanel` 填满 `wiki_era_slot` 并与 Logic OS 双向同步七维主观修订，`HarnessBridgeWidget` 扩展三大买方投委会预设；市场精简为 3 项，投研指挥舱与宏观择时无损迁入策略前两位并保持全部旧链接无感重定向，零新增第三方依赖。

- 2026-12-03：完成 Research Web UI 第三阶段全量组件化改造（M1–M6）：在 `app/research_web/ui_frontend/src/` 新增 `workspace-utils.tsx`（`sanitizeHref`、`SafeMarkdown`、`DataTable`）、`EventLabSection.tsx`、`IntelWorkspace.tsx`、`SimulationWorkspace.tsx`、`SkillsWorkspace.tsx`、`ReportsWorkspace.tsx`、`OperationsWorkspace.tsx`、`ProgressWorkspace.tsx`、`AccountHistoryWorkspace.tsx` 与全局浮层 `OverlaysHost.tsx`，配套四个纯投影桥接模块（`intel-bridge.mjs`、`simulation-bridge.mjs`、`skills-reports-bridge.mjs`、`ops-bridge.mjs`，经 `shell-bridge.mjs` 统一导出）与严格令牌样式模块 `styles/phase3-*.css`；主工作台全面消除业务 `LegacyMarkup` 运行时依赖，同时保留 `LegacyMarkup` 单测兼容回退、WeKnora 原生 `preserveFinGPT` iframe、`[data-plugin-workspace]` 空叶挂点与 `iframe[data-native-framework]` 宿主。

- 2026-12-03：完成 Research Web UI 第二阶段改造（R1–R4）：在 `app/research_web/ui_frontend/src/` 新增 `FinGPTWorkspace.tsx`、`MarketWorkspace.tsx`（含 6 视图与 ECharts 生命周期）与 `AssetWorkspace.tsx`（含 Chart.js 资金流与 `rwb-watchlist-import`），保留原生 WeKnora `preserveFinGPT` iframe、IME 组合安全与全部既有 `.mjs` 导出及测试钩子；补齐设置工作台后端闭环，新增 `DELETE /api/research/delivery-channels/{channel_id}`、`POST /api/research/delivery-channels/{channel_id}/test`（SSRF IP 固定、5 次/60s 限流、幂等键与脱敏错误）、`GET/PUT /api/research/appearance`（账号级外观同步与本机降级）、`ext_finance_mcp` 在线握手校验、`POST /api/research/runtime/refresh`（进程内诊断刷新，受租户门禁）与 `POST /api/server/discovery-tracking/control`（管理员受控操作，主常驻实例保护 `409`）。

- 新增八个独立股市分析 Skill，覆盖群体心理、行为金融、市场博弈、微观结构、资金仓位、预期差、政治政策和跨市场比较，可支持事件推演与盘中判断。

- 2026-12-02：完成 Research Web 第一阶段磨砂通透工作台（M1–M4）：引入 `app/research_web/ui_frontend/`（React 19 + TypeScript 5.9 + Vite 7）构建管线与 `shell_assets.py` SHA-256 校验，提供 13 个基础共享组件、`PrimaryRail` / `SecondarySidebar` / `Topbar` / `ContextPanel` 核心壳层与 8 页签设置工作台（`general`、`users`、`model`、`data`、`local`、`channels`、`hot`、`docs`）；新增主题切换及玻璃质感、动效、界面密度、对比度、字号缩放与主导航栏模式 6 维偏好及一键恢复默认，并补齐 `ext_finance_mcp`、Tabbit CLI、Runtime 诊断、外发交付渠道、图表默认偏好与发现追踪诊断界面交互。

- 2026-11-06：新增默认未配置的 WeKnora 研究资料接入候选，提供个人绑定、原文检索、报告范围及不可变证据接口，并在数据设置中显示真实待验状态。金融数据、模板底稿及正式报告继续保留 RWB；第三方部署、资料迁移、界面零生成和完整报告尚未验收。

- macOS 常驻资产观察支持固定已审版本的显式联合部署，保留原恢复事务，并将未完成的资产/DataHub查询纳入停机保护。

### Changed

- 2026-12-03：完成 Research Web UI 第四阶段高密度表格键盘可达性与窄屏布局收敛（R1）：为 `workspace-utils.tsx`（`SafeMarkdown`）、`MarketWorkspace.tsx`（`DataTable` 及 6 处调用）、`AssetWorkspace.tsx`（`AssetTable` 及 2 处调用）与 `OperationsWorkspace.tsx`（`已确认日程`）补齐 `.market-table-scroll` 的 `tabIndex={0}`、`role="region"`、语义化 `aria-label` 与 `<th scope="col">`；在 `styles/shell.css` 新增 `.market-table-scroll:focus-visible`（`var(--focus)`）焦点环及 `.rwb-card > header` / `.rwb-card-actions` 换行与 `min-width: 0; max-width: 100%` 约束，消除 `390x844` 窄视口下 `#/settings/general` 与表格容器横向溢出。

- 2026-12-03：完成历史 `app/web/` 第二阶段退场（32 -> 22 个文件：17 JS + 5 模板/静态资源），删除 10 个归档与过渡 JS 模块并清理 `templates/index.html` 与 `static/js/app.js` 对应引用与 DOM 容器；通用设置外发请求统一走 `core.mjs` `api.request` 同源身份头，移动端（`<=1050px`）导航抽屉不再覆盖已同步的桌面 `railMode` 偏好。

- 2026-12-02：将 `app/research_web/ui/` 视觉系统由旧 Codex 暖灰风格切换为受 T3 Code 移动端启发的冷色磨砂通透工作台，并抽离 `shell-bridge.mjs` 等 6 个独立前端控制器以保持 `app.mjs` 静态体积预算与既有业务模块插槽兼容。

- 2026-10-21：资产观察改为原生 SVG 行情工作区，集中证券身份、自选、报价及概览/财务/资金/股东/新闻/公告/资料专题；新闻和公告迁入证券页并兼容旧地址。支持单区块显式刷新，失败或中断保留旧快照与真实状态；财务最新一期和行情范围继续明确显示。

- 2026-10-20：FinGPT 网页研究统一系统报告配方；系统处理派生计算、数字声明和引用笔记，按冻结要求生成HTML/Word等格式与真实数值表格。来源、分析、质量检查和版本绑定仍独立验收，旧报告和DSH执行保持。

- 2026-10-19：旧会话可只读使用当前审核过的报告 SDK，生成及修订无需重建会话或覆盖原资源；脚本写入范围和质量检查保持。

- 2026-10-19：Host 抓取的网页正文保留真实来源和日期，关闭 web 范围后不会经上传附件别名取得核验通过；普通上传文件及历史原位保留。

- 2026-10-19：报告脚本支持受限数据配方，统一数值声明、独立 Summary 计算和真实父来源，修复 NIST 控制工作簿标识及同期间已核验声明误报；恢复失败时不暴露混合版本报告，真实缺口继续保留。

- 2026-10-19：修复研究脚本证据映射和重复父来源格式问题，提供原子Summary工作簿与完整Markdown渲染；补充CPI实际历史月值/百分点和NIST原文观测。治理提示依冻结要求选择，原质量硬门及真实未核验状态保持。

- 2026-10-19：研究报告增加规范来源、计算声明和笔记引用预检查，以及现金流对账和利率单位工具；工作簿验收区分明确展示舍入与真实数值错误，正确处理说明表造成的尾部空列。未核验内容继续保留缺口。

- 2026-10-12：Docker 新构建和测试资源使用可读名称与用途标签；增加默认预览的项目资源清理入口、上一接受镜像保护、数据卷归档恢复校验及任务收尾约束。

- 2026-09-29：Research Web 启动诊断增加损坏环境后备入口、真实进程与监听归属核对、stale 状态恢复和完整页面资源就绪门；模型未配置时仍可打开设置页，浏览器打开失败会明确提示 URL。
- 2026-09-17：Actions 免费额度治理改为分层路由；普通 Research Web 回归迁到 Ubuntu，Bootstrap／Windows／Desktop 仅由对应路径触发，Tabbit 保持手动，并将 Web 证据保留期缩短为 3 天。该变更在额度重置前仅保留为 local-only 提交。
- 2026-09-17：`Research Web Tabbit Verify` 暂停普通 push／pull request 自动触发，仅保留手动运行；双平台合同套件保持不变，轻量触发器契约继续由 Project Constraints 自动验证。
- 2026-09-17：建立唯一文档门户和机器可读治理清单；当前、生成、历史、包内与待清理文档不再混用。
- 2026-09-17：Research Web 成为 README、架构和开发映射中的唯一当前产品入口；旧 FastAPI／PostgreSQL 与桌面说明降级为兼容参考或历史。
- 2026-09-17：文档同步门禁改为按源码区域更新权威文档，并增加未分类 Markdown、重复权威、断链、退役命令和生成索引漂移检查。
- 2026-09-17：根 README 改为 Web-only 安装、启动、迁移和产品导航入口，并加入可复核的 README 影响回执。
- 2026-09-16：Web 一键环境固定项目专属 Python/Node/DSH/CJPY 依赖，并提供 `rwb web doctor`。
- 2026-09-16：DataHub Provider 与统一集成协调器完成现有公开来源闭环；专业来源仍按真实授权和探测结果显示状态。
- 2026-09-14 至 2026-09-16：加入 Gold／Dollar 研究框架、Method 层和 CPU 有界研究 Skill；框架定义和快照保持领域专用。

### Removed

- 2026-12-03：完成第四阶段桌面端与历史旧入口 `app/web/` 整体退役（R2）：移除 `app/web/` 剩余全部 22 个文件（`22 -> 0`，原 34 文件全部退场），从 `app/api/main.py` 移除 `NoCacheStaticFiles`、`/static` 静态挂载与 `GET /` 模板路由（保留 `/_version`、`/health` 与 `/api/*` 后端接口，访问 `/` 与 `/static/*` 返回 `404`）；同步移除 `src-tauri/`、`desktop/`、`scripts/desktop/`、`scripts/run_asset_search_e2e.sh`、`.github/workflows/desktop-{verify,release}.yml`、`pnpm-lock.yaml` 与 23 个历史静态/桌面测试文件，并清理 `package.json`/`package-lock.json`/`scripts/ci_scope.py`（移除 `skip` 模式）/`scripts/check_doc_sync.py`（移除 `app/web/` 规则）/ `.agents/` 中的已退役桌面引用。

- 2026-12-02：盘点历史兼容入口 `app/web/` 全部 34 个文件后，删除 2 个零引用 Class A 死文件（`app/web/static/script.js` 与 `app/web/static/js/closed-loop.js`），保留其余 32 个仍被 `app/api/main.py`、桌面 sidecar 与回归测试使用的文件并补充退场路线与静态交付回归测试。

### Security

- 密钥继续只进入产品设置和操作系统凭据库；文档、迁移、日志和备份说明均不复制秘密。
- Research Web、DataHub、MCP 和文件读取继续使用回环、固定目录、路径身份与显式授权边界。

## 历史版本

- [2026-09-17 以前的实现流水与 v0.1.0–v0.4.0 记录](archive/history/changelog-through-2026-09-17.md)

路线图不属于 Changelog。只有已经批准且仍有负责人、验收和当前状态的计划，才应进入独立的现役规划入口；本轮未发现满足该条件的统一路线图。
