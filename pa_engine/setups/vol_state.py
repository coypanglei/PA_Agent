"""Causal volatility-state gate (v014): skip setups while ATR percentile is in the
lowest band. Diagnostic on v011a: squeeze-band trades averaged -0.011R vs +0.072R
(normal) and +0.153R (expanded); 2022 had 69% of trades in the squeeze band.
"""
from __future__ import annotations

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class VolStateFilter:
    def __init__(self, p: Params):
        c = p.vol_state
        self.min_rank = float(c.min_vol_rank)
        self.setups = set(c.setups) if c.setups else None

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self.setups is not None and sig.setup not in self.setups:
            return None
        rank = float(ctx.f.vol_rank[i])
        if rank < self.min_rank:
            return "vol_too_low"
        return None


def build_vol_filter(p: Params) -> VolStateFilter | None:
    return VolStateFilter(p) if p.vol_state.enabled else None
