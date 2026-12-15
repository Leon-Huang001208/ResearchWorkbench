# Module: data_layer crawlers

## Responsibility

This module collects external market, news, financial, and research data.

Main source families:

- AKShare
- CaiLianShe
- China Securities Journal
- ZhiQiu
- Other future financial/news/research sources

---

## Design Rules

- Unit tests should not depend on live network access.
- External calls should be mockable.
- Field mappings must be documented.
- Source-specific assumptions must be recorded in `docs/DATA_SOURCES.md`.
- Retry, timeout, and rate-limit behavior must be explicit.

---

## Files

### `data_layer/adapters/akshare_adapter.py`

Purpose:

- Provide a unified adapter over AKShare crawler functionality.
- Expose market, financial, news, and shareholder data retrieval.

Update this section when:

- New AKShare capability is added.
- Returned field mapping changes.
- Adapter method behavior changes.

---

### `data_layer/crawlers/akshare/market.py`

Purpose:

- Fetch stock list, historical market data, real-time quotes, and index data.

Update this section when:

- New market endpoint is added.
- Field mapping changes.
- Retry/rate-limit behavior changes.

---

### `data_layer/crawlers/akshare/financial.py`

Purpose:

- Fetch financial summary, indicators, statements, and related financial data.

Update this section when:

- Financial endpoint changes.
- Statement field mapping changes.
- Data cleaning behavior changes.

---

### `data_layer/crawlers/cninfo/`

Purpose:

- Fetch listed-company announcements from 巨潮资讯网 (CNINFO) through `CninfoCrawler`.
- Own CNINFO HTTP session setup, search API pagination, timeout, and rate-limit delay behavior.
- Return raw announcement dictionaries for `CninfoAdapter` to convert into `DocumentEnvelope` records.

Update this section when:

- CNINFO query parameters, pagination, or retry/rate-limit behavior changes.
- Raw announcement field mapping changes.
- New CNINFO datasets are added.

---

### `data_layer/adapters/cninfo_adapter.py`

Purpose:

- Wrap `CninfoCrawler` and convert CNINFO announcement dictionaries into `DocumentEnvelope` objects.
- Generate idempotent document IDs from `adjunctUrl` or stable announcement fields.
- Normalize CNINFO metadata (`sec_code`, `sec_name`, `announcement_type`, `announcement_id`) for downstream document ingestion.
- When attachment conversion is enabled, record attachment text status, strategy, page count, and related metadata on the envelope for downstream evidence/debugging.

Update this section when:

- CNINFO envelope fields or metadata mapping changes.
- CNINFO adapter fetch parameters change.
- Document source type or canonical text construction changes.
- Attachment text extraction metadata changes.

---

### `data_layer/crawlers/zq/zhiqiu/account_manager.py`

知秋客户端导出的 cookie 值允许为空，账号池按账号合并快照。公钥加密仅接受 RSA，非 RSA 公钥及无法解析的输入均终止该次加密。

Purpose:

- 并发安全的知丘账号管理器：文件锁协调多进程账号分配，账号状态持久化到 `.config_account_state.json`，支持租借（acquire/release）与轮换（round_robin/random/least_used）。
- `AccountManager._load_config()` — 按优先级从环境变量加载账号：
  1. `ZQ_ACCOUNTS_JSON`（结构化 JSON 数组，系统配置工作台保存时写入此格式）
  2. `ZQ_ACCOUNTS`（旧版 `user:pass,user:pass` 逗号分隔格式）
  3. `config.yaml` 的 `accounts` 字段（最后兜底）

  > **链路对齐**：系统配置保存（`services/configuration_service.py::_build_zhiqiu_changes`）会写 `ZQ_ACCOUNTS_JSON` 并删除旧版 `ZQ_ACCOUNTS`，因此 `AccountManager` 必须读取 JSON 格式，否则运行时账号池为空。
- `record_failure()` — 连续失败达到 `max_consecutive_failures`（默认 10）后 `is_disabled=true` 永久禁用账号。

Update this section when:

- 账号来源优先级或解析格式变化。
- 账号轮换/租借/禁用策略变化。

---

### `data_layer/crawlers/zq/zhiqiu/processors/report_processor.py`

Purpose:

- Processes ZhiQiu research report PDFs: download, register as `PDFArtifactV1DB` (parse_status=pending), and save metadata.
- `_download_and_record_pdf()` — downloads PDF to disk, computes SHA-256 hash, registers in `pdf_artifact_v1` for automatic pickup by `CrawlScheduler` → `PDFConversionService`.
- `process()`, `_process_old_format()`, `_process_new_format()` — entry points for report processing.

Update this section when:

- PDF download/registration logic changes.
- Report format detection changes.
- PDF artifact metadata fields change.

---

### `data_layer/crawlers/cnstock/cnstock.py`

Purpose:

- Core CNStock (中国证券网) crawler: fetch flash news (快讯) and regular channel news (证券/公司/产经/金融/时政).
- Dual-path architecture: **Playwright** (primary) for WAF bypass, **requests** (fallback) when Playwright unavailable.
- Flash news extracted from `__NEXT_DATA__` SSR payload embedded in page HTML.
- Regular channels captured by intercepting `channelNewsList` XHR responses triggered by page navigation.
- Browser reuse across channels: single `playwright.Browser` instance shared in `crawl_news_list()`.

**WAF bypass background**: On 2026-05, cnstock.com deployed Alibaba Cloud WAF that blocks direct `requests` calls (returns `10304` "未登录"). Both `requests.Session` with Playwright cookies and `page.evaluate(fetch)` are blocked — only page-native XHR/fetch responses captured via `page.on("response")` before `page.goto()` succeed.

Update this section when:

- CNStock site structure or URL scheme changes.
- WAF behavior or bypass strategy changes.
- Playwright interaction pattern changes.
- SSR data extraction path changes.

---

### `data_layer/crawlers/cls/utils/deduplication.py`

Purpose:

- File-based deduplication store for CLS crawler (`DeduplicationStore`).
- `is_processed(item_id)` — checks if an item was already crawled.
- `mark_processed(item_id)` — marks an item as processed.
- `remove_stale(valid_ids)` — removes processed entries no longer present in the database, preventing permanent crawl skip after document deletion.
- `has_reached_watermark()` — watermark-based dedup for time-series items.

Update this section when:

- Dedup state file format changes.
- New dedup methods are added.
- Watermark logic changes.

---

### `data_layer/crawlers/utils/__init__.py`

Purpose:

- Exports anti-crawling utilities: `AntiScrapeKit`, `UserAgentRotator`, `SmartDelayer`, `retry_with_backoff`.
- PDF conversion exports were removed (dead code — `pdf_converter.py` deleted, conversion handled by `PDFConversionService`).

Update this section when:

- New crawler utilities are added.
- Anti-crawling exports change.

---

### `data_layer/crawlers/utils/pdf_converter.py` (DELETED)

This file was deleted as dead code. It contained a crawler-level `PDFConverter` (pdfplumber-based) that was never activated (`enable_pdf_conversion` always `False`). PDF conversion is now handled exclusively by `services/pdf_conversion_service.py` with MinerU/MarkItDown/RawText strategies and full database tracking.

Normalizers transform raw crawler output into structured dicts for repository upsert. They are pure functions: deterministic, no side effects, directly unit-testable.

Main normalizers:

| File | Input | Output |
|---|---|---|
| `normalizers/symbol.py` | raw A-share code | normalized `XXXXXX.SH/SZ/BJ` |
| `normalizers/akshare_market.py` | `MarketData` / `StockInfo` | dict for `stock_master` / `stock_daily_bar` |
| `normalizers/akshare_financial.py` | `FinancialData` | dict for `stock_financial_metric` |

Update this section when:

- New normalizer is added.
- Field mapping changes.
- Symbol normalization rules change.

---

### `data_layer/adapters/data_source_router.py`

Purpose:

- Implements a 3-tier degradation strategy: iFinD → AKShare → ChinaStock.
- Maintains instances of all 8 adapters: WindAdapter, IFinDAdapter, AKShareAdapter, ChinaStockAdapter, CLSAdapter, CNStockAdapter, ZQAdapter.
- Provides async methods for each data category: `fetch_stock_quotes`, `fetch_financial_report`, `fetch_fund_flow`, `fetch_industry_classification`, `fetch_macro_indicators`, `fetch_technical_indicators`, `fetch_sentiment`.
- Direct adapter calls for news: `fetch_news_cls`, `fetch_news_cnstock`, `fetch_reports_zq`.
- Falls back to `AssetAnalysisSnapshot` with `evidence_refs=["insufficient_evidence"]` when all adapters fail.

Update this section when:

- New adapter is added.
- Degradation strategy changes.
- New data category method is added.
- Insufficient evidence fallback behavior changes.

### `data_layer/adapters/ifind/` — iFinD HTTP 数据接口

Purpose:

- `http_client.py` 使用调用方提供的 Base URL、用户名和凭据库密码执行登录、健康检查、最小只读数据查询与会话关闭。
- `exceptions.py` 将认证、权限、限流、超时、协议和传输失败映射为稳定异常；日志和前端投影不返回 Token、密码或厂商原始响应正文。
- `data_layer.adapters` 与 `data_layer.adapters.ifind` 的公开入口按符号惰性装载，HTTP 探测不会初始化 CNINFO、数据库仓储或本地 SDK 的可选依赖。
- macOS 只走 HTTP 路径；本地 SDK 的平台发现与安装状态独立处理，普通同花顺客户端不等于 iFinD 数据接口。

Update this section when:

- iFinD HTTP 登录、查询或关闭契约变化。
- 新增 SDK 平台支持或改变秘密存储边界。

---

### `data_layer/adapters/wind/` — Wind Excel 适配器

两条日行情路径都按交易日调用 `_daily_formulas`，依次生成 11 个公式。只有开、高、低、收接收 `adj_type`。日期与公式逐项对应，修改字段顺序时同步核对 `test_daily_quote_formula_order_and_day_mapping`。

新增于 2026-05-29。通过 xlwings → AppleScript → Excel Wind 插件获取专业金融数据，macOS 原生支持。

**组成文件：**

| 文件 | 职责 |
|------|------|
| `exceptions.py` | 稳定异常：`WindError`、会话/连接/公式/超时异常，以及清理未确认的 `WindCleanupError` |
| `client.py` | `WindExcelClient`：xlwings 连接管理、心跳检测（`s_info_compname`）、批量列式公式执行、后台保活线程（30min 间隔防自动登出）、15s 超时 |
| `formulas.py` | ~75 个 Wind 公式生成器，覆盖一致预期/两融/龙虎榜/价格K线/财务/行业指数/资金流向/持有人 |
| `wind_adapter.py` | `WindAdapter(BaseDataAdapter)`：8 个高层接口（一致预期、两融、龙虎榜、日行情、财务、行业、资金流向、持有人） |
| `__init__.py` | 模块导出 |

**三类数据接口：**

| 接口 | 数据覆盖 | Wind 公式前缀 |
|------|----------|--------------|
| 一致预期/分析师预测 | 净利润、EPS、营业收入 (fy1/fy2/fy3/ftm/avg)，目标价 (180/90/30天)，综合评级 (数值/中文/英文) | `s_west_*`, `s_wrating_*`, `s_rating_*` |
| 融资融券 | 融资余额、融券余量、融资买入额、融资偿还额、融券卖出量、融券偿还量 | `s_margin_*` |
| 龙虎榜 | 净买入额、买入金额、卖出金额、上榜次数 | `s_abnormaltrade_*`, `s_pq_abnormaltrade_*` |

**关键设计决策：**

- 连接复用：普通显式调用可在 session 内复用 Excel；Research Web 自动只读调用使用
  `isolated_app=True`，不枚举或选择用户 workbook，而是持有隐藏独立应用及专用 workbook
- 自动启动：如果未检测到运行中的 Excel，`WindExcelClient._connect()` 会通过 `xlwings.App(visible=..., add_book=True)` 启动新实例，而不是跳过 Wind 健康检查
- 批量执行：列式写入公式（Z 列），一次等待 Excel 完成所有计算
- 心跳检测：每次批量执行前自动检测 Wind 会话有效性，过期时抛出 `WindSessionExpiredError`
- 保活机制：后台 daemon 线程每 30 分钟执行心跳，防止 Wind 自动登出；过期时触发回调

2026-09-11 的格式基线维护只将批量等待条件展开为 Black 兼容布局，Wind 客户端行为和公开接口保持不变。

2026-09-14 新增隔离应用生命周期和 `WindAdapter.close()`；隔离 workbook 不保存关闭，专用应用退出。
DataHub Provider 在单 worker 中调用并负责最终清理，fake xlwings 测试验证用户 workbook 不变。
quit 失败时保留 app 所有权并抛出 `WindCleanupError`；Provider 随即 poison 至进程重启，禁止新实例重叠。

**测试：** `tests/unit/test_wind_adapter.py` — 90+ 个单元测试（5 异常 + 50+ 公式 + 7 结构 + 4 客户端 + 9 新方法）

---

## Required Tests

- Mocked crawler tests
- Parser tests
- Normalizer tests
- Field mapping tests
- Failure/retry tests

---

## Required Documentation Updates

When files in this module change, check:

- `docs/modules/data_layer_crawlers.md`
- `docs/DATA_SOURCES.md`
- `docs/FILE_GUIDE.md`
- `docs/CHANGELOG.md`
- `docs/generated/py_file_index.md`

---

## Related Subsystems

- `connectors/` — 连接器实现通过 Wrapper-first 策略委托本模块的适配器（如 `CLSDocumentConnector` → `CLSAdapter`）。当前调度和 CLI 的统一入口是 Connector；`data_layer/adapters/` 只保留为连接器内部委托层和少量 legacy 调用层。
- `core/connectors/` — 连接器抽象基类和注册表

### 知丘配置读取

配置文件成功解析后才进入进程缓存。缺少 YAML 依赖时返回空配置，读取或解析失败时记录固定事件 `zhiqiu_config_read_failed`，不输出配置内容。
