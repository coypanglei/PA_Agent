"""PA-native tradability gate (course p03 #8, p36 #8, p13 #6).

vol_state uses an ATR *percentile*: a statistical ruler. The course uses structural
words instead -- "narrow trading range", "lots of overlap", "the bars are all the
same", "no direction". This module measures exactly those, so the gate can be
tuned in PA language rather than in percentiles.

  p03 #8  a very narrow trading range is not worth trading at all
  p36 #8  in a tight range wait for the breakout, do not scalp inside it
  p13 #6  when every bar overlaps, close/low bars get faded by the other side
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class PaTradabilityGate:
    """Block setups when the recent bars carry no tradable structure."""

    def __init__(self, p: Params, *, min_range_atr: float = 0.0,
                 max_overlap: float = 1.0, min_ema_spread_atr: float = 0.0):
        self.min_range_atr = min_range_atr
        self.max_overlap = max_overlap
        self.min_ema_spread = min_ema_spread_atr

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        f = ctx.f
        if self.min_range_atr > 0:
            rh = float(np.nan_to_num(f.range_height_atr[i], nan=99.0))
            if rh < self.min_range_atr:
                return "pa_range_too_tight"
        if self.max_overlap < 1.0:
            ov = float(np.nan_to_num(f.overlap[i], nan=0.0))
            if ov > self.max_overlap:
                return "pa_bars_overlap"
        if self.min_ema_spread > 0:
            atr = float(f.atr[i])
            if atr > 0:
                spread = abs(float(ctx.bars.close[i]) - float(f.ema[i])) / atr
                if spread < self.min_ema_spread:
                    return "pa_hugging_ema"
        return None


def build_pa_tradability(p: Params):
    c = getattr(p, "pa_gate", None)
    if c is None or not getattr(c, "enabled", False):
        return None
    return PaTradabilityGate(p, min_range_atr=c.min_range_atr, max_overlap=c.max_overlap,
                             min_ema_spread_atr=c.min_ema_spread_atr)
