"""Spread and ADX gates (borrowed from the mt5-gold-scalper EA review).

The EA ecosystem converges on two guards the engine did not have:

  spread filter   skip a setup when the quoted spread has blown out -- gold routinely
                  widens from 20 points to 100+ around red-folder news, which eats
                  the whole edge of a 1R target;
  ADX  < 20       the classical "this is a range" reading. The engine classifies a
                  range from price structure (overlap, range height, EMA crosses),
                  which is causal but different; comparing them is cheap.

In backtest the spread column is almost always empty (the MT5 export does not carry
it), so the spread gate is a no-op there and only bites in live trading where
Mt5Broker fills the column.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class SpreadFilter:
    """Reject a setup when the quoted spread is too wide to pay for the target."""

    def __init__(self, p: Params, *, max_spread: float = 0.0,
                 max_spread_atr: float = 0.0):
        self.max_spread = max_spread
        self.max_spread_atr = max_spread_atr

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        sp = float(ctx.bars.spread[i])
        if sp <= 0:
            return None
        if self.max_spread > 0 and sp > self.max_spread:
            return "spread_too_wide"
        if self.max_spread_atr > 0:
            atr = float(ctx.f.atr[i])
            if atr > 0 and sp > self.max_spread_atr * atr:
                return "spread_too_wide"
        return None


class AdxRangeGate:
    """Block fade setups unless ADX says the market is ranging (ADX < threshold)."""

    def __init__(self, p: Params, *, period: int = 14, max_adx: float = 20.0,
                 setups: tuple[str, ...] = ("range_fade", "failed_breakout")):
        self.period = period
        self.max_adx = max_adx
        self.setups = set(setups)
        self._adx = None

    def _build(self, ctx: Ctx) -> None:
        b = ctx.bars
        h = pd.Series(np.asarray(b.high, float))
        l = pd.Series(np.asarray(b.low, float))
        c = pd.Series(np.asarray(b.close, float))
        up = h.diff()
        dn = -l.diff()
        plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
        minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
        prev_c = c.shift(1)
        tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
        n = self.period
        atr = pd.Series(tr).ewm(alpha=1.0 / n, adjust=False).mean()
        pdi = 100.0 * pd.Series(plus_dm).ewm(alpha=1.0 / n, adjust=False).mean() / atr
        mdi = 100.0 * pd.Series(minus_dm).ewm(alpha=1.0 / n, adjust=False).mean() / atr
        dx = 100.0 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
        adx = dx.ewm(alpha=1.0 / n, adjust=False).mean()
        # shift one bar: the value at i must not use bar i (causality).
        self._adx = np.concatenate(([np.nan], adx.to_numpy()[:-1]))

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if sig.setup not in self.setups:
            return None
        if self._adx is None:
            self._build(ctx)
        if i >= len(self._adx):
            return None
        v = float(self._adx[i])
        if not np.isfinite(v):
            return None
        if v > self.max_adx:
            return "adx_trending"
        return None
