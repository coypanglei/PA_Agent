"""Causal rolling-Kelly gate: veto new signals while the realised Kelly fraction
of the last N closed trades is <= threshold. Uses only trades closed before
the candidate bar (engine calls observe() on trade close).
"""
from __future__ import annotations

from collections import deque

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class RollingKellyGate:
    def __init__(self, p: Params):
        c = p.kelly_gate
        self.window = int(c.window)
        self.threshold = float(c.min_kelly)
        self.min_samples = int(c.min_samples)
        self._rs: deque = deque(maxlen=self.window)

    def observe(self, setup: str, r: float, ts_ms: int | None = None) -> None:
        self._rs.append(float(r))

    def kelly(self) -> float | None:
        if len(self._rs) < self.min_samples:
            return None
        w = [r for r in self._rs if r > 0]
        l = [r for r in self._rs if r < 0]
        if len(w) < 5 or len(l) < 5:
            return None
        p_ = len(w) / len(self._rs)
        b = sum(w) / len(w) / (-sum(l) / len(l))
        return p_ - (1 - p_) / b

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        k = self.kelly()
        if k is not None and k <= self.threshold:
            return "rolling_kelly_low"
        return None


def build_kelly_gate(p: Params) -> RollingKellyGate | None:
    return RollingKellyGate(p) if p.kelly_gate.enabled else None
