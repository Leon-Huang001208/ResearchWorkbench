export interface PageGuideModule {
  name: string;
  summary: string;
}

export interface PageGuideShortcut {
  keys: string[];
  label: string;
}

export interface PageGuideEntry {
  id: string;
  module: string;
  title: string;
  tagline: string;
  modules: PageGuideModule[];
  steps: string[];
  shortcuts?: PageGuideShortcut[];
}

const COMMON_SHORTCUTS: PageGuideShortcut[] = [
  { keys: ['/'], label: '全局快捷搜索（页面 / 标的 / 会话）' },
  { keys: ['?'], label: '打开或关闭当前页面说明' },
  { keys: ['Esc'], label: '关闭当前弹窗或浮层' },
];

export const PAGE_GUIDE_CATALOG: Record<string, PageGuideEntry> = {
  'overview': {
    id: 'overview',
    module: '总览',
    title: '总览',
    tagline: '实时代码驱动的 2D/3D 全景架构与运行态势指挥台：一屏掌控全链路阻塞、运行脉冲、慢链路延迟、下游波及与演进历史。',
    modules: [
      { name: '左侧态势栏', summary: '按阻塞、运行、问题及更多维度聚合全站实时运行态，支持单行定位链路、查看下游波及、静音非核心异常与全量复测。' },
      { name: '2D / 3D 全景架构画布', summary: '自动扫描真实后端路由、源码依赖与实时请求脉冲，支持 2D 精密拓扑、3D 分层剖面透视、底部时间轴多跳回放与模块下钻源码预览。' },
      { name: '架构演进与快捷检索', summary: '右上角「历史」以中文呈现最近架构变动并在画布高亮受影响模块；按 / 或 ⌘K 可秒搜任意模块、阻塞项、路由或源码。' },
    ],
    steps: [
      '先扫左侧态势栏的阻塞与问题项，悬停可点击「波及」查看下游影响范围或一键复制给 AI 排查。',
      '点击任意架构模块可下钻查看内部层级与源码日志，右键节点或连线可插下整改图钉；按 2/3 切换 2D/3D，按 [ 折叠态势栏。',
    ],
    shortcuts: [
      { keys: ['/'], label: '搜索模块、阻塞、路由或源码' },
      { keys: ['2', '3'], label: '切换 2D / 3D 全景架构视图' },
      { keys: ['['], label: '展开或收起左侧态势栏' },
      { keys: ['Esc'], label: '逐级关闭浮层、高亮或退出下钻' },
    ],
  },
  'institute': {
    id: 'institute',
    module: '研究所',
    title: '投研研究所',
    tagline: '基于 Paperclip 协同编排与严格只读 PIT 研究湖的 15 席多 Agent 投研研究所工作区。',
    modules: [
      { name: '总览与组织架构', summary: '统一查看研究所运行 KPI、三级汇报架构、待拍板审批与研究项目进度。' },
      { name: '团队对话与任务工单', summary: '直接与投委会、总量、六大产业、金工与红队研究员对话并派发可追溯任务工单。' },
      { name: '研究员与技能池', summary: '管理研究员提示词、模型绑定、预算上限以及可复用的 PIT 投研技能版本。' },
    ],
    steps: [
      '从左侧子导航切换总览、团队对话、任务工单、研究项目、组织架构、研究员与技能池。',
      '所有只读 MCP 工具与实证引擎严格禁止实盘下单（live_execution_enabled = 0）。',
    ],
  },
  'fingpt-terminal': {
    id: 'fingpt-terminal',
    module: 'FinGPT',
    title: '新建研究',
    tagline: '通过 DataHub 查找证据，查看检索过程和引用原件。',
    modules: [
      { name: '快速问答', summary: '以两轮检索为上限，优先给出结论和来源。' },
      { name: '研究模式', summary: '拆分问题，汇总研究笔记和写作计划，形成报告。' },
      { name: 'Agent 模式', summary: '跟踪各子任务、证据和缺口，复核后撰写完整报告。' },
    ],
    steps: [
      '输入问题，用技能选择原有分析方法，或在工具中指定要查询的数据。',
      '点击正文引用可定位右栏证据。工作笔记按研究任务分组。',
      '在新建研究的设置里可以选用 DSH。已创建的会话继续使用原有引擎。',
    ],
  },
  'fingpt-projects': {
    id: 'fingpt-projects',
    module: 'FinGPT',
    title: '研究项目',
    tagline: '按项目整理会话、资料和产物，或继续处理已保存的研报问题。',
    modules: [
      { name: '研究草稿', summary: '查看当前账号可访问的草稿，核对研报版本、研究时点和下一步。' },
      { name: '项目切换与新建', summary: '选择已有项目查看会话和资料，也可以为新的研究主题建立项目。' },
    ],
    steps: [
      '从今日页选择研报并保存研究问题后，回到研究项目，点击对应草稿的「续接」。',
      '在项目中引用资料时，先选择接收文件的会话。',
    ],
  },
  'market-dashboard': {
    id: 'market-dashboard',
    module: '市场',
    title: '市场全景',
    tagline: '一屏汇总全球主要指数、A 股市场广度、成交规模与风格风向，快速判断当日风险偏好。',
    modules: [
      { name: '全球与 A 股核心指数', summary: '展示沪深、科创、北证及海外核心股指的实时点位、涨跌幅与日内趋势。' },
      { name: '市场广度与涨跌分布', summary: '统计全市场上涨/下跌家数、涨跌停数量与分档区间，识别赚钱效应。' },
      { name: '风格与规模风向标', summary: '对比大中小盘、成长/价值及关键宽基相对强弱，定位主线风格。' },
      { name: '成交额与资金概览', summary: '跟踪两市成交额变化与主力/北向等关键资金流向信号。' },
    ],
    steps: [
      '先扫顶部指数与广度卡片，快速把握当日大盘强弱与量能变化。',
      '点击任意指数卡片或指标项，可直接下钻至对应板块、排名或标的研究终端。',
      '盘中可通过右上角刷新按钮静默更新最新快照，不打断当前浏览位置。',
    ],
  },
  'market-ranking': {
    id: 'market-ranking',
    module: '市场',
    title: '综合排名',
    tagline: '多维异动榜单与九宫格实时排布，第一时间捕捉领涨领跌、5 分钟异动与放量标的。',
    modules: [
      { name: '多维异动九宫格', summary: '同屏展示涨幅榜、跌幅榜、5 分钟速涨/速跌、成交额、换手率、量比与振幅榜单。' },
      { name: '市场与板块范围筛选', summary: '按全部 A 股、主板、创业板、科创板、北交所等口径即时切换榜单范围。' },
      { name: '个股热力与快速下钻', summary: '点击任意标的直接跳转单标的看盘终端（F5），查看分时、K 线与五档盘口。' },
    ],
    steps: [
      '在顶部工具栏选择关注的市场范围，锁定目标股票池。',
      '对比「5 分钟异动」与「成交额/换手率」榜单，筛选资金集中攻击的活跃标的。',
      '点击榜单行即可进入该股 F5 终端做进一步技术面与基本面验证。',
    ],
  },
  'market-sectors': {
    id: 'market-sectors',
    module: '市场',
    title: '板块与情绪',
    tagline: '聚焦行业/概念轮动、涨停连板梯队与短线情绪温度，梳理当日资金进攻脉络。',
    modules: [
      { name: '行业与概念资金轮动', summary: '按涨跌幅、主力净流入与领涨股排序展示强势行业和题材板块。' },
      { name: '涨停池与连板梯队', summary: '按连板高度分组展示涨停个股、封单强度与炸板/首板结构。' },
      { name: '情绪与热度指标', summary: '汇总晋级率、炸板率与最高板高度，量化短线接力情绪周期。' },
    ],
    steps: [
      '先看连板梯队与情绪指标判断当日短线风险偏好（主升、分歧或退潮）。',
      '在行业/概念榜点击强势板块，联动查看核心成分股与领涨龙头。',
      '结合顶部切换筛选口径，把共振主线加入自选持续跟踪。',
    ],
  },
  'market-macro': {
    id: 'market-macro',
    module: '市场',
    title: '宏观与择时',
    tagline: '从宏观周期、流动性与跨资产信号出发，构建自上而下的大类资产配置与择时视角。',
    modules: [
      { name: '宏观周期与择时框架', summary: '整合利率、通胀、信用与景气度等宏观因子，刻画当前所处经济周期象限。' },
      { name: '美元流动性与跨资产监测', summary: '跟踪美债收益率、汇率、大宗商品与全球流动性指标联动。' },
      { name: '指标历史曲线与分位', summary: '提供关键宏观序列的历史走势和当前分位，辅助判断赔率与拐点。' },
    ],
    steps: [
      '先查看顶部周期定位与综合择时结论，建立中长期仓位基准。',
      '点击具体宏观维度展开历史曲线，对比当前指标在近几年区间中的分位。',
      '将宏观判断与「财经日历」中的关键数据发布日交叉验证。',
    ],
  },
  'market-cockpit': {
    id: 'market-cockpit',
    module: '市场',
    title: '投研指挥舱',
    tagline: '基于严格 PIT 研究湖整合市场土壤、动态常胜框架调度、因子货架、31 申万行业周期与个人交易止损账本。',
    modules: [
      { name: '市场土壤与配置条', summary: '展示多宽基滞回五态土壤定位、股债金现配置建议及进攻/稳健双档切换。' },
      { name: '动态框架与衰减监控', summary: '查看常胜框架三色衰减状态与 Kill-Switch 消融对照，及时识别策略失效风险。' },
      { name: 'PIT 因子货架与行业周期', summary: '按类别与审核状态检索实证因子表现，横向对比 31 申万一级行业景气与轮动位置。' },
      { name: '个人交易复盘与止损账本', summary: '记录持仓进出场、止损位与复盘教训，形成可审计的交易纪律闭环。' },
    ],
    steps: [
      '先看顶部市场土壤状态与进攻/稳健档位配置，确认当前总仓位与风险预算基调。',
      '排查衰减监控灯与排雷红线，再按分类或行业周期筛选目标因子与细分赛道。',
      '在交易复盘区维护持仓止损与复盘记录，所有读写均带锁与身份校验。',
    ],
  },
  'assets-watchlist': {
    id: 'assets-watchlist',
    module: '资产',
    title: '自选终端',
    tagline: '高密度实时自选股看盘台，集成分组管理、自定义指标列、同屏矩阵与右侧深度快览。',
    modules: [
      { name: '自选分组与最近浏览', summary: '左侧切换不同自选分组或最近浏览记录；点击「管理」可新建、重命名、排序和整理标的。' },
      { name: '实时行情表 & 指标列', summary: '支持表头排序、冻结首列；点击「指标列」可自由增删换手、估值、资金、60 日涨跌等扩展列。' },
      { name: '同屏矩阵 & 批量导入', summary: '一键切换 6 宫格小图矩阵横向对比 20 日走势；「+ 批量」支持一次粘贴多只代码或名称导入。' },
      { name: '右侧深度快览面板', summary: '单击任意行即联动展示分时 / 近 60 日 K 线、关键盘口指标、阶段涨跌及资讯/公告/资金流。' },
    ],
    steps: [
      '在左侧选择目标自选组，或点击上方「股票 / 基金 / 债券 / 商品 / 衍生品」切入全市场预定义板块。',
      '单击表格行在右侧快速预览分时与资讯；双击行或点右侧「详情 ↗ / F9」进入单标的深度研究终端。',
      '需要横向扫图时点击工具栏「矩阵」，多股走势一屏对比。',
    ],
  },
  'assets-boards': {
    id: 'assets-boards',
    module: '资产',
    title: '自选终端 · 预定义板块',
    tagline: '按资产大类（股票 / 基金 / 债券 / 商品 / 衍生品）和指数、行业、主题快速浏览成分股与强弱排行。',
    modules: [
      { name: '多资产与板块目录', summary: '左侧按常用、指数、行业、主题分类检索全市场预定义板块，并实时显示板块均涨跌幅。' },
      { name: '成分股行情与列表/矩阵切换', summary: '支持关键字过滤、按任意指标列排序、切换 6 宫格走势矩阵，以及「存为自选」一键沉淀。' },
      { name: '右侧个股联动快览', summary: '选中任意成分股自动拉取日线/分时走势、核心估值与盘口，并可一键跳转 F5 / F9。' },
    ],
    steps: [
      '在顶部二级标签切换股票、基金、债券、商品或衍生品，再在左侧目录点选目标指数或行业。',
      '使用工具栏「筛选代码/名称」或点击表头涨跌幅、成交额快速锁定龙头标的。',
      '点击「列表 / 矩阵」切换走势卡片视角，或点「存为自选」将整个板块成分保存进个人分组。',
    ],
  },
  'assets-search': {
    id: 'assets-search',
    module: '资产',
    title: '全市场看盘',
    tagline: '按代码、中文名称或拼音简拼跨品种毫秒检索股票、ETF、指数与基金并直达终端。',
    modules: [
      { name: '模糊与简拼搜索', summary: '支持输入 6 位代码、股票简称或拼音首字母（如 gzmt）实时匹配全市场标的。' },
      { name: '品种识别与快捷操作', summary: '自动标注个股、ETF、指数、基金等类型，支持直接进入看盘或加入自选。' },
    ],
    steps: [
      '直接输入代码、简称或简拼，回车即可打开首条匹配标的的研究终端。',
      '随时也可按键盘 / 唤起全局快捷搜索直达任意标的。',
    ],
  },
  'assets-detail': {
    id: 'assets-detail',
    module: '资产',
    title: '单标的深度研究终端（F5 / F9）',
    tagline: '面向单只股票、ETF 或指数的一体化专业终端，融合多周期图表、五档盘口、筹码估算与 F9 基本面资料。',
    modules: [
      { name: 'F5 多周期专业图表', summary: '支持分时、多日分时、分钟与日/周/月 K 线、前/后/不复权切换、指数对比叠加及多副图指标。' },
      { name: '右侧 Wind 风格盘口栏', summary: '同屏展示五档买卖盘口、基础财务估值、主力资金/两融及最新公告快讯，支持单双栏切换。' },
      { name: 'F9 深度专题资料', summary: '覆盖核心概览、财务报表、估值分位、股东与资金、卖方研报与公司公告等完整基本面视图。' },
      { name: '筹码分布与共振观察', summary: '在图表右侧叠加筹码峰估算，并可记录多维度研究共振判断与跟踪笔记。' },
    ],
    steps: [
      '顶部栏切换 F5（行情图表）与 F9（深度资料），或点击顶部操作一键加入/移出自选。',
      '在图表工具栏切换周期、复权口径与指标副图，悬停 K 线查看精准 OHLCV 与区间统计。',
      '右侧栏可随时切到「资金」与「快讯」页签，或点右上角「问 AI」基于当前标的发起研究对话。',
    ],
  },
  'intel-discovery': {
    id: 'intel-discovery',
    module: '情报',
    title: '实时资讯',
    tagline: '双态极简的买方实时信息入口：多源聚类实时快讯与 AI 资讯专栏。',
    modules: [
      { name: '实时快讯（轻量三栏）', summary: '多源直连聚类电报流，左栏 13 席研究所分类、中栏日分组时间流、右栏重点高热/今日要闻与持仓自选动态。' },
      { name: 'AI 资讯', summary: '承接每日/周/月 AI 科技热点 Top 10 与分类动态，同骨架左栏按周期与分区筛选。' },
      { name: '全文阅读抽屉与闭环', summary: '点击标题即开阅读抽屉，支持键盘 ↑/↓ 连续翻条、海外英文按需翻译正文、入逻辑库及预填 FinGPT 解读。' },
    ],
    steps: [
      '在单行顶栏切换「实时快讯 / AI 资讯」，配合搜索历史或左侧分类栏快速聚焦重点与持仓自选。',
      '点击任意标题打开阅读抽屉，用 ↑ / ↓ 连续扫读并查看多源合并报道或海外英文原文对照。',
      '悬停条目可一键「入逻辑库」或「AI 解读」预填 FinGPT 提问框。',
    ],
    shortcuts: [
      { keys: ['↑', '↓'], label: '阅读抽屉内切换上一条 / 下一条' },
      ...COMMON_SHORTCUTS,
    ],
  },
  'intel-hot': {
    id: 'intel-hot',
    module: '情报',
    title: '旧版热点洞察（历史归档）',
    tagline: '已退出情报主导航的旧版热点洞察页面（精华已拆入实时资讯、逻辑与策略模块），仅作历史归档回看。',
    modules: [
      { name: '主线热度与简报卡片', summary: '按热度与新鲜度汇总历史投资主题、催化摘要与影响方向。' },
      { name: '产业链与关联标的', summary: '保留旧版热点的上下游环节、代表标的及事件时间线查看。' },
    ],
    steps: [
      '日常扫流请使用「情报 → 实时资讯」，跨天主线追踪请使用「逻辑 → 主线图谱」。',
      '此页面可通过「设置 → 历史归档」随时回看旧版事件流与本地 Hot 引擎数据。',
    ],
  },
  'intel-search': {
    id: 'intel-search',
    module: '情报',
    title: '研究洞察',
    tagline: '面向研报、公司公告、业绩纪要与内部研究文档的一站式检索与沉浸式精读台。',
    modules: [
      { name: '多源研究文档检索', summary: '支持按股票、行业、机构与关键字跨卖方研报、公告和知识库统一搜索。' },
      { name: '结构化摘要与元信息', summary: '清晰标注发布机构、研究员、发布日期、页数与评级观点，方便横向比较。' },
      { name: '侧滑全文精读', summary: '点击条目在右侧抽屉快速预览核心结论与原文附件，无需反复跳转页面。' },
    ],
    steps: [
      '输入公司名称、代码或细分赛道关键词，并按文档类型过滤（研报 / 公告 / 纪要）。',
      '点开多份卖方报告对比核心盈利预测与逻辑分歧，提炼关键跟踪指标。',
    ],
  },
  'intel-chain': {
    id: 'intel-chain',
    module: '情报',
    title: '产业图谱',
    tagline: '沿产业链查看公司所在环节，比较同环节公司。示例仅说明业务归属，不代表公司之间存在供货关系。',
    modules: [
      { name: '产业链与环节', summary: '切换产业链，按上游、中游或下游筛选公司。选择「全部环节」可恢复全链视图。' },
      { name: '跨链搜索', summary: '输入公司名称或证券代码，查看所有示例产业链中的匹配结果。' },
      { name: '公司归属与来源', summary: '选择公司后，切换所属环节查看同环节公司，点击「公司来源」核对公开资料。' },
    ],
    steps: [
      '先核对示例的整理日期和覆盖范围，再选择产业链或搜索公司。',
      '选中公司后，可复制当前页面链接保存位置，或点击「资产概览 F9」查看资产资料。港美股代码需与证券目录精确匹配才能跳转。',
    ],
  },
  'intel-timeline': {
    id: 'intel-timeline',
    module: '情报',
    title: '财经日历',
    tagline: '统一聚合全球宏观数据、A/港/美财报与新股提醒、产业大会/赛事催化及中/美/港三地节假休市。',
    modules: [
      { name: '周 / 月双视图与日期概览', summary: '周视图按日汇总重磅与自选命中数，遇到休市直接角标提示；月视图一屏透视整月催化与休市底纹。' },
      { name: '五大分类与按需筛选', summary: '「全部」按时间正序聚合当日及未来日程（已过日期自动折起）；切入「宏观 / 公司 / 活动 / 休市」自动展开地区或子类筛选。' },
      { name: '自选联动、书签收藏与自建日程', summary: '自动高亮自选股相关财报、解禁与公告；任意条目支持一键书签收藏，顶栏「+ 添加事件」支持行内快建自定义提醒。' },
      { name: '重磅倒计时与原地详情侧栏', summary: '右侧默认展示未来 60 天重磅倒计时，点击任意条目原地切换详情、直达标的 F9 或发起 Harness 预演；分栏中线箭头可随时收放侧栏。' },
    ],
    steps: [
      '默认在「全部」视图按时间正序浏览今日及本周即将落地的催化，右侧对齐列一眼扫出宏观预期差、标的或休市状态。',
      '点击任意一行在右栏查看详情，或点击书签图标收藏进「自选」视图集中盯盘。',
      '需要看整月节奏或跨月休市时切换顶栏「月」视图，点任意日期过滤当天日程。',
    ],
    shortcuts: [
      { keys: ['j', 'k'], label: '在日程列表中向下 / 向上切换条目并联动右栏详情' },
      { keys: ['↑', '↓'], label: '上下方向键切换日程条目' },
      { keys: ['[', ']'], label: '切换上一周/月、下一周/月' },
      { keys: ['Esc'], label: '退出单条详情，返回重磅倒计时' },
      ...COMMON_SHORTCUTS,
    ],
  },
  'frameworks': {
    id: 'frameworks',
    module: '逻辑',
    title: '今日裁决',
    tagline: 'Logic OS 主动裁决台，一屏聚合证伪到期提醒、跨源观点冲突、观察池唤醒、待审投料拆解与未来 90 天硬事件窗口。',
    modules: [
      { name: '证伪到期与排雷变动', summary: '自动汇集到达验证截止期的核心假设，以及 PIT 一层与二层资本局排雷红灯变动。' },
      { name: '跨源观点冲突裁决', summary: '并列呈现同标的或同主线的正反多空论据与出处，支持一键下裁决并沉淀信源兑现信用。' },
      { name: '观察池唤醒与待审拆解', summary: '实时推送双触发唤醒的跨界观察标的与待审核投料批次，点开即可进入拆解抽屉。' },
      { name: '未来 90 天硬事件时间轴', summary: '集中追踪政策、产业供给、财报与指数资金硬事件窗口，提前布置证伪检验。' },
    ],
    steps: [
      '每日开盘前先扫「今日裁决」四类高信噪比待办，优先处置红灯排雷与逾期假设。',
      '点击右上角「+ 投料拆解」上传 PPTX/PDF/ZIP 或粘贴路演纪要，自动执行逻辑剥离与 L0 财报撞库。',
      '对冲突观点下裁决并记录理由，持续沉淀各卖方与信源的真实兑现率。',
    ],
  },
  'frameworks-themes': {
    id: 'frameworks-themes',
    module: '逻辑',
    title: '主线图谱',
    tagline: '以 L1→L2 慢变量树、Beta 周期定位、主用/禁用估值锚与全球锚统领主线投研，无损承接 11 套内嵌研究框架。',
    modules: [
      { name: '逻辑树与分歧节点', summary: '维护主线 L1→L2 传导链与关键假设节点，清晰标注看多/看空分歧与验证截止期。' },
      { name: '标的纯度矩阵', summary: '横向对比同主线下的真核心底仓、瑕疵沾 Beta 与高危拦截标的，避免用概念股替代真龙头。' },
      { name: '动态数据与全球锚', summary: '无缝嵌入既有研究框架实时图表，联动美股/大宗全球锚与申万一级行业动量。' },
    ],
    steps: [
      '先锁定主线 Beta 阶段与主用/禁用估值锚（如周期顶禁用低 PE 抄底）。',
      '进入主线详情页通过 4 个页签核对分歧、标的纯度与历史拆解演变，或一键派发「周期赔率投委会」。',
    ],
  },
  'frameworks-entities': {
    id: 'frameworks-entities',
    module: '逻辑',
    title: '标的库',
    tagline: '统一管理跨界观察池、在研跟踪、真核心底仓、瑕疵沾 Beta 与高危拦截的全生命周期标的档案。',
    modules: [
      { name: '四阶段生命周期管理', summary: '隔离短线跨界观察池与核心底仓，支持双触发唤醒后一键晋升跟踪，原证据零丢失。' },
      { name: '双层法证排雷与红队追问', summary: '一层 PIT 湖秒级排雷 + 二层资本局 8 项核查，自动生成公开数据查不到的高价值追问清单。' },
      { name: '七维共振双向同步', summary: '与资产看盘页 StockResonancePanel 实时双向同步，告别孤岛式笔记。' },
    ],
    steps: [
      '按生命周期阶段筛选标的，点击「一键法证体检」快速识别亏损、高息质押与不注入硬条款。',
      '查看跨版本 Diff 防范「股价腰斩但分母未下修」的假低估陷阱，或一键派发价值防错/交易风控投委会。',
    ],
  },
  'dossiers': {
    id: 'dossiers',
    module: '逻辑',
    title: '研究档案',
    tagline: '长期跟踪核心标的与投资命题的私人证据库，已统一收编至 Logic OS 标的库。',
    modules: [
      { name: '标的与主题档案袋', summary: '按股票或研究主题归档历史判断、调研纪要与核心证据链接。' },
      { name: '观点演变与复盘记录', summary: '按时间记录逻辑更新与反证条件，避免事后归因偏差。' },
    ],
    steps: [
      '为重点持仓或长期跟踪标的建立档案，持续补充财报验证与风险点。',
      '定期回看档案中的初始买入逻辑与证伪条件，保持交易纪律。',
    ],
  },
  'simulation-macro': {
    id: 'simulation-macro',
    module: '策略',
    title: '宏观与配置',
    tagline: '融合本地 PIT 实证土壤与国盛/华源宏观择时双源共识，自上而下定总仓位、宽基风格与利率久期。',
    modules: [
      { name: '大类配置双源共识台', summary: '以确定性规则交叉核验 PIT 土壤权益预算与国盛避险/择时信号，支持进攻/均衡双档切换。' },
      { name: '宽基趋势与利率脉冲', summary: '并列展示沪深300/中证500/中证1000/创业板趋势分、风格剪刀差及中债曲线、中美利差与资金脉冲。' },
      { name: '多资产权重与全球流动性', summary: '提供国盛多资产 ETF 目标权重、大类择时、华源黄金七因子及宏观六周期/美元流动性/中国 5Y CDS。' },
    ],
    steps: [
      '先看顶部双源共识条与股债金现风险预算，30 秒确定当前权益仓位上限。',
      '核对四宽基趋势分、风格轮动与中债利率脉冲，再进入「框架与轮动」落实赛道与排雷。',
    ],
  },
  'simulation-cockpit': {
    id: 'simulation-cockpit',
    module: '策略',
    title: '框架与轮动',
    tagline: '以四页内专题聚合常胜框架衰减与 42 形态卡、申万 31 行业三维轮动、全量排雷红线与实证量化因子货架。',
    modules: [
      { name: '常胜框架 & 衰减', summary: '对照 Barra CNE6 风格动量、Active/Dormant 框架与 Kill-Switch 消融（含空仓占比与 Calmar）及 42 形态卡条件胜率。' },
      { name: '行业周期 & 景气', summary: '展示申万 31 行业赔率×趋势×拥挤度三维轮动、四象限标签、国盛行业 ETF 推荐、主线内部分化雷达与替代景气。' },
      { name: '排雷红线雷达', summary: '解除截断支持全量检索与五大硬红线筛选，自动置顶高亮与当前持仓重叠的踩雷标的。' },
      { name: '量化因子货架', summary: '默认聚焦 R1–R10 审计通过的实证真因子，展示 OOS ICIR、中性化 RankIC、单调性与年换手率。' },
    ],
    steps: [
      '先在「常胜框架 & 衰减」结合 Barra 风格动量辨别框架真衰减还是短期风格逆风。',
      '切入「行业周期 & 景气」与「排雷红线雷达」筛选高赔率低拥挤赛道并排查持仓硬红线。',
    ],
  },
  'simulation-journal': {
    id: 'simulation-journal',
    module: '策略',
    title: '持仓与风控',
    tagline: '面向每日买方执行的高频持仓作战台，集成组合预算与双集中度对账、买前 4 项铁律门禁及行为心魔复盘。',
    modules: [
      { name: '组合预算与双集中度对账', summary: '实时核算 OPEN 总仓位 vs 权益预算上限、总潜在止损风险 %、申万行业 Top3 及 Logic OS 同主线合并风险。' },
      { name: '极速录入与买前 4 项铁律', summary: '10 秒极速抽屉实时核验排雷红线、框架健康度、单笔风险 <=2% 与权益预算上限。' },
      { name: '持仓处置与心魔复盘', summary: '按风控紧迫度排序管理止损与平仓，量化追踪卖飞 20D、扛单额外回撤与放弃标的验证。' },
    ],
    steps: [
      '先扫顶部组合预算、单笔风险敞口与同主线集中度，优先处置近止损或 Logic OS 红灯持仓。',
      '下单前点击「+ 记一笔决策」对照买前 4 项铁律门禁，平仓后在「纪律与心魔复盘」检视 α/β 归因。',
    ],
  },
  'simulation-etf': {
    id: 'simulation-etf',
    module: '策略',
    title: 'ETF 组合模拟',
    tagline: '直连本地 WorkDisk PIT 研究湖 1,750+ 只 ETF 与国债/黄金/现金日线，一键回测配置权重、再平衡与六大危机压力测试。',
    modules: [
      { name: '快捷配置预设与成分构建', summary: '支持 2–8 只 ETF 自由组合或一键带入 PIT 股债金现风险预算与国盛多资产权重，自动标示 NAV 总回报与原始价格层级。' },
      { name: '净值回撤曲线与年度对比', summary: '按严格内连接对齐样本起点（绝不前向填充），同屏展示组合 vs 基准净值、最大回撤及分年度超额收益。' },
      { name: '六大危机压力测试与方案对比', summary: '内置 2015/2018/2020/2022/2024/2025 六大危机窗口检验，并支持本地保存最多 3 套方案并排对照。' },
    ],
    steps: [
      '点选顶部快捷预设，或在「宏观与配置」点击「带入 ETF 组合模拟 →」直接载入目标权重。',
      '设定观察窗口、再平衡频率、基准与交易摩擦后运行回测，重点核查数据诚实提示、回撤修复天数与危机窗口表现。',
    ],
  },
  'simulation-etf-legacy': {
    id: 'simulation-etf-legacy',
    module: '策略',
    title: '旧版 ETF 模拟（工程 JSON）',
    tagline: '仅接受手工上传工程验证 JSON 的旧版纸面回测工具，已收纳至设置历史归档。',
    modules: [
      { name: '历史工程回测回看', summary: '保留既有 `/api/research/portfolio-decisions/*` 历史运行记录、委托与对账明细。' },
    ],
    steps: [
      '如需基于 PIT 湖真实日线进行组合回测，请前往现役「策略 → ETF 组合模拟」。',
    ],
  },
  'simulation-strategies': {
    id: 'simulation-strategies',
    module: '策略',
    title: '策略验证',
    tagline: '面向多策略方案的样本内外对照、稳健性检验与风险收益归因工作台。',
    modules: [
      { name: '策略方案与参数对比', summary: '集中查看各验证策略的构建口径、换手成本假设与核心绩效指标。' },
      { name: '样本内外与回撤检验', summary: '区分样本内与独立样本外表现，快速识别参数过拟合与 regime 切换风险。' },
    ],
    steps: [
      '选择待评估策略查看完整绩效摘要与基准对比曲线。',
      '重点核对样本外胜率、最大回撤与成本敏感性后再纳入实盘参考。',
    ],
  },
  'simulation-events': {
    id: 'simulation-events',
    module: '策略',
    title: '事件与日历研究',
    tagline: '围绕宏观发布、财报、政策及日历效应统计历史事件窗口收益与胜率分布。',
    modules: [
      { name: '事件窗口统计', summary: '按事件前后交易日窗口汇总均值收益、中位数、胜率与极端分位表现。' },
      { name: '样本明细与证据溯源', summary: '逐条核对参与统计的历史事件日期、原始来源与标的区间走势。' },
    ],
    steps: [
      '选择目标事件类型或日历条件，设定事件前后观察窗口运行统计。',
      '点开样本明细核查异常值与样本量充足度，避免小样本错觉。',
    ],
  },
  'simulation-scores': {
    id: 'simulation-scores',
    module: '策略',
    title: '六维评分',
    tagline: '对主要宽基指数与市场状态进行六维定量打分，跟踪趋势、广度、估值与资金维度变化。',
    modules: [
      { name: '六维综合打分卡', summary: '分维度展示趋势、广度、量能、估值、流动性与情绪等定量得分及历史分位。' },
      { name: '历史运行记录与资格核验', summary: '区分历史研究分与正式启用资格，明确标示缺失维度与数据截至时点。' },
    ],
    steps: [
      '选择目标指数与评分配置，查看总分与六维拆分贡献。',
      '结合历史运行记录对比不同市场阶段得分变化，识别维度背离信号。',
    ],
  },
  'skills': {
    id: 'skills',
    module: '能力',
    title: '能力中心 · 技能',
    tagline: '统一浏览、创建与导入可复用的投研技能与工作流，赋能 AI 对话按机构级范式稳定产出。',
    modules: [
      { name: '技能目录与分组', summary: '按「全部技能 / 我的技能」及研究领域浏览公共底座技能、买方视角与自定义技能。' },
      { name: '技能详情与指令视图', summary: '点开任意技能查看触发条件、执行规范、依赖工具与完整指令文档。' },
      { name: '新建与导入技能包', summary: '支持在线编辑新建，或拖入 SKILL.md / .zip 技能包快速沉淀团队分析范式。' },
    ],
    steps: [
      '通过左侧分组或搜索框快速定位所需投研技能（如一页纸摘要、主题选股、买方视角等）。',
      '点击任意技能卡片查看使用说明与规范，或点击「导入技能 / 新建」沉淀专属研究流程。',
    ],
  },
  'skills-connector': {
    id: 'skills-connector',
    module: '能力',
    title: '能力中心 · 连接器',
    tagline: '集中管理平台 DataHub 金融数据工具与外部 MCP 连接器，支持在线填参调试与状态核验。',
    modules: [
      { name: 'DataHub 只读数据工具', summary: '按行情、财务、宏观、公告、研报等十大域展示全部可用工具、数据源覆盖与入参契约。' },
      { name: '在线参数调试台', summary: '点开任意数据工具可直接在页内填写参数并试跑，实时查看结构化返回表格与耗时回执。' },
      { name: '外部 MCP 服务市场', summary: '查看和管理已接入的外部 MCP 连接器及其可用状态、权限边界与工具清单。' },
    ],
    steps: [
      '在左侧列表按领域或关键字筛选目标工具或 MCP 连接器。',
      '点击工具进入详情后可切到「在线调试」，直接填入股票代码或日期试跑验证真实返回。',
      '如需配置数据源密钥或查看连通诊断，可一键跳转「系统设置 → 数据源」。',
    ],
  },
  'skills-plugin': {
    id: 'skills-plugin',
    module: '能力',
    title: '能力中心 · 插件与沙箱',
    tagline: '受控导入与审核固定版本扩展包，透明核查插件权限、代码指纹与沙箱隔离状态。',
    modules: [
      { name: '已安装插件清单', summary: '展示每个扩展包的版本、来源指纹、启用状态及所声明的能力边界。' },
      { name: '权限与沙箱审核', summary: '逐项核对插件请求的网络、文件与工具权限，确保未授权操作被沙箱拦截。' },
    ],
    steps: [
      '浏览已导入扩展包的状态与权限明细，按需开启或停用。',
      '导入新扩展包前请逐项核对其权限清单与版本指纹。',
    ],
  },
  'fingpt': {
    id: 'fingpt',
    module: '对话',
    title: 'FinGPT 机构投研对话',
    tagline: '结合真实行情、财报、公告与研报数据工具的 AI 投研协作台，支持多会话与项目归档。',
    modules: [
      { name: '项目与会话管理', summary: '左侧按项目归类研究会话，支持置顶常用主题、新建对话与历史回溯。' },
      { name: '快捷模板与技能调用', summary: '内置一页纸研究、主题选股、真实数据制图与调研问题清单等一键提示词模板。' },
      { name: '工具调用透明留痕', summary: 'AI 调用行情、财务、资讯等数据源时实时展示来源、时点与缺口说明。' },
    ],
    steps: [
      '直接输入研究问题，或点击预设快捷卡片（如 onepage / selection / chart）快速启动。',
      '可将具体标的、财报截图或研究链接带入对话，要求模型基于真实数据核验并输出结论。',
    ],
    shortcuts: [
      { keys: ['Enter'], label: '发送消息（Shift + Enter 换行）' },
      ...COMMON_SHORTCUTS,
    ],
  },
  'simulation-methods': {
    id: 'simulation-methods',
    module: '策略',
    title: '方法论',
    tagline: '集中承载 60 套结构化投研方法论（宏观、行业、公司、债券、基金、事件、估值、组合），支持自定义沉淀并一键带入 FinGPT 发起研究。',
    modules: [
      {
        name: '8 大分类检索',
        summary: '按投研领域与关键词快速筛选，点击卡片即可全宽阅读核心逻辑、分析步骤、指标工具映射与常见误区。',
      },
      {
        name: '一键带入 FinGPT',
        summary: '点击详情底部「带入 FinGPT 研究」自动把方法论步骤与指标映射预填进 FinGPT 提问框，核对后再发送。',
      },
    ],
    steps: [
      '通过顶部分类或搜索框找到目标方法论，点击「查看方法论」阅读完整框架。',
      '可点击「新建方法论」或「复制为自定义」在本机保存个人常用分析步骤。',
    ],
    shortcuts: COMMON_SHORTCUTS,
  },
  'topics': {
    id: 'topics',
    module: '专题',
    title: '专题研究看板',
    tagline: '集中承载 13 套交互式专题研究看板（大宗商品、行业产业、宏观流动性、策略配置），单左栏沉浸浏览。',
    modules: [
      {
        name: '研究看板 · 13',
        summary: '点击任意卡片即在站内同源展开交互页面，内嵌页侧栏自动收至顶部横向页签条。',
      },
    ],
    steps: [
      '点击任意研究看板卡片即可在站内同源展开完整交互页面，顶部可一键返回或新标签页打开。',
    ],
    shortcuts: COMMON_SHORTCUTS,
  },
  'reports': {
    id: 'reports',
    module: '报告',
    title: '固定报告工作流',
    tagline: 'RWB 承担固定报告的控制面与资产台（规范、周期、派单、回传归档与定稿），执行交由外部 Harness Agent 完成。',
    modules: [
      {
        name: '固定报告项目库',
        summary: '集中管理周期性固定报告的章节大纲（Blocks）、模板底稿、绑定 Skill、DataHub 工具与交付格式契约。',
      },
      {
        name: 'MCP 定时拉取闭环',
        summary: 'Codex / Claude Code 等外部 Agent 接入 RWB Inbound MCP 后，定时扫描到期任务、认领生产单并回传交付物。',
      },
      {
        name: 'Webhook 与任务包派发',
        summary: '支持 Webhook 自动推单、Harness 抽屉派发与一键复制结构化任务包（rwb-report-dispatch-v1）。',
      },
      {
        name: '四门核验与正式定稿',
        summary: '按任务派发、数据取证、产物交付、审阅定稿四道门禁验收，支持页内预览、锁定摘要定稿或带批注重派。',
      },
    ],
    steps: [
      '点击「新建固定报告」选择模板或自定义大纲与周期，创建即发布 v1 生效。',
      '点击「MCP 定时接入」复制 Codex 定时任务 Prompt，让外部 Agent 按日程自动拉取并回传产出。',
      '收到待审阅期次后进入工作台，页内预览交付文件并一键「确认正式定稿」或「退回并重派」。',
    ],
    shortcuts: COMMON_SHORTCUTS,
  },
  'reports-detail': {
    id: 'reports-detail',
    module: '报告',
    title: '报告生产与审阅工作台',
    tagline: '围绕单份固定报告管理每期派发、产物预览、四门质量审阅、版本规范与历史归档。',
    modules: [
      {
        name: '本期与审阅',
        summary: '查看本期四门进度、外部 Agent 自检摘要与取证记录，支持页内预览 HTML/PDF/MD、正式定稿、退回重派与手动补传产物。',
      },
      {
        name: '规范与日程',
        summary: '配置每日/每周/每月定时（MCP 定时拉取或 Webhook 推单），在线维护章节大纲、固定口径与模板资产并发布不可变版本。',
      },
      {
        name: '历史归档',
        summary: '按期次回溯历次生产与定稿记录，并完整保留历史迁移归档文件以供跨期对照。',
      },
    ],
    steps: [
      '点击右上角「派发本期给 Harness」生成锁定版本的生产单，或等待外部 Codex 定时自动认领。',
      '外部 Agent 回传或手动上传文件后，直接在页内预览核对数据与排版。',
      '满意点击「确认正式定稿」锁定文件摘要；需修改点击「退回并重派」附批注自动生成下一轮任务单。',
    ],
    shortcuts: COMMON_SHORTCUTS,
  },
  'delivery': {
    id: 'delivery',
    module: '成果',
    title: '成果交付中心',
    tagline: '按当前账号权限集中检索研究任务与单件成果文件，回跳前重新核验来源与状态。',
    modules: [
      {
        name: '任务与单件检索',
        summary: '按关键词、视图（任务/文件）与定稿状态筛选当前账号可读的研究会话与报告运行成果。',
      },
      {
        name: '来源复核回跳',
        summary: '打开来源前重新校验活动会话或报告工作流访问权，撤权或失效记录统一拒绝并提示。',
      },
    ],
    steps: [
      '在顶部搜索框按名称或关键词筛选研究任务或单件成果文件。',
      '切换「全部 / 草稿 / 已定稿 / 缺件」快速定位待补件或已定稿条目。',
      '点击「查看来源」复核权限后跳回原研究会话或报告生产页指定运行。',
    ],
    shortcuts: COMMON_SHORTCUTS,
  },
  'settings': {
    id: 'settings',
    module: '系统',
    title: '系统设置',
    tagline: '集中管理主题外观、图表参数、数据源凭据、AI 模型服务、通知渠道与本机运行健康。',
    modules: [
      { name: '通用与外观偏好', summary: '切换浅色/深色主题、毛玻璃质感、界面密度、字号缩放及减动效偏好。' },
      { name: '数据源与知识库连接', summary: '配置与诊断天软、Wind、知丘、WeKnora 等专业数据源及本地数据仓状态。' },
      { name: '模型服务与运行监控', summary: '配置页面 AI 模型服务商，查看服务健康、DataHub 缓存与磁盘占用。' },
      { name: '图表偏好与通知渠道', summary: '自定义 K 线默认副图与指标参数，管理飞书/企微/钉钉/Webhook 推送。' },
    ],
    steps: [
      '在左侧分组按需进入对应配置项；涉及密钥的凭据仅保存在本机安全存储中。',
      '遇到某项数据缺失时，可先在「数据源」或「运行与用量」查看当前连通状态与诊断信息。',
    ],
    shortcuts: [
      { keys: ['⌘ ,'], label: '打开或关闭系统设置' },
      ...COMMON_SHORTCUTS,
    ],
  },
  'settings-security': {
    id: 'settings-security',
    module: '设置',
    title: '安全与审计',
    tagline: '查看活跃 IP 封禁、锁定账号、24h 调用排行与安全审计事件，支持管理员一键解除封禁。',
    modules: [
      { name: '活跃封禁与账号锁定', summary: '集中查看当前受限 IP 与锁定账号及剩余时长，支持一键解封或解锁。' },
      { name: '24h 调用排行', summary: '按用户统计近 24 小时 Harness 与 DataHub 调用次数。' },
      { name: '安全审计事件', summary: '按登录异常、封禁/拦截与限流分类检索最近安全事件。' },
    ],
    steps: [
      '核对顶部当前封禁、锁定账号、24h 失败登录与拦截扫描计数。',
      '确认误封 IP 或锁定账号后，点击对应「解封 / 解锁」即可恢复。',
      '利用分段筛选聚焦登录异常、扫描拦截或高频限流来源。',
    ],
    shortcuts: [
      { keys: ['⌘ ,'], label: '打开或关闭系统设置' },
      ...COMMON_SHORTCUTS,
    ],
  },
};

export function resolvePageGuide(
  rawHash: string,
  breadcrumb?: { moduleLabel: string; sectionLabel?: string } | null,
): PageGuideEntry {
  const cleaned = String(rawHash || '').trim().replace(/^#\/?/, '');
  const [rawPath = '', rawQuery = ''] = cleaned.split('?');
  const path = rawPath.replace(/\/+$/, '').toLowerCase();
  const params = new URLSearchParams(rawQuery);
  const view = (params.get('view') || '').toLowerCase();
  const tab = (params.get('tab') || '').toLowerCase();
  const asset = (params.get('asset') || '').trim();

  if (path === 'overview' || path === 'today') return PAGE_GUIDE_CATALOG['overview'];
  if (path === 'institute' || path.startsWith('institute/')) return PAGE_GUIDE_CATALOG['institute'];
  if (path === 'fingpt' && view === 'projects') return PAGE_GUIDE_CATALOG['fingpt-projects'];
  if (path === 'fingpt' && view === 'ask') return PAGE_GUIDE_CATALOG['fingpt-terminal'];
  if (!path || path === 'market' || path.startsWith('market/')) {
    if (view === 'ranking' || path === 'market/ranking') return PAGE_GUIDE_CATALOG['market-ranking'];
    if (view === 'sectors' || path === 'market/sectors') return PAGE_GUIDE_CATALOG['market-sectors'];
    if (view === 'macro' || path === 'market/macro') return PAGE_GUIDE_CATALOG['market-macro'];
    if (view === 'cockpit' || path === 'market/cockpit') return PAGE_GUIDE_CATALOG['market-cockpit'];
    return PAGE_GUIDE_CATALOG['market-dashboard'];
  }

  if (path === 'assets' || path.startsWith('assets/')) {
    if (view === 'dossiers' || path === 'assets/dossiers') return PAGE_GUIDE_CATALOG['dossiers'];
    if (path === 'assets/search' || view === 'search') return PAGE_GUIDE_CATALOG['assets-search'];
    if (asset || (path.startsWith('assets/') && path !== 'assets/watchlist')) {
      return PAGE_GUIDE_CATALOG['assets-detail'];
    }
    if (tab && tab !== 'watchlist') return PAGE_GUIDE_CATALOG['assets-boards'];
    return PAGE_GUIDE_CATALOG['assets-watchlist'];
  }

  if (path === 'intel' || path.startsWith('intel/') || path.startsWith('aihot')) {
    if (path.includes('/hot') || path.startsWith('aihot')) return PAGE_GUIDE_CATALOG['intel-hot'];
    if (path.includes('/search') || path.includes('/research')) return PAGE_GUIDE_CATALOG['intel-search'];
    if (path === 'intel/chain') return PAGE_GUIDE_CATALOG['intel-chain'];
    if (path.includes('/timeline') || path.includes('/calendar')) return PAGE_GUIDE_CATALOG['intel-timeline'];
    return PAGE_GUIDE_CATALOG['intel-discovery'];
  }

  if (path === 'frameworks' || path.startsWith('frameworks/')) {
    if (path === 'frameworks/themes' || path.startsWith('frameworks/themes/')) {
      return PAGE_GUIDE_CATALOG['frameworks-themes'];
    }
    if (path === 'frameworks/entities' || path.startsWith('frameworks/entities/')) {
      return PAGE_GUIDE_CATALOG['frameworks-entities'];
    }
    return PAGE_GUIDE_CATALOG['frameworks'];
  }

  if (path === 'simulation' || path.startsWith('simulation/')) {
    if (path === 'simulation' || path === 'simulation/macro') return PAGE_GUIDE_CATALOG['simulation-macro'];
    if (path === 'simulation/cockpit') return PAGE_GUIDE_CATALOG['simulation-cockpit'];
    if (path === 'simulation/journal') return PAGE_GUIDE_CATALOG['simulation-journal'];
    if (path === 'simulation/etf-legacy') return PAGE_GUIDE_CATALOG['simulation-etf-legacy'];
    if (path === 'simulation/strategies') return PAGE_GUIDE_CATALOG['simulation-strategies'];
    if (path === 'simulation/events') return PAGE_GUIDE_CATALOG['simulation-events'];
    if (path === 'simulation/scores') return PAGE_GUIDE_CATALOG['simulation-scores'];
    if (path === 'simulation/methods') return PAGE_GUIDE_CATALOG['simulation-methods'];
    return PAGE_GUIDE_CATALOG['simulation-etf'];
  }

  if (path === 'topics' || path.startsWith('topics/')) {
    return PAGE_GUIDE_CATALOG['topics'];
  }

  if (path === 'reports' || path.startsWith('reports/')) {
    return path.startsWith('reports/')
      ? PAGE_GUIDE_CATALOG['reports-detail']
      : PAGE_GUIDE_CATALOG['reports'];
  }

  if (path === 'delivery' || path.startsWith('delivery/')) {
    return PAGE_GUIDE_CATALOG['delivery'];
  }

  if (path === 'skills' || path.startsWith('skills/')) {
    const kind = (params.get('kind') || '').toLowerCase();
    const sec = String(breadcrumb?.sectionLabel || '');
    if (kind === 'connector' || kind === 'tool' || kind === 'mcp' || sec.includes('连接器')) {
      return PAGE_GUIDE_CATALOG['skills-connector'];
    }
    if (kind === 'plugin' || sec.includes('插件')) {
      return PAGE_GUIDE_CATALOG['skills-plugin'];
    }
    return PAGE_GUIDE_CATALOG['skills'];
  }

  if (path === 'settings' || path.startsWith('settings/')) {
    if (path === 'settings/security') return PAGE_GUIDE_CATALOG['settings-security'];
    return PAGE_GUIDE_CATALOG['settings'];
  }

  if (path === 'fingpt' || path.startsWith('fingpt/') || path === 'chat' || path.startsWith('chat/')) {
    return PAGE_GUIDE_CATALOG['fingpt'];
  }

  const fallbackTitle = breadcrumb?.sectionLabel || breadcrumb?.moduleLabel || '当前页面';
  return {
    id: 'fallback',
    module: breadcrumb?.moduleLabel || '工作台',
    title: fallbackTitle,
    tagline: 'Research Workbench 模块视图，聚合实时数据、分析工具与研究上下文。',
    modules: [
      { name: '主工作区', summary: '展示当前模块的核心数据视图、筛选条件与详情下钻入口。' },
      { name: '全局快捷导航', summary: '通过左侧导航栏或顶部快捷搜索（/）可随时跨模块跳转与检索标的。' },
    ],
    steps: [
      '使用页面顶部筛选栏与排序控件聚焦目标信息。',
      '点击任意数据行或卡片可展开详情、切换视图或发起 AI 协同分析。',
    ],
  };
}

export function getPageGuideShortcuts(entry: PageGuideEntry): PageGuideShortcut[] {
  return entry.shortcuts && entry.shortcuts.length ? entry.shortcuts : COMMON_SHORTCUTS;
}
