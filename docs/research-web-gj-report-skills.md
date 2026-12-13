# 国金 PPTX 四大高频分析报告 Skill 透明重写规范（V2-3.3）

> **定位**：对照国金路演 PPTX S09–S12 章节框架，全部摒弃私有黑盒接口，100% 消费 Research Workbench 自有 Option-A 统一本地标准仓（`UnifiedStoreAdapter`）、DataHub 规范工具与 `research-wiki` V2 知识图谱。  
> **实现入口**：`app/research_web/research_skills/report_skills.py`

## 一、四大报告 Skill 清单与底层消费契约

| Skill ID | 中文名称 | 参照章节 | 核心消费底层 | 研究所建议分组（供 Track B 统一挂接） |
| :--- | :--- | :---: | :--- | :--- |
| `etf-index-valuation-report` | ETF / 指数投价报告 | `GJ-PPTX-S09` | `bars_daily_raw` + `adjustment_factors`、`market_regime_daily`、`wiki_index.sqlite` | `quant-and-funds` |
| `fund-six-module-analysis` | 基金 6 模块深度分析 | `GJ-PPTX-S10` | `fund_records_pit`、DataHub `get_fund_detail`/`get_fund_kline`、`wiki_index.sqlite` | `quant-and-funds` |
| `stock-review` | 个股 7 章深度复盘 | `GJ-PPTX-S11` | `dim_assets`、`bars_daily_raw`、`financial_records_pit`、`flow_margin_pit`、`holders_events_pit`、`waves_dual_level`、`wyckoff`、`investment_masters`、`wiki_index.sqlite` | `company-and-industry` |
| `earnings-comment` | 财报业绩点评 | `GJ-PPTX-S12` | `financial_records_pit`（严格 PIT `available_at`）、`announcements_lhb`、`wiki_index.sqlite`、`model_updater` | `company-and-industry` |

## 二、铁律与诚实缺口边界

1. **零黑盒外部依赖**：所有指标计算在纯 Python 标准库内完成，支持离线 Option-A SQLite 统一仓直读与可选 DataHub executor 回退。
2. **严格 PIT 时间截断**：传入 `as_of` 时，行情动态前复权以 `as_of` 为锚点，财报/龙虎榜/股东/公告强制过滤 `available_at <= as_of`。
3. **缺数诚实标注**：当 `consensus_pit`、`fund_records_pit` 或公告数据尚未补全时，正文一律输出 `--` 并登记到 `StructuredResearchReport.missing_gaps`，严禁编造数字。
4. **并行轨道边界**：本轮不直接修改 Track B 独占的 `app/research_web/capabilities/institute.py`；`report_skills.CAPABILITY_REGISTRATION_MANIFEST` 已导出标准挂接清单，待 Wave 2 合流后统一注册进能力中心 UI 与 `/mcp/harness`。
