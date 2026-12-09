"""Causal session-activity gate (v016).

For each bar, compute how active its local hour has historically been:
  mult = (mean bar range in that hour, over bars strictly before i)
         / (mean bar range overall, over bars strictly before i)
Low-activity hours (Asian lull) get filtered. Diagnostic on v014:
trades at mult < 0.85 averaged +0.014R vs +0.147R above it.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class SessionActivityFilter:
    def __init__(self, p: Params):
        self.min_mult = float(p.session.min_session_mult or 0.0)
        self.tz_ms = int(p.session.tz_offset_hours * 3_600_000)
        self._mult = None

    def _build(self, ctx: Ctx) -> None:
        b = ctx.bars
        hour = ((b.ts.astype(np.int64) + self.tz_ms) // 3_600_000) % 24
        rng = (b.high - b.low).astype(float)
        df = pd.DataFrame({"h": hour.astype(np.int64), "r": rng})
        # expanding mean per hour, shifted so bar i never sees itself
        per_hour = df.groupby("h", sort=False)["r"].transform(lambda s: s.shift(1).expanding().mean())
        overall = df["r"].shift(1).expanding().mean()
        with np.errstate(divide="ignore", invalid="ignore"):
            mult = (per_hour / overall).to_numpy()
        self._mult = mult

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if self.min_mult <= 0:
            return None
        if self._mult is None:
            self._build(ctx)
        if i >= len(self._mult):
            return None
        m = float(self._mult[i])
        if np.isfinite(m) and m < self.min_mult:
            return "session_too_quiet"
        return None


def build_session_filter(p: Params) -> SessionActivityFilter | None:
    return SessionActivityFilter(p) if (p.session.min_session_mult or 0) > 0 else None
