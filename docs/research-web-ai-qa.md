# FinGPT

> **2027-01-01 Vibe Investing Batch 1（RSI-600 本地 MCP 16 工具 + 持久化工作空间分栏 + 划选即问）**：`fingpt_harness/mcp_bridge_parts/local_router.py` 在 `/mcp/harness` 的 `tools/list` 与 `tools/call` 中接入 `rsi600_tools.py` 全部 16 项租户隔离 RSI-600 工具（`owner_scoped=True`、`live_execution_enabled=False`，空/未识别 `owner` 失败关闭 `owner_required`）；`FinGPTTerminal.tsx` 与 `FinGPTWorkspace.tsx` 接入懒加载 `VibeWorkspaceSplitPane` 分栏切换与 `subscribeSelectToAsk` 划选预填总线。

> **2026-12-31 阶段 C 资产/基准单一注册表收口**：`fingpt_harness/compare_prefetch.py` 的 `_OVERSEAS_INDEX_META` 与 `_BENCHMARK_DISPLAY_NAMES` 改由纯标准库 L0 单一注册表 `core/asset_registry.py` 统一派生，消除与 DataHub / 离线引擎之间的重复维护，不改变 `/compare` 协议、工具目录或交互流程。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"compare_prefetch.py 仅将静态海外/基准指数名称映射改为读取 core/asset_registry.py 单一注册表，不改变 FinGPT 编排、路由、权限或快照边界。","diagrams":[]} -->

## FinGPT 搜索终端

指数查询保留明确的交易所，`000300.sh` 与 `000300.SH` 指向同一指数。单个指数不从裸数字推断交易所。沪深大盘概览可用 `index_set=core-v1`。分时只支持单个沪深指数，不能混入批量目标或指标字段，以免误取快照。

切换模型会更新新研究的默认连接，已有会话保留原绑定。激活已保存连接时，凭据检查前后分别读取最新会话列表，同一轮内复用列表核对子任务。已删除的失败会话无需恢复即可切换。系统仍会检查正在运行的任务、待处理交互和文件交付，交付未结束或状态无法确认时保留原连接。

普通研究的规划、笔记、提纲和复核请求若在完整数据帧之间断流且缺少结束标记，丢弃该步骤的部分结果，保留其他步骤的证据。主回答、内容过滤、授权拒绝和未完成的工具调用仍报告失败。

对可识别的沪深个股和机器人板块研究，先按授权范围取得行情、逐股财务和前复权日线，再搜索公告或研报。默认机器人样本为汇川技术、埃斯顿、机器人、绿的谐波、双环传动和新时达，仅用于对照。562500 和 510300 是 ETF 代理，按同一观察区间比较未复权单位净值。个股输入代码优先，简称需要唯一匹配。独立问题不带入上一轮行业。手动技能、历史时点和正式报告仍遵循原约束。

侧栏首个入口 `#/fingpt?view=ask` 使用同一账号会话 API。新研究默认走项目已有 AlphaDesk 问答编排。旧 `#/qa`、原生工作台和专业协作继续遵循原有开关、预算与历史归属。

- 选好技能后可上传附件、粘贴截图或拖入文件。首次创建会话时，终端会把问题、技能和参数移动到新会话草稿，不在首页重复保留。当前标签页刷新后可恢复同一账号、同一会话的未发送草稿。提交结果未知时，按原参数重试沿用同一请求标识，系统不会自动重发。外置 Harness 工作区的 `uploads/` 与 `references/` 为只读用户输入目录：`list_partitioned_files` 仅将 `uploads/` 与已登记在 `fingpt_inputs.json` 的引用归为 `input_files`，Skill 自动同步的 `references/skills/` 保留为内部只读参考资产，Agent 误写入 `references/` 的未登记文件归入 `artifact_files` 而不再冒充知识库附件；深度研究提示词同时要求每完成子项或专题过程笔记立即把 `artifacts/todo.md` 勾选为 `- [x]`。
- 普通 FinGPT 会话的模型明确返回正文达到长度上限时，最多再续写一段。续写只处理文字，不再检索，也不会写入新工具结果。模型过滤、未完成的工具调用和中途断线不会触发续写。仍未完成的稿件不能作为最终报告导出。
- 快速问答至多两轮模型选工具，普通问题最多六次业务读取，综合研究最多十四次，目录查询单独计数。匹配配方时按指定步骤取证，宿主每轮仍限制 48 次工具调用。最后一轮关闭选工具，直接给出判断和局限。
- 普通本机问答遇到临时故障、来源未配置、空结果或部分覆盖时，通过 [DataHub 补查](DATA_SOURCES.md#fingpt-本机临时故障补查)。授权拒绝、历史时点、用户指定供应商的查询不扩大范围。结果按原始快照和记录编号引用，研报书目与 PDF 首页分别标注。
- AI 应用行业验证按主题和公司分别检索。未点名公司时，默认采用六家 A 股研究样本，财务取报告期与上年同期，增速仅在正基数下计算。追问补数据时保留最近的研究问题，排除更早的其他话题。公司总量、分业务数据和假设情景分别表述。
- 未指定地区的独立宏观展望默认按中国口径调取增长、物价、景气和货币数据。明确的简答要求仍然优先。展望、前景及完整报告类问题放宽快速问答的篇幅；若模型明确报长度耗尽且尚无正文或工具片段，可用既有材料再请求一次纯正文，不重复检索。
- 研究模式与 Agent 可拆解 3 至 7 个子问题，最多同时处理三个。每轮规划仅看到本轮授权的工具名，单个模型请求最多声明 32 个工具。快速问答根据主题、手选范围和技能步骤挑选工具。数据库原生查询与脚本仍在 DSH 上执行。
- 已提前获取公司样本的主线研判按现有证据分工整理笔记，再由复核步骤补证。普通 MiniMax M3.1 终端对话沿用原版额度参数，成稿阶段最多 16000 输出令牌，验收预算仍沿原合同。模型过滤和重复截断不会标记为成稿。
- 要查面对面原文时，可指定人物、资料类型和关键词。DataHub 的 `desk_wiki` 仅接受本机批准的知识库节点，读取飞书分卷并附标题、位置与版本。飞书同步目录用 `desk_collections`，人物介绍用 `desk_persona_catalog`，不得将风格设定当作本人发言。
- 研究步骤按实际发生顺序记录，资料请求、笔记、清单更新和最终稿分开显示。研究模式汇总笔记和大纲，Agent 复核缺口后成稿。单个数据查询失败记录在检索行。结论和数字只应引用实际获得的材料。
- 对研报、公告和资讯，取数结果有标题时按快照行分配引用编号。无标题的财联社快讯以正文前段标识，保留原文链接。去重键同时包含数据集和行号，未进入模型上下文的截断行不登记。用户可从参考文件展开本轮对应的行，实际下载和查询仍受会话权限控制。批量行情与时间序列沿用数据集级引用。
- 每轮引用从 S1 重新编号。右栏按检索分组，点击历史问题的引用可切换回该轮资料。计划、笔记、工具、错误与产出来自事件。未完成的模型推理不作为笔记展示。Agent 在会话私有目录保留分轮清单、研究笔记和最终稿。通过当前账号会话查看及导出工作稿，正式文件交付仍须单独核验。
- 输入区点击「＋」后选择「AlphaDesk 技能」，可使用 27 项配方，其中 21 个知识与研究技能、6 个策略概览或跟踪。显式选择优先，未指定时沿用原版触发词。两项 iFinD 步骤仅部分替代，见[来源对照表](DATA_SOURCES.md)。
- 在研究设置里选用 DSH，或在创建前指定原生脚本、数据库、研究方法与文件交付。已创建的会话沿用自己的执行引擎。原工作台侧的权限、子任务和自动化确认仍有效。
- 选择技能时经 DataHub 同时查找本机导入的策略方法。只读取识别码、名称和说明，由宿主固定查询方法原文和标的行情。填写公司简称时，先用 `search_assets` 唯一匹配证券代码。未获授权的方法不加载。原始策略的脚本、交易和回测没有移入本项目。
- 模型服务中断时可改用“本地检索”。该模式不调用模型，使用 DataHub 查询并在正文列出实得快照，提供来源和 CSV 下载。它不提供原站演示行情或用户信息查询。
- 保存会话文件、导出、创建跟踪草稿是独立操作。导出使用纸面版式，复制和 Markdown 保留引用。

Research Web 的 FinGPT 使用迁入的 AlphaDesk React 问答组件及 Node 研究编排。源码来自 AlphaDesk 提交 `1c946b9a0930d3070da7263ffcffe5e8831077c3`，用户确认授权公开提交。前端与执行器各自记录来源和修改，RWB 输入区承接附件、范围、文件格式和幂等提交。

## 执行与资料

报告工具共用标题、章节和资料缺口的字段定义。核对任一工具时仍需单独检查其来源约束。打包检查要求 wheel 路径是字符串或路径对象，缺失时中止检查。

- `#/qa` 使用既有 `/api/research/sessions`。快速、深度、Agent 会话的摘要包含 `execution_engine=alphadesk`，SSE 快照附带按序 `qa_events`。
- Host 将回合记录保存在账号会话的私有控制目录。网络断开可以重读状态，进程重启发现未终结的回合显示中断，回合不会自动重放。
- Native 空闲检查在 FinGPT 启用时把问答回合计入活动任务。默认关闭时沿用原有 DSH 活动检查和健康响应。
- Node 仅通过私有标准输入输出调用 Host。模型、凭据（统一经 `model_credentials.py::resolve_runtime_credential_context` 解析后端）、DataHub、冻结资料、报告格式和交付归 Host 管理。报告计划通过既有报告 SDK，缺乏来源与独立质量证据的输出不能作为已通过报告。
- 冻结的美联储 RSS 记录按原件中的明确字段交接标题、原始链接和发布日期，标记为上传归档声明及 RSS 摘要。报告与质量检查使用同一份绑定原件的来源元数据，摘要的引用范围须在报告中说明。
- 文档核对在报告计划章节使用 `source_ids` 引用已绑定来源，由 SDK 原样呈现标题、发布日期、链接及实际 RSS 摘要和核对范围；无需把这些元数据复制到 `analysis`。Host 只扣除可从本轮来源重建的完整元数据块，剩余作者正文仍独立校验。金额、指标和计算继续使用 `evidence_ids`。
- 支持文本、Markdown、CSV、JSON、PDF、Word（`.docx`）、Excel（`.xlsx`）和 PowerPoint（`.pptx`）附件。PDF 和 Office 通过原生隔离环境提取有界正文。Excel 使用已保存的单元格值，扫描件、嵌入对象和空正文会提示缺口。
- PNG、JPEG、WebP 和静态 GIF 图片仅由 Host 发给本轮已配置的视觉模型。支持 DeepSeek 官方 `deepseek-flash` 和采用已知 GPT‑4o／GPT‑4.1 模型标识的 OpenAI-compatible 连接。图片解读须另有原始证据支撑，才能用于报告质量判定。[DeepSeek 图片输入文档](https://api-docs.deepseek.com/guides/vision/)
- 可显式选择 PNG 和 PPTX 报告。它们与 HTML、DOCX、PDF 使用相同的冻结正文，经 Host 重建核验并归档后提供下载。

## 切换状态

问答工具 `read_research_source` 对已授权的网页和档案正文分页。首次从字符位置 0 读取，后续向同一来源 ID 传入返回的 `next_offset`，为空时表示已读到末尾。每页保留原件的来源身份和 SHA-256，报告质量检查仍基于 Host 核验的原件与冻结观测。

`RWB_ALPHADESK_QA=1` 可用于隔离 Host 验证。启用后旧普通 FinGPT 会话从列表与搜索隐藏，旧会话 API 返回 410，专业协作由 `#/specialist` 使用原 DSH 链。私网候选由网关 `alphadesk_qa` 配置传入账号运行环境。

正式常驻切换需固定当前前版及已审候选，验证主实例和网关绑定、活动任务、可恢复的全账号备份与两入口的回滚。

`apply-fingpt` 使用现有 Native 发布事务。事务将同一候选的 `alphadesk_qa` 写入主实例安装清单和私网网关配置，启动后核对两端健康。主实例重新启动时根据与当前版本匹配的安装清单读取开关。回滚恢复前版清单和网关配置。正式上线前必须完成真实资料交接、在线自动跟踪和全账号恢复演练。

隔离验收的模型和数据源共用人民币 50 元预算。由操作员用 `RWB_QA_ACCEPTANCE_ROOT` 为主 Host 和私网租户指定同一私有账本目录。每次 DeepSeek Flash 请求在发送前按人民币高峰价预留完整缓存未命中上下文和输出上限。收到身份一致且完整结束的官方流后，记录响应 ID 和缓存命中、未命中及输出 token 数，并按高峰价核减预留，计算结果为费用上界。旧账本预留、缺失或不一致的用量及未完成的流保留全部预留，需供应商账单核对后才能释放。账本和调用回执一起留存。

验收期间，未核价的 DataHub 新查询、发现预览与资料刷新冻结、以及尚未留存正文的公开网页读取在发出外部请求前拒绝。已有 DataHub 查询回执、冻结资料和已留存网页仍按原有权限和完整性校验读取。

[受管发布合同](research-web-gateway-upgrade.md)（原 `qa_frontend` 与 `qa_worker` 已于 2026-12-25 V3-M1 彻底移除）

## 完整工作台替换后的数据上下文

显式原生工作台配置启用时，FinGPT 浏览器入口改用[WeKnora 完整工作台](research-web-fingpt-workspace.md)，本文件保留旧执行合同。旧聊天退役判据不适用于 DataHub 保留的 `data_only` 上下文或原生 MCP 查询创建的 `mcp_data_grant_id` 上下文；二者继续支持原数据读取，但不展示为聊天、不新开模型回合。精确删除旧聊天不会删除正式报告及真实共享材料。

## QA 工具目录 52 工具收敛（2026-12-03 Phase 2）

`app/research_web/qa_tools.py` 的 `READ_CAPABILITIES` 已收敛至 `TASKS` 规范读工具（排除 `database_schema`/`table_query`）与 `web_search`（映射 `search_web`），执行时直接调用 `business_query(name, ...)` 并保留 `as_of` 截止日约束；同时保留 `LEGACY_QA_TOOL_CAPABILITIES`，仅用于兼容已持久化历史会话/Automation `qa_tool_scope` 中的旧 `datahub_*` 工具名只读重放，且 `web_search` / `search_research_reports`（及历史 `datahub_search_web` / `datahub_search_research`）同步写入会话 `web_search_sources` 证据表。

## 外置 Harness 底座、4 Tab 研究空间、后端导出与长程韧性（2026-12-24 M1–M3）

- **全站共享注册表（`app/research_web/harness_registry/`）**：上提原报告工作流外部 Agent 注册能力至 `/api/research/harnesses*`（`report_workflows/agent_executors.py` 委托至共享注册表），首批支持 `builtin-codex`、`builtin-claude`、`builtin-agy`（含 ACP 传输与模型折叠）、`builtin-external-dsh` 及可扩展 CLI，排除 WorkBuddy / T3 Code；非主租户 fail-closed 返回 `403 external_harness_forbidden`，支持 `RWB_FINGPT_LEGACY_ENGINES_ENABLED` 退场开关。
- **统一运行投影与本地受控 `/mcp/harness`（`app/research_web/fingpt_harness/`）**：`orchestrator.py`、`events.py`、`workspace.py`、`mcp_bridge.py` 与 `adapters/*` 落地 5 类过程产物与真实 `turn_meta`（缺失报 `--` 不编造）、会话隔离工作区（过滤依赖树与 `*.log`）、短时效 per-turn Bearer Token 受控单用户 `/mcp/harness`（未授权返回 401/403）、外置/过渡内置 `409 harness_family_mismatch` 隔离、同底座原生续接与跨底座 Host 账本交接、SSE `seq` 环形缓冲与 `GET /sessions/{sid}/stream?after_seq=` 断线续传、`POST /sessions/{sid}/steer` 运行中纠偏、URL 规范化来源去重与 `[S<n>]` 自动对齐、以及图表-脚本/CSV 血缘（`lineage`）。
- **材料选材、双层笔记、专题历史与后端交付**：`history_store.py`、`library_picker.py`、`notes.py`、`file_preview.py`、`exporters.py`、`export_routes.py`、`linkages.py` 与 `linkage_routes.py` 提供全文/标的搜索、专题文件夹与归档、3 来源材料选材（本地上传/知识库/研报库只读冻结）、双层工作笔记与上下文反哺、纯 Python 后端研报级 `.docx`（`python-docx` + `Pillow` 嵌入图表）/ A4 `.pdf`（`reportlab` + `STSong-Light` 兜底）/ `.zip` 成果包（防路径穿越、符号链接、SSRF 与 zip-slip），以及知识库入库、交付渠道外发、报告项目资源附挂/草稿交接和严格只读的 Automation 预填（绝不静默创建定时任务）。回归位于 `tests/research_web/test_{harness_registry,fingpt_harness_m1,fingpt_m2_history_and_library,fingpt_m2_workspace_and_notes,fingpt_m3_exports,fingpt_m3_linkages,fingpt_100_resilience_and_audit}.py`。

## V2-M1 MCP 稳定直调、交错时间线与 Skill 编排（2026-12-25）

- **P0 MCP 稳定性与来源净化**：`mcp_bridge.py` 在执行 DataHub 工具前先基于 `TASKS` 精确校验并附带 `describe_business_tool` 参数摘要与 `quiet_hours`/`invalid_date_range` 降级建议；优先直调 48 项具名工具并自动解包 `rwb_datahub_execute_tool` 真实 `inner_tool_name`；写时与读时双层剔除元/发现工具及失败记录出「来源」账本；`events.py` 将 MCP 错误信封解包为去重中文警告。
- **知识库/研报库/Skill 只读工具与显式编排**：本地与网关 `/mcp/harness` 同步新增只读工具 `search_knowledge`、`read_knowledge_doc`、`search_report_library`、`read_report_artifact`（自动记为 `source_kind="document"`）及 `read_skill_asset`（`get_skill_guide` 同步返回配套 `assets`）；`routes.py` 新增 `GET /api/research/fingpt-harness/skills` 与 `PATCH /api/research/fingpt-harness/sessions/{sid}/context`（`pinned_skills`/`as_of`），显式点名 Skill 强注入任务契约并将配套文件只读复制至 `workspace/references/skills/<skill_id>/`；`GET /sessions/{sid}` 返回有序交错 `timeline`（严格隔离 `narration` 与 `final_answer`）及 `mounted_capabilities`。
- **品牌名清理与 CLI 错误中文化**：默认展示名精简为 `Antigravity` 与 `DeepSeek Harness`（保留 `builtin-agy`/`builtin-external-dsh` ID 及自定义名称），各适配器统一翻译结构化 CLI 错误为中文排障指引。回归位于 `tests/research_web/test_fingpt_v2_m1_mcp_and_skills.py` 与 `tests/research_web/test_fingpt_v2_m1_timeline.py`。

## V2-M2 局部追问、交互活图、AlphaEngine 产物阅读与断点续跑（2026-12-25）

- **划词局部追问（`focus_selection`）与断点续跑（`POST /sessions/{sid}/resume`）**：`routes.py` 与 `orchestrator.py` 在 `POST /turns` 与 `POST /steer` 接收可选 `focus_selection`（`text`/`heading`/`turn_id`，`extra="forbid"`）并注入局部精修契约；新增 `POST /api/research/fingpt-harness/sessions/{sid}/resume` 支持同底座或切换底座/模型按已完成步骤、来源、工作区文件与未勾选 `todo.md` 续跑并返回单调 `seq` SSE 流。
- **交互式图表（`*.chart.json`）与导出保底**：新增 `fingpt_harness/chart_spec.py` 校验 `line`/`bar`/`dual_axis`/`area`/`scatter` 规格并以纯 Python `Pillow`（内置 `NotoSansSC-Regular.ttf`）生成 `1200×640` 高清 PNG；`exporters.py` 导出 `.docx`/A4 `.pdf`/`.zip` 时优先复用同名 PNG，缺失时按 `.chart.json` 内存渲染嵌入；`workspace.py` 支持 `.chart.json` 血缘与安全 JSON 预览。
- **AlphaEngine 产物组织与显式完成通知**：`notes.py` 解析 `todo.md` 为 `todo_progress` 并生成 `ai_note_groups`（兼容 `ai_notes`）；`events.py` 为来源补充 `query_group`/`institution`/`source_date`；`PATCH /sessions/{sid}/context` 新增默认关闭的 `notify_on_complete`/`notify_channel_ids`，仅显式启用且非空时由 `linkages.py::dispatch_completion_notification` 复用既有交付渠道异步投递。回归位于 `tests/research_web/test_fingpt_v2_m2_charts_and_notify.py` 与 `tests/research_web/test_fingpt_v2_m2_resume_and_notes.py`。

## 外置 Harness 中断/交接/引导闭环与选材标题增强（2026-12-29）

- **运行中引导（`POST /sessions/{sid}/steer`）富上下文透传**：`routes.py` 与 `orchestrator.py` 扩展 `/steer` 接受可选 `focus_selections` 与 `inline_tokens` 并原样透传至续跑轮次，同时持久化 `is_steer` 标记；进入续跑前清理同会话遗留的 `running` 轮次与流式占位，避免旧状态残留。
- **中断恢复、跨底座交接与历史状态自愈**：`orchestrator.py` 修复续跑/追问读取工作区 `todo.md` 时统一调用 `parse_workspace_todo(ws, all_files=workspace_files)`；`resume_from_checkpoint` 改按 `last_executed_harness_id` 准确判定是否发生跨底座交接并支持无合成用户气泡的静默续跑；`list_sessions` 将重启后无活跃内存任务的陈旧 `running` 会话归一投影为 `interrupted`；`events.py::project_session_detail` 透出顶层与分轮次持久化 `error` 详情供前端渲染真实错误卡；`library_picker.py` 优先展示报告 `draft_manifest.name` 中文标题。

## FinGPT `@ticker` 422 修复与本地研究湖透传（2026-12-27）

- **`routes.py` `@ticker` 提交 422 修复**：`InlineTokenPayload` 新增可选字段 `asset_type`，兼容前端 `@标的` 多资产令牌（`stock`/`etf`/`fund`/`index`/`bond`/`commodity`/`futures`）回传，消除 `extra="forbid"` 导致的 HTTP 422 校验失败；同步补齐 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py` 回归测试。
- **`mcp_bridge.py` & `events.py` 本地研究湖与公告标题透传**：单行公告正文快照自动提取 `notice_title`；DataHub 命中本地研究湖时将 `local_lake_hit` 透传至来源账本与前端投影，供研究空间「来源」如实标注「本地研究湖 · 上游来源」。
- **`scripts/dev_preview.py` 开发预览本地研究湖自动挂载**：`build_dev_env` 在未显式覆盖 `RWB_LOCAL_DATA_READ_ENABLED` 且 WorkDisk 研究湖文件存在时默认开启本地读穿，与正式环境口径对齐。

## V3-M1 全仓彻底去内置化（2026-12-25）

- **内置引擎完全卸载**：删除 `app/research_web/qa_worker/`、`qa_frontend/`、`qa_bridge.py`、`qa_execution.py`、`qa_model.py`、`qa_tools.py`、`qa_assets.py`、`ui/qa-mount.mjs`、`ui/qa-navigation.mjs`，以及内置 DSH (`3081`) 运行时与打包链（`vendor/dsh-tabbit/`、`runtimes/dsh/`、`services/hot/`、`docker/stage_dsh.py`、`scripts/dsh/`、`launch_runtime.py`、`staged_runtime.py`、`runtime_auth.py`）。
- **100% 纯外置 Harness 驱动**：移除 `RWB_FINGPT_LEGACY_ENGINES_ENABLED` 与前端 `过渡内置` 分区；`discovery/handoff.py`、`service.py`、`search_sessions`（`source="research_web"`）与单进程 `8088` 启动/体检链彻底解耦至外置 Harness；新增幂等 `purge_legacy_builtin_sessions()` 仅清理老内置聊天会话，严格保留外置 Harness 会话、`AlphaDeskNewsCenter.tsx`、`datahub/providers_alphadesk.py`、`external_dsh.py`、知识库、研报库与凭据。

## V3-M2 单键深度研究两级树状工作流、统一 `@` 提及检索与行内原子标签（2026-12-25）

- **单键 `deep_research` 与 `/plan` 协议**：`orchestrator.py`、`routes.py` 与 `collaboration.py` 新增 `deep_research`（平滑兼容旧 `quick`/`deep`/`agent`）与 `plan_first`；常态（`deep_research=False`）直出回答且禁止无故强建 `artifacts/todo.md`，开启（`deep_research=True`）硬触发两级树状 `artifacts/todo.md` 拆解→逐小问取证沉淀 `artifacts/notes/`→终稿综合；放松多底座协同为随时显式可选（默认仍关闭），叠加深度研究时按一级专题并行分工。
- **两级 `todo_tree` 与统一 `@` 提及接口**：`notes.py` 解析两级缩进/编号 `todo.md` 生成 `todo_tree`（自动上卷父项完成态并关联子问 `note_path` 及一级专题 `ai_note_groups`）；新增 `mentions.py`、`multi_asset_directory.py` 与 `GET /api/research/fingpt-harness/mentions`（主管理员 `403` 守卫）统一检索标的（接入 `research_service.asset_workspace.directory` 全市场股票/指数目录、`MultiAssetDirectory` 全市场 CN ETF/公募基金/在市可转债 24h 原子磁盘缓存目录、用户自选表及内置商品现货/期货主力拼音目录与 6 位代码直达合成）、会话文件、私有知识库与内部研报库；`POST .../turns` 注入 `referenced_tickers`/`referenced_materials`（记为 `source_kind="document"`）、持久化用户消息 `inline_tokens`，并对无效/未来 `as_of` 返回 `422 invalid_as_of_date`。回归位于 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。

## V3-M3 DeepSeek 思考档位透传、会话概览瘦身与滚动体验升级（2026-12-25）

- **DeepSeek Harness (`dsh`) 思考档位发现与 Cordis Patch 透传**：`harness_registry/discovery.py`（`_extract_dsh_cordis_models` / `_discover_dsh_models`）解析 Cordis `reasoningEfforts` 与默认 `reasoningEffort`，并为官方模型（`deepseek-flash` / `deepseek-v4-pro`）按实测合法枚举补齐 `["off", "low", "high", "max"]`（默认 `"high"`，严禁写入非法 `"medium"`）；`harness_registry/store.py` 将旧值 `"none"` 兼容映射为 `"off"`；`fingpt_harness/adapters/external_dsh.py` 在 `ctx.model or ctx.reasoning_effort` 时生成 0600 临时 Cordis `--patch` YAML（显式写入 `"off"` 并保留 profile `provider`/`model`，同时支持 HTTP 模式透传 `reasoning_effort`）。
- **按需「完成通知」信号**：`fingpt_harness/{events,orchestrator,linkages}.py` 在会话详情投影 fast fail-safe `has_configured_delivery_channels` 布尔字段（统一兼容 `research_service.delivery_channels` 回退），供前端「会话概览」在未配置可用外部交付渠道时自动隐藏 `完成通知` 行。回归位于 `tests/research_web/test_fingpt_v3_m3_dsh_reasoning.py`。

## V3-M4 多视图强活图、多 Sheet 样式 `.xlsx`/`.csv` 预览与工作区文件树（2026-12-25）

- **`.chart.json` v2 多视图协议与 Pillow 导出同步**：`fingpt_harness/chart_spec.py` 与 `exporters.py` 扩展支持 `views[]`/`default_view` 多视图切换、`reference_lines[]` 水平参考阈值虚线、`series[].badge` 图例绩效角标、`series[].data_labels`/`show_data_labels`、`footnote` 及最高 2,500 点高频日频净值曲线（100% 兼容 v1 单视图）；`render_chart_png(..., view_id=None)` 在 `.docx`/A4 `.pdf` 导出时自动绘制活跃视图、参考线与图例角标；`orchestrator.py` 提示词同步指导生成 v2 活图、样式表格与 `artifacts/` 工作区直链。
- **多 Sheet 原样 `.xlsx` 与 `.csv`/`.tsv` 预览后端**：新增 `fingpt_harness/spreadsheet_preview.py`（复用既有 `openpyxl`、零新增依赖、先校验 zip 解压上限 `<= 32 MiB`），通过 `file_preview.py`、`routes.py`（保留 `GET /sessions/{sid}/files/{rel_path:path}/preview` `kind="table"` 兼容并新增 `max_cols` 与无歧义别名 `GET /sessions/{sid}/file-preview`）返回 `.xlsx` 合并单元格/样式/列宽 `grid` 与 `.csv`/`.tsv` UTF-8/GB18030 解码及有界 `raw_text`；`workspace.py` 为工作区列表补充 `updated_at`/`extension`/`file_kind`。回归位于 `tests/research_web/test_fingpt_v3_m4_previews_and_charts_v2.py`。

## MCP 跨市场参数归一化与报错详情透传（2026-12-27）

- **本地 Harness MCP 桥接层安全参数归一化与引导增强（`fingpt_harness/mcp_bridge.py`）**：在 `_execute_local_datahub_tool` 校验前新增 `_normalize_harness_business_args`（自动剥离 `get_intel_feed.code` 的 `.SH/.SZ/.BJ` 后缀、港美股 `get_stock_kline` 自动归一化 `adjustment="none"`、清理日线历史查询的冗余 `begin_date`/`count`、跨时区 `end_date == 标的所在市场当日` 自动吸附至前一日、为裸 6 位受支持沪深指数代码补齐后缀）；同步补全 `daily_history_requires_prior_session`、`unsupported_cn_financial_dataset`、`financial_period_required`、`invalid_index_identity` 等错误码的中文修正提示与 MCP `initialize.instructions` 跨市场口径摘要，不放松底层 DataHub 核心契约。
- **保留真实参数报错详情（`fingpt_harness/events.py`）**：`unwrap_mcp_error_message` 在处理 `invalid_tool_arguments` 等错误码时保留 MCP 返回的具体字段校验原因，不再覆盖为泛化的「工具参数不完整或无效」。回归位于 `tests/research_web/test_fingpt_v2_m1_timeline.py`。

## 出版级报告导出：高 DPI 图表渲染、学术上标引用与结构化参考文献（2026-12-28）

- **确定性高 DPI `.chart.json` 渲染器（`fingpt_harness/chart_renderer.py`）**：基于线程安全的 matplotlib OO Agg 后端（复用内置 `NotoSansSC-Regular.ttf` 与 macOS/Linux 系统 CJK 字体回退，零新增依赖、防豆腐块），支持 RWB v1/v2 全部 5 类图表（`line`/`bar`/`dual_axis`/`area`/`scatter`）、`views`/`default_view` 多视图、`reference_lines`、数据标签、图例角标与 `footnote`，并在异常时优雅回退至既有 `chart_spec.py` Pillow 渲染器。
- **内联图表嵌入、学术上标与去重参考文献（`fingpt_harness/exporters.py`）**：`.docx` 与 A4 `.pdf` 导出器在解析独立行及段内 `.chart.json` 图表引用和工作区图片时内联嵌入高清 PNG 并呈现图题与图表脚注，彻底消除原始 Markdown 图片语法残留，遇到损坏或缺失图表时优雅降级为 `[图表暂不可用：...]`；将 `[S1]`、`[S2][S3]` 与 `#fg-source-1` 锚点引用统一转为 `.docx` 原生上标（`w:vertAlign w:val="superscript"`）与 `.pdf` ReportLab `<super>` 上标（如 `1`、`2,3`），并在文末自动追加人性化、去重且过滤原始机器字段转储（`字段: ...`）的 `[1]..[N]` `参考文献与数据来源`（若 Markdown 末尾已含等价书目则自动跳过避免重复）。回归位于 `tests/test_fingpt_pro_export.py` 与 `tests/research_web/test_fingpt_m3_exports.py`。

## 统一单层子智能体引擎与确认提纲 5 路分章并行汇总（2026-12-27）

- **受控单层子智能体引擎（`fingpt_harness/subagents.py`、`mcp_bridge.py`、`orchestrator.py`、`routes.py`）**：默认并发上限 `MAX_CONCURRENT_SUBAGENTS=5`，同轮单层 `depth=1`（通过 `TurnTokenRecord.allow_subagents=False` 协议层硬拦截子智能体嵌套派生，禁止无限套娃），复用当前选中底座/模型，各子智能体独立干净上下文运行、产物落盘至 `artifacts/subagents/<branch_id>/`，步骤/来源/产物实时归属并推流至父轮次账本。
- **双入口复用**：① 主轮次 `/mcp/harness` 暴露异步工具 `spawn_research_subagent` 与 `wait_research_subagents`（分片等待最长 90s 防外置 CLI 超时），通吃普通提问多维对比、`/plan` 只读摸底与深度研究汇总补查；② `POST /turns` 新增结构化 `confirmed_outline`，在深度研究开启时默认触发 `run_confirmed_outline_turn`（自动识别末尾「结论/前瞻」章节归总智能体收口，其余独立章节 5 路并行执行再进全新总智能体汇总上下文，同时保留紧凑用户气泡）。为保证所有外部底座体验一致并统一追踪子智能体活动与来源，`CodexAdapter`（含 `exec` 与 `exec resume`）显式禁用 CLI 私有 `multi_agent`（`--disable multi_agent -c features.multi_agent=false`），`ClaudeCodeAdapter` 通过 `--disallowedTools Agent,Task` 禁用私有子代理，强制统一走工作台 MCP 子智能体协议。回归位于 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py` 与 `tests/research_web/test_fingpt_v2_m1_mcp_and_skills.py`。

- **1:1 来源编号注入与确定性引用对齐（`citations.py`、`collaboration.py`、`subagents.py`、`orchestrator.py`、`cross_review.py`、`events.py`）**：① 提示层 `build_authoritative_source_ledger_block` 与 `build_citation_discipline_rule` 将去重后的权威 `[S#]` 来源账本按高信号优先级与字符预算注入分章汇总、多底座汇总、跨底座交接、交叉复核及多轮追问上下文，明确禁止模型自编局部 `[S1]..[Sk]` 编号或把工作区底稿写成自定义 `[S#]`；② 后处理层 `reconcile_report_citations` / `align_report_citations` 在终稿落盘与 `project_session_detail` 投影阶段识别偏离真实账本的局部 `[S#]` 清单，按 URL/标的/工具域/机构/标题相似度确定性重映射至真实 `[S<m>]`，为指向真实工作区文件（如 `artifacts/...`）的底稿条目自动登记干净的 `document` 来源，清理越界悬空 `[S#]`，并严守围栏代码块、行内代码、Markdown 链接及已对齐编号不变。回归位于 `tests/test_fingpt_citation_alignment.py`。

## 单章子智能体定向重跑与终稿刷新（2026-12-28）

- **独立端点与守卫**：`app/research_web/fingpt_harness/routes.py` 新增 `POST /api/research/fingpt-harness/sessions/{sid}/branches/{branch_id}/rerun`（接受 `{ turn_id?, instruction?, refresh_synthesis=true }`），严格校验外置 Harness 权限、`X-Research-User-Action: ?1`（缺失返回 `403 user_action_required`）、会话存在性（`404 session_not_found`）、分支与轮次存在性（`404 branch_not_found`/`turn_not_found`）以及会话空闲态（运行中返回 `409 session_busy`）。
- **单章隔离重跑与终稿刷新**：`app/research_web/fingpt_harness/branch_rerun.py` 与 `orchestrator.py::start_branch_rerun` 仅在同会话工作区内重跑目标分支（完整保留兄弟章节产物、摘要与状态，并将可选 `instruction` 注入修订提示词），按序发布 `collab_branch_started`、`collab_branch_progress`、`collab_branch_completed`/`collab_branch_failed`、`collab_branch_status`、`turn_meta` 与工作区文件/来源事件；分支成功且 `refresh_synthesis=true` 时触发 Lead Synthesis 融合更新章节与全部保留兄弟章节并发布 `collab_synthesis`（`reset_answer=true`）与流式 `delta`/`turn_end`/`done`，分支失败时跳过汇总并保留原有终稿正文。回归位于 `tests/test_fingpt_chapter_rerun.py` 与 `tests/javascript/research_web_fingpt_chapter_rerun.test.mjs`。

## 划词行内引用 Token 与多条批注契约（2026-12-28）

- **多引用批注与行内 Token 持久化（`events.py`、`orchestrator.py`、`routes.py`）**：`FocusSelectionPayload` 新增可选批注 `note`（最长 2,000 字符），`StartTurnRequest` 新增向后兼容的 `focus_selections`（最多 12 条）；`InlineTokenPayload` 与 `VALID_INLINE_TOKEN_KINDS` 新增 `quote` 类型（保留 `text`/`note`/`heading`/`turn_id`）；`build_focus_selection_block` 自动将多条引用原文与对应用户批注编译为结构化定向核验/修订契约并写入 `turn_meta` 与 `user` 消息记录，零新增端点或外部依赖。回归位于 `tests/test_fingpt_inline_quote_annotations.py`。

## 外置 Harness 编排器内部模块化拆分（2026-12-29）

- **职责解耦与对外零破坏（`app/research_web/fingpt_harness/`）**：将 `orchestrator.py`（`4,095` → `1,098` 行）按运行期职责拆分为同包 6 个内部模块——`event_bus.py`（SSE 事件总线与环形缓冲分发）、`harness_resolution.py`（底座解析、能力探测与权限守卫）、`prompt_builder.py`（系统提示、提纲与来源账本提示词拼装）、`resume_handoff.py`（断点续跑与跨底座上下文交接）、`turn_dispatch.py`（轮次入队、引导与任务调度；同步在单 Agent `start_turn_flow` 的 `turn_meta` 持久化 `confirmed_outline` 供前端确认气泡还原章节结构）与 `turn_streaming.py`（流式输出消费与落盘收尾）；`FinGPTHarnessOrchestrator` 对外方法签名、路由契约与账本格式 100% 保持兼容，同步更新 `docs/generated/py_file_index.md`。

## Wave-2：确认提纲二级子任务树与一等 `compare_mode`（2026-12-29）

- **确认提纲二级子任务树透传（`routes.py`、`subagents.py`、`prompt_builder.py`）**：`ConfirmedOutlineChapterSpecPayload` 新增可选字段 `subtasks: list[str]`（`extra="forbid"`），`normalize_confirmed_outline` 规范化后在 `run_confirmed_outline_turn` 启动阶段以 fail-safe 方式写入精确二级缩进 `artifacts/todo.md`，并将每章已确认的二级子任务清单同步注入并行子智能体任务契约、总智能体汇总章节及单 Agent 执行提示词。
- **一等后端 `compare_mode: bool`（`routes.py`、`orchestrator.py`、`turn_dispatch.py`、`events.py`、`prompt_builder.py`、`subagents.py`）**：`StartTurnRequest` 新增可选 `compare_mode: bool = False`，全链路透传并持久化至 `turn_meta["compare_mode"]`；启用时由 `prompt_builder.py::build_mode_instructions` 在服务端注入标准化多标的横向对比输出契约（同口径对比表、100 基数净值活图与关键分歧/风险结论），彻底消除前端向用户提问正文拼接原始模板指令的污染。回归位于 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。

## `/compare` 确定性同口径对比工作台（2026-12-30）

- **确定性 DataHub 预取引擎与免模型切窗预览（`app/research_web/fingpt_harness/compare_prefetch.py`、`routes.py`）**：在非 `/plan` 的 `compare_mode=true` 轮次启动阶段自动识别 2–6 只对比标的（支持 `@` 锚定、显式证券代码及常见中文简称），严格经 `research_service.datahub.execute_tool` + `contract_policy` 统一拉取同区间日线行情（A 股前复权、港美股不复权、ETF 走 `get_fund_kline`、指数走 `get_index_kline`，对 A 股 `akshare` 市场调用与 `baostock` 盈利能力接口施加单飞信号量避免并发冲突）、实时快照与财报摘要（A 股联动 `profitability` 补齐毛利率、`epsTTM` 派生 PE(TTM) 与 `totalShare` 派生总市值），全程遵守 `as_of` PIT 截止约束与单标的失败降级（缺口如实记入 `gaps`，绝不编造）。另提供只读无写盘接口 `POST /api/research/fingpt-harness/sessions/{sid}/compare-preview`，支持前端看板 2 秒原地切换 `近3月/近6月/近1年/近3年` 而零消耗大模型 Token。
- **纯 Python 量化对齐与三视图产物**：在服务端确定性完成共同交易日对齐（跨市场稀疏交集采用无前视偏差前值对齐）、基期=100 归一化净值曲线、区间涨跌幅、最大回撤、年化波动率、收益/回撤比、日收益皮尔逊相关系数与同报告期 YoY 增速测算；落盘 `artifacts/compare_nav.chart.json`（RWB v2 三视图交互活图：归一化走势 + 收益与回撤 + 相对强弱 A/B）与 `artifacts/compare_bundle.json`，写入 `turn_meta["compare_bundle"]` 与 `turn_meta["compare_options"]`（`routes.py` 新增 `CompareOptionsPayload` / `ComparePreviewRequest`），并将已核验实证矩阵注入大模型提示词（`prompt_builder.py` 启用 `compare_bundle_ready=True` 契约），让底座直奔分歧归因、护城河对比与风险排序。回归位于 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。

## `/compare` Studio V2 跨资产深度对比与免模型交互升级（2026-12-30）

- **五大后端量化与跨资产支柱（`app/research_web/fingpt_harness/compare_prefetch.py`、`routes.py`、`prompt_builder.py`）**：`compare_bundle` 升级至 `version: 2`（向后兼容 V1 字段），并在 `CompareOptionsPayload` 与 `ComparePreviewRequest` 新增可选 `benchmark_symbol` 与 `base_symbol`：
  1. **跨资产自适应分流**：识别 `stock`/`etf`/`fund`/`index`/`commodity`/`futures`/`fx`（含 `XAUUSD` 等全球商品 `<=620d` 分段 `get_commodity_spot` 与客户端 PIT 裁剪、国内期货 `get_futures_kline`、ETF `get_fund_kline(period="day")` + NAV 回退及 `get_fund_detail(dataset="profile")` 概况解析、外汇仅取实时快照绝不编造历史曲线），输出 `asset_class`/`currency`/`unit` 与顶层 `compare_profile`（`stock`/`etf`/`commodity`/`mixed`），非股票标的自动跳过股票财务调用。
  2. **财务质量与股东回报**：补齐经营现金流 `ocf_yi`、收现比 `ocf_to_net_profit`、资产负债率 `debt_to_asset_pct`，不可得指标（如缺源股息率 `dividend_yield_pct`）严格返回 `None` 绝不以分红率近似替代。
  3. **估值深度与一致预期**：修正天软 `close`/万元市值口径并保留无密钥 `pb = price/bps`、`ps_ttm = mcap/rev_ttm` 回退；接入 A 股 `get_stock_consensus(view="expect")` 派生 `forward_pe`、`consensus_growth_pct`、`peg`；DataHub 无历史日度 PE/PB 分位序列时 `pe_percentile_3y`/`pb_percentile_3y` 严格置 `None`。
  4. **流动性与风险调整收益**：计算 `avg_daily_amount_yi`、`period_turnover_pct`、年化 `sharpe_ratio`（无风险利率 `Rf=2%`）、`calmar_ratio`、`win_rate_pct`，并按 `<60d` 守卫接入 A 股 `get_stock_flow_margin`（`net_inflow_yi`/`margin_balance_yi`）。
  5. **区间深度与多资产交互**：输出分自然年收益拆解 `annual_returns`、对称 `N×N` 日收益 Pearson `correlation_matrix`、可实时切换的 `base_symbol`（联动 `corr_vs_base` 与相对强弱曲线）以及大盘基准叠加 `benchmark`（支持 `000300.SH`/`SPX`→`SP500`/`HSTECH` 等，在 `chart_spec` 附带 `is_benchmark: true` 虚线序列并如实披露短窗缺口）；`prompt_builder.py` 同步引导大模型精炼引用 V2 维度而不重复贴表。回归位于 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。
- **V2.1 量化精度与实证补齐（`compare_prefetch.py`）**：(1) `annual_returns[]` 补充 `trading_days`、`is_partial` 与 `label_suffix`（如 `4日`、`06-01起`、`今年以来`、`至06-30`）；(2) 激活 `benchmark` 时基于严格重叠交易日收益派生 `excess_return_pct`、`beta`、`information_ratio`（`<20` 交易日或零方差严格置 `None`）并仅在存在基准时追加至 `risk` 分组矩阵；(3) WorkDisk `financial_records_pit` 缺资产负债率时，经 DataHub 内部查询回退 `akshare` 同花顺财务摘要补齐真实 `debt_to_asset_pct`（带 1 小时有界 TTL 缓存，不可得严格置 `None`）；(4) `relative_strength` 序列补充有限/正值守卫。回归位于 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。
- **外置 Harness 默认单步超时对齐（`harness_registry/models.py`、`store.py`，2026-12-30）**：将 `builtin-codex`、`builtin-claude`、`builtin-agy`、`builtin-external-dsh`、`builtin-opencode`、`builtin-openclaw`、`builtin-hermes` 及 `ResolvedHarnessSpec` 的默认 `timeout_seconds` 由 `150`/`180` 秒统一提升至 `600` 秒（可配置上限放宽至 `1800` 秒），消除深度研究与多子智能体最终汇总思考超过 150 秒时被 `readline()` 超时误杀的问题。回归位于 `tests/research_web/test_harness_registry.py`。
- **中证全收益与申万行业指数 `@` 提及与 `/compare` 补全（`fingpt_harness/mentions.py`、`compare_prefetch.py`，2026-12-30）**：将 9 只核心中证官方全收益/宽基指数（`H00922.CSI`、`000922.CSI`、`H00300.CSI`、`H00905.CSI`、`H00852.CSI`、`H00016.CSI`、`H30269.CSI`、`000510.CSI`、`932000.CSI`）与 31 只申万一级行业指数（`801010.SI`–`801980.SI`）纳入 `@` 提及目录并支持直接输入任意合法 `.CSI`/`.SI` 代码实时合成候选；同步扩展 `compare_prefetch.py` 代码识别与基准显示名。回归位于 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。
- **Wave 1 `/compare` 批量本地湖预取提速（`fingpt_harness/compare_prefetch.py`，2026-12-31）**：接入 `UnifiedLakeReader` 批量 K 线与财务读穿路径，多标的对比时按批合并本地数据湖读取并复用短时缓存，降低重复连接与单标串行开销，不改变 `compare_bundle` 协议与指标口径。回归见 `tests/research_web/test_v2_lake_dq_and_readthrough.py`。
- **Wave 2 `/compare` 预取模块拆分（`fingpt_harness/{compare_prefetch,compare_metrics,compare_targets}.py`，2026-12-31）**：将目标识别/规范化拆入 `compare_targets.py`、量化收益/风险/估值计算拆入 `compare_metrics.py`，`compare_prefetch.py` 保留对外公共入口与向后兼容重导出，不改变 `compare_bundle` 契约或 Harness 编排边界。回归见 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。
- **Wave 3 导出模块拆分（`fingpt_harness/export_parts/`，2026-12-31）**：将 FinGPT 导出流程拆分为 `export_parts/` 子模块并保留既有公共入口与导出契约，不改变 Harness 编排或安全边界。
- **Wave 4 SSE 心跳保活（`fingpt_harness/routes.py`，2026-12-31）**：在 FinGPT 流式响应路由接入周期性 SSE 心跳与请求追踪上下文，防止长推理期间代理空闲断开，保持既有事件协议与安全边界不变。
- **全量 GB2312 二级字拼音首字母与本地湖 `@mentions` 检索接线（`fingpt_harness/mentions.py`，2026-12-31）**：`_score_ticker_row` 接入多音字首字母评分，`search_tickers_for_mentions` 补充接入 `research_service.local_reader.search_lake_assets_cached`（查询参数沿用 `GET /api/research/fingpt-harness/mentions?q=...`），使 `@tftx`/`@300394`/`@lzlj`/`@szny`/`@zzhlqsy` 等在在线目录或本地 WorkDisk 湖下均能首位命中；回归见 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。
- **Wave 5 事件拆分与图表 CSV 注入防护（`fingpt_harness/event_parts/`、`export_parts/charts.py`，2026-12-31）**：将 `fingpt_harness/events.py` 拆入 `event_parts/` 子模块（主入口降至 685L），并在图表导出 CSV 路径接入公式单元格转义防护，保持 Harness 编排与安全边界不变。
- **Wave 6 `@mentions` 与 `/mcp/harness` 桥接模块拆分（`fingpt_harness/{mentions_parts,mcp_bridge_parts}/`，2026-12-31）**：将 `mentions.py`（171L）与 `mcp_bridge.py`（349L）分别拆入 `mentions_parts/` 与 `mcp_bridge_parts/` 并批量消除 N+1 查找，完整保留 GB2312 二级字拼音首字母检索（如 `@tftx`）、`/mcp/harness` 本地令牌校验与既有安全边界。
