---
name: market-microstructure-analysis
description: 解释竞价、盘口深度、买卖价差、成交冲击、跳空、炸板、临停等如何影响价格形成。
---

# 市场微观结构

可按名称独立使用。先记录分析截止时点与时区、证据的实际可见时间，并按[证据规范](references/evidence-protocol.md)区分事实、假设和未知。仅在有会话授权时补充取数。

## 分析步骤

1. 核对交易所、板块、日期、当地时间及竞价阶段。确认涨跌幅、临停、最小价位、订单类型、交易方向与对冲相关规则。证券与衍生品分开核对。
2. 有逐笔或盘口时注明采样频率、档位、交易方向分类算法及数据缺口。报告价差、指定可成交规模下的深度和滑点，按适用的时段基准对比。只有分钟线时，可报告价格与量的变化以及方法局限。
3. 区分新信息重估、流动性一度消失、竞价失衡或可见订单被撤。成交放量需与价格冲击及流动性恢复一起读。订单簿快照不能完整重建隐藏流动性。
4. 事件前说明易脆弱的交易阶段和需观察的容量。盘中记录事件前后同口径价差与深度，分离竞价、连续交易、临停和复牌时段。

交付交易阶段、可观测流动性、冲击范围、竞争机制和下一检查窗口。

## 参考

- Kyle（1985），信息、噪声交易与价格冲击。[论文](https://doi.org/10.2307/1913210)
- 核对实际证券的市场规则和历史有效日期。[上交所规则](https://www.sse.com.cn/lawandrules/) · [港交所市场运作](https://www.hkex.com.hk/Services/Trading/Securities/Overview?sc_lang=en)

## 规范数据工具（DataHub）
优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_stock_quote`：每批最多 20 只同市场股票。港股和美股仅支持最近可得收盘快照（snapshot，realtime=false），逐只核对 trade_date。北交所用 920xxx.BJ。沪深 A 股可取快照、交易所/板块分页、分时或新浪原生报价
- `get_stock_kline`：获取单只股票日线。沪深 A 股历史日线支持 none/qfq/hfq，另有新浪、腾讯近端样本。北交所用 920xxx.BJ，按来源核实复权。港股（00700.HK）和美股（AAPL.US）仅支持 history 不复权日线
- `get_stock_quote`：分页获取新浪沪深 A 股全市场行情快照原生字段
- `get_stock_board`：获取指定交易日的东财沪深 A 股涨停池
- `get_stock_board`：按证券分页获取东财个股龙虎榜上榜日期、原因与净买入
- `get_stock_flow_margin`：默认取近 60 个日历日内个股资金流向（dataset="fund_flow"，必填 start_date/end_date）；技术指标（MACD/RSI/BOLL）待接入
- `get_option_chain`：获取期权日行情、隐含波动率（IV）、希腊字母与 PCR 数据
