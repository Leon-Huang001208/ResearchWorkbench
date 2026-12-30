# Mac mini Docker 开发与独立部署

迁移预检只可核对当前进程可见且已获准读取的副本。对宿主路径使用宿主 CLI，保留容器和卷的现有挂载范围。

Mac mini Native 的 `resident_gateway_owner_unverified` 与跨重启 `rwb resident recover` 的 APFS `st_dev` 刷新只涉及本机常驻控制器，不改变 Docker 服务、镜像、卷或容器恢复流程。排查时保留现有 Docker 服务与数据卷，容器重建无法解除原生网关的归属校验。

> **2026-12-31 镜像 Python 闭包同步（Phase C）**：`Dockerfile` 的 `core/` 最小拷贝行补入纯标准库 L0 注册表模块 `core/asset_registry.py`，与 `core/lake_common.py` 一并保持最终镜像导入闭包完整，不改变基础镜像、依赖、端口、数据卷或运行拓扑。

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"Dockerfile 仅向既有 core/ 拷贝列表补入纯标准库模块 core/asset_registry.py 以保持最终镜像导入闭包完整，不改变镜像拓扑、依赖或运行时配置。","diagrams":[]} -->

> **2026-12-30 镜像 Python 闭包同步**：`Dockerfile` 的 `core/` 最小拷贝行补入纯标准库共享模块 `core/lake_common.py`，不改变基础镜像、依赖、端口、数据卷或运行拓扑。

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"Dockerfile 仅向既有 core/ 拷贝列表补入纯标准库模块 core/lake_common.py 以保持最终镜像导入闭包完整，不改变镜像拓扑、依赖或运行时配置。","diagrams":[]} -->

> **2026-12-17 兼容说明**：`scripts/setup_web.py` 新增的 `--pip-index-url` 仅限 Native 安装使用，Docker 模式显式返回 `docker_pip_index_url_unsupported`，不改变 Docker 镜像、卷或构建链。

附接 MCP 保全的围栏内前版复核属于既有 Native 联合操作员，不增加 Docker 部署模式。
它限定五个保全模式的 forward／preparing 恢复并排除完成后回滚；本次源码前移不启动、
停止或重建容器，不调整镜像、卷、网络、内存或 builder。Docker 和 Native 的真实运行验收
继续分别留证，见[操作员范围](research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

本地知识库使用原 WeKnora 标准实例及固定镜像、卷和网络，原生 Ollama 经未发布的内部 Embedding 转发接入。RWB 的 `apply-local-knowledge` 只更新已登记的 Native 主实例与附接网关并持久绑定私网 HTTPS origin；Docker 服务恢复、TXT 兼容挂载和回滚配置分别保留，不因 Native 源码回滚清空知识库资料。

Native 的固定私网路由核验识别9443到现有 WeKnora 前端18181，以及可选8443到既有SuperAgent8097。
该检查只读取 Serve 状态，不修改容器、网络、镜像或卷，也不为通过预检停掉其他项目入口。
Docker 恢复、Native 切换和各服务业务验收仍分别留证。

FinGPT 完成切换后的双入口回滚属于 macOS Native 联合事务。Docker 仍按已登记的镜像 ID、实例配置和独立回滚流程执行。

上线后工作树退役目前由受管 Native 验收触发，作用范围为已登记的 Git 工作树。Docker 上线验收尚未接入此入口，镜像、容器、卷和构建缓存继续由各自的受管流程处理。

FinGPT 容器使用 Host 的读源分页合同。验收时可按同一来源 ID 逐页复原冻结正文并核对 SHA-256。

策略验证的 `apply-strategy-validation` 只切换已安装的 Native 主实例和附接网关。Docker 环境仍从相应版本构建镜像。

Radar 修复的固定升级配置用于已接受的 Native 主实例和附着网关。Docker 镜像的构建、保全及回滚沿各自流程。

Research Bot 的 `apply-research-bot` 作用于已接受的 Mac Native 主实例和附着网关。Docker 镜像和容器仍走各自的构建、数据保全和升级流程。

APFS 卷身份修复用于 macOS Native 登录作业。Docker 继续按容器和挂载模式核验状态，Docker 原有数据卷不参与设备号重绑。

逐日市场本轮验收落在已授权Mac Native；外置开发工作区不搬移Docker数据盘，不操作其他容器。

市场V2的Git切换预算只适用于已授权Mac Native事务，不切换Docker、改其他容器或扩大资源清理范围。

私网明确动作后继补丁只针对当前Native常驻，不切换Docker产品或停止其他服务；
双运行时互斥、三锁、保全恢复及受管缓存预算不变，通用CI不替代Docker实机证据。

三地综合总览的 `apply-market-live` 是固定5ff→a2ee产品的 Native 维护 profile，不切换
Docker 镜像或卷。仍遵守原双运行时互斥、三锁、BirthFence和保全恢复；采集日程与
入站 MCP 保持关闭。Mac Docker、Windows/Linux 产品证据不由 Native 切换代替。

统一导航 apply-navigation-ui 是macOS Native联合维护，沿原v4而非Docker构建／部署；不启动、重建或重启Docker服务，不认定Docker产品已验收。项目通用Ubuntu CI仍是仓库门，与Linux/Docker产品真机证据分开。

## 事件研究固定部署的 Native 范围（2026-11-05）

`apply-events`／`reviewed-event-research-v1` 只扩展既有 macOS Native 操作员，将事件时间线、日历效应与六维研究评分组合纳入固定部署。它不构建或切换 Docker 镜像，不操作容器、业务卷或构建器；本章的双运行时互斥、资源锁及 20 GiB 缓存预算继续适用。Native 事务沿原三锁、BirthFence、全账号业务保全和恢复运行，采集日程必须保持关闭。

新操作员最终候选仍须完成原三项 CI、同候选 Mac 干净安装及真实切换验收；共享 Python 合同和 Native 空闲见证不认证 Docker 产品。固定版本和失败恢复见[事件部署合同](research-web-gateway-upgrade.md)。

## 事件研究候选的运行与保全边界（2026-11-04）

事件时间线、日历研究和市场研究评分新增于既有 Host，个人事件 SQLite、原件及资格对账标记随账户业务根保全；Native／Docker 仍复用原产品协议与互斥写入规则，没有新增容器角色、端口、数据库服务或研究引擎。来源采集只复用原 Automation 心跳，构造和页面读取不启用计划。

本轮没有执行 Docker 镜像构建、容器业务闭环或常驻切换；源码与离线结果不替代 Docker 验收，现有资源锁、20 GiB 预算和未知资源保护继续适用。新增模块及实际缺口见[事件与日历研究合同](research-web-event-research.md)。

## 构建缓存与测试临时根分界（2026-10-31）

本轮只调整本机 pytest 根及 Git 交付日志的证据留存；不触碰 Docker 运行容器、业务卷、镜像或 BuildKit 原件。测试根通过外部 JUnit 后可立即回收，Docker 对象仍经 `rwb-docker` 操作锁、租约和现有 20 GiB 受管缓存预算。磁盘准入读取宿主 `df`，不得把旧夹具的 `du` 总量或逻辑镜像大小算作实际可用空间；Docker 业务验收与用户要求的容器运行方式另行验证。见[留存规则](research-web-storage-retention.md)。

## Native successor 与容器资源隔离（2026-10-31）

固定 90e 的 v5 handoff、小型恢复 pyz 和显式 fresh retry 只作用于既有 macOS Native 操作员；不创建镜像、容器、卷、Docker job 或第二执行引擎，也不改变本章构建器预算、资源锁和恢复验证规则。Native 的三锁＋lease＋DB EX／spawn 未知保护不能用容器健康代替，Ubuntu 通用单测也不是 Linux／Docker 产品物理证据。

当前保全对象仍是原 15 账号及其模型／业务数据；后续 admin＋新 test 的账号清理不授权清理同名 Docker 资源，须在本事务终态后另行确认归属。Native 交接与部署证据边界见[successor handoff](research-web-trial-successor-handoff.md)。

## Native 历史试验退役边界（2026-10-30）

新 `apply-trial-retirement` 仅扩展既有 macOS Native 操作员，固定 b800e503 → db2ae9a4 产品及独立受审执行器；不新增 Docker 操作、镜像、服务或部署引擎，也不改变本章容器资源预算与保护规则。原三锁、BirthFence、保全和恢复仍须满足。

用户明确授权的历史试验／Wind UNKNOWN 丢弃只改变该封闭模式的旧试验否决，不授予普通重启、未知进程停止或 Docker 业务资源清理权限。Mac Native 实际切换及认证验收仍需单独证据，详见[试验退役合同](research-web-trial-discard.md)。

2026-10-27资源回收兼容修复仅统一可信源码重编译结果与标准库`py_compile`的字节码编码上下文，编码时显式保留可信code额外引用，不读取执行待清理缓存。原任务登记、占用检查、源码跟踪、头部及逐字节验证、最终清单竞争检查保持；编码器不可用时拒绝回收。该纯文件资格修复不启动Docker、不清理卷／镜像／构建器，不改变20GiB缓存治理或双运行时选择。

全市场广度组合的apply-market-breadth只走既有Mac Native主服务/网关事务，不新增Docker镜像、容器、卷或daemon权限。构建缓存仍沿两受管构建器合计20GiB及原操作锁治理；本mode不重置Docker，也不据停止状态清理未知资源。

admission-v2只调整Mac Native维护事务内部顺序，不启动/更新Docker服务、卷、构建器或缓存。真实Primary/Host/Native/其它账号门保持，Mac通用Ubuntu CI不宣称Linux/Docker产品原生验收。

华安提交修复的 apply-etf-weekly-admission 仍只处理 Mac Native。旧等待处置与代码切换采用原维护锁和完整活动检查，不触碰 Docker 服务、业务卷、构建缓存或 20GiB 预算；其它平台继续由对应设备验收。

全市场 `reviewed-market-preview-v1` 是现有Mac Native操作员的封闭身份，不更新Docker运行服务、业务卷、构建器登记或缓存策略。原version4锁、BirthFence、全账号保全和回滚保持；不会从Mac派发Windows/Linux产品验收。

资产V9的CI reader容量修复仅用于Mac Native更新；8MB压缩/16MB单job/64MB总展开日志限制与Docker业务卷、构建器和20GiB缓存预算无关，不触发Docker产品发布。

资产V8仅负责Mac Native固定更新，复用原私有池忙碌拒绝和维护锁，不改变Docker镜像、卷、构建器或20GiB缓存预算。没有Docker产品构建/发布，也不认证Windows/Linux原生支持。

历史周报验收仍在主管理员绑定Native Host和唯一DSH运行，不创建Docker替代引擎、镜像、卷或构建器。原运行准入、私有池空闲及部署保全保持；历史文件交付不提升Docker产品或其他平台支持状态。

华安 v2 仍为Mac Native固定升级；Docker镜像、卷、构建器不变，private-pool忙碌或未知仍阻断，不创建替代执行后端。Windows/Linux原生及Docker产品验收不由该配置认证。

`apply-etf-weekly`仅复用原Mac Native联合升级事务；Docker镜像、Compose、业务卷与构建器不变。原private-pool忙碌或未知仍拒绝切换，不为周报创建替代后端或绕过容量；没有Docker产品验收或部署声明，Windows/Linux交对应真机。

2026-10-23：终端`reviewed-market-terminal-v1`是Mac Native封闭部署profile，Docker镜像、Compose、业务卷、容量锁及双运行时选择不变。原version4保全／恢复复用，不操作构建器或生产数据库；本机操作员和同候选Mac安装不构成Docker产品证据，本轮Docker产品层保持NOT_RUN。固定候选及待验证状态见[部署合同](research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)。

2026-10-23：市场限价/昨日/历史仅新增Mac Native固定apply-market-history身份，原Docker镜像、Compose、卷、资源锁和双运行时选择不变；不将Mac源码/安装/认证页面作为Docker产品验收，本轮Docker层NOT_RUN。 见[部署合同](research-web-gateway-upgrade.md#市场限价与历史固定部署2026-10-23)。

资产v5大索引修复仅影响Native操作员verify_primary的v5业务读取绑定，不改Docker镜像、Compose、卷、资源治理或双运行时选择。64 MiB是既有业务索引边界，元数据保持1 MB；没有Docker容量或持久格式扩展。Native停机前拒绝、本机回归和PR187文档门修补均不认证Docker产品验收，本轮Docker／Linux执行保持未运行状态。

2026-10-22资产交互v5仅是现有macOS Native常驻的封闭部署身份（旧51f09、产品PR185 merge9bc4）；Docker镜像、Compose、卷、双运行时选择与资源生命周期均无变化，不将Native profile或产品三CI作为Docker构建／健康／持久化证据。本轮不触发Docker执行或Linux产品dispatch，相关未执行状态保留；原version4保全／恢复与同候选Mac安装要求见[部署合同](research-web-gateway-upgrade.md#资产交互与数据-v5-2026-10-22)。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 无新服务、HTTP、持久格式或依赖；现有图及 API Atlas 准确，不重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

2026-10-22 v4仍只覆盖原macOS Native主实例/网关，固定旧5495与PR180产品`9b436613aad9136f4959c992c89dd72fc7354ed5`，不构建或切换Docker镜像/卷/网络/缓存，不新增节点。产品已合并及其三CI不认证v4最终候选或Docker产品；旧v3正式恢复也分别留证。原version4锁/恢复/保全、旧profiles、依赖/CI及图保持，未执行Docker产品层仍NOT_RUN。

2026-10-22 Wind工作区v3封闭部署profile仅服务现有macOS Native主实例/网关，固定旧5495和产品a0ff3ae2，复用原v4锁/恢复/保全；本轮不构建或更新Docker镜像、容器、业务卷、网络和缓存，不新增依赖/端口/节点。产品原证据与profile候选CI分别记录，Native实际切换不充当Docker产品验收，未执行层保持NOT_RUN；当前架构图无需修改。

2026-10-22 Wind历史任务、固定复权和账号偏好位于既有Host与账号数据根，不增容器、端口、卷或数据库；原始块/因子使用当前实例私有控制目录。CJPY真实Future未退出及历史任务未终态时禁止把实例当空闲。Native预检和Mac安装证据不替代Docker内厂商授权、构建或健康检查；本轮未执行的Docker产品层保持NOT_RUN，资源归属与回收保护不变。

资产观察 `apply-assets-v2` 仅为 macOS Native 显式联合升级增加固定旧版／产品身份，不操作 Docker 镜像、容器、业务卷、网络或构建缓存。原容量、归属及活动保护保持；Native 本地、CI 或实际切换不充当 Docker 产品验收，未执行项继续 NOT_RUN。

AF指标区新增的固定本地ECharts／Chart.js属于现有Web静态包，不新增容器、端口、卷、网络或数据库；Docker部署与容量／归属保护保持。wheel静态资源核对不能替代真实Docker构建与健康证据，未执行Docker产品验收仍为NOT_RUN，Native／Mac安装结果不互相冒充。

本轮CI大日志下载预算修正只服务既有macOS Native显式部署；不改Docker部署、构建缓存、网络或卷。原全部资格检查保留，本机操作员仅有界等待120秒读取CI日志，非Docker验收证据。

资产观察 apply-assets 仅更新已审 macOS Native 主实例和网关，不切换 Docker 镜像、容器或业务卷；Docker 活动、容量和未知资源保护保持，不能把该部署当作 Docker 验收。

联合升级的独立 Git 仓库身份修补只适用于 Native 发布目录；不改 Docker 源码挂载、镜像、卷或容量保护，仍不构成 Docker 产品升级验证。

PR168 五个导航文件的显式联合交付仍仅针对 macOS Native 主实例/网关；精确 UI 身份不授予 Docker 切换、数据库或构建器维护权限。

模型服务商 v4 联合升级仅适用于当前受审 macOS Native 常驻主实例及网关，不操作 Docker 引擎、容器、卷或容量队列；Docker 活动和未知资源继续保留，不把 Native 部署测试当作 Docker 升级验收。

本轮FinGPT三组比较只在macOS隔离Native实例执行，不调整Docker服务、VM或生产数据。资源收尾仅在既有锁与任务证明下认领重新生成的匹配源码字节码或空目录；未知目录和正在运行的构建仍阻止回收。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

私网邀请制多用户的 `rwb server` 首版只运行 macOS Native，不装入本页 Docker 管理链，也不复用 dev/stage/prod 卷、身份账本或 Native 个人数据。Docker 原单用户安装/健康/凭据合同保留；本轮账号或隔离测试不认证 Docker 多用户与 Linux 原生支持。服务器使用方式及同 UID 信任限制见[安装指南](research-web-installation.md#私网邀请制多用户macos-native)。

Host元数据专项入口仅限已安装resident的macOS Native固定生产根；不切换Native/Docker、不接管容器、镜像、卷或其他部署。Docker及其他平台的安装/健康合同继续独立验收，不能把本次macOS专项当作Docker升级许可。

固定 DSH 查询升级同时适用于容器安装合同，但本轮只执行 macOS Native 候选；Docker/Linux 产品验收留给对应设备，不能将 Native 通过标为容器通过。旧源日志不迁移，部分搜索计数仅用于真实覆盖说明。

resident仅适用于已明确安装的macOS Native，不管理Docker容器、镜像、卷或Docker模式；
发现模式/归属不符时保留blocked，不跨模式启动第二实例。


Hot schema21的周期Word报告在既有容器产品Python中做单次投影，产物/回执存同一PG，
不启动额外常驻服务、DSH研究或外发。切换后只读同一已保存报告，旧租约拒绝晚到完成。
当前源修复后须重建候选并重验；旧image与全部卷保留，不以旧821d镜像认证新源。

共享控制器类型维护保留 manifest/镜像归属、pipe清理、目录身份与回滚顺序。
候选 Native 预览使用独立目录和38188/33181，不修改 Docker 实例或日常服务；
此预览及离线控制器测试不替代 Linux exact-SHA Docker CI 与 Mac Docker Desktop 真机验收。

2026-10-14当前Hot源候选7010a2bd4整镜像sha256:7800f8dd…已实际build/up/Doctor/日期详情及MD/DOCX读取通过。原PG Docker100→暂停101→Native102→暂停103，旧Docker身份拒绝；三源成功，DeepMind connection_reset真实保留。模型为hot_dsh_native_platform_required、付费新增0。旧镜像/五卷/dev原容器镜像卷保留。连接使用验收专用本地TCP relay，不认证生产外部TLS；后续master集成与最终候选MacCI仍待执行。

日期字段只扩展schema20事件JSON和既有纠错回执，最终Docker镜像必须包含Node/Host/MD及DOCX的精度支持。当前Native原PG/组件页面已验日期及MD/DOCX；旧b364镜像不能认证新日期，五卷/旧镜像保持。

Hot同源next分页逻辑由Native/Docker共用，schema仍20，三页/整轮25秒边界不扩大容器资源。当前源码分页切片尚未构建新镜像；旧Docker运行证据不认证本改动。

来源控制权限和目录绑定在Hot PG投影中读出，不由容器running/healthy推断。旧镜像缺该字段时新界面显示未核验，不自动授予权限或激活。当前来源页面与Doctor有Native组件证据，新模块/权限提示的完整Docker镜像仍待验收。

来源catalog激活属于Hot签名controller业务操作，沿已登记数据库执行，不由Docker管理员直接改业务表。新版本先停止Hot并setup更新最小列权限；不能靠复制Native vendor Key或直接SQL升级来源。当前Native四源实采、OpenAI/Fed双轮排空有证据，新字段的Docker镜像与外部TLS路径仍需单独验收。

停止的历史candidate可能已经登记model_key卷，但其原容器仍为未启用AES的四挂载镜像。普通status/up/stop继续拒绝缺密钥挂载；显式`stage candidate replace-image --image sha256:…`仅在原身份/projection/资源/网络/限额一致、容器created/exited、账本ready、旧镜像无模型加密标签/模型环境且精确四挂载时允许替换。新镜像仍须AES标签；保留全部五卷和previous_image，不回退或重建密钥。其他不匹配拒绝。此兼容修复的26项本地测试不代替实际运行与模式切换验收。

关注与周期简报共用同一逻辑Hot PostgreSQL和现有worker/队列；更换运行模式不另建关注或计划库。停止worker后周期触发暂停，重启只处理一个保存的到期窗口并记录跳过周期数。schema20的最终Docker镜像/运行还未认证，旧24060ee3组件证据不升级为此候选通过；旧镜像和五个卷继续保留。

Hot 在 guest 内用 `/proc` 的启动时点、UID、boot ID 和精确 argv 识别进程，双读拒绝
PID 复用或读取间身份变化；僵尸/消失进程可识别，活跃 PID 的缺失字段拒绝。
镜像无需新增 `ps` 依赖。启动后的宿主状态保存/核对失败时，先 SIGTERM 让 worker
暂停自己拥有的 PG 代次，超时再强制退出；不把强退当作数据库已暂停的证明。

Docker Engine 可把未设置的 `HostConfig.Dns` 从 `null` 表示为 `[]`；受管身份投影
仅把这两个默认表示规范化为同一空列表。显式 DNS、镜像、挂载、内存、认证与其他
授权字段仍精确比较，任何真实变更继续拒绝；不改写既有账本。

Hot 镜像增加独立 Node 构建层，按组件锁文件安装生产依赖并显式复制源码与迁移。
容器 Web 启动的 Hot 进程继承 Supervisor 的 Web 角色；日志写可写数据目录 `hot/logs/`。
外部 PG 的连接配置与凭据由本实例管理，不挂载 Docker socket，不复制 Native 模型秘密。
Docker 模型尚无已验证装配路径，保留 `blocked_model`；构建成功不能替代真实采集/切换验收。

Hot正式执行和零重试准备沿同一Host/DSH通道；本轮仅macOS源码/临时PG验证。
Docker真实worker、模型策略、联合恢复及模式切换未验收，不据本轮测试提升容器状态。

Hot流桥复用同一overlay/私有Host通道，本轮只有macOS离线SDK和协议证据。
Docker模型许可、真实worker/模式切换仍NOT_RUN，不以合成流回执认证容器可用。

Hot 研究交接新增 schema16 的持久运行映射和 DataHub 冻结副本发布。当前本地
Node/PG/HTTP 组合回归使用模拟 native 会话回执，不是 Docker 产品验收；生产原库
仍保持 schema15 与暂停状态。Mac Docker 的真实 Hot worker、采集、共享数据库模式
切换及联合恢复仍需独立完成，不借用开发 PostgreSQL 容器或 Native 结果认证。

持久文本验收预算必须显式配置并绑定受管 AES 身份；本轮不初始化真实账本、不恢复过期授权、不修改 dev/stage/prod 实例。身份校验本身不证明环境角色，未来真实验收必须另选独立候选实例。

2026-10-14 Claw 门禁复现了 RuntimeMode 共享祖先目录受无关同级活动影响的误拒绝。初始身份比较与既有后置契约对齐，私有 install 父目录、记录所有权及 no-follow 校验保持严格；相关 RuntimeMode/Docker 控制器测试通过。该条是代码与本机回归证据，不代表新 Docker 镜像、容器真机或 Linux dispatch 已验收。

G0/G1 的入口是 `rwb-docker`（亦可用 `./rwb docker`）。管理员在 mini 的受控终端执行，
原有命令的宿主只使用 POSIX shell 与 Docker CLI/Engine/buildx；Python、Node、Git、编译器及测试工具
在镜像中。当前仅交付 Mac Docker Desktop arm64 的基座，实际验收见任务报告。
Native、Windows cmd 和 `python scripts/setup_web.py` 保留 legacy 单实例合同与独立账本。
不要混用两套管理器、共享它们的业务数据或复制 Native PID/auth/Keychain。

## 从干净 checkout 建立环境

在 mini 的终端进入对应短期分支/worktree；开发容器挂载执行入口所在的 worktree。
无宿主 Python/Node 前置条件，首次构建需联网下载既有锁定依赖及项目已有 dev 工具。

```sh
./rwb-docker bootstrap
./rwb-docker build
./rwb-docker dev task register
./rwb-docker dev task up
./rwb-docker dev task exec -- python -m pytest tests/research_web/test_docker_manager.py --confcutdir=tests/research_web -q
./rwb-docker dev task exec -- node --test tests/javascript/docker_runtime_contract.test.mjs
./rwb-docker stage candidate register --port 18088
./rwb-docker stage candidate up
./rwb-docker stage candidate doctor
./rwb-docker stage candidate stop
./rwb-docker dev task rebuild
```

单步 stage 首装也可用：

```sh
./setup-web.sh --runtime docker --environment stage --instance candidate --web-port 18088
```

`register` 登记新实例；同目标重复登记核验后保留原固定镜像，冲突 image/port/worktree 拒绝。
后续 `up/status/doctor/stop` 使用原登记。
`build` 创建新的候选与开发镜像，不改变任何已登记镜像；重新运行 build 使用 BuildKit 缓存。
新开发镜像使用 `rwb-development:development`，构建成功后把该标签解析为完整镜像 ID 再写入
`dev.image`。已登记实例依旧使用它们的完整镜像 ID。旧开发标签的清理沿受管镜像引用检查，
保留现有实例和回滚所需的镜像。候选和控制镜像继续使用各自的 G0/G1 接口。
正式运行和回滚的角色由实际部署及回滚账本确认。Mac Native 主实例没有正式 Docker 镜像。
`register --image sha256:…` 只接受本 daemon 内存在的不可变 Linux arm64 image ID。
image ID 是本地内容身份，尚不等于发布到 registry 的 manifest digest；G2 实施 digest 提升/回退。
`rebuild` 只适用于 dev，精确删除已认证的开发容器并从同一登记镜像重建，保留源码与四个卷。
开发工具更新后，显式 `dev task rebuild --image sha256:…` 验证新开发镜像身份并记录旧image；
stage/prod无此更新捷径。`dev task stop` 后可 `dev task cleanup`：仅移除所属停止开发容器，
退休该预留以便新task/worktree使用3GiB池，保留四卷与账本；同目标 `register` 重新准入激活。
不提供全局 prune、批量停止、清空数据或生产迁移。停止正在执行的研究会中断任务；G1 无任务排空协议。
重复构建后，候选可显式 `stage candidate stop` → `stage candidate replace-image --image sha256:…`
→ `stage candidate up`；核验旧目标及新固定镜像，保留四卷和上一image。只更新已停止stage，
不提升prod、不实施registry digest发布或数据迁移；生产提升/回退由G2另交付。

MacBook 经已配置的受控 SSH/远程编辑器连接 mini，代码和工作进程必须实际位于 mini。
例如在 MacBook 执行 `ssh <mini-private-host>`，再进入 mini worktree 运行上列命令。
不要挂载 MacBook 源码经文件同步到 mini；代码交换继续使用 GitHub 与短期分支。
此说明不表示已配置/验收 SSH、VPN 或关闭 MacBook 后的常驻恢复；G5 逐项实测。

## 环境、数据和管理权限

| 目标 | 源码 | 内存硬上限 | 端口 | 数据/凭据/日志/cache/网络 |
| --- | --- | --- | --- | --- |
| dev TASK | 对应 worktree 可写 bind；Git common dir 单独挂载 | 全部 dev 预留合计 3GiB | 默认不发布 | `rwb-dev-TASK-管理根指纹-*` |
| stage INSTANCE | 固定候选 image ID，源码在镜像内 | 合计 2GiB | 显式独立回环端口 | `rwb-stage-INSTANCE-管理根指纹-*` |
| prod INSTANCE | 固定验收 image ID，源码在镜像内 | 默认每实例 2GiB；总池 6GiB | 显式独立回环端口 | `rwb-prod-INSTANCE-管理根指纹-*` |

每实例四个独立命名卷：data → `/data/research-web`（含 DSH home、业务文件与产品日志），
logs → `/state/logs`，credentials → `/run/rwb-secrets`，cache → `/cache`。
身份账本在 `~/.local/share/rwb-docker/ENV-INSTANCE.json`，保留环境、实例、镜像、源码SHA、
DSH提交、资源、网络、卷、端口及实际容器ID/config。`RWB_DOCKER_HOME` 可指定私有绝对管理根；
不要移动、手改或放宽账本。Docker VM/命名卷的物理持久存储归 Docker Desktop，不是宿主源码。
新卷由固定限额 initializer 初始化 UID/GID 10001、0700，不复制日常数据或秘密。

运行容器为非 root、只读根文件系统，drop ALL capabilities、no-new-privileges，
CPU 2、PIDs 256、swap 上限与内存相同，日志 10MiB×3；临时空间 `/tmp` 256MiB、
home 128MiB、认证 `/state` 1MiB。stage/dev 禁用既有 Automation 开关，均不连接生产 DSH。
每个实例独立 Docker bridge；默认仍有出站网络，不能当作研究代码的安全沙箱。
不对外发布 DSH 3081，不默认暴露开发终端、Docker API 或公网 Web。

宿主 shell 持一个管理根锁串行化配额准入与生命周期。停止的登记实例仍保留预算，防止
重新启动突破池上限；prod 池额外为瞬时控制器预留 256MiB，当前默认最多两个 2GiB实例，
剩余额度留给后续入口/固定服务。发现其他管理根的同环境容器或资源身份不匹配时拒绝。
卷/网络 labels、容器 ID、image/config/mounts 和网络归属在操作前核验；dev 重建不删除卷。
共享 Docker daemon 是共同故障域，不承诺抵御管理员/daemon 管理者篡改。

Web、DSH、研究代码与 dev 均不获得 Docker socket。只有 transient 管理镜像获得 socket，
只由拥有 daemon 权限的管理员调用；控制器自身只读 root、256MiB、CPU .5、PIDs64、
tmpfs64MiB，管理日志写 `logs/`。任何能调用该入口/修改其源码的人都拥有管理员权，
管理代码从所选管理员worktree只读加载到瞬时工具容器；该挂载只属于控制平面，
stage/prod业务容器仍只有不可变镜像和自身数据卷。
不能把它提供给受邀业务用户或不可信 PR。

## 24GB 初始预算与构建器

### 持久构建队列

队列按 Docker Desktop 的实际容量和当前账本准入，不修改宿主或 VM 设置。
旧任务曾讨论12GiB串行方案；那是历史配置方案，不是本次默认值、生效证据或重启授权。
任何资源设置调整仍须单独授权及安全维护窗口，活动或未知任务保持受保护。

新增可选入口复用宿主已有 Python 3.12 标准库及 Git，不安装新包；原有纯 Docker 命令不增加这些前置条件。

```sh
./rwb-docker capacity --json
./rwb-docker build --wait --task-id my-task
./rwb-docker build --wait --task-id dsh-task --refresh-dsh
./rwb-docker resume --task-id my-task
./rwb-docker resume --next
```

`capacity` 不创建文件、锁或容器，分别显示 VM 容量、实际用量、容器硬上限、构建需求、余量和缺口。
实际用量仅供观察，不用于超卖。stage 运行或未退休预留、无限额容器、builder 活动均拒绝启动。
exit0 表示完成（或查询/空队列），exit75 表示 `waiting_resources`，其他非零表示阻断；等待不是验收通过。

私有 `~/.local/share/rwb-docker/build-queue/` 按任务、规范工作树、完整 SHA 和 refresh 选项去重，
原子保存请求和独立完成回执。只接受干净源码，从提交归档独立构建上下文，后续工作树编辑不会混入镜像。
归档继续使用 tar data 过滤器的路径、链接和特殊文件保护，仅将提交目录规范为0755，保留文件执行位；
私有上下文父目录和队列目录保持0700，记录0600，不保存模型凭据或业务内容。

FIFO 每次只领取一个请求，领取前先对账已保存结果。源码变化使原请求失效，镜像丢失或 revision
不匹配不复用。`operation.lock` 只在短时领取/对账及实际构建时持有，等待释放锁；原入口拿锁后重验
当前容量和 stage 预留，不绕过既有 owner-handoff、登记恢复、镜像用途或清理边界。
正常退出由原入口按 builder 身份清理，并在持锁期间报告结果，不能把后继构建活动当成本任务清理失败。

owner 消失且缺少持久完成回执时，在取得操作锁后记录 `blocked/build_outcome_unknown`，禁止自动重建；
旧构建仍持锁时保持 `operation_busy`，不清锁。有效持久回执优先对账，源码 SHA 变化仍使原任务
`invalidated/source_changed`。未知结果沿原日志核对，不能手工伪造完成回执。

已有获准的续跑观察可调用 `resume --next`，只恢复同仓已登记请求；观察频率由原配置决定，
本功能不创建心跳、自动化或常驻调度器。未变化静默，普通等待满24小时仅建议通知一次，
终态或需用户处理时建议通知。`notify` 是通知建议，发送仍由获准调用方处理；队列本身不发送消息，
失败任务不会自动重跑。状态与私有构建日志保存在原 `logs/`，不记录环境或秘密。
SIGKILL 遗留锁/上下文保留为恢复阻断，不冒充清理成功；不停止其他容器、退休他人账本或清除未知锁。
原5GiB builder、2GiB余量及20GiB缓存总上限保持。

当前源码前移不执行 Docker 设置调整、冷构建、健康或30分钟混合负载，这些均为 NOT_RUN。
后续实机验收须绑定最终候选、实际 VM 配置、保护容器身份/挂载/状态，分别记录冷构建、健康、
宿主压力、换页增量、OOM及负载观察；已有 swap 不能单独证明当前压力。
源码、资源配置生效和实际构建/业务验收是不同事实，不能互相替代。

规划：宿主与余量约8GiB，Docker VM上限16GiB。VM内生产/入口/生产重任务合计6GiB、
开发3GiB、BuildKit3GiB、stage2GiB、VM/daemon余量2GiB。
这是待测预算，宿主8GiB不是硬保留，生产6GiB不是每个人的额度。
实际 VM 容量须用 `docker info --format '{{.MemTotal}}'` 核验；Docker Desktop Resources
设置调整和引擎重启是独立宿主操作。VM未达到16GiB时请错峰停用stage/dev/构建器，
不能声称满足整套并行预算。G6 才验证混合30分钟负载与容量。

所有镜像构建显式使用 `rwb-dev-builder` 的 docker-container driver。
初始3GiB已实测：原4GiB heap编译持续内存回收；2GiB和2.25GiB heap完整编译均OOM。
因此冷构建实测配置临时借用stage的2GiB，BuildKit memory=memory-swap=5GiB，
stage与冷构建互斥，成功/失败退出均精确核验并停止builder。冷构建期间预算为生产6+dev3+
builder5+stage0+VM余量2=16GiB；常规运行阶段builder停止，stage可按2GiB启用。
旧已登记3GiB builder用 `./rwb-docker builder-cold-budget` 受管升级，未手改账本或扩大其他池。
CPU仍为 CFS quota/period=200000/100000、
PIDs256、日志10MiB×3、`worker.oci.max-parallelism=2`，缓存仅用所属命名卷。
标准 BuildKit worker 需要 privileged，它仅属于管理员构建平面；业务容器不继承该权。
首次创建拒绝同名未知 builder/container，后续核验记录ID及限额后使用；不改默认builder。
若本机 Buildx 注册仍存在，但已登记容器与缓存卷同时缺失，可先执行
`./rwb-docker builder-reconcile --json` 取得只读预览和 `fingerprint`，再显式执行
`./rwb-docker builder-reconcile --apply <fingerprint>`。该管理命令需要宿主已有 Python 3.11+，
不安装依赖；默认预览不改变 Docker。它在同一 `operation.lock` 下核对本机
`desktop-linux`、Unix socket、当前 Docker Desktop Engine ID、单节点 docker-container
绑定、旧账本、配置、运行构建和内存预算；任何改变都要求重新预览。
旧 `builder.id` 不能证明原引擎身份，也不能证明资源为何消失：预览明确承认这一缺口，
apply 仅授权在该次已核验的当前本机引擎恢复缺失资源，不声称找回旧缓存。
容器/卷仅缺一个、同名未知资源、运行中的构建器或构建、管理目录别名一律拒绝。
恢复保留 Buildx 注册，使用官方 Docker create/start 和 Buildx bootstrap，固定
`moby/buildkit:v0.28.0`、既有限额/标签/配置，验证完成后精确停止新容器并更新账本。
Docker Desktop 若将配置 bind 的 Source 显示为精确 `/host_mnt` 加原宿主绝对路径，
必须同时由 `HostConfig.Mounts` 证明相同翻译路径、固定配置目标和只读属性；其他前缀、
路径后缀匹配或缺失旁证仍拒绝。宿主原路径的既有验证保持。
原账本、配置、脱敏绑定和分阶段 journal 保存在管理目录 `builder-reconcile/<fingerprint>/`，
日志在 `logs/builder-reconcile.log`。失败保留实际现场和归档，不伪造回滚；可用
`--recover <fingerprint>` 显式恢复已登记阶段。创建成功但 journal 未落盘等身份不明窗口
会拒绝自动恢复，须管理员核对现场。该命令不删除卷、缓存 blob 或 Docker.raw，不重置引擎。
BuildKit必须留出自身内存，重构建与stage错峰。不要通过全局 prune 或停止他实例解决问题。
固定 DSH源码、原Node4GiB heap、完整TypeScript与打包检查均保留，不交付失败的降低heap适配。
受管入口同时核对所有实际运行容器硬上限与VM实际内存，保留2GiB余量；未知无限额容器拒绝。
本轮约8GiB VM只能错峰构建、开发与stage，不能宣称16GiB整机并行预算已生效。

本机如使用系统已配置的无凭据回环代理，可只为当前命令设置 `HTTP_PROXY/HTTPS_PROXY`
（相同地址）及本地 `NO_PROXY`；不要把代理、供应商密钥或宿主环境写进镜像。
Docker Desktop transport与buildx客户端认证网络是两层，daemon pull成功不代表buildx认证可达。
构建器只自动使用 Docker Desktop 既有内部代理；其他代理配置明确拒绝，需管理员处理。

核验实际限额：

若固定 DSH 的大包下载失败后 pnpm 仍返回成功，而 staging 守卫拒绝缺失资产，
使用 `./rwb-docker build --refresh-dsh` 明确绕过 dsh-builder 阶段缓存重新构建。
仍沿用 frozen lock、固定源码、完整检查和同一限额 builder；不跳过缺失包或削弱 staging。
该操作重新下载/编译 DSH，仍需 stage/dev 错峰，不删除已有缓存或其他实例。

```sh
docker inspect buildx_buildkit_rwb-dev-builder0 --format '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.CpuQuota}} {{.HostConfig.CpuPeriod}} {{.HostConfig.PidsLimit}}'
./rwb-docker dev task doctor
./rwb-docker stage candidate doctor
docker stats --no-stream
```

## 显式网段与中断注册恢复

Docker 默认地址池耗尽时，`register --subnet CIDR` 可指定已核对不冲突的网段。
如果同一次 stage 注册在写账本前失败，先核对四个同名卷、网络及容器的实际状态，再接续：

```sh
DOCKER_CONTEXT=desktop-linux ./rwb-docker stage candidate register \
  --image sha256:IMAGE_ID --port 18099 --subnet 10.240.6.0/24 --resume-registration
```

管理员按本机路由和 Docker IPAM 选择网段。恢复入口核对四卷归属、无容器引用且内容为空，
对已有网络核对标签、端点及实际 CIDR，缺少网络时按显式 CIDR 创建，复用原初始化步骤后
写入账本。已登记实例沿原身份复核流程读取；普通注册继续拒绝未登记的同名资源。
非空、有引用或身份不符的现场保留原件并报告，修复后从原实例接续。

## Legacy 安装与任务资源清理

### 已完成任务的 stage 预留释放

`stop` 保留实例预留，不会自动释放 stage 池。原任务验收及交付完成、确认不再需要
该候选后，管理员可通过同一个 `rwb-docker` 操作锁执行：

```sh
./rwb-docker stage candidate release-reservation \
  --expected-container FULL_CONTAINER_ID --expected-image sha256:IMAGE_ID \
  --expected-source FULL_SOURCE_SHA --completed-task COMPLETED_TASK_ID
```

入口核对账本、完整容器身份、停止状态及所有卷引用；运行中、身份变化或其他容器引用
任一卷均拒绝。先将原账本归档到私有 `releases/` 并回读比对，再退休预留。
容器、网络、数据、日志、凭据和模型密钥卷以及已有恢复证据全部保留；入口不执行
stop/rm/卷删除。重复释放明确拒绝。恢复旧实例须显式 register 并重新通过容量准入。
新任务使用独立实例名称和新卷，不继承旧任务数据或秘密。

### 未完成 stage 的业主交接

业主明确接续未完成的 stage 时，使用 `owner-handoff`。审核 JSON 放在 Docker 管理目录的
普通文件中，填写 `instance`、`container_id`、`image`、`source_sha`、`ledger_sha256`，以及
`registration_task_status: "unknown"` 和 `business_status: "INCOMPLETE"`。
以下命令默认预览，返回 `plan_sha256`：

```sh
DOCKER_CONTEXT=desktop-linux ./rwb-docker stage candidate owner-handoff \
  --expected-container FULL_CONTAINER_ID --expected-image sha256:IMAGE_ID \
  --expected-source FULL_SOURCE_SHA --expected-record-sha256 RAW_RECORD_SHA256 \
  --handoff-audit AUDIT_FILE.json --expected-audit-sha256 AUDIT_SHA256 \
  --owner-authorization OWNER_AUTHORIZATION_ID
```

核对计划后，使用相同参数追加 `--apply --expected-plan-sha256 PLAN_SHA256`。
操作沿原管理锁核对原始账本、资源归属、停止状态和全部卷引用，逐字归档原账本并读回后
退休预留，单独记录 `reservation_handoff`、审核摘要和业主授权编号。
原登记任务状态和业务未完成结论随交接保存，历史 `reservation_release` 原样保留。
容器、镜像、网络、卷和恢复材料继续保留。执行结果未知时先读取实际账本和归档核对。

### 每轮交付资源预算与自动收尾

测试产生的`data/markdown`、`data/objects`、`data/raw_text`仅在登记时和删除时都为空、身份仍一致的情况下使用原子`rmdir`；出现任何文件立即保留并blocked，从不递归删除数据目录。控制器自身祖先argv中的源码路径不等于业务占用，真实FD/cwd和其他进程引用仍拒绝；收尾命令从账本主checkout运行。

`iteration_resources.py`在原Git交付入口合并验收后执行，不新增Web API或定时任务。两个明确受管构建器`desktop-linux`/`rwb-dev-builder`**合计20 GiB**，策略为`.agents/resource-closeout.json`。`iteration_cache.py`通过BuildKit API取得引用/租约投影并调用LRU GC，不删除卷、snapshot/blob或Docker.raw。共享操作锁、Buildx节点/endpoint绑定和实例身份复查保护其他任务；已运行构建器直接blocked，不中断其工作。

缓存维护在8GiB VM的现有预算内，临时将已停止的受管构建器内存限制为2GiB，验证运行服务预留加1GiB余量后启动，完成后停回原状态并恢复原memory/swap值。没有新增VM、资源池或模型预算；未知预留/并发/身份变化/在途构建导致blocked，不能认证已回收。CLI先由应用现有Python运行，仅使用stdlib与原资源控制器。

本任务临时容器/卷/镜像以`io.research-workbench.delivery-task`标记；创建前声明`RWB_DELIVERY_TASK_ID`或`ResourceSession(..., delivery_task=...)`。当前/上一安装镜像和实例ledger的image/previous_image均保留。生命周期未知、其他任务与持久对象不被自动退休。测试卷仍经下方归档和真实恢复比较，不直接volume prune。

依赖登记限定本任务worktree中的node_modules、.venv、验证工具、Python缓存及验收安装器DSH依赖；再次核对inode、跟踪状态和占用后删除。报告、凭据和恢复归档保留在私有证据目录，逐文件hash复核后才移出原目录；复制中断保留原件，可校验重放。日志不保存Docker环境、秘密或原始stderr。资源回执与Git回执都完成才报告cleaned，不能通过手改receipt解决过期feature身份。

Legacy 单实例安装与验证任务使用 `research_workbench_entrypoint.docker_resources`：
默认只预览，`--plan` 保存资源身份、引用和保留/删除理由；`--retired` 接收逐项审计的
`kind:ID -> reason` JSON。名称、停止状态或年龄不能单独证明废弃。

```sh
python -m research_workbench_entrypoint.docker_resources --home "$HOME/.research-workbench" --plan work/docker-cleanup-plan.json
```

实际执行使用 `--apply` 指定已预览的清单，并显式提供 `--archive` 与 `--receipt`。
执行持有所有相关 legacy 安装锁，逐对象复查身份及引用；顺序为容器、卷、镜像。
卷先在本机私有目录归档、校验并实际恢复比较，再删除原卷。当前安装和上一接受镜像、
持久数据及未知归属资源保留；无法隔离归属的构建缓存保留。失败回执列出未完成对象。

新 legacy 应用镜像使用 `research-workbench:dev-短提交号-构建号` 与完整身份标签；
已有正式容器继续兼容。验证工具用 `ResourceSession` 在成功、失败和正常中断时收尾
自身临时资源，异常退出残留须显式审计清理。正式容器停止后仍保留供重启。
此入口读取 legacy 安装记录，不认证 G0/G1 的独立管理账本；G0/G1 四卷与登记镜像
不得写入 legacy 退休清单，继续按上文受管入口维护。

## 下一阶段入口与真实缺口

### G2A 模型凭据（实现与验收进行中）

新镜像支持显式 `./rwb-docker stage candidate enable-model-credentials`。先停止候选，
通过 `replace-image --image sha256:…` 选择本轮镜像，再执行初始化和 `up`。
初始化由限额 128MiB 的无网络管理 helper 在容器内生成随机主密钥；秘密不经过管理员参数或环境。
它保留现有 credentials 卷，在其中创建 `/run/rwb-secrets/models`，并增加独立
`model_key` 命名卷，业务运行时只读挂载到 `/run/rwb-model-key`。
账本生成稳定随机实例身份；所有实例内部路径相同也不会共享凭据命名空间。
已有密文或部分初始化不得自动重置；缺少主密钥、身份不匹配或记录损坏明确失败。

固定 DSH 的两个模型 ref 继续使用产品 Python `-I -B` 私有 stdio 桥；Host 认证 record
仍走原有锁和生命周期。模型密文采用已有锁定依赖 cryptography 的 AES-256-GCM，
每次写入使用随机 96-bit nonce，认证数据绑定版本、实例身份、service 和 ref。
设置页显示本实例加密存储；留空保留、明确清除、活动任务拒绝和提交未知阻断保持原语义。
Native macOS 仍用 Keychain，绝不自动读取或迁移旧 Key。

最小恢复需要 **对应实例的 credentials 密文卷、model_key 卷（主密钥和身份文件）、
以及管理账本的实例身份和资源关联**。丢失任一项不能重新生成密钥恢复密文。
清除一个模型 Key 保留主密钥；stop/replace-image/up 保留这些卷。
完整备份流程、生产迁移、多人授权和公网入口不在 G2A 范围。
真实生成必须在设置页录入 Key 并运行“测试真实生成”，以 DSH 完成和非空文本为证；
保存、configured 或容器健康不证明生成成功。当前验收状态见本轮 `.ai/reports`。

`./rwb-docker stage candidate credential-probe` 要求候选和 builder 停止，使用该候选固定镜像，
在候选已有 2GiB 登记预算内串行运行 128MiB helper。A/B 独立四个夹具卷，同样的容器内路径，
通过同一 JavaScript/Python 私有桥验证保存、B 初始缺失、A 不受 B 保存/清除影响，
并拒绝错实例身份和错主密钥。仅返回布尔断言；夹具身份/资源关联保存在管理账本，
夹具卷保留以供审阅，不作为两个完整 stage 或真实供应商验收。

- G2：模型桥现支持显式绑定的 Docker 加密文件后端，两个固定模型 ref 使用凭据卷内独立
  `models/` 子目录，不改通用业务凭据或读取/迁移 Native Keychain。主密钥与密文同卷，
  不声称抵抗管理员或同 UID 读取。配置、重启恢复与真实供应商生成仍分别验收；
  registry digest 发布/提升/回退及其它 G2 工作尚未交付。
- G3：Linux研究脚本 strict sandbox 仍失败关闭，容器实例隔离不等于任意代码沙箱。
  完整任务期全机重研究配额、排队/恢复、文档处理限额及攻击回归未实施。
- G4：固定 `workspace_id=research` 及实例级共享设置仍保持现状，无受邀账号/鉴权路由。
  多实例资源隔离不是多人登录授权；不得据首页200称为多人隔离完成。
- G5：无公网域名/TLS/认证入口、迁移、备份恢复或无人值守电源/登录恢复证据。
- G6：典型供应商研究、混合负载、容量与RPO/RTO仍待实测。

Windows/Linux原生及同平台产品CI、模型付费生成、Office/Wind等本机集成保持 NOT_RUN。
本地 Docker Desktop 健康不替代 GitHub macOS 干净安装门，不触发无关桌面打包。

PR100完整回归的监督器类型维护仅显式声明目录身份记录的可空父FD及二进制Popen集合，
保留openat身份复查、信号、进程归属和有界清理；本机Python合同不代替Linux镜像原生验收。


## Hot / 研究情报接续边界 · 2026-10-12

主线Mac mini Docker基座和兼容Native保持既有运行合同。可选Hot依旧是独立Node/PostgreSQL组件，尚未认证Docker产品装配或跨模式切换；基础研究与外部资讯不依赖Hot。研究情报统一导航不授予采集或模型权限。

Hot冻结简报DOCX与报告沙箱共用 `report_documents.py` 中的纯数据生成函数；模板替换、原文标识、内容哈希和来源观点分别保留，导出不创建研究/模型执行。共享生成器新增局部测试，完整报告/产品验收按接续记录报告实际状态。


Hot原件冻结的本轮PG容器仅为既有项目隔离验证资源：启动前核对固定镜像、probe标签、指定卷和回环绑定；重启后重新核对动态端口，原回执保持不变。该行为不接入Mac mini管理平面，也不认证Hot Docker产品worker、模式切换或模型支持。


2026-10-13续跑：token-only修订是停机migration-owner管理动作，保留同一逻辑scope及历史账本；不会通过切换模式获得新额度。Hot快照脚本准入修复仅有macOS Native Seatbelt证据，不能提升Docker模型或容器脚本能力。

两种已存在的密文格式保持独立：常规 staged launcher 默认 `docker-encrypted-file`（Fernet，同卷主密钥）；管理器显式 `RWB_MODEL_BACKEND=docker-encrypted` 绑定 AES-GCM 与独立只读主密钥卷。桥接拒绝混用参数和外来密文格式；无自动转换、回退、旧 Key 删除或重新生成主密钥。来源分别报告 `docker-encrypted-file` 与 `docker-encrypted`，配置不认证真实生成。

AES 构造时在原锁内核验既有树的实例、固定 namespace/ref 文件名及完整 AEAD；A 树配 B 完整密钥/身份不会成为未配置的新写目标，修复不执行卷迁移或清理。

模型profile仍使用实例绑定的原加密模型后端，不新增卷或主密钥。新AES-GCM记录携带公开账号并核对文件名和AAD，旧记录不转换；所有记录重启校验继续拒绝未知/损坏绑定。本次Mac任务不从Mac dispatch Linux/Windows产品CI，Docker实际交付仍按对应真机证据。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

## 2026-10-23：长期研究档案与机会预警

档案个人 SQLite、引用／pin 和既有 raw 快照随原用户业务根保全，Native／Docker 单一写入与用户隔离不变；无新镜像角色、容器、卷、端口或 PostgreSQL 服务。新增 metadata／lock 摘要只扩展保全覆盖，正式恢复与切换仍走原维护准入和独立授权。当前跟踪只重查冻结材料且默认关闭，小创缺真实 Registry 身份保持 unsupported；Mac离线回归不替代 Docker 产品层验收或他平台证据，见[档案保全](research-web-dossiers.md#备份恢复与部署边界)、[扫描](research-web-dossier-scans.md)及[候选](research-web-seek-alpha.md)。


2026-10-23：资产副图v7只更新macOS Native固定操作员；不宣称Docker产品已验收，不修改构建器、缓存/容量或其他平台规则。原资源回收仍保护未知与活动资源。



档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。

今日发现组合固定Native部署复用既有v4操作员、BirthFence与全账号索引/档案/模型保全，新增closed profile及同一idle内离线零后台任务门；不改变本模块既有运行节点、HTTP/数据schema、Docker/平台执行职责或DSH质量判据。新mode每次首次/恢复均拒绝启用自动化/周报日程、活动或未知执行，不通过启动账号后端取得空闲证明。Mac本机、操作员CI与实际切换/认证页面分别取证，Windows/Linux产品状态保持未执行；详见research-web-gateway-upgrade.md的今日发现组合固定部署。


## 2026-10-24：Git pending 收尾恢复

Git管理面新增 closeout-recover：默认预览不fetch；执行绑定预览、v2备份实际恢复、原引用审计/完整性及资源预算，追加epoch而保留原pending证明。只处理原证明/备份覆盖的特定Codex树快照消失，未知删除仍拒绝。不新增产品服务、HTTP、依赖、研究引擎或租户权限，常驻活动任务门不变。 Python revalidate只观察退休目录/剩余任务对象，并经原ManagedCaches检查20GiB合计预算，不重放目录或卷删除；实际恢复、CI和Mac安装另证，Windows/Linux原生仍交接对应设备。步骤见AGENT_WORKFLOW的pending finalization重新核验。

已正式完成的其他任务分支/worktree退休仅作为另一种独立证据接纳：唯一精确managed归属、同仓库/remote、CI与独评、最终证明和资源回执均complete、旧提交至声明tip/最终候选/主线祖先链成立；四原件字节与哈希固定到epoch。pending/未知owner、目录重现、归属不唯一仍拒绝，不递归调用他任务status或操作其资源。preview同时禁止Git隐式lazy fetch及replace映射；fsck失败输出退出码/信号与输出摘要哈希，不输出对象内容。

本轮最终仅交付已核实CJPY股票报价单位传播及对应回归；不新增Native部署模式。未合入、未上线的V10草稿从最终diff撤下，旧提交和CI按原身份留存，统一恢复与新组合部署由独立受审流程负责。


## 共享恢复及源路径维护（2026-10-29）

新增维护入口只预览/转移真实资格、盘点源仓库及显式归档已死owner锁；业务index与控制metadata分别有界。新主仓库仅准备，原Host/DSH、安装根、端口、账号根和原恢复事务保持，未切服务。

具体维护合同见 `docs/research-web-source-migration.md`。诊断、资格、迁移及现场恢复分别记录，旧库及活跃工作树在恢复校验前保留。

私网 `--service-only` 仅从 macOS Native 私网 serve 入口启用。Docker 的现有 Web/DSH 配对启动、安装和平台验收沿其原合同。

常驻仅服务网关挂载原主账号目录前，在原生命周期锁内检查旧 Docker 与 Native 是否均已停止。该锁由主 Web 子进程持有到实际退出。

AlphaDesk 问答资源在专用 Node 构建阶段按 lock 生成，打包前核对摘要。Mac Docker 的实际候选验收以受管构建和健康探针为准。

原任务资源登记在重新挂载后可刷新当前Git登记匹配且inode未变的设备号。这一观察步骤不启动、停止或删除Docker对象，不改其镜像／卷／容量合同；清理仍由相应现有入口判断实际归属和占用。


## G2B 冻结制品与受管切换

`rwb-docker release <id>` 将 prepare/build/seal/verify/import/accept/deploy-plan/rollback-plan/apply 分开。源码与控制器按完整 Git 提交封存，stage 验收与晋级使用同一镜像身份；plan 指向目标实例、前版与候选，切换和恢复继续经原 Manager。

固定 DSH 使用当前 `runtimes/research_web.json`；Hot 锁定依赖与 SQL 文件进入镜像，格式识别只读取源码与迁移身份，不应用 SQL。Hot 状态尚无停写/回滚证明时，发布会明确拒绝，不能用“进程已停止”认证该数据可晋级。

维护控制仅在受管发布镜像启用，通过容器内部 Unix socket 排空，已有研究继续、新后台任务等待。原实例五卷、密钥与当前业务原件保持，不自动替换日常生产；镜像与目标的真实验收结果单列。2026-11-22 正常合入主线后重新验证相关发布/维护合同；此前 #140 构建和历史 r0d/r1a/r2 结果不认证新的 G2B 候选。

> **2026-12-25 V3-M1 去内置化**：删除 `docker/stage_dsh.py`，`Dockerfile`、`docker/Dockerfile.release`、`docker/supervisor.py`、`docker/healthcheck.py` 与 `docker/manage.py` 收敛为单进程 Web (`8088`) 容器，不再构建或托管内置 DSH (`3081`)。
