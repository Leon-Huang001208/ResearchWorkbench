# Research Web 能力与平台证据

资料预检依赖 `dir_fd`、`O_NOFOLLOW`、`O_DIRECTORY` 和 `O_NONBLOCK`。缺失能力时拒绝预检。macOS 合成测试只覆盖本机行为。

Mac mini Native 的常驻停服预检与跨重启 `recover` `st_dev` 刷新已用隔离夹具验证。该结果仅覆盖本机控制器行为，正式网关恢复、Docker 与 Windows、Linux 原生验收各自单独记录。

> **2026-12-17 Windows 实测与 `fcntl` 兼容修复**：
> - `scripts/setup_web.py` 已支持 `--pip-index-url`（默认 `https://pypi.org/simple`，强制 HTTPS 与 `--require-hashes`）。在公司 Windows 11 VDI（`WIN11-AI-0085`，检出 `681fafe0`，隔离到 `D:` 执行）实测确认：前后端构建与 90 个锁依赖镜像哈希安装全部通过，但该 VDI 虚拟 CPU 为 `AMD Phenom 9550`（缺 `x86-64-v2` / SSE4.2），导致官方 `numpy==2.5.3` win_amd64 wheel 导入报 `X86_V2` 硬件不兼容；同机测试轻量化独立数据桥 `scripts/rwb_data_bridge.py --mode standalone --check`（系统 `py -3.12` 与 `.venv` 均退出码 0、`numpy_imported=False`、`LocalQueryCache` 命中正常），证明非 `x86-64-v2` 办公 VDI 可通过独立数据桥接入；验证完毕后已清理 `D:\ResearchWorkbench`、`D:\rwb-home`、`D:\rwb-tmp`（释放 +1.42 GB）。
> - GitHub `windows-2022` CI（[run 49977329825](https://github.com/Leon-Huang001208/ResearchWorkbench/actions/runs/49977329825)，`681fafe0`）在现代 CPU 上完成全部 90 个锁依赖与 `numpy`/`cjpy` 导入并暴露 3 处顶层 `import fcntl`（已于 PR #484 修复）。随后的 `windows-2022` 复验（[run 49991657520](https://github.com/Leon-Huang001208/ResearchWorkbench/actions/runs/49991657520)，`61bc2a82`）确认 `import app.research_web.main` 与固定 DSH 完整构建（355 客户端资产）全部通过，并在 PR #485/#486 合并 `setup_web.py` 的 `_npm_cli_executable()` 修复后完成了步骤 1–8 安装阶段。
> - **2026-12-17 场景二 Windows 原生启动闭环与数据桥启动脚本修复**：已完成 Windows NTFS ACL 原生校验与保护（`research_workbench_entrypoint/_win_acl.py`，含 `GetFileInformationByHandle` 反 TOCTOU 身份核验、重解析点/NULL DACL/非受托人拒绝）、`runtime_mode`/`runtime_endpoints`/`control_origin`/`datahub.security`/`setup_web` 的 Windows fail-closed 接入、`bootstrap.py` 的 `subprocess.call` 退出码/重定向保持、`service_manager.py` 的直接 `node.exe` 拉起（规避 Windows `os.execve` 变更 PID）、`launch_runtime.py` 的 ESM `file:///` URI 与零凭据白名单环境、Node `.mjs` 运行时 Windows 平台守卫，以及 `data_bridge.py` 中 `start-windows.bat` 括号块语法与 PowerShell `Start-Process` 闪退修复。Windows 模型系统凭据存储（`model_credential_backend_unavailable`）、研究沙箱（`research_sandbox_unsupported`）、Windows Docker（`docker_credentials_acl_unverified`）与 Linux 原生/Docker（`NOT_RUN`）边界保持不变；Windows 原生 `web start / doctor / stop` 全链路待本分支提交后以精确 SHA 在 `windows-2022` CI 实测取证。

> **CI 门禁与平台归属对齐（2026-12-01）**：`research-web-checks.yml` 通过 `scripts/ci_scope.py`（输出 `mode`、`lanes`、`targeted_tests`、`unit_tests`、`run_js`、`run_editorial`、`fetch_fixtures`）对 PR 分层执行，并在 `scripts/select_ci_pytest_shard.py` 的 `EXCLUDED_CI_MODULES` 中把 macOS 原生与 live-Docker 测试排除出 Ubuntu Linux 门；其中内置 macOS 原生能力及 32 份 `skills/investor-perspectives` 构建轮校验仍在 `research-web-bootstrap.yml`（`macos-15`）执行，通用 Ubuntu 检查不替代 macOS/Windows/Linux 原生或 Docker 验收。

G2B 的源码集成和离线检查由当前 Mac 开发任务完成；其 Docker 镜像封存、stage 与晋级回退需同候选现场结果。此前 #140 构建只证明构建队列，不认证新 release 路径；Windows/Linux 原生验收不由 Mac 合同检查替代。

原 PR #284 两处围栏内复核前移属于 macOS Native 操作员源码开发。离线真实围栏回归、
同候选通用 CI／macOS 15 Bootstrap 与 Mac mini 实际切换是独立证据；本阶段不据源码
推断已部署、模型或业务接受。Windows/Linux 原生及各自产品 dispatch 仍由对应设备接手，
不从 Mac 结果推导支持，详见[操作员范围](research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

管理员持久构建队列的当前任务归 macOS 管理入口。离线合同测试不证明 Docker 冷构建、
健康或混合负载已通过，也不证明某一 Docker 内存设置已生效；这些分别保持 NOT_RUN，
等待最终候选实机回执。Windows/Linux 原生及 exact-SHA 产品 dispatch 仍交对应设备，不从 Mac 发起。

本地知识库首期在 Mac mini 的 Native Host、Docker Desktop WeKnora 及原生 Ollama 上验证。WeKnora 的 Tailscale HTTPS 链路分别记录本机与 MacBook Pro 的实际请求结果；这不代替 Windows/Linux 产品运行、Office 或厂商验收。目录同步、引用冻结与受管升级仍按实际执行的本机及候选 CI 证据标记。

本次 Native 私网路由预检修复属于 Mac mini 部署维护：先前更新在切换前被旧443检查拒绝，
修复后的回归、精确候选CI和现场切换各自取证。识别既有8443/9443私网服务不新增平台支持；
Windows/Linux 原生产品与对应设备验收继续独立交接。

显式网段和中断 stage 注册恢复纳入原 Mac Docker 管理任务验收，其他平台状态仍依其设备证据记录。

Stage 业主交接本轮由 Mac mini 的 Docker Desktop 验证；Windows/Linux 产品层继续由各自设备验收。

FinGPT 完成切换后的双入口回滚属于 macOS Native 运维验证。离线事务回归与 Mac mini 实际双入口试回滚分别记录。

上线后旧工作树退出目前属于 macOS Native 管理流程。隔离验证覆盖版本和回滚依据复核及临时 Git 工作树退役，现场旧任务仅做只读预览。Docker 的上线触发及 Windows、Linux 原生验收各自留证。

长网页与档案的 FinGPT 分页由各平台共用的 Host 工具执行，平台实机证据按各自验收记录核对。

策略验证常驻切换的验收覆盖 Mac mini Native 与 macOS 15 干净安装。认证页面的冻结包复跑作为 Mac mini 业务证据，其他平台的原生验收单独记录。

Mac Docker Desktop 的受管开发构建使用 `rwb-development:development`。离线命令回归和实际 Docker 构建、其他平台验收分别取证。

Radar 批次时效和现有 Bot 回归进入通用测试。常驻升级资格取自 macOS 15 的同候选安装，其他平台原生结果单独验收。

Research Bot 常驻验证范围为 Mac Native 主实例及附着网关，安装资格使用同候选 macOS 15。Windows 和 Linux 原生结果由相应设备取证。

APFS 探针和登录恢复作业属于 macOS Native。GitHub Mac 的临时卷测试与 Mac mini 的真实登录后恢复分开记录。

市场逐日与首批资料按同候选Mac安装及实际私网页面验收；通用CI不冒充其他系统的原生结果。

市场V2后继修复只验证Mac Native及同候选macos-15安装；通用Ubuntu检查不冒充Linux产品支持，Windows/Linux原生保持交接。

本次私网手动事件补丁为Mac功能修复；本机真实网关/Host合同、三CI、Mac安装和实际
私网操作分别验证。Windows/Linux原生仍由对应设备处理，不因Ubuntu仓库CI声明产品已验。

三地综合总览本轮由 macOS Mac mini 开发并验收 Web 与固定 Native 部署 profile。
代码、真实公开源、离线浏览器、同候选 macos-15 安装、常驻切换及认证页面分别留证；
Windows/Linux 原生交接保持 NOT_RUN，不把通用 Ubuntu 仓库检查称为 Linux 产品验收。

统一导航部署任务归macOS Native维护；本机操作员、同候选Mac干净安装和实际部署各自认证。Ubuntu Constraints/Checks只提供通用仓库证据，不宣称Linux产品或Windows原生支持，不从Mac dispatch他平台产品。

## 事件固定部署操作员的验收范围（2026-11-05）

本次为 macOS Mac mini 的 Web 功能部署准备，`apply-events` 仅作用于既有 Native 常驻实例。固定旧版 `db2ae9a48ceca365852072e622aa6627aa7d0b83` 的空闲检查不能认证新操作员或新产品已上线；最终候选仍需原三项 CI、同候选 Mac bootstrap，以及现场切换、认证入口和全账号保全证据。采集日程保持关闭，模型调用与生产评分准入分别验收。

Docker 产品、Windows／Linux 原生设备与对应 CI 本轮未执行，保持 `NOT_RUN`；通用 Ubuntu 仓库门不作为 Linux 产品验收，其他平台待验不冒充 Mac 任务失败。固定版本和恢复范围见[事件部署合同](research-web-gateway-upgrade.md)。

## 事件与日历研究的证据归属（2026-11-04）

本轮为Mac上的Web功能候选：时间线、确定性研究和评分接入沿原Host与账户隔离，未新增桌面打包目标。源码、隔离测试、真实公开来源、浏览器、Native集成与GitHub Mac干净安装各有独立证据，均不能替代常驻部署或正式因子准入。

Docker、Windows／Linux原生、对应设备及CI证据仍按原矩阵记录；没有执行的层级保持NOT_RUN，不因Python共享实现或图14生成宣称支持。覆盖年份、来源受限与PIT缺口见[事件研究合同](research-web-event-research.md)。

## 本机存储回收的证据归属（2026-10-31）

新 pytest 根回收工具在当前 Mac 宿主使用本机 inode、UID、`lsof` 和安全 `rmtree` 验证；它不认证 Docker、Windows 或 Linux 产品运行。新日志选择合同可由通用仓库 CI 验证，但其他平台的临时根清理仍须对应设备按本机路径和占用机制适配，未执行保持 `NOT_RUN`。宿主 `df` 的物理空间证据与 CI、产品验收分开记录，见[留存规则](research-web-storage-retention.md)。

## successor 的证据归属（2026-10-31）

固定 90e→v5 handoff 和后续 fresh retry 属于 macOS Native 维护；小型 pyz／stage 替代的是执行器交接方式，不新增 DSH、研究引擎、业务 HTTP、依赖或 Docker／Windows／Linux 产品能力。通用 Ubuntu 单测保留真实宿主文件／UID／SQLite 后端，只为操作员入口设置局部平台视图，不能冒充 Linux 产品或 macOS Native 真机证据。

最终候选 Router／CI、同候选 Mac 干净安装、三锁＋lease＋DB EX／spawn 未知保护，以及实际备份、切换与认证全入口分别留证；每事务 8 项 spawn 上限不允许重发 pending。原 15 账号当前冻结，admin＋新 test 清理是终态后另项操作，不能据计划先改支持矩阵或账号范围。详见[successor 维护合同](research-web-trial-successor-handoff.md)；本段不新增任何物理验收 PASS。

## 试验退役的本平台范围（2026-10-30）

历史试验退役是 macOS Native 维护操作员的封闭模式，固定前版与产品，执行器独立评审；不新增桌面打包、Docker、Windows 或 Linux 产品能力。Windows/Linux 产品验收保持 `NOT_RUN`，由对应设备接手；Ubuntu 通用仓库检查不算它们的产品证据。

三份离线模块与既有步骤的维护 import 检查无新 job、依赖或超时；离线通过不能替代最终候选 Router／CI、Mac Native 实际备份和切换及登录后验收。目前不据此宣称现场已更新，详见[试验退役合同](research-web-trial-discard.md)。

2026-10-27资源回收兼容修复由Mac本机Python3.12及用户授权的隔离3.14.6验证真实`py_compile`正例、未知字节／异源payload／尾随业务内容及编码器缺失拒绝。3.14.6函数域真实复现引用标记差异，显式保留可信code额外引用后24组合逐字节相等；临时解释器不成为产品依赖。ubuntu-26.04通用Constraints原失败仍保留，最终候选CI才能证明其修复效果。此修改不扩大Windows／Linux原生或Docker产品支持声明；同候选Mac安装、通用CI、实际资源清理和常驻部署分别留证。

全市场广度组合操作员为Mac Native固定profile：本机与同候选Mac安装CI分别认证，源码通过不认证真实上线。Windows/Linux原生及对应设备验收继续交接未执行，不从Mac发产品dispatch；原跨平台支持矩阵不因新CLI扩大。

本轮v2是macOS Native受管准入修复，仅取本机、通用仓库CI与同候选Mac安装证据。真实b0e曾在停机前deferred；源码通过不认证切换或Word。Windows/Linux产品原生及条件CI由对应设备交接，NOT_RUN不改支持声明。

本次华安准入/等待维护只验 macOS Native及同候选Mac安装。真实Native只读观察、源代码离线测试、生产维护、统一部署、模型与Word交付分别记录；Windows/Linux产品及Docker部署未运行，不由通用Ubuntu CI推导支持。

全市场预览封闭升级本轮仅由Mac mini验证macOS Native及同候选macos-14安装。Ubuntu Checks/Constraints为通用仓库证据，Windows/Linux产品原生与真机仍由对应设备交接；本配置不扩大平台支持声明。

资产V9 reader修复由macOS承担本机和同候选Mac干净安装；Ubuntu通用仓库门不能冒充Linux原生，Windows/Linux与Docker产品层仍NOT_RUN。运行版本和认证实页另行验收。

资产V8为macOS Native固定更新，本机、原通用仓库门、同候选Mac安装及实际部署分别记录。Windows/Linux原生与Docker产品未运行，不因本profile获得支持或发布认证。

2026-10-24华安历史验收属于Mac主开发的Web/Native Host既有周报能力：本机离线、最终三CI/Mac安装、真实Wind/DSH、Word与下载分别取证；历史成功不能认证正式实时周报或三个真实周期。Windows/Linux原生与Docker产品未由本任务验收，不从Mac派发其产品任务。

华安 v2 仅负责macOS Native固定操作员闭包；本机、最终原三CI、Mac干净安装、实际切换及Office周报分别记录，未执行层仍待验。新增组合产品不授予Windows/Linux原生或Docker发布资格，不触发他平台产品dispatch。

本次华安固定操作员是Mac mini的macOS Native工具闭包：本机1745项离线回归通过；最终通用CI、同候选macos-14干净安装、实际常驻切换和原生周报交付分别取证。当前没有Windows/Linux原生或Docker产品验收，不从Mac dispatch他平台任务，也不将源码准备当成Office/Wind或正式稿通过。

2026-10-23：终端profile任务属于Mac mini的Web功能／macOS Native部署工具闭包。后端与操作员本地回归、组合候选独评／原三CI／同候选Mac干净安装、真实认证切换及保全分开认证，未执行层保持待验证。Windows/Linux原生与Docker产品层均不由本机预检提升状态，不触发他平台产品dispatch或桌面sidecar／Tauri，见[部署合同](research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)。
macOS管理员构建器对账使用当前Docker Desktop本地Unix endpoint；本任务仅认证Mac本机恢复和适用Mac安装CI。Windows/Linux原生适配及实际券商／厂商验证不由该工具或Mac测试认证。

2026-10-23：市场限价/昨日/历史属于Mac mini功能开发与Native固定部署，必须原通用两CI及同候选macos-14安装；Windows/Linux原生和Docker产品证据保持各设备原状态，本任务不触发他平台产品dispatch，不提升跨平台支持声明。 见[部署合同](research-web-gateway-upgrade.md#市场限价与历史固定部署2026-10-23)。

2026-10-22资产v5索引预检修复仍属Mac mini部署工具修复，仅v5复用已有64 MiB业务读取器；没有新增平台能力、依赖或安装器变化。769＋112本机及173项独评为主任务既有检查点，PR187 Constraints39794625674仍记录失败，后续同候选原三CI及实际切换另证。Windows／Linux原生和Docker产品不由这次Native读取修复推定通过。

2026-10-22资产交互v5是Mac mini功能／固定部署任务，固定PREVIOUS=51f09、PAYLOAD=PR185 merge9bc4；产品合并及产品三CI不更新本profile的验收状态。v5仍需本机操作员回归、独立评审、原通用两门及同候选macos-14安装，实际部署／认证页面另证；Windows、Linux原生和Docker产品层保持各自NOT_RUN／既有状态，由对应设备负责，不从Mac源码或预览推断已支持。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 无新服务、HTTP、持久格式或依赖；现有图及 API Atlas 准确，不重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

2026-10-22 v4 profile是macOS Native操作员功能交付，固定旧5495与PR180产品`9b436613aad9136f4959c992c89dd72fc7354ed5`。产品schema3 validator为hostPASS/mergeReady=true，但aggregateNOT_READY；Ubuntu通用仓库门不表示Linux产品原生通过，Windows/Linux产品原生/实机保持NOT_RUN。v4最终本机/评审/原三CI/Mac安装和实际部署另取证，不复用产品CI或旧恢复；不派他平台产品任务、不触发Tauri/sidecar，也不增job/runner/依赖或改图。

2026-10-22 Wind工作区v3部署工具是macOS Native操作员功能交付，固定previous5495/PAYLOADa0ff3ae2，原Mac本机回归/通用仓库门/同候选Mac Bootstrap、实际部署和账号保全分别验收。没有Windows/Linux产品适配、原生dispatch或实机操作，它们保持NOT_RUN；Mac不代行，亦不触发桌面Tauri/sidecar。无新依赖、workflow/job/runner/timeout或部署节点，现有平台图保持。

2026-10-22 Wind工作区为Mac mini macOS宿主的Web功能开发：纯历史/Provider/UI回归、实际厂商复权预检、浏览器几何/全历史、同候选macos-14安装CI与常驻切换分层记录。当前有限两股票预检不能推导全历史或其他平台支持；Windows/Linux原生、对应产品CI与实机仍NOT_RUN，分别交接对应设备，不由Mac触发。新增Store键不是DB迁移，不涉及Tauri/sidecar或桌面交付；其他平台未验不阻断已独立完成的Mac本平台门。

资产观察 v2 固定版本操作员属于 macOS Native 功能交付，本机真实 Git／恢复回归、原通用仓库门、同候选 Mac 干净安装、实际切换及保全分别绑定证据。没有 Windows／Linux 原生产品部署或实机验收，不从 Mac 派发其产品 CI；这些层级继续 NOT_RUN，由对应真机接手，也不触发桌面 Tauri／sidecar 交付。

AF连续指标迁移是macOS宿主的Web功能开发；本地公式／后端／页面测试、浏览器对照、真实CJPY及同候选Mac干净安装分别取证，未取得者保留NOT_RUN。本地图表库需随wheel和Mac安装物逐字节核对；没有Windows／Linux原生产品验收证据，不从Mac触发其产品dispatch，也不触发Tauri／sidecar／桌面安装门。常驻部署另行授权。

本轮只修正macOS Native显式部署的CI日志下载预算；Mac同候选安装与通用仓库检查仍必需。没有Windows/Linux原生部署或产品派发，Linux runner的通用CI不冒充Linux产品验收。

资产观察 apply-assets 是 macOS Native 的固定版本显式部署；源码、同候选Mac安装CI、真实切换/回滚与浏览器效果分别取证。Windows/Linux原生部署和产品验收仍为NOT_RUN，不从Mac派发其产品CI。

独立 clone 身份回归使用本机临时 Git 仓库，真实发布目录只做元数据预检；macOS 安装仍须最终候选 CI。Windows/Linux 原生产品部署保持 NOT_RUN，不从该回归推断其支持。

PR168 导航的联合部署范围不扩展平台支持；本任务单列 Mac 源码/安装CI、实际 Native 切换及浏览器证据，Windows/Linux产品原生验收仍为NOT_RUN。

模型服务商联合部署操作员仅支持 macOS 且核对受审旧版本和物理身份；本机恢复回归与同候选 Mac 安装 CI 分别留证。Windows/Linux 产品部署及真机验收 NOT_RUN，由对应设备接手，不由 Mac 触发其产品 dispatch。

FinGPT三组比较的真实模型、Keychain和进程组验证限定macOS；Linux通用离线夹具不等于Linux产品支持。Windows/Linux实际运行和CI交接保持NOT_RUN。本机实验不自动变更生产部署。

stage 预留保全释放属于 Mac mini 管理平面，本机 Docker Desktop 单独验收；不认证 Windows/Linux 产品或跨平台原生支持。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

私网邀请制多用户首版限定 macOS Native：显式账号网关、逐用户 Web/DSH/data root 和两实例准入。Windows/Linux 原生、Docker 多用户与公网均未接入；本地账号/代理模拟测试不能作为真实 DSH、Seatbelt、浏览器、模型或干净 macOS CI 的证据，必须分别记录实际结果。现有单用户平台支持矩阵不因新增账号提升；同 UID 后端仍受信任，不宣称 OS 租户隔离。

Host元数据专项兼容升级仅在macOS Native验收：精确候选、Mac Bootstrap、原空闲/事务/健康/回滚。Ubuntu纯合同测试不代表Linux产品适配；Windows/Linux原生及Docker专项仍NOT_RUN，不从Mac发起产品dispatch。

本轮固定 DSH 搜索候选由 macOS 验收；Windows/Linux 与 Docker 产品安装尚未执行，保持 NOT_RUN。通用 Ubuntu 检查不替代其他产品宿主证据。

macOS resident 为显式选择的登录后 Native 管理功能；保留 FileVault，不承诺登录前启动。
Windows/Linux、Docker resident 均不启用；未执行的平台验收保持 NOT_RUN。
本轮不重启或注销用户，真实重启登录恢复须另记现场证据；启动项加载与当前进程健康分别验收。


迭代资源自动收尾属于Mac管理平面功能。Windows/Linux产品真机及同平台CI不从本机GC或Ubuntu通用安全单元测试推导；缺失仍为NOT_RUN交接。本轮应取得Mac Docker Desktop的真实缓存/实例状态恢复证据，未运行则不标PASS；无产品HTTP接口、桌面安装包或平台支持承诺新增。

Hot schema21增加周期无模型Word投影及原件PG保存；最新源必须单独绑定Mac Native、
Mac Docker Desktop和Mac CI的验收。旧候选的PASS不认证新修改，Windows/Linux保持原交接，
不因Python/TypeScript可运行推导其他平台已通过。全部旧镜像与卷保留。

PR #100 的隔离 Native 预览与 macOS Bootstrap 属于该候选的 Web 证据；源码更新后须重新绑定。
运行时、共享 Wind 和日志的类型/离线回归不证明 Windows/Linux、真实 Wind 或桌面安装可用。
策略所选而未执行的 Docker、Windows及桌面门保持NOT_RUN；不复用其他平台结果提升支持状态。

最新联合恢复源7010a2bd4：58表/原件/日期与新简报校验，原2734字节真实报告SHA保持；新隔离恢复库正常worker四源实采并排空，最终暂停、执行历史NOT_RESTORED。当前整镜像7800f8dd生命周期/读取/日期MD-DOCX/原库顺序模式通过，DeepMind本轮连接重置，不宣称Docker四源全成功。原库Native103暂停、预算18/77375/10464microUSD不变。当前master已e45d3bc，PR106仍冲突草稿；旧CI不认证当前候选，Windows/Linux原生仍NOT_RUN。

日期纠错和原PG/网页/MD/DOCX已有macOS Native组件证据，最终generation99暂停、预算18/77375/10464microUSD不变。新候选Docker整镜像/干净安装MacCI仍待验，Windows/Linux原生保持NOT_RUN。

来源表单与Doctor已在正常Native worker/原PG/独立Host适配上实测保存、列权限与审计，结束后generation91暂停，预算未变。本范围为组件，不代表新源码Mac Bootstrap、完整镜像或Windows/Linux原生通过。

Native原PG已明确激活OpenAI/Fed目录源，四源真实取数成功，OpenAI/Fed两轮计划采集及inbox排空通过，模型关闭。catalog新增接口/角色权限已有PG和Python回归，新源码的Docker/当前Mac安装CI仍未验证，Windows/Linux原生保持NOT_RUN。

停止pre-AES stage显式升级的管理器兼容修复仅有macOS本地26项回归与独立Python审查证据；实际候选镜像重建、运行及新候选Mac CI仍待验收。不得由此宣称Windows/Linux原生或完整Docker模型处理通过。

本轮macOS：schema19关注已通过正常Native worker、签名RPC、Host HTTP读写/重放/暂停。schema20周期流程有真实PG队列/权限/崩溃后复用与慢写租约反例，正常Native已取得宏观周期MD/DOCX并验证AI空窗口；真实组件浏览器操作通过，最终整镜像与当前Mac CI仍无证据。Windows/Linux产品适配与真机保持NOT_RUN，本机组件测试不冒充它们通过。

2026-10-14：macOS 隔离实例已实际展示原 PG 研究状态和有效真实报告，核对与 Word 下载通过。
所选研究文件/回执与 PG 50 表联合恢复已核验。Docker 生产依赖构建层与 Native 安装步骤已接入；
容器采集/切换、干净安装及同候选 Mac CI 在获得各自回执前仍 NOT_RUN。
原运行 failed 与有效报告 completed 分别保留，未因此增加或重置原累计预算。

本轮Hot零重试配置生成、执行映射和未发送预留处理为macOS本地证据；尚未启动正式模型研究。
Native干净安装/Mac CI、Docker和其他平台原生验证仍各自NOT_RUN。

2026-10-13 Hot流桥只取得macOS离线SDK与HTTP协议证据；vendor发送为零。
Mac安装/CI、Mac Docker及Windows/Linux原生证据仍未取得，不据本轮本地测试提升平台状态。

2026-10-12 续跑增加研究交接准备接口、schema16 运行映射及目标会话冻结快照。
随机测试 schema 中的真实 PG/签名服务/HTTP 往返和模拟 native 中断恢复已验证；
它们不证明正式付费研究、生产迁移或当前候选安装 CI。原库仍 schema15/paused。
所有平台的 Hot 正式研究、完整恢复与模式切换以权威进度报告的新证据为准。

同日隔离 macOS Native 固定 DSH48504 实例已接受预留会话 ID，返回同一目标 cwd，
完成两份真实存储原件的会话冻结副本与重复发布核对；付费调用为零。这认证会话/资料
准备，仍不认证 PG 生产迁移、正式研究或完整安装。Tabbit 插件初始化报告 settings API
不兼容，因此该实例不提供 Tabbit 工具通过证据。运行日志及回执见权威续跑报告。

Hot 本轮状态单独记录：macOS 已执行核心、签名回环服务和真实子进程启停/重启的本地验证；
`rwb hot` 已有 Native 独立进程生命周期与受管 PG 冷恢复证据（隔离凭据 backend），
实际 Keychain 持久化未验证。Native 最小归档/恢复已在受管 PG 完成真实验证；
这不是 Mac Docker 产品模式验收。完整 Hot Native 模型/研究、Mac Docker 装配与模式切换、
同提交 macOS CI 均未完成；Windows/Linux 真机与相应 CI 保持 NOT_RUN。本页其他能力的旧
验收证据不能用作 Hot 验收证据，详见 Hot 权威进度记录。
本轮 Native 独立受限 worker 完成四个官方来源两轮真实采集，1389 材料/版本、8 份原文、
待解析为零，覆盖标为 latest_snapshot；历史分页、事件频道、模型/研究和 Web UI 仍未验收。
Native 来源控制有真实签名服务/PG 验证：读取权限拒绝写入、配置跨进程重启保留、暂停 inbox
恢复，以及用模拟慢 HTTP 验证在途取消。该模拟验证不作为真实来源或模型的验收证据。
最新 Hot 状态：Native 已有两条冻结真实 AI/宏观材料的模型抽取/归组及三个配置频道的六条
规则判断；它不认证开放新闻准确率或完整研究。当前代码持续采集复验仍有连接超时 FAIL，
不能用此前双轮 PASS 替代。事件/频道CLI已通过macOS真实Node/PG往返，但凭据backend与
解释器选择为fixture；真实SystemKeychain生命周期、Web界面、正式研究、同SHA安装CI仍待验。
Windows/Linux及Mac Docker产品切换保持各自NOT_RUN，不借用Native或容器化PG证明。

G2A 的 Docker 模型加密后端由受管实例身份绑定，Mac Docker Desktop 的实际文本生成和
重建证据另验；合成测试不等于供应商调用，Native Keychain 实机与各平台 CI 保留独立状态。

2026-10-14 Claw 回答及工具范围修复在 macOS 独立 Native 候选验收；RuntimeMode 共享祖先竞态有确定性正负回归和独立安全复核。新提交的 macOS CI、Windows/Linux 原生产品验证分别记录，不能沿用上一候选的 CI 或将模拟平台参数当作对应真机证据。

2026-10-12 G0/G1 在 Mac mini（Apple M6、24GiB、macOS27.0.1、arm64）完成本地 Docker
开发与候选基座实测：固定DSH完整构建、容器内回归、实际健康、stop/up、开发重建/退休后
源码与数据保留，以及固定候选不受开发源码变化影响。具体镜像、命令、哈希与失败重试记录
见 [.ai/reports/2026-10-12-mini-docker-g01-PROGRESS.md](../.ai/reports/2026-10-12-mini-docker-g01-PROGRESS.md)。
该条是当前本地证据；本轮新候选GitHub macOS干净安装CI尚NOT_RUN，不能借旧run宣布完整本平台验收。
Docker VM实际约8GiB，16GiB是建议配置；冷构建错峰5GiB，stage2GiB、dev3GiB限额已inspect。
真实供应商、多人登录、Linux严格沙箱、公网、生产迁移及Windows/Linux原生仍未验证/后续阶段。

2026-10-12 Docker 资源治理为本地源码迭代：Mac Docker Desktop 已验证专用辅助资源的成功、失败、
正常中断收尾及数据卷实际备份恢复比较。该证据不等于新应用镜像完整构建或产品启动验收，
不替代候选提交的 macOS CI；Windows/Linux 的新资源治理验收仍为 NOT_RUN。

支持按能力、系统和运行方式声明。Doctor 的 `available` 表示代码具有当前实现，`unsupported` 表示明确边界，`not_verified` 表示必要安全证明缺失；`validated=false` 不会随操作系统推导为通过。实际验收由任务回执和下表的证据决定。

## 当前证据身份

阶段一候选 `78df0448d65bc77ebf66366fd8fc6eb074bff320` 已通过 [macos-14 干净安装与健康检查](https://github.com/Leon-Huang001208/ResearchWorkbench/actions/runs/37566792823)，合并提交为 `c24a8a161674678d572bf9ac35fab30489b40605`。该 CI 证明固定 DSH 构建、安装、3081/8088 健康及 Doctor；不证明真实模型调用、厂商授权或所有能力。架构阅读有独立 Mac 浏览器及人工图审证据，详见阶段一交付记录。

阶段二候选/合并 `205d2a170d9ece9c2751e014b63abe326510ab9c`、PR #83 已闭合 Mac Native；[Mac Bootstrap 37587972966](https://github.com/Leon-Huang001208/ResearchWorkbench/actions/runs/37587972966) 的实际 checkout `4bd5a6d8660ba7072da37878ce73396b8370fbab` 为 c24/205 的 PR preview。模型与厂商调用仍未验证。用户明确目前只有 Mac，Windows/Linux 真机及其 CI 保留 NOT_RUN；Windows目标版本仍待对应设备确认，Server2022不证明Win10。Mac Docker 独立任务的真实证据见下节，未借用 Native 结果。

Task14 本地集成保留 macOS Native 公开停止成功后最多 45 秒的原端口释放等待，
异根 Native 私有账本在真实 lifecycle lease 内的调用范围认证与复查，以及 Docker
私有 state tmpfs 和独立持久日志 bind。未知归属、同根写者和失效观察仍拒绝；这些
实现与本地合同测试不提升下表的支持或验收状态。目标源码的物理往返、最终合并源码的
新镜像构建及各平台 CI 证据必须分别绑定实际提交，不能把历史 PASS 当作当前候选已验收。

Docker DSH builder 的[命令局部并发 8 / 单请求期限 120 秒](research-web-installation.md)
不提升本表任何平台状态；当前候选真实下载、镜像构建和运行健康仍须独立取得证据。

## 能力支持矩阵

`待验` = NOT_RUN；`有实现`仍须实际验收；`不支持`不以弱化安全检查实现。Mac Native 证据只属于上列实际快照与候选；后续复用须核对受影响输入。

| 能力 | macOS Native | Windows Native（目标版本待定） | Linux Native | Linux Docker amd64 / arm64 | macOS Docker Desktop | Windows Docker |
| --- | --- | --- | --- | --- | --- | --- |
| 安装、固定 DSH 构建 | 阶段二清洁 CI PASS | 待真机、Windows CI | 待真机、Linux CI | 两架构待 Linux 设备 dispatch | 独立安装 PASS（镜像快照5e1b） | 凭据 ACL 门阻断 |
| 启动、停止、重启、Doctor | 阶段二 CI 与独立重启 PASS | 待验 | 待验 | 健康/重启/端口释放待验 | 独立启动/重启/Doctor/停止与端口释放 PASS（宿主fb9） | ACL 阻断，不声明 ready |
| 模型存储 | Keychain 桥接有实现，真实调用依授权配置 | 不支持：仅 Mac Native 实施 | 不支持：仅 Mac Native 实施 | 加密文件桥有实现；本平台验收 NOT_RUN | 加密文件桥有实现；本任务镜像、配置恢复和真实推理待验 | ACL 阻断，未验证 |
| DataHub 凭据 | Native keyring 有实现、授权逐项验收 | keyring 有实现、待验 | keyring 有实现、待验 | 私有文件后端有实现、待验 | 私有文件后端有实现、待验 | DACL 未证明，失败关闭 |
| 数据源及授权 | 按 Provider 实际状态；未配置非可调用 | 待验、厂商授权单列 | 待验、厂商授权单列 | 不从依赖安装推导授权 | 不从依赖安装推导授权 | ACL 阻断 |
| 研究脚本严格沙箱 | 真实 sandbox-exec 文件生成与会话外写入拒绝 PASS（Native快照985/205） | 不支持 | 不支持 | 不支持 | Linux 容器中不支持 | 不支持 |
| 文件生成与交付 | 有实现，真实生成路径按任务验收 | 待验 | 待验 | 待验 | 容器文件I/O与重建保留 PASS；研究脚本不支持 | ACL 阻断 |
| 架构阅读与导航 | 阶段二 Native 浏览器完整阅读 PASS（源码3df） | 安全 POSIX reader 不支持；501 | POSIX 实现、待验 | POSIX 实现、待验 | Docker真实Chrome阅读/固定版本链接 PASS | 生命周期 ACL 阻断；不以容器能力证明宿主 |
| Office / Wind / Tabbit | 各集成依本机安装、授权和验证 | Windows 真机逐项验收 | 厂商支持与实现边界逐项交接 | 宿主集成不支持 | 宿主集成不支持 | 宿主集成不支持 |
| 数据持久化与模式切换 | 有实现，独立目录/归属验收 | 待验 | 待验 | down/up 与数据保留待验 | down/up非秘密文件保留 PASS；双已安装模式切换 NOT_RUN | ACL 阻断；不迁移秘密 |
| 安装升级与恢复 | 安全受管 repair 有实现、按任务验收 | 真机升级待验 | 真机升级待验 | 旧镜像恢复、所有权与持久数据待验 | 安全恢复合同有测试；实际产品升级 NOT_RUN | ACL 阻断 |

## 安全边界与平台交接

- Linux Docker 历史健康、重启与持久化失败必须以最新候选重新复现，不能凭已存在脚本标为修复。Mac Docker Desktop 结果单独记录，不冒充 Linux 真机或 Linux CI。
- Windows Docker 保留 `docker_credentials_acl_unverified`，须在 Windows 真机实现并验证 DACL/重解析点/所有权安全后才能开启。不得 chmod 假装 ACL 已证明。
- 非 macOS 研究沙箱保留 `research_sandbox_unsupported`，不得无沙箱执行；需要支持时由对应平台提供严格隔离实现与攻击回归。
- Windows 文档保留 `documentation_platform_unsupported`；Native reader 必须证明 no-follow、单硬链接、大小上限和文件身份，不能退回普通 Path.read_bytes。
- Docker Desktop 不挂载宿主 Keychain、Office/Wind 凭据或 GUI/CLI；文件可见不证明本机集成可用。

Windows/Linux 设备任务从 GitHub 主线取得源码，确认目标 OS/版本/架构、实际 `git rev-parse HEAD`，先本机安装与关键路径，再对 exact SHA dispatch 自身平台 workflow。每项回执包含候选、实际 checkout、runner/machine 平台、运行方式和缺口；不得复制其他平台虚拟环境或原生二进制。缺设备时继续交接 NOT_RUN；其他平台独立完成不受阻，本产品跨平台发布仍 NOT_READY。

## macOS Native task smoke

显式平台任务通过 `supplementalGateIds` 选择 `macos-native-research-web`，不是无条件扩大每个 Web 小改的门禁。使用本任务独立目录与端口完成锁定依赖安装、固定 DSH 构建、start/Doctor 双服务 owned/ready、restart/stop/端口释放、研究沙箱实际执行与会话外写入拒绝、非秘密文件保留和 Settings 架构阅读。模型调用、厂商授权与跨模式迁移未执行时单列 NOT_RUN，不从上述结果推导通过。机器证据记录 macos 与实际源码快照。

## macOS Docker Desktop task smoke

显式选择 `macos-docker-desktop`，使用唯一任务镜像、安装身份、Compose 项目、私有 data/state/credentials 和独立回环端口。验证锁定镜像实际 Linux 架构、认证 DSH/Web 健康、Docker Doctor 能力边界、restart、down/up 后非秘密数据保留、最终停止和端口释放。该门属于 macOS 宿主 Docker Desktop，不能替代 Linux 原生设备或 Linux Docker CI，也不证明模型系统存储、研究沙箱或 Office/Wind/Tabbit。


## 单一兼容文本/流式模型连接的证据范围

settings-model-loop在macOS Native正常受管fixed DSH中验证新增LlmAdapter、私有非秘密配置通道及两个系统凭据ref。产品API保存、合成生成和真正Host/DSH冷重启恢复，以及真实Mac Keychain合成隔离/清理通过；合成模型端点不代表真实新增供应商、工具/图片或其他平台通过。无Key模式不使用系统库，API Key模式仍要求本平台已获准系统后端且无环境/旧文件回退。

本聊天模型连接任务仅macOS Native；项目其他平台任务与整体支持矩阵继续保留，不从此任务授权自动执行Docker/Windows/Linux。Docker内localhost是容器，不能套用本机模型地址；未验的寻址、模型后端、ACL、严格沙箱和本机能力仍未验证/不支持。Linux Docker与Windows exact-SHA手动CI由对应设备任务执行，本任务不dispatch、不迁移生产。
## macOS Docker Desktop 当前证据

真机 macOS 14.6.1/23G93 arm64，Docker Desktop 4.94.0、Engine29.8.2，实际镜像 Linux arm64。公开安装器 adapter 的安装快照 `5e1b790b581bca01bc73583a0720b50f664e5941`，不可变镜像 `sha256:7dc3942fbddc81f3c4d34d0e860117a086c6cb8a8637eec10624dcd551333ee7`；最新宿主 controller 验证候选 `fb9ec4fb978d04caf6e6fca03ba90f49decdd64e`。镜像确含安装快照的controller，不宣称最后宿主提交已重新构建镜像：最终差异仅host stop默认等待；Supervisor/DSH/Web/healthcheck/依赖/Compose的执行输入未变，scoped reuse另有哈希与差异证据。

独立回环端口18092/13086完成实际install、双服务认证ready、Doctor、root/static/index/Atlas HTTP200；最新host restart16.773秒、stop1.953秒，精确down/up后容器生成的非秘密文件SHA保持；真实Chrome架构入口/分类/图返回及文档、源码、测试固定链接均200。最终stop2.962秒、owned容器移除、两family端口释放；保留测试数据/凭据，未更新日常实例或操作foreign容器。构建使用本机既有无凭据代理作为运输条件，锁、CA与签名保持。CI与机器回执归档在阶段三报告，报告提交与验证候选身份分开。

模型付费生成、厂商数据授权、真实产品升级、双已安装模式迁移、真实凭据存取仍NOT_RUN；非Mac严格脚本沙箱与宿主Office/Wind/Tabbit等保持明确不支持。Windows/Linux真机及其产品CI继续NOT_RUN，总体跨平台发布NOT_READY。

Hot Native 模型工厂已在 macOS 经实际受控凭据/固定DSH目录、两个旧真实输入的只读缓存恢复验证；独立Node/PG确认缺授权时采集读取不受阻。此证据不代表完整安装或持续付费worker验收；Docker模型、完整模式切换与Windows/Linux Native仍保留各自待验状态。

macOS 模型管理三条 CLI 已经现有解释器/配置桥、独立 Node 与真实 PG 验证，凭据和 interpreter 选择在测试中隔离。它不证明真实 SystemKeychain 管理完整生命周期、安装级授权 worker、Mac 干净 CI 或其他平台支持。

macOS 定价 CLI 的真实校验/文件发布、重放及故障注入已本地验证；无模型/PG调用，测试不证明完整安装、SystemKeychain、事件浏览或其他平台支持。

Hot本轮新增网页冻结简报和Markdown；macOS本地真实HTTP→Manager→Node/PG使用隔离凭据/合成内容验证，大文本文字转义导致的>1MiB导出通过分块解决。真实浏览器、原验收库迁移15、DOCX、Docker模式及同提交Mac安装CI仍待验收；不提升Windows/Linux支持声明。


2026-10-12接续实测：原Hot schema15的两份AI/宏观简报哈希一致；完整存储版本与来源响应已实际读出并核验，两份DOCX用现有报告生成器生成、保留并解析通过。合成独立schema另完成Host→签名Node/PG重建和DOCX HTTP/保留文件验证。没有新付费调用/研究会话；正式研究、Docker产品切换、安装及当前候选Mac CI仍待验，Windows/Linux不提升状态。


2026-10-13续跑：本轮Hot原scope预算修订和冻结资料读取仅有macOS Native证据；真实研究5次回执保存，报告仍incomplete。Docker及Windows/Linux尚无本轮对应验收，保持NOT_RUN。

外来 AES 树绑定修复已用 macOS 临时合成文件证明四操作拒绝和正确旧树可读；本轮未运行真实 Docker、Linux/Windows、供应商或远端 CI，不提升这些层级状态。

模型profile的账户路由与灰阶UI新增离线合同；macOS本机与同候选macOS安装CI分别记录。Keychain实际旧账号不迁移，新AES记录有离线重启验证，但这不证明Linux/Windows原生平台已验收；对应产品门保持NOT_RUN交接。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

## 2026-10-23：长期研究档案与机会预警

本轮是 Mac mini 的 Web 功能开发：个人 SQLite／pin、原件授权、Prompt-only 交接、确定性A股扫描及受管 MCP 候选分别取证，不涉及桌面 sidecar／Tauri。原通用仓库 CI 与同候选 macOS 干净安装仍为本平台门，既有 job 追加测试／静态资源而无新 runner；Windows／Linux 的原生锁、安装与真实设备验收交对应设备，未执行保留 NOT_RUN。候选 Registry、真实报价／凭据／付费／常驻部署以及原报告模型质量均不由离线测试提升，详见[档案](research-web-dossiers.md)、[扫描](research-web-dossier-scans.md)与[候选](research-web-seek-alpha.md)。


2026-10-23：资产副图v7为macOS Web操作员增量；本机/同候选macos-14与通用仓库门独立认证。Windows/Linux原生与Docker产品实机未执行，不据此升级平台支持状态。



档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。

今日发现组合固定Native部署复用既有v4操作员、BirthFence与全账号索引/档案/模型保全，新增closed profile及同一idle内离线零后台任务门；不改变本模块既有运行节点、HTTP/数据schema、Docker/平台执行职责或DSH质量判据。新mode每次首次/恢复均拒绝启用自动化/周报日程、活动或未知执行，不通过启动账号后端取得空闲证明。Mac本机、操作员CI与实际切换/认证页面分别取证，Windows/Linux产品状态保持未执行；详见research-web-gateway-upgrade.md的今日发现组合固定部署。


## 2026-10-24：Git pending 收尾恢复

Git管理面新增 closeout-recover：默认预览不fetch；执行绑定预览、v2备份实际恢复、原引用审计/完整性及资源预算，追加epoch而保留原pending证明。只处理原证明/备份覆盖的特定Codex树快照消失，未知删除仍拒绝。不新增产品服务、HTTP、依赖、研究引擎或租户权限，常驻活动任务门不变。 Python revalidate只观察退休目录/剩余任务对象，并经原ManagedCaches检查20GiB合计预算，不重放目录或卷删除；实际恢复、CI和Mac安装另证，Windows/Linux原生仍交接对应设备。步骤见AGENT_WORKFLOW的pending finalization重新核验。

已正式完成的其他任务分支/worktree退休仅作为另一种独立证据接纳：唯一精确managed归属、同仓库/remote、CI与独评、最终证明和资源回执均complete、旧提交至声明tip/最终候选/主线祖先链成立；四原件字节与哈希固定到epoch。pending/未知owner、目录重现、归属不唯一仍拒绝，不递归调用他任务status或操作其资源。preview同时禁止Git隐式lazy fetch及replace映射；fsck失败输出退出码/信号与输出摘要哈希，不输出对象内容。

本轮最终仅交付已核实CJPY股票报价单位传播及对应回归；不新增Native部署模式。未合入、未上线的V10草稿从最终diff撤下，旧提交和CI按原身份留存，统一恢复与新组合部署由独立受审流程负责。


## 共享恢复及源路径维护（2026-10-29）

新增维护入口只预览/转移真实资格、盘点源仓库及显式归档已死owner锁；业务index与控制metadata分别有界。新主仓库仅准备，原Host/DSH、安装根、端口、账号根和原恢复事务保持，未切服务。

具体维护合同见 `docs/research-web-source-migration.md`。诊断、资格、迁移及现场恢复分别记录，旧库及活跃工作树在恢复校验前保留。

## WeKnora 候选的当前平台证据（2026-11-06）

本轮为Mac上的Web源码与隔离RWB浏览器候选。上游Node纯函数8项通过；Go完成编译但测试初始化在上游go-m1cpu崩溃，Docker两次受容量门拒绝、未执行测试，不认证Go runtime通过。完整WeKnora Vue、独立服务、真实模型、迁移与报告未验；Windows/Linux原生和各自CI仍由对应设备负责，不从Mac派发他平台产品任务。[资料合同](research-web-weknora.md)

私网 `server serve --service-only` 的候选范围为 macOS Native。Docker、Windows、Linux 作为产品宿主及生产常驻切换分别验收。

原位主账号写入互斥新增 macOS POSIX 锁继承验证。现有常驻切换及固定前版回滚需要独立实测。

AlphaDesk 问答候选分别记录 Mac Native、Mac Docker Desktop、GitHub Mac 干净安装与真实问答。Windows、Linux 由对应设备接手。

> **2026-12-25 V3-M1 去内置化**：macOS Native 与 Docker 运行时均收敛为单进程 Web (`8088`) + 外置 Harness 检测，移除固定 DSH 构建门禁；Windows/Linux 原生验收仍保持 `NOT_RUN` 交由对应真机。
