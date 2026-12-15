# 历史研究回放 · 第三批验收记录

本批从 `e4cc91a98a89ed2203f88986978123acddec294b` 独立开始，范围为 macOS 本机开发和适用的 GitHub 检查。测试使用可重建的 SQLite、知识卡和合成账户。一次测试隔离缺陷可能使合成只读请求尝试访问本机端口，见下文。未执行厂商查询、调用外部模型、迁移数据或变更常驻服务。

## 改动前复现

基线相关回归 16 项通过，用时 14.265 秒。下列新增场景由隔离探针复现，原测试通过未覆盖这些差异。

### 3A · 实际读库

合成用户甲为主管理员、乙为普通用户。Web 经网关转发至 ASGI 指挥舱 `/api/research/pit-cockpit/overview`，MCP 以本人令牌调用 `/mcp/harness` 的 `rwb_pit_allocate`。以库内市场状态标记和 `sqlite3.connect` 事件交叉核对。同挂载探针中两人结果一致，耗时 0.482 秒。该基线无法证明真实租户子进程的挂载与网关一致。

| 可见库或配置 | Web 标记 / 打开次数 | MCP 标记 / 打开次数 |
| --- | --- | --- |
| 只有仓库本地 L2 | L2 / 1 | `pit_lake_not_found` / 0 |
| 只有默认 D1，或 D1 和 L2 同时存在 | D1 / 1 | D1 / 2 |
| 首选变量为 L2、次选为 D1，或任一变量单配 L2 | L2 / 1 | L2 / 2 |
| 无库，或显式指定缺失库 | 无 / 0 | 无 / 0 |

实际打开均为只读。无库和显式无效时两个入口都曾暴露绝对路径。单独的非主租户模拟在显式指定 D1 时也读到了 D1。网关直接读库不能保证与本人的后端授权一致。

在另一组持临时主存储锁的 `RuntimePool(service_only=True)` 实际进程探针中，两种账户的冷、热 Web overview 和外部 internal 请求均为 403，MCP 却均为 200，在网关各打开 L2 两次，冷态甚至无需租户进程。用时 14.072 秒，两个实例正常关闭。受限租户没有明确的 PIT 数据授权，修复目标为两入口一致拒绝，不以管理员角色或工具列举结果推断数据权限。

### 3B · 财报截止时刻

按 `financial_records_pit` 现有建表语句创建临时库，同一报告期的利润分别为 100 和 80。上海时间 4 月 20 日 18:00 与 5 月 8 日 12:00 披露，来源同步，本人分别于 4 月 21 日 09:00 与 5 月 8 日 14:00 收到。旧 `UnifiedStoreAdapter.read_pit_financials` 只比较日期，且没有个人接收视角。

| 截止时刻（上海） | 旧查询利润 / 记录数 | 公众预期 | 本人预期 |
| --- | --- | --- | --- |
| 4 月 20 日 15:00 | 100 / 1 | 无 | 无 |
| 4 月 20 日 19:00 | 100 / 1 | 100 | 无 |
| 4 月 21 日 10:00 | 100 / 1 | 100 | 100 |
| 5 月 8 日 13:00 | 80 / 2 | 80 | 100 |
| 5 月 8 日 14:30 | 80 / 2 | 80 | 80 |

现有主键同时包含证券、报告期、报告类型、指标和 `available_at`，无法区分这些字段完全相同的两条修订。存量披露日期不能证明本人接收时刻。若历史版本已被覆盖，需另行取得获准的原始版本与时间证据，核实冲突键和归属后再单列回填方案。本批不迁移、不从当前值推断历史。

### 3C · 同名数值与公式

隔离 SQLite 取 4 月 21 日的 `build_pit_factor_panel_from_lake` 与当天 10:00 的 `read_pit_financials`。前者由因子评估和策略挖掘使用，后者由报告与投资大师使用。基线两者均读 `roe_avg`，并未从归母利润和权益计算滚动 ROE。

| 输入 `unit_scale` / `roe_avg` | 旧因子原值 | 旧报告数值（%） |
| --- | ---: | ---: |
| `ratio` / 0.12 | 0.12 | 12 |
| `pct` / 12 | 12 | 12 |
| `yuan` / 0.12 | 0.12 | 0.12 |
| 缺值 | NaN | 无 |

另在同一份合成表使用 `available_at=2026-04-20T18:00:00+08:00`、`roe_avg=0.12`。执行 `build_pit_factor_panel_from_lake(db, frequency='daily', start_date='2026-02-01', use_duckdb_parquet=False)`，带时区披露时间与无时区交易日执行 `merge_asof` 时抛出 `MergeError`，退出码 1。

迁入记录中的金额单位可能与披露比例共用一行。独立计算夹具使用四季归母利润 12、期初权益 80、期末权益 120，预期 12 / ((80 + 120) / 2) = 0.12，即 12%。这组输入独立于 3B 的利润修订。

### 3D · 原观点漂移

对 `600001.SH` 调用 `generate_report_skill('earnings-comment', …, as_of='2026-04-21T10:00:00+08:00')`。先用 4 月 21 日 09:00 的 `original` 卡重建索引，再用同一 ID 的 5 月 8 日 14:00 `revised` 卡重建。相同截止时刻的 `wiki_refs` 从 `original` 变为 `revised`。旧路径读取当前知识，没有独立的历史重开核验入口。只有当前文件且旧正文丢失时，无法通过时间筛选恢复原文。

## 结构核对

静态接口清单新增后端内部 POST，公开 OpenAPI 不增加调用项。图 15 描述的工具到本人运行池关系继续适用。此次把 Harness 的 PIT 调用收回到同一边界，图中的 OAuth 授权不能解释成个人令牌获得额外权限。报告重新核验由宿主提供原文和现有授权存储，不引入新的持久服务。

<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"沿用图十五工具到本人后端的既有读取关系，内部 PIT 调用不增加公开 OAuth 范围或运行节点。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在原 Web 进程挂载固定内部读取并共享选库函数，端点已登记，服务与持久化边界保持原状。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"复用本人运行池和租户认证通道，受限身份继续拒绝读取，未引入独立进程或共享授权。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"财报与观点按原有适配器读取，历史核验为库函数，沿用现有来源和技能调用关系。","diagrams":[]} -->

## 集成预验与修补记录

- `2a936da8` 的财报、因子和报告三组回归 6 + 3 + 4 项全部通过，耗时 9.911 秒。独立合成脚本 `replay.py final` 用时 0.601 秒。22 次对照含 UTC 等值与逆序截止时刻，公众和来源利润依次为空、100、100、80、80，本人为空、空、100、100、80。独立 ROE 夹具两路均为 0.12 和 12%。另一组使用 100 与 80 的报告夹具得到 1.0 与 0.8，原观点与新观点分离。
- 复核发现旧期净利会被新期或预告错标，迟到的旧卡能替换新版，单侧显式目录可能误配默认另一侧。修后按实报期绑定净利，年度每股收益和股息独立标期。按修改时刻排序已可见知识，同刻冲突留空。S12 决策模式须显式指定两个授权来源，原有缺口重开标为 `partial`。`9d0518af` 财报及报告 7 + 6 项全部通过，耗时 10.363 秒，组合脚本 0.634 秒，删除原卡、篡改、旧格式与撤权均按预期处理，撤权未连接 SQLite。
- 离线引擎作者使用已有环境中的 DuckDB 2.0.1、pandas 3.1.2 读取隔离 Parquet 和同源 SQLite。日频 `horizon_days=1`，4 月 20 日至 28 日的 V2、V3 和 SQLite 披露小数同为 `[空, .12, .012, .012, .15, .15, .15, .15, .2]`。该检查单独执行，常规 CI 未覆盖 DuckDB。
- `15038312` 预验暂停。测试给 `create_gateway` 配置的模拟 `upstream` 只覆盖 Web，`Facade` 自建另一 HTTP 客户端。指向合成绑定的请求可能尝试访问本机 `127.0.0.1:8088`，返回 `data_query_unavailable`，未收到主库数据。仅凭此响应无法判定是否实际连接。未为判定影响探测目标服务，暂停相关测试并要求显式隔离两个客户端。
- 离线核对 `15038312-lake-0` 用时 62.640 秒，20 项中 4 项失败，退出码 1，临时根按失败批次回收。三项 Harness 与一项 F9 回归共记录 10 次合成 `.local` 主机的 HTTPError，无法从日志判定是否完成解析或抵达。另有两次独立合成探针未进入预期模拟后端。请求使用合成账户、工具参数、Origin 和测试键，未转发个人令牌、Cookie 或真实凭据。这里只记录已知事实，不将这批结果作为权限验收。

### 复现示例

`9d0518af0cbb365fde0c6f62ab01383e8ab6c8dc` 的 `9d0518af-bd-0` 批次实际使用下列入口，完整批次逐个传入 13 个 `--node-id`。此处只列两个用例，复跑时指定当前干净候选、隔离解释器、临时根父目录、新批次及新回执。不要并发运行其他 pytest 批次。

```sh
"$RWB_TEST_PYTHON" scripts/test_artifact_retention.py run \
  --parent "$ROOTS" --receipt "$RECEIPT" --task-id rwb-history-replay-20261215 \
  --candidate "$C" --batch-id "$BATCH" --python "$RWB_TEST_PYTHON" \
  --node-id tests/research_web/test_phase4_skills_frameworks_audit.py::test_financial_history_visibility_and_repeated_cutoffs \
  --node-id tests/research_web/test_track_c_p2_skills_frameworks_models.py::test_earnings_replay_retains_versions_and_rechecks_access
```

### 3A 隔离修复后的重测

`f91e2d7304482dccd14a6737be908545ab682765` 在五个 Harness 节点显式给独立客户端注入 ASGI 或 Mock，并在这五项和指挥舱 ASGI 测试中用 `pit_offline` 拒绝真实 HTTP、解析与 socket 连接。独立复核隔离措施后重跑原 20 项和补充 4 项，耗时 12.906 和 31.715 秒，24 项均通过，零跳过，回执及 JUnit 校验通过，临时根按成功批次回收。

- `tenant_offline.py` 执行 12 组场景，0.923 秒，网络尝试 0。主绑定八组中 Web、Harness 与 F9 使用同一预期库或均未开库。只有本地 L2 时三者均可读 L2，默认 D1 与 L2 同时存在时均选 D1，显式错误不回落。普通租户私库 P3 默认与显式路径均可读，外库、库链接拒绝且未打开。外部 internal 返回 403。
- `pool_guarded.py final` 用时 16.511 秒。合成主账户及普通账户各使用真实临时受限进程。冷态 MCP 返回 `runtime_not_running`，未拉起后端。热态拒绝嵌入研究。Web、F9 和外部 internal 均为 403，网关打开数据库和 MCP 发起后端请求的次数均为零，临时进程均已回收。

## 交付前核对

| 项目 | 实现与复现测试 | 本机预验 |
| --- | --- | --- |
| 3A | `pit_lake.py`、指挥舱、租户策略、Harness 与 `pit_routes.py`。覆盖 `test_mcp_harness_pit_tools.py`、`test_multiuser_resident.py`、`test_multiuser_runtime.py`、`test_v2_lake_dq_and_readthrough.py`、`test_v3_pit_cockpit_ui.py` | 修补后通过。旧失败保留，真实部署未验 |
| 3B | `core/financial_history.py`、研究技能适配器与 `test_phase4_skills_frameworks_audit.py` 中 `financial_history` 用例 | 合成时点、修订冲突及缺口通过。存量覆盖不可逆 |
| 3C | `core/roe_history.py`、因子引擎与 `factor_catalog_v3.py`。`test_v2_track_d_quant_and_frameworks.py` 中 `roe` 用例 | 两路已知答案及历史版本对照通过，存量缺少具名归母数据时不可复算 |
| 3D | 报告、知识和相关研究技能。`test_track_c_p2_skills_frameworks_models.py` 中 `earnings_replay`、`wiki_history`、`v2_3_3` 和 `v2_3_2b` 用例 | 合成授权宿主通过。没有新增持久报告服务，旧正文丢失仍不可核验 |

使用说明见[历史研究回放](../../docs/research-web-history-replay.md)，许可边界见[入站 MCP](../../docs/research-web-mcp-facade.md)，依赖见[安装说明](../../docs/research-web-installation.md)。Web 使用原有 `app` 与 `core` 包，已核对依赖清单、锁文件、安装脚本和 Bootstrap 工作流，未增依赖。内部路由不计入公开 OpenAPI，静态接口索引共 608 个声明、604 个唯一操作。

独立评审已检查 `e4cc91a9` 至 `f91e2d73` 的 44 文件。完整路径清单可用 `git diff --name-only e4cc91a98a89ed2203f88986978123acddec294b HEAD` 核对。完整验证选择为全量 Web 和 JS，四个 Python 分片 108、104、104、105，共 421 个唯一选择器；选择清单不代表测试已经执行。正式候选、最终独评、PR 和 CI 以同任务受管交付回执为准。以上本地预验未覆盖 Windows/Linux、正式环境或上线。

### 首次正式候选的增量类型修正

`20d885f564acf7950926d0aba237338c7256872b` 与基线对照 `python -m mypy --explicit-package-bases --cache-dir=/dev/null`。基线 13 个已有生产文件连同导入链报 43 个文件 367 错，该候选 18 个生产文件连同导入链报 44 个文件 368 错，唯一新增为 `core/financial_history.py` 将可能缺失的时间传给字符串参数。已在转换前校验类型。使用既有 DDL 的内存探针覆盖来源和接收时间的缺键、空值、数字、对象、无效字符串与正常值共 12 项，缺证据仍报 `incomplete_financial_evidence`。功能树 `43deace3` 单文件 mypy 通过，18 文件复测用时约 9 秒，仍报 43 个文件 367 错、退出码 1，未将存量错误记为通过。新候选需重新绑定独立评审与验收。
