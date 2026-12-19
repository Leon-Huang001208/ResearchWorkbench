# 飞书卡片 V6（DataHub 统一路由、七大原生模型组合与资产诊断体系）结构评审记录

macOS Web。本次交付集成 Phase 1–3 飞书个人研究终端 V6 体系，并在既有 DataHub 边界内完成三项非冲突路由收口：
- `app/research_web/datahub/providers_global_indices.py`、`task_contracts.py`、`broker.py` 与 `providers.py`：保留冻结九指数 `global-v1` 契约，新增 `index_set="global-extended-v1"` 与单指数 `STAR_ALL`（`sh000680`）/ `HXC`（`usHXC`）路由，并将 `FTSE_A50` / `USDCNH` 接入有界异步 `fetch_sina_macro_quotes`；保留 `providers.py:591` `derivatives_data` 排除 `mysql` 的 `XAUUSD` 路由守卫不变。
- `app/research_web/datahub/providers_market_calendar.py`、`task_contracts.py` 与 `providers.py`：保留冻结 `OFFICIAL_SOURCES`（`fed_fomc`/`bls_cpi`/`bls_jobs`），新增 `scope="china_calendar"`（`cn_macro_lpr`、`cn_industry_summit`、`cn_ipo_schedule`）有界解析与 `get_economic_calendar` 路由。
- `research_engine/ops/` 与 `scripts/`：新增纯 stdlib/httpx `datahub_client.py`、SQLite 个人状态 `personal_state.py`、七大 MECE 原生组合引擎 `portfolio_mandates.py` 与原生指数/申万行业/自选诊断 `asset_diagnosis.py`（零 `app.research_web` 导入），并完成 `feishu_cards.py`、`market_briefs.py`、`decay_monitor.py`、`feishu_personal_bot.py` 与 `pit_lake_schedule.py`（14:30 组合卡）收口。

Product-Progress: not-required — 本次在既有 DataHub 业务工具、本地 PIT 研究湖与飞书个人机器人架构内扩展工具参数与卡片渲染，不新增独立常驻服务、第三方依赖、对外端口或新凭据后端。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在既有 DataHub global_indices 与 ext_official_schedule 边界内扩展 global-extended-v1（STAR_ALL/HXC）、FTSE_A50/USDCNH 新浪宏观快照及 china_calendar（LPR/峰会/新股）有界解析路由，并保持 providers.py:591 derivatives_data/mysql 守卫与 research_engine 零反向导入边界，不改变模块拓扑、凭据隔离或公开安装入口。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"仅由 export_runtime_tool_manifest() 同步生成 app/research_web/runtime/datahub-tools-schema.json 中 get_index_quote 与 get_economic_calendar 的枚举参数清单，保持 DSH 工具投影、guard.mjs 与 public-data.mjs 运行时拓扑和安全边界不变。","diagrams":[]} -->
