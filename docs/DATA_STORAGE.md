# Research Workbench 数据存储设计文档

> 本文维护旧兼容 FastAPI／PostgreSQL 平台的存储合同。当前 Research Web 不以 PostgreSQL、pgvector 或 Alembic 为启动前提；当前产品数据归属见 [Research Web 架构](architecture/research-web/03-data-files.md)。

## 目录

1. [概述](#概述)
2. [PostgreSQL 表结构](#postgresql-表结构)
3. [数据契约](#数据契约)
4. [仓储接口](#仓储接口)
5. [仓储实现](#仓储实现)

---

## 概述

Research Workbench 使用 PostgreSQL + pgvector 作为主要数据存储，采用模块化单体架构，通过仓储模式实现数据访问。

### 核心设计原则

1. **JSONB 优先**: 使用 PostgreSQL JSONB 存储复杂对象
2. **向量支持**: 使用 pgvector 存储和搜索嵌入向量
3. **多租户**: 支持 team_id 和 project_id 字段进行多租户隔离
4. **时间戳**: 所有表包含 created_at 和 updated_at 字段
5. **软索引**: 通过索引优化常用查询性能

### 连接配置与运行时边界

资产快照 `as_of` 与事件 `event_time` 查询包含起止时刻。处理记录的 `first_seen_at` 下限也包含指定时刻。仓储层在 SQL 表达式上比较这些字段，分组计数仍由数据库完成，表和索引无需迁移。

- 桌面端标准事实源为用户自行安装的 PostgreSQL + pgvector；目标数据库还必须启用 PostgreSQL 自带的 `btree_gist`，供文本字段的 GiST 排他约束使用。`DATABASE_URL` 必须在启动前解析，桌面启动器不会回退至 SQLite。
- SQLAlchemy `engine` 与 `SessionLocal` 在设置初始化后按进程创建；配置页保存新的 `DATABASE_URL` 只会原子写入配置并要求重启，不会在当前进程热切换数据库。
- 启动连通性诊断按实际 SQLAlchemy 方言给出不含连接字符串、用户名、密码或主机名的修复提示；PostgreSQL 场景分别检查 `vector` 与 `btree_gist`，缺少任一扩展时在建表前进入可修复状态。
- SQLite 兼容逻辑仍仅服务于现有测试或非权威缓存路径，不是桌面端的规范持久化方案。

### Fact writer 与首页失效边界

- 行情、文档事件和主题 Observation 在自身事实事务内调用 `data_layer.repositories.market_home_invalidation.record_market_home_fact_update` 写入幂等失效 outbox；成功事实与失效记录一起提交，失败时一起回滚。
- 数据仓库不导入 `services`。`services.market_home_invalidation` 只协调收盘任务、快照物化和持久调度，不作为数据层 helper 的归属位置。
- `aware_utc` 统一旧 naive 时间戳和带时区时间戳的 UTC 表达，不改变已带时区的实际时刻。

---

## PostgreSQL 表结构

### 1. 核心事实层

#### entity（实体表）

| 字段 | 类型 | 说明 |
|------|------|------|
| entity_id | TEXT PK | 实体 ID |
| canonical_id | TEXT UNIQUE | 规范 ID |
| entity_type | TEXT | 实体类型 |
| canonical_name | TEXT | 规范名称 |
| aliases | JSONB | 别名列表 |
| vendor_ids | JSONB | 各供应商 ID 映射 |
| properties | JSONB | 属性字典 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

**索引**:
- idx_entity_canonical_id: canonical_id
- idx_entity_type: entity_type
- idx_entity_team_project: (team_id, project_id)

---

#### source_document（源文档表）

| 字段 | 类型 | 说明 |
|------|------|------|
| doc_id | TEXT PK | 文档 ID |
| source_type | TEXT | 来源类型 (news/report/...) |
| title | TEXT | 标题 |
| published_at | TIMESTAMPTZ | 发布时间 |
| source_name | TEXT | 来源名称 |
| content_hash | TEXT | 内容哈希 |
| rights_ref | TEXT | 版权引用 |
| parser_version | TEXT | 解析器版本 |
| object_uri | TEXT | 对象存储 URI |
| doc_metadata | JSONB | 文档元数据 |
| embedding | vector(1536) | 嵌入向量 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_document_source_type: source_type
- idx_document_published_at: published_at
- idx_document_team_project: (team_id, project_id)
- idx_document_embedding: USING hnsw (embedding vector_cosine_ops)

`DocumentRepositoryImpl` 通过 ORM 字段 `doc_metadata` 读写 `source_document` 元数据；更新已存在文档时会同步刷新 `content_hash`、`parser_version` 和 `object_uri`，避免同一 `doc_id` 的重新解析结果只更新标题正文而遗漏存储指针。

---

#### assertion（断言表）

| 字段 | 类型 | 说明 |
|------|------|------|
| assertion_id | TEXT PK | 断言 ID |
| subject_entity_id | TEXT FK | 主体实体 ID |
| predicate | TEXT | 谓词 |
| object_entity_id | TEXT | 对象实体 ID |
| object_value | JSONB | 对象值 |
| observed_at | TIMESTAMPTZ | 观察时间 |
| valid_from | TIMESTAMPTZ | 有效起始时间 |
| valid_to | TIMESTAMPTZ | 有效结束时间 |
| confidence | NUMERIC | 置信度 |
| source_doc_id | TEXT FK | 源文档 ID |
| source_span | JSONB | 源文本位置 |
| extractor_version | TEXT | 提取器版本 |
| reviewer_status | TEXT | 审核状态 (pending/approved/rejected) |
| reviewer | TEXT | 审核人 |
| reviewed_at | TIMESTAMPTZ | 审核时间 |
| trace_ref | TEXT | 推理追踪引用 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |

**索引**:
- idx_assertion_subject: subject_entity_id
- idx_assertion_source: source_doc_id
- idx_assertion_status: reviewer_status
- idx_assertion_team_project: (team_id, project_id)

---

#### canonical_event（规范事件表）

| 字段 | 类型 | 说明 |
|------|------|------|
| event_id | TEXT PK | 事件 ID |
| event_type | TEXT | 事件类型 |
| summary | TEXT | 摘要 |
| event_time | TIMESTAMPTZ | 事件时间 |
| impact_direction | TEXT | 影响方向 (bullish/bearish/neutral) |
| confidence | NUMERIC | 置信度 |
| needs_review | BOOLEAN | 是否需要审核 |
| source_doc_id | TEXT FK | 源文档 ID |
| payload | JSONB | 完整负载 |
| reviewer_status | TEXT | 审核状态 |
| reviewer | TEXT | 审核人 |
| reviewed_at | TIMESTAMPTZ | 审核时间 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_event_source: source_doc_id
- idx_event_time: event_time
- idx_event_team_project: (team_id, project_id)

---

#### reasoning_trace（推理追踪表）

| 字段 | 类型 | 说明 |
|------|------|------|
| trace_id | TEXT PK | 追踪 ID |
| request_type | TEXT | 请求类型 |
| question | TEXT | 问题 |
| subject_ids | JSONB | 主体 ID 列表 |
| retrieved_doc_ids | JSONB | 检索到的文档 ID 列表 |
| retrieved_assertion_ids | JSONB | 检索到的断言 ID 列表 |
| graph_paths | JSONB | 图路径 |
| intermediate_hypotheses | JSONB | 中间假设列表 |
| final_answer | TEXT | 最终答案 |
| provider | TEXT | 提供商 |
| model_name | TEXT | 模型名称 |
| prompt_version | TEXT | 提示版本 |
| total_latency_ms | INTEGER | 总延迟(ms) |
| total_tokens | INTEGER | 总 token 数 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_trace_request_type: request_type
- idx_trace_created_at: created_at DESC
- idx_trace_team_project: (team_id, project_id)

---

### 2. 资产分析层

#### asset_snapshot（资产分析快照表）

| 字段 | 类型 | 说明 |
|------|------|------|
| snapshot_id | TEXT PK | 快照 ID |
| canonical_id | TEXT | 规范 ID |
| as_of | TIMESTAMPTZ | 快照时间 |
| financial | JSONB | 财务数据 |
| fund_flow | JSONB | 资金流向 |
| price_volume | JSONB | 价量数据 |
| valuation | JSONB | 估值数据 |
| shareholder | JSONB | 股东数据 |
| industry | JSONB | 行业数据 |
| event_impact | JSONB | 事件影响 |
| macro_exposure | JSONB | 宏观敞口 |
| evidence_refs | JSONB | 证据引用列表 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_asset_snapshot_canonical_id: canonical_id
- idx_asset_snapshot_as_of: as_of
- idx_asset_snapshot_canonical_as_of: (canonical_id, as_of DESC)
- idx_asset_snapshot_team_project: (team_id, project_id)

---

#### stock_price_data（股票历史价格表）

| 字段 | 类型 | 说明 |
|------|------|------|
| price_id | TEXT PK | 价格 ID |
| code | TEXT | 股票代码 (如 600519.SH) |
| date | TEXT | 日期 (如 2024-05-01) |
| open | NUMERIC | 开盘价 |
| high | NUMERIC | 最高价 |
| low | NUMERIC | 最低价 |
| close | NUMERIC | 收盘价 |
| volume | NUMERIC | 成交量 |
| turnover | NUMERIC | 成交额 |
| data_source | TEXT | 数据来源 (manual/csv) |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_stock_price_code: code
- idx_stock_price_date: date

---

### 3. 基金智能层（MVP）

Fund Intelligence MVP 由 `data_layer/repositories/fund_repository.py` 管理，当前通过仓储 `ensure_schema()` 创建表；后续若进入正式迁移链，可迁入 Alembic 和全局 ORM 模型。

### 4. 资产观察与个人状态

资产观察不创建行情、净值或基金事实副本。`asset_registry` 保存稳定 canonical `asset_id`，`asset_identifier` 保存半开有效期的供应商代码；`watchlist_item` 只引用 canonical ID，因此代码换源或变更不会丢失列表归属。`AssetObservationRepository` 读取既有 `stock_*`、`index_*`、`etf_*`、`fund_*` 表来组合详情，只写下列个人状态表，且仅执行 `flush`，事务由 API 的 `get_db` 提交或回滚。

| 表 | 权威内容 | 关键约束 |
|---|---|---|
| `watchlist` | profile 下的命名列表与顺序 | `(profile_id, name)` 唯一 |
| `watchlist_item` | 列表中的 canonical asset、顺序和注释 | `(watchlist_id, asset_id)` 唯一 |
| `alert_rule` | metric/operator/threshold/unit/freshness/cooldown 与评估状态 | 只引用 `asset_registry.asset_id` |
| `alert_event` | false→true 边沿、确认与解决 | `dedupe_key` 唯一 |
| `notification` | 站内通知及可选桌面投递状态 | 桌面失败不删除站内记录 |

提醒评估将 stale、unavailable、quarantined、冲突质量标记与单位不匹配记录为非触发结果；持续为真不新增 Event，回到 false 时解决当前 Event，后续新边沿仍受上次触发 cooldown 约束。

#### fund_master（基金主数据表）

| 字段 | 类型 | 说明 |
|------|------|------|
| symbol | TEXT PK | 基金代码 |
| name | TEXT | 基金名称 |
| fund_type | TEXT | 基金类型 |
| management_company | TEXT | 管理人 |
| inception_date | DATE | 成立日期 |
| benchmark | TEXT | 业绩比较基准 |
| latest_size | FLOAT | 最新规模 |
| updated_at | TIMESTAMPTZ | 更新时间 |

#### fund_nav_daily（日净值表）

| 字段 | 类型 | 说明 |
|------|------|------|
| symbol | TEXT PK | 基金代码 |
| trading_day | DATE PK | 交易日 |
| unit_nav | FLOAT | 单位净值 |
| accumulated_nav | FLOAT | 累计净值 |
| daily_return | FLOAT | 日收益率 |
| updated_at | TIMESTAMPTZ | 更新时间 |

#### fund_holding_stock（基金股票持仓表）

| 字段 | 类型 | 说明 |
|------|------|------|
| symbol | TEXT PK | 基金代码 |
| report_date | DATE PK | 披露报告期 |
| stock_symbol | TEXT PK | 股票代码 |
| stock_name | TEXT | 股票名称 |
| industry | TEXT | 行业标签 |
| theme | TEXT | 主题标签 |
| weight | FLOAT | 持仓权重 |
| market_value | FLOAT | 持仓市值 |
| updated_at | TIMESTAMPTZ | 更新时间 |

#### fund_manager_tenure（基金经理任职表）

| 字段 | 类型 | 说明 |
|------|------|------|
| symbol | TEXT PK | 基金代码 |
| manager_id | TEXT PK | 基金经理 ID |
| manager_name | TEXT | 基金经理名称 |
| institution_name | TEXT | 所属机构 |
| tenure_start | DATE | 任职开始日期 |
| tenure_end | DATE | 任职结束日期 |
| updated_at | TIMESTAMPTZ | 更新时间 |

---

### 4. 市场结构化事实层 (RWB-AUTO-007)

#### stock_master（股票基础信息表）

| 字段 | 类型 | 说明 |
|------|------|------|
| symbol | TEXT PK | 股票代码 (如 600519.SH) |
| raw_code | TEXT | 纯数字代码 (如 600519) |
| name | TEXT | 公司名称 |
| exchange | TEXT | 交易所 (SH/SZ/BJ) |
| market | TEXT | 市场 (A-share/HK/US) |
| industry_level1 | TEXT | 一级行业 |
| industry_level2 | TEXT | 二级行业 |
| industry_level3 | TEXT | 三级行业 |
| list_date | TIMESTAMPTZ | 上市日期 |
| source | TEXT | 数据来源 |
| updated_at | TIMESTAMPTZ | 更新时间 |
| created_at | TIMESTAMPTZ | 创建时间 |

#### stock_daily_bar（日行情表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| symbol | TEXT | 股票代码 |
| trade_date | TIMESTAMPTZ | 交易日 |
| open | NUMERIC | 开盘价 |
| high | NUMERIC | 最高价 |
| low | NUMERIC | 最低价 |
| close | NUMERIC | 收盘价 |
| volume | NUMERIC | 成交量 |
| amount | NUMERIC | 成交额 |
| turnover | NUMERIC | 换手率 |
| source | TEXT | 数据来源 |
| raw_payload | JSONB | 原始数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**唯一约束**: (symbol, trade_date, source) → uq_stock_daily_bar_symbol_date_source

#### stock_quote_snapshot（实时行情快照表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| symbol | TEXT | 股票代码 |
| quote_time | TIMESTAMPTZ | 行情时间 |
| last_price | NUMERIC | 最新价 |
| change_pct | NUMERIC | 涨跌幅 |
| volume | NUMERIC | 成交量 |
| amount | NUMERIC | 成交额 |
| turnover | NUMERIC | 换手率 |
| pe | NUMERIC | 市盈率 |
| pb | NUMERIC | 市净率 |
| source | TEXT | 数据来源 |
| raw_payload | JSONB | 原始数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

#### stock_financial_metric（财务指标表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| symbol | TEXT | 股票代码 |
| report_date | TIMESTAMPTZ | 报告期 |
| report_type | TEXT | 类型 (annual/quarterly) |
| total_revenue | NUMERIC | 营业收入 |
| net_profit | NUMERIC | 净利润 |
| total_assets | NUMERIC | 总资产 |
| total_liabilities | NUMERIC | 总负债 |
| equity | NUMERIC | 净资产 |
| roe | NUMERIC | 净资产收益率 |
| roa | NUMERIC | 总资产收益率 |
| gross_margin | NUMERIC | 毛利率 |
| net_margin | NUMERIC | 净利率 |
| debt_ratio | NUMERIC | 资产负债率 |
| source | TEXT | 数据来源 |
| raw_payload | JSONB | 原始数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

#### stock_valuation（估值指标表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| symbol | TEXT | 股票代码 |
| as_of | TIMESTAMPTZ | 估值日期 |
| pe_ttm | NUMERIC | 市盈率 TTM |
| pe_dynamic | NUMERIC | 动态市盈率 |
| pb | NUMERIC | 市净率 |
| ps | NUMERIC | 市销率 |
| market_cap | NUMERIC | 总市值 |
| float_market_cap | NUMERIC | 流通市值 |
| source | TEXT | 数据来源 |
| raw_payload | JSONB | 原始数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

#### stock_shareholder（股东信息表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| symbol | TEXT | 股票代码 |
| report_date | TIMESTAMPTZ | 报告期 |
| holder_name | TEXT | 股东名称 |
| holder_rank | INTEGER | 排名 |
| shares | NUMERIC | 持股数量 |
| holding_pct | NUMERIC | 持股比例 |
| holder_type | TEXT | 股东类型 |
| source | TEXT | 数据来源 |
| raw_payload | JSONB | 原始数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

#### index_provider（指数发布方表）

| 字段 | 类型 | 说明 |
|------|------|------|
| provider_code | TEXT PK | 发布方代码 (CSI/CNI/HSI/WIND) |
| name | TEXT | 发布方名称 |
| official_site | TEXT | 官网 |
| source_priority | INTEGER | 数据源优先级 |
| raw_payload | JSONB | 原始数据 |
| updated_at | TIMESTAMPTZ | 更新时间 |
| created_at | TIMESTAMPTZ | 创建时间 |

#### index_master（指数主数据表）

| 字段 | 类型 | 说明 |
|------|------|------|
| index_id | TEXT PK | 规范指数 ID，如 CSI:000300 |
| provider_code | TEXT | 发布方代码 |
| official_code | TEXT | 官方代码 |
| wind_code | TEXT | Wind 代码 |
| name_cn | TEXT | 中文名称 |
| name_en | TEXT | 英文名称 |
| market | TEXT | 市场 |
| currency | TEXT | 币种 |
| category | TEXT | 指数类别 |
| launch_date | TIMESTAMPTZ | 发布日期 |
| base_date | TIMESTAMPTZ | 基日 |
| base_value | NUMERIC | 基点 |
| is_active | BOOLEAN | 是否启用 |
| raw_payload | JSONB | 原始数据 |
| updated_at | TIMESTAMPTZ | 更新时间 |
| created_at | TIMESTAMPTZ | 创建时间 |

**唯一约束**: (provider_code, official_code) → uq_index_master_provider_official_code

#### index_component_snapshot（指数成分权重快照表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| index_id | TEXT | 规范指数 ID |
| index_symbol | TEXT | 指数代码 |
| provider_code | TEXT | 发布方代码 |
| component_symbol | TEXT | 成分股代码 |
| component_name | TEXT | 成分股名称 |
| market | TEXT | 成分股市场 |
| weight | NUMERIC | 兼容旧字段的权重 |
| weight_pct | NUMERIC | 权重百分比 |
| rank | INTEGER | 权重排名 |
| as_of | TIMESTAMPTZ | 数据日期 |
| trade_date | TIMESTAMPTZ | 交易日 |
| source | TEXT | 数据来源 |
| source_scope | TEXT | 数据范围 (full/top10/legacy) |
| raw_payload | JSONB | 原始数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**唯一约束**: (index_id, trade_date, component_symbol, source) → uq_index_component_snapshot_identity

#### etf_master（ETF 主数据表）

| 字段 | 类型 | 说明 |
|------|------|------|
| etf_symbol | TEXT PK | ETF 代码 |
| name | TEXT | ETF 名称 |
| exchange | TEXT | 交易所 |
| market | TEXT | 市场 |
| fund_manager | TEXT | 基金管理人 |
| listed_date | TIMESTAMPTZ | 上市日期 |
| currency | TEXT | 币种 |
| status | TEXT | 状态 |
| raw_payload | JSONB | 原始数据 |
| updated_at | TIMESTAMPTZ | 更新时间 |
| created_at | TIMESTAMPTZ | 创建时间 |

#### index_etf_link（指数 ETF 跟踪关系表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| index_id | TEXT | 规范指数 ID |
| etf_symbol | TEXT | ETF 代码 |
| tracking_role | TEXT | 跟踪关系 |
| link_source | TEXT | 关系来源 |
| confidence | NUMERIC | 置信度 |
| raw_payload | JSONB | 原始数据 |
| updated_at | TIMESTAMPTZ | 更新时间 |
| created_at | TIMESTAMPTZ | 创建时间 |

**唯一约束**: (index_id, etf_symbol, link_source) → uq_index_etf_link_identity

#### etf_daily_metric（ETF 日度规模与资金流指标表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 ID |
| etf_symbol | TEXT | ETF 代码 |
| trade_date | TIMESTAMPTZ | 交易日 |
| nav | NUMERIC | 单位净值 |
| close | NUMERIC | 收盘价 |
| shares_outstanding | NUMERIC | 份额 |
| aum | NUMERIC | 规模 |
| turnover | NUMERIC | 成交额/换手指标 |
| premium_discount_pct | NUMERIC | 溢折价率 |
| net_flow_amount | NUMERIC | 净流入/流出金额 |
| source | TEXT | 数据来源 |
| raw_payload | JSONB | 原始数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**唯一约束**: (etf_symbol, trade_date, source) → uq_etf_daily_metric_symbol_date_source

指数成分、个股所属指数反查、指数 ETF 产品和 ETF 规模/流入流出均以数据库为长期事实表。Excel/Wind 工作簿只作为采集、快照和诊断入口；中证、国证、恒生等官网数据用于官方校验和补源，不直接覆盖主数据。当前已落地 `csindex_official_akshare`、`cnindex_official_akshare` 和 `wind_probe` 三类结构数据来源。

#### etl_run（ETL 运行记录表）

| 字段 | 类型 | 说明 |
|------|------|------|
| run_id | TEXT PK | 运行 ID |
| job_name | TEXT | 任务名称 |
| source | TEXT | 数据源 |
| status | TEXT | 状态 (running/success/failed/partial) |
| started_at | TIMESTAMPTZ | 开始时间 |
| finished_at | TIMESTAMPTZ | 完成时间 |
| items_fetched | INTEGER | 获取数量 |
| items_normalized | INTEGER | 标准化数量 |
| items_saved | INTEGER | 保存数量 |
| error_message | TEXT | 错误信息 |
| metadata | JSONB | 元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

---

### 4. 信号与决策层

#### alpha_signal（Alpha 信号表）

| 字段 | 类型 | 说明 |
|------|------|------|
| signal_id | TEXT PK | 信号 ID |
| discriminator | TEXT | 区分类型 (alpha_signal/event_alpha_signal) |
| subject_id | TEXT | 标的 ID |
| horizon | TEXT | 时间范围 |
| thesis | TEXT | 论点 |
| score | NUMERIC | 评分 |
| confidence | NUMERIC | 置信度 |
| scenario_refs | JSONB | 情景引用列表 |
| evidence_refs | JSONB | 证据引用列表 |
| status | TEXT | 状态 (research_only/...) |
| event_id | TEXT | 事件 ID (EventAlphaSignal) |
| event_type | TEXT | 事件类型 (EventAlphaSignal) |
| event_time | TIMESTAMPTZ | 事件时间 (EventAlphaSignal) |
| impact_path | JSONB | 影响路径 (EventAlphaSignal) |
| industry_impacts | JSONB | 行业影响 (EventAlphaSignal) |
| bullish_companies | JSONB | 看涨公司列表 (EventAlphaSignal) |
| bearish_companies | JSONB | 看跌公司列表 (EventAlphaSignal) |
| diffusion_stage | TEXT | 传播阶段 (EventAlphaSignal) |
| market_regime | TEXT | 市场状态 (EventAlphaSignal) |
| validation_status | TEXT | 验证状态 (EventAlphaSignal) |
| validation_metrics | JSONB | 验证指标 (EventAlphaSignal) |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

**索引**:
- idx_alpha_signal_subject_id: subject_id
- idx_alpha_signal_event_id: event_id
- idx_alpha_signal_team_project: (team_id, project_id)

---

#### trade_candidate（交易候选表）

| 字段 | 类型 | 说明 |
|------|------|------|
| candidate_id | TEXT PK | 候选 ID |
| signal_id | TEXT FK | 信号 ID |
| action | TEXT | 动作 (buy/sell/hold) |
| sizing_hint | NUMERIC | 仓位建议 |
| risk_notes | JSONB | 风险提示列表 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_trade_candidate_signal_id: signal_id
- idx_trade_candidate_team_project: (team_id, project_id)

---

#### agent_view（Agent 观点表）

| 字段 | 类型 | 说明 |
|------|------|------|
| view_id | TEXT PK | 观点 ID |
| agent_name | TEXT | Agent 名称 |
| agent_role | TEXT | Agent 角色 |
| target_id | TEXT | 目标 ID |
| view | TEXT | 观点内容 |
| thesis | TEXT | 论点 |
| confidence | NUMERIC | 置信度 |
| event_id | TEXT | 事件 ID |
| reasoning | JSONB | 推理链 |
| evidence_refs | JSONB | 证据引用列表 |
| tool_refs | JSONB | 工具引用列表 |
| memory_refs | JSONB | 记忆引用列表 |
| workflow_id | TEXT | 工作流 ID |
| evaluation | JSONB | 评估结果 |
| metadata | JSONB | 元数据 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

`AgentViewRepositoryImpl` 会把尚未迁入独立列的新观点扩展字段写入 `metadata._agent_view_extensions`，包括 `assumptions`、`risks`、`invalidation_triggers`、`recommended_next_checks`。读取时先在 JSONB/ORM 边界显式收窄为字典，再拆出扩展字段构造领域对象；这不改变表结构，但需要保留 `_agent_view_extensions` 键的兼容性。

**索引**:
- idx_agent_view_agent_role: agent_role
- idx_agent_view_target_id: target_id
- idx_agent_view_event_id: event_id
- idx_agent_view_team_project: (team_id, project_id)

---

#### blackboard_conflict（黑板冲突表）

| 字段 | 类型 | 说明 |
|------|------|------|
| conflict_id | TEXT PK | 冲突 ID |
| target_id | TEXT | 目标 ID |
| event_id | TEXT | 事件 ID |
| view_ids | JSONB | 观点 ID 列表 |
| summary | TEXT | 摘要 |
| severity | TEXT | 严重程度 |
| confidence | NUMERIC | 置信度 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_blackboard_conflict_target_id: target_id
- idx_blackboard_conflict_event_id: event_id
- idx_blackboard_conflict_team_project: (team_id, project_id)

---

#### timing_decision（择时决策表）

| 字段 | 类型 | 说明 |
|------|------|------|
| decision_id | TEXT PK | 决策 ID |
| signal_id | TEXT | 信号 ID |
| action | TEXT | 动作 (buy/sell/wait) |
| readiness_score | NUMERIC | 就绪评分 |
| market_regime | TEXT | 市场状态 |
| model_scores | JSONB | 各模型评分列表 |
| active_weights | JSONB | 活跃权重 |
| blockers | JSONB | 阻止因素列表 |
| rationale | JSONB | 理由列表 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_timing_decision_signal_id: signal_id
- idx_timing_decision_action: action
- idx_timing_decision_created_at: created_at DESC

---

#### signal_outcome（信号结果表）

| 字段 | 类型 | 说明 |
|------|------|------|
| outcome_id | TEXT PK | 结果 ID |
| event_id | TEXT | 事件 ID |
| signal_id | TEXT | 信号 ID |
| subject_id | TEXT | 标的 ID |
| event_date | TIMESTAMPTZ | 事件日期 |
| event_type | TEXT | 事件类型 |
| timing_action | TEXT | 择时动作 |
| entry_rule | TEXT | 入场规则 |
| horizon | TEXT | 时间范围 |
| benchmark | TEXT | 基准 |
| outcome_return | NUMERIC | 实际收益 |
| outcome_excess_return | NUMERIC | 超额收益 |
| max_drawdown | NUMERIC | 最大回撤 |
| decay | NUMERIC | 衰减 |
| failure_reason | TEXT | 失败原因 |
| lesson | TEXT | 教训 |
| evaluated_at | TIMESTAMPTZ | 评估时间 |
| metadata | JSONB | 元数据 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_signal_outcome_event_id: event_id
- idx_signal_outcome_signal_id: signal_id
- idx_signal_outcome_subject_id: subject_id
- idx_signal_outcome_event_type: event_type

---

### 4. 记忆与学习层

#### market_episode（市场事件记忆表）

| 字段 | 类型 | 说明 |
|------|------|------|
| episode_id | TEXT PK | 记忆 ID |
| event_id | TEXT | 事件 ID |
| event_type | TEXT | 事件类型 |
| market_regime | TEXT | 市场状态 |
| initial_reaction | TEXT | 初始反应 |
| outcome_horizon | TEXT | 结果时间范围 |
| outcome_return | NUMERIC | 结果收益 |
| outcome_excess_return | NUMERIC | 超额收益 |
| timing_action | TEXT | 择时动作 |
| signal_id | TEXT | 信号 ID |
| timing_decision_id | TEXT | 择时决策 ID |
| failed_reason | TEXT | 失败原因 |
| lesson | TEXT | 教训 |
| evidence_refs | JSONB | 证据引用列表 |
| metadata | JSONB | 元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_market_episode_event_type: event_type
- idx_market_episode_market_regime: market_regime

---

#### strategy_memory（策略记忆表）

| 字段 | 类型 | 说明 |
|------|------|------|
| strategy_id | TEXT PK | 策略 ID |
| signal_family | TEXT | 信号族 |
| market_regime | TEXT | 市场状态 |
| sample_size | INTEGER | 样本大小 |
| win_rate | NUMERIC | 胜率 |
| average_excess_return | NUMERIC | 平均超额收益 |
| sharpe_ratio | NUMERIC | 夏普比率 |
| notes | JSONB | 笔记列表 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_strategy_memory_signal_family: signal_family
- idx_strategy_memory_market_regime: market_regime

---

#### failure_memory（失败记忆表）

| 字段 | 类型 | 说明 |
|------|------|------|
| failure_id | TEXT PK | 失败 ID |
| source_id | TEXT | 来源 ID |
| failure_type | TEXT | 失败类型 |
| root_cause | TEXT | 根因 |
| corrective_action | TEXT | 纠正措施 |
| evidence_refs | JSONB | 证据引用列表 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_failure_memory_failure_type: failure_type
- idx_failure_memory_source_id: source_id

---

#### outcome_record（交易结果记录表）

| 字段 | 类型 | 说明 |
|------|------|------|
| outcome_id | TEXT PK | 结果 ID |
| signal_id | TEXT | 信号 ID |
| candidate_id | TEXT | 候选 ID |
| entry_time | TIMESTAMPTZ | 入场时间 |
| exit_time | TIMESTAMPTZ | 出场时间 |
| entry_price | NUMERIC | 入场价格 |
| exit_price | NUMERIC | 出场价格 |
| return_5d | NUMERIC | 5日收益 |
| return_20d | NUMERIC | 20日收益 |
| return_60d | NUMERIC | 60日收益 |
| benchmark_excess_return | NUMERIC | 基准超额收益 |
| thesis_success | BOOLEAN | 论点是否成功 |
| failure_classification | TEXT | 失败分类 |
| failure_notes | TEXT | 失败笔记 |
| thesis_text | TEXT | 论点文本 |
| propagation_path | JSONB | 传播路径 |
| market_regime | TEXT | 市场状态 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_outcome_record_signal_id: signal_id
- idx_outcome_record_candidate_id: candidate_id

---

### 5. 文档处理层 (v1)

#### document_v1（v1 统一文档表）

| 字段 | 类型 | 说明 |
|------|------|------|
| doc_id | TEXT PK | 文档 ID |
| doc_type | TEXT | 文档类型 |
| source_type | TEXT | 来源类型 |
| title | TEXT | 标题 |
| summary | TEXT | 摘要 |
| content | TEXT | 内容 |
| doc_metadata | JSONB | 文档元数据 |
| source_metadata | JSONB | 来源元数据 |
| classification | JSONB | 分类 |
| quality | JSONB | 质量评分 |
| evidence_profile | JSONB | 证据概况 |
| timeliness | JSONB | 时效性 |
| processing | JSONB | 处理状态 |
| review | JSONB | 审核状态 |
| extra | JSONB | 额外字段 |
| source_name | TEXT | 来源名称 |
| source_url | TEXT | 来源 URL |
| language | TEXT | 语言 |
| content_hash | TEXT | 内容哈希 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

**索引**:
- idx_document_v1_doc_type: doc_type
- idx_document_v1_source_type: source_type
- idx_document_v1_content_hash: content_hash

---

#### document_chunk_v1（文档分块表）

| 字段 | 类型 | 说明 |
|------|------|------|
| chunk_id | TEXT PK | 分块 ID |
| doc_id | TEXT FK | 文档 ID |
| chunk_index | INTEGER | 分块索引 |
| chunk_type | TEXT | 分块类型 |
| title | TEXT | 标题 |
| content | TEXT | 内容 |
| start_offset | INTEGER | 起始偏移 |
| end_offset | INTEGER | 结束偏移 |
| token_count | INTEGER | Token 数 |
| topics | JSONB | 主题列表 |
| entities | JSONB | 实体列表 |
| summary | TEXT | 摘要 |
| embedding | TEXT | 嵌入向量 |
| metadata | JSONB | 元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_document_chunk_v1_doc_id: doc_id

---

#### document_tag_v1（文档标签表）

| 字段 | 类型 | 说明 |
|------|------|------|
| tag_id | TEXT PK | 标签 ID |
| doc_id | TEXT FK | 文档 ID |
| tag | TEXT | 标签 |
| tag_type | TEXT | 标签类型 |
| confidence | NUMERIC | 置信度 |
| source | TEXT | 来源 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_document_tag_v1_doc_id: doc_id
- idx_document_tag_v1_tag: tag

---

#### document_summary_v1（文档摘要表）

| 字段 | 类型 | 说明 |
|------|------|------|
| summary_id | TEXT PK | 摘要 ID |
| doc_id | TEXT FK | 文档 ID |
| summary_type | TEXT | 摘要类型 |
| summary | TEXT | 摘要 |
| bullet_points | JSONB | 要点列表 |
| generator_version | TEXT | 生成器版本 |
| quality_score | NUMERIC | 质量评分 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_document_summary_v1_doc_id: doc_id

---

#### document_entity_mention_v1（实体提及表）

| 字段 | 类型 | 说明 |
|------|------|------|
| mention_id | TEXT PK | 提及 ID |
| doc_id | TEXT FK | 文档 ID |
| chunk_id | TEXT | 分块 ID |
| entity_id | TEXT FK | 实体 ID |
| entity_name | TEXT | 实体名称 |
| entity_type | TEXT | 实体类型 |
| start_offset | INTEGER | 起始偏移 |
| end_offset | INTEGER | 结束偏移 |
| context | TEXT | 上下文 |
| confidence | NUMERIC | 置信度 |
| is_primary | BOOLEAN | 是否主要实体 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_document_entity_mention_v1_doc_id: doc_id
- idx_document_entity_mention_v1_chunk_id: chunk_id
- idx_document_entity_mention_v1_entity_id: entity_id
- idx_document_entity_mention_v1_entity_type: entity_type

---

#### document_event_v1（文档事件表）

| 字段 | 类型 | 说明 |
|------|------|------|
| event_id | TEXT PK | 事件 ID |
| doc_id | TEXT FK | 文档 ID |
| canonical_event_id | TEXT FK | 规范事件 ID |
| event_type | TEXT | 事件类型 |
| event_time | TIMESTAMPTZ | 事件时间 |
| subject_entity | TEXT | 主体实体 |
| object_entity | TEXT | 对象实体 |
| event_summary | TEXT | 事件摘要 |
| impact_direction | TEXT | 影响方向 |
| evidence_text | TEXT | 证据文本 |
| confidence | NUMERIC | 置信度 |
| extra | JSONB | 额外字段 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_document_event_v1_doc_id: doc_id
- idx_document_event_v1_canonical_event_id: canonical_event_id
- idx_document_event_v1_event_type: event_type

---

#### crawl_run_v1（抓取运行记录表）

| 字段 | 类型 | 说明 |
|------|------|------|
| run_id | TEXT PK | 运行 ID |
| source_type | TEXT | 来源类型 |
| status | TEXT | 状态 |
| started_at | TIMESTAMPTZ | 开始时间 |
| completed_at | TIMESTAMPTZ | 结束时间 |
| success_count | INTEGER | 成功数 |
| failure_count | INTEGER | 失败数 |
| skipped_count | INTEGER | 跳过数 |
| error_log | TEXT | 错误日志 |
| config | JSONB | 配置 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_crawl_run_v1_source_type: source_type

---

#### source_cursor_v1（来源游标表）

| 字段 | 类型 | 说明 |
|------|------|------|
| cursor_id | TEXT PK | 游标 ID |
| source_type | TEXT | 来源类型 |
| source_name | TEXT | 来源名称 |
| last_successful_crawl_time | TIMESTAMPTZ | 上次成功抓取时间 |
| last_source_doc_id | TEXT | 上次源文档 ID |
| lookback_window_minutes | INTEGER | 回溯窗口(分钟) |
| consecutive_failures | INTEGER | 连续失败数 |
| is_paused | BOOLEAN | 是否暂停 |
| config | JSONB | 配置 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

**索引**:
- idx_source_cursor_v1_source_type: source_type

---

#### report_run_v1（报告运行记录表）

| 字段 | 类型 | 说明 |
|------|------|------|
| run_id | TEXT PK | 运行 ID |
| report_type | TEXT | 报告类型 |
| report_template | TEXT | 报告模板 |
| status | TEXT | 状态 |
| config | JSONB | 配置 |
| document_ids | JSONB | 文档 ID 列表 |
| signal_ids | JSONB | 信号 ID 列表 |
| output_path | TEXT | 输出路径 |
| error_log | TEXT | 错误日志 |
| started_at | TIMESTAMPTZ | 开始时间 |
| completed_at | TIMESTAMPTZ | 结束时间 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_report_run_v1_report_type: report_type

---

### 6. 摄取与队列层

#### ingestion_queue_item（摄取队列项表）

| 字段 | 类型 | 说明 |
|------|------|------|
| item_id | TEXT PK | 项 ID |
| source_type | TEXT | 来源类型 |
| source_id | TEXT | 来源 ID |
| raw_content | TEXT | 原始内容 |
| title | TEXT | 标题 |
| url | TEXT | URL |
| priority | INTEGER | 优先级 |
| status | TEXT | 状态 (pending/processing/completed/failed) |
| retry_count | INTEGER | 重试次数 |
| max_retries | INTEGER | 最大重试次数 |
| failure_reason | TEXT | 失败原因 |
| created_at | TIMESTAMPTZ | 创建时间 |
| processed_at | TIMESTAMPTZ | 处理时间 |
| dedup_hash | TEXT | 去重哈希 |

**索引**:
- idx_ingestion_queue_item_source_type: source_type
- idx_ingestion_queue_item_status: status
- idx_ingestion_queue_item_dedup_hash: dedup_hash

`processed_at` 表示最近一次被 Worker 认领或完成失败处理的时间：出队进入 `processing` 时写入，失败后可重试回到 `pending` 时清空，永久失败时记录最终失败时间。`KnowledgeWorker` 的卡死恢复同时检查 `processed_at` 和旧数据的 `created_at`。

---

#### pdf_artifact_v1（PDF 制品表）

| 字段 | 类型 | 说明 |
|------|------|------|
| pdf_id | TEXT PK | PDF 制品 ID |
| source_obj_id | TEXT | 来源对象 ID |
| file_path | TEXT | 文件路径 |
| file_name | TEXT | 文件名 |
| file_size_bytes | INTEGER | 文件大小 |
| file_hash_sha256 | TEXT | 文件 SHA-256 哈希 |
| source_type | TEXT | 来源类型 |
| source_name | TEXT | 来源名称 |
| source_broker | TEXT | 券商名 |
| source_url | TEXT | 来源 URL |
| fetch_timestamp | TIMESTAMPTZ | 获取时间 |
| parse_version | TEXT | 解析版本号 |
| parse_status | TEXT | 解析状态 (pending/success/error) |
| parse_error | TEXT | 解析错误信息 |
| markdown_path | TEXT | Markdown 输出路径 |
| raw_text_path | TEXT | 原始文本输出路径 |
| page_count | INTEGER | 页数 |
| token_count | INTEGER | Token 数 |
| quality_score | NUMERIC | 质量评分 |
| has_tables | BOOLEAN | 是否含表格 |
| has_images | BOOLEAN | 是否含图片 |
| has_code_blocks | BOOLEAN | 是否含代码块 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

**索引**:
- idx_pdf_artifact_v1_source_type: source_type
- idx_pdf_artifact_v1_parse_status: parse_status
- idx_pdf_artifact_v1_file_hash: file_hash_sha256

PDF 制品由爬虫下载时自动注册（`ReportProcessor._download_and_record_pdf()`），由 `CrawlScheduler` 每 5 分钟通过 `PDFConversionService` 自动转换。

---

### 7. 决策与审核层

#### decision_workspace（决策工作表）

| 字段 | 类型 | 说明 |
|------|------|------|
| workspace_id | TEXT PK | 工作区 ID |
| workspace_date | TIMESTAMPTZ | 工作区日期 |
| status | TEXT | 状态 (open/closed) |
| candidate_ids | JSONB | 候选 ID 列表 |
| team_id | TEXT | 团队 ID |
| created_at | TIMESTAMPTZ | 创建时间 |
| created_by | TEXT | 创建人 |
| closed_at | TIMESTAMPTZ | 关闭时间 |
| notes | TEXT | 笔记 |

**索引**:
- idx_decision_workspace_date: workspace_date
- idx_decision_workspace_status: status

---

#### analyst_decision（分析师决策表）

| 字段 | 类型 | 说明 |
|------|------|------|
| decision_id | TEXT PK | 决策 ID |
| workspace_id | TEXT FK | 工作区 ID |
| candidate_id | TEXT | 候选 ID |
| candidate_type | TEXT | 候选类型 |
| previous_status | TEXT | 之前状态 |
| final_action_type | TEXT | 最终动作类型 |
| action_by | TEXT | 操作人 |
| action_at | TIMESTAMPTZ | 操作时间 |
| rationale | TEXT | 理由 |
| changes | JSONB | 变更 |
| revision_history | JSONB | 修订历史 |
| is_closed | BOOLEAN | 是否关闭 |

**索引**:
- idx_analyst_decision_workspace_id: workspace_id
- idx_analyst_decision_candidate_id: candidate_id

---

#### decision_audit（决策审计表）

| 字段 | 类型 | 说明 |
|------|------|------|
| audit_id | TEXT PK | 审计 ID |
| decision_id | TEXT FK | 决策 ID |
| action | TEXT | 动作 |
| actor | TEXT | 操作者 |
| timestamp | TIMESTAMPTZ | 时间戳 |
| before_state | JSONB | 之前状态 |
| after_state | JSONB | 之后状态 |
| ip_address | TEXT | IP 地址 |
| user_agent | TEXT | 用户代理 |

**索引**:
- idx_decision_audit_decision_id: decision_id
- idx_decision_audit_timestamp: timestamp

---

#### post_mortem_record（决策复盘表）

| 字段 | 类型 | 说明 |
|------|------|------|
| post_mortem_id | TEXT PK | 复盘 ID |
| decision_id | TEXT FK | 决策 ID |
| original_decision | TEXT | 原始决策 |
| realized_outcome | TEXT | 实际结果 |
| outcome_metrics | JSONB | 结果指标 |
| learning_points | TEXT | 学习要点 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |
| linked_signal_accuracy | NUMERIC | 关联信号准确率 |

**索引**:
- idx_post_mortem_decision_id: decision_id

---

#### audit_log（审计日志表）

| 字段 | 类型 | 说明 |
|------|------|------|
| log_id | TEXT PK | 日志 ID |
| entity_type | TEXT | 实体类型 |
| entity_id | TEXT | 实体 ID |
| action | TEXT | 动作 |
| actor | TEXT | 操作者 |
| details | JSONB | 详情 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_audit_log_entity_type: entity_type
- idx_audit_log_entity_id: entity_id

---

### 8. 模拟与回测层

#### paper_portfolio（模拟组合表）

| 字段 | 类型 | 说明 |
|------|------|------|
| portfolio_id | TEXT PK | 组合 ID |
| proposal_id | TEXT | 提案 ID |
| name | TEXT | 名称 |
| status | TEXT | 状态 |
| assumptions | JSONB | 假设 |
| current_snapshot | JSONB | 当前快照 |
| snapshots | JSONB | 快照列表 |
| rebalance_events | JSONB | 调仓事件列表 |
| metadata | JSONB | 元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_paper_portfolio_proposal_id: proposal_id

---

#### simulation_result（模拟结果表）

| 字段 | 类型 | 说明 |
|------|------|------|
| result_id | TEXT PK | 结果 ID |
| portfolio_id | TEXT FK | 组合 ID |
| name | TEXT | 名称 |
| mode | TEXT | 模式 (replay/...) |
| assumptions | JSONB | 假设 |
| performance | JSONB | 表现 |
| benchmark_comparisons | JSONB | 基准比较列表 |
| nav_series | JSONB | 净值序列 |
| rebalance_count | INTEGER | 调仓次数 |
| total_turnover | NUMERIC | 总换手率 |
| metadata | JSONB | 元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_simulation_result_portfolio_id: portfolio_id

---

#### replay_job（回放任务表）

| 字段 | 类型 | 说明 |
|------|------|------|
| job_id | TEXT PK | 任务 ID |
| name | TEXT | 名称 |
| description | TEXT | 描述 |
| event_filter | JSONB | 事件过滤 |
| max_events | INTEGER | 最大事件数 |
| status | TEXT | 状态 |
| created_at | TIMESTAMPTZ | 创建时间 |
| completed_at | TIMESTAMPTZ | 完成时间 |

**索引**:
- idx_replay_job_status: status

---

#### replay_result（回放结果表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | TEXT PK | 结果 ID |
| job_id | TEXT FK | 任务 ID |
| event_id | TEXT | 事件 ID |
| signal_id | TEXT | 信号 ID |
| outcome_id | TEXT | 结果 ID |
| event_type | TEXT | 事件类型 |
| source_type | TEXT | 来源类型 |
| signal_score | NUMERIC | 信号评分 |
| signal_confidence | NUMERIC | 信号置信度 |
| timing_action | TEXT | 择时动作 |
| outcome_return | NUMERIC | 结果收益 |
| outcome_excess_return | NUMERIC | 超额收益 |
| max_drawdown | NUMERIC | 最大回撤 |
| decay | NUMERIC | 衰减 |
| error | TEXT | 错误 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_replay_result_job_id: job_id

---

#### portfolio_proposal（组合提案表）

| 字段 | 类型 | 说明 |
|------|------|------|
| proposal_id | TEXT PK | 提案 ID |
| name | TEXT | 名称 |
| candidates | JSONB | 候选列表 |
| allocations | JSONB | 分配方案 |
| constraints_applied | JSONB | 应用的约束列表 |
| excluded_signals | JSONB | 排除的信号列表 |
| rationale | JSONB | 理由 |
| team_id | TEXT | 团队 ID |
| project_id | TEXT | 项目 ID |
| created_at | TIMESTAMPTZ | 创建时间 |

---

### 9. 治理与监控层

#### strategy_version（策略版本表）

| 字段 | 类型 | 说明 |
|------|------|------|
| version_id | TEXT PK | 版本 ID |
| component_type | TEXT | 组件类型 |
| component_name | TEXT | 组件名称 |
| version_number | INTEGER | 版本号 |
| description | TEXT | 描述 |
| config | JSONB | 配置 |
| content_hash | TEXT | 内容哈希 |
| parent_version_id | TEXT | 父版本 ID |
| is_active | BOOLEAN | 是否活跃 |
| created_at | TIMESTAMPTZ | 创建时间 |
| created_by | TEXT | 创建人 |
| tags | JSONB | 标签列表 |

**索引**:
- idx_strategy_version_component_type: component_type
- idx_strategy_version_component_name: component_name

---

#### experiment_record（实验记录表）

| 字段 | 类型 | 说明 |
|------|------|------|
| experiment_id | TEXT PK | 实验 ID |
| name | TEXT | 名称 |
| description | TEXT | 描述 |
| strategy_version_ids | JSONB | 策略版本 ID 列表 |
| experiment_type | TEXT | 实验类型 |
| entity_id | TEXT | 实体 ID |
| metrics | JSONB | 指标 |
| status | TEXT | 状态 |
| started_at | TIMESTAMPTZ | 开始时间 |
| completed_at | TIMESTAMPTZ | 完成时间 |
| tags | JSONB | 标签列表 |
| metadata | JSONB | 元数据 |

资源监控事件在 `metadata.dedupe_key` 记录稳定来源；同一键的每个已解决周期使用新的确定性 `alert_id`，并发主键冲突以独立读取事务返回已有未解决记录。未解决事件的升级仅条件更新 severity、标题、描述、阈值和 metadata，绝不改写 `status`、`acknowledged_at` 或 `resolved_at`。

**索引**:
- idx_experiment_record_entity_id: entity_id
- idx_experiment_record_status: status

---

#### health_metrics（健康指标表）

| 字段 | 类型 | 说明 |
|------|------|------|
| metric_id | TEXT PK | 指标 ID |
| subsystem | TEXT | 子系统 |
| timestamp | TIMESTAMPTZ | 时间戳 |
| throughput | NUMERIC | 吞吐量 |
| error_rate | NUMERIC | 错误率 |
| avg_latency_ms | NUMERIC | 平均延迟(ms) |
| p99_latency_ms | NUMERIC | 99分位延迟(ms) |
| queue_depth | INTEGER | 队列深度 |
| items_processed | INTEGER | 处理项目数 |
| items_failed | INTEGER | 失败项目数 |
| extra | JSONB | 额外字段 |

**索引**:
- idx_health_metrics_subsystem: subsystem
- idx_health_metrics_timestamp: timestamp

---

#### drift_report（漂移报告表）

| 字段 | 类型 | 说明 |
|------|------|------|
| report_id | TEXT PK | 报告 ID |
| dimension | TEXT | 维度 |
| timestamp | TIMESTAMPTZ | 时间戳 |
| baseline_window_start | TIMESTAMPTZ | 基准窗口开始 |
| baseline_window_end | TIMESTAMPTZ | 基准窗口结束 |
| current_window_start | TIMESTAMPTZ | 当前窗口开始 |
| current_window_end | TIMESTAMPTZ | 当前窗口结束 |
| drift_score | NUMERIC | 漂移评分 |
| is_drift | BOOLEAN | 是否漂移 |
| threshold | NUMERIC | 阈值 |
| baseline_distribution | JSONB | 基准分布 |
| current_distribution | JSONB | 当前分布 |
| details | JSONB | 详情 |

**索引**:
- idx_drift_report_dimension: dimension
- idx_drift_report_timestamp: timestamp

---

#### alert_threshold（告警阈值表）

| 字段 | 类型 | 说明 |
|------|------|------|
| threshold_id | TEXT PK | 阈值 ID |
| name | TEXT | 名称 |
| subsystem | TEXT | 子系统 |
| dimension | TEXT | 维度 |
| metric_field | TEXT | 指标字段 |
| operator | TEXT | 操作符 (gte/lte/...) |
| value | NUMERIC | 值 |
| severity | TEXT | 严重程度 (warning/critical) |
| cooldown_minutes | INTEGER | 冷却时间(分钟) |
| enabled | BOOLEAN | 是否启用 |

---

#### alert_payload（告警记录见表）

| 字段 | 类型 | 说明 |
|------|------|------|
| alert_id | TEXT PK | 告警 ID |
| threshold_id | TEXT FK | 阈值 ID |
| severity | TEXT | 严重程度 |
| status | TEXT | 状态 (open/acknowledged/resolved) |
| subsystem | TEXT | 子系统 |
| dimension | TEXT | 维度 |
| title | TEXT | 标题 |
| description | TEXT | 描述 |
| observed_value | NUMERIC | 观察值 |
| threshold_value | NUMERIC | 阈值 |
| triggered_at | TIMESTAMPTZ | 触发时间 |
| acknowledged_at | TIMESTAMPTZ | 确认时间 |
| resolved_at | TIMESTAMPTZ | 解决时间 |
| metadata | JSONB | 元数据 |

**索引**:
- idx_alert_payload_threshold_id: threshold_id
- idx_alert_payload_status: status
- idx_alert_payload_triggered_at: triggered_at

---

#### incident_record（事件记录表）

| 字段 | 类型 | 说明 |
|------|------|------|
| incident_id | TEXT PK | 事件 ID |
| alert_id | TEXT FK | 告警 ID |
| subsystem | TEXT | 子系统 |
| severity | TEXT | 严重程度 |
| title | TEXT | 标题 |
| description | TEXT | 描述 |
| detected_at | TIMESTAMPTZ | 检测时间 |
| resolved_at | TIMESTAMPTZ | 解决时间 |
| resolution_notes | TEXT | 解决笔记 |
| metadata | JSONB | 元数据 |

**索引**:
- idx_incident_record_alert_id: alert_id
- idx_incident_record_subsystem: subsystem
- idx_incident_record_detected_at: detected_at

---

### 10. 产业链层

#### temporal_relation（时间化产业链关系表）

| 字段 | 类型 | 说明 |
|------|------|------|
| relation_id | TEXT PK | 关系 ID |
| from_entity_id | TEXT | 起始实体 ID |
| to_entity_id | TEXT | 目标实体 ID |
| relationship_type | TEXT | 关系类型 |
| strength | NUMERIC | 强度 |
| valid_from | TIMESTAMPTZ | 有效起始时间 |
| valid_to | TIMESTAMPTZ | 有效结束时间 |
| chain_position | TEXT | 产业链位置 |
| industry | TEXT | 行业 |
| metadata | JSONB | 元数据 |
| evidence_refs | JSONB | 证据引用列表 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**:
- idx_temporal_relation_from_entity: from_entity_id
- idx_temporal_relation_to_entity: to_entity_id
- idx_temporal_relation_type: relationship_type
- idx_temporal_relation_industry: industry
- idx_temporal_relation_valid_period: (valid_from, valid_to)

---

### Wind 专业数据表（`010_add_wind_data_tables.py`）

#### wind_consensus_estimate（一致预期表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增主键 |
| symbol | TEXT | 证券代码 |
| trade_date | TIMESTAMPTZ | 交易日期 |
| cons_net_profit | NUMERIC | 一致预期净利润 |
| cons_eps | NUMERIC | 一致预期 EPS |
| cons_revenue | NUMERIC | 一致预期营收 |
| target_price | NUMERIC | 目标价 |
| rating | NUMERIC | 综合评级 |
| rating_num | INTEGER | 评级机构数 |
| source | TEXT | 数据来源 (wind) |
| raw_payload | JSON | 原始载荷 |
| created_at | TIMESTAMPTZ | 创建时间 |

唯一约束: `(symbol, trade_date, source)`

#### wind_margin_trading（融资融券表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增主键 |
| symbol | TEXT | 证券代码 |
| trade_date | TIMESTAMPTZ | 交易日期 |
| margin_balance | NUMERIC | 融资余额 |
| short_balance | NUMERIC | 融券余额 |
| margin_buy | NUMERIC | 融资买入额 |
| margin_repay | NUMERIC | 融资偿还额 |
| short_sell_vol | NUMERIC | 融券卖出量 |
| short_repay_vol | NUMERIC | 融券偿还量 |
| source | TEXT | 数据来源 (wind) |
| raw_payload | JSON | 原始载荷 |
| created_at | TIMESTAMPTZ | 创建时间 |

唯一约束: `(symbol, trade_date, source)`

#### wind_block_trade（龙虎榜表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增主键 |
| symbol | TEXT | 证券代码 |
| trade_date | TIMESTAMPTZ | 交易日期 |
| lhb_buy_amt | NUMERIC | 龙虎榜买入额 |
| lhb_sell_amt | NUMERIC | 龙虎榜卖出额 |
| lhb_buy_seat | TEXT | 买入席位 |
| lhb_sell_seat | TEXT | 卖出席位 |
| source | TEXT | 数据来源 (wind) |
| raw_payload | JSON | 原始载荷 |
| created_at | TIMESTAMPTZ | 创建时间 |

唯一约束: `(symbol, trade_date, source)`

#### wind_daily_bar（日行情表，含 Wind 独有字段）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增主键 |
| symbol | TEXT | 证券代码 |
| trade_date | TIMESTAMPTZ | 交易日期 |
| open | NUMERIC | 开盘价 |
| high | NUMERIC | 最高价 |
| low | NUMERIC | 最低价 |
| close | NUMERIC | 收盘价 |
| volume | NUMERIC | 成交量 |
| amount | NUMERIC | 成交额 |
| turnover | NUMERIC | 换手率 |
| adj_close | NUMERIC | 复权收盘价 |
| adj_factor | NUMERIC | 复权因子 |
| vwap | NUMERIC | 均价 |
| pct_change | NUMERIC | 涨跌幅 |
| amplitude | NUMERIC | 振幅 |
| source | TEXT | 数据来源 (wind) |
| raw_payload | JSON | 原始载荷 |
| created_at | TIMESTAMPTZ | 创建时间 |

唯一约束: `(symbol, trade_date, source)`

---

### 5. 动态多因子表 (`011_add_factor_store_tables.py`)

#### factor_definition（因子定义表）

| 字段 | 类型 | 说明 |
|------|------|------|
| factor_id | TEXT PK | 因子 ID |
| name | TEXT NOT NULL | 因子名称 |
| category | TEXT NOT NULL | 类别（value/quality/growth/momentum/reversal/risk/liquidity/flow/sentiment/crowding/event/narrative/timing）|
| direction | TEXT NOT NULL | 方向（positive/negative/neutral）|
| description | TEXT | 描述 |
| version | TEXT | 版本号 |
| horizon_days | INTEGER | 预测周期（天）|
| refresh_frequency | TEXT | 更新频率（1d/1w/1m）|
| meta | JSONB | 扩展元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

**索引**: idx_factor_definition_category ON category

#### factor_value（因子值表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | SERIAL PK | 自增 ID |
| factor_id | TEXT NOT NULL | 因子 ID |
| subject_id | TEXT NOT NULL | 标的 ID |
| as_of_date | DATE NOT NULL | 观测日期 |
| value | NUMERIC | 因子值 |
| available_at | TIMESTAMPTZ | 可用时间 |
| source | TEXT | 数据来源 |
| meta | JSONB | 扩展元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

唯一约束: `(factor_id, subject_id, as_of_date)`
索引: idx_factor_value_factor_id, idx_factor_value_subject_id, idx_factor_value_as_of_date

#### factor_evaluation（因子评估表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | SERIAL PK | 自增 ID |
| factor_id | TEXT NOT NULL | 因子 ID |
| as_of_date | DATE | 评估日期 |
| horizon_days | INTEGER | 预测周期（天）|
| sample_size | INTEGER | 样本量 |
| coverage | FLOAT | 覆盖率 |
| ic | FLOAT | Information Coefficient |
| rank_ic | FLOAT | Rank IC (Spearman) |
| decile_spread | FLOAT | 十分位收益差 |
| meta | JSONB | 扩展元数据 |
| created_at | TIMESTAMPTZ | 创建时间 |

唯一约束: `(factor_id, as_of_date, horizon_days)`
索引: idx_factor_evaluation_factor_id, idx_factor_evaluation_as_of_date

#### dynamic_factor_weight（动态因子权重表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | SERIAL PK | 自增 ID |
| as_of_date | DATE | 权重日期 |
| lookback_periods | INTEGER | 回看周期数 |
| metric | TEXT | 指标名称（ic/rank_ic）|
| weights | JSONB | 因子权重映射 |
| raw_scores | JSONB | 原始评分映射 |
| created_at | TIMESTAMPTZ | 创建时间 |

索引: idx_dynamic_factor_weight_as_of_date, idx_dynamic_factor_weight_metric

---

#### industry_chain（产业链表）

| 字段 | 类型 | 说明 |
|------|------|------|
| chain_id | TEXT PK | 产业链 ID |
| name | TEXT | 名称 |
| industry | TEXT | 行业 |
| nodes | JSONB | 节点列表 |
| relations | JSONB | 关系列表 |
| as_of | TIMESTAMPTZ | 时间戳 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

**索引**:
- idx_industry_chain_industry: industry
- idx_industry_chain_as_of: as_of

---

## 数据契约

### 概述

所有数据契约定义在 `core/contracts/` 目录下，使用 Pydantic v2 实现。

### 核心契约模块

| 模块 | 说明 |
|------|------|
| ids.py | CanonicalId |
| documents.py | DocumentEnvelope |
| documents_v1.py | v1 文档系列契约 (DocumentV1, DocumentChunkV1, 等) |
| assertions.py | Assertion |
| events.py | CanonicalEvent |
| assets.py | AssetAnalysisSnapshot, AssetAnalysisCard, 等 |
| signals.py | AlphaSignal, EventAlphaSignal, TradeCandidate |
| outcomes.py | SignalOutcome |
| outcome_journal.py | TradeOutcome, FailureClassification, SimilarCase, WeeklyReviewReport |
| timing_engine.py | TimingFactors, EventStudyMetrics, ReadinessScore |
| decision_console.py | AnalystDecision, DecisionAudit, DecisionWorkspace, PostMortemRecord |
| review_framework.py | ReviewPosition, EvidenceReference, ReviewCard, CognitiveBlackboard, ConflictDetectionSummary |
| governance.py | StrategyVersion, ExperimentRecord, GovernanceMetadata, GovernanceReport, RollbackRequest, RollbackResult, ExperimentComparison, ExperimentCompareRequest, StrategyVersionCreateRequest, StrategyVersionSummary, ExperimentMetricDiff |
| monitoring.py | HealthMetrics, Subsystem, SubsystemHealthSummary, SystemHealthDashboard, AlertThreshold, AlertThresholdCreateRequest, AlertThresholdUpdateRequest, AlertPayload, AlertSeverity, AlertStatus, DriftCheckRequest, DriftDimension, DriftReport, IncidentRecord, IncidentResolveRequest, HealthMetricsSubmitRequest |
| paper_trading.py | PaperPortfolio, PortfolioSnapshot, PositionSnapshot, SimulationAssumptions, SimulationMode, SimulationResult, BenchmarkComparison, RebalanceEvent, RebalanceTrigger, TransactionCost |
| portfolio.py | PortfolioCandidate, PortfolioConstraints, PortfolioProposal |
| replay.py | ReplayJob, ReplayResult, ReplayAggregate |
| backtest.py | DataTier, TimeAvailability, HistoricalReplayQuery, HistoricalEvent, HistoricalEventStream, NewsFeatureType, NewsFeatureQuery, NewsFeatureValue, NewsFeatureSet, EventTechAlignmentRequest, EventTechAlignment, ViewContext, RetrievalConfig |
| reporting.py | SectionSpec, SectionOutput, FactCard, ValidationResult, ValidationResults, TemplateConfig, ReportTask, ReportRunLog, ChartSpec, TableSpec |
| retrieval.py | RetrievalProfileType, EvidenceType, RecencyDecayConfig, SourceWeightConfig, DocTypeLookbackConfig, RetrievalProfile, RetrievalFilters, RetrievalQuery, EvidenceChunk, EvidenceDocument, EvidencePackage, create_daily_report_profile, create_weekly_report_profile, create_monthly_report_profile, create_deep_dive_profile, create_backtest_replay_profile, get_profile |
| industry_chain.py | IndustryNode, IndustryEdge, IndustryGraph, MappingStrength, PropagationStep, PropagationPath, ThesisCard |
| ingestion.py | IngestionQueueItem, IngestionQueueStats, EnqueueRequest, EnqueueResponse, ProcessResponse, RetryResponse |
| ingestion_record.py | IngestionRecord, IngestionStats, IngestionSource, IngestionStatus — 连接器产出的标准化摄入记录，经 `DocumentConnector.persist()` 写入 `ingestion_queue_item` |
| traces.py | ReasoningTrace |
| scenarios.py | ScenarioHypothesis, ScenarioSet |
| raw_storage.py | (原始存储) |

### 契约模式

所有契约遵循以下模式：

```python
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List, Dict, Any

class ExampleContract(BaseModel):
    """示例契约"""
    
    # 必填字段
    id: str = Field(..., description="唯一 ID")
    
    # 可选字段带默认值
    name: Optional[str] = Field(None, description="名称")
    
    # 时间戳
    created_at: datetime = Field(default_factory=datetime.utcnow, description="创建时间")
    
    # 复杂类型
    metadata: Dict[str, Any] = Field(default_factory=dict, description="元数据")
    items: List[str] = Field(default_factory=list, description="项目列表")
    
    # 验证器
    @field_validator('name')
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 100:
            raise ValueError('Name too long')
        return v
```

---

## 仓储接口

### 概述

仓储接口定义在 `core/interfaces/repository.py`，提供抽象的数据访问层。

### Repository 基类

```python
from abc import ABC, abstractmethod
from typing import Generic, List, Optional, TypeVar

T = TypeVar("T")

class Repository(ABC, Generic[T]):
    """仓储基类"""
    
    @abstractmethod
    def save(self, entity: T) -> T:
        """保存实体"""
        pass
    
    @abstractmethod
    def get(self, id: str) -> Optional[T]:
        """根据 ID 获取实体"""
        pass
    
    @abstractmethod
    def list(self, limit: int = 100, offset: int = 0) -> List[T]:
        """列出实体"""
        pass
    
    @abstractmethod
    def delete(self, id: str) -> bool:
        """删除实体"""
        pass
```

### 专用仓储接口

#### EntityRepository

```python
class EntityRepository(Repository[CanonicalId]):
    """实体仓储"""
    
    @abstractmethod
    def get_by_symbol(self, symbol: str, venue: str) -> Optional[CanonicalId]:
        """根据代码和交易所获取实体"""
        pass
    
    @abstractmethod
    def search(self, query: str) -> List[CanonicalId]:
        """搜索实体"""
        pass
```

#### DocumentRepository

```python
class DocumentRepository(Repository[DocumentEnvelope]):
    """文档仓储"""
    
    @abstractmethod
    def get_by_source(self, source_type: str, source_name: str) -> List[DocumentEnvelope]:
        """根据来源获取文档"""
        pass
    
    @abstractmethod
    def vector_search(self, query_embedding: List[float], limit: int = 10) -> List[DocumentEnvelope]:
        """向量搜索文档"""
        pass
```

#### AssertionRepository

```python
class AssertionRepository(Repository[Assertion]):
    """断言仓储"""
    
    @abstractmethod
    def get_by_subject(self, subject_entity_id: str) -> List[Assertion]:
        """获取某主体的所有断言"""
        pass
    
    @abstractmethod
    def get_pending_review(self) -> List[Assertion]:
        """获取待审核的断言"""
        pass
```

#### EventRepository

```python
class EventRepository(Repository[CanonicalEvent]):
    """事件仓储"""
    
    @abstractmethod
    def get_by_entity(self, entity_id: str) -> List[CanonicalEvent]:
        """获取关联到某实体的事件"""
        pass
    
    @abstractmethod
    def get_by_time_range(self, start: str, end: str) -> List[CanonicalEvent]:
        """获取时间范围内的事件"""
        pass
    
    @abstractmethod
    def get_pending_review(self) -> List[CanonicalEvent]:
        """获取待审核的事件"""
        pass
    
    @abstractmethod
    def list_by_status(self, status: str, limit: int = 100) -> List[CanonicalEvent]:
        """根据审核状态列出事件"""
        pass
```

#### TraceRepository

```python
class TraceRepository(Repository[ReasoningTrace]):
    """推理追踪仓储"""
    
    @abstractmethod
    def get_by_request_type(self, request_type: str) -> List[ReasoningTrace]:
        """根据请求类型获取追踪"""
        pass
```

#### AssetSnapshotRepository

```python
class AssetSnapshotRepository(Repository[AssetAnalysisSnapshot]):
    """资产分析快照仓储"""
    
    @abstractmethod
    def get_latest_by_canonical_id(self, canonical_id: str) -> Optional[AssetAnalysisSnapshot]:
        """获取某资产的最新快照"""
        pass
    
    @abstractmethod
    def get_by_canonical_id_and_time_range(
        self, canonical_id: str, start_time: str, end_time: str
    ) -> List[AssetAnalysisSnapshot]:
        """获取某资产在时间范围内的快照"""
        pass
```

---

## 仓储实现

### 概述

仓储实现在 `data_layer/repositories/` 目录下，基于 SQLAlchemy ORM 实现。

### BaseRepository

所有仓储继承自 `BaseRepository`，提供基础的数据库会话管理。

### 主要仓储实现

| 仓储 | 文件 | 说明 |
|------|------|------|
| EntityRepository | entity_repository.py | 实体仓储实现 |
| DocumentRepository | document_repository.py | 文档仓储实现 |
| AssertionRepository | assertion_repository.py | 断言仓储实现 |
| EventRepository | event_repository.py | 事件仓储实现 |
| TraceRepository | trace_repository.py | 推理追踪仓储实现 |
| AssetSnapshotRepository | asset_snapshot_repository.py | 资产快照仓储实现 |
| SignalRepository | signal_repository.py | 信号仓储实现 |
| AgentViewRepository | agent_view_repository.py | Agent 观点仓储实现；将新增观点扩展字段打包进 `metadata._agent_view_extensions` |
| TimingRepository | timing_repository.py | 择时仓储实现 |
| OutcomeRepository | outcome_repository.py | 结果仓储实现 |
| MemoryRepository | memory_repository.py | 记忆仓储实现 |
| OutcomeJournalRepository | outcome_journal_repository.py | 结果日志仓储实现 |
| DecisionConsoleRepository | decision_console_repository.py | 决策工作台仓储实现 |
| AuditRepository | audit_repository.py | 审计仓储实现 |
| GovernanceRepository | governance_repository.py | 治理仓储实现 |
| MonitoringRepository | monitoring_repository.py | 监控仓储实现；可条件更新未解决告警的详情而不覆盖确认/解决状态 |
| PaperTradingRepository | paper_trading_repository.py | 模拟交易仓储实现 |
| PortfolioRepository | portfolio_repository.py | 组合仓储实现 |
| ReplayRepository | replay_repository.py | 回测仓储实现 |
| IngestionRepository | ingestion_repository.py | 摄取仓储实现 |

### ORM 模型

所有 ORM 模型定义在 `data_layer/repositories/models.py`，对应 PostgreSQL 表结构。

### 实现模式

```python
from typing import List, Optional
from core.contracts import ExampleContract
from data_layer.repositories.base import BaseRepository
from data_layer.repositories.models import ExampleDB

class ExampleRepositoryImpl(BaseRepository):
    """示例仓储实现"""
    
    def save(self, entity: ExampleContract) -> ExampleContract:
        """保存实体"""
        existing = self.db.query(ExampleDB).filter_by(id=entity.id).first()
        if existing:
            # 更新现有实体
            existing.name = entity.name
            db_entity = existing
        else:
            # 创建新实体
            db_entity = ExampleDB(
                id=entity.id,
                name=entity.name,
                metadata=entity.metadata
            )
            self.db.add(db_entity)
        self.db.flush()
        return self._to_domain(db_entity)
    
    def get(self, id: str) -> Optional[ExampleContract]:
        """获取实体"""
        db_entity = self.db.query(ExampleDB).filter_by(id=id).first()
        if not db_entity:
            return None
        return self._to_domain(db_entity)
    
    def list(self, limit: int = 100, offset: int = 0) -> List[ExampleContract]:
        """列出实体"""
        db_entities = self.db.query(ExampleDB).limit(limit).offset(offset).all()
        return [self._to_domain(e) for e in db_entities]
    
    def delete(self, id: str) -> bool:
        """删除实体"""
        db_entity = self.db.query(ExampleDB).filter_by(id=id).first()
        if not db_entity:
            return False
        self.db.delete(db_entity)
        self.db.flush()
        return True
    
    def _to_domain(self, db_entity: ExampleDB) -> ExampleContract:
        """转换为领域模型"""
        return ExampleContract(
            id=db_entity.id,
            name=db_entity.name,
            metadata=db_entity.metadata,
            created_at=db_entity.created_at
        )
```

---

## Alembic 迁移

### 迁移文件

迁移文件位于 `storage/migrations/versions/`：

| 版本 | 文件 | 说明 |
|------|------|------|
| 001 | 001_initial_schema.py | 初始 schema |
| 002 | 002_add_asset_snapshot.py | 添加资产快照表 |
| 002_pdf_crawl_state | 002_pdf_crawl_state_schema.py | 建立 `document_v1` 权威表及 PDF、爬取状态表；新库不依赖 ORM 预建表。 |
| 003 | 003_temporal_industry_graph.py | 添加时间化产业链表 |
| 004 | 004_signal_tables.py | 添加信号相关表 |
| 005 | 005_timing_tables.py | 添加择时相关表 |
| 006 | 006_memory_learning_tables.py | 添加记忆学习表 |
| 007 | 007_add_stock_price_table.py | 添加股票价格表 |
| 008 | 008_add_event_type_column.py | 添加事件类型字段 |
| 009 | 009_add_structured_market_data_tables.py | 添加结构化行情数据表 (stock_master, stock_daily_bar, stock_quote_snapshot, stock_financial_metric, stock_valuation, stock_shareholder, index_component, etl_run) |
| 010 | 010_add_wind_data_tables.py | 添加 Wind 一致预期、两融、龙虎榜和日行情表 |
| 011 | 011_add_factor_store_tables.py | 添加动态多因子存储表 |
| 012 | 012_add_index_structure_tables.py | 添加指数发布方、指数主表、成分权重快照、指数 ETF 关系和 ETF 日度规模/资金流表 |
| 013 | 013_add_research_run_tables.py | 添加 `research_run`、`research_task`、`research_artifact`、`research_claim`、`research_quality_gate`；不可变 Artifact 保存每次运行产物，Claim/Gate 保存当前可查询投影。 |
| 014 | 014_add_research_subject.py | 向 `research_run` 添加通用研究对象类型与 JSON payload；旧 `target_id` 保留且默认解释为 security。 |
| 015 | 015_add_platform_fact_core.py | 新增 `asset_registry`、`asset_identifier`、`theme_observation`、`scheduled_job`、`domain_event`。 |
| 016 | 016_add_theme_and_market_home.py | 新增 `theme_pack` 与不可变 `market_home_snapshot`。 |
| 017 | 017_add_research_workspace_runtime.py | 新增 8 张研究工作区/运行时表，并通过外键复用既有 Research Run 与 Claim。 |
| 018 | 018_add_asset_observation.py | 新增 Watchlist、规则、Alert Event 与站内 Notification 五张个人观察表。 |

合并平台迁移严格保持 20 张 additive 表：不创建 `source_ref`、第二套 `research_run`、股票/指数/ETF/基金事实表或六张主题投影表。生产以 PostgreSQL 为权威；SQLite 仅用于 ORM 与 015→018 升降级兼容测试。`asset_identifier` 使用半开有效期 `[valid_from, valid_to)`，要求 `valid_to > valid_from`；生产 PostgreSQL 以 GiST exclusion constraint 拒绝同一 scheme/value/market 的重叠区间，SQLite 迁移用 insert/update 触发器保持等价测试语义。`scheduled_job` 的命名 CHECK 强制 no-reentry、latest coalesce 和完整 lease owner/expiry pair；`agent_schedule` 同样强制 no-reentry/latest。`research_session` 的 CHECK 强制 mode/Workspace scope 一致；`research_message` 不重复保存 Workspace、归属从 Session 推导，并要求 content/content_ref 恰一非空；`research_note` 的 CHECK 只允许 Claim-only 或 Run+paragraph 两种来源。`domain_event` 是持久事件源，进程内事件总线只负责投递。

Alembic CLI 只接受显式 `DATABASE_URL` 覆盖；仓库中的 URL 故意指向不可达地址，避免开发凭据被提交或误迁移其他数据库。2026-09-01 已在隔离的 PostgreSQL 18.3 + pgvector 0.8.5 空库上实际执行完整 `001 → 018`，并验证 `FOR UPDATE SKIP LOCKED` 单飞、租约过期接管、fencing 拒绝旧 worker、创建幂等和项目隔离；该验证不等同于生产数据迁移或 Windows 平台验证。

市场首页 live 投影只读取既有 `stock_quote_snapshot`、`document_event_v1` 与 `theme_observation` 事实。每个交易日收盘后，`market_home_snapshot` 按 `trading_day + close + section_key + mainline-v1` 保存五条不可变查询结果；历史读取缺失时返回不存在，不得用当前 live 事实重算。`MarketHomeRepository` 只 `flush`，请求事务由 `get_db` 提交；SSE 重连以 `domain_event.event_id` 定位，只从事件 payload 投影 `event_id/section_key/as_of`，不返回事实本体。

权威行情、文档事件和 Theme Observation writer 在提交事实前，把受影响首页区块写入同一事务的 `domain_event`；事实失败时 outbox 一并回滚。进程级唯一 `DurableSchedulerRuntime` 通过 `scheduled_job` 租约与 fencing 统一领取 `market_home.close_snapshot`、`asset_alert.evaluate` 和 Agent 日程任务；各领域 handler 使用独立 Session 提交/回滚/关闭，收盘五区快照、提醒通知与 job 终态分别在受控事务中持久化。首页 API 的每个 section 都公开按该 section 事实水位计算的 `age_seconds`。

Research Pack 每个宽表指标会展开为独立 `theme_observation`，但保留同一 source hash、row identity 和规范化原始 payload，避免丢失 mom/yoy/ytd、模型价格或置信度等列。只有 identity 与 payload 都等价才是 duplicate；同 identity 不同值进入 `identity_conflict` quarantine，不覆盖任何已接收事实。Pack 生命周期读取 `theme_pack` 的不可变版本记录，Manifest discovered 状态不会覆盖已验证/启用的数据库状态。

研究运行时继续复用 013/014 的 `research_run`。`research_session.run_id` 建立唯一 Workspace 归属，任何绑定 Run 的操作必须匹配 `(project_id, workspace_id)`；provider request/result、执行/恢复幂等 reservation 和阶段事件使用 `domain_event` 保存相关 ID 与 hash。DSH 不拥有数据库权限，只能通过关联 callback 交付 typed terminal result。completed Run 与 archive-pending outbox 使用隔离事务，归档失败不得回滚研究终态。

### 常用命令

```bash
# 进入迁移目录
cd storage/migrations

# 创建新迁移
alembic revision -m "description of change" --autogenerate

# 升级到最新版本
alembic upgrade head

# 升级到特定版本
alembic upgrade <revision_id>

# 降级到上一版本
alembic downgrade -1

# 降级到特定版本
alembic downgrade <revision_id>

# 查看当前版本
alembic current

# 查看迁移历史
alembic history --verbose
```

---

## 初始化脚本

### 数据库初始化

项目提供以下脚本在 `scripts/` 目录：

| 脚本 | 说明 |
|------|------|
| bootstrap_db.py | 数据库初始化 |
| backup_db.py | 数据库备份 |
| restore_db.py | 数据库恢复 |
| import_real_data.py | 导入真实数据 |
| minimal_reingest_bootstrap.py | 最小重摄入引导 |
| rebuild_derived_state.py | 重建派生状态 |

---

## 附录

### JSONB 字段规范

所有 JSONB 字段遵循以下规范：

1. **存储格式**: 标准 JSON，日期使用 ISO 8601 字符串
2. **空值**: 使用默认的空结构 ({} 或 []) 而非 NULL
3. **查询**: 使用 PostgreSQL JSONB 操作符 (@>, ?, 等)

### 向量嵌入规范

- **维度**: 1536 (OpenAI text-embedding-ada-002 兼容)
- **存储格式**: PostgreSQL vector 类型
- **索引**: HNSW 索引，使用 cosine 距离度量

### UTC 时间兼容

资产快照读取 SQLite 返回的无时区时间时补上 UTC。已处理条目的去重窗口以 UTC 计算，比较前移除时区标记，保持现有无时区列的语义。
