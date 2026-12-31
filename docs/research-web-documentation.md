# Research Web 文档门禁与安全入口

Project Constraints 用实际 Git 基线核对 08 的内部 CI 拓扑例外，包括重命名前后的路径。例外需要独立候选代码审阅及当前图源、HTML、四视口和截图证据。完整规则见[图文同步合同](architecture/research-web/06-documentation-contract.md#更新检查规则)。

## 文档中心

文档栏目为快速开始、使用指南、参考手册、系统架构、安装与排错。
导航与页元信息在 `docs/manual/navigation.json`，正文在 `docs/manual/pages/`。
OpenAPI 契约快照在 `docs/manual/api-reference.json`，18 个分域页与单页兼容手册同源生成。
生成项目委托手册时，按 HTTP 方法和路径标注 `GET /api/research/project-tasks/queue`、`POST /api/research/project-tasks/claim` 和 `POST /api/research/project-tasks/submit` 的认证要求。三项操作均通过指定连接调用 `/mcp/harness`，仅登录网页无法调用。

`build_research_web_api_atlas.mjs` 继续拥有静态输出，调用标准库渲染器生成共用阅读骨架与
内联搜索索引，不放宽 CSP 的 connect-src。新增 HTML 名称必须同步固定阅读器和白名单合同。
`reference-datahub-tools.html` 的十域业务工具总览卡片网格（`<div class="mcp-domain-grid">`）由 `scripts/documentation_center.py` 在两段 Markdown 渲染结果之间直接拼装，避免被 Markdown 渲染器转义为纯文本。
[数据工具](manual/pages/reference-datahub-tools.md)的指数域新增 `get_index_constituents`，共计 10 域 48 个业务工具。单工具页 `reference-datahub-tools-get-index-constituents.html` 由工具目录生成，阅读器在 `documentation.py` 的 `DOCUMENT_NAMES` 中登记同名条目（不含扩展名）。
Skill 参考按能力 ID 将逐项参考可定位、可搜索地生成到原有分类页。条目源在
`docs/manual/skill-reference.md`，输入、数据合同、工具和默认文件格式由合同测试对照内置能力定义。

旧架构首页完整保留为 architecture.html，原 index 的架构章节/模块锚点转到对应位置。
原 API Manual 操作锚点、Atlas、图页继续可达；新正文不混入内部运行回执。

顶栏、首页目录与侧栏从同一份注册表读取栏目和页面标题。顶栏下拉突出当前栏目，
术语表位于「参考手册」，与 HTTP API、数据字段与口径、数据源清单、Skills（研究技能）和数据工具（DataHub Tools）并列。
首页只列任务指南和各模块入口，并说明各页可以解决的问题。参考页通过侧栏和索引组织子页，右栏显示本页目录。
页首提供搜索、阅读主题及「返回 Research Web」。从页首版本号或页脚可进入「文档版本与覆盖范围」。
窄屏用「栏目」打开全局导航，用「目录」打开当前分区的侧栏。下拉可用键盘打开，按 Escape 关闭后焦点返回触发器。
「系统架构 → DataHub 工具与技能层设计」直达旧 URL `design-weknora-datahub.html`。
导览将工具、选源、数据口径、查询架构与核验分别指向现役专题。发布快照的 104 个标题锚点保留，
分别定位到最接近的导览主题。完整 17 节候选与实施历史保存在 `docs/manual/design-weknora-datahub.md`，
从导览可打开原件。接口窗口的 13 节设计源继续独立维护。
每个固定发布页都至少有一条首页栏目和侧栏路径。图页由架构清单列入「研究请求如何执行」子目录，
HTTP 分域、单页兼容版及 API Atlas 从「HTTP API」子目录进入。
接口写法样本为MCP参考中的rwb_dataset_read：签名、作用、参数/默认值、返回、示例及限制。
写作依据见[PyTorch参考写法](manual/writing-guide.md)。
主题选择由文档 URL 的 `theme=auto|light|dark` 保留，站内文档链接和搜索结果继续携带该值，
刷新与跨页不丢失。首屏绘制前应用主题；仅 auto 响应系统配色变化，显式浅/深色优先。
隔离页面不使用 Cookie 或浏览器存储保存偏好，不放宽原 sandbox/CSP，也不向业务首页传递主题参数。

数据接口由并行窗口维护。文档只接收已确认版本的 schema、字段口径与验证样例，候选能力不能
作为上线能力；交接边界和迁移映射见 [迁移清单](manual/migration.md)。

API Manual 通过固定白名单 `api-manual.html` 发布，架构阅读页和 HTTP API 侧栏提供入口。
该静态手册操作数、参数数与响应结构覆盖范围均由 `scripts/documentation_center.py --sync` 从实时 `create_app().openapi()`、`DOMAINS`/`TASKS` 与 `seed_packages()` 动态同步至 `docs/manual/navigation.json`、`docs/manual/api-reference.json`、`docs/manual/pages/reference-api.md` 及 `docs/manual/pages/documentation-version.md`，并由 `--check` 与 `tests/research_web/test_documentation_center.py` 强制防漂移；同时执行 R31.7 `member`/`admin` 角色及撤权更正可执行文档示例验证。
沿用登录鉴权、文档导航 Cookie 与隔离 CSP；搜索在本页运行，不读取业务数据。

「参考手册 → 数据源清单」由 [数据源业务目录](manual/data-sources-catalog.json) 与 [数据源清单](DATA_SOURCES.md) 联合生成 `reference-data-sources.html`：业务目录提供状态芯片（全部／直接可用／需配置凭据／需本机客户端／受限待核验／已停用纯参考）、11 类业务分类芯片、纯离线 DOM 关键词筛选与 5 字段卡片（默认折叠 `<details class="ds-legacy-group">` 遗留与纯参考来源），维护规则继续从 `docs/DATA_SOURCES.md` 单源同步，页内锚点保留，仓库相对链接转成 GitHub 对应文件链接；使用指南和数据字段参考均直接链接到文档中心的清单页。
文档中心全局正文列宽放宽至 `1240px`（数据源目录页 `1360px`），移除全局 `td:first-child` 与 `td code` 的强制不换行，启用 `.nw` 窄列不换行规则，避免宽表列挤压换行。
修改 `docs/manual/data-sources-catalog.json` 或 `docs/DATA_SOURCES.md` 后，运行 `node scripts/build_research_web_api_atlas.mjs .` 刷新静态页面，再运行
`node scripts/build_research_web_api_atlas.mjs . --check` 核对。源文件和刷新后的页面应在同一提交中交付。

API Atlas 为[策略验证](research-web-strategy-validation.md)单独归类上传、运行、历史和逐笔分页接口。

## WeKnora 模块文档（2026-11-06）

资料适配在[专项合同](research-web-weknora.md)和图04登记，现含固定本机目录、账号同步SQLite、会话命中／冻结及本机Embedding边。API清单扫描真实字面量路由，模块图元绑定源码；图示不代替实际恢复、模型／零生成、浏览器或报告验收。既有只读 HTML 入口与白名单不扩大，Atlas源码链接只绑定真实提交；未提交候选与实际运行状态由同版本任务报告分别说明，旧失败与未知证据保留。

## 事件研究文档与固定视图（2026-11-04）

事件候选的接口、元数据、来源任务和资格流在[集成合同](research-web-event-research.md)及固定视图 `14-event-research.html` 记录。它们沿原架构清单、API声明扫描、Atlas、模块文档和图文回执流程登记；阅读器仍只允许已登记名称，不增加任意文件、任意URL或私有账户资料浏览。

图源、HTML、哈希、九项交付检查、尺寸包含性和实际浅／深色观察是文档证据，不能认证Native夹具、真实来源、Docker、GitHub安装或业务评分。完整changed-set与原平台验收门继续适用，不以新增页面或文档清单替代源码接线检查。

API Atlas 静态清单保留关闭时6项通用catchall，新增启用时12项research/framework代理，逐条标记条件。检查器仅接受原Gateway固定literal方法、路径和完整条件块，动态表达式／别名／新增语法失败关闭。另列8项锁定SDK2.2与RWB浏览器路由合同，由隔离Python测试精确比较实际整套路由集合；ASGI methods=null不等于全部HTTP操作获准，该声明不计入静态扫描或部署验收。

架构阅读器新增固定 `15-inbound-mcp.html`，保持名称白名单、目录无跟随、安全 CSP 和未知名拒绝；新模块卡片连接授权读取图。SDK 条件路由与静态 FastAPI 清单需分别保留真实来源，文档包存在不证明原生 OAuth 成功。

2026-10-22 插件契约新增固定包/权限/原生能力映射与支持限制；静态API扫描仍需真实CLI网关，再逐一验证其相对router import与include，未挂载保持拒绝。新模块、路由、Python索引与API Atlas已登记；无新任意文档文件入口或图阅读权限。见[插件合同](research-web-plugins.md)。

架构阅读器增加固定全市场概览视图 `13-market-overview.html`，说明公开源、无会话刷新、用户缓存和只读导出关系；继续由既有名称白名单与隔离CSP保护，不提供任意文件浏览。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

新增 private-multiuser 组映射独立服务器账号网关、逐用户 runtime 与后端 profile，部署图展示其可选入口。HTTP 清单除原 `main.py` 路由外，仅接受经 `multiuser/__main__.py` 明确导入、装配并交给 uvicorn 的独立 gateway；仍要求字面量路径及普通方法装饰器，catchall 六种方法逐项登记。此检查证明源码接线和清单完整，不证明登录、隔离、模型或平台实际验收。

Native/Docker 的当前部署拓扑由 `01-deployment` 和架构清单记录，详细安装身份、镜像接受、
健康等待与平台限制以[安装契约](research-web-installation.md)为准。模块文档应同步说明凭据
后端选择与不变的 API/Provider/能力合同。完整分支约束检查需覆盖基线到 HEAD 以及暂存、
未暂存和新增报告；只检查最近修复或手选文件不能作为分支收尾证据。

Web 安装契约另由 `.github/workflows/research-web-bootstrap.yml` 提供 GitHub `macos-14` 干净安装、
固定 DSH 构建、3081/8088 启动、Doctor 和无凭据天软断言证据；Windows Web 证据在用户完成 Windows
实机验证后单独提供，详见 [Research Web 安装契约](research-web-installation.md)。
该 macOS job 还核对 Doctor schema 2 的安装/产品/双服务 ready，并读取首页与主静态模块作为
浏览器可访问性的最小 HTTP 证据；它不替代可见浏览器的首次打开和刷新验收。
`.agents/project-constraints.json` 校验其平台、公开 setup 入口、Doctor、CJPY 和无凭据天软断言。
它不替代本页的架构映射、回执、截图和人工审阅门禁。

## 模块边界

Hot已登记独立模块与11-hot-events专项图；部署/模块图同步可选Node/PG，API Atlas增加Hot分类。
HTML固定白名单只增加登记视图，不接受任意路径。图与截图回执必须绑定最新字节；自动捕获
的pending状态不代替控制器实际查看小/大视口明暗截图，也不认证功能或安装已通过。

`scripts/check_research_architecture.mjs` 是 Research Web 图文映射的离线检查核心；
`scripts/check_documentation_governance.mjs` 校验全部 Markdown 的状态分类、主题权威、当前链接和退役命令。
`scripts/check_doc_sync.py` 组合上述检查与 Python 生成索引校验；`.agents/project-constraints.mjs` 保留架构与平台约束。现有
`.github/workflows/project-constraints.yml` 先运行架构／治理负向 fixtures 与 Tabbit 手动触发契约，再检查真实变更和清单。
不要求开发机绝对目录、Archify 安装、模型服务或网络，不生成或篡改回执。

`.agents/verification-policy.json` 与 `scripts/plan_verification.mjs` 负责把完整 changed set 映射为最小验收计划；规划器只输出 JSON，不运行其中的测试、Git、CI 或发布命令。`.claude/commands/verify-task.md` 是受跟踪的薄兼容入口，按 `package-internal` 分类，只调用项目规划器，不复制路由表。Project Constraints 继续负责架构、平台和文档硬门，不承载这份路径策略。

Actions 触发与免费额度以 [GitHub Actions 额度治理](actions-budget.md) 为准：Project Constraints 和普通 Research Web 回归使用 Ubuntu；Bootstrap、Windows、Tabbit 与 Desktop 只在各自边界触发。额度达到冻结状态时，本地门禁仍可运行，但不得创建远端 Actions run。
Ubuntu 日常回归使用有界 Python 合同集和 `research_web*.test.mjs`；全量 `tests/research_web/` 仍按变更风险在本地交付阶段运行，不把长耗时全量套件伪装成便宜的 push 门禁。

FinGPT 来源报告／Fed RSS 组合复用该工作流的封闭范围选择。真实差异必须命中 Fed／QA 特定入口，
且仅包含已登记的来源、报告、共享 Host、维护与直接测试／图文路径；未知或混入其他产品仍回退完整范围。
对应 Python 分支运行这些边界的完整模块和原分区／证据单测，保留原 Bot 准入及历史维护源对象。
Node、编辑引擎、通用 Constraints、Mac 干净安装、45分钟作业上限与证据身份核对均保持。
该选择不认证真实模型、Fed 跟踪质量或常驻回滚；这些仍由各自实际执行证据说明。
固定 FinGPT 测试命令放在 `scripts/run_fingpt_source_ci.sh`，工作流只按原选择调用该脚本。
回归解码每个 `run` 块并核对21,000字符上限，同时记录脚本展开后的完整命令闭包；选例和执行语义不变。
测试工具提取复用现有 `dev` 和 `requirements/research-test.in` 声明，去除空行／整行注释后沿原正则验证、
按相同 spec 去重；缺失或非法声明不能被静默忽略。Web 生产闭包仍独立按原哈希锁安装并作为测试工具约束，
根包仍用 `--no-deps` 安装，不把根包全部历史运行依赖引入 CI。

输入契约见 [当前架构契约](architecture/research-web/06-documentation-contract.md)，
清单见 [architecture-map.json](architecture/research-web/architecture-map.json)。
01–10 是保留的必需基线图；新增 `00-system-overview` 展示产品与系统边界。所有登记视图都必须有规范 HTML、交付、视觉和真实审阅记录，不能用部分完成状态跳过门禁。视图数量取自清单，不再作为散落的验收常量。

根 README 另由 [README 复核回执](architecture/research-web/readme-review.json) 记录本轮
`updated` 或 `unchanged` 决策。`.agents/project-constraints.json` 将 Research Web、CLI、公开入口和
两份包清单声明为触发范围；触发后必须把回执放入完整 changed-file 集。回执严格限制为四字段
schema 1，且必须是仓库内普通 JSON 文件。`updated` 要求同批包含 `README.md`，`unchanged`
只需写明非空摘要和具体原因。根 README 同时进入现有本地 Markdown 断链检查。
该配置块本身不可缩减或重定向：README、回执、三个目录前缀和两份包清单都与检查器固定常量
做集合等价校验；仅数组顺序可变，空、缺失、额外、重复或替代路径均失败。

## 本地命令

```bash
node --test tests/javascript/research_web_architecture.test.mjs
node --test tests/javascript/documentation_governance.test.mjs
node --test tests/javascript/actions_quota_governance.test.mjs
node scripts/check_documentation_governance.mjs --project .
python scripts/generate_py_file_index.py --check
node scripts/check_research_architecture.mjs --project . --base <git-revision>
python scripts/check_doc_sync.py --project . --base <git-revision>
node .agents/project-constraints.mjs --project . --changed-file app/research_web/main.py
```

Node/Python 命令均接受重复的 `--changed-file`。没有显式文件列表时读取 Git staged、
unstaged 与逐文件 untracked；`--base` 还包括该 revision 到 HEAD 的变更。错误 Git
revision、仓库缺失、回执无效会失败，不能当作空变更通过。离线非 Git fixture 可使用
显式文件列表或 Node `checkResearchArchitecture({projectRoot, changedFiles})` 函数。
显式文件列表应完整覆盖任务，不是用来隐藏实际改动的豁免。
Project Constraints CI 先将 `git diff -z` 成功结果保存到临时文件，再以 NUL 分隔读入完整文件名；
Git 失败立即停止，不让 process substitution 的退出状态丢失后继续检查零个变化文件。

## 检查内容与核对标记

- 所有 Research Web Python、JS/MJS、CSS、HTML、Skill Markdown/脚本/模板与配置均检查映射。
- 映射的源码、模块 Markdown、测试、图节点和关系证据必须存在且不经过符号链接。
- 清单顶层必须为非 null 对象；`null`、布尔值、数字、字符串和数组均失败，不以空违规列表返回。
- 扫描源码中的 HTTP 装饰器及 APIRouter 前缀，双向比较接口 inventory；新增遗漏和旧接口均失败。
  HTTP 装饰器接受位置参数或 `path=` 字面量，含换行和其他参数在前的形式；动态路径、转义路径及
  不支持的 `api_route`/`route`/`websocket` 声明明确报 `api_declaration_unsupported`，不静默漏检。
- 每个变更组须在本次 `.ai/reports/*.md` 任务报告中给出有效结构决定。说明结构未变时，更新至少一份与本次改动直接相关的映射模块文档即可，不机械要求其他主题文档一起修改；缺有效说明或没有模块文档仍拒绝。结构变化保持原完整映射文档与受影响图源要求。
- 图源、HTML 的实际 SHA-256 和字节数必须匹配 deliver；要求 showcase 9/9、零错误零警告。
  HTML、deliver 回执和视觉回执还必须使用根目录内按登记视图 ID 推导的规范文件名；
  `../`、非规范别名和其他文件名在读取前即被拒绝。
- 视觉回执必须绑定当前 HTML，四个固定视口 1440×900 / 1600×1000 / 1920×1080 /
  2048×1320 包含性通过；截图存在。人工记录独立绑定同一 JSON/HTML 哈希与实际查看截图。
  旧式 strict 页面继续要求横纵向均无溢出。仅已知 Reader 的
  `fit-or-reader-declared-readable-vertical-scroll` 合同可接受可读纵滚：须同时为
  `adaptive`／`intrinsic-height`，真实超高时明确 `authored`、
  `verticalScrollAccepted` 及 `readable-vertical-scroll`，尺寸、正文高度与溢出标志须为有限、
  自洽的实际度量。四个固定视口仍逐一核对且横向零溢出；节点／上下文与边标签的实际投影字号
  不低于6px；回执须为 `read`／`still` 状态且Chrome可用，readability／viewerChrome、
  legend／dock不相交及至少10px舞台间距均须通过。
  Archify 3.2 的实际几何可为启用正数Chrome预留，或无需预留的明确 `viewerChromeActive=false`／
  `viewerChromeReserve=0`；后者仍须Dock真实存在、上述间距及零交叠、stage/chrome通过，缺值、
  非布尔、负数及active与reserve不匹配均拒绝，不为满足旧字段强改布局或篡改回执。
  同图源／HTML、当前provenance、deliver身份、四视口记录、截图字节哈希和实际看图审阅继续绑定；
  普通 `ok: true` 或单一布尔声明不能放行。实际浏览器还须确认内容可滚到底、末端节点与文字可达，
  无 `overflow: hidden`／clip 截断或dock遮挡；不同Reader显示状态的高度分别留证，不改写原始回执来对齐。
- 检查当前 canonical/module Markdown 和生成 index.html 的本地链接；不扩展为清理历史文档。
- 检查根 `README.md` 的本地链接；触发代码/包清单改动时核对 README 复核回执是否进入变更集，
  并验证 `updated` 与 README 变更之间的条件关系。
- 对 README 门禁配置执行固定路径与固定触发集合校验，不能通过删项、加重复项或改指向缩小门禁。
- 对全部受跟踪 Markdown 执行状态分类；同一主题只允许一个 current 权威，当前文档的相对链接与锚点必须存在。
- 对当前文档拒绝已知退役命令；`docs/generated/py_file_index.md` 必须与生成器输出完全一致。
- 检查 docs-only、普通 Web、安装面、Windows、Tabbit 与 Desktop 的 workflow 路由；自动 workflow
  必须有 concurrency、取消旧运行和超时，Web artifact 保留期不得超过 3 天。Research Web macOS
  Bootstrap 只处理 macOS launcher 与共享安装/runtime；policy 对共享安装/runtime、Windows launcher、
  路径/编码/进程和本机集成条件选择 Windows gate，但 Windows workflow 只允许 Windows 真机携带
  exact SHA 的 `workflow_dispatch`，Mac PR/push 不触发。Tabbit 仍保持独立手动入口。

每个变化模块组在本次任务的 `.ai/reports/*.md` 中写入可机读标记，例如：

```html
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅增加只读设置入口，既有研究请求与文件预览边界保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"changed","reason":"新增离线一致性检查和隔离HTML入口，08图记录实际接线。","diagrams":["08-iteration-docs"]} -->
```

检查器只读取 changed-file 集内的任务报告；历史报告不会覆盖本次决定。同组最后一个标记生效；`changed` 必须列出组内实际变化的图源，`unchanged` 必须有具体原因。
文件和字符串匹配不能证明说明与箭头语义正确，人工源码/图文审查仍是独立交付条件。
自动回执的 `visualReview: pending` 不被检查器改写成伪造的人工通过。

## 只读 Web 入口

设置页固定链接 `/api/research/documentation/index.html`，用新页和
`rel="noopener noreferrer"` 隔离 opener；不自动触发模型或任何能力操作。
`app/research_web/documentation.py` 仅允许 index、API Atlas 与登记后显式加入允许列表的图 HTML 文件名，根目录固定为
`outputs/research-web-architecture/`。不提供 Markdown、JSON 回执、截图、目录浏览或任意路径读取。
缺失/非法文件返回无路径泄漏的 `documentation_unavailable` 404。

目录逐级以 `O_NOFOLLOW` 打开，最终文件拒绝符号链接/硬链接并检查普通文件类型及 4 MiB 上限；
通过已打开描述符读取全部响应字节，避免先校验后按路径重开的竞争窗口。此路径使用 POSIX
文件描述符能力，未做 Windows/桌面支持声明。

只有成功的固定文档路由保留自己的 CSP：`sandbox allow-scripts`，无 `allow-same-origin`，
无网络连接、表单提交或 base URL 权限；只允许内联 viewer 脚本、样式与 data 图片。
原产品 `script-src 'self'` 与研究文件的空 sandbox 预览政策不变。图页响应另附固定返回导航（阅读起点、模块说明和 API Atlas），只组合可信常量，不读取请求指定文件。该导航不改写磁盘 HTML/Archify 哈希，截图证据仍绑定独立生成物；Web 导航另做浏览器验证。
图册的 opaque origin 会让
相对图页链接带 `Sec-Fetch-Site: cross-site`：中间件仅对固定公开 HTML 允许列表（入口、API Atlas 与已登记图）的 GET 请求提供
窄例外，且须同时满足 `Sec-Fetch-Mode: navigate`、`Sec-Fetch-Dest: document` 和
`Sec-Fetch-User: ?1`。跨站 fetch、iframe、非 GET、未知路径和研究 API 仍拒绝；不开放 CORS。
no-store、no-referrer、nosniff 仍由现有中间件执行。

## 架构阅读工作台

首页沿用主产品的真实品牌图案、系统/PingFang字体、白/暖灰与暖炭黑主题。桌面侧栏固定显示既有阅读层次，窄屏改为可展开目录；所有层次、`#top`、`#module-*`、图页与API分类链接保持稳定。

搜索只过滤当前HTML已生成的图和模块；范围包含标题、职责、源码/测试/说明路径及API领域，不联网、不读取仓库文件或触发模型。结果数量、空状态和清除按钮跟随可见条目。模块先显示职责、图、权威说明与API，源码与测试在原生details中按需展开；短文件名的可访问名称和title仍保留完整仓库路径。

主题可跟随系统或在此页切换浅/深色，密度可选舒适/紧凑。opaque sandbox中不使用localStorage、cookie或外部持久化；设置不改动产品主题或用户配置。图案嵌入原PNG字节的data URI，受固定路径、别名拒绝、128KiB和PNG签名约束；不放宽CSP或增加资源路由。JavaScript未运行时显示明确说明，控件初始禁用，静态目录和所有链接继续可用；初始化失败保持静态阅读并显示告警。

## 测试与日志

首页与 API Atlas 由 `scripts/build_research_web_api_atlas.mjs` 从同一清单离线生成；`--check` 比较完整内容，缺失或过期时列出文件并非零退出，且不写页面、日志或工作区。唯一接口按 Method + Path 去重，源码声明保留不同声明位置；领域筛选不改变收录范围。研究框架、集成协调器与自动化分别分类。模块卡片复用 groups，固定源码版本的仓库链接连接说明、源码和测试，不提供本地 Markdown/源码浏览服务。只包含 Method、路径、领域和仓库相对源码，不访问运行服务或外网。`/mcp/` 路由单独归类为 `MCP Registry`，避免把只读 Registry 同步、目录浏览和 Publisher 外部交接混入普通能力目录。

`tests/javascript/research_web_architecture.test.mjs` 构造独立临时十图 fixture，验证有效输入，
源码无说明、未映射模块、失效接口/前缀、图源或 HTML 与旧回执、缺图、断链、丢失截图和
旧人工哈希等负向案例；同一行为测试还覆盖缺少 README 回执、`updated` 漏改 README、无效或
空白 `unchanged`、合法两种结论及根 README 断链。fixture 的文本图片不是实际视觉证据，不进入生成文档目录。
`tests/javascript/documentation_governance.test.mjs` 验证未分类文件、重复权威、断链、缺锚点与退役命令；
`tests/javascript/actions_quota_governance.test.mjs` 验证 Actions 路由、平台边界、并发、超时和证据保留；
`tests/scripts/test_generate_py_file_index.py` 验证生成结果的确定性与公开结构漂移；
`tests/research_web/test_doc_sync.py` 验证 Python 聚合入口和 Git 失败边界；
`tests/research_web/test_documentation.py` 验证路由、CSP、穿越、链接、缺失及离线访问。
`tests/javascript/research_web_tabbit_workflow.test.mjs` 由同一快速 Project Constraints CI 执行，
只验证耗时 Tabbit 双平台矩阵保持 `workflow_dispatch` 手动触发，不运行该矩阵本身。

架构与治理 CLI 将非敏感计数和错误代码分别写入 `logs/research-architecture-check.jsonl` 与
`logs/documentation-governance.jsonl`；
后端与 Python 入口使用项目日志设施，不记录请求输入、秘密或任意异常文件路径。
单元测试不能代替真实浏览器脚本交互、人工看图或模型/平台验收；这三类证据应分别记录。

生成路径逐级 lstat，悬空符号链接也拒绝；所有输出及日志在生成写入前统一检查。门禁另比较 Python 静态 HTML 允许列表与入口、Atlas 和全部登记视图的集合，新增图不得遗漏服务路由或多开私有文件入口。

Windows Native 尚无已验证的安全文档 reader：缺少 POSIX no-follow/dir_fd primitive 时返回 501 documentation_platform_unsupported，Doctor 说明同一边界。Mac/Linux 的允许列表、单硬链接、大小上限与 opaque CSP 保持。

API Atlas 采用领域目录与单列表查阅，领域、Method 和关键词联合筛选；筛选统计分别计算唯一 Method + Path 与源码声明，重复声明保留独立行。主题和密度仅为页内状态，源码完整路径保留在链接的可访问名称与提示中，窄屏使用领域选择器；分类 URL 参数及原搜索/分类 DOM 合同保留。无外部资源、接口调试请求或存储依赖。

<!-- 2026-11-30 文档中心同步与深色模式图标修复 -->
2026-11-30 同步 Wind 七域 10 个业务工具、Phase 2 美国官方 FRED 宏观序列与声明式路由说明至文档中心，并将深色模式下左上角品牌图标统一为 `brightness(0) invert(1)` 纯白；未改变页面清单、CSP 或路由结构。

<!-- 2026-11-30 PyTorch 布局优化与七域分章 -->
2026-11-30 优化文档中心左侧栏紧贴视口左边缘并展开 Wind 七域子导航、修复表格代码标识折行，按七域分章补全全部 10 个业务工具的签名、底层数据源、参数与调用示例；页面清单与 CSP 不变。

<!-- 2026-11-30 PyTorch 单行折叠侧栏与编写维护规范 -->
2026-11-30 将 `API 参考手册` 与 `MCP 工具参考` 侧栏折叠收拢为 PyTorch 单行固定宽度（`scrollbar-gutter: stable`）+ 内联 SVG 箭头，将 MCP 工具参考拆分为总览→业务域→单工具三级子页并在 `DOCUMENT_NAMES` 同步登记 16 个只读子页，同时在 `docs/manual/writing-guide.md` 固化编写与维护规范；目录隔离与 CSP 不变。

MCP 手册按「数据工具（DataHub Tools）」统一命名列出 10 个业务域（48 个业务工具，按 `docs/manual/datahub-tools-catalog.json` 渲染四态可用性徽章）及 10 个 `rwb_*` MCP 协议配套工具；`Skills（研究技能）` 收录 89 项产品内置能力包（75 项 `skill` 含 33 项投资大师、4 项 `workflow`、10 项 `method`），并在各条目逐项渲染来自 `docs/manual/skill-reference.md` 的 5A 就绪状态徽章。58 个三级子页（10 域 + 48 单工具）均已在构建清单、文档提供器及验证范围同步登记，已下线工具与路由不再保留说明。

<!-- 2026-12-03 Phase 1 SSOT 文档中心同步 -->
2026-12-03 将文档中心重命名并对齐为「数据工具（DataHub Tools）」与「Skills（研究技能）」，`scripts/documentation_center.py` 保持默认 `build` 路径 100% 标准库纯离线执行，并新增 `--sync` 子命令从 live 源码同步生成 `api-reference.json`（454 操作 / 433 参数 / 9+445 响应口径）、`datahub-tools-catalog.json`（52 工具四态可用性）与 `skill-reference.md`（89 能力包及 22 项 `data_contract_missing` 5A 状态）。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：静态文档中心同步扩展至 9 域 63 业务工具与 10 个 `rwb_*` 协议配套工具，并更新 `DOCUMENT_NAMES` 与 `datahub-tools-catalog.json`。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->
<!-- sync-note 2026-12-10: DataHub 业务工具体系收敛为 10 域 47 规范工具（移除全部 qa_only/planned 占位），接入华源金工 MySQL、国盛金工 GSDatabase 与知丘 31 数据集多账号池，同步更新运行时 schema、Skills、文档中心 `reference-datahub-tools` 及客户端工具名引用，架构拓扑保持不变。 -->
<!-- sync-note 2026-12-14: 在 `scripts/documentation_center.py` 与 `scripts/build_research_web_api_atlas.mjs` 将 `/api/research/pit-cockpit` 映射至 `frameworks`（「研究框架」）并执行 `--sync .` 与 Atlas 构建（503 操作 / 511 参数），文档中心结构、页面清单与 CSP 边界保持不变。 -->
<!-- sync-note 2026-12-21: 在 `scripts/documentation_center.py` 与 `scripts/build_research_web_api_atlas.mjs` 将 `/api/research/logic` 映射至 `frameworks`（「研究框架」）并执行 `--sync .` 与 Atlas 构建（610 操作 / 678 参数），文档中心结构、页面清单与 CSP 边界保持不变。 -->
<!-- sync-note 2026-12-26: 在 `scripts/documentation_center.py` 与 `scripts/build_research_web_api_atlas.mjs` 将 `/api/research/datahub/` 映射至 `datahub`（「DataHub 与交接」）并执行 `--sync .` 与 Atlas 构建（792 操作 / 870 参数），文档中心结构、页面清单与 CSP 边界保持不变。 -->

Analytics 试算接口按 `/api/research/analytics/` 前缀归入研究框架，手册与 API Atlas 共用该分类。
<!-- sync-note 2026-12-26: 在 `scripts/documentation_center.py` 与 `scripts/build_research_web_api_atlas.mjs` 将 `/api/research/datahub/onboarding/*` 归入 `datahub`（「DataHub 与交接」）并同步 `--sync .`、Atlas 与 `py_file_index.md`（761 操作 / 853 参数）。 -->
<!-- sync-note 2026-12-31: Swarm Wave 3 扩展 `scripts/check_research_architecture.mjs` 识别 `gateway.py` 显式导入并注册的 `gateway_parts/*_routes.py` 子模块与 `gateway_parts/proxy_routes.py` 条件代理契约，并同步 `architecture-map.json`、`--sync .`、API Atlas 与 `py_file_index.md`，页面清单与 CSP 边界保持不变。 -->
<!-- sync-note 2026-12-31: Swarm Wave 6 扩展 `scripts/check_research_architecture.mjs` 识别 `main.py` 显式委托的 `main_parts/{routers,resident}.py` 与 `mcp_bridge.py` 委托的 `mcp_bridge_parts/local_router.py`，同步登记 11 项 `/api/research/platform/*` 与 14 项私网网关新路由至 `architecture-map.json`、`docs/manual/*`、API Atlas 与 `py_file_index.md`（OpenAPI 886 操作 / 970 参数），页面清单与 CSP 边界保持不变。 -->
