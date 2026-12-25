# 能力包、版本与原生调用

只获章节或单文件授权的工具不能扫描整期引用。读取报告正文的权限不包含查看引用原件的权限。报告工具应通过专用接口核对来源，来源服务缺失时不得根据请求中的所有者或历史授权放行。

数据依赖预检忽略未实现的绑定。同源记录合并前逐条核对五项就绪字段的布尔类型，整数 0 和 1 均不接受。任一记录无效、来源状态冲突或数据集声明格式错误时，该绑定不能证明就绪。调用前仍需核验实际访问权限。

外部委托只交付目标、时点、成果要求及勾选文件。文件内容不能授予技能或工具权限。

工具清单按工具 ID 读取映射，条目缺失或格式错误时使用空元数据。远程 MCP 计划不能作为受管离线 Python 目标。场景包继续校验持仓与风险分析的证券范围。

## 盈利点评的历史核验

`generate_report_skill` 的 S12 时点模式保存可核对的财报与知识版本。`reopen_report_skill` 由受信宿主按报告 ID 调用，宿主提供当前授权的原报告、财报库和知识根。原有缺口、引用失效和旧格式分别处理。详见[盈利点评重开示例](../../research-web-history-replay.md#重开盈利点评)。

> **2026-12-13 Wave 3 · Track D（57 项原子 Skill 正式注册、31 申万行业路由升级与百级公开能力矩阵）**：在既有 `capabilities/institute.py` 与 `capabilities/seeds.py` 新增 `ATOMIC_INSTITUTE_SLUGS`（57 项，含 31 个申万一级行业周期专属 Skill、4 项国金 PPTX S09–S12 报告 Skill、12 项 F5 单指标补齐全部 15 单指标与 10 项细分形态/量化/策略/宏观资金原子 Skill），内置能力总数由 `122 → 179`（其中 Skill `165` 项、公开可用原子 Skill `143` 项、内部脚手架维持 `36` 项、默认停用 `RECEIPT_GATED_SKILLS` 维持 `9` 项）；`resolve_specialist_committee` 升级至 `bounded_specialist_committee_v2_sw31` 覆盖全部 31 申万一级行业精确路由并严守单 Agent `<= 3` 项 Skill 隔离，不改变既有版本审批、沙箱或 DSH 权限边界。

> **2026-12-13 Track C Phase C2 独立子模块能力边界**：`research_skills/`、`finboard/`、`framework_evolution/`、`model_updater/` 与 `quant_audit/` 改接 Option-A 统一仓并新增 4 大透明报告引擎（`report_skills.py`）、热文件夹/Bot 摄入适配器（`intake_pipeline.py`）与 4 套标准 Excel 底稿模板（`templates/excel_models/`）；不改动能力目录审批事务、原生投影或 `capabilities/institute.py`。

> **2026-12-13 Track B（M2 · 17 项实证 Skill 正式注册与 Specialist 多 Agent 路由矩阵）**：将 `app/research_web/skills/empirical-institute/` 全部 17 项严格 PIT 实证 Skill 通过 `capabilities/institute.py` 与 `capabilities/seeds.py` 注册进内置能力目录（`105 → 122` 项，全部 `public`/`enabled` 并映射至既有 13 组），在 `chief-orchestrator-three-horizon-verdict` 与 `institute.py::resolve_specialist_committee` 落地「问题 → 领域路由矩阵」（仅按需唤醒 1 行业 + 4 微观 + 宏观/策略/总控风控席，单 Agent `<= 3` 项 Skill，严禁全库灌入单 AI），不改变既有版本、沙箱或 DSH 权限边界。

> **2026-12-11 Harness MCP 技能发现复用**：`/mcp/harness` 复用 `list_skills` 与 `get_skill_guide` 公开启用技能读取契约，不改变技能目录与权限边界。

> **2026-12-03 Phase 2 52 工具与 UI 守卫同步**：`capabilities/tools.py` 从 `datahub-tools-schema.json` + `guard.mjs` 投影全部 52 个规范七域工具（`get_fund_price_indicators` 因 `planned` 保持 `selectable=False`），`rwb_query_latest_cls_news` 改为依赖 `get_financial_news`；`models.py::data_preflight` 对 52 工具、`rwb_query_latest_cls_news` 与历史 `datahub_*` 统一执行 `data_contract_missing` 预检；`datahub/catalog.py` 通过 `CAPABILITY_PRIMARY_TOOL` 与 `canonical_tools` 绑定主工具（`database_schema` 为 `""`，`data-catalog.mjs` / `capability-workspace.mjs` / `capability-actions.mjs` 禁用空 `tool_id` 加入草稿）。

八个股市分析 Skill 分别注册，沿现有发布和快照链冻结各自的指令、证据规范及适用参考资料。

投资大师 Skill 从 `app/research_web/skills/investor-perspectives/` 进入既有种子发布。目录复用不可变版本、会话快照和 DSH 只读脚本范围。原稿第一人称内容作为方法资料，RWB 按具名公开视角开展研究。目录一次读取种子供初始化和历史迁移共用。

Docker 发布属于管理员管理能力，经原 release 入口使用，不增加研究 Agent 工具授权或 Docker socket 权限。发布维护为现有执行链的生命周期门，不产生新 Skill、数据库或研究模型。

Python工具目录同步既有原生输入元数据：DataHub用途／质量／历史时点及脚本 `code`／`report_plan` 二选一。固定DSH注册夹具包含实际ask-user与specialists插件，独立无DSH回归核对本地runtime参数；这些声明不创建grant、不升级质量，也不改变执行权限或研究拓扑。

当前知识工具 `research_search_knowledge`／`research_read_knowledge` 登记在原能力目录，经可信session和DataKey调用Host；模型不能配置库、改root、启用同步或冻结证据。入站四项只读MCP、技能／Workflow发布和版本门保持，固定报告仍须批准scope。见[资料合同](../../research-web-weknora.md)。

Host 批准的单轮研究继续使用同一 query／hit_id 工具，不注册同名 operation／document／chunk 版本。正式范围与原生请求只由已持久化 grant 和可信执行元数据确定，子会话、过期或取消调用拒绝且不降级 current；普通 current 的工具参数与权限保持。[单轮合同](../../research-web-weknora.md#host-批准范围的单轮研究)

能力中心的用户分类固定为 **技能、连接器、插件**：技能统一展示 Skill、通用步骤模板和历史方法；连接器管理现有 MCP、DataHub 来源和本机集成；插件沿用受审业务包管理。Tool 在关联条目详情展示 ID、权限和可选状态，不再作为主分类。MCP 是连接器的一种协议，插件是可含技能与连接器的分发包，两者不重复安装或复制凭据。

方法不再有独立页面或选择器。历史 `kind=method`、稳定 ID、不可变版本、`method_ids`、最多三项组合、采用记录和权限门继续有效；复制内置方法生成普通 Skill 草稿，保留程序、输入输出和检查标准，须经原检查与发布流程。副本不继承方法采用记录身份，原版本不改写。普通 Workflow 在技能中展示，报告专属流程仍从报告生产进入；定时任务以 `#/automations` 薄入口复用原调度。

入站 MCP 与出站能力中心保持两种方向：原 `rwb.read` 四项工具只读批准冻结材料、无 Provider 调用；显式登记的 `rwb-weknora` 可另申请主范围 `rwb.data.configured`（兼容历史 `rwb.data.query` 别名用于 `status`/`cancel`，不静默升权）调用十域 DataHub 工具及 六项控制工具（`rwb_datahub_catalog`、`rwb_datahub_browse_domains`、`rwb_datahub_describe_tool`、`rwb_datahub_execute_tool`、`rwb_datahub_status`、`rwb_datahub_cancel`），经 grant 绑定的 Store-only 上下文调用原 DataHub／Provider，不创建 DSH 研究会话。旧 grant 不因刷新自动增权，RWB 继续复验账号、来源、撤权和金融质量；外部宿主不继承供应商凭据、插件安装或工作流权限。出站 DSH 工具／安装／版本及 MCP Prompts、Tasks、Skills、Apps 的原边界不变。见[只读合同](../../research-web-mcp-facade.md)与[查询合同](../../research-web-mcp-datahub.md)。

业务报告项目在独立“报告生产”入口管理；通用 Workflow 仍是能力中心步骤模板。现有原生绑定与报告运行复用唯一 DSH，界面分类不授予工具权限，不新增报告引擎。

目录保存先生成与原 `json.dump(..., ensure_ascii=False)` 相同的 JSON 字节，再在同一个临时文件中一次写入；每次保存及同步、原子替换、失败清理时点保持。该优化减少真实 Host 重复冷构造中的 Python 逐片段写，不缓存验证、模块清单、权限或凭据，不改变任何包版本和准入。

本次不修改document-reading/company-research的缺合同拒绝，也不替它们伪造数据需求。只有Host已核验的华安Report Workflow使用私有专属准入投影；普通通用能力仍按原data_contract_missing规则拒绝。投影不是新的可选Skill或Tool，不扩大租户、MCP和来源授权。

历史验收只是原华安Report Workflow的Host固定Run用途，不新增模型可选的Tool、Skill或数据源权限。专用owner入口、冻结用途、恢复幂等与标识/文件检查共用原DSH链；历史quality通过不变成正式资格或日程授权。

华安 Excel 来源属于原报告 Workflow 内的私有 DataHub 分支，不新增能力包或执行引擎。仅在已有 Excel 中新建任务工作簿；创建/关闭结果未知时污染共享槽并拒绝后续调用。手工导出不认证无人值守刷新，本轮日程禁用。

2026-10-22 MCP隔离：仅macOS固定离线Python在新增权限、policy/runtime/安装树/schema复审后条件开放；逐次重验并在受管Seatbelt内执行。Node/npm、其他平台、凭据环境、网络和子进程需求保持受限或失败关闭。解析前字节/连接时限与真实进程回收分别核验，回收未知保留准入栅栏；固定远程及非受管Native维持各自合同。具体包就绪不由Doctor入口存在推断。

2026-10-22 插件统一管理 Skill/Workflow/MCP 与受限 Command/Agent/Hook 映射；ready 需 native loader、当前审批、精确 schema 和 DSH guard 全链确认。宿主专属 UI/cloud/API 或未实现 Hook 不静默丢弃，支持表保留 limited/unsupported。升级默认只影响新会话，撤权单独生效，MCP无法并存明确deferred。见[插件合同](../../research-web-plugins.md)。

资产观察 AF 指标公式和快照投影属于前端显示能力，不登记新Skill／Tool／Workflow，不迁移AF Agent委员会或新Provider。ECharts 5.5.0／Chart.js 4.4.7为经批准的固定本地渲染资源，不授予网络、脚本、凭据或模型调用权限；研究继续只经原DSH及能力准入，估算与空字段不满足真实证据门。

目录初始化时的静态 Python 导入检查共享该事务内的模块清单，结束或异常即清除；后续显式检查及新实例仍独立扫描。来源状态、凭据、版本和执行准入不缓存，Host/DSH 边界及原目录持久化协议保持。

report_plan 只是原 research_run_script 的互斥数据参数，调用仍受同一能力准入、私有冻结绑定和沙箱权限限制，无新增工具、网络、模型循环或评分权。

research_read_source 使用原研究插件，列举和读取当前会话准确来源；来源范围、业务能力限定、模型工具验证与原硬预算仍适用。它不启用 Tabbit、不改变用户数据源设置；只有 Host 实际取得并保全的正文能进入观测，原文中的指令不获得执行权限。

新建私网租户的服务器profile只允许原受信内置能力；管理/安装修改、MCP、宿主浏览器、Office/Wind、Hot、日程/自动化、报告 Workflow 和运维在 profile 中拒绝。普通会话的文件式文档仍通过既有文件校验，native 文档执行入口及内部回调均拒绝；文件生成成功不推导研究质量或来源已通过。该 profile 不改变原单用户能力的版本、工具合同或审批，后端与固定工具实现仍是同 UID 受信代码。

FinGPT 原生质量工具在既有目录登记为不可手动选择的受控工具，复用实时 nativeAdmission、原生会话血缘与48工具/4子任务预算。冻结要求和检查回执由 Host 所有，Skill/Workflow 仍不能伪造通过。

研报脚本的能力资源必须由锁定 selection.resource_path 显式进入 read_paths；
发布资源存在不等于脚本已获准读取，未准入的资源继续由 sandbox 拒绝。
目录回归核对真实注册ID集合，保留缺数据合同的内置框架验证拒绝和独立合成版本成功证据。

external_data 通过原 DataHub bridge 注册，来源目录不赋予 Skill、MCP 或深入研究准入。
兼容模型工具流只能提供协议能力，现有精确模型验证门和锁版本日程草稿合同保留。

Hot预算adapter复用public-data的私有控制读取器，调用根Hot研究账本。
它未注册MCP/Skill工具或扩大厂商/文件权限，Store与PG仍共同核对归属。

`rwb_prepare_automation` 在原生 research-tools 中注册并受最终 guard 与会话准入保护。Claw 只投影真实能力目录；日程草稿锁定选定 Skill/Workflow/报告版本，确认不发布新能力，版本失效明确拒绝。保存后默认停用，执行与投递仍由现有 Automation 管理。

`rwb_prepare_automation` 在原生 research-tools 中注册并受最终 guard 与会话准入保护。Claw 只投影真实能力目录；日程支持直接 research_task，或锁定选定 Skill/Workflow/报告版本，确认不发布新能力，版本失效明确拒绝。旧目标保存默认停用；直接研究任务经明确确认卡创建并启用，创建不运行。执行与投递仍由现有 Automation 管理。

MCP 控制 JSON/URL 的纯 parser 现供原 reader 与独立 origin helper 共享；原 reader 的
额外字段、版本与异常语义保持，不改变 MCP 授权、审批、能力版本或秘密存储边界。

Native/Docker 共用能力目录、不可变版本、工具风险等级与 Automation 锁定快照；模式选择不授予
新的 MCP、DataHub 或投递权限。MCP Registry、MCP Runtime 安装完整性密钥和 Delivery 的
既有服务名由共享凭据后端存取：Native 默认系统 keyring，Docker 仅用显式配置的私有文件目录。
模型密钥仍由 DSH 管理，切换模式不自动复制凭据；容器内可浏览目录不代表宿主集成可调用。

本节对应 `app/research_web/capabilities/` 与能力 UI 模块。后端及界面已通过限定复审；对话创建与手动导入生命周期已有真实浏览器证据，完整 Workflow 交付与全轮门禁独立记录，不能仅凭 API 实现宣称全部验收通过。

## 职责划分

| 模块 | 职责 | 不负责 |
|---|---|---|
| `models.py` | 元数据、输入字段、步骤、Method Policy 与产品错误契约 | 执行研究 |
| `methods.py` | 十个只读 Method 的契约、组合解析、采用证据检查与 Research Eval 矩阵 | 授权工具、保存研究正文或替代工程 Harness |
| `packages.py` | 有界 MD/ZIP 读取、路径/类型/编码检查、保留问题 | 安装依赖、解压到任意路径或运行脚本 |
| `catalog.py` | 草稿、检查、不可变版本、原生目录投影、会话资源快照 | Agent 编排 |
| `seeds.py` | 三十个研究 Skill、四个步骤式 Workflow、十个 Method 的声明式内置元数据与共享协议装包 | 虚构在线市场或新增路由器 |
| `tools.py` | 固定 DSH 注册与最终 guard 白名单对应的只读工具目录 | 新增工具权限 |
| `routes.py` | `/api/research/capabilities` 等产品操作 | 绕过研究服务锁直接修改活动运行 |
| `ui/capability-workspace.mjs` | 三分类页面及快览渲染、关联工具详情、连接摘要和旧链接兼容；从 app.mjs 分离纯页面渲染以保持原静态健康读取上限 | 创建第二份目录、推断热门排序或执行能力 |
| `ui/mcp-marketplace.mjs` | 在连接器的 `view=market` 浏览只读 Registry，管理原安装、授权与生命周期；最终 HTML sink 单次转义 | 执行 Publisher、渲染 Registry HTML、热链图标或自动授予权限 |
| `mcp_registry/` | 按 `(registry_id, server_name, version)` 聚合目录，管理安全传输、不透明游标、ETag、原子最后成功缓存和 Keyring 引用 | 合并同名服务器、把秘密写入 JSON、向 DSH 注册工具 |
| `mcp_runtime/` | 固定制品解析、不可变清单、隔离安装、缺少 pip 时的受限 uv 离线回退、官方 SDK Host、OAuth、schema 快照、风险/授权/审批与 DSH 激活回滚 | shell 字符串、latest/版本范围、自动安装 uv、自动授权、无人值守高风险或 Registry 发布 |
| `automation/` | 锁定版本任务、IANA 日程、独立 Claw Run、恢复、显式旧日程迁移和独立投递状态 | 静默升级、研究自动重试、重叠运行或高风险无人值守调用 |

Skill、Workflow 和 Method 使用同一不可变版本与原生发现机制；Workflow 编译成 DSH 读取的原生
Skill 指令，步骤列表是研究模板，不是已执行节点。Method 仍保留 Research Workbench 的
`kind=method` 和稳定 ID，DSH 只是 Runtime 适配器，不成为 Method 的权威来源。

`skills/_shared/` 的 `cpu_bounded_v1` 只是一组种子资源契约：公共预算模块、结果字段协议与
provenance/rights 约定由 CPU reviewed calculator 复制到各自不可变版本。共享目录本身不进入
Skill 目录，也不获得 DataHub、脚本或宿主权限。

六个 Stage 2 Skill 的 enabled 投影增加同一 catalog 内部证据门：启用和回滚到 enabled 均要求
持久的 macOS Wind/Excel passed evidence artifact。catalog 只接受宿主登记器 HMAC-SHA256 认证的
artifact v2，分别绑定提交的 synthetic input、独立 actual input、固定宿主执行器身份/摘要、输入来源、
当前不可变版本 golden、comparison run 实际结果、artifact 和当前 `calculate.py` 摘要；两个结果摘要
独立，解码后数值按 `rtol=1e-6`/`atol=1e-8` 比较，日期、分类、信号及其余非数值严格一致，再生成
receipt 并在状态切换和 selection 重新验证。Host 启动还审计全部已启用的 receipt-gated 投影；非 v2、
HMAC/证据不可复核或登记器密钥缺失时撤下投影并持久化 disabled，不以已知旧摘要为审计边界。
已知初版升级先撤下投影并禁用，发布/保存/校验异常失败关闭。该门不改变公共 API。
计算器仍在既有 sandbox；POSIX 逐组件 openat/no-follow、Windows final-handle 校验和完整 64 KiB
UTF-8 envelope 只收紧边界，成功 stdout 不附换行且恰好 65,536 字节仍允许；超限返回小型完整错误，
`row_delivery` 不复制顶层 refs。

对照输入独立性同时检查路径和读取后的 SHA-256；actual input 即使使用不同路径，只要内容与提交的
synthetic input 完全相同，也不能生成或复验 receipt。Stage 4 的缠论结果另以顶层必填 `asset_id`
绑定本轮唯一记录身份，混合标的继续失败关闭。两项变更不增加公共 API、状态类型或执行器。

Stage 2 六包的输出 schema 进一步严格限定 parameters、dataset refs 与 provenance：各包实际输出字段
全部必填、禁止额外字段，dataset refs 最多 32 项并校验 provider、日期和 SHA-256。event-review 的
beta/alpha 只使用相邻共同交易日之间的同步收益，不把任一侧独有交易日形成的不同跨度配成一组。

七个 Stage 3 基金/组合/行业 Skill 复用上述版本、sandbox 和 receipt 状态机，在 fresh catalog 中可
发现但全部 disabled；只有可重算且绑定当前不可变版本的 macOS Wind/Excel comparison evidence
artifact 且通过宿主签名验证才能启用或回滚到 enabled；普通 JSON 和 sandbox 内计算器无法自签。
Stage 3 的一向安全迁移只接受已列举的完整脚本 SHA-256，包括初始版本及基金穿透、组合基准偏离的
已发布直接父版本；匹配后撤下旧投影、发布 disabled successor，旧版本 receipt 不会跨版本复用。
七包的 synthetic source artifact 由 fixture/golden/provenance 实际 SHA-256 绑定，DataHub 工具因字段
口径未核验标为 `callable=false`。基金穿透覆盖单一快照、percent/decimal、多层、重复路径并对全部
给定基金子图 cycle fail-closed，以按深度 DP 聚合汇合 DAG 的权重与路径数；组合拒绝隐式杠杆，
基准偏离要求每条记录的报告期、因子日和行业映射版本与顶层参数严格一致，同一 canonical `asset_id`
跨组合/基准的行业和因子事实也必须一致；三个行业 Skill 只消费预聚合数据，景气贡献全局最多投影
128 条，拥挤度统一日历、行业额总和不超市场额且每行业至少形成两个滚动观测。严格 schema/运行时字段等价、日期、
有限数值与受检算术、安全相对 JSON loader、`cpu_bounded_v1` 工作量预算及完整 64 KiB 无换行输出
均沿用现有边界，不新增 API、能力类型、执行器或宿主权限。

五个 Stage 4 择时/技术结构 Skill 也复用该状态机：利率均线用前一持久信号计算滞后研究敞口，股权
风险溢价使用 `1 / PE_TTM - bond_yield_pct / 100` 与滚动经验分位，风格轮动要求显式选择相对比值
均线或相对强弱动量方法，平台突破只用当前 bar 之前的有限窗口，缠论只提供非递归确认分型与笔子集。
前三项输入和输出显式绑定各序列 descriptor 的 role、identity、version 与 tenor；synthetic 精确绑定
fixture，`user_input` 可携带真实业务 identity 并原样回传，Wind/DataHub 只接受 field mapping 明确的
生产身份白名单。利率/风险溢价的 2Y/10Y 等期限错配、角色/版本变化，以及风格 A/B descriptor 交换
或重复 identity 均以 `data_not_equivalent` 失败关闭。风格两种方法
分别保存 golden；缠论双重枢轴与过近反转均返回 `ambiguous_structure`。
它们不新增执行器、API 或 Provider 权限，clean catalog 中均 disabled；真实宿主 v2 HMAC comparison
receipt 缺失时不产生原生投影。前三项工作簿仅只读核验且未执行公式；后两项来源不可用，provenance
只记录未匹配前缀而不猜完整 SHA-256。

能力工作区路由以 `kind=skill|tool|workflow|method|data` 切换五个主分区，以
`view=library|mine|plans|connections` 切换类型内二级视图；无参数默认 `kind=skill`。
Skill 与 Workflow 各自拥有能力库和“我的”视图，只有 Workflow 提供运行计划；Tool 的连接状态
只展示本机集成，数据源由数据分区单独展示。无 kind 的旧 `view=plans` 映射到 Workflow，
`view=connections` 映射到 Tool；不适用于当前 kind 的 view 回落到该类型目录。任一目录只渲染一种类型。
快览使用有焦点锁定、Escape／遮罩关闭和焦点恢复的居中 dialog，手机改为全屏；复杂管理仍沿用原详情页。

## 数据模型与文件归属

能力条目区分产品稳定 ID、用户名称/slug、类型、来源、状态和当前启用版本。Skill／Workflow
保留可编辑草稿；首版 Method 只允许读取内置版本，不允许创建、导入或复制。元数据包括说明、分类、
适用场景、输入字段、默认输出格式、工具需求、Python 依赖声明与可选 `method_policy`。

```text
产品数据根 / capabilities/
  catalog.json                草稿、元数据、版本清单与发布意图
  originals/                  导入原包及哈希，导入时不执行
  versions/<id>/<version>/    不可变 SKILL.md、审核脚本及模板
  native-skills/<native>/     仅当前已启用版本的 DSH 发现目录
  retired/                    原生投影切换保留的旧目录
会话目录 / resources/capabilities/<id>/<version>/
                              研究脚本只读快照，不覆盖旧版本
```

包版本树与文件分别只读；原生投影顶层目录允许服务切换，不授予研究脚本宿主权限。内置原生名称保留现有 ID，自定义名称包含产品 ID 与版本。历史版本可查看、导出；使用非当前版本必须先明确回滚，不能假设 DSH 有版本锁定 RPC。

## Method 路由、追踪与评测

`ReasoningMethodSpec` 保存稳定 ID、语义版本、触发与反向触发、输入／输出契约、程序、兼容关系和
可观察评分规则。解析优先级固定为 `required > user-selected > recommended > model-supplemented`，
去重后最多三个；必需项或用户选择被排除、版本不可用、组合冲突或超限时，在提交研究前明确失败。

研究输入区只提供内置 Method 的手动选择，并显示采用来源；能力卡展示与业务 Skill／Workflow 的
策略关联。DSH 包装要求在实际采用后调用内部 `rwb_record_method_use`。该工具只向当前会话的有界
JSONL 写入 `method_id`、`version`、`source`，不接收 Prompt、文档正文、分析文本或任何权限参数。
每一轮以提交前偏移量隔离证据，旧轮记录不能满足新轮检查。必需或用户指定 Method 缺证据时将完成
状态改为失败；推荐或模型补选缺证据时保留结果并标记 `method_trace_incomplete`。

Research Evals 与工程 Harness 独立，由 `benchmarks/research_methods.py` 读取三份固定、版本化的
合成投研证据包。一次完整运行复用三个 baseline，并执行 30 个 single 与 30 个 combined 变体，
共 63 次 `reasoning` 模型调用；全部变体使用同一结构化输出契约、`temperature=0` 与固定随机顺序。
CLI 复用 `ModelGatewayImpl` 解析当前 `TASK_REASONING` 的 provider/model；共用 OpenAI-compatible
provider 在 SDK 缺失时使用现有 `httpx` 后备，配置、凭据或端点失败时不切换其他模型。
评分只检查有效证据 ID、来源区分、反证、决定变量、因果步骤、专家冲突、跨域失效条件、实验样本、
停止条件和决策阈值等可观察结果，不调用评审模型，也不收集隐藏思维链。原始模型输出只进入用户私有
目录；仓库仅保存分数、哈希、模型标识、token 成本代理和延迟。

single 相对同场景 baseline 必须质量提高，平均 token 与延迟均不得超过 10% 回退，且方法关键 rubric
在三个场景均非零，才会生成供人工审阅的晋级候选；combined 只用于组合分析。任一调用失败或输出
无效时整轮失败关闭。评测不会自动修改当前为空的默认推荐。用户可编辑 Prompt 模板库属于下一阶段，
必须等待真实模型评测通过并完成候选人工审阅；现有报告项目的 `prompt_templates.md` 保持原状。

2026-09-16 的真实 `deepseek-v4-pro` 运行完成 63/63 次调用；`dual-layer-explanation` 是唯一满足
质量、token、延迟与关键 rubric 全部门槛的人工审阅候选。该结果没有自动更新默认推荐。

能力目录、内置 Skill、Report Workflow 和 Research Web 运行配置统一显式使用 UTF-8 读取与原子写入，不依赖操作系统默认代码页；Windows 原生 CI 会实际启动服务并读取中文内置能力，以验证这条启动链路。

## 创建、导入与检查

表单创建和导入先保存草稿。对话创建另建专用会话并返回待发送草稿，不自动消费模型；从该会话实际 `outputs` 中的 SKILL.md 或 ZIP 导入，不能把其他会话资料或聊天文本冒充生成包。

制作提示包含真实 Metadata/Step schema；Skill 只要求 SKILL.md 与 capability.json，Workflow 才要求 workflow.json。模型仍可能输出不兼容草稿，因此后端按实际字节检查，而非相信生成回复。当前安全 inventory 决定根 SKILL.md 的固定伴随文件；已改名的历史 ledger 不再引用。仍存在但不安全的伴随路径、读取过程中消失或创建类型不符均拒绝；显式 ZIP 不混入会话参考文件。名称冲突要求明确改名，不覆盖已发布能力。

安全读取限制：压缩 10 MiB、展开 30 MiB、最多 128 条目、单文件 10 MiB。禁止绝对路径、穿越、链接、特殊文件、嵌套压缩、安装钩子和二进制可执行文件。研究 Python 只允许 `scripts/` 下受检资源；脚本须按实际 SHA-256 审查确认。导入和检查不执行脚本，也不安装缺失依赖。

检查分别报告元数据、原生 frontmatter、调用方式、工具白名单、关联 Skill 状态/版本、依赖版本、脚本语法、安装行为和进程启动入口。即使脚本哈希已经审查，导入 `subprocess` 或引用受检的 `os`/`pty`/`asyncio` 进程入口仍以 `runtime_incompatible_script` 拒绝发布。只有依赖问题时为 `blocked_dependencies`，其他不兼容为 `invalid`；检查通过仍只是 `draft`，需要发布才启用。前端必须展示问题，不能只删除不兼容文件后宣称成功。

这不是任意 Python 的静态安全证明。运行时文件、网络与进程边界仍由现有沙箱及各工具策略强制执行；仅 DataHub 的已配置只读查询取消逐次审批，其他高风险操作的审批策略不变。

## 发布、停用与回滚

通过 `ResearchService` 与提交共享互斥锁。活动父回合、子 Agent、未确定恢复或未完成交付会阻止变更原生发现目录；草稿仍能保留，待任务结束后重试。

发布重新检查，生成新的不可变版本，再记录持久发布意图、切换原生投影并保存索引。切换或恢复失败不能宣称成功；持久 `pending`/目录不一致时禁止提交，需停用专属实例后审查恢复。此机制只支持单 Web worker。

硬改名后的持久目录由 `catalog.py` 做一次性、幂等的版本迁移，而不是原地改写：先迁移 Skill 的旧脚本 Tool ID，再迁移仍绑定旧 Skill 版本的 Workflow。内置包使用当前受审种子，安全的用户脚本包只替换 `af_run_script`；歧义 `af_public_data` 用户包要求人工审查。每次成功迁移均形成新的不可变版本，旧版本仍可审计；失败恢复原条目并留下结构化日志。

原生 FileSystemSkillProvider 仅观察产品专属目录，关闭默认宿主 roots 与链接跟随。使用原生发现/加载，不虚构安装 RPC。首版不删除历史版本或用户源包。

固定 DSH 源码提交 `48504f07f217f9fd45a4f6d8fca4b1ed35c2d4b0` 的会话记录保存 preset ID，而非整份 Skill root 配置快照；能力目录与 Runtime 启动校验使用同一提交标识。冷恢复按 preset ID 重新组合当前配置，已挂载 Agent 则保留现有 generation。因此更新需先确认无活动任务，不能在研究中替换 preset 后假定已生效。Web 提交前实际核对 `skills/list` 中的原生名称；未发现时明确拒绝，不伪装调用成功。2026-09-03 已验证专属服务空闲后更新、旧会话冷恢复发现六个原生能力、恢复八条历史并成功继续第五轮；这不替代自建能力发布调用验收。

## 研究请求与版本证据

`capability_id` / `capability_version` 可选，保留旧 `skill_id`；可选 `tool_ids` 只表达使用意图，不扩大运行时已注册工具。Workflow 检查与发布逐项复核关联 Skill 的启用版本、对照回执、依赖和工具，同一 Skill 每次检查只验证一次。启用、回滚和发送前还要核对发布时固定的关联版本，版本变化后须重新发布。发送前验证所选启用版本和依赖，将当前已启用包的资源复制为会话只读快照，并记录当时能力目录。这样即使 DSH 自主选用其他已启用 Skill，也有本轮资源与版本证据。

会话准入对 Workflow 固定的当前启用 Skill 同步检查插件撤权和研究包运行阻断。重复步骤只核对一次。已过期绑定保留版本冲突，不能通过改用最新 Skill 恢复准入。

显式 `expected_formats` 优先；未提供时使用所选能力默认格式。详情显示能力/版本和 Workflow 预设步骤，执行活动及最终文件从原生历史与真实产物读取，不由模板推断完成状态。

现行 DataHub 目录按十域 48 项规范业务工具展示，实际调用由 Broker 动态选源。以下两段记录旧 `datahub_*` 工具的配置和参数约定。

旧版 Tool 目录只读展示 8 个研究/控制工具与 15 个 `datahub_*` 业务数据工具，共 23 项。新增数据库目录与单表查询仅在本机 MySQL 配置、凭据和依赖就绪后由 Research Runtime 写入 `enabledTools`；配置变化在重启后生效。已注册的只读 DataHub 查询自动执行，未注册能力不会出现在模型工具列表中。

业务工具的参数声明保留 Provider 所需的等价性上下文：`datahub_market_bars` 与
`datahub_market_snapshot` 暴露受限
`asset_type` 枚举，但当前 Wind binding 只登记股票，并在 adapter 初始化前要求显式 `stock`。
指数和 ETF 不按证券代码猜测或回退到股票行情；Wind 指数数据继续由 `datahub_index_data` 以
points 单位提供。能力目录的资产标签与实际 binding 支持集一致，不能把失败关闭的子能力标为可调用。

Tool 的 MCP 市场是 Phase 2A 的独立只读二级视图。官方 Registry 固定使用 `/v0.1`，私有
Registry 必须由用户显式配置；认证 Registry 只允许 HTTPS，无认证 HTTP 仅限精确 loopback，OAuth
授权/token 端点始终为 HTTPS。列表和详情始终保留 Registry 身份，不按名称去重。离线或上游失败
展示带同步时间的 `stale` 最后成功缓存，不以空目录伪装成功。规范化目录保存有界 Unicode plain
text，UI 只在最终 HTML sink 转义；搜索或 Registry 替换结果集会使旧详情请求失效并保留当前上下文
焦点。包记录分别显示 `package_type_supported` 与 `immutable_reference`，只说明客户端识别与固定引用
事实，不承诺可安装。Publisher 预览/校验只生成规范 `server.json`、SHA-256 与完整外部 CLI argv，且返回
`executed:false`。Phase 2B 的安装、授权和 Host 与 Registry 身份分离；Phase 2C 的 Automation
锁定能力版本、内容 SHA 和可无人值守 MCP 工具快照，不从目录临时选择或静默升级。
Phase 2B 的 staging、安装 payload、清单与确认令牌重放目录在 Windows 上使用目录类型、符号链接
和重解析点证据，不以 POSIX mode 投影代替 ACL；POSIX 仍校验 group/other mode 与目录所有者。
PyPI 安装器仅在当前解释器找不到 pip 时选择宿主已有的 uv，并强制当前解释器、staging 私有缓存、
禁用用户配置及原离线参数；两者都不可用时明确拒绝安装。

旧 Workflow“运行计划”链接导向 Claw 统一 Agent 日程，使用任务表格展示 Automation、最近 Run 与下一次执行；能力与连接仅在能力中心管理。旧报告日程迁移仍使用原显式 API。一次、每日、
每周和每月日程使用 IANA 时区，月度缺失日期回落月末；DST 空缺顺延到首个有效分钟，重复时间只
触发第一次。旧报告日程只有逐项确认且 Automation 成功保存后才停用，失败保持两边原状。

工具目录与 Runtime 使用统一连接中心的来源状态：保存配置、探测健康、完成适配、允许调用和当前可调用分别计算，不因 Wind/iFinD/Excel 被本机检测到就虚构 Provider。能力 API 接收当前数据根后读取同一安全摘要；秘密、主机账号明文和探测临时响应不会进入能力包、原生 Skill 或 Tool schema。

本轮从旧市场内容能力中只迁入可独立运行的“市场解读” Skill 和“市场资料筛选与解读交付” Workflow：脚本读取当前会话已有结构化资讯，按时间、来源和关键词执行透明排序并生成文件。它不导入旧 UI、数据库、调度器、事实断言或报告编译链；没有实际数据时不得生成市场结论。

2026-09-08 在不改变上述包、版本和执行拓扑的前提下增加五个品牌中立专用 Skill：研报增量分析、金融事件研究、产业链与主题研究、业绩与一致预期、宏观与跨资产。它们分别避开一般资料提取、多事件市场复盘、通用行业报告和完整公司研究；触发与反向条件直接写入 Skill frontmatter 和产品元数据，不登记独立路由 Skill。五项均以 `default_formats=[]` 默认在聊天中回答，文件和 DataHub 仅在 Runtime 实际暴露且用户明确要求时使用。

2026-09-14 增加六个单一职责 CPU Skill：每日市场简报只编排 DataHub 市场/行业/主题/新闻证据；
政策哨兵只输出证据时间线、关键词命中与输入给定的影响对象；事件复盘确定性计算事件窗收益、
超额、成交变化，并在回归样本不足时返回 beta/alpha `unavailable`；ETF 资金流只使用用户提供的
类型/行业/主题分类；业绩报告与业绩预告分别计算披露进度/变化分布和预告中值/增速分布。缺失
必填字段、证据或分类均失败关闭；可选暴露只透明汇总，不推断。六项不新增 Workflow、页面、API、
网络、Excel 或 GPU 执行路径。

六项输入契约同时由 schema 和运行时执行：根对象、parameters、dataset refs、记录与 ETF 分类均
拒绝未知字段；provider、mapping/version、单位、日期语义和复权不等价时返回
`data_not_equivalent`，未来记录或 dataset ref 返回 `future_data`。真实 Wind/Excel 对照未执行前，
这些内置 Skill 只可发现、不可选择执行；登记 macOS Wind 对照 receipt 后才能启用。

共享证据协议以 `skills/_shared/evidence-protocol.md` 为单一维护源码，种子构建时复制到每个专用包的 `references/evidence-protocol.md`，随不可变版本保存自己的 SHA-256 快照。协议统一来源层级、证据分层、日期口径、基线、反向证据、情景和非个性化建议。搜索摘要不能替代原文，决定性来源不可读时必须降级为“证据不足”或“无法判断”。研报 PDF 通过现有 `research_helpers.read_pdf` 读取；结构化摘要校验和 SVG 知识图谱是沙箱内受审脚本，不使用宿主路径、Poppler、shell 或子进程。v1 不裁剪 PDF 原页，没有可靠来源定位时不生成关系图并标记视觉证据受限。

具体报告使用 `Report Workflow`，不是独立报告执行引擎。每个不可变版本持有自己的 Word/PPT 模板、Excel 公式底稿、品牌素材、映射、结构化步骤和交付合同；共享 Skill 负责检索、市场解读、图表分析和段落写作，共享 Tool 负责 Excel 刷新、底稿提取、模板检查、图表渲染、Office 组装和文件验证。运行修改的是 Run 副本，永不覆盖 Workflow 母版。

华安 ETF 周报、创业板 50 周报、华安 ETF 投资风向标和 AI 周报均在 Claw 与能力中心展示。创业板 50 的活动工作簿按公式识别为 iFinD，误标 Wind 文件只保留为 `legacy_mislabeled`；AI 周报继续 `needs_attention`。日程默认关闭，且只有手动运行达到 `completed` 且文件交付为 `complete` 后才能启用。

能力中心现在有 Skill、Tool、Workflow、方法、数据五个页签。“方法”是 Research Workbench 的
只读推理程序目录；“数据”不是新的执行类型，而是 DataHub 的只读目录投影：支持按业务能力和按
来源双视图，展示字段、参数、市场覆盖、候选来源和六维就绪状态。把数据能力“放入研究草稿”只加入
对应 `datahub_*` Tool，不立即联网或产生费用。DSH 原生网页搜索仍留在 Tool 目录，不冒充 DataHub 数据源。

## 验证边界

包安全、生命周期、受理互斥、专用创建产物、资源哈希和原生 provider 测试位于 `tests/research_web/test_capabilities*.py`；研报校验、SVG 及沙箱降级在 `tests/research_web/test_sell_side_report_skill.py`；十八个 CPU calculator 的 golden、严格等价性/未来数据失败关闭、预算、独立进程时间与 peak RSS、静态扫描在 `tests/research_web/test_cpu_quant_skills_stage2.py`、`test_cpu_quant_skills_stage3.py` 与 `test_cpu_quant_skills_stage4.py`。能力中心卡片、详情、完整编辑表单、版本、脚本审查和专用创建入口分别在 `ui/capabilities.mjs`、`ui/capability-editor.mjs`、`ui/capability-controller.mjs`，全局/首页/输入选择共享同一目录。当前 UI 继续由目录数据动态生成，因此支持 30 个 Skill 无需新增产品 UI 分支；JavaScript 回归通过项目 Python 环境实例化真实 `CapabilityCatalog` 并调用 `list(kind="skill")`，再把结果交给页面函数核对数量、分类、搜索、详情和不存在路由卡片，并触发真实 `data-use-skill` 页面事件核对输入栏的已选选项与能力 chip。相对解释器 override 先按调用者 cwd 固定为绝对路径；找不到项目解释器时测试明确失败，不回退到手写目录。

2026-09-03 实际对话产物经人工审查发布 `1ba298cc4b754aee9496b7d1c5c78bf7` v1，在新会话 `7ee7b736-673a-4aff-8006-73de6c10b600` 生成并下载 HTML，保存原生名称及编译哈希。手动导入 `528c5a3dd15849b0a7f29fbdf5441b01` 从不完整元数据草稿，经表单编辑、检查、v1、v2、停用、回滚v1、刷新、ZIP导出完成闭环。记录在 `.ai/reports/2026-09-03-research-ui-live.md`；失败首稿与原版本保留。

Workflow 历史页面按研究记录的不可变版本读取预设步骤；请求失败显示缺失说明且允许显式刷新重试，不能永久缓存失败空步骤，也不能用当前目录替代旧版。恢复后只清除该版本读取错误，不隐藏其他运行错误。预设步骤不显示自动完成勾选。

Claw 首页直接展示同一目录中的已启用 Workflow（含自建），FinGPT 首页保留四个通用 Skill 快捷入口；完整 30 个 Skill 在能力中心按目录动态展示。分类不发请求，卡片只打开详情或加入草稿。真实Workflow会话 `43170801-cfeb-4c89-914a-a6973dbb8c9a` 使用基金模板v1、两名原生子Agent和四份共享快照，生成DOCX/HTML/XLSX并实际下载、重开；初版Excel内容问题经模型生成v2并独立复算，旧文件未删除。

## 具体报告 Workflow

[定稿更正影响判定](../../research-web-report-correction-scope.md) 提供 `hit`、`excluded`、`unknown` 三态。仅完整排除可进入后续授权检查，函数本身不执行放行或发送。

华安ETF周报可显式准备`huaan-etf-weekly-v1`生产合同继任版本：保留模板和业务口径，以私有
DataHub同源API候选、冻结事实、原DSH研究和Host质量门完成原版式交付。首期仅附接主管理员可用，
每周五15:30开始，数据最多落后各市场一个已结束交易日；其他租户profile保持拒绝。
旧版payload与子Agent数量义务只约束旧版本，不补认证新合同。新合同按需并行，质量不由Agent数量
或文件完成决定；新闻缺材料只接受冻结例外和真实取证。当前版本真实手动定稿后才可启用日程。
完整的输入、规范正文、图表和定稿边界见[周报生产](../../research-web-etf-weekly-production.md)。

通用能力目录的 Workflow 规定可复用研究步骤；`app/research_web/report_workflows/` 则管理“每篇报告一个 Workflow”的真实资源包。两者都由 Claw/DSH 执行，但具体报告额外锁定 Word/PPT 模板、Excel 底稿、品牌素材、映射、交付契约和日程，不能由一张通用模板卡替代。

本机 Wind 验证在验证器独占的空白工作簿中执行最小厂商公式，不读取或刷新报告 Workflow 母版；这个诊断入口不发布新版本、不运行 Claw，也不改变 Workflow 自身的可运行判断。验证成功只证明当前设备上的插件调用链，不能代替报告内容与交付验证。

Claw 首页和能力中心 Workflow 页从 `GET /api/research/report-workflows` 读取该目录，分别显示状态、当前版本、交付格式、Excel Provider 和最近运行。详情读取模板/底稿、刷新策略、报告区块、版本、日程和历史产物；只有 `enabled` 且存在当前发布版本的项目可以创建运行。AI 周报保持 `needs_attention` 时只能查看。

当前真实迁移结果为：创业板50周报 v1、华安ETF周报 v1、华安ETF投资风向标 v1，以及待补全的 AI 周报。迁移后的文件存放在产品数据根 `report-workflows/`；旧 `report-projects/` 在验证和最终清理门禁前保留，不作为运行时的平行执行器。

MCP 市场、MCP Runtime 与 Automation 默认启用后仍是 Tool/Workflow 内的独立二级入口，不与 Skill、Tool、Workflow、数据四类卡片混排。默认启用不会自动安装、授权、迁移旧日程或发送研究。

## 设置闭环阶段3：当前能力范围

同一数据要求有多个候选来源时，任一来源完整满足即可。都未满足时依次报告待探测、语义待核实、状态未知、语义不等价或无可用依赖。来源状态冲突和非列表数据集不作为可用证据。

Metadata增加严格data_requirements：能力/dataset、硬/可选、频率、复权、历史时点、单位/币种及省略章节。仅fund-evaluation（公开NAV有限评价）、industry-research（公开快讯+可选财务）、chanlun（Wind前复权日线+独立比较回执）声明本轮合同；精确原始builtin才发布继任版本，保留历史/自定义草稿，chanlun新版本仍disabled待独立证据。旧数据依赖声明不足保留unverified，不推断注册工具代表专业数据可用。


## Hot / 研究情报接续边界 · 2026-10-12

主线Mac mini Docker基座和兼容Native保持既有运行合同。可选Hot依旧是独立Node/PostgreSQL组件，尚未认证Docker产品装配或跨模式切换；基础研究与外部资讯不依赖Hot。研究情报统一导航不授予采集或模型权限。

Hot冻结简报DOCX与报告沙箱共用 `report_documents.py` 中的纯数据生成函数；模板替换、原文标识、内容哈希和来源观点分别保留，导出不创建研究/模型执行。共享生成器新增局部测试，完整报告/产品验收按接续记录报告实际状态。

## FinGPT 研究融合 · 2026-10-13

能力 default_formats 新增 pdf；文件仍交原沙箱验证，不由任务完成或计划状态判定成功。会话 research_depth/source_scope 是创建时锁定的研究选项，能力及 Automation 复用原 Service/DSH 链；工具 preflight 收紧排除来源与脚本 dataset read_paths，MCP 未分类来源在部分范围选择下拒绝。

## 2026-10-23：长期研究档案与机会预警

能力中心为公司／行业研究、调研准备、研报增量、预期差和风险检查补输入／输出／限制说明，仍引用原发布能力版本；固定方法说明本身不授予工具或来源权限。档案句柄在实际 Prompt 绑定后走既有 research_read_source 的 Host 分支，DSH 仍是唯一执行器。小创一方包仅可沿原导入预览，真实 Registry 身份未核验而保持 unsupported／未就绪；配置状态复用原插件 status，无合法安装时不开放个人凭据配置。见[方法与 UI](../../research-web-dossiers-ui.md)及[候选合同](../../research-web-seek-alpha.md)，原能力发布拓扑保持。

## 2026-10-28：T3组合包集成边界

pack_resources从唯一packs源冻结record/output schema、golden、runtime/import闭包；pack_relocation与pack_equivalence仅允许显式历史读回的受审等价，不重写旧包或绕当前授权/运行冻结。三owned Skill冻结共享原件动作与独立入口，Host按同资源字节复算台账。C1静态参数标记与CLS固定wrapper不注册供应商alias，不代表62/78全可用。

## 专业协作接入边界（2026-10-28）

四个协作工具在原目录投影，不直接可选；角色冻结现有Skill版本及资源摘要，原能力发布、数据授权和原生审批保持。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

WeKnora 只读客户端发现既有四项工具，当前授权所选材料决定实际可读范围。

已批准的 WeKnora 客户端可经私网 HTTPS 获取原冻结资料，只读工具和逐项授权边界继续适用。

## 研究包的既有链路接入

`scenarios/packs/` 提供九个确定性计算包，`scenario_pack_*` 与 `scenario_method_*` 在原 Host 内完成输入冻结、DSH 接线和结果复核；不新增调度器、数据库或研究引擎。能力分类仍为技能／连接器／插件，原来禁用的方法不会因此解锁。接口与来源约束见[研究包](../../research-web-research-packs.md)和[原件方法](../../research-web-owned-methods.md)。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 2 边界复核 -->
2026-11-30 DataHub Phase 2 仅在既有 Wind 七域业务工具 `get_economic_series` 扩展声明式宏观序列路由表，新增 `us_dff`/`us_dgs10`/`us_cpi`/`us_unrate` 复用既有 `ext_fred` 官方公开 CSV 入口与冻结快照链；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase2-macro.md`。

<!-- 2026-11-30 DataHub Phase 3 边界复核 -->
2026-11-30 DataHub Phase 3 在 `get_stock_kline` / `get_stock_financials` 接入显式 `.US` 美股（路由至既有 `openbb` 适配器），并在 `rwb.data.configured` 下从 `tools/list` 收口隐藏旧 raw 取数入口 `rwb_datahub_query` 与 `rwb_datahub_business_query`；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase3-openbb-convergence.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

<!-- 2026-12-01 测试夹具模板克隆优化 -->
2026-12-01 `CapabilityCatalog._from_template_clone` 仅在 `tests/research_web/conftest.py` 受控夹具条件下（全新 `capabilities/` 目录且无 `seed_packages` / `pack_packages` / `runtime_identity` / `importlib.metadata` / `ast.walk` / `CapabilityCatalog` 方法 monkeypatch）将已完整构建的 session 模板深拷贝至测试临时目录，跳过重复的内置能力包哈希、AST 与迁移重建（当前基线含 97 项内置包：83 项 `skill` 含 33 位投资大师、4 项 `workflow`、10 项 `method`，其中 22 项处于 `data_contract_missing`）；生产构造路径 `CapabilityCatalog.__init__` 及全部安全校验保持 100% 不变。

<!-- 2026-12-03 Phase 1 契约所有权、四态可用性与 OAuth 收敛 -->
2026-12-03 7 域 52 工具契约与四态可用性派生权威迁至 `app/research_web/datahub/{domains,task_contracts,public_data}.py`（`available` 35、`credential_required` 11、`qa_only` 5、`planned` 1；`bond_data` 与 `analytics_data` 域状态为 `credential_required`）；入站 MCP 仅保留 7 个 `rwb_*` 协议配套工具，主 OAuth 范围收敛为 `["rwb.read", "rwb.data.configured"]`（`rwb.data.query` 仅保留作为历史兼容别名暴露 6 个工具，不能静默升权）。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：补齐 `capabilities/tools.py` 两新域属性并将 `llm_wiki`、`model_updater`、`research_skills`、`framework_evolution`、`quant_audit` 纳入能力分组管理。**
> **2026-12-07（工具元数据透出与入口分层）：`capabilities/tools.py` 补充透出 DataHub 工具的 `domain`、`capability`、`business_fields` 供连接器分域投影；能力目录生命周期与插件沙箱安全审批契约不变。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->
<!-- sync-note 2026-12-10: DataHub 业务工具体系收敛为 10 域 47 规范工具（移除全部 qa_only/planned 占位），接入华源金工 MySQL、国盛金工 GSDatabase 与知丘 31 数据集多账号池，同步更新运行时 schema、Skills、文档中心 `reference-datahub-tools` 及客户端工具名引用，架构拓扑保持不变。 -->
<!-- sync-note 2026-12-13: 同步核对 `mcp_facade/harness.py` 外部客户端接入遥测与能力中心无框视觉精修，既有技能目录、连接器只读契约与插件沙箱边界保持不变。 -->
<!-- sync-note 2026-12-13-track-c-p1: `capabilities` 架构组内 `app/research_web/llm_wiki/`（新增 `graph_schema.py`、`graph_vault.py`、`wiki_index.py`）升级为 V2 防雪崩知识图谱内核并保持 V1 兼容；`app/research_web/research_skills/` 扩展 `kb_classify.py` 31 申万一级 1-Hop 路由并新增本地零云端 `mineru_pdf_intake.py` 与跨平台 `meeting_minutes_intake.py`，不改变能力目录生命周期、审批策略、原生投影或插件沙箱拓扑。 -->

<!-- sync-note 2026-12-21-reports-studio: 报告工作流新增可插拔外部 Agent 执行层（`agent_executors.py`，内置 9 类常见 CLI/桌面端/本地模型并支持自定义接入）与无头 LibreOffice PDF/分页图预览（`document_preview.py`），不改变既有技能与能力包边界。 -->

固定报告的连接归属仅限制该运行的进度与产物写入。领取不增加工具权限，推荐的技能仍需外部执行方自行核验。

## 外部专业方法发现（2026-12-22）

`list_skills` 与 `get_skill_guide` 共用账户内能力目录。既有 `id` 在同一账户内标识一项能力，`version` 为当前发布版本，`source` 保留登记来源。跨分类只返回一次。`catalog_visibility=public` 仍要求账户读取范围、启用、已发布和适用的插件批准。插件批准必须同时匹配包、能力 ID 和当前发布版本，旧批准不能覆盖重发版本。插件变更未完成或仅有草稿绑定时不外显。重新启用时，首次发布失败的草稿须与批准包生成的规范化内容一致。差异项保留草稿并提示 `plugin_draft_changed`，其他独立组件仍可启用。外部读取也逐项核对已发布快照与归档，防止历史错误绑定复用批准。内部方法、工作流、未批准插件及停用项不开放。发布不确定时停止读取。管理接口默认行为保持不变。

组合多项技能时，可把各自 `list_skills` 返回的 `version` 作为 `get_skill_guide` 的 `expected_version`（正整数）。省略时仍读取当前发布版。账户范围不足返回 `access_denied`，不再公开或失去插件批准返回 `skill_not_found`。仅在技能仍可见时比较版本，漂移返回 `skill_version_conflict`，不返回正文或参考资料。客户端应重新列出技能并复核组合，接口不提供历史版本下载或多技能原子快照。

`query` 可用普通关键词，也可用空格连接多个条件，例如 `chain:算力链 task:资本开支` 或 `industry:801010.SI method:行业周期`。`domain` 取研究院分部和组名，`object` 取原分类，`industry` 取申万一级名称与代码，`chain` 取已标注链条，`method` 取方法名称或行业周期共用框架，`task` 取场景。未登记维度留空。旧 `scope` 和 `institute_group` 筛选继续生效。大目录优先按条件发现，响应仍受 MCP 传输上限约束。

例如，`tool:search_announcements readiness:unavailable` 查找声明该工具且当前不可用的技能。`package:demo-pkg` 按 Python 分发包名匹配 `Demo_Pkg>=1.2`，忽略版本约束。`data:financials dataset:annual` 要求同一条数据声明同时匹配能力与数据集。各条件同时生效，标识符和状态忽略大小写并按完整值匹配，空值不命中。旧目录未提供就绪信息时按 `readiness:unverified` 查询。

`required_tools`、`dependencies`、`data_requirements` 是声明。`readiness` 汇总本机工具登记、Python 包版本、数据预检和已知运行绑定阻断，缺项见 `missing`。允许阅读不代表已授权执行，也不证明外部客户端具备依赖。指南只读发布版正文和参考索引，`include_references=true` 附带可解码的 UTF-8 参考正文。二进制只列路径，超出传输上限报错。RWB 不安装依赖、不读取个人 Skill 目录、不代替外部 Harness 选择和运行方法。

离线基线 `0e95e949d` 的 13 组共 179 项（165 Skill、10 method、4 workflow），含 9 个研究包与 3 个场景方法包。143 项公开启用，36 项内部（其中 9 项停用）。ID、名称与非空指令全文分别无完全重复。研究准备包与自有资料准备方法用途相关，保留不同身份。169 项依赖工具，引用均在 78 项工具登记中，111 项声明数据要求。暂未验证语义等价、全行业分级、个人来源导入、历史固定版本分发和客户端实机兼容。

> **2026-12-25 V3-M1 去内置化**：`capabilities/tools.py` 去除 `RUNTIME_CONTRACT.dsh_commit` 绑定并改用 `"external_harness"` 标识，保留 `datahub-tools-{docs,schema}.json` 与 DataHub 工具核验模型。
