<a id="要完成什么"></a>

选数据源时，先确认当前账号能调用它，再核对它能否提供这次研究所需的市场、数据集和时间范围。下面的步骤只查看目录。

<a id="前置条件"></a>
<a id="预期结果"></a>

## 在设置中查看来源状态

1. 登录 Research Web，从左下角账号菜单进入全局设置，打开 **「设置 → 数据源」**（二级侧栏收起或窄屏时，点击顶栏二级导航按钮展开分类后选择「数据源」）。
2. 在数据源列表下找到要检查的来源，查看配置状态、依赖就绪状态及已登记能力。例如，准备研究 A 股历史行情时，要确认对应行情数据集已经适配，且来源覆盖目标市场。查询前再核对它支持的日频、日期跨度和复权方式。
3. 静态覆盖与维护说明同时可参考[数据源清单](../../../outputs/research-web-architecture/reference-data-sources.html)（对应仓库主表 [`docs/DATA_SOURCES.md`](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/DATA_SOURCES.md)）。

| 看到的状态 | 下一步 |
| --- | --- |
| 当前可调用 | 核对数据集和口径，查询后检查实际返回范围。 |
| 待配置或缺少依赖 | 在详情中核对需要的配置与依赖，请管理员或有权限的人补齐。 |
| 尚未获准 | 确认当前账号，核对是否有本次用途所需的授权。 |
| 未检测 | 查看最近健康状态。需要检测时先确认来源是否可能计费。 |

来源状态随账号、配置和依赖变化。完整字段与工具四态模型见[数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)，具体取数参数见[数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)。

## 查中国证券网新闻与快讯

在「设置 → 数据源 → 内置公开来源 → 资讯与舆情」找到「中国证券网」。它只读取本机归档，无需登录或配置密钥。检测来源不会触发采集。

调用 `get_financial_news` 时指定 `source="cnstock"`。默认合并新闻和快讯，按发布时间倒序排列，缺少发布时间时使用入库时间。用 `content_type="news"` 只查新闻，或用 `content_type="flash"` 只查快讯。`channel` 可进一步限定频道。每条结果保留 `content_type` 和 `channel`。采集异常时请核对 `provider_metadata.last_ok_at`，空结果仅表示归档中没有匹配记录。

## 查港美股与指数

在顶栏或资产页输入“阿里巴巴”，按市场选 `09988.HK` 或 `BABA.US`。`89988.HK` 是人民币柜台。自选按完整代码区分，`AAPL.US` 可与两地阿里同时保存。F5 查看最近收盘日期和不复权日线。F9 的财务页可展开年度或季度三表与指标，报告币种和交易币种分开看。金额单位待核时不要跨源换算。

查恒生综合可输入 `HSCI.HI`，在 F9 资料展开成分并点击已映射的个股。纳斯达克综合 `IXIC` 和纳斯达克 100 `NDX` 分开检索。仅有目录的标的不展示替代行情。行情和成分覆盖以来源与授权为准。

命令行先用 `./rwb data describe get_index_constituents --json` 查看参数。已配置国金时可用 `./rwb data run get_index_constituents --param index=HSCI.HI --param page_size=50 --json` 查看第一页。查询股票日线时先核对当地日期，结束日最晚取当地昨天。

## 从目录走向查询与快照

按所需数据集和口径选好来源，再提交查询。研究台异步查询会返回 `id`，请保留它以便查询进度。看到 `completed` 后，再检查结果里的 `actual_range`、`missing`、`limitations`、单位和来源。若请求一个月只返回其中两周，记录实际日期和缺口原因。结果会保存为[冻结快照](../../../outputs/research-web-architecture/glossary.html#产物档案与数据层高频术语)，便于后来复查。

<a id="最小可运行示例"></a>

## 用 HTTP API 读取同一份目录

登录后可以从客户端调用 `GET /api/research/data/catalog`。如果用浏览器测试，请在 Research Web 主界面的开发者工具 Console 执行。

```javascript
const response = await fetch("/api/research/data/catalog");
if (!response.ok) throw new Error("HTTP " + response.status);
const catalog = await response.json();
console.table(catalog.sources.map(source => ({
  source: source.id,
  name: source.name,
  ...source.readiness
})));
```

每个 `sources` 条目的 `readiness` 包含 `callable`、`allowed` 和 `integration_state`。结合条目的 `limitations` 判断是否适合本次任务。

## 用 `./rwb data` CLI 离线核对目录与工具

无需启动 Web 服务，也可以在终端用 `./rwb data` 命令读取同一份本地目录与 48 工具可用性摘要（不会触发上游网络探测或泄露凭据）：

```bash
./rwb data catalog --json
./rwb data tools --status available --json
./rwb data describe get_fund_detail --json
```

## WorkDisk 本地研究湖直读与缺口补拉（LocalDataReader）

当本机挂载了外置 WorkDisk A 股 PIT 研究湖 V2（通过 `RWB_LOCAL_DATA_READ_ENABLED=1` 或 `RWB_PIT_LAKE_ROOT` 启用）时，DataHub 对历史日线、交易日历与标准实体查询自动优先走本地只读读穿，无需人工切换工具名：

- **历史窗口直读与动态复权**：`bars_daily_raw`（不复权）与独立 `adjustment_factors` 物理分表存储，读侧按需动态计算 `qfq`/`hfq`，已覆盖的历史窗口毫秒级直出。
- **按交易日历局部补拉**：当查询窗口包含当日未收盘或中间缺口时，`LocalDataReader` 按 `trading_calendar` 仅向上游补拉缺失日期区间并与本地数据确定性拼接，不重复拉取全段历史。
- **实时与强制刷新直连上游**：`get_stock_quote`（`market_snapshot`）实时报价及显式传入 `refresh=true` 的请求始终绕过本地湖直连上游，避免用历史日线冒充盘中快照。
- **口径与质量门禁**：非行情表强制保留 `business_date`、`available_at` 与 5 级 `pit_basis`，所有增量写入先过 DQ Firewall 6 项硬校验，异常记录隔离至 `dq_quarantine` 而不污染主表。完整表结构与口径见[数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)。

## 常见错误

- `401` 时回到 Research Web 重新登录。
- 目录有条目但没有已实现的绑定时，查看详情中的已登记数据集。若当前组合尚未适配，改选明确支持所需口径的来源。
- 日期、频率或复权超出范围时，按来源声明的口径调整参数。
- 查询为空时，检查实际范围和缺失原因，保留空结果。见[常见问题排查](../../../outputs/research-web-architecture/troubleshooting.html#空结果缺失与部分覆盖)。

## 相关参考

- [数据源清单](../../../outputs/research-web-architecture/reference-data-sources.html)（仓库源码主表 [`docs/DATA_SOURCES.md`](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/DATA_SOURCES.md)）
- [数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)
- [数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)
- [HTTP API · DataHub 与交接](../../../outputs/research-web-architecture/reference-api-datahub.html)
- [HTTP API · 资产观察](../../../outputs/research-web-architecture/reference-api-assets.html)
