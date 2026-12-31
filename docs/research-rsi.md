# 从研究草稿到策略复盘

从左栏进入 FinGPT 的「研究项目」，按编号续接。也可在「今日」的「继续工作」或本机研报详情选择材料，核对版本、研究时点和允许用途，再预览并保存问题。保存只建立草稿。原有红利测试材料 A、B 仅供练习保存和续接。同名新版须另选，旧项目仍引用原版。

以下各页可从左栏进入。先检查当前账号、项目编号和材料类型。样例用于练习，真实研究须逐段取得证据，研究复核和用户批准分别记录。

- 练习时选「月末估值与仓位（可执行样例）」，研究时点应覆盖 2024 年 12 月末。逐项核完四页材料后，分别查看缺失和完整两组数据，保留两次结果。
- 使用真实材料时，可通过「研究项目」页直接上传本账号私有 PDF（`POST /api/research/research-drafts/uploads`）、经「从本地研报库导入」只读浏览 WorkDisk 受验归档并按本账号隔离导入（`GET /api/research/research-drafts/local-catalog`、`POST /api/research/research-drafts/local-catalog/import`），或从当前账号有权读取的会话 PDF 中选版；原件预览经账号回执与 SHA-256 校验（`GET /api/research/research-drafts/sources/upload/{version}/preview`）。本地目录有同名文件不能证明授权。大文档可按起止页范围分段提取，无法解析的扫描件保留缺页信息。
- 服务端操作员通过 `scripts/rsi_grants.py` 或主管理员在工作台「⋯ → 授权与数据绑定」抽屉（`/api/research/research-drafts/rsi-admin/grants*`，非管理员与 `local_primary` 严格 403 失败关闭，接收方限内置 `harness://builtin-agy|builtin-claude|builtin-codex` 白名单）将模型提取许可原子写入 `<store.root>/research_rsi_grants.json`（`0o600`），通过 `scripts/rsi_monthly_ingest.py`（含只读 WorkDisk PIT 湖的 `ingest-workdisk-gf-dims`、全量 12 字段 `ingest-workdisk-gf-full` 与 `ingest-workdisk-hsscsoy-full` 子命令，依托纯标准库 `tech_indicators.py` 严格零前视计算 `mfi_14`/`rsi_14`/`macd_hist`/`ma_spread`，严格校验 APFS UUID 与历史时点血缘）写入 `<store.root>/rsi_monthly_facts.sqlite3` 并授予账号级月度数据绑定；M2-A 支持关键词筛选、`仅看本页`、本页待核验顺序批量确认与 `J/K`/`C`/`[/]`/`Esc` 键盘分诊，并支持广发 125 指标中文规则识别与纯只读预设推荐（`suggest_technical_indicator_preset`）及 4 指标零前视横向基准对比（`benchmark_technical_indicators`），M2-B 展示 12 字段中文覆盖标签与策略模板适配条（广发五维度/技术指标/基准收益）；策略模板权重统一量化至 6 位小数并与账本 8 位小数护栏对齐；M3 完整复现自动计算严格零前视理论绩效（`target_weight_t * index_return_{t+1}`，含年化收益、最大回撤、分年度收益对照表与理论净值走势）并支持严格只读、零前视、上限 `5×5` 的二维参数敏感性网格（`POST /api/research/research-drafts/{draft_id}/rsi/reproduction/sensitivity`）及「套用此参数」一键预填；账户回测支持基于 WorkDisk PIT 湖只读 ETF 行情与拆分安全分红一键生成回测方案（`GET /api/research/research-drafts/{draft_id}/rsi/backtest/vehicles`、`POST /api/research/research-drafts/{draft_id}/rsi/backtest/plan`）、1–5 只 ETF 横向只读对比（`POST /api/research/research-drafts/{draft_id}/rsi/backtest/compare`）与四视图净值图表（归一化净值/相对超额/回撤水下图/账户净值 CNY），并可选绑定仅限 M5 的 `pit_lake_replay` 凭据；M6 模拟运行暴露只读 `rebalance_advisory`（目标/实际仓位偏离、单笔限额裁剪、6 类动作与月末复核倒计时，`paused_or_ended`/`await_signal` 失败关闭不输出误导性调仓金额），模拟对账仍严格要求券商对账单回执。
- 策略研究 600-Question Batch A 在既有 `策略研究`（`ResearchRsi.tsx`）与 `今日`（`TodayWorkspace.tsx`）入口内新增四项账号隔离的纯标准库后端与 V3 极简工作台：① **自主投研编排中枢**（`rsi_autopilot/`，`/api/research/rsi-autopilot/*`，预算护栏/急停、9 角色研究团队、IC 红队独立评审与人工终审）；② **今日投研指挥台**（`rsi_today/`，`/api/research/rsi-today/*`，固定 4 区指挥台、1m/5m/深度三层一致阅读、日/周/月节奏、时间预算裁剪与不可变决策审计日志）；③ **策略五视图工坊**（`rsi_strategy_studio/`，`/api/research/rsi-studio/*`，五视图双向不可变版本 IR、PIT 防前视 DAG 校验、因子工厂、ML Walk-Forward 隔离基准与 T-1 行业轮动回测）；④ **研报知识图谱与 Obsidian 协作**（`rsi_knowledge/`，`/api/research/rsi-knowledge/*`，9 类研报 L0–L3 入库去重、方法谱系 BFS 失效传播、产业链多跳冲击仿真与非篡改 Obsidian 批注队列），详见 [Batch A 集成复核](../.ai/reports/2026-12-31-rsi600-batch-a-integration.md)。
- 策略研究 600-Question Batch B 在 `ResearchRsi.tsx` 同一纯文字下划线子视图栏新增四项懒加载工作台与账号隔离纯标准库后端（补齐支柱 6–8 及 Q1–Q600 实时自检矩阵）：⑤ **深度投研中心**（`rsi_deep_research/`，`/api/research/rsi-deep/*`，PIT 宏观四周期与本土化投资时钟、五类行业景气模板、三表核平估值/隐含预期反推/双价格上限、重复与补充合同订单去重核查）；⑥ **组合决策中心**（`rsi_portfolio/`，`/api/research/rsi-portfolio/*`，严格 `live_execution_enabled=False` 模拟与个人只读事件账本、多层穿透风控与最优减仓方案、强反证不可变决策书及 TWR/MWR 分层人机归因）；⑦ **个人手册与独立考场**（`rsi_personal_exam/`，`/api/research/rsi-personal/*`，硬红线永不自动放宽手册、可撤销长期记忆与派生传播清理、三池防泄露独立盲评考场与三阶干跑研究流程模板库）；⑧ **600 问实时追溯总览**（`rsi_matrix/`，`/api/research/rsi-matrix/*`，实时解析 Q1–Q600 八大支柱并对各租户 SQLite 执行 `mode=ro` 自检与诚实边界披露），详见 [Batch B 集成复核](../.ai/reports/2026-12-31-rsi600-batch-b-integration.md)。
- 策略研究 Wave 11 在不新增顶层导航的前提下，于 `策略研究` 内提供三项只读/追加式演进能力：① **预测追踪账本**（`forecast_ledger.py`，`<store.root>/rsi_forecast_ledger.sqlite3` WAL 模式 + 不可变触发器，`GET/POST /api/research/research-drafts/rsi/forecasts` 与 `POST .../forecasts/{forecast_id}/settle`），记录基本面/定性预测的 Bull/Base/Bear 区间、关键假设与证据引用，核销仅追加结算记录且零分母诚实输出 `null`；② **L2/L3 研究进化中心**（`evolution_center.py`，`<store.root>/rsi_evolution_registry.sqlite3` WAL 模式，`GET .../rsi/evolution/summary`、`POST .../distill`、`POST .../components`、`PATCH .../components/{component_id}`），支持从已验证研究草稿幂等蒸馏规则/因子/模板预设/风控护栏并追踪跨项目采纳复用及 6 个月纵向研究进展；③ **L1 实盘前自检与月度观察审计包**（`prelive_readiness.py`，100% 只读，`GET /api/research/research-drafts/{draft_id}/rsi/prelive-readiness`），对 A03–A20 全部 8 项门禁执行失败关闭评估并输出确定性 JSON 与中文 Markdown 审计包（附免责声明，不构成自动实盘下单授权）。
- 安排独立复核前，真实材料的复核人须用自己的账号上传同版 PDF，并具备相应数据的读取权限。系统按文件内容比对版本，各自检查上传记录。样例的复核人须先用自己的账号保存过研究草稿。
- 模型不可用时可先查阅原页、登记逐字引文及位置。手工登记后仍须逐条核验。规则缺少字段、窗口或决策时点时，先补证再检查数据。

| 左栏页面 | 要做的事 | 何时暂停 |
|---|---|---|
| 原文证据 | 打开指定版本，逐条回看候选规则的页码和原文，核对公式、表格、脚注及引用，记录判断和理由。重开项目检查记录是否保留。 | 正文缺失、原页不符或规则含糊时保留疑问。分别看原文覆盖率与关键项人工核验率。 |
| 数据核验 | 逐期比对 DataHub 的指标、可见时间、版本和证据。 | 60 个月中若只有 42 个 PB 点和 57 个波动率点，分别缺 18 和 3 点。保留整窗，不用日后修订填补。 |
| 策略复现 | 计算前确定截止时间、容差、保留样本及独立复核人。分开复算原版、迁移版和创新版，检查第一次分歧。 | 缺输入或关键原文规则时暂停相应计算。复现一致性和投资效果分开评估。 |
| 独立复核、研究验收 | 受派复核人检查冻结版本、反例、尝试记录和样本用途。项目所有人再决定批准、暂缓、拒绝或补证，并留理由。 | 复核人参与过该次研究或独立样本已用于调参时，重新安排复核。研究批准不授予模拟权限。 |
| 账户回测 | 对照理论仓位、当时可交易的载体与个人账户流水，复算现金、持仓、费用、汇兑、分红和净值。 | 未上市、无资格、停牌等情况保留未成交原因。信号出现不等于已成交。 |
| 模拟运行 | 先冻结观察时长、必经事件、风险限制和版本，再为指定账户单独申请批准。持续记录成交、费用、结算和在途事项。 | 未批、过期、账户或版本变更时不得启动。中断后先对账，未知项查清后再单独恢复。 |
| 策略改进 | 从一次偏差出发，保留原时点、失败及成本，对照基线只改一项，独立复验后记录采用或拒绝理由。 | 新候选须重新验证，不能继承旧批准。一次回放无法证明已完成持续观察。 |

### 怎样读核验结果

原文覆盖率用逐字命中的非空白字符数除以全文非空白字符数，重叠部分只计一次。页数不明、缺页或有整页无法解析时，分母未知。有引文的页数另列，同页两处引文只计一页。每页都找到标题也不能算全文已覆盖。关键项核验率按人工确认数除以关键项总数，分母未知时不能判作全部已核。能找到引文只说明文字位置匹配，仍需核实公式符号、表格单位、脚注限制和规则含义。

数据核验支持 UTC 月末决策，最多 8 个字段、240 个月，字段数与月份数的乘积不得超过 480。超出范围时保留原要求，避免擅自缩短窗口。

当前可执行的原版策略模板包含五类（`strategy_templates.py`）：`pb_lf_60_inclusive_full`（`H00922.CSI` 近 60 个月含当期 PB 分位规则，支持可选 `reduction` 减仓幅度，默认 80% 减仓 20 个百分点、未触发保持 100%、下期执行，兼容真实券商研报 PB 分位表述）、`gf_five_dim_dividend`（广发五维度红利择时，等权聚合宏观 CPI/1Y 国债、估值 PB、资金拥挤、波动+大盘复合与价量 MFI 五个维度，支持子集与显式 `active_only_equal_weight` 并缺字段失败关闭）、`composite_score_timing`（多因子综合择时，显式定义因子权重与多/空阈值及中性仓位）、`sector_rotation_top_k`（行业轮动 Top-K，显式定义行业池、`top_k` 与最低分门槛）与 `technical_indicator_timing`（经典技术指标择时，覆盖 `mfi_14`/`rsi_14`/`macd_hist`/`ma_spread`，支持 `threshold`/`sign` 双模式与 `hold_in_band`，严格失败关闭与 6 位小数权重）。缺少关键参数、存在否定或相互矛盾时，保留证据并失败关闭，不得移植他版规则。

### 迁移和独立样本

核验原版时将「迁移目标市场」留空。真实迁移须另做一次数据核验，填写不同的目标市场，保留原版规则和窗口。复现时选择迁移版并绑定对应目标市场的快照。目标市场未绑定或缺少当期可见数据时，先补齐该市场的证据。

独立样本须避开同一账号在同一模式和市场下用于开发或调参的重叠时段，包括其他项目和旧版草稿。批准后再用这段数据调参也会影响继续运行。保留原决定，改用未参与开发的样本重新复验。

### 模拟运行和未结事项

样例的单笔委托上限默认填入 1000。依次登记信号、委托、成交和结算。委托须引用本次运行中尚未使用的获批策略信号，数量和方向须符合目标仓位。每个事件使用不同编号，同一事件重试保持编号不变。

每个 UTC 观察月用新事件编号登记一次信号。真实运行以刚结束的上一个 UTC 月为策略月，例如 4 月观察 3 月的决策。样例从获批样例窗口的末月开始，每跨一个观察月前进一期。先处理在途委托，再按获批市场、字段和窗口长度重算。上月未用的信号不能带到本月下单。

若当月信号因窗口缺数据而阻塞，先核对缺项和当时可见时间。在同一观察月内补齐合规数据后，重新提交信号并再次对账。历史事实或授权绑定改变时须重新核验。每天在最后一笔事件后对账。结束前查看「遗漏策略月」、缺少对账的天数和必经事件。错过整期不能倒填，结束后补收回执也不延长观察期，需另行批准新运行。

如果服务端缺少账户事件的凭据，连续观察在首次缺证时中断。后续对账可以核清余额，无法补回该事件的证据。本次运行不能通过持续观察或用于晋升。恢复账户核验后，结束并核清本次运行，再重新冻结条件、申请批准。

同一模拟账户有未结运行时不能再次启动。按每次运行分别核对在途事项，收到回执后登记并对账。停止、批准过期或失效后仍可处理撤单、回执、对账和结束，不能新增委托。如需同时修改研究问题，可另存为新项目，原项目的未结事项仍须处理。

## 费用和停止

原件阅读、外发和付费各有许可范围。自动提取真实 PDF 会把解析后的各页文字发给模型，须先有服务端针对当前账号、材料版本、接收方（支持 `http(s)://` 端点与白名单 CLI Harness `harness://builtin-agy`，后者对超过 4 页文档支持单次计费自动分页 `chunk_pages=1..6` 提取并跳过页眉/页脚/乱码 OCR）和模型的有效授权。页面无法自行开通。当前连接器支持明确免费或按次固定收费。启用付费能力前先明确计费上界、可用额度、预留和失败结算方法。额度未设时不得派发。外部结果未知时先核对回执，避免重复付费。

单个项目异常时在项目内停止。需要暂停当前账号的全部项目时，从左栏进入「全局急停」。保留在途回执并继续对账。恢复研究只影响选定范围，其他停止条件仍有效，模拟须逐次确认恢复。此流程不下实盘订单。

## 材料不足时

记录已完成的检查、阻塞事项、影响范围和恢复条件。取得新材料后追加复验结果，保留原结论。可以先准备独立资料或演练样例。参见[本轮材料登记](../.ai/reports/2026-12-30-rsi.md)、[Wave 2+3 工作台结构复核](../.ai/reports/2026-12-30-rsi-wave23-workbench.md)、[Wave 4 多资产与 AGY 提取结构复核](../.ai/reports/2026-12-30-rsi-wave4-phase2-agy.md)、[Wave 5 五维度红利与 M2 体验重塑复核](../.ai/reports/2026-12-30-rsi-wave5-gf-fivedim.md)、[Wave 6 M2–M5 壳层统一与可视化工作台复核](../.ai/reports/2026-12-30-rsi-wave6-m3m5-workbench.md)、[Wave 7 全五维度入湖与 M6/M7 极简视觉复核](../.ai/reports/2026-12-30-rsi-wave7-5dim-and-m6m7.md)、[Wave 8 管理员自助授权、M3 理论绩效与经典技术指标择时复核](../.ai/reports/2026-12-31-rsi-wave8-selfserve-perf-tech.md)、[Wave 9 M5 多标的横向对比、日频技术指标入湖与 M2 高速分诊复核](../.ai/reports/2026-12-31-rsi-wave9-m5-tech-m2.md)、[Wave 10 参数敏感性网格、M6 调仓提醒与广发 125 指标复核](../.ai/reports/2026-12-31-rsi-wave10-grid-m6-gf125.md)、[Wave 11 预测账本、进化中心与实盘前自检复核](../.ai/reports/2026-12-31-rsi-wave11-forecast-evolution-prelive.md)和[研究草稿接口](architecture/research-web/04-api.md#研究草稿)。
