# Research Workbench 新会话快速上下文索引（AI Coding Entrypoint）

本页用于新会话在 **1 次读取（<6 KB）** 内恢复核心架构、规则、子系统入口与常用验证命令，避免首轮全量通读 500+ KB 的历史追加文档。

> 机器可读快速恢复命令：
> - 全量摘要：`python3 scripts/context_bootstrap.py --json`
> - 按主题定向恢复：`python3 scripts/context_bootstrap.py --topic <datahub|pit|valuation|runtime|capabilities|ui|mcp|resident|ci>`
> - 大文件热点清单（提示使用行范围读取）：`python3 scripts/context_bootstrap.py --hotspots --top 15`

## 1. 必读权威边界（按任务按需读取）

| 主题 | 权威文件 | 读取建议 |
| --- | --- | --- |
| Agent 总规则与授权边界 | [AGENTS.md](../AGENTS.md) | 必读（交付、WorkDisk、测试留存、平台归属） |
| 前端 UI 视觉与组件硬标准 | [UI_STANDARDS.md](../UI_STANDARDS.md) | 仅改 `ui_frontend/` 或 `ui/` 前必读 |
| 系统分层与架构导航 | [architecture/research-web/README.md](architecture/research-web/README.md) | 改跨模块导入或新增公共能力前必读 |
| 数据源与取数口径 | [DATA_SOURCES.md](DATA_SOURCES.md) | 查询或接入金融数据前必读 |
| 架构总览 / 开发地图 / 流程 / CI 额度 | [ARCHITECTURE.md](ARCHITECTURE.md)、[DEVELOPMENT_MAP.md](DEVELOPMENT_MAP.md)、[AGENT_WORKFLOW.md](AGENT_WORKFLOW.md)、[actions-budget.md](actions-budget.md) | **单文件均 >90 KB，按章节搜索或用 `context_bootstrap.py --topic` 定位，切勿整篇通读** |

## 2. 核心子系统 → 源码入口 → 定点回归速查

| 子系统 | 权威源码入口 | 对应文档 | 最小定点验证 |
| --- | --- | --- | --- |
| **L0 公共金融内核** | `core/{symbols,performance,units,pit_time,financial_history,roe_history}.py` | [历史回放](research-web-history-replay.md) | `pytest tests/unit/test_core_financial_primitives.py` |
| **L1 DataHub & 本地仓** | `app/research_web/datahub/`、`local_store/` | [DataHub](research-web-datahub.md) | `pytest tests/research_web/test_v2_lake_dq_and_readthrough.py` |
| **L1 离线 PIT 实证湖 & 指挥舱** | `research_engine/`、`app/research_web/pit_lake.py`、`pit_cockpit_routes.py` | [历史回放](research-web-history-replay.md) | `pytest tests/research_web/test_v3_pit_cockpit_ui.py tests/unit/test_v3_alpha_regime_and_decay.py` |
| **L1 多用户个股估值试点** | `app/research_web/valuation.py`、`multiuser/{gateway,data_bridge}.py`、`scripts/rwb_data_bridge.py` | [API](architecture/research-web/04-api.md)、[安全验证](architecture/research-web/05-security-validation.md) | `pytest tests/research_web/test_asset_workspace.py tests/research_web/test_local_data_bridge.py` |
| **L2/L3 运行时与编排** | `app/research_web/{service,client,qa_execution}.py`、`runtime/`、`specialists/` | [运行时](architecture/research-web/02-research-runtime.md) | `pytest tests/research_web/test_specialists.py tests/research_web/test_alphadesk_qa.py` |
| **L3 能力中心 / Skills / 插件** | `app/research_web/{capabilities,skills,research_skills,plugins}/` | [能力合同](architecture/research-web/07-capabilities.md) | `pytest tests/research_web/test_capabilities.py tests/research_web/test_institute_taxonomy.py` |
| **前端壳层与 QA 前端** | `app/research_web/ui_frontend/src/`、`qa_frontend/`、`ui/` | [UI_STANDARDS.md](../UI_STANDARDS.md) | `pytest tests/research_web/test_shell_assets.py` + `node --test tests/javascript/research_web*.test.mjs` |
| **入站/出站 MCP** | `app/research_web/{mcp_facade,mcp_runtime,mcp_registry}/` | [入站 MCP](research-web-mcp-facade.md) | `pytest tests/research_web/test_mcp_facade_harness.py` |
| **常驻部署与生命周期** | `research_workbench_entrypoint/resident/`、`app/research_web/service_manager.py` | [安装说明](research-web-installation.md) | `pytest tests/research_web/test_resident_deploy.py` |

## 3. 每次交付的本地快环命令清单

1. **查找共享测试 Python**：`python3 scripts/research_web_test_env.py --check --json`
2. **基于当前 diff 选出最小测试范围**：`python3 scripts/ci_scope.py --local-diff --base master`
3. **架构分层与依赖门禁**：`python3 scripts/check_layer_boundaries.py --project .`
4. **刷新 Python 文件索引（新增/删改 `.py` 后）**：`python3 scripts/generate_py_file_index.py`
5. **文档治理与项目约束门**：
   - `node scripts/check_documentation_governance.mjs --project .`
   - `node .agents/project-constraints.mjs --project . --base <base-sha>`
6. **受管 Git 交付（macOS）**：
   - 建议先在功能工作树完成全部 lint/测试与独立评审，再一次性执行 `--prepare` → `--publish`，避免重复触发 WorkDisk 备份校验。
