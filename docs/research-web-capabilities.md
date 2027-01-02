# Research Web 能力包与版本

> **2027-01-01 锁文件摘要同步（`pack-runtime-lock.json`）**：随 `requirements/web.lock` 经授权新增 `polars==2.2.0` 同步刷新 `app/research_web/capabilities/pack-runtime-lock.json` 的 `lock_sha256`（`c5010de2d0644d475f4753dc884c9fd57f9aaf83260f294b8dd7969005c80254`），组合包 7 项核心校验依赖版本与验证策略保持不变。

已发布技能支持 `tool:`、`package:`、`data:`、`dataset:` 和 `readiness:` 组合筛选。数据能力和数据集需匹配同一条声明。发现结果不授权调用，详见[技能目录](architecture/research-web/07-capabilities.md)。

内置能力迁移旧 `datahub_*` 依赖时按工具标识匹配 `TASKS`。现行十域 48 个规范业务工具与下文 2026-12-03 的历史清单分开核对。

> **2026-12-17 Windows Python 3.12 组合包依赖校验兼容（CPython gh-157671）**：`capabilities/pack_dependencies.py::_read_dependency` 与 `capabilities/pack_native.py::read_regular` 在 Windows（`os.name == "nt"`）上改用 `lstat`/`fstat` 一致的 `st_birthtime_ns`（规避 CPython 3.12+ Windows `lstat().st_ctime_ns` 返回 CreationTime 而 `fstat().st_ctime_ns` 返回 ChangeTime 的已知分歧）并补充 `O_BINARY`；POSIX 行为与全部安全校验保持不变。

## 工作流的模型工具准入

列表、详情与发送共用已发布版本的工具要求。顶层声明工具、绑定技能或任一步骤声明工具时，模型工具能力须已验证。未验证时发送返回 409 和 `model_tool_capability_unverified`，不提交模型请求，也不创建回执或能力快照。编辑草稿不影响当前发布版本，无工具且无绑定的工作流不受此项限制。已发布工作流的有序步骤绑定、关联 Skill 发布校验与缺键冲突守卫详见[Workflow 已发布组合的可用性](research-web-workflow-links.md)。

## 自动化组合条件与修订

内部 `admit_when_ready` 接收启用计划及版本、预定和截止时刻、必需条件名和 Host 绑定的同步检查函数。每次调用均用同一 UTC 截面检查同一主体与目标范围。缺少必要项时等待，拒绝优先，只有全部就绪才按版本提交。单项复用原请求键，多项按条件名排序后组合。

旧运行未结束时，新修订返回 `pending/run_active`，不写跳过记录。Host 需在截止前重新检查，届时只评估最新可见版本，不保证逐版补跑。已落库的同版请求复用运行。条件函数未注册为日程入口，接入时须替换该计划的普通到点执行路径，避免双触发。查询取消直接传播，执行中撤权终止另由执行方负责。

离线联验 `test_two_warehouses_recheck_before_revision` 在两个独立内存仓库上使用同一账号、权限范围和业务日，经过 DataHub 查询、就绪检查和条件准入，覆盖缺项、验证迟到、取消、修订、撤权、并发重试与服务重建。测试执行器只记录运行编号，未连接真实调度与投递。

## 自动化数据就绪条件

内部 `check_readiness` 在日程到点后通过服务端注入的 DataHub 查询与受权 reader 复核。仅在已知时间不晚于验证就绪时间、就绪时间不晚于检查时间，且版本和证据有效时返回 `ready`。截止时仍待定或超过截止时间均阻断。未接入真实调度，不发布 `data_ready`。

事实键绑定主体、授权范围、来源、数据集、所属期与版本。重新验证同版不重复触发，修订产生新键。接入时仅对就绪结果使用 `decision.request_id(definition_version)`，向同一计划的 `run` 同时传入对应 `expected_version`。仍需核验计划启用和执行权限，不能复用旧授权。

## 历史业绩点评

`earnings-comment` 的历史核验需要保留财报修订、原始知识版本和各自的时间证据。相同股票与报告期不足以确定当时使用的资料。重开时先复核当前权限，再核对[原报告输入](research-web-history-replay.md)。未留版本的旧记录只能按已有证据解释。

> **2026-12-13 Wave 3 · Track D（31 申万行业专属 Skill、百级公开原子 Skill 与国金四大报告正式合流注册）**：在 `app/research_web/skills/atomic-institute/`、`capabilities/institute.py` 与 `capabilities/seeds.py` 正式注册 57 项原子 Skill（全部 31 个申万一级行业周期专员 `sw1-cycle-*` + Track C-P2 `CAPABILITY_REGISTRATION_MANIFEST` 4 大国金 PPTX S09–S12 报告 Skill + 12 项 F5 单指标补齐全部 15 单指标 + 10 项高胜率形态/多因子/Meta-Regime/风控/宏观资金专题），内置能力包由 `122 → 179`（Skill `165` 项，其中公开可用原子 Skill 达 `143` 项，`36` 项内部脚手架与 `9` 项 `RECEIPT_GATED_SKILLS` 保持不变）；同步升级 `resolve_specialist_committee` 覆盖全部 31 申万一级行业精确路由并严格保持「单 Agent `<= 3` 项 Skill」隔离边界，文档中心 `docs/manual/skill-reference.md` 与 `outputs/research-web-architecture/reference-skills-*.html` 已同步重生成。

> **2026-12-13 Track C Phase C2 四大高频报告 Skill 与投研底稿模块**：在 `app/research_web/research_skills/` 下透明重写国金 PPTX S09–S12 四大报告引擎（`etf-index-valuation-report`、`fund-six-module-analysis`、`stock-review`、`earnings-comment`）与多入口热文件夹/Bot 摄入管道（`intake_pipeline.py`），并将既有 9 个骨架模块全面改接 Option-A 统一仓与 `research-wiki`；本轮保持 Track B 独占的 `capabilities/institute.py` 零改动，通过 `report_skills.CAPABILITY_REGISTRATION_MANIFEST` 导出标准挂接清单供合流后统一注册。

> **2026-12-07 技能工作区研究所分组视图与插件宿主隔离**：`SkillsWorkspace.tsx` 消费后端 `institute_group`（总量研究 / 产业研究 / 底座与视角）呈现通高左侧部门目录与右侧 3 列卡片画廊，点击卡片打开居中详情弹窗查看约束、输入输出与操作；为技能/连接器/插件面板增加独立 React 分支 `key` 并加固 `plugins-workspace.mjs` 宿主属性校验，防止切页串屏；底层能力注册、版本校验与权限边界保持不变。

> **2026-12-04 Batch 4 原子研究 Skill 补齐**：新增 `stock-resonance-analysis`（归属 `common`，按基本面/景气度/资金筹码/政策催化/情绪题材/量化技术/系统性风险七维拆解个股投资逻辑与共振结构）与 `multifactor-rotation-framework`（归属 `quant`，整合风格轮动、行业景气拥挤度四象限、多因子轮动与 ETF 配置罗盘维度），并同步登记至 `seeds.py` 与 `institute.py`。

> **2026-12-04 Batch 2 研究所分组（5 总量 + 6 产业 + 公共底座 + 33 大师视角）与一致性收敛**：新增 `app/research_web/capabilities/institute.py`，在 `CapabilityCatalog.summary` 与 `list()` 中向所有内置能力投影 `institute_group`、`institute_group_label`、`institute_division` 与 `catalog_visibility`（将 9 项 `research-pack-*`、3 项 `owned-*`、4 项空壳 Workflow 与 10 项推理方法标记为 `internal`，保持底层合同与历史版本兼容）；补齐 `industry-research` 漏报的 `get_stock_financials` 并移除正文不存在的 `web_fetch` 提及；全部 33 位投资大师视角统一为第三人称研究框架口径并补充只读 DataHub 取数指引。

> **2026-12-03 Phase 2 52 工具收敛**：`capabilities/tools.py`、`seeds.py` 与 `catalog.py` 全面收敛至 `TASKS` 52 个规范七域工具（`SELECTABLE` 为 `research_run_script`、`research_document_operation`、`web_search` 与 52 项规范工具，其中 `planned` 态 `get_fund_price_indicators` 保持 `selectable=False`）。`models.py::data_preflight` 对 52 工具、`rwb_query_latest_cls_news` 与历史 `datahub_*` 保持同一 `data_contract_missing` 门控（22 项未声明契约内置 Skill 仍为 `unverified`）；`CapabilityCatalog._migrate_datahub_canonical_tools` 按 Skill 先于 Workflow 顺序迁移内置旧 `datahub_*` 依赖并重绑失效步骤版本，`automation/service.py` 与 `service.py` 拒绝新建旧 `datahub_*` 工具但兼容已保存 SHA256 锁定任务与历史会话的只读重放。

> **2026-12-02 常驻维护围栏兼容**：`automation/service.py` 现同时识别 `<home>/resident/transaction.json` 与 `<home>/resident/deploy-journal.json` 作为不可变 release-slot 切换期间的维护围栏；能力目录、技能分类与既有 Automation 调度契约保持不变。

## 技能分类与当前可用性

从「能力中心 → 技能」按分类浏览已登记的内置 Skill、通用 Workflow 与推理方法。再选「状态 → 当前可用」查看适合在研究页直接选择的版本。数据源、模型工具、关联版本和场景要求会影响就绪状态。受限技能的快览列出需省略的章节，场景专用能力回到对应研究入口。当前可用表示目录通过预检，真正提交时仍核对会话、已选版本与原生发现。

投资大师分国内 9 项和国外 23 项。两类复用原内置能力注册及 DSH 发现，带版本化指令、案例库、引语库和来源资料。历史案例经会话只读资源加载。研究方法默认用文字交付，核对现状时使用本会话已获准的资料或数据来源。

`portfolio-benchmark-deviation` 与 `flows-positioning-analysis` 将 `get_index_constituents` 列为必需工具。使用[港股指数成分](overseas-indices.md)时须核对有效日和分页完整性。国金只提供成员和进出区间，缺少所需历史权重时停止相关计算，不能用当前成分、等权或板块成员替代。

[完整技能分类](manual/pages/reference-skills.md) · [使用示例](manual/pages/guide-skills.md)

八个股市分析 Skill 可在市场、研究框架或事件与政策分类下独立选择。各自接受问题与资料，输出事前情景或盘中更新。额外行情、公告等资料沿用当前会话授权。共享观察记录和模拟用法见[股市分析 Skill 联用](manual/pages/market-analysis-workflows.md)。

已登记 Fed RSS 跟踪使用原 Automation 和 FinGPT 工具，未安装新 Skill 或插件。其正式摘要清单只接收本轮可信公告的文件来源 ID，标题、日期、链接与摘要由 SDK 呈现；普通财务报告仍使用原观测与计算接口。冻结资料工具支持同快照行偏移续读，明确手动修复只用于已终态运行，不授予未知重放或外部投递权限。

G2B 为现有 Docker 管理器增加冻结制品、独立 stage 验收、显式晋级与回退；不会产生新的用户 Skill 或默认发布权限。研究、Automation、报告和原生 resident 原有能力保持；生产切换需真实部署结果，源码整合不表示已上线。

工具目录按原生实际注册核对名称与参数。DataHub声明包含既有 `purpose`／`quality`／`as_of` 输入，研究脚本声明既有 `code`／`report_plan` 二选一；目录不授予执行或质量资格，原权限与严格执行校验保持。无DSH源码环境的注册回归直接调用本地runtime模块，固定DSH完整插件核对另外留证。

Research Bot 对来源批次先判新鲜度，再冻结原件和准备技能。历史记录保存实际准入依据供核对。

Research Bot 只绑定已发布的技能或 Workflow 版本及内容哈希。运行时重验当前授权和原生发现，结果校验要求所绑定版本及 Workflow 已冻结子技能的实际加载回执。

财经日历是 Host 自有的固定公开来源界面，不安装技能或插件，也不授予用户任意数据工具调用权限。

## WeKnora 与能力中心（2026-11-06）

WeKnora适配提供资料服务出口，不创建新插件市场、安装器或执行器。当前研究的 `research_search_knowledge`／`research_read_knowledge` 只经原DataKey读取可信会话的current资料和命中回执，模型不能选择库、账号或写范围；原报告查询仍须批准scope。绑定、同步配置／扫描、时间批准和冻结保留认证用户明确动作。能力中心三分类、原技能／Workflow身份和入站四项只读MCP保持，资料worker的启用不恢复其他Automation日程。[资料合同](research-web-weknora.md)

已批准 scope 的新会话首轮可走 Host 单轮 grant 分支，仍复用 query／hit_id 工具协议；scope 和当前原生请求不来自模型参数。正式失败不回退普通 current，子会话不继承根授权，来源时间与正式报告资格仍单独复核。详见[单轮研究](research-web-weknora.md#host-批准范围的单轮研究)。

能力中心仅保留技能／连接器／插件：方法与通用Workflow并入技能，Tool在关联详情。连接器使用原MCP、DataHub和本机管理，插件复用原包生命周期。旧方法ID、版本、权限和历史深链保留；复制方法产生普通Skill草稿，不改原方法，也不继承其采用记录身份。定时任务薄入口复用原计划，报告专属Workflow仍从报告生产进入。

## 事件研究与能力授权（2026-11-04）

新增事件时间线、研究输入登记和评分接口属于原Host的确定性业务模块，不会将来源候选自动注册为原生Tool／Skill，不增加MCP权限，也不以目录或人工确认替代供应商、PIT及正式评分资格。模型解释仍通过原DSH能力与质量合同。

来源计划仅在Native通用Automation已开启且用户逐源启用后进入原心跳；tenant自动采集通道关闭，今日发现的窄跟踪同意不扩展到该计划。数据、方法和权限的具体边界见[事件集成合同](research-web-event-research.md)，原能力发布和撤权门保留。

首批八场景复用已发布能力，不把62个Skill名称或78个工具描述自动变成可执行版本。发送逐项检查必需能力原生发现、实际编译资源、来源准入和冻结版本；要求与真实加载回调分开。旧禁用／比较回执、插件授权和发布冲突门保持；静态候选或成功准备不准许调用MCP。场景质量schema2绑定全部要求，旧schema1不变，摘要不因引用已通过报告获得自身passed。

能力目录索引保存使用相同 UTF-8 JSON 的单次写入，保留原逐次保存、临时文件同步与原子替换。序列化、fsync 或替换失败仍保留上一索引并清理临时文件；未绕过冷启动、依赖新鲜性或能力验证。

Host 的来源请求/取消内存表在构造时即存在，来源工具仍复用原登记、取消和清理流程；不新增能力包版本、工具授权或原件信任。空闲观察不触发来源读取、模型提交或自动化执行。

华安冻结Run不再选择不适用的公司研究Workflow，而按Host验证的专属输入/工具投影提交。通用能力目录、其data_requirements和数据拒绝逻辑不改；不发布新泛化capability、不复用Automation任务身份，原Native审批/插件撤权/来源约束继续有效。

今日发现不发布新原生Tool/Skill或第二运行器：手动选择先固定golddata_intel事件归档，再由唯一DSH调用已授权能力。独立跟踪锁定原research_task定义、模型/profile和固定只读工具；禁用草稿、启用、运行、质量和通知各自保留，默认无MCP/外部投递，每条计划每日最多一次模型尝试。既有框架、Workflow及能力发布门不因事件摘要自动通过，合同见[今日发现](research-web-discovery.md)。


固定公开indices个人仓库桥属于Host市场页内部适配，不新增原生Tool、Skill、Workflow或Broker公开来源绑定，不伪造研究sid。能力发布、自动化依赖和私有来源准入保持原门；仓库已持久化或命中不提升研究质量及正式回测资格。

华安ETF周报在既有报告Workflow详情准备未发布的`huaan-etf-weekly-v1`继任版本，沿原版本API发布；
不新增执行引擎或公开原生Tool。主管理员身份、同源取数、原质量门、文件交付及正式定稿分别核验，
当前版本真实手动定稿后才可启用周五15:30日程。旧历史不继承新认证，见[周报生产合同](research-web-etf-weekly-production.md)。

本轮DataHub仍使用既有datahub_*工具ID，新增purpose/quality/as_of约束和真实尝试元数据；工具注册不表示来源可用，BaoStock仅三个已实现业务绑定开放。Skill/Workflow/Automation不会因此取得数据库写权限、个人凭据或新增模型预算，仓库由可信Host绑定。


2026-10-22 MCP隔离：仅macOS固定离线Python在新增权限、policy/runtime/安装树/schema复审后条件开放；逐次重验并在受管Seatbelt内执行。Node/npm、其他平台、凭据环境、网络和子进程需求保持受限或失败关闭。解析前字节/连接时限与真实进程回收分别核验，回收未知保留准入栅栏；固定远程及非受管Native维持各自合同。具体包就绪不由Doctor入口存在推断。

2026-10-22 能力中心新增插件页：固定包导入/文件核对/精确权限审核、支持与就绪状态、启用/撤权/回滚/卸载、个人与共享分发以及 MCP 原生确认/审批链。Skill/Workflow 复用 CapabilityCatalog，Command 展开为现有消息，Agent 经当前 session grant 调用唯一 DSH 原生 subagent；Hook 仅受审事件子集。升级保留仍批准旧会话的原字节，MCP 无法并存时明确 deferred，不静默换版。状态和未支持范围见[插件合同](research-web-plugins.md)。

2026-10-22 Wind历史工作区复用现有market_bars与factor_macro Tool ID；天软factor_macro只开放metadata/上市日/逐日因子三种封闭series，不新增Skill、Workflow、模型或Automation触发权限。Host历史job与账号图表偏好属于资产数据/UI状态，不是研究引擎。交接规范/raw/factors/metadata仍受会话和来源归属约束；估算筹码、厂商目录单位和有限预检不能提升为研究事实或质量通过。

全市场概览属于固定行情浏览页面，不注册新的Skill／Tool／Workflow，不启动Automation或研究会话。30／60秒刷新只在页面可见且日历允许时运行，取消、公开来源与用户缓存由MarketService负责；能力权限、日程和唯一DSH执行边界保持。

原AF连续指标工作区只迁入确定性浏览器公式、字段投影及本地固定图表资源，未增加Skill／Tool／Workflow或第二Agent引擎；不迁移AF委员会、数据库、协调器或其能力注册。财务／行业／股东／宏观缺数据时显示未知，估算筹码不能作为真实持仓或通过研究质量门。

能力目录初始化事务内只读取一次 Python 模块到发行包的清单，供内置能力的静态导入检查共享；事务结束（包括异常）立即清除。每次新的目录实例，以及初始化后的显式检查/发布，仍读取当前安装清单；来源可调用状态、凭据、版本约束与脚本安全检查不缓存或放宽。

原report_plan增加同节fact/formula数值引用及有界年度GDP推算；系统负责声明/笔记/中文呈现/审计附件，Host独立重建，不新增工具、来源授权、模型或自动化执行器。精度、输入和执行预算由固定代码实际强制，DSH wire的schema兼容调整不放宽这些边界。

原research_run_script扩展有界calculations数据配方，不增加工具或权限。模型选择实际证据，系统计算/组装/格式化；旧code保留独立检查能力。Host对任意客户端副本不授予信任，未验证分析和资料范围继续保持原准入及质量规则。

网页来源读取只增加从已取得完整字节产生的有界证据投影，不新增工具、来源授权或执行次数。来源日期冲突保持未知，数字声明仍经Host独立重算；自动化、Claw与旧能力合同不因SDK便利函数而放宽。

本轮未增加能力包、工具或准入字段。实际数值业务观测已可用时，提示使用已有report_plan；脚本仍可做独立计算与取证，补查仅沿既有一次授权，不把说明文字当新权限。

Host检查版链接及显式算式审计不增加能力、自动化动作或授权。Claw与旧能力流程沿原执行通道；只有带冻结研究合同的当前FinGPT报告启用检查链接约束，上传资料仍可下载。

research_read_source 只暴露 list/read 与来源 ID，不接受调用方 URL、正文、会话或凭据。原生插件从本会话真实完成的搜索事件同步有界身份清单，Host 按来源范围核对；读取的实际正文保存在本会话只读 inputs，并绑定 SHA-256。继承原模型工具准入与48次工具硬预算，取消经同一原生 call_id 传达；不授予浏览器登录、DataHub 或任意宿主网络权限。

脚本资源提供select_business_evidence(bundle,{准确id或唯一metric或metric@period:[要求ID]})，将选择与映射一起校验；evidence_section统一返回空numeric_claims，父来源重复项去重，business_观测ID不得冒充来源。write_summary_workbook分开数值Summary、ExactValues和说明表；render_markdown保留完整规范报告与缺口。所有函数仅格式化，不授予可信观察或质量结论。CPI可用真实历史月列/精确百分点；NIST可用实际原文句，中文推断仍独立核验。

报告资源新增load_business_evidence读取当前task/contract的便利投影，避免手抄大段观测；并不签发质量结论。Decimal计算结果和claim操作数保存为精确JSON字符串；来源定位格式只在真实ID和准确标题核对后接受。无新工具权限或模型重试。

实际业务证据的canonical_source、build_numeric_claim与evidence_section复用已打包报告资源，没有新Skill、Workflow、权限或Automation节点。对账/利率算术工具不是可信来源，调用成功不等于研究通过。

business_evidence只格式化原research_check_quality返回的受限Host业务观测；观测产生仍在原私有桥/允许来源/冻结任务内，不增加工具权限或补查轮数。输入未知、否定/条件、单位/表头不明确时保持未核验，不由模型提交观察获得信任。

calculation_evidence属于已打包的报告格式工具，模型在research_check_quality返回实际Host观测后显式调用；不新增可选能力、Skill/Workflow版本、Automation权限或模型补查预算，不把调用成功当质量通过。

research_check_quality沿原权限与一次补查预算返回规范来源及独立计算观察，不增加可选能力或模型重试。data-only配方由Host复算后才可用于原identity数值验证；模型自写observations没有信任效力。Skill/Workflow/Automation准入保持。

research_check_quality 是非用户可选的原生内部控制工具，仅核对 Host 冻结要求与实际资料；不能从工具参数修改验收标准、补查次数或执行预算。它不改动已批准 Skill/Workflow/Automation 的版本与权限，也不替代来源准入。

两模式会话侧栏统一后，Claw Agent日程位于新聊天下方，管理项目紧接其后；模式菜单不再展示重复的选择能力入口，能力从全局能力中心进入；原Skill/Workflow版本与原生调用不变。逐题卡片的“跳过”仅提供明确未回答记录，不能代替自动化或厂商权限授权。

搜索新增覆盖信息不授予能力、工具或恢复子 Agent 的权限；旧格式不可读记录仅报告搜索受限，不从目录存在推断可执行。

可选resident维护栅栏覆盖已有Automation准入/执行/恢复。已接受任务保持等待，
存在queued/running任务时延期部署；候选启动不因到期日程绕过维护或新增模型授权。

聊天试跑接受绑定真实任务名或精确ID的有界祈使首句，可附创建/修改限定、配对引号、明确版本及白名单约束；不以任意关键词或模型判断授权。显式旧版本拒绝，含混/条件/解释/否定仍走原生澄清；工具、来源及输出继续取已确认的不可变定义。

新增 external_data 业务能力和 datahub_get_external_data 原生工具，沿用已有版本/会话准入。
传输具备工具调用能力不表示所有兼容模型已验证；仍只准入有原生工具证据的精确组合。
停止和重试不创建新 Automation，重试须满足普通发送的交付与运行时资格检查。


Hot周期计划管理不要求启用旧Automation功能；别名直接沿Hot接口授权，旧Automation关闭时其研究执行/投递接口仍404。Hot管理成功不会提升模型、工具或外发权限，Hot未配置错误保持503可见。

Automation运行计划提供Hot周期简报管理入口与HTTP适配；其计划和周期run以Hot PG为唯一事实源，由Hot调度器创建，未登记为旧Automation周期任务。启用只授权既有资料冻结；不会扩大模型预算、工具许可、外发渠道或正式ResearchService准入。

Hot流预算adapter是内部Runtime插件；子会话沿真实session ancestry绑定根Hot run。
它复用私有Host数据key及既有能力guard，没有新的模型访问工具；正式零重试研究仍待验。

Hot 交接准备复用既有 ResearchService 会话与 DataHub 冻结资料，没有新增 Skill、
执行器或 Automation 调度。当前准备接口不会发送模型消息；Hot 周期简报及正式研究
仍需独立接入现有运行与预算边界，不据 session 创建成功宣称执行可用。

原生 Todo 的冲突记录仅影响研究计划投影；既有 Skill/Tool 授权、Automation 草稿确认与版本门不变。历史、分页与 SSE 共用保留冲突证据的缓存归并，不能将坏快照视为能力执行完成。

Docker 模型来源 `docker_encrypted` 只表示凭据存储，不提升 Tool、MCP 或 Automation 可用性。
Linux 严格沙箱守卫和活动任务期间的凭据修改拒绝保持；文本生成不证明研究执行能力。

Claw的能力选择与当前会话工作区继续复用原生能力目录，侧栏切换不调用能力或改变批准范围。DataHub工具注册与可调用状态分开：未适配/不可用的业务错误要求说明缺口，不能用另一通道的成功冒充该工具成功。执行时钟只提供时间上下文，不构成工具调用、资料访问或来源核验证据。

直接研究型日程的工具白名单同步限制 DSH 模型可见目录和执行准入；不修改全局能力目录，不自动加载 Skill 或授予子 Agent。旧 Skill/Workflow Run 不套用新研究任务续答契约；选择能力仍只是准备普通研究草稿。

本轮 Claw 日程采用直接 `research_task`（schema_version=1），锁定研究描述、模型、输出要求、资料与工具白名单。用户确认创建并启用后才生效，创建不立即运行；旧 Skill/Workflow/报告任务保持兼容。修改以同一 ID、expected_version 和变更确认卡生成新定义版本，Run 保留不可变 definition_snapshot；手动试跑与 schedule 触发分别记录，不改下一次计划时间。能力与连接管理统一在能力中心，Claw 仅选择能力，Agent 日程使用独立表格。DSH 仍是唯一研究引擎，Automation 仍是唯一调度层。


Docker 模型密钥后端只改变固定凭据 ref 的存储，不授予 Skill、MCP、Automation、工具或
研究脚本权限。加密密钥可读取和设置保存成功均不能推导真实推理通过；生成测试仍显式调用
原 DSH 无研究工具 preset，失败不自动重试或清理用户凭据。

模型设置的活动查询仅证明可安全更改新会话选模，不证明历史 unknown 子 Agent 可恢复或能力可执行。能力空闲、历史交互与执行继续使用默认严格子会话查询；不能借模型保存获得能力授权。

Claw 的技能与连接入口直接复用本目录；研究日程草稿通过 `rwb_prepare_automation` 提出，锁定真实能力版本及 SHA，用户确认后复用 Automation 保存并保持停用。该工具属于内部控制，不可手动添加为外部 Tool，不赋予 MCP 或投递权限。

Automation 原生创建之后先保存会话/报告关联，再提交或监控。报告首次关联须核对 Runtime 事实源、本次新建身份和锁定 workflow/version；陈旧或异目标引用不得进入自动取消。恢复不 create/send，普通会话缺执行证据时为 native_submission_unconfirmed；报告仍通过原报告 Run 等待校验和产物，不因聊天完成就成功。

能力目录、安装与授权不会因模型页保存或生成测试成功而提升为可调用。Automation继续复用原生研究create/send；新增默认模型只用于新会话，旧会话保留选模，凭据清除或提交未知时拒绝新的模型消息。最小生成使用无研究工具preset，工具能力必须通过单独的受控研究证据确认，不据模型名称推断。

MCP 内部控制 reader 的纯 parser 由 stdlib helper 共享，原版本/额外字段与错误语义保持；
显式 origin 事务已接入 macOS 双模式启动链，保留控制 token 和额外字段，不改变工具授权、能力版本或审批。

Native 和 Docker 使用同一能力目录、版本、MCP 风险与 Automation 锁定任务合同。Registry 认证、
MCP 安装/OAuth/完整性密钥以及投递渠道秘密由同一后端接口存取，但保留各自服务命名空间：
Native 默认系统 keyring，Docker 仅使用显式配置且权限受检的私有凭据目录。模型密钥仍由
DSH 拥有；模式切换不迁移任何凭据，Docker 服务健康也不证明宿主系统集成可调用。

能力中心属于 `app/research_web/capabilities/`。产品保存草稿、不可变版本、来源和校验结果；
DSH 仍是唯一执行引擎，Workflow 编译为原生 SKILL.md 步骤模板，没有第二个运行器。
目录读取不依赖会话、在线 DSH 或模型调用。工具目录为当前研究 composition 的只读声明，
不表示运行实例在线、凭据已配置或某个 DataHub Tool 已进入当前 Runtime 的 `enabledTools`。

`#/skills` 的 v0 能力工作区以 `kind=skill|tool|workflow|data` 作为四个互斥主标签，默认进入
`kind=skill`，不再提供“全部类型”混合流。类型内继续使用 `view=library|mine|plans|connections|market`：
Skill 提供能力库/我的 Skill，Tool 提供工具目录/MCP 市场/连接状态，Workflow 提供能力库/我的 Workflow/
运行计划，数据提供数据能力/数据源与连接。无 kind 的旧 `view=plans` 映射到 Workflow，
`view=connections` 映射到 Tool；既有 kind 深链继续有效，不适用的 view 会回落到该类型目录。
`ui/capability-workspace.mjs` 只聚合本节已有的能力、Tool、数据目录、报告 Workflow 和连接安全摘要，
不建立线上 Skill 商店，也不把缺少可信字段的记录标为 NEW、热门或排名。快览弹窗只展示目录事实；
“立即使用”仍调用既有选用逻辑并返回 FinGPT/Claw 草稿，不自动发送。编辑、版本、回滚和报告
Workflow 管理继续进入原专用管理视图。

DataHub Tool 的可选状态读取统一连接中心的安全摘要，而不是直接读取来源环境变量。配置已保存、单次检测成功、Provider 已适配和当前 Runtime 可调用是四个独立事实；16 个品牌无关工具始终进入 Runtime 注册集合（含 external_data），DataHub Broker 在每次调用时按最新状态动态选源。没有可调用来源时工具明确失败，配置或探测状态变化不要求重启 Runtime。

`datahub_market_bars` 与 `datahub_market_snapshot` 的公共 Tool schema 接受显式 `asset_type`；当前 Wind binding 只声明股票资产，
并要求值为 `stock`。缺失类型、指数或 ETF 均由 Provider 在 adapter 初始化前失败关闭，指数只能通过
`datahub_index_data` 的 points 口径查询。Capabilities 目录展示这一受支持子集，不因六位代码形式
推断或扩展 Wind 的可调用资产范围。

当前目录包含原 30 个内置 Skill、9 个 `research-pack-*` 确定性包和 4 个内置 Workflow。九包的来源覆盖与完整研究状态见[组合包后端合同](research-web-research-packs.md#b1hostnative后端闭环)；其中并行接入的“因子库研究”继续使用
统一连接中心提供的受控数据工具。2026-09-08 新增的五个专用研究 Skill 通过现有原生发现
机制路由，没有新增路由卡片、能力类型或执行器；原有能力与四个 Workflow 的稳定 ID 和历史
版本不被覆盖。旧内容生产代码仍只按可独立验证的脚本、提示和模板迁移；Evidence、Claim、
Quality Gate 与旧报告编译链没有恢复。

`app/research_web/skills/_shared/` 另维护 `cpu_bounded_v1` 公共资源约定：`cpu_budget.py` 提供
50,000 行/64 MiB 累计输入、5,000 行单序列、50 标的 × 1,000 行和 16 MiB 累计制品的确定性验证，
超限固定 `workload_too_large` 且不截断；`input_contract.py` 校验 provider、mapping/version、单位、
日期语义、复权与未来数据，日期只接受扩展格式 `YYYY-MM-DD`，并统一校验可选 `source_hashes` 的
规范非空 key 与 SHA-256 value；显式 null、带首尾空白或包含 CR/LF/Unicode 行段分隔符的 key 会被拒绝，字段缺失时结果以 limitation
明确降级。CLI 只公开安全的 limit/actual/reduce-scope 超限元数据；结果与 provenance 协议规定 `as_of`、规范化 parameters、
dataset refs、status、limitations、method version、source hashes 和 `internal-only` rights。它们是供
后续 reviewed calculator 种子复制并哈希封存的资源，不注册为独立 Skill，也不增加工具权限。

六个 Stage 2 Skill 另外受 catalog comparison receipt 门控：fresh catalog 保持 disabled；已知初版
脚本升级时先撤下原生投影并持久禁用，发布、保存或校验异常均保留 disabled/uncertain 或使初始化
失败，绝不恢复 enabled。登记入口只接受宿主可信登记器认证的 evidence artifact 路径；artifact v2
必须以 HMAC-SHA256 绑定当前脚本、提交的 synthetic input、独立 Wind/Excel actual input、固定宿主
执行器身份/可执行文件摘要、输入来源、仓库 golden 与 actual result。登记密钥只存在宿主环境，
`research_run_script` sandbox 的显式最小环境不继承它，因此被审计算器和普通 JSON 不能自证。catalog 解码完整
JSON 后递归比较业务值：数值使用 `rtol=1e-6`、`atol=1e-8`，日期、分类、信号和其余非数值严格
一致；摘要自洽但业务结果不同仍拒绝。启用、回滚和每次 selection 都会重新验证 artifact 存在且摘要和
绑定未变化；启动时还审计全部已启用的 receipt-gated 能力，不依赖已知旧脚本摘要。非 v2、HMAC/
证据不可复核或宿主登记密钥缺失时撤下原生投影并持久化 disabled，合法 v2 在登记器可用时保持启用。该本机完整性校验不宣称能防止已取得宿主密钥的本机管理员
主动改写证据；没有真实 artifact 时仍可发现但不可执行。六 CLI 在 POSIX 从 cwd fd 逐组件
openat/no-follow，在 Windows 校验打开句柄最终路径和 reparse 属性。dataset refs/source hashes 各限
32 项、复制文本限 4096 字符，完整 JSON envelope 按 UTF-8 计不超过 64 KiB；成功 stdout 不附加
换行，因此恰好 65,536 字节仍可完整通过 sandbox 门。无法表达时返回完整
小型 `workload_too_large`/`reduce_scope`，`row_delivery` 不再重复顶层 refs，也不依赖 sandbox 截断。

synthetic input 与 actual input 不仅路径必须不同，读取后的 SHA-256 也必须不同；复制 synthetic 到
另一文件并重新签名仍按无效 evidence 拒绝。Stage 3/4 合法回执测试分别使用提交 source artifact
与业务等价的完整 actual input，避免只靠格式或路径制造“独立”证据。Stage 4 缠论结果顶层必填
回传所有记录共同的 `asset_id`，记录身份全部改变时结果身份同步改变，混合身份仍拒绝。

Stage 2 六包输出的 parameters、dataset refs 和 provenance 现使用与 Stage 3/4 一致的严格公共
schema：必填字段、类型、provider、日期、SHA-256、32 项上限和额外字段均受约束。event-review
先取标的与基准的共同交易日，再从相邻共同日同时计算两边收益；单侧缺日不会把不同跨度配对。

七个 Stage 3 Skill（基金匹配、基金穿透、组合重合度、组合基准偏离、行业景气度、行业象限监控、
行业拥挤度监控）复用同一 `cpu_bounded_v1` 与 comparison receipt verifier。它们在 fresh catalog
中可发现但全部 disabled，不进入原生 provider candidates；真实 Wind/Excel comparison evidence
未完成且未由宿主登记器签名前不能启用或回滚到 enabled。七包提交真实可哈希 synthetic source
artifact 并由 fixture/golden/provenance 绑定其摘要，不再使用占位哈希。Stage 3 旧版本迁移使用封闭
的完整 SHA-256 白名单，兼容初始脚本和基金穿透、组合基准偏离的已发布直接父脚本；命中后新版本
保持 disabled，旧原生投影与旧版本 receipt 都不会转移到 successor。未核验的 DataHub 映射均标记
`callable=false`，只接受 provider 与 dataset refs 一致的 synthetic/user_input。基金穿透支持单一快照
percent/decimal、多层与重复路径，对全部给定基金子图 cycle fail-closed，并以按深度 DP 聚合汇合 DAG
的权重和路径数；组合计算拒绝隐式杠杆，基准偏离要求每条记录显式携带并严格匹配顶层报告期、因子日和行业映射版本，
同一 canonical `asset_id` 跨组合/基准的行业与因子事实也必须一致；因子日期仍绑定同一持仓快照；
三个行业计算器只接受预聚合行业数据，景气贡献全局最多投影 128 条，拥挤度强制统一交易日序列、
每日行业额总约束及至少两个同方法滚动观测。七项仍使用严格日期、有限
数值/受检算术、安全相对 JSON loader、完整 64 KiB envelope 和无尾随换行 stdout，不增加网络、GPU、
VBA、CJPY、绝对路径或新的执行权限。

五个 Stage 4 Skill（利率均线择时、股权风险溢价择时、风格轮动、平台突破、缠论确认分型与笔）
同样是单一职责 CPU 计算器。前三项最多处理 5,000 个日频观测；平台突破仅接受最多 50 个明确标的、
每标的最多 1,000 行，并且当前 bar 不参与平台估计；缠论仅实现严格确认分型和非递归交替笔子集，
相等平台、双重枢轴或过近反转返回 `ambiguous_structure`。所有输出保留样本、条件、反例、失效条件
和数据截止日，并标记 `research_only=true`。利率、风险溢价和风格输入/输出同时携带受审
`series_identity`，固定 descriptor role、version 和 tenor 并校验 identity 格式；synthetic 精确绑定
fixture，`user_input` 可提供真实业务 identity 并原样回传，Wind/DataHub 仅接受 field mapping 的精确
生产身份白名单。期限、角色/版本错配以及风格 A/B descriptor 交换或重复 identity 均失败关闭。
风格均线乖离与相对强弱动量各有独立 golden。当前没有可核验的 Stage 4 已发布前身，故不建立猜测性
迁移摘要；catalog 只做新增种子，receipt 仍严格绑定不可变版本。

阶段 2A 的只读 MCP 市场在三阶段 CI 通过后默认开启；显式设置 `RESEARCH_MCP_REGISTRY_ENABLED=0`
仍会关闭该入口。目录聚合随仓库
配置的官方 Registry 与用户显式配置的私有 Registry，并以
`(registry_id, server_name, version)` 保持身份独立；同名服务器不会合并或覆盖。官方适配器固定
调用 `/v0.1` 搜索、版本与不透明游标接口，ETag、同步时间和游标随最后成功结果原子保存；同步
失败返回带 `stale` 标记的最后成功缓存，不用错误或空结果覆盖缓存。Bearer/OAuth 凭据仅保存到
凭据服务 `ResearchWorkbench.MCPRegistry`，产品索引只保留引用。Registry 默认必须使用 HTTPS；
只有 `auth=none` 且主机精确为 `127.0.0.1`、`localhost` 或 `::1` 时允许 HTTP，OAuth 授权与 token
端点始终要求 HTTPS。规范化、缓存和 API 保存有长度限制的 Unicode plain text，拒绝控制字符与
surrogate，不做 HTML entity escape；UI 只在最终 HTML sink 转义一次且不加载远程图标。

包记录将客户端识别能力与不可变制品引用拆为 `package_type_supported` 和 `immutable_reference`。
这两项只说明包类型是否被当前客户端识别、Registry 是否登记了固定版本或所需摘要；未知包类型仍
可浏览。Phase 2B 只对 npm、PyPI、MCPB 固定目标或 Streamable HTTP 生成安装预览，且预览、确认、
安装、健康探测、启用和研究授权始终是独立步骤。

`app/research_web/mcp_runtime/` 使用官方 `mcp>=2,<3` SDK 提供 Streamable HTTP / stdio、工具、
资源、提示及 OAuth 客户端。npm 拒绝生命周期钩子并使用固定 lock/integrity 和 `--ignore-scripts`；
PyPI 只从本地 wheelhouse 按完整哈希安装；MCPB 校验 Registry 摘要并拒绝越界链接。远程端点只允许
HTTPS 或字面 loopback，关闭自动重定向；OAuth 使用 PKCE、state、元数据发现、受众校验和系统
凭据库。安装清单不可变，更新必须从 Registry 新版本重新预览，不能原地替换。
PyPI 安装优先使用当前解释器的 `pip`；uv 管理的精简环境没有内置 pip 时，安装器只回退到已存在的
`uv pip install --python <当前解释器>`，继续保留 `--no-index`、哈希、无依赖和目标目录参数。
uv 配置与缓存被限制在 staging 私有目录，不读取用户级配置，也不会自动联网或安装 uv。
staging、安装 payload、清单和确认令牌重放目录在所有平台拒绝非目录、符号链接与 Windows
重解析点；POSIX 继续校验 group/other mode 及所有者，Windows 不使用没有 ACL 语义的 mode 投影
阻断服务启动或安装预览。

健康探测为每个工具保存版本、schema SHA-256 与风险等级；默认风险为
`external_write_high_risk`，第三方声明不能降低。会话只获得用户明确选择的快照；私有数据需要会话
授权，外部写入和高风险调用每次产生人工审批。无人值守必须同时满足 `read_only`、
`allow_unattended=true` 和任务锁定快照。DSH 只加载 `mcp__{installation}__{tool}`，Host 每次调用
复核安装版本、schema、会话授权和审批。Publisher 仍只生成 `executed:false` 的外部 CLI 交接。

Workflow 的“运行计划”由 `app/research_web/automation/` 提供通用 Automation。每个任务锁定目标
种类、ID、版本和内容 SHA，并保存输入模板、工作空间、输出格式、允许的 MCP 工具快照、日程与
投递引用。服务重启只补最近一次遗漏；重叠触发记录 `skipped_overlap`，版本漂移记录
`blocked_version`，研究失败只能手动创建带 `retry_of` 的新 Run。投递有独立状态和三次重试，
不会修改已经完成或失败的研究结果。

无人值守 MCP 只能调用任务明确锁定且同时为 `read_only`、`allow_unattended=true` 的工具；
私有数据须有任务级授权，外部写入与高风险工具不会被 Automation 调用。SMTP、通用 HMAC Webhook、
飞书、企业微信和钉钉的 URL、密码及签名秘密只进入 `ResearchWorkbench.Delivery` 凭据服务。

## API（全部位于 `/api/research`）

| 方法与路径 | 输入 / 返回 |
| --- | --- |
| GET `/capabilities?kind=skill\|workflow\|method` | `{items, publication_uncertain}`；不传 kind 返回全部；Method 只读 |
| GET `/capabilities/{id}` | 概览、`draft`、`checks`、当前版本 `steps` |
| POST `/capabilities` | `DraftInput`；201，创建手动草稿 |
| PATCH `/capabilities/{id}/draft` | 完整替换草稿的 `DraftInput`，不改变已启用版本 |
| POST `/capabilities/{id}/copy` | `{name,slug}`；201，内置/自建 Skill／Workflow 可复制，Method 拒绝复制 |
| POST `/capabilities/import` | multipart 单个 `file`：精确名 `SKILL.md` 或 `.zip`；201，返回草稿及检查 |
| POST `/capabilities/{id}/check` | `{valid,status,issues:[{code,message,path}],bindings,checked_at,executes_code:false}` |
| POST `/capabilities/{id}/publish` | 检查通过后新建整数版本并启用；不修改原版本 |
| POST `/capabilities/{id}/disable`、`/enable` | 停用/重新启用当前版本 |
| POST `/capabilities/{id}/rollback` | `{version:整数}`，显式切回已有版本，不创建或重写旧版本 |
| GET `/capabilities/{id}/versions` | `{items:[{version,native_name,metadata,published_at,sha256,current}]}` |
| GET `/capabilities/{id}/versions/{version}` | 原始指令、元数据、文件及步骤，`read_only:true` |
| GET `/capabilities/{id}/versions/{version}/export` | ZIP：SKILL.md、capability.json、可选 workflow.json／method.json、资源 |
| GET `/tools` | 来自 `guard.mjs` + `datahub-tools-schema.json` 的真实注册声明：10 域 48 个业务数据工具及研究/控制工具；DataHub Broker 在调用时按最新可用 Provider 选源并保持 fail-closed |
| GET `/workflows` | 同一能力目录中四项种子及用户 Workflow；没有平行目录 |
| GET / POST `/mcp/registries` | 列出或保存官方/私有 Registry 的非敏感配置；关闭功能开关时为 404 |
| GET / PATCH / DELETE `/mcp/registries/{registry_id}` | 读取、修改或删除单个 Registry；秘密只通过凭据引用管理 |
| POST `/mcp/registries/{registry_id}/sync` | 执行一次目录同步；失败时返回最后成功缓存并标记 `stale` |
| GET `/mcp/servers` | 按 Registry、搜索词、包类型与不透明游标浏览服务器；身份不跨 Registry 合并 |
| GET `/mcp/servers/{registry_id}/{server_name:path}/versions/{version}` | 返回指定身份三元组的 Unicode 纯文本详情，以及 `package_type_supported` / `immutable_reference` 两项包事实；不承诺可安装 |
| POST `/mcp/publisher/preview` | 生成规范 `server.json`、SHA-256 与完整外部 Publisher CLI argv；不执行 |
| POST `/mcp/publisher/validate` | 校验不可变发布描述并返回 `executed:false` 的外部交接结果 |
| POST `/mcp/installations/preview` | 解析固定版本，返回未截断 argv、来源、全部制品哈希、环境变量名称与短期确认令牌 |
| GET / POST `/mcp/installations` | 列出不可变安装及真实 Runtime 状态；确认摘要完全一致后执行隔离安装 |
| GET / PATCH / DELETE `/mcp/installations/{id}` | 读取安装、逐工具保存风险等级；仅停用后可移除 |
| GET `/mcp/installations/{id}/status`、`/capabilities` | 返回激活/健康状态与 Host 拥有的 schema、风险策略投影 |
| POST `/mcp/installations/{id}/probe`、`/enable`、`/disable`、`/update` | 探测与 DSH 原子激活/回滚；update 返回必须重新预览的新版本约束 |
| POST `/mcp/installations/{id}/oauth/start`、GET `/mcp/oauth/callback` | 启动并完成 PKCE OAuth；token 只进当前模式的凭据后端 |
| POST `/sessions/{id}/mcp-authorizations` | 锁定安装版本、工具名和 schema 哈希的会话授权 |
| POST `/sessions/{id}/mcp/resources/read`、`/mcp/prompts/get` | 对已激活且已授权安装代理资源和提示请求 |
| GET `/mcp/approvals`、POST `/mcp/approvals/{id}/approve`、`/deny` | 不暴露参数正文的一次性人工审批 |
| GET / POST `/automations` | 列出或创建锁定版本和内容 SHA 的通用任务；功能关闭时返回 404 |
| GET / PATCH / DELETE `/automations/{id}` | 读取、完整校验更新或删除单个任务；运行中不可删除 |
| POST `/automations/{id}/enable`、`/disable`、`/run` | 启停或手动触发；版本漂移与重叠均保留可审计 Run |
| GET `/automation-runs`、POST `/automation-runs/{id}/retry` | 查询研究/投递双状态；手动重试创建关联的新 Run |
| GET / PUT `/delivery-channels` | 管理非敏感渠道投影；秘密写入当前模式的凭据后端且不回显 |
| POST `/automations/migrations/report-schedules/preview`、`/apply` | 只读模拟一次性和每周日程，对比已保存、旧调度和新调度的下一次 UTC 时间。专属执行人、正式周报策略、外部派发、已接管或时间不符时拒绝移交。应用时持目录锁复算，先保存停用的新计划，再停旧启新，异常时回滚。模拟不生成报告。 |
| POST `/capabilities/creation-sessions` | `{kind:"skill"\|"workflow",goal}`，201，真实创建会话并返回未发送的 `draft` |
| POST `/capabilities/from-artifact` | `{session_id,file_id}`，201，仅专用创建会话实际 outputs 产物导入为草稿 |

普通失败为 `{error:{code,message}}`；名称/slug 冲突、内置覆盖、活动回合和历史版本选择冲突
为 409；草稿不兼容为 422；压缩上传超过上限为 413；存储/发布异常为 503。
内置只能复制修改；允许停用/启用，不能编辑或再次覆盖发布。草稿编辑无需运行实例在线。
`status` 为 `draft/invalid/blocked_dependencies/enabled/disabled`；已发布能力编辑后仍保留
原 `enabled/disabled` 状态，`has_draft:true` 与 `checks.status` 表达未发布候选状态。

### 草稿契约

```json
{
  "kind": "skill",
  "metadata": {
    "name": "我的研究",
    "slug": "my-research",
    "description": "围绕上传资料开展可追溯研究",
    "category": "资料研究",
    "inputs": [{"name":"question","label":"研究问题","type":"text","required":true}],
    "scenarios": ["解读资料"],
    "default_formats": ["md"],
    "required_tools": ["research_run_script"],
    "dependencies": []
  },
  "instructions": "---\nname: my-research\ndescription: 有来源的研究\n---\n# 研究\n核对来源，列出缺失。",
  "files": [{"path":"templates/report.md","content":"# 报告"}],
  "steps": [],
  "reviewed_scripts": []
}
```

`inputs.type` 为 text/file/date/number。格式为 md/html/docx/xlsx/png。
文本文件用 `{path,content}`；图像等二进制用 `{path,base64}`。返回文件包含 size/sha256，
可读 UTF-8 用 content，其他用 base64。编辑接口不是 JSON Merge Patch，发送完整候选；
不要回传服务器生成的 `file_issues/import_issues`。前一原始上传仍保留在私有 originals。
`instructions` 必须是完整 SKILL.md；name 必须等于 metadata.slug，缺字段不补默认后宣称兼容。
ZIP 必须以包根 SKILL.md、capability.json 开始，不自动移动多层目录。
单独 SKILL.md 因缺产品中文元数据而形成 invalid 草稿，用户编辑后才能发布。

Workflow 的 kind 为 workflow，instructions 可空；steps 为有序
`{title,instruction,skill_id?:已启用Skill的产品ID,tools:[]}` 数组。
发布记录关联 Skill 的具体版本与 native_name；关联版本变化或停用后，该 Workflow
不能再用于发送（包括未选择能力、由模型自主发现的发送），须停用该 Workflow 或编辑重新发布。
步骤是计划模板，不应由前端标记为已经执行。

### 内置研究 Skill 边界

能力中心由 `seeds.py` 的声明式元数据生成 30 个内置 Skill。资料解读、公司研究、行业研究、
基金评价、市场解读和因子库研究保持各自既有入口；本批新增能力只在下列窄场景触发：

| 专用 Skill | 正向触发 | 反向边界 |
| --- | --- | --- |
| 研报增量分析 (`sell-side-report-reader`) | 卖方研报或研究文章的增量、公开时序、可信度与证伪 | 一般通读、提取和格式转换使用资料解读 |
| 金融事件研究 (`finance-news-event-research`) | 单一、有时间戳的公告、政策、新闻或突发事件及其传导链 | 多事件复盘、盘前或市场综述使用市场解读 |
| 产业链与主题研究 (`industry-chain-research`) | 价值流、瓶颈、主题阶段及受益/受损映射 | 完整供需、竞争格局和行业关键指标使用行业研究 |
| 业绩与一致预期 (`earnings-consensus-research`) | 单家公司业绩、指引、预期差与机构分歧 | 完整业务、财务、竞争力、估值与风险使用公司研究 |
| 宏观与跨资产 (`macro-asset-research`) | 宏观制度、政策、流动性及利率、汇率、股票、信用和商品传导 | 不用于单一公司、产业链或日常多事件复盘 |

十八个 CPU 有界 Skill 是独立计算器；Stage 2 包括 `daily-market-brief`、`policy-sentinel`、`event-review`、
`etf-flow-monitor`、`earnings-report-monitor`、`earnings-preview-monitor`。它们只读取会话中已取得的
相对路径 JSON，按照包内 schema 和字段映射验证输入，再返回 `cpu_bounded_v1` 公共字段。市场简报
不复制事件/政策分析，政策哨兵不生成投资建议，事件复盘不为样本不足的 beta 设默认值，ETF 不猜
分类，两类业绩计算器不补齐缺失字段或暴露。每个包独立携带 provenance、synthetic fixture/golden，
种子还复制共享预算、输入契约、结果和 provenance 协议进入不可变版本并重新计算 reviewed script
哈希。六项在真实 Wind/Excel 对照尚未执行时初始为 disabled：目录可发现、详情可检查，但执行选择
返回 `capability_disabled`，也不会投影进 DSH 原生 provider candidate 目录；只有登记成功的 macOS
Wind 对照 receipt 后方可启用。每日简报的五类数据集合均为必填，市场宽度只接受非负整数；每日简报
与 ETF 资金流的币种固定为 CNY。

不登记独立研究路由 Skill；触发与反向条件写入每个包的 frontmatter、产品说明和分类，交给
现有 DSH Skill discovery。五个专用 Skill 的 `default_formats=[]`，默认在聊天中回答；只有用户
明确要求文件且当前 Runtime 实际暴露对应工具时，才生成并核验 Markdown、HTML、DOCX 或 XLSX。
这不更改其他四个既有通用 Skill 的历史默认格式；资料解读原本也以聊天交付为默认。

### 共享证据协议与运行时降级

`app/research_web/skills/_shared/evidence-protocol.md` 是品牌中立的唯一维护源码，不是可调用
Skill。种子构建把相同字节复制到每个专用能力包的 `references/evidence-protocol.md`；发布后
它与该版本其他资源一起计算 SHA-256、封存和导出，因此后续协议修改不会改写历史版本。
协议统一来源层级、事实/来源观点/新增证据/研究推断、日期与口径、比较基线、反向证据、
情景、失效信号和非个性化建议边界。

金融事件、产业链、业绩和宏观能力只声明 `web_search`；研报增量分析声明
`research_run_script` 与 `web_search`。DataHub 和文件生成工具只有在 Runtime 实际暴露时才
使用，不是包的必然前提。搜索摘要只用于寻找候选来源；决定性原文、完整正文或附件无法读取
时输出“证据不足”或“无法判断”，不能用摘要或模型记忆补齐。

研报 PDF 文本只通过现有 `research_helpers.read_pdf` 读取。结构化摘要校验与 SVG 知识图谱
脚本作为包内受审 Python 资源在研究沙箱执行，包含显式错误处理和日志；没有宿主路径、安装、
shell、Poppler 或子进程依赖。v1 不裁剪 PDF 原页；可读图片附件可作原图证据，关系均有来源
定位时可重绘 SVG，否则明确“视觉证据受限”。行动含义必须标明研报明示/隐含、适用对象、
时间窗、条件、来源定位和失效信号，不转换为个人仓位或买卖建议。

产品硬改名后的历史目录可能仍保存 `af_run_script` / `af_public_data`。目录启动迁移不会
覆盖历史版本：内置包从当前受审种子创建新的不可变版本；仅包含旧脚本名的用户包安全替换为
`research_run_script` 后创建新版本；含歧义旧数据工具的用户包保留并要求人工审查。Skill 版本
升级后，只有仍在受审种子清单中的内置 Workflow 可随迁移自动重新绑定。
非内置 Workflow 的绑定失效时，重启保留原发布版本和未发布草稿。用户须显式重新发布
以采用新绑定，或停用该工作流。迁移幂等，失败会恢复原条目并记录错误。

### 会话与提交

已有 `POST /sessions/{sid}/messages` 支持 `capability_id`、`capability_version`（正整数）、
`tool_ids`（仅表达已登记可选工具的使用意图）及最多三个 `method_ids`。推荐客户端始终传选中的
能力版本。新数据能力统一选择 `datahub_*`；工具名使用子系统语义，不依赖产品名称。
版本省略时首次受理绑定当时版本；同一幂等键重试使用原收据，不重新执行、不因后来停用而重发。
非当前版本需要先显式回滚；`skill_id` 保留兼容，原有五个内置 Skill ID 不变。
显式 `expected_formats`（包括空数组）优先，否则用能力默认格式。

目录列表、详情与外部技能发现按已发布版本检查声明的 Python 包依赖。工作流逐一检查绑定版本，重复引用同一技能只报告一次。包缺失或版本不符时标为不可用，草稿不影响判断。恢复兼容版本后再查询即可更新，调用时仍独立核验。

发送前在同一锁内验证状态、真实 `skill.list` 的 exact native_name、依赖和包哈希，
将启用目录资源复制为本会话只读快照；因为 DSH 也会自主挑选 Skill，所有已启用包均提供快照。
快照前对整个启用目录调用与显式选择相同的校验：任何包的依赖/工具、关联版本或原生正文失效，
均明确拒绝本次发送、不会提交模型；不静默跳过仍可被原生发现的失效包。
目录就绪检查和显式选择均核对当前版本及工作流绑定技能的原生正文。正文缺失、不可读或与发布版本不符时，
返回 `native_package_unavailable` 并拒绝使用。重复绑定只核对一次，恢复原始正文后重新查询即可。此检查不能代替会话的 `skill.list`。
已存在快照不覆盖，跨会话不共享可变路径。收据记录用户选择 `capability` 及可用快照
`capability_catalog`；详情返回 capability/capability_history，不能将可用快照列表说成实际执行列表。
DSH 得到的是原生 slash invocation 与当前会话相对资源指引，不绕过其原生 Skill loader。
旧会话原有 `resources/skills` 不改写。

Method 由 `ReasoningMethodSpec` 固定语义版本、触发／反向触发、输入／输出契约、程序、组合关系和
评分规则；首版十项均为内置只读、无脚本、无依赖、无工具权限。Skill／Workflow 可声明
`method_policy`，解析优先级为必需、用户选择、推荐、模型补选，去重后最多三个。选中版本被复制到
会话资源并由 DSH 原生 Skill 包装加载；实际采用后调用 `rwb_record_method_use`，只记录 ID、版本和
来源。必需／用户选择缺证据时阻断完成，推荐／模型补选缺证据时降级。默认推荐在真实评测前为空。

创建接口只创建真实会话并把候选要求放入 draft；不自动提交模型、不自动发布。
创建提示直接包含当前 Metadata 模型的 JSON Schema（必填、枚举、禁止额外字段）；
inputs.type 明确为 text/file/date/number，default_formats 只选目标需要的格式，
标准库不作为第三方依赖、仅标准库时 dependencies=[]。明确 outputs 已存在且不探测宿主 cwd。
仅 Workflow 创建附带 workflow.json 和 Step 模型约束。提示不保证模型首稿兼容，仍必须执行实际检查。
用户通过普通消息接口开始制作包，结束后选择实际 outputs/SKILL.md 或候选 ZIP。
选择根 SKILL.md 时仅一并读取实际根 capability.json/workflow.json；需要脚本/模板时产出完整 ZIP。
主文件与伴随文件以本次安全文件清单为准，重命名/删除遗留的历史索引不再参与打包，也不删除历史索引。
固定伴随路径仍存在但不安全（链接、目录等），或列举后读取失败时明确拒绝，不静默忽略。
缺少 capability.json 保留 invalid 草稿且不能发布；专用会话的候选解析类型必须符合 creation_kind，
例如 Skill 会话多出 workflow.json 或 Workflow 缺步骤文件会422 creation_kind_conflict，要求修正原文件。
不会自动删除多余文件或悄悄转换类型。显式选择 ZIP 时只检查该 ZIP，不合入会话里其他参考 JSON；
普通手动 ZIP 导入不受创建会话类型限制，仍按包的实际结构识别。
只有专用创建会话的 ZIP 才加入产品文件索引，普通会话不扩展文件格式。
导入仍需检查、审查脚本和显式发布。静态安全检查不是“恶意代码已证明安全”。

## 存储与安全

```text
<RESEARCH_DATA_HOME>/capabilities/
  catalog.json                  # 原子产品目录、草稿、版本记录、发布 pending 标记
  originals/<id>                # 原始上传字节，只读；不提取、不运行
  versions/<id>/<version>/      # 不可变已审核包（文件 0444，目录 0555）
  native-skills/<native_name>/  # 仅当前启用版本的 DSH 单层 discovery 投影
  retired/<opaque-id>/          # 原生目录切换保留的旧投影，不扫描
<RESEARCH_DATA_HOME>/sessions/<sid>/resources/capabilities/<id>/<version>/
```

导入压缩上限 10 MiB，展开总计 30 MiB，最多 128 ZIP 条目，单文件 10 MiB。
拒绝绝对路径、`..`、反斜线/盘符、点目录、大小写重复名、文件/目录前缀冲突（含空目录与包元数据名）、链接/特殊文件、加密 ZIP、
嵌套压缩、二进制可执行 magic、安装配置/钩子。ZIP 不使用 extractall，候选保存在索引与原始 blob，
恶意路径不会写出目标目录。允许 md/txt/csv/json/yaml/yml/html/css/j2 文档模板、
png/jpg/jpeg/webp/gif/svg/pdf 资料，及 `scripts/*.py` 研究脚本。
图片/PDF 必须与扩展名匹配并有容器证据：PNG 块边界/CRC、JPEG 帧/扫描标记、GIF 子块、
WebP RIFF/图像块、SVG 根元素、PDF 头/交叉引用位置/EOF；拒绝空 ZIP、32/64 位 Mach-O、XZ 等伪装资源。
此检查不解压图像、不渲染、不执行内容，也不保证所有像素/文档对象可解码或证明资源无恶意。
SVG 拒绝 DTD/实体及未知编码。合法格式不因此获得额外执行权限。
研究脚本检查语法、静态缺失 imports、显式依赖、安装行为与宿主进程入口；脚本哈希须加入
reviewed_scripts。即使脚本哈希已经审查、没有安装行为，只要导入 `subprocess`，或引用
`os`/`pty`/`asyncio` 中受检的进程启动入口，也以
`runtime_incompatible_script` 拒绝发布。静态检查不执行脚本。不存在自动依赖安装；
URL/extras/marker 依赖声明不支持，明确报错。
导入检查保留失败问题；用户完整编辑候选是显式处理，不悄悄修复并声称原包兼容。

发布、停用、启用、回滚、发送共用 ResearchService.lock；原生父任务、子 Agent、诊断异常、
断连、未知受理或未确认交付均阻止目录切换，草稿仍保留。
切换前持久化 pending；异常尝试恢复原映射，无法确认时拒绝后续发送/发布。
版本先写入 `versions/<id>/.staging-<version>-<opaque>`，完成后封存并提交正式版本名；
写入、重命名或封存失败会返回 503，保留草稿/旧版本及隐藏暂存证据，正常恢复后可直接重试。
暂存不参与原生发现；不会覆盖历史版本。若无法撤回未完成的正式目录，持久化 pending 并拒绝继续。
回滚/启用在目录变更前重新核对目标版本的 name/slug；已被其他能力或草稿占用时返回 409 name_conflict，
当前版本与原生投影均保持不变。
进程崩溃遗留 pending 或目录与索引不一致时，启动 prepare_native_root 拒绝宣称成功；
须由操作者停止专属实例后核对 catalog、versions 与 retired，恢复一致状态再启动。
不自动覆盖、删除版本或清除未知标记。仅支持一个 Web worker。
macOS 移动目录需更新 `..`：native 投影顶层目录为服务自有 0700，文件仍只读；
不可变 versions 树与会话资源仍只读，不增加脚本沙箱权限。

## 原生接线与工具真实性

DSH 固定提交 `48504f07f217f9fd45a4f6d8fca4b1ed35c2d4b0`。
核对 upstream `packages/skill/skill-filesystem/README.md` 和 FileSystemSkillProvider 源码：
发现仅一层 bundle，watch 触发 invalidate，每次 get 重读正文，无版本 pin 或 install RPC。
产品以不可变包 + 带版本的原生名称实现绑定；自建名称为 `rwb-<产品id>-vN`，内置保留原 ID。

研究 preset 使用 `includeDefaultRoots:false`、唯一 `customSkillDirs:<data>/capabilities/native-skills`、
`watch:true`、`watchFollowSymlinks:false`。不读取宿主默认项目/用户 skills。
启动器 prepare 已接入此目录；本任务没有重启 live 3081/8088，更没有触及旧 3080。
主控制器须确认所有实际任务结束后，通过原授权启动器更新专属实例；旧实例指向仓库 skills，
自建版本在旧实例会明确报 native_discovery_pending，不伪装已经调用。

冷恢复边界（固定源码核对，未做本批跨重启实测）：DSH 会话记录的是 preset ID，
不是完整 Skill root 配置快照。`agent-presets/src/session.ts` 解析该 ID；
`apiproxy/src/api-proxy.ts` 的 agentFor 依此重新 compose；
`agent-presets/src/index.ts` 的 ensureStanding 按当前 preset 文件构建 generation。
仍挂载的旧 Agent 保留原 generation，真正冷恢复则按该 ID 当前可解析的 preset 挂载。
因此同 ID 的授权启动文件更新后，不能断言旧会话必然继续扫描旧 root，也不能把尚未实测说成已经升级成功。
Web 先以 session.models 冷恢复再 skill.list 核对；缺 exact native_name 时409拒绝，不改写会话历史。
界面应提示等待已授权目录接线；仍缺失时新建/显式升级会话并复用资料，不自动重写旧 preset 记录。

tools.py 是已核实原生注册的离线投影，读取现有 guard 取交集，并附参数、来源、审批和条件。DataHub 元数据标记为 `automatic`；Runtime 启动时只注册至少有一个可调用来源的固定工具。能力中心“数据”页另从 DataHub 静态目录投影 15 项业务能力、22 个来源和绑定矩阵；其中“因子库研究”只通过 schema、受控单表和会话脚本工具工作，不能直连数据库或绕过 `enabledTools`。
真实原生注册测试覆盖 skill/subagent/report/send_message/interrupt_agent/list_agents/web_search
及本项目 research_run_script/datahub_get_fund_data；DataHub 的 Query schema 与五个 SOURCES 直接复用。
新版 DSH 已移除独立 `report` 工具；子 Agent 通过原生 continuable 结果链路回传，所有工具权限、模型、执行上限及审批策略均未改变。

## 验证映射

| 源码 | 测试 | 验证边界 |
| --- | --- | --- |
| capabilities/models/packages/catalog/seeds/methods、skills | test_capabilities.py、test_methods.py、test_capabilities_safety.py、test_capabilities_review.py、test_sell_side_report_skill.py、test_cpu_quant_skills_stage2.py、test_cpu_quant_skills_stage3.py、test_cpu_quant_skills_stage4.py | 30 Skill/4 Workflow/10 Method 离线种子、方法优先级与追踪、专用边界、证据/CPU 协议快照、CPU golden 与失败关闭、恶意ZIP、媒体容器、脚本/进程入口审查、研报校验与SVG、不可变版本/故障重试、回滚唯一性 |
| capabilities/routes、main/service/store | test_capabilities_admission.py、既有 research_web 回归 | 原生名称核对、格式优先、幂等、跨会话、并发、创建产物 |
| tools、launch_runtime、research.cordis.yml、runtime/research-tools.mjs | test_capabilities_native.py、research_web_method_tool.test.mjs | 固定源码真实 provider list/get/watch 与实际注册；方法记录仅写有界身份；不调用模型 |

实际命令、RED/GREEN 和剩余验收见 [后端任务报告](../.ai/reports/2026-09-03-capabilities-backend.md)。
本批不涉及桌面/Windows/发布；不以本地协议测试代替主控制器后续真实界面与模型调用验收。

Windows 原生回环验证会从冷目录装载全部中文内置 Skill。能力种子、工具白名单和能力索引均显式按 UTF-8 读取或原子写入，避免系统默认代码页改变能力内容或阻止服务启动；该验证不代表 Wind/iFinD 厂商登录已经完成。

## 2026-09-23 稳定性变更回执

本轮一次 `session.list` 加父作用域 `subagent.list` 的有界目录读取，以及每个前端目录独立的 pending
count、generation、逐资源 settled 与 latest-request-wins，不改变能力种子、不可变版本、原生投影、
Tool/Workflow/Method 契约、DataHub 动态选源、MCP 授权或 Automation 锁定关系。能力目录 pending
不会投影为全局 connecting/offline；这两个可见状态仅来自 runtime pending/settled failure。能力目录
内容与执行权限均未扩大，能力架构图和信息层级保持不变。

## 设置闭环阶段3：当前能力范围

声明范围在现有metadata中表达并随不可变版本保存；UI分别显示声明范围可用/有限可用/不可用/尚未验证，未知专业语义不做品牌推断。当前模型工具证据仅绑定48504f07与deepseek-official/deepseek-flash的实际原生调用；其他选择保留未验证，文本生成不被称为工具成功。具体查询与版本bindings共享门，省略章节的依赖不可作为可选查询放行。


## 单一兼容模型连接

新增兼容连接仅认证传输的文本/流式合同；工具功能在真实受控验收前为unverified，不能启动依赖工具的Skill/Workflow。Automation仍经相同create/send执行，继承连接版本、活动保护与当前授权；不按模型名字提升能力。

Hot FinGPT的冻结研究不加载全量Skill目录及外部数据工具，沿既有模型/脚本准入核对本会话原件；Claw和普通研究仍保留其能力组合。该轻量preset不改变任何权限或预算。

## FinGPT 研究融合 · 2026-10-13

报告可声明 pdf 作为默认交付格式；是否成功仍由原交付沙箱重开、正文与哈希验证决定。FinGPT 深入研究默认 HTML/Word/PDF，显式需求优先；会话创建时锁定资料范围，在原生工具与脚本读取边界收紧，不因能力安装或计划勾选放宽。Automation 复用既有创建/提交链，工具来源范围取会话锁定值。

## 历史子会话模式兼容 · 2026-10-13

历史子会话模式unknown只影响读取其历史，不表示能力包或模型工具已验证。能力执行与控制路径保留原严格校验。
# 报告数据参数与原能力边界

report_plan 只在原 research_run_script 中替代代码输入，沿同一准入和冻结上下文执行；不增加 Automation、模型循环或补查预算。独立报告组装无评分权，所有分析和真实缺口继续交原 Host 核验。


命名模型连接不改变Skill/Method/Workflow的版本或工具权限。显式声明provider/model的research_task日程另锁profile身份并在创建锁内核验；其他能力自动化继续原有默认模型语义，不补造历史选模审批，未验证的兼容工具能力仍拒绝深入研究。

## 2026-10-23：长期研究档案与机会预警

六类档案研究方法只补充现有能力中心的输入、输出和限制，继续使用原已发布版本与原 DSH 工具；档案交接句柄需由实际 Prompt 绑定后才能读取，方法介绍不授予来源／MCP 权限。个人凭据和固定评估操作复用受管插件审批／status；小创候选缺已核验 Registry 身份，导入不等于安装或可配置，54 子弹只为另行确认前的估算。能力发布／发现拓扑与原报告质量门保持，详见[档案方法](research-web-dossiers-ui.md)、[扫描边界](research-web-dossier-scans.md)及[候选合同](research-web-seek-alpha.md)。

今日发现原始资讯沿原 Automation research_task 跟踪，批准范围绑定原始资讯及精确核对的事件归档。已登记但核对失效的任务在调度入口拒绝，不回退通用模型执行；默认禁用、独立启用及原质量门保持。详见[发现合同](research-web-discovery.md)。


## 专业协作接入边界（2026-10-28）

service.send新增显式specialist分支，模型调度仍由DSH执行；Automation保留原独立准入和日程，不自动开启协作或追加模型调用。

四个协作工具在原目录投影，不直接可选；角色冻结现有Skill版本及资源摘要，原能力发布、数据授权和原生审批保持。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

仅服务模式的研究能力可由外部宿主消费。RWB 账号内原生能力创建、启用及运行请求在该模式拒绝。

AlphaDesk 收到 Host 固定且已验证的能力资源。原目录批准、资料条件和账号权限继续决定可调用工具。

## 九个研究包与自有原件方法

研究包复用原 Host、DataHub、DSH 和质量核验链；能力中心继续使用技能／连接器／插件三分类，包详情按现有入口投影，不重开旧分类。确定性计算与来源缺口见[研究包](research-web-research-packs.md)，三个原件方法见[自有方法](research-web-owned-methods.md)，选材与冻结见[来源选择](research-web-source-selection.md)。

2026-11-26 列表键盘导航去重：`list-keynav.mjs` 统一了「Home/End 跳到两端、方向键步进并回卷」规则，能力类型 tab 与 MCP 子视图 tab 已迁移。各自原有的边缘语义（未知值钉在 0 的行为）保持不变，方向键、Home、End 的落点与原实现逐项等价。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：`capabilities/tools.py` 补齐 `derivatives_data` 与 `industry_alt_data` 数据域属性；新增 `llm_wiki`、`model_updater`、`research_skills`（4 个垂直投研技能）、`framework_evolution`（13 套清洗版投资框架）与 `quant_audit`（R1–R10 合规审计与单次 OOS 门禁）。**
> **2026-12-07（连接器 9 域 63 工具与插件收归设置）：`capabilities/tools.py` 在工具摘要透出 `domain`、`capability` 与 `business_fields`，连接器页按真实 9 域 63 工具展示并配定高毛玻璃「添加 MCP」弹窗；插件管理收归「设置 → 插件与沙箱」（`#/settings/plugins`），原 `#/skills?kind=plugin` 路由继续兼容。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->
<!-- sync-note 2026-12-13-track-c-p1: `app/research_web/llm_wiki/` 升级为 V2 防雪崩知识图谱内核（2 层浅目录、稳定 `node_id` + YAML 零断链重分类、双区 Era 链与 `Regime_Shift` 自动 Snapshot、1-Hop 单跳写入、周度单向 DAG 汇总与 `wiki_index.sqlite` 双轨检索，保留全部 V1 接口兼容）；`app/research_web/research_skills/` 扩展 `kb_classify.py`（31 申万一级行业与 1-Hop 叶子页路由）并新增零云端本地 `mineru_pdf_intake.py` 与跨平台 `meeting_minutes_intake.py` 接入 `00-intake/`，既有能力审批、原生投影与插件沙箱边界保持不变。 -->

> **2026-12-25 V3-M1 去内置化**：能力目录移除内置 DSH 提交号绑定，保留全量 DataHub 工具与外置 Harness 能力契约。

> **2026-12-31 Swarm Wave 4**：将 `capabilities/catalog.py` 拆分为 `capabilities/catalog_parts/` 子模块（保留原 `CapabilityCatalog` 公开门面与夹具克隆契约），不改变能力审批、原生投影或插件沙箱安全边界。

> **2026-12-31 Swarm Wave 5**：将 `capabilities/seeds.py` 拆分为 `capabilities/seed_parts/` 子模块（主入口降至 388L，保持既有 179 项内置能力种子定义与审批/沙箱边界不变）。
