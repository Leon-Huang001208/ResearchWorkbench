# RSI Wave 8 结构复核与验收报告：管理员自助授权、M3 理论绩效与经典技术指标择时（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：功能开发与 macOS 本平台验收（不冒充 Windows/Linux 实机或跨平台 CI）。
- **分支与合并基线**：`feat/rsi-wave8-selfserve-perf-tech`（基线 `origin/master` `6a122af66`）。
- **三路无重叠合流**：
  1. **Track 1（主管理员自助授权与月度数据绑定）**：
     - `app/research_web/research_rsi/grants.py`：内置白名单 `SELF_SERVE_ALLOWED_RECIPIENTS`（`harness://builtin-agy` / `builtin-claude` / `builtin-codex`）、拒绝任意外部 URL、`limit_cents` 严格整型 `1..100000`、原子 `0o600` sidecar 写入、非密钥白名单投影 `serialize_admin_grant`，以及 `read_grant` 磁盘通配撤权即时遮蔽。
     - `app/research_web/research_draft_routes.py`：`_require_rsi_admin` 严格 fail-closed `403`（拒绝非管理员、禁用管理员、未认证/本机回退 `local_primary` 与 `X-RWB-Page-User`/`rwb_user` 伪造），新增 5 条 `/api/research/research-drafts/rsi-admin/grants*` 端点并强制校验本地 SQLite 事实仓存在性与血缘。
     - `app/research_web/ui_frontend/src/rsi/RsiAdminGrantDrawer.tsx` + `styles/rsi-admin-drawer.css` + `ResearchRsi.tsx`：V3 `GlassModal` 右侧抽屉挂载于项目页「更多来源 ⌄」及工作台 `⋯` 菜单，提供一键 `授权 AGY Neon（builtin-agy）`、撤权与 `H00922.CSI` 本地月度数据绑定/解绑。
  2. **Track 2（M3 策略理论绩效指标、分年度收益对照表与理论净值走势图）**：
     - `app/research_web/research_rsi/reproduction.py`：`compute_performance` 严格零前视 `target_weight_t * index_return_{t+1}`（忽略同月收益），优先读取冻结覆盖快照中的 `index_return` 并支持 8 字段广发五维度受 `as_of` 上界约束的 `readiness` 回退；缺期/断层/`<2` 期/爆仓/零波动/零基准回撤全部安全 fail-closed，兼容 `review.audit`。
     - `app/research_web/ui_frontend/src/rsi/RsiReproductionCompare.tsx` + `styles/rsi-workbench-m2m4.css` + `rsi-model.ts` + `ResearchRsi.tsx`：新增第 3 互动图表视图「理论净值走势」（策略理论净值 vs 买入持有基准虚线）、4 列 `--text-3xl` 理论绩效 KPI 细线带与无外框分年度收益对照表。
  3. **Track 3（经典技术指标择时第 5 套策略模板）**：
     - `app/research_web/research_rsi/strategy_templates.py` + `evidence.py`：新增 `RULE_TECH_INDICATOR = "technical_indicator_timing"`，支持 `mfi_14` / `rsi_14` / `macd_hist` / `ma_spread`、`threshold` / `sign` 双模式、`hold_in_band`、6 位小数确定性权重 `_quantize_weight`、单参数 `innovation` 与整页否定/同日执行冲突扫描。
     - `app/research_web/ui_frontend/src/rsi-model.ts` + `RsiFields.tsx` + `RsiReproductionCompare.tsx`：零运行期导入模型定义、M2/M3 参数面板与模板标签对齐（`经典技术指标择时`）。

## 元数据与治理同步

- CI 分片登记：`scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json`、`tests/javascript/actions_quota_governance.test.mjs`、`docs/actions-budget.md`（全量模块 `375 → 378`），不改工作流拓扑与时限。
- API 文档与架构映射：`app/research_web/api_parameter_docs.py`（补齐 `path:grant_id`、`path:binding_id`）、`docs/architecture/research-web/architecture-map.json`、`docs/architecture/research-web/04-api.md`、`docs/manual/*`、`outputs/research-web-architecture/*`（863 → 868 接口）、`docs/generated/py_file_index.md`、`docs/research-rsi.md`、`docs/research-web-ui.md`、`docs/DEVELOPMENT_MAP.md`、`docs/architecture/research-web/readme-review.json`。

## 本机验证与实跑证据

- **静态与架构门禁**：`check_ui_tokens.mjs`（`barePx=6119/6502`、`bareColor=143/158`，0 新增违规）、`dev_preview.py build-ui`（`ok: true`）、`check_layer_boundaries.py`（`scanned=884 rules=9 violations=0`）、`documentation_center.py --check`（`operations=868 parameters=956 drifts=[]`）、`check_doc_health.py --enforce-ratchet`（0 违规）、`check_documentation_governance.mjs`（0 违规）、`check_research_architecture.mjs --base origin/master`（0 违规）、`.agents/project-constraints.mjs --project . --base origin/master`（0 违规）、`generate_py_file_index.py --check`、`ruff` / `black` / `isort` / `mypy`、`git diff --check origin/master` 全部通过。
- **JavaScript 契约测试（`RWB_REQUIRE_SHELL_DIST=1`）**：全量 RSI + FinGPT 活图 + 路由 + Token + 架构 + 配额 + 文档治理套件 **301/301 PASS**。
- **隔离端口 `127.0.0.1:18188` 端到端真实 WorkDisk 9 字段实跑（已关停并清理 `/private/tmp/rwb-wave8-e2e-home`）**：
  - 通过 `ingest-workdisk-gf-full` 核验 APFS UUID（`2BC466D2-FD62-4395-86AC-45CFF653BC51`）导入 `H00922.CSI` 全 5/5 维度 9 字段（`152–155` 期、`2014-01 ~ 2026-11`），经 `POST /rsi-admin/grants/data-binding` 绑定至当前账号并完成 `gf_five_dim_dividend` 原版（80% 阈值，12 个月滚动分位，60 月窗口 `2021-12 ~ 2026-11`）与创新版（75% 阈值）复现对照。
  - **原版严格零前视理论绩效（`2022-12 ~ 2026-11`，48 个收益月 / 49 净值点）**：累计收益 `+22.16%`（买入持有基准 `+30.52%`）、策略年化 CAGR `+5.13%`（基准 `+6.88%`）、年化波动 `9.26%`（基准 `14.89%`）、最大回撤 `-8.31%`（基准 `-12.91%`，回撤压缩幅度 `+35.63%`）、夏普（`rf=0`）`0.55`；分年度收益对照：2022（1M）`-3.41%` vs `-3.79%`（超额 `+0.38%`）、2023（12M）`+9.18%` vs `+6.34%`（超额 `+2.84%`）、2024（12M）`+12.17%` vs `+18.76%`（超额 `-6.58%`）、2025（12M）`+3.56%` vs `+3.76%`（超额 `-0.21%`）、2026（11M）`-0.28%` vs `+3.53%`（超额 `-3.81%`）。
  - **Headless Chrome `1440×960@2x` 实屏核验**：完成 M3「理论净值走势 + 理论绩效 KPI + 分年度收益对照表」与 `⋯ → 授权与数据绑定` 抽屉（含页面内一键 `授权 AGY Neon（builtin-agy）` 生效验证）双屏验收，`consoleErrors=0`、`pageErrors=0`、`httpErrors=0`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用既有 ResearchRsi 壳层与 M2–M7 路由，新增 RsiAdminGrantDrawer 抽屉及纯 Token 样式 rsi-admin-drawer.css、扩展 RsiReproductionCompare 第三视图理论净值走势与分年度收益对照表、扩展 RsiFields/rsi-model 支持经典技术指标择时第 5 模板，未新增顶层路由、第三方依赖或外部状态库。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 research_draft_routes.py 挂接 5 条主管理员严格 fail-closed 403 的 /rsi-admin/grants* 接口并同步 api_parameter_docs.py、architecture-map.json 与文档中心（863→868 接口）；在 research_rsi/{grants,reproduction,strategy_templates,evidence}.py 内补齐白名单内置 Harness 授权、零前视理论绩效计算与经典技术指标择时第 5 模板，保持端口、安装流程与 ledger.py 8 位小数护栏不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单与权重表中登记 Wave 8 三项离线测试（test_rsi_admin_selfserve.py、test_rsi_m3_performance.py、test_rsi_tech_indicator_template.py，全量模块 375→378），同步 actions_quota_governance.test.mjs 与 docs/actions-budget.md，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"documentation_center.py --sync 仅同步了只读工具目录文档版本元数据，未变更 DataHub 数据源、提供方契约、月度存储 Schema 或工具集（保持 10 域 48 工具）。","diagrams":[]} -->
