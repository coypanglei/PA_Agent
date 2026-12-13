"""Absolute ATR floor: skip setups when gold's per-bar range is too small to pay for itself.

Diagnosis on 2009-2026 (17.7y): the strategy needs ATR >= roughly 3 USD to work. In
2009-2020 gold averaged ATR 1.84 and the book lost 31R over 12 years; 2021-2026 averaged
ATR 6.03 and made 187R. The ATR percentile gate (vol_state) cannot see this because it is
relative -- a low-volatility regime looks "normal" against its own recent history.

This gate is absolute: below `min_atr` the setup is skipped outright.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class AtrFloorGate:
    """Skip every setup while the signal-bar ATR is below an absolute floor."""

    def __init__(self, p: Params, *, min_atr: float = 0.0):
        self.min_atr = float(min_atr)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self.min_atr <= 0:
            return None
        atr = float(ctx.f.atr[i])
        if not np.isfinite(atr) or atr <= 0:
            return None
        if atr < self.min_atr:
            return "atr_below_floor"
        return None


def build_atr_floor(p: Params):
    c = getattr(p, "atr_floor", None)
    if c is None or not getattr(c, "enabled", False):
        return None
    return AtrFloorGate(p, min_atr=c.min_atr)


class AtrFloorRatioGate:
    """Portable ATR floor: skip while ATR is below a multiple of its trailing median.

    Gold tuned to an absolute 3.0 USD and BTC to 150; both are ~0.6x their own median ATR,
    so the ratio form reproduces the tuned floors without a per-symbol constant -- and it
    keeps working after the price level has doubled, which the absolute form does not.
    """

    def __init__(self, p: Params, *, mult: float = 0.6, window: int = 480):
        self.mult = float(mult)
        self.window = int(window)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self.mult <= 0:
            return None
        atr = np.asarray(ctx.f.atr, float)
        if i >= len(atr) or not np.isfinite(atr[i]) or atr[i] <= 0:
            return None
        lo = max(0, i - self.window)
        if i - lo < 60:
            return None
        base = np.nanmedian(atr[lo:i])
        if not np.isfinite(base) or base <= 0:
            return None
        if float(atr[i]) < self.mult * float(base):
            return "atr_below_floor"
        return None
