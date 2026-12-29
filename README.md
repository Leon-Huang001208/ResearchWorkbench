# Research Workbench

**Research Workbench（RWB）** 面向专业投研场景，提供**金融研究数据底座（DataHub）**、**多维度投研终端看板**与**标准化研究技能目录**，并通过开放桥接与 **Paperclip** 等外部编排器协同工作。

登录多用户网关后，可在「设置 → [管理中心](docs/research-web-system-impact.md)」查看个人研究跟踪异常。研究员还可通过[情报待办转主张接口](app/research_web/logic/discovery-claims.md)保存判断与来源。日程采集时间见 [DataHub](docs/research-web-datahub.md)，测试中断恢复见[临时产物留存](docs/research-web-storage-retention.md)。

工作台通过 DataHub 获取并记录业务数据。FinGPT 提供内置研究问答，Paperclip 等外部编排器仍可独立使用。Claw 保留既有兼容入口。

## 核心模块概览

左侧导航有 11 个工作区。左栏和顶栏都可打开设置，登录后左栏还会显示账号入口。没有指定页面且未设置首页时，默认打开「市场」。若首次启动需要连接数据桥，会先打开数据源设置。将「今日」设为首页后，从空白入口启动会打开「今日」。

| 导航 | 职责 | 核心能力 |
| --- | --- | --- |
| **[FinGPT](docs/research-web-ai-qa.md)** | 研究问答与项目 | 从「研究项目」按编号继续已保存的研究草稿。快速问答、研究模式和 Agent，可按子任务展开工作笔记、按引用核对原始资料，支持技能草稿恢复、个人回放与报告导出。新会话默认使用 AlphaDesk 流程，可选 DSH。 |
| **[今日](docs/research-web-ui.md)** | 今日总览 | 查看重要风险、关键变化和等我决定的事项，从「继续工作」新建或续接研究草稿。 |
| **市场** | 全市场综合总览 | A 股 / 美股 / 港股核心指数行情、沪深北行情表、板块与资金流向、财经日历与事件时间线 |
| **资产** | 个股/ETF/指数/基金终端 | 分时与多周期 K 线（支持形态与择时图层开关）、个股 7 维共振研判面板、财务/资金/股东/公告专题与个人研究档案。港美股支持搜索、自选、F5 不复权日线与 F9 财务资料，按来源授权显示。[港美指数覆盖与缺口](docs/overseas-indices.md) |
| **情报** | 资讯与事件发现 | 今日发现、机会与风险信号、主题检索、产业图谱（公司业务归属示例）、事件时间线及外部只读资讯接入 |
| **逻辑** | 逻辑与指标看板 | Living Thesis 逻辑推演与情景沙盒（乐观/基准/悲观概率权重与核心指标追踪）及 11 套内置研究框架 |
| **策略** | 量化与策略验证 | ETF 工程模拟回放、卖出规则验证、事件研究、策略方法论与六维评分验证 |
| **报告** | 报告生产与审阅 | 从「本机报告」查看本地研报版本，按权限访问固定报告、报告库、模板库与[交付版本登记](docs/delivery-versions.md) |
| **成果** | [成果交付中心](docs/delivery-center.md) | 按任务或单件查找成果，核对缺件并返回原会话或报告运行 |
| **专题** | 专题研究看板 | 研究框架与离线历史快照 |
| **能力** | 研究所与能力目录 | 5 总量 + 6 产业 + 公共研究底座 + 33 位买方大师视角（85 项内置 Skill）及 DataHub 业务工具目录 |

### 设置中心

设置页面采用分组式侧栏（带内置搜索）与居中单栏卡片布局，涵盖：
- **通用**：外观与主题同步、项目文档中心入口、已授权应用管理（`/mcp/applications` 亦可从账号页访问）、发现追踪状态。
- **连接与数据**：**数据源**（专业数据源、API、研究仓与知识库）、**渠道与偏好**（外发交付渠道与资产图表默认偏好）、**本机集成**、**热点与事件**。
- **运行时与协作**：**模型服务**（与 Paperclip 外部编排器及底层运行时的只读状态映射，不在 RWB 中重复配置 Agent）、**运行与用量**。
- **项目**：**研发进展**（单一入口，页内提供「进展概览 / 更新日志」Tab 切换）。

### DataHub 与外部协作

- **DataHub**：进程内统一数据目录、十域 48 项规范业务工具、Provider 适配与只读快照层；严格区分“已登记 / 已配置 / 依赖就绪 / 当前可调用”，商业凭据或原生依赖缺失时保持 fail-closed。
- **Paperclip 悬浮桥接**：页面右下角提供全局悬浮桥接窗，自动捕获当前页面与标的上下文，按 5+6 研究所分组向 Paperclip / Webhook 派单或一键复制结构化任务单。
- **私网只读 MCP**：支持显式授权外部客户端访问 `rwb.read` 与 `rwb.data.query`；用户可在账号页或「通用」设置进入 `/mcp/applications` 随时撤销单个应用授权。

## 快速安装与启动

默认无参数启动使用 **Native** 运行时；也可显式选择 **Docker** 运行时（切换运行时若已有在运行实例，可加 `--stop-current`）：

- Native：需要本机可用的 Python / Node 运行时，自动建立项目隔离环境。
- Docker：需要 Docker Desktop（或兼容容器运行时），无需宿主 Python/Node。

### Native 模式（默认）

```bash
./setup-web.sh --runtime native
./rwb web start
./rwb web doctor --json
```

```bat
setup-web.cmd --runtime native
rwb.cmd web start
rwb.cmd web doctor --json
```

### Docker 模式（可选）

```bash
./setup-web.sh --runtime docker --stop-current
```

```bat
setup-web.cmd --runtime docker --stop-current
```

跨平台 Python 入口：`python scripts/setup_web.py`。完整安装前提、固定制品、私网多用户模式与 macOS 常驻部署说明见 [Research Web 一键本地安装](docs/research-web-installation.md)。

## 项目文档与架构入口

- [文档门户](docs/README.md)：按入门、架构、开发、运维与参考组织的完整文档索引。
- [Research Web 当前架构](docs/architecture/research-web/README.md)：系统边界、数据流与模块职责权威说明。
- [前端界面与交互说明](docs/research-web-ui.md)：导航结构、设置中心、工作区与外部桥接规范。
- [DataHub 数据源与业务工具](docs/research-web-datahub.md) · [能力包与研究所目录](docs/research-web-capabilities.md)。
- **Web 端项目文档中心**：启动服务后可在「设置 → 通用 → 项目文档」直接打开离线文档中心（`/api/research/documentation/index.html`）。

## 平台交付与验收说明

- macOS（Mac mini）负责功能开发、macOS 本地验收、Mac mini 常驻部署与 GitHub `macos-15` / 通用 CI。
- Windows 与 Linux 平台适配、真机验收及同平台 CI 由对应真机独立执行；已验证支持范围以 [平台支持矩阵](docs/research-web-platform-support.md) 为准。

## 许可证与社区

- 本项目自有且有权授权的材料采用 [ResearchWorkbench Source Available License 1.0](LICENSE.md)；第三方组件与边界声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 参与贡献或报告安全问题请参见 [CONTRIBUTING.md](CONTRIBUTING.md)、[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)、[CLA.md](CLA.md) 与 [SECURITY.md](SECURITY.md)。
