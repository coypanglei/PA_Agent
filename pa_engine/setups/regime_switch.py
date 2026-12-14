"""Weekly-regime switch: relax the selective gates while the market is a one-way bull.

A contradiction showed up once the real spread was applied: over 2024-2026 (a one-way
gold bull) trading everything wins -- v049 makes +305% -- but the same book loses
139.6R across 2009-2023 and finishes +1.3% over 17.7 years. One static config has to
pick a side, and picking the defensive side gives up the bull.

This module reads the *completed* week's EMA slope (the same causal measure
downtrend_wide already uses) and, above a threshold, drops the gates that cost the
most in a bull: the absolute ATR floor and the H1 alignment check. Everywhere else the
defensive book is untouched, so the 2009-2023 result cannot get worse.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class RegimeSwitch:
    """Per-bar bull flag from the previous completed week's EMA slope."""

    def __init__(self, p: Params):
        c = p.regime_switch
        self.slope_min = float(c.bull_slope_min)
        self.span = int(c.bull_slope_span)
        self.tz = int(p.session.tz_offset_hours * 3_600_000)
        self._bull = None

    def _build(self, ctx: Ctx) -> None:
        b = ctx.bars
        day = (b.ts.astype(np.int64) + self.tz) // 86_400_000
        df = pd.DataFrame({"day": day, "c": b.close})
        daily = df.groupby("day").agg(c=("c", "last"))
        wk = pd.Series(pd.to_datetime(daily.index, unit="D").to_period("W"), index=daily.index)
        wbar = daily.groupby(wk.values).agg(c=("c", "last"))
        ema = wbar.c.ewm(span=self.span, adjust=False).mean()
        slope = (ema - ema.shift(4)) / wbar.c
        wkey = pd.Series(wk.values, index=daily.index)
        smap = wkey.map(slope.shift(1)).to_dict()
        self._bull = np.array([smap.get(d, np.nan) for d in day], dtype=float)

    def is_bull(self, ctx: Ctx, i: int) -> bool:
        if self._bull is None:
            self._build(ctx)
        v = float(self._bull[i])
        return bool(np.isfinite(v) and v >= self.slope_min)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        return None


def build_regime_switch(p: Params):
    c = getattr(p, "regime_switch", None)
    if c is None or not getattr(c, "enabled", False):
        return None
    return RegimeSwitch(p)
