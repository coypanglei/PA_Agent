"""Causal BOS/CHoCH freshness gate (v017).

Tracks the last break-of-structure (close beyond the last confirmed swing high/low).
A signal is allowed only if that event happened within `max_bars_since` bars.
Diagnostic on v015: trades within 5 bars of a BOS averaged +0.230R vs +0.116R
at 16-40 bars; 2022 flipped from -3.4R to +9.7R under the <=5 gate.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class BosFreshnessFilter:
    def __init__(self, p: Params):
        c = p.bos_state
        self.max_bars = int(c.max_bars_since)
        self._since = None

    def _build(self, ctx: Ctx) -> None:
        f = ctx.f
        c = ctx.bars.close.astype(float)
        n = len(c)
        last_sh, last_sl = f.last_sh, f.last_sl
        since = np.full(n, 9999, dtype=np.int32)
        s = 9999
        for i in range(1, n):
            s += 1
            hi = last_sh[i]
            lo = last_sl[i]
            up = np.isfinite(hi) and c[i] > hi and (not np.isfinite(last_sh[i - 1]) or c[i - 1] <= last_sh[i - 1])
            dn = np.isfinite(lo) and c[i] < lo and (not np.isfinite(last_sl[i - 1]) or c[i - 1] >= last_sl[i - 1])
            if up != dn:
                s = 0
            since[i] = s
        self._since = since

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self._since is None:
            self._build(ctx)
        if i >= len(self._since):
            return None
        if int(self._since[i]) > self.max_bars:
            return "structure_stale"
        return None


def build_bos_filter(p: Params) -> BosFreshnessFilter | None:
    return BosFreshnessFilter(p) if p.bos_state.enabled else None
