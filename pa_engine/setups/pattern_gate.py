"""Pattern-rule gate: veto setups whose rule-ledger state is negative-expectancy.

Rules are computed causally on a prefix ending at the signal bar i
(pa_engine.features.pattern_rules), so the gate is lookahead-free.

Config (params.pattern_gate):
  enabled: bool
  block: list[str]   each item is an AND-combination joined by "+", e.g.
                     "R-DT-01:not_applicable+R-WG-01:satisfied"
                     or with a side suffix: "R-WG-01:satisfied:long"
                     or single: "R-WG-01:satisfied"
  lookback: int      bars of history used to evaluate the rules (default 60)
  swing_n, tol_atr   detector parameters (default 3, 0.5)

This gate is OFF by default; enabling it changes nothing else.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class PatternRuleGate:
    def __init__(self, p: Params, *, block: list[str] | None = None, lookback: int = 60,
                 swing_n: int = 3, tol_atr: float = 0.5):
        # each block item -> (list of (rule_id, status), side or None)
        self.blocks: list[tuple[list[tuple[str, str]], int | None]] = []
        for item in block or []:
            parts = str(item).split("+")
            conds: list[tuple[str, str]] = []
            side: int | None = None
            for part in parts:
                bits = part.split(":")
                if len(bits) >= 3:
                    side = 1 if bits[2].strip().lower() in ("long", "1", "buy") else -1
                conds.append((bits[0].strip(), bits[1].strip()))
            if conds:
                self.blocks.append((conds, side))
        self.lookback = int(lookback)
        self.swing_n = int(swing_n)
        self.tol_atr = float(tol_atr)

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if not self.blocks:
            return None
        from pa_engine.features.pattern_rules import evaluate_pattern_rules

        lo = max(0, i - max(self.lookback + 80, 200))
        hi = i + 1
        if hi - lo < 40:
            return None
        rules = evaluate_pattern_rules(
            ctx.bars.high[lo:hi], ctx.bars.low[lo:hi], ctx.bars.close[lo:hi],
            atr=ctx.f.atr[lo:hi], swing_n=self.swing_n, tol_atr=self.tol_atr,
            lookback=self.lookback, always_in=ctx.f.always_in[lo:hi],
        )
        status = {r.id: r.status for r in rules}
        for conds, side in self.blocks:
            if side is not None and sig.side != side:
                continue
            if all(status.get(rid) == st for rid, st in conds):
                tag = "_".join("%s_%s" % (rid.replace("-", "_").lower(), st) for rid, st in conds)
                return "pattern_rule_" + tag
        return None


def build_pattern_gate(p: Params):
    c = getattr(p, "pattern_gate", None)
    if c is None or not getattr(c, "enabled", False):
        return None
    return PatternRuleGate(p, block=list(c.block), lookback=c.lookback,
                           swing_n=c.swing_n, tol_atr=c.tol_atr)
