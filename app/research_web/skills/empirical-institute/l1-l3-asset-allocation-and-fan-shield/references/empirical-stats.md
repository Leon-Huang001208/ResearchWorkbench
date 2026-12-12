# L1–L3 与三档风险偏好全历史 PIT 回测成绩单

```json
{
  "tiers": {
    "conservative_low_vol": {
      "span": "2014-01-02..2026-12-11",
      "trading_days": 3146,
      "total_ret_pct": 83.92,
      "cagr_pct": 4.8,
      "ann_vol_pct": 4.86,
      "max_dd_pct": -7.33,
      "calmar": 0.65,
      "sharpe": 0.58,
      "longest_underwater_days": 654,
      "worst_month_pct": -3.04,
      "positive_year_ratio_pct": 92.3,
      "annual_turnover": 2.28,
      "yearly_returns_pct": {
        "2014": 19.24,
        "2015": 4.37,
        "2016": 4.21,
        "2017": 2.51,
        "2018": 0.81,
        "2019": 8.39,
        "2020": 3.74,
        "2021": 0.14,
        "2022": 0.38,
        "2023": 3.86,
        "2024": 9.03,
        "2025": 9.77,
        "2026": -2.34
      }
    },
    "balanced_trend": {
      "span": "2014-01-02..2026-12-11",
      "trading_days": 3146,
      "total_ret_pct": 156.66,
      "cagr_pct": 7.52,
      "ann_vol_pct": 10.33,
      "max_dd_pct": -12.42,
      "calmar": 0.61,
      "sharpe": 0.53,
      "longest_underwater_days": 879,
      "worst_month_pct": -5.46,
      "positive_year_ratio_pct": 69.2,
      "annual_turnover": 5.53,
      "yearly_returns_pct": {
        "2014": 26.41,
        "2015": 27.48,
        "2016": 2.81,
        "2017": 2.23,
        "2018": -5.08,
        "2019": 14.61,
        "2020": 12.81,
        "2021": -1.73,
        "2022": -2.27,
        "2023": 1.47,
        "2024": 14.29,
        "2025": 17.62,
        "2026": -5.74
      }
    },
    "aggressive_alpha": {
      "span": "2014-01-02..2026-12-11",
      "trading_days": 3146,
      "total_ret_pct": 177.33,
      "cagr_pct": 8.16,
      "ann_vol_pct": 15.45,
      "max_dd_pct": -38.9,
      "calmar": 0.21,
      "sharpe": 0.4,
      "longest_underwater_days": 1374,
      "worst_month_pct": -12.24,
      "positive_year_ratio_pct": 53.8,
      "annual_turnover": 5.91,
      "yearly_returns_pct": {
        "2014": 15.58,
        "2015": 40.13,
        "2016": -6.2,
        "2017": -2.34,
        "2018": -9.73,
        "2019": 20.0,
        "2020": 25.58,
        "2021": -3.5,
        "2022": -5.45,
        "2023": 0.52,
        "2024": 16.78,
        "2025": 34.25,
        "2026": -4.44
      }
    },
    "custom_blend_50_35_15": {
      "span": "2014-01-02..2026-12-11",
      "trading_days": 3146,
      "total_ret_pct": 124.96,
      "cagr_pct": 6.44,
      "ann_vol_pct": 7.77,
      "max_dd_pct": -10.21,
      "calmar": 0.63,
      "sharpe": 0.57,
      "longest_underwater_days": 905,
      "worst_month_pct": -4.11,
      "positive_year_ratio_pct": 69.2,
      "annual_turnover": 3.72,
      "yearly_returns_pct": {
        "2014": 21.14,
        "2015": 17.39,
        "2016": 2.22,
        "2017": 1.69,
        "2018": -2.73,
        "2019": 12.09,
        "2020": 9.79,
        "2021": -0.98,
        "2022": -1.29,
        "2023": 2.77,
        "2024": 12.88,
        "2025": 16.27,
        "2026": -3.58
      }
    },
    "benchmark_hs300_buy_hold": {
      "span": "2014-01-02..2026-12-11",
      "trading_days": 3146,
      "total_ret_pct": 71.68,
      "cagr_pct": 4.24,
      "ann_vol_pct": 21.87,
      "max_dd_pct": -46.31,
      "calmar": 0.09,
      "sharpe": 0.1,
      "longest_underwater_days": 1412,
      "worst_month_pct": -22.45,
      "positive_year_ratio_pct": 53.8,
      "annual_turnover": 0.04,
      "yearly_returns_pct": {
        "2014": 50.87,
        "2015": 5.71,
        "2016": -11.12,
        "2017": 21.38,
        "2018": -24.95,
        "2019": 33.9,
        "2020": 29.08,
        "2021": -5.28,
        "2022": -21.37,
        "2023": -11.15,
        "2024": 14.95,
        "2025": 18.18,
        "2026": -14.43
      }
    }
  },
  "l3_rebalance_frequency_experiment": {
    "1d_daily_chase": {
      "full_2015_2026": {
        "span": "2015-01-05..2026-12-11",
        "trading_days": 2887,
        "total_ret_pct": -7.67,
        "cagr_pct": -0.67,
        "ann_vol_pct": 25.39,
        "max_dd_pct": -67.47,
        "calmar": -0.01,
        "sharpe": -0.11,
        "longest_underwater_days": 2779,
        "worst_month_pct": -25.24,
        "positive_year_ratio_pct": 50.0,
        "annual_turnover": 43.76,
        "yearly_returns_pct": {
          "2015": 33.39,
          "2016": -27.79,
          "2017": 0.37,
          "2018": -27.66,
          "2019": 22.65,
          "2020": 46.75,
          "2021": 22.33,
          "2022": -23.86,
          "2023": -16.98,
          "2024": -8.34,
          "2025": 18.34,
          "2026": -12.55
        }
      },
      "fan_era_2023_2026": {
        "span": "2023-01-03..2026-12-11",
        "trading_days": 948,
        "total_ret_pct": -20.8,
        "cagr_pct": -5.78,
        "ann_vol_pct": 22.91,
        "max_dd_pct": -43.79,
        "calmar": -0.13,
        "sharpe": -0.34,
        "longest_underwater_days": 882,
        "worst_month_pct": -11.08,
        "positive_year_ratio_pct": 25.0,
        "annual_turnover": 43.76,
        "yearly_returns_pct": {
          "2023": -16.51,
          "2024": -8.34,
          "2025": 18.34,
          "2026": -12.55
        }
      }
    },
    "3d_fast_rot": {
      "full_2015_2026": {
        "span": "2015-01-05..2026-12-11",
        "trading_days": 2887,
        "total_ret_pct": -0.78,
        "cagr_pct": -0.07,
        "ann_vol_pct": 25.59,
        "max_dd_pct": -63.77,
        "calmar": -0.0,
        "sharpe": -0.08,
        "longest_underwater_days": 2779,
        "worst_month_pct": -25.84,
        "positive_year_ratio_pct": 50.0,
        "annual_turnover": 25.05,
        "yearly_returns_pct": {
          "2015": 24.28,
          "2016": -26.76,
          "2017": 5.0,
          "2018": -23.58,
          "2019": 24.08,
          "2020": 43.59,
          "2021": 30.74,
          "2022": -21.14,
          "2023": -16.1,
          "2024": -10.23,
          "2025": 19.81,
          "2026": -18.05
        }
      },
      "fan_era_2023_2026": {
        "span": "2023-01-03..2026-12-11",
        "trading_days": 948,
        "total_ret_pct": -25.64,
        "cagr_pct": -7.28,
        "ann_vol_pct": 23.29,
        "max_dd_pct": -45.16,
        "calmar": -0.16,
        "sharpe": -0.4,
        "longest_underwater_days": 882,
        "worst_month_pct": -11.38,
        "positive_year_ratio_pct": 25.0,
        "annual_turnover": 25.05,
        "yearly_returns_pct": {
          "2023": -15.63,
          "2024": -10.23,
          "2025": 19.81,
          "2026": -18.05
        }
      }
    },
    "5d_weekly": {
      "full_2015_2026": {
        "span": "2015-01-05..2026-12-11",
        "trading_days": 2887,
        "total_ret_pct": -0.86,
        "cagr_pct": -0.07,
        "ann_vol_pct": 25.65,
        "max_dd_pct": -68.79,
        "calmar": -0.0,
        "sharpe": -0.08,
        "longest_underwater_days": 2779,
        "worst_month_pct": -26.36,
        "positive_year_ratio_pct": 41.7,
        "annual_turnover": 19.73,
        "yearly_returns_pct": {
          "2015": 41.06,
          "2016": -25.37,
          "2017": -6.93,
          "2018": -24.99,
          "2019": 22.89,
          "2020": 36.9,
          "2021": 15.69,
          "2022": -22.24,
          "2023": -13.25,
          "2024": -5.44,
          "2025": 31.33,
          "2026": -17.27
        }
      },
      "fan_era_2023_2026": {
        "span": "2023-01-03..2026-12-11",
        "trading_days": 948,
        "total_ret_pct": -10.38,
        "cagr_pct": -2.76,
        "ann_vol_pct": 23.19,
        "max_dd_pct": -41.62,
        "calmar": -0.07,
        "sharpe": -0.21,
        "longest_underwater_days": 595,
        "worst_month_pct": -13.91,
        "positive_year_ratio_pct": 25.0,
        "annual_turnover": 19.73,
        "yearly_returns_pct": {
          "2023": -12.77,
          "2024": -5.44,
          "2025": 31.33,
          "2026": -17.27
        }
      }
    },
    "10d_biweekly": {
      "full_2015_2026": {
        "span": "2015-01-05..2026-12-11",
        "trading_days": 2887,
        "total_ret_pct": -10.42,
        "cagr_pct": -0.92,
        "ann_vol_pct": 26.03,
        "max_dd_pct": -70.02,
        "calmar": -0.01,
        "sharpe": -0.11,
        "longest_underwater_days": 2779,
        "worst_month_pct": -28.03,
        "positive_year_ratio_pct": 50.0,
        "annual_turnover": 14.3,
        "yearly_returns_pct": {
          "2015": 38.17,
          "2016": -24.55,
          "2017": 5.04,
          "2018": -26.65,
          "2019": 20.1,
          "2020": 51.75,
          "2021": 9.22,
          "2022": -25.62,
          "2023": -17.67,
          "2024": -14.77,
          "2025": 35.14,
          "2026": -20.55
        }
      },
      "fan_era_2023_2026": {
        "span": "2023-01-03..2026-12-11",
        "trading_days": 948,
        "total_ret_pct": -24.54,
        "cagr_pct": -6.93,
        "ann_vol_pct": 23.7,
        "max_dd_pct": -52.26,
        "calmar": -0.13,
        "sharpe": -0.38,
        "longest_underwater_days": 738,
        "worst_month_pct": -17.25,
        "positive_year_ratio_pct": 25.0,
        "annual_turnover": 14.3,
        "yearly_returns_pct": {
          "2023": -17.53,
          "2024": -14.77,
          "2025": 35.14,
          "2026": -20.55
        }
      }
    },
    "20d_monthly": {
      "full_2015_2026": {
        "span": "2015-01-05..2026-12-11",
        "trading_days": 2887,
        "total_ret_pct": -49.15,
        "cagr_pct": -5.51,
        "ann_vol_pct": 25.84,
        "max_dd_pct": -77.53,
        "calmar": -0.07,
        "sharpe": -0.29,
        "longest_underwater_days": 2779,
        "worst_month_pct": -28.93,
        "positive_year_ratio_pct": 50.0,
        "annual_turnover": 10.28,
        "yearly_returns_pct": {
          "2015": 14.48,
          "2016": -21.14,
          "2017": 8.91,
          "2018": -36.81,
          "2019": 19.64,
          "2020": 46.94,
          "2021": 3.03,
          "2022": -35.61,
          "2023": -21.99,
          "2024": -1.81,
          "2025": 27.32,
          "2026": -28.03
        }
      },
      "fan_era_2023_2026": {
        "span": "2023-01-03..2026-12-11",
        "trading_days": 948,
        "total_ret_pct": -29.95,
        "cagr_pct": -8.69,
        "ann_vol_pct": 23.45,
        "max_dd_pct": -43.61,
        "calmar": -0.2,
        "sharpe": -0.46,
        "longest_underwater_days": 716,
        "worst_month_pct": -23.86,
        "positive_year_ratio_pct": 25.0,
        "annual_turnover": 10.28,
        "yearly_returns_pct": {
          "2023": -22.14,
          "2024": -1.81,
          "2025": 27.32,
          "2026": -28.03
        }
      }
    },
    "weekly_fan_adaptive_shield": {
      "full_2015_2026": {
        "span": "2015-01-05..2026-12-11",
        "trading_days": 2887,
        "total_ret_pct": -30.97,
        "cagr_pct": -3.06,
        "ann_vol_pct": 18.37,
        "max_dd_pct": -65.72,
        "calmar": -0.05,
        "sharpe": -0.28,
        "longest_underwater_days": 2779,
        "worst_month_pct": -18.93,
        "positive_year_ratio_pct": 33.3,
        "annual_turnover": 16.32,
        "yearly_returns_pct": {
          "2015": 27.2,
          "2016": -22.14,
          "2017": -15.07,
          "2018": -15.86,
          "2019": 23.72,
          "2020": 14.17,
          "2021": -2.96,
          "2022": -6.36,
          "2023": -4.44,
          "2024": -14.64,
          "2025": 15.47,
          "2026": -19.32
        }
      },
      "fan_era_2023_2026": {
        "span": "2023-01-03..2026-12-11",
        "trading_days": 948,
        "total_ret_pct": -24.38,
        "cagr_pct": -6.89,
        "ann_vol_pct": 17.38,
        "max_dd_pct": -29.78,
        "calmar": -0.23,
        "sharpe": -0.51,
        "longest_underwater_days": 882,
        "worst_month_pct": -10.19,
        "positive_year_ratio_pct": 25.0,
        "annual_turnover": 16.32,
        "yearly_returns_pct": {
          "2023": -4.91,
          "2024": -14.64,
          "2025": 15.47,
          "2026": -19.32
        }
      }
    }
  },
  "decay_monitor": {
    "conservative_low_vol": {
      "recent_120d_ret_pct": -1.37,
      "recent_120d_max_dd_pct": -3.11,
      "full_max_dd_pct": -7.33,
      "status": "GREEN_HEALTHY"
    },
    "balanced_trend": {
      "recent_120d_ret_pct": -5.24,
      "recent_120d_max_dd_pct": -7.26,
      "full_max_dd_pct": -12.42,
      "status": "GREEN_HEALTHY"
    },
    "aggressive_alpha": {
      "recent_120d_ret_pct": -7.87,
      "recent_120d_max_dd_pct": -10.19,
      "full_max_dd_pct": -38.9,
      "status": "GREEN_HEALTHY"
    }
  },
  "exit_rule_comparison": {
    "stocks_tested": 45,
    "blocked_trades_realistic": {
      "limit_up_buys": 11,
      "limit_down_sells": 9
    },
    "rules_comparison": {
      "fixed_tp20_sl10": {
        "trade_count": 1896,
        "win_rate_pct": 43.1,
        "avg_trade_ret_pct": 3.56,
        "median_trade_ret_pct": -8.65,
        "payoff_ratio": 2.05,
        "avg_hold_days": 43.8,
        "profit_factor": 1.55
      },
      "trailing_stop_10pct": {
        "trade_count": 1997,
        "win_rate_pct": 41.8,
        "avg_trade_ret_pct": 4.84,
        "median_trade_ret_pct": -3.37,
        "payoff_ratio": 2.77,
        "avg_hold_days": 37.9,
        "profit_factor": 1.99
      },
      "trend_exit_close_below_ma20": {
        "trade_count": 3428,
        "win_rate_pct": 41.5,
        "avg_trade_ret_pct": 0.34,
        "median_trade_ret_pct": -0.39,
        "payoff_ratio": 1.74,
        "avg_hold_days": 3.3,
        "profit_factor": 1.23
      },
      "chip_profit90_high_vol_or_ma20": {
        "trade_count": 3431,
        "win_rate_pct": 41.5,
        "avg_trade_ret_pct": 0.36,
        "median_trade_ret_pct": -0.39,
        "payoff_ratio": 1.76,
        "avg_hold_days": 3.2,
        "profit_factor": 1.25
      }
    }
  }
}
```
