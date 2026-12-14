"""Higher-timeframe (H1) always-in alignment gate.

Al Brooks: a fade is a bet *against* the current leg. It only pays when that
leg is a pullback inside a bigger move, never when the bigger move is the
other way. `always_in` already says this on M15; this gate says the same
thing one timeframe up.

H1 bars are rebuilt causally from the M15 bars themselves and only *completed*
hours are read (the reference hour is strictly earlier than the signal bar's
hour), so backtest and live see the same value with no extra data feed.

Diagnostic on v052 (632 trades, 2009-2026): trades whose direction agrees with
H1 close vs its own SMA(ma_span) average earn +0.338R (368 trades) against
+0.074R for the rest (264). 2024-2026 alone: +0.371R vs +0.070R.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


def _wilder_rsi(c: np.ndarray, n: int) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up = np.where(d > 0, d, 0.0)
    dn = np.where(d < 0, -d, 0.0)
    au = pd.Series(up).ewm(alpha=1.0 / n, adjust=False).mean().to_numpy()
    ad = pd.Series(dn).ewm(alpha=1.0 / n, adjust=False).mean().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = au / np.where(ad == 0, np.nan, ad)
    rsi = 100.0 - 100.0 / (1.0 + rs)
    return np.where(ad == 0, 100.0, rsi)


class H1AlignGate:
    """Block a setup when the completed H1 bar disagrees with the trade side."""

    def __init__(self, p: Params):
        c = p.h1_align
        self.ma_span = int(c.ma_span)
        self.ma_type = c.ma_type
        self.mode = c.mode
        self.setups = set(c.setups)
        self.rsi_span = int(c.rsi_span)
        self.rsi_lo_long = c.rsi_lo_long
        self.rsi_hi_long = c.rsi_hi_long
        self.rsi_lo_short = c.rsi_lo_short
        self.rsi_hi_short = c.rsi_hi_short
        self.max_abs_z = float(c.max_abs_z)
        self.exempt = set(c.exempt_regimes)
        self._px = None
        # When the weekly regime is a one-way bull, skip the alignment check
        # (regime_switch.py): the 2024-2026 bull rewards trading every signal.
        rs = getattr(p, "regime_switch", None)
        self.regime = None
        if rs is not None and getattr(rs, "enabled", False) and getattr(rs, "relax_h1_align", False):
            from pa_engine.setups.regime_switch import RegimeSwitch
            self.regime = RegimeSwitch(p)

    def _build(self, ctx: Ctx) -> None:
        b = ctx.bars
        ts = np.asarray(b.ts, dtype=np.int64)
        close = np.asarray(b.close, dtype=float)
        hour = ts // 3_600_000
        # bars are time-ordered, so the last bar of each hour bucket is that
        # hour's close; weekly gaps simply produce missing buckets.
        last = np.r_[hour[1:] != hour[:-1], True]
        hours = hour[last]
        hclose = close[last]

        minp = max(2, self.ma_span // 2)
        s = pd.Series(hclose)
        if self.ma_type == "ema":
            ma = s.ewm(span=self.ma_span, adjust=False).mean().to_numpy()
        else:
            ma = s.rolling(self.ma_span, min_periods=minp).mean().to_numpy()
        sd = s.rolling(self.ma_span, min_periods=minp).std(ddof=0).to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            z = (hclose - ma) / np.where(sd == 0, np.nan, sd)
        rsi = _wilder_rsi(hclose, self.rsi_span)

        # Only hours that closed strictly before this bar's hour are readable.
        ref = np.searchsorted(hours, hour - 1, side="right") - 1
        ok = ref >= 0
        refc = np.clip(ref, 0, len(hours) - 1)
        self._px = np.where(ok, hclose[refc], np.nan)
        self._ma = np.where(ok, ma[refc], np.nan)
        self._z = np.where(ok, z[refc], np.nan)
        self._rsi = np.where(ok, rsi[refc], np.nan)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if sig.setup not in self.setups:
            return None
        if self.regime is not None and self.regime.is_bull(ctx, i):
            return None
        if self._px is None:
            self._build(ctx)
        px = float(self._px[i])
        ma = float(self._ma[i])
        if not (np.isfinite(px) and np.isfinite(ma)):
            return "h1_no_value"
        trend = 1 if px > ma else (-1 if px < ma else 0)
        if self.mode == "with_trend" and trend != sig.side:
            if self.exempt and ctx.f.regime_name(i) in self.exempt:
                return None
            return "h1_counter_trend"
        if self.mode == "counter_trend" and trend == sig.side:
            return "h1_with_trend"
        if self.max_abs_z > 0:
            z = float(self._z[i])
            if np.isfinite(z) and abs(z) > self.max_abs_z:
                return "h1_overextended"
        lo = self.rsi_lo_long if sig.side == 1 else self.rsi_lo_short
        hi = self.rsi_hi_long if sig.side == 1 else self.rsi_hi_short
        if lo is not None or hi is not None:
            r = float(self._rsi[i])
            if not np.isfinite(r):
                return "h1_no_rsi"
            if lo is not None and r < float(lo):
                return "h1_rsi_low"
            if hi is not None and r > float(hi):
                return "h1_rsi_high"
        return None


def build_h1_align(p: Params):
    c = getattr(p, "h1_align", None)
    if c is None or not getattr(c, "enabled", False):
        return None
    return H1AlignGate(p)
