# 猪周期与农业周期实证 Skill（产能去化、股价领先现货与标的选择） 实证领先滞后账本

```json
[
  {
    "cycle_name": "生猪周期(猪周期)",
    "futures_symbol": "LH0.FUT",
    "leader_stock": "002714.SZ",
    "sw1_index": "801010.SI",
    "months_overlap": 69,
    "span": "2021-04..2026-12",
    "corr_by_stock_lead_months": {
      "-3": 0.063,
      "-2": 0.162,
      "-1": 0.13,
      "0": 0.242,
      "1": 0.175,
      "2": 0.15,
      "3": -0.054,
      "4": -0.032,
      "5": -0.046,
      "6": 0.154
    },
    "best_stock_lead_months": 0,
    "best_corr": 0.242
  },
  {
    "cycle_name": "鸡蛋与农牧周期",
    "futures_symbol": "JD0.FUT",
    "leader_stock": "002714.SZ",
    "sw1_index": "801010.SI",
    "months_overlap": 153,
    "span": "2014-04..2026-12",
    "corr_by_stock_lead_months": {
      "-3": -0.066,
      "-2": -0.024,
      "-1": -0.015,
      "0": 0.085,
      "1": 0.138,
      "2": 0.153,
      "3": 0.087,
      "4": -0.009,
      "5": -0.102,
      "6": -0.101
    },
    "best_stock_lead_months": 2,
    "best_corr": 0.153
  }
]
```
