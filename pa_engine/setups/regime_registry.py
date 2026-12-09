"""Causal time-decay per-setup realised-R filter (v006).

A setup is muted while the mean R of its closed trades within the last
lookback_days is <= threshold AND there are at least min_samples trades.
Old trades slide out of the window over time, so a muted setup becomes
eligible again once the window empties enough -- no permanent lockout.
Inputs are trade close timestamps before the candidate bar; safe live.
"""
from __future__ import annotations

from collections import defaultdict, deque

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class RollingRFilter:
    def __init__(self, p: Params):
        self.p = p
        c = p.big_cycle
        self.lookback_ms = int(c.lookback_days * 86_400_000)
        self.min_samples = c.min_samples
        self.threshold = c.min_expectancy_r
        self.per_setup: dict[str, deque] = defaultdict(deque)

    def observe(self, setup: str, r: float, ts_ms: int | None = None) -> None:
        self.per_setup[setup].append((int(ts_ms or 0), float(r)))

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if not self.p.big_cycle.enabled:
            return None
        now = ctx.bar_close_ts(i)
        q = self.per_setup.get(sig.setup)
        if not q:
            return None
        cutoff = now - self.lookback_ms
        while q and q[0][0] < cutoff:
            q.popleft()
        if len(q) >= self.min_samples and sum(r for _, r in q) / len(q) <= self.threshold:
            return "big_cycle_roi"
        return None


def build_filter(p: Params) -> RollingRFilter | None:
    return RollingRFilter(p) if p.big_cycle.enabled else None
