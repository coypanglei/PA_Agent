"""ATR floors: skip setups when gold ranges too little to pay for themselves.

Diagnosis on 2009-2026 (17.7y): the book lost 31R over 2009-2020 (ATR 1.84) and made
187R over 2021-2026 (ATR 6.03). An ATR *percentile* gate (vol_state) cannot see this
because it is relative to recent history; an absolute floor can.

Two forms are offered:

  AtrFloorGate        absolute floor in price units (min_atr). Gold tuned to 3.0 USD.
  AtrSpreadFloorGate  floor as a multiple of the traded spread. Gold 3.0 / 0.2 spread
                      = 15x, and BTC 150 / ~10 = 15x, so the same k reproduces both and
                      no per-symbol constant is needed.

The spread form is the economically meaningful one: the edge needs the average bar
range to clear round-trip cost several times over.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class AtrFloorGate:
    """Skip every setup while the signal-bar ATR is below an absolute floor."""

    def __init__(self, p: Params, *, min_atr: float = 0.0, regime=None, or_vol_rank: float = 0.0,
                 below_risk_lo: float = 0.0, below_ema_crosses_min: int = 0,
                 below_above_ema_min: float = 0.0, below_above_ema_max: float = 1.0):
        self.min_atr = float(min_atr)
        self.regime = regime
        self.or_vol_rank = float(or_vol_rank or 0.0)
        self.below_risk_lo = float(below_risk_lo or 0.0)
        self.below_ema_crosses_min = int(below_ema_crosses_min or 0)
        self.below_above_ema_min = float(below_above_ema_min or 0.0)
        self.below_above_ema_max = float(below_above_ema_max if below_above_ema_max is not None else 1.0)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        # In a one-way bull the floor is what costs the most (see regime_switch.py).
        if self.regime is not None and self.regime.is_bull(ctx, i):
            return None
        if self.min_atr <= 0:
            return None
        atr = float(ctx.f.atr[i])
        if not np.isfinite(atr) or atr <= 0:
            return None
        if atr < self.min_atr:
            # Alternative path: the absolute level is low, but the range is expanding
            # relative to its own recent window. Expanding range is what pays the spread.
            if self.or_vol_rank > 0:
                rank = float(np.nan_to_num(ctx.f.vol_rank[i], nan=0.0))
                if rank >= self.or_vol_rank:
                    # Rotation: a low-ATR range is only fadeable when price is actually
                    # two-sided. Overlapping bars that drift one way are a skunk stop.
                    if self.below_ema_crosses_min > 0 and int(ctx.f.ema_crosses[i]) < self.below_ema_crosses_min:
                        return "below_floor_no_rotation"
                    frac = float(np.nan_to_num(ctx.f.above_ema_frac[i], nan=0.5))
                    if frac < self.below_above_ema_min or frac > self.below_above_ema_max:
                        return "below_floor_side_skew"
                    # Below the absolute floor: the range can still pay for itself right
                    # now, but not as well as a full-size range. Take less risk.
                    if self.below_risk_lo > 0:
                        sig.meta["floor_risk_mult"] = float(np.clip(atr / self.min_atr, self.below_risk_lo, 1.0))
                    return None
            return "atr_below_floor"
        return None


class AtrSpreadFloorGate:
    """Skip every setup while ATR is below `mult` times the traded spread.

    The spread used is the same one the cost model charges: the bar spread when present,
    else costs.default_spread, plus costs.spread_add. So a broker with a wider spread
    automatically gets a wider floor, and a symbol with a different quote scale needs no
    hand-tuned constant.
    """

    def __init__(self, p: Params, *, mult: float = 15.0, regime=None):
        self.mult = float(mult)
        self.regime = regime
        self.default_spread = float(p.costs.default_spread)
        self.spread_add = float(p.costs.spread_add)

    def spread_at(self, ctx: Ctx, i: int) -> float:
        s = float(ctx.bars.spread[i])
        base = s if s > 0 else self.default_spread
        return base + self.spread_add

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self.regime is not None and self.regime.is_bull(ctx, i):
            return None
        if self.mult <= 0:
            return None
        sp = self.spread_at(ctx, i)
        if not np.isfinite(sp) or sp <= 0:
            return None
        atr = float(ctx.f.atr[i])
        if not np.isfinite(atr) or atr <= 0:
            return None
        if atr < self.mult * sp:
            return "atr_below_spread_floor"
        return None


def build_atr_floor(p: Params, *, other=None):
    c = getattr(p, "atr_floor", None)
    if c is None or not getattr(c, "enabled", False):
        return None
    rs = getattr(p, "regime_switch", None)
    regime = None
    if rs is not None and getattr(rs, "enabled", False) and getattr(rs, "relax_atr_floor", False):
        from pa_engine.setups.regime_switch import RegimeSwitch
        regime = (other or RegimeSwitch(p)) if other is not None else RegimeSwitch(p)
    mult = float(getattr(c, "spread_mult", 0.0) or 0.0)
    if mult > 0:
        return AtrSpreadFloorGate(p, mult=mult, regime=regime)
    return AtrFloorGate(p, min_atr=float(c.min_atr), regime=regime,
                        or_vol_rank=float(getattr(c, "or_vol_rank", 0.0) or 0.0),
                        below_risk_lo=float(getattr(c, "below_risk_lo", 0.0) or 0.0),
                        below_ema_crosses_min=int(getattr(c, "below_ema_crosses_min", 0) or 0),
                        below_above_ema_min=float(getattr(c, "below_above_ema_min", 0.0) or 0.0),
                        below_above_ema_max=float(getattr(c, "below_above_ema_max", 1.0)))
