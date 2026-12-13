"""Deviation gates for the fade setups (borrowed from the EA Z-score idea).

The mt5-gold-scalper EA only fades when price sits 2.4 standard deviations from its
mean, and takes profit as Z returns to 0.3 -- "the further it is stretched, the safer
the fade". range_fade instead only requires that the close lands past the zone mid,
which says nothing about how far the move actually travelled.

Two measures are offered, both causal:
  z    (close - rolling mean) / rolling stdev
  atr  |close - rolling mean| / ATR
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class DeviationGate:
    """Require the close to be stretched away from its rolling mean before fading."""

    def __init__(self, p: Params, *, period: int = 20, min_z: float = 0.0,
                 min_atr: float = 0.0, setups: tuple[str, ...] = ("range_fade",)):
        self.period = period
        self.min_z = min_z
        self.min_atr = min_atr
        self.setups = set(setups)
        self._z = None
        self._dist = None

    def _build(self, ctx: Ctx) -> None:
        c = pd.Series(np.asarray(ctx.bars.close, float))
        n = self.period
        mean = c.rolling(n, min_periods=n).mean()
        sd = c.rolling(n, min_periods=n).std()
        z = (c - mean) / sd.replace(0, np.nan)
        atr = pd.Series(np.asarray(ctx.f.atr, float))
        dist = (c - mean).abs() / atr.replace(0, np.nan)
        # shift one bar so the value at i never uses bar i itself
        self._z = np.concatenate(([np.nan], z.to_numpy()[:-1]))
        self._dist = np.concatenate(([np.nan], dist.to_numpy()[:-1]))

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if sig.setup not in self.setups:
            return None
        if self._z is None:
            self._build(ctx)
        if i >= len(self._z):
            return None
        if self.min_z > 0:
            z = float(self._z[i])
            if np.isfinite(z) and abs(z) < self.min_z:
                return "deviation_too_small"
        if self.min_atr > 0:
            d = float(self._dist[i])
            if np.isfinite(d) and d < self.min_atr:
                return "deviation_too_small"
        return None
