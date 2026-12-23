# Agent 任务路由指南

> **2026-12-19 商品现货/期货主连/可转债测试登记**：新增离线契约回归 `tests/research_web/test_commodity_and_derivatives.py`，已同步登记至 `scripts/select_ci_pytest_shard.py`、`scripts/ci_scope.py`（含 `app/research_web/asset_routes.py` 直接导入覆盖）与 `scripts/ci_pytest_weights.json`，保持既有分片与门禁规则不变。

> **2026-12-16 授权项 1（Project Constraints 门禁接入与分片权重回填）**：在用户明确授权下，`.github/workflows/project-constraints.yml` 接入 `check_layer_boundaries.py`、`check_doc_health.py --enforce-ratchet` 与 `check_dependency_hygiene.py` 门禁，`scripts/ci_pytest_weights.json` 回填全部 103 个缺权模块的真实 JUnit 耗时（覆盖率 322/322 = 100%）。

> **2026-12-13 Track B（M2 · `/mcp/harness` 只读联调入口登记）**：新增只读脱敏联调脚本 `scripts/verify_mcp_harness_pit_e2e.py` 并映射至 `scripts/ci_scope.py`（对应回归 `tests/research_web/test_mcp_harness_pit_tools.py`）；未注入 `RWB_HARNESS_PAT` 时严格返回 `MANUAL_REQUIRED`，严禁绕过 OS Keychain 或伪造令牌，不改变既有 GitHub Actions 分片、配额或常驻部署门禁。

Mac mini 本地常驻服务的发布交付统一优先走 `rwb resident {deploy,rollback,recover,status}`（`research_workbench_entrypoint/resident/deploy.py`）：在独立工作区完成验证并准备干净源仓库后，Phase 1 在不影响线上服务的情况下预构建 `<home>/releases/<sha8>-<ts>/`（`venv`、`qa-dist`、DSH 与依赖锁校验），Phase 2 持有 `supervisor.lock` 与 `admission.lock`、写入 `deploy-journal.json` 并按 `service.json` 原子切换 `<home>/current`；沙箱/回归演练使用 `--no-launchd` 与 `RESEARCH_HOME` 隔离端口，绝不触碰生产 `~/.research-workbench` 或 `8088/3081/8089`。

留存工具改动与资源迭代测试夹具的配套修正可进入 Research Web Checks 的精确范围。Project Constraints 仍执行资源留存与再生成测试。

技能目录的 Research Web Checks 根据 GitHub 的真实 base/head 差异选择范围。精确命中时复用原分片调度运行为能力目录、沙箱和文档登记的测试，固定 DSH 与实际 macOS 安装继续由 Bootstrap 验收。

投资大师 Skill 沿既有 Web wheel 安装合同验证。Mac Bootstrap 核对已安装包中的指令、案例和引语资源，固定 DSH 的原生发现测试与模型推理验收分别记录。

DataHub业务工具的CI沿既有mcp_datahub_only精确路径闭包：新增规划、来源适配、仓库桥和任务schema对应
脚本纳入原lane，补充仓库管理/MarketStore/诊断合同；混入未知Provider或main.py仍走全量。
Constraints与同候选macOS Bootstrap独立验收，源码通过不等于WeKnora部署完成。

附接 MCP 保全复核的当前前移仅修改原 Native 联合操作员。沿同一任务和 PR #284，
在既有测试模块验证五个保全模式的 forward apply 与非完成后回滚的 `preparing` 恢复：
真实持有 BirthFence SQLite EX、安装作用域及原 Operations 后，配置校验和前版健康／保全复核
均通过，才进入切换或删除准备 journal。失败须证明未 stop、checkpoint 或切源且原 journal 保留。
Trial、完成后回滚与其他阶段不套用此门；回归、同候选 CI、Mac mini 部署仍分别取证，
不重建已过时的财经日历部署 profile。见[范围与顺序](research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

原操作员源码与 `test_model_provider_upgrade.py` 两个确切文件由 `research-web-native-upgrade`
显式选择 L4/full-delivery：完整模块、原通用完整检查、Constraints、Checks 和同候选 Mac Bootstrap
均须分别取证。Bootstrap 的 PR／push 路径已同时覆盖源码与对应测试，测试单改也不能漏过 Mac 门。
Windows 门交对应真机执行，Mac 不 dispatch；邻近未登记 resident／测试路径仍按
unknown L4 fallback 保留缺口，不能用局部回归或路由计划代替整模块、CI 或实际升级验收。

管理员构建可显式使用 `./rwb-docker build --wait --task-id TASK`（需要时加 `--refresh-dsh`）；
exit75 表示请求仍为 `waiting_resources`，不是构建或交付通过。`capacity --json` 只读，不能用
`build --help` 代替探测。已有获准的续跑观察可调用 `resume --next`；本功能不创建或启用自动化，
不另建任务/工作树/PR、不重复已核验结果，也不清除未知锁。真实构建、资源设置及平台验收分别留证。

管理员队列及 `rwb-docker` 源码路径显式进入 L4/full-delivery 的 Docker 合同路由，不以未知路径的
通用 fallback 少选门当作准入通过。Mac 功能任务使用既有 Bootstrap 和 macOS Docker Desktop 门；
Linux Docker 产品门由对应真机按 exact SHA 接手，不从 Mac dispatch，也不阻断独立的 Mac 本平台验收。

Host批准知识scope、原生query/read运行合同及0004可选源码资产分别显式路由L4；离线formal/current/API/store、runtime Node与补丁文本catalog分开，保留Constraints/Checks/MacBootstrap及Windows/Linux交接，未认证真实KB/模型或上游应用。

架构证据检查器及其测试使用两条精确文件映射保留L4原验证闭包，邻近未知工具仍拒绝。原Checks分片清单显式执行formal-scope、Store和Native能力三模块，确保新增授权／回滚断言实际参与CI；不新增作业或执行真实知识服务。

本机知识资料迭代沿现有Checks离线Python清单、Node通配符和同候选Mac Bootstrap；原九份WeKnora回归保留，新同步／会话及纯文本五模块加入原步骤。目录、实际Embedding、零生成、权限撤销、浏览器和原报告分别留证，合成合同或冷Doctor不认证这些现场结果。增量预算见[Actions额度](actions-budget.md#本机资料同步与当前研究预算2026-11-20)。

管理员维护停止的 stage 时，原任务未完成而业主明确接续可使用 `owner-handoff`，默认预览，原件与计划摘要核对后显式应用，步骤见 [Docker 管理](research-web-docker.md)。

策略验证的 Mac mini 升级在独立工作树绑定实际旧版及 PR #308 合并树。沿既有操作员测试、独立评审、通用 CI 和同候选 macOS 15 Bootstrap 取证。原账号保全、网关与主实例版本和正式账号冻结行情复跑分别记录，Windows 执行交对应设备。

策略验证沿现有 Python 与 Node 批次运行离线边界例，真实用户冻结包在独立 Web Host 和 Chrome 实跑。注明回执对应的输入摘要、规则结果、逐笔分页及候选身份。

常驻存储身份固定升级先验证实际已接受的前版，再复查作业占用、v4 事务保全、双入口 MCP 和活跃研究。正式 APFS 登录作业激活及实机重启独立取证。

Research Bot 本地验证复用共享测试环境。Research Web Checks 的现有 Python 批次加入 Bot、通用自动化和原生技能准入回归，Mac Bootstrap 在既有步骤核对安装资产及 Doctor。

常驻身份与网关源码修复走 macOS Native 维护路由。原三项 CI 核对同候选，随后使用实际 boot UUID、精确监听和原账号登录分别验证生产恢复。

财经日历验证按宏观官方样本、离线账户/API 合同、候选本机浏览器、登录态参考对照和同候选 macOS 安装分别留证。
没有实页对照时不得宣称像素级复刻通过；数据源失败保留原状态，不用夹具替代。

逐日市场验收同时检查滚动／选日、原件实际内容和三个旧入口；预检／一次性导入与定时采集分别留证。

私网事件与旧行情入口补丁保存实际403／隐藏入口RED证据，使用真实Gateway→Host及全壳层CSS
回归后再冻结新产品；原profile不改，后继部署固定实际已接受前版。来源手动一次与计划启用分开，
始终保留采集/MCP关闭；新候选须独评、完整Router、三CI/Mac安装和实际页面复验。

综合总览本轮在独立 worktree 接入真实九指数和原事件／评分读取；Node 离线浏览器与真实
公开源分别留证，不能互相替代。Bootstrap 原步骤新增四静态资源逐字节校验和 Provider
导入，Checks 原 Python 步骤选入九指数测试；同候选 Mac 安装、受管部署与关闭状态另验。

## 原 PR 发布候选快照

同一任务修补后，正式 publish 以当前受管 integration HEAD 冻结本次候选，原 PR 复用核对与新 PR 正文使用同一快照。先完成该候选的真实验证与独评，再沿原任务发布；候选或远端身份变化仍拒绝，不能把旧 prepared 候选的结论转记给新提交。严格 prepared-amend 的未发布边界、原调用／CI返修计数与历史回执继续保留。

## prepared 冲突恢复诊断兼容（2026-11-06）

本轮交付遇到受管 prepare 已保留真实 `mergeFailure`、而 prepared amend 严格读取器不识别该诊断字段的前置缺陷。修复只让正式入口识别并原样保留有界的历史合并冲突诊断，不手改实际回执，不把冲突、未发布或待 CI 状态改成通过；WeKnora 源码、部署和业务报告完成仍分别取证。

可选诊断存在时必须恰为六字段：`classification=merge_conflict`，非零整数 `exitStatus`（1–255），`signal=null`、`errorCode=null`，整数 `stderrBytes`（0–4 MiB）和小写64位十六进制**字符串** `stderrSha256`。字节数为0当且仅当哈希为实际空字节 SHA-256；额外字段、异常类型、信号退出、越界预算或非字符串哈希继续拒绝。保留诊断不授予发布、CI、备份替代或清理权限，原 SHA／common directory／干净工作树／远端未发布／PR 与 CI 状态等全部拒绝门保持；后续只能沿原正式 prepared amend 与验证流程推进。

同一准入也识别共享控制器原样留下的 `command_failed` 诊断，限 Git 退出码 128、
非空 stderr 的有界摘要、无 signal 和 spawn error。适用对象必须已由原 prepare
恢复到 `prepared`。工作树、合并父链、未发布状态、精确远端和可恢复备份仍独立验证；
原诊断随正式回执原样保留。

## WeKnora 候选交付路由（2026-11-06）

本轮为 macOS Web 功能开发，涉及公开接口、身份与持久证据，使用隔离 worktree、完整 changed-set Router、独立语言／安全评审及原三 CI／同候选 Mac 安装。九份 WeKnora 离线测试加入原 Checks 清单，JS 沿原通配符，Mac 原静态资源检查核对 `knowledge-settings.mjs`；无新增 job、runner、依赖或超时。真实服务、免费模型、20题业务金标、原报告窗口交接、迁移和部署分别登记，不能以 mock 或补丁可应用证明完成替换。0002只检索profile已实现为源码补丁，UI上传／重解析零生成验收仍 BLOCKED，Go目标用例NOT_RUN（原生初始化崩溃，运行BLOCKED）；成功测试临时根仍按原同批身份回收，失败原件保留。[资料合同](research-web-weknora.md)

2026-11-06导航部署为macOS Native维护，沿独立worktree、共享测试环境、受管20节点临时根、完整Router／独立Python评审及同候选原三CI。固定5ff旧版、b192产品，受审执行源码必须保留在resident/artifacts/<target>/source，不能以待清理工作树作为恢复依赖。必须在锁内复核活动、全账号保全、采集off及双向实际MCP=False；Windows/Linux产品仍交对应设备。

2026-11-06统一导航验收使用独立worktree、项目共享测试Python及固定Node；复用已有Playwright/Chrome启动owned loopback夹具，真实前端只访问合成空API，真实数据／模型／常驻服务均不参与。沿完整changed-set Router、独立评审、原三CI和macos-15安装，不在Mac派发其他平台产品任务；浏览器进程与临时服务在finally关闭。

## 研发进展维护

用户可见迭代须同步维护 `app/research_web/ui/progress-data.json`，核对日期、来源、负责人、范围和实际状态。
PR 合并不能替代必需验收；环境启用、业务验收和他平台支持分别记录。当前任务交付前保持开发中或待验收，
不得用尚未运行的 CI 自证已交付，也不得只改快照日期充当内容更新。

执行 `node scripts/check_product_progress.mjs --write` 并提交生成的 Changelog 区块；再执行
`node scripts/check_product_progress.mjs --base <任务基线完整SHA>` 验证维护义务。
无用户可见变化时，在本任务 `.ai/reports/` Markdown 独立记录一行
`Product-Progress: not-required — <至少十二字的具体理由>`；无内容更新且无解释时检查器拒绝通过。
仅展示经过核对的公开说明，不包含私有路径、账号、业务数据、凭据或完整工程流水。
内容契约见[前端](research-web-ui.md#研发进展与更新日志)。

事件／日历研究在隔离worktree开发，新增个人SQLite、原件、固定回测与六维资格时执行完整
changed-set Router、独评及同候选Mac安装门。测试用获准独立环境和受管≤20用例批次，失败后
沿原receipt/root重跑、保留原proof，真实成功才按身份退役；不以语法或合成分数代替业务接受。
来源采集使用原Automation调度器，需宿主Native通用开关和逐源确认；tenant原禁用通道不放开。
真实源失败、历史PIT缺口、生产启用和跨平台层级分别记录。详见[事件研究](research-web-event-research.md)。

入站 MCP 源码、六份 focused测试与 DataHub frozen-read 边界显式路由 L4/full-delivery；保留 Project Constraints、Research Web Checks、Mac Bootstrap 和其他平台交接。Mac任务最终绑定 exact candidate/base 与 hostPlatform/taskKind；离线通过不能代替私网部署或原生 OAuth。

2026-10-31起Mac干净安装CI沿原单job切换至`macos-15`，保留全部原安装与健康门；macos-14因官方brownout在启动前取消的旧记录保持CANCELLED。较早迭代的镜像名称只描述当时证据，现行要求以AGENTS及安装文档为准。

## successor 的交付与现场证据分层（2026-10-31）

该任务按高风险 macOS Native 维护路由隔离开发与完整交付：`handoff-trial-retirement` 只交接固定 90e 的旧 journal／phase／执行器，v5 小型 pyz 仍走原 `Operations/execute/recover`；fresh retry 另以已完成退役的 b800 rollback 回执和 db2 新资格开事务，不泛开旧 quarantine。不得修改冻结原件、借未准入控制器或用开发 worktree 替代生产依赖。

三 EX 锁、安装 lease、BirthFence DB EX、精确 job／managed PID 终态和实际 bind 释放须有真实证据；每事务最多 8 项 spawn 意图，任一 pending 保持 UNKNOWN，不能把上限当自动重试额度。原 15 账号 consent 在交接事务中冻结，终态前不得清理或重开 seal；2026-10-31 现场任务已在终态后独立清理为 admin＋新 test，并核对原 admin 凭据及模型配置。原步骤的测试／import、完整 Router、独评、最终 SHA 的 CI／Mac 安装与实际常驻全入口分别记录，未执行继续 NOT_RUN，不能据通用检查宣称 Docker／Windows／Linux 实机通过。详见[handoff 与 fresh retry 合同](research-web-trial-successor-handoff.md)。

## 授权历史试验退役的维护路由（2026-10-30）

本次是 macOS Native 受控维护；用户明确授权丢弃历史 RWB 试验会话和 Wind UNKNOWN，保留账号与模型配置。仅封闭 `apply-trial-retirement` 模式中，这些历史状态及旧 `active: null` 不再独立否决切换，不能据此签发普通空闲证明或扩大其他模式权限。执行复用原三锁、BirthFence、`recover` 和精确进程身份复核；未知归属或中途崩溃保留栅栏，不自动重试。

既有 CI 步骤覆盖三份离线测试模块与维护 import 检查，无新增 job、依赖或超时。离线结果与最终候选的完整本地回归、Router、CI、实际备份／退役／切换及认证验收分别记录；未执行保持未完成。Windows/Linux 产品验收仍由对应设备负责。完整入口与恢复要求见[试验退役合同](research-web-trial-discard.md)。


备份快照的可选 FD clone 与单文件容量门仍属于既有 Git 交付工具链。只有同一次
受管操作中原本必要且成功的 resourcePhase 可复用其确切绝对 Python 选择；通用
解析器、standalone、跳过／失败或测试替身不由此取得新凭证。源哈希后、helper
spawn 紧前还须拒绝式复核，可能执行后的漂移保持 unknown 且不流式重试。所有
原 FD/path/hash/fsync/fsck/实际还原门保留；pack／checkout 整体峰值和 PR250
实际 Git 清理不由局部数据测试证明。详见[计划](plans/2026-10-30-backup-cow-admission.md)。

自选CSV有限slice在原Research Web Checks Python步骤追加test_watchlist_import.py，Node仍走原glob；Mac Bootstrap原静态清单加入watchlist-import.mjs及后端import，不新增job/runner/timeout/依赖。单Host线程屏障需真实Store.files/save的RED→GREEN与回滚保全；跨Host/断电不认证。完整Router/独评/同候选Mac安装及远端由任务回执另证，详见[合同](research-web-watchlist-import.md)。

报告生产UI先在独立worktree绑定真实GET元数据的隔离预览，禁止该预览连接Native/供应商/Office/模型或提交生产；前端回归按完整changed-set Router与原三CI/同候选Mac安装完成。与旧b800恢复独立，unknown不补空闲，源码通过不替代常驻切换或Word/下载验收。

研究场景首批在Mac隔离工作树完成源码／真实临时Host及Chrome旅程；全changed-set Router仍L4，所有平台总门保留。使用项目固定Node24.19及明确可执行的`RWB_TEST_PYTHON`复用已有测试环境，环境缺失不能伪造安装或跳过测试。五类目标／源权限／原件／未知创建／质量绑定与旧入口反例需先失败再修复；源码、原通用CI、同候选Mac安装及常驻登录页／真实模型单列，Windows/Linux按本章平台交接，不从本机dispatch。模块文档、README复核和每组结构决定必须随全变更集更新，不调整约束来隐藏遗漏。

分钟K本轮为macOS功能开发：完整changed-set Router L4、独立Python/JS评审、原通用门/同候选Mac安装；Windows/Linux交对应真机。真实源18组合与包含除权日窗口、浏览器各模式/副图/页签分别取证。排空未知或活动不切换，源码完成不等于常驻上线。

候选0e4ceeb2的Checks40262625759在40m上限取消：Python7109通过/72原skip/117subtests（2201.70s），另47通过（0.89s）；JS1199通过/3原skip（20.80s），但step因总时限取消，末尾固定编辑引擎检查NOT_RUN。完整日志18446774B保留原失败归属；只把原同一ubuntu-latest job有界延长40→45分钟（增加5分钟），不新增job/runner/依赖/跳过或删除用例，不改变permissions/concurrency。约132s依赖安装+约37m Python已耗尽旧预算；新增分钟合同本地亚秒，不把超时伪称功能通过。新候选重跑原三CI/Mac安装，不rerun旧run，CI不调用实际供应商或模型。

私网网关架构文档导航修复复用同一 `Choose contract test scope` 步骤新增
`gateway_documentation_only`：真实差异必须命中 `app/research_web/multiuser/gateway.py`，
其余文件仅限两份相关 Python 合同、04／05 架构说明、README 复核回执、生成的 Python 文件索引、
本 workflow 与范围测试。命中后 Python 只运行账号网关与文档路由两个模块，JS 只运行账号会话与
额度治理；混入其他产品源码、其他测试或未知文件仍回退完整路径。Python 命令放在
`scripts/run_gateway_documentation_ci.sh`，因为内联会使该步骤的 `run: |` 解码超过 GitHub
21000 字符上限；沿既有 `run_fingpt_source_ci.sh` 的脚本化做法。该收窄起因是全量合同按既有
记录超过 45 分钟作业上限被取消，不是用例失败；实际候选仍须取得自己的 CI 结果。
脚本本身也在允许清单内；漏登记会让本任务 diff 回退全量，例如 `649cabf4` 候选即因漏登记而
重跑完整矩阵（作业随后被取消），不能把该次取消当作测试通过。

接口响应 schema 与参数说明沿同一选择步骤使用 `api_doc_only`：真实差异必须命中
`app/research_web/schemas_responses.py` 或 `app/research_web/api_parameter_docs.py`，
其余文件仅限 workbench／asset 路由、`main.py` 的单点接线、对应 Python 合同（含
`test_api.py` 相关用例）、04 架构说明、架构映射、README 复核回执、生成的 Python 文件索引、架构首页及 Atlas、
本 workflow、范围测试和 `scripts/run_api_documentation_ci.sh`。命中后 Python 运行参数/响应
文档合同、`test_api.py` 中的 schema/字段校验与同源用例、workbench 操作、asset loading／directory 和文档路由，JS 只跑
workbench、asset loading 与额度治理，并跳过编辑引擎安装；混入其他产品源码、其他测试或未知
文件仍回退完整路径。`main.py` 只在同一差异命中 `api_parameter_docs.py` 时获准，并始终由
上述相关用例验证主应用接线。原因同样是全量合同超过 45 分钟作业上限被取消，不是用例失败。
脚本与允许清单必须同步登记。

分时正式接入沿原Checks步骤登记分钟合同回归，完整changed-set Router/独评/原三CI/同候选Mac安装不减。真实分时使用账号隔离DataHub快照，分钟K仅核验样本不冒充实现；受控部署仍等待实际空闲/保全/恢复门，旧Wind未知不能由本功能源码绿替代。

全市场广度组合按用户批准纳入PR233/235/237，固定产品4c72ed43与实际前版b800e503；独立worktree实现封闭apply-market-breadth，完整Router/原三CI/同候选Mac安装及独评后才准入。旧active=null/Wind清理未确认继续阻断，不补假见证或清标记，不执行未实现恢复、周报重放、模型或日程；源码交付与现场上线分别留证。

来源活动见证必须覆盖真实冷 Host，不能仅给 SimpleNamespace 补空属性而漏掉真实构造。先观察实际 HTTP `active=null` 的失败，再初始化原有来源登记表，联合 resident、来源生命周期和真实 API 回归；缺失或异常见证仍拒绝，不能改回宽泛 getattr 默认空。此修复不等于旧 Wind 现场恢复，也不授权部署或重试模型。

Wind poisoned 恢复准备先验证逐项活动见证、旧 Host 无见证/运行 Future/混合未知拒绝，以及无强杀单 PID 构件。只读 preflight 不代表已持维护锁、全账号冻结或允许执行；本轮没有 apply。旧不可变 controller.pyz 不识别新 journal，须先解决受控兼容迁移和崩溃恢复，不能伪造旧 transaction、暗换控制器/hash、清 poison 或以普通 restart 绕未知。离线测试禁止 Office/供应商/模型，完整 Router、独评及适用 CI 不省略；现场历史稿/Word/认证下载另验，定时保持关闭。

部署衔接回归必须执行真实operate并让原g.verify_primary和LegacyBinding参与，不得mock关键门成None。v2仅先做非空闲身份前提，桥后完整原Primary/Host/Native门不减；字段未知或其它活动拒绝停机。旧v1保持原顺序，现场deferred的绿源码/CI不能当真实切换成功。

华安提交/恢复改动的本地邻近闭包必须同时包含test_report_weekly_historical_acceptance.py、test_report_weekly_quality.py及test_report_weekly_admission.py。历史路径需用真实ResearchService、合法Provider合成证据、真实scope/send/claim；不能整体替换weekly_data模块后把尚未抵达Sender的失败当成unknown/accepted恢复证明。先断言数据门、RPC及收据前提，再核历史用途、owner和冻结证据。CI已登记该模块，夹具修复不移除或跳过用例。

华安准入后继先冻结完整产品祖先bacb423ce（含PR227单位/出处证据及已批准PR229行情展示），再只改受审Native操作员/测试与文档。apply-etf-weekly-admission以固定36fd为前版，显式封印维护意图才能结束旧等待；恢复不重发模型，维护意图/回执缺失或冲突拒绝。领域动作后窄GET刷新旧缓存，原三锁、全账号活动与恢复门保持；与统一部署窗口衔接，不独立切换或在窗口启动模型。

华安准入/账本修复先以真实ResearchService.send重现错误capability data gate，不能再mock send绕过。逐层验证Host→Native Tool→Python→Seatbelt真实读取；预检/claim/已接受/未知并发与重启分开，旧sender缺证保unknown。用户已选保留旧运行、修复部署后新版本手动验收；原Wind/正文/文件门和独立部署授权保持。

全市场预览修复部署固定用户批准的e56d9718组合产品和36fd990c旧版，经原三CI/同候选Mac安装及独评后，由 `apply-market-preview` 走原version4锁、全账号后台/市场空闲、BirthFence和恢复事务；前版变化或存在活动任务时停止，不覆盖其他部署或提升旧证据。

资产幅字段采用封闭V8部署：先固定包含PR216/217/219的真实合并组合，再对最终操作员运行完整Router、独评、原三CI和同候选Mac安装；前版为实际b4384470。沿本任务既有部署授权执行持锁空闲、BirthFence与全账号保全，后台跟踪/Automation/Workflow活动或未知拒绝，旧恢复合同保持。

华安历史验收是显式非正式Run用途，不是正式数据门豁免。独立worktree验证可信用途在owner、冻结、DataHub、重试/恢复、渲染与最终门的完整传播；普通调用、模型自声明和快照字段不能开启。先取本机、独评、完整Router及原三CI，再按明确授权更新常驻并跑真实历史稿/Word/下载；历史通过不更新正式pointer、不解锁定时。

华安 v1 获批后主线合入 PR209，旧固定产品不能通过放宽 latest、路径或 blob 门部署。v2 在新独立 worktree 固定组合产品56709a8d，保留旧模式；完整本机、独评与原三CI先完成，再请求具体新目标部署授权，不把2e1ba701的批准外推到新增产品。

华安固定Native配置在独立worktree完成最终产品pin、1745项本机回归及独立评审，再运行完整changed-set Router、原通用CI和同候选Mac干净安装。原读取器/旧模式/保全恢复不放宽；配置源码合并不等于授权部署，不调用Office或模型，不启用日程。取得明确常驻更新授权后才按原锁、真实空闲与全账号保全事务切换，再执行本期正式Workflow与Word交付验收。

今日发现实现先完成只读预览与显式冻结/单次提交合同、跟踪独立启用/去重/日限及账号容量恢复负例，再执行完整Router、独评和同候选原三CI。Checks只在原Python步骤追加三模块，JS保留原通配符；Mac安装同一步核对discovery静态资源，无新job/runner/timeout/平台dispatch。真实模型、生产计划与部署保持独立NOT_RUN，细则见[今日发现](research-web-discovery.md)。

华安真实底稿投影发现经济可选字段丢失后，先以冻结 XLSX 反例补齐 Provider，再由 Host 独立重放九字段；原件、原失败、旧预检通过均保留版本归属。沿完整 changed-set Router、原通用检查与同候选 Mac 安装，原 Checks 同一步增加近处经济字段测试，无新 job／runner。真实 Word 与认证下载仍单独验收，日程保持关闭。

SPDR 原生快照迭代在 Mac 隔离 worktree 开发，先验证四项闭合投影和原件绑定，再用单次公开取数、独立 socket-only
PostgreSQL、跨会话/Host 与 PG 重启及第二空库恢复验收；CI 不访问厂商、模型或正式数据库。
两新测试模块沿原 Checks 同一步，原三 CI 与同候选 macos-14 安装门保持。未更新常驻服务或外盘，其他平台原生保持 NOT_RUN。

2026-10-23：终端profile闭包先运行后端130例与完整操作员／网关／resident回归，不安装依赖、不改秘密或常驻服务。`apply-market-terminal`仅复用原封闭Native部署通道；PR201合入后主任务固定最终产品身份，完整changed-set Router、独立评审、Project Constraints／Research Web Checks及同候选macos-14干净安装均须重新绑定。实际切换、认证页面及全账号保全另取证；产品CI或本地通过不能认证这些层级。

2026-10-23终端v2先交互v0确认A，再复用原Checks定点Python与JS通配符、完整Router、独立评审及同候选Mac安装CI。公开源、隔离浏览器和常驻认证各留真实证据；缺历史的分项／总分／仓位待验证，金元普通客户端不等于官方API。部署沿保全与恢复事务，Windows/Linux交接不冒充本机完成。
2026-10-23构建器对账先做只读preview和完整本机回归／独评／原三CI，现场apply／recover只能使用相同指纹且实时身份、活动任务与预算仍匹配。恢复后继续原20GiB缓存预算和restore-verified旧任务worktree清理；不手改收尾回执、不重置引擎、不删未知资源。

2026-10-23来源与宏观研究仓任务在原Checks的Python步骤登记官方封包离线模块，其余回归扩展既有文件。完整changed-set Router、原通用仓库门及同候选Mac干净安装均保留；有界公开请求、独立临时PG、源码评审、CI与部署分别记录。业务错误封包/空序列不能用HTTP200或测试数代替来源可用性。没有新runner、依赖、跨平台产品dispatch或模型调用，现有服务、正式库及外盘保持无操作。

2026-10-23市场限价/昨日/历史任务沿原全市场Checks定点清单、完整changed-set Router、独立评审及原三CI/同候选macOS安装。封闭apply-market-history固定旧51f09、产品4f0a248f，原version4事务和全账号保全/恢复保持，采集inflight活动或未知拒绝；只同步固定目标锁清单，不安装包/启用数据库。实际部署、交易时段真实源、认证页面和保全分别留证；历史来源不足明确缺口，不以离线或一次访客返回冒充连续30日。
华安 Excel 先行扩展原 Checks Python 步骤中的离线 Provider/实例回归，保留原安装、JS及质量门。Mac 本次是 Web 功能与 Native Excel 验证，完整 Router 仍记录共享 Wind 路径触发的桌面门，不从 Mac dispatch 含 Windows 的桌面矩阵；未执行门按原状态交接。真实原生导出、日历、模型、Word与常驻部署分别留证，不因离线通过关闭真实验收。

2026-10-23资产精炼与筹码使用同一隔离产品任务：原Checks步骤增加chip_inputs定点回归，原Mac安装步骤逐字节验证四个本地新资源，无新增job/runner/依赖。完整changed-set Router、独立评审、真实CJPY冷启动和宽屏单行读数/绘图区对齐分别留证；固定部署profile须绑定最终已审产品SHA，持锁以实际驻留版本为恢复基线，不采用旧51f假设。其他平台产品验收仍交对应真机，Mac不dispatch Windows/Linux。

2026-10-23公开indices仓库桥复用现有Checks Python步骤，追加MarketReader及opt-in临时PG测试，不新增job/runner/timeout/依赖或平台dispatch。macOS本机只用已有批准venv及既有socket-only临时PG helper；PG5432、生产配置、外盘、真实凭据与模型保持无操作。缺显式PG环境的CI保留skip；本机PG成功不替代同候选Mac干净安装和通用仓库门，评审/发布由root统一绑定。

PR188合流后，当前用户已明确批准“组合验收后一起部署”，包括已合并锁中的baostock0.9.4／psycopg3.3.6；不启用或迁移数据库，不改外盘。尚未成功切换的v5将PAYLOAD固定到完整产品88ef3817（含资产9bc4与DataHub研究仓），PREVIOUS仍51f09；旧profile不变。旧a114候选三CI全PASS只属于旧树，新组合必须重新完成本机兼容／独评／原三CI和同候选Mac安装后才由root部署，本次文档不安装包或切换。

2026-10-22资产v5业务索引预检修复保持原完整changed-set Router与模块文档门：仅v5复用64 MiB安全业务读取，元数据和旧profile保持。PR187 Constraints run39794625674因模块文档／结构复核缺失失败，须补实际影响说明并正常提交后重新绑定原三CI／同候选Mac安装；不删规则、不手工涂改原run或以局部769／112和独评173项代替CI。停机前拒绝不表示已部署，正式切换仍由root完成原资格、锁、明确空闲和全账号保全。

研究仓本轮先完成隔离临时 PostgreSQL、DataHub缺口/授权/取消回归与独立评审，再绑定完整候选的本机门和Mac安装CI。新增测试仅扩展既有Checks步骤，不用厂商网络或真实模型替代离线验收；正式数据根、生产连接、迁移及常驻部署另行授权，Windows/Linux交接各自真机。

2026-10-22资产交互v5固定部署在Mac mini隔离worktree交付，仅新增封闭profile与近处回归，固定PREVIOUS=51f09、PAYLOAD=PR185真实merge9bc4。原完整changed-set Router、独立评审、Project Constraints／Research Web Checks／同候选Mac Bootstrap继续适用；产品三CI不认证操作员候选。只有最终资格通过后，root才按原锁、明确空闲、BirthFence、全账号冻结及version4事务部署；本轮文档不执行apply，不以预览或本机installed环境替代实际版本／认证页面／保全证据。

2026-10-22 资产交互与数据任务仅在原Research Web Checks的Python合同步骤追加目录、按需加载、封闭CJPY结构化数据及Provider规范化四模块，并在原Mac Bootstrap两处静态名单追加asset-search.mjs；不增job／runner／条件／依赖，原全部必需门保留。Mac本机fixtures、有限厂商预检、认证浏览器、同候选Mac安装CI、常驻部署分别认证；目录5577条和局部后端通过不代替其他层。Windows／Linux产品dispatch仍由对应真机执行，模型质量判据和费用授权不变。新目录／load API及cache／快照分支按架构map、02／04图和任务报告记录，不沿用纯静态结论。

2026-10-22 Wind v4部署profile固定PREVIOUS=5495、PAYLOAD=`9b436613aad9136f4959c992c89dd72fc7354ed5`（PR180真实merge），产品三CI已通过且候选/preview/merge同tree。沿原操作员真实Git/固定范围/四profile恢复矩阵、完整changed-set Router、独立评审及v4同候选原三CI/Mac安装门，不增job/依赖或放宽保全。热修38/527、产品CI与旧v3正式恢复5495分别留证，不能转写为v4最终通过；实际切换仍由root在最终资格、锁、明确空闲和全账号保全后执行。

华安ETF周报自动生产沿既有Report Workflow/私有DataHub/DSH/Host质量链，不调用旧AlphaFoundry执行器。
本期黄金历史的显式单点补查复用原 Checks Python 步骤，追加 `test_report_weekly_gold_supplement.py`，
不增加 job、runner、依赖或平台 dispatch。补查资源与原 EDB 均由 Host 重读复算，旧来源合同保持；
离线、原生预检、正式 Run、Word 逐页交付、同候选 CI 及常驻切换分别留证，定时继续关闭。
先冻结真实底稿指标与同源API口径，再验证周五15:30、一交易日滞后、短周、海外收盘、未知受理和撤权。
规范正文、中文presentation、原版式图表及最终归档须同版本绑定；旧稿与母版保留。原质量门不能由
模型自评、子Agent数量或文件完整替代。离线回归、候选Mac安装CI、真实取数/成稿、逐页视觉、三个周周期、
常驻部署及收尾分别留证；未完成保持NOT_RUN/BLOCKED。详见[周报合同](research-web-etf-weekly-production.md)。

2026-10-22 v3真实切换触发索引保全拒绝时，先保留原24业务键/12账号对账和recovery_required/fenced状态，由root走既有受管精确恢复；不得改摘要、忽略键或编辑immutable controller放行。启动默认键问题在独立热修复worktree内改Store序列化并补test_store回归：旧盘缺失且精确默认三键仅在内存，首次真实变更才持久化，既有空键保留。沿原Router/评审/三CI及同候选Mac安装门，不增job/依赖；本机通过不能替代恢复终态、实际版本/账号保全或后续部署证据，未执行保持真实状态。

2026-10-22 Wind工作区按隔离Web功能任务执行，新增test_asset_history并把原datahub/catalog/cjpy/broker四模块加入现有Checks；无新增job/runner/timeout/依赖。固定复权与历史/偏好API属于公开合同变化，完整Router、文档图文、独立评审及同候选Mac安装门保留。Provider/历史/空闲/JS检查点、有限真实预检和浏览器几何/全历史分别绑定证据；合并不推定常驻已部署，Windows/Linux产品只交接对应设备。详见[批准计划](plans/2026-10-22-wind-asset-workspace.md)与[预算](actions-budget.md)。

全市场概览沿既有Checks Python步骤加入provider与无会话服务定点合同，JS沿research_web通配符；真实公共源采集与浏览器另在本机留证。市场采集独立于研究任务，验证来源覆盖、缓存、取消和租户隔离，不触发真实模型或厂商登录。当前Mac任务取得原Project Constraints／Checks及同候选macOS Bootstrap；Windows/Linux由对应真机交接，常驻切换另行授权。

资产摘要产品 PR175 合并后，正式交付独立 `reviewed-asset-observation-v2`／`apply-assets-v2`：固定旧版 `9bc12355` 与产品 `93d62be6`，再对操作员最终候选执行完整 Router、独立 Python 评审及原三项 CI。合并后从干净、共享原源码 common directory 的目标 worktree 和生产 venv 部署；开发目录的未跟踪文件不移动、不改忽略以绕过检查。持锁核对研究、日程、资产及 DataHub 明确空闲，冻结主／私有全部业务索引后按原 v4 事务切换，实际版本和保全另证。v1／旧模型恢复、自动白名单和跨平台职责保持；合同见[固定版本部署](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

资产部署若CI大日志超过原30秒命令预算，应以正式修正、固定读取器SHA256、独立评审和同候选CI调整有界下载时间；不改现场模块或资格回执。本轮实测2.31MB日志47/49秒，下载上限120秒，其余资格、冻结和保全条件不变。

资产观察部署使用已审 `model_provider_upgrade apply-assets` 的固定版本合同。先交付操作员源码并通过同候选CI，再执行原空闲/冻结/恢复事务；Native空闲不能替代资产观察与DataHub查询终态证明。实际版本、保全与浏览器另证，不改自动兼容清单，详见[部署合同](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

常驻发布目录可能是独立 clone：先只读核对原 GitHub origin/common/inode，不把发布仓库改造成开发 worktree。新增恢复身份须先做三仓库回归，再执行完整 changed-set 约束和同候选 Mac Bootstrap；停机前确保两角色均已有精确目标对象。

旧5df常驻实例交付PR168导航时，联合操作员只接受五个已审UI blob及原模型基线；先验证实际拒绝与范围正反例，再走原model_provider升级回归、Router、独立评审和同候选Mac安装。实际切换继续取得空闲、冻结与保全证明；不临时patch操作员/自动白名单，不调用模型，不替代浏览器效果验收。

模型服务商联合部署先验证真实旧 controller 合同、部分 BirthFence 中断与 finish 内部故障；新增定点测试加入原 Checks 步骤，无新 job/依赖。完成独立评审、Router 与同候选 Mac Bootstrap 后才部署；活动/未知等待，不用本地测试代替常驻证据。

静态部署包含升级器自身时，先在干净且受审的精确目标checkout执行stage-primary-ui；核对现场冻结controller的candidate复用分支与摘要，原tick完成空闲切换及accepted/进程/会话模型保全后，再apply-ui更新网关。helper产品blob必须等于冻结工具blob；不临时patch白名单或恢复算法，候选冲突/活动/未知延后。回归沿原gateway升级模块和Mac Bootstrap，不新增依赖或他平台产品dispatch。

自由分析修复先封存本次实际公报字节与错误报告，离线覆盖数词/推导绕过、原生文件、审计/版本错绑及恢复，再执行完整Router与固定DSH转换器。源码未变的已通过测试可用明确的Git blob/候选映射复核复用，保留真实执行SHA和日志，不伪改为新SHA执行。部署只允许实时空闲/已知状态；保留原研究和模型，最后同Flash原题新case仅一次。

Claw统一菜单先验证纯状态/目录过滤与已有UI回归，再在隔离假数据浏览器核对整行点击、逐层返回、方法/格式多选、斜杠草稿、键盘/输入法、模型及明暗窄屏；不连接常驻研究或付费模型。合并需原Mac Bootstrap和仓库通用门，部署另行明确授权。

系统报告迭代先用已取得 GDP 字节的离线成功/恢复闭环验证，再执行完整Router、独立评审与同候选Mac安装。受控数字合同通过不表示原题分析通过；未核验叙述/口径限制照常保留。部署仅精确SHA空闲事务，原数据与模型保全；最后原题同Flash仅提交一次，预算与质量门不变。

恢复就绪性先复现真实延迟reap与超过1 MB保全摘要，再经正式recover和不可变artifact reader回归；Mac Bootstrap原步骤补临时子进程/大journal探针。身份、读取预算和超限停机前拒绝不得靠裁剪保全数据解决。

Homebrew Python映像回归先在Mac生产解释器下复现，再用内核proc_pidpath核验真实exec路径；既有Mac Bootstrap环境步骤增加同一只读探针，通用Checks保留跨PID拒绝负例。不新增job或模型调用。

网关安全更新回归加入既有 Research Web Checks Python 步骤，覆盖出生竞争、冻结GET、无强杀排空和断点恢复；不新增job/依赖/平台dispatch。真实常驻操作另核对精确SHA、空池和主实例状态，不能用CI代替安全停机证据。macOS干净安装沿Bootstrap。

本轮四项 FinGPT 缺陷先用真实原生 URL/正文/版本记录和反例回归；日期不从 URL/搜索摘要猜，GDP 数字只来自完整闭合布局。独立评审、Router 与同候选 Mac 安装后才按空闲事务部署；Flash 同题仅一次，质量门与既有预算不变。

业务报告指令一致性修复复用现有 Research Web Checks 的 fusion/revision/quality-tool 回归及 Mac Bootstrap，无新增 job 或模型循环。真实 FOMC 六段错误脚本在原 Native 沙箱离线复现；真实模型验证与临时凭据单独授权，四报告 incomplete 不改判为 passed。

数字与最终链接修复先用原GDP错算及旧友好文件回归；算术匹配不清除数值/来源未核验，当前交付必须绑定Host检查版。Mac本地、同候选CI和独立评审后才用精确SHA空闲事务部署；真实Flash复测另记一次提交与实际质量，活动或未知研究必须延后切换。

三组比较必须先完成离线验证和独立评审，再由用户在隔离设置页配置Lite；三组零生成预检全部就绪才各一次串行研究。已预约或回执不确定时不重发；业务质量、模型调用和文件状态分别保留。重建缓存补登记仅由原资源入口根据回收/归档证明执行，不手改账本或删除备份锁。

本轮正文/版本修复以真实 DSH 返回形状及原生沙箱故障为回归依据；新增来源读取的公共 DNS/TLS、总时限和取消回收须单独验证，来源摘要不得冒充正文。合并前执行本机与同候选 Mac Bootstrap；部署仅走保留数据的空闲事务，活动或未知研究延后。用户明确授权的一次 Flash 同题复测与离线/安装验收分开记录。

业务摘录证据回归复用 Research Web Checks 现有 Python 步骤，新增 test_research_business_evidence.py；无新 job、runner、依赖或平台 dispatch。真实四用户模型复验独立于离线及安装检查，按授权冻结版本与任务，保留原质量门和会话配置。

多用户常驻附接的离线绑定、保全及 kernel boot 恢复测试复用既有 Research Web Checks 同一 Python 步骤；精确源码交付之后另做 Mac mini 私有部署与真实双账号隔离验收，不把 CI 或登录成功等同模型生成。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

私网多用户的账号、网关、运行池和CLI安全合同加入既有Research Web Checks四个定点测试文件；
只增加当前安全边界的回归，不扩大为全目录pytest，也不增加runner或平台dispatch。
变更前五次成功运行与新增时间预算记录在actions-budget；Mac仍承担本地Native和macOS安装CI，
Windows/Linux任务交接保持独立。真实模型、管理员初始化、用户迁移与常驻部署不由这些fixture授权。

FinGPT 单引擎质量门变更使用离线来源/数值/续研与原生工具回归；macOS 安装沿既有 Bootstrap。无真实模型调用，未获预算不做付费对比；Windows/Linux 验收交接保持 NOT_RUN，不从 Mac dispatch。

固定 DSH 搜索升级的 macOS Bootstrap 沿用既有空搜索 HTTP 冒烟，并核对 unavailable_count=0；部分覆盖、原生不可见范围与真实工具/文件由本机独立候选验证，不新增平台 dispatch。

macOS迭代若供resident自动部署，仍须完成受管delivery和独立review，确保最新master与
Project Constraints/Research Web Checks/macOS Bootstrap实际checkout树匹配。缺失Mac门时补齐同候选证据；
不因部署紧迫跳过CI、不从本机dispatch其他平台。未知/依赖/迁移变化交给明确授权的专项升级。


Hot 安装变更沿既有 Mac Bootstrap 验收：公开安装器运行后，在 Node 24.19.0 下
验证 Hot 生产依赖导入。此步骤不连接 PG/模型，不替代真实 worker、模式切换或付费
研究证据；Windows/Linux 产品 dispatch 仍由对应真机执行。CI 的受管停止错误保留
非零结果，不用 `|| true` 省略。源检查点与仅记录结果的报告检查点须分别标明。

持久文本验收预算精确匹配专属ledger与launcher测试和guard测试，按L4安全边界保留完整Docker/Windows及macOS计划；历史时钟测试不表示当前政策或模型授权有效。平台任务与总发布就绪继续分开记录。

当前交付平台以 [AGENTS.md 的 Current Research Web delivery phase](../AGENTS.md#current-research-web-delivery-phase-authoritative) 为准：用户已开启阶段二、三，Mac 任务验收 macOS Native 与 Docker Desktop；Windows/Linux 由对应设备执行，缺设备保留交接。Ubuntu 通用 CI 不代替平台真机验收。


本指南用于在开始工作前选择合适的执行方式，并定义可复核的交付证据。共享规则以仓库根目录的 `AGENTS.md` 为准；`.agents/skills/` 中存放已跟踪的项目 skills。`.claude/` 仅是本机可选配置，不能作为共享规则来源。

数据能力仅在对应任务中按需加载：`wind-find-finance-skill` 负责金融能力发现，`wind-mcp-skill` 负责受支持的 Wind 查询；`cls`、`cnstock` 和 `data-connector-development` 只维护 legacy crawler/Connector 层，不能把代码存在误报为当前 Research Web DataHub Provider 可调用。全局目录不再承载这些项目专属 Skill。

## Git、设备与 Worktree 契约

GitHub 是 Mac、Windows 和 Codex worktree 之间 Git-managed source code 的唯一真相源。不得使用云盘文件夹、Finder/Explorer 覆盖、U 盘、移动硬盘或同步工具复制源码；移动介质只可保存 data、database、model、cache 或 artifact。

远端长期只保留 `master`。日常流程固定为：

```text
master
  → short-lived branch/worktree
  → local platform-aware minimal acceptance
  → PR
  → routed CI
  → merge master
  → preserve evidence and reclaim task resources/cache within aggregate20GiB
  → retire merged, unused task source worktrees through GitSafety
```

短期分支使用 `feat/*`、`fix/*`、`refactor/*`、`codex/*`、`platform/windows/*` 或 `platform/macos/*`。Mac 是主要开发机，负责功能、架构、重构和 macOS 本地验证；Windows 默认运行 `git switch master` 与 `git pull --ff-only` 后验证最新集成版本，验证成功不创建分支。只有 Windows-only 缺陷才从最新 `master` 建立 `platform/windows/*`，并通过 PR 回到 `master`。需要 GitHub Windows CI 时，Windows 真机先 checkout 待验 ref、读取 `git rev-parse HEAD`，再从该机 dispatch workflow 并传入 `expected_sha`；Mac 不发送 Windows dispatch。禁止长期维护 `windows`、`macos`、`develop` 或设备专属代码线。

一个并行任务对应一个明确 branch，原则上对应一个独立 worktree。合并后仅在确认提交已进入 `master`、worktree 没有未归并修改且没有进程占用时，才移除该 worktree 和失效短期分支。2026-10-07已启用master保护：PR、最新基线和Actions check（app15368）强制通过，管理员也受约束；平台条件门继续由任务回执校验。禁止强推/删除主线及未解决讨论由远端保护执行；各平台条件 CI 与真机证据仍是项目任务合同，不能宣称全部被远端无条件强制。

## 本地先查已知失败和构建后合同

在 Mac 独立工作树中，完成共享测试环境健康检查并设置 `RWB_TEST_PYTHON` 后，先走下面的快检，再启动耗时的 Router 验收。`BASE` 使用受管基线 SHA，`TASK` 使用当前任务 ID。已知失败从本任务上次失败的 JUnit 选取，直接受影响用例按本次改动选择，两个参数均可重复或省略。纯文档不构建。示例中的重复节点只运行一次。

```bash
node scripts/delivery_preflight.mjs --base "$BASE" --task-id "$TASK" \
  --failed tests/research_web/test_datahub.py::test_datahub_module_exists \
  --affected tests/research_web/test_datahub.py::test_datahub_module_exists
```

- 入口用现有规划器读取完整 Git 差异。已知失败在前，直接受影响节点随后，去重后只交给一次 `test_artifact_retention.py run --mode wip`，沿用同任务锁、最多 20 例、容量门和失败回收。任一步失败立即退出，按原流程带 `--signal validation_failure` 重规划，修复后继续。
- UI、构建入口、Shell 校验或依赖构建的 Web JS 测试有变化时，先校验本工作树源码、锁文件和所有产物。旧构建或缺失时使用 `dev_preview.py build-ui --no-install`，在构建锁内核对依赖缓存，缺失或不匹配时直接失败。其他涉及构建的间接改动显式加 `--shell`。不切换预览服务。设置 `RWB_REQUIRE_SHELL_DIST=1` 执行引用 `shell-dist` 或该环境变量的 `research_web*.test.mjs`，并合入直接改动的 Web JS 测试，每个文件只执行一次。测试后复核构建和候选绑定。
- `logs/delivery-preflight.jsonl` 记录耗时、构建复用、候选和待验范围。无匹配项返回 `not applicable`。仅复用当前工作树通过校验的构建，不复用旧测试结论。正式 L0 到 L4、最终 SHA 专属检查、完整 JS 范围、独评、CI 和平台交接照原计划执行。快检不能签发验收回执。

### 2026-12-23 Mac mini 对照

#586 的 `831ee64` 共 261 个路径。逐路径用 `node scripts/plan_verification.mjs --project . --changed-file <路径>` 重放，26 个 L0、76 个 L1、12 个显式 L4、147 个兜底 L4。整批仍为 L4，16 项本地检查报告墙钟约 1707 秒。另一候选 `4cb182891` 在约 1784 秒后出现 DataHub 失败，之前 API、入站 MCP、服务管理三项累计 1465.447 秒。原任务单例复现约 7 秒。当天截至 18:30（北京时间），主仓 `logs/git-safety.jsonl` 的 `delivery-prepare` 中 5 次 `DELIVERY_RECORD_CHANGED` 合计约 3537 秒，按动作统计，不与嵌套备份相加，也不推断为纯锁等待。重试仍需复核候选及占用，不改变锁或恢复点。

本次以 `c9ce17c59` 为基线，在有改动、未构建的独立工作树运行 `node --test $(git grep -l shell-dist -- 'tests/javascript/research_web*.test.mjs')`，148 项中 56 跳过、零失败。改用 `node scripts/delivery_preflight.mjs --base "$BASE" --shell`，过期产物重建后 9.64 秒、有效构建复用约 2.88 秒均捕获同一条已有的 `data-report-directory-filter` 断言失败，仅 1 项依赖本地 node_modules 的测试跳过。上面的 DataHub 示例实测 8.63 秒，使用基线已有的冒烟用例。不同候选、不同用例只比较发现问题的时机，不能据此推算完整验收提速比例。

## 多窗口批量集成

同一 Mac mini 上的并行任务仍从最新主线分别 `--start`。分配一个集成窗口负责共享 README、索引、路由冲突及 18088 的构建和切换，沿用 UI 即时预览要求。已经发布的 PR 沿原任务交付。独立任务可以继续单独交付。

1. 每个窗口运行本模块验证，提交到自己的受管分支。向集成窗口交接任务 ID、路径、基线与完整 HEAD、变更范围、依赖顺序、共享文件需求、实际验证命令、耗时和证据位置。命令不含凭据。登记后冻结该提交，成员不再独立 prepare 或推送。未绑定的成员返修后重新验证并登记新 HEAD，重新计时。
2. 集成窗口收到首份就绪通知即按 `dueAt`（Unix 毫秒）设置一次会话提醒，每条新通知复核队列。满 3 个就绪模块或最早的模块满 15 分钟立即组批，先到为准。命令只返回时间和状态，不启动后台服务。检查依赖及冲突，按依赖顺序选取成员，剩余成员沿用原计时。另起干净父任务，按完整 SHA 合入，保留各提交历史。

```bash
P=/Users/leon/Developer/ResearchWorkbench-main
batch_delivery() {
  node "$P/scripts/git_safety.mjs" delivery --project "$P" --backup-root /Volumes/WorkDisk/Data/RWB/git-safety --task-id "$@"
}
# 模块窗口在本模块工作树运行，变量来自刚完成的本地验证
batch_delivery "$TASK" --ready --candidate "$(/usr/bin/git rev-parse HEAD)" --verification-command "$COMMAND" --verification-status passed --verification-duration-seconds "$SECONDS_USED"
# 集成窗口使用已登记的任务查询，父任务 ID 每批唯一
batch_delivery "$TASK" --queue
batch_delivery "$PARENT" --start --slug integration
batch_delivery "$PARENT" --collect --members "$FIRST,$SECOND,$THIRD"
```

3. 冲突会保留现场和失败记录。在父树核对并解决冲突、提交后重跑同一 collect。需拆批时先保护人工修改，确认未完成合并已安全退出，再按原顺序重跑 collect，列表只能去掉尚未合入的成员。已合入的提交保留，后续问题在父任务返修并重新验收。禁止重置其他窗口或挪用已发布任务。
4. 统一补齐共享改动，父任务按下文 prepare，对最终完整差异执行 Router、独立评审、一次 publish 和一份 PR 的所有所选检查。更新基线或返修后按新候选重验。合并后用 `--status --defer-cleanup` 确认，安全快进本地 master，切回主仓预览，再由父任务 `--cleanup`。逐个复核成员的登记身份、分支、HEAD、合入、未跟踪及忽略内容和占用。受阻时保留资源并重试。Git common 私有队列记录父任务、成员 SHA、命令摘要、退出时间和空间变化，成员沿用父 PR 的验证身份，原始启动回执不产生独立 PR 或 CI 结论。

完整性检查仅在扫描期间新增的直接 T3 检查点能逐个解释所有缺失提交、对象内容复算一致且无其他错误时重跑。最多三次完整扫描，必须有一次 `git fsck --full --no-reflogs` 成功。其他损坏和持续失败仍阻断交付。

## 精确维护作业目标

`ExactJobBinding` 仅绑定原生产目标或已登记私有演练根、label、plist、domain、端口及
独立已审 artifact。效果前须在真实维护上下文中调用 `verify()`，并另证端口与进程归属；
目标身份、JSON 和一次只读观察均不能授予注册／停止／恢复权限。先完成源码合同、完整
changed-set Router、独立评审及同候选 CI，再由受控操作员完成私有正例和现场资格。
具体接口及 UNKNOWN、disabled 三态边界见[维护身份合同](research-web-maintenance-job-identity-v3.md)。

## RWB Git 安全入口（macOS）

备份通过私有文件传递暂存和未暂存补丁，按块校验原 Git 补丁的 SHA-256。超过 64 MiB 的补丁按同一格式保存，恢复时从文件读入 Git，再逐项比对补丁、文件和索引。备份格式及普通命令的缓冲上限继续沿用；临时补丁需要可用磁盘空间，生成或恢复失败时清理保持阻断。

### 复用研究 Web 测试环境

开始本地测试前先用当前 Python 执行 `python scripts/research_web_test_env.py --check --json`，读取健康解释器路径并设置 `RWB_TEST_PYTHON`，Python 测试直接用该解释器执行。环境固定在 `~/.research-workbench/test-envs/`，指纹由 Python 实现、版本、平台及 `requirements/web.lock`、`requirements/research-test.in` 决定；同依赖的 worktree 共用一次安装，不属于任务临时资源，收尾不删除。

健康检查不安装依赖。仅在缺少健康环境且已获得依赖安装授权时执行 `--prepare --json`；健康环境直接复用并跳过 pip。新环境只安装锁定 Web 依赖和已声明测试工具，不改全局 Python、产品 `.venv`、模型依赖或常驻服务。准备失败保留私有日志和现场，未知锁、损坏目录不自动覆盖；依赖或 Python 变化产生新指纹。该机制只统一本地测试环境，不替代 CI 干净安装验收。

本入口只管理 RWB 的受管 Git 交付，不改变产品运行时。写入操作要求 `--project` 与脚本所在 RWB checkout 共用同一个 Git common directory，不接受其他仓库或 CLI 身份绕过参数。macOS 固定使用系统 `/usr/bin/git`，控制器子进程使用任务私有 PATH 转接；不修改全局框架、系统 PATH 或其他项目。转接禁止对象维护，fetch 不带 `--prune`。`check` 只读，不写日志或修复引用；其余操作在 `logs/git-safety.jsonl` 记录结果、Git 版本、SHA、耗时及备份引用，不记录凭据、环境变量或完整命令输出。

交付控制器与资源内核固定在 `scripts/vendor/leon-engineering/`，来源为 0.19.4／`3913ddb9ac612760fb95bf8d8f7102f948c32d0f`。
`project_delivery_runtime.mjs` 在加载前核对项目清单、全部依赖文件的 SHA-256 与路径身份；缺失、篡改或别名返回 `DELIVERY_RUNTIME_UNVERIFIED`。
该入口使用项目固定版本，可脱离用户目录的 runtime 和源码运行。既有 Git common directory 回执、任务 ID、资源账本和清理欠账继续接续；
`.agents/runtime/leon-engineering/` 的既有验证规划模块按原版本维护。更新交付固定版本须核验新来源、同步清单并复跑交付与资源回归。
可用 `node scripts/project_delivery_runtime.mjs` 只读核验固定版本，详细来源见[固定运行时说明](../scripts/vendor/leon-engineering/README.md)。

在已有 RWB checkout 中使用以下流程；`--project` 指向任务交付账本所属的主 checkout，不随意切换到其他仓库：

Git安全单测的临时仓库命令显式传入 `gc.auto=0` 与 `maintenance.auto=false`，避免测试提交
与分离的自动维护竞争原生锁；参数仅作用于该次夹具命令，不改变全局配置或生产拒绝锁的行为。

```bash
node scripts/git_safety.mjs check --project /absolute/RWB
node scripts/git_safety.mjs configure --project /absolute/RWB
node scripts/git_safety.mjs delivery --project /absolute/RWB --task-id TASK --start --slug SLUG
```

`configure` 先保存仓库本地 `gc.auto` 和 `maintenance.auto` 的原值（含原先不存在），再设置为 `0` 和 `false`；配置只留在本机 Git common directory，不进入代码包。回滚仅恢复这两个配置项，并确认它们没有被其他任务改动，禁止整体覆盖旧 `.git/config`。自动维护暂停期间对象库可能增长；活动Git对象库不执行GC；备份独立存储的迁移和事件轮转按下述专项入口执行，不能删改活动仓库对象。

提交后用完整 changed set 规划候选。本机发布前执行 Router 的 `local` 预检，PR 在受管入口上保持精确 SHA 的独立审阅、受保护 `check`、已选 CI 和最新基线。Project Constraints 负责可移植的架构合同，纯 CI 拓扑走额度、路由和变更集预检。依赖、安装和 Runtime 的变化仍按各自命中项执行本机验证及 macOS 干净安装；由 CI 出证的门通过远端实际 run 记录。

| 交付动作 | 证据 |
| --- | --- |
| 本机预检 | Router 的 `local` 门及本宿主的适用运行时检查 |
| PR 合并 | 独立 CODE REVIEW 绑定最终候选，Project Constraints 与 Router 选中的 CI，满足分支保护 |
| Native 常驻部署 | 受管交付回执、独立 PR 评审、合入树的 Project Constraints、合入 SHA 的 `master` push 四路全量 Research Web Checks、同树 macOS Bootstrap，以及操作员的目标身份、健康和回滚证据 |
| Docker、Windows、Linux 发布 | 各平台实际选中的 CI、对应宿主真机证据和交接；通过相应正式入口操作 |

部署须独立授权。PR 合并回执记录 `mergeReady`，各平台发布证据记录 `releaseReady` 和实际交接状态。按以下入口交付：

```bash
node scripts/git_safety.mjs delivery --project /absolute/RWB --task-id TASK --prepare
node scripts/git_safety.mjs delivery --project /absolute/RWB --task-id TASK --publish \
  --verification-command 'ACTUALLY_EXECUTED_COMMANDS' \
  --verification-status passed --verification-duration-seconds INTEGER_SECONDS
node scripts/git_safety.mjs delivery --project /absolute/RWB --task-id TASK --status \
  --reviewed-commit EXACT_REVIEWED_PR_HEAD_SHA
node scripts/git_safety.mjs delivery --project /absolute/RWB --task-id TASK --cleanup
```

`--status` 可能在评审／CI 满足后执行普通合并。采用上线后退役规则的任务随后记录待退役，
旧入口可能直接进入完整备份与收尾。两者都不能当成纯观察；旧入口尚未取得备份准入时可用
`--status --defer-cleanup`：原评审、CI、合并与状态记录要求保持，只延期最后的自动收尾，
返回 `safetyCleanupDeferred: true`，不把回执或资源标为 `cleaned`。该参数仅可与
`delivery --status` 同用；后续显式 `--cleanup` 仍须全部原安全前提，不能用延期替代验收。
仅读CI使用GitHub只读API；其他common directory必须通过正式Git交付采用已审入口，不复制脚本。

### 中断备份锁与历史工作树身份

Mac mini 新建Git安全恢复点使用正式CLI的`--backup-root /Volumes/WorkDisk/Data/RWB/git-safety`，
放在`delivery`、`backup`或备份维护命令之后；同一任务后续操作沿用同一根，历史内盘恢复点
继续按原路径读取。CLI在写入WorkDisk前核对APFS、挂载点及UUID
`2BC466D2-FD62-4395-86AC-45CFF653BC51`；缺盘/身份不符即拒绝，不回落内盘。
其他平台省略参数时沿用旧目录。源码、resident、凭据和账本仍保留原位置。
跨文件系统不尝试APFS克隆，直接走原容量准入、完整hash与独立恢复校验；最终仍由原v2
内容寻址存储去重。不得用改HOME或绕过CLI的包装器选择备份位置。

真实进程仍在、退出证据不明或锁已被替换时保留锁。历史无 PID 的空备份锁仅接受任务原
Git common directory 下记录中断的私有证据。由创建该锁的仓库操作，绑定当时的退出进程组、
不完整备份、时间及锁身份。年龄和空目录不是释放凭据。以下命令先预览并返回摘要：

```bash
node scripts/git_safety.mjs backup-lock-recover --project /absolute/locking-RWB \
  --interruption-evidence /absolute/locking-common/amend-interruption.json \
  --recovery-backup /absolute/previous-verified-v2-point
```

核对摘要及可用容量，再追加 `--apply --preview-sha256 <摘要>`。执行会先独立恢复原仓库的
已封印 v2 点，然后保留式移动原锁到私有恢复目录。不完整备份及此前的恢复点原样保留。
发送信号、强删锁以及手改备份或进程记录都不属于这个流程。未完成的恢复意图需保留供复核。

对于已合并且历史收尾仍为 pending 的存量任务，可从目标 Git common directory 中已经
验证的新版本入口复核工作树。先确认同一逻辑路径、inode、Git 登记、主线合并和所有文件
身份吻合；旧登记的依赖或证据目录若重现则拒绝。

```bash
node scripts/git_safety.mjs worktree-revalidate --project /absolute/owning-RWB \
  --task-id TASK --recovery-backup /absolute/verified-v2-point
```

持锁实际恢复备份并复查摘要后，`--apply --preview-sha256 <摘要>` 仅重新登记两端核实的设备号。
原资源账本和原始交付、收尾、资源回执置于私有 `identity-recovery-epochs/`。这个命令不进行
Git 交付、文件退休、缓存回收或服务操作。仍须独立确认内盘余量，然后走普通
`delivery --cleanup` 完成本任务源码工作树和分支退出，`cleanupScope=source` 不代表业务资源或部署验收；不要用 `--status` 当现场预览。

发布必须走 PR；检查、评审和分支保护通过后才合并。`--reviewed-commit` 是操作者对独立评审候选的明确声明，必须绑定当前 PR head，不能用旧 SHA 或仅看测试通过代替评审。入口在 common directory 的私有任务记录中持久保存该声明；已被外部合并的 PR 也不能在缺少 matching 声明时认证完成，清理前必须再次核对。仓库未开启 GitHub Auto-merge 时，由入口在后续 `status` 检查中执行普通 Merge；不启用仓库设置、不使用管理员绕过。private／billable 仓库没有当前额度证明时停止远端操作，不能从历史 public 状态推导权限。

本任务因 `master` 前进进入 `remote_moved` 时，先在原集成工作树合入
最新 `origin/master`、解决冲突并提交，再运行原 `--prepare`。入口仅认证已提交候选：
当前候选必须包含旧候选、新基线和已登记feature；仓库、工作树/分支、原PR、GitHub实时
master及PR head须匹配，并在写入前再次核对。脏目录、未提交合并、改动中的回执、未知PR
head或既有锁均拒绝。支持旧prepared尚未发布时主线再次前进；只接受明确登记的已发布tip，
不接受任意祖先。成功发布后会把该tip推进到实际发布候选，禁止沿用更老的tip。
首次发布前恢复要求 `mode`、`pullRequest`、`remoteCommit` 三项明确为 null；不查询不存在的 PR。原回执仍为 `prepared`、但主线已前进时也可直接走原 `--prepare`，无须为了标记 `remote_moved` 调用发布；若 `mergeSourceCommit` 存在，刷新前必须等于旧 `featureCommit`，刷新后随最新 feature 一起推进。主线未变时仍拒绝重复刷新。已发布任务继续验证原 PR 身份，不接受部分发布字段或未知远端 tip。
已发布 PR 处于 `awaiting_ci` 或 `ci_failed`、而真实主线已经前进时，也可在原工作树提交合并后直接 `--prepare`；不要求先发起一次 CI 修补来获得 `remote_moved` 标记。已刷新至 `prepared` 但新候选尚未发布时，主线再次前进也走同一入口；此时 PR head 必须仍等于明确登记的 `baseRefreshPublishedHead`，不能改指上一轮未发布候选。该入口仍必须证明新主线、旧候选、原 PR 和工作树身份，保留全部修补计数；主线未变仍拒绝，不能用刷新基线重试同候选或重置配额。
恢复将旧完整回执以0600存于Git common dir的 `leon-engineering/git-safety/base-refresh/TASK/`，
保留原PR、原工作树、所有引用和修补计数；不调用共享控制器的删除/重建分支，也不执行push。
新回执回到prepared并清空verification/CI，旧评审因候选SHA不同而失效；须重新完成本地验证、
对应候选的CI与独立评审，再用正常 `--publish` 更新同一PR。`--replace-prepared` 及已完成交付的
重建仍拒绝。全局运行时、系统PATH、分支保护和资源/Git恢复备份硬门保持。

首次发布前，若原回执仍为 `prepared`、主线未变，但 feature 的生成索引等内容需要修复，
在原 feature 分支正常提交，再在原 integration 工作树执行普通 `git merge --no-ff`，
使新候选保留原集成第一父链、第二父提交是最新 feature。一次未收养的合并因门失败保留时，
继续在同一 feature 正常提交，再在同一 integration 正常 merge；不回退中间合并或修改旧回执。
完成本地提交后显式收养：

```bash
/usr/local/bin/node scripts/git_safety.mjs delivery --project /absolute/RWB --task-id TASK --prepare --amend-prepared
```

共享交付控制器的 prepared 回执若带 `mergeSourceCommit`，项目安全入口只接受它与旧 `featureCommit` 精确相等；正式收养后同步推进到新 feature 提交。缺字段的旧回执沿原合同继续可读，错绑字段和其它未知字段仍拒绝；不得手改 ledger 或绕开恢复备份与远端不可见性证明。

此入口不执行 merge、reset、rebase、删除或重建工作树，也不 push。它要求原资源账本记录的
两个工作树 inode、分支、common directory、原提交祖先链、干净状态和明确无进程占用；
`mode`／`pullRequest`／`remoteCommit` 必须明确为 null，无发布／合并痕迹、CI runs 或退休记录。
GitHub 的 master 必须仍是原基线，任务两分支和 PR 必须缺席，原／新候选均没有 Actions 执行；
GitHub 可见的提交还须无 check-run/status。已确认仓库权限后，提交端点明确 HTTP 404 可证明该
SHA 当前在 GitHub 不可见。同一 `/commits/<原base>` endpoint 还须 HTTP200 且 SHA 精确匹配；
在此已知可读前提下，HTTP422／gh rc1 只有精确三字段错误才表示缺失：message 必须为
`No commit found for SHA: <本次请求的完整SHA>`、status 为字符串422、documentation_url
为官方 get-a-commit 地址。泛422、错SHA、403、超时和不明确响应均拒绝。观察期间持仓库、integration
和任务锁，网络等待后再次核对回执／账本字节与 inode、全部原 refs、目录和进程，最后 CAS 收养。
schema1 使用精确允许字段及嵌套契约，未知 CI 侧字段或 rollback／verification 等嵌套字段直接拒绝。
仓库锁及备份锁的校验闭包来自当次真实取得的锁身份，最终 rename 前再次调用；不能用重新读取
当前锁或序列化字段代替原身份。备份锁回调可接收此可选闭包，原无参回调保持原调用行为。
本入口的 Git 检查禁用 replacement 与隐式 lazy fetch，merge 父提交直接读取原始 commit 对象；
grafts、shallow 边界及自定义 graft／shallow 环境存在时拒绝，不删除任何 refs 或元数据。
无关 replacement 引用可保留，但不参与资格图。网络等待后再次检查 graft／shallow 状态。

V2 备份在备份锁内完成源仓 `fsck --full --no-reflogs` 和快照采集，复用查询和新建打包使用同一份快照。
独立恢复、交付入口检查和复用时的完整性检查仍执行。并发检查点导致扫描失败时仍须在原上限内取得一次完整成功扫描。

`--amend-prepared` 在备份清单和后续本地观察中逐次核对全部已见引用。仅当新增项全是
`refs/t3/orchestration-v2/checkpoints/<会话>/ordinal/<数字>` 下直接指向提交的引用时，
允许在原锁内重新核对候选，每轮最多 64 项，每次调用最多 3 轮，记录 `AMEND_CHECKPOINT_RETRY`。
复查沿用已验证的备份，采集后新增的检查点不计入该恢复点。已有引用移动、删除、普通分支新增、
检查点改成符号引用或超限均中止。原有远端核验、工作树、锁、回执和最终 CAS 校验继续执行。

收养前对本任务两工作树进行 v2 备份及真实独立恢复，旧 feature／候选作为 preservation
anchors 保存在封印备份中，不移动原 refs。旧完整回执与 proof 以0600追加到 common directory 的
`leon-engineering/git-safety/prepared-amend/TASK/EPOCH/`，每次保留历史、修补计数及原工作树。
开始至少3GiB、收养前至少2GiB可用空间；备份或任一前置失败保留原回执和全部工作资源。
收养后 verification／CI／回执 review 清空，旧独评文件保留但因候选 SHA 不同不能认证新候选；
必须重新执行完整验证及独评。收养后的同候选重试重新检查远端、历史和实际恢复，不重复添加
epoch；下一次真实 descendant 修订可追加新 epoch。
每次修订及重放都逐 epoch 检查原回执哈希、私有 proof 精确字节、前缀链及 sealed manifest，
在持备份锁时实际恢复所有既有 epoch；旧证据损坏或缺失时不得追加新历史。
当同一未发布任务已正式 base-refresh，再修补生成索引时，旧 amendment 按自身冻结 base epoch
验证；不得要求旧末端等于已刷新后的候选，也不得删除旧历史。仅有 base/candidate 断点时，
从同 task 私有 `base-refresh/` 查找唯一匹配旧末端及 history prefix 的正式快照，严格证明
刷新允许字段投影（base/integration/feature/mergeSource、verification=null、CI=pending、
status=prepared、updatedAt），其他任务身份、发布null、修补计数、rollback/cleanup和历史保持。
逐条验证原始Git祖先及候选包含feature，快照集合／私有权限／字节／inode纳入同次CAS。
缺席、多匹配、篡改或身份漂移拒绝；本能力不扩展至已发布修复，原epoch实际恢复和新备份门不变。

本次新建的 snapshot／proof／临时回执也须在最后网络观察后核对原 inode 和预期字节；
proof 固定对应本轮实际恢复的 manifest／seal、旧提交锚点、两工作树 tip 和原 master。
新文件缺失、损坏或同字节替换，以及备份重封印或错配，都在原回执 rename 前拒绝。
新 proof version2 显式记录按时间排序的 mergeChain。从旧候选到新 tip 的每一步必须是原始
二父合并，第一父沿原 integration 回到旧候选，第二父沿本任务 feature 严格递进，最终为最新
feature；旧 base、原工作树身份和全部原门保持。最多32步，单提交原始字节最多64KiB、累计
最多256KiB，拒绝重复、环声明、单父间隔、外源／重复 feature 及链漂移。每步候选与 feature
都入独立 preservation anchors 并实际恢复；未收养中间节点必须在GitHub不可见、无CI。
最终网络观察后再次验证整链、refs及证据。旧 v1 保留原单步和原命令读取上界，不借v1收养多步。
`--replace-prepared` 继续拒绝；已发布刷新、完成交付和生产恢复边界保持原门。
已有私有 Git shim 绑定 `/usr/local/bin/node` 的正式入口须
继续使用该解释器，不为运行测试而替换 shim 或修改全局 PATH。

`backup` 也可独立创建当前 checkout 的恢复证据；清理时捕获本任务受管 worktree 和调用 checkout，其他任务的工作区文件不被读取或导出，历史失效注册不被删除。备份位于 `~/.codex/backups/rwb-git-safety/`，目录 `0700`、普通文件 `0600`，v2使用独立共享Git pack和按SHA-256寻址的文件内容，恢复点以seal绑定全部元数据，相同现场复用既有点；v1读取继续兼容。仍保存分开的暂存／未暂存二进制补丁、tracked 普通文件的原始工作副本字节、未被忽略的未跟踪文件、快照引用及其对象闭包。在自己的临时仓库中实际恢复并校验对象链、文件哈希和普通文件权限：Git 只记录 executable 位，还可能按属性转换换行，不能用 checkout 的默认字节或 `0644` 替代原本的 LF／CRLF 工作副本及 `0600` 等权限。恢复字节和权限只作用于临时恢复仓库中的已验证普通文件，不跟随符号链接或修改源文件。恢复前保存未认证的 draft metadata；失败备份保留诊断状态，不产生成功认证。发现备份期间目标变化、缺失对象、明确敏感文件或失败时停止，不能静默省略后继续清理。不读取凭据库或忽略的运行时秘密文件；合法报告名出现 token 不视为凭据文件。

清理前必须确认所有拟处理的分支均已归并、worktree 共用同一 Git 目录且匹配任务账本、工作区干净、没有进程占用，并完成可恢复备份。ignored 文件不会因为 Git status 干净就变成可删除数据：只要拟删除工作区仍有 ignored 路径，入口就拒绝清理，且不读取或导出它们。操作者可将明确由本任务产生的验证日志保留到私有证据目录，其他缓存、数据和秘密必须保留并单独处理。清理后检查对象完整性和其他任务资源保留情况。遇到 Git 锁或仓库级入口锁时停止，不自动删除遗留锁。只允许移除本任务已归并资源，不接受任意 shell 命令，也不提供 GC／prune 接口。

### 去重备份迁移与自动轮转（2026-10-19）

2026-10-31起，新登记且完成交付的普通恢复点无需等待7天，不属于最新2个有效点且通过全部保护检查后按事件轮转。未登记存量先核对并逐类批准，默认不删除。共享存储位于备份根的`.v2-store/`，Git pack和文件内容只存一份；它没有指向活动仓库的alternates、符号链接或硬链接。恢复在自己的临时仓库中实际验证Git对象、refs、索引、补丁、原始工作副本字节及权限。v2的seal校验覆盖恢复和保留判断使用的完整元数据。新增pack仅导入共享存储尚缺的对象，不重复保留bundle和全量pack。

```sh
node scripts/git_safety.mjs backup-audit --project /absolute/RWB
node scripts/git_safety.mjs backup-migrate --project /absolute/RWB
node scripts/git_safety.mjs backup-migrate --project /absolute/RWB --apply
node scripts/git_safety.mjs backup-prune --project /absolute/RWB
node scripts/git_safety.mjs backup-prune --project /absolute/RWB --apply
```

默认预览不写文件；apply持备份根`.backup.lock`，不删除已有锁。迁移保留原UUID路径和原始创建时间，先核对v1文件哈希、合并保全objects.pack与bundle内的全部对象（含捕获期间额外出现的引用）、导入共享载荷并完整恢复，再原子切换认证元数据，最后复查并删除重复载荷。中断后重用已持久化pending元数据，重新恢复验证；失败保留原件。未认证、故障、隔离或其他仓库的恢复点不能冒充普通过期点。最早未记录索引摘要的v1仍按其原合同可读，但缺少升级认证所需证据，保留原件并报告legacy_index_unrecorded，不伪造索引摘要。修复隔离目录不进入扫描或迁移。

轮转前重新恢复有效保留点，核对所有refs、已登记HEAD和保护锚点；独有未归并对象继续保留。只有不再被任何保留恢复点引用的共享pack或文件才可删除，含仍被引用对象的整个pack保留。未知恢复点会阻止共享载荷回收。全程不运行活动仓库的gc/repack/prune，不停止业务服务，不复制凭据。应用日志仍位于`logs/git-safety.jsonl`，只记录对象身份、阶段和稳定错误码。

交付入口继续强制本任务资源与worktree收尾。交付、明确退休和任务恢复事件重查未cleaned任务，复用正式入口；随后仅对已登记且获准退休的备份预览并轮转，不建立定时维护。已cleaned任务不重复生成安全备份，没有状态变化保持静默。备份保留条款不授权清理其他聊天持有的worktree；权限或占用受阻须记录对象和原因。

锁仅串行化采用本入口的操作；Codex 内部和人工直接执行的 Git 命令仍可能并发。Ubuntu 临时仓库测试属于通用算法证据，不代表 Linux／Windows 宿主启用已验证。现有隔离备份永久保留至另行授权；原始对象删除者仍未确定。

备份的全仓引用与其他 worktree 注册是捕获时的快照，不表示其他任务被冻结。导出并在临时仓库校验所捕获 SHA 的完整对象闭包后，其他聊天可继续新增或更新 Codex tree 引用；本任务目标 worktree 的 HEAD、分支、索引、补丁和文件仍必须在备份前后完全一致。清理保留性检查记录其他任务的合法提交快进；Codex 快照指针更新仅在旧对象已保存于认证备份、新对象仍完整时记录，不回退当前指针、不执行过期清理。其他非任务引用消失或非快进变化仍停止验收。

## 任务路由（Routing rules）

### 自动资源收尾

#### 上线验收后的旧工作树退出

普通源码交付在合并和评审完成后，已合并、可重建且无用途的本任务工作树可直接沿 `delivery --cleanup` 退出，不等部署、不制作完整恢复备份。原归属、合并、clean、ignored 数据和占用检查保持；成功回执以 `cleanupScope: source` 区分源码退出与业务资源。显式 `--status --defer-cleanup` 仍可推迟自动清理。

以下 Native 上线验收入口仅用于实际由 resident 持有的源码，不是普通任务工作树退出的前置。macOS Native resident 在现有上线验收持久化、真实 Web 进程返回相同 revision、
且没有未完成部署事务后，从已验证提交的生产 checkout 调用退役入口，目标仅为 resident 明确绑定的源代码 Git 仓库。每次最多完成一个
任务；重试沿既有 resident 检查。清理结果单独记录，既有安装或健康结果不因清理欠账而回退。

只读预览：

```bash
node scripts/git_safety.mjs worktree-retirement --project /absolute/control-checkout \
  --resident-root /absolute/product-home/resident
```

可用 `--task-id` 查单项。验收调用追加 `--apply` 并共享持有 Native 准入锁，每项复核真实上线 SHA、上线回执、
已合并 PR、工作树注册和 inode、进程、任务和 Docker bind。先用独立临时 Git 检出实证恢复，
工作树与其匹配后写入退役回执，再用非强制 `git worktree remove`。保留必要验收及回滚
材料、task/PR 记录、Git 提交和小份恢复证明，无需长期存整棵副本。正式回执位于 Git common
的 `leon-engineering/resource-closeout/<task-id>/deployed-worktree-retirement.json`。

含未提交改动、未跟踪文件、还没有处理的 ignored 文件、iCloud 文件或证据不完整的树继续
留待核对。任务原有日志留存流程负责将必要原件归档，未分类的内容继续阻止退役。
手动受管完整备份/修复与已登记 Git 备份轮转沿既有流程。Docker 尚需同样可验证的上线接受
入口；GitHub CI、单独的 HTTP 200 或源码合并都不能触发退役。

项目规则固定`.agents/resource-closeout.json`的两个受管构建器合计20 GiB。Git入口在start/prepare/publish登记任务目录身份；publish修补只允许把已完整包含在候选中的干净feature tip更新到受管记录，保留CI计数和基线，不接受未提交或其他分支身份。资源登记/回执保存在Git common directory的`leon-engineering/resource-closeout/<task-id>/`，不放在将删除的worktree中。

普通 `delivery --cleanup` 只退出本任务已合并且未被使用的源码工作树和分支，不触发完整备份、恢复重演、Docker/卷清理或日志逐文件归档。未知 ignored 数据、进程占用和未归并提交仍拒绝；先处理具体对象，再沿原任务继续。需要备份、业务迁移或资源归档时使用各自既有入口与当前授权，不把它们机械串在小修收尾前。普通错误保存短记录，可重建且已无用途的本任务临时产物正常清理。

本机pytest优先用 `scripts/test_artifact_retention.py run`，同任务每次只运行一批：固定当前HEAD、批次和最多20个用例，执行前及期间核对512MiB根/64MiB输出/3GiB宿主空间，自身运行pytest并记录真实退出码。成功仍按同批JUnit、stdout/stderr及身份检查回收；普通失败或容量终止保留简短根外结果与必要日志，确认自己的执行结束、根身份匹配且无占用后默认清理可再生根，owner标记已回收且outcome为failed，命令仍返回非零。缺JUnit不伪造通过，不默认保留完整失败根或制作逐文件hash／恢复副本；确需复现时显式加 `--keep-failed REASON` 写明用途。错误修正后沿同一任务正常继续，无须为每次清理或继续另行确认；身份不明、在途或占用的根、业务原件及其他任务继续保护，历史失败和累计计数不改写。默认exact模式要求干净checkout与候选SHA一致，WIP显式用`--mode wip`且不签发最终验收；低级create/admit/retire供已审调用或中断恢复。临时Docker资源仍用`RWB_DELIVERY_TASK_ID`或`ResourceSession(delivery_task=...)`关联交付。缓存维护与`rwb-docker`共用操作锁，验证Buildx节点、context、容器/卷和本机内存门，仅对已停止构建器临时使用2GiB限额，完成后恢复原容器限额和停止状态。BuildKit自行保护in-use记录并LRU回收；总量仍超20GiB或恢复失败，回执为blocked。完整类别、示例与保留边界见[存储留存规则](research-web-storage-retention.md)。

每次验收在回执列出reclaimed/retained/blocked、缓存前后总量和宿主df实测；逻辑镜像容量或du累计不能冒充宿主实际释放。普通源码回执的 `cleaned` 与 `cleanupScope=source` 仅代表任务源码退出；业务资源和部署状态分别报告。重复status对已cleaned交付复核，不重新删除。普通Git恢复点按用户2026-10-31方案，在已登记且交付成功后轮转保留最新2个有效点，不再等待7天；未登记存量先核对逐类批准；未提交、未归并、活动、未知归属和独有保护锚点不自动淘汰，修复隔离备份仍单独保护。

先按下列优先级路由，而不是只凭任务大小选择。后台/远程是执行通道，worktree 是本地仓库修改隔离；二者可以组合，长时本身不要求 worktree。选择最小但足够的方式，不因任务看似复杂而跳过验证。

### 路由优先级与决策顺序

1. **先应用桌面端例外。** 只要改动影响桌面端，就必须先满足“桌面端例外”中的原生平台验证和发版前烟测要求；执行方式仍按后续规则选择。
2. **再判断是否必须使用独立 worktree。** 任何并发改动、已有无关工作区改动、涉及公开接口、数据库、安装流程，或无法局部回滚的高风险变更，必须使用独立 worktree。高风险指影响公开契约、数据迁移、桌面安装/更新、跨平台行为，或无法快速还原的变更；此隔离要求可与后台/远程执行通道同时适用。
3. **再判断是否适合后台/远程。** 验收稳定且确定、但执行耗时的工作，使用后台/远程；例如只读仓库研究、CI 日志分析、审查或有界实现。后台/远程任务若编辑仓库且有并发或风险，必须在独立 worktree 或等效隔离的远端 workspace 中执行。
4. **最后才使用本地快环。** 仅当变更单一、局部、可快速验证且无冲突时，才使用本地快环。

多文件本身不是自动进入独立 worktree 的条件；只有存在冲突、风险、并行需求或需要干净比较时，才需要隔离 worktree。

| 路由 | 适用条件 | 交付证据 | 不适用场景 |
|---|---|---|---|
| 本地快环 | 变更窄、需立即判断、不与活跃修改冲突 | 目标命令或浏览器结果 + 简洁 diff | 长任务、并发公共区域、或需要探索替代方案 |
| 独立 worktree | 并发、已有无关工作区改动、高风险或需干净比较分支 | 路径、分支、针对验证、明确集成计划 | 只读或一行确认；仅因多文件而隔离 |
| 后台/远程 | 验收稳定且确定但耗时，如只读仓库探索、CI 日志分析、审查或有界实现；若编辑且有并发/风险则与独立 worktree 或等效远端隔离组合 | 任务范围、diff/报告、命令、未验证约束 | 交互秘密、破坏操作、发版决定、持续设计判断 |

选择后仍应先阅读相关规则、目标文件及其直接依赖；任务范围、所有权或验收不明确时，先同步并拆分，而不是扩大执行范围。

## 平台职责与任务完成范围

| 宿主真机 | 允许的工作 | 本任务验收责任 |
| --- | --- | --- |
| 24GB Mac mini / macOS | Docker 主开发、构建、测试、常驻服务；MacBook Pro 远程操作 | macOS / Docker Desktop 本地验收 + 适用的 GitHub macOS CI |
| Windows | 已有功能的 Windows 适配；不承担功能开发 | Windows 本地验收 + 适用的 GitHub Windows CI |
| Linux | 已有功能的 Linux 适配；不承担功能开发 | Linux 本地验收 + 适用的 GitHub Linux CI |

开始任务时记录宿主平台、功能开发/平台适配类型、代码提交、验收范围。Windows/Linux 适配只能修复本平台的路径、权限、依赖发现、启动和构建等兼容问题；发现平台无关的功能缺陷时，提供复现并交回 Mac 开发任务。

当前宿主不执行、不修复、不等待其他平台的适配或验收来完成本任务。GitHub runner 的操作系统决定 CI 归属，不能把 Ubuntu 的通用测试算作 macOS 验收。Docker CI 不从 Mac PR/push 自动触发。Linux 真机完成本机验收后，以 checkout 的 exact SHA 发起 `research-web-docker.yml` 的 `workflow_dispatch`，传入 `expected_sha`；该工作流先校验 checkout/dispatch SHA，再执行原有双架构构建、健康、重启、持久化与清理。其他 workflow 的自动触发仍按配置运行；其他平台 CI 结果由对应真机任务负责。

### 总体验收与本平台任务分开记录

`plan_verification.mjs` 保留原 changed-files 模式；显式 `--base` 与 `--task-context` 启用 Git 绑定 plan v4，`validate_verification_receipt.mjs` 对应验证 receipt v3。完整影响与所有总门禁仍保留，机械校验另推导本宿主任务与其他平台交接，不裁剪总计划。未提供 task 的历史 plan v3 / receipt v2 继续保持原语义，不能从旧回执推断新的本宿主验收 PASS。执行代理必须：

1. 保留完整 changed set、风险等级、总计划和所有平台门。
2. 执行当前宿主可运行的通用检查、本平台检查及适用的同平台 GitHub CI；若总计划没有本平台 CI，按已存在的本平台 workflow 核对适用检查，缺少入口时如实记录本平台 CI 待配置，不凭其他平台 run 替代。
3. task context 记录 `hostPlatform`、`taskKind`、`objective`、`acceptanceScope`、`candidateCommit`、`candidateBaseCommit` 与 `supplementalGateIds`。RWB 薄入口要求声明宿主与实际执行宿主相同，功能开发仅允许 macOS，Windows/Linux 只接受已有功能的平台适配。receipt v3 与报告记录 `hostAcceptance`（PASS/FAIL/BLOCKED/NOT_RUN）、完整 `platformHandoffs` 和 `aggregateAcceptance`（READY/NOT_READY）。同平台 CI 尚未取得时，本平台验收不能为 PASS；若路径规则未选中适用的本平台门，可在 task 中补选策略 catalog 已登记的 gate ID，不能传入任意命令。
4. 总回执里他平台未执行的门仍保留 NOT_RUN/BLOCKED 和未覆盖风险；总体验收或跨平台发布可能未就绪，但不得据此把已完成验收的本平台任务标为失败或继续在本机适配其他平台。
5. 当前宿主任务可在本平台验收 PASS 且交接完整后完成；`mergeReady`/`releaseReady` 继续表示总体验收，不得从本平台 PASS 推导跨平台发布就绪。发布授权和仓库分支保护仍须独立满足。

新模式按真实 runner/machine 平台归属证据：多平台 local gate 的一次 macOS 执行不复用为 Windows/Linux PASS；`generic` 不推断所有原生平台，`cross-platform` 未覆盖的目标仍保留 NOT_RUN 交接。CI PASS 必须绑定 workflow、run、候选、预期及实际 checkout；merge preview 还须由本地真实 Git commit 的父提交证明关联 base/head，未知对象失败关闭且 validator 不自行 fetch。候选、说明源码、图源/生成物与报告提交分别记录，避免报告或生成物自指提交。报告仍记录验收范围和证据来源；机械结构有效不代表任务已全部完成。

## 最小验收规划（Verification planning）

模块源码变更仍须在任务报告中给出有效的 `architecture-review` 结构决定。明确说明结构未变时，每个命中模块更新至少一份与本次改动直接相关的映射文档即可，不要求把该模块清单内无关文档一起修改；没有模块文档或有效结构说明仍会拒绝。结构变化继续执行原完整映射文档和受影响图源检查，其他 API、图形证据、CI 与平台验收要求保持。只含该检查器／对应测试和相关文档的变更，原 Checks 选择架构检查器的 Node 模块；该工作流及其直接范围测试可随修补进入白名单，混入产品源码或差异未知仍使用原完整范围，原 retention-only 分支保持。

资产观察 AF 连续指标迁移沿既有 Research Web Checks：`test_asset_workspace.py` 覆盖分区选源、完整日期对、60／61天硬门、valuation、旧观察和刷新恢复；JS 通配符覆盖六MA、BOLL样本标准差、EMA／KDJ／RSI黄金值、预热／缺失／平盘、周月先聚合、估算筹码、连续卡片和迟到响应。浏览器另验同输入原页对照、五图联动、缩放平移、多个宽度与明暗主题、取消和实例释放。固定本地 ECharts／Chart.js 的加载、wheel资源和Mac安装字节一致性须独立验证；真实CJPY冷启动首次查询及逐区刷新不能被夹具或HTTP成功替代。保持原CI job、平台归属和DSH质量门，未执行项保留NOT_RUN；常驻部署另行授权。

Claw正文搜索的快速HTTP/私有RPC边界使用`test_session_search.py`，与既有协议合同一起进入Research Web Checks；查询须走JSON POST，浏览器验收另检查模式/归属、错误重试与迟到响应。新增只读搜索不替代完整本地API回归、Native候选与exact-SHA Mac安装CI，也不扩大Windows/Linux dispatch授权。

双运行时 Web 改动仍使用下方同一 changed-file 规划器：Dockerfile/Compose、bootstrap、runtime contract、凭据后端与 Docker CI 命中各自策略规则；不因 Web Docker 部署自动引入 Tauri/sidecar/桌面门。`--runtime` 无参数默认 Native，真实 Docker 构建/健康与 Native 安装分别保留证据；没有镜像或平台回执时必须写 `not_run`/`blocked`，不能用模拟测试替代。模式切换需确认旧模式所有权并顺序停用，共享产品数据不能被两个模式同时写入。安装/依赖操作仍按原审批边界执行。

在决定具体测试和交付范围前，用项目内只读规划器为全部改动路径生成机器可读计划：

```bash
node scripts/plan_verification.mjs --project . \
  --changed-file <changed-file> \
  --changed-file <another-changed-file>
```

需要平台任务回执时，使用项目相对 JSON 作为 task context，固定当前候选 HEAD 与 Git 基线：

```bash
node scripts/plan_verification.mjs --project . --base <base-sha> \
  --task-context <task-context.json>
```

此模式自动发现完整 committed/staged/unstaged/untracked changed set；如另传 `--changed-file`，必须与实际完整集合相等。task JSON 不接收秘密；候选未提交的字节不能借已提交候选的 CI PASS 认证，提交后重新绑定。原 changed-files 模式仍支持显式路径与 signal。

**可选的本地 Node 合批入口**。在完成环境准备和构建、提交候选并确认工作树干净后，如果多个本地门运行 `node --test`，可以在仓库根目录执行以下命令。使用能输出逐文件 `test:summary` 的 Node 版本。基线、`--task-context` 与所有 `--signal` 参数必须和本轮规划一致。

```bash
node scripts/local_node_checks.mjs --base "$BASE"
```

入口自动读取完整 Git 计划，仅执行显式列出 `tests/javascript/*.test.mjs` 的标准 Node 测试，按完整路径去重。`pending` 的其他本地门、`ci` 和 `realMachine` 分别验收。没有可合批文件时输出 `not applicable`，不产生通过记录。只读规划器、CI 和交付控制器不会自行启动此命令。

保存该次标准输出与错误输出作为证据。仅在进程退出 0、前后 `binding` 与原计划相同且末条 `nodeTests` 为 `passed` 时，按 `gates` 逐项填写原 ID、级别、本次合批耗时和同一证据路径，记录共享耗时，仍须用原回执校验器验收。失败文件会列出所有关联门，其余门保持未验证。零用例、缺少逐文件汇总、跳过、取消或 TODO 都不能由合批入口认证，按原门规则单独复核。失败时保留记录并带 `--signal validation_failure` 重新规划。候选变化后不得复用旧结果。

验收回执固定后，用只读摘要入口同时呈现任务与交付身份：

```bash
node scripts/summarize_verification_delivery.mjs --project . \
  --plan <project-relative-plan.json> --receipt <project-relative-receipt.json> \
  --delivery <project-relative-delivery.json>
```

摘要要求 plan v4 / receipt v3，并调用正式 validator；旧回执或未绑定回执不能涂改为本宿主 PASS。delivery metadata 必须记录同一 `candidateCommit`、`branch` 和显式 `runtimeUpdated`，可记录 `pr`、`mergeCommit`、`sourceRevision`、`reportCommit` 与 `diagramIdentities`（ID、图源/HTML SHA-256）。未知字段拒绝，不能通过 metadata 改写验收结果或执行命令。CI checkout 身份直接来自受验证 receipt。摘要的 `deliveryMetadataVerified=false` 明确这些交付记录未由摘要独立查询 GitHub、运行实例或图形产物；本宿主 PASS 与总体验收 NOT_READY 可同时保留。命令只向 stdout 输出 JSON，不落盘、不发布；报告另由任务保存。

`.agents/verification-policy.json` 是唯一政策真源；规划器只输出计划，不运行测试、构建、CI、发布或策略中的命令。Git 绑定模式只读 Git 发现与身份，不修改 Git 或工作区。`.agents/project-constraints.json` 保持独立架构门，不拥有或复制路由表。

规划与回执算法来自 `.agents/runtime/leon-engineering/` 的受管最小运行时；
`manifest.json` 固定框架版本、source commit、协议版本和每个受管文件哈希。
`scripts/plan_verification.mjs` 与 `scripts/validate_verification_receipt.mjs`
只保留项目兼容 CLI 和导出接口。项目策略、业务映射和平台支持仍由本仓拥有，
不得从开发者 home 或浮动 `main` 导入。

> **2026-12-21 报告工作流测试登记**：报告外部 Agent 与文档预览合同 `tests/research_web/test_report_external_agents_and_preview.py` 已登记至 `scripts/select_ci_pytest_shard.py`，随既有 Research Web Checks Python 分片执行，保持四路合同作业、超时与取消策略不变。

## 现行 CI 门禁分层与分片调度（2026-12-01 更新）

- `Research Web Checks`（`.github/workflows/research-web-checks.yml`）在 PR 上由 `scripts/ci_scope.py` 输出 `mode`、`lanes`、`targeted_tests`、`unit_tests`、`run_js`、`run_editorial` 与 `fetch_fixtures`，自动分类为 `docs_only`（纯文档/报告/索引，含退役说明 `docs/desktop_packaging.md`）、`js_only`（纯前端 JS/编辑引擎 JS/前端测试；`app/research_web/ui/**/*.css` 变更走 `scoped` 运行 `test_static_delivery.py` 与 JS）、`scoped`（按改动精确映射到 `primary` 单个作业，最多 45 个 Web 模块 + 对应 unit/JS）或 `full`（共享核心/能力目录/DataHub/服务管理/CI 自身/安装链/高风险变更或无法读取差异，触发四路 LPT 加权分片全量回归）。`checks` 汇总作业在所有 PR 总是上报，并对 `docs_only` 以外的任何跳过或失败门严格 fail-closed；`master` `push` 与 `workflow_dispatch` 始终执行 `full`。（原桌面专属 `skip` 模式与 `desktop-{verify,release}.yml` 已于 2026-12-03 Phase 4 退役移除。）
- 完整与定界 Python 回归由 `scripts/select_ci_pytest_shard.py`（LPT 权重分片 + AST 类/函数拆分重模块，内含 277 个 Linux-safe `FULL_CI_SELECTORS`，并在 `EXCLUDED_CI_MODULES` 显式登记 macOS 原生、Docker live 与基线排除模块）与 `scripts/run_ci_pytest_partitions.py`（按 CPU 动态扩展多 worker，上限 16）执行，单 `contracts` 作业超时收紧至 25 分钟；各 workflow 对非 `master` 分支启用 `cancel-in-progress: ${{ github.ref != 'refs/heads/master' }}`。
- `Research Web Bootstrap`（`.github/workflows/research-web-bootstrap.yml`）在 PR 阶段收窄 `paths:` 到安装、CLI、共享运行时、DSH、Native 集成、内置投资大师打包资产（因构建轮校验 `skills/investor-perspectives` 32 份指令与参考材料）与自身工作流路径，并经 `steps.cache-policy.outputs`（`use_cache` / `dsh_commit`）为普通 PR 启用 pip/pnpm/DSH 键控缓存；`master` `push`（不设 `paths:` 过滤）、`workflow_dispatch` 默认以及修改 `setup-web.sh`/`scripts/setup_web.py`/`runtimes/research_web.json`/`requirements/web.lock`/`vendor/cjpy/**` 的 PR 保持 `use_cache=false` 无缓存干净安装。

所有聚焦 `tests/research_web/` 的 Python catalog 必须带 `--confcutdir=tests/research_web`，与 GitHub
Research Web Checks 使用同一测试边界。这样本机 `.env`、根 `tests/conftest.py` 的兼容平台数据库
fixture 和旧平台依赖不会污染 Research Web 验收；根 conftest 与非 Research Web 测试本身保持不变。

完整 Research Web Checks 将 `scripts/select_ci_pytest_shard.py` 中按 JUnit 权重均衡分配的 `FULL_CI_SELECTORS` 交给四个 Ubuntu 合同作业（并按 AST 节点拆分 `test_api.py` 与 `test_event_studies_scoring.py`）。每个作业由 `scripts/run_ci_pytest_partitions.py` 收集本组 node ID，并按有序集合轮询分给多个本地 worker（默认随 CPU 核数扩展，`MAX_WORKERS = 16`）。`scoped` 与 `js_only` 范围只使用 `primary` 作业。完整范围的 `primary` 在 Research Web Python 后运行 `FULL_UNIT_TESTS`、JavaScript 和固定编辑引擎校验。单 `contracts` 作业上限为 25 分钟。

worker 核对本组完整收集、自己的分配和 JUnit `rwb_nodeid`。父进程按 PID、UID、根 inode、worker index、完整 schema 与计划摘要验证本组执行并集。各 worker 的临时目录、pytest cache、JUnit、结果和日志独立保存。收集、执行、报告和中断错误使该作业失败，跳过保留在 JUnit。首个 hosted 分片曾因 `frozenset` 产生 23 个参数的跨进程顺序差异而失败，对应模块已显式排序并保留所有参数。

各作业独立暂存安全产物。成功的完整范围 `primary` 必须暂存通过的 `research-web` 和 `unit`，其余作业必须暂存通过的 `research-web`。产物总上限为 100 MiB，完整范围每作业 25 MiB。stager 用 owner、device、inode、大小和目录 FD 核对原件，拒绝软硬链接及替换。失败分类仅保留固定 `phase/errorClass/errorCode`，原始日志、错误正文和 JUnit 输出正文不进入产物。清洗后的 JUnit 只在 `time` 为 0 至 2,700 秒的毫秒级十进制值时保留该字段，可结合同一 testcase 的 `rwb_nodeid` 聚合模块耗时。同名 `checks` 门依赖范围解析和所选 matrix 作业成功，并核对非 PR 事件使用全量范围。失败、取消或跳过所需作业均不可通过。实际关键路径、runner 占用和产物状态用候选 GitHub 运行记录核对。

常驻上线在合并之后单独核对合入 SHA 的 Research Web Checks `master` push 四路全量成功，以及与合入树一致的 `macos-15` Bootstrap。已有 PR Bootstrap 可以复用，前提是可信 job 的实际 checkout 树一致。需要补做时，使用现有 Bootstrap 的 `master` 手动入口绑定 exact SHA，详见[常驻联合升级](research-web-gateway-upgrade.md#候选交付与-ci-证据)。这是上线资格，PR 合并仍执行 Router 所选的候选门、受管交付和独立评审。

每个worker另在startup、collection、首次执行阶段及其后最多每5秒原子更新私有同目录
`progress.json`。hook只更新内存中唯一assigned node的最坏outcome和单次teardown完成；持久快照是
事件驱动的last-persisted lower-bound；`elapsedSeconds`只标记该次落盘相对worker启动的时间。5秒是写入
频率上限，不是新鲜度保证；没有新hook事件或单次调用较长时，快照可任意更旧，绝不代表当前或最终
结果。schema只含固定phase/outcome、worker index、plan SHA、已分配相对nodeID和有限整数计数；不含
stdout、异常正文或私有绝对路径。普通诊断写／状态异常
只置固定disabled/error code，不改变原pytest pass/fail/skip或critical final；BaseException不由诊断层
吞掉。stager只有在final `result.json`缺失时才解析并严格校验owner、完整字段、plan、node白名单、
类型与边界；合法final存在时完全忽略progress。progress不满足final、JUnit或exact-union，也不能把
worker/scheduler状态提升为PASS。

### L0-L4 分层

| 等级 | 最小验收语义 | 典型证据 |
| --- | --- | --- |
| L0 | 静态合法性 | syntax、format/lint、JSON/config、文档治理、生成索引 |
| L1 | 修改模块局部单元 | 与变更组件直接映射的测试 |
| L2 | 上下游依赖闭包 | 架构约束、直接接口与依赖链测试 |
| L3 | 相关关键路径 smoke | 跨越本次边界的最短 API/runtime/user 路径 |
| L4 | 完整相关验收 | full relevant suite/build、交付与必需平台/CI 门 |

`requiredLevel` 是完整 changed set 的最高必要等级；`validationsByLevel` 是实际执行真源。等级是累积责任，但不会凭空加入不相关平台门。Web-only 的 L4 仍不能伪称已执行桌面 Windows 验收；只有规划器实际输出的外部门才进入回执。

### Component × Risk × Platform

每次迭代必须读取并保留：

- `changeSummary` 与 `changedFiles`：改了什么；
- `components`、`impact` 与 `reasons`：影响组件、耦合和边界；
- `platforms`：`generic`、`linux`、`macos`、`windows`、`cross-platform` 或 `real-machine-required`；
- `validationsByLevel`：最能证明影响的最小测试、文档和外部门；
- `escalations` 与 `uncoveredRisks`：为何扩大、仍未覆盖什么。

多个高耦合模块由策略自动提升到至少 L3。公开契约、schema/config、核心抽象/共享工具、数据模型/迁移、依赖、CI、安全、桌面、发布和未知边界保持 L4/fail-closed；parser、workflow 和 agent orchestration 等已知关键链至少 L3。具体路径与命令只在策略中维护，本文不复制。

### 执行、升级与回执

按 L0→`requiredLevel` 执行输出项，并为每个实际检查记录状态、耗时和证据路径。局部失败后用 `--signal validation_failure` 重新规划；非预期行为用 `--signal unexpected_behavior`。两种 signal 均逐级扩大范围并保留升级原因。

Planner schema v3 将验证投影为三个 lane：`local` 是执行者本地运行的 merge validation，`ci` 是 GitHub runner merge gate，`realMachine` 是真实设备 release gate。macOS 本地通过不能替代 macOS CI，Windows CI 也不能替代 Windows 实机。

最终 receipt schema v2 必须包含变更摘要、精确 changed set、组件/平台、计划/实际等级、影响判断、`executed`、`external`、`realMachine`、`mergeReady`、`releaseReady`、`uncoveredRisks` 与升级决定，然后运行：

```bash
node scripts/validate_verification_receipt.mjs --project . \
  --plan <plan-json> \
  --receipt <receipt-json>
```

总回执校验失败就不是总体验收完成。已选中的 merge gate 不得写成 `NOT_REQUIRED`；未运行时必须以 `NOT_RUN` 和对应未覆盖风险保留。旧 plan3/receipt2 的总结果为 `BLOCKED`；新 plan4/receipt3 按宿主判定 `result`/`hostAcceptance`，可同时为 `PASS` 与 `aggregateAcceptance=NOT_READY`、`mergeReady=false`。不能用本机检查冒充 CI/平台证据，也不能从宿主 PASS 推导跨平台发布。

规范状态只有：`PASS`、`FAIL`、`SKIPPED`、`NOT_REQUIRED`、`NOT_RUN`、`BLOCKED`、`MANUAL_REQUIRED`。选中的必需 gate 只有 `PASS` 是正向证明；`NOT_REQUIRED` 只能描述未选择的范围，不能用于已选 gate。Windows CI 为 `NOT_RUN` 时 `mergeReady=false`；Windows CI 为 `PASS` 而真实 Windows 安装为 `MANUAL_REQUIRED` 时，可以保持 merge-ready，但 `releaseReady=false`，两层证据不得合并为单一 “Windows PASS”。

计划必须覆盖完整 changed set，并按最高风险合并。未知路径不能降级；非法策略、符号链接或越界路径必须先失败，不能退回猜测计划。

普通 `app/research_web/` Web-only 改动只选择相关 Web、文档与轻量 CI 门，desktop、Windows、Tauri、sidecar 和 installer 门数量必须为 0。共享安装/runtime、Windows launcher、本机集成和路径/编码/进程边界会让 Router 选择 Windows Web CI gate；该 gate 仅由 Windows 真机对 exact SHA 手动 dispatch，Mac PR/push 不自动执行。（历史 `app/web/`、Tauri、`desktop/` 与 `scripts/desktop/` 资产及 `desktop-verify.yml`/`desktop-release.yml` 已于 2026-12-03 Phase 4 整体退役移除。）

Research Web 框架的 backend、renderer 与已登记测试按组件影响合并；单个 renderer 可停在局部闭包，backend+renderer 等高耦合跨模块集合自动扩大到依赖和 smoke 闭包。其他未登记测试继续 fail closed，不能用通用测试目录规则批量降级。

`app/research_web/datahub/` subtree 由全局 delegated namespace 机制交给 namespace owners：只有策略显式 allowlist 的公共 Provider 才能使用 L1-L3 专项闭包。多个 delegated prefixes 同时命中时只采用最长 prefix；owner 只能由该 namespace 内的正向 `match.files` 或 `match.prefixes` 建立，`segments`、`suffixes` 和 namespace 外的父 prefix 都不算 owner。命中 delegated namespace 后只有这些 owner rules 参与匹配；没有 owner 接住时必须回到 L4 fallback。Broker、contracts、security、snapshots、专业 Provider 和未来新增路径都不能被通用目录、segment 或 suffix 规则降级。

Asset Workbench UI 与 backend 使用彼此独立的专项规则。公共 Provider 与 UI 同时变化会形成两个 high-coupling impacts，自动提升到 L3，并执行覆盖 API、快照与呈现的资产观察 smoke；这不会扩大到桌面平台门。

## 桌面端历史退役边界（Retired 2026-12-03）

`src-tauri/`、`desktop/`、`scripts/desktop/`、`pnpm-lock.yaml` 与 `.github/workflows/desktop-{verify,release}.yml` 已于 2026-12-03 在 Phase 4 正式退场并移除；产品全面收敛为 **Web-only Research Web**（见 [`desktop_packaging.md`](desktop_packaging.md) 退役说明）。

跨平台（Windows/Linux）原生 Research Web 适配与验证仍由对应真机设备接手，Mac 任务不阻塞且不代行：

1. Windows 真机任务负责的 Research Web Windows CI（`research-web-windows-verify.yml`）覆盖安装器、共享 runtime、路径/编码/进程边界及安装级验证。
2. Mac mini 任务负责本机 macOS Native / Docker Desktop 验收与 `macos-15` 干净安装及通用 `Research Web Checks`。
3. macOS 本地运行或隔离 worktree 都不能证明 Windows 可用；未执行的平台验收保持 `NOT_RUN` 或 `MANUAL_REQUIRED`。

## 证据与交接（Evidence and handoff）

Docker 构建与验收任务的完成检查必须包含资源收尾：临时资源使用
`research_workbench_entrypoint.docker_resources.ResourceSession`；成功、失败及正常中断均验证无遗留。
正式资源保持持久身份与数据；遗留清理先预览、逐项核对证据并保护有效安装及上一接受镜像。
涉及数据卷时必须归档、校验并实际恢复验证。回执记录已删除、已缺席、失败及剩余对象，
同时记录前后实际 Docker 占用；共享层大小不相加，未知归属资源与构建缓存保留。

交接应让接手者无需猜测即可复核结果，至少包含：

- 任务范围和未触及的边界；
- 修改文件、简洁 diff 摘要，以及 worktree 时的路径和分支；
- 实际运行的验证命令和结果，或浏览器检查结果；
- 未运行的验证、环境限制和风险；
- 后续集成步骤、依赖的 CI 或人工验收责任人。

不得将未运行的检查写成已验证。后台或远程任务必须报告可审阅的 diff 或结论，并保留未验证约束；涉及秘密、破坏性操作、发版决定或需要持续设计判断时，必须回到可交互的人工决策流程。

## 示例（Examples）

原生报告修订回归复用现有 Research Web Checks 步骤；Linux 通用仓库 CI 运行 getcwd 拒绝与规范报告身份测试，macOS 本机另以原始内核沙箱实际写入并修订三格式报告。原生测试的条件跳过不表示其他平台产品已验证。

报告质量回归的全量 CSV 复算、交付缓存和异步 scope 测试复用 Research Web Checks 现有 Python 步骤，不新增 job 或 runner。新增纯测试模块的单次预算为 15 秒；Mac 干净安装与真实模型交付仍分别取证，普通单元测试不替代这些验收。

- 修正文档中的单个链接并立即确认渲染：使用本地快环，交付检查命令与简洁 diff。
- 为独立功能修改多份配置和测试：使用独立 worktree，交付 worktree 路径、分支、针对性测试和合并计划。
- 分析失败的 Windows CI 日志并提出有界修复：可用后台/远程执行，交付日志范围、分析报告、修复 diff、运行命令及未在真实 Windows 复测的限制。
- 涉及 `setup-web.cmd` / 共享 runtime / Windows launcher 或 Excel/Wind 集成：Mac 任务完成 macOS 验收后交接 Windows 真机任务；Windows 任务负责 Windows Web CI 与实机烟测，不阻塞 Mac 任务完成。
- 只修改 Research Web 页面、Web API 或 Runtime：按 Web 测试与项目约束交付（桌面打包与 `desktop-verify.yml` 已于 2026-12-03 退役）。

模型服务多连接先复现固定ref不能隔离账号，再离线覆盖legacy绑定、独立Key、未知提交、闲时门、日程锁内竞争及历史子研究；正式UI使用隔离示意数据验证，不读取生产Key或调用模型。完整Router、独立评审与同候选Mac Bootstrap后方可合并，常驻部署另行授权。


资产观察安装验收复用既有 macOS Bootstrap 启动步骤：逐个读取新增／组合的资产静态模块、样式及固定本地图表库，并和 checkout 字节比较；保留 `asset-static-smoke.json` 路径／哈希摘要，不触发供应商、模型或新作业。最终候选的实际CI回执与本地wheel检查分别留证，不能由本机已有依赖代替干净安装。


2026-10-22 插件与macOS离线Python MCP沿既有Checks步骤新增四个定点模块，保留原Mac本机真实SDK/Seatbelt与同候选Mac安装门。Ubuntu条件跳过不代替Mac原生证明；所有Host/SDK夹具显式内存凭据并对真实后端设置失败哨兵，禁止以只mock get隔离系统Keychain或文件后端。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

2026-10-23：资产行情数值采用A股红涨绿跌，开高低收各自对真实前收比较；涨跌额/幅按正负着色，零、无效及缺失基准保持中性。沿原主题红/绿变量，只给数值上色；历史十字线、日周月与局部报价刷新同步，计算和冻结数据不变。


2026-10-23：资产副图扩展复用原Checks步骤登记封闭偏好测试、JS通配符及原Mac Bootstrap静态资源核验；没有新增job、runner、依赖或平台dispatch。数学golden/前缀、交互与真实供应商取数分别取证，Wind交互参考不表示私有公式相同。

## 2026-10-23：PIT与口径专项验收

本轮只在隔离worktree实现新浪财报/资金流来源合同及BEA官方档案有限回放。沿完整changed-set Router、独立评审、本机macOS与原Project Constraints/Checks/同候选Mac安装；只向既有Checks步骤补两个模块，不新增job、runner、timeout、依赖或他平台dispatch。真实验证用已批准环境与socket-only临时PG，禁止5432、系统凭据、模型、现有服务及外盘操作。缺历史版本保持明确拒绝，不能把当前下载日期、测试或预告时间冒充真实公布版本。收尾受Docker检查阻断时保留工作树和证据，不重启现有服务解锁。


2026-10-23资产副图固定v7部署：封闭apply-assets-v7 / reviewed-asset-observation-v7，PREVIOUS=c4e953c4386c615cde89ad2d014d60c6e2959303，PAYLOAD=3a62ca1a3bff0927db681322a1ff028f08cf03cd（含PR204资产及PR203财务补齐的组合产品）。沿原version4事务、维护锁、BirthFence、64MiB严格业务索引/全账号保全及恢复；额外复用现有市场inflight空闲检查。旧v1–v6、market、模型身份和controller/evidence字节保持。锁文件7c631d4f、严格reader5c3077固定，无新依赖、HTTP、schema或权限；仍须新操作员同候选独评/完整Router/三CI/Mac安装及实际部署证明。

## 2026-10-23：BaoStock盈利能力来源

BaoStock季度盈利能力在新隔离worktree接入，原公开worker/取消排空、Host/DataHub和可选研究仓复用。先做source限定与单位/日期边界，再以有界匿名真实SDK、完整Host及socket-only临时PG验证，最终同候选原三CI/独评；不以SDK一行或单元测试代替仓库重启恢复，不触碰正式5432、凭据、模型或外盘。

## 2026-10-23：长期研究档案与机会预警

本轮按 macOS Web 功能开发和隔离 worktree 交付：档案事务、pin／删除竞态、跨会话逐次鉴权、Prompt-only 绑定、扫描／默认关闭的跟踪及 MCP 费用未知状态分别取证。跟踪只重查已有冻结材料，不授权新采集或模型；小创真实 Registry、当时报价与单独费用／凭据授权仍是外部前置。完整 changed set 沿原通用仓库门及同候选 macOS 干净安装，既有 CI job 追加测试与资源，不新增 runner；Windows／Linux 交对应设备，常驻切换另行授权。详见[档案](research-web-dossiers.md)、[扫描](research-web-dossier-scans.md)及[候选边界](research-web-seek-alpha.md)，离线通过不能提升报告或平台质量状态。

今日发现组合部署先验固定previous/payload及零后台执行门；独立操作员候选运行完整Router/独评/原三CI和同候选Mac安装后，再按锁、明确空闲和全账号保全事务切换。产品CI不能替代操作员CI；认证页面只读线索与详情，不prepare/execute、不enable跟踪，不调用模型。

档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。

## WGC 月度吨数与研究时点（2026-10-23）

现有 ext_wgc/etf-holdings 与 etf-flows 只开放固定 Monthly/tonnes 四地区投影，分别保存持仓存量和吨数流量；不推导二者差分，不混入价格、美元或其他频率。完整切片与原件、字段、地区身份、月份连续性和单位绑定后才入既有可选研究仓；截断、错列、错日期、全无数值或合同不符拒绝入仓。来源 asOfDate 与参考月不当作公布日期，首次观察与历史 vintage 分开；旧合同缓存跳过，旧回执保留。WGC 聚合区域不同于单只 SPDR GLD，更不同于 A 股个股资金流；未经证明不归并，也不按包装库重复计独立上游。

AKShare 个股资金流 SDK/guest 同一上游，在执行 SDK 前统一拒绝 as_of 与正式 backtest，不以随后元数据的非 PIT 声明替代守卫。宏观、财务、资金流及 WGC 的首次观测修订可按捕获时点重现，不能据今天下载制造过去可得版本。实际验收使用隔离 Host/PG 与独立 Python 子进程重启读回、空库恢复；当前任务报告区分已执行和待执行，不启用正式库、服务、外盘或周报日程。


## KAPSARC / BGS 年度矿产实物量（2026-10-24）

既有 ext_kapsarc/production 在同一有界 deadline 内读取分号 CSV 与固定官方 metadata。只有 dataset/publisher/Public/四字段类型、kilograms 单位及本次记录数全部核实，才将完整导出投影写入原生研究仓；原 country/sub_commodity/year/production 字符串和两份原件均保留，另有 production_kg 数值列。部分、错数、错单位、错原件或未知合同拒绝入仓，不按国家补年、不做 ISO 映射或 kg/tonne 换算。

BGS 经 KAPSARC 转发不是两个独立上游。矿山年产量、WGC 地区月度 ETF 吨数流量、SPDR 单基金持仓属于不同指标/范围/频率，不能因物理单位可换算就合并；首次观察和修订链不等于历史公布 PIT。metadata 修改/处理日期不作为行级披露日，旧说明年份不覆盖实际导出年份；源注释/估算符号缺口保留。新增 projection_scope 元数据随 freeze/restore 保存，旧快照不补造该字段。

该扩展沿既有 Host/DataHub/Provider/可选研究仓拓扑，无新服务、路由、表、依赖或执行引擎，原图仍准确。只做独立进程和 owned socket-only PG 有界验收、原三CI与同候选Mac安装，不配置正式库、更新常驻服务或操作外盘。


## 2026-10-24：现金流财务与个股资金流验收

BaoStock单报告期现金流比率沿原公开worker及默认Host/研究仓，完整源码哈希绑定三独立进程、真实ownedPG重启与空库恢复。资金流SDK/guest按同一上游保留有限覆盖、未知单位及非PIT状态；不能以预检替代入仓。原Router、独评、三CI与同候选Mac安装不减少，现有服务、正式库和外盘不操作。


2026-10-24：今日发现原生资讯迭代先取同一fixed reader两个独立lane/陈旧元数据与raw正文/范围反例，再复用原Snapshot/DSH/Automation验证旧v1字节、raw显式冻结、来源不可观察和unknown至多一次。原三CI与同候选Mac安装保持，不新建runner/依赖；生产模型、跟踪与常驻部署须独立授权取证。

## 2026-10-24：公开代理与原件绑定v2验收

先以空环境和真实requests无网络复现系统代理继承，再在独立worker修复并保留原端点真实失败；禁止修改系统代理或把helper限制包装为vendor失败。GDP累计/新浪自然日披露与未知单位按v2原件投影绑定；真实默认Host/PG三进程、实际重启和空库恢复独立取证，原三CI和同候选Mac安装不省略。


## 2026-10-24：pending finalization 的受约束重新核验

controller已cleaned而资源回执仍blocked/pending时，不得因目录消失就宣称整轮cleaned。普通status/cleanup原审计不放宽。仅对已归档的Codex captures/base或checkpoints树引用消失，可显式追加核验；普通引用删除、分叉、其他worktree变化和对象缺失仍拒绝。

先只读预览，指定从原日志核对的恢复验证备份：

~~~bash
node scripts/git_safety.mjs closeout-recover --project /absolute/RWB --task-id TASK --recovery-backup /absolute/verified-backup
~~~

预览不fetch或写回执。核对其候选、证明/备份哈希、消失快照清单，再使用返回的previewSha256：

~~~bash
node scripts/git_safety.mjs closeout-recover --project /absolute/RWB --task-id TASK --recovery-backup /absolute/verified-backup --apply --preview-sha256 EXACT_PREVIEW_SHA256
~~~

执行持仓库/备份锁，实际独立恢复v2归档并全量检查；候选、旧锚点、当时存在的任务worktree、退休目录缺席、剩余Docker资源和20GiB缓存预算须成立。不重放目录或卷删除。原git-finalization.json字节保持，资源回执原件归档，追加epoch与独立完成证书；不回填ref、不改旧基线。重复恢复及普通status仍经过fsck。

历史pending没有backup manifest摘要时，先依据原Git安全日志独立核对归档来源，再将指定归档seal、manifest及本轮实际恢复结果绑定新epoch。不能把兼容备份宣称为全部历史现场证明。原失败与缺失旧Git对象分别保留。

已正式完成的其他任务分支/worktree退休仅作为另一种独立证据接纳：唯一精确managed归属、同仓库/remote、CI与独评、最终证明和资源回执均complete、旧提交至声明tip/最终候选/主线祖先链成立；四原件字节与哈希固定到epoch。pending/未知owner、目录重现、归属不唯一仍拒绝，不递归调用他任务status或操作其资源。preview同时禁止Git隐式lazy fetch及replace映射；fsck失败输出退出码/信号与输出摘要哈希，不输出对象内容。

## 2026-10-24：原端点与参考证据验收

四案SDK原端点诊断保留无响应事实，不归因账号或冒充修复。GDP字典由官方JS/统计局方法固定原件校准，财务限定两格和原件页／精确值哈希，float不认证；日期冲突保留，历史可得性不由下载或目录日期证明。源码冻结后走默认Host/PG三进程、实际停启和默认factory空库恢复；原Router、独评、三CI及同提交Mac安装不省略。


2026-10-25月度口径扩围沿默认Host/研究仓做七例有界实际采集、独立进程与真实owned PG停启和第二空库恢复；宏观v4/Bao盈利v2原件重建拒伪造。原三CI/同候选Mac安装和双阶段独评保持，新增纯离线模块只加入原Checks步骤；无依赖、服务、正式库、外盘或模型操作。


NYFed SOFRAI v3沿默认Host/可选ResearchWarehouse，使用一次固定日匿名HTTP、owned socket-only PG18.3、跨进程重启及默认factory空库恢复；SDK三项单变量新诊断失败如实保留。原完整Router、SPEC/QUALITY、通用两CI及同候选Mac安装门保持，无新增runner/依赖或他平台产品dispatch。现有服务、正式5432、外盘、凭据与模型不操作。

## 2026-10-27：再生字节码编码兼容

`iteration_resources.regenerated_directory` 对可信源码重新编译后，通过当前解释器与 `py_compile` 相同的标准库编码器生成预期 payload，继续逐字节比较。CPython 3.14 的函数局部借用引用使单纯更换编码器仍可能产生不同 marshal 引用标记；编码期间显式以 tuple 保持可信 code 的额外引用，匹配实测真实 py_compile 编码。Mac 隔离3.14.6的24组合（简单/嵌套、timestamp/hash、opt0/1/2、cold/warm）显示额外引用前全部字节不同、全部code字段相同，额外引用后全部字节相等；模块顶层实验不能替代函数域复现，不泛化认证未测解释器。编码器缺失时记录错误并拒绝回收，不解析或执行待回收缓存。源码跟踪、路径/身份、头部时效、大小、未知文件、最终清单及清理前复查保持原门；真实 `py_compile` 正例、异源 payload、尾随数据和竞态负例在近处测试覆盖。本机解释器证据与 Ubuntu 系统 Python 的 CI 结果分别记录，未实测解释器版本不得从 runner 镜像推定为已验证。

资产区间统计的数学与DOM控制器先分别RED/GREEN及独立spec/JS评审，再用CUA支持的真实鼠标输入与冻结快照验证。Mac Bootstrap既有静态资源步骤只补两份本地mjs字节核对，原完整JS通配符、仓库门及同候选Mac安装不减；登录实页和运行未知安全门另证，不触发模型或分时供应商。

## 2026-10-28：T3既有验证通道

服务生命周期的顺序单测须显式隔离其虚拟系统事实。`virtual_native_listener_facts` 仅供原 readiness／spawn／browser 顺序用例 opt-in，提供 closed、unknown、listening＋inaccessible 三种低层观测；真实 quiescence、恢复证明、lease、内核端口选择和端点事务继续执行。两拒绝模型要求零 spawn/browser、零 bind、零端点发布。其他真实 busy-port／ownership 用例不使用此夹具；单元模型通过不认证真实 resident，也不能通过停止常驻端口或返回 `quiescent=True` 代替隔离。本机沙箱拒绝 setuid ps 的旧失败与只读诊断保留。

框架测试模块统一导入原 `test_api.isolated_keyring` 函数作用域 autouse vault，替代仅在 `framework_api` 内替换公共 facade 的旧 helper。Host 构造和纯上下文测试均隔离默认 factory、已加载别名和公共方法，并保留真实后端失败哨兵及 teardown；不改变产品凭据策略或业务断言。验证日志按实际 case 数记录；误将22例整文件提交给单组的历史执行保留为22，不移标为20，后续按精确节点分组。

本批九包/三方法仅在原Research Web Checks Python步骤追加29个实际新增回归模块，JS保留原通配符。Mac Bootstrap原步骤增加pack-ui字节核对及python -I从已安装wheel逐件比对checkout后构造9+3资源/核闭包，保持原DSH/health/Doctor与Mac干净安装门；不增job/runner/deps/timeout、不发他平台dispatch，资源构造不认证执行或质量。


2026-10-28：PR245 CI 修复保持原三门和原安装步骤：先核 whole-lock／七 runtime 投影及原三 renderer 哈希，原字节哈希安装完整现有 Web 锁；从 pyproject 已声明 dev 解析测试工具并用全 Web 纯版本 constraints 约束，根包沿产品普通 wheel 路径使用 --no-index --no-deps --no-build-isolation，不混入 legacy langgraph→jsonpointer 链或 editable 专用未锁依赖。七项实装 metadata 后以 -I 从已安装包实际执行 Host 与 fresh Native 导入准入，再跑原完整测试。Host 已保留 optional 引用与 Native 尚未导入但可发现 optional 的失败分别取证；均不得放行、卸库或改锁。wheel-only 资源真调用和离线构建不等于新 CI 安装／console script通过，本机不安装包，未执行保持 NOT_RUN；不新增资源复制或更改包内投影合同。fixture 经真实范围 validator／声明／健康 probe 验证成功和拒绝，不重入执行投影。旧候选 Mac 绿不能替代新候选安装；CDN超时不改pin/hash/retry，常驻／模型和他平台门保持独立。

## 专业协作接入边界（2026-10-28）

既有Checks追加三项离线模块，Mac安装同一步追加导入及资源核验；不增runner/job/依赖/时限，Router完整L4及原三门不变。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

## 共享恢复及源路径维护（2026-10-29）

Git cleanup 已退休全部工作树但账本仍ci_passed时，使用既有closeout-recover的新
partial_cleanup分支：原pending proof、独评/CI/真实合并、全部工作树的v2实际恢复及
原namespace准确SHA仍是必需门。原证明不改，远端beforeOid与本地expected SHA条件
删除后再复核资源/引用/实际delivery，最后提交epoch证书。路径重现或新提交拒绝，
不得手改cleanup字段。该新预览仅增加只读GitHub观察、不fetch；详见
[部分收尾恢复](git-partial-cleanup-recovery.md)。旧历史引用退休恢复路径保持原合同。

原Checks同一Python步骤追加三个stdlib维护合同，无runner/job/超时/依赖变化；实际原始CI日志有界完整读取，不用CI绿替代现场或业务验收。

具体维护合同见 `docs/research-web-source-migration.md`。诊断、资格、迁移及现场恢复分别记录，旧库及活跃工作树在恢复校验前保留。

真实离线Host浏览器测试需显式关闭既有Framework自动collector，并用受限子进程的loopback-only网络策略（本机既有Seatbelt）覆盖native C，客户端/Python钩子仅补强；负例与正常旅程计数分开。旧browser路由/DataHub拦截不证明整Host零外部，发现副作用须追加纠正保留原epoch。自选夹具见tests/e2e/watchlist-loopback.sb及watchlist_network_probe.py。

冷Doctor的真实“禁止导入server启动模块”回归通过后，origin校验提取到共用stdlib helper，公开dispatch与Doctor均显式调用。该兼容修复不安装依赖、不扩大环境白名单；原失败按同根保留，后续通过不能改写原失败身份。

AlphaDesk 替换按 Mac Web L4 交付，实际模型、跟踪通知、报告质量、常驻切换与回滚各自留证。

DataHub 七域目录重构沿用原 MCP/DataHub 精确 lane：新 `scripts/mcp_datahub_ci.py` 只承载路径选择，
实际 pytest 分片入口、证据暂存与 Mac 安装步骤不变。域目录本身是业务工具的文档骨架，不改变本工作流
的本地快环、后台通道或 worktree 隔离选择；范围外变更仍走完整 Research Web 矩阵。

2026-11-27 OpenBB 固定美股日线 Provider 的新增源码、worker 与回归登记在既有 `mcp_datahub_only` 精确路径闭包，复用原 runner、job、权限和平台门，不新增执行通道。

- 2026-12-03：WorkDisk 本地数据存储新增 5 份 `tests/research_web/test_local_store_*.py` 已登记至 `scripts/select_ci_pytest_shard.py` 与 `scripts/ci_scope.py`，沿既有分层 CI 门禁执行，不新增 workflow 或平台派发。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：同步更新 `documentation_ci_scope.py` 与测试合同覆盖 9 域 63 工具，CI 分层与平台归属门禁保持不变。**
> **2026-12-07（连接器/技能库/MCP/自选股升级）：将新增 `test_mcp_skills_and_telemetry.py` 与 `test_watchlist_delete.py` 登记至 `scripts/select_ci_pytest_shard.py`（290 → 292）及 `scripts/ci_scope.py`，沿既有分层 CI 门禁执行，不新增 workflow 或平台派发。**
> **2026-12-13（多用户治理/安全审计与全站 UI 精修）：将新增的 9 份多用户与共享能力测试登记至 `scripts/select_ci_pytest_shard.py`（304 → 313）并在 `scripts/ci_scope.py` 补齐 `discovery/` 与 `mcp_facade/` 的直接导入映射，沿既有 4 路分片 CI 与平台归属门禁执行，不新增 workflow 或平台派发。**
> **2026-12-13（Track C Phase C1）：将新增 `tests/research_web/test_research_wiki_v2.py` 登记至 `scripts/select_ci_pytest_shard.py`（314 → 315），并在 `scripts/ci_scope.py` 补充 `app/research_web/llm_wiki/`、`app/research_web/research_skills/`、`research_engine/knowledge/pdf_batch_intake.py` 与 `tests/unit/test_pdf_batch_intake.py` 映射，沿既有 4 路分片 CI 与平台归属门禁执行，不新增 workflow 或平台派发。**

> **2026-12-13（V2 Track D M5+M6）：将新增 `tests/research_web/test_v2_track_d_skills_mcp_and_ops.py` 登记至 `scripts/select_ci_pytest_shard.py`（318 → 319）及 `scripts/ci_scope.py`（连同 `tests/unit/test_v2_track_d_quant_and_frameworks.py`、`research_engine/{quant,frameworks,backtest,ops,knowledge,reporting}/`、`scripts/pit_lake_schedule.py`），沿既有 4 路分片 CI 与平台归属门禁执行，不新增 workflow 或跨平台派发。**

<!-- sync-note 2026-12-21-reports-studio: 登记 `tests/research_web/test_report_external_agents_and_preview.py` 至既有 CI 分片与精确范围，不改变工作流拓扑或隔离规则。 -->

<!-- sync-note 2026-12-21-logic-os-phase1: 登记 `tests/research_web/test_logic_os_backend.py` 至既有 4 路分片清单（`325 -> 326`）、权重表与 `ci_scope.py`，不改变 CI 作业拓扑或平台派发规则。 -->
