# 外部 Harness 直接修改报告草稿

2026-12-19，Mac mini，RWB Web 功能开发。作者选中已保存的段落，选择个人 MCP 连接或同步 Webhook，输入要求后直接改稿。报告期次保留原稿、改稿版本和任务 ID。正式审阅、定稿沿用期次流程。

## 实测

- 在独立工作树执行共享 Python 的 `scripts/dev_preview.py build-ui --json` 和 `restart --no-build-ui`。Chrome 加载 18088，读写仅指向独立报告服务，个人连接使用临时账户。首次夹具使用带符号链接的路径被账号库拒绝，改用解析后的真实路径。历史续做先打开 Excel 的问题已修正，重开优先定位待改文件和正文。
- 取华安 ETF 周报第 6 版及 2026 年 7 月 12 日历史稿副本，定稿后创建下一期。选择 A 股回顾第 2 段，刷新后通过隔离网关的 MCP 两个工具取稿、写回，页面自动显示修改。初版浏览器直连受站点同源策略限制，改由服务端连接项目 Webhook。跨端口回环测试仅收到回执时撤销任务，等待中撤销后迟到结果返回 409，正常返回匹配 ID 和正文后保存。再次重开和定稿下载，26,872 个对象仅目标段落改变，15 处数字顺序相同，3 张原生图表仍在，上期文件逐字节一致。三版摘要前缀依次为 `cff424db19e0`、`e69da36f8f25`、`2f8e3554ab71`。
- 第二个期次验证并发修改。网页仅改段落加粗，另一个客户端修改标题后把该段交给 Agent。旧版在 Agent 写回时跳过再次核对，旧正文可能覆盖新稿。修复后任务完成或撤销时按网页修改的原版本核对。Chrome 点击「合并到草稿」并保存，重开后核对标题、改写正文和加粗属性均保留。
- 按评审意见绑定 MCP 取稿与回传到网关核验的连接。在本机回环校验请求来源和内部连接头。普通网页会话、缺少连接、错配连接与浏览器请求均拒绝。取消期次后旧窗口的保存和送审均返回 409。刷新后点「继续发送」成功处理待发 Webhook。新增全角负号回归，`－2.5%` 丢失负号时拒绝写回。模拟 Webhook 超时后，服务端结束对应任务，保留原版本。首次 Chrome 回归发现浏览器中止信号被当作服务端错误，已将主动中止交给撤销流程。Ruff、Black、isort 和解析依赖的 mypy 检查覆盖更新后的代码。
- `scripts/test_artifact_retention.py run --mode wip` 九项通过，覆盖取消整个期次后领取下一项任务、Webhook 等待中撤销、授权、目标限定、数字、撤销、过期版本、重复写入和审阅。六个报告相关 Node 测试文件 54 项通过，独立工作树缺少本地 node_modules，跳过一项模拟投资源码测试，已执行构建产物测试。Ruff 首次报告 4 处测试字典写法，修正后通过。mypy 跳过导入时无法识别原有数据类，使用 `--follow-imports=silent` 解析依赖后四个源码文件通过。首个候选入站 MCP 第九批超出 512 MiB 临时根预算，执行器记录失败并回收，后续拆小批次。
- 已核对 Web 依赖清单、锁、安装入口、文档和 Bootstrap。新增四个报告接口，使用现有 Python 与浏览器能力。说明见[报告编辑器](../../docs/research-web-ui.md#报告工作台和期次编辑)和[外部改稿](../../docs/research-web-mcp-facade.md#报告局部改稿)。

外部改写采用受控测试文本。日常 Agent 实例和正式 Webhook 联调、当期 Wind 重算、Windows 与 Linux 原生验证均为 NOT_RUN。18088 模拟账户可使用同步 Webhook，个人 MCP 路径需启用真实多用户网关。代码合并和 CI 以受管交付记录为准。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"复用报告三栏编辑器、现有连接面板和稿件历史展示任务与结果。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"局部任务在既有编辑期次目录锁和修订记录中完成，使用原 Office 对象编辑和归档。","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"既有个人 Harness 网关按主管理员身份及已指定的连接限定局部任务，工具调用仍转发到本人后端。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"沿现有报告路由增加指派、撤销、读取和写回操作，使用相同的主管理员边界。","diagrams":[]} -->
