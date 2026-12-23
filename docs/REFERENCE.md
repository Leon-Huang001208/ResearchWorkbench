# Research Workbench 参考入口

Web CLI 与安装器的内部端口类型说明见 [CLI 模块](modules/app_cli.md) 与
[脚本模块](modules/scripts.md)；公开命令和运行时安全合同不因 Python 质量整理而改变。

本页是现役参考资料的导航，不复制完整 CLI、路由、Python 符号或目录树。旧版 2982 行手册保存在 [历史参考手册](archive/legacy/reference-manual.md)，只能用于维护兼容平台。

## 当前 CLI

macOS 安装器与 `rwb web start/restart` 支持 `--web-port`，Native另支持 `--runtime-port`；
未显式指定时读取实际端点记录并可安全避让。地址以 `web status --json` 为准，完整限制与
尚未完成的停止Docker容器换绑定分支见[安装说明](research-web-installation.md)。

缺账本的既有数据根仍核验旧默认监听；其他 checkout 不证明不同数据根，未知产品写者
拒绝，显式新端口不会绕过该边界。真正 fresh 根的创建身份由当前持锁启动证明。

安装后的权威入口由 `pyproject.toml` 的 `rwb = research_workbench_entrypoint:main` 和 `app/cli/main.py` 注册：

```bash
./rwb --help
./rwb web --help
./rwb web doctor --json
./rwb runtime status --json
./rwb web status --json
./rwb data domains --json
./rwb data tools --domain stock_data --status available --json
```

Windows 使用 `rwb.cmd`。`runtime status|use` 管理安装后的 Native/Docker 选择；`web start|status|restart|stop|doctor|logs|tabbit-status`、`data domains|tools|describe|run|catalog` 与 `migrate-research-data`、`migrate-report-projects` 属于当前入口。`rwb data` 在进程内复用与 HTTP API、MCP 及内部 DSH Agent 一致的 10 域 48 工具 DataHub 契约（旧 `core.connectors` 的 `rwb data list|ingest|backfill|validate|status|file|schedule|workers` 已从该命令组下线）。Native `web status --json` 仅输出服务的安全状态投影，不含日志路径；Docker 状态还需核对安装身份、镜像与健康。`web doctor --json` 保留完整安装诊断。公开安装入口、默认 Native、Docker 的 `--repair`／`--no-start` 边界以[安装说明](research-web-installation.md)为准；其他按需加载的命令在帮助中明确标记为历史兼容命令。

查询港美股日线时，`./rwb data run get_stock_kline --json` 可从 `execution_attempts` 核对实际切源顺序，从 `actual_range` 核对快照覆盖的起止日。参数和候选来源说明见 [CLI 模块](modules/app_cli.md)。

受管 Git 维护入口另见 [Agent 工作流](AGENT_WORKFLOW.md)：交付 `status` 可执行合并及
自动收尾；显式 `--defer-cleanup` 仅延后最后收尾，不是只读查询，也不代表清理已完成。

## Research Web API

- 默认接口入口：`http://127.0.0.1:8088/api/research/`，实际Web端口由状态命令报告。
- 人工语义合同：[接口清单](architecture/research-web/04-api.md)。
- 机器清单：`architecture/research-web/architecture-map.json` 的 `apis`。
- 浏览器 Atlas：设置 → 架构文档 → API Atlas，或 `/api/research/documentation/api-atlas.html`。

新增、删除或改名路由时必须同时更新源码、机器清单、接口文档和负向测试；不能手工维护另一份完整路由表。

## Research Web 专项参考

- [离线评测与结果解释](research-evaluation.md)
- [旧资料用途与链接预检](modules/app_cli.md)

- [DataHub](research-web-datahub.md)
- [能力与版本](research-web-capabilities.md)
- [文件交付](research-web-delivery.md)
- [Tabbit](research-web-tabbit.md)
- [脚本沙箱](research-web-sandbox.md)
- [运行与用量](research-web-operations.md)
- [研究框架](architecture/research-web/08-research-frameworks.md)
- [统一集成协调器](architecture/research-web/09-integration-coordinator.md)
- [金融、经济、量化与 AI 投研个人百科](finance-encyclopedia/README.md)（`current`，面向个人系统学习与日常查阅，含 6 大板块 26 篇 6 段体词条与零依赖离线检索站 `finance-encyclopedia/reader.html`）

## 兼容平台

旧 `app/api`（已移除旧 Web UI 静态/模板路由，保留 `/health`、`/_version` 与 `/api/*`）、数据库、Connector、Signal Lab 和报告系统仍有实际源码；历史 `app/web/` 与桌面端打包资产已于 2026-12-03 在 Phase 4 整体退役。维护在役兼容后端区域时从 [Development Map](DEVELOPMENT_MAP.md) 找到对应 `docs/modules/`、`DATA_STORAGE.md` 或 [旧数据源入口](DATA_SOURCES.md)，不要把旧端口、命令或数据要求写回 Research Web 入门文档。

## 生成索引

[Python 文件索引](generated/py_file_index.md) 由 `scripts/generate_py_file_index.py` 生成，适合查找类、函数和导入；它不是架构说明，也不得手工编辑。

AlphaDesk AI 问答通过 Research Web 会话 API 与 Node 24 前端构建接入。公开安装、旧入口和切换条件见[问答合同](research-web-ai-qa.md)。
旧版 FinGPT 退役状态、私网问答链接和切换期间的请求行为见 [FinGPT API](modules/app_api.md#fingpt-api)。

## WorkDisk 本地数据存储与 `rwb local-data`（2026-12-02）

- [WorkDisk 本地存储合同](research-web-local-data-store.md)：WorkDisk 物理校验、分区 SQLite 布局、DataHub/MarketService 读取优先级、PIT/TTL 语义与 HTTP 管理接口。
- [WorkDisk 容量估算](research-web-storage-estimation.md)：1y/5y/10y 全量与轻量化存储空间估算表。
- CLI 命令组 `rwb local-data`（`estimate` / `init` / `sync` / `import-cache` / `backfill` / `gaps` / `status` / `read`）注册于 `app/cli/main.py`（`app/cli/commands/local_data.py`）。
