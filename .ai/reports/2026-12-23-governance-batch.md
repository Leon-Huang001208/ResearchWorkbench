# 管理中心、日程采集、情报主张和测试中断恢复

macOS 功能集成，四成员为 `9cbb4ad25`、`e0fdf2a70`、`c0b7d2412` 和 `f1040f4bb`。按共同基线与工作区核对，未同步的主线提交不计入本批。实现和对应测试见[开发地图](../../docs/DEVELOPMENT_MAP.md)。

## 影响与验收边界

- 登录用户可从顶栏或设置进入管理中心。网关直接挂载路由，读前读后复核账号。租户只返回当前已授权且定义快照匹配的个人跟踪记录。个人投影无报告、责任人、执行或重试权限。
- 日程保留每个成功来源的原文摘要、采集与解析时点。空页和截断不能证明覆盖完整。情报待办写入沿用现有 Logic 表和账号归档，关联失败可用原请求重试，无自动外发。测试中断恢复须核验真实退出码、任务锁、进程组、目录身份和输出摘要，清理后仍保留失败。
- `node --test` 执行管理中心、路由和设置测试 23 项，`RWB_REQUIRE_SHELL_DIST=1 node --test` 执行设置与壳层回归 40 项，均通过。`node scripts/check_ui_tokens.mjs` 通过。首次构建期间源文件变化导致壳层 503，重新 `build-ui` 并切换 18088 后健康检查通过。预览服务不含网关，个人影响返回 404，页面展示不可用。
- 隔离 Chrome 通过真实登录表单访问本地网关与精简的 HTTP 租户。采用临时账号、合成跟踪运行和测试租户池。管理员与普通账号均收到 200、`no-store` 和唯一获准记录，旧快照不可见，仅管理员有技术字段。撤销跟踪后刷新为空。强制改密后两类账号均返回 403 并清空页面，普通账号停用后同会话 API 返回 401。401 只验证接口。直接挂载后复测的请求登记与释放分别为 7/7 和 6/6。
- 网关受管 WIP 早期批次曾出现 503 和返回空列表的失败，`impact5` 六项通过。隔离浏览器早期因弹窗遮挡或持续请求等待超时，改用设置菜单和目标请求验收。中途导航曾触发代理断连日志。管理员诊断仅用离线响应验证界面。未验证真实诊断服务、完整 DSH、供应商、生产账号、部署、其他平台或最终候选 CI。

## 中国日历聚合复核

受管 WIP `calendarred` 三项失败，分别复现来源失败仍报分页完整、首个观测时间覆盖较晚采集、超限截断仍报完成。`calendargreen` 同三项和两项相邻官方日程回归共五项通过，两个临时根均已回收，失败批次保留失败结果。测试使用本地模拟响应。聚合按时区换算后取最晚成功采集时间，无时区来源不生成凭证。全部失败返回 `failed` 和空时点。截断返回 `partial` 并单列 `row_limit`，不污染失败来源列表。

## 本机 WIP 检查

`impact6` 通过 `python scripts/test_artifact_retention.py run --mode wip` 执行网关与投影 6 项、情报主张 2 项、手册锚点 1 项，9 项通过，临时根已回收。主张接口在本工作树的公开 OpenAPI 中增加 1 项，手册共 636 项。网关与内部接口单列在架构清单。

`node scripts/plan_verification.mjs` 按 158 个路径选择 L4，含 115 个生成页面。最初架构检查未识别间接挂载，改为网关直接挂载，补齐三个接口、文档映射和 Python 索引后项目约束、架构检查、文档治理、图册与索引一致性均通过。Black 调整手册测试换行后，18 个 Python 文件 Black、Ruff、isort 均通过。Router 的六个 Node 测试文件初次有三项找不到项目解释器，指定受管 `RWB_TEST_PYTHON` 后 296 项通过，无跳过。

本轮未执行 Router 的整组 inbound MCP、WeKnora、协议 Python 回归，仍有未分类路径。主线合入后须重新生成合并版本的手册和索引，按最终候选核对测试与 CI。本记录仅覆盖工作区。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"设置和顶栏复用同一页面账号与设置路由，技术诊断仅由管理员主动展开，未新增前端服务。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"主张写入沿用账号写锁和现有 Logic 表，由当前用户显式发起，保留原有研究运行边界。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"内部快照由已运行租户在跟踪定义授权内读取，不启用通用调度器或新增执行通道。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"个人影响经原多用户网关和租户池读取，继续由网关校验会话并复核角色，无新进程或跨账号存储。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"原日历适配器在既有快照元数据中按来源保存采集及解析时点，数据源、调度和持久层保持原有职责。","diagrams":[]} -->

## 评测与迁移预检

本机离线评测 10 项和迁移模块 WIP 14 项通过，未运行真实迁移。首次短基线填写错误导致检查未启动，改用 Git 共同基线后发现文档归属缺项，已补索引和架构映射。

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"预检只在原有 CLI 子命令中读取本地清单并输出结果，不增加后台进程、服务接口或运行时依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"files","structure":"unchanged","reason":"迁移模块按清单读取普通文件并核对摘要，结果只输出到控制台，原有文件复制和归档流程保持独立。","diagrams":[]} -->

迁移重试曾放行目标等长改写。补齐清单和目标复核后，迁移模块 WIP 27 项通过，追加 CLI 合成样本验证 1 项通过。目标改写时命令拒绝归档，源目录内容未变。未触及真实数据。
