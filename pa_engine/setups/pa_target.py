"""ATR-scaled take-profit (Liquidity Hunters finding, replicated on our data).

The study: 1h ATR ranks the next 8h range with rank IC 0.69; replicated here at 0.656
over 2021-2026, stable every year (0.22 to 0.62). Direction is NOT predictable, but
magnitude is -- so the target distance should scale with the anticipated range, not stay
at a fixed multiple of R.

range_mult = ATR / rolling_median(ATR, 200)
tp_remote  = entry + side * tp_remote_r * clip(range_mult, lo, hi) * risk
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class AtrScaledTarget:
    """Widen or tighten tp_remote by how unusual the current ATR is."""

    def __init__(self, *, window: int = 200, lo: float = 0.7, hi: float = 1.5,
                 base_r: float | None = None):
        self.window = window
        self.lo = lo
        self.hi = hi
        self.base_r = base_r
        self._mult = None

    def _build(self, ctx: Ctx) -> None:
        atr = pd.Series(np.asarray(ctx.f.atr, float))
        base = atr.rolling(self.window, min_periods=max(30, self.window // 4)).median()
        mult = (atr / base.replace(0, np.nan)).clip(self.lo, self.hi)
        # shift one bar: the multiplier at i must not use bar i itself
        self._mult = np.concatenate(([np.nan], mult.to_numpy()[:-1]))

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> Signal:
        if self._mult is None:
            self._build(ctx)
        m = float(self._mult[i]) if i < len(self._mult) else np.nan
        if not np.isfinite(m):
            return sig
        risk = abs(sig.entry - sig.stop)
        if risk <= 0:
            return sig
        base_r = self.base_r if self.base_r is not None else abs(sig.tp_remote - sig.entry) / risk
        sig.tp_remote = sig.entry + sig.side * base_r * m * risk
        sig.meta["tp_mult"] = round(m, 3)
        return sig
