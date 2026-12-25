# AI 资讯自主引擎与本机桥接

管理员查看[存储留存预览](research-web-system-retention.md)时，共享资讯日志只有在完整统计范围获准后才可计入估算。预览不会删除资讯历史或触发重新采集。

资讯更正转入报告时须保留来源类型和标识。仅有转载标题不能证明独立来源，也不能授权读取报告中的引用值。

> **2026-12-11 Harness MCP 与租户容量复核**：`/mcp/harness` 不触及 AI 资讯/热点共享存储；租户并发上限放宽至 10 不影响共享资讯服务。

> **2026-12-11 多用户网关子路径复核**：`gateway.py` 对 `X-Forwarded-Prefix` 的前缀改写不改变 `/api/research/ai-news` 与 `/api/research/aihot` 共享阅读路由与权限边界。

附接 MCP 保全的当前五模式 forward／限定 preparing 恢复在原围栏内复查前版账号资料和健康，
失败保留准备 journal，且不开始停机或切源。此操作员校验不启停资讯、恢复日程、重发未知作业
或更改共享／发布权限；完成后回滚和 Trial 仍按原语义处理，资讯实跑仍须独立验收。
见[围栏内复核](research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

知识单轮 grant 与 scope／请求摘要保存在各自账号的原提交回执，查询和读取仍由当前 Host 及原生根身份控制。它不恢复资讯或 Automation 日程，也不赋予共享、采集或发布权限；普通资料同步、资讯业务存储与原账号保全继续分开。见[单轮资料合同](research-web-weknora.md#host-批准范围的单轮研究)。

逐账号知识资料保全增加独立的同步SQLite及不可变会话回执，仍由原账号Host及网关身份限定。明确启用的60秒资料worker只同步固定目录，不开启资讯采集、研究任务或其他Automation；资讯共享与发布权限沿原规则。见[资料合同](research-web-weknora.md)。

知识库 Native 升级识别既有私网服务后，仍由原活动见证判断资讯生产者是否空闲。
路由检查通过不授予资讯采集、共享或发布权限；预检失败也不重放资讯作业或清除原失败状态。
资讯数据及计划继续参加原账号保全和恢复。

FinGPT 完成切换后的回滚沿用账号和资料保全规则。资讯入口和现有账号资料继续由原 Host 与私网网关提供。

共享资讯阅读不依赖个人实例。转交个人研究时，若该用户的实例启动后清理未完成，网关拒绝复用该实例，也不会转给其他账户。

资讯冻结后交给 FinGPT 读取时，长正文由 Host 按来源 ID 分页并保留原件摘要。

策略验证常驻切换沿用 Native 后台活动见证。正在执行或无法确认状态的资讯作业会推迟切换。冻结行情复跑只经策略研究入口。

Research Bot Radar 时效兼容层在既有资讯读取之后、模型提交之前验证来源生成时点，现有资讯采集和发布权限由原账号设置管理。

Research Bot 受管升级保全原资讯和研究状态。切换验收可只读打开 Bot 列表，实际资讯采集、研究和任务启用分开验收。

Research Bot 复用 Discovery 的资讯读取结果，按 Bot 配置筛选并冻结命中条目。它只在本机内置研究模式运行，私网资讯的采集和发布权限独立。

常驻网关工作树迁移保留原账号、私网路由和资讯共享目录，不初始化资讯库或启动采集。

市场首批官方日历与宏观公告为明确一次性操作；不启动资讯采集、模型或资讯日程。

市场V2切换补丁不新增资讯作业，也不启用既有采集日程；原账号/来源/执行边界继续保持。

网关明确操作头修补只转发登录浏览器已提供的意图，不自动创建资讯/事件任务；Host仍拒绝
缺失或非法值。采集日程和模型预算不因代理请求转发改变，既有cookie/授权头不向后端透传。

三地综合总览部署复用原 Native 生产者空闲门，事件、资讯与其他后台活动均不得被忽略。
`apply-market-live` 不执行资讯采编、不调用模型，也不启用事件采集或入站 MCP；已有
资讯数据、计划及失败状态保全，不通过重置任务或关停其他日程取得空闲证明。

## 与 WeKnora 资料候选的边界（2026-11-06）

WeKnora 资料适配不接管 AI 资讯引擎、共享新闻原文或生产采编；不因新设置卡片自动入库、外发或启用模型。共享资讯权限与个人 WeKnora 用户／空间权限分别核验，不能把新闻可浏览等同于资料导出资格。原窗口报告若采用资讯，仍须独立冻结来源与截止证据。[资料合同](research-web-weknora.md)

统一导航部署共享原事件日程disabled证明，所有账号采集保持off；读取导航页面不启动资讯任务、模型或来源SDK。NAV前进及回滚均核对实际MCP严格False，源码/工程CI不能替代现场健康和登录页。

## 事件部署不启用资讯采集（2026-11-05）

事件固定部署 `apply-events` 在全账号事件源日程严格 disabled 的条件下执行，逐阶段及恢复时复核同一证明；Native 活动必须是真实空列表，未知来源状态或 SQLite 附属日志不能当作停用。它不启用 AI 资讯、事件来源计划、tenant 后台采集或模型任务，现有资讯数据与生产者继续纳入原保全和活动检查。

维护沿已有网关、Host、账号根和唯一 DSH，无新资讯引擎或队列，01／12 图的运行拓扑仍适用。源码部署资格不认证资讯业务质量或已上线，见[事件部署合同](research-web-gateway-upgrade.md)。

## 事件时间线与资讯／tenant权限边界（2026-11-04）

新事件时间线可保留公开来源候选和人工判断，但不是AI资讯引擎的重算、发布或独立队列，也不自动将资讯摘要提升为确认事件或价格影响。事件原件、日期精度、相关性启发式及研究准入分别保存，来源限制见[时间线合同](research-web-event-timeline.md)。

事件采集仅复用既有Automation心跳；Native须通用开关与逐源同意同时成立，tenant自动采集通道保持关闭，不能从窄范围discovery跟踪权限推导其他采集权。现有资讯／账号／模型和未知生产者继续保全，本候选不启用生产资讯、投递或模型任务。

私网 MCP 与共享资讯桥逻辑分离，不调用资讯生产者、不恢复跟踪。发现不分配账户后端；材料读取仅查既有存活实例，缺实例明确拒绝，不通过冷启动触发资讯或框架调度。

## successor 与资讯生产者隔离（2026-10-31）

固定 90e 的 v5 handoff 和 fresh retry 不增加资讯引擎、业务 HTTP 或依赖；小型 pyz 只复用原 Native 维护链。会话关联的资讯／自动化生产者按既有归属合同退役，未知关系会阻断维护，不能批量重置非试验资讯配置；恢复或新 executor 资格都不授权重放旧模型请求、采集任务或开启新日程。

原 15 账号及其模型／资讯数据当前仍在冻结保全范围，终态后 admin＋新 test 清理是独立操作。三锁＋lease＋DB EX 和每事务有界 spawn 的未知拒绝仍需证据；来源、资讯质量、认证页面以及 Docker／Windows／Linux 实机结果不从维护测试推定。控制范围见[successor handoff](research-web-trial-successor-handoff.md)。

## 历史试验退役与资讯任务（2026-10-30）

本次授权试验退役由既有 Native 维护层执行，不扩展资讯引擎、账号权限或模型调用。会话及关联自动化／报告生产者必须从已验证账号根确认归属后归档、停用，防止重启重放；未知关联或新工作仍拒绝。资讯后台及其他非试验配置不能由名称相似推断为可清理。

账号和模型保全、持栅栏恢复及现场验收见[试验退役合同](research-web-trial-discard.md)。用户历史丢弃授权不表示资讯生产质量或现有日程已经通过新验收。

全市场广度组合profile继续逐账号核对automation/discovery活动与计划；启用、忙碌或未知均延期，不启动资讯重算、模型或生产跟踪。现有资讯内容、账号根与原证据保全/恢复合同不变。

Wind 只读维护预检将所有账号（含 disabled）的后台活动与来源未知纳入拒绝条件；不暂停、重启或改写 AI 资讯计划，不调用模型。普通维护活动门不因 Wind poison 被解释为空闲，完整恢复事务尚未实现。

v2旧等待维护不调用模型或开启跟踪，仍保全全部账号/资料。首处只证明真实绑定身份，桥后必须完整Primary、SDK、市场、后台与其它用户活动门；不借用AI资讯流程强制空闲，不并发更新服务。

华安结束等待维护不取消Native、不提交模型、不启用资讯或生产跟踪。新固定操作员只在显式维护意图、旧实例归属与Native/子研究可核验后结束指定Workflow控制等待，仍执行完整全账号活动门；其它后台工作或未知继续阻止切换。统一部署窗口内不调用真实模型。

全市场预览修复复用Native version4保全与全账号后台空闲门，不调用资讯模型、发布资讯或改变采集/日程同意。原AI资讯服务、数据、网关租户隔离及恢复合同保持。

V9仅扩大有界CI单job解压容量并保留完整性校验，不触发AI资讯、数据库、厂商或模型。资讯后台工作启用/活动/未知仍阻止部署，原账号和资料保全不变。

资产V8只升级已审幅字段组合，不开启AI资讯采集、数据库或模型；已有后台跟踪、Automation和Workflow活动会阻止切换，原账号与资讯业务索引均保全。源码发布不认证资讯或真实研究质量。

华安历史验收不调用独立AI资讯引擎、启用数据库/共享桥或跟踪；它仅复用Report Workflow的DSH取证和Host质量链。历史稿的质量/文件状态不能升级为正式稿、AI资讯生产能力或定时授权。

华安 v2 组合产品不因此启用AI资讯、共享桥、跟踪或泛用Automation；全账号档案和原资讯状态均沿既有保全。升级资格、部署与周报正式质量分别认证，日程保持关闭。

华安固定Native操作员不启用AI资讯/Hot数据库、采集、共享桥或泛用Automation，也不更改账号模型权限。升级仍冻结保全原全账号业务索引并检查活动；周报的手动执行、内容质量和日程禁用独立保持，源码合并不启动任何资讯或研究任务。

今日发现默认只读现有固定Intel GET，与AIHOT/AI资讯/Hot采集与数据库分开；服务器仍禁用这些共享桥和泛用Automation。账号RuntimePool只恢复已启用用户的持久同意跟踪，经过现有容量准入，失败/容量不足保留blocked/deferred_capacity，不挤掉活动研究，也不新增跨账号内容缓存或第二调度器。它不改变本页AI资讯编辑质量、频道、PG、预算或凭据，合同见[今日发现](research-web-discovery.md)。


2026-10-23：terminal Native固定部署复用原version4维护准入、私有网关租户隔离、全账号索引／会话／模型保全和恢复，不修改AI资讯PG、频道、日程、预算、凭据或桥接，也不启动资讯采集／模型。资讯活动或未知继续拒绝切换；候选冻结及真实部署另证，见[部署合同](research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)。

2026-10-23：apply-market-history沿原version4准入、全账号索引/会话/模型保全和恢复，不修改资讯PG、频道、日程、预算、凭据或桥接，不启动资讯采集/模型；AI资讯活动或未知仍按原门拒绝切换。 见[部署合同](research-web-gateway-upgrade.md#市场限价与历史固定部署2026-10-23)。

2026-10-22资产v5大索引修复只让Native主实例预检用既有64 MiB安全业务读取器，元数据与旧profile不变；不改变AI资讯PG、采编、日程、预算、凭据或桥接。全账号原索引保持完整，不因预检失败裁剪资料；修复和文档检查不启动资讯采集或模型，也不更新原资讯验收状态。

2026-10-22资产交互v5部署沿既有Native维护锁和全账号保全，仅固定旧51f09与产品9bc4；不修改AI资讯PG、频道、采编日程、预算、秘密或Host桥接，也不启动采集／模型。原AI资讯活动与未知状态继续按既有部署准入处理，产品合并／CI不成为采编质量或已部署证明；本页来源和独立引擎生命周期保持。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 无新服务、HTTP、持久格式或依赖；现有图及 API Atlas 准确，不重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

DataHub研究仓本轮不接管资讯库或worker。多用户后端显式拒绝仓库配置前缀，延续原网关身份/租户隔离；原生研究快照只允许封闭数值入口，新闻、资讯正文及凭据入口不进入此快照仓。此边界不授予资讯来源或模型权限。


2026-10-22 共享/个人插件分发沿真实网关身份新增固定审批接口；原服务器AI资讯共享仓、原文权限、用户资料与来源追踪保持。插件读取资料仍需既有会话grant，不因管理员包审核扩大新闻来源、模型预算或数据范围；详见[插件合同](research-web-plugins.md)。

2026-10-22 v4 profile复用原Native/网关version4事务，固定旧5495与PR180产品`9b436613aad9136f4959c992c89dd72fc7354ed5`，不调用资讯worker/数据库/来源/模型或改变预算。旧v1/v2/v3/controller/evidence和全账号保全保持；旧v3正式恢复、产品三CI与v4最终候选/部署分别记录，不改变资讯架构/接口或HTML/PNG。

华安ETF周报的primary管理员报告/日程例外不改变全局AI资讯的成员阅读和管理员采编权限，不启动
资讯worker、迁移库或增加采编预算。周报取证由既有DataHub/DSH完成，AI资讯材料只有经过原有显式
来源与归属边界才能引用；固定新闻缺口声明也须Host核验实际查询结果。其他租户的Hot/Office/报告
profile拒绝保持，周报合同与资讯自主引擎分别验收，见[周报生产](research-web-etf-weekly-production.md)。

2026-10-22 Wind部署v3只扩充原Native/私网网关固定身份，旧5495、产品a0ff3ae2；复用v4空闲/恢复和全部账号索引保全。它不启动资讯worker、不连接资讯数据库/来源/模型、不改变采编预算或原产品；旧v1/v2、controller/evidence字节保持。实际切换由root在最终验收后执行，本轮文档与profileCI不认证已部署；资讯架构、HTTP和生成图保持准确。

2026-10-22 Wind历史任务/复权/账号偏好仍是资产Host/DataHub能力；个股新闻/公告阅读、AI资讯采编worker、数据库、来源和模型预算保持各自归属。常驻空闲证明新增真实CJPY Future与历史任务，不能因此启动资讯/厂商/模型操作；旧账号、资讯和研究材料保全。资产模块/API/快照变化已同步02/04图，不改变资讯拓扑或授予生产切换权限。

资产观察 v2 固定版本部署只复用原 Native 主实例／网关事务，保全原账号、研究和共享资讯业务文件；不启动或停止资讯 worker，不连接数据库、采编来源或模型，不增加预算或权限。v1、模型升级及内容寻址恢复合同保持，活动或未知状态继续延后切换，AI 资讯原数据与执行拓扑不变。

AF连续资产指标区保留原Golddata个股新闻／公告在指标之后阅读，不改AI资讯来源、worker、数据库、预算或模型授权；行业／股东／宏观卡片缺数据时保留空态，不启动采编或建新Provider。原DSH、私网用户隔离与AI资讯持久化边界不变。

资产部署资格读取CI日志时允许120秒有界下载；不改AI资讯队列、worker、预算、模型调用或其持久化。主/私有账号空闲及原保全门保持，读取器按完整SHA256进入原恢复包。

资产观察显式联合部署沿原空闲和全请求冻结事务，保全共享资讯数据与原配置，不启动采编、模型、worker或数据库操作；个股新闻归属变化不扩大资讯预算或授权。

发布仓库身份分别保留，不迁移主实例或资讯数据目录；联合升级的 common/inode/origin 核验不触碰 worker、数据库、来源或既有模型预算。

PR168 导航附加范围仅冻结五个 UI 文件，不改变资讯引擎、采编开关、来源、预算或数据库；联合部署仍拒绝活动/未知并保全现有业务文件，不发起模型采编。

模型服务商专项联合部署只重启已确认空闲的主实例及网关，不操作资讯 worker、PostgreSQL、来源配置或模型预算；其业务文件保全纳入原完整摘要，活动或状态未知仍等待。

恢复工具环境修复仅属于网关操作员任务；90秒优雅等待不授予资讯worker、数据库或研究进程的停止权限。

显式 `--preserve-primary` 可将网关更新至不同的已审静态版本；v3三段差异继续拒绝资讯后端变更，不接管worker或数据库。下述同版本描述适用于默认apply-ui。

`stage-primary-ui` 只准备经审查的静态候选，原 resident 负责实际切换；主实例确认后网关再按同 blob 的冻结工具升级。此专项不操作资讯 worker、数据库、来源配置或模型预算，不扩大自动部署范围。

显式 `apply-ui` 只更新与当前 primary 同版本的网关静态产品；新版恢复包不获得资讯 worker、采编数据库或模型配置的写入与停止权限。工具版本和产品版本分别审核，不改变共享资讯路由。

网关退休等待和大摘要恢复不增加共享资讯worker的停止权限；Mac CI只使用临时自有子进程和无业务内容的临时journal，不连接资讯数据库或模型。

本轮Python映像兼容只修复网关PID识别，不扩展为资讯worker/数据库的停止权限，也不改变采集、推理、预算或共享内容。

网关安全更新会等待已接纳共享资讯HTTP请求优雅结束，不用空私有池证明替代HTTP排空；目标冻结期间共享资讯控制同样503。外部资讯worker、数据库和预算不在该操作员入口的停止或恢复范围。

研究正文读取的两个内部回调只在各用户现有 Web/DSH 与私有数据 key 范围工作，不读取共享资讯数据库、不触发资讯采集或模型预算，也不改变自主资讯的启停、来源配置与数据保全边界。

研究提交的幂等请求头透传仅作用于逐用户研究代理，不改变共享资讯路由、认证、数据库或采编预算。

研究pair容量显式上限扩展不改变共享资讯执行/数据库/worker；常驻本机选择3额外pair加原primary，不自动开启资讯采集或模型。共享资讯阅读本身不占研究pair槽位。

用户pair重启会复用其既有可信回调端口，不影响服务器共享资讯服务或worker生命周期；未知端口占用不触发其他用户/资讯实例停止。

常驻附接保持 primary 所有者原版 UI、静态资源与原 AIHOT 阅读 API 成对路由到旧实例；不会因登录网关部署切换其资讯内容或启动自主库/worker。新用户沿既有服务器共享只读资讯合同，未配置时明确显示未接入，采编管理仍仅管理员。资讯部署与真实模型预算验收继续独立。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

AI 资讯使用 `services/ai_news/vendor/aihot` 固定的原始 AIHOT Node API、worker 与 PostgreSQL
实现。Host 负责同源阅读、管理投影及明确的本机生命周期，不把 AI 资讯执行接入 DSH 研究循环。
产品没有 `aihot.news` 读取后备，也不会把旧网站的内容或示例报告作为本机采集结果。

## 默认状态与授权

未安装或未配置时，管理状态为 `not_configured`，阅读返回真实 HTTP 503；不启动进程、
连接数据库、读取 Keychain 或请求外部网站。默认模型、付费 X、微信公众号、Jina 及本地推理
均关闭。配置模型名称、预算或来源并不授予实际推理授权。真实模型验收与生产部署分别记录，
没有执行时保持 `NOT_RUN` / `productionDeployed: false`。

首次 `setup` 创建新的独立 PostgreSQL，必须显式授权；不连接 Hot 业务数据库、复用其卷或
修改它的运行状态。安装原引擎依赖也属于独立授权。CLI `--authorized` 仅表达操作者已获得的
授权，不把前端管理操作转换为数据库创建、恢复或部署许可。

## Host 接口

### 私网多用户权限与共享目录

多用户服务器在认证 gateway 内挂同一组 AI 阅读和管理路由，使用唯一共享 service。
服务 home 为 `server_root/shared`，实际资讯目录为 `server_root/shared/ai-news`，独立于
`server_root/users/<uuid>/research-web` 的 DSH、会话、文件与个人模型凭据。构造 bridge
不创建共享目录、不连接数据库、不读 Keychain，也不自动安装或启动 AI/DSH 进程；首次
共享库 setup 仍须操作员明确授权。没有配置时管理员看到 not_configured，成员阅读得到 503。

| 路径 | 权限 |
| --- | --- |
| 原 `/api/research/aihot/*` 阅读、正文、专题与图片 | 已登录成员 |
| `/api/research/ai-news/feeds/{kind}.xml` 六种 RSS | 已登录成员 |
| `GET /api/research/ai-news/status` | admin |
| `POST /api/research/ai-news/control` | admin |

未知 AI 子路由、未知 feed 和不适用 HTTP 方法直接拒绝，绝不转发到逐用户 Web/DSH 后端，
因此资讯阅读不占用研究实例槽。tenant profile 同时封禁所有 `/aihot` 和 `/ai-news` 路径，
即使调用者持有某个用户后端的实例 key，也不能借用户 Host 访问全局资讯。原单用户权限不变。

沿用既有 gateway 的精确 Host/Origin、Strict/HttpOnly Cookie 及页面账号绑定，不增加第二套
浏览器 CSRF 协议。控制请求必须匹配 `X-RWB-Page-User` 或 `rwb_user`；GET 如携带这些字段
也必须匹配当前账号。control 在 JSON 解析前流式限制 64 KiB，慢 body 结束后重新确认有效
账号和 admin；共享读取返回前再次检查撤销。账号切换、密码重置或停用不能让旧页面继续读取
或提交管理。浏览器 Cookie、Authorization、伪造的私有 Node/tenant key 不传入原 AIHOT 引擎；
原 Node admin session 与 CSRF 仍只由 Host 私有桥处理。

`create_ai_news_service(project, home, credentials=None)` 仅构造对象，不做 I/O。
`service.reader` 注入现有 `app.state.aihot`；原 `/api/research/aihot/*` 阅读、专题、分组、
日报/周报/月报、原文和图片路由保持原合同。传输改为私有回环 API，地址仅从本机私有配置取得，
浏览器不能传入目标地址。所有私有请求携带 `x-rwb-ai-news-token`；浏览器 Cookie、Authorization
与环境代理均不转发。重定向拒绝，JSON 解压后 2 MiB / 20 秒，LRU 64 项；端口或 token 变化
清空原缓存与图片映射。

正文仍经 `aihot_content.reading_tree` 转成白名单惰性节点，禁止脚本、事件、iframe、SVG、表单和
任意图片。图片仅接受本机引擎已签发的 `/api/img-proxy`，先登记 opaque key，再由 Host 读取；
4 并发 / 12 秒 / 4 MiB，只允许栅格 MIME，最多 4096 项映射，不跟随重定向。

管理使用 `GET /api/research/ai-news/status` 与 `POST /api/research/ai-news/control`，后者为
`{ "action": "source.list", "input": {} }`。沿用 Host 已有可信 origin 与认证边界，内部使用原始
AIHOT admin session/CSRF。动作仅允许：`source.create/update/detail/list/preview`、
`content.list/detail/visibility/override`、`runs`、`settings`、`models`、`audit`、`budget.update`、
`model.update`、`settings.contact-qr`。来源试抓只允许原引擎支持的免费 RSS、网页列表、JSON 列表，
付费或未配置能力明确拒绝。来源 URL 仍经过原引擎 SSRF 与逐跳重定向检查。
`model.enable`、任意设置透传、`source.fetch` 和生命周期操作不在浏览器白名单中。
`receipt.release` 必须提交准确 receipt ID、是否已计费和人工核对备注；`processing.requeue`
必须提交原分组及恢复理由。结果未知的付费请求仍待人工核对，不能用自动重试再发送。

RSS 同源出口为 `/api/research/ai-news/feeds/{kind}.xml`，kind 仅允许 selected、selected-full、
all、daily、weekly、monthly，分别读取原 `/feed.xml`、`/feed/full.xml`、`/feed/all.xml` 和
三种报告 feed。2 MiB / 20 秒限制及 token、禁代理、禁重定向继续生效；拒绝 DTD/ENTITY/XSL，
附件响应带独立禁止脚本 CSP。原私有 API 地址改写为公开 Host 及其模块阅读链接，不向读者泄露
私有服务端口。

Host 对管理响应递归脱敏 password/secret/token/API key/authorization/cookie 字段及本机路径。
嵌套 error/last_output 等字符串中的 file URI、macOS/Linux 绝对路径和 Windows drive 路径
也会替换；完整公开 HTTP(S) publisher URL 保留，不能只按字段名称判断路径泄漏。
控制输入上限 64 KiB，未知字段和未知动作拒绝；错误只返回稳定代码，不包含子进程输出、配置、
秘密或正文。日志通过项目设施进入 `logs/`。

## 本机生命周期

`AiNewsManager(project, home, credentials)` 提供 `setup/start/stop/status/doctor/backup/restore`。
凭据后端复用项目 get_password/set_password 合同，允许延迟 factory，仅在显式 setup 访问。
随机 token、数据库、admin、session 与 image 密钥保存为本机私有 600 文件；数据库密码仅通过
只读文件挂入独立容器，不写入 argv、镜像或 Git。`home/ai-news/` 独立于 `home/hot/`。

本机 CLI 入口 `run_ai_news(argv, project, home, credentials=None)` 支持动作与 `--json`、
`--data-home`、`--file`；setup/restore 另需 `--authorized`。不要对真实业务目录试运行。
测试可显式构造 `database_name="rwb_ai_news_test"`，不会改变正式数据库名。

生命周期使用现有 `LifecycleLock` 排他租约；PostgreSQL 创建/启动使用现有 Docker operation lock，
只读获取 Docker VM 总内存和全部运行容器的显式 Memory。未知/无限额容器或预算不足时拒绝。
新容器限制 768 MiB、1 CPU、128 PID，至少为其他宿主活动保留 1 GiB；不扩大 Docker VM。
资源保存 instance、project、purpose、lifetime 与可选 `RWB_DELIVERY_TASK_ID` 标签。

容器镜像使用项目已固定的 PostgreSQL digest，不自动拉取镜像；必须校验容器 ID、instance 标签、
数据卷、只读 secret 挂载及仅 `127.0.0.1` 端口。已存在但身份不符的同名对象拒绝接管。
API/worker PID 同时绑定进程启动时间和完整命令指纹，PID 重用拒绝停止。启动须通过私有健康
检查并确认 worker 存活；同步完成 stage 后再启动两进程。每次 Popen 立即登记本次句柄；指纹、
持久化或健康检查失败时，通过仍持有的本次子进程句柄 terminate/wait 清理，恢复停止则重新
核验持久化指纹。动态进程调度状态不属于身份，僵尸视为停止。进程失效显示 degraded，
当前显式生命周期没有后台自动重启 watchdog，也未安装登录常驻控制器。

POSIX migrate/seed/stage 有限命令使用独立 session/process group；120 秒超时后，在仍持有未回收
Popen 子进程的情况下核验本次 PGID/SID 和组内所有存活成员的 session，先 TERM，有界等待后
必要时 KILL，再回收 launcher。迁移孙进程不会越过生命周期 lease 留到下一次重试。身份核验或
清理失败则持久化 command-recovery.json，状态 BLOCKED，后续生命周期拒绝自动重试，等待
人工核对；不向未知 process group 发送信号。Windows 本机进程树合同仍未验证。

首次 setup 在写 identity 前持久化阶段 journal；身份、secret、database、migrate、seed、complete
分别保留进度。凭据、资源准入或迁移失败后，仅相同 project/home/instance/database 的未完成
事务可以显式重入；既有 secret 必须与凭据后端一致，未知身份或已完成事务拒绝覆盖。重入使用
原迁移和 seed 的幂等性，私有 JSON 替换为 fsync 后的原子发布。状态如实显示 setup_incomplete。

status/doctor 不创建目录、锁、配置或容器，不连接 DB。doctor 纯文件核验固定 commit、MIT/origin、
完整 652 个上游文件集合及逐文件 SHA-256；检查 npm lock v3、安装锁与 fastify/postgres/pg-boss/zod
包版本一致，分别返回 pinIntegrity、dependenciesInstalled、upstreamFiles、upstreamCommit。
全新未配置状态不访问凭据后端或 secret 文件，也不执行子进程。静态检查不能替代迁移、worker、
网络或模型验收；modelAcceptance 保持 NOT_RUN。stop 不删除数据卷。

备份使用独立容器内 `pg_dump -Fc`，私有 archive + SHA-256 manifest，不包含秘密文件。
恢复只面向已验证的本任务数据库，要求明确授权且 API/worker 停止，先核验 manifest 和 hash，
再在同一 owned 容器内新建唯一恢复库，以 `pg_restore --single-transaction --exit-on-error`
完整恢复。恢复成功后在独立 postgres 连接内，以单事务 rename 切换两个已停止的数据库，
原数据库保留为 previous 库。原 pg-boss 分区约束不使用不兼容的 pg_restore --clean 删除路径。
拒绝活动连接，不终止后端；恢复失败不切换原数据库。持久化 restore journal 记录恢复与切换阶段，
切换结果未知时保留人工核对状态。失败归档与恢复临时库保留并报错，不伪称成功；保留原卷、
其他服务与不明对象。恢复不自动删除原库或归档。

## 测试资源退休

未来 `rwb_ai_news_test` 专属容器和卷必须带 `RWB_DELIVERY_TASK_ID` 归属，lifetime 为 temporary；
正式数据库仍为 persistent。已有对象的标签不改写，不能把名称、停止状态或新标签作为退休证明。
本次早期创建的独立测试 PG 标签为 persistent，须按已保存的 instance/container ID/volume/只读
secret 挂载/loopback port/任务标签逐项复核后，才能显式按任务测试资源退休。

收尾顺序为：停止本任务预览及 Node API/worker，确认无进行中任务；在同一 lifecycle/operation
锁内核对精确身份；保存最终测试库备份及 manifest，并在另一个本任务隔离恢复库完成还原和
必要行数/迁移/原件核验；归档报告、日志与恢复证明；随后仅停止并删除本任务已核验的精确
container ID 和已解除引用的精确 volume。测试目录内 staged 引擎及随机 secret export 在归档
证明并确认无占用后退休，不将 secret 复制到公开报告。任何归属、引用、恢复或占用不明保持
blocked。早期通过的备份恢复只证明那个时间点，不能替代结束时的新快照。正式 Hot 数据、
其他运行容器、用户凭据、业务卷和未知对象始终保护。

## 验证边界

`test_ai_news_host.py` 覆盖无配置零副作用、固定回环地址、私有 token、链接与权限拒绝、授权门、
环境秘密剥离、PID 重用、管理白名单与递归脱敏。`test_aihot.py` 覆盖同源阅读和 inert HTML、
身份、缓存、限流、图片与大小边界。Mock 网络测试不证明真实站点、原引擎、数据库或模型可用。
实际原引擎/PG/安装验收与未运行的平台分别保存在本任务 `.ai/reports`，不宣称 Windows/Linux
原生支持或生产部署已完成。

主题大事记通过原ServerModule扩展读取自主库当前精选证据，最多80条并逐条复核撤回、修订与主题归属；事件发生、发布和本机收录日期分别显示，不知道就留空。没有历史导入、模型补史或虚构时间。

公开 `rwb ai-news setup` 在接触Keychain前切换到已验证归属的项目Python环境，依赖来自公开安装锁而非宿主全局包；缺失/不可用环境失败关闭。status/doctor仍为只读stdlib快路径，不要求凭据或可用venv。

模型profile设置仅影响Research Runtime新研究默认连接和显式锁定研究日程，不替换AI资讯独立采编引擎、供应商预算或付费授权。服务器模式的新保存/激活路由继续只允许官方上游，不能经设置绕过租户上游限制。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

## 2026-10-23：长期研究档案与机会预警

`#/intel/signals` 是个人档案的确定性研究线索视图，复用当前账户材料与原 Automation；它不新增 AI 资讯采集／模型流程、Hot PostgreSQL、频道或共享内容库。跟踪默认关闭，当前仅对已归档A股材料重查，新增／变化／明确解除才产生通知事件，无变化静默；外部频道继续按原配置和授权，本轮不发送。私网多用户新增的是个人 SQLite／pin 的保全覆盖，原服务拓扑保持；详见[扫描与持续跟踪](research-web-dossier-scans.md)，离线线索不提升资讯或研究质量。


2026-10-23：v7固定部署沿原私网认证、AttachedPool和独立资讯路由；不触发资讯同步、模型、秘密处理或账号迁移，原内容和所有权保持。



档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。

今日发现组合固定Native部署复用既有v4操作员、BirthFence与全账号索引/档案/模型保全，新增closed profile及同一idle内离线零后台任务门；不改变本模块既有运行节点、HTTP/数据schema、Docker/平台执行职责或DSH质量判据。新mode每次首次/恢复均拒绝启用自动化/周报日程、活动或未知执行，不通过启动账号后端取得空闲证明。Mac本机、操作员CI与实际切换/认证页面分别取证，Windows/Linux产品状态保持未执行；详见research-web-gateway-upgrade.md的今日发现组合固定部署。

本轮最终仅交付已核实CJPY股票报价单位传播及对应回归；不新增Native部署模式。未合入、未上线的V10草稿从最终diff撤下，旧提交和CI按原身份留存，统一恢复与新组合部署由独立受审流程负责。


## 专业协作接入边界（2026-10-28）

固定specialist-control回调加入已有租户callback名单，沿账号独立Host/Store/DSH与私有密钥；普通用户不能伪造原生终态，网关和账号根隔离拓扑保持。

研究包与自有方法的固定 `pack-completion` 内部回调同样在租户后端通过 DataHub 密钥鉴权，
再由原业务路由核对执行、会话、证据和幂等身份；预检通过不能代替真实完成。此修复不接通
AI资讯采编、新闻来源或额外模型预算，账号根与网关隔离保持原合同。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

仅服务模式调整逐账户 Web 启动方式。私网全局资讯库仍由网关独立提供，只有既有授权可操作共享资讯。

隔离 WeKnora OAuth 只挂载到研究资料的 MCP 接口，授权不涵盖共享资讯能力。

常驻仅服务模式下主账号与其他账号统一经网关共享资讯视图；原模式继续使用原主账号读取路径。

资讯普通研究交接可进入 AlphaDesk 问答。原资讯引擎与正文采集仍按各自的运行合同管理。

## 团队项目交接

共享阅读权限不授予团队事项接手权。资讯引用须由可信目录明确发布，接手时仍要检查当前来源权限。

> **2026-12-25 V3-M1 去内置化**：`multiuser/gateway.py` 与 `multiuser/runtime.py` 收敛为单 Web 子进程托管，AI 资讯与 `aihot_remote` 远端链路零回归。
