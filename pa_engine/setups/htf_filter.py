"""Causal weekly-trend gate for fading setups (v007).

Weekly bars are built from M15 data; only the *previous complete week* is
used, so the feature is causal in backtest and live. Currently gates
range_fade, whose losses in 2021-2023 concentrated in weekly downtrends.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class WeeklyTrendFilter:
    def __init__(self, p: Params):
        self.p = p
        c = p.big_cycle
        self.slope_min = float(c.htf_slope_min)
        self.range_max = c.htf_range_max
        self.setups = set(c.htf_setups)
        self.symmetric = bool(c.htf_symmetric)
        self.block_short_down = bool(c.htf_block_short_in_down)
        self.daily_strength_min = c.daily_strength_min
        self.daily_ema_span = int(c.daily_ema_span)
        self.slope_min_long = c.htf_slope_min_long
        self.slope_min_short = c.htf_slope_min_short
        self._slope = None
        self._range = None
        self._strength = None

    def _build(self, ctx: Ctx) -> None:
        b = ctx.bars
        tz = int(self.p.session.tz_offset_hours * 3_600_000)
        day = (b.ts.astype(np.int64) + tz) // 86_400_000
        df = pd.DataFrame({"day": day, "h": b.high, "l": b.low, "c": b.close})
        daily = df.groupby("day").agg(h=("h", "max"), l=("l", "min"), c=("c", "last"))
        wk = pd.Series(pd.to_datetime(daily.index, unit="D").to_period("W"), index=daily.index)
        daily["wk"] = wk.values
        wbar = daily.groupby("wk").agg(h=("h", "max"), l=("l", "min"), c=("c", "last"))
        ema = wbar.c.ewm(span=20, adjust=False).mean()
        slope = (ema - ema.shift(4)) / wbar.c
        wrange = (wbar.h - wbar.l) / wbar.c
        ds = daily["wk"].map(slope.shift(1)).to_dict()
        dr = daily["wk"].map(wrange.shift(1)).to_dict()
        self._slope = np.array([ds.get(d, np.nan) for d in day], dtype=float)
        self._range = np.array([dr.get(d, np.nan) for d in day], dtype=float)
        # Daily trend strength: |close - EMA(span)| / EMA, using the previous completed day.
        ema = daily["c"].ewm(span=self.daily_ema_span, adjust=False).mean()
        strength = (daily["c"] - ema).abs() / ema
        stmap = daily.index.to_series().map(strength.shift(1).to_dict()).to_dict()
        self._strength = np.array([stmap.get(d, np.nan) for d in day], dtype=float)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if not self.p.big_cycle.htf_enabled or sig.setup not in self.setups:
            return None
        if self._slope is None:
            self._build(ctx)
        sl = self._slope[i] if i < len(self._slope) else np.nan
        if not np.isfinite(sl):
            # Too little history for the weekly EMA: block rather than trade ungated.
            return "htf_no_slope"
        # Per-side thresholds take precedence over the symmetric single value.
        side_thr = self.slope_min_long if sig.side == 1 else self.slope_min_short
        if side_thr is not None and not self.symmetric:
            if sl < float(side_thr):
                return "htf_weekly_slope"
        elif self.symmetric:
            if abs(sl) < self.slope_min:
                return "htf_weekly_slope"
            if self.block_short_down and sl < 0 and sig.side == -1:
                return "htf_short_in_down_week"
        elif sl < self.slope_min:
            return "htf_weekly_slope"
        if self.daily_strength_min is not None and self._strength is not None:
            st = self._strength[i] if i < len(self._strength) else np.nan
            if np.isfinite(st) and st < float(self.daily_strength_min):
                return "daily_strength_too_low"
        if self.range_max is not None:
            wr = self._range[i] if i < len(self._range) else np.nan
            if np.isfinite(wr) and wr > float(self.range_max):
                return "htf_weekly_range"
        return None


def build_htf_filter(p: Params) -> WeeklyTrendFilter | None:
    return WeeklyTrendFilter(p) if p.big_cycle.htf_enabled else None
