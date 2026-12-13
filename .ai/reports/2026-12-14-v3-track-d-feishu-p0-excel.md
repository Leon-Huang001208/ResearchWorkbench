# V3 Milestone D (`Track V3-D`) 验收与核验报告：飞书长连接助手、P0 L2 深读队列与 Mac mini `ExcelRelay` 核验

- **宿主平台**：`macOS`（24GB Mac mini）
- **任务类型**：`功能开发`
- **本平台验收范围**：macOS Native 功能实现、离线契约与本机只读实测（`scripts/feishu_personal_bot.py`、`deploy/launchd/com.rwb.feishu-personal-bot.plist`、`research_engine/knowledge/p0_l2_queue.py`、Mac mini 4 套 Excel 底稿模板与 `ExcelRelay` 核验）
- **跨平台边界**：**Windows / Linux 原生验收严格保持 `NOT_RUN`**（依 2026-12-13T17:41:55Z 计划调整，原 `V3-E` Windows 交接包已取消，本分支不创建 `scripts/verify_windows_v3_handoff.py` 或 `docs/plans/2026-12-14-v3-windows-handoff-checklist.md`）
- **开发分支与工作树**：`feat/v3-track-d-feishu-p0-win`（`/Users/leon/Developer/ResearchWorkbench-main-worktrees/v3-track-d`，基于 `origin/master` `5c58f83d`）

---

## 一、交付物清单

| 文件路径 | 职责与核心能力 | 状态 |
| :--- | :--- | :--- |
| `scripts/feishu_personal_bot.py` | 零新增依赖飞书官方 WebSocket (`pbbp2.Frame`) 个人双向投研助手：纯标准库 protobuf 编解码、`0600` 常规文件凭据加载（零密钥外泄）、严格 `open_id` 单主人门禁、心跳保活与指数退避重连、4 类自然语言指令路由（查个股 `8088` + `pit_diagnose_stock` 回退 / 周报配置与框架 / 持仓买卖与加锁改止损 / 热文件夹研报链接长文 PDF 入库） | 已实现并通过 `--self-check` / `--dry-run` |
| `deploy/launchd/com.rwb.feishu-personal-bot.plist` | macOS `launchd` 模板（`Label=com.rwb.feishu-personal-bot`，绑定 `/Users/leon/.research-workbench/current/.venv/bin/python`，`RunAtLoad=false`，`KeepAlive` 字典，日志落盘 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/runs/ops_logs/`）；未写入 `~/Library/LaunchAgents/`，未执行 `launchctl` | `plutil -lint` `OK`（安装/加载：`MANUAL_REQUIRED`） |
| `research_engine/knowledge/p0_l2_queue.py` | P0 研报持久化优先级队列（`p0_l2_queue.sqlite` + `p0-l2-queue-manifest.json`）：按「SW1 行业覆盖缺口 + 时效 + 券商核心深度」确定性排序，提供幂等 `schedule_daily_p0_l2_batch(wiki_root=..., db_path=..., budget=3, dry_run=True)` 与 `sync_daily_zhiqiu_and_xhs_incremental(...)` | 已实现并通过 WorkDisk 只读 `--dry-run`（837 总额 / 20 已完成 / 817 待深读） |
| `docs/generated/py_file_index.md` | 同步新增 `scripts/feishu_personal_bot.py` 与更新后的 CI 分片脚本的 Python 索引 | 已重新生成并 `--check` 通过 |
| `docs/DEVELOPMENT_MAP.md` | 新增 `2026-12-14 V3 Wave 1 · Track V3-D` 交付条目 | 已更新 |
| `tests/research_web/test_v3_feishu_ws_and_p0_queue.py` | 12 项离线确定性单测（含 `pbbp2` 帧、owner 门禁、4 类指令、0 价格/同秒已平仓改止损/畸形分片/断链回退反例、P0 队列、launchd plist、4 套 Excel 模板审计） | 已交付（`12 passed`） |
| `scripts/select_ci_pytest_shard.py`, `scripts/ci_scope.py`, `tests/unit/test_select_ci_pytest_shard.py`, `tests/javascript/actions_quota_governance.test.mjs` | 注册 `test_v3_feishu_ws_and_p0_queue.py`（`319 -> 320`）与 `Track V3-D` 作用域映射 | 已登记并全绿 |

---

## 二、实测命令与核验结果

### 1. 飞书个人助手 `--self-check` 与 `--dry-run` 实测（零密钥打印）

- 命令：
  ```bash
  PY=/Users/leon/.research-workbench/test-envs/08644973dd0d8504548771fdc7e999143233ed2e818ac1cb088c8a7e8b0341c4/bin/python
  $PY scripts/feishu_personal_bot.py --self-check
  $PY scripts/feishu_personal_bot.py --dry-run --message "300308"
  $PY scripts/feishu_personal_bot.py --dry-run --message "周报"
  ```
- 实测结果：
  - `--self-check` 返回 `"status": "PASS"`：`websockets_version: "17.1"`、`httpx_version: "0.28.1"`、`config_path: "/Users/leon/.research-workbench/secrets/feishu_app.json"`、`is_regular_file: true`、`file_mode: "0o600"`、`has_app_id: true`、`has_app_secret: true`、`receive_id_type: "open_id"`、`has_bound_open_id: true`、`lake_db_exists: true`、`wiki_hotfolder_exists: true`（全程未输出任何密钥明文）。
  - `--dry-run --message "300308"` 命中 `http_8088` `/api/research/assets/pit-insights?asset=300308.SZ`（返回中际旭创 `300308.SZ` 2026-12-11 收盘 416.75、7 维共振 47 分、排雷绿灯、MA20/MA60/BOLL 下轨与 Wiki Era `2024_2026`）。
  - `--dry-run --message "周报"` 命中 `pit_allocate()` & `pit_dynamic_frameworks()`（土壤 `bear`、高波/平衡两档配置及激活常胜框架清单）。
  - 线上长连接接入（在飞书开放平台开启「长连接接收事件」并订阅 `im.message.receive_v1` + 用户手动加载 `launchd`）：**`MANUAL_REQUIRED`**。

### 2. `launchd` 模板检验

- 命令：`plutil -lint deploy/launchd/com.rwb.feishu-personal-bot.plist`
- 结果：`OK`（退出码 0）。
- 安装到 `~/Library/LaunchAgents/` 与 `launchctl bootstrap`：**`MANUAL_REQUIRED`**（本任务严禁写入 `~/Library/LaunchAgents/` 或执行 `launchctl`）。

### 3. P0 L2 队列与小红书增量只读 `--dry-run` 核验

- 命令：
  ```bash
  $PY research_engine/knowledge/p0_l2_queue.py \
    --wiki-root /Volumes/WorkDisk/Data/RWB/research-wiki \
    --budget 3 --dry-run --sync-daily
  ```
- 实测结果（未修改任何 WorkDisk 文件）：
  - `total_p0`: `837`（来自 `00-intake/value-triage-queue.json` & `pdf-intake-manifest.json`）
  - `already_completed_count`: `20`（自动识别 `00-intake/daily-briefs/*.md` 中已完成的 `L2 深度精读` 来源）
  - `pending_count`: `817`（与总计划预期 817 份精准一致）
  - `scheduled_count`: `3`（预算截断为 3 份，按覆盖缺口 + 时效 + 券商深度确定性排序）
  - `xhs_incremental`: `status="DRY_RUN_INSPECTED"`，`previous_posts=3238`，`current_posts=3238`，`current_claims=4479`，`delta_posts=0`，`needs_refresh=false`。

### 4. Mac mini `ExcelRelay` + 4 套 Excel 底稿模板核验

#### 4.1 本机应用程序与插件现场检查（只读）

| 检查项 | 实测状态 | 结论 / 边界 |
| :--- | :--- | :--- |
| `/Applications/Microsoft Excel.app` | 已安装，版本 `16.115.2`；主 GUI 进程未运行（仅系统 `ExcelWidget_mac.appex` 扩展驻留） | **`MANUAL_REQUIRED`**（需用户开启 Excel GUI 并交互确认） |
| `/Applications/Wind.app` | 已安装，版本 `26.6.1`，进程运行中（PID `32541`，监听 `127.0.0.1:18080`） | 运行中（只读确认） |
| Office Group Container Wind 插件 | 存在 `~/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Add-ins/WindAddin` 与 `Startup.localized/Excel/RepairExcelAddin.xlam` | 插件文件在位；Excel 内 Wind 账号登录态与公式实时重算为 **`MANUAL_REQUIRED`** |
| 本机 `ExcelRelay` HTTP `/recalculate` 服务 | `lsof` 检查未发现本机监听 `ExcelRelay` 服务的端口 | **`MANUAL_REQUIRED`**（需启动桌面端 Excel Relay 服务方可执行真实 Excel 重算） |

#### 4.2 4 套 `templates/excel_models/*.xlsx` 离线公式审计、配平复算与 `ExcelRelayClient` 兼容性实测

使用 RWB Shared Test Python（`openpyxl 3.1.5`、`httpx 0.28.1`）对全部 4 套模板执行 `audit_workbook_formulas`、`evaluate_template_balance_offline` 与 `ExcelRelayClient` 回环契约探测：

| 模板 ID | 文件大小 | `audit_workbook_formulas` | 识别 Wind 公式数 | `evaluate_template_balance_offline` | 状态 |
| :--- | ---: | :--- | ---: | :--- | :--- |
| `company_three_statement_forecast` | 7,669 B | `passed=True`, `formula_errors=[]`, `needs_excel_relay=True` | 2 (`=WSD(...)`, `=WSS(...)`) | `Three_Statements!B8=3907.2 == B9=3907.2` (`diff=0.0`, `passed=True`) | 离线核验 `PASS`；真实 Excel/Wind 刷新 `MANUAL_REQUIRED` |
| `industry_supply_demand_balance` | 6,861 B | `passed=True`, `formula_errors=[]`, `needs_excel_relay=True` | 2 (`=EDB(...)`) | `Supply_Demand_Balance!B8=1020.0 == B9=1020.0` (`ending_inventory=118.0`, `diff=0.0`, `passed=True`) | 离线核验 `PASS`；真实 Excel/Wind 刷新 `MANUAL_REQUIRED` |
| `macro_allocation_indicators` | 6,613 B | `passed=True`, `formula_errors=[]`, `needs_excel_relay=True` | 3 (`=EDB(...)`) | `Assumptions!B6=1.0 == B8=1.0` (`diff=0.0`, `passed=True`) | 离线核验 `PASS`；真实 Excel/Wind 刷新 `MANUAL_REQUIRED` |
| `report_chart_reproduction` | 6,471 B | `passed=True`, `formula_errors=[]`, `needs_excel_relay=True` | 1 (`=EDB(...)`) | 无恒等配平对（绑定 `Chart_Spec_Meta` + `Series_Data` diff 公式） | 离线核验 `PASS`；真实 Excel/Wind 刷新 `MANUAL_REQUIRED` |

- `ExcelRelayClient` 安全边界与回环兼容性探测：
  - 非回环明文 HTTP 地址（`http://remote-host.example.com:8000`）被拒绝（`ValueError: excel_relay_url_must_be_https_or_loopback`）：`PASS`。
  - 本地 `http://127.0.0.1:9999` + `httpx.MockTransport` 执行 `run_model_update_and_wiki_writeback`（`refresh_wind=True`）：`relay_receipt.status="completed"`、`audit.passed=True`、`balance_mode="offline_formula_recompute_cached_values_missing"`（诚实区分无缓存值的离线重算）：`PASS`。

### 5. 代码规范、离线单测与仓库治理检查

- `$PY -m ruff check scripts/feishu_personal_bot.py research_engine/knowledge/p0_l2_queue.py tests/research_web/test_v3_feishu_ws_and_p0_queue.py`: `All checks passed!`
- `$PY -m black --check scripts/feishu_personal_bot.py research_engine/knowledge/p0_l2_queue.py tests/research_web/test_v3_feishu_ws_and_p0_queue.py`: `3 files would be left unchanged.`
- `$PY -m isort --check-only scripts/feishu_personal_bot.py research_engine/knowledge/p0_l2_queue.py tests/research_web/test_v3_feishu_ws_and_p0_queue.py`: `PASS`
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk $PY -m pytest --confcutdir=tests/research_web tests/research_web/test_v3_feishu_ws_and_p0_queue.py -v`: `12 passed`
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk $PY -m pytest --confcutdir=tests/unit tests/unit/test_select_ci_pytest_shard.py tests/unit/test_ci_scope.py -v`: `36 passed`
- `node --test tests/javascript/actions_quota_governance.test.mjs tests/javascript/documentation_governance.test.mjs`: `38 passed, 0 failed`
- `$PY scripts/generate_py_file_index.py --check`: `Verified docs/generated/py_file_index.md`
- `node scripts/check_ui_tokens.mjs`: `PASS` (`barePx=6137 <= 6502`, `bareColor=143 <= 158`)
- `node scripts/check_documentation_governance.mjs --project .`: `PASS` (`violations: []`)
- `node scripts/check_research_architecture.mjs --project . --base origin/master`: `PASS` (`violations: []`)
- `node .agents/project-constraints.mjs --project . --base origin/master`: `PASS` (`violations: []`)

---

## 三、Gate 1 (Reviewer) & Gate 2 (Challenger) 审计与修复记录

- **Gate 1 (Test Writer & 门禁自检)**：已交付 `tests/research_web/test_v3_feishu_ws_and_p0_queue.py`（12 项离线用例）及 `319 -> 320` 分片登记；修复 `SW1_INDUSTRIES` 三元组解包、`_resolve_symbol_from_token` 分表独立容错及 `verification-workflow` 架构评审标记。
- **Gate 2 (Reviewer & Challenger 反例修复)**：
  1. `scripts/feishu_personal_bot.py`：拦截 `<= 0` 的买/卖/止损价（返回友好拒绝提示且不落库）；`_update_stop_loss_direct` 严格校验最新买卖单仍为未平仓 `buy`，并补充 `, rowid DESC` 打破同秒 `utc_now_iso()` 并列平局（`test_regression_closed_position_stop_loss_rejected_even_within_same_second`）；`_assemble_payload` 校验数字 `sum`/`seq`、`1 <= total <= 64`、`0 <= seq < total` 与分片完整性，`handle_ws_frame` 捕获畸形 `pbbp2` 帧不崩溃。
  2. `research_engine/knowledge/p0_l2_queue.py`：`hash(title)` 改为确定性 `sha256` 前缀；`_load_p0_candidates` 严格拒绝缺 `value_tier`/`priority` 的未分级条目；`sync_daily_zhiqiu_and_xhs_incremental` 合并 `doc_metadata_index` 与本地清单入队，并在调用 `audit_xhs_bloggers` 前校验 XHS 必需表结构（0 字节/缺表返回 `SKIPPED_XHS_SCHEMA_MISSING`）。
- **Gate 2 复审签字**：待复跑确认后归档。

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered Track V3-D offline tests in select_ci_pytest_shard.py (319->320) and mapped feishu_personal_bot.py, p0_l2_queue.py, and com.rwb.feishu-personal-bot.plist in ci_scope.py without changing CI workflow topology.","diagrams":[]} -->
