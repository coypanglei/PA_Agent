"""Position management rules as pure functions (same code for sim and MT5)."""
from __future__ import annotations

import numpy as np

from pa_engine.config import ExitParams
from pa_engine.core.types import Position
from pa_engine.features.compute import Features


def breakeven_sl(pos: Position, ex: ExitParams) -> float | None:
    if not ex.be_after_tp1:
        return None
    be = pos.fill_price + pos.side * ex.be_offset_r * pos.init_risk
    return be if pos.side * (be - pos.sl) > 0 else None


def trailing_sl(pos: Position, f: Features, i: int, close: float, ex: ExitParams) -> float | None:
    """Tighter stop for the runner at the close of bar i, or None. Only after TP1."""
    if ex.trail == "none" or not pos.tp1_done:
        return None
    atr = float(f.atr[i])
    if ex.trail == "swing":
        level = f.last_sl[i] if pos.side == 1 else f.last_sh[i]
        if not np.isfinite(level):
            return None
        cand = float(level) - pos.side * ex.trail_buffer_atr * atr
    else:
        cand = pos.best - pos.side * ex.trail_atr_mult * atr
    if pos.side * (cand - pos.sl) <= 0:
        return None
    if pos.side * (close - cand) <= 0:
        return None
    return cand
