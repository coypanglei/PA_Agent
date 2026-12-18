"""Downtrend wide-stop long module (v033 candidate).

When the weekly EMA20 slope is negative the main fade setups lose money
(see WEEKLY_GATE_VARIANTS.md 19). This module replaces them in that regime:
it blocks every short and re-stops longs to a wide ATR multiple so a
downtrend bounce has room to work.

The stop is widened in place on the Signal *before* the engine places it,
so the risk used for sizing and TP distances is the widened one.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx
from pa_engine.setups.htf_filter import WeeklyTrendFilter


class DowntrendWideLongFilter:
    """Allow only longs, with a wide stop, while the weekly slope is negative."""

    def __init__(self, p: Params):
        self.p = p
        c = p.big_cycle
        self.stop_atr = float(c.dw_stop_atr)
        self.tp1_r = float(p.exits.tp1_r)
        self.tp_remote_r = float(p.exits.tp_remote_r)
        self._htf = WeeklyTrendFilter(p)
        self.setups = set(c.htf_setups)
        self.slope_min_long = c.htf_slope_min_long
        self.slope_min_short = c.htf_slope_min_short
        self.slope_max = c.dw_slope_max
        self.slope_min = c.dw_slope_min
        self.allow_shorts = bool(getattr(c, "dw_allow_shorts", False))

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if sig.setup not in self.setups:
            return None
        if self._htf._slope is None:
            self._htf._build(ctx)
        sl = self._htf._slope[i] if i < len(self._htf._slope) else np.nan
        if not np.isfinite(sl):
            return "dw_no_slope"
        # Per-side thresholds (v032) still apply in the normal regime; the downtrend
        # branch below only takes over once the *side's* threshold is not met.
        thr = self.slope_min_long if sig.side == 1 else self.slope_min_short
        if thr is None:
            thr = self.p.big_cycle.htf_slope_min
        if sl >= float(thr):
            # Normal regime: leave the signal untouched (this filter replaces the
            # plain weekly gate, so up-trend behaviour must stay identical).
            return None
        # Slope is below the side threshold: only a *deep enough* downtrend arms the
        # module. The band (dw_slope_max, thr) is the worst bucket in the data, so it
        # is skipped entirely rather than traded with a wide stop.
        if self.slope_max is not None and sl > float(self.slope_max):
            return "dw_shallow_downtrend"
        # Too steep: a crash leg has no reliable bounce to fade, so stand aside
        # instead of buying into it with a wide stop.
        if self.slope_min is not None and sl < float(self.slope_min):
            return "dw_too_deep_downtrend"
        if sig.side != 1:
            if not self.allow_shorts:
                return "dw_long_only"
            return None
        atr = float(ctx.f.atr[i])
        if not atr > 0:
            return "dw_no_atr"
        tick = ctx.bars.tick
        new_stop = sig.entry - self.stop_atr * atr
        new_stop = round(round(new_stop / tick) * tick, 10)
        risk = sig.entry - new_stop
        if risk <= 0:
            return "dw_bad_stop"
        sig.stop = new_stop
        sig.tp1 = sig.entry + self.tp1_r * risk
        sig.tp_remote = sig.entry + self.tp_remote_r * risk
        sig.meta["dw_stop_atr"] = self.stop_atr
        # Declare the wider cap so the engine's max_stop_atr re-check accepts it
        # instead of silently rejecting (or, before the fix, ignoring) the widening.
        sig.meta["max_stop_atr"] = self.stop_atr
        return None


def build_downtrend_wide(p: Params):
    return DowntrendWideLongFilter(p) if p.big_cycle.downtrend_wide_long else None
