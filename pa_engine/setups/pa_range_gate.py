"""PA-native tradability gate with an exemption path (course p36 #8 + p03 #12).

Two readings coexist in the course:
  p13 #6 / p36 #8  when bars all overlap the range has no structure -> stand aside;
  p03 #12          but a big signal bar inside the range still gets faded, i.e. the
                   range IS tradable when there is enough movement in it.

So overlap and volatility are two different questions. This gate blocks a setup only
when the bars overlap AND the range is not active enough to be worth fading.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class PaRangeTradeGate:
    """Block overlapping-bar setups unless the range is active enough to fade."""

    def __init__(self, p: Params, *, max_overlap: float = 0.69,
                 exempt_vol_rank: float = 0.0, min_range_atr: float = 0.0):
        self.max_overlap = max_overlap
        self.exempt_vol = exempt_vol_rank
        self.min_range_atr = min_range_atr

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        f = ctx.f
        ov = float(np.nan_to_num(f.overlap[i], nan=0.0))
        if ov <= self.max_overlap:
            return None
        # Overlapping bars: only trade when the range itself is active.
        vol = float(np.nan_to_num(f.vol_rank[i], nan=0.0))
        rh = float(np.nan_to_num(f.range_height_atr[i], nan=0.0))
        if self.exempt_vol > 0 and vol >= self.exempt_vol:
            return None
        if self.min_range_atr > 0 and rh >= self.min_range_atr:
            return None
        return "pa_bars_overlap"


def build_pa_range_gate(p: Params):
    c = getattr(p, "pa_range_gate", None)
    if c is None or not getattr(c, "enabled", False):
        return None
    return PaRangeTradeGate(p, max_overlap=c.max_overlap,
                            exempt_vol_rank=c.exempt_vol_rank,
                            min_range_atr=c.min_range_atr)
