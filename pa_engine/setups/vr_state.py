"""Causal variance-ratio and session-activity gates (v015).

VR(k) = Var(k-bar return) / (k * Var(1-bar return)) computed over a trailing
window and shifted so only closed bars are used. VR >= floor means the series
has trend memory; below it is mean-reverting / choppy. Diagnostic on v014:
trades in the lowest VR quartile averaged -0.055R vs +0.240R in the highest.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class VarianceRatioFilter:
    def __init__(self, p: Params):
        c = p.vr_state
        self.k = c.k
        self.window = c.window
        self.min_vr = c.min_vr
        self.setups = set(getattr(c, "setups", []) or [])
        self._vr = None

    def _build(self, ctx: Ctx) -> None:
        c = ctx.bars.close.astype(float)
        lr = np.diff(np.log(c), prepend=np.log(c[0]))
        rk = pd.Series(lr).rolling(self.k).sum().to_numpy()
        v1 = pd.Series(lr).rolling(self.window, min_periods=max(30, self.window // 2)).var().to_numpy()
        vk = pd.Series(rk).rolling(self.window, min_periods=max(30, self.window // 2)).var().to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            vr = vk / (self.k * v1)
        # shift by one bar: the value at bar i must not use bar i itself
        self._vr = np.concatenate(([np.nan], vr[:-1]))

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self.setups and sig.setup not in self.setups:
            return None
        if self._vr is None:
            self._build(ctx)
        if i >= len(self._vr):
            return "vr_no_value"
        v = float(self._vr[i])
        if not np.isfinite(v):
            return "vr_no_value"
        if v < self.min_vr:
            return "vr_too_low"
        return None


def build_vr_filter(p: Params) -> VarianceRatioFilter | None:
    return VarianceRatioFilter(p) if p.vr_state.enabled else None
