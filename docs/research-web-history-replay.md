# 按研究截止时刻重看财报与观点

技能的 `readiness:` 筛选反映当前目录状态。历史回放仍需验证目标时点可见的事实及版本，不能据此认定历史数据当时可用。

划分实验样本时分别核对信号、最后输入、结果结束及结果可知时点，避免把事后才公布的结果用作当时已知信息。

回放旧 `datahub_*` 查询时，按原任务锁定的版本和冻结资料核对工具与参数。现行 DataHub 目录不能证明旧任务当时有哪些工具可用。

读一份旧报告时，先确认当前账户仍可访问原报告及其全部来源，再区分三个问题。发行人当时披露了什么，研究来源当时提供了什么，本人节点当时收到了什么。三者可以有不同答案。重算需要保留下来的原始版本、时间证据和计算定义。代码归一化、量纲换算、净值绩效与 PIT 截止时间解析由纯标准库 `core/{symbols,units,performance,pit_time}.py` 统一提供，供 Web 报告技能与离线因子引擎共用。

## Web 与 MCP 用哪个库

同一人从指挥舱读取数据，或使用 `/mcp/harness` 的八个 PIT 工具，都由其获准的 Web 后端选择库。网关验证个人令牌并定位本人后端，工具名单本身不授予读库权限。两入口返回格式可能不同，核对时应比较库内同一条记录和业务结果。

| 后端条件 | 可读取的位置或结果 |
| --- | --- |
| 单机或已验证的主账户后端 | 依次取非空的 `RWB_PIT_LAKE_ROOT`、`RWB_RESEARCH_LAKE_ROOT`。都没有时，优先 WorkDisk 默认库，再查仓库本地库 |
| 普通租户且允许嵌入研究 | 只允许本人 `RESEARCH_DATA_HOME` 内的库。未显式指定时取该目录下的 `a_share_research_lake`，不读取主账户的知识目录、采集摘要和流水线回执 |
| `service_only` | 冷启动和已启动均拒绝，主管理员身份不改变此限制 |
| 首选变量指向缺失库 | 报缺失，不继续查次选或默认库 |
| 本人后端不可用或旧后端没有内部路由 | 工具调用失败，网关不另开本机数据库 |

根目录下固定读取 `lake/research.sqlite3`。默认根为 WorkDisk 下的 `Data/RWB/a_share_research_lake`，本地根为项目 `data/a_share_research_lake`。读取使用 SQLite `mode=ro`。普通租户还检查目录边界、链接和 SQLite 辅助文件。缺库与无权限分开处理，错误响应不应携带真实路径。既有写入的磁盘身份和写锁要求仍然有效。

## 财报时间与版本

`business_date` 是报告期末。`available_at` 在 `financial_records_pit` 中表示披露时间。来源可取时间与个人接收时间另计。先按视角和截止时刻筛选，再在可见记录中选有效修订，最后才对展示列表取限。缺值保留为空，不能用零、设备当前日期或今天查询到的最新记录补齐。

以下为上海时间的合成例子，初版和更正版来自同一来源，均在披露时即可从该来源取得。初版 4 月 20 日 18:00 披露，次日 09:00 收到。更正版 5 月 8 日 12:00 披露，当天 14:00 收到。

| 截止时刻 | 公众可见利润 | 本人已收利润 | 原因 |
| --- | ---: | ---: | --- |
| 4 月 20 日 15:00 | 无 | 无 | 尚未披露 |
| 4 月 20 日 19:00 | 100 | 无 | 本人尚未收到初版 |
| 4 月 21 日 10:00 | 100 | 100 | 双方均能使用初版 |
| 5 月 8 日 13:00 | 80 | 100 | 更正已公布，本人仍只有初版 |
| 5 月 8 日 14:30 | 80 | 80 | 本人也已收到更正版 |

## 识别无法复原的历史

- `research_engine/ingest/lake_store.py` 中财报表主键是 `(symbol, business_date, report_type, metric_key, available_at)`。写入使用 `INSERT OR REPLACE` 时，来源或版本不同、主键相同的记录可能互相覆盖。日期相同且只保留日期的两次更正尤其容易碰撞。仅剩最后一条时，无法据此证明历史上没有其他版本。
- `research_engine/ingest/backfill_financials_pit.py` 的旧摘要可能仅有公告日期。日期精度不足以证明盘中时刻，缺少接收证据也无法证明个人当时已收。`migrate_v2_lake.py` 中的通用 `value_num` 可能指不同指标，禁止用它直接替代归母利润或归母权益。
- 知识索引可以重建，但被覆盖的正文、精确修改时间和此前授权范围无法从当前文件反推。只有原观点和后续观点的独立版本都存在，才可以逐项核对历史引用。查看今日修订时应与原报告输入分开。

若需要恢复缺失历史，先按账户和来源清点可用原件、授权、披露时间精度、来源与本人时间、修订标识和内容摘要。对同主键多版本先列冲突，保留各自原件，在隔离副本中验证能否重建先后次序。如果需要扩展主键或回填，另行设计带来源和修订标识的追加式版本表，比较迁移前后已知截止时刻的读数并单独审批。本次没有迁移或回填，缺失原件的记录仍无法核验。

## 调用财报查询

调用方先从受信账户上下文取得已授权的 `UnifiedStoreAdapter`。用明确的视角重放同一时刻，例如 `adapter.read_pit_financials('600001.SH', as_of='2026-05-08T13:00:00+08:00', visibility='personal')`。视角只控制时点筛选，不授予访问数据库的权限。

| `visibility` | 必须满足的时间证据 | 版本条件 |
| --- | --- | --- |
| `public` | 正式披露时间不晚于截止时刻 | 旧 `official_release`、`official_filing` 在有来源但没有 `pit` 扩展时可按公开披露读取，版本号为空 |
| `source` | 同时满足披露与来源可取时间 | 要求明确版本号 |
| `personal` | 同时满足披露、来源可取与本人接收时间 | 要求明确版本号 |

`source` 和 `personal` 必须指定截止时刻。无偏移量的时刻按上海时间解释，有偏移量的先转换。只有日期的时间按上海当日 `23:59:59.999999` 处理，精确到时刻的证据在相等时即可使用。旧日期记录无法用于证明当天早间已披露。

合成更正版在 `available_at` 中保留 `2026-05-08T12:00:00+08:00`，对应 `raw_json` 中的版本证据如下。

```json
{
  "pit": {
    "version_id": "v2",
    "source_available_at": "2026-05-08T12:00:00+08:00",
    "received_at": "2026-05-08T14:00:00+08:00"
  }
}
```

按报告期、报表种类、指标分组选取截止时刻前最近披露的有效修订。迟到的初版不能覆盖已可见的更正，同一瞬间存在相互矛盾且无法排序的记录时，该项留空。`history_gap` 说明证据不全、修订冲突或无可见记录等原因。先处理全部入选行并收集 `financial_refs`，再截取 `records` 的最后 20 行用于展示。带截止时刻的查询不回退到实时 DataHub。来源和个人视角不混入仅有公众时间证据的行情。

净利润取最新实报期，`net_profit_ref` 绑定来源、版本、报告期与披露时间。预告和分红不推进实报期。新一期没有净利润时返回 `missing_period_net_profit`，不沿用上一期数值。年度每股收益和每股股息可以各自保留较早的报告期，读取时要核对各自引用。

## 对照两条 ROE 路径

| 口径 | 策略因子 `build_pit_factor_panel_from_lake` | 报告 `read_pit_financials` |
| --- | --- | --- |
| 原披露 `roe_avg` | `roe_pit_quality` 为小数 | `roe` 以百分数表示 |
| 滚动归母 `parent_net_profit_ttm_over_mean_parent_equity.v1` | 显式截面的 `roe_ttm`、`roe_ttm_pct` | `roe_ttm` 内的 `ratio`、`percent` |
| 核对依据 | `roe_business_date`、`roe_ttm_definition_id`、`roe_ttm_version_ids`、`roe_ttm_gap` | `roe_ttm` 内的 `business_date`、`definition_id`、`version_ids`、`gap` |

因子评估与策略挖掘默认日频面板在上海 15:00 取值。盘后或只有日期的披露从下一交易日开始可见。`roe_avg` 的 `pct`、`percent`、`%` 表示百分数，须除以 100 得到小数。其他旧记录沿用历史小数约定，同行 `yuan` 只描述金额。`0.12` 和 `12 pct` 都应显示为 12%。该列保留原披露含义，不能用来推断滚动值或年度加权算法。

离线因子环境可以调用 `build_pit_factor_panel_from_lake(db_path, roe_as_of='2026-04-21T10:00:00+08:00', visibility='personal')`。该调用以目标上海交易日 `bars_daily_raw` 中的证券为范围，只返回时点 ROE 截面，不带前瞻收益。与同库、同证券、同一时刻和视角的 `adapter.read_pit_financials` 对照时，先比版本、报告期、定义和未舍入小数，再比百分数。Web 安装只需共享的 `core` 模块，不要求安装离线因子引擎。

滚动值的分子为最近四季归母利润。12 月末的全年累计额已经覆盖四季。其他季末用各季度 `parent_net_profit_ytd` 减该年前一季累计额，一季度直接取当季累计，再跨年相加。分母为当季末与上年同期末 `parent_equity` 的简单平均。金额限定 `CNY`，按 `yuan`、`wan_yuan`、`yi_yuan` 统一换算成元。四季合计 12、首尾权益 80 和 120 时，结果是 `12 / 100 = 0.12`，展示 12%。

缺季、权益缺失或为负、平均权益为零、单位不支持、缺少来源或版本时保留缺口。旧生产者没有稳定提供上述两项具名归母数据，不能据此承诺存量财报均可复算。

## 重开盈利点评

以下是受信宿主的库函数调用。宿主应从当前账户已批准的范围取得财报库和知识根目录，授权检查必须覆盖两者。不要从客户端或报告 JSON 接受路径、权限或适配器。

```python
from app.research_web.research_skills import (
    UnifiedStoreAdapter, generate_report_skill, reopen_report_skill,
)


def make_report(authorized_db, authorized_wiki):
    adapter = UnifiedStoreAdapter(db_path=authorized_db, wiki_root=authorized_wiki)
    return generate_report_skill(
        'earnings-comment', '600001.SH', adapter=adapter,
        as_of='2026-04-21T10:00:00+08:00', visibility='personal',
    ).to_dict()


def reopen(report_id, load_authorized):
    return reopen_report_skill(report_id, load_authorized=load_authorized)
```

`load_authorized(report_id)` 按不透明 ID 复核当前账户对报告和所有引用来源的访问权，通过后返回原始字典与当前获准的适配器组成的二元组。拒绝时返回 `None` 或抛出 `PermissionError`，调用方不得展示原文。报告保存由宿主负责，本接口不新建保存服务、页面或公开读取路由。不得持久化受限个人查询明细。

显式 `visibility` 要求截止时刻。精确到时刻但省略视角的盈利点评采用个人视角。兼容的仅日期调用在未指定视角时仍走旧公众报告路径。完整的时点输入保存在 S12 盈利点评的 `decision_inputs` 中，其余三类报告同步限制知识引用的截止时间，不承诺所有字段均可重算。公司档案、公告和一致预期缺相同时点凭据时不纳入 S12 当时决策。

为每版知识卡保留独立文件和唯一 `id`，用 `revision_of` 指向原卡，`updated_at` 建议采用带偏移量的精确时刻。重建索引时须保留原卡，正文的 SHA-256、卡片 ID 和更新时间须与索引一致。先筛除截止后才可见的版本，再按修改时间选择观点并限制条数。迟到的旧卡不覆盖较新观点，同一修改时刻的冲突版本不凭 ID 猜测先后。只有新正文时不能用它还原旧观点。

`original` 保留原报告。`verified` 表示引用和决策输入与原时点重算相符，`recalculated` 是按原截止时刻得到的结果。`partial` 表示原有财报或 ROE 缺口仍可复现，具体原因见 `gaps`。`legacy` 只允许按原权限查看旧格式。失去原引用、摘要改变或输入不一致时为 `unverifiable`。今日复盘应按新截止时刻另生成一份，独立标明后续更正。合成示例中 4 月 21 日 10:00 为利润 100、原观点，5 月 8 日 14:30 为 80、修订观点。重开前者仍应显示 100 和原观点。

> **2026-12-25 V3-M1 去内置化**：能力投影去除 `dsh_commit` 绑定，历史会话搜索仅检索当前账号活跃外置 Harness 会话（`source="research_web"`）。
