# Research Web 双网页开发实时预览指南

本文说明 macOS（Mac mini）下长期并行运行「正式上线版」与「开发中实时预览版」两个 Research Web 实例的访问入口、隔离边界、实时重载机制与日常启停维护命令。编排入口位于 `scripts/dev_preview.py` 与 `scripts/dev_preview.sh`，不修改正式常驻服务，也不引入额外的生产代码依赖。

## 1. 双网页并行访问入口对比

| 维度 | 正式上线版（Production Resident） | 开发实时预览版（Dev Preview） |
| --- | --- | --- |
| 代码来源 | `/Users/leon/.research-workbench/current`（不可变 release slot） | `/Users/leon/Developer/ResearchWorkbench-main`（实时 Git 检出目录） |
| Web 访问入口 | `http://127.0.0.1:8088`（私网网关 `127.0.0.1:8089` / `https://mac-mini.tail947973.ts.net`） | `http://127.0.0.1:18088`（默认回环；启用 `--private-origin` 时经 Tailscale Serve 暴露 `https://mac-mini.tail947973.ts.net:18088`） |
| DSH Runtime | `http://127.0.0.1:3081` | `http://127.0.0.1:13081` |
| 浏览器标题 | `Research Workbench · Research` | `Research Workbench · Research [DEV :18088]` |
| 页面视觉角标 | 无 | 右下角非交互提示角标 `DEV PREVIEW :18088`（`pointer-events: none`） |
| `/api/research/resident` | `enabled: true`、`revision` 指向当前发布提交 | `enabled: false`、`dev_preview: true`、`dev_ports: {"web": 18088, "runtime": 13081}`、`dev_home` |
| `RESEARCH_HOME` | `/Users/leon/.research-workbench` | `/Users/leon/.research-workbench-dev`（`0700`） |
| `RESEARCH_DATA_HOME` | `/Users/leon/.research-workbench/research-web` | `/Users/leon/.research-workbench-dev/research-web`（`0700`） |
| `RESEARCH_CREDENTIAL_HOME` | `/Users/leon/.research-workbench/credentials` | `/Users/leon/.research-workbench-dev/credentials`（`0700`） |
| macOS 模型 Keychain 命名空间 | `org.research-workbench.model.<sha256(prod_data_home)>` | `org.research-workbench.model.<sha256(dev_data_home)>` |
| `RESEARCH_WEB_INTERNAL_URL` | `http://127.0.0.1:8088` | `http://127.0.0.1:18088` |
| `LOG_DIR` / `RESEARCH_RUN_MODE` | `~/.research-workbench/logs` / `web-prod` | `~/.research-workbench-dev/logs` / `web-prod`（清除 `RESEARCH_CONFIG_FILE`） |
| Python 解释器 | `current/.venv/bin/python` | `<repo>/.venv/bin/python`（若健康），否则 `scripts/research_web_test_env.py` 共享 3.12 环境 |
| 生命周期管理 | `launchd` 常驻 + `rwb resident deploy` | 按需脱离终端后台监管 CLI（`./scripts/dev_preview.sh`） |

> **生命周期选型说明**：正式版运行于不可变 release slot，适合 `launchd` 持久托管；开发预览版直接挂载可变的 Git 工作区（日常会经历切分支、rebase、编辑报错等过程），因此采用按需启停、脱离终端会话（`start_new_session=True`）的独立监管进程模式——启动后跨终端持续运行，遇到分支切换或端口排查时可干净 `stop`/`restart`，避免 `launchd` 自动拉起与开发操作冲突。

### 区分双网页的三种直接方式

1. **浏览器标签页标题**：开发预览版由纯 ASGI 包装器 `DevPreviewMiddleware` 动态改写为 `Research Workbench · Research [DEV :18088]`（保留 `Research Workbench · Research` 标识子串），正式版保持 `Research Workbench · Research`。
2. **页面角标**：开发预览版在 `</body>` 前注入兼容现有 CSP（`script-src 'self'`、内联 `<style data-rwb-dev-badge>`）的右下角橙色非交互胶囊 `DEV PREVIEW :18088`，不拦截鼠标事件，也不影响正式版或静态文件。
3. **API 识别**：请求 `GET http://127.0.0.1:18088/api/research/resident` 会返回 `dev_preview: true`、`dev_ports` 与 `dev_home`；正式版 `http://127.0.0.1:8088/api/research/resident` 返回 `enabled: true` 与发布 `revision`。

### 18088 报告活动诊断

仅在 `RWB_DEV_PREVIEW=1` 且 `RWB_DEV_PREVIEW_WEB_PORT=18088` 时，`/api/research/resident` 随活动检查返回 `report_activity_witness`（`preview-report-activity-v1`）。`runtime_tasks` 覆盖任务登记、取消登记和执行锁，`executing_runs` 与 `persistent_waits` 分别描述执行中和持久等待的记录。未核实的字段保留 `null`。

- `waiting` 表示内存和磁盘目录一致，无本地任务或执行锁，非终态仅有外部工作流未领取的 `dispatched` 或 `awaiting_review`，且均未关联会话。原有 `active` 和 `activity_witness.checks.reports` 仍为 `true`。
- `busy` 表示存在执行证据。`idle` 只说明报告检查未发现活动。`unknown`、旧版本缺少字段、目录冲突或其他检查异常均须保留现场，不能按空闲处理。

该快照不授予重启或发布权限。切换前仍须独立核对其他活动及维护条件，不能按记录年龄清除、取消或改写等待记录。

---

## 2. 隔离边界与安全护栏

### 2.1 目录、状态与端口隔离

- **目录隔离**：开发预览默认使用 `/Users/leon/.research-workbench-dev`，下设 `research-web/`（`RESEARCH_DATA_HOME` 与 `runtime/`）、`credentials/`、`logs/`、`run/dev-preview.json`、`frontend-cache/` 与 `runtime/dsh/<pinned_commit>`，全部强制属主为当前用户、非符号链接且权限为 `0700`。
- **防误碰硬拦截**：
  - 若 `--home` 解析后等于或位于 `~/.research-workbench` 内，或覆盖用户主目录，直接 fail-closed 拒绝启动。
  - 禁止使用正式版保留端口 `8088`（Web）、`3081`（DSH）与 `8089`（Multiuser Gateway），且禁止 `web_port == runtime_port`。
  - 若存在旧 `dev-preview.json`，仅当其中记录的 PID 均已退出或非本工具进程且目标端口空闲时才清理残留状态；若目标端口被非受管进程占用则拒绝启动。

### 2.2 凭据与环境变量隔离

- **文件凭据隔离**：`RESEARCH_CREDENTIAL_HOME` 指向 `~/.research-workbench-dev/credentials`，使 `PrivateFileCredentialBackend` 管理的 DataHub、AI-News、WeKnora/MCP 秘钥与正式目录完全物理隔离。
- **macOS Keychain 隔离**：`app/research_web/model_credentials.py` 按 `sha256(str(data_home.resolve()))` 划分 Keychain 服务命名空间（`org.research-workbench.model.<hash>`），因此仅通过独立的 `RESEARCH_DATA_HOME` 即可让开发预览的模型密钥与正式版完全隔离，互不覆盖。
- **运行环境与 `.env` 屏蔽**：`build_dev_env()` 显式写入 `RESEARCH_RUN_MODE=web-prod` 并移除 `RESEARCH_CONFIG_FILE`（阻止 `core/settings/runtime.py::initialize_runtime_environment()` 自动 `load_dotenv(..., override=True)` 覆写开发环境变量）；同时清除 `RESEARCH_RESIDENT_HOME`、`RESEARCH_RESIDENT_REVISION`、`RESEARCH_WEB_PRIVATE_ORIGIN`、`RWB_DEV_PREVIEW_PRIVATE_ORIGIN`、`RWB_RELEASE_MANAGED`、`RESEARCH_DESKTOP`、`RWB_TENANT_MODE`、`RWB_TENANT_SERVICE_ONLY`、`RWB_DSH_STAGED`、`RWB_MODEL_BACKEND` 以及非 `http`/`https` 代理变量，并设置 `RESEARCH_WEB_INTERNAL_URL=http://127.0.0.1:<web_port>` 防止 MCP 内部回调落入 `8088`。当配置了 `--private-origin` / `RWB_DEV_PREVIEW_PRIVATE_ORIGIN` 时，经 `validate_dev_private_origin()` 校验为合法 `https://<device>.tail<id>.ts.net[:port]`（并将 `:443` 规范化去除）后写入 `RWB_DEV_PREVIEW_PRIVATE_ORIGIN`，在 `dev_app()` 内向 `create_app()` 注入无端口 `RESEARCH_WEB_PRIVATE_ORIGIN=https://<device>.tail<id>.ts.net`，不放宽 `app/research_web/main.py` 既有私网校验契约。

### 2.3 运行时与解释器解耦

- **Python 3.12 解释器**：`scripts/dev_preview.py` 顶层仅导入标准库，先解析目标 Python（`--python` / `RWB_DEV_PYTHON` -> `<repo>/.venv/bin/python` -> `scripts/research_web_test_env.py --check --json` 发现的项目共享 3.12 环境）后通过 `os.execve` 重执行；硬拒绝 `/Users/leon/.research-workbench/current` 或 `releases/` 内的 Python，避免与 `rwb resident deploy` 轮转槽位耦合，也不新增或安装任何 Python 包。
- **Node 24 与 DSH 副本**：优先使用 `~/.research-workbench/toolchain/node-v24.19.0-darwin-arm64/bin/node`（或 `RESEARCH_NODE_BINARY`）并按 `runtimes/research_web.json` 校验版本（如系统 `node` 为 v25 则跳过）；DSH 优先复用 `<dev_home>/runtime/dsh/<commit>`，缺失时通过 `/bin/cp -cR` 从正式 DSH 目录做 APFS Copy-on-Write 克隆并校验 Git HEAD 与 `calculate_build_closure()` 文件闭包（都不存在时需显式传入 `--dsh-source` 或 `--provision-dsh`）。
- **严格启动握手顺序与 PGID 清理**：先清理旧 `auth.json` 并拉起 `app.research_web.launch_runtime`，轮询验证 `auth.json` 中的 `bootstrap_token` 后向 DSH 请求 `GET /?token=...` 换取 `dsh-auth-...` 会话 Cookie，原子重写仅含 `{authority, cookie, cwd, source_commit, version}` 的 `auth.json`，**完成后再启动 `uvicorn`**。三个子进程（`runtime`、`web`、`watch`）各自拥有独立进程组（`PGID`）；任意就绪探针失败或执行 `stop` 时先核对 PID 命令行指纹再按 `PGID` 组发送 `SIGTERM` / `SIGKILL` 并等待端口释放。

---

## 3. 实时修改预览机制与覆盖范围

### 3.1 实时更新矩阵

| 修改范围 | 重载机制 | 生效延迟与操作 |
| --- | --- | --- |
| `app/research_web/ui/*.mjs`、`*.css`、`index.html` | 后端直接从源码磁盘读取并附带 `Cache-Control: no-store` | **0ms 构建**；保存后刷新浏览器即生效 |
| `app/research_web/ui_frontend/src/**`、`package.json` 等 | 后台 `watchfiles` 进程同步源码到 `~/.research-workbench-dev/frontend-cache/ui_frontend/`，增量执行 `tsc --noEmit` + `vite build`，校验 `build.json`（`<= 1024` 字节）后通过 `app/research_web/.shell-build-*` 原子替换 `app/research_web/ui/shell-dist/` | **约 1–2 秒**自动重建；`main.py` 按请求动态校验 `shell_assets_root()`，重建完成后刷新浏览器即生效 |
| `app/**`、`core/**`、`data_layer/**`、`services/**`、`research_workbench_entrypoint/**`、`scripts/**` 中的 Python 代码 | `uvicorn --factory --reload` 监听上述目录并在保存后自动重启 worker | **约 1–2 秒**自动热重载；刷新页面或重新请求 API 即生效 |
| `app/research_web/qa_frontend/**`（`/static/qa-dist/*`） | 默认**不构建** | 保持 `503`（除非另行启用 `RWB_ALPHADESK_QA` 构建 `qa-dist`） |
| `scripts/dev_preview.py` 本身包装逻辑、端口/环境变量配置、`runtimes/research_web.json` / DSH 运行时 | 不会由 worker 自动热更新 | 需执行 `./scripts/dev_preview.sh restart` |

### 3.2 仓库工作区洁净边界

- 前端构建所需的 `node_modules` 与 `npm-cache` 全部保存在 `~/.research-workbench-dev/frontend-cache/`（复用已存在的 `~/.research-workbench/runtime/npm-cache`），不在仓库 `app/research_web/ui_frontend/` 内产生未跟踪的 `node_modules/`。
- 编译产物 `app/research_web/ui/shell-dist/` 与临时构建目录 `.shell-build-*/` 均已在 `.gitignore` 中忽略，不会污染 `git status`。
- `DevPreviewMiddleware` 为纯 ASGI `(scope, receive, send)` 包装器，分两阶段运行：
  1. **Stage 1（私网传输与 Origin 转换，仅在启用 `private_origin` 时对全部 HTTP 请求生效）**：以 IPv6 方括号感知方式解析 `Host` 头（非法格式直接返回 `400 private_transport_denied`）；回环域名（`127.0.0.1`、`localhost`、`::1`、`testserver`）原样透传；目标 Tailnet 域名要求回环对端（`127.0.0.1` / `::1`）、`https` scheme 或 `X-Forwarded-Proto` 首段为 `https`（大小写不敏感）且与配置 authority 精确匹配，否则返回 `400 private_transport_denied`；若 `expected_port != 443` 且请求携带无端口 `Origin` 则返回 `403 origin_denied`；通过后将 `scope["scheme"]` 改写为 `"https"`、`Host` 改写为无端口 Tailnet 主机名、匹配端口的 `Origin` 改写为无端口 `base_private_origin`（其余外部 `Origin` 原样交由 `inner_app` 拒绝）。
  2. **Stage 2（选择性响应增强）**：仅缓冲 `GET /`（注入 `[DEV :<port>]` 标题与 CSP 安全角标）、`GET /api/research/resident`（注入 `dev_preview: true`、`dev_ports`、`dev_home` 及配置时的 `dev_private_origin`）、`GET /api/research/runtime` 与 `POST /api/research/runtime/refresh`（配置 `private_origin` 时将 `web_access.origin` 还原为带端口的 `private_origin`），移除 `accept-encoding` 与 `pathsend` 扩展并重算 `content-length`、清理过期 `etag`；SSE 流、WebSocket、静态资源、上传下载与其他 API 完全透传，不引入缓冲阻塞。

---

## 4. 常用启停与维护命令

统一通过仓库根目录下的 `./scripts/dev_preview.sh`（或 `python3 scripts/dev_preview.py`）操作：

```bash
# 1. 环境与隔离预检（不启动进程，同时探测正式 8088 状态）
./scripts/dev_preview.sh doctor --json

# 2. 启动开发实时预览（后台守护进程模式，默认 Web :18088 / DSH :13081）
./scripts/dev_preview.sh start

# 2b. 如需同时通过 Tailscale Serve HTTPS 访问开发预览（DSH 13081 仍仅限回环）
./scripts/dev_preview.sh restart --private-origin https://mac-mini.tail947973.ts.net:18088 --json

# 3. 查看运行状态与健康探针结果
./scripts/dev_preview.sh status --json

# 4. 查看日志（role 可选 all | web | runtime | watch | supervisor）
./scripts/dev_preview.sh logs --role all --tail 100

# 5. 手动触发一次壳层前端编译（tsc + vite + shell-dist 原子替换）
./scripts/dev_preview.sh build-ui

# 6. 重启或停止开发预览（仅清理 dev PGID，不影响正式 8088/3081）
./scripts/dev_preview.sh restart
./scripts/dev_preview.sh stop
```

### 常用可选参数

- `--home <PATH>`：覆盖默认开发目录 `/Users/leon/.research-workbench-dev`（严禁指向或落入 `~/.research-workbench`）。
- `--web-port <PORT>` / `--runtime-port <PORT>`：自定义 Web（默认 `18088`）与 DSH（默认 `13081`）端口（严禁 `8088`、`3081`、`8089`）。
- `--private-origin <ORIGIN>`：可选 Tailscale HTTPS 访问来源（如 `https://mac-mini.tail947973.ts.net:18088`；亦可通过环境变量 `RWB_DEV_PREVIEW_PRIVATE_ORIGIN` 指定），支持 `start`/`restart`/`status`/`doctor`，并将状态持久化至 `dev-preview.json` 与 JSON 输出的 `private_url` 字段。
- `--python <PATH>`：显式指定兼容的 Python 3.12 解释器（同样禁止正式 release slot）。
- `--dsh-source <PATH>` / `--provision-dsh`：首次缺少本地 DSH 源码或正式缓存时显式指定路径或调用 `SetupWebInstaller.provision_dsh()` 构建。
- `--foreground`：前台阻塞运行（收到 `SIGINT`/`SIGTERM` 时自动清理子进程组）。
- `--no-watch` / `--no-build-ui`：启动时跳过后台 `watchfiles` 前端监听或跳过首次 `shell-dist` 构建。
- `--json`：以结构化 JSON 输出状态、诊断与错误码（`doctor`/`status` 不健康时返回非零退出码）。

### 日志与状态文件位置

- 进程状态账本：`~/.research-workbench-dev/run/dev-preview.json`
- DSH 握手凭据：`~/.research-workbench-dev/research-web/runtime/auth.json`
- 日志目录：`~/.research-workbench-dev/logs/{runtime,web,watch,supervisor}.log`
