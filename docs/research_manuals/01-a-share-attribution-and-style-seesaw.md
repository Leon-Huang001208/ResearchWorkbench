# 手册 01：A 股全历史四维归因 2.0、真 CNE6 多因子货架与双档动态常胜框架 V3 成绩单

> **生成时间**：2026-12-14T01:03:04+00:00 ｜ **严格 PIT 归因波段**：`511802` 段 ｜ **排雷硬否决历史覆盖**：`4084` 股 ｜ **入选常胜框架**：`10` 套 ｜ **真 CNE6 过关实盘因子**：`51` / `160` 项（另含 `488` 项华源 MySQL 待验目录）

## 一、V3-B.1 多宽基防抖市场土壤模型（2015–2026 五态分布）
- **五态交易日分布**：`{"range_chop": 872, "bull_main_wave": 783, "bear_defensive": 597, "rebound_rotation": 551, "bubble_overheat": 99}`
- **四维归因总览**：全部 `511802` 段归因波段中，**启动前存在明确公开 PIT 信号占比 `67.1%`**，其余 `32.9%` 为先知资金/情绪/量价先行。

### 上涨主导驱动 Top 10
| 上涨驱动逻辑 | 波段数 |
| :--- | ---: |
| 炒预期/纯拔估值 | 99219 |
| 低位筹码集中/技术突破 | 78361 |
| 基本面业绩高增/预增催化 | 70170 |
| 股东户数骤降/筹码集中 | 43900 |
| 行业景气/板块β共振 | 43535 |
| 启动前无公开催化(疑似先知资金/纯量价) | 43209 |
| 宏观流动性顺风(M1-M2改善) | 30209 |
| ST摘帽/保壳博弈 | 25880 |
| 大盘系统性普涨 | 22272 |
| 公募/北向机构共识加仓 | 14359 |

### 下跌主导驱动 Top 10
| 下跌驱动逻辑 | 波段数 |
| :--- | ---: |
| 高位获利派发/筹码拥挤踩踏 | 95942 |
| 杀估值/预期证伪回归 | 75342 |
| 行业下行/板块退潮 | 64865 |
| 上方套牢压制/阴跌 | 56945 |
| 业绩恶化/暴雷证伪 | 54344 |
| 技术破位/资金流出 | 29241 |
| 大盘系统性杀跌 | 29181 |
| 股东户数暴增/筹码派发 | 29169 |
| 排雷红线触发(退市/质押/流动性风险) | 11412 |
| 解禁减持/高质押抛压 | 7455 |

## 二、V3-B.2 真 Barra CNE6 中性化多因子货架（按 OOS ICIR 排序）
| 因子 ID | 名称 | 类别 | 原始 RankIC | 中性化 RankIC | 中性化 ICIR | OOS RankIC | OOS ICIR | CNE6 时序 Alpha | 单调性 | 空仓开关年化 | 空仓开关最大回撤 | R1–R10 处置 |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `smart_money_ret_to_10d` | 10 日换手加权收益反转（聪明钱） | `microstructure` | 0.0532 | 0.0311 | 3.69 | 0.0305 | 3.92 | -2.54% | 0.70 | -9.10% | -74.01% | ✅ 上架 |
| `pv_weighted_ret_5d` | 5 日异常换手加权短期反转 | `microstructure` | 0.0403 | 0.0331 | 3.77 | 0.0303 | 3.82 | 1.36% | 0.70 | -9.18% | -73.54% | ❌ 避坑 |
| `amount_ratio_5_20` | 5/20 日成交额缩量比 | `liquidity` | 0.0327 | 0.0259 | 3.52 | 0.0257 | 3.80 | -0.40% | 0.40 | -8.15% | -71.14% | ❌ 避坑 |
| `smart_money_ret_to_20d` | 20 日换手加权收益反转（聪明钱经典） | `microstructure` | 0.0684 | 0.0223 | 3.33 | 0.0199 | 3.51 | 2.24% | 0.70 | -7.23% | -68.31% | ✅ 上架 |
| `gp_margin_delta_pit` | PIT 毛利率边际扩张 | `quality` | 0.0084 | 0.0115 | 1.92 | 0.0124 | 3.46 | 10.19% | 1.00 | -0.82% | -61.91% | ✅ 上架 |
| `price_to_corr_10d` | 10 日收盘价-换手率相关性 | `microstructure` | 0.0541 | 0.0257 | 4.11 | 0.0200 | 3.46 | -1.35% | 1.00 | -4.58% | -62.78% | ✅ 上架 |
| `vcp_range_contraction` | Minervini VCP 振幅收口比(5d/20d) | `momentum` | 0.0209 | 0.0198 | 2.82 | 0.0237 | 3.41 | -3.20% | 0.30 | -10.06% | -76.05% | ❌ 避坑 |
| `price_vol_corr_10d` | 10 日短期量价背离相关性 | `microstructure` | 0.0524 | 0.0249 | 3.97 | 0.0191 | 3.36 | -1.34% | 1.00 | -5.10% | -63.30% | ✅ 上架 |
| `high_dist_20d` | 距 20 日高点回撤深度 | `reversal` | -0.0043 | 0.0412 | 3.07 | 0.0384 | 3.23 | -1.76% | 0.70 | -6.69% | -71.24% | ✅ 上架 |
| `hl_range_5d` | 5 日 Parkinson 日内低振幅 | `low_vol` | 0.0723 | 0.0245 | 2.55 | 0.0328 | 3.16 | -8.02% | 0.10 | -11.08% | -78.97% | ❌ 避坑 |
| `ret_vol_corr_10d` | 10 日涨跌幅-成交量相关性 | `microstructure` | 0.0231 | 0.0172 | 2.83 | 0.0191 | 3.12 | -6.74% | 0.40 | -8.90% | -74.11% | ❌ 避坑 |
| `intraday_rev_5d` | 5 日日内收益反转（散户日内情绪过冲） | `reversal` | 0.0419 | 0.0331 | 3.57 | 0.0269 | 3.10 | 1.95% | 0.70 | -8.40% | -70.97% | ❌ 避坑 |
| `low_dist_10d` | 距 10 日低点反弹幅度反转 | `reversal` | 0.0526 | 0.0352 | 2.77 | 0.0323 | 3.03 | -1.96% | 0.70 | -8.27% | -72.69% | ✅ 上架 |
| `vcp_vol_contraction` | Minervini VCP 波动收敛比(5d/20d) | `momentum` | 0.0071 | 0.0135 | 1.99 | 0.0200 | 2.96 | -8.89% | 0.10 | -10.92% | -78.52% | ❌ 避坑 |
| `intraday_rev_10d` | 10 日日内收益反转 | `reversal` | 0.0509 | 0.0421 | 3.21 | 0.0350 | 2.82 | -2.67% | 0.90 | -6.19% | -70.79% | ✅ 上架 |
| `rev_10d_reversal` | 10 日双周短期反转 | `reversal` | 0.0442 | 0.0426 | 3.00 | 0.0365 | 2.81 | -3.28% | 0.90 | -7.20% | -71.35% | ✅ 上架 |
| `rev_5d_reversal` | 5 日超短期反转 | `reversal` | 0.0354 | 0.0411 | 3.22 | 0.0324 | 2.77 | -0.28% | 0.70 | -8.63% | -71.75% | ❌ 避坑 |
| `low_dist_20d` | 距 20 日低点反弹幅度反转 | `reversal` | 0.0554 | 0.0334 | 2.54 | 0.0297 | 2.68 | -4.48% | 0.70 | -7.87% | -71.90% | ✅ 上架 |
| `growth_delta_pit` | PIT 净利润增速加速度 | `growth` | 0.0135 | 0.0139 | 1.63 | 0.0163 | 2.62 | 0.13% | 1.00 | -1.94% | -57.99% | ✅ 上架 |
| `sw1_rel_mom_10d` | 申万行业内 10 日相对收益反转 | `reversal` | 0.0422 | 0.0406 | 2.91 | 0.0338 | 2.61 | -4.63% | 0.70 | -8.21% | -71.03% | ✅ 上架 |
| `roe_x_growth_pit` | 高 ROE × 高成长复合 | `growth` | 0.0068 | 0.0210 | 3.01 | 0.0162 | 2.59 | 4.42% | 0.90 | -1.48% | -56.32% | ✅ 上架 |
| `low_vol_10d` | 10 日短期低波动因子 | `low_vol` | 0.0706 | 0.0175 | 2.08 | 0.0229 | 2.55 | -5.68% | 0.10 | -10.46% | -77.14% | ❌ 避坑 |
| `vol_of_vol_20d` | 20 日波动率的波动率（VoV） | `low_vol` | 0.0705 | 0.0213 | 2.70 | 0.0200 | 2.55 | 1.88% | 0.30 | -6.22% | -64.63% | ❌ 避坑 |
| `turnover_stability_20d` | 低异常换手率因子 | `liquidity` | 0.0442 | 0.0193 | 2.68 | 0.0161 | 2.54 | -1.34% | 0.40 | -8.43% | -72.09% | ❌ 避坑 |
| `rev_15d_reversal` | 15 日三周均值回归 | `reversal` | 0.0476 | 0.0405 | 2.76 | 0.0340 | 2.53 | -2.83% | 0.90 | -6.65% | -71.02% | ✅ 上架 |
| `amihud_low_to_20d` | 低换手 Amihud 非流动性复合 | `liquidity` | 0.0632 | 0.0266 | 3.02 | 0.0216 | 2.41 | 4.06% | 1.00 | 2.12% | -54.71% | ✅ 上架 |
| `high_dist_40d` | 距 40 日高点回撤深度 | `reversal` | 0.0062 | 0.0367 | 2.44 | 0.0336 | 2.40 | -0.04% | 1.00 | -4.15% | -66.23% | ✅ 上架 |
| `intraday_rev_20d` | 20 日日内收益反转（经典隔夜日内拆分） | `reversal` | 0.0625 | 0.0389 | 2.96 | 0.0311 | 2.39 | -2.40% | 0.90 | -5.14% | -69.02% | ✅ 上架 |
| `vwap_dev_5d` | 5 日收盘偏离日内均价反转 | `reversal` | 0.0274 | 0.0282 | 3.23 | 0.0190 | 2.37 | 5.12% | 0.90 | -7.61% | -69.55% | ❌ 避坑 |
| `bp_x_roe_quality` | BP×ROE 深度质量价值 | `value` | 0.0248 | 0.0144 | 2.45 | 0.0111 | 2.34 | 1.45% | 0.90 | -1.09% | -50.62% | ✅ 上架 |
| `price_to_corr_20d` | 20 日收盘价-换手率相关性 | `microstructure` | 0.0521 | 0.0183 | 2.68 | 0.0141 | 2.33 | -1.83% | 1.00 | -2.80% | -61.87% | ✅ 上架 |
| `ret_vol_corr_20d` | 20 日涨跌幅-成交量相关性（国盛经典） | `microstructure` | 0.0301 | 0.0159 | 2.67 | 0.0136 | 2.33 | -3.80% | 0.70 | -7.44% | -68.30% | ✅ 上架 |
| `overnight_rev_20d` | 20 日隔夜跳空累计因子 | `reversal` | 0.0110 | 0.0189 | 2.90 | 0.0124 | 2.29 | -3.59% | 0.40 | -7.95% | -72.05% | ❌ 避坑 |
| `gp_margin_x_growth` | 毛利率×盈利增速护城河成长 | `growth` | 0.0117 | 0.0212 | 2.56 | 0.0157 | 2.29 | 6.60% | 1.00 | -0.39% | -59.92% | ✅ 上架 |
| `intraday_minus_overnight_20d` | 20 日隔夜-日内剪刀差（华源/国盛经典） | `reversal` | 0.0494 | 0.0202 | 2.97 | 0.0127 | 2.22 | -3.41% | 0.40 | -7.48% | -70.40% | ❌ 避坑 |
| `rev20_x_roe_quality` | 质量托底 20 日超跌反转 | `reversal` | 0.0583 | 0.0381 | 2.60 | 0.0310 | 2.20 | -2.40% | 0.90 | -5.84% | -69.36% | ✅ 上架 |
| `rev_20d_reversal` | A 股 20 日短期反转 | `reversal` | 0.0582 | 0.0383 | 2.60 | 0.0312 | 2.19 | -2.55% | 0.90 | -5.85% | -69.52% | ✅ 上架 |
| `high_dist_10d` | 距 10 日高点回撤深度 | `reversal` | -0.0137 | 0.0299 | 2.47 | 0.0245 | 2.19 | -2.85% | 0.40 | -9.39% | -74.64% | ❌ 避坑 |
| `growth_x_margin_delta` | 净利增速×毛利率扩张共振 | `growth` | 0.0096 | 0.0201 | 2.93 | 0.0155 | 2.18 | 5.41% | 0.90 | -0.99% | -60.11% | ✅ 上架 |
| `sw1_rel_mom_20d` | 申万行业内 20 日相对收益反转 | `reversal` | 0.0546 | 0.0379 | 2.59 | 0.0304 | 2.15 | -2.30% | 0.90 | -6.08% | -67.91% | ✅ 上架 |
| `lhb_net_buy_20d_pit` | 20 日龙虎榜净买入占成交比 | `capital_flow` | -0.0156 | 0.0233 | 2.32 | 0.0227 | 2.10 | -7.53% | 0.40 | -9.99% | -77.24% | ❌ 避坑 |
| `amihud_vol_adj_20d` | 波动率调整 Amihud 非流动性 | `liquidity` | 0.0551 | 0.0334 | 2.25 | 0.0339 | 2.08 | 5.77% | 1.00 | 3.41% | -54.89% | ✅ 上架 |
| `turnover_mean_5d` | 5 日低换手率异象 | `liquidity` | 0.0703 | 0.0222 | 2.11 | 0.0192 | 2.06 | -0.27% | 0.40 | -5.31% | -67.74% | ❌ 避坑 |
| `price_vol_corr_20d` | 20 日量价背离相关性 | `microstructure` | 0.0500 | 0.0167 | 2.41 | 0.0121 | 2.04 | -2.78% | 1.00 | -3.07% | -62.45% | ✅ 上架 |
| `ret_to_corr_20d` | 20 日涨跌幅-换手率相关性 | `microstructure` | 0.0290 | 0.0130 | 2.36 | 0.0117 | 2.02 | -3.25% | 0.40 | -7.38% | -68.49% | ❌ 避坑 |
| `amihud_illiq_60d` | 60 日 Amihud 非流动性因子 | `liquidity` | 0.0187 | 0.0340 | 2.40 | 0.0319 | 1.99 | 7.83% | 1.00 | 2.15% | -59.09% | ✅ 上架 |
| `amihud_illiq_40d` | 40 日双月 Amihud 非流动性 | `liquidity` | 0.0236 | 0.0336 | 2.33 | 0.0321 | 1.98 | 7.27% | 1.00 | 2.22% | -58.67% | ✅ 上架 |
| `amihud_illiq_120d` | 120 日半年 Amihud 非流动性 | `liquidity` | 0.0108 | 0.0319 | 2.31 | 0.0305 | 1.92 | 7.95% | 1.00 | 1.64% | -60.73% | ✅ 上架 |
| `inst_x_roe_quality` | 机构持股×高 ROE 共振 | `capital_flow` | 0.0079 | 0.0038 | 0.62 | 0.0075 | 1.91 | 1.45% | 0.70 | 3.81% | -28.12% | ❌ 避坑 |
| `intraday_rev_40d` | 40 日双月日内收益反转 | `reversal` | 0.0634 | 0.0270 | 2.21 | 0.0237 | 1.89 | -4.65% | 1.00 | -5.03% | -68.23% | ✅ 上架 |
| `sp_x_gp_margin` | SP×毛利率营收质量锚 | `value` | 0.0311 | 0.0042 | 0.77 | 0.0073 | 1.89 | 5.91% | 0.60 | 0.90% | -50.82% | ❌ 避坑 |
| `amihud_illiq_20d` | 20 日 Amihud 非流动性因子 | `liquidity` | 0.0317 | 0.0315 | 2.11 | 0.0304 | 1.86 | 5.69% | 1.00 | 1.60% | -58.78% | ✅ 上架 |
| `low_dist_40d` | 距 40 日低点反弹幅度反转 | `reversal` | 0.0604 | 0.0240 | 1.83 | 0.0205 | 1.85 | -8.52% | 0.30 | -9.48% | -74.93% | ❌ 避坑 |
| `high_dist_60d` | 距 60 日高点回撤深度 | `reversal` | 0.0120 | 0.0324 | 2.03 | 0.0281 | 1.84 | -1.97% | 1.00 | -3.67% | -64.01% | ✅ 上架 |
| `roe_delta_pit` | PIT 单季 ROE 环比/同比改善 | `quality` | 0.0074 | 0.0139 | 1.94 | 0.0109 | 1.80 | 0.43% | 0.80 | -2.90% | -57.59% | ✅ 上架 |
| `amihud_illiq_10d` | 10 日短期 Amihud 非流动性 | `liquidity` | 0.0389 | 0.0298 | 2.03 | 0.0286 | 1.79 | 5.36% | 1.00 | 1.41% | -58.18% | ✅ 上架 |
| `vwap_dev_10d` | 10 日收盘偏离均价反转 | `reversal` | 0.0295 | 0.0232 | 2.82 | 0.0132 | 1.77 | 2.44% | 0.70 | -6.52% | -69.76% | ✅ 上架 |
| `low_vol_60d` | 60 日季度低波动因子 | `low_vol` | 0.0614 | 0.0077 | 0.76 | 0.0177 | 1.72 | -2.19% | -0.30 | -7.39% | -70.03% | ❌ 避坑 |
| `smart_money_ret_to_40d` | 40 日换手加权收益反转（聪明钱） | `microstructure` | 0.0698 | 0.0143 | 1.70 | 0.0131 | 1.71 | -2.32% | 0.70 | -7.18% | -68.51% | ✅ 上架 |
| `ret_vol_corr_60d` | 60 日涨跌幅-成交量相关性 | `microstructure` | 0.0307 | 0.0147 | 2.17 | 0.0106 | 1.67 | -4.09% | 0.70 | -5.11% | -63.33% | ✅ 上架 |
| `upside_vol_20d` | 20 日上行脉冲波动惩罚 | `low_vol` | 0.0784 | 0.0119 | 1.31 | 0.0152 | 1.62 | -1.93% | -0.30 | -8.69% | -71.83% | ❌ 避坑 |
| `earnings_growth_pit` | 严格 PIT 归母净利润同比增速 | `growth` | 0.0113 | 0.0149 | 1.66 | 0.0130 | 1.61 | 3.41% | 1.00 | -0.91% | -59.14% | ✅ 上架 |
| `hl_range_60d` | 60 日 Parkinson 日内低振幅 | `low_vol` | 0.0576 | 0.0117 | 1.00 | 0.0190 | 1.57 | -5.67% | -0.40 | -7.02% | -67.07% | ❌ 避坑 |
| `roe_x_np_margin` | ROE×净利率盈利质量复合 | `quality` | -0.0019 | 0.0221 | 2.23 | 0.0185 | 1.57 | 3.66% | 0.60 | -3.33% | -56.02% | ✅ 上架 |
| `low_dist_60d` | 距 60 日低点反弹幅度反转 | `reversal` | 0.0608 | 0.0191 | 1.49 | 0.0168 | 1.55 | -9.86% | 0.30 | -9.81% | -76.89% | ❌ 避坑 |
| `intraday20_x_amihud` | 非流动性加权日内反转 | `microstructure` | 0.0456 | 0.0139 | 2.18 | 0.0088 | 1.55 | -0.75% | 0.90 | -6.21% | -67.84% | ✅ 上架 |
| `ep_x_growth_delta` | 盈利收益率×增速加速度 | `growth` | 0.0292 | 0.0101 | 1.83 | 0.0066 | 1.54 | 5.44% | 0.70 | 0.49% | -54.52% | ❌ 避坑 |
| `ma_align_20_60` | 20/60 日均线多头扩张度 | `momentum` | -0.0462 | 0.0161 | 1.36 | 0.0184 | 1.51 | 5.94% | 0.40 | -5.52% | -69.66% | ❌ 避坑 |
| `low_vol_20d` | 20 日低波动率异象 | `low_vol` | 0.0693 | 0.0111 | 1.15 | 0.0149 | 1.50 | -4.70% | -0.30 | -8.80% | -72.74% | ❌ 避坑 |
| `turnover_cv_20d` | 20 日换手率变异系数 | `liquidity` | 0.0495 | 0.0178 | 2.53 | 0.0078 | 1.45 | 8.51% | 0.70 | -5.47% | -64.28% | ❌ 避坑 |
| `roe_x_gp_margin` | ROE×毛利率护城河复合 | `quality` | 0.0048 | 0.0167 | 2.70 | 0.0072 | 1.44 | 1.48% | 0.60 | -2.63% | -55.69% | ❌ 避坑 |
| `div_yield_x_roe` | 股息率×ROE 红利质量锚 | `value` | 0.0233 | 0.0060 | 1.02 | 0.0075 | 1.44 | 3.27% | 0.50 | -2.71% | -56.41% | ❌ 避坑 |
| `intraday_rev_60d` | 60 日季度日内收益反转 | `reversal` | 0.0600 | 0.0214 | 1.90 | 0.0169 | 1.43 | -4.67% | 0.90 | -4.98% | -68.13% | ✅ 上架 |
| `max_ret_60d` | 60 日最大单日涨幅异象（季度 MAX） | `low_vol` | 0.0619 | 0.0019 | 0.26 | 0.0083 | 1.41 | 1.28% | 0.00 | -6.80% | -68.50% | ❌ 避坑 |
| `volume_cv_20d` | 20 日成交量变异系数 | `liquidity` | 0.0468 | 0.0185 | 2.52 | 0.0079 | 1.40 | 9.14% | 0.70 | -5.15% | -63.49% | ❌ 避坑 |
| `sw1_rel_mom_40d` | 申万行业内 40 日相对收益反转 | `reversal` | 0.0530 | 0.0240 | 1.61 | 0.0204 | 1.38 | -4.77% | 1.00 | -6.86% | -67.05% | ✅ 上架 |
| `ep_x_roe_quality` | EP×ROE 质量估值共振 | `value` | 0.0135 | 0.0121 | 1.62 | 0.0081 | 1.38 | 4.36% | 0.90 | -1.62% | -51.70% | ✅ 上架 |
| `atr_pct_20d` | 20 日归一化 ATR 低波动 | `low_vol` | 0.0716 | 0.0121 | 1.13 | 0.0157 | 1.36 | -7.76% | -0.40 | -8.61% | -71.21% | ❌ 避坑 |
| `rev_30d_reversal` | 30 日月度半平滑反转 | `reversal` | 0.0600 | 0.0281 | 1.87 | 0.0201 | 1.36 | -4.66% | 0.90 | -7.64% | -69.29% | ✅ 上架 |
| `hl_range_20d` | 20 日 Parkinson 日内低振幅 | `low_vol` | 0.0693 | 0.0115 | 1.04 | 0.0159 | 1.36 | -10.30% | -0.40 | -9.81% | -75.35% | ❌ 避坑 |
| `rev_40d_reversal` | 40 日双月均值回归 | `reversal` | 0.0592 | 0.0240 | 1.62 | 0.0203 | 1.36 | -5.84% | 1.00 | -6.86% | -68.47% | ✅ 上架 |
| `amount_std_20d` | 20 日对数成交额稳定性 | `liquidity` | 0.0568 | 0.0165 | 2.08 | 0.0083 | 1.35 | 5.76% | 0.40 | -5.77% | -66.26% | ❌ 避坑 |
| `bp_mrq_pit` | 账面市值比 BP(MRQ) | `value` | 0.0401 | 0.0041 | 0.38 | 0.0122 | 1.27 | 3.83% | 0.10 | -1.44% | -57.53% | ❌ 避坑 |
| `smart_money_ret_to_60d` | 60 日换手加权收益反转（聪明钱） | `microstructure` | 0.0659 | 0.0105 | 1.16 | 0.0102 | 1.20 | -0.63% | 0.70 | -7.03% | -68.26% | ✅ 上架 |
| `roe_to_vol_quality` | 低波高 ROE 质量因子 | `quality` | 0.0223 | 0.0129 | 1.98 | 0.0052 | 1.03 | 1.92% | 1.00 | -2.11% | -53.78% | ❌ 避坑 |
| `quality_growth_value_anchor` | 盈利增速×估值安全锚 | `growth` | 0.0029 | 0.0131 | 1.33 | 0.0116 | 1.03 | 1.03% | 1.00 | -0.31% | -50.88% | ✅ 上架 |
| `turnover_std_60d` | 60 日换手率波动率 | `liquidity` | 0.0573 | 0.0155 | 1.41 | 0.0099 | 1.02 | 0.81% | 0.90 | -3.57% | -67.15% | ✅ 上架 |
| `growth_low_to_pit` | 低拥挤盈利高增长 | `growth` | 0.0084 | 0.0120 | 1.82 | 0.0070 | 1.01 | 3.47% | 0.70 | -1.09% | -60.36% | ❌ 避坑 |
| `max_ret_20d` | 20 日最大单日涨幅异象（MAX 彩票效应） | `low_vol` | 0.0727 | 0.0114 | 1.88 | 0.0058 | 0.95 | 1.40% | 0.40 | -8.76% | -72.87% | ❌ 避坑 |
| `downside_vol_20d` | 20 日下行半方差低波 | `low_vol` | 0.0373 | 0.0046 | 0.45 | 0.0093 | 0.93 | -8.43% | -0.30 | -10.09% | -76.67% | ❌ 避坑 |
| `garp_ep_growth_pit` | GARP 合理估值成长复合 | `growth` | 0.0262 | 0.0094 | 1.78 | 0.0046 | 0.92 | 2.88% | 0.90 | -0.30% | -56.41% | ❌ 避坑 |
| `mom_250_skip20` | 剔除近 1 月的 250 日年度动量 | `momentum` | -0.0033 | 0.0129 | 1.19 | 0.0107 | 0.92 | 1.02% | 0.40 | -2.26% | -47.24% | ❌ 避坑 |
| `turnover_std_120d` | 120 日半年换手率稳定性 | `liquidity` | 0.0478 | 0.0133 | 1.19 | 0.0086 | 0.89 | 1.27% | 0.90 | -3.01% | -67.52% | ✅ 上架 |
| `upper_shadow_20d` | 20 日上影线抛压均值 | `microstructure` | 0.0621 | 0.0010 | 0.15 | 0.0059 | 0.88 | -17.09% | -0.40 | -13.65% | -85.12% | ❌ 避坑 |
| `turnover_decay_10_60` | 10/60 日换手率衰减比 | `liquidity` | 0.0466 | 0.0088 | 1.24 | 0.0054 | 0.83 | -4.49% | 0.10 | -9.71% | -75.98% | ❌ 避坑 |
| `turnover_mean_60d` | 60 日季均低换手率 | `liquidity` | 0.0501 | 0.0106 | 0.92 | 0.0080 | 0.82 | -1.29% | 0.40 | -4.84% | -69.12% | ❌ 避坑 |
| `shadow_balance_20d` | 20 日上下影线博弈净支撑 | `microstructure` | 0.0323 | -0.0022 | -0.37 | 0.0047 | 0.81 | -13.70% | -0.70 | -12.15% | -82.32% | ❌ 避坑 |
| `np_margin_x_growth` | 净利率×盈利增速成长质量 | `growth` | 0.0056 | 0.0160 | 1.85 | 0.0072 | 0.81 | 4.84% | 0.90 | -1.37% | -57.62% | ❌ 避坑 |
| `rev_60d_reversal` | 60 日季度均值回归 | `reversal` | 0.0545 | 0.0169 | 1.16 | 0.0117 | 0.80 | -6.12% | 0.90 | -7.78% | -67.58% | ✅ 上架 |
| `turnover_mean_120d` | 120 日半年低换手率因子 | `liquidity` | 0.0423 | 0.0093 | 0.82 | 0.0074 | 0.80 | 0.55% | 0.70 | -4.60% | -70.33% | ❌ 避坑 |

### 多因子滚动截面合成模型（原生 LightGBM vs Ridge，严格样本内选特征 + 动态 embargo）
| 模型 | 运行后端 | OOS RankIC | OOS ICIR | 空仓开关年化 | 空仓开关最大回撤 | 满仓年化 | 满仓最大回撤 | 空仓期占比 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `rolling_ridge` | `sklearn_native_ridge` | 0.0758 | 3.80 | -8.47% | -63.66% | 1.29% | -59.46% | 22.2% |
| `rolling_gbdt_stumps` | `lightgbm_native_gbdt` | 0.0798 | 4.07 | -4.42% | -59.70% | 6.24% | -52.45% | 22.2% |

## 三、V3-B.4 精选常胜框架库（高波右侧主升浪簇 + 债金避险盾 + Kill-Switch 消融对照）
| 框架 ID | 名称 | 流派 | 带开关年化 | 带开关最大回撤 | 满仓硬扛最大回撤 | 回撤压降 | OOS 年化 | OOS 夏普 | 空仓/避险占比 |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fw_20_bond_gold_crisis_shield` | 国债 + 黄金危机避险盾框架 | 危机避险绝对收益 | 5.50% | -7.67% | -20.29% | 12.62pct | 8.36% | 1.04 | 38.3% |
| `fw_26_lgbm_rightside_alpha_high_beta` | V3 LightGBM 滚动多因子右侧高弹性主升浪框架 | 机器学习右侧高弹性 | 7.58% | -37.00% | -48.60% | 11.60pct | 17.90% | 0.83 | 54.4% |
| `fw_13_high_elasticity_growth_swing` | 成长高弹性波段顺势框架 | 双创/弹性波段 | 2.78% | -20.15% | -61.86% | 41.71pct | 8.22% | 0.75 | 82.7% |
| `fw_01_deep_value_low_vol_dividend` | 深度价值低波红利左侧框架 | 深度价值 + 低波红利 | 5.87% | -25.50% | -31.38% | 5.88pct | 12.95% | 0.60 | 3.6% |
| `fw_09_macro_all_weather_parity` | 宏观全天候股债金动态平价框架 | 宏观全天候 | 3.48% | -9.92% | -23.62% | 13.70pct | 5.49% | 0.51 | 23.1% |
| `fw_03_seven_dim_resonance_trend` | 七维共振右侧趋势 + 5:1 盈亏比框架 | 右侧趋势 + 多维共振 | 3.98% | -42.00% | -48.16% | 6.16pct | 5.39% | 0.24 | 57.7% |
| `fw_27_high_beta_etf_sector_main_wave` | V3 双创/科技主线高弹性 ETF 右侧主升浪框架 | 高弹性主线 ETF 右侧波段 | 6.67% | -28.72% | -55.41% | 26.69pct | 2.65% | 0.03 | 33.7% |
| `fw_02_extreme_panic_ice_contrarian` | 极端恐慌冰点左侧反击框架 | 左侧逆向 + 情绪冰点 | 2.67% | -44.94% | -59.29% | 14.35pct | 0.44% | -0.06 | 69.3% |
| `fw_12_small_cap_low_vol_reversion` | 中小盘低波非流动性反转框架 | 中小盘量化 | -4.98% | -71.27% | -61.14% | -10.13pct | -1.65% | -0.15 | 24.2% |
| `fw_15_boll_squeeze_expansion` | 低波收口 + 量价背离启动框架 | 技术指标共振 | 1.02% | -34.28% | -37.92% | 3.64pct | -1.77% | -0.30 | 24.2% |

### V3 双档 Meta-Regime 动态框架调度器成绩对照（进攻主档 vs 稳健对照档 vs 沪深300基准）
| 组合档位 | 全期年化 | 全期最大回撤 | 全期夏普 | OOS(2022–2026)年化 | OOS最大回撤 | OOS夏普 | OOS Calmar | 防御/避险期占比 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **进攻主档 (`right_side_high_beta`)** | 1.90% | -24.01% | -0.01 | 6.84% | -10.15% | 0.66 | 0.67 | 37.8% |
| **稳健对照档 (`steady_balanced`)** | 2.58% | -14.45% | 0.10 | 7.13% | -8.13% | 1.05 | 0.88 | 74.6% |
| 沪深300 买入持有基准 | 0.34% | -44.78% | -0.08 | -3.96% | -34.29% | -0.36 | -0.12 | 0.0% |
- **Meta-Regime 主档全期摘要**：年化 `1.9%` ｜ 最大回撤 `-24.01%` ｜ 夏普 `-0.01`（等权无调度对照：年化 `4.47%` / 最大回撤 `-22.51%`）
- **最新市场土壤（`2026-12-11`）**：【进攻主档·结构反弹轮动】中盘/成长宽度修复与涨停赚钱效应回暖，激活右侧弹性与量化框架 ｜ 激活权重 `0.82` ｜ 现金/债金避险缓冲 `0.18` ｜ Decay↔Meta 一致性校验：`PASS (0矛盾)`

## 四、L1 周频大类配置三档策略 & L3 电风扇调仓频率对照
| 策略类别 | 区间 | 年化 CAGR | 最大回撤 | Calmar | 夏普 | 正收益年占比 | 年换手 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 一、稳健低波/绝对收益类 | `2014-01-02..2026-12-11` | 4.09% | -6.52% | 0.63 | 0.63 | 84.6% | 0.52 |
| 二、平衡进取/趋势波段类 | `2014-01-02..2026-12-11` | 4.48% | -9.43% | 0.47 | 0.55 | 92.3% | 1.19 |
| 三、高波高赔率/锐度博弈类 | `2014-01-02..2026-12-11` | 4.28% | -9.63% | 0.44 | 0.4 | 76.9% | 1.42 |
| 50/35/15 杠铃合并组合 | `2014-01-02..2026-12-11` | 4.22% | -7.41% | 0.57 | 0.57 | 92.3% | 0.8 |
| 沪深300ETF 基准 | `2014-01-02..2026-12-11` | 4.24% | -46.31% | 0.09 | 0.1 | 53.8% | 0.04 |

### L3 申万行业轮动频率对照（电风扇降频验证）
| 调仓频率模式 | 全历史年化 | 全历史最大回撤 | 电风扇期年化 | 电风扇期最大回撤 | 年换手 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `1d_daily_chase` | -0.67% | -67.47% | -5.78% | -43.79% | 43.76 |
| `3d_fast_rot` | -0.07% | -63.77% | -7.28% | -45.16% | 25.05 |
| `5d_weekly` | -0.07% | -68.79% | -2.76% | -41.62% | 19.73 |
| `10d_biweekly` | -0.92% | -70.02% | -6.93% | -52.26% | 14.3 |
| `20d_monthly` | -5.51% | -77.53% | -8.69% | -43.61% | 10.28 |
| `weekly_fan_adaptive_shield` | -4.56% | -71.57% | -8.43% | -34.29% | 20.95 |

## 五、策略衰减监控（Decay Monitor）
```json
{
  "available": true,
  "generated_at": "2026-12-14T01:02:37+00:00",
  "summary": {
    "frameworks_total": 10,
    "frameworks_green": 5,
    "frameworks_yellow": 1,
    "frameworks_red": 4,
    "defensive_shields_green": 2,
    "equity_offensive_green": 3,
    "patterns_total": 42,
    "patterns_green": 15,
    "patterns_yellow": 23,
    "patterns_red": 4
  },
  "frameworks": [
    {
      "framework_id": "fw_20_bond_gold_crisis_shield",
      "name": "国债 + 黄金危机避险盾框架",
      "school": "危机避险绝对收益",
      "risk_archetype": "defensive_shield",
      "as_of_date": "2026-11-27",
      "oos_cagr_pct": 8.36,
      "oos_sharpe": 1.04,
      "oos_max_dd_pct": -7.67,
      "is_max_dd_pct": -4.78,
      "dd_breach_ratio": 1.53,
      "status": "GREEN_HEALTHY",
      "recommended_weight_multiplier": 1.0,
      "action": "【债金防御绿灯】低回撤正夏普避险有效，维持全额防御/危机盾预算"
    },
    {
      "framework_id": "fw_26_lgbm_rightside_alpha_high_beta",
      "name": "V3 LightGBM 滚动多因子右侧高弹性主升浪框架",
      "school": "机器学习右侧高弹性",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-12-02",
      "oos_cagr_pct": 17.9,
      "oos_sharpe": 0.83,
      "oos_max_dd_pct": -22.78,
      "is_max_dd_pct": -37.0,
      "dd_breach_ratio": 0.62,
      "status": "GREEN_HEALTHY",
      "recommended_weight_multiplier": 1.0,
      "action": "【权益进攻绿灯】样本外 Alpha 与风控健康，维持 Meta-Regime 正常动态风险预算"
    },
    {
      "framework_id": "fw_13_high_elasticity_growth_swing",
      "name": "成长高弹性波段顺势框架",
      "school": "双创/弹性波段",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-11-27",
      "oos_cagr_pct": 8.22,
      "oos_sharpe": 0.75,
      "oos_max_dd_pct": -6.5,
      "is_max_dd_pct": -20.15,
      "dd_breach_ratio": 0.32,
      "status": "GREEN_HEALTHY",
      "recommended_weight_multiplier": 1.0,
      "action": "【权益进攻绿灯】样本外 Alpha 与风控健康，维持 Meta-Regime 正常动态风险预算"
    },
    {
      "framework_id": "fw_01_deep_value_low_vol_dividend",
      "name": "深度价值低波红利左侧框架",
      "school": "深度价值 + 低波红利",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-12-02",
      "oos_cagr_pct": 12.95,
      "oos_sharpe": 0.6,
      "oos_max_dd_pct": -18.06,
      "is_max_dd_pct": -25.5,
      "dd_breach_ratio": 0.71,
      "status": "GREEN_HEALTHY",
      "recommended_weight_multiplier": 1.0,
      "action": "【权益进攻绿灯】样本外 Alpha 与风控健康，维持 Meta-Regime 正常动态风险预算"
    },
    {
      "framework_id": "fw_09_macro_all_weather_parity",
      "name": "宏观全天候股债金动态平价框架",
      "school": "宏观全天候",
      "risk_archetype": "defensive_shield",
      "as_of_date": "2026-11-27",
      "oos_cagr_pct": 5.49,
      "oos_sharpe": 0.51,
      "oos_max_dd_pct": -5.56,
      "is_max_dd_pct": -9.92,
      "dd_breach_ratio": 0.56,
      "status": "GREEN_HEALTHY",
      "recommended_weight_multiplier": 1.0,
      "action": "【债金防御绿灯】低回撤正夏普避险有效，维持全额防御/危机盾预算"
    },
    {
      "framework_id": "fw_03_seven_dim_resonance_trend",
      "name": "七维共振右侧趋势 + 5:1 盈亏比框架",
      "school": "右侧趋势 + 多维共振",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-12-02",
      "oos_cagr_pct": 5.39,
      "oos_sharpe": 0.24,
      "oos_max_dd_pct": -20.73,
      "is_max_dd_pct": -42.0,
      "dd_breach_ratio": 0.49,
      "status": "YELLOW_DECAY_WATCH",
      "recommended_weight_multiplier": 0.5,
      "action": "【权益进攻黄灯】样本外衰减观察期，自动降权 50% 并将释放预算转入绿灯框架或防御盾"
    },
    {
      "framework_id": "fw_27_high_beta_etf_sector_main_wave",
      "name": "V3 双创/科技主线高弹性 ETF 右侧主升浪框架",
      "school": "高弹性主线 ETF 右侧波段",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-11-27",
      "oos_cagr_pct": 2.65,
      "oos_sharpe": 0.03,
      "oos_max_dd_pct": -28.72,
      "is_max_dd_pct": -26.83,
      "dd_breach_ratio": 1.07,
      "status": "RED_SUSPEND",
      "recommended_weight_multiplier": 0.0,
      "action": "【权益进攻红灯】样本外夏普 <0.05、收益严重衰减或回撤 >35%，强制归零并顺延至同土壤绿灯/债金盾"
    },
    {
      "framework_id": "fw_02_extreme_panic_ice_contrarian",
      "name": "极端恐慌冰点左侧反击框架",
      "school": "左侧逆向 + 情绪冰点",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-12-02",
      "oos_cagr_pct": 0.44,
      "oos_sharpe": -0.06,
      "oos_max_dd_pct": -42.41,
      "is_max_dd_pct": -30.68,
      "dd_breach_ratio": 1.38,
      "status": "RED_SUSPEND",
      "recommended_weight_multiplier": 0.0,
      "action": "【权益进攻红灯】样本外夏普 <0.05、收益严重衰减或回撤 >35%，强制归零并顺延至同土壤绿灯/债金盾"
    },
    {
      "framework_id": "fw_12_small_cap_low_vol_reversion",
      "name": "中小盘低波非流动性反转框架",
      "school": "中小盘量化",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-12-02",
      "oos_cagr_pct": -1.65,
      "oos_sharpe": -0.15,
      "oos_max_dd_pct": -38.61,
      "is_max_dd_pct": -71.27,
      "dd_breach_ratio": 0.54,
      "status": "RED_SUSPEND",
      "recommended_weight_multiplier": 0.0,
      "action": "【权益进攻红灯】样本外夏普 <0.05、收益严重衰减或回撤 >35%，强制归零并顺延至同土壤绿灯/债金盾"
    },
    {
      "framework_id": "fw_15_boll_squeeze_expansion",
      "name": "低波收口 + 量价背离启动框架",
      "school": "技术指标共振",
      "risk_archetype": "equity_offensive",
      "as_of_date": "2026-12-02",
      "oos_cagr_pct": -1.77,
      "oos_sharpe": -0.3,
      "oos_max_dd_pct": -25.1,
      "is_max_dd_pct": -34.28,
      "dd_breach_ratio": 0.73,
      "status": "RED_SUSPEND",
      "recommended_weight_multiplier": 0.0,
      "action": "【权益进攻红灯】样本外夏普 <0.05、收益严重衰减或回撤 >35%，强制归零并顺延至同土壤绿灯/债金盾"
    }
  ],
  "patterns": [
    {
      "pattern_id": "boll_mid_support",
      "pattern_name": "多头回踩布林中轨企稳",
      "category": "boll",
      "sample_count": 611511,
      "oos_is_win_pct": 47.4,
      "oos_out_win_pct": 45.4,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "red_three_soldiers",
      "pattern_name": "低位红三兵连续小阳推升",
      "category": "top_warning",
      "sample_count": 365675,
      "oos_is_win_pct": 47.8,
      "oos_out_win_pct": 48.8,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "boll_walk_upper",
      "pattern_name": "布林开口沿上轨主升加速",
      "category": "boll",
      "sample_count": 337529,
      "oos_is_win_pct": 47.2,
      "oos_out_win_pct": 44.2,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "boll_touch_lower_rebound",
      "pattern_name": "触及布林下轨阳线止跌",
      "category": "boll",
      "sample_count": 321990,
      "oos_is_win_pct": 47.9,
      "oos_out_win_pct": 51.0,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "boll_hug_lower_knife",
      "pattern_name": "布林开口贴下轨阴跌飞刀",
      "category": "boll",
      "sample_count": 304965,
      "oos_is_win_pct": 51.3,
      "oos_out_win_pct": 48.0,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "chip_heavy_overhead_trap",
      "pattern_name": "上方套牢峰沉重压制反弹受阻",
      "category": "chip",
      "sample_count": 295827,
      "oos_is_win_pct": 49.6,
      "oos_out_win_pct": 49.0,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "kdj_oversold_golden_cross",
      "pattern_name": "KDJ超卖区(<20)低位金叉",
      "category": "indicator",
      "sample_count": 280621,
      "oos_is_win_pct": 50.6,
      "oos_out_win_pct": 50.1,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "rsi_oversold_rebound",
      "pattern_name": "RSI6超卖(<20)拐头修复",
      "category": "indicator",
      "sample_count": 274006,
      "oos_is_win_pct": 51.9,
      "oos_out_win_pct": 53.3,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "obv_new_high_before_price",
      "pattern_name": "OBV先于股价创60日新高(吸筹)",
      "category": "indicator",
      "sample_count": 239383,
      "oos_is_win_pct": 47.3,
      "oos_out_win_pct": 42.1,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "macd_zero_golden_cross",
      "pattern_name": "MACD零轴上方二次金叉",
      "category": "indicator",
      "sample_count": 178984,
      "oos_is_win_pct": 48.2,
      "oos_out_win_pct": 41.7,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "chip_price_cross_avg_cost",
      "pattern_name": "放量站上市场平均成本线",
      "category": "chip",
      "sample_count": 175028,
      "oos_is_win_pct": 46.3,
      "oos_out_win_pct": 41.9,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "vcp_contraction",
      "pattern_name": "VCP波动率递减收敛突破",
      "category": "bottom",
      "sample_count": 149072,
      "oos_is_win_pct": 46.8,
      "oos_out_win_pct": 44.8,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "platform_breakout_60d",
      "pattern_name": "60日平台放量突破",
      "category": "breakout",
      "sample_count": 135886,
      "oos_is_win_pct": 47.5,
      "oos_out_win_pct": 41.0,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "boll_extreme_squeeze_down",
      "pattern_name": "布林极限缩口向下破位",
      "category": "boll",
      "sample_count": 133601,
      "oos_is_win_pct": 53.5,
      "oos_out_win_pct": 49.9,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "ma_ribbon_convergence_fan",
      "pattern_name": "多周期均线粘合向上发散",
      "category": "bottom",
      "sample_count": 125782,
      "oos_is_win_pct": 47.7,
      "oos_out_win_pct": 44.3,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "boll_extreme_squeeze_up",
      "pattern_name": "布林极限缩口向上变盘",
      "category": "boll",
      "sample_count": 125493,
      "oos_is_win_pct": 45.1,
      "oos_out_win_pct": 47.2,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "bias_extreme_oversold",
      "pattern_name": "BIAS24极端负乖离超跌修复",
      "category": "indicator",
      "sample_count": 122509,
      "oos_is_win_pct": 56.2,
      "oos_out_win_pct": 56.3,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "ma_bull_pullback_ma20",
      "pattern_name": "多头排列缩量回踩MA20企稳",
      "category": "breakout",
      "sample_count": 114954,
      "oos_is_win_pct": 47.4,
      "oos_out_win_pct": 42.4,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "chip_break_peak_low_overhead",
      "pattern_name": "放量突破主筹码峰且上方套牢轻",
      "category": "chip",
      "sample_count": 107131,
      "oos_is_win_pct": 46.8,
      "oos_out_win_pct": 39.7,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "kdj_overbought_dead_cross",
      "pattern_name": "KDJ超买区(>80)高位死叉预警",
      "category": "indicator",
      "sample_count": 106126,
      "oos_is_win_pct": 50.3,
      "oos_out_win_pct": 57.6,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "volume_surge_start",
      "pattern_name": "低位倍量/堆量阳线启动",
      "category": "top_warning",
      "sample_count": 104349,
      "oos_is_win_pct": 44.8,
      "oos_out_win_pct": 45.4,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "gap_up_no_fill",
      "pattern_name": "向上跳空突破3日不回补",
      "category": "breakout",
      "sample_count": 92068,
      "oos_is_win_pct": 46.5,
      "oos_out_win_pct": 42.9,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "macd_bottom_divergence",
      "pattern_name": "MACD底背离转强",
      "category": "indicator",
      "sample_count": 91066,
      "oos_is_win_pct": 45.2,
      "oos_out_win_pct": 52.9,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "ground_vol_gentle_rise",
      "pattern_name": "地量见地价+温和堆量启动",
      "category": "bottom",
      "sample_count": 80684,
      "oos_is_win_pct": 44.7,
      "oos_out_win_pct": 51.1,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "macd_top_divergence",
      "pattern_name": "MACD顶背离预警",
      "category": "indicator",
      "sample_count": 67057,
      "oos_is_win_pct": 47.4,
      "oos_out_win_pct": 52.6,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "immortal_guide_confirm",
      "pattern_name": "仙人指路长上影次日承接反包",
      "category": "top_warning",
      "sample_count": 66117,
      "oos_is_win_pct": 45.2,
      "oos_out_win_pct": 42.8,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "double_bottom_w",
      "pattern_name": "双底(W底)颈线突破",
      "category": "bottom",
      "sample_count": 65315,
      "oos_is_win_pct": 43.0,
      "oos_out_win_pct": 43.2,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "platform_breakout_250d",
      "pattern_name": "创一年新高放量突破",
      "category": "breakout",
      "sample_count": 55172,
      "oos_is_win_pct": 50.4,
      "oos_out_win_pct": 39.3,
      "status": "RED_SUSPEND",
      "action": "样本外胜率大幅衰减(>10pp)，暂停单独采信该形态"
    },
    {
      "pattern_id": "cup_and_handle",
      "pattern_name": "杯柄形态右侧突破",
      "category": "breakout",
      "sample_count": 40109,
      "oos_is_win_pct": 48.6,
      "oos_out_win_pct": 44.7,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "chip_low_single_peak",
      "pattern_name": "低位筹码单峰密集潜伏",
      "category": "bottom",
      "sample_count": 33746,
      "oos_is_win_pct": 44.4,
      "oos_out_win_pct": 42.5,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "n_shape_rebound",
      "pattern_name": "涨停N字反包",
      "category": "breakout",
      "sample_count": 25518,
      "oos_is_win_pct": 41.1,
      "oos_out_win_pct": 31.5,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "chip_profit_90_high_vol",
      "pattern_name": "获利盘>90%高位放量派发预警",
      "category": "chip",
      "sample_count": 22169,
      "oos_is_win_pct": 48.5,
      "oos_out_win_pct": 58.3,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "box_compression_breakout",
      "pattern_name": "长期箱体压缩放量突破",
      "category": "bottom",
      "sample_count": 20711,
      "oos_is_win_pct": 52.8,
      "oos_out_win_pct": 41.2,
      "status": "RED_SUSPEND",
      "action": "样本外胜率大幅衰减(>10pp)，暂停单独采信该形态"
    },
    {
      "pattern_id": "mid_air_refuel",
      "pattern_name": "空中加油上涨中继突破",
      "category": "breakout",
      "sample_count": 19668,
      "oos_is_win_pct": 48.6,
      "oos_out_win_pct": 42.3,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "limit_up_double_cannon",
      "pattern_name": "涨停双响炮(涨停-洗盘-再涨停)",
      "category": "breakout",
      "sample_count": 18167,
      "oos_is_win_pct": 43.7,
      "oos_out_win_pct": 32.8,
      "status": "RED_SUSPEND",
      "action": "样本外胜率大幅衰减(>10pp)，暂停单独采信该形态"
    },
    {
      "pattern_id": "limit_up_break_big_yin_top",
      "pattern_name": "连涨/涨停后断板巨阴A杀预警",
      "category": "top_warning",
      "sample_count": 17232,
      "oos_is_win_pct": 61.8,
      "oos_out_win_pct": 66.8,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "tombstone_shooting_star_top",
      "pattern_name": "高位长上影/墓碑线见顶预警",
      "category": "top_warning",
      "sample_count": 16565,
      "oos_is_win_pct": 53.8,
      "oos_out_win_pct": 64.7,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "first_yin_rebound",
      "pattern_name": "强势首阴次日弱转强反包",
      "category": "breakout",
      "sample_count": 13189,
      "oos_is_win_pct": 43.8,
      "oos_out_win_pct": 32.1,
      "status": "RED_SUSPEND",
      "action": "样本外胜率大幅衰减(>10pp)，暂停单独采信该形态"
    },
    {
      "pattern_id": "high_vol_stagnation_top",
      "pattern_name": "高位天量滞涨见顶预警",
      "category": "top_warning",
      "sample_count": 10352,
      "oos_is_win_pct": 56.0,
      "oos_out_win_pct": 67.3,
      "status": "GREEN_HEALTHY",
      "action": "样本外稳定，可正常接入共振评分"
    },
    {
      "pattern_id": "long_flat_limit_up_probe",
      "pattern_name": "长横盘+间歇试盘涨停",
      "category": "bottom",
      "sample_count": 8825,
      "oos_is_win_pct": 40.6,
      "oos_out_win_pct": 39.2,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "chip_bottom_washout_clear",
      "pattern_name": "深跌后低位筹码出清转强",
      "category": "chip",
      "sample_count": 2910,
      "oos_is_win_pct": 41.3,
      "oos_out_win_pct": 32.8,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    },
    {
      "pattern_id": "golden_pit_rebound",
      "pattern_name": "黄金坑挖坑洗盘反包",
      "category": "bottom",
      "sample_count": 285,
      "oos_is_win_pct": 37.6,
      "oos_out_win_pct": 54.5,
      "status": "YELLOW_DECAY_WATCH",
      "action": "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
    }
  ]
}
```
