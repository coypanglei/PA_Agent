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


def pre_be_distance(pos: Position, ex: ExitParams) -> float | None:
    """Favourable price distance from entry that arms pre-TP1 protection, or None when off."""
    if ex.pre_be == "off":
        return None
    sig = pos.signal
    if ex.pre_be == "progress":
        return ex.pre_be_trigger * abs(sig.tp1 - pos.fill_price)
    if ex.pre_be == "r":
        return ex.pre_be_trigger * pos.init_risk
    if ex.pre_be == "atr":
        atr = float((sig.meta.get("features") or {}).get("atr") or 0.0)
        return ex.pre_be_trigger * atr if atr > 0 else None
    return ex.pre_be_trigger


def pre_be_sl(pos: Position, ex: ExitParams) -> float | None:
    """New stop once ``pos.best`` reached the pre-TP1 trigger; None when not armed or not tighter."""
    if pos.tp1_done or pos.protected:
        return None
    dist = pre_be_distance(pos, ex)
    if dist is None or pos.side * (pos.best - pos.fill_price) < dist - 1e-12:
        return None
    sl = pos.fill_price + pos.side * ex.pre_be_lock_r * pos.init_risk
    return sl if pos.side * (sl - pos.sl) > 0 else None


def ratchet_sl(pos: Position, ex: ExitParams) -> float | None:
    """Tick-level stop: pre-TP1 lock + ratchet once armed, runner ratchet after TP1. None when nothing to move.

    Moves smaller than ``trail_min_step`` are skipped, except the first pre-TP1 lock.
    """
    unit = abs(pos.signal.tp1 - pos.fill_price)
    if pos.tp1_done:
        if ex.post_trail_gap <= 0:
            return None
        cand = pos.best - pos.side * ex.post_trail_gap * unit
    elif not pos.protected:
        first = pre_be_sl(pos, ex)
        if first is None or ex.pre_trail_gap <= 0:
            return first
        cand = pos.best - pos.side * ex.pre_trail_gap * unit
        return cand if pos.side * (cand - first) > 0 else first
    else:
        if ex.pre_trail_gap <= 0:
            return None
        cand = pos.best - pos.side * ex.pre_trail_gap * unit
    if pos.side * (cand - pos.sl) < ex.trail_min_step * unit - 1e-12:
        return None
    return cand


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
