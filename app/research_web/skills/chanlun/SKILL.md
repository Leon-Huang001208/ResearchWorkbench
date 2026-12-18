---
name: chanlun
description: 对单一标的日线执行确定性的严格分型与非递归笔结构研究。
---
# 缠论确定性结构研究

运行 `scripts/calculate.py <relative-input.json>`。每次只接受一个标的、最多 5,000 根日线。本版本只实现公开透明的“严格局部分型 → 交替确认笔”子集：中心高点/低点必须严格超过指定跨度两侧；同型候选仅保留唯一更极端者；异型候选必须满足最小间隔。相等极值平台、同一中心同时为顶底或过近反向分型均返回 `ambiguous_structure`，不得主观消歧。

算法单次顺序扫描，不递归、不枚举组合，也不声称覆盖中枢、背驰等完整缠论体系。历史少于确认跨度返回 `insufficient_history`；日期、证券身份、OHLC、provider、单位和前复权必须等价。所有记录必须属于同一非空 `asset_id`，结果顶层必填并原样回传该唯一身份；任一记录身份不同均返回 `data_not_equivalent`。输出还包含样本、条件、歧义反例、失效条件与截止日，是研究结构信号，不是交易或下单指令。

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_stock_kline`：获取单只股票日线。沪深 A 股历史日线支持 none/qfq/hfq，另有新浪、腾讯近端样本。北交所用 920xxx.BJ，按来源核实复权。港股（00700.HK）和美股（AAPL.US）仅支持 history 不复权日线。本计算要求前复权，不能直接使用港美股不复权日线，缺少等价输入时停止计算
- `get_stock_quote`：每批最多 20 只同市场股票。港股和美股仅支持最近可得收盘快照（snapshot，realtime=false），逐只核对 trade_date。北交所用 920xxx.BJ。沪深 A 股可取快照、交易所/板块分页、分时或新浪原生报价
- `get_trading_calendar`：查询 CN 权威已发布开闭市交易日历
