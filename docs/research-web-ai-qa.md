# FinGPT

## FinGPT 搜索终端

侧栏首个入口 `#/fingpt?view=ask` 使用同一账号会话 API。新研究默认走项目已有 AlphaDesk 问答编排。旧 `#/qa`、原生工作台和专业协作继续遵循原有开关、预算与历史归属。

- 快速问答至多两轮模型选工具，常规检索最多四次。匹配配方时按指定步骤取证。最后一轮关闭选工具，要求直接给出判断和局限。
- 研究模式与 Agent 最多同时处理三个子问题。研究模式汇总笔记和大纲，Agent 复核缺口后成稿。单个数据查询失败记录在检索行。结论和数字只应引用实际获得的材料。
- 每轮引用从 S1 重新编号。右栏按检索分组，点击历史问题的引用可切换回该轮资料。计划、笔记、工具、错误与产出来自事件。未完成的模型推理不作为笔记展示。Agent 在会话私有目录保留分轮清单、研究笔记和最终稿。通过当前账号会话查看及导出工作稿，正式文件交付仍须单独核验。
- 输入区“技能”提供 27 项配方，其中 21 个知识与研究技能、6 个策略概览或跟踪。显式选择优先，未指定时沿用原版触发词。两项 iFinD 步骤仅部分替代，见[来源对照表](DATA_SOURCES.md)。
- 在研究设置里选用 DSH，或在创建前指定原生脚本、数据库、研究方法与文件交付。已创建的会话沿用自己的执行引擎。原工作台侧的权限、子任务和自动化确认仍有效。
- 选择技能时经 DataHub 同时查找本机导入的策略方法。只读取识别码、名称和说明，由宿主固定查询方法原文和标的行情。填写公司简称时，先用 `search_assets` 唯一匹配证券代码。未获授权的方法不加载。原始策略的脚本、交易和回测没有移入本项目。
- “个人精选”把会话标识保存在当前账号的浏览器存储。回放从同一账号重新读取最近一轮完整回答，按已记录的顺序重放检索、笔记和回答，时长经过压缩。已撤销的草稿不进入回放。已删除研究从列表隐藏。
- 模型服务中断时可改用“本地检索”。该模式不调用模型，使用 DataHub 查询并在正文列出实得快照，提供来源和 CSV 下载。它不提供原站演示行情或用户信息查询。
- 历史案例压缩到约七秒回放，可暂停、继续或重播，不消耗实时模型。保存会话文件、导出、创建跟踪草稿是独立操作。导出使用纸面版式，复制和 Markdown 保留引用。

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

[前端迁移说明](../app/research_web/qa_frontend/README.md) · [执行器协议](../app/research_web/qa_worker/README.md) · [受管发布合同](research-web-gateway-upgrade.md)

## 完整工作台替换后的数据上下文

显式原生工作台配置启用时，FinGPT 浏览器入口改用[WeKnora 完整工作台](research-web-fingpt-workspace.md)，本文件保留旧执行合同。旧聊天退役判据不适用于 DataHub 保留的 `data_only` 上下文或原生 MCP 查询创建的 `mcp_data_grant_id` 上下文；二者继续支持原数据读取，但不展示为聊天、不新开模型回合。精确删除旧聊天不会删除正式报告及真实共享材料。

## QA 工具目录 52 工具收敛（2026-12-03 Phase 2）

`app/research_web/qa_tools.py` 的 `READ_CAPABILITIES` 已收敛至 `TASKS` 规范读工具（排除 `database_schema`/`table_query`）与 `web_search`（映射 `search_web`），执行时直接调用 `business_query(name, ...)` 并保留 `as_of` 截止日约束；同时保留 `LEGACY_QA_TOOL_CAPABILITIES`，仅用于兼容已持久化历史会话/Automation `qa_tool_scope` 中的旧 `datahub_*` 工具名只读重放，且 `web_search` / `search_research_reports`（及历史 `datahub_search_web` / `datahub_search_research`）同步写入会话 `web_search_sources` 证据表。
