"""PA context-adaptive entry filters (course p03 / p36).

The setup scanners accept a signal bar with one fixed ruler (signal_close_pos,
signal_body_ratio) whatever the context is. The course says the opposite:

  p03 #6   the stronger the trend, the better the signal bar must be;
  p03 #13 with the right context a weak signal bar is still tradeable;
  p03 #12 a big signal bar inside a range gets faded by the other side;
  p36 #17 a long-wick bear bar in a downtrend is not a long signal.

These filters only ever tighten, so the fixed ruler stays the floor and the
context decides how much more is required.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class ContextSignalBar:
    """Require a better signal bar when the trade fights the trend."""

    def __init__(self, p: Params, *, against_close_pos: float = 0.8,
                 against_body: float = 0.5, with_relax: float = 0.0):
        self.against_cp = against_close_pos
        self.against_br = against_body
        self.with_relax = with_relax
        self.setups = {"range_fade", "failed_breakout"}

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if sig.setup not in self.setups:
            return None
        f = ctx.f
        ai = int(f.always_in[i])
        cp = float(f.close_pos[i])
        br = float(f.body_ratio[i])
        side_cp = cp if sig.side == 1 else 1.0 - cp
        against = ai != 0 and ai != sig.side
        if against:
            if side_cp < self.against_cp or br < self.against_br:
                return "ctx_signal_bar_weak"
            return None
        if self.with_relax > 0 and side_cp < self.with_relax:
            return "ctx_signal_bar_weak"
        return None


class RangeOversizedBar:
    """p03 #12 / p36 #17: a big signal bar inside a range is fade bait."""

    def __init__(self, p: Params, *, max_atr: float = 2.0):
        self.max_atr = max_atr

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        f = ctx.f
        if not (float(f.range_height_atr[i]) <= 4.0):
            return None
        rng = float(f.rng[i])
        atr = float(f.atr[i])
        if atr > 0 and rng > self.max_atr * atr:
            return "ctx_bar_too_big_in_range"
        return None
