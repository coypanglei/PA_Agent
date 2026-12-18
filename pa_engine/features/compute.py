"""All program features as aligned numpy arrays.

Causality contract: every array value at index i depends only on bars[0..i].
Swing pivots are therefore reported at their *confirmation* bar (pivot + swing_n),
never at the pivot bar itself. tests/engine/test_features.py enforces this by
comparing features computed on prefixes with features computed on the full frame.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from pa_engine.config import FeatureParams, RegimeParams
from pa_engine.core.types import BarFrame

REGIMES = ("transition", "trend_up", "trend_down", "range", "spike_up", "spike_down")
R_TRANSITION, R_TREND_UP, R_TREND_DOWN, R_RANGE, R_SPIKE_UP, R_SPIKE_DOWN = range(6)


@dataclass
class Pivots:
    """Confirmed swing pivots, sorted by confirmation index."""

    idx: np.ndarray  # pivot bar index
    conf: np.ndarray  # confirmation bar index (= idx + swing_n)
    price: np.ndarray
    is_high: np.ndarray  # bool


@dataclass
class Features:
    n: int
    atr: np.ndarray
    ema: np.ndarray
    med_range: np.ndarray
    rng: np.ndarray
    body_ratio: np.ndarray
    close_pos: np.ndarray
    bull_signal: np.ndarray
    bear_signal: np.ndarray
    bull_trend_bar: np.ndarray
    bear_trend_bar: np.ndarray
    ema_slope_atr: np.ndarray
    above_ema_frac: np.ndarray
    range_height_atr: np.ndarray
    ema_crosses: np.ndarray
    overlap: np.ndarray
    last_sh: np.ndarray
    prev_sh: np.ndarray
    last_sl: np.ndarray
    prev_sl: np.ndarray
    struct_up: np.ndarray
    struct_down: np.ndarray
    spike_up: np.ndarray
    spike_down: np.ndarray
    always_in: np.ndarray  # +1 / -1 / 0
    h_count: np.ndarray
    h_in_pullback: np.ndarray
    h_pullback_low: np.ndarray
    l_count: np.ndarray
    l_in_pullback: np.ndarray
    l_pullback_high: np.ndarray
    prev_day_high: np.ndarray
    prev_day_low: np.ndarray
    day_start: np.ndarray  # index of the first bar of the current broker day
    regime: np.ndarray  # int codes into REGIMES
    vol_rank: np.ndarray  # ATR/close percentile vs trailing window (0..1)
    pivots: Pivots

    def regime_name(self, i: int) -> str:
        return REGIMES[int(self.regime[i])]


def _wilder_atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int) -> np.ndarray:
    prev_c = np.concatenate(([c[0]], c[:-1]))
    tr = np.maximum.reduce([h - l, np.abs(h - prev_c), np.abs(l - prev_c)])
    return pd.Series(tr).ewm(alpha=1.0 / n, adjust=False).mean().to_numpy()


def _ema(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def _roll(x: np.ndarray, n: int, fn: str) -> np.ndarray:
    return getattr(pd.Series(x).rolling(n, min_periods=1), fn)().to_numpy()


def _pivots(h: np.ndarray, l: np.ndarray, n: int) -> Pivots:
    size = len(h)
    if size < 2 * n + 1:
        e = np.array([], dtype=np.int64)
        return Pivots(e, e, np.array([], float), np.array([], bool))
    wh = sliding_window_view(h, 2 * n + 1)
    wl = sliding_window_view(l, 2 * n + 1)
    centre_h = h[n : size - n]
    centre_l = l[n : size - n]
    # Strictly higher than the left side, >= the right side: one pivot per plateau.
    is_ph = (centre_h > wh[:, :n].max(axis=1)) & (centre_h >= wh[:, n + 1 :].max(axis=1))
    is_pl = (centre_l < wl[:, :n].min(axis=1)) & (centre_l <= wl[:, n + 1 :].min(axis=1))
    ph = np.nonzero(is_ph)[0] + n
    pl = np.nonzero(is_pl)[0] + n
    idx = np.concatenate([ph, pl])
    is_high = np.concatenate([np.ones(len(ph), bool), np.zeros(len(pl), bool)])
    price = np.concatenate([h[ph], l[pl]])
    order = np.lexsort((~is_high, idx))
    idx, is_high, price = idx[order], is_high[order], price[order]
    return Pivots(idx=idx.astype(np.int64), conf=(idx + n).astype(np.int64), price=price, is_high=is_high)


def _swing_levels(size: int, piv: Pivots) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    # Forward-fill event indices, not prices: a NaN pivot is still an update.
    # Pivots are confirmation-sorted. Filtering each side keeps its input order,
    # including multiple pivots confirmed on the same bar and their prev values.
    def side_levels(is_high: bool) -> tuple[np.ndarray, np.ndarray]:
        mask = (piv.is_high == is_high) & (piv.conf < size)
        price = piv.price[mask].astype(float, copy=False)
        event = np.zeros(size, dtype=np.intp)
        if size and price.size:
            conf = np.maximum(piv.conf[mask], 0)
            # maximum.at also retains the final event when confirmations repeat.
            np.maximum.at(event, conf, np.arange(1, price.size + 1))
            np.maximum.accumulate(event, out=event)
        last = np.concatenate(([np.nan], price))
        prev = np.concatenate(([np.nan, np.nan], price[:-1]))
        return last[event], prev[event]

    last_sh, prev_sh = side_levels(True)
    last_sl, prev_sl = side_levels(False)
    return last_sh, prev_sh, last_sl, prev_sl


def _hl_count(h: np.ndarray, l: np.ndarray, reset_bars: int):
    """Brooks-style High/Low count of pullback legs since the last trend extreme."""
    size = len(h)
    hc = np.zeros(size, np.int32)
    h_pb = np.zeros(size, bool)
    h_low = np.full(size, np.nan)
    lc = np.zeros(size, np.int32)
    l_pb = np.zeros(size, bool)
    l_high = np.full(size, np.nan)
    leg_hi, cnt_h, in_h, low_since, since_h = h[0], 0, False, np.inf, 0
    leg_lo, cnt_l, in_l, high_since, since_l = l[0], 0, False, -np.inf, 0
    for i in range(1, size):
        if h[i] > leg_hi:
            leg_hi, cnt_h, in_h, low_since, since_h = h[i], 0, False, np.inf, 0
        else:
            since_h += 1
            low_since = min(low_since, l[i])
            if h[i] < h[i - 1]:
                in_h = True
            elif h[i] > h[i - 1] and in_h:
                cnt_h += 1
                in_h = False
            if since_h > reset_bars:
                leg_hi, cnt_h, in_h, low_since, since_h = h[i], 0, False, np.inf, 0
        hc[i], h_pb[i] = cnt_h, in_h
        h_low[i] = low_since if np.isfinite(low_since) else np.nan

        if l[i] < leg_lo:
            leg_lo, cnt_l, in_l, high_since, since_l = l[i], 0, False, -np.inf, 0
        else:
            since_l += 1
            high_since = max(high_since, h[i])
            if l[i] > l[i - 1]:
                in_l = True
            elif l[i] < l[i - 1] and in_l:
                cnt_l += 1
                in_l = False
            if since_l > reset_bars:
                leg_lo, cnt_l, in_l, high_since, since_l = l[i], 0, False, -np.inf, 0
        lc[i], l_pb[i] = cnt_l, in_l
        l_high[i] = high_since if np.isfinite(high_since) else np.nan
    return hc, h_pb, h_low, lc, l_pb, l_high


def _prev_day_levels(ts_server: np.ndarray, h: np.ndarray, l: np.ndarray):
    day = ts_server // 86_400_000
    df = pd.DataFrame({"day": day, "h": h, "l": l})
    daily = df.groupby("day").agg(h=("h", "max"), l=("l", "min"))
    prev = daily.shift(1)
    pdh = prev["h"].reindex(day).to_numpy()
    pdl = prev["l"].reindex(day).to_numpy()
    new_day = np.concatenate(([True], day[1:] != day[:-1]))
    day_start = np.maximum.accumulate(np.where(new_day, np.arange(len(day)), 0))
    return pdh, pdl, day_start


def compute_features(
    bars: BarFrame,
    fp: FeatureParams,
    rp: RegimeParams,
    *,
    ts_server: np.ndarray | None = None,
) -> Features:
    o, h, l, c = bars.open, bars.high, bars.low, bars.close
    size = len(bars)
    rng = h - l
    safe_rng = np.where(rng > 0, rng, np.nan)
    atr = _wilder_atr(h, l, c, fp.atr_period)
    ema = _ema(c, fp.ema_period)
    med_range = _roll(rng, fp.median_range_period, "median")
    body_ratio = np.nan_to_num(np.abs(c - o) / safe_rng)
    close_pos = np.nan_to_num((c - l) / safe_rng, nan=0.5)
    big_enough = rng >= fp.signal_min_range_med * med_range
    bull_signal = (c > o) & (close_pos >= fp.signal_close_pos) & (body_ratio >= fp.signal_body_ratio) & big_enough
    bear_signal = (c < o) & (close_pos <= 1 - fp.signal_close_pos) & (body_ratio >= fp.signal_body_ratio) & big_enough
    bull_tb = (c > o) & (body_ratio >= fp.trend_bar_body_ratio)
    bear_tb = (c < o) & (body_ratio >= fp.trend_bar_body_ratio)

    k = fp.slope_lookback
    ema_prev = np.concatenate((np.full(k, ema[0]), ema[:-k])) if size > k else np.full(size, ema[0])
    ema_slope_atr = (ema - ema_prev) / k / np.where(atr > 0, atr, np.nan)
    above_ema_frac = _roll((c > ema).astype(float), fp.side_lookback, "mean")
    hi_n = _roll(h, fp.range_lookback, "max")
    lo_n = _roll(l, fp.range_lookback, "min")
    range_height_atr = (hi_n - lo_n) / np.where(atr > 0, atr, np.nan)
    side = np.sign(c - ema)
    crosses = np.concatenate(([0.0], (side[1:] != side[:-1]).astype(float)))
    ema_crosses = _roll(crosses, fp.range_lookback, "sum")
    prev_h = np.concatenate(([h[0]], h[:-1]))
    prev_l = np.concatenate(([l[0]], l[:-1]))
    ov = np.maximum(0.0, np.minimum(h, prev_h) - np.maximum(l, prev_l)) / np.where(rng > 0, rng, np.inf)
    overlap = _roll(ov, fp.overlap_lookback, "mean")

    piv = _pivots(h, l, fp.swing_n)
    last_sh, prev_sh, last_sl, prev_sl = _swing_levels(size, piv)
    struct_up = (last_sh > prev_sh) & (last_sl > prev_sl)
    struct_down = (last_sh < prev_sh) & (last_sl < prev_sl)

    sb = fp.spike_bars
    all_bull = _roll(bull_tb.astype(float), sb, "min") > 0
    all_bear = _roll(bear_tb.astype(float), sb, "min") > 0
    o_back = np.concatenate((np.full(sb - 1, o[0]), o[: size - sb + 1])) if size >= sb else np.full(size, o[0])
    spike_up = all_bull & ((c - o_back) >= fp.spike_atr * atr)
    spike_down = all_bear & ((o_back - c) >= fp.spike_atr * atr)

    votes = np.sign(c - ema) + np.sign(np.nan_to_num(ema_slope_atr)) + struct_up.astype(int) - struct_down.astype(int)
    always_in = np.where(votes >= 2, 1, np.where(votes <= -2, -1, 0)).astype(np.int8)

    hc, h_pb, h_low, lc, l_pb, l_high = _hl_count(h, l, fp.hl_reset_bars)

    if ts_server is None:
        ts_server = bars.ts_server if bars.ts_server is not None else bars.ts + 2 * 3_600_000
    pdh, pdl, day_start = _prev_day_levels(np.asarray(ts_server, np.int64), h, l)

    hold = rp.spike_hold_bars
    recent_spike_up = _roll(spike_up.astype(float), hold, "max") > 0
    recent_spike_down = _roll(spike_down.astype(float), hold, "max") > 0
    slope = np.nan_to_num(ema_slope_atr)
    trend_up = (slope >= rp.trend_slope_atr) & (above_ema_frac >= rp.trend_side_frac) & ~struct_down
    trend_down = (slope <= -rp.trend_slope_atr) & (above_ema_frac <= 1 - rp.trend_side_frac) & ~struct_up
    is_range = ((np.nan_to_num(range_height_atr, nan=99) <= rp.range_height_atr) & (ema_crosses >= rp.range_min_crosses)) | (
        overlap >= rp.range_overlap
    )
    atr_rel = pd.Series(atr / np.where(c > 0, c, np.nan))
    vol_rank = np.nan_to_num(
        atr_rel.rolling(fp.vol_rank_window, min_periods=max(60, fp.vol_rank_window // 4)).rank(pct=True).to_numpy(),
        nan=0.5,
    )

    regime = np.full(size, R_TRANSITION, np.int8)
    regime[is_range] = R_RANGE
    regime[trend_up] = R_TREND_UP
    regime[trend_down] = R_TREND_DOWN
    regime[recent_spike_up] = R_SPIKE_UP
    regime[recent_spike_down] = R_SPIKE_DOWN

    return Features(
        n=size,
        atr=atr,
        ema=ema,
        med_range=med_range,
        rng=rng,
        body_ratio=body_ratio,
        close_pos=close_pos,
        bull_signal=bull_signal,
        bear_signal=bear_signal,
        bull_trend_bar=bull_tb,
        bear_trend_bar=bear_tb,
        ema_slope_atr=ema_slope_atr,
        above_ema_frac=above_ema_frac,
        range_height_atr=range_height_atr,
        ema_crosses=ema_crosses,
        overlap=overlap,
        last_sh=last_sh,
        prev_sh=prev_sh,
        last_sl=last_sl,
        prev_sl=prev_sl,
        struct_up=struct_up,
        struct_down=struct_down,
        spike_up=spike_up,
        spike_down=spike_down,
        always_in=always_in,
        h_count=hc,
        h_in_pullback=h_pb,
        h_pullback_low=h_low,
        l_count=lc,
        l_in_pullback=l_pb,
        l_pullback_high=l_high,
        prev_day_high=pdh,
        prev_day_low=pdl,
        day_start=day_start,
        regime=regime,
        vol_rank=vol_rank,
        pivots=piv,
    )


def snapshot(f: Features, i: int) -> dict:
    """Compact per-bar feature values stored on every trade (for later bucketing)."""
    return {
        "regime": f.regime_name(i),
        "atr": round(float(f.atr[i]), 4),
        "ema_slope_atr": round(float(np.nan_to_num(f.ema_slope_atr[i])), 4),
        "above_ema_frac": round(float(f.above_ema_frac[i]), 3),
        "range_height_atr": round(float(np.nan_to_num(f.range_height_atr[i])), 3),
        "ema_crosses": int(f.ema_crosses[i]),
        "overlap": round(float(f.overlap[i]), 3),
        "always_in": int(f.always_in[i]),
        "h_count": int(f.h_count[i]),
        "l_count": int(f.l_count[i]),
        "body_ratio": round(float(f.body_ratio[i]), 3),
        "close_pos": round(float(f.close_pos[i]), 3),
        "vol_rank": round(float(f.vol_rank[i]), 3),
    }
