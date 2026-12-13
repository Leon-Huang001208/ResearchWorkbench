"""Exact 1:1 Python port of RWB F5 indicators (`asset-indicators.mjs` & `asset-indicator-library.mjs`).

Strictly prefix-causal (Point-in-Time): row `i` depends ONLY on rows `0..i`.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

MA_PERIODS = (5, 10, 20, 60, 120, 250)


def _finite(v: Any) -> float | None:
    if v is None:
        return None
    try:
        fv = float(v)
        return fv if math.isfinite(fv) else None
    except (TypeError, ValueError):
        return None


def _avg(vals: list[float]) -> float:
    base = vals[0]
    n = len(vals)
    return base + sum((x - base) / n for x in vals)


def _rolling(vals: list[float | None], n: int, fn=None) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    if fn is None:
        fn = _avg
    for i in range(n - 1, len(vals)):
        win = vals[i - n + 1 : i + 1]
        if all(x is not None for x in win):
            out[i] = fn(win)  # type: ignore[arg-type]
    return out


def _wilder(vals: list[float | None], n: int) -> list[float | None]:
    out: list[float | None] = []
    prev: float | None = None
    seed: list[float] = []
    for v in vals:
        if v is None:
            prev = None
            seed.clear()
            out.append(None)
            continue
        if prev is None:
            seed.append(v)
            if len(seed) < n:
                out.append(None)
                continue
            prev = _avg(seed)
        else:
            prev += (v - prev) / n
        out.append(prev)
    return out


def _parabolic_sar(
    highs: list[float],
    lows: list[float],
    step: float = 0.02,
    maximum: float = 0.2,
) -> list[float | None]:
    n = len(highs)
    out: list[float | None] = [None] * n
    if n < 2:
        return out
    up = highs[1] - highs[0]
    down = lows[0] - lows[1]
    rising = not (down > 0 and down > up)
    extreme = highs[1] if rising else lows[1]
    stop = lows[0] if rising else highs[0]
    acc = step
    for i in range(1, n):
        prev_i = 1 if i == 1 else i - 1
        ch, cl = highs[i], lows[i]
        ph, pl = highs[prev_i], lows[prev_i]
        if rising:
            if cl <= stop:
                rising = False
                stop = max(extreme, ph, ch)
                out[i] = stop
                acc = step
                extreme = cl
                stop = max(stop + acc * (extreme - stop), ph, ch)
            else:
                out[i] = stop
                if ch > extreme:
                    extreme = ch
                    acc = min(maximum, acc + step)
                stop = min(stop + acc * (extreme - stop), pl, cl)
        elif ch >= stop:
            rising = True
            stop = min(extreme, pl, cl)
            out[i] = stop
            acc = step
            extreme = ch
            stop = min(stop + acc * (extreme - stop), pl, cl)
        else:
            out[i] = stop
            if cl < extreme:
                extreme = cl
                acc = min(maximum, acc + step)
            stop = max(stop + acc * (extreme - stop), ph, ch)
    return out


def compute_f5_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all RWB F5 MA + 15 panel indicators with byte-aligned JS semantics.

    Input columns expected: open, high, low, close, volume (optional: gap).
    Returns a copy of df enriched with canonical indicator columns.
    """
    n = len(df)
    res = df.copy().reset_index(drop=True)
    if n == 0:
        return res

    opens = [_finite(x) for x in res["open"].tolist()]
    highs = [_finite(x) for x in res["high"].tolist()]
    lows = [_finite(x) for x in res["low"].tolist()]
    closes = [_finite(x) for x in res["close"].tolist()]
    vols = [_finite(x) if (_finite(x) is not None and _finite(x) >= 0) else None for x in res["volume"].tolist()] if "volume" in res.columns else [None] * n
    gaps = [bool(x) for x in res["gap"].tolist()] if "gap" in res.columns else [False] * n

    valid = [
        (opens[i] is not None and highs[i] is not None and lows[i] is not None and closes[i] is not None
         and lows[i] <= min(opens[i], closes[i]) and highs[i] >= max(opens[i], closes[i]) and lows[i] <= highs[i]
         and not gaps[i])
        for i in range(n)
    ]

    # Allocate output columns
    cols: dict[str, list[float | None]] = {
        **{f"ma{p}": [None] * n for p in MA_PERIODS},
        "panel_volume_volume": vols[:],
        "panel_volume_volShort": _rolling([None if gaps[i] else vols[i] for i in range(n)], 5),
        "panel_volume_volLong": _rolling([None if gaps[i] else vols[i] for i in range(n)], 10),
        "panel_macd_dif": [None] * n,
        "panel_macd_dea": [None] * n,
        "panel_macd_hist": [None] * n,
        "panel_kdj_k": [None] * n,
        "panel_kdj_d": [None] * n,
        "panel_kdj_j": [None] * n,
        "panel_rsi_rsi1": [None] * n,
        "panel_rsi_rsi2": [None] * n,
        "panel_rsi_rsi3": [None] * n,
        "panel_rsi_rsi": [None] * n,
        "panel_boll_middle": [None] * n,
        "panel_boll_upper": [None] * n,
        "panel_boll_lower": [None] * n,
        "panel_wr_wr1": [None] * n,
        "panel_wr_wr2": [None] * n,
        "panel_sar_sar": [None] * n,
        "panel_dmi_pdi": [None] * n,
        "panel_dmi_mdi": [None] * n,
        "panel_dmi_adx": [None] * n,
        "panel_dmi_adxr": [None] * n,
        "panel_cci_cci": [None] * n,
        "panel_bias_b1": [None] * n,
        "panel_bias_b2": [None] * n,
        "panel_bias_b3": [None] * n,
        "panel_roc_roc": [None] * n,
        "panel_roc_average": [None] * n,
        "panel_obv_obv": [None] * n,
        "panel_obv_average": [None] * n,
        "panel_vr_vr": [None] * n,
        "panel_vr_average": [None] * n,
        "panel_emv_emv": [None] * n,
        "panel_emv_average": [None] * n,
        "panel_atr_atr": [None] * n,
    }

    # Split into contiguous valid OHLC segments (identical to JS)
    segments: list[list[int]] = []
    cur: list[int] = []
    for i in range(n):
        if not valid[i]:
            if cur:
                segments.append(cur)
                cur = []
        else:
            cur.append(i)
    if cur:
        segments.append(cur)

    for seg in segments:
        m = len(seg)
        c_arr = [closes[i] for i in seg]  # type: ignore[misc]
        h_arr = [highs[i] for i in seg]   # type: ignore[misc]
        l_arr = [lows[i] for i in seg]    # type: ignore[misc]
        v_arr = [vols[i] for i in seg]

        # MAs
        for p in MA_PERIODS:
            ma_vals = _rolling(c_arr, p)
            for k_idx, orig_i in enumerate(seg):
                cols[f"ma{p}"][orig_i] = ma_vals[k_idx]

        # BOLL(20, 2) with sample sigma (ddof=1)
        mid20 = _rolling(c_arr, 20)
        sig20 = _rolling(
            c_arr,
            20,
            fn=lambda w: math.sqrt(sum((x - _avg(w)) ** 2 for x in w) / 19.0),
        )
        for k_idx, orig_i in enumerate(seg):
            m20 = mid20[k_idx]
            s20 = sig20[k_idx]
            cols["panel_boll_middle"][orig_i] = m20
            if m20 is not None and s20 is not None:
                cols["panel_boll_upper"][orig_i] = m20 + 2.0 * s20
                cols["panel_boll_lower"][orig_i] = m20 - 2.0 * s20

        # MACD(12, 26, 9)
        fast = slow = sig = None
        for k_idx, orig_i in enumerate(seg):
            cv = c_arr[k_idx]
            fast = cv if fast is None else fast + (2.0 / 13.0) * (cv - fast)
            slow = cv if slow is None else slow + (2.0 / 27.0) * (cv - slow)
            raw = fast - slow
            sig = raw if sig is None else sig + 0.2 * (raw - sig)
            if k_idx + 1 >= 26:
                cols["panel_macd_dif"][orig_i] = raw
            if k_idx + 1 >= 34:
                cols["panel_macd_dea"][orig_i] = sig
                cols["panel_macd_hist"][orig_i] = 2.0 * (raw - sig)

        # KDJ(9, 3, 3)
        kv = dv = None
        for k_idx, orig_i in enumerate(seg):
            first = max(0, k_idx - 8)
            lo = min(l_arr[first : k_idx + 1])
            hi = max(h_arr[first : k_idx + 1])
            rsv = 50.0 if hi == lo else (c_arr[k_idx] - lo) / (hi - lo) * 100.0
            kv = rsv if kv is None else kv + (rsv - kv) / 3.0
            dv = kv if dv is None else dv + (kv - dv) / 3.0
            if k_idx + 1 >= 9:
                cols["panel_kdj_k"][orig_i] = kv
                cols["panel_kdj_d"][orig_i] = dv
                cols["panel_kdj_j"][orig_i] = 3.0 * kv - 2.0 * dv

        # Changes & RSI
        changes: list[float | None] = [None] + [c_arr[i] - c_arr[i - 1] for i in range(1, m)]
        up_chg = [None if x is None else max(x, 0.0) for x in changes]
        dn_chg = [None if x is None else max(-x, 0.0) for x in changes]
        ab_chg = [None if x is None else abs(x) for x in changes]
        for key, p in (("rsi1", 6), ("rsi2", 12), ("rsi3", 24)):
            up_rma = _wilder(up_chg, p)
            ab_rma = _wilder(ab_chg, p)
            for k_idx, orig_i in enumerate(seg):
                u, a = up_rma[k_idx], ab_rma[k_idx]
                if u is not None and a is not None:
                    cols[f"panel_rsi_{key}"][orig_i] = 50.0 if a == 0 else 100.0 * u / a
        g14 = _rolling(up_chg, 14)
        l14 = _rolling(dn_chg, 14)
        for k_idx, orig_i in enumerate(seg):
            g, lo_v = g14[k_idx], l14[k_idx]
            if g is not None and lo_v is not None:
                cols["panel_rsi_rsi"][orig_i] = (
                    50.0 if (g == 0 and lo_v == 0) else (100.0 if lo_v == 0 else 100.0 - 100.0 / (1.0 + g / lo_v))
                )

        # W&R(10, 6)
        for key, p in (("wr1", 10), ("wr2", 6)):
            hi_r = _rolling(h_arr, p, fn=max)
            lo_r = _rolling(l_arr, p, fn=min)
            for k_idx, orig_i in enumerate(seg):
                hv, lv = hi_r[k_idx], lo_r[k_idx]
                if hv is not None and lv is not None and hv != lv:
                    cols[f"panel_wr_{key}"][orig_i] = 100.0 * (hv - c_arr[k_idx]) / (hv - lv)

        # SAR(0.02, 0.2)
        sar_vals = _parabolic_sar(h_arr, l_arr, 0.02, 0.2)
        for k_idx, orig_i in enumerate(seg):
            cols["panel_sar_sar"][orig_i] = sar_vals[k_idx]

        # ATR(14) & DMI(14, 6)
        tr: list[float | None] = [None] + [
            max(h_arr[i] - l_arr[i], abs(h_arr[i] - c_arr[i - 1]), abs(l_arr[i] - c_arr[i - 1]))
            for i in range(1, m)
        ]
        tr_rma = _wilder(tr, 14)
        plus_dm: list[float | None] = [None]
        minus_dm: list[float | None] = [None]
        for i in range(1, m):
            up = h_arr[i] - h_arr[i - 1]
            dn = l_arr[i - 1] - l_arr[i]
            plus_dm.append(up if (up > 0 and up > dn) else 0.0)
            minus_dm.append(dn if (dn > 0 and dn > up) else 0.0)
        plus_rma = _wilder(plus_dm, 14)
        minus_rma = _wilder(minus_dm, 14)
        pdi = [None if tr_rma[i] is None else (0.0 if tr_rma[i] == 0 else 100.0 * plus_rma[i] / tr_rma[i]) for i in range(m)]  # type: ignore[operator]
        mdi = [None if tr_rma[i] is None else (0.0 if tr_rma[i] == 0 else 100.0 * minus_rma[i] / tr_rma[i]) for i in range(m)]  # type: ignore[operator]
        dx = [None if pdi[i] is None else (0.0 if (pdi[i] + mdi[i]) == 0 else 100.0 * abs(pdi[i] - mdi[i]) / (pdi[i] + mdi[i])) for i in range(m)]  # type: ignore[operator]
        adx = _wilder(dx, 6)
        for k_idx, orig_i in enumerate(seg):
            cols["panel_atr_atr"][orig_i] = tr_rma[k_idx]
            cols["panel_dmi_pdi"][orig_i] = pdi[k_idx]
            cols["panel_dmi_mdi"][orig_i] = mdi[k_idx]
            cols["panel_dmi_adx"][orig_i] = adx[k_idx]
            if adx[k_idx] is not None and k_idx >= 6 and adx[k_idx - 6] is not None:
                cols["panel_dmi_adxr"][orig_i] = (adx[k_idx] + adx[k_idx - 6]) / 2.0  # type: ignore[operator]

        # CCI(14)
        typical = [(h_arr[i] + l_arr[i] + c_arr[i]) / 3.0 for i in range(m)]
        cci_vals = _rolling(
            typical,
            14,
            fn=lambda w: 0.0 if (dev := _avg([abs(x - _avg(w)) for x in w])) == 0 else (w[-1] - _avg(w)) / (0.015 * dev),
        )
        for k_idx, orig_i in enumerate(seg):
            cols["panel_cci_cci"][orig_i] = cci_vals[k_idx]

        # BIAS(6, 12, 24)
        for key, p in (("b1", 6), ("b2", 12), ("b3", 24)):
            means = _rolling(c_arr, p)
            for k_idx, orig_i in enumerate(seg):
                mv = means[k_idx]
                if mv is not None and mv != 0:
                    cols[f"panel_bias_{key}"][orig_i] = 100.0 * (c_arr[k_idx] - mv) / mv

        # ROC(12, 6)
        roc_vals: list[float | None] = [
            None if (i < 12 or c_arr[i - 12] == 0) else 100.0 * (c_arr[i] / c_arr[i - 12] - 1.0)
            for i in range(m)
        ]
        roc_avg = _rolling(roc_vals, 6)
        for k_idx, orig_i in enumerate(seg):
            cols["panel_roc_roc"][orig_i] = roc_vals[k_idx]
            cols["panel_roc_average"][orig_i] = roc_avg[k_idx]

        # OBV(30)
        obv_cur: float | None = None
        obv_vals: list[float | None] = []
        for i in range(m):
            vv = v_arr[i]
            if vv is None or vv < 0:
                obv_cur = None
                obv_vals.append(None)
                continue
            if obv_cur is None:
                obv_cur = vv
            elif changes[i] is not None and changes[i] > 0:
                obv_cur += vv
            elif changes[i] is not None and changes[i] < 0:
                obv_cur -= vv
            obv_vals.append(obv_cur)
        obv_avg = _rolling(obv_vals, 30)
        for k_idx, orig_i in enumerate(seg):
            cols["panel_obv_obv"][orig_i] = obv_vals[k_idx]
            cols["panel_obv_average"][orig_i] = obv_avg[k_idx]

        # VR(26, 6)
        up_v = [None if (changes[i] is None or v_arr[i] is None) else (v_arr[i] if changes[i] > 0 else (v_arr[i] / 2.0 if changes[i] == 0 else 0.0)) for i in range(m)]
        dn_v = [None if (changes[i] is None or v_arr[i] is None) else (v_arr[i] if changes[i] < 0 else (v_arr[i] / 2.0 if changes[i] == 0 else 0.0)) for i in range(m)]
        ups = _rolling(up_v, 26, fn=sum)
        dns = _rolling(dn_v, 26, fn=sum)
        vr_vals = [None if (ups[i] is None or dns[i] is None or dns[i] == 0) else 100.0 * ups[i] / dns[i] for i in range(m)]  # type: ignore[operator]
        vr_avg = _rolling(vr_vals, 6)
        for k_idx, orig_i in enumerate(seg):
            cols["panel_vr_vr"][orig_i] = vr_vals[k_idx]
            cols["panel_vr_average"][orig_i] = vr_avg[k_idx]

        # EMV(14, 9)
        raw_emv: list[float | None] = [None] + [
            None if (v_arr[i] is None or v_arr[i] <= 0) else (((h_arr[i] + l_arr[i] - h_arr[i - 1] - l_arr[i - 1]) / 2.0) * (h_arr[i] - l_arr[i]) / (v_arr[i] / 1e8))
            for i in range(1, m)
        ]
        emv_vals = _rolling(raw_emv, 14)
        emv_avg = _rolling(emv_vals, 9)
        for k_idx, orig_i in enumerate(seg):
            cols["panel_emv_emv"][orig_i] = emv_vals[k_idx]
            cols["panel_emv_average"][orig_i] = emv_avg[k_idx]

    for k, v in cols.items():
        res[k] = np.array([np.nan if x is None else x for x in v], dtype=np.float64)
    return res
