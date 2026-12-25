# 图文更新清单契约与门禁

## 项目委托的认证说明

会话分域页与完整手册共用 OpenAPI 快照。更新委托路由后，核对网页账号与 Harness 连接的权限边界，并运行 `test_project_task_authentication_in_api_manual`，确保每项操作只有一条准确的认证说明。运行时仍由网关和后端校验授权。

## 用户文档与工程材料分层

index.html 是 RWB 文档中心；architecture.html 保留旧阅读页。旧章节和 module-* 锚点通过
显式兼容锚点及固定跳转保留。新增指南、参考和运维页面使用同一分组导航、面包屑、本页目录、
版本与上下篇；移动端目录可展开，代码和表格在容器内滚动。全站搜索在浏览器内解码页内压缩正文索引。

固定阅读器白名单中的每页都应从首页栏目与分组侧栏到达。架构图菜单读原图册清单，HTTP API 侧栏列出分域、Atlas 与单页兼容版。数据源清单从 `docs/DATA_SOURCES.md` 生成，浏览器只读取固定 HTML。旧 DataHub 设计 URL 显示专题导览，保留原快照中的标题锚点和原件链接。

API 字段定义只维护在一个已确认的契约快照中；分域和兼容单页由其生成。目录/MCP/技能说明
必须区分元数据发现、调用条件、真实执行与交付结果；不为补文档修改业务接口或权限。
读取器仍只接受有限 HTML 白名单与原无跟随读取，保留 sandbox、无网络连接与返回主界面的
重入规则。旧图件的独立来源、图文回执和视觉证据不改写为本次新验收。

Reader 的 DOM 总高度与整数分项求和允许 Chromium 取整产生的 1px 差异；2px 偏差继续拒绝。视口整数、横向溢出、投影字号及截图与四份度量一致性仍按原规则验证，实际测量值不改写。

视觉包含性在原strict无横纵溢出之外，仅兼容已知Reader的明确可读纵滚合同：`adaptive`／`authored`／`intrinsic-height`及有限自洽的四视口度量、横向零溢出、至少6px投影字号、readability与viewerChrome、legend／dock间距均须满足。真实浏览器须可滚到底、末端内容可达且无裁剪遮挡；原图源／HTML／deliver／四视口截图字节哈希和实际审阅保持绑定，不以普通 `ok` 声明或新工具的总通过结论替代。精确规则见[门禁说明](../../research-web-documentation.md#检查内容与核对标记)，不改变研究执行或业务验收资格。

API Atlas 的策略验证分类来自实际同源端点声明。字段、研究用途和逐笔合同维护在[策略验证](../../research-web-strategy-validation.md)。

## WeKnora 图文登记（2026-11-06）

新增 `knowledge-backend` 模块组及字面量资料 API 清单，文档、源码、九份离线回归和图04逐项关联；来源和冻结分支的所有新图元均有本地源码证据。Atlas 仍经原确定性生成和安全阅读入口，不增加任意文件读取。源码 pin 只能采用已存在的实际提交；图的自动几何／四视口和实际截图观察分别留证，不能复用旧图哈希或把图文通过当作 WeKnora 部署、模型、宿主或业务验收。

## 事件研究图册登记（2026-11-04）

新增 `14-event-research` 只扩展原固定清单和阅读器名称白名单，集中展示事件API、个人版本存储、Automation采集边与研究／评分准入。原图文生成、API扫描、哈希和安全CSP流程保持；粗粒度部署／Host图沿原角色抽象，新模块细节由14展开，不能据此声称业务接口与存储没有变化。

该图仍要求原九项交付检查、四尺寸包含性及实际浅／深色复核；这些回执与Native集成、Docker、平台CI、真实业务和部署分别留证。模块入口见[事件集成合同](../../research-web-event-research.md)，完整变更集与未执行平台门不得省略。

API Atlas 静态清单保留关闭时6项通用catchall，新增启用时12项research/framework代理，逐条标记条件。检查器仅接受原Gateway固定literal方法、路径和完整条件块，动态表达式／别名／新增语法失败关闭。另列8项锁定SDK2.2与RWB浏览器路由合同，由隔离Python测试精确比较实际整套路由集合；ASGI methods=null不等于全部HTTP操作获准，该声明不计入静态扫描或部署验收。

固定入站 MCP 图15由原白名单读取，未知相邻名称保持404。源码、图source/HTML哈希、四视口自动检查与实际截图复核分开登记；新增入口不放宽目录浏览。MCP六个测试模块和应用菜单合同进入既有检查步骤。

2026-10-22 插件契约新增固定包/权限/原生能力映射与支持限制；静态API扫描仍需真实CLI网关，再逐一验证其相对router import与include，未挂载保持拒绝。新模块、路由、Python索引与API Atlas已登记；无新任意文档文件入口或图阅读权限。见[插件合同](../../research-web-plugins.md)。

全市场概览新增固定 `13-market-overview.html` 视图，源码／API／测试登记进入原架构清单，阅读器只扩充该名称白名单。新图保留规范、交付哈希、四视口自动包含性和最终浅深色截图复核；固定目录、无跟随读取与文档CSP保持。市场真实行情和代码检查均不能由图文回执替代。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](../../research-web-ai-news.md)。

可选私网服务器的独立网关只有在 `multiuser/__main__.py` 实际 import `create_gateway`、构造 app 并 `uvicorn.run(app, ...)` 时进入 HTTP 扫描挂载集合；未挂载模块仍失败，`api_route` 等不支持声明仍拒绝。账号 API 和六个普通 catchall 方法均逐项写入清单，生成 Atlas 不过滤服务器接口。private-multiuser 组与更新后的部署图分别记录新入口与逐用户边界，同 UID 信任限制由安全文档维护。

Native/Docker 是既有 Research Web 的部署选择。部署拓扑以 `01-deployment` 图、
`architecture-map.json` 和当前安装说明为准；模块文档记录原有 API、Provider、能力与文档治理
边界。完整变更集检查必须包括基线至 HEAD、暂存、未暂存和新报告；`--no-start`、模拟健康测试或
文档门禁通过均不能冒充真实 Docker build、GitHub macOS 安装或 Windows 实机验收。
Hot新增独立文档组与API分类，11-hot-events跟随同一登记、哈希、白名单、九项交付与四视口
门禁。专项图的虚线标明尚待实现的研究交接，不能用图册已生成推导真实闭环通过。

项目约束现在额外要求 `.github/workflows/research-web-bootstrap.yml` 在原生 `macos-14`
持续执行干净安装、公开 setup 入口、Doctor、CJPY 0.5.2 和无凭据天软不可调用断言。
当前 Bootstrap 还必须从 Doctor schema 2 确认 `installation_ok`、`product_ready` 和双服务
ready，并在直连回环 HTTP 下读取首页 HTML 与 `/static/app.mjs`。这些文件是短期 CI artifact，
只证明干净 macOS runner 的最小页面资源可访问，不宣称可见浏览器或 Windows 实机已经验证。
Windows Web 验证保留原生 `windows-2022` 任务；policy 对共享安装/runtime、Windows launcher、路径/
编码/进程和本机集成条件选择该 gate，但 workflow 仅接受 Windows 真机携带 exact SHA 的显式
`workflow_dispatch`，Mac PR/push 不触发。未选择时为 `NOT_REQUIRED`，已选择但未从 Windows 真机运行时为 `NOT_RUN`，均不生成 Windows 通过结论。该 Web 平台路由与本文件的架构图/回执门禁并行，也不改变
Desktop/Tauri/sidecar 的独立 Windows 验收规则；这些门禁不能互相替代。

本文件定义实际 `scripts/check_research_architecture.mjs` 的输入格式；Python 文档检查与现有 Project Constraints CI 调用同一仓库内检查器。快速 CI 同时运行 Tabbit 手动触发契约测试，防止耗时双平台矩阵重新挂回普通 push 或 pull request，但不执行矩阵本身。详见 [门禁模块说明](../../research-web-documentation.md)。CI 配置已接线，未声称远端 CI 已执行。

Project Constraints 还运行 Actions 额度路由契约：docs-only 只进入 Ubuntu 门禁；普通 Research Web 进入 Linux 检查；安装、Windows、Tabbit 和 Desktop 分别使用独立且有界的触发面。额度与冻结状态以 [Actions 额度治理](../../actions-budget.md) 为准。

## 最小验收计划合同

历史 plan-v2/receipt-v1 可在无当前策略的归档环境只读验证内部一致性；该结果仅解释原始证据，
不能认证当前 checkout。当前策略存在时，回执仍须通过 canonical replanning；历史文件保持原 SHA
与结论，不改写为当前通过证据。合并回归同时覆盖归档可读与当前策略拒绝旧计划两种行为。

`.agents/verification-policy.json` 是 changed-file 的 Component × Risk × Platform、local/CI/real-machine lane 与 merge/release gate 唯一机器真源；`scripts/plan_verification.mjs` 只读校验策略和仓库相对路径，按最高风险合并多文件计划。公开契约、schema、依赖、CI、安全、桌面、发布和未知路径 fail-closed 到 `full-delivery`；普通 Research Web 路径不得附加桌面门。

`.claude/commands/verify-task.md` 只是 `package-internal` 的薄兼容入口，必须调用项目规划器并按 JSON 输出执行，不得复制规则表。规划器本身不运行测试、Git、CI 或发布；Project Constraints 与受管交付控制器分别验证项目硬门和真实交付状态。

## 根 README 复核回执

每次改动 `app/research_web/`、`app/cli/`、`research_workbench_entrypoint/`、`pyproject.toml`
或 `package.json`，变更文件列表必须包含
[`readme-review.json`](readme-review.json)。回执是仓库内普通 JSON 文件，且只能包含
`schemaVersion`、`disposition`、`summary`、`reason` 四个字段：版本固定为 `1`，结论只能是
`updated` 或 `unchanged`，摘要和原因必须是去除首尾空白后仍非空的文字。

`.agents/project-constraints.json` 中的 `readmeReview` 块是强制固定契约：`readme` 只能是
`README.md`，`receipt` 只能是上述回执路径，三个目录前缀和 `pyproject.toml` / `package.json`
必须与检查器内置集合完全相等。数组顺序不影响结果，但空数组、缺失、额外项、重复项或路径重定向
均在读取配置时关闭失败；检查器后续使用自己的固定值执行触发与 changed-file 判断。

本轮回执进入变更集且结论为 `updated` 时，`README.md` 也必须进入同一变更集；`unchanged`
则用具体原因证明根说明无需调整。回执本身始终接受 schema、普通文件、仓库内路径和无符号链接
校验。已提交的历史 `updated` 不要求未来无关迭代重复改 README。

## 清单文件

`architecture-map.json` 使用仓库相对路径，不依赖开发机上的 Archify 安装或绝对源码位置。

| 字段 | 用途 |
|---|---|
| `schemaVersion` | 当前为 1 |
| `canonicalEntry` / `reviewReceiptDirectory` | 当前架构主入口及任务级核对报告目录 |
| `artifactRoot` / `visualReview` | 唯一生成文档根目录、人工查看记录 |
| `groups[]` | `id`、`sources`（目录前缀或精确文件）、`documents`、`diagrams`、`tests` |
| `apis[]` | `method`、完整 `path`、实际 `source`、装饰器中的 `declaredPath` 及 `prefix` |
| `diagrams[]` | `id`、JSON `source`、HTML `artifact`、`receipt`、`visualReceipt`、`evidence` |
| `reading` | 分层目录、稳定模块 ID、复用 groups 的导航、被说明源码 revision 与 Archify 版本/输入指纹 |
| `diagrams[].level` / `summary` | 所属阅读层次及单图问题摘要；标题读取图源 meta.title |
| `evidence[]` | 图中 `subjects`（节点或关系 ID）对应实际源码 `source`；可增加字符串 `contains` 定位具体声明 |

01–10 必需基线图必须保留；新增视图按唯一安全 ID 登记，规范产物名由 ID 推导。每个登记视图都接受同一哈希、视觉、关联来源和真实审阅检查，不允许缺失产物、证据或通过空清单绕过。产品总图是 overview 层的必需入口。新增报告 Workflow 运行序列与 Excel 数据流也必须经过同一哈希、视觉和人工审阅门禁。首页与 API Atlas 从清单生成，唯一接口按 Method + Path、声明按源码位置计数，均收录完整 inventory。MCP、自动化、研究框架和集成协调器独立分类。`node scripts/build_research_web_api_atlas.mjs --check` 只读检查完整内容；相同数量但条目集合不同仍失败，不会覆盖生成物或写日志。分类脚本改动同样需要文档组标记与重新生成。

派生首页采用固定阅读目录、当前清单搜索及渐进模块详情。`#top`、各reading.level.id、`#modules`与`#module-<id>`仍是稳定入口；源码展开区使用`#module-<id>-code`。主题和密度只有页内状态，不依赖opaque origin禁止的存储能力。导航、条目、统计、搜索文本与链接均从同一清单派生；品牌PNG复用已批准真实资产，不引入外部字体、CDN、API或图源变化。

## 更新检查规则

源码变更先匹配模块组。Python、JS/MJS、CSS、HTML、Skill 文档、模板、脚本和 Runtime 配置都必须有归属。实际模块边界、API、安装或用户流程变化应同步对应现役说明，结构变化还要更新对应图并保留独立复核。

登记在基线和候选模块测试清单中的 `tests/` 与 `services/*/tests/` 文件只触发测试及通用检查。对外契约与模块结构未变的小修，可在本次实际更新的模块说明中加一条新的 `architecture-review` 记录，填写该模块的 `structure: unchanged`、理由与空 `diagrams`。检查器用真实 Git 基线辨别新记录，现有记录或 PR 文本不能代替本次复核。涉及架构清单变更、缺少可用基线或未提交结构判断时，继续使用原任务报告合同。API 声明、索引、链接和图的证据均按原检查运行。

JSON 改动需要重新生成对应 HTML 和交付回执。检查实际字节的 SHA-256/长度是否与 Archify `deliver` 回执相符，回执必须报告 showcase 9/9、零错误零警告。视觉回执必须对应相同 HTML 哈希且四视口包含性成功，截图文件存在。人工记录另绑定相同哈希，并列出实际查看截图；不篡改自动回执里的 `visualReview: pending`。

接口检查核对声明源码、HTTP method、完整路径和路由前缀；不存在、过期或新接口漏入清单应失败。源码与测试引用必须存在并位于仓库；根 `README.md`、当前架构 Markdown 和生成入口的本地链接必须可解析。历史文档的全部遗留链接不扩充为此任务范围。

检查支持显式变更文件列表或 Git base，用于本地交付及现有 Project Constraints CI；CI 只运行仓库内检查器，无需生成图或调用全局 Archify。检查不会访问模型或上游金融数据。

Research Web Checks 从真实 Git 差异选择单个专项作业或四个完整合同作业。完整范围由主作业执行 Python、unit、JavaScript 和固定编辑引擎，其余三个作业各执行独立的 Python 模块组。汇总作业要求选中作业全部成功。

每个架构图继续使用独立用户截图复核，绑定同一图源、HTML 哈希与实际打开的截图。08 只引用通用迭代与验收流程。分片数量、runner 名称及证据保留细节以工作流和现役流程文档为准。

## 必须提供的负向证据

- 仅改研究源码而未更新对应说明/核对记录。
- 仅改图源或 HTML，未同步相应回执。
- 清单引用不存在的 API、源码、测试或本地文档链接。
- 触发目录或包清单已变更，但变更集缺少 README 复核回执；或 `updated` 回执缺少根 README。
- 回执不是仓库内普通文件、包含额外字段、JSON 无效，或摘要/原因只有空白。
- 图示遗漏节点/关系的源码关联，或视觉记录仍绑定旧 HTML。
- 变化属于结构调整，但核对记录没有说明图文如何同步。
- Markdown 未被治理清单分类、主题存在重复 current 权威、当前链接/锚点失效或退役命令重新出现。
- Python 文件公开结构变化后，生成索引仍是旧内容。
- docs-only 触发原生平台、共享安装/runtime 没有选择所需 macOS/Windows gate、Windows launcher 错触发 macOS、Mac PR/push 自动触发 Windows、普通 Web 缺少 Linux 检查、Tabbit 重新自动触发，或 workflow 缺少并发取消、超时和短期 artifact 保留。

一致性检查不是语义证明：人工仍需核对箭头、版本/权限边界、失败状态与真实代码。未通过的产品、模型或平台验收必须单列，不能被图文检查结果覆盖。

## 执行与变更标记

`node scripts/check_research_architecture.mjs --project . --base <git-revision>` 检查 base 到 HEAD、staged、unstaged 与 untracked。`python scripts/check_doc_sync.py --project . --base <git-revision>` 复用核心并保留原 Python 文档要求。参数错误、Git 失败或校验不完整均失败。

本次任务报告使用 `<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"具体说明为什么本次模块边界与状态未变，不能只写已更新。","diagrams":[]} -->`。结构变化使用 `changed` 并列出本次真实改动的对应图源 ID；结构未变无需制造图源变更，但仍提交任务级说明。

Web 只读入口 `/api/research/documentation/index.html`、由接口清单生成的 `api-atlas.html` 及固定允许列表中的图文件由 `documentation.py` 提供；逐级 nofollow、硬链接拒绝、4 MiB 限额与隔离 CSP，不提供仓库或 Runtime 私有路径。

## 阅读与版本身份

`reading.levels` 组织总览、部署、子系统、流程和 API 细节；`reading.modules` 使用稳定 ID 并引用既有 group，只在需要精确定位时覆写主要说明/源码/测试。所有本地引用必须存在、不得越界或经过符号链接；显示文字转义，仓库 URL 固定且 revision 必须是完整 SHA。说明/源码/测试链接固定到被说明源码提交，生成物最终候选由交付回执另记，不要求嵌入包含自身的提交。

Web 图页附可信常量的返回导航，磁盘图与 Archify 哈希保持原样。页面继续处于 opaque sandbox，无 CORS、网络 fetch、iframe 或任意仓库读取权限。人工审阅只由实际用户确认记录，Agent 审阅单独标识；自动视觉回执的 pending 不篡改。

生成器拒绝目录、输出、日志中的符号链接（含悬空链接）；登记视图与静态文档允许列表须集合等价，缺项、额外、重复或非字面量登记都失败。

源码所有权按研究框架、集成协调、本机集成和验证工作流精确登记，避免领域小改要求无关章节变更。结构 changed 仍须对应图源更新；未映射、缺说明、缺审阅或缺图证据继续失败。Doctor 的平台边界与能力验收分开，Windows reader 缺安全 primitive 明确不支持。

API Atlas 采用领域目录与单列表查阅，领域、Method 和关键词联合筛选；筛选统计分别计算唯一 Method + Path 与源码声明，重复声明保留独立行。主题和密度仅为页内状态，源码完整路径保留在链接的可访问名称与提示中，窄屏使用领域选择器；分类 URL 参数及原搜索/分类 DOM 合同保留。无外部资源、接口调试请求或存储依赖。

<!-- 2026-11-30 文档中心同步与深色模式图标修复 -->
2026-11-30 同步 Wind 七域 10 个业务工具、Phase 2 美国官方 FRED 宏观序列与声明式路由说明至文档中心，并将深色模式下左上角品牌图标统一为 `brightness(0) invert(1)` 纯白；未改变页面清单、CSP 或路由结构。

<!-- 2026-11-30 PyTorch 布局优化与七域分章 -->
2026-11-30 优化文档中心左侧栏紧贴视口左边缘并展开 Wind 七域子导航、修复表格代码标识折行，按七域分章补全全部 10 个业务工具的签名、底层数据源、参数与调用示例；页面清单与 CSP 不变。

<!-- 2026-11-30 PyTorch 单行折叠侧栏与编写维护规范 -->
2026-11-30 将 `API 参考手册` 与 `MCP 工具参考` 侧栏折叠收拢为 PyTorch 单行固定宽度（`scrollbar-gutter: stable`）+ 内联 SVG 箭头，将 MCP 工具参考拆分为总览→业务域→单工具三级子页并在 `DOCUMENT_NAMES` 同步登记 16 个只读子页，同时在 `docs/manual/writing-guide.md` 固化编写与维护规范；目录隔离与 CSP 不变。

Skill 参考（「Skills（研究技能）」）通过既有文档中心生成 `reference-skills.html` 父页与 20 个分类子页。父页保留历史锚点和使用条件。各类别通过父页索引、侧栏和离线搜索进入，分类 URL 由同一只读文档白名单提供。产品内置能力包总计 97 项：83 项内置 Skill（含 33 位投资大师视角）分属 18 类，研究流程（4 项）和推理方法（10 项）另列为两类，逐项渲染 5A 就绪状态徽章（含 22 项 `data_contract_missing`）。数据工具参考（「数据工具（DataHub Tools）」）收录 HTTP API、MCP、内部 DSH Agent 与 `./rwb data` CLI 四通道共用的 9 域 63 工具与 10 个 `rwb_*` 配套工具；`scripts/documentation_center.py --sync` 同步更新 `api-reference.json`、`datahub-tools-catalog.json` 与 `skill-reference.md`（含 `required_tools` 与 `steps`），默认构建路径保持 100% 标准库纯离线执行。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：同步更新静态文档允许清单与 9 域 63 工具契约页面，验证 `check_documentation_governance.mjs` 与 `test_documentation_center.py` 全部通过。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->

<!-- sync-note 2026-12-25: 将 `/api/research/datahub/*` 路径归入既有 `datahub`（DataHub 与交接）API 域并同步刷新 `api-reference.json` 与静态文档中心产物。 -->
