# 手册 03：A 股核心博弈、游资与玄学乱炒、同赛道大跌三分法及宏观泡沫危机专题集

> **生成时间**：2026-12-13T02:28:15+00:00

## 一、全市场龙虎榜游资画像 vs 机构席位画像（2015–2026 实测）
```json
{
  "count": 40914,
  "median_float_mktcap_yi": 29.28,
  "median_turnover_pct": 24.58,
  "median_net_buy_wan": 1444.8,
  "regime_dist": {
    "range": 39.3,
    "bull": 32.3,
    "bear": 28.4
  }
}
```
机构席位对照：
```json
{
  "count": 56941,
  "median_float_mktcap_yi": 49.0,
  "median_turnover_pct": 13.72
}
```

## 二、玄学/字辈（“阳”“龙”“马”“华”等）无主线聚集实测
```json
[
  {
    "char": "华",
    "spike_days_ge3_stocks": 574,
    "max_same_day_stocks": 11,
    "avg_fan_speed_on_spike": 77.7,
    "sample_dates": [
      "2015-07-14",
      "2020-02-03",
      "2024-11-06"
    ]
  },
  {
    "char": "天",
    "spike_days_ge3_stocks": 307,
    "max_same_day_stocks": 11,
    "avg_fan_speed_on_spike": 77.8,
    "sample_dates": [
      "2015-07-21",
      "2015-07-14",
      "2026-01-12"
    ]
  },
  {
    "char": "海",
    "spike_days_ge3_stocks": 236,
    "max_same_day_stocks": 9,
    "avg_fan_speed_on_spike": 77.7,
    "sample_dates": [
      "2015-07-14",
      "2015-06-15",
      "2026-03-03"
    ]
  },
  {
    "char": "金",
    "spike_days_ge3_stocks": 217,
    "max_same_day_stocks": 8,
    "avg_fan_speed_on_spike": 77.3,
    "sample_dates": [
      "2026-01-28",
      "2020-03-24",
      "2015-05-28"
    ]
  },
  {
    "char": "龙",
    "spike_days_ge3_stocks": 71,
    "max_same_day_stocks": 9,
    "avg_fan_speed_on_spike": 79.3,
    "sample_dates": [
      "2023-11-07",
      "2023-11-06",
      "2023-11-08"
    ]
  },
  {
    "char": "阳",
    "spike_days_ge3_stocks": 10,
    "max_same_day_stocks": 6,
    "avg_fan_speed_on_spike": 81.6,
    "sample_dates": [
      "2026-11-03",
      "2026-11-02",
      "2015-07-14"
    ]
  },
  {
    "char": "福",
    "spike_days_ge3_stocks": 10,
    "max_same_day_stocks": 4,
    "avg_fan_speed_on_spike": 82.0,
    "sample_dates": [
      "2025-10-30",
      "2025-10-31",
      "2015-05-25"
    ]
  },
  {
    "char": "马",
    "spike_days_ge3_stocks": 3,
    "max_same_day_stocks": 3,
    "avg_fan_speed_on_spike": 74.7,
    "sample_dates": [
      "2017-09-05",
      "2025-06-27",
      "2025-11-04"
    ]
  },
  {
    "char": "凤",
    "spike_days_ge3_stocks": 1,
    "max_same_day_stocks": 4,
    "avg_fan_speed_on_spike": 76.0,
    "sample_dates": [
      "2023-11-08"
    ]
  }
]
```

## 三、同赛道大幅回撤（>=30%）后走势三分法实测（强反新高 vs 死猫跳 vs 持续阴跌）
```json
{
  "total_drawdown_events": 101211,
  "overall_trifurcation_pct": {
    "persistent_decline": 30.87,
    "strong_new_high": 25.73,
    "sideways_repair": 23.36,
    "weak_dead_cat": 20.04
  },
  "pit_discriminator_matrix": {
    "业绩高增(YOY>=20%)": {
      "n": 292,
      "strong_new_high_pct": 27.4,
      "weak_dead_cat_pct": 19.86,
      "persistent_decline_pct": 29.11
    },
    "业绩负增(YOY<0%)": {
      "n": 172,
      "strong_new_high_pct": 27.91,
      "weak_dead_cat_pct": 16.28,
      "persistent_decline_pct": 27.91
    },
    "估值有锚(0<PE<=35)": {
      "n": 34419,
      "strong_new_high_pct": 24.77,
      "weak_dead_cat_pct": 19.21,
      "persistent_decline_pct": 29.66
    },
    "无估值锚(PE>35或亏损)": {
      "n": 66792,
      "strong_new_high_pct": 26.23,
      "weak_dead_cat_pct": 20.47,
      "persistent_decline_pct": 31.49
    },
    "低套牢压制(<=30%)": {
      "n": 21712,
      "strong_new_high_pct": 29.65,
      "weak_dead_cat_pct": 19.92,
      "persistent_decline_pct": 26.22
    },
    "高套牢压制(>=45%)": {
      "n": 60024,
      "strong_new_high_pct": 24.11,
      "weak_dead_cat_pct": 20.13,
      "persistent_decline_pct": 33.08
    },
    "非熊市+业绩正增+估值有锚": {
      "n": 64,
      "strong_new_high_pct": 15.62,
      "weak_dead_cat_pct": 23.44,
      "persistent_decline_pct": 32.81
    }
  }
}
```

## 四、中/美/港三地制度结构差异、流动性枯竭与“这次不一样”辨伪清单
1. **美股长牛 vs A 股强牛熊转换**：A 股在牛市存在高频 IPO/再融资/减持抽血与 T+1 踩踏放大，必须结合 L1 周频股债金择时与泡沫温度计控制总仓位；
2. **筹码踩踏死亡循环**：当板块高位成交拥挤 + 上方 3%–30% 套牢峰占比 ≥ 40% 时，即便分析师盈利预期仍在小幅上修，资金亦不愿替套牢盘抬轿，必须等到缩量换手出清与套牢压力降至 25% 以下再右侧介入；
3. **“这次不一样”辨伪铁律**：估值进入历史 85%+ 极值分位且市场宽度/杠杆见顶时，历史大概率是泡沫见顶话术而非永动新范式。
