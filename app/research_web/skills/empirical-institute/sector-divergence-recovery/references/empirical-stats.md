# 大跌后三分法实证账本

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
