# Research Web Tabbit 集成

Tabbit 读取到会议排期后，可用 `get_earnings_transcript` 的 `conf_calendar` 按起始日和条数查会议日历。需要公司纪要时改用 `meeting`，另行核对主体、日期及原文授权。

研究会话按 `enabledTools` 注册可见工具。工具说明中的来源和凭据状态仅供查阅，Tabbit 页面读取仍需单独授权。

DSH 拒绝无效的指数成分日期或分页时，调用者应更正参数。此类失败不会触发 Tabbit 会话。

知丘盈利预测拒绝港美股代码时，工具返回参数错误。此结果不会启动浏览器或授予页面读取权限。

工具目录新增的还原与基金参考视图只扩展 DataHub 参数，不改变 Tabbit 授权，也不接受任意外部链接。

> **2026-12-08 DataHub 运行时工具清单同步核对**：`runtime/datahub-tools-schema.json` 同步 `get_stock_kline.adjustment` 复权选项定义，不涉及 Tabbit Profile、页面授权、claim、一次性正文 token 或浏览器审批边界。

股市分析 Skill 可使用用户提供的材料。需要打开外部公告或网页时，适用现有浏览器和来源审批。

知识单轮的可信 caller 由原生执行元数据注入，正式读取要求获准根会话当前首 turn；这个身份检查不授权 Tabbit、任意 URL、浏览器工具或目录访问。普通浏览器审批、来源工具和 current 资料读取保留原边界，正式 scope 失败不借浏览器或 current 降级，见[单轮资料合同](research-web-weknora.md#host-批准范围的单轮研究)。

当前知识工具只沿既有Host/DataKey读取当前会话授权的命中片段，不启用Tabbit或赋予浏览器、任意URL和目录访问权限。云端模型所需片段与本机原件分开，读取继续复核身份、版本和来源选择。见[资料合同](research-web-weknora.md)。

周报13工具范围不授予tabbit_browser或额外MCP；已有Tabbit批准流程和普通Native会话范围不变。允许的新闻/网页取证走现有DataHub及research_read_source保留出处；本修复不操作浏览器、不用未访问URL充证据。

华安ETF周报继续使用唯一DSH执行和原Host质量门；模板渲染脚本只接收Host注入的绝对
`SESSION_ROOT`，不放宽沙箱的目录或浏览器权限。Wind Client API的私有取数不启用Tabbit，
真实网页观点仍须当前任务允许的来源及实际读取证据。离线合成数据贯通不证明浏览器、模型、
Wind或Office真实运行，缺少来源不得由训练知识补成本周事实；服务器profile的宿主浏览器拒绝保持。

DataHub的purpose/quality/as_of与稳定错误代码仅扩展既有原生数值工具桥，未改变Tabbit正文抓取、DNS/TLS、网页证据或报告质量授权。数据库命中和公开SDK取数不能代替网页正文或真实模型证明，Tabbit凭据不进入公开SDK最小环境。


2026-10-22 插件浏览器只是管理与审核界面，不将Tabbit/Codex/Claude宿主API映射为通用执行权限；不存在的专有页面/云API明确unsupported。原Tabbit工具、来源、授权与会话范围保持，受控指令工具不能执行浏览器或Shell。详见[插件合同](research-web-plugins.md)。

本次工具schema兼容修复不调用Tabbit或浏览器，供应商请求序列化回归使用本地fake fetch，不接真实凭据或网络。原正文取证、来源登记和授权边界不变。

自由分析引用、精确计算与渲染复核不调用Tabbit或浏览器，不新增联网、凭据或目录权限。审计附件只来自当前任务实际观测和报告底稿；原服务器profile及来源授权继续适用。

系统计算配方和格式器不调用Tabbit或网络；只读SDK的新增计算模块仍受固定文件清单及原沙箱限制。网页取证仍走已登记来源和原DNS/TLS规则，不复用其他会话授权，自动化及服务器profile边界保持。

报告提示分流不增加浏览器调用或授权，不把独立Python检查变成联网能力；服务器profile仍拒绝宿主Tabbit，业务观测须来自当前允许资料。

原 script 工具的 report_plan 数据参数不获得浏览器能力，也不改变服务器 profile 对宿主 Tabbit 的拒绝；有界算术和报告组装不联网、不复用其他用户标签授权。

research_read_source 不使用或启用 Tabbit，不改变既有浏览器授权和网页读取设置。它只在私有 Host 桥中读取已登记的公开 HTTPS 来源，拒绝私网和凭据；受信身份、有限网络进程、取消回收与实际字节保全见安全合同。

私网邀请制服务器 profile 明确禁用 Tabbit/宿主浏览器：前端隐藏入口，后端路由与原生 guard 拒绝访问，不将 Mac mini 的标签授权共享给用户。以下 Tabbit 合同继续仅适用于原单用户实例；服务器登录、文件或模型配置不能替代浏览器授权，也不新增远程用户设备桥接。

FinGPT 的研究策略与质量检查不扩大 Tabbit 权限；页面正文只有经现有授权和实际读取才可作为来源，检索摘要或建议链接不冒充读取结果。停止、私有认证和写操作审批沿原合同。

Claw 日程长句试跑识别只影响Host对该任务的执行意图核验，不授予Tabbit、MCP或外发权限。工具步骤复用共享无填充SVG图标；展开、问题选择及回答回执仍按既有浏览器事件处理，不调用额外浏览器执行引擎。

融合后的研究 persona 保留 Tabbit 只读声明、写操作逐次审批及禁止插件安装的约束。
上下文压缩不改变 Tabbit 启用状态、实时标签显式选择或一次性 marker 的生命周期。


Hot正式执行复用既有ResearchService.send；没有扩大Tabbit工具、浏览器审批或claim权限。
官方零重试配置不授予浏览器或付费外部工具访问，冻结研究与浏览器授权仍分开。

Hot流预算插件与Tabbit共用既有Runtime，保留原浏览器审批、claim及工具guard。
新私有HTTP请求仅用于根Hot归属和模型账本，不注册浏览器工具或读取浏览器内容。

显式docker-text验收模式关闭Tabbit并拒绝所有工具与附件；普通研究的Tabbit配置和审批保持不变。预算测试不认证宿主浏览器或网页已读取。

研究 preset 新增原生 Todo 只放行 `todo_write`；Tabbit browser/web_fetch 的独立开关、
审批和安装拒绝保持原样。计划投影不调用浏览器、不抓取标签页，也不从 Todo 内容推断网页
已读取或来源已验证；原生计划集成通过不能替代 Tabbit 真实浏览器验收。


Docker 模型主密钥与密文不用于 Tabbit Cookie、claim 或浏览器授权；文本凭据闭环不证明
宿主浏览器可调用，现有 Native 授权和一次性 token 语义保持。

研究prompt中的当前时钟不证明Tabbit标签页被选择、访问或已提取全文；来源仍须实际marker与执行证据。DataHub搜索不可用时不能隐式获得Tabbit权限。Claw侧栏/底部菜单/文件预览修复未增加浏览器授权，Tabbit运行配置与安装步骤保持原合同。

研究型 Automation 执行追问复用保存的工具/来源范围，不携带普通草稿恢复的 Tabbit 选择或授权。Claw 回答过程调查不能作为复制 Chrome 登录态、读取 Cookie、修改扩展或开放调试端口的许可；参考观察通道失败按独立证据缺口记录。

本轮 Claw 日程采用直接 `research_task`（schema_version=1），锁定研究描述、模型、输出要求、资料与工具白名单。用户确认创建并启用后才生效，创建不立即运行；旧 Skill/Workflow/报告任务保持兼容。修改以同一 ID、expected_version 和变更确认卡生成新定义版本，Run 保留不可变 definition_snapshot；手动试跑与 schedule 触发分别记录，不改下一次计划时间。能力与连接管理统一在能力中心，Claw 仅选择能力，Agent 日程使用独立表格。DSH 仍是唯一研究引擎，Automation 仍是唯一调度层。


显式 Docker 模型加密文件桥继续与 Tabbit/Host 浏览器认证分离。模型 ref 不进入
`.browser-credentials.yaml` 或 readRecord/modifyRecord；模型配置、清除和生成测试不会
迁移 Cookie、打开浏览器权限或将 Docker 中不可用的宿主 Tabbit 提升为可调用。

Claw 项目分组与日程提出工具不读取浏览器会话、Cookie或实时标签；原 Tabbit 显式选择、一次性 marker 和审批边界保持不变。跨会话文件引用不会携带来源会话 Tabbit 授权。

macOS 异根 Native 记录认证仅复核启动者的标准产品根、PID 与 listener；不会访问浏览器
标签、URL、Cookie、正文或 Tabbit claim。调用内 lease/FD 证明不成为浏览器授权；原会话
审批与一次性 token 保持，容器健康仍不证明宿主 Tabbit 可调用。

Python 质量整理保持 Tabbit 的延迟加载与授权边界；同步回调显式绑定不读取浏览器内容，
格式/类型检查不构成 Tabbit 可调用性证明。

Host认证bootstrap在任何Tabbit配置加载前核对规范化RWB_RUNTIME_STATE及其auth.json精确绑定；失败时拒绝该认证交接，不读取浏览器秘密，也不改变Tabbit的claim、一次性token或审批合同。

模型设置与Tabbit配置仍分别保存。模型默认更新只作用于新会话，活动任务阻止共享模型凭据更新；最小模型生成测试使用无浏览器工具的框架解释preset，不读取标签页或申请Tabbit授权。研究工具子进程测试注入修复不改变Tabbit的实例选择、只读声明、claim、token或原生审批。

research-tools 的未声明 Cordis getter 修复仅限执行器选择，不增加注入或更改 preset；不读取
Tabbit 会话、claim 或模型密钥。实际插件加载和新 session 成功仍须真实 Runtime 证据。

Native installer 进入 owned venv 后同次持锁创建并启动，不继承 Tabbit 会话/claim；
no-start/跨调用不持久化 fresh 或浏览器授权，实际浏览器能力仍须独立证明。

Native 缺失账本的监听核验不申请 Tabbit claim 或读取浏览器内容；未知或同数据根的
监听者使生命周期失败关闭，只有已验证的端点才进入后续浏览器集成。

产品监听的不同 checkout 不构成不同研究数据根证明；未知根的 Web/DSH 仍阻止启动，
不读取浏览器会话、进程环境或秘密来绕过，也不把独立 fresh-root 验收称为 canonical 往返。

fresh 失败恢复仅核验本次对象退出与原 OS 监听身份，不读取 Tabbit 会话或授权；恢复证明
只用于 controls/endpoint 回滚，不能当作浏览器能力或下一次启动权限。

macOS实际端点与控制origin事务不改变Tabbit授权、claim和浏览器归属；Native使用本次已验证的
回环Web/Runtime端点，Docker动态宿主Web端口不会将宿主Tabbit能力带入容器。

Docker 部署不会把宿主 Tabbit 的 launcher、已登录浏览器实例、会话或页面 claim 带进容器；
容器健康仅证明 Web/DSH 服务就绪。Native 原有供应归档、授权、只读声明、一次性正文 token
和写操作审批合同继续适用。模式切换不复制 Tabbit 授权，也不把浏览器能力标为可调用；
Windows Docker 当前还受凭据目录 ACL 失败关闭边界约束。

2026-09-29 启动稳定性变更增加 Web/DSH ready 与页面静态资源检查，但不会自动连接、授权或使用
Tabbit。Doctor 的产品 ready 不代表浏览器实例在线，也不读取标签、URL、Cookie 或正文；Tabbit
仍由独立的 Runtime 状态、会话授权、实时 claim、一次性 token 与写操作审批约束。
未安装环境中的顶层 `rwb --help` 仅打印静态诊断指引，不加载 Tabbit Profile、读取标签
或申请浏览器授权；本轮 CI 修复不改变本页运行时合同。

Web 一键安装固定 Node 支持范围与同一个 DSH 提交/构建闭包，但不下载或升级 Tabbit，也不改变
其 Profile、实时 claim、一次性正文 token、只读声明或写操作审批。Doctor 只报告 Runtime/端口
健康，不读取标签标题、URL、Cookie 或正文。
纯 `rwb web status` 不加载 DSH 启动、Capability、MCP 或 Tabbit Profile 功能图；Doctor 与实际 Runtime
启动仍按既有流程验证构建闭包、Profile 和 Tabbit 供应包。
安装阶段的 Web import readiness 不启动 DSH 或 Tabbit，不访问浏览器实例，也不创建页面授权或正文
token；它只证明 checkout 的 Web 入口可由新环境加载。
`rwb web start` 在 spawn 前要求 Doctor 安装事实通过；失败时不会加载 Tabbit Profile、claim 页面或
创建正文 token，并只返回安装 issue 与安装器指引。该门禁不新增 Tabbit 权限或浏览器探测。
安装器选中的受支持 Node 同时用于 DSH/Tabbit 构建子进程；Runtime build lock 仅绑定已验证闭包，
不会改变 Tabbit 供应归档、页面授权、claim 或一次性正文 token。
空白 Runtime Home 会先由固定 DSH 模板创建 `profiles/web/package.json`，随后才追加经清单校验的
`dsh-tabbit` 与适配器；开发机残留 Profile 不再是首次安装前提。

Goldar 框架解释与深度验证沿用同一个专属 DSH，但其 `framework-explain` / `framework-verify` 预设不装配 Tabbit；框架 Bot 不读取用户浏览器标签，也不改变本页 claim、授权和正文生命周期。

## 范围

Research Web 在私有 DSH Web Profile 中固定加载 `dsh-tabbit` 0.3.4 和
`research-tabbit-adapter`。供应归档、MIT License、官方源码提交、SHA-256、npm integrity 与文件清单
位于 `vendor/dsh-tabbit/0.3.4/`。Runtime 启动时先校验归档，再复制到私有
`runtime/home/profiles/node_modules/`；仓库属性固定供应目录原始字节，避免 Windows 换行转换改变
License 摘要。不从网络下载、安装或升级 Tabbit，也不放宽 manifest 校验。

Profile bundle 顺序固定为 `base`、`web-app`、`dsh-tabbit`、
`research-tabbit-adapter`。`tabbit-installer` 始终禁用，guard 同时拒绝安装/更新工具。
缺少 launcher、浏览器离线、版本低于 1.9.0 或多实例未选择时只返回诊断。包要求运行
Node `^22.19.0 || ^24.0.0`；Node 23 和 25+ 不受支持。

DSH 的状态、Profile 和凭据仍由私有 `DSH_HOME` 隔离；启动环境只保留宿主的 `HOME`，并在
Windows 上按存在性保留 `USERPROFILE`、`LOCALAPPDATA`，供官方插件定位浏览器拥有的 launcher
与实例登记。该路径白名单不改变 DSH 数据目录，也不把 Cookie 或页面数据复制进产品目录。

npm 归档成员与供应清单始终按 `PurePosixPath` 比较；通过链接和路径穿越检查后才转换为本机路径。
overlay 中的 adapter 入口始终使用 `/`，避免 Windows 路径分隔符改变 DSH 配置语义。

能力工作区的 `#/skills?kind=tool&view=market` MCP Registry 目录与 Tabbit 只共用 Research Web
路由外壳，不复用 Tabbit 授权、候选或 claim 状态。进入能力工作区时会先清空尚未提交的 Tabbit
菜单请求；Registry 浏览保持只读，也不会改变本节约定的页面访问授权与实时 claim 生命周期。
Phase 2B 启用 MCP Runtime 后，专属 DSH composition 会额外加载经 Host 校验的命名空间 MCP 工具，
但这些工具不进入 `research-tabbit-adapter`，也不复用 Tabbit 的页面访问授权、实例选择、claim 或
一次性正文 token。MCP Runtime 的启停只重建其独立激活清单；Tabbit 仍按本页既有配置和授权状态运行。

## 配置与状态

设置 → 本地集成提供两个独立开关：

- 浏览器自动化默认开启；
- Tabbit 接管 `web_fetch` 默认关闭，开启时浏览器自动化必须同时开启。

配置原子写入 `<RESEARCH_DATA_HOME>/.control/tabbit.json`，权限为当前用户可读写。
文本固定使用 UTF-8；POSIX 以 `fchmod` 收紧临时文件权限，Windows 使用兼容权限处理并在关闭
文件句柄后才原子替换。关闭、清理失败只写入稳定错误类型，不覆盖最初的保存异常。
Windows 启动 Web 时读取的 DSH 认证文件不使用 POSIX mode bit 作为 ACL 证明，而是拒绝重解析点、
非普通文件、硬链接和打开前后身份变化；这不改变 Cookie 格式或 Tabbit 授权生命周期。
更改只影响下一次 Runtime 启动并返回 `restart_required=true`。活动研究期间既有 Runtime
重启门禁仍会拒绝重启，因此配置保持待应用，不会中断任务。多个在线实例时必须选择一个
16 位大写十六进制实例 ID。

统一集成状态同时保留 Tabbit 的“已保存配置”和当前 Runtime “已应用配置”，并单独展示
`restart_required`。重新检测只刷新诊断事实，不把待应用配置冒充已生效；旧快照恢复时只接受
白名单状态与版本格式，发现遗留敏感字段会先原子清洗再向 DataHub 恢复其他状态。

只读命令 `rwb web tabbit-status` 输出状态、版本、开关、在线实例数量和是否需要重启；它不输出
路径、Cookie、标签标题、URL 或正文。状态枚举为 `ready`、`disabled`、`launcher_missing`、
`browser_offline`、`unsupported_version`、`instance_selection_required`、`error`。

## API

| 方法 | 路径 | 行为 |
| --- | --- | --- |
| `GET` | `/api/research/runtime/tabbit` | 返回安全状态、版本、CLI/launcher 可用性、实例数量、选中实例和重启标记 |
| `PUT` | `/api/research/runtime/tabbit` | 保存 `browser_enabled`、`web_fetch_enabled` 和可选 `instance_id` |
| `POST` | `/api/research/sessions/{sid}/tabbit-access` | 对当前会话和当前 BFF/Runtime 生命周期批准或拒绝页面访问 |
| `GET` | `/api/research/sessions/{sid}/tabbit-tabs?q=&limit=50` | 授权后列出所选实例内可 claim 的 HTTP(S) 标签页 |

消息请求可包含按用户选择顺序排列的
`tabbit_tabs: [{tab_id, instance_id}]`，最多 8 个且不可重复，并必须包含
`tabbit_live_confirmed: true`。缺少二次确认返回
`409 tabbit_claim_confirmation_required`。发送前后端重新读取 Runtime 标签清单并核对
tab ID、实例、协议和 `available` 状态；标题和 URL 不作为浏览器提交字段。

## 实时 claim 与上下文

输入框只有在用户键入 `@` 展开菜单时才请求候选，不在后台预取。首次展开先请求当前会话授权；
可按标题或 URL 过滤 50 项，支持上下键、Enter、Escape、加载/不可用状态和最多 8 个可移除 chip，
并与 `/` 能力菜单和附件共存。发送前二次确认会说明标签临时移入代理任务且分组可能改变；授权、
claim 或提取失败都会阻止发送并保留正文与 chips。

适配器只复用官方插件注入的唯一 `ctx.tabbit` 执行器，不创建第二套 Playwright 或 CLI 链路。
任务名为 `rwb-mention-<session4>-<request8>`；选中标签原子 claim 后在一次只读 evaluate 中依序
读取实时标题、URL 和 DOM 正文。官方 `pages()` 不保证返回 claim 顺序，因此适配器用发送前的
可信清单把结果恢复为用户选择顺序；标题与 URL 均相同而无法唯一映射时在 claim 前失败关闭。
每页最多 60,000 字符、全部标签合计最多 120,000 字符；公平
上限为 `min(60000, floor(120000 / 标签数))`，截断内容显式标记。

无论提取成功或失败，适配器都会在 `finally` 调用 `finishTask(task, {keep:true})`。标签页保持打开，
但不保证恢复原分组。claim、提取或 finish 任一步失败都不会提交消息；若 DSH 是否受理未知，沿用
现有幂等策略且不自动重试。

正文只存在适配器进程内存。消息仅携带绑定会话、单次消费、10 分钟过期的短 token；
`agent/pre-step` 消费 token 后将正文注入为默认折叠的插件上下文。跨会话、过期、重复或已消费 token
均拒绝。日志只记录会话 ID、数量、阶段、耗时和稳定错误码，不记录标题、URL、正文或执行代码。

## 只读与审批边界

会话页面访问获批后，Research Workbench 发起的实时 DOM 提取自动带 `read_only:true`。其他
`tabbit_browser` 调用缺少该字段或字段为 false 时触发原生逐次审批。系统提示禁止把写操作伪装为
只读；但官方工具可以执行任意 Playwright 代码，因此 `read_only` 是调用方声明，不是静态强制证明。
用户批准只读调用前仍应核对任务意图；写入页面、账号或外部系统的操作必须走逐次审批。

## 验证边界

Python/API、Node adapter、前端交互和 Runtime staging 可用模拟 Runtime 在原生 macOS/Windows CI
验证，但这不证明真实浏览器可用。为缩短普通迭代等待时间，`Research Web Tabbit Verify` 当前暂停
`push` 和 `pull_request` 自动触发，只保留 `workflow_dispatch`；需要变更或重新声明 Tabbit 平台契约时，
必须手动运行并等待原生 macOS/Windows 作业通过。真实 macOS 验收继续覆盖状态诊断、首次授权、
1/8 页实时 DOM、动态表单内容、二次确认、标签保持打开、失败保留草稿、只读自动执行、写操作审批、
`web_fetch` 开关和缺失/旧版指引。
Windows Profile 的 pnpm 模块回退使用目录 junction；Runtime 启动校验必须像 POSIX symlink 一样解析
并限制其最终目标仍在固定 DSH 源码树内，不能把合法 junction 误报为“模块目录为空”。

2026-09-10 的真实 macOS 验收使用 Apple Silicon、官方签名并公证的 Tabbit 1.13.24.0、可用
`tabbit-cli` 和一个在线实例，以上旅程均已通过。Windows Tabbit 契约仍由手动触发的原生 CI 验证
Runtime staging 与路径语义；真实 Windows Tabbit 浏览器尚未验证。暂停自动触发不等于降低验证标准，
也不改变通用桌面 Windows 发布前仍需真实安装级冒烟的门禁。Research Workbench 本身仍不下载或
升级 Tabbit。

设置页与 Office/Wind 本机诊断共存时，Tabbit 仍只读取自身 Runtime 状态与配置；本机软件发现或真实验证的忙碌态不会改变 Tabbit 开关、实例选择或重启标记，Tabbit 的健康结果也不会参与 Office/Wind 的可调用结论。Office/Wind 验证副本迁入对应 Office 容器只改变本机文件访问边界，不改变 Tabbit 的页面授权、claim、一次性 token 或浏览器数据生命周期。

Phase 2C Automation 通过独立 Claw 会话复用同一 Research Service，但不自动申请 Tabbit 页面访问、
不保存标签正文或页面授权，也不改变实时 claim、一次性 token 与写操作审批契约。

Office/Wind 显式验证证据在 TTL 截止时刻即失效，零 TTL 不会留下可调用状态；Workbook 阶段 timeout 的 170 秒确定性上限只保证 180 秒总预算中的 10 秒协调余量，不改变 Tabbit 的独立授权、会话或浏览器运行时边界。

2026-09-11 本机集成 Wind 改为复用已登录 Excel 并只操作独占空白工作簿执行最小公式心跳，不再以某份报告工作簿代表插件状态。该变化只收紧 Wind 验证与进程所有权边界，不改变 Tabbit 的页面授权、claim、一次性 token、标签保持、实时正文或浏览器数据生命周期。

MCP Runtime 与 Automation 默认启用不自动授权 Tabbit，也不把浏览器工具加入无人值守 allowlist；Tabbit 的实时页面授权、一次性 token 与写操作审批继续独立生效。

研究框架的“解释”预设固定无工具；“深度验证”虽可使用已授权的只读研究工具，但不会自动申请 Tabbit 页面访问、读取当前标签或复用一次性页面 token。框架 slug、章节、缺口与 snapshot revision 的绑定不改变 Tabbit 的独立授权和实时 claim 边界。

2026-09-11 的本机集成格式基线维护不改变 Tabbit 的授权、claim、token 或浏览器运行时边界。

`rwb` 在 Codex Desktop 中固定 bundled Node 后，Tabbit 仍沿用同一受审归档、overlay、授权和一次性 token 边界；该选择仅防止原生 Node 模块 ABI 漂移。

Method 选择不授予 Tabbit 权限，也不会自动添加页面引用、消费一次性正文 token 或改变浏览器 Tool
审批。即使某个 Method 与使用 Tabbit 的业务 Skill 同时采用，页面授权、实时 claim、只读声明和写
操作审批仍分别按原协议核对；方法记录不接收标题、URL、正文或浏览器参数。
2026-09-14 研究脚本 Host 增加全局 FIFO 单执行队列和 Python 3.12/科学计算包 readiness 门禁。
这只收紧 `research_run_script` 的本机 CPU 执行；Tabbit 的页面 claim、一次性正文 token、写审批与
浏览器生命周期不变。脚本槽仅在 child close 后释放；强杀无法确认关闭时 Runtime 保持 busy，避免
后续脚本与残留进程重叠，child `error` 事件也不能替代 close 或解除该状态。
浏览器实例选择保持独立，排队或 `runtime_not_ready` 不会扩大页面访问权限。readiness 对非对象
JSON 等无效探针响应失败关闭，不读取或改变 Tabbit 配置。

同阶段 DataHub Runtime 的 `market_bars` 与 `market_snapshot` 工具增加显式 `asset_type` 上下文；Wind binding 仅接受
`stock`，指数和 ETF 不会按代码形态猜测或改走股票行情。该工具契约不进入 Tabbit 页面请求、claim
或正文 token，Tabbit 也不能提供缺失的资产类型来绕过 Provider 的失败关闭。

2026-09-14 新增的六个 CPU 资讯/事件 Skill 仍只经既有 `research_run_script` 读取会话内相对路径
JSON，并受同一 FIFO、readiness、预算与沙箱限制；它们不调用 Tabbit、不获得浏览器标签正文，也不
改变页面授权、claim、一次性 token、写操作审批或浏览器生命周期。包内计算脚本、schema、映射、
provenance 和 synthetic golden 进入能力不可变版本，不构成新的 Runtime 或浏览器执行节点。
后续严格输入契约、未来数据拒绝和初始 disabled/receipt 启用门禁同样只收紧能力选择与
`research_run_script` 输入；`YYYY-MM-DD`、CNY、无换行分隔符的规范来源哈希 key/value 验证及 psutil 测试采样都不进入浏览器
交互，disabled 六项也不会成为原生 provider candidates，不让 Tabbit 取得新的页面、网络、文件或执行权限。
Stage 2 后续增加的 evidence artifact 派生 receipt、失败关闭旧版迁移、POSIX 逐组件 openat/Windows
final-handle loader 和完整 64 KiB UTF-8 envelope 只作用于六个 CPU Skill 的能力或 sandbox 边界；不改变 Tabbit 的页面
授权、claim、一次性 token、写审批、标签生命周期或浏览器 Runtime。
receipt 对 packaged golden 与 comparison run actual 分别验摘要并做业务 JSON 比较，六 CLI 成功 stdout
也不附加换行；artifact v2 还由宿主登记器 HMAC 绑定 synthetic/actual 输入和固定执行器，登记密钥不
进入 research sandbox。这些收紧仍不读取 Tabbit 标签或复用浏览器证据。

2026-09-15 新增的七个 Stage 3 基金/组合/行业 CPU Skill 继续只通过既有能力目录和
`research_run_script` 工作。它们复用安全相对 JSON、预算、64 KiB 完整输出和 comparison receipt
门禁，全部可发现但默认 disabled；未核验 DataHub 映射为 `callable=false`，单一快照/非杠杆权重、
基准偏离逐条报告期/行业映射等价、景气嵌套投影与拥挤度统一日历总额及至少两个滚动观测约束均只
处理调用方已提供 JSON。基金穿透的层级/cycle 校验和只吃预聚合数据的行业计算不会请求
Tabbit 页面、正文 token 或浏览器证据，也不会扩大 claim、写审批、网络、文件或执行权限。catalog
启动时对 enabled receipt 的重新审计及选择前复核也只会撤下不再可信的能力投影，不读取或改变
Tabbit 的授权、claim、标签、正文 token 与浏览器 Runtime 状态。

2026-09-16 新增的五个 Stage 4 CPU 量化研究 Skill（利率均线、股权风险溢价、风格轮动、平台突破、
缠论确认分型与笔）仍只消费调用方提供的会话内 JSON，并复用既有 `research_run_script`、预算、
不可变版本和 comparison receipt 门禁。它们不调用 Tabbit，不读取页面正文或浏览器证据，也不改变
页面授权、claim、一次性 token、写操作审批或标签生命周期；真实对照证据不足时保持 disabled。

Stage 4 复审增加的 provider-aware series descriptor role/identity/version/tenor 契约、风格独立
golden 和缠论歧义结构负测只收紧计算器已提供 JSON 的等价性判断；官方 JSON Schema 元数据 URI
也不触发远程加载。它们不访问 Tabbit、页面正文、浏览器网络或一次性 token，也不
改变 claim、写操作审批和标签生命周期。

Stage 4 质量复验进一步要求 comparison receipt 的 synthetic/actual 输入不仅路径分离，内容摘要也
必须不同；测试证据同时绑定相同业务记录及 source artifact 摘要，避免用无关文件满足独立性门禁。
缠论结果顶层回传唯一 `asset_id`，混合标的继续失败关闭。这些变化仍只作用于能力证据与离线计算
结果，不读取 Tabbit 页面或扩大其授权、claim、token、网络和写操作边界。

Stage 2 输出 schema 严格化与 event-review 共同交易日收益配对修正仍只处理调用方已提供的离线 JSON；
不读取 Tabbit 标签、页面正文或浏览器证据，也不改变授权、claim、一次性 token 和写操作审批。

## 2026-09-23 稳定性变更回执

非强制重启现在更严格地以已认证 DSH 会话活动阻止中断；各目录刷新只调整独立 pending count、
generation、逐资源 settled 与 latest-request-wins 账本。只有 Research Runtime pending/settled
failure 会在 UI/Composer/submit 显示 connecting/offline；Tabbit 自身既有 `browser_offline` 诊断是
另一契约。Tabbit 的保存配置、Runtime 应用配置、会话授权、实时 claim、一次性正文 token、
`read_only` 声明、写审批和标签生命周期均未变化，也不由本轮本地测试宣称真实浏览器通过。

## 2026-09-28 Windows 停止兼容回执

Windows 受管服务的非强制停止失败现在可升级到既有强制进程树终止；该变化不修改 Tabbit Profile、
浏览器实例选择、页面授权、claim、一次性正文 token、写审批或真实浏览器验收边界。

新版DSH原生Profile解析仍只接受固定源码与受管Tabbit/适配器目录，不改变供应归档、浏览器授权、claim或正文token边界；不能把Runtime启动当成Tabbit实际可调用。

## 设置闭环阶段3：当前能力范围

已声明数据任务不能通过Tabbit网页入口补齐被省略的专业数据；通用任务仍沿既有只读/审批/claim限制。本轮没有浏览器安装、Token读取或Tabbit发现验收扩展。


兼容模型1B文本/流式适配仍由同一受管Runtime执行，不改变Tabbit保存/实际应用或浏览器选择合同；新连接的工具能力未验证，不能由文本生成、服务可达或连接名称提升为Tabbit可调用。

## 本机页的分类与详情

Tabbit设置与诊断保留在本机页的默认折叠详情，仅在全部/浏览器分类显示；Office分类不展示浏览器配置。Office自动验证同意不覆盖Tabbit浏览器调用，原Tabbit配置、审批和Runtime应用边界保持不变。未开启、缺可选组件与已观察异常仍分别显示，由[协调器](architecture/research-web/09-integration-coordinator.md)归因。

Hot冻结FinGPT使用仅本地脚本/文档工具的research-hot-frozen组合，不加载浏览器工具。
普通研究和Claw组合保留Tabbit原审批/claim合同；预算middleware仍核对完整实际请求。

## FinGPT 研究融合 · 2026-10-13

FinGPT 的 web 检索范围同时约束 tabbit_tabs 附加与 tabbit_browser 调用；未选择 web 时拒绝受理。保留 Tabbit 的原 claim、一次性 token、审批与只读限制；FinGPT 原生 Todo/报告投影不会将 Codex 内置浏览器连接证据用作 Tabbit 可调用性证明。

模型服务商配置只调整模型连接索引与Key解析，不更改Tabbit CLI/实例选择、浏览器审批或MCP工具范围。本次浏览器测试只访问回环隔离UI夹具，不调用Tabbit、真实供应商或生产研究。

## 2026-10-23：长期研究档案与机会预警

档案 source 引用只能读取已保存网页字节，并在归档／重读／Prompt 交接时复核原来源权限与 hash；准备继续研究不会重新抓取、认领 Tabbit 页面或自动调用浏览器。实际 Prompt 绑定的 receipt 不扩张用户已选 web 范围，仍沿原 claim、一次性 token、审批和只读规则；截图／浏览器夹具也不认证 Tabbit 或供应商可调用。唯一 DSH 与既有浏览器拓扑保持，详见[档案研究交接](research-web-dossiers.md#http-与研究交接)和[界面发送合同](research-web-dossiers-ui.md)。


2026-10-24：今日发现raw/事件GET与归档URL关系不是Tabbit实时网页取证，不生成web_evidence收据，也不提升原文核验等级。Tabbit的浏览器授权、实时标记和同会话质量绑定保持。

## 2026-10-28：T3组合包集成边界

九包/owned读取Host已授权已保存材料；C6列表与preview/freeze不调用Tabbit或抓网页。capture proof绑定真实HTTP framing/取得字节，不代表实时标签、上游全文/海外覆盖或来源权利。CLS wrapper沿DataHub，query/URL不能变成Tabbit授权，原claim与实时DOM质量链保持。

## 专业协作接入边界（2026-10-28）

既有研究preset增加受控插件，继续使用原生continuable子会话和settlement；不改固定DSH、不创建进程或第二loop，原Native/Docker双进程边界保持。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。
常驻 FinGPT 的执行器由 Native 安装清单和私网配置绑定。Tabbit 能力继续沿已配置会话和既有授权路径使用。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：`runtime/guard.mjs` 补齐 4 个既有核心工具名及 `derivatives_data` / `industry_alt_data` 只读工具白名单，Tabbit 运行时边界保持不变。**
> **2026-12-06（设置中心全 11 页重构）：`local_integrations/manager.py` 将 Wind Excel 验证证据 TTL 延长至 24 小时，Tabbit 独立开关与授权边界保持不变。**

> **2026-12-13（V2 Track D M5+M6）：核对 `app/research_web/quant_audit/gate.py` 独立环境日志降级与 57 项原子 Skill 注册，不触及 Tabbit 运行时开关、执行器或授权边界。**

> **2026-12-25 V3-M1 去内置化**：移除 `vendor/dsh-tabbit/` 与 `launch_runtime.py`/`staged_runtime.py`/`runtime_auth.py` 内置 DSH Tabbit 挂载链。

> **2026-12-31 Swarm Wave 3**：Wind 客户端由遗留目录迁入 `app/research_web/datahub/wind_client/`，本机集成模块仅更新内部导入路径，Tabbit 与 Wind 探测/授权边界保持不变。

> **2026-12-31 Swarm Wave 5**：将 `local_integrations/verifiers.py` 拆分为 `local_integrations/verifier_parts/` 子模块并保留既有公开校验入口，Tabbit/Office/Wind 探测与授权边界保持不变。
