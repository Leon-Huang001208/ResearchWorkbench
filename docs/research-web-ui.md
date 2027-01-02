# Research Web 前端

> **2027-01-01 Vibe Investing Batch 2 前端集成（自进化实证台 + 边缘 HUD/作战台 + F5 K 线确定性标注 + Polars 因子白盒 + 左栏领域收敛，独立懒加载分包均 `< 190 KiB`）**：在 `vite.config.mjs` 新增独立分包 `ws-vibe-evolution-lab`（`EvolutionLabPanel.tsx` + `vibe-evolution-lab.css`，作为 `StrategyFrameworksWorkspace.tsx` 默认首 tab「自进化实证台」，呈现中证红利 H00922 与国家队宽基 ETF 净申赎双试点的零成本 T-1 真 PIT 进化对比、四联实证图与红队拐点穿透）、`ws-vibe-agent-hud`（`AgentHudRail.tsx` 全局右缘五大条线 HUD + `AgentWarRoomPanel.tsx` 挂载于 `FinGPTTerminal.tsx` 顶栏 `对话 | 作战台` 切换，支持 `?mode=warroom` 与急停/联合编队派发）、`ws-vibe-kline-ai`（`KlineAiDrawBar.tsx` + `KlineSignalDrawer.tsx` 挂载于 `AssetChartTerminal.tsx` F5 看盘，纯代码 0 Token 确定性结构与择时标注、ECharts 独立叠加序列、历史命中率实证条与点击穿透白盒抽屉）、`ws-vibe-alphapurify`（`AlphaPurifyPanel.tsx` + `vibe-alphapurify.css`）与 `ws-vibe-convergence`（`DomainModuleShell.tsx` + `registerVibeExtensions.ts` + `vibe-convergence.css`）。全部新建样式表严守 `barePx=0/0`、`bareColor=0/0`、零胶囊/圆点与双轨减动效。

> **2027-01-01 Vibe Investing Batch 1 前端集成（本地真数桥接条 + 划选即问浮层 + 移除 30 秒快速上手横幅，独立懒加载分包均 `< 190 KiB`）**：在 `vite.config.mjs` 新增独立分包 `ws-vibe-bridge`（`LiveDataBridgeBar.tsx` + `vibe-live-bridge.css`，内联挂接至 `DeepResearchCenter.tsx`、`StrategyStudioWorkspace.tsx` 与 `RsiForecastLedgerPanel.tsx`）与 `ws-vibe-s2a`（`SelectToAskPopover.tsx` + `selectToAskBus.ts` + `vibe-select-to-ask.css`，跨深度投研/策略工坊/组合持仓行直连 FinGPT 输入框）；移除顶栏「30 秒快速上手」横幅（`OnboardingGuideCard`）及 FinGPT 内未连通的独立工作空间分栏开关，保持 FinGPT 原生居中对话区。新建样式表严守 `barePx=0/0`、`bareColor=0/0`、零胶囊/圆点与双轨减动效。

> **2026-12-31 RSI 600-Question Batch B 前端集成（深度投研 + 组合决策 + 个人考场 + 600问总览，4 份独立懒加载分包均 `< 190 KiB`）**：在 `ResearchRsi.tsx` 顶部极简纯文字下划线子视图切换条扩展为 `研究主流程` | `自主投研` | `策略工坊` | `知识图谱` | `深度投研` | `组合决策` | `个人考场` | `600问总览` | `预测账本` | `进化中心` | `实盘自检`（支持 `?w11=deep|portfolio|personal|matrix`，不新增左栏 Dock 项、干净折行零横向滚动条），分别通过 `ws-rsi600-deep`、`ws-rsi600-portfolio`、`ws-rsi600-personal`、`ws-rsi600-matrix` 懒加载 `DeepResearchCenter.tsx`、`PortfolioDecisionCenter.tsx`、`PersonalExamHub.tsx`、`Rsi600MatrixPanel.tsx`；4 份新建 V3 样式表 `rsi600-{deep-research,portfolio,personal-exam,matrix}.css` 严格零裸 `px`（>3px）、零裸色值、零胶囊/圆点、双轨减动效（`barePx=0/0`、`bareColor=0/0`），回归见 `research_web_rsi600_{deep_research,portfolio,personal_exam,matrix}_ui.test.mjs`。

> **2026-12-31 RSI 600-Question Batch A 前端集成（自主投研 + 今日指挥台 + 策略工坊 + 知识图谱，4 份独立懒加载分包均 `< 190 KiB`）**：在 `TodayWorkspace.tsx`（`#/today`）以 `React.lazy` + `Suspense`（分包 `ws-rsi600-today`）挂载 `TodayCommandDeck.tsx` 作为主 4 区投研指挥台（保留原有控制态 props/导出与草稿折叠区）；在 `ResearchRsi.tsx` 顶部极简纯文字下划线子视图切换条扩展为 `研究主流程` | `自主投研` | `策略工坊` | `知识图谱` | `预测账本` | `进化中心` | `实盘自检`（支持 `?w11=autopilot|studio|knowledge`，不新增左栏 Dock 项），分别通过 `ws-rsi600-autopilot`、`ws-rsi600-studio`、`ws-rsi600-kg` 懒加载 `AutopilotResearchHub.tsx`、`StrategyStudioWorkspace.tsx`、`KnowledgeGraphWorkspace.tsx`；4 份新建 V3 样式表 `rsi600-{autopilot,today,strategy-studio,knowledge}.css` 严格零裸 `px`（>3px）、零裸色值、零胶囊/圆点、双轨减动效（`barePx=0/0`、`bareColor=0/0`），回归见 `research_web_rsi600_{autopilot,today,strategy_studio,knowledge}_ui.test.mjs`。

> **2026-12-31 RSI Wave 11 前端增量（预测账本 + 进化中心 + 实盘前自检，独立懒加载分包 `ws-rsi-wave11`）**：在 `ResearchRsi.tsx` 顶部接入极简纯文字下划线子视图切换条（`研究主流程` | `预测账本` | `进化中心` | `实盘自检`，支持 `?w11=` 深链，不新增左栏 Dock 项、不打扰 7 步顶栏），并通过 `React.lazy` + `Suspense` + `vite.config.mjs` 独立分包 `ws-rsi-wave11` 挂载 `RsiForecastLedgerPanel.tsx`（含无框录入、Bull/Base/Bear 区间与行内核销）、`RsiEvolutionCenterPanel.tsx`（T2 分类筛选、4-KPI 带、6 月诚实趋势与行内 `标记已验`/`采纳复用`/`退役`）与 `RsiPreliveReadinessPanel.tsx`（3/6/12 月观察门槛、8 项 A03–A20 门禁表、Markdown 复制与 JSON 导出，同时在 M6/M7 阶段提供直达入口）；3 份新建样式表 `rsi-wave11-{forecast,evolution,prelive}.css` 与 `research-rsi.css` 严守零裸 `px`（>3px）、零裸色值、零胶囊/圆点及双轨减动效（`barePx=0/0`、`bareColor=0/0`），全部 41 份 Vite JS 分包均 `< 190 KiB`，回归见 `research_web_rsi_wave11_{forecast,evolution,prelive}_ui.test.mjs`。

> **2026-12-31 左栏 Dock 悬浮菜单横竖滚动条修复**：修复 PR #665 将 `.rwb-dock-flyout-viewport` 改为 `overflow-y: auto` 叠加 `PrimaryRail.tsx` `offsetHeight` 亚像素截断引起的横竖双滚动条与顶部标题裁切——恢复 `overflow: hidden` 并改为 `Math.ceil(getBoundingClientRect().height)` 测量高度，回归见 `research_web_rsi_wave10_nav_cleanup.test.mjs`。

> **2026-12-31 RSI Wave 10 前端增强（M3 二维参数敏感性热力矩阵 + M6 月度调仓偏离提醒 + 左栏 Dock 极简收口 + 项目工作区 V3 极简双栏改版）**：`RsiReproductionCompare.tsx` 与 `rsi-workbench-m2m4.css` 新增无框「参数敏感性矩阵」（4 项纯文字底线指标页签、语义色热力矩阵、基线/最优格标注与 `ResearchRsi.tsx`/`RsiFields.tsx` 联动「套用此参数」一键预填）；`RsiSimulationCockpit.tsx` 与 `rsi-m6m7-editorial.css` 新增无框 4 列排版 KPI 带「月度调仓提醒与仓位偏离」与一键「复制调仓清单」（暂停/结束运行严格屏蔽误导性交易额与限额提示）；`PrimaryRail.tsx`/`module-navigation.mjs`/`shell.mjs`/`Topbar.tsx`/`ResearchDrafts.tsx` 将 FinGPT 悬浮菜单由 11 项精简为 2 项四字入口（`新建研究`、`策略研究`，全部 9 个 RSI 深链高亮 `策略研究`）、项目工作区改为 `74rem` 居中极简两栏布局（`OperationsWorkspace.tsx`/`operations/ClawProjectPanels.tsx`/`ResearchDrafts.tsx`/`phase3-ops-overlays.css`：单行顶栏内嵌紧凑项目切换、唯一主按钮「在项目中新建研究」、新建项目与管理动作收进原生 `<details>` 浮层、策略草稿更多操作收进 `⋯` 菜单、隐藏折叠态 `.secondary-sidebar` 左侧 16px 窄白条）、资产/能力/报告 Dock 分别收口至 2/2/1 项，并彻底删除未完工的遗留资产占位页（`AssetWorkbenchSection.tsx` 及 `indexes`/`funds`/`bonds`）与能力页重复「插件」页签。0 新增裸 `px`/色值债（`barePx=30/30`，`bareColor=0/0`），回归见 `research_web_rsi_wave10_param_grid_ui.test.mjs`、`research_web_rsi_wave10_m6_advisory_ui.test.mjs` 与 `research_web_rsi_wave10_nav_cleanup.test.mjs`。

> **2026-12-31 RSI Wave 9 前端增强（M5 多标的对比与四视图图 + M2 高速分诊与模板适配条）**：`RsiBacktestPanel.tsx` 与 `rsi-workbench-m5m7.css` 将回测净值图表升级为 4 项纯文字底线视图（`归一化净值` / `相对超额` / `回撤水下图` / `账户净值 (CNY)`），新增无框「多标的横向对比」区支持 1–5 只 ETF 一键横向对比并点击「切换该标的」回填执行；`RsiEvidenceWorkbench.tsx`、`RsiCoverageMatrix.tsx` 与 `rsi-evidence-polish.css` 为 M2-A 新增关键词检索、`仅看本页`、本页待核验顺序批量确认与 `J/K`/`C`/`[/]`/`Esc` 键盘分诊（输入框/IME/修饰键/弹窗安全屏蔽），为 M2-B 补全 `rsi_14`/`macd_hist`/`ma_spread` 中文标签与无框语义色「模板适配：广发五维度 · 技术指标 · 基准收益」状态条。0 新增裸 `px`/色值债，回归见 `research_web_rsi_wave9_{m5,m2}_ui.test.mjs`。

> **2026-12-31 报告首页与文档工作室极简交互升级（`#/reports` 与 `#/reports/:id`）**：报告首页改为通栏五列对齐布局（`报告名称 | 类型与格式 | 最新期次 | 状态 | ⋯`），顶栏左侧直达 `全部 / 待处理 / 进行中 / 已定稿` 状态切换，右侧 `筛选 ⌄` 聚焦类型（`定期系列` / `专题报告`）与范围（`我的 / 团队 / 本机`），列表行与画廊卡片均提供常驻浅灰 `⋯` 管理菜单接入既有重命名与删除接口并配 `GlassModal` 二次确认；文档工作室顶栏收口为三栏对称布局（期次面包屑、居中 `[预览 | 修订]` + 无框双栏图标、右侧导出与更多），左侧栏改为 `目录 | 文件` 下划线切换，主画布文件切换增加缓存免刷新，双栏对照修复右侧列滚动并支持双向比例联动；右侧 FinGPT 栏 4 项快捷指令直接插入原生 Plan 风格无框图标指令 token，审阅与交付页收口为极简定稿清单与成稿导出；后端 `office_companion.py` 完善流式 JSON `\uXXXX` 解码与 `ppt_replace_text` 归一化。

一级导航「成果」打开 `#/delivery`，可按任务或单件检索。打开来源前重新核验任务，并核对账号和当前页面。会话须在当前可见的活动列表内，按 `sessionHash` 回到原会话。报告须有工作流访问权，跳至 `#/reports/{workflow}?tab=production&run={id}`。受限租户不列出绑定报告。详见[成果交付中心](delivery-center.md)。

报告生产页的「核验并登记」分别显示登记与送达数量。检查缺件、版本变化和审批限制后再重试，登记不会向外部渠道发送文件。详见[交付版本](delivery-versions.md)。

> **2026-12-31 DataHub 中心本地仓与同步页 Option-A 统一湖展示打磨**：`WarehouseModule.tsx`、`SyncJobsModule.tsx`、`model.ts`、`types.ts` 与 `datahub-center.css` 识别 `storage_backend === 'option_a_unified_lake'`，优先展示真实的 `pit_lake_schedule` / `launchd` 调度状态与紧凑心跳时间并隐藏会返回 409 的旧版同步触发按钮；修复 `scope_key='*'` 通配水位与子作用域叠加重复计数，并消除 `unified_lake/governance` 与 `available_at_desc_ingested_at_desc` 断词换行。0 新增裸 `px`/色值债，回归见 `tests/javascript/research_web_p2_datahub_center.test.mjs`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在现有 DataHubCenterWorkspace 的 WarehouseModule 与 SyncJobsModule 内适配 Option-A 统一湖状态字段与表格排版，复用既有 CSS Token 与组件，无新增页面、路由、服务或依赖。","diagrams":[]} -->

> **2026-12-24 市场模块 Phase 1 & Phase 2 重构（`#/market`）**：将 `MarketWorkspace.tsx` 拆分为 `MarketDashboardView`、`MarketRankingView`、`MarketSectorsView`、`MarketPreviewDrawer` 与 `MarketBriefPushModal`；总览页采用 3-3-3 全球指数、单行 8 锚点跨资产条、PIT 五态土壤徽章、宽基/广度内嵌切换、持仓与自选动态及南向/两融静默底注；热点页新增 5-KPI 情绪打板台、5 池下划线页签（涨停/炸板/跌停/昨涨停/龙虎榜）、申万一级 31 行业、Logic OS 主线徽章及板块钻取动作（`FinGPT 问板块`/`送入逻辑拆解`）；综合排名页新增港美精选与单行精简顶栏（`A股 · 港股精选 · 美股精选` + 无框 `全A ⌄` 下拉 + 外置 `持仓/自选` + 玻璃浮层 `筛选`）。

情报 → 产业图谱（`#/intel/chain`）读取随包的 `ui/industry-chain.json` 示例。快照按整理日期展示公司业务归属，不表示供货关系。可按公司名称或代码跨链搜索，选中后链接保存 `chain`、`stage`、`company`，刷新可回到同一环节。链编号全局唯一，环节编号在链内唯一。快照无效时页面提示重试。资产概览复用 F9，港美股须先在证券目录精确匹配。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"产业图谱通过现有情报路由和 React 工作区呈现，沿用同源静态资源、证券目录查询和资产导航，无新增服务、持久化或进程边界。","diagrams":[]} -->

登录后从顶栏或设置目录进入「管理中心」`#/settings/system`。业务影响优先展示受影响任务/报告、责任人与获准处理动作，因果依赖链不完整时显式标注为「未知 (依赖链不完整)」，管理员可按需展开技术诊断（`/api/server/system/diagnostics`、`/business`），并经独立分区查看存储留存与只读恢复演练（`/retention`、`/inventory`、`/recovery`）、版本锁定与跨设备路由（`/versions`）、团队项目交接与审批延续范围（`/api/server/team-handoff/*`，严格隔离私人材料）、分角色评测与根因归并待办（研究员/负责人/维护者，服务恢复不自动关闭未核对报告待办）以及 Analytics 指标契约与计算审计工作台（`/api/research/analytics/*`，POST 显式携带 `X-Research-User-Action: ?1`）。刷新时保留已有内容，收到拒绝或会话失效后清空。服务不可用与没有异常分别显示。详见[管理中心](research-web-system-impact.md)。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"P2 管理中心前端模块（SystemWorkspace 及 management/* 面板与 management-panels.css）复用既有 #/settings/system 路由、React 壳层与 P1 已落地后端只读/显式操作接口，无新增服务、持久化、依赖或进程边界。","diagrams":[]} -->

置顶会话列表按当前模式和项目可访问性过滤。导航版本冲突时刷新后重试，避免覆盖另一个窗口刚调整的顺序。

FinGPT 研究空间按面板宽度排版。来源按检索问题分组，S 编号对应正文引用。活动按事件顺序展示，失败详情默认展开。资料保留状态与记录数，展开后核对取数范围、限制、下载和校验值。文件页将新建文档与已有文件分开，预览和导出沿用完整性检查。证据索引区分资料、文件和其他来源，展开可核对原始标识。取得来源不等于事实核验通过。

FinGPT 回答下方保留复制、重新回答、导出、转为报告（图标入口，失败时将 `primary_administrator_required`、`explicit_user_action_required` 与 `handoff_identity_required` 等后端错误码映射为清晰中文提示），分享、保存和跟踪收进更多操作。最近一轮完成后，追问靠左横排，空间不足时自然换行。点击仅填入并聚焦输入框，保留已有草稿，用户确认发送后才执行。非 JSON 的 HTTP 502 区分读取失败与提交结果未知，不自动重发。

会话有两轮及以上提问时，正文左侧显示跳转刻度。悬停或键盘聚焦可预览提问，点击定位到对应轮次，滚动时高亮当前轮次。左侧研究记录用于切换会话。桌面点左上角按钮收起或展开左栏，刻度跟随会话区左边界，窄屏点同一按钮打开研究记录抽屉。

调整分栏时，已滚到底部的对话保持在末尾，上翻阅读时不自动跳到底部。研究空间拖出后原路收回会保留拖动前的宽度。窗口临时缩小时，重新展开只限制显示宽度，已到上限时连续按左方向键也保留原宽度，放大后恢复。分栏和抽屉按浏览器默认字号对应的 65.625rem 切换。

会话区顶部显示 FinGPT / 当前会话标题，超长标题末尾渐隐。回答下方不再单列模型与耗时。会话概览展示标题、状态、模型及可用研究面板。桌面会话概览固定在设置行下方的会话区右上角，分栏后靠分隔线左侧，概览弹窗右边缘对齐按钮。右栏开关常驻窗口右侧。右侧停靠时从会话区顶部开始，标签和控制按钮同行。新研究展开后显示可用面板选择器，已有会话默认显示来源。工作笔记从加号菜单或概览独立打开，和报告笔记分别展示。标签与菜单使用同一组图标，桌面悬停或键盘聚焦时图标原位换成关闭按钮，触屏保留独立关闭入口。用 × 关闭单个标签，关闭当前页切到右侧或左侧相邻页，关闭最后一页收起研究空间，再次展开时居中显示“打开面板”和可用入口。仅收起分栏时保留标签与当前页。加号在下方浮出可用面板列表，打开菜单时保留当前内容和滚动位置。按 Esc 收起菜单，分栏时右栏右上角保留放大和研究空间开关。点正文引用直接定位来源。回答操作依次为复制、导出、重新回答和更多。已完成回答中可按本轮编号匹配的来源清单移入侧栏，展开可核对原文。正文保留风险说明，复制与导出保留完整清单。当前栏目消失时回到来源，后续活动不会抢走选择。连接列表加载失败时，已确认连接且凭据就绪的当前模型仍可从本地检索切回，不写入连接设置。

FinGPT 新研究页将华安图标、标题和输入区一起居中。浅色模式下输入框采用白底、浅边线和轻阴影，聚焦时保留白底，圆形发送键随可发送状态切换明暗。输入草稿或上传附件时保留居中布局，提交问题后输入区移至对话底部。通过模式下拉框切换快速问答、研究模式和 Agent 模式。输入框「＋」可上传资料、选择工具与方法、选择 AlphaDesk 技能或调整研究设置。新研究和已有对话均在输入框左侧选择模式，右侧选择模型。两项均以文字显示，不带箭头。新会话的模式、模型和「＋」菜单优先向下展开，底部输入区的模式、模型和「＋」菜单向上展开。侧栏顶部可直接搜索标题，右侧的三横线按全部、正在研究或历史研究筛选，使用标准编辑图标（E2 SquarePen）新建研究。搜索聚焦时仅外层显示焦点环。记录首行显示标题和时间或运行进度，次行显示模式、模型和状态或时间。历史会话直接列出。FinGPT 不再提供独立历史研究页，旧书签转到新研究页，已删除会话从设置里的会话回收站恢复。按标题搜索时展开正在研究的匹配记录，清空搜索恢复折叠状态。窄屏从「研究记录」打开侧栏。

FinGPT 模型菜单按设置中的服务商名称分组，勾选当前选择，单独保留「本地检索」。外部 Harness 目录仍在首屏加载时显示轻量禁用占位（新研究显示「加载模型…」，已有会话直接显示当前会话模型），避免首屏先闪现降级 `<select>` 的「本地检索」；加载完成且确无外部 Harness 权限时再回退至「本地检索」。开始回答且尚未收到首条思考/工具事件流时，研究轨迹显示「正在理解研究需求并准备工具…」，不再露出「外置 Harness 执行中」等内部术语；研究模式收口为「普通提问 / Plan / 深度研究」三档互斥阶梯：输入栏 `/plan` 与 `/deep` 互斥切换，其中「深度研究」升级为旗舰形态——新会话首轮自动进入只读提纲确认（`turn_meta.plan_first` + `deep_research` 透传，不向用户气泡塞入冗余 `Plan` 胶囊），正文重复提纲自动收进轻折叠（只露开头轻量核查结论），下方呈现旗舰蓝图提纲卡（双层主副标题目录排版、任意条目原地编辑、拖拽与 `↑`/`↓` 排序、脏状态一键重置、待确认问题直嵌一键回复、单章指定必出 `Excel 底表`/`交互活图`/`专题笔记` 与专属投研视角并全链路透传 `chapter_specs` 至并行子智能体、常用模板收藏与套用、`单轮执行 | 深度并行` 分段切换及「再改一版」/ `开始研究 ⌘↵ →`），确认后直接派发最多 5 路子智能体并行研究与独立汇总，同会话后续追问则直接执行不重复弹卡；深度研究在中栏采用进度视图互斥收口且全链路去框：当存在子智能体/协同分支轨道时，中栏以与 `任务 X/Y` 同源的纯单色 Swarm 清单展示分章/子智能体协作进度（`✓ / ◉ / ○` 三态图标、任务名与运行中实时动作，移走步数/耗时/Token/并发等监控噪音，隐藏重复的 `todo.md` 任务清单并保留轻「笔记」跳转），完整子智能体编队、并发数、单行耗时状态及点击直钻活动轨迹收敛至右上角「会话概览」；仅在纯单 Agent 深度研究时中栏以无框纯单色 `任务 X/Y` 极简清单呈现（顶行仅清单图标 + `任务 X/Y · 当前项` + 右侧轻箭头，一级任务默认紧凑展开、二级子项按需点开，任务完成后随研究过程自动收起），完整 `todo.md` 树与专题过程笔记在右侧「笔记」面板集中浏览；`references/` 目录仅将用户显式登记的材料归入「输入资料」与输入框附件，Agent 自行下载到 `references/` 的文件归入「工作区产出」；正文行内工作区文件链接去除静态蓝底雾化药丸（纯透明文件图标 + 链接色文字，基线与中文正文零偏差对齐，扩展至 39 种专业文件类型图标），点击后先弹出居中文件预览弹窗（支持多 Sheet `.xlsx`/`.csv`/`.chart.json`/Markdown/代码/图片预览），右上角提供「在面板中打开」一键关闭弹窗并停靠进右侧研究空间「文件」多标签区。仅在没有已保存连接时使用运行目录。同名模型显示连接名称。切换已保存的连接时按连接 ID 激活，新研究使用新的默认模型，已有会话保留原模型。缺少必需凭据、凭据状态未知或提交结果未知的连接显示原因且不可选。连接列表读取失败时保留运行时模型名称。

从资讯中心或策略方法论转入 FinGPT 时，只在同一账号的新研究页预填。待接收的问题仅在当前页面内存中保留两分钟，领取一次或刷新后失效。已有草稿、附件或技能配置时，选择「保留草稿」或「替换草稿」。替换解除附件关联，不删除文件，也不自动发送。已有普通研究会话可从终端发起外部委托。专题「见证逆潮」显示离线历史快照日期，未收录的年限提示缺失。

在问答、FinGPT 或 Claw 的已有会话点击「外部委托」，填写目标、时点、成果要求。默认不分配连接、不勾选资料。选择执行连接后可新建或分配待领取任务。点击「刷新状态」查看成果。已收件后可按成果版本记录核验通过或未通过，核验不会触发外发。撤回仅阻止后续读取和写回。刷新保留草稿、已选连接和附件。连接失效、资料版本变化或列表读取失败时，请刷新核对或重新选择后再提交。窄屏下左侧导航与会话工具栏各占一列。

未分配任务可点击「转为人工交接并下载」。JSON 任务包含项目标识、研究要求和已勾选文件的 Base64 内容。请妥善保管，确认交接范围后自行在外部客户端启动。生成后不能再分配连接，可重新下载同一版本或撤回。将文本粘贴到「成果正文」后录入，仍须单独核验。

> **2026-12-24 情报模块三席重构与全站买方闭环（Phase 1/2）**：情报模块二级导航收口为纯净 3 席（`实时资讯` / `研究洞察` / `财经日历`），原「热点洞察」与旧 Hot 退居「设置 → 历史归档」零破坏保留，AIHOT 迁入「实时资讯」构成 `实时快讯 | AI 资讯` 两态切换；拆分巨石 `IntelWorkspace.tsx` 为 `IntelNewsWorkspace.tsx`、`IntelResearchWorkspace.tsx`、`IntelCalendarWorkspace.tsx`、`IntelLegacyViews.tsx` 与共用 `intel/{IntelSearchBox,intel-handoffs,intel-shared}`；实时资讯落地紧凑三栏布局（移除 KPI 横幅、Top 10 网格与右下角信源监控表，右栏收口为持仓/自选动态、高热/要闻双 Tab、热词异动，阅读抽屉支持 `↑/↓`/`Esc`、海外正文按需翻译、`入逻辑库` 与 `AI 解读` 预填 FinGPT）；研究洞察改版为 1 行 3 控极简顶栏 + 左窄分组栏（并入 `投研公众号`）、持仓置顶、多样化 `重点精选` 与 1–5 篇研报篮一键带入 FinGPT；财经日历落地交易机制关键日、中/欧/日央行与美债拍卖日程、持仓防踩雷、Logic OS 节点投影、PIT 湖近 6 期宏观迷你趋势、近 48h 关联快讯及 `dry_run` 飞书/渠道推送弹窗（全套样式 0 新增 Token 违规）。

> **2026-12-22 资讯中心（AlphaDesk 模式）替换与左侧图标栏分隔线**：新增 `AlphaDeskNewsCenter.tsx` 与 `styles/news-center.css`（严格遵循 `UI_STANDARDS.md`，0 新增 bare `px > 3` / `#hex`、零圆点、零彩边），作为 `#/intel/discovery` 默认「实时资讯」视图并保留既有「机构观点」页签；展示 4 项 KPI 指标、24H 半衰期多源独立热度 Top 10 网格、5 组 29 类左侧导航、多源去重聚合时间线及右侧 4 块（今日要闻 / 24H 热词 / 6H 分类热度 / 信源状态）；每条快讯与热点卡均提供「全文」（内置 `GlassModal` 阅读抽屉）、「送入逻辑拆解」（沿用 `handoffToLogicIntake` → `#/frameworks?intake=1`）与「AI 解读」（写入 `rwb.fingpt.prefill.v1` → `#/fingpt?view=ask`，在 `FinGPTTerminal.tsx` 中预填并聚焦 `#fingpt-question` 而不自动发送）；`shell.css` / `workspace-polish.css` 在最左侧图标 Dock `.primary-rail.rwb-icon-dock` 右缘增加 `1px solid var(--line)` 分隔线以清晰区分 FinGPT 等二级侧栏。

> **2026-12-22 专题（`#/topics`）与策略方法论（`#/simulation/methods`）**：在左侧图标 Dock 的「报告」与「能力」之间新增一级入口「专题（`#/topics`）」，在「策略」二级菜单末项新增「方法论（`#/simulation/methods`）」；新增 `TopicsWorkspace.tsx` 与 `styles/topics-workspace.css`（全部使用 `appearance.css` 真实 Token，0 新增裸 `px`/色值债、零双左栏），分别承载 13 套独立白底卡片研究看板（Goldar / AInvest 内嵌时自动把内部左侧栏收至顶部横向条）与 60 套结构化投研方法论（支持自定义框架并一键带入 FinGPT 预填研究）。

> **2026-12-24 FinGPT 外置 Harness 壳层、4 Tab 研究空间、统一导出与长程交互（M1–M3 + 100/100）**：在 `FinGPTTerminal.tsx`、`FinGPTModelPicker.tsx`、`FinGPTResearchPanel.tsx`、`FinGPTHistorySidebar.tsx`、`FinGPTMaterialModal.tsx`、`FinGPTExportModal.tsx`、`ExternalHarnessesSettings.tsx`、`ContextPanel.tsx`、`ReportsWorkspace.tsx`、`SkillsWorkspace.tsx` 与 `fingpt-harness-client.mjs` 中完成收口：输入区统一为模式选择器 + 3 栏磨砂底座/模型与思考深度秒切选择器（乐观切换、外置与过渡内置隔离）；右侧研究空间无损收口为「来源 / 活动 / 文件 / 笔记」4 Tab（支持多轮活动切换、内嵌图表审计条与全屏预览、CSV/图片内联预览、双层笔记与上下文开关、3 Tab 材料选材弹窗与剪贴板粘贴）；左侧历史支持全文/标的搜索、归档切换与专题文件夹；统一导出与沉淀弹窗打通后端 `.docx`/A4 `.pdf`/`.zip` 下载及知识库、交付渠道、报告草稿（`rwb.reports.logic_draft_handoff.v1`）与只读 Automation 预填（`rwb.automation.fingpt_prefill.v1`，绝不自动提交）；支持 SSE `after_seq` 断线续传、运行中「纠偏」与正文标的自动链接（`#/assets?asset=...&view=overview`），`app.mjs <= 256 KiB` 且零新增 Token 违规。

> **2026-12-25 FinGPT V2-M1 T3 交错时间线、无重复会话检查器与 `/` 技能编排**：移除冗余 `.fg-runbar` 与回答底部 `TurnMetaBar`（仅保留极简动作图标），落地「一边执行、一边说明」交错式时间线（实时计时折叠头、阶段旁白与连续同类动作聚合、真实工具名与 Skill 名透传、文末重复 URL/交付清单自动收拢）；「会话概览」重塑为扁平行 T3 会话检查器（2026-12-26 起新建研究空状态页右上角亦常驻「会话概览」按钮，支持发问前查看/修改研究时点，未开始会话时省略轮次与协作区块），移除右侧研究空间顶栏冗余「展开全屏」按钮；输入框新增 `$` 技能与 `/` 快捷命令向上单行补全及 `+` 研究时点（`as_of`）选择器，全站统一 `Antigravity` / `DeepSeek Harness` 品牌名与中文 CLI 错误指引；回归见 `tests/javascript/research_web_fingpt_v2_m1.test.mjs`。

> **2026-12-25 FinGPT V2-M2 划词局部追问、SVG 交互活图、AlphaEngine 钻取阅读与并发托管**：新增 `FinGPTInteractiveChart.tsx`（纯 React+SVG 支持 `line`/`bar`/`dual_axis`/`area`/`scatter` 悬停十字准线读数、图例开关、亮/暗主题与审计条）；研报正文划词浮条提供「局部追问」（顶部引用条透传 `focus_selection`）与「摘录到笔记」；右侧研究空间新增钻取式沉浸阅读（`< 文件名` 返回）、`todo.md` 勾选进度条与分专题笔记折叠分组、来源「按主题/列表」视图及正文左下角极简研究厚度胶囊；左侧历史支持多会话并发运行态与未读完成态、跨页完成轻提示、会话检查器「完成通知」显式开关、中断态一键「从断点续跑 / 切换底座续跑」与大列表分批渲染；回归见 `tests/javascript/research_web_fingpt_v2_m2.test.mjs`。

> **2026-12-26 DataHub 八模块统一管理中心（R8，`#/settings/data`）**：在 `ui_frontend/src/datahub-center/` 与 `styles/datahub-center.css` 新增 DataHub 统一管理中心并无损挂载至 `SettingsWorkbench.tsx` 的「数据源」页签（默认保持 `sources` 视图兼容既有连接编辑与本机桥接）：涵盖「概览（下游影响优先 + 依赖图未知显式标 `unknown`）」「数据源连接（零密钥泄露凭据就绪、限额与支持域）」「数据目录（默认研究对象 8 大类视角 + 一键切换数据来源视角 + 四态可用性 + 多源并排对比预览 `MultiSourceComparePanel`）」「本地仓库（已存数据集、快照 SHA-256、P1 `recorded_facts` 血缘元数据与占用诊断）」「同步任务（计划、状态、聚合重试与不中断在途任务的安全暂停披露）」「数据质量（真实错误与市场异动分流 + `datahub/correction_registry` 更正事件）」「选源与路由策略（保存前强制 Before/After 差异确认预览）」「审计日志（只读时间线）」，顶部配 `DataHubTriageBanner` 声明自然语言/FinGPT 与页面共用角色权限边界并提供四级通知分诊（阻断/待处理/提示/归档历史）。0 新增裸 `px`/色值债，回归见 `tests/javascript/research_web_p2_datahub_center.test.mjs`。

> **2026-12-25 FinGPT V2-M3 多底座交叉复核与 Agent 显式多底座协同**：在已完成回答的 `…` 菜单内新增「交叉复核」入口（底部零新增常驻图标）与 `FinGPTCrossReviewModal.tsx`（亮/暗 Token、自动推荐异构外置底座、三视角单选），对话流渲染独立 **`独立复核 · <底座/模型>`** 专项卡（不篡改原报告）；仅在 `Agent` 模式 `+` 菜单提供默认关闭的「多底座协同」1–2 协作者选择器与输入框可关闭芯片，交错时间线呈现三阶段并行轨道与分支失败透明提示；`FinGPTResearchPanel.tsx` 三栏展示协作者/复核归属徽标，`ContextPanel.tsx` 第 3 段「轮次与协作」平铺呈现独立复核与各协作者实时状态与耗时；`app.mjs` 未修改（保持 `<= 256 KiB`），0 新增 CSS Token 违规，回归见 `tests/javascript/research_web_fingpt_v2_m3.test.mjs`。

> **2026-12-27 FinGPT 研究空间四页签 T3 Code 极简打磨与交互收口**：统一 `FinGPTResearchPanel.tsx`、`FinGPTTerminal.tsx`、`ContextPanel.tsx`、`icons.tsx`、`fingpt-harness-client.mjs` 与 `fingpt-terminal.css` 全面对齐 `UI_STANDARDS.md` 模块 7/8「无框无雾纯明暗」规范（顶栏 4 页签、来源筛选、活动多轮透明无框 `<Select>` 下拉与多文件标签全部清零静态灰雾与边框，选中纯高亮加粗、未选淡化）；新增正圆 `⌄` 回底按钮、用户气泡悬停时间/复制/修改栏、极简左对齐回答底栏、粘贴图片 `64×64` 缩略图卡与点击放大灯箱、以及研究空间防双重切换修复；① 来源落地无框列表、论文式 `[1]..[N]` 编号、48+ DataHub/PIT 全量中文化映射、多品类金融表格格式化（含市场后缀补全、个股 K 线涨跌自动派生与红绿涨跌色、公告全文阅读卡、本地研究湖归属标注、点击表头排序与单击复制单元格）；② 活动落地极细单色线性图标（技能全链路统一 `bookOpen`）、静默过滤零信息量空壳 `exec`、思考 4px 分节节奏、思考整页 `SafeMarkdown` 下钻及主对话 ↔ 活动双向跳转联动；③ 文件移除空「输入资料 0」占位、补齐目录缩进竖线、合并单行预览顶栏、修复 SVG/大图自适应防裁切并补齐代码横向滚动与一键复制；④ 笔记清除与活动重复的裸「推理思考」刷屏与残留 `CLI` 后缀，落地方案 A 无框柔槽编辑器、Markdown 预览/编辑一键切换、自动撑高与底部静默字数统计。0 新增裸 `px`/色值违规。

> **2026-12-28 FinGPT 降噪与细节精修（Track 1）**：① 活动页签（`FinGPTResearchPanel.tsx`、`fingpt-terminal.css`）经 `classifyActivityFailures` 区分可恢复中间重试/探针失败与未解决终态失败，顶部红标仅统计未解决失败并提供无框 `显示 N 次重试` 切换；原始内部 `thinking` 轨迹默认收起在 `展开 N 条思考记录` 轻量开关后，主轨迹优先突出有效研究动作；② 快照表格（`FinGPTResearchPanel.tsx`、`FinGPTCitationCard.tsx`）经共享 `pickSnapshotColumns` 自动隐藏全空列（如 AKShare 空 `名称` 列），`formatSnapshotCell` 将 `-0.00%` 及绝对值 `< 0.005` 的负零值统一归中性 `0.00%`（无负号、无绿跌色）；③ `linkifyTickersInMarkdown`（`fingpt-ticker-links.ts` 与 `fingpt-harness-client.mjs` 同步）支持将行内独立代码形式的带后缀证券代码（如 `` `300750.SZ` ``、`` `002594.SZ` ``、`` `TSLA.US` ``、`` `00700.HK` ``）转为可点击标的链接，同时继续严格跳过围栏代码块、多词代码片段、既有链接、URL、引用与普通缩写；④ 左侧历史侧栏（`FinGPTHistorySidebar.tsx`、`fingpt-terminal.css`）经 `isLightweightQuickSession` 识别系统预置或空壳轻量会话（如 `研究台 · market`、0 轮/空闲占位会话），默认在列表底部折叠为无框 `快速查询 · N 条` 开关。0 新增裸 `px`/色值违规，回归见 `tests/javascript/research_web_fingpt_m3.test.mjs` 与 `tests/javascript/research_web_fingpt_v3_m4.test.mjs`。

> **2026-12-29 FinGPT T3-Code 级交互精修、中断/交接/引导闭环与多底座协同重塑**：① 输入与阅读体验全面收口：`FinGPTHistorySidebar.tsx` 移除手动专题浮窗与时间分段并在首屏呈现 3 行骨架屏；`FinGPTRichComposer.tsx` 与 `app.mjs` 隔离旧壳粘贴/拖放并支持行内引用/文件/记忆/图片配对气泡；`FinGPTCodeViewer.tsx` 与右侧文件双栏分割器支持行号 `+` 划词引用，最大化右栏消除左侧双缝；「添加研究材料」弹窗采用无框主题色点亮列表并展示报告真实中文标题；回答底栏将「全屏阅读」常驻、「重新回答」改为预填草稿；全屏阅读支持三栏锁高滚动、目录跳转、独立来源抽屉与 Top Layer 引用居中悬停卡。② 运行中单圆键 5 态（红圆 `■` 中断 / 蓝圆 `↪` 引导 / 蓝圆 `▶` 无合成气泡续跑 / 蓝圆 `↑` 发送 / 灰圆禁用）与对话流持久化记录（`⊙ 运行已中断`、`⇄ 上下文交接`、`↪ 引导 · 等待读取 → ↪ 引导` 及失败错误卡），`/steer` 端到端透传 `focus_selections`、`inline_tokens` 与图片附件。③ 「多底座协同」浮层去除毛玻璃灰雾、勾选框与原生 `<select>`，改用主题色微亮选中行、无框内联模型触发器与缩进模型抽屉，亮/暗双主题均通过 Chrome 实测。0 新增裸 `px`/色值违规。

> **2026-12-29 FinGPT 前端模块化重构与 T3-Code 左侧对话刻度尺**：① `FinGPTTerminal.tsx` 拆分为 `src/fingpt/` 下 13 个高内聚子模块（`fingpt-types.ts`、`fingpt-helpers.ts`、`FinGPTAutocompleteList.tsx`、`FinGPTCollabPopover.tsx`、`FinGPTComposer.tsx`、`FinGPTFullscreenReader.tsx`、`FinGPTLegacyDesk.tsx`、`FinGPTMarkdown.tsx`、`FinGPTMemoryRecallBar.tsx`、`FinGPTMessageRow.tsx`、`FinGPTQuotePopover.tsx`、`FinGPTResearchTrail.tsx` 与 `FinGPTTurnRail.tsx`），体积减半并清理不可达旧分支；② `fingpt-terminal.css` 拆分为 `src/styles/fingpt/` 下 9 个分域样式表并移除 99 个无效选择器；③ `app/research_web/ui/app.mjs` 中的 FinGPT 宿主桥接抽离至 `fingpt-host-bridge.mjs`（`app.mjs` 降至约 `225 KB`）；④ 左侧对话刻度尺升级为 T3-Code 风格磁吸波浪刻度（`data-wave-dist="0|1|2|3"`）与上下限幅 Q&A 预览卡（`.fg-rail-card`，含提问与去 Markdown/表格的 3 行答复摘要，支持 1 轮及以上显示并适配亮/暗主题与减弱动效）；⑤ `.fg-feed` 滚动容器铺满对话区全宽并通过对称 `padding-inline` 居中正文，同时 `.fg-main` 将顶部标题栏、左侧刻度尺及底部输入栏左右/下方空白处的滚轮/触控板事件平滑透传至 `.fg-feed`（保留弹窗/菜单与溢出编辑器的独立滚动），确保整个对话主区空白处均可流畅滚动且左侧对话刻度尺固定不随消息滚动；⑥ 深度研究与 `/plan` 提纲规划卡实现清晰分流：`/plan` 呈现极简单轮卡片（`提纲规划 · 单轮直出`、隐藏模板与模式切换、`开始执行 ⌘↵ →`），`/deep` 保留旗舰蓝图卡（`深度研究 · 分章并行 · N 路`、`模板 ⌄`、`单轮执行 | 深度并行` 与 `开始研究 ⌘↵ →`）；移除冗余单章配置抽屉，章节行悬停收敛为 2 枚轻图标（`修改`/`移除`，`↑`/`↓` 保留键盘聚焦），行内编辑升级为无灰底单面轻编辑框并消除鼠标点击方形焦点框；可选待确认问题默认折叠为低压力 `可选口径补充 · N 项（不填将按默认执行）` 开关、`再改一版` 未改动且无补充要求时禁用防误触、已确认提纲的用户气泡收口为可折叠精简确认卡，且提纲待确认期间底部输入框自动显示引导提示。0 新增裸 `px`/色值违规。

> **2026-12-29 FinGPT Wave-2（`/deep` 二级子任务树、运行中排队追问与干净 `compareMode`）**：① `/deep` 蓝图提纲卡（`FinGPTPlanOutlineCard.tsx`、`messages-timeline.css`）解析并挂载父章节下的 `1.1`/`1.2` 子任务，默认折叠为 `N 项 ⌄` 保持卡片轻盈，展开后支持逐条勾选、无框原地编辑、悬停移除与 `+ 添加子任务`，确认时透传 `chapterSpecs[].subtasks`（`/plan` 保持纯单层极简）；② 运行中新增 T3-Code 风格排队追问（`FinGPTTerminal.tsx`、`FinGPTComposer.tsx`、`composer.css`、`dark-overrides.css`），按会话隔离排队队列并在输入框上方右对齐展示虚线圆角卡与 `↑ 立即发送` / `✎` / `×` 微操作，当前轮正常完成后 FIFO 自动接续，手动停止或失败时保留队列；③ `/compare` 接入一等后端 `compare_mode` 布尔字段，与 `/plan`、`/deep` 互斥切换、切会话自动复位、支持专属输入占位提示并经 `stripLegacyCompareBoilerplate` 防御性清洗历史会话遗留模板文本。0 新增裸 `px`/色值违规，回归见 `tests/javascript/research_web_fingpt_{m3,v3_m2,v3_m4}.test.mjs`。

> **2026-12-30 FinGPT 提纲卡「可选口径补充」逐题步进问答、全卡去雾去框去胶囊与对比表首列防折行**：`FinGPTPlanOutlineCard.tsx`、`FinGPTTerminal.tsx`、`messages-timeline.css` 与 `layout.css` 将提纲确认卡的待确认问题升级为极简 3 行无框逐题步进卡片（默认收起，展开后一次仅展示当前 1 题、顶部以与章节同源的 `01`..`0N` 双位数字刻度仅在当前题呈现唯一滑行底线、已答常规墨色、未答浅灰，无框柔和底线单题输入与行尾 `下一题 →`/`完成`，按 `Enter` 自动跳下一题、`Shift+Enter` 换行、留空前进即跳过，末题完成后自动收起回显 `已答 M / N 项`），自动剥离问题文本中的行内裸反引号（如 `` `688825.SH` ``），提交「开始研究」或「再改一版」时按 `问题N（原题）：回答` 结构化汇总并与底部通用补充要求分离；底部输入区占位文案自动随 `/plan`（「开始执行」）与 `/deep`（「开始研究」）对齐；全卡移除章节/子任务行悬停灰雾、`N 项 ^` 胶囊底纹以及章节编辑/子任务新增/章节新增/模板命名输入框与 `保存`/`添加` 按钮的矩形外框与胶囊边线，屏蔽全局 `workspace-polish.css` 的 `input/textarea:focus` 多余外框；同时为 `.rwb-md-table` 首列补充 `min-width: 6.5rem` 避免横向对比表中 4–6 字维度名出现孤字折行。0 新增裸 `px`/色值违规，回归见 `tests/javascript/research_web_fingpt_v3_m4.test.mjs`。

> **2026-12-30 FinGPT `/compare` 同口径对比工作台（路线 A 旗舰精修）**：将 `/compare` 升级为确定性多标的对比模式——① 输入框内嵌极简无框对比条（`FinGPTCompareBar.tsx`、`compare-card.css`），在 `/compare` 模式下独立托管 2–6 只标的池（`标的 A vs 标的 B`，悬停显隐 `×` 移除、`+ 添加标的` 复用 `@` 检索，消除正文区重复红芯片）、底线时间窗口切换（`近3月 | 近6月 | 近1年 | 近3年`）与分析维度轻开关（`走势 · 盈利 · 估值 · 风险`），提交时透传 `compare_options`；② 回答顶部原生渲染瑞士极简风格对比看板（`FinGPTCompareCard.tsx`），无框无雾无胶囊，顶栏支持免大模型 2 秒原地切窗（`POST /sessions/{sid}/compare-preview` + 客户端按窗缓存）、等宽竖线 KPI 顶栏（最新价、区间涨跌幅遵循 `--color-up`/`--color-down`、总市值/PE/回撤）、底线双视图切换（`走势对比` 通过 `<FinGPTInteractiveChart embedded>` 去重标题/去图例框与视图灰底，支持 `归一化走势 | 收益与回撤 | 相对强弱` 三视图并修复 X 轴末日期截断；`核心矩阵` 紧凑排版展示估值/毛利率/相关性与同行最优右侧细竖标、`--` 缺口、一键复制 Markdown 表及一键导出 UTF-8 CSV 底表）及静默来源/相关系数/缺口底注；0 新增裸 `px`/色值违规，回归见 `tests/javascript/research_web_fingpt_v3_m4.test.mjs`。

## FinGPT 问答与研究工作台

FinGPT 快速问答汇总成功、失败和未确认的调用次数。展开检索记录可查看每次耗时和失败原因，包括数据源繁忙、超时、调用达到上限和请求被拒。旧会话保留当时记录的错误码。本地检索的日线默认截止到上海时区前一日，盘中价格另查报价。

首个业务模块打开 `#/fingpt?view=ask`。主导航与研究列表相邻，只有提问区限宽。研究中切换为三栏，窄屏用抽屉展示参考文件和笔记。研究过程依照真实事件展开，点击 S 编号定位本轮来源。从工作笔记点击顶栏“来源”可返回列表。同一行有多个来源编号或编号无法匹配时，整段保留在正文。来源时间可能是业务时点或检索时间。快捷搜索可将搜索词带进草稿，用户点发送后才执行。“跟踪”只预填 Research Bot 草稿，不会直接启用日程。

“正在研究”列出运行中的会话和当前轮可用的百分比。切换会话后只要仍有后台任务，前端就会在页面可见时刷新进度。Agent 的“工作笔记”可展开清单、分任务笔记和已完成的最终稿。报告卡片、阅读视图和回答操作栏共用一套导出入口，写作阶段禁用未完成报告的下载。回答评价按账号和研究记录区分。

上传文件、粘贴和拖放共用草稿中的执行方式。每次新建会话，所选技能跟随草稿转入会话。执行中的正文显示“撰写中”。中断或失败的 Agent 回合保留“未完成的草稿”提示，导出入口不可用。

编译入口为 `scripts/dev_preview.py build-ui`。执行引擎与历史恢复规则见 [FinGPT](research-web-ai-qa.md)。

资产页五大类目按投研口径严格收口：全部 ETF（含商品 ETF、债券 ETF）统一归属「基金」页签，「商品」与「债券」移除 ETF 跟踪池占位；「商品」默认首屏展示国际贵金属与大宗商品（`XAUUSD` 伦敦金现、`XAGUSD` 伦敦银现、`WTI`/`BRENT` 原油、`LMECU` 伦铜与 COMEX 基准），其次为上金所贵金属现货与商品期货主力连续（`AU0`..`LC0`）；「衍生品」展示股指期货主连（`IF0`..`IM0`）与国债期货主连（`TL0`..`TS0`），不再写死过期月份合约；「债券」聚焦在市活跃可转债，搜索与个人自选支持 `commodity`/`futures`/`bond` 类型的实时/日线行情水合与市场标签展示。

个人自选新增时，`HSI02033V00.HI` 按 `HSHYLV.HI` 保存，同组旧记录不会重复添加。十三项价格指数的旧链接、自选报价、预览、F5 日线及 F9 资料和成分均按对应短码查询。旧码和短码共用星标，单条记录按原码移除。同组并存两种写法时，快捷移除会提示到「板块管理」按原码操作，排序保留两个原码。

港股指数日线有收盘但缺开、高或低价时，F5 使用整段收盘线，周月取最后交易日收盘，F9 同步说明。日涨跌优先显示国金当日涨跌额和涨跌幅，缺失时优先按同日前收计算。周涨跌和月涨跌只比较相邻周期收盘。严格质量拒绝的缺价日线和日频报价，仅在确认来源、标的、日期、完整分页、缺失字段与限制均匹配时展示收盘，保留质量未通过标记。四项生物科技策略的 2026-04-30 发布前记录标明回溯性质。52 周内日线缺高低价时隐藏区间极值，年度回撤和今年以来收益独立按收盘历史判断。

`HSSEHDE.HI`、`HSCEISC.HI`、`HSTECHSC.HI`、`HSBIO2L.HI`、`HSBIOS.HI`、`HSB2SI.HI`、`HSB2LT.HI` 的早期日线因缺必需价格失败且后段重查成功时，F5 状态栏和 F9 简介显示「部分日线」及实际起点，不再向前翻页。历史覆盖不足时不展示相应年度统计。刷新失败时保留上次有效日线，标明失败和起点，下次成功后清除失败提示。

港股指数搜索可用 `02033.00`、`HSI02033V00.HI` 或 `HSHYLV.HI` 找到同一价格指数。全收益和净收益版本分列。详见[十三项别名](overseas-indices.md#恒生价格指数别名)。

个人自选新增 `700.HK` 股票会保存为 `00700.HK`。已有短码继续保留，重复加入会提示已存在。旧列表同时含多种写法时，行情合并显示，拖动行情行会一起移动这些记录。点合并行的移除按钮会打开当前组的「板块管理」，选中原代码后才能移除。只有一条记录时可直接移除。管理器按保存的代码区分 `700` 与 `00700.HK`、`600519` 与 `600519.SH`。指数 `NDX` 和 `US.NDX` 按服务端约定统一使用 `NDX.GI`。市场页快捷移除仅适用于股票只在第一个自选组有一条记录的情况，其他组或多条记录请到「板块管理」操作。

资产搜索支持最多 120 字符，可输入官方英文全名。恒生跨市场及海外目录共 110 版，搜索 `HSUST` 可找到港美科技价格、全收益和净全收益三版，各版可分别加入个人自选。F5 和 F9 展示[恒生目录](overseas-indices.md#恒生跨市场及海外目录)的地域、版本和官方代码。F9 资料将官方代码、指数区域、指数版本分行展示，标的代码与官方代码分别保留原始格式。六项核验价格版以 `.HI` 短码查询国金，旧 `.HSID` 链接跳到对应价格版。其余 104 版在自选、预览及基准叠加均不使用缓存报价。首次打开仅有目录的指数时，若目录还在加载或更新且未命中，页面每 500 毫秒重查一次，最多等待 60 秒再停止发起新请求。切换标的会取消等待，失败后可点刷新重试。

DataHub 支持按 `BRK.B.US` 核对单只股票。页面输入联想仍由工作台目录提供，首次加载时可能需要等待。

能力目录中同一来源可以出现在多个工具下。先核对工具说明中的适用市场和限制，再按当前授权判断可用性。来源序号只表示展示顺序。

搜索港美证券时，同授权下的超时可显示过期候选。国金明确拒绝访问后，该表的旧候选不再出现在后续搜索结果中。

顶栏全局搜索遮住看盘页标题和快捷键提示。用方向键移动焦点时，结果列表随焦点滚动。底栏快捷搜索的历史记录与候选列表使用同一面板，玻璃模式下也要遮住底层文字。底栏「刷新指数与快讯」按钮常态透明无框，悬停使用中性色，保留键盘焦点和刷新动画。

在页面加载期间打开设置或搜索，原页仍可接收请求结果。关闭浮层无需重新进入原页。若从搜索结果跳转到其他页面，原页的迟到响应不能覆盖目标页。F9 与普通看盘按当前标的的自选状态显示「☆ 加自选」或「★ 已自选」。

在技能页打开已启用且通过准入的内置投资大师技能，可选「面对面」或「加入对比」。对比会在确认后建立两个独立会话，可能分别产生费用。每侧按发布版本预览随问题发送的选段，引用编号只用于核对选段。模拟分析与本人原话需分别核实。

每侧独立追问、刷新或取消。已受理后读取失败时只需刷新。受理结果未知时先核对站内历史，在当前窗口点「重试原请求」会沿用同一请求编号和内容。关闭窗口不会取消任务。恢复同名历史时会核对技能及版本，权限或版本变化后停止展示新结果。

技能页只提供「全部技能」和「我的技能」，保留搜索、导入及收藏。分类和分组标题用文字与数量，常用技能通过字重和文字提示标识收藏状态。技能页不加载团队模板，报告模板、账号权限及已有数据保持不变。连接器侧栏分类与正文分组标题（含外部 MCP）只显示文字和数量，不显示装饰图标。连接器工具栏只保留「搜索数据接口」，已有 MCP 服务、配置及直接访问地址继续可用。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"复用顶栏和底栏现有搜索面板、技能目录与连接器路由，调整焦点滚动和局部样式，移除技能页团队模板请求。未引入新的壳层或服务。","diagrams":[]} -->

工具卡片使用生成的 DataHub 说明。目录可见性不证明当前账号可以取数。指数刷新重试时，HTTP 省略或更换顶层 `call_id`，MCP 更换 `request_id`。

纳斯达克 100 的搜索结果、最近访问、详情链接与 F9 快照共用 `NDX.GI`。旧自选指数记录中的 `NDX`、`US.NDX` 在同组内合并显示，跨组保留。同名非指数若缺少市场代码，仍可排序、移除，但不能预览或跳转。请搜索完整代码后重新添加。

指数详情使用当前成分。资料页折叠标题区分查询失败、来源未提供可核验成分和部分结果。仅有数据时显示已返回的项数与权重说明，部分结果展开后保留中断原因。每页最多 500 项，以服务端分页标志判断是否续取。返回行数不足时停止翻页，保留已有行并标明部分结果。研究工具按生效日还原的分页结果应保留日期标签，不能替换当前列表。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用资产页事件桥传递单标的报价，F5 固定栏和 F9 视图继续负责展示来源、当地时间与延迟。页面路由、组件挂载点和取数入口保持不变。","diagrams":[]} -->

市场页指数、ETF 和股票看盘链接按标的代码与类型打开资产概览。股票预览抽屉的「F9 资料」在当前页打开该股的 F9 速览。使用修饰键或在新标签页打开链接时进入该股的资产概览。

港美股票与指数的 F5/F9 固定栏显示交易日。港美指数未提供交易日时可按标的报价时间戳换算。显式交易日无效时不展示该日，也不使用时间戳替代或按日线推算涨跌。有单个标的的报价时间戳时，按香港或美东当地时间展示，不用批次取数时间代替。日线注明非实时，快照仅在来源提供有效延迟分钟数时显示数值，否则提示延迟未知。指数名称保留 NASDAQ 等官方前缀。指数档案显示当前报价的来源。目录币种不能代替行情币种。指数档案或报价明确标为停编时显示已停编，缺少有效终止日时显示日期待核。国金港股指数目录 `expire_date` 和基础资料 `EXPIRE_DATE` 要求标的及源代码一致、日期有效且早于香港当天，若有发布日期还须确认先后。空报价、无效日期及未来日期均不推定停编。刷新后按目录、档案和报价分别更新，错码档案整行拒绝。有效终止日期冲突时标记已停编、日期待核。末值标注实际交易日，停编日期单列。右栏同步标明末值日、当日开盘、前收，隐藏今年来收益。国金指数档案使用中文字段名，区分发布日、基日及终止日期。F9 显示历史点位、当日开盘、前收及历史成分，不把来源留存的成分视为当前名单或当日权重。

港美指数日线会剔除不存在的自然日，避免错误计入昨收和区间交易日数。独立报价优先使用来源提供的昨收和涨跌。需要推算时，取严格早于报价交易日的最近一根日线收盘价。缺交易日或存在币种冲突时不推算。仅同一交易日且币种无冲突的日线可以补充开盘、最高、最低、成交量和成交额。若报价未注明币种，已采用的盘中数据所标币种仍会限制比较范围。自选列表与详情页均保留来源明确给出的涨跌额和涨跌幅，包括零值。

港美指数的 5、20、60 日涨跌分别以报价交易日之前第 5、20、60 个交易日的收盘价为基准。区间涨跌、今年以来、52 周高低点和年度回撤均只使用截至报价日、币种连续可比的历史。币种切换当天可以作为新区间的起点。

港美股 F5 单栏和双栏、F9 速览和公司完整档案均优先显示报价来源。只有回退到日线时才使用日线来源。已有价格但缺少报价来源时省略行情来源，不借用其他日线或财报的来源。

资产页默认读取当前指数成分。事后还原和 ETF 参考需显式调用业务工具，页面不自动替代或补权重。

## 港美资产观察（2026-12-17）

港美股 F9 财务摘要、报表明细和公司档案分别提示数据源繁忙、证券不受支持和查询成功但无记录。国金未确认证券符合在市普通股条件时，提示核对证券类型及上市状态。历史时点和原生字段说明保留在工具响应中。

港美指数成交量按来源数值显示，单位未经确认时标注「单位待核」，不折算成手。自选价格提示列出指数点位单位、来源提供的币种、日期和来源，并标明「指数快照」。详情和自选只把交易日与报价一致的盘中量价用于快照，盘中数据不进入已收盘日线。详情可用同日日线补缺，自选无同日成交量时留空。

搜索可用 `00700.HK`、`AAPL.US`、`BRK.B.US` 或指数官方代码。目录加载中或仅返回部分结果时，不能据此判断资产不存在。纳斯达克综合与 Nasdaq-100 分列，只有目录身份时提示暂无已核验行情。

自选筛选只匹配当前组内的代码、别名、名称和已有拼音缩写，不发起联网检索。F9 将港股旧短码与补零后的代码视为同一标的，分组操作保留原存储键。港美个股在 F9 和侧栏仅开放已接入的专题，切换标的时不沿用旧标的的专题权限。

港美个股 F5 使用交易所当地昨日及以前的不复权日线。港股个股页头、报价栏、自选及 K 线读数（含价格轴和十字线）的价格与涨跌额显示两位小数，有效第三位保留，涨跌幅仍显示两位。国金港股报价、自选及日线读数优先用当日有效正数前收计算变动。前收无效或使用其他来源时，若相邻两根日线明确标注不同币种，不沿用上一根收盘。缺少可比前收时不显示涨跌。币种缺失本身不表示换币，但当前已标明换币时，即使前一条缺少币种也不沿用前收。周线和月线按周期比较。周期内只有一种已知币种时，即使末日缺少币种也保留该周期的已知币种。周期内出现不同币种时，仅保留末日收盘及其币种，不拼接开高低价和成交额。价格指标在换币后重新累计，平台突破、形态识别和缠论按价格段分别计算，筹码估算不混用不同币种。未复权价格跨拆股等公司行动时可能不可比，尤其美股，详见[样本审计](overseas-source-audit.md#不复权日线与前收)。F9 展示概览、财务和资料，财务请求最近五期年度利润表，按报告日去重。年度利润表明细加载成功后同步更新摘要并清除旧错误，明细保留各披露版本。季度数据及其他报表不会替换年度摘要。年报使用实际截止日，速览与表格展示来源金额原值。单位或币种缺失时标注待核。香港指数资料页分别加载档案与当前成分，通过[成分接口](research-web-business-tools.md#港美股票与指数)按 500 条分页，最多 3,000 条，后续页失败保留部分结果。点击已映射成分可进入个股。港美股财务明细按需读取年度、季度三表和指标，各取最近五期，保留各披露版本。美股财务请求依次执行，切换标的时取消排队请求。若数据源繁忙，可稍后收起并重新展开报表。港美股票和指数作为 F5 叠加基准时，保留源端交易日，不将自选缓存的历史收盘补作今日行情。

> **2026-12-18 「本机连接」极简弹窗、安装说明视图与目录选择器重构（v2.6.1）**：升级 `LocalBridgeStatusBar.tsx`、`SettingsWorkbench.tsx`、`AccountHistoryWorkspace.tsx` 与 `styles/settings-panel.css`（严格遵循 `UI_STANDARDS.md`，0 新增 bare `px>3` / `#hex`、零圆点、零外框灰卡与零悬空横线）：全站统一更名为「本机连接」，顶部收敛为无横线单行状态条，点击「连接我的电脑 / 管理本机」弹出居中 `GlassModal`；弹窗标题旁提供中性 `ⓘ` 按钮以方案 C 切换独立「`< 安装说明`」视图（支持 `macOS / Windows` 联动分步说明命令行一键安装与离线包双击启动两种方式），主界面通过双向 `grid-template-rows` 动效折叠「自定义名称与目录（可选）」（移除多余节点用途下拉，安装目录改为向上展开 4px 的标准 `TightSelect` 下拉，支持 Windows 自动选择/本机弹窗选目录/`D:\rwb`/自定义路径与 macOS 默认 `~/.rwb`/本机弹窗选目录/自定义路径，避免 macOS iCloud 同步风险）；已连接态自动读取「本机存储」并支持点「选择」调用 `POST /api/server/data-bridge/pick-directory` 弹出本机文件夹选择器回填本地研报目录，环境诊断收进底部折叠 `<details>` 并转为中文通俗提示。

> **2026-12-18 统一 `rwb` 一键安装命令、显式自更新与本机空间可视化设置**：升级 `LocalBridgeStatusBar.tsx`、`AccountHistoryWorkspace.tsx` 与 `styles/settings-panel.css`（0 新增 bare `px>3` / `#hex`、零圆点），将一键接入命令升级为无 URL 令牌且携带入口 `RWB_URL`（适配反向代理子路径）的 `install.sh` / `install.ps1` 并支持自定义安装目录（`RWB_HOME`）；接入行角色与设备切换统一采用标准 `TightSelect` 液态下拉与 `32px` 方案 A 柔槽等高对齐，旧版 `< v2.6.0` 点「一键更新」自动展开接入区引导升级；在顶栏与设备行新增显式「一键更新 / 全部更新 / 更新」按钮（调用 `POST /api/server/data-bridge/self-update`）及安装盘剩余空间展示；在接入抽屉内新增「本机空间设置」直写面板（`GET/PUT /api/server/data-bridge/preferences` 配置本机缓存上限 MB 与只读研报目录，明确与 Mac mini 500 MB 服务端配额的边界）。

设置 → 数据源 → 内置公开来源 → 资讯与舆情中，「中国证券网」只显示一次。新闻和快讯共用本地归档与探测状态。归档不可用时保留已接入的入口，便于查看原因；未交付项仍按默认规则隐藏。查询示例见 [DataHub](research-web-datahub.md)。

> **2026-12-17 统一「设置 / 数据源」页与 Zero-Server-Secret 本机桥接顶栏**：新增 `LocalBridgeStatusBar.tsx`（SB-3 细线顶部状态条，0 新增 bare `px>3`/`#hex`、零圆点）并统一 `SettingsWorkbench.tsx` 的 `DataSourcesSettingsTab` 与 `DataSourceInlineEditor`，使普通用户与管理员共享同一套搜索、分组（已配置 / 可配置的数据源 / 内置公开来源 / 规划中数据源）、展开表单、保存/测源/删除体验及 Wind 卡片本机桥接指引；非主用户走 `/api/server/data-bridge/sources*`（支持单设备选择与全部在线设备同步广播，离线时阻断写/删/测源并提示启动本机数据桥），`app.mjs` 跳过非主用户的管理员连接拉取，旧 `TenantLocalDataSourcesPanel` 保留兼容导出。

> **2026-12-16 第 19 问同一用户多设备协同视图（桌面 + iPhone 适配）**：升级 `AccountHistoryWorkspace.tsx`、`SettingsWorkbench.tsx`、`ReportsWorkspace.tsx` 与 `styles/phase3-ops-overlays.css`（0 新增 bare `px>3` / `#hex`、零新增状态圆点），在账号与设置页新增多设备节点清单（显示角色 `Badge`、平台、版本、数据源、研报挂载与缓存统计，支持单台测源/清缓存/断开及带 `--device-name` / `--device-role` 的一键安装命令）、新增 `AccessTerminalsPanel` 访问终端清单（区分 Mac / iPhone 等已登录浏览器并支持单台下线）与连接诊断摘要，并在本地研报页标注 `executed_by` 来源设备与多挂载设备选择器，补齐 `<= 37.5rem` 移动端单列堆叠与 `pointer: coarse` 触控目标尺寸。

> **2026-12-16 资产 K 线 / 分时 / 筹码终端壳层原生 React 迁移**：新增 `AssetChartTerminal.tsx`、`AssetChipPanel.tsx` 与 `AssetChartModals.tsx` 挂载于 `AssetWorkspace.tsx`（`[data-rwb-react-chart="true"]`），将顶部 `34px` K 线工具栏、下方 4px 精雕下拉（`1日..10日` 2 列矩阵、`前复权/后复权/不复权`、`MA/BOLL/裸K`）、`对比`/`标注` 浮层、历史/分时读数条、与画布/读数严格互斥的加载骨架屏、副图标题与底栏开关条、筹码统计/筹码龄面板以及指标管理/指标参数/筹码设置三套 `<GlassModal>` 弹窗全部迁入原生 React（零 `innerHTML`、零 `dangerouslySetInnerHTML`、零内联 `<svg>`）；`asset-chart.mjs` 保留全部纯计算、ECharts 选项构建与旧版 `renderMarketTerminal`/`createAssetChartController` 导出，ECharts 仅独占 `[data-asset-echarts]` 与 `[data-asset-chip-chart]` 画布。

> **2026-12-16 资产 F9 深度资料工作台原生 React 迁移**：新增 `AssetF9View.tsx`、`asset-f9-model.ts` 与 `styles/asset-f9.css` 并在 `AssetWorkspace.tsx`、`asset-page-bridge.mjs`、`shell-bridge.mjs` 与 `app.mjs` 接线，原生渲染 F5/F9 固定信息顶栏、自选板块弹出菜单、多资产 F9 全部专题页签（速览/财务/资金/股东/资讯/公告/重仓股/分红/资料/研报/PIT实证）、财务报告期 `TightSelect` 筛选、财务/两融双轴 ECharts 原地主题同步、七维共振 `GlassModal` 与 PIT 实证 `AbortController` 切股竞态保护；零 `innerHTML`/`dangerouslySetInnerHTML`/内联 `<svg>`/状态圆点/裸 Token 债，保留 `.rwb-settings-modal` 打开时的 `F5`/`F9` 快捷键保护；旧版 `asset-f9-view.mjs` 在 `[data-rwb-react-f9="true"]` 挂载时自动让位并完整保留既有导出供契约单测兼容。

> **2026-12-16 资产右侧 Wind 栏与标的搜索框原生 React 迁移**：新增 `AssetWindRail.tsx`（含 `AssetWindRailHeadTools`、`AssetWindRailLiveStamp`）与 `AssetSearchBox.tsx` 并接入 `AssetWorkspace.tsx`、`asset-page-bridge.mjs` 与 `shell-bridge.mjs`，完整替代原 `asset-wind-rail.mjs` / `asset-search.mjs` 的 `innerHTML` 运行时渲染（零 `dangerouslySetInnerHTML`、零内联 `<svg>`、零状态圆点、互斥骨架屏与下方 4px `--glass-menu-shadow` 光学阴影下拉），保留双栏/单栏切换、五档盘口手/额切换、基本/资金/快讯页签、F9 跳转、NFKC 简拼回车直达与账号/切股竞态隔离；`asset-page-bridge.mjs` 对 `[data-rwb-react-wind-rail="true"]` 与 `[data-rwb-react-asset-search="true"]` 自动跳过旧版 DOM 写入，原 `.mjs` 纯函数导出保留供存量契约单测兼容。

> **2026-12-16 设置页「插件与沙箱」（`#/settings/plugins`）与能力中心插件子页（`#/skills?kind=plugin`）原生 React 统一迁移**：新增 `PluginsSettingsTab.tsx` 统一替换 `SettingsWorkbench.tsx` 与 `SkillsWorkspace.tsx` 中的原生 `innerHTML` 挂槽（修复后者旧链接 `#/settings/operations` → `#/settings/plugins`，消除双份 `[data-plugin-workspace]` DOM 冲突），完整保留 ZIP 安全预览、默认未勾选权限审核、启用/回滚/停用/弹窗确认卸载、组件兼容表、本地 MCP 沙箱阻断、固定安装计划与个人静态凭据（提交前同步清空且不入 React 状态）、固定样本评估、待审工具调用审批及服务端管理员待审队列，全面复用标准组件与 `46rem` 单栏零外框/零圆点规范并支持切范围/切版本/切组件过时响应取消；分组内空态统一使用左对齐紧凑设置行（`.rwb-sp-plugin-empty-state.is-borderless` + `.rwb-sp-row-title`/`.rwb-sp-row-desc`），且 `components.tsx` `StateView` 自动将字符串子节点包裹于 `<p>` 以命中统一字号与静音色；旧版 `plugins-workspace.mjs` 跳过 `[data-rwb-react-plugins]` 且保留导出供既有契约单测兼容。

> **2026-12-16 资产 K 线工具栏右侧对齐与主图指标下拉收口**：`asset-chart.mjs` 与 `appearance.css` 新增 `.kline-toolbar-tools` 将 `前复权 / MA / 对比 / 标注` 整体右对齐到主图/筹码区右缘，并将 `MA / BOLL / 裸K`（净值模式 `纯走势`）收拢为统一 Tight B 无边框液态滑块下拉（保留 `data-asset-chart-action="overlay-*"` 与 `.rwb-sr-only` `<select>` 契约）；`对比` / `标注` 浮层改为右缘对齐向内展开。

> **2026-12-16 资产 K 线工具栏 Tight B 下拉、浅色分时、加载骨架与外观设置保活修复**：`asset-chart.mjs` 与 `appearance.css` 将 K 线工具栏的复权方式（`前复权`/`后复权`/`不复权`）与多日分时选择（去掉「多日」占位、默认 `1日` 且按所选值直显、2 列紧凑矩阵）升级为全站统一无边框 Tight B 液态滑块下拉，并将 `1日 / 前复权 / 对比 / 标注` 统一对齐标准圆头 `chevronDown` mask 与无边框液态浮层；`CHART_THEMES` 补齐 `mode: 'light' | 'dark'` 修复浅色模式下分时价曲线与顶部读数落回深色近白问题；`asset-page-bridge.mjs` 与 `asset-chart.mjs` 为 K 线主/副图、读数与筹码区补齐 `chartLoading` 首次加载光影扫光骨架屏（复用 `.rwb-skel-bar`，避免加载中误显空态提示），并在打开设置浮层覆盖资产页时保持 `isAssetDetail()` 与 `rwb-asset-pinned-on` 顶部栏稳定不销毁；`asset-layout.css` 为单栏右栏 `.rwb-wr-left` / `.rwb-wr-pane` 补齐 `flex: 0 0 auto` 消除 `均价/量比` 与区间涨跌幅条重叠。

> **2026-12-14 设置「通知渠道」新增飞书自建应用单聊（`feishu_app`）外发渠道**：`SettingsWorkbench.tsx` 在「设置 → 通知渠道」新增 `feishu_app`（「飞书自建应用（单聊）」）选项与表单行（`app_id`、`receive_id` + `receive_id_type`、`App Secret` 密码框，编辑时留空沿用本机凭据库旧密），复用既有 `.rwb-sp-row` 与全局 Token，零新增 UI Token 裸值债；后端 `automation/{models,channels,transport}.py` 经既有机密凭据库与 `PinnedHTTPSTransport` 直连飞书 OpenAPI 发送单聊文本消息，不依赖飞书群 Webhook。

> **2026-12-13 Track B（M2 · F9 七维共振 PIT 自动灌数、右脑 Era 逻辑插槽与 17 项实证 Skill 能力页可见）**：`StockResonancePanel.tsx` 与 `asset-f9-view.mjs` 打通 `GET /api/research/assets/pit-insights` 自动灌数联动，未手工编辑维度自动回填 PIT 实证仓分值与证据（支持一键同步与撤销），并预留右脑 `research-wiki` Era 逻辑插槽与投委会中文分组路由展示；同步补齐 `asset-f9-view.mjs` 的 `AbortController` 切股竞态保护、F9 波段表涨跌色令牌对齐与窄屏按钮防折行，零新增 UI Token 裸值债；能力中心「研究所与能力」现直接展示全部 17 项实证 Skill（支持检索与复制为草稿）。

> **2026-12-13 F9「PIT实证」标签页与个股只读洞察**：`asset-f9-view.mjs` 在个股 F9 视图新增第 8 个「PIT实证」标签，调用 `GET /api/research/assets/pit-insights?asset=...` 只读展示外置研究湖全历史严格 PIT 统计（形态历史概率卡、大跌三分化归因、主升浪阶段与 17 项实证技能目录），复用现有设计 Token，无新增前端依赖或写接口。

> **2026-12-11 账号页一键本机数据源桥接与个人令牌卡片**：`AccountHistoryWorkspace.tsx` 复用 `GlassCard`、`Badge`、`Button`、`StatusBanner`、`RefreshButton` 新增「本机数据源桥接与个人令牌」卡片，实时展示本机桥接在线状态与可用数据源，支持一键生成/复制/吊销个人令牌、复制 Claude Code MCP 接入命令及一键下载内置 `cjpy` wheel 的跨平台启动包（`GET /api/server/data-bridge/client-bundle`），同步修正 `/mcp/applications` 链接适配子路径前缀。

> **2026-12-11 多用户邮箱登录与子路径前缀支持**：登录页（`server-accounts.html`）提示支持账号/邮箱输入，`ui/server/*`、`app.mjs`、`appearance.css` 与 `SettingsWorkbench.tsx` 统一支持经 `<meta name="rwb-base-path">` 注入的反向代理子路径前缀（如 `/rwb`），根路径 `/` 行为保持不变。

> **2026-12-10 情报模块 UI/UX 深度精炼、禁用左侧彩边与壳层自动恢复收口**：登记根目录 `UI_STANDARDS.md` 并明确禁止卡片/摘要框/列表行左侧彩色竖条，清零情报模块 5 处左侧彩边并修复能力中心「导入技能」按钮悬停 `border: 0` 变形；情报 4 页统一复用 `StateView` / `SafeMarkdown` / `data-tooltip` 与纯 GPU 合成层动效（双轨 `reduced-motion`、`tabular-nums`、`48rem` 阅读行宽）；`app.mjs` 将 `shell-dist` 探活修正为 `Range GET` 重试，浏览器端移除旧版降级页面并改用自动恢复提示页。

> **2026-12-10 能力模块（技能 / 连接器 / 插件）深度精炼与 GPU 动效对齐**：全局沉淀 `SegmentedControl`（`gliding` / `badge` / `hideLegend`）、`Tabs`（`gliding` / `badge` / 外置受控面板）与 `CopyableCode`（内置 `ShellIcon` 与全局 `Toast` 反馈）至 `components.tsx` / `shell.css` 供业务模块统一消费；精炼能力模块按钮与文案（移除连接器重复切换、统一「全部技能」「常用」「关闭」、补齐内置技能「复制为自定义技能」与版本快照「收起」、映射全部 `ext_*` 数据源可读名称、避免劫持全局 `/` 快捷键）；修复连接器 `+ 添加 MCP` 与插件页 `.button.primary` 的 `--action`/`--on-action` 对比度及插件导入栏换行问题；补齐卡片单行元数据条、悬浮快速收藏、工具弹窗参数优先级排序/默认值胶囊、数据源路由摘要与 `+N` 字段展开、在线调试可选参数折叠与结果 JSON 复制/数值列 `.is-num` 对齐；严格采用纯 GPU `transform`/`opacity` 与 `var(--glass-ease)` 动效（零 `width` 回流抖动、`backwards` 防破坏 `sticky`、`@starting-style` 原生弹窗进退场及双轨 `reduced-motion` 兼容）。

> **2026-12-07 极简图标 Dock、应用内历史导航、居中 `⌘K` 命令面板与技能通高分栏画廊**：一级侧栏收拢为 60px 纯图标 Dock（悬停弹出毛玻璃纯文字二级导航菜单，底部保留单设置图标），顶栏提供统一侧栏切换与独立应用内历史栈 `< >`（边界自动禁用，不跳出应用）及居中 `⌘K` 命令面板（含最近访问与资产即时检索）；右下角升级为可拖拽黑曜石光环「研究 Agent」球与分组角色菜单；设置弹窗归并账号与安全面板（支持自助改密与撤销其他设备会话），打开期间保留背景高亮模块、关闭自动返回原页面；刷新首屏等待 `shell.css` 加载完成再渲染以消除 FOUC 布局跳动；「能力 / 技能」采用全宽通高左栏研究所分组导航 + 右侧 Hero 标题与 3 列雕塑质感卡片画廊，并修复插件/技能切换串屏与预览弹窗居中定位。

> **2026-12-04 导航精简、T3 Code 风格设置重构与文档同步**：左侧一级导航精简为 2 字标签（`搜索 / 市场 / 资产 / 情报 / 逻辑 / 策略 / 能力`）；移除顶栏 `backdrop-filter` 对 fixed 包含块的劫持并将 `.search-popover` 改为视口居中定位；设置侧边栏升级为 T3 Code 风格浅灰分组侧栏（内置搜索框与 `/` 快捷键、纯白高亮激活态），右侧采用顶部面包屑 + 居中单栏白底分组卡片与细分隔线横向条目；「架构文档」更名为「项目文档」并合并至「通用」设置下；「已授权应用」（`/mcp/applications`）从账号菜单移除独立入口并归并至账号页与「通用」设置（保留后端撤销路由）；「模型服务」清理 FinGPT/Claw 旧定位，明确与 Paperclip 外部编排控制面的只读状态映射边界；进入 `#/progress` 后侧边栏始终保留单一「研发进展」入口，页内保留「进展概览 / 更新日志」Tab 切换。

> **2026-12-04 Batch 4 资产终端 7 维共振与逻辑情景推演沙盒**：在 `AssetWorkspace.tsx` 挂接 `StockResonancePanel.tsx`，为 K 线区增加形态与择时图层开关（`rwb:chart-overlays`）并在标的页新增基本面/景气度/资金/政策/情绪/量化技术/系统性风险 7 维独立核验面板与 Markdown 简报复制；在 `SimulationWorkspace.tsx` 框架总览页新增 `ThesisSandboxPanel.tsx`（Living Thesis 逻辑推演与情景沙盒），支持 3 档情景概率校验、关键指标状态追踪与失效底线管理。

> **2026-12-04 Batch 3 呈现统一与外部 Harness 悬浮桥接**：为 7 个缺失深浅色同步的内置研究框架（`bond-framework`、`elnino`、`fund-track-selection`、`gold-cycle`、`inference-chips-42`、`memory-chips-60`、`model-hardware-chain`）补齐 `rwb:theme` 桥接与 `data-theme` 样式；`OperationsWorkspace.tsx` 移除 `<iframe sandbox="">` 改用原生 `SafeMarkdown` 渲染完整 `.md` 报告；在 `workbench.tsx` 挂载右下角全局悬浮 `HarnessBridgeWidget`，自动捕获当前页面与标的上下文，按 5+6 研究所分组派单给外部编排器（Paperclip / Webhook）或一键复制结构化任务单。

> **2026-12-04 Batch 2 研究所能力目录投影同步**：`/api/research/capabilities` 现返回 `institute_groups`（5 总量 + 6 产业 + 公共底座 + 买方大师视角库共 13 组）及逐项 `catalog_visibility`（`public`/`internal`），供前端「研究所与能力」视图与外部编排器按部门消费；所有 33 位投资大师视角统一第三人称口径。

> **2026-12-04 Batch 1 前端信息架构瘦身与假入口清理**：主导航 `PRIMARY_NAVIGATION` 收口为 6 个高频核心入口（市场看板、资产终端、情报中心、逻辑与指标看板、量化与策略、研究所与能力），将「运行与用量」「研发进展」收进设置二级导航；移除纯空壳 `#/intel/events` 与前端硬编码 `http://47.92.168.126` 外部情报 Tab，默认落入 `#/intel/discovery`，未就绪的独立外部服务（Hot / AI 资讯）默认不在导航占坑；单用户模式下访问 `#/account` 自动回退 `#/settings/general`；`shell-dist` 缺失时在降级页顶部展示显式警告横幅，停止静默降级。原外部情报站底层 34 个公开源与 9 个社媒账号清单已归档于 [vibe-research-extracted-sources.md](manual/vibe-research-extracted-sources.md)。

文档中心的「技能参考 → 投资大师 · 国外」收录威廉·欧奈尔 CAN SLIM 研究视角。页面搜索支持中英文姓名和 CAN SLIM。能力中心从内置种子发布同一 Skill，选择后按会话冻结版本读取方法和案例。

> **2026-12-03 Phase 2 能力与数据目录空 `tool_id` 守卫**：`data-catalog.mjs`、`capability-workspace.mjs` 与 `capability-actions.mjs` 统一校验 `Boolean(item.tool_id)`；对无对应 DSH 业务工具的能力（如 `database_schema`，`CAPABILITY_PRIMARY_TOOL["database_schema"] == ""`）隐藏空 `<code></code>` 标签并禁用「放入研究草稿」操作，防止空工具名注入草稿。

能力中心可在市场、研究框架和事件与政策分类中找到八个股市分析 Skill。文档中心支持按方法名或博弈模型搜索。

> **2026-12-02 常驻状态与维护提示兼容**：`/api/research/resident` 与 Automation 围栏同步读取 `<home>/resident/service.json`、`.rwb-release.json` 与 `deploy-journal.json` 返回 `revision`、`maintenance` 与 `alphadesk_qa`，前端页面与交互流程保持不变。

基金、指数与其他研究台查询若引用了已失效的旧会话，首次请求会在受理前返回专用错误。页面重新创建当前账号的查询会话并重试一次，历史快照继续由原会话权限控制。

能力中心的技能按发布分类筛选。「状态 → 当前可用」查看通过当前账号预检、可直接加入草稿的技能；快览显示暂不可用原因和场景专用入口。投资大师分国内、国外两类，使用前可核对案例资源所需的模型工具能力。详见[技能指南](manual/pages/guide-skills.md)。

数据源研发进展条目记录 A 股四个具名七域工具的交付状态，调用方式在文档中心维护。

设置中的既有文档卡片改名为“文档中心”，链接地址保持原 index.html，
从该页进入快速开始、指南、参考与设计；不修改数据来源设置、业务表单或权限流程。

研发进展新增“WeKnora 复用 DataHub 已配置来源”待验证条目，只描述候选能力和未完成的
CI／部署状态。现有数据源设置、权限确认和页面交互继续复用，见
[金融 MCP](research-web-finance-mcp.md)。

问答中打开长网页或档案时，执行器可用工具返回的位置继续读取，同一来源在引用列表中保留原身份。

受管 Docker 发布维护期间，新写操作返回 `503 release_maintenance`；已接纳的研究继续完成，队列等待而不重复提交。没有新增发布按钮，普通 Native 界面不因未启用的 Docker release 合同改变。

单轮知识范围由原消息 API 的 `Prompt.knowledge_scope_id` 和明确动作接入，Host 校验新会话首轮与持久 grant；本次未增加设置卡片中的 scope 选择器或改变普通 current 检索界面。0004仅为未应用的上游 WeKnora 详情页上传校验资产，不据该文件宣布现役界面或浏览器上传已通过。见[资料合同](research-web-weknora.md#host-批准范围的单轮研究)。

Research Bot 历史 Run 继续展示冻结来源，后端同时保留本次 Radar 资料采用的缓存标志或源批次时点。

Research Bot 从主导航进入，提供配置、启停、立即运行及分页历史。新建或编辑保存后处于停用状态。列表显示最近一次运行摘要，打开历史后才读取该 Bot 的冻结来源。

市场二级原入口保留；总览可逐日滚动并选日，历史行情须明确进入，研究工作台收纳首批资料预检与执行。

市场二级模块栏恢复五个可见入口：综合总览、行情分析、沪深北行情、板块与资金、研究工作台。
统一导航激活时仍隐藏内容内重复tabs，旧三个页面的显式view深链与完整业务控制器保持。
回归必须包含真实全壳层及实际CSS，不能仅用独立组件证明入口可发现。

## WeKnora 数据设置卡片（2026-11-06）

既有 `#/settings/data` 在研究仓旁挂载 `knowledge-settings.mjs`，不新增导航分类。用户先自行在WeKnora用真实邮箱注册，再从RWB卡片以邮箱／密码登录已有账号；原JWT高级绑定保留，空间ID仍为正整数字符串。密码／JWT提交即清空；密码不保存，仅JWT沿受保护凭据后端持久化，不进入草稿、浏览器存储、日志或原始错误显示。卡片读取本机绑定和同步状态，显式读取知识库后选择自有库；启用／停用及立即扫描均要求明确动作。状态展示固定目录、current／pending／error计数、最近扫描和有界跳过原因，失败保留错误码和旧current；切换账号不能承接旧同步配置。忙碌时拒绝重复提交，离页销毁并忽略迟到响应。管理链接只允许安全HTTP(S)，远端库名转义。配置、连接、模型、零生成及完整报告各自显示实际证据，不由已绑定状态推定通过。[资料合同](research-web-weknora.md)

## 左侧导航与账号权限（2026-12-30）

左侧图标栏仅保留业务模块（FinGPT、今日、市场、资产、情报、逻辑、策略、报告、成果、专题、能力），悬停或触摸带子菜单的模块图标可展开菜单。键盘聚焦图标后按 → 或 ↓ 进入菜单，用 ↑ 和 ↓ 选择可见项，按 ← 或 Esc 返回图标。设置与账号统一保留在顶部右侧齿轮与账号入口，不在左侧栏重复展示；设置或账号浮层打开期间，左栏保留原业务模块高亮，关闭后返回原业务页。

- **资产**将全市场看盘 `#/assets/search` 与自选终端 `#/assets` 分开高亮。指数、基金、债券分别进入 `#/assets/indexes`、`#/assets/funds`、`#/assets/bonds`。债券沿用原有功能限制。财务、股东、公告等详情需先选标的。
- **报告**按工作流权限显示入口。有权限时可选我的报告、团队报告、本机报告、模板与规则、观点复盘。受限账号仍可访问团队报告、本机报告和团队模板，打开报告首页或观点复盘链接时回到本机报告。报告运行详情从对应报告进入。
- **能力**提供技能、我的技能、插件、连接器、添加 MCP 和连接状态。添加 MCP 与连接状态分别使用 `#/skills?kind=connector&view=market` 和 `#/skills?kind=connector&view=connections`。
- **设置与账号（右上角入口）**沿用设置页的分组和权限。服务器模式下，所有登录账号均可打开数据源，只有管理员可见用户管理、安全与审计。独立本地环境另有本机应用、热点与事件两个入口。`#/operations` 对应运行与用量，`#/progress` 与 `#/progress/changelog` 共用研发进展入口。活动历史 `#/history` 可直接打开，已删除记录从历史归档进入。**账号**仅登录后可见。

AI 资讯仍从情报页内进入。旧链接保留原有转向、筛选和权限限制，已归档工作区继续由历史归档访问。菜单可见性不替代服务端鉴权。

## RSI 真实材料上传与证据核验交互（2026-12-30）

研究草稿页（`ResearchDrafts.tsx`）与 RSI 项目选择页（`ResearchRsi.tsx`）提供账号私有的真实 PDF 上传控件（`PdfUploadControl`）与 WorkDisk 本地研报目录导入弹窗（`LocalReportPickerModal`/`LocalReportImportControl`），上传或导入成功后刷新来源列表并回显版本摘要。RSI 六阶段工作台（`src/rsi/` + `styles/rsi-workbench-m2m4.css` + `styles/rsi-evidence-polish.css` + `styles/rsi-workbench-m5m7.css`）在 2026-12-30 Wave 6 完成步骤 2–7 统一壳层与视觉重塑：项目入口升级为极简细线编辑行（清理标题与样品/真实徽标、原文件名与哈希沉入 `data-tooltip`、`进入研究 →` 操作按钮），步骤 2–7 顶栏统一配备主 CTA 与内联操作抽屉（`.rsi-inline-action-panel`，空态自动展开）、步骤 4 精简复核摘要及底部统一折叠工具区（`.rsi-utility-footer` 收纳 `<Results>`、次级表单与停止恢复），并在主视区分别挂载：M2-A 原文分屏核验台（`RsiEvidenceWorkbench`，默认内嵌真实 PDF 原页预览并可切换纯文本逐字 `<mark>` 高亮、单行横向翻页器、全中文类型标签与紧凑缺页区间、关键要点优先与结论先行折叠摘录卡及 `chunk_pages` 长研报分段提示）、M2-B 60 个月数据覆盖矩阵（`RsiCoverageMatrix`，新增就绪度诊断汇总条与 12 类中文化投研指标分组标题、保留 `data-tooltip` 溯源与纯中文时点文案）、M3 策略复现与三版本对照（`RsiReproductionCompare`，新增 `<FinGPTInteractiveChart>` 仓位时序、广发五维度触发统计与 2026-12-31 Wave 8 `理论净值走势` 三视图活图、4 列量化 KPI 与理论绩效细线带、分年度收益对照表、动态副标题、单版本紧凑空位布局、可滚动粘性表头周期表与含 `technical_indicator_timing` 经典技术指标择时的五模板拆解）、项目页与工作台 `⋯` 菜单挂接管理员自助授权与月度数据源绑定抽屉（`RsiAdminGrantDrawer` + `styles/rsi-admin-drawer.css`，非管理员清晰 403 提示，内置一键 AGY Neon 授权与本地 SQLite 市场摘要绑定）、M5 一键 ETF 自动回测（`RsiBacktestPanel`，新增 4 序列双视图交互净值曲线活图与历史回放回退、4 项量化 KPI 细线带、单行紧凑配置条与可折叠交易成本口径、纯中文六维归因及三栏净值、SHA256 沉入徽标 `data-tooltip`）、M6 模拟驾驶舱（`RsiSimulationCockpit`，急停/凭据/对账横幅、四条件冻结清单与月度事件时间轴）及 M7 偏差到单因子改进卡（`RsiImprovementCard`，强制 `activated: false` 护栏与 `correct` 反事实影响视图），全量遵循 `UI_STANDARDS.md` Token 约束（0 新增裸 `px`/色值违规）。

## 统一模块导航（2026-11-06）

所有业务页面采用一级入口、可独立折叠的二级模块栏与内容区。一级栏保留改造前普通页面68px、Claw桌面72px的窄栏，图标在上、名称在下；不得随新增二级栏扩为横排文字菜单。一级栏不随二级折叠，研发进展仍在底部，账号仍用个人头像。导航元数据与原设置／情报／资产定义共用，旧Hash、兼容映射、过滤及详情参数保持；研发进展切换概览／日志保留适用模块过滤，清除不适用条目及月份。

普通页面按账号、模块保存浏览器折叠偏好；存储损坏／不可用默认展开，后续修改保留内存并日志记录。FinGPT／Claw继续复用原会话偏好、置顶、项目、历史和完成提示，不迁移业务状态。视口不超过 65.625rem 时二级栏默认关闭，打开／收起／遮罩／Escape／选择含当前链接均可关闭；Tab约束在打开抽屉内，关闭后回焦到展开按钮，桌面偏好不变。一级68px窄栏持续可切换模块，遮罩及二级抽屉从一级栏右缘开始。

模块级旧导航在统一壳内由样式隐藏，独立renderer的原接口保留；筛选、月份索引、行情周期、研究档案锚点、项目内标签等内容控件保留。能力类型和子视图、AI资讯频率及采编权限改由侧栏统一投影；服务器仍独立鉴权，UI偏好不保存业务数据或秘密。原运行与用量／框架等单视图页面也显示真实入口，不补造页面。

一级本地SVG图标分别为对话、分层、文档、地球、K线、雷达、报纸、结构图、烧瓶、工具格、日历时钟、仪表盘、里程碑、齿轮；加载时检查名称有效和主项不重复，单测另核轮廓唯一。未知业务图标原fallback合同不变。无新后台API、依赖、字体、配置或运行节点。

浏览器脚本 tests/e2e/research_web_module_navigation.mjs 使用临时loopback服务和现有Playwright/Chrome，不读取正式账号或服务；记录真实UI在1440／1280／768／390及浅深色的布局、焦点、偏好和权限显示。夹具中既有行情刷新请求只返回空资料，不执行采集。源码交付与现场部署、他平台原生验收分别取证。

## 研发进展与更新日志

北交所股票查询条目按待验收展示，仅覆盖显式 `920xxx.BJ` 的报价、公司概况和日线。来源实际可用性仍以单次查询结果为准。

普通账户进入[试点个股概览](research-web-asset-research.md#个股估值试点)时，只通过[多用户估值接口](architecture/research-web/04-api.md#多用户个股估值)读取共享存量。该概览暂停行情条和盘中自动刷新，打开设置浮层时仍保持暂停。离开后恢复定时刷新，已有数据显示时不额外请求，首次加载不强制刷新。试点概览不支持 F9，查看 F10 公司档案请点击「资料」。个人查询由用户点击发起，结果仅存于当前页面的估值控制器，切换证券、离开概览或退出登录时清空。隐藏页面会清空结果，恢复可见或从往返缓存恢复时只重新读取共享记录。成功登录、发起退出或成功吊销个人令牌时，同源且相同部署路径的标签页通过广播和存储事件接收固定失效信号。个人估值请求返回 403 时提示核对账号和设备的试点授权以及本人 Wind 权限。会话失效时单独提示，重新登录不会授予试点权限。个人查询取消、超时或收到 5xx 响应时不自动重试。即使网关返回空内容或非 JSON 错误页，也提示扣费情况未知、重试可能重复扣费。存储仅写入 `invalidate` 后立即移除，不携带身份、会话或查询内容。广播不可用时失焦也会清空个人结果并停止等待。下文的默认观察和历史任务流程适用于原研究入口。

侧栏底部的“研发进展”对普通模式与账号模式用户提供只读入口：`#/progress` 展示各功能最新进展，
`#/progress/changelog` 展示历次交付。沿用现有主题，按日期倒序分组，提供状态／类型、模块筛选及月份索引；
窄屏收起索引。查询参数 `status`、`kind`、`module`、`item`、`month` 保留筛选、详情与定位，支持刷新和返回。

`app/research_web/ui/progress-data.json` 是随静态资源交付的内容真源，不在线查询 GitHub 或任务账本，
不运行研究。顶部标注快照日期；功能最新状态与历次交付通过稳定 ID 关联。计划中、开发中、待验收、已交付
为主状态，暂停／取消保留记录，阻塞另说明原因和下一步。条目包含来源、负责人、范围与用户收益。
公开金融 MCP 条目使用既有 `status=validating`、`activation=disabled` 分别表达待验收与尚未启用，不把隔离样本或源码合入写成生产接管，也不新增页面布局。

A 股研究数据源条目链接仓库维护清单，记录股东户数历史与七域工具缺口，采用同一待验收状态。

“已交付”须有 PR 合并及 Constraints、Web Checks、macOS 安装依据；缺项不能认定交付。
详情分别说明版本包含实现、适用平台、启用情况和业务限制，不认证真实模型、环境启用或其他平台支持。
首批核对 PR #247、#246、#264、#268 及成功 checks；本页面首版自身保持开发中快照，后续才据正式回执更新。

`progress.mjs` 负责验证、筛选和纯文本渲染，通过原 `safeLog` 记录脱敏加载状态。加载失败支持显式重试，
无效内容拒绝展示，未知条目与筛选无结果分别提示。只允许本仓库 PR、CI 和文档链接，不执行 HTML，
不展示本机绝对路径或秘密。字段完整性检查不能替代人工核对证据。
`node scripts/check_product_progress.mjs` 校验内容与 Changelog 生成区，`--write` 仅更新该区并保留旧历史；
维护要求见[任务流程](AGENT_WORKFLOW.md#研发进展维护)。安装 CI 核对新增资源字节。
账号主实例若仍固定旧 UI，须受控升级才有新入口；本任务不改变其固定资源或常驻服务。

## 策略验证

策略模拟的「策略验证」以 `#/simulation/strategies` 打开。用户上传冻结行情包、配置规则并运行后，可在同页切换历史运行，查看下跌率、卖出胜率、相似对照和分页逐笔。参见[策略验证](research-web-strategy-validation.md)。

## 事件时间线与策略研究入口（2026-11-04）

原研究情报增加时间线视图，策略模拟增加事件研究和研究评分视图；复用产品壳、认证请求和账户生命周期。界面分别展示来源／相关性待核验、人工确认与冻结、输入覆盖、独立测试和当期资格，不把历史下跌频数显示为预测概率，也不把缺项当中性分。

加载、来源受限、提交未知和正式资格阻断均保留可读状态；浏览或切换页面不取代明确写入动作，不启动模型或来源日程。ETF工程模拟、Gold／Dollar和报告生产保持原入口及准入，具体交互与接口见[事件集成合同](research-web-event-research.md)。

账号菜单仅在服务器明确返回 `mcp_readonly_enabled === true` 时显示“已授权应用”，登录页由服务器生成受限 OAuth 返回路径；普通退出仅结束浏览器会话。入站服务默认关闭，选材同意与应用撤权独立于研究页面，原生宿主尚未验收。

## 专业 Agent 协作研究（2026-10-28）

FinGPT 原研究模式选择增加“专业协作研究”（`research_mode=specialist`），不另建工作台，也不自动把普通问题转换为多 Agent 任务。`composer.mjs` 通过独立 `specialist-panel.mjs` 渲染预算；`core.mjs` 沿原会话创建、草稿与提交链处理明确确认。Token 保守准入额度为 1–2,000,000，模型调用上限为 1–48，并发为 1–2，自动执行为 1–1,800 秒，计划修订为 0–2 轮。新建草稿的初始未确认 Token/调用额度分别为 200,000/12；确认框默认不勾选，修改预算或切换模式会清除确认。离线原生请求样本中，28 个工具、persona 与问题已需首次预留至少 48,613 单位，真实提示词和历史可能更大。Token 预算是保守准入额度，实际用量以原生回执为准；不是人民币费用上限。恢复既有已确认预算时保留原数值和原幂等请求，不以新默认覆盖。费用上限尚未确认时不应启动。Claw 与既有快速／深入／Agent 模式保持原入口和行为。

发送时冻结 `specialist_budget` 与原请求签名、幂等键一起存入账号命名空间下的草稿。网络结果未知、刷新或导航不会自动重发；明确再次发送同一请求时沿用原正文、预算和幂等键。账户变化禁止旧 controller 继续发送或续跑。预算超界或未确认时，前端拒绝会话创建／发送，后端仍独立校验，浏览器状态不授予权限。

`app.mjs` 在原会话消息区前挂载协作状态，读取 `detail.specialist.active_plan`、计划历史、按原生 child 绑定的尝试及模型请求账本。展示计划版本、当前节点状态、失效成果、部分结论与产物引用，截止时间按上海时区显示。取消待确认、请求接受未知和用量未知分别保留；金额没有可信报价时保持未知。节点齐备／可读草稿不代表研究质量通过或正式定稿。所有节点名称、结论、限制和引用作为转义文本渲染，不执行模型输出或生成任意文件链接。

“核对状态”只刷新当前会话。“确认后续跑”须用户点击并明确确认，向原会话 `/specialist/resume` 提交 `{confirmed:true}`；在途节点、未知模型请求或后端 `can_resume=false` 时不提供续跑准入。续跑创建关联的新尝试，不自动重发已受理或接受状态未知的请求。整体取消继续复用原停止操作，取消回执不表示子 Agent 已结束。恢复、节点执行和中断仍由 DSH 与 Host 合同控制，界面不持有第二套调度循环。

离线行为回归见 `tests/javascript/research_web_specialist_ui.test.mjs`，覆盖预算准入、未知提交恢复、账号／导航隔离、显式续跑、真实账本形状与安全展示；这些测试不替代真实 DSH、浏览器、供应商费用及 Native/Docker 验收。

导入控件按owner与当前draft实例双重绑定；账户切换清空旧原生FileList、File/字节/选择/确认键，A→B→A不会恢复旧文件或接纳旧响应。同owner局部更新和未完成File读取仍保持。

`#/assets` 自选表格工具栏的「筛选代码或名称」只在当前板块或最近浏览中匹配代码和名称，支持全角输入和英文大小写。筛选时显示匹配数与总数，保留列排序并暂停拖动排序，避免按部分成员重排整个板块。原选中项不可见时，日线预览自动跟随排序后的首行，无需点击。没有匹配项时隐藏图线。按 Esc 或切换板块可清空筛选。要查找尚未添加的证券，请使用页面搜索或列表下方的添加框。

自选首建/新建列表成功后，通过账户绑定的原metadata读取刷新目标选项；即使同一证券观察走sameAsset路径也不会沿用空目录。局部更新保留导入节点前同步新data-lists，已有目标仍存在则保留，不自动切换到新列表；原File/草稿保持，切换目标必须重新冻结。

自选CSV入口在资产观察“更多 → 自选与最近观察”，完整行预览后显式消歧/skip，再重新冻结确认追加。保留原自选、当前File和选择；状态/错误中文，390px浅深色和键盘均沿原样式，原More使用现有disclosure状态恢复，app.mjs入口不增长。完整格式/账户/并发及限制见[自选导入](research-web-watchlist-import.md)。

报告操作接线由独立report-operations.mjs承担，防跨项目迟到响应及重复提交；主app.mjs必须保持在既有256KiB静态健康正文预算内，Node回归读取实际入口字节验证。预算包含恰好256KiB，不附加测试专用的2KiB预留；原ServiceManager读取limit+1并拒绝超限，product／exact_limit／over_limit三项回归分别核对实际文件、边界可读与超限拒绝。

### 报告工作台和期次编辑

工作台可见的引用受权限过滤。列表为空时，不能据此判断更正与定稿无关。当前页面不提供人工解除更正暂停的入口。

从 `#/reports` 进入工作台，按待我处理、执行中和最近完成查找期次。固定报告（`?view=workflows`）管理项目与日程。报告库（`?view=library`）查看项目稿件、本机和团队研报，并集成多维统一报告库检索（空间/标的/行业/关键词及权限一致性过滤）与跨期观点验证复盘及「最早判断溯源」时间线查询。模板库（`?view=templates`）集成智能模板库（支持从单/多期历史报告或上传文件及配套底稿提取结构、固定/动态槽位与数据候选，按三级粒度与六维筛选，编辑纠偏、集中确认数据绑定与图片原图保留、基于新底稿发起跨期智能更新并跨项目组合建稿）、风格与长期规则库（支持手动创建或对比初稿与人工修改提炼待确认建议，用户确认生效后自动带入后续期次与外部 Harness 改稿）及团队只读模板。工作台与项目稿件沿用报告工作流访问权限。原 `#/reports/:id` 的 production、configuration、history 及 run 链接继续定位项目和历史期次。

1. 在工作台点「新建」打开统一五模式创建弹窗，支持从零创建、上传旧稿（`.docx`/`.pptx`/`.xlsx` 及可选 `.xlsx` 底稿）、使用项目模板/智能模板/团队模板、从已有研究成果（资产观察、研究档案、策略验证、研究框架）创建，以及从历史报告更新；也可从历史文件点「新一期」或从模板库点「组合建稿 / 以此创建」预填带入。同一期次的重复请求返回已有草稿。编辑地址含 `run` 和 `view=edit`。
2. 编辑器支持「三栏」「全屏」「对话预览」三种布局与左右侧栏独立折叠，按文档类型（Word / PPT / Excel）和审阅场景在当前账号下自动记住偏好。左栏切换文件、大纲与来源信息，中栏搜索和修改段落、表格、图表数据点或 PPT 图表的位置与大小。选择图表数值可查看系列走势。右栏调字号、加粗、对齐和 Word 段后间距。在文件历史可下载各版原件。

   保存后选中正文，在「外部 Harness Agent」选择连接并填写要求，点「直接改稿」。返回结果自动保存为本期新版本。若当前期次来自跨期智能更新，右栏同步显示「智能更新核对」清单（展示更新数值、可编辑原生图表、保留原图、指标正负反转告警及受影响段落/标题的定位与采纳/忽略）；人工修改正文后亦可一键「沉淀本次修改为长期规则」生成待确认建议。在固定报告「规范与日程」页可配置 L0–L5 研究深度、研究所 13 组分工、能力四档约束（必用/推荐/可选/禁用），组合条件触发、自动诊断备选接力、模型策略、报告/章节费用时间预算，8 维质量检查与审阅定稿模式，以及空间归属（个人私有/团队共享/项目共享）与默认权限策略；在生产页与编辑器右栏可随时追加单章节研究所协作/提升研究深度，查看条件去重次数、中断接力轨迹、分口径费用账本（实际/估算/未知）与超预算熔断提示，查看 6 项独立状态条、运行 8 维自动质检（支持原稿段落定位、一键采纳修复与非阻断缺项带说明放行）并在问题/差异/批注视图间切换，还可管理细粒度共享授权与撤权、主笔分章协作派单、并发合稿冲突采纳与实时权限/Agent 引用边界检验，配置与执行可复用多目标交付方案（支持按目标区分渠道与内容子集、查看逐目标版本回执及仅重试未成功目标），或一键「保存为生产流程」沉淀为可复用的固定报告 Workflow。等待期间可以撤销任务。其他窗口修改同一文件或送审会结束任务，迟到的结果无法覆盖新稿。

   - 选择个人 MCP 连接后，外部编排器通过[局部改稿工具](research-web-mcp-facade.md#报告局部改稿)取稿和回写。可关闭页面，返回后查看最新版本。
   - 使用同步 Webhook 时，在固定报告的「规范与日程」中选择 Webhook 并保存项目接口，可关闭定时日程。编辑器显示目标主机。RWB 服务端向该接口发送 `rwb.report.edit` 事件，`report_edit` 包含任务、期次、文件、摘要、对象、要求与原文。接口应在 90 秒内返回含相同 `task_id` 和改后正文 `value` 的 JSON 对象。仅返回接单回执的异步执行者可用 MCP 方式取稿。若在发送前离开，重新打开期次可点「继续发送」。已发送的任务可撤销。
3. 添加本期 Excel 底稿，核对数据来源后点「按引用刷新图表」。有外部链接的图表按原文件名匹配，涉及多份底稿时逐份选择、刷新。支持工作表单元格和指向单行或单列的静态命名区域。选中底稿缺失的数据点和动态区域保留原值并显示数量。公式展示上次计算结果，输入修改后须在 Excel 重算并回传。联动图表更新的是 Office 图表缓存，外链工作簿仍需一同核对。
4. 在支持本机文件访问的浏览器中点「另存并关联副本」，保持当前文件打开。保存后按内容摘要同步，送审或切换前点「同步并断开」。手动回传时选择本机稿所依据的版本。不同属性分别合并，同一属性冲突时选网页或 Office，原件结构不匹配或来源之后已有另一份原生回传时，下载最新版重新核对。
5. 搜索 `{{` 填完模板内容，提交审阅。退回后在原稿修订，定稿锁定文件摘要并提供下载。人工审批与自动数据、质量检查分别记录。交付范围为本期下载，团队发布沿用现有入口。

九包前端消费（2026-10-27）扩展原研究场景抽屉与能力详情：当前账号材料选择、Host 固定方法的类型化参数、显式时区、只读资格预览、逐来源缺口、明确准备草稿，再沿原 Send。真实文件保存、计算状态与研究质量分别显示；未知创建只查询原 key，资产档案仍先预览再归档。布局／主题／原八场景与基金交接保持，真实模型与常驻部署另验，详见[九包前端合同](research-web-pack-ui.md)。

研究场景首批（2026-10-27）沿现有资产／资讯／FinGPT／Claw：搜索选择八场景、明确身份／截止和资料、查看冻结方法与缺口，再进入原草稿，明确发送后才执行。原基金／主题快照交接和图表保持；原草稿文字保留，不将别的对象授权带入新目标。资产页增加来源绑定摘要、2–5个明确对象的可比观察和待核验产业声明，支持本人研究资料选择／窄导入、原件定位及同材料继续研究。未知时间、无资产关联、筛选无匹配、来源失败、未发布／禁用方法和未知受理分开呈现；关系与摘要不自报质量通过。源码定位和实际隔离浏览器范围见[场景交接](research-web-scenario-handoffs.md)、[资产研究资料](research-web-asset-research.md)及[本轮报告](../.ai/reports/2026-10-26-seek-alpha-core-parity.md)。

分钟图在窗口失焦或指针于图外结束时终止拖动，恢复后十字线仍可选历史分钟；监听随实例销毁解绑，隐藏图层不刷新。原日周月监听保持。

“分钟K”横排直达按钮含1/5/15/30/60/120分钟，使用独立图表实例，保留原分时、日周月K、视区、副图及筹码。显式+08时间戳不套日线日期去重或1m月线别名。复用原MA/BOLL/裸K及十五类OHLCV副图，一套底部时间轴。分钟筹码仅桥接同因子版本日线，截至所选分钟前一交易日；缺底稿时说明，不虚构分钟换手。分钟右键区间统计未接入，原日周月区间工具不变。

资产页新增分时，默认最近实际市场数据日；不跟随K历史指针。价格/计算均价/分钟成交量联动，一套底部时间轴；切换日/周/月恢复原K实例/范围/选日/副图/筹码。分时按需读数，不声称持续实时。失败可重试，刷新失败保留旧快照并标记；成功空结果清图。分钟K另经封闭入口读取，验收与部署分别留证。

天软新股票报价快照的vol单位经来源字典核实并传到投影后，右侧成交量与主图/成交量副图统一采用100股/手和两位万/亿展示；不在前端依来源名称、数量级或另一快照借单位。旧单位不明快照仍保持原值与缺口，显式刷新报价生成新快照后才按经核实单位转换。布局、图表计算、原量额和历史证据不改。

冷 Host 的来源活动不再因尚未发生来源操作而缺字段；这是原 resident 状态的初始化修复，没有新增页面或恢复按钮。来源处理中仍为忙，真正缺失/异常见证仍为未知；不能把旧实例的 Wind 未确认状态显示成恢复成功。

Wind 分项活动见证属于现有 resident 状态的诊断字段，本轮不新增页面或恢复按钮。只读 inspect、私有无强杀构件及离线测试不能在 UI 中显示为恢复成功、周报完成或正式定稿；完整事务与旧实例恢复仍未实现，日程维持原关闭状态。

周报真实数据通过与写作提交状态分开：预检拒绝不表示模型已受理；实际RPC未知保留待处理且不自动重发。旧未知原失败及采集时间保留，recovery缺证单独记录。用户已选旧Run保留，新发布版本手动验收；历史状态与关闭日程保持，代码/CI成功不能显示正式稿。

经单独批准结束旧Workflow等待后，列表与详情显示“已结束等待（模型结果仍未知）”，保留质量、定稿、快照和Claw证据入口，隐藏该记录的重试和取消操作。普通取消记录仍保留原展示；此控制态不表示模型已取消或报告已经通过。

资产行情条固定为“收／幅／开／高／低／均／量／换／振／额”，金额只写万／亿，两位小数；币种和原单位保留title。均价与开高低收同样相对前收盘着红/绿，平盘、缺失及无有效基准保持中性。已识别沪深北股票且来源明确为股时，量、成交量副图/VOL/MA与右侧已确认单位报价统一按100股/手展示；未知单位和非A股不猜倍率。原始OHLCV、复权、周月聚合、指标、筹码及冻结快照不改，股本和财务金额保留原单位；只改展示投影，无新依赖、服务、路由、节点或研究引擎。

全市场组合表单对同值 input／change 幂等处理，避免已聚焦控件替换时的同步渲染重入；真实值变化仍立即使旧预览失效。CSV 校验预览和显式确认保存继续分开，未确认的验收输入不进入持仓快照。

华安周报详情区分正常生产与显式历史验收入口；历史状态和不可正式定稿标识不能被同版本/同来源的质量通过掩盖。Word与HTML标签由Host生成，前端不能替模型或文件认证；历史manualAccepted为false，定时保持禁用。

## 今日发现（2026-10-23）

规范入口`#/intel/discovery`位于研究情报；沿确认v0的主题列表、证据工作区与侧栏落真实资料。页面GET不分析；首次新研究/跟踪抽屉先GET selection核对所选事件完整详情，取得独立scope feed后才能freeze/save，源失败禁用后续动作；未知或已prepared仍沿原身份。研究先准备冻结再确认执行，跟踪先保存禁用草稿再单独开启/暂停。显示第三方已有判断、来源时点、空/失败/陈旧/未知与实际冻结清单，不补反证或传导事实。主题/资料/期限变化及离页使异步票据失效，写入未知保留原请求只查询；详见[完整交互与资料合同](research-web-discovery.md)。
桌面主题列表限制为`min(640px,65vh)`并独立纵向滚动，列表标题最多三行；详情保留完整标题，窄屏继续水平切换主题并解除列表高度限制。


全市场终端v2采用已确认A紧凑布局：顶部周期状态，分组／搜索／账号常用指数，国证规模×成长价值矩阵及可展开六维证据；原三页签、行情筛选分页列设置CSV、板块联动和资产跳转继续保留。初次可见未暂停且仅旧12缓存时通过POST有界升级terminal-v2；分时默认上证指数、沪深300、创业板指三条，保留后续显式选择。个人组合手工／CSV预览后显式确认，未选风险约束、未知来源或陈旧报价不输出当前资产总值／仓位金额；金元接口待确认。

2026-10-23：全市场总览增加确认涨停/跌停及限价未知覆盖、昨日同当前股票池成交额与来源快照/缺口；行情行标涨跌停，CSV保留逐股限价。板块与资金展示五类日线金额的真实历史表，本次来源日数与最多30日留存分开，历史缺失不补造，原刷新/暂停/迟到响应保护保持。 具体来源、缺口与缓存合同见[DataHub](research-web-datahub.md#无会话全市场数据)。
华安详情明确显示运行版本及冻结来源；当前 Excel 验收摘要不借用旧 API 的 passed/finalized，历史记录仍可查看。Excel 日程入口禁用且后端拒绝；正文事实显示市场截止与实际冻结时间。

## 资产行情精炼布局（2026-10-23，已批准 v0）

正式组件采用连续工作区，不携带预览注入脚本。名称/代码/报价同基线，右侧搜索与更多；工具条与历史读数在宽屏跨整行，交易/估值指标与K线绘图区顶部对齐。移除空概览（旧 overview 链接显示财务）、来源选择、已加载提示、独立均线开关、视区按钮及独立日期行。图表滚轮、拖动、范围滑块、点击和方向键仍有效；End选最新日期。研究页签仍局部更新，不重建图表/跳顶部。

历史读数按 Wind 将涨跌幅与涨跌额合并为一个“幅”：`幅 -0.21%（-0.58）`，保持红涨绿跌、零值中性和两位小数；缺少上一周期收盘时显示“—”。日/周/月仍相对上一同周期收盘计算，振幅保持独立字段，原始行情、冻结快照和图表交互不变。

数据与计算说明集中在“更多”，保留来源、日期、报告期、请求/实际范围、单位与限制；错误和缺失状态不隐藏。筹码标题保留“估算”，统计和龄分层共用同一截止日；高低边界标线保留，标签简化避免碰撞。股东、财务和资讯仍保留原字段及原文访问，空结果不撑满屏。

大数值按原单位换算到基数后，绝对值达到1亿用亿，否则用万，均两位小数；例如19482409.24万元显示1948.24亿元。量额、股本、资金与营收/利润使用此格式，价格/比例/倍数不缩放；未知币种不猜元。原JSON、计算和冻结元数据保持。已有完整历史切换复权仍请求全部范围；明确天软来源的旧快照会自动构造独立完整版本，未绑定来源或失败/未知任务不自动重发。≥1280px显示主图/筹码/240px指标栏，960–1279px指标抽屉，<960px筹码下置。字体/间距沿已批准规范，焦点与44px窄屏触控保留。


固定公开indices仓库桥保持市场页请求和原字段语义；GET只读市场缓存，POST仍真实刷新。响应可附加真实warehouse状态元数据，当前不新增按钮或自动采集，也不把旧仓命中显示成新上游刷新成功。其余分区、行情筛选和完整导出不变；完整性/失败保留及个人profile撤销边界见[DataHub](research-web-datahub.md#无会话全市场数据)。

全市场缺口修复（2026-10-22）：股票列表增加东财官网 f292 交易状态；同身份、同日单股接口有界补取空成交额与停牌参考价。停牌、未上市单列，不计平盘；已上市股票成交额全部覆盖后才合计。沪深大盘日线资金改用已实测访客端点，使用自己的来源、日期、采集时间与返回行数，不沿用板块元数据。无新依赖、来源权限或研究会话；原 Host/MarketService/DataHub/东财拓扑不变，现有图及 API Atlas 不重画。


2026-10-22 MCP隔离：仅macOS固定离线Python在新增权限、policy/runtime/安装树/schema复审后条件开放；逐次重验并在受管Seatbelt内执行。Node/npm、其他平台、凭据环境、网络和子进程需求保持受限或失败关闭。解析前字节/连接时限与真实进程回收分别核验，回收未知保留准入栅栏；固定远程及非受管Native维持各自合同。具体包就绪不由Doctor入口存在推断。

2026-10-22 能力中心插件页接真实 Host 生命周期：ZIP 文件预览、默认不勾选权限、审核/启用/撤权/回滚/删除、版本支持表、MCP 确认及服务端管理员审批队列；server 模式按真实角色显示操作，后台仍独立校验。状态未知、MCP 升级 deferred 和 runtime discovery pending 明确可见。详情见[插件合同](research-web-plugins.md)。

插件页的“待审工具调用”按当前插件组件和当前用户会话刷新、批准或拒绝单次调用，使用插件专用端点，服务器不开放普通MCP管理路由。切换范围、插件版本、组件或导入新包会清空旧确认、工具快照和调用队列；过期响应不得回填另一个上下文。会话授权与单次批准分开显示，批准不代表取数或研究成功。

## 全市场概览

2026-11-06 综合总览接入说明见[市场首页合同](research-web-market-dashboard.md)。裸 `#/market`
和普通首页进入三地综合总览；下面原“总览”功能完整保留为同页“行情分析”，显式
`#/market?view=overview` 继续直达。沪深北行情与板块资金入口保留，研究操作进入二级工作台。
新首页读取 global-v1、真实事件与服务端六维资格，缺项和正式未启用状态明确显示。

一级入口 `#/market` 位于资产观察之前，`view=overview|quotes|sectors` 分别为总览、沪深北行情、板块与资金。总览显示版本化指数目录（终端v2为24个，旧core-v1保留12个）与分时对比、完整股票池广度／成交额／涨跌分布、行业和概念热力图及涨跌榜；行情表支持交易所／板块、代码名称、排序、分页、列显示和 CSV 导出。板块点击先取得成员，再与同一行情快照交集，无法匹配的成员数明确显示；股票和指数复用 canonical 身份进入资产观察。

市场广度的主要家数及比例条均按“下跌 → 平盘 → 上涨”（绿／灰／红）排列。比例条分母仅为这三类有效报价家数之和，并在条下明示；缺报价、来源确认停牌和未上市在独立的其他状态行展示，不计入分母，也不合并为平盘。三类家数有缺失或无效值时不绘比例；有效报价为零时保留零家数及无比例提示。完整股票池、成交额、排行榜与后端快照口径不变。

行情30秒、板块资金60秒刷新，仅页面可见且有效交易日历确认的交易窗口自动执行；支持手动刷新、暂停，隐藏和离开页面释放订阅。来源、行情时间、采集区间、覆盖数、partial、stale 和本次错误逐区展示。停牌、涨跌停与昨日成交额缺少可靠口径时保留缺口，不将缺报价计为平盘，不显示模拟评分或曲线。浏览市场不会创建研究会话。

短搜索结果或空结果时，“显示列”菜单仍可在行情卡片之外展开，各项可正常点击；窄屏按钮靠右，选单保留在视口内，表格滚动由内层容器负责。页面取消／重进之后，旧刷新结束只能释放自身订阅，不能移除新代同条件的刷新登记或覆盖新代状态。

DataHub响应新增data_success及仓库/实际尝试元数据，前台必须区分partial、empty与failed；超时504/data_query_deadline不能显示成功或自动换call_id重发。本轮已提供可选仓库配置面板及隔离页面验证；最终整合候选的认证常驻页面与部署仍须独立验收，既有资产页及历史任务交接保持原合同。

### 财经日历

`#/market?view=calendar` 为全市场概览的独立子页。默认周一至周日，可跳到今日或前后翻页；
周卡跳转到当天明细，月历选择一天再展示明细。经济数据、新股发行、交易提醒、财报发行、
机构交易各保留自身筛选与列；顶部四项计数不随明细筛选改变。窄屏的日历和明细只在各自容器内横向滚动。

首批仅接入 FOMC、BLS CPI 和 BLS 就业官方排期。未接入或未知计数显示缺口，已观测的部分计数用
下界呈现；空白值不会被当成 0。计划日期不代表实际发布，也不推算利多利空。来源详情见
[DataHub](research-web-datahub.md#无会话财经日历)。进入日历不启动原有行情刷新，
筛选和导航变更会取消旧请求并隔离迟到结果。

## 资产观察工作台

资产观察的资产入口依次为个股 `#/assets`、指数 `#/assets/indexes`、基金 `#/assets/funds`、债券 `#/assets/bonds`，另有研究档案入口。指数页按需提交最新报价或不复权日线，展示来源、快照状态与前 30 行。报价只需要沪深指数代码，日线另需要起止日期，固定使用 AKShare。基金页包含 ETF，复用基金资料、净值、分红及披露持仓。债券页在数据合同可用前显示待接入。
沪深个股概览和入站 `get_stock_quote` 共用 DataHub 快照合同，保留原观察来源、快照与回读流程。旧指数观察链接继续读取原观察记录。商品接入另见[商品数据规划](plans/2026-11-30-commodity-data.md)。


最后核对：2026-10-22。本轮实现与实际浏览器、安装CI、常驻部署分别记录，见[任务报告](../.ai/reports/test_report_asset_interaction_data_20261022.md)。

## 管理中心信息架构、个人偏好与全局待办（R30，2026-12-26）

- **一级导航收束与固定常用项（R30.1C）**：`PrimaryRail.tsx` 与 `navigation-catalog.mjs` 在完全保留既有 `PRIMARY_NAVIGATION` 路由兼容的基础上，提供 6 个核心业务工作区、能力中心、统一管理中心入口（`#/settings/general` 及数据源/渠道/运行/模型子入口）和账号同步的可固定常用项（支持固定任意业务或管理视图）。
- **个人偏好与共享配置拆分（R30.2B / R30.7C）**：`Topbar.tsx` 挂载 `AvatarPrefsPopover.tsx`，标注「仅当前个人账号生效」，提供即时生效的个人可逆偏好（主题外观、图表涨跌色、字号密度、启动视图）；团队与系统共享配置通过 `SharedConfigDiffModal.tsx` 先展示变更前后差异、影响范围与 `saved` / `pending` / `active` / `failed` 生命周期状态，且绝不强制重启正在运行的任务。
- **启动页与左侧导航（M1）**：市场 `#/market` 和今日 `#/today` 各有独立入口，按当前页面分别高亮。启动优先保留有权访问的有效深链。空白入口首次检查到必须连接的数据桥尚未连接时，先打开数据源设置 `#/settings/data`。其余情况下按当前账号的首页偏好启动，明确选择今日时打开今日，未设置或无权访问所选首页时默认打开市场。启动时不使用无法确认账号归属的旧设备历史恢复上次视图。
- **研究入口（M1）**：从左侧导航进入「FinGPT → 研究项目」`#/fingpt?view=projects` 或「报告 → 本机报告」`#/reports?view=local`。无报告工作流权限的账号点击「报告」直接进入「本机报告」，不显示工作流入口。具体草稿与材料版本从列表或历史链接打开，打开时重新核权。
- **今日页与研究草稿（M1）**：`#/today` 分为重要风险、关键变化、等我决定、继续工作。从「继续工作」选择红利研报测试材料，核对来源、版本、允许用途、输出位置和研究时点，填写「请核对原文月末减仓规则」。预览和取消均不建项目。已有同版本草稿时可续接，也可为另一问题明确新建。保存后记下项目编号和下一步「原文核验」。
- **跨入口续接**：从研究项目 `#/fingpt?view=projects` 打开草稿，或通过 `#/reports?view=local&source_id=…&version=…` 重开原版本详情并选择续接。修改问题后按编号核对。注意同名版本 B 不能替换 A。写入失败时保留输入重试，撤权或原件缺失时只能查看获准保留的状态。测试材料不代表真实卖方研报，原有本机目录仍可单独使用。详见[研究草稿接口](architecture/research-web/04-api.md#研究草稿)。
- **研究项目后续操作（M2–M7）**：在 FinGPT 左栏选「原文证据」「数据核验」「策略复现」「研究验收」「账户回测」「模拟运行」或「策略改进」。例如 `#/fingpt?view=projects&rsi=evidence` 进入原文证据，带 `&draft_id=…` 续接指定项目。受派账号从「独立复核」进入，账号级控制见「全局急停」。仅恢复研究不会恢复模拟。材料、审批和复验要求见[研究项目操作指引](research-rsi.md)。
- **安全返回原段落（R30.5C）**：`safe-return.ts` 记录 `{ route, documentId, paragraphId, versionHash, hasUnsavedDraft }`，返回前先比对 `versionHash`，版本变更时提示差异对比，绝不静默覆盖未保存草稿。
- **行动归并全局待办（R30.6B）**：`GlobalInboxDrawer.tsx` 由顶栏触发、经 `OverlaysHost.tsx` 挂载；同根因延迟重试归并为单条待办并保留全部尝试记录，独立审批分项列示，待处理行动与已读/历史独立，深链接经核权后跳转。
- **账号与设备偏好分离及撤权清理（R30.8C）**：`device-prefs.ts` 与 `navigation.py` 区分账号同步偏好与本机布局状态，并通过 `purgeRevokedReferences` 即时清除已撤权资源标题、搜索提示、最近访问与收藏引用。

`#/assets?asset=<证券>&asset_type=stock` 保留证券身份。页头只有一个沪深北A股搜索框，支持代码、名称、简拼和键盘选择；候选来自当前账号完整目录，冷启动、旧缓存、未授权与失败分别显示。更多菜单收纳自选、研究交接等操作，页面不展示资产类型／来源参数表单；旧观察和手工API保持兼容。主图、筹码及右侧指标保留为行情区域，图下概览／财务／资金与交易／股东／新闻／公告／研究资料是真实页签，只呈现当前专题，不再跳到同一长页中的卡片。旧`view`和`#/workbench/assets`地址兼容映射到对应页签。宏观占位移除；基金数据仍有独立入口，不扩展本轮A股搜索支持范围。

选中尚无观察的证券时，先创建概览，再启动近期2自然年的规范前复权历史任务，默认可见120条，不要求先填查询参数。已有观察先展示快照；概览取overview／valuation，财务取financials／valuation，资金与交易取activity／margin，股东取holders／holder_details，研究资料取research／industry／events。新缺失的资金／两融无显式日期时按上海时区持久化近60日范围，events由保存的截止日或当日派生60日业务区间；财务仍按报告期读取。普通区块15分钟内复用相同来源及范围，过期后台更新时保留旧值，失败可逐块重试；新闻与公告走独立入口。同资产切页保留历史行引用和图表实例，只局部更新专题；证券或账号切换取消旧读取并隔离迟到结果。

“来源与口径”默认收起，按当前封闭区块动态列出已取得／待加载／查询失败／未接入，不再固定八区分母。成功读取的空结果可计入已取得，只有dataset标识但尚未读取的快照不能冒充完成；更新中或失败保留的旧快照不代表本次成功。详情保留请求／实际来源、数据日、`as_of`、北京时间`retrieved_at`、报告期、请求／实际／已载入区间、周期／复权、字段单位／币种／口径及逐块重试。新闻与公告不计入DataHub区块统计，同资产更新保留展开状态。

行情终端沿用固定本地ECharts 5.5.0和Chart.js 4.4.7，不引入CDN或依赖。主图支持裸K、MA5/10/20/60/120/250各自开关和BOLL20，日／周／月／全部周期保持；分时和多日明确禁用。副图从VOL（量MA5/10）、MACD、KDJ、RSI14选择，默认VOL＋MACD，允许0至4个并保留顺序，可添加及逐栏移除。偏好经原`GET/PUT /api/research/assets/chart-preferences`按账号保存；失败提示，旧账号响应不得覆盖新偏好。

主图与副图共用十字线、滚轮、平移和底部滑块。周期变化、缩放、平移和“近120条”保留所选实际交易日及对应聚合索引；所选日落在视区外时提示，只有“最新”显式回末日，日期控件和方向键仍可主动选择。筹码始终是已载入最早日至所选日的有效日线前缀，不随视区或周／月聚合改变。完整历史超过600条、可见120条时仍绘制有宽度和开收盘高度的蜡烛实体，不通过删行规避绘图问题。桌面筹码与主图共用价格域，上下边界误差要求≤1px；窄屏可纵向放置，真实浏览器几何另验。

图表实例初始化、标的切换和首批日线到达时立即绘制，避免内嵌浏览器暂停动画帧后残留上一标的或空图。后续交互按帧合并。指数年度指标的[覆盖条件](overseas-indices.md)由 F5 和 F9 共用。

主图、副图与筹码使用透明画布；坐标、网格、指针、tooltip和读数取主题CSS变量。Light／Dark／System切换更新挂载实例，涨跌和指标语义色保留。基本行情显示名称／代码、现价、涨跌、量额、换手、市值及实际高低区间；只有证明完整一年覆盖才标“52周”。交易日、估值日、报告期和读取时间分别显示，历史收盘不能冒充实时行情，缺失不补零。

`asset-indicators.mjs`确定性计算保持：MA完整窗口，BOLL20样本标准差，EMA首收盘播种，MACD DIF第26条、DEA／柱第34条，KDJ9沿原RSV递推，RSI14用14次变化的简单均值。周／月先聚合OHLCV再重算，预热、无效OHLC及非法日期保留缺口。筹码为至少5根有效日线、180价格桶的历史前缀估算，峰值、半峰、均本与获利／套牢均标估算并展示实际前缀条数／日期，不宣称真实持仓或未载入全历史。

`asset-projection.mjs`只使用真实快照字段：财务显示明确口径的PE-TTM／PB-MRQ／ROE／营收／净利／毛利率及完整已返回记录；名单来自holder_details，汇总比例不能冒充姓名。行业使用来源实际分类名，未提供的行业PE／PB保持未知；events只展示股票公告标题、类型及日期，不生成事件分析。资金净额不能拆成流入／流出，北向持仓不是流量；饼图只接受真实、互斥且完整的构成。AKShare中文原列和标准字段并存，流出、构成、单位和币种缺口不补造。

摘要PB的天软来源为PBLF，独立PBMRQ才填PB-MRQ；PS-TTM只读明确的PSTTM／`ps_ttm`。总股本和总市值保留来源单位，天软总市值源为万元。Wind未核验的股本数量级不用于换算或派生；只有同来源、同日的每股价格和股本单位／币种均明确时才可相乘，已有来源市值优先保留。财务与两融的源单位“元”不自动推断成CNY。真实零值保留，缺失显示`—`，不以单期营收拼PS-TTM。

新观察概览使用auto，初次近期历史明确auto与不复权；旧观察保留原固定来源，其余缺失业务区块为auto，由Broker按dataset的真实实现选源。既有显式section_sources继续遵守；显式来源变化必须实际保存并重新查询，不能返回另一来源缓存。Wind原60日硬门保持，不泛化为天软财务报告区间。同条件加载合并，来源／区间或幂等条件冲突409；旧刷新与新load共用区块锁。受理保存失败不启动新查询，并原位撤回本次修改，保留其他活动任务引用和旧快照。

历史来源控件显示自动备用及Tinysoft/Wind/AKShare/BaoStock固定来源；切换来源明确请求近期不复权，旧图在新版本就绪前保留。自动备用及非Tinysoft固定源仅支持近期2年不复权；选择前/后复权使用固定Tinysoft完整因子门，向前4年及全部扫描仍使用Tinysoft。重试冻结原来源、复权与截止日。历史任务仍提供近期2年、向前4年及全部扫描，全部规范行按`row_count`读取，不在5000行截断。复权锚点、因子版本、覆盖、显式重试和真实Future排空合同保持。旧快照无规范版本时，首次向左扩展先构建近期规范历史；旧行、选定日和复权标签保留至新版本就绪，不拼接未知锚点片段。旧观察和研究冻结材料不重写。见[DataHub](research-web-datahub.md#资产历史任务与固定复权)和[API](architecture/research-web/04-api.md#资产目录搜索与区块按需加载)。

已有完整历史的截止锚点落后于实际报价交易日时，新进入个股可按可选as_of生成新的独立全历史版本，旧版本保持可读；不把旧全历史按新股recent逻辑缩成两年。as_of省略保留旧行为，报价交易日与读取时间分开，版本未就绪不切换旧复权标签或数据。

新闻／公告只在对应页签按A股六位代码读取既有Golddata GET，按账号／证券／栏目缓存60秒；分页、详情和原文链接保持，未过期切页不重复读取，不另建DataHub新闻查询。非A股或身份歧义明确未支持，迟到响应不能覆盖其他证券。旧`#/intel/news`／`#/intel/filings`进入对应资产页签；只读阅读不运行Hot采集或模型。

## 产品壳与账号

登录页 `/auth` 已统一工作区灰阶、正式Logo和主题偏好；400px单列表单，保留用户名/密码自动填充及原认证接口，显示提交中状态并在成功或失败后清空密码。旧 `/account` 仍只跳转应用内资料。

旧主实例已有账号菜单时，静态适配只将身份顶部变为资料链接并移除重复账号项；复用旧控制器，保留焦点、键盘、错误重试与退出行为。

FinGPT 与 Claw 收起桌面会话栏后，展开按钮位于主内容区左上角；展开时从会话栏标题旁收起。搜索图标与文字始终保留，导航项切换前后不移位。切换及跨越 65.625rem 断点时，焦点恢复到可见控件；主动离开控件后不抢回焦点。移动端继续使用原抽屉入口，模式独立保存展开状态。

当前左栏保留设置入口，登录后还会显示独立的账号入口。旧版页面在多用户模式下通过导航底部的账号菜单打开设置。
首字头像读取当前登录用户名；菜单顶部身份区域可点击进入应用内 `#/account`，其下只有“设置 / 退出登录”，不再重复“我的账号”。
账号资料不属于设置分类。管理员在 `#/settings/users` 邀请用户、管理启停与密码；普通用户和本地模式不出现该分类，也不请求管理员列表。旧 `/account` 与 `#/settings/account` 兼容进入 `/#/account`；`/auth` 保持独立登录。
服务器模式下，主账号、非主管理员和普通用户都可进入「设置 → 数据源」`#/settings/data`。非主账号通过 `/api/server/data-bridge/sources` 浏览目录，只能通过本人的数据桥读取或修改个人配置，不继承管理员配置。桥接离线时仍可浏览目录，保存、删除和测源需等待桥接上线。详见[数据桥接口](architecture/research-web/04-api.md)。

服务器会话加载 `server/profile.css` 后，对所有角色隐藏「本机应用」`#/settings/local` 和「热点与事件」`#/settings/hot`。独立本地环境保留这两个入口。服务端继续按账号和部署模式鉴权。

既有 Mac Bootstrap 对两个服务器资源与相邻回归测试显式触发，并在原静态资源冒烟步骤核对 wheel 中的 `server/session.mjs`、`server/profile.css` 与 checkout 字节；该打包检查不替代登录页面验收。
菜单独立于导航裁切层，随页面重绘重新绑定头像；支持外部点击、Esc 返回头像、方向键/Home/End和Tab离开。
退出期间禁用重复提交，15秒超时或请求失败显示可重试错误；不自动重试，不记录用户名、凭据或响应内容。
菜单脚本与样式由网关自有`ui/server/`资源提供，不依赖受保护主账号的旧版静态模块；
旧页面在导航footer挂载同一完整菜单，重绘后恢复；新版原生菜单存在时不重复挂载。
管理表单保留原DOM节点及输入焦点，不把密码复制到应用状态、HTML属性或存储；离开管理页清空密码。异步响应绑定页面代次，往返期间会补载新面板，写请求不自动重试。原主实例保护、危险操作确认及服务端权限继续生效；重置当前账号密码后返回登录。

新系统报告的报告页/HTML/Word显示Host绑定的中文presentation与去重数据表；逐节引用映射为来源序号，英文原文与工作笔记保留在同版本审计附件。Host核对文件区域提供真实绑定附件下载，未绑定/invalid不显示可下载为已验收；历史与旧报告fallback维持原读取。正文约中文字数不包含审计底稿，质量状态保持原判据。

Claw 的＋与 / 使用同一列表浮层及原目录：一级操作进入原浮层内二级技能、格式或模型页，返回不丢选择；方法与普通技能共用列表，历史方法最多三个，格式保留自动/显式空数组语义，模型仅影响新研究。斜杠搜索覆盖全部匹配能力并分组，不截取六项；取消不改草稿，选择仅消费首行命令，后续正文保留。FinGPT、原生执行协议及固定日程范围保持原行为。

本轮没有新增页面或状态库。原生HTML/Word报告用规范声明形成真实数值表，并展示系统生成的公式/操作数及来源日期；Host独立重建底稿和绑定当前归档。UI仍分别显示执行、文件、质量，部分可用报告不冒充验收通过。

最终消息中误写的 loopback http/https/DSH 端口，只有路径精确命中当前 Host 检查归档时才转为同源下载；外部域名、旧 fid、路径变体或未绑定文件继续拒绝。版本面板显示当前/历史及检查未绑定，兼容只有 task_id 的旧记录。

本轮无前端状态或配置变更。报告仍分别呈现执行、质量和文件状态；指令分流不把已下载文件或原生执行完成显示为质量通过，真实缺口继续可见。

最终研究回复的文件链接现在先经过Host检查归档投影：不匹配的友好别名保留为文本，并展示本轮核对的文件链接。附件和历史面板仍可读，文件可用性与研究质量继续分开。

报告数据配方不增加界面配置。数值组装、算术或工作簿来源修复不把未核验分析显示为通过；执行完成、质量状态和下载交付继续分别呈现。

证据面板可显示真实原生 Markdown 检索身份及后续实际取得正文；标题/URL不由模型改写。报告页只显示规范 JSON 对应的当前版本与逐版检查状态，旁路文件仍可作为未验收产物查看，不替代当前质量回执。执行、质量和文件状态继续分开。

脚本资源与证据投影修复不新增界面；报告执行完成、质量通过和文件可下载继续分别显示。实际分析证据不足保持incomplete，不能因工作簿格式修复或文件存在显示研究通过。

证据读取便利投影和来源定位解析不增加界面配置；incomplete、invalid与下载状态继续分别展示。真实模型批次失败保留，不因源代码检查或工作簿验收误报修复而显示通过。

实际业务证据预检查不改变界面配置或研究状态展示：模型完成、文件可下载与Host质量通过仍独立。独立工作簿展示舍入及空尾列验收修复不把incomplete显示为passed，不增加Automation或下载绕过入口。

业务规范观测是当前允许输入的派生证据，非外部真实性或中文推断认证；invalid仍阻止交付，incomplete保留缺口。没有新增浏览器参数可指定观察、作用域或放宽验收。

数值证据章节的确定性组装不改变界面状态机：执行、研究质量与文件交付分别显示，真实missing保持incomplete。范围限制保留在报告说明；没有新用户配置、Automation操作或下载绕过入口。

报告执行完成、质量passed和文件已严格交付仍分别显示；文件发布后实际字节或集合变化，会使旧交付回执失效并重验。invalid报告的409保持，不因生成工作簿或资源充足而显示研究已通过；无新增配置或交互入口。

primary 研究 HTML 与静态资源继续来自与旧后端配套的固定原版，新网关只提供账号页及身份包装；新用户使用当前 UI。切换账号后 no-store 与页面 UUID 校验避免沿用其他账号页面。

常驻附接的 primary 账号在管理列表隐藏停用及停止按钮；密码重置仍可用，后端独立拒绝停用/停止。原数据和模型继续由 primary 持有，受邀用户不展示其会话或模型凭据。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

AI资讯采用固定原版AIHOT API与worker、独立PostgreSQL和Host私有桥；默认关闭采集、推理和付费源，从自主库重新起刊。隔离验收不导入线上历史，不更新常驻内容；DSH继续是唯一研究执行引擎，Hot宏观及研究证据保留，重叠AI信源在未来真实闭环验收后的显式切换事务中交接。详见[自主资讯合同](research-web-ai-news.md)。

## 可选私网登录与账号页

服务器入口新增 `/auth` 登录页与 `/account` 账号页；登录后复用 FinGPT/Claw 原界面，底部“我的账号”提供返回研究和退出。管理员额外显示创建账号、启停、重置密码及停止实例；普通用户没有管理控件。关闭浏览器或退出登录保留后台研究；停用账号/停止实例才终止受管 pair。密码提交后清空，Cookie 不进入 JavaScript 存储；草稿 sessionStorage 和导航偏好 localStorage 以已登录 UUID 命名，页面身份绑定拒绝换账号后的旧页和 SSE。同浏览器 profile 的用户仍持有其本地数据，命名空间不提供本地秘密隔离。

首版服务器 UI 隐藏宿主浏览器、Office/Wind、本机连接、MCP、Hot、日程、报告 Workflow 和运维入口，后端仍独立拒绝对应操作。模型只提供官方 DeepSeek，首次使用需该账号单独配置；不展示或沿用管理员密钥。容量上限导致的 busy 是实际失败状态，不自动取消其他研究；账号页“停止实例”供管理员显式释放槽位。账号 UI 使用既有外观变量和独立 `ui/server/` 静态资源，原单用户界面行为保留。

## AI 资讯（AIHOT）

独立主导航提供日报、周报、月报、日报合订本和热点榜。
按原开源页面保留：报头/期号/日期点阵、统计/阅读时长、封面/图注、头条/看点/版面目录、
双栏正文/分栏导读、来源头像/一手/跟进/关联报道、快讯、前后期、按月折叠归档和历史报刊。
热点保留前三卡片、后七名、真实热度指数/24小时曲线、趋势/爆/新/发酵中标签、最新进展、
来源与参与者分组名单、热度说明。没有可比历史不画线，缺失时段断线，不从来源数推算热度。
移动端保留报刊切换、近期chips、目录dialog和当前类型的更早历史。取消后的月份可以重试，
失败月份仅显式重试，不因重绘自动循环取数；迟到请求不能覆盖新栏目/日期。
文章、事件专题、主题专题均在本模块阅读：`#/aihot/item/{id}`、`#/aihot/story/{uuid}`、`#/aihot/topic/{slug}`。
文章支持完整正文、中文/原文切换、章节目录、同新闻来源、图片/引用、Markdown复制与导出；
事件保留完整综述/进展、全部/官方/精选时间线、正反排序、热度历史、来源和关联主题；主题含大事记与分页。
只有信息来源原文与第三方正文中的外部引用离开本模块；RSS走同源自主出口；上游缺失正文、撤回、部分译文不伪装完整。
所有页面数据来自本机原版site API；自主库从空刊起步，不导入原站历史，不用样例补齐。原有报刊/热点阅读结构、语言、返回、筛选、分页和导出保留。
正文HTML由Host转为限制标签/属性的惰性阅读树，浏览器再次限定标签并转义文本，禁止原始HTML插入；图片只用Host签发的不透明地址；外链仅无凭据HTTP(S)，保持同源CSP。

FinGPT 三策略统一使用已有 DSH controller，模式可随草稿保存，未知受理与停止窗口仍阻止新提交。研究工作区展示真实思考、工具、计划、来源、笔记和报告，不补造百分比。执行结束、质量通过和文件交付分别显示；缺口报告可查看、下载并准备同会话续研草稿。完整性无效时暂停输出导出，输入资料保持可读；历史报告保留原版本与原检查结果。

## Codex 式会话导航与原生问答

Claw/FinGPT使用独立项目命名空间与导航偏好，侧栏统一280px；顶部固定模式菜单、搜索与折叠，下面依次为新聊天、常用功能、置顶、项目、最近。列表独立滚动；置顶/项目/最近三个分区均可折叠，按模式保留状态；最近默认10条、每次增加10条，运行中会话不被条数上限隐藏；最近列表不放逐行圆点，真实状态放在会话行标题右侧：执行中为旋转环、待答/授权为问号、已结束但未查看为静止圆环、已查看不显示；悬浮文字与无障碍标签明确区分状态，不代表文件交付完整。会话与项目可置顶，置顶/项目可拖动排序或菜单上下移动；最近仅展示未分组（默认项目）及所属项目已不可用的会话，按更新时间排列；移入具体项目后不再在最近重复，成功移动会展开目标项目。每个会话只显示在一处：置顶优先于项目、项目优先于最近；置顶保留项目归属，取消置顶再返回对应位置。项目默认节点保持原资料归属，默认树不重复列出最近会话；归档不删除会话。

收起只改变导航列宽，不新增64px顶部空白。重新展开入口位于页面左上方；正文/导航滚动、输入草稿和焦点保留。Claw旧双标签及重复大按钮取消，Agent日程在新聊天下方，管理项目紧接其后；FinGPT在新聊天下方显示管理项目。模式菜单移除重复的能力入口，能力在全局能力中心，当前会话资料在原上下文面板；旧入口仍有效。折叠、项目展开及列表条数保存在按模式隔离的浏览器偏好，置顶和排序由Host保存；错误显示且不乐观覆盖已确认状态。

两种模式原生提问共用紧凑卡片，一次展示一题，保留编号单/多选、说明、补充文本、上一/下一题和页码。逐题草稿按会话及原生问题事件隔离；收起后可继续回答，不取消或提交。跳过仅当前题，明确发送“用户跳过，未提供答案”，不会代选推荐项；末题统一提交，失败保留草稿，请求失效不伪造成功。IME组合输入不重绘表单。历史仅在原生答复成功后显示“已询问 N 个问题”的可展开灰色答案摘要。无语音录制占位按钮。

正文搜索使用固定 DSH `7ecf564f2e09b829240c5553687223bdd1e2df73` 的显式部分搜索接口：Host 将 RWB 已创建、未删除且符合当前模式的 ID 范围传给原生层，再与原生列表可见范围取交集。响应必须包含完整范围内的 `unavailableSessionCount`；Web 返回 `unavailable_count` 并在零命中时仍提示部分历史未搜索。旧格式源记录保持不变，不授予恢复执行；I/O、损坏及取消仍失败。未升级的旧接口缺少覆盖信息时明确报错，不假称搜索完整。

可选resident切换期间用户写请求返回deployment_busy（503），稍后重试；首页和只读健康仍可读取。
现有会话/排队研究使更新延期，浏览器关闭不停止登录后的常驻Native服务。

Claw全局搜索合并本地标题/能力与原生DSH正文片段；只在明确输入关键词时调用只读搜索，最多一个请求并行，迟到或关闭后的响应不回填。结果保持文本转义、会话归属及模式过滤；空输入显示本地最近Claw会话。正文失败提供显式重试，标题/能力仍可搜索；匹配较多提示缩小关键词，不假装有原生分页或精确消息定位。中间执行说明移除复制按钮，只在每轮最后实际回答保留复制。

报告生成不依赖旧全局设置初始化；只读Docker中的投影失败仍保留周期错误与已冻结
简报，不把基础研究或已有报告改判为失败。报告下载仍只取已保存原件，不加载模型。

周期简报的一次性报告由Hot调度器交给既有Word报告投影；运行列表区分冻结简报与已保存
报告回执，回执存在时提供固定运行的Word下载。GET只读PG里的不可变产物，不重渲染、
启动研究或调用模型；旧运行无报告回执时不补称已生成。报告核验沿用100文件/每文件16MiB
的Delivery合同，完整流式SHA，不因累计大小或展示文件数截断而把研究误判为失败。

评价样本及离线复核不新增页面/自动模型动作；现有待判断/待复核及partial覆盖语义保持。空摘要和规则零分不能呈现为事实不重要，3真实不同事件回执不能代表四类关系全已实测。

人工纠错可选“核验发生／生效日期”，填写occurred/effective JSON；两项可为null，每个已知项记录value、precision、timezone和evidence(id/revision/quote)。页面日精度原样显示日期、不随显示时区移日，依据面板说明来源时区和原材料版本。移出依据前先清相应日期；合并保留目标日期，源日期仍在历史。网页/MD/DOCX同一冻结版本带依据；首次DOCX不接受日精度已补回归并真实下载通过。

Hot来源覆盖仍按原raw_pages/coverage/gap投影：同源next有界补抓标partial，范围边界/页数上限/HTTP失败保留缺口。没有分页链接标最新快照；页面读取不触发翻页、模型或研究。新分页切片尚无当前完整镜像或Mac安装CI证据。

来源卡片按服务器真实绑定显示“已接入计划采集／已暂停／尚未接入持续采集／目录或运营主体不匹配”，不把enabled的冻结样本说成采集中。表单提供启停、60–86400秒或0默认间隔、明确目录checkbox及理由；权限未就绪时禁用目录激活并提示停止setup。已知permission_missing清除待重试写入，未知结果沿原UUID重放。真实组件页面已完成Fed明确保存、Doctor与PG审计核验，非最终安装主应用或Docker证据。

接续冻结验收源可使用CLI或POST sources/configure的明确useCatalog+reason操作；目录/operator由服务器固定，不开放URL输入。来源表单已提供明确目录checkbox及有界理由，启停/频率沿原合同；来源刷新仍只读取，不能隐式激活或调用模型。

“周期简报”在stage默认关闭旧Automation时仍应读取Hot已有计划和历史。列表、创建和启停沿Hot自己的条件授权；不为显示页面打开旧调度。真实镜像发现的旧guard 404已补回归并移除三处耦合，修复后实际新镜像页面尚待核验。

Hot可在非秘密配置中用`model.materialIds`限定本次处理材料；页面读取、频道切换和周期简报仍不触发模型。该字段不是事件筛选或预算授权，省略/空列表恢复默认积压处理，非空最多20个唯一材料UUID。真实Native服务已处理近期AI材料，两个频道均生成周期Markdown/DOCX；这是组件证据，最终安装主应用与新镜像仍待验收。

研究情报新增“我的关注”与“周期简报”：关注保存频道/事件/关键词/机构/资产筛选，详情可加入跟踪；暂停/恢复带版本和理由。周期计划可选频道、首次触发时间、秒数间隔、选材窗口、事件上限、排序和显示时区；首次时间使用当前浏览器时区输入。保存后单独启用；运行记录展示固定截止、配置版本、跳过周期与错误，已冻结版本可打开和下载。未知修改保留原UUID/body，迟到结果不覆盖新视图，GET不运行计划。

Hot 页面现有两步研究入口：冻结简报中显式选择 1–20 份材料并准备 FinGPT/Claw 会话，
再提交研究问题。准备不会发送研究问题，GET、导航和刷新不启动执行。已核验的
snapshot_ready 运行可从“研究与报告”继续提交；提交使用当前预算，不提高额度。
受理未知保留原运行、问题和格式，显式重试核对同一请求；不完整响应不能认证已受理。
忙碌/未知时禁用新提交，过期响应不覆盖当前页面提示。报告完成仍须实际产物证据。

## AIHOT 阅读布局适配 · 2026-10-13

“研究情报”在原工作台内沿 AIHOT 开源 `652bd6b` 的纸面/青绿主题、紧凑热度条、日期时间轴
和来源卡片组织阅读；品牌和六个外部栏目保留，证券新闻/公告由资产观察承接。代码为 `ui/hot-reader.mjs/css`，只调用既有
事件 GET，既有来源、纠错、简报和详情入口继续有效。频道快捷按钮与高级筛选共享刷新边界：
新筛选清空旧列表/截止/分页，失败不混合两频道，过期请求不覆盖新视图。

列表日期是明确标记的“观察记录”，未知日期保持未知；重要性/热度/信息增量/相关性独立显示。
热度条仅对已取得的本页正热度事件排序，明确不是全榜，不制造趋势。依照 NOTICE 不使用
AIHOT 名字与 Logo。模型榜、重置监控等线上专有模块没有伪造入口；收藏/计划简报及正式研究
仍按完整 Hot 目标推进，不把阅读界面验收当作后台全链完成。

研究情报的交接准备不发送正式研究；正式提交复用既有 Host 执行接口、ResearchService、
DSH 及 schema17 流级预算桥。已有真实报告验收与新 UI 的隔离浏览器验收分别记录，
不得把接口替身的 UI 检查算作新增真实付费研究。

原生计划继续显示在既有计划标签页，不新增重复活动面板。research_plan 保持主线字段；
同时保留原计划预览的 plan/plan_error/plan_history_incomplete 兼容投影。缺页、冲突重复或
坏记录不展示已确认计划，后续连续原生回合可恢复；完成计划不认证文件交付。

模型设置的“凭据存储”显示实际后端：系统 Keychain、本实例加密存储或未知/不可用。
Key 提交后清空且不回填；来源展示不等于真实生成验收。

`#/simulation/etf` 由 `etf-paper.mjs` 展示工程输入、真实BLOCKED缺口、仓位/风险、模拟委托/成交、
现金费用与复盘。打开只读目录及运行摘要，提交须明确上传完整JSON，空缺参数不补推荐值。
合同见[数据与文件](architecture/research-web/03-data-files.md#etf-工程模拟与真实准入边界)。

模型服务页保留留空保留、填写替换与独立清除的既有交互。Docker 的受控存储来源投影为
`docker_encrypted_file`，缺失或损坏仍显示未配置/未知/不可用；设置保存和真实生成分开。
密钥提交后不回显，录入阶段不采集 DOM、HAR、截图或请求体；不把健康状态当作模型验收。

模型页保存只受已核实的原生运行状态保护；已结束历史的执行模式 unknown 不再单独阻止保存。运行中、归属不符或运行状态未知仍显示失败，历史详情的未知模式提示与执行限制保留。

## Claw 项目与日程

华安ETF周报沿现有Workflow详情展示“数据就绪／内容质量／文件交付／正式定稿”，Claw继续显示
计划与运行入口。服务器UI只有已认证primary管理员能看到该生产入口，后端独立验证权限。
“准备自动生产版本”创建未发布版本；“发布生产合同”不等于取数已可用或日程已启用。
默认日程为周五15:30（Asia/Shanghai）开始生产，只有当前发布版本真实手动运行已定稿才解锁启用。
展示实际截止时间、数据缺口和失败；旧文件成功不会显示为新合同定稿，新失败也不隐藏上一正式稿。
详见[周报生产合同](research-web-etf-weekly-production.md)。

Claw 原生问题采用中性卡片、单选/多选控件与补充回答；选择后仍由原生提问API提交，已回答参数以独立可展开回执保留。下拉控件沿用原生键盘和表单语义，仅在Claw统一主题边框。

Claw 执行流采用轻量可展开步骤：阶段说明依原生序号穿插，参数、脚本、结果、错误及真实退出码/耗时在步骤内查看。每个过程分段可独立折叠，最终助手回复保留在过程外；提问、日程确认及运行回执会切断分段，不隐藏在折叠过程内。缺少位置或结束证据时不推断最终回答，不把会话总耗时分配给单回合。工具、过程及项目分组的展开选择在当前页面内按会话/对象身份恢复，流式重绘保留摘要焦点；不持久保存工具正文或授权。

深色 Claw 用户消息及编辑器使用中性深灰背景；用户消息和编辑器文字左右18px、上下12px，移动左右16px，消息首尾不叠加Markdown段落外边距。该样式限于Claw，不改变FinGPT。上传选择、拖放及粘贴共用批准范围检查；迟到上传仍加入原会话草稿，不跳回该会话或混入当前会话。发送在标签页确认前冻结原会话和本次材料，重复提交受会话锁保护，成功只清理本次实际提交的材料，后续编辑继续保留。

确认成功后原卡保留只读“日程确认回执”，展示实际保存的不可变定义版本与当时启用结果；这不是新的 DSH 回复，不代表现在仍启用。旧记录没有快照时明确标未知，不从后续任务状态补造历史；启用失败保留原重试表单。Run 和草稿卡只按唯一匹配的真实调用序号插入回合，未定位或截断时明确放到未定位区。需要澄清的含混回复使用原生选择卡；明确点名试跑无需重复确认。

Claw 回复按真实原生事件序号穿插说明、工具卡与提问，工具卡复用活动面板的状态、参数、结果、错误和实际耗时。历史缺少序号时单独展示并说明无法定位，不猜测所在回合；同一调用更新不产生重复卡。回复复制仅复制当前会话的真实 Markdown，剪贴板失败显示错误，不发送研究请求。

Markdown 代码块只由同类、长度不少于起始围栏且后面仅有空白的围栏行关闭；带语言名或其他非空白后缀的围栏行保留为代码正文，继续进行 HTML 转义。纯围栏、尾随空白关闭及现有链接安全处理保持；不扩展 Markdown 子集。回归见 `tests/javascript/research_web_ui.test.mjs`。

Markdown 来源链接兼容成对尖括号包裹的目的地，仍拒绝脚本协议和带凭据 URL。会话回复中的相对产物链接只按当前会话交付快照的精确 `outputs/` 路径解析；必须校验通过、路径唯一，并与当前文件目录的 ID 和正式下载 URL 一致。缺少交付快照、外会话、未登记、歧义或穿越路径保持原文；不会猜测文件名或访问任意本机路径，代码块与行内代码保持原文。

原对话的 Automation Run 卡使用安全 Markdown 渲染报告与表格，文件入口绑定实际执行会话和定义版本；保留独立执行会话入口。执行会话的模型、批准范围和输出来自 Run 不可变定义快照，不读取后续修改的任务。编辑器区分锁定的本次执行要求与普通研究草稿，追问不能扩大工具或改变输出格式。执行结束、文件交付和数据内容完整性分别展示，存在取数缺口时不得认证完整收盘点评。

Claw 内侧栏提供会话、当前会话工作区、Agent 日程与选择能力入口。工作区标签只替换左侧资料/产物列表，不改变当前会话路由、正文、草稿或日程卡；文件按钮打开当前会话既有的安全文件面板。项目聚合通过独立“研究分组与项目”入口访问，保留真实项目归属；默认项目与显式项目选择仍分别可访问。能力与连接统一在能力中心管理；选择能力仅准备草稿。
`#/claw?view=projects&project=default` 聚合项目成员会话的资料与产物并显示来源；项目归档保留历史。
文件引用必须选择接收会话，服务校验来源项目、文件身份和内容哈希后复制为接收会话附件，再加入草稿；不会自动发送研究或载入其他会话正文。
未发送的会话文字和显式附件选择在本标签页的 sessionStorage 中按会话隔离保存，Claw/FinGPT 新研究首页分别使用独立草稿键，输入时同步保存，刷新可恢复；首次初始化不会用空默认状态覆盖已存首页草稿。不会持久恢复工具授权、实时标签页或能力选择。存储不可用、内容过大或副本无效时显示恢复失败提示并保留当前内存草稿。关闭标签页后不保证保留；发送成功清除相应副本，迟到受理不会清除后续编辑。
数据快照显示来源会话链接；不会隐式跨会话复制数据快照。

`view=plans` 使用独立 Agent 日程表，读取真实 Automation 定义、下一次执行和手动/定时运行；旧能力中心运行计划链接归一至该页。`view=skills` 仅选择真实能力并提供管理跳转。
研究任务确认卡展示内容、模型、时间、时区、批准范围和输出，用户显式确认创建并启用；创建不立即运行。启用失败保留停用任务及重试卡，重试不重复创建。既有 Skill/Workflow 草稿仍兼容默认停用。修改卡展示同一任务的预期版本及内容差异，只确认既有待确认定义，不扩大模型或权限；过期版本由后端拒绝。
日程草稿编辑仅驻留页面内存，失败保留编辑；取消不创建任务。既有 `#/claw?session=...` 路由保持兼容。

## FinGPT 深入研究（2026-10-13）

FinGPT 新会话可选即时回答或深入研究，并锁定 DataHub、联网搜索、上传资料的来源范围；既有会话保持原模式。范围限制在原生准入层执行；无法分类的 MCP 在限制来源时拒绝。四个任务快捷入口仅准备草稿，不自动发送。深入研究默认交付 HTML、Word、PDF，显式输出选择优先。

FinGPT 终端的历史栏在新研究与会话中均为 16rem，窄屏使用抽屉。回答、检索过程与报告共用无框正文，保留问题气泡。会话区和研究空间隐藏滚动条，仍可滚动。桌面端可拖动会话右缘展开、调宽或收起研究空间，聚焦分隔线后可用左右键调宽、Enter 收展、Home 收起、End 展至最大。研究空间入口在右上角，失效的栏目选择回到来源。已保存的终端会话把参考文件与工作笔记放进右侧研究空间，点击引用定位到对应来源。没有来源时不占用独立栏。外部委托从输入区的加号菜单进入。模型返回 HTTP 403 时提示核对连接和权限，不自动重发；纯文本失败且无文件要求或产物时省略文件验证失败提示。

研究空间保留活动、资料、文件，并增加计划、证据、笔记、报告。计划来自真实 todo/write，按回合和序列恢复，坏事件与历史缺口可见；勾选不认证研究或交付完成。来源区分可用附件、数据快照和网页检索摘要，不冒称全文已读。报告章节可查看明确 stage_id 关联的底稿笔记；这不是原生 Todo 的稳定跨版本任务身份。

报告核对当前 task_id、真实来源 ID/URL/标题、声明章节、日级截止日期、文件哈希；未独立核实的数值仍提示复核。质量状态与执行/文件校验分离。无效或旧任务底稿不展示为当前报告，文本和链接仍使用既有安全转义。PDF 在文件页下载，字体已嵌入，不依赖宿主 Office。

## 研究交互与搜索（2026-10-13）

停止与普通操作分离：普通提交、模型切换或其他操作等待期间，运行会话的“停止”仍可点击；重复点击只提交一次，
停止受理不代表已停止，以会话状态或“重新核对停止”为准。正文重试与普通发送共用资格检查：原生仍可取消、交付等待/受理未知、操作未结束或运行时未就绪时禁用重试；程序触发也拒绝发送并保留当前草稿。输入区已有文字、附件、实时标签页或能力/工具/方法/输出选择时，仅历史重试禁用并提示先处理当前输入；普通发送保持可用。HTTP 请求新增保护性超时（写请求 120 秒、读请求 30 秒），
超时不自动重发并提示写请求结果未确认，草稿保留。已结束研究过程默认折叠；失败过程和失败步骤默认展开，保留可见错误。模型提供的 reasoning 独立展示为思考过程，不推定资料已读或研究已完成。

全局搜索在输入法组词期间不重建输入框，只更新结果容器；组词结束后再恢复完整重绘。↑↓ 在输入与结果之间移动，
Enter 打开当前结果，Escape 关闭搜索并把焦点交还搜索按钮；会话、Skill、Tool、数据能力分别进入各自的真实详情，
停用能力进入详情而不直接选用。切换运行模型实际修改的是新会话默认模型，页面提示“当前会话仍使用原模型”。

## 本机模型选项

本 checkout 的 `ui/local-models.json` 保存 GLM、Qwen、Kimi、DeepSeek、MiniMax 和 MiMo
的非秘密模型选项。仅当兼容连接的端点匹配该 JSON 中的 gateway（端口及路径相同，主机为 localhost、127.0.0.1 或 ::1）且目录已有其中一个模型 ID 时，设置与研究输入框显示全部选项；其他服务保持其实际目录。
预设本地连接使用 `http://127.0.0.1:10100/v1` 与无Key模式，供应商凭据由已运行的
OpenCodex 管理；该网关必须保持运行。模型 ID、名称可编辑此 JSON，修改后刷新浏览器。
各供应商 API 地址和 Key 仍在原 OpenCodex 配置中修改，不复制进此文件。
此目录是本机配置清单，不证明账户当前可用；兼容通道仍只支持文本与流式输出。

## 资讯雷达 · 2026-10-09

资讯雷达入口为 `#/intel/overview`，六个外部栏目使用当前原生导航与主题。栏目按需读取，离页取消请求；事件/研报提供只读详情，列表每次展示 20 条。证券新闻/公告在资产观察阅读，旧地址兼容跳转，不复用远端自选股。事件概率保持规划中；资讯刷新只重读 GET，不触发 AI 或远端采集。

事件列表和详情分别标明“影响力”和“可信度”，避免两个无名称的等级标签混淆。行情焦点置信分数按接口证据支持等级换算（低25、中50、高75），在观察依据中解释规则；缺失等级显示暂无分数，不将关注度当作置信度。

固定 DSH 0.2.1 的空实例模型默认值为 `deepseek-flash`；设置页仍展示实际目录，并保留已保存旧 ID，不按名称推断工具能力。保存、凭据、Runtime 应用与显式推理分别显示；本次不改变页面路由、dirty 表单保护或秘密不回填规则。框架和 Automation 继续沿相同原生会话路径执行。

Claw 运行计划继续读取既有 Automation Run 字段；会话/报告关联可在研究执行中出现，研究状态和投递状态仍分离。提交未知、关联无效/冲突、保存失败通过现有 failure_code 呈现，未恢复不得显示完成；本次不增加 UI 入口或改变草稿/重试按钮契约。

Native/Docker 仍提供同一 8088 Web 页面、路由、API 与研究交互；模式在安装器和 CLI 选择，
不新增前端入口。设置页显示的来源/本机能力必须以当前模式的配置、探测与可调用事实为准；
Docker 服务健康不能使宿主 Office/Wind/Tabbit 自动变为可用。模型与连接秘密不进入页面状态、
日志或模式切换记录，切换后需要在所选模式中配置。

2026-09-16 的一键安装批次只为数据源错误增加依赖缺失、版本错误、认证、权限、限流和厂商不可达的
明确文案；设置页、路由、抽屉和状态数据源仍由既有 `connections.mjs` 负责。安装入口与持续安装门禁
见 [Research Web 一键本地安装](research-web-installation.md)。

## 范围与入口

Hot 运行配置增加 model.enabled（默认关闭）及 model.scopeId（已有持久授权范围）。保存配置不创建
付费授权，重启后按既有预算、受控凭据和当日定价检查装配；缺条件显示 blocked_model，列表读取
仍不触发模型。创建新授权范围、价格刷新的一键入口和正式研究仍待完成。

Hot 工作区为 `#/intel/hot?view=events|sources|channels`，运行配置为 `#/settings/hot`。
它调用既有Host中的惰性签名桥，不向浏览器提供控制key。页面导航和刷新只读取，不启动Hot、
模型、研究或安装。事件显示独立相关性/重要性/热度/增量、原文版本和截止时点，来源显示快照/
暂停/错误/缺口。字面筛选不冒充结构化机构/资产标签；未知时间保持未知，默认Asia/Shanghai。
纠错的材料选择按canonical id/revision保存，跨页不丢；详情分页固定详情cutoff。条件写入先保存
UUID与原body，未知回执只允许明确原参数重试。未提交DOM表单在无关重渲染中保留，不自动提取秘密。
首期Hot配置为高级非秘密JSON，首次setup仍走CLI；普通模型激活、关注、简报与研究交接尚待完成。

研究输入附件支持 `.docx`、`.xlsx`、`.pptx`，复用同一会话上传、文件身份及下载权限；添加附件不启动本机Office，也不认证文件已解析或完成原生编辑。复杂修订、嵌入对象及宏不因附件格式被接受而获得无损处理承诺。

`app/research_web/ui/` 是独立的 Research Web 正式应用源码，由 Research Web FastAPI 服务提供 `/` 和 `/static/`，不加载原 `app/web` 管线或原型脚本。第一阶段壳层与设置工作台由 `app/research_web/ui_frontend/`（锁定的 React 19 / TypeScript 5.9 / Vite 7 工具链，不依赖全局包）经 `scripts/setup_web.py::build_shell_assets()` 构建并经 `app/research_web/shell_assets.py` SHA-256 校验后自同源 `/static/shell-dist/` 提供。2026-09-02 的真实模型与浏览器旅程已移入[历史验收](archive/acceptance/research-web-acceptance-2026-09-02.md)，只证明当时环境。

页面使用 hash 路由：`#/fingpt`、`#/claw`、`#/assets`、`#/assets/funds`、`#/intel/search?kind=news|research|announcements`、`#/simulation/etf`、`#/frameworks`、`#/frameworks/gold`、`#/frameworks/dollar`、`#/history`、`#/skills`、`#/operations` 与设置子路由。黄金和美元流动性详情各是一张带七个语义锚点的连续画布；旧 `?tab=` 地址继续定位相应锚点。框架间切换时，renderer 只接受与目标 slug 一致的快照；旧快照被丢弃并显示目标框架加载态。Dollar 的 SOFR−IORB 图显示最近 30 期，完整 60 期仍保留在快照用于研究状态。能力中心规范入口为 `#/skills?kind=skill|connector|plugin`，仅显示技能、连接器、插件三类。方法与通用 Workflow 进入技能列表，Tool 在关联详情显示；连接器复用 MCP、DataHub 与本机配置，插件保留原受审安装流程。旧 method/workflow/tool/data 深链保留上下文兼容；旧 plans 进入原定时任务，新增 `#/automations` 仅复用原计划管理。安装、启用、可加入草稿与实际可调用分别显示，不因分类变化授予权限。设置的规范地址涵盖 `#/settings/general`、`#/settings/users`（管理员专属）、`#/settings/model`、`#/settings/data`、`#/settings/local`、`#/settings/channels`、`#/settings/hot`、`#/settings/docs` 八个页签；`#/settings` 和非法子页回退至通用，旧 `#/settings?connection=<id>` 链接继续按来源进入数据源或本机集成。资产观察、研究情报与策略模拟使用各自规范入口，旧研究台路径按下文映射兼容。会话地址形如 `#/fingpt?session=<encoded-id>`，刷新页面会重新读取该会话。

第一阶段已演进为受 T3 Code 移动端启发的**磨砂通透工作台**（冷色板 + 半透明磨砂层级 + 高对比度不透明 `#main` + 6 维外观个性化偏好），实现与品牌资产见 [外观与主题](research-web-appearance.md)。真实能力中心、Workflow、DataHub 以外的原生审批、DSH 和文件链路保持不变，没有迁入设计原型的模拟数据。

Phase 2A/2B/2C 通过 CI 后，MCP 市场、MCP Runtime 与 Automation 默认可见；部署可分别用三个 `RESEARCH_*_ENABLED=0` 环境变量关闭。该默认值变化不改变深链兼容、弹窗或草稿不自动发送契约。

当前产品身份统一为 **Research Workbench**。浏览器标题、favicon 与品牌图片从现行中性品牌资产读取；消息不显示可见署名，其辅助名称按当前会话模式生成。主题与外观偏好使用 `research-web.appearance.v1` 及 6 项 `rwb.appearance.<name>.v1` 键。产品壳不再发布旧名称或旧命令，但 `/api/research/*` 与现有 hash 路由保持稳定。

## 业务模块与导航 2026-10-21

主导航依次为 **FinGPT → Claw → 资产观察 → 研究情报 → AI 资讯 → 研究框架 → 策略模拟 → 能力中心 → 运行与用量**。取消“研究台”一级入口；设置与账号继续沿用产品壳原入口。每个业务页面仅高亮所属的一个主入口。

| 模块 | 组织方式与规范页面 | 既有能力归属 |
| --- | --- | --- |
| 资产观察 | 按资产分类跟踪；`#/assets`、`#/assets/indexes`、`#/assets/funds`、`#/assets/bonds` | 个股保留行情、财务、公告、新闻、研究资料、自选、笔记与提醒；指数查报价与日线；基金使用 `fund_data`；债券待接入 |
| 研究情报 | 按事件与主题阅读、检索；`#/intel/search?kind=news\|research\|announcements` | 原热点/事件及外部栏目保留；主题检索的新闻、研报、公告视图分别复用历史 `market`、`industry`、`documents` section 与已有 DataHub 能力；“行业与主题检索”不表示具备产业链关系图 |
| 研究框架 | 按分析体系组织判断；`#/frameworks` 及现有详情地址 | 既有框架、快照、评分和 Bot 准入保持原合同 |
| 策略模拟 | 按策略规则和运行组织；`#/simulation/etf` | 原 ETF 工程输入、运行、持仓、风险、委托成交、资金对账与复盘保留；真实链路的 `BLOCKED` 和缺失值原样展示 |

旧 `#/workbench/<section>` 与 `#/workbench?section=<section>` 继续兼容：根入口和 `assets` 归一到 `#/assets`，`funds` 到 `#/assets/funds`，`market/industry/documents` 到主题检索的 `news/research/announcements`，`etf-paper` 到 `#/simulation/etf`。旧 `hot` 跳转仍保留事件、视图与筛选参数。刷新及浏览器前进后退都按规范目的地恢复当前视图。

不新增资产与研究成果关联，也不渲染跨会话文件总览。上传材料、数据集与生成文件继续在来源研究会话查看。查询/交接 HTTP API、历史 section 值、持久化格式和 DSH 执行机制不变；FinGPT/Claw 继续执行显式提交的研究。

页面打开只读取目录、历史查询或已有运行摘要，查询、模拟与模型研究均须用户显式提交。基金/主题查询按页面归属隔离草稿和异步结果；切换视图后，迟到的目录、查询、轮询或交接响应不得覆盖新页面或触发跳转。刷新恢复最近查询时，交接以该查询实际 dataset manifest 的原参数、来源和截止时间为准，不把尚未提交的表单变化当成已有快照上下文；错误、缺失、`partial` 与未知值继续可见。

## 模块

研究空间的活动标签显示 `plan` 原生研究计划，仅来自当前会话 `todo/write` 全量快照，
不从聊天文字、Workflow 步骤或工具名称猜测。`turn/start` 清空旧计划；没有 Todo 时不显示
计划面板，原生空列表明确显示为空。计划版本以回合/写入序列定位，不是稳定任务项 ID。
多个 `in_progress` 仅表示计划状态，不证明并行执行；Todo 完成不代表文件交付完成。
失败/取消继续显示真实研究终态，Todo 不增加 blocked 枚举。坏事件显示错误并隐藏不可信
计划，历史缺失或序列间断提示“计划历史不完整”。刷新与 SSE 复用既有只读快照，不能重发研究。


| 文件 | 职责 |
| --- | --- |
| `theme.js` / `tokens.css` / `appearance.css` | 浏览器主题与 6 维外观偏好持久化、唯一设计尺度与 `--glass-*` 令牌、T3 Code 冷色磨砂外观覆盖；不调用研究 API |
| `ui_frontend/src/`（产出 `/static/shell-dist/`） | React 19 + TypeScript 5.9 + Vite 7 组件化壳层：`components.tsx`（13 基础原语）、`icons.tsx`、`PrimaryRail.tsx`、`SecondarySidebar.tsx`、`Topbar.tsx`、`ContextPanel.tsx`、`SettingsWorkbench.tsx`（8 页签）、`workbench.tsx` 与 `styles/shell.css` |
| `index.html` | 自托管资源入口、中文语言标识和键盘跳转入口 |
| `styles.css` | 基础组件、数据与表单状态；当前布局和双色外观由后加载的 `appearance.css` 与 `shell-dist/shell.css` 覆盖 |
| `icons.mjs` | 复用静态线性 UI 图标；Logo 不经过此模块 |
| `core.mjs` | `/api/research` API、SSE 生命周期、路由、草稿、幂等请求和会话竞态防护 |
| `markdown.mjs` | 安全文本转义、URL 白名单、有限 Markdown 子集 |
| `views.mjs` | 会话、审批、问题、活动、Agent、文件、历史与模型选项的渲染 |
| `app.mjs` | 页面组合、挂载 `createWorkbench()` 及事件委托协调；通过 6 个抽离控制器保持静态体积 `<= 256 KiB`，配置秘密不进入持久浏览器存储 |
| `shell-bridge.mjs` | 连接 React 工作台壳层与既有会话、项目、模块二级导航、全局搜索和右侧上下文面板状态投影 |
| `session-actions.mjs` / `capability-actions.mjs` / `claw-actions.mjs` / `asset-page-bridge.mjs` / `mcp-controller.mjs` | M3 从 `app.mjs` 抽离的会话操作、能力中心操作、Claw 动作、资产页桥接与 MCP 控制模块 |
| `settings.mjs` | 8 页签设置分类路由元数据（`general`、`users`、`model`、`data`、`local`、`channels`、`hot`、`docs`）及兼容回退/单元测试契约 |
| `shell.mjs` | 壳层侧栏数据准备、搜索索引与原生兜底渲染逻辑 |
| `composer.mjs` | 输入框、真实研究 Skill 快捷入口、slash 搜索、Tabbit `@` 标签搜索/chips 及附件拖放/粘贴入口；不直接发起研究 |
| `capabilities.mjs` | 同一能力目录的筛选、卡片、详情、检查结果、只读 Tool、不可变版本与 Workflow 模板渲染 |
| `capability-workspace.mjs` | Skill、Tool、Workflow、数据四个互斥主标签、类型内二级视图、严格类型过滤、运行计划/连接摘要与共用快览 dialog |
| `mcp-marketplace.mjs` | Tool 的只读 Registry 市场与受控 Runtime 管理：stale/offline、完整安装确认、持久安装恢复、探测/启停/移除、OAuth、风险分级、会话授权和一次性人工审批；外部 publisher 仍只生成命令 |
| `data-catalog.mjs` | DataHub 的 15 项能力 / 22 个来源双视图、诚实就绪状态、来源矩阵和单源探测渲染 |
| `connections.mjs` | 设置页统一连接中心、来源分组/同页详情、配置状态矩阵、秘密型表单和旧环境变量迁移确认；不自行读取或持久化凭据 |
| `capability-editor.mjs` | 完整候选表单、输入和文件编辑、脚本审查标识、有序 Workflow 步骤与载荷收集 |
| `capability-controller.mjs` | 显式创建/复制/导入/编辑/检查/发布/停用/启用/版本/回滚操作及失败保稿 |
| `workbench.mjs` | 资产观察分类入口、研究情报主题检索和策略模拟的既有页面组合；保留历史 section 值，按需查询并把真实快照交接给研究会话 |
| `asset-workspace.mjs` | 独立资产观察：概览、OHLC K 线、MA/BOLL、成交量、成交额、换手率、MACD、KDJ、RSI、财务/事件/资料分块、自选、笔记、提醒和来源口径；指标只从 DataHub 行情行计算，缺失数据不填演示值 |
| `frameworks.mjs` / `frameworks/` | Framework Hub、Gold/Dollar 专属连续画布、11 张非重复用途的 Lieflat 图和绑定 slug/章节/缺口/snapshot revision 的解释/深度验证 Bot |
| `report-workflows.mjs` | Claw 与能力中心中的真实报告 Workflow 卡片和详情；显示锁定版本、模板、Excel 底稿、数据插件、步骤、日程和历史产物 |
| `operations.mjs` | 只读展示模型 usage、Agent/Tool、DataHub、服务健康和项目数据根占用 |

## 接口与行为

所有请求仅访问同源 `/api/research`；读取运行时、模型目录、工作空间、历史、`/capabilities` 与只读 `/tools` 后展示真实响应。错误可见，不生成本地演示结果。目录部分加载失败会独立报告并保留上次成功结果；DSH 离线时产品后端仍可读取已保存目录。Web 服务也离线时只能保留本页已加载状态，不宣称提供离线 PWA 或跨刷新缓存。

- Tool 的“MCP 市场”读取 `/mcp/registries`、`/mcp/servers` 与版本详情。API 返回有界 Unicode plain text，UI 只在最终 HTML sink 做一次转义，不渲染 Registry HTML、不加载远程图标。包状态分别读取 `package_type_supported` 和 `immutable_reference`；只有完整预览确认、安装和探测链路才产生真实 Runtime 状态。安装详情原样逐项展示 argv、来源、固定版本、全部哈希和环境变量名称，秘密值提交后立即清空且不进入页面状态或日志。
- 已安装记录从 `/mcp/installations` 恢复，不因刷新退回“未安装”。探测、启用、停用、移除、OAuth、工具分级与会话授权分别调用独立接口；启用不自动授权，策略或 schema 变化会暂停旧授权。高风险调用在 MCP 市场显示不含参数正文的一次性批准/拒绝队列。Runtime 开关关闭或读取失败时，Registry 浏览与离线缓存仍保持可用，所有安装入口禁用并说明原因。
- 主目录请求绑定当前 Registry、搜索、页面代次与路由；详情绑定完整三元组，publisher 结果绑定输入原文。搜索输入、Registry 切换或其他结果集替换会立即使 pending detail generation/identity 失效、收敛 loading，并保留搜索框或选择器焦点；迟到详情不能在新结果上下文弹出。其他过期响应也不能覆盖新查询、跨路由打开旧弹窗或认证另一份 JSON。详情继续支持焦点锁定、Escape、遮罩关闭和关闭后焦点恢复。
- publisher 区只显示后端返回的规范 JSON、SHA-256 及完整 `mcp-publisher validate/publish` argv，`executed` 固定为 `false`。它不登录、安装、启用或发布；用户须在应用外的官方 CLI 显式完成。

- 新研究先 `POST /sessions`，再对新会话 `POST /messages`；消息带 `Idempotency-Key`。同一个失败草稿重试复用相同键；收到 `accepted: true` 才清空原稿。界面不伪造用户/助手消息或进度。
- 框架 Bot 默认只解释当前服务器快照，显式“深度验证”才创建独立只读研究会话；两者都绑定精确框架 slug、章节、缺口 ID 与 `snapshot_revision`，跨框架或快照变化后要求重新开始。桌面为右侧吸顶面板，移动端为全页底部面板。
- 全局 Artifacts 错误只属于研究会话页。资产观察不请求 Artifacts，进入资产页时也会清除旧页面遗留的 Artifacts 错误；软删除会话在恢复前不会重新进入全局产物目录。
- `@` 标签候选仅在用户展开菜单后读取；首次展开先获得当前会话页面访问授权。候选按标题或 URL 过滤，支持键盘操作和最多 8 个可移除 chip。发送前必须二次确认实时 claim 及可能改变分组；授权、claim 或提取失败均保留正文和 chips。`/` 菜单优先且不与 `@` 菜单同时展开。设置 → 本地集成分别控制浏览器自动化和 Tabbit `web_fetch` 接管，配置只在 Runtime 重启后生效。完整契约和 `read_only` 限制见 [Tabbit 集成](research-web-tabbit.md)。
- 资产观察和研究情报的主题检索页面打开不会请求外部数据源；提交查询后轮询真实查询状态，完成后才能把当前 dataset 和页面上下文显式交给 FinGPT/Claw。交接只复制并核验所选会话快照，不重复取数。资产各区块独立显示 `loading/complete/partial/empty/unavailable/error`；历史行情存在时在同一页渲染 OHLC K 线、MA/BOLL、成交量、MACD、KDJ、RSI 和换手率，所有派生指标都由返回的真实行情行计算。DataHub 标准字段 `turnover` 表示成交额，`turnover_rate_pct` 表示换手率；两者不得混用，缺少换手率时显示未知。AKShare 财务摘要历史快照中的布尔缺失哨兵只在财务区块显示为 `—`，其他区块的真实布尔值保持原样；新财务快照在 Provider 边界保存为 `null`。没有真实值时不补价格、估值、主题或同类比较。
- Claw 首页先读取 `/report-workflows`，单独展示已迁移的报告 Workflow；通用 Workflow 卡不会冒充具体报告。点击详情只查看资源与版本，点击运行才创建独立 Claw 会话。AI 周报处于 `needs_attention` 时禁止运行。
- 运行与用量页使用单个 `/operations/summary` 汇总请求，避免并发遍历同一 DSH 历史造成瞬时健康误判；页面无停止、重启或删除按钮。缺失 usage 与模型价格分别显示“未知”和“费用未配置”。
- 会话详情来自 `GET /sessions/{id}`；SSE `snapshot` 替换真实详情，`runtime_error` 显示运行错误。事件连接恢复只重新读取快照，不重发消息。跨会话旧响应会被忽略；较旧 HTTP 快照不会覆盖后来到达的 SSE 输出。
- FinGPT/Claw 二级侧栏中的每条会话使用“会话链接 + 同级更多按钮”，菜单提供重命名和删除，正文页不再放独立重命名按钮。菜单在外部点击、Escape、路由切换、滚动或窗口变化时关闭并恢复触发按钮焦点；移动端保留至少 44px 触控区。重命名、取消、批准/拒绝均调用对应真实接口。运行时提问通过问题响应接口回复；根回合结束但子 Agent 仍活跃时保留运行状态和停止入口。
- 删除先把会话移入“已删除”并保留 30 天；模式历史页可在“研究 / 已删除”间切换，已删除项可恢复或经二次确认立即永久删除。到期清理在服务启动时执行，并由在线任务每 6 小时重试；永久删除必须先获得 DSH 原生删除确认，再清理 Workbench 附件、数据集、产物与索引。删除中或已完成原生删除的墓碑不能恢复；运行、排队、等待输入／授权或取消中的会话不能删除。
- 当前会话的用户消息右对齐，Assistant 消息左对齐；两者都不显示可见头像或署名。每条消息容器的 `aria-label` 同时作为 accessible name：用户为“用户消息”；Assistant 按当前会话 mode 分别为“FinGPT 回复”或“Claw 回复”，其他或未知 mode 使用中性的“助手回复”。该视觉变更只作用于当前渲染，不改写历史消息正文或角色。
- Agent 卡片显示实际 tokens、错误、已结束回合累计耗时及历史截断提示；活动使用原生工具时戳显示耗时，并以 Agent 名称关联。无测量值不伪造数字。聊天隐藏本次内部任务后缀，但保留用户引用的旧标记和正文。异常横幅分别统计并表述失败活动与异常子 Agent，不把两者合并为含混总数，也不改写历史记录。
- 重命名和原生问题使用应用内表单；不调用 `window.prompt`。SSE 重渲染保留当前表单草稿；问题可选择选项并补充文本，仍提交既有原生 `answers` 契约。
  - `multiSelect` 缺省/false 为单选 radio，true 为多选 checkbox；前端收集与后端均拒绝单选多值。
- 编辑器提供显式 `expected_formats` 与按 Skill 默认格式；选择随草稿/幂等请求保存。父/子任务和交付检查未结束时不排队新消息，允许先准备草稿。右侧单独展示 `delivery` 的要求、实际文件、缺失/损坏原因；“执行已结束”不等于“文件交付已检查”。详见 [交付契约](research-web-delivery.md)。
- 右侧“研究资料”仅渲染会话详情/SSE 快照中的 `detail.datasets`，不另起轮询；它位于交付检查与活动之间，独立于生成文件和交付状态。旧会话的空数组不显示占位卡片。每张真实资料卡展示来源安全链接、状态、请求/实际范围、记录数、分页结束语义/页数/供应商总量、取数时间、`as_of`、缺失、限制和快照复用信息。`partial` 即使分页结束仍以警示呈现，`snapshot` 明确不代表完整历史，未知状态不按成功显示。
- 资料下载由当前会话 ID 和资料 ID 在浏览器本地严格构造，仅允许 `rows.csv`、`rows.json`、`manifest.json` 三个无查询串/片段的专用路径；不信任资料返回中的 URL。会话或资料 ID 含编码分隔符、路径分隔符或其他不合规字符时不提供下载。每个下载操作具有“资料名称 + 文件格式”的独立辅助技术名称；来源 URL 仍通过 `safeURL` 过滤。
- 升级调用 `POST /sessions/{id}/upgrade`，使用返回的新会话和 `draft`；草稿放入新编辑器，不自动提交。
- 附件使用 multipart `files` 字段上传；返回 ID 作为 `attachment_ids` 提交。上传成功仅代表后端收到了文件，不代表模型已读取或工具沙箱已执行。
- 文件下载只使用真实返回且经过检查的同源会话文件 URL。HTML 预览 iframe 使用空 `sandbox` 和 `no-referrer`，前端拒绝外部或任意路径的预览地址；后端仍负责授权、路径隔离和响应 CSP。
- 模型切换和配置调用 `PUT /runtime/model`，旧接口继续支持 `deepseek-official` 与受限 `openai-compatible`；官方模型必须来自固定 DSH 实际目录。API Key 留空保留、填写替换、独立按钮清除；不回填、不写 localStorage/sessionStorage、不进入日志，提交时清空输入框。新默认模型只影响新会话，已有会话保留选模；父/子任务运行时拒绝保存或清除。失败后如需更新 Key，用户需重新输入；凭据写入回执未知时阻断新请求，必须重新录入或清除。
- 模型页分开展示服务可达、配置保存、Runtime 新会话默认值、凭据配置和最近真实推理。`POST /runtime/model/test` 是用户显式发起的有界最小生成，前置检查最多 30 秒、生成执行段最多 60 秒、取消等待最多 3 秒；必须收到原生完成事件和非空最终消息，才记录通过。工具调用由最小研究独立验证。最近测试在配置变更后失效，普通刷新只读，不触发生成。模型凭据按实际 Runtime 投影显示系统 Keychain 或实例加密存储；状态未知不推断后端可用。
- 设置在产品主导航内增加独立分类导航，拆为通用、模型服务、数据源、本机集成和架构文档；每次只渲染当前子页。DSH 模型配置不再折叠，DataHub 远程来源和本机能力互不混入。数据源页以统一协调器的“可用、检测中、待你处理、系统故障、尚未交付”概览、专业/API/公开分类、跨分类搜索和状态筛选组织 21 个远程来源；详情按登记、授权、探测、适配、可调用五阶段展示。本机集成页仍按本机服务、文件夹、Office 与金融插件、浏览器、本地 MCP 逐项展示事实，并使用同一五类责任汇总。分类导航使用不修改 Hash 路由的按钮，窄屏诊断行纵向排列且交互目标不低于 44px。报告自动化位于检查表之外并链接 Workflow 目录。
- MySQL 详情仅显示本地非秘密字段；密码通过统一配置 API 交给系统凭据库，输入提交后立即清空，GET 永不回填。Wind 只保存 `auto/client_api/excel` 偏好，不收集账号密码；Client API 探测读取当前会话状态但不代为登录，Excel 未提供真实工作簿心跳时保持未验证。iFinD 和知丘使用账号池，天软、Tushare、Tavily、Bing 使用单一秘密；所有秘密都只进入系统凭据库。尚未完成 DataHub 适配或无需鉴权的来源只展示真实状态与诊断，不渲染无效配置表单。
- Excel 应用与自动化桥、Wind 终端与 Excel 插件都在本机页分别展示，发现事实不能覆盖授权、真实验证或可调用结论。Wind 登录未验证时不显示“无需授权”；iFinD 专业终端在 macOS 标记不适用，普通同花顺客户端不作为其证据，SDK 与 HTTP API 继续由数据源页管理。报告自动化位于环境检查之外。数据源和本机页顶部“重新检测全部”调用统一异步批次 API；原单项探测与 Office 真实验证接口继续保留。旧 `.env` 迁移仍只属于数据源页：先显示不含值的预览，用户选择目标并二次确认后才调用迁移接口。
- 前端安全 console 事件只包含固定事件名、请求 method 和 HTTP status；不记录 URL、会话 ID、输入、文件名、响应正文或凭据。服务端持久日志由 Research Web 后端负责写入项目日志设施。

## Markdown 与安全边界

支持标题、段落、粗体/斜体、行内代码、围栏代码块、列表、引用、简单表格与 HTTP(S) 来源链接。原始 HTML 始终转义；不执行模型输出的脚本或 HTML，不远程加载 Markdown 图片。来源链接拒绝活动协议、凭据 URL、控制字符与协议相对 URL。不是完整 CommonMark 实现。

生成文件链接限定 `/api/research/sessions/{sid}/files/{fid}/download` 或 `/preview` 路径；资料链接另限 `/api/research/sessions/{sid}/datasets/{did}/files/{rows.csv|rows.json|manifest.json}`。两者都拒绝路径穿越及编码分隔符。前端校验不替代服务器授权。

## 验证与限制

```bash
node --test tests/javascript/research_web*.test.mjs
node --check app/research_web/ui/app.mjs
git diff --check
```

独立 JS 测试涵盖真实解析/渲染、设置五个子路由与旧深链、单页正文和来源分组、本机总体诊断与组件状态映射、探测完成/失败/格式异常/超时、恶意 HTML/URL、API 结构化错误、multipart 上传、日志秘密隔离、幂等重试、跨会话竞态、SSE 重连/清理、Claw 升级草稿、生成文件 sandbox，以及资料卡状态/范围/不完整警示和固定下载路由。

浏览器视觉、键盘/移动端状态和真实 DSH 全链路由集成任务另行验证。DSH 模型凭据、工具沙箱、文件读取与 Agent 执行能力取决于实际后端，不由 UI 模拟。此变更不涉及桌面安装或 Windows 运行验证。

## 历史产品壳与研究首页（2026-09-03）

本节记录旧布局与模板入口。当前 Claw 使用 72px 模块轨、280px 内侧栏、中央编辑器；以下旧 Claw 宽度、四列模板和左对齐标题不作为当前布局契约，以本文后面的 Claw 交互章节为准。

当前产品采用 68px 一级导航与 248px 模式二级侧栏。一级导航依次为市场、资产、情报、逻辑、策略、报告、成果和能力，设置保留底部入口；“新研究”、运行任务、最近研究属于当前 FinGPT/Claw 二级侧栏。Claw 二级侧栏再以“会话 / 工作空间”标签切换，非 FinGPT/Claw 页面不渲染二级侧栏；≤1050px 时这些导航进入可开关抽屉。导航底部和设置页都能选择外观。所有功能页顶栏移除页面/会话面包屑标题及独立放大镜按钮，全局搜索保留在一级导航；手机先展开导航再进入搜索。搜索关闭后，桌面焦点回到一级导航搜索，窄屏回到导航展开按钮。桌面顶栏没有运行时异常提示时不占高度，窄屏保留导航按钮所在行；搜索只覆盖已加载的真实会话与 Skill/Workflow/Tool。运行时健康且已授权时顶栏保持静默；只在需要配置模型、事件通道连接中或研究服务不可用时显示通往设置的异常提示；顶栏不提供全局刷新，完整 DSH 诊断与页面级刷新仍位于设置、运行与用量及相关业务页面。研究会话正文按“问题 → 研究过程 → 正文 → 操作”轮次组织：工具调用经 projection seq 归入对应轮次，渲染为可折叠的“研究过程”步骤条（运行中实时展开、完成后收起为摘要），回答正文内的 [docN]／[资料N] 渲染为可点击的参考角标，完成后显示重试/复制/分享/有用/没用操作行。右侧工作空间默认收起，展开后分“参考文件 / 工作笔记 / 执行记录”三个标签，参考文件与工作笔记带计数；执行记录保留实际活动、交付检查及固定版本 Workflow；异常和未完成交付在主画布保留提示。原 hash 路由、其他页面的 data selector 和全部能力操作契约不变。

FinGPT 与 Claw 分别呈现首页。FinGPT 面向问题研究，其四个快捷入口严格筛选同一 `/capabilities` 目录中的 `document-reading`、`company-research`、`industry-research`、`fund-evaluation`。Claw 明确目标、约束与预期交付；快捷区标题为“研究步骤模板”，只展示同目录 `kind=workflow` 且 `enabled=true` 的真实模板（包括已发布自建模板），不硬编码模板 ID，也不把缺项替换为 Skill 卡片。Claw 仍可通过上方能力选择框/slash 使用真实 Skill，并明确模板不代表已执行。目录缺项显示空态，不补造卡片。

两种首页分类选项仅来自各自快捷区条目的实际 `category`，`#quick-category[data-quick-category]` 只在本页内存筛选；切换路由时复位，目录更新后未知分类按全部显示。筛选不请求后端、不改变草稿或执行能力。首页卡片使用 v2 四列紧凑布局（手机两列），默认显示名称和简短输入要求；完整说明在能力详情查看，分类放入“浏览研究入口与分类”折叠区。能力中心按视口使用四／三／二／一列卡片，显示简介、来源、输出和实际状态；场景/输入可原位展开，不删除元数据。既有 `data-skill-detail` / `data-skill-shortcut` 按钮保持：详情进入能力中心，选择将不可变的 `capability_id` / `capability_version` 放入此前 FinGPT 或 Claw 的当前草稿，不创建会话或启动模型；旧 `skill_id` 仅保留 API 兼容。

首页采用样品的左对齐标题、800px 编辑区、单行桌面工具栏。模型从顶栏移入编辑器，格式和完整能力下拉按需展开；输入框继续使用既有附件、模型和格式契约。`/` 搜索已启用 Skill/Workflow，ArrowUp/ArrowDown 选择、Enter 放入草稿、Escape 关闭；slash 草稿不会意外提交模型。显式 `expected_formats`（含空数组）优先，否则根据所选目录元数据显示默认格式并由后端绑定；删除了前端平行的硬编码默认格式表。工具意图使用 `tool_ids`；当前 Runtime 已暴露的 DataHub 工具在调用时自动执行、不逐次确认，其他原生审批契约不变。运行时未就绪只禁止真实发送，仍允许浏览和准备草稿。

拖放/粘贴文件复用既有 multipart 流程。空首页不分配右侧空面板；研究详情中桌面也可显式收起/展开。活动/资料/文件标签仍只读取当前会话，Claw 会话/当前工作区切换继续复用安全下载与隔离预览。DataHub 的 15 个稳定工具常驻，Broker 按调用时最新状态选源；其他原生审批、停止、子 Agent 和交付语义不变。

## 能力中心闭环

接口契约和包边界以 [能力包与版本](research-web-capabilities.md) 为准。能力中心固定为 Skill、Tool、Workflow、数据四个主标签，任一页面只渲染当前类型；主标签使用 roving-tab 键盘行为，切换时清除不适用筛选。Skill/Workflow 使用同一目录但分别呈现，并提供能力库与“我的”二级视图；Workflow 另有聚合既有报告日程与运行证据的运行计划。Tool 仅展示真实只读声明、调用状态和授权原因，连接配置深链设置页，可选工具才有“放入草稿”；参数、来源、审批与条件均来自后端。

“数据”主标签不是第四种运行器。页面从 `/data/catalog` 读取静态能力、来源和绑定，以“数据能力 / 数据源与连接”二级视图隔离展示，不与 Tool 卡片混排；保留分类、市场、状态和鉴权筛选。普通目录读取不联网；服务启动和设置页“重新检测全部”会按授权创建真实探测批次，来源详情仍可调用兼容的单项 probe。把能力放入研究草稿只选择相应的品牌无关 `datahub_*` Tool，不立即取数。

四类共用居中快览 `dialog`，展示简介、适用场景、输入、输出、依赖、所需工具和真实状态原因；支持 Escape、遮罩关闭、焦点锁定和关闭后的焦点恢复，手机降级为全屏弹层。“立即使用”只把锁定能力和默认格式带入此前研究草稿，不创建会话、不发送消息；不可用条目禁用操作并显示具体原因。编辑、包文件、版本和报告 Workflow 的复杂管理继续进入专用视图。

Workflow 的“运行计划”在 Phase 2C 展示通用 Automation、最近运行、下一次执行与旧报告日程兼容区。
新建任务必须显式选择锁定目标、时区、日程、输入和允许的 MCP 工具快照；投递渠道单独配置，秘密
字段提交后不回填。手动运行与重试都创建新的 Run，研究状态和投递状态分别显示。旧报告日程只有在
用户确认迁移后才停用。仅在用户手动点击旧报告日程区的「模拟」后请求预览，按 UTC 展示已保存、旧日程与新计划的下次触发时间及受限原因，不触发迁移或报告生成。

手动新建与编辑提交完整 `DraftInput`，剔除服务器生成的 import/file issues，但保留候选文件内容或 base64 字节。脚本阅读后显式确认当前 SHA256，改写候选文件会清除审查确认；保存后还需检查和发布。内置只有复制入口，不覆盖编辑。导入精确 `SKILL.md` 或 ZIP 使用单个 multipart `file`，检查失败仍展示原问题，不伪造成功。发布、停用、启用、回滚与版本查询均调用真实 API，活动冲突保留草稿和后端错误。SSE 状态会回填会话摘要，进入能力中心也刷新列表；可能过期的其他会话 running 缓存仅作提示，不永久锁住发布按钮，后端全局活动锁最终裁决。发布直接采用已确认的完整变更响应，避免额外回读失败把已成功发布误报为失败。历史版本只读，导出地址按 ID/整数版本构造固定同源路径，不信任任意下载 URL。

对话创建只调用 `/capabilities/creation-sessions` 并将返回的未发送 `draft` 放入新会话。用户明确发送后才制作包。只有 `purpose=capability_creation` 且 `kind=outputs` 的实际 `SKILL.md`/ZIP 可进入 `/capabilities/from-artifact` 审查，普通研究产物和上传附件无此入口。导入不自动发布。

Workflow 表单提供有序步骤、关联 Skill、工具意图和输出格式，不提供拖拽或独立运行器。会话详情使用收据记录的 `id:version` 读取不可变版本，右侧明确分离“预设步骤”和 DSH 实际活动；缺少版本数据时说明未载入，不以当前目录推断历史执行，不自动标记步骤完成。

不可变版本读取期间使用占位防止重复请求；读取失败会移除该占位，后续显式刷新或新会话快照可重新读取。恢复成功只清除对应的版本读取错误，成功版本仍保留缓存，不重发研究消息或工具调用。

已保存候选在后端持久化，刷新可从目录详情恢复。尚未保存的表单/研究草稿仅在本页内存保留，不写浏览器持久存储。选择版本随会话草稿切换与幂等重试保留，目录更新不静默改绑版本。

### 状态矩阵

| 状态 | 已实现的 UI 语义 | 验证证据 |
| --- | --- | --- |
| 默认 / hover | 导航、真实 Skill 卡和标签可聚焦；能力中心顶层页签只以文字与弱细线轻微强调，选中态由 `aria-selected` 和 2px 指示线表达，hover/按下不复用主按钮填充态 | `research_web_ui_layout.test.mjs` 与 `research_web_capabilities_ui.test.mjs` 渲染契约 |
| loading / disabled | 原有控制器 busy/loading 状态禁用上传、选择与提交；不清除草稿 | 既有 `research_web_ui.test.mjs` 控制器覆盖 |
| running | 运行任务显示在侧栏；停止仍使用已有取消接口 | 壳层渲染 + 既有 controller/API 测试 |
| error | 目录/API 错误保留可见；失败活动默认展开并显示错误 | `views.mjs` 渲染与 UI 回归 |
| empty | 缺少真实会话、Skill、资料或文件时显示操作性空状态，不填演示数据 | 壳层与既有 views 测试 |
| keyboard | skip link、焦点恢复、Enter 发送、Escape 关闭抽屉沿用；`/` 可搜索真实 Skill；数据源分类支持左右方向键/Home/End，详情可由 Escape 关闭并把焦点还给来源卡片 | 单元及真实浏览器 slash/Escape/ArrowDown/ArrowRight/Enter、移动抽屉检查 |
| 能力禁用/缺依赖/冲突 | 停用能力只可查看；导入检查问题和操作错误可见，不自动发布或安装 | `research_web_capabilities_ui.test.mjs` |
| 编辑/保存/版本 | 失败保留完整候选；保存可由新控制器重新读取；版本与工具意图参与幂等消息 | `research_web_capabilities_ui.test.mjs` |
| 离线/键盘 | 运行时离线禁发送但可编辑；真实 app 事件处理器消费 slash/Escape/移动抽屉和搜索 | 无网络 DOM 边界测试；不替代真实浏览器 |
| Claw 工作区 | 仅切换侧栏并保留聊天/草稿；当前 `detail` 的文件复用安全下载/预览，项目管理有独立入口 | `research_web_ui_layout.test.mjs`、候选浏览器证据 |
| 会话管理 | 行级菜单重命名/软删除；已删除视图恢复或永久删除；30 天后在线自动清理 | UI 布局测试 + `test_api.py` 生命周期测试 |
| 首页模板/分类 | Claw 仅已启用 Workflow；FinGPT 四 Skill；分类本地筛选，卡片与上方 Skill 选择只准备版本草稿 | 布局渲染测试 + 实际 app 事件无网络 DOM 边界测试；视口/hover 由控制器另验 |
| 数据目录 | 15 项能力、22 个来源双视图；MySQL 展示本地配置状态链，未适配/未配置/不可调用分别可见，显式探测只访问一源 | `research_web_capabilities_ui.test.mjs` + `research_web_ui.test.mjs` + `test_datahub_catalog.py` |
| 数据源工作台 | 21 个远程来源按专业/API/公开分类；搜索跨分类，状态筛选叠加当前视图；详情关闭不修改连接或凭据状态，空结果提供可恢复提示 | `research_web_connections_ui.test.mjs` + `research_web_connections_workbench.mjs` |

实现子任务未启动模型；集成控制器已另行执行真实Web验收。`tests/e2e/research_web_layout.mjs`覆盖1440/1600/1920、820平板与390手机共15页面组合，搜索、分类、slash键盘、抽屉及四Skill双模式草稿通过；`tests/e2e/research_web_connections_workbench.mjs`使用只读本地目录夹具覆盖 1440×1000、768×1024 与 390×844 的数据源分类、跨分类搜索、状态筛选、详情关闭、键盘和水平溢出。屏幕阅读器和桌面平台未验证。新真实模型旅程（自建Skill、PDF、Workflow双Agent文件）和只读历史回归见 [本轮记录](../.ai/reports/2026-09-03-research-ui-live.md)。

设置中的「架构文档」链接只打开 `/api/research/documentation/index.html`，新页以noopener/noreferrer隔离；目录与八图由固定路由、受限文件读取及独立CSP提供，详见 [文档模块](research-web-documentation.md)，不会开放仓库或Runtime目录。

Windows 专项 CI 会在原生 runner 上启动同一 Research Web 服务并调用本机集成状态与探测接口，再执行设置页 DOM 契约；它验证页面消费真实 Windows 投影，不用预制“已安装”数据替代厂商软件证据。

macOS 本机集成页为 Excel、Word、PowerPoint 和 Wind Excel 分别提供显式“验证”操作。页面轮询独立任务，展示进度、最近验证时间和安全化结论；离开该路由后旧轮询结果不会覆盖其他设置页。软件发现、用户授权、真实验证和当前可调用保持为四个独立事实。

已受理但原生不运行、交付仍等待时显示「重新核对停止」，调用已有取消端点。离线不可操作，复核前发送仍禁用；后端严格核对后只允许以verification_failed说明缺失终止记录，不能用UI按钮将任务伪报成功。普通运行任务仍使用「停止」。

本机集成 Wind Excel 验证改为复用已登录 Excel 并只操作独占空白工作簿；厂商弹出二维码安全验证窗口时投影为「待授权」。设置页只展示该安全化状态、进度与最近验证时间，不读取或展示二维码内容、绝对路径、命令或环境变量；报告工作簿刷新与校验仍由各自 Workflow 单独进行，不并入本机验证结论。

## Goldar 研究框架 V0

产品主导航新增「研究框架」，`#/frameworks` 为 Hub，`#/frameworks/gold` 为黄金专属详情。详情用查询参数保存七个章节的当前页签；路由只接受安全 slug 和预定义页签，未知值回到总览。框架与资产观察职责分离：黄金页只显示支持研究判断所需的紧凑价格背景，不复制完整行情终端或基金列表。

当前 V0 只读取前端固定 fixture，并在页首明确声明演示数据不代表当前市场。Goldar 保留核心问题、研究链路、支持/拖累、下一项验证、数据覆盖与缺口；状态文案限定为偏强、中性、偏弱、待核验，不出现交易操作标签。七个章节及图表均由专属 renderer 输出，不建立跨领域大模板或第二份资产数据层。产品壳保留唯一 `main` 地标，Gold／Dollar 连续画布使用带名称的 `section`；900px 及以下将标题摘要上下排列，并把关闭的 Bot 入口停靠在横向锚点栏右端，不覆盖研究图表。完整契约见 [研究框架](architecture/research-web/08-research-frameworks.md)。

## 推理方法选择（2026-09-14）

能力中心增加独立“方法”页签，十个内置 Method 只读展示，不能新建、导入、复制或进入管理。
研究输入区可手动选择最多三个方法；方法 chip 只表示当前草稿的用户选择。发送后，会话页依据服务端
收据显示实际解析的方法及“能力必需／用户选择／能力推荐／模型补选”来源。推荐或模型补选方法缺少
采用证据时显示 `method_trace_incomplete` 降级提示；必需或用户指定缺证据时显示真实失败状态。

## 2026-09-23 目录刷新状态回执

会话、能力与其他浏览器目录分别维护自己的 pending count 与 generation；每个资源在自己的请求
settled 后独立渲染，旧 generation 的迟到响应不能覆盖最新请求。只有 runtime pending 会通过
UI、Composer 和 submit 投影为用户可见的 `connecting`，也只有 settled runtime failure 会投影为
`offline`；其他目录的 pending/failure 保留各自资源级 loading/error 语义。该修正不改变 Hash 路由、
目录来源、会话/Automation 关系或 API 公共契约；本地测试不冒充 Task 6 的真实浏览器验收。

预算授权、尝试查询和未知终止目前在 rwb hot CLI，而非 Web 自动动作。设置页修改 model.scopeId 只引用已有授权，不新增额度；管理结果未知或本地记录失败时，CLI 保留请求 UUID 并非零返回。浏览器真实事件、跟踪、简报及研究闭环仍待验收。

用户定价导入现由独立CLI显式操作；不由设置保存、列表或页面刷新核价、授权或调用模型。旧日期/变更指纹阻断模型处理，重启加载私有记录；浏览器对应管理表单仍待扩展。

真实两事件浏览已通过隔离凭据/离线研究客户端的实际Host/Node/PG旅程：AI、宏观及黄金频道的独立判断、同一事件ID、未知事件时间、原文版本/取得时间、来源快照与空筛选可见。此证据不等于正式研究、浏览器写入、持续采集、SystemKeychain或安装验收。

Hot内部简报冻结/Markdown核心已实现，当前尚无网页生成入口；产物按截止时点保存归组摘要、来源摘录、频道判断与原覆盖依据，关注、持久简报、DOCX和正式研究入口仍待实现。内部导出不等于页面旅程通过。

Hot内部简报现可条件发布为不可变版本并通过signed接口读取/列举；重放保留原版本和截止资料。当前网页尚未提供这些操作；持久记录通过不等于浏览器简报/DOCX或正式研究闭环通过。

Hot简报视图现在为 `#/intel/hot?view=briefs`。事件详情选择频道并显式生成，使用详情cutoff而非列表更新时点，保留选材窗口与时区；不调用模型。预览从已保存版本读取，分开显示归组摘要、来源陈述及规则/模型/人工判断，显示原始和应用版本。Markdown链接固定当前版本，未知创建保留原请求；晚到简报响应不能覆盖新选择。真实AI/宏观简报生成、预览、固定版本Markdown下载与刷新持久读取已在原验收库完成（Hot凭据fixture/研究offline/modeldisabled）；DOCX与完整研究仍未完成。

## 设置闭环阶段3：当前能力范围

能力详情增加数据准入范围和省略章节说明，使用服务端readiness；它独立于凭据、健康和真实推理。按钮只准备草稿，不授予范围，后端每次提交/原生调用仍重检。


## 单一兼容模型连接

模型页新增单一兼容连接的 Provider/base URL/认证方式。切服务清空密码，所有提交（包括校验失败）立即清空；busy期间锁定字段，dirty表单更新Provider可用选项并保留用户值。无Key明确显示无需凭据，任何模型的保存成功不等于推理成功；仅实际挂载的适配器允许手填模型ID。

## 本机集成紧凑布局与 Office 开关

分类按钮实际过滤并保留全部；默认行显示名称、单一状态、短原因与下一步。发现/授权/验证/可调用、最近时间与安全诊断放在默认关闭的详情。未实现和不适用默认折叠；Excel桥仅出现在Excel组件详情，不重复计数。Office默认行区分有限文件处理与本机操作。概览只用本机响应的同版本汇总，不接受另一次缓存覆盖。

Office开关一次允许三款目标或逐项控制，清楚说明会创建清理测试文稿、保留验证账本与阶段诊断（沙箱文件经归档后精确删除，合成副本由私有run目录按原容量/期限保留）及系统弹窗需人工处理。关闭随时可用；有效证据复用，重复刷新不启动真实操作，失败停止。自动同意不包含Wind/iFinD、厂商或模型。

2026-10-09追加授权收口：Office成功且关闭确认后，仅归档登记的合成文稿到既有私有验证run目录，再清理沙箱副本；成功marker移除，仍沿原16项/512MiB/24小时有界保留策略回收，不新增执行器或任意路径接口。Office开启改用页内说明、确认/取消按钮，系统权限弹窗仍由人工处理。

## Claw 交互重做（2026-10-13）

### 欢迎页与逐题回答（2026-10-20）

Claw 未开始会话使用浅灰终端图标、居中的“今天想在 Research Workbench 中完成什么？”与靠下的原有输入框；首页不再提供“查看示例”、分类和案例卡片；Agent 日程的“新建任务”仍只准备草稿。已存在消息、待回答问题（包括缺少原生事件位置）、授权、活动、历史、发送/运行状态、交付回执或错误时，不显示欢迎页或“尚无消息”。FinGPT 空态保持原行为。

两种模式的单选题点击整行文字、说明、空白或装饰箭头均保存草稿并继续，最后一题保留显式“提交回答”。多选题保持整行切换与手动“下一题”；返回、跳过、收起、补充输入和失败重试保留原语义。方向键只移动单选选择；Enter/空格确认当前选项。翻页后焦点移至题目，连续指针点击不会跨题作答。仅原生事件形成消息，不根据标题或问题卡补造用户消息。浏览器夹具验收入口：`node tests/e2e/research_web_codex_navigation.mjs --focus-claw-welcome`，无模型或常驻服务请求。

导航容器 `navigation-column` 是产品壳的单一 grid 子节点，内部为全局模块轨和模式侧栏。Claw 桌面为 72px + 280px；FinGPT 保留 68px + 248px。侧栏折叠后轨道展开按钮仍可见，键盘焦点回到展开按钮；1050px 以下使用可关闭导航抽屉。Claw 首页只保留欢迎区与编辑器；真实能力仍由＋菜单选择。会话编辑器固定在画布底部，运行结果/活动/文件按需展开，执行会话链接来自真实 Run。每周多个执行日明确显示全部星期，星期频次不是交易日历。

历史读取异常在单条列表与父会话主画布显示受限提示，保留可读记录；未知子会话的实际读取和执行限制由后端裁决。导航 Escape/遮罩关闭返回移动顶栏按钮，桌面折叠返回可见轨道按钮。启用失败卡仅展示已保存定义并重试启用，不再允许编辑已确认内容；如需修改从日程进入新变更确认。

日程确认仅呈现当前频次字段：每周通过周一至周日多选，月度只显示日期，一次执行只显示日期与时间；旧单星期字段继续在提交适配层兼容，不作为用户配置项暴露。切换频次保留内存中的未提交文字、时间和执行日选择；未选择执行日时拒绝确认。模型显示实际提供方与模型 ID，不按名称猜测目录能力。

日程新建与任务编辑跳转绑定目标页代际；迟到完成不会覆写另一会话草稿，当前首页已有草稿时追加任务说明。日程下一次时间与运行创建时间按真实定义时区显示并标注；无定义时区使用明确 UTC。历史执行受限时编辑器禁用发送，仍可浏览记录与文件，并提供新建研究入口；服务端继续执行严格准入。更新确认卡独立说明同一任务更新、保留启用状态且不立即运行。

Agent 日程提供显式“刷新日程与运行”，仅重读 Automation 定义与 Run 目录；不创建任务、不试跑、不新增计时器。等待期间禁止重复刷新，离页后不恢复旧页面焦点或改写研究草稿。

显式引用附件在编辑器显示服务端记录的原 `source_name`，标记“显式引用”并提供来源会话入口；来源提示来自 `source_session_id` 与 `source_file_id`。普通上传仍显示原附件名称。呈现不更改副本的真实 ID、文件名或路径，不自动读取源会话或追加引用。


## 研究情报统一入口 · 2026-10-12

新的模型流账本路由只供原生插件使用，不向页面返回预算票据。当前已核对离线SDK与回执
顺序；正常Runtime重试策略仍待零重试装配，页面不能据这项测试显示正式研究或报告已完成。

后台research.model预算接口仅属于Host私有控制通道；网页不获得预算票据或控制key。
该接口已验证run/session/call绑定、发送前终态隔离与完整回执复用，但DSH流消费尚未装配，
“继续研究”不能据此显示正式执行完成；实际产物与用量仍须独立验收。

主导航统一为“研究情报”，本地热点与事件在 `#/intel/hot`，六个外部栏目在 `#/intel/*`；新闻/公告旧地址保留证券参数转入资产观察。旧 `#/workbench/hot` 链接保留视图/事件参数后转入本地页。两类页面共用栏目导航、主题与Host；本地版本证据和Golddata外部只读数据保持身份与覆盖来源区分，外部读取不写Hot、领取任务或调用模型。Hot未启用时，外部栏目与设置继续可用。

恢复的DOCX切片通过 `GET /api/research/hot/briefs/{brief_id}/docx?version=<固定版本>` 从签名/哈希核对的冻结输入生成并保留私有产物，复用报告DOCX生成器；导出不创建会话、不调用模型、不外发。该路径尚需完整产品/恢复验收，局部测试不代表研究闭环完成。


DOCX已通过实际Host→签名Node/PG下载的隔离fixture，原两份真实简报另完成可解析DOCX内核产物。完整原件冻结暂为内部研究交接接口，页面“继续研究”尚未获得真实会话/run映射，不以已有读取或文件生成冒充研究完成。


新增研究交接准备API返回已确认目标会话、固定快照与草稿，snapshot_ready不是付费研究启动。页面研究动作后续应沿此入口转入FinGPT/Claw；预算受控正式执行与相关界面仍需完成，不以创建/文件复制冒充研究报告。

Hot执行的失败状态仍按真实回执展示；本轮只修复冻结资料脚本准入和轻量研究上下文，未新增UI收费管理。报告必须来自本次outputs新文件并核验。


新增#/intel/hot?view=research，读取现有Hot研究及MD/Word报告。运行失败与报告生成分别显示；刷新GET不启动模型，显式核对只观察原回合并条件更新PG，不create/send。旧请求失败不会覆盖新视图，核对失败提示保留。

## 历史子会话模式兼容 · 2026-10-13

历史列表可显示存在旧子模式unknown的父会话；父详情对子历史展示明确不可用提示。运行状态仍来自原生活动，不能因历史不可读展示完成。

## 框架嵌入核心看板 · 2026-10-14

框架中心显示 Gold／Dollar 原生数据状态与九个有明确导入日期的静态看板。Gold／Dollar 的同源 iframe 使用宿主已读的原生快照；首次确认前问框架不可用，刷新后旧对话提示快照变化。路由切换释放监听并拒绝迟到结果。Bot 继续走现有解释／显式深度验证入口。新标签页打开本站详情，额外回测、策略及拟合入口显示尚未接入。

## Gold 配置区块未接入展示 · 2026-10-14

当前同源嵌入看板的“情景与配置”保留 section ID、导航锚点和既有 core-card 样式。配置为 fixture/missing，或无来源/明确离线样例来源时，卡片仅显示“尚未接入”、缺口原因与已有 gap，不显示旧情景表、相关性矩阵或配置结论。带真实来源的 stale 最后成功值继续显示原状态、观测日期与来源；不改变主题、响应式布局、键盘锚点、CSP 或消息桥。Bot 消费边界采用同一未接入判定；原生快照、revision、评分与覆盖率保持。

## Claw 回答与编辑器（2026-10-15）

Claw 最终回答下使用六项轻量图标操作栏：复制、复制本机会话链接、下载本条 Markdown、受现有权限及草稿保护的重新研究、更多（活动/文件）、资料来源。只在已结束回合的最终回答显示，中间说明和工具过程不显示。链接不发布到公网。不提供朗读或赞/踩反馈按钮。展开菜单复用 disclosure 状态。

Claw 输入工具统一收进“＋”添加菜单，菜单与输入框同宽、位于输入框上方，使用图标、名称及说明列表。附件、能力、推理方法及输出格式沿用原事件与校验；模型、发送/停止保留在底栏。Escape 收起并回焦“＋”，点击外部收起，能力入口转入原生能力候选并回焦编辑器；原生执行会话仍只开放批准范围。快捷键并入“描述研究目标”占位提示，运行时/任务阻断提示保持独立可见。

Claw 模型入口使用右侧向上展开的模型列表，复用 modelGroups 的真实目录及现有配置处理，按 provider/model 勾选当前默认值；不把参考截图模型加入本产品目录。键盘方向键/Home/End 移动，Escape 关闭并回焦，点击外部关闭；运行/停止中禁用，Automation 执行会话不开放模型选择。选择仅影响新研究，当前会话仍保持原模型；FinGPT 原生选择框合同保留。

Claw 发送/终止复用右下角同一圆形主按钮：空闲为发送箭头、执行时为停止方块、提交及停止处理中为等待指示。停止沿用 data-cancel 原控制器，不添加独立文字停止按钮；离线时不可请求停止，状态不确定仍保留“重新核对停止”的真实操作；原生 cancelling 在无重新核对能力时保持等待，直至服务端确认结束。FinGPT 控件不变。

Claw 首页移除“查看示例”、分类与全部案例卡片，不再展示“浏览研究入口与分类”或“使用现有研究步骤模板”。Agent 日程仍可通过“新建任务”准备草稿，不会自动发送或创建日程；能力统一由＋菜单进入。输入框禁用手动缩放手柄。

会话与项目行菜单使用统一紧凑浮层，移动项目采用固定宽度自定义二级菜单；不使用原生select。列表直接显示项目，长名保持单行省略并提供完整title，当前项目由勾选标明。左右边界自动翻转/夹取，子列表可滚动；方向键/Home/End保持焦点项可见，Esc/左方向键返回父菜单或原触发器。

项目创建与重命名使用同一居中弹窗：标题、文件夹图标与项目名称、取消/主按钮，按主题着色；输入自动聚焦，Tab限制在弹窗内，Esc/遮罩/关闭返回侧栏触发器，保存期间禁用重复提交及关闭，失败保留名称并显示错误。现有项目接口只接受名称，未提供本机源文件夹选择能力，界面不展示无效添加按钮。菜单优先锚定源行右侧，空间不足翻到左侧或窄屏行下方；移动项目支持鼠标悬浮展开与跨缝宽限，键盘和触控点击仍可用。

会话正文不再重复展示会话标题及CLAW/FinGPT标识，名称保留在侧栏和浏览器文档标题；正文只保留紧凑的模型及活动与文件操作，执行/待答/结束状态统一在侧栏对应会话行显示；原生问题卡的等待回答上下文保持。

真实会话的消息/提问区独立滚动，普通输入框作为同级底部区域固定在内容区底端（不用覆盖层压住提问卡）。消息滚动按会话保留，重绘/折叠与切换回来不丢失，首页输入布局不变。

会话输入框随主内容区占满可用宽度，移除固定820px上限；侧栏收起增加280px可用空间时输入框同步增长，展开同步缩回，底部位置及草稿不变。

搜索浮层支持点击外部、右上关闭按钮及Esc关闭，取消未完成的原生搜索并清空查询；关闭焦点桌面回全局搜索、窄屏回导航展开按钮，搜索结果自身操作不误关。外部关闭点击不穿透触发底层操作。

原生待答问题由Host会话摘要直接显示waiting_input，子会话提问映射所属父会话，不依赖先打开详情。已查看完成标记按模式保存在浏览器，绑定本次updated_at；只在会话详情成功打开且页面可见时记录，刷新后保持，下次完成时重新显示未读圆环。该显示偏好不更改原生执行、项目排序或服务器研究数据。

## AIHOT 原页面源码复用与许可

参考 https://github.com/KKKKhazix/AIHOT ，固定提交 `c8704e5313e6b051560365226b3919d7e0ada5ea`。
15个参考文件均已逐文件SHA-256核对；原始源码与摘要在本任务私有logs/aihot-reference归档。
适配 ReportPaper/ReportNav/IssueDots 的页面组织、hot卡片/参与者/趋势和curve单调曲线几何，
实现为RWB原生JS模块，不执行上游React脚本、不复制品牌Logo/字体，不引入第二个Web服务。
源代码许可不覆盖线上内容的再分发权；数据用于本机个人/内部阅读。


Copyright (c) 2026 数字生命卡兹克

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

普通FinGPT未确认受理的待发送请求在既有会话草稿记录中保留会话绑定、请求签名、幂等键和已提交选择。刷新不自动重发；显式重试相同请求复用原键，改变正文或会话后重新生成，存储失败时不发送。已确认受理后清除该待处理记录。

研究截止日期可选；新研究留空默认Host当日，续研留空沿用原冻结日期，显式日期随草稿及待确认请求保存。历史研究应明确选择截止日，不能用访问时钟冒充资料时间。

## 模型服务商与连接

设置 → 模型服务采用横向供应商卡片，显示品牌/通用连接图标、名称、地址、默认模型、凭据状态与当前标记；窄屏将模型与凭据状态移到地址下。DeepSeek 图标来自 cc-switch 官方仓库的 extracted/deepseek.svg，本地静态提供；自定义/本机连接使用现有通用图标，不冒充其他品牌。

添加进入完整页面：搜索/分类 → DeepSeek 官方或自定义 OpenAI 兼容服务 → 连接表单。支持同类多个命名连接；高级连接、连接与测试默认折叠。保留 settings-form、provider、settings-model、model-id、api-key 以及清除/测试事件表面。API Key 仅存在于 DOM 与本次请求，提交即清空；刷新及异步目录更新保留未提交表单节点、输入和焦点。回到选择页保留同协议草稿，换协议不携带 Key。

卡片可显式激活、编辑、查看连接与测试、移除。激活需凭据已配置或已声明合法的本机无 Key；运行/未确认受理、父子研究、交付、断流均阻止修改。已激活连接只可改名/替换或清除凭据；改变地址或模型应新建并显式切换。被会话或日程引用的连接拒绝移除，保证以后仍可切回。无引用连接只从列表归档，凭据不自动销毁。

测试仅针对当前连接，仍显式调用既有 runtime/model/test，附近标明额度消耗和最长 93 秒；保存/连通不表示生成成功。未配置、凭据未知、提交未知和运行时不可管理分别显示。此变更不扩充 Runtime 协议或兼容模型的工具能力；常驻部署和真实模型调用另行授权。

模型服务页顶部仅保留“添加服务商”。手动“刷新状态”位于默认折叠的运行时信息内；进入页面、保存与切换后仍自动读取。重要异常不藏入诊断折叠区。


天软实际返回的“时间/简称/vol”在资产页保留数据日、名称和成交量，原未知单位不补猜；数据读取时间单列。单来源区块调度覆盖 CJPY/AKShare 的单通道容量。真实行情回读与隔离 fixture 界面交互分别记录，均不表示已部署常驻实例。


资产观察沿用最新业务导航的规范入口 `#/assets?view=overview|financials|capital|holders|news|announcements|materials&asset=<证券>&asset_type=stock`；旧 `#/workbench/assets` 保留参数后重定向。`#/assets/funds` 的基金数据、`#/intel/search` 的主题检索及 `#/simulation/etf` 保持各自职责；迁出的两个栏目是按股票代码读取的 Golddata 新闻与公告，不移除主题检索。

2026-10-23 旧规范`asset-history-1`缺source时按原唯一供应商合同解释为Tinysoft，优先于观察的auto默认，保持原qfq及全历史按钮，不改盘、不要求切源重建。新`asset-history-raw-2`缺source属于未绑定来源：页面显示来源未知、禁用新历史请求，重新进入证券也不自动以缺省Tinysoft推进；旧图继续可读，待核验快照。无规范版本时才沿历史section_sources、观察source等已有输入回退。

2026-10-23 空历史轮询保持用户来源选择：同证券无K线时，queued/failed通知不再重复初始化来源、pending或请求serial。固定Tinysoft失败后仍显示用户所选Tinysoft，用户可切回auto新建请求；显式retry仍冻结原失败任务。真正首次或切换证券才完整初始化，空→首批真实行单独初始化近120条视区和最新选中日，旧图、复权及未知来源门保持。

2026-10-23：资产行情数值采用A股红涨绿跌，开高低收各自对真实前收比较；涨跌额/幅按正负着色，零、无效及缺失基准保持中性。沿原主题红/绿变量，只给数值上色；历史十字线、日周月与局部报价刷新同步，计算和冻结数据不变。


2026-10-23：副图采用已批准Wind参考交互：标题可替换、每面板右上角×关闭，底部常用项替换当前面板；仅保留一个＋入口，同时提供增加副图、分类/搜索、常用排序与参数，内层参数暂存、外层确定统一保存，取消不落盘。支持VOL/MACD/KDJ/RSI/BOLL/W&R/SAR/DMI/CCI/BIAS/ROC/OBV/VR/EMV/ATR，每类至多一面板。默认VOL＋MACD保持；日周月先聚合再计算，不改所选日期、视区、筹码版本。PE/PB/持仓无真实历史时仅简短缺口，不生成常数图。涨红跌绿各数值与同快照前收比较，未知/平盘中性。

## 2026-10-23：长期研究档案与机会预警

新增 `#/assets?view=dossiers` 五区档案与 `#/intel/signals` 线索列表，保留主导航、资产行情和原 FinGPT／Claw 输入框。409 保留输入／旧版本，403 清理正文，missing／changed／revoked／过期／覆盖未知分别展示；继续研究只追加冻结草稿，Prompt-only 的 `dossier_handoff_id` 仅在用户实际发送时提交，普通创建／@ 候选预创建不绑定。手动扫描确定性读取冻结资料；A股跟踪默认关闭且不自动采集。MCP 控件独立保留候选 unsupported 与估算费用边界，详见[UI 合同](research-web-dossiers-ui.md)、[扫描](research-web-dossier-scans.md)及[候选](research-web-seek-alpha.md)。


2026-10-23 周／月行情读数修复：顶部与十字线提示均取当前已聚合K线，涨跌额、涨跌幅、振幅和红绿基准相对上一根同周期收盘，不再取月末／周末单日日线；首根缺基准保持未知。开高低收、量额同步整周期，缺聚合口径的换手率和均价不继承末日日值。所选交易日独立保留，筹码累计截止日不随周期变化。日期刻度与十字线日期标签仅出现在最底部价格／副图时间轴；筹码横轴网格关闭，分布、价格轴对齐和峰区标线保持。

副图底栏仅列出当前已显示的面板，选中标签确定当前面板；未显示指标、常用列表与参数统一收进＋目录，不把所有常用项铺在底栏。关闭全部副图后仍保留＋入口。


2026-10-24：今日发现改为原生双栏：原始资讯/已有事件独立列表，发布时间先排序再截取；来源筛选和关联选择器保持稳定id用于重绘焦点恢复，移动列表纵向可滚动。研究/跟踪抽屉保留键盘、inert与显式提交合同，事件传导、标的和履历不丢失。
# 资产区间统计补充合同（2026-10-25）

主图右键拖选形成单个区间，浮窗可拖动、修改起止日期和关闭；重新拖选替换原区间。周/月柱选择映射到其覆盖的真实日线，统计范围与可见窗口、历史指针及筹码截止日分开；切换资产或数据版本清除旧选区。键盘用户从“更多”打开日期输入，Esc关闭。选区不触发厂商或模型调用。

回撤/上涨使用Wind截图一致的区间最低/最高极值比，并在字段说明中标明不是时间有序最大回撤。年化按250个交易日及有效日线数计算，缺少连续扫描覆盖时不提供完整区间合计。前收需要同版本/复权及扫描相邻证据；行业基准、原始量额均价的单位或价格基础未核实时显示未取得。设计、数学回归、隔离预览和认证常驻效果分别验收；源码存在不代表已部署。

私网仅服务 Host 在状态栏显示“外部研究宿主”。研究执行由外部宿主处理，历史索引保留并标记原生正文可用性，资料和数据查看沿现有页。

常驻主账号仅服务模式使用当前 Web 静态资源，继续显示外部研究宿主。WeKnora OAuth 先进入 RWB 登录与选材页面。

FinGPT 启用新执行器后使用 `#/qa`，保留 RWB 输入、资料和输出格式控制。专业协作使用 `#/specialist`。

FinGPT 的页面投影和研究发送检查由独立模块承接，保留 `app.mjs` 的 256 KiB 静态健康检查及预留空间。
FinGPT 深链接启动时先读取一次 Runtime 状态，以确定会话入口。初始化其余目录时复用该结果，用户主动刷新仍读取当前状态。

模型服务表单以 hidden input 提交固定协议身份，避免隐藏 select 的 option 被禁用导致 FormData 丢失 provider。API Key 仍由用户在设置页填写，提交后清空；未保存连接不会被标为可用，新增连接不自动切换当前 DeepSeek。

## FinGPT 完整工作台

显式配置原生工作台后，`#/fingpt` 与旧 `#/qa` 统一进入 WeKnora 完整应用；RWB 主导航保留，移除原 FinGPT 的重复会话栏和编辑器。独立入口在每次进入时走原生登录，壳局部重绘不拆卸工作台 iframe，避免打断执行流；Claw 与其他页面的渲染不变。账号映射、配置、原生 token 生命周期及删除边界见[工作台合同](research-web-fingpt-workspace.md)。

## 样式尺度与裸值预算（2026-11-26）

`app/research_web/ui/tokens.css` 是间距、字号、圆角、行高、字重、动效和层级的唯一
尺度来源，在 `index.html` 中先于组件样式表加载。新增或修改样式应引用 `var(--space-*)`、
`var(--text-*)`、`var(--radius-*)`，不再直接写数值。

`scripts/check_ui_tokens.mjs` 与 `tests/javascript/research_web_tokens.test.mjs` 共同守住
这条约束：`ui/.token-debt.json` 记录各样式表当前的裸 px 数量，检查只允许该数字下降；
新建样式表若含裸 px 会直接失败。迁移方式是按文件引用 token、逐次收紧预算，不整仓
批量替换。改动前的实测背景是 214 种不同 px 值、6506 处裸 px、仅 30 个变量定义。

### 语义色角色（2026-11-26）

`tokens.css` 在间距与字号之外增加颜色角色，样式应引用角色而非字面值：

- 状态：`--color-success` / `--color-warning` / `--color-danger` / `--color-info`，各带 `-bg` 与 `-line`
- 涨跌方向：`--color-up` / `--color-down`，以及 `-soft` 版本
- 表面层级：`--color-elevated` / `--color-sunken` / `--color-overlay` / `--color-well` / `--color-wash` / `--color-wash-strong` / `--color-selected-wash`
- 阴影：`--shadow-sm` / `--shadow-md` / `--shadow-lg`

涨跌色与状态色**刻意不共享定义**：`--color-up` 不引用 `--color-danger`，因此"A 股红涨"与"危险提示"可以独立调整。`check_ui_tokens.mjs` 同时守住裸 px 与裸色两套预算，均只减不增。

M2 在 `tokens.css` 新增 `--glass-*` 磨砂与交互偏好令牌（`--glass-ink`、`--glass-wash`、`--glass-backdrop-wash`、`--glass-panel`、`--glass-rail`、`--glass-card`、`--glass-overlay`、`--glass-edge`、`--glass-highlight`、`--glass-shadow`、`--glass-filter`、`--glass-ease`、`--glass-spring`、`--glass-motion-fast`/`--glass-motion`/`--glass-motion-slow`、`--glass-nav-size`、`--glass-setting-space`、`--glass-font-scale`），并支持 `[data-glass='clear'|'solid']`、`[data-density='compact']`、`[data-contrast='high']`、`[data-font-scale='compact'|'large']`、`[data-rail-mode='compact']`、`[data-motion='reduced']` 与 `@media (prefers-reduced-motion: reduce)`；`ui_frontend/src/styles/shell.css` 全量消费语义令牌，保持 `0` 处 `>3px` 裸 px 与 `0` 处裸 hex 颜色。

### 事件处理拆分（2026-11-26）

`app.mjs` 的四个顶层事件监听器曾合计 1702 行，其中 click 919 行含 298 个 if 分支、仅 8 处委托给 controller——新增一个按钮要改这个巨型函数。拆分按"依赖最少、内聚明确"逐步迁移，每刀独立验证。

第一步提取 `clipboard-actions.mjs`（复制答案、复制链接），依赖通过 `createClipboardActions({getState,getCopied,setCopied,render,schedule,writeText})` 注入，不直接引用 app.mjs 闭包。仍由原 click 监听器调用，行为与界面不变。后续按同样模式处理连接管理（约 220 行）与文档引用（53 行），submit/keydown/change 在 click 收敛后再动。

第二步提取 `dataset-reference.mjs`：回答正文的数据集引用跳转（`data-doc-ref`）。原逻辑需同时改
`contextCollapsed`/`contextOpen`/`contextTab` 三处状态、重绘、定位卡片、计算滚动并闪示；
现由 `createDatasetReference({openContext, render, root, schedule})` 注入，三处状态写入收敛为
一次 `openContext({collapsed, open, tab})`。仍由原 click 监听器调用。

第三步提取 `local-integration-filter.mjs`：本地集成分类切换（`data-local-category-target`）与
Office 自动验证取消（`data-office-auto-cancel`）。两者都是纯 UI 簿记——改状态、重绘、恢复焦点。
依赖通过 `createLocalIntegrationFilter({setCategory, getConsentTarget, setConsentTarget, render, root})`
注入；`CSS.escape` 增加无 DOM 环境降级。连接管理其余分支因共享轮询 guard 与目录刷新语义，
需先收敛为上下文对象再整体抽出。

### Office 自动验证同意（2026-11-26）

`office-auto-consent.mjs` 收敛了原先内联在 click 监听器里的 58 行流程：目标解析、破坏性方向的二次确认、乐观更新、逐项排队、批次轮询、目录刷新与中途放弃。复用 `connections.mjs` 既有的 polling guard 与 consent queue。

参数由 `enabled` 改名为 `currentlyEnabled`——它表示"当前已启用"，关闭才需要确认；原命名容易反向理解。`officeConsentTargets`、`officeConsentNeedsConfirm` 为纯函数，可独立测试。

### 数据源连接操作（2026-11-26）

`source-connections.mjs` 收敛了 click 监听器里四个同形分支：移除本机配置与凭据、切换自动检测许可、执行探测、验证 HTTP 授权。每个方法负责解析来源标签、确认风险方向、走共享 action 包装、刷新目录与详情、给出稳定提示。

`sourceLabel` 在来源已不存在时回退到原始 id；`sharedImpactNote` 只对知丘系列提示共享账号池影响。`connectionProbeBusy` 与 `selectedConnectionConfiguration` 由此模块统一管理，不再由各分支手工置位。启用与停用自动检测都需要确认，这是既有行为。

### 表单处理模块（2026-11-26）

submit 监听器原有 434 行、26 个分支。七个表单批量抽离为两个模块：

- `asset-forms.mjs`：资产观测、自选、笔记、提醒。后三者共用 `postAndRefresh`；观测保留完整生命周期。`windRangeError` 是纯函数，Wind 的「不超过 60 个日历日」与日期不可解析时的失败关闭都在这里。
- `automation-forms.mjs`：投递渠道、自动化、报告日程。`buildSchedule`/`buildDeliveryChannel`/`automationTarget` 均为导出的纯函数，可脱离 DOM 校验 once/weekly/monthly 差异与 SMTP/webhook 载荷差异。

`app.mjs` 该七处由 148 行降为 28 行。

### 列表键盘导航（2026-11-26）

`list-keynav.mjs` 统一了「Home/End 跳到两端、方向键步进并回卷」这一规则。全仓曾有 6 处实现，其中两处用 `Math.max(0, indexOf(...))` 把未知值钉在 0，导致 `ArrowLeft` 时跳到末尾而非首个——这是真实的行为差异，合并时按各自原语义保留并用测试固定。

`nextListIndex` 为纯函数，支持水平/垂直轴与「无选中项时从哪一端进入」。`capabilities.mjs`、`capability-workspace.mjs`、`mcp-marketplace.mjs` 已迁移；`app.mjs` 与 `asset-search.mjs` 的 4 处内联写法语义略有差异，留待逐处比对。

2026-11-26 列表键盘导航收尾：`asset-search.mjs` 的垂直导航改用 `nextListIndex({axis:'vertical'})`；发现抽屉的 Tab 陷阱改用 `trapTabFocus`，与能力预览、MCP 对话框统一。project 编辑器对话框因使用更窄的可聚焦选择器（仅 input/button），保持原样以免改变可聚焦集合。

2026-11-26 紧急修复：`focus-trap.mjs` 与导入曾在合并顺序下缺失，导致 master 上 `trapTabFocus` 未定义。已补回模块、导入与测试；发现抽屉的 Tab 焦点陷阱恢复为与能力预览、MCP 对话框同一实现。

2026-12-02 统一 DataHub 前端客户端：`app/research_web/ui/datahub-client.mjs` 将市场总览、资讯雷达、财经日历与基金页面取数统一迁移至 `/api/research/data/tools`、`/api/research/data/tools/{tool_name}/execute` 与 `/api/research/data/system/{scope_key}/*`；移除对已下线 `/api/research/intel/*` 及旧 `/api/research/market/*` 取数接口的调用，其余页面路由、草稿恢复与 CSP 不变。

### React 工作台壳层与设置（2026-12-02，M1–M5）

壳层构建使用 `app/research_web/ui_frontend/`（React 19.2.0 + TypeScript 5.9.3 + Vite 7.2.4）源码目录与 `app/research_web/shell_assets.py` 校验模块，构建产物 `shell.js`、`shell.css`、`THIRD_PARTY_LICENSES.md` 与 `build.json` 输出至 `app/research_web/ui/shell-dist/`（不入源码仓库，由安装器与镜像构建生成）。`ui/app.mjs` 挂载 `createWorkbench()`。React 管理磨砂通透工作台布局、一级导航、二级侧栏、顶栏、右侧上下文面板与完整 8 页签设置工作台（`general`、`users`、`model`、`data`、`local`、`channels`、`hot`、`docs`）。二级导航、对话、行情、能力中心、报告和账号等继续走已有路由与事件委托，通过插槽与独立 DOM 挂载宿主渲染。壳层模块加载失败时记录 `workbench_shell_unavailable`，并显示兼容壳层。

- **M2 基础组件库**：`ui_frontend/src/components.tsx` 提供 13 个可复用共享原语（`GlassSurface`、`GlassCard`、`GlassModal`、`Button`、`Badge`、`Field`、`SecretInput`、`Select`、`ToggleSwitch`、`SegmentedControl`、`Tabs`、`StatusBanner`、`StateView`），配合 `icons.tsx`（`ShellIcon` / `hasShellIcon`）与 `styles/shell.css`（零裸 px >3px、零裸 hex）。
- **M3 壳层组件化与控制器抽离**：以 `PrimaryRail.tsx`、`SecondarySidebar.tsx`、`Topbar.tsx`、`ContextPanel.tsx` 与 `workbench.tsx` 替换字符串拼接壳层，保留移动端 `.context-panel` 焦点陷阱与 `Escape` 焦点恢复，保留多用户 `server/session.mjs` 与 `profile.css` 门控与样式契约；同时从 `app.mjs` 抽离 6 个独立 `.mjs` 控制器（`shell-bridge.mjs`、`session-actions.mjs`、`capability-actions.mjs`、`claw-actions.mjs`、`asset-page-bridge.mjs`、`mcp-controller.mjs`），使 `app.mjs` 维持在 `<= 256 KiB` 预算内（Phase 2 当前 `206,581` B）。
- **M4 设置工作台与第一阶段零后端流程闭环**：`SettingsWorkbench.tsx` 为 `users`、`model`（`[data-model-profiles-root]`）、`data`（`[data-connection-scope="data"]`、`[data-research-warehouse-root]`、`[data-research-knowledge-root]`）、`local`（`[data-local-integrations-console]`）与 `hot`（`[data-hot-workspace]`）保留空 DOM 插槽宿主以免 React VDOM 与原生 `replaceWith` 冲突；通用设置提供主题（跟随系统/浅色/深色）、玻璃质感（磨砂/通透/不透明）、动效、界面密度、对比度、字号缩放与主导航栏模式，并支持一键恢复默认外观（`theme.js` + `rwb-appearance-change`）及 `/api/server/discovery-tracking-status` 环境诊断（单机 `404` 降级为单机运行模式，多用户 `401`/`403` 与异常分别标注）。模型连接页面显式展示 `GET /api/research/runtime` 诊断与多连接表单；数据源中心补齐 `ext_finance_mcp` 凭据配置；本机集成提升展示 `GET/PUT /api/research/runtime/tabbit`（Tabbit CLI）配置与重启提示（兼容租户 `403`）；新增「渠道与偏好」页签（`#/settings/channels`）集中管理 `GET/PUT /api/research/delivery-channels` 外发交付渠道与 `GET/PUT /api/research/assets/chart-preferences` 账号级资产图表默认偏好。

### 第二阶段核心业务页面迁移与设置闭环（2026-12-03，M1–M5）

第二阶段在保持第一阶段壳层、认证边界与 `shell-dist` 单包静态校验不变的前提下，将三大核心交互业务工作台迁移为 React 19 组件，并完成设置工作台的后端接口闭环与 `app/web/` Phase 2 退场：

- **核心业务页面 React 组件化（`FinGPTWorkspace.tsx`、`MarketWorkspace.tsx`、`AssetWorkspace.tsx`）**：
  - `workspace-types.ts` 定义 `FinGPTWorkspaceProps`、`MarketWorkspaceProps`、`AssetWorkspaceProps`，并在 `workbench.tsx` 中扩展 `WorkbenchProps`（`<main id="main">` 渲染优先级：`settings` → `reactFinGPT`（`fingpt && !preserveFinGPT`）→ `market` → `assets` → `LegacyMarkup`）；`entry.tsx` 同步导出三个工作台组件与相关类型。
  - `FinGPTWorkspace.tsx` 承接 `#/fingpt`、`#/qa`、`#/specialist`、`#/claw` 与 `#/fingpt?view=projects`（委托 `clawActions.mainPage()`）；保留 `#composer`、`#prompt`（按 `accountNamespace` 稳定挂载 `<textarea>`，IME 组合输入期间不触发 `flushSync` 或覆盖选区）、`#messages`、`#model-select`、`#research-depth`、`#research-as-of`、`#file-input`、`#skill-select`、`#composer-add`、`#composer-model`、`#slash-options`、`#tabbit-options`、`[data-cancel]`、`[data-upload]`、`[data-slash-search]`、`[data-skill-shortcut]`、`[data-new]`、`[data-research-source]`、`[data-specialist-confirm]`、`[data-dropzone]`、`[data-paste-support]` 与 `.quick-skills`。当 `isNativeFinGPTEntry(state.route)` 为真时保持 `preserveFinGPT=true`，不卸载 `.fingpt-native-frame`（WeKnora iframe）。`core.mjs`/`app.mjs` 继续持有 `EventSource` 流式连接、草稿隔离与 `specialist_budget` 幂等键；消息文本与 Markdown 通过安全虚拟 DOM 节点渲染（无未转义 HTML 注入）。
  - `MarketWorkspace.tsx` 承接 `#/market` 现役视图（`dashboard`、`ranking`、`sectors`、`macro`、`cockpit`；历史 `#/market?view=calendar` 由 `core.mjs` `legacyRouteTarget` 统一重定向至 `#/intel/timeline`，旧 `market-calendar.mjs` 与 `CalendarHostView` 已于 2026-12-16 退役），保留 `.market-page`、`.md-page`、`.md-time-scroll`、`.md-chart-points`、`.md-drawer`、`[data-md-action]`（含 `day`、`chart-point`、`event`、`close`）与 `[data-md-focus]`，并在统一侧栏激活时继续隐藏内容区重复标签；ECharts 通过 `window.echarts?.init` 在独立 `useEffect` 内挂载、绑定 `ResizeObserver`、卸载时 `dispose()` 并标记 `data-chart-ready="true"`（无 ECharts 时提供 SVG 折线与空态降级）。
  - `AssetWorkspace.tsx` 承接 `#/assets`、`#/assets/indexes|funds|bonds` 与 `#/workbench/...`，保留 `[data-asset-identity]`、`[data-asset-view]`、`[data-observation-id]`、`[data-asset-tab]`、`[data-asset-chart-slot]`、`[data-asset-topic-slot]`、`[data-asset-research-slot]`、`[data-asset-workspace-notices]`、`[data-asset-personal]`、`<rwb-watchlist-import>`（`accountNamespace` + `draftInstanceId` 双绑定）与 `[data-workbench-query]`，并以 `Chart.js` 渲染资金流向画布（`data-chart-ready="true"`）。
  - `shell-bridge.mjs`、`market-dashboard-view.mjs` 与 `asset-page-bridge.mjs` 负责向 `workbench.paint(...)` 投影结构化 view-model；未迁移路由（`discovery`、`signals`、`simulation`、`skills`、`reports`、`research-bot`、`progress`、`frameworks`、`operations`、`intel`、`account` 等）继续由 `LegacyMarkup` 插槽宿主兼容渲染，原有 `.mjs` 导出函数全部保留。
- **设置工作台后端与前端闭环（`SettingsWorkbench.tsx` + `core.mjs` + `connections.mjs`）**：
  - 全部设置与同步写操作统一通过 `core.mjs` `api.request(...)` 发送（自动携带 `X-RWB-Page-User`、`credentials: 'same-origin'` 与必要的 `X-Research-User-Action: ?1`）。
  - 通用页签接入账号级外观偏好同步（`GET/PUT /api/research/appearance` + `data-appearance-sync-status` 徽标）、进程内运行时诊断安全刷新（`POST /api/research/runtime/refresh`，`data-runtime-refresh=""`）以及管理员多用户发现追踪受控操作（`POST /api/server/discovery-tracking/control`；主常驻实例 `3081/8088` 显示受保护徽标并拒绝暂停/恢复）。
  - 数据源页签为 `ext_finance_mcp` 增加显式在线握手校验按钮 `data-verify-source-auth="ext_finance_mcp"`（「验证 MCP 连接（不取数据）」）与 `authorization_check` 状态展示；渠道页签补齐渠道测试发送（SSRF 防护 + 滑动窗口限流 + 幂等键 + 脱敏错误）与删除二次确认（引用保护 `409`）。

### 第三阶段全量业务工作台与全局浮层组件化（2026-12-03，M1–M6）

第三阶段在不更改任何后端 HTTP/SSE 路由、唯一 DSH 执行器、DataHub 合同或存储边界，且保持 `app/web/` 剩余 22 个文件与桌面路径原封不动的前提下，完成了 Web 工作台全部剩余业务页面与全局交互浮层的 React 19 全量组件化迁入：

- **M1 共享契约、安全工具与 EventLab 复用区**：
  - `workspace-types.ts` 扩展覆盖 Domain 1–4 全部业务工作台及 `OverlaysHostProps` 的类型定义（`WorkbenchProps` 新增字段均保持可选兼容）；`workspace-utils.tsx` 提供共享的 `sanitizeHref`、`SafeMarkdown` 与紧凑 `DataTable`（所有 React `.tsx` 组件禁用 `dangerouslySetInnerHTML`，仅保留 `workbench.tsx` 的单测兼容 `LegacyMarkup`）。
  - `EventLabSection.tsx` 抽取统一事件研究时间线与策略事件评分界面，由 `#/intel/timeline` 与 `#/simulation/events|scores` 复用。
- **M2–M4b 全域业务工作台与桥接纯投影（Domain 1–4）**：
  - **Domain 1（`IntelWorkspace.tsx` + `intel-bridge.mjs` + `styles/phase3-intel.css`）**：承接 `#/intel*`（含 `#intel-detail-title` 详情抽屉与 `Escape` 回焦）、`#/intel/discovery`（`.d-drawer`、`.inert` 隔离、`Escape` 关闭与触发源回焦）、`#/intel/hot`、`#/intel/signals` 与 `#/assets?view=dossiers`、`#/intel/timeline`（委托 `EventLabSection`）、`#/intel/search` 与 `#/aihot*`（含 `.aihot-outline-dialog` 与 `.aihot-faces[open]`）。
  - **Domain 2（`SimulationWorkspace.tsx` + `simulation-bridge.mjs` + `styles/phase3-simulation.css`）**：承接 `#/frameworks`、`#/frameworks/:slug`（稳定 `iframe[data-native-framework]` 宿主 ref、`app.mjs` 身份与 revision 门控防止 Bot 流式更新时重绑清屏、以及 React `[data-framework-bot-slot]`）、`#/simulation` / `#/simulation/etf`（严格映射 `etf-paper`）、`#/simulation/strategies`、`#/simulation/events` 与 `#/simulation/scores`。
  - **Domain 3（`SkillsWorkspace.tsx` + `ReportsWorkspace.tsx` + `skills-reports-bridge.mjs` + `styles/phase3-skills-reports.css`）**：承接 `#/skills`（`library`/`mine`/`plans`/`connections`/MCP 市场与 `.mcp-server-dialog`/`market`/`data`/`#cap-editor-form`/`.capability-preview-dialog`，以及空叶零子节点 `[data-plugin-workspace]` 宿主供 `plugins-workspace.mjs` 安全挂载）、`#/automations` 与 `#/reports*`。
  - **Domain 4（`OperationsWorkspace.tsx` + `ProgressWorkspace.tsx` + `AccountHistoryWorkspace.tsx` + `OverlaysHost.tsx` + `ops-bridge.mjs` + `styles/phase3-ops-overlays.css`）**：承接 `#/research-bots`、`#/fingpt?view=projects` 与 `#/claw?view=projects|plans|skills`（发出 `data-rwb-react-claw-views="true"`，不发射 `data-rwb-react-fingpt`）、`#/operations`、`#/progress`、`#/history`、`#/account` 及全局浮层 `OverlaysHost`（`#rename-form`/`#rename-title`、`#delete-session-form`、`#purge-session-form`、`#document-create-form`/`#document-edit-form`、`.nav-project-dialog`、`.session-action-menu`/`.session-project-menu`、`.scenario-panel` 抽屉与 `.inert`/回焦协调）。
- **M5–M6 壳层集成、监听守卫、`shell-dist/` 构建与多维验收**：
  - `workbench.tsx` 与 `entry.tsx` 接入全量 React 工作台与 `OverlaysHost`；`shell-bridge.mjs` 统一重导出各 Phase 3 桥接投影构造器；`app.mjs` 保持 `222,782` 字节（`<= 256 KiB` 预算内），向 `workbench.paint(...)` 传递 `page: ''` 与 `overlays: ''`，并在 `app.mjs` 与 `progress.mjs` 根事件监听中添加 `!target.closest('[data-rwb-react-*]')` 守卫及跳过 React 托管根下的命令式 `replaceWith` / `button.disabled` / `.inert` / `restore` 操作；所有既有 `.mjs` 纯函数与控制器导出全部保留。
  - 四个 `phase3-*.css` 模块与 `styles/shell.css` 保持 `0` 处 `>3px` 裸 `px` 与 `0` 处裸 hex 颜色，编译生成 `app/research_web/ui/shell-dist/` 并通过 `test_static_delivery.py` 的 `test_css_custom_properties_resolve` 检验；配套单元与孤立 Playwright Chrome 端到端回归见 `tests/javascript/research_web_phase3_{intel,simulation,skills_reports,ops,pages}.test.mjs` 与 `tests/e2e/research_web_phase3_pages.mjs`。

### 第四阶段收官：高密度表格键盘可达性与桌面端/`app/web/` 整体退场（2026-12-03，R1–R3）

第四阶段在第三阶段全量 React 19 工作台基础上完成了高密度表格窄屏键盘可达性打磨，并经用户明确授权完成桌面端资产与历史旧入口 `app/web/` 的整体退役：

- **R1 高密度表格窄屏键盘可达性与样式修整**：
  - 补齐 4 处手写 `.market-table-scroll` 滚动容器与表头语义，与 `workspace-utils.tsx` 中 `DataTable` 对齐：
    - `workspace-utils.tsx`（`SafeMarkdown` 表格）：添加 `tabIndex={0}`、`role="region"`、`aria-label="Markdown 数据表格"` 与 `<th scope="col">`；
    - `MarketWorkspace.tsx`（本地 `DataTable`）：新增可选 `ariaLabel?: string`，设置 `tabIndex={0}`、`role="region"`、`aria-label={ariaLabel || '市场数据表格'}` 与 `<th scope="col">`，并为 6 处调用（`涨幅前列`、`跌幅前列`、`实时行情表`、`板块资金流向`、`30 日市场资金流历史`、`财经日历列表`）传入明确语义标签；
    - `AssetWorkspace.tsx`（`AssetTable`）：新增可选 `ariaLabel?: string`，设置 `tabIndex={0}`、`role="region"`、`aria-label={ariaLabel || '资产明细表格'}` 与 `<th scope="col">`，并为 2 处调用（工作台与专题表）传入语义标签；
    - `OperationsWorkspace.tsx`（Claw `已确认日程` 表）：为 `.market-table-scroll` 添加 `tabIndex={0}`、`role="region"`、`aria-label="已确认日程"`（表头已有 `<th scope="col">`）。
  - `styles/shell.css`：新增 `.market-table-scroll:focus-visible { outline: 2px solid var(--focus); outline-offset: -2px; }` 与 `.market-table-scroll { max-width: 100%; ... }`，并为 `.rwb-card, .glass-card` 及 `.asset-observation-page .asset-topic-blocks > *` 补齐 `min-width: 0; max-width: 100%`，防止 390px 窄视口下宽表格撑破网格容器导致页面级横向溢出。
  - 在 `tests/javascript/research_web_{shell_frontend,phase2_pages,phase3_pages,phase3_ops}.test.mjs` 与 `tests/e2e/research_web_phase{2,3}_pages.mjs` 中补充 `390x844` 窄视口真实键盘 `Tab` 聚焦 → `:focus-visible` 外框与 `ArrowRight` 横向滚动（`scrollLeft > 0`）断言，并重建校验 `app/research_web/ui/shell-dist/`。
- **R2 桌面端与历史 `app/web/` 整体退役**：
  - 移除 `app/web/` 剩余全部 22 个文件（`22 -> 0`）、`app/api/main.py` 中的 `NoCacheStaticFiles` / `/static` / `GET /` 模板路由（保留 `/health`、`/_version` 与 `/api/*`）、以及 `src-tauri/`、`desktop/`、`scripts/desktop/`、`scripts/run_asset_search_e2e.sh`、`.github/workflows/desktop-{verify,release}.yml`、`pnpm-lock.yaml` 与 23 个历史静态/桌面测试文件。

#### 各阶段后续项

全部原第一阶段待确认项已于第二、三、四阶段完成闭环，详见 [阶段演进与收官闭环清单](research-web-ui-phase1-pending.md)。

| 项目 | 当前状态与收口结论 |
| --- | --- |
| 报告交付渠道 | 第二阶段已完成 `DELETE /api/research/delivery-channels/{channel_id}` 与 `POST /api/research/delivery-channels/{channel_id}/test`（含引用保护、SSRF IP 固定、5 次/60s 限流、幂等键与脱敏错误）及前端删除确认与测试闭环。 |
| 图表与外观偏好 | 第二阶段已完成 `GET/PUT /api/research/appearance` 账号级同步、本地 `localStorage` 降级与移动端 `railMode` 隔离（`<=1050px`）。 |
| 运行与发现 | 第二阶段已完成 `POST /api/research/runtime/refresh` 进程内诊断刷新与 `POST /api/server/discovery-tracking/control` 受控操作；主实例（`3081/8088`）发现追踪暂停/恢复保持受保护拒绝（`409`）。 |
| `ext_finance_mcp` 校验 | 第二阶段已开放 `POST /api/research/data/sources/ext_finance_mcp/configuration/verify`（仅握手与工具列表探活，不下载业务数据、不轮换密钥）及前端验证按钮。 |
| 历史工作台与桌面端 | **第四阶段（2026-12-03）已完成整体退役**：`app/web/` 完成 `22 -> 0` 文件移除，`app/api/main.py` 移除 `GET /` 与 `/static` 挂载（保留 `/health`/`/_version`/`/api/*`），同步移除 `src-tauri/`、`desktop/`、`scripts/desktop/` 等桌面资产，详见 [app_web 模块文档](modules/app_web.md) 与 [desktop_packaging 退役说明](desktop_packaging.md)。 |
| 业务页面组件化与可访问性 | **第三、四阶段已完成闭环**：第三阶段完成全部工作台与 `OverlaysHost` 组件化；第四阶段 R1 补齐全部 `.market-table-scroll` 窄屏键盘可达性（`tabIndex={0}`、`role="region"`、`aria-label`、`<th scope="col">`、`:focus-visible` 与 `min-width: 0`）。 |

### DataHub 契约归位与文档中心 SSOT 同步（2026-12-03，Phase 1）

- `app/research_web/ui/progress-data.json` 同步 `33` 项投资大师统计并新增 `datahub-ssot-docs-unification-phase1` 进展条目；`docs/CHANGELOG.md` 自动生成区经 `node scripts/check_product_progress.mjs --write` 保持一致（前端壳层、路由与设置界面代码未作结构调整）。
- 文档中心（`/api/research/documentation/`）同步展示「数据工具（DataHub Tools）」四态可用性徽章与「Skills（研究技能）」97 项内置能力包（83 项 Skill 含 33 位投资大师、4 项 Workflow、10 项 Method）逐项状态徽章，移除原先误导性的整页计算器停用横幅。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：连接管理页（`ui/connections.mjs`）新增 `ext_gjresearch` 外部数据源凭据与连通性卡片，未改动外壳层与路由拓扑。**
> **2026-12-06（设置中心全 11 页重构）：全部 11 个设置子页迁至原生 React `.rwb-sp-*` 分组卡片（`settings-panel.css`），修复设置弹窗模糊背景保持、侧栏泄漏与搜索关键词索引，图表偏好支持覆盖更新已保存方案，模型服务/运行与用量/研发进展均支持弹窗内零抖动切换与缓存。**
> **2026-12-07（数据源单源探测与保存状态刷新）：`ui/source-connections.mjs` 与 `ui/app.mjs` 在保存配置、删除配置、迁移配置及单源测试连接完成后同步刷新 `integrations`，避免界面继续停留在旧的集成故障横幅。**
> **2026-12-07（技能/连接器分栏、跟手侧栏与设置内嵌插件）：`PrimaryRail.tsx` 升级为常驻单浮层 GPU 跟手滑行；「能力」主菜单收敛为技能/连接器并将「插件与沙箱」内嵌为设置分区 `#/settings/plugins`；技能页拆分为国内/国外大师并去卡片图标，连接器升级为 9 域 63 工具与定高毛玻璃「添加 MCP」弹窗。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->
<!-- sync-note 2026-12-08: 情报中心 4 子页（实时资讯/热点洞察/研究洞察/事件日历）升级为贴边双栏拼接终端与极简资讯阅读抽屉，全站 `<StateView variant="loading">` 升级 5 版式微光骨架屏，底部全局搜索栏按钮同步外观主题色 `var(--accent)`，资产/市场导航收敛为全市场看盘与市场侧栏指数/基金/债券入口并补齐 F9 视图与 K 线指标偏好。 -->
<!-- sync-note 2026-12-09: 全站刷新按钮统一升级为 `<RefreshButton>`（`.rwb-refresh-btn` + Lucide `RotateCw`），各模块子页顶栏固定吸顶；设置与账号菜单挂载点迁至 Topbar 右上角并修复设置弹层被底栏遮挡及资产搜索下拉对齐；设置页状态标签升级为 Linear 极简无框指示点，模型服务升级为统一单卡清单与设置内子页新增流，插件与沙箱修复分段开关嵌套描边与范围切换闪烁并统一主题主按钮，同时修复深色模式下渠道 SVG 快捷图标不可见问题。 -->
<!-- sync-note 2026-12-09-r2: 主题主按钮与分体按钮全站对齐 `--action`/`--on-action`/`--action-hover`/`--action-pressed`（修复 `+ 新建技能` 分体下拉箭头 `.rwb-skills-split-caret`、`.rwb-skills-btn-primary`、`.rwb-editor-backdrop` 与 `.capability-preview-dialog` 主按钮、`.rwb-agent-send-btn`、`.framework-bot-launch` 及旧表单提交按钮黑底漂移，并补齐 `appearance.css` 暗色预设 `--action-hover`/`--action-pressed` 对比度）；清理 `#app .app-shell #main` 与 `.rwb-skills-main` 叠层径向灰斑及条带（`[data-glass='solid']` 保持纯 `var(--canvas)`）并将 `.rwb-state[data-variant='empty']` 与 `.rwb-connector-empty` 升级为高对比度 `--surface` 磨砂卡片；上线技能与连接器吸顶头 `.rwb-skills-pinned-head`（固定 `.rwb-skills-hero` 与「最近与常用」`.rwb-skill-quick-strip`/`.rwb-connector-unlock-strip`，保持 `.rwb-skills-create-menu` 在 `z-index: 40` 不被裁剪）及跨工作台共享吸顶页头 `.rwb-sticky-page-head`（`max-width: none`，基于 `--rwb-page-pad-top`/`--rwb-page-pad-x` 覆盖 Skills 子视图、Reports、Market、Asset、Intel、Simulation/EventLab、Operations、Progress 与 Account/History，并重置内嵌 `.capability-workspace-subnav`/`.rwb-subnav`/`.report-workspace-tabs` 粘性叠层；补齐资产自选 `<= 68rem` 窄视口 `#main` 整页滚动与 `.asset-wl-toolbar` 吸顶、情报 4 子页 `<= 48rem` 顶栏 `.rwb-wl-subnav` 响应式换行与日历/研报筛选条吸顶以及多资产历史检索下拉）。 -->
<!-- sync-note 2026-12-10: 热点洞察（`#/intel/hot`）升级为全宽无框买方终端：新增防碰撞「拥挤度四象限 | 动量热力图」全景视图、三栏无框金融数值矩阵（含 20 日轨迹微折线与国盛拥挤度方向）、紧凑数据表双视图、2–3 主线横向赔率对比抽屉、一键「今日晨报 ↗」入 Harness、右侧 Tab 化情报栏与双向主线跳转胶囊，以及详情页 8 格金融 KPI 仪表带；实时资讯（`#/intel/discovery`）新增「快讯电报 | 机构观点」双模式与双向主线胶囊，`ui/app.mjs` 为 `shell.js` 瞬态 503 增加自动重试且保持 256 KiB 体积上限内。 -->
<!-- sync-note 2026-12-10-r2: 能力模块（技能与连接器）按方案 B 统一信息架构：左侧栏顶部双项对称收口「全部技能 / 我的技能」与「全部数据接口 / 待配置接口」（`skills-reports-bridge.mjs` 透传 `catalogEntries` 保证切换不引起侧栏计数归零），右上角吸顶顶栏当时在搜索框旁分别提供「导入技能」与「添加 MCP」（2026-12-18 移除连接器工具栏的添加入口，保留搜索）；补齐待配置接口全就绪空态并将外部 MCP 卡片截断文本对齐 `data-tooltip`。 -->
<!-- sync-note 2026-12-11: 账号页（`#/account`，`AccountHistoryWorkspace.tsx`）重构为与设置页一致的居中极简分组列表（本机数据源 + 个人令牌），去除冗余快捷入口与旧版「已授权应用」卡片，支持一键下载跨平台桥接启动包与单行签发永久个人令牌；同步将全站在线状态圆点（`.tiny-dot.active` 等）与外观主题色 `--accent` 统一并写入 `UI_STANDARDS.md`。 -->


## 2026-12-11 市场全景、资产图表 F9 与全局壳层外观同步

- 市场页升级为原生 React 五视图（市场全景 / 综合排名 / 板块与情绪 / 宏观与择时 / 投研指挥舱），由 `market-hub.mjs` 与 `MarketWorkspace.tsx` 驱动（原财经日历已统一收口至 `#/intel/timeline`，旧 `#/market?view=calendar` 在 `core.mjs` 统一重定向，`market-calendar.mjs` 收缩为无运行时引用的退役 stub 以满足安装静态资产校验）；其余历史静态文件继续保留以满足既有安装校验契约。
- 资产与自选新增 `asset-wind-rail.mjs`、`watchlist-tools.mjs` 与 F9/图表布局增强；全局壳层抽离 `shell-loader.mjs`（支持 `__RWB_BASE_PATH__` 子路径挂载）与 `page-guide-catalog.ts` 页面指引。
- **2026-12-11（情报中心升级 PR 2）**：`IntelWorkspace.tsx` 与 `phase3-intel.css` 同步支持机构观点详情阅读、研报 PDF 预览/图表与 DocQA 交互，按 `UI_STANDARDS.md` 取消摘要块左侧彩边并保持零布局抖动。
- **2026-12-11（固定报告双栏工作台 PR 3）**：独立拆分 `styles/reports.css`，重构 `ReportsWorkspace.tsx` 双栏体验（统一无放大镜搜索框、行内新建/改名、拖拽排序、二次确认删除、顶栏固定 `报告 / 固定报告`、页内缓存零刷新切换），抽离 `createReportPageController` 至 `report-operations.mjs` 以保持 `app.mjs <= 256 KiB`。

<!-- sync-note 2026-12-11-r2: 非主租户首次无深链登录且本机数据源未连接时，`app.mjs` 每会话自动落地 `#/account` 完成启动包与令牌配置；`discovery.mjs`、`IntelWorkspace.tsx` 与 `global-quick-search.mjs` 对 `local_data_bridge_offline` 提供温和引导与 `#/account` 直达入口。 -->

<!-- sync-note 2026-12-13-track-d: 能力目录新增 57 项原子 Skill（31 申万一级行业周期 + 4 国金 S09–S12 报告 + 12 F5 单指标 + 10 专题，总公开 Skill 达 143 项，179 项内建能力包），同步刷新文档中心静态索引与能力 UI 合同测试；全站 UI 视觉样式与令牌零改动。 -->

<!-- sync-note 2026-12-14-v3-track-c: 市场模块新增 `#/market?view=cockpit`「投研指挥舱」全栈视图（`PitCockpitWorkspace.tsx` + `pit-cockpit.css` + `PrimaryRail.tsx` 入口），在保留既有 4 项 `marketTabs`/`MARKET_HUB_VIEWS` 导航契约的同时透出市场土壤与进攻/均衡配置条、动态常胜框架三色衰减灯与 Kill-Switch 消融对照、PIT 因子货架与 31 申万行业周期及个人持仓止损 CRUD；样式严格遵循 0 新增 bare px/hex 令牌预算与零圆点 Badge 规范并重建 `shell-dist`。 -->

<!-- sync-note 2026-12-16-route-sync: 全站路由对齐与遗留清理：修复 `IntelWorkspace.tsx` `#/settings/connections` 断链至 `#/settings/knowledge`，补齐 `settings.mjs` 对 `security` 等 `adminOnly` 分区的权限守卫，移除 `#/settings/legacy` 中已回主导航的 `#/reports`，在 `core.mjs` 退役 `#/settings/docs` 与 `#/market?view=calendar` 并统一重定向至 `#/settings/general` / `#/intel/timeline`；移除 `CalendarHostView` 与 `app.mjs`/`market-hub.mjs` 旧财经日历死栈并将 `market-calendar.mjs` 收缩为 5 行退役占位 stub；对齐 `PrimaryRail.tsx`、`Topbar.tsx`（`QUICK_COMMANDS`）、`page-guide-catalog.ts` 与 `module-navigation.mjs`；将 `SettingsWorkbench.tsx` 加载期 `HtmlIslandHost` / `ReplaceWithIslandHost` 替换为 `<StateView variant="loading" />` 并移除 `AccountHistoryWorkspace.tsx` 空 `data-account-native-slot`；新增 `scripts/check_ui_route_integrity.mjs` 与 `tests/javascript/research_web_route_integrity.test.mjs` 防回流静态守门。 -->

<!-- sync-note 2026-12-16-quota-507: 修复 `ui/core.mjs` `createAPI` 错误解析，兼容读取网关扁平错误体 `{ error, message }`，使 HTTP 507 等网关错误直接透传人类可读中文提示与错误码。 -->

<!-- sync-note 2026-12-16-admin-ux-ops: 重设计「用户管理」列表与管理抽屉（恢复空间已用/配额、在线终端数、数据节点数概览与配额编辑，修宽邮箱输入，清晰标注并发槽位含主账号+额外成员）、「访问终端」紧凑对齐列表及「运行与用量」主账号存储提示与可再生缓存/旧日志安全清理入口（`POST /api/research/operations/storage/cleanup`）。 -->

<!-- sync-note 2026-12-17-selective-cleanup-asset-ux: 升级「运行与用量」存储清理为两段分组分类勾选 + 展开逐条勾选与图标操作栏（支持 24h/7d/30d 日志保留阈值、占比微条与白名单精确清理），为 DataHub 最近失败记录补齐时间戳与真实脱敏错误码；收敛左侧栏「资产」为单入口直达全市场看盘，首帧静态渲染 6 项资产分类页签并恢复 `#main` `scrollbar-gutter: stable` 消除进页滚动条闪现位移。 -->

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"统一普通用户与管理员的「设置 / 数据源」React 面板并新增 LocalBridgeStatusBar.tsx 顶栏组件，沿用既有设置中心路由与 Shell 令牌体系，不改变前端模块拓扑或主导航结构。","diagrams":[]} -->

<!-- sync-note 2026-12-18-macos-bridge-cmd: `AccountHistoryWorkspace.tsx` 的 `buildOneLineInstallCommand('macos', ...)` 将临时压缩包改存至 `$HOME/.rwb-bridge/bridge.zip`（`chmod 700`）并在解压后立即清理，改用 `umask 077 && printf '%s\n'` 参数化写入 `.rwb-bridge.env`；视觉样式与布局零改动。 -->

<!-- sync-note 2026-12-18-bridge-timeout-ux: `LocalBridgeStatusBar.tsx`、`SettingsWorkbench.tsx` 与 `settings-panel.css` 优化「本机连接」交互与信息架构：顶栏刷新按钮精简为 `刷新`（保留 `aria-label`），错误码统一中文映射且自更新 `504`/超时改为温和提示并自动刷新；「管理本机连接」弹窗移除「本地缓存上限」、「重新读取」与重复的「环境诊断（排障用）」并将「本地研报目录」移至「知识库与数据仓」顶部独立分组（单行等高 `[输入框][选择][保存]`），弹窗内仅保留「我的电脑」设备管理；同步移除 Wind 展开面板内重复的「本机终端与数据桥 / 接入指引」旧行并统一提示文案为「本机连接」。 -->

<!-- sync-note 2026-12-18-tushare-tavily-bocha: `SettingsWorkbench.tsx` 新增 `bocha`（博查搜索，`app/research_web/ui/icons/sources/bocha.svg` 图标，经 `/static/icons/sources/bocha.svg` 提供）凭据与元信息，将 `tavily` / `bocha` 明确标注为「联网搜索」，并在前端隐藏已停服的 `bing` 与重复占位的旧 `ifind`（保留已配置历史凭据清理入口），清零「规划中数据源」。 -->

<!-- sync-note 2026-12-19-overseas-f5-f9-unit-freshness: 海外标的（`.HK`/`.US`）在 F5 右栏（`asset-wind-rail.mjs`、`AssetWindRail.tsx`、`shell-bridge.mjs`、`AssetWorkspace.tsx`）与 F9 回退视图（`asset-f9-view.mjs`）统一展示来源原值（千分位）并附带「来源原值，金额单位待核」提示及 `data-tooltip`，不再按基础货币「亿/万」换算；F9 季度明细（`asset-f9-model.ts`、`AssetF9View.tsx`）新增同来源年/季截止日对比提示，季报最新日期早于同源年报时通过 `StatusBanner` 明确提示来源范围差异而不推定发行人未披露。 -->

### 报告工作台 R1–R2（2026-12-20）

报告工作台本轮将报告列表、编辑器、模板库、知识洞察与外部 Agent 协作收口到统一的 React 报告工作区。左侧报告导航与中间编辑画布复用现有 Research Web Shell、同源会话与前端路由，新增的外部 Agent 配置、探活、执行任务和文档预览入口继续通过现有报告运行与编辑 API 访问，任务状态和预览产物仍归属于报告 run 的既有工作目录。此次变更没有引入新的进程、存储根、部署边界或鉴权模型。

对应实现包括 `ReportNavShell`、`ReportExternalAgentsModal`、`ReportDesk`、`ReportEditor` 及 `report_workflows` 的 Agent 执行和文档预览模块。报告模块的布局、编辑、外部协作与预览交互由现有 UI 交付检查和报告工作流测试覆盖。

<!-- sync-note 2026-12-21-reports-universal-studio: 研报工作台全部有效报告期次支持直达文档工作室（含 `.docx/.pptx/.xlsx/.md` 解析及无成品期次自动回退至项目发布模板与底稿），补齐 `POST /api/research/report-runs/{run_id}/editor/open`、macOS LibreOffice 中文 PDF 字体配置及文档工作室行内编辑条与 AI 助手栏排版精修。 -->

<!-- sync-note 2026-12-21-logic-os-phase1: 新增纯 React `LogicWorkspace`（今日裁决/主线图谱/标的库 + 全局投料拆解抽屉）与 `styles/logic-os.css`；全站导航归位为市场 3 项、逻辑 3 项、策略 6 项（`#/simulation/cockpit` 与 `#/simulation/macro` 无损迁入，旧链经 `replaceState` 无感重定向）；资产页 `StockResonancePanel` 接入 `wiki_era_slot` 与 `PUT /api/research/logic/entities/{symbol}/resonance` 双向同步，`HarnessBridgeWidget` 扩展三大买方投委会预设。 -->

<!-- sync-note 2026-12-21-logic-os-phase2: 新增 `LogicRadarPanel.tsx`（四源共识迁移雷达）及 `LogicPulseView` T2 双页签与可折叠信源信用账本；`IntelWorkspace` 新增 `送入逻辑拆解`（`rwb.logic.intake_handoff.v1`）与 `LogicIntakeDrawer` 自动回填；`PitCockpitWorkspace` 新增逻辑档案绑定、BG-3 告警徽章与 Beta/Alpha 拆解；`LogicThemesView`/`LogicEntitiesView` 新增 `转报告草稿`（`rwb.reports.logic_draft_handoff.v1`）与 `ReportsWorkspace` 接入横幅及 `linked_reports` 反向关联。 -->

<!-- sync-note 2026-12-21-strategy-phase1a: 策略模块重构为「宏观与配置（`#/simulation/macro`）/ 框架与轮动（`#/simulation/cockpit`）/ 持仓与风控（`#/simulation/journal`）」三席位，新增 `Strategy{Macro,Frameworks,Journal}Workspace.tsx`、`styles/strategy-workspace.css` 与独立控制器 `strategy-hub.mjs`；`MarketWorkspace.tsx`/`market-hub.mjs` 回归纯市场三视图，旧版 4 项策略实验工具归档至 `SettingsWorkbench` 旧版存档并保留直达深链。 -->

<!-- sync-note 2026-12-21-strategy-phase2: 策略模块扩展至第四席位「ETF 组合模拟（`#/simulation/etf`）」，新增纯 React 工作区 `StrategyEtfSimWorkspace.tsx`（快捷模板、2–8 只 ETF 权重配置、双轨净值/回撤交互图、分年度/成分贡献/6 大危机窗口压力测试与本地 3 方案对比）及 `StrategyMacroWorkspace.tsx` 一键带入联动；旧版工程 JSON 纸面回测无损迁至 `#/simulation/etf-legacy` 并同步更新 `SettingsWorkbench` 归档入口、`#/workbench/etf-paper` 重定向、`PrimaryRail`/`Topbar`/`page-guide-catalog.ts` 与路由完整性门禁。 -->

<!-- sync-note 2026-12-22-strategy-phase3: 策略工作区 Phase 3 升级 `StrategyEtfSimWorkspace.tsx`（固定权重 / PIT 土壤动态择时 `regime_dynamic` 双模式、四类资产桶配置、可折叠 5×4 矩阵编辑器、动态 vs 静态对比条与五态归因/切换时间线、送入报告起草周报）、`StrategyMacroWorkspace.tsx`（高优先级预警发丝横幅与周报草稿按钮）、`StrategyJournalWorkspace.tsx`（风控预警与通知渠道预览/推送 `GlassModal` 弹窗）及 `ReportsWorkspace.tsx`（双存读取 `rwb.reports.logic_draft_handoff.v1` 区分 `strategy_workbench` 与 Logic OS 草稿），同步更新 `core.mjs`、`strategy-hub.mjs` 与 `styles/strategy-workspace.css`（0 新增 Token 违规）。 -->

报告工作台中，已由 MCP 领取的生产单须由原连接回传。格式齐备不代表人工审阅通过或已送达。

### 自动化事件组件

`AutomationEvents` 为无参数命名导出，供计划页在 Hot 提示与表单之间挂载。展开后按页读取五条事件，显示来源、对象、修订、登记时间、触发路径、循环或层数拦截及独立订阅结果。仅失败项可显式提交当前尝试次数，202 表示等待领取。状态冲突需刷新核对。列表和重试均在页面提供账号时携带 `X-RWB-Page-User`。收到 401 时提示刷新，不自动重试。

### 报告模块 Phase 1 极简双页架构、1 跳工作室与跨模块汇稿（2026-12-24）

- 移除报告页 220px 二级左树，统一收敛为与市场/情报一致的顶部双页导航（`报告`｜`资产`）：`报告` 页以单行等高三列文档流统一承载个人报告、定期系列（带轻量 `定期` 标记）与团队/本机来源切换，提供状态筛选（`全部 / 待处理 / 定期 / 已定稿`）、搜索与单一主动作 `+ 新建报告`；`资产` 页收口为 `模板与规则`（智能模板 / 团队模板 / 写作规则）与 `观点复盘` 两项子视图。
- 消除中间系列详情页，点击任意报告或定期系列 **1 跳直达文档工作室（`ReportEditor`）**；定期系列在工作室顶栏直接提供期次下拉切换（`TightSelect`）与 `⚙ 流程与治理` 侧滑抽屉（收纳当期与派发、流程规范与 6 组高级治理面板，按需展开）；移除 `ReportDesk.tsx` 重复外部 Agent 管理弹窗入口，统一对接共享外置 Harness（`fetchExternalAgents` 优先读取 `GET /api/research/harnesses?scope=reports` 并过滤 `desktop_app`，404 时平滑回退 `/api/research/report-agents`），并在列表行以 `BG-3` 纯文字语义透出 `更正待复核` / `引用失效`。
- `ReportsWorkspace.tsx` 拆解为薄状态壳并抽离 `reports/{ReportSeriesView,ReportSeriesSettingsDrawer,ReportLibraryViews,ReportHandoffInboxModal,report-workspace-helpers}`；`ReportCreateModal.tsx` 收敛为 3 起点弹窗（`起草与汇稿`｜`上传原稿`｜`新建定期`）并抽离 `reports/create/{ResearchSourcePicker,TemplateHistoryPicker}`，支持全站 9 类只读素材筛选汇稿；`ReportHandoffInboxModal` 承接跨模块 R29 两段式预览落稿（`X-Research-User-Action: ?1` + 稳定 `request_id`，永不自动定稿或外发，404 时自动本地预览并回退既有新建流程）。

### 报告模块 Phase 2 原生 Office 插件与极简 A4 阅读器（2026-12-24）

- **Microsoft Office 原生插件（`/office-addin/`，零新增 npm 依赖）**：在 `src/entry.tsx` 导出 `mountOfficeAddin` 并通过静态页 `app/research_web/ui/office-addin.html` + `office-addin-boot.mjs`（保持 `shell-dist` 产物集合与 CSP 校验不变）提供 Word / Excel / PowerPoint 统一 Office.js 侧栏（`src/office-addin/{office-host-bridge.ts,OfficeAddinApp.tsx}`，支持 Word 自动开启原生修订/批注、Excel 选区写回与 PPT 文本框替换，浏览器预览自动降级为 `?host=word|excel|powerpoint` Mock 宿主），配套 `scripts/office_addin_sideload.py` 一键安装/卸载 macOS `wef` 清单。
- **Web 端极简 A4 阅读器与内联修订（`ReportEditor.tsx` 2,244 → 284 行）**：抽离 `reports/editor/{ReportReaderCanvas,ReportClaudeSidebar}`，纸面零裸输入框与冗余按钮，支持红删绿增内联 Track Changes（`✓ 接受 / ✕ 拒绝` + 顶栏 `全部接受 | 全部拒绝`）、锚定页边批注、一键「在 Word/Excel/PPT 中打开」及「配置插件」引导弹窗；右侧 `ReportClaudeSidebar` 收敛为纯净对话流 + 定位卡 + 底部内嵌 Harness 选择器。

### 报告模块 Phase 3 三路定期刷新、R29/R34 更正中心与真渠道 `dry_run` 推送（2026-12-24）

- **R29/R34 引用管理、来源更正中心与零 LLM 规则核验**：新增 `reports/ReportCorrectionCenterModal.tsx`（支持从 `待处理` 发起全局更正扫描或从工作室发起单期分析，清晰区分 `localized` 差异/方向翻转勾选覆盖与 `whole_report_review_required` 整篇警示，定稿期次自动派生 `revision_of` 新修订期次并呈现 `correction_notice_handoff` 提示且绝不自动外发）及 `reports/editor/ReportCitationRulesPanel.tsx`（嵌入工作室 `审阅` 抽屉顶部，提供 1 键零 LLM 规则核验、问题定位/交给 AI 修正与来源引用绑定管理；`AI 助手` 保持纯粹）。
- **三路定期刷新与 `dry_run` 真渠道交付闭环**：在 `ReportSeriesView.tsx` 治理抽屉「当期与派发」新增紧凑三路刷新卡（Mac 原生 DataHub/PIT 快照 SHA-256、Excel 智能更新引导、Wind Excel 诚实平台状态与单行触发/更正窗口摘要）；在 `ReportDeliveryPlanPanel.tsx` 接入工作台已配置飞书/企微/钉钉/Webhook/邮件渠道、升级为 `预览推送（dry_run）→ 确认真实推送 → 仅重试失败目标` 两段式流程，并新增已定稿「同步观点至 Logic OS」入口。全部样式严守 `UI_STANDARDS.md` Design Tokens（0 新增 `#hex`、`0` 新增 `barePx > 3`、`0` 内联 `style={{}}`）。

### 专题内嵌页子路径前缀适配

专题看板（`TopicsWorkspace.tsx`）、主线图谱（`LogicThemesView.tsx`）及旧版框架桥接（`simulation-bridge.mjs`、`embedded.mjs`）在拼接 `/frameworks-embed/` iframe 地址时统一读取并校验 `globalThis.__RWB_BASE_PATH__`，确保通过反向代理子路径（如 `/rwb`）访问正式版时不丢失前缀。

> **2026-12-25 V3-M1 去内置化**：删除 `qa-mount.mjs`、`qa-navigation.mjs` 与 `FinGPTModelPicker.tsx` 中的 `过渡内置` 分区，`#/qa` 重定向至 `#/fingpt?view=ask`；零外置 Harness 时展示指向 `#/settings/agents` 的极简引导，保留 `AlphaDeskNewsCenter.tsx` 并保持 `app.mjs <= 256 KiB`。

> **2026-12-25 V3-M2 深度研究开关与 T3 Code 行内原子标签输入器**：取消三档模式下拉与旧「研究设置」弹窗，左下角收口为 `+`（仅留 `添加材料` / `多底座协同` 两项）+ 单键切换「深度研究」胶囊；新增零依赖 `FinGPTRichComposer.tsx` 与 `FileTypeIcon.tsx`，实现 `@`/`$`/`/` 三元向上补全（带滚动边缘淡出）、A 股红标的 / 紫方块技能 / 专属彩色文件图标 / 暖琥珀 `/asof`（含非法/未来日期实时拦截）与 `/plan` 行内原子标签、中文 IME 安全与用户气泡完整还原，并升级主对话两级折叠 `todo_tree`、右侧 `< todo.md` 树状笔记分组及高辨识度 `32×32` 圆形发送/停止主按钮（`app.mjs` 未修改，保持 `259,501 B <= 256 KiB`）。

> **2026-12-26 P3 AI 自主数据源接入工作区（R1/R2/R19）**：新增 `app/research_web/ui_frontend/src/datahub-center/OnboardingWorkspacePanel.tsx`（100% 遵循 `UI_STANDARDS.md` 零裸 `px > 3`、零 `#hex`、零圆点），以独立可展开工作区挂载于 `DataHubCenterWorkspace.tsx`（完整保留既有八大模块页签），提供待决队列审批卡、文档出处与金标等价比对表、L1–L4 准入门徽章、漂移告警列表、断点恢复及长期默认源显式审批表单，离线测试见 `tests/javascript/research_web_p3_ai_onboarding.test.mjs`。

> **2026-12-25 V3-M3 极简两段会话概览、平滑回底与滚动边缘淡出**：`ContextPanel.tsx` 将右上角「会话概览」瘦身为 2 段极简布局（第 1 段仅留 `研究时点` + 按可用渠道显隐的 `完成通知` + 非空动态 `固定技能`，第 2 段 `轮次与协作` + 紧凑总耗时/缩写 Token 如 `7m 59s · 3.4M tok`；删除静态 MCP、来源口径、重复模型/模式与中途恢复黄条）；`归档会话` 与 `所属专题` 回归左侧 `FinGPTHistorySidebar.tsx` 管理菜单；`FinGPTTerminal.tsx` 与 `FinGPTResearchPanel.tsx` 升级为平滑 `⌄ 滚动到底部` 悬浮胶囊（上划即交权、兼容减动效）并为 `.fg-feed`、`.fg-history-list` 与研究空间滚动区加入溢出感知 `data-fade-top/bottom` CSS `mask-image` 渐变淡出；`FinGPTModelPicker.tsx` 完整支持 `DeepSeek Harness` 思考档位选择与纯净展示名（`app.mjs` 未修改，保持 `259,501 B <= 256 KiB`）。

> **2026-12-25 V3-M4 多视图强活图、多文件 Tab 文件树与专业电子表格预览器**：`FinGPTInteractiveChart.tsx` 升级支持 `.chart.json` v2 多视图右上角切换、图例绩效 badge、水平参考虚线、关键点标签、2,500 点日频曲线无圆点膨胀流畅渲染与脚注；`workspace-utils.tsx`、`fingpt-ticker-links.ts` 与 `FinGPTTerminal.tsx` 实现正文带 `FileTypeIcon` 工作区直链一键定位打开右侧文件 Tab，以及 Markdown 表格自动数值右对齐（`is-num`）与右下角一键复制；`FinGPTResearchPanel.tsx` 升级为多文件 Tab 栏（`[文件]` + 多个可关闭文件页签 + 面包屑/下载/全屏）与 T3 Code 风格可折叠工作区文件树（刷新/实时搜索/全展开折叠）；新增零依赖 `FinGPTSpreadsheetViewer.tsx` 渲染 `.xlsx`（`A/B/C` 列标、行号、合并单元格、原样配色与底部多 Sheet 栏）及 `.csv`（固定表头、行号、统计栏与 `</>` 表格/源码切换），`app.mjs` 保持 `259,501 B <= 256 KiB`。回归位于 `tests/javascript/research_web_fingpt_v3_m4.test.mjs`。

> **2026-12-26 FinGPT 投研工作站体验深化**：新增 `FinGPTCitationCard.tsx` 正文 `[S1]` 悬浮溯源卡（支持弹层内直查 DataHub 原始快照、打开外链与定位来源栏）、跨会话历史研究记忆自动唤醒条（输入 `@标的` 自动匹配历史会话/研报/知识库并一键挂载为上下文）、`/compare` 多标的标准化横向对比工作流（含双标的自动轻建议芯片），以及窄屏 / iPad / 手机 Tailscale 远程访问响应式与触控适配（0 新增裸 `px`/色值）。回归位于 `tests/javascript/research_web_fingpt_v3_m2.test.mjs`。

> **2026-12-26 左侧主导航栏、顶栏、通知抽屉、默认首页与数据源首屏极简收口**：移除 `PrimaryRail.tsx` 底部重复 ⚙️「管理中心」与 📌「固定常用项」（回归 10 图标）；移除 `Topbar.tsx` 冗余 `AvatarPrefsPopover` 并下线重复的「今日总览」前台入口；将全局提醒更名为「通知」，按 `UI_STANDARDS.md` 重构为 `25.5rem` 极简全高抽屉（分类筛选、日期分组、整行直达、悬停快捷图标、相对时间），并通过 `live-inbox-feed.ts` 接入 5 路真实只读后端接口；同步 `SettingsWorkbench.tsx`「设置 / 通用 -> 默认首页」10 模块并在 `entry.tsx` 壳层启动空 hash 时落地（`app.mjs` 保持零改动）；收口 `DataHubCenterWorkspace.tsx` 与 `DataHubTriageBanner.tsx` 首屏（去除冗余大标题与顶部多行权限横幅、「数据源」置第 1 顺位且 8 个短标签一行展示、分诊条默认折叠为单行摘要、修正已停用来源不再误报为阻断）。回归于 `tests/javascript/research_web_p2_ia_nav.test.mjs` 与 `tests/javascript/research_web_p2_datahub_center.test.mjs`。

> **2026-12-27 前端 CSS 语法与未定义 Token 修复**：移除 `phase3-skills-reports.css` 中误插入 `:root[data-theme='light'][data-glass='solid'] .rwb-connector-empty` 选择器的重复 `@media (pointer: coarse)` 块，消除 Vite/`esbuild` 构建时的 `Unexpected "@media"` 压缩告警并恢复 `.rwb-connector-empty` 实色/浅色透明覆盖规则；同步将 `fingpt-terminal.css` `.fg-memory-recall` 中未定义的 `var(--shadow-xs)` 修正为标准 `var(--shadow-sm)`。

> **2026-12-27 FinGPT Plan 提纲确认卡重构与冗余报告头清除**：`FinGPTTerminal.tsx` 整块移除旧版 `.fg-report > header`（复读提问 + `最终报告 / 全屏 / Markdown / 导出`），仅在回答中途中断时保留一行轻量草稿提示，「全屏阅读」收归回答底栏 `···` 菜单；`FinGPTPlanOutlineCard.tsx` 升级为分段语义解析 `parsePlanOutline`（仅抽取 `研究提纲` 章节，自动过滤 `轻量核查`、`数据来源/取数方案`、工具名、`关键口径`、`1.1` 子条目并分离 `待您确认的问题`），视觉按 `UI_STANDARDS.md` 改为无框发丝线分层、定制圆角勾选框、自然换行点击原地编辑、悬停显 `×`、柔槽补充回复框、SW-1 `深度研究` 开关、高反差实心「开始研究」按钮及提交后一行回执，并以结构化 `confirmedOutline` 提交保持紧凑用户气泡；`CollaborationTimelineTrack` 与 `FinGPTResearchPanel.tsx` 接入 T3 Code 风格子智能体进度轨、活动面板子智能体清单及点击直达独立执行记录下钻视图（含可点击产物直链与分支结论）；`workspace-utils.tsx` 为有序列表透传 `<ol start={N}>` 修复分段穿插后的编号重置。回归见 `tests/javascript/research_web_fingpt_v3_m4.test.mjs`。

> **2026-12-28 FinGPT 全链路无雾视觉精修、动态分栏、纯个人笔记页签与 1:1 学术角标溯源**：
> 1. **Hooks 顺序修复（`ReportReaderCanvas.tsx`）**：将 `previewFallbackReason` 的 `useMemo` 前移至 `if (!file)` 早返回之前，消除报告文档加载过渡期的 React `#310` 错误；
> 2. **零灰雾视觉与弹窗收口（`fingpt-terminal.css`、`FileTypeIcon.tsx`、`FinGPTHistorySidebar.tsx`、`FinGPTCrossReviewModal.tsx`、`FinGPTExportModal.tsx`、`FinGPTResearchPanel.tsx`、`FinGPTTerminal.tsx`）**：提升 `.fg-trail-v2 .fg-tl-header` 选择器权重清除「工作了 XX ⌄」悬停/点击灰雾并移除冗余「完整轨迹 ↗」入口，统一侧栏、文件列表（输入资料以轻态图标按钮替代常驻勾选框）、来源、活动、笔记、导出/交叉复核弹窗与全屏阅读弹窗（顶栏收敛复制/导出/转为报告并配目录导航）为无框无雾视觉，同时移除表格预览弹窗顶栏与底部工作表标签重复的 `<Select aria-label="选择工作表">`；
> 3. **动态右栏宽度与边缘铺满（`workbench.tsx`、`shell.css`）**：`ResearchSplitter` 改由 `measureSpaceWidthLimit` 按容器、导航与历史侧栏实时宽度动态计算右栏上限并监听 `.fg-history` 尺寸变化，解除 960px 硬上限；`.message-body` / `.rwb-md-body` 补充 `grid-template-columns: minmax(0, 1fr)` 与子项 `min-width: 0` 防止宽内容撑破布局；
> 4. **方案 A 纯个人笔记页签（`FinGPTResearchPanel.tsx`）**：移除「笔记」页签中与「文件/活动」重复的 `todo.md` 进度块与 AI 专题过程笔记分组，聚焦个人笔记编辑、上下文注入开关与导出；
> 5. **活动树层级与来源列表精简（`FinGPTResearchPanel.tsx`、`fingpt-terminal.css`）**：优化活动/协作树层级缩进与来源筛选计数展示；
> 6. **1:1 学术角标溯源与瞬时定位闪亮（`FinGPTTerminal.tsx`、`FinGPTCitationCard.tsx`）**：将 `[S1, S2]` 组合引用拆分为 1:1 独立上标角标并与来源列表对齐，悬浮溯源卡升级为 `[N]` 标号、可读化来源摘要及格式化 DataHub 快照表格，点击角标平滑滚动至右栏来源并触发 1.6s 瞬时高亮闪亮。回归同步覆盖 `research_web_fingpt_{m2,v2_m2,v2_m3,v3_m2}.test.mjs`。

> **2026-12-28 FinGPT 单章子智能体定向重跑与终稿刷新（`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`、`fingpt-m2-types.ts`、`FinGPTResearchPanel.tsx`、`FinGPTTerminal.tsx`、`fingpt-terminal.css`）**：
> - 客户端新增 `rerunBranch(sessionId, branchId, opts)`（携带 `X-Research-User-Action: ?1`）与 SSE 归约支持（`collab_branch_started`、`collab_branch_progress`、`collab_branch_completed`、`collab_branch_failed` 及 `collab_synthesis` `reset_answer`）；
> - 右侧「活动」面板子智能体行悬停动作与子智能体详情页顶栏新增极简无框「重跑本章」按钮（会话运行中自动禁用，支持轻量化行内修订说明输入与「同步刷新终稿」勾选项），点击后平滑进入实时进度流。回归见 `tests/javascript/research_web_fingpt_chapter_rerun.test.mjs`。

> **2026-12-28 FinGPT 划词行内引用 Token 与原位批注浮框（`FinGPTRichComposer.tsx`、`FinGPTTerminal.tsx`、`fingpt-terminal.mjs`、`fingpt-m2-types.ts`、`icons.tsx`、`fingpt-terminal.css`）**：
> - 将报告正文划词浮条收口为极简 2 项（`引用`、`摘录到笔记`），移除预设 Prompt 模板横条与输入框上方独立引用芯片栏；
> - 点击 `引用` 在选区处弹出无内框批注浮框（`添加批注（可选）...` + `取消` / `保存 ↵` / `发送 ⌘↵`），保存后作为原生行内 `quote` Token（`❞ 批注/原文 ✎`）直接插入 `FinGPTRichComposer` 文本流，支持多条引用与输入文字同行混排、`Backspace`/`Delete` 原子删除、点击亮起聚焦框并在正上方浮框二次修改，以及仅含引用 Token 时直接发送；发送时同步转发 `focus_selection` 与 `focus_selections` 及 `inline_tokens`，严守 `UI_STANDARDS.md` 零新增裸 `px`/色值。回归见 `tests/javascript/research_web_fingpt_v2_m2.test.mjs`。

> **2026-12-29 Markdown 表格复制按钮去重提示、左侧栏极简收口、行内文件/记忆 Token、历史研究卡去雾与 T3 风格双栏代码阅读器（`workspace-utils.tsx`、`FinGPTHistorySidebar.tsx`、`FinGPTRichComposer.tsx`、`FinGPTTerminal.tsx`、`FinGPTCodeViewer.tsx`、`FinGPTResearchPanel.tsx`、`fingpt-terminal.css`）**：移除 `.rwb-md-table-copy` 按钮上与可见文案重复的 `data-tooltip`；精简左侧历史栏，移除顶部 `≡` 筛选触发器、手动专题文件夹浮窗与「所属专题」下拉，并将底部「快速查询」与「已归档」统一为右对齐数量+箭头的折叠行；将非图片上传文件与挂载的历史研究记忆整合为 `FinGPTRichComposer` 原生行内 Token（`📎 文件名` / `↺ 历史记忆 · …`），并清除 `.fg-memory-recall` 卡片内灰雾底；新增零依赖 `FinGPTCodeViewer.tsx` 为代码预览提供纯白底、等宽行号与设计令牌语法高亮，在右侧研究空间宽屏下并排常驻可折叠工作区文件树（窄屏自动回退 `< 文件` 返回模式），并保持中间输入框底栏在窄列下单行不折行。回归见 `tests/javascript/research_web_fingpt_{m2,v3_m2,v3_m3,v3_m4}.test.mjs`。

> **2026-12-30 FinGPT `/compare` Studio V2 分层瑞士极简对比看板（`FinGPTCompareCard.tsx`、`FinGPTCompareBar.tsx`、`FinGPTInteractiveChart.tsx`、`FinGPTMessageRow.tsx`、`FinGPTTerminal.tsx`、`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`、`fingpt-m2-types.ts`、`compare-card.css`）**：
> - **四层极简视图切换（`走势对比 | 核心矩阵 | 分年度 | 相关性`）**：`分年度`（覆盖 ≥2 个自然年自动显示）呈现实证年度收益表并标出当年领涨标的；`相关性`（≥3 只标的自动显示）呈现对称 `N×N` 皮尔逊相关系数矩阵与行列悬停高亮；
> - **走势基准叠加与相对强弱切基准**：`走势对比` 内联「叠加基准（无 / 沪深300 / 标普500 / 恒生科技）」经免模型 `previewCompare` 实时拉取并在 `FinGPTInteractiveChart` 中以克制中性虚线绘制；`相对强弱` 模式下点击任意标的即可实时切换 `base_symbol`；
> - **跨资产自适应分组矩阵与看板内免模型增删标的**：`核心矩阵` 按 `compare_profile`（`stock`/`etf`/`commodity`/`mixed`）分组展示「行情与流动性/波动」「风险与夏普」「估值与预期」「盈利与现金流质量」「基金概况」，混合对比下展示标的币种/单位标识并支持折叠类目专属行，缺失值严格输出 `--`；看板顶栏复用共享无框 `FinGPTInlineTickerSearch` 支持 `+ 标的` 实时追加与悬停 `×` 移除（最少保留 2 只），UTF-8 BOM CSV 导出同步涵盖核心矩阵、分年度收益、相关性矩阵与基准净值序列，Light/Dark 双主题 0 新增裸 `px`/色值。回归见 `tests/javascript/research_web_fingpt_v3_m4.test.mjs`。

> **2026-12-30 FinGPT `/compare` Studio V2.1 视觉打磨与量化体验升级（`FinGPTInteractiveChart.tsx`、`FinGPTCompareCard.tsx`、`fingpt-m2-types.ts`、`compare-card.css`）**：
> - **整洁 Y 轴刻度与对数坐标**：将原始非整数刻度替换为 `1/2/2.5/5 × 10^n` 规整刻度并对正值域视图（`nav`/`relative_strength`）硬钳位 `>= 0`；新增无框内联 `线性 | 对数` 切换（`Math.log10` 对数刻度）；将折线图参考线绘制移至数据曲线之前并移除嵌入式参考线不透明底框，彻底消除「基期 100」遮挡相对强弱曲线的视觉断点；
> - **顶栏减负、残年标注、基准 Alpha/Beta/IR 与 2× PNG 导出**：看板顶栏移除 7 个并排区间按钮，统一收口为 `YY-MM-DD ~ YY-MM-DD (N日) ▾` 轻触发器（展开含 7 预设与中文区间日历浮层）；`分年度` 表格及 CSV 呈现后端残年标注（如 `· 4日`、`· 今年以来`）；`核心矩阵` 与 CSV 同步展示基准 `超额收益`/`Beta`/`信息比率 (IR)`；`走势对比` 新增零依赖 2× HiDPI `PNG` 导出（跟随当前 Light/Dark `--canvas` 主题底色）。回归见 `tests/javascript/research_web_fingpt_v3_m4.test.mjs`。

> **2026-12-30 底部全局搜索、资产页与选标组件补齐中证全收益（`.CSI`）与申万一级行业（`.SI`）指数（`asset-datahub.mjs`、`AssetSearchBox.tsx`、`asset-candidates.ts`）**：将 9 只核心中证官方指数（含 `H00922.CSI` 中证红利全收益等）与 31 只申万一级行业指数（`801010.SI`–`801980.SI`）加入前端 `MULTI_ASSET_CATALOG`，扩展直达代码合成、`normalizeAssetSymbol`、`detectAssetType`、`isSupportedAssetSymbol` 与候选精排，并在资产页加载 `.CSI`/`.SI` 时跳过 `core-v1` 快照请求、直接由 `get_index_kline` 驱动 K 线图与点位头。回归见 `tests/javascript/research_web_global_dock.test.mjs`。

> **2026-12-30 RSI Wave 7 M6 模拟运行驾驶舱与 M7 持续复盘改进卡 V3 极简机构级视觉升级（`RsiSimulationCockpit.tsx`、`RsiImprovementCard.tsx`、`rsi-m6m7-editorial.css`）**：全面对齐 V3 无胶囊、无冗余分割线与高反差编辑排版标准——① M6 收口为单行审批/状态摘要带、3px `--accent` 观察进度条、4 列 `--text-3xl` 等宽 KPI（观察进度天数 / 剩余天数 / 缺失对账天数 / 最新目标仓位）、无框 `ShellIcon` 必经事件清单及仅在缺口出现时呈现的简洁对账告警与恢复入口；② M7 收口为极简偏差归因摘要、发丝线结构化归因列表（偏差幅度 / 根因分类 / 对照基线 / 受影响历史记录 / 改进成本与失败记录）及诚实 `--` 空态；全套样式 0 新增裸 `px`/色值、0 装饰圆点、0 内联 `<svg>`，回归见 `tests/javascript/research_web_rsi_wave7_m6m7_ui.test.mjs`。

> **2026-12-31 Swarm Wave 1 前端瘦身、DataHub 中心打磨、Token 降债与设置页模块化拆解**：(1) `datahub-center/`（`DataHubCenterWorkspace.tsx`、`model.ts`、`WarehouseModule.tsx`、`QualityModule.tsx`、`SyncJobsModule.tsx`、`datahub-center.css`）强化覆盖概览、筛选交互与统一 V3 排版；(2) `vite.config.mjs`、`entry.tsx`、`workbench.tsx` 实施按需分包以压缩首屏壳层体积；(3) 跨 13 份 `app/research_web/ui/*.css`（含 `report-workspace.css`、`asset-workspace.css`、`scenarios.css`、`styles.css` 等）系统清理裸 `px`/色值 Token 债务；(4) `SettingsWorkbench.tsx` 拆分为 `src/settings/`（`types.ts`、`shared.tsx` 及 6 个分标签子模块），保持外部导出、路由与交互行为 100% 兼容。回归见 `tests/javascript/research_web_p2_datahub_center.test.mjs`、`tests/javascript/research_web_settings_m4.test.mjs`、`tests/javascript/research_web_settings_subtabs_polish.test.mjs` 与 `tests/research_web/test_static_delivery.py`。

> **2026-12-31 Swarm Wave 2 壳层按工作区懒加载、四大巨石组件拆分、面板窗口化与零 bareColor 债务**：(1) `shell_assets.py`、`vite.config.mjs` 与 `entry.tsx` 启用 `React.lazy` 工作区代码分割，将首屏 `shell.js` 压缩至 ~231 KiB，11 个按需 chunk 落入 `shell-dist/chunks/*.js` 并纳入 `build.json` 哈希校验与静态白名单；(2) 解析 4 项未定义 CSS 变量并将全站 `bareColor` Token 债务清零（`0/0`）；(3) 将 `SkillsWorkspace.tsx`、`FinGPTResearchPanel.tsx`、`AssetWorkspace.tsx` 与 `types.ts` 拆入 `src/skills/`、`src/fingpt/panel/`、`src/assets/`、`src/types/` 模块化子目录，保持既有导出与路由不变；(4) 为 FinGPT 活动流补充面板窗口化，并为 `WarehouseModule` 接入只读 10 行表预览抽屉（对接 `GET /api/research/data/local-store/datasets/{dataset_id}/preview`）。回归见 `tests/research_web/test_shell_assets.py`、`tests/research_web/test_static_delivery.py` 与全量 JS 套件。

> **2026-12-31 Swarm Wave 3 细粒度分包、悬浮预取、清零 LegacyMarkup、barePx 压降与五大前端巨石拆分**：(1) 细化 `vite.config.mjs` 工作区 chunk（`shell.js` ~204 KiB，21+ chunk，最大 chunk ≤ 400 KiB），增加导航悬浮预取与 `chunks/*.js` 不可变缓存；(2) 清零 `LegacyMarkup`（`tsxLegacyHostTotal=0`）并将全站 `barePx` 压降至 `477/477`（`bareColor=0/0`）；(3) 将 `FinGPTTerminal`、`IntelLegacyWorkspace`、`ResearchIntelWorkspace`、`reports/api`、`MarketOverviewView` 分别拆入模块化子目录，同步优化 Warehouse 预览抽屉与快速搜索体验。

> **2026-12-31 Swarm Wave 4 CSS 清债、零循环分包、UX 增强与五大 TSX 巨石拆解**：(1) 全站 CSS `barePx` 由 `477` 压降至 `30/30`（`bareColor=0/0`），消除 Vite `Circular chunk` 告警并将 `ws-settings` 细分为 4 个子包（`shell.js` ~208 KiB）；(2) 新增 `WorkspaceErrorBoundary`、`Cmd/Ctrl+K` 快捷命令、`VirtualList`、`useLocalDraft` 及打印/响应式打磨；(3) 将 `AssetF9View`、`EventLabSection`、`IntelNewsWorkspace`、`OperationsWorkspace`、`PluginsSettingsTab` 分别拆入模块化子目录，保持既有路由与交互契约不变。

> **2026-12-31 Swarm Wave 5 全站 CSS 零欠账、零 TSX innerHTML、6 大 TSX 拆解与协作 UX 组件**：(1) 23/23 样式表达成 `barePx=0/0`、`bareColor=0/0`，`tsxInnerHtmlTotal=0`、`tsxLegacyHostTotal=0`，`shell.js` ~172 KiB + 35 个按需 chunk（最大 `ws-assets` 190 KiB，0 循环分包警告）；(2) 拆分 6 个超长 TSX 组件至 `<1,100L` 并接入 `VirtualList`/`useLocalDraft`/`GlassModal` 焦点陷阱与 DataHub FinOps 状态条；(3) 新增 `CommandPaletteModal`、`OnboardingGuideCard`、`UndoToastHost`、`CollaborationPanels` 与 `wave5-collab-ux.css`（0/0 令牌合规）及 `scripts/ui_perf_and_compat_smoke.mjs`。

> **2026-12-31 Swarm Wave 6 全量 UX 接线、9 大 TSX + CSS 拆解与零循环分包**：(1) 全量接线 `CommandPaletteModal`/`OnboardingGuideCard`/`UndoToastHost`/`CollaborationPanels`、`WorkspaceErrorBoundary`、`routePrefetch.ts` hover/focus 预取及 390px 移动端/打印样式打磨；(2) 将 9 个超长 TSX（行情总览/板块/单标的图表/ETF 策略/RSI 回测与复现/研报库/资讯中心/FinGPT 计划）与 `phase3-intel.css`（450L + 10 个 `intel_parts/*.css`）拆解至 `<1,000L`（0 反向导入、0 循环分包警告、`ws-assets` 127 KiB），新增 `VirtualMarketTable`、visibility+rAF 节流与单标的 BFF 客户端；(3) 保持 23/23 样式表 `barePx=0/0`、`bareColor=0/0`、`tsxInnerHtmlTotal=0`、`tsxLegacyHostTotal=0`。

> **2027-01-01 总览（`#/overview`）2D/3D 实时架构与数据流指挥台**：(1) 全局将「今日总览 / 今日」统一更名为「总览」（保留 `#/today` 别名与受控单测兼容），在 `TodayWorkspace.tsx` 实机运行态直接渲染统一的 `ArchitectureFlowWorkspace.tsx` + `Architecture3DCanvas.tsx` + `architecture-topology-model.ts` 与 `styles/architecture-flow.css`（保持全站 `barePx=0/0`、`bareColor=0/0`、零雾化/零阴影）；(2) 呈现 L5→L1 五层 19 个真实模块及全部模块 3–4 层内部钻取、1:1 架构蓝图加载骨架、左栏去重 `态势`（阻塞优先、核心/可选源告警降噪）、2D/3D 全对等交互（宽屏满幅 3D 校园、底部 `-15m … 实时` 多跳回放、悬停因果聚焦、大/小模块双入口自适应详情抽屉与只读源码/日志预览、菱形门控悬停说明与真实阻塞清单、全中文演进历史与改动文件展开、右键插图钉、`/` 全局秒搜及 FinGPT `queuePrompt` 预填）。回归见 `tests/javascript/research_web_architecture_flow.test.mjs`。
