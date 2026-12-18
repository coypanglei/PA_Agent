"""Spread gate: skip signals when the quoted spread is too wide to pay for the target."""
from __future__ import annotations

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class SpreadGate:
    def __init__(self, p: Params):
        c = p.spread_gate
        self.max_spread = float(c.max_spread)
        self.max_spread_atr = float(c.max_spread_atr)
        self.use_default = bool(c.use_default_when_missing)
        self.setups = set(c.setups or [])
        self.default_spread = float(p.costs.default_spread)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self.setups and sig.setup not in self.setups:
            return None
        sp = float(ctx.bars.spread[i])
        if sp <= 0:
            if not self.use_default:
                return None
            sp = self.default_spread
        if sp <= 0:
            return None
        if self.max_spread > 0 and sp > self.max_spread:
            return "spread_too_wide"
        if self.max_spread_atr > 0:
            atr = float(ctx.f.atr[i])
            if atr > 0 and sp > self.max_spread_atr * atr:
                return "spread_too_wide"
        return None


def build_spread_gate(p: Params):
    return SpreadGate(p) if p.spread_gate.enabled else None
