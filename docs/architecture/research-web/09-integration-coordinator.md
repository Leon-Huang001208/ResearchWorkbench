# 统一集成协调器

DataHub 收到仓库撤权错误时返回 `warehouse_read_rejected`。协调器应保留授权失败原因，不能将其当成缺少交易日而补查。

Host 为日线比对绑定同一账号和数据集的两个明确来源，在读取前后复核双方权限。协调器需要提供可信上游、原件和修订标识。

`resolve_subject` 只在调用方提供的可信主数据和授权范围内匹配主体。协调器没有新增供应商调用或公开工具，未匹配时不能自动扩大授权范围。

FinGPT 对临时执行错误、缺失的可用来源、空集或资料覆盖不足启动受限补查。原查询与每个候选分别经过 DataHub 授权，同一轮相同请求合并。个人 RWB 只允许已登记的只读业务工具，禁止递归外部查询。

国金查询失败时，协调器从执行记录或限制列表首个合规错误码获取原因。供应商适配器将失败原因放在历史时点说明之前，沿用现有重试和授权判定。

读取工具说明时，来源表序号只表示展示顺序。实际取数需核对市场、参数、绑定关系和授权。非主租户缺少必需的本地数据桥时，协调层应提示连接本机数据源。

国金工具调用以结构化响应或单条 JSON 文本中的明确错误码判定拒绝。自由文本、其他端点异常和混合网络错误不能据此撤销目录缓存。

DataHub 工具目录的 `credential_required` 表示需要授权。协调器按当前账号检查连接、依赖与探测结果，OAuth 同意页展示的工具数不能用来判断连接是否就绪。

指数报价的工具参数与外层请求任一指定 `refresh=true` 即请求刷新。协调器仍按当前用户的来源权限执行。

DSH 在转交指数成分请求前检查分页。协调器收到的成分生效日保留在业务参数内，授权和来源选择仍由 DataHub 负责。

国金港股资料与财报由来源适配器统一校验证券状态。直接输入代码也执行校验，历史日线仍按证券代码与日期查询。

四个入口共用 `get_quant_portfolios_signals`。仅 `ai_scores` 的 `score_hk` 在绑定 SQL 参数时转换港股补位零，协调器继续按账号选择授权连接。

`get_index_constituents` 由视图决定来源。仅 `etf_reference` 路由到 OpenBB，指数请求失败不触发基金查询。

> **2026-12-03 Phase 2 四通道与策略覆盖非冲突边界**：HTTP API、入站 MCP、内部 DSH Agent 与 `./rwb data` CLI 统一按 `datahub/task_contracts.py` 与 `catalog.py` 派生来源可调用性与四态可用性，仍由协调器独立核验配置、授权与健康；`dsh_schema_document` 对声明业务 `source` 字段的 `get_economic_data` / `get_financial_data` 通过 `datahub_source` 隔离 DataHub 路由覆盖，不放宽供应商凭据与 fail-closed 准入。

知识 query／hit_id 由原 Host 根据持久会话选择普通 current 或显式批准的单轮 scope，正式分支复核原生根 caller、首 turn 和 requestId，失败不回退 current。该授权不经过金融 Provider 或增加跨服务协调器，也不把配置就绪等同于真实服务、报告或供应商资格。见[单轮资料合同](../../research-web-weknora.md#host-批准范围的单轮研究)。

知识资料工具沿原DataKey和可信会话回调读取current白名单及命中回执，不经过金融Provider或新增跨服务协调器。目录同步由账号Host独立准入，来源撤权和原件漂移仍复核；固定报告的时间批准与冻结保留明确动作。见[资料合同](../../research-web-weknora.md)。

财经日历首批通过现有受限 HTTP 下载与官方排期解析器读取 Fed 和 BLS，无需新的协调器或采集日程。

首批市场资料的预检／执行由既有账号Host受控处理，不扩展跨服务协调器或自动日程。

三地综合总览只通过既有 MarketService 的固定 global-v1 参数请求已注册腾讯公开来源，
不开放任意网络或供应商能力。事件和评分读取本人原领域记录；未创建新协调器、不启动
Office/Wind、不由时间线事实确认授予数据或生产评分权限。

入站 MCP 不取得来源查询或本机集成权限。原 DataHub GET 的受信只读分支先拒绝需要 scenario/discovery/evidence 交接协调的上下文，旧实例缺只读协议时失败关闭；其他浏览器调用继续原协调器。

场景准备只复核并冻结当前账号已有的资料，不因此获得本机集成、Office、任意URL或额外MCP权限。文件和DataHub衍生链在读取／导出／再次交接前重验来源，来源失效不重新取数冒充旧原件。用户明确选择的来源范围、方法版本和实际发送沿原协调器及唯一DSH；被禁用方法、未安装插件和未知任务不经新场景解锁。

分钟K沿原固定天软/账号授权与原SDK单并发、15秒、5000条、四年范围，不新增秘密或任意公式入口。闭合1/5/15/30/60/120m与原因子子序列；消费者取消不代表供应商Future已退出，维护冻结和排空见证保持。

分时不新增连接、秘密后端或隐式回退；沿现有DataHub/Broker授权、固定天软、原生SDK单并发/15秒/5000条和真实Future排空。每次执行核对固定厂商字段字典，不调用Excel。

CJPY日K报价只新增已核实vol/amount字段元数据，Broker来源选择、授权、缓存和旧冻结读取不变；overview显式刷新发布新快照，前端按同字段单位显示手，不跨日期/来源借单位。

Wind cleanup poison 不由集成协调器清除，也不触发重新创建 Excel 或自动重采。新分项见证仅区分 Future 与未确认清理，只读维护准备保持旧现场缺证拒绝；Excel/Wind 工作簿不在本轮预检的处置范围。

华安历史验收继续使用已有Wind Excel与统一活动/权限边界，Host冻结的Run用途不能由模型普通查询或供应商响应选择。事后采集仍保留真实时间和原件重放，不增加凭据、连接、降级来源或绕过协调器；未知Future与部署准入保持原门。

今日发现通过现有Intel固定公开GET读取，专用归档只复用DataHub不可变文件底座，不绕过Connector/厂商配置或统一集成协调器授权。它不安装/验证Wind、Office或数据库，不扩展连接权限；陈旧/未知与失败保留，后续研究仍使用当前用户已授权工具。固定源与选材冻结边见[今日发现](../../research-web-discovery.md)。

SPDR ext_spdr/gld仍沿既有连接中心与DataHub业务调用。四项数值合同、实际业务结果和仓库准入分开判断；目录可读或HTTP200不证明投影有效。
单位/日期/原件绑定错误维持失败或拒绝入仓；没有新增自动探针、日程、权限、连接节点或账号读取。其他黄金来源的数值不作为等价替代。

市场v2扩展仅由显式POST采集公开市场数据，GET分析和持仓读取原账号缓存。新浪仅补价格指数日线、东财仍给实际快照，来源及日期单列，不扩展Wind／Office／连接管理权限。日线首见时间不冒充历史当时可知。

2026-10-23宏观与来源修复由既有连接协调、DataHub准入和运行健康反馈管理。AK只开放四个明确宏观series；错误签名、空序列和业务拒绝封包不因HTTP成功而提升为可用来源。单股资金流SDK失败后的guest仍是同一Eastmoney上游，不能计为独立来源；真实失败保留为未完成。个人仓的配置、授权复核与原worker占用边界不因新增序列而放宽，不启动正式服务或替用户配置凭据。

2026-10-23：本轮市场限价与历史补齐只使用现有固定公开接口及用户缓存，不扩展连接管理、配置秘密或供应商授权；其他资金分类无可靠等价时不混入沪深日线。 具体来源、缺口与缓存合同见[DataHub](../../research-web-datahub.md#无会话全市场数据)。
华安 Excel 私有采集复用既有 Wind executor、outstanding future 和 poison 边界；结束前先确认任务工作簿关闭，不退出用户 Excel。明确 -50 参数拒绝且前后清单不变才尝试另一既有实例；超时/未知结果不重放，不新增协调服务或凭据入口。

筹码逐日换手输入由原AssetWorkspace历史任务经Broker/Provider串行取得，复用同账号授权、范围和真实Future排空。协调器不新增全局CJPY凭据、任意因子入口、数据库启用或研究触发；缺失/取消仍保留旧规范快照，不把可读行情升级为报告验收。

公开indices仓库桥在现有Host内复用ResearchWarehouse/StorageRunner；连接协调器的来源管理、探测、秘密接收和能力启停逻辑不变，不给未登记eastmoney来源伪造Broker绑定。仓库配置仍由原显式个人设置管理，未配置/停用只明确未入仓，不启动后台采集或共享服务。

全市场缺口修复（2026-10-22）：股票列表增加东财官网 f292 交易状态；同身份、同日单股接口有界补取空成交额与停牌参考价。停牌、未上市单列，不计平盘；已上市股票成交额全部覆盖后才合计。沪深大盘日线资金改用已实测访客端点，使用自己的来源、日期、采集时间与返回行数，不沿用板块元数据。无新依赖、来源权限或研究会话；原 Host/MarketService/DataHub/东财拓扑不变，现有图及 API Atlas 不重画。

华安ETF周报的私有Wind Client API适配读取既有连接配置/允许状态并经Broker准入，不由集成协调器
自动安装SDK、登录或探测真实厂商。通用Wind Provider仍保留原Excel合同；私有周报的依赖可导入、
精确指标覆盖、跨市场日历、经济日历和同源对照分别取证，不从既有callable或Office诊断推导成功。
来源配置身份变化使等价证据失效，未知输入保持数据阻断，见[周报数据合同](../../research-web-etf-weekly-data.md)。

本轮复用现有来源授权与目录：BaoStock支持沪深股票原始日线、股票目录、交易日历及明确的单报告期盈利能力财务数据集，新闻仍未适配。财务不增加账号或自动探测授权；真实健康按实际列明能力记录。运行时fallback仅允许审核过的原始日线口径，qfq/hfq与财务/资金流定义不静默互换。查仓和分段补数仍逐次核验授权，真实健康与接线存在分别记录。

2026-10-22 资产目录及结构化Provider复用原账号连接namespace和天软SDK；目录在读取秘密前后及返回后复核显式来源的配置／授权指纹。结构化适配只开放固定表／字段／预定义因子，metadata不符合时拒绝，不接收任意repo或公式；不增加厂商登录、探测、凭据设置入口或自动权限授予。AssetDirectory与区块task持续进入resident活动／关闭等待，真实SDK Future未结束不释放容量。缓存及原始行／报告期／单位边界见[DataHub](../../research-web-datahub.md#资产目录与结构化区块)。

2026-10-22 天软在既有factor_macro目录内增加封闭adjustment_metadata/listing_date/adjustment_factors绑定，仍经原依赖/配置/授权/健康/适配检查；≤500日期、单沪深股票及精确定义hash不等于开放通用因子库或宏观服务。历史任务复用Broker、真实单Future容量与取消排空，账号缓存复用也重新核验配置授权；已有预检只证明两股票范围。协调器不增加厂商登录、探测、秘密入口或第二研究引擎，详见[固定复权合同](../../research-web-datahub.md#资产历史任务与固定复权)。

全市场概览通过固定公共行情端点读取，运行状态由本区实际请求、时间和覆盖元数据确认；不启动 Excel／Wind、本机探测或供应商登录，也不使用另一条 AKShare 探测的成功替代全市场采集证明。协调器及宿主权限不变，日常刷新由 MarketService 独立管理。

市场公开报价和指数分时走固定 `/webguest/api/qt/` 路径，沪深大盘日线资金独立保留来源不可用缺口；沪深北股票池采用东财当前官网范围，保留上市日期和缺报价语义。连接中断修复只改变既有固定来源的请求路径与范围，不增加凭据、备用源自动切换或宿主网络配置。新浪、腾讯等独立候选的可达性与正式接入分别记录，不能混源填补后认证东财完整性。

资产观察按原观察身份显式刷新一个区块，仍经现有 DataHub Broker 和来源准入；页面、SVG 图表、202 受理或旧快照都不提升来源的配置/依赖/授权/健康状态。Wind 财务只转换等价 `indicators` / `metrics` 名称，保留最新一期或明确单期，非等价报表/多期失败关闭。该路径不新增探测、连接、供应商登录或宿主集成操作；新闻/公告只读 Golddata 阅读与 DataHub 快照分别标明来源。

公开正文读取与报告检查继续受原生会话和能力来源范围控制；协调器不增加研究引擎或重复发送。常驻空闲判断计入尚未回收的正文读取任务，取消须到达受管请求并回收进程；报告归档与质量回执各自绑定具体版本，不以文件存在代替研究通过。

新增质量检查沿现有可信插件内部桥，仅检查当前会话已取得证据；不注册新厂商连接、不探测宿主配置、不改变集成协调与权限。

Claw日程桥接仅增加既有Automation稳定拒绝码的脱敏透传；不改变本机集成协调、探测、供应商鉴权或来源准入。4KiB错误边界、JSON/正则与重定向拒绝保持，错误正文和秘密不传播到模型。

外部来源加入连接目录，但自动探测只返回配置/适配状态，不读取秘密或调用上游。
认证 HTTP 入口显示 credential_transport_blocked；已配置不提升为厂商真实健康。
连接中心可配置四类外部凭据，实际取数仍由已有 DataHub 入口验证和审计。

DataHub Broker的未适配与当前不可用来源分别投影为`data_capability_not_integrated`/`data_capability_unavailable`，不因改写查询而提升就绪状态。当前搜索绑定缺少适配仍须显示缺口；已有原生web_search与Tabbit继续各自核验，不把另一条通道的成功移作DataHub成功。

Claw 原生工具目录存在只证明注册，实际来源配置、授权、适配和可调用状态继续由既有协调器与 DataHub 核验。回答工具卡、报告文件与执行完成不提升集成状态；参考浏览器无法连接也不自动改变模型或浏览器集成设置。

Claw 日程研究在独立 DSH 会话锁定 approved_data_sources 与 approved_tools，仍由原 DataHub/原生准入校验。资料未就绪时保留缺口，定时定义不证明金融来源可调用；试跑文件也不能把合成数据作为真实市场数据。

Hot流归属与账本借既有私有数据通道；连接探测和集成五阶段状态保持原合同。
合成SDK回执不能提升DataHub厂商的可调用状态。

Claw 技能/连接入口读取既有目录状态，不产生探测、授权或修复；项目文件聚合和日程草稿不能把配置/安装状态提升为厂商可调用。原集成五阶段投影保持不变。

macOS 异根 lifecycle reader 只认证标准 OS 用户根中的既有私有 Native pair，不读取厂商
凭据或进程环境，不新增来源探测。消费者仍须目标单写者与就绪条件；Docker/Native 服务
生命周期成功不提升 Office/Wind/Tabbit 的授权或可调用状态，五阶段投影保持原合同。

启动器内部类型与格式整理不改变来源登记、授权、探测或可调用性投影；
质量检查与集成的实际能力验收继续分开记录。

统一集成协调器聚合 DataHub 与本机能力的登记、配置/授权、探测、适配和当前可调用事实。它复用已有 Provider、本机验证器、Tabbit 和 MCP Host，不创建新的数据引擎或守护进程。

从[分层阅读入口](../../../outputs/research-web-architecture/index.html#module-integrations)进入总图、说明、API、源码和测试。

公开来源探测有界并发，本机探测串行，结果原子持久化。Native / Docker 凭据不自动迁移；Doctor 或模型生成成功不提升来源为可调用，容器可见文件也不证明宿主 Office/Wind 可用。
Hot 公开 feed 的双轮采集证据仅覆盖其四项后台适配器。共享来源目录位于 DataHub，
尚未接入 IntegrationCoordinator UI/Broker 投影；不能据此修改其他来源的可调用状态。

固定 DSH 升级只迁移原生模块解析、preset 注册及子任务活动投影。协调器继续独立判断数据和本机能力，不将模型冷重启或一次公开基金查询的成功传播为所有来源可调用。空实例新默认模型和已有配置兼容，不新增探测器、来源注册或认证中心。
模型配置页的保存、Runtime应用、凭据与真实生成结果来自既有ResearchService，不加入第二套来源注册或五阶段协调器。模型生成成功不改变任何数据来源/本机能力的授权与可调用投影；模型凭据回执未知时阻断模型请求，来源探测仍按原合同独立报告。

installer 同次 auto-start 的创建 scope 不传集成凭据、不改协调器阶段；owned venv 与
实际 root/lease 就绪后进入原启动链，product_ready 仍不证明厂商能力可调用。

Native 控制文件首建先核验既有 MCP/DataHub origin，一致后才补齐缺失记录；协调器消费者
仅在成对配置与实际端点一致后启动，畸形配置失败保留原记录。

消费者启动前还须证明研究数据根单写者；其他 checkout 的产品监听可能通过环境/配置
共享当前根，稳定进程身份不足以放行。归属未知时先拒绝，不读取厂商凭据来推断隔离。

消费者健康失败的 fresh 事务可在精确退出与持续原监听/根/lease 证明下恢复原内部 origin；
失败恢复不会重新启动协调器或读取凭据，未知时主错误保留并附加受控恢复诊断。

macOS生命周期的实际端口记录和成对控制origin重绑只影响内部回调地址；不改变协调器五阶段，
不迁移厂商凭据，不把Docker服务健康当作宿主Office/Wind/Tabbit可调用证据。

内部控制 JSON/回环 URL 的纯 parser 提取至 stdlib helper；DataHub 原 reader 保留原异常和
额外有效字段语义，不改变协调器五阶段、来源授权、探测或凭据迁移边界。

Native 使用宿主 keyring；Docker 在显式配置的私有凭据目录中保存 DataHub 秘密，协调器只读取
DataHub 的安全状态投影，仍以登记、授权、探测、适配、可调用五阶段判定结果。两模式顺序共享
产品数据，但凭据不自动迁移；Docker 容器无法仅凭可见目录证明宿主 Wind、Office、Tabbit
或系统会话可用。Windows Docker 凭据目录 ACL 未能证明时安装失败关闭，不能把来源提升为
`runtime_callable`。

2026-09-29 的启动恢复只影响受管 3081/8088 的进程与页面可访问状态，不改变协调器五阶段状态、
责任桶、来源授权、批次并发、快照或 DataHub 动态选源。Doctor 的 `product_ready` 证明 Web 壳与
Runtime 协议可访问，不证明 Wind、天软、MySQL 或其他来源当前可调用；各来源仍须按现有配置、
授权与真实探测结果单独投影。
未安装环境的顶层 `rwb --help` 不初始化协调器、不恢复快照或发起来源探测；本轮 CI 修复
不改变五阶段状态和责任归因。

一键安装为协调器提供可复现的 Web 依赖与 CJPY 0.5.2，但不把“已安装”当成探测或可调用成功。
没有 `CJ_KEY` 时天软保持待用户配置；保存后的秘密由凭据库在每次探测/查询时动态读取，协调器仍
按既有五阶段模型和责任归因记录结果。
安装器对 Windows DSH checkout 启用命令级长路径，Runtime 首次启动先初始化固定 `web` Profile；
Profile junction containment 与 PowerShell PID 探针仅保证 Windows 3081 安全启动和回收；
这些修复只保证协调器所在 8088/3081 可复现启动，不把任何来源状态提升为可调用。
服务管理器在 spawn 前校验 Doctor 安装事实；安装未就绪时协调器和启动探测都不会创建。
该前置门不把 CJPY 已安装、数据源已登记或历史探测快照误报为当前可调用。
Node 选择与 Runtime build lock 的一致性只决定 3081 是否可安全启动，不改变协调器五阶段状态、
授权或 Provider 可调用结论。
纯 `rwb web status` 的导入不创建协调器，也不加载 Capability、MCP 或 DataHub Runtime 功能图；
Doctor、start 与 8088 Host 仍在各自既有边界内加载并验证这些组件。
安装阶段的 Web import readiness 不运行 lifespan 或协调器启动探测，不读取凭据，也不把任何来源
从已安装提升为已配置、已验证或当前可调用。

## 目标

`IntegrationCoordinator` 是 Research Web Host 内的数据源与本机能力状态编排层。它不替代
DataHub Provider、本机验证器、Tabbit 或 MCP Host，也不创建新的守护进程。它负责把这些既有
边界的登记、授权、探测、适配和 Runtime 可调用事实聚合成一个可恢复、可审计的状态模型。

```text
设置页 / Runtime 状态
        ↓
IntegrationCoordinator
  ├─ DataHub 单来源 probe（公共来源最多并发 4）
  ├─ 本机发现 probe（串行）
  └─ Tabbit 保存配置 + Runtime 应用配置 + 实时诊断
        ↓
原子状态快照 + 批次进度 + 兼容接口
```

## 状态契约

`IntegrationItemStatus` 使用 `schema_version=1`，每项包含：

- `registered` 与 `implementation_state`：区分目录登记、已实现和未交付。
- `configured` 与 `authorized`：配置存在不代表已授权。
- `stages`：固定为登记、授权、探测、适配、可调用五阶段。
- `last_attempt_at`、`last_success_at`、`stale` 与安全 `error_code`。
- `capabilities`：品牌无关业务能力 ID。
- `runtime_callable` 与 `responsibility`：责任限定为 `user/system/vendor/developer`。
- `bucket`：`available/checking/user_action/system_fault/not_delivered` 五类页面汇总。

认证失败和账号权限不足归入 `user_action/user`，因为下一步是用户更换本机凭据或联系供应商开通账号；
依赖缺失、版本错误和凭据库不可用归入 `system_fault/system`；限流、供应商不可达和供应商响应异常归入
`system_fault/vendor`。页面不再把无效 Key 误显示为本机系统故障。

快照仅保存白名单字段，不保存密码、Token、Cookie、MCP 环境变量、用户文件正文或本机绝对路径。
Provider、配置和环境指纹变化时，旧的成功证据保留为历史时间，但当前探测阶段变为过期，不能继续
证明可调用。

## 探测与授权

- 服务启动先读取最后一次原子快照，再异步创建 `trigger=startup` 的全量批次。
- `trigger=manual` 的全量刷新会对全部公共来源和已经取得逐来源授权的来源真实执行探测；未授权的
  账号、终端或可能计费来源明确显示跳过，不以一次“刷新全部”绕过授权。同 scope 同时只保留一个
  活动批次。
- 无凭据公共来源默认允许自动探测；账号、终端或可能计费来源需要逐来源一次性授权。
- 授权撤销后不再自动探测该来源，旧成功证据立即过期。
- DataHub 继续拥有单来源探测语义；本机管理器继续拥有软件发现和真实 Office 验证语义。
- 协调器关闭时取消未完成任务并把批次标为取消，不静默留下“检测中”。

写操作同时要求精确同源 `Origin` 与页面显式用户动作头，用于阻止普通跨站页面驱动本机探测。
当前产品是单用户 Web-only 回环服务，没有可向普通浏览器安全发放且能抵御同用户本机进程的私有
会话凭据；因此同源 XSS 和能直接伪造 HTTP 请求的同用户本机进程属于本批明确保留的威胁边界，
不能把上述头部描述成此类攻击的认证机制。

## API

- `GET /api/research/integrations/status?scope=all|data|local`
- `POST /api/research/integrations/probe-batches`
- `GET /api/research/integrations/probe-batches/{id}`
- `PUT /api/research/integrations/{id}/auto-probe-consent`

原 `/data/sources/{id}/probes`、`/data/probes/{id}`、`/local-integrations/probes` 和本机验证接口继续
保留；本机验证内部的 Workbook timeout 明确受 180 秒总预算减 10 秒协调余量约束，不改变协调器
状态或来源可调用判定。旧页面数据接口允许增加字段，但不删除既有字段。

## Runtime 工具

十五个 `datahub_*` 品牌无关工具常驻 Runtime。可用来源由 DataHub Broker 在每次调用时根据最新
配置、探测、适配和授权状态选择，因此连接状态变化不要求重启 Runtime。没有可调用来源时查询明确
失败；显式 `source` 且 `allow_fallback=false` 时不得静默换源。

Wind binding 只投影已登记且能由现有 `WindAdapter` 证明等价的业务能力、数据集、字段、日期、
复权和单位；不接收公式、表达式、路径或凭据。股票行情要求显式 `asset_type=stock`，指数继续走
独立 points 口径，无法等价映射的宏观利率、基金持仓和大宗交易保持不可调用。自动 Excel 查询使用
容量为 1 的专用 worker 和独立隐藏工作簿；超时或关闭未确认时保持单飞或 poison，不选择、保存或
关闭用户工作簿。

十八个 CPU 有界 Skill 不是新的协调器来源，也不直接持有 Provider 会话；它们只消费会话内已经
物化并带 dataset refs 的相对 JSON 快照，受统一行数、字节、序列、标的和 64 KiB 完整结果预算约束。
不可变能力快照仍由既有会话生命周期发布，清理只处理产品会话目录、调用收据和快照引用，不跟随
链接、不删除 DataHub 原始来源或用户打开的 Excel 文件；真实 Wind/Excel 对照不足时能力保持
disabled。

## 当前批次边界

协调器底座批次已交付协调、持久化、自动探测、统一 API/UI、Tabbit 双状态和 Runtime 工具常驻。
现有 Provider 闭环批次进一步完成 AKShare 轻量真实网络探针、天软/MySQL 安全错误投影，以及
精确 `cjpy==0.5.2` 的离线哈希锁、`PyMySQL>=1.2.0` 依赖契约。AKShare、财联社和东方财富基金已有真实探测、查询、
快照及 Runtime 调用证据；天软和 MySQL 在用户完成逐来源授权并提供真实外部条件前仍保持
`user_action`，不得以依赖可导入或模拟连接替代成功证据。

AKShare 财务摘要的布尔缺失哨兵规范化只发生在 Provider 结果边界，不改变目录登记、五阶段状态、
探测授权、动态选源或 `runtime_callable` 判定；Provider 查询成功仍与单元格是否缺失分开表达。

专业数据源扩展、其他公共/监管来源、文件同步和本地 MCP 真实调用属于后续批次；未交付项必须显示为
`not_delivered/developer`，不能计入用户“需处理”。

连接凭据改为每实例系统服务后，旧全局记录不参与配置/探测/可调用投影；需要在本实例重新录入。协调器仍按当前凭据状态失效和判定，不以其他 data home 的 Key 存在证明本实例可用。

## 设置闭环阶段3：当前能力范围

能力准入只消费现有DataHub当前配置/依赖/允许/探测事实；探测结果绑定非秘密配置身份，配置替换后旧健康证据失效。它不新建协调器；一次来源探测仍不代表全部dataset权限，真实调用持续检查且不能从失效缓存恢复授权。


## 单一兼容模型连接

兼容模型的配置/系统ref/原生生成仍独立于协调器五阶段数据与本机投影；文本生成不提升任何来源/集成为可调用。私有通道的model-connection只返回已验证非秘密配置，不读商业数据凭据，不新建协调器或Vault。

## macOS Office 显式验证诊断

PowerPoint sandbox根使用厂商实际bundle identifier `com.microsoft.Powerpoint`，与应用显示名Microsoft PowerPoint分开；不得由显示名推导容器标识。路径合同修正并不证明此前保存超时已经解决。

Office 验证在调用前将服务端验证ID绑定到本次32位run UUID与合成文件名；完整位置仍由既有Office sandbox根和固定后缀推导，普通API不接受任意路径。现有私有状态文件保留有界的验证run登记，冷启动将未完成任务标为interrupted，不重新执行Office，也不把工作进程退出解释为功能或文件清理成功。

验证结果分别记录last_completed_step、function_outcome、cleanup_outcome。只接收有限步骤/结果和合成文件名，不回传文档正文、账户秘密或任意本机路径。Word使用原生创建、保存、关闭/重开读回，并在save-as后按登记文件名重新绑定文档引用；Excel记录真实应用计算/保存/读回阶段；PowerPoint记录原生演示文稿/幻灯片阶段。库文件生成或编译成功均不是应用真实可用证据。

超时后父进程仅停止已登记的验证工作进程与所属Excel实例，不再重复Office受保护目录I/O。功能结果和清理结果互不替代；清理未确认时保留任务自己的进度目录和文件身份，不按普通老化规则删除，不通过文件名前缀认定未知对象可清理。文件已存在时拒绝验证且保留该未知文件。Word/PowerPoint只关闭所创建/重新打开的测试对象，不退出共享应用。

Wind Excel验证使用既有独立应用/工作簿模式及任务私有元数据目录；它不创建验证文件到Excel Documents。插件心跳成功只证明此次会话调用，不代替具体字段、日期、单位及数据集权限验证。iFinD目录中的旧用户名/密码HTTP网关协议并不是厂商官方refresh/access token协议，普通终端账户不自动证明HTTP接口权限；未完成的接口仍按事实保留未交付或待配置状态。

Office失败理由仅以明确错误号区分：-1743自动化拒绝、-54/-61文件访问拒绝、-1712命令超时、-600未运行、-128用户取消；unknown permission文字不推断授权拒绝。原始错误号只作为有限非秘密整数进入诊断，不回传stderr文档内容。准备阶段10秒、每个原生阶段30秒，记录整秒开始/完成/耗时；原总监督限额不提高。阶段超时仍不证明具体权限拒绝。

文档业务的Excel/PPT原生路径使用任务私有run目录的输入副本，不借用Office容器目录来绕过授权。Excel准入检查全部定义名称与普通公式，仅允许明确的本地函数；数组/数据表公式、外部链接/宏/连接拒绝，工作表与范围在启动前核对。PPT仅支持简单文字对象修改，按OOXML对象身份映射原生对象名称，固定脚本读取私有JSON；保存、关闭、重开后核对文本。原生失败不会转为文件模式。Word原生业务入口及两款真实应用闭环仍需各自验收，不由离线合同或编译通过提升为可调用。

## 2026-10-09 本机状态与受控 Office

本机汇总从管理器本次发现与有效期核对后的同一快照生成。GET local-integrations 返回该快照及 integration_status（scope=local、local_revision、generated_at）；前端只消费此响应，不拼接另一次旧协调器缓存。GET/status 与发现 probe 不操作 Office。Excel 自动化桥保留独立事实，但作为 Excel 组件不重复计入用户能力。

新增 unverified、stale、not_detected、not_applicable 分类；not_delivered 仍保留三占位项。仅观察到异常/验证未通过才计入 system_fault，缺可选软件、未验证、失效与不适用不是故障。真实探测失败仍关闭旧可调用结论并保留故障。Office 24小时、Wind最多5分钟TTL不变。

同意接口只扩展 local:excel_app、local:word_app、local:powerpoint_app。设置页一次开启三项，也可逐项关闭；同意摘要绑定协调器/本机管理器所属状态根，异实例复制不继承。开启同意或已开启实例的启动发现批次可执行自动验证；普通手动probe和GET刷新仅发现。已有有效结果直接复用，当前任务繁忙跳过。每个目标/条件指纹最多一次，启动前持久化停止标记，失败/取消/冷启动不重放；条件指纹变化或用户关闭后重新开启才允许新尝试。没有第二scheduler，复用原批次与串行受管验证器，Excel/桥共用excel目标。关闭时取消本协调器登记任务并阻止后续目标；清理仍由原验证器负责。厂商、Wind/iFinD与模型不在Office同意范围。

本机scope恢复与Office同意操作不恢复DataHub状态，也不读取来源目录/连接凭据元数据；数据scope按原合同延迟恢复。页面仅在有效证据到期或重新可见时发GET更新，不把状态刷新变为真实验证。

2026-10-09追加授权收口：Office成功且关闭确认后，仅归档登记的合成文稿到既有私有验证run目录，再清理沙箱副本；成功marker移除，仍沿原16项/512MiB/24小时有界保留策略回收，不新增执行器或任意路径接口。Office开启改用页内说明、确认/取消按钮，系统权限弹窗仍由人工处理。


Hot固定原件发布复用DataHub私有会话快照目录与读取授权；它不是新的外部Provider探测，也不会更改既有发现/授权/验证/可调用五阶段。Hot交接需要已原生确认的目标会话，来源保存状态和模型/研究验收状态独立。


2026-10-13续跑：Hot冻结快照是已验证的会话证据副本，script准入不要求它伪装成普通DataHub供应商，也不提升任何来源可调用状态；原capability许可先于只读路径授予。


2026-10-22 基金NAV入仓：基金NAV例外仅限eastmoney_fund、nav/fund_nav及最多31日完整分页；授权撤销、配置epoch和profile失效仍阻止查仓，不扩大跨源等价或令牌权限。

2026-10-22 iFinD凭据复用：官方iFinD授权验证优先已有access，固定HTTPS权限策略检查不触发行情、不提升数据权限；坏access失败关闭，不自动以refresh重试或切账号。

2026-10-23 iFinD历史行情修复：合法flat与reqBody按官方合同二选一，仅历史dataset固定出口改到history_data；未知参数在取密前失败。凭据仍来自当前Host connections，原账号/配置epoch/授权及原生快照白名单不变；不读取全局Skill配置，不新增EDB或正式回测权限。

2026-10-23 历史任务请求显式source并冻结来源配置映射，最终规范发布与缓存复用复查实际输入来源授权；取消/partial复用worker_activity的所有实际涉及来源排空。仍通过现Host、Broker、Provider及会话快照，不增加协调器节点、存储服务或新HTTP入口。

## 2026-10-23：有限发布版本与财务口径

既有Host/DataHub Broker→Provider→ResearchWarehouse链新增内部BEA受信绑定和新浪利润表selector；不创建第二执行器或HTTP入口。明确利润表只选择其登记适配器，其他财务摘要不构成等价。BEA历史miss不取网络，只有已首捕获、受审截止区间内的事实可供backtest；股票日历覆盖仅适用于market_bars，不能向宏观写nontrading。原profile/来源授权、关闭与事务排空保持。东财SDK/游客资金流是同源通道，未知单位/分类不跨源降级。

## 2026-10-23：长期研究档案与机会预警

档案归档和扫描消费已有会话／DataHub 冻结材料，重验原来源授权、证券身份、hash、覆盖和已证实公开时间；不由协调器自动补抓或授予历史 PIT。小创接入复用现有受管插件状态与固定 resource／slot，缺真实 Registry 身份时保持 unsupported，Doctor 不因配置入口或目录说明而声称可调用，缺少合法安装时不开放个人凭据配置。原 Wind／Office／模型探测和授权拓扑保持，详见[档案证据](../../research-web-dossiers.md#证据与成果)与[候选阻断](../../research-web-seek-alpha.md#当前边界)。


## WGC 月度吨数与研究时点（2026-10-23）

现有 ext_wgc/etf-holdings 与 etf-flows 只开放固定 Monthly/tonnes 四地区投影，分别保存持仓存量和吨数流量；不推导二者差分，不混入价格、美元或其他频率。完整切片与原件、字段、地区身份、月份连续性和单位绑定后才入既有可选研究仓；截断、错列、错日期、全无数值或合同不符拒绝入仓。来源 asOfDate 与参考月不当作公布日期，首次观察与历史 vintage 分开；旧合同缓存跳过，旧回执保留。WGC 聚合区域不同于单只 SPDR GLD，更不同于 A 股个股资金流；未经证明不归并，也不按包装库重复计独立上游。

AKShare 个股资金流 SDK/guest 同一上游，在执行 SDK 前统一拒绝 as_of 与正式 backtest，不以随后元数据的非 PIT 声明替代守卫。宏观、财务、资金流及 WGC 的首次观测修订可按捕获时点重现，不能据今天下载制造过去可得版本。实际验收使用隔离 Host/PG 与独立 Python 子进程重启读回、空库恢复；当前任务报告区分已执行和待执行，不启用正式库、服务、外盘或周报日程。


## KAPSARC / BGS 年度矿产实物量（2026-10-24）

既有 ext_kapsarc/production 在同一有界 deadline 内读取分号 CSV 与固定官方 metadata。只有 dataset/publisher/Public/四字段类型、kilograms 单位及本次记录数全部核实，才将完整导出投影写入原生研究仓；原 country/sub_commodity/year/production 字符串和两份原件均保留，另有 production_kg 数值列。部分、错数、错单位、错原件或未知合同拒绝入仓，不按国家补年、不做 ISO 映射或 kg/tonne 换算。

BGS 经 KAPSARC 转发不是两个独立上游。矿山年产量、WGC 地区月度 ETF 吨数流量、SPDR 单基金持仓属于不同指标/范围/频率，不能因物理单位可换算就合并；首次观察和修订链不等于历史公布 PIT。metadata 修改/处理日期不作为行级披露日，旧说明年份不覆盖实际导出年份；源注释/估算符号缺口保留。新增 projection_scope 元数据随 freeze/restore 保存，旧快照不补造该字段。

该扩展沿既有 Host/DataHub/Provider/可选研究仓拓扑，无新服务、路由、表、依赖或执行引擎，原图仍准确。只做独立进程和 owned socket-only PG 有界验收、原三CI与同候选Mac安装，不配置正式库、更新常驻服务或操作外盘。


## 2026-10-24：现金流财务比率

既有 BaoStock 公开 worker 增加 `financials` 的 `statements=["cash_flow"]`、单证券及单季度末请求，绑定 `quarterly_cash_flow_ratios` 与独立 `baostock-quarterly-cash-flow-v1`。七项原生比例保留空值，unit/currency=None、scale=unverified；累计/单季、集团/本行口径未知，不能当作现金金额或证券交易资金流。原件重解析结果、行、字段、固定字典哈希和声明完全一致才入原可选研究仓。

披露日保留自然日精度；first_observed、历史PIT和正式回测资格分开，as_of/backtest在公开worker前拒绝。来源隔离、当前授权、旧盈利能力合同及快照兼容不变；没有新依赖、HTTP路由、服务、正式库配置或外盘迁移。真实验证与最终候选证据见[任务报告](../../../.ai/reports/2026-10-24-finance-flows-warehouse.md)。


2026-10-24：今日发现news/evidence分支复用同一不可变DataHub归档，不改变集成协调器的批准目标/来源权限和执行责任；新的地址关联是资料关系，不是外部投递或工具授权。

## 2026-10-24：公开代理策略与原件绑定v2

匿名AK public worker在既有独立子进程中禁止requests继承系统/环境代理和netrc，清空该session及调用代理；保留4秒网络和12秒进程上限，不修改宿主或系统设置、账号SDK或TLS验证。系统最小环境并不能自动排除macOS系统代理。

中国宏观及新浪利润表的v2来源合同将原件重解析结果与完整行、字段、单位/语义、来源URL、总数、分页和参考时间逐项绑定。GDP保持年内累计/累计同比，单位仍未知，不按字段名猜亿元或百分数，也不与BEA单季QoQ SAAR归并。新浪有限snapshot和未知金额尺度、币种/累计口径、自然日披露精度保持；first_observed不等于历史PIT。旧缓存不冒充v2，旧call_id和冻结证据按原义保留。

实际取数、默认Host入仓、PG重启后的独立进程读回、第二空库恢复及最终候选验收分别见[本轮报告](../../../.ai/reports/2026-10-24-proxy-pit-warehouse.md)。不启用正式库，不部署现有服务或迁移外盘，无新增依赖。


## 2026-10-24：参考证据合同（宏观／新浪v3、资金流v2）

原SDK四案请求在接收响应头前关闭，仍未恢复；没有用改参数、换客户端或后备成功冒充原端点修好。自然失败现在保留有限error_code，资金流尝试链必须存在且精确验证，旧档按原义可读。

GDP v3依据已固定SHA的东财页面脚本字段映射和统计局方法，把四项累计金额标CNY_100million／现价、四项累计同比标percent／可比价；保持年内累计，不推导单季QoQ SAAR。此前v2“GDP单位未知”的段落为当时历史状态，未回写旧快照。

新浪v3只对600600.SH／2025-06-30／合并期末／CNY的营业收入与集团净利润两格，按原件页5（印刷页4）及精确十进制字符串／整数哈希附加参考匹配。float、bool、别股／别期／别项及值修订不获得认证；原data和全局单位不变，未匹配时单位及basis均未知。供应商日期和发行人发布声称分开，冲突不覆盖；PDF历史版本未知，PIT／正式回测始终false。冻结包保留供应商原件和引用元数据，外部参考原件随单独证据包迁移。

实现及逐阶段实际结果见[本轮报告](../../../.ai/reports/2026-10-24-origin-reference-evidence.md)。不改现有服务、正式库、系统代理、凭据或外盘，无新依赖／付费。


## 2026-10-25：月度宏观与限定财务参考扩围

宏观v4通过固定东财页面实际引用的CPI/PMI/货币供应量脚本绑定字段定义：仅明确变化率为percent，CPI当月／累计指数的基期仍未知，PMI水平不冒充百分点变化；M2/M1/M0数量亿元和月末存量分别声明。央行原件记录M1自2025-01调整并回溯2024年，供应商采用的修订版本未证明，不自动跨年拼接。统计局2025-09 CPI页声称次月公布，只作时点差异示例，不给当前API值回填历史可得时间。

Bao盈利能力v2以保存的SDK原始字符串重建行、字段、固定元数据与引用，伪造或错原件拒入仓。仅600000.SH／2026H1两格与已归档集团半年报的百万元换元值精确匹配，附集团累计／非归母说明；其他证券、期间、比例或修订值不外推。两源分别入仓，首次观察／历史PIT及正式回测限制保持。旧schema缓存跳过，旧显式冻结可读，无新服务、表、HTTP或依赖，原架构图仍准确。外部定义/PDF原件由独立证据包归档，数值冻结保留引用元数据。SDK原端点交叉路由仍失败，不能以后备成功冒充修复。


## 2026-10-25：NYFed SOFRAI 专用v3

NYFed rates单独使用nyfed-rates-native-v3，Treasury/WorldBank保留official-numeric-v2。官方API Schema原件将SOFRAI与四个数值字段绑定；三个30/90/180日历日均值为ACT/360年化复合百分率，营业日复利、非营业日按前营业日利率单利，发布五位小数。指数为无量纲累计因子，2018-04-02基准1、发布八位；不按百分率解释，也不从已舍入指数重建原均值。

官方首次正式发布2020-03-02与2018指数基准分开；SOFRAI在自身value date发布，普通隔夜SOFR在其value date下一营业日发布。约08:00ET后发布及约14:30ET同日修订只是规则，不证明任一历史API记录的真实可得瞬时或vintage；revisionIndicator保留供应商原字符串。当前捕获仍first_observed、非历史PIT/正式回测不可用。

生产和入仓共享严格JSON原件投影与固定字段/依据；拒绝重复键、错误类型/日期/字段scope、深层递归、超限、被篡改的行/字段/元数据/来源，拒绝时保留已有好版本。源数值不重算；只有NYFed旧v2缓存失效，旧显式证据保留。五份官方HTML/YAML原件随私有证据归档，引用元数据随原生冻结/恢复保存；未新增表、HTTP、服务、依赖或执行引擎，原拓扑仍准确。

## 2026-10-28：T3组合包集成边界

rwb_query_latest_cls_news经原私有business-query、身份/取消、DataHub.query/broker/provider/snapshot链。仅query与严格整数limit，limit先于当前有界最新快照正文子串过滤；不支持历史/全库/任意URL，也不做网络probe。来源选择只读本人已取得原文，不新增协调器、供应商配置或fallback。

## 专业协作接入边界（2026-10-28）

私有协作回调复用DataHub控制密钥及原scope；public-data仅导出既有有界JSON读取器。数据来源、Broker、SDK取消、研究仓和原件冻结拓扑不变。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

仅服务 Host 跳过集成探测启动，数据目录与既有冻结快照沿现有只读接口提供。
FinGPT 验收的 DataHub 预算判定发生在既有查询入口。已完成的同请求回执和已授权冻结快照可重读，未核价的新请求在调用前拒绝。

2026-11-27 DataHub 九业务工具真实取数复核：仅调整 Provider 到业务行的映射与执行短路（天软中文检索、交易日历展开、指数快照、股东前十过滤、Wind 未探测短路、akshare 资金流代理旁路）。本文件中描述的拓扑、存储与工作流边界均未改变。

2026-11-27 OpenBB 通过既有 Broker 外部来源分支与显式 provider 校验接入；未新增协调器边、后台任务、跨源合并或自动 fallback，未配置解释器时固定来源失败关闭。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：核对 `ext_gjresearch`、`ext_sec_edgar` 等新增外部源纳入统一 DataHub 协调器，未改变协调器调度与熔断契约。**

> **2026-12-04（ext_gjresearch 实盘校准）：providers_gjresearch.py 新增 capability_describe 动态 capability_version 缓存与重刷、data.table_detail 公开字段自动解析缓存、payload.result 解包及 321 表真实期货/宏观表名对齐，已于 macOS 本机实测验证。**
> **2026-12-07（单源探测状态同步与天软 Token 容错）：`DataHub._probe()` 完成后通过探测监听器同步写入 `IntegrationCoordinator.record_data_probe()` 并持久化，`_data_statuses()` 按解析后的时间与配置指纹优先采纳匹配当前配置的最新探测结果、清除旧配置遗留的 `error_code`；`providers_cjpy._effective_token()` 自动为 36 位裸 UUID 补齐 `{}` 并同步覆盖脱敏反射检查。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->

- 2026-12-19：`LocalDataReader` 扩展对统一 PIT 研究湖的多资产只读直读（港美股、国际商品、期货、可转债、基金净值），来源映射与授权边界保持不变。
