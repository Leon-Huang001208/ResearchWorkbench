# 大跌后三分法实证账本

```json
{
  "total_drawdown_events": 4237,
  "overall_trifurcation_pct": {
    "persistent_decline": 30.52,
    "strong_new_high": 26.43,
    "sideways_repair": 23.44,
    "weak_dead_cat": 19.61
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
      "n": 1515,
      "strong_new_high_pct": 25.41,
      "weak_dead_cat_pct": 18.48,
      "persistent_decline_pct": 31.82
    },
    "无估值锚(PE>35或亏损)": {
      "n": 2722,
      "strong_new_high_pct": 27.0,
      "weak_dead_cat_pct": 20.24,
      "persistent_decline_pct": 29.79
    },
    "低套牢压制(<=30%)": {
      "n": 1055,
      "strong_new_high_pct": 31.94,
      "weak_dead_cat_pct": 17.25,
      "persistent_decline_pct": 25.31
    },
    "高套牢压制(>=45%)": {
      "n": 2261,
      "strong_new_high_pct": 23.71,
      "weak_dead_cat_pct": 20.83,
      "persistent_decline_pct": 32.6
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
