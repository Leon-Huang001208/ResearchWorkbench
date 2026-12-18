---
name: platform-breakout
description: 对单标的或最多 50 个明确观察标的执行先验窗口平台突破研究分类。
---
# 平台突破研究

运行 `scripts/calculate.py <relative-input.json>`。每个标的仅使用当前观测之前的 `lookback` 根日线：最高价定义阻力、最低价定义支撑，阻力附近触碰次数达到阈值且当前收盘严格越过缓冲边界才为确认突破；仅盘中越界而收盘未确认属于反例。

每次接受一个标的或最多 50 个明确观察标的，每标的最多 1,000 行、合计最多 50,000 行；禁止全市场多年分钟扫描。日期须逐标的严格递增，最新日期等于截止日，OHLC、证券身份、交易日历、单位与前复权口径必须等价。历史不足返回 `insufficient_history`，重复日期和不等价数据失败关闭。

输出是研究信号，不是交易或下单指令；样本、条件、反例、失效条件与数据截止日全部保留。

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_stock_kline`：获取单只股票日线。沪深 A 股历史日线支持 none/qfq/hfq，另有新浪、腾讯近端样本。北交所用 920xxx.BJ，按来源核实复权。港股（00700.HK）和美股（AAPL.US）仅支持 history 不复权日线。本计算要求前复权，不能直接使用港美股不复权日线，缺少等价输入时停止计算
- `get_stock_quote`：每批最多 20 只同市场股票。港股和美股仅支持最近可得收盘快照（snapshot，realtime=false），逐只核对 trade_date。北交所用 920xxx.BJ。沪深 A 股可取快照、交易所/板块分页、分时或新浪原生报价
- `get_trading_calendar`：查询 CN 权威已发布开闭市交易日历
