# 黄金与有色金属周期实证 Skill（实际利率、央行购金与铜金周期） 实证领先滞后账本

```json
[
  {
    "cycle_name": "黄金贵金属周期",
    "futures_symbol": "AU0.FUT",
    "leader_stock": "600547.SH",
    "sw1_index": "801050.SI",
    "months_overlap": 225,
    "span": "2008-04..2026-12",
    "corr_by_stock_lead_months": {
      "-3": 0.001,
      "-2": 0.199,
      "-1": 0.421,
      "0": 0.645,
      "1": 0.432,
      "2": 0.219,
      "3": -0.01,
      "4": 0.073,
      "5": 0.115,
      "6": 0.144
    },
    "best_stock_lead_months": 0,
    "best_corr": 0.645
  },
  {
    "cycle_name": "有色铜矿周期",
    "futures_symbol": "CU0.FUT",
    "leader_stock": "601899.SH",
    "sw1_index": "801050.SI",
    "months_overlap": 222,
    "span": "2008-07..2026-12",
    "corr_by_stock_lead_months": {
      "-3": -0.3,
      "-2": -0.05,
      "-1": 0.234,
      "0": 0.473,
      "1": 0.454,
      "2": 0.369,
      "3": 0.277,
      "4": 0.274,
      "5": 0.214,
      "6": 0.086
    },
    "best_stock_lead_months": 0,
    "best_corr": 0.473
  }
]
```
