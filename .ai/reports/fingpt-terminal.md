# FinGPT 研究问答迁移

macOS Web 功能开发，分支 `codex/fingpt-alphadesk-chat`，起点 `7907ffc5e`。范围为独立开发预览。主线、常驻 8088 和数据库均不作发布变更。

## 入口和证据

- [问答入口与流程](../../docs/research-web-ai-qa.md) 和 [数据来源](../../docs/DATA_SOURCES.md) 分开记录。新的默认入口走 AlphaDesk 固定流程，保留 DSH 选项。AlphaDesk 工作区的原始 26 项工具按业务语义映射，27 个可列出的研究配方随项目加载。配方为声明式输入和步骤，不能提交任意脚本或上游 URL。
- 用户提供的两版对照以新版首页与紧凑任务过程为验收依据。首入口、回放、引用跳转、数据源右栏、真实 DSH 问答均在浏览器中看过。2560 宽度下左栏间距实测为零。调试期间去掉了 MCP 专属工具误入 DSH 限制列表的配置，修复同步目录快照阻塞心跳，统一终端默认截止日和上海时区。
- 预览使用已配置的 MiniMax。DSH 实测文字增量、一次 ETF 查数和连续追问，技能“资料解读”在指定仅聊天后完成。AlphaDesk 普通问答实际调用术语配方、返回快照和正文。浏览器访问权限在最终构建前被拒绝，后续以组件和协议回归继续验证。真实 Agent 完整报告、最终导出样式和全部供应商未验收。
- 仍需验证 Mac 干净安装和适用的 Actions。没有安装新 Python 包，原虚拟环境缺少 Ruff、Black、isort、mypy。Windows/Linux 平台不在本机验证范围内。

## 本地验证与差异

- 通过 `scripts/dev_preview.py build-ui --json` 完成 TypeScript 检查、Vite 构建和分支预览资源同步。启用 `RWB_REQUIRE_SHELL_DIST=1` 的 `node --test` 定向运行 101 项，无跳过。覆盖实际构建的 React 组件、研究步骤、引用锚点、个人回放、搜索、工具与模型回调协议。
- 通过 `scripts/test_artifact_retention.py run --mode wip` 验证。第七、八、九批分别通过 19、9、18 个用例，存在重叠，不累加。最后一批包括真实会话路由、Node、DataHub 与模拟模型帧，覆盖三种模式连续提问、子任务超时、重复请求、落盘、删除恢复、策略和数据边界。工作树回归不代替远端候选验收。
- 27 个固定技能的默认输入共编译到 55 步注册工具请求，另有收益序列计算。423 条策略方法是按原库文档规模构造的测试目录，未计入实际接通数量。两个 iFinD 补充操作只有参数核验。没有把研究库、个人案例、对话、授权信息和依赖目录打进分支。
- 原版积分、私人网盘、外部脚本和非投研工具未沿用。保存使用会话文件，跟踪先形成工作台草稿。本地检索显示 DataHub 摘录，策略方法只读。个人精选不对其他用户发布。Word 由会话内容生成，经 python-docx 读回正文与表格。
- 扩大回归后用现有 Python 环境运行文档、架构、CI 分片、工作台和能力 UI 测试，共 406 项通过。定向 CI Python 合同两批各 19 项通过。项目约束、UI 令牌和导航、DataHub 工具文档、架构与 API 图谱、模块边界、文档健康与依赖检查已核对。本地验证不包括全量服务管理、系统集成、MCP 和跨平台测试。
- 独立工作树仅用于开发分支。没有向主线、常驻服务和其他项目同步代码，未宣称像素级终验完成。

## 问答对照补充

- 对照 AlphaDesk 任务列表、工作区和报告卡片。补上后台任务进度、分任务清单、笔记和最终稿展开、全屏阅读与导出。开发预览已从当前分支构建并重启，运行目录与服务进程归属已核对。本机采用现有用户的开发目录，不创建其他账号目录。
- 按主题准备常用工具，并向研究规划器提供当前账号本轮授权的 DataHub 工具名。未限定工具的受测配置可发现 46 项只读业务工具，原生数据库两项仍交给 DSH。每次模型请求最多声明 32 项。手选范围、账户凭据和供应商口径仍然决定实际可用性。
- 测试涵盖七个子任务、检索后只收到追问、同一快照中的多条文档和截断行。编译后 React 组件在离线 DOM 环境逐次点击工作笔记、任务清单、笔记、最终稿、参考文件、全屏和导出。前端、文档和协议回归 512 项通过，无跳过。后端定向回归 20 项通过。浏览器最终视觉对照、真实长问题同题对测和真实导出图片仍待验收。
- 可点击态使用工作台按钮与悬停样式。生成中显示实时进度并阻止下载半成品，导出处理中禁用重复操作，读取失败保留可见提示和重试入口，删除操作保留单独确认。样式和状态由组件与源代码检查覆盖，尚未复核全部真实悬停、键盘、触屏和暗色状态。

## 架构复核

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"沿用已有问答子进程、宿主工具和会话账本。按回调编号实现有界并发，未新增网络服务或模型凭据路径。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"沿用现有会话与消息路由，增加终端、引擎与配方选择字段，历史会话继续按原执行归属恢复。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"固定 DSH 通过既有认证的 session/follow 提供用户可见增量，保留准入和停止检查，无新宿主进程。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 React 外壳、设计令牌和模块导航内增加问答首入口、过程与来源分栏和纸面导出。","diagrams":[]} -->
<!-- architecture-review {"group":"files","structure":"unchanged","reason":"笔记与阶段清单保存于会话私有控制目录，DataHub 继续管理查询快照。打印不写正式报告库。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"新增只读回环研究库及项目内配方，沿用外部目录与 query_external_dataset 白名单，不增加业务取数旁路。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"仅从会话打开 Research Bot 草稿和既有自动化能力，确认、日程执行和权限模型不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"新增测试模块登记到原 Research Web 四路分片，不增加平台触发、运行器或发布工作流。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"更新映射、来源对照和自动 Python 索引。新增字段沿用原会话 API，不更改文档中心构建流程。","diagrams":[]} -->
