# 卖出/止损规则与三档风险偏好 PIT 实证摘要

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
  "exit_rules": {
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
  }
}
```
