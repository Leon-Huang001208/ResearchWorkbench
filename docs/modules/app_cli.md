# Module: app/cli

## Responsibility

`app/cli` provides command-line access to Research Workbench workflows. It wraps service calls into user-facing commands.

---

## Design Rules

- Commands should be discoverable with `--help`
- Use consistent flag naming conventions
- Provide sensible defaults for optional parameters
- Output should be human-readable by default
- Add machine-readable output formats when needed
- Add or update tests when command behavior changes

---

## Files

### `app/cli/main.py`

Purpose:
- Main CLI entry point
- Registers all subcommands
- Sets up logging and configuration

#### 重试数据迁移

普通迁移和不带 `--audit-manifest` 的 `--dry-run` 遇到已有目标时，会核对清单中的文件数量、总字节数、内容摘要、逐文件记录，并重新读取迁移范围内的目标文件。只有这些内容都与源目录一致，才返回 `already_migrated`。若文件丢失、被改写或新增了回执，保留两端数据，先核对差异。此时命令会中止，不会继续归档源目录。

#### 旧材料与链接只读预检

`./rwb migrate-research-data --source ./old --dry-run --audit-manifest ./audit.json` 只检查操作员已获准读取的本地副本。必须显式指定源目录，禁止同时传 `--archive-source`。Click 解析路径参数时可能对 `--target` 做 `stat`，预检不会枚举或读取目标内容，也不修改旧编号、原文或权限。该模式忽略 `--log-file`，仅向控制台记录事件。清单示例中没有原件，四种用途都会报告缺口。

```json
{
  "cutoff": "2020-05-02T00:00:00Z",
  "records": [{"author":"研究员", "written_on":"2020-05-01"}],
  "mappings": [{
    "key":{"account":"a","workspace":"w","object_type":"security","source":"old","legacy_id":"42"},
    "target":{"account":"a","workspace":"w","object_type":"security","stable_id":"s-001"}
  }],
  "links": [{"key":{"account":"a","workspace":"w","object_type":"security","source":"old","legacy_id":"42"}}, {"original":"公司简称"}]
}
```

每份 `records` 材料的 `original`、`read_basis`、`snapshot`、`time_evidence`、`report_approval` 分别指向原件、读取依据、数据快照、可得时间凭证和报告审批凭证。每项提供 `{"path":"sessions/s-1/file","sha256":"填入64位小写十六进制摘要"}`，按迁移白名单检查非空文件，路径使用 `/`。阅读需原件和读取依据，观点另需作者和日期，历史计算另需 `version`、快照、时间凭证和不晚于 `cutoff` 的 `available_at`，两个时刻使用 `YYYY-MM-DDTHH:MM:SS`、可选 1 至 6 位小数秒及 `Z` 或 `±HH:MM` 偏移。无效截止时间拒绝整批，无效可得时间计入该行缺口。只读取清单声明的白名单材料，缺失计入缺口。清单及证明路径逐级禁止符号链接，本次离线验证范围为 macOS。需要 `os.open` 支持 `dir_fd` 以及 `O_NOFOLLOW`、`O_DIRECTORY`、`O_NONBLOCK`，缺任一项时在打开清单前拒绝预检。Windows 原生验证留给对应设备。正式报告按上述全部证据和审批凭证预检。缺资料可补充副本清单后重查。输出 `basis` 和 `missing` 对应输入顺序，`evidence_complete` 只表示清单与文件齐备，无法证明凭证内容、审批效力或实际可用权限。

即使清单仅含映射，源目录也须存在且逐级无符号链接。`summary.records` 是清单材料行数，`complete_by_use` 按用途分别统计证据完整行数，同一行可计入多个用途。`links_by_status` 按链接行分别统计唯一映射待授权、身份不全、未映射、范围不符和映射冲突，重复链接逐行计数。材料与链接分开核对。预检不判断目标冲突、实际授权或迁移成败，核对目标需另跑不带 `--audit-manifest` 的 `--dry-run`。

映射仅接受同账号、空间、对象类型的唯一目标。身份不全时省略 `key` 或传 `null`，只交 `original` 保留原文，返回 `incomplete`。一旦提供 `key` 对象就必须填全五项，残缺键使整批清单校验失败。`review_rows` 给出从 1 开始的待核对链接行号。`requires_authorization` 不授予访问权。服务端调用 `LegacyIndex.resolve` 时只能加载已核实映射，并须通过 `authorize(key, target)` 按当前会话逐次检查原对象与目标权限。离线预检没有接管浏览器跳转。

Update this section when:
- New subcommands are added
- Global configuration changes
- Logging setup changes

Research Web commands:

- Internal `_WebPortOptions` describes the existing optional Web/Runtime keyword pair;
  omitted values remain omitted and public CLI flags, defaults and errors are unchanged.
- `rwb web start|stop|restart|status` — manage the owned loopback Web/DSH processes.
- macOS `start/restart --web-port N` selects an explicit Web endpoint; Native also accepts
  `--runtime-port N`. Explicit conflicts fail. Omitted ports prefer the saved healthy endpoint,
  then defaults, with bounded allocation only after writer quiescence. Docker never overrides internal 3081.
- Missing run/endpoint records on an existing root require legacy-default listener checks even with explicit
  new ports. A different-checkout Web/DSH may share RESEARCH_DATA_HOME/configuration; unproven data-root
  isolation returns runtime_ownership_unknown. Fresh proof belongs only to this locked start's mkdir identity.
- `rwb web status --json` — emit the Native safe service projection with schema version,
  mode, issues, health facts and the actual loopback URL derived from the Web port; omit local log paths.
  The ordinary status output is unchanged.
- `rwb web doctor [--json]` — verify the project-owned Python lock, CJPY 0.5.2,
  Node, pinned DSH closure, private data root and 3081/8088 health without exposing paths or secrets.
- `rwb web tabbit-status` — read-only Tabbit health and pending-restart summary. It deliberately omits paths, cookies, tab titles, URLs and page content; installation and upgrades remain manual.

### `app/cli/commands/*.py`

Purpose:
- Individual command implementations
- Wraps service calls into CLI operations

Update this section when:
- New commands are added
- Command arguments change
- Command output format changes

### `app/cli/commands/ask.py`

Purpose:

- 联网问答命令：`rwb ask`。
- `rwb ask "问题"` — 始终先联网搜索，再综合生成带引用的答案。
- `-n/--max-results N` — 联网搜索最大结果数（默认 5）。
- `--no-fetch-content` — 不抓取网页正文，只用搜索 API 返回的摘要。
- 无搜索 API key 时自动降级为不联网直答，并在答案前标注 `[未联网]`。

Related service:

- `services/ask_factory.py` — `build_ask_service()`
- `services/ask_service.py` — `AskService`
- `services/web_search_service.py`

### `app/cli/commands/data.py`

Purpose:

- 统一 48 工具 DataHub CLI：`rwb data` 命令组（与 HTTP API、入站 MCP、内部 DSH Agent 共用 `app/research_web/datahub/{domains,task_contracts}.py` 契约，在进程内构造 `Store` + `DataHub` 执行，无需运行 Web 服务）。
- `rwb data domains [--json]` — 列出 10 个业务域及所辖 48 个规范工具清单。
- `rwb data tools [--domain DOMAIN] [--status STATUS] [--json]` — 按业务域或四态可用性（`available|credential_required|qa_only|planned`）离线筛选 48 个工具（零网络探测）。
- `rwb data describe <tool_name> [--json]` — 输出指定工具的域归属、能力绑定、已实现/公开/凭据来源、`supports_qa` 与完整参数 Schema（未知工具 fail-closed 返回 `unknown_business_tool`）。
- `rwb data run <tool_name> [--params JSON] [--param key=value ...] [--source SOURCE] [--refresh] [--limit N] [--data-home PATH] [--json]` — 进程内通过 `DataHub.query_system("cli", ...)` 执行查询并从 `datahub_system/cli/` 快照读取有界行（`--param` 依据 Pydantic 字段类型保留 `"000001"` / `"000001.SH"` 等前导零字符串；未配置/规划中工具 fail-closed 报错且不泄露凭据或本机路径）。
- 港美股 `get_stock_kline` 的文本和 JSON 结果分开展示 `attempted_sources`（候选、选中或跳过原因）与 `execution_attempts`（实际调用顺序、状态和已知失败码）。例如国金失败后腾讯成功，前者可见 `runtime_source_exhausted`，后者可见 `vendor_unreachable`。`actual_range` 来自整份快照的有效起止日期，不受 `--limit` 影响，和 `as_of` 含义不同。缺失记录或未知原因码省略。命令正常返回时仍需检查 `status` 与 `data_success` 判断取数结果。
- `rwb data catalog [--data-home PATH] [--json]` — 只读输出 `DataHub.catalog()` 与 48 工具可用性统计摘要（不触发上游探测、不输出秘密）。

Related:
- `app/research_web/datahub/domains.py` — 10 域目录定义
- `app/research_web/datahub/task_contracts.py` — 48 工具契约与四态可用性派生
- `app/research_web/datahub/__init__.py`、`snapshots.py` — `DataHub.query_system("cli", ...)` 与 `cli` 快照作用域
- 旧 `core.connectors.registry` 子命令（`list` / `ingest` / `backfill` / `validate` / `status` / `file` / `schedule` / `workers`）已从 `rwb data` 下线退役。

Update this section when:
- `rwb data` subcommands or `--json` output envelopes change.
- DataHub CLI → `DataHub.query_system("cli", ...)` contract changes.
- Parameter coercion or `--data-home` resolution rules change.

---

### `app/cli/commands/ingest.py`

Purpose:

- 数据摄入和 Worker 管理命令。
- `rwb ingest file` — 摄入文件（PDF/TXT/MD）并提取断言和事件。
- `rwb crawl run|backfill|status|scheduler-start` — 数据采集命令组。
- `rwb knowledge start|stop|status` — Knowledge Worker 进程管理命令。
- `rwb knowledge start --workers N` — 启动 N 个 Worker 进程实现水平扩展。

Related service:

- `services/ingest_service.py`
- `services/crawl_orchestrator.py`
- `workers/crawl_scheduler_worker.py`
- `workers/knowledge_worker.py`

---

## Required Tests

- CLI invocation tests
- Command output verification
- Error case handling tests
- Docker-missing launcher tests restrict the actual child PATH to task-owned Python,
  dirname and readlink links. They never append host binary directories. A separate
  bootstrap subprocess disables site-packages and confirms Click/Native CLI is not
  imported. Docker-present behavior remains covered by the runtime controller tests.

---

## Required Documentation Updates

When files in this module change, check:
- `docs/modules/app_cli.md`
- `docs/REFERENCE.md`
- `docs/FILE_GUIDE.md`
- `docs/CHANGELOG.md`
- `docs/generated/py_file_index.md`

## `rwb local-data`（WorkDisk 本地数据存储）

- **Lazy 注册入口**：`app/cli/main.py` 中的 `LAZY_COMMANDS["local-data"]` 指向 `app.cli.commands.local_data:local_data_group`。
- **子命令**：
  - `rwb local-data estimate [--json]`：输出 1y/5y/10y 全量与轻量化容量估算。
  - `rwb local-data init [--root PATH] [--no-require-workdisk] [--json]`：初始化 `catalog.sqlite3`、manifest 与分区目录结构。
  - `rwb local-data sync [--category ...] [--dataset ...] [--cadence ...] [--source ...] [--symbol ...] [--start-date ...] [--end-date ...] [--all-universe] [--dry-run] [--json]`：按条件执行增量同步。
  - `rwb local-data import-cache [--data-home PATH] [--zq-archive PATH] [--json]`：只读导入既有缓存与归档。
  - `rwb local-data backfill --dataset ID --symbol SYM --start-date YYYY-MM-DD --end-date YYYY-MM-DD [--source ...] [--json]`：回补历史缺口。
  - `rwb local-data gaps --dataset ID [--symbol ...] [--limit N] [--detect --start-date ... --end-date ...] [--json]`：查询或重算开放缺口。
  - `rwb local-data status [--no-disk-usage] [--json]`：输出 WorkDisk 就绪状态、数据集汇总、水位线与占用统计。
  - `rwb local-data read --dataset ID [--symbol ...] [--start-date ...] [--end-date ...] [--as-of ...] [--source ...] [--limit N] [--json]`：只读查询本地分区记录。
- 详细合同见 [WorkDisk 本地存储合同](../research-web-local-data-store.md)。
