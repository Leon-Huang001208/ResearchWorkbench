# GitHub Actions 免费额度治理

> **2026-12-30 RSI Wave 7 分片**：登记 `test_rsi_gf_full_5dim_ingest.py`（374→375）及 `scripts/rsi_monthly_ingest.py` 精确范围，不改拓扑。

> **2026-12-30 RSI Wave 1–5 分片**：登记 7 项 `test_rsi_*.py`（367→374）及 `research_rsi/` 范围，不改拓扑。

> **2026-12-27 DataHub 契约与 RSI 分片登记**：登记 `test_datahub_contract_policy_matrix.py`、`test_datahub_rsi.py`、`test_datahub_rsi_routes.py`（364→367），不改工作流拓扑或时限。

成果交付中心将离线用例 `tests/research_web/test_delivery_center.py` 纳入 `FULL_CI_SELECTORS`，全量模块由 341 增至 342。双源日频 Host 另将离线用例 `tests/research_web/test_datahub_daily_host.py` 纳入 `FULL_CI_SELECTORS`（343 → 344）及 `scripts/ci_scope.py` 的 `app/research_web/automation/` 范围；报告模块 Phase 1-3 另将三项离线用例纳入 `FULL_CI_SELECTORS`（344 → 347）及 `scripts/ci_scope.py`。沿用四路加权分片和默认缺权估算，保持现有工作流、执行器、作业时限与配额门槛。

主线刷新时按[合同复用条件](delivery-preflight.md#主线更新与分级复用)减少重复分片。scope 只读查询 Actions，保留当前 PR 两项必需检查和所有主线、手动、平台任务。

2026-12-24 自动化调度新增取消结果与仓库就绪检查。`market_` 定向测试已达 45 个模块，`app/research_web/market_store/` 下的 `__init__.py` 和 `operation.py` 变更升至四路全量，覆盖调度测试。仅改这两处时，合同作业的合计时限由 25 增至 100 个 runner 分钟。其余行情存储路径保持原范围。`automation/` 定向测试补入 `test_datahub_warehouse.py`，从 13 增至 14 个模块，仍走单路。每个作业的 25 分钟时限及工作流配置保持不变。

本地 Node 合批只减少同一候选的重复文件执行。新增路径继续保留 `project-constraints`，涉及代码与测试的新增规则还会选中 `research-web-checks`。本地计时不抵扣 Actions 用量，PR 和主线工作流的触发、分片及配额核对方式保持不变。

> **2026-12-24 市场模块 Phase 1 & 2 分片登记**：登记 `test_market_phase1_backend.py` 与 `test_market_phase2_backend.py`（全量模块 `330 → 332`）并同步配额治理测试，不改工作流拓扑或时限。

> **2026-12-21 策略模块 Phase 1A 分片登记**：向 `scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json` 与 `scripts/ci_scope.py` 登记 `tests/research_web/test_strategy_workspace_v2.py`（全量模块 `327 → 328`），并同步 `tests/javascript/actions_quota_governance.test.mjs`，不改变工作流拓扑、runner 或作业时限。

> **2026-12-19 `research_engine/ops/` 测试导入登记修复**：向 `scripts/ci_scope.py` 的 `research_engine/ops/` 精确范围补齐 `test_v3_feishu_ws_and_p0_queue.py`（主线 `b4357a0b` 已引入直接导入），恢复 `test_ci_scope.py` 门禁通过；不修改工作流、job、runner 或依赖。

> **2026-12-17 Windows Verify CI 对齐 Node `24.19.0` 与锁定测试依赖**：经用户明确授权，将 `.github/workflows/research-web-windows-verify.yml` 的 `node-version` 对齐至 `24.19.0`，并将 Step 6 测试环境安装由未锁定的 `pip install -e ".[dev]"` 改为按 `requirements/web.lock` + `requirements/research-test.in`（并由 `pack-runtime-lock.json` 约束版本）安装，保留原 `workflow_dispatch` 手动触发、单 `windows-2022` job 与 60 分钟时限。

> **2026-12-17 Windows `fcntl` 兼容回归登记**：向 `scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json`（2.0s）与 `scripts/ci_scope.py` 登记新增离线测试 `tests/research_web/test_windows_fcntl_compat.py`（全量模块数 `322 → 323`），不新增 job、runner 或依赖。

> **2026-12-16 授权项 1（CI 门禁接入与分片权重 100% 回填）**：在用户明确授权下，`.github/workflows/project-constraints.yml` 接入分层边界、文档健康棘轮与依赖卫生检查；`scripts/ci_pytest_weights.json` 通过真实 JUnit 耗时补齐 103 个缺权模块（覆盖率 `219/322 → 322/322`，四路预估均衡度 `< 1.5%`）。

> **2026-12-25 V3-M1 去内置化 CI 对齐**：卸载内置 AlphaDesk QA、DSH (`3081`) 与 `services/hot/` 后，`select_ci_pytest_shard.py` 收敛至 `356` 模块，`ci_scope.py` 移除 `qa_frontend`/`services/hot`/`staged_runtime`/`runtime_auth`/`launch_runtime`，`research-web-bootstrap.yml` 仅围绕单进程 `8088`、npm/pip 缓存与外置 Harness 探测验收。

**现行拓扑（2026-12-25 V3-M1 改造后）**：`Research Web Checks`（`.github/workflows/research-web-checks.yml`）在每次 PR 上由 `scripts/ci_scope.py` 输出 `mode`、`lanes`、`targeted_tests`、`unit_tests`、`run_js`、`run_editorial` 与 `fetch_fixtures`，选路为 `skip`、`docs_only`、`js_only`、`scoped`（单 `primary` 作业跑相关回归）或 `full`（四路 LPT 加权分片跑全量 `FULL_CI_SELECTORS`，显式跳过 `EXCLUDED_CI_MODULES` 中的 macOS 原生/live-Docker 模块，结合 `CapabilityCatalog` 夹具克隆提速与动态多 worker `run_ci_pytest_partitions.py`）。`contracts` 作业超时收紧为 25 分钟，pip 缓存绑定 `requirements/web.lock`、`requirements/research-test.in` 与 `pyproject.toml`，非 `master` 分支开启 `cancel-in-progress`；`checks` 汇总作业无需 checkout 始终报告状态。`Research Web Bootstrap`（`.github/workflows/research-web-bootstrap.yml`）收窄 PR `paths:` 到安装/CLI/共享运行时/投资大师打包资产表面，`master` `push`（不设 `paths:` 过滤）与安装核心链路改动经 `steps.cache-policy.outputs`（`use_cache=false`）保持无缓存干净安装，其余 PR 启用 pip/npm 键控缓存以压缩 `macos-15` 耗时。以下为历史额度与旧门演进记录（仅作审计留存，不代表当前 `*_only` 标志仍在现行工作流启用）。

Research Web Checks 原通过事件基线与实际 checkout 选择精确范围，现已统一收敛为 `scripts/ci_scope.py` 与 `scripts/select_ci_pytest_shard.py`。独立命名的安全证据保持每次运行 100 MiB 总上限，完整范围每作业 25 MiB。Node 架构合同由 Project Constraints 执行。按实际工作流记录墙钟、各作业占用时间与 rerun。

PR #387 的双路运行 `46565825469` 在 45 分钟上限取消两条合同作业，实际总墙钟 46 分 20 秒，两条合同作业合计占用 91 分 53 秒。主作业已完成 6,741 个 Research Web 用例及 112 个 unit 用例，JavaScript 和编辑引擎步骤未执行。另一作业的完整执行进度未知。按双路已用的约 87 分钟 Python 时间理想均分，仅作为情景估算，四路约 22 分钟、十路约 9 分钟，均需另加作业准备和尾部步骤。真实差异取决于逐模块耗时、重复收集和排队。四路候选用清洗 JUnit 的 `time` 与 `rwb_nodeid` 补齐模块计时数据。

PR #386 的 Research Web Checks `46541650779` 因资源留存测试夹具未列入专项范围，进入全量 Python 并达到 45 分钟作业上限。留存工具或其合同测试有改动时，原专项范围现在允许同批修正 `test_iteration_resources.py`。工具专项继续运行原留存合同，资源留存与再生成测试由 Project Constraints 执行。只改单个资源测试夹具、混入产品代码或无法读取完整差异时仍走完整检查。当前候选修改了 CI 工作流，按主线规则执行四路完整检查。

资产观察分类的 `asset_workspace.py` 和 `ui/workbench.mjs` 纳入原 macOS Bootstrap 的 PR 和 master 路径。原静态资源校验增加实际提供给浏览器的 `workbench.mjs`、`core.mjs`，并与源码逐字节比较。沿用原 macos-15 runner、安装步骤和 3081／8088 健康检查。

PR #375 的 `5ee5114a` 在全量 Python 回归中达到 45 分钟作业上限，测试未完成，证据暂存因日志仍在写入而拒绝。资产观察的工作台前后端与股票快照同时修改，且完整差异属于登记路径时，改用现有 MCP/DataHub 回归分支。执行范围包括资产加载、工作台、历史快照、DataHub Providers、OAuth 和网关，JavaScript 仍跑原全量 Web 合同。未知文件或缺少任一入口源码仍走全量。Project Constraints、macOS 安装、现有 runner、测试退出码、证据和超时保持原合同。

Research Web Checks `46386863003` 在 45 分钟作业上限被取消，仍在全量 Python 阶段，未取得正常完成的用例清单。技能目录改动沿原分片调度使用精确范围，必须同时命中种子、目录和技能工作区三个源码入口。Python 覆盖完整能力、沙箱、协议和文档合同，混入其他源码或无法读取差异时走原全量。现有 Node、Mac Bootstrap、Project Constraints、runner、依赖和作业时限保持。

投资大师 Skill 通过既有 Mac Bootstrap 作业检查已安装 wheel 中的 33 份指令和配套案例与引语文件。已有原生发现测试扩充同一目录测试。原作业、依赖、权限、runner 和超时保持。实际模型推理单独验收。

A 股来源的七域工具和文档详情共享现有 MCP/DataHub 检查入口。精确范围纳入文档的固定清单、白名单及合同测试，沿原作业执行，无新增作业、依赖或供应商调用。

常驻基线修复和 Phase 6 冷启动导入修复一并使用原 reviewed_upgrade_only 范围。仅在
联合升级操作员改动同时出现时允许确切 Phase 6 Provider 路径，新增回归在原联合升级
测试模块覆盖独立 Python 进程的网关导入。保留原三项 CI。

Phase 6 的七域工具复用 MCP/DataHub 检查及 macOS 干净安装门。范围解析登记两份取数
适配器和已有文档生成页面，只有实际差异命中 MCP/DataHub 源码且全差异在允许集内才走定点
检查。离线回归用合成上游响应，真实数据演示在 Mac mini 隔离实例完成。

PR #374 的初始候选 `dcbb4040` 触发 Research Web Checks 运行 `46364780953`，
该运行失败且未启动作业。Python 步骤的解码长度达 20,997 字符，将两个分支共用的三个
历史对象读取命令合并为同一步骤内的函数。两个分支仍各读取一次相同的对象。
MCP/DataHub 分支直接传递其测试脚本的退出结果。
下一候选 `4906e2b9` 已运行原 MCP/DataHub 测试集，32 项断言失败。修订离线用例的
目录计数、天软证券空名称及 Wind 已探测会话夹具，复用同一测试集。

`0078c2dd` 的 Python 回归通过 1,879 项，跳过 3 项。JavaScript 的本机集成用例仍检查
旧内联授权方法，改为检查点击事件是否正确交给来源连接控制器。控制器现有用例继续验证授权开关与
取消确认。复用原 JavaScript 全量范围。

文档设计资料接入沿既有gateway_documentation_only闭包，只登记固定 `design-weknora-datahub.html`；
复用文档/网关、架构与额度测试及原macOS安装CI，不加job、依赖、权限或超时。

资产观察共享K线合同沿既有mcp_datahub_only检查：同时命中DataHub contracts、MCP task_contracts
和asset_workspace三项实际源变化，其他改动均须落在明确允许集（含history_jobs及三份资产回归）。
混入main.py、前端控制器、未知Provider或缺任一锚点继续全量；文档/脚本单改不获得该分支。
原DataHub/MCP全模块检查额外加入完整asset_loading/workspace/history模块；保留JS、Constraints
和macos-15安装CI，不新增作业、依赖、权限或时限。修正依据是本次已知桥接差异落入全仓分支，
旧候选多次基线前移而取消时仍在全仓Python步骤，不能将取消记为PASS。

文档中心改造仍复用 gateway_documentation_only：新静态生成脚本、两份 JSON 契约/导航清单、
固定阅读页名及文档中心合同测试属于该闭包，Python 执行阅读器/网关/文档中心测试，
JS 保留架构与范围治理；混入业务实现或未知文件继续完整路径。不新增依赖、作业或时限。
固定页面与生成器允许集抽到 `scripts/documentation_ci_scope.py`，避免既有范围选择步骤
合并主线后超过 GitHub 单个 run 字符限制；范围仍为同一闭包。
Skill 参考的 20 个分类 HTML 与数据源清单固定页 `reference-data-sources.html` 登记到该允许集，
合同随原文档中心模块执行。

API Manual 上线沿用 gateway_documentation_only：文档阅读器与固定 HTML、首页生成器及其架构
检查器/测试纳入对应闭包，Python 保留网关与文档合同，JS 增加架构合同。其他产品改动仍走完整范围。

2026-11-25 DataHub 业务工具在既有 MCP/DataHub 检查脚本追加 planning、任务契约与
金融行情归一化三个离线模块；复用原 runner/job/依赖与超时，预算增量90秒；补齐新模块的 mcp_datahub_only 精确允许集，额外覆盖仓库管理、MarketStore 与诊断合同。
macOS Bootstrap 沿既有源码触发与干净安装验证，不新增平台 dispatch。

私网网关架构文档导航修复沿原 Checks scope selector 新增 `gateway_documentation_only`：
真实 base/head 差异命中 `app/research_web/multiuser/gateway.py`，且其余文件仅限对应两份
Python 合同、04/05 架构说明、README 复核回执、生成的 Python 文件索引、本 workflow 和范围测试
时，Python 只运行 `test_multiuser_gateway.py`／`test_documentation.py`，JS 只运行账号会话与
额度治理两个模块，并跳过不相关的编辑引擎安装。混入其他产品源码、其他测试或未知文件仍走原
完整路径；不新增 job、runner、依赖、权限、平台 dispatch 或时限。该范围的起因是全量 Web
合同按既有记录超过 45 分钟上限被取消，不是用例失败；实际候选仍须取得自己的 CI 结果。
Python 命令封装在 `scripts/run_gateway_documentation_ci.sh`：新增分支若内联会使
`Run Research Web Python contracts` 的 `run: |` 解码超过 GitHub 21000 字符上限，
故沿既有 `run_fingpt_source_ci.sh` 的脚本化做法，workflow 内只保留一行调用。
该脚本已列入允许清单；漏登记会让真实 diff 回退全量范围，前一次候选即因此重跑完整矩阵。

接口响应 schema 与参数说明沿同一步骤使用 `api_doc_only`：真实差异必须命中
`app/research_web/schemas_responses.py` 或 `app/research_web/api_parameter_docs.py`，
其余文件仅限 workbench／asset 路由、`main.py` 的单点接线、对应 Python 合同（含
`test_api.py` 相关用例）、04 架构说明、架构映射、README 复核回执、生成的 Python 文件索引、架构首页及 Atlas、
本 workflow、范围测试和 `scripts/run_api_documentation_ci.sh`（Markdown 文档与
`.ai/reports/` 结构决定照常允许）。命中后 Python 运行参数/响应文档合同、`test_api.py` 中的 schema/字段校验与同源用例、
workbench 操作、asset loading／directory 和文档路由，JS 只运行 workbench、asset loading
与额度治理，并跳过不相关的编辑引擎安装；混入其他产品源码、其他测试或未知文件仍走原完整
路径。`main.py` 进入允许清单的前提是同一差异命中 `api_parameter_docs.py`，且 `test_api.py`
中的相关用例验证主应用接线。收窄原因同样是全量 Web 合同在 45 分钟作业上限被取消，不是用例失败；实际
候选仍须取得自己的 CI 结果。不新增 job、runner、依赖、权限、平台 dispatch 或时限。

金融 MCP 与 configured DataHub scope 的改动在原入站 MCP 路由登记确切文件，并把两个
相关回归模块及路由合同加入原检查命令。原 Project Constraints、Research Web Checks 和 macOS
Bootstrap 保持，不新增 job、runner、依赖、权限或派发其他平台验证；CI 不调用真实厂商。

`45125955365` 的全量 Web Python 合同超过原 45 分钟作业上限而取消，证据暂存还观察到
仍在增长的 worker 日志，不能记为测试通过。本批明确 MCP／DataHub 源文件及对应测试、CI
和说明文件的真实差异，才选择 `mcp_datahub_only`；混入其他产品、未来未知文件或无法取得
diff 时仍走原完整路径。`run_mcp_datahub_ci.sh` 使用原 pytest 分片及证据入口，选择全部
DataHub Provider、MCP/OAuth、账号网关、协议、原 grant／存储和知识权限合同，共 42 个模块
（本候选收集 1524 个 case）。不延长时限，不新增 job、依赖或 runner，原三项必要 CI 保持。

Checks 的测试工具文件合并既有 `pyproject.toml` 的 `dev` 与 `requirements/research-test.in`
非空、非注释声明，沿原 spec 正则验证并对相同声明去重；声明缺失、空或非法时停止安装。
本次实际只补入早已声明的 `sqlalchemy>=2,<3`，供原 FinGPT legacy 单元模块导入使用，
不引入根包全部运行依赖，不修改 Web 锁、哈希安装、约束或 `--no-deps` 根包装载。
`45075094329` 的 Web 5365 case 通过与随后 unit collection 失败分别保留，返修次数继续累计。
该声明文件的精确路径加入原 Checks PR／push 输入，不新增 job、runner、依赖声明、平台门或时限。

FinGPT 来源报告与 Fed RSS 的已审组合沿既有 Checks scope selector 按真实 base/head 差异选择
`fingpt_source_only`：须命中明确 Fed／QA 入口，其余源码、测试及图文产物均在本批精确名单内；
未知路径、混入其他产品或差异不可取得仍走原完整路径。Python 保留 RSS／Discovery、原 Bot／Automation、
共享 Host/API、来源与报告 SDK、档案原文及两个完整维护模块，并运行原 FinGPT legacy、分区及证据单测。
原完整 Node、编辑引擎、分片与证据链、三份历史源对象、Constraints 和同候选 Mac 安装保持，
不新增 job、runner、依赖、平台 dispatch 或时限。旧 run `45064106251` 在原45分钟上限取消且未产生
可用测试产物；不把它推断为某条用例失败或通过，新候选仍须取得自己的三项 CI。
该分支的固定命令逐字提取到 `scripts/run_fingpt_source_ci.sh`，避免 YAML 单个解码 `run` 值超过
GitHub 的21,000字符限制；原筛选、36个完整模块／准入／三个单元模块、插件和临时根均保持。
配置拒绝的 `45070244792`（零 job）保留为实际失败，不重置返修计数或修改作业时限。

研究包的 Ubuntu Checks 只运行 Host/离线合同；六项 macOS 原生取消时序和一项已编译 SDK 新闻工具合同在现有 Mac Bootstrap 作业内运行，复用本次安装的固定 DSH，不调用模型或供应商。工具目录回归按已声明的 `required_tools` 配置基础入口，再核对全部派生工具 schema；测试凭据复用内存 fixture，不依赖 runner 的系统 keyring。

金融 MCP 适配只在既有 Checks Python 清单加入 `test_mcp_facade_config.py`、`test_mcp_facade_datahub.py`，Mac Bootstrap 的 PR／push 清单补这两个准确测试路径，复用原安装、SDK及资源核验。不新增 job、依赖、runner、权限、时限或平台 dispatch；CI 不调用真实金融源或模型，真实链路与最终候选 CI 分别记录。

主账号数据源修复沿原 Mac Bootstrap 增加四个确切触发路径和两个 wheel 资源字节比较；通用已审升级沿既有操作员测试与原三项 CI。没有新 job、runner、权限、依赖或时限，实际候选 CI 另记；本机相关回归不重复全仓，远端动作仍实时核对 visibility 与额度。

已审升级操作员与这次账号入口修复沿原 Checks 增加精确 `reviewed_upgrade_only`：必须命中两个维护操作员之一，其余仅含对应测试、这次两份 UI 资源、进展数据、相关文档／README 复核和两份既有 Web CI。Python 运行两个完整维护模块并保留原分片、证据和三份历史源对象；JS 只运行五个账号／导航模块、进展和 CI 范围测试，不运行无关 Web 矩阵或编辑引擎。混入其他产品源码或差异未知仍走原完整路径；原 pack、retention、architecture 分支、作业、runner、依赖、权限、时限、Mac Bootstrap 和 Constraints 保持。

G2B 的明确 release、维护及其 Host/API 接点变更沿原 Checks scope selector 选择发布/维护/Manager、Docker 打包与协议合同、原 release 与必要公共 API、Automation/报告准入定点检查；JavaScript 只选 Docker、范围和架构合同，不运行无关 Web 矩阵或编辑引擎。判定使用 GitHub 真实 base/head 文件差异及显式源码/测试/fixture 白名单，混入无关产品或未知测试时保留原完整路径，retention-only 不变。不新增 workflow、job、依赖、runner 或超时；Mac 安装与最终 release 实机验证分开，CI 不调用模型、不操作生产或业务卷。

测试临时根工具的纯局部修补沿原 Checks 作业运行 `test_test_artifact_retention.py` 的31项分片回归，
不运行无关 Web、Node 和编辑引擎测试。范围来自真实事件 base/head 的差异；产品改动或范围未知仍运行原完整路径，
不新增作业、依赖、runner、权限或超时。

文档结构检查器的局部修补复用同一 Checks 范围选择：真实事件差异仅含检查器、对应 JS 测试及相关 Markdown／该工作流和直接范围测试时，只运行架构检查器原 JS 模块，不执行无关 Python、编辑引擎或不存在的 pytest 证据处理；混入产品源码或范围未知仍走原完整路径。Project Constraints、Mac Bootstrap 与原作业、依赖、runner、权限、超时保持，实际候选 CI 另行记录，不以本地分支测试冒充远端通过。

## 原 PR #284 围栏内复核前移预算

两处复核及其回归复用 Research Web Checks 已登记的
`test_model_provider_upgrade.py`，保留 Project Constraints 和同候选 macOS 15 Bootstrap。
不增加 workflow、job、runner、依赖、平台 dispatch 或时限；离线定点回归在原步骤预留30秒，
实际耗时与结果由最终候选记录。本批不运行模型、供应商或常驻服务；历史 CI 修复已用0次，
累计最多2次，新阶段计数不冲销原回执。远端动作前仍重新核对 visibility／额度。

Router 为操作员源码和对应测试两个精确文件补齐 L4/full-delivery 与完整模块 catalog，
保留原通用完整检查和上述三项 CI，Windows 门仍由对应真机交接。Bootstrap 的 PR／push
路径各补一条对应测试文件，确保源码或测试单独改变都实际触发已要求的 Mac 门；
没有新增 workflow、job、runner、安装、依赖、权限、平台 dispatch 或超时；
整模块与当前候选 CI 未执行时继续记录 `NOT_RUN`，不能把路由测试通过计作这些门通过。

## 原 PR 候选快照修复预算

原Project Constraints的GitSafety测试步骤覆盖真实共享控制器与独立回执的发布回归，增量预留30秒并记录最终实测。既有job、runner、依赖、权限、concurrency和时限保持；Mac Bootstrap沿原GitSafety路径触发。此工具修补不运行研究／供应商／模型，不更新常驻服务。远端操作前仍实时核对visibility与额度。

## Docker 持久队列前移（2026-11-22）

管理员构建队列只在 Research Web Checks 原有 Python contracts 分片清单增加
`test_docker_build_queue.py`，不新增 workflow、job、runner、依赖、平台 dispatch 或超时。
沿当前45分钟作业上限及既有 concurrency；定点离线测试增量预留30秒，实际时长由最终候选回执记录。

原2026-10-26后继为超时前的孤立失败增加详细 nodeid 输出。当前主线已由
`run_ci_pytest_partitions.py` 冻结完整收集与 worker 分配，JUnit 保留 `rwb_nodeid`，
`stage_ci_pytest_evidence.py` 按白名单输出脱敏 nodeid 和失败阶段；本次保留该链，
不退回直接 pytest 或附加旧 `-vv`。旧超时和 runner 通信失败仍属原候选证据，
不能以本地期限夹具或队列测试通过改写为 CI 通过。
旧后继 `test_asset_history.py` 的期限/排空时序测试单独前移，使用局部事件控制并保留实际线程、
Future、取消和排空断言；不修改生产 DataHub，也不把测试中的供应商替身宣称为真实 SDK 验收。

Mac Docker Desktop 的实际构建、健康及负载和同候选 Mac 安装分别取证；本次源码前移不调整
Docker 内存或重启引擎，不触发金融/模型请求。远端写入前仍须重新核对仓库 visibility 与额度。

## 本机资料同步与当前研究预算（2026-11-20）

Host批准知识scope、原生query/read运行合同与0004可选资产按精确路径显式路由L4，分别保留formal/current/API/store、runtime Node及补丁文本catalog离线闭包。此路由不增加workflow、job、runner、依赖或超时；Constraints／Checks／同候选MacBootstrap及Windows/Linux真机交接继续执行，不能由路由登记或离线通过认证真实KB、模型或上游补丁应用。

原Checks的Python分区参数追加 `test_weknora_formal_scope.py`、`test_store.py`、`test_capabilities_native.py`，原Node通配符覆盖CI参数与Reader检查器路由合同；增量在原步骤预留45秒，最终实测另记。仍沿原作业时限与runner，不运行真实模型／知识服务或安装新依赖。

新增精确路由选择的文件同步进入现有Checks／Mac Bootstrap的PR与push路径过滤；仅补本批具体文件，不添加通配目录、workflow或job，避免策略声明要求CI而对应单文件变更无法触发。

沿 Research Web Checks 既有 Python 步骤增加 `test_weknora_sync.py`、`test_weknora_sync_client.py`、
`test_weknora_current.py`、`test_weknora_current_api.py` 及严格UTF-8纯文本overlay的
`test_weknora_plain_text.py`，保留原九份 WeKnora 回归；JS 继续由原
`research_web*.test.mjs` 通配符执行。macOS Bootstrap 原安装步骤补充三份新模块导入，
静态资源继续核对现有 `knowledge-settings.mjs`。不新增 workflow、job、runner、依赖、超时或
平台 dispatch，原 Python 步骤增量预留60秒、导入步骤5秒，实际由最终候选回执核对。
CI不连接 WeKnora／Ollama、不下载模型或调用云端服务；本机恢复、真实向量化、浏览器与报告
接受分别留证。远端操作前按原规则重新核对 visibility／额度，未运行的CI不标通过。

Stage 业主交接回归加入既有 Research Web Checks Python 清单，Mac Bootstrap 的 PR 路径
覆盖管理器和入口脚本。复用原三项 CI，不新增 job、runner、依赖或超时，增量预留原步骤
30 秒。现场预留释放与固定候选部署分别保存真实回执，Linux 产品验收不阻塞 Mac 任务。

上线后工作树退役的两组 Node 回归登记在现有 Project Constraints Git safety 步骤，使用隔离临时仓库和验证回执。原作业、runner、依赖、时限及跨平台 dispatch 保持，正式上线与历史退役结果不由 CI 代填。

历史备份锁及工作树身份复核在原 Project Constraints Git safety 步骤加独立 Node 回归，
包含临时仓库的真实备份恢复和预览漂移拒绝。不新增作业、runner、依赖或跨平台 dispatch。

策略验证 Native 操作员复用 Research Web Checks 的 `test_model_provider_upgrade.py`、Project Constraints 与 macOS 15 Bootstrap。同候选复核原三个作业，原 runner、依赖与时限保持。新增定点测试预留 10 秒，正式入口上传用户冻结包单独在 Mac mini 验收。

策略验证沿现有 Research Web Checks 加入引擎与 API 小样本，Node 测试复用原通配符，macOS Bootstrap 对新增模块下载并核对字节。沿用原作业、runner、依赖及超时，原步骤预留 30 秒；用户冻结行情仅用于本机隔离实跑。

大补丁恢复回归沿 Project Constraints 原 Git safety 步骤执行。夹具使用可压缩文本，覆盖超过 64 MiB 的未暂存删除、索引状态和 V2 恢复，预留原步骤 15 秒，作业、runner、依赖及触发规则沿用。

Research Bot 的 Radar 时效回归及 Native 升级配置沿原 Research Web Checks 和 macOS 15 Bootstrap，复用已登记的 Bot、Discovery 与操作员测试。原标准 runner 和时间上限适用，实际结果在精确候选回执中记录。

常驻存储身份固定升级的 profile 和回滚测试复用既有 model_provider_upgrade Python 步骤。原作业、依赖与超时保持，重新绑定刷新后候选的三项检查。

Research Bot Native 升级回归进入 Research Web Checks 现有 `test_model_provider_upgrade.py`，沿既有 Project Constraints 和 macOS 15 Bootstrap 获取精确候选证据。无新增 job、runner、依赖或平台 dispatch。新增定点回归在既有检查内预留 30 秒，以实际记录为准。

Research Bot 的离线回归沿 Research Web Checks 原批次，Mac Bootstrap 在现有步骤核对静态资源字节和 Doctor 配置。作业、runner、依赖与触发策略沿原工作流。

本次 macOS 常驻目录身份与网关迁移沿原 Research Web Checks Python 清单增加两个模块，沿原
macos-15 Bootstrap 步骤实测临时目录 APFS 卷证据及恢复工件可执行性。原 job、runner、依赖、
超时和 Windows/Linux 入口保持。GitHub 三项结果须对应最终候选；临时目录和清洁安装不会修改
Mac mini 常驻配置，真实登录、重启和常驻切换另验。

2026-11-11 交付运行时固定在项目内。原 Project Constraints 的 Git 安全步骤加入固定版本隔离与真实资源内核合同，
在原步骤预留10秒增量；沿用 Node20、既有 job、runner 和10分钟时限。固定版本回归使用 Node 权限模型限制全局文件读取，
临时仓库只访问本地 bare remote。远端操作前按本文件要求复核 visibility 与计费准入，同候选 CI 单独留证。

逐日市场与首批资料沿原 Checks 加入官方资料／研究证据离线合同，沿原 Node 通配符覆盖日期、图表及明确导入，
Mac Bootstrap 在原静态资产步骤增加 `market-daily-bootstrap.mjs`。原三CI、作业、依赖、runner、时限不变；
原步骤增量预留120秒含 Native 新封闭模式回归，实际按候选记录。真实取源、导入和常驻验收单独执行。

市场Native V2切换补丁仅沿原`test_model_provider_upgrade.py`增加两项有界完成／原回滚合同，
复用现有三CI和Mac安装，无新workflow/job/runner/依赖/CI超时或平台dispatch，原步骤增量预留5秒。
120秒是该Native步骤的本机Git命令上限，实际服务接受另证，不用旧9a97168e候选CI认证新版本。

私网明确动作和旧行情入口补丁沿原Gateway Python清单、Node模块导航合同及Mac静态安装步骤；
不新增workflow/job/runner/依赖/timeout或平台dispatch。后继profile增量在原步骤预留90秒，
最终候选实测另记；发布前重新核对PUBLIC和当前标准runner，不借已部署a76的CI。

综合总览沿原三项 CI：Checks 追加九指数离线测试，Mac Bootstrap 原静态步骤核对四个
market-dashboard 资源并导入 Provider。无新 job、runner、依赖或平台 dispatch；增量预算
为原测试步骤15秒、静态步骤10秒。发布前仍须核对当前 visibility／额度，不能沿用旧快照。

## Git prepared 冲突诊断前置修复预算（2026-11-06）

本轮只在原 Project Constraints 的 Git safety Node 步骤增加11个快速定点用例，验证历史六字段 `mergeFailure` 的严格有界读取与拒绝反例。复用原 job、runner、执行入口和超时，不新增依赖、workflow或平台dispatch；原步骤增量预留10秒，最终四套GitSafety的实际结果与耗时由任务回执记录，不能用定点绿或修复前RED代替整套验收。诊断可读取不授予published／CI资格，远端动作仍按原实时visibility／额度和保护门执行。

2026-11-09 补 Git 退出码 128 的已恢复历史诊断正例及拒绝反例，沿原 Project
Constraints Git safety 测试步骤，增加预留 5 秒。

## WeKnora 资料适配预算（2026-11-06）

本轮只在原 Research Web Checks 的 Python 清单增加九份 `test_weknora_{client,service,api,integrity,candidate,upstream_patch,retrieval_profile,cli,kb_settings_patch}.py`，JS 仍由现有通配符执行；Mac Bootstrap 原静态资源下载与字节比对加入 `knowledge-settings.mjs`。不增加 workflow/job/runner、依赖、超时或平台 dispatch，原步骤增量预留60秒，实际时长由最终候选回执记录。CI 不连接 WeKnora、厂商或模型，也不安装 Go；补丁应用夹具不等于 Go 运行验证。远端操作前仍实时核对 visibility／额度，真实服务与业务验收独立记录。

2026-11-06统一导航v4封闭操作员只在原test_model_provider_upgrade.py增加模式和正反例，沿原Research Web Checks清单及原Mac安装门。无新workflow/job/runner/依赖/timeout或平台dispatch；原步骤为新增矩阵预留90秒，最终候选实测与实际CI分别取证。源UI候选CI不能代替新操作员CI，发布前重新核对PUBLIC及当前标准runner运行证据。

2026-11-06统一导航只在原Mac Bootstrap静态资源步骤补module-navigation.mjs、navigation-catalog.mjs、module-navigation.css下载及源码字节核验；新Node合同沿原Web Checks通配符。无新job、runner、依赖、timeout或平台dispatch，原步骤增量预留5秒。浏览器在本机已有Chrome/Playwright完成，发布前重新核对仓库PUBLIC和标准runner状态。

2026-11-05事件研究常驻部署新增封闭profile，沿原Research Web Checks的
test_model_provider_upgrade.py参数与近处反例验证，不增加job、runner、依赖或时限。
新增用例暂在原步骤预留120秒，最终候选以实测为准；操作员仍需原三CI及Mac干净安装。
真实日程关闭、全账号保全和页面验收另取现场证据，不能以CI代替；不派发他平台产品CI。

2026-11-08 财经日历在原 Research Web Checks 加入离线 Python 合同（JS 沿原通配符），
在原 macOS Bootstrap 步骤核对两份静态文件。没有新 job、runner、依赖、超时或跨平台 dispatch。
实际运行须绑定最终候选；远端操作前复核仓库公开状态。

2026-11-05研发进展仅在原macOS Bootstrap静态资源步骤追加progress.mjs、progress.css、progress-data.json的下载及源码字节核对；原Web Checks通配符执行新Node测试。无新job、runner、依赖、timeout或他平台dispatch，增量预留原步骤10秒。实际候选须重新取得原Constraints、Checks与macos-15安装证据；远端操作前复核PUBLIC。

2026-11-05能力中心三分类仅在既有Research Web Checks步骤追加方法兼容和共享测试环境离线测试；不增加job、runner、超时、依赖安装步骤或产品平台dispatch。局部方法9例约11秒、环境10例不足1秒，在原步骤预留30秒增量；CI结果须绑定最终候选。共享环境仅供本地开发复用，不替代原Mac干净锁安装与Doctor检查。操作前只读API核对仓库仍为PUBLIC，并有当前标准runner运行证据；发布前仍须重新核对，不能沿用本段结论。

2026-11-05 PR268 Checks run41944970627 已通过全部Python分片并核实锁定SDK2.2；JavaScript阶段1305PASS、3FAIL、4SKIP，三个失败均来自旧登录VM夹具未提供浏览器URLSearchParams。修补3仅补该夹具的原生URL API和空location.search，并保持严格请求体断言（无回跳参数时return_to:null）；不改产品、依赖、job/runner/timeout或环境边界。旧登录、MCP登录、账号菜单与会话包装完整组合本机24PASS；默认Node25.9.0结果69.396ms保留，既有固定Node24.19.0补跑24PASS／105.226ms，未安装或更改Node配置。新候选仍须重新取得原全部CI证据。

2026-11-05 PR268 第二次 Checks run41938174449/head ddb24917 在开发依赖安装中实际取得 mcp/mcp-types 2.3.0，与已锁定 Web 2.2.0 的路由合同不符。CI修补2沿原精选Web锁步骤加入这两个已声明包的完整哈希块，继续 `--require-hashes --no-deps`，并在同一步校验已安装版本；保留原 reportlab/openpyxl/et-xmlfile、开发依赖声明和SDK合同。不增加job、runner、时限或新依赖，不安装本机包；修后新候选CI须重新取证，旧候选成功的Mac/Constraints不移记为新候选通过。

2026-11-05 PR268 首次 Mac Bootstrap run41934434968 的安装与前置29项Node／7项unittest通过（另1项可选clone为NOT_RUN），后续验证步骤出现 AssertionError。只读复现确定公开 server dispatcher 的最小环境丢失显式 MCP 开关，使新增 Doctor 的 enabled 断言失败；SDK2.2及CJPY0.5.2安装已有该run日志证据。修补限定该dispatcher规范0/1传递，保留原Doctor断言、全部job／runner／timeout；不重跑旧候选或放宽全局环境白名单。修后新候选仍须受管发布并取得自身CI证据，原失败保留。

2026-11-05共享缓存报告委托沿原Project Constraints的资源生命周期Node合同追加正反例，
不增加job、runner、时限、依赖或平台dispatch；在原步骤预留30秒增量，并由最终候选实测。
新委托目标与真实内核合同68项在Node24.22.1通过，实测6.566秒；不代替冻结候选完整回归或CI。
只接受本地显式授权的冻结观测，不运行Docker测量、GC或服务操作；全局runtime保持不变。
本机、独立评审及同候选CI分别取证，未运行的产品安装或其他平台验收不认证为通过。

2026-11-05实际CLI入口修补只将恢复校验器绑定改为静态ESM导入，原项目校验与保护规则不变。
近处新增真实CLI子进程正反例，原四套回归及宿主kernel合同共279项在Node24.22实际通过，
317.581秒；保留原CI job、runner、时限和平台归属，不新增依赖或全局框架变更。

2026-11-05生命周期桥修补在原Git安全Node回归中覆盖已完成恢复证书的准入及必需归档保护，
复用原CI、runner和时限；不新增job、平台dispatch或依赖。Node24.22最终四套262项实际
273.987秒，桥与真实宿主kernel22项、恢复证书目标15项通过；宿主kernel合同不新增CI依赖。
该耗时不替代Node20/固定Node24.19的同候选CI。原事件任务的三CI及
失败/超时证明保持原归属，桥修补独立候选重新验证，现场重放须在源码交付后执行。

2026-11-04事件研究候选仅向既有Research Web Checks分区步骤登记新领域/ASGI测试，并在原Mac
Bootstrap静态资源校验加入两份mjs；不新增job、runner、超时或平台dispatch。现有串行本机WIP
已运行真实窗口、回测/封存/评分互操作及原生资料测试，修复期间失败证据保留；合成正链不代表
真实市场有效性。新模块初步预留原步骤180秒，最终实际耗时与候选CI另绑，不能用估计替代通过。
发布前仍须实时复核visibility/额度和标准runner资格；不重跑旧候选或从Mac派发Windows/Linux产品。

2026-11-04 最终候选本机 L4 检查发现入站 MCP 规则已要求 Mac Bootstrap，但该 workflow 的 PR/push 路径过滤尚未覆盖新规则。修复仅在两个既有事件中补齐该规则的全部九个精确文件及一个源码目录选择器；既有路径、单一 macos-15 job、60分钟上限、依赖及 Windows 手动交接保持。新增的是必需门的路径覆盖，不修改策略或削弱匹配测试；远端 CI 仍 NOT_RUN，SSH 发布阻断仍保留。

2026-11-04 入站 MCP 沿原 Research Web Checks Python 步骤增加 store/oauth/http/read_policy/tools/lifecycle 六模块，账号菜单 JS 沿原 research_web 通配；原 Bootstrap 安装检查增加锁定 SDK 导入和 enabled Doctor 只读断言。无新 job、runner、依赖、timeout、触发频率或产品 dispatch；Checks45分钟及Mac标准macos-15/原60分钟保持。原步骤增量保守预留90秒，Task3 focused14项本机约2秒，完整候选实际CI耗时待证；现因GitSafety SSH认证阻断未发布，不把本机耗时当作远端预算通过。

2026-11-01 prepared-amend 回执字段兼容在既有 Project Constraints 的 Git安全测试步骤增加2个正反例，首次发布前主线前进又增加3个直接刷新正反例；不增workflow/job/runner/依赖/timeout。原amend测试文件本机完整106项通过，实测约275秒；新刷新用例所在Git安全文件的10项unpublished定点测试通过。这些结果不是远端同候选CI或生产维护成功。项目入口对合法 `mergeSourceCommit` 只接受其等于旧feature，并在正式收养或主线刷新后推进到新feature；错误绑定继续失败关闭。

2026-10-31 存储留存调整复用原 Research Web Checks 的 Python 步骤：新增 `test_test_artifact_retention.py` 21 项，并在既有 `test_iteration_resources.py` 增加 10 项（原 15 项保留），完整局部集合共46项；不增加 job、runner、timeout、依赖、模型或供应商请求。功能/文档候选`13a1ae58`与正式集成候选`5dc24828`共享树`fa49985e`，各自在干净工作树以exact模式按20/1/20/5执行46项、0失败/0错误，四个临时根逐批回收；协议81项在两候选各按20/20/20/20/1执行，通过且真实Keychain调用0。本段归属到这两个已测SHA；后续文档修订产生的新候选仍须独立Router/评审/CI，不把旧SHA回执写成新候选PASS。原job对新增31项保守预留30秒，远端实际耗时另证。选择性归档只移除同批已退休、exact checkout回执明确绑定的成功stdout/stderr，旧任务历史证据不由新代码静默删除。

2026-10-31 PR257 的两次Mac安装作业因GitHub官方macOS14镜像brownout在runner启动前取消，
注释确认该镜像将于11月2日退役。依据runner-images#13518的迁移指引，同一个clean-install
job切换到标准macos-15；runner数量、60分钟上限、触发、固定DSH构建、3081/8088与Doctor
检查全部保留，不增加Windows/Linux dispatch。旧cancelled记录不认证为通过，修后候选须重新取证。

2026-10-31 开发产物生命周期沿原Project Constraints Git safety步骤增加Node桥合同，
保留全部原Git安全/快照/修订合同；不新增job、runner、依赖、timeout或平台dispatch。
新增桥合同本机亚秒，原备份完整回归另留耗时；缺少共用runtime安装授权时不冒充已启用。

PR256 首轮 Checks 41169984771 的全部 7,675 个 research 节点已执行，
6 个新 CLI fixture setup 错误来自浅 checkout 缺少三个固定历史源对象；
不是 45 分钟超时。repair1 只在原 Python 步骤前从 canonical origin
按完整 SHA、depth=1 取 b800/db2/1529，不拉全历史、不在离线测试隐藏联网，
为该有界准备预留原 job 内 60 秒，实际耗时由新同候选 CI 留证。
原 45 分钟、job/runner/依赖和失败归档保持，旧 Mac/Constraints 成功不认证修后候选。

2026-10-31 试验清理容量后继沿原 Checks Python 步骤增加精确交接离线合同，
保留原操作员、退役及备份测试；不新增 job、runner、依赖、timeout 或平台 dispatch。
新增合同预留原步骤 30 秒，完整候选以实际 CI 用例及耗时为准。Mac 干净安装继续
使用原 Bootstrap；本机真实恢复、账号保全和登录后验收分别留证，不进入公共产物。

2026-10-30 授权试验退役在原 Research Web Checks Python 清单增加三份离线模块，
Mac Bootstrap原安装步骤增加维护模块导入。没有新job、runner、依赖或超时，CI不接触
真实模型、Wind或账号数据。新增模块局部用例约一秒，旧操作员全回归约四分钟，保留
原45分钟总限额并以同候选实际日志核验；Windows/Linux产品交对应设备，Mac不dispatch。

专业协作 MVP 沿原 Research Web Checks Python 步骤登记三个离线测试模块，JS沿原通配符执行；Mac Bootstrap同一步增加模块导入和单个静态资源字节校验。不新增runner/job/依赖/超时或平台dispatch；新增测试预留60秒。2026-10-28 GitHub API核验仓库public、allow_auto_merge=false；模型／厂商请求不进入CI，真实小样本费用另行确认。

备份 FD clone 与单文件快照容量合同沿既有 Project Constraints 的 Git safety step
登记两份直接 Node 测试；真实 Darwin 小数据 clone/stdlib helper 检查沿既有 Mac Bootstrap
环境检查步骤运行，使用该次干净安装的 Python，不依赖本机 Homebrew 路径。不新增
job、runner、依赖、timeout 或 Windows/Linux 产品 dispatch；新增执行暂在原步骤预留
15 秒，最终以同候选实际日志核对。局部合同不声称整体备份峰值、PR250 Git 收尾或
生产恢复通过，既有 219 项 Git 安全合同和全部旧步骤保留。

本轮新增每point审计认证与显式status收尾延期合同，仍在同一Git safety step，
不移除旧dedup断言、不新增job／依赖／runner／timeout。中间249项本机全量实跑
247通过／1失败／1条件skip、256.455秒，失败的日志去重修复保留原记录，最终候选另验。
发布预检API为PUBLIC；最近5个成功Mac job实际493／524／759／625／514秒
（run40953393259／40947833188／40936193009／40928979775／40921680476），仅作预算参考，
不冒充本候选安装证据或备份峰值准入。Windows/Linux产品仍由对应设备交接。

最终源码e5a422fd的完整五文件Node24本机闭包253项实际252通过／0失败／1条件skip，
248.523秒；原三文件及新增直接合同全部保留。该耗时与先前串行失败样本不作因果比较，
亦不代替Ubuntu/Node20整job的600秒上限或本候选Mac安装CI实测；最终集成候选重新验证。

精确作业身份 v3 只在原 Research Web Checks Python 步骤登记 43 个只读合同用例，并在原
Mac Bootstrap 的安装检查步骤增加 stdlib 模块导入；本机分三批合计不足 1 秒，原步骤
预留 5 秒。没有新 job、runner、依赖、timeout、触发频率或 Windows/Linux 产品 dispatch。
合同／源码 CI 不代表实际 launchd、完整 CLI、旧实例退休、Wind 或部署验收。

2026-10-29 真实canary的精确422及未收养merge链修订继续使用同一Git safety step，
原三文件及全部旧用例保留，无job／runner／Node20／10分钟／频率或依赖变化。
本机Node24.19.0完整三文件219项（112＋3＋104）实测194.972秒、0失败／跳过，
此前188项177.636秒仅为旧源码阶段证据；新增合同仍在原180秒增量预留内规划。
600秒为整job上限，Mac本机耗时不替代最终Ubuntu／Node20 CI及其余步骤的实际预算证据。

2026-10-29 未发布 prepared 修订仅在原 Project Constraints 的 Git safety step 追加
`git_safety_amend_prepared.test.mjs`，保留 `git_safety.test.mjs` 与 `iteration_closeout.test.mjs`。
同一 job／runner／Node20／触发频率和10分钟上限保持，不新增依赖。此前本机185项
联合回归178.71秒未包含原 closeout 三项；本轮完整三文件188项、0失败／跳过，
本机Node24实测177.64秒，小于原600秒job上限，不能冒充最终Ubuntu／Node20 CI。
原10分钟job内为新增73项预留180秒增量，
不减少旧用例；正式发布前仍实时核对仓库visibility／额度及同候选CI。

部分Git收尾恢复仅扩原Project Constraints步骤已登记的git_safety Node合同；无新job、
runner、依赖或timeout，不触发供应商/模型及其他平台产品dispatch。新增故障闭包本机
约50秒，原10分钟约束job预留60秒增量；最终整套时间和候选CI另证，不省略旧用例。

2026-10-29 CI Python 分片调度器只替换原 Research Web Checks job 中的两条 pytest 调用：原测试路径、node 级选择、pytest 配置参数、job、runner、45 分钟 timeout、触发与平台路由保持；调度器按真实 collection nodeID 确定性轮询为两个不重叠分区，两 worker 各自复核完整 collection 与分配清单，父进程按持有的 Popen 身份核验最终执行证明。安全证据由标准库 staging helper 经 task-root 目录 FD/no-follow 路径读取，拒绝软/硬链接、非普通文件、owner/inode变化及目录替换；artifact 仅含脱敏 JUnit/nodeID/manifest/摘要日志，以及 worker 失败时的固定 `phase/errorClass/errorCode` 分类。producer与stager只接受同一固定内建异常／`PartitionError`／`UnknownError`枚举，未知identifier形消息归零、未知异常对象泛化，枚举外raw schema值拒绝；环境、原始错误正文、私有异常类名、JUnit输出正文或pytest原始stdout均不进入artifact。使用仓库已有 `actions/upload-artifact@v4`、3 天保留，并以每次运行 100 MiB 封顶；不启用代码覆盖率、不新增依赖。分片与staging合同测试纳入原 unit scope。此次本机夹具验证不等于完整候选 CI 实测，也不声称能保证 45 分钟内通过；真实时长和新候选全部原门另行记录，PR245 repairAttempts 保持原值。

PR252 首次 Research Web Checks run `40894321756` 收集到 7,381 个 node ID，但两个 worker 分别获分配 3,691/3,690 项后均未执行测试。目标pytest9.2.0/pluggy1.7.0私有复现定位到 `test_model_provider_upgrade.py` 把 `frozenset` `upgrade.ASSET_MODES` 直接传给参数化测试；父/worker三次收集的ID集合相同，但该函数23个ID的顺序受独立Python hash seed影响，导致有序分片校验拒绝worker。真实worker fixture还复现了exit1/JUnit0：pytest在collection mismatch返回后，worker序列化器因零case JUnit发生fallback并将诊断退出码记录为1。最小修复对测试参数排序，保留全部23项和严格的worker匹配门，不改变job/runner/timeout。失败artifact仍按安全策略不公开正文；同时worker result schema v3只增加phase、异常类和稳定code白名单。目标版本与缓存pytest9.1.1的23个实际用例均按20+3通过，helper合同41项按20/11/10通过；这些本机结果不代替新候选CI。原`40894321756`失败记录保留且未重跑。

共享恢复仅在原Checks Python步骤追加三项stdlib维护模块合同，无模型、厂商、runner/job或超时变更；新reader测试及转移/锁/盘点小闭包实测约6秒，原步骤预留30秒。Mac安装沿原公开流程，无新增依赖或他平台dispatch。发布前重查visibility与费用资格。

股票CSV导入只扩原Checks的Python合同名单与Mac Bootstrap同一步模块/资源核对，Node仍用原glob；不增job、runner、依赖、timeout或触发频率，不发Windows/Linux产品dispatch。实际Actions额度、同候选CI和发布仍按本治理核验，离线本机通过不替代远端。

PR244首候选Mac40464598312因app.mjs为266724字节超过262144健康读取上限而回滚；本机源入口原为262004字节。修复仅拆出报告UI操作模块并补实际字节预算回归，同一Mac静态清单增加一份文件；无新job/runner/依赖/timeout，不rerun旧候选，完整原三CI随正常repair重新绑定。

2026-10-27 报告生产 UI 复用现有 Checks JS 通配符，新增目录/路由/状态回归；Mac Bootstrap 原静态文件校验同一步新增两份文件，增量预留 10 秒，无新 job/runner/依赖或 timeout 变更。原 Constraints、Checks、同候选 Mac 干净安装门保持；真实模型、Wind/Office 和成稿验收不进入 CI，发布前实时核对 visibility/额度。

2026-10-28 owned CLS固定SDK一例及pack/method取消六矩阵在既有Mac Bootstrap安装后原步骤硬执行七例，generic Checks保留全部
compat Host参数/权限/取消，不以缺SDK自动skip。复用已构建pin与安装器Node24.19.0，CI临时venv只安装
原dev声明pytest/pytest-asyncio，不editable安装产品；installed app字节与原runtime distributions前后不变
为硬门。无新job/runner/timeout或产品依赖/锁变化，原artifact增加owner/JUnit/log/receipt与pip变更证据，
保留3天。单例本机现成环境约5秒，连Host模块12例51.90秒；原Mac步骤为dev工具下载与七个Native目标保守预留
180秒（同一步新增pack/method真实取消六矩阵，本机首轮93.74秒），真实CI耗时尚NOT_RUN，不从本机或旧epoch宣称通过。远端前仍核实时visibility/额度，禁止rerun旧SHA。

同批CI QUALITY修复仅将真实SetupWebInstaller接入，并前置最外层失败receipt；原Checks同一步登记四项
轻量实际构造/早期失败回归，本机0.38秒，预算增量预留1秒。不运行pip/SDK构建/服务/网络，不扩job、
runner或timeout；e919的错误类名与过晚receipt均有原版本真实子进程反例，不把静态AST通过称CI成功。

2026-10-27首批原Checks `40384650069`在1898.78秒完成Python，7212通过、1失败；失败为未限定平台的真实Mac HTML交付测试，不是预算超时。修复保留Mac真实交付及全部原断言，另增通用未验证交付／自认证质量拒绝反例；该反例本机约2.08秒，原步骤预留5秒。原Constraints字节码兼容修复扩展原已登记unittest，不新增job／runner／依赖／timeout，不取消或绕过产品门，不rerun旧候选。最终候选重新取得原三CI及Mac安装；发布前核对当前PUBLIC资格。

repair1的Checks `40440907774`完整Python7213通过／73条件跳过（1686.25秒），后续JS的10个失败均为MCP测试DOM缺既有页面容器。补齐fixture并新增一项inert回归，保留全部断言与原3个DSH源码条件skip；本机同CI通配符1225通过／0失败。修复不改workflow、job、runner、依赖或timeout，新断言预留原步骤1秒。本地闭包同步扩大到原完整JS通配符；下一最终候选走正常受管repair发布，不手动rerun旧run。

2026-10-27 场景首批仅向原 Research Web Checks Python 步骤登记六个新回归模块，Node 沿原`research_web*.test.mjs`通配符；Mac Bootstrap 原步骤补四个静态文件同源字节与后端／固定目录导入检查。无新 workflow、job、runner、依赖、timeout 或他平台产品 dispatch。新增回归在本机同闭包225项耗时124.44秒（含原用例），后续定点54项75.71秒、最终修复闭包123项97.90秒；原步骤增量保守预留180秒，实际 CI 另证，不删测试换预算。源模型、供应商和生产数据库不进入 CI；公开仓库资格在每次远端写入前复核，原三门／同候选 Mac 安装及额度硬门保持。

分钟K只在原Checks同一Python步骤追加test_asset_minute_k，JS沿原通配符；Mac Bootstrap原资源字节列表和模块import登记新分钟文件。无新增job/runner/依赖或timeout，保持既有45分钟原预算；合成近处93例约1秒，新增预算预留30秒。发布前实时核仓库visibility/额度，不rerun旧失败run、不从Mac dispatch其他平台。

候选0e4ceeb2的Checks40262625759在40m上限取消：Python7109通过/72原skip/117subtests（2201.70s），另47通过（0.89s）；JS1199通过/3原skip（20.80s），但step因总时限取消，末尾固定编辑引擎检查NOT_RUN。完整日志18446774B保留原失败归属；只把原同一ubuntu-latest job有界延长40→45分钟（增加5分钟），不新增job/runner/依赖/跳过或删除用例，不改变permissions/concurrency。约132s依赖安装+约37m Python已耗尽旧预算；新增分钟合同本地亚秒，不把超时伪称功能通过。新候选重跑原三CI/Mac安装，不rerun旧run，CI不调用实际供应商或模型。

分时初始候选在既有Checks登记test_asset_intraday.py并扩展test_datahub_cjpy.py；JS沿原通配符增加分钟图合同回归。无新job、runner、依赖或timeout，增量预留原步骤30秒，Mac Bootstrap原静态资源步骤追加两份分时模块字节校验与Python模块导入（预留10秒）；完整Router、原三CI与同候选Mac安装保持，实源与CI分离。

2026-10-25报价成交量单位修复扩展原test_datahub_cjpy模块11例（本地61例1.45秒），JS沿原通配符新增1例（本文件8例）。不新增job/runner/依赖/timeout，原Python步骤预留10秒；完整Router/原三CI及同候选Mac安装不变，远端操作前实时核对PUBLIC/额度。真实字典+隔离单证券取数与离线回归、CI、常驻验收分开记录，模型调用0。

PR240 候选 ecef 的 Checks40226600173 达40分钟上限取消；14.5MB完整日志显示Python仅57%且持续推进，无完整汇总。Mac40226753690/Constraints40226600281的通过保留原SHA归属。真实4项API profile显示目录880次保存/约1120万次JSON分片write为主要构造成本，模块扫描仅4次且缓存有效。本次仅优化原catalog.save为等字节单次写入，保留所有保存/同步/恢复语义，并在原步骤补登记6个字节及失败保全用例；不增job、runner、依赖或40分钟上限，不删用例/不rerun旧候选。新候选仍重新验证完整原三门及Mac安装。

2026-10-26 来源登记初始化窄修在原 Checks Python 步骤补登记完整 `test_api.py`，原 `test_resident.py` 扩展真实冷 Host 和来源生命周期；不新增 job、runner、依赖或改变 40 分钟上限。未登记前真实 API 有三个同根基线失败，不能靠模拟对象绿替代。修复后本机 resident/reader/活动/API 四模块 342 passed、747.32 秒，包含完整 API；现有步骤增量预留 750 秒，实际 CI 耗时另证，不能删除用例求绿。同候选 Mac 干净安装与通用两门保持，实际服务及模型未运行；发布前实时核对 public/额度，不从 Mac 派发其他平台产品 CI。

2026-10-25 Wind 恢复准备仅向原 Checks Python 步骤登记三个离线模块，保留全部原用例、job、runner、40 分钟上限与 concurrency；无新依赖、厂商或模型请求。前一源码相邻七模块本机 562 项约 7.91 秒，后续评审修补另行记录，增量预算预留 60 秒；同候选 macOS 干净安装与通用两门保持。仓库本轮 API 为 public，发布前再次核对；Windows 条件门由对应设备交接，不从 Mac dispatch，也不将源码准备或 CI 当成常驻恢复通过。

PR232的7c7015b5单job从18:59:09Z至19:29:26Z因达到30m0s被GitHub取消，annotation明确maximum execution time；head未更新，非并发替换。取消前仍在产生capability校验进度，无完整pytest汇总，不能标PASS或推断所有测试无失败。保留原全套Python/JS/Native测试与相同单一ubuntu-latest job、permissions和concurrency，预算明确从30增加至40分钟（有界增加10分钟），同步项目workflow约束；不新增job/runner、不rerun旧候选或删除/跳过用例。当前仓库PUBLIC标准runner；新提交与完整payload重新固定、独评及同候选原三CI/Mac证据仍必需，旧绿不复用。

真实Primary门顺序v2仍扩展原操作员测试矩阵，不新增job/runner/依赖或超时。实际b0e安全deferred后增加真实g.verify_primary/LegacyBinding参与的operate回归，身份与最终活动门均保留；新增预算预留原步骤90秒，最终本机/原三CI及同候选Mac安装分别记录。新head正常自动CI，不rerun旧候选，不从Mac派发Windows/Linux产品，正式剩余窗口1336秒不由源码任务重置。

PR231首候选a555的Checks真实3failed/6232passed/72skipped/117subtests，Python1426.47秒；完整job9.76MB留档，不是截断或日志容量失败。修复仅升级原历史模块夹具，不新增CI步骤/job/依赖或改超时；本机历史/quality/admission三模块100passed102.15秒，原3节点独立复跑约12秒。新commit自动重跑原三CI，禁止rerun旧候选；P8会完整纳入修复测试后固定，实际供应商/模型不进入CI。

本轮华安Native后继只扩展原test_model_provider_upgrade.py矩阵，不新增job、runner、依赖或超时；完整矩阵基线2285项116.85秒，修复后定点另列，不混称同一运行。增量预留原步骤90秒；与提交/等待领域原240秒预算分别记录。原三CI及同候选Mac安装、完整日志/checkout/tree门保留，统一窗口不启动模型/跟踪，他平台产品dispatch不由Mac发送。

2026-10-24周报准入修复向原Checks Python步骤增加test_report_weekly_admission.py与test_legacy_weekly_monitoring.py，原脚本scope/guard及Workflow UI测试模块复用；无新job/runner/timeout/依赖，预留现有步骤240秒（真实scope含macOS Seatbelt，Ubuntu不冒充此层）。原三CI及同候选Mac安装保留；Windows条件门按对应设备交接NOT_RUN，不从Mac dispatch。实际模型/取数不进入CI，最终耗时和完整日志另取证。

Wind行情条仅向既有JS通配符增加7项显示合同测试；本机完整JS1132通过3原skip，无新增job/runner/依赖/timeout。现有步骤增量预算10秒；同候选Mac Bootstrap因纯UI路径须按原workflow_dispatch明确ref执行一次，保留原通用两门与Mac安装。远端动作前实时核对PUBLIC/额度，不rerun、不从Mac派发Windows/Linux产品；本轮不更新常驻或运行模型。

2026-10-24资产V8只扩充现有升级测试矩阵和后台空闲反例，无新workflow/job/runner、依赖或timeout；1712项本机111.77秒为预备候选证据，现有步骤预算另预留90秒，最终候选重新绑定原三CI/Mac安装。发布前实时核对PUBLIC/额度，不从Mac派发Windows/Linux产品，不调用模型或厂商。

本次历史验收组合另向既有test_model_provider_upgrade矩阵纳入封闭升级模式，无新增job/runner/依赖/timeout，增量预留90秒，与历史功能60秒分别取本机耗时。产品P与操作员同一普通merge，最终三CI及Mac安装必须重新绑定完整组合树；旧产品或离线通过不能充当新候选CI。

2026-10-24华安历史验收只向原Research Web Checks同一Python步骤加入test_report_weekly_historical_acceptance.py，JS沿原research_web通配符；没有新job/runner/timeout/依赖。增量预留原步骤60秒，本机和最终CI耗时分别取证。原三门、同候选Mac干净安装/固定DSH/3081/8088/Doctor保留，不手工rerun或从Mac派发他平台产品，远端前仍实时核对仓库visibility/额度。

2026-10-23华安Native v2只扩展原操作员测试矩阵，无新workflow/job/runner/依赖/timeout；预留原步骤90秒，最终耗时另取证。PR208的4594项及PR209成功只属各自候选，不替代v2原三CI和Mac干净安装。远端操作前实时核对公开仓库资格；不rerun或从Mac派发他平台产品。

2026-10-23华安Native固定配置复用原三CI及Mac Bootstrap自动路径触发，原操作员测试矩阵增加ETF模式，无新workflow/job/runner/依赖/timeout。本机五文件1745项360.53秒，新增矩阵预算预留90秒；同候选通用门与Mac安装仍必需。实时PUBLIC；最近五个成功Checks 39943827410/39941890981/39939839047/39937435254/39937002051，创建至更新766/846/957/1071/1068秒，仅墙钟观察。不手工rerun或从Mac dispatch Windows/Linux产品；源码资格不认证部署、供应商、真实模型或正式稿。

2026-10-23今日发现仅向既有Research Web Checks同一Python步骤增加test_discovery.py/test_discovery_tracking.py/test_discovery_routes.py，JS沿原research_web通配符；Mac Bootstrap原静态资源下载/比较名单加入discovery.mjs/css。没有新增workflow/job/runner/timeout、依赖或Windows/Linux产品dispatch。只读GitHub API本轮实测PUBLIC、private=false；最近5个成功run39924505221/39924505261/39921528192/39921528177/39920692078创建至结束65/505/68/985/56秒，均值335.8秒，仅为预算快照。手动合同16例本机0.39秒、此前DataHub/Store/Hot闭包110例8.37秒为阶段证据；新增三模块预留现有步骤30秒，最终完整候选时长由主任务实测回填，不将本机或旧CI认证为新候选PASS。后续发布前仍实时核对visibility/额度；真实模型、生产计划与常驻部署未运行，不产生这些验收声明。
2026-10-23档案候选仅扩充原Checks Python清单的9个档案/MCP模块和Mac Bootstrap的4个静态资源同源字节核对，不增job、runner、依赖或其他平台dispatch。实时API确认PUBLIC，近期成功run为39935144625、39934720506、39934720479、39934720463、39933236627（创建至结束约53/322/64/684/527秒）。新增组合266例本机41.33秒，既有JS1075通过/3原skip为6.54秒；定点新增预算预留90秒，Mac静态核对预留15秒。保留原通用CI与同候选Mac干净安装，免费目录估价不授权真实MCP或模型调用。


2026-10-23华安经济字段只向原 Checks Python 步骤追加 `test_report_weekly_economic_fields.py`，Provider 原模块补原件字段保全反例；无新 job、runner、依赖、timeout 或供应商调用。独立32例加 Provider180例联合212项28.97秒，预留额外30秒；原历史／API／质量门与同候选 Mac 安装均保留。当前 PUBLIC，最近五个成功 Checks 39935144499/39934720463/39933193220/39932880510/39926802740，创建至更新954/684/968/970/985秒，仅墙钟观察。原 a489 三门成功、新 f58 三门结果分别归属各自旧树；经济字段新修复必须重新绑定最终候选，不以原件重放或旧 CI 认证正式稿。

SPDR 四项快照只向原 Research Web Checks 的同一 Python 步骤添加 test_datahub_spdr 和 test_spdr_warehouse_integration，
没有新 job、runner、timeout 或依赖；99+19 项定点合成检查本机不足1秒，预留原步骤15秒。
真实公开 HTTP 和临时 PostgreSQL 仅本机有界执行，不调用模型。保留原三 CI、同候选 macos-14 安装及完整 Router；
远端操作前实时核对 visibility/额度，不手工 rerun，不从 Mac dispatch Windows/Linux 产品 workflow。


2026-10-23终端v2只向原Checks Python步骤加入test_market_indices/test_market_terminal，JS沿原通配符；Mac安装名单增加market-terminal.mjs，原job/runner/timeout/依赖与条件不变。当前公开仓库资格由操作前实时核验。新增离线闭包约1秒，预留原步骤30秒；公开源不进入CI，不触发真实模型或付费数据。
2026-10-23构建器对账只向现有Research Web Checks同一pytest步骤加入test_builder_reconcile／test_iteration_resources／test_docker_resources；不增workflow/job/runner/timeout。44项及9subtests的本机10.14秒为阶段证据，完整候选另测并保留原三CI／macos-14安装门。只读API当前PUBLIC；真实Docker恢复另验，无模型或业务数据操作。

2026-10-23剩余来源验证与宏观研究仓沿用原Project Constraints、Research Web Checks和同候选Mac Bootstrap。仅向既有Python清单加入test_datahub_official_numeric.py；中国宏观、资金流与外部封包反例扩展既有模块，不新增job、runner、依赖或timeout。只读API核验仓库PUBLIC；最近五个成功run39862338057/39862338001/39860024415/39859994006/39859993855创建至结束63/732/591/53/821秒，均值452秒；这属于预算参考，远端动作前仍须实时复查。定点新增回归约数秒，预留现有步骤30秒，完整Router与全部原门不变。真实免费样例及socket-only临时PostgreSQL仅本机有界执行，CI不连接厂商、凭据、模型或正式数据库；不把跳过或旧候选结果认证为最终候选。Windows/Linux产品验收交接对应设备，本轮不部署、不改现有服务或外盘。

2026-10-23市场限价/昨日/历史只扩展现有test_market_provider/service和test_model_provider_upgrade，JS沿原research_web通配符；不新增workflow/job/runner/超时或项目依赖，不手工rerun。任务开始只读API为PUBLIC；原Project Constraints/Research Web Checks及同候选macos-14安装仍必需，Mac不触发Windows/Linux产品dispatch。产品78项Python与34项JS、操作员868项43.50秒为本机阶段结果，不代替最终候选CI；新增定点预算60秒，实际时长另留日志。真实源/部署/认证页面独立验收，无模型或厂商私有调用。

2026-10-23资产筹码与精炼布局复用原三项CI，不增job/runner/依赖或超时。GitHub实时PUBLIC；最近五个成功run为39889555161、39888825843、39888825844、39887171955、39887171898。既有Checks增加test_asset_chip_inputs模块，JS沿原通配符；Mac安装同一步追加四个本地静态文件逐字节验收。定点Python约16秒、资产JS约2秒，新输入模拟覆盖不连接厂商/模型，增量预算30秒。完整changed-set Router及同候选macos-14门保留；Mac不派其他平台产品workflow，真实CJPY/已登录私网浏览器/常驻保全另留证。

2026-10-23公开indices仓库桥仅向原Research Web Checks的同一pytest步骤追加test_market_reader.py和test_market_reader_live_postgres.py；原job、runner、timeout、依赖、条件和全部平台门不变。无显式RWB_MARKET_STORE_LIVE_PG=1时真实PG测试保持skip，不能认证CI PostgreSQL已通过。本机定点闭包128例4.30秒，新增模块预留15秒；远端visibility/额度仍由root发布前实时复查，本次实现者不push/dispatch/rerun，也不调用厂商或模型。

主线PR188推进后，旧a114候选三CI全PASS保持原候选归属，不能作为新组合候选PASS。当前用户已批准组合验收后将已合并锁定baostock0.9.4／psycopg3.3.6一起部署到常驻，数据库不启用／不迁移、外盘不改；此前隔离授权记录不冒充这次授权。root沿原三CI／同候选Mac安装正常重绑，不手工rerun、不加job／runner或削减门；下述PUBLIC／耗时均为历史快照，远端动作前仍实时核对。

PR187资产v5索引修复的Project Constraints run39794625674因模块文档覆盖和meaningful structure review缺失失败，原失败日志保留。补齐文档后沿同PR正常修补发布并等待原三CI／同候选Mac Bootstrap，不手工rerun、不新增job／runner／依赖或削减门。769＋112本机及173项独评属于各自源候选证据，不转写为新CI通过；当前visibility／额度仍由root在远端操作前实时核验，本次文档任务不触发Actions或部署。

2026-10-22资产交互v5部署profile继续原三项CI与同候选Mac干净安装，不增加job／runner／重试／依赖或跨平台dispatch。PR185产品已合并9bc4的既有三CI仅证明该产品树；v5操作员最终提交须重新绑定原门。是否可发布仍由主任务在操作前实时核对visibility和额度，本次文档任务未触发Actions、厂商、模型或部署。

研究仓整合发布前复查仍为PUBLIC/private=false。最近五个成功run39773521066/39770017740/39770017733/39770017811/39769201813创建至结束67/69/632/868/69秒，均值341秒；此前隔离任务已授权的psycopg/BaoStock锁安装走既有Mac Bootstrap，无新job/runner/平台dispatch。整合专项582例本机53.53秒含真实临时PG；CI不启用真实厂商或PG门，不把条件跳过当真实库通过。新数值/健康/诊断/修订测试沿同一步骤，额外有界预算预留60秒，仍使用现有30分钟Checks上限。私有周报与市场链路旧门全部保留。

PR183华安周报首轮head8e55a9d16：Constraints39753565870通过；Mac Bootstrap39753565874通过（job543秒，含排队run1147秒）；Checks39753565971在job647秒失败，原因为旧测试的宿主/系统钥匙串假设与缺失市场见证。修补仅三份测试，保留生产拒绝边界；本机报告84例、resident53例及受控headless集成24例通过。继续同PR正常修补发布并重新绑定同候选原三门，不手工rerun、不增加job/runner/timeout/依赖，不从Mac触发Windows/Linux产品dispatch。当前只读API仍PUBLIC；先前Mac通过仅认证旧候选，真实Wind/模型/成稿及试点运营保持独立未验状态。

研究仓/DataHub基座扩展既有Checks定点测试，无新workflow/job/runner/timeout或真实模型调用。2026-10-22只读API确认PUBLIC/private=false；最近5个成功run39748915262/39748915221/39748915311/39747463670/39747463537创建至结束72/572/554/63/494秒，平均351秒。新增离线回归本机核心253例12.13秒，预留现有步骤30秒；真实临时PG仅本机显式开启，CI缺PG保留条件跳过，不冒充真实数据库验收。psycopg与BaoStock依赖已单独授权隔离安装，Mac Bootstrap继续验证干净锁安装及原健康/Doctor；不触发Windows/Linux产品dispatch。

2026-10-22资产交互v5部署profile继续原三项CI与同候选Mac干净安装，不增加job／runner／重试／依赖或跨平台dispatch。PR185产品已合并9bc4的既有三CI仅证明该产品树；v5操作员最终提交须重新绑定原门。是否可发布仍由主任务在操作前实时核对visibility和额度，本次文档任务未触发Actions、厂商、模型或部署。

2026-10-22 资产交互与数据给既有Checks Python步骤追加四个测试模块，并在原Mac Bootstrap静态名单补asset-search.mjs，不新增job／runner／条件／依赖或手动重试。最终候选仍须原Project Constraints、Research Web Checks与同候选Mac Bootstrap；是否可push／dispatch继续按操作前实时仓库visibility及额度规则核验，不沿用此页历史PUBLIC快照。局部fixtures／114项后端仅是本机阶段证据，不能回填CI通过；本次文档／清单操作没有触发远端Actions、模型或供应商调用。

2026-10-22 Wind v4封闭部署profile只扩展原test_model_provider_upgrade定点，沿既有Project Constraints、Research Web Checks和macOS Bootstrap，不新增workflow/job/runner/timeout/依赖。先前只读API为PUBLIC/private=false，最近5成功run39730343750/39725433303/39725433385/39725433371/39724266491墙钟64/56/562/409/643秒，均值346.8秒，证据留logs/wind-v4-docs。现产品PR180已真实合并为`9b436613aad9136f4959c992c89dd72fc7354ed5`，产品三CI39730343750/39730343679/39730452006均PASS；其中Mac手动候选checkout654fa6、581秒，不冒充v4工具最终CI。新增局部本机预算预留15秒，v4最终资格仍由实际门证明；不手动rerun、派他平台产品任务或调用模型/厂商。

2026-10-22 华安ETF周报只向现有Checks的Python清单登记新周报/DataHub API合同和原报告工作流、渲染、服务生命周期回归；JS仍使用原research_web通配清单。没有新增workflow/job/runner/超时/产品依赖或模型、厂商请求；原锁提取步骤一并固定已声明openpyxl/et-xmlfile，避免依赖全局或传递安装。只读GitHub API当前PUBLIC、private=false；最近5成功run为39745539953（Constraints，63秒）、39739694150（Checks，568秒）、39739694134（Constraints，69秒）、39737465005（Bootstrap，562秒）、39737424356（Checks，627秒），均为创建至结束墙钟，均值377.8秒；最近5成功Mac Bootstrap为39737465005/39734647949/39734601549/39733246001/39730452006，562/557/466/425/585秒，均值519秒。证据留`logs/weekly-docs/repository.json`、`recent-success-runs.json`及`bootstrap-success-runs.json`，不认证本候选CI。离线生产链与质量回归118例本机76.08秒、数据/API回归99例20.18秒；两组有交集，不相加估算，新增清单预留180秒并由实际Checks回填。保留同候选Mac干净安装、固定DSH、3081/8088和Doctor；原生沙箱例只在macOS本机验证，Ubuntu条件跳过不能替代。本任务不从Mac发起Windows/Linux产品dispatch，真实Wind/Office、模型、成稿逐页与三周观察另验，日程仍须真实手动完整定稿后启用。

2026-10-22 Wind启动保全热修复只扩充现有test_store回归，沿原Project Constraints、Research Web Checks及Mac Bootstrap，不增workflow/job/runner/timeout/依赖。只读API当前PUBLIC/private=false；最近5成功run39725433303（Constraints，56秒）、39725433385（Bootstrap，562秒）、39725433371（Checks，409秒）、39724266491（Bootstrap，643秒）、39724188738（Constraints，64秒），为创建至结束墙钟，均值346.8秒。证据留`logs/wind-startup-preservation-docs/repository.json`与`recent-success-runs.json`；旧profile/基线成功不认证此热修复。新增定点本机预留15秒，实际回归及同候选Mac安装门由本轮证据回填；不触发Windows/Linux产品dispatch，不执行新模型/厂商调用。真实恢复/fenced与部署状态另验，不能以CI成功替代。

2026-10-22 Wind工作区v3部署profile只扩展原`test_model_provider_upgrade.py`定点回归，沿Project Constraints、Research Web Checks及macOS Bootstrap原三门；本轮不改workflow/job/runner/timeout/依赖，不执行手动rerun或他平台产品dispatch。只读API当前PUBLIC、private=false，最近5个成功run为39721709695（Constraints，50秒）、39720391774（Bootstrap，509秒）、39720391600（Constraints，63秒）、39720391522（Checks，419秒）、39717416229（Constraints，73秒），均为创建至结束墙钟，均值222.8秒。证据留`logs/wind-workspace-deploy-docs/repository.json`与`recent-success-runs.json`；这些是先前产品/基线成功run，不冒充本profile候选CI。新profile参数化回归预留本机15秒并由实际测试回填，同候选Mac干净安装/固定DSH/3081/8088/doctor保持。没有新增模型或厂商调用，Windows/Linux产品验收仍由对应真机承担。

Wind资产工作区首轮PR177：Constraints39717416229通过（71秒），Mac Bootstrap39717416234通过（599秒）；Checks39717416265在454秒失败，1716通过、11条件跳过，唯一失败为新纳入的目录测试默认依赖Ubuntu不存在的系统钥匙串。只给该测试注入现有内存后端并保留拒绝系统后端的回归，同时修正旧10条快照首次向左加载的前端接线。沿原PR正常补丁发布，不手动rerun、不加job/runner/依赖或超时；新候选重新绑定原三门，不复用旧Mac通过为新SHA。当前API仍为PUBLIC。

2026-10-22 Wind工作区实时只读GitHub API核验仓库PUBLIC、private=false。最近5个成功run为39648735990（Bootstrap，693秒）、39648736129（Checks，561秒）、39648735965（Constraints，67秒）、39646992391（Constraints，66秒）、39646992444（Bootstrap，423秒），创建至结束均值362秒；这是既有基线成功记录，不认证本次候选。证据留`logs/wind-docs/repository.json`与`recent-success-runs.json`。本次只给现存Checks加入test_asset_history及原datahub/catalog/cjpy/broker四模块，不增job/runner/超时/依赖；本机history＋DataHub86例12.68秒、空闲359例9.21秒为阶段计时，预留新增步骤60秒。保留同候选macos-14干净安装/固定DSH/3081/8088/doctor和通用仓库门，Mac不触发Windows/Linux产品dispatch；没有新增模型调用或厂商调用授权。

2026-10-22全市场概览只在既有Research Web Checks Python步骤加入test_market_provider与test_market_service，JS沿原通配符；无新增job、runner、依赖或超时，CI不访问公开行情或模型。当前API实查visibility=public；最近五个成功run39717416229/39717416234/39648735990/39648736129/39648735965创建至更新约73/602/693/561/67秒，含排队，非job执行时长。新增定点43项本地约0.6秒，仍预留30秒。同候选Mac Bootstrap沿原安装流程，不从Mac派发Windows/Linux产品workflow；真实源与认证浏览器不由CI夹具替代。

2026-10-22资产观察v2封闭部署profile只扩充原已注册的 `test_model_provider_upgrade.py`，沿现有Project Constraints、Research Web Checks和macOS Bootstrap，不新增workflow、job、runner、依赖或超时。当前API为PUBLIC；最近五个成功job119375810943/119370248735/119366403735/119366403997/119313810314，实际62/310/61/594/60秒。新增v2固定范围、保全和恢复参数化本机预算预留15秒；无模型或厂商请求进入CI，其他平台产品验收仍由对应真机交接，Mac不派Windows/Linux产品workflow。实际常驻切换与数据保全另留私有回执。

2026-10-22资产摘要/来源汇总/透明主题沿既有Checks通配符和macOS Bootstrap，无新job、runner、依赖或超时。当前API为public；最近五个成功job为119313810314/119313811473/119313810997/119305921718/119305911865，分别60/490/570/52/506秒。本机新增投影与主题回归预留60秒，浏览器及已授权CJPY冻结读回仅本机执行；无模型/厂商调用进入CI。后续封闭联合升级profile以单独源码候选交付，仍保留原三门和平台归属，不从Mac派发Windows/Linux产品CI。

2026-10-21 AlphaFoundry指标完整迁移沿原Checks、Project Constraints与macOS Bootstrap；不新增job/runner或延长超时。实时API为PUBLIC，最近五个成功job：39599120648约61秒、39599120520约459秒、39599120755约559秒、39597717254约512秒、39597717260约508秒。用户独立批准的ECharts5.5.0/Chart.js4.4.7作为约1.24MB本地静态库入包，不在CI下载或运行模型/厂商；库及许可/NOTICE增加到同一步安装HTTP逐字节核验。后端增加13项合同，JS增加原公式/筹码黄金值、原版完整指标与库完整性用例，原步骤预留60秒；浏览器原版对照及真实CJPY仅本机执行。保留全部既有门与其他平台NOT_RUN边界。

资产部署日志时限修正只改本机操作员读取CI日志的30→120秒预算，不改workflow/job/runner或CI超时。现场2.31MB日志两次下载47/49秒；最新通过job为39593049872 Constraints约65秒、39593049838 Checks约506秒、39593049804 Mac约481秒。原两个测试模块新增5项负例与边界合同，预留5秒，继续原三门，无新依赖、模型或厂商请求；仓库实时PUBLIC，原修补和失败证据保留。

2026-10-21资产观察部署合同只在原已注册的test_model_provider_upgrade模块扩充回归，不改workflow、job、runner、依赖或30分钟上限。实时API为PUBLIC；最近五个成功job 39585598825/39585598934/39585598799/39584304488/39584303971实际耗时471/489/61/501/58秒。新增65项本机整184项约4秒，预留15秒；同候选Mac安装沿原Bootstrap。现场大索引及FIFO读取修正后按原PR的受管repair重跑同三门，保留旧运行与修补计数。Windows/Linux产品不从Mac派发，无模型或厂商请求进入CI。

资产观察合入已审PR169后继承主线的30分钟Checks上限，本任务不另调超时。原位基线恢复增加5个Git安全回归，沿既有Project Constraints同一步骤执行，无新job/runner/依赖；真实主线前进与CI修补配额解耦，但所有旧计数保留，禁止同基线绕过重试限制。新合并候选重新经过原三个CI作业。

资产观察第二候选综合 Python 在309.41秒完成，1274 PASS/11 SKIP/17 FAIL均定位到两处Wind合同测试替换了已不用的依赖检查函数；只修夹具的真实边界，保留原Broker/Provider链路及全部断言。修复仍复用原PR和三个job，不安装厂商SDK、不加runner或延长超时，旧失败记录保留。

资产观察首轮综合 CI 39575611151 在 20 分钟上限取消；同候选 macOS Bootstrap 与 Project Constraints 已成功。根因证据为目录初始化重复扫描 Python 模块元数据（本机 18 次，CI 慢段约 765 秒）；本轮修复为单次初始化快照，并向原 Python 步骤增加一个失效边界回归。不删测试、不延长超时、不增加 job/runner/依赖或模型调用；修复候选按原 PR 自动触发，旧失败保留。天软真实取数只在已授权本机完成，CI 保持无厂商凭据。

2026-10-21完整Checks两次在Python全部通过后于JS尾段触及20分钟上限（39563022655首次、39569274275）。不删测试、不拆出绕门或新增job，原标准Ubuntu job时限改30分钟以容纳安装和完整回归的真实波动；原测试、runner、concurrency、Mac门及跨平台边界保持。
最新五个成功job为39563022655第2次/39561464800第2次/39558749888/39557934305/39549167378，实际job耗时1036/838/1043/1152/852秒（按各次jobs时间，非含重跑等待的run总墙钟）。当前API为PUBLIC、标准runner；30分钟为有界余量，无新依赖、模型或付费源。此前20分钟记录作为历史保留。

2026-10-21 导航常驻交付仅向既有 `test_model_provider_upgrade.py` 增加9个精确范围正反例，108项本机0.61秒，新增预留2秒；Checks原步骤自动覆盖，无新增job/runner/依赖或模型调用。实时PUBLIC，最近五个成功run为39569274255/39566005247/39563022513/39563022538/39563022655，创建至结束约56/64/46/574/2371秒，最后一项含重试等待，单attempt仍保留既有20分钟上限。Mac Bootstrap沿同候选原流程，Windows/Linux产品不由Mac dispatch。实际常驻切换获本轮用户明确授权，空闲、恢复和保全单独留证。

2026-10-21 业务导航重分组复用原 Project Constraints、Research Web Checks 与 macOS Bootstrap，不新增 job、runner、依赖或模型调用。实时 API 核对 PUBLIC；最近五次成功 run 为39550643254/39549200559/39549167378/39549167422/39547002880，创建至结束约65/562/856/62/445秒。原Web Checks已覆盖 research_web JS 通配符；本轮浏览器夹具只在本机运行。UI路径不自动选择Bootstrap，故按本轮用户明确要求在已发布精确候选上手动运行现有macOS安装流程，核对checkout与3081/8088健康及Doctor。不从Mac触发Windows/Linux产品CI，常驻部署另行授权。

2026-10-21 资产观察仅在原 Research Web Checks Python 步骤加入 `test_asset_workspace.py`、`test_datahub_wind.py`，JS 沿既有 `research_web*.test.mjs`；不新增 job、runner、依赖或真实厂商/模型调用。当前 API 已核验 PUBLIC；最近五个成功 run 39563022513/39563022538/39561481955/39561464796/39560282285 创建至结束约 46/574/655/64/565 秒。新增后端最终 100 项本机复验 14.88 秒（先前负载下 97 项为 57.30 秒），仍预留 90 秒，保留原 20 分钟上限、concurrency 和同候选 Mac Bootstrap；Mac 不发送 Windows/Linux 产品 dispatch。

2026-10-21 模型服务商联合升级只在既有 Checks Python 步骤增加定点模块，不增 job/runner/依赖。
实时 GitHub API 为 PUBLIC；最近五次成功 Checks 39549167378/39547002831/39545069609/39544089870/39542777784
创建至结束约 856/1163/1197/858/830 秒。新增 99 项本机约 0.65 秒，预留 10 秒；Mac Bootstrap
沿用精确 SHA 的原安装流程，不从 Mac dispatch Windows/Linux 产品任务。

2026-10-21模型服务多连接只向原Checks Python步骤增加test_model_profiles.py，JS沿既有research_web通配符；不新增job/runner/依赖。当前API核验PUBLIC；最近五成功39531660218/39531626724/39519102659/39519102685/39519102794创建到结束约422/55/513/906/65秒。新增隔离模块16项本机约160秒、预留180秒，保留原20分钟超时及同候选Mac Bootstrap；Mac不触发Windows/Linux产品任务，无真实模型调用。

2026-10-21 静态升级工具修复复用 Research Web Checks 原 test_gateway_upgrade.py 与原 macOS Bootstrap，不加 job/runner/依赖或模型调用。实时 PUBLIC；最近五次成功 run 为39536389107/39536343972/39536343791/39535496983/39535497053，创建至结束约661/55/565/64/892秒。新增 helper 同blob、候选保护及六阶段冻结恢复回归在现存环境约19秒，预留30秒；既有超时及Windows/Linux产品dispatch边界不变。真实常驻升级和UI保全另行取证。

2026-10-20自由分析绑定修复向既有Research Web Checks Python步骤加入test_bound_analysis.py，JS复用原FinGPT/UI/tool清单；无新增job、runner或依赖。实时PUBLIC，最近五个成功run39406594559/39406594481/39404684360/39404572910/39404572884约81/873/629/61/868秒；新离线模块42项本机1.07秒，预留20秒。保留同候选Mac Bootstrap及现有超时，不从Mac触发Windows/Linux产品CI；真实Flash仅新增一次另记质量和usage。

2026-10-20系统报告成功/恢复路径复用Research Web Checks同一Python步骤，加入test_report_calculations/formats/system_flow；无新job/runner/依赖。实时PUBLIC；最近五次成功39368667046/39367566728/39366768433/39365305563/39361742325约561/564/532/770/504秒。新增三模块本机约1秒，含原revision组合113例2.80秒，预留20秒。Mac安装沿同候选原Bootstrap，Windows/Linux产品不由Mac dispatch。原题Flash仅一次，真实质量和usage另记。

恢复就绪性只在原Mac Bootstrap环境step增加临时子进程与1.1 MB临时journal探针（预计不足1秒），通用Checks复用原网关回归文件。无新job/runner/依赖或其他平台dispatch；PR152三标准runner成功后保持PUBLIC，真实研究模型不调用。

网关Python映像修复仅给既有macOS Bootstrap环境步骤增加一个stdlib只读进程映像断言，预计不足1秒；Checks复用原网关回归文件，无新增job/runner/依赖或他平台产品dispatch。PUBLIC/标准runner在PR151三项成功后重新核验。

网关安全事务本轮只给原 Research Web Checks Python 清单增加 test_gateway_upgrade.py，预计新增不足20秒；无新job/runner/依赖/Windows或Linux产品dispatch。沿原Mac Bootstrap核对干净安装，真实停机与恢复由Mac mini本机另证。发布前重新核对PUBLIC与当前标准runner能启动。

2026-10-20 来源/声明/版本修复只向既有 Research Web Checks Python 步骤新增 test_fingpt_evidence_contract.py，JS 复用原 UI/fusion。实时 PUBLIC；最近五次成功39360079476/39360079251/39360079204/39357592462/39357592409约467/805/68/428/55秒；定点预计不足2秒、预留20秒。无新job/runner/依赖或Windows/Linux产品dispatch，Mac Bootstrap沿原入口，真实Flash仅一次另记usage与质量。

业务报告指令一致性本轮新增数值/纯引文/普通资料三条分流Python回归、一个真实FOMC Summary负例及两条原生补查JS回归，沿现有Research Web Checks清单与Mac Bootstrap，不加job/runner/模型循环。2026-10-20 API核对仓库public；最近五次成功Checks为39353126136/39238995582/39237621559/39230251649/39228257055（创建至结束约686/493/505/685/666秒）。最终三条分流用例本机13.35秒；付费并发与临时凭据不由CI或本回执授权。

2026-10-20数字与最终链接回归只向既有Research Web Checks Python步骤增加两个定点模块，JS复用原UI测试；无新job/runner/依赖。仓库实时PUBLIC；同候选macOS Bootstrap按原workflow_dispatch从Mac执行，保留精确head/checkout证明，不触发Windows/Linux产品任务。真实Flash同题仅一次，单独记录usage与质量。最近5个成功run为39354395015/39353126136/39238995582/39237621559/39230251649，创建至结束520/686/493/505/685秒；新定点约1秒，预留20秒。

2026-10-19正文与版本绑定回归只向既有 Research Web Checks Python 步骤加入两个定点文件，无新依赖/job/runner或跨平台 dispatch。实时 PUBLIC；最近五个成功 run 39207620402/39206680559/39205978082/39156583067/39155701211，创建至结束575/526/623/580/575秒。新增定点测试本机约2秒，预留20秒；保持原20分钟与同候选Mac安装门。真实 Flash 复测单独留存实际调用和质量状态。

2026-10-19实际业务证据规范化仅向Research Web Checks既有Python步骤加入test_research_business_evidence.py；无新依赖/job/runner或付费模型调用。实时PUBLIC；最近五次成功run39145940523/39093595410/39092944306/39089784399/39089059111创建至结束574/447/586/578/564秒，均值549.8秒。新定点测试本机不足1秒，预留20秒；保留原20分钟、concurrency和同候选Mac Bootstrap，不发送Windows/Linux产品dispatch。

2026-10-18原生报告修订：test_report_revision.py 加入既有 Research Web Checks Python 步骤，不新增 job、runner 或依赖。当前 PUBLIC；最近五次成功39052893314/39052053211/39046323748/39045609664/39044959112，创建至结束533/637/540/521/523秒，均值550.8秒；新增定点模块本机约0.6秒，预留5秒。Ubuntu仅跳过真实macOS内核例，该例由本机实测，候选安装另经原macOS Bootstrap；不发送Windows/Linux产品验收。

常驻附接回归仅向既有 Research Web Checks Python 步骤增加 test_multiuser_resident.py，无新 job、runner、依赖或 Windows/Linux dispatch。2026-10-17核验仓库 public；最近五个成功 run：39003657366、39002959434、38888413591、38887241312、38886120274（约402/446/404/486/519秒）。

AI资讯零调用测试沿用既有Research Web Checks，固定Node24.19验证原引擎；不新增workflow/job/模型或付费源请求。macOS Bootstrap安装固定锁依赖但不创建数据库；模型与生产切换单独授权。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

Git主线推进后的原位恢复不触发新workflow或runner；新安全回归沿现有Project Constraints执行。恢复清空旧候选CI/评审资格，必须对最终候选重验；macOS Bootstrap的手动触发及预算门保持。

FinGPT 质量门离线回归进入既有 Research Web Checks Python job；JS 延用 research_web*.test.mjs 清单，仍只有既有标准 runner，不新增 job、Docker/Windows dispatch 或模型费用。Mac 安装沿原 Bootstrap 验证，其他平台交接保持独立。

固定 DSH 搜索升级沿用既有 macOS Bootstrap，只在原生空搜索冒烟中核对 unavailable_count=0；不新增 job、runner 或 Windows/Linux 产品 dispatch。通用检查继续使用既有清单。

resident只读轮询GitHub，不创建workflow或runner。新增resident离线安全用例复用既有Research Web
Checks标准Ubuntu job；macOS安装验证仍用原Bootstrap，不新增Windows/Linux产品dispatch或模型成本。

Claw原生正文搜索的轻量HTTP/协议回归加入既有Research Web Checks Python清单，不新增job、runner或重试。2026-10-15最近五次成功run为38710196645/38708612897/38698113287/38696606443/38692832055，创建至结束约221/232/241/247/236秒；早期搜索回归29项与协议合跑110项本机7.73秒，不将完整API长套件扩入CI。当前仓库public，仍保持原concurrency、超时与平台dispatch边界。

迭代资源收尾的纯stdlib安全测试复用Project Constraints现有标准Ubuntu job，JS身份修补回归复用同一Git safety步骤，不新增workflow或Docker/Windows dispatch。真实受管GC仅在Mac Docker Desktop本机执行并保留证据；CI不访问宿主卷、服务或模型。现有10分钟job上限、concurrency及public/private额度门保持。

Hot 安装器变更进入既有 Mac Bootstrap；该 job 使用 Node 24.19.0，并只验证安装后的
Hot 生产依赖导入，不启动数据库或付费模型。Windows/Linux 产品 dispatch 仍由对应
真机负责，Mac 任务不借新增 Hot 检查扩大它们的自动触发面。

验收预算模块及私有桥接由专属账本/launcher/guard测试进入原验证路由；不新增自动 Docker、Windows 或桌面 dispatch。当前政策过期且不执行模型请求，费用字段不能视为当前报价。

用户已于 2026-10-07 重新开启阶段二、三和跨平台范围。当前宿主按平台职责完成本机验收；Windows/Linux 由对应设备对 exact SHA 接手，缺失保持 NOT_RUN。Ubuntu 通用 CI 继续执行。


本页是 ResearchWorkbench 的 Actions 用量、触发路由和证据保留权威规则。仓库当前为 public；GitHub 官方规则说明，公开仓库使用标准 GitHub-hosted runner 不消耗付费分钟。仓库仍不配置付款方式或付费超额预算，也不使用 self-hosted runner。若仓库以后改回 private、使用 larger runner 或出现其他计费面，立即恢复下述额度状态门。[GitHub Actions 计费规则](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

## 状态门

GitHub Free 的私有仓库每个计费周期共享 2,000 分钟；这不是当前 public 仓库标准 runner 的计费上限。为了控制排队时间、失败重跑和未来转回 private 的风险，内部仍采用保守权重：Linux `1`、Windows `2`、macOS `11`。

| 状态 | 条件 | 允许的远端动作 |
| --- | --- | --- |
| public-standard | public 仓库且只用标准 GitHub-hosted runner | 按路径路由运行自动门禁；仍记录实际耗时 |
| normal | 使用量低于 50% | 按路径路由运行自动门禁 |
| watch | 50%–69% | 检查重复运行和最近 5 次耗时 |
| constrained | 70%–84% | 非必要跨平台验证改为手动 |
| critical | 85%–94% | 只运行阻断发布的原生门禁 |
| frozen | ≥95% 或 billing-blocked | 禁止 push、merge、tag、rerun、dispatch、publish 和 cleanup |

`normal` 至 `frozen` 的百分比阈值只适用于 private／billable 状态。`frozen` 期间允许本地只读、本地编辑、本地测试、本地提交和隔离 workspace。恢复条件是当前 Billing 页面或 API 明确显示新周期额度已重置，或 GitHub API 明确证明仓库已变为 public 且当前标准 runner run 能正常启动；预计日期、邮件或旧截图都不是恢复证据。安全紧急修复也需要用户重新明确授权。

## 月度分配

- 50%：Ubuntu 日常测试、文档和项目约束。
- 25%：必要的 macOS／Windows 安装及平台合同。
- 25%：发布、修复、失败重跑和不可预期储备。

准备任何原生平台 workflow 前，记录最近 5 次成功运行的实际平台耗时，并使用上述权重估算。达到下一阈值后立即应用更严格状态，不以“本次应该很快”为例外。

## Workflow 路由

| 改动 | 自动门禁 / Windows 验证责任 | 不应触发 |
| --- | --- | --- |
| 文档、归档、报告 | Project Constraints（Ubuntu）及 Research Web Checks 的 PR 路由；`master` push 执行全量 | 普通文档不触发 Bootstrap、Windows、Desktop、Tabbit |
| 普通 Research Web／CLI | Research Web Checks（Ubuntu） | Bootstrap、Desktop；非 Windows 专属时不跑 Windows Verify |
| 共享安装器、Web 锁、固定 DSH/CJPY、跨平台 runtime/服务装配 | 自动 Research Web Checks + Bootstrap；Windows 真机对 exact SHA dispatch Windows Verify | Desktop |
| macOS shell launcher | Research Web Checks + Bootstrap | Windows、Desktop |
| Windows launcher、路径、认证文件、本机集成、编码/进程/服务管理 | 自动 Research Web Checks；Windows 真机对 exact SHA dispatch Windows Verify | Bootstrap、Desktop |
| Docker 打包、共享运行时契约/控制器、容器认证与凭据边界 | Linux 真机对 exact SHA dispatch Research Web Docker（Ubuntu，amd64/arm64）；共享 Native 合同仍进入 Bootstrap | 普通文档/UI 不触发 Docker；不代替 Native 或 Desktop |
| Tabbit 平台合同 | 用户显式 `workflow_dispatch` | 普通 push／PR 自动触发 |
| 桌面专属路径 | Desktop Verify | 普通 Web workflow 不能替代桌面门禁 |
| Desktop Release | tag 或显式 dispatch | 普通 push |

Project Constraints 保持所有 PR 和 `master` push 自动执行；自动 workflow 必须设置 concurrency、`cancel-in-progress: true` 和明确超时。Research Web Bootstrap 运行 `macos-15`，现有 PR 与 `master` push 路径过滤保留。上线复用同一 PR 且实际 checkout 树等于合入树的成功 Bootstrap，或合入 SHA 的成功 `master` push。两者均无结果且没有同候选自动运行时，才对 `master` 手动发起并传入 `expected_sha`。因此普通 `master` push 的全量 Ubuntu 回归不会一律增加 macOS 作业。Windows Web workflow 只保留 `workflow_dispatch`：policy 对 platform-sensitive changed set 选择 Windows gate 后，Windows 真机 checkout 待验 ref，以该机 `git rev-parse HEAD` 得到的 exact SHA 发起 `windows-2022`。Mac PR/push 不触发 Windows workflow。普通 UI、文档、纯 framework/DataHub 业务代码不选择 Windows gate。Windows workflow 未选择时是 `NOT_REQUIRED`，已选择但未从 Windows 真机执行时是 `NOT_RUN`，均不得写成 `PASS`；Windows GitHub CI 也不能替代同一或另一 Windows 真机上的安装、升级、真实用户目录或 Office/Wind 验证。这一 Web 路由边界不改变 Desktop Verify 的独立原生双平台规则。
Windows job 在 clean checkout 上执行公开 `setup-web.cmd --no-start`、`rwb.cmd` start/doctor/stop、setup contracts、local-integration contracts 和 loopback smoke；路径触发本身不能替代这些真实 job steps。
Research Web Checks 的全量 Python 覆盖来自已登记的显式文件和 node selector。`primary` 额外执行 unit、JavaScript 和固定编辑引擎检查。扩大自动测试范围前，以最近五次成功耗时重新评估额度。

验证策略、只读规划器、薄兼容入口及其治理文档至少进入 Project Constraints。Router 依据完整差异选取其他门，Research Web Checks 的 CI 基础设施改动使用全量。规划器输出的是待执行计划，不会自行触发 Actions；`full-delivery` 只声明交付强度，实际远端动作仍由受管交付控制器和本页状态门决定。

RWB Git 安全入口的临时仓库测试在现有 Project Constraints 的独立步骤运行，使用该 job 的标准 Ubuntu runner、既有 concurrency 与 10 分钟上限，不新增 workflow 或原生平台 job。它验证 Git 对象恢复、备份与清理算法，不代表 Linux 产品或其他宿主启用。macOS 受管入口在 push、合并及远端分支清理前重新核对当前 visibility 和标准 runner 运行证据；private／billable 状态没有当前额度证明时停止远端动作，不沿用历史 public 结论。当前 RWB 不开启 GitHub Auto-merge，入口在检查及评审满足后执行普通 PR Merge，不修改仓库设置。

Docker 路由的专项例外是 `.agents/verification-policy.json`、`tests/javascript/verification_policy.test.mjs` 及 Docker/额度契约测试：它们仍选择容器验收门，交接给 Linux 真机对 exact SHA 手动发起，防止门禁 ID 与实际工作流脱节。门禁 ID 为 `.github/workflows/research-web-docker.yml#docker-runtime`。普通治理文档、产品文档和 UI 仍不触发 Docker。

Research Web Docker 使用标准 `ubuntu-24.04`，两个矩阵项 `linux/amd64`、`linux/arm64` 串行执行（`max-parallel: 1`），每项最多 60 分钟；仅 arm64 设置 QEMU，Buildx 只加载本机镜像、不推送 registry。按提交与架构唯一标记镜像，构建前验证 Dockerfile 与共享运行时版本锁一致。不从 PR/push 自动触发；Linux 真机完成本机验收后 checkout 待验提交，以 `git rev-parse HEAD` 获取 exact SHA，发起 `workflow_dispatch` 并传入必填 `expected_sha`。checkout HEAD 与 `GITHUB_SHA` 均须等于该 SHA，否则在构建前失败关闭。取消同 ref 的旧运行；两个矩阵项最多使用 120 Linux runner 分钟，不配置外部缓存或扩大 runner。

容器门执行 Compose 校验、镜像构建、8088 Web 与容器内 3081 认证健康、重启、非秘密数据跨 down/up 持久化、最终 down 与宿主端口释放；每项使用独立临时 data/state/credential 挂载，最后清理。它证明 Linux 镜像行为，不能替代 GitHub macOS Native Bootstrap，也不证明 Windows Native、Docker Desktop 集成或桌面产品。首次远端运行前，本地静态合同通过不等同于两架构构建和运行已通过。

## 平台验收责任

文档安全路由改动的 macOS 任务可对最终候选使用现有 Bootstrap 手动入口取得干净安装、固定 DSH、服务健康与 Doctor 证据，另保留本地文档路由/浏览器结果。此补充不扩大 docs-only 的自动触发面，不把 Ubuntu 文档门算作 macOS CI；dispatch 仍需独立明确授权。

上述表格描述现有自动触发配置，不授予 Mac 任务 Linux/Windows 适配或验收责任。24GB Mac mini 负责项目主开发、Docker 构建/测试、常驻服务、本机 macOS 验收及 GitHub macOS CI；MacBook Pro 作为受控远程操作与浏览器入口。Windows/Linux 真机任务分别负责本平台适配、本机验收及对应 GitHub CI，不承担功能开发。Ubuntu 的 Project Constraints/Research Web Checks 结果属于 Linux CI，不能作为 macOS CI 证据，也不得要求 Mac 任务修复或等待其平台适配才能完成。

其他平台的 CI 自动启动时，保留状态并交接对应真机任务；本平台未取得所需 CI 时仍不能宣称本平台验收通过。跨平台发布就绪继续要求各目标平台证据。验收范围和任务状态记录以 [Agent 任务路由指南](AGENT_WORKFLOW.md) 为准。Docker workflow 已改为 Linux 真机 exact-SHA 手动入口；其余自动触发配置、runner、费用状态门和发布授权不变。

## Artifact 与保留期

- Bootstrap 成功上传 `doctor.json`、`connections.json`、首页 `root.html` 和主静态模块 `app.mjs`，证明干净 runner 的安装/产品 ready 与页面资源可读取；完整 `logs/setup-web.log` 只在失败时上传。
- Bootstrap 和 Windows Verify 的任务 artifact 保留 3 天。
- Research Web Checks 的 artifact 以 `research-web-checks-<run_id>-<run_attempt>-<lane>` 标识并保留 3 天。每次运行上限 100 MiB，四路全量每作业 25 MiB。成功产物含冻结分配、清洗后的 JUnit 和调度结果。失败作业可以上传经过清洗且成功暂存的部分证据。部署资格以可信 GitHub run、attempt、jobs 和 checkout 核验为准。
- Docker 成功 artifact 只含固定字段的健康摘要、Compose 服务名及固定阶段/数字退出码；失败 artifact 保留经过秘密模式扫描的固定事件分类计数，并附同样的阶段/退出码 JSON。启动失败还可保留最多 16 条精确五字段摘要（固定阶段、受控异常类别、errno、runtime/web 退出码），只接受白名单与有界整数。全部原始行被省略，原始 build/runtime/container 日志和凭据目录不上传。Docker artifact 保留 3 天。
- GitHub 仓库默认 Actions artifact/log retention 由仓库所有者设为 7 天；该设置不由本地代码自动修改。
- 若账户仍有 private 仓库或其他 included-usage 消耗，在 Billing 的 budgets/alerts 中启用 90% 与 100% 邮件提醒，但不得创建正额度预算、付款方式或允许付费超额。将提醒状态与仓库默认保留期一起记入月度记录。
- 每月记录总用量、各 workflow 次数、失败重跑数、平台耗时、估算权重和剩余额度。

## 当前状态与恢复证据

2026-12-01 的历史样本中，`84d41cb5` 主线全量 `46613145592` 用时 22 分 22 秒，四个合同作业合计 71 分 57 秒；`ac2ceabe` 的 macOS Bootstrap `46603746909` 用时 17 分 06 秒，其中 macOS 作业占 17 分。继续记录新候选实际排队、runner 时间和重跑次数。按需补做 macOS 可避免在已有同树证据时重复占用这段原生 runner 时间。

2026-09-17 先观测到 private 状态下 2,000 / 2,000 included minutes 和 billing-blocked，随后通过 GitHub API 确认仓库已改为 `PUBLIC`。提交 `76d1ea1053187569bb23d30f9a22b894ccbc0675` 的 Project Constraints、Research Web Checks 和 Bootstrap 双平台均正常启动并通过；repair 提交 `de39abcdbf3551c9985615e4cf80cd121a3a16b3` 的 Project Constraints、Research Web Checks 和 Windows Verify 也通过。因此当前状态是 `public-standard`，旧 billing-blocked 只作为历史证据保留，不再冻结标准 runner。

普通文档 PR 仍执行 Project Constraints 和 Research Web Checks 的 PR 路由。合入后的 `master` push 执行四路全量。平台敏感提交以 `.agents/verification-policy.json` 和 workflow path 合同共同决定 Ubuntu、macOS、Windows 或真实设备责任。候选 gate 以同一候选的实际运行取证。

## 月度记录模板

```text
周期：YYYY-MM-DD → YYYY-MM-DD
仓库 visibility：public | private
计费状态：public-standard | metered
included usage（不适用时填 N/A）：____ / 2,000
Ubuntu：____ runs / ____ minutes
Windows：____ runs / ____ minutes
macOS：____ runs / ____ minutes
失败重跑：____
artifact storage：____ / 0.5 GB
当前状态：public-standard | normal | watch | constrained | critical | frozen
决定与原因：____
```

Host元数据专项升级测试复用Research Web Checks现有test_resident.py；resident路径由现有Mac Bootstrap自动选中，不新增job或平台dispatch。只校验macOS清洁安装/固定DSH/健康/Doctor，不调用模型。

通用Python回归的报告渲染器依赖直接抽取现有 requirements/web.lock 中的 ReportLab 固定版本及哈希，仅补足原通用 dev 环境缺项；不新增产品依赖或 runner。测试凭据使用进程内夹具，不依赖Linux系统凭据库。

2026-10-17私网多用户增加四个定点身份/网关/运行池/CLI测试文件到原Research Web Checks步骤，
不增加job、runner、依赖或平台dispatch。变更前实时仓库PUBLIC；最近五次成功run
38888413591、38887241312、38886120274、38878187740、38876906340的总时长分别
404、486、519、442、510秒（含准备/安装，均值472.2秒）。本地四个新模块约8秒，
预算预留新增30秒，沿用20分钟超时及既有concurrency；实际CI时长仍由候选run记录。

2026-10-18报告质量修复：向Research Web Checks原Python步骤加入calculation、quality_scope、delivery_cache三个定点模块；不扩为全目录、不增加job/runner/模型请求。当前仓库PUBLIC。最近五个成功run 39046323748/39045609664/39044959112/39044358075/39026388921，创建至结束540/521/523/392/494秒，均值494秒。本机计算模块约0.2秒、scope两例6.45秒，新增预算15秒；保留原20分钟、concurrency和macOS安装独立验收，纯缓存测试不作为Linux/Windows产品原生证据。

2026-10-19 FinGPT三组隔离比较：test_fingpt_comparison.py加入原Web Checks，JS沿research_web*.test.mjs；缓存重建回归沿原Project Constraints unittest，不新增job/runner/依赖或平台dispatch。实时PUBLIC；最近5次成功Web Checks 39230251649/39228257055/39224153699/39220771650/39219558278创建至结束685/666/650/604/565秒，均值634秒；新真实进程离线回归本机约3秒，预留20秒。保留原超时/concurrency及同候选Mac Bootstrap。CI不访问实际凭据、不运行真实研究；用户另行授权3次本机模型研究，不能算入离线验收。


资产静态闭包验收在既有 Mac Bootstrap 启动步骤增加七次固定本机 HTTP 读取及 checkout 字节比较，预计不足 1 秒、预留 5 秒；原 job/runner/超时不变，保留同候选哈希摘要。真实 CJPY 验收仅在用户明确授权的本机隔离目录执行，与 CI 零供应商/模型调用边界分开。


2026-10-22 插件/MCP仅向既有Research Web Checks Python清单补test_plugins、test_plugins_mcp_security、test_plugins_runtime_restart、test_mcp_managed_sandbox四模块，不新增job/runner/timeout/依赖。Mac本机50项26秒、UI4项及独立33/50项分别通过；原生Seatbelt测试在Ubuntu条件跳过，不能记为Mac通过。额外离线预算预留45秒，最终仍绑定原三CI及macos-14干净安装；不触发Windows/Linux产品dispatch，不执行厂商、付费或模型调用。发布前实时核对PUBLIC/额度，历史状态不替代当前证据。

2026-10-23 资产v6配置复用原三CI及原macOS安装步骤；实时仓库PUBLIC、PR197三标准runner均成功。新增配置回归沿原test_model_provider_upgrade/test_resident，1183项部署/网关合同本机73.64秒，预留90秒；无新job、runner、依赖、时限或Windows/Linux dispatch。真实常驻事务与认证页面独立取证。

2026-10-23 资产价格着色沿原三CI与Mac Bootstrap，不加job、runner、依赖或时限；实时PUBLIC，PR200三标准runner均成功。新增纯JS颜色与缺失值回归复用原通配符，资产184项本机1.79秒；最终同候选与常驻另验，不从Mac触发Windows/Linux产品任务。

## 2026-10-23：有限历史发布与财务日期合同

只在既有Research Web Checks同一Python步骤补test_datahub_bea_archive/test_datahub_financial_time_contract，无新job/runner/超时/依赖。离线合同不访问BEA/新浪/账户或模型，真实有界Host/临时PG另在本机验证；额外定点预算预留15秒。最近已完成候选088c的Checks39892327293与Mac39892343945只证明该旧树，后续最终候选须重绑原三CI；远端动作前重新核对visibility/额度，禁止手动rerun及Mac发Windows/Linux产品dispatch。

本任务发布前实时PUBLIC；最近五次成功Checks 39893760383/39892327293/39888825844/39887172002/39885769506创建至更新543/812/619/609/564秒（仅run时间观测，不是计费分钟）。两新合同本机定点离线约1秒；仍预留15秒、沿原同一job及30分钟上限。最终候选以实际run记录为准，不手动rerun。

PIT候选的Mac真实启动发现BEA漏登连接中心分组，修复后在原Checks同一步加入既有test_connection_center.py，
并在原catalog/coordinator模块覆盖完整目录和持久状态恢复。该文件本机约28秒，新增预算合计预留45秒；
仍无新job/runner/依赖/时限或他平台dispatch。临时Mac诊断workflow已恢复原字节；三次历史启动失败保留，
正常修补后的同候选Mac仍须重新证明，不用本机通过替代。追加公开资金流失败只在本机执行，不进入CI。


2026-10-23资产副图固定v7部署：封闭apply-assets-v7 / reviewed-asset-observation-v7，PREVIOUS=c4e953c4386c615cde89ad2d014d60c6e2959303，PAYLOAD=3a62ca1a3bff0927db681322a1ff028f08cf03cd（含PR204资产及PR203财务补齐的组合产品）。沿原version4事务、维护锁、BirthFence、64MiB严格业务索引/全账号保全及恢复；额外复用现有市场inflight空闲检查。旧v1–v6、market、模型身份和controller/evidence字节保持。锁文件7c631d4f、严格reader5c3077固定，无新依赖、HTTP、schema或权限；仍须新操作员同候选独评/完整Router/三CI/Mac安装及实际部署证明。

## 2026-10-23：BaoStock盈利能力来源

BaoStock财务只向原Research Web Checks同一步增加test_baostock_financial_integration，原BaoStock测试增加合成季度合同；无新workflow/job/runner/依赖/timeout。当前本机该闭包约3秒，新增预算预留15秒；真实免费SDK与独立临时PG只本机有界执行，CI不连接财务厂商。最终原三CI及同候选Mac安装门保持；Mac不发Windows/Linux产品dispatch，远端动作前实时复查visibility/额度。

## 2026-10-23：长期研究档案与机会预警

档案／扫描／受管 MCP 的本轮验收沿既有 Research Web Checks、Project Constraints 与 macOS Bootstrap，追加定点 Python、现有 JS 通配符和新增静态资源／候选包检查，不新增 workflow、job、runner 或模型／付费数据步骤。主任务按最终候选绑定实际时长和回执；本段不更新仓库 visibility 或当前额度结论，所有远端动作仍须实时核对原状态门。Windows／Linux 产品 dispatch 留给对应真机。小创 18 次／54 子弹属于另行授权的供应商估算，不纳入 Actions 通过证明，见[接入与费用边界](research-web-seek-alpha.md)。

2026-10-23华安Excel先行v2在同一Provider测试模块增加官方BSE日历和worksheet参数反例，完整周报/API组合172项本机86秒；原适配器组合139项17秒。预留现有步骤额外120秒，不新增job、runner、依赖、timeout或厂商调用。PR198旧候选cd7b164三门成功仅属于v1，新候选须重绑原通用门和Mac Bootstrap。发布前实时API仍为PUBLIC且标准runner运行中；Mac不触发Windows/Linux产品dispatch。真实Office恢复后WSD超时和导出未知状态继续阻断真实数据与正式稿，CI不代替这些门。

2026-10-23华安历史补查只在原Checks同一Python清单追加test_report_weekly_gold_supplement.py，原job、runner、timeout及依赖不变；初次模块约5秒，预算及未收盘边界补齐后33项27.38秒，预留45秒。九文件本机初次269项72.42秒，解压预算修复后271项71.85秒，未收盘门修复后284项92.86秒。实时仓库PUBLIC；最近五个成功Checks为39918409265/39916809525/39914718255/39912838401/39911774250，创建至更新701/687/1028/955/897秒（墙钟观测，不是计费分钟）。不向CI带入Wind数据、厂商网络或模型；新候选另绑原三门及同候选Mac安装，其他平台交接真机，正式Run与交付仍独立核验。


今日发现组合操作员复用原Checks中的test_model_provider_upgrade.py及原三CI/同候选Mac安装；不新增workflow/job/runner/超时/平台dispatch/依赖。公开标准runner资格在publish前实时复核，真实模型和生产计划保持零调用/未开启。

2026-10-23研究档案固定部署仅扩充原test_model_provider_upgrade近处封闭profile矩阵，不增加workflow/job/runner/timeout/依赖。现有操作员完整1367项本机105.05秒；新增约95项预留原步骤60秒，原通用检查与同候选macos-14干净安装仍必需。远端操作前实时核对visibility／额度，不从Mac派发Windows/Linux产品CI；真实常驻切换与登录后验收独立取证，供应商与模型收费调用保持关闭。

发布前API实测PUBLIC；最近五个成功run39962045254/39962045074/39962045167/39957945617/39957945679创建至更新72/489/1239/505/58秒，仅为墙钟参考，不推定计费额度或新候选通过。

2026-10-23 WGC 两种月度吨数捕获与资金流时点守卫只向原 Checks 同一 pytest 步骤加入 test_datahub_wgc/test_wgc_warehouse_integration，旧财务与原生快照矩阵扩展现存模块；无新 job/runner/timeout/依赖。离线新增约秒级，预留原步骤30秒。真实各一次有界公开取数及三子进程 owned PG 验收仅本机，CI不访问厂商/模型/正式数据库。操作前重新核验 PUBLIC，原三 CI 与 exact macos-14 安装保持，Mac不发送Windows/Linux产品dispatch、不手工rerun。


2026-10-24 KAPSARC/BGS 单导出单位/计数校验只向原Checks同一pytest步骤添加test_datahub_kapsarc/test_kapsarc_warehouse_integration，旧CSV合同回归沿已有模块。无新job/runner/timeout/依赖；新增离线约秒级，预留原步骤30秒。有界免费数据与三子进程ownedPG仅本机，不将供应商/模型/正式库调用纳入CI。原三CI、exact macos-14安装、实时PUBLIC核对和Windows/Linux交接保持，不手工rerun或从Macdispatch其他平台产品任务。


2026-10-24现金流财务仅向原Checks同一pytest步骤加入test_datahub_baostock_cashflow/test_cashflow_warehouse_integration，无新job/runner/timeout/依赖。新增离线约秒级，预留原步骤30秒；真实免费样例和隔离PG仅本机，不接模型/付费/生产库。最终仍绑定原三CI和同候选macos-14安装，远端动作前实时核对PUBLIC，不手工rerun或从Mac发其他平台产品dispatch。


2026-10-24：2026-10-24今日发现最新资讯与原生双栏只扩展既有test_discovery/test_discovery_routes/test_discovery_tracking和JS通配符，无新workflow/job/runner/依赖/timeout；同候选原三CI/Mac安装保留。原定点79项约12.4秒、JS37项不足1秒是阶段本机证据，新反例预留原步骤30秒，最终耗时另证。真实模型/生产跟踪/上游重算不进入CI。

2026-10-24公开SDK代理与宏观/新浪原件绑定v2仅向原Checks同一pytest步骤加入test_ak_native_binding，公开worker既有模块增无网络子进程回归；不加job/runner/timeout/依赖。新增离线约秒级，预留原步骤30秒；真实3worker/最多4HTTP和隔离PG仅本机。原三CI及同候选macos-14安装保留，远端前实时核对PUBLIC，不手工rerun或由Mac派发其他平台产品。


2026-10-24原端点与参考证据只向原Checks同一pytest步骤加入test_reference_evidence，既有AK/native/financial模块补反例，无新job/runner/timeout/依赖。158项定点约秒级，预留原步骤30秒；4次诊断与后续真实免费捕获/临时PG仅本机，不在CI调用供应商/模型/正式库。原三CI、同候选macos-14安装与实时PUBLIC核对保留，不手工rerun或Mac发他平台产品dispatch。

2026-10-24全市场预览组合profile只扩展原test_model_provider_upgrade矩阵，2042项本机124.99秒；保留原Research Web Checks、Constraints和macos-14干净安装，不增加workflow/job/runner/依赖/timeout。新增profile增量预算预留原步骤30秒，最终候选另取证；远端操作前实时核验公开标准runner资格，不派发Windows/Linux产品，不用旧PR223的三CI代替新operator候选。


2026-10-24 pending-finalization恢复复用原Project Constraints的git_safety/iteration_closeout Node步骤，其中增加标准库Python复核与子进程桥接；无新workflow/job/runner/依赖/timeout。增量预留原步骤30秒，原Checks与同候选macos-14安装保留，远端前复查PUBLIC/预算，不从Mac派发Windows/Linux产品CI。


2026-10-25宏观/财务参考扩围只在原Checks Python步骤追加test_baostock_reference.py，原reference/native-binding测试扩展；无新job/runner/timeout/依赖或他平台产品dispatch，预留现有步骤15秒。本机、独评、原三CI及同候选Mac安装分别绑定；真实无账号请求不进入CI，正式部署未执行。远端前核对当前visibility/额度。

2026-10-25市场广度仅扩展既有research_web_market JS通配符中的三项行为回归，不新增workflow/job/runner/依赖/timeout；既有步骤增量预留10秒。原通用门与同候选macos-14干净安装仍必需；PUBLIC状态发布前复查，不rerun旧候选，不派发他平台产品，不在CI调用上游或模型。

2026-10-25 NYFed SOFRAI只在原Checks Python步骤增加test_nyfed_sofrai_reference.py，近处官方数值/仓库回归扩展；不新增job、runner、timeout、依赖或Windows/Linux产品dispatch。增量预留15秒，同候选本机/独评/原三CI与macos-14安装单独取证。公开仓库及额度在远端操作前实时核对，不rerun旧候选；真实厂商请求与生产模型不进入CI。

本轮最终仅交付已核实CJPY股票报价单位传播及对应回归；不新增Native部署模式。未合入、未上线的V10草稿从最终diff撤下，旧提交和CI按原身份留存，统一恢复与新组合部署由独立受审流程负责。

区间统计沿原Research Web Checks的research_web*.test.mjs通配符增加数学/控制器用例，Mac Bootstrap同一步校验两份新增mjs，不增加job、runner或timeout。新候选仍需原Constraints/Checks/Mac三门，公开仓库与checkout身份在发布前重验；本机与隔离浏览器不替代CI。

2026-10-26全市场广度组合固定操作员只扩展既有test_model_provider_upgrade矩阵，保留旧profile和原三CI/同候选Mac安装。新增回归预留原步骤60秒，无新workflow/job/runner/依赖/timeout；真实Office、上游、模型和正式库不进入CI。本机用已有批准测试工具只读overlay，首次云端导入阻塞留证，不删测试或断言。远端操作前实时复核PUBLIC与标准runner资格。

## 2026-10-28：T3既有验证通道

T3组合包集成只扩充已有Checks测试参数及Mac Bootstrap原资源核对步骤，无新job/runner、依赖、超时或平台dispatch。只读安装资源构造复用原安装环境，不调用供应商/模型；完整候选CI仍须通过，预算与仓库visibility核对规则不变，元数据本地通过不授权远端运行。


2026-10-28 PR245 Checks 安装漂移修复只扩原 Install declared test dependencies 步骤：按未变的 web.lock 全文件摘要及 pack-runtime-lock v2 提取七个冻结分发与原三个 renderer/workbook 分发，先用原哈希安装，再以纯版本 constraints 约束原 editable dev 安装并核对七项实装版本。旧失败 40608520536 为 690.05 秒的版本／fixture 失败，不是 timeout；本次不增 job、runner、依赖或 timeout，不删／skip 测试。原安装步骤增量预留30秒，现有治理与 fixture 反例增量预留2秒。新候选必须重取原三 CI 与同候选 Mac 干净安装；远端操作前实时核验 PUBLIC／标准 runner 资格及额度，不 rerun 旧 run、不从 Mac dispatch 他平台产品任务。CI 不调用模型、厂商或正式库。

PR245 repair2 纠正上述 repair1 的安装范围：第二候选 bff0600 的七项版本核验已成功，Checks 40659261189 的完整 Python 步骤为 834.52 秒，197 failed／7088 passed／101 skipped／373 errors，主要因根包 legacy langgraph 链额外引入未锁 jsonpointer 3.6。改为哈希安装既有完整 Web 锁、独立解析已声明 dev 工具及 editable --no-deps，安装前保留原锁拒绝矩阵，安装后保留七项 metadata 并实际执行 Host／fresh Native 准入；不改锁、产品 policy、原测试列表或任何 job／runner／timeout。本地治理23项实测约1.85秒，新 CI 真安装耗时待同候选回填，不以本机已有环境冒充。原候选 Mac 固定 SDK 七项实际225.022秒、0skip；这是已运行候选的证据，不能替代后继安装或沿用旧180秒估算作通过证明。

PR245 repair3 仅将原同一步根包安装改为产品已有的普通 wheel --no-index --no-deps --no-build-isolation，并以 -I 核已安装 Host，避免editable构建要求未锁 editables。181 的Checks40664733092在editable元数据阶段失败，后续metadata／准入／Python／JS均NOT_RUN；同181 Mac40664733223独立因官方SheetJS tarball两次Timeout失败，health／Doctor／SDK均NOT_RUN。源码修复不改变CDN／pin／hash／retry、workflow/job/runner/timeout或锁。离线真实标准wheel构建1.841秒、仅现锁build闭包构建1.423秒同字节；既有Web JS步骤新增该真实构建／wheel-only资源回归，增量预留10秒，实际CI耗时待回填。原三门及同候选Mac自然重建保持，旧绿、archive metadata或本机解包真调用均不替代新候选实装／console script／完整闭包证据。

## 共享恢复及源路径维护（2026-10-29）

原Checks同一Python步骤追加三个stdlib维护合同，无runner/job/超时/依赖变化；实际原始CI日志有界完整读取，不用CI绿替代现场或业务验收。

具体维护合同见 `docs/research-web-source-migration.md`。诊断、资格、迁移及现场恢复分别记录，旧库及活跃工作树在恢复校验前保留。

AlphaDesk 新增定点 Python/JS 检查和现有 Mac Bootstrap 资源核对。未增加 runner、独立作业或产品 dispatch。

2026-11-23 模型连接保存修复的 Checks 在完整 Web 矩阵45分钟上限被取消（45096068329），不能计为通过。原作业增加精确 model_profiles_only 范围：仅模型连接gate、服务商表单、对应测试、CI脚本及相关文档可命中；混入其他产品或差异未知仍全量。运行完整模型连接/凭据/加密凭据/AlphaDesk/协议模块和四项Host历史、未知受理及所有权反例，保留原Node全套并加范围治理回归；无关编辑引擎不运行。Project Constraints、同候选Mac安装及原job/runner/依赖/超时不变，不连接模型或业务数据。

FinGPT 原生工作台分支保留身份/租户网关、WeKnora绑定/正式资料范围、MCP配置/HTTP/DataHub、三个新增组件、同次升级入口及真实会话列表接口的相关回归；未修改的Store/OAuth内核和无关市场/报告API复用已有通过结果，不再整库重跑。新出现的静态脚本体积边界加入原Checks相关支路，完整Node、固定编辑引擎、Constraints及同候选Mac干净安装仍保留；未知变更仍走完整范围，不新增job、runner或付费模型请求。

既有 FinGPT 窄选器也接受原升级器与专属退役回归同时变更的修复组合；全部路径仍须在原精确名单，单独升级器或无关数据源混入不选。复用原三 CI、原 FinGPT 共享身份/HTTP/数据/升级回归，不新增作业或跳过 Mac 安装。

2026-11-26 DataHub 七域目录重构只扩展原 Research Web Checks 的路径过滤与精确分片选择器，登记新的
`scripts/mcp_datahub_ci.py` 与 domains 相关源码、测试和文档；不新增 job、runner、依赖、超时或平台
dispatch。域目录只改业务工具的目录骨架，MCP OAuth、DataHub 查询、status 分页与快照链保持原样；
本机测试与同候选 Mac 安装分别取证，不连接供应商、模型或付费源。

OpenBB 固定美股日线 Provider 只把新增源码、worker 与一个回归模块登记进原 `mcp_datahub_only` 清单，复用现有 Python 分片、JS 与 macOS Bootstrap，不新增 job、runner、依赖、权限或时限。

A 股 MCP 工具拆分新增的八个参考页登记在 `documentation_paths()`，由既有 MCP/DataHub Python 和文档合同分片验证。四个退役旧页从生成清单和验证范围同步移除，含已删除页面的差异继续按既有未知路径规则分类。

## WorkDisk 本地数据存储测试分片登记（2026-12-03）

`scripts/select_ci_pytest_shard.py` 登记新增的 5 份离线/本地 `tests/research_web/test_local_store_*.py` 模块（`FULL_CI_SELECTORS` 总数 280 -> 285），`scripts/ci_scope.py` 补充 `app/research_web/local_store/` 与 `app/research_web/market_` 的域映射。复用既有 `research-web-checks.yml` 分层分片与并发配置，不新增 job、runner、依赖、权限或超时。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：核对当前公开仓库下 PR #409 单合入策略，避免堆叠 PR 重复消耗 Actions 额度，额度规则不变。**
> **2026-12-07（连接器/技能库/MCP/自选股升级）：`scripts/select_ci_pytest_shard.py` 登记新增 `test_mcp_skills_and_telemetry.py` 与 `test_watchlist_delete.py`（`FULL_CI_SELECTORS` 290 → 292），`scripts/ci_scope.py` 补充对应域与精确映射，复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-08（情报中心 4 页与全站骨架升级）：`scripts/select_ci_pytest_shard.py` 登记新增 `test_calendar_insights.py`、`test_hot_insights.py` 与 `test_research_insights.py`（`FULL_CI_SELECTORS` 292 → 295），复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-10（DataHub 10 域 47 工具收敛与新数据源接入）：`scripts/select_ci_pytest_shard.py` 登记新增 `test_gsdatabase_provider.py`、`test_quant_factor_data.py` 与 `test_zhiqiu_provider.py`（`FULL_CI_SELECTORS` 295 → 298），复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-11（多租户网关安全防护加固）：`scripts/select_ci_pytest_shard.py` 登记新增 `test_gateway_security_shield.py`（`FULL_CI_SELECTORS` 300 → 301），复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-11（市场全景/资产 F9/全局外观与盘前兜底同步 PR 1）：`scripts/select_ci_pytest_shard.py` 登记新增 `test_datahub_preopen_fallback.py`（`FULL_CI_SELECTORS` 301 → 302），复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-11（情报中心与深度研报检索升级 PR 2）：`scripts/select_ci_pytest_shard.py` 登记新增 `test_opinions.py`（`FULL_CI_SELECTORS` 302 → 303），复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-11（固定报告工作台与外部 Harness 编排 PR 3）：`scripts/select_ci_pytest_shard.py` 登记新增 `test_report_workflow_external_harness.py`（`FULL_CI_SELECTORS` 303 → 304），`scripts/ci_scope.py` 补充精确映射，复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-13（多用户治理/安全审计/统一日历与全站 UI 精修）：`scripts/select_ci_pytest_shard.py` 登记新增 9 份测试模块（`FULL_CI_SELECTORS` 304 → 313），`scripts/ci_scope.py` 补充 `discovery/` 与 `mcp_facade/` 直接导入映射，复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**
> **2026-12-13（Track C Phase C1）：`scripts/select_ci_pytest_shard.py` 登记新增 `tests/research_web/test_research_wiki_v2.py`（`FULL_CI_SELECTORS` 314 → 315），`scripts/ci_scope.py` 补充 `llm_wiki/`、`research_skills/`、`pdf_batch_intake.py` 与 `tests/unit/test_pdf_batch_intake.py` 映射，复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**

> **2026-12-13（V2 Track D M5+M6）：`scripts/select_ci_pytest_shard.py` 登记新增 `tests/research_web/test_v2_track_d_skills_mcp_and_ops.py`（`FULL_CI_SELECTORS` 318 → 319），`scripts/ci_scope.py` 补充量化/框架/运维模块映射，全部新增单测支持 `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` 离线秒跑，复用既有 4 路分片拓扑，不新增 job、runner、依赖或超时。**

> **2026-12-21（研报文档工作室、开放外部 Agent 与 PDF 预览）：向 `scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json`（12.0s）与 `scripts/ci_scope.py` 登记 `tests/research_web/test_report_external_agents_and_preview.py`（`FULL_CI_SELECTORS` 324 → 325），不新增 job、runner、依赖或超时。**

> **2026-12-22（FinGPT 问答分支）** 在现有四路检查中登记 `test_fingpt_terminal.py`，模块数由 328 增至 329。终端测试暂估 1 秒，四个新增 API 用例各预留 15 秒，含私网隔离与快讯引用续写回归。取值来自本机工作树回归并留余量，尚无该分支 CI 耗时。未新增 workflow、job、runner、超时或依赖。原有本机、私网、Docker 和 Windows 条件不变。

> **2026-12-26（Phase P3 Knowledge/Capabilities/Scheduler/Cutover）** 在 `scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json`（2.0s）与 `scripts/ci_scope.py` 登记 `tests/research_web/test_p3_knowledge_caps_cutover.py`（`FULL_CI_SELECTORS` 362 → 363），复用既有 4 路分片拓扑，不新增 workflow、job、runner、依赖或超时。
