"""Two extra exit mechanisms (runners-up from the exit algorithm sweep).

Chandelier Exit      stop hangs N x ATR below the highest high (or above the lowest low)
                     since the trade opened. Classic Le Beau / Alexander Elder trail;
                     unlike the ratchet it does not shrink with TP1 distance, so it can
                     breathe on a trade that has already run far.

MFE give-back        once the trade has run arm_r in R, leave when the profit gives back
                     giveback_frac of the peak. This is a *peak-relative* exit, not a
                     fixed stop, so it protects the runner without capping it.

Both are shipped disabled; the sweep decides whether either beats the current setup.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import ExitParams
from pa_engine.core.types import Position
from pa_engine.features.compute import Features


def chandelier_sl(pos: Position, f: Features, i: int, ex: ExitParams) -> float | None:
    """Stop at N x ATR from the extreme reached since the fill bar (pre-TP1 only)."""
    mult = float(getattr(ex, "chandelier_atr", 0.0) or 0.0)
    if mult <= 0 or pos.tp1_done:
        return None
    atr = float(f.atr[i])
    if not atr > 0:
        return None
    cand = pos.best - pos.side * mult * atr
    if pos.side * (cand - pos.sl) <= 0:
        return None
    if pos.side * (cand - pos.fill_price) <= 0:
        return None
    return cand


def mfe_giveback_hit(pos: Position, close: float, ex: ExitParams) -> bool:
    """True when the trade peaked past arm_r and has since given back giveback_frac of the peak.

    The test is on the *close*, so the exit fires at a bar boundary like the other rules.
    """
    arm = float(getattr(ex, "mfe_arm_r", 0.0) or 0.0)
    frac = float(getattr(ex, "mfe_giveback_frac", 0.0) or 0.0)
    if arm <= 0 or frac <= 0 or pos.tp1_done:
        return False
    risk = max(pos.init_risk, 1e-12)
    best_r = pos.side * (pos.best - pos.fill_price) / risk
    if best_r < arm:
        return False
    now_r = pos.side * (close - pos.fill_price) / risk
    return now_r <= best_r * (1.0 - frac)
